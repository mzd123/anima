"""
对话外层编排：意图管线分发到四条竖线。

主路径：
  轻清洗 → 粗分竖线 → 细意图/转移 → 终改写 → 定竖线 → 检索 → 执行
  slot_actions 只拼终改写，不写 pending；转移时 clear pending。
  粗分/细意图失败：本管线内兜底，不再回退旧 skill_router。

重要约束：
  ReAct 不是全局路由器！它只出现在 tool / mixed 竖线内部。
  闲聊、纯知识：直连 LLM，不创建工具循环。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from langchain_core.messages import HumanMessage, SystemMessage

from app.agent import arch_trace
from app.agent.context_inject import build_retrieval_hints
from app.agent.kb_decompose import decompose_retrieval_queries
from app.agent.active_task_state import (
    INTENT_TO_LABEL,
    get_active_task_state,
    merge_slots,
)
from app.agent import process_thinking as pt
from app.agent.intent_discriminator import (
    IntentDecision,
    LaneDecision,
    classify_lane,
    discriminate_intent,
    extract_last_bot,
)
from app.agent.query_pipeline import (
    PreparedQuery,
    apply_final_rewrite,
    light_clean,
    light_prepare,
    prepare_query,
)
from app.agent.skill_router import (
    LABEL_CHITCHAT,
    LABEL_KNOWLEDGE,
    LABEL_MIXED,
    LABEL_APPEAL,
    LABEL_PRODUCT,
    LABEL_RIDE,
    LABEL_REFUND,
    LABEL_WORKPLACE,
    RoutePlan,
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
    LABEL_APPEAL: {"tripAppeal", "trip_appeal"},
    LABEL_RIDE: {"rideHail", "ride_hail"},
}

# 各竖线的 system 人设（≈ 不同 Handler 的固定说明文案）
CHITCHAT_PROMPT = """你是 Anima 助手。本轮为闲聊/非业务路径：直接用中文简洁回复，不要调用任何工具。"""

KNOWLEDGE_PROMPT = """你是 Anima 知识问答助手。本轮只依据已注入的「知识库参考 / 联网检索参考 / 记忆」回答。
不要调用工具。
- 优先使用本地「知识库参考」；
- 若本地知识库未命中/低置信且已注入「联网检索参考」，可依据联网检索内容作答，并明确说明信息来自联网检索、附上参考来源链接；
- 若仅出现「低置信」提示且无联网检索参考，或联网结果仍无法支持平台内部专属政策/条款，须承认依据不足，禁止编造。"""

TOOL_PROMPT = """你是 Anima 工具技能助手。本轮在指定工具子集内用 ReAct 完成业务动作。
缺业务必填参数（如报修资产）时先向用户澄清；但下列情况禁止反问、必须直接调工具：
- 买超级版/买卡：立刻调用 productPurchase(action=start)；司机编号由服务端自动注入，禁止向用户索要编号或任何环境变量名。
- 行程判责申诉：立刻调用 tripAppeal(action=start)；这是发起申诉并等待平台自动审核，禁止改成查询，禁止向用户索要司机编号。
- 打车/叫车：先调 ride_hail 加载手册，再立刻 rideHail(action=start)；乘客编号由服务端注入，禁止向用户索要。缺起点终点由状态机追问，不要自己编地点。下单后查进度必须 rideHail(action=query)。
退款：用户说「我想退款」→ 只调 refund(action=start) 一次；若返回 need_confirm_latest，立刻停等用户点卡/回「是」，本轮禁止再调 confirm/start。
禁止编造工具未返回的事实。工具返回 JSON 时：对用户说话即可；卡片类 UI 已由前端渲染时，只一句引导。
工具返回后只追加本轮新结果，禁止把已写过的知识/政策段落再写一遍。"""

MIXED_PROMPT = """你是 Anima 多技能编排助手。系统已给出任务依赖计划与知识/联网检索结果。
按 depends_on 顺序推进：先无依赖任务，再下游任务。
知识部分优先用已注入证据（若已注入「联网检索参考」可据此补充并注明来源链接；仍低置信无依据就如实说依据不足，不要编造）；整轮只写一次知识小节。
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
    web_search_used: bool = False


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
        from app.agent.ride_skill import clear_pending_ride
        from app.agent.skills import clear_pending_refund
        from app.agent.workplace_skill import clear_pending_workplace

        clear_pending_refund(session_id)
        clear_pending_workplace(session_id)
        clear_pending_product(session_id)
        clear_pending_ride(session_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[状态机] 清理 pending 失败（忽略）: %s", exc)


def _pending_override(session_id: str, user_text: str = "") -> str | None:
    """
    进行中的业务状态机强制绑到对应工具竖线。

    ≈ 会话里已有 pending refund/product/workplace 时，不允许路由「漂」到闲聊。
    类比：工作流引擎里「当前节点未结束，不能换流程」。

    优先级：
      1) 用户话像工位/资产卡点选且报修 pending → 报修（防买卡 sticky 吞卡）
      2) 打车 pending（「取消订单」必须留在打车，不能漂到退款）
      3) 退款 pending
      4) 报修 pending（先于买卡：同会话先逛商品再报修时，旧 select_sku 不锁死工具集）
      5) 买卡 pending
    """
    try:
        from app.agent.product_skill import product_owns_session
        from app.agent.ride_skill import ride_owns_session
        from app.agent.skills import refund_flow_hint
        from app.agent.workplace_skill import workplace_owns_session

        text = (user_text or "").strip()
        wp = workplace_owns_session(session_id)
        pp = product_owns_session(session_id)
        rf = bool(refund_flow_hint(session_id))
        ride = ride_owns_session(session_id)

        if wp and _looks_like_workplace_pick(text):
            logger.info(
                "[编排] 状态机接管 → 报修卡点选 | session=%s | text=%s",
                session_id,
                text[:40],
            )
            return LABEL_WORKPLACE
        if ride:
            logger.info("[编排] 状态机接管 → 打车流程未结束 | session=%s", session_id)
            return LABEL_RIDE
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


def _route_from_lane_intent(lane: LaneDecision, fine: IntentDecision) -> RoutePlan:
    """
    把「粗分竖线 + 细意图」收成下游认识的 RoutePlan。

    例如：lane=mixed + intent=refund → labels 含 tool_refund/knowledge/mixed，primary=mixed。
    """
    labels: list[str] = []
    primary = LABEL_CHITCHAT
    reason = f"lane={lane.lane};intent={fine.intent};rel={fine.relation};{fine.reason or lane.reason}"

    if lane.lane == "chitchat" or fine.intent == "chitchat":
        labels = [LABEL_CHITCHAT]
        primary = LABEL_CHITCHAT
    elif lane.lane == "knowledge" or fine.intent == "knowledge":
        labels = [LABEL_KNOWLEDGE]
        primary = LABEL_KNOWLEDGE
    else:
        tool_label = INTENT_TO_LABEL.get(fine.intent, "")
        if tool_label in (LABEL_REFUND, LABEL_PRODUCT, LABEL_WORKPLACE, LABEL_APPEAL, LABEL_RIDE):
            labels = [tool_label]
            primary = tool_label
        else:
            labels = [LABEL_KNOWLEDGE]
            primary = LABEL_KNOWLEDGE
        # mixed：工具 + 知识同轮
        if lane.lane == "mixed" or fine.need_knowledge:
            labels = sorted(set(labels) | {LABEL_KNOWLEDGE, LABEL_MIXED})
            primary = LABEL_MIXED

    route = RoutePlan(
        labels=labels,
        primary=primary,
        confidence=max(lane.confidence, fine.confidence),
        reason=reason[:500],
        decided_by="intent_pipeline",
    )
    logger.info(
        "[路由] 已根据竖线与细意图组装 | 竖线=%s | 细意图=%s | 需要知识=%s | primary=%s | labels=%s | conf=%.2f",
        lane.lane,
        fine.intent,
        fine.need_knowledge,
        route.primary,
        route.labels,
        route.confidence,
    )
    return route


def _looks_like_appeal(text: str) -> bool:
    import re

    return bool(re.search(r"申诉|违约金|取消费|判责|扣费不服", text or ""))


def _looks_like_appeal_action(text: str) -> bool:
    """真正要发起申诉，而不是问违约金规则/流程。"""
    t = text or ""
    if re.search(r"怎么|如何|什么是|政策|规则|流程|为什么|手册", t) and not re.search(
        r"帮我|给我申诉|我要申诉|申请申诉", t
    ):
        return False
    if re.search(r"申诉|扣费不服", t):
        return True
    return bool(
        re.search(
            r"(违约金|取消费|判责).*(帮我|不服|不认可|申请)|(帮我|不服|不认可|申请).*(违约金|取消费|判责)",
            t,
        )
    )


def _fail_open_lane(text: str = "") -> LaneDecision:
    if _looks_like_appeal_action(text):
        return LaneDecision(
            lane="tool",
            reason="粗分失败，命中行程申诉关键词，兜底工具竖线",
            confidence=0.4,
            decided_by="fail_open",
        )
    return LaneDecision(
        lane="chitchat",
        reason="粗分失败，兜底闲聊",
        confidence=0.2,
        decided_by="fail_open",
    )


def _fail_open_fine(lane: LaneDecision, text: str = "") -> IntentDecision:
    """细意图失败时按竖线兜底，不再回退旧 skill_router。"""
    if _looks_like_appeal_action(text) and lane.lane in ("tool", "mixed", "knowledge"):
        intent, need_kb = "appeal", lane.lane == "mixed"
    elif lane.lane == "knowledge":
        intent, need_kb = "knowledge", True
    elif lane.lane in ("tool", "mixed"):
        # 无法可靠细分技能时走知识，避免误开工具
        intent, need_kb = "knowledge", True
    else:
        intent, need_kb = "chitchat", False
    return IntentDecision(
        intent=intent,
        relation="new",
        need_knowledge=need_kb,
        reason=f"细意图失败，按竖线={lane.lane} 兜底 intent={intent}",
        confidence=0.2,
        decided_by="fail_open",
    )


def _run_intent_pipeline(
    *,
    message: str,
    session_id: str,
    history_snippets: list[str] | None,
    pending: str | None,
    on_progress: Callable[[str], None] | None = None,
) -> tuple[PreparedQuery, RoutePlan, str | None]:
    """
    唯一编排主路径（失败只做本管线内兜底，不再走旧路由）：

      轻度清洗 → 粗分竖线 → 细意图/转移 → 槽位合并(仅改写) → 最终改写
    """
    snippets = history_snippets or []
    logger.info(
        "[意图管线] 开始 | session=%s | 当前pending=%s",
        session_id,
        pending or "无",
    )

    # 1) 轻度清洗
    pt.notify(on_progress, pt.begin_clean())
    prepared = light_prepare(message)
    curr = prepared.cleaned or prepared.original or message
    logger.info(
        "[query改写] 轻度清洗完成 | 原话=%r | cleaned=%r | notes=%s",
        (prepared.original or "")[:60],
        (curr or "")[:60],
        prepared.notes,
    )
    pt.notify(on_progress, pt.end_clean(prepared))

    # 读进行中任务，给粗分/细意图当上下文
    prev = get_active_task_state(session_id)
    last_bot = extract_last_bot(snippets)
    if prev:
        logger.info(
            "[意图管线] 当前活跃任务 | intent=%s | label=%s | slots=%s | summary=%s | 上一句助手=%r",
            prev.intent,
            prev.label,
            prev.slots,
            prev.summary,
            (last_bot or "")[:80],
        )
    else:
        logger.info(
            "[意图管线] 无活跃任务（新开话题）| 上一句助手=%r | 短历史条数=%s",
            (last_bot or "")[:80],
            len(snippets),
        )

    # 2) 粗分竖线
    pt.notify(on_progress, pt.begin_lane())
    logger.info("[意图管线] 开始粗分竖线 | 当前句=%r", (curr or "")[:80])
    lane = classify_lane(
        curr,
        prev_state=prev,
        last_bot_msg=last_bot,
        history_snippets=snippets,
    )
    lane_fail = lane is None
    if lane is None:
        logger.warning("[意图管线] 粗分竖线失败，兜底闲聊 | 当前句=%r", (curr or "")[:80])
        lane = _fail_open_lane(curr)
    logger.info(
        "[意图管线] 粗分竖线完成 | 竖线=%s | conf=%.2f | reason=%s | fail_open=%s",
        lane.lane,
        lane.confidence,
        (lane.reason or "")[:120],
        lane_fail,
    )
    pt.notify(on_progress, pt.end_lane(lane, fail_open=lane_fail))

    if _looks_like_appeal_action(curr) and lane.lane in ("chitchat", "knowledge"):
        logger.info("[意图管线] 命中行程申诉关键词，竖线纠正为 tool | 原竖线=%s", lane.lane)
        lane = LaneDecision(
            lane="tool",
            reason="appeal_kw override",
            confidence=max(lane.confidence, 0.8),
            decided_by="rules",
        )

    # 3) 细意图
    if lane.lane == "chitchat":
        pt.notify(on_progress, pt.begin_fine(skip=True))
        fine = IntentDecision(
            intent="chitchat",
            relation="new",
            reason=lane.reason or "lane=chitchat",
            decided_by="lane",
        )
        logger.info("[意图管线] 竖线是闲聊，跳过细意图模型 | intent=chitchat")
        pt.notify(on_progress, pt.end_fine(fine, skipped=True))
    else:
        pt.notify(on_progress, pt.begin_fine())
        logger.info(
            "[意图管线] 开始细意图判别 | 竖线=%s | 当前句=%r",
            lane.lane,
            (curr or "")[:80],
        )
        fine = discriminate_intent(
            curr,
            lane=lane.lane,
            prev_state=prev,
            last_bot_msg=last_bot,
            history_snippets=snippets,
        )
        fine_fail = fine is None
        if fine is None:
            logger.warning(
                "[意图管线] 细意图失败，本管线内兜底 | 竖线=%s | 当前句=%r",
                lane.lane,
                (curr or "")[:80],
            )
            fine = _fail_open_fine(lane, curr)
        if _looks_like_appeal_action(curr) and fine.intent != "appeal":
            logger.info("[意图管线] 命中行程申诉关键词，细意图纠正为 appeal | 原intent=%s", fine.intent)
            fine.intent = "appeal"
            fine.reason = (fine.reason or "") + ";appeal_kw override"
        logger.info(
            "[意图管线] 细意图完成 | intent=%s | 关系=%s | 是否转移=%s | 需要知识=%s | reason=%s | fail_open=%s",
            fine.intent,
            fine.relation,
            fine.is_shifted,
            fine.need_knowledge,
            (fine.reason or "")[:120],
            fine_fail,
        )
        pt.notify(on_progress, pt.end_fine(fine, fail_open=fine_fail))

    # 槽位只给终改写用，绝不写回 pending
    merged = merge_slots(prev.slots if prev else {}, fine.slot_actions)
    logger.info(
        "[query改写] 按判别结果合并槽位（只用于改写，不写 pending）| 继承=%s | 更新=%s | 丢弃=%s | 合并后=%s",
        fine.slot_actions.inherit,
        fine.slot_actions.update,
        fine.slot_actions.drop,
        merged,
    )

    # 离开旧工具任务时清 pending，避免下一轮还被 sticky 住
    left_tool = False
    if prev and fine.is_shifted:
        left_tool = True
    elif prev and fine.intent in ("knowledge", "chitchat"):
        left_tool = True
    elif prev and fine.intent in ("refund", "product", "workplace", "appeal") and fine.intent != prev.intent:
        left_tool = True

    if left_tool:
        logger.info(
            "[状态机] 已离开原工具任务，清理 pending | 原intent=%s → 新intent=%s | 关系=%s",
            prev.intent if prev else None,
            fine.intent,
            fine.relation,
        )
        _clear_session_pendings(session_id)
        pending = None
    elif pending and fine.relation in ("continuation", "entity_switch", "new"):
        # 续聊应锁在同一技能；细意图和 pending 对不上则以细意图为准
        tool_label = INTENT_TO_LABEL.get(fine.intent)
        if tool_label and pending != tool_label and fine.intent in ("refund", "product", "workplace", "appeal"):
            logger.info(
                "[状态机] 细意图与 pending 不一致，清理旧 pending | pending=%s | 细意图标签=%s",
                pending,
                tool_label,
            )
            _clear_session_pendings(session_id)
            pending = None
        else:
            logger.info(
                "[状态机] 继续沿用 pending | pending=%s | 关系=%s | intent=%s",
                pending,
                fine.relation,
                fine.intent,
            )
    else:
        logger.info(
            "[状态机] pending 保持不变 | pending=%s | 是否离开工具=%s",
            pending or "无",
            left_tool,
        )

    # 4) 终改写；闲聊可跳过 LLM
    pt.notify(on_progress, pt.begin_rewrite())
    skip_final_llm = lane.lane == "chitchat"
    slots_for_rewrite = (
        merged if not left_tool else (merged if fine.intent == "knowledge" else {})
    )
    logger.info(
        "[query改写] 开始最终改写 | intent=%s | 使用槽位=%s | 跳过LLM=%s",
        fine.intent,
        slots_for_rewrite,
        skip_final_llm,
    )
    prepared = apply_final_rewrite(
        prepared,
        intent=fine.intent,
        merged_slots=slots_for_rewrite,
        history_snippets=snippets,
        skip_llm=skip_final_llm,
    )
    logger.info(
        "[query改写] 最终改写完成 | cleaned=%s | contextualized=%s | retrieval=%s | notes=%s",
        (prepared.cleaned or "")[:60],
        (prepared.contextualized or "")[:60],
        (prepared.retrieval_query or "")[:60],
        prepared.notes,
    )
    pt.notify(on_progress, pt.end_rewrite(prepared))

    route_text = prepared.contextualized or prepared.cleaned or message
    route = _route_from_lane_intent(lane, fine)
    route = build_task_plan(route_text, route)
    logger.info(
        "[路由] 已生成任务计划 | tasks=%s | 路由用文本=%r",
        [t.get("id") for t in (route.tasks or [])],
        (route_text or "")[:80],
    )

    # 续聊同技能：把 pending 标签钉进 labels，方便 resolve_path / 工具白名单
    if pending and _route_aligned_with_pending(route, pending):
        if route.primary != LABEL_MIXED:
            route.primary = pending
        route.labels = sorted(set(route.labels) | {pending})
        route.reason = f"{route.reason};pending={pending}"
        logger.info(
            "[状态机] 续聊锁定当前 pending | pending=%s | primary=%s | labels=%s",
            pending,
            route.primary,
            route.labels,
        )

    logger.info(
        "[意图管线] 完成 | 竖线=%s | 细意图=%s | 关系=%s | primary=%s | labels=%s | retrieval=%r",
        lane.lane,
        fine.intent,
        fine.relation,
        route.primary,
        route.labels,
        (prepared.retrieval_query or "")[:80],
    )
    return prepared, route, pending


def plan_turn(
    *,
    message: str,
    session_id: str,
    userid: str,
    history: list[Any],
    history_snippets: list[str] | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> TurnPlan:
    """
    编排主入口（仅意图管线；无旧 skill_router 回退）。

      卡点选/短填槽旁路（有 pending）
        或 清洗 → 粗分竖线 → 细意图 → 终改写
      → 定竖线 → 检索 → 抽槽 → TurnPlan

    on_progress：每步开始/结束回调 Thought 文案（供 SSE 流式推送）。
    """
    logger.info(
        "[编排] 本轮开始 | session=%s | userid=%s | 原话=%r",
        session_id,
        userid,
        (message or "")[:80],
    )
    pt.notify(on_progress, pt.header())

    # 先轻清洗，便于识别「是/好/T3-12-08」这类填槽，避免被指代补全污染
    early_clean = light_clean((message or "").strip()) or (message or "").strip()
    pending = _pending_override(session_id, user_text=early_clean)
    logger.info(
        "[编排] 开场检查 | 轻清洗=%r | pending=%s",
        (early_clean or "")[:60],
        pending or "无",
    )

    if pending and _is_pending_slot_reply(early_clean):
        # 短确认/点选：跳过意图 LLM，直接锁当前流程（买卡选品由目录解析旁路处理，不在这里硬拼文案）
        logger.info(
            "[编排] 命中进行中流程的短回复，跳过意图判别 | 流程=%s | 原话=%r",
            pending,
            (early_clean or "")[:40],
        )
        pt.notify(on_progress, pt.begin_clean())
        prepared = prepare_query(
            message,
            history_snippets=history_snippets or [],
            lightweight=True,
        )
        pt.notify(on_progress, pt.end_clean(prepared))
        # 短填不跑粗分/细意图/终改写：Thought 必须写清楚，避免看起来像「改写了」
        pt.notify(
            on_progress,
            "2. 跳过：粗分竖线（进行中流程短回复，直接锁当前技能）\n",
        )
        pt.notify(
            on_progress,
            "3. 跳过：细意图判别（同上）\n",
        )
        pt.notify(
            on_progress,
            pt.end_rewrite(
                prepared,
                skipped=True,
                reason="进行中流程短回复，未调用终改写模型",
            ),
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
            "[编排] 已锁定当前进行中流程 | 流程=%s | 主技能=%s | 清洗后=%r",
            pending,
            route.primary,
            (route_text or "")[:60],
        )
    else:
        logger.info("[编排] 意图管线：清洗 → 粗分竖线 → 细意图 → 终改写")
        prepared, route, pending = _run_intent_pipeline(
            message=message,
            session_id=session_id,
            history_snippets=history_snippets,
            pending=pending,
            on_progress=on_progress,
        )
        logger.info("[编排] 意图管线完成，准备按竖线执行")

    route_text = prepared.contextualized or prepared.cleaned or prepared.original or message
    logger.info(
        "[query改写] 执行前查询视图 | cleaned=%s | contextualized=%s | retrieval=%s | decided_by=%s",
        (prepared.cleaned or "")[:60],
        (route_text or "")[:60],
        (prepared.retrieval_query or "")[:60],
        getattr(route, "decided_by", "?"),
    )

    # 5) 定竖线（闲聊 / 知识 / 工具 / 混合）
    pt.notify(on_progress, pt.begin_route())
    path = resolve_path(route, pending_label=pending)
    # 进行中短填（如选品回「7」）不必去知识库搜「数字7」
    # 纯打车询价也不走知识库/联网，避免公开网页票价盖过 reality 预估
    skip_kb = (
        path == "chitchat"
        or getattr(route, "decided_by", "") == "pending"
        or (path == "tool" and route.primary == LABEL_RIDE)
    )
    if path == "tool" and route.primary == LABEL_RIDE:
        logger.info("[编排] 打车竖线跳过知识库与联网检索，价格以 reality 预估为准")
    use_react = path in ("tool", "mixed")
    use_dag = path == "mixed" and settings.dag_executor_enabled
    allowed = allowed_tools_for(route, pending_label=pending) if use_react else set()
    lane = arch_trace.path_cn(path)
    exec_desc = arch_trace.path_exec_desc(path)
    logger.info(
        "[编排] 本轮走%s竖线 | 主技能=%s | 原因=%s | 怎么跑=%s",
        lane,
        route.primary,
        (route.reason or "")[:120],
        exec_desc,
    )
    logger.info(
        "[编排] 执行开关 | 跳过知识库=%s | 带工具循环=%s | 混合DAG=%s | 可用工具=%s",
        skip_kb,
        use_react,
        use_dag,
        sorted(allowed),
    )
    pt.notify(
        on_progress,
        pt.end_route(route, lane_cn=lane, exec_desc=exec_desc),
    )

    # 6) 知识/混合：可拆子查询；闲聊跳过
    pt.notify(on_progress, pt.begin_retrieve(skip_kb=skip_kb))
    sub_queries: list[str] = []
    if skip_kb:
        logger.info("[检索] 闲聊竖线，跳过知识子查询分解")
    elif path in ("knowledge", "mixed"):
        logger.info("[检索] 开始知识子查询分解")
        sub_queries = decompose_retrieval_queries(
            route_text,
            primary=prepared.retrieval_query,
            max_n=settings.kb_decompose_max,
        )
        logger.info(
            "[检索] 子查询分解完成 | 数量=%s | queries=%s",
            len(sub_queries),
            sub_queries or ["（单查询）"],
        )
    else:
        logger.info("[检索] 工具竖线，可不拆知识子查询（记忆仍可能注入）")

    # 双路检索注入（知识 + 记忆）
    if skip_kb:
        logger.info("[检索] 闲聊竖线，跳过知识库 Retrieve（记忆仍可查）")
    else:
        logger.info("[检索] 开始知识库 Retrieve + 记忆 search")
    hints = build_retrieval_hints(
        userid=userid,
        message=route_text,
        retrieval_query=prepared.retrieval_query,
        extra_queries=sub_queries or None,
        skip_kb=skip_kb,
    )
    kb_low = any("低置信" in (h or "") for h in hints)
    web_used = any("联网检索参考" in (h or "") for h in hints)
    logger.info(
        "[检索] 注入完成 | hint段数=%s | 知识低置信=%s | 联网检索=%s | 跳过知识库=%s",
        len(hints),
        kb_low,
        web_used,
        skip_kb,
    )
    pt.notify(
        on_progress,
        pt.end_retrieve(
            hints=hints,
            sub_queries=sub_queries,
            kb_low=kb_low,
            skip_kb=skip_kb,
            web_search_used=web_used,
        ),
    )

    # 组装竖线 system prompt + 抽槽
    logger.info("[编排] 组装 SystemPrompt | 竖线=%s", lane)
    if path == "chitchat":
        system_prompt = CHITCHAT_PROMPT
    elif path == "knowledge":
        system_prompt = KNOWLEDGE_PROMPT
    elif path == "mixed":
        system_prompt = MIXED_PROMPT + "\n\n" + route.system_hint()
    else:
        system_prompt = TOOL_PROMPT + "\n\n" + route.system_hint()

    if settings.slot_guard_enabled and path in ("tool", "mixed"):
        # 入参检查：工具开跑前还缺不缺关键字段（订单号/工位等）
        slot = check_slots(route_text, route, kb_low_confidence=kb_low)
        hint = slot.system_hint()
        if hint:
            system_prompt += "\n\n" + hint
            logger.info(
                "[入参检查] 还缺信息，已写入提示 | 缺少=%s | 已有=%s | 建议转人工=%s",
                slot.missing or "无",
                slot.present or "无",
                "是" if slot.transfer_human else "否",
            )
        else:
            logger.info("[入参检查] 关键字段齐全，可直接调工具")
    elif path in ("chitchat", "knowledge"):
        logger.info("[入参检查] %s竖线不调工具，跳过", lane)

    # 买卡：显式钉死「司机号服务端注入，禁止反问」
    if LABEL_PRODUCT in set(route.labels) | {route.primary} or "productPurchase" in allowed:
        system_prompt += (
            "\n\n# 商品售卖约束\n"
            "- 司机编号由服务端自动注入，禁止向用户索要司机编号/编码/任何配置项名称。\n"
            "- 用户要买超级版/买卡时：先调 product_purchase 加载手册（若尚未加载），"
            "再立刻 productPurchase(action=start)，不要先口头澄清。\n"
        )
        logger.info("[编排] 已注入商品售卖约束（禁问司机号，直接 start）")

    if LABEL_APPEAL in set(route.labels) | {route.primary} or "tripAppeal" in allowed:
        system_prompt += (
            "\n\n# 行程申诉约束\n"
            "- 这是发起申诉，不是查询已有申诉结果。\n"
            "- 先调 trip_appeal 加载手册（若尚未加载），再立刻 tripAppeal(action=start)。\n"
            "- 司机编号由服务端自动注入，禁止向用户索要。\n"
            "- 工具返回前平台仍在自动审核；不要把处理中说成已通过。\n"
        )
        logger.info("[编排] 已注入行程申诉约束（发起申诉并等待审核）")

    if LABEL_RIDE in set(route.labels) | {route.primary} or "rideHail" in allowed:
        system_prompt += (
            "\n\n# 打车约束\n"
            "- 乘客编号由服务端自动注入，禁止向用户索要编号或任何配置项名称。\n"
            "- 先调 ride_hail 加载手册（若尚未加载），再立刻 rideHail(action=start, user_request=用户原话)。\n"
            "- 缺起点或终点时按工具 hint 追问，不要编造地点。多个候选只引导点选。\n"
            "- 预估后必须等用户确认才能 confirm。只询价不要下单。\n"
            "- 下单后查进度必须 query，以工具返回的行程状态为准。\n"
        )
        logger.info("[编排] 已注入打车约束（禁问乘客号，先预估后确认）")

    try:
        from app.agent.product_skill import product_flow_hint
        from app.agent.ride_skill import ride_flow_hint
        from app.agent.skills import refund_flow_hint

        rh = refund_flow_hint(session_id)
        if rh:
            system_prompt += "\n\n" + rh
            logger.info("[状态机] 已挂载退款流程提示")
        ph = product_flow_hint(session_id)
        if ph:
            system_prompt += "\n\n" + ph
            logger.info("[状态机] 已挂载买卡流程提示")
        ride_h = ride_flow_hint(session_id)
        if ride_h:
            system_prompt += "\n\n" + ride_h
            logger.info("[状态机] 已挂载打车流程提示")
    except Exception as exc:  # noqa: BLE001
        logger.debug("[状态机] 流程提示挂载跳过: %s", exc)

    logger.info(
        "[编排] 本轮计划就绪，交给执行器 | 竖线=%s | path=%s | react=%s | dag=%s | tools=%s | 子查询数=%s | hints=%s",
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
        web_search_used=web_used,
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
