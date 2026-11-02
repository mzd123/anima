"""四种 demo 共用的订单数据、工具，以及大模型客户端。"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from app.core.config import settings

# 同一笔订单，四种做法都围绕它讲，方便对照。
ORDERS: dict[str, dict[str, Any]] = {
    "10086": {
        "order_id": "10086",
        "amount": 128,
        "status": "已取消",
        "reason": "超时未支付",
    }
}

POLICIES: dict[str, str] = {
    "超时未支付": "超过 15 分钟未支付，系统自动取消，不产生扣款。",
    "用户主动取消": "司机接单前可免费取消；接单后取消可能产生取消费。",
}

QUESTION = "我的订单为什么被取消了？订单号 10086"


@tool
def get_order(order_id: str) -> str:
    """按订单号查询状态、金额和取消原因。"""
    row = ORDERS.get(order_id)
    print(f"    [工具 get_order] order_id={order_id} -> {row}")
    if row is None:
        return f"没有订单 {order_id}"
    return (
        f"订单 {row['order_id']} 状态={row['status']} "
        f"金额={row['amount']} 原因={row['reason']}"
    )


@tool
def get_cancel_policy(reason: str) -> str:
    """按取消原因查询对应政策。"""
    text = POLICIES.get(reason, "没有这条取消原因的政策。")
    print(f"    [工具 get_cancel_policy] reason={reason} -> {text}")
    return text


def build_llm() -> ChatOpenAI:
    """创建真正会打到大模型的客户端。

    密钥和 app.agent.service.build_llm 一样，走 settings.llm_api_key：
    没配 LLM_API_KEY 时用代码里的默认 key；环境变量或 brain/.env 会盖过默认值。
    模型名和地址走 LLM_MODEL / LLM_BASE_URL（默认百炼兼容接口）。
    """
    if settings.agent_mock_llm or settings.llm_api_key.startswith("sk-xxx"):
        raise RuntimeError("请配置 LLM_API_KEY，并设 AGENT_MOCK_LLM=false")
    key = settings.llm_api_key
    print(f"  创建 ChatOpenAI | model={settings.llm_model} base={settings.llm_base_url} key={key[:7]}…{key[-4:]} len={len(key)}")
    return ChatOpenAI(
        api_key=key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        temperature=0.2,
    )


def banner(title: str) -> None:
    line = "=" * 60
    print(f"\n{line}\n{title}\n{line}")


def last_text(messages: list[BaseMessage]) -> str:
    for message in reversed(messages):
        if isinstance(message, AIMessage) and message.content and not message.tool_calls:
            return str(message.content)
    return ""
