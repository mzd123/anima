"""本地 HTTP 工具（不经过 limbs）。

@tool("名字") 把函数注册成 LangChain StructuredTool：
  - name / docstring 进入工具描述，供 ReAct 模型选型
  - Agent 通过 tool.invoke({...}) 调用；进出日志由 AnimaIOCallback 统一打

基址见 .env 的 HTTP_TOOL_BASE_URL（默认 httpbin）。
"""

from __future__ import annotations

import httpx
from langchain_core.tools import tool

from app.core.config import settings
from app.core.trace import trace_headers


@tool("http_get")
def http_get(path: str) -> str:
    """对配置的 HTTP_TOOL_BASE_URL 发起 GET 请求，path 为相对路径，如 /get。"""
    url = f"{settings.http_tool_base_url.rstrip('/')}/{path.lstrip('/')}"
    try:
        with httpx.Client(timeout=15.0) as client:
            # 下游若认 X-Trace-Id 可串联；httpbin 会在 body 里回显 headers
            resp = client.get(url, headers=trace_headers())
            # 返回字符串：后续进 ToolMessage，再喂给下一轮模型
            return f"status={resp.status_code} body={resp.text[:2000]}"
    except Exception as exc:  # noqa: BLE001
        return f"http_get error: {exc}"


@tool("http_post_json")
def http_post_json(path: str, json_body: str) -> str:
    """对配置的 HTTP_TOOL_BASE_URL 发起 POST JSON，json_body 为 JSON 字符串。"""
    url = f"{settings.http_tool_base_url.rstrip('/')}/{path.lstrip('/')}"
    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(
                url,
                content=json_body,
                headers=trace_headers({"Content-Type": "application/json"}),
            )
            return f"status={resp.status_code} body={resp.text[:2000]}"
    except Exception as exc:  # noqa: BLE001
        return f"http_post_json error: {exc}"


# collect_tools() 会把这份列表并入 create_agent 的 tools=
HTTP_TOOLS = [http_get, http_post_json]
