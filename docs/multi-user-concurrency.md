# 多人同时使用方案

> 状态：设计稿，未落地代码。  
> 相关：[防止 Prompt 注入](./prompt-injection.md)、[断线续传](./stream-resume.md)、[限流](./rate-limit.md)、[评测](./evaluation.md)。

本文解决：多个登录用户同时对话时，会话、pending、司机身份、工具调用互不串扰。已确认的产品约束是：**每个登录用户绑定自己的司机号**，不再共用一个演示司机号。

## 1. 要解决什么

现在单人演示能跑通。两个人同时打开 senses 时，会出现三类串扰：

1. 请求上下文串号：后到的请求覆盖进程里的「当前会话 / 当前用户」
2. 业务身份串号：所有人共用 `LIMBS_TEST_DRIVER_NO`，买卡和申诉打到同一个司机
3. 入口串号：limbs 无鉴权，绕过 brain 就能自己传 `driverNo`

目标：

- 每个请求只看见自己的 `userid`、`session_id`、`turn_id`、`driver_no`
- 退款 / 买卡 / 报修 pending 按用户和会话隔离，刷新和重启后还在
- 用户 A 不能操作司机 B 的行程、订单、申诉
- 同一会话同时只跑一轮对话
- 演示仍可一键准备数据，但至少两名司机互不干扰

非目标：

- 不在本文做完整账号司机认证体系（短信、实名）
- 不把 pending 隔离和限流、断线续传写成同一件事
- 不改 v2 / v3 异步任务文档

## 2. 先看一张图：两个人同时用时，身份怎么走

```mermaid
sequenceDiagram
  participant A as 用户A
  participant B as 用户B
  participant Brain as brain
  participant Limbs as limbs
  participant Reality as reality

  A->>Brain: tokenA 发起申诉
  B->>Brain: tokenB 同时买卡
  Brain->>Brain: 分别解析 userid 与绑定 driver_no
  Brain->>Limbs: 带内部凭证调用，司机号取绑定值
  Limbs->>Reality: 司机A 申诉 / 司机B 预估
  Reality-->>Brain: 只返回该司机自己的资源
  Brain-->>A: 只动 A 的行程
  Brain-->>B: 只动 B 的订单
```

身份必须一层层收窄，后面一层不能推翻前面一层：

```mermaid
flowchart TD
  token[登录 token] --> userid[userid]
  userid --> bind[该用户绑定的 driver_no]
  bind --> session[该用户名下的 session_id]
  session --> pending[该会话的 pending / run]
  pending --> resource[行程 / 订单 / 申诉]
  spoken[用户口头报的号码] -.->|丢弃| bind
  modelArg[模型填写的 session / 司机号] -.->|丢弃| session
  browser[浏览器直打 limbs] -.->|无内部凭证则拒绝| Limbs[limbs]
```

每个请求的服务端上下文：

| 字段 | 来源 | 禁止来源 |
|------|------|----------|
| `userid` | Bearer 查 `auth_token` | 请求体、模型参数 |
| `session_id` | 校验归属后的会话号 | 模型填写的 session |
| `turn_id` / `run_id` | 本轮服务端生成 | 客户端自拟业务主键 |
| `driver_no` | 该 `userid` 的绑定 | `LIMBS_TEST_DRIVER_NO`、用户口头提供、前端传参 |

## 3. 现状与缺口

### 3.1 已经按用户隔离的部分

这些要保留：

- 登录凭证在 `auth_token`，对话接口走 [`get_current_user`](../brain/app/api/deps.py)
- 历史、会话列表、会话归属按 `userid` 校验，见 [`brain/app/db/mysql.py`](../brain/app/db/mysql.py) `user_owns_session`、`fetch_session_messages`
- 记忆检索和写入按 `userid` 调百炼
- [`service.py`](../brain/app/agent/service.py) `_load_history` 注释写明：必须带 userid，避免不同用户共用同一 `session_id` 时串号
- 前端 [`senses/src/api/session.js`](../senses/src/api/session.js) 把本地 `session_id` 和 `userId` 存在一起，换账号时对不上就不用旧会话

问答 session 与登录凭证不是同一把钥匙。前端持有 `session_id`，服务端仍要用当前登录 `userid` 校验归属。

