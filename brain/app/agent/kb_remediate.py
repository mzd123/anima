"""
知识召回低置信补救：Multi-Query / HyDE（各最多补救一轮）。

时机：首轮 Retrieve 之后、判定置信不足时（行业架构图「按需补救」节点）。
约定：失败 fail-open，返回原 hits；不在此阶段做业务回答。

Java 对照：
  remediate_retrieve ≈ RemediationService.retryOnce(query, firstHits, mode)
  multi_query_variants ≈ 生成 N 条变体后并行 Retrieve 再 merge
  hyde_passage ≈ Query2Doc：先写假想段落再拿去检索
"""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from app.integrations import bailian_kb
from app.integrations.bailian_kb import KbHit

logger = logging.getLogger(__name__)


def _dedupe_hits(hits: list[KbHit]) -> list[KbHit]:
    out: list[KbHit] = []
    seen: set[str] = set()
    for h in hits:
        key = (h.doc_id or "") + "|" + (h.text[:160] if h.text else "")
        if key in seen:
            continue
        seen.add(key)
        out.append(h)
    return out


def _best_score(hits: list[KbHit]) -> float | None:
    scores = [h.score for h in hits if h.score is not None]
    return max(scores) if scores else None


def _heuristic_multi_queries(query: str, *, n: int = 3) -> list[str]:
    q = (query or "").strip()
    if not q:
        return []
    variants = [q]
    variants.append(f"{q} 是什么")
    variants.append(f"{q} 规则 流程 怎么操作")
    # 简单口语→检索向替换
    swapped = (
        q.replace("扣钱", "自动续费")
        .replace("扣费", "自动续费")
        .replace("停掉", "取消")
        .replace("关掉", "关闭")
    )
    if swapped != q:
        variants.append(swapped)
    # 去重保序
    out: list[str] = []
    seen: set[str] = set()
    for v in variants:
        v = v.strip()
        if v and v not in seen:
            seen.add(v)
            out.append(v)
        if len(out) >= n:
            break
    return out


def _llm_json_list(prompt: str, user: str) -> list[str]:
    from app.core.config import settings

    key = (settings.llm_api_key or "").strip()
    if not key or key == "sk-xxx" or settings.agent_mock_llm:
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
        resp = llm.invoke(
            [SystemMessage(content=prompt), HumanMessage(content=user)]
        )
        raw = (getattr(resp, "content", None) or "").strip()
        if raw.startswith("```"):
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(x).strip() for x in data if str(x).strip()]
        if isinstance(data, dict):
            for k in ("queries", "variants", "rewritten_queries", "passage", "document"):
                v = data.get(k)
                if isinstance(v, list):
                    return [str(x).strip() for x in v if str(x).strip()]
                if isinstance(v, str) and v.strip():
                    return [v.strip()]
    except Exception as exc:  # noqa: BLE001
        logger.warning("kb remediate llm failed: %s", exc)
    return []


def multi_query_variants(query: str, *, n: int = 3) -> list[str]:
    prompt = (
        f"为知识库检索生成 {n} 条互不重复的中文查询变体，覆盖不同措辞与术语。"
        '只输出 JSON 数组，例如 ["q1","q2"]。不要回答问题。'
    )
    llm_vars = _llm_json_list(prompt, f"原查询：{query}")
    if llm_vars:
        return llm_vars[:n]
    return _heuristic_multi_queries(query, n=n)


def hyde_passage(query: str) -> str | None:
    prompt = (
        "写一段简短的假想说明文（像知识库文档），用于检索；不要编造具体数字/错误码/公司名；"
        '不确定就写泛化描述。只输出 JSON：{"passage":"..."}'
    )
    parts = _llm_json_list(prompt, f"问题：{query}")
    return parts[0] if parts else None


