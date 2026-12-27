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

from app.agent.callbacks import AnimaIOCallback
from app.core.config import settings
from app.db import mysql as chat_db
from app.db.mysql import ChatTurnRecord
from app.mcp.client import load_mcp_tools
from app.tools.http_tools import HTTP_TOOLS

logger = logging.getLogger("brain.agent")

# 角色设定：create_agent 的 system_prompt 会自动插到消息列表最前
# （ReAct 路径不必再手动塞 SystemMessage；Mock 直连路径仍手动塞）
# 默认全量图兜底提示（请求主路径已改用 orchestrator 分竖线 prompt）
SYSTEM_PROMPT = """你是 Anima 大脑（brain）助手。默认简洁中文。
工具缺参先澄清；禁止编造工具未返回的事实。
一次只推进一个状态机技能（退款/报修/买卡/打车）。
对用户可见回复使用 Markdown（标题、列表、加粗、代码块等），便于前端排版；短答复可不用。
"""

# 模型↔工具最多来回多少步，防止死循环（LangGraph recursion_limit）
REACT_RECURSION_LIMIT = 25


def _run_config() -> dict[str, Any]:
    """每次 invoke/astream 带上的运行配置：步数上限 + IO 回调。"""
    return {
        "recursion_limit": REACT_RECURSION_LIMIT,
        "callbacks": [AnimaIOCallback()],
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

    if getattr(oai_base, "_anima_reasoning_patched", False):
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
    oai_base._anima_reasoning_patched = True  # type: ignore[attr-defined]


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
      4. workplaceRepair / productPurchase / tripAppeal / rideHail — 状态机（MCP 内部用）
      5. build_md_skill_tools — 文档型激活工具（workplace_repair / product_purchase / trip_appeal / ride_hail）

    文档型「加载 vs 使用」成对出现：
      加载：下划线 *_repair / product_purchase / ride_hail（md）→ 返回 SKILL.md
      使用：驼峰 workplaceRepair / productPurchase / rideHail → action 推进 + 打 MCP

    真正执行在对话中：LangGraph 见 tool_calls → StructuredTool.invoke。
    """
    from app.agent.md_skills import build_md_skill_tools
    from app.agent.product_skill import product_purchase
    from app.agent.ride_skill import ride_hail
    from app.agent.skills import INTERNAL_MCP_TOOLS, SKILL_TOOLS
    from app.agent.trip_appeal_skill import trip_appeal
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
    tools.append(trip_appeal)
    tools.append(ride_hail)  # 打车状态机；原子 MCP 已在 INTERNAL_MCP_TOOLS 隐藏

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


class AnimaAgent:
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

    def plan_turn(
        self,
        message: str,
        session_id: str,
        userid: str,
        on_progress=None,
    ):
        """外层编排：清洗/路由/分竖线；ReAct 仅工具竖线使用。"""
        from app.agent.orchestrator import plan_turn

        history = self._load_history(session_id, userid)
        return plan_turn(
            message=message,
            session_id=session_id,
            userid=userid,
            history=history,
            history_snippets=self._history_snippets_for_rewrite(history),
            on_progress=on_progress,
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
        from app.agent.skills import set_current_session_id
        from app.agent.trip_appeal_skill import set_current_turn_id, set_current_userid

        set_current_session_id(sid)
        set_current_userid(userid)
        from app.agent.ride_skill import set_current_ride_user_text

        set_current_ride_user_text(message)  # 打车抽槽用气泡原话，不用改写句
        turn_id = uuid.uuid4().hex
        set_current_turn_id(turn_id)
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

        exec_message = (
            (turn.prepared.contextualized or "").strip()
            or (turn.prepared.cleaned or "").strip()
            or message
        )
        logger.info(
            "[执行] 进入%s竖线 | 带工具循环=%s | 混合DAG=%s | 可用工具=%s | 喂模型=%r",
            arch_trace.path_cn(turn.path),
            use_react,
            turn.use_dag,
            sorted(turn.allowed_tool_names),
            (exec_message or "")[:60],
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

            logger.info("[执行] 混合竖线：知识→工具→融合")
            dag = execute_mixed_sync(
                llm=self.llm,
                message=exec_message,
                route=turn.route,
                hints=turn.hints,
                history=history,
                system_prompt=turn.system_prompt,
                run_react=_run_react,
            )
            if dag.answer:
                answer = dag.answer
                logger.info(
                    "[执行] 混合竖线完成 | 已融合=%s | 答长=%s",
                    dag.fused,
                    len(answer),
                )
                prompt_tokens = estimate_messages_tokens(
                    [HumanMessage(content=exec_message)]
                )
                completion_tokens = estimate_tokens(answer)
                total_tokens = prompt_tokens + completion_tokens
            else:
                logger.info("[执行] 混合竖线无结果，改走单次工具循环")
                graph = self.build_path_graph(
                    tools=path_tools, system_prompt=turn.system_prompt
                )
                input_msgs = build_messages(
                    turn, history, exec_message, embed_system=False
                )
                result = graph.invoke({"messages": input_msgs}, config=cfg)
                out_msgs = result.get("messages") or []
                answer = _last_ai_text(out_msgs)
                prompt_tokens = estimate_messages_tokens(input_msgs)
                completion_tokens = estimate_tokens(answer)
                total_tokens = prompt_tokens + completion_tokens
        elif use_react:
            logger.info(
                "[执行] 工具竖线：带工具循环 | 工具=%s",
                [getattr(t, "name", "?") for t in path_tools],
            )
            graph = self.build_path_graph(
                tools=path_tools, system_prompt=turn.system_prompt
            )
            input_msgs = build_messages(
                turn, history, exec_message, embed_system=False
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
            logger.info(
                "[执行] %s竖线：直连模型（不调工具）",
                arch_trace.path_cn(turn.path),
            )
            assembled = build_messages(
                turn, history, exec_message, embed_system=True
            )
            result = self.llm.invoke(assembled, config=cfg)
            answer = getattr(result, "content", str(result))
            prompt_tokens, completion_tokens, total_tokens = _usage_from_response(result)
            if total_tokens == 0:
                prompt_tokens = estimate_messages_tokens(assembled)
                completion_tokens = estimate_tokens(answer)
                total_tokens = prompt_tokens + completion_tokens

        latency_ms = int((time.time() - started) * 1000)
        logger.info(
            "[执行] 本轮结束 | 竖线=%s | 耗时=%sms | 答长=%s",
            arch_trace.path_cn(turn.path),
            latency_ms,
            len(answer or ""),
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
_agent: AnimaAgent | None = None


def get_agent() -> AnimaAgent:
    """懒加载 Agent。

    启动时 limbs 可能还没起来 → 首次对话会再试一次 MCP 热加载并 rebuild_graph。
    """
    global _agent
    if _agent is None:
        _agent = AnimaAgent()
    elif not any(n.startswith("mcp_") for n in _agent._tool_map):
        try:
            mcp_tools = load_mcp_tools()
            if mcp_tools:
                _agent.tools.extend(mcp_tools)
                _agent.rebuild_graph()
        except Exception as exc:  # noqa: BLE001
            logger.warning("MCP hot-load failed: %s", exc)
    return _agent


def _resolve_card_bypass(
    sid: str,
    message: str,
    client_event: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """看这次请求是不是「用户点了某张卡」。

    有 client_event 且某个技能认领 → 返回旁路结果（answer/options/action_line）；
    没有 / 都不认 → 返回 None，后面照常走路由和大模型。

    client_event.kind（前端点卡时带上，枚举固定）：
      product  点商品卡 → 需 skuId；售卖阶段 select_sku
      pay      点支付卡 → 需 orderId；售卖阶段 confirm_pay
      seat     点工位卡 → orderId 填工位号（如 T3-12-08）
      asset    点设备卡 → orderId 填资产号（如 AST-D01）
      order    点退款订单卡 → 需 orderId；确认最近一笔或列表选单
      ride_poi / ride_vehicle / ride_confirm / ride_cancel  打车点卡

    认领顺序固定：打车点卡/短回复 → 商品/支付 → 报修(seat/asset) → 退款(order)。
    打车放最前：流程进行中用户补地点或说「取消订单」，不要再进退款旁路。
    """
    from app.agent.product_skill import (
        try_handle_product_client_event,
        try_handle_product_text_select,
    )
    from app.agent.ride_skill import try_handle_ride_client_event, try_handle_ride_text
    from app.agent.skills import try_handle_refund_client_event
    from app.agent.workplace_skill import try_handle_workplace_client_event

    # 打车点卡：poiId / vehicleType 走结构化字段，不让模型猜选了哪家万达
    bypass = try_handle_ride_client_event(sid, message, client_event)
    if bypass:
        logger.info("[打车] 点卡旁路命中 | sid=%s | action=%s", sid, bypass.get("action_line"))
        return bypass
    # 无点卡：打车追问中的短回复（补起点、确认叫车、查司机）也旁路
    bypass = try_handle_ride_text(sid, message)
    if bypass:
        logger.info("[打车] 文本旁路命中 | sid=%s | action=%s", sid, bypass.get("action_line"))
        return bypass
    bypass = try_handle_product_client_event(sid, message, client_event)
    if bypass:
        return bypass
    # 无 client_event：用本轮商品目录解析用户话，能唯一命中 sku 再旁路（不枚举口语句式）
    bypass = try_handle_product_text_select(sid, message)
    if bypass:
        return bypass
    bypass = try_handle_workplace_client_event(sid, message, client_event)
    if bypass:
        return bypass
    return try_handle_refund_client_event(sid, message, client_event)


async def _stream_card_bypass_turn(
    *,
    agent: AnimaAgent,
    sid: str,
    turn_id: str,
    userid: str,
    message: str,
    bypass: dict[str, Any],
    started: float,
) -> AsyncIterator[dict[str, Any]]:
    """点卡成功后的固定收尾（不再问大模型）。

    顺序：提示进度 → 记一笔动作 → 把答复发下去 → 写库 → 若有新卡片再推 → done。
    """
    import asyncio

    from app.agent.context_inject import schedule_persist_memory

    answer = str(bypass.get("answer") or "")
    options = list(bypass.get("options") or [])
    action_line = str(bypass.get("action_line") or "卡片旁路")
    if "打车" in action_line:
        status_msg = "正在处理打车…"
    elif "报修" in action_line:
        status_msg = "正在处理报修…"
    elif "退款" in action_line:
        status_msg = "正在处理退款…"
    else:
        status_msg = "正在处理选购…"

    # 点卡也说明「为什么不走模型」
    think = (
        "【系统处理步骤】\n"
        f"1. 识别到前端卡片操作：{action_line}\n"
        "2. 走卡片旁路状态机直接落结果，不再调用大模型路由/生成。"
        "这样点选确认更快、也避免模型把「是/确认」误判成新意图。\n"
    )
    yield {"type": "thinking", "content": think, "seg": 0}
    await asyncio.sleep(0)
    yield {"type": "status", "phase": "generating", "message": status_msg}
    await asyncio.sleep(0)
    yield {"type": "action", "content": action_line, "seg": 1}
    await asyncio.sleep(0)
    if answer:
        yield {"type": "token", "content": answer}
        await asyncio.sleep(0)

    latency_ms = int((time.time() - started) * 1000)
    segments = [
        {"kind": "thinking", "content": think},
        {"kind": "actions", "items": [action_line]},
    ]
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
        thinking=[think],
        actions=[action_line],
        segments=segments,
        options=options,
    )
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


async def astream_chat(
    message: str,
    session_id: str | None = None,
    *,
    userid: str,
    client_event: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """流式问答应用服务（≈ Spring @Service 方法，返回 Flux<Event>）。

    职责边界：只产出事件 dict，不写 HTTP/SSE 帧；由 chat_stream 做协议适配。

    Java 对照：
      AsyncIterator[dict]  ≈  Flux<ChatEvent> / Iterator<Event>
      AnimaAgent            ≈  进程内单例 Facade（持有 LLM + 工具图）
      session_id           ≈  会话号（空则开新会话；校验归属后复用）
      turn_id              ≈  本轮业务流水号（落库 user/assistant 共用）
      client_event         ≈  前端点卡命令（见 _resolve_card_bypass 的 kind 枚举）

    流水线（顺序固定）：
      1) 准备上下文（session / status）
      2) 点了卡 → 旁路执行并结束本轮；没点卡继续
      3) plan_turn 硬路由分竖线（chitchat|knowledge|tool|mixed）
      4) 闲聊/知识：直连 LLM；工具/混合：ReAct 调工具
      5) 收尾：拼正文、抽卡片、落库、options/done

    事件 type：session | status | thinking | action | token | options | done

    @param message: 用户本轮输入
    @param session_id: 可空；续聊时由前端带回
    @param userid: 用户 UUID；历史与记忆隔离键
    @param client_event: 可选；点卡时带 kind=product|pay|seat|asset|order
    @return: 异步事件流，上层逐条转成 SSE
    """
    import asyncio

    from app.agent.product_skill import consume_product_options_for_emit
    from app.agent.ride_skill import consume_ride_options_for_emit
    from app.agent.skills import (
        ensure_refund_options_after_turn,
        set_current_session_id,
    )
    from app.agent.trace import begin_nested_trace, drain_nested_events, end_nested_trace
    from app.agent.workplace_skill import consume_workplace_options_for_emit

    # ----- Phase 1: 开场准备 -----
    agent = get_agent()  # 拿单例大脑（LLM + 工具图）
    sid = ensure_session_id(session_id, userid)  # 有旧会话且未过期就续上，否则新建
    set_current_session_id(sid)  # 挂到「当前会话」，工具里读 pending 用；别信模型瞎填的 id
    from app.agent.ride_skill import set_current_ride_user_text
    from app.agent.trip_appeal_skill import set_current_turn_id, set_current_userid

    set_current_ride_user_text(message)  # 打车抽槽用气泡原话，避免改写句污染终点

    set_current_userid(userid)
    turn_id = uuid.uuid4().hex  # 本轮流水号，落库问答两行共用
    set_current_turn_id(turn_id)
    started = time.time()
    cfg = _run_config()  # 图怎么跑：最多 25 步 + 打 IO 日志
    nested_token = begin_nested_trace()  # 打开子工具轨迹队列，finally 里必须关掉

    yield {"type": "session", "session_id": sid, "turn_id": turn_id}  # 告诉前端：用这个 session 续聊
    yield {
        "type": "status",
        "phase": "preparing",
        "message": "正在准备上下文…",
    }
    await asyncio.sleep(0)  # 让出事件循环，让上面几帧先推出去

    # 本轮堆状态（方法结束即丢；持久化只走 _persist）
    parts: list[str] = []  # 可见正文碎片 → join 成 answer
    segments: list[dict[str, Any]] = []  # UI 时间线：thinking / actions 交替段
    current_kind: str | None = None
    seen_tool_calls: set[str] = set()  # 流式 tool_call 半包去重
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    input_msgs: list[Any] = []  # 喂给图的消息；收尾空答兜底复用

    def _ensure_seg(kind: str) -> int:
        """切换 thinking↔actions 时新开一段（≈ 前端新开一个框）。返回 seg 下标。"""
        nonlocal current_kind
        if current_kind != kind:
            if kind == "thinking":
                segments.append({"kind": "thinking", "content": ""})
                seen_tool_calls.clear()
            else:
                segments.append({"kind": "actions", "items": []})
            current_kind = kind
        return len(segments) - 1

    def _emit_thinking(delta: str):
        """追加思考增量；空串返回 None（调用方勿 yield）。"""
        text = delta or ""
        if not text:
            return None
        idx = _ensure_seg("thinking")
        segments[idx]["content"] += text
        return {"type": "thinking", "content": text, "seg": idx}

    def _emit_action(line: str):
        """追加一行工具轨迹；同段去重。"""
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
        """排空嵌套轨迹队列（≈ 子线程 BlockingQueue → 主线程转 action）。

        模型 reasoning 不再推前端，只转发工具动作。
        """
        for kind, payload in drain_nested_events():
            if kind == "thinking":
                continue
            evt = _emit_action(payload)
            if evt:
                yield evt
                await asyncio.sleep(0)  # ≈ Thread.yield，让出事件循环

    try:
        # ----- Phase 2: 点卡旁路 -----
        # 看前端有没有带 client_event；有则认领并直接收尾，不再问路/调模型
        if client_event:
            logger.info(
                "[卡片旁路] 收到 client_event | kind=%s | keys=%s | message=%r",
                client_event.get("kind"),
                list(client_event.keys()),
                (message or "")[:40],
            )
        bypass = _resolve_card_bypass(sid, message, client_event)
        if bypass is not None:
            # 固定推：进度 → 动作 → 正文 → 落库 → 卡片? → done
            async for evt in _stream_card_bypass_turn(
                agent=agent,
                sid=sid,
                turn_id=turn_id,
                userid=userid,
                message=message,
                bypass=bypass,
                started=started,
            ):
                yield evt
            return

        # ----- Phase 3: 路由，决定本轮走哪条竖线 -----
        from app.agent.orchestrator import build_messages, filter_tools

        yield {
            "type": "status",
            "phase": "retrieving",
            "message": "正在路由与检索…",
        }
        await asyncio.sleep(0)

        # plan_turn：洗问题 → 判意图 → 检索知识（如需）→ 产出 TurnPlan + 历史消息
        # 放到线程池；关键步骤经队列边做边推 Thought（不再整段一次吐）
        from app.agent import arch_trace
        from app.agent import process_thinking as pt

        progress_q: asyncio.Queue[str] = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def _on_progress(delta: str) -> None:
            loop.call_soon_threadsafe(progress_q.put_nowait, delta)

        plan_task = asyncio.create_task(
            asyncio.to_thread(agent.plan_turn, message, sid, userid, _on_progress)
        )
        while True:
            async for nested_evt in _flush_nested():
                yield nested_evt
            if plan_task.done() and progress_q.empty():
                break
            try:
                delta = await asyncio.wait_for(progress_q.get(), timeout=0.05)
            except asyncio.TimeoutError:
                continue
            evt = _emit_thinking(delta)
            if evt:
                yield evt
                await asyncio.sleep(0)
        async for nested_evt in _flush_nested():
            yield nested_evt
        turn, history = plan_task.result()

        # 有真实终改写时喂改写句；否则用原话（与 Thought「执行输入」一致）
        exec_message = (
            (turn.prepared.contextualized or "").strip()
            or (turn.prepared.cleaned or "").strip()
            or message
        )
        evt = _emit_thinking(pt.exec_input(exec_message, original=message) + "\n")
        if evt:
            yield evt
            await asyncio.sleep(0)

        lane_cn = arch_trace.path_cn(turn.path)  # 竖线英文名 → 中文展示
        exec_desc = arch_trace.path_exec_desc(turn.path)
        logger.info(
            "[执行] 进入%s竖线 | %s | 原话=%r | 喂模型=%r",
            lane_cn,
            exec_desc,
            (message or "")[:40],
            (exec_message or "")[:60],
        )
        yield {
            "type": "status",
            "phase": "routed",
            "path": turn.path,
            "message": f"本轮竖线【{lane_cn}】：{exec_desc}",
        }
        await asyncio.sleep(0)

        # 要不要开工具循环：计划说要 + 不是 MockLLM + 本竖线有允许的工具
        use_react = bool(
            turn.use_react
            and not isinstance(agent.llm, MockLLM)
            and turn.allowed_tool_names
        )
        # 从全量工具里按白名单裁一截（闲聊/知识竖线这里为空）
        path_tools = filter_tools(agent.tools, turn.allowed_tool_names) if use_react else []
        if use_react and not path_tools:
            use_react = False
        tool_names = [getattr(t, "name", "?") for t in path_tools]

        # 步骤 7：工具白名单在执行前才最终确定
        for delta in (
            pt.begin_tools(),
            pt.end_tools(use_react=use_react, tool_names=tool_names),
        ):
            evt = _emit_thinking(delta + "\n")
            if evt:
                yield evt
                await asyncio.sleep(0)

        # 流式场景：混合竖线也走 ReAct，才能一边想一边调工具给前端看；
        # 同步 DAG 只给 ask() 用，这里 invoke 会吞掉流式事件。
        path_graph = None
        if use_react:
            # 按本竖线工具 + system 提示，临时组一张 ReAct 图
            path_graph = agent.build_path_graph(
                tools=path_tools, system_prompt=turn.system_prompt
            )
            if turn.use_dag:
                logger.info("[执行] 混合竖线流式：边想边调工具给前端看")
        # 拼最终喂给模型的消息列表（历史 + 本轮改写句；直连 LLM 时把 system 嵌进去）
        input_msgs = build_messages(
            turn, history, exec_message, embed_system=not use_react
        )
        yield {
            "type": "status",
            "phase": "generating",
            "path": turn.path,
            "message": f"【{lane_cn}】正在执行…",
        }
        await asyncio.sleep(0)
        if turn.path == "chitchat":
            logger.info("[执行] 闲聊竖线：直连模型，不查知识、不调工具")
        elif turn.path == "knowledge":
            logger.info("[执行] 知识竖线：直连模型生成回答")
        elif use_react:
            logger.info(
                "[执行] 工具/混合竖线：带工具循环 | 工具=%s",
                [getattr(t, "name", "?") for t in path_tools],
            )

        # ----- Phase 4a: 闲聊 / 知识 / Mock —— 只跟模型聊天，不调工具 -----
        if not use_react or path_graph is None:
            async for chunk in agent.llm.astream(input_msgs, config=cfg):
                text = _chunk_text(chunk)  # 对用户可见正文；reasoning 丢弃不推前端
                if text:
                    parts.append(text)
                    yield {"type": "token", "content": text}
                    await asyncio.sleep(0)
                p, c, t = _usage_from_response(chunk)  # 厂商回的 token 用量（有则记）
                if t:
                    prompt_tokens, completion_tokens, total_tokens = p, c, t
        else:
            # ----- Phase 4b: 工具 / 混合 —— ReAct 边想边调工具 -----
            # 不能写死 async for：工具内部会堵线程，嵌套轨迹要边等边刷。
            # 做法：挂起「下一包」→ 最多等 50ms → 超时先把子工具日志刷出去。
            agen = path_graph.astream(
                {"messages": input_msgs},
                stream_mode="messages",
                config=cfg,
            ).__aiter__()
            next_item: asyncio.Task | None = asyncio.create_task(anext(agen))
            while next_item is not None:
                # 先把子 agent 塞进队列的思考/动作推给前端
                async for nested_evt in _flush_nested():
                    yield nested_evt
                done, _ = await asyncio.wait({next_item}, timeout=0.05)
                if not done:
                    continue  # 图还在跑，回去继续刷嵌套日志

                try:
                    item = next_item.result()
                except StopAsyncIteration:
                    next_item = None
                    break
                next_item = asyncio.create_task(anext(agen))  # 立刻预订下一包
                chunk = item[0] if isinstance(item, tuple) else item

                # (1) 模型要调工具了（完整包或流式半包）→ 前端动作行
                tool_calls = getattr(chunk, "tool_calls", None) or []
                tool_call_chunks = getattr(chunk, "tool_call_chunks", None) or []
                for tc in list(tool_calls) + list(tool_call_chunks):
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
                        continue  # 同一调用的后续半包，别重复刷屏
                    seen_tool_calls.add(dedupe_key)
                    from app.agent.trace import format_tool_call

                    evt = _emit_action(format_tool_call(name, args))
                    if evt:
                        yield evt
                        await asyncio.sleep(0)

                async for nested_evt in _flush_nested():
                    yield nested_evt

                # (2b) 工具结果回来了（ToolMessage）→ 再记一行动作
                msg_type = getattr(chunk, "type", "") or chunk.__class__.__name__
                if (
                    msg_type in {"tool", "ToolMessage"}
                    or chunk.__class__.__name__ == "ToolMessage"
                ):
                    from app.agent.trace import format_tool_result

                    tname = str(getattr(chunk, "name", "") or "tool")
                    preview = _chunk_text(chunk).replace("\n", " ").strip()
                    evt = _emit_action(format_tool_result(tname, preview, limit=120))
                    if evt:
                        yield evt
                        await asyncio.sleep(0)

                # (3) 对用户说的话 → token（带着 tool_calls 的 content 不算最终答）
                text = _chunk_text(chunk)
                if text and isinstance(chunk, (AIMessage, AIMessageChunk)):
                    if not (tool_calls or tool_call_chunks):
                        parts.append(text)
                        yield {"type": "token", "content": text}
                        await asyncio.sleep(0)
                p, c, t = _usage_from_response(chunk)
                if t:
                    prompt_tokens, completion_tokens, total_tokens = p, c, t

            # 图结束了，把队列里残留的嵌套日志再清一遍
            async for nested_evt in _flush_nested():
                yield nested_evt

        # ----- Phase 5: 收尾 -----
        answer = "".join(parts)
        if not answer and agent._graph is not None:
            # 流式偶尔空答：同步再跑一遍默认图，至少挤出一句话
            result = agent._graph.invoke({"messages": input_msgs}, config=cfg)
            answer = _last_ai_text(result.get("messages") or [])
            if answer:
                yield {"type": "token", "content": answer}

        if total_tokens == 0:
            # 厂商没给 usage 时，本地粗估一下方便展示/落库
            prompt_tokens = estimate_messages_tokens(
                input_msgs or [HumanMessage(content=message)]
            )
            completion_tokens = estimate_tokens(answer)
            total_tokens = prompt_tokens + completion_tokens

        latency_ms = int((time.time() - started) * 1000)
        _done_path = getattr(turn, "path", "?") if "turn" in locals() else "?"
        logger.info(
            "[执行] 本轮结束 | 竖线=%s | 耗时=%sms | 答长=%s",
            arch_trace.path_cn(_done_path) if _done_path != "?" else "?",
            latency_ms,
            len(answer or ""),
        )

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
        # 本轮有没有真正调过打车/售卖/报修（用来决定卡片优先级）
        ride_called = any(
            "ridehail" in (a or "").lower().replace("_", "")
            or "ride_hail" in (a or "").lower()
            for a in action_parts
        )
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
        # 从各技能缓存里取出本轮要展示的卡片；打车 > 商品 > 报修 > 退款
        options = consume_ride_options_for_emit(sid)  # 拿走打车卡（地点/车型/行程/取消确认）
        if not options:
            options = consume_product_options_for_emit(sid)  # 拿走售卖卡（取走即清空缓存）
        if not options:
            # 兜底：本轮已下单待支付，但 emit 标记丢了
            from app.agent.product_skill import peek_confirm_pay_options

            options = peek_confirm_pay_options(sid)
            if options:
                logger.warning(
                    "[商品] 收尾兜底重推支付卡 | sid=%s | n=%s",
                    sid,
                    len(options),
                )
        if not options:
            options = consume_workplace_options_for_emit(sid)  # 否则试报修卡
        if options:
            logger.info(
                "[卡片] 本轮将推送 options | n=%s | kinds=%s",
                len(options),
                [o.get("kind") if isinstance(o, dict) else type(o).__name__ for o in options],
            )
        refund_called = any("refund" in (a or "").lower() for a in action_parts)
        if not options:
            # 再试退款卡；若本轮已是售卖/报修则 suppress，避免退款兜底盖掉
            options = ensure_refund_options_after_turn(
                sid,
                user_text=message,
                answer=answer,
                refund_tool_called=refund_called,
                suppress=product_called or workplace_called or ride_called,
            )
        elif product_called or workplace_called or ride_called:
            from app.agent.skills import clear_pending_refund

            clear_pending_refund(sid)  # 清掉误挂的退款待确认，免下一轮被拉回去

        # 同一 turn_id 写 user + assistant 两行；思考/动作/卡片进 meta，历史页能回放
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
        from app.agent.context_inject import schedule_persist_memory

        schedule_persist_memory(userid=userid, question=message, answer=answer)  # 异步写长期记忆，不堵 SSE
        if options:
            yield {"type": "options", "options": options}  # 推卡片给前端渲染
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
        }  # 最后一帧：前端关 loading
    finally:
        end_nested_trace(nested_token)  # 无论成败都清掉嵌套上下文，别串到下一请求
