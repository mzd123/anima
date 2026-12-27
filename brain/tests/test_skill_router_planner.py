from app.agent.kb_remediate import _heuristic_multi_queries
from app.agent.skill_router import (
    LABEL_APPEAL,
    LABEL_KNOWLEDGE,
    LABEL_MIXED,
    LABEL_PRODUCT,
    LABEL_REFUND,
    LABEL_RIDE,
    _rule_parse,
    route_skills,
)
from app.agent.task_planner import build_task_plan


def test_route_refund_and_knowledge_mixed():
    plan = route_skills("退款规则是什么，另外帮我退一下款")
    assert LABEL_REFUND in plan.labels
    assert LABEL_KNOWLEDGE in plan.labels or LABEL_MIXED in plan.labels


def test_route_product():
    plan = route_skills("我想买超级版套餐")
    assert LABEL_PRODUCT in plan.labels


def test_route_ride_keywords():
    signals = _rule_parse("我要打车去国贸")
    assert LABEL_RIDE in signals.hit_labels
    assert LABEL_REFUND not in signals.hit_labels
    cancel = _rule_parse("取消叫车")
    assert LABEL_RIDE in cancel.hit_labels
    appeal = _rule_parse("刚才那单被扣了违约金，帮我申诉")
    assert LABEL_APPEAL in appeal.hit_labels
    assert LABEL_RIDE not in appeal.hit_labels


def test_planner_knowledge_before_tool_when_gated():
    route = route_skills("先看我有没有退款资格，再帮我退款")
    route = build_task_plan("先看我有没有退款资格，再帮我退款", route)
    assert route.tasks
    ids = [t["id"] for t in route.tasks]
    if "t_knowledge" in ids and "t_tool_refund" in ids:
        k = next(t for t in route.tasks if t["id"] == "t_knowledge")
        r = next(t for t in route.tasks if t["id"] == "t_tool_refund")
        assert "t_knowledge" in (r.get("depends_on") or [])
        assert ids.index("t_knowledge") < ids.index("t_tool_refund")


def test_multi_query_heuristic_variants():
    vs = _heuristic_multi_queries("怎么不停扣费", n=3)
    assert len(vs) >= 2
    assert vs[0]
