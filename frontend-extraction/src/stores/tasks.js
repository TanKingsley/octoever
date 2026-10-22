import { defineStore } from 'pinia'
import { ref, reactive, computed } from 'vue'
import { useAppStore } from './app'

export const useTaskStore = defineStore('tasks', () => {
  const list = ref([])
  const total = ref(0)
  const detail = ref(null)
  const results = ref([])
  const resTotal = ref(0)
  const resPage = ref(1)
  const filter = reactive({ status: '', type: '', search: '', source: '', config_id: '' })
  const page = ref(1)
  const pageSize = ref(10)
  const selectedIds = ref([])
  const stats = ref({ total: 0, success: 0, failed: 0, running: 0, scheduled: 0, today: 0, total_processed: 0, today_processed: 0 })
  const hasData = ref(false)

  // 新建任务向导
  const creating = ref(false)
  const wizardStep = ref(0)
  const newTask = reactive({
    name: '', config_id: '', model_id: '',
    // consume_mode 缺键 = recrawl（与「缺键必须=开」方向相反）：老任务行为一个字节都不变
    source: { type: 'file_upload', file_ids: [], consume_mode: 'recrawl' },
    exec_settings: { concurrency: 5, call_mode: 'async', schedule_type: 'once', store_source_content: false }
  })

  const paged = computed(() => list.value)

  const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))

  // API helpers
  /* 联动模板 = 落地任务（`consume_mode=landing`）且**不是**某批的子任务（无 `handoff_template_id`）。
     🔴 它自己永远不执行：每批回执到齐后由消费侧克隆一个 `(联动 N 条)` 子任务去跑。
        所以模板的状态会一直停在 `pending` —— 显示「待执行」会让人以为卡住了。 */
  function isLinkTemplate(t) {
    const src = (t && t.source) || {}
    const es = (t && t.exec_settings) || {}
    return String(src.consume_mode || '').toLowerCase() === 'landing' && !es.handoff_template_id
  }

  function stLabel(st, task) {
    if (task && isLinkTemplate(task) && (st === 'pending' || st === 'paused')) return '联动待命'
    const m = { pending: '待执行', running: '处理中', paused: '已暂停', partial: '部分', completed: '完成', failed: '失败', cancelled: '已取消' }
    return m[st] || st
  }

  /* 进度列的文字（模板没有"执行进度"，只有"在等回执"） */
  function pendingText(t) {
    return isLinkTemplate(t) ? '待命 · 等回执' : '待执行'
  }

  function sLabel(s) {
    if (!s?.type) return '-'
    if (s.type === 'db_field') return `库: ${s.table_name}.${s.field_name}`
    if (s.type === 'file_upload') return `${(s.file_ids || []).length}个文件`
    if (s.type === 'server_dir') return `目录: ${s.dir_path}`
    if (s.type === 'crawl') {
      const ids = (s.crawl_source_ids && s.crawl_source_ids.length) ? s.crawl_source_ids
        : (s.crawl_source_id ? [s.crawl_source_id] : [])
      return `爬取: ${ids.length}源`
    }
    return s.type
  }

  function schLabel(t) {
    const st = t.schedule_type || t.exec_settings?.schedule_type
    if (!st || st === 'once') return '一次'
    const m = { hourly: '每小时', daily: '每天 08:00', weekly: '每周一 08:00', cron: 'Cron' }
    return m[st] || st
  }

  function fmtMs(ms) {
    if (ms < 1000) return ms.toFixed(0) + 'ms'
    if (ms < 60000) return (ms / 1000).toFixed(1) + 's'
    return Math.floor(ms / 60000) + 'm' + Math.round((ms % 60000) / 1000) + 's'
  }

  function fmtDate(ts) {
    if (!ts) return ''
    const d = ts.slice(0, 10)
    const t = (ts.slice(11, 19) || '').replace('T', ' ')
    return '<span style="font-size:12px;">' + d + '</span> <span style="font-size:10px;color:var(--c-text-muted);">' + t + '</span>'
  }

  // API calls
  async function load() {
    const app = useAppStore()
    try {
      const params = new URLSearchParams()
      if (filter.status) params.set('status', filter.status)
      if (filter.type) params.set('type', filter.type)
      if (filter.search) params.set('search', filter.search)
      if (filter.source) params.set('source', filter.source)
      if (filter.config_id) params.set('config_id', filter.config_id)
      params.set('days', '90')
      params.set('offset', (page.value - 1) * pageSize.value)
      params.set('limit', pageSize.value)
      const r = await app.api(`/api/v1/extraction/tasks?${params.toString()}`)
      const d = await r.json()
      list.value = d.tasks || []
      total.value = d.total || 0
      if(total.value>0)hasData.value=true
    } catch (e) { console.error('[tasks.load]', e) }
  }

  async function loadStats() {
    const app = useAppStore()
    try {
      const r = await app.api('/api/v1/extraction/stats/overview')
      stats.value = await r.json()
      if(stats.value.total>0)hasData.value=true
    } catch (e) {}
  }

  async function loadDetail(id) {
    const app = useAppStore()
    try { const r = await app.api(`/api/v1/extraction/tasks/${id}`); detail.value = await r.json() } catch (e) { app.t('加载任务详情失败', 'error') }
  }
  async function loadDetailResults(statusFilter = '') {
    const app = useAppStore()
    if (!detail.value) return
    try {
      const offset = Math.max(0, (resPage.value - 1) * 10)
      let url = `/api/v1/extraction/tasks/${detail.value.id}/results?offset=${offset}&limit=10`
      if (statusFilter) url += '&status=' + statusFilter
      const r = await app.api(url)
      const d = await r.json()
      results.value = d.results || (Array.isArray(d) ? d : [])
      resTotal.value = d.total || (Array.isArray(d) ? d.length : 0)
    } catch (e) {}
  }

  /* ── 写操作：一律 catch 后弹 error，**失败时后续几步（关向导 / 关弹窗 / 刷新 / 成功提示）都不执行**
     ⇒ 用户看到的是「没发生」，而不是「看起来成功了但其实没有」。
     ⚠️ 成功类提示已按采集那套口径清掉：行状态本身自明（列表已刷新、状态标签已变），不该再打断。 ── */
  async function create() {
    const app = useAppStore()
    try {
      await app.api('/api/v1/extraction/tasks', { method: 'POST', body: { ...newTask } })
      creating.value = false
      wizardStep.value = 0
      load()
    } catch (e) { app.t(e.message || '创建任务失败', 'error') }   // 向导保持打开，参数还在，改完可直接重试
  }

  async function remove(id) {
    const app = useAppStore()
    try {
      await app.api(`/api/v1/extraction/tasks/${id}`, { method: 'DELETE' })
      load()
    } catch (e) { app.t(e.message || '删除任务失败', 'error') }
  }

  async function pause(id) {
    const app = useAppStore()
    try {
      await app.api(`/api/v1/extraction/tasks/${id}/pause`, { method: 'POST' })
      load()
    } catch (e) { app.t(e.message || '暂停失败', 'error') }
  }

  async function resume(id) {
    const app = useAppStore()
    try {
      await app.api(`/api/v1/extraction/tasks/${id}/resume`, { method: 'POST' })
      load()
    } catch (e) { app.t(e.message || '恢复失败', 'error') }
  }

  async function cancel(id) {
    const app = useAppStore()
    try {
      await app.api(`/api/v1/extraction/tasks/${id}/cancel`, { method: 'POST' })
      load()
    } catch (e) { app.t(e.message || '取消失败', 'error') }
  }

  async function retryFailed(id) {
    const app = useAppStore()
    try {
      const r = await app.api(`/api/v1/extraction/tasks/${id}/retry`, { method: 'POST' })
      const d = await r.json()
      // 告知型：重试了**几条**是这一屏读不出来的（行状态只显示成功/失败，不显示"这条是重试来的"）
      app.t(`重试 ${d.retried} 条`, 'info')
      load()
    } catch (e) { app.t(e.message || '重试失败', 'error') }
  }

  function resetFilter() {
    filter.status = ''; filter.type = ''; filter.search = ''; filter.source = ''; filter.config_id = ''
    page.value = 1
    load()
  }

  return { list, total, detail, results, resTotal, resPage, filter, page, pageSize, selectedIds, stats, hasData, creating, wizardStep, newTask, paged, totalPages, stLabel, isLinkTemplate, pendingText, sLabel, schLabel, fmtMs, fmtDate, load, loadStats, loadDetail, loadDetailResults, create, remove, pause, resume, cancel, retryFailed, resetFilter }
})
