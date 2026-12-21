# 断线续传方案

> 状态：设计稿，未落地代码。  
> 相关：[多人并发](./multi-user-concurrency.md)、[限流](./rate-limit.md)、[评测](./evaluation.md)、[异步 MCP 任务 v2](./async-mcp-task-v2.md)、[异步 MCP 任务 v3](./async-mcp-task-v3.md)、[行程申诉案例](./trip-appeal-case.md)。

本文解决：一轮对话进行到一半，SSE 断开、页面刷新或短暂断网之后，还能接回**同一轮**，把已产生的进度和最终回答补齐。

和 v3 的关系：v3 要解决高并发全长任务，主路径改成短轮询、尽快释放连接。本稿不替换当前 `POST /api/chat/stream`，只补「这一轮断了还能接上」。事件日志和 `seq` 与 v3 兼容，以后若上 v3，可以继续用同一套 run 存储。

## 1. 要解决什么

用户侧看到的故障：

- 申诉审核要等二十多秒，中途刷新，页面只剩空白或旧历史
- 网络闪断后，前端报错，但后台可能还在跑
- 关页再打开，不知道刚才那轮成功了没有

服务端真实情况：

- 当前 SSE 事件只活在这一次 HTTP 连接里
- 回答要等整轮结束才写入 `chat_message`
- 申诉任务在 reality 会继续，brain 的等待和 ReAct 却绑在已断开的请求上

目标：

- 每轮有稳定的 `run_id`
- 事件带单调 `seq`，生成一条就落一条
- 客户端带着最后收到的 `seq` 重连，只补没看到的事件
- 断开不取消 reality 上的任务
- 同一轮最终只落一份问答历史

非目标：

- 不在本文把主路径改成 v3 短轮询
- 不做系统推送、不做关页后的手机通知
- 不把「用户再问一句好了没」当成续传；那是新一轮，只能查旧任务，接不回断开的 ReAct 轨迹

## 2. 先看图：现在断了会怎样，改完怎么接

### 2.1 现在：生成和这条 SSE 绑在一起

```mermaid
sequenceDiagram
  participant UI as senses
  participant Brain as brain
  participant Reality as reality

  UI->>Brain: POST /api/chat/stream
  Brain-->>UI: session / status / action
  Brain->>Reality: 提交申诉并等待
  UI--xBrain: 刷新或断网
  Note over Brain: 生成器可能被取消
  Note over UI: 只能再拉 history
  Note over Reality: 审核仍可能继续
  UI->>Brain: GET /api/chat/history
  Brain-->>UI: 没有进行中的半截回答
```

### 2.2 改完：生成写日志，连接只负责读日志

```mermaid
flowchart LR
  start[POST 发起一轮] --> run[创建 agent_run]
  run --> worker[后台继续跑 ReAct / 等待]
  worker --> log[(agent_run_event 按 seq 追加)]
  live[当前 SSE 连接] --> log
  live --> ui[senses 直播]
  ui -.->|断开| resume[GET 补事件 after seq]
  resume --> log
  resume --> ui
  worker --> done[完成后写 chat_message]
```

原则：

- 生成与推送分开：没人看，事件也要写
- 推送失败只影响这一次连接，不影响 run
- 重连是读日志，不是把 ReAct 从头再跑一遍
- 只有 checkpoint 显示「工具还没回灌、等待被进程重启打断」时，才从 checkpoint 续跑 Worker

### 2.3 刷新后续上同一轮

```mermaid
sequenceDiagram
  participant UI as senses
  participant Brain as brain
  participant DB as MySQL
  participant Reality as reality

  UI->>Brain: POST /api/chat/stream
  Brain->>DB: 创建 agent_run
  Brain-->>UI: session + run_id + seq
  Brain->>Reality: 申诉任务继续跑
  Brain->>DB: 每条事件带 seq 落库
  Brain-->>UI: seq 事件
  UI--xBrain: 刷新或断网
  UI->>Brain: GET current run
  UI->>Brain: GET /api/runs/{run_id}/events?after=seq
  Brain->>DB: 校验 userid 后读后续事件
  Brain-->>UI: 补齐进行中与最终回答
  Brain->>DB: run 完成后写 chat_message
```

