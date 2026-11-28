<template>
  <div class="ck-view">
    <div class="ck-head">
      <div>
        <h2 class="page-title">研判驾驶舱</h2>
        <p class="page-intro">
          本空间最近 {{ days }} 天的研判运营面 —— 运行趋势、失败归因、耗时分位、领域包分布。
          <span class="tk-dim">数字只来自运行台账；结果图与行样本不落库。</span>
        </p>
      </div>
      <div class="ck-tools">
        <div class="ck-range">
          <button v-for="d in RANGES" :key="d" class="ck-chip"
                  :class="{ on: days === d }" :disabled="state === 'loading'"
                  @click="setDays(d)">{{ d }} 天</button>
        </div>
        <button class="tk-btn" :disabled="state === 'loading'" @click="load()">
          <span v-if="state === 'loading'" class="tk-spin" style="width:11px;height:11px"></span>
          <span v-else v-html="Icons.refresh"></span>
          {{ state === 'loading' ? '刷新中…' : '刷新' }}
        </button>
      </div>
    </div>

    <div v-if="err" class="tk-note err ck-note">{{ err }}</div>
    <!-- 🔴 台账关闭 ≠ 没跑过：历史行照常统计，但窗口内的数字不会再长。 -->
    <div v-if="data && !data.enabled" class="ck-note ck-mute">
      运行台账已关闭（平台配置）—— 右侧窗口内的数字不会再更新。
    </div>

    <div v-if="state === 'loading' && !data" class="ck-empty">
      <span class="tk-spin" style="width:13px;height:13px"></span>
      <span class="ck-mute">正在读取…</span>
    </div>

    <!-- 🆕 2026-11-27（客户侧可用性批）：两档空态改共用壳（加载档仍只有转圈，不给图标）。 -->
    <div v-else-if="!data" class="empty-fill">
      <div class="empty-ico" v-html="Icons.alert"></div>
      <div class="eh">暂时读不到驾驶舱数据</div>
      <div class="es">点上方的「刷新」再试一次；连续失败请检查后端日志。</div>
    </div>

    <!-- 🔴 窗口内 0 条 ≠ 失败 0 次：这是一种「没有样本」，⛔ 不画一排 0 的砖。 -->
    <div v-else-if="sample === 0" class="empty-fill">
      <div class="empty-ico" v-html="Icons.statistics"></div>
      <div class="eh">这个窗口内没有运行记录</div>
      <div class="es">换到更长的窗口，或先去「研判图谱」跑一次 —— 跑完回来看趋势与失败归因。</div>
      <div class="ck-empty-acts">
        <button class="tk-btn primary sm" @click="app.activeTab = 'graph'">去研判图谱</button>
        <button v-if="days < 90" class="tk-btn sm" @click="setDays(90)">看最近 90 天</button>
      </div>
    </div>

    <template v-else>
      <div class="ck-tiles">
        <div class="ck-tile">
          <span class="ck-tile-k">窗口内运行</span>
          <span class="ck-tile-n">{{ sample }}<span class="ck-tile-s">次</span></span>
          <span class="ck-tile-sub">最近 {{ days }} 天{{ truncated ? ' · 已截断' : '' }}</span>
        </div>
        <div class="ck-tile">
          <span class="ck-tile-k">失败运行</span>
          <span class="ck-tile-n">{{ data.summary.failed_runs }}<span class="ck-tile-s">次</span></span>
          <span class="ck-tile-sub">{{ failShareText }}</span>
        </div>
        <div class="ck-tile">
          <span class="ck-tile-k">有拦截 / 有空结果</span>
          <span class="ck-tile-n">
            {{ data.summary.denied_runs }}<span class="ck-tile-s">/ {{ data.summary.empty_runs }}</span>
          </span>
          <span class="ck-tile-sub">政策拦截不是失败（E4）</span>
        </div>
        <div class="ck-tile">
          <span class="ck-tile-k">耗时 p50 / p90</span>
          <span class="ck-tile-n">{{ p50Text }}<span class="ck-tile-s">/ {{ p90Text }}</span></span>
          <span class="ck-tile-sub">{{ elapsedSubText }}</span>
        </div>
      </div>

      <div class="ck-grid">
        <section class="ck-card">
          <div class="ck-card-hd">
            <span class="ck-card-t">运行趋势</span>
            <span class="ck-card-sub">每天运行次数；深色段 = 失败</span>
          </div>
          <div class="ck-trend">
            <div v-for="t in data.trend" :key="t.date" class="ck-col"
                 :title="trendTip(t)">
              <div class="ck-col-bar" :style="{ height: barH(t) }">
                <div v-if="t.failed" class="ck-col-fail" :style="{ height: failH(t) }"></div>
                <div class="ck-col-ok"></div>
              </div>
            </div>
          </div>
          <div class="ck-x">
            <span>{{ shortDate(data.trend[0]) }}</span>
            <span>{{ shortDate(data.trend[Math.floor(data.trend.length / 2)]) }}</span>
            <span>{{ shortDate(data.trend[data.trend.length - 1]) }}</span>
          </div>
          <div v-if="truncated" class="ck-foot">
            窗口内共 {{ data.window.total }} 次，只统计了前 {{ sample }} 次 —— 数字是部分样本。
          </div>
        </section>

        <section class="ck-card">
          <div class="ck-card-hd">
            <span class="ck-card-t">失败归因</span>
            <span class="ck-card-sub">按主因计（E4 单主因，一次运行只算一档）</span>
          </div>
          <div v-if="!causeRows.length" class="ck-mute">
            窗口内没有可归因的失败 —— 空结果与政策拦截都不算失败。
          </div>
          <div v-for="c in causeRows" :key="c.key" class="ck-cause">
            <span class="ck-cause-k">{{ causeLabel(c.key) }}</span>
            <span class="ck-cause-bar">
              <span class="ck-cause-fill" :style="{ width: c.w }"></span>
            </span>
            <span class="ck-cause-n">{{ c.n }}</span>
          </div>
          <div v-if="data.causes.by_step && Object.keys(data.causes.by_step).length" class="ck-foot">
            步口径另有 {{ stepTotal }} 个失败步（同一轮可跨多档，⛔ 与上面的次数相加）。
          </div>
        </section>

        <section class="ck-card">
          <div class="ck-card-hd">
            <span class="ck-card-t">领域包</span>
            <span class="ck-card-sub">按包与版本分组；老行版本为空显示「—」</span>
          </div>
          <div v-for="p in data.packs" :key="p.pack_id + '@' + p.version" class="ck-pack-row">
            <span class="ck-pack-n">
              {{ p.pack_id || '（未知领域包）' }}
              <span class="ck-pack-v">v{{ p.version || '—' }}</span>
            </span>
            <span class="ck-pack-m">{{ p.runs }} 次 · 失败 {{ p.failed }}</span>
            <span class="ck-pack-m">p50 {{ fmtMs(p.p50_elapsed_ms) }}</span>
          </div>
        </section>

        <section class="ck-card">
          <div class="ck-card-hd">
            <span class="ck-card-t">口径</span>
          </div>
          <div class="ck-mute">· 分位只算有计时的运行（未计时的老行不进样本，⛔ 当 0 ms）。</div>
          <div class="ck-mute">· 失败 = 本轮带 primary_cause；空结果、政策拦截另算。</div>
          <div class="ck-mute">· 只读本空间台账，无跨空间视图。</div>
          <div class="ck-mute">· 台账保留 {{ data.retention_days > 0 ? data.retention_days + ' 天' : '不自动清理' }}。</div>
        </section>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useAppStore } from '../../stores/app.js'
