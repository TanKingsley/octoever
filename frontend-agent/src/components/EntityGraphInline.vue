<template>
  <!-- 对话里的研判图（P2-①）。⚠️ 它画的是**同一张图**：规格全在
       `lib/entity-graph-option.js`，与研判图谱页共用一份 ⇒ ⛔ 在这里另写一套画法。
       这里只负责「一张卡」：标题行给计数，画布给图，底下一行图例 + 未画说明。 -->
  <section class="eginl">
    <header class="eginl-h">
      <span class="eginl-t">研判图谱</span>
      <span v-if="exportErr" class="eginl-err">{{ exportErr }}</span>
      <span v-if="!done" class="eginl-dim">
        正在检索{{ steps ? `（已完成 ${steps} 步）` : '…' }}
      </span>
      <template v-else>
        <span class="eginl-n">{{ counts.nodes }} 点 · {{ counts.edges }} 关系</span>
        <span v-if="counts.custom" class="eginl-dim">（含 {{ counts.custom }} 条自定义）</span>
        <span v-if="hasRoot" class="eginl-dim">· 各组互不相连，虚线根只是画图用的起点</span>
      </template>
      <!-- 卡片的两个出口：复位视图（滚轮/拖动走丢了拉回来）、到研判图谱页。
           ⚠️ 「去图谱页」只把问题**带过去**、⛔ 不自动重跑 —— 重跑要花一次研判预算。 -->
      <span class="eginl-acts">
        <button class="eginl-act" :disabled="!hasNodes" title="缩放回 100%，视图回到中心"
                @click="resetView">复位</button>
        <button class="eginl-act"
                :title="question ? '到「研判图谱」页，把这个问题带过去（不自动重跑）' : '到「研判图谱」页'"
                @click="openPage">去图谱页</button>
        <!-- 证据包：实时卡请求体就是 `done` 载荷；刷新恢复的卡**没有载荷**
             （`agent_turns.graphs` 只存了步数、没存步骤明细）⇒ 由 `exportPayload`
             拼一份**部分载荷**并显式声明 `steps_missing`，服务端在 manifest 里如实标记。
             ⛔ 不能悄悄发一份空 `steps` 冒充完整包，也不能因为缺步骤就整个不给导。 -->
        <button class="eginl-act" :disabled="!exportPayload || exporting"
                :title="payload ? '导出证据包（zip：摘要 + 图 + 步骤 + manifest）'
                                : '导出部分证据包：刷新恢复的卡片没有步骤明细，manifest 会如实标记（完整步骤请到「研判图谱」页重跑后导出）'"
                @click="exportPack">{{ exporting ? '打包中…' : (payload ? '导出' : '导出（缺步骤）') }}</button>
      </span>
    </header>

    <div v-show="hasNodes" ref="el" class="eginl-canvas"></div>
    <div v-if="!hasNodes && done" class="eginl-empty">
      这次没有查到可画的点（{{ reasonText }}）。可以换个实体或问法再试。
    </div>

    <footer v-if="hasNodes" class="eginl-f">
      <span v-for="n in presentNodes" :key="n.key" class="eginl-i">
        <i class="eginl-sw" :style="{ background: tokenColor(n.token) }"></i>{{ n.label }}
      </span>
      <span v-for="e in presentEdges" :key="e.key" class="eginl-i">
        <i class="eginl-ln" :class="{ dashed: e.key === 'custom' }"
           :style="{ background: tokenColor(e.token) }"></i>{{ e.label }}
      </span>
      <span v-if="hidden" class="eginl-dim">
        图较大：先画 {{ drawn }} / {{ drawn + hidden }} 个点 —— 完整图在「研判图谱」页
      </span>
      <!-- 🔴 「查过了、没有」是结论的一部分，⛔ 别让它只躺在步骤表里。 -->
      <span v-if="negCount" class="eginl-neg">
        已查无 {{ negCount }} 条（查过、0 行）—— 明细在「研判图谱」页
      </span>
    </footer>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { mountGraph, disposeGraph, graphResetView } from '../lib/chart.js'
import { buildGraphOption, tokenColor } from '../lib/entity-graph-option.js'
import { exportEvidence } from '../lib/evidence-export.js'
import { useAppStore } from '../stores/app.js'

const app = useAppStore()

