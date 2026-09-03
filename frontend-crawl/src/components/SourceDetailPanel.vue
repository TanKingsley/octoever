<template>
  <div v-if="source" class="src-detail">
    <!-- 头部：名称 + 域名 + 状态 pills + 操作 -->
    <div class="src-detail-head">
      <div class="src-detail-title">{{ source.name }}</div>
      <div class="src-detail-domain">{{ domain }}</div>
      <div class="src-detail-ops">
        <span class="tag status-pill" :style="pill">{{ STATUS_LABEL[source.status] }}</span>
        <span class="tag" :style="typePill">{{ TYPE_LABEL[source.type] || source.type }}</span>
        <span v-if="source.status === 'approved'" class="tag" :class="source.enabled ? 'pill-ds on' : 'pill-ds off'">
          {{ source.enabled ? '已启用' : '已停用' }}
        </span>
      </div>
      <div class="src-detail-ops">
        <!-- A1/B轮 超管手动恢复反爬暂停：无归属源清源级 cs anti_crawl；已归属源被站点级暂停 → 清所属站点 access.health（恢复整站） -->
        <button v-if="(isPaused || sitePaused) && store.isSuper" class="btn btn-ghost btn-sm" :disabled="busyResume"
                :title="resumeTip" @click="resume"><span v-if="busyResume" class="spinner"></span><span v-else v-html="app.icons.play"></span> {{ sitePaused ? '恢复站点采集' : '恢复采集' }}</button>
        <button v-if="canRun" class="btn btn-primary btn-sm" :disabled="busyRun" @click="runNow">
          <span v-if="busyRun" class="spinner"></span><span v-else v-html="app.icons.play"></span> 立即抓取
        </button>
        <!-- 已拒绝：修正后重新提交（重新跑自动合规检查） -->
        <button v-if="store.canEdit && source.status === 'rejected'" class="btn btn-ghost btn-sm" :disabled="busyResubmit"
                :title="resubmitTip" @click="resubmit">
          <span v-if="busyResubmit" class="spinner"></span><span v-else v-html="app.icons.refresh"></span> 重新提交
        </button>
        <button v-if="store.canEdit && (source.status !== 'approved' || store.isSuper)" class="btn btn-ghost btn-sm" @click="emit('edit', source)">
          <span v-html="app.icons.edit"></span> 编辑
        </button>
        <button class="btn btn-ghost btn-sm" title="查看完整配置与版本快照" @click="go('/sources/' + source.id)">
          <span v-html="app.icons.eye"></span> 查看全部
        </button>
      </div>
    </div>

    <div class="src-detail-body">
      <!-- 已拒绝：原因横幅（可编辑修正后重新提交） -->
      <div v-if="source.status === 'rejected'" class="src-reject">
        <span v-html="app.icons.alert"></span>
        <span>{{ source.reject_reason || '该采集源曾被拒绝：可先「编辑」修正配置，再点「重新提交」重新跑合规检查。' }}</span>
      </div>
      <!-- ① 基础信息 -->
      <div class="src-sec">
        <div class="src-sec-title">基础信息</div>
        <div class="src-info-grid">
          <div class="src-info"><div class="src-info-lbl">采集类型</div><div class="src-info-val">{{ TYPE_LABEL[source.type] || source.type }}</div></div>
          <div class="src-info"><div class="src-info-lbl">主域名</div><div class="src-info-val mono">{{ domain }}</div></div>
          <div class="src-info"><div class="src-info-lbl">归属站点</div>
            <div class="src-info-val">
              <a v-if="source.data_source_id" class="ds-count-link" @click="openDs">{{ source.data_source_name || '台账' }}</a>
              <span v-else>—</span>
            </div>
          </div>
          <div class="src-info"><div class="src-info-lbl">遵守 robots</div><div class="src-info-val">{{ yesNo(source.respect_robots) }}</div></div>
          <div class="src-info"><div class="src-info-lbl">创建人</div><div class="src-info-val">{{ source.created_by || '—' }}</div></div>
          <div class="src-info"><div class="src-info-lbl">调度</div><div class="src-info-val">{{ schedLabel }}</div></div>
        </div>
      </div>

      <!-- ② 访问风控配置 -->
      <div class="src-sec">
        <div class="src-sec-title">访问风控配置</div>
        <div class="src-info-grid">
          <div class="src-info"><div class="src-info-lbl">请求间隔</div><div class="src-info-val">{{ intervalLabel }}</div></div>
          <div class="src-info"><div class="src-info-lbl">代理策略</div><div class="src-info-val">{{ proxyLabel }}</div></div>
          <div class="src-info"><div class="src-info-lbl">User-Agent</div><div class="src-info-val mono">{{ source.user_agent || '—' }}</div></div>
          <div class="src-info"><div class="src-info-lbl">超时</div><div class="src-info-val">{{ fetch.timeout || 0 }} 秒</div></div>
          <div class="src-info"><div class="src-info-lbl">失败重试</div><div class="src-info-val">{{ fetch.retry || 0 }} 次</div></div>
          <div class="src-info"><div class="src-info-lbl">JS 渲染</div><div class="src-info-val">{{ fetch.render || '关' }}</div></div>
          <div class="src-info"><div class="src-info-lbl">Cookie 注入</div><div class="src-info-val">{{ cookieKeys }}</div></div>
          <div class="src-info"><div class="src-info-lbl">表单登录</div><div class="src-info-val">{{ loginInfo }}</div></div>
        </div>
      </div>

      <!-- ③ 解析配置 -->
      <div class="src-sec">
        <div class="src-sec-title">解析配置</div>
        <div class="src-parse">
          <div class="src-parse-row"><span class="key">条目选择器</span><span class="val">{{ srcParse.selector || '—' }}</span></div>
          <div class="src-parse-row"><span class="key">内容选择器</span><span class="val">{{ srcParse.content_selector || '—' }}</span></div>
          <div class="src-parse-row"><span class="key">翻页选择器</span><span class="val">{{ srcParse.pagination || '无（单页）' }}</span></div>
        </div>
      </div>

      <!-- ④ 运行监控 -->
      <div class="src-sec">
        <div class="src-sec-title">运行监控</div>
        <div class="src-chart">
          <div class="src-chart-title">近{{ chartSeries.length }}次采集数据量趋势</div>
          <svg v-if="chartPoints" class="src-chart-svg" viewBox="0 0 400 80" preserveAspectRatio="none">
            <polyline :points="chartPoints" fill="none" stroke="var(--c-accent)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
            <polygon :points="chartArea" fill="var(--c-accent-soft)"/>
          </svg>
          <div v-else class="muted" style="font-size:11.5px;padding:8px 0">暂无足够运行数据</div>
        </div>
        <div class="src-stats">
          <div class="src-stat"><div class="src-stat-val good">{{ rate }}</div><div class="src-stat-lbl">平均成功率</div></div>
          <div class="src-stat"><div class="src-stat-val">{{ totalProduced }}</div><div class="src-stat-lbl">累计采集条数</div></div>
          <div class="src-stat"><div class="src-stat-val run">{{ successRatio }}</div><div class="src-stat-lbl">成功 / 总次数</div></div>
        </div>
      </div>

      <!-- ⑤ 最近执行记录 -->
      <div class="src-sec">
        <div class="src-sec-title">最近执行记录</div>
        <div v-if="recentRuns.length">
          <div v-for="r in recentRuns" :key="r.id" class="src-run-row">
            <span class="task-status" :class="'ts-' + r.status">
              <span v-if="r.status === 'running'" class="spinner"></span>
            </span>
            <span class="time">{{ fmt(r.started_at) }}</span>
            <span class="count">{{ r.produced || 0 }} 条</span>
            <button class="src-log-btn" @click="goTasks">日志</button>
          </div>
        </div>
        <div v-else class="muted" style="font-size:11.5px">暂无任务记录 —— 触发「立即抓取」或定时任务后持久化</div>
      </div>
    </div>
  </div>

  <!-- 空态：无选中源 -->
  <div v-else class="src-detail-empty" style="position:sticky;top:16px">
    <div class="icon" v-html="app.icons.database"></div>
    <h3>选择一个采集源</h3>
    <p class="muted">点击左侧采集源卡片查看配置与运行详情</p>
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { useDataSourceStore } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { statusPill } from '../utils/style.js'
import { go } from '../router.js'

