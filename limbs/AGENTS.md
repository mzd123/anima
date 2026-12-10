# limbs

手脚：Spring Boot + Spring AI MCP Server，为 brain 提供工具能力。

## 职责

- 暴露 MCP 工具（知识检索、案例夹具、工位报修、商品售卖等）：Streamable HTTP `POST /mcp`
- brain 主链路走 MCP Streamable HTTP；`/api/tools` 仅作人工联调兜底
- **不做**对话编排 / SSE 问答；商品售卖原子能力：`estimateProduct` / `createProductOrder` / `confirmProductPay`

## 运行

```bash
cp -n .env.example .env   # 首次：按需改 LIMBS_DUBBO_*
make run-limbs
# http://127.0.0.1:8081/actuator/health
```

配置：本目录 `.env`（git 忽略，与 brain/nvwa 同模式）；`start-limbs.sh` / `LimbsApplication` 启动前加载。  
`limbs.dubbo.*` 不写在 `application.yml`，只从 `.env` 注入；未配则不启用。

- 健康检查：`GET http://127.0.0.1:8081/actuator/health`
- MCP Streamable HTTP：`POST http://127.0.0.1:8081/mcp`
- REST 兜底（可选）：`GET/POST http://127.0.0.1:8081/api/tools`
- 业务日志（logback）：`limbs/logs/limbs.log`

### Dubbo 超级版预估（试调）

在 `limbs/.env` 设 `LIMBS_DUBBO_ENABLED=true`（需 VPN）。对不上服务时改 `LIMBS_DUBBO_VERSION` / `LIMBS_DUBBO_GROUP`。

```bash
curl -s -X POST http://127.0.0.1:8081/api/tools/estimateProduct \
  -H 'Content-Type: application/json' \
  -d '{"spuType":"super","driverNo":123456789}'
```

发问命中工具时，对照 brain 的 `[MCP]` 日志，本侧大致顺序：
1. `[入口]` HTTP 请求进 Filter（MDC 写入 traceId）
2. `[REST] POST /api/tools/{name}`
3. `[工具·searchKnowledge]` / `[工具·echoTime]` 执行与命中结果
4. `[入口]` 响应 status + costMs

TraceId：Header `X-Trace-Id` → MDC `traceId` → logback `%X{traceId}`。
与 brain 用同一值串联：`grep <traceId> ../brain/logs/brain.log logs/limbs.log`
