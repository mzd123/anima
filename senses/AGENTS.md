# senses

感官：Vue 3 H5 对话展示（眼耳——用户看见/听见 Agent），仅对接 `brain` 的 HTTP/SSE。

助手气泡支持 Markdown（标题/列表/代码块/表格等）；用户气泡为纯文本。打车地点/车型/确认/取消卡点击时带 `client_event`（`ride_poi` / `ride_vehicle` / `ride_confirm` / `ride_cancel`），行程状态卡只展示。

进页后按问答 `session_id` 拉历史（`GET /api/chat/history`）。问答 session 与登录 JWT 无关，闲置 30 分钟过期。
左侧近 7 天会话列表（`GET /api/chat/sessions`）；点进为只读回放。流式分层：`status`（首包前进度）→ `thinking`（模型推理）→ `action`（工具步骤）→ `token`（最终回答）；历史 meta 可回放。行程申诉等待审核时，流式中的 Tools 段展开并显示最近一步（如「平台自动审核中」）。

## 运行

```bash
npm install
npm run dev
```

代理：`/api` → `http://127.0.0.1:8000`
