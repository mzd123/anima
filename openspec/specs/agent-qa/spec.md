# Spec: agent-qa

## Purpose

提供面向用户的智能问答能力：用户在 H5 发问，Agent 编排大模型与工具后流式返回答案。

## Requirements

### Requirement: Chat HTTP API

系统 SHALL 提供同步问答接口 `POST /api/chat`，请求体包含 `message`，响应包含 `answer`。

#### Scenario: Simple question

- WHEN 用户发送非空 message
- THEN 返回 200 与非空 answer 字段

### Requirement: Chat SSE Stream

系统 SHALL 提供 SSE 接口 `GET` 或 `POST /api/chat/stream`，以 `text/event-stream` 推送增量 token。

流式过程中，在首包 `thinking`/`token` 之前，SHALL 推送 `status` 事件表达诚实进度（如 `preparing` / `retrieving` / `generating`），避免客户端长时间空白。

#### Scenario: Streaming tokens

- WHEN 客户端订阅 stream
- THEN 至少收到 `token` 事件，并以 `done` 事件结束

#### Scenario: Status before first thinking

- WHEN 一轮流式开始且尚未产出模型思考增量
- THEN 客户端可先收到 `status`（含 `phase` 与可读 `message`），用于 Thought 占位文案

### Requirement: Tooling

Agent SHALL 能调用：

1. 外部 HTTP 接口工具
2. MCP 工具（由 `limbs` 提供）
3. 大模型补全
4. 挂在对话入口上的技能：`refund`、`askCompetitor`、`reviewChange`、`planTrip`、`askLogs`

技能按工具说明被选中。读原始页、提交退款、拉取日志堆栈发生在技能内部，不出现在 chat 的工具列表里。

正式 FAQ/手册知识由百炼文档知识库 Retrieve 注入（见 `openspec/specs/kb-memory/spec.md`），不依赖 `limbs` 本地 FAQ。

#### Scenario: MCP tool available

- WHEN MCP Server 可达且注册了工具
- THEN Agent 在需要时可通过 MCP 客户端调用该工具

### Requirement: Bailian context injection

对话前 `brain` SHALL 尝试召回知识库切片与用户记忆并注入 system；详见 `kb-memory` 规格。

### Requirement: Frontend display

`senses` SHALL 展示用户消息与助手消息，并支持流式追加助手内容。

#### Scenario: H5 conversation

- WHEN 用户发送消息
- THEN 页面追加用户气泡，并以流式方式更新助手气泡

### Requirement: Chat session history

系统 SHALL 以问答 `session_id`（与登录凭证无关）持久化对话，并在进入页面时按该 session 加载历史。

- 同一 `session_id` 在最近活跃 30 分钟内可续聊并加载历史
- 超过 30 分钟未活跃则视为会话结束，下次发问使用新的 `session_id`
- 登录 JWT 过期/刷新不影响问答 `session_id` 的语义（二者独立）

#### Scenario: Reload within active session

- WHEN 用户已登录且本地持有仍在 30 分钟活跃窗口内的 `session_id`
- THEN 页面加载该 session 下的历史消息并继续使用同一 `session_id`

#### Scenario: Session idle timeout

- WHEN 该 session 最近一条消息距今超过 30 分钟
- THEN 历史接口返回空列表且不沿用该 `session_id`；下一轮对话新建 session

### Requirement: Session list and read-only replay

系统 SHALL 提供近 7 天问答会话列表（每项仅展示该 session 首条用户输入），点击后可回放完整历史；从列表进入的会话为只读，不可继续发送。

#### Scenario: Browse last 7 days

- WHEN 用户打开会话列表
- THEN 返回近 7 天内该用户的 session，标题为首条 user 消息摘要

### Requirement: Thinking trace

流式问答 SHALL 推送 `thinking` 事件展示工具调用等思考过程，并写入助手消息 meta，历史回放时一并展示。
