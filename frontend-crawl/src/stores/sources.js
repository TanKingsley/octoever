/* 采集源 store —— 采集源/审批/版本/运行指标全部 API + KPI 计算 + /metrics 解析。 */
import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from './app.js'
import { setReservedFieldNames } from '../utils/parseProfile.js'  // 配置下发 → 字段保留名（单一事实源在后端）
import { rejectToastMsg } from '../utils/rejectMsg.js'  // 多项未通过时 toast 只列项名（完整原因在卡片/明细弹窗）
import { buildLandingTaskPayload } from '../utils/handoff.js'  // landing 任务的请求体只有一份（含四项硬约束）

export const STATUS_LABEL = {
  draft: '草稿',
  auto_check: '自动检查中',
  pending_approval: '待审批',
  approved: '已通过',  // 审批状态；启用与否看独立开关（enabled），避免「已启用」与关闭开关矛盾
  rejected: '已拒绝',
}

export const TYPE_LABEL = {
  list_page: '列表页',
  single_page: '单页',
  sitemap: '站点地图',
  api: 'API',
  whole_site: '整站递归',
}

/* ── 任务产出去向判定（投放可选化，三个任务面共用）──
   canExportRun：完成态可导出 = 已落库（target_table 非空，跑历史逻辑）
    或 未落库「有产出」的完成态（success/partial —— partial 有部分产出同样该能导）
    且产出>0（none/file 留存快照/artifact 可生成导出）；
   needsDelivery：未落库且留存数据 → 可跑后推送落库（打开投放抽屉）。
   注意只放行 success/partial，**不是** `produced > 0`：cancelled/error/paused 的产出今日不可导，
   放开属扩大改动面。empty 恒 produced==0，天然不通过。 */
const EXPORTABLE_STATUS = ['success', 'partial']
export function canExportRun(t) {
  if (!t || t.status === 'running') return false
  if (t.target_table) return true
  // 持续任务父行（continuous=1）：produced=多轮累计，最近一轮即使失败/空，累计数据仍可导整份
  if (t.continuous) return (Number(t.produced) || 0) > 0
  return EXPORTABLE_STATUS.includes(t.status) && (Number(t.produced) || 0) > 0
}
export function needsDelivery(t) {
  if (!t || t.target_table || t.status === 'running') return false
  if (t.continuous) return (Number(t.produced) || 0) > 0
  return EXPORTABLE_STATUS.includes(t.status) && (Number(t.produced) || 0) > 0
}

/* 采集源类型实时注释（表单「采集源类型」下拉下方展示） */
export const TYPE_DESC = {
  list_page: '列表页：从种子 URL 抓列表页 → 按「条目选择器」抽出详情链接 → 逐条进详情页产出 1 条；列表页本身不产出',
  single_page: '单页：种子 URL 即目标页，整页正文直接产出 1 条，无需条目选择器',
  sitemap: '站点地图：从 sitemap.xml 展开全部 URL，逐个抓取产出',
  api: 'API：调用 JSON 接口，按返回字段映射产出条目',
  whole_site: '整站递归：从种子 URL 出发，BFS 跟随站内链接递归抓取，受最大深度/最大页数/最小正文长度限制（产出=内容达阈值的页面）',
}

function outcomeKey(o) { return o === 'ok' ? 'ok' : o === 'http_4xx' ? 'e4xx' : o === 'http_5xx' ? 'e5xx' : 'err' }

