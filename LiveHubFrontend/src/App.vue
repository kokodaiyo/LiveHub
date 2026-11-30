<template>
  <main class="app-shell">
    <aside class="sidebar">
      <section class="brand">
        <span class="brand-avatar" aria-hidden="true">LH</span>
        <div>
          <h1>LiveHub</h1>
          <p>小区物业服务助手</p>
        </div>
      </section>

      <section class="panel">
        <div class="panel-heading">
          <h2>服务配置</h2>
          <span class="pill">Python FastAPI</span>
        </div>
        <label>
          <span>API 地址</span>
          <input v-model="settings.apiBaseUrl" @change="persist" placeholder="http://localhost:8000" />
        </label>
        <label>
          <span>用户 ID</span>
          <input v-model="settings.userId" @change="persist" placeholder="u1001" />
        </label>
        <label>
          <span>会话 ID</span>
          <input v-model="settings.conversationId" @change="persist" placeholder="自动生成" />
        </label>

        <div class="actions">
          <button @click="checkHealth">健康检查</button>
          <button @click="loadStats">刷新状态</button>
        </div>
      </section>

      <section class="panel status-panel">
        <div class="panel-heading">
          <h2>状态</h2>
          <span :class="['status-dot', healthOk ? 'online' : 'offline']"></span>
        </div>
        <dl>
          <div>
            <dt>服务端</dt>
            <dd>Python FastAPI</dd>
          </div>
          <div>
            <dt>健康状态</dt>
            <dd :class="healthOk ? 'ok' : 'muted'">{{ healthLabel }}</dd>
          </div>
          <div>
            <dt>已发布文档</dt>
            <dd>{{ knowledgeCount }}</dd>
          </div>
        </dl>
        <p v-if="statusText" class="status-detail">{{ statusText }}</p>
      </section>

      <section class="panel skills-panel">
        <div class="panel-heading">
          <h2>业务 Skills</h2>
          <span class="pill soft">{{ skills.length }}</span>
        </div>
        <p>运行时加载的业务处理规范。</p>
        <div class="actions">
          <button @click="refreshSkills" :disabled="busy">热更新 Skills</button>
        </div>
        <div class="skill-list">
          <article v-for="skill in skills" :key="skill.path" class="skill-item">
            <strong>{{ skill.name }}</strong>
            <span>{{ skill.version }} · {{ skill.owner || '未指定负责人' }}</span>
            <small>{{ skill.agents.join(', ') || 'all' }} · {{ skill.keywords.slice(0, 4).join('、') }}</small>
          </article>
        </div>
      </section>
    </aside>

    <section class="workspace">
      <header class="workspace-header">
        <div>
          <span class="eyebrow">LiveHub 工作区</span>
          <h2>{{ workspacePresentation.title }}</h2>
          <p>{{ workspacePresentation.description }} · {{ currentBackend.baseUrl }}</p>
        </div>
        <div class="header-actions">
          <nav class="workspace-nav" aria-label="工作区导航">
            <button
              v-for="item in workspaceTabs"
              :key="item.id"
              :class="{ active: activeWorkspace === item.id }"
              @click="activeWorkspace = item.id"
            >
              {{ item.label }}
            </button>
          </nav>
          <button
            v-if="activeWorkspace === 'chat'"
            class="secondary-button"
            type="button"
            @click="startNewConversation"
          >
            新建会话
          </button>
          <a :href="docsUrl" target="_blank" rel="noreferrer">API 文档</a>
        </div>
      </header>

      <section v-show="activeWorkspace === 'chat'" class="chat-panel">
        <div class="messages" ref="messageList">
          <article v-for="item in messages" :key="item.id" :class="['message', item.role]">
            <div class="message-meta">
              <span>{{ item.role === 'user' ? '用户' : currentBackend.label }}</span>
              <span class="message-tags">
                <small v-if="item.meta">{{ item.meta }}</small>
                <small v-if="item.latencyMs">耗时 {{ formatMilliseconds(item.latencyMs) }}</small>
                <code v-if="item.traceId">Trace {{ item.traceId }}</code>
              </span>
            </div>
            <p>{{ item.content }}</p>
            <section v-if="item.ticketSubmission" class="priority-assessment">
              <strong>提交状态</strong>
              <p v-if="item.ticketSubmission.state === 'created'">已创建 · 工单号 {{ item.ticketSubmission.ticket_id }}</p>
              <p v-else-if="item.ticketSubmission.state === 'queued'">等待补写 · 目前没有正式工单号</p>
              <p v-else>提交失败 · 尚未创建工单</p>
              <small>提交 ID {{ item.ticketSubmission.submission_id }}</small>
            </section>
            <section v-if="item.citations?.length" class="citations">
              <strong>参考资料</strong>
              <ul>
                <li v-for="citation in item.citations" :key="`${citation.ref_id || citation.source_id}-${citation.chunk}`">
                  <span>{{ citation.ref_id ? `[${citation.ref_id}] ` : '' }}{{ citation.title }}</span>
                  <small v-if="citation.ref_id">
                    {{ citation.source_id }} · {{ citation.version }} · 片段 {{ citation.chunk + 1 }}
                    <template v-if="citation.source_file"> · {{ citation.source_file }}</template>
                    <template v-if="citation.section"> · {{ citation.section }}</template>
                    <template v-if="citation.page"> · 第 {{ citation.page }} 页</template>
                  </small>
                  <small v-else>{{ citation.source_id }} · 相关度 {{ citation.score }}</small>
                  <small v-if="citation.ref_id && citation.content_preview">原文：{{ citation.content_preview }}</small>
                </li>
              </ul>
            </section>
            <section v-if="item.priorityDecision" class="priority-assessment">
              <strong>演示风险分级（待物业确认）</strong>
              <span :class="['priority', item.priorityDecision.priority.toLowerCase()]">{{ item.priorityDecision.priority }}</span>
              <p>{{ item.priorityDecision.reason }} · 规则 {{ item.priorityDecision.reason_code }}</p>
              <small>风险等级由后端演示规则计算；是否建单以提交状态为准。</small>
            </section>
            <section v-if="item.skills?.length" class="skill-usage">
              <strong>生效规则</strong>
              <ul>
                <li v-for="skill in item.skills" :key="skill.name">
                  {{ skill.name }} {{ skill.version }}
                  <small v-if="skill.matched_keywords?.length">· {{ skill.matched_keywords.join('、') }}</small>
                </li>
              </ul>
            </section>
          </article>
          <div v-if="messages.length === 0" class="empty-state">
            <h3>咨询本小区物业事项</h3>
            <p>可咨询收费规则、物业公告，或描述现场故障。回答会展示可核查的资料出处。</p>
            <section class="starter-benefits">
              <article>
                <strong>资料出处</strong>
                <span>有资料支持的业务结论会展示原文片段和来源。</span>
              </article>
              <article>
                <strong>故障风险识别</strong>
                <span>现场故障按规则分级，符合受理条件时展示真实提交状态。</span>
              </article>
              <article>
                <strong>收费答疑</strong>
                <span>解释公示规则；具体账单和收费争议需人工核对。</span>
              </article>
            </section>
          </div>
          <div v-if="busy" class="assistant-thinking">
            <span class="thinking-dot"></span>
            LiveHub 正在识别请求、检索本小区资料并生成回复…
          </div>
        </div>

        <section class="demo-library">
          <div>
            <strong>演示捷径</strong>
            <span>填入场景后点击发送，适合录屏展示</span>
          </div>
          <button
            v-for="scenario in demoScenarios"
            :key="scenario.id"
            class="demo-button"
            type="button"
            @click="applyDemo(scenario)"
          >
            {{ scenario.title }}
          </button>
        </section>

        <form class="composer" @submit.prevent="sendMessage">
          <textarea v-model="draft" rows="3" placeholder="例如：本小区物业费怎么计算？或 3 号楼电梯停了"></textarea>
          <button :disabled="busy || !draft.trim()">{{ busy ? '发送中' : '发送' }}</button>
        </form>
      </section>

      <section
        v-show="activeWorkspace === 'knowledge'"
        :class="['tools-grid', `workspace-${activeWorkspace}`]"
      >
        <article v-show="activeWorkspace === 'knowledge'" class="tool-panel">
          <div class="panel-heading">
            <h2>知识库检索</h2>
            <span class="pill soft">RAG</span>
          </div>
          <div class="inline-form">
            <input v-model="searchQuery" placeholder="物业费收费标准" />
            <button @click="searchKnowledge" :disabled="busy || !searchQuery.trim()">检索</button>
          </div>
          <div class="result-list">
            <article v-for="item in searchResults" :key="item.id || item.title" class="result-item">
              <strong>{{ item.title || '未命名结果' }}</strong>
              <span>score {{ item.score ?? '-' }}</span>
              <p>{{ item.content }}</p>
            </article>
          </div>
        </article>

        <article v-show="activeWorkspace === 'knowledge'" class="tool-panel">
          <div class="panel-heading"><h2>资料管理</h2></div>
          <p class="panel-tip">阳光花园资料放入 knowledge_sources/ 后自动校验并热更新。未来公告到发布时间自动可见；对话只引用经过原稿和时效核验的片段。</p>
          <p class="panel-tip">已发布 {{ knowledgeCount }} 篇 · 待发布 {{ scheduledCount }} 篇 · 索引片段 {{ knowledgeChunks }}</p>
          <p v-if="knowledgeErrors.length" class="panel-tip">导入失败：{{ knowledgeErrors.join('；') }}</p>
        </article>
      </section>

      <section v-show="activeWorkspace === 'monitor'" class="monitor-workspace">
        <section class="metric-grid">
          <article class="metric-card">
            <span>服务健康</span>
            <strong :class="healthOk ? 'ok' : 'muted'">{{ healthLabel }}</strong>
            <small>FastAPI /health</small>
          </article>
          <article class="metric-card">
            <span>知识片段</span>
            <strong>{{ knowledgeChunks }}</strong>
            <small>ChromaDB RAG 文档</small>
          </article>
          <article class="metric-card">
            <span>活动告警</span>
            <strong :class="activeAlerts.length ? 'alert-count' : 'ok'">{{ activeAlerts.length }}</strong>
            <small>由 /monitor 提供</small>
          </article>
        </section>

        <section class="monitor-grid">
          <article class="tool-panel">
            <div class="panel-heading">
              <h2>Agent 运行状态</h2>
              <button @click="refreshWorkspace" :disabled="busy">刷新全局状态</button>
            </div>
            <div class="monitor-list">
              <article v-for="agent in agentStats" :key="agent.name" class="monitor-row">
                <strong>{{ agent.name }}</strong>
                <span>成功率 {{ formatPercent(agent.success_rate) }}</span>
                <span>平均 {{ formatMilliseconds(agent.avg_ms) }}</span>
                <small>路由评分 {{ formatScore(agent.routing_score) }}</small>
              </article>
              <p v-if="!agentStats.length" class="panel-tip">等待第一条对话后显示 Agent 运行数据。</p>
            </div>
          </article>

          <article class="tool-panel">
            <div class="panel-heading">
              <h2>工具与熔断状态</h2>
              <span class="pill soft">{{ toolStats.length }}</span>
            </div>
            <div class="monitor-list">
              <article v-for="tool in toolStats" :key="tool.name" class="monitor-row">
                <strong>{{ tool.name }}</strong>
                <span>成功率 {{ formatPercent(tool.success_rate) }}</span>
                <span>平均 {{ formatMilliseconds(tool.avg_latency_ms) }}</span>
                <small>熔断 {{ tool.circuit_state || 'closed' }} · 连续失败 {{ tool.consecutive_fails ?? 0 }}</small>
              </article>
              <p v-if="!toolStats.length" class="panel-tip">当前没有工具运行记录。</p>
            </div>
          </article>

          <article class="tool-panel">
            <div class="panel-heading">
              <h2>告警与恢复</h2>
              <span :class="['pill', activeAlerts.length ? '' : 'soft']">{{ activeAlerts.length }} 活动</span>
            </div>
            <div class="monitor-list">
              <article v-for="alert in recentAlerts" :key="`${alert.metric}-${alert.ts}`" class="alert-row">
                <strong>{{ alert.resolved ? '已恢复' : alert.severity }}</strong>
                <span>{{ alert.message }}</span>
                <small>{{ alert.resolved_at || alert.ts }}</small>
              </article>
              <p v-if="!recentAlerts.length" class="panel-tip">暂无告警，系统运行正常。</p>
            </div>
          </article>

          <article class="tool-panel">
            <div class="panel-heading">
              <h2>优化建议</h2>
              <a :href="metricsUrl" target="_blank" rel="noreferrer">打开 Prometheus 指标</a>
            </div>
            <div class="monitor-list">
              <article v-for="suggestion in monitorSuggestions" :key="suggestion.title" class="suggestion-row">
                <strong>P{{ suggestion.priority }} · {{ suggestion.title }}</strong>
                <span>{{ suggestion.action }}</span>
              </article>
              <p v-if="!monitorSuggestions.length" class="panel-tip">暂无优化建议。</p>
            </div>
          </article>
        </section>
      </section>
    </section>
  </main>
