"""案例二：读原始网页的那些轮次，不能留在父的对话里。

为什么这里非要父子
    填价格档、SLA、变更、来源之前，得先有一个模型把定价页读完，中间还会按页追问。
    这些轮次若发生在父的对话里，原始页就整段留在父的消息列表里，先查到的数字会被挤掉。
    子 agent 是一份新对话：它看得到原始页，函数返回后这份对话丢掉。
    父的消息列表只追加返回值，也就是四栏。父自己不再读页。
    四栏合同是静态的，规定的是交回什么；父子规定的是阅读过程不回流。
    只靠父多挂一个「搜索」工具解决不了，搜索结果仍会追加进父的同一份对话。

什么是静态的，什么是这次才决定的
    OUTPUT_FIELDS 是子角色的输出合同，提前写死：价格档、SLA、变更、来源。
    合同不随用户换一种问法而增加栏位。要新增「市场份额」，得改这组字段。
    这次查哪几家不是写死的。run 的 companies 参数就是父模型填进工具参数的那一项，
    甲、乙、丙可以只查其中一家。原始页上的具体数字也不写在父模型的提示词里。

和 intent_agents.py 的对应关系
    ask_competitor 相当于那边的 ask_order_agent：父的 tools 里放的是这个派活函数。
    子角色现用现跑，原始页相当于子角色自己的消息列表，函数返回后就丢掉。
运行 `python -m demo.cases.context_isolation` 时，子模型调用 limbs 的 getCompetitorPage
读原始页；父模型只有 ask_competitor，拿到的是子模型的最终回答，不是原始页。
`run()` 仍是不调模型的边界函数，给测试用。
"""

from __future__ import annotations

from demo.cases import banner

# 父侧允许收到的字段。ask_competitor 的返回值只能从这里面取。
OUTPUT_FIELDS = ("price_tier", "sla", "changes", "source")

# raw 整页只在本字典和 ask_competitor 的局部变量里出现。
# RAW_PAGE:: 是哨兵，父消息里一旦出现就说明原始页漏过去了。
_PAGES = {
    "甲": {
        "raw": "RAW_PAGE::甲\n" + ("甲公司定价页条款与历史公告。\n" * 40),
        "price_tier": "标准版 99 元/月",
        "sla": "99.9%/月",
        "changes": ["3 月上调标准版价格"],
        "source": "https://jia.example/pricing",
    },
    "乙": {
        "raw": "RAW_PAGE::乙\n" + ("乙公司服务协议全文。\n" * 40),
        "price_tier": "专业版 199 元/月",
        "sla": "99.99%/年",
        "changes": ["1 月把可用性口径从月改成年"],
        "source": "https://yi.example/pricing",
    },
    "丙": {
        "raw": "RAW_PAGE::丙\n" + ("丙公司变更日志。\n" * 40),
        "price_tier": "企业版面议",
        "sla": "99.5%/月",
        "changes": ["2 月新增工单响应时限"],
        "source": "https://bing.example/pricing",
    },
}


def ask_competitor(company: str) -> dict:
    """读完一家的原始页，按合同交回四栏。page["raw"] 不进入返回值。"""
    page = _PAGES[company]
    return {field: page[field] for field in OUTPUT_FIELDS}


def parent_messages(question: str, companies: list[str]) -> list[dict]:
    """拼父模型的消息列表：用户问题，加上每家一条工具结果。

    这里没有把 _PAGES[*]["raw"] 追加进去。父模型做对比时只能看见四栏，
    SLA 一个写「月」、一个写「年」这种口径冲突，也只能在这四栏上裁决。
    """
    messages: list[dict] = [{"role": "user", "content": question}]
    for company in companies:
        messages.append(
            {
                "role": "tool",
                "name": "ask_competitor",
                "content": ask_competitor(company),
            }
        )
    return messages


def raw_leaked(messages: list[dict]) -> bool:
    """父消息的字符串形式里是否出现了原始页哨兵。"""
    blob = str(messages)
    return any(f"RAW_PAGE::{company}" in blob for company in _PAGES)


def run(companies: list[str] | None = None) -> dict:
    question = "对比甲、乙、丙的定价、SLA 和近三个月变更"
    # 默认三家都查。测试会改成只查一家，说明公司名单是调用参数，不是合同的一部分。
    selected = companies or ["甲", "乙", "丙"]
    messages = parent_messages(question, selected)
    return {
        "output_fields": OUTPUT_FIELDS,
        "companies": selected,
        "messages": messages,
        "raw_leaked": raw_leaked(messages),
    }


def main() -> None:
    """父模型按公司派发。读原始页的工具只挂在子模型身上。"""
    import re

    from langchain_core.tools import tool

    from demo.cases.limbs_tools import (
        ensure_limbs,
        get_competitor_page,
        message_blob,
        run_agent,
    )

    @tool("askCompetitor")
    def ask_competitor(company: str) -> str:
        """派子模型阅读一家竞品的原始定价页，只交回价格档、SLA、变更、来源。"""
        messages = run_agent(
            label=f"竞品子 agent/{company}",
            tools=[get_competitor_page],
            system_prompt=(
                "你只负责这一家公司。必须调用 getCompetitorPage。"
                "然后只输出一个 JSON 对象，键为 price_tier、sla、changes、source。"
                "不要粘贴 RAW_PAGE 开头的原文。"
            ),
            user=f"阅读{company}的定价页并按四栏交卷。",
        )
        text = message_blob(messages)
        # 子模型若把原文带进最终回答，父侧仍然只留 JSON；留不下来就明确说没交卷。
        matched = re.search(r"\{[^{}]*\}", text, re.S)
        if matched and "RAW_PAGE::" not in matched.group(0):
            return matched.group(0)
        if "RAW_PAGE::" in text:
            return "子模型未按四栏交卷，原始页已丢弃"
        return text

    banner("案例二  原始页只出现在调用 getCompetitorPage 的那份对话里")
    ensure_limbs()
    parent_messages = run_agent(
        label="父 agent",
        tools=[ask_competitor],
        system_prompt=(
            "你对比竞品。必须分别调用 askCompetitor，公司依次为甲、乙、丙。"
            "你没有读取原始页的工具。最后用中文写一段对比，不要编造工具没返回的数字。"
        ),
        user="对比甲、乙、丙的定价、SLA 和近三个月变更",
        recursion=20,
    )
    print(f"  原始页进入父对话 -> {'RAW_PAGE::' in message_blob(parent_messages)}")


if __name__ == "__main__":
    main()
