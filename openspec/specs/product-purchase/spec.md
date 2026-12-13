# Spec: product-purchase

## Purpose

司机购买**超级版**增值商品的多步对话技能：查生效中卡 →（无卡）预估列表 → 确认下单 → 确认支付 → 成功卡片。

编排在 `brain`（文档型 `product_purchase` + 状态机 `productPurchase`）；原子能力由 `limbs` MCP 经 Dubbo（Nacos）调用 `reality` 的 `SuperVipService`。`senses` 只渲染 SSE `options` 卡片。

## Requirements

### Requirement: Dual entry like workplace-repair

系统 SHALL 提供：

1. 文档型激活工具 `product_purchase`（加载 `brain/skills/product-purchase/SKILL.md`）
2. 状态机工具 `productPurchase(action=…)`（推进流程并调用 MCP）

外层模型不得直接调用 `estimateProduct` / `createProductOrder` / `confirmProductPay`（记入 `INTERNAL_MCP_TOOLS`）。

#### Scenario: Activate then drive

- WHEN 用户表达购买超级版/买卡/增收工具意图
- THEN 模型先 `product_purchase`，再按手册调用 `productPurchase`

### Requirement: Home gate before sell

预估 MCP SHALL 调用 `reality.SuperVipService#estimate`，入参含 `driverNo`。

- 响应 SHALL 包含 `hasActiveVip`；若有生效卡 SHALL 带 `activeVip`（cardType/到期/承诺增收等）
- WHEN `hasActiveVip=true`
- THEN brain SHALL 返回 `status=has_active_vip`，描述当前卡，**不得**推送可购商品卡、不得下单
- WHEN 无生效卡
- THEN 才以 `estimateProduct` 的 `skus` 推送商品卡；缺 `driverNo` 时返回 `need_driver_no`

#### Scenario: Active vip blocks purchase

- WHEN home 显示司机已有生效超级版
- THEN 前端可展示「生效中」卡，对话只描述权益/到期，不进入选购

#### Scenario: Clear super estimates

- WHEN 用户要买超级版且司机号可用且无生效卡
- THEN 调用 `estimateProduct(driverNo)`，并以 `options` 卡片列出 SKU

### Requirement: Oral SKU match against estimate catalog

选品 SHALL 用本轮预估目录匹配用户描述（`cardType` + 中文/阿拉伯天数，如「15天」「十五天卡」）。

- 用户已点名天数时，SHALL 优先按天数对齐，不得回落模型误传的其它 `skuId`
- WHEN 描述对不上任何可售 SKU
- THEN 返回 `sku_not_matched`，带 `available` 与引导话术，并保留/重推商品卡

#### Scenario: Fifteen day oral select

- WHEN 目录含 15 天卡且用户说「那15天的呢」
- THEN 下单 15 天卡对应 `skuId`，不得下成 3 天卡

#### Scenario: Unknown sku guided

- WHEN 用户说「30天卡」或目录外名称
- THEN `sku_not_matched`，提示可售天数并请点卡片或按「3/7/15天卡」描述

### Requirement: Order then pay via reality Dubbo

- 用户点选/说出 SKU → `createProductOrder(driverNo, skuJson)` → `SuperVipService#createOrder` → 推送「确认支付」卡片（`kind=pay`）
- 用户确认支付 → `confirmProductPay(orderId)` → `SuperVipService#confirmPay` → 成功则推送「购买成功」卡片（`kind=success`）；未成功不得展示成功卡
- `skuJson` SHALL 使用本轮预估返回的 SKU 对象（含 `applyOrderToken` / `spuNo` / `cardType` 等）
- 下单 RPC 失败时 limbs SHALL 返回结构化 `error`（如 `pending_unpaid_order` / `sku_unavailable`）与 `message`/`hint`；brain SHALL 按内容引导，并停留在可选品阶段

#### Scenario: Pending unpaid order

- WHEN applyOrderByCredit 因待支付订单失败
- THEN 返回 `error=pending_unpaid_order`（或等价），提示先处理原单或改选，不展示支付成功卡

#### Scenario: Card field split

- WHEN 推送商品卡
- THEN `kind=product`，带 `skuId`，`orderId` 为空；前端点击回传 `skuId`
- WHEN 推送支付/成功卡
- THEN `kind=pay|success`，带真实 `orderId`（生效中卡可用 cardNo）；支付卡点击回传 `orderId`

#### Scenario: Pay success

- WHEN 支付确认成功（MCP `confirmProductPay` ok）
- THEN SSE `options` 含成功卡，且对话可正常结束

### Requirement: Stage hard gate and card click bypass

系统 SHALL：

1. 按 `pending.stage` 硬拒绝非法 `action`（如 `confirm_pay` 禁止 `estimate`/`select`/`start`；`active_vip` 禁止 `select`/`pay`）
2. `confirm_pay` 支付时强制绑定 pending `order_id`，拒绝模型编造的其它订单号
3. senses 点商品卡/支付卡时，请求体带 `client_event`；brain 旁路推进状态机，不经 ReAct 猜 action

#### Scenario: Illegal action rejected

- WHEN stage=`confirm_pay` 且模型调用 `productPurchase(action=estimate)`
- THEN 返回 `status=error, error=illegal_action`，不改订单状态

#### Scenario: Card click bypass

- WHEN stage=`select_sku` 且请求含 `client_event={kind:product, skuId}`
- THEN 直接 `select` 出支付卡，SSE 含 `kind=pay`，本轮可不调 LLM
- WHEN stage=`confirm_pay` 且 `client_event={kind:pay, orderId}`
- THEN 直接支付；MCP 成功后出成功卡