</template>

<script setup>
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import {
  backendMeta,
  createSubmissionId,
  createInitialSettings,
  requestChat,
  requestHealth,
  requestKnowledgeStats,
  requestMonitor,
  requestSearch,
  requestSkills,
  reloadSkills,
  saveSettings
} from './lib/backends'

const settings = reactive(createInitialSettings())
const messages = ref([])
const draft = ref('')
const busy = ref(false)
const pendingRetry = ref(null)
const healthOk = ref(false)
const healthLabel = ref('未检查')
const statusText = ref('')
const knowledgeCount = ref('-')
const knowledgeChunks = ref('-')
const scheduledCount = ref(0)
const knowledgeErrors = ref([])
const skills = ref([])
const searchQuery = ref('物业费收费标准')
const searchResults = ref([])
const messageList = ref(null)
const activeWorkspace = ref('chat')
const monitorData = ref({
  agent_stats: {},
  tool_stats: {},
  active_alerts: [],
  recent_alerts: [],
  suggestions: []
})
const workspaceTabs = [
  { id: 'chat', label: '对话' },
  { id: 'knowledge', label: '知识库' },
  { id: 'monitor', label: '监控' }
]
const demoScenarios = [
  {
    id: 'fees',
    title: '物业费标准',
    prompt: '本小区物业费按什么标准收取？'
  },
  {
    id: 'fault',
    title: '电梯停运',
    prompt: '3 号楼电梯停了，没有人被困，怎么报修？'
  },
  {
    id: 'bill_review',
    title: '具体账单争议',
    prompt: '我家这个月物业费为什么多收了 200 元？'
  }
]

