/* ── 对话屏数据图表渲染（**全仓唯一一份**）──────────────────────────────────
   把正文里的 ```chart 围栏**就地**画成 ECharts 图，并给每张图一个 PNG 下载按钮。

   ## 🔴🔴 这里**不建 option**

   围栏里只有列名映射（`{"type":"bar","x":"month","series":["cases"]}`），
   **没有数据**。option 是**服务端**用 `utils/chart_spec.build_option()` 从同一次 run
   最近一次 `sql_query` 的真实结果集里拼出来的，随 `done` 帧的 `charts`
   （`[{"src": 围栏源码, "option": {...}}]`）下来。

   ⛔ 别在这边拿 `option` 再去改数据、也别在这里重新解析围栏自己拼图 ——
   导出那条路（`utils/chart_render.py` → chromium）用的是**同一个** `build_option`。
   两份实现会各自漂，症状是「对话里的图和导出的图不是同一张」，而且**两边都不报错**。
   （同一条纪律见 `lib/mermaid.js` 里那句"⛔ 别再 npm 装一份"。）

   前端唯一允许动的键是 `backgroundColor`（见下面「深色主题」）——那是**配色**，
   不是数据。

   ## 🆕 地图（`type:"map"`）

   地图边界（几 MB 的 GeoJSON）**不进 option**：服务端在 option 里只放一个
   `_octoMap` 说明块（包键、注册用的地图名、未匹配清单）。这里在 `setOption`
   **之前**按包键去 `GET /api/v1/maps/{key}` 取边界并 `echarts.registerMap()`，
   再把 `_octoMap` 摘掉。⇒ 与导出那条路（`chart_render` 从磁盘读同一份包）
   用的是同一份数据，不会出现「对话里能看、PNG 里空白」。
   ⛔ 别在这边自己拼边界：缺哪个包就如实说缺，不画一张空地图充数。

   ## 为什么是"每次重新建"而不是像 mermaid 那样缓存重放

   `v-html` 会在**内容变化**时整个重设 `innerHTML`（Vue 对 `innerHTML` 不做语义比较），
   把画好的 canvas 抹掉。但两者的时序不同：
     · mermaid 那条是**流式期间**每个 token 都在重建 ⇒ 必须缓存 + 同步补回；
     · 这一条只在 `done` 之后才有 option（流式期间 `m.charts` 是空的）⇒
       重建只发生在「答案定稿」与「切换线程恢复」这两个瞬间。
   所以这里**不缓存**，扫到就（重新）建。少一层缓存 = 少一处"图和数据对不上"的缝。

   ## 深色主题

   `option` 里 `backgroundColor` 是 `#fff`（导出成 PNG 时要白底）。内联渲染时**必须
   改掉**，否则深色界面上会出现一块刺眼的白板 —— 这是本模块唯一一处对 option 的改写。
   配合 `echarts.init(el, 'dark')` 让文字/坐标轴跟着主题走。
   ⚠️ 本 SPA **没有运行时主题开关**（`data-theme` 只在页面加载时设一次，
   `index.html:9`）⇒ 不需要监听主题变化重画。
*/

/** 与门户/其余屏共用的一份（`main.py` 挂的 `/static`）。⛔ 别改成 CDN。 */
const SCRIPT_SRC = '/static/js/lib/echarts/echarts.min.js'

let _api = null        // echarts 实例
let _loading = null    // 加载中的 Promise（并发多张图只插一次 <script>）
/** 容器 → 已建立的图表实例（`resize` / 销毁用） */
const _charts = new WeakMap()

function isDark() {
  return document.documentElement.getAttribute('data-theme') === 'dark'
}

function load() {
  if (_api) return Promise.resolve(_api)
  if (_loading) return _loading
  _loading = new Promise((resolve, reject) => {
    const s = document.createElement('script')
    s.src = SCRIPT_SRC
    s.onload = () => {
      const e = window.echarts
      if (!e) { _loading = null; reject(new Error('echarts 未挂到 window')); return }
      _api = e
      resolve(e)
    }
    s.onerror = () => {
      // ⚠️ 失败要清 `_loading`，否则一次失败会把后续所有图**永久**钉死
      _loading = null
      reject(new Error('echarts 脚本加载失败：' + SCRIPT_SRC))
    }
    document.head.appendChild(s)
  })
  return _loading
}

/* ── 地图包 ───────────────────────────────────────────────────────────── */

