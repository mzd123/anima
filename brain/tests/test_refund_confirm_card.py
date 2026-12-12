"""退款 need_confirm_latest 须推确认卡，避免口头「点确认」无按钮。"""

import json

from app.agent import skills as sk


def test_start_emits_confirm_card(monkeypatch):
    monkeypatch.setattr(
        sk,
        "_call_limbs",
        lambda name, arguments=None: '{"orderId":"A100","paid":86,"coupon":20,"summary":"超级版"}',
    )
    sid = "test-refund-confirm-card"
    sk.clear_pending_refund(sid)
    out = sk.run_refund("我想退款", session_id=sid, action="start")
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_latest"
    opts = sk.consume_refund_options_for_emit(sid)
    assert len(opts) == 1
    assert opts[0]["orderId"] == "A100"
    assert opts[0]["kind"] == "order"
    assert "确认退款" in (opts[0].get("title") or "")
    assert sk._PENDING_REFUNDS[sid]["mode"] == "confirm_latest"
    # confirm 在带 options 的 confirm_latest 模式下仍可用
    monkeypatch.setattr(
        sk,
        "_execute_refund",
        lambda order_id, user_text: {"answer": f"已退 {order_id}"},
    )
    hit = sk.try_handle_refund_client_event(
        sid, "A100", {"kind": "order", "orderId": "A100"}
    )
    assert hit is not None
    assert "已退 A100" in hit["answer"]
    assert sid not in sk._PENDING_REFUNDS or not sk._PENDING_REFUNDS.get(sid)


def test_confirm_action_works_with_confirm_latest_options(monkeypatch):
    sid = "test-refund-confirm-action"
    sk._PENDING_REFUNDS[sid] = {
        "order_id": "A100",
        "original_text": "退款",
        "options": [{"kind": "order", "orderId": "A100"}],
        "emit_options": False,
        "mode": "confirm_latest",
    }
    monkeypatch.setattr(
        sk,
        "_execute_refund",
        lambda order_id, user_text: {"answer": f"ok-{order_id}"},
    )
    out = sk.run_refund("是", session_id=sid, action="confirm")
    assert out["answer"] == "ok-A100"


def test_confirm_without_pending_soft_recovers(monkeypatch):
    monkeypatch.setattr(
        sk,
        "_call_limbs",
        lambda name, arguments=None: '{"orderId":"A100","paid":86,"coupon":20}',
    )
    sid = "test-refund-confirm-soft"
    sk.clear_pending_refund(sid)
    out = sk.run_refund("用户确认对A100订单发起退款", session_id=sid, action="confirm")
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_latest"
    assert sk._PENDING_REFUNDS[sid]["mode"] == "confirm_latest"
    assert sk.consume_refund_options_for_emit(sid)


def test_start_while_confirm_latest_reemits_not_restart():
    sid = "test-refund-start-reemit"
    sk._PENDING_REFUNDS[sid] = {
        "order_id": "A100",
        "original_text": "退款",
        "question": '{"orderId":"A100"}',
        "options": [
            {
                "kind": "order",
                "orderId": "A100",
                "title": "确认退款 A100",
                "paid": 86,
            }
        ],
        "emit_options": False,
        "mode": "confirm_latest",
    }
    out = sk.run_refund("用户重新发起退款申请", session_id=sid, action="start")
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_latest"
    assert "禁止再 start" in data.get("hint", "") or "停等" in data.get("hint", "")
    opts = sk.consume_refund_options_for_emit(sid)
    assert len(opts) == 1
    assert opts[0]["orderId"] == "A100"
