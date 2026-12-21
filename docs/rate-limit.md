# 限流方案

> 状态：设计稿，未落地代码。  
> 相关：[多人并发](./multi-user-concurrency.md)、[断线续传](./stream-resume.md)、[防止 Prompt 注入](./prompt-injection.md)、[评测](./evaluation.md)、[异步 MCP 任务 v2](./async-mcp-task-v2.md)。

本文解决：登录、提问、长任务等待、工具查询被刷时，系统还能保住已在进行的对话，并且把「超限」和「业务失败」分开告诉用户。

v2 里写过的「每 session 单任务、waiter 上限、查询合并、进度节流」首先是并发控制和降噪，不是完整限流。本文把它们收进来，并补上登录防刷、提交配额和输入上限。

## 1. 要解决什么

当前没有这些闸门时：

- 登录接口可被反复试密码
- 同一用户可连续打满模型和 MCP
- 一轮申诉最长等 5 分钟，少数人就能占住 SSE、线程池和查询
- 超长 `message` 会放大 token 和日志
- 绕过 brain 直打 limbs，前面的对话配额全部失效

目标：

- 按 IP、用户、全局三层限制
- 超限快速失败，返回稳定错误码
- 已在跑的 run 优先做完
- 查询合并，避免每个等待者各自打 `getAsyncTask`
- 前端能区分「请稍后再试」和「申诉失败」

非目标：

- 不在本文做计费
- 不把限流当成注入识别
- 不替代多人身份隔离；没有 userid，按用户限流没有意义

## 2. 先看图：请求要穿过哪几道闸

```mermaid
flowchart TD
  req[进来的请求] --> kind{哪类入口}
  kind -->|登录注册| loginGate[按 IP 加用户名计数]
  kind -->|对话提交| sizeGate[长度和请求体]
  kind -->|续传补事件| readGate[读取配额]
  kind -->|直打 limbs| authGate[内部 token 然后 QPS]

  sizeGate --> userRate[该用户每分钟新开轮次]
  userRate --> userFly[该用户同时进行中的 run]
  userFly --> globalFly[全局同时进行中的对话]
  globalFly --> longJob{本轮会进入长等待?}
  longJob -->|是| longCap[全局长任务名额]
  longJob -->|否| enter[进入编排]
  longCap --> enter

  loginGate -->|超限| reject[429 或 413 立刻返回]
  userRate -->|超限| reject
  userFly -->|超限| reject
  globalFly -->|超限| reject
  longCap -->|超限| reject
  readGate -->|超限| reject
  authGate -->|无凭证或超限| reject
  enter --> run[已开始的 run 做到完成]
```

限流发生在调模型之前。已经开始的 run 不被后来的超限请求挤掉。

## 3. 现状与缺口

### 3.1 登录无限次尝试

[`brain/app/api/auth.py`](../brain/app/api/auth.py) 的 `/api/auth/login` 失败只返回 401。没有失败计数、没有锁定、没有 IP 窗口。注册接口同样没有频率限制。

### 3.2 对话入口没有配额

[`ChatRequest`](../brain/app/api/schemas.py) 只有 `message: min_length=1`，没有 `max_length`。`POST /api/chat` 和 `POST /api/chat/stream` 在鉴权通过后直接进入编排。

[`brain/app/main.py`](../brain/app/main.py) 只有 CORS 和 TraceId 中间件，没有限流中间件。

### 3.3 长任务会放大占用

申诉按 v2 落地后，一轮 SSE 可能挂到审核结束，brain 默认最多等 300 秒，约每 10 秒查一次任务。见 [`trip_appeal_skill.py`](../brain/app/agent/trip_appeal_skill.py) 与 [`brain/.env.example`](../brain/.env.example) 的 `ASYNC_POLL_INTERVAL_SECONDS`、`ASYNC_WAIT_TIMEOUT_SECONDS`。