/** 包键 → Promise<payload>。地图包是只读数据，一张屏上多张同城图只拉一次。 */
const _packs = new Map()
/** 已 registerMap 过的地图名（跨多张图复用同一个 echarts 实例）。 */
const _registered = new Set()

function mapMeta(option) {
  const m = option && option._octoMap
  return m && typeof m === 'object' && m.pack ? m : null
}

/** 交给 setOption 前摘掉说明块（ECharts 不认识 `_octoMap`）。 */
function chartOption(option) {
  const out = {}
  for (const k of Object.keys(option || {})) {
    if (!k.startsWith('_octo')) out[k] = option[k]
  }
  return out
}

function loadPack(key) {
  if (_packs.has(key)) return _packs.get(key)
  const p = fetch('/api/v1/maps/' + encodeURIComponent(key), { credentials: 'include' })
    .then(r => {
      if (!r.ok) throw new Error('地图包读取失败（HTTP ' + r.status + '）')
      return r.json()
    })
  _packs.set(key, p)
  // 失败不缓存：下次重画还有机会成功（与 `load()` 里清 `_loading` 同一个道理）
  p.catch(() => _packs.delete(key))
  return p
}

async function ensureMaps(api, meta) {
  if (!meta) return
  const pack = await loadPack(meta.pack)
  if (pack.towns && !_registered.has(meta.townMap)) {
    api.registerMap(meta.townMap, pack.towns)
    _registered.add(meta.townMap)
  }
  if (pack.districts && !_registered.has(meta.districtMap)) {
    api.registerMap(meta.districtMap, pack.districts)
    _registered.add(meta.districtMap)
  }
}

/** 地图图的说明条：未匹配 / 缺边界 / 重名 + ODbL 署名。⛔ 有一项说一项，不说"正常"。 */
function mapNoteText(meta) {
  if (!meta) return ''
  const bits = []
  if (meta.unmatched_total) {
    const names = (meta.unmatched || []).slice(0, 8).join('、')
    const more = meta.unmatched_total > (meta.unmatched || []).length ? ' 等' : ''
    bits.push('未匹配 ' + meta.unmatched_total + ' 个区域名：' + names + more + '（这些区域没有着色）')
  }
  if (meta.noBoundary_total) {
    const names = (meta.noBoundary || []).map(x => x.name).slice(0, 8).join('、')
    const more = meta.noBoundary_total > (meta.noBoundary || []).length ? ' 等' : ''
    bits.push(meta.noBoundary_total + ' 个单元缺少边界数据：' + names + more + '（边界包里没有这些单元）')
  }
  if (meta.ambiguous_total) {
    const names = (meta.ambiguous || []).slice(0, 8).join('、')
    const more = meta.ambiguous_total > (meta.ambiguous || []).length ? ' 等' : ''
    bits.push(meta.ambiguous_total + ' 个重名区域无法唯一对应：' + names + more)
  }
  if (meta.attribution) bits.push('边界数据 ' + meta.attribution)
  return bits.join('　')
}

function addMapNote(host, meta) {
  const text = mapNoteText(meta)
  if (!text || !host) return null
  const p = document.createElement('p')
  p.className = 'ech-mapnote'
  p.textContent = text
  host.appendChild(p)
  return p
}

/* ── DOM 换装 ─────────────────────────────────────────────────────────── */

/* 🔴🔴 围栏源码**必须归一**再比。
   服务端 `extract_specs` 取的是 `strip("\n")` 之后的文本（`chart_spec.py`），
   而 marked 渲染出的 `<code>` 文本**末尾带一个换行** —— 实测 marked 18：
   `<pre><code class="language-chart">{…}\n</code></pre>`。
   ⇒ 直接逐字比较**永远对不上**，症状是图静默退回围栏源码、**两侧都不报错**
   （服务端日志只说"构建成功"，检查也全绿）。2026-10-23 实测于本仓 `marked` 输出。 */
function norm(src) {
  return String(src == null ? '' : src).replace(/^\n+|\n+$/g, '')
}

function wrap(src) {
  const box = document.createElement('div')
  box.className = 'ech'
  box.setAttribute('data-ech-src', src)
  box.innerHTML =
    '<div class="ech-tools">' +
      '<button type="button" data-ech-act="png" title="下载为 PNG 图片">PNG</button>' +
    '</div><div class="ech-canvas"></div>'
  return box
}

