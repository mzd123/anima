"""
混合竖线任务 DAG 执行器（行业架构图右侧「多标签混合」竖线）。

与「只把任务计划写进 Prompt 指望模型自觉」不同：这里按 depends_on **真执行**——
  1) knowledge 任务：基于已注入证据生成知识分答
  2) tool_* 任务：把上游产物注入后再跑过滤工具集上的 ReAct
  3) fusion：分点汇总各任务产物（标注知识/工具来源）

Java 对照：
  execute_mixed_sync ≈ WorkflowEngine.run(dag)
  TaskArtifact       ≈ 每个节点的 ExecutionResult
  run_react 回调     ≈ 注入的 ToolExecutor / AgentRunner（避免本模块直接依赖 LangGraph）
  fuse_artifacts     ≈ 最后的 Aggregator / Reducer 步骤

闲聊 / 纯知识 / 纯工具竖线不走本模块。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from langchain_core.messages import HumanMessage, SystemMessage

from app.agent.skill_router import LABEL_KNOWLEDGE, RoutePlan

logger = logging.getLogger(__name__)

FUSION_PROMPT = """你是 Anima 结果汇总器。将各任务产物融合成一条对用户的完整中文回复。
规则：
1. 按任务分点组织，标注来源（知识/工具）
2. 不要编造任务产物里没有的事实
3. 若某任务缺参/失败，如实说明并给出下一步
4. 语气简洁，不要重复粘贴大段原文"""


@dataclass
class TaskArtifact:
    """单个任务节点的产出。≈ record TaskArtifact(id, type, content, source)"""

    task_id: str
    task_type: str
    content: str
    source: str  # knowledge | tool | skip


@dataclass
class DagResult:
    """整张 DAG 跑完的结果。fused=true 表示走过汇总器。"""

    answer: str
    artifacts: list[TaskArtifact] = field(default_factory=list)
    fused: bool = False


def _task_order(route: RoutePlan) -> list[dict[str, Any]]:
    """任务已在 planner 里做过拓扑排序，这里按序取出即可。"""
    return list(route.tasks or [])


def _format_upstream(artifacts: list[TaskArtifact]) -> str:
    """
    把已完成任务的产物编成 System 文本，塞给下游。

    ≈ 工作流里把上一节点 Output 写入下一节点 Input Context。
    """
    if not artifacts:
        return ""
    lines = ["# 上游任务产物（供下游使用）"]
    for a in artifacts:
        body = (a.content or "").strip()
        if len(body) > 800:
            body = body[:800] + "…"
        lines.append(f"- [{a.source}] {a.task_id}/{a.task_type}: {body}")
    return "\n".join(lines)


def _llm_text(llm: Any, system: str, user: str) -> str:
    """同步调一次 LLM。≈ chatClient.call(system, user).content()"""
    resp = llm.invoke(
        [SystemMessage(content=system), HumanMessage(content=user)]
    )
    return (getattr(resp, "content", None) or str(resp) or "").strip()


def run_knowledge_task(
    *,
    llm: Any,
    message: str,
    hints: list[str],
    goal: str,
) -> TaskArtifact:
    """
    知识任务节点：不调工具，只根据已检索证据写分答。

    ≈ KnowledgeNode.execute(context) → String answer
    """
    evidence = "\n\n".join(h for h in hints if h) or "（本轮无知识命中）"
    system = (
        "你是 Anima 知识任务执行器。只依据已注入证据（含知识库参考或联网检索参考）回答本任务目标，不要调用工具。\n"
        f"任务目标：{goal}\n"
        "若引用联网检索参考，请注明来源链接；若证据不足，明确说依据不足。"
    )
    user = f"用户问题：{message}\n\n证据：\n{evidence}"
    logger.info("[DAG] ▶ 知识任务 | goal=%r | 证据段数=%s", goal, len(hints))
    try:
        text = _llm_text(llm, system, user)
        logger.info("[DAG] ◀ 知识任务完成 | 产出长度=%s | 预览=%r", len(text or ""), (text or "")[:80])
    except Exception as exc:  # noqa: BLE001
        logger.warning("[DAG] 知识任务失败: %s", exc)
        text = "（知识任务执行失败，请稍后重试）"
    return TaskArtifact(
        task_id="t_knowledge",
        task_type=LABEL_KNOWLEDGE,
        content=text or "（无）",
        source="knowledge",
    )


def fuse_artifacts(
    *,
    llm: Any,
    message: str,
    artifacts: list[TaskArtifact],
) -> str:
    """
    多任务结果融合。

    ≈ Aggregator.reduce(List<TaskArtifact>) → 用户可见最终回复
    单产物直接返回，省一次 LLM。
    """
    if not artifacts:
        return ""
    if len(artifacts) == 1:
        logger.info("[DAG] 融合跳过：仅 1 个产物，直接返回")
        return artifacts[0].content
    body = "\n\n".join(
        f"### {a.task_id} ({a.source})\n{a.content}" for a in artifacts
    )
    logger.info(
        "[DAG] ▶ 融合汇总 | 产物数=%s sources=%s",
        len(artifacts),
        [a.source for a in artifacts],
    )
    try:
        out = _llm_text(
            llm,
            FUSION_PROMPT,
            f"用户原话：{message}\n\n任务产物：\n{body}",
        ) or body
        logger.info("[DAG] ◀ 融合完成 | 长度=%s | 预览=%r", len(out), out[:80])
        return out
    except Exception as exc:  # noqa: BLE001
        logger.warning("[DAG] 融合失败，降级为拼接: %s", exc)
        return "\n\n".join(
            f"【{a.source}】{a.content}" for a in artifacts if a.content
        )


def execute_mixed_sync(
    *,
    llm: Any,
    message: str,
    route: RoutePlan,
    hints: list[str],
    history: list[Any],
    system_prompt: str,
    run_react: Callable[[list[Any], str], str],
) -> DagResult:
    """
    同步执行混合 DAG。

    参数 run_react：
      由 service 注入的回调 —— (messages, augmentedSystem) -> 工具竖线最终回答。
      这样本模块不直接依赖 LangGraph / create_agent（≈ 依赖倒置 / Strategy）。

    返回：
      answer 为空 → 调用方应回退「单次 ReAct」旧路径。
    """
    from app.core.config import settings

    if not settings.dag_executor_enabled:
        logger.info("[DAG] 执行器关闭（DAG_EXECUTOR_ENABLED=false），交回调用方旧路径")
        return DagResult(answer="", artifacts=[], fused=False)

    tasks = _task_order(route)
    logger.info(
        "[DAG] ▶ 开始执行 | 任务序=%s | hints=%s",
        [t.get("id") for t in tasks],
        len(hints),
    )
    if not tasks:
        logger.warning("[DAG] 任务列表为空，无法执行")
        return DagResult(answer="", artifacts=[], fused=False)

    artifacts: list[TaskArtifact] = []
    tool_answer = ""

    for i, task in enumerate(tasks, start=1):
        ttype = str(task.get("type") or "")
        tid = str(task.get("id") or ttype)
        goal = str(task.get("goal") or "")
        deps = task.get("depends_on") or []
        logger.info(
            "[DAG] —— 第 %s/%s 步 | id=%s type=%s depends_on=%s | goal=%r",
            i,
            len(tasks),
            tid,
            ttype,
            deps,
            goal,
        )

        # --- 知识节点 ---
        if ttype == LABEL_KNOWLEDGE or ttype == "knowledge":
            art = run_knowledge_task(
                llm=llm, message=message, hints=hints, goal=goal or "回答知识部分"
            )
            art.task_id = tid
            artifacts.append(art)
            continue

        # --- 工具节点：先注入上游，再跑 ReAct ---
        if ttype.startswith("tool_") or ttype.startswith("t_tool"):
            upstream = _format_upstream(artifacts)
            aug = system_prompt
            if upstream:
                aug = system_prompt + "\n\n" + upstream
                logger.info("[DAG] 工具任务注入上游产物 | 上游任务数=%s", len(artifacts))
            msgs: list[Any] = list(history)
            for h in hints:
                msgs.append(SystemMessage(content=h))
            if upstream:
                msgs.append(SystemMessage(content=upstream))
            msgs.append(HumanMessage(content=message))
            logger.info("[DAG] ▶ 工具 ReAct | task=%s | msgs=%s", tid, len(msgs))
            try:
                tool_answer = (run_react(msgs, aug) or "").strip()
                logger.info(
                    "[DAG] ◀ 工具 ReAct 完成 | task=%s | 长度=%s | 预览=%r",
                    tid,
                    len(tool_answer),
                    tool_answer[:80],
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[DAG] 工具任务失败 | task=%s | err=%s", tid, exc)
                tool_answer = "（工具任务执行失败，请稍后重试或转人工）"
            artifacts.append(
                TaskArtifact(
                    task_id=tid,
                    task_type=ttype,
                    content=tool_answer or "（无工具产出）",
                    source="tool",
                )
            )
            continue

        logger.info("[DAG] 跳过未知任务类型 | id=%s type=%s", tid, ttype)
        artifacts.append(
            TaskArtifact(task_id=tid, task_type=ttype, content="", source="skip")
        )

    has_tool = any(a.source == "tool" for a in artifacts)
    has_knowledge = any(a.source == "knowledge" for a in artifacts)
    logger.info(
        "[DAG] 节点执行完毕 | has_knowledge=%s has_tool=%s fusion_enabled=%s",
        has_knowledge,
        has_tool,
        settings.dag_fusion_enabled,
    )

    if has_knowledge and has_tool and settings.dag_fusion_enabled:
        answer = fuse_artifacts(llm=llm, message=message, artifacts=artifacts)
        logger.info("[DAG] ◀ 结束（已融合） | answer_len=%s", len(answer or ""))
        return DagResult(answer=answer, artifacts=artifacts, fused=True)
    if has_tool:
        logger.info("[DAG] ◀ 结束（仅工具答） | answer_len=%s", len(tool_answer or ""))
        return DagResult(answer=tool_answer, artifacts=artifacts, fused=False)
    if has_knowledge:
        ans = artifacts[0].content
        logger.info("[DAG] ◀ 结束（仅知识答） | answer_len=%s", len(ans or ""))
        return DagResult(answer=ans, artifacts=artifacts, fused=False)

    logger.warning("[DAG] ◀ 结束但无有效产物")
    return DagResult(answer="", artifacts=artifacts, fused=False)