const props = defineProps({ source: { type: Object, default: null } })
const emit = defineEmits(['edit'])
const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()

/* 数据来源：源字段 + 全局 run 缓存 + 进程内指标 */
const fetch = computed(() => (props.source && props.source.fetch) || {})
const srcParse = computed(() => (props.source && props.source.parse) || {})
const domain = computed(() => ((props.source && props.source.allowed_domains) || [])[0] || '—')
const sourceRuns = computed(() => (props.source ? store.runs.filter(r => r.source_id === props.source.id) : []))
const metrics = computed(() => (props.source ? (store.metricsBySource[props.source.id] || null) : null))
const pill = computed(() => statusPill(props.source && props.source.status))
const typePill = computed(() => {
  const colors = {
    list_page: ['var(--c-accent-soft)', 'var(--c-accent)'],
    single_page: ['var(--c-info-light)', 'var(--c-info)'],
    sitemap: ['var(--c-success-light)', 'var(--c-success)'],
    api: ['var(--c-warning-light)', 'var(--c-warning-strong)'],
  }
  const [bg, fg] = colors[props.source && props.source.type] || ['var(--c-surface-alt)', 'var(--c-text-muted)']
  return { background: bg, color: fg, borderColor: 'transparent' }
})

/* 最近运行：复用 runBySource 同款 join（crawl_runs 按 started_at 倒序，首个命中即最近） */
function lastRun(s) {
  for (const r of store.runs) if (r.source_id === s.id) return r
  return null
}

