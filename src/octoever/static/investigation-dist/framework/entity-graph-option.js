/* ⚠️⚠️ 本文件是 `frontend-agent/src/lib/entity-graph-option.js` 的**逐字节拷贝**
 * （2026-11-28，静态研判壳「工作台」接真数据时引入）。它没有自己的判断：
 *
 *   - 改口径 ⇒ **改上游那份**，再拷过来。⛔ 别只改这一份 —— 那正是本文件抬头
 *     警告的"静默漂移"（对话里那张图少一条线，而两张图都画得出来）。
 *   - 静态壳退役（或并回 `agent-dist`）⇒ **删掉本文件**，别留着当第二真值。
 *
 * 能直接拷是因为它不碰 DOM、不认识 Vue：入参纯值、出参 ECharts option。
 */

/* 研判图谱的画布规格 —— **研判图谱页与对话内嵌卡共用这一份**。
 *
 * 为什么抽出来（P2-① 内嵌出图）：这张图的视觉口径是十几轮实测磨出来的
 * （边标签只在小图上写、`hideOverlap` 只给节点、圆按距种子跳数递减、
 * 多组互不相连时补一个虚线虚根、深浅两套令牌色）。两处各写一遍的失效形态是
 * **静默漂移**：对话里那张图少一条红线，而两种图都"能画出来"，没人会报错。
 *
 * ⛔ 本模块不碰 DOM、不认识 Vue：入参是纯值，出参是 ECharts option。
 *    挂载/销毁仍走 `lib/chart.js` 的 `mountGraph` / `disposeGraph`。
 */

/* 设计令牌名 → 色值。**只映射令牌，不映射词表**：kind / 类型清单由
   `query_started.legend` 下发（后端 `vocab.legend()` 是唯一真值）。
   新增一个 token 没在这里登记 ⇒ 用中性灰画，**不会漏画**。 */
export const TOKEN_COLOR = {
  rose: '#f43f5e', amber: '#f59e0b', blue: '#3b82f6', violet: '#8b5cf6',
  cyan: '#06b6d4', green: '#22c55e', slate: '#94a3b8', teal: '#14b8a6',
  indigo: '#6366f1',
}
/* 深色主题下的同一批令牌（亮档）。浅色那组**逐字节不动** ⇒ 浅色回归逐像素不变。
   🔴 深色卡底 `#132238` 上原色 blue 3.0 / slate 3.4 / violet 3.7 / teal 4.3 ⇒ 节点、图例、
   边标签全部压不住（ECharts 的 `dark` 主题只管字/轴，**不管 series 颜色**）。
   ⚠️ 键集合必须与 `TOKEN_COLOR` 完全一致：少一个就静默回落中性灰。 */
export const TOKEN_COLOR_DARK = {
  rose: '#f87171', amber: '#fbbf24', blue: '#60a5fa', violet: '#a78bfa',
  cyan: '#22d3ee', green: '#4ade80', slate: '#94a3b8', teal: '#2dd4bf',
  indigo: '#a5b4fc',
}
export const isDarkTheme = () => document.documentElement.getAttribute('data-theme') === 'dark'

/* 画布上的「墨色」：卡底 / 正文 / 次要文字 / 光晕底。⛔ 不要用 `var(--c-*)` ——
   ECharts 拿到的是字面量，`var()` 会被当成颜色名丢掉（canvas 里**静默变成黑色**，
   深色模式下这块就成了一坨黑字）。两套值都按主题给，和 series 色一样是硬编码档。 */
export const INK = {
  light: { surface: '#ffffff', text: '#1f2937', muted: '#64748b', halo: '#ffffff',
           shadow: 'rgba(15,23,42,0.16)', grid: 'rgba(100,116,139,0.16)' },
  dark: { surface: '#132238', text: '#dbe3ef', muted: '#94a3b8', halo: '#132238',
          shadow: 'rgba(0,0,0,0.5)', grid: 'rgba(148,163,184,0.14)' },
}
export const inkOf = () => (isDarkTheme() ? INK.dark : INK.light)

/** 图上文字最多 14 字：长案号 / 长账户名会把图撑成一团字，全文在悬浮与右栏里看。 */
export const shortLabel = s => {
  const t = String(s == null ? '' : s)
  return t.length > 14 ? t.slice(0, 14) + '…' : t
}

