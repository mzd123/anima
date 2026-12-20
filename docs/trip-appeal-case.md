# 按 v2 落地司机发起行程判责申诉

> 来源：落地前确认过的方案。v2 通用等待模型见 [async-mcp-task-v2.md](./async-mcp-task-v2.md)。

## 场景

主路径是 **司机发起申诉**，不是去查一笔已经交过的申诉结果。

司机说「刚才那单被扣了违约金，帮我申诉」后：

1. 助手向平台提交申诉
2. 平台自动审核，需要一段时间
3. 审核结束给出通过或驳回
4. 助手再根据终态告诉司机

`getTask` 只是提交之后、brain 内部等待审核进度用的，不对用户做成「查询申诉结果」技能。这正好走 v2：本轮 SSE 挂着，审核没出结果前不结束这一轮。

未指定行程时，reality 取该司机最近一笔可申诉行程。没有可申诉行程则直接失败，不编造已通过。已有进行中的申诉则继续等这一笔，不再重复发起。

演示参数：reality 默认 sleep 约 25 秒模拟自动审核（可配），brain 仍按 v2 每 10 秒查一次、最多等 5 分钟。司机号复用售卖技能的服务端注入。

## 分层职责

- **reality**：真正干活。受理司机发起的申诉，后台自动审核，把开始 / 审核中 / 结束写进自己的表。
- **limbs**：MCP 代理。把 brain 的短调用转成 Dubbo，自己不跑审核、不 sleep、不维护业务进度。
- **brain**：问答编排。维护本轮等待状态（`task_id`、等到哪、是否超时），轮询 limbs，往 SSE 推进度，并用 ping 维持连接。对模型隐藏异步和轮询。
- **senses**：只展示本轮 SSE，不直连 limbs / reality。

brain 的 `async_job` 记的是「这一轮对话等到哪了」。reality 的表记的是「这笔申诉本身办到哪了」。两套都要。

```mermaid
sequenceDiagram
  participant UI as senses
  participant Brain as brain
  participant LLM as ReAct
  participant Limbs as limbs
  participant Reality as reality
  UI->>Brain: SSE 帮我申诉违约金
  Brain->>LLM: 规划
  LLM->>Brain: tripAppeal 发起申诉
  Brain->>Limbs: submitTripAppeal
  Limbs->>Reality: submitTripAppeal
  Reality->>Reality: 受理申诉并开始自动审核
  Reality-->>Brain: accepted plus taskId
  Reality->>Reality: sleep mock 审核中到已出结果
  loop 每10s最多5分钟
    Brain->>UI: 进行中
    Brain->>Limbs: getAsyncTask
    Limbs->>Reality: getTask
  end
  Brain->>LLM: 通过补回或维持扣罚
  LLM-->>UI: 最终回答
```

## 表结构怎么设计和改造

现库共用 `anima`。现有表一律不改字段：[`brain/sql/schema.sql`](../brain/sql/schema.sql) 里的 `user` / `auth_token` / `chat_message` / `kb_document_meta`，以及 [`reality/sql/schema.sql`](../reality/sql/schema.sql) 里的 `vip_sku` / `vip_order` / `vip_driver_active`。申诉是新业务，用新表，不往超级版表上加列。现有对话「退款」夹具也不复用。

改造方式跟项目现状一致：新库靠 `CREATE TABLE IF NOT EXISTS`；已有库再补一份可重复执行的 migrate SQL，启动 MySQL 时一并执行。

### reality：四张新表

写入 [`reality/sql/schema.sql`](../reality/sql/schema.sql)，并新增 [`reality/sql/migrate_trip_appeal.sql`](../reality/sql/migrate_trip_appeal.sql)（内容同样是这些表的 `IF NOT EXISTS` 和种子行程）。[`harness/scripts/start-mysql.sh`](../harness/scripts/start-mysql.sh) 在应用 reality schema 之后执行这份 migrate。Windows 下手工对已有库执行同一份 SQL。

职责拆开：

- `driver_trip`：可申诉的行程与扣罚
- `trip_appeal`：这一笔申诉单
- `async_task`：这次异步任务当前办到哪
- `async_task_event`：进度流水，按时间追加，方便核对开始 / 进行中 / 结束

**1. `driver_trip` 司机行程**

