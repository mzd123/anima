"""架构图竖线名对照（仅常量/查表，不封装日志）。"""

from __future__ import annotations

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
