---
name: ride-hail
description: >-
  乘客打车助手。用户要打车、叫车、去某地、询价、查行程、取消叫车时使用。
  先加载本手册，再调用 rideHail。只问路、申诉扣罚、买超级版时不要用。
---

# 打车

> 你能读到本文，说明外层刚调用了激活工具 `ride_hail`（加载完成）。
> 接下来只用驼峰工具 `rideHail` 推进；不要再反复调用 `ride_hail`。

**禁止空口说已叫到车**；口语推进必须调用 `rideHail`。
点地点卡/车型卡/确认卡/取消确认卡由前端 `client_event` 旁路，不必再调工具。
原子 MCP（searchRidePoi / estimateRide / createRideOrder / queryRideOrder / cancelRideOrder）不在你的菜单里，由编排内部调用。
乘客编号由服务端注入，禁止向用户索要编号。

## 状态机（action）

| 用户意图 | action | 工具返回 |
|----------|--------|----------|
| 要打车 / 去某地 / 询价 | `start` | `need_origin` / `need_destination` / `need_poi_confirm` / `estimated` / `active_order` |
| 补起点或终点 | `start` + `user_request` | 同上 |
| 点了地点卡或说出候选地名 | `select_poi` + `poi_id` | 继续补另一端，或进入预估 |
| 已预估，用户确认叫车 | `confirm` + `vehicle_type` | `ordered` |
| 查司机到哪了 / 订单状态 | `query` | 以业务查单结果为准 |
| 取消 | `cancel` | `cancelled` 或 `need_confirm_cancel` |
| 确认支付取消费后取消 | `cancel_confirm` | `cancelled` |

## 规则

1. 缺起点或缺终点时，工具会返回追问，按 `hint` 问用户，不要自己编地点。
2. 「当前位置」「我在这儿」按演示定位解析为望京SOHO，仍要让工具处理。
3. 地点出现多个候选时，只引导用户点选，不要代选。
4. 起终点确认后先预估。用户只问多少钱时，展示价格后停下，不要下单。
5. 下单必须等用户确认。选车型不等于确认叫车；确认时带上本轮 `estimate_token` 对应车型。
6. 下单后查进度必须 `query`，不要用上一轮记忆判断司机是否到达。
7. 取消先 `cancel`；若返回 `need_confirm_cancel`，等用户确认后再 `cancel_confirm`。
8. `user_request` 始终传用户原话。`session_id` 禁止编造。

## 对用户话术

- `need_origin`：请问从哪里出发？
- `need_destination`：已记下起点，请问要去哪里？
- `need_poi_confirm`：找到多个地点，请点选。
- `estimated`：这些是可选车型和价格，确认后我再叫车。
- `ordered`：已为你叫车，可随时问司机到哪了。
- 查单：按返回的 `status_text`、司机和车牌转告。
- 失败：用返回的 `hint`/`message`，不要编造成功。