### 3.2 进程全局变量会串请求

当前会话：

```python
# brain/app/agent/skills.py
_CURRENT_SESSION_ID: str = ""

def set_current_session_id(session_id: str) -> None:
    global _CURRENT_SESSION_ID
    _CURRENT_SESSION_ID = session_id
```

申诉技能同样用进程全局：

```python
# brain/app/agent/trip_appeal_skill.py
_CURRENT_USERID = ""
_CURRENT_TURN_ID = ""
```

[`astream_chat`](../brain/app/agent/service.py) 每轮开头调用 `set_current_session_id`、`set_current_userid`、`set_current_turn_id`。两个 SSE 同时进行时，后一次赋值会盖掉前一次。退款、买卡、报修、申诉工具再读 `get_current_session_id()` / `get_current_userid()`，可能读到别人的会话。

嵌套轨迹已经用了 `ContextVar`，见 [`brain/app/agent/trace.py`](../brain/app/agent/trace.py)。会话上下文还没有。

`asyncio.to_thread` 把同步工具丢进线程池后，线程里读全局变量更容易串。ContextVar 需要在进入线程前拷贝上下文，或改为显式传参。MCP 客户端还有一个 16 工人的线程池，见 [`brain/app/mcp/client.py`](../brain/app/mcp/client.py)。

串号时序如下：

```mermaid
sequenceDiagram
  participant A as 用户A的SSE
  participant G as 进程全局变量
  participant B as 用户B的SSE
  participant Tool as 退款或申诉工具

  A->>G: set session=A userid=A
  B->>G: set session=B userid=B
  Note over G: A 的值被覆盖
  A->>Tool: 读取当前会话
  Tool->>G: get_current_session_id
  G-->>Tool: 返回 B 的会话
  Tool-->>A: A 的确认卡写进 B 的 pending
```

### 3.3 pending 只活在进程内存

| 技能 | 存储 |
|------|------|
| 退款 | [`skills.py`](../brain/app/agent/skills.py) `_PENDING_REFUNDS` |
| 买卡 | [`product_skill.py`](../brain/app/agent/product_skill.py) `_PENDING` |
| 报修 | [`workplace_skill.py`](../brain/app/agent/workplace_skill.py) `_PENDING` |

字典按 `session_id` 分键，单进程、请求不重叠时看起来正常。缺口：

- `--reload`、进程重启后 pending 丢失，用户卡在「请确认」但服务端已不记得
- 多 worker / 多实例各有一份内存，同一用户下一请求可能打到另一进程
- 键只有 `session_id`，没有 `userid`。会话号碰撞或校验失败时会串

### 3.4 司机号是全局演示配置

[`product_skill.py`](../brain/app/agent/product_skill.py) `_driver_no` 和 [`trip_appeal_skill.py`](../brain/app/agent/trip_appeal_skill.py) `_driver_no` 都按这个顺序取：

1. pending 里缓存的司机号
2. 环境变量 `LIMBS_TEST_DRIVER_NO`
3. `brain/.env` / Settings

[`user` 表](../brain/sql/schema.sql) 只有 `userid`、登录名、密码，没有司机号。种子行程绑在 `990290045140`。两个登录用户同时申诉，会争同一司机的可申诉行程；一人申诉成功后，另一人会看到「没有可申诉行程」或「已经申诉过」。

### 3.5 同一会话没有本轮互斥

同一用户开两个标签页，或前端重复提交，可以同时进入同一 `session_id` 的两轮 `astream_chat`。两轮都会改 pending、写历史、推进退款或申诉。

### 3.6 limbs 没有调用方鉴权

[`limbs`](../limbs/AGENTS.md) 暴露 `POST /mcp` 和 REST 工具入口。[`TripAppealTools`](../limbs/src/main/java/com/anima/mcp/tools/TripAppealTools.java)、[`ProductPurchaseTools`](../limbs/src/main/java/com/anima/mcp/tools/ProductPurchaseTools.java) 接受调用方传入的 `driverNo`。brain 虽然服务端注入，但谁能访问 `:8081`，谁就能换一个司机号下单或申诉。

reality 的申诉实现会检查行程是否属于该 `driverNo`，这只能防止「用司机 A 去申司机 B 的行程」，防止不了「调用方冒充司机 B」。

