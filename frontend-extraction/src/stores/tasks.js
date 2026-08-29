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
    source: { type: 'file_upload', file_ids: [] },
    exec_settings: { concurrency: 5, call_mode: 'async', schedule_type: 'once' }
  })

  const paged = computed(() => list.value)

  const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize.value)))

  // API helpers
  function stLabel(st) {
    const m = { pending: '待执行', running: '处理中', paused: '已暂停', partial: '部分', completed: '完成', failed: '失败', cancelled: '已取消' }
    return m[st] || st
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
      if(d.tasks&&d.tasks.length) console.log('[tasks.load] first task:', d.tasks[0].name?.slice(0,20), 'status='+d.tasks[0].status, 'success='+d.tasks[0].success_count, 'total='+d.tasks[0].total_count)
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

  async function create() {
    const app = useAppStore()
    await app.api('/api/v1/extraction/tasks', { method: 'POST', body: { ...newTask } })
    creating.value = false
    wizardStep.value = 0
    load()
    app.t('任务已创建', 'success')
  }

  async function remove(id) {
    const app = useAppStore()
    await app.api(`/api/v1/extraction/tasks/${id}`, { method: 'DELETE' })
    load()
    app.t('已删除', 'success')
  }

  async function pause(id) {
    const app = useAppStore()
    await app.api(`/api/v1/extraction/tasks/${id}/pause`, { method: 'POST' })
    load()
    app.t('已暂停', 'success')
  }

  async function resume(id) {
    const app = useAppStore()
    await app.api(`/api/v1/extraction/tasks/${id}/resume`, { method: 'POST' })
    load()
    app.t('已恢复', 'success')
  }

  async function cancel(id) {
    const app = useAppStore()
    await app.api(`/api/v1/extraction/tasks/${id}/cancel`, { method: 'POST' })
    load()
    app.t('已取消', 'success')
  }

  async function retryFailed(id) {
    const app = useAppStore()
    const r = await app.api(`/api/v1/extraction/tasks/${id}/retry`, { method: 'POST' })
    const d = await r.json()
    app.t(`重试 ${d.retried} 条`, 'success')
    load()
  }

  function resetFilter() {
    filter.status = ''; filter.type = ''; filter.search = ''; filter.source = ''; filter.config_id = ''
    page.value = 1
    load()
  }

  return { list, total, detail, results, resTotal, resPage, filter, page, pageSize, selectedIds, stats, hasData, creating, wizardStep, newTask, paged, totalPages, stLabel, sLabel, schLabel, fmtMs, fmtDate, load, loadStats, loadDetail, loadDetailResults, create, remove, pause, resume, cancel, retryFailed, resetFilter }
})
