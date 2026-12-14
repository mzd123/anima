# Harness Engineering

Anima 的 harness 是面向 AI Agent 协作的轻量质量约束：前馈（规范注入）+ 反馈（脚本检查）。

## 组成

| 组件 | 作用 |
|------|------|
| `AGENTS.md` / 子工程 `AGENTS.md` | 前馈：架构、边界、命令 |
| `openspec/` | 前馈：能力规格与变更提案 |
| `harness/config/environment.json` | 环境版本声明 |
| `harness/scripts/*` | 初始化与启停 |
| `scripts/lint.sh` / `test.sh` / `verify/` | 反馈：检查与冒烟 |
| `Makefile` | 统一入口 |

## 原则

1. **边界清晰**：senses 不直连 MCP/LLM；limbs 不做对话编排；brain 是唯一 Agent 编排层。
2. **契约优先**：跨工程接口变更先落 openspec，再改实现。
3. **可验证**：`make verify` 至少覆盖健康检查；本地可无真实大模型 key 时用 mock 模式。
4. **少而硬**：规范写在 AGENTS.md，避免散落 README 长文。
