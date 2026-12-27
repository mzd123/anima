# AGENTS.md

> AI 编程宪法与导航地图。保持简洁，控制在 200 行以内。

## 1. 项目概述

Anima 是一个智能问答 Agent 单体仓库（拟人隐喻）：

- **brain**：大脑 — Python 3.11 + FastAPI + LangChain，对话编排 / LLM / 工具 / 知识注入
- **limbs**：手脚 — Spring Boot 3 + Spring AI MCP，对外暴露工具；售卖等经 Dubbo 调 **reality**
- **senses**：感官 — Vue 3 H5，展示问答与感知反馈
- **reality**：真实世界 — 业务域 Dubbo（`reality-api` + `reality-server`），Nacos 注册
- **vault** / **vault-web**：知识金库运营台 — 知识上传与记忆运营（不承载对话）

## 2. 快速命令

| 命令 | 说明 |
|------|------|
| `make setup` | 初始化各端依赖 |
| `make run-mysql` | 启动 MySQL 8.0 并建 anima 库表 |
| `make reset-appeal-demo` | 演示前重置行程申诉种子数据 |
| `make run-nacos` | 启动 Nacos (:8848) |
| `make run-reality` | 启动 reality Dubbo Provider (:8082 / :20880) |
| `make run-brain` | 启动大脑 (:8000) |
| `make run-limbs` | 启动手脚 MCP (:8081) |
| `make run-senses` | 启动感官前端 (:5173) |
| `make run-vault` | 启动运营 API (:8090) |
| `make run-vault-web` | 启动运营前端 (:5174) |
| `make lint` | 结构与基础质量检查 |
| `make test` | 运行可执行的轻量测试 |
| `make verify` | 冒烟：健康检查链路 |

## 3. 架构边界

```
senses → brain → limbs (MCP) → reality (Dubbo / Nacos)
              ↘ 百炼文档知识库 / 记忆库
vault-web → vault → 百炼（运营上传/试检索）
```

分层约束：

- `senses` 只调用 `brain` 的 HTTP/SSE
- `brain` 是唯一对话编排层
- `limbs` 只提供业务 MCP；真实世界能力经 Dubbo 调 `reality`
- `reality`：契约在 `reality/reality-api`，实现在 `reality/reality-server`；注册中心 Nacos（不用 ZK）
- `vault-web` 只调 `vault`
- 跨工程契约放在 `openspec/specs/`

## 4. 编码规范

### brain / limbs / senses
- 同既有约定；limbs Dubbo 消费 `reality-api`，勿引入 ZK

### reality
- 多模块：`reality-api` + `reality-server`
- 应用名 `reality`；HTTP 8082 / Dubbo 20880

### vault
- Spring Boot 3 Web + JDBC；运营上传/检索/记忆；端口 8090

## 5. 开发闭环

改 → `make lint` → 启动相关服务 → `make verify` → 提交

## 6. 子目录导航

| 路径 | 职责 |
|------|------|
| `brain/AGENTS.md` | 大脑细节 |
| `limbs/AGENTS.md` | 手脚 MCP |
| `reality/AGENTS.md` | 真实世界 Dubbo |
| `senses/AGENTS.md` | 感官前端 |
| `vault/AGENTS.md` | 知识运营 API |
| `vault-web/AGENTS.md` | 运营前端 |
| `openspec/specs/product-purchase/spec.md` | 商品售卖规格 |
| `openspec/specs/trip-appeal/spec.md` | 行程判责申诉（异步审核） |
| `openspec/specs/ride-hail/spec.md` | 乘客打车规格 |
| `docs/trip-appeal-case.md` | 按 v2 落地司机发起行程判责申诉 |
| `docs/ride-hail-case.md` | 乘客打车实现细节与流程图 |
| `docs/prompt-injection.md` | 防止 Prompt 注入方案 |
| `docs/multi-user-concurrency.md` | 多人同时使用方案 |
| `docs/stream-resume.md` | 断线续传方案 |
| `docs/rate-limit.md` | 限流方案 |
| `docs/evaluation.md` | 评测方案 |
| `docs/skill-discussion.md` | Skill、MCP 与场景代码的讨论纪要 |