/* 立即抓取（canRun 守卫 + A5 busy）：与列表同口径 —— approved + enabled + 可编辑 + 未在运行
   （live run_state 优先，其次最近一次持久化运行记录不能是 running） */
const busyRun = ref(false)
const canRun = computed(() => props.source && props.source.status === 'approved' && props.source.enabled
  && store.canEdit
  && !(props.source.run_state && props.source.run_state.running)
  && !(lastRun(props.source)?.status === 'running'))

/* 已拒绝源重新提交（POST /sources/{id}/submit 支持 draft/rejected） */
const busyResubmit = ref(false)
const resubmitTip = computed(() => {
  const r = props.source && props.source.reject_reason
  return r ? `已拒绝：${r} —— 可先编辑修正，再重新提交审核` : '重新提交审核（该源曾被拒绝，可先编辑修正）'
})
async function resubmit() {
  if (!props.source) return
  busyResubmit.value = true
  try {
    await store.submitSource(props.source.id)  // 内部按结果 toast（等待超管审批 / 再次被拒原因）
  } catch (e) {
    app.t(e.message || '重新提交失败', 'error')
  } finally {
    busyResubmit.value = false
  }
}
async function runNow() {
  if (!props.source) return
  busyRun.value = true
  try { await store.runSource(props.source.id) } finally { busyRun.value = false }
}

/* A1 反爬自动暂停判定（paused_until 到期即隐去，与服务端惰性恢复同口径） */
const isPaused = computed(() => {
  const ac = props.source && props.source.anti_crawl
  if (!ac || !ac.paused) return false
  const until = ac.paused_until ? new Date(String(ac.paused_until).replace(' ', 'T')) : null
  return !!(until && !isNaN(until.getTime()) && until.getTime() > Date.now())
})
/* B轮 站点级暂停：已归属源被封整站（routes 注解 site_paused + site_paused_until，此处再判到期防常驻） */
const sitePaused = computed(() => {
  const s = props.source
  if (!s || !s.data_source_id || !s.site_paused) return false
  const until = s.site_paused_until ? new Date(String(s.site_paused_until).replace(' ', 'T')) : null
  return !!(until && !isNaN(until.getTime()) && until.getTime() > Date.now())
})
const resumeTip = computed(() => sitePaused.value
  ? `站点级反爬暂停：所属站点「${(props.source && props.source.data_source_name) || '—'}」被反爬判定拦截，整站采集暂停。恢复整站抓取（清站点访问风控暂停态、冷却期立即解除）`
  : '清反爬暂停、冷却期立即解除')
