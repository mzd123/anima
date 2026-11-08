# Spec: kb-memory

## Purpose

为 Dawn 对话提供双路上下文：百炼**文档知识库**检索 FAQ/手册；百炼**原生记忆库**召回用户事实。运营走 `nvwa` / `nvwa-web`，浏览器与 `senses` 不直连百炼。

## Requirements

### Requirement: Dual Bailian credentials

系统 SHALL 使用两把独立 API Key：

1. 知识库 Key（`BAILIAN_KB_API_KEY`）仅用于文档知识库 Retrieve / 上传导入
2. 记忆库 Key（`BAILIAN_MEMORY_API_KEY`）仅用于记忆 add / search / delete

Workspace、知识库 `index_id`、记忆库 `memory_library_id` 来自环境变量，禁止硬编码密钥进仓库。

#### Scenario: Missing key degrades safely

- WHEN 某路 Key 或资源 ID 未配置
- THEN 该路跳过且不阻断对话；另一路仍可注入

### Requirement: Knowledge retrieve before answer

`brain` SHALL 在每轮对话组装输入时，用知识库 Key 对配置的 `BAILIAN_KB_INDEX_ID` 调用 Retrieve，将命中切片以 `SystemMessage` 注入（与退款状态提示同层），禁止在 `api` 层拼 Prompt。

#### Scenario: Hit injects context

- WHEN Retrieve 返回非空 nodes
- THEN 本轮模型输入包含「知识库参考」段落

### Requirement: Memory search before answer

`brain` SHALL 在同轮用记忆库 Key，按 `userid`（用户 ID，UUID）+ 本轮 query 调用记忆 search，将相关记忆注入 system。`user.id` 仅为表自增主键，业务与百炼一律使用 `userid`。

#### Scenario: User-scoped recall

- WHEN 用户 A 的对话触发 search
- THEN 请求携带百炼字段 `user_id=A.userid`（UUID）与配置的 `memory_library_id`

### Requirement: Memory write

`brain` SHALL 在回合结束后，将本轮 user/assistant 消息写入记忆库（add）；显式「记住…」类指令同样走 add。`nvwa` MAY 代运营补录。

#### Scenario: Turn sedimentation

- WHEN 一轮问答落库完成且记忆库已配置
- THEN brain 异步/同步调用 memory add，失败只记日志不回滚对话

### Requirement: Ops boundary

知识上传、知识试检索、记忆列表/删除/试检索 SHALL 由 `nvwa`（Java）对外提供 HTTP；`nvwa-web` 只调 `nvwa`。切块与向量化由百炼知识库完成。

#### Scenario: Upload flow

- WHEN 运营上传文件
- THEN nvwa 写 `kb_document_meta` → 租约上传 → addFile → 提交知识库导入任务 → 更新 meta 状态

### Requirement: Limbs FAQ demo

`limbs` 的本地 FAQ `searchKnowledge` SHALL 降级为演示/联调工具，正式知识以百炼知识库为准；对话主路径不再依赖 FAQ 硬编码内容。
