"""乘客打车编排：收槽 → 搜点 → 预估 → 确认下单 → 查单/取消。"""

import json

from app.agent import ride_skill as rs
from app.agent.skills import INTERNAL_MCP_TOOLS


PASSENGER = "990290045140"

POIS = {
    "望京SOHO": [{"poiId": "POI-WJ", "name": "望京SOHO", "district": "朝阳区"}],
    "望京": [{"poiId": "POI-WJ", "name": "望京SOHO", "district": "朝阳区"}],
    "国贸": [{"poiId": "POI-GM", "name": "国贸", "district": "朝阳区"}],
    "万达": [
        {"poiId": "POI-WD-CY", "name": "万达广场(朝阳店)", "district": "朝阳区"},
        {"poiId": "POI-WD-SJ", "name": "万达广场(石景山店)", "district": "石景山区"},
        {"poiId": "POI-WD-TZ", "name": "万达广场(通州店)", "district": "通州区"},
    ],
    "万达广场(朝阳店)": [{"poiId": "POI-WD-CY", "name": "万达广场(朝阳店)", "district": "朝阳区"}],
    "火星基地": [],
}

VEHICLES = [
    {"vehicleType": "express", "name": "快车", "price": "22.40", "etaMinutes": 4},
    {"vehicleType": "premier", "name": "专车", "price": "28.80", "etaMinutes": 6},
    {"vehicleType": "discount", "name": "特惠", "price": "19.20", "etaMinutes": 5},
]


def _reset(sid: str) -> None:
    rs.clear_pending_ride(sid)


def _fake_factory(calls, *, active=None, create_error=None, query_status="matching", cancel_need_confirm=False):
    """构造可注入的 _call_limbs。calls 记录内部 MCP 名字，便于断言没跳步。"""

    def fake(name, arguments=None):
        arguments = arguments or {}
        calls.append((name, dict(arguments)))
        if name == "searchRidePoi":
            keyword = str(arguments.get("keyword") or "")
            pois = POIS.get(keyword)
            if pois is None:
                pois = []
                for key, rows in POIS.items():
                    if keyword and keyword in key:
                        pois.extend(rows)
            return json.dumps({"ok": True, "keyword": keyword, "pois": pois}, ensure_ascii=False)
        if name == "estimateRide":
            assert arguments.get("passengerNo") == int(PASSENGER)
            return json.dumps(
                {
                    "ok": True,
                    "estimateToken": "est-token-1",
                    "originName": "望京SOHO",
                    "destName": "国贸",
                    "vehicles": VEHICLES,
                },
                ensure_ascii=False,
            )
        if name == "createRideOrder":
            if create_error:
                return json.dumps({"ok": False, "error": create_error, "hint": "预估已过期"}, ensure_ascii=False)
            assert arguments.get("estimateToken") == "est-token-1"
            return json.dumps(
                {
                    "ok": True,
                    "orderId": "RIDE-ORDER-1",
                    "status": "matching",
                    "vehicleType": arguments.get("vehicleType") or "express",
                    "vehicleName": "快车",
                    "price": "22.40",
                },
                ensure_ascii=False,
            )
        if name == "queryRideOrder":
            oid = str(arguments.get("orderId") or "")
            if not oid:
                if active:
                    return json.dumps(active, ensure_ascii=False)
                return json.dumps({"ok": True, "status": "none", "statusText": "当前没有进行中的行程"})
            return json.dumps(
                {
                    "ok": True,
                    "orderId": oid,
                    "status": query_status,
                    "statusText": "正在为您匹配司机" if query_status == "matching" else query_status,
                    "originName": "望京SOHO",
                    "destName": "国贸",
                    "vehicleName": "快车",
                    "price": "22.40",
                    "driverName": "王师傅" if query_status != "matching" else None,
                    "carPlate": "京A·D1024" if query_status != "matching" else None,
                    "etaMinutes": 6,
                },
                ensure_ascii=False,
            )
        if name == "cancelRideOrder":
            if cancel_need_confirm and not arguments.get("confirm"):
                return json.dumps(
                    {
                        "ok": True,
                        "requiresConfirmation": True,
                        "cancelFee": "5.00",
                        "hint": "司机已接单，取消将收取 5.00 元，请确认后再取消",
                        "orderId": arguments.get("orderId"),
                    },
                    ensure_ascii=False,
                )
            return json.dumps(
                {"ok": True, "status": "cancelled", "cancelFee": "0.00", "orderId": arguments.get("orderId")},
                ensure_ascii=False,
            )
        return "{}"

    return fake


