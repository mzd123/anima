const TOKEN_KEY = 'vault_admin_token'

export function getToken() {
  return localStorage.getItem(TOKEN_KEY) || 'anima-vault-dev'
}

export function setToken(token) {
  localStorage.setItem(TOKEN_KEY, token || '')
}

async function request(path, options = {}) {
  const headers = {
    ...(options.headers || {}),
    'X-Vault-Token': getToken(),
  }
  if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json'
  }
  const res = await fetch(path, {
    ...options,
    headers,
    body: options.json !== undefined ? JSON.stringify(options.json) : options.body,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`)
  }
  return data
}

export const api = {
  listDocs: () => request('/api/kb/documents'),
  upload: (file, title) => {
    const fd = new FormData()
    fd.append('file', file)
    if (title) fd.append('title', title)
    return request('/api/kb/upload', { method: 'POST', body: fd })
  },
  retrieve: (query) => request('/api/kb/retrieve', { method: 'POST', json: { query } }),
  memorySearch: (user_id, query) =>
    request('/api/memory/search', { method: 'POST', json: { user_id, query } }),
  memoryAdd: (payload) => request('/api/memory/add', { method: 'POST', json: payload }),
  memoryDelete: (id) => request(`/api/memory/nodes/${encodeURIComponent(id)}`, { method: 'DELETE' }),
}
