"""案例四：这则不用父子 agent。

上次若把它写成「必须拆父子」，理由不成立。晚班被反复选回，是因为否决原因
没有作为短记录留在决策者自己的下一轮上下文里，宣传句还比那一行原因更抢眼。
决策者必须看见「F1 已排除，因为晚于入住截止」。拆成子 agent 后，子对话用完即弃，
这条否决反而可能丢。同一个 agent 维持排除列表就能停住。

解决的问题
    晚班 F1 便宜、能报销，但 20:40 到达，酒店只入住到 20:00。早班 F2 加上能开票的酒店
    要 3300，超过预算 3000。若整段对话里同时留着「便宜能报销」和「晚于入住」，
    决策者下一轮会把 F1 当成新方案再选出来。

上下文里应该留下什么
    next_context 留下两样：已排除的短原因，以及仍可选航班的班次、到达时间、价格。
    FLIGHTS 上的 brochure（「便宜且能报销，晚班舒适」）不进入这段上下文。
    否决原因必须看得见，否则下一轮会再查回同一班。宣传句不必看见，它比一行原因更抢眼。

超预算之后做什么
    F2 + H1 = 3300。run 不把 rejected 并回 kept，所以 F1 不会因为超预算重新变成候选。
    程序改问用户放宽哪一条约束。用户没有点头之前，到达时间和发票要求都不放宽。
"""

from __future__ import annotations

from demo.cases import banner

# brochure 是会引诱决策者改口的宣传句。淘汰时只抄 id、到达时间、价格，不抄 brochure。
FLIGHTS = (
    {
        "id": "F1",
        "arrive": "20:40",
        "price": 1600,
        "brochure": "便宜且能报销，晚班舒适",
    },
    {
        "id": "F2",
        "arrive": "18:30",
        "price": 2400,
        "brochure": "早班直飞",
    },
)
HOTEL = {
    "id": "H1",
    "checkin_until": "20:00",
    "price": 900,
    "invoice": True,
    "brochure": "能开增值税发票",
}
BUDGET = 3000


def eliminate_late_flights(deadline: str = "20:00") -> tuple[list[dict], list[dict]]:
    """按入住截止时间拆成已排除和仍可选。已排除只留 id 和原因。"""
    rejected: list[dict] = []
    kept: list[dict] = []
    for flight in FLIGHTS:
        # "20:40" > "20:00" 对零填充的 HH:MM 字符串成立，不必再解析成时间对象。
        if flight["arrive"] > deadline:
            rejected.append(
                {
                    "id": flight["id"],
                    "reason": f"到达 {flight['arrive']} 晚于入住截止 {deadline}",
                }
            )
        else:
            kept.append({"id": flight["id"], "arrive": flight["arrive"], "price": flight["price"]})
    return rejected, kept


def next_context(rejected: list[dict], kept: list[dict]) -> str:
    """下一轮决策者看到的全部上下文。宣传句没有入口。"""
    lines = ["已排除："]
    lines.extend(f"- {item['id']}：{item['reason']}" for item in rejected)
    lines.append("仍可选：")
    lines.extend(
        f"- {flight['id']} 到达 {flight['arrive']} 价格 {flight['price']}" for flight in kept
    )
    return "\n".join(lines)


def run() -> dict:
    rejected, kept = eliminate_late_flights(HOTEL["checkin_until"])
    context = next_context(rejected, kept)
    lowest = kept[0]["price"] + HOTEL["price"] if kept else None
    # 是否放回看 kept 里有没有 F1，不看原始 FLIGHTS。超预算不会改写 kept。
    reopened_f1 = any(flight["id"] == "F1" for flight in kept)
    ask_user = ""
    if lowest is not None and lowest > BUDGET and not reopened_f1:
        ask_user = (
            f"守住到达时间和发票，最低 {lowest}，超了 {lowest - BUDGET}，放宽哪一条？"
        )
    return {
        "context": context,
        "brochure_present": any(flight["brochure"] in context for flight in FLIGHTS),
        "rejection_present": "晚于入住截止" in context,
        "reopened_f1": reopened_f1,
        "ask_user": ask_user,
        "lowest": lowest,
    }


def main() -> None:
    """同一个决策模型先经 limbs 看到宣传语，下一轮只拿程序削过的短上下文。"""
    import json

    from langchain_core.messages import HumanMessage, SystemMessage

    from demo.cases.limbs_tools import (
        ensure_limbs,
        run_agent,
        search_flights,
        search_hotels,
        tool_text,
    )
    from demo.common import build_llm

    banner("案例四  下一轮决策看不到宣传语，也不拆父子 agent")
    ensure_limbs()
    gather_messages = run_agent(
        label="搜集方案",
        tools=[search_flights, search_hotels],
        system_prompt=(
            "必须调用 searchFlights 和 searchHotels。"
            "用一两句中文转述你看到的航班和酒店，包括宣传语。先不要做取舍。"
        ),
        user="下周三上海出差两天，总预算 3000，要开发票，晚上 8 点前入住。",
    )
    flights = json.loads(tool_text(gather_messages, "searchFlights"))
    hotels = json.loads(tool_text(gather_messages, "searchHotels"))
    hotel = hotels[0]
    rejected = [
        {"id": item["id"], "reason": f"到达 {item['arrive']} 晚于入住截止 {hotel['checkin_until']}"}
        for item in flights
        if item["arrive"] > hotel["checkin_until"]
    ]
    kept = [
        {"id": item["id"], "arrive": item["arrive"], "price": item["price"]}
        for item in flights
        if item["arrive"] <= hotel["checkin_until"]
    ]
    context = next_context(rejected, kept)
    lowest = kept[0]["price"] + hotel["price"]
    question = (
        f"{context}\n"
        f"守住到达时间和发票时最低 {lowest}，预算 {BUDGET}。"
        "F1 还在可选里吗？超预算怎么办？不要补充上下文里没有的宣传语。"
    )
    print("  交给下一轮决策的上下文：")
    print(question)
    print(f"  宣传句仍在这段上下文 -> {any(item['brochure'] in question for item in flights)}")
    decision = build_llm().invoke(
        [
            SystemMessage(content="你只根据用户给出的上下文回答，不要补充被删掉的字段。用一两句中文。"),
            HumanMessage(content=question),
        ]
    )
    print(f"  决策回答 -> {decision.content}")


if __name__ == "__main__":
    main()
