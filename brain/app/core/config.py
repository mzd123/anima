from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, Field


class Settings(BaseSettings):
    """
    进程配置单例的「类定义」。

    ≈ Java @ConfigurationProperties(prefix="") + @Value
    pydantic-settings 会自动：
      1) 读同目录 .env
      2) 把环境变量映射到字段：bailian_kb_api_key ← BAILIAN_KB_API_KEY
      3) 类型不对时启动直接报错（比 Spring 宽松绑定时更早失败）
    """

    # extra="ignore"：.env 里多出来的键不报错（≈ ignoreUnknownFields）
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "brain"
    # 真实 Key 只放 brain/.env；这里必须是占位符，禁止提交真值。
    llm_api_key: str = "sk-xxx"
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen-plus"
    # 百炼 enable_thinking；前端已不展示 reasoning，默认关以省 token
    llm_enable_thinking: bool = False
    # Streamable HTTP 端点；兼容旧环境变量 MCP_SSE_URL
    mcp_url: str = Field(
        default="http://127.0.0.1:8081/mcp",
        validation_alias=AliasChoices("MCP_URL", "mcp_url", "MCP_SSE_URL", "mcp_sse_url"),
    )
    http_tool_base_url: str = "https://httpbin.org"
    agent_mock_llm: bool = False

    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "anima"
    mysql_password: str = "anima123"
    mysql_database: str = "anima"
    chat_context_turns: int = 10
    # 问答 session 闲置多久作废（与登录 JWT TTL 无关）
    chat_session_ttl_minutes: int = 30

    # 登录凭证：服务端 auth_token 表存储，默认 30 分钟
    auth_token_ttl_minutes: int = 30

    # =====================================================================
    # 百炼双路配置（知识库 Key ≠ 记忆库 Key）
    # ≈ @ConfigurationProperties(prefix = "anima.bailian")
    #
    # 启动行为：Settings() 只读本地 env，不会 HTTP 探测远端库是否存在。
    # 因此：控制台把知识库删了，brain 仍然能启动；调用时 retrieve 降级为空。
    # =====================================================================

    # 业务空间 ID，拼 MAAS URL：https://{workspace}.cn-beijing.maas.aliyuncs.com
    bailian_workspace_id: str = ""

    # --- 文档知识库（FAQ/手册，全员共享）---
    bailian_kb_api_key: str = ""  # 知识库专用 sk-；空或 sk-xxx 视为未配置
    # 知识「管理」页的知识库 ID（如 mlgdd5ato1）；不是侧栏「知识检索」的 aid-...
    bailian_kb_index_id: str = ""
    # 上传文件进数据中心时的类目；brain 对话不用，vault 上传用
    bailian_kb_category_id: str = "default"
    kb_top_k: int = 5  # Retrieve 重排后返回条数（会夹到 1~20）
    # 知识召回置信度门禁：有 score 时 top1 低于该值视为低置信（无 score 则放行）
    kb_min_score: float = 0.35
    # 低置信时是否注入「证据不足」提示，约束模型勿硬编
    kb_low_confidence_hint: bool = True
    # 对话前检索向 Query 改写（LLM）；失败 fail-open。轻清洗始终执行。
    query_rewrite_enabled: bool = False
    # 会话指代/省略补全（启发式默认开；LLM 可选）
    query_contextualize_enabled: bool = True
    # 低置信后补救一轮：none 关闭；auto=Multi-Query 优先，必要时 HyDE
    kb_remediate_enabled: bool = True
    kb_remediate_mode: str = "auto"  # auto | multi_query | hyde
    kb_remediate_queries: int = 3
    # 知识多跳：并列意图拆子查询再 Retrieve
    kb_decompose_enabled: bool = True
    kb_decompose_llm: bool = False
    kb_decompose_max: int = 3
    # 硬路由总开关；规则解析始终先跑，LLM 做最终判定（SKILL_ROUTER_LLM）
    skill_router_enabled: bool = True
    # true：模型判定主路径；false / 无 Key：回退规则结果
    skill_router_llm: bool = True
    # 意图管线（唯一路径）：轻清洗 → 粗分 → 细意图 → 终改写；失败本管线内兜底
    intent_pipeline_enabled: bool = True
    # 终改写 LLM（意图后）；false 时用槽位启发式拼接
    intent_final_rewrite_llm: bool = True
    # 混合竖线：按任务 DAG 真执行 + 结果融合
    dag_executor_enabled: bool = True
    dag_fusion_enabled: bool = True
    # 统一抽槽校验 / 转人工提示
    slot_guard_enabled: bool = True
    # 商品售卖试调司机号（与环境变量 LIMBS_TEST_DRIVER_NO 同义；勿把名字暴露给用户）
    limbs_test_driver_no: str = ""
    # v2 异步任务：brain 内部轮询间隔 / 本轮最长等待
    async_poll_interval_seconds: int = 10
    async_wait_timeout_seconds: int = 300

    # --- 联网检索兜底（Tavily 官方远程 MCP：知识库未命中/低置信时自动触发）---
    # 总开关：知识库检索不到或低置信时是否开启联网检索
    web_search_enabled: bool = True
    # true：无命中或低置信均触发；false：仅完全无命中时触发
    web_search_on_low_confidence: bool = True
    web_search_max_results: int = 5
    web_search_depth: str = "basic"  # basic | advanced
    tavily_mcp_url: str = "https://mcp.tavily.com/mcp/"
    # 真实 Key 只放 brain/.env；空或 tvly-xxx 视为未配置
    tavily_api_key: str = ""

    # --- 原生记忆库（按 userid UUID 隔离的个人事实）---
    bailian_memory_api_key: str = ""  # 记忆库专用 sk-；不要和知识库 Key 混用
    bailian_memory_library_id: str = ""  # 控制台记忆库 ID
    memory_max_results: int = 8  # search 的 top_k
    # search 最低分（plan=pro 时生效）；太高会「永远召不回」
    memory_similarity_threshold: float = 0.55
    # true：每轮答完都尝试 add 沉淀；false：仅用户说「记住…」时才写
    memory_auto_add: bool = True


# 模块 import 时立刻构造一份 ≈ Spring 容器启动后的单例 Bean
# 其它文件：from app.core.config import settings
settings = Settings()
