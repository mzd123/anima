import { marked } from 'marked'

marked.setOptions({
  gfm: true,
  breaks: true,
})

/** 简易转义，避免用户原文注入 */
export function escapeHtml(text) {
  return String(text)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
}

/** 助手消息：Markdown → HTML */
export function renderMarkdown(src) {
  if (!src) return ''
  return marked.parse(src, { async: false })
}