## 3. 现状与缺口

### 3.1 事件不落库

[`brain/app/api/chat.py`](../brain/app/api/chat.py) 的 `chat_stream` 把 `astream_chat` 产出的 dict 立刻转成 SSE：`session` / `status` / `thinking` / `action` / `token` / `options` / `done`。连接一断，这些帧就没了。事件里也没有 `seq`，更没有 SSE 的 `id:` 字段。

前端 [`senses/src/api/chat.js`](../senses/src/api/chat.js) 用 `fetch` + `ReadableStream` 读字节。没有 `EventSource`，也没有 `Last-Event-ID`。刷新后只能调 `GET /api/chat/history`。

### 3.2 历史只在收尾写入

[`astream_chat`](../brain/app/agent/service.py) 在 Phase 5 才 `_persist` 用户问题和助手回答。断开若发生在收尾前：

- 前端没收到完整 token
- 库里可能没有这一轮 assistant 行
- 用户再进会话，看不到进行中的审核，也看不到半截回答

同步 `POST /api/chat` 同样等整轮结束才返回。

### 3.3 checkpoint 字段闲置

[`brain/sql/schema.sql`](../brain/sql/schema.sql) 的 `async_job.run_checkpoint` 注释是「未完成 ReAct 的消息与 pending tool_call」。[`async_job.py`](../brain/app/db/async_job.py) 没有读写该字段。

申诉等待期间若 brain 重启：

- reality 能恢复审核任务
- `async_job` 还留着 `task_id`
- 断开的那一轮 ReAct 没有 checkpoint，无法从「工具尚未返回」继续

### 3.4 申诉任务和对话轮次已经拆开一半

按 v2 落地后：

- reality 的 `async_task` 是审核真相
- brain 内部轮询 `getAsyncTask`
- 同一 session 再进申诉技能时，可以接着查未完成的 `task_id`

这保证任务不丢，保证不了「刚才那轮的 Thought、进行中步骤、最终打字」能续上。用户只能新开一轮再问。

### 3.5 前端没有 run 状态

senses 保存 `session_id`。一轮开始后若刷新，只能拉历史。历史接口在会话仍活跃时可读，但进行中的 run 不在历史里。本地也没有保存最后收到的事件序号。

### 3.6 生成器生命周期绑在 HTTP 请求上

FastAPI / Starlette 在客户端断开后，通常会取消正在迭代的响应生成器。当前 `chat_stream` 直接 `async for evt in astream_chat(...)`。连接一断，这一轮编排也可能一起停掉。即便 reality 上的审核还在跑，brain 这边的等待和后续打字也接不回去。

## 4. 业界具体怎么做断线续传

聊天和 LLM 流式输出，业界已经形成比较稳定的分层。可以按阶段理解，避免一上来就上最重的架构。

### 4.1 第一阶段：直连 SSE

演示和单机最常见：

1. 调模型
2. 把增量直接写成 SSE 推给浏览器
3. 断开就结束

优点是延迟低、实现短。缺点是：刷新即丢、进程重启即丢、生成和这一次连接同生共死。Anima 现在就在这一阶段。

### 4.2 第二阶段：生成和投递分开，中间放一份可重放日志

生产环境的标准形状是：

```text
模型 / Agent 产出事件
        ↓
   追加到事件日志（带序号）
        ↓
   连接从某个序号开始读，再跟着新事件走
```

日志可以是：

| 存储 | 适合什么时候 | 特点 |
|------|----------------|------|
| MySQL 表 `(run_id, seq)` | 已有 MySQL、并发还不大 | 实现直接，和业务库一起备份 |
| Redis Streams | 多实例、要低延迟追事件 | `XADD` 追加，`XREAD` 从上次 ID 继续 |
| 专业推送通道 | 连接数很大、要跨设备同步 | 运维更重，超出当前项目范围 |