### 3.7 CORS 过宽

[`brain/app/main.py`](../brain/app/main.py) `allow_origins=["*"]` 且 `allow_credentials=True`。浏览器侧约束被放开。这不是会话串号的主因，多人环境应收紧到已知前端源。

## 4. 业界具体怎么隔离多人请求

多人同时用，业界通常拆成四件事：请求上下文、会话归属、业务身份、下游入口。

### 4.1 请求上下文：跟请求走，不跟进程走

Web 服务里，「当前用户」必须是请求范围的。常见实现：

| 技术栈 | 常见做法 |
|--------|----------|
| Java / Spring | `ThreadLocal`，请求结束清理；线程池任务要传递上下文 |
| Python asyncio | `contextvars.ContextVar`，每个 Task 一份 |
| 显式传参 | 把 `userid`、`session_id` 作为函数参数一路传下去 |

全局变量在单请求演示里最省事，并发时必然串号。Anima 已有 TraceId 中间件用上下文保存追踪号，会话身份应走同一类机制。

线程池是高频坑：`to_thread` 或 `ThreadPoolExecutor` 里的线程默认看不到调用方后来改过的全局值，也看不到未拷贝的 ContextVar。业界两种稳妥做法：

1. 优先显式传参，工具函数签名里带上 `userid` / `session_id` / `driver_no`
2. 必须读上下文时，用 `contextvars.copy_context().run(...)` 把提交任务那一刻的上下文带进线程

请求结束必须 `reset`，否则线程或 Task 被复用时会把上一个用户的身份留给下一个请求。

### 4.2 会话归属：服务端保存权威会话

聊天产品不会让浏览器提交「我是谁的历史」。权威记录在服务端，客户端只拿会话号。每次读历史、写 pending、续传，都用当前登录用户去对归属。这叫防止越权访问（IDOR）：知道别人的 `session_id` 或 `run_id`，也不能读到内容。

会话号用足够长的随机值。即便如此，校验归属仍然要做，因为会话号会出现在日志、截图和浏览器存储里。

### 4.3 业务身份：登录用户映射到业务主体

出行、电商、工单系统通常是：

```text
登录账号 → 绑定的司机 / 乘客 / 商户 → 只能操作该主体名下资源
```

演示环境常用一个全局测试号，多人环境必须改成绑定表。绑定为空时直接失败，避免悄悄落到默认演示号。资源归属再由业务系统查一次，例如「这趟行程的司机是不是这个人」。

这是两道不同的门：

- brain 决定「这次调用代表哪个司机」
- reality 决定「这个司机能不能动这趟行程」

### 4.4 下游入口：内网服务也要认调用方

MCP、内部 REST 如果对所有来访者开放，前面的登录就形同虚设。业界最低配置是：

- 内部服务不暴露到公网
- 调用方带共享密钥、mTLS 或内部 JWT
- 下游再校验业务参数和身份是否一致

共享密钥只解决「是不是 brain 在调用」。更进一步时，brain 把已认证的 `driver_no` 放在内部头里，limbs 发现工具参数和内部身份不一致就拒绝。

### 4.5 进行中状态：内存字典撑不住多进程

确认卡、购物车、向导步骤，单进程可以放内存。一旦出现这些情况，就要落到共享存储：

- 进程重启
- `uvicorn --reload`
- 多个 worker
- 多台机器

常见存储是数据库或 Redis。键至少包含用户和会话。同一会话同时只允许一个写者，用数据库唯一约束、行锁或 Redis `SET NX` 做互斥。

### 4.6 同一会话单飞

用户双击发送、两个标签同时提问，是聊天产品的常见问题。业界叫 single-flight：同一会话已有进行中的一轮时，后来的请求要么拒绝，要么合并到正在跑的那一轮。聊天场景更适合拒绝并引导续上，避免两轮同时改同一份 pending。

## 5. 详细做法

### 5.1 请求上下文改 ContextVar

新增例如 `brain/app/agent/request_context.py`：

- `contextvars.ContextVar` 保存 `userid`、`session_id`、`turn_id`、`driver_no`、`run_id`
- `astream_chat` / 同步 `ask` 入口设置，`finally` 重置
- `get_current_session_id()` 等改为读 ContextVar
- 删除进程全局 `_CURRENT_SESSION_ID`、`_CURRENT_USERID`、`_CURRENT_TURN_ID`

