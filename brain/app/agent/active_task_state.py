"""
活跃任务状态：从现有 pending 只读映射，供粗分/细意图/终改写使用。

本期不做挂起栈；slot_actions 合并结果不写回 pending。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from app.agent.skill_router import (
    LABEL_APPEAL,
    LABEL_PRODUCT,
    LABEL_REFUND,
    LABEL_RIDE,
    LABEL_WORKPLACE,
)

logger = logging.getLogger(__name__)

# 细意图名 → 路由标签
INTENT_TO_LABEL = {
    "refund": LABEL_REFUND,
    "product": LABEL_PRODUCT,
    "workplace": LABEL_WORKPLACE,
    "appeal": LABEL_APPEAL,
    "ride": LABEL_RIDE,
    "knowledge": "knowledge",
    "chitchat": "chitchat",
}

LABEL_TO_INTENT = {
    LABEL_REFUND: "refund",
    LABEL_PRODUCT: "product",
    LABEL_WORKPLACE: "workplace",
    LABEL_APPEAL: "appeal",
    LABEL_RIDE: "ride",
}


@dataclass
class ActiveTaskState:
    """当前会话活跃工具任务摘要（只读视图）。"""

    intent: str  # refund | product | workplace
    label: str
    slots: dict[str, Any] = field(default_factory=dict)
    summary: str = ""

    def as_prompt_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "label": self.label,
            "slots": self.slots,
            "summary": self.summary,
        }


@dataclass
class SlotActions:
    inherit: list[str] = field(default_factory=list)
    update: dict[str, Any] = field(default_factory=dict)
    drop: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: Any) -> "SlotActions":
        if not isinstance(raw, dict):
            return cls()
        inherit = raw.get("inherit") or []
        update = raw.get("update") or {}
        drop = raw.get("drop") or []
        return cls(
            inherit=[str(x) for x in inherit] if isinstance(inherit, list) else [],
            update=dict(update) if isinstance(update, dict) else {},
            drop=[str(x) for x in drop] if isinstance(drop, list) else [],
        )


def log_slots_change(
    scope: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    **extra: Any,
) -> None:
    """槽位变更前后各打一行，便于对照。"""
    extra_s = ""
    if extra:
        extra_s = " | " + " | ".join(f"{k}={v}" for k, v in extra.items())
    logger.info("[槽位] %s | 变更前=%s%s", scope, dict(before or {}), extra_s)
    logger.info("[槽位] %s | 变更后=%s%s", scope, dict(after or {}), extra_s)


def merge_slots(prev_slots: dict[str, Any] | None, actions: SlotActions) -> dict[str, Any]:
    """
    按 inherit → update → drop 合并出「本轮改写用」槽位视图。

    注意：结果只进终改写，不会写回各 skill 的 pending。
    """
    prev = dict(prev_slots or {})
    logger.info(
        "[槽位] 改写合并 | 变更前=%s | 继承=%s | 更新=%s | 丢弃=%s",
        prev,
        actions.inherit,
        actions.update,
        actions.drop,
    )
    out: dict[str, Any] = {}
    for key in actions.inherit:
        if key in prev:
            out[key] = prev[key]
    for key, val in (actions.update or {}).items():
        out[key] = val
    for key in actions.drop:
        out.pop(key, None)
    logger.info("[槽位] 改写合并 | 变更后=%s", out)
    return out


def get_active_task_state(session_id: str) -> ActiveTaskState | None:
    """
    只读映射当前会话「唯一」活跃工具 pending。

    优先级与编排一致：打车 > 退款 > 报修 > 买卡（开场卡点选另有旁路）。
    """
    if not session_id:
        return None
    try:
        from app.agent.product_skill import _PENDING as _PRODUCT_PENDING
        from app.agent.product_skill import product_owns_session
        from app.agent.ride_skill import _PENDING as _RIDE_PENDING
        from app.agent.ride_skill import ride_owns_session
        from app.agent.skills import _PENDING_REFUNDS, refund_flow_hint
        from app.agent.workplace_skill import _PENDING as _WP_PENDING
        from app.agent.workplace_skill import workplace_owns_session
    except Exception as exc:  # noqa: BLE001
        logger.warning("[状态机] 读取 pending 依赖导入失败: %s", exc)
        return None

    if ride_owns_session(session_id):
        pending = _RIDE_PENDING.get(session_id) or {}
        slots = {
            k: pending.get(k)
            for k in ("stage", "origin_name", "dest_name", "order_id", "estimate_token")
            if pending.get(k) not in (None, "")
        }
        state = ActiveTaskState(
            intent="ride",
            label=LABEL_RIDE,
            slots=slots,
            summary=(
                f"打车进行中 stage={slots.get('stage') or '-'} "
                f"{slots.get('origin_name') or '-'}→{slots.get('dest_name') or '-'} "
                f"order={slots.get('order_id') or '-'}"
            ),
        )
        logger.info(
            "[状态机] 当前是打车流程 | session=%s | slots=%s",
            session_id,
            slots,
        )
        return state

    if refund_flow_hint(session_id):
        pending = _PENDING_REFUNDS.get(session_id) or {}
        slots = {
            k: pending.get(k)
            for k in ("mode", "order_id", "original_text")
            if pending.get(k) not in (None, "")
        }
        if pending.get("options"):
            slots["has_options"] = True
        state = ActiveTaskState(
            intent="refund",
            label=LABEL_REFUND,
            slots=slots,
            summary=f"退款进行中 mode={slots.get('mode') or '-'} order={slots.get('order_id') or '-'}",
        )
        logger.info(
            "[状态机] 当前是退款流程 | session=%s | slots=%s",
            session_id,
            slots,
        )
        return state

    if workplace_owns_session(session_id):
        pending = _WP_PENDING.get(session_id) or {}
        slots = {
            k: pending.get(k)
            for k in ("mode", "building", "seat", "asset_id")
            if pending.get(k) not in (None, "")
        }
        state = ActiveTaskState(
            intent="workplace",
            label=LABEL_WORKPLACE,
            slots=slots,
            summary=(
                f"报修进行中 mode={slots.get('mode') or '-'} "
                f"building={slots.get('building') or '-'} seat={slots.get('seat') or '-'}"
            ),
        )
        logger.info(
            "[状态机] 当前是报修流程 | session=%s | slots=%s",
            session_id,
            slots,
        )
        return state

    if product_owns_session(session_id):
        pending = _PRODUCT_PENDING.get(session_id) or {}
        slots = {
            k: pending.get(k)
            for k in ("stage", "order_id", "driver_no")
            if pending.get(k) not in (None, "")
        }
        state = ActiveTaskState(
            intent="product",
            label=LABEL_PRODUCT,
            slots=slots,
            summary=f"买卡进行中 stage={slots.get('stage') or '-'} order={slots.get('order_id') or '-'}",
        )
        logger.info(
            "[状态机] 当前是买卡流程 | session=%s | slots=%s",
            session_id,
            slots,
        )
        return state

    logger.info("[状态机] 当前无进行中流程 | session=%s", session_id)
    return None


def last_bot_from_snippets(history_snippets: list[str] | None, *, max_len: int = 200) -> str:
    """短历史里最近一句「助手: …」，截断后给判别器。"""
    for h in reversed(history_snippets or []):
        if h.startswith("助手:"):
            text = h.split(":", 1)[-1].strip()
            return text if len(text) <= max_len else text[:max_len] + "…"
    return ""


def short_history(history_snippets: list[str] | None, *, n: int = 4) -> list[str]:
    """只取最近几条短历史，避免把长会话塞进判别器。"""
    return list(history_snippets or [])[-n:]
