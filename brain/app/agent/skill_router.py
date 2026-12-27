"""
技能/意图路由（多标签）——行业架构图里「技能/意图路由」菱形节点。

两层策略（按你的要求）：
  1) 规则解析层：只抽信号（关键词/并列意图），不拍板
  2) 模型判定层：LLM 看「用户话 + 规则信号」输出最终 labels/primary
     - 失败 / 无 Key / SKILL_ROUTER_LLM=false → fail-open 回退规则结果

Java 对照：
  route_skills   ≈ IntentRouter.route(text)
  RuleSignals    ≈ 规则引擎解析出的 Feature DTO（给分类器用）
  _llm_decide    ≈ 主分类器 Client（最终裁决）
  _plan_from_rules ≈ 兜底策略（降级）
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# 标签常量 ≈ Java enum
LABEL_CHITCHAT = "chitchat"
LABEL_KNOWLEDGE = "knowledge"
LABEL_REFUND = "tool_refund"
LABEL_WORKPLACE = "tool_workplace"
LABEL_PRODUCT = "tool_product"
LABEL_APPEAL = "tool_appeal"
LABEL_RIDE = "tool_ride"
LABEL_MIXED = "mixed"

_ALL_LABELS = {
    LABEL_CHITCHAT,
    LABEL_KNOWLEDGE,
    LABEL_REFUND,
    LABEL_WORKPLACE,
    LABEL_PRODUCT,
    LABEL_APPEAL,
    LABEL_RIDE,
    LABEL_MIXED,
}
_TOOL_LABELS = {LABEL_REFUND, LABEL_WORKPLACE, LABEL_PRODUCT, LABEL_APPEAL, LABEL_RIDE}


@dataclass
class RoutePlan:
    """
    路由结果。

    ≈ record RoutePlan(List<String> labels, String primary, double confidence, String reason, List<Task> tasks)
    """

    labels: list[str] = field(default_factory=list)
    primary: str = LABEL_CHITCHAT
    confidence: float = 0.0
    reason: str = ""
    tasks: list[dict] = field(default_factory=list)  # planner 填充
    decided_by: str = "rules"  # rules | llm | rules_fallback

    def system_hint(self) -> str:
        """把路由结果写成给模型看的约束说明（挂 SystemMessage）。"""
        label_set = set(self.labels)
        labels = ", ".join(self.labels) or self.primary
        lines = [
            "# 本轮技能路由（请遵守）",
            f"- labels: {labels}",
            f"- primary: {self.primary}",
            f"- decided_by: {self.decided_by}",
            f"- reason: {self.reason or '-'}",
        ]
        if self.primary == LABEL_CHITCHAT and LABEL_KNOWLEDGE not in label_set:
            lines.append("- 指令：直接回答，不要调用工具。")
        if LABEL_KNOWLEDGE in label_set and not (label_set & _TOOL_LABELS):
            lines.append("- 指令：优先依据已注入的知识库/记忆回答；非必要不调工具。")
        if label_set & _TOOL_LABELS:
            lines.append("- 指令：需要业务动作时调用对应技能工具；缺参先向用户澄清。")
        if self.tasks:
            lines.append("- 任务计划（按依赖序，无依赖可并行）：")
            for t in self.tasks:
                dep = t.get("depends_on") or []
                lines.append(
                    f"  - id={t.get('id')} type={t.get('type')} "
                    f"goal={t.get('goal')} depends_on={dep}"
                )
            lines.append("  执行时：先完成无依赖任务；下游可使用上游工具/检索结论。")
        return "\n".join(lines)


@dataclass
class RuleSignals:
    """
    规则解析层产物：只是信号，不是最终路由。

    ≈ FeatureBag / IntentSignals DTO，交给 LLM 当参考。
    """

    hit_labels: list[str] = field(default_factory=list)
    signals: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    empty: bool = False


def _rule_parse(text: str) -> RuleSignals:
    """
    第一层：规则解析。只抽「看见了什么」，不决定走哪条竖线。

    ≈ KeywordMatcher.extract(text) → signals
    """
    q = (text or "").strip()
    if not q:
        return RuleSignals(empty=True, hit_labels=[LABEL_CHITCHAT], signals=["empty"])

    q_l = q.lower()
    hits: set[str] = set()
    signals: list[str] = []
    hints: list[str] = []

    if re.search(r"申诉|违约金|取消费|判责|扣费不服", q_l):
        hits.add(LABEL_APPEAL)
        signals.append("appeal_kw")
        hints.append("出现行程申诉/判责相关词")
    # 打车词先于退款：「取消叫车」走打车；「取消订单」仍可能是退款，由 pending 再锁一次
    # 「去」单独出现太宽，只认打车/叫车/从A到B/回家/查司机这类明确说法
    if re.search(r"打车|叫车|叫个车|回家|司机到哪|取消叫车|从.{1,24}[到去]", q_l):
        hits.add(LABEL_RIDE)
        signals.append("ride_kw")
        hints.append("出现打车/叫车相关词")
    if re.search(r"退款|退钱|取消订单|refund", q_l):
        # 已命中打车时，「取消订单」更像取消叫车，不再叠加退款，避免 mixed 抢流程
        if LABEL_RIDE not in hits:
            hits.add(LABEL_REFUND)
            signals.append("refund_kw")
            hints.append("出现退款相关词")
        else:
            signals.append("ride_cancel_not_refund")
            hints.append("打车语境下的取消，不标退款")
    if re.search(r"报修|工位|维修|派工|资产", q_l):
        hits.add(LABEL_WORKPLACE)
        signals.append("workplace_kw")
        hints.append("出现报修/工位相关词")
    if re.search(r"买卡|超级版|续费|开通会员|product|sku|套餐", q_l):
        hits.add(LABEL_PRODUCT)
        signals.append("product_kw")
        hints.append("出现买卡/套餐相关词")
    if re.search(
        r"怎么|如何|什么是|政策|规则|流程|手册|为什么|怎样|是否可以|能不能|入口|资格|条件",
        q_l,
    ):
        hits.add(LABEL_KNOWLEDGE)
        signals.append("knowledge_kw")
        hints.append("出现咨询/政策类问法")
    if re.search(
        r"你好|在吗|哈哈|呵呵|谢谢|没事|聊聊|早上好|晚安|"
        r"你好帅|好帅|好美|好看|厉害|真棒|棒棒|开心|难过|无聊|"
        r"啊哈|嘿嘿|嗯嗯|好的呀|哦哦",
        q_l,
    ):
        signals.append("chitchat_kw")
        hints.append("出现寒暄/情绪/夸奖口语")
        # 仅当还没有业务标签时，才记 chitchat hit（避免盖住退款）
        if not hits:
            hits.add(LABEL_CHITCHAT)

    if re.search(r"另外|还有|以及|顺便|同时|分别", q_l):
        signals.append("multi_intent_conj")
        hints.append("出现并列多意图连接词")

    if re.search(r"转人工|人工客服|找人工|真人", q_l):
        signals.append("transfer_human")
        hints.append("用户提到转人工")

    if not hits:
        if (len(q_l) <= 16 and not re.search(r"[?？]", q_l)) or re.search(
            r"^(我觉得|我感觉|哈哈|嗯|哦|好|行)[啊呀吧呢！!。.~～]*$", q_l
        ):
            hits.add(LABEL_CHITCHAT)
            signals.append("short_or_casual")
            hints.append("短口语/无业务词，偏闲聊")
        else:
            hits.add(LABEL_KNOWLEDGE)
            signals.append("no_kw_default_knowledge")
            hints.append("无明确业务词，规则暂标知识（供模型参考）")

    return RuleSignals(
        hit_labels=sorted(hits),
        signals=signals,
        hints=hints,
        empty=False,
    )


def _normalize_plan(
    labels: list[str],
    primary: str | None,
    *,
    confidence: float,
    reason: str,
    decided_by: str,
) -> RoutePlan:
    """统一纠正 primary / mixed，避免模型输出不自洽。"""
    cleaned = [x for x in labels if x in _ALL_LABELS]
    if not cleaned:
        cleaned = [LABEL_KNOWLEDGE]
    label_set = set(cleaned)
    tool_n = len(label_set & _TOOL_LABELS)

    if tool_n and LABEL_KNOWLEDGE in label_set:
        label_set.add(LABEL_MIXED)
        primary_out = LABEL_MIXED
    elif tool_n > 1:
        label_set.add(LABEL_MIXED)
        primary_out = LABEL_MIXED
    elif primary in label_set:
        primary_out = primary  # type: ignore[assignment]
    elif tool_n == 1:
        primary_out = next(iter(label_set & _TOOL_LABELS))
    elif LABEL_KNOWLEDGE in label_set:
        primary_out = LABEL_KNOWLEDGE
    elif LABEL_CHITCHAT in label_set:
        primary_out = LABEL_CHITCHAT
    else:
        primary_out = next(iter(label_set))

    # primary=mixed 时确保 labels 含 mixed
    if primary_out == LABEL_MIXED:
        label_set.add(LABEL_MIXED)

    return RoutePlan(
        labels=sorted(label_set),
        primary=primary_out,
        confidence=confidence,
        reason=reason,
        decided_by=decided_by,
    )


def _plan_from_rules(signals: RuleSignals) -> RoutePlan:
    """规则兜底：把 hit_labels 收成 RoutePlan（LLM 不可用时用）。"""
    if signals.empty:
        return _normalize_plan(
            [LABEL_CHITCHAT],
            LABEL_CHITCHAT,
            confidence=1.0,
            reason="empty",
            decided_by="rules",
        )
    return _normalize_plan(
        signals.hit_labels,
        None,
        confidence=0.55 if "default" in ",".join(signals.signals) else 0.75,
        reason="rules:" + ",".join(signals.signals),
        decided_by="rules_fallback",
    )


def _llm_decide(text: str, signals: RuleSignals) -> RoutePlan | None:
    """
    第二层：模型最终判定。

    规则信号只作参考，不强制采纳。失败返回 None → 上层回退规则。
    """
    from app.core.config import settings

    if not settings.skill_router_llm:
        return None
    key = (settings.llm_api_key or "").strip()
    if not key or key == "sk-xxx" or settings.agent_mock_llm:
        logger.info("[获取标签] 模型判定跳过：无可用 LLM Key / mock 模式")
        return None

    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            temperature=0,
        )
        system = (
            "你是 Anima 技能路由器，负责把用户话分到技能标签（可多选）。\n"
            "可选标签：\n"
            f"- {LABEL_CHITCHAT}：寒暄、闲聊、夸奖、情绪倾诉，不需要查政策也不需要调业务工具\n"
            f"- {LABEL_KNOWLEDGE}：问政策/规则/流程/手册/入口/资格等，需要知识库\n"
            f"- {LABEL_REFUND}：要办理退款/取消订单等业务动作\n"
            f"- {LABEL_WORKPLACE}：工位报修/维修/派工\n"
            f"- {LABEL_PRODUCT}：买卡/开通超级版/续费\n"
            f"- {LABEL_APPEAL}：司机发起行程判责/违约金/取消费申诉，不是查已有申诉结果\n"
            f"- {LABEL_RIDE}：乘客打车/叫车/询价/查行程/取消叫车，不是司机申诉也不是商品退款\n"
            f"- {LABEL_MIXED}：同时需要知识+工具，或多种工具；若选了 knowledge+任一 tool_* 必须带 mixed，"
            "primary 也用 mixed\n"
            "规则：\n"
            "1. 以用户真实意图为准；下面「规则信号」只是参考，可以推翻\n"
            "2. 纯夸奖/寒暄不要标成 knowledge\n"
            "3. 「怎么退款」若只是问规则 → knowledge+tool_refund+mixed；若明确「帮我退」→ 可只 tool_refund\n"
            '4. 只输出 JSON：{"labels":["..."],"primary":"...","reason":"一句话中文理由"}'
        )
        user = (
            f"用户问题：{text}\n"
            f"规则信号 labels：{signals.hit_labels}\n"
            f"规则信号 codes：{signals.signals}\n"
            f"规则提示：{signals.hints}"
        )
        logger.info(
            "[获取标签] ▶ 模型判定 | 参考规则信号=%s | text=%r",
            signals.signals,
            (text or "")[:80],
        )
        resp = llm.invoke(
            [SystemMessage(content=system), HumanMessage(content=user)]
        )
        raw = (getattr(resp, "content", None) or "").strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        labels = [str(x) for x in (data.get("labels") or []) if str(x)]
        primary = str(data.get("primary") or "")
        reason = str(data.get("reason") or "llm")
        if not labels:
            return None
        plan = _normalize_plan(
            labels,
            primary or None,
            confidence=0.9,
            reason=f"llm:{reason}",
            decided_by="llm",
        )
        return plan
    except Exception as exc:  # noqa: BLE001
        logger.warning("[获取标签] 模型判定失败（将回退规则）: %s", exc)
        return None


def route_skills(text: str) -> RoutePlan:
    """
    路由入口：规则解析 → 模型判定 →（失败）规则兜底。

    ≈
      signals = ruleEngine.parse(text);
      return llmClassifier.decide(text, signals)
             .orElseGet(() -> ruleEngine.toPlan(signals));
    """
    logger.info("[获取标签] ▶ 开始 | text=%r", (text or "")[:80])

    # —— 第一层：规则解析（只抽信号）——
    signals = _rule_parse(text)
    logger.info(
        "[获取标签] ①规则解析 | hits=%s signals=%s hints=%s",
        signals.hit_labels,
        signals.signals,
        signals.hints,
    )

    # —— 第二层：模型判定（主路径）——
    decided = _llm_decide(text, signals)
    if decided:
        logger.info(
            "[获取标签] ◀ 模型判定 | decided_by=llm primary=%s labels=%s reason=%s",
            decided.primary,
            decided.labels,
            decided.reason,
        )
        return decided

    # —— 兜底：规则结果 ——
    plan = _plan_from_rules(signals)
    logger.info(
        "[获取标签] ◀ 规则兜底 | decided_by=%s primary=%s labels=%s reason=%s",
        plan.decided_by,
        plan.primary,
        plan.labels,
        plan.reason,
    )
    return plan