无论用哪一种，关键都是同一句话：**先写入日志，再推给当前连接**。没人看时，日志照样增长。

### 4.3 SSE 自带的续传约定

SSE 规范里，服务器可以给每条事件加：

```text
id: 12
event: token
data: {"content":"你好"}
```

浏览器原生 `EventSource` 断线后会自动重连，并带上请求头 `Last-Event-ID: 12`。服务器从 13 开始补。

Anima 前端用的是 `fetch` POST，因为要带 JSON 正文和登录头。`EventSource` 只能 GET，也不能方便地带自定义 Header。所以：

- 直播继续用现在的 POST SSE
- 续传用单独的 GET 接口，由前端自己记住最后 `seq`
- 若以后补事件也改成 GET SSE，可以加上 `id:` 字段，但前端仍要自己处理，因为当前不是 `EventSource`

不要假设「改成 SSE 就自动能续传」。`Last-Event-ID` 只解决重连时告诉服务器从哪继续；服务器必须自己保存历史事件，否则没有东西可补。

### 4.4 三种断开策略

产品要先选定断开之后后台怎么办：

| 策略 | 行为 | 适合 |
|------|------|------|
| 一直做完 | 断开后继续生成到结束 | 刷新、闪断、长任务等待 |
| 宽限几秒 | 短时间没人看就取消 | 普通闲聊，节省 token |
| 立刻取消 | 连接断就停 | 演示最省，体验最差 |

Anima 有申诉等待，默认应选「一直做完」。用户明确点取消时再停等待。关页、刷新、断网都不等于取消。

### 4.5 刷新和换设备

只靠内存里的连接状态，刷新后页面什么都不记得。业界做法是：

1. 服务端保存「这个会话当前有没有未完成的 run」
2. 页面打开时先问 current run
3. 有未完成 run，就从 `seq = 0` 或本地记下的 seq 把事件重放一遍
4. 已完成的轮次走历史接口

第二个标签页、另一台电脑打开同一会话，走同一套读取，不重新生成。

### 4.6 和 v3 短轮询的关系

长 SSE 会占住连接。人一多，连接数约等于正在等待的人数。v3 的做法是：发起后尽快结束长连接，页面每隔几秒用普通 HTTP 拉新事件。

续传和短轮询共用同一份事件日志：

- 本稿：直播仍走 SSE，断开后用 GET 补
- v3：直播也改成短轮询

先把 `run_id + seq + 事件表` 建起来，后面换投递方式时不用推倒重来。

### 4.7 进程重启后续跑

事件日志只能补「已经产生的进度」。进程死掉时，正在跑的 ReAct 还要靠 checkpoint：

- 记下消息列表、尚未返回的 tool_call、正在等的 `task_id`
- 新进程启动后扫描未完成 run
- 能恢复的继续跑，不能恢复的明确告诉用户「刚才中断，请再问一次」
- 已经提交到 reality 的申诉禁止自动再 submit 一次

这和消息队列里的「至少一次投递 + 业务幂等」是同一类问题：恢复可以重试查询，不可以重试已经受理的提交。

## 5. 存储

都放 brain 所用 MySQL。当前并发规模下，先用数据库表，不必先引入 Redis。

### 5.1 `agent_run`

```sql
CREATE TABLE IF NOT EXISTS agent_run (
  run_id         VARCHAR(64)  NOT NULL,
  userid         VARCHAR(36)  NOT NULL,
  session_id     VARCHAR(64)  NOT NULL,
  turn_id        VARCHAR(64)  NOT NULL,
  status         VARCHAR(32)  NOT NULL COMMENT 'running|waiting_job|completed|failed|cancelled',
  last_seq       INT UNSIGNED NOT NULL DEFAULT 0,
  checkpoint     JSON         NULL COMMENT '消息列表、pending tool_call、当前等待的 task_id',
  error          VARCHAR(512) NULL,
  created_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  finished_at    DATETIME     NULL,
  PRIMARY KEY (run_id),
  KEY idx_session_status (session_id, status),
  KEY idx_user_created (userid, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='一轮对话的可续跑执行';
```

