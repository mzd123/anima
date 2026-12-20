from app.agent.orchestrator import (
    _looks_like_appeal,
    _looks_like_appeal_action,
    allowed_tools_for,
    resolve_path,
)
from app.agent.skill_router import LABEL_APPEAL, LABEL_REFUND, _rule_parse, route_skills
from app.agent.task_planner import build_task_plan


def test_rule_parse_appeal_keywords():
    signals = _rule_parse("刚才那单被扣了违约金，帮我申诉")
    assert LABEL_APPEAL in signals.hit_labels
    assert LABEL_REFUND not in signals.hit_labels


def test_route_appeal_not_refund():
    plan = route_skills("刚才那单被扣了违约金，帮我申诉")
    assert LABEL_APPEAL in plan.labels or plan.primary == LABEL_APPEAL or "appeal_kw" in (plan.reason or "")
    # 规则层至少要命中申诉；最终 labels 在 mock/无 LLM 时走规则兜底
    signals = _rule_parse("刚才那单被扣了违约金，帮我申诉")
    assert "appeal_kw" in signals.signals


def test_allowed_tools_for_appeal():
    from app.agent.skill_router import RoutePlan

    route = RoutePlan(labels=[LABEL_APPEAL], primary=LABEL_APPEAL)
    assert resolve_path(route) == "tool"
    names = allowed_tools_for(route)
    assert "tripAppeal" in names
    assert "trip_appeal" in names
    assert "refund" not in names


def test_planner_appeal_task():
    from app.agent.skill_router import RoutePlan

    route = RoutePlan(labels=[LABEL_APPEAL], primary=LABEL_APPEAL)
    route = build_task_plan("帮我申诉违约金", route)
    assert any(t.get("type") == LABEL_APPEAL for t in route.tasks)


def test_looks_like_appeal():
    assert _looks_like_appeal("帮我申诉")
    assert not _looks_like_appeal("我想退款")


def test_appeal_action_not_policy_question():
    assert _looks_like_appeal_action("刚才那单被扣了违约金，帮我申诉")
    assert not _looks_like_appeal_action("违约金怎么扣")
    assert not _looks_like_appeal_action("申诉流程是什么")
