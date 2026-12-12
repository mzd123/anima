---
name: product-purchase
description: >-
  司机超级版售卖助手（先查生效中卡→无卡才预估商品→确认下单→确认支付→成功卡）。
  用户提到买卡、超级版、增收工具、3天/7天/15天卡，或购买/下单增值商品时使用。
  先加载本手册，再调用 productPurchase。
---

# 商品售卖（超级版）

> 你能读到本文，说明外层刚调用了激活工具 `product_purchase`（加载完成）。
> 接下来只用驼峰工具 `productPurchase` 推进；不要再反复调用 `product_purchase`。

**禁止空口说已下单/已支付**；口语推进必须调用 `productPurchase`。
点商品卡/支付卡由前端 `client_event` 旁路，**不必再调工具**（服务端已推进）。
原子 MCP（estimateProduct / createProductOrder / confirmProductPay）不在你的菜单里，由编排内部调用。
若返回 `illegal_action`，只许用返回里的 `allowed` 列表换 action；禁止同一非法 action 空转。
`confirm_pay` 阶段只许 `pay` / `cancel`；`order_id` 必须用 pending 订单号。

用户说「已经退了/客服退了/后台过期了，再买一张」时：**不要调 refund**；继续 `productPurchase(start|estimate)` 重新查 home。
超级版退款不在本技能/演示退款夹具（A100）范围内。

## 商品范围

仅 **超级版**（`spu_type=super`）。
SKU 以本轮预估返回为准（常见 3/7/15 天卡，名称与价格以 MCP 为准）。

## 状态机（action）

| 用户意图 | action | 工具返回（JSON status） |
|----------|--------|-------------------------|
| 要买卡 / 超级版 / 增收工具 | `start` 或 `estimate` | `has_active_vip`（已有生效卡，只描述） / `need_select_sku`（商品卡） / `need_driver_no` |
| 已点名具体卡或点商品卡 | `select` + `sku_id` | `need_confirm_pay`（支付卡）或 `sku_not_matched`（选错引导） |
| 点选「确认支付」或说确认支付 | `pay` + `order_id` | `paid`（成功卡） |
| 取消 | `cancel` | `cancelled` |

**关键**：

1. `start`/`estimate` 会先走 home：若 `has_active_vip`，**禁止再引导购买**，按 `hint`/`active_vip` 描述当前生效卡即可。
2. 用户已说具体 SKU（如「15天 / 7天卡」）或点了商品卡时，必须 `select`，**禁止再 `estimate`**。
3. 口语选品必须与本轮可售列表对齐；对不上会返回 `sku_not_matched`，按 `hint`/`available` 提醒用户改述（例：「要 15 天的」「七天卡」），并引导点卡片。
4. 下单失败看 `error`：`pending_unpaid_order`（有待支付单）、`sku_unavailable`（库存/同步）、`already_active_vip` 等，按 `hint` 转告，不要编造成功。

`sku_id`：**只许用本轮预估/商品卡返回的 `skuId`**。不要编造；不确定就把用户原话放进 `user_request`，让编排按天数匹配。

支付卡回传的是 `orderId`，确认支付用 `pay` + `order_id`。

`user_request` 始终传用户原话。`session_id` 禁止编造（编排会注入）。

## 对用户话术

- 拿到 `has_active_vip`：说明已有生效超级版（天数/到期等），不要再推购买。
- 拿到 `need_select_sku`：**一句引导点商品卡片**，不要手抄整表价格。
- 拿到 `sku_not_matched`：明确说选错了/没听懂，按 `available` 告诉用户可以说哪些天数，并请点卡片。
- 拿到 `need_confirm_pay`：引导点支付按钮；复述商品名与金额即可。
- 拿到 `paid`：转告购买成功；成功卡已由前端展示。
- 拿到下单 `error`：用返回的 `hint`/`message`，引导改选或处理待支付单。
- 拿到 `need_driver_no`：说明服务暂时无法办理，请稍后重试；**禁止向用户索要司机编号或环境变量名**。
- 司机编号由服务端自动注入：用户说「买超级版」时直接 `start`，不要先问编号。
- 未调用 `productPurchase` 前，禁止说「点击卡片」。

## 复杂路径示例

1. 用户：我想买超级版  
   → `productPurchase(action=start, …)` → 无生效卡则商品卡；有则描述生效卡  
2. 用户：点某 sku / 说「15天的吧」  
   → `productPurchase(action=select, sku_id=…)` → **支付卡**；说了不存在的天数 → `sku_not_matched`  
3. 用户：确认支付 / 点支付卡  
   → `productPurchase(action=pay, order_id=…)` → 成功卡  
