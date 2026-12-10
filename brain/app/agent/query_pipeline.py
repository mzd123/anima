"""
对话前查询管线（行业架构：路由前轻处理 + 知识侧检索向改写）。

阶段划分（避免职责重叠）：
  1) light_clean：指代不在这里做（需要会话，由可选 contextual 补全）；
     本模块先做去噪/轻清洗，产出「完整干净人话」。
  2) retrieval_rewrite：面向检索的术语规范化；不再重复去噪。

失败约定：任何改写失败都 fail-open，回退上一阶段文本。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# 高价值字面信号：改写时尽量原样保留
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


@dataclass
class PreparedQuery:
    """一轮发问经管线处理后的查询视图。"""

    original: str
    cleaned: str
    retrieval_query: str
    keep_tokens: list[str] = field(default_factory=list)
    rewritten: bool = False
    notes: list[str] = field(default_factory=list)


def extract_keep_tokens(text: str) -> list[str]:
    found = _KEEP_TOKEN_RE.findall(text or "")
    # 去重且保序
    out: list[str] = []
    seen: set[str] = set()
    for tok in found:
        key = tok.upper()
        if key not in seen:
            seen.add(key)
            out.append(tok)
    return out


def light_clean(text: str) -> str:
    """路由前轻清洗：去情绪套话/过量标点/emoji，保留原意与实体。"""
    q = (text or "").strip()
    if not q:
        return ""
    q = _EMOJI_RE.sub("", q)
    q = _MULTI_PUNCT_RE.sub("。", q)
    q = _FILLER_RE.sub("", q)
    q = re.sub(r"\s{2,}", " ", q).strip(" ，,。.;；")
    return q.strip() or (text or "").strip()


def _heuristic_retrieval_rewrite(cleaned: str, keep_tokens: list[str]) -> str:
    """无 LLM 时的检索向轻改写：压缩空白，确保 keep_tokens 仍在。"""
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
    """可选 LLM 检索向改写；失败返回 None（上层 fail-open）。"""
    from app.core.config import settings

    if not settings.query_rewrite_enabled:
        return None
    key = (settings.llm_api_key or "").strip()
    if not key or key == "sk-xxx" or settings.agent_mock_llm:
        return None

    try:
        from langchain_openai import ChatOpenAI
        from langchain_core.messages import HumanMessage, SystemMessage
    except Exception as exc:  # noqa: BLE001
        logger.warning("query rewrite import failed: %s", exc)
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
        "4. 只输出 JSON：{\"rewritten_query\":\"...\"}"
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
        logger.warning("query rewrite llm failed: %s", exc)
        return None


def prepare_query(
    message: str,
    *,
    history_snippets: list[str] | None = None,
) -> PreparedQuery:
    """
    主入口：原始用户话 → cleaned（给人/路由）+ retrieval_query（给知识检索）。

    HumanMessage 仍应使用 original（或 cleaned，由调用方决定）；
    百炼知识库 retrieve 使用 retrieval_query。
    """
    original = (message or "").strip()
    notes: list[str] = []
    if not original:
        return PreparedQuery(
            original="",
            cleaned="",
            retrieval_query="",
            keep_tokens=[],
            rewritten=False,
            notes=["empty"],
        )

    keep_tokens = extract_keep_tokens(original)
    cleaned = light_clean(original)
    if cleaned != original:
        notes.append("light_clean")

    retrieval = _heuristic_retrieval_rewrite(cleaned, keep_tokens)
    llm_out = _llm_retrieval_rewrite(
        cleaned, keep_tokens=keep_tokens, history_snippets=history_snippets
    )
    rewritten = False
    if llm_out and llm_out.strip() and llm_out.strip() != retrieval:
        retrieval = llm_out.strip()
        rewritten = True
        notes.append("llm_retrieval_rewrite")
    elif llm_out and llm_out.strip():
        retrieval = llm_out.strip()
        rewritten = True
        notes.append("llm_retrieval_rewrite")

    logger.info(
        "[查询管线] rewritten=%s keep=%s notes=%s | retrieval=%r",
        rewritten,
        keep_tokens,
        notes,
        retrieval[:120],
    )
    return PreparedQuery(
        original=original,
        cleaned=cleaned or original,
        retrieval_query=retrieval or cleaned or original,
        keep_tokens=keep_tokens,
        rewritten=rewritten,
        notes=notes,
    )