```sql
CREATE TABLE IF NOT EXISTS driver_trip (
  trip_id           VARCHAR(64)     NOT NULL COMMENT '行程单号',
  driver_no         BIGINT          NOT NULL,
  start_addr        VARCHAR(128)    NOT NULL,
  end_addr          VARCHAR(128)    NOT NULL,
  fare              DECIMAL(10,2)   NOT NULL COMMENT '行程收入',
  penalty_amount    DECIMAL(10,2)   NOT NULL DEFAULT 0 COMMENT '违约金/取消费扣罚',
  penalty_reason    VARCHAR(128)    NULL COMMENT '如 司机取消扣违约金',
  status            VARCHAR(32)     NOT NULL COMMENT 'completed|appealing|penalty_reversed|penalty_kept',
  finished_at       DATETIME        NOT NULL,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (trip_id),
  KEY idx_driver_finished (driver_no, finished_at),
  KEY idx_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='司机行程与扣罚';
```

种子：给联调司机号插入一笔已完成、带违约金的行程，例如 `TRIP-DEMO-1001`，扣罚 `20.00`，原因「司机取消扣违约金」，状态 `completed`。`INSERT ... ON DUPLICATE KEY UPDATE` 只保证种子行存在，不在每次启动时把已申诉结果刷回去。

**2. `trip_appeal` 申诉单**

```sql
CREATE TABLE IF NOT EXISTS trip_appeal (
  apply_id          VARCHAR(64)     NOT NULL COMMENT '申诉单号',
  trip_id           VARCHAR(64)     NOT NULL,
  driver_no         BIGINT          NOT NULL,
  userid            VARCHAR(36)     NOT NULL COMMENT '对话用户 UUID',
  reason            VARCHAR(255)    NOT NULL COMMENT '司机申诉理由',
  status            VARCHAR(32)     NOT NULL COMMENT 'submitted|reviewing|approved|rejected|failed',
  result_amount     DECIMAL(10,2)   NULL COMMENT '通过后补回金额',
  result_message    VARCHAR(255)    NULL COMMENT '通过或驳回说明',
  fail_reason       VARCHAR(255)    NULL,
  task_id           VARCHAR(64)     NULL COMMENT '关联 async_task.task_id',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  finished_at       DATETIME        NULL,
  PRIMARY KEY (apply_id),
  UNIQUE KEY uk_trip_open (trip_id),
  KEY idx_driver_created (driver_no, created_at),
  KEY idx_status (status),
  KEY idx_task (task_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='行程判责申诉单';
```

`uk_trip_open (trip_id)` 表示同一行程同时只保留一笔申诉。若产品允许驳回后再申，落地时改成普通索引，由代码限制「未终态不可重复提交」。本演示按「同一行程只申一次」处理。

**3. `async_task` 异步任务当前进度**

```sql
CREATE TABLE IF NOT EXISTS async_task (
  task_id           VARCHAR(64)     NOT NULL COMMENT '任务句柄',
  task_type         VARCHAR(32)     NOT NULL COMMENT 'trip_appeal',
  biz_id            VARCHAR(64)     NOT NULL COMMENT '业务单号，申诉时=apply_id',
  driver_no         BIGINT          NOT NULL,
  userid            VARCHAR(36)     NOT NULL,
  idempotency_key   VARCHAR(128)    NOT NULL COMMENT '同一意图未终态不重复开任务',
  status            VARCHAR(32)     NOT NULL COMMENT 'accepted|working|completed|failed',
  progress          VARCHAR(32)     NOT NULL COMMENT 'accepted|reviewing|approved|rejected|failed',
  result_json       JSON            NULL COMMENT '终态结果，如 trip_id/approved/result_amount',
  error             VARCHAR(512)    NULL,
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  started_at        DATETIME        NULL COMMENT '进入 working 的时间',
  finished_at       DATETIME        NULL COMMENT 'completed/failed 时间',
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (task_id),
  UNIQUE KEY uk_idempotency (idempotency_key),
  KEY idx_biz (task_type, biz_id),
  KEY idx_driver_status (driver_no, status),
  KEY idx_status_updated (status, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='reality 异步任务';
```

**4. `async_task_event` 进度流水**

```sql
CREATE TABLE IF NOT EXISTS async_task_event (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id         VARCHAR(64)     NOT NULL,
  apply_id        VARCHAR(64)     NOT NULL,
  from_status     VARCHAR(32)     NULL,
  to_status       VARCHAR(32)     NOT NULL COMMENT 'submitted|reviewing|approved|rejected|failed',
  message         VARCHAR(255)    NOT NULL COMMENT '已受理|复核中|申诉通过|申诉驳回|失败原因',
  created_at      DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY idx_task_created (task_id, created_at),
  KEY idx_apply_created (apply_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='异步任务进度流水';
```

一次申诉的写库顺序，全部由 reality 完成：

