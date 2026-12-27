"""系统处理步骤文案（Thought 区：每步开始/结束都推送，不含模型 reasoning）。"""

from __future__ import annotations

from typing import Any, Callable

ProgressFn = Callable[[str], None]


def notify(on_progress: ProgressFn | None, text: str) -> None:
    if not on_progress or not text:
        return
    on_progress(text if text.endswith("\n") else text + "\n")


def header() -> str:
    return "【系统处理步骤】"


# —— 1. 轻度清洗 ——
def begin_clean() -> str:
    return "1. 开始：轻度清洗用户输入…"


def end_clean(prepared: Any) -> str:
    original = (getattr(prepared, "original", None) or "").strip()
    cleaned = (getattr(prepared, "cleaned", None) or "").strip()
    if original and cleaned and cleaned != original:
        return (
            "1. 结束：已清洗噪声。\n"
            f"   原话：「{original[:80]}」→「{cleaned[:80]}」"
        )
    return "1. 结束：内容已较干净，无需大改。"


# —— 2. 粗分竖线 ——
def begin_lane() -> str:
    return "2. 开始：粗分竖线（闲聊/知识/工具/混合）…"


def end_lane(lane: Any, *, fail_open: bool = False) -> str:
    name = getattr(lane, "lane", "?")
    conf = getattr(lane, "confidence", None)
    conf_s = f"{float(conf):.2f}" if conf is not None else "-"
    reason = (getattr(lane, "reason", None) or "").strip()[:160]
    prefix = "2. 结束（失败兜底）" if fail_open else "2. 结束"
    return (
        f"{prefix}：竖线={name}，置信度={conf_s}。\n"
        f"   原因：{reason or '—'}"
    )


# —— 3. 细意图 ——
def begin_fine(*, skip: bool = False) -> str:
    if skip:
        return "3. 开始：闲聊竖线，跳过细意图模型…"
    return "3. 开始：细意图判别与转移判断…"


def end_fine(fine: Any, *, skipped: bool = False, fail_open: bool = False) -> str:
    if skipped:
        return "3. 结束：已定为闲聊，未调用细意图模型。"
    intent = getattr(fine, "intent", "?")
    relation = getattr(fine, "relation", "?")
    reason = (getattr(fine, "reason", None) or "").strip()[:160]
    prefix = "3. 结束（失败兜底）" if fail_open else "3. 结束"
    return (
        f"{prefix}：intent={intent}，关系={relation}。\n"
        f"   原因：{reason or '—'}"
    )


# —— 4. 最终改写 ——
def begin_rewrite() -> str:
    return "4. 开始：结合意图/槽位做最终改写…"


def end_rewrite(prepared: Any, *, skipped: bool = False, reason: str = "") -> str:
    if skipped:
        why = reason or "短填旁路，未跑终改写模型"
        original = (getattr(prepared, "original", None) or "").strip()
        cleaned = (getattr(prepared, "cleaned", None) or "").strip()
        keep = cleaned or original
        return (
            f"4. 结束：已跳过终改写（{why}）。\n"
            f"   本轮仍用：「{(keep or '—')[:100]}」"
        )
    original = (getattr(prepared, "original", None) or "").strip()
    cleaned = (getattr(prepared, "cleaned", None) or "").strip()
    contextualized = (getattr(prepared, "contextualized", None) or "").strip()
    retrieval = (getattr(prepared, "retrieval_query", None) or "").strip()
    if contextualized and contextualized not in (cleaned, original):
        lines = [
            "4. 结束：改写完成（下面这句会作为本轮模型输入）。",
            f"   改写结果：「{contextualized[:100]}」",
        ]
    else:
        keep = contextualized or cleaned or original
        lines = [
            "4. 结束：未改写，沿用原句作为模型输入。",
            f"   使用：「{(keep or '—')[:100]}」",
        ]
    if retrieval and retrieval != contextualized:
        lines.append(f"   检索用查询：「{retrieval[:100]}」")
    return "\n".join(lines)


def exec_input(exec_message: str, *, original: str = "") -> str:
    """计划完成后：明确写出真正喂给模型的句子，避免 Thought 与行为脱节。"""
    text = (exec_message or "").strip()
    orig = (original or "").strip()
    if not text:
        return "执行输入：空"
    if orig and text != orig:
        return (
            "执行输入：已用改写句喂模型（气泡仍显示用户原话）。\n"
            f"   原话：「{orig[:80]}」\n"
            f"   喂模型：「{text[:100]}」"
        )
    return f"执行输入：喂模型「{text[:100]}」"


# —— 5. 组装路由 / 竖线执行 ——
def begin_route() -> str:
    return "5. 开始：组装路由并选定执行竖线…"


def end_route(route: Any, *, lane_cn: str, exec_desc: str) -> str:
    decided_by = getattr(route, "decided_by", None) or "?"
    primary = getattr(route, "primary", None) or "?"
    labels = getattr(route, "labels", None) or []
    conf = getattr(route, "confidence", None)
    conf_s = f"{float(conf):.2f}" if conf is not None else "-"
    return (
        f"5. 结束：由 {decided_by} 判定 primary={primary}，labels={labels}，"
        f"置信度={conf_s}。\n"
        f"   执行【{lane_cn}】：{exec_desc}"
    )


# —— 6. 检索 ——
def begin_retrieve(*, skip_kb: bool) -> str:
    if skip_kb:
        return "6. 开始：闲聊竖线，跳过知识库检索（记忆仍可查）…"
    return "6. 开始：知识库检索与记忆注入…"


def end_retrieve(
    *,
    hints: list[str],
    sub_queries: list[str],
    kb_low: bool,
    skip_kb: bool,
    web_search_used: bool = False,
) -> str:
    if skip_kb:
        return "6. 结束：已跳过知识库；不需要 FAQ/手册证据。"
    if hints:
        if web_search_used:
            extra = "；本地知识库未命中或置信不足，已自动开启 Tavily MCP 联网检索补充"
        elif kb_low:
            extra = "；知识召回偏低，回答会更谨慎"
        else:
            extra = ""
        sq = f"；子查询 {len(sub_queries)} 条" if sub_queries else ""
        return f"6. 结束：已注入参考 {len(hints)} 段{sq}{extra}。"
    return "6. 结束：未注入知识片段（可能未命中）。"


# —— 7. 工具 ——
def begin_tools() -> str:
    return "7. 开始：确定本轮工具白名单…"


def end_tools(*, use_react: bool, tool_names: list[str]) -> str:
    if use_react and tool_names:
        from app.agent.tool_alias import tool_label

        labels = [tool_label(n) for n in tool_names]
        # 白名单 ≠ 一定调用；真正调了什么看后面的「Called tools」
        return (
            f"7. 结束：本轮可用工具 {labels}（是否调用由模型决定，以实际工具动作为准）。"
        )
    return "7. 结束：本轮不开放业务工具，直接生成回复。"
