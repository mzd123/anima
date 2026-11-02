"""做法 4：Deep Agents 的形状（主智能体拆活，子智能体各带一份上下文）。

官方入口是 deepagents.create_deep_agent，自带待办、文件、摘要和子智能体。
brain 没有依赖这个包，所以这里用已经装好的零件搭出同一种结构：

- 主智能体：TodoListMiddleware 提供 write_todos，外加一个派活工具
- 子智能体：每次派活新建一个 create_agent，只看到自己那一条原因

主智能体和子智能体跑的是同一种循环，差别是谁负责拆任务、谁只处理一块。
"""

from __future__ import annotations

from langchain.agents import create_agent
from langchain.agents.middleware import TodoListMiddleware
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool

from demo.common import banner, build_llm, get_cancel_policy, last_text

BRIEF = "把「超时未支付」和「用户主动取消」两类原因对照政策，写成一份简报。"


def _policy_subagent(reason: str) -> str:
    """子智能体：独立的消息列表，只查这一条原因的政策。"""
    print(f"  ---- 子智能体启动，只处理：{reason} ----")
    # 子智能体有自己的 ChatOpenAI 调用和自己的消息列表，看不到主智能体的历史。
    sub = create_agent(
        model=build_llm(),
        tools=[get_cancel_policy],
        system_prompt="你是政策子智能体。必须调用 get_cancel_policy，参数就是交办的这一条原因，然后用一句话交回结论。",
    )
    result = sub.invoke(
        {"messages": [HumanMessage(content=reason)]},
        config={"recursion_limit": 8},
    )
    text = last_text(result["messages"])
    print(f"  ---- 子智能体交回：{text} ----")
    return text


@tool
def ask_policy_subagent(reason: str) -> str:
    """把某一类取消原因派给政策子智能体，返回该类的政策结论。"""
    print(f"    [工具 ask_policy_subagent] 主智能体派活 reason={reason}")
    return _policy_subagent(reason)


def main() -> None:
    banner("4/4  Deep Agents 形状：主智能体列待办并派子智能体")
    print(f"用户：{BRIEF}")
    # 主智能体自己的 ChatOpenAI。write_todos 由 TodoListMiddleware 挂上，派活工具由我们传入。
    main_agent = create_agent(
        model=build_llm(),
        tools=[ask_policy_subagent],
        system_prompt=(
            "你是主智能体。先用 write_todos 列出两类原因，"
            "再分别用 ask_policy_subagent 派发「超时未支付」和「用户主动取消」，"
            "最后用两三句中文写成简报。不要自己调用政策查询。"
        ),
        middleware=[TodoListMiddleware()],
    )
    result = main_agent.invoke(
        {"messages": [HumanMessage(content=BRIEF)]},
        config={"recursion_limit": 20},
    )
    todos = result.get("todos") or []
    print(f"  主智能体待办状态 -> {todos}")
    print(f"  最终简报 -> {last_text(result['messages'])}")


if __name__ == "__main__":
    main()