`turn_id` 继续给 `chat_message` 用。`run_id` 给续传用。可以相同，也可以 `run_id = turn_id`，文档按两个名字写职责，落地时允许合成一个字段，但对外事件里两个都带上，避免前端和历史表各说各话。

同一 `session_id` 同时只允许一条 `running` / `waiting_job`。可用应用层检查加事务，必要时再加约束，与多人方案的会话互斥共用。

### 5.2 `agent_run_event`

```sql
CREATE TABLE IF NOT EXISTS agent_run_event (
  run_id      VARCHAR(64)  NOT NULL,
  seq         INT UNSIGNED NOT NULL,
  type        VARCHAR(32)  NOT NULL COMMENT 'session|status|thinking|action|token|options|done|error',
  payload     JSON         NOT NULL,
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (run_id, seq)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='一轮对话的可重放事件';
```

`seq` 从 1 递增。同一 run 内禁止空洞。`thinking` / `token` 可以按小片写，也可以合并成较短批次再写，但对外 `seq` 必须能让前端按序拼接，不能补事件后出现重复段落。建议：对前端可见的每一帧对应一个 `seq`；落库频率可以每帧或每 200ms 一批，一批内仍逐条编号。

### 5.3 和现有表的分工

| 表 | 职责 |
|----|------|
| `agent_run` / `agent_run_event` | 这一轮执行到哪、事件如何重放 |
| `chat_message` | 轮次完成后的问答历史，供侧栏回放 |
| `async_job` | 本轮等待哪个 `task_id` |
| reality `async_task` | 申诉审核真相 |

`async_job.run_checkpoint` 可逐步迁到 `agent_run.checkpoint`。迁移完成前，两边不要各写一份互相矛盾的 checkpoint。推荐以 `agent_run` 为准，`async_job` 只保留任务等待字段。

事件保留到 run 结束后至少 24 小时，便于刷新补齐。过期清理不影响 `chat_message`。

### 5.4 run 状态怎么转

```mermaid
stateDiagram-v2
  [*] --> running: 创建 run
  running --> waiting_job: 申诉进入等待
  waiting_job --> running: 审核终态回灌
  running --> completed: 写出 done
  waiting_job --> completed: 等待结束并回答完毕
  running --> failed: 不可恢复错误
  waiting_job --> failed: 重启后无法续跑
  running --> cancelled: 用户明确取消
  waiting_job --> cancelled: 用户停止等待
```

`completed` / `failed` / `cancelled` 都是终态。终态 run 不再生成新事件，只允许按 seq 读取已有事件，直到过期清理。

## 6. 接口

### 6.1 开始一轮

`POST /api/chat/stream` 保持不变，作为发起入口。

首包 `session` 事件增加：

```json
{
  "session_id": "...",
  "turn_id": "...",
  "run_id": "...",
  "seq": 1
}
```

后续每条 SSE 的 data 都带 `seq`。现有字段保留，旧前端忽略新字段仍能显示直播；续传能力需要新前端配合。

同一 `userid + session_id` 已有 `running` / `waiting_job` 的 run：不新开一轮，返回 `409` 和已有 `run_id`，让前端去续传。这与多人方案的会话互斥一致。

### 6.2 补事件

```http
GET /api/runs/{run_id}/events?after=12
Authorization: Bearer <token>
```

规则：

- 必须登录，且 `agent_run.userid` 等于当前用户
- 只返回 `seq > after` 的事件，按 `seq` 升序
- 响应可以是 JSON 数组，便于刷新后一次补齐；也可以是短 SSE，补完已有事件后若 run 仍在进行，继续等到新事件或超时
- 推荐默认 JSON：刷新场景一次拉完更简单。直播仍走原来的 POST SSE
- 若 run 仍在进行，前端按 1 到 2 秒再拉一次，直到 `done` / `error`。这是续传期间的短轮询，不是把主路径改成 v3

