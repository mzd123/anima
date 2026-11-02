"""ASGI Middleware：为每个请求绑定 TraceId（类比 Java Filter + MDC）。

位置：包在 CORS 外侧（main.py 里后 add），保证：
  1. 请求一开始就有 TraceId（后续鉴权/Agent/MCP 日志都能带上）
  2. 响应头回写 X-Trace-Id，浏览器/抓包可核对

SSE 流式：await self.app(...) 要等 body 发完才返回，finally 里 reset 是整轮结束后。
"""

from __future__ import annotations

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.trace import TRACE_HEADER, bind_trace_id, reset_trace_id


class TraceIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # 优先继承前端/网关传入的 TraceId；没有则服务端生成
        incoming = _header(scope, TRACE_HEADER) or _header(scope, "X-Request-Id")
        tid, token = bind_trace_id(incoming)

        async def send_with_trace(message: Message) -> None:
            # 在响应开始帧里塞上 X-Trace-Id，方便端到端对齐
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                key = TRACE_HEADER.lower().encode("latin-1")
                if not any(h[0] == key for h in headers):
                    headers.append((key, tid.encode("latin-1")))
                    message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_trace)
        finally:
            # Token.reset：还原 ContextVar，避免 worker 复用时脏值
            reset_trace_id(token)


def _header(scope: Scope, name: str) -> str | None:
    target = name.lower().encode("latin-1")
    for k, v in scope.get("headers") or []:
        if k == target:
            try:
                return v.decode("latin-1").strip()
            except Exception:  # noqa: BLE001
                return None
    return None
