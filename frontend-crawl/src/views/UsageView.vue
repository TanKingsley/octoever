<template>
  <div>
    <!-- ① KPI 五卡：任务 / 抓取 / 产出 / 快照 / 存储 -->
    <div class="kpi-grid">
      <div v-for="c in kpiCards" :key="c.lbl" class="kpi-card" :title="c.tip">
        <span class="kpi-icon" :class="c.cls" v-html="c.icon"></span>
        <div class="kpi-val">{{ c.val }}</div>
        <div class="kpi-lbl">{{ c.lbl }}</div>
        <div class="kpi-sub">{{ c.sub }}</div>
      </div>
    </div>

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
      <div class="card" style="margin-bottom:0">
        <div class="bar-chart" v-if="days.length">
          <div v-for="d in days" :key="d.date" class="bar-col"
               :title="`${d.date}\n抓取 ${d.fetched} · 产出 ${d.produced} · 运行 ${d.runs} 次`">
            <div class="bars">
              <div class="bar fetched" :class="{ empty: d.fetched === 0 }" :style="{ height: pct(d.fetched) + '%' }"></div>
              <div class="bar produced" :class="{ empty: d.produced === 0 }" :style="{ height: pct(d.produced) + '%' }"></div>
            </div>
            <div class="bar-label">{{ d.date.slice(5) }}</div>
            <div class="bar-num" v-if="d.fetched">{{ d.fetched }}</div>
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
        <h3>按采集源资源排行 <span class="count">{{ sources.length }} 源</span></h3>
      </div>
      <div class="card" style="margin-bottom:0">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>采集源</th>
                <th>运行次数</th>
                <th>抓取页</th>
                <th>产出条</th>
                <th style="width:26%">抓取占比</th>
                <th>最近运行</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in sources" :key="s.source_id" @click="go('/sources/' + s.source_id)" style="cursor:pointer">
                <td>
                  <div class="src-name">
                    <span class="nm" :title="s.source_name">{{ s.source_name }}</span>
                    <span class="mono muted" style="font-size:10.5px">{{ s.source_id }}</span>
                  </div>
                </td>
                <td>{{ s.runs }}</td>
                <td>{{ s.fetched }}</td>
                <td>{{ s.produced }}</td>
                <td>
                  <div class="usage-bar" :title="`${s.fetched} / ${maxSourceFetched} 页`">
                    <i :style="{ width: sharePct(s.fetched) + '%' }"></i>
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
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { go } from '../router.js'

const app = useAppStore()
const store = useSourceStore()

const days = computed(() => store.usage?.daily || [])
const sources = computed(() => store.usage?.by_source || [])

const maxFetched = computed(() => Math.max(1, ...days.value.map(d => Number(d.fetched) || 0)))
function pct(v) { return Math.max(0, Math.min(100, ((Number(v) || 0) / maxFetched.value) * 100)) }
const maxSourceFetched = computed(() => Math.max(1, ...sources.value.map(s => Number(s.fetched) || 0)))
function sharePct(v) { return Math.max(0, Math.min(100, ((Number(v) || 0) / maxSourceFetched.value) * 100)) }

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
    { icon: app.icons.history, cls: 'kpi-slate', val: String(t.runs ?? 0), lbl: '任务数', sub: '抓取任务累计（crawl_runs）' },
    { icon: app.icons.download, cls: 'kpi-info', val: String(t.fetched ?? 0), lbl: '累计抓取', sub: '抓取页面次数', tip: '口径：crawl_runs.fetched 之和（含列表页与详情页）' },
    { icon: app.icons.check, cls: 'kpi-success', val: String(t.produced ?? 0), lbl: '累计产出', sub: '去重后条目数', tip: '口径：crawl_runs.produced 之和（引擎去重后产出）' },
    { icon: app.icons.metrics, cls: 'kpi-accent', val: String(t.snapshots ?? 0), lbl: '版本快照', sub: '历史快照个数' },
    { icon: app.icons.database, cls: 'kpi-warning', val: fmtBytes(t.raw_bytes ?? 0), lbl: '原始 HTML 占用', sub: 'data/crawl_raw 磁盘', tip: '口径：本空间 crawl_raw 目录下原始 HTML 文件字节数之和' },
  ]
})
</script>
