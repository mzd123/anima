"""做法 3：直接画 LangGraph。

图在跑，不是模型在决定下一步。本文件的图长这样：

    START
      │  固定边：一启动就查订单
      ▼
    lookup          节点：读订单，把金额和原因写进 state
      │  条件边：看金额，返回下一个节点的名字
      ├── 金额 > 100 ──► human_gate ──固定边──► reply ──► END
      └── 金额 <= 100 ────────────────────────► reply ──► END

订单 10086 金额 128，实际走的是上面那条：
    lookup → human_gate（第一次 invoke 在这里暂停）
           → 调用方用 Command(resume="approve") 再 invoke 一次
           → human_gate 记为已审批 → reply 调大模型 → END

金额不超过 100 时不会进 human_gate，lookup 之后直接 reply。
"""

from __future__ import annotations

from typing import TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from demo.common import ORDERS, QUESTION, banner, build_llm


class RefundState(TypedDict, total=False):
    """整张图共用的一张表。节点只返回自己改动的字段，框架负责合并。"""

    question: str
    order_id: str
    amount: int  # lookup 写入
    reason: str  # lookup 写入
    approved: bool  # human_gate 写入；没走过该节点时不存在
    answer: str  # reply 写入


def lookup(state: RefundState) -> dict:
    """第 1 个节点。只查订单，不决定后面去哪。"""
    row = ORDERS[state["order_id"]]
    print(f"  节点 lookup：代码查订单 {row['order_id']}，金额 {row['amount']}，原因 {row['reason']}")
    return {"amount": row["amount"], "reason": row["reason"]}


def route_after_lookup(state: RefundState) -> str:
    """lookup 之后的条件边。返回值必须是下面登记过的节点名。"""
    if state["amount"] > 100:
        print("  边 route：金额 > 100 -> human_gate")
        return "human_gate"
    print("  边 route：金额 <= 100 -> reply")
    return "reply"


def human_gate(state: RefundState) -> dict:
    """第 2 个节点，只有金额 > 100 才进。

    interrupt() 会把图停住，并把 payload 交给调用方。
    调用方用 Command(resume=...) 再次 invoke 时，本节点会从头再执行一遍；
    这次 interrupt() 不再暂停，直接返回 resume 里传入的值。
    """
    decision = interrupt(
        {"order_id": state["order_id"], "amount": state["amount"], "hint": "金额超过 100，等待人工审批"}
    )
    print(f"  节点 human_gate：人工决定 = {decision}")
    return {"approved": decision == "approve"}


def reply(state: RefundState) -> dict:
    """走到回复节点后才调大模型。走哪条边已经由代码决定，模型只组织语言。"""
    approved = "通过" if state.get("approved") else "未通过"
    llm = build_llm()
    print("  节点 reply：调用 llm.invoke")
    response = llm.invoke(
        [
            SystemMessage(content="你是出行客服。只根据给定事实用一两句中文回答，不要编造政策，也不要声称自己查过工具。"),
            HumanMessage(
                content=(
                    f"用户问题：{state.get('question', '')}\n"
                    f"订单号：{state.get('order_id', '')}\n"
                    f"金额：{state.get('amount', '')}\n"
                    f"取消原因：{state.get('reason', '')}\n"
                    f"人工审批：{approved}"
                )
            ),
        ]
    )
    text = str(response.content)
    print(f"  节点 reply -> {text}")
    return {"answer": text}


def build():
    """把节点和边登记成一张图。compile 之后才能 invoke。"""
    graph = StateGraph(RefundState)
    graph.add_node("lookup", lookup)
    graph.add_node("human_gate", human_gate)
    graph.add_node("reply", reply)
    # START → lookup：没有分支
    graph.add_edge(START, "lookup")
    # lookup 结束时调用 route_after_lookup，用它的返回值选下一节点
    graph.add_conditional_edges("lookup", route_after_lookup, ["human_gate", "reply"])
    # 审批节点出去只有一条路
    graph.add_edge("human_gate", "reply")
    graph.add_edge("reply", END)
    # checkpointer 把暂停时的 state 记在内存里，第二次 invoke 才能接着跑
    return graph.compile(checkpointer=MemorySaver())


def main() -> None:
    banner("3/4  LangGraph：边由代码决定，金额超限则暂停等人")
    print(f"用户：{QUESTION}")
    app = build()
    # thread_id 用来找回刚才暂停的那次执行。两次 invoke 必须用同一个 id。
    config = {"configurable": {"thread_id": "refund-10086"}}

    # 第一次：START → lookup → human_gate。interrupt 抛出后函数返回，reply 还没跑。
    paused = app.invoke({"question": QUESTION, "order_id": "10086"}, config)
    pending = paused.get("__interrupt__")
    print(f"  图已暂停，抛给调用方的审批请求：{pending}")

    # 第二次：从 human_gate 重跑。interrupt 得到 "approve"，然后 human_gate → reply → END。
    print("  调用方同意后续跑 Command(resume='approve')")
    done = app.invoke(Command(resume="approve"), config)
    print(f"  最终回答 -> {done['answer']}")


if __name__ == "__main__":
    main()
