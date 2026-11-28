<template>
  <div class="inv-view">
    <div class="inv-head">
      <div>
        <h2 class="page-title">研判总览</h2>
        <p class="page-intro">
          本空间的研判运行概览 —— 生效领域包、运行次数、失败与空结果。
          <span class="tk-dim">数字来自运行台账；结果图不落库，这里只看统计。</span>
        </p>
      </div>
      <button class="tk-btn" :disabled="state === 'loading'" @click="load()">
        <span v-if="state === 'loading'" class="tk-spin" style="width:11px;height:11px"></span>
        <span v-else v-html="Icons.refresh"></span>
        {{ state === 'loading' ? '刷新中…' : '刷新' }}
      </button>
    </div>

    <div v-if="err" class="tk-note err inv-note">{{ err }}</div>
    <!-- 🔴 台账关闭 ≠ 没跑过：历史行照常显示，但数字不会再更新。 -->
    <div v-if="loaded && !enabled" class="inv-concl">
      运行台账已关闭（平台配置）—— 下面的数字不会更新。
    </div>

    <div v-if="state === 'loading' && !loaded" class="inv-empty">
      <span class="tk-spin" style="width:13px;height:13px"></span>
      <span class="inv-empty-d">正在读取…</span>
    </div>

    <template v-else-if="loaded">
      <div class="inv-pack">
        <span class="inv-pack-k">生效领域包</span>
        <strong>{{ pack.label || '（未解析）' }}</strong>
        <span class="inv-pack-id">
          {{ pack.pack_id || '—' }}<template v-if="pack.version"> · v{{ pack.version }}</template>
        </span>
      </div>

      <div v-if="total > 0" class="inv-tiles">
        <div class="inv-tile">
          <span class="inv-tile-k">本空间运行</span>
          <span class="inv-tile-n"><strong>{{ total }}</strong><span class="inv-tile-s">次</span></span>
          <span class="inv-tile-sub">{{ lastRunText }}</span>
        </div>
        <div class="inv-tile">
          <span class="inv-tile-k">最近 {{ stats.sample }} 次里失败</span>
          <span class="inv-tile-n"><strong>{{ stats.failed_runs }}</strong><span class="inv-tile-s">次</span></span>
          <span class="inv-tile-sub">{{ failShareText }}</span>
        </div>
        <!-- 🆕 2026-11-26（客户侧可用性批）：「空结果步 / 拦截步」是内部口径，客户读不懂。
             改成「查空 / 被拦」，并用 `title` 把两个词各解释一句 —— 悬停即得，不占版面。
             ⚠️ 只改**显示名**：字段仍是 `empty_steps` / `denied_steps`（后端台账口径不变）。 -->
        <div class="inv-tile" title="查空的步：SQL 执行了但没查到数据 · 被拦下的步：被权限或安全规则拦下、没有执行">
          <span class="inv-tile-k">查空的步 / 被拦下的步</span>
          <span class="inv-tile-n">
            <strong>{{ stats.empty_steps }}</strong><span class="inv-tile-s">/ {{ stats.denied_steps }}</span>
          </span>
          <span class="inv-tile-sub">{{ stepSubText }}</span>
        </div>
        <div class="inv-tile">
          <span class="inv-tile-k">平均耗时</span>
          <span class="inv-tile-n"><strong>{{ avgText }}</strong></span>
          <span class="inv-tile-sub">{{ avgSubText }}</span>
        </div>
      </div>

      <!-- 🆕 2026-11-27：改用共用空态壳，与「任务 / 文件」同形。 -->
      <div v-if="total === 0" class="empty-fill mid">
        <div class="empty-ico" v-html="Icons.graph"></div>
        <div class="eh">还没有运行记录</div>
        <div class="es">去「研判图谱」跑一次，回来这里就有统计了。</div>
        <button class="tk-btn primary sm empty-act" @click="app.activeTab = 'graph'">去研判图谱</button>
      </div>

      <div v-else class="inv-card">
        <div class="inv-card-hd">
          <h3>运行记录</h3>
          <span class="inv-card-sub">共 {{ total }} 次 · 保留 {{ retentionDays || 0 }} 天</span>
        </div>
        <div class="inv-list-h">
          <span>时间</span><span>问题</span><span>步数</span><span>节点 / 边</span><span>状态</span>
        </div>
        <div class="inv-row" v-for="r in items" :key="r.id">
          <span class="inv-time">{{ fmtTime(r.created_at) }}</span>
          <span class="inv-q" :title="r.question">{{ r.question || '（未记录问题）' }}</span>
          <span class="inv-n">{{ r.steps_used }} / {{ r.steps_total }}</span>
          <span class="inv-n">{{ r.nodes }} / {{ r.edges }}</span>
          <span class="inv-state" :class="stateClass(r)">{{ stateText(r) }}</span>
        </div>
        <div class="inv-foot">只列最近 {{ items.length }} 次；更早的记录不在这一屏展开。</div>
      </div>
    </template>

    <div v-else-if="state !== 'loading'" class="inv-empty">
      <span class="inv-empty-d">读取失败，点右上角刷新重试。</span>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useAppStore } from '../../stores/app.js'
