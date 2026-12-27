"""对话 HTTP 入口（FastAPI Router）。

整条链路（对照 Spring）：
  senses fetch
    → TraceIdMiddleware（绑 X-Trace-Id，类 MDC）
    → Depends(get_current_user)（类 Interceptor / 鉴权 Filter）
    → 本文件路由
    → AnimaAgent / astream_chat（ReAct 编排）
    → 可选工具 HTTP / MCP(limbs)
    → SSE 推回前端

前端主路径是 POST /api/chat/stream（流式）；/api/chat 为同步整段返回。
日志：鉴权在 deps，LLM/工具在 AnimaIOCallback，本文件尽量安静。
"""

from __future__ import annotations

import json
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sse_starlette.sse import EventSourceResponse

from app.agent.service import astream_chat, get_agent
from app.api.deps import get_current_user
from app.api.schemas import (
    ChatHistoryMessage,
    ChatHistoryResponse,
    ChatRequest,
    TraceSegment,
    ChatResponse,
    ChatSessionItem,
    ChatSessionListResponse,
    TokenUsage,
)
from app.core.config import settings
from app.db import mysql as chat_db

logger = logging.getLogger("brain.api.chat")
router = APIRouter(prefix="/api", tags=["chat"])


def _options_from_text(text: str) -> list[dict[str, Any]]:
    """从工具返回 / 正文里抠 need_select 的 options（兼容未落库的旧历史）。"""
    if not text or "need_select" not in text:
        return []
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(text[start : end + 1])
    except Exception:  # noqa: BLE001
        return []
    if not isinstance(data, dict) or data.get("status") != "need_select":
        return []
    raw = data.get("options") or []
    out: list[dict[str, Any]] = []
    for o in raw:
        if not isinstance(o, dict):
            continue
        if not (o.get("orderId") or o.get("skuId") or o.get("id")):
            continue
        out.append(_normalize_option(o))
    return out


_OPTION_KINDS = frozenset(
    {
        "order",
        "asset",
        "seat",
        "product",
        "pay",
        "success",
        "ride_poi",
        "ride_vehicle",
        "ride_confirm",
        "ride_cancel",
        "ride_status",
    }
)


def _normalize_option(o: dict[str, Any]) -> dict[str, Any]:
    """统一卡片字段；缺 kind 时默认 order（兼容旧退款历史）。

    商品/支付/成功卡需保留 VIP 展示字段，否则 history 回放后划线价、增收等会丢。
    """
    kind = str(o.get("kind") or "order").strip().lower()
    if kind not in _OPTION_KINDS:
        kind = "order"
    sku_id = o.get("skuId")
    out: dict[str, Any] = {
        "orderId": str(o.get("orderId") or o.get("id") or ""),
        "skuId": str(sku_id) if sku_id not in (None, "") else None,
        "kind": kind,
        "paid": o.get("paid"),
        "coupon": o.get("coupon"),
        "summary": o.get("summary"),
        "title": o.get("title"),
        "subtitle": o.get("subtitle"),
    }
    # VIP / 热力图超级版扩展字段（原样透传，缺则不塞）
    for key in (
        "cardType",
        "cornerMark",
        "sellingPrice",
        "crossedPrice",
        "minAddIncome",
        "firstBuyFlag",
        "payPrice",
        "expireTime",
        "cardNo",
        # 打车卡：地点 id / 车型编码，历史回放后点击仍能旁路
        "poiId",
        "vehicleType",
    ):
        if key in o and o.get(key) is not None:
            out[key] = o.get(key)
    return out


