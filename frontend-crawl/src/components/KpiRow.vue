<template>
  <div class="kpi-grid">
    <div v-for="c in cards" :key="c.lbl" class="kpi-card" :class="{ clickable: !!c.to }"
         :title="c.to ? c.sub + '（点击前往）' : c.sub" @click="c.to && $emit('go', c.to)">
      <span class="kpi-icon" :class="c.cls" v-html="c.icon"></span>
      <div class="kpi-val">{{ c.val }}</div>
      <div class="kpi-lbl">{{ c.lbl }}</div>
      <div class="kpi-sub">{{ c.sub }}</div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'

const app = useAppStore()
const store = useSourceStore()

function fmtFresh(m) {
  if (m === null || m === undefined) return '—'
  if (m < 1) return '刚刚'
  if (m < 60) return m + ' 分钟前'
  if (m < 1440) return Math.floor(m / 60) + ' 小时前'
  return Math.floor(m / 1440) + ' 天前'
}

defineEmits(['go'])

const cards = computed(() => [
  { icon: app.icons.database, cls: 'kpi-accent', val: String(store.kpis.total), lbl: '采集源总数', sub: '含全部状态', to: '/sources' },
  { icon: app.icons.clock, cls: 'kpi-warning', val: String(store.kpis.pendingCount), lbl: '待审批', sub: '审批管理', to: '/approval' },
  { icon: app.icons.check, cls: 'kpi-success', val: String(store.kpis.enabled), lbl: '已启用', sub: '可执行抓取', to: '/sources' },
  { icon: app.icons.download, cls: 'kpi-info', val: String(store.kpis.items), lbl: '累计产出', sub: '入库记录数', to: '/tasks' },
  { icon: app.icons.zap, cls: 'kpi-success', val: store.kpis.rate === null ? '—' : store.kpis.rate + '%', lbl: '抓取成功率', sub: '成功 / 全部请求', to: '/tasks' },
  { icon: app.icons.refresh, cls: 'kpi-slate', val: fmtFresh(store.kpis.freshness), lbl: '数据新鲜度', sub: '平均最近成功抓取', to: '/tasks' },
])
</script>