const props = defineProps({
  graph: { type: Object, default: null },
  // `entity_graph` 的 done 帧带下来的图例（类型/关系的中文名与令牌）。
  // ⚠️ 缺了它点会是中性灰、关系名退回 kind 原文 —— 所以后端必须一起下发。
  legend: { type: Object, default: null },
  stats: { type: Object, default: null },
  steps: { type: Number, default: 0 },
  done: { type: Boolean, default: false },
  termination: { type: Object, default: null },
  // 本次研判的问题（`start` 帧就有，落库后也在 `graphs[].question` 里）
  // ⇒ 只有它能让「去图谱页」把问题带过去。缺了就是只换屏、问题要重打。
  question: { type: String, default: '' },
  // 本次研判的 `done` 载荷（termination/stats/graph/steps/brief）。只有**实时**那条路有：
  // 落库时 `steps` 只留了长度（见 `agent/loop.py::_remember_graph`）。
  payload: { type: Object, default: null },
  // 取证摘要（`graphs[].brief`）。回放卡导出部分证据包时要带上 ——
  // 它与屏上 / 图谱页那份是同一份文本，⛔ 前端不重写。
  brief: { type: String, default: '' },
})

const el = ref(null)
const drawn = ref(0)
const hidden = ref(0)
const hasRoot = ref(false)
const exporting = ref(false)
const exportErr = ref('')

const hasNodes = computed(() => !!((props.graph && props.graph.nodes) || []).length)
// 负证据条数：只从 `done` 载荷取（刷新恢复的卡没有载荷 ⇒ 0，⛔ 不猜）。
const negCount = computed(() =>
  ((props.payload && props.payload.negatives) || []).length)
const counts = computed(() => {
  const g = props.graph || {}
  const c = g.counts || {}
  return {
    nodes: c.nodes != null ? c.nodes : (g.nodes || []).length,
    edges: c.edges != null ? c.edges : (g.edges || []).length,
    custom: c.custom_edges || (g.custom_edges || []).length,
  }
})
const reasonText = computed(() => (props.termination && props.termination.message) || '没有结果')

const presentNodes = computed(() => {
  const seen = new Set(((props.graph && props.graph.nodes) || []).map(n => n.type))
  return (((props.legend && props.legend.nodes) || [])).filter(n => seen.has(n.key))
})
const presentEdges = computed(() => {
  const seen = new Set([...((props.graph && props.graph.edges) || []),
                        ...((props.graph && props.graph.custom_edges) || [])].map(e => e.kind))
  return (((props.legend && props.legend.edges) || [])).filter(e => seen.has(e.key))
})

/* 画：不看选中步 / 命中步（对话里没有时间线），也不隐藏 0 度实体 —— 内嵌卡是
   「一眼看全」，筛选与详情都在研判图谱页。 ⛔ 别在这里另设一套默认值。 */
function draw() {
  if (!el.value || !hasNodes.value) return
  const r = buildGraphOption({
    graph: props.graph, legend: props.legend,
    showIsolated: true, renderAll: false,
  })
  drawn.value = r.drawnCount
  hidden.value = r.hiddenCount
  hasRoot.value = r.hasRoot
  // 内嵌卡不接点击（详情栏只在页面上有）⇒ 传一个空处理体，⛔ 省略（`mountGraph`
  // 每轮都会覆盖 `onPick`，传 null 会让上一张图的处理体残留）。
  mountGraph(el.value, r.option, () => {})
}

watch(() => props.graph, () => { nextTick(draw) }, { deep: false })

/* 🔴🔴 **刷新恢复这条路不会触发 `watch`**：`restore()` 是**带着图**创建这张卡的
   （`egFromGraphRecord()` 直接给 `m.eg`），`props.graph` 从挂载到卸载一个字节都没变过
   ⇒ 只有 `watch` 时画布永远空着，而标题行的「N 点 · M 关系」、图例、按钮**照样渲染**
   （它们只读 props）—— 现象就是用户报的「图出来了，刷新之后就没了」。
   实时那条路相反（先 `done` 前的 `null` 再填），所以**只在刷新后复现**。
   ⚠️ 用 `immediate` 不行：setup 阶段 `el.value` 还是 `null`，`draw()` 会直接返回。 */
onMounted(() => { nextTick(draw) })

/* 🔴 复位只动视口（`graphResetView`），⛔ 不重画：卡里的图是全量画的，
   重画会让力导向重跑，用户刚看清的位置又散了。 */
