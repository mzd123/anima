# brain

大脑：LangChain 智能问答 Agent — HTTP + SSE，可调 LLM / 外部 HTTP / MCP（limbs）。

## 建议阅读顺序（整条问答链路）

1. `app/main.py` — 中间件 / 路由挂载
2. `app/api/deps.py` — Bearer 鉴权
3. `app/api/chat.py` — HTTP/SSE 入口
4. `app/agent/service.py` — ReAct `create_agent` 编排（核心）
5. `app/agent/query_pipeline.py` — 轻清洗 + 指代补全 + 检索向改写
6. `app/agent/skill_router.py` + `task_planner.py` — 规则解析信号 → LLM 判定竖线 + 依赖任务计划
7. `app/agent/context_inject.py` + `kb_remediate.py` + `kb_decompose.py` — KB/记忆、置信度、补救、子查询
8. `app/agent/dag_executor.py` + `slot_guard.py` — 混合 DAG 执行/融合 + 抽槽/转人工
9. `app/agent/callbacks.py` — `[LLM]`/`[工具]` 进出日志
10. `app/mcp/client.py` + `app/tools/http_tools.py` — 工具实现
11. `../limbs/.../KnowledgeTools.java` — Java 侧工具

## 结构

```
app/
  api/            # FastAPI 路由
  agent/          # LangChain Agent 编排 + context_inject（KB/记忆）
  integrations/   # 百炼知识库 Retrieve、记忆库 add/search
  tools/          # HTTP 等本地工具
  mcp/            # MCP Streamable HTTP 客户端（对接 limbs /mcp）
  core/           # 配置（含双 Key）
```

正式 FAQ/手册：对话前经查询管线（轻清洗 → 指代补全 → 可选检索改写 → 可选子查询）后对百炼文档知识库 Retrieve，并做召回置信度门禁；用户记忆：百炼记忆库。运营上传走 `vault`。

编排对齐：轻清洗/指代 → 硬路由(+任务依赖) → 分竖线（闲聊/知识直连；工具 ReAct；混合 DAG：知识→工具→融合）→ 生成。
详见 `app/agent/orchestrator.py`。

行程判责申诉：外层只调 `tripAppeal`；内部 `submitTripAppeal` 后按 v2 轮询 `getAsyncTask`，审核进度以 reality 为准。`async_job` 只记本轮等待。

乘客打车：外层只调 `rideHail`；内部搜点/预估/下单/查单/取消。槽位和阶段在 `ride_skill.py`，行程状态以 reality 查单为准。详见 `docs/ride-hail-case.md`。

## 运行

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
.venv/bin/uvicorn app.main:app --reload --port 8000
```

健康检查：`GET /health`

日志：`brain/logs/brain.log`（控制台同步输出，10MB 滚动）

TraceId：请求头 `X-Trace-Id`（无则服务端生成），日志格式第三列；调 limbs 时同 Header 下传。
串联示例：`grep <traceId> brain/logs/brain.log limbs/logs/limbs.log`

发问时日志（精简）：
- `[鉴权] → in / ← out` 校验权限
- `[LLM] → in / ← out` 每次调大模型（ReAct 多轮会多对）
- `[工具] → in / ← out` 每次调工具（brain 回调；limbs 侧同名）

鉴权：登录凭证写入表 `auth_token`（30 分钟）；对话接口每次带 `Authorization: Bearer <token>` 查库校验。问答写入 `chat_message.user_id`。默认账号 `admin` / `admin123`。
