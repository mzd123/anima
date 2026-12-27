# 乘客打车落地说明

> 范围：按 [Skill 探讨纪要](./skill-discussion.md) 里对齐的分工，把乘客打车做成可演示链路。  
> 规格：[openspec/specs/ride-hail/spec.md](../openspec/specs/ride-hail/spec.md)

## 1. 要解决什么

用户说「我要打车」「从望京SOHO到国贸」「多少钱」「司机到哪了」「取消叫车」时，系统要能：

1. 缺起点或缺终点就追问，不编地点
2. 「万达」这类重名地点先让用户点选
3. 两端确认后先预估；只询价就停在价格，不叫车
4. 用户确认后才下单
5. 下单后查进度以 reality 查单为准，不用上一轮对话记忆
6. 乘客编号由服务端注入，不向用户索要

没有真实地图。地点来自 `ride_poi` 种子；用户说「当前位置」时落到望京SOHO。

## 2. 分层

| 层 | 职责 |
|----|------|
| senses | 渲染地点/车型/确认/取消/行程卡；点卡带 `client_event`，只调 brain |
| brain | 路由到打车；`SKILL.md` 是场景提示词；槽位和阶段在 `ride_skill.py`；原子 MCP 不进外层菜单 |
| limbs | 薄 MCP 适配，Dubbo 调 `RideHailService`，不保存订单 |
| reality | POI、预估价、订单、派单模拟、取消费、乘客归属校验 |

```mermaid
flowchart LR
  UI[senses] -->|HTTP/SSE| Brain[brain]
  Brain -->|MCP POST /mcp| Limbs[limbs]
  Limbs -->|Dubbo / Nacos| Reality[reality]
  Reality --> DB[(ride_poi / ride_estimate / ride_order)]
```

和商品售卖同一范式：

- 文档型工具 `ride_hail` 加载 `brain/skills/ride-hail/SKILL.md`
- 状态机工具 `rideHail` 推进流程
- `searchRidePoi` / `estimateRide` / `createRideOrder` / `queryRideOrder` / `cancelRideOrder` 记在 `INTERNAL_MCP_TOOLS`

## 3. 状态机

对话阶段存在 brain 进程内 `_PENDING[session_id]`。订单真相在 `ride_order`。

| stage | 含义 | 允许的 action |
|-------|------|----------------|
| need_origin | 缺起点 | start / cancel |
| need_destination | 缺终点 | start / cancel |
| need_poi_confirm | 地点有多个候选 | select_poi / start / cancel |
| estimated | 已预估，等确认 | confirm / start / estimate / cancel |
| in_trip | 已下单 | query / cancel / start |
| confirm_cancel | 接单后取消要确认取消费 | cancel_confirm / query / cancel |
| done / cancelled | 结束 | start / query / cancel |

```mermaid
stateDiagram-v2
  [*] --> need_origin: 只说打车
  [*] --> need_poi_confirm: 地点有歧义
  [*] --> estimated: 起终点都唯一
  need_origin --> need_destination: 起点已确认
  need_destination --> need_poi_confirm: 终点有歧义
  need_destination --> estimated: 终点已确认
  need_poi_confirm --> need_destination: 选完起点
  need_poi_confirm --> estimated: 选完终点
  estimated --> estimated: 改终点后重估
  estimated --> in_trip: 用户确认叫车
  in_trip --> in_trip: query 以查单为准
  in_trip --> confirm_cancel: 司机已接单后取消
  in_trip --> cancelled: 匹配中免费取消
  confirm_cancel --> cancelled: 确认取消费
  in_trip --> done: 行程完成
```

## 4. 主流程

```mermaid
sequenceDiagram
  participant U as 用户
  participant S as senses
  participant B as brain rideHail
  participant L as limbs MCP
  participant R as reality

  U->>S: 从望京SOHO到国贸
  S->>B: SSE
  B->>L: queryRideOrder 查是否已有进行中订单
  B->>L: searchRidePoi 望京SOHO / 国贸
  L->>R: searchPoi
  B->>L: estimateRide
  L->>R: estimate 写入 estimate_token
  B-->>S: 车型卡 + 确认叫车卡
  U->>S: 点确认叫车
  S->>B: client_event ride_confirm
  B->>L: createRideOrder
  L->>R: createOrder
  B->>L: queryRideOrder
  B-->>S: 已叫车，正在匹配司机
  U->>S: 司机到哪了
  S->>B: 文本旁路 query
  B->>L: queryRideOrder
  R-->>B: 按创建后秒数推进 matching/accepted/arrived/in_trip/completed
```

询价路径在预估后结束，不出现确认卡，也不调用 `createRideOrder`。

## 5. 槽位怎么抽

`ride_skill._extract_slots` 只补对话槽，不直接下单：

