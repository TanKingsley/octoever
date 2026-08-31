<template>
  <div class="wb-page">
    <!-- 区域1：顶部标题 & 快捷操作栏 -->
    <header class="wb-head">
      <div>
        <h2>数据采集工作台</h2>
        <p class="sub">从公网站点到可查询数据集的统一工作台</p>
      </div>
      <div class="wb-head-actions">
        <template v-if="store.canEdit">
          <button class="btn wb-btn-primary btn-sm" @click="ui.open('form')">
            <span v-html="app.icons.plus"></span> 新建采集源
          </button>
          <button class="btn wb-btn-ghost btn-sm" @click="ui.open('templates')">从模板创建</button>
        </template>
        <button class="btn wb-btn-ghost btn-sm" :disabled="refreshing" @click="manualRefresh">
          <span v-if="refreshing" class="spinner"></span>
          <span v-else v-html="app.icons.refresh" style="opacity:.8"></span> 刷新大盘
        </button>
      </div>
    </header>

    <template v-if="!empty">
      <!-- 区域2：业务流转可视化动线（容器卡 + 标题 bar） -->
      <section class="wb-flow-sec" aria-label="数据流转动线">
        <div class="wb-flow-title">数据资产流转全景</div>
        <div class="wb-flow">
          <template v-for="(n, i) in nodes" :key="n.key">
            <WorkflowNodeCard v-bind="n" />
            <div v-if="i < nodes.length - 1" class="wb-flow-link" aria-hidden="true">
              <svg viewBox="0 0 48 2" preserveAspectRatio="none"><line x1="0" y1="1" x2="48" y2="1"/></svg>
            </div>
          </template>
        </div>
      </section>

      <!-- 区域3：今日抓取概览指标卡（label 顶 / value / sub 涨跌 + 右侧 spark） -->
      <section class="wb-metrics" aria-label="今日抓取概览">
        <MetricSparkCard label="今日抓取总量" :value="todayFetched" :spark="fetchedSeries"
                         :spark-color="'var(--c-teal)'" :sub="trend('fetched')" :href="'/tasks'" />
        <MetricSparkCard label="抓取成功率" :value="successRate ?? 0" :decimal="1" suffix="%" :na="successRate === null"
                         :spark="successSeries" :spark-color="'var(--c-teal)'" :sub="successSub" :href="'/tasks'" />
        <MetricSparkCard label="新增增量数据" :value="todayProduced" :spark="producedSeries"
                         :spark-color="'var(--c-primary)'" :sub="trend('produced')" :href="'/tasks'" />
        <MetricSparkCard label="失败任务数" :value="todayFailed" :spark="errorSeries"
                         :spark-color="'var(--c-fail)'" :risk="todayFailed > 0 ? 'err' : ''"
                         :sub="failSub" :href="'/tasks'" />
      </section>

      <!-- 区域4：左右双栏面板 -->
      <section class="wb-panels" aria-label="任务动态与风险监控">
        <!-- 左栏：任务动态时间线 -->
        <div class="wb-panel">
          <div class="wb-panel-head">
            <div class="wb-panel-title">实时任务动态 <span class="cnt">{{ timeline.length }}</span></div>
            <a class="wb-panel-link" @click="go('/tasks')">查看全部</a>
          </div>
          <div class="wb-timeline">
            <TaskTimelineItem v-for="t in timeline" :key="t.id" :task="t" @open="openDetail" />
            <div v-if="!timeline.length" class="wb-risk-none">近 7 天暂无任务记录</div>
          </div>
        </div>
        <!-- 右栏：资源 & 风险监控 -->
        <div class="wb-panel">
          <div class="wb-panel-head">
            <div class="wb-panel-title">资源与风险监控</div>
            <a class="wb-panel-link" @click="go('/usage')">资源大盘</a>
          </div>
          <div class="wb-sec-title">资源占用</div>
          <div class="wb-rings">
            <RingProgress :pct="doneRate" :label="'今日完成率'" :value-text="doneRate === null ? '--' : doneRate + '%'"
                          :sub="doneSub" :color="rateColor(doneRate)" />
            <RingProgress :pct="diskPct" :label="'磁盘空间'" :value-text="diskPct === null ? '—' : diskPct + '%'"
                          :sub="diskSub" :color="usageColor(diskPct)" />
            <RingProgress :pct="quotaPct" :label="'平台配额'" :value-text="quotaDisabled ? '不限' : (quotaPct === null ? '—' : quotaPct + '%')"
                          :sub="quotaSub" :color="usageColor(quotaPct)" />
          </div>
          <div class="wb-sec-title">风险告警</div>
          <div class="wb-risks">
            <RiskAlertItem v-for="(r, i) in risks" :key="i" v-bind="r" />
            <div v-if="!risks.length" class="wb-risk-none">
              <span v-html="app.icons.check" style="opacity:.7"></span> 当前无告警，一切正常
            </div>
          </div>
        </div>
      </section>

      <!-- 底部超管运行设置行：闭环联动 + 自动审批（其余角色不渲染） -->
      <section v-if="store.isSuper" class="wb-settings">
        <div class="quota-hint link-bar" :class="{ 'link-on': store.crawlConfig.extraction_link }">
          <span v-html="app.icons.link"></span>
          闭环联动：<b>{{ store.crawlConfig.extraction_link ? '已开启' : '已关闭' }}</b>
          <span class="link-desc">
            {{ store.crawlConfig.extraction_link
              ? '落库表自动注册数据源 + 入 schema，NL2SQL 可立即查询'
              : '仅落库到目标库，不自动注册数据源（爬虫板块独立运行）' }}
          </span>
          <label class="toggle link-toggle" :title="store.crawlConfig.extraction_link ? '切换为关闭（独立模式）' : '切换为开启（接入闭环）'">
            <input type="checkbox" :checked="!!store.crawlConfig.extraction_link"
                   @change="store.setExtractionLink($event.target.checked)" />
            <span class="slider"></span>
          </label>
        </div>
        <div class="quota-hint link-bar" :class="{ 'link-on': store.crawlConfig.auto_approve }">
          <span v-html="app.icons.shield"></span>
          审批流：<b>{{ store.crawlConfig.auto_approve ? '自动审批' : '人工审批' }}</b>
          <span class="link-desc">
            {{ store.crawlConfig.auto_approve
              ? '合规检查通过后直接置已批准，无需超管人工审批'
              : '合规检查通过后进入待审批，由超管批准启用' }}
          </span>
          <label class="toggle link-toggle" :title="store.crawlConfig.auto_approve ? '切换为人工审批' : '切换为自动审批（免人工）'">
            <input type="checkbox" :checked="!!store.crawlConfig.auto_approve"
                   @change="store.setAutoApprove($event.target.checked)" />
            <span class="slider"></span>
          </label>
        </div>
      </section>

      <!-- 区域5：快速创建入口（空态时已放大到空态引导区，此处隐藏；无任何可建权限时不渲染空网格） -->
      <section v-if="quickCards.length" class="wb-quick" aria-label="快速创建">
        <QuickCreateCard v-for="(c, i) in quickCards" :key="i" v-bind="c" />
      </section>
    </template>

    <!-- 空页面兼容：无任何资产时放大快速创建 + 引导文案 -->
    <template v-else>
      <div class="wb-empty">
        <div class="e-ic" v-html="app.icons.link"></div>
        <h3>暂未创建任何采集资产</h3>
        <p>从公网站点到可查询数据集的完整数据工作台。点击下方按钮开始搭建您的数据采集任务，支持 5 种采集类型与智能反爬策略。</p>
        <div v-if="store.canEdit" class="wb-empty-btns">
          <button class="btn wb-btn-primary btn-sm" @click="ui.open('form')">
            <span v-html="app.icons.plus"></span> 新建采集源
          </button>
          <button class="btn wb-btn-ghost btn-sm" @click="ui.open('templates')">从模板创建</button>
        </div>
      </div>
    </template>

    <!-- 任务详情抽屉（480px） -->
    <TaskDetailDrawer v-if="detailTask" :task="detailTask" @close="detailTask = null" @changed="onDrawerChanged" />
  </div>
