<template>
  <div class="cockpit">
    <!-- 顶栏 -->
    <header class="cockpit-topbar">
      <a href="/" class="cockpit-brand">
        <span class="logo" v-html="app.icons.octopus"></span>
        <span style="display:flex;flex-direction:column;line-height:1.2;">
          <b>爬虫采集</b>
          <span class="sub">Crawler Cockpit</span>
        </span>
      </a>
      <nav class="topbar-nav">
        <a href="/"><span v-html="app.icons.dashboard" style="opacity:.8"></span> 工作台</a>
        <a href="/extraction"><span v-html="app.icons.zap" style="opacity:.8"></span> 智能提取</a>
        <a class="active"><span v-html="app.icons.octopus" style="opacity:.8"></span> 采集驾驶舱</a>
      </nav>
      <div class="topbar-actions">
        <button class="btn btn-sm" :title="dark ? '切换浅色模式' : '切换深色模式'" @click="toggleTheme">
          <span v-html="dark ? app.icons.sun : app.icons.moon"></span>
        </button>
        <button v-if="store.canEdit" class="btn btn-primary btn-sm" @click="openNew">
          <span v-html="app.icons.plus"></span> 新建采集源
        </button>
      </div>
    </header>

    <!-- 主区 -->
    <main class="cockpit-body">
      <KpiRow />
      <PipelineStrip />

      <ApprovalQueue v-if="store.isSuper" @view="openCheck" @reject="openReject" />

      <!-- 采集源卡片墙 -->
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
            @view="openCheck" @edit="openEdit" @remove="onRemove"
            @run="onRun" @toggle="onToggle" />
        </div>
        <div class="empty-state" v-else>
          <div class="icon" v-html="app.icons.octopus"></div>
          <h3>{{ store.sources.length ? '没有匹配的采集源' : '还没有采集源' }}</h3>
          <p>{{ store.sources.length ? '试试调整筛选条件，或直接新建一个采集源。' : '创建第一个采集源，让 OctoEver 开始为你的数据域巡航。' }}</p>
          <div class="quick-actions" v-if="store.canEdit">
            <button class="btn btn-primary" @click="openNew"><span v-html="app.icons.plus"></span> 新建采集源</button>
          </div>
        </div>
      </section>

      <VersionTable @snapshot="openSnapshot" />
      <MetricTable v-if="store.isSuper" />
    </main>

    <!-- 弹窗 -->
    <SourceFormModal v-if="modal==='form'" :source="editing" @close="modal=null" @saved="modal=null" />
    <CheckDetailModal v-if="modal==='check'" :source="modalSource" @close="modal=null" />
    <RejectModal v-if="modal==='reject'" :source="modalSource" @close="modal=null" @rejected="modal=null" />
    <SnapshotModal v-if="modal==='snapshot'" :version="snapshotVersion" @close="modal=null" />

    <!-- busy 条 + toast -->
    <div v-if="app.busy>0" style="position:fixed;top:0;left:0;right:0;z-index:150;height:2px;background:var(--c-accent);opacity:.85;"></div>
    <div class="toast-container">
      <div v-for="(t,i) in app.toasts" :key="i" :class="['toast','toast-'+t.ty]">{{ t.msg }}</div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue'
import { useAppStore } from './stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from './stores/sources.js'
import KpiRow from './components/KpiRow.vue'
import PipelineStrip from './components/PipelineStrip.vue'
import ApprovalQueue from './components/ApprovalQueue.vue'
import SourceCard from './components/SourceCard.vue'
import SourceFormModal from './components/SourceFormModal.vue'
import CheckDetailModal from './components/CheckDetailModal.vue'
import RejectModal from './components/RejectModal.vue'
import SnapshotModal from './components/SnapshotModal.vue'
import VersionTable from './components/VersionTable.vue'
import MetricTable from './components/MetricTable.vue'

const app = useAppStore()
const store = useSourceStore()

const dark = ref((localStorage.getItem('nl2sql-theme') || 'light') === 'dark')
function toggleTheme() {
  dark.value = !dark.value
  document.documentElement.setAttribute('data-theme', dark.value ? 'dark' : 'light')
  localStorage.setItem('nl2sql-theme', dark.value ? 'dark' : 'light')
}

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

/* ── 弹窗状态 ── */
const modal = ref(null)          // form | check | reject | snapshot
const editing = ref(null)
const modalSource = ref(null)
const snapshotVersion = ref(null)

function openNew() { editing.value = null; modal.value = 'form' }
function openEdit(src) { editing.value = src; modal.value = 'form' }
function openCheck(src) { modalSource.value = src; modal.value = 'check' }
function openSnapshot(v) { snapshotVersion.value = v; modal.value = 'snapshot' }

function openReject(src) { modalSource.value = src; modal.value = 'reject' }
async function onRemove(src) {
  if (!confirm(`确定删除采集源「${src.name}」？此操作不可恢复。`)) return
  await store.removeSource(src.id)
}
function onRun(src) { store.runSource(src.id) }
function onToggle(src) { store.toggleEnabled(src) }

/* 采集运行中 → 每 3s 轮询 run_state，结束后停止 */
let pollTimer = null
watch(() => store.sources.some(s => s.run_state && s.run_state.running), running => {
  clearInterval(pollTimer)
  if (running) pollTimer = setInterval(() => store.loadSources(), 3000)
})
onBeforeUnmount(() => clearInterval(pollTimer))

onMounted(() => { store.loadAll() })
</script>
