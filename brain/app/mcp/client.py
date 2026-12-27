"""MCP 客户端：用官方 MCP Streamable HTTP 对接 Java limbs。

========================================================================
给 Java 同学
========================================================================
limbs 是 Spring AI MCP Server（Streamable HTTP，默认 POST /mcp）。
本文件用 Python MCP SDK 做客户端：
  - list_remote_tools()  ≈ tools/list
  - call_remote_tool()   ≈ tools/call
  - as_langchain_tools() ≈ 把远端工具登记成 Agent 可点名的 StructuredTool

brain 侧名字加前缀 mcp_，避免和本地 skill 重名：
    limbs: searchKnowledge  →  brain: mcp_searchKnowledge

========================================================================
谁在什么时候调用本文件？
========================================================================
① Agent 首次 new（AnimaAgent.__init__ → collect_tools → load_mcp_tools）
   tools/list → 包装成 StructuredTool，塞进 create_agent 的 tools 菜单。

② 用户对话中，外层模型发出 tool_calls（例如要调 mcp_searchKnowledge）
   → LangGraph 自动 StructuredTool.invoke(...)
   → call_remote_tool → MCP tools/call → limbs

③ 退款/工位/商品等 skill 内部
   走 call_limbs_tool()（与本文件同一条 MCP 通道），不经过外层菜单。

出站请求带 X-Trace-Id（trace_headers），方便 brain/limbs 日志串起来 grep。
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

from langchain_core.tools import StructuredTool
from mcp import ClientSession
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.trace import trace_headers

# MCP SDK 1.x：streamablehttp_client(url, headers=...)
# MCP SDK 2.x：streamable_http_client(url, http_client=...) + create_mcp_http_client(headers=...)
try:
    from mcp.client.streamable_http import (  # type: ignore[attr-defined]
        create_mcp_http_client,
        streamable_http_client as _streamable_http_client,
    )

    _MCP_STREAMABLE_V2 = True
except ImportError:  # pragma: no cover - 兼容旧 SDK
    from mcp.client.streamable_http import (  # type: ignore[attr-defined]
        streamablehttp_client as _streamable_http_client,
    )

    create_mcp_http_client = None  # type: ignore[assignment]
    _MCP_STREAMABLE_V2 = False

logger = logging.getLogger("brain.mcp")

T = TypeVar("T")

# 单线程池给「已在事件循环里」的调用跑独立 asyncio.run，避免嵌套 loop 炸掉
_ASYNC_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="mcp-http")


# ---------- 入参 schema（≈ OpenAPI 字段说明，给模型 function-calling 填参用）----------

class SearchKnowledgeArgs(BaseModel):
    """mcp_searchKnowledge 的入参；description 会出现在工具 schema 里供模型阅读。"""

    query: str = Field(description="用户查询文本 / 关键词，如 anima、mcp、sse")


class EchoTimeArgs(BaseModel):
    """mcp_echoTime：无业务参数，空 schema 即可。"""


class McpCallArgs(BaseModel):
    """未知远端工具的兜底：模型把整段参数打成 JSON 字符串传来。"""

    arguments_json: str = Field(default="{}", description="工具参数 JSON 字符串")


def _mcp_url(base_url: str | None = None) -> str:
    """规范化 Streamable HTTP 入口。允许传 http://host:8081 或 .../mcp。

    兼容旧配置 .../sse：自动改成 .../mcp。
    """
    url = (base_url or settings.mcp_url).rstrip("/")
    if url.endswith("/sse"):
        url = f"{url[: -len('/sse')]}/mcp"
    elif not url.endswith("/mcp"):
        url = f"{url}/mcp"
    return url


def _run_sync(coro_factory: Callable[[], Awaitable[T]]) -> T:
    """在同步代码里跑一段 async MCP 会话。

    - 无运行中的 loop：直接 asyncio.run
    - 已在 async 上下文（FastAPI/SSE）：丢到线程里再 asyncio.run，避免嵌套
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())
    return _ASYNC_POOL.submit(lambda: asyncio.run(coro_factory())).result()


