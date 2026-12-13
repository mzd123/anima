"""
对话前查询管线（行业架构图最上方：路由前轻处理）。

Java 对照：
  ≈ FilterChain / HandlerInterceptor：请求进 Controller 前先做预处理。
  PreparedQuery ≈ 不可变 DTO（record），后面路由/检索都读这份视图，不直接啃用户原话。

阶段划分（职责不要叠）：
  1) light_clean     — 去噪（套话/标点/emoji）
  2) contextualize   — 指代/省略补全 → 完整人话（给路由 + 记忆）
  3) retrieval_rewrite — 检索用语规范化（只给百炼 Retrieve）

失败约定：任何一步挂了都 fail-open，回退上一阶段文本，绝不挡对话。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# ----- 正则：类似 Java 里的 Pattern.compile，模块加载时编译一次 -----

# 高价值字面信号：错误码/订单号/UUID，改写时必须原样保留（≈ 业务主键，丢了就检索对不上）
_KEEP_TOKEN_RE = re.compile(
    r"(?:"
    r"\bE\d{4,6}\b"
    r"|ERR_[A-Z0-9_]+"
    r"|[A-Z]{1,5}\d{10,}"
    r"|D\d{12,}"
    r"|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r")",
    re.IGNORECASE,
)

_EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F9FF"
    "\U00002700-\U000027BF"
    "\U0001F600-\U0001F64F"
    "]+",
    flags=re.UNICODE,
)
_MULTI_PUNCT_RE = re.compile(r"[!！?？。.]{2,}")
_FILLER_RE = re.compile(
    r"(你好呀?|在吗|麻烦问下|请问一下|谢谢(?:了|啦)?|气死了|烦死了|破系统)",
    re.IGNORECASE,
)

# 指代 / 省略续问：有这些信号才值得做会话补全（避免每句话都调 LLM）
_DEIXIS_RE = re.compile(
    r"(这个|那个|它|他|她|上述|上面|刚才|刚才说的|同上|继续|"
    r"那呢|呢\s*$|怎么办$|怎么弄$|如何操作$|可以吗$|行吗$)"
)


@dataclass
class PreparedQuery:
    """
    一轮发问经管线处理后的查询视图。

    ≈ Java record PreparedQuery(...)
    字段用途：
      original        — 用户原话（HumanMessage 仍用这个，前端看到的也是原话）
      cleaned         — 轻清洗后
      contextualized  — 指代补全后（给路由 / 记忆 search）
      retrieval_query — 给知识库 Retrieve 的专用 query
    """

    original: str
    cleaned: str
    contextualized: str
    retrieval_query: str
    keep_tokens: list[str] = field(default_factory=list)
    rewritten: bool = False
    contextualized_applied: bool = False
    notes: list[str] = field(default_factory=list)  # 流水账：走过哪些阶段，方便排障


def extract_keep_tokens(text: str) -> list[str]:
    """抽出必须保留的业务 token；去重保序 ≈ LinkedHashSet。"""
    found = _KEEP_TOKEN_RE.findall(text or "")
    out: list[str] = []
    seen: set[str] = set()
    for tok in found:
        key = tok.upper()
        if key not in seen:
            seen.add(key)
            out.append(tok)
    return out


def light_clean(text: str) -> str:
    """
    路由前轻清洗：去情绪套话 / 过量标点 / emoji，保留原意与实体。

    ≈ 一个无状态的 StringUtils 工具方法；不做指代（指代要会话上下文）。
    """
    q = (text or "").strip()
    if not q:
        return ""
    q = _EMOJI_RE.sub("", q)
    q = _MULTI_PUNCT_RE.sub("。", q)
    q = _FILLER_RE.sub("", q)
    q = re.sub(r"\s{2,}", " ", q).strip(" ，,。.;；")
    return q.strip() or (text or "").strip()


# 卡片点选回传：整句就是业务主键，禁止指代补全成「关于「其他」：T3-12-08」
_CARD_CLICK_RE = re.compile(
    r"^(?:"
    r"T\d+-\d{1,2}-\d{1,2}"  # 工位卡
    r"|AST-[A-Z0-9]+"  # 资产卡
    r"|SKU[-_][A-Za-z0-9_]+"
    r")$",
    re.IGNORECASE,
)


def needs_contextualize(text: str, history_snippets: list[str] | None) -> bool:
    """是否值得做指代补全：没历史 / 没有代词信号 → 直接跳过（省一次 LLM）。"""
    if not history_snippets:
        return False
    q = (text or "").strip()
    if not q:
        return False
    # 纯卡片 ID：原样路由，不做「关于上一句」拼接
    if _CARD_CLICK_RE.match(q):
        return False
    if _DEIXIS_RE.search(q):
        return True
    # 过短续问且没有订单号等硬实体 → 多半缺主语
    return len(q) <= 16 and not extract_keep_tokens(q)


def _last_user_topic(history_snippets: list[str]) -> str:
    """从历史短句里倒着找最近一句用户话，整句当「主题」（不是抽关键词）。

    历史形如：["用户: 自动续费怎么关闭", "助手: 可在设置里关闭", …]
    当前用户再说「那这个怎么办」时，这里取到「自动续费怎么关闭」，
    启发式会拼成：关于「自动续费怎么关闭」：那这个怎么办
    """
    for h in reversed(history_snippets or []):
        if h.startswith("用户:"):
            return h.split(":", 1)[-1].strip()
    if history_snippets:
        return history_snippets[-1].split(":", 1)[-1].strip()
    return ""


def _heuristic_contextualize(
    cleaned: str, history_snippets: list[str] | None
) -> str | None:
    """
    无 LLM 时的指代补全：把上一轮用户主题拼到当前短句前面。

    ≈ 本地规则引擎兜底；不如 LLM 准，但零成本、可测。
    """
    if not needs_contextualize(cleaned, history_snippets):
        return None
    topic = _last_user_topic(history_snippets or [])
    if not topic or topic == cleaned:
        return None
    topic_short = topic if len(topic) <= 80 else topic[:80] + "…"
    if cleaned in topic_short:
        return topic_short
    return f"关于「{topic_short}」：{cleaned}"


def _llm_contextualize(
    cleaned: str,
    *,
    history_snippets: list[str] | None,
    keep_tokens: list[str],
) -> str | None:
    """
    可选 LLM 指代补全。

    ≈ 调一个专用「补全微服务」；失败返回 null，上层走启发式 / 原文。
    """
    from app.core.config import settings

    if not settings.query_contextualize_enabled:
        return None
    if not needs_contextualize(cleaned, history_snippets):
        return None
    key = (settings.llm_api_key or "").strip()
    if not key or key == "sk-xxx" or settings.agent_mock_llm:
        logger.debug("[查询管线] 指代补全跳过：无可用 LLM Key / mock 模式")
        return None
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        from langchain_openai import ChatOpenAI
    except Exception as exc:  # noqa: BLE001
        logger.warning("[查询管线] 指代补全依赖导入失败: %s", exc)
        return None

    keep = ", ".join(keep_tokens) if keep_tokens else "（无）"
    hist = "\n".join(f"- {h}" for h in (history_snippets or [])[-6:])
    system = (
        "你是会话指代补全器。结合最近对话，把当前用户话补成一句完整、自洽的中文问题。\n"
        "规则：\n"
        "1. 只补全指代/省略（这个/那个/它/呢），不要回答问题\n"
        "2. 不要发明用户未提及的约束；下列 token 必须保留："
        f"{keep}\n"
        "3. 若无需补全，原样输出当前问题\n"
        '4. 只输出 JSON：{"contextualized":"..."}'
    )
    user = f"最近对话：\n{hist}\n\n当前问题：{cleaned}"
    try:
        llm = ChatOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            temperature=0,
        )
        resp = llm.invoke(
            [SystemMessage(content=system), HumanMessage(content=user)]
        )
        raw = (getattr(resp, "content", None) or "").strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        out = str(data.get("contextualized") or "").strip()
        if not out:
            return None
        # 兜底：模型偶尔漏 keep token，再拼回去
        for tok in keep_tokens:
            if tok and tok not in out:
                out = f"{out} {tok}".strip()
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("[查询管线] 指代补全 LLM 失败（fail-open）: %s", exc)
        return None


def _heuristic_retrieval_rewrite(cleaned: str, keep_tokens: list[str]) -> str:
    """无 LLM 时的检索向轻改写：压空白 + 确保 keep_tokens 还在。"""
    q = re.sub(r"\s+", " ", (cleaned or "").strip())
    for tok in keep_tokens:
        if tok and tok not in q:
            q = f"{q} {tok}".strip()
    return q


def _llm_retrieval_rewrite(
    cleaned: str,
    *,
    keep_tokens: list[str],
    history_snippets: list[str] | None = None,
) -> str | None:
    """
    可选 LLM 检索向改写（术语对齐）。

    注意：这不是「回答问题」，只是把口语改成更好搜的 query。
    失败返回 None → 上层用启发式结果。
    """
    from app.core.config import settings

    if not settings.query_rewrite_enabled:
        return None
    key = (settings.llm_api_key or "").strip()
    if not key or key == "sk-xxx" or settings.agent_mock_llm:
        logger.debug("[查询管线] 检索改写跳过：未开启或无可用 LLM")
        return None

    try:
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import HumanMessage, SystemMessage
    except Exception as exc:  # noqa: BLE001
        logger.warning("[查询管线] 检索改写依赖导入失败: %s", exc)
        return None

    keep = ", ".join(keep_tokens) if keep_tokens else "（无）"
    hist = ""
    if history_snippets:
        hist = "\n".join(f"- {h}" for h in history_snippets[-4:])
    system = (
        "你是检索查询改写器。把用户问题改写成更适合知识库检索的简短中文查询。\n"
        "规则：\n"
        "1. 只做术语规范化与检索用语整理，不要回答问题\n"
        "2. 不要删掉专有名词、错误码、订单号；下列 token 必须原样保留："
        f"{keep}\n"
        "3. 不要添加用户没提到的约束\n"
        '4. 只输出 JSON：{"rewritten_query":"..."}'
    )
    user_parts = [f"当前问题：{cleaned}"]
    if hist:
        user_parts.append(f"最近对话：\n{hist}")
    try:
        llm = ChatOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            temperature=0,
        )
        resp = llm.invoke(
            [SystemMessage(content=system), HumanMessage(content="\n".join(user_parts))]
        )
        raw = (getattr(resp, "content", None) or "").strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        rewritten = str(data.get("rewritten_query") or "").strip()
        if not rewritten:
            return None
        for tok in keep_tokens:
            if tok and tok not in rewritten:
                rewritten = f"{rewritten} {tok}".strip()
        return rewritten
    except Exception as exc:  # noqa: BLE001
        logger.warning("[查询管线] 检索改写 LLM 失败（fail-open）: %s", exc)
        return None


def prepare_query(
    message: str,
    *,
    history_snippets: list[str] | None = None,
) -> PreparedQuery:
    """
    主入口：原始用户话 → cleaned → contextualized → retrieval_query。

    ≈ public PreparedQuery prepare(String message, List<String> historySnippets)
    调用方约定：
      - 对话 HumanMessage 用 original
      - 技能路由 / 记忆 search 用 contextualized
      - 百炼知识库 retrieve 用 retrieval_query
    """
    original = (message or "").strip()
    notes: list[str] = []
    logger.info("[查询管线] ▶ 开始 | 原话=%r | 历史短句=%s条", original[:80], len(history_snippets or []))

    if not original:
        logger.info("[查询管线] ◀ 空输入，直接返回")
        return PreparedQuery(
            original="",
            cleaned="",
            contextualized="",
            retrieval_query="",
            keep_tokens=[],
            rewritten=False,
            contextualized_applied=False,
            notes=["empty"],
        )

    # --- 阶段 1：抽 keep token + 轻清洗 ---
    keep_tokens = extract_keep_tokens(original)
    cleaned = light_clean(original)
    if cleaned != original:
        notes.append("light_clean")
        logger.info("[查询管线] ①轻清洗 | %r → %r", original[:60], cleaned[:60])
    else:
        logger.info("[查询管线] ①轻清洗 | 无需改动")

    # --- 阶段 2：指代补全（先 LLM，失败再启发式）---
    contextualized = cleaned or original
    contextualized_applied = False
    llm_ctx = _llm_contextualize(
        cleaned or original,
        history_snippets=history_snippets,
        keep_tokens=keep_tokens,
    )
    if llm_ctx and llm_ctx.strip() and llm_ctx.strip() != (cleaned or original):
        contextualized = llm_ctx.strip()
        contextualized_applied = True
        notes.append("llm_contextualize")
        logger.info("[查询管线] ②指代补全(LLM) | → %r", contextualized[:80])
    else:
        heur_ctx = _heuristic_contextualize(cleaned or original, history_snippets)
        if heur_ctx and heur_ctx != (cleaned or original):
            contextualized = heur_ctx
            contextualized_applied = True
            notes.append("heuristic_contextualize")
            logger.info("[查询管线] ②指代补全(启发式) | → %r", contextualized[:80])
        else:
            logger.info("[查询管线] ②指代补全 | 跳过（无代词/无历史/无需补）")

    # --- 阶段 3：检索向改写（作用在补全后的完整问题上）---
    base_for_retrieval = contextualized
    retrieval = _heuristic_retrieval_rewrite(base_for_retrieval, keep_tokens)
    llm_out = _llm_retrieval_rewrite(
        base_for_retrieval, keep_tokens=keep_tokens, history_snippets=history_snippets
    )
    rewritten = False
    if llm_out and llm_out.strip():
        retrieval = llm_out.strip()
        rewritten = True
        notes.append("llm_retrieval_rewrite")
        logger.info("[查询管线] ③检索改写(LLM) | → %r", retrieval[:80])
    else:
        logger.info("[查询管线] ③检索改写 | 用启发式结果=%r", retrieval[:80])

    logger.info(
        "[查询管线] ◀ 完成 | ctx=%s rewritten=%s keep=%s notes=%s | retrieval=%r",
        contextualized_applied,
        rewritten,
        keep_tokens,
        notes,
        retrieval[:120],
    )
    return PreparedQuery(
        original=original,
        cleaned=cleaned or original,
        contextualized=contextualized or cleaned or original,
        retrieval_query=retrieval or contextualized or cleaned or original,
        keep_tokens=keep_tokens,
        rewritten=rewritten,
        contextualized_applied=contextualized_applied,
        notes=notes,
    )