const currentBackend = computed(() => backendMeta(settings))
const docsUrl = computed(() => `${currentBackend.value.baseUrl}/docs`)
const metricsUrl = computed(() => `${currentBackend.value.baseUrl}/metrics`)
const workspacePresentation = computed(() => ({
  chat: {
    title: '物业服务对话',
    description: '查看 Agent 路由、资料出处和下一步建议'
  },
  knowledge: {
    title: '本小区资料',
    description: '检索物业公告、收费规则与设备资料'
  },
  monitor: {
    title: '运行监控中心',
    description: '观察 Agent、工具、告警与优化建议'
  }
}[activeWorkspace.value]))
const agentStats = computed(() => toMonitorEntries(monitorData.value.agent_stats))
const toolStats = computed(() => toMonitorEntries(monitorData.value.tool_stats))
const activeAlerts = computed(() => monitorData.value.active_alerts || [])
const recentAlerts = computed(() => monitorData.value.recent_alerts || [])
const monitorSuggestions = computed(() => monitorData.value.suggestions || [])

watch(
  () => settings.conversationId,
  () => persist()
)

onMounted(() => {
  refreshWorkspace()
})

function persist() {
  saveSettings(settings)
}

async function sendMessage() {
  const content = draft.value.trim()
  if (!content) return
  const submissionId = pendingRetry.value?.message === content
    ? pendingRetry.value.submissionId : createSubmissionId()
  pendingRetry.value = null
  messages.value.push({ id: createClientId(), role: 'user', content })
  draft.value = ''
  busy.value = true
  try {
    const history = messages.value.slice(-7, -1).map(({ role, content: text }) => ({ role, content: text.slice(0, 500) }))
    const response = await requestChat(settings, content, history, submissionId)
    if (response.conversationId && !settings.conversationId) {
      settings.conversationId = response.conversationId
      persist()
    }
    const meta = [
      response.intent,
      response.agentType,
      response.knowledgeUsed ? 'RAG' : '',
      response.ticketSubmission?.state === 'created' ? '已创建' :
        response.ticketSubmission?.state === 'queued' ? '等待补写' :
          response.ticketSubmission?.state === 'failed' ? '提交失败' : ''
    ].filter(Boolean).join(' · ')
    messages.value.push({
      id: createClientId(),
      role: 'assistant',
      content: response.response,
      meta,
      traceId: response.traceId,
      latencyMs: response.latencyMs,
      citations: response.citations,
      priorityDecision: response.priorityDecision,
      ticketSubmission: response.ticketSubmission,
      skills: response.skillsUsed
    })
  } catch (error) {
    pendingRetry.value = { message: content, submissionId }
    draft.value = content
    messages.value.push({
      id: createClientId(),
      role: 'assistant',
      content: `${error.message}\n原样重新发送将复用同一提交 ID，避免重复建单。`,
      meta: '请求失败'
    })
  } finally {
    busy.value = false
    await nextTick()
    messageList.value?.scrollTo({ top: messageList.value.scrollHeight, behavior: 'smooth' })
  }
}