def _parse_meta_trace(
    meta_json: Any,
) -> tuple[str, list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    """从 meta 拆出思考 / 动作 / ReAct segments / 订单卡片。"""
    if not meta_json:
        return "", [], [], []
    try:
        meta = json.loads(meta_json) if isinstance(meta_json, str) else meta_json
    except Exception:  # noqa: BLE001
        return "", [], [], []
    if not isinstance(meta, dict):
        return "", [], [], []

    segments: list[dict[str, Any]] = []
    raw_segs = meta.get("segments")
    if isinstance(raw_segs, list):
        for s in raw_segs:
            if not isinstance(s, dict):
                continue
            kind = str(s.get("kind") or "").strip()
            if kind == "thinking":
                content = str(s.get("content") or "").strip()
                if content:
                    segments.append({"kind": "thinking", "content": content, "items": []})
            elif kind == "actions":
                items = [str(x) for x in (s.get("items") or []) if str(x).strip()]
                if items:
                    segments.append({"kind": "actions", "content": "", "items": items})

    raw_thinking = meta.get("thinking") or []
    raw_actions = meta.get("actions") or []
    actions = (
        [str(x) for x in raw_actions if str(x).strip()] if isinstance(raw_actions, list) else []
    )
    if isinstance(raw_thinking, str):
        thinking = raw_thinking.strip()
    elif isinstance(raw_thinking, list):
        lines = [str(x).strip() for x in raw_thinking if str(x).strip()]
        toolish = [x for x in lines if x.startswith("调用工具") or x.startswith("工具 ")]
        if toolish and not actions:
            actions = toolish
            thinking = "\n".join(x for x in lines if x not in toolish)
        else:
            thinking = "\n".join(lines)
    else:
        thinking = ""

    # 无 segments 时用扁平字段拼一段兼容轨迹
    if not segments:
        if thinking:
            segments.append({"kind": "thinking", "content": thinking, "items": []})
        if actions:
            segments.append({"kind": "actions", "content": "", "items": actions})
    else:
        if not thinking:
            thinking = "\n\n".join(
                s["content"] for s in segments if s["kind"] == "thinking" and s.get("content")
            )
        if not actions:
            actions = [
                item
                for s in segments
                if s["kind"] == "actions"
                for item in s.get("items") or []
            ]

    options: list[dict[str, Any]] = []
    raw_opts = meta.get("options") or []
    if isinstance(raw_opts, list):
        for o in raw_opts:
            if isinstance(o, dict) and (o.get("orderId") or o.get("skuId") or o.get("id")):
                options.append(_normalize_option(o))
    if not options:
        for line in actions:
            options = _options_from_text(line)
            if options:
                break
    return thinking, actions, segments, options


@router.post("/chat", response_model=ChatResponse)
def chat(
    req: ChatRequest,
    # Depends：进路由前先跑 get_current_user；失败直接 401，进不了函数体
    user: Annotated[dict, Depends(get_current_user)],
) -> ChatResponse:
    """同步问答：等 ReAct 整轮跑完再返回 JSON（联调 / 非 SSE 客户端）。"""
    answer, session_id, usage = get_agent().ask(
        req.message,
        req.session_id,
        userid=user["userid"],
    )
    return ChatResponse(
        answer=answer,
        session_id=session_id,
        model=settings.llm_model,
        usage=TokenUsage(**usage),
    )


@router.get("/chat/sessions", response_model=ChatSessionListResponse)
def chat_sessions(
    user: Annotated[dict, Depends(get_current_user)],
    days: int = Query(default=7, ge=1, le=30, description="回溯天数"),
) -> ChatSessionListResponse:
    """近 N 天会话列表；标题为该 session 第一条用户输入。"""
    try:
        rows = chat_db.fetch_recent_sessions(user["userid"], days=days)
    except Exception:
        logger.exception("list sessions failed")
        return ChatSessionListResponse(sessions=[])
    items: list[ChatSessionItem] = []
    for row in rows:
        sid = str(row.get("session_id") or "").strip()
        if not sid:
            continue
        title = str(row.get("title") or "").strip() or "（无标题）"
        if len(title) > 40:
            title = title[:40] + "…"
        last_at = row.get("last_at")
        items.append(
            ChatSessionItem(
                session_id=sid,
                title=title,
                last_at=last_at.isoformat(sep=" ", timespec="seconds")
                if hasattr(last_at, "isoformat")
                else (str(last_at) if last_at else None),
            )
        )
    return ChatSessionListResponse(sessions=items)


@router.get("/chat/history", response_model=ChatHistoryResponse)
def chat_history(
    user: Annotated[dict, Depends(get_current_user)],
    session_id: str | None = Query(default=None, description="问答 session_id"),
    view: bool = Query(
        default=False,
        description="列表点进：都能看；仅「最后一条」且仍在 30 分钟 TTL 内才 writable",
    ),
) -> ChatHistoryResponse:
    """按问答 session 加载历史。view=true 用于侧栏点进。

    可写条件：必须是该用户最近一条会话，且仍在 chat session TTL 内。
    其它历史一律只读，即使其自身也未过期。
    """
    sid = (session_id or "").strip()
    if not sid:
        return ChatHistoryResponse(
            session_id=None, active=False, writable=False, messages=[]
        )
    try:
        if view:
            if not chat_db.user_owns_session(sid, user["userid"]):
                return ChatHistoryResponse(
                    session_id=None, active=False, writable=False, messages=[]
                )
            active = chat_db.is_chat_session_active(sid, user["userid"])
            latest = chat_db.is_latest_session_for_user(sid, user["userid"])
            writable = bool(active and latest)
        else:
            active = chat_db.is_chat_session_active(sid, user["userid"])
            if not active:
                return ChatHistoryResponse(
                    session_id=None, active=False, writable=False, messages=[]
                )
            writable = True
    except Exception:
        logger.exception("history activity check failed")
        return ChatHistoryResponse(
            session_id=None, active=False, writable=False, messages=[]
        )
    try:
        rows = chat_db.fetch_session_history(sid, user["userid"])
    except Exception:
        logger.exception("history fetch failed")
        return ChatHistoryResponse(
            session_id=None, active=False, writable=False, messages=[]
        )
    messages: list[ChatHistoryMessage] = []
    for r in rows:
        if not r.get("content"):
            continue
        role = str(r.get("role") or "")
        thinking, actions, segments, options = "", [], [], []
        if role == "assistant":
            thinking, actions, segments, options = _parse_meta_trace(r.get("meta_json"))
        messages.append(
            ChatHistoryMessage(
                role=role,
                content=str(r.get("content") or ""),
                thinking=thinking,
                actions=actions,
                trace=[TraceSegment(**s) for s in segments],
                options=options,
            )
        )
    return ChatHistoryResponse(
        session_id=sid,
        active=active,
        writable=writable,
        messages=messages,
    )


@router.post("/chat/stream")
async def chat_stream(
    req: ChatRequest,
    user: Annotated[dict, Depends(get_current_user)],
):
    """流式问答：SSE 推送 session | status | thinking | action | token | options | done。"""

    async def event_gen():
        """把 Agent 内部 dict 事件转成 SSE 帧：event 名 + data(JSON 字符串)。"""
        try:
            client_event = (
                req.client_event.model_dump(exclude_none=True)
                if req.client_event
                else None
            )
            async for evt in astream_chat(
                req.message,
                req.session_id,
                userid=user["userid"],
                client_event=client_event,
            ):
                etype = evt.get("type")
                if etype == "session":
                    # 前端据此落 localStorage，下次追问带上同一 session_id 续上下文
                    yield {
                        "event": "session",
                        "data": json.dumps(
                            {
                                "session_id": evt["session_id"],
                                "turn_id": evt["turn_id"],
                            },
                            ensure_ascii=False,
                        ),
                    }
                elif etype == "status":
                    # 首包 thinking 前的诚实进度：preparing / retrieving / generating
                    yield {
                        "event": "status",
                        "data": json.dumps(
                            {
                                "phase": evt.get("phase") or "",
                                "message": evt.get("message") or "",
                            },
                            ensure_ascii=False,
                        ),
                    }
                elif etype == "thinking":
                    # 模型真实思考增量；seg 标识第几段思考框
                    yield {
                        "event": "thinking",
                        "data": json.dumps(
                            {
                                "content": evt["content"],
                                "seg": evt.get("seg", 0),
                            },
                            ensure_ascii=False,
                        ),
                    }
                elif etype == "action":
                    # 工具调用等准备动作；seg 标识动作框
                    yield {
                        "event": "action",
                        "data": json.dumps(
                            {
                                "content": evt["content"],
                                "seg": evt.get("seg", 0),
                            },
                            ensure_ascii=False,
                        ),
                    }
                elif etype == "token":
                    # 增量正文；前端拼到助手气泡
                    yield {
                        "event": "token",
                        "data": json.dumps(
                            {"content": evt["content"]}, ensure_ascii=False
                        ),
                    }
                elif etype == "options":
                    # 订单选项；前端渲染成可点按钮
                    yield {
                        "event": "options",
                        "data": json.dumps(
                            {"options": evt["options"]}, ensure_ascii=False
                        ),
                    }
                elif etype == "done":
                    # 本轮结束；此时服务端一般已落库 user+assistant 两行
                    yield {
                        "event": "done",
                        "data": json.dumps(
                            {
                                "ok": True,
                                "session_id": evt["session_id"],
                                "turn_id": evt["turn_id"],
                                "usage": evt.get("usage"),
                                "model": evt.get("model"),
                                "latency_ms": evt.get("latency_ms"),
                            },
                            ensure_ascii=False,
                        ),
                    }
        except Exception:
            logger.exception("stream failed")
            yield {
                "event": "error",
                "data": json.dumps({"ok": False, "error": "stream failed"}),
            }

    return EventSourceResponse(
        event_gen(),
        headers={
            "Cache-Control": "no-cache, no-transform",
            # 关掉 nginx 类反向代理缓冲，否则「流式」会变成一次性吐完
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