/**
 * 扫出容器里**有 option 的** chart 围栏并就地换成图。
 *
 * @param el  挂指令的那个元素（`v-html` 的载体）
 * @param list 服务端给的 `[{src, option}]`；空/非数组 ⇒ 什么都不做（保留源码）
 */
function scan(el, list) {
  if (!Array.isArray(list) || !list.length) return
  const bySrc = new Map()
  for (const c of list) {
    if (c && typeof c.src === 'string' && c.option) bySrc.set(norm(c.src), c.option)
  }
  if (!bySrc.size) return
  for (const code of el.querySelectorAll('pre > code.language-chart')) {
    const src = norm(code.textContent)
    const option = bySrc.get(src)
    if (!option) continue          // 服务端说这张画不出来 ⇒ 保留围栏源码（诚实降级）
    const pre = code.parentElement
    if (!pre) continue
    const box = wrap(src)
    pre.replaceWith(box)
    void draw(box, option)
  }
}

async function draw(box, option) {
  let api
  try {
    api = await load()
  } catch (e) {
    // 脚本没加载出来：**保留空白框**并写明原因 —— 静默的空白比一句提示更让人费解
    console.warn('[chart]', e.message)
    const c = box.querySelector('.ech-canvas')
    if (c) c.textContent = '图表组件加载失败'
    return
  }
  // 异步回来时这一块可能已经被下一次 `v-html` 换掉了（脱离文档）⇒ 别往死节点里画
  if (!box.isConnected) return
  const canvas = box.querySelector('.ech-canvas')
  if (!canvas) return
  const meta = mapMeta(option)
  if (meta) {
    box.classList.add('has-map')
    try {
      await ensureMaps(api, meta)
    } catch (e) {
      // 地图边界没读到：⛔ 不 init 一张空图。空地图看起来像"这块区域没有数据"，
      // 而事实是"边界数据没装"，两者必须分清。
      console.warn('[chart] 地图包读取失败：', e)
      canvas.textContent = '地图数据读取失败：' + e.message
      return
    }
    if (!box.isConnected) return
  }
  try {
    const inst = api.init(canvas, isDark() ? 'dark' : null, { renderer: 'canvas' })
    // 🔴 唯一允许改写的键：见模块头「深色主题」
    inst.setOption({ ...chartOption(option), backgroundColor: 'transparent' })
    _charts.set(box, inst)
    if (meta) addMapNote(box, meta)
    // 侧栏折叠 / 窗口缩放都会改变容器宽度，不 resize 就是一张被裁掉的图
    if (!box.__echResize) {
      box.__echResize = () => { const i = _charts.get(box); if (i) i.resize() }
      window.addEventListener('resize', box.__echResize)
    }
  } catch (e) {
    console.warn('[chart] 渲染失败：', e)
    canvas.textContent = '图表渲染失败'
  }
}

/* ── 下载 ─────────────────────────────────────────────────────────────── */

function pageBg() {
  const v = getComputedStyle(document.documentElement)
    .getPropertyValue('--c-bg')
  return (v || '').trim() || '#fff'
}

function onClick(e) {
  const btn = e.target && e.target.closest && e.target.closest('[data-ech-act]')
  if (!btn) return
  const box = btn.closest('.ech')
  const inst = box && _charts.get(box)
  // ⛔ 不能让按钮**点了什么都不发生**：还没画出来时如实说一句
  if (!inst) { btn.title = '图表还没渲染好，请稍候'; return }
  // 出图用**页面底色**，⛔ 不用 transparent —— 深色主题下粘进白文档就是一片黑
  const url = inst.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: pageBg() })
  const a = document.createElement('a')
  a.href = url
  a.download = 'chart.png'
  document.body.appendChild(a)
  a.click()
  a.remove()
}

/* ── 指令 ─────────────────────────────────────────────────────────────── */

/** 与 `v-mermaid` 挂在**同一层**（`v-html` 的载体）。 */
export const vChart = {
  mounted(el, binding) {
    el.__echClick = onClick
    el.addEventListener('click', onClick)
    scan(el, binding.value)
  },
  // ⚠️ 指令的 `updated` 在 DOM patch **之后**跑 ⇒ 这时才看得到 `v-html` 换上的新内容
  updated(el, binding) {
    scan(el, binding.value)
  },
  unmounted(el) {
    // ⚠️ `_charts` 的键是**每张图的 box**（`.ech`），不是挂指令的那个 `el` ——
    // 全局监听也挂在 box 上 ⇒ 必须逐个扫掉，否则切线程后旧实例与监听一起泄漏。
    for (const box of el.querySelectorAll('.ech')) {
      const inst = _charts.get(box)
      if (inst) { inst.dispose(); _charts.delete(box) }
      if (box.__echResize) {
        window.removeEventListener('resize', box.__echResize)
        delete box.__echResize
      }
    }
    if (el.__echClick) {
      el.removeEventListener('click', el.__echClick)
      delete el.__echClick
    }
  },
}