MCP 调用走 [`brain/app/mcp/client.py`](../brain/app/mcp/client.py) 线程池，当前 `_ASYNC_POOL` 为 16 工人。没有全局 waiter 上限。多个用户同时申诉时，等待协程和查询会一起涨。

### 3.4 查询没有合并

每个进行中的申诉 run 自己循环 `getAsyncTask`。同一 `task_id` 若被重复等待，会重复打 limbs 和 reality。

### 3.5 limbs 可被直打

limbs 无鉴权。即使 brain 做了每用户配额，直打 `:8081` 仍可刷 `estimateProduct`、`submitTripAppeal`。多人方案要求补内部 token；限流还要按调用方再限一层。

## 4. 业界具体怎么限流

限流要先选算法，再选计数放哪，再决定超限后怎么告诉调用方。LLM 应用还要多限一层「同时进行中的请求」和「下游模型配额」。

### 4.1 常用算法

| 算法 | 怎么工作 | 优点 | 缺点 | 适合 Anima 的哪一层 |
|------|----------|------|------|---------------------|
| 固定窗口 | 每分钟一个计数器，到期清零 | 实现最简单 | 窗口交界处可以打出接近两倍流量 | 演示可用，登录失败计数也够用 |
| 滑动窗口日志 | 记下每次请求时间，删掉窗口外的 | 最精确 | 每个请求一条记录，量大时费存储 | 不建议上规模后使用 |
| 滑动窗口计数 | 用上一窗和本窗按重叠比例估算 | 平滑，误差很小 | 实现比固定窗口多一点 | 每分钟提问次数 |
| 令牌桶 | 按固定速度往桶里放令牌，请求拿走一枚，桶有容量上限 | 允许短时突发，长期速率受控 | 要实现补 token 的计算 | 用户提问、limbs QPS |
| 漏桶 | 请求进队列，按固定速度漏出 | 输出最平滑 | 突发会排队，延迟变大 | 更适合下游整形，不适合对话入口直接排队太久 |
| GCRA | 用一个理论到达时间判断能不能放行 | 状态少 | 概念不如令牌桶直观 | 边缘节点可选，本项目不必先上 |

Stripe 一类对外 API 常用令牌桶：允许用户偶尔连点几下，长期仍不超过配额。Cloudflare 一类网关常用滑动窗口计数，专门削掉固定窗口在整分交界处的双倍突发。

Anima 建议：

- 登录失败：固定窗口加锁定，语义直观
- 每用户每分钟提问：滑动窗口或令牌桶
- 同时进行中的 run、长任务名额：占用计数，有进有出，不属于窗口算法

### 4.2 计数必须原子

错误写法：

```text
读出当前次数 → 如果小于上限 → 再加一
```

两个请求同时读到「还剩 1 次」，会一起放行。Figma 公开写过这类超卖。正确写法是一次完成「判断并加一」：

- 单进程内存：加锁
- MySQL：`UPDATE ... SET count = count + 1 WHERE count < limit`，看影响行数
- Redis：Lua 脚本一次做完读取、判断、写入

多实例时，进程内计数各算各的，用户把请求打到不同机器就能绕过。演示单进程可以先用内存；只要出现第二个 worker，计数就要进共享存储。

### 4.3 限流键怎么选

| 入口 | 键 | 原因 |
|------|----|------|
| 登录 | IP + 用户名 | 只按用户名，攻击者换 IP 仍能锁死别人账号；只按 IP，同一网络出口会互相误伤 |
| 注册 | IP | 防止批量开号 |
| 对话 | userid | 登录后按人限制，避免同一公司出口 IP 互相挤占 |
| 全局容量 | 进程或集群级计数 | 保护模型和线程池 |
| 续传读取 | userid | 刷新很常见，配额要比提问宽 |
| limbs | 内部调用方 | 先鉴权，再限 QPS |

IP 取直连地址。前面若有反向代理，只信任配置过的代理传来的 `X-Forwarded-For`，否则客户端可以伪造 IP 绕过登录限制。