def retrieve_merged(queries: list[str], *, top_k: int | None = None) -> list[KbHit]:
    hits: list[KbHit] = []
    qs = [q for q in queries if (q or "").strip()]
    if not qs:
        return []

    def _one(q: str) -> list[KbHit]:
        return bailian_kb.retrieve(q, top_k=top_k)

    with ThreadPoolExecutor(max_workers=min(4, len(qs)), thread_name_prefix="kb-mq") as pool:
        futs = {pool.submit(_one, q): q for q in qs}
        for fut in as_completed(futs):
            try:
                hits.extend(fut.result() or [])
            except Exception as exc:  # noqa: BLE001
                logger.warning("multi-query retrieve failed q=%r: %s", futs[fut], exc)
    # 按 score 降序（无分靠后）
    merged = _dedupe_hits(hits)
    merged.sort(key=lambda h: (h.score is not None, h.score or 0.0), reverse=True)
    return merged


def remediate_retrieve(
    query: str,
    *,
    first_hits: list[KbHit],
    mode: str = "auto",
) -> tuple[list[KbHit], str]:
    """
    对首轮低置信结果做一次补救检索。

    返回 (hits, strategy_used)；strategy_used 为 none/multi_query/hyde。
    """
    from app.core.config import settings

    if not settings.kb_remediate_enabled:
        logger.debug("[知识补救] 关闭，直接返回首轮 hits")
        return first_hits, "none"

    q = (query or "").strip()
    if not q:
        return first_hits, "none"

    use = (mode or settings.kb_remediate_mode or "auto").strip().lower()
    first_best = _best_score(first_hits)
    logger.info(
        "[知识补救] ▶ 开始 | mode=%s first_hits=%s first_top=%s | q=%r",
        use,
        len(first_hits),
        first_best,
        q[:80],
    )

    candidates: list[tuple[str, list[KbHit]]] = []

    if use in ("auto", "multi_query", "multi"):
        variants = multi_query_variants(q, n=max(2, min(settings.kb_remediate_queries, 5)))
        logger.info("[知识补救] Multi-Query 变体 n=%s | %s", len(variants), variants)
        mq_hits = retrieve_merged(variants)
        logger.info("[知识补救] Multi-Query 命中 %s 条 | top=%s", len(mq_hits), _best_score(mq_hits))
        candidates.append(("multi_query", mq_hits))

    if use in ("auto", "hyde"):
        passage = hyde_passage(q)
        if passage:
            # Query2Doc 风格：原 query + 假想段落
            logger.info("[知识补救] HyDE 假想段落长度=%s | 预览=%r", len(passage), passage[:60])
            hyde_hits = retrieve_merged([passage, f"{q}\n{passage}"])
            logger.info("[知识补救] HyDE 命中 %s 条 | top=%s", len(hyde_hits), _best_score(hyde_hits))
            candidates.append(("hyde", hyde_hits))
        else:
            logger.info("[知识补救] HyDE 未生成假想段落，跳过")

    if not candidates:
        logger.info("[知识补救] ◀ 无候选策略，沿用首轮")
        return first_hits, "none"

    best_name = "none"
    best_hits = first_hits
    best_score = first_best if first_best is not None else -1.0
    for name, hits in candidates:
        sc = _best_score(hits)
        # 无分但有更多命中也接受
        score_val = sc if sc is not None else (0.0 if hits else -1.0)
        improved = False
        if sc is not None and (first_best is None or sc > (first_best or 0)):
            improved = True
        elif not first_hits and hits:
            improved = True
        elif hits and len(hits) > len(first_hits) and (sc is None or first_best is None):
            improved = True
        if improved and (score_val > best_score or len(hits) > len(best_hits)):
            best_name, best_hits, best_score = name, hits, score_val

    if best_name != "none":
        logger.info(
            "[知识补救] ◀ 采用策略=%s | first_top=%s → new_n=%s new_top=%s",
            best_name,
            first_best,
            len(best_hits),
            best_score,
        )
        return best_hits, best_name
    logger.info("[知识补救] ◀ 补救未优于首轮，沿用原 hits")
    return first_hits, "none"
