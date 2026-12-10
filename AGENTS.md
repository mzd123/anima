# AGENTS.md

> AI 编程宪法与导航地图。保持简洁，控制在 200 行以内。

## 1. 项目概述

Dawn 是一个智能问答 Agent 单体仓库：

- **brain**：大脑 — Python 3.11 + FastAPI + LangChain，对外 HTTP / SSE，编排 LLM、工具、百炼知识库/记忆注入
- **limbs**：手脚 — Spring Boot 3 + Spring AI，以 MCP Server 形式暴露业务工具
- **senses**：感官 — Vue 3 H5，展示问答对话流
- **nvwa** / **nvwa-web**：女娲运营台 — Java API + Vue，知识上传与记忆运营（不承载对话）

## 2. 快速命令

| 命令 | 说明 |
|------|------|
| `make setup` | 初始化各端依赖 |
| `make run-mysql` | 启动 MySQL 8.0 并建 dawn 库表 |
| `make run-brain` | 启动大脑 (:8000) |
| `make run-limbs` | 启动手脚 MCP (:8081) |
| `make run-senses` | 启动感官前端 (:5173) |
| `make run-nvwa` | 启动运营 API (:8090) |
| `make run-nvwa-web` | 启动运营前端 (:5174) |
| `make lint` | 结构与基础质量检查 |
| `make test` | 运行可执行的轻量测试 |
| `make verify` | 冒烟：健康检查链路 |

## 3. 架构边界

```
senses → brain → limbs (MCP)
              ↘ 百炼文档知识库 / 记忆库
nvwa-web → nvwa → 百炼（运营上传/试检索）
```

分层约束：

- `senses` 只调用 `brain` 的 HTTP/SSE，禁止直连 MCP / 大模型 / 百炼
- `brain` 是唯一对话编排层：LLM、工具、MCP、SSE、知识/记忆注入
- `limbs` 只提供业务 MCP，不承载对话与正式知识库
- `nvwa-web` 只调 `nvwa`；密钥与百炼只在服务端
- 跨工程契约放在 `openspec/specs/`

## 4. 编码规范

### brain
- Python 3.11；`app/{api,agent,tools,mcp,core,integrations}`
- 禁止在 API 层直接拼 Prompt；检索注入在 agent 层
- 配置走环境变量 / `.env`，禁止硬编码密钥；知识库 Key 与记忆库 Key 分开

### limbs
- Spring Boot 3.x + Spring AI MCP；工具幂等、可描述
- 不引入对话状态机；本地 FAQ 仅演示

### senses / nvwa-web
- Vue 3 + Vite；senses 对话流；nvwa-web 运营台

### nvwa
- Spring Boot 3 Web + JDBC；运营上传/检索/记忆；端口 8090

## 5. 开发闭环

改 → `make lint` → 启动相关服务 → `make verify` → 提交

新能力先写/更新 `openspec/specs/` 或 `openspec/changes/`，再改代码。

## 6. 子目录导航

| 路径 | 职责 |
|------|------|
| `brain/AGENTS.md` | 大脑细节 |
| `limbs/AGENTS.md` | 手脚 MCP 细节 |
| `senses/AGENTS.md` | 感官前端细节 |
| `nvwa/AGENTS.md` | 运营 API |
| `nvwa-web/AGENTS.md` | 运营前端 |
| `docs/harness-engineering.md` | Harness 说明 |
| `openspec/specs/agent-qa/spec.md` | 智能问答规格 |
| `openspec/specs/kb-memory/spec.md` | 知识库与记忆规格 |
| `openspec/specs/product-purchase/spec.md` | 司机商品售卖规格 |
| `openspec/specs/kb-memory/spec.md` | 知识库/记忆；含查询管线与召回置信度 |