1. 提交：定位可申诉行程。没有、已在申诉中、或已有终态申诉，则直接失败。否则把 `driver_trip.status=appealing`，插入 `trip_appeal.status=submitted`，插入 `async_task.status=accepted, progress=accepted`，追加 event「已受理」
2. 平台开始自动审核：`async_task.status=working, progress=reviewing, started_at=now`，`trip_appeal.status=reviewing`，追加 event「自动审核中」
3. sleep mock 审核结束后：演示默认通过。`async_task.status=completed, progress=approved`，`trip_appeal.status=approved` 并写补回金额，`driver_trip.status=penalty_reversed`，追加 event「申诉通过，违约金已补回」
4. 驳回或失败：申诉单落到 `rejected` / `failed`，行程回到可展示的扣罚结果 `penalty_kept` 或保持原扣罚，追加对应 event

`getTask` 只读 `async_task` 当前行，必要时带上申诉单和行程扣罚。limbs 和 brain 都不改这四张表。

幂等：`idempotency_key` 建议 `driver_no + trip_appeal + trip_id` 的哈希。未终态重复提交返回旧 `task_id`。

重启恢复：reality 启动时扫 `async_task.status in (accepted, working)`，继续 sleep 跑完，或按策略失败并把行程从 `appealing` 恢复。进度以库为准。

### brain：一张新表，现有问答表不动

写入 [`brain/sql/schema.sql`](../brain/sql/schema.sql)，并新增 [`brain/sql/migrate_async_job.sql`](../brain/sql/migrate_async_job.sql)。`chat_message` 继续记问答正文；本轮等到哪了记在 `async_job`。

```sql
CREATE TABLE IF NOT EXISTS async_job (
  id                BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  task_id           VARCHAR(64)     NOT NULL COMMENT 'reality 返回的任务句柄',
  userid            VARCHAR(36)     NOT NULL,
  session_id        VARCHAR(64)     NOT NULL,
  turn_id           VARCHAR(64)     NOT NULL,
  tool_name         VARCHAR(64)     NOT NULL COMMENT 'tripAppeal',
  idempotency_key   VARCHAR(128)    NOT NULL,
  status            VARCHAR(32)     NOT NULL COMMENT 'accepted|working|completed|failed|wait_timeout',
  last_progress     VARCHAR(32)     NULL COMMENT '最近一次从 reality 查到的 progress',
  result_json       JSON            NULL,
  error             VARCHAR(512)    NULL,
  run_checkpoint    JSON            NULL COMMENT '未完成 ReAct 的消息与 pending tool_call',
  created_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP,
  deadline_at       DATETIME        NOT NULL COMMENT '本轮等待截止，提交时刻+5分钟',
  updated_at        DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_task (task_id),
  UNIQUE KEY uk_session_idem (session_id, idempotency_key),
  KEY idx_session_status (session_id, status),
  KEY idx_user_created (userid, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='brain 本轮异步等待';
```

brain 每次 `getTask` 成功后，把 reality 的 `status/progress` 同步到 `async_job.last_progress`。申诉是否通过，仍以 reality 为准；`wait_timeout` 只表示这一轮没等到，不改 reality 任务。

### limbs

不建表。limbs 不存行程和申诉进度。

## 分层落地

### reality：业务和进度都落库

新增 Dubbo 契约 `AppealService`：`submitTripAppeal` / `getTask`。实现按上一节写四张表。

- `submitTripAppeal` 是发起申诉：立刻落库并返回 `taskId`，后台线程 sleep 模拟平台自动审核；**状态只由 reality 更新**。
- `getTask` 只给 brain 在发起之后等待审核进度，不单独做成用户查询技能。
- 同一 `idempotency_key` 未终态则返回旧 `taskId`。
- 进程重启后能从库里读到进度；若任务停在 `working`，启动时继续跑完或失败回滚行程状态，不能只放内存。

不复用 `vip_*` 表，也不走超级版售卖或对话退款夹具。

### limbs：只做 MCP 代理

- MCP：`submitTripAppeal(driverNo, tripId, reason)`、`getAsyncTask(taskId)`，内部 Dubbo 调 reality。`tripId` 可空，空则由 reality 取最近可申诉行程。
- [`DubboConsumerConfig`](../limbs/src/main/java/com/anima/mcp/dubbo/DubboConsumerConfig.java) 目前只引用了 `SuperVipService`，需要同时引用 `AppealService`。
- Dubbo timeout 保持秒级；`getTask` 只读当前库状态，禁止在查询里 sleep。
- REST 兜底 [`ToolRestController`](../limbs/src/main/java/com/anima/mcp/tools/ToolRestController.java) 同步加上这两个工具。

### brain：问答等待状态 + SSE / ping