export const tokenColor = t =>
  (isDarkTheme() ? TOKEN_COLOR_DARK : TOKEN_COLOR)[t] || '#94a3b8'

/* 串并案（E6）组的描边色：**借用已有令牌**（不新造色档 —— 深浅两套已经各验过一遍）。
   组数超过令牌数时循环取色：色只表示「哪几笔算一组」，跨组色相同不会误读（组名在图例里）。
   🔴 只用于**描边**，节点填充仍是实体类型色 —— 否则同一个点属于两类时会被画成另一种实体。 */
export const CLUSTER_TOKENS = ['amber', 'cyan', 'violet', 'green', 'rose', 'blue', 'teal', 'indigo']
export const clusterColor = i => tokenColor(CLUSTER_TOKENS[i % CLUSTER_TOKENS.length])

/** 大图一次最多画多少个节点（力导向在 200 点上会卡）。 */
export const MAX_DRAWN = 120
/** 虚根节点 id。⛔ 与实体 id 同形（`type:value`），否则会撞上真节点。 */
export const ROOT_ID = '__query_root__'

/** 种子 = 用户的起点（`step_id === 0`）。种子永远显示，且画得最大。 */
export const isSeedNode = n => (n.provenance || []).some(p => Number(p.step_id) === 0)

/* 连通分量（只按**画出来的**点/边算）。用于判断要不要补「本次研判」虚根。 */
export function graphComponents(nodes, edges) {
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

/** 悬浮提示。`legend` 只用来把边 kind 翻成人话（⛔ 本模块不内置词表）。
 *  节点标签（E5）：`_labels` 里带的是**实测值 + 阈值 + 单位 + 口径**，直接来自
 *  `done.labels.hits`（⛔ 不在这里按名字反查、也不在这里另算）。 */
export function makeTips(legend, clusterOf, mergeOf) {
  const nodeTip = n => {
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
    const ls = (n._labels || []).map(l =>
      '<br><b>' + esc(l.label) + '</b>：' + esc(l.value) + ' ' + esc(l.unit)
      + '（阈值 ≥' + esc(l.threshold) + '）'
      + (l.rule ? '<br><span style="opacity:.75">口径：' + esc(l.rule) + '</span>' : ''))
      .join('')
    // 串并案（E6）：一个实体可以同属多组 ⇒ 逐组列出，⛔ 只报「第一组」。
    // 组的判据（跨 ≥2 起案件、只走身份关系）由后端 `cluster.py` 决定，这里只显示。
    const cs = ((clusterOf && clusterOf.get(n.id)) || [])
      .map(c => '<br><b>串并案</b>：' + esc(c.label) + '（与 ' + esc(c.others)
        + ' 个实体同组）').join('')
    // 实体归一（E7）：逐条列出候选规则，⛔ 不下发证件号/号码原文（后端也不下发）。
    const ms = ((mergeOf && mergeOf.get(n.id)) || [])
      .map(m => '<br><b>归一候选</b>：' + esc(m.label)
        + '（与 ' + esc(m.other) + ' 疑似同一人）').join('')
    return '<b>' + esc(n.name) + '</b><br>类型：' + esc(n._type)
      + '<br>关系数：' + esc(n._degree) + depth
      + (ls || '') + cs + ms + (notes ? '<br>来源：' + esc(notes) : '')
  }
  const edgeTip = e => {
    if (e._virtual) {
      return '<b>分组归属</b><br>虚线不是查出来的关系：只表示这一组结果属于本次研判。'
    }
    const meta = ((legend && legend.edges) || []).find(x => x.key === e._kind) || {}
    const attrs = Object.keys(e._attrs || {})
    const notes = provText(e._prov)
    let s = '<b>' + esc(meta.label || e._kind) + '</b>'
    if (e._meaning) s += '<br>' + esc(e._meaning)
    // 🔴 单位必须跟着走：只说"1200"会让用户拿它和别的关系的量去比。
    if (e._strength) {
      s += '<br>强度：' + esc(e._strength.value) + ' ' + esc(e._strength.unit)
        + '（' + esc(e._strength.attr) + '）'
    }
    if (attrs.length) s += '<br>' + attrs.map(k => esc(TIME_ATTR_LABEL[k] || k) + '：'
      + esc(k === 'first_t' || k === 'last_t' ? fmtGraphTime(e._attrs[k]) : e._attrs[k])).join('；')
    if (notes) s += '<br>来源：' + esc(notes)
    return s
  }
  return { nodeTip, edgeTip }
}

/* ── 🆕 A2 时间维度：边上的「首次 / 最近」时间 ─────────────────────────────
   时间**只在边上**（`attrs.first_t` / `last_t`，后端对同一对关系取 min/max）。
   🔴 区间重叠 ≠ 窗口内确有事件：边上只有首末两个时间，没有逐笔明细。
   ⛔ 没有时间的关系不能被当成「窗外」——未知 ≠ 没有。 */
const TIME_ATTR_LABEL = { first_t: '首次', last_t: '最近' }

export function parseGraphTime(v) {
  if (v == null || v === '') return null
  if (v instanceof Date) return Number.isNaN(v.getTime()) ? null : v.getTime()
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  // MySQL / 手写字符串多为 `2026-01-01 00:15:15`，部分浏览器只认 `T`。
  const s = String(v).trim().replace(' ', 'T')
  const t = Date.parse(s)
  return Number.isFinite(t) ? t : null
}

/** 一条边的时间区间；只有一端时当**点**处理。没有任何时间 ⇒ `null`。 */
export function edgeTimeSpan(e) {
  const a = (e && e.attrs) || {}
  const f = parseGraphTime(a.first_t)
  const l = parseGraphTime(a.last_t)
  if (f == null && l == null) return null
  const start = f == null ? l : f
  const end = l == null ? f : l
  return start <= end ? { start, end } : { start: end, end: start }
}

/** 当前结果图里所有带时间边的总区间（毫秒）；一条都没有 ⇒ `null`。 */
export function graphTimeBounds(graph) {
  let lo = null
  let hi = null
  const all = ((graph && graph.edges) || []).concat((graph && graph.custom_edges) || [])
  for (const e of all) {
    const sp = edgeTimeSpan(e)
    if (!sp) continue
    if (lo == null || sp.start < lo) lo = sp.start
    if (hi == null || sp.end > hi) hi = sp.end
  }
  return lo == null ? null : { lo, hi }
}

function fmtGraphTime(v) {
  const t = parseGraphTime(v)
  if (t == null) return v
  const d = new Date(t)
  const p = n => String(n).padStart(2, '0')
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate())
    + ' ' + p(d.getHours()) + ':' + p(d.getMinutes())
}

