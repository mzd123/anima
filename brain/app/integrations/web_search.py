"""
联网检索集成（Tavily 官方远程 MCP 兜底）。

定位：
  与 bailian_kb / bailian_memory 并列，只在 brain 侧完成；无需改动 limbs。
  当「本地知识库检索不到内容」或「召回置信度低」时，通过标准 MCP Streamable HTTP
  连接 Tavily 远程 MCP Server（`https://mcp.tavily.com/mcp/`），调用 `tavily_search`。

失败约定（与 bailian_kb 一致）：
  未配置 Key / 开关关闭 / 空 query / MCP 失败 / JSON 异常 → 返回 ok=False, hits=[]，绝不往外抛。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

from app.core.config import settings
from app.mcp.client import call_tavily_mcp_search

logger = logging.getLogger(__name__)

_MAX_SNIPPET_CHARS = 450


@dataclass
class WebHit:
    """一条联网搜索命中结果。"""

    title: str
    url: str
    content: str
    score: float | None = None


@dataclass
class WebSearchResult:
    """一次联网检索的统一出参。"""

    ok: bool
    query: str
    hits: list[WebHit] = field(default_factory=list)
    answer: str = ""
    via: str = "tavily_mcp"
    error: str = ""


def tavily_configured() -> bool:
    """brain 本机是否配置了有效的 Tavily API Key。"""
    key = (settings.tavily_api_key or "").strip()
    return bool(key) and key != "tvly-xxx"


def _clamp_max_results(n: int | None) -> int:
    val = settings.web_search_max_results if n is None else n
    try:
        iv = int(val)
    except (TypeError, ValueError):
        iv = 5
    return max(1, min(iv, 10))


def _parse_tavily_payload(query: str, raw: str) -> WebSearchResult:
    """解析 Tavily MCP `tavily_search` 返回的 JSON 正文。"""
    text = (raw or "").strip()
    if not text:
        return WebSearchResult(ok=False, query=query, error="empty response")
    if text.startswith("mcp call error:") or text.startswith("mcp tool error"):
        return WebSearchResult(ok=False, query=query, error=text)

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return WebSearchResult(
            ok=True,
            query=query,
            hits=[WebHit(title="联网检索结果", url="", content=text[:_MAX_SNIPPET_CHARS])],
        )

    if not isinstance(data, dict):
        return WebSearchResult(ok=False, query=query, error="unexpected payload type")

    if data.get("ok") is False or data.get("error"):
        return WebSearchResult(
            ok=False,
            query=query,
            error=str(data.get("error") or "tavily_search returned ok=false"),
        )

    answer = str(data.get("answer") or "").strip()
    raw_results = data.get("results")
    hits: list[WebHit] = []
    if isinstance(raw_results, list):
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            content = str(item.get("content") or item.get("raw_content") or "").strip()
            if not title and not content:
                continue
            if len(content) > _MAX_SNIPPET_CHARS:
                content = content[:_MAX_SNIPPET_CHARS] + "…"
            score_raw = item.get("score")
            try:
                score = float(score_raw) if score_raw is not None else None
            except (TypeError, ValueError):
                score = None
            hits.append(WebHit(title=title, url=url, content=content, score=score))

    if not hits and not answer:
        return WebSearchResult(ok=False, query=query, error="no web results")
    return WebSearchResult(ok=True, query=query, hits=hits, answer=answer)


def search(
    query: str,
    *,
    max_results: int | None = None,
    search_depth: str | None = None,
) -> WebSearchResult:
    """
    通过 Tavily 官方远程 MCP（`tavily_search`）执行联网检索。

    调用方：context_inject._kb_branch（知识库未命中或低置信兜底）。
    """
    q = (query or "").strip()
    if not settings.web_search_enabled or not q:
        return WebSearchResult(ok=False, query=q, error="disabled or empty query")
    if not tavily_configured():
        logger.info("[联网检索] 跳过：未配置 TAVILY_API_KEY")
        return WebSearchResult(ok=False, query=q, error="tavily api key not configured")

    limit = _clamp_max_results(max_results)
    depth = (search_depth or settings.web_search_depth or "basic").strip().lower()
    if depth not in ("basic", "advanced"):
        depth = "basic"

    logger.info(
        "[联网检索] ▶ 开始（Tavily MCP）| max_results=%s depth=%s | q=%r",
        limit,
        depth,
        q[:80],
    )
    raw = call_tavily_mcp_search(
        q,
        max_results=limit,
        search_depth=depth,
        max_chars=12000,
    )
    res = _parse_tavily_payload(q, raw)
    if res.ok:
        logger.info(
            "[联网检索] ◀ 命中 %s 条 | has_answer=%s | q=%r",
            len(res.hits),
            bool(res.answer),
            q[:80],
        )
        if res.answer:
            ans_line = " ".join(res.answer.split())
            logger.info("[联网检索] 摘要 | %s", ans_line)
        for i, h in enumerate(res.hits, 1):
            score_s = f"{h.score:.3f}" if h.score is not None else "-"
            content_line = " ".join((h.content or "").split())
            logger.info(
                "[联网检索] 命中 #%s | score=%s | title=%s | url=%s | content=%s",
                i,
                score_s,
                h.title or "（无标题）",
                h.url or "（无链接）",
                content_line or "（无正文）",
            )
    else:
        logger.warning(
            "[联网检索] ◀ 未命中/失败 | err=%s | q=%r",
            res.error[:160],
            q[:80],
        )
    return res


def format_web_hint(result: WebSearchResult) -> str | None:
    """把联网检索结果格式化成给大模型看的 System 段落。"""
    if not result.ok or (not result.hits and not result.answer):
        return None

    lines = [
        "# 联网检索参考（Tavily MCP 兜底召回；本地知识库未命中或置信不足时自动补充）",
        "使用要求：可依据以下公开网页内容回答用户问题，并在回复中明确注明信息来自联网检索、附上相关来源链接；"
        "若用户问的是公司/平台内部专属条款而下列内容无官方依据，仍须如实说明，禁止编造。",
    ]
    if result.answer:
        lines.append(f"【检索摘要】\n{result.answer}")

    for i, h in enumerate(result.hits, 1):
        head = f"{i}."
        if h.title:
            head += f" {h.title}"
        if h.url:
            head += f" ({h.url})"
        if h.score is not None:
            head += f" [score={h.score:.3f}]"
        body = h.content or "（无摘要）"
        lines.append(f"{head}\n{body}")

    return "\n\n".join(lines)