def test_internal_mcp_hidden():
    assert "mcp_searchRidePoi" in INTERNAL_MCP_TOOLS
    assert "mcp_estimateRide" in INTERNAL_MCP_TOOLS
    assert "mcp_createRideOrder" in INTERNAL_MCP_TOOLS
    assert "mcp_queryRideOrder" in INTERNAL_MCP_TOOLS
    assert "mcp_cancelRideOrder" in INTERNAL_MCP_TOOLS


def test_start_without_passenger(monkeypatch):
    monkeypatch.delenv("LIMBS_TEST_DRIVER_NO", raising=False)
    from app.core.config import settings

    monkeypatch.setattr(settings, "limbs_test_driver_no", "")
    sid = "ride-no-passenger"
    _reset(sid)
    out = rs.run_ride_hail("我要打车", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_passenger"
    assert "LIMBS_TEST" not in (data.get("hint") or "")


def test_missing_origin_then_destination(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls))
    sid = "ride-missing-slots"
    _reset(sid)
    out = rs.run_ride_hail("我要打车", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_origin"
    assert rs._PENDING[sid]["passenger_no"] == int(PASSENGER)
    out2 = rs.run_ride_hail("望京SOHO", action="start", session_id=sid)
    data2 = json.loads(out2["answer"])
    assert data2["status"] == "need_destination"
    assert rs._PENDING[sid]["origin_poi_id"] == "POI-WJ"


def test_ambiguous_poi_asks_confirm(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls))
    sid = "ride-wanda"
    _reset(sid)
    out = rs.run_ride_hail("从望京SOHO到万达", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_poi_confirm"
    opts = rs.consume_ride_options_for_emit(sid)
    assert len(opts) == 3
    assert opts[0]["kind"] == "ride_poi"
    out2 = rs.run_ride_hail("朝阳店", action="select_poi", poi_id="POI-WD-CY", session_id=sid)
    data2 = json.loads(out2["answer"])
    assert data2["status"] == "estimated"


def test_quote_only_does_not_create_order(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls))
    sid = "ride-quote"
    _reset(sid)
    out = rs.run_ride_hail("从望京SOHO到国贸多少钱", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "estimated"
    assert data["quote_only"] is True
    opts = rs.peek_ride_options(sid)
    assert all(o["kind"] != "ride_confirm" for o in opts)
    assert "createRideOrder" not in [c[0] for c in calls]


def test_confirm_without_estimate_illegal(monkeypatch):
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory([]))
    sid = "ride-illegal-confirm"
    _reset(sid)
    rs.run_ride_hail("我要打车", action="start", session_id=sid)
    out = rs.run_ride_hail("确认叫车", action="confirm", session_id=sid)
    data = json.loads(out["answer"])
    assert data["error"] == "illegal_action"


def test_confirm_creates_order_and_query_uses_order_id(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls, query_status="matching"))
    sid = "ride-confirm"
    _reset(sid)
    rs.run_ride_hail("从望京SOHO到国贸", action="start", session_id=sid)
    out = rs.run_ride_hail("确认叫车", action="confirm", vehicle_type="express", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "ordered"
    assert data["order_id"] == "RIDE-ORDER-1"
    names = [c[0] for c in calls]
    assert "createRideOrder" in names
    assert names.count("queryRideOrder") >= 1
    query_args = [c[1] for c in calls if c[0] == "queryRideOrder" and c[1].get("orderId")]
    assert query_args[-1]["orderId"] == "RIDE-ORDER-1"
    create_args = [c[1] for c in calls if c[0] == "createRideOrder"][0]
    assert create_args["passengerNo"] == int(PASSENGER)


def test_card_bypass_select_poi_and_confirm(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls))
    sid = "ride-card"
    _reset(sid)
    rs.run_ride_hail("从望京SOHO到万达", action="start", session_id=sid)
    bypass = rs.try_handle_ride_client_event(
        sid, "选这个地点：万达广场(朝阳店)", {"kind": "ride_poi", "poiId": "POI-WD-CY"}
    )
    assert bypass is not None
    assert rs._PENDING[sid]["stage"] == "estimated"
    bypass2 = rs.try_handle_ride_client_event(
        sid, "确认叫车", {"kind": "ride_confirm", "vehicleType": "premier"}
    )
    assert bypass2 is not None
    assert bypass2["status"] == "ordered"


