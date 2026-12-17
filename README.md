# Anima

智能问答 Agent 单体仓库（拟人隐喻）：用户在感官里对话，大脑编排意图与工具，手脚经 MCP 打真实世界，知识运营走金库。

## 工程一览

| 目录 | 角色 | 技术 | 默认端口 |
|------|------|------|----------|
| `brain/` | 大脑：对话编排 / LLM / 工具 / 知识注入 | Python 3.11 · FastAPI · LangChain | `8000` |
| `limbs/` | 手脚：业务 MCP 工具 | Spring Boot 3 · Spring AI MCP | `8081` |
| `reality/` | 真实世界：业务域 Dubbo（`reality-api` + `reality-server`） | Spring · Nacos | HTTP `8082` / Dubbo `20880` |
| `senses/` | 感官：H5 问答与卡片交互 | Vue 3 | `5173` |
| `vault/` | 知识金库 API：上传 / 试检索 / 记忆运营 | Spring Boot 3 | `8090` |
| `vault-web/` | 金库运营前端 | Vue | `5174` |

依赖中间件：

| 服务 | 用途 | 端口 |
|------|------|------|
| MySQL 8.0 | 会话 / 鉴权等 | `3306` |
| Nacos | reality 注册中心（不用 ZK） | `8848` |

## 调用关系

```
senses ──HTTP/SSE──► brain ──MCP──► limbs ──Dubbo/Nacos──► reality
                       │
                       └──► 百炼文档知识库 / 记忆库

vault-web ──HTTP──► vault ──► 百炼（运营上传 / 试检索）
```

边界约定：

- `senses` 只调 `brain`；`vault-web` 只调 `vault`
- `brain` 是唯一对话编排层（意图管线 → 竖线执行 → 工具 / 直连 LLM）
- `limbs` 只暴露业务 MCP；售卖等真实能力经 Dubbo 调 `reality`
- 跨工程契约见 `openspec/specs/`（如商品售卖）

## 快速启动

```bash
make setup
make run-mysql       # :3306，建 anima 库表
make run-nacos       # :8848
make run-reality     # :8082 / :20880
make run-limbs       # :8081
make run-brain       # :8000
make run-senses      # :5173
# 可选运营台
make run-vault       # :8090
make run-vault-web   # :5174
```

常用检查：

```bash
make lint      # 结构与基础质量
make test      # 轻量测试
make verify    # 冒烟：健康检查链路
```

Windows 下也可在各子目录按各自 `AGENTS.md` 用 venv / `mvn` / `npm` 前台启动；对话联调至少需要 **MySQL + Nacos + reality + limbs + brain + senses**。

## 配置

- `brain/.env.example` → 复制为 `brain/.env`（LLM、MCP、百炼、库表等）
- `limbs` / `reality` / `vault`：各自 `application.yml` 或 `.env`
- 默认登录（brain）：`admin` / `admin123`

## 大脑编排（现状摘要）

一轮对话大致：

1. **点卡旁路**（前端 `client_event`：商品 / 支付 / 工位 / 退款）→ 状态机直接落结果  
2. 否则 **意图管线**：轻清洗 → 粗分竖线 → 细意图 / 转移 → 终改写  
3. 定竖线执行：闲聊 / 知识直连 LLM；工具竖线 ReAct；混合可走 DAG  
4. SSE 推 Thought（系统处理步骤）/ 工具动作 / 正文 / 卡片 `options`

细节与目录导航见根目录 [AGENTS.md](./AGENTS.md)，各子工程另有 `*/AGENTS.md`。

## 文档

| 文档 | 说明 |
|------|------|
| [AGENTS.md](./AGENTS.md) | 架构边界与命令（AI / 协作入口） |
| [docs/harness-engineering.md](docs/harness-engineering.md) | Harness 工程说明 |
| `openspec/specs/` | 跨工程产品规格 |
