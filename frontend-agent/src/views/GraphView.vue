<template>
  <div class="eg-view">
    <h2 class="page-title">研判图谱</h2>
    <p class="page-intro">
      模型<strong>逐步写 SQL</strong>，程序逐步过闸、执行，再把结果按模型声明的映射画成关系图。
      <span class="eg-dim">左边是本次研判的结果图谱（主视图），右边是执行过程；
      点一步会在最右侧展开它的 SQL、参数与闸门记录，同时高亮它画出的点与边；点图上的点反查它是哪一步查出来的。→ 可核实，不承诺可复现。</span>
    </p>

    <!-- 提问与预算。⛔ 不把 depth/steps 写成「必填」：留空走平台配置的默认值，
         被服务端夹过时 query_started 会回 clamped，界面如实写出来（⛔ 静默改用户的数）。 -->
    <div class="eg-bar">
      <textarea v-model="question" class="eg-q" rows="2"
                placeholder="例如：13600010001 这个号码牵出了哪些人、账户和案件？"
                @keydown.ctrl.enter="run" :disabled="state === 'running'"></textarea>
      <div class="eg-ctl">
        <label class="eg-lab">起始实体</label>
        <div class="eg-seeds">
          <div v-for="(s, i) in seeds" :key="i" class="eg-seed">
            <select v-model="s.type" class="eg-sel" :disabled="state === 'running'">
              <option v-for="t in legend.nodes" :key="t.key" :value="t.key">{{ t.label }}</option>
            </select>
            <input v-model="s.id" class="eg-input" placeholder="号码 / 账号 / 姓名（可空）"
                   :disabled="state === 'running'" />
            <button class="eg-x" :disabled="seeds.length <= 1 || state === 'running'"
                    title="删掉这一行" @click="seeds.splice(i, 1)">×</button>
          </div>
        </div>
        <button class="eg-add" :disabled="seeds.length >= 5 || state === 'running'"
                @click="seeds.push({ type: 'suspect', id: '' })">+ 再加一个</button>
        <label class="eg-lab">预算</label>
        <div class="eg-bud">
          <span>跳数</span>
          <input v-model="depth" type="number" min="1" class="eg-num" placeholder="默认"
                 :disabled="state === 'running'" />
          <span>步数</span>
          <input v-model="steps" type="number" min="1" class="eg-num" placeholder="默认"
                 :disabled="state === 'running'" />
          <span class="eg-dim">留空 = 平台配置的默认值；超上限会被夹到上限。</span>
        </div>
        <div class="eg-actions">
          <button v-if="state !== 'running'" class="eg-run" :disabled="!question.trim()" @click="run">
            <span v-html="Icons.play"></span> 开始研判
          </button>
          <button v-else class="eg-stop" @click="stop">
            <span v-html="Icons.stop"></span> 停止
          </button>
          <span v-if="runningNote" class="eg-dim">{{ runningNote }}</span>
        </div>
      </div>
    </div>

    <div v-if="state === 'error'" class="chat-banner err" style="margin:0 0 12px;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>请求失败</b><br>{{ err }}</div>
    </div>

    <!-- 🔴 三态：还没开始 / 正在进行 / 已有结果，⛔ 别把「还没跑」渲染成「没有数据」。
         两者的下一步动作完全相反（一个是"去提问"，一个是"改条件再问"）。 -->
    <div v-if="state === 'idle'" class="empty-fill eg-idle">
      <div class="empty-ico" v-html="Icons.nodes"></div>
      <div class="eh">还没有开始研判</div>
      <div class="es">填一个问题（可选填起始实体），点「开始研判」。结果图出现在左边，
        执行过程逐步出现在右边；点某一步，会在最右侧展开它的 SQL、参数与闸门记录。</div>
    </div>

    <div v-else class="eg-panes">
      <!-- 左：结果图谱（主视图）。🔴 图谱在前、过程在后：研判时先看结论，
           再按需往右核对过程；⛔ 别把过程放在最显眼的位置。 -->
      <section class="eg-pane eg-graphpane">
        <div class="eg-pane-h">
          <span class="eg-pane-t">结果图谱</span>
          <span class="eg-dim">{{ countsText }}</span>
          <span v-if="summary" class="eg-summary" :title="summary">{{ summary }}</span>
          <!-- 🔴 有高亮时必须有一个**显式**的回去的路：点一步会让其余点变暗，用户不能
               靠「再点空白」猜（ECharts 空白处不一定触发 click）。清 selected/hit/detail 三样。 -->
          <button v-if="selected > 0 || hitSteps.length" class="eg-clear-btn"
                  title="取消高亮，恢复显示全部节点与关系" @click="clearFocus">显示全部</button>
          <!-- 取证摘要：后端确定性生成（`done.brief`），这里只下载，⛔ 不在前端另拼一份。 -->
          <button v-if="brief" class="eg-brief-btn" title="下载取证摘要（Markdown）"
                  @click="downloadBrief">取证摘要</button>
        </div>

        <div v-if="!graph.nodes.length" class="eg-empty eg-empty-graph">
          <div class="empty-ico" v-html="Icons.nodes"></div>
          <div class="eh">{{ emptyGraphTitle }}</div>
          <div class="es">{{ emptyGraphHint }}</div>
        </div>

        <div v-show="graph.nodes.length" ref="graphEl" class="eg-graph"></div>

        <div v-if="legendShown" class="eg-legend">
          <div class="eg-lg-group">
            <span class="eg-lg-t">实体</span>
            <span v-for="n in presentNodeTypes" :key="n.key" class="eg-lg-item">
              <i class="eg-swatch" :style="{ background: tokenColor(n.token) }"></i>{{ n.label }}
            </span>
          </div>
          <div class="eg-lg-group">
            <span class="eg-lg-t">关系</span>
            <span v-for="e in presentEdgeKinds" :key="e.key" class="eg-lg-item">
              <i class="eg-line" :class="{ dashed: e.key === 'custom' }"
                 :style="{ background: tokenColor(e.token) }"></i>{{ e.label }}<template v-if="e.key === 'custom'">（自定义，单独计数）</template>
            </span>
          </div>
          <div v-if="graph.custom_edges.length" class="eg-lg-group">
            <span class="eg-custombadge">本次 {{ graph.custom_edges.length }} 条自定义关系</span>
            <span class="eg-dim">虚线 + 标签；不与标准关系合并计数。</span>
          </div>
          <div v-if="graph.unresolved.length" class="eg-lg-group">
            <span class="eg-warn">有 {{ graph.unresolved.length }} 条边指向了未出现的实体，未画出</span>
            <span class="eg-dim">（不算进边数；补到端点属于后续步骤的事）</span>
          </div>
          <div v-if="isolateCount" class="eg-lg-group eg-iso">
            <label class="eg-iso-l">
              <input type="checkbox" v-model="showIsolated" />
              <span>显示未连接实体（{{ isolateCount }} 个）</span>
            </label>
            <span class="eg-dim">没有边接回主图的实体默认隐藏；它们只能当线索，⛔ 不作为继续展开的起点。</span>
          </div>
          <!-- 大图渐进：先画前 N（选中的步与种子优先），展开是**显式操作**。 -->
          <div v-if="hiddenCount > 0 || renderAll" class="eg-lg-group eg-more">
            <template v-if="hiddenCount > 0">
              <span class="eg-warn">
                图较大：先画 {{ drawnCount }} / {{ drawnCount + hiddenCount }} 个节点（按关系数），
                还有 {{ hiddenCount }} 个未画
              </span>
              <button class="eg-more-btn" @click="renderAll = true">画出全部</button>
            </template>
            <span v-else class="eg-dim">已画出全部 {{ drawnCount }} 个节点。</span>
          </div>
          <!-- 圆大小 = 距起点的跳数：不写出来，用户只会觉得大小忽大忽小。 -->
          <div v-if="hasLayer" class="eg-lg-group eg-depthnote">
            <span class="eg-lg-t">先后</span>
            <span class="eg-dim">
              圆从大到小 = 距起点 <b>0 / 1 / 2 … 跳</b>；越小离起点越远，悬浮可看确切层级。
              与起点连不上的点画得最小。
            </span>
          </div>
          <!-- 🔴 根是**画出来的脚手架**，不是实体、不是证据：说清它为什么出现、它代表什么。 -->
          <div v-if="hasRoot" class="eg-lg-group eg-rootnote">
            <span class="eg-lg-t">本次研判</span>
            <span class="eg-dim">
              虚线根只是把互不相连的几组结果挂在同一个起点上，<b>不是实体关系</b>，
              也不计入节点/边数。组与组之间这次没有查到关系。
            </span>
          </div>
        </div>

        <div v-if="termination" class="eg-term">
          <b>{{ reasonLabel(termination.reason) }}</b>
          <span class="eg-dim">{{ termination.message }}</span>
        </div>
      </section>

      <!-- 中右：执行时间线（点一行 ⇒ 最右侧出现详情栏） -->
      <section class="eg-pane eg-stepspane">
        <div class="eg-pane-h">
          <span class="eg-pane-t">执行过程</span>
          <span class="eg-dim">{{ timeline.length }} 步</span>
          <span v-if="truncatedText" class="eg-warn">{{ truncatedText }}</span>
        </div>

        <div v-if="!timeline.length" class="eg-empty">
          <span v-if="state === 'running'" class="tk-spin" style="width:13px;height:13px"></span>
          {{ state === 'running' ? '模型正在生成第一步…' : '这次没有执行任何步骤。' }}
        </div>

        <div class="eg-timeline">
          <div v-for="row in timeline" :key="row.step_id" class="eg-row"
               :class="['st-' + row.state, { sel: selected === row.step_id,
                         hit: hitSteps.includes(row.step_id) }]"
               @click="pick(row)">
            <span class="eg-dot"></span>
            <span class="eg-no">#{{ row.step_id }}</span>
            <div class="eg-main">
              <div class="eg-purpose">{{ row.purpose || (row.state === 'queued' ? '等待模型输出…' : '（模型没写用途）') }}</div>
              <div class="eg-meta">
                <span class="eg-state">{{ stateLabel(row.state) }}</span>
                <span v-if="row.elapsed_ms != null">{{ row.elapsed_ms }} ms</span>
                <span v-if="row.row_count != null">{{ row.row_count }} 行</span>
                <span v-if="row.delta">新增 {{ row.delta.added_nodes.length }} 点 / {{ row.delta.added_edges.length }} 边</span>
              </div>
              <!-- 🔴 被拒/失败的原因**就写在行上**（⛔ 藏进详情 = 看起来像"它没跑过"）。 -->
              <div v-if="row.verdict && row.verdict.message" class="eg-reason">
                {{ row.verdict.message }}
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 最右：步骤详情（选中某一步才出现）。
           🔴 它是**独立兄弟栏**，⛔ 不再盖住时间线：过程与详情可以对照着看。
           关它只关详情，⛔ 不清选中（选中还带着图上的高亮）。 -->
      <section v-if="drawerRow" class="eg-pane eg-detailpane">
        <div class="eg-pane-h">
          <span class="eg-pane-t">步骤详情</span>
          <span class="eg-no">#{{ drawerRow.step_id }}</span>
          <span class="eg-state" :class="'st-' + drawerRow.state">{{ stateLabel(drawerRow.state) }}</span>
          <button class="eg-x eg-detail-x" title="关闭详情" @click="drawer = 0">×</button>
        </div>
        <div class="eg-detail-b">
          <div class="eg-detail-purpose">{{ drawerRow.purpose }}</div>
          <!-- 🔴 图上点选带过来的**具体行**（`provenance.row_ref` 后端一直有，⛔ 别再丢）。 -->
          <div v-if="pickedRefsForStep.length" class="eg-refnote">
            图上点选带来的来源行：
            <b v-for="(r, i) in pickedRefsForStep" :key="i" class="eg-refchip">{{ r || '（空）' }}</b>
          </div>
          <div v-if="drawerRow.verdict" class="eg-gate">
            <b>闸门记录</b>
            <div>gate = {{ drawerRow.verdict.gate }} · code = {{ drawerRow.verdict.code }}</div>
            <div>{{ drawerRow.verdict.message }}</div>
            <div v-if="drawerRow.verdict.hints && drawerRow.verdict.hints.length" class="eg-dim">
              提示：{{ drawerRow.verdict.hints.join('；') }}
            </div>
          </div>
          <template v-else>
            <div class="eg-facts">
              <span>行数 <b>{{ drawerRow.row_count }}</b></span>
              <span>执行 <b>{{ drawerRow.elapsed_ms }} ms</b></span>
              <span v-if="drawerRow.llm_ms != null">模型 <b>{{ drawerRow.llm_ms }} ms</b></span>
              <span v-if="drawerRow.trimmed_count">被裁列 <b>{{ drawerRow.trimmed_count }}</b> 列（列名不显示）</span>
              <span v-if="drawerRow.truncated" class="eg-warn">结果被截断</span>
              <span v-if="drawerRow.rls && drawerRow.rls.applied" class="eg-dim">已套用行级权限</span>
              <span v-if="drawerRow.cost_guard && drawerRow.cost_guard.blocked" class="eg-warn">成本闸拦截</span>
            </div>
            <!-- 本步产出：计数来自 `graph_delta`，名称按图上 `provenance.step_id` 回溯；
                 增量只有 id（run 中图还没到）⇒ 直接显示 id，⛔ 不猜名字。 -->
            <div class="eg-lab">本步产出</div>
            <div class="eg-output">
              <div class="eg-out-counts">
                <span v-if="drawerRow.delta">
                  新增 <b>{{ drawerRow.delta.added_nodes.length }}</b> 点 ·
                  合并 <b>{{ drawerRow.delta.merged_nodes.length }}</b> 点 ·
                  新增 <b>{{ drawerRow.delta.added_edges.length }}</b> 边 ·
                  合并 <b>{{ drawerRow.delta.merged_edges.length }}</b> 边
                </span>
                <span v-else class="eg-dim">没有收到这一步的增量事件（以图上的溯源为准）</span>
                <span v-if="drawerRow.delta && drawerRow.delta.pending_edges && drawerRow.delta.pending_edges.length"
                      class="eg-dim">待补端点 {{ drawerRow.delta.pending_edges.length }} 边</span>
                <span v-if="drawerRow.delta && drawerRow.delta.dropped_edges && drawerRow.delta.dropped_edges.length"
                      class="eg-warn">丢弃悬挂边 {{ drawerRow.delta.dropped_edges.length }}</span>
              </div>
              <div v-if="stepOut.nodes.length" class="eg-chips">
                <span v-for="n in stepOut.nodes.slice(0, 24)" :key="n.id" class="eg-chip" :title="n.id">
                  {{ n.label }}
                </span>
                <span v-if="stepOut.nodes.length > 24" class="eg-dim">等 {{ stepOut.nodes.length }} 个</span>
              </div>
              <div v-if="stepOut.edges.length" class="eg-chips">
                <span v-for="e in stepOut.edges.slice(0, 16)" :key="e.id" class="eg-chip eg-chip-e" :title="e.id">
                  {{ e.label }}
                </span>
                <span v-if="stepOut.edges.length > 16" class="eg-dim">等 {{ stepOut.edges.length }} 条</span>
              </div>
              <div v-if="!stepOut.nodes.length && !stepOut.edges.length" class="eg-dim">
                这一步没有画出节点或边。
              </div>
            </div>
            <div class="eg-col2">
              <div>
                <div class="eg-lab">SQL 原文（模型写的，权限注入前）</div>
                <pre class="eg-pre">{{ drawerRow.sql || '（无）' }}</pre>
                <div class="eg-lab">参数</div>
                <pre class="eg-pre">{{ paramsText(drawerRow) }}</pre>
              </div>
              <div>
                <div class="eg-lab">结果前 {{ drawerRow.rows ? drawerRow.rows.length : 0 }} 行</div>
                <div v-if="drawerRow.rows && drawerRow.rows.length" class="eg-tablewrap">
                  <table class="eg-table">
                    <thead><tr><th v-for="c in drawerRow.columns" :key="c">{{ c }}</th></tr></thead>
                    <tbody>
                      <tr v-for="(r, i) in drawerRow.rows" :key="i"
                          :class="{ 'eg-hitrow': isPickedRow(drawerRow.step_id, i, r) }">
                        <td v-for="c in drawerRow.columns" :key="c">{{ cell(r[c]) }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <div v-else class="eg-dim">{{ emptyRowText(drawerRow) }}</div>
              </div>
            </div>
          </template>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { mountGraph, disposeGraph } from '../lib/chart.js'

const app = useAppStore()

/* 七档状态：与 `entity_graph/gates.py::StepOutcome.state` 逐字对应。
   🔴 文案三档**必须不同**：没有数据 / 执行失败 / 被安全策略拒绝（K4）。 */
const STATE_LABEL = {
  queued: '排队',
  running: '执行中',
  ok: '成功',
  empty: '没有数据',
  failed: '执行失败',
  denied: '被拒绝',
  truncated: '已截断',
}
const REASON_LABEL = {
  complete: '模型自报完成',
  depth: '跳数预算用尽',
  steps: '步数预算用尽',
  nodes: '结果图节点数达到上限',
  time: '时间预算用尽',
  model_error: '模型调用失败',
  cancelled: '已取消',
}

/* 设计令牌名 → 色值。**只映射令牌，不映射词表**：kind / 类型清单由
   `query_started.legend` 下发（后端 `vocab.legend()` 是唯一真值）。
   新增一个 token 没在这里登记 ⇒ 用中性灰画，**不会漏画**。 */
const TOKEN_COLOR = {
  rose: '#f43f5e', amber: '#f59e0b', blue: '#3b82f6', violet: '#8b5cf6',
  cyan: '#06b6d4', green: '#22c55e', slate: '#94a3b8', teal: '#14b8a6',
  indigo: '#6366f1',
}
/* 深色主题下的同一批令牌（亮档）。浅色那组**逐字节不动** ⇒ 浅色回归逐像素不变。
   🔴 深色卡底 `#132238` 上原色 blue 3.0 / slate 3.4 / violet 3.7 / teal 4.3 ⇒ 节点、图例、
   边标签全部压不住（ECharts 的 `dark` 主题只管字/轴，**不管 series 颜色**）。
   ⚠️ 键集合必须与 `TOKEN_COLOR` 完全一致：少一个就静默回落中性灰。 */
const TOKEN_COLOR_DARK = {
  rose: '#f87171', amber: '#fbbf24', blue: '#60a5fa', violet: '#a78bfa',
  cyan: '#22d3ee', green: '#4ade80', slate: '#94a3b8', teal: '#2dd4bf',
  indigo: '#a5b4fc',
}
const isDarkTheme = () => document.documentElement.getAttribute('data-theme') === 'dark'

/* 画布上的「墨色」：卡底 / 正文 / 次要文字 / 光晕底。⛔ 不要用 `var(--c-*)` ——
   ECharts 拿到的是字面量，`var()` 会被当成颜色名丢掉（canvas 里**静默变成黑色**，
   深色模式下这块就成了一坨黑字）。两套值都按主题给，和 series 色一样是硬编码档。 */
const INK = {
  light: { surface: '#ffffff', text: '#1f2937', muted: '#64748b', halo: '#ffffff',
           shadow: 'rgba(15,23,42,0.16)', grid: 'rgba(100,116,139,0.16)' },
  dark: { surface: '#132238', text: '#dbe3ef', muted: '#94a3b8', halo: '#132238',
          shadow: 'rgba(0,0,0,0.5)', grid: 'rgba(148,163,184,0.14)' },
}
const inkOf = () => (isDarkTheme() ? INK.dark : INK.light)

/** 图上文字最多 14 字：长案号 / 长账户名会把图撑成一团字，全文在悬浮与右栏里看。 */
const shortLabel = s => {
  const t = String(s == null ? '' : s)
  return t.length > 14 ? t.slice(0, 14) + '…' : t
}

const state = ref('idle')
const err = ref('')
const question = ref('')
const seeds = ref([{ type: 'phone', id: '' }])
const depth = ref('')
const steps = ref('')
const timeline = ref([])
const graph = ref(emptyGraph())
const legend = ref({ nodes: [], edges: [] })
const summary = ref('')
// 后端 `done.brief`：取证摘要（Markdown）。前端只负责展示/下载，⛔ 再拼一份。
const brief = ref('')
const requestId = ref('')
const termination = ref(null)
const stats = ref(null)
const scope = ref(null)
const clamped = ref(null)
const selected = ref(0)
// 🔴 默认隐藏 0 度节点（种子除外）：它们没有边接回主图，只会把 force 布局撑成散点。
//    后端 `counts` 仍按全量算 —— 这里只是**画不画**，⛔ 不改数据、不改计数口径。
const showIsolated = ref(false)
const hitSteps = ref([])
const drawer = ref(0)
// 🔴 大图渐进：一次最多画这么多个节点（选中的步 / 种子优先），其余等用户显式展开。
//    ⛔ 静默画满整张图：力导向在 200 点上会卡，且「图里少了一块」没有解释。
const MAX_DRAWN = 120
const renderAll = ref(false)
const drawnCount = ref(0)
const hiddenCount = ref(0)
// 🔴 共同根：图里有多个互不相连的组件时，界面加一个**非实体**的「本次研判」根。
//    ⛔ 它不算节点数、没有 provenance、点它不打开详情、不进取证摘要 —— 否则就是把
//    "程序补的根"混进证据图。它只是把分散的几组挂在一起，方便一起看。
const ROOT_ID = '__query_root__'
const hasRoot = ref(false)
// 有起点、才有「第几层」这个口径；没有种子（纯条件题）⇒ 退回按关系数给大小。
const hasLayer = ref(false)
// 图上最后点选的溯源条目（`{step_id, row_ref}`）：用来在详情里标出**具体行**。
const pickedRefs = ref([])
const runningNote = ref('')
const graphEl = ref(null)
let abortCtl = null
let lastResultId = 0

function emptyGraph() {
  return { nodes: [], edges: [], custom_edges: [], unresolved: [],
           counts: { nodes: 0, edges: 0, custom_edges: 0, unresolved: 0 } }
}

const stateLabel = s => STATE_LABEL[s] || s
const reasonLabel = r => REASON_LABEL[r] || r
const tokenColor = t => (isDarkTheme() ? TOKEN_COLOR_DARK : TOKEN_COLOR)[t] || '#94a3b8'
const cell = v => (v == null ? '' : String(v))

const drawerRow = computed(() => timeline.value.find(r => r.step_id === drawer.value) || null)

// 图上点选的那条溯源，落到详情当前这一步上（去重、保序）。
const pickedRefsForStep = computed(() => {
  const out = []
  for (const p of pickedRefs.value) {
    if (Number(p.step_id) !== Number(drawer.value)) continue
    const r = p.row_ref == null ? '' : String(p.row_ref)
    if (!out.includes(r)) out.push(r)
  }
  return out
})

const nodeLabel = id => {
  const n = (graph.value.nodes || []).find(x => x.id === id)
  return n ? (n.label || n.id) : id
}
const edgeKindLabel = k => (legend.value.edges.find(x => x.key === k) || {}).label || k

// 本步产出：图上的按 `provenance.step_id` 回溯；图还没到时用 `graph_delta` 的 id 占位。
const stepOut = computed(() => {
  const sid = Number(drawer.value)
  const row = drawerRow.value
  if (!sid || !row) return { nodes: [], edges: [] }
  const delta = row.delta || {}
  const allEdges = [...(graph.value.edges || []), ...(graph.value.custom_edges || [])]
  const nodes = []
  const seenN = new Set()
  for (const n of graph.value.nodes || []) {
    if (!(n.provenance || []).some(p => Number(p.step_id) === sid)) continue
    if (seenN.has(n.id)) continue
    seenN.add(n.id)
    nodes.push({ id: n.id, label: n.label || n.id })
  }
  const edges = []
  const seenE = new Set()
  for (const e of allEdges) {
    if (!(e.provenance || []).some(p => Number(p.step_id) === sid)) continue
    const id = [e.kind, e.source, e.target, e.label || ''].join('|')
    if (seenE.has(id)) continue
    seenE.add(id)
    edges.push({ id, label: `${nodeLabel(e.source)} → ${nodeLabel(e.target)}（${edgeKindLabel(e.kind)}）` })
  }
  // 🔴 图里还没有这一步（run 中只有 `graph_delta`）⇒ 用 id 占位，⛔ 猜名字。
  //    一旦图到了就以**图**为准：增量的边 id 与图上的 id 形态不同，混着用会重复一遍。
  const graphHasStep = nodes.length > 0 || edges.length > 0
  if (!graphHasStep) {
    for (const nid of [...(delta.added_nodes || []), ...(delta.merged_nodes || [])]) {
      if (seenN.has(nid)) continue
      seenN.add(nid)
      nodes.push({ id: nid, label: nid })
    }
    for (const eid of [...(delta.added_edges || []), ...(delta.merged_edges || [])]) {
      if (seenE.has(eid)) continue
      seenE.add(eid)
      edges.push({ id: eid, label: eid })
    }
  }
  return { nodes, edges }
})

// row_ref 有两种形状：`#行号`（后端拿不到映射列时）或**映射列的值**（人能对上号）。
function isPickedRow(stepId, idx, row) {
  const refs = pickedRefs.value.filter(p => Number(p.step_id) === Number(stepId))
  if (!refs.length) return false
  const vals = Object.values(row || {}).map(v => (v == null ? '' : String(v)))
  for (const p of refs) {
    const r = p.row_ref == null ? '' : String(p.row_ref)
    if (!r) continue
    if (r.startsWith('#')) {
      if (Number(r.slice(1)) === idx) return true
    } else if (vals.includes(r)) return true
  }
  return false
}
const countsText = computed(() => {
  const c = graph.value.counts || {}
  return `${c.nodes || 0} 点 · ${c.edges || 0} 标准边`
    + (c.custom_edges ? ` · ${c.custom_edges} 自定义边` : '')
})
const isSeedNode = n => (n.provenance || []).some(p => Number(p.step_id) === 0)
const isolateCount = computed(() =>
  graph.value.nodes.filter(n => !(Number(n.degree) > 0) && !isSeedNode(n)).length)
const legendShown = computed(() => graph.value.nodes.length > 0)
const presentNodeTypes = computed(() => {
  const seen = new Set(graph.value.nodes.map(n => n.type))
  return legend.value.nodes.filter(n => seen.has(n.key))
})
const presentEdgeKinds = computed(() => {
  const seen = new Set([...graph.value.edges, ...graph.value.custom_edges].map(e => e.kind))
  // custom 永远在最后：它不是标准图例的一部分，单独一段说明。
  return legend.value.edges
    .filter(e => seen.has(e.key))
    .sort((a, b) => (a.key === 'custom' ? 1 : 0) - (b.key === 'custom' ? 1 : 0))
})
const truncatedText = computed(() => {
  const t = graph.value.truncated
  if (!t || (!t.nodes && !t.edges)) return ''
  return '图被截断：' + (t.why || []).join(' / ')
})
const paramsText = row => {
  const p = row.params || {}
  const keys = Object.keys(p)
  return keys.length ? JSON.stringify(p, null, 2) : '（无）'
}
const emptyRowText = row => {
  if (row.state === 'denied') return '被拒绝，没有执行，所以没有结果行。'
  if (row.state === 'failed') return '执行失败，没有结果行。'
  if (row.state === 'empty') return '查询成功但返回 0 行 —— 这是"没有数据"，不是失败。'
  return '（没有结果行）'
}

/* 空图的三档文案：优先说**为什么**没有图。⛔ 不把"被拒"写成"没有数据"。 */
const emptyGraphTitle = computed(() => {
  if (state.value === 'running') return '图谱正在生成'
  const states = timeline.value.map(r => r.state)
  const ok = states.some(s => s === 'ok' || s === 'truncated')
  if (!ok && states.some(s => s === 'denied')) return '查询被安全策略拒绝'
  if (!ok && states.some(s => s === 'failed')) return '查询执行失败'
  if (!ok && states.length) return '没有查回任何实体'
  return '还没有画出图谱'
})
const emptyGraphHint = computed(() => {
  if (state.value === 'running') return '每一步执行完，右栏会出现一行；全部结束后这里画出结果图。'
  const states = timeline.value.map(r => r.state)
  if (!states.some(s => s === 'ok' || s === 'truncated') && states.includes('denied')) {
    return '点开右栏那一步可以看到 gate 与原因。这**不是**"数据库里没有"——安全闸拒绝了执行。'
  }
  if (!states.some(s => s === 'ok' || s === 'truncated') && states.includes('failed')) {
    return '点开右栏那一步可以看到数据库返回的错误。换一种问法或缩小范围再试。'
  }
  return '成功执行了，但模型声明的映射没有产出节点。换一种问法、或者补一个起始实体再试。'
})

/* ── 流 ─────────────────────────────────────────────────────────────── */

function byId(id) {
  return timeline.value.find(r => r.step_id === id)
}

function ensureRow(id) {
  let row = byId(id)
  if (!row) {
    row = { step_id: id, state: 'queued', purpose: '', sql: '', params: {},
            verdict: null, delta: null }
    timeline.value.push(row)
  }
  return row
}

function handleEvent(evt) {
  if (!evt || !evt.event) return
  const d = evt.data || {}
  switch (evt.event) {
    case 'query_started':
      scope.value = d.scope || null
      requestId.value = d.request_id || ''
      clamped.value = d.clamped || null
      if (d.legend) legend.value = d.legend
      if (clamped.value && (clamped.value.depth || clamped.value.steps)) {
        runningNote.value = '预算被夹到上限：'
          + [clamped.value.depth ? '跳数' : '', clamped.value.steps ? '步数' : '']
            .filter(Boolean).join('、')
      }
      break
    case 'step_started':
      ensureRow(d.step_id)
      break
    case 'step_sql': {
      const row = ensureRow(d.step_id)
      row.purpose = d.purpose || row.purpose
      row.sql = d.sql || ''
      row.params = d.params || {}
      if (row.state === 'queued') row.state = 'running'
      break
    }
    case 'step_verdict': {
      const row = ensureRow(d.step_id)
      row.verdict = { gate: d.gate, code: d.code, message: d.message, hints: d.hints || [] }
      // 形状/跳数被拒的步不会再有 step_result 覆盖状态的话，至少先落成 denied。
      if (row.state === 'queued' || row.state === 'running') row.state = 'denied'
      break
    }
    case 'step_result': {
      const row = ensureRow(d.step_id)
      lastResultId = d.step_id
      Object.assign(row, {
        state: d.state, row_count: d.row_count, elapsed_ms: d.elapsed_ms,
        llm_ms: d.llm_ms, truncated: d.truncated, trimmed_count: d.trimmed_count,
        columns: d.columns || [], rows: d.rows || [],
        rls: d.rls || {}, cost_guard: d.cost_guard || {},
        purpose: row.purpose || '',
      })
      // 被拒的步也有 step_result ⇒ 原因以 verdict 为准，但状态以 result 为准。
      if (d.state === 'denied' && !row.verdict) {
        row.verdict = { gate: 'shape', code: 'denied', message: '被安全策略拒绝', hints: [] }
      }
      break
    }
    case 'graph_delta': {
      // 增量紧跟它那一步的 step_result（后端顺序如此）⇒ 挂到最后一行结果上。
      // 🔴 只用来在时间线上写「新增 N 点 / M 边」；图本身以 `done.graph` 为准
      //    （增量事件只有 id，没有节点详情，前端拼不出来也⛔ 不猜）。
      const row = byId(lastResultId)
      if (row && !row.delta) row.delta = d
      break
    }
    case 'done':
      applyDone(d)
      break
    default:
      break
  }
}

function applyDone(d) {
  termination.value = d.termination || null
  summary.value = d.summary || ''
  brief.value = d.brief || ''
  stats.value = d.stats || null
  if (d.graph) graph.value = d.graph
  // 以 done.steps 为准补齐（晚连上、或某帧坏了都不至于缺行）。
  for (const s of d.steps || []) {
    const row = ensureRow(s.step_id)
    Object.assign(row, {
      state: s.state, purpose: s.purpose || row.purpose, sql: s.sql || row.sql,
      row_count: s.row_count, elapsed_ms: s.elapsed_ms, llm_ms: s.llm_ms,
      truncated: s.truncated, trimmed_count: s.trimmed_count,
      columns: s.columns || row.columns || [], rows: s.rows || row.rows || [],
      rls: s.rls || {}, cost_guard: s.cost_guard || {},
    })
    if (!row.verdict && s.state === 'denied' && s.gate) {
      row.verdict = { gate: s.gate, code: s.code, message: s.message || '', hints: s.hints || [] }
    }
  }
  state.value = 'done'
  runningNote.value = ''
  nextTick(drawGraph)
}

/* 连通分量（只按**画出来的**点/边算）。用于判断要不要补「本次研判」虚根。 */
function graphComponents(nodes, edges) {
  const byId = new Map(nodes.map(n => [n.id, n]))
  const adj = new Map(nodes.map(n => [n.id, []]))
  for (const e of edges) {
    if (!adj.has(e.source) || !adj.has(e.target)) continue
    adj.get(e.source).push(e.target)
    adj.get(e.target).push(e.source)
  }
  const seen = new Set()
  const out = []
  for (const n of nodes) {
    if (seen.has(n.id)) continue
    const comp = []
    const stack = [n.id]
    seen.add(n.id)
    while (stack.length) {
      const id = stack.pop()
      if (byId.has(id)) comp.push(byId.get(id))
      for (const nb of adj.get(id) || []) {
        if (!seen.has(nb)) { seen.add(nb); stack.push(nb) }
      }
    }
    out.push(comp)
  }
  return out
}

function drawGraph() {
  if (!graphEl.value) return
  const allNodes = graph.value.nodes || []
  const allEdges = [...(graph.value.edges || []), ...(graph.value.custom_edges || [])]
  // 0 度 = 没有边接回主图。种子永远显示（否则起点都没了）。
  // 全部都是 0 度（比如没给种子）时回落显示全量，⛔ 别画出一张空图。
  const kept = showIsolated.value
    ? allNodes
    : allNodes.filter(n => Number(n.degree) > 0 || isSeedNode(n))
  const pool = kept.length ? kept : allNodes
  const sel0 = selected.value
  const hit0 = new Set(hitSteps.value)
  const rank = n => {
    const prov = n.provenance || []
    const involved = sel0 > 0 && prov.some(p => Number(p.step_id) === sel0)
    const hit = hit0.size > 0 && prov.some(p => hit0.has(Number(p.step_id)))
    const seed = prov.some(p => Number(p.step_id) === 0)
    return (involved || hit ? 2 : 0) + (seed ? 1 : 0)
  }
  // 同分按关系数降序：先画的应当是图里的骨架，不是随机一批。
  const ordered = [...pool].sort((a, b) =>
    (rank(b) - rank(a)) || ((Number(b.degree) || 0) - (Number(a.degree) || 0)))
  const nodes = renderAll.value ? ordered : ordered.slice(0, MAX_DRAWN)
  drawnCount.value = nodes.length
  hiddenCount.value = ordered.length - nodes.length
  const ids = new Set(nodes.map(n => n.id))
  const edges = allEdges.filter(e => ids.has(e.source) && ids.has(e.target))
  // 🔴 层级 = 从**起点（种子）**出发的最短跳数，只走**已经画出来的**边。
  //    用户要「一眼看出从哪开始读」⇒ 圆随层数递减，种子最大。
  //    ⛔ 别拿 `provenance.step_id` 当层号：模型一步可以同时产出第 1、2 层的点。
  const seedIds = nodes.filter(isSeedNode).map(n => n.id)
  const layerOf = new Map()
  if (seedIds.length) {
    const adj = new Map(nodes.map(n => [n.id, []]))
    for (const e of edges) {
      if (!adj.has(e.source) || !adj.has(e.target)) continue
      adj.get(e.source).push(e.target)
      adj.get(e.target).push(e.source)
    }
    const queue = [...seedIds]
    for (const id of seedIds) layerOf.set(id, 0)
    for (let i = 0; i < queue.length; i++) {
      const d = layerOf.get(queue[i])
      for (const nb of adj.get(queue[i]) || []) {
        if (!layerOf.has(nb)) { layerOf.set(nb, d + 1); queue.push(nb) }
      }
    }
  }
  // 没有种子（纯条件/统计题）时退回按关系数定大小 —— 那种题没有「从哪开始」这回事。
  const layered = seedIds.length > 0
  hasLayer.value = layered
  const SIZE_BY_LAYER = [36, 28, 22, 17]
  const catOf = {}
  legend.value.nodes.forEach((n, i) => { catOf[n.key] = i })
  const sel = selected.value
  const hits = new Set(hitSteps.value)
  const kinds = {}
  legend.value.edges.forEach(e => { kinds[e.key] = e })
  // 当前主题的墨色：卡底（节点描边/字的光晕底）、正文、次要文字、投影。
  const ink = inkOf()
  // 🔴 互不相连时补一个**非实体**的根：每组只挂一根虚线过去（代表 = 该组关系数最多的点）。
  //    ⛔ 只有一组时不补（有天然中心，补了反而多一层假结构）。
  const comps = graphComponents(nodes, edges)
  const virtualRoot = comps.length > 1
  hasRoot.value = virtualRoot
  const rootTargets = virtualRoot
    ? comps.map(comp => [...comp].sort((a, b) =>
        (Number(b.degree) || 0) - (Number(a.degree) || 0))[0]).filter(Boolean)
    : []

  const data = nodes.map(n => {
    const prov = n.provenance || []
    const stepsOf = prov.map(p => p.step_id)
    const involved = sel > 0 && stepsOf.includes(sel)
    const hit = hits.size > 0 && stepsOf.some(id => hits.has(id))
    const dim = (sel > 0 && !involved) || (hits.size > 0 && !hit)
    // 种子 = 用户给的起点：给一圈金边，进图第一眼就知道从哪儿长出来的。
    const seed = stepsOf.includes(0)
    // 层号：-1 = 与起点不连通（⛔ 别写成「第 99 层」，那是假话）
    const layer = layered ? (layerOf.has(n.id) ? layerOf.get(n.id) : -1) : null
    const deg = Math.min(Number(n.degree) || 0, 4)
    // 层内按关系数微调（≤3.2），但**顶不到上一层的下限** ⇒ 大小仍只读作「第几层」。
    const size = layered
      ? (layer >= 0
          ? SIZE_BY_LAYER[Math.min(layer, SIZE_BY_LAYER.length - 1)] + deg * 0.8
          : 15 + deg * 0.8)
      : 16 + Math.min(Number(n.degree) || 0, 8) * 2.4
    const name = n.label || n.id
    return {
      id: n.id,
      name,
      category: catOf[n.type] != null ? catOf[n.type] : 0,
      symbolSize: size,
      _steps: stepsOf,
      // 🔴 带上 `row_ref`：点开节点要能看到**具体是哪一行**，⛔ 只报 step 号。
      _prov: prov.map(p => ({ step_id: p.step_id, row_ref: p.row_ref })),
      _type: n.type,
      _degree: n.degree,
      _depth: layer,
      itemStyle: {
        color: tokenColor((legend.value.nodes.find(t => t.key === n.type) || {}).token),
        opacity: dim ? 0.14 : 1,
        // 卡底色描边 + 轻投影：点从底上「浮起来」，而不是印在纸上的一个圆。
        borderColor: involved || seed ? '#f59e0b' : ink.surface,
        borderWidth: involved ? 2.5 : (seed ? 2 : 1.5),
        shadowBlur: dim ? 0 : 10,
        shadowColor: ink.shadow,
        shadowOffsetY: 2,
      },
      label: {
        show: !dim,
        fontSize: 11,
        color: ink.text,
        // 字底光晕 = 留白，线和点穿过文字时也读得清（⛔ 实心标签块：120 点上会糊成一墙）。
        textBorderColor: ink.halo,
        textBorderWidth: 2.5,
        formatter: () => shortLabel(name),
      },
    }
  })

  // 🔴 小图（边 ≤12）直接把关系名写在线上：几张点/边时不写，图看着就是一堆没名字的线；
  //    大图不写（会糊成一片），仍可在选中某步时只亮它那几条。
  const showEdgeLabels = edges.length <= 12
  const links = edges.map(e => {
    const prov = e.provenance || []
    const stepsOf = prov.map(p => p.step_id)
    const involved = sel > 0 && stepsOf.includes(sel)
    const hit = hits.size > 0 && stepsOf.some(id => hits.has(id))
    const dim = (sel > 0 && !involved) || (hits.size > 0 && !hit)
    const meta = kinds[e.kind] || {}
    return {
      source: e.source,          // 🔴 必须是节点 id，⛔ 名字（按名字连边会被静默丢弃）
      target: e.target,
      _steps: stepsOf,
      _prov: prov.map(p => ({ step_id: p.step_id, row_ref: p.row_ref })),
      _kind: e.kind,
      _attrs: e.attrs || {},
      _label: e.label || '',
      _meaning: e.meaning || '',
      lineStyle: {
        color: tokenColor(meta.token),
        width: involved ? 2.6 : 1.4,
        opacity: dim ? 0.08 : (e.kind === 'custom' ? 0.8 : 0.6),
        type: e.kind === 'custom' ? 'dashed' : 'solid',
        curveness: e.kind === 'calls' ? 0.14 : 0.02,
      },
      symbol: meta.directed ? ['none', 'arrow'] : ['none', 'none'],
      symbolSize: [0, 8],
      label: {
        show: involved || e.kind === 'custom' || showEdgeLabels,
        formatter: e.kind === 'custom' ? (e.label || '自定义') : (meta.label || e.kind),
        fontSize: 10,
        // 🔴 文字穿正文色、不穿 series 色：边的身份由线自己带，字染上色会与节点抢眼。
        color: involved ? ink.text : ink.muted,
        textBorderColor: ink.halo,
        textBorderWidth: 2,
        distance: 2,
        // 🔴 关系名一律横排：默认会沿边的角度旋转，竖着的字在力导向图里几乎读不出来。
        rotate: 0,
      },
    }
  })

  if (virtualRoot) {
    data.push({
      id: ROOT_ID,
      name: '本次研判',
      symbol: 'roundRect',
      symbolSize: [98, 34],
      _virtual: true,
      _steps: [],
      _prov: [],
      _type: '研判入口（非实体）',
      _degree: comps.length,
      itemStyle: {
        // 定值深灰底 + 近白字：深浅两套主题下都是「牌子」，⛔ 跟着 series 色走（会被当成一类实体）。
        color: '#334155',
        opacity: 0.95,
        borderColor: '#94a3b8',
        borderType: 'dashed',
        borderWidth: 1.5,
        shadowBlur: 12,
        shadowColor: ink.shadow,
        shadowOffsetY: 2,
      },
      label: {
        show: true, fontSize: 12, fontWeight: 600, color: '#f8fafc',
        position: 'inside',
      },
    })
    for (const node of rootTargets) {
      links.push({
        source: ROOT_ID,
        target: node.id,
        _virtual: true,
        _steps: [],
        _prov: [],
        _kind: '',
        _attrs: {},
        _label: '',
        _meaning: '',
        lineStyle: { color: ink.muted, width: 1.2, opacity: 0.42,
                     type: 'dashed', curveness: 0 },
        symbol: ['none', 'none'],
        symbolSize: [0, 0],
        label: { show: false },
      })
    }
  }

  const option = {
    tooltip: {
      confine: true,
      formatter: p => (p.dataType === 'node' ? nodeTip(p.data) : edgeTip(p.data)),
    },
    // 图例只用于说明颜色，⛔ 不做点击过滤（隐藏一类节点会让"图里少了一块"没有解释）。
    series: [{
      type: 'graph',
      layout: 'force',
      roam: true,
      draggable: true,
      categories: legend.value.nodes.map(n => ({ name: n.label })),
      data,
      links,
      // 🔴 `labelLayout.hideOverlap`：字**互相压住时自动藏**（点仍画）。没有它，120 点上
      //    标签会叠成一团黑；有它，图还是全的，只是字按空间让位（全文在悬浮/右栏）。
      // 🔴 `hideOverlap` **只给节点标签**。它对**边标签**同样生效，而边标签本来就自己限了量
      //    （只在边 ≤12、或选中某步 / 自定义边时写关系名）；再让它按空间让位，结果是
      //    **关系名被静默藏掉**（实测 3 点 2 边只画出 1 个、9 条边也只画出 1 个）——
      //    用户会以为"拖一下关系字就没了/不动了"。节点标签仍按空间让位，避免 120 点糊墙。
      labelLayout: p => (p.dataType === 'edge' ? null : { hideOverlap: true }),
      force: { repulsion: 230, edgeLength: [80, 160], gravity: 0.09 },
      emphasis: { focus: 'adjacency', lineStyle: { width: 3 } },
      lineStyle: { opacity: 0.65 },
      label: { position: 'bottom', distance: 3 },
    }],
  }
  mountGraph(graphEl.value, option, onGraphPick)
}

watch([showIsolated, renderAll], () => { if (graphEl.value) drawGraph() })

function esc(v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}
// 「来源」一行：#步号（行 具体值）。⛔ 只报步号 —— 那正是 P0 验收欠账。
function provText(prov) {
  const by = new Map()
  for (const p of prov || []) {
    const s = Number(p.step_id) || 0
    if (!by.has(s)) by.set(s, [])
    const r = p.row_ref == null ? '' : String(p.row_ref)
    if (r && !by.get(s).includes(r)) by.get(s).push(r)
  }
  return [...by.entries()].sort((a, b) => a[0] - b[0]).map(([s, refs]) => {
    if (!refs.length) return s === 0 ? '种子' : '#' + s
    const shown = refs.slice(0, 3).join('、') + (refs.length > 3 ? '…' : '')
    return (s === 0 ? '种子' : '#' + s) + '（行 ' + shown + '）'
  }).join('、')
}
function nodeTip(n) {
  if (n._virtual) {
    return '<b>本次研判</b><br>这是一个<b>画图用的起点，不是实体</b>：'
      + '图中 ' + esc(n._degree) + ' 组结果互不相连，虚线只是把它们挂在一起。'
      + '<br>组与组之间这次没有查到关系 —— 不算证据。'
  }
  const notes = provText(n._prov)
  // 圆大小就是这一行：0 = 起点（最大），数字越大离起点越远（越小）。
  const depth = n._depth == null ? ''
    : n._depth === 0 ? '<br>层级：起点（种子）'
    : n._depth > 0 ? '<br>层级：第 ' + esc(n._depth) + ' 层'
    : '<br>层级：与起点不连通（图上没有连回种子的关系）'
  return '<b>' + esc(n.name) + '</b><br>类型：' + esc(n._type)
    + '<br>关系数：' + esc(n._degree) + depth
    + (notes ? '<br>来源：' + esc(notes) : '')
}
function edgeTip(e) {
  if (e._virtual) {
    return '<b>分组归属</b><br>虚线不是查出来的关系：只表示这一组结果属于本次研判。'
  }
  const meta = legend.value.edges.find(x => x.key === e._kind) || {}
  const attrs = Object.keys(e._attrs || {})
  const notes = provText(e._prov)
  let s = '<b>' + esc(meta.label || e._kind) + '</b>'
  if (e._meaning) s += '<br>' + esc(e._meaning)
  if (attrs.length) s += '<br>' + attrs.map(k => esc(k) + '：' + esc(e._attrs[k])).join('；')
  if (notes) s += '<br>来源：' + esc(notes)
  return s
}

function onGraphPick(p) {
  const data = (p && p.data) || {}
  // 🔴 根是脚手架：点它不展开、不清空已选步骤（它没有 provenance，也没有来源行）。
  if (data._virtual) return
  const prov = data._prov || []
  const steps = prov.map(x => Number(x.step_id) || 0).filter(x => x > 0)
  if (!steps.length) {
    hitSteps.value = []
    pickedRefs.value = []
    return
  }
  // 🔴 双向：点图上的点/边 ⇒ 右栏那几步高亮（可能不止一步：合并过的节点有多条 provenance）。
  hitSteps.value = Array.from(new Set(steps))
  const first = hitSteps.value[0]
  selected.value = first
  // 点图上的点/边 ⇒ 详情直接开到它最早那一步：那里能**高亮具体行**。
  pickedRefs.value = prov.map(x => ({ step_id: Number(x.step_id) || 0, row_ref: x.row_ref }))
  drawer.value = first
  nextTick(drawGraph)
}

/** 取消聚焦：回到「全部一样亮」的初始状态（选中步 / 图上高亮 / 详情栏一起收）。
    🔴 关详情按钮**不走这里**（它只收详情栏、保留高亮）——两者是不同的动作。 */
function clearFocus() {
  selected.value = 0
  hitSteps.value = []
  pickedRefs.value = []
  drawer.value = 0
  if (graphEl.value) nextTick(drawGraph)
}

function pick(row) {
  selected.value = row.step_id
  hitSteps.value = []
  pickedRefs.value = []
  drawer.value = drawer.value === row.step_id ? 0 : row.step_id
  if (graph.value.nodes.length) nextTick(drawGraph)
}

/* ── 发起与中止 ─────────────────────────────────────────────────────── */

function seedPayload() {
  return seeds.value
    .map(s => ({ type: s.type, id: (s.id || '').trim() }))
    .filter(s => s.id)
}

async function run() {
  const q = question.value.trim()
  if (!q || state.value === 'running') return
  state.value = 'running'
  err.value = ''
  timeline.value = []
  graph.value = emptyGraph()
  legend.value = { nodes: [], edges: [] }
  summary.value = ''
  brief.value = ''
  requestId.value = ''
  termination.value = null
  stats.value = null
  scope.value = null
  clamped.value = null
  selected.value = 0
  hitSteps.value = []
  pickedRefs.value = []
  drawer.value = 0
  renderAll.value = false
  drawnCount.value = 0
  hiddenCount.value = 0
  hasRoot.value = false
  hasLayer.value = false
  runningNote.value = ''
  lastResultId = 0

  abortCtl = new AbortController()
  try {
    const resp = await fetch('/api/v1/entity-graph/query', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        question: q,
        seeds: seedPayload(),
        depth: depth.value === '' ? null : Number(depth.value),
        steps: steps.value === '' ? null : Number(steps.value),
      }),
      signal: abortCtl.signal,
    })
    /* 🔴 与 ChatView 同一条 401 口径：走 app.forceLogin()，⛔ 停在页面上读一句 HTTP 401。 */
    if (resp.status === 401) { app.forceLogin(); return }
    if (!resp.ok) {
      let detail = ''
      try { const ej = await resp.json(); detail = ej.detail || ej.error || '' } catch (e) { /* 非 JSON */ }
      err.value = detail || ('请求失败（HTTP ' + resp.status + '）')
      state.value = 'error'
      return
    }
    if (!resp.body) { err.value = '浏览器不支持流式响应。'; state.value = 'error'; return }

    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        try { handleEvent(JSON.parse(line.slice(6))) } catch (e) { /* 单帧坏不致命 */ }
      }
    }
    // 流断了但没收到 done：如实说，⛔ 把半张图当成"完成"。
    if (state.value === 'running') {
      state.value = 'done'
      termination.value = { reason: 'cancelled', message: '连接已断开，没有收到终止帧' }
    }
  } catch (e) {
    if (e && e.name === 'AbortError') {
      state.value = 'done'
      termination.value = { reason: 'cancelled', message: '你点了停止' }
    } else {
      err.value = '请求失败：' + ((e && e.message) || e)
      state.value = 'error'
    }
  } finally {
    abortCtl = null
    if (state.value === 'done' || state.value === 'error') nextTick(drawGraph)
  }
}

function stop() {
  if (abortCtl) abortCtl.abort()
  runningNote.value = '正在停止…'
}

// 取证摘要 = 后端 `done.brief` 原文；文件名带 request_id，便于与审计对账。
function downloadBrief() {
  if (!brief.value) return
  const stamp = requestId.value || new Date().toISOString().slice(0, 19).replace(/[:T]/g, '')
  const blob = new Blob([brief.value], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = '研判摘要-' + stamp + '.md'
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

onBeforeUnmount(() => {
  if (abortCtl) abortCtl.abort()
  if (graphEl.value) disposeGraph(graphEl.value)
})
</script>
