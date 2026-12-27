"""
多标签任务规划：拆技能任务 + 标依赖 + 定执行顺序。

Java 对照：
  build_task_plan ≈ Planner.plan(message, RoutePlan) → 回写 route.tasks
  _topo_sort      ≈ 拓扑排序（Kahn）；环检测失败时降级按原序追加
  depends_on      ≈ 工作流边：A → B 表示 B 依赖 A

注意：
  本模块只「画图」，不替代 ReAct 调工具。
  真执行在 dag_executor；这里产出的 tasks 也会注入 System 约束模型。
"""

from __future__ import annotations

import logging
from typing import Any

from app.agent.skill_router import (
    LABEL_KNOWLEDGE,
    LABEL_MIXED,
    LABEL_APPEAL,
    LABEL_PRODUCT,
    LABEL_RIDE,
    LABEL_REFUND,
    LABEL_WORKPLACE,
    RoutePlan,
    _TOOL_LABELS,
)

logger = logging.getLogger(__name__)


def _topo_sort(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Kahn 拓扑排序。

    ≈ 工作流引擎在调度前把节点排成可执行序列；
    若有环 / 坏依赖，剩余节点按原序追加（fail-open，避免整轮挂死）。
    """
    by_id = {t["id"]: t for t in tasks}
    pending = set(by_id)
    done: list[str] = []
    while pending:
        ready = [
            tid
            for tid in pending
            if all(d in done for d in (by_id[tid].get("depends_on") or []))
        ]
        if not ready:
            logger.warning(
                "[任务规划] 拓扑排序遇环或坏依赖，剩余按原序追加 | pending=%s",
                sorted(pending),
            )
            for tid in list(pending):
                done.append(tid)
                pending.remove(tid)
            break
        for tid in sorted(ready):
            done.append(tid)
            pending.remove(tid)
    return [by_id[tid] for tid in done if tid in by_id]


def build_task_plan(message: str, route: RoutePlan) -> RoutePlan:
    """
    根据路由标签生成任务列表（含依赖），写回 route.tasks。

    ≈ void enrichWithTasks(RoutePlan route, String message);
    启发式：出现「先…再… / 资格 / 条件」等 → 知识任务作为工具任务的前置依赖。
    """
    q = (message or "").strip()
    labels = set(route.labels)
    tasks: list[dict[str, Any]] = []

    need_knowledge = LABEL_KNOWLEDGE in labels or LABEL_MIXED in labels
    tool_labels = sorted(labels & _TOOL_LABELS)

    knowledge_before_tool = bool(
        need_knowledge
        and tool_labels
        and (
            ("先" in q and ("再" in q or "然后" in q))
            or ("能不能" in q and ("入口" in q or "怎么办" in q or "如何" in q))
            or ("资格" in q)
            or ("条件" in q and ("退" in q or "买" in q or "报修" in q))
        )
    )
    logger.info(
        "[任务规划] ▶ 开始 | labels=%s need_knowledge=%s tools=%s knowledge_before_tool=%s",
        sorted(labels),
        need_knowledge,
        tool_labels,
        knowledge_before_tool,
    )

    kid = None
    if need_knowledge and (tool_labels or LABEL_KNOWLEDGE in labels):
        kid = "t_knowledge"
        tasks.append(
            {
                "id": kid,
                "type": "knowledge",
                "goal": "检索相关政策/手册并回答知识部分",
                "depends_on": [],
            }
        )

    for lab in tool_labels:
        tid = f"t_{lab}"
        depends: list[str] = []
        if knowledge_before_tool and kid:
            depends = [kid]
        goal = {
            LABEL_REFUND: "处理退款相关动作（缺参先澄清）",
            LABEL_WORKPLACE: "处理工位报修流程（缺参先澄清）",
            LABEL_PRODUCT: "处理买卡/超级版流程（缺参先澄清）",
            LABEL_APPEAL: "发起行程判责申诉并等待平台自动审核结果",
            LABEL_RIDE: "处理乘客打车：收起终点、预估、确认后下单，行程以查单为准",
        }.get(lab, "调用对应工具技能")
        tasks.append(
            {
                "id": tid,
                "type": lab,
                "goal": goal,
                "depends_on": depends,
            }
        )

    if not tasks:
        route.tasks = []
        logger.info("[任务规划] ◀ 无任务（多为闲聊）")
        return route

    route.tasks = _topo_sort(tasks)
    logger.info(
        "[任务规划] ◀ 完成 | n=%s order=%s deps=%s",
        len(route.tasks),
        [t["id"] for t in route.tasks],
        {t["id"]: t.get("depends_on") for t in route.tasks},
    )
    return route


def knowledge_goals(route: RoutePlan) -> list[str]:
    """取出所有知识任务的 goal，供调试 / 展示。"""
    return [t["goal"] for t in route.tasks if t.get("type") == "knowledge"]
