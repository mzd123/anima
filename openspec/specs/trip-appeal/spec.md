# Spec: trip-appeal

## Purpose

司机对行程扣罚（违约金 / 取消费 / 判责）**发起申诉**。提交后由 reality 平台自动审核，需等待一段时间。编排按异步 MCP 方案 v2：brain 本轮 SSE 挂起并内部轮询，审核终态回到 ReAct 后再回答。`getTask` 不对用户做成查询技能。

## Requirements

### Requirement: Submit appeal then wait for auto review

系统 SHALL 在用户表达发起申诉意图时提交申诉，而不是先查已有申诉结果。

- 原子能力经 limbs MCP 代理 Dubbo `reality.AppealService`
- `submitTripAppeal` SHALL 立刻返回 `taskId`，审核在 reality 后台执行
- brain SHALL 自行轮询 `getAsyncTask`，禁止把 `pending` / `task_id` 交给模型，禁止让模型自己轮询
- 审核完成前本轮 SSE SHALL 保持，并推送「申诉已提交 / 平台自动审核中」

#### Scenario: Driver starts appeal

- WHEN 用户说「刚才那单被扣了违约金，帮我申诉」
- THEN 系统发起申诉，等待平台自动审核结束后再告诉用户通过或驳回

### Requirement: Reality owns progress tables

reality SHALL 持久化：

- `driver_trip` 行程与扣罚
- `trip_appeal` 申诉单（`submitted|reviewing|approved|rejected|failed`）
- `async_task` 任务当前进度（`accepted|working|completed|failed`）
- `async_task_event` 进度流水

状态变更只由 reality 写入。limbs 不建业务表。brain 用 `async_job` 记录本轮等待，不以它作为审核进度源。

#### Scenario: Progress is queryable in reality

- WHEN 申诉已提交且审核尚未结束
- THEN `async_task.status` 为 `accepted` 或 `working`，`trip_appeal.status` 为 `submitted` 或 `reviewing`

### Requirement: Wait timeout is not task failure

满 5 分钟仍无终态时，brain SHALL 回灌 `wait_timeout`，不得把 reality 任务判失败，并禁止模型再次发起申诉。只有 `getTask` 返回 `failed` 才对用户说申诉失败。

### Requirement: Internal poll tools hidden

`submitTripAppeal` 与 `getAsyncTask` SHALL 列入 `INTERNAL_MCP_TOOLS`。外层模型只看见 `trip_appeal` / `tripAppeal`。
