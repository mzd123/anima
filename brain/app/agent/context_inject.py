"""
对话上下文注入（Agent 层）——知识竖线的 Retrieve / 置信度 / 补救落点。

职责：
  1) 对话前：把「知识库命中 + 用户记忆」拼成 System 文本
  2) 对话后：异步把本轮对话写入记忆库（不挡主流程）

行业架构对齐：
  - 知识检索使用 retrieval_query（检索向改写后）
  - 记忆检索仍用用户侧 contextualized/cleaned（个人事实更贴口语）
  - 召回置信度门禁：低置信时可走 Multi-Query/HyDE 补救，再不行注入「证据不足」

Java 对照：
  build_retrieval_hints ≈ ContextEnricher.enrich(userid, query) → List<String> systemHints
  双路并行 ThreadPoolExecutor(2) ≈ CompletableFuture.allOf(kbFuture, memFuture)
  schedule_persist_memory ≈ @Async 写记忆，主线程立刻返回
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor

from app.integrations import bailian_kb, bailian_memory
from app.integrations.bailian_kb import KbHit

logger = logging.getLogger(__name__)

_REMEMBER_RE = re.compile(
    r"(记住|记得|别忘了|请记下|帮我记一下)",
    re.IGNORECASE,
)

_MEMORY_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bailian-mem")


def _kb_confidence(hits: list[KbHit], *, min_score: float) -> tuple[bool, str]:
    """
    检索后自动门禁（结果驱动，非检索前分类）。

    - 无命中 → 低置信
    - 全部无 score → 有命中则放行（百炼未回分时 fail-open）
    - 有 score → top1 >= min_score 才算足够
    """
    if not hits:
        return False, "empty"
    scores = [h.score for h in hits if h.score is not None]
    if not scores:
        return True, "unscored"
    top1 = max(scores)
    if top1 >= min_score:
        return True, f"top1={top1:.3f}"
    return False, f"top1={top1:.3f}<{min_score:.3f}"


def _low_confidence_hint(reason: str) -> str:
    return (
        "# 知识库参考（低置信）\n"
        f"本轮知识检索置信不足（{reason}）。"
        "若用户在问平台政策/手册类事实，请明确表示依据不足，"
        "不要编造未检索到的条款；可请用户补充关键词或转人工。"
    )


def build_retrieval_hints(
    *,
    userid: str,
    message: str,
    retrieval_query: str | None = None,
    extra_queries: list[str] | None = None,
    skip_kb: bool = False,
) -> list[str]:
    """
    组装 0~2 段可注入的 system 文本（对话前调用）。

    message：用户侧文本（记忆检索优先用这个）
    retrieval_query：知识库检索用语；为空则回退 message
    extra_queries：多跳子查询；与主 query 一并 Retrieve 后去重合并
    skip_kb：闲聊等场景跳过知识库，仍可检索记忆

    ≈ List<String> hints = enricher.build(userid, message, retrievalQuery, extras, skipKb);
    """
    hints: list[str] = []
    q_user = (message or "").strip()
    q_kb = (retrieval_query or q_user).strip()
    if not q_user and not q_kb:
        return hints

    from app.core.config import settings

    min_score = float(settings.kb_min_score)
    extras = [x.strip() for x in (extra_queries or []) if (x or "").strip()]
    logger.info(
        "[上下文] ▶ 开始检索注入 | userid=%s skip_kb=%s | mem_q=%r | kb_q=%r | extras=%s",
        userid,
        skip_kb,
        q_user[:60],
        q_kb[:60],
        len(extras),
    )

    def _kb_branch() -> tuple[str | None, int, bool]:
        # 返回：(hint文本, 命中条数, 是否高置信)
        if skip_kb:
            logger.info("[上下文] 知识库跳过（闲聊竖线）")
            return None, 0, True
        try:
            from app.agent.kb_remediate import remediate_retrieve

            logger.info("[上下文] 知识库首轮 Retrieve | q=%r", (q_kb or q_user)[:80])
            kb_hits = bailian_kb.retrieve(q_kb or q_user)

            # 多跳子查询：并行补检索，合并去重（≈ parallelStream / CompletableFuture）
            if extras:
                from concurrent.futures import ThreadPoolExecutor, as_completed

                def _one(q: str) -> list[KbHit]:
                    try:
                        logger.info("[上下文] 子查询 Retrieve | q=%r", q[:80])
                        return bailian_kb.retrieve(q)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("[上下文] 子查询 Retrieve 失败: %s", exc)
                        return []

                with ThreadPoolExecutor(
                    max_workers=min(4, len(extras)),
                    thread_name_prefix="kb-subq",
                ) as pool:
                    futs = [pool.submit(_one, q) for q in extras]
                    for fut in as_completed(futs):
                        kb_hits.extend(fut.result() or [])
                dedup: list[KbHit] = []
                seen: set[str] = set()
                for h in kb_hits:
                    key = (h.doc_id or "") + "|" + (h.text[:160] if h.text else "")
                    if key in seen:
                        continue
                    seen.add(key)
                    dedup.append(h)
                kb_hits = dedup
                logger.info(
                    "[上下文] 子查询合并后 hits=%s extras=%s",
                    len(kb_hits),
                    len(extras),
                )

            ok, reason = _kb_confidence(kb_hits, min_score=min_score)
            logger.info(
                "[上下文] 置信度门禁 | ok=%s reason=%s hits=%s min_score=%.2f",
                ok,
                reason,
                len(kb_hits),
                min_score,
            )
            if not ok and settings.kb_remediate_enabled:
                logger.info("[上下文] 低置信 → 启动补救（Multi-Query/HyDE）| mode=%s", settings.kb_remediate_mode)
                kb_hits, remediate_used = remediate_retrieve(
                    q_kb or q_user,
                    first_hits=kb_hits,
                    mode=settings.kb_remediate_mode,
                )
                ok, reason = _kb_confidence(kb_hits, min_score=min_score)
                if remediate_used != "none":
                    reason = f"{reason};remediate={remediate_used}"
                logger.info(
                    "[上下文] 补救结束 | used=%s ok=%s reason=%s hits=%s",
                    remediate_used,
                    ok,
                    reason,
                    len(kb_hits),
                )

            if not kb_hits:
                if settings.kb_low_confidence_hint:
                    return _low_confidence_hint(reason), 0, False
                return None, 0, False
            if ok:
                return bailian_kb.format_kb_hint(kb_hits), len(kb_hits), True
            body = bailian_kb.format_kb_hint(kb_hits)
            if settings.kb_low_confidence_hint:
                warn = _low_confidence_hint(reason)
                merged = f"{warn}\n\n{body}" if body else warn
                return merged, len(kb_hits), False
            return body, len(kb_hits), False
        except Exception as exc:  # noqa: BLE001
            logger.warning("[上下文] 知识库注入失败: %s", exc)
            return None, 0, False

    def _mem_branch() -> tuple[str | None, int]:
        try:
            logger.info("[上下文] 记忆库 search | userid=%s q=%r", userid, (q_user or q_kb)[:60])
            mem_hits = bailian_memory.search(userid=userid, query=q_user or q_kb)
            return bailian_memory.format_memory_hint(mem_hits), len(mem_hits)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[上下文] 记忆注入失败: %s", exc)
            return None, 0

    # 双路并行：≈ CompletableFuture.allOf(kb, mem).join()
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="bailian-retrieve") as pool:
        fut_kb = pool.submit(_kb_branch)
        fut_mem = pool.submit(_mem_branch)
        kb_hint, kb_n, kb_ok = fut_kb.result()
        mem_hint, mem_n = fut_mem.result()

    if kb_hint:
        hints.append(kb_hint)
        logger.info(
            "[上下文] 知识库命中 %s 条 confident=%s | userid=%s | q=%r",
            kb_n,
            kb_ok,
            userid,
            (q_kb or "")[:80],
        )
    else:
        logger.info("[上下文] 知识库本轮无注入文本 | skip_kb=%s", skip_kb)

    if mem_hint:
        hints.append(mem_hint)
        logger.info("[上下文] 记忆命中 %s 条 | userid=%s", mem_n, userid)
    else:
        logger.info("[上下文] 记忆本轮无命中 | userid=%s", userid)

    logger.info("[上下文] ◀ 注入完成 | hint段数=%s", len(hints))
    return hints


def schedule_persist_memory(
    *,
    userid: str,
    question: str,
    answer: str,
) -> None:
    """主流程调用入口：把记忆写入丢进线程池，立即返回。"""
    try:
        _MEMORY_EXECUTOR.submit(
            maybe_persist_memory,
            userid=userid,
            question=question,
            answer=answer,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("memory persist schedule failed: %s", exc)


def maybe_persist_memory(
    *,
    userid: str,
    question: str,
    answer: str,
) -> None:
    """实际写百炼记忆（供线程池执行；主流程请用 schedule_persist_memory）。"""
    from app.core.config import settings

    if not bailian_memory.memory_configured():
        return

    q = (question or "").strip()
    a = (answer or "").strip()
    if not q or not (userid or "").strip():
        return

    explicit = bool(_REMEMBER_RE.search(q))
    if not settings.memory_auto_add and not explicit:
        return

    messages = [
        {"role": "user", "content": q},
        {"role": "assistant", "content": a or "（已记录）"},
    ]

    result = bailian_memory.add(userid=userid, messages=messages)
    if not result.get("ok"):
        logger.warning(
            "memory persist skipped/failed | userid=%s | err=%s",
            userid,
            result.get("error"),
        )
    else:
        logger.info("[记忆] 已写入 | userid=%s | explicit=%s", userid, explicit)
