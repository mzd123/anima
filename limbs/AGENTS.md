# limbs

手脚：Spring Boot + Spring AI MCP Server，为 brain 提供工具能力。

## 职责

- 暴露 MCP 工具：Streamable HTTP `POST /mcp`
- 商品售卖经 Dubbo（Nacos）调 **reality** 的 `SuperVipService`
- 行程申诉经 Dubbo 调 **reality** 的 `AppealService`（`submitTripAppeal` / `getAsyncTask`），limbs 只做短调用代理
- 乘客打车经 Dubbo 调 **reality** 的 `RideHailService`（`searchRidePoi` / `estimateRide` / `createRideOrder` / `queryRideOrder` / `cancelRideOrder`）
- **不做**对话编排；注册中心为 Nacos，**不用 ZK**

## 运行

```bash
make run-nacos
make run-reality
cp -n .env.example .env
make run-limbs
```

配置：`LIMBS_DUBBO_NACOS`（默认 `127.0.0.1:8848`）。