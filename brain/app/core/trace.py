"""请求链路 TraceId（类比 Java Logback MDC）。

- 入口 Middleware 从 Header ``X-Trace-Id`` 读取，没有则生成
- 存入 contextvars（按请求/协程隔离，不是全局 dict 堆积）
- Logging Filter 注入到每条日志的 ``trace_id`` 字段
- 调 limbs / 外部 HTTP 时把同一 Header 传下去，便于跨进程 grep 串联

内存说明：
- ContextVar 只在当前 Context 里挂一个短字符串；请求结束 Context 随 Task 回收
- Middleware 用 ``set`` 返回的 Token + ``reset`` 还原，避免脏值串到后续请求
"""

from __future__ import annotations

import logging
import uuid
from contextvars import ContextVar, Token

# 与 limbs MDC key / Header 约定一致
TRACE_HEADER = "X-Trace-Id"
MDC_KEY = "traceId"

_trace_id: ContextVar[str] = ContextVar(MDC_KEY, default="-")


def get_trace_id() -> str:
    return _trace_id.get() or "-"


def set_trace_id(trace_id: str) -> Token[str]:
    """写入当前 Context，返回 Token，结束时务必 reset。"""
    return _trace_id.set(trace_id or "-")


def reset_trace_id(token: Token[str]) -> None:
    """请求结束：还原到 set 之前的值（官方推荐，优于再 set 一次）。"""
    _trace_id.reset(token)


def new_trace_id() -> str:
    """短一点方便肉眼扫日志（16 hex）。"""
    return uuid.uuid4().hex[:16]


def bind_trace_id(incoming: str | None) -> tuple[str, Token[str]]:
    """绑定 TraceId，返回 (trace_id, token)。调用方在 finally 里 reset(token)。"""
    tid = (incoming or "").strip() or new_trace_id()
    token = set_trace_id(tid)
    return tid, token


def trace_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    """给 httpx 等出站调用用的 Header，自动带上当前 TraceId。"""
    headers = dict(extra or {})
    tid = get_trace_id()
    if tid and tid != "-":
        headers[TRACE_HEADER] = tid
    return headers


class TraceIdFilter(logging.Filter):
    """把 contextvars 里的 TraceId 写到 LogRecord，供 Formatter 使用。"""

    def filter(self, record: logging.LogRecord) -> bool:
        record.trace_id = get_trace_id()  # type: ignore[attr-defined]
        return True
