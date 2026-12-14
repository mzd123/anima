"""
百炼「原生记忆库」客户端（HTTP）：search / add / delete。

Java 对照：
  ≈ com.anima.vault.bailian.BailianMemoryClient
  ≈ 无状态 @Component + RestClient

和「文档知识库」怎么区分（一定要分清）：
  ┌────────────┬──────────────────┬────────────────────────┐
  │            │ 文档知识库        │ 记忆库                  │
  ├────────────┼──────────────────┼────────────────────────┤
  │ 存什么      │ FAQ / 手册文档    │ 用户个人事实偏好        │
  │ 定位 ID     │ index_id         │ memory_library_id      │
  │ 用户隔离    │ 无（全员共享）    │ 有（传 user_id）        │
  │ API Key     │ BAILIAN_KB_*     │ BAILIAN_MEMORY_*       │
  └────────────┴──────────────────┴────────────────────────┘

失败策略：search 失败 → []；add/delete 失败 → {ok:false}；都不抛到对话主流程。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class MemoryHit:
    """
    一条记忆召回结果。≈ Java record MemoryHit(...)

    memory_node_id：删记忆时路径参数要用；search 结果里带回。
    """

    content: str  # 记忆正文（会注入 prompt）
    score: float | None = None  # 相似度；lite 计划可能没有有效阈值过滤
    memory_node_id: str | None = None
    memory_type: str | None = None  # 如 observation / skill


def memory_configured() -> bool:
    """
    本地是否配齐记忆库调用条件。

    ≈ Java boolean memoryConfigured()
    只看 env，不 ping 远端。占位 Key sk-xxx / sk-yyy 视为未配置。
    """
    key = (settings.bailian_memory_api_key or "").strip()
    return bool(
        settings.bailian_workspace_id
        and key
        and key != "sk-xxx"
        and key != "sk-yyy"
        and settings.bailian_memory_library_id
    )


def _maas_base() -> str:
    """
    add / search 的网关根地址（workspace 子域）。

    ≈ "https://" + workspaceId + ".cn-beijing.maas.aliyuncs.com"
    注意：delete 不走这里，见 delete_node。
    """
    wid = settings.bailian_workspace_id.strip()
    return f"https://{wid}.cn-beijing.maas.aliyuncs.com"


def _headers() -> dict[str, str]:
    """
    公共请求头。≈ HttpHeaders；用的是「记忆库专用」Key。
    """
    return {
        "Authorization": f"Bearer {settings.bailian_memory_api_key.strip()}",
        "Content-Type": "application/json",
    }


def to_bailian_user_id(userid: str) -> str:
    """
    规范化百炼记忆隔离键。

    正式传 user.userid（UUID，36 字符，已满足官方 4~64）。
    若误传过短字符串，加 anima_ 兜底避免 400。
    """
    raw = (userid or "").strip()
    if len(raw) >= 4:
        return raw
    return f"anima_{raw}"


def search(
    *,
    userid: str,
    query: str,
    top_k: int | None = None,
    min_score: float | None = None,
) -> list[MemoryHit]:
    """
    按「用户 + 当前问题」语义检索记忆（对话前召回用）。

    ≈ Java: List<MemoryHit> search(String userid, String query, ...)
    正确：search(userid="<uuid>", query="你好")

    失败 / 未配置 → 返回 []，不抛。
    百炼 HTTP 体字段名仍是官方的 user_id。
    """
    # 任一前置条件不满足就跳过远端
    if not memory_configured() or not (query or "").strip() or not userid:
        return []

    url = f"{_maas_base()}/api/v2/apps/memory/memory_nodes/search"
    bailian_uid = to_bailian_user_id(userid)

    # 请求体字段名按百炼文档；user_id 必须是 4~64 字符
    body: dict[str, Any] = {
        "user_id": bailian_uid,
        "memory_library_id": settings.bailian_memory_library_id.strip(),
        # search 接口要求 messages 数组，而不是单纯 query 字段
        "messages": [{"role": "user", "content": query.strip()}],
        # 召回条数：参数优先，否则配置 MEMORY_MAX_RESULTS
        "top_k": top_k if top_k is not None else settings.memory_max_results,
        # 分数阈值：仅 plan_version=pro 时生效（lite 会忽略）
        "min_score": (
            min_score
            if min_score is not None
            else settings.memory_similarity_threshold
        ),
        "plan_version": "pro",
    }

    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, headers=_headers(), json=body)
            if resp.status_code >= 400:
                logger.warning(
                    "bailian memory search failed: %s %s",
                    resp.status_code,
                    resp.text[:500],
                )
                return []
            payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("bailian memory search failed: %s", exc)
        return []

    # 成功体大致：{ "memory_nodes": [ {content, score, memory_node_id, ...}, ... ] }
    nodes = payload.get("memory_nodes") if isinstance(payload, dict) else None
    if not isinstance(nodes, list):
        return []

    hits: list[MemoryHit] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        # content 可能不是 str，统一 str() 再 trim
        content = str(node.get("content") or "").strip()
        if not content:
            continue  # 空记忆对注入无意义

        score_raw = node.get("score")
        try:
            score = float(score_raw) if score_raw is not None else None
        except (TypeError, ValueError):
            score = None

        hits.append(
            MemoryHit(
                content=content,
                score=score,
                memory_node_id=node.get("memory_node_id"),  # 运营删除要用
                memory_type=node.get("memory_type"),
            )
        )
    return hits


def add(
    *,
    userid: str,
    messages: list[dict[str, str]] | None = None,
    custom_content: str | None = None,
) -> dict[str, Any]:
    """
    写入记忆。

    ≈ Java: Result add(String userid, List messages, String customContent)
    百炼 HTTP 体字段名仍是官方的 user_id。
    """
    if not memory_configured() or not userid:
        return {"ok": False, "error": "memory not configured"}

    # 两路内容都空 → 没必要打接口
    if not messages and not (custom_content or "").strip():
        return {"ok": False, "error": "empty content"}

    url = f"{_maas_base()}/api/v2/apps/memory/add"
    body: dict[str, Any] = {
        "user_id": to_bailian_user_id(userid),
        "memory_library_id": settings.bailian_memory_library_id.strip(),
    }

    # 有则塞；可以只 messages、只 custom_content，或两个都传（按官方语义）
    if messages:
        body["messages"] = messages
    if custom_content and custom_content.strip():
        body["custom_content"] = custom_content.strip()

    try:
        # add 要做抽取，可能较慢，超时 60s（比 search 宽）
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(url, headers=_headers(), json=body)
            if resp.status_code >= 400:
                err = f"{resp.status_code} {resp.text[:500]}"
                logger.warning("bailian memory add failed: %s", err)
                return {"ok": False, "error": err}
            # 有的成功响应 body 为空；resp.content 假值时用 {}
            payload = resp.json() if resp.content else {}
        return {"ok": True, "data": payload}
    except Exception as exc:  # noqa: BLE001
        logger.warning("bailian memory add failed: %s", exc)
        # str(exc) ≈ e.getMessage()；给调用方日志用
        return {"ok": False, "error": str(exc)}


def delete_node(memory_node_id: str) -> dict[str, Any]:
    """
    按节点 ID 删除一条记忆（不可恢复）。运营台「删除」按钮会走到这里。

    ≈ Java Result deleteNode(String memoryNodeId)

    重要：删除接口的 host 是 dashscope.aliyuncs.com，
    不是 {workspace}.cn-beijing.maas.aliyuncs.com（官方文档单独说明）。
    library_id 走 query 参数：?memory_library_id=...
    """
    if not memory_configured() or not memory_node_id:
        return {"ok": False, "error": "memory not configured"}

    lib = settings.bailian_memory_library_id.strip()
    # 路径里嵌 memory_node_id；≈ DELETE /memory_nodes/{id}
    url = (
        f"https://dashscope.aliyuncs.com/api/v2/apps/memory/"
        f"memory_nodes/{memory_node_id}"
    )
    try:
        with httpx.Client(timeout=20.0) as client:
            resp = client.delete(
                url,
                headers=_headers(),
                # params ≈ URIBuilder.addParameter；会拼到 ? 后面
                params={"memory_library_id": lib},
            )
            resp.raise_for_status()
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001
        logger.warning("bailian memory delete failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def format_memory_hint(hits: list[MemoryHit]) -> str | None:
    """
    把记忆命中格式化成 System 注入段落。

    ≈ @Nullable String formatMemoryHint(List<MemoryHit> hits)
    无命中返回 None；有命中返回多行文本（每行一条记忆）。
    """
    if not hits:
        return None

    lines = [
        "# 用户记忆（百炼记忆库召回，仅供个性化回答；勿编造未出现的偏好）",
    ]
    for i, h in enumerate(hits, 1):
        # 有分数才拼 " score=0.850"；没有就空串
        score = f" score={h.score:.3f}" if h.score is not None else ""
        lines.append(f"{i}.{score} {h.content}")

    # 记忆条目之间用单换行即可（比知识库切片短）
    return "\n".join(lines)
