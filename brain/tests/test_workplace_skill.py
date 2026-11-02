"""工位报修编排（不跑父子 LLM，只测 start/list 状态与 options）。"""

import json

from app.agent import workplace_skill as ws


def test_start_sets_pending_and_need_confirm(monkeypatch):
    monkeypatch.setattr(
        ws,
        "_call_limbs",
        lambda name, arguments=None: '{"building":"T3","seat":"12-08","label":"默认工位"}',
    )
    sid = "test-wr-session"
    ws._PENDING.pop(sid, None)
    out = ws.run_workplace_repair("显示器坏了", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_seat"
    assert data["default_seat"]["building"] == "T3"
    assert ws._PENDING[sid]["seat"] == "12-08"


def test_confirm_emits_asset_options(monkeypatch):
    assets = json.dumps(
        [
            {
                "assetId": "AST-D01",
                "type": "display",
                "model": "Dell",
                "building": "T3",
                "seat": "12-08",
            }
        ]
    )

    def fake(name, arguments=None):
        if name == "listSeatAssets":
            return assets
        return "{}"

    monkeypatch.setattr(ws, "_call_limbs", fake)
    sid = "test-wr-confirm"
    ws._PENDING[sid] = {"building": "T3", "seat": "12-08", "original_text": "是"}
    out = ws.run_workplace_repair("是", action="confirm", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_select_asset"
    opts = ws.consume_workplace_options_for_emit(sid)
    assert len(opts) == 1
    assert opts[0]["orderId"] == "AST-D01"