</template>

<script setup>
import { computed, ref, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { useDataSourceStore } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { go } from '../router.js'
import WorkflowNodeCard from '../components/WorkflowNodeCard.vue'
import MetricSparkCard from '../components/MetricSparkCard.vue'
import TaskTimelineItem from '../components/TaskTimelineItem.vue'
import RiskAlertItem from '../components/RiskAlertItem.vue'
import QuickCreateCard from '../components/QuickCreateCard.vue'
import RingProgress from '../components/RingProgress.vue'
import TaskDetailDrawer from '../components/TaskDetailDrawer.vue'

const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const ui = useUiStore()

/* 空态：两个 store 初始加载完成（booted）后仍无采集源且无站点档案 → 才渲染空态引导。
   首帧 sources/dataSources 皆空但尚未加载完成，不能提前判定为空（否则每次进驾驶舱都闪空态）。 */
const empty = computed(() => store.booted && dsStore.booted && !store.sources.length && !dsStore.dataSources.length)

/* 任务详情抽屉 */
const detailTask = ref(null)
function openDetail(t) { detailTask.value = t }
function onDrawerChanged() { refresh(true) }

/* ── 区域2 动线节点 ── */
const distinctTables = computed(() => {
  const set = new Set()
  for (const r of [...store.runs, ...store.recentTasks]) if (r.target_table) set.add(r.target_table)
  return [...set]
})
/* 采集数据集/快照/累计产出：优先读 /crawl/usage totals（权威全量，轮询随 usage 刷新），usage 未加载时回退本地 */
const tableCount = computed(() => store.usage?.totals?.distinct_tables ?? distinctTables.value.length)
const snapshotCount = computed(() => store.usage?.totals?.snapshots ?? store.versions.length)
const totalProduced = computed(() => store.usage?.totals?.produced ?? store.runItems)
const nodes = computed(() => {
  const dss = dsStore.dataSources
  const srcs = store.sources
  const running = srcs.filter(s => s.run_state && s.run_state.running).length
  const enabledSrc = srcs.filter(s => s.enabled).length
  const draftSrc = srcs.filter(s => s.status === 'draft').length
  const pendingSrc = srcs.filter(s => s.status === 'pending_approval').length
  const dsEnabled = dss.filter(d => d.enabled).length
  const dsDisabled = dss.length - dsEnabled
  const totalRuns = (store.usage && store.usage.totals && store.usage.totals.runs) ?? store.runs.length
  return [
    { key: 'ds', tone: 'site', icon: app.icons.link, name: '站点档案', count: dss.length,
      pills: [{ label: `有效 ${dsEnabled}`, tone: 'ok' }, { label: `停用 ${dsDisabled}`, tone: 'muted' }],
      tooltip: `总计 ${dss.length} 个 · 启用 ${dsEnabled} · 停用 ${dsDisabled}`,
      href: '/data-sources' },
    { key: 'src', tone: 'source', icon: app.icons.database, name: '采集源', count: srcs.length,
      pills: [{ label: `已启用 ${enabledSrc}`, tone: 'ok' }, { label: `草稿 ${draftSrc}`, tone: 'muted' }],
      tooltip: `总计 ${srcs.length} 个 · 已启用 ${enabledSrc} · 草稿 ${draftSrc} · 待审批 ${pendingSrc}`,
      href: '/sources' },
    { key: 'task', tone: 'task', icon: app.icons.play, name: '执行任务', count: totalRuns,
      pills: [{ label: `运行中 ${running}`, tone: running ? 'running' : 'muted' }],
      tooltip: `累计任务 ${totalRuns} 条 · 运行中 ${running}`,
      href: '/tasks' },
    { key: 'dsets', tone: 'dataset', icon: app.icons.database, name: '采集数据集', count: tableCount.value,
      pills: [{ label: `快照 ${snapshotCount.value}`, tone: 'muted' }],
      tooltip: `落库表 ${tableCount.value} 张 · 快照 ${snapshotCount.value} 个 · 累计产出 ${totalProduced.value}`,
      href: '/tasks' },
  ]
})

/* ── 区域3 今日指标（usage.daily 后端聚合：fetched/produced/success/error/cancelled） ── */
const daily = computed(() => (store.usage && store.usage.daily) || [])
const todayDaily = computed(() => daily.value[daily.value.length - 1] || {})  // daily 恒含今天，末位即今日
const weekDaily = computed(() => daily.value.slice(-7))

const fetchedSeries = computed(() => weekDaily.value.map(d => Number(d.fetched) || 0))
const producedSeries = computed(() => weekDaily.value.map(d => Number(d.produced) || 0))
const successSeries = computed(() => weekDaily.value.map(d => Number(d.success) || 0))
const errorSeries = computed(() => weekDaily.value.map(d => Number(d.error) || 0))

const todayFetched = computed(() => Number(todayDaily.value.fetched) || 0)
const todayProduced = computed(() => Number(todayDaily.value.produced) || 0)
const todaySuccess = computed(() => Number(todayDaily.value.success) || 0)
const todayFailed = computed(() => Number(todayDaily.value.error) || 0)
const todayCancelled = computed(() => Number(todayDaily.value.cancelled) || 0)
const todayFinished = computed(() => todaySuccess.value + todayFailed.value + todayCancelled.value)
const successRate = computed(() => todayFinished.value ? +(todaySuccess.value / todayFinished.value * 100).toFixed(1) : null)
const successSub = computed(() => {
  if (!todayFinished.value) return { text: '今日暂无已完成任务', up: null }
  return { text: `成功 ${todaySuccess.value} · 失败 ${todayFailed.value}`, up: null }
})

/* 较昨日趋势：统一用 usage.daily（权威），末位=今日、次末位=昨日 */
function trend(key) {
  if (daily.value.length < 2) return null
  const t = Number(daily.value[daily.value.length - 1][key]) || 0
  const y = Number(daily.value[daily.value.length - 2][key]) || 0
  if (!y) return { text: '较昨日 —', up: null }
  const d = (t - y) / y * 100
  return { text: `较昨日 ${d >= 0 ? '+' : ''}${d.toFixed(1)}%`, up: d >= 0 }
}
const failSub = computed(() => {
  if (daily.value.length < 2) return { text: '较昨日 —', up: null }
  const d = todayFailed.value - (Number(daily.value[daily.value.length - 2].error) || 0)
  return { text: `较昨日 ${d >= 0 ? '+' : ''}${d}`, up: d < 0 }
})

/* ── 区域4 左栏：时间线（近7天，最新 10 条）──
   后端 /tasks 已按 started_at 倒序返回，直接取前 10 条即可，无需再 sort。 */
const timeline = computed(() => store.recentTasks.slice(0, 10))

/* ── 区域4 右栏：环形指标 ── */
const diskPct = computed(() => {
  const p = store.usage && store.usage.patrol && store.usage.patrol.disk
  if (!p || p.error) return null
  return Math.round(Number(p.pct) || 0)
})
const diskSub = computed(() => {
  const p = store.usage && store.usage.patrol && store.usage.patrol.disk
  if (!p || p.error) return '磁盘不可用'
  return `已用 ${fmtBytes(p.used)} / ${fmtBytes(p.total)}`
})
const quotaDisabled = computed(() => !store.quota.enabled)
const quotaPct = computed(() => {
  if (quotaDisabled.value || !Number(store.quota.daily_pages)) return null
  return Math.min(100, Math.round(Number(store.quota.used_today || 0) / Number(store.quota.daily_pages) * 100))
})
const quotaSub = computed(() =>
  quotaDisabled.value ? '配额未启用（每日无限）' : `已用 ${store.quota.used_today} / ${store.quota.daily_pages} 页`)
const doneRate = computed(() => {
  const fin = todayFinished.value
  return fin ? Math.round(todaySuccess.value / fin * 100) : null
})
const doneSub = computed(() => `${todaySuccess.value} / ${todayFinished.value} 成功`)

function usageColor(pct) {
  if (pct === null || isNaN(pct)) return 'var(--wb-muted)'
  if (pct >= 90) return 'var(--c-fail)'
  if (pct >= 80) return 'var(--c-alert)'
  return 'var(--c-teal)'
}
function rateColor(pct) {
  if (pct === null || isNaN(pct)) return 'var(--wb-muted)'
  if (pct >= 90) return 'var(--c-teal)'
  if (pct >= 60) return 'var(--c-primary)'
  return 'var(--c-alert)'
}
function fmtBytes(n) {
  n = Number(n) || 0
  if (n >= 1 << 30) return (n / (1 << 30)).toFixed(1) + ' GB'
  if (n >= 1 << 20) return (n / (1 << 20)).toFixed(0) + ' MB'
  if (n >= 1 << 10) return (n / (1 << 10)).toFixed(0) + ' KB'
  return n + ' B'
}

/* ── 区域4 右栏：风险告警 Top3 ── */
const risks = computed(() => {
  const list = []
  for (const s of store.sources) {
    if (s.anti_crawl && s.anti_crawl.paused) {
      list.push({ level: 'err', icon: app.icons.alert, title: `反爬暂停 · ${s.name}`,
        desc: s.anti_crawl.pause_reason || '连续触发反爬阈值，已自动冷却', on: () => go('/sources/' + s.id), sev: 0 })
    }
    if (s.last_check && s.last_check.status === 'fail') {
      list.push({ level: 'err', icon: app.icons.shield, title: `合规检查失败 · ${s.name}`,
        desc: '待处理，建议人工复核', on: () => go('/sources/' + s.id), sev: 1 })
    }
  }
  if (store.quota.enabled && quotaPct.value !== null && quotaPct.value >= 80) {
    list.push({ level: 'warn', icon: app.icons.zap, title: '平台配额即将耗尽',
      desc: `今日已用 ${quotaPct.value}%，请关注剩余额度`, on: () => go('/usage'), sev: 2 })
  }
  const lastFail = {}
  for (const t of store.recentTasks) {
    if (t.status === 'error' && !lastFail[t.source_id]) lastFail[t.source_id] = t
  }
  for (const t of Object.values(lastFail)) {
    list.push({ level: 'warn', icon: app.icons.alert, title: `任务失败 · ${t.source_name || t.source_id}`,
      desc: `抓取 ${t.fetched} 条未产出，疑似页面结构变更`, on: () => go('/sources/' + t.source_id), sev: 3 })
  }
  return list.sort((a, b) => a.sev - b.sev).slice(0, 3).map(({ sev, ...r }) => r)
})

/* ── 区域5 快速创建（角色门控 + PRD 顺序） ── */
const quickCards = computed(() => [
  { icon: app.icons.plus, title: '新建采集源', desc: '配置抓取规则、调度策略与反爬设置，支持 5 种采集类型', on: () => ui.open('form'), show: store.canEdit },
  { icon: app.icons.link, title: '新增站点档案', desc: '登记公网站点资产，维护业务分类、标签与入口链接', on: () => ui.open('datasource'), show: dsStore.canWrite },
  { icon: app.icons.database, title: '创建采集数据集', desc: '新建采集源并运行，产出落库数据集，供 NL2SQL 查询', on: () => ui.open('form'), show: store.canEdit },
  { icon: app.icons.download, title: '批量导入配置', desc: '通过 Excel / JSON 批量导入站点档案与入口链接', on: () => ui.open('ds-import'), show: dsStore.canWrite },
].filter(c => c.show))

/* ── 刷新：60s 静默轮询 + 手动刷新（busy+禁用） ──
   成功/失败/产出/落库表/快照均来自 /crawl/usage 单次聚合，不再每次全量拉 runs(200) 与 recentTasks(500)；
   时间线 + 失败告警样本用 recentTasks(50)，源/配额/站点档案随轮询刷新。 */
const refreshing = ref(false)
async function refresh(silent = false) {
  const jobs = silent
    ? [
        store.loadSources(true), store.loadRecentTasks(true), store.loadQuota(true),
        store.loadUsage(1, 50, true), dsStore.loadDataSources(),
      ]
    : [
        store.loadSources(), store.loadRecentTasks(), store.loadQuota(),
        store.loadUsage(1, 50), dsStore.loadDataSources(),
      ]
  if (silent) {
    await Promise.allSettled(jobs)
  } else {
    refreshing.value = true
    try { await Promise.allSettled(jobs) }
    finally { refreshing.value = false }
  }
}
function manualRefresh() { refresh(false) }

let timer = null
function startPoll() {
  stopPoll()
  timer = setInterval(() => refresh(true), 60000)
}
function stopPoll() { if (timer) { clearInterval(timer); timer = null } }

onMounted(() => {
  store.loadRecentTasks()
  startPoll()
})
onBeforeUnmount(stopPoll)
</script>
