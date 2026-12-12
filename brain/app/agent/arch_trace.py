"""
架构图步骤追踪日志（给人看的）。

约定：
  - 统一前缀 【架构】，方便 grep「架构」一眼串起整轮
  - 竖线用中文名：闲聊 / 知识 / 工具 / 混合
  - 步骤号对齐 industry-flow：S0 入场 → S1 清洗 → S2 路由 → S3 竖线 → …
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("brain.arch")

# path → 中文竖线名（对标架构图四条竖线）
PATH_CN: dict[str, str] = {
    "chitchat": "闲聊",
    "knowledge": "知识",
    "tool": "工具",
    "mixed": "混合",
}

PATH_EXEC_CN: dict[str, str] = {
    "chitchat": "直连 LLM，跳过知识库与工具（无 ReAct）",
    "knowledge": "知识检索注入后直连 LLM（无 ReAct）",
    "tool": "抽槽校验后，在工具子集上跑 ReAct",
    "mixed": "任务 DAG：知识任务 → 工具 ReAct → 结果融合",
}


def path_cn(path: str) -> str:
    return PATH_CN.get(path, path)


def path_exec_desc(path: str) -> str:
    return PATH_EXEC_CN.get(path, "未知执行方式")


def step(step_id: str, title: str, **fields: Any) -> None:
    """打一条架构步骤日志。step_id 如 S1 / S2 / LANE。"""
    extra = ""
    if fields:
        parts = []
        for k, v in fields.items():
            if isinstance(v, str) and len(v) > 100:
                v = v[:100] + "…"
            parts.append(f"{k}={v!r}" if isinstance(v, str) else f"{k}={v}")
        extra = " | " + " | ".join(parts)
    logger.info("【架构】%s %s%s", step_id, title, extra)


def lane_banner(path: str, *, primary: str, labels: list[str], reason: str) -> None:
    """竖线选定后的醒目横幅——一眼看出「本轮是闲聊还是知识」。"""
    cn = path_cn(path)
    logger.info(
        "【架构】========== 本轮竖线【%s】path=%s ==========",
        cn,
        path,
    )
    logger.info(
        "【架构】LANE 判定结果 | 竖线=%s | primary=%s | labels=%s | reason=%s | 执行=%s",
        cn,
        primary,
        labels,
        reason,
        path_exec_desc(path),
    )


def exec_banner(path: str, detail: str = "") -> None:
    cn = path_cn(path)
    suffix = f" | {detail}" if detail else ""
    logger.info("【架构】EXEC ▶ 进入【%s】竖线执行%s", cn, suffix)


def done_banner(path: str, *, latency_ms: int, answer_len: int) -> None:
    logger.info(
        "【架构】========== 本轮结束【%s】latency=%sms answer_len=%s ==========",
        path_cn(path),
        latency_ms,
        answer_len,
    )
