"""
多标签任务规划：拆技能任务 + 标依赖 + 定执行顺序。

不替代 ReAct 调工具；产出任务 DAG 摘要注入 System，约束模型按依赖推进。
知识类任务可在编排层先跑检索（由 service 消费）。
"""

from __future__ import annotations

import logging
from typing import Any

from app.agent.skill_router import (
    LABEL_KNOWLEDGE,
    LABEL_MIXED,
    LABEL_PRODUCT,
    LABEL_REFUND,
    LABEL_WORKPLACE,
    RoutePlan,
    _TOOL_LABELS,
)

logger = logging.getLogger(__name__)


def _topo_sort(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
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
            # 环或坏依赖：剩余按原序追加
            for tid in list(pending):
                done.append(tid)
                pending.remove(tid)
            break
        for tid in sorted(ready):
            done.append(tid)
            pending.remove(tid)
    return [by_id[tid] for tid in done if tid in by_id]


def build_task_plan(message: str, route: RoutePlan) -> RoutePlan:
    """根据路由标签生成任务列表（含依赖）。"""
    q = (message or "").strip()
    labels = set(route.labels)
    tasks: list[dict[str, Any]] = []

    need_knowledge = LABEL_KNOWLEDGE in labels or LABEL_MIXED in labels
    tool_labels = sorted(labels & _TOOL_LABELS)

    # 启发式依赖：
    # - 「先看资格/能不能再…入口/办理」→ 知识先于工具
    # - 「查完订单再退款」类：仍允许多工具，知识可并行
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
        }.get(lab, "调用对应工具技能")
        tasks.append(
            {
                "id": tid,
                "type": lab,
                "goal": goal,
                "depends_on": depends,
            }
        )

    # 仅闲聊
    if not tasks:
        route.tasks = []
        return route

    route.tasks = _topo_sort(tasks)
    logger.info(
        "[任务规划] n=%s order=%s",
        len(route.tasks),
        [t["id"] for t in route.tasks],
    )
    return route


def knowledge_goals(route: RoutePlan) -> list[str]:
    return [t["goal"] for t in route.tasks if t.get("type") == "knowledge"]
