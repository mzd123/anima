/**
 * 登录态工具。
 *
 * - 登录成功：access_token 存 localStorage，同时服务端写入 auth_token 表
 * - 每次请求：authHeaders() 加 Authorization: Bearer ...
 * - 过期/401：clearAuth() 并回登录页
 */
const TOKEN_KEY = 'anima_access_token'
const USER_KEY = 'anima_user'
const EXPIRE_KEY = 'anima_token_expire_at'

function migrateLegacyAuthKeys() {
  const pairs = [
    [TOKEN_KEY, 'dawn_access_token'],
    [USER_KEY, 'dawn_user'],
    [EXPIRE_KEY, 'dawn_token_expire_at'],
  ]
  for (const [next, prev] of pairs) {
    if (!localStorage.getItem(next)) {
      const old = localStorage.getItem(prev)
      if (old) localStorage.setItem(next, old)
    }
    localStorage.removeItem(prev)
  }
}

migrateLegacyAuthKeys()

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function getUser() {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) || 'null')
  } catch {
    return null
  }
}

/** 前端粗判是否仍在有效期（最终以服务端查库为准） */
export function isLoggedIn() {
  const token = getToken()
  const exp = Number(localStorage.getItem(EXPIRE_KEY) || 0)
  if (!token || !exp) return false
  return Date.now() < exp
}

/** 登录/注册成功后落本地；expires_in 单位秒，提前 30s 视为过期 */
export function saveAuth({ access_token, expires_in, user }) {
  localStorage.setItem(TOKEN_KEY, access_token)
  localStorage.setItem(USER_KEY, JSON.stringify(user))
  const ms = Math.max((expires_in || 1800) - 30, 60) * 1000
  localStorage.setItem(EXPIRE_KEY, String(Date.now() + ms))
}

export function clearAuth() {
  // 只清登录态；问答 session 与登录无关，不在这里清
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(USER_KEY)
  localStorage.removeItem(EXPIRE_KEY)
  localStorage.removeItem('dawn_access_token')
  localStorage.removeItem('dawn_user')
  localStorage.removeItem('dawn_token_expire_at')
}

/** 合并业务 Header，并自动附带 Bearer + 本请求 TraceId（串联 brain/limbs 日志） */
export function authHeaders(extra = {}) {
  const token = getToken()
  const headers = { ...extra }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }
  // 每次请求新生成；也可改成沿用 session 级 id
  headers['X-Trace-Id'] = newTraceId()
  return headers
}

function newTraceId() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID().replace(/-/g, '').slice(0, 16)
  }
  return `${Date.now().toString(16)}${Math.random().toString(16).slice(2, 10)}`.slice(0, 16)
}

export async function login(username, password) {
  const resp = await fetch('/api/auth/login', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Trace-Id': newTraceId(),
    },
    body: JSON.stringify({ username, password }),
  })
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : `登录失败(${resp.status})`)
  }
  saveAuth(data)
  return data
}

export async function register(username, password, displayName) {
  const resp = await fetch('/api/auth/register', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Trace-Id': newTraceId(),
    },
    body: JSON.stringify({ username, password, display_name: displayName || username }),
  })
  const data = await resp.json().catch(() => ({}))
  if (!resp.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : `注册失败(${resp.status})`)
  }
  saveAuth(data)
  return data
}

/** 先通知服务端 revoke，再清本地 */
export async function logout() {
  const token = getToken()
  try {
    if (token) {
      await fetch('/api/auth/logout', {
        method: 'POST',
        headers: authHeaders({ 'Content-Type': 'application/json' }),
      })
    }
  } catch {
    // ignore network errors on logout
  } finally {
    clearAuth()
  }
}

export function handleUnauthorized(status, onNeedLogin) {
  if (status === 401) {
    clearAuth()
    onNeedLogin && onNeedLogin()
    return true
  }
  return false
}