/**
 * 把一次研判的结果图变成 ECharts option（外加「画了多少 / 藏了多少」）。
 *
 * @param {object} p
 * @param {object} p.graph       `done.graph`（nodes / edges / custom_edges）
 * @param {object} p.legend      `query_started.legend`（nodes / edges 两张表）
 * @param {number} p.selected    选中的步号（0 = 没选）
 * @param {array}  p.hitSteps    图上命中的步号
 * @param {boolean} p.showIsolated 是否显示 0 度（没有边接回主图）的实体
 * @param {boolean} p.renderAll  是否无视 `maxDrawn` 画全量
 * @param {number} p.maxDrawn
 * @param {array}  p.labelHits  `done.labels.hits` 按节点分组后的 `{node_id: [hit]}`，
 *                              命中值/阈值/单位/口径全由后端给（⛔ 前端不算）
 * @param {array}  p.activeLabels 勾选的标签 key（空 = 不按标签聚焦）
 * @param {array}  p.clusters   `done.clusters.clusters`（串并案组；空 = 不画组）
 * @param {string} p.activeCluster 选中的组 id（空 = 不按组聚焦）
 * @returns {{option:object, drawnCount:number, hiddenCount:number,
 *            hasRoot:boolean, hasLayer:boolean}}
 */
export function buildGraphOption({
  graph, legend, selected = 0, hitSteps = [], showIsolated = false,
  renderAll = false, maxDrawn = MAX_DRAWN, labelHits = {}, activeLabels = [],
  clusters = [], activeCluster = '', merges = [], activeMerge = '',
  timeWindow = null, showEdgeNames = false,
}) {
  const lg = legend || { nodes: [], edges: [] }
  const allNodes = (graph && graph.nodes) || []
  const allEdges = [...((graph && graph.edges) || []), ...((graph && graph.custom_edges) || [])]
  // 0 度 = 没有边接回主图。种子永远显示（否则起点都没了）。
  // 全部都是 0 度（比如没给种子）时回落显示全量，⛔ 别画出一张空图。
  const kept = showIsolated
    ? allNodes
    : allNodes.filter(n => Number(n.degree) > 0 || isSeedNode(n))
  const pool = kept.length ? kept : allNodes
  const sel0 = selected
  const hit0 = new Set(hitSteps)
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
  const nodes = renderAll ? ordered : ordered.slice(0, maxDrawn)
  const drawnCount = nodes.length
  const hiddenCount = ordered.length - nodes.length
  const ids = new Set(nodes.map(n => n.id))
  const edges = allEdges.filter(e => ids.has(e.source) && ids.has(e.target))
  // 🆕 A2 时间窗：逐边判「完全在窗内 / 跨窗 / 窗外 / 无时间」。
  // 🔴 只变暗 ⛔ 不删：删掉的点与线没有解释。⛔ 无时间的边当窗外（未知 ≠ 没有）。
  const win = timeWindow && Number.isFinite(timeWindow.lo) && Number.isFinite(timeWindow.hi)
    && timeWindow.lo <= timeWindow.hi ? timeWindow : null
  const edgeSpan = new Map()
  let timeStats = null
  const nodeTimeSpans = new Map()
  if (win) {
    timeStats = { inside: 0, crossing: 0, outside: 0, untimed: 0 }
    for (const e of edges) {
      const sp = edgeTimeSpan(e)
      edgeSpan.set(e, sp)
      if (!sp) { timeStats.untimed++; continue }
      if (sp.end < win.lo || sp.start > win.hi) timeStats.outside++
      else if (sp.start >= win.lo && sp.end <= win.hi) timeStats.inside++
      else timeStats.crossing++
      for (const id of [e.source, e.target]) {
        if (!nodeTimeSpans.has(id)) nodeTimeSpans.set(id, [])
        nodeTimeSpans.get(id).push(sp)
      }
    }
  }
  const nodeOutsideTime = id => {
    const spans = nodeTimeSpans.get(id)
    if (!win || !spans || !spans.length) return false
    return spans.every(sp => sp.end < win.lo || sp.start > win.hi)
  }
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
  const SIZE_BY_LAYER = [36, 28, 22, 17]
  const catOf = {}
  ;(lg.nodes || []).forEach((n, i) => { catOf[n.key] = i })
  const sel = selected
  const hits = new Set(hitSteps)
  const kinds = {}
  ;(lg.edges || []).forEach(e => { kinds[e.key] = e })
  // 当前主题的墨色：卡底（节点描边/字的光晕底）、正文、次要文字、投影。
  const ink = inkOf()
  // 🔴 互不相连时补一个**非实体**的根：每组只挂一根虚线过去（代表 = 该组关系数最多的点）。
  //    ⛔ 只有一组时不补（有天然中心，补了反而多一层假结构）。
  const comps = graphComponents(nodes, edges)
  const virtualRoot = comps.length > 1
  const rootTargets = virtualRoot
    ? comps.map(comp => [...comp].sort((a, b) =>
        (Number(b.degree) || 0) - (Number(a.degree) || 0))[0]).filter(Boolean)
    : []

  const labelFocus = new Set(activeLabels)
  // 串并案（E6）：`done.clusters.clusters`。组与成员全由后端 `cluster.py` 判定
  // （跨 ≥2 起案件、只走身份关系），⛔ 前端不在这里重算。
  // 🔴 一个实体可以同时属于多组：着色取**第一组**（后端已按案件数降序排好），
  //    悬浮与图例里列出**全部**所属组。
  const clusterList = Array.isArray(clusters) ? clusters : []
  const clusterOf = new Map()
  clusterList.forEach((c, i) => {
    const ids = c.nodes || []
    for (const id of ids) {
      if (!clusterOf.has(id)) clusterOf.set(id, [])
      clusterOf.get(id).push({
        idx: i, id: c.id, label: c.label, cases: (c.cases || []).length,
        others: Math.max(0, ids.length - 1),
      })
    }
  })
  // 勾了组 ⇒ 不属于该组的点变暗（⛔ 不从图上删：消失的点没有解释）。
  const activeIds = activeCluster
    ? new Set((clusterList.find(c => c.id === activeCluster) || {}).nodes || [])
    : null
  const clusterFocus = !!activeCluster
  // 实体归一（E7）：`done.merges.candidates`。🔴 只是候选，**⛔ 不改图**：
  // 节点 id / 边 / 计数一个都不动，只描边 + 悬浮里说明（确认/驳回在面板里留痕）。
  const mergeList = Array.isArray(merges) ? merges : []
  const mergeOf = new Map()
  for (const m of mergeList) {
    const ids = m.node_ids || []
    for (const id of ids) {
      if (!mergeOf.has(id)) mergeOf.set(id, [])
      mergeOf.get(id).push({ id: m.id, rule: m.rule, label: m.label || m.rule,
                             other: Math.max(0, ids.length - 1) })
    }
  }
  const activeMergeIds = activeMerge
    ? new Set((mergeList.find(m => m.id === activeMerge) || {}).node_ids || [])
    : null
  const mergeFocus = !!activeMerge
  // 标签徽标：命中值/阈值全由 `done.labels` 下发。🔴 徽标是**追加一行字**，
  // ⛔ 不改节点名（名字是实体主称呼）、⛔ 不拿 emoji 当图标（深浅两套主题都得可读）。
  const badgeRich = {
    color: isDarkTheme() ? '#fbbf24' : '#b45309',
    backgroundColor: isDarkTheme() ? 'rgba(251,191,36,0.16)' : 'rgba(245,158,11,0.16)',
    fontSize: 9, lineHeight: 13, padding: [1, 3], borderRadius: 3,
  }
  const data = nodes.map(n => {
    const prov = n.provenance || []
    const stepsOf = prov.map(p => p.step_id)
    const involved = sel > 0 && stepsOf.includes(sel)
    const hit = hits.size > 0 && stepsOf.some(id => hits.has(id))
    const mine = labelHits[n.id] || []
    // 勾了标签 ⇒ 没中这些标签的点变暗（⛔ 不从图上删：消失的点没有解释）。
    const labelDim = labelFocus.size > 0
      && !mine.some(l => labelFocus.has(l.key))
    const groups = clusterOf.get(n.id) || []
    const clusterDim = clusterFocus && !(activeIds && activeIds.has(n.id))
    const mine_m = mergeOf.get(n.id) || []
    const mergeDim = mergeFocus && !(activeMergeIds && activeMergeIds.has(n.id))
    const focusesMerge = mergeFocus && activeMergeIds && activeMergeIds.has(n.id)
    const dim = (sel > 0 && !involved) || (hits.size > 0 && !hit)
      || labelDim || clusterDim || mergeDim || nodeOutsideTime(n.id)
    // 有组时描边 = 组色（填充仍按实体类型）：一眼看出「这几笔是一组的」。
    const cIdx = groups.length ? groups[0].idx : -1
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
      // 悬浮里展示的标签明细（值/阈值/单位/口径）。
      _labels: mine,
      // 悬浮里的串并案归属（可多组）。
      _clusters: groups,
      // 悬浮里的归一候选（可多条规则指向同一对）。
      _merges: mine_m,
      itemStyle: {
        color: tokenColor((lg.nodes.find(t => t.key === n.type) || {}).token),
        opacity: dim ? 0.14 : 1,
        // 卡底色描边 + 轻投影：点从底上「浮起来」，而不是印在纸上的一个圆。
        // 高亮（选中步 / 种子）的金边优先于组色：那是「当前在看什么」，比分组更临时也更要紧。
        borderColor: focusesMerge ? tokenColor('violet')
          : involved || seed ? '#f59e0b'
            : (cIdx >= 0 ? clusterColor(cIdx) : ink.surface),
        borderWidth: focusesMerge ? 3 : (involved ? 2.5 : (seed ? 2 : (cIdx >= 0 ? 2.5 : 1.5))),
        // 归一候选画**虚线描边**：与串并案的实线组色叠在一起也不混淆（那是两回事）。
        borderType: mine_m.length ? 'dashed' : 'solid',
        shadowBlur: dim ? 0 : 10,
        shadowColor: focusesMerge ? tokenColor('violet') : ink.shadow,
        shadowOffsetY: 2,
      },
      label: {
        show: !dim,
        fontSize: 11,
        color: ink.text,
        // 字底光晕 = 留白，线和点穿过文字时也读得清（⛔ 实心标签块：120 点上会糊成一墙）。
        textBorderColor: ink.halo,
        textBorderWidth: 2.5,
        // 标签徽标另起一行、小一号字：读得出「这个点被标了什么」，又不压住点本身。
        formatter: () => (mine.length
          ? shortLabel(name) + '\n{lg|' + mine.map(l => l.label).join('·') + '}'
          : shortLabel(name)),
        ...(mine.length ? { rich: { lg: badgeRich } } : {}),
      },
    }
  })

  // 🔴 小图（边 ≤12）直接把关系名写在线上：几张点/边时不写，图看着就是一堆没名字的线；
  //    大图默认不写（会糊成一片），仍可在选中某步时只亮它那几条。
  //    `showEdgeNames` 是**调用方显式要求全写**（研判壳的「全部关系名」开关）——
  //    🔴 默认 false ⇒ 对话内嵌卡逐字节保持原口径；研判壳自己传 true。
  const showEdgeLabels = edges.length <= 12
  // 🔴 边宽 = **同一种关系内**的量级（sqrt 缩放）。跨 kind **不可比**：金额 / 次数 /
  //    分数不是一把尺子。没带 `strength` 的边画基础宽度 —— 那是「没这个量」，⛔ 不是「量小」。
  const strengthScale = new Map()
  for (const e of edges) {
    if (!e.strength || typeof e.strength.value !== 'number') continue
    const cur = strengthScale.get(e.kind) || { min: Infinity, max: -Infinity }
    cur.min = Math.min(cur.min, e.strength.value)
    cur.max = Math.max(cur.max, e.strength.value)
    strengthScale.set(e.kind, cur)
  }
  const BASE_W = 1.4
  const MAX_W = 3.6
  const edgeWidth = e => {
    const s = e.strength
    if (!s || typeof s.value !== 'number') return BASE_W
    const r = strengthScale.get(e.kind)
    if (!r || !Number.isFinite(r.min) || !Number.isFinite(r.max)) return BASE_W
    if (r.max <= r.min) return (BASE_W + MAX_W) / 2
    const lo = Math.sqrt(Math.max(0, r.min))
    const hi = Math.sqrt(Math.max(0, r.max))
    const v = Math.sqrt(Math.max(0, s.value))
    const t = hi > lo ? (v - lo) / (hi - lo) : 0.5
    return BASE_W + (MAX_W - BASE_W) * Math.min(1, Math.max(0, t))
  }
  const links = edges.map(e => {
    const prov = e.provenance || []
    const stepsOf = prov.map(p => p.step_id)
    const involved = sel > 0 && stepsOf.includes(sel)
    const hit = hits.size > 0 && stepsOf.some(id => hits.has(id))
    const dim = (sel > 0 && !involved) || (hits.size > 0 && !hit)
    const sp = edgeSpan.get(e)
    const outsideTime = !!(win && sp && (sp.end < win.lo || sp.start > win.hi))
    const meta = kinds[e.kind] || {}
    return {
      source: e.source,          // 🔴 必须是节点 id，⛔ 名字（按名字连边会被静默丢弃）
      target: e.target,
      _steps: stepsOf,
      _prov: prov.map(p => ({ step_id: p.step_id, row_ref: p.row_ref })),
      _kind: e.kind,
      _attrs: e.attrs || {},
      _strength: e.strength || null,
      _label: e.label || '',
      _meaning: e.meaning || '',
      lineStyle: {
        color: tokenColor(meta.token),
        // 选中某步时该步的边再粗一档，但**仍以同种关系内的量级为底**。
        width: involved ? Math.max(2.6, edgeWidth(e) + 1.0) : edgeWidth(e),
        opacity: (dim || outsideTime) ? 0.08 : (e.kind === 'custom' ? 0.8 : 0.6),
        type: e.kind === 'custom' ? 'dashed' : 'solid',
        curveness: e.kind === 'calls' ? 0.14 : 0.02,
      },
      symbol: meta.directed ? ['none', 'arrow'] : ['none', 'none'],
      symbolSize: [0, 8],
      label: {
        show: involved || e.kind === 'custom' || showEdgeNames || showEdgeLabels,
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

  const { nodeTip, edgeTip } = makeTips(lg, clusterOf, mergeOf)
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
      categories: (lg.nodes || []).map(n => ({ name: n.label })),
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
  return { option, drawnCount, hiddenCount, hasRoot: virtualRoot, hasLayer: layered, timeStats }
}
