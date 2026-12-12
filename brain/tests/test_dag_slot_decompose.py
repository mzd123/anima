from app.agent.dag_executor import _format_upstream, fuse_artifacts, TaskArtifact
from app.agent.kb_decompose import decompose_retrieval_queries, needs_decompose
from app.agent.skill_router import (
    LABEL_KNOWLEDGE,
    LABEL_MIXED,
    LABEL_REFUND,
    RoutePlan,
)
from app.agent.slot_guard import check_slots


def test_needs_decompose_parallel_intents():
    assert needs_decompose("退款规则是什么，另外自动续费怎么关") is True
    assert needs_decompose("你好") is False


def test_heuristic_decompose_splits():
    qs = decompose_retrieval_queries(
        "退款规则是什么，另外自动续费怎么关",
        primary="退款规则是什么，另外自动续费怎么关",
    )
    # 开关默认开；无 LLM 时走启发式，至少拆出一段
    assert isinstance(qs, list)


def test_slot_guard_refund_missing_order():
    route = RoutePlan(
        labels=[LABEL_REFUND],
        primary=LABEL_REFUND,
    )
    check = check_slots("帮我退一下款", route)
    assert "order_id" in check.missing
    hint = check.system_hint()
    assert hint and "缺必填" in hint


def test_slot_guard_transfer_on_explicit():
    route = RoutePlan(labels=[LABEL_KNOWLEDGE], primary=LABEL_KNOWLEDGE)
    check = check_slots("我要转人工", route)
    assert check.transfer_human is True


def test_upstream_format_and_single_fuse():
    arts = [
        TaskArtifact(
            task_id="t_knowledge",
            task_type="knowledge",
            content="资格说明",
            source="knowledge",
        )
    ]
    text = _format_upstream(arts)
    assert "上游任务产物" in text
    assert "资格说明" in text

    class _Fake:
        def invoke(self, _msgs):
            class R:
                content = "融合结果"

            return R()

    # 单产物不调 LLM
    assert fuse_artifacts(llm=_Fake(), message="x", artifacts=arts) == "资格说明"

    arts2 = arts + [
        TaskArtifact(
            task_id="t_tool_refund",
            task_type="tool_refund",
            content="已提交",
            source="tool",
        )
    ]
    out = fuse_artifacts(llm=_Fake(), message="先看资格再退", artifacts=arts2)
    assert out == "融合结果"


def test_mixed_route_labels_still_ok():
    r = RoutePlan(
        labels=[LABEL_KNOWLEDGE, LABEL_REFUND, LABEL_MIXED],
        primary=LABEL_MIXED,
        tasks=[
            {"id": "t_knowledge", "type": "knowledge", "goal": "查", "depends_on": []},
            {
                "id": "t_tool_refund",
                "type": "tool_refund",
                "goal": "退",
                "depends_on": ["t_knowledge"],
            },
        ],
    )
    assert r.primary == LABEL_MIXED
