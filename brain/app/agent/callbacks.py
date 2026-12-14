"""精简进出日志回调：挂在 create_agent / ChatOpenAI 的 config.callbacks 上。

LangChain 在每次调模型、每次执行工具前后会回调本 Handler。
对照 Java：类似在 Service 外包一层 AOP，统一打 [LLM]/[工具] 的 → in / ← out。

注意：当前版本 Chat 模型「结束」走 on_llm_end（没有可靠的 on_chat_model_end）。
鉴权进出不在这里，而在 app.api.deps.get_current_user。
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import BaseMessage
from langchain_core.outputs import LLMResult

from app.agent.trace import (
    enter_lc_tool,
    exit_lc_tool,
    format_tool_call,
    format_tool_result,
    push_nested_action,
    push_nested_thinking,
    reasoning_from_chunk,
)

logger = logging.getLogger("brain.io")


def _preview(value: Any, limit: int = 200) -> str:
    text = str(value or "").replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


def _last_human(messages: list[list[BaseMessage]] | list[BaseMessage] | None) -> str:
    """从本次送进模型的消息里抠最后一条用户话，方便日志扫一眼。"""
    if not messages:
        return ""
    flat = messages[0] if messages and isinstance(messages[0], list) else messages
    for m in reversed(flat or []):
        if getattr(m, "type", None) == "human" or m.__class__.__name__ == "HumanMessage":
            return _preview(getattr(m, "content", ""), 120)
    return ""


class AnimaIOCallback(BaseCallbackHandler):
    """大模型 / 工具的进出日志。

    bubble_actions=True：用于 skill 内部 _run，把工具步骤写入嵌套轨迹供 SSE 展示。
    外层 chat astream 保持 False（工具步骤已从 tool_calls 流式推送）。
    """

    def __init__(self, *, bubble_actions: bool = False) -> None:
        super().__init__()
        self.bubble_actions = bubble_actions
        # 本轮是否已通过 stream 冒泡过 reasoning（避免 on_llm_end 再整段重推）
        self._streamed_reasoning = False

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        # ReAct 多轮时，每一轮「模型思考」都会进一次这里
        self._streamed_reasoning = False
        n = len(messages[0]) if messages and messages[0] else 0
        logger.info(
            "[LLM] → in | messages=%s | last_human=%s",
            n,
            _last_human(messages),
        )

    def on_chat_model_stream(self, chunk: Any, *, run_id: UUID, **kwargs: Any) -> None:
        # 嵌套 agent：把每轮模型的 reasoning 冒泡到端上（夹在工具步骤之间）
        if not self.bubble_actions:
            return
        reason = reasoning_from_chunk(chunk)
        if reason:
            self._streamed_reasoning = True
            push_nested_thinking(reason)

    def on_llm_new_token(
        self,
        token: str,
        *,
        chunk: Any = None,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        if not self.bubble_actions or chunk is None:
            return
        reason = reasoning_from_chunk(chunk)
        if reason:
            self._streamed_reasoning = True
            push_nested_thinking(reason)

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        # 结束时：要么是 tool_calls（还要继续调工具），要么是最终 content
        text = ""
        tool_names: list[str] = []
        msg = None
        try:
            gens = response.generations or []
            if gens and gens[0]:
                gen0 = gens[0][0]
                msg = getattr(gen0, "message", None)
                if msg is not None:
                    text = _preview(getattr(msg, "content", ""), 200)
                    for tc in getattr(msg, "tool_calls", None) or []:
                        tool_names.append(str(tc.get("name") or ""))
                elif getattr(gen0, "text", None):
                    text = _preview(gen0.text, 200)
        except Exception:  # noqa: BLE001
            pass
        if tool_names:
            logger.info(
                "[LLM] ← out | tool_calls=%s | content=%s",
                tool_names,
                text or "(empty)",
            )
        else:
            logger.info("[LLM] ← out | content=%s", text or "(empty)")
        # 非流式兜底：整段 reasoning 一次推进（工具轮次之间仍能看到思考）
        if self.bubble_actions and not self._streamed_reasoning and msg is not None:
            reason = reasoning_from_chunk(msg)
            if reason:
                push_nested_thinking(reason)

    def on_llm_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        logger.warning("[LLM] ← out | error=%s", error)

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        inputs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        # 模型发出 tool_calls 后、真正执行 StructuredTool 前
        name = (serialized or {}).get("name") or kwargs.get("name") or "unknown"
        payload = inputs if inputs is not None else input_str
        logger.info("[工具] → in | name=%s | args=%s", name, _preview(payload, 300))
        if self.bubble_actions:
            enter_lc_tool()
            push_nested_action(format_tool_call(str(name), payload))

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        # 工具返回字符串后，框架会把它变成 ToolMessage 再喂给下一轮模型
        name = kwargs.get("name") or "unknown"
        logger.info("[工具] ← out | name=%s | result=%s", name, _preview(output, 300))
        if self.bubble_actions:
            push_nested_action(format_tool_result(str(name), output))
            exit_lc_tool()

    def on_tool_error(self, error: BaseException, *, run_id: UUID, **kwargs: Any) -> None:
        name = kwargs.get("name") or "unknown"
        logger.warning("[工具] ← out | name=%s | error=%s", name, error)
        if self.bubble_actions:
            push_nested_action(format_tool_result(str(name), f"error={error}"))
            exit_lc_tool()