function resetView() {
  graphResetView(el.value)
}

/* 证据包：载荷由对话框在 `done` 帧那刻原样交下来（⛔ 这里不拼、不算）。 */
/* 证据包请求体。**实时卡**：原样就是 `done` 载荷（⛔ 不在前端重算统计）。
   **回放卡**：拼一份部分载荷 —— 图 / 统计 / 摘要 / 收口原因都在，只有 `steps` 没有，
   于是**显式**声明 `steps_missing`（下面 return 里那一行）；服务端据此在 manifest 里写
   `steps_complete: false` + 原因。⛔ 别去掉这个标记：空 `steps` 会被读成"一步都没跑"，
   而 `stats.steps_used` 明明写着几步。 */
const exportPayload = computed(() => {
  if (props.payload) return props.payload
  if (!props.graph) return null
  return {
    termination: props.termination || {},
    stats: props.stats || {},
    graph: props.graph,
    steps: [],
    negatives: [],
    brief: props.brief || '',
    steps_missing: true,
  }
})

async function exportPack() {
  if (!exportPayload.value || exporting.value) return
  exporting.value = true
  exportErr.value = ''
  try {
    const r = await exportEvidence(exportPayload.value)
    if (r.status === 401) { app.forceLogin(); return }
    if (!r.ok) exportErr.value = '导出失败：' + (r.detail || '未知原因')
  } finally {
    exporting.value = false
  }
}

/* 换屏用 store 的状态机（本仓没有 router）：问题交给 `GraphView` 预填，取走即清。 */
function openPage() {
  app.graphPrefill = props.question ? { question: props.question } : null
  app.activeTab = 'graph'
}

onBeforeUnmount(() => { disposeGraph(el.value) })
</script>

<style scoped>
/* ⚠️ 只给「一张卡」的框与间距。图的颜色/字号全在 option 里（`INK`），
   ⛔ 不用这里的选择器去覆盖 canvas 内部。 */
.eginl {
  margin: 10px 0 12px;
  border: 1px solid var(--c-line, #e2e8f0);
  border-radius: 10px;
  background: var(--c-surface, #ffffff);
  padding: 10px 12px 8px;
}
.eginl-h { display: flex; flex-wrap: wrap; gap: 8px; align-items: baseline; font-size: 12px; }
.eginl-t { font-weight: 600; color: var(--c-text, #1f2937); }
.eginl-n { color: var(--c-text, #1f2937); }
.eginl-dim { color: var(--c-muted, #64748b); }
/* 负证据：「查过了、没有」是一个结论，用正文色，⛔ 别退成灰字（会被读成"没查到"）。 */
.eginl-neg { color: var(--c-text, #1f2937); font-weight: 600; }
.eginl-err { color: var(--c-danger, #dc2626); }
.eginl-canvas { height: 320px; width: 100%; margin-top: 6px; }
.eginl-empty { padding: 18px 0 10px; font-size: 12px; color: var(--c-muted, #64748b); }
/* 两个出口推到标题行最右（⛔ 挤在标题后面，读起来像正文的一部分）。 */
.eginl-acts { margin-left: auto; display: inline-flex; gap: 4px; align-items: center; }
.eginl-act { height: 22px; padding: 0 7px; border-radius: 5px; border: 1px solid var(--c-line, #e2e8f0);
  background: transparent; color: var(--c-muted, #64748b); font-size: 11px; font-weight: 600;
  cursor: pointer; white-space: nowrap; }
.eginl-act:hover:not(:disabled) { background: var(--c-surface-alt, #f8fafc); color: var(--c-text, #1f2937); }
.eginl-act:disabled { opacity: .45; cursor: not-allowed; }
.eginl-f {
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center;
  font-size: 11px; color: var(--c-muted, #64748b);
  border-top: 1px solid var(--c-line, #eef2f7); margin-top: 6px; padding-top: 6px;
}
.eginl-i { display: inline-flex; align-items: center; gap: 4px; }
.eginl-sw { width: 9px; height: 9px; border-radius: 50%; display: inline-block; }
.eginl-ln { width: 16px; height: 2px; display: inline-block; }
.eginl-ln.dashed { background-image: linear-gradient(90deg, currentColor 50%, transparent 0);
  background-size: 6px 2px; background-color: transparent !important; }
</style>