/* ── 🆕 批 B：把**服务端给的** option 画进一个容器（报告向导的预览弹窗，第 4 个 Tab）。
   与上面 `draw()` 同一套规则：`option` 由服务端 `build_option` 拼好，这里⛔ 不改数据键，
   只改 `backgroundColor`（深色界面上不能是一块白板）；`echarts.init(el, 'dark')` 让字/轴跟主题。

   ⚠️ 返回的 dispose **必须**在关弹窗时调用：弹窗是 `Teleport` 出去的一次性节点，
   不 dispose 的话每次开关都留一个实例 + 一个 window 监听（切十几条候选就攒一串）。

   ⚠️ 这里**不缓存重放**（同 `draw()` 的理由）：option 换了就重建，少一层缓存少一处错缝。 */
export function mountOption(el, option) {
  let inst = null
  let onResize = null
  let note = null
  const meta = mapMeta(option)
  load().then(async api => {
    // 异步回来时弹窗可能已经关了（节点脱离文档）⇒ 别往死节点里画
    if (!el || !el.isConnected || !option) return
    if (meta) await ensureMaps(api, meta)
    if (!el.isConnected) return
    inst = api.init(el, isDark() ? 'dark' : null, { renderer: 'canvas' })
    inst.setOption({ ...chartOption(option), backgroundColor: 'transparent' })
    onResize = () => { if (inst) inst.resize() }
    window.addEventListener('resize', onResize)
    // 弹窗刚打开时容器宽度可能是 0（display 切换的同一帧）⇒ 再量一次
    requestAnimationFrame(() => { if (inst) inst.resize() })
    if (meta && el.parentElement) {
      note = addMapNote(el.parentElement, meta)
    }
  }).catch(e => {
    console.warn('[chart]', e.message)
    if (el) el.textContent = meta ? '地图数据读取失败：' + e.message : '图表组件加载失败'
  })
  return () => {
    if (onResize) window.removeEventListener('resize', onResize)
    if (note && note.parentElement) note.parentElement.removeChild(note)
    if (inst) { inst.dispose(); inst = null }
  }
}

/* ── 🆕 研判图谱：关系图（可点 + 可高亮；导出 PNG 走 `graphPng`）──────────────
   与上面 `mountOption` 的三处差别，每处都有理由：

   1. **实例复用**：选步 / 点节点会重画很多次（图例高亮是纯视觉），每次都
      `init` 一个新实例会攒 canvas 与监听。这里按容器缓存实例，只 `setOption`。
   2. **点击回调**：`series.type:"graph"` 的节点/边要能反查来源步骤（双向高亮）。
   3. **不缓存重放**：图本身**已经**是服务端 `ResultGraph` 的状态（`done.graph` /
      `graph_delta` 增量），这一层只把它映射成 ECharts 的 nodes/links。
      ⚠️ 与 `docs/entity-graph-p0-plan.md`「⛔ 不建结果缓存」一致：这里不保存历史图。

   🔴 `links.source/target` **必须是节点的 `id`**（ECharts 的 graph 系列按 id 连边；
   写名字会被静默丢弃 —— 术语关系图那条坑，见 `semantic-graph-landed`）。 */
const _graphs = new WeakMap()   // 容器 → { inst, onResize, onPick, data, sig }

/* 🔴 节点/边**同一批**重画时必须走 merge，`notMerge: true` 会把序列整个重建：
      · 力导向从**初始位置**重跑 ⇒ 用户点一步 / 切「显示未连接」，图就当场重排一次
        （实测 3 个点：merge 停在原位附近，notMerge 跳到一套完全不同的位置）；
      · 用户的缩放/平移也一起被复位（`zoom`/`center` 回到 option 里的默认值）。
   只有**节点 id 集合真的变了**（新增/换图）才 notMerge —— 那种情况本来就得重建。
   判据只比 id 与边的端点，**不比**样式：高亮/变暗改的正是样式，那恰恰是最不该重排的一次。 */