import { Icons } from '../../components/icons.js'

const app = useAppStore()

const state = ref('loading')      // loading | ready | error
const loaded = ref(false)         // 是否曾经读到过一份（刷新失败时保留旧数字）
const err = ref('')
const enabled = ref(true)
const retentionDays = ref(0)
const pack = ref({ pack_id: '', label: '', version: '' })
const total = ref(0)
const stats = ref({ sample: 0, failed_runs: 0, empty_steps: 0, denied_steps: 0,
                    avg_elapsed_ms: null, elapsed_sample: 0 })
const items = ref([])

const avgText = computed(() => {
  const ms = stats.value.avg_elapsed_ms
  if (ms == null) return '—'
  if (ms < 1000) return `${ms} ms`
  const s = ms / 1000
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.round(s / 60)} 分 ${Math.round(s % 60)} 秒`
})

// 🔴 三块砖的第二行只写**能从这一份数据算出来**的东西：算不出就写「—」/「无样本」，
//    ⛔ 不拿 0 填（"没数据"与"是 0"在这屏是两件事）。
const avgSubText = computed(() => {
  if (stats.value.avg_elapsed_ms == null) return '无耗时样本'
  return `样本 ${Number(stats.value.elapsed_sample) || 0} 次`
})

const lastRunText = computed(() => {
  const first = items.value[0]
  return first ? `最近一次 ${fmtTime(first.created_at)}` : '—'
})

const failShareText = computed(() => {
  const n = Number(stats.value.sample) || 0
  if (!n) return '暂无样本'
  return `占 ${Math.round((Number(stats.value.failed_runs) || 0) / n * 100)}%`
})

const stepSubText = computed(() => {
  const sum = items.value.reduce((a, r) => a + (Number(r.steps_used) || 0), 0)
  return `最近 ${items.value.length} 次 · ${sum} 步`
})

function fmtTime(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16).replace('T', ' ')
  const p = n => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

function stateText(r) {
  if (r.primary_cause) return '失败'
  if (Number(r.denied_steps) > 0) return '有拦截'
  return '完成'
}

function stateClass(r) {
  if (r.primary_cause) return 'bad'
  if (Number(r.denied_steps) > 0) return 'warn'
  return 'ok'
}

async function load() {
  state.value = 'loading'
  err.value = ''
  try {
    const r = await app.api('/api/v1/investigation/overview?limit=50')
    const j = await r.json()
    enabled.value = j.enabled !== false
    retentionDays.value = Number(j.retention_days) || 0
    pack.value = j.pack || { pack_id: '', label: '', version: '' }
    total.value = Number(j.total) || 0
    stats.value = { avg_elapsed_ms: null, elapsed_sample: 0, sample: 0,
                    failed_runs: 0, empty_steps: 0, denied_steps: 0, ...(j.stats || {}) }
    items.value = Array.isArray(j.items) ? j.items : []
    loaded.value = true
    state.value = 'ready'
  } catch (e) {
    err.value = '读取失败：' + ((e && e.message) || e)
    state.value = 'error'
  }
}

onMounted(load)
</script>