def test_query_reflects_reality_status(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls, query_status="accepted"))
    sid = "ride-query"
    _reset(sid)
    rs.run_ride_hail("从望京SOHO到国贸", action="start", session_id=sid)
    rs.run_ride_hail("确认叫车", action="confirm", session_id=sid)
    out = rs.run_ride_hail("司机到哪了", action="query", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "accepted"
    assert data["driver_name"] == "王师傅"


def test_cancel_before_order(monkeypatch):
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory([]))
    sid = "ride-cancel-early"
    _reset(sid)
    rs.run_ride_hail("我要打车", action="start", session_id=sid)
    out = rs.run_ride_hail("取消叫车", action="cancel", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "cancelled"


def test_cancel_fee_needs_confirm(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls, cancel_need_confirm=True, query_status="accepted"))
    sid = "ride-cancel-fee"
    _reset(sid)
    rs.run_ride_hail("从望京SOHO到国贸", action="start", session_id=sid)
    rs.run_ride_hail("确认叫车", action="confirm", session_id=sid)
    out = rs.run_ride_hail("取消叫车", action="cancel", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_cancel"
    opts = rs.peek_ride_options(sid)
    assert opts and opts[0]["kind"] == "ride_cancel"
    out2 = rs.run_ride_hail("确认取消", action="cancel_confirm", session_id=sid)
    data2 = json.loads(out2["answer"])
    assert data2["status"] == "cancelled"


def test_second_active_order_blocked_by_query(monkeypatch):
    calls = []
    active = {
        "ok": True,
        "orderId": "RIDE-OPEN-9",
        "status": "matching",
        "statusText": "正在为您匹配司机",
        "originName": "望京SOHO",
        "destName": "国贸",
    }
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls, active=active, query_status="matching"))
    sid = "ride-active"
    _reset(sid)
    out = rs.run_ride_hail("我要打车", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["order_id"] == "RIDE-OPEN-9"
    assert "createRideOrder" not in [c[0] for c in calls]


def test_dest_change_invalidates_estimate(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls))
    sid = "ride-change-dest"
    _reset(sid)
    rs.run_ride_hail("从望京SOHO到国贸", action="start", session_id=sid)
    token = rs._PENDING[sid]["estimate_token"]
    assert token
    rs.run_ride_hail("改去望京", action="start", session_id=sid)
    # 改终点后应重新搜点/预估；旧 token 不能继续拿去下单而不重估
    assert "estimateRide" in [c[0] for c in calls]
    assert [c[0] for c in calls].count("estimateRide") >= 2


def test_oral_vehicle_match_on_confirm(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls))
    sid = "ride-oral-vehicle"
    _reset(sid)
    rs.run_ride_hail("从望京SOHO到国贸", action="start", session_id=sid)
    rs.run_ride_hail("确认叫车，专车", action="confirm", session_id=sid)
    create_args = [c[1] for c in calls if c[0] == "createRideOrder"][0]
    assert create_args["vehicleType"] == "premier"


def test_expired_estimate_reestimates(monkeypatch):
    calls = []
    state = {"create_fail": True}

    def fake(name, arguments=None):
        if name == "createRideOrder" and state["create_fail"]:
            calls.append((name, dict(arguments or {})))
            state["create_fail"] = False
            return json.dumps({"ok": False, "error": "estimate_expired", "hint": "re-run estimate"})
        return _fake_factory(calls)(name, arguments)

    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", fake)
    sid = "ride-expired"
    _reset(sid)
    rs.run_ride_hail("从望京SOHO到国贸", action="start", session_id=sid)
    out = rs.run_ride_hail("确认叫车", action="confirm", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "estimated"
    assert [c[0] for c in calls].count("estimateRide") >= 2


def test_poi_not_found(monkeypatch):
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory([]))
    sid = "ride-not-found"
    _reset(sid)
    rs.run_ride_hail("我要打车", action="start", session_id=sid)
    out = rs.run_ride_hail("火星基地", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "poi_not_found"


def test_rewritten_quote_query_still_estimates(monkeypatch):
    """编排可能把「多少钱」改写成「的打车费用」，终点仍应落到国贸。"""
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls))
    sid = "ride-rewrite-quote"
    _reset(sid)
    rs.set_current_ride_user_text("从望京SOHO到国贸多少钱")
    try:
        out = rs.run_ride_hail("从望京SOHO到国贸的打车费用", action="start", session_id=sid)
    finally:
        rs.set_current_ride_user_text("")
    data = json.loads(out["answer"])
    assert data["status"] == "estimated"
    assert data["quote_only"] is True
    search_kw = [c[1]["keyword"] for c in calls if c[0] == "searchRidePoi"]
    assert "国贸" in search_kw
    assert "国贸的打车" not in search_kw


def test_here_maps_to_wangjing(monkeypatch):
    calls = []
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", PASSENGER)
    monkeypatch.setattr(rs, "_call_limbs", _fake_factory(calls))
    sid = "ride-here"
    _reset(sid)
    out = rs.run_ride_hail("从当前位置到国贸", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "estimated"
    search_kw = [c[1]["keyword"] for c in calls if c[0] == "searchRidePoi"]
    assert "望京SOHO" in search_kw
