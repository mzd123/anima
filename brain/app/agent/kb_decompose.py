"""
知识侧多跳 / 子查询分解（行业架构图「知识竖线」里的「是否拆多检索子查询」节点）。

时机：路由为 knowledge 或 mixed，且主查询含并列/多意图信号时。
产出若干检索子查询，供 context_inject 并行 Retrieve 后合并。

Java 对照：
  decompose_retrieval_queries ≈ QueryDecomposer.decompose(q) → List<String>
  needs_decompose             ≈ 前置开关：不满足条件直接 emptyList（省钱）
  启发式拆分失败 / LLM 失败   → fail-open 返回空列表，上层只用主 retrieval_query
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)

# 并列连接词：用来切分「退款规则是什么，另外自动续费怎么关」
_SPLIT_RE = re.compile(
    r"(?:"
    r"另外|还有|以及|顺便|同时|分别|"
    r"[，,]\s*(?:再|又|并)|"
    r"[？?]\s*"
    r")"
)
_MULTI_SIGNAL_RE = re.compile(r"另外|还有|以及|顺便|同时|分别|一方面|另一方面")


def needs_decompose(text: str) -> bool:
    """是否值得拆子查询：太短或没有并列信号 → false。"""
    q = (text or "").strip()
    if len(q) < 12:
        return False
    return bool(_MULTI_SIGNAL_RE.search(q)) or ("？" in q and q.count("？") + q.count("?") >= 2)


def _heuristic_sub_queries(text: str, *, max_n: int = 3) -> list[str]:
    """本地规则拆分（零 LLM 成本）。≈ String.split + 过滤短碎片。"""
    q = (text or "").strip()
    if not q:
        return []
    parts = [p.strip(" ，,。.;；") for p in _SPLIT_RE.split(q) if p and p.strip()]
    parts = [p for p in parts if len(p) >= 4]
    if len(parts) < 2:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for p in parts:
        if p not in seen:
            seen.add(p)
            out.append(p)
        if len(out) >= max_n:
            break
    return out


def _llm_sub_queries(text: str, *, max_n: int = 3) -> list[str]:
    """
    可选 LLM 分解。开关 KB_DECOMPOSE_LLM=false 时直接跳过。

    ≈ 调一个专用 DecomposeClient；失败返回 emptyList。
    """
    from app.core.config import settings

    if not settings.kb_decompose_llm:
        return []
    key = (settings.llm_api_key or "").strip()
    if not key or key == "sk-xxx" or settings.agent_mock_llm:
        logger.debug("[知识分解] LLM 分解跳过：无可用 Key / mock")
        return []
    try:
        from langchain_core.messages import HumanMessage, SystemMessage
        from langchain_openai import ChatOpenAI

        llm = ChatOpenAI(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            temperature=0,
        )
        system = (
            "你是检索子查询分解器。把用户问题拆成 2~"
            f"{max_n} 个可独立检索的短中文查询。\n"
            "规则：只拆检索意图，不回答；保留专有名词/错误码；"
            '只输出 JSON：{"queries":["..."]}'
        )
        logger.info("[知识分解] ▶ 调 LLM 分解 | max_n=%s | q=%r", max_n, text[:80])
        resp = llm.invoke(
            [SystemMessage(content=system), HumanMessage(content=f"问题：{text}")]
        )
        raw = (getattr(resp, "content", None) or "").strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        qs = data.get("queries") if isinstance(data, dict) else data
        if not isinstance(qs, list):
            return []
        out: list[str] = []
        for x in qs:
            s = str(x).strip()
            if s and s not in out:
                out.append(s)
            if len(out) >= max_n:
                break
        logger.info("[知识分解] ◀ LLM 分解结果 n=%s | %s", len(out), out)
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("[知识分解] LLM 分解失败（fail-open）: %s", exc)
        return []


def decompose_retrieval_queries(
    text: str,
    *,
    primary: str | None = None,
    max_n: int = 3,
) -> list[str]:
    """
    返回子查询列表（不含与 primary 重复的项）。

    调用方约定：
      主 retrieval_query + 本列表 → 分别 Retrieve → 去重合并命中。

    ≈ List<String> extras = decomposer.decompose(text, primary, maxN);
    """
    from app.core.config import settings

    if not settings.kb_decompose_enabled:
        logger.debug("[知识分解] 功能关闭（KB_DECOMPOSE_ENABLED=false）")
        return []
    q = (text or "").strip()
    if not needs_decompose(q):
        logger.info("[知识分解] 无需拆分 | q=%r", q[:80])
        return []

    max_n = max(2, min(int(max_n or settings.kb_decompose_max), 5))
    logger.info("[知识分解] ▶ 开始 | max_n=%s | q=%r", max_n, q[:80])

    llm_qs = _llm_sub_queries(q, max_n=max_n)
    qs = llm_qs or _heuristic_sub_queries(q, max_n=max_n)
    source = "llm" if llm_qs else "heuristic"

    primary_n = (primary or "").strip()
    out: list[str] = []
    seen: set[str] = {primary_n} if primary_n else set()
    for s in qs:
        if s and s not in seen:
            seen.add(s)
            out.append(s)

    if out:
        logger.info("[知识分解] ◀ 完成(%s) | n=%s | %s", source, len(out), out)
    else:
        logger.info("[知识分解] ◀ 拆不出有效子查询，上层只用主 query")
    return out
