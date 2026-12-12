"""工位报修编排（不跑父子 LLM，只测 start/list 状态与 options）。"""

import json

from app.agent import product_skill as ps
from app.agent import workplace_skill as ws
from app.agent.orchestrator import _pending_override
from app.agent.skill_router import LABEL_PRODUCT, LABEL_WORKPLACE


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


def test_seat_client_event_bypass_emits_assets(monkeypatch):
    assets = json.dumps(
        [
            {
                "assetId": "AST-K01",
                "type": "keyboard",
                "model": "Key",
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
    sid = "test-wr-bypass-seat"
    ws._PENDING[sid] = {
        "mode": "pick_seat",
        "options": [{"kind": "seat", "orderId": "T3-12-08"}],
        "emit_options": False,
    }
    # 同会话残留买卡 pending，旁路仍应走报修
    ps._PENDING[sid] = {"stage": "select_sku", "options": [], "emit_options": False}

    hit = ws.try_handle_workplace_client_event(
        sid, "T3-12-08", {"kind": "seat", "orderId": "T3-12-08"}
    )
    assert hit is not None
    assert hit["status"] == "need_select_asset"
    assert len(hit["options"]) == 1
    assert hit["options"][0]["orderId"] == "AST-K01"
    assert "报修卡旁路" in hit["action_line"]


def test_pending_override_prefers_workplace_seat_pick_over_product():
    sid = "test-wr-override"
    ws._PENDING[sid] = {"mode": "pick_seat", "building": "T3", "seat": "12-08"}
    ps._PENDING[sid] = {"stage": "select_sku"}
    assert _pending_override(sid, user_text="T3-12-08") == LABEL_WORKPLACE
    assert _pending_override(sid, user_text="随便聊聊") == LABEL_WORKPLACE
    ws._PENDING.pop(sid, None)
    assert _pending_override(sid, user_text="T3-12-08") == LABEL_PRODUCT
    ps._PENDING.pop(sid, None)