### 4.4 超限响应

业界 HTTP 惯例：

- 速率超限：`429 Too Many Requests`
- 带 `Retry-After`，告诉客户端多少秒后再试
- 有的 API 再带 `X-RateLimit-Limit`、`X-RateLimit-Remaining`
- 请求体过大：`413 Payload Too Large`

对话产品还要把「你问太快了」和「申诉失败了」分开。前端如果把 429 画成助手气泡，用户会以为业务办砸了。

### 4.5 LLM 场景比普通接口多出来的限制

OpenAI、Anthropic 一类模型服务通常同时限制：

- 每分钟请求数 RPM
- 每分钟 token 数 TPM
- 有的还限制同时进行中的请求数

一次对话可能跑几十秒，占用的是「进行中名额」，不只是「这一分钟点了几次」。所以 LLM 网关常见两段式：

1. 进门时按预估 token 预占
2. 结束后按实际用量结算，多退少补

Anima 当前先按「轮次 + 同时进行中的 run」限制，实现更简单。若以后出现单轮上下文特别长、把模型配额打满的情况，再加每用户每分钟 token 上限。模型厂商返回 429 时，brain 应把它记成下游繁忙，短暂停止继续打模型，避免所有用户一起重试把限额打穿。

### 4.6 进行中名额要用租约

「同时最多 32 轮」如果只在开始时加一、结束时减一，进程崩溃后名额会泄漏，后面的人永远看到系统繁忙。业界做法是租约：

- 占用时写下 `run_id` 和过期时间
- 正常结束主动释放
- 过期未释放的名额由巡检收回
- 重启后用仍为 `running` / `waiting_job` 的 `agent_run` 重建占用数

### 4.7 长任务查询要合并

多个等待者盯同一份下游任务时，N 个人各查各的，查询量会随等待人数线性涨。业界叫 request coalescing / singleflight：同一 `task_id` 只保留一个查询循环，结果出来后通知所有等待者。查询本身再加全局 QPS，避免合并之后仍然把 MCP 线程池打满。

## 5. 分层配额

```text
登录 / 注册     按 IP + 用户名
对话提交         按 userid 的每分钟轮次
进行中占用       按 userid 的同时 run 数 + 全局长任务数
输入体积         message 长度、请求体大小
异步查询         按 task_id 合并 + 全局查询 QPS
limbs            按内部调用方 QPS
```

超限一律不进入模型。响应：

| HTTP | 错误码 | 何时 |
|------|--------|------|
| 429 | `rate_limited` | 登录失败过多、提问过快、同时 run 过多 |
| 429 | `capacity_busy` | 全局长任务已满 |
| 413 | `payload_too_large` | 消息或请求体超长 |
| 409 | `session_busy` | 同一会话已有进行中 run，见续传 / 多人方案 |

429 带 `Retry-After` 秒数。前端展示「请稍后再试」，不要说成登录失败或申诉失败。

## 6. 建议配额

先给演示和中小并发用的默认值，全部可配，不写死在业务代码里。

| 键 | 默认 | 说明 |
|----|------|------|
| `LOGIN_FAIL_WINDOW_SECONDS` | 900 | 登录失败统计窗口 |
| `LOGIN_FAIL_MAX` | 8 | 窗口内同一 IP+用户名失败上限 |
| `LOGIN_LOCK_SECONDS` | 900 | 超限后锁定 |
| `CHAT_PER_USER_PER_MINUTE` | 10 | 每用户每分钟新开对话轮次 |
| `CHAT_INFLIGHT_PER_USER` | 1 | 每用户同时进行中的 run |
| `CHAT_INFLIGHT_GLOBAL` | 32 | 全局同时进行中的普通对话 |
| `LONG_JOB_INFLIGHT_GLOBAL` | 8 | 全局同时等待中的异步任务 |
| `MESSAGE_MAX_CHARS` | 4000 | 用户单轮最大字符数 |
| `REQUEST_MAX_BYTES` | 65536 | 对话请求体上限 |
| `ASYNC_POLL_QPS_GLOBAL` | 20 | 全局 `getAsyncTask` 查询上限 |
| `LIMBS_QPS` | 40 | limbs 接受的内部调用上限 |
| `RESUME_READ_PER_USER_PER_MINUTE` | 60 | 续传补事件的读取配额，宽于提问 |