const busyResume = ref(false)
async function resume() {
  if (!props.source) return
  if (sitePaused.value) {
    if (!(await confirm.ask({ title: '恢复站点抓取', message: `采集源「${props.source.name}」所属站点「${props.source.data_source_name || '—'}」处于站点级反爬暂停。立即恢复整站抓取（其下全部已归属采集源一并恢复）？冷却期立即解除，可能再次触发反爬拦截。`, confirmText: '恢复站点' }))) return
    busyResume.value = true
    try { await dsStore.resumeSite(props.source.data_source_id) }
    catch (e) { app.t(e.message, 'error') }
    finally { busyResume.value = false }
    return
  }
  if (!(await confirm.ask({ title: '恢复采集', message: `确定立即恢复采集源「${props.source.name}」？反爬暂停冷却期将立即解除，可能再次触发反爬拦截。`, confirmText: '恢复采集' }))) return
  busyResume.value = true
  try { await store.resumeSource(props.source.id) }
  catch (e) { app.t(e.message, 'error') }
  finally { busyResume.value = false }
}

/* 访问风控取值 */
const intervalLabel = computed(() => {
  const n = Number(fetch.value.rate_per_min) || 0
  if (!n) return '—'
  const sec = Math.max(1, Math.round(60 / n))
  return `${n} 次/分（约 ${sec} 秒/次）`
})
const proxyLabel = computed(() => {
  const f = fetch.value
  if ((f.proxies || []).length) return `自动轮换 ${f.proxies.length} 个`
  if (f.proxy) return '固定代理'
  return '直连'
})
const cookieKeys = computed(() => {
  const c = fetch.value.cookies || {}
  const k = Object.keys(c)
  return k.length ? k.join('，') : '—'
})
const loginInfo = computed(() => {
  const l = fetch.value.login || {}
  return l.url ? '已配置' : '—'
})
const schedLabel = computed(() => {
  const sc = (props.source && props.source.schedule) || {}
  const map = { daily: '每天定时', cron: 'cron 表达式', manual: '仅手动抓取' }
  const base = map[sc.type] || sc.type || '—'
  return sc.type === 'cron' && sc.cron ? `${base} · ${sc.cron}` : base
})

/* 运行监控：最近 12 次 produced 折线 + 3 统计 */
function sparkPoints(vals, w, h) {
  const s = vals.filter(v => typeof v === 'number' && !isNaN(v))
  if (s.length < 2) return ''
  const min = Math.min(...s), max = Math.max(...s)
  const range = max - min || 1
  const pad = 4
  return s.map((v, i) => {
    const x = pad + i * (w - pad * 2) / (s.length - 1)
    const y = h - pad - (v - min) / range * (h - pad * 2)
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
}
/* store.runs 按 started_at 倒序 → 最近 12 次取头部再反转成时间序 */
const chartSeries = computed(() => sourceRuns.value.slice(0, 12).map(r => Number(r.produced) || 0).reverse())
const chartPoints = computed(() => sparkPoints(chartSeries.value, 400, 80))
const chartArea = computed(() => {
  if (!chartPoints.value) return ''
  return `${chartPoints.value} 400,80 0,80`
})

const rate = computed(() => {
  const r = metrics.value && metrics.value.rate
  return r == null ? '—' : r + '%'
})
const totalProduced = computed(() => sourceRuns.value.reduce((a, r) => a + (Number(r.produced) || 0), 0))
const successRatio = computed(() => {
  const total = sourceRuns.value.length
  if (!total) return '0 / 0'
  const ok = sourceRuns.value.filter(r => r.status === 'success').length
  return `${ok} / ${total}`
})

/* 最近执行记录 top6（倒序即最新在前） */
const recentRuns = computed(() => sourceRuns.value.slice(0, 6))

function yesNo(v) { return v ? '是' : '否' }
function fmt(s) { return s ? String(s).slice(5, 16).replace('T', ' ') : '—' }
function openDs() { if (props.source && props.source.data_source_id) ui.openDsDetail(props.source.data_source_id, 'info') }
function goTasks() {
  if (!props.source) return
  store.runsFilter = props.source.id
  go('/tasks')
}
</script>
