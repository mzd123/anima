"""做法 5：一个意图一个 Agent（按用户问题路由）。

对照 deep_agent.py：
- deep_agent：prompt 写死「派两类原因」，演示拆任务形状
- 本文件：主 Agent 只负责识别意图，按问题决定派谁；子 Agent 各管一类意图

结构：
  用户问题
    → 路由 Agent（无业务工具，只有派活工具）
    → 意图「查订单」→ 订单 Agent（仅 get_order）
    → 意图「查政策」→ 政策 Agent（仅 get_cancel_policy）
    → 路由汇总成最终回答

跑法（在 brain 目录）：
  .venv/bin/python -m demo.intent_agents
"""

from __future__ import annotations

from langchain.agents import create_agent
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

from demo.common import (
    QUESTION,
    banner,
    build_llm,
    get_cancel_policy,
    get_order,
    last_text,
)

# 三条样例：分别只打订单、只打政策、两个意图都有 —— 看路由是否按问题选
SAMPLES = [
   # "订单 10086 现在什么状态？金额多少？",
   # "超时未支付会扣钱吗？",
   # QUESTION,  # 「我的订单为什么被取消了？订单号 10086」→ 通常先查单再查政策
    "订单 10086 现在什么状态，现在超时策略是啥"
]


def _run_intent_agent(
    *,
    label: str,
    tools: list,
    system_prompt: str,
    task: str,
) -> str:
    """起一个只服务单一意图的子 Agent，独立消息列表，看不到路由侧历史。"""
    print(f"  ---- [{label}] 启动 | 交办：{task} ----")
    sub = create_agent(
        model=build_llm(),
        tools=tools,
        system_prompt=system_prompt,
    )
    result = sub.invoke(
        {"messages": [HumanMessage(content=task)]},
        config={"recursion_limit": 8},
    )
    text = last_text(result["messages"])
    print(f"  ---- [{label}] 交回：{text} ----")
    return text or "(子 Agent 无正文)"


@tool
def ask_order_agent(task: str) -> str:
    """查订单意图：把「查状态/金额/取消原因」类问题派给订单 Agent。"""
    print(f"    [路由] 识别到意图=查订单 -> ask_order_agent({task!r})")
    return _run_intent_agent(
        label="订单 Agent",
        tools=[get_order],
        system_prompt=(
            "你是订单意图 Agent，只处理查单。"
            "必须调用 get_order；用一两句中文交回事实，不要谈政策。"
        ),
        task=task,
    )


@tool
def ask_policy_agent(task: str) -> str:
    """查政策意图：把「会不会扣款/取消规则」类问题派给政策 Agent。"""
    print(f"    [路由] 识别到意图=查政策 -> ask_policy_agent({task!r})")
    return _run_intent_agent(
        label="政策 Agent",
        tools=[get_cancel_policy],
        system_prompt=(
            "你是政策意图 Agent，只处理取消政策。"
            "必须调用 get_cancel_policy；用一两句中文交回规则，不要查订单。"
        ),
        task=task,
    )


def _router():
    """路由 Agent：按用户问题选意图工具，不自己碰业务工具。"""
    return create_agent(
        model=build_llm(),
        tools=[ask_order_agent, ask_policy_agent],
        system_prompt=(
            "你是路由 Agent。根据用户问题判断意图，再派给对应 Agent：\n"
            "- 查订单状态/金额/取消原因 → ask_order_agent\n"
            "- 取消是否扣款、政策规则 → ask_policy_agent\n"
            "可以只调一个，也可以两个都调（先订单后政策）；"
            "与意图无关的不要调。最后用中文汇总回答用户，不要编造工具没返回的信息。"
        ),
    )


def main() -> None:
    banner("5/5  一个意图一个 Agent：按用户问题路由")
    router = _router()
    for i, question in enumerate(SAMPLES, start=1):
        print(f"\n----- 样例 {i}/{len(SAMPLES)} -----")
        print(f"用户：{question}")
        result = router.invoke(
            {"messages": [HumanMessage(content=question)]},
            config={"recursion_limit": 16},
        )
        print(f"  最终回答 -> {last_text(result['messages'])}")


if __name__ == "__main__":
    main()
