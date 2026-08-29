<template>
  <div class="source-card" :class="'sc-status-' + source.status">
    <div class="sc-head">
      <div class="sc-name">
        <span class="nm" :title="source.name">{{ source.name }}</span>
        <span class="tag" :style="pill" style="padding:2px 9px">{{ STATUS_LABEL[source.status] }}</span>
        <span class="field-tag">{{ TYPE_LABEL[source.type] || source.type }}</span>
      </div>
    </div>

    <div class="sc-meta">
      <span v-if="domains.length" :title="domains.join('，')"><span v-html="app.icons.link" style="opacity:.7"></span> <span class="dom">{{ domains[0] }}</span><template v-if="domains.length>1"> +{{ domains.length - 1 }}</template></span>
      <span><span v-html="app.icons.database" style="opacity:.7"></span> seeds × {{ (source.seeds || []).length }}</span>
      <span><span v-html="app.icons.clock" style="opacity:.7"></span> {{ (source.fetch && source.fetch.rate_per_min) || 0 }}/分</span>
      <span class="drift-badge" :class="driftCls" v-if="source.drift && source.drift.enabled">
        {{ driftTriggered ? '漂移告警' : '漂移监控' }}
      </span>
    </div>

    <div class="sc-stats">
      <div class="sc-stat"><b>{{ stat.rate }}</b><span>成功率</span></div>
      <div class="sc-stat"><b>{{ stat.items }}</b><span>产出</span></div>
      <div class="sc-stat"><b>{{ stat.fresh }}</b><span>新鲜度</span></div>
    </div>

    <div class="reject-line" v-if="source.status === 'rejected' && source.reject_reason"
         :title="source.reject_reason">
      <span v-html="app.icons.alert" style="opacity:.85"></span>
      <span class="reject-msg">拒绝原因：{{ source.reject_reason }}</span>
    </div>

    <div class="run-line" v-if="runState.running">
      <span class="spinner"></span>
      <span>抓取中… 已抓 {{ runState.fetched || 0 }} 条</span>
    </div>
    <div class="run-line" v-else-if="runState.error">
      <span class="run-err">{{ runState.error }}</span>
    </div>
    <div class="run-line" v-else-if="runState.finished_at">
      <span v-html="app.icons.check" style="opacity:.8"></span>
      <span>上次抓取 {{ runState.produced || 0 }} 条 · {{ String(runState.finished_at).slice(5, 16) }}</span>
    </div>

    <div class="sc-actions">
      <button class="btn btn-ghost btn-sm" title="该采集源的抓取运行记录（任务历史，按此源过滤）" @click="$emit('runs', source)">
        <span v-html="app.icons.history"></span> 运行记录
      </button>
      <button v-if="canEditSource" class="btn btn-ghost btn-sm" title="编辑采集源" @click="$emit('edit', source)">
        <span v-html="app.icons.edit"></span> 编辑
      </button>
      <button v-if="source.status === 'draft' && store.canEdit" class="btn btn-ghost btn-sm" title="提交审批（自动合规检查）" @click="submit">
        <span v-html="app.icons.check"></span> 提交审核
      </button>
      <button v-if="canEditSource" class="btn btn-ghost btn-sm hover-red" title="删除采集源" @click="$emit('remove', source)">
        <span v-html="app.icons.trash"></span>
      </button>
      <div class="spacer"></div>
      <label v-if="source.status === 'approved'" class="toggle" :class="{ disabled: !store.isSuper }"
             :title="store.isSuper ? (source.enabled ? '停用采集源' : '启用采集源') : '仅超管可启停'">
        <input type="checkbox" :checked="source.enabled" :disabled="!store.isSuper" @change="$emit('toggle', source)">
        <span class="slider"></span>
      </label>
      <button v-if="canRun" class="btn btn-primary btn-sm" @click="$emit('run', source)">
        <span v-html="app.icons.play"></span> 立即抓取
      </button>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'

const props = defineProps({ source: { type: Object, required: true } })
defineEmits(['runs', 'edit', 'remove', 'run', 'toggle'])

const app = useAppStore()
const store = useSourceStore()

const pill = computed(() => {
  const map = {
    draft: { background: 'var(--c-surface-alt)', color: 'var(--c-text-muted)' },
    auto_check: { background: 'var(--c-info-light)', color: 'var(--c-info)' },
    pending_approval: { background: 'var(--c-warning-light)', color: '#d97706' },
    approved: { background: 'var(--c-success-light)', color: 'var(--c-success)' },
    rejected: { background: 'var(--c-danger-light)', color: 'var(--c-danger)' },
  }
  return map[props.source.status] || map.draft
})

const domains = computed(() => props.source.allowed_domains || [])
const canEditSource = computed(() => store.canEdit && (props.source.status !== 'approved' || store.isSuper))
const canRun = computed(() => props.source.status === 'approved' && props.source.enabled && store.canEdit && !runState.value.running)
const driftTriggered = computed(() => props.source.drift_state && props.source.drift_state.triggered)
const driftCls = computed(() => driftTriggered.value ? 'drift-alert' : 'drift-ok')

const m = computed(() => store.metricsBySource[props.source.id] || {})
const stat = computed(() => {
  const mm = m.value
  return {
    rate: mm.rate === undefined || mm.rate === null ? '—' : mm.rate + '%',
    items: mm.items || 0,
    fresh: mm.freshness === undefined || mm.freshness === null ? '—' : fmtFresh(mm.freshness),
  }
})

function fmtFresh(mi) {
  if (mi < 1) return '刚刚'
  if (mi < 60) return mi + '分'
  if (mi < 1440) return Math.floor(mi / 60) + '时'
  return Math.floor(mi / 1440) + '天'
}

const runState = computed(() => props.source.run_state || {})
function submit() { store.submitSource(props.source.id) }
</script>
