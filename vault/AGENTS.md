# vault AGENTS

运营后台 API（Java）：知识库上传/试检索、记忆运营。只被 `vault-web` 调用；不承载对话编排。

## 运行

```bash
cp -n .env.example .env   # 首次：填 BAILIAN_KB_API_KEY / BAILIAN_MEMORY_API_KEY
make run-vault
# http://127.0.0.1:8090/actuator/health
```

配置：本目录 `.env`（git 忽略，与 brain 同模式）；`start-vault.sh` 启动前 `source .env`。  
鉴权：请求头 `X-Vault-Token: <VAULT_ADMIN_TOKEN>`（默认 `anima-vault-dev`）。

业务日志（logback，与 limbs 同模式）：`vault/logs/vault.log`  
Tomcat access：`vault/logs/vault-access.*.log`

对照顺序（上传/试检索时）：
1. `RequestLoggingFilter` 写入 MDC `traceId`（Header `X-Trace-Id`）
2. `[API] → in | POST /api/kb/...`（Controller）
3. `[业务]` / `[kb]`（KbService / BailianKbClient）
4. `[API] ← out | ...`

TraceId：`X-Trace-Id` → MDC `traceId` → logback `%X{traceId}`。  
串联：`grep <traceId> logs/vault.log`

## 主要路由

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/kb/documents` | 本地 meta 列表 |
| POST | `/api/kb/upload` | multipart 上传并导入知识库 |
| POST | `/api/kb/retrieve` | 知识试检索 |
| POST | `/api/memory/search` | 记忆试检索 |
| POST | `/api/memory/add` | 运营补录记忆 |
| DELETE | `/api/memory/nodes/{id}` | 删除记忆节点 |

百炼走 MAAS Bearer；双 Key 见 `application.yml` / env。
