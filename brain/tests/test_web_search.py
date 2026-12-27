import json

from app.agent import context_inject, process_thinking as pt
from app.agent.trace import begin_nested_trace, drain_nested_events, end_nested_trace
from app.core.config import settings
from app.integrations import bailian_kb, bailian_memory, web_search
from app.integrations.bailian_kb import KbHit


def _mock_tavily_json(title: str = "Python 3.13 Release", url: str = "https://python.org/3.13") -> str:
    return json.dumps(
        {
            "query": "Python 3.13 新特性",
            "answer": "Python 3.13 引入实验性自由线程与改进交互式解释器。",
            "results": [
                {
                    "title": title,
                    "url": url,
                    "content": "Python 3.13 adds an improved interactive interpreter and experimental free-threaded mode.",
                    "score": 0.92,
                }
            ],
        },
        ensure_ascii=False,
    )


def test_parse_tavily_payload_and_format():
    res = web_search._parse_tavily_payload("Python 3.13 新特性", _mock_tavily_json())
    assert res.ok is True
    assert len(res.hits) == 1
    assert res.hits[0].url == "https://python.org/3.13"
    hint = web_search.format_web_hint(res)
    assert hint is not None
    assert "联网检索参考" in hint
    assert "https://python.org/3.13" in hint
    assert "检索摘要" in hint


def test_kb_confident_hit_does_not_trigger_web_search(monkeypatch):
    called = {"web": 0}

    monkeypatch.setattr(
        bailian_kb,
        "retrieve",
        lambda q, top_k=None: [KbHit(text="平台退款政策：7天无理由", score=0.88, doc_name="refund.md")],
    )
    monkeypatch.setattr(bailian_memory, "search", lambda **kw: [])
    monkeypatch.setattr(settings, "web_search_enabled", True)
    monkeypatch.setattr(settings, "tavily_api_key", "tvly-unit-test-key")

    def _fake_web(q, **kw):
        called["web"] += 1
        return web_search.WebSearchResult(ok=True, query=q)

    monkeypatch.setattr(web_search, "search", _fake_web)

    hints = context_inject.build_retrieval_hints(userid="u1", message="退款政策是什么")
    assert called["web"] == 0
    assert len(hints) == 1
    assert "知识库参考" in hints[0]
    assert "联网检索参考" not in hints[0]


def test_kb_empty_triggers_tavily_mcp_fallback(monkeypatch):
    monkeypatch.setattr(bailian_kb, "retrieve", lambda q, top_k=None: [])
    monkeypatch.setattr(bailian_memory, "search", lambda **kw: [])
    monkeypatch.setattr(settings, "kb_remediate_enabled", False)
    monkeypatch.setattr(settings, "web_search_enabled", True)
    monkeypatch.setattr(settings, "tavily_api_key", "tvly-unit-test-key")
    monkeypatch.setattr(
        web_search,
        "call_tavily_mcp_search",
        lambda q, **kw: _mock_tavily_json(),
    )

    tok = begin_nested_trace()
    try:
        hints = context_inject.build_retrieval_hints(userid="u1", message="Python 3.13 有什么新特性")
        nested = drain_nested_events()
    finally:
        end_nested_trace(tok)

    assert len(hints) == 1
    assert "联网检索参考" in hints[0]
    assert "https://python.org/3.13" in hints[0]
    assert any("tavily_search" in payload for _, payload in nested)


def test_kb_low_confidence_respects_toggle(monkeypatch):
    monkeypatch.setattr(
        bailian_kb,
        "retrieve",
        lambda q, top_k=None: [KbHit(text="无关片段", score=0.12, doc_name="misc.md")],
    )
    monkeypatch.setattr(bailian_memory, "search", lambda **kw: [])
    monkeypatch.setattr(settings, "kb_remediate_enabled", False)
    monkeypatch.setattr(settings, "kb_min_score", 0.35)
    monkeypatch.setattr(settings, "web_search_enabled", True)
    monkeypatch.setattr(settings, "tavily_api_key", "tvly-unit-test-key")
    monkeypatch.setattr(
        web_search,
        "call_tavily_mcp_search",
        lambda q, **kw: _mock_tavily_json(),
    )

    # 低置信也触发联网兜底
    monkeypatch.setattr(settings, "web_search_on_low_confidence", True)
    hints_on = context_inject.build_retrieval_hints(userid="u1", message="外部技术问题")
    assert any("联网检索参考" in h for h in hints_on)

    # 关闭低置信触发 → 只保留原低置信提示
    monkeypatch.setattr(settings, "web_search_on_low_confidence", False)
    hints_off = context_inject.build_retrieval_hints(userid="u1", message="外部技术问题")
    assert all("联网检索参考" not in h for h in hints_off)
    assert any("低置信" in h for h in hints_off)


def test_web_search_failure_degrades_to_low_confidence_hint(monkeypatch):
    monkeypatch.setattr(bailian_kb, "retrieve", lambda q, top_k=None: [])
    monkeypatch.setattr(bailian_memory, "search", lambda **kw: [])
    monkeypatch.setattr(settings, "kb_remediate_enabled", False)
    monkeypatch.setattr(settings, "kb_low_confidence_hint", True)
    monkeypatch.setattr(settings, "web_search_enabled", True)
    monkeypatch.setattr(settings, "tavily_api_key", "tvly-unit-test-key")
    monkeypatch.setattr(
        web_search,
        "call_tavily_mcp_search",
        lambda q, **kw: "mcp call error: timeout",
    )

    hints = context_inject.build_retrieval_hints(userid="u1", message="查不到的词")
    assert len(hints) == 1
    assert "低置信" in hints[0]
    assert "联网检索参考" not in hints[0]


def test_process_thinking_mentions_web_search():
    text = pt.end_retrieve(
        hints=["# 联网检索参考"],
        sub_queries=[],
        kb_low=False,
        skip_kb=False,
        web_search_used=True,
    )
    assert "Tavily MCP" in text