JSON 示例：

```json
{
  "run_id": "...",
  "status": "waiting_job",
  "last_seq": 18,
  "events": [
    {"seq": 13, "type": "action", "payload": {"content": "平台自动审核中", "seg": 1}}
  ]
}
```

若客户端 `after` 已经等于 `last_seq` 且 run 已结束，返回空数组和 `completed`。

### 6.3 查询当前 run

```http
GET /api/chat/runs/current?session_id=...
```

用于刷新后前端只记得 `session_id`、丢了内存里的 `run_id`。返回该会话最近一条未完成 run；没有则返回空。必须校验会话归属。

### 6.4 取消

```http
POST /api/runs/{run_id}/cancel
```

仅当产品提供「取消等待」按钮时使用。关页、刷新、断网都不走取消。取消后：

- run 标 `cancelled`
- brain 停止等待和后续 ReAct
- reality 申诉任务默认继续跑，因为平台审核已经受理；前端文案写明「已停止等待，申诉可能仍在审核」
- 禁止模型因此再次 submit

## 7. 服务端执行

### 7.1 直播路径

`astream_chat` 每产出一条事件：

1. 分配下一个 `seq`
2. 写入 `agent_run_event`
3. 更新 `agent_run.last_seq`
4. 再 yield 给当前 SSE

写库失败要记错误。直播可以继续，但续传会缺事件，应把 run 标为需要修复，而不是假装可续。

`thinking` / `token` 很碎。允许在内存合并 50 到 100 毫秒再落库，与现有约 50ms 刷 nested 轨迹的节奏接近。合并后仍按片段编号，前端拼接结果要和直播一致。

### 7.2 断开时

检测 SSE 发送失败或客户端取消：

- 不取消后台中的本轮任务。默认定义：断开只停止推送
- 本轮继续跑到完成、失败或等待超时
- 完成后照常 `_persist` 到 `chat_message`，run 标 `completed`
- 申诉等待继续查 `getAsyncTask`

落地时要把「对话执行」从「SSE 发送」拆开：执行放到独立 task，SSE 只订阅已编号事件。否则一断开，执行 task 也会被取消，续传无从谈起。

独立 task 的异常不能没人收。run 失败时写一条 `error` 事件，并把状态标成 `failed`。

### 7.3 checkpoint 与重启

在这些点写 `agent_run.checkpoint`：

- 路由完成、即将进入 ReAct
- 模型发出 tool_call，工具尚未返回
- 申诉进入内部等待，已有 `task_id`
- 工具结果已回灌，准备继续规划

brain 启动时扫描 `running` / `waiting_job`：

- 若 checkpoint 停在等待 `task_id`：恢复 waiter，继续查 reality，把后续事件写入同一 `run_id`
- 若 checkpoint 停在普通 ReAct 且原进程已死：能从 checkpoint 恢复则恢复；不能恢复则标 `failed`，写一条对用户可见的 error 事件「刚才的回答中断，请再问一次」，禁止自动重新 submit 申诉
- 已 `completed` 的 run 不重跑

多 worker 时，恢复扫描要加一把进程间锁，避免两个 worker 同时把同一条未完成 run 拉起来跑两遍。

### 7.4 完成后的历史

run 完成后写 `chat_message`，与现在一致。history 接口继续回放已完成轮次。若用户刷新时 run 还在进行，前端先拉 current run 并补事件，不要只靠 history。

进行中的 user 消息可以提前写入 `chat_message`，避免刷新后连自己刚问的话都看不见。assistant 行仍等最终答案；进行中内容以 run 事件为准。若提前写了 user 行，收尾时不要再插一条重复 user 行。

## 8. 前端

改 [`senses/src/api/chat.js`](../senses/src/api/chat.js) 与 [`senses/src/App.vue`](../senses/src/App.vue)：

