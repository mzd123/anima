/**
 * 通过 fetch + ReadableStream 消费 SSE（POST /api/chat/stream）。
 *
 * 鉴权：authHeaders() 自动加 Authorization: Bearer <token>（token 不在 body）。
 * 事件：
 *   session  → 拿到/确认 session_id
 *   status   → 首包思考前进度（preparing / retrieving / generating）
 *   thinking → 模型真实思考（reasoning 增量，带 seg 段号）
 *   action   → 工具调用等准备动作（带 seg）
 *   token    → 最终回答增量
 *   options  → 订单卡片
 *   done     → 本轮结束
 *   error    → 服务端异常
 *
 * 历史：GET /api/chat/history?session_id=…（问答 session，与登录无关）
 * 列表：GET /api/chat/sessions?days=7
 */
import { authHeaders, handleUnauthorized } from './auth'

/** 按问答 session 拉历史；view=true 只读回放（不要求 30 分钟活跃） */
export async function fetchChatHistory(sessionId, { view = false, onNeedLogin } = {}) {
  const q = new URLSearchParams()
  if (sessionId) q.set('session_id', sessionId)
  if (view) q.set('view', 'true')
  const resp = await fetch(`/api/chat/history?${q}`, {
    method: 'GET',
    headers: authHeaders({ Accept: 'application/json' }),
  })
  if (handleUnauthorized(resp.status, onNeedLogin)) {
    throw new Error('未登录或凭证已过期')
  }
  if (!resp.ok) {
    throw new Error(`history failed: ${resp.status}`)
  }
  return resp.json()
}

/** 近 N 天会话列表（标题=首条用户输入） */
export async function fetchChatSessions({ days = 7, onNeedLogin } = {}) {
  const q = new URLSearchParams({ days: String(days) })
  const resp = await fetch(`/api/chat/sessions?${q}`, {
    method: 'GET',
    headers: authHeaders({ Accept: 'application/json' }),
  })
  if (handleUnauthorized(resp.status, onNeedLogin)) {
    throw new Error('未登录或凭证已过期')
  }
  if (!resp.ok) {
    throw new Error(`sessions failed: ${resp.status}`)
  }
  return resp.json()
}

export async function streamChat(
  message,
  {
    sessionId,
    clientEvent,
    onSession,
    onStatus,
    onThinking,
    onAction,
    onToken,
    onOptions,
    onDone,
    onError,
    onNeedLogin,
    signal,
  } = {},
) {
  // body 只有业务字段；凭证与 TraceId 在 Header（见 authHeaders）
  const body = { message, session_id: sessionId || null }
  if (clientEvent && typeof clientEvent === 'object') {
    body.client_event = clientEvent
  }
  const resp = await fetch('/api/chat/stream', {
    method: 'POST',
    headers: authHeaders({
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    }),
    body: JSON.stringify(body),
    signal,
  })

  // 401：清本地登录态并回调回登录页
  if (handleUnauthorized(resp.status, onNeedLogin)) {
    throw new Error('未登录或凭证已过期')
  }
  if (!resp.ok) {
    throw new Error(`stream failed: ${resp.status}`)
  }

  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  /** 解析一块 SSE（以空行分隔的 event/data 帧） */
  const flushPart = (part) => {
    const lines = part.split(/\r?\n/)
    let event = 'message'
    const dataLines = []
    for (const line of lines) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
    }
    const data = dataLines.join('\n')
    if (!data) return
    try {
      const payload = JSON.parse(data)
      if (event === 'session' && payload.session_id) {
        onSession && onSession(payload)
      }
      if (event === 'status' && (payload.phase || payload.message)) {
        onStatus && onStatus(payload)
      }
      if (event === 'thinking' && payload.content != null) {
        onThinking && onThinking(payload.content, payload.seg ?? 0)
      }
      if (event === 'action' && payload.content != null) {
        onAction && onAction(payload.content, payload.seg ?? 0)
      }
      if (event === 'token' && payload.content != null) {
        onToken && onToken(payload.content)
      }
      if (event === 'options' && payload.options) {
        onOptions && onOptions(payload.options)
      }
      if (event === 'done') {
        onDone && onDone(payload)
      }
      if (event === 'error') {
        onError && onError(new Error(payload.error || 'stream error'))
      }
    } catch (e) {
      onError && onError(e)
    }
  }

  // 流可能半包到达，用 buffer 拼到完整 \n\n 再解析
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n').replace(/\r/g, '\n')
    const parts = buffer.split('\n\n')
    buffer = parts.pop() || ''
    for (const part of parts) {
      if (part.trim()) flushPart(part)
    }
  }

  if (buffer.trim()) flushPart(buffer)
}
