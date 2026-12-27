<template>
  <div v-if="!authed" class="login-page">
    <div class="login-card">
      <div class="brand">Anima</div>
      <div class="sub">登录后开始对话</div>
      <form class="login-form" @submit.prevent="doLogin">
        <label>
          用户名
          <input v-model="username" autocomplete="username" placeholder="admin" />
        </label>
        <label>
          密码
          <input
            v-model="password"
            type="password"
            autocomplete="current-password"
            placeholder="admin123"
          />
        </label>
        <p v-if="authError" class="err">{{ authError }}</p>
        <button type="submit" :disabled="authLoading">
          {{ authLoading ? '登录中…' : '登录' }}
        </button>
        <button type="button" class="ghost" :disabled="authLoading" @click="doRegister">
          注册并登录
        </button>
      </form>
      <p class="hint">默认账号 admin / admin123 · 凭证 30 分钟有效</p>
    </div>
  </div>

  <div v-else class="shell">
    <aside class="sidebar">
      <div class="sidebar-head">
        <div class="brand">Anima</div>
        <button type="button" class="new-chat" @click="startNewChat">新对话</button>
      </div>
      <div class="sidebar-label">近 7 天</div>
      <div class="session-list">
        <button
          v-for="s in sessions"
          :key="s.session_id"
          type="button"
          class="session-item"
          :class="{ active: s.session_id === sessionId }"
          @click="openSession(s.session_id)"
        >
          <span class="session-title">{{ s.title }}</span>
          <span v-if="s.last_at" class="session-time">{{ formatSessionTime(s.last_at) }}</span>
        </button>
        <p v-if="!sessions.length && !sessionsLoading" class="session-empty">暂无会话</p>
      </div>
      <div class="sidebar-foot">
        <span>{{ user?.display_name || user?.username }}</span>
        <button class="link" type="button" @click="doLogout">退出</button>
      </div>
    </aside>

    <div class="page">
      <header class="top">
        <div class="sub">{{ readOnly ? '历史会话 · 只读' : 'senses · 智能问答' }}</div>
        <div class="meta">
          <span v-if="sessionId" class="sid">session: {{ shortSession }}</span>
          <button
            v-if="readOnly && liveSessionId"
            class="link"
            type="button"
            @click="backToLive"
          >
            回到当前
          </button>
        </div>
      </header>

      <main ref="listRef" class="list">
        <div
          v-for="(m, i) in messages"
          :key="i"
          class="row"
          :class="m.role"
        >
          <div
            v-if="m.role === 'assistant' && (m.trace || []).length"
            class="react-trail"
          >
            <details
              v-for="(seg, si) in m.trace"
              :key="si"
              class="trace"
              :class="[
                seg.kind === 'thinking' ? 'thinking' : 'actions',
                {
                  streaming: isTraceSegStreaming(i, m.trace, si),
                },
              ]"
              :open="isTraceDetailsOpen(i, m.trace, si, seg)"
              @toggle="onTraceToggle($event, i, si)"
            >
              <summary>
                <span class="trace-label">
                  {{
                    seg.kind === 'thinking'
                      ? thinkingTitle(m.trace, si)
                      : actionTitle(seg, isTraceSegStreaming(i, m.trace, si))
                  }}
                </span>
                <span
                  v-if="isTraceSegStreaming(i, m.trace, si)"
                  class="trace-dots"
                  aria-hidden="true"
                ><i /><i /><i /></span>
              </summary>
              <!-- 内容始终挂在 DOM；流式时固定高度只露末几行，结束后合拢，可再手动展开 -->
              <div
                v-if="seg.kind === 'thinking'"
                class="trace-body"
                :ref="(el) => setTraceBodyRef(i, si, el)"
              >
                {{ seg.content }}
              </div>
              <div v-else class="tool-list">
                <div
                  v-for="(row, ai) in (seg.items || []).map(parseToolLine)"
                  :key="ai"
                  class="tool-row"
                  :class="row.kind"
                >
                  <span class="tool-tag">{{ row.tag }}</span>
                  <div class="tool-main">
                    <code v-if="row.name" class="tool-name">{{ row.name }}</code>
                    <span v-if="row.detail" class="tool-detail">{{ row.detail }}</span>
                  </div>
                </div>
              </div>
            </details>
          </div>
          <!-- 思考/工具阶段不渲染空气泡，避免出现「输入中」光标 -->
          <div
            v-if="m.role === 'user' || m.content"
            class="bubble"
            :class="{ md: m.role === 'assistant' }"
          >
            <div
              v-if="m.role === 'assistant'"
              class="md-body"
              v-html="renderMarkdown(m.content)"
            />
            <span v-else class="plain">{{ m.content }}</span>
            <span
              v-if="
                loading &&
                i === messages.length - 1 &&
                m.role === 'assistant' &&
                m.content
              "
              class="cursor"
              aria-hidden="true"
            >|</span>
          </div>
          <!-- 超级版套餐：对齐司机端「热力图超级版」购买 UI -->
          <div
            v-if="isVipProductBundle(m.options)"
            class="vip-super-panel"
          >
            <div class="vip-super-head">
              <div class="vip-super-head-text">
                <div class="vip-super-title">热力图超级版</div>
                <div class="vip-super-promise">
                  {{ vipBundlePromise(m.options) }}
                  <span class="vip-super-refund">未达成按比例退款</span>
                </div>
              </div>
              <div class="vip-super-illust" aria-hidden="true">
                <span class="vip-super-illust-map"></span>
              </div>
            </div>
            <div class="vip-super-plans">
              <button
                v-for="item in m.options"
                :key="optionKey(item)"
                type="button"
                class="vip-plan-card"
                :disabled="!optionsInteractive(i)"
                @click="selectOption(item, i)"
              >
                <span
                  v-if="item.cornerMark"
                  class="vip-plan-badge"
                  >{{ item.cornerMark }}</span
                >
                <div class="vip-plan-days">{{ vipCardTypeLabel(item) }}</div>
                <div class="vip-plan-price-row">
                  <span class="vip-plan-price"
                    >{{ vipPriceText(item) }}<small>元</small></span
                  >
                  <em
                    v-if="Number(item.firstBuyFlag) === 1"
                    class="vip-plan-first"
                    >首次</em
                  >
                </div>
                <div
                  v-if="item.crossedPrice"
                  class="vip-plan-crossed"
                  >{{ item.crossedPrice }}元</div
                >
                <div
                  v-if="item.minAddIncome"
                  class="vip-plan-income"
                  >最少增收{{ item.minAddIncome }}元</div
                >
                <span class="vip-plan-cta">选这个</span>
              </button>
            </div>
          </div>
          <!-- 超级版支付成功：生效中会员卡 -->
          <div
            v-else-if="isVipSuccessBundle(m.options)"
            class="vip-success-panel"
          >
            <div
              v-for="item in m.options"
              :key="optionKey(item)"
              class="vip-success-block"
            >
              <div class="vip-success-card">
                <div class="vip-success-top">
                  <div class="vip-success-top-left">
                    <span class="vip-pay-days-tag">{{
                      vipCardTypeLabel(item)
                    }}</span>
                    <div class="vip-success-title">热力图超级版</div>
                    <div class="vip-success-promise">
                      {{ vipSuccessPromise(item) }}
                      <span class="vip-success-refund"
                        >未达成按比例退款</span
                      >
                    </div>
                  </div>
                  <div class="vip-success-top-right">
                    <span class="vip-success-status">
                      <i class="vip-success-status-dot" aria-hidden="true" />
                      生效中
                    </span>
                    <div class="vip-pay-illust" aria-hidden="true">
                      <span class="vip-super-illust-map"></span>
                    </div>
                  </div>
                </div>
                <div class="vip-success-foot">
                  <span>{{ vipExpireDateTime(item) }} 到期</span>
                  <span class="vip-success-detail">详情 ›</span>
                </div>
              </div>
              <div
                v-if="item.cornerMark || vipZeroUseTip(item)"
                class="vip-pay-promo"
              >
                <span class="vip-pay-promo-badge">{{
                  vipPromoBadge(item)
                }}</span>
                <span
                  class="vip-pay-promo-text"
                  v-html="vipZeroUseTipHtml(item)"
                />
              </div>
            </div>
          </div>
          <!-- 超级版下单确认：深色商品卡 + 支付方式 -->
          <div
            v-else-if="isVipPayBundle(m.options)"
            class="vip-pay-panel"
          >
            <div
              v-for="item in m.options"
              :key="optionKey(item)"
              class="vip-pay-block"
            >
              <div class="vip-pay-product">
                <div class="vip-pay-product-main">
                  <span class="vip-pay-days-tag">{{ vipCardTypeLabel(item) }}</span>
                  <div class="vip-pay-product-title">热力图超级版</div>
                  <div class="vip-pay-price-row">
                    <span class="vip-pay-price"
                      >{{ vipPriceText(item) }}<small>元</small></span
                    >
                  </div>
                  <div
                    v-if="item.crossedPrice"
                    class="vip-pay-crossed"
                    >{{ item.crossedPrice }}元</div
                  >
                  <div class="vip-pay-expire">
                    有效期至{{ vipExpireDate(item) }}
                  </div>
                </div>
                <div class="vip-pay-illust" aria-hidden="true">
                  <span class="vip-super-illust-map"></span>
                </div>
              </div>
              <div
                v-if="item.cornerMark || vipZeroUseTip(item)"
                class="vip-pay-promo"
              >
                <span class="vip-pay-promo-badge">{{
                  vipPromoBadge(item)
                }}</span>
                <span class="vip-pay-promo-text">{{ vipZeroUseTip(item) }}</span>
              </div>
              <div class="vip-pay-actions">
                <button
                  type="button"
                  class="vip-pay-btn"
                  :disabled="!optionsInteractive(i)"
                  @click="selectOption(item, i)"
                >
                  微信支付
                </button>
                <button
                  type="button"
                  class="vip-pay-btn"
                  :disabled="!optionsInteractive(i)"
                  @click="selectOption(item, i)"
                >
                  支付宝支付
                </button>
              </div>
            </div>
          </div>
          <div v-else-if="m.options && m.options.length" class="choice-options">
            <button
              v-for="item in m.options"
              :key="optionKey(item)"
              type="button"
              class="choice-card"
              :class="optionKind(item)"
              :disabled="
                !optionsInteractive(i) ||
                optionKind(item) === 'success' ||
                optionKind(item) === 'ride_status'
              "
              @click="selectOption(item, i)"
            >
              <template v-if="optionKind(item) === 'order'">
                <span class="choice-id">{{ item.orderId }}</span>
                <span class="choice-meta">
                  <strong v-if="item.title">{{ item.title }}</strong>
                  <template v-else>{{ item.summary }}</template>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span
                  v-if="isRefundConfirmCard(item)"
                  class="choice-tag"
                  >确认退款</span
                >
                <span v-else class="choice-price"
                  >¥{{ item.paid
                  }}<em v-if="item.coupon != null && item.coupon !== ''"
                    >券 ¥{{ item.coupon }}</em
                  ></span
                >
              </template>
              <template v-else-if="optionKind(item) === 'product'">
                <span class="choice-id">{{ item.skuId }}</span>
                <span class="choice-meta">
                  <strong>{{ item.title || item.summary }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-price">¥{{ item.paid }}</span>
              </template>
              <template v-else-if="optionKind(item) === 'pay'">
                <span class="choice-id">{{ item.orderId }}</span>
                <span class="choice-meta">
                  <strong>{{ item.title || '确认支付' }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-tag">确认支付</span>
              </template>
              <template v-else-if="optionKind(item) === 'success'">
                <span class="choice-id">{{ item.orderId }}</span>
                <span class="choice-meta">
                  <strong>{{ item.title || '购买成功' }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-tag">已完成</span>
              </template>
              <template v-else-if="optionKind(item) === 'ride_poi'">
                <span class="choice-id">{{ item.poiId || item.orderId }}</span>
                <span class="choice-meta">
                  <strong>{{ item.title || '地点' }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-tag">选这里</span>
              </template>
              <template v-else-if="optionKind(item) === 'ride_vehicle'">
                <span class="choice-id">{{ item.vehicleType || item.skuId }}</span>
                <span class="choice-meta">
                  <strong>{{ item.title || '车型' }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-price">¥{{ item.paid }}</span>
              </template>
              <template v-else-if="optionKind(item) === 'ride_confirm'">
                <span class="choice-id">确认</span>
                <span class="choice-meta">
                  <strong>{{ item.title || '确认叫车' }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-tag">确认叫车</span>
              </template>
              <template v-else-if="optionKind(item) === 'ride_cancel'">
                <span class="choice-id">{{ item.orderId }}</span>
                <span class="choice-meta">
                  <strong>{{ item.title || '确认取消' }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-price" v-if="item.paid != null && item.paid !== ''"
                  >¥{{ item.paid }}</span
                >
                <span v-else class="choice-tag">确认取消</span>
              </template>
              <template v-else-if="optionKind(item) === 'ride_status'">
                <span class="choice-id">{{ item.orderId }}</span>
                <span class="choice-meta">
                  <strong>{{ item.title || '行程状态' }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-tag">行程</span>
              </template>
              <template v-else>
                <span class="choice-id">{{ item.orderId || item.skuId }}</span>
                <span class="choice-meta">
                  <strong>{{ item.title || item.summary }}</strong>
                  <small v-if="item.subtitle">{{ item.subtitle }}</small>
                </span>
                <span class="choice-tag">{{ optionKindLabel(item) }}</span>
              </template>
            </button>
          </div>
        </div>
      </main>

      <footer v-if="!readOnly" class="composer">
        <textarea
          ref="inputRef"
          v-model="input"
          rows="2"
          placeholder="输入问题…"
          :disabled="loading"
          @keydown.enter.exact.prevent="send()"
        />
        <button :disabled="loading || !input.trim()" @click="send()">
          {{ loading ? '…' : '发送' }}
        </button>
      </footer>
      <div v-else class="readonly-bar">此会话为历史记录，仅可查看，不可发送</div>
    </div>
  </div>
</template>

<script setup>
/**
 * H5 主界面：未登录 → 登录卡；已登录 → 侧栏会话 + 对话流。
 * 发问走 streamChat（SSE）；历史会话只读。
 */
import { computed, nextTick, onMounted, ref } from 'vue'
import { fetchChatHistory, fetchChatSessions, streamChat } from './api/chat'
import {
  getUser,
  isLoggedIn,
  login,
  logout,
  register,
} from './api/auth'
import { clearChatSession, getChatSession, saveChatSession } from './api/session'
import { renderMarkdown } from './utils/markdown'

const authed = ref(false)
const user = ref(null)
const username = ref('admin')
const password = ref('admin123')
const authLoading = ref(false)
const authError = ref('')

const input = ref('')
const loading = ref(false)
const historyLoading = ref(false)
const sessionsLoading = ref(false)
const messages = ref([])
const sessions = ref([])
const listRef = ref(null)
const inputRef = ref(null)
const sessionId = ref('')
const liveSessionId = ref('')
const readOnly = ref(false)

const shortSession = computed(() =>
  sessionId.value ? `${sessionId.value.slice(0, 8)}…` : '',
)

function refreshAuth() {
  if (!isLoggedIn()) {
    authed.value = false
    user.value = null
    return false
  }
  authed.value = true
  user.value = getUser()
  return true
}

function goLogin() {
  authed.value = false
  user.value = null
  messages.value = []
  sessions.value = []
  authError.value = '登录已失效，请重新登录'
}

function focusInput() {
  nextTick(() => {
    inputRef.value?.focus?.()
  })
}

/** Cursor 风格：Thought / Thought · 2；尚无推理内容时展示后端 status 文案 */
function thinkingTitle(trace, segIndex) {
  const seg = (trace || [])[segIndex]
  if (seg?.statusLabel && !(seg.content || '').trim()) {
    return seg.statusLabel
  }
  const n = (trace || [])
    .slice(0, segIndex + 1)
    .filter((s) => s.kind === 'thinking').length
  return n <= 1 ? 'Thought' : `Thought · ${n}`
}

/** Cursor 风格：Called 1 tool / Called N tools；流式等待时露出最近一步 */
function actionTitle(seg, streaming = false) {
  const items = seg?.items || []
  const n = items.length
  if (streaming && n > 0) {
    const last = String(items[n - 1] || '').trim()
    if (last) return last
  }
  if (n <= 0) return 'Tools'
  if (n === 1) return 'Called 1 tool'
  return `Called ${n} tools`
}

/** 当前正在推进的轨迹段（最后一段）：折叠时也显示动效省略号 */
function isTraceSegActive(trace, segIndex) {
  return Array.isArray(trace) && segIndex === trace.length - 1
}

/** 本轮助手消息里正在流式推进的轨迹段 */
function isTraceSegStreaming(msgIndex, trace, segIndex) {
  return (
    loading.value &&
    msgIndex === messages.value.length - 1 &&
    isTraceSegActive(trace, segIndex)
  )
}

/** 流式 Thought：强制展开固定窗；结束后合拢，用户可再手动打开 */
const traceManualOpen = ref({})
const traceBodyRefs = new Map()

function traceKey(msgIndex, segIndex) {
  return `${msgIndex}:${segIndex}`
}

function isTraceDetailsOpen(msgIndex, trace, segIndex, seg) {
  if (
    (seg?.kind === 'thinking' || seg?.kind === 'actions') &&
    isTraceSegStreaming(msgIndex, trace, segIndex)
  ) {
    return true
  }
  return !!traceManualOpen.value[traceKey(msgIndex, segIndex)]
}

function onTraceToggle(ev, msgIndex, segIndex) {
  const key = traceKey(msgIndex, segIndex)
  const next = { ...traceManualOpen.value }
  if (ev.target.open) next[key] = true
  else delete next[key]
  traceManualOpen.value = next
}

function setTraceBodyRef(msgIndex, segIndex, el) {
  const key = traceKey(msgIndex, segIndex)
  if (el) traceBodyRefs.set(key, el)
  else traceBodyRefs.delete(key)
}

async function stickTraceBodyBottom(msgIndex, segIndex) {
  await nextTick()
  const el = traceBodyRefs.get(traceKey(msgIndex, segIndex))
  if (el) el.scrollTop = el.scrollHeight
}

/** 解析「调用工具 / 工具返回」行为卡片字段（优先展示中文别名） */
function parseToolLine(raw) {
  const text = String(raw || '').trim()
  const splitLabel = (label) => {
    const m = String(label || '').match(/^(.+?)\(([^)]+)\)$/)
    if (m) return { alias: m[1], tech: m[2] }
    return { alias: label, tech: '' }
  }
  const call = text.match(/^调用工具\s+(\S+)(?:\s*[·.]\s*(.*))?$/)
  if (call) {
    const { alias, tech } = splitLabel(call[1])
    return {
      kind: 'call',
      tag: 'call',
      name: alias,
      detail: [tech, (call[2] || '').trim()].filter(Boolean).join(' · '),
    }
  }
  const ret = text.match(/^工具\s+(\S+)\s+返回(?:：|:)?\s*(.*)$/)
  if (ret) {
    const { alias, tech } = splitLabel(ret[1])
    const detail = (ret[2] || '').trim()
    return {
      kind: 'result',
      tag: 'result',
      name: alias,
      detail: [tech, detail].filter(Boolean).join(' · '),
    }
  }
  return { kind: 'misc', tag: 'step', name: '', detail: text }
}

/** 按 seg 下标写入/追加 ReAct 轨迹段 */
function upsertTraceSeg(trace, seg, kind, mutate) {
  const list = [...(trace || [])]
  while (list.length <= seg) {
    list.push({ kind: 'thinking', content: '', items: [] })
  }
  const cur = { ...list[seg], kind, content: list[seg].content || '', items: [...(list[seg].items || [])] }
  if (kind === 'thinking' && list[seg].kind !== 'thinking') {
    cur.content = ''
    cur.items = []
  }
  if (kind === 'actions' && list[seg].kind !== 'actions') {
    cur.content = ''
    cur.items = []
  }
  mutate(cur)
  list[seg] = cur
  return list
}

function formatSessionTime(raw) {
  if (!raw) return ''
  const s = String(raw)
  // "2026-11-01 16:50:00" → "11-01 16:50"
  const m = s.match(/(\d{2})-(\d{2})[ T](\d{2}:\d{2})/)
  return m ? `${m[1]}-${m[2]} ${m[3]}` : s.slice(5, 16)
}

async function scrollBottom() {
  await nextTick()
  if (listRef.value) {
    listRef.value.scrollTop = listRef.value.scrollHeight
  }
}

async function refreshSessions() {
  sessionsLoading.value = true
  try {
    const data = await fetchChatSessions({ days: 7, onNeedLogin: goLogin })
    sessions.value = data?.sessions || []
  } catch (e) {
    if (!authed.value) return
    console.warn('load sessions failed', e)
  } finally {
    sessionsLoading.value = false
  }
}

function applyHistoryMessages(list) {
  messages.value = (list || []).map((m) => {
    let trace = Array.isArray(m.trace) ? m.trace.map((s) => ({ ...s })) : []
    if (!trace.length) {
      // 兼容旧历史：扁平 thinking / actions
      let thinking = ''
      let actions = Array.isArray(m.actions) ? m.actions : []
      if (typeof m.thinking === 'string') {
        thinking = m.thinking
      } else if (Array.isArray(m.thinking)) {
        const toolish = m.thinking.filter(
          (x) =>
            typeof x === 'string' &&
            (x.startsWith('调用工具') || x.startsWith('工具 ')),
        )
        if (toolish.length && !actions.length) {
          actions = toolish
          thinking = m.thinking.filter((x) => !toolish.includes(x)).join('\n')
        } else {
          thinking = m.thinking.join('\n')
        }
      }
      if (thinking) trace.push({ kind: 'thinking', content: thinking, items: [] })
      if (actions.length) {
        trace.push({ kind: 'actions', content: '', items: actions })
      }
    }
    return {
      role: m.role,
      content: m.content || '',
      trace,
      options: Array.isArray(m.options) ? m.options : [],
    }
  })
}

async function loadLiveHistory() {
  const u = getUser()
  const local = getChatSession(u?.userid)
  liveSessionId.value = local?.sessionId || ''
  sessionId.value = liveSessionId.value
  readOnly.value = false
  if (!sessionId.value) {
    messages.value = []
    return
  }
  historyLoading.value = true
  try {
    const data = await fetchChatHistory(sessionId.value, { onNeedLogin: goLogin })
    if (!data?.active || !data.session_id) {
      clearChatSession()
      liveSessionId.value = ''
      sessionId.value = ''
      messages.value = []
      return
    }
    sessionId.value = data.session_id
    liveSessionId.value = data.session_id
    saveChatSession(u?.userid, data.session_id)
    applyHistoryMessages(data.messages)
    await scrollBottom()
  } catch (e) {
    if (!authed.value) return
    console.warn('load history failed', e)
  } finally {
    historyLoading.value = false
  }
}

async function openSession(sid) {
  if (!sid || loading.value) return
  historyLoading.value = true
  sessionId.value = sid
  try {
    const data = await fetchChatHistory(sid, { view: true, onNeedLogin: goLogin })
    if (!data?.session_id) {
      messages.value = []
      readOnly.value = true
      return
    }
    sessionId.value = data.session_id
    // 仅「最后一条」且未过期可续聊；其余侧栏会话只读
    readOnly.value = !data.writable
    if (data.writable) {
      liveSessionId.value = data.session_id
      saveChatSession(user.value?.userid, data.session_id)
    }
    applyHistoryMessages(data.messages)
    await scrollBottom()
    if (!readOnly.value) focusInput()
  } catch (e) {
    if (!authed.value) return
    console.warn('open session failed', e)
  } finally {
    historyLoading.value = false
  }
}

function startNewChat() {
  if (loading.value) return
  readOnly.value = false
  sessionId.value = ''
  liveSessionId.value = ''
  clearChatSession()
  messages.value = []
  input.value = ''
  focusInput()
}

async function backToLive() {
  await loadLiveHistory()
  focusInput()
}

async function doLogin() {
  authError.value = ''
  authLoading.value = true
  try {
    await login(username.value.trim(), password.value)
    refreshAuth()
    await Promise.all([loadLiveHistory(), refreshSessions()])
    focusInput()
  } catch (e) {
    authError.value = e.message || String(e)
  } finally {
    authLoading.value = false
  }
}

async function doRegister() {
  authError.value = ''
  authLoading.value = true
  try {
    await register(username.value.trim(), password.value)
    refreshAuth()
    await Promise.all([loadLiveHistory(), refreshSessions()])
    focusInput()
  } catch (e) {
    authError.value = e.message || String(e)
  } finally {
    authLoading.value = false
  }
}

async function doLogout() {
  await logout()
  goLogin()
  authError.value = ''
}

function optionKind(item) {
  const k = (item?.kind || 'order').toLowerCase()
  return [
    'order',
    'asset',
    'seat',
    'product',
    'pay',
    'success',
    'ride_poi',
    'ride_vehicle',
    'ride_confirm',
    'ride_cancel',
    'ride_status',
  ].includes(k)
    ? k
    : 'order'
}

/** 整组都是超级版商品卡 → 用热力图套餐面板 */
function isVipProductBundle(options) {
  return (
    Array.isArray(options) &&
    options.length > 0 &&
    options.every((it) => optionKind(it) === 'product')
  )
}

/** 超级版支付确认卡 */
function isVipPayBundle(options) {
  return (
    Array.isArray(options) &&
    options.length > 0 &&
    options.every((it) => optionKind(it) === 'pay') &&
    options.some(
      (it) =>
        it?.cardType != null ||
        it?.sellingPrice != null ||
        /超级版|天卡/.test(String(it?.title || '')),
    )
  )
}

/** 超级版支付成功会员卡 */
function isVipSuccessBundle(options) {
  return (
    Array.isArray(options) &&
    options.length > 0 &&
    options.every((it) => optionKind(it) === 'success') &&
    options.some(
      (it) =>
        it?.cardType != null ||
        it?.sellingPrice != null ||
        /超级版|天卡/.test(String(it?.title || it?.subtitle || '')),
    )
  )
}

function vipCardTypeDays(item) {
  const t = Number(item?.cardType)
  if (Number.isFinite(t) && t > 0) return t
  const blob = `${item?.title || ''} ${item?.subtitle || ''} ${item?.summary || ''} ${item?.name || ''}`
  const digit = blob.match(/(?<!\d)(\d+)\s*天/)
  if (digit) return Number(digit[1])
  // Dubbo 枚举名：三天卡 / 七天卡 / 十五天卡
  if (/十五\s*天/.test(blob)) return 15
  if (/(?<!十)五\s*天/.test(blob)) return 5
  if (/七\s*天/.test(blob)) return 7
  if (/三\s*天/.test(blob)) return 3
  return null
}

/** 统一阿拉伯数字天数，避免展示 Dubbo 中文「三天卡」 */
function vipCardTypeLabel(item) {
  const days = vipCardTypeDays(item)
  if (days) return `${days}天卡`
  return '超级版'
}

function vipPriceText(item) {
  if (item?.sellingPrice != null && String(item.sellingPrice).trim() !== '') {
    return String(item.sellingPrice).trim()
  }
  if (item?.paid != null && item.paid !== '') return String(item.paid)
  return '—'
}

function vipBundlePromise(options) {
  const list = Array.isArray(options) ? options : []
  const first = list[0] || null
  const days = vipCardTypeDays(first) || 3
  const withIncome = list.find((o) => o?.minAddIncome != null && o.minAddIncome !== '')
  const income = withIncome?.minAddIncome ?? first?.minAddIncome
  if (income != null && income !== '') {
    return `承诺${days}日最少增收${income}元+`
  }
  return `承诺${days}日权益·未达标按比例退`
}

function vipExpireDate(item) {
  const d = vipExpireDateObj(item)
  return `${d.getFullYear()}.${d.getMonth() + 1}.${d.getDate()}`
}

function vipExpireDateTime(item) {
  const d = vipExpireDateObj(item)
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return `${d.getFullYear()}.${d.getMonth() + 1}.${d.getDate()} ${hh}:${mm}`
}

function vipExpireDateObj(item) {
  const ts = Number(item?.expireTime)
  if (Number.isFinite(ts) && ts > 0) {
    let n = ts
    if (n < 10_000_000_000) n *= 1000
    return new Date(n)
  }
  const days = vipCardTypeDays(item)
  const d = new Date()
  if (days) d.setDate(d.getDate() + days)
  return d
}

function vipSuccessPromise(item) {
  const days = vipCardTypeDays(item)
  const income = item?.minAddIncome
  if (days && income) return `承诺${days}日最少增收${income}元+`
  if (days) return `承诺${days}日权益已生效`
  if (income) return `承诺最少增收${income}元+`
  return '权益已生效'
}

function vipPromoBadge(item) {
  const mark = String(item?.cornerMark || '').trim()
  if (/0\s*元/.test(mark)) return '0元用'
  if (mark) return mark.length > 6 ? mark.slice(0, 6) : mark
  return '优惠'
}

function vipZeroUseTip(item) {
  const mark = String(item?.cornerMark || '')
  if (/0\s*元/.test(mark)) {
    return '使用期内累计在线时长≥1小时，成单数≥1单，到期后全额退'
  }
  if (item?.minAddIncome) {
    return `承诺最少增收${item.minAddIncome}元+，未达成按比例退款`
  }
  return '权益已生效，可在 APP 内查看使用指南'
}

/** 0 元用文案：关键数字标红（静态文案，无用户输入） */
function vipZeroUseTipHtml(item) {
  const mark = String(item?.cornerMark || '')
  if (/0\s*元/.test(mark)) {
    return '使用期内累计在线时长<span class="vip-promo-em">≥1小时</span>，成单数<span class="vip-promo-em">≥1单</span>，到期后全额退'
  }
  return vipZeroUseTip(item)
}

function optionKey(item) {
  const k = optionKind(item)
  if (k === 'product') return `product:${item.skuId || item.orderId || ''}`
  return `${k}:${item.orderId || item.skuId || ''}`
}

function optionKindLabel(item) {
  const k = optionKind(item)
  if (k === 'asset') return '设备'
  if (k === 'seat') return '工位'
  if (k === 'product') return '商品'
  if (k === 'pay') return '支付'
  if (k === 'success') return '成功'
  if (k === 'order') return '订单'
  if (k === 'ride_poi') return '地点'
  if (k === 'ride_vehicle') return '车型'
  if (k === 'ride_confirm') return '叫车'
  if (k === 'ride_cancel') return '取消'
  if (k === 'ride_status') return '行程'
  return ''
}

/** 最近一笔待确认退款卡（后端 mode=confirm_latest 推送） */
function isRefundConfirmCard(item) {
  const blob = `${item?.title || ''} ${item?.subtitle || ''} ${item?.summary || ''}`
  return /确认退款/.test(blob)
}

/** 点击回传：商品卡用 skuId，支付/订单/资产/工位用 orderId */
function optionClickValue(item) {
  const k = optionKind(item)
  if (k === 'product') return String(item.skuId || item.orderId || '').trim()
  if (k === 'ride_poi') return String(item.poiId || item.orderId || '').trim()
  if (k === 'ride_vehicle' || k === 'ride_confirm') {
    return String(item.vehicleType || item.skuId || item.orderId || '').trim()
  }
  return String(item.orderId || '').trim()
}

/** 仅最新一条带 options 的消息可点；历史商品卡/支付按钮置灰 */
function optionsInteractive(messageIndex) {
  if (readOnly.value || loading.value) return false
  if (messageIndex !== messages.value.length - 1) return false
  const m = messages.value[messageIndex]
  return !!(m && Array.isArray(m.options) && m.options.length)
}

async function selectOption(item, messageIndex) {
  if (
    messageIndex != null
      ? !optionsInteractive(messageIndex)
      : readOnly.value || loading.value
  ) {
    return
  }
  const k = optionKind(item)
  // 成功卡 / 行程状态卡仅展示，不再回传
  if (k === 'success' || k === 'ride_status') return
  const value = optionClickValue(item)
  if (!value) return
  // 商品/支付/工位/设备卡：结构化旁路，服务端不经模型猜 action
  if (k === 'product') {
    const skuId = String(item.skuId || value).trim()
    const label =
      String(item.title || '').trim() ||
      (item.cardType != null ? `${item.cardType}天卡` : '') ||
      skuId
    // 气泡展示可读文案；skuId 走 client_event，避免只回传「7」被当成闲聊
    await send(`选这个：${label}`, { kind: 'product', skuId })
    return
  }
  if (k === 'pay') {
    const orderId = String(item.orderId || value).trim()
    await send(`确认支付：${orderId}`, { kind: 'pay', orderId })
    return
  }
  if (k === 'seat' || k === 'asset') {
    await send(value, { kind: k, orderId: value })
    return
  }
  if (k === 'order') {
    await send(value, { kind: 'order', orderId: value })
    return
  }
  // 打车卡：结构化旁路，服务端不经模型猜选了哪家店/哪个车型
  if (k === 'ride_poi') {
    const poiId = String(item.poiId || value).trim()
    const label = String(item.title || '').trim() || poiId
    await send(`选这个地点：${label}`, { kind: 'ride_poi', poiId, orderId: poiId })
    return
  }
  if (k === 'ride_vehicle') {
    const vehicleType = String(item.vehicleType || item.skuId || value).trim()
    const label = String(item.title || '').trim() || vehicleType
    await send(`选这个车型：${label}`, {
      kind: 'ride_vehicle',
      vehicleType,
      skuId: vehicleType,
    })
    return
  }
  if (k === 'ride_confirm') {
    const vehicleType = String(item.vehicleType || '').trim()
    await send('确认叫车', { kind: 'ride_confirm', vehicleType })
    return
  }
  if (k === 'ride_cancel') {
    const orderId = String(item.orderId || value).trim()
    await send('确认取消', { kind: 'ride_cancel', orderId })
    return
  }
  input.value = value
  await send()
}

async function send(textOverride, clientEvent) {
  if (readOnly.value) return
  if (!refreshAuth()) {
    goLogin()
    return
  }
  // 模板 @click/@keydown 若写成 send 会把 Event 当第一参，变成 "[object KeyboardEvent]"
  if (typeof Event !== 'undefined' && textOverride instanceof Event) {
    textOverride = undefined
  }
  const text = String(
    textOverride != null ? textOverride : input.value,
  ).trim()
  if (!text || loading.value) return
  messages.value.push({ role: 'user', content: text })
  input.value = ''
  messages.value.push({ role: 'assistant', content: '', trace: [] })
  const assistantIndex = messages.value.length - 1
  // 新一轮：清掉手动展开，避免旧 Thought 仍开着
  traceManualOpen.value = {}
  loading.value = true
  await scrollBottom()

  try {
    await streamChat(text, {
      sessionId: sessionId.value || liveSessionId.value || null,
      clientEvent: clientEvent || undefined,
      onNeedLogin: goLogin,
      onSession: (payload) => {
        if (payload.session_id) {
          sessionId.value = payload.session_id
          liveSessionId.value = payload.session_id
          saveChatSession(user.value?.userid, payload.session_id)
        }
      },
      onStatus: (payload) => {
        const msg = messages.value[assistantIndex]
        if (!msg) return
        const label = (payload.message || payload.phase || '').trim()
        if (!label) return
        // 立刻占位 Thought 框，避免检索/首 token 前空白
        const trace = upsertTraceSeg(msg.trace, 0, 'thinking', (s) => {
          if (!(s.content || '').trim()) {
            s.statusLabel = label
          }
        })
        messages.value[assistantIndex] = { ...msg, trace }
        stickTraceBodyBottom(assistantIndex, 0)
        scrollBottom()
      },
      onThinking: (delta, seg = 0) => {
        const msg = messages.value[assistantIndex]
        if (!msg) return
        const trace = upsertTraceSeg(msg.trace, seg, 'thinking', (s) => {
          s.statusLabel = ''
          s.content = (s.content || '') + delta
        })
        messages.value[assistantIndex] = { ...msg, trace }
        stickTraceBodyBottom(assistantIndex, seg)
        scrollBottom()
      },
      onAction: (line, seg = 0) => {
        const msg = messages.value[assistantIndex]
        if (!msg) return
        const trace = upsertTraceSeg(msg.trace, seg, 'actions', (s) => {
          const items = s.items || []
          if (!items.includes(line)) items.push(line)
          s.items = items
        })
        messages.value[assistantIndex] = { ...msg, trace }
        scrollBottom()
      },
      onToken: (t) => {
        messages.value[assistantIndex].content += t
        scrollBottom()
      },
      onOptions: (options) => {
        const msg = messages.value[assistantIndex]
        if (msg) {
          messages.value[assistantIndex] = { ...msg, options }
        }
        scrollBottom()
      },
      onDone: () => {
        if (sessionId.value) {
          saveChatSession(user.value?.userid, sessionId.value)
          liveSessionId.value = sessionId.value
        }
        refreshSessions()
      },
    })
    if (!messages.value[assistantIndex].content) {
      messages.value[assistantIndex].content = '（未收到回复，请重试）'
    }
  } catch (e) {
    if (!authed.value) return
    const cur = messages.value[assistantIndex]?.content
    if (messages.value[assistantIndex]) {
      messages.value[assistantIndex].content = cur || `请求失败：${e.message || e}`
    }
  } finally {
    loading.value = false
    // 流式结束强制合拢本轮 Thought（仍可再点开看全文）
    const next = { ...traceManualOpen.value }
    for (const k of Object.keys(next)) {
      if (k.startsWith(`${assistantIndex}:`)) delete next[k]
    }
    traceManualOpen.value = next
    await scrollBottom()
    focusInput()
  }
}

onMounted(async () => {
  if (refreshAuth()) {
    await Promise.all([loadLiveHistory(), refreshSessions()])
    focusInput()
  }
})
</script>
