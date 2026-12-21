# Anima

Anima 是一个能回答知识问题、办理商品选购、工位报修和行程判责申诉的对话智能体。仓库包含面向用户的对话系统和独立的知识运营台。

## 系统架构

[![Anima 系统架构：中央是 brain 的规划、状态、上下文与技能，左侧是知识运营与记忆，右侧是模型与业务工具，底部是共享基础设施](docs/anima-architecture.svg)](docs/anima-architecture.svg)

- **对话决策**：`senses` 只接入 `brain`。[编排器](brain/app/agent/orchestrator.py)选择闲聊、知识、工具或混合策略。只有工具和混合任务使用 ReAct；命中[卡片确认](brain/app/agent/service.py)时，技能直接处理，不再请求模型。
- **知识与记忆**：`vault-web` 只接入 `vault`。运营人员维护百炼中的文档与用户记忆，`brain` 在对话时[检索并注入上下文](brain/app/agent/context_inject.py)，对话结束后异步写入记忆。运营服务不参与在线问答。
- **业务执行**：`limbs` 通过 MCP 提供工具。工位报修和退款使用本地模拟数据；商品售卖与行程申诉通过 Dubbo 访问 `reality`，接口定义在 [reality-api](reality/reality-api/)，实现在 [reality-server](reality/reality-server/)。申诉提交后由 reality 异步自动审核。跨工程规格见 [OpenSpec](openspec/specs/)。

## 工程一览

| 目录 | 角色 | 技术 | 默认端口 |
|------|------|------|----------|
| `brain/` | 大脑：对话编排 / LLM / 工具 / 知识注入 | Python 3.11 · FastAPI · LangChain | `8000` |
| `limbs/` | 手脚：业务 MCP 工具 | Spring Boot 3 · Spring AI MCP | `8081` |
| `reality/` | 真实世界：业务域 Dubbo（`reality-api` + `reality-server`） | Spring · Nacos | HTTP `8082` / Dubbo `20880` |
| `senses/` | 感官：H5 问答与卡片交互 | Vue 3 | `5173` |
| `vault/` | 知识金库 API：上传 / 试检索 / 记忆运营 | Spring Boot 3 | `8090` |
| `vault-web/` | 金库运营前端 | Vue | `5174` |

依赖中间件：

| 服务 | 用途 | 端口 |
|------|------|------|
| MySQL 8.0 | 会话 / 鉴权等 | `3306` |
| Nacos | reality 注册中心（不用 ZK） | `8848` |

## 快速启动

```bash
make setup
make run-mysql       # :3306，建 anima 库表
make run-nacos       # :8848
make run-reality     # :8082 / :20880
make run-limbs       # :8081
make run-brain       # :8000
make run-senses      # :5173
# 可选运营台
make run-vault       # :8090
make run-vault-web   # :5174
```

常用检查：

```bash
make lint      # 结构与基础质量
make test      # 轻量测试
make verify    # 冒烟：健康检查链路
```

Windows 下也可在各子目录按各自 `AGENTS.md` 用 venv / `mvn` / `npm` 前台启动；对话联调至少需要 **MySQL + Nacos + reality + limbs + brain + senses**。

演示行程申诉前重置数据（种子行程申诉过后会变成不可再申）：

```bash
make reset-appeal-demo
# Windows:
# powershell -ExecutionPolicy Bypass -File harness/scripts/reset-trip-appeal-demo.ps1
```

## 配置

- `brain/.env.example` → 复制为 `brain/.env`（LLM、MCP、百炼、库表等）
- `limbs` / `reality` / `vault`：各自 `application.yml` 或 `.env`
- 默认登录（brain）：`admin` / `admin123`

## 大脑编排（现状摘要）

一轮对话大致：

1. **点卡旁路**（前端 `client_event`：商品 / 支付 / 工位 / 退款）→ 状态机直接落结果  
2. 否则 **意图管线**：轻清洗 → 粗分竖线 → 细意图 / 转移 → 终改写  
3. 定竖线执行：闲聊 / 知识直连 LLM；工具竖线 ReAct；混合可走 DAG  
4. SSE 推 Thought（系统处理步骤）/ 工具动作 / 正文 / 卡片 `options`

细节与目录导航见根目录 [AGENTS.md](./AGENTS.md)，各子工程另有 `*/AGENTS.md`。

## 文档

| 文档 | 说明 |
|------|------|
| [AGENTS.md](./AGENTS.md) | 架构边界与命令（AI / 协作入口） |
| [docs/harness-engineering.md](docs/harness-engineering.md) | Harness 工程说明 |
| [docs/async-mcp-task-v1.md](docs/async-mcp-task-v1.md) | 异步 MCP 任务方案 v1 与问题 |
| [docs/async-mcp-task-v2.md](docs/async-mcp-task-v2.md) | 异步 MCP 任务方案 v2 |
| [docs/async-mcp-task-v3.md](docs/async-mcp-task-v3.md) | 异步 MCP 任务方案 v3（高并发长任务） |
| [docs/trip-appeal-case.md](docs/trip-appeal-case.md) | 按 v2 落地司机发起行程判责申诉 |
| [docs/prompt-injection.md](docs/prompt-injection.md) | 防止 Prompt 注入方案 |
| [docs/multi-user-concurrency.md](docs/multi-user-concurrency.md) | 多人同时使用方案 |
| [docs/stream-resume.md](docs/stream-resume.md) | 断线续传方案 |
| [docs/rate-limit.md](docs/rate-limit.md) | 限流方案 |
| [docs/evaluation.md](docs/evaluation.md) | 评测方案 |
| `openspec/specs/` | 跨工程产品规格 |
