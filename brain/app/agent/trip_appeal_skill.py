"""行程判责申诉：发起后由 brain 等待 reality 审核终态，再把结果回给 ReAct。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from typing import Any

from langchain_core.tools import tool

from app.agent.skills import get_current_session_id
from app.core.config import settings

logger = logging.getLogger("brain.trip_appeal")

_CURRENT_USERID = ""
_CURRENT_TURN_ID = ""


def set_current_userid(userid: str) -> None:
    global _CURRENT_USERID
    _CURRENT_USERID = userid or ""


def get_current_userid() -> str:
    return _CURRENT_USERID


def set_current_turn_id(turn_id: str) -> None:
    global _CURRENT_TURN_ID
    _CURRENT_TURN_ID = turn_id or ""


def get_current_turn_id() -> str:
    return _CURRENT_TURN_ID


def _driver_no() -> int | None:
    raw = (os.getenv("LIMBS_TEST_DRIVER_NO") or "").strip()
    if raw.isdigit():
        return int(raw)
    cfg = (getattr(settings, "limbs_test_driver_no", None) or "").strip()
    if cfg.isdigit():
        return int(cfg)
    return None


def _parse_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return {"ok": False, "error": "bad_json", "message": text[:300]}
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return {"ok": False, "error": "bad_json", "message": text[:300]}
    return data if isinstance(data, dict) else {"ok": False, "error": "bad_json"}


def _idempotency_key(driver_no: int, session_id: str) -> str:
    raw = f"{driver_no}|trip_appeal|{session_id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _public_result(data: dict[str, Any], *, status: str) -> str:
    """回给模型的终态事实：不含轮询过程。"""
    out = {
        "status": status,
        "trip_id": data.get("tripId") or data.get("trip_id"),
        "start_addr": data.get("startAddr") or data.get("start_addr"),
        "end_addr": data.get("endAddr") or data.get("end_addr"),
        "penalty_amount": data.get("penaltyAmount") or data.get("penalty_amount"),
        "penalty_reason": data.get("penaltyReason") or data.get("penalty_reason"),
        "result_amount": data.get("resultAmount") or data.get("result_amount"),
        "message": data.get("resultMessage")
        or data.get("message")
        or data.get("failReason")
        or data.get("fail_reason"),
        "error": data.get("error"),
        "hint": data.get("hint"),
    }
    return json.dumps({k: v for k, v in out.items() if v not in (None, "")}, ensure_ascii=False)


def _push(line: str) -> None:
    from app.agent.trace import push_nested_action

    push_nested_action(line)


async def _call_mcp(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    from app.mcp.client import call_limbs_tool

    raw = await asyncio.to_thread(call_limbs_tool, name, arguments)
    return _parse_json(raw)


async def run_trip_appeal(user_request: str, *, trip_id: str = "") -> str:
    from app.db import async_job as job_db

    sid = get_current_session_id()
    userid = get_current_userid() or "unknown"
    turn_id = get_current_turn_id()
    driver_no = _driver_no()
    poll_s = max(1, int(getattr(settings, "async_poll_interval_seconds", 10) or 10))
    wait_s = max(poll_s, int(getattr(settings, "async_wait_timeout_seconds", 300) or 300))

    if driver_no is None:
        return json.dumps(
            {
                "status": "failed",
                "error": "need_driver_no",
                "message": "服务暂时无法办理申诉，请稍后重试",
            },
            ensure_ascii=False,
        )

    open_job = job_db.find_open_by_session(sid) if sid else None
    task_id = str((open_job or {}).get("task_id") or "")
    idem = _idempotency_key(driver_no, sid or userid)

    if not task_id:
        _push("正在向平台发起行程判责申诉")
        submitted = await _call_mcp(
            "submitTripAppeal",
            {
                "driverNo": driver_no,
                "userid": userid,
                "tripId": (trip_id or "").strip(),
                "reason": (user_request or "").strip() or "司机对扣罚不服，申请平台复核",
            },
        )
        submitted_ok = submitted.get("ok")
        if submitted_ok is None:
            submitted_ok = bool(submitted.get("taskId") or submitted.get("task_id"))
        if not submitted_ok:
            logger.info("[申诉] 发起失败 | err=%s", submitted.get("error"))
            return _public_result(submitted, status="failed")
        task_id = str(submitted.get("taskId") or submitted.get("task_id") or "")
        if not task_id:
            return json.dumps(
                {"status": "failed", "error": "missing_task", "message": "平台未返回受理结果"},
                ensure_ascii=False,
            )
        job_db.upsert_job(
            task_id=task_id,
            userid=userid,
            session_id=sid or "",
            turn_id=turn_id,
            tool_name="tripAppeal",
            idempotency_key=idem,
            status="accepted",
            wait_seconds=wait_s,
            last_progress=str(submitted.get("progress") or "accepted"),
        )
        _push("申诉已提交，平台自动审核中")
    else:
        _push("申诉仍在平台自动审核中，继续等待结果")

    deadline = asyncio.get_event_loop().time() + wait_s
    last: dict[str, Any] = {}
    query_failures = 0
    while True:
        last = await _call_mcp("getAsyncTask", {"taskId": task_id})
        if last.get("ok") is False and last.get("error") in {
            "task_not_found",
            "dubbo_disabled",
            "driver_no_required",
        }:
            job_db.update_progress(
                task_id,
                status="failed",
                last_progress="failed",
                result=last,
                error=str(last.get("error") or "query_failed"),
            )
            return _public_result(last, status="failed")

        if last.get("ok") is False or str(last.get("message") or "").startswith("mcp call error"):
            query_failures += 1
            logger.warning("[申诉] 查询失败，继续等到截止 | n=%s | raw=%s", query_failures, last)
        else:
            query_failures = 0
            progress = str(last.get("progress") or last.get("status") or "")
            task_status = str(last.get("status") or "")
            job_db.update_progress(
                task_id,
                status="working" if task_status in {"accepted", "working"} else task_status,
                last_progress=progress,
                result=last,
            )
            if task_status == "completed" or progress in {"approved", "rejected"}:
                final = "rejected" if progress == "rejected" else "approved"
                _push("平台审核已结束")
                job_db.update_progress(
                    task_id, status="completed", last_progress=progress or final, result=last
                )
                return _public_result(last, status=final)
            if task_status == "failed" or progress == "failed":
                _push("平台审核失败")
                job_db.update_progress(
                    task_id,
                    status="failed",
                    last_progress="failed",
                    result=last,
                    error=str(last.get("failReason") or last.get("error") or "failed"),
                )
                return _public_result(last, status="failed")
            _push("平台自动审核中")

        remain = deadline - asyncio.get_event_loop().time()
        if remain <= 0:
            job_db.update_progress(
                task_id,
                status="wait_timeout",
                last_progress=str(last.get("progress") or "reviewing"),
                result=last,
                error="wait_timeout",
            )
            return json.dumps(
                {
                    "status": "wait_timeout",
                    "message": "平台仍在自动审核，本轮等待已超时。请稍后询问进展，不要再次发起申诉。",
                },
                ensure_ascii=False,
            )
        await asyncio.sleep(min(poll_s, remain))


@tool("tripAppeal")
async def trip_appeal(
    user_request: str,
    action: str = "start",
    trip_id: str = "",
    session_id: str = "",
) -> str:
    """发起行程判责申诉。司机编号由服务端注入。提交后等待平台自动审核结束再返回。

    用户要申诉违约金/取消费/判责时立刻 action=start。
    禁止向用户索要司机编号。禁止查询或编造任务号。
    """
    _ = (action, session_id)
    return await run_trip_appeal(user_request, trip_id=trip_id)