1. 收到首包后把 `run_id`、最后 `seq` 存到 `sessionStorage`
2. 直播过程中每处理一条事件就更新 `seq`
3. `fetch` 失败或页面重新打开：先 `GET current run`，再 `GET events?after=seq`
4. 补事件时复用现有 `onStatus` / `onThinking` / `onAction` / `onToken` / `onOptions` / `onDone`
5. 按 `seq` 去重，直播和补齐重叠时不出现两段相同正文
6. run 仍为 `waiting_job` 或 `running` 时继续短拉，直到 `done`
7. ping 注释帧仍然接收并丢弃，不占 `seq`
8. 补回来的助手文本仍走 Markdown 清洗，见注入方案

历史只读回放不走续传。侧栏点进旧会话，仍用 history。

`sessionStorage` 只在当前标签页有效。刷新能续上；新开标签或换浏览器时，靠 `GET current run` 找回，不依赖本地 seq。

## 9. 和申诉等待的配合

申诉是最容易断线的路径，因为 SSE 会挂几十秒。

- `tripAppeal` 进入等待时，run 标 `waiting_job`，checkpoint 写下 `task_id`
- 进行中 action 事件照常编号落库，刷新后能看到「平台自动审核中」
- 审核完成后，终态回灌 ReAct，后续 token 继续写入同一 run
- `wait_timeout` 也是本轮终态事件，不是连接错误
- 重连补齐时仍然不把 `task_id` 推给前端

reality 审核与 brain 连接无关。续传只保证对话轮次接得上。

## 10. 落地时会碰到的问题

### 10.1 客户端一断开，服务端生成器被取消

这是 FastAPI SSE 最常见的坑。看起来像「前端刷新后后台也停了」。  
**业界做法**：请求处理函数只负责订阅；真正跑 Agent 的 task 在请求之外。断开时取消订阅，保留执行 task。

### 10.2 用了 fetch，就没有自动 Last-Event-ID

有人会以为「SSE 天生能续传」。原生自动重连只属于 `EventSource`。  
**业界做法**：前端自己保存 seq；重连走补事件接口。若继续用 fetch 读直播流，断开后不要指望浏览器自动带上上次 ID。

### 10.3 直播和补齐重叠，页面出现两段相同的字

刷新瞬间，旧连接可能还吐出几帧，新请求又把这些帧补回来。  
**业界做法**：前端只接受「大于当前已展示 seq」的事件。服务端保证同一 seq 的 payload 不变。

### 10.4 token 事件太碎，每字写一次库

一轮回答可能有几百个 token 事件。每条都 INSERT，数据库会抖，续传接口也会一次拉回很大数组。  
**业界做法**：50 到 200 毫秒合并成一小段再编号落库。前端按段拼接。不要合并到跨类型，例如不要把 thinking 和 token 写进同一条。

### 10.5 写库成功和推送成功不是一回事

先推后写时，用户已经看见的字，刷新后可能补不回来。先写后推时，用户可能短暂看不到，但刷新能补齐。  
**业界做法**：先写日志，再推送。推送失败可以丢，日志不能丢。

### 10.6 反向代理把长 SSE 切断

Nginx 一类代理默认可能在 60 秒无数据时断开。申诉等待期间如果长时间不推事件，连接会被中间设备掐掉。  
**业界做法**：定期发送注释心跳，例如 `: ping`。心跳不占 `seq`。同时把代理的读超时调到大于心跳间隔。续传方案要假定连接随时可能被中间设备断开。

### 10.7 多实例时，重连打到另一台机器

事件如果只放在原进程内存里，重连到另一实例就什么都没有。  
**业界做法**：事件进共享存储。当前用 MySQL 即可。以后若上多实例，不必做粘性会话，因为任何实例都能按 `run_id` 读同一份日志。

### 10.8 重启后续跑，把申诉又提交了一次

恢复逻辑如果从「用户原话」整轮重跑，可能再次 `submitTripAppeal`。  
**业界做法**：checkpoint 里只要已有 `task_id`，恢复后只查询、不提交。reality 和 `async_job` 的幂等键继续生效。恢复失败就明确报错，让用户再问，由技能去查已有任务。

