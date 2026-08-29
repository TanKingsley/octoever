<template>
  <section class="sec">
    <div class="sec-head">
      <h3>运行指标 <span class="count">{{ rows.length }}</span></h3>
      <span class="hint">Prometheus crawl_* 系列（进程级累计值）</span>
      <div class="spacer"></div>
      <button class="btn btn-ghost btn-sm" @click="store.loadMetrics()"><span v-html="app.icons.refresh"></span> 刷新</button>
    </div>

    <div class="card" style="margin-bottom:0">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>采集源</th><th>状态</th><th>成功</th><th>4xx</th><th>5xx</th><th>错误</th>
              <th>成功率</th><th>去重跳过</th><th>解析失败</th><th>产出</th><th>最近成功</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in rows" :key="r.source.id">
              <td style="font-weight:600">{{ r.source.name }}</td>
              <td><span class="tag" :style="pill(r.source.status)" style="padding:2px 8px">{{ STATUS_LABEL[r.source.status] }}</span></td>
              <td style="font-variant-numeric:tabular-nums">{{ r.m.ok || 0 }}</td>
              <td style="font-variant-numeric:tabular-nums;color:var(--c-warning)">{{ r.m.e4xx || 0 }}</td>
              <td style="font-variant-numeric:tabular-nums;color:var(--c-danger)">{{ r.m.e5xx || 0 }}</td>
              <td style="font-variant-numeric:tabular-nums;color:var(--c-text-muted)">{{ r.m.err || 0 }}</td>
              <td><b :style="{color: (r.m.rate === null || r.m.rate >= 90) ? 'var(--c-success)' : 'var(--c-danger)'}">{{ r.m.rate === null ? '—' : r.m.rate + '%' }}</b></td>
              <td style="font-variant-numeric:tabular-nums">{{ r.m.dedup || 0 }}</td>
              <td style="font-variant-numeric:tabular-nums;color:var(--c-text-muted)">{{ r.m.parse_fail || 0 }}</td>
              <td style="font-variant-numeric:tabular-nums">{{ r.m.items || 0 }}</td>
              <td style="color:var(--c-text-secondary)">{{ fmtFresh(r.m.freshness) }}</td>
            </tr>
            <tr v-if="!rows.length">
              <td colspan="11" class="empty-state" style="padding:40px">暂无运行指标 —— 采集一次后在此查看成功率 / 产出 / 去重</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL } from '../stores/sources.js'

const app = useAppStore()
const store = useSourceStore()

const rows = computed(() =>
  store.sources.map(s => ({ source: s, m: store.metricsBySource[s.id] || {} }))
)

function pill(st) {
  const map = {
    draft: { background: 'var(--c-surface-alt)', color: 'var(--c-text-muted)' },
    auto_check: { background: 'var(--c-info-light)', color: 'var(--c-info)' },
    pending_approval: { background: 'var(--c-warning-light)', color: '#d97706' },
    approved: { background: 'var(--c-success-light)', color: 'var(--c-success)' },
    rejected: { background: 'var(--c-danger-light)', color: 'var(--c-danger)' },
  }
  return map[st] || map.draft
}
function fmtFresh(mi) {
  if (mi === null || mi === undefined) return '—'
  if (mi < 1) return '刚刚'
  if (mi < 60) return mi + ' 分钟前'
  if (mi < 1440) return Math.floor(mi / 60) + ' 小时前'
  return Math.floor(mi / 1440) + ' 天前'
}
</script>
