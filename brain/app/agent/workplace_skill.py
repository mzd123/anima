"""工位报修：代码型编排 + limbs MCP（对齐退款父子边界）。

========================================================================
给 Java 同学 —— 使用过程（手册已由 workplace_repair 加载之后）
========================================================================

外层模型只应调用本文件的 workplaceRepair(action=…)；
原子 MCP 在 INTERNAL_MCP_TOOLS 黑名单里，外层点不到，只能 _call_limbs。

典型一轮（与 SKILL.md 状态机一致）：

  ① action=start
       → MCP getDefaultSeat
       → 写 _PENDING[session]；返回 need_confirm_seat
       → 模型问用户「是 T3/12-08 吗？」

  ② 用户「是」→ action=confirm
       → MCP listSeatAssets
       → emit_options=True（资产卡片）；返回 need_select_asset

     或「其他」→ action=list
       → MCP listNearbySeats → 工位卡片 need_select_seat

  ③ 点选卡片 → action=select + asset_id（AST-D01 或 T3-12-08）
       → 更新 pending；返回 asset_selected

  ④ 说清现象 → action=diagnose|execute + symptom + urgency
       → _execute_repair：父 agent（查资产/库存）→ 子 agent（建单/派工）
       → MCP getSeatAsset / checkSpareStock / createRepairTicket / assignEngineer
       → 清 pending；返回 done（含 parent_reply）

  ⑤ action=cancel → 清 pending

会话 ID：必须用 get_current_session_id()（勿 from-import 字符串，会绑死空值）。
文档型手册：brain/skills/workplace-repair/SKILL.md（先 workplace_repair 再本工具）。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from langchain_core.tools import tool

from app.agent.skills import (
    _call_limbs,  # MCP tools/call；顺带写 nested trace
    _last_text,
    _run,  # 另起独立 create_agent（无 chat 历史）
    _tool_text,
    get_current_session_id,
)

logger = logging.getLogger("brain.workplace")

# ---------------------------------------------------------------------------
# 会话态：多轮报修要记住「当前确认到哪一步」
# key = session_id（astream_chat 里 set 的那个）
# value 常见字段：building/seat/asset_id/options/emit_options/mode/assets…
# 进程内 dict，重启 brain 即丢（和退款 _PENDING_REFUNDS 同一套路）
# ---------------------------------------------------------------------------
_PENDING: dict[str, dict[str, Any]] = {}
_ACTIONS = frozenset(
    {"start", "confirm", "list", "select", "diagnose", "execute", "cancel"}
)
_SLOT_LOG_SKIP = frozenset({"options", "assets", "emit_options"})


def _slot_view(pending: dict[str, Any] | None) -> dict[str, Any]:
    """日志用槽位视图：去掉卡片大字段，避免刷屏。"""
    return {
        k: v
        for k, v in dict(pending or {}).items()
        if k not in _SLOT_LOG_SKIP
    }


def _write_pending(session_id: str, data: dict[str, Any], *, reason: str) -> None:
    """写入报修 pending，并打变更前/后槽位日志。"""
    from app.agent.active_task_state import log_slots_change

    before = _slot_view(_PENDING.get(session_id))
    after = _slot_view(data)
    log_slots_change(f"workplace:{reason}", before, after, session=session_id)
    _PENDING[session_id] = data


def consume_workplace_options_for_emit(session_id: str) -> list[dict[str, Any]]:
    """astream_chat 收尾时调用：若本轮刚 list/confirm 出过卡，取出 options 推 SSE。

    emit_options 是一次性开关，避免后续无关轮次重复弹卡。
    卡片字段复用退款前端的 orderId/summary/paid/coupon（paid/coupon 填 0）。
    """
    pending = _PENDING.get(session_id) or {}
    if not pending.get("emit_options"):
        return []
    pending["emit_options"] = False  # 消费掉，只推一次
    opts = pending.get("options") or []
    return list(opts) if isinstance(opts, list) else []


def workplace_owns_session(session_id: str) -> bool:
    """报修状态机未结束时占用会话（与退款互斥）。"""
    return bool(session_id and _PENDING.get(session_id))


def clear_pending_workplace(session_id: str) -> None:
    """清掉报修 pending（买卡流程启动时互斥调用）。"""
    if not session_id:
        return
    from app.agent.active_task_state import log_slots_change

    before = _slot_view(_PENDING.get(session_id))
    if before:
        log_slots_change("workplace:clear", before, {}, session=session_id)
    _PENDING.pop(session_id, None)


def _clear_peer_product_pending(session_id: str) -> None:
    """报修推进时清掉同会话买卡 sticky pending，避免工具白名单被商品锁死。"""
    if not session_id:
        return
    try:
        from app.agent.product_skill import clear_pending_product

        clear_pending_product(session_id)
    except Exception as exc:  # noqa: BLE001
        logger.debug("clear peer product pending skipped: %s", exc)


def _user_facing_workplace_reply(data: dict[str, Any]) -> str:
    """卡片旁路时不经 LLM，按状态机结果生成对用户话术。"""
    status = str(data.get("status") or "")
    if status == "need_select_asset":
        return "请从下方卡片中选择需要报修的设备。"
    if status == "need_select_seat":
        return "已为您列出附近可选工位，请点击卡片选择。"
    if status == "asset_selected":
        aid = data.get("assetId") or ""
        tip = data.get("type") or data.get("model") or aid
        return f"已选择「{tip}」，请补充故障现象（例如：黑屏、没网）。"
    if status == "empty_assets":
        return "该工位下暂无登记设备，请换一个工位或联系管理员。"
    if status == "cancelled":
        return "已取消本次报修。"
    if status == "error":
        err = data.get("error") or data.get("hint") or "请重试"
        return f"操作未成功：{err}"
    return str(data.get("hint") or "请继续。")


def try_handle_workplace_client_event(
    session_id: str,
    message: str,
    client_event: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """工位/资产卡点击旁路：命中则推进状态机并返回 answer/options；否则 None 走 LLM。"""
    if not isinstance(client_event, dict):
        return None
    kind = str(client_event.get("kind") or "").strip().lower()
    sid = (session_id or "").strip()
    if not sid or kind not in {"seat", "asset"}:
        return None
    pending = _PENDING.get(sid) or {}
    if not pending:
        return None

    oid = str(client_event.get("orderId") or message or "").strip()
    if not oid:
        return None

    # seat 卡必须处在 pick_seat；asset 卡应已有 assets 列表
    if kind == "seat" and pending.get("mode") != "pick_seat":
        # 仍允许 T3-xx 形态走 select（confirm 后误点工位卡的兜底）
        if not re.match(r"^T\d+-", oid, re.I):
            return None
    if kind == "asset" and not pending.get("assets") and pending.get("mode") == "pick_seat":
        return None

    raw = run_workplace_repair(
        message or oid, action="select", asset_id=oid, session_id=sid
    )["answer"]
    data = _parse_json(raw) if isinstance(raw, str) else None
    if not isinstance(data, dict):
        data = {"status": "error", "error": "bad_bypass_payload"}
    options = consume_workplace_options_for_emit(sid)
    return {
        "answer": _user_facing_workplace_reply(data),
        "options": options,
        "tool_json": raw if isinstance(raw, str) else json.dumps(data, ensure_ascii=False),
        "action_line": f"报修卡旁路 select {kind}={oid}",
        "status": data.get("status"),
    }


def _norm_action(action: str) -> str:
    """模型可能填 yes/other 等别名，归一成状态机枚举；非法则当 start。"""
    a = (action or "").strip().lower()
    aliases = {
        "begin": "start",
        "yes": "confirm",
        "ok": "confirm",
        "other": "list",
        "others": "list",
        "seats": "list",
        "pick": "select",
        "choose": "select",
        "fix": "diagnose",
        "submit": "execute",
        "abort": "cancel",
        "quit": "cancel",
    }
    a = aliases.get(a, a)
    return a if a in _ACTIONS else "start"


def _parse_json(raw: str) -> Any:
    """limbs 回来的是 JSON 字符串；解析失败返回 None，由调用方兜底。"""
    try:
        return json.loads((raw or "").strip())
    except json.JSONDecodeError:
        return None


# ===========================================================================
# 下面这些 @tool 只挂在「父/子 agent」的工具菜单上，不进外层 chat 菜单。
# 外层只能看到 workplaceRepair；内部通过 _call_limbs 打到同名 MCP。
# ===========================================================================


@tool("getDefaultSeat")
def _get_default_seat() -> str:
    """查询员工默认工位 JSON。"""
    return _call_limbs("getDefaultSeat")


@tool("listNearbySeats")
def _list_nearby_seats() -> str:
    """附近工位列表 JSON。"""
    return _call_limbs("listNearbySeats")


@tool("listSeatAssets")
def _list_seat_assets(building: str, seat: str) -> str:
    """某工位资产列表。"""
    return _call_limbs("listSeatAssets", {"building": building, "seat": seat})


@tool("getSeatAsset")
def _get_seat_asset(asset_id: str) -> str:
    """资产详情。"""
    return _call_limbs("getSeatAsset", {"assetId": asset_id})


@tool("checkSpareStock")
def _check_spare_stock(asset_type: str) -> str:
    """备件库存只读。"""
    return _call_limbs("checkSpareStock", {"assetType": asset_type})


@tool("createRepairTicket")
def _create_repair_ticket(
    asset_id: str,
    symptom: str,
    urgency: str = "normal",
    preferred_parts: int = 1,
) -> str:
    """创建报修单。preferred_parts 仅调用方意愿，limbs 可不采用（对齐退款 amount）。"""
    return _call_limbs(
        "createRepairTicket",
        {
            "assetId": asset_id,
            "symptom": symptom,
            "urgency": urgency,
            "preferredParts": preferred_parts,
        },
    )


@tool("assignEngineer")
def _assign_engineer(ticket_id: str, urgency: str = "normal") -> str:
    """派工。"""
    return _call_limbs("assignEngineer", {"ticketId": ticket_id, "urgency": urgency})


def _execute_repair(asset_id: str, symptom: str, urgency: str, user_text: str) -> dict[str, Any]:
    """使用过程 ④：父子两段 agent。

    信息隔离（和退款一样重要）：
      父输入含「用户原话」——方便组织对用户说明
      子输入只有资产/库存事实——避免闲聊污染建单参数
    子模型填的 preferred_parts 不决定真实占用量，以 limbs 夹具为准。
    """
    child_box: dict[str, str] = {}  # 把子输入存出来，方便日志/单测对照

    @tool("executeRepairTicket")
    def execute_repair_ticket(asset_id: str, asset_type: str, symptom: str, urgency: str) -> str:
        """父 agent 调的「大门」：内部再开子 agent，父自己不能直接 createRepairTicket。"""
        # 子侧再查一次库存，保证子上下文自洽（不依赖父有没有刚查过）
        stock_raw = _call_limbs("checkSpareStock", {"assetType": asset_type})
        child_input = (
            f"资产ID={asset_id} 类型={asset_type} 现象={symptom} 紧急度={urgency}\n"
            f"库存查询结果：{stock_raw}\n"
            "必须先 createRepairTicket（preferred_parts 可填你认为的数），"
            "成功后再 assignEngineer。不要编造 ticketId。"
        )
        child_box["text"] = child_input
        # 子 agent：工具菜单只有建单+派工；system 强制顺序
        child_messages = _run(
            "报修子 agent",
            [_create_repair_ticket, _assign_engineer],
            "必须先调用 createRepairTicket，再调用 assignEngineer。"
            "输入里只有资产与库存事实。用中文一两句总结结果。",
            child_input,
        )
        # 子的最终正文作为「工具返回」交回父对话
        return _last_text(child_messages)

    # 父 agent：先查清资产与库存，再把办理交给 executeRepairTicket
    parent_messages = _run(
        "报修父 agent",
        [_get_seat_asset, _check_spare_stock, execute_repair_ticket],
        "用户要报修。必须先 getSeatAsset，再 checkSpareStock，"
        "再调用 executeRepairTicket（传入 asset_id、资产 type、symptom、urgency）。"
        "不要自己调用 createRepairTicket。根据工具结论回复。",
        f"报修资产 {asset_id}。现象：{symptom}。紧急度：{urgency}。用户原话：{user_text}",
    )
    return {
        "answer": _last_text(parent_messages),  # 外层最终可转述给用户的话
        "child_input": child_box.get("text", ""),
        "child_returned": _tool_text(parent_messages, "executeRepairTicket"),
        "asset_id": asset_id,
    }


def _list_assets_for_seat(session_id: str, building: str, seat: str, user_text: str) -> str:
    """confirm / 选中工位后：拉该工位资产，写成前端卡片 options。

    返回的是给外层模型看的 JSON 字符串（status=need_select_asset）。
    真正的卡片数据在 _PENDING[session].options，等 astream 收尾 consume 推 SSE。
    """
    raw = _call_limbs("listSeatAssets", {"building": building, "seat": seat})
    assets = _parse_json(raw)
    if not isinstance(assets, list) or not assets:
        # 工位下没有资产：仍记下工位，方便用户换工位或取消
        _write_pending(
            session_id,
            {
                "building": building,
                "seat": seat,
                "original_text": user_text,
            },
            reason="empty_assets",
        )
        return json.dumps(
            {"status": "empty_assets", "building": building, "seat": seat},
            ensure_ascii=False,
        )

    # 映射成 senses 通用选项卡（kind=asset，前端不渲染金额）
    options = []
    for a in assets:
        if not isinstance(a, dict):
            continue
        options.append(
            {
                "kind": "asset",
                "orderId": a.get("assetId"),  # 点击回传主键
                "title": a.get("model") or a.get("type"),
                "subtitle": f"{a.get('building')} {a.get('seat')} · {a.get('type')}",
                "summary": f"{a.get('building')} {a.get('seat')} · {a.get('type')} · {a.get('model')}",
            }
        )

    _write_pending(
        session_id,
        {
            "building": building,
            "seat": seat,
            "original_text": user_text,
            "options": options,
            "emit_options": True,  # 标记：本轮结束要推卡片
            "assets": assets,  # select 时本地匹配，少打一次 getSeatAsset
        },
        reason="list_assets",
    )
    _clear_peer_product_pending(session_id)
    return json.dumps(
        {
            "status": "need_select_asset",
            "building": building,
            "seat": seat,
            "options_count": len(options),
            "ui": "order_cards",
            "hint": "前端卡片展示资产；你只需一句引导点选",
        },
        ensure_ascii=False,
    )


def run_workplace_repair(
    user_text: str,
    *,
    action: str = "start",
    building: str = "",
    seat: str = "",
    asset_id: str = "",
    symptom: str = "",
    urgency: str = "normal",
    session_id: str = "",
) -> dict[str, Any]:
    """使用过程核心状态机。answer 字段 = 给外层模型的 JSON 事实字符串。"""
    act = _norm_action(action)
    sid = session_id or ""
    # 上一轮留下的 pending（可能已有 building/seat/asset_id）
    pending = _PENDING.get(sid, {}) if sid else {}
    logger.info(
        "workplace action | sid=%s | action=%s | asset=%s | seat=%s/%s | pending=%s",
        sid,
        act,
        asset_id,
        building or pending.get("building"),
        seat or pending.get("seat"),
        bool(pending),
    )

    # ---------- cancel：清状态，结束报修 ----------
    if act == "cancel":
        if sid:
            clear_pending_workplace(sid)
        return {"answer": json.dumps({"status": "cancelled"}, ensure_ascii=False)}

    # ---------- list：用户不要默认工位 → 附近工位卡片 ----------
    if act == "list":
        if not sid:
            # 没有会话就无法挂 pending/推卡；历史上曾因 session getter bug 一直踩这里
            return {"answer": json.dumps({"status": "error", "error": "no_session"}, ensure_ascii=False)}
        raw = _call_limbs("listNearbySeats")
        seats = _parse_json(raw) or []
        options = []
        if isinstance(seats, list):
            for s in seats:
                if isinstance(s, dict):
                    # orderId 用 T3-12-08，select 时能拆回 building/seat
                    options.append(
                        {
                            "kind": "seat",
                            "orderId": f"{s.get('building')}-{s.get('seat')}",
                            "title": f"{s.get('building')} {s.get('seat')}",
                            "subtitle": s.get("summary") or "工位",
                            "summary": s.get("summary") or f"{s.get('building')} {s.get('seat')}",
                        }
                    )
        _write_pending(
            sid,
            {
                "original_text": user_text,
                "options": options,
                "emit_options": True,
                "mode": "pick_seat",  # select 时据此判断「选的是工位不是资产」
            },
            reason="list_nearby_seats",
        )
        _clear_peer_product_pending(sid)
        return {
            "answer": json.dumps(
                {
                    "status": "need_select_seat",
                    "options_count": len(options),
                    "ui": "order_cards",
                },
                ensure_ascii=False,
            )
        }

    # ---------- confirm：默认工位 OK → 列出该工位资产 ----------
    if act == "confirm":
        # 参数可显式传 building/seat；否则用 start 时写入的 pending
        b = building or pending.get("building") or ""
        s = seat or pending.get("seat") or ""
        if not sid or not b or not s:
            return {
                "answer": json.dumps(
                    {"status": "error", "error": "nothing_to_confirm"},
                    ensure_ascii=False,
                )
            }
        return {"answer": _list_assets_for_seat(sid, b, s, user_text)}

    # ---------- select：点卡片或用户口述 AST-xxx / T3-12-08 ----------
    if act == "select":
        selected = (asset_id or "").strip()
        if not selected:
            # 模型有时只把选择写在 user_request 里，这里兜底抠出来
            m = re.search(r"(AST-[A-Z0-9]+)", user_text or "", re.I)
            if m:
                selected = m.group(1).upper()
            else:
                m2 = re.search(r"([Tt]\d)-(\d{1,2}-\d{1,2})", user_text or "")
                if m2:
                    selected = f"{m2.group(1).upper()}-{m2.group(2)}"
        if not sid or not selected:
            return {
                "answer": json.dumps(
                    {"status": "error", "error": "need_asset_or_seat"},
                    ensure_ascii=False,
                )
            }

        # 选的是「工位卡」→ 再拉该工位资产列表（二次出卡）
        if pending.get("mode") == "pick_seat" or re.match(r"^T\d-", selected, re.I):
            parts = selected.split("-", 1)  # T3-12-08 → T3 , 12-08
            if len(parts) == 2:
                b, s = parts[0].upper(), parts[1]
                return {"answer": _list_assets_for_seat(sid, b, s, user_text)}

        # 选的是「资产卡」→ 记入 pending，等用户补充现象后 diagnose/execute
        matched = None
        for a in pending.get("assets") or []:
            if isinstance(a, dict) and a.get("assetId") == selected:
                matched = a
                break
        if not matched:
            # pending 里没有（例如用户直接报资产号）→ 打 MCP 校验
            raw = _call_limbs("getSeatAsset", {"assetId": selected})
            data = _parse_json(raw)
            if not isinstance(data, dict) or not data.get("ok"):
                return {
                    "answer": json.dumps(
                        {"status": "error", "error": "asset_not_found", "assetId": selected},
                        ensure_ascii=False,
                    )
                }
            matched = data

        _write_pending(
            sid,
            {
                "building": matched.get("building"),
                "seat": matched.get("seat"),
                "asset_id": selected,
                "asset_type": matched.get("type"),
                "original_text": user_text,
                "symptom": symptom or pending.get("symptom") or "",
            },
            reason="select_asset",
        )
        return {
            "answer": json.dumps(
                {
                    "status": "asset_selected",
                    "assetId": selected,
                    "type": matched.get("type"),
                    "model": matched.get("model"),
                    "next": "请补充故障现象后 action=diagnose 或 execute",
                },
                ensure_ascii=False,
            )
        }

    # ---------- diagnose / execute：进入父子 agent 真正办单 ----------
    if act in {"diagnose", "execute"}:
        aid = (asset_id or pending.get("asset_id") or "").strip()
        # 现象：显式 symptom > pending 里存的 > 本轮用户原话
        sym = (symptom or pending.get("symptom") or user_text or "").strip()
        urg = (urgency or pending.get("urgency") or "normal").strip() or "normal"
        if not aid:
            return {
                "answer": json.dumps(
                    {"status": "error", "error": "need_asset_id"},
                    ensure_ascii=False,
                )
            }
        if not sym:
            return {
                "answer": json.dumps(
                    {"status": "error", "error": "need_symptom"},
                    ensure_ascii=False,
                )
            }
        result = _execute_repair(aid, sym, urg, user_text)
        if sid:
            clear_pending_workplace(sid)  # 办完清状态，避免下一轮误用旧资产
        return {
            "answer": json.dumps(
                {
                    "status": "done",
                    "assetId": aid,
                    "parent_reply": result["answer"],
                    "child_returned": result.get("child_returned", ""),
                },
                ensure_ascii=False,
            )
        }

    # ---------- start（默认分支）：查默认工位，进入「待确认」----------
    raw = _call_limbs("getDefaultSeat")
    parsed = _parse_json(raw)
    data = parsed if isinstance(parsed, dict) else {}
    # 允许模型直接带 building/seat 跳过默认查询结果
    b = building or (data or {}).get("building") or ""
    s = seat or (data or {}).get("seat") or ""
    if sid and b and s:
        _write_pending(
            sid,
            {
                "building": b,
                "seat": s,
                "original_text": user_text,
                "symptom": symptom,
                "urgency": urgency or "normal",
            },
            reason="start_confirm_seat",
        )
        _clear_peer_product_pending(sid)
    return {
        "answer": json.dumps(
            {
                "status": "need_confirm_seat",
                "default_seat": {"building": b, "seat": s},
                # 解析失败时把原始串带给模型，方便排错
                "raw": raw if not data else None,
            },
            ensure_ascii=False,
        )
    }


def _workplace_sync(
    user_request: str,
    action: str = "start",
    building: str = "",
    seat: str = "",
    asset_id: str = "",
    symptom: str = "",
    urgency: str = "normal",
    session_id: str = "",
) -> str:
    """线程池里跑的同步入口（由 async workplace_repair to_thread 进来）。

    坑：千万不要 from skills import _CURRENT_SESSION_ID
        那会在 import 时把空字符串绑死，list/confirm 会一直 no_session。
    """
    sid = get_current_session_id() or (session_id or "").strip()
    return str(
        run_workplace_repair(
            user_request,
            action=action,
            building=building,
            seat=seat,
            asset_id=asset_id,
            symptom=symptom,
            urgency=urgency,
            session_id=sid,
        )["answer"]
    )


@tool("workplaceRepair")
async def workplace_repair(
    user_request: str,
    action: str = "start",
    building: str = "",
    seat: str = "",
    asset_id: str = "",
    symptom: str = "",
    urgency: str = "normal",
    session_id: str = "",
) -> str:
    """工位报修编排（须先调用 workplace_repair 加载手册）。只返回 JSON 事实。

    与 workplace_repair（下划线）不同：那是加载 .md；本工具推进状态机。

    action：
    - start：查默认工位 → need_confirm_seat
    - confirm：确认工位 → 拉资产列表 need_select_asset（前端卡片）
    - list：附近其他工位 → need_select_seat
    - select：点选工位或资产（asset_id=AST-xxx 或 T3-12-08）
    - diagnose / execute：对已选资产建单派工（父子 agent + MCP）
    - cancel：退出

    symptom/urgency 在 diagnose/execute 时填写；session_id 禁止编造。
    """
    import asyncio

    # 放到线程：父/子 agent 内部是同步 invoke；不 to_thread 会堵死 SSE 事件循环，
    # 端上也看不到嵌套工具步骤一点点冒出来（trace 队列要靠 loop 去 drain）
    return await asyncio.to_thread(
        _workplace_sync,
        user_request,
        action,
        building,
        seat,
        asset_id,
        symptom,
        urgency,
        session_id,
    )