function createClientId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return `message-${Date.now()}-${Math.random().toString(16).slice(2)}`
}

async function checkHealth() {
  try {
    const data = await requestHealth(settings)
    healthOk.value = data.status === 'ok'
    healthLabel.value = data.status || 'ok'
    statusText.value = '健康检查已完成'
  } catch (error) {
    healthOk.value = false
    healthLabel.value = '不可用'
    statusText.value = error.message
  }
}

async function loadStats() {
  try {
    const [stats, monitor] = await Promise.allSettled([
      requestKnowledgeStats(settings),
      requestMonitor(settings)
    ])
    if (stats.status === 'fulfilled') {
      knowledgeCount.value = stats.value.document_count ?? '-'
      knowledgeChunks.value = stats.value.total_chunks ?? '-'
      scheduledCount.value = stats.value.scheduled_count ?? 0
      knowledgeErrors.value = Object.entries(stats.value.errors || {}).map(([file, reason]) => `${file}：${reason}`)
    }
    if (monitor.status === 'fulfilled') {
      monitorData.value = monitor.value
      statusText.value = '运行状态已同步'
    }
  } catch (error) {
    statusText.value = error.message
  }
}

async function loadSkills() {
  try {
    const data = await requestSkills(settings)
    skills.value = data.skills || []
  } catch (error) {
    statusText.value = error.message
  }
}

