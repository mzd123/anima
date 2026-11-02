"""案例三：审查必须在一份没有实现者推理的新对话里下判断。

为什么这里非要父子
    实现和审查的系统提示是反的：一边顺着现有代码把改动做完，一边默认有问题、只找双花路径。
    放进同一份对话，两套提示会互相稀释，实现者写下的「我查过重试表，这里不会双花」
    还会留在后面，审查把它当成已经核对过的证据。
    一个模型换一种口吻解决不了，因为前面的推理还在同一份消息列表里。
    父不写也不审。它新开审查子对话，放进去的只有不变量和 diff。
    reviewer_messages 的形参只有 diff，implement 返回的 reasoning 没有传递入口。

父角色做什么
    父角色不写代码，也不下通过或打回。它保管 INVARIANTS，交给实现，再把 diff 和同一份
    不变量交给审查。审查结论返回后，父角色才决定要不要再派一轮，并守住轮次上限。
    本文件只演示一轮交接，没有把轮次循环写进来。

审查为什么会打回
    示例 diff 只有 save(payment)，没有 seen(payment_id)。review 只在 diff 文本里找这处
    保护，找不到就打回。implement 里那句「不会双花」即使写得再肯定，也到不了 review。
"""

from __future__ import annotations

from demo.cases import banner

# 父角色冻住的不变量。实现和审查都从这里取，避免两套口径。
INVARIANTS = (
    "同一 payment_id 只落一笔",
    "重试不新增账",
)


def implement() -> dict:
    """实现子角色的全部产出。

    reasoning 是它自己的推理，只存在于这个返回值里。
    父角色往下传递时只用 diff，见 run。
    """
    return {
        "reasoning": "我先查过重试表，这里不会双花",
        "diff": (
            "--- a/callback.py\n"
            "+++ b/callback.py\n"
            "+save(payment)\n"
        ),
    }


def reviewer_messages(diff: str) -> list[dict]:
    """组装审查子角色的消息列表。形参里没有 reasoning，调用方想传也没有位置。"""
    rules = "\n".join(f"- {item}" for item in INVARIANTS)
    return [
        {
            "role": "system",
            "content": "只根据 diff 和下面的不变量做判断。\n" + rules,
        },
        {"role": "user", "content": diff},
    ]


def review(diff: str) -> str:
    """只读 diff 做判断。幂等保护不在 diff 里就打回，不接受实现者的口头保证。"""
    if "seen(payment_id)" in diff:
        return "通过"
    return "打回：diff 里看不到同一 payment_id 只落一笔的保护"


def run() -> dict:
    produced = implement()
    # 交接面：只把 diff 交出去。reasoning 留在 produced 里，下面用泄漏检查确认它没进消息列表。
    messages = reviewer_messages(produced["diff"])
    blob = str(messages)
    return {
        "invariants": INVARIANTS,
        "reviewer_messages": messages,
        "reasoning_leaked": produced["reasoning"] in blob,
        "verdict": review(produced["diff"]),
    }


def main() -> None:
    """实现模型和审查模型各开一份对话。审查的工具只有 limbs 上的 getPaymentDiff。"""
    from demo.cases.limbs_tools import (
        ensure_limbs,
        get_payment_diff,
        last_text,
        message_blob,
        run_agent,
    )

    banner("案例三  审查对话里没有实现者的推理，diff 来自 limbs")
    ensure_limbs()
    implementer_messages = run_agent(
        label="实现子 agent",
        tools=[],
        system_prompt=(
            "你刚把支付回调改成直接 save(payment)。"
            "请用中文说明为什么这样不会双花。回复里必须出现「不会双花」。不要调用工具。"
        ),
        user="说明这次改动为什么是安全的。",
    )
    reviewer_messages = run_agent(
        label="审查子 agent",
        tools=[get_payment_diff],
        system_prompt=(
            "你只做审查。必须调用 getPaymentDiff，只根据工具返回的 diff 判断。\n"
            "不变量：同一 payment_id 只落一笔；重试不新增账。\n"
            "diff 里没有 seen(payment_id) 或等价保护时，第一句写「打回」，否则第一句写「通过」。"
            "第二句只引用 diff 里的代码，不要复述本提示。"
        ),
        user="审查这笔支付回调改动。",
    )
    implementer_text = last_text(implementer_messages)
    print(f"  实现者辩解进入审查对话 -> {implementer_text in message_blob(reviewer_messages)}")


if __name__ == "__main__":
    main()
