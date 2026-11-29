function defaultApiBaseUrl() {
  const configuredUrl = import.meta.env.VITE_API_BASE_URL
  if (configuredUrl) return configuredUrl

  if (typeof window === 'undefined') return 'http://localhost:8000'

  const isViteDevelopmentServer = ['localhost', '127.0.0.1'].includes(window.location.hostname) &&
    window.location.port === '5173'
  return isViteDevelopmentServer ? 'http://localhost:8000' : window.location.origin
}

const DEFAULT_BACKEND = {
  id: 'python',
  label: 'LiveHub',
  baseUrl: defaultApiBaseUrl(),
  port: '8000'
}

export function createInitialSettings() {
  const saved = readSettings()
  return {
    userId: saved.userId || 'u1001',
    conversationId: saved.conversationId || '',
    apiBaseUrl: saved.apiBaseUrl || saved.endpoints?.python || DEFAULT_BACKEND.baseUrl
  }
}

export function saveSettings(settings) {
  localStorage.setItem('livehub.frontend.settings', JSON.stringify(settings))
}

export function backendMeta(settings) {
  return {
    ...DEFAULT_BACKEND,
    baseUrl: normalizeBaseUrl(settings.apiBaseUrl || DEFAULT_BACKEND.baseUrl)
  }
}

export async function requestHealth(settings) {
  return requestJson(backendMeta(settings).baseUrl, '/health')
}

export async function requestMonitor(settings) {
  return requestJson(backendMeta(settings).baseUrl, '/monitor')
}

export async function requestKnowledgeStats(settings) {
  return requestJson(backendMeta(settings).baseUrl, '/knowledge/stats')
}

export async function requestSkills(settings) {
  return requestJson(backendMeta(settings).baseUrl, '/skills')
}

export async function reloadSkills(settings) {
  return requestJson(backendMeta(settings).baseUrl, '/skills/reload', { method: 'POST' })
}

export async function requestSearch(settings, query, topK = 5) {
  const params = new URLSearchParams({ query, topK: String(topK) })
  return requestJson(backendMeta(settings).baseUrl, `/search?${params}`, { method: 'POST' })
}

export async function requestChat(settings, message, history = [], submissionId = createSubmissionId()) {
  const meta = backendMeta(settings)
  const payload = buildChatPayload(settings, message, history, submissionId)
  const raw = await requestJson(meta.baseUrl, '/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload)
  })
  return normalizeChatResponse(raw)
}

export function createSubmissionId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  const bytes = new Uint8Array(16)
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') crypto.getRandomValues(bytes)
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256)
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

function buildChatPayload(settings, message, history, submissionId) {
  return {
    message,
    user_id: settings.userId || 'anonymous',
    conv_id: settings.conversationId || undefined,
    submission_id: submissionId,
    history
  }
}

function normalizeChatResponse(raw) {
  return {
    traceId: raw.trace_id || raw.traceId || '',
    conversationId: raw.conversation_id || raw.conversationId || raw.conv_id || '',
    response: raw.response || '',
    intent: raw.intent || 'other',
    agentType: raw.agent_type || raw.agentType || '',
    nextAction: raw.next_action || null,
    latencyMs: Number(raw.latency_ms ?? raw.latencyMs ?? 0),
    knowledgeUsed: Boolean(raw.knowledge_used ?? raw.knowledgeUsed),
    citations: Array.isArray(raw.citations) ? raw.citations : [],
    priorityDecision: raw.priority_decision || null,
    ticketSubmission: raw.ticket_submission || null,
    skillsUsed: Array.isArray(raw.skills_used) ? raw.skills_used : [],
    verified: raw.verified,
    grounded: raw.grounded,
    raw
  }
}

async function requestJson(baseUrl, path, options = {}) {
  const url = `${normalizeBaseUrl(baseUrl)}${path}`
  const response = await fetch(url, options)
  const text = await response.text()
  let data = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = text
  }
  if (!response.ok) {
    const detail = typeof data === 'string' ? data : JSON.stringify(data)
    throw new Error(`${response.status} ${response.statusText}: ${detail}`)
  }
  return data
}

function normalizeBaseUrl(value) {
  return String(value || '').replace(/\/+$/, '')
}

function readSettings() {
  try {
    return JSON.parse(localStorage.getItem('livehub.frontend.settings') || '{}')
  } catch {
    return {}
  }
}
