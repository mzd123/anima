# 异步 MCP 任务方案 v2

> 状态：设计稿，未落地代码。  
> v1 方案与问题见 [async-mcp-task-v1.md](./async-mcp-task-v1.md)。

## 1. 相对 v1 改了什么

v1 让 brain 在**同一轮 SSE / 同一次 ReAct** 里轮询最多 5 分钟，满 5 分钟当失败。

v2 的核心改动：**对话轮次和任务生命周期拆开。** 5 分钟是任务等待上限，不是 SSE 必须挂满的时长。

同时补上 v1 点名的缺口：

| 问题 | v2 对策 |
|------|---------|
| SSE 撑不住 5 分钟 | 等待期心跳；短等窗口后释放 SSE |
| 资源与配额 | 每 session 单任务、全局 waiter 上限、查询合并、进度节流 |
| 体验 | 短任务当轮出结果；长任务给处理中卡片，可回来续看 |
| SSE 心跳 | 每 10–15s 推 `status` / `heartbeat` |
| taskId 落库 | MySQL `async_job`，禁止只放进程内存 |
| 提交幂等 | brain + limbs 共用幂等键，进行中任务不重提 |
| 查询失败重试 | 查询失败 ≠ 任务失败，重试到截止时间 |
| 超时后可续查 | 标 `wait_timeout`，保留 `task_id`，下一轮先查不重提 |
| 轮询不堵事件循环 | `asyncio.Task` + 线程池查 MCP，SSE 循环继续转 |

相对 v1 的行为差异（有意修正）：

- 5 分钟仍未完成：标记 **等待超时** `wait_timeout`，**不把 limbs 任务判死**。只有 `getTask` 返回 `failed` 才是任务失败。
- 原因：v1「满 5 分钟当失败」会在任务稍后成功时诱导用户重提，制造重复任务。

## 2. 架构

```mermaid
sequenceDiagram
  participant UI as senses
  participant Brain as brain
  participant DB as MySQL
  participant Limbs as limbs
  UI->>Brain: SSE 本轮对话
  Brain->>Limbs: submit 幂等
  Limbs-->>Brain: task_id
  Brain->>DB: 落库 job
  loop 短等窗口约20到40秒
    Brain->>UI: heartbeat 与进度
    Brain->>Limbs: getTask
  end
  alt 窗口内完成
    Brain-->>UI: 结果 token 与 done
  else 仍在跑
    Brain-->>UI: 处理中卡片并结束 SSE
    Note over Brain,Limbs: 后台 waiter 继续查到5分钟
    UI->>Brain: 用户再问或点卡片
    Brain->>DB: 读 task_id
    Brain->>Limbs: 续查 不重提
  end
```

分层不变：

- `senses` 只调 `brain`
- `brain` 编排：提交、落库、短等、续查旁路
- `limbs` 提供 `submit` / `getTask`，任务状态可持久、可重启恢复
- 模型只看见最终事实（完成结果 / 处理中 / 真失败），不看见轮询循环

查询工具仍不进模型菜单。

## 3. 针对 SSE

- 短等窗口内，每 10–15s 推心跳，对抗代理空闲超时。
- **短等窗口**建议 20–40s（可配）。窗口内完成：本轮直接出结果，体验接近同步。
- 窗口到了仍 `working`：本轮正常结束，回复「已提交，处理中」，带任务卡；**释放 SSE 和 ReAct**。
- 后台 asyncio waiter 继续按约 10s 查询，直到完成、真失败或满 5 分钟。
- 前端可另开按 `task_id` 的轻量订阅看进度；没有订阅也不丢任务。

心跳只保连接，不代替任务状态。任务状态以库表 + `getTask` 为准。

## 4. 针对资源与配额

- 每 session 同时只允许 1 个 in-flight 任务。
- 全局 waiter 用信号量封顶，避免等待人数把 MCP 打满。
- 同一 `task_id` 的多个订阅者共享一次轮询，不各自打 `getTask`。
- 轮询：`await asyncio.sleep`；MCP 查询进现有线程池，不在事件循环里阻塞 `sleep`。
- 进度节流：状态不变时只心跳，不每 10s 刷一整段 Thought。
- 不把 30 次查询塞进 ReAct 步数。

