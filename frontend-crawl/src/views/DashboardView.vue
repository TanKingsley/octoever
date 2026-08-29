<template>
  <div>
    <!-- ① KPI 一排 -->
    <KpiRow @go="go" />

    <!-- ①½ 配额：后端计数/拦截已接入（CRAWL_QUOTA_DAILY_PAGES），未启用时保持轻量提示 -->
    <div v-if="!store.quota.enabled" class="quota-hint">
      <span v-html="app.icons.zap"></span> 配额：未启用 · 每日抓取量无限（默认）。设置 <code>CRAWL_QUOTA_DAILY_PAGES</code> 启用租户级每日配额。
    </div>
    <div v-else class="quota-hint" :class="{ 'quota-exhausted': store.quota.remaining <= 0 }">
      <span v-html="app.icons.zap"></span>
      每日配额：<b>{{ store.quota.used_today }}</b> / {{ store.quota.daily_pages }} 页
      <span class="quota-bar"><i :style="{ width: quotaPct + '%' }"></i></span>
      <template v-if="store.quota.remaining <= 0">今日配额已用尽 —— 新抓取将被拒绝（429），明日 0:00 重置</template>
      <template v-else>剩余 {{ store.quota.remaining }} 页</template>
    </div>

    <!-- ① 闭环联动（爬虫→抽取引擎）：超管可运行时切换，持久化 meta 库，重启不丢 -->
    <div class="quota-hint link-bar" :class="{ 'link-on': store.crawlConfig.extraction_link }">
      <span v-html="app.icons.link"></span>
      闭环联动：
      <b>{{ store.crawlConfig.extraction_link ? '已开启' : '已关闭' }}</b>
      <span class="link-desc">
        {{ store.crawlConfig.extraction_link
          ? '落库表自动注册数据源 + 入 schema，NL2SQL 可立即查询'
          : '仅落库到目标库，不自动注册数据源（爬虫板块独立运行）' }}
      </span>
      <label v-if="store.isSuper" class="toggle link-toggle"
             :title="store.crawlConfig.extraction_link ? '切换为关闭（独立模式）' : '切换为开启（接入闭环）'">
        <input type="checkbox" :checked="!!store.crawlConfig.extraction_link"
               @change="store.setExtractionLink($event.target.checked)" />
        <span class="slider"></span>
      </label>
    </div>

    <!-- ② 管线 -->
    <PipelineStrip />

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
          @runs="e => $emit('runs', e)" @edit="e => $emit('edit', e)" @remove="onRemove"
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
    <VersionTable @snapshot="v => $emit('snapshot', v)" @config="v => $emit('config', v)" />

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

defineEmits(['new', 'edit', 'check', 'reject', 'snapshot', 'runs'])
const app = useAppStore()
const store = useSourceStore()

const q = ref('')
const st = ref('')
const ty = ref('')
const quotaPct = computed(() => {
  const cap = Number(store.quota.daily_pages) || 0
  if (!cap) return 0
  return Math.min(100, Math.round((Number(store.quota.used_today) || 0) / cap * 100))
})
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
