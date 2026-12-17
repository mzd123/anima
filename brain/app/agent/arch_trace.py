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
    "chitchat": "直连模型闲聊，不查知识、不调工具",
    "knowledge": "先查知识再直连模型回答",
    "tool": "检查入参后，在可用工具里边想边调",
    "mixed": "先查知识，再调工具，最后融合回答",
}


def path_cn(path: str) -> str:
    return PATH_CN.get(path, path)


def path_exec_desc(path: str) -> str:
    return PATH_EXEC_CN.get(path, "未知执行方式")
