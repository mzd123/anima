"""案例五：查看日志的那些轮次不能留在主对话里。

为什么这里非要父子
    和案例二是同一类问题。14:02、错误率 30% 已经确认。接着要判断堆栈是不是证据，
    查看的模型必须读到那一大段 DNS 原文，中间还可能继续翻页。
    这些轮次若在主对话里，熔断只能阻止下一次调用，删不掉已经写进去的正文，
    结论会被尾部的 DNS 带偏，已确认事实还在列表前部，权重却没了。
    子 agent 是这一路自己的对话：原文留在子对话里，整段丢掉，父只追加
    「这一路没有结论」。14:02 和 30% 仍在父的列表里。
    父多挂一个查日志工具解决不了，工具正文还是进父的对话。
    若超长结果由程序在进列表之前直接滤掉、中间没有模型要读原文，那一步不必建子 agent。

两条消息列表的差别
    query_logs_child 把 fetch_logs 的原文留在局部变量 raw 里。正文过长或带堆栈哨兵时，
    只返回 source / status / error 三条。parent_messages 追加的是这个短记录，
    所以已确认事实还在，堆栈不在。
    single_agent_messages 是对照：同一个工具的原文直接进主对话。熔断若写在这之后，
    也只能禁止下一次调用，RAW_STACKTRACE 已经在列表里了。

子角色在这里的作用就是默认丢掉原始输出。若单个 agent 在工具结果进消息列表之前
先滤成同样的短记录，效果相同。本文件把这两种列表并排摆出来。
"""

from __future__ import annotations

from demo.cases import banner

# 查日志之前已经确认的事实。主对话必须继续带着它们，不能被后续工具输出替换掉。
CONFIRMED = (
    "超时从 14:02 开始",
    "支付网关错误率 30%",
)
# 堆栈哨兵。出现在父消息里就说明原始输出没有被丢掉。
_STACK_MARKER = "RAW_STACKTRACE"


def fetch_logs() -> str:
    """模拟一次成功的日志查询。调用没有失败，正文却不能当作证据。"""
    return _STACK_MARKER + "\n" + ("DNS timeout at yesterday's deploy\n" * 80)


def query_logs_child() -> dict:
    """日志这一路的边界：读原始输出，判断能不能用，只把结论交回父侧。

    raw 出了这个函数就不再被引用。返回的字典里没有堆栈正文。
    """
    raw = fetch_logs()
    if _STACK_MARKER in raw or len(raw) > 500:
        return {
            "source": "logs",
            "status": "no_conclusion",
            "error": "volume_exceeded",
        }
    return {"source": "logs", "status": "ok", "evidence": raw}


def parent_messages() -> list[dict]:
    """主对话。state 放已确认事实，tool 只放子角色交回的短记录。"""
    return [
        {"role": "user", "content": "支付超时，先给结论和证据"},
        {"role": "state", "content": "已确认：" + "；".join(CONFIRMED)},
        {"role": "tool", "name": "query_logs", "content": query_logs_child()},
    ]


def single_agent_messages() -> list[dict]:
    """对照列表。工具结果没有过滤，堆栈紧跟在已确认事实后面。"""
    return [
        {"role": "user", "content": "支付超时，先给结论和证据"},
        {"role": "assistant", "content": "已确认：" + "；".join(CONFIRMED)},
        {"role": "tool", "name": "query_logs", "content": fetch_logs()},
    ]


def run() -> dict:
    parent = parent_messages()
    single = single_agent_messages()
    parent_blob = str(parent)
    single_blob = str(single)
    return {
        "parent_messages": parent,
        "parent_chars": len(parent_blob),
        "single_chars": len(single_blob),
        "parent_has_stack": _STACK_MARKER in parent_blob,
        "single_has_stack": _STACK_MARKER in single_blob,
        "parent_keeps_confirmed": all(item in parent_blob for item in CONFIRMED),
    }


def main() -> None:
    """查日志的模型调用 limbs 的 queryLogs。主对话只拿到削过的短记录。"""
    from langchain_core.tools import tool

    from demo.cases.limbs_tools import ensure_limbs, message_blob, query_logs, run_agent

    @tool("askLogs")
    def ask_logs() -> str:
        """派子模型查看支付日志。原始堆栈不会交回。"""
        messages = run_agent(
            label="日志子 agent",
            tools=[query_logs],
            system_prompt=(
                "必须调用 queryLogs。如果正文含 RAW_STACKTRACE 或只是发布堆栈，"
                "只回复这一个 JSON，不要粘贴日志原文："
                '{"source":"logs","status":"no_conclusion","error":"volume_exceeded"}'
            ),
            user="判断这段日志是不是支付超时的证据。",
        )
        text = message_blob(messages)
        child_leaked = "RAW_STACKTRACE" in text
        print(f"    子对话里有堆栈原文 -> {child_leaked}")
        if child_leaked or len(text) > 800:
            return '{"source":"logs","status":"no_conclusion","error":"volume_exceeded"}'
        return text

    banner("案例五  堆栈留在调用 queryLogs 的那份对话里")
    ensure_limbs()
    parent_messages = run_agent(
        label="父 agent",
        tools=[ask_logs],
        system_prompt=(
            "已确认：超时从 14:02 开始；支付网关错误率 30%。"
            "必须调用 askLogs 查看日志这一路。不要编造工具没返回的根因。"
            "用一两句中文给出目前能说的结论。"
        ),
        user="支付超时，先给结论和证据。",
    )
    blob = message_blob(parent_messages)
    print(f"  堆栈进入父对话 -> {'RAW_STACKTRACE' in blob}")
    print(f"  已确认事实仍在 -> {'14:02' in blob and '30%' in blob}")


if __name__ == "__main__":
    main()