/* 解析 Prometheus 文本格式的 crawl_* 系列，按 source_id 聚合。 */
export function parseMetrics(text) {
  const agg = {}
  for (const line of text.split('\n')) {
    if (!line.startsWith('crawl_')) continue
    const m = line.match(/^crawl_([a-zA-Z_]+)\{([^}]*)\}\s+([0-9.eE+-]+)/)
    if (!m) continue
    // 去掉 _total / _seconds 后缀（Prometheus 命名），_created 时间戳系列不匹配任何分支自动忽略
    const name = m[1].replace(/_total$/, '').replace(/_seconds$/, '')
    const labels = {}
    for (const kv of m[2].split(',')) {
      const i = kv.indexOf('=')
      if (i > 0) labels[kv.slice(0, i)] = kv.slice(i + 1).replace(/"/g, '')
    }
    const sid = labels.source_id
    if (!sid) continue
    const val = parseFloat(m[3]) || 0
    const src = agg[sid] || (agg[sid] = { ok: 0, e4xx: 0, e5xx: 0, err: 0, parse_fail: 0, dedup: 0, items: 0, last_success: 0, runs: 0, run_duration_sum: 0, run_duration_count: 0, run_hit_rate: null })
    if (name === 'fetches') src[outcomeKey(labels.outcome)] += val
    else if (name === 'parse_fail') src.parse_fail += val
    else if (name === 'dedup_skipped') src.dedup += val
    else if (name === 'items_produced') src.items += val
    else if (name === 'last_success_unixtime') src.last_success = Math.max(src.last_success, val)
    // P1 可观测性（#5）：任务收尾计数（crawl_runs_total{status}，各状态求和）、时长 Histogram
    // 的 _sum/_count（_bucket 不匹配任何分支自动忽略）、命中率 Gauge 快照
    else if (name === 'runs') src.runs += val
    else if (name === 'run_duration_seconds_sum') src.run_duration_sum += val
    else if (name === 'run_duration_seconds_count') src.run_duration_count += val
    else if (name === 'run_hit_rate') src.run_hit_rate = val
  }
  const now = Date.now() / 1000
  for (const s of Object.values(agg)) {
    const total = s.ok + s.e4xx + s.e5xx + s.err
    s.rate = total ? Math.round((s.ok / total) * 100) : null
    s.freshness = s.last_success ? Math.max(0, Math.round((now - s.last_success) / 60)) : null
    s.avg_run_duration = s.run_duration_count ? Math.round((s.run_duration_sum / s.run_duration_count) * 10) / 10 : null
  }
  return agg
}