function graphSig(option) {
  const s = (option.series || [])[0] || {}
  const ids = (s.data || []).map(d => String(d.id)).sort().join(',')
  const ls = (s.links || [])
    .map(l => `${l.source}>${l.target}:${l._kind || ''}`).sort().join(',')
  return ids + '#' + ls
}

/* 🔴🔴 边标签必须从 ECharts 的 **LabelManager 里摘出来**（`disableLabelLayout`）。
   只要 series 上有 `labelLayout`（节点 `hideOverlap` 要它），管理器就会把所有带字的
   元素都收进名单，并给宿主 `setTextConfig({ local: false })` —— 标签从此按**全局
   坐标**摆放。节点标签每帧由宿主重算（`position` 在），**边标签没有 position**
   ⇒ 缩放 / 平移只动线不动字，而且**首帧就摆偏**（实测：`layout:'none'` 下字停在
   (140,127)、真中点 (114,119)）。
   标上 `disableLabelLayout` 之后边标签留在宿主坐标系里，自己跟着线走（实测四种
   动作：滚轮放大、拖拽平移、setOption 放大、复位 —— 字与线位移逐像素一致）。
   ⚠️ 名单在 `series:beforeupdate` 才重建 ⇒ 打标当帧还没生效，必须再渲染一帧
   （见 `mountGraph` 里那次 `setOption`）。节点标签仍归管理器管，`hideOverlap` 不受影响。 */
function _unmanageEdgeLabels(inst) {
  const s = inst.getModel().getSeriesByIndex(0)
  const ed = s && s.getEdgeData && s.getEdgeData()
  if (!ed) return 0
  let n = 0
  for (let i = 0; i < ed.count(); i++) {
    const el = ed.getItemGraphicEl(i)
    const t = el && el.getTextContent()
    if (t && !t.disableLabelLayout) { t.disableLabelLayout = true; n++ }
  }
  return n
}

export function mountGraph(el, option, onPick) {
  if (!el || !option) return
  load().then(api => {
    if (!el.isConnected) return
    let g = _graphs.get(el)
    if (!g) {
      const inst = api.init(el, isDark() ? 'dark' : null, { renderer: 'canvas' })
      const onResize = () => { if (inst) inst.resize() }
      window.addEventListener('resize', onResize)
      g = { inst, onResize, onPick: null, data: [], sig: '' }
      _graphs.set(el, g)
      inst.on('click', p => { if (g.onPick) g.onPick(p) })
      requestAnimationFrame(() => { if (inst) inst.resize() })
    }
    g.onPick = onPick
    // 查找要按名字/号码回查 dataIndex ⇒ 这里留一份**当前**的点（画什么就查什么）
    g.data = (option.series && option.series[0] && option.series[0].data) || []
    const sig = graphSig(option)
    const same = g.sig === sig
    g.sig = sig
    g.inst.setOption({ ...chartOption(option), backgroundColor: 'transparent' },
      { notMerge: !same })
    // 🔴 见 `_unmanageEdgeLabels`：打标当帧名单里还有边标签 ⇒ 再走一帧让管理器
    //    在「没有边标签」的名单上重摆一次（否则首帧的边标签还停在全局坐标上）。
    //    merge（⛔ notMerge）：力导向沿用当前位置，图不会重排。
    if (_unmanageEdgeLabels(g.inst)) {
      const z = Number(g.inst.getOption().series[0].zoom) || 1
      g.inst.setOption({ series: [{ zoom: z }] })
    }
  }).catch(e => {
    console.warn('[chart]', e.message)
    if (el) el.textContent = '图谱组件加载失败：' + e.message
  })
}

/* ── 🆕 图谱交互（缩放 / 复位 / 查找 / 存图）────────────────────────────
   🔴 这四个动作**只动视图**（`series.zoom` / `series.center` / `emphasis`），
   ⛔ 都不重建数据 —— 换一份 nodes/links 就重跑力导向、图会重排（见 `mountGraph` 上面那段）。
   两处屏（研判图谱页 + 对话内嵌卡）都走这一份，⛔ 在页面里各写一套。

   返回值统一：`false` = 图还没挂上（`load()` 是异步的）⇒ 调用方**如实说一句**
   "图还没画好"，⛔ 让按钮点了没反应（与上面 `onClick` 那条口径一致）。 */
function graphInst(el) {
  const g = el && _graphs.get(el)
  return g ? g.inst : null
}

