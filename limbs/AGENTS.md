# limbs

手脚：Spring Boot + Spring AI MCP Server，为 brain 提供工具能力。

## 职责

- 暴露 MCP 工具（知识检索等）
- 同步提供 REST 兜底 `/api/tools`，便于脚手架联调
- **不做**对话编排 / SSE 问答

## 运行

```bash
mvn spring-boot:run
```

- 健康检查：`GET http://127.0.0.1:8081/actuator/health`
- 工具列表：`GET http://127.0.0.1:8081/api/tools`
- 业务日志（logback）：`limbs/logs/limbs.log`

发问命中工具时，对照 brain 的 `[MCP]` 日志，本侧大致顺序：
1. `[入口]` HTTP 请求进 Filter（MDC 写入 traceId）
2. `[REST] POST /api/tools/{name}`
3. `[工具·searchKnowledge]` / `[工具·echoTime]` 执行与命中结果
4. `[入口]` 响应 status + costMs

TraceId：Header `X-Trace-Id` → MDC `traceId` → logback `%X{traceId}`。
与 brain 用同一值串联：`grep <traceId> ../brain/logs/brain.log logs/limbs.log`
