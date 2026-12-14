"""做法 1：Anima 现在的形状。

代码按关键词决定调哪个工具，把结果贴进提示词，模型只负责写一段回答。
模型看不到工具列表，也不能自己再要一次数据。
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage

from demo.common import QUESTION, banner, build_llm, get_order


def answer(question: str) -> str:
    print(f"用户：{question}")
    tool_note = ""
    # 对应 AnimaAgent._maybe_use_tools：关键词命中才调，未命中就直接问模型。
    if "订单" in question:
        print("  代码命中关键词「订单」-> 调用 get_order，模型不参与选择")
        tool_note = get_order.invoke({"order_id": "10086"})
    else:
        print("  未命中关键词 -> 不调工具")

    # 工具结果先拼进消息，再只调一次大模型。模型看不到工具列表，不能自己再查政策。
    llm = build_llm()
    messages = [
        SystemMessage(content="你是出行客服。只用下面给出的工具结果回答，不要编造没提供的政策。用一两句中文。"),
        HumanMessage(content=f"用户问题：{question}\n工具结果：{tool_note or '无'}"),
    ]
    print("  调用 llm.invoke（只此一次）")
    response = llm.invoke(messages)
    reply = str(response.content)
    print(f"  模型只组织语言 -> {reply}")
    return reply


def main() -> None:
    banner("1/4  Anima 现状：关键词路由 + 一次回答")
    answer(QUESTION)


if __name__ == "__main__":
    main()