对齐现有技能形态（文档手册 + 状态机工具），业务是行程申诉：

- 手册 [`brain/skills/trip-appeal/SKILL.md`](../brain/skills/trip-appeal/SKILL.md)
- 工具 `tripAppeal`：内部 submit，自己查 `getAsyncTask`，终态才把结果当 ToolMessage 还给 ReAct。
- `submitTripAppeal` / `getAsyncTask` 进 [`INTERNAL_MCP_TOOLS`](../brain/app/agent/skills.py)，外层菜单看不到，禁止把 `pending` 回给模型。
- 等待用 `await asyncio.sleep`，MCP 查询 `asyncio.to_thread`，避免堵事件循环；同时评估 [`_ASYNC_POOL` 只有 4 工人](../brain/app/mcp/client.py)。
- 等待中经 nested trace / action 推「申诉已提交 → 平台自动审核中」；[`astream_chat`](../brain/app/agent/service.py) 已有 50ms 刷轨迹循环。[`EventSourceResponse`](../brain/app/api/chat.py) 默认 15s ping，继续作空闲保活。
- 表 `async_job` 按上一节建表。这是问答侧等待状态，申诉办到哪了仍读 reality。
- 超时：满 5 分钟回灌 `wait_timeout`，不把 reality 任务判死；只有 `getTask=failed` 才说申诉失败。
- 同一 session 未终态任务则继续等旧 `task_id`，不再 submit。
- 路由必须接入申诉意图，关键词用「申诉 / 违约金 / 判责 / 扣费不服」，避免误伤现有「退款 / 超级版 / 报修」：改 [`intent_discriminator.py`](../brain/app/agent/intent_discriminator.py)、[`active_task_state.py`](../brain/app/agent/active_task_state.py)、[`orchestrator.py`](../brain/app/agent/orchestrator.py)、[`skill_router.py`](../brain/app/agent/skill_router.py)、[`task_planner.py`](../brain/app/agent/task_planner.py)。司机号服务端注入，禁止向用户索要。

### senses

继续消费本轮 SSE。前端 [`chat.js`](../senses/src/api/chat.js) 会忽略无 `data` 的 ping 注释帧；进度走现有 `action`/`status`。动作区能看到「申诉已提交，平台自动审核中」。

### 契约与导航

- 新增 [`openspec/specs/trip-appeal/spec.md`](../openspec/specs/trip-appeal/spec.md)
- [`AGENTS.md`](../AGENTS.md) 规格表补一条；[`README.md`](../README.md) 补一句行程申诉能力
- [`reality/AGENTS.md`](../reality/AGENTS.md) 补行程/申诉表和 `AppealService`
- **不改** [`docs/async-mcp-task-v2.md`](./async-mcp-task-v2.md)

## 验证

1. 建表并写入行程种子后重启 reality / limbs / brain。
2. 对话「刚才那单被扣了违约金，帮我申诉」：这是发起申诉。动作区能看到已提交与自动审核中，约 25 秒后给出通过或驳回，本轮才 `done`。用户侧没有单独的「查申诉结果」入口。
3. 查 `driver_trip` / `trip_appeal` / `async_task` / `async_task_event`，能看到行程、申诉单和任务从开始 → 进行中 → 结束，以及对应流水。brain 的 `async_job` 能对上同一个 `task_id`。
4. 没有可申诉行程：reality 直接失败，模型不说已通过。
5. 等待中不把 `task_id` 交给模型，也不出现模型自己 `getAsyncTask`。
6. `make lint`、现有 brain pytest；补路由/技能单测。

## 落地后要核对的实现问题

- LangGraph 调工具时 `anext` 会卡住，进度只能靠 50ms 刷 nested 队列；若技能在 `in_lc_tool()` 为真时不推 nested，前端会长时间无动作。
- MCP 客户端每次调用新建 session，10 秒一次查询成本偏高；4 工人线程池在并发查询时可能先堵住。
- v2 第 8 节「SSE 中途断开后继续 ReAct」在现网没有 run 事件日志；本次至少保证断开不取消 reality 任务、两边表状态还在，完整续跑可能做不全。
- 申诉意图若没接入完整路由链，会掉进知识/闲聊，模型空口说已通过。
- 「申诉」和现有「退款」都可能带扣费口语，路由要把行程判责从退款夹具里分开。
- uvicorn `--reload`、reality 重启后，内存 waiter 与后台 sleep 线程会丢，必须靠库表恢复，行程 `appealing` 状态也不能丢。
- 同步 `POST /api/chat` 若也走该工具，可能把整段 HTTP 堵到复核结束。