### 10.9 补事件接口被拿来读别人的进度

`run_id` 会出现在前端和日志里。  
**业界做法**：每次补事件都校验登录用户等于 `agent_run.userid`。失败返回 404 或 403，不返回事件内容。

### 10.10 进行中刷新，历史接口和续传接口各画一遍

前端若同时把 history 里的半截内容和 run 事件画出来，会重复。  
**业界做法**：有未完成 run 时，进行中这一轮只信 run 事件；history 只负责已完成轮次。提前写入的 user 行可以显示，assistant 行等 run 完成后再以历史为准。

### 10.11 用户以为刷新等于取消

有人刷新是想停掉申诉。若后台继续跑，结果稍后仍会写进历史。  
**业界做法**：文案区分「刷新后继续看进度」和「取消等待」。取消走单独按钮。默认刷新后续上。

## 11. 涉及文件

| 位置 | 改什么 |
|------|--------|
| [`brain/sql/schema.sql`](../brain/sql/schema.sql) 与 migrate | `agent_run`、`agent_run_event` |
| 新增 `brain/app/db/agent_run.py` | run 与事件读写 |
| [`brain/app/agent/service.py`](../brain/app/agent/service.py) | 执行与 SSE 发送拆开；事件先落库 |
| [`brain/app/api/chat.py`](../brain/app/api/chat.py) | 首包带 `run_id`/`seq`；补事件与 current 接口 |
| [`brain/app/db/async_job.py`](../brain/app/db/async_job.py) | checkpoint 改挂到 run，或明确只读迁移 |
| [`brain/app/agent/trip_appeal_skill.py`](../brain/app/agent/trip_appeal_skill.py) | 等待点写 checkpoint |
| [`senses/src/api/chat.js`](../senses/src/api/chat.js) | 记录 seq，失败后续拉 |
| [`senses/src/App.vue`](../senses/src/App.vue) | 进页发现未完成 run 则补齐 |
| [`brain/app/main.py`](../brain/app/main.py) | 启动时恢复未完成 run |

建议落地顺序：

1. 建表，事件先落库，SSE 仍可暂时绑在原请求上，至少刷新后能补到已产生的事件
2. 把执行和 SSE 拆开，断开后后台继续跑
3. 前端接 current run 和补事件
4. 最后做重启恢复和 checkpoint

第 1 步就能改善「刷新后一片空白」。第 2 步才能保证「后台还在跑」。

## 12. 验证

1. 普通问答说到一半刷新：回来后能看到同一轮后续 token，最终历史只有一条助手消息。
2. 申诉出现「平台自动审核中」后刷新：回来后继续显示审核中，约到点后给出通过结果，不再次发起申诉。
3. 断网 5 秒再恢复：补齐缺失 `seq`，无重复段落。
4. 关页再打开：run 若已完成，history 能看到完整问答；若未完成，走 current run 补齐。
5. 用户 B 拿用户 A 的 `run_id` 拉事件：拒绝。
6. 重启 brain 时申诉仍在审核：恢复等待，完成后原 run 能给出终态，或明确失败并禁止自动重提。
7. 直播中的 ping 不影响 `seq` 连续性。
8. 直播过程中刷新，补齐后的正文与不刷新看完的正文一致。
9. 同一会话在 run 未完成时再次提问：409，前端转去续传。

## 13. 和其他四份的边界

- 多人方案提供 userid 校验和会话互斥；没有这两项，续传会补错人的事件。
- 限流统计进行中的 run 数；续传的 GET 补事件应单独给更宽的读取配额，避免刷新被当成新提问。
- 注入防护要求补事件内容与直播一致，内部字段不因重放而泄漏。
- 评测增加「中途刷新后续传」用例，不在评测文档重写表结构。
- v3 若改为短轮询，本文的 `seq` 与事件表可直接复用；本稿的默认发起入口仍是当前 SSE。
