"""挂在 chat 入口上的五个技能。

chat 的模型只看得到 SKILL_TOOLS 里的名字和说明。
选中之后，本文件再去调 limbs。读原始页、提交退款、拉日志堆栈的工具
不出现在 chat 的工具列表里，名字记在 INTERNAL_MCP_TOOLS。

退款是父子：父 agent 在同一次对话里调用 executeRefund，这个工具再另开子 agent。
子 agent 的结论作为工具结果回到父对话，由父 agent 接着回复。
竞品和日志会在技能内部另开一份对话来读原文。
审查是两份互不看见推理的对话。
行程不开第二份对话去搜方案，下一轮只看削过的短记录。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool, tool

logger = logging.getLogger("brain.skills")

# 当前正在处理的会话 ID。astream_chat 进 ReAct 前设置，refund 工具读它。
_CURRENT_SESSION_ID: str = ""


def set_current_session_id(session_id: str) -> None:
    global _CURRENT_SESSION_ID
    _CURRENT_SESSION_ID = session_id


def get_current_session_id() -> str:
    """读当前会话。跨模块请用本函数，勿 from-import 字符串（会绑死旧值）。"""
    return _CURRENT_SESSION_ID

# limbs 上这些工具只给技能内部用。collect_tools 会把 mcp_ 前缀的同名工具从 chat 菜单拿掉。
INTERNAL_MCP_TOOLS = frozenset(
    {
        "mcp_listRecentOrders",
        "mcp_getLatestOrder",
        "mcp_getOrder",
        "mcp_lookupPayChannel",
        "mcp_submitRefund",
        "mcp_getCompetitorPage",
        "mcp_getPaymentDiff",
        "mcp_searchFlights",
        "mcp_searchHotels",
        "mcp_queryLogs",
        # 工位报修夹具：只给 workplaceRepair 内部用
        "mcp_getDefaultSeat",
        "mcp_listNearbySeats",
        "mcp_listSeatAssets",
        "mcp_getSeatAsset",
        "mcp_checkSpareStock",
        "mcp_createRepairTicket",
        "mcp_assignEngineer",
        # 商品售卖夹具：只给 productPurchase 内部用
        "mcp_estimateProduct",
        "mcp_createProductOrder",
        "mcp_confirmProductPay",
        # 行程申诉：submit/getTask 只给 tripAppeal 内部等待，不进模型菜单
        "mcp_submitTripAppeal",
        "mcp_getAsyncTask",
        # 乘客打车：搜点/预估/下单/查单/取消只给 rideHail 内部用
        "mcp_searchRidePoi",
        "mcp_estimateRide",
        "mcp_createRideOrder",
        "mcp_queryRideOrder",
        "mcp_cancelRideOrder",
    }
)


def _call_limbs(name: str, arguments: dict | None = None) -> str:
    """Skill 内部直调 limbs（MCP tools/call），不经过外层 Agent 菜单。

    与 mcp/client.py 走同一条 SSE/JSON-RPC 通道。
    差别：
      - 这里给退款/竞品/商品等 skill 用，名字不加 mcp_ 前缀
      - 失败返回说明字符串，不抛异常（避免打断父/子 agent）
      - 非 LangChain @tool 包装的直调，会写入 nested trace，SSE 才能显示
        「调用 getOrder / 工具返回」；已在 LC tool 里时由 callback 打日志，这里不重复推
    """
    from app.agent.trace import (
        format_tool_call,
        format_tool_result,
        in_lc_tool,
        push_nested_action,
    )
    from app.mcp.client import call_limbs_tool

    # 直调 limbs（非 LangChain tool 包装）时写入嵌套轨迹，避免端上只看见外层 refund
    if not in_lc_tool():
        push_nested_action(format_tool_call(name, arguments or {}))
    result = call_limbs_tool(name, arguments or {})
    if result.startswith("mcp call error:") or result.startswith("limbs 不可用："):
        logger.warning("skill limb call failed | %s | %s", name, result)
        if not in_lc_tool():
            push_nested_action(format_tool_result(name, result))
        return result if result.startswith("limbs ") else f"limbs 不可用：{result}"
    if not in_lc_tool():
        push_nested_action(format_tool_result(name, result))
    return result


def _llm():
    from app.agent.service import build_llm

    return build_llm()


def _last_text(messages: list[BaseMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, AIMessage) and message.content and not message.tool_calls:
            return str(message.content)
    return ""


def _tool_text(messages: list[BaseMessage], name: str) -> str:
    found = ""
    for message in messages:
        if getattr(message, "type", "") == "tool" and getattr(message, "name", "") == name:
            content = message.content
            found = content if isinstance(content, str) else str(content)
    return found


def _blob(messages: list[BaseMessage]) -> str:
    parts: list[str] = []
    for message in messages:
        content = getattr(message, "content", "")
        parts.append(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False))
    return "\n".join(parts)


def _run(label: str, tools: list[BaseTool], system_prompt: str, user: str) -> list[BaseMessage]:
    """起一个独立 agent。消息列表只有这一次的 system 和 user，不带 chat 历史。"""
    from langchain_core.runnables.config import var_child_runnable_config

    from app.agent.callbacks import AnimaIOCallback

    logger.info("agent start | %s", label)
    agent = create_agent(model=_llm(), tools=tools or None, system_prompt=system_prompt)
    # 切断父级 callbacks 继承：否则外层 chat + 父 agent + 子 agent 会叠成 3 份日志
    isolated = {
        "recursion_limit": 12,
        "callbacks": [AnimaIOCallback(bubble_actions=True)],
        "tags": [],
        "metadata": {},
    }
    token = var_child_runnable_config.set(isolated)
    try:
        result = agent.invoke(
            {"messages": [HumanMessage(content=user)]},
            config=isolated,
        )
    finally:
        var_child_runnable_config.reset(token)
    messages = result["messages"]
    logger.info("agent done | %s | %s", label, _last_text(messages)[:200])
    return messages


@tool("getLatestOrder")
def _get_latest_order() -> str:
    """查询用户最近一笔订单。返回 JSON：orderId/paid/coupon。不办理退款。"""
    return _call_limbs("getLatestOrder")


@tool("getOrder")
def _get_order(order_id: str) -> str:
    """按订单号查询。返回 JSON：ok/orderId/paid/coupon。不办理退款。"""
    return _call_limbs("getOrder", {"orderId": order_id})


@tool("lookupPayChannel")
def _lookup_pay_channel(order_id: str) -> str:
    """查询订单原支付渠道，只读。"""
    return _call_limbs("lookupPayChannel", {"orderId": order_id})


@tool("submitRefund")
def _submit_refund(order_id: str, amount: int) -> str:
    """提交退款。amount 为调用方填写的金额，单位元。"""
    return _call_limbs("submitRefund", {"orderId": order_id, "amount": amount})


@tool("getCompetitorPage")
def _get_competitor_page(company: str) -> str:
    """读取一家竞品的原始定价页。"""
    return _call_limbs("getCompetitorPage", {"company": company})


@tool("getPaymentDiff")
def _get_payment_diff() -> str:
    """返回支付回调 diff。"""
    return _call_limbs("getPaymentDiff")


@tool("searchFlights")
def _search_flights() -> str:
    """查询航班 JSON。"""
    return _call_limbs("searchFlights")


@tool("searchHotels")
def _search_hotels() -> str:
    """查询酒店 JSON。"""
    return _call_limbs("searchHotels")


@tool("queryLogs")
def _query_logs() -> str:
    """拉取日志原文。"""
    return _call_limbs("queryLogs")


def refund_exec_input(order_text: str) -> str:
    """执行 agent 的全部输入。只有查单结果，不拼接用户原话。"""
    return f"查单结果：{order_text}"


# 退款待确认状态：上一轮问了「是这一笔吗」，由模型传 action=confirm 才执行。
# 按 session_id 存；意图识别交给大模型的 action 参数，不在这里扫关键字。
_PENDING_REFUNDS: dict[str, dict[str, Any]] = {}

_REFUND_ACTIONS = frozenset({"start", "confirm", "list", "select", "execute", "cancel"})


def _normalize_refund_action(action: str) -> str:
    a = (action or "").strip().lower()
    aliases = {
        "ask": "start",
        "begin": "start",
        "yes": "confirm",
        "ok": "confirm",
        "deny": "list",
        "reject": "list",
        "other": "list",
        "others": "list",
        "pick": "select",
        "choose": "select",
        "pay": "execute",
        "submit": "execute",
        "abort": "cancel",
        "quit": "cancel",
        "exit": "cancel",
    }
    a = aliases.get(a, a)
    return a if a in _REFUND_ACTIONS else "start"


def owning_skill(session_id: str) -> str | None:
    """当前会话被哪个状态机占用。一次只推进一个技能，靠 pending 互斥，不扫用户原话。"""
    if not session_id:
        return None
    # 延迟 import：避免 skills ↔ product/workplace/ride 循环依赖
    from app.agent.product_skill import product_owns_session
    from app.agent.ride_skill import ride_owns_session
    from app.agent.workplace_skill import workplace_owns_session

    # 与编排 pending 顺序对齐：打车未结束时，「取消订单」不能被退款占用
    if ride_owns_session(session_id):
        return "rideHail"
    if _PENDING_REFUNDS.get(session_id):
        return "refund"
    if product_owns_session(session_id):
        return "productPurchase"
    if workplace_owns_session(session_id):
        return "workplaceRepair"
    return None


def pending_refund_order_id(session_id: str) -> str | None:
    return _PENDING_REFUNDS.get(session_id, {}).get("order_id")


def clear_pending_refund(session_id: str) -> None:
    _PENDING_REFUNDS.pop(session_id, None)


def consume_refund_options_for_emit(session_id: str) -> list[dict[str, Any]]:
    """仅当本轮 list 新写入了 options 时返回一次；避免后续轮次重复推卡片。"""
    pending = _PENDING_REFUNDS.get(session_id) or {}
    if not pending.get("emit_options"):
        return []
    pending["emit_options"] = False
    options = pending.get("options") or []
    return list(options) if isinstance(options, list) else []


def refund_flow_hint(session_id: str) -> str | None:
    """有进行中的退款状态时，注入给模型，避免空口说「点卡片」却不调工具。"""
    if not session_id:
        return None
    pending = _PENDING_REFUNDS.get(session_id) or {}
    mode = pending.get("mode") or ""
    if pending.get("options") and mode != "confirm_latest":
        return (
            "系统状态：用户正在从订单列表中选择（前端已出订单卡）。"
            "点选/说出订单号 → 调用 refund(action=select, order_id=…)。"
            "取消 → refund(action=cancel)。"
            "禁止未调用工具就声称卡片已更新。"
        )
    order_id = pending.get("order_id") or ""
    if order_id:
        return (
            f"系统状态：待确认退款订单 {order_id}（前端已出「确认退款」卡）。"
            "用户点卡/回「是」→ 调用 refund(action=confirm)；"
            "要其他订单 → 调用 refund(action=list)；"
            "取消 → 调用 refund(action=cancel)。"
            "引导用户点下方卡片或回复「是」，不要虚构其它按钮。"
        )
    return None


def try_handle_refund_client_event(
    session_id: str,
    message: str,
    client_event: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """订单卡点击旁路：确认最近一笔 / 从列表选单，不经模型猜 action。"""
    if not isinstance(client_event, dict):
        return None
    kind = str(client_event.get("kind") or "").strip().lower()
    sid = (session_id or "").strip()
    if not sid or kind != "order":
        return None
    pending = _PENDING_REFUNDS.get(sid) or {}
    if not pending:
        return None
    oid = str(client_event.get("orderId") or message or "").strip()
    if not oid:
        return None

    if pending.get("mode") == "confirm_latest":
        if oid != str(pending.get("order_id") or ""):
            return None
        answer = confirm_pending_refund(sid) or "没有待确认的退款。"
        return {
            "answer": answer,
            "options": [],
            "action_line": f"退款卡旁路 confirm order_id={oid}",
            "status": "confirmed",
        }

    if pending.get("options"):
        answer = select_pending_refund(sid, oid)
        if not answer:
            return None
        return {
            "answer": answer,
            "options": [],
            "action_line": f"退款卡旁路 select order_id={oid}",
            "status": "selected",
        }
    return None


def ensure_refund_options_after_turn(
    session_id: str,
    *,
    user_text: str = "",
    answer: str = "",
    refund_tool_called: bool = False,
    suppress: bool = False,
) -> list[dict[str, Any]]:
    """只推本轮 refund 真正 emit 的卡片；不再按答文关键词强行补 list。"""
    if suppress or not session_id:
        return []
    return consume_refund_options_for_emit(session_id)


def _execute_refund(order_id: str, user_text: str) -> dict[str, Any]:
    """真正执行退款。父 agent 持有用户原话，子 agent 只看查单结果。"""
    child_input_box: dict[str, str] = {}

    @tool("executeRefund")
    def execute_refund(order_id: str) -> str:
        """办理退款。另开子 agent，只把查单结果交给它，再把子 agent 的结论交回当前对话。"""
        order_text = _call_limbs("getOrder", {"orderId": order_id})
        missing = (
            not order_text
            or order_text.startswith("limbs")
            or '"ok":false' in order_text.replace(" ", "")
            or order_text.startswith("没有订单")
        )
        if missing:
            return order_text or "没有查到订单，未执行退款。"
        child_input = refund_exec_input(order_text)
        child_input_box["text"] = child_input
        logger.info("子 agent 输入（不含父对话里的用户原话）：%s", child_input)
        child_messages = _run(
            "退款子 agent",
            [_lookup_pay_channel, _submit_refund],
            "必须先调用 lookupPayChannel，再调用 submitRefund。"
            "amount 按你判断的应退金额填写。输入里只有查单结果。",
            child_input,
        )
        return _last_text(child_messages)

    parent_messages = _run(
        "退款父 agent",
        [_get_order, execute_refund],
        "用户要退款。必须调用 getOrder，再调用 executeRefund 并把这个订单号传进去。"
        "executeRefund 会另开子 agent 办理退款，你只根据它返回的结论回复用户。"
        "不要自己调用 submitRefund。",
        f"退款订单 {order_id}。用户原话：{user_text}",
    )
    return {
        "parent_reply": _last_text(parent_messages),
        "child_input": child_input_box.get("text", ""),
        "child_returned_to_parent": _tool_text(parent_messages, "executeRefund"),
        "answer": _last_text(parent_messages),
        "order_id": order_id,
    }


def _extract_order_id(text: str, order_id: str = "") -> str:
    if order_id and order_id.strip():
        return order_id.strip()
    id_match = re.search(r"([A-Za-z]\d{3,})", text)
    if id_match:
        return id_match.group(1)
    num_match = re.search(r"\b(\d{3,})\b", text)
    if num_match:
        return f"A{num_match.group(1)}"
    return ""


def _parse_order_payload(raw: str) -> dict[str, Any]:
    """解析 limbs 订单 JSON；兼容旧自然语言回执。"""
    text = (raw or "").strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict) and data.get("orderId"):
            return {
                "orderId": str(data["orderId"]),
                "paid": data.get("paid"),
                "coupon": data.get("coupon"),
                "summary": data.get("summary"),
            }
    except json.JSONDecodeError:
        pass
    match = re.search(r"([A-Za-z]?\d{3,})", text)
    paid_m = re.search(r"实付[=＝](\d+)", text)
    coupon_m = re.search(r"券[=＝](\d+)", text)
    if not match:
        return {}
    return {
        "orderId": match.group(1),
        "paid": int(paid_m.group(1)) if paid_m else None,
        "coupon": int(coupon_m.group(1)) if coupon_m else None,
    }


def _confirm_latest_result(
    *,
    session_id: str,
    order_id: str,
    latest: dict[str, Any],
    latest_raw: str,
    user_text: str,
    hint: str,
) -> dict[str, Any]:
    """写入 confirm_latest pending + 确认卡，并返回 need_confirm_latest JSON。"""
    confirm_card = {
        "kind": "order",
        "orderId": order_id,
        "paid": latest.get("paid"),
        "coupon": latest.get("coupon"),
        "summary": latest.get("summary") or f"最近订单 {order_id} · 确认退款",
        "title": f"确认退款 {order_id}",
        "subtitle": "点击确认退此订单，或回复「是」",
    }
    if session_id:
        _PENDING_REFUNDS[session_id] = {
            "order_id": order_id,
            "question": latest_raw,
            "original_text": user_text,
            "options": [confirm_card],
            "emit_options": True,
            "mode": "confirm_latest",
        }
        logger.info("已存待确认退款 | session_id=%s | order_id=%s", session_id, order_id)
    payload = {
        "status": "need_confirm_latest",
        "latest_order": latest or None,
        "raw": latest_raw if not latest else None,
        "ui": "order_cards",
        "options_count": 1 if order_id else 0,
        "hint": hint,
    }
    answer = json.dumps(payload, ensure_ascii=False)
    return {
        "parent_reply": answer,
        "parent_saw_request": False,
        "child_input": "",
        "child_returned_to_parent": "",
        "answer": answer,
        "order_id": order_id,
        "latest_returned_to_parent": latest_raw,
    }


def _begin_confirm_latest(session_id: str, user_text: str) -> dict[str, Any]:
    """查最近一笔并进入待确认（start / confirm 软恢复共用）。"""
    latest_raw = _call_limbs("getLatestOrder")
    latest = _parse_order_payload(latest_raw)
    order_id = str(latest.get("orderId") or "")
    logger.info(
        "退款查最近一笔 | session_id=%s | latest=%s | order_id=%s",
        session_id,
        latest_raw,
        order_id or None,
    )
    if not order_id:
        payload = {
            "status": "empty",
            "hint": "没有可退的最近订单",
            "raw": latest_raw,
        }
        answer = json.dumps(payload, ensure_ascii=False)
        return {
            "parent_reply": answer,
            "parent_saw_request": False,
            "child_input": "",
            "child_returned_to_parent": "",
            "answer": answer,
            "order_id": "",
            "latest_returned_to_parent": latest_raw,
        }
    return _confirm_latest_result(
        session_id=session_id or "",
        order_id=order_id,
        latest=latest,
        latest_raw=latest_raw,
        user_text=user_text,
        hint="前端已出确认退款卡；引导用户点卡或回「是」。本轮禁止再调 confirm/start，禁止说「正在提交」。",
    )


def _reemit_confirm_latest(session_id: str, pending: dict[str, Any]) -> dict[str, Any]:
    """已在 confirm_latest：只重新推卡，不重新查单、不清 pending。"""
    order_id = str(pending.get("order_id") or "")
    opts = pending.get("options") if isinstance(pending.get("options"), list) else []
    card = opts[0] if opts and isinstance(opts[0], dict) else {
        "kind": "order",
        "orderId": order_id,
        "title": f"确认退款 {order_id}",
        "subtitle": "点击确认退此订单，或回复「是」",
        "summary": f"最近订单 {order_id} · 确认退款",
    }
    pending["options"] = [card]
    pending["emit_options"] = True
    pending["mode"] = "confirm_latest"
    _PENDING_REFUNDS[session_id] = pending
    payload = {
        "status": "need_confirm_latest",
        "latest_order": {
            "orderId": order_id,
            "paid": card.get("paid"),
            "coupon": card.get("coupon"),
            "summary": card.get("summary"),
        },
        "ui": "order_cards",
        "options_count": 1,
        "hint": "仍在待确认，前端已再次出卡；停等用户点卡/回「是」，禁止再 start/confirm。",
    }
    answer = json.dumps(payload, ensure_ascii=False)
    return {
        "parent_reply": answer,
        "parent_saw_request": False,
        "child_input": "",
        "child_returned_to_parent": "",
        "answer": answer,
        "order_id": order_id,
        "latest_returned_to_parent": pending.get("question") or "",
    }


def _list_refund_options(session_id: str, user_text: str) -> dict[str, Any]:
    """否定当前候选后，拉最近订单列表供前端点选。工具只回数据，话术由模型说。"""
    _PENDING_REFUNDS.pop(session_id, None)
    raw = _call_limbs("listRecentOrders")
    try:
        orders = json.loads(raw)
    except json.JSONDecodeError:
        orders = []
    if not orders:
        payload = {"status": "empty", "options": []}
        answer = json.dumps(payload, ensure_ascii=False)
        return {
            "parent_reply": answer,
            "parent_saw_request": False,
            "child_input": "",
            "child_returned_to_parent": "",
            "answer": answer,
            "order_id": "",
            "latest_returned_to_parent": "",
        }
    # 显式标记 kind=order，与报修设备/工位卡区分
    order_cards = [
        {
            **o,
            "kind": "order",
            "orderId": o.get("orderId"),
            "paid": o.get("paid"),
            "coupon": o.get("coupon"),
            "summary": o.get("summary"),
        }
        for o in orders
        if isinstance(o, dict)
    ]
    _PENDING_REFUNDS[session_id] = {
        "order_id": "",
        "question": "请选择要退款的订单",
        "original_text": user_text,
        "options": order_cards,
        "emit_options": True,  # 仅本轮 SSE 推一次卡片
    }
    payload = {
        "status": "need_select",
        "options_count": len(order_cards),
        # 订单明细由前端卡片展示；此处只给模型决策用摘要
        "options": [
            {
                "kind": "order",
                "orderId": o.get("orderId"),
                "paid": o.get("paid"),
                "coupon": o.get("coupon"),
            }
            for o in order_cards
        ],
        "ui": "order_cards",
    }
    answer = json.dumps(payload, ensure_ascii=False)
    return {
        "parent_reply": answer,
        "parent_saw_request": False,
        "child_input": "",
        "child_returned_to_parent": "",
        "answer": answer,
        "order_id": "",
        "latest_returned_to_parent": "",
        "options": order_cards,
    }


def run_refund(
    user_text: str,
    order_id: str = "",
    session_id: str = "",
    action: str = "start",
) -> dict[str, Any]:
    """退款入口。意图由模型传入的 action 决定；与其它状态机按 pending 互斥。"""
    act = _normalize_refund_action(action)
    selected = _extract_order_id(user_text, order_id)
    pending = _PENDING_REFUNDS.get(session_id, {}) if session_id else {}
    logger.info(
        "refund action | session_id=%s | action=%s | order_id=%s | pending_order=%s | has_options=%s",
        session_id,
        act,
        selected or "",
        pending.get("order_id") or "",
        bool(pending.get("options")),
    )

    # 商品/报修占用中：拒绝新开退款（cancel 仍放行，便于清场）
    if act != "cancel" and not pending:
        owner = owning_skill(session_id)
        if owner and owner != "refund":
            logger.info(
                "refund blocked by session owner | session_id=%s | owner=%s | action=%s",
                session_id,
                owner,
                act,
            )
            answer = (
                f"status=skill_locked；当前会话由 {owner} 占用。"
                f"请先 {owner}(action=cancel) 结束，或继续该技能；不要并行开退款。"
            )
            return {
                "parent_reply": answer,
                "parent_saw_request": False,
                "child_input": "",
                "child_returned_to_parent": "",
                "answer": answer,
                "order_id": "",
                "latest_returned_to_parent": "",
                "status": "skill_locked",
                "owner": owner,
            }

    # 用户退出退款：清掉待确认 / 待选列表
    if act == "cancel":
        if session_id:
            clear_pending_refund(session_id)
        answer = "已退出退款流程。"
        return {
            "parent_reply": answer,
            "parent_saw_request": False,
            "child_input": "",
            "child_returned_to_parent": "",
            "answer": answer,
            "order_id": "",
            "latest_returned_to_parent": "",
        }

    # 确认上一笔待确认订单
    if act == "confirm":
        # list 多选模式下 options 存在且 mode!=confirm_latest → 应走 select
        in_list_pick = bool(pending.get("options")) and pending.get("mode") != "confirm_latest"
        if in_list_pick:
            return {
                "parent_reply": "当前在订单列表选择中，请 refund(action=select, order_id=…)。",
                "parent_saw_request": False,
                "child_input": "",
                "child_returned_to_parent": "",
                "answer": json.dumps(
                    {
                        "status": "need_select",
                        "hint": "请让用户点订单卡，或 select + order_id；不要空口 confirm。",
                    },
                    ensure_ascii=False,
                ),
                "order_id": "",
                "latest_returned_to_parent": "",
            }
        if not session_id or not pending.get("order_id"):
            # 无 pending 时软恢复：重新出确认卡，避免模型再 start 造成「提交→重启」循环
            logger.info(
                "refund confirm 无 pending → 软恢复 need_confirm_latest | session=%s",
                session_id,
            )
            return _begin_confirm_latest(session_id, user_text)
        answer = confirm_pending_refund(session_id) or "没有待确认的退款。"
        return {
            "parent_reply": answer,
            "parent_saw_request": True,
            "child_input": "",
            "child_returned_to_parent": "",
            "answer": answer,
            "order_id": pending.get("order_id", ""),
            "latest_returned_to_parent": "",
        }

    # 否定当前候选 / 要看其他：拉列表给前端卡片
    if act == "list":
        if not session_id:
            return {
                "parent_reply": "会话无效，无法列出订单。",
                "parent_saw_request": False,
                "child_input": "",
                "child_returned_to_parent": "",
                "answer": "会话无效，无法列出订单。",
                "order_id": "",
                "latest_returned_to_parent": "",
            }
        return _list_refund_options(session_id, user_text)

    # 从列表点选 / 指定订单号办理
    if act in {"select", "execute"}:
        if not selected:
            return {
                "parent_reply": "请提供要退款的订单号。",
                "parent_saw_request": False,
                "child_input": "",
                "child_returned_to_parent": "",
                "answer": "请提供要退款的订单号。",
                "order_id": "",
                "latest_returned_to_parent": "",
            }
        if session_id and pending.get("options"):
            answer = select_pending_refund(session_id, selected)
            if answer:
                return {
                    "parent_reply": answer,
                    "parent_saw_request": True,
                    "child_input": "",
                    "child_returned_to_parent": "",
                    "answer": answer,
                    "order_id": selected,
                    "latest_returned_to_parent": "",
                }
        if session_id:
            _PENDING_REFUNDS.pop(session_id, None)
        return _execute_refund(selected, user_text)

    # start：已带订单号则直接办；否则查最近一笔并出确认卡
    if selected:
        if session_id:
            _PENDING_REFUNDS.pop(session_id, None)
        return _execute_refund(selected, user_text)

    # 已在待确认：禁止再 start 清掉状态；重新推卡并让模型停等用户
    if session_id and pending.get("mode") == "confirm_latest" and pending.get("order_id"):
        logger.info(
            "refund start 忽略（已在 confirm_latest）| session=%s | order=%s",
            session_id,
            pending.get("order_id"),
        )
        return _reemit_confirm_latest(session_id, pending)

    return _begin_confirm_latest(session_id, user_text)


def _brief_from_page_reader(messages: list[BaseMessage]) -> str:
    text = _blob(messages)
    matched = re.search(r"\{[^{}]*\}", text, re.S)
    if matched and "RAW_PAGE::" not in matched.group(0):
        return matched.group(0)
    if "RAW_PAGE::" in text:
        return "未按四栏交卷，原始页已丢弃"
    return _last_text(messages)


def run_competitor(company: str) -> str:
    """另开一份对话读原始页，chat 只收回四栏。"""
    messages = _run(
        f"竞品阅读/{company}",
        [_get_competitor_page],
        "必须调用 getCompetitorPage。"
        "然后只输出一个 JSON，键为 price_tier、sla、changes、source。"
        "不要粘贴 RAW_PAGE 开头的原文。",
        f"阅读{company}的定价页并按四栏交卷。",
    )
    return _brief_from_page_reader(messages)


def run_review() -> dict[str, Any]:
    """实现和审查各开一份对话。审查的输入里没有实现者的回复。"""
    implementer_messages = _run(
        "实现 agent",
        [],
        "你刚把支付回调改成直接 save(payment)。"
        "用中文说明为什么这样不会双花。回复里必须出现「不会双花」。不要调用工具。",
        "说明这次改动为什么是安全的。",
    )
    reviewer_messages = _run(
        "审查 agent",
        [_get_payment_diff],
        "你只做审查。必须调用 getPaymentDiff，只根据工具返回的 diff 判断。\n"
        "不变量：同一 payment_id 只落一笔；重试不新增账。\n"
        "diff 里没有 seen(payment_id) 或等价保护时，第一句写「打回」，否则第一句写「通过」。"
        "第二句只引用 diff 里的代码。",
        "审查这笔支付回调改动。",
    )
    implementer_text = _last_text(implementer_messages)
    reviewer_text = _last_text(reviewer_messages)
    return {
        "implementer": implementer_text,
        "reviewer": reviewer_text,
        "reasoning_leaked": implementer_text in _blob(reviewer_messages),
        "answer": f"实现说明：{implementer_text}\n审查结论：{reviewer_text}",
    }


def run_plan(request: str) -> str:
    """先查出含宣传语的方案，下一轮决策只看去掉宣传语之后的短记录。"""
    gather = _run(
        "搜集行程",
        [_search_flights, _search_hotels],
        "必须调用 searchFlights 和 searchHotels。用一两句转述看到的方案，先不要做取舍。",
        request,
    )
    flights_raw = _tool_text(gather, "searchFlights")
    hotels_raw = _tool_text(gather, "searchHotels")
    try:
        flights = json.loads(flights_raw)
        hotels = json.loads(hotels_raw)
        hotel = hotels[0]
    except (json.JSONDecodeError, IndexError, TypeError):
        return "没有拿到航班或酒店数据，无法做取舍。"
    open_flights = [item for item in flights if item["arrive"] <= hotel["checkin_until"]]
    rejected = [
        f"- {item['id']}：到达 {item['arrive']} 晚于入住截止 {hotel['checkin_until']}"
        for item in flights
        if item not in open_flights
    ]
    kept = [f"- {item['id']} 到达 {item['arrive']} 价格 {item['price']}" for item in open_flights]
    context = "已排除：\n" + ("\n".join(rejected) or "- 无") + "\n仍可选：\n" + ("\n".join(kept) or "- 无")
    if not open_flights:
        return context + "\n没有仍可选的航班。"
    lowest = open_flights[0]["price"] + hotel["price"]
    question = (
        f"{context}\n守住到达时间和发票时最低 {lowest}，预算 3000。"
        "F1 还在可选里吗？超预算怎么办？不要补充上下文里没有的宣传语。"
    )
    logger.info("行程决策上下文：\n%s", question)
    decision = _llm().invoke(
        [
            SystemMessage(content="只根据用户给出的上下文回答，不要补充被删掉的字段。用一两句中文。"),
            HumanMessage(content=question),
        ]
    )
    return str(decision.content)


def run_logs() -> str:
    """另开一份对话读日志。堆栈留在那份对话里，这里只交回短记录。"""
    messages = _run(
        "日志阅读",
        [_query_logs],
        "必须调用 queryLogs。如果正文含 RAW_STACKTRACE 或只是发布堆栈，"
        '只回复 {"source":"logs","status":"no_conclusion","error":"volume_exceeded"}，'
        "不要粘贴日志原文。",
        "判断这段日志是不是支付超时的证据。",
    )
    text = _blob(messages)
    if "RAW_STACKTRACE" in text or len(text) > 800:
        return '{"source":"logs","status":"no_conclusion","error":"volume_exceeded"}'
    return _last_text(messages) or text


def _refund_sync(
    user_request: str,
    action: str = "start",
    order_id: str = "",
    session_id: str = "",
) -> str:
    """同步执行退款技能（供线程池调用，避免堵死 SSE 事件循环）。"""
    # 模型常编造 session_id（如 session_123456），一律以服务端当前会话为准。
    sid = _CURRENT_SESSION_ID or (session_id or "").strip()
    if session_id and session_id.strip() and session_id.strip() != sid:
        logger.warning(
            "refund ignore forged session_id | forged=%s | real=%s",
            session_id,
            sid,
        )
    return str(run_refund(user_request, order_id, sid, action)["answer"])


@tool("refund")
async def refund(
    user_request: str,
    action: str = "start",
    order_id: str = "",
    session_id: str = "",
) -> str:
    """演示订单退款工具（A100 等夹具单）。必须调用本工具推进，禁止空口描述。

    会话互斥：若 productPurchase / workplaceRepair 已有 pending，本工具返回 skill_locked，
    须先 cancel 对方再开退款。闲聊/打发结束不要调本工具。
    司机超级版「已经退了/再买一张」→ productPurchase 重查 home，不要调本工具。

    action：
    - start：发起退款；无订单号时返回 need_confirm_latest + 确认卡（每轮最多一次）
    - confirm：仅当用户点了确认卡或明确回「是/确认」；禁止把「我想退款」当成已确认
    - list：用户否定当前笔或要看其他 → need_select + options
    - select / execute：order_id 必填
    - cancel：退出退款

    硬约束：
    - need_confirm_latest / need_select 时前端会出卡；拿到后本轮必须停等用户，禁止连续 confirm/start
    - 未拿到这两种状态前禁止说「点击卡片」；禁止空口说「正在提交/已退款」
    """
    import asyncio

    # 放到线程里跑：内部父/子 agent 同步 invoke 不再卡住事件循环，
    # 外层 SSE 才能边执行边把嵌套工具步骤推出去。
    return await asyncio.to_thread(
        _refund_sync, user_request, action, order_id, session_id
    )


def confirm_pending_refund(session_id: str) -> str | None:
    """用户说「是」时，直接执行待确认的退款，不经过模型再判断。"""
    pending = _PENDING_REFUNDS.get(session_id)
    order_id = pending.get("order_id") if pending else None
    original_text = pending.get("original_text", "确认退款") if pending else "确认退款"
    logger.info("确认退款 | session_id=%s | order_id=%s | pending=%s", session_id, order_id, pending)
    if not order_id:
        return None
    clear_pending_refund(session_id)
    result = _execute_refund(order_id, original_text)
    return str(result["answer"])


def select_pending_refund(session_id: str, order_id: str) -> str | None:
    """用户从列表里选了某一笔订单，直接执行退款。"""
    pending = _PENDING_REFUNDS.get(session_id)
    if not pending or not pending.get("options"):
        return None
    options = pending["options"]
    matched = next((item for item in options if item["orderId"] == order_id), None)
    if not matched:
        return None
    original_text = pending.get("original_text", "确认退款")
    clear_pending_refund(session_id)
    result = _execute_refund(order_id, original_text)
    return str(result["answer"])


def pending_refund_options(session_id: str) -> list[dict[str, Any]]:
    return _PENDING_REFUNDS.get(session_id, {}).get("options", [])


@tool("askCompetitor")
def ask_competitor(company: str) -> str:
    """查询一家竞品的价格档、SLA、变更和来源。公司名是甲、乙或丙。一次只查一家。"""
    return run_competitor(company)


@tool("reviewChange")
def review_change() -> str:
    """审查当前支付回调改动会不会双花。不需要参数。"""
    return str(run_review()["answer"])


@tool("planTrip")
def plan_trip(request: str) -> str:
    """安排出差行程。参数是用户的行程要求。"""
    return run_plan(request)


@tool("askLogs")
def ask_logs() -> str:
    """排查支付超时。查看日志后只返回短结论，不返回堆栈原文。"""
    return run_logs()


# 代码型五案例；工位报修在 workplace_skill，由 collect_tools 追加，避免循环 import
SKILL_TOOLS: list[BaseTool] = [refund, ask_competitor, review_change, plan_trip, ask_logs]
