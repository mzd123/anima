"""LangChain 对话编排层 —— brain 的核心。

================================================================================
给 Java 同学的对照
================================================================================
- 外层 orchestrator ≈ 硬路由分发器（闲聊/知识/工具/混合四条竖线）
- ReAct create_agent ≈ **仅工具/混合竖线内部**的工具循环，不再充当全局路由器
- HumanMessage / AIMessage / SystemMessage ≈ 发给大模型的聊天记录 DTO
- StructuredTool.invoke ≈ 远程/本地方法调用；结果以 ToolMessage 回灌给模型

一轮流式问答：
  chat_stream
    → astream_chat
         → plan_turn（清洗/指代补全/硬路由/子查询/知识检索）
         → chitchat|knowledge：直连 LLM
         → tool：过滤工具子集后 ReAct
         → mixed：任务 DAG（知识→工具→融合）
         → _persist
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.agent.callbacks import DawnIOCallback
from app.core.config import settings
from app.db import mysql as chat_db
from app.db.mysql import ChatTurnRecord
from app.mcp.client import load_mcp_tools
from app.tools.http_tools import HTTP_TOOLS

logger = logging.getLogger("brain.agent")

# 角色设定：create_agent 的 system_prompt 会自动插到消息列表最前
# （ReAct 路径不必再手动塞 SystemMessage；Mock 直连路径仍手动塞）
# 默认全量图兜底提示（请求主路径已改用 orchestrator 分竖线 prompt）
SYSTEM_PROMPT = """你是 Dawn 大脑（brain）助手。默认简洁中文。
工具缺参先澄清；禁止编造工具未返回的事实。
一次只推进一个状态机技能（退款/报修/买卡）。
"""

# 模型↔工具最多来回多少步，防止死循环（LangGraph recursion_limit）
REACT_RECURSION_LIMIT = 25


def _run_config() -> dict[str, Any]:
    """每次 invoke/astream 带上的运行配置：步数上限 + IO 回调。"""
    return {
        "recursion_limit": REACT_RECURSION_LIMIT,
        "callbacks": [DawnIOCallback()],
    }


class MockLLM:
    """无 API Key 时的本地假模型。

    接口形状对齐 ChatOpenAI（invoke / stream / astream），
    但不支持 bind_tools，因此走不了 create_agent，只能直连回一段话。
    """

    def invoke(self, messages: list[Any], **kwargs: Any) -> AIMessage:
        human = next(
            (
                m.content
                for m in reversed(messages)
                if isinstance(m, HumanMessage) or getattr(m, "type", "") == "human"
            ),
            "",
        )
        return AIMessage(
            content=(
                f"[mock] 已收到：{human}\n"
                "（开启真实 LLM：设置 AGENT_MOCK_LLM=false 并配置 LLM_*）"
            )
        )

    def stream(self, messages: list[Any], **kwargs: Any) -> Iterator[AIMessage]:
        text = self.invoke(messages).content
        for ch in text:
            yield AIMessage(content=ch)

    async def astream(self, messages: list[Any], **kwargs: Any):
        for ch in self.stream(messages):
            yield ch


def _patch_dashscope_reasoning_content() -> None:
    """LangChain ChatOpenAI 默认丢弃百炼的 reasoning_content，补进 additional_kwargs。"""
    from langchain_openai.chat_models import base as oai_base

    if getattr(oai_base, "_dawn_reasoning_patched", False):
        return
    orig = oai_base._convert_delta_to_message_chunk

    def _patched(_dict: Any, default_class: Any):
        chunk = orig(_dict, default_class)
        rc = _dict.get("reasoning_content") if hasattr(_dict, "get") else None
        if rc and isinstance(chunk, AIMessageChunk):
            chunk.additional_kwargs["reasoning_content"] = (
                rc if isinstance(rc, str) else str(rc)
            )
        return chunk

    oai_base._convert_delta_to_message_chunk = _patched  # type: ignore[assignment]
    oai_base._dawn_reasoning_patched = True  # type: ignore[attr-defined]


def _chunk_reasoning(chunk: Any) -> str:
    """抽出模型真实思考增量（百炼 reasoning_content）。"""
    if chunk is None:
        return ""
    kwargs = getattr(chunk, "additional_kwargs", None) or {}
    if isinstance(kwargs, dict):
        rc = kwargs.get("reasoning_content")
        if isinstance(rc, str) and rc:
            return rc
    return ""


def build_llm():
    """创建大模型客户端。

    ChatOpenAI 接的是 OpenAI 兼容协议（百炼 DashScope 也走同一套 base_url + api_key）。
    streaming=True：流式路径才能真正边生成边推 SSE。
    """
    if (
        settings.agent_mock_llm
        or not settings.llm_api_key
        or settings.llm_api_key.startswith("sk-xxx")
    ):
        logger.warning("using MockLLM")
        return MockLLM()
    key = settings.llm_api_key
    extra_body: dict[str, Any] | None = None
    if settings.llm_enable_thinking:
        # 百炼：流式先推 reasoning_content，再推 content
        extra_body = {"enable_thinking": True}
        _patch_dashscope_reasoning_content()
    logger.info(
        "build_llm | model=%s | base=%s | thinking=%s | key=%s…%s | len=%d",
        settings.llm_model,
        settings.llm_base_url,
        bool(extra_body),
        key[:7],
        key[-4:],
        len(key),
    )
    return ChatOpenAI(
        api_key=key,
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        temperature=0.2,  # 越低越稳、越少胡编
        streaming=True,
        extra_body=extra_body,
    )


def collect_tools() -> list[Any]:
    """汇总「外层 create_agent 菜单」里的全部工具（仅在 Agent new / rebuild 时调用）。

    Java 对照：≈ 组装一份给大模型看的 Facade 列表，不是每次请求都重新拉。

    来源：
      1. HTTP_TOOLS           — 本地 httpx（httpbin 等）
      2. MCP mcp_*（过滤后）  — limbs；夹具进 INTERNAL_MCP_TOOLS 黑名单
      3. SKILL_TOOLS          — 代码型 refund / askCompetitor / …
      4. workplaceRepair / productPurchase — 状态机（MCP 内部用）
      5. build_md_skill_tools — 文档型激活工具（workplace_repair / product_purchase）

    文档型「加载 vs 使用」成对出现：
      加载：下划线 *_repair / product_purchase（md）→ 返回 SKILL.md
      使用：驼峰 workplaceRepair / productPurchase → action 推进 + 打 MCP

    真正执行在对话中：LangGraph 见 tool_calls → StructuredTool.invoke。
    """
    from app.agent.md_skills import build_md_skill_tools
    from app.agent.product_skill import product_purchase
    from app.agent.skills import INTERNAL_MCP_TOOLS, SKILL_TOOLS
    from app.agent.workplace_skill import workplace_repair

    # --- 1) 本地 HTTP 演示工具 ---
    tools = list(HTTP_TOOLS)
    try:
        # --- 2) limbs 清单包装成 mcp_*；再按黑名单剔除案例夹具 ---
        # 例如 mcp_getDefaultSeat / mcp_createRepairTicket 不会出现在外层菜单，
        # 只允许 workplaceRepair 内部 _call_limbs 直调同名 MCP 工具。
        remote = load_mcp_tools()
        tools.extend(tool for tool in remote if tool.name not in INTERNAL_MCP_TOOLS)
    except Exception as exc:  # noqa: BLE001
        # limbs 没起时不拖垮 brain；get_agent 还会热加载
        logger.warning("load mcp tools failed: %s", exc)

    # --- 3) 代码型技能：refund / askCompetitor / … ---
    tools.extend(SKILL_TOOLS)

    # --- 4) 状态机「使用」入口（驼峰）---
    tools.append(workplace_repair)
    tools.append(product_purchase)

    # --- 5) 文档型「加载」入口（下划线）：扫 SKILL.md ---
    tools.extend(build_md_skill_tools())
    return tools


def ensure_session_id(session_id: str | None, userid: str | None = None) -> str:
    """有非空且仍在闲置 TTL 内的 session_id 则沿用；否则新建 uuid.hex。

    问答 session 与登录 JWT 无关；闲置超时由 chat_session_ttl_minutes 控制。
    """
    sid = session_id.strip() if session_id and session_id.strip() else ""
    if not sid:
        return uuid.uuid4().hex
    if userid is None:
        return sid
    try:
        if chat_db.is_chat_session_active(sid, userid):
            return sid
    except Exception as exc:  # noqa: BLE001
        logger.warning("check session active failed: %s", exc)
        return sid
    logger.info("chat session expired | session_id=%s | userid=%s", sid, userid)
    return uuid.uuid4().hex


def _usage_from_response(result: Any) -> tuple[int, int, int]:
    """尽量从 LangChain / OpenAI 响应元数据抠 token 用量。"""
    usage = getattr(result, "usage_metadata", None) or {}
    if isinstance(usage, dict) and usage:
        prompt = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
        completion = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
        total = int(usage.get("total_tokens") or (prompt + completion))
        return prompt, completion, total
    meta = getattr(result, "response_metadata", None) or {}
    token_usage = meta.get("token_usage") or meta.get("usage") or {}
    if isinstance(token_usage, dict):
        prompt = int(token_usage.get("prompt_tokens") or 0)
        completion = int(token_usage.get("completion_tokens") or 0)
        total = int(token_usage.get("total_tokens") or (prompt + completion))
        return prompt, completion, total
    return 0, 0, 0


def estimate_tokens(text: str) -> int:
    """官方 usage 缺失时的粗估（脚手架用）。"""
    if not text:
        return 0
    return max(1, len(text))


def estimate_messages_tokens(messages: list[Any]) -> int:
    """按整份 messages 粗估 prompt tokens（含历史）。"""
    total = 0
    for m in messages:
        total += estimate_tokens(str(getattr(m, "content", "") or ""))
    return max(1, total)


def _last_ai_text(messages: list[Any]) -> str:
    """ReAct 结束后取最后一条「有正文、无 tool_calls」的 AI 回复作为最终答案。"""
    for message in reversed(messages or []):
        if isinstance(message, AIMessage) and message.content and not message.tool_calls:
            return str(message.content)
        if getattr(message, "type", "") == "ai":
            content = getattr(message, "content", None) or ""
            tool_calls = getattr(message, "tool_calls", None) or []
            if content and not tool_calls:
                return str(content)
    return ""


def _chunk_text(chunk: Any) -> str:
    """从流式 chunk 抽出可展示字符串（兼容 str / content blocks）。"""
    if chunk is None:
        return ""
    content = getattr(chunk, "content", None)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "".join(parts)
    return ""


class DawnAgent:
    """持有 LLM + 工具表 + ReAct 图，负责一轮对话的编排与落库。"""

    def __init__(self) -> None:
        self.llm = build_llm()
        self.tools = collect_tools()
        self._tool_map = {t.name: t for t in self.tools}
        # CompiledStateGraph；MockLLM 时为 None，走直连路径
        self._graph = self._build_react_graph()

    def _build_react_graph(self, tools: list[Any] | None = None, system_prompt: str | None = None):
        """真实 LLM → create_agent；Mock → None。

        外层默认图保留全量工具（兼容）；真正请求应走 build_path_graph，
        只在工具/混合竖线内挂子集，避免 ReAct 充当全局路由。
        """
        if isinstance(self.llm, MockLLM):
            return None
        from app.agent.md_skills import md_skill_catalog_for_prompt

        prompt = (system_prompt or SYSTEM_PROMPT) + md_skill_catalog_for_prompt()
        use_tools = self.tools if tools is None else tools
        return create_agent(
            model=self.llm,
            tools=use_tools or None,
            system_prompt=prompt,
        )

    def build_path_graph(self, *, tools: list[Any], system_prompt: str):
        """工具/混合竖线专用：ReAct 只看见本竖线允许的工具。"""
        return self._build_react_graph(tools=tools, system_prompt=system_prompt)

    def rebuild_graph(self) -> None:
        """工具集变更后重建图（例如 MCP 热加载）。"""
        self._tool_map = {t.name: t for t in self.tools}
        self._graph = self._build_react_graph()

    def _load_history(self, session_id: str, userid: str) -> list[Any]:
        """从 MySQL 拉本会话历史，转成 LangChain Message。

        必须带 userid，避免不同用户共用同一 session_id 时串号。
        """
        try:
            rows = chat_db.fetch_session_messages(session_id, userid=userid)
        except Exception as exc:  # noqa: BLE001
            logger.warning("load history failed: %s", exc)
            return []
        history: list[Any] = []
        for row in rows:
            role = row.get("role")
            content = row.get("content") or ""
            if role == "user":
                history.append(HumanMessage(content=content))
            elif role == "assistant":
                history.append(AIMessage(content=content))
        return history

    def _history_snippets_for_rewrite(self, history: list[Any]) -> list[str]:
        """把最近几轮历史压成短句，供检索向改写参考（不做指代硬编码）。"""
        snippets: list[str] = []
        for m in history[-6:]:
            content = getattr(m, "content", None)
            if not content:
                continue
            role = "用户" if isinstance(m, HumanMessage) else "助手"
            text = str(content).strip().replace("\n", " ")
            if len(text) > 120:
                text = text[:120] + "…"
            snippets.append(f"{role}: {text}")
        return snippets

    def plan_turn(self, message: str, session_id: str, userid: str):
        """外层编排：清洗/路由/分竖线；ReAct 仅工具竖线使用。"""
        from app.agent.orchestrator import plan_turn

        history = self._load_history(session_id, userid)
        return plan_turn(
            message=message,
            session_id=session_id,
            userid=userid,
            history=history,
            history_snippets=self._history_snippets_for_rewrite(history),
        ), history

    def _input_messages(
        self, message: str, session_id: str, userid: str
    ) -> list[Any]:
        """兼容旧调用：走编排器，默认按 ReAct 竖线组装（不重复 embed system）。"""
        from app.agent.orchestrator import build_messages

        turn, history = self.plan_turn(message, session_id, userid)
        return build_messages(turn, history, message, embed_system=not turn.use_react)

    def _persist(
        self,
        *,
        userid: str,
        session_id: str,
        turn_id: str,
        question: str,
        answer: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        latency_ms: int,
        thinking: list[str] | None = None,
        actions: list[str] | None = None,
        segments: list[dict[str, Any]] | None = None,
        options: list[dict[str, Any]] | None = None,
    ) -> None:
        """一轮落库：同一 turn_id 写 user + assistant 两行。"""
        try:
            chat_db.save_turn(
                ChatTurnRecord(
                    userid=userid,
                    session_id=session_id,
                    turn_id=turn_id,
                    question=question,
                    answer=answer,
                    model=settings.llm_model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    latency_ms=latency_ms,
                    meta={
                        "base_url": settings.llm_base_url,
                        "agent": "create_agent",
                        # segments=ReAct 交替：thinking / actions / thinking / …
                        "segments": segments or [],
                        # 兼容旧前端：扁平汇总
                        "thinking": thinking or [],
                        "actions": actions or [],
                        # 订单卡片：历史回放要用（不只活在 SSE）
                        "options": options or [],
                    },
                )
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("persist failed: %s", exc)

    def _mock_messages(
        self, message: str, session_id: str, userid: str
    ) -> list[Any]:
        """Mock / 无图路径：需要自己带上 SystemMessage。

        与 _input_messages 的差别：
          create_agent 图会自动塞主 system_prompt；
          Mock 路径没有图，所以这里手动把 SYSTEM_PROMPT 放第一条。
        百炼召回逻辑与正式路径相同（同样走 build_retrieval_hints）。
        """
        from app.agent.context_inject import build_retrieval_hints
        from app.agent.query_pipeline import prepare_query
        from app.agent.skill_router import LABEL_CHITCHAT, route_skills
        from app.agent.task_planner import build_task_plan
        from app.core.config import settings as cfg

        history = self._load_history(session_id, userid)
        prepared = prepare_query(
            message,
            history_snippets=self._history_snippets_for_rewrite(history),
        )
        route_text = (
            prepared.contextualized
            or prepared.cleaned
            or prepared.original
            or message
        )
        msgs: list[Any] = [SystemMessage(content=SYSTEM_PROMPT), *history]
        skip_kb = False
        if cfg.skill_router_enabled:
            route = build_task_plan(route_text, route_skills(route_text))
            msgs.append(SystemMessage(content=route.system_hint()))
            skip_kb = bool(
                route.primary == LABEL_CHITCHAT
                and "knowledge" not in route.labels
                and "mixed" not in route.labels
            )
        for hint in build_retrieval_hints(
            userid=userid,
            message=route_text,
            retrieval_query=prepared.retrieval_query,
            skip_kb=skip_kb,
        ):
            msgs.append(SystemMessage(content=hint))
        msgs.append(HumanMessage(content=message))
        return msgs

    def ask(
        self,
        message: str,
        session_id: str | None = None,
        *,
        userid: str,
    ) -> tuple[str, str, dict[str, int]]:
        """同步问答：外层硬路由分竖线；仅工具/混合竖线跑 ReAct。"""
        from app.agent.orchestrator import build_messages, filter_tools

        sid = ensure_session_id(session_id, userid)
        turn_id = uuid.uuid4().hex
        started = time.time()
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0
        cfg = _run_config()

        turn, history = self.plan_turn(message, sid, userid)
        path_tools = filter_tools(self.tools, turn.allowed_tool_names)
        use_react = (
            turn.use_react
            and not isinstance(self.llm, MockLLM)
            and bool(path_tools)
        )

        # 按竖线执行（对标架构图四条 lane）
        from app.agent import arch_trace

        arch_trace.exec_banner(
            turn.path,
            detail=f"use_react={use_react} use_dag={turn.use_dag} tools={sorted(turn.allowed_tool_names)}",
        )
        if turn.use_dag and use_react:
            import asyncio as _asyncio

            from app.agent.dag_executor import execute_mixed_sync

            def _run_react(msgs: list[Any], aug_system: str) -> str:
                """DAG 内跑工具：必须 ainvoke。

                productPurchase 等是 async StructuredTool；sync invoke 会报
                「does not support sync invocation」。
                """
                graph = self.build_path_graph(
                    tools=path_tools, system_prompt=aug_system
                )

                async def _ainv() -> Any:
                    return await graph.ainvoke({"messages": msgs}, config=cfg)

                result = _asyncio.run(_ainv())
                return _last_ai_text(result.get("messages") or [])

            arch_trace.step("EXEC", "混合竖线 → DAG 执行器（知识→工具→融合）")
            dag = execute_mixed_sync(
                llm=self.llm,
                message=message,
                route=turn.route,
                hints=turn.hints,
                history=history,
                system_prompt=turn.system_prompt,
                run_react=_run_react,
            )
            if dag.answer:
                answer = dag.answer
                arch_trace.step(
                    "EXEC",
                    "DAG 完成",
                    fused=dag.fused,
                    answer_len=len(answer),
                )
                prompt_tokens = estimate_messages_tokens(
                    [HumanMessage(content=message)]
                )
                completion_tokens = estimate_tokens(answer)
                total_tokens = prompt_tokens + completion_tokens
            else:
                arch_trace.step("EXEC", "DAG 无产物 → 回退单次 ReAct")
                graph = self.build_path_graph(
                    tools=path_tools, system_prompt=turn.system_prompt
                )
                input_msgs = build_messages(
                    turn, history, message, embed_system=False
                )
                result = graph.invoke({"messages": input_msgs}, config=cfg)
                out_msgs = result.get("messages") or []
                answer = _last_ai_text(out_msgs)
                prompt_tokens = estimate_messages_tokens(input_msgs)
                completion_tokens = estimate_tokens(answer)
                total_tokens = prompt_tokens + completion_tokens
        elif use_react:
            arch_trace.step(
                "EXEC",
                "工具竖线 → ReAct",
                tools=[getattr(t, "name", "?") for t in path_tools],
            )
            graph = self.build_path_graph(
                tools=path_tools, system_prompt=turn.system_prompt
            )
            input_msgs = build_messages(
                turn, history, message, embed_system=False
            )
            result = graph.invoke({"messages": input_msgs}, config=cfg)
            out_msgs = result.get("messages") or []
            answer = _last_ai_text(out_msgs)
            for m in reversed(out_msgs):
                if isinstance(m, AIMessage):
                    p, c, t = _usage_from_response(m)
                    if t:
                        prompt_tokens, completion_tokens, total_tokens = p, c, t
                        break
            if total_tokens == 0:
                prompt_tokens = estimate_messages_tokens(input_msgs)
                completion_tokens = estimate_tokens(answer)
                total_tokens = prompt_tokens + completion_tokens
        else:
            arch_trace.step(
                "EXEC",
                f"【{arch_trace.path_cn(turn.path)}】竖线 → 直连 LLM（无 ReAct）",
            )
            assembled = build_messages(turn, history, message, embed_system=True)
            result = self.llm.invoke(assembled, config=cfg)
            answer = getattr(result, "content", str(result))
            prompt_tokens, completion_tokens, total_tokens = _usage_from_response(result)
            if total_tokens == 0:
                prompt_tokens = estimate_messages_tokens(assembled)
                completion_tokens = estimate_tokens(answer)
                total_tokens = prompt_tokens + completion_tokens

        latency_ms = int((time.time() - started) * 1000)
        arch_trace.done_banner(
            turn.path, latency_ms=latency_ms, answer_len=len(answer or "")
        )
        self._persist(
            userid=userid,
            session_id=sid,
            turn_id=turn_id,
            question=message,
            answer=answer,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
        )
        # 落库后异步沉淀记忆：线程池 fire-and-forget，不挡返回
        from app.agent.context_inject import schedule_persist_memory

        schedule_persist_memory(userid=userid, question=message, answer=answer)
        return answer, sid, {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
        }

    def ask_stream(
        self,
        message: str,
        session_id: str | None = None,
        *,
        userid: str,
    ) -> Iterator[str]:
        """同步流式兜底（非主路径）。有 ReAct 图时退化为 ask 后整段 yield。"""
        sid = ensure_session_id(session_id, userid)
        if self._graph is None:
            messages = self._mock_messages(message, sid, userid)
            for chunk in self.llm.stream(messages, config=_run_config()):
                text = getattr(chunk, "content", None) or ""
                if text:
                    yield text
            return
        answer, _, _ = self.ask(message, sid, userid=userid)
        yield answer


# 进程内单例：避免每次请求重新拉 MCP 工具、重建图
_agent: DawnAgent | None = None


def get_agent() -> DawnAgent:
    """懒加载 Agent。

    启动时 limbs 可能还没起来 → 首次对话会再试一次 MCP 热加载并 rebuild_graph。
    """
    global _agent
    if _agent is None:
        _agent = DawnAgent()
    elif not any(n.startswith("mcp_") for n in _agent._tool_map):
        try:
            mcp_tools = load_mcp_tools()
            if mcp_tools:
                _agent.tools.extend(mcp_tools)
                _agent.rebuild_graph()
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP hot-load failed: %s", exc)
    return _agent


async def astream_chat(
    message: str,
    session_id: str | None = None,
    *,
    userid: str,
    client_event: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """流式问答主入口 —— 只产出「事件 dict」，不碰 HTTP。

    参数：
      message       用户本轮输入
      session_id    可空；空则新建。续聊时前端带上
      userid        用户 ID（UUID）；历史与记忆均按此隔离
      client_event  可选；商品/支付卡点击旁路（不经 ReAct 猜 action）

    返回：AsyncIterator ≈ Java 的流式 Iterator / Flux，每来一个 dict 就推一帧 SSE
    """
    import asyncio

    from app.agent.product_skill import (
        consume_product_options_for_emit,
        try_handle_product_client_event,
    )
    from app.agent.skills import (
        ensure_refund_options_after_turn,
        set_current_session_id,
        try_handle_refund_client_event,
    )
    from app.agent.trace import begin_nested_trace, drain_nested_events, end_nested_trace
    from app.agent.workplace_skill import (
        consume_workplace_options_for_emit,
        try_handle_workplace_client_event,
    )

    # ========== ① 开场准备（进 ReAct 之前）==========
    # agent ≈ 进程内单例 Service（里面挂着 LLM + 工具图）
    agent = get_agent()
    # 没有 session 就新建；有则校验归属后沿用（≈ ThreadLocal 会话号）
    sid = ensure_session_id(session_id, userid)
    # 全局挂上本轮 session：refund 在别的线程里跑时靠它读 pending，
    # 不要信模型自己编的 session_id 参数
    set_current_session_id(sid)
    turn_id = uuid.uuid4().hex  # 本轮唯一 ID，落库 user+assistant 两行共用
    started = time.time()
    cfg = _run_config()  # 图运行配置：最多 25 步 + IO 日志回调
    # 打开「嵌套轨迹」队列：refund 父/子 agent 往里写，本方法往外读
    # token 要在 finally 里 reset，否则脏到下一个 HTTP 请求
    nested_token = begin_nested_trace()

    # 第一帧：告诉前端「用这个 session 续聊」
    yield {"type": "session", "session_id": sid, "turn_id": turn_id}
    # 诚实进度：首包 thinking 前的空白期，让前端立刻画出阶段文案
    yield {
        "type": "status",
        "phase": "preparing",
        "message": "正在准备上下文…",
    }
    await asyncio.sleep(0)

    # ---------- 本轮内存状态（方法结束就丢，持久化靠后面 _persist）----------
    parts: list[str] = []  # 用户可见正文的碎 token，最后 "".join → answer
    # segments：给前端画「Thought / 工具 / Thought / …」交替时间线
    #   例：[{kind:thinking, content:"…"}, {kind:actions, items:["调用 refund", …]}, …]
    #   seg 下标 = 前端第几个框
    segments: list[dict[str, Any]] = []
    current_kind: str | None = None  # 当前正在往哪类框里追加
    # 流式时同一个 tool_call 会拆成多个 chunk，用 id:name 去重，避免刷屏
    seen_tool_calls: set[str] = set()
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    input_msgs: list[Any] = []  # 喂给图的消息列表（历史+本轮），收尾兜底还要用

    def _ensure_seg(kind: str) -> int:
        """保证有一个 kind 框可写；从 thinking 切到 actions（或反过来）就新开一段。

        为什么要分段：工具跑完后模型又会想一轮，前端要新开一个 Thought，
        不能和工具前的思考糊在同一个框里。返回值 = seg，前端按它分框。
        """
        nonlocal current_kind
        if current_kind != kind:
            if kind == "thinking":
                segments.append({"kind": "thinking", "content": ""})
                # 新思考轮次：清空去重集合，允许再次展示同名工具
                seen_tool_calls.clear()
            else:
                segments.append({"kind": "actions", "items": []})
            current_kind = kind
        return len(segments) - 1

    def _emit_thinking(delta: str):
        """把一小段思考写入 segments，并返回可直接 yield 的事件 dict。

        返回 None 表示没内容，调用方不要 yield。
        """
        text = delta or ""
        if not text:
            return None
        idx = _ensure_seg("thinking")
        segments[idx]["content"] += text
        return {"type": "thinking", "content": text, "seg": idx}

    def _emit_action(line: str):
        """把一行工具轨迹写入当前 actions 段（同段相同文案只留一次）。"""
        text_line = (line or "").strip()
        if not text_line:
            return None
        idx = _ensure_seg("actions")
        items: list[str] = segments[idx]["items"]
        if text_line in items:
            return None
        items.append(text_line)
        return {"type": "action", "content": text_line, "seg": idx}

    async def _flush_nested():
        """把 trace 队列里积压的「嵌套 agent 步骤」全部推出去。

        类比：refund 在子线程干活时往 BlockingQueue 塞日志；
        这里是主协程 poll 队列，转成 thinking/action 事件。
        await asyncio.sleep(0) ≈ Thread.yield()，避免连续 yield 占死事件循环。
        """
        for kind, payload in drain_nested_events():
            if kind == "thinking":
                evt = _emit_thinking(payload)
            else:
                evt = _emit_action(payload)
            if evt:
                yield evt
                await asyncio.sleep(0)

    try:
        # ========== ①b 卡片点击旁路（跳过 ReAct）==========
        bypass = try_handle_product_client_event(sid, message, client_event)
        if not bypass:
            bypass = try_handle_workplace_client_event(sid, message, client_event)
        if not bypass:
            bypass = try_handle_refund_client_event(sid, message, client_event)
        if bypass:
            answer = str(bypass.get("answer") or "")
            options = list(bypass.get("options") or [])
            action_line = str(bypass.get("action_line") or "卡片旁路")
            if "报修" in action_line:
                status_msg = "正在处理报修…"
            elif "退款" in action_line:
                status_msg = "正在处理退款…"
            else:
                status_msg = "正在处理选购…"
            yield {
                "type": "status",
                "phase": "generating",
                "message": status_msg,
            }
            await asyncio.sleep(0)
            evt = _emit_action(action_line)
            if evt:
                yield evt
                await asyncio.sleep(0)
            if answer:
                parts.append(answer)
                yield {"type": "token", "content": answer}
                await asyncio.sleep(0)
            latency_ms = int((time.time() - started) * 1000)
            agent._persist(
                userid=userid,
                session_id=sid,
                turn_id=turn_id,
                question=message,
                answer=answer,
                prompt_tokens=0,
                completion_tokens=0,
                total_tokens=0,
                latency_ms=latency_ms,
                thinking=[],
                actions=[action_line],
                segments=segments,
                options=options,
            )
            from app.agent.context_inject import schedule_persist_memory

            schedule_persist_memory(userid=userid, question=message, answer=answer)
            if options:
                yield {"type": "options", "options": options}
            yield {
                "type": "done",
                "session_id": sid,
                "turn_id": turn_id,
                "usage": {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                },
                "model": settings.llm_model,
                "latency_ms": latency_ms,
            }
            return

        # ========== ② 外层编排分竖线 + 跑对应执行器 ==========
        # ReAct 只在 tool/mixed 竖线内部；闲聊/知识直连 LLM。
        from app.agent.orchestrator import build_messages, filter_tools

        yield {
            "type": "status",
            "phase": "retrieving",
            "message": "正在路由与检索…",
        }
        await asyncio.sleep(0)

        turn, history = await asyncio.to_thread(
            agent.plan_turn, message, sid, userid
        )
        from app.agent import arch_trace

        lane_cn = arch_trace.path_cn(turn.path)
        arch_trace.exec_banner(
            turn.path,
            detail=arch_trace.path_exec_desc(turn.path),
        )
        # 前端也能看见「本轮是哪条竖线」
        yield {
            "type": "status",
            "phase": "routed",
            "path": turn.path,
            "message": f"本轮竖线【{lane_cn}】：{arch_trace.path_exec_desc(turn.path)}",
        }
        await asyncio.sleep(0)

        use_react = bool(
            turn.use_react
            and not isinstance(agent.llm, MockLLM)
            and turn.allowed_tool_names
        )
        path_tools = filter_tools(agent.tools, turn.allowed_tool_names) if use_react else []
        if use_react and not path_tools:
            use_react = False

        # 流式路径：混合竖线也走 ReAct.astream（保留思考/工具轨迹）。
        # 同步 DAG（execute_mixed_sync）只给 ask() 用；在这里跑会：
        # 1) 吞掉 thinking/tool SSE；2) graph.invoke 调异步工具报
        #   「StructuredTool does not support sync invocation」。
        path_graph = None
        if use_react:
            path_graph = agent.build_path_graph(
                tools=path_tools, system_prompt=turn.system_prompt
            )
            if turn.use_dag:
                arch_trace.step(
                    "EXEC",
                    "混合竖线流式执行：任务计划已注入 System，走 ReAct.astream（可见思考/工具）",
                )
        input_msgs = build_messages(
            turn, history, message, embed_system=not use_react
        )
        yield {
            "type": "status",
            "phase": "generating",
            "path": turn.path,
            "message": f"【{lane_cn}】正在执行…",
        }
        await asyncio.sleep(0)
        if turn.path == "chitchat":
            arch_trace.step("EXEC", "闲聊竖线 → 直连 LLM，跳过知识库与工具")
        elif turn.path == "knowledge":
            arch_trace.step("EXEC", "知识竖线 → 直连 LLM 生成回答")
        elif use_react:
            arch_trace.step(
                "EXEC",
                "工具/混合竖线 → 流式 ReAct",
                tools=[getattr(t, "name", "?") for t in path_tools],
            )

        if not use_react or path_graph is None:
            # —— 竖线：闲聊 / 知识 / Mock —— 直连 LLM，无工具循环
            async for chunk in agent.llm.astream(input_msgs, config=cfg):
                reason = _chunk_reasoning(chunk)
                evt = _emit_thinking(reason) if reason else None
                if evt:
                    yield evt
                    await asyncio.sleep(0)
                text = _chunk_text(chunk)
                if text:
                    parts.append(text)
                    yield {"type": "token", "content": text}
                    await asyncio.sleep(0)
                p, c, t = _usage_from_response(chunk)
                if t:
                    prompt_tokens, completion_tokens, total_tokens = p, c, t
        else:
            # —— 竖线：工具 / 混合 —— 仅本竖线工具集上的 ReAct ——
            #
            # 难点：refund 内部用 asyncio.to_thread 同步 invoke 父/子 agent。
            # 若写成「async for chunk in graph」死等下一包，那整段工具执行期间
            # 事件循环转不动，嵌套步骤要等 refund 全部结束后才一次性喷出来。
            #
            # 所以改成「手写轮询」：
            #   ① 先 create_task(下一包 graph 消息)
            #   ② 最多等 50ms；超时 → 去刷嵌套队列 → 再等
            #   ③ 等到了 → 处理这一包（思考/调工具/工具返回/正文）→ 再挂下一包
            agen = path_graph.astream(
                {"messages": input_msgs},
                stream_mode="messages",
                config=cfg,
            ).__aiter__()
            # 预先挂起「取下一包」；后面用 wait(timeout) 非阻塞地看它好了没
            next_item: asyncio.Task | None = asyncio.create_task(anext(agen))
            while next_item is not None:
                # --- 轮询节拍：先吐嵌套，再瞅一眼 graph ---
                async for nested_evt in _flush_nested():
                    yield nested_evt
                # 最多堵 50ms 等 graph；没好就 continue，下一圈继续刷嵌套
                done, _ = await asyncio.wait({next_item}, timeout=0.05)
                if not done:
                    continue  # graph 还在想/工具还在跑 → 回去刷队列

                # --- graph 来了一包 ---
                try:
                    item = next_item.result()
                except StopAsyncIteration:
                    # 流结束（≈ Iterator 没了）
                    next_item = None
                    break
                # 立刻再挂「再下一包」，与下面处理并行准备
                next_item = asyncio.create_task(anext(agen))
                # stream_mode=messages 时 item 可能是 (message, metadata) 元组
                chunk = item[0] if isinstance(item, tuple) else item

                # --- 拆包 (1)：外层模型「心里话」→ Thought ---
                # 百炼等模型把思考放在 reasoning_content，不是 content
                reason = _chunk_reasoning(chunk)
                if reason:
                    evt = _emit_thinking(reason)
                    if evt:
                        yield evt
                        await asyncio.sleep(0)

                # --- 拆包 (2)：外层要调技能了（如 refund）→ action「调用工具」---
                # tool_calls = 完整调用；tool_call_chunks = 流式半包；两种都扫
                tool_calls = getattr(chunk, "tool_calls", None) or []
                tool_call_chunks = getattr(chunk, "tool_call_chunks", None) or []
                for tc in list(tool_calls) + list(tool_call_chunks):
                    # LangChain 有时给 dict，有时给对象，所以两套取值
                    if isinstance(tc, dict):
                        name = str(tc.get("name") or "").strip()
                        args = tc.get("args") or tc.get("arguments")
                        tc_id = str(tc.get("id") or tc.get("index") or name)
                    else:
                        name = str(getattr(tc, "name", "") or "").strip()
                        args = getattr(tc, "args", None)
                        tc_id = str(
                            getattr(tc, "id", None) or getattr(tc, "index", None) or name
                        )
                    if not name:
                        continue
                    dedupe_key = f"{tc_id}:{name}"
                    if dedupe_key in seen_tool_calls:
                        continue  # 同一调用的后续半包，跳过
                    seen_tool_calls.add(dedupe_key)
                    # 参数预览截短，避免 action 一行太长
                    detail = ""
                    if isinstance(args, dict) and args:
                        detail = " · " + ", ".join(
                            f"{k}={str(v)[:40]}" for k, v in list(args.items())[:3]
                        )
                    evt = _emit_action(f"调用工具 {name}{detail}")
                    if evt:
                        yield evt
                        await asyncio.sleep(0)

                # 外层刚发起 refund 后，线程里父/子步骤会很快进队列 → 再刷
                async for nested_evt in _flush_nested():
                    yield nested_evt

                # --- 拆包 (2b)：外层工具结果回来了 → action「工具返回」---
                # ToolMessage ≈ 下游 RPC 的 response，content 是工具返回字符串
                msg_type = getattr(chunk, "type", "") or chunk.__class__.__name__
                if (
                    msg_type in {"tool", "ToolMessage"}
                    or chunk.__class__.__name__ == "ToolMessage"
                ):
                    tname = str(getattr(chunk, "name", "") or "tool")
                    preview = _chunk_text(chunk).replace("\n", " ").strip()
                    if len(preview) > 120:
                        preview = preview[:120] + "…"
                    evt = _emit_action(
                        f"工具 {tname} 返回" + (f"：{preview}" if preview else "")
                    )
                    if evt:
                        yield evt
                        await asyncio.sleep(0)

                # --- 拆包 (3)：对用户说的话 → token ---
                # 只有「纯 AI 正文、且本包没夹带 tool_calls」才算回复。
                # 模型一边想调工具一边带的 content 不要当最终答案。
                text = _chunk_text(chunk)
                if text and isinstance(chunk, (AIMessage, AIMessageChunk)):
                    if not (tool_calls or tool_call_chunks):
                        parts.append(text)
                        yield {"type": "token", "content": text}
                        await asyncio.sleep(0)
                # 用量：有就更新（往往最后一包才带）
                p, c, t = _usage_from_response(chunk)
                if t:
                    prompt_tokens, completion_tokens, total_tokens = p, c, t

            # while 结束：再 drain 一次，防止最后几条嵌套日志留在队列里
            async for nested_evt in _flush_nested():
                yield nested_evt

        # ========== ③ 收尾：正文 / 卡片 / 落库 / done ==========
        answer = "".join(parts)
        if not answer and agent._graph is not None:
            # 流式偶发空正文：阻塞再跑一整遍图，至少给用户一句话
            result = agent._graph.invoke({"messages": input_msgs}, config=cfg)
            answer = _last_ai_text(result.get("messages") or [])
            if answer:
                yield {"type": "token", "content": answer}

        if total_tokens == 0:
            # 模型没回 usage 时本地估一个，方便计费展示和落库
            prompt_tokens = estimate_messages_tokens(
                input_msgs or [HumanMessage(content=message)]
            )
            completion_tokens = estimate_tokens(answer)
            total_tokens = prompt_tokens + completion_tokens

        latency_ms = int((time.time() - started) * 1000)
        from app.agent import arch_trace as _arch

        _arch.done_banner(
            getattr(turn, "path", "?") if "turn" in locals() else "?",
            latency_ms=latency_ms,
            answer_len=len(answer or ""),
        )
        # 从 segments 抽出扁平列表，兼容旧前端 / meta 字段
        thinking_store = [
            s["content"]
            for s in segments
            if s.get("kind") == "thinking" and s.get("content")
        ]
        action_parts = [
            item
            for s in segments
            if s.get("kind") == "actions"
            for item in (s.get("items") or [])
        ]
        # 卡片优先级：本轮商品/工位 emit > 退款 emit；避免退款兜底「卡片」误伤商品卡
        product_called = any(
            "productpurchase" in (a or "").lower().replace("_", "")
            or "product_purchase" in (a or "").lower()
            for a in action_parts
        )
        workplace_called = any(
            "workplacerepair" in (a or "").lower().replace("_", "")
            or "workplace_repair" in (a or "").lower()
            for a in action_parts
        )
        options = consume_product_options_for_emit(sid)
        if not options:
            options = consume_workplace_options_for_emit(sid)
        refund_called = any("refund" in (a or "").lower() for a in action_parts)
        if not options:
            options = ensure_refund_options_after_turn(
                sid,
                user_text=message,
                answer=answer,
                refund_tool_called=refund_called,
                suppress=product_called or workplace_called,
            )
        elif product_called or workplace_called:
            # 本轮已走售卖/报修：清掉误触的退款待确认，避免下一轮再被 hint 拉回去
            from app.agent.skills import clear_pending_refund

            clear_pending_refund(sid)
        # 同一 turn_id 写 user + assistant 两行；options/segments 进 meta 供历史回放
        agent._persist(
            userid=userid,
            session_id=sid,
            turn_id=turn_id,
            question=message,
            answer=answer,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
            thinking=thinking_store,
            actions=action_parts,
            segments=segments,
            options=options,
        )
        # SSE：落库后异步写记忆，立刻继续发 options / done
        from app.agent.context_inject import schedule_persist_memory

        schedule_persist_memory(userid=userid, question=message, answer=answer)
        if options:
            yield {"type": "options", "options": options}
        # 最后一帧：前端关 loading、刷会话列表
        yield {
            "type": "done",
            "session_id": sid,
            "turn_id": turn_id,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            "model": settings.llm_model,
            "latency_ms": latency_ms,
        }
    finally:
        # 成功、异常都要卸掉嵌套上下文（≈ 清 ThreadLocal），避免串到下一请求
        end_nested_trace(nested_token)
