# Spec: ride-hail

## Purpose

乘客打车：收起终点 → 搜点 → 预估 → 用户确认后下单 → 查单/取消。编排对齐商品售卖：`SKILL.md` 是场景提示词，槽位和阶段在 brain 代码，订单真相在 reality。

## Requirements

### Requirement: Dual entry

系统 SHALL 提供：

1. 文档型激活工具 `ride_hail`（加载 `brain/skills/ride-hail/SKILL.md`）
2. 状态机工具 `rideHail(action=…)`

外层模型不得直接调用 `searchRidePoi` / `estimateRide` / `createRideOrder` / `queryRideOrder` / `cancelRideOrder`。

### Requirement: Slots before estimate

缺起点或缺终点时 SHALL 追问。多候选地点 SHALL 让用户点选。两端都落到唯一 `poi_id` 后才预估。

#### Scenario: Ambiguous Wanda

- WHEN 用户说终点是「万达」
- THEN 返回三家万达广场候选，不得擅自选定一家并下单

### Requirement: Quote then confirm

预估 SHALL 先于下单。用户只询价时 SHALL 展示价格并停止。创建订单 SHALL 发生在用户确认之后。

#### Scenario: Quote only

- WHEN 用户问「从望京SOHO到国贸多少钱」
- THEN 返回车型价格，不创建订单

### Requirement: Reality owns trip status

下单后的匹配、接单、到达、行程中、完成 SHALL 以 reality 查单结果为准。取消规则、取消费、乘客归属、预估 token 有效期也由 reality 执行。

#### Scenario: Query after order

- WHEN 订单已创建且用户问司机到哪了
- THEN brain 调用 `queryRideOrder`，按返回的 `status` 回答

### Requirement: Passenger injected

乘客编号 SHALL 由服务端注入，禁止向用户索要。
