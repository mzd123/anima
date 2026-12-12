"""超级版售卖编排：预估 → 下单 → 支付。"""

import json

from app.agent import product_skill as ps


def test_start_without_driver_no(monkeypatch):
    monkeypatch.delenv("LIMBS_TEST_DRIVER_NO", raising=False)
    from app.core.config import settings

    monkeypatch.setattr(settings, "limbs_test_driver_no", "")
    sid = "test-pp-no-driver"
    ps._PENDING.pop(sid, None)
    out = ps.run_product_purchase("我想买个卡", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_driver_no"
    assert ps._PENDING[sid]["stage"] == "need_driver_no"
    assert "LIMBS_TEST" not in (data.get("hint") or "")


def test_estimate_super_emits_product_cards(monkeypatch):
    catalog = {
        "ok": True,
        "skus": [
            {
                "skuId": "SK-3D",
                "spuType": "super",
                "name": "超级版·三天卡",
                "price": 0.66,
                "applyOrderToken": "tok-3",
                "spuNo": "SP-3",
                "cardType": 3,
            },
            {
                "skuId": "SK-7D",
                "spuType": "super",
                "name": "超级版·七天卡",
                "price": 45.99,
                "applyOrderToken": "tok-7",
                "spuNo": "SP-7",
                "cardType": 7,
            },
        ],
    }

    def fake(name, arguments=None):
        if name == "estimateProduct":
            assert arguments.get("spuType") == "super"
            assert arguments.get("driverNo") == 990290045140
            return json.dumps(catalog)
        return "{}"

    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", "990290045140")
    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-estimate"
    ps._PENDING.pop(sid, None)
    out = ps.run_product_purchase("超级版", action="estimate", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_select_sku"
    opts = ps.consume_product_options_for_emit(sid)
    assert len(opts) == 2
    assert opts[0]["kind"] == "product"
    assert opts[0]["skuId"] == "SK-3D"
    assert opts[0].get("orderId") in ("", None)
    assert ps._PENDING[sid]["driver_no"] == 990290045140
    assert ps.consume_product_options_for_emit(sid) == []


def test_select_then_pay_success_cards(monkeypatch):
    calls = []

    def fake(name, arguments=None):
        calls.append(name)
        if name == "createProductOrder":
            assert arguments.get("driverNo") == 990290045140
            assert "skuJson" in arguments
            sku = json.loads(arguments["skuJson"])
            assert sku["skuId"] == "SK-7D"
            assert sku["applyOrderToken"] == "tok-7"
            return json.dumps(
                {
                    "ok": True,
                    "orderId": "GO-ABCDEF12",
                    "skuId": "SK-7D",
                    "name": "超级版·七天卡",
                    "price": 45.99,
                    "status": "created",
                }
            )
        if name == "confirmProductPay":
            return json.dumps(
                {
                    "ok": True,
                    "orderId": "GO-ABCDEF12",
                    "skuId": "SK-7D",
                    "name": "超级版·七天卡",
                    "price": 45.99,
                    "status": "paid",
                }
            )
        return "{}"

    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-pay"
    ps._PENDING[sid] = {
        "stage": "select_sku",
        "spu_type": "super",
        "driver_no": 990290045140,
        "skus": [
            {
                "skuId": "SK-7D",
                "spuType": "super",
                "name": "超级版·七天卡",
                "price": 45.99,
                "applyOrderToken": "tok-7",
                "spuNo": "SP-7",
                "cardType": 7,
            }
        ],
        "options": [],
        "emit_options": False,
    }

    out = ps.run_product_purchase(
        "SK-7D", action="select", sku_id="SK-7D", session_id=sid
    )
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_pay"
    pay_opts = ps.consume_product_options_for_emit(sid)
    assert len(pay_opts) == 1
    assert pay_opts[0]["kind"] == "pay"
    assert pay_opts[0]["orderId"] == "GO-ABCDEF12"
    assert pay_opts[0]["skuId"] == "SK-7D"

    out2 = ps.run_product_purchase(
        "确认支付", action="pay", order_id="GO-ABCDEF12", session_id=sid
    )
    data2 = json.loads(out2["answer"])
    assert data2["status"] == "paid"
    ok_opts = ps.consume_product_options_for_emit(sid)
    assert len(ok_opts) == 1
    assert ok_opts[0]["kind"] == "success"
    assert calls == ["createProductOrder", "confirmProductPay"]


def test_start_with_driver_estimates(monkeypatch):
    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", "990290045140")
    monkeypatch.setattr(
        ps,
        "_call_limbs",
        lambda name, arguments=None: json.dumps(
            {
                "ok": True,
                "skus": [
                    {
                        "skuId": "SK-3D",
                        "spuType": "super",
                        "name": "超级版·三天卡",
                        "price": 29,
                        "applyOrderToken": "t",
                        "spuNo": "SP",
                        "cardType": 3,
                    }
                ],
            }
        ),
    )
    sid = "test-pp-start-spu"
    ps._PENDING.pop(sid, None)
    out = ps.run_product_purchase("我想买超级版", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "need_select_sku"
    assert ps._PENDING[sid]["spu_type"] == "super"


_SUPER_CATALOG = [
    {
        "skuId": "SUPER-3D",
        "spuType": "super",
        "name": "超级版·3天卡",
        "price": 29,
        "applyOrderToken": "a",
        "spuNo": "SP3",
        "cardType": 3,
    },
    {
        "skuId": "SUPER-7D",
        "spuType": "super",
        "name": "超级版·7天卡",
        "price": 49,
        "applyOrderToken": "b",
        "spuNo": "SP7",
        "cardType": 7,
    },
    {
        "skuId": "SUPER-15D",
        "spuType": "super",
        "name": "超级版·15天卡",
        "price": 99,
        "applyOrderToken": "c",
        "spuNo": "SP15",
        "cardType": 15,
    },
]


def test_named_sku_skips_list_goes_to_pay(monkeypatch):
    def fake(name, arguments=None):
        if name == "estimateProduct":
            return json.dumps({"ok": True, "skus": _SUPER_CATALOG})
        assert name == "createProductOrder"
        assert arguments.get("skuId") == "SUPER-15D"
        return json.dumps(
            {
                "ok": True,
                "orderId": "GO-15DAY001",
                "skuId": "SUPER-15D",
                "name": "超级版·十五天卡",
                "price": 99,
                "status": "created",
            }
        )

    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-15-typo"
    ps._PENDING[sid] = {
        "stage": "select_sku",
        "spu_type": "super",
        "driver_no": 1,
        "skus": list(_SUPER_CATALOG),
        "options": [],
        "emit_options": False,
    }
    out = ps.run_product_purchase(
        "买15甜的吧", action="estimate", spu_type="super", session_id=sid
    )
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_pay"
    assert data["sku_id"] == "SUPER-15D"
    opts = ps.consume_product_options_for_emit(sid)
    assert len(opts) == 1
    assert opts[0]["kind"] == "pay"


def test_detect_sku_against_mcp_catalog():
    assert ps._detect_sku("买15甜的吧", _SUPER_CATALOG) == "SUPER-15D"
    assert ps._detect_sku("15天卡", _SUPER_CATALOG) == "SUPER-15D"
    assert ps._detect_sku("买15甜的吧", []) is None


def test_resolve_sku_prefers_mcp_catalog():
    catalog = [
        {"skuId": "SUPER-7D", "spuType": "super", "name": "超级版·7天卡", "price": 49},
        {"skuId": "SUPER-15D", "spuType": "super", "name": "超级版·15天卡", "price": 99},
    ]
    assert ps._resolve_sku_against_catalog(catalog, text="买15天的吧") == "SUPER-15D"
    assert ps._resolve_sku_against_catalog(catalog, sku_id="SUPER-7") == "SUPER-7D"
    assert ps._resolve_sku_against_catalog(catalog, text="别的东西") is None


def test_model_bogus_sku_id_prefers_user_text(monkeypatch):
    def fake(name, arguments=None):
        assert name == "createProductOrder"
        assert arguments.get("skuId") == "SUPER-15D"
        return json.dumps(
            {
                "ok": True,
                "orderId": "GO-FIX15",
                "skuId": "SUPER-15D",
                "name": "超级版·15天卡",
                "price": 99,
                "status": "created",
            }
        )

    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-bogus-sku"
    ps._PENDING[sid] = {
        "stage": "select_sku",
        "spu_type": "super",
        "driver_no": 1,
        "skus": list(_SUPER_CATALOG),
        "options": [],
        "emit_options": False,
    }
    out = ps.run_product_purchase(
        "15天的吧，我觉得划算一点",
        action="select",
        sku_id="super_15",
        session_id=sid,
    )
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_pay"
    assert data["sku_id"] == "SUPER-15D"
    assert ps._match_sku_id_in_catalog("SUPER-15", _SUPER_CATALOG) == "SUPER-15D"
    assert ps._match_sku_id_in_catalog("super_15", _SUPER_CATALOG) == "SUPER-15D"


def test_no_hardcoded_sku_alias_tables():
    assert not hasattr(ps, "_SKU_ID_ALIASES")
    assert not hasattr(ps, "_SKU_ALIASES")
    assert not hasattr(ps, "_KNOWN_SKUS")


def test_confirm_pay_rejects_estimate():
    sid = "test-pp-gate"
    ps._PENDING[sid] = {
        "stage": "confirm_pay",
        "order_id": "GO-GATE01",
        "sku_id": "SUPER-7D",
        "driver_no": 1,
    }
    out = ps.run_product_purchase(
        "再看看别的", action="estimate", spu_type="super", session_id=sid
    )
    data = json.loads(out["answer"])
    assert data["status"] == "error"
    assert data["error"] == "illegal_action"
    assert ps._PENDING[sid]["stage"] == "confirm_pay"


def test_confirm_pay_rejects_order_mismatch(monkeypatch):
    def fake(name, arguments=None):
        raise AssertionError(f"should not call {name}")

    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-mismatch"
    ps._PENDING[sid] = {
        "stage": "confirm_pay",
        "order_id": "GO-REAL001",
        "sku_id": "SUPER-7D",
        "driver_no": 1,
    }
    out = ps.run_product_purchase(
        "确认支付", action="pay", order_id="GO-FAKE999", session_id=sid
    )
    data = json.loads(out["answer"])
    assert data["status"] == "error"
    assert data["error"] == "order_mismatch"


def test_client_event_product_then_pay_bypass(monkeypatch):
    calls = []

    def fake(name, arguments=None):
        calls.append(name)
        if name == "createProductOrder":
            return json.dumps(
                {
                    "ok": True,
                    "orderId": "GO-BYPASS1",
                    "skuId": "SUPER-7D",
                    "name": "超级版·七天卡",
                    "price": 49,
                    "status": "created",
                }
            )
        if name == "confirmProductPay":
            return json.dumps(
                {
                    "ok": True,
                    "orderId": "GO-BYPASS1",
                    "skuId": "SUPER-7D",
                    "name": "超级版·七天卡",
                    "price": 49,
                    "status": "paid",
                }
            )
        return "{}"

    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-bypass"
    ps._PENDING[sid] = {
        "stage": "select_sku",
        "spu_type": "super",
        "driver_no": 1,
        "skus": [
            {
                "skuId": "SUPER-7D",
                "spuType": "super",
                "name": "超级版·七天卡",
                "price": 49,
                "applyOrderToken": "t",
                "spuNo": "SP7",
                "cardType": 7,
            },
        ],
        "options": [],
        "emit_options": False,
    }

    hit = ps.try_handle_product_client_event(
        sid, "SUPER-7D", {"kind": "product", "skuId": "SUPER-7D"}
    )
    assert hit is not None
    assert hit["status"] == "need_confirm_pay"
    assert hit["options"][0]["kind"] == "pay"
    assert "确认支付" in hit["answer"]
    assert ps._PENDING[sid]["stage"] == "confirm_pay"

    hit2 = ps.try_handle_product_client_event(
        sid, "GO-BYPASS1", {"kind": "pay", "orderId": "GO-BYPASS1"}
    )
    assert hit2 is not None
    assert hit2["status"] == "paid"
    assert hit2["options"][0]["kind"] == "success"
    assert calls == ["createProductOrder", "confirmProductPay"]


def test_client_event_ignored_when_stage_mismatch():
    sid = "test-pp-bypass-miss"
    ps._PENDING.pop(sid, None)
    assert (
        ps.try_handle_product_client_event(
            sid, "SUPER-7D", {"kind": "product", "skuId": "SUPER-7D"}
        )
        is None
    )


_CN_CATALOG = [
    {
        "skuId": "SK-3",
        "name": "超级版·三天卡（限量200份）",
        "price": 0.66,
        "cardType": 3,
        "applyOrderToken": "t3",
        "spuNo": "SP3",
    },
    {
        "skuId": "SK-7",
        "name": "超级版·七天卡（限量200份）",
        "price": 45.99,
        "cardType": 7,
        "applyOrderToken": "t7",
        "spuNo": "SP7",
    },
    {
        "skuId": "SK-15",
        "name": "超级版·十五天卡（限量200份）",
        "price": 89.99,
        "cardType": 15,
        "applyOrderToken": "t15",
        "spuNo": "SP15",
    },
]


def test_resolve_chinese_day_names_and_card_type():
    assert ps._resolve_sku_against_catalog(_CN_CATALOG, text="那15天的呢") == "SK-15"
    assert ps._resolve_sku_against_catalog(_CN_CATALOG, text="那十五天的呢") == "SK-15"
    assert (
        ps._resolve_explicit_sku(
            "SK-3", "那15天的呢", {"skus": _CN_CATALOG, "stage": "select_sku"}
        )
        == "SK-15"
    )


def test_sku_not_matched_guides_user(monkeypatch):
    monkeypatch.setattr(ps, "_call_limbs", lambda *a, **k: "{}")
    sid = "test-pp-not-matched"
    ps._PENDING[sid] = {
        "stage": "select_sku",
        "spu_type": "super",
        "driver_no": 1,
        "skus": list(_CN_CATALOG),
        "options": [],
        "emit_options": False,
    }
    out = ps.run_product_purchase(
        "我要30天卡", action="select", session_id=sid
    )
    data = json.loads(out["answer"])
    assert data["status"] == "sku_not_matched"
    assert "30" in str(data.get("asked_days"))
    assert "3天卡" in data["available"] or "15天卡" in data["available"]
    assert "点" in data["hint"] or "天" in data["hint"]
    opts = ps.consume_product_options_for_emit(sid)
    assert opts and opts[0]["kind"] == "product"
    assert ps._PENDING[sid]["stage"] == "select_sku"


def test_has_active_vip_blocks_purchase(monkeypatch):
    def fake(name, arguments=None):
        assert name == "estimateProduct"
        return json.dumps(
            {
                "ok": True,
                "hasActiveVip": True,
                "activeVip": {
                    "cardNo": "C-1",
                    "cardType": 7,
                    "cardTypeLabel": "七天卡",
                    "expireTime": 1790000000000,
                    "minAddIncome": "560",
                },
                "skus": _CN_CATALOG,
            }
        )

    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", "990290045140")
    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-active"
    ps._PENDING.pop(sid, None)
    out = ps.run_product_purchase("我想买增收工具", action="start", session_id=sid)
    data = json.loads(out["answer"])
    assert data["status"] == "has_active_vip"
    assert "生效" in data["hint"]
    assert ps._PENDING[sid]["stage"] == "active_vip"
    opts = ps.consume_product_options_for_emit(sid)
    assert len(opts) == 1 and opts[0]["kind"] == "success"
    # 禁止在 active_vip 阶段 select
    out2 = ps.run_product_purchase(
        "还是买一个吧", action="select", sku_id="SK-15", session_id=sid
    )
    data2 = json.loads(out2["answer"])
    assert data2["error"] == "illegal_action"


def test_estimate_with_named_day_short_circuits_to_pay(monkeypatch):
    """用户直接说「买7天」且模型调 estimate：应下单成功，不能 sku_not_in_catalog 空转。"""
    calls = []

    def fake(name, arguments=None):
        calls.append(name)
        if name == "estimateProduct":
            return json.dumps({"ok": True, "hasActiveVip": False, "skus": _CN_CATALOG})
        if name == "createProductOrder":
            assert arguments.get("skuId") == "SK-7"
            return json.dumps(
                {
                    "ok": True,
                    "orderId": "GO-7DAY",
                    "skuId": "SK-7",
                    "name": "超级版·七天卡（限量200份）",
                    "price": 45.99,
                    "status": "created",
                }
            )
        return "{}"

    monkeypatch.setenv("LIMBS_TEST_DRIVER_NO", "990290045140")
    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-estimate-7day"
    ps._PENDING.pop(sid, None)
    out = ps.run_product_purchase(
        "我想了一下，还是买7天的卡吧",
        action="estimate",
        session_id=sid,
    )
    data = json.loads(out["answer"])
    assert data["status"] == "need_confirm_pay", data
    assert data["sku_id"] == "SK-7"
    assert "estimateProduct" in calls
    assert "createProductOrder" in calls
    assert ps._PENDING[sid]["stage"] == "confirm_pay"


def test_pending_unpaid_order_error(monkeypatch):

    def fake(name, arguments=None):
        assert name == "createProductOrder"
        return json.dumps(
            {
                "ok": False,
                "error": "pending_unpaid_order",
                "rpcCode": "1004",
                "message": "存在待支付订单",
                "hint": "请先完成或取消原订单",
            }
        )

    monkeypatch.setattr(ps, "_call_limbs", fake)
    sid = "test-pp-unpaid"
    ps._PENDING[sid] = {
        "stage": "select_sku",
        "spu_type": "super",
        "driver_no": 1,
        "skus": list(_CN_CATALOG),
        "options": [
            {
                "kind": "product",
                "skuId": "SK-15",
                "title": "超级版·十五天卡",
                "paid": 89.99,
                "cardType": 15,
            }
        ],
        "emit_options": False,
    }
    out = ps.run_product_purchase(
        "15天的", action="select", sku_id="SK-15", session_id=sid
    )
    data = json.loads(out["answer"])
    assert data["status"] == "error"
    assert data["error"] == "pending_unpaid_order"
    blob = f"{data.get('hint') or ''}{data.get('message') or ''}"
    assert "待支付" in blob or "原订单" in blob
    assert ps._PENDING[sid]["stage"] == "select_sku"
    assert ps.consume_product_options_for_emit(sid)
