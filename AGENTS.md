# AGENTS.md

> AI 编程宪法与导航地图。保持简洁，控制在 200 行以内。

## 1. 项目概述

Dawn 是一个智能问答 Agent 单体仓库：

- **brain**：大脑 — Python 3.11 + FastAPI + LangChain，对外 HTTP / SSE，编排 LLM、HTTP 工具、MCP 工具
- **limbs**：手脚 — Spring Boot 3 + Spring AI，以 MCP Server 形式暴露业务工具
- **senses**：感官 — Vue 3 H5，展示问答对话流（眼耳输入/输出界面）

## 2. 快速命令

| 命令 | 说明 |
|------|------|
| `make setup` | 初始化三端依赖 |
| `make run-mysql` | 启动 MySQL 8.0（Homebrew）并建 dawn 库表 |
| `make run-brain` | 启动大脑 (:8000) |
| `make run-limbs` | 启动手脚 MCP (:8081) |
| `make run-senses` | 启动感官前端 (:5173) |
| `make lint` | 结构与基础质量检查 |
| `make test` | 运行可执行的轻量测试 |
| `make verify` | 冒烟：健康检查链路 |

## 3. 架构边界

```
senses  →  brain  →  limbs (MCP)
              ↘  外部 HTTP API
              ↘  LLM Provider
```

分层约束：

- `senses` 只调用 `brain` 的 HTTP/SSE，禁止直连 MCP / 大模型；对话需登录（JWT 30 分钟）
- `brain` 是唯一编排层：LLM、工具选择、MCP 客户端、SSE 推送
- `limbs` 只提供 MCP 工具与领域能力，不承载对话编排
- 跨工程共享契约放在 `openspec/specs/`，禁止在前端硬编码业务规则

## 4. 编码规范

### brain
- Python 3.11；包结构 `app/{api,agent,tools,mcp,core}`
- 对外路由集中在 `app/api`；Agent 编排在 `app/agent`
- 禁止在 API 层直接拼 Prompt；Prompt 与工具注册走 agent 层
- 配置走环境变量 / `.env`，禁止硬编码密钥

### limbs
- Spring Boot 3.x + Spring AI MCP
- 工具以 `@Tool` / MCP tool 形式暴露，保持幂等、可描述
- 不引入对话状态机

### senses
- Vue 3 + Vite；页面以对话流为主
- SSE 消费 `brain` 的 `/api/chat/stream`
- 移动端优先（H5）；助手气泡支持 Markdown

## 5. 开发闭环

改 → `make lint` → 启动相关服务 → `make verify` → 提交

新能力先写/更新 `openspec/specs/` 或 `openspec/changes/`，再改代码。

## 6. 子目录导航

| 路径 | 职责 |
|------|------|
| `brain/AGENTS.md` | 大脑细节 |
| `limbs/AGENTS.md` | 手脚 MCP 细节 |
| `senses/AGENTS.md` | 感官前端细节 |
| `docs/harness-engineering.md` | Harness 说明 |
| `openspec/specs/agent-qa/spec.md` | 智能问答规格 |