单机演示可以把全局上限调低。数字本身不是方案核心，方案核心是「有这些键、超限快速失败、可观察」。

`CHAT_INFLIGHT_PER_USER=1` 与多人方案的会话互斥一起用：一个用户同时只应有一轮在跑。若以后允许同用户多会话并行，再把该值调到 2，并保持每会话仍互斥。

## 7. 详细做法

### 7.1 登录防刷

在 [`auth.py`](../brain/app/api/auth.py) 登录前检查：

- 键：`login_fail:{ip}:{username}`
- 失败一次加一，窗口到期清零
- 达到上限后，窗口内直接 429，不再验密码
- 成功登录清掉该键
- 注册按 IP 限制每小时次数，避免批量开号

计数放 MySQL 或进程内存都可以。单进程演示可用内存；多实例必须用库或 Redis。没有 Redis 时用表：

```sql
CREATE TABLE IF NOT EXISTS rate_counter (
  bucket_key    VARCHAR(191) NOT NULL,
  window_start  DATETIME     NOT NULL,
  count         INT UNSIGNED NOT NULL,
  locked_until  DATETIME     NULL,
  PRIMARY KEY (bucket_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='限流计数';
```

更新必须带条件，保证并发下不会超卖。IP 取直连地址；若前面有反向代理，只信任配置过的 `X-Forwarded-For`。

登录失败提示保持「用户名或密码错误」。锁定后改回 429，避免攻击者用「这个用户名存在」做枚举的同时，也避免把锁定向正常用户说成密码错误、让人反复重试。

### 7.2 对话提交配额

鉴权之后、路由之前：

1. 检查 `message` 长度和请求体大小
2. 检查该 userid 本分钟新开轮次
3. 检查该 userid 进行中 run 数
4. 检查全局进行中对话数
5. 若本轮会进入申诉等等待，再检查全局长任务数

续传用的 `GET /api/runs/{run_id}/events` 不计入「新开轮次」，只计入读取配额。否则用户刷新一次就被当成又问了一句。

同步 `/api/chat` 与 SSE 共用同一套计数，避免换入口绕过。

第 5 步有一个时序问题：请求刚进来时，还不知道这轮会不会走到申诉。可以先占普通对话名额；真正进入申诉等待时再占长任务名额。长任务名额满了，若尚未 submit，就拒绝并释放普通名额；若该司机已有进行中的同一申诉，允许继续等旧 `task_id`。

### 7.3 全局长任务上限

进入申诉等待时占用一个长任务名额，run 结束、超时或取消后释放。

名额满了：

- 不 submit 新的申诉
- 若该司机已有进行中的同一申诉，允许继续等旧 `task_id`，这是续等，不是新增长任务
- 返回 `capacity_busy`，文案「当前办理的人较多，请稍后再试」

已占用名额的 run 不被新请求挤掉。

### 7.4 查询合并与查询 QPS

同一 `task_id` 只保留一个 waiter：

- 后来的等待者订阅同一份最近查询结果
- 仍按约 10 秒的节奏查 reality
- 结果更新后再通知各个 run 写自己的进度事件

全局查询超过 `ASYNC_POLL_QPS_GLOBAL` 时，后来的查询排队到下一拍，不把 MCP 线程池打满。查询失败按 v2 继续等到截止，不把限流排队写成任务失败。

### 7.5 输入上限

[`ChatRequest.message`](../brain/app/api/schemas.py) 增加 `max_length=4000`。超长直接 422 或 413。

