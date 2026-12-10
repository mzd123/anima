from app.agent.orchestrator import resolve_path, allowed_tools_for
from app.agent.skill_router import (
    LABEL_CHITCHAT,
    LABEL_KNOWLEDGE,
    LABEL_MIXED,
    LABEL_REFUND,
    RoutePlan,
)


def test_resolve_path_chitchat():
    r = RoutePlan(labels=[LABEL_CHITCHAT], primary=LABEL_CHITCHAT)
    assert resolve_path(r) == "chitchat"


def test_resolve_path_knowledge():
    r = RoutePlan(labels=[LABEL_KNOWLEDGE], primary=LABEL_KNOWLEDGE)
    assert resolve_path(r) == "knowledge"


def test_resolve_path_tool():
    r = RoutePlan(labels=[LABEL_REFUND], primary=LABEL_REFUND)
    assert resolve_path(r) == "tool"
    assert "refund" in allowed_tools_for(r)


def test_resolve_path_mixed():
    r = RoutePlan(
        labels=[LABEL_KNOWLEDGE, LABEL_REFUND, LABEL_MIXED],
        primary=LABEL_MIXED,
    )
    assert resolve_path(r) == "mixed"
    assert "refund" in allowed_tools_for(r)
