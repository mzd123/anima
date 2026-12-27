"""
两段式意图链路（各一次模型调用，失败返回 None，编排层本管线内兜底）：

  classify_lane
      粗分竖线：tool / knowledge / chitchat / mixed
      输入带 prev_state，允许明显换话题离开旧任务

  discriminate_intent
      细意图 + relation（new/continuation/entity_switch/intent_shift）
      + slot_actions（只给终改写用，不写 pending）
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from app.agent.active_task_state import (
    ActiveTaskState,
    SlotActions,
    last_bot_from_snippets,
    short_history,
)
from app.core.config import settings

logger = logging.getLogger(__name__)

LaneName = Literal["tool", "knowledge", "chitchat", "mixed"]
RelationName = Literal["new", "continuation", "entity_switch", "intent_shift"]

_LANES = {"tool", "knowledge", "chitchat", "mixed"}
_TOOL_INTENTS = {"refund", "product", "workplace", "appeal", "ride"}
_RELATIONS = {"new", "continuation", "entity_switch", "intent_shift"}


@dataclass
class LaneDecision:
    """粗分竖线结果。"""

    lane: LaneName
    reason: str = ""
    confidence: float = 0.0
    decided_by: str = "llm"


@dataclass
class IntentDecision:
    """细意图 + 转移判别结果。"""

    intent: str  # refund|product|workplace|knowledge|chitchat
    relation: RelationName = "new"
    is_shifted: bool = False
    need_knowledge: bool = False
    slot_actions: SlotActions = field(default_factory=SlotActions)
    reason: str = ""
    confidence: float = 0.0
    decided_by: str = "llm"


def _llm_available() -> bool:
    key = (settings.llm_api_key or "").strip()
    return bool(key) and key != "sk-xxx" and not settings.agent_mock_llm


def _strip_fence(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _invoke_json(system: str, user: str, *, stage: str) -> dict[str, Any] | None:
    """调一次结构化 JSON LLM；mock/无 Key/解析失败都返回 None。"""
    if not _llm_available():
        logger.info(
            "[意图] %s：跳过模型（无可用 Key 或 mock 模式）",
            stage,
        )
        return None
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        from langchain_openai import ChatOpenAI
    except Exception as exc:  # noqa: BLE001
        logger.warning("[意图] %s：依赖导入失败: %s", stage, exc)
        return None
    try:
        logger.info("[意图] %s：开始调用模型", stage)
        llm = ChatOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            temperature=0,
        )
        resp = llm.invoke(
            [SystemMessage(content=system), HumanMessage(content=user)]
        )
        raw = _strip_fence(getattr(resp, "content", None) or "")
        data = json.loads(raw)
        if not isinstance(data, dict):
            logger.warning("[意图] %s：返回不是 JSON 对象 | raw=%r", stage, raw[:200])
            return None
        logger.info("[意图] %s：模型返回已解析 | keys=%s", stage, list(data.keys()))
        return data
    except Exception as exc:  # noqa: BLE001
        logger.warning("[意图] %s：模型或 JSON 失败（放行）: %s", stage, exc)
        return None


def classify_lane(
    curr_query: str,
    *,
    prev_state: ActiveTaskState | None,
    last_bot_msg: str = "",
    history_snippets: list[str] | None = None,
) -> LaneDecision | None:
    """
    粗分本轮竖线。

    返回 None 表示调用失败，由编排本管线内兜底。
    """
    prev_json = json.dumps(
        prev_state.as_prompt_dict() if prev_state else None,
        ensure_ascii=False,
    )
    hist = "\n".join(f"- {h}" for h in short_history(history_snippets, n=4))
    system = (
        "你是对话竖线分类器。只判断本轮应走哪条竖线，不要回答用户问题。\n"
        "竖线定义：\n"
        "- tool：需要调用业务工具（退款/买超级版/工位报修/行程判责申诉/乘客打车）完成动作\n"
        "- knowledge：纯知识/政策/FAQ/外部事实与资讯问答（含需要检索知识库或联网查询的问题），不调业务工具\n"
        "- chitchat：纯闲聊寒暄（如打招呼、致谢、情绪闲聊），无需查询知识或业务\n"
        "- mixed：同一轮既要业务工具又要知识说明\n"
        "规则：\n"
        "1. 可参考 prev_state（进行中任务），但用户明显换话题时必须允许离开，禁止无故粘死旧任务\n"
        "2. 先写 reason，再给 lane\n"
        '3. 只输出 JSON：{"reason":"...","lane":"tool|knowledge|chitchat|mixed","confidence":0.0}\n'
    )
    user = (
        f"prev_state: {prev_json}\n"
        f"last_bot_msg: {last_bot_msg or '（无）'}\n"
        f"recent:\n{hist or '（无）'}\n"
        f"curr_query: {curr_query}"
    )
    logger.info(
        "[意图] 粗分竖线输入 | 当前句=%r | 活跃intent=%s | 上一句助手=%r",
        (curr_query or "")[:80],
        prev_state.intent if prev_state else "无",
        (last_bot_msg or "")[:60],
    )
    data = _invoke_json(system, user, stage="粗分竖线")
    if not data:
        return None
    lane = str(data.get("lane") or "").strip().lower()
    if lane not in _LANES:
        logger.warning("[意图] 粗分竖线结果非法 | lane=%r | 原始=%s", lane, data)
        return None
    conf = data.get("confidence")
    try:
        confidence = float(conf) if conf is not None else 0.0
    except (TypeError, ValueError):
        confidence = 0.0
    reason = str(data.get("reason") or "").strip()
    logger.info(
        "[意图] 粗分竖线结果 | 竖线=%s | conf=%.2f | reason=%s",
        lane,
        confidence,
        reason[:160],
    )
    return LaneDecision(lane=lane, reason=reason, confidence=confidence, decided_by="llm")  # type: ignore[arg-type]


def discriminate_intent(
    curr_query: str,
    *,
    lane: LaneName,
    prev_state: ActiveTaskState | None,
    last_bot_msg: str = "",
    history_snippets: list[str] | None = None,
) -> IntentDecision | None:
    """
    在已定竖线下做细意图与转移判别。

    chitchat 竖线一般不进这里；若误入则直接返回闲聊决策。
    """
    if lane == "chitchat":
        logger.info("[意图] 竖线已是闲聊，细意图直接定为 chitchat")
        return IntentDecision(
            intent="chitchat",
            relation="new",
            is_shifted=False,
            need_knowledge=False,
            reason="lane=chitchat",
            decided_by="lane",
        )

    if lane == "knowledge":
        allowed = "knowledge"
    elif lane == "tool":
        allowed = "refund | product | workplace | appeal | ride"
    else:  # mixed
        allowed = "refund | product | workplace | appeal | ride（并可 need_knowledge=true）"

    prev_json = json.dumps(
        prev_state.as_prompt_dict() if prev_state else None,
        ensure_ascii=False,
    )
    hist = "\n".join(f"- {h}" for h in short_history(history_snippets, n=4))
    slot_hint = ""
    if prev_state:
        keys = ", ".join(prev_state.slots.keys()) or "（无槽）"
        slot_hint = f"当前可继承/更新/丢弃的槽位键：{keys}\n"

    system = (
        "你是意图判别器。在已定竖线约束下，判断细意图与相对上一任务的关系，并给出槽位动作。\n"
        "不要回答用户问题。\n"
        f"本轮竖线 lane={lane}；intent 只能是：{allowed}\n"
        "relation：\n"
        "- new：无历史或新开任务\n"
        "- continuation：同一任务继续填槽/确认\n"
        "- entity_switch：同意图换实体/换锚（如改出发地），部分槽继承\n"
        "- intent_shift：换意图；旧工具槽应 drop 干净\n"
        "规则：\n"
        "1. 先输出 reason，再输出结论字段\n"
        "2. slot_actions 只描述本轮改写所需槽位，不要编造未见过的关键业务主键\n"
        "3. knowledge 竖线 intent 必须为 knowledge；slot_actions 通常为空\n"
        "4. mixed 时 intent 为工具四选一，且 need_knowledge=true\n"
        "4b. 用户要发起行程申诉/违约金/判责 → intent=appeal；不要标成 refund\n"
        "4c. 用户要打车/叫车/回家/询价/查司机到哪/取消叫车 → intent=ride；不要标成 refund 或 appeal\n"
        "5. is_shifted 在 intent_shift 时为 true，其余一般为 false\n"
        '6. 只输出 JSON：{"reason":"...","relation":"new|continuation|entity_switch|intent_shift",'
        '"is_shifted":false,"intent":"...","need_knowledge":false,'
        '"slot_actions":{"inherit":[],"update":{},"drop":[]},"confidence":0.0}\n'
        f"{slot_hint}"
    )
    user = (
        f"prev_state: {prev_json}\n"
        f"last_bot_msg: {last_bot_msg or '（无）'}\n"
        f"recent:\n{hist or '（无）'}\n"
        f"curr_query: {curr_query}"
    )
    logger.info(
        "[意图] 细意图输入 | 竖线=%s | 当前句=%r | 活跃intent=%s",
        lane,
        (curr_query or "")[:80],
        prev_state.intent if prev_state else "无",
    )
    data = _invoke_json(system, user, stage="细意图判别")
    if not data:
        return None

    intent = str(data.get("intent") or "").strip().lower()
    if lane == "knowledge":
        intent = "knowledge"
    elif lane in ("tool", "mixed") and intent not in _TOOL_INTENTS:
        logger.warning(
            "[意图] 细意图非法（非工具技能）| intent=%r | 竖线=%s | 原始=%s",
            intent,
            lane,
            data,
        )
        return None

    relation = str(data.get("relation") or "new").strip().lower()
    if relation not in _RELATIONS:
        logger.info("[意图] relation 非法=%r，回落为 new", relation)
        relation = "new"
    is_shifted = bool(data.get("is_shifted")) or relation == "intent_shift"
    need_knowledge = bool(data.get("need_knowledge")) or lane == "mixed"
    if lane == "knowledge":
        need_knowledge = True
    if lane == "tool":
        need_knowledge = bool(data.get("need_knowledge"))

    actions = SlotActions.from_dict(data.get("slot_actions"))
    conf = data.get("confidence")
    try:
        confidence = float(conf) if conf is not None else 0.0
    except (TypeError, ValueError):
        confidence = 0.0
    reason = str(data.get("reason") or "").strip()
    logger.info(
        "[意图] 细意图结果 | intent=%s | 关系=%s | 是否转移=%s | 需要知识=%s | "
        "继承=%s | 更新=%s | 丢弃=%s | conf=%.2f | reason=%s",
        intent,
        relation,
        is_shifted,
        need_knowledge,
        actions.inherit,
        actions.update,
        actions.drop,
        confidence,
        reason[:160],
    )
    return IntentDecision(
        intent=intent,
        relation=relation,  # type: ignore[arg-type]
        is_shifted=is_shifted,
        need_knowledge=need_knowledge,
        slot_actions=actions,
        reason=reason,
        confidence=confidence,
        decided_by="llm",
    )


def extract_last_bot(history_snippets: list[str] | None) -> str:
    """从短历史里倒着取最近一句助手话，给判别器当 last_bot_msg。"""
    return last_bot_from_snippets(history_snippets)