async function refreshSkills() {
  busy.value = true
  try {
    const data = await reloadSkills(settings)
    skills.value = data.skills || []
    statusText.value = `已热更新 ${data.count || 0} 个 Skills`
  } catch (error) {
    statusText.value = error.message
  } finally {
    busy.value = false
  }
}

async function searchKnowledge() {
  busy.value = true
  try {
    const data = await requestSearch(settings, searchQuery.value, 5)
    searchResults.value = data.results || []
  } catch (error) {
    statusText.value = error.message
  } finally {
    busy.value = false
  }
}

async function refreshWorkspace() {
  await Promise.all([
    checkHealth(),
    loadStats(),
    loadSkills()
  ])
}

function applyDemo(scenario) {
  activeWorkspace.value = 'chat'
  draft.value = scenario.prompt
  statusText.value = `已填入演示场景：${scenario.title}`
}

function startNewConversation() {
  messages.value = []
  draft.value = ''
  settings.conversationId = ''
  persist()
  statusText.value = '已创建新会话'
}

function toMonitorEntries(stats) {
  return Object.entries(stats || {}).map(([name, value]) => ({ name, ...value }))
}

function formatPercent(value) {
  return `${Math.round(Number(value ?? 0) * 100)}%`
}

function formatMilliseconds(value) {
  return `${Math.round(Number(value ?? 0))} ms`
}

function formatScore(value) {
  return Number(value ?? 0).toFixed(2)
}
</script>
