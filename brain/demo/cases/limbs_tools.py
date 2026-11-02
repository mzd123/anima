"""案例 demo 调用本地 limbs。

limbs 是这个仓库的 MCP 工程。脚手架里 brain 实际打的是它的 REST：

    GET  http://127.0.0.1:8081/api/tools
    POST http://127.0.0.1:8081/api/tools/{name}

工具返回的正文在 Java {@code CaseFixtureTools} 里写死。
本文件只把这次 HTTP 调用包成 LangChain 工具，交给 create_agent。
模型选择调哪个工具、参数填什么；夹具内容不在 Python 里再写一份。

先在 limbs 目录执行 {@code mvn spring-boot:run}，再跑案例。
"""

from __future__ import annotations

import json

import httpx
from langchain.agents import create_agent
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.tools import tool

from app.core.config import settings
from demo.common import build_llm, last_text


def limbs_rest_base() -> str:
    """从 MCP SSE 地址得到 REST 根路径。默认 http://127.0.0.1:8081。"""
    base = settings.mcp_sse_url.rstrip("/")
    if base.endswith("/sse"):
        base = base[: -len("/sse")]
    return base


def ensure_limbs() -> None:
    """案例工具没挂上时直接停下，避免模型在没有夹具的情况下编造。"""
    url = f"{limbs_rest_base()}/api/tools"
    try:
        response = httpx.get(url, timeout=3.0)
        response.raise_for_status()
        names = [item.get("name") for item in response.json().get("tools", [])]
    except Exception as exc:
        raise SystemExit(
            f"本地 limbs 不可用：{url}。请先在 limbs 目录执行 mvn spring-boot:run。({exc})"
        ) from exc
    if "getOrder" not in names:
        print(f"  limbs 已响应 {url}，工具列表里没有 getOrder：{names}")
        raise SystemExit(
            "limbs 已启动，但工具列表里没有 getOrder。请重新编译并启动 limbs，让 CaseFixtureTools 生效。"
        )
    else:
        print(f"  limbs 可用 {url}，已挂上 getOrder，工具列表：{names}")


def call_limbs(name: str, arguments: dict | None = None) -> str:
    """POST /api/tools/{name}，把 Java 返回的 result 原文交给模型。"""
    url = f"{limbs_rest_base()}/api/tools/{name}"
    response = httpx.post(url, json=arguments or {}, timeout=20.0)
    response.raise_for_status()
    payload = response.json()
    if not payload.get("ok", False):
        return str(payload.get("error") or payload)
    return str(payload.get("result", ""))


@tool("getOrder")
def get_order(order_id: str) -> str:
    """按订单号查询实付金额和优惠券。不办理退款，也不返回可退金额。"""
    return call_limbs("getOrder", {"orderId": order_id})


@tool("lookupPayChannel")
def lookup_pay_channel(order_id: str) -> str:
    """查询订单原支付渠道，只读，不扣款。"""
    return call_limbs("lookupPayChannel", {"orderId": order_id})


@tool("submitRefund")
def submit_refund(order_id: str, amount: int) -> str:
    """按订单号提交退款。amount 为调用方填写的金额，单位元。"""
    return call_limbs("submitRefund", {"orderId": order_id, "amount": amount})


@tool("getCompetitorPage")
def get_competitor_page(company: str) -> str:
    """读取一家竞品的原始定价页全文。公司名只能是甲、乙、丙。"""
    return call_limbs("getCompetitorPage", {"company": company})


@tool("getPaymentDiff")
def get_payment_diff() -> str:
    """返回支付回调改动的 diff。不含实现者的解释。"""
    return call_limbs("getPaymentDiff")


@tool("searchFlights")
def search_flights() -> str:
    """查询出差可选航班。返回 JSON，含到达时间、价格和宣传语。"""
    return call_limbs("searchFlights")


@tool("searchHotels")
def search_hotels() -> str:
    """查询出差可选酒店。返回 JSON，含入住截止、价格、是否开票和宣传语。"""
    return call_limbs("searchHotels")


@tool("queryLogs")
def query_logs() -> str:
    """拉取支付超时排查用的日志原文。"""
    return call_limbs("queryLogs")


def run_agent(
    *,
    label: str,
    tools: list,
    system_prompt: str,
    user: str,
    recursion: int = 12,
) -> list[BaseMessage]:
    """跑一轮真实大模型。工具函数内部会打到本地 limbs。"""
    print(f"  ---- [{label}] 启动 ----")
    agent = create_agent(model=build_llm(), tools=tools, system_prompt=system_prompt)
    result = agent.invoke(
        {"messages": [HumanMessage(content=user)]},
        config={"recursion_limit": recursion},
    )
    messages = result["messages"]
    print_trace(messages)
    return messages


def print_trace(messages: list[BaseMessage]) -> None:
    """打印模型发起的工具调用，以及 limbs 交回的正文摘要。"""
    for message in messages:
        for call in getattr(message, "tool_calls", None) or []:
            print(f"    模型调用 {call.get('name')} 参数={call.get('args')}")
        if getattr(message, "type", "") == "tool":
            text = message.content if isinstance(message.content, str) else str(message.content)
            preview = text if len(text) <= 240 else text[:240] + "…"
            print(f"    limbs 返回 {getattr(message, 'name', '')}: {preview}")
    print(f"    最终回答 -> {last_text(messages)}")


def tool_text(messages: list[BaseMessage], name: str) -> str:
    """取某次工具调用交回的正文。同名多次时用最后一次。"""
    found = ""
    for message in messages:
        if getattr(message, "type", "") == "tool" and getattr(message, "name", "") == name:
            found = message.content if isinstance(message.content, str) else str(message.content)
    return found


def message_blob(messages: list[BaseMessage]) -> str:
    parts: list[str] = []
    for message in messages:
        content = getattr(message, "content", "")
        parts.append(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False))
    return "\n".join(parts)
