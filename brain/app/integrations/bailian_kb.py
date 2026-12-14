"""
百炼「文档知识库」客户端（HTTP）。

Java 对照：
  ≈ com.anima.vault.bailian.BailianKbClient
  ≈ 无状态 @Component / 静态工具类，内部用 RestClient 打远端。

生命周期：
  - import / 进程启动：只加载本文件，不发 HTTP
  - 对话时：service → context_inject → retrieve() 才真正请求百炼
  - 远端知识库被删 / Key 错：retrieve 返回空列表，对话照常走大模型
"""

# 让类型注解里可以写 list[KbHit] 这类「前向引用」写法（Python 3.11 习惯）
from __future__ import annotations

import logging
from dataclasses import dataclass  # ≈ Java record / Lombok @Data 的轻量版
from typing import Any

import httpx  # ≈ Java 的 RestClient / OkHttp；同步 HTTP 客户端

# settings ≈ Spring 注入的 @ConfigurationProperties 单例（读 .env）
from app.core.config import settings

# ≈ LoggerFactory.getLogger(BailianKbClient.class)
logger = logging.getLogger(__name__)


@dataclass
class KbHit:
    """
    一条知识库命中切片。

    ≈ Java:
      public record KbHit(String text, Double score, String docName, String docId) {}

    字段后的 | None 表示可为 null（Optional）；默认值 = None 表示构造时可省略。
    """

    text: str  # 切片正文，最终会拼进 SystemMessage 给大模型看
    score: float | None = None  # 相关性分数；百炼没返回时为 None
    doc_name: str | None = None  # 源文件名，方便日志/展示
    doc_id: str | None = None  # 百炼文档 ID（file_xxx），删文档时可能用到


def kb_configured() -> bool:
    """
    本地配置是否「足以发起知识库调用」。

    ≈ Java:
      boolean kbConfigured() {
        String key = StringUtils.trimToEmpty(props.getKbApiKey());
        return StringUtils.hasText(props.getWorkspaceId())
            && StringUtils.hasText(key)
            && !"sk-xxx".equals(key)
            && StringUtils.hasText(props.getIndexId());
      }

    注意：这里只检查本地 env，不 ping 远端。
    返回 false → 上层跳过检索，不算故障。
    """
    # or ""：Key 为 None 时当空串；strip() ≈ trim()
    key = (settings.bailian_kb_api_key or "").strip()
    # Python 里非空字符串为 True；bool(...) 把 and 链的结果收成真正的 True/False
    return bool(
        settings.bailian_workspace_id  # 业务空间，拼 URL 要用
        and key
        and key != "sk-xxx"  # .env.example 占位符，禁止当真 Key 用
        and settings.bailian_kb_index_id  # 知识管理里的 index_id（不是 aid-）
    )


def _base_url() -> str:
    """
    拼 MAAS 网关根地址（私有方法：名字前下划线 ≈ Java private）。

    ≈ return "https://" + workspaceId.trim() + ".cn-beijing.maas.aliyuncs.com";
    f"..." 是字符串模板，{wid} 会被替换成变量值。
    """
    wid = settings.bailian_workspace_id.strip()
    return f"https://{wid}.cn-beijing.maas.aliyuncs.com"


