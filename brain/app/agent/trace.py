"""嵌套技能 / 子 agent 的思考与工具步骤缓冲，供外层 SSE 冒泡到端上。

外层 create_agent.astream 只能看见 chat 菜单上的 skill（如 refund）；
refund 内部再 _run 父/子 agent 时，reasoning + 工具写入这里，
由 astream_chat 边跑边 drain（skill 须不堵事件循环）。
"""

from __future__ import annotations

import queue
import threading
from contextvars import ContextVar, Token
from typing import Any

# ("thinking", delta) | ("action", line)
_NESTED_Q: ContextVar[queue.SimpleQueue[tuple[str, str]] | None] = ContextVar(
    "nested_trace_q", default=None
)
_SEEN_LOCK: ContextVar[threading.Lock | None] = ContextVar("nested_seen_lock", default=None)
_SEEN: ContextVar[set[str] | None] = ContextVar("nested_seen", default=None)
_IN_LC_TOOL: ContextVar[int] = ContextVar("in_lc_tool", default=0)


def begin_nested_trace() -> Token:
    q_token = _NESTED_Q.set(queue.SimpleQueue())
    _SEEN.set(set())
    _SEEN_LOCK.set(threading.Lock())
    return q_token


def end_nested_trace(token: Token) -> None:
    _NESTED_Q.reset(token)


def push_nested_thinking(delta: str) -> None:
    """嵌套模型 reasoning_content 增量（不做去重，保证流式连续）。"""
    q = _NESTED_Q.get()
    if q is None:
        return
    text = delta or ""
    if not text:
        return
    q.put(("thinking", text))


def push_nested_action(line: str) -> None:
    q = _NESTED_Q.get()
    if q is None:
        return
    text = (line or "").strip()
    if not text:
        return
    seen = _SEEN.get()
    lock = _SEEN_LOCK.get()
    if seen is not None and lock is not None:
        with lock:
            if text in seen:
                return
            seen.add(text)
    elif seen is not None:
        if text in seen:
            return
        seen.add(text)
    q.put(("action", text))


def drain_nested_events() -> list[tuple[str, str]]:
    q = _NESTED_Q.get()
    if q is None:
        return []
    out: list[tuple[str, str]] = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            break
    return out


def drain_nested_actions() -> list[str]:
    """兼容旧调用：只取 action 行。"""
    return [p for k, p in drain_nested_events() if k == "action"]


def enter_lc_tool() -> None:
    _IN_LC_TOOL.set(_IN_LC_TOOL.get() + 1)


def exit_lc_tool() -> None:
    _IN_LC_TOOL.set(max(0, _IN_LC_TOOL.get() - 1))


def in_lc_tool() -> bool:
    return _IN_LC_TOOL.get() > 0


def lc_tool_depth() -> int:
    return _IN_LC_TOOL.get()


def reasoning_from_chunk(chunk: Any) -> str:
    """从 AIMessageChunk / 生成物里抽出百炼 reasoning_content。"""
    if chunk is None:
        return ""
    kwargs = getattr(chunk, "additional_kwargs", None) or {}
    if isinstance(kwargs, dict):
        rc = kwargs.get("reasoning_content")
        if isinstance(rc, str) and rc:
            return rc
    # 有的路径把 chunk 包在 generation.message 上
    msg = getattr(chunk, "message", None)
    if msg is not None:
        return reasoning_from_chunk(msg)
    return ""


def format_tool_call(name: str, args: Any = None) -> str:
    from app.agent.tool_alias import tool_label

    detail = ""
    if isinstance(args, dict) and args:
        detail = " · " + ", ".join(f"{k}={str(v)[:40]}" for k, v in list(args.items())[:3])
    elif isinstance(args, str) and args.strip():
        detail = " · " + args.strip()[:80]
    return f"调用工具 {tool_label(name)}{detail}"


def format_tool_result(name: str, output: Any, limit: int = 160) -> str:
    from app.agent.tool_alias import tool_label

    preview = str(output or "").replace("\n", " ").strip()
    if len(preview) > limit:
        preview = preview[:limit] + "…"
    return f"工具 {tool_label(name)} 返回" + (f"：{preview}" if preview else "")
