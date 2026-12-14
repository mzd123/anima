/**
 * 问答 session（与登录 JWT 无关）。
 * 本地按 userId 绑定；闲置超过 TTL 则作废，下次开新 session。
 */
const KEY = 'anima_chat_session'
export const CHAT_SESSION_TTL_MS = 30 * 60 * 1000

function readRaw() {
  try {
    return JSON.parse(localStorage.getItem(KEY) || 'null')
  } catch {
    return null
  }
}

/** @returns {{ sessionId: string, lastActiveAt: number } | null} */
export function getChatSession(userId) {
  let raw = readRaw()
  // 兼容旧版：纯字符串 session id，或 Dawn 时期的 key
  if (!raw?.sessionId) {
    const legacy =
      localStorage.getItem('anima_session_id') || localStorage.getItem('dawn_session_id')
    if (legacy) {
      raw = { userId: userId ?? null, sessionId: legacy, lastActiveAt: Date.now() }
      localStorage.setItem(KEY, JSON.stringify(raw))
      localStorage.removeItem('anima_session_id')
      localStorage.removeItem('dawn_session_id')
    }
  }
  if (!raw) {
    try {
      raw = JSON.parse(localStorage.getItem('dawn_chat_session') || 'null')
      if (raw?.sessionId) {
        localStorage.setItem(KEY, JSON.stringify(raw))
        localStorage.removeItem('dawn_chat_session')
      }
    } catch {
      /* ignore */
    }
  }
  if (!raw || !raw.sessionId) return null
  if (userId != null && raw.userId != null && Number(raw.userId) !== Number(userId)) {
    return null
  }
  const last = Number(raw.lastActiveAt || 0)
  if (!last || Date.now() - last > CHAT_SESSION_TTL_MS) {
    return null
  }
  return { sessionId: String(raw.sessionId), lastActiveAt: last }
}

export function saveChatSession(userId, sessionId) {
  if (!sessionId) return
  localStorage.setItem(
    KEY,
    JSON.stringify({
      userId: userId ?? null,
      sessionId,
      lastActiveAt: Date.now(),
    }),
  )
}

export function touchChatSession(userId, sessionId) {
  saveChatSession(userId, sessionId)
}

export function clearChatSession() {
  localStorage.removeItem(KEY)
  // 兼容旧 key
  localStorage.removeItem('anima_session_id')
  localStorage.removeItem('dawn_session_id')
  localStorage.removeItem('dawn_chat_session')
}
