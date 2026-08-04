import { defineStore } from 'pinia'
import { ref, reactive, computed } from 'vue'
import { useAppStore } from './app'

export const useTaskStore = defineStore('tasks', () => {
  const list = ref([])
  const total = ref(0)
  const detail = ref(null)
  const results = ref([])
  const filter = reactive({ status: '', type: '', search: '', source: '', config_id: '' })
  const page = ref(1)
  const pageSize = ref(10)
  const selectedIds = ref([])
  const stats = ref({ total: 0, success: 0, failed: 0, running: 0, scheduled: 0, today: 0 })

  // 新建任务向导
  const creating = ref(false)
  const wizardStep = ref(0)
  const newTask = reactive({
    name: '', config_id: '', model_id: '',
    source: { type: 'file_upload', file_ids: [] },
    exec_settings: { concurrency: 5, call_mode: 'async', schedule_type: 'once' }
  })

  const filtered = computed(() => {
    let tasks = list.value
    if (filter.status) tasks = tasks.filter(t => t.status === filter.status)
    if (filter.type) {
      if (filter.type === 'chain') tasks = tasks.filter(t => t.exec_settings?.policy_id)
      else tasks = tasks.filter(t => t.schedule_type === filter.type)
    }
    if (filter.source) tasks = tasks.filter(t => t.source?.type === filter.source)
    if (filter.search) tasks = tasks.filter(t => t.name.toLowerCase().includes(filter.search.toLowerCase()))
    return tasks
  })

  const paged = computed(() => {
    const s = (page.value - 1) * pageSize.value
    return filtered.value.slice(s, s + pageSize.value)
  })

  const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize.value)))

  // API helpers
  function stLabel(st) {
    const m = { pending: '待执行', running: '处理中', paused: '已暂停', partial: '部分完成', completed: '完成', failed: '失败', cancelled: '已取消' }
    return m[st] || st
  }

  function sLabel(s) {
    if (!s?.type) return '-'
    if (s.type === 'db_field') return `库: ${s.table_name}.${s.field_name}`
    if (s.type === 'file_upload') return `${(s.file_ids || []).length}个文件`
    if (s.type === 'server_dir') return `目录: ${s.dir_path}`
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
    return ts.slice(0, 16).replace('T', ' ')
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
      params.set('days', '90')
      const r = await app.api(`/api/v1/extraction/tasks?${params.toString()}`)
      const d = await r.json()
      list.value = d.tasks || []
      total.value = d.total || 0
    } catch (e) {}
  }

  async function loadStats() {
    const app = useAppStore()
    try {
      const r = await app.api('/api/v1/extraction/stats/overview')
      stats.value = await r.json()
    } catch (e) {}
  }

  async function loadDetail(id) {
    const app = useAppStore()
    try {
      const r = await app.api(`/api/v1/extraction/tasks/${id}`)
      detail.value = await r.json()
      results.value = []
      const rr = await app.api(`/api/v1/extraction/tasks/${id}/results?limit=100`)
      const d = await rr.json()
      results.value = d.results || []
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

  return { list, total, detail, results, filter, page, pageSize, selectedIds, stats, creating, wizardStep, newTask, filtered, paged, totalPages, stLabel, sLabel, schLabel, fmtMs, fmtDate, load, loadStats, loadDetail, create, remove, pause, resume, cancel, retryFailed, resetFilter }
})