- 「从 A 到/去 B」一次填两端
- 「打车去 B」「去 B」补终点
- 「我在 A」「当前位置」补起点；当前位置映射望京SOHO
- 正在追问起点/终点时，整句当作地点
- 「多少钱」记 `quote_only`，并从地点尾巴上剥掉，避免拿「国贸多少钱」去搜点

搜点规则：

- 0 条：`poi_not_found`，请用户换个说法
- 1 条，或名称完全相等且唯一：直接绑定 `poi_id`
- 多条（如「万达」三家店）：出地点卡，等 `select_poi`

起终点文本变化会清掉已绑定 poi 和旧 `estimate_token`，必须重新预估。

## 6. reality 规则

预估：`km = 3 + abs(seq差) * 2.4`，票价 `km * 单价 + 8`。车型快车 / 专车 / 特惠。`estimate_token` 10 分钟有效，且必须属于当前乘客。

下单：同一乘客同时只能有一笔进行中订单。确认时校验 token、车型、归属。

行程按 `created_at` 经过的秒数推进：

| 经过时间 | 状态 |
|----------|------|
| < 12s | matching 匹配中 |
| < 24s | accepted 已接单，司机王师傅 / 京A·D1024 |
| < 40s | arrived 已到达 |
| < 80s | in_trip 行程中 |
| 之后 | completed |

取消：

- 尚未下单：只结束对话流程
- matching：免费取消
- accepted / arrived：首次返回 `requiresConfirmation`，确认后收取 5.00
- in_trip / completed：不可取消

查单、取消、查进行中订单时都会先按上面的秒数刷新状态。

## 7. 旁路与路由

点卡不经模型：

- `ride_poi` → `select_poi`
- `ride_vehicle` / `ride_confirm` → `confirm`
- `ride_cancel` → `cancel_confirm`
- `ride_status` 只展示

流程进行中的短回复也可文本旁路：补地点、确认叫车、查司机、取消。

路由：

- 「打车 / 叫车 / 从A到B / 取消叫车」→ `tool_ride`
- 「申诉 / 违约金」仍走申诉，不进打车
- 打车 pending 占用会话时，「取消订单」留在打车，不进退款

乘客号读 `LIMBS_TEST_DRIVER_NO`，与售卖/申诉同一演示身份。

## 8. 测试场景

单测在 `brain/tests/test_ride_skill.py`，内部 `_call_limbs` 用假实现。覆盖：

| 场景 | 期望 |
|------|------|
| 未配置乘客号 | `need_passenger`，不向用户要编号 |
| 只说打车 | 先问起点，再问终点 |
| 从望京SOHO到万达 | 三家店候选卡，点选后预估 |
| 从望京SOHO到国贸多少钱 | 预估且 `quote_only`，不调用下单 |
| 未预估就 confirm | `illegal_action` |
| 确认叫车 | 创建订单，随后用返回的 orderId 查单 |
| 点地点卡再点确认卡 | 旁路推进到 ordered |
| 司机到哪了 | 返回假查单给出的 accepted / 王师傅 |
| 未下单就取消 | 直接 cancelled |
| 接单后取消 | 先 `need_confirm_cancel`，确认后 cancelled |
| 已有进行中订单再打车 | 转去查那一单，不新建 |
| 预估后改终点 | 重新 estimate |
| 口语「专车」 | `vehicleType=premier` |
| token 过期 | 自动重估，停在 estimated |
| 火星基地 | `poi_not_found` |
| 当前位置到国贸 | 起点按望京SOHO 搜索 |
| 原子 MCP | 不在外层菜单 |

另有路由/手册用例：`test_md_skills.py`、`test_skill_router_planner.py`。

## 9. 本地怎么跑

```text
1. 应用 reality/sql/migrate_ride_hail.sql
2. 重启 reality、limbs（旧进程里没有 RideHailService）
3. brain 若已 --reload，Python 改动会自动加载
4. 打开 senses :5173，说「从望京SOHO到国贸」
```

日志关键字：brain 搜 `[打车]`，limbs 搜 `[工具] → in | name=searchRidePoi`，reality 搜 `[reality] → rideEstimate`。

## 10. 代码落点

| 路径 | 作用 |
|------|------|
| `reality/sql/migrate_ride_hail.sql` | 表和 POI 种子 |
| `reality-api/.../RideHailService.java` | Dubbo 契约 |
| `reality-server/.../RideHailServiceImpl.java` | 计价、下单、状态推进、取消 |
| `limbs/.../RideHailTools.java` | MCP 工具 |
| `brain/skills/ride-hail/SKILL.md` | 场景手册 |
| `brain/app/agent/ride_skill.py` | 槽位、阶段、旁路、内部 MCP |
| `senses/src/App.vue` | 打车卡片 |
