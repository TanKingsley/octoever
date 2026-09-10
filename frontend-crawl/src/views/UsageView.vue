<template>
  <div>
    <!-- ① KPI 五卡：任务 / 抓取 / 产出 / 快照 / 存储（复用 KpiRow，auto-fit 网格无空位） -->
    <KpiRow :cards="kpiCards" />

    <!-- ①.5 配额 / 磁盘预警（#9）：每日配额已用 % + 分区磁盘使用率，越过预警阈值变色提示 -->
    <section class="sec" v-if="quotaEnabled || diskOk || diskError">
      <div class="sec-head">
        <h3>配额 / 磁盘预警</h3>
        <span class="hint">越过阈值（配额 {{ quotaWarnPct }}% / 磁盘 {{ diskWarnPct }}%）超管会收到平台巡检告警</span>
      </div>
      <div class="card">
        <div class="patrol-grid">
          <div class="patrol-cell" v-if="quotaEnabled">
            <div class="patrol-head">
              <b>每日抓取配额</b>
              <span class="mono" :class="pctCls(quotaPct, quotaWarnPct)">
                {{ store.quota.used_today }} / {{ store.quota.daily_pages }} 页 · {{ quotaPct }}%
              </span>
            </div>
            <div class="usage-bar big" :class="'bar-' + pctLevel(quotaPct, quotaWarnPct)">
              <i :style="{ width: quotaPct + '%' }"></i>
            </div>
            <div class="patrol-note" :class="'note-' + pctLevel(quotaPct, quotaWarnPct)">{{ quotaNote }}</div>
          </div>
          <div class="patrol-cell" v-if="diskOk || diskError">
            <template v-if="diskError">
              <div class="patrol-head">
                <b>磁盘使用率</b>
                <span class="mono err">{{ diskError }}</span>
              </div>
              <div class="patrol-note note-err">磁盘读取失败，无法展示使用率（抓取不受影响）</div>
            </template>
            <template v-else>
              <div class="patrol-head">
                <b>磁盘使用率</b>
                <span class="mono" :class="pctCls(diskPct, diskWarnPct)">{{ diskPct }}%</span>
              </div>
              <div class="usage-bar big" :class="'bar-' + pctLevel(diskPct, diskWarnPct)">
                <i :style="{ width: diskPct + '%' }"></i>
              </div>
              <div class="patrol-note" :class="'note-' + pctLevel(diskPct, diskWarnPct)">
                {{ diskNote }}（{{ fmtBytes(disk.used) }} / {{ fmtBytes(disk.total) }}）
              </div>
            </template>
          </div>
        </div>
      </div>
    </section>

    <!-- ② 近 14 天抓取 / 产出 双柱图 -->
    <section class="sec">
      <div class="sec-head">
        <h3>近 14 天抓取 / 产出 <span class="count">{{ days.length }} 天</span></h3>
        <div class="spacer"></div>
        <div class="legend">
          <span class="lg"><i class="swatch fetched"></i> 抓取页</span>
          <span class="lg"><i class="swatch produced"></i> 产出条</span>
        </div>
      </div>
      <div class="card">
        <div class="bar-chart" v-if="days.length">
          <div v-for="d in days" :key="d.date" class="bar-col" :title="dayTip(d)">
            <div class="bars">
              <div class="bar fetched" :class="{ empty: d.fetched === 0 }" :style="{ height: pct(d.fetched) + '%' }"></div>
              <div class="bar produced" :class="{ empty: d.produced === 0 }" :style="{ height: pct(d.produced) + '%' }"></div>
            </div>
            <div class="bar-label">{{ d.date.slice(5) }}</div>
            <div class="bar-num">
              <span v-if="d.fetched" class="n-fetched">{{ d.fetched }}</span>
              <template v-if="d.produced"><span class="sep">/</span><span class="n-produced">{{ d.produced }}</span></template>
            </div>
          </div>
        </div>
        <div v-else class="empty-state mini" style="padding:40px 0">
          <div class="icon" v-html="app.icons.download"></div>
          <p>还没有抓取任务 —— 有任务后这里会出现每日趋势。</p>
        </div>
      </div>
    </section>

    <!-- ③ 按源资源排行 -->
    <section class="sec">
      <div class="sec-head">
        <h3>按采集源资源排行 <span class="count">{{ bySourceTotal }} 源</span></h3>
      </div>
      <div class="card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>采集源</th>
                <th>运行次数</th>
                <th>抓取页</th>
                <th>产出条</th>
                <th style="width:28%">抓取占比 <span class="hint-inline">占累计总量</span></th>
                <th>最近运行</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in sources" :key="s.source_id" class="row-link" @click="go('/sources/' + s.source_id)">
                <td>
                  <div class="src-name">
                    <span class="nm" :title="s.source_name">{{ s.source_name }}</span>
                    <span class="mono muted" style="font-size:10.5px">{{ s.source_id }}</span>
                  </div>
                </td>
                <td class="mono-num">{{ s.runs }}</td>
                <td class="mono-num">{{ s.fetched }}</td>
                <td class="mono-num">{{ s.produced }}</td>
                <td>
                  <div class="share-cell" :title="`${s.fetched} / ${totalFetched} 页 · 占累计抓取 ${pctText(s.fetched)}`">
                    <div class="usage-bar grow">
                      <i :style="{ width: barPct(s.fetched) + '%' }"></i>
                    </div>
                    <span class="share-pct">{{ pctText(s.fetched) }}</span>
                  </div>
                </td>
                <td class="muted">{{ fmtTime(s.last_run_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="!sources.length" class="empty-state mini" style="padding:30px 0">
          <p>暂无任务记录 —— 有抓取任务后这里按源展示资源消耗。</p>
        </div>
        <div v-if="bySourceTotal > sources.length" class="rank-more">
          <button class="btn btn-ghost btn-sm" @click="toggleUsageAll">
            {{ usageShowAll ? '只显示前 50' : `查看全部 ${bySourceTotal} 源` }}
          </button>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { go } from '../router.js'
import KpiRow from '../components/KpiRow.vue'

const app = useAppStore()
const store = useSourceStore()

const days = computed(() => store.usage?.daily || [])
const sources = computed(() => store.usage?.by_source || [])
const bySourceTotal = computed(() => Number(store.usage?.by_source_total) || sources.value.length)
/* D3：大盘按源排行分页 —— 默认取前 50，超限时「查看全部」按钮拉满（后端钳到 1000） */
const usagePageSize = ref(50)
const usageShowAll = computed(() => usagePageSize.value >= 1000)
async function toggleUsageAll() {
  usagePageSize.value = usageShowAll.value ? 50 : 1000
  await store.loadUsage(1, usagePageSize.value)
}

/* ── 配额 / 磁盘预警（#9）：进度条百分比 + 阈值变色，口径与后端巡检告警一致 ── */
const patrol = computed(() => store.usage?.patrol || {})
const quotaEnabled = computed(() => !!(store.quota && store.quota.enabled && Number(store.quota.daily_pages) > 0))
const quotaPct = computed(() => {
  if (!quotaEnabled.value) return 0
  return Math.min(100, Math.round((Number(store.quota.used_today) / Number(store.quota.daily_pages)) * 100))
})
const quotaWarnPct = computed(() => Number(patrol.value.quota_warn_pct) || 80)
const disk = computed(() => patrol.value.disk || {})
const diskOk = computed(() => !!(disk.value && Number(disk.value.total) > 0))
/* G2.4 磁盘读取失败时透出错误：disk.error 存在即不隐藏整格（此前 total=0 直接被 v-if 吞掉） */
const diskError = computed(() => (disk.value && disk.value.error) ? String(disk.value.error) : '')
const diskPct = computed(() => diskOk.value ? Math.min(100, Math.round(Number(disk.value.pct) || 0)) : 0)
const diskWarnPct = computed(() => Number(patrol.value.disk_warn_pct) || 85)
const quotaNote = computed(() => {
  if (quotaPct.value >= 100) return '今日配额已用尽 —— 定时调度与手动抓取将被拒绝'
  if (quotaPct.value >= quotaWarnPct.value) return `已越过 ${quotaWarnPct.value}% 预警线，超管将收到平台巡检告警`
  return `正常，今日剩余 ${store.quota.remaining ?? 0} 页`
})
const diskNote = computed(() => {
  if (diskPct.value >= 100) return '磁盘已满 —— 抓取落库可能失败'
  if (diskPct.value >= diskWarnPct.value) return `已越过 ${diskWarnPct.value}% 预警线，超管将收到平台巡检告警`
  return '磁盘空间充足'
})
function pctLevel(v, warn) { return v >= 100 ? 'err' : v >= warn ? 'warn' : 'ok' }
function pctCls(v, warn) { return 'pct-' + pctLevel(v, warn) }

const maxFetched = computed(() => Math.max(1, ...days.value.map(d => Number(d.fetched) || 0)))
function pct(v) { return Math.max(0, Math.min(100, ((Number(v) || 0) / maxFetched.value) * 100)) }
/* A：按源「抓取占比」= 占累计总量真实百分比（totals.fetched 全量口径，不受本页分页影响） */
const totalFetched = computed(() => Number(store.usage?.totals?.fetched) || 0)
function pctText(v) {
  const denom = totalFetched.value || 0
  if (!denom) return '0%'
  return (((Number(v) || 0) / denom) * 100).toFixed(1).replace(/\.0$/, '') + '%'
}
function barPct(v) {
  const denom = totalFetched.value || 0
  if (!denom) return 0
  return Math.max(1.2, Math.min(100, ((Number(v) || 0) / denom) * 100))  // 保底 1.2% 让极小份额有条可见
}
/* 柱图 hover 提示：带 成功/部分/空采/失败/终止/暂停 六态（daily 已按天聚合，running 不在内）。
   六态之和 == runs（后端 usage.py 同一不变式），故 done 非零时明细必然对得上总次数。 */
function dayTip(d) {
  const done = (Number(d.success) || 0) + (Number(d.partial) || 0) + (Number(d.empty) || 0)
             + (Number(d.error) || 0) + (Number(d.cancelled) || 0) + (Number(d.paused) || 0)
  const lines = [`${d.date}`, `抓取 ${d.fetched} · 产出 ${d.produced} · 运行 ${d.runs} 次`]
  if (done) {
    let detail = `成功 ${d.success || 0}`
    // 部分采集/未采集到「有则显」：不占常用提示长度
    if (Number(d.partial)) detail += ` · 部分 ${d.partial}`
    if (Number(d.empty)) detail += ` · 空采 ${d.empty}`
    detail += ` · 失败 ${d.error || 0} · 终止 ${d.cancelled || 0}`
    if (Number(d.paused)) detail += ` · 暂停 ${d.paused}`
    lines.push(detail)
  }
  return lines.join('\n')
}

function fmtBytes(b) {
  const n = Number(b) || 0
  if (n < 1024) return n + ' B'
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB'
  if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB'
  return (n / 1073741824).toFixed(2) + ' GB'
}

function fmtTime(s) {
  if (!s) return '—'
  const d = new Date(String(s).replace(' ', 'T'))
  if (isNaN(d)) return '—'
  const diff = Date.now() - d.getTime()
  if (diff < 60000) return '刚刚'
  if (diff < 3600000) return Math.floor(diff / 60000) + ' 分钟前'
  if (diff < 86400000) return Math.floor(diff / 3600000) + ' 小时前'
  return String(s).slice(0, 10)
}

const kpiCards = computed(() => {
  const t = store.usage?.totals || {}
  return [
    { icon: app.icons.history, cls: 'kpi-slate', val: String(t.runs ?? 0), lbl: '执行轮次', sub: '手动抓取 + 定时轮次（occurrences）', tip: '口径：非持续 crawl_runs 行（manual + 历史 legacy）∪ crawl_run_rounds 账本；持续父行是累计行不重复计' },
    { icon: app.icons.download, cls: 'kpi-info', val: String(t.fetched ?? 0), lbl: '累计抓取', sub: '抓取页面次数', tip: '口径：crawl_runs.fetched 之和（含列表页与详情页）' },
    { icon: app.icons.check, cls: 'kpi-success', val: String(t.produced ?? 0), lbl: '累计产出', sub: '去重后条目数', tip: '口径：crawl_runs.produced 之和（引擎去重后产出）' },
    { icon: app.icons.metrics, cls: 'kpi-accent', val: String(t.snapshots ?? 0), lbl: '版本快照', sub: '历史快照个数' },
    { icon: app.icons.database, cls: 'kpi-warning', val: fmtBytes(t.raw_bytes ?? 0), lbl: '原始 HTML 占用', sub: 'data/crawl_raw 磁盘', tip: '口径：本空间 crawl_raw 目录下原始 HTML 文件字节数之和' },
  ]
})
</script>
