# Anima — 智能问答 Agent 单体仓库

三个工程协同完成智能问答：

| 目录 | 角色 | 默认端口 |
|------|------|----------|
| `brain/` | 大脑：LangChain Agent，HTTP / SSE 编排 | `8000` |
| `limbs/` | 手脚：Spring Boot + Spring AI MCP 工具 | `8081` |
| `senses/` | 感官：Vue H5 对话展示 | `5173` |

```
用户(senses) --SSE/HTTP--> brain --MCP--> limbs
                                |--HTTP--> 外部接口
                                |--LLM--> 大模型
```

## 快速启动

```bash
make setup
make run-mysql      # MySQL 8.0 :3306
make run-limbs      # :8081
make run-brain      # :8000
make run-senses     # :5173
```

配置见 `brain/.env.example`、`limbs/.../application.yml`。
Harness 见 [docs/harness-engineering.md](docs/harness-engineering.md)。
