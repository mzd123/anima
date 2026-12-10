# 联调说明（非运行时权威）

**运行时商品列表只信** `estimateProduct` 返回；卡片上的 `skuId` / 价格 / `applyOrderToken` 以 MCP 为准。

limbs 真 Dubbo：

1. `estimateProduct(driverNo)` → `DriverVipApi#driverVipHome`
2. `createProductOrder(driverNo, skuJson)` → `DriverVipApi#applyOrderByCredit`
3. `confirmProductPay(orderId)` → `DriverVipApi#buy`

试调司机号：brain / 环境变量 `LIMBS_TEST_DRIVER_NO`。

# 卡片字段

| kind | 主键 | 点击回传 |
|------|------|----------|
| `product` | `skuId` | `skuId`（`orderId` 为空） |
| `pay` | `orderId` | `orderId`（可带 `skuId` 展示） |
| `success` | `orderId` | 不回传 |

# 内部 MCP（外层不可见）

estimateProduct(driverNo) → createProductOrder(driverNo, skuJson) → confirmProductPay(orderId)
