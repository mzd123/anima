"""
统一抽槽校验与转人工提示（行业架构图「工具竖线」里的抽槽/校验节点）。

Java 对照：
  check_slots  ≈ Validator + 轻量 RuleEngine
  SlotCheck    ≈ ValidationResult（missing / present / transferHuman）
  system_hint  ≈ 把校验结果写成给模型看的约束文案（挂到 SystemMessage）

说明：
  当前是「软闸门」——只注入提示，让模型先澄清；
  还不是「硬短路」（缺参直接 return 反问、不进 ReAct）。
  转人工也只是文案建议，尚无工单/客服 API 出口。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.agent.skill_router import (
    LABEL_APPEAL,
    LABEL_PRODUCT,
    LABEL_RIDE,
    LABEL_REFUND,
    LABEL_WORKPLACE,
    RoutePlan,
)

logger = logging.getLogger(__name__)

# 各技能关心的「必填槽」探测正则（≈ 字段级 Pattern）
_ORDER_RE = re.compile(
    r"(?:"
    r"\b[A-Z]{1,5}\d{10,}\b"
    r"|D\d{12,}"
    r"|订单\s*[:：]?\s*\w+"
    r")",
    re.IGNORECASE,
)
_ASSET_RE = re.compile(r"(工位|座位|桌|椅|显示器|键盘|鼠标|资产|编号\s*[:：]?\s*\w+)")
_SKU_RE = re.compile(r"(超级版|套餐|月卡|季卡|年卡|sku|SKU|\d+\s*元)")


@dataclass
class SlotCheck:
    """
    抽槽结果。

    ≈ record SlotCheck(List<String> missing, List<String> present, boolean transferHuman, String reason)
    """

    missing: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)
    transfer_human: bool = False
    reason: str = ""

    def system_hint(self) -> str | None:
        """转成可注入 System 的说明；全空则返回 null（无需追加）。"""
        if not self.missing and not self.transfer_human:
            return None
        lines = ["# 槽位校验（系统）"]
        if self.present:
            lines.append(f"- 已识别：{', '.join(self.present)}")
        if self.missing:
            lines.append(f"- 缺必填：{', '.join(self.missing)} → 先向用户澄清，禁止盲调工具。")
        if self.transfer_human:
            lines.append(
                f"- 转人工建议：{self.reason or '当前场景更适合人工处理'}。"
                "可礼貌告知用户并引导转人工通道，不要假装已办结。"
            )
        return "\n".join(lines)


def check_slots(
    message: str,
    route: RoutePlan,
    *,
    kb_low_confidence: bool = False,
) -> SlotCheck:
    """
    按路由标签检查本轮是否缺关键槽位 / 是否建议转人工。

    ≈
      SlotCheck r = slotGuard.validate(userText, routeLabels, kbLow);
      if (r.hasMissing()) prompt.append(r.toSystemHint());
    """
    q = (message or "").strip()
    labels = set(route.labels) | {route.primary}
    missing: list[str] = []
    present: list[str] = []
    transfer = False
    reasons: list[str] = []

    logger.info(
        "[入参检查] 开始 | 技能=%s | 知识低置信=%s | 用户话=%r",
        sorted(labels),
        kb_low_confidence,
        q[:80],
    )

    # --- 退款：动作类话术才强制订单号；纯问规则不拦 ---
    if LABEL_REFUND in labels:
        if _ORDER_RE.search(q):
            present.append("order_id")
        else:
            if re.search(r"帮我退|我要退|申请退|立刻退|马上退", q):
                missing.append("order_id")

    # --- 报修：动作类需要资产/工位信息 ---
    if LABEL_WORKPLACE in labels:
        if _ASSET_RE.search(q):
            present.append("asset_or_seat")
        elif re.search(r"报修|坏了|维修|派工", q):
            missing.append("asset_or_seat")

    # --- 买卡：SKU 由 start→商品卡选择，不在入口强制；司机号服务端自动注入 ---
    if LABEL_PRODUCT in labels:
        if _SKU_RE.search(q):
            present.append("sku_or_plan")
        # 注意：不要把「买超级版」标成缺 sku / 缺司机号，否则模型会反问而不调工具
        present.append("driver_no_server_side")

    if LABEL_APPEAL in labels:
        present.append("driver_no_server_side")

    # --- 打车：起终点由 rideHail 状态机追问，入口不强制；乘客号服务端注入 ---
    if LABEL_RIDE in labels:
        present.append("passenger_no_server_side")
        logger.info("[入参检查] 打车：乘客号服务端注入，起终点交给状态机追问")

    # --- 低置信 + 强对抗话术 → 建议转人工 ---
    if kb_low_confidence and (
        LABEL_REFUND in labels or "knowledge" in labels or "mixed" in labels
    ):
        if re.search(r"一定|必须退|全额|投诉|告你们|律师", q):
            transfer = True
            reasons.append("低置信政策争议")

    if re.search(r"转人工|人工客服|找人工|真人", q):
        transfer = True
        reasons.append("用户明确要求转人工")

    result = SlotCheck(
        missing=missing,
        present=present,
        transfer_human=transfer,
        reason=";".join(reasons),
    )
    logger.info(
        "[入参检查] 结果 | 已有=%s | 缺少=%s | 转人工=%s | 说明=%s",
        result.present or "无",
        result.missing or "无",
        "是" if result.transfer_human else "否",
        result.reason or "无",
    )
    return result