async def _with_session(
    mcp_url: str,
    headers: dict[str, str],
    fn: Callable[[ClientSession], Awaitable[T]],
) -> T:
    """建立一次 MCP 会话并执行 fn。

    ≈ Java try-with-resources：开连接 → initialize → 业务调用 → 自动关闭。
    """
    if _MCP_STREAMABLE_V2 and create_mcp_http_client is not None:
        # 2.x：headers 挂在 httpx AsyncClient 上；streams ≈ (read, write)
        async with create_mcp_http_client(headers=headers) as http_client:
            async with _streamable_http_client(
                mcp_url, http_client=http_client
            ) as streams:
                read, write = streams[0], streams[1]
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await fn(session)

    # 1.x：直接传 headers；返回三元组 (read, write, get_session_id)
    async with _streamable_http_client(mcp_url, headers=headers) as transport:  # type: ignore[misc]
        read, write = transport[0], transport[1]
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await fn(session)


def _tool_result_text(result: Any) -> str:
    """把 CallToolResult 收成技能侧习惯的纯字符串。

    Spring AI 对 Java String 返回值常再 JSON 编码一层（带引号），这里剥掉。
    兼容 MCP SDK 1.x（isError/structuredContent）与 2.x（is_error/structured_content）。
    """
    is_err = bool(getattr(result, "isError", False) or getattr(result, "is_error", False))
    if is_err:
        parts: list[str] = []
        for block in getattr(result, "content", None) or []:
            text = getattr(block, "text", None)
            if text:
                parts.append(text)
        return parts[0] if parts else "mcp tool error"

    parts = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text is not None:
            parts.append(text)
    text = "\n".join(parts).strip()
    if not text:
        structured = getattr(result, "structuredContent", None)
        if structured is None:
            structured = getattr(result, "structured_content", None)
        if structured is not None:
            return json.dumps(structured, ensure_ascii=False)
        return ""

    # '"{\"ok\":true}"' / '"serverTime=..."' → 解开一层 JSON 字符串
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            decoded = json.loads(text)
        except json.JSONDecodeError:
            return text
        if isinstance(decoded, str):
            return decoded
        return json.dumps(decoded, ensure_ascii=False)
    return text