## 5. 针对体验

- **短任务**：短等窗口内出结果，用户无感异步。
- **长任务**：明确「处理中」+ 任务卡（状态、已等待时长、可点「查看进度」）。
- **离开再回来**：历史消息带任务卡；点卡或说「好了没」走续查旁路，不经过模型重提。
- **满 5 分钟仍未完成**：告知「还在处理，可稍后查看」，保留入口。不说「任务失败」。
- **真失败**：`getTask` 返回 `failed` 后再对用户说失败原因。

## 6. 落库

新表建议 `async_job`，放在 brain 所用 MySQL，与 `chat_message` 同库。

| 字段 | 说明 |
|------|------|
| `task_id` | limbs 返回的任务句柄 |
| `session_id` / `userid` | 归属，续查鉴权 |
| `tool_name` | 提交工具名 |
| `idempotency_key` | userid + session + 工具名 + 业务参数哈希 |
| `status` | `accepted` / `working` / `completed` / `failed` / `wait_timeout` |
| `result_json` / `error` | 终态结果或错误 |
| `created_at` / `deadline_at` / `updated_at` | 绝对截止时间 |

约束：

- 进行中任务对 `idempotency_key` 做唯一索引。
- `wait_timeout` 不是 limbs 终态，仍保留 `task_id` 供续查。
- limbs 侧任务状态也必须可查、可重启恢复。否则 brain 落了 `task_id`，对端丢了任务。

进程启动时扫描未终态 job，恢复 waiter，避免 `--reload` 丢轮询。

## 7. 提交幂等

- brain 调 submit 前计算 `idempotency_key`。
- 已有未终态（含 `wait_timeout` 且尚未取走结果）任务：直接返回旧 `task_id`，不再调 submit。
- limbs submit 同样接受幂等键，防止 brain 重试打出双任务。
- 模型再次 tool_call 同一意图时，包装层拦截为续查。

## 8. 查询失败重试

- `getTask` 网络错误 / 5xx / MCP 超时：记 `poll_error`，退避重试，仍尊重约 10s 量级间隔，直到 `deadline_at`。
- 连续查询失败与任务 `failed` 分状态，避免误杀。
- 仅 `not_found` 且超过宽限，才视为句柄失效。

## 9. 超时后续查

- 到达 5 分钟：job 标 `wait_timeout`，保留 `task_id`。
- 用户下一句：若 session 有未完成或超时未取结果的 job，旁路 `getTask`。
  - 已完成：把结果交给模型组织人话。
  - 仍在跑：继续展示处理中。
  - 真失败：展示失败。
- 存在可续查 job 时，禁止再次 submit。

续查旁路与现有点卡旁路同类：编排层处理，不把轮询交给模型。

## 10. 轮询不堵事件循环

- SSE 主循环在短等窗口内继续跑（现有 `service.py` 已按约 50ms 刷嵌套事件，可同样刷心跳）。
- waiter 作为 `asyncio.Task`，与对话流解耦；对话结束后 waiter 可继续，直到完成 / 真失败 / `wait_timeout`。
- 禁止在 `StructuredTool.invoke` 里 `time.sleep(10)` 循环 5 分钟。

## 11. 状态机

```text
submit 成功
  -> accepted（已落库）
  -> working（短等或后台 waiter）
       -> completed（结果入库，可回对话）
       -> failed（limbs 明确失败）
       -> wait_timeout（满 5 分钟仍 working；任务可能还在跑）
wait_timeout / working
  -> 用户续查
       -> completed / failed / 仍 working
```

对话轮次可以在 `working` 时结束；任务状态机继续走。

## 12. 非目标

- 本稿不实现代码、不改现网 MCP 契约。
- 不把 MCP Tasks 扩展作为 v2 前置条件；若日后客户端与 limbs 都支持 `tasks/get`，可将 `getTask` 换成协议轮询，上面的落库 / 幂等 / 短等 / 续查仍然成立。
- 不让模型自己循环调查询工具。