export const useSourceStore = defineStore('sources', () => {
  const app = useAppStore()
  const sources = ref([])
  const pending = ref([])
  const versions = ref([])
  const runs = ref([])  // 任务历史（crawl_runs 持久化，loadRuns 全量近 200 条缓存）
  const tasks = ref([])  // G3 任务历史服务端分页：当前页 items（TasksView 专用）
  const recentTasks = ref([])  // 驾驶舱专用：近 7 天任务（time=7d & page_size=500），用于按天聚合成功/失败趋势
  const mergedTasks = ref([])  // 驾驶舱「任务运行状态」专用：近 7 天 lines 视图（持续任务父行单行=已并轮次，
                               //   与任务历史列表同口径——一次定时持续任务只占一行，不逐轮重复出现）
  const tasksTotal = ref(0)  // G3 当前筛选条件下的总任务数
  const tasksAllTotal = ref(0)  // G3 无筛选时的总任务数（header「x / 全部」用）
  const taskSums = ref(null)  // /tasks 整段筛序汇总 {fetched, produced}（任务页工具栏左侧统计；null=未加载/旧后端）
  const runsFilter = ref('')  // 卡片「运行记录」→ 任务历史页按源过滤
  const metricsBySource = ref({})
  const crawlConfig = ref({})  // 爬虫运行配置（快照 TTL 等）
  const quota = ref({ daily_pages: 0, used_today: 0, remaining: null, enabled: false })  // 每日配额用量
  const quotaLoaded = ref(false)  // E5：配额是否已加载（避免初始「未启用」文案加载完翻脸）
  const templates = ref([])  // 预置采集源模板市场（只读目录）
  const templatesErr = ref('')  // G2.4 模板目录加载失败信息（空=正常，用于区分「错误」与「空目录」）
  const usage = ref(null)  // 资源大盘聚合 {totals, daily, by_source}
  const loading = ref(false)
  const booted = ref(false)  // 首次 loadAll 完成标记：驾驶舱空态判定须等初始加载结束，避免首帧闪空态

  const role = localStorage.getItem('nl2sql_role') || 'viewer'
  const username = localStorage.getItem('nl2sql_user') || ''
  const isSuper = computed(() => role === 'super_admin')
  const canEdit = computed(() => ['editor', 'analyst', 'admin', 'super_admin'].includes(role))
  /* v0.35 解析模板：admin/super_admin 可维护（editor 只读市场、不写模板）——勿用含 editor 的 canEdit */
  const canManageTemplates = computed(() => ['admin', 'super_admin'].includes(role))
  /* 联动重放 = 再跑一遍模型 ⇒ 与后端同档 analyst；⛔ 别复用 canEdit（含 editor，40 级会被 403） */
  const canReplay = computed(() => ['analyst', 'admin', 'super_admin'].includes(role))

  /* 审批页「我的提交」：我创建的采集源 */
  const mySubmissions = computed(() =>
    sources.value.filter(s => (s.created_by || '') === username))

  /* 累计产出（口径：任务记录 crawl_runs.produced 之和，持久化）。
     ⚠️ 不要用 /metrics 的 crawl_items_produced_total：那是进程生命周期计数，
     服务重启即归零，而 crawl_runs/版本快照是持久化的 → 会出现「累计产出=0 但快照 9 条」。
     produced 是引擎去重后的产出条数（snapshot row_count 含 overwrite 改写，口径不同）。 */
  const runItems = computed(() =>
    runs.value.reduce((a, r) => a + (Number(r.produced) || 0), 0))

  /* 版本快照口径：个数 + 落库行数之和（row_count 快照期写入行数）。 */
  const versionStats = computed(() => {
    const count = versions.value.length
    const rows = versions.value.reduce((a, v) => a + (Number(v.row_count) || 0), 0)
    return { count, rows }
  })

  /* 跨源去重条数（进程内 Prometheus 计数，仅作管线统计展示）。 */
  const dedupTotal = computed(() =>
    Object.values(metricsBySource.value).reduce((a, m) => a + (m.dedup || 0), 0))

  const kpis = computed(() => {
    const total = sources.value.length
    const pendingCount = sources.value.filter(s => s.status === 'pending_approval').length
    const enabled = sources.value.filter(s => s.enabled).length
    const items = runItems.value
    let ok = 0, fetches = 0, freshnessSum = 0, freshnessN = 0
    for (const s of sources.value) {
      const m = metricsBySource.value[s.id]
      if (!m) continue
      ok += m.ok || 0
      fetches += (m.ok || 0) + (m.e4xx || 0) + (m.e5xx || 0) + (m.err || 0)
      if (m.freshness !== null) { freshnessSum += m.freshness; freshnessN++ }
    }
    const rate = fetches ? Math.round((ok / fetches) * 100) : null
    const freshness = freshnessN ? Math.round(freshnessSum / freshnessN) : null
    return { total, pendingCount, enabled, items, rate, freshness }
  })

  async function loadAll() {
    loading.value = true
    try {
      // allSettled：任一 loader 失败不拖垮整批刷新——写操作（save/remove/审批）成功后再刷新失败
      // 不应让调用方误判为写失败（否则用户重试 → 重复写入）。
      await Promise.allSettled([loadSources(), loadPending(), loadVersions(), loadRuns(), loadMetrics(),
                                loadQuota(), loadTemplates(), loadUsage(), loadCrawlConfig()])
    } finally {
      loading.value = false
      booted.value = true
    }
  }

  async function loadTemplates() {
    templatesErr.value = ''
    try {
      const r = await app.api('/api/v1/crawl/templates')
      templates.value = await r.json()
    } catch (e) { templates.value = []; templatesErr.value = e.message || '模板目录加载失败' }
  }

  /* ── 解析模板（v0.35 实体化：admin 维护 / editor+ 建源时引用 / 全角色市场只读目录）── */
  const isTemplateManager = computed(() => canManageTemplates.value)

  /* 模板血缘展示（目录里找 id → {name,builtin}；未加载/找不到 → null）。 */
  function templateInfo(id) {
    if (!id) return null
    const t = templates.value.find(x => x.id === id)
    return t ? { name: t.name, builtin: !!t.builtin } : null
  }

  async function saveTemplate(payload, id = '') {
    const r = id
      ? await app.api('/api/v1/crawl/templates/' + id, { method: 'PUT', body: payload })
      : await app.api('/api/v1/crawl/templates', { method: 'POST', body: payload })
    const j = await r.json()
    await loadTemplates()
    return j
  }

  async function removeTemplate(id) {
    try {
      await app.api('/api/v1/crawl/templates/' + id, { method: 'DELETE' })
      await loadTemplates()
    } catch (e) {
      // 孤儿守卫 → 409（detail 列引用方）等失败一律静默抛给调用方兜底（两击删除无 toast）
      throw e
    }
  }

  async function duplicateTemplate(id) {
    const r = await app.api('/api/v1/crawl/templates/' + id + '/duplicate', { method: 'POST' })
    const j = await r.json()
    await loadTemplates()
    return j
  }

  /* 复制采集源（editor+）：POST /sources/{id}/duplicate，服务端读**未脱敏**原源全量拷贝
     （含 cookies/headers/代理/conn 口令），副本落 draft/未启用并走正常审批，响应仍脱敏。
     body 必须给 {}（后端 payload 是可选 dict，空 body 在部分客户端会 422）。 */
  async function duplicateSource(id, name = '') {
    const r = await app.api('/api/v1/crawl/sources/' + id + '/duplicate',
                            { method: 'POST', body: name ? { name } : {} })
    const j = await r.json()
    await loadAll()
    return j
  }

  async function loadUsage(page = 1, pageSize = 50, silent = false) {
    try {
      const r = await app.api(`/api/v1/crawl/usage?page=${page}&page_size=${pageSize}`, { _silent: silent })
      usage.value = await r.json()
    } catch { usage.value = null }
  }

  async function loadCrawlConfig() {
    try {
      const r = await app.api('/api/v1/crawl/config')
      crawlConfig.value = await r.json()
    } catch { crawlConfig.value = {} }
    /* 自定义字段保留名下发给 parseProfile（字段表行内红字 + 保存前拦截）——单一事实源在后端，
       这里只做装载；失败走空表 = 不提示（降级也不误报）。 */
    setReservedFieldNames(crawlConfig.value.reserved_field_names)
  }

  async function setExtractionLink(enabled) {
    try {
      const r = await app.api('/api/v1/crawl/config/extraction_link',
                              { method: 'PUT', body: { enabled } })
      const j = await r.json()
      crawlConfig.value = { ...(crawlConfig.value || {}), extraction_link: j.extraction_link }
    } catch (e) {
      app.t(e.message, 'error')
      throw e
    }
  }

  async function setAutoApprove(enabled) {
    try {
      const r = await app.api('/api/v1/crawl/config/auto_approve',
                              { method: 'PUT', body: { enabled } })
      const j = await r.json()
      crawlConfig.value = { ...(crawlConfig.value || {}), auto_approve: j.auto_approve }
    } catch (e) {
      app.t(e.message, 'error')
      throw e
    }
  }

  async function loadQuota(silent = false) {
    try {
      const r = await app.api('/api/v1/crawl/quota', { _silent: silent })
      quota.value = await r.json()
    } catch { /* 保留旧值 */ }
    finally { quotaLoaded.value = true }
  }

  async function loadSources(silent = false) {
    const r = await app.api('/api/v1/crawl/sources', { _silent: silent })
    sources.value = await r.json()
  }

  async function loadPending() {
    if (!isSuper.value) { pending.value = []; return }
    const r = await app.api('/api/v1/crawl/sources/pending')
    pending.value = await r.json()
  }

  async function loadVersions(sourceId = '') {
    const q = sourceId ? '?source_id=' + encodeURIComponent(sourceId) + '&limit=200' : '?limit=100'
    const r = await app.api('/api/v1/crawl/versions' + q)
    const arr = await r.json()
    versions.value = arr
    return arr
  }

  /* 「最近运行」= occurrences 视角（view=runs）：非 continuous 行 ∪ 账本轮，每条=一次执行。
     持续任务父行（continuous=1 累计行）不进 occurrences —— 否则它会以历史累计冒充单次执行。 */
  async function loadRuns(silent = false) {
    const r = await app.api('/api/v1/crawl/tasks?view=runs&page_size=200', { _silent: silent })
    const j = await r.json()
    runs.value = j.items || []
  }

  /* 驾驶舱专用：近 7 天任务（时间线 + 失败告警样本 + 落库表兜底），page_size 默认 50 足够。
     success/error/cancelled 按天聚合已改由 /crawl/usage daily 后端提供，不再依赖全量拉取。
     view=runs（occurrences）：每条=一轮/一次执行，时间线与热力图口径一致（父行累计不冒充单次）。 */
  async function loadRecentTasks(silent = false, pageSize = 50) {
    try {
      const r = await app.api(`/api/v1/crawl/tasks?time=7d&view=runs&page_size=${pageSize}`, { _silent: silent })
      const j = await r.json()
      recentTasks.value = j.items || []
    } catch { /* 保留旧值 */ }
  }

  /* 驾驶舱「任务运行状态」专用：近 7 天 **lines 视图**（默认，无 view 参数）= 任务历史列表同款
     parent-row 视图 —— 定时持续任务折叠成父行单行（fetched/produced=多轮累计、rounds=已并轮次），
     手动/非持续行照旧一条一执行。驾驶舱卡片据此与任务历史口径一致（持续任务不逐轮铺满 top5）。 */
  async function loadMergedTasks(silent = false, pageSize = 50) {
    try {
      const r = await app.api(`/api/v1/crawl/tasks?time=7d&page_size=${pageSize}`, { _silent: silent })
      const j = await r.json()
      mergedTasks.value = j.items || []
    } catch { /* 保留旧值 */ }
  }

  /* G3 任务历史服务端分页：TasksView 专用，按 page/source_id/status/time 拉当前页。
     ⚠️ 与 loadRuns（全量近 200 条缓存，供各视图「最近运行」）互不干扰。 */
  async function loadTasks(opts = {}) {
    const p = new URLSearchParams()
    if (opts.page) p.set('page', opts.page)
    if (opts.pageSize) p.set('page_size', opts.pageSize)
    if (opts.sourceId) p.set('source_id', opts.sourceId)
    if (opts.status) p.set('status', opts.status)
    if (opts.time) p.set('time', opts.time)
    const qs = p.toString()
    // opts.silent：后台心跳轮询用（TasksView 2s/15s 自适应心跳）—— 失败不弹 toast，
    // 否则后端抖动时按心跳频率刷屏；与 loadSources/loadRuns 的 silent 位置参数同精神。
    const r = await app.api('/api/v1/crawl/tasks' + (qs ? '?' + qs : ''), { _silent: opts.silent === true })
    const j = await r.json()
    tasks.value = j.items || []
    tasksTotal.value = j.total || 0
    taskSums.value = j.sums || null
    if (!opts.sourceId && !opts.status && !opts.time) tasksAllTotal.value = j.total || 0
  }

  /* 真·单行持续任务（continuous=1）判定与运行态辅助。TasksView / 详情抽屉复用。 */
  const isContinuousTask = (t) => !!(t && t.continuous)
  const roundLive = (t) => (t && t.round_live) || {}
  const roundNo = (t) => (t && (t.round_no || t.rounds)) || 0
  /* occurrence → 可执行任务的 id：账本轮（round_of 指向连续父行）的终止/导出/投放深操作归属父行；
     普通任务行/父行本身返回自身 id。 */
  const taskIdOf = (t) => (t && t.round_of && t.round_of !== t.id) ? t.round_of : (t ? t.id : null)

  async function loadRun(runId) {
    const r = await app.api('/api/v1/crawl/tasks/' + runId)
    return r.json()
  }

  async function stopTask(runId) {
    const r = await app.api('/api/v1/crawl/tasks/' + runId + '/stop', { method: 'POST' })
    return r.json()
  }

  /* 任务暂停：与 stopTask 同构 —— 后端与「终止」共用同一套协作式收手机制（页边界收手 +
     已抓部分落库），只差终局状态 status=paused（任务历史可点「继续」）。
     返回 "pausing"（已受理）而非 "paused"：引擎在页边界才收手，由轮询把行刷成 paused。 */
  async function pauseTask(runId) {
    const r = await app.api('/api/v1/crawl/tasks/' + runId + '/pause', { method: 'POST' })
    return r.json()
  }

  /* ── 投放可选化：跑后推送落库 / 导出文件（delivery 契约冻结于 B9） ── */

  /* 管理员可读的全部落库数据源（NL2SQL ds_* 台账；403 回退调用方文本输入） */
  const adminDatasources = ref([])
  const adminDsLoaded = ref(false)
  async function fetchAdminDatasources(silent = true) {
    try {
      const r = await app.api('/api/v1/admin/datasources', { _silent: silent })
      const arr = await r.json()
      if (Array.isArray(arr)) { adminDatasources.value = arr; adminDsLoaded.value = true }
    } catch (e) { adminDatasources.value = [] }
    return adminDatasources.value
  }

  /* GET /tasks/{id}/delivery：run 是否已落库 + 留存快照 + mode/默认导出格式/artifact 状态 */
  async function getDeliveryMeta(runId) {
    const r = await app.api('/api/v1/crawl/tasks/' + runId + '/delivery')
    return r.json()
  }

  /* POST /tasks/{id}/deliver/db：把未落库 run 留存行推送到指定数据源库表 */
  async function deliverToDb(runId, body) {
    const r = await app.api('/api/v1/crawl/tasks/' + runId + '/deliver/db',
                            { method: 'POST', body: body || {} })
    return r.json()
  }

  /* GET /tasks/{id}/export?format=：返回 raw Response（调用方做 blob 下载，Bearer 已带） */
  async function exportRun(runId, fmt = 'csv') {
    return app.api('/api/v1/crawl/tasks/' + runId + '/export?format=' + encodeURIComponent(fmt),
                   { _silent: true })
  }

  async function loadMetrics(silent = false) {
    try {
      const r = await app.api('/metrics', { _silent: true })  // metrics 恒静默：prom 文本大，不触发 busy 条
      metricsBySource.value = parseMetrics(await r.text())
    } catch (e) {
      metricsBySource.value = {}
    }
  }

  /* ── 采集源操作 ── */

  async function saveSource(payload, id = '') {
    const r = id
      ? await app.api('/api/v1/crawl/sources/' + id, { method: 'PUT', body: payload })
      : await app.api('/api/v1/crawl/sources', { method: 'POST', body: payload })
    await loadAll()
    return r.json()
  }

  async function removeSource(id) {
    try {
      await app.api('/api/v1/crawl/sources/' + id, { method: 'DELETE' })
      await loadAll()
      return true
    } catch (e) {
      return false  // 两击删除：守卫拦截静默，卡片保留（无 toast，删除确认即反馈）
    }
  }

  async function submitSource(id) {
    const r = await app.api('/api/v1/crawl/sources/' + id + '/submit', { method: 'POST' })
    const j = await r.json()
    if (j.status === 'rejected') app.t(rejectToastMsg(j), 'error')
    await loadAll()
    return j
  }

  async function approveSource(id) {
    await app.api('/api/v1/crawl/sources/' + id + '/approve', { method: 'POST' })
    await loadAll()
  }

  async function rejectSource(id, reason) {
    await app.api('/api/v1/crawl/sources/' + id + '/reject', { method: 'POST', body: { reason } })
    app.t('已拒绝：' + (reason || '未填原因'), 'warning')
    await loadAll()
  }

  async function runSource(id) {
    try {
      /* 不带 fetch_limit → 后端按「源级单轮抓取条数（表单可设）> 全局默认 2000」解析 */
      await app.api('/api/v1/crawl/sources/' + id + '/run', { method: 'POST' })
    } catch (e) {
      app.t(e.message, 'error')
    }
    await loadAll()
  }

  /* 任务历史「批量重试」专用：静默触发单源抓取（不 toast / 不 loadAll），
     失败抛 e.message 由调用方逐源汇总后统一 toast —— 与 runSource 口径一致（同端点同参数）。 */
  async function runSourceMuted(id) {
    /* 同上：不带 fetch_limit → 后端按源级配置/全局默认解析（批量重试口径与单跑一致） */
    await app.api('/api/v1/crawl/sources/' + id + '/run', { method: 'POST', _silent: true })
  }

  /* 任务历史「批量删除记录」：POST /tasks/batch-delete（editor+），删 crawl_runs 台账行
     **并级联删该任务的留存快照（crawl_versions）与导出产物文件**；已落库业务表数据不动。
     返回 {deleted, skipped_running, skipped_continuous, snapshots, artifacts}。
     skipped_continuous=在用（源仍启用调度）的持续任务父行，调用方提示先停用源再清理。 */
  async function deleteTasks(ids) {
    const r = await app.api('/api/v1/crawl/tasks/batch-delete', { method: 'POST', body: { ids } })
    return r.json()
  }

  async function toggleEnabled(src) {
    try {
      await app.api('/api/v1/crawl/sources/' + src.id, { method: 'PUT', body: { enabled: !src.enabled } })
    } catch (e) {
      app.t(e.message, 'error')
    }
    await loadAll()
  }

  /* 超管手动恢复被反爬自动暂停的采集源：清暂停态、冷却期立即解除（后端 POST /sources/{id}/resume） */
  async function resumeSource(id) {
    await app.api('/api/v1/crawl/sources/' + id + '/resume', { method: 'POST' })
    await loadAll()
  }

  /* 重置增量基线（v0.34）：删除该源「已见 URL」→ 下一轮恢复全量重抓（DELETE /sources/{id}/seen）。
     不改源配置、不触发重新审批。返回 {deleted}；仅增量模式源显示入口。 */
  async function resetSeen(sourceId) {
    const r = await app.api('/api/v1/crawl/sources/' + sourceId + '/seen', { method: 'DELETE' })
    const j = await r.json()
    await loadSources(true)
    return j
  }

  /* ── 下游联动（爬虫 → 提取）──
     链路状态一律由后端给（status / reason 原样渲染），⛔ 前端不另造文案。
     `error` 走卡片内联，不弹全局 toast（提示飘在右下角说明不了是哪张卡失败）。 */
  const handoffInfo = ref({ consumers: [], candidates: [], trigger: null, window: null, loaded: false, error: '' })

  /* 新建采集源时还没有 id：先列出「可接入的提取任务」让用户选，保存后再补绑定。
     形状与 `handoffInfo.candidates` 一致，`bound` 恒 false。 */
  const candidateTasks = ref({ items: [], loaded: false, error: '' })
  async function loadCandidateTasks() {
    try {
      const r = await app.api('/api/v1/crawl/handoff/candidates', { _silent: true })
      const j = await r.json()
      candidateTasks.value = { items: j.candidates || [], loaded: true, error: '' }
    } catch (e) {
      candidateTasks.value = { ...candidateTasks.value, loaded: true, error: e.message || '加载失败' }
    }
  }

  /* 同一源的并发只发一次 GET：详情卡与配置向导第 ⑦ 步会**同时挂载**，
     不合并就是每次打开弹窗都打两枪（结果一样，纯浪费）。只合并**并发**，不缓存结果 ——
     心跳/重放后的刷新照常真发。 */
  let _hoInflight = null
  async function loadHandoffs(sourceId) {
    if (!sourceId) return
    if (_hoInflight && _hoInflight.id === sourceId) return _hoInflight.p
    const p = _fetchHandoffs(sourceId)
    _hoInflight = { id: sourceId, p }
    p.finally(() => { if (_hoInflight && _hoInflight.p === p) _hoInflight = null })
    return p
  }
  async function _fetchHandoffs(sourceId) {
    try {
      const r = await app.api('/api/v1/crawl/sources/' + sourceId + '/consumers', { _silent: true })
      const j = await r.json()
      handoffInfo.value = {
        consumers: j.consumers || [], candidates: j.candidates || [],
        trigger: j.trigger || null,
        window: j.window || null, loaded: true, error: '',
      }
    } catch (e) {
      handoffInfo.value = { ...handoffInfo.value, loaded: true, error: e.message || '加载失败' }
    }
  }

  /* 单趟 run 的下游回执（链路视图）。404 = 这趟 run 没有联动或已被历史清理。 */
  async function loadRunHandoffs(runId) {
    const r = await app.api('/api/v1/crawl/runs/' + runId + '/handoffs', { _silent: true })
    const j = await r.json()
    return j.handoffs || []
  }

  /* 在**采集源这一侧**直接接入 / 解除提取任务（跨模块写：会改提取任务的 source 与定时） */
  async function bindConsumer(sourceId, extractionTaskId) {
    const r = await app.api('/api/v1/crawl/sources/' + sourceId + '/consumers', {
      method: 'POST', body: { extraction_task_id: extractionTaskId },
    })
    return r.json()
  }
  async function unbindConsumer(sourceId, extractionTaskId) {
    const r = await app.api('/api/v1/crawl/sources/' + sourceId + '/consumers/'
      + encodeURIComponent(extractionTaskId), { method: 'DELETE' })
    return r.json()
  }

  /* ── 用**已有提取配置**直接建任务（不再要求跳去提取模块走 4 步向导）──
     配置与模型都读提取模块的公开读端点；写走同一个 POST /extraction/tasks，
     校验（landing 四项硬约束、输出必须落库）与提取向导完全一致 ⇒ 这里不另设闸门。
     只读一次并缓存：配置/模型在弹窗开着的这几秒里不会变，真变了重新打开即刷新。 */
  const linkOptions = ref({ configs: [], models: [], loaded: false, error: '' })
  let _linkInflight = null
  async function loadLinkOptions(force = false) {
    if (!force && linkOptions.value.loaded) return
    if (_linkInflight) return _linkInflight
    _linkInflight = _fetchLinkOptions()
    try { return await _linkInflight } finally { _linkInflight = null }
  }
  async function _fetchLinkOptions() {
    try {
      const [rc, rm] = await Promise.all([
        app.api('/api/v1/extraction/configs', { _silent: true }),
        app.api('/api/v1/extraction/models', { _silent: true }),
      ])
      const [jc, jm] = await Promise.all([rc.json(), rm.json()])
      linkOptions.value = {
        // 停用的配置不能新建任务（提取侧向导也只在启用集合里选）
        configs: (Array.isArray(jc) ? jc : []).filter(c => c && c.enabled !== false),
        models: Array.isArray(jm) ? jm : [],
        loaded: true, error: '',
      }
    } catch (e) {
      linkOptions.value = { ...linkOptions.value, loaded: true, error: e.message || '加载失败' }
    }
  }

  async function createLandingTask({ sourceId, configId, modelId, name, targetTable }) {
    const r = await app.api('/api/v1/extraction/tasks', {
      method: 'POST',
      body: buildLandingTaskPayload({ sourceId, configId, modelId, name, targetTable }),
    })
    return r.json()
  }

  async function replayHandoff(handoffId, confirmDone = false) {
    const r = await app.api('/api/v1/crawl/handoffs/' + handoffId + '/replay', {
      method: 'POST', body: confirmDone ? { confirm: true } : {},
    })
    return r.json()
  }

  /* 合批窗口（租户级）。只传要改的键 —— 后端按缺键保留，不会把另一项重置成默认。 */
  async function setHandoffWindow(payload) {
    const r = await app.api('/api/v1/crawl/config/handoff', { method: 'PUT', body: payload })
    return r.json()
  }

  /* ── 版本操作 ── */

  async function restoreVersion(id) {
    const r = await app.api('/api/v1/crawl/versions/' + id + '/restore', { method: 'POST' })
    const j = await r.json()
    return j
  }

  async function removeVersion(id) {
    await app.api('/api/v1/crawl/versions/' + id, { method: 'DELETE' })
    await loadVersions()  // 两击删除：成功/失败静默（守卫拦截时下方不执行，行保留，无 toast）
  }

  async function getVersionDetail(id) {
    const r = await app.api('/api/v1/crawl/versions/' + id)
    return r.json()
  }

  /* ── 增量白名单 + 「继续」按钮文案（**三处入口共用**，勿再写第 4 份）──
     白名单与后端 engine._INCREMENTAL_TYPES 同口径；continue 的三处入口
     （任务历史 / 任务详情抽屉 / 采集源详情·本源任务历史）此前各抄一份 effIncr + 各弹一个
     确认框 —— 2026-09-10 用户两次追问「仍有弹窗」，根因就是漏改了后两处。
     现在文案单源，改一处即全改。 */
  function canSkipSeen(t) {
    const s = sources.value.find(x => x.id === (t && t.source_id))
    return !!(s && s.incremental === true && ['list_page', 'sitemap'].includes(s.type))
  }
  /* 「继续」按钮 title 的如实说明（原为各页 confirm 弹窗的正文）：不弹窗，直接挂按钮上
     （用户 2026-09-10：「不需要弹窗提示，直接通过按钮的变化来看就行」）。 */
  function resumeTip(t) {
    const s = sources.value.find(x => x.id === (t && t.source_id))
    const how = canSkipSeen(t)
      ? '该源已开「增量」：跳过已抓过的 URL（断点续跑）；列表页仍会重走一遍。'
      : '该源未开「增量」：无法跳过已抓 URL，将从首页重新抓取一遍。'
    const dup = (s && s.output && s.output.conflict_strategy === 'append')
      ? '\n注意：该源落库冲突策略为「追加」，重复抓到的行会再追加一份。' : ''
    return `继续抓取：新建一条任务记录重新采集该源（之前已抓取的部分照常保留）。\n${how}${dup}`
  }

  return {
    sources, pending, versions, runs, recentTasks, mergedTasks, tasks, tasksTotal, tasksAllTotal, taskSums, runsFilter, metricsBySource, crawlConfig, quota, quotaLoaded, templates, templatesErr, usage, loading, booted,
    canSkipSeen, resumeTip,
    isSuper, canEdit, canManageTemplates, canReplay, isTemplateManager, kpis, username,
    handoffInfo, loadHandoffs, loadRunHandoffs, replayHandoff, setHandoffWindow,
    bindConsumer, unbindConsumer, candidateTasks, loadCandidateTasks,
    linkOptions, loadLinkOptions, createLandingTask,
    runItems, versionStats, dedupTotal,
    mySubmissions,
    adminDatasources, adminDsLoaded,
    loadAll, loadCrawlConfig, loadQuota, loadTemplates, loadUsage, loadSources, loadVersions, loadRuns, loadRecentTasks, loadMergedTasks, loadTasks, loadRun, stopTask, pauseTask,
    isContinuousTask, roundLive, roundNo, taskIdOf,
    fetchAdminDatasources, getDeliveryMeta, deliverToDb, exportRun,
    setExtractionLink, setAutoApprove,
    saveSource, duplicateSource, removeSource, submitSource, approveSource, rejectSource,
    runSource, runSourceMuted, deleteTasks, toggleEnabled, resumeSource, resetSeen, restoreVersion, removeVersion, getVersionDetail,
    templateInfo, saveTemplate, removeTemplate, duplicateTemplate,
  }
})