线程池调用 MCP 或同步技能时：

- 优先把 `session_id` / `userid` / `driver_no` 作为函数参数传入
- 必须读上下文时，用 `contextvars.copy_context().run(...)`，禁止在工作线程里读未拷贝的 ContextVar

点卡旁路、同步 `/api/chat`、SSE `/api/chat/stream` 走同一套上下文，避免只修了流式路径。

### 5.2 pending 落库

新增 brain 表 `skill_pending`，与 `chat_message` 同库：

```sql
CREATE TABLE IF NOT EXISTS skill_pending (
  userid        VARCHAR(36)  NOT NULL,
  session_id    VARCHAR(64)  NOT NULL,
  skill         VARCHAR(32)  NOT NULL COMMENT 'refund|product|workplace',
  state_json    JSON         NOT NULL COMMENT '原内存 pending 整包',
  version       INT UNSIGNED NOT NULL DEFAULT 1 COMMENT '乐观锁',
  updated_at    DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (userid, session_id, skill),
  KEY idx_session (session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='会话技能 pending';
```

规则：

- 读写都带 `userid + session_id`
- 同一会话同一时刻只保留一个活跃 skill；启动新技能时清掉同会话其他 pending，与现在内存互斥一致
- 更新带 `version`，避免两轮对话同时改同一份 pending 时后写覆盖先写
- 进程内可留短缓存，但以库为准
- 会话过期或用户离开工具任务时删除对应行
- 申诉等待不进这张表，继续用 `async_job`；`async_job` 已有 `userid`、`session_id`

启动时不必把所有 pending 载入内存。用到哪个会话再读。

### 5.3 用户绑定司机号

推荐在 `user` 表增加：

```sql
ALTER TABLE user
  ADD COLUMN driver_no BIGINT NULL COMMENT '绑定的司机编号' AFTER display_name,
  ADD UNIQUE KEY uk_driver_no (driver_no);
```

一人一司机。`driver_no` 为空的账号可以登录、问知识、闲聊；一旦进入买卡或申诉，服务端返回「当前账号未绑定司机」，不回退到全局演示号。

绑定来源：

- 演示：种子把 `admin` 绑到 `990290045140`
- 另建演示账号，例如 `driver2`，绑到第二个司机号，并准备该司机自己的行程 / 可售卖身份
- 注册接口可暂不收集司机号，由运营或种子脚本绑定。若注册时收集，必须校验唯一，且不能改别人的绑定

服务端注入：

- 登录后的对话上下文写入该用户 `driver_no`
- 商品、申诉技能只读上下文，不再读 `LIMBS_TEST_DRIVER_NO`
- `.env.example` 可保留该变量作本地兜底说明，但多人方案落地后默认关闭兜底；缺绑定就失败，避免悄悄打到演示司机

reality 继续用 `driver_no` 查行程和订单。brain 传入的必须是绑定值。limbs 若仍接收 `driverNo`，只接受已认证的 brain 调用，并记录该值来自上游，不接受浏览器直传。

### 5.4 演示数据

现有申诉种子只有司机 `990290045140` 的两笔行程。多人验证至少再准备：

| 登录名 | 司机号 | 用途 |
|--------|--------|------|
| `admin` | `990290045140` | 现有望京SOHO / 中关村行程，超级版演示 |
| `driver2` | 新的演示司机号，例如 `990290045141` | 另一组行程和售卖身份 |

重置脚本按司机分别恢复，避免重置 `admin` 时清掉 `driver2` 的进行中申诉。文档和 README 的演示步骤要写明用哪个账号。

超级版表现有 `vip_driver_active` 也按 `driver_no` 区分。第二司机需要自己的生效状态，否则两人会看到同一份已购卡。

### 5.5 同一会话单轮互斥

同一 `userid + session_id` 已有进行中的 run 时，新的 `/api/chat/stream` 直接拒绝，返回「当前会话还有未完成的回答」。

实现可与断线续传共用 `agent_run`：状态为 `running` / `waiting_job` 即视为占用。用户刷新后续上同一 `run_id`，而不是再开一轮。

