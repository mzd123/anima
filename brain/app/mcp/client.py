"""MCP 客户端适配层：把 Java limbs 上的工具，包装成 LangChain StructuredTool。

========================================================================
给 Java 同学
========================================================================
本文件 ≈ Feign/RestTemplate 客户端 + 适配器：
  - list_remote_tools()  ≈ GET  拉接口清单
  - call_remote_tool()   ≈ POST 调某一个接口
  - as_langchain_tools() ≈ 把远端接口登记成「可被 Agent 点名的 Bean」

正式 MCP 常用 SSE/stdio；脚手架阶段用 REST 兜底，方便联调：
    GET  {limbs}/api/tools           → 工具清单
    POST {limbs}/api/tools/{name}    → 执行某个工具

brain 侧名字加前缀 mcp_，避免和本地 skill 重名：
    limbs: searchKnowledge  →  brain: mcp_searchKnowledge

========================================================================
谁在什么时候调用本文件？
========================================================================
① Agent 首次 new（DawnAgent.__init__ → collect_tools → load_mcp_tools）
   拉清单、包装成 StructuredTool，塞进 create_agent 的 tools 菜单。

② 用户对话中，外层模型发出 tool_calls（例如要调 mcp_searchKnowledge）
   → LangGraph 自动 StructuredTool.invoke(...)
   → 进到本文件包装的闭包 → call_remote_tool → HTTP POST limbs
   → 返回字符串变成 ToolMessage，再喂回模型

③ 注意：退款用的 getOrder / submitRefund 等「案例夹具」
   不走本文件的外层菜单（被 INTERNAL_MCP_TOOLS 滤掉），
   而是 skills._call_limbs 直调同一套 REST。两边打的是同一个 Java 口。

出站请求带 X-Trace-Id（trace_headers），方便 brain/limbs 日志串起来 grep。
"""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.trace import trace_headers

logger = logging.getLogger("brain.mcp")


# ---------- 入参 schema（≈ OpenAPI 字段说明，给模型 function-calling 填参用）----------

class SearchKnowledgeArgs(BaseModel):
    """mcp_searchKnowledge 的入参；description 会出现在工具 schema 里供模型阅读。"""

    query: str = Field(description="用户查询文本 / 关键词，如 dawn、mcp、sse")


class EchoTimeArgs(BaseModel):
    """mcp_echoTime：无业务参数，空 schema 即可。"""


class McpCallArgs(BaseModel):
    """未知远端工具的兜底：模型把整段参数打成 JSON 字符串传来。"""

    arguments_json: str = Field(default="{}", description="工具参数 JSON 字符串")


class McpClient:
    """对接 limbs 的轻量 HTTP 客户端（不是完整 MCP SDK，是 REST 适配）。"""

    def __init__(self, base_url: str | None = None) -> None:
        # .env：AGENT_MCP_SSE_URL=http://127.0.0.1:8081/sse
        # SSE 路径给协议用；REST 清单/调用在去掉 /sse 的根上
        self.base = (base_url or settings.mcp_sse_url).rstrip("/")
        if self.base.endswith("/sse"):
            self.rest_base = self.base[: -len("/sse")]
        else:
            self.rest_base = self.base

    def list_remote_tools(self) -> list[dict[str, Any]]:
        """启动/热加载时拉工具清单。

        对应 limbs：ToolRestController 的 GET /api/tools。
        失败返回 []：Agent 仍可只靠 skill / 本地 HTTP 问答，不拖垮 brain。
        """
        url = f"{self.rest_base}/api/tools"
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(url, headers=trace_headers())
                if resp.status_code == 200:
                    data = resp.json()
                    # 兼容 { "tools": [...] } 或直接返回数组
                    return data.get("tools", data if isinstance(data, list) else [])
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP list tools failed: %s", exc)
        return []

    def call_remote_tool(self, name: str, arguments_json: str = "{}") -> str:
        """真正执行远端工具 —— 外层 mcp_* StructuredTool 最终都落到这里。

        对应 limbs：POST /api/tools/{name}，body 为 JSON。
        成功/失败都返回字符串（不抛给图）：让模型自己读 status/body 再组织回复。
        body 截断到 2000，避免把超长响应塞进对话上下文。
        """
        url = f"{self.rest_base}/api/tools/{name}"
        try:
            with httpx.Client(timeout=20.0) as client:
                resp = client.post(
                    url,
                    content=arguments_json,  # 已是 JSON 字符串，不再二次 dumps
                    headers=trace_headers({"Content-Type": "application/json"}),
                )
                return f"status={resp.status_code} body={resp.text[:2000]}"
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP call failed | tool=%s | err=%s", name, exc)
            return f"mcp call error: {exc}"

    def as_langchain_tools(self) -> list[StructuredTool]:
        """把远端清单 → 一串 StructuredTool，供 create_agent(tools=...) 使用。

        每条工具：
          name        = mcp_{远端名}     （挂到外层菜单上的名字）
          description = limbs 返回的说明（模型靠它选型）
          args_schema = Pydantic 模型   （模型靠它填参）
          func        = 闭包，内部再 call_remote_tool
        """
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
        """单个远端工具 → 一个 StructuredTool。

        已知工具（searchKnowledge / echoTime）给专用 schema，模型更好填；
        其它走通用 McpCallArgs（整段 JSON）。
        闭包里写死 name：≈ Java for 循环里的 final 拷贝，防止变量被后续迭代改掉。
        """
        if name == "searchKnowledge":

            def _search(query: str) -> str:
                # LangGraph 调到本函数时，才真正 HTTP 打 limbs
                return self.call_remote_tool(
                    name,
                    json.dumps({"query": query}, ensure_ascii=False),
                )

            return StructuredTool.from_function(
                func=_search,
                name=f"mcp_{name}",
                description=desc,
                args_schema=SearchKnowledgeArgs,
            )

        if name == "echoTime":

            def _echo() -> str:
                return self.call_remote_tool(name, "{}")

            return StructuredTool.from_function(
                func=_echo,
                name=f"mcp_{name}",
                description=desc,
                args_schema=EchoTimeArgs,
            )

        # 兜底：模型传入 arguments_json 字符串
        def _run(arguments_json: str = "{}") -> str:
            return self.call_remote_tool(name, arguments_json)

        return StructuredTool.from_function(
            func=_run,
            name=f"mcp_{name}",
            description=desc,
            args_schema=McpCallArgs,
        )


def load_mcp_tools() -> list[StructuredTool]:
    """对外唯一入口：Agent 启动 collect_tools() / get_agent 热加载时调用。

    返回的列表会被滤掉 INTERNAL_MCP_TOOLS（案例夹具留给 skill 内部用），
    剩下的 mcp_* 才进外层 create_agent 菜单。
    """
    return McpClient().as_langchain_tools()