/** 缩放：`factor` 是**倍数**（1.25 = 放大一档，0.8 = 缩小一档），叠到当前视图上。
    🔴 走 `series.zoom`（`setOption`）而**不是** `dispatchAction graphRoam`：
    那个 action 是 `update:'none'` —— 只把数字写进模型，一帧都不重画（实测：zoom
    从 1 变到 2.2，线/字位置一个像素没动），按钮等于没反应。 */
export function graphZoom(el, factor) {
  const inst = graphInst(el)
  if (!inst) return false
  const cur = Number(inst.getOption().series[0].zoom) || 1
  const next = Math.min(6, Math.max(0.25, cur * factor))
  inst.setOption({ series: [{ zoom: next }] })
  return true
}

/** 复位：缩放回 100% + 视图回到中心。**节点位置不动**（只重置视口变换）。 */
export function graphResetView(el) {
  const inst = graphInst(el)
  if (!inst) return false
  inst.setOption({ series: [{ zoom: 1, center: ['50%', '50%'] }] })
  return true
}

/** 查找：实体名 / 实体 id 的**不区分大小写子串**匹配，命中项高亮
    （`emphasis.focus:'adjacency'` 会自动把无关的点压暗）。
    ⚠️ 只做视图高亮，⛔ 过滤数据：图里一个点都不会消失（"图里少了一块"没有解释，
    与 `.eg-graph` 图例只说明颜色那条注释同一个理由）。
    返回 `{found, total}`；`null` = 图还没挂上。 */
export function graphFind(el, q) {
  const inst = graphInst(el)
  if (!inst) return null
  const g = _graphs.get(el)
  const data = (g && g.data) || []
  inst.dispatchAction({ type: 'downplay', seriesIndex: 0 })
  const s = String(q == null ? '' : q).trim().toLowerCase()
  if (!s) return { found: 0, total: data.length }
  const idx = []
  data.forEach((d, i) => {
    if (!d || d._virtual) return      // 虚根不是实体，不参与查找
    const name = String(d.name == null ? '' : d.name).toLowerCase()
    const id = String(d.id == null ? '' : d.id).toLowerCase()
    if (name.includes(s) || id.includes(s)) idx.push(i)
  })
  if (idx.length) inst.dispatchAction({ type: 'highlight', seriesIndex: 0, dataIndex: idx })
  return { found: idx.length, total: data.length }
}

/** 按 **id 精确** 高亮一批点（路径查询用）。
    ⚠️ 与 `graphFind` 分开：那个是名字/号码的**子串**匹配，用它找路径会把
    「137…」的点连同所有含这串数字的点一起点亮。返回 `{found}` / `null`（未挂载）。
    只高亮、⛔ 不删点：路径之外的点变暗但仍在图上（"少了一块"没有解释）。 */
export function graphHighlightIds(el, ids) {
  const inst = graphInst(el)
  if (!inst) return null
  const g = _graphs.get(el)
  const data = (g && g.data) || []
  inst.dispatchAction({ type: 'downplay', seriesIndex: 0 })
  const want = new Set((ids || []).map(String))
  const idx = []
  data.forEach((d, i) => {
    if (!d || d._virtual) return
    if (want.has(String(d.id))) idx.push(i)
  })
  if (idx.length) inst.dispatchAction({ type: 'highlight', seriesIndex: 0, dataIndex: idx })
  return { found: idx.length }
}

/** 收起查找高亮（复位视口不动 emphasis，两者是两个动作）。 */
export function graphClearFind(el) {
  const inst = graphInst(el)
  if (!inst) return false
  inst.dispatchAction({ type: 'downplay', seriesIndex: 0 })
  return true
}

/** 存成 PNG：与 `onClick` 同一条口径 —— 贴图用**页面底色**，⛔ transparent
    （深色主题下粘进白文档就是一片黑）。 */
export function graphPng(el, filename) {
  const inst = graphInst(el)
  if (!inst) return false
  const url = inst.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: pageBg() })
  const a = document.createElement('a')
  a.href = url
  a.download = filename || 'entity-graph.png'
  document.body.appendChild(a)
  a.click()
  a.remove()
  return true
}

/** 必须与 `mountGraph` 同生共死（卸载图谱屏时调用），否则实例与监听一起泄漏。 */
export function disposeGraph(el) {
  const g = el && _graphs.get(el)
  if (!g) return
  if (g.onResize) window.removeEventListener('resize', g.onResize)
  try { g.inst.dispose() } catch (e) { /* 已释放 */ }
  _graphs.delete(el)
}