互斥要在数据库里做成原子动作，例如插入 run 时若已有进行中记录则失败。只在内存里放一把锁，多 worker 时锁不住。

不同会话、不同用户互不影响。限流方案里的「每用户同时 run 数」是配额，本文的互斥是正确性。

### 5.6 limbs 只接受 brain

最低限度：

- limbs 校验共享内部 token，例如 Header `X-Limbs-Token`，值只放 brain / limbs 的本机 `.env`
- 无 token 或 token 不对：MCP 与 REST 一律 401
- brain 调 MCP 时带上该 Header
- 生产部署时 `:8081` 不对公网

进一步：

- brain 把已认证的 `userid`、`driver_no` 放在内部 Header 或 MCP 元数据
- limbs 若发现工具参数里的 `driverNo` 与内部身份不一致，拒绝并记日志
- REST 兜底 [`ToolRestController`](../limbs/src/main/java/com/anima/mcp/tools/ToolRestController.java) 走同一鉴权，避免只锁 MCP、漏锁 REST

reality 继续校验「这张行程 / 这名司机」。三层一起做：登录用户 → 绑定司机 → 资源归属。

### 5.7 CORS 与前端

- `allow_origins` 改为 senses 实际源，开发默认 `http://127.0.0.1:5173`、`http://localhost:5173`
- 前端继续不传司机号
- 登录切换账号时清掉本地 `session_id`。现有 `session.js` 已按 `userId` 判断，服务端仍以 userid 校验，这是双保险
- 两个标签页共用同一 `localStorage` 会话时，靠服务端会话互斥挡住双开提问

### 5.8 历史与记忆

保持现有 userid 隔离。补两点：

- 创建会话时写入 `userid`，禁止匿名会话事后认领
- 记忆写入继续用当前登录 userid；上下文串号修好后，不会把 A 的问答写进 B 的记忆

## 6. 落地时会碰到的问题

### 6.1 只改了 async 路径，同步工具仍读全局变量

`astream_chat` 是异步的，退款、报修、MCP 调用却大量 `to_thread`。主协程里 ContextVar 是对的，线程里仍可能读到空值或旧值。  
**业界做法**：工具入口显式收 `session_id` / `userid`；线程池提交时拷贝上下文；加一条并发测试，两个用户同时退款，断言 pending 不交叉。

### 6.2 ContextVar 忘了 reset

请求异常退出后，Task 或线程被复用，下一个请求读到上一个用户。  
**业界做法**：入口 `set`，`finally` 里 `reset`。中间件和业务入口都要覆盖，包括点卡旁路和同步 `/api/chat`。

### 6.3 `--reload` 或多 worker 让内存 pending 看起来「偶发丢失」

开发时改一行代码就重启，用户正停在确认卡上。多 worker 时，出卡的进程和点卡的进程不是同一个。  
**业界做法**：pending 以数据库为准。内存只做本次请求的短缓存。验收时专门做「出确认卡后重启 brain，再点确认」。

### 6.4 会话互斥只写在单进程内存锁里

两个 worker 同时收到同一会话的两轮提问，内存锁各锁各的。  
**业界做法**：用 `agent_run` 的进行中状态做互斥，插入失败就返回 409。需要的话加唯一约束：同一 `session_id` 只能有一条 `running` / `waiting_job`。

### 6.5 全局演示司机号被当成「没绑定就兜底」

为了演示方便，缺绑定就回退 `LIMBS_TEST_DRIVER_NO`，多人环境会再次打到同一个司机。  
**业界做法**：缺绑定明确失败。演示账号靠种子绑定，不靠进程环境变量。

### 6.6 只锁了 MCP，REST 调试口还开着

limbs 同时提供 `/mcp` 和 REST。只给 MCP 加 token，用 curl 打 REST 仍能换司机号。  
**业界做法**：同一过滤器覆盖所有工具入口。健康检查可以匿名，业务工具不行。

### 6.7 前端换账号后仍带着上一账号的 session_id

本地存储如果没按用户分开，下一个登录的人会把上一份会话号发给服务端。服务端若只认会话号、不认 userid，就会读到别人的历史。  
**业界做法**：服务端始终 `userid + session_id` 一起校验。前端换账号清理本地会话。两边都做。

### 6.8 两个标签同时点确认卡