同时限制：

- `session_id` 长度
- `client_event` 字段长度
- 历史接口的 `days` 上限，现有接口若已有限制则保持

超长拒绝发生在调模型之前。

### 7.6 limbs 限流

多人方案落地内部 token 之后：

- 无 token 先 401，再谈限流
- 有 token 的 brain 调用计入 `LIMBS_QPS`
- 超限返回明确 JSON，brain 把它当成查询失败或提交失败，按现有失败路径处理，不重试到把限额打穿

`getAsyncTask` 与 `submitTripAppeal` 可分桶：提交更严，查询按合并后的节奏放行。

### 7.7 实现位置

优先在 brain 做对话和登录限流，因为身份在这里。推荐 FastAPI 依赖或中间件，避免每个路由手写一份。

计数接口：

```text
allow(key, limit, window_seconds) -> ok | retry_after
acquire_inflight(key, limit) -> token | busy
release_inflight(token)
```

进行中名额必须在 `finally` 释放，包括异常、取消、等待超时。进程崩溃后，用 `agent_run` 里仍为 running 的行重建占用数，避免名额泄漏。

### 7.8 前端

[`senses`](../senses/AGENTS.md) 收到 429 / 413 / 409：

- 429：展示「请稍后再试」，若有 `Retry-After` 可显示秒数
- 413：提示缩短问题
- 409：走断线续传，去接当前 run，不新开一轮
- 不把这些错误写成模型回答
- 收到 429 后不要立刻自动重试；若重试，等待 `Retry-After` 并加一点随机抖动，避免所有页面同一秒再打一次

### 7.9 观察

日志至少记：

- 限流键、当前计数、上限、userid 或 IP
- 拒绝原因码
- 当前全局 inflight、长任务 inflight、查询排队长度

不要把完整密码或 token 写入限流日志。

## 8. 落地时会碰到的问题

### 8.1 固定窗口在整分交界被打出双倍

用户在 12:00:59 打满 10 次，12:01:00 又能再打 10 次。  
**业界做法**：提问次数改用滑动窗口或令牌桶。登录失败用固定窗口也可以，因为后面还有锁定时间。

### 8.2 先读后写，并发超卖

两个请求同时看到「还剩一次」。  
**业界做法**：判断和加一放进同一次原子更新。上线前用两个并发请求打同一个用户，断言只能成功一次或按上限成功。

### 8.3 伪造 X-Forwarded-For 绕过登录限制

客户端自己带一个假 IP，每次失败都像新来的。  
**业界做法**：只有请求来自可信代理时才读取该头。本机直连时用 TCP 对端地址。

### 8.4 公司或校园网共用出口 IP

很多司机从同一网络出来，只按 IP 限提问会互相误伤。  
**业界做法**：登录前按 IP 加用户名；登录后按 userid。全局容量另算。

### 8.5 进行中名额泄漏

SSE 异常、进程被杀、等待超时，如果没走到释放，系统会越来越「繁忙」。  
**业界做法**：`finally` 释放；租约过期；重启后按 `agent_run` 重建。验收时故意杀掉 brain，再看新请求能否进来。

### 8.6 刷新被算成又问了一次

续传如果走提问配额，用户网络不好时会很快被 429。  
**业界做法**：补事件走单独的读取配额，并且比提问宽。

### 8.7 前端自动重试把 429 放大成风暴

页面失败后立刻重发，所有用户一起重试，限流刚松开又被打满。  
**业界做法**：遵守 `Retry-After`，加重试上限和抖动。服务端对同一用户的重试仍计入配额。

### 8.8 模型厂商先返回 429

brain 自己的配额还没用完，百炼或上游模型已经限流。  
**业界做法**：识别下游 429，对用户说「现在咨询的人较多」，并短暂降低本进程继续打模型的速度。不要把下游 429 原样重试十几次。

### 8.9 长任务名额在路由前无法判断

