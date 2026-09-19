<template>
  <!-- 告警历史屏（爬虫副本）。
       ⚠️ 这是**有意**的第二份实现 —— 用户明确选了「各前端抄一份」而不是共享源码/iframe，
       因为两个模块的告警规则不是同一套（见 utils/alertHistory.js 顶部）。改这里**不要**
       顺手去改 frontend-extraction 那份，反之亦然：它们是两个会各自演化的产品面。
       与 frontend-alerts 原版的差别只有三处，都是「爬虫侧没有那个概念」：
         ① 没有「规则」筛选条（那个 chip 是规则屏点行带过来的，爬虫这份没有规则屏）；
         ② 没有「新建规则」/ 订阅星标（爬虫的告警规则在**采集源表单**里）；
         ③ 文案改成采集源口径。 -->
  <div>
    <div style="font-weight:600;font-size:13px;padding:12px 20px;border:1px solid var(--c-border);border-bottom:none;border-radius:10px 10px 0 0;display:flex;align-items:center;gap:8px;flex-wrap:wrap;background:var(--c-surface);flex-shrink:0;">告警历史<span style="flex:1;"></span>
      <select v-model="histTimeFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="30d">近30天</option><option value="7d">近7天</option><option value="today">今日</option><option value="yesterday">昨日</option><option value="">全部时间</option></select>
      <select v-model="histStatusFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:80px;"><option value="">全部状态</option><option value="success">成功</option><option value="failed">失败</option><option value="skipped">跳过</option></select>
      <select v-model="histChannelFilter" style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:90px;"><option value="">全部渠道</option><option v-for="ch in channels" :key="ch.type" :value="ch.type">{{ch.name}}</option></select>
      <input v-model="histSearch" placeholder="搜索..." style="padding:4px 8px;font-size:11px;border:1px solid var(--c-border);border-radius:4px;width:120px;">
      <button class="btn btn-xs" @click="exportCsv" style="height:24px;font-size:10px;border-color:var(--c-accent);color:var(--c-accent);"><span v-html="app.icons.exportFile" style="display:inline-flex;margin-right:2px;color:var(--c-accent);"></span>导出</button>
    </div>
    <div class="card fill" style="border-radius:0 0 10px 10px;border-top:none;margin-bottom:0;">
      <div class="col-scroll" v-if="filtered.length>0">
        <div v-for="h in filtered" :key="h.id" class="timeline-entry" :class="{failed:h.status==='failed'}">
          <span class="tl-time">{{(h.triggered_at||h.created_at||'').slice(5,16)}}</span>
          <span class="tl-chan">{{h.channel||'—'}}</span>
          <span class="tl-status"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;" :style="{background:histStatusColor(h.status)}"></span></span>
          <span class="tl-name" :title="h.rule_name">{{h.rule_name||'—'}}</span>
          <span class="tl-msg" :title="h.message">{{h.message||'—'}}</span>
          <span class="tl-actions"><button class="btn btn-xs btn-icon hover-blue" @click="detail=h" title="详情" v-html="app.icons.edit"></button><button v-if="h.status==='failed'" class="btn btn-xs btn-icon hover-green" @click="resend(h)" title="重发" v-html="app.icons.refresh"></button></span>
        </div>
      </div>
      <div v-if="filtered.length===0&&dirty" class="empty-fill"><span v-html="app.icons.search" style="width:28px;height:28px;display:inline-flex;opacity:.3;margin-bottom:8px;"></span><div style="font-size:12px;">暂无匹配条件的告警历史</div><div style="font-size:10px;margin-top:4px;"><a href="javascript:void(0)" @click="clearFilters">重置筛选</a></div></div>
      <div v-else-if="filtered.length===0" class="empty-fill"><span v-html="app.icons.history" style="width:28px;height:28px;display:inline-flex;opacity:.3;margin-bottom:8px;"></span><div style="font-size:12px;">暂无告警推送历史记录</div></div>
    </div>

    <!-- 告警详情弹窗 -->
    <div class="modal-overlay" v-if="detail" @click.self="detail=null"><div class="modal-box" style="max-width:520px;">
      <div class="modal-header"><h3>告警详情</h3><button class="btn btn-ghost btn-sm" @click="detail=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div>
      <div class="modal-body" style="font-size:13px;line-height:1.8;">
        <div style="display:flex;gap:8px;margin-bottom:8px;"><span style="color:var(--c-text-muted);min-width:60px;">规则</span><span style="font-weight:500;">{{detail.rule_name||'—'}}</span></div>
        <div style="display:flex;gap:8px;margin-bottom:8px;"><span style="color:var(--c-text-muted);min-width:60px;">时间</span><span>{{(detail.triggered_at||detail.created_at||'').slice(0,19)}}</span></div>
        <div style="display:flex;gap:8px;margin-bottom:8px;"><span style="color:var(--c-text-muted);min-width:60px;">渠道</span><span>{{detail.channel||'—'}}</span></div>
        <div style="display:flex;gap:8px;margin-bottom:8px;"><span style="color:var(--c-text-muted);min-width:60px;">状态</span><span :style="{color:histStatusColor(detail.status),fontWeight:600}">{{histStatusText(detail.status)}}</span></div>
        <div style="margin-top:12px;"><div style="color:var(--c-text-muted);font-size:11px;margin-bottom:4px;">告警内容</div><div style="padding:10px;background:var(--c-surface-alt);border-radius:6px;font-size:12px;line-height:1.6;white-space:pre-wrap;word-break:break-all;">{{detail.message||'—'}}</div></div>
        <div v-if="detail.error" style="margin-top:12px;"><div style="color:var(--c-text-muted);font-size:11px;margin-bottom:4px;">失败原因</div><div style="padding:10px;background:var(--c-surface-alt);border-radius:6px;font-size:12px;line-height:1.6;white-space:pre-wrap;word-break:break-all;color:#dc2626;">{{detail.error}}</div></div>
      </div>
    </div></div>
  </div>
