"""
对话外层编排：硬路由分发到四条竖线。

ReAct 只出现在「工具」与「多标签里的工具任务」内部，不再当全局路由器。

路径：
  chitchat  — 直连 LLM，无工具
  knowledge — 知识注入后直连 LLM，无工具
  tool      — 过滤后的工具子集上跑 ReAct
  mixed     — 先知识注入，再在工具子集上跑 ReAct（带任务依赖计划）
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage

from app.agent.context_inject import build_retrieval_hints
from app.agent.query_pipeline import PreparedQuery, prepare_query
from app.agent.skill_router import (
    LABEL_CHITCHAT,
    LABEL_KNOWLEDGE,
    LABEL_MIXED,
    LABEL_PRODUCT,
    LABEL_REFUND,
    LABEL_WORKPLACE,
    RoutePlan,
    route_skills,
)
from app.agent.task_planner import build_task_plan
from app.core.config import settings

logger = logging.getLogger(__name__)

PathName = Literal["chitchat", "knowledge", "tool", "mixed"]

# 各工具竖线允许出现在 ReAct 菜单里的工具名
_TOOL_ALLOW: dict[str, set[str]] = {
    LABEL_REFUND: {"refund"},
    LABEL_WORKPLACE: {"workplaceRepair", "workplace_repair"},
    LABEL_PRODUCT: {"productPurchase", "product_purchase"},
}

CHITCHAT_PROMPT = """你是 Dawn 助手。本轮为闲聊/非业务路径：直接用中文简洁回复，不要调用任何工具。"""

KNOWLEDGE_PROMPT = """你是 Dawn 知识问答助手。本轮只依据已注入的「知识库参考/记忆」回答。
不要调用工具。若出现「低置信」提示，须承认依据不足，禁止编造条款。"""

TOOL_PROMPT = """你是 Dawn 工具技能助手。本轮在指定工具子集内用 ReAct 完成业务动作。
缺必填参数时先向用户澄清，不要盲调。禁止编造工具未返回的事实。
工具返回 JSON 时：对用户说话即可；卡片类 UI 已由前端渲染时，只一句引导。"""

MIXED_PROMPT = """你是 Dawn 多技能编排助手。系统已给出任务依赖计划与知识检索结果。
按 depends_on 顺序推进：先无依赖任务，再下游任务。
知识部分优先用已注入证据；工具部分在允许的工具内调用，缺参先澄清。
最后按任务分点组织回答并标注来源（知识/工具）。"""


@dataclass
class TurnPlan:
    path: PathName
    prepared: PreparedQuery
    route: RoutePlan
    system_prompt: str
    use_react: bool
    skip_kb: bool
    allowed_tool_names: set[str] = field(default_factory=set)
    hints: list[str] = field(default_factory=list)


def _pending_override(session_id: str) -> str | None:
    """进行中的状态机强制走对应工具竖线。"""
    try:
        from app.agent.product_skill import product_flow_hint
        from app.agent.skills import refund_flow_hint
        from app.agent.workplace_skill import workplace_owns_session

        if refund_flow_hint(session_id):
            return LABEL_REFUND
        if product_flow_hint(session_id):
            return LABEL_PRODUCT
        if workplace_owns_session(session_id):
            return LABEL_WORKPLACE
    except Exception as exc:  # noqa: BLE001
        logger.warning("pending override check failed: %s", exc)
    return None


def resolve_path(route: RoutePlan, *, pending_label: str | None = None) -> PathName:
    if pending_label:
        return "tool"
    labels = set(route.labels)
    if route.primary == LABEL_MIXED or (
        LABEL_KNOWLEDGE in labels and any(x.startswith("tool_") for x in labels)
    ):
        return "mixed"
    if any(x.startswith("tool_") for x in labels) or route.primary.startswith("tool_"):
        return "tool"
    if route.primary == LABEL_KNOWLEDGE or LABEL_KNOWLEDGE in labels:
        return "knowledge"
    return "chitchat"


def allowed_tools_for(route: RoutePlan, *, pending_label: str | None = None) -> set[str]:
    names: set[str] = set()
    labels = set(route.labels)
    if pending_label:
        names |= _TOOL_ALLOW.get(pending_label, set())
    for lab, allow in _TOOL_ALLOW.items():
        if lab in labels or route.primary == lab:
            names |= allow
    # mixed 也可能只有知识+一个工具
    if route.primary == LABEL_MIXED:
        for lab, allow in _TOOL_ALLOW.items():
            if lab in labels:
                names |= allow
    return names


def filter_tools(all_tools: list[Any], allowed: set[str]) -> list[Any]:
    if not allowed:
        return []
    return [t for t in all_tools if getattr(t, "name", None) in allowed]


def plan_turn(
    *,
    message: str,
    session_id: str,
    userid: str,
    history: list[Any],
    history_snippets: list[str] | None = None,
) -> TurnPlan:
    prepared = prepare_query(message, history_snippets=history_snippets or [])
    route_text = prepared.cleaned or prepared.original or message

    if settings.skill_router_enabled:
        route = route_skills(route_text)
        route = build_task_plan(route_text, route)
    else:
        route = RoutePlan(
            labels=[LABEL_KNOWLEDGE],
            primary=LABEL_KNOWLEDGE,
            confidence=0.5,
            reason="router_disabled",
        )

    pending = _pending_override(session_id)
    if pending:
        route.labels = sorted(set(route.labels) | {pending, LABEL_MIXED})
        route.primary = LABEL_MIXED if LABEL_KNOWLEDGE in route.labels else pending
        route.reason = f"{route.reason};pending={pending}"
        route = build_task_plan(route_text, route)

    path = resolve_path(route, pending_label=pending)
    skip_kb = path == "chitchat"
    use_react = path in ("tool", "mixed")
    allowed = allowed_tools_for(route, pending_label=pending) if use_react else set()

    hints = build_retrieval_hints(
        userid=userid,
        message=route_text,
        retrieval_query=prepared.retrieval_query,
        skip_kb=skip_kb,
    )

    if path == "chitchat":
        system_prompt = CHITCHAT_PROMPT
    elif path == "knowledge":
        system_prompt = KNOWLEDGE_PROMPT
    elif path == "mixed":
        system_prompt = MIXED_PROMPT + "\n\n" + route.system_hint()
    else:
        system_prompt = TOOL_PROMPT + "\n\n" + route.system_hint()

    # 状态机提示挂到 system
    try:
        from app.agent.product_skill import product_flow_hint
        from app.agent.skills import refund_flow_hint

        rh = refund_flow_hint(session_id)
        if rh:
            system_prompt += "\n\n" + rh
        ph = product_flow_hint(session_id)
        if ph:
            system_prompt += "\n\n" + ph
    except Exception:  # noqa: BLE001
        pass

    logger.info(
        "[编排] path=%s primary=%s labels=%s react=%s tools=%s",
        path,
        route.primary,
        route.labels,
        use_react,
        sorted(allowed),
    )
    return TurnPlan(
        path=path,
        prepared=prepared,
        route=route,
        system_prompt=system_prompt,
        use_react=use_react,
        skip_kb=skip_kb,
        allowed_tool_names=allowed,
        hints=hints,
    )


def build_messages(
    turn: TurnPlan,
    history: list[Any],
    message: str,
    *,
    embed_system: bool = True,
) -> list[Any]:
    """组装本竖线输入。

    embed_system=True：直连 LLM（闲聊/知识）时把路径 prompt 放进 messages。
    embed_system=False：ReAct 竖线由 create_agent(system_prompt=...) 注入，避免重复。
    """
    msgs: list[Any] = []
    if embed_system:
        msgs.append(SystemMessage(content=turn.system_prompt))
    msgs.extend(history)
    for hint in turn.hints:
        msgs.append(SystemMessage(content=hint))
    msgs.append(HumanMessage(content=message))
    return msgs