提问时还不知道会不会进入申诉。若一律预占长任务名额，普通问答也会被长任务上限挡住。  
**业界做法**：普通对话名额和长任务名额分开。进入申诉等待时再占长任务名额；占不到且尚未 submit，就失败返回。

### 8.10 评测把演示配额打满

`make eval` 会连续发很多题。若和演示共用默认配额，评测跑到一半全是 429。  
**业界做法**：评测环境单独放宽，或给评测账号更高配额。见 [评测方案](./evaluation.md)。

### 8.11 只限 brain，不限 limbs

攻击者绕过对话入口，直接刷工具。  
**业界做法**：先做内部 token，再做 limbs QPS。没有鉴权时，限流键都不稳定。

### 8.12 把限流错误写进对话历史

若 429 发生在已经创建 assistant 气泡之后，历史里会留下半截失败回答。  
**业界做法**：配额检查放在创建 run 和调模型之前。超限只返回 HTTP 错误，不写 `chat_message`。

## 9. 涉及文件

| 位置 | 改什么 |
|------|--------|
| [`brain/app/api/auth.py`](../brain/app/api/auth.py) | 登录失败计数与锁定 |
| [`brain/app/api/schemas.py`](../brain/app/api/schemas.py) | message 最大长度 |
| [`brain/app/api/chat.py`](../brain/app/api/chat.py) | 提交前检查配额 |
| 新增 `brain/app/core/rate_limit.py` | 计数、占用、释放 |
| [`brain/app/core/config.py`](../brain/app/core/config.py) 与 `.env.example` | 配额配置 |
| [`brain/sql/schema.sql`](../brain/sql/schema.sql) | 可选 `rate_counter` |
| [`brain/app/agent/trip_appeal_skill.py`](../brain/app/agent/trip_appeal_skill.py) | 长任务占名额；同 task 合并查询 |
| [`brain/app/mcp/client.py`](../brain/app/mcp/client.py) | 查询排队，避免打满线程池 |
| limbs | 内部 token 之后按调用方限流 |
| [`senses/src/api/chat.js`](../senses/src/api/chat.js) | 识别 429 / 413 / 409 |
| [`senses/src/App.vue`](../senses/src/App.vue) | 超限提示 |

建议落地顺序：

1. 消息长度上限，改动小，立刻挡住超长输入
2. 登录失败锁定
3. 每用户提问次数和同时 run 数
4. 全局长任务名额和查询合并
5. limbs 鉴权后的 QPS

## 10. 验证

1. 同一用户名连续失败登录超过上限：后续即使密码正确也先 429，锁定结束后恢复。
2. 同一用户一分钟内提问超过上限：第 N+1 次 429，另一用户不受影响。
3. 用户 A 已有一轮申诉在等：再提问 409 或引导续传；用户 B 仍可提问。
4. 全局长任务打满：新的申诉被拒绝，已在审核的任务继续完成。
5. 发送超过 4000 字：不调模型。
6. 刷新补事件：不消耗提问配额。
7. 无内部 token 打 limbs：401；有 token 但超过 limbs QPS：限流错误，brain 不把它说成业务失败。
8. 超限期间已开始的 run 能正常 `done`。
9. 两个并发请求同时打同一用户的最后一次配额：不会两个都进入模型。
10. 杀掉 brain 再拉起：进行中名额能恢复，不会永久 `capacity_busy`。

## 11. 和其他四份的边界

- 多人方案提供稳定的 userid 和 limbs 鉴权；限流键建立在这上面。
- 断线续传的补读要走更宽的读取配额。
- 注入对抗话术仍计入提问次数，防止靠注入刷模型。
- 评测环境可关闭或放宽限额，但要单独配置，避免评测把演示配额打满；评测文档记录这项，不重写配额表。
- v2 的等待超时语义不变：限流拒绝发生在提交前；已经开始等待后，超时仍是 `wait_timeout`，不是 `rate_limited`。