class McpClient:
    """对接 limbs（或任意 Streamable HTTP Server）的 MCP 客户端（initialize / tools/list / tools/call）。"""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        raw_url: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.mcp_url = (base_url or settings.mcp_url).strip() if raw_url else _mcp_url(base_url)
        self.extra_headers = dict(extra_headers or {})

    def _headers(self) -> dict[str, str]:
        hdrs = trace_headers()
        hdrs.update(self.extra_headers)
        return hdrs

    def list_remote_tools(self) -> list[dict[str, Any]]:
        """MCP tools/list。失败返回 []：Agent 仍可只靠 skill / 本地工具，不拖垮 brain。"""

        async def _list(session: ClientSession) -> list[dict[str, Any]]:
            listed = await session.list_tools()
            out: list[dict[str, Any]] = []
            for tool in listed.tools:
                item: dict[str, Any] = {
                    "name": tool.name,
                    "description": tool.description or f"MCP tool {tool.name}",
                }
                schema = getattr(tool, "inputSchema", None)
                if schema is None:
                    schema = getattr(tool, "input_schema", None)
                if schema is not None:
                    item["inputSchema"] = schema
                out.append(item)
            return out

        try:
            return _run_sync(
                lambda: _with_session(self.mcp_url, self._headers(), _list)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP tools/list failed: %s", exc)
            return []

    def call_remote_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        arguments_json: str | None = None,
        max_chars: int = 2000,
    ) -> str:
        """MCP tools/call。成功/失败都返回字符串（不抛给图），让模型/技能自己消化。"""
        args: dict[str, Any]
        if arguments is not None:
            args = arguments
        elif arguments_json is not None:
            try:
                parsed = json.loads(arguments_json or "{}")
            except json.JSONDecodeError:
                return f"mcp call error: invalid arguments_json for {name}"
            if not isinstance(parsed, dict):
                return f"mcp call error: arguments must be a JSON object for {name}"
            args = parsed
        else:
            args = {}

        async def _call(session: ClientSession) -> str:
            result = await session.call_tool(name, args)
            text = _tool_result_text(result)
            # 截断，避免超长响应撑爆对话上下文（联网检索等调用方可放宽 max_chars）
            return text[:max_chars] if max_chars > 0 else text

        try:
            return _run_sync(
                lambda: _with_session(self.mcp_url, self._headers(), _call)
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP tools/call failed | tool=%s | err=%s", name, exc)
            return f"mcp call error: {exc}"

    def as_langchain_tools(self) -> list[StructuredTool]:
        """把远端清单 → 一串 StructuredTool，供 create_agent(tools=...) 使用。"""
        remote = self.list_remote_tools()
        tools: list[StructuredTool] = []
        for item in remote:
            name = item.get("name") if isinstance(item, dict) else None
            desc = (
                (item.get("description") if isinstance(item, dict) else None)
                or f"MCP tool {name}"
            )
            if not name:
                continue
            tools.append(self._wrap_tool(name, desc))
        return tools

    def _wrap_tool(self, name: str, desc: str) -> StructuredTool:
        """单个远端工具 → 一个 StructuredTool。"""
        if name == "searchKnowledge":

            def _search(query: str) -> str:
                return self.call_remote_tool(name, {"query": query})

            return StructuredTool.from_function(
                func=_search,
                name=f"mcp_{name}",
                description=desc,
                args_schema=SearchKnowledgeArgs,
            )

        if name == "echoTime":

            def _echo() -> str:
                return self.call_remote_tool(name, {})

            return StructuredTool.from_function(
                func=_echo,
                name=f"mcp_{name}",
                description=desc,
                args_schema=EchoTimeArgs,
            )

        def _run(arguments_json: str = "{}") -> str:
            return self.call_remote_tool(name, arguments_json=arguments_json)

        return StructuredTool.from_function(
            func=_run,
            name=f"mcp_{name}",
            description=desc,
            args_schema=McpCallArgs,
        )


def call_limbs_tool(name: str, arguments: dict[str, Any] | None = None) -> str:
    """Skill / demo 共用：按工具名走 MCP tools/call，返回工具正文。"""
    return McpClient().call_remote_tool(name, arguments or {})


def call_tavily_mcp_search(
    query: str,
    *,
    max_results: int = 5,
    search_depth: str = "basic",
    max_chars: int = 12000,
) -> str:
    """直连 Tavily 官方远程 MCP Server（Streamable HTTP）调用 tavily_search。"""
    api_key = (settings.tavily_api_key or "").strip()
    if not api_key or api_key == "tvly-xxx":
        return "mcp call error: tavily api key not configured"
    url = (settings.tavily_mcp_url or "https://mcp.tavily.com/mcp/").strip()
    client = McpClient(
        url,
        raw_url=True,
        extra_headers={"Authorization": f"Bearer {api_key}"},
    )
    return client.call_remote_tool(
        "tavily_search",
        {
            "query": query,
            "max_results": max(1, min(int(max_results), 10)),
            "search_depth": "advanced" if search_depth == "advanced" else "basic",
        },
        max_chars=max_chars,
    )


def load_mcp_tools() -> list[StructuredTool]:
    """对外唯一入口：Agent 启动 collect_tools() / get_agent 热加载时调用。

    返回的列表会被滤掉 INTERNAL_MCP_TOOLS（案例夹具留给 skill 内部用），
    剩下的 mcp_* 才进外层 create_agent 菜单。
    """
    return McpClient().as_langchain_tools()