</template>

<script setup>
/* 历史屏与总览屏**各拉各的**（总览读 /alerts/targets，历史读 /alerts/history）——
   不在外壳里合拉一次：两屏看到的是完全不同的表，合拉只会让切屏时多一次无用请求，
   且失败面互相污染。切屏是 v-if 重建，所以每次进去都是一次新鲜拉取。 */
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { alertHistoryCsv, csvFilename, histStatusText, histStatusColor, resendPath } from '../utils/alertHistory.js'

const app = useAppStore()

const history = ref([])
const channels = ref([])
const detail = ref(null)
const histSearch = ref('')
const histStatusFilter = ref('')
const histChannelFilter = ref('')
const histTimeFilter = ref('30d')

/* 「用户动过筛选」= 空状态该说「无匹配」还是「一条都没有」。默认值不算动过。 */
const dirty = computed(() => !!(histSearch.value || histStatusFilter.value
  || histChannelFilter.value || histTimeFilter.value !== '30d'))

const filtered = computed(() => {
  let hs = history.value
  if (histStatusFilter.value) hs = hs.filter(h => (h.status || '').toLowerCase() === histStatusFilter.value.toLowerCase())
  if (histChannelFilter.value) hs = hs.filter(h => (h.channel || '').indexOf(histChannelFilter.value) >= 0)
  if (histSearch.value) hs = hs.filter(h => (h.message || '').includes(histSearch.value) || (h.rule_name || '').includes(histSearch.value))
  if (histTimeFilter.value === 'today') { const t = new Date(); t.setHours(0, 0, 0, 0); hs = hs.filter(h => new Date(h.triggered_at || h.created_at) >= t) }
  else if (histTimeFilter.value === 'yesterday') { const d1 = new Date(); d1.setDate(d1.getDate() - 1); d1.setHours(0, 0, 0, 0); const d2 = new Date(); d2.setHours(0, 0, 0, 0); hs = hs.filter(h => { const d = new Date(h.triggered_at || h.created_at); return d >= d1 && d < d2 }) }
  else if (histTimeFilter.value === '7d') { const d7 = new Date(); d7.setDate(d7.getDate() - 7); hs = hs.filter(h => new Date(h.triggered_at || h.created_at) >= d7) }
  return hs
})

function clearFilters() {
  histSearch.value = ''; histStatusFilter.value = ''; histChannelFilter.value = ''
  histTimeFilter.value = '30d'
}

async function loadHistory() {
  try {
    const r = await app.api('/api/v1/alerts/history?days=30&limit=200')
    history.value = ((await r.json()).history || [])
  } catch (e) { /* 静默：拉不到就保持空表，屏内空状态自会说明 */ }
}
async function loadChannels() {
  // 只用来给渠道筛选下拉与详情里的渠道名——**不**在这里编辑任何渠道配置。
  try {
    const j = await (await app.api('/api/v1/alerts/channels')).json()
    channels.value = (j.channels || []).filter(c => c && c.type)
  } catch (e) { /* 静默：拿不到就少一个下拉，不影响历史本身 */ }
}

async function resend(h) {
  if (!h) return
  try {
    const r = await app.api(resendPath(h.id), { method: 'POST' })
    if (r.ok) { app.t('已重新推送', 'success'); loadHistory() } else app.t('推送失败', 'error')
  } catch (e) { app.t('推送失败', 'error') }
}

function exportCsv() {
  const blob = new Blob([alertHistoryCsv(history.value)], { type: 'text/csv;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = csvFilename()
  a.click()
}

onMounted(() => { loadHistory(); loadChannels() })
defineExpose({ loadHistory })
</script>