def retrieve(query: str, *, top_k: int | None = None) -> list[KbHit]:
    """
    对配置的知识库做语义检索（核心入口）。

    ≈ Java: public List<KbHit> retrieve(String query, Integer topK)

    参数说明：
      query   用户本轮问题（位置参数，直接传字符串）
      *       星号后面的参数必须写名字：retrieve(q, top_k=5)，不能 retrieve(q, 5)
      top_k   召回条数；传 None 则用配置 kb_top_k（≈ @Value 默认）

    失败约定（必须遵守）：
      未配置 / 空 query / HTTP 失败 / 知识库已删 → 返回 []，绝不往外抛。
    """
    # 短路：没配好或问题为空，直接空结果（不浪费一次 HTTP）
    if not kb_configured() or not (query or "").strip():
        return []

    # 三元：调用方传了 top_k 就用，否则读配置（≈ Optional.ofNullable(topK).orElse(default)）
    n = top_k if top_k is not None else settings.kb_top_k

    # 官方 Retrieve 路径（Agent Studio / Knowledge Studio HTTP）
    url = f"{_base_url()}/api/v1/indices/rag/index/retrieve"

    # ≈ HttpHeaders；Bearer 后是「知识库专用」API Key（不要混用记忆库 Key）
    headers = {
        "Authorization": f"Bearer {settings.bailian_kb_api_key.strip()}",
        "Content-Type": "application/json",
    }

    # 请求体 ≈ Map / DTO；字段名必须是 snake_case（百炼约定）
    body = {
        "index_id": settings.bailian_kb_index_id.strip(),  # 哪个知识库
        "query": query.strip(),  # 检索文本
        # rerank 后取前 N 条；夹在 [1,20]，防止配成 0 或超大
        "rerank_top_n": max(1, min(int(n), 20)),
    }

    try:
        # with ... as client: ≈ try-with-resources，出块自动 close 连接
        # timeout=30 秒：检索含向量+重排，比普通 API 稍慢
        with httpx.Client(timeout=30.0) as client:
            # json=body：自动序列化成 JSON 字符串写进请求体（≈ ObjectMapper.writeValue）
            resp = client.post(url, headers=headers, json=body)
            # 非 2xx（含知识库不存在的 4xx）→ 抛 HTTPStatusError，进入下面 except
            resp.raise_for_status()
            # 响应 JSON → Python dict/list（≈ readValue(json, Map.class)）
            payload = resp.json()
    except Exception as exc:  # noqa: BLE001  # 故意裸捕所有异常，保证降级
        # 典型原因：index 已删、Key 无效、超时、DNS、证书…
        logger.warning("bailian kb retrieve failed: %s", exc)
        return []  # 降级：当作「没命中」，对话继续

    # ---- 解析响应：结构大致是 { data: { nodes: [ {text, score, metadata} ] } } ----

    # isinstance(x, dict) ≈ (x instanceof Map)；防止返回体不是对象
    data = payload.get("data") if isinstance(payload, dict) else None
    # (data or {})：data 为 None 时用空 dict，避免 .get 空指针（Python 没有 NPE，但会 AttributeError）
    nodes = (data or {}).get("nodes") if isinstance(data, dict) else None
    if not isinstance(nodes, list):
        # 成功 HTTP 但业务体异常 / 无 nodes 字段 → 当空命中
        return []

    hits: list[KbHit] = []  # ≈ new ArrayList<KbHit>()
    for node in nodes:  # ≈ for (Object node : nodes)
        if not isinstance(node, dict):
            continue  # 跳过脏元素

        # metadata 可能缺失或类型不对；统一收成 dict，后面 .get 安全
        meta = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}

        # 正文优先取 node.text，其次 metadata.content / metadata.text
        # A or B or C：取第一个「真值」字符串（空串算假）
        text = (
            (node.get("text") or meta.get("content") or meta.get("text") or "")
            if isinstance(meta, dict)
            else (node.get("text") or "")
        )
        text = str(text).strip()
        if not text:
            continue  # 没正文的命中对大模型没用，丢弃

        # score 可能是 number / 字符串 / 缺失；解析失败就当 None
        score_raw = node.get("score")
        try:
            score = float(score_raw) if score_raw is not None else None
        except (TypeError, ValueError):
            score = None

        # 组装 POJO 丢进列表
        hits.append(
            KbHit(
                text=text,
                score=score,
                doc_name=(meta.get("doc_name") if isinstance(meta, dict) else None),
                doc_id=(meta.get("doc_id") if isinstance(meta, dict) else None),
            )
        )
    return hits  # 可能仍为空列表（库空或阈值太高）


def format_kb_hint(hits: list[KbHit]) -> str | None:
    """
    把命中列表格式化成「给大模型看的 System 段落」。

    ≈ Java: public @Nullable String formatKbHint(List<KbHit> hits)

    返回 None（≈ null）时，调用方不要往 messages 里 add 空 SystemMessage。
    有内容时返回的字符串会原样作为 SystemMessage.content。
    """
    if not hits:
        return None

    # lines 先放标题，再逐条追加；最后用空行拼成一整段
    lines = [
        "# 知识库参考（百炼文档知识库召回，仅供回答；勿编造未出现的内容）",
    ]
    # enumerate(hits, 1) ≈ IntStream.range + get；i 从 1 开始编号
    for i, h in enumerate(hits, 1):
        head = f"{i}."  # "1." / "2."
        if h.doc_name:
            head += f" [{h.doc_name}]"  # 带上来源文件名
        if h.score is not None:
            head += f" score={h.score:.3f}"  # :.3f ≈ String.format("%.3f", score)
        # 标题行 + 换行 + 正文；整条再作为 lines 的一个元素
        lines.append(f"{head}\n{h.text}")

    # "\n\n".join ≈ String.join("\n\n", lines)：段落之间空一行，方便模型阅读
    return "\n\n".join(lines)


def retrieve_raw(query: str, **kwargs: Any) -> dict[str, Any]:
    """
    运营试检索包装：返回统一 JSON 形状，方便前端/联调。

    ≈ Java Map<String,Object> 或统一 ApiResponse

    **kwargs：可变关键字参数，可透传 top_k=... 给 retrieve；一般不用管。
    """
    if not kb_configured():
        return {"ok": False, "error": "kb not configured"}

    # **kwargs 展开：retrieve(query, top_k=5) 这种额外参数原样传入
    hits = retrieve(query, **kwargs)

    # 列表推导 ≈ stream().map(...).toList()：把 KbHit 收成可 JSON 序列化的 dict
    return {
        "ok": True,
        "hits": [
            {
                "text": h.text,
                "score": h.score,
                "doc_name": h.doc_name,
                "doc_id": h.doc_id,
            }
            for h in hits
        ],
    }
