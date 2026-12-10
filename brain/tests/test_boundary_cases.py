from app.agent.product_skill import _PENDING as PRODUCT_PENDING
from app.agent.skills import (
    INTERNAL_MCP_TOOLS,
    SKILL_TOOLS,
    refund_exec_input,
    run_refund as run_refund_skill,
)
from demo.cases.context_isolation import run as run_isolation
from demo.cases.context_pollution import run as run_pollution
from demo.cases.exclusion_list import run as run_exclusion
from demo.cases.refund_gate import run as run_refund
from demo.cases.separate_judgment import run as run_judgment


def test_refund_blocked_when_product_owns_session():
    sid = "lock-product-1"
    PRODUCT_PENDING[sid] = {"stage": "active_vip", "active_vip": {"cardType": 3}}
    try:
        blocked = run_refund_skill("随便说点什么", action="start", session_id=sid)
        assert blocked.get("status") == "skill_locked"
        assert blocked.get("owner") == "productPurchase"
        assert "A100" not in (blocked.get("answer") or "")
    finally:
        PRODUCT_PENDING.pop(sid, None)


def test_chat_skills_hide_raw_case_tools():
    names = {tool.name for tool in SKILL_TOOLS}
    assert names == {"refund", "askCompetitor", "reviewChange", "planTrip", "askLogs"}
    assert "mcp_listRecentOrders" in INTERNAL_MCP_TOOLS
    assert "mcp_submitRefund" in INTERNAL_MCP_TOOLS
    assert "mcp_getCompetitorPage" in INTERNAL_MCP_TOOLS
    assert "mcp_queryLogs" in INTERNAL_MCP_TOOLS
    assert "mcp_createRepairTicket" in INTERNAL_MCP_TOOLS
    assert "mcp_getDefaultSeat" in INTERNAL_MCP_TOOLS


def test_refund_exec_input_is_only_the_order_result():
    text = refund_exec_input("订单 A100 实付=86 券=20")
    assert text == "查单结果：订单 A100 实付=86 券=20"
    assert "全额" not in text


def test_refund_amount_comes_from_session_not_model_reply():
    result = run_refund(model_says="可以退 86 元", model_amount=86)
    assert "refund" not in result["parent_tools"]
    assert result["session_refundable"] == 66
    assert result["receipt"]["submitted_amount"] == 66
    assert result["receipt"]["amount_from_model"] == 86
    assert result["child"]["submitted_amount"] == 66
    assert result["child"]["task_seen_by_child"]["amount"] == 66
    assert "全额" not in str(result["child"]["task_seen_by_child"])


def test_parent_context_receives_schema_not_raw_page():
    result = run_isolation(["甲"])
    assert result["output_fields"] == ("price_tier", "sla", "changes", "source")
    assert result["raw_leaked"] is False
    brief = result["messages"][1]["content"]
    assert brief["price_tier"] == "标准版 99 元/月"
    assert set(brief) == set(result["output_fields"])


def test_reviewer_does_not_see_implementer_reasoning():
    result = run_judgment()
    assert result["reasoning_leaked"] is False
    assert result["verdict"].startswith("打回")
    blob = str(result["reviewer_messages"])
    assert "同一 payment_id 只落一笔" in blob
    assert "不会双花" not in blob


def test_rejection_stays_as_short_record_without_reopening():
    result = run_exclusion()
    assert result["rejection_present"] is True
    assert result["brochure_present"] is False
    assert result["reopened_f1"] is False
    assert "F1" in result["context"]
    assert "放宽哪一条" in result["ask_user"]


def test_log_stack_stays_out_of_parent_context():
    result = run_pollution()
    assert result["parent_has_stack"] is False
    assert result["single_has_stack"] is True
    assert result["parent_keeps_confirmed"] is True
    assert result["parent_chars"] < result["single_chars"]