一轮已经出了确认卡，两个标签都点确认，可能提交两次退款。  
**业界做法**：pending 更新用乐观锁或「确认后立刻把状态改成 submitting」。reality 侧对同一订单退款做幂等，第二次返回「已退过」。brain 和 reality 都要挡。

### 6.9 登录过期发生在长 SSE 中间

申诉可能等几十秒到几分钟，token 默认 30 分钟。过期后前端续传或点卡会 401。  
**业界做法**：进行中的 run 仍按创建时的 userid 跑完；新的补事件和点卡请求重新鉴权。前端 401 时回到登录，登录后按 session 找回未完成 run。不要在服务端把过期 token 继续当有效身份。

### 6.10 演示重置脚本清掉了另一个司机的数据

现在重置脚本按单一演示司机准备。多人演示时，重置 `admin` 可能把 `driver2` 的进行中申诉清掉。  
**业界做法**：重置按司机号过滤。评测账号和演示账号再分开，见 [评测方案](./evaluation.md)。

## 7. 涉及文件

| 位置 | 改什么 |
|------|--------|
| [`brain/sql/schema.sql`](../brain/sql/schema.sql) 与 migrate | `user.driver_no`、`skill_pending` |
| [`brain/app/db/users.py`](../brain/app/db/users.py) | 读绑定司机号；种子 admin 绑定 |
| [`brain/app/agent/skills.py`](../brain/app/agent/skills.py) 等 | ContextVar；pending 改读写库 |
| [`brain/app/agent/product_skill.py`](../brain/app/agent/product_skill.py) | 司机号改读用户绑定 |
| [`brain/app/agent/trip_appeal_skill.py`](../brain/app/agent/trip_appeal_skill.py) | 同上；userid 不再用进程全局 |
| [`brain/app/agent/service.py`](../brain/app/agent/service.py) | 入口设置并清理请求上下文；会话互斥 |
| [`brain/app/mcp/client.py`](../brain/app/mcp/client.py) | 调用 limbs 时带内部 token |
| [`brain/app/main.py`](../brain/app/main.py) | CORS 白名单 |
| [`brain/.env.example`](../brain/.env.example) | 内部 token；演示司机号改为种子绑定说明 |
| limbs 过滤链 / MCP 入口 | 校验内部 token 与司机号一致性 |
| [`reality/sql/schema.sql`](../reality/sql/schema.sql) | 第二司机种子行程 |
| 重置脚本 | 按司机重置，避免互相清数据 |

建议落地顺序：

1. ContextVar 和显式传参，先消灭串号
2. 用户绑定司机号，消灭业务身份共用
3. limbs 内部 token，堵住绕过 brain 的入口
4. pending 落库和会话互斥，补上重启、多进程、双标签

## 8. 验证

1. 用户 A 与用户 B 同时退款：A 的确认卡和订单不会出现在 B 的会话里。
2. A 申诉、B 同时买卡：A 只动自己的行程，B 只动自己的司机售卖状态。
3. A 口头报 B 的司机号或行程号：服务端仍用 A 的绑定；reality 拒绝不属于 A 的行程。
4. 对话进行到一半重启 brain：退款 / 买卡确认卡还在，刷新后能继续。
5. 同一会话两个标签同时提问：第二路被拒绝或引导去续上当前 run。
6. 不带内部 token 直打 limbs MCP / REST：401。
7. 未绑定司机的账号发起申诉：明确失败，不落到 `990290045140`。
8. 切换登录账号后，看不到上一账号的进行中 pending。
9. 两个标签同时点同一张退款确认卡：只成功提交一次。
10. 知道用户 A 的 `session_id`，用用户 B 的 token 拉历史：拒绝。

并发回归可做成双浏览器或脚本同时打两个 token。评测文档把「串号」列为独立指标。

## 9. 和其他四份的边界

- 注入防护假定 userid 和司机号已经由本文固定，用户话改不了身份。
- 断线续传的 `run_id` 必须带 `userid` 校验，防止拿别人的 run 补事件。
- 限流按 userid 计数；本文先保证计数键不会因为串号算到别人头上。
- 评测要有双账号并发用例，但不在评测文档里重写绑定表结构。
- 申诉任务仍在 reality 执行。本文不改变审核 sleep 和 `task_id` 语义。
