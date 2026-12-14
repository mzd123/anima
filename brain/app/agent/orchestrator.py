"""
对话外层编排：硬路由分发到四条竖线（行业架构图的「技能/意图路由」节点）。

Java 对照：
  plan_turn   ≈ 一个 Facade / ApplicationService：组装本轮执行计划
  TurnPlan    ≈ 不可变 Command / Context DTO，交给下游执行器
  resolve_path≈ 简单策略表：标签 → 哪条竖线
  filter_tools≈ 按 ACL 过滤 Bean 列表（只把本竖线允许的工具塞进 ReAct）

重要约束：
  ReAct 不是全局路由器！它只出现在 tool / mixed 竖线内部。
  闲聊、纯知识：直连 LLM，不创建工具循环。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage

from app.agent import arch_trace
from app.agent.context_inject import build_retrieval_hints
from app.agent.kb_decompose import decompose_retrieval_queries
from app.agent.query_pipeline import PreparedQuery, light_clean, prepare_query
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
from app.agent.slot_guard import check_slots
from app.agent.task_planner import build_task_plan
from app.core.config import settings

logger = logging.getLogger(__name__)

# 四条竖线名字；Literal ≈ Java enum PathName
PathName = Literal["chitchat", "knowledge", "tool", "mixed"]

# 标签 → 允许进 ReAct 菜单的工具名（≈ 权限矩阵 / ACL）
_TOOL_ALLOW: dict[str, set[str]] = {
    LABEL_REFUND: {"refund"},
    LABEL_WORKPLACE: {"workplaceRepair", "workplace_repair"},
    LABEL_PRODUCT: {"productPurchase", "product_purchase"},
}

# 各竖线的 system 人设（≈ 不同 Handler 的固定说明文案）
CHITCHAT_PROMPT = """你是 Anima 助手。本轮为闲聊/非业务路径：直接用中文简洁回复，不要调用任何工具。"""

KNOWLEDGE_PROMPT = """你是 Anima 知识问答助手。本轮只依据已注入的「知识库参考/记忆」回答。
不要调用工具。若出现「低置信」提示，须承认依据不足，禁止编造条款。"""

TOOL_PROMPT = """你是 Anima 工具技能助手。本轮在指定工具子集内用 ReAct 完成业务动作。
缺业务必填参数（如报修资产）时先向用户澄清；但下列情况禁止反问、必须直接调工具：
- 买超级版/买卡：立刻调用 productPurchase(action=start)；司机编号由服务端自动注入，禁止向用户索要编号或任何环境变量名。
退款：用户说「我想退款」→ 只调 refund(action=start) 一次；若返回 need_confirm_latest，立刻停等用户点卡/回「是」，本轮禁止再调 confirm/start。
禁止编造工具未返回的事实。工具返回 JSON 时：对用户说话即可；卡片类 UI 已由前端渲染时，只一句引导。
工具返回后只追加本轮新结果，禁止把已写过的知识/政策段落再写一遍。"""

MIXED_PROMPT = """你是 Anima 多技能编排助手。系统已给出任务依赖计划与知识检索结果。
按 depends_on 顺序推进：先无依赖任务，再下游任务。
知识部分优先用已注入证据（低置信就如实说依据不足，不要编造）；整轮只写一次知识小节。
工具部分必须实际调用工具（如买超级版 → product_purchase 加载手册后 productPurchase(action=start)），
禁止空口说「工具失败」；司机编号由服务端自动注入，禁止向用户索要。
退款：本轮最多 start 一次；拿到 need_confirm_latest / 确认卡后必须停，等用户点「确认退款」或回「是」再 confirm；禁止把用户原话「我想退款」当成已确认。
工具每返回一次：只补充对应工具小节，禁止重复「退款政策说明」等已写段落。
最后按任务分点组织回答并标注来源（知识/工具）。"""


@dataclass
class TurnPlan:
    """
    本轮执行计划（编排器产出，service 消费）。

    ≈ Java record TurnPlan(...)
      path               — 走哪条竖线
      use_react          — 要不要起工具循环
      use_dag            — mixed 是否走真 DAG 执行器
      allowed_tool_names — ReAct 能看见的工具白名单
      hints              — 已检索好的知识/记忆 System 文本
    """

    path: PathName
    prepared: PreparedQuery
    route: RoutePlan
    system_prompt: str
    use_react: bool
    skip_kb: bool
    use_dag: bool = False
    allowed_tool_names: set[str] = field(default_factory=set)
    hints: list[str] = field(default_factory=list)
    sub_queries: list[str] = field(default_factory=list)
    kb_low_confidence: bool = False


# 工位卡 / 资产卡点选回传（避免被买卡 pending 吞掉）
_SEAT_PICK_RE = re.compile(r"^T\d+-\d{1,2}-\d{1,2}$", re.I)
_ASSET_PICK_RE = re.compile(r"^AST-[A-Z0-9]+$", re.I)


def _looks_like_workplace_pick(text: str) -> bool:
    t = (text or "").strip()
    return bool(_SEAT_PICK_RE.match(t) or _ASSET_PICK_RE.match(t))


# 进行中流程里「像在填槽」的短回复：才允许跳过意图 LLM 直接锁 pending
_PENDING_SLOT_RE = re.compile(
    r"^(是|好|好的|确认|确定|同意|嗯+|行|可以|继续|就这个|这个吧|先这样|ok|yes)$",
    re.I,
)
_ORDER_OR_TOKEN_RE = re.compile(r"^[A-Za-z0-9\-_]{6,40}$")
_DAYS_PICK_RE = re.compile(r"^\d{1,3}\s*天$")
_INDEX_PICK_RE = re.compile(r"^\d{1,2}$")


def _is_pending_slot_reply(user_text: str) -> bool:
    """
    是否更像在回答当前流程的追问（确认 / 点选 / 订单号 / 天数），
    而不是另起一个新意图。只有这类才走「跳过意图 LLM」的快路径。
    """
    t = (user_text or "").strip()
    if not t:
        return False
    if _looks_like_workplace_pick(t):
        return True
    if _PENDING_SLOT_RE.fullmatch(t):
        return True
    if _DAYS_PICK_RE.fullmatch(t) or _INDEX_PICK_RE.fullmatch(t):
        return True
    if _ORDER_OR_TOKEN_RE.fullmatch(t):
        return True
    return False


def _route_aligned_with_pending(route: RoutePlan, pending: str) -> bool:
    """新路由是否仍落在当前 pending 技能上（含 mixed 带该工具标签）。"""
    if not pending:
        return False
    labels = set(route.labels or [])
    labels.add(route.primary or "")
    return pending in labels


def _apply_pending_override(route: RoutePlan, pending: str) -> RoutePlan:
    """旧 S2b：pending 并入 labels，必要时抬成 mixed。"""
    route.labels = sorted(set(route.labels) | {pending, LABEL_MIXED})
    route.primary = LABEL_MIXED if LABEL_KNOWLEDGE in route.labels else pending
    route.reason = f"{route.reason};pending={pending}"
    return route


def _clear_session_pendings(session_id: str) -> None:
    """清掉本会话退款/报修/买卡未完成状态，允许意图转移。"""
    if not session_id:
        return
    try:
        from app.agent.product_skill import clear_pending_product
        from app.agent.skills import clear_pending_refund
        from app.agent.workplace_skill import clear_pending_workplace

        clear_pending_refund(session_id)
        clear_pending_workplace(session_id)
        clear_pending_product(session_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("【架构】S2b 清理 pending 失败（忽略）: %s", exc)


def _pending_override(session_id: str, user_text: str = "") -> str | None:
    """
    进行中的业务状态机强制绑到对应工具竖线。

    ≈ 会话里已有 pending refund/product/workplace 时，不允许路由「漂」到闲聊。
    类比：工作流引擎里「当前节点未结束，不能换流程」。

    优先级：
      1) 用户话像工位/资产卡点选且报修 pending → 报修（防买卡 sticky 吞卡）
      2) 退款 pending
      3) 报修 pending（先于买卡：同会话先逛商品再报修时，旧 select_sku 不锁死工具集）
      4) 买卡 pending
    """
    try:
        from app.agent.product_skill import product_owns_session
        from app.agent.skills import refund_flow_hint
        from app.agent.workplace_skill import workplace_owns_session

        text = (user_text or "").strip()
        wp = workplace_owns_session(session_id)
        pp = product_owns_session(session_id)
        rf = bool(refund_flow_hint(session_id))

        if wp and _looks_like_workplace_pick(text):
            logger.info(
                "[编排] 状态机接管 → 报修卡点选 | session=%s | text=%s",
                session_id,
                text[:40],
            )
            return LABEL_WORKPLACE
        if rf:
            logger.info("[编排] 状态机接管 → 退款流程未结束 | session=%s", session_id)
            return LABEL_REFUND
        if wp:
            logger.info("[编排] 状态机接管 → 报修流程未结束 | session=%s", session_id)
            return LABEL_WORKPLACE
        if pp:
            logger.info("[编排] 状态机接管 → 买卡流程未结束 | session=%s", session_id)
            return LABEL_PRODUCT
    except Exception as exc:  # noqa: BLE001
        logger.warning("[编排] 状态机检查失败（忽略，继续普通路由）: %s", exc)
    return None


def resolve_path(route: RoutePlan, *, pending_label: str | None = None) -> PathName:
    """
    路由标签 → 竖线名。

    ≈ switch(primary) / 策略表查找；pending 优先锁在 tool。
    """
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
    """按标签并上工具白名单；mixed 可并多个技能的工具。"""
    names: set[str] = set()
    labels = set(route.labels)
    if pending_label:
        names |= _TOOL_ALLOW.get(pending_label, set())
    for lab, allow in _TOOL_ALLOW.items():
        if lab in labels or route.primary == lab:
            names |= allow
    if route.primary == LABEL_MIXED:
        for lab, allow in _TOOL_ALLOW.items():
            if lab in labels:
                names |= allow
    return names


def filter_tools(all_tools: list[Any], allowed: set[str]) -> list[Any]:
    """
    从全量工具列表里滤出本竖线可用的。

    ≈ tools.stream().filter(t -> allowed.contains(t.getName())).toList()
    """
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
    """
    编排主入口：清洗 → 路由 → 任务计划 → 检索 → 抽槽 → 产出 TurnPlan。
    """
    logger.info(
        "[query改写]| session=%s | userid=%s | 原话=%r",
        session_id,
        userid,
        (message or "")[:80],
    )

    # S2b 提前：轻清洗后先看进行中状态机
    # 用 cleaned 原话（非指代补全）识别卡点选，避免「关于「其他」：T3-12-08」干扰
    early_clean = light_clean((message or "").strip()) or (message or "").strip()
    pending = _pending_override(session_id, user_text=early_clean)

    if pending and _is_pending_slot_reply(early_clean):
        # 短确认/点选：跳过改写与意图 LLM，直接锁当前流程
        prepared = prepare_query(
            message,
            history_snippets=history_snippets or [],
            lightweight=True,
        )
        route_text = prepared.cleaned or prepared.original or message
        route = RoutePlan(
            labels=[pending],
            primary=pending,
            confidence=1.0,
            reason=f"pending={pending}",
            decided_by="pending",
        )
        route = build_task_plan(route_text, route)
        logger.info(
            "【架构】S2b 状态机接管覆盖路由 | pending=%s | primary=%s | labels=%s",
            pending,
            route.primary,
            route.labels,
        )
    else:
        # 会话补全 + 轻清洗 + 检索改写
        prepared = prepare_query(message, history_snippets=history_snippets or [])
        route_text = prepared.contextualized or prepared.cleaned or prepared.original or message
        logger.info(
            "[query改写] 管线完成 | cleaned=%s | 指代补全=%s | contextualized=%s | retrieval=%s | notes=%s",
            (prepared.cleaned or "")[:60],
            prepared.contextualized_applied,
            (route_text or "")[:60],
            (prepared.retrieval_query or "")[:60],
            prepared.notes,
        )

        # S2 硬路由（架构图菱形：技能/意图路由，可多标签）
        if settings.skill_router_enabled:
            logger.info("[开始获取标签列表] ▶ 输入=%r", (route_text or "")[:80])
            route = route_skills(route_text)
            route = build_task_plan(route_text, route)
            logger.info(
                "路由完成（规则解析→模型判定） | decided_by=%s | primary=%s | labels=%s | conf=%s | reason=%s | tasks=%s",
                getattr(route, "decided_by", "?"),
                route.primary,
                route.labels,
                round(route.confidence, 2),
                route.reason,
                [t.get("id") for t in (route.tasks or [])],
            )
        else:
            route = RoutePlan(
                labels=[LABEL_KNOWLEDGE],
                primary=LABEL_KNOWLEDGE,
                confidence=0.5,
                reason="router_disabled",
            )
            logger.info("硬路由关闭 → 默认 knowledge")

        # S2b：有 pending 时用真实路由裁决是否仍属当前技能；否则清 pending 允许转移
        if pending:
            if _route_aligned_with_pending(route, pending):
                route = _apply_pending_override(route, pending)
                route = build_task_plan(route_text, route)
                logger.info(
                    "【架构】S2b 状态机接管覆盖路由 | pending=%s | primary=%s | labels=%s",
                    pending,
                    route.primary,
                    route.labels,
                )
            else:
                logger.info(
                    "【架构】S2b 意图已离开当前业务，清理 pending | was=%s | primary=%s | labels=%s",
                    pending,
                    route.primary,
                    route.labels,
                )
                _clear_session_pendings(session_id)
                pending = None
        else:
            logger.info("【架构】S2b 无进行中状态机，保持路由结果")

    # S3 定竖线（四选一）——最关键，一眼看出闲聊/知识/工具/混合
    path = resolve_path(route, pending_label=pending)
    skip_kb = path == "chitchat"
    use_react = path in ("tool", "mixed")
    use_dag = path == "mixed" and settings.dag_executor_enabled
    allowed = allowed_tools_for(route, pending_label=pending) if use_react else set()
    lane = arch_trace.path_cn(path)
    logger.info(
        "【架构】========== 本轮竖线【%s】path=%s ==========",
        lane,
        path,
    )
    logger.info(
        "【架构】LANE 判定结果 | 竖线=%s | primary=%s | labels=%s | reason=%s | 执行=%s",
        lane,
        route.primary,
        route.labels,
        route.reason,
        arch_trace.path_exec_desc(path),
    )
    logger.info(
        "【架构】S3 竖线开关 | skip_kb=%s | use_react=%s | use_dag=%s | tools=%s",
        skip_kb,
        use_react,
        use_dag,
        sorted(allowed),
    )

    # S4 知识竖线特有：子查询分解（闲聊跳过）
    sub_queries: list[str] = []
    if skip_kb:
        logger.info("【架构】S4 闲聊竖线 → 跳过知识子查询分解")
    elif path in ("knowledge", "mixed"):
        logger.info("【架构】S4 知识子查询分解 ▶")
        sub_queries = decompose_retrieval_queries(
            route_text,
            primary=prepared.retrieval_query,
            max_n=settings.kb_decompose_max,
        )
        logger.info(
            "【架构】S4 子查询结果 | n=%s | queries=%s",
            len(sub_queries),
            sub_queries or ["（单查询）"],
        )
    else:
        logger.info("【架构】S4 工具竖线 → 可不拆知识子查询（仍可能注入记忆）")

    # S5 双路检索注入（知识 + 记忆）
    if skip_kb:
        logger.info("【架构】S5 闲聊竖线 → 跳过知识库 Retrieve（记忆仍可查）")
    else:
        logger.info("【架构】S5 知识库 Retrieve + 记忆 search ▶")
    hints = build_retrieval_hints(
        userid=userid,
        message=route_text,
        retrieval_query=prepared.retrieval_query,
        extra_queries=sub_queries or None,
        skip_kb=skip_kb,
    )
    kb_low = any("低置信" in (h or "") for h in hints)
    logger.info(
        "【架构】S5 检索注入完成 | hint段数=%s | kb_low_confidence=%s | skip_kb=%s",
        len(hints),
        kb_low,
        skip_kb,
    )

    # S6 组装竖线 system prompt + 抽槽
    logger.info("【架构】S6 组装【%s】竖线 SystemPrompt ▶", lane)
    if path == "chitchat":
        system_prompt = CHITCHAT_PROMPT
    elif path == "knowledge":
        system_prompt = KNOWLEDGE_PROMPT
    elif path == "mixed":
        system_prompt = MIXED_PROMPT + "\n\n" + route.system_hint()
    else:
        system_prompt = TOOL_PROMPT + "\n\n" + route.system_hint()

    if settings.slot_guard_enabled and path in ("tool", "mixed"):
        slot = check_slots(route_text, route, kb_low_confidence=kb_low)
        hint = slot.system_hint()
        if hint:
            system_prompt += "\n\n" + hint
            logger.info(
                "【架构】S6 抽槽校验有约束 | missing=%s | present=%s | transfer=%s",
                slot.missing,
                slot.present,
                slot.transfer_human,
            )
        else:
            logger.info("【架构】S6 抽槽校验通过，无额外约束")
    elif path in ("chitchat", "knowledge"):
        logger.info("【架构】S6 %s竖线 → 不走抽槽（无工具）", lane)

    # 买卡竖线：显式钉死「司机号服务端注入，禁止反问」
    if LABEL_PRODUCT in set(route.labels) | {route.primary} or "productPurchase" in allowed:
        system_prompt += (
            "\n\n# 商品售卖约束\n"
            "- 司机编号由服务端自动注入，禁止向用户索要司机编号/编码/任何配置项名称。\n"
            "- 用户要买超级版/买卡时：先调 product_purchase 加载手册（若尚未加载），"
            "再立刻 productPurchase(action=start)，不要先口头澄清。\n"
        )
        logger.info("【架构】S6c 已注入商品售卖约束（禁问司机号，直接 start）")

    try:
        from app.agent.product_skill import product_flow_hint
        from app.agent.skills import refund_flow_hint

        rh = refund_flow_hint(session_id)
        if rh:
            system_prompt += "\n\n" + rh
            logger.info("【架构】S6b 挂载退款状态机提示")
        ph = product_flow_hint(session_id)
        if ph:
            system_prompt += "\n\n" + ph
            logger.info("【架构】S6b 挂载买卡状态机提示")
    except Exception as exc:  # noqa: BLE001
        logger.debug("[编排] 状态机提示挂载跳过: %s", exc)

    logger.info(
        "【架构】S7 计划就绪，交给执行器 | 竖线=%s | path=%s | react=%s | dag=%s | tools=%s | subq=%s | hints=%s",
        lane,
        path,
        use_react,
        use_dag,
        sorted(allowed),
        len(sub_queries),
        len(hints),
    )
    return TurnPlan(
        path=path,
        prepared=prepared,
        route=route,
        system_prompt=system_prompt,
        use_react=use_react,
        skip_kb=skip_kb,
        use_dag=use_dag,
        allowed_tool_names=allowed,
        hints=hints,
        sub_queries=sub_queries,
        kb_low_confidence=kb_low,
    )


def build_messages(
    turn: TurnPlan,
    history: list[Any],
    message: str,
    *,
    embed_system: bool = True,
) -> list[Any]:
    """
    组装本竖线喂给模型的消息列表。

    embed_system=True ：直连 LLM（闲聊/知识）时把路径 prompt 放进 messages。
    embed_system=False：ReAct 竖线由 create_agent(system_prompt=...) 注入，避免重复。

    ≈ List<Message> messages = messageAssembler.assemble(turn, history, userText);
    """
    msgs: list[Any] = []
    if embed_system:
        msgs.append(SystemMessage(content=turn.system_prompt))
    msgs.extend(history)
    for hint in turn.hints:
        msgs.append(SystemMessage(content=hint))
    msgs.append(HumanMessage(content=message))
    logger.info(
        "[编排] 组装消息 | embed_system=%s history=%s hints=%s total_msgs=%s",
        embed_system,
        len(history),
        len(turn.hints),
        len(msgs),
    )
    return msgs
