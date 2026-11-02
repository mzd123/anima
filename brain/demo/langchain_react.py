"""做法 2：LangChain create_agent。

循环形状是固定的（想 -> 调工具 -> 再想），下一步调哪个工具由模型决定。
这条循环底层是一张很小的 LangGraph，业务代码不用自己画边。
"""

from __future__ import annotations

from langchain.agents import create_agent
from langchain_core.messages import HumanMessage

from demo.common import QUESTION, banner, build_llm, get_cancel_policy, get_order, last_text


def main() -> None:
    banner("2/4  LangChain create_agent：模型自己选工具")
    print(f"用户：{QUESTION}")
    print("  循环固定：模型 ->（有 tool_call 就执行）-> 再回到模型，直到给出正文")

    # create_agent 内部会对这个 ChatOpenAI 反复 bind_tools + invoke，直到模型不再要工具。
    llm = build_llm()
    agent = create_agent(
        model=llm,
        tools=[get_order, get_cancel_policy],
        system_prompt="你是出行客服。订单号是 10086。必须先调用 get_order，再按返回的原因调用 get_cancel_policy，然后用一两句中文回答。",
    )
    result = agent.invoke(
        {"messages": [HumanMessage(content=QUESTION)]},
        config={"recursion_limit": 12},
    )
    print(f"  最终回答 -> {last_text(result['messages'])}")


if __name__ == "__main__":
    main()
