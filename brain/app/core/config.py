from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "brain"
    # 真实 Key 只放 brain/.env；这里必须是占位符，禁止提交真值。
    llm_api_key: str = "sk-xxx"
    llm_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    llm_model: str = "qwen-plus"
    # 百炼 OpenAI 兼容：开启后流式返回 reasoning_content（模型真实思考）
    llm_enable_thinking: bool = True
    mcp_sse_url: str = "http://127.0.0.1:8081/sse"
    http_tool_base_url: str = "https://httpbin.org"
    agent_mock_llm: bool = False

    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "dawn"
    mysql_password: str = "dawn123"
    mysql_database: str = "dawn"
    chat_context_turns: int = 10
    # 问答 session 闲置多久作废（与登录 JWT TTL 无关）
    chat_session_ttl_minutes: int = 30

    # 登录凭证：服务端 auth_token 表存储，默认 30 分钟
    auth_token_ttl_minutes: int = 30


settings = Settings()
