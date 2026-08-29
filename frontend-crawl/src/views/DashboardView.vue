<template>
  <div>
    <!-- ① KPI 一排 -->
    <KpiRow @go="go" />

    <!-- ② 管线高亮 -->
    <PipelineStrip />

    <!-- ②½ 配额占位（后端未接入，见 PRD ④） -->
    <section class="sec">
      <div class="card" style="padding:14px 18px;display:flex;align-items:center;gap:12px;margin-bottom:0">
        <span v-html="app.icons.zap" style="color:var(--c-warning)"></span>
        <div style="flex:1">
          <b>配额：未启用</b>
          <span class="muted" style="margin-left:10px">每日抓取量无限（默认）。租户级配额能力待后端接入后，在此展示今日用量与剩余。</span>
        </div>
        <span class="tag" style="background:var(--c-surface-alt);color:var(--c-text-muted)">占位</span>
      </div>
    </section>

    <!-- ③ 采集源卡片墙 -->
    <section class="sec">
      <div class="sec-head">
        <h3>采集源 <span class="count">{{ filtered.length }} / {{ store.sources.length }}</span></h3>
        <input class="search-input" v-model="q" placeholder="搜索名称 / 域名 / 种子 URL…" />
        <select class="mini-select" v-model="st" title="按状态筛选">
          <option value="">全部状态</option>
          <option v-for="(l,k) in STATUS_LABEL" :key="k" :value="k">{{ l }}</option>
        </select>
        <select class="mini-select" v-model="ty" title="按类型筛选">
          <option value="">全部类型</option>
          <option v-for="(l,k) in TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
        </select>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="store.loading" @click="store.loadAll()">
          <span v-if="store.loading" class="spinner"></span>
          <span v-else v-html="app.icons.refresh"></span>
          刷新
        </button>
      </div>

      <div class="source-wall" v-if="filtered.length">
        <SourceCard v-for="s in filtered" :key="s.id" :source="s"
          @view="e => $emit('check', e)" @edit="e => $emit('edit', e)" @remove="onRemove"
          @run="onRun" @toggle="onToggle" />
      </div>
      <div class="empty-state" v-else>
        <div class="icon" v-html="app.icons.octopus"></div>
        <h3>{{ store.sources.length ? '没有匹配的采集源' : '还没有采集源' }}</h3>
        <p>{{ store.sources.length ? '试试调整筛选条件，或直接新建一个采集源。' : '创建第一个采集源，让 OctoEver 开始为你的数据域巡航。' }}</p>
        <div class="quick-actions" v-if="store.canEdit">
          <button class="btn btn-primary" @click="$emit('new')"><span v-html="app.icons.plus"></span> 新建采集源</button>
        </div>
      </div>
    </section>

    <!-- ④ 最近版本快照 -->
    <VersionTable @snapshot="v => $emit('snapshot', v)" />

    <!-- ⑤ 运行指标（超管） -->
    <MetricTable v-if="store.isSuper" />
  </div>
</template>

<script setup>
import { ref, computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { go } from '../router.js'
import KpiRow from '../components/KpiRow.vue'
import PipelineStrip from '../components/PipelineStrip.vue'
import SourceCard from '../components/SourceCard.vue'
import VersionTable from '../components/VersionTable.vue'
import MetricTable from '../components/MetricTable.vue'

defineEmits(['new', 'edit', 'check', 'reject', 'snapshot'])
const app = useAppStore()
const store = useSourceStore()

const q = ref('')
const st = ref('')
const ty = ref('')
const filtered = computed(() => store.sources.filter(s => {
  if (st.value && s.status !== st.value) return false
  if (ty.value && s.type !== ty.value) return false
  if (!q.value) return true
  const t = q.value.toLowerCase()
  return (s.name || '').toLowerCase().includes(t)
    || (s.seeds || []).some(x => String(x).toLowerCase().includes(t))
    || (s.allowed_domains || []).some(x => String(x).toLowerCase().includes(t))
}))

async function onRemove(src) {
  if (!confirm(`确定删除采集源「${src.name}」？此操作不可恢复。`)) return
  await store.removeSource(src.id)
}
function onRun(src) { store.runSource(src.id) }
function onToggle(src) { store.toggleEnabled(src) }
</script>
