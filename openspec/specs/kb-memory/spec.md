# Spec: kb-memory

## Purpose

为 Anima 对话提供双路上下文：百炼**文档知识库**检索 FAQ/手册；百炼**原生记忆库**召回用户事实。运营走 `vault` / `vault-web`，浏览器与 `senses` 不直连百炼。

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

### Requirement: Query pipeline before knowledge retrieve

`brain` SHALL 在知识检索前执行查询管线：

1. **轻清洗**（去噪）：去掉明显情绪套话/过量标点；不在此阶段做检索术语改写
2. **会话指代补全**（`QUERY_CONTEXTUALIZE_ENABLED`，默认真）：结合近几轮历史把「这个/那个/呢」等补成完整问题；失败 fail-open
3. **检索向 Query 改写**（可选，`QUERY_REWRITE_ENABLED`）：将补全后文本规范化为检索用语；错误码/订单号等 keep token 必须保留；失败 fail-open
4. HumanMessage 仍使用用户原话；路由/记忆优先用 `contextualized`；Retrieve 使用 `retrieval_query`

#### Scenario: Rewrite failure falls back

- WHEN 改写 LLM 不可用或解析失败
- THEN 仍用轻清洗/指代补全后的文本检索，对话不中断

#### Scenario: Deixis follows prior topic

- WHEN 用户续问「那这个怎么办」且历史有主题
- THEN `contextualized` 含上一轮主题，不再仅是孤立代词

### Requirement: Knowledge recall confidence gate

Retrieve 之后 `brain` SHALL 做结果驱动的召回置信度判断（非检索前策略硬分类）：

- 无命中 → 低置信
- 命中均无 score → 放行（fail-open）
- 有 score 且 top1 `< KB_MIN_SCORE` → 低置信；可注入「证据不足」提示，约束模型勿编造条款

#### Scenario: Low score warns model

- WHEN top1 score 低于阈值且 `KB_LOW_CONFIDENCE_HINT=true`
- THEN system 注入含「低置信」说明的知识参考段落

### Requirement: Low-confidence remediate once

当首轮召回置信不足且 `KB_REMEDIATE_ENABLED=true` 时，`brain` SHALL 再补救至多一轮：

- `multi_query`：生成若干查询变体并行 Retrieve 后去重合并
- `hyde`：假想说明文 / Query2Doc 拼接后再 Retrieve
- `auto`：优先 Multi-Query，可叠加 HyDE

补救后仍低置信 → 继续走低置信提示，不得无限重试。

#### Scenario: Remediate improves or stops

- WHEN 首轮 top1 过低
- THEN 系统最多再检索一轮变体/HyDE，并记录补救策略日志

### Requirement: Knowledge sub-query decompose

当主查询含并列/多意图信号且 `KB_DECOMPOSE_ENABLED=true` 时，`brain` SHALL 拆出检索子查询，与主 `retrieval_query` 一并 Retrieve 后去重合并；失败 fail-open 只用主查询。

#### Scenario: Parallel intents get multiple retrieves

- WHEN 用户问「退款规则是什么，另外自动续费怎么关」
- THEN 系统至少用 2 个检索查询打知识库并合并命中

### Requirement: Skill hard routing and task plan

`brain` SHALL 在执行前做技能路由（可多标签），并按路径分发：

- 路由两层：先**规则解析**抽信号，再由 **LLM 最终判定** labels/primary（`SKILL_ROUTER_LLM`，默认真）；LLM 失败 fail-open 回退规则
- 标签覆盖闲聊 / 知识 / 退款 / 报修 / 买卡 / mixed
- **闲聊 / 知识竖线**：直连 LLM，不跑 ReAct
- **工具竖线**：仅在过滤后的工具子集上跑 ReAct（ReAct 不是全局路由器）
- **混合竖线**（`DAG_EXECUTOR_ENABLED`）：按任务 DAG 真执行——知识任务产出 → 注入下游 → 工具 ReAct →（可选）融合汇总
- mixed 时拆任务并标 `depends_on`（如「先资格再退款」则知识先于工具）
- 工具/混合路径可做统一抽槽校验；缺参先澄清，争议/用户要求时可提示转人工

#### Scenario: Mixed plan orders knowledge before refund

- WHEN 用户说「先看退款资格再帮我退」
- THEN 任务计划中知识任务先于退款工具任务，且退款任务 depends_on 知识任务

#### Scenario: Mixed DAG runs knowledge before tool

- WHEN 路径为 mixed 且 DAG 开启
- THEN 知识任务先产出文本产物，再进入工具 ReAct，最终可融合分点回答

#### Scenario: Chitchat skips ReAct

- WHEN 路由为闲聊
- THEN 系统不创建工具循环，直接流式生成回答

### Requirement: Memory search before answer

`brain` SHALL 在同轮用记忆库 Key，按 `userid`（用户 ID，UUID）+ 本轮 query 调用记忆 search，将相关记忆注入 system。`user.id` 仅为表自增主键，业务与百炼一律使用 `userid`。

#### Scenario: User-scoped recall

- WHEN 用户 A 的对话触发 search
- THEN 请求携带百炼字段 `user_id=A.userid`（UUID）与配置的 `memory_library_id`

### Requirement: Memory write

`brain` SHALL 在回合结束后，将本轮 user/assistant 消息写入记忆库（add）；显式「记住…」类指令同样走 add。`vault` MAY 代运营补录。

#### Scenario: Turn sedimentation

- WHEN 一轮问答落库完成且记忆库已配置
- THEN brain 异步/同步调用 memory add，失败只记日志不回滚对话

### Requirement: Ops boundary

知识上传、知识试检索、记忆列表/删除/试检索 SHALL 由 `vault`（Java）对外提供 HTTP；`vault-web` 只调 `vault`。切块与向量化由百炼知识库完成。

#### Scenario: Upload flow

- WHEN 运营上传文件
- THEN vault 写 `kb_document_meta` → 租约上传 → addFile → 提交知识库导入任务 → 更新 meta 状态

### Requirement: Limbs FAQ demo

`limbs` 的本地 FAQ `searchKnowledge` SHALL 降级为演示/联调工具，正式知识以百炼知识库为准；对话主路径不再依赖 FAQ 硬编码内容。
