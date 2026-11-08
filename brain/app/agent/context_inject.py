"""
对话上下文注入（Agent 层）。

职责：在调用大模型之前，把「知识库命中 + 用户记忆」拼成 System 文本；
      在回答落库之后，异步把本轮对话写入记忆库（不挡主流程）。

Java 调用链对照：
  ChatController.chat()
    → DawnAgent.ask() / astreamChat()
      → _input_messages()                  // 组 messages
          → build_retrieval_hints()        // 本文件：召回两路
          → new SystemMessage(hint) ...
      → LLM / ReAct
      → _persist()                         // MySQL 对话记录
      → schedule_persist_memory()          // 本文件：线程池异步写百炼记忆

为什么不放在 api/chat.py？
  项目 AGENTS.md：禁止在 API 层拼 Prompt；注入属于编排，归 agent。

降级：
  任一远端失败 → 只少上下文，HTTP 仍 200，用户仍能聊天。
"""

from __future__ import annotations

import logging
import re  # ≈ java.util.regex.Pattern
from concurrent.futures import ThreadPoolExecutor

from app.integrations import bailian_kb, bailian_memory

logger = logging.getLogger(__name__)

# 显式「请记住」类话术：即使 MEMORY_AUTO_ADD=false 也要写记忆
# ≈ Pattern.compile("记住|记得|...", Pattern.CASE_INSENSITIVE)
_REMEMBER_RE = re.compile(
    r"(记住|记得|别忘了|请记下|帮我记一下)",
    re.IGNORECASE,
)

# 记忆沉淀专用线程池：与对话请求解耦，避免 httpx 同步 add 拖住 ask/SSE done
# max_workers 小一点即可，百炼侧也有 QPS；daemon 随进程退出
_MEMORY_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bailian-mem")


def build_retrieval_hints(*, userid: str, message: str) -> list[str]:
    """
    组装 0~2 段可注入的 system 文本（对话前调用）。

    ≈ Java:
      List<String> buildRetrievalHints(String userid, String message)

    userid：user.userid（UUID），百炼记忆库隔离键；不是表主键 id。

    返回值怎么用（service._input_messages）：
      for (String hint : buildRetrievalHints(userid, message)) {
          messages.add(new SystemMessage(hint));
      }
      // hints 为空 → 循环体不执行，等于「没有知识/记忆上下文」

    两路互相独立：知识库挂了，记忆仍可能注入；反过来也一样。
    """
    hints: list[str] = []  # ≈ new ArrayList<String>()
    q = (message or "").strip()  # 防 None；去首尾空白
    if not q:
        return hints  # 空问题没必要检索

    # 知识库 + 记忆库并行召回，缩短首 token 前等待
    def _kb_branch() -> tuple[str | None, int]:
        try:
            kb_hits = bailian_kb.retrieve(q)
            return bailian_kb.format_kb_hint(kb_hits), len(kb_hits)
        except Exception as exc:  # noqa: BLE001
            logger.warning("kb inject failed: %s", exc)
            return None, 0

    def _mem_branch() -> tuple[str | None, int]:
        try:
            mem_hits = bailian_memory.search(userid=userid, query=q)
            return bailian_memory.format_memory_hint(mem_hits), len(mem_hits)
        except Exception as exc:  # noqa: BLE001
            logger.warning("memory inject failed: %s", exc)
            return None, 0

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="bailian-retrieve") as pool:
        fut_kb = pool.submit(_kb_branch)
        fut_mem = pool.submit(_mem_branch)
        kb_hint, kb_n = fut_kb.result()
        mem_hint, mem_n = fut_mem.result()

    if kb_hint:
        hints.append(kb_hint)
        logger.info("[上下文] 知识库命中 %s 条 | userid=%s", kb_n, userid)
    if mem_hint:
        hints.append(mem_hint)
        logger.info("[上下文] 记忆命中 %s 条 | userid=%s", mem_n, userid)

    # 可能是 [] / [kb] / [mem] / [kb, mem]
    return hints


def schedule_persist_memory(
    *,
    userid: str,
    question: str,
    answer: str,
) -> None:
    """
    主流程调用入口：把记忆写入丢进线程池，立即返回。

    ≈ Java: executor.submit(() -> maybePersistMemory(...))
    ask / astream_chat 只调这个；真正 HTTP 在后台跑，不挡 SSE done / JSON 响应。
    """
    try:
        _MEMORY_EXECUTOR.submit(
            maybe_persist_memory,
            userid=userid,
            question=question,
            answer=answer,
        )
    except Exception as exc:  # noqa: BLE001
        # 提交失败（极少）：只记日志，绝不影响对话
        logger.warning("memory persist schedule failed: %s", exc)


def maybe_persist_memory(
    *,
    userid: str,
    question: str,
    answer: str,
) -> None:
    """
    实际写百炼记忆（供线程池执行；主流程请用 schedule_persist_memory）。

    ≈ Java: void maybePersistMemory(String userid, String question, String answer)

    userid：user.userid（UUID）。调用时机在 MySQL _persist 之后；
    写记忆失败 → 只打 warning，绝不回滚答案。

    何时真正发 add：
      1. 记忆库 env 已配置；且
      2. MEMORY_AUTO_ADD=true（默认），或用户原话匹配「记住…」正则
    """
    # 延迟 import：避免模块循环依赖；≈ 方法内再 getBean(Settings.class)
    from app.core.config import settings

    # 没配记忆库 → 直接 return（对话功能不受影响）
    if not bailian_memory.memory_configured():
        return

    q = (question or "").strip()
    a = (answer or "").strip()
    if not q or not (userid or "").strip():
        return  # 没有用户问题 / 无对外 userid 就无从沉淀

    # search() 返回 Match 对象或 None；bool(Match) == True 表示命中「记住」类词
    explicit = bool(_REMEMBER_RE.search(q))

    # 自动沉淀关着，且用户也没说「记住」→ 本轮不写
    if not settings.memory_auto_add and not explicit:
        return

    # 把本轮问答交给百炼抽取事实（messages 模式，不是 custom_content）
    messages = [
        {"role": "user", "content": q},
        # 答案为空时给占位，避免只有 user 半边
        {"role": "assistant", "content": a or "（已记录）"},
    ]

    # add 内部失败返回 {ok:false}，这里再记一条日志方便排查
    result = bailian_memory.add(userid=userid, messages=messages)
    if not result.get("ok"):
        logger.warning(
            "memory persist skipped/failed | userid=%s | err=%s",
            userid,
            result.get("error"),
        )
    else:
        # explicit=True 表示用户主动要求记住；False 表示自动回合沉淀
        logger.info("[记忆] 已写入 | userid=%s | explicit=%s", userid, explicit)
