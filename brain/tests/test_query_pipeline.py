from app.agent.context_inject import _kb_confidence
from app.agent.query_pipeline import (
    extract_keep_tokens,
    light_clean,
    needs_contextualize,
    prepare_query,
)
from app.integrations.bailian_kb import KbHit


def test_light_clean_strips_filler_and_punct():
    raw = "你好麻烦问下这个破系统气死了怎么退款！！！"
    cleaned = light_clean(raw)
    assert "气死了" not in cleaned
    assert "退款" in cleaned


def test_keep_tokens_error_code():
    toks = extract_keep_tokens("报错 E10086 怎么办")
    assert any(t.upper() == "E10086" for t in toks)


def test_prepare_query_fail_open_without_llm():
    prepared = prepare_query("那个自动扣费怎么关啊？？")
    assert prepared.original
    assert prepared.cleaned
    assert prepared.contextualized
    assert prepared.retrieval_query
    assert prepared.rewritten is False or isinstance(prepared.rewritten, bool)


def test_heuristic_contextualize_with_history():
    hist = ["用户: 自动续费怎么关闭", "助手: 可在设置里关闭"]
    assert needs_contextualize("那这个怎么办", hist) is True
    prepared = prepare_query("那这个怎么办", history_snippets=hist)
    assert prepared.contextualized_applied is True
    assert "自动续费" in prepared.contextualized or "续费" in prepared.contextualized


def test_card_click_ids_skip_contextualize():
    hist = ["用户: 其他", "助手: 请点选工位"]
    assert needs_contextualize("T3-12-08", hist) is False
    assert needs_contextualize("AST-D01", hist) is False
    prepared = prepare_query("T3-12-08", history_snippets=hist)
    assert prepared.contextualized_applied is False
    assert prepared.contextualized == "T3-12-08"


def test_kb_confidence_empty():
    ok, reason = _kb_confidence([], min_score=0.35)
    assert ok is False
    assert reason == "empty"


def test_kb_confidence_unscored_hits_pass():
    hits = [KbHit(text="条款A", score=None)]
    ok, reason = _kb_confidence(hits, min_score=0.35)
    assert ok is True
    assert reason == "unscored"


def test_kb_confidence_low_score():
    hits = [KbHit(text="边缘", score=0.1), KbHit(text="更边缘", score=0.05)]
    ok, reason = _kb_confidence(hits, min_score=0.35)
    assert ok is False
    assert "top1=" in reason