import { Icons } from '../../components/icons.js'

const app = useAppStore()

const RANGES = [7, 30, 90]
// 与 `entity_graph/attribution.py::LABELS` / GraphView 的 CAUSE_LABEL 逐字对应。
const CAUSE_LABEL = {
  schema_mapping: '表/列映射错',
  exec_error: 'SQL 执行失败',
  produce_shape: 'produces 形状错',
  budget: '预算耗尽',
  drift: '模型偏航',
  unknown: '归不了因',
}

const days = ref(30)
const state = ref('loading')
const data = ref(null)
const err = ref('')

const sample = computed(() => Number(data.value?.window?.sample) || 0)
const truncated = computed(() => !!data.value?.window?.truncated)

const causeRows = computed(() => {
  const by = (data.value && data.value.causes && data.value.causes.by_run) || {}
  const rows = Object.entries(by)
    .map(([key, n]) => ({ key, n: Number(n) || 0 }))
    .filter(r => r.n > 0)
    .sort((a, b) => b.n - a.n || a.key.localeCompare(b.key))
  const max = rows.length ? rows[0].n : 1
  return rows.map(r => ({ ...r, w: Math.round((r.n / max) * 100) + '%' }))
})
const stepTotal = computed(() => {
  const by = (data.value && data.value.causes && data.value.causes.by_step) || {}
  return Object.values(by).reduce((a, b) => a + (Number(b) || 0), 0)
})

function causeLabel(c) { return CAUSE_LABEL[c] || c }
function fmtMs(ms) {
  const n = Number(ms)
  if (ms === null || ms === undefined || !Number.isFinite(n)) return '—'
  if (n >= 1000) return (n / 1000).toFixed(n >= 10000 ? 0 : 1) + 's'
  return n + 'ms'
}
const p50Text = computed(() => fmtMs(data.value?.summary?.p50_elapsed_ms))
const p90Text = computed(() => fmtMs(data.value?.summary?.p90_elapsed_ms))
const elapsedSubText = computed(() => {
  const n = Number(data.value?.summary?.elapsed_sample) || 0
  return n > 0 ? `样本 ${n} 次（未计时的不算）` : '无耗时样本'
})
const failShareText = computed(() => {
  if (!sample.value) return '—'
  const f = Number(data.value?.summary?.failed_runs) || 0
  return ((f / sample.value) * 100).toFixed(1) + '% 的运行带主因'
})

const maxRuns = computed(() => {
  const t = data.value?.trend || []
  return Math.max(1, ...t.map(x => Number(x.runs) || 0))
})
function barH(t) {
  const n = Number(t.runs) || 0
  if (!n) return '0'
  return Math.max(4, Math.round((n / maxRuns.value) * 100)) + '%'
}
function failH(t) {
  const n = Number(t.runs) || 0
  const f = Number(t.failed) || 0
  if (!n || !f) return '0'
  return Math.max(2, Math.round((f / n) * 100)) + '%'
}
function trendTip(t) {
  return `${t.date} · ${t.runs} 次${t.failed ? `（失败 ${t.failed}）` : ''}`
}
function shortDate(t) { return t ? String(t.date).slice(5) : '' }

async function load() {
  state.value = 'loading'
  err.value = ''
  try {
    const r = await app.api('/api/v1/investigation/cockpit?days=' + days.value)
    const j = await r.json()
    data.value = j
    state.value = 'ready'
  } catch (e) {
    // 🔴 刷新失败**不清屏**：旧数字仍在（与总览同一纪律），只加一条红条。
    err.value = '读取失败：' + ((e && e.message) || e)
    state.value = 'error'
  }
}

function setDays(d) {
  if (days.value === d) return
  days.value = d
  load()
}

onMounted(load)
</script>
