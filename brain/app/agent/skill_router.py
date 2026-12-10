"""
技能/意图硬路由（多标签）。

输出 RoutePlan：标签集合 + 给 Agent 的系统提示。
启发式优先（免费）；可选 LLM 补全模糊样本。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

LABEL_CHITCHAT = "chitchat"
LABEL_KNOWLEDGE = "knowledge"
LABEL_REFUND = "tool_refund"
LABEL_WORKPLACE = "tool_workplace"
LABEL_PRODUCT = "tool_product"
LABEL_MIXED = "mixed"

_TOOL_LABELS = {LABEL_REFUND, LABEL_WORKPLACE, LABEL_PRODUCT}


@dataclass
class RoutePlan:
    labels: list[str] = field(default_factory=list)
    primary: str = LABEL_CHITCHAT
    confidence: float = 0.0
    reason: str = ""
    tasks: list[dict] = field(default_factory=list)  # planner 填充

    def system_hint(self) -> str:
        label_set = set(self.labels)
        labels = ", ".join(self.labels) or self.primary
        lines = [
            "# 本轮技能路由（系统硬路由结果，请遵守）",
            f"- labels: {labels}",
            f"- primary: {self.primary}",
            f"- reason: {self.reason or 'heuristic'}",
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


def _heuristic_labels(text: str) -> tuple[list[str], str, float]:
    q = (text or "").strip().lower()
    if not q:
        return [LABEL_CHITCHAT], "empty", 1.0

    labels: set[str] = set()
    reasons: list[str] = []

    if re.search(r"退款|退钱|取消订单|refund", q):
        labels.add(LABEL_REFUND)
        reasons.append("refund_kw")
    if re.search(r"报修|工位|维修|派工|资产", q):
        labels.add(LABEL_WORKPLACE)
        reasons.append("workplace_kw")
    if re.search(r"买卡|超级版|续费|开通会员|product|sku|套餐", q):
        labels.add(LABEL_PRODUCT)
        reasons.append("product_kw")
    if re.search(
        r"怎么|如何|什么是|政策|规则|流程|手册|为什么|怎样|是否可以|能不能",
        q,
    ):
        labels.add(LABEL_KNOWLEDGE)
        reasons.append("knowledge_kw")
    if re.search(r"你好|在吗|哈哈|谢谢|没事|聊聊|天气", q) and not labels:
        labels.add(LABEL_CHITCHAT)
        reasons.append("chitchat_kw")

    # 并列多意图信号
    if re.search(r"另外|还有|以及|顺便|同时|分别", q) and len(labels) >= 1:
        if LABEL_KNOWLEDGE in labels and (labels & _TOOL_LABELS):
            reasons.append("mixed_conj")
        elif len(labels & _TOOL_LABELS) + (1 if LABEL_KNOWLEDGE in labels else 0) >= 2:
            reasons.append("multi_label")

    if not labels:
        # 短闲聊 vs 默认当知识/通用
        if len(q) <= 8 and not re.search(r"[?？]", q):
            labels.add(LABEL_CHITCHAT)
            reasons.append("short_default")
        else:
            labels.add(LABEL_KNOWLEDGE)
            reasons.append("default_knowledge")

    label_list = sorted(labels)
    tool_n = len(labels & _TOOL_LABELS)
    if tool_n and LABEL_KNOWLEDGE in labels:
        primary = LABEL_MIXED
        label_list = sorted(set(label_list) | {LABEL_MIXED})
    elif tool_n > 1:
        primary = LABEL_MIXED
        label_list = sorted(set(label_list) | {LABEL_MIXED})
    elif tool_n == 1:
        primary = next(iter(labels & _TOOL_LABELS))
    elif LABEL_KNOWLEDGE in labels:
        primary = LABEL_KNOWLEDGE
    else:
        primary = LABEL_CHITCHAT

    conf = 0.9 if reasons and "default" not in ",".join(reasons) else 0.55
    return label_list, ",".join(reasons), conf


def _llm_refine(text: str, heuristic: RoutePlan) -> RoutePlan | None:
    from app.core.config import settings

    if not settings.skill_router_llm:
        return None
    key = (settings.llm_api_key or "").strip()
    if not key or key == "sk-xxx" or settings.agent_mock_llm:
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
            "你是技能路由器。从下列标签多选："
            f"{LABEL_CHITCHAT},{LABEL_KNOWLEDGE},{LABEL_REFUND},"
            f"{LABEL_WORKPLACE},{LABEL_PRODUCT},{LABEL_MIXED}。\n"
            "mixed 表示同时需要知识与工具或多种工具。"
            '只输出 JSON：{"labels":["..."],"primary":"...","reason":"..."}'
        )
        resp = llm.invoke(
            [
                SystemMessage(content=system),
                HumanMessage(
                    content=f"用户问题：{text}\n启发式结果：{heuristic.labels}"
                ),
            ]
        )
        raw = (getattr(resp, "content", None) or "").strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        labels = [str(x) for x in (data.get("labels") or []) if str(x)]
        primary = str(data.get("primary") or heuristic.primary)
        if not labels:
            return None
        return RoutePlan(
            labels=labels,
            primary=primary,
            confidence=0.85,
            reason=str(data.get("reason") or "llm"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("skill router llm failed: %s", exc)
        return None


def route_skills(text: str) -> RoutePlan:
    labels, reason, conf = _heuristic_labels(text)
    plan = RoutePlan(labels=labels, primary=labels[0], confidence=conf, reason=reason)
    # 修正 primary
    if LABEL_MIXED in labels:
        plan.primary = LABEL_MIXED
    elif any(x.startswith("tool_") for x in labels):
        plan.primary = next(x for x in labels if x.startswith("tool_"))
    elif LABEL_KNOWLEDGE in labels:
        plan.primary = LABEL_KNOWLEDGE
    else:
        plan.primary = LABEL_CHITCHAT

    refined = _llm_refine(text, plan)
    if refined:
        return refined
    return plan
