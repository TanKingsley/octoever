/* ── 层内站点自适应分页（v0.75 卡片 / v0.76b 表格）──────────────────────────
   站点档案「进文件夹」那一层：站点一多就得滚着找。这里按**实测容器**算一页放几张几行，
   行高按屏幕尺寸反推，**换页栏永远贴在视口底部**，正常情况整页不出现滚动条。
   条数口径两个视图**不同**：卡片侧「按容量铺满」（不传 `target`）、表格侧「每页目标 10 条」
   （传 `TARGET_PAGE_SIZE`）—— 见各自的注释。末页没铺满就空着，不逐页重算行高去填。
   两个视图（卡片 `.ds-card-view` / 表格 `.ds-table-view`）各起一个实例，靠 `table` 开关分派。

   为什么是「量 DOM」而不是「按断点写死」：
   `.ds-card-grid` 的列宽有两档（>1024px 视口是 `minmax(320px,1fr)`，≤1024px 是 280px），
   在 JS 里抄一遍这两个数就是第二份事实源 —— 改 CSS 忘了改 JS，列数就悄悄算错。
   直接读 `getComputedStyle(grid).gridTemplateColumns` 数轨道，CSS 改了两边自动一致。
   卡高同理取**实测**：站点卡的标签行会折行，卡高有 ~30px 浮动，写死必然算漏一行。

   注意本模块**不镜像任何断点、不读任何配置**，只做「量出来 → 除一下」。 */

import { ref, onMounted, onUnmounted, watch, nextTick } from 'vue'

/* 与 .ds-card-grid 的 gap 同值 —— 这是本文件唯一一处「抄来的数」。
   写死它是因为 gap 不参与列数/行数的整数关系判定，CSS 改了最多让页高差 16px，
   而读取 grid gap 需要 getComputedStyle 再解析，性价比不值。 */
export const GRID_GAP = 16
/* 换页栏占走的纵向空间：换页栏 41 + 上边距 12 + `.main-body` 下内边距 12 = 65，取 68 留点余量。
   从可用高里先扣掉，换页栏才不会被顶到屏幕外、也不会因为差 2px 顶出一条滚动条
   （实测 64 时 1280×800 正好多出一条 2px 的滚动条）。 */
export const PAGER_RESERVE = 68
/* 单页最多几行：4K 竖屏下不设上限会一次渲染几十张卡，白烧渲染与内存 */
export const MAX_ROWS = 8
/* 表格视图的每页**目标条数**（卡片视图不传 target，见下）。

   ⚠️ 2026-09-14 **口径变更**：卡片侧改成「按容量铺满」。原先卡片与表格共用这个 10，代价是
   两处留白 —— ① 10 不是列数的整倍数时末行空着（1680 四列 = 4+4+2 空 2 格、2560 六列 = 6+4
   空 2 格）；② 行高被 `MAX_STRETCH` 卡住，5 列时 10 张只占 2 行 468px 而可用 863px，剩 395px
   死区。用户拍板「首要的应该是页面铺满」，于是卡片实例不再传 target（缺省 0 → `pageSize`
   就等于容量）。**表格侧维持 10** —— 两个视图本来就是各起一个实例，互不影响。

   仍然成立的那条铁律：🔴 **行高只由屏幕尺寸决定，不许逐页重算**。早先按「这一页实际画几行」
   摊行高，结果是同一个屏幕尺寸下第 1 页 3 行算出行高 69、第 2 页 2 行算出 78，两页不一样高
   —— 用户否掉。现在分母恒为 `pageRows = ceil(pageSize / cols)`（整页画满的行数），与这一页
   有几张无关。**末页没铺满就空着**。

   表格屏幕装不下 10 行时**退让**（`pageSize = min(10, 容量)`）而不是硬塞：行高有内容撑出来的
   下限，硬来只会出滚动条把换页栏顶走。退让之后条数由容量决定，那种情况交给 slicePage 均分。 */
export const TARGET_PAGE_SIZE = 10
/* 卡高量不出来时的兜底（站点卡的典型高度量级） */
const FALLBACK_CARD_H = 320
/* 首帧兜底：`onMounted` 里同步量一次就会改掉它，用户看不到这个值。
   卡片实例（target 0）的量在量出来之前是未知的，拿表格的那个 10 当第一帧的猜测即可。 */
const FALLBACK_PAGE_SIZE = TARGET_PAGE_SIZE
/* 指标行（4 张卡）的兜底高 + 下边距 —— 实测 1440×900 是 99 + 16。只在从来没量到过时用 */
const FALLBACK_METRICS_H = 115
/* 卡片拉伸上限：行高超过自然卡高太多时不再拉满，宁可底下留条缝 —— 把 248px 的卡拉到
   300+ 只会让卡内多出一大片空白，比一条 40px 的空隙更难看。 */
export const MAX_STRETCH = 1.25

/* 网格实际有几列。传 `gridTemplateColumns` 的 computed 值（如 "405.3px 405.3px 405.3px"）。
   隐藏/未布局时该值是 "none" → 按 1 列算，调用方另有 offsetHeight 判空兜住。 */
export function trackCount(templateColumns) {
  const s = String(templateColumns == null ? '' : templateColumns).trim()
  if (!s || s === 'none') return 1
  return s.split(/\s+/).length
}

/* 纯计算：可用高 → { 容量, 每页张数, 整页行数, 行高 }。`gridTop` = 第一个条目顶边距滚动容器
   顶边的距离（即指标行 + 工具栏 + 面包屑这些「网格上方常驻内容」的总高；表格里再算上表头）。

   **三个「行数」别搞混**（这是本文件最容易算错的地方）：
     `rows`      = 可用高**容量**能排下的行数（物理上限）
     `pageSize`  = 一页放几张 = `min(target, cols × rows)`，target 缺省 0 → 就等于容量
     `pageRows`  = `ceil(pageSize / cols)` = **整页画满时的行数** ≤ rows
   行高按 `pageRows` 摊，理由见 `TARGET_PAGE_SIZE` 注释第 2 条：分母只能是屏幕尺寸的函数，
   不能是「这一页实际几张」。

   `rowH` 是**反推**出来的：既然整页要铺 pageRows 行，每行就摊 avail/pageRows。
   调用方把它写成 `grid-auto-rows: minmax(rowH, auto)`，卡片跟着行高长高。
   **只放大不缩小**：卡内内容撑不下时 minmax 的 auto 会兜住，绝不把内容压出卡外。 */
export function gridPlan({ viewH, gridTop, cardH, cols, gap = GRID_GAP, reserve = PAGER_RESERVE,
                           maxRows = MAX_ROWS, maxStretch = MAX_STRETCH, target = 0 }) {
  const c = Math.max(1, Math.floor(cols) || 1)
  const h = Number(cardH) > 0 ? Number(cardH) : FALLBACK_CARD_H
  const avail = Number(viewH) - Number(gridTop) - reserve
  const t = Math.floor(Number(target) || 0)
  const cap = (r) => c * r
  const size = (capacity) => (t > 0 ? Math.min(t, capacity) : capacity)
  /* 量不到高度（未布局/视口极窄）→ 至少一行，行高维持自然卡高 */
  if (!(avail > 0)) {
    const ps = size(c)
    return { cols: c, rows: 1, capacity: c, pageSize: ps, pageRows: Math.ceil(ps / c), rowH: Math.floor(h) }
  }
  const pitch = h + gap
  const rows = Math.min(maxRows, Math.max(1, Math.floor((avail + gap) / pitch)))
  const capacity = cap(rows)
  const pageSize = size(capacity)
  /* 整页画满的行数。pageSize ≤ capacity = cols×rows ⇒ pageRows ≤ rows，行高恒不溢出。 */
  const pageRows = Math.ceil(pageSize / c)
  /* N 行共占 N 个行高 + (N-1) 个间距 = avail → rowH = (avail - (N-1)×gap) / N。
     行数 ≥ 2 时反推值必然 ≥ 卡高（两行成立要求 avail ≥ 2h+gap），会掉到卡高以下的
     只有「只放得下一行、而可用高还没卡高」那一种 —— 那时 max 把它兜回自然卡高，
     网格照旧能滚，不为了凑高度把卡内内容压出边界。 */
  const stretch = (avail - (pageRows - 1) * gap) / pageRows
  /* 向下取整而不是四舍五入：rowH 是「最多能给多少」，进位会在每一行上多占 1px，
     两行就顶出一条滚动条（实测 1280×800 差 2px 顶出来了，正好等于两行的进位）。 */
  const rowH = Math.floor(Math.max(h, Math.min(stretch, h * maxStretch)))
  return { cols: c, rows, capacity, pageSize, pageRows, rowH }
}

/* 只要每页张数的调用方（含单测）走这个薄壳 */
export function pageSizeFor(opts) {
  return gridPlan(opts).pageSize
}

/* 收起指标行值不值：**收起后真能多放一行才算值**。

   调用方必须把 `gridTop` 归一成**收起状态下的**网格顶边（指标行还挂着就减去它的高）。
   这样两个状态都写成「收起 = gridTop，显示 = gridTop + metricsH」，比较方向恒为
   「收 > 显」，不会随当前状态翻转 —— 否则同一份布局在「挂着时判该不该收」与
   「收着时判该不该还」两条路径上会得出相反的结论。 */
export function metricsWorthHiding({ viewH, gridTop, cardH, cols, metricsH, ...rest }) {
  const hidden = gridPlan({ viewH, gridTop, cardH, cols, ...rest }).rows
  const shown = gridPlan({ viewH, gridTop: gridTop + Number(metricsH || 0), cardH, cols, ...rest }).rows
  return hidden > shown
}

/* 最后一个分组要垫多高，才能让它结尾正好落在滚动容器内容区底部（换页栏随之归位）。

   `position:sticky; bottom:0` **只能把掉到屏幕外的元素拉回来，没法把已经在上面的元素
   往下推**：某一页只剩一两张卡（内容比一屏短）时换页栏就浮在卡片正下方、悬在屏幕中间
   （实测 1680×1050 第 2 页离屏幕底还有 612px）。垫高最后一个分组是唯一能把它推下去的办法。

   只跟分组的**顶边**有关，与它自身高度无关 —— 所以不像卡高那样有「拿输出当输入」的自反馈
   （那个必须靠 naturalCardH 先摘掉行内值才量得准）。

   `slack` 默认 2：正好等于内容高时浏览器取整可能多出 1px 顶出滚动条，而滚动条一出现
   clientHeight 就少 8px → 下一轮 min-height 跟着变小 → 有内容就跳。留 2px 断开这个循环
   （实测各分辨率下 scrollHeight 都恰好等于 clientHeight，无滚动条、无来回抖）。 */
export function fillHeightFor({ viewH, subTop, padBottom = 0, slack = 2 }) {
  const h = Number(viewH) - Number(subTop) - Number(padBottom) - Number(slack)
  return Number.isFinite(h) && h > 0 ? Math.round(h) : 0
}

/* 一页放不下时，第 n 页该切到哪一段。越界页码在这**就地钳回**（不靠 watcher 修），
   所以窗口缩小/筛选变化后哪怕页码还停在旧值，渲染出来的也一定合法。

   缺省是**「前面塞满」**（`(p-1)*cap` 起切 cap 张）：每页都吃满容量，末页吃余数。
   卡片视图要的就是这个 —— 它的口径是「首页必须铺满」，末页剩几张无所谓（用户 2026-09-14
   「首要的应该是页面铺满」）。

   `even` 打开时**容量被压到目标条数以下**才改用均分：1280×800 表格容量 4 行，塞满法切
   17 个站是 4/4/4/4/1，末页孤零零一行像出错了；均分成 4/4/3/3/3。
   ⚠️ **只有表格传它**：卡片侧一旦均分，首页就空出格子（20 个站 / 容量 6 会切成 5/5/5/5，
   首页只放 5 张）—— 与「铺满」正好相反。
   均分值恒 ≤ 容量：`n = ceil(total/cap) ≥ total/cap` ⇒ `total/n ≤ cap` ⇒ `ceil(total/n) ≤ cap`，
   所以均分只会比容量更松，绝不会撑破一页 —— 撑破就是溢出成滚动条、把换页栏顶出屏幕。 */
export function slicePage(list, page, size, { even = false } = {}) {
  const arr = Array.isArray(list) ? list : []
  const cap = Math.max(1, size)
  const n = Math.max(1, Math.ceil(arr.length / cap))
  const p = Math.min(Math.max(1, Math.floor(page) || 1), n)
  if (!even || cap >= TARGET_PAGE_SIZE) {
    const from = (p - 1) * cap
    return { page: p, pages: n, items: arr.slice(from, from + cap) }
  }
  /* 均分：base 张打底，余下的 rem 张摊给前 rem 页（各多一张） */
  const base = Math.floor(arr.length / n)
  const rem = arr.length % n
  const from = (p - 1) * base + Math.min(p - 1, rem)
  const take = base + (p - 1 < rem ? 1 : 0)
  return { page: p, pages: n, items: arr.slice(from, from + take) }
}

/* 卡片的**自然高度** = 内容自己撑出来的高度。

   必须先把 `grid-auto-rows` 摘掉再量 —— 我们自己写上去的 rowH 会把卡片拉高，
   直接读 `offsetHeight` 读到的是「拉伸后的**输出**」，而它同时又是算 rowH 的**输入**：
   一轮下来「自然卡高」就被自己撑大了（1280×800 实测：自然 248px 被量成 405px，
   而且是一轮一轮往上顶：拉伸值抬高上限、上限再抬高拉伸值），页数从此偏少，
   又因为这个虚高值自己也稳定，再也不会回落。

   摘掉 → 量 → 还原都在同一个任务里完成，中间不会发生绘制，用户看不到。
   摘掉的方式是**赋空串**（撤掉行内声明、回落样式表），不是 `grid-auto-rows: none`
   —— `none` 不是这个属性的合法值，浏览器会当没写，量到的还是拉伸后的高度（实测踩过）。
   行高回落到 auto 后由内容决定，同行里矮的卡会被拉到最高的那张 —— 取 max 正是要的。
   卡片选择器由调用方给（站点档案 `.site-card` / 采集源 `.source-card`），缺省沿用旧值。 */
function naturalCardH(grid, itemSelector = '.site-card') {
  const prev = grid.style.gridAutoRows
  grid.style.gridAutoRows = ''
  let h = 0
  for (const c of grid.querySelectorAll(itemSelector)) {
    if (c.offsetHeight > h) h = c.offsetHeight
  }
  grid.style.gridAutoRows = prev
  return h
}

/* 表格数据行的**自然**高度：取最高的那一行。行高本应一致，但主题词那列一折行就变高，
   而同屏只要有一行是高的，能排下的行数就得按它算 —— 取平均会多切一行。

   必须先摘掉 `--ds-row-h`（= 把行撑到填满表头之下到卡片底的那条，见下 fillRowH）。
   带着它量到的是**拉伸后**的行高，而这个值恰好等于「可用高 ÷ 当前行数」，喂回 pageSize
   会让它收敛到「当前页行数」这个**自我实现的定点** —— 稳定，但落在哪个定点取决于历史轨迹
   （先量到 13 就停在 13/4，先量到 9 就停在 9/8）。摘 → 量 → 还原在同一个任务内完成，
   中间不绘制，用户看不到（与卡片侧的 naturalCardH 同一个套路）。 */
function naturalRowH(tableEl, items) {
  const prev = tableEl.style.getPropertyValue('--ds-row-h')
  if (prev) tableEl.style.removeProperty('--ds-row-h')
  let h = 0
  for (const it of items) {
    if (it.offsetHeight > h) h = it.offsetHeight
  }
  if (prev) tableEl.style.setProperty('--ds-row-h', prev)
  return h
}

/* 表格每行该多高：`表头之下 → 卡片底` 的实测高 ÷ **整页行数**（`plan.pageRows`，
   不是这一页实际有几行 —— 分母换成实际行数就会「第 1 页 69px、第 2 页 78px」，用户否掉）。

   为什么不用 gridPlan 的 rowH：那个按「可用高 = 视口 − 锚点 − PAGER_RESERVE」估，锚点是
   第一个数据行的顶边，估出来与真实行区差十几像素，逐行累积成几十像素的缝或溢出。

   为什么写死而不是 `height:100%`：**`<table>` 上的百分比高不解析**（实测父层给了显式高
   也无效），只能算出来写成 `--ds-row-h` 由样式表落到 tbody 行上。

   🔴 **`maxBox` 不是可选的**：`.table-wrap` 只有在分组的垫高（`fillH`）成为约束时才
   「与表格内容无关」；在那之前它会被表格撑大 —— 于是 `wrap 高 ← 卡片 ← 表格 ← 行高 ←
   wrap 高` 成环。实测 1280×800 切到表格后**每帧只掉 7px**（`(4r+33-35)/4 = r-1` 这个
   定点差被 4 行放大），从 201px 一路缩到 94px 要**3 秒**，肉眼能看见表格在缩。
   传 `maxBox` = 「分组垫高 − 换页栏占位」把它钉死在分组高度上：这个量只由视口与分组顶边
   决定，与表格无关 → 一轮收敛。只在内容真的比一屏高时才回落到实测值（那种情况本该有内部滚动条）。

   减 2px 是留取整余量：正好填满时浏览器取整会多出 1px 让 .table-wrap 冒出内部滚动条。 */
function fillRowH(wrap, headerEl, rows, maxBox = 0) {
  if (!wrap || !rows) return 0
  const cs = getComputedStyle(wrap)
  let box = wrap.clientHeight - (parseFloat(cs.paddingTop) || 0) - (parseFloat(cs.paddingBottom) || 0)
  if (maxBox > 0 && box > maxBox) box = maxBox
  const headH = headerEl ? headerEl.offsetHeight : 0
  const rh = Math.floor((box - headH - 2) / rows)
  return rh > 0 ? rh : 0
}

/* 表格视图的一页几行。与卡片视图共用 `gridPlan`，只是把「网格」换成「行」：
   列恒为 1、行与行之间没有 gap、**也不反推行高**（把表格行拉长整张表就散了，
   表格本来就该把富余留白在底部，而不是把每行撑胖）。

   行高**必须实测**：同一张表在 1280×800 是 84px、1440×900 是 63px、1680×1050 是 47px ——
   主题词那列挤了就会折行，行高跟着翻倍还多。上限 84 行是防呆，正常用不到。 */
export const MAX_TABLE_ROWS = 40

/* 量一次并算出 pageSize / 行高 / 要不要收起指标行。`enabled()` 为假（根级文件夹墙 / 表格视图 /
   未进层）直接跳过，保留上一次的值 —— 层内切到表格再切回来不用重量。

   🔴 **数据是挂载后异步到的视图，`deps` 里必须带上「条数」**（采集源管理就是）：
   首帧数据还没来 → `enabled()` 为假 → 一次都没量过；等数据到了，滚动容器的盒子尺寸
   并没有变（变的是内容），ResizeObserver **不会响**，于是永远停在 `FALLBACK_PAGE_SIZE`
   直到用户手动拖一下窗口。站点档案没这个坑是因为它的网格由「点开文件夹」触发，
   量的时候数据早在手里了。 */
export function useGridPageSize({ enabled, deps,
                                  selector = '.rv-data-sources .ds-card-grid',
                                  itemSelector = '.site-card',
                                  subgroupSelector = '.rv-data-sources .ds-subgroup',
                                  metricsSelector = '.ds-metrics',
                                  /* 每页**目标条数**：缺省 0 = 不设目标，`pageSize` 就等于容量
                                     （卡片视图的「按容量铺满」）。表格实例显式传 TARGET_PAGE_SIZE。
                                     两个视图各起一个实例，所以这条口径互不牵连。 */
                                  target = 0,
                                  /* 表格模式：见上方注释。另外表格视图不参与「指标行要不要收」
                                     —— 那里的指标行恒显示（见 DataSourcesView 的 metricsHidden）。 */
                                  table = false } = {}) {
  const pageSize = ref(FALLBACK_PAGE_SIZE)
  const rowH = ref(0)
  const fillH = ref(0)          // 最后一个分组的 min-height：把它的结尾垫到滚动容器底部
  const hideMetrics = ref(false)
  let metricsH = FALLBACK_METRICS_H   // 最近量到的「指标行高 + 下边距」；藏起来之后量不到，靠它反推
  let ro = null
  let observed = null     // 正在被 ResizeObserver 盯着的列表元素（视图切换后可能换一个）
  let epoch = ''          // 「窗口尺寸 + 列数」指纹：变了才允许重新学条目高度
  let itemH = 0           // 本纪元内已量到的**最高**条目（见 measure 里的循环说明）
  let raf = 0

  const isOn = () => (typeof enabled === 'function' ? !!enabled() : true)

  function measure() {
    if (!isOn() || typeof document === 'undefined' || typeof getComputedStyle !== 'function') return
    const grid = document.querySelector(selector)
    /* offsetHeight 为 0 = 还没布局（或正被 v-show 藏着）：此时量出来的是假数，宁可不量 */
    if (!grid || !grid.offsetHeight) return
    const scroller = grid.closest('.main-body') || document.scrollingElement
    if (!scroller) return
    /* 盯住**列表自己**：行高/卡高会随内容变（主题词一折行，表格行从 47 变 63），
       而「只量一次」若赶在折行之前，算出的页数会一直偏多 —— 实测 1440×900 因此
       多渲染 3 行、顶出一条永久滚动条，而此后没有任何事件会再量一次。
       盯住它的尺寸变化即可自愈，且一轮收敛：量完若 pageSize 没变就不再写 state，
       没有 state 变化就没有新的尺寸变化，观察器不再触发。 */
    if (ro && observed !== grid) {
      if (observed) ro.unobserve(observed)
      observed = grid
      ro.observe(grid)
    }
    const items = grid.querySelectorAll(itemSelector)
    /* 一个条目都没有 → 量不到高度，保留上一次的值（空态那一行是 colspan 的提示行，不算条目） */
    if (!items.length) return
    const cols = table ? 1 : trackCount(getComputedStyle(grid).gridTemplateColumns)
    /* ── 条目高度：同一「纪元」内只增不减 ─────────────────────────────────────
       为什么不能直接取这一次量到的值：**渲染哪几个条目**会改变条目高度，而高度又决定
       pageSize、pageSize 再决定渲染哪几个条目 —— 成环。表格上这个环是真会转起来的：
       主题词一折行行高从 47 变 63（差 34%），实测 1440×900 第 3 页在
       「3 行(47px) ↔ 7 行(63px)」之间**无限来回翻**，页码自己在 2 和 3 之间跳。

       取「本纪元内已量到的最大值」即收敛：高度只把页数往下压，压到某一步不再变为止。
       顺带解决另一半问题 —— 首次测量若赶在折行之前（量到 47），RO 在折行后还能把它
       抬到 63；反过来则永远回不去，所以不会抖。

       纪元 = **窗口尺寸 + 列数**（刻意不含滚动容器的高与锚点顶边：那两者会被「滚动条
       出现/消失」和「指标行进出」牵动，拿它们当纪元会让上面这个环从另一头绕回来）。
       数据换了（换文件夹）由 deps 显式清纪元 —— 那时高度该重新学。 */
    const epochKey = typeof window === 'undefined'
      ? '' : `${window.innerWidth}|${window.innerHeight}|${cols}`
    if (epochKey !== epoch) { epoch = epochKey; itemH = 0 }
    /* 卡高/行高取**最高的那一个**：同一行看最高的那张，取平均会算少一行。
       卡片模式是**自然高** —— naturalCardH 会先摘掉我们自己写的行高，否则量到的是拉伸后的输出。
       表格模式没有行高拉伸，直接读就是自然高。 */
    const measured = (table ? naturalRowH(grid, items) : naturalCardH(grid, itemSelector)) || FALLBACK_CARD_H
    if (measured > itemH) itemH = measured
    const cardH = itemH
    /* 锚点是**第一个条目的顶边**，不是容器的顶边：网格里两者相等，但表格里第一个行在表头
       之下 —— 拿表头顶边当锚点会白送一整行给表头（一行 47~84px，正好多算一行）。
       + scrollTop：rect 是相对视口的，滚动过之后不减回去会把「上方常驻内容」算成负数 */
    const gridTop = items[0].getBoundingClientRect().top
                  - scroller.getBoundingClientRect().top + scroller.scrollTop
    /* ⚠️ 这里**刻意不传**「这一页几条」：行高只许由屏幕尺寸决定（`target` + `cols` + 可用高），
       传了就会退化成「第 1 页一个行高、第 2 页另一个行高」——用户明确否掉的那个口径。
       页没铺满就空着，不靠拉伸去填。
       `target` 是实例级配置（卡片 0 = 铺满 / 表格 10），**不是**这一页的张数。 */
    const args = { viewH: scroller.clientHeight, gridTop, cardH, cols, target,
                   gap: table ? 0 : GRID_GAP,
                   maxRows: table ? MAX_TABLE_ROWS : MAX_ROWS,
                   maxStretch: table ? 1 : MAX_STRETCH }

    /* ── 指标行要不要收 ────────────────────────────────────────────────────────
       收起指标行能给网格腾出 ~115px，但一行卡要 264px —— **腾出来的高度只够补零头时，
       收了也一张都多不出来，白丢四张指标卡**（实测 1440×900 / 1512×982 正是这种）。
       所以判据不是「进了文件夹」，而是**收起后真的能多放一行**：

         收着能多一行 → 收（1280×800 3→6、1680×1050 8→12、1920×1080 10→15）
         收不收一个样 → 不收（1440×900 / 1512×982 维持 6 张，四张指标卡留着）

       指标行在 DOM 里就直接量；已被藏起来时量不到，用缓存值反推「恢复它会掉多少」——
       窗口拉大后自动还回来。两条分支都不会来回抖：藏 → 沿用隐藏态算，结论仍是藏。 */
    const mEl = document.querySelector(metricsSelector)
    const metricsVisible = !!(mEl && mEl.offsetHeight)
    if (metricsVisible) {
      metricsH = mEl.offsetHeight + (parseFloat(getComputedStyle(mEl).marginBottom) || 0)
    }
    /* 归一到「收起态」的网格顶边 —— 指标行还挂着时它比实测位置高 metricsH。
       `hasMetrics`：这一页根本没有指标行（从未挂过、也不是被我们收的）时不要凭空减，
       否则会按「少 115px」算 pageSize，屏幕上永远少铺一行。
       表格模式不参与这套判断：那里的指标行恒显示，hideMetrics 恒为假，于是 hasMetrics
       为假 → 按**实测**顶边算，正是要的。 */
    const hasMetrics = !table && (metricsVisible || hideMetrics.value)
    /* `!table` 不能省：表格视图的指标行**从没被收过**，减掉它等于按「少 115px」算行数，
       屏幕上会多切一行出来 —— 那一行正好被顶到换页栏底下。 */
    const hiddenTop = !table && metricsVisible ? gridTop - metricsH : gridTop
    const hide = hasMetrics && metricsWorthHiding({ ...args, gridTop: hiddenTop, metricsH })
    /* 按**收起之后**的位置算，所以翻转那一帧不会先用旧页数画一次。
       hide 为假时落回「显示态」的位置，也就是实测位置，等于没偏移。 */
    const plan = gridPlan({ ...args, gridTop: hide || !hasMetrics ? hiddenTop : hiddenTop + metricsH })
    if (plan.pageSize !== pageSize.value) pageSize.value = plan.pageSize

    /* ── 最后一组垫到一屏高，把换页栏顶到底部 ──────────────────────────────────
       `position:sticky; bottom:0` **只能把掉到屏幕外的元素拉回来，没法把已经在上面的
       元素推下去**。所以某一页只剩一两张卡时（内容比一屏短），换页栏就停在卡片正下方
       浮在屏幕中间 —— 实测 1680×1050 第 2 页离屏幕底还有 612px。sticky 没错，是它做不到。

       给**最后一个**分组垫一个 min-height，让它的结尾正好落在滚动容器底部，换页栏
       （`margin-top:auto`）就归位了。只垫最后一个：每个分组都垫的话，多分组时每组各占
       一屏、中间全是空白。生产库全平（只有一个键为 '' 的组）→ 恒等于只垫这一个。

       量的是「分组顶边 → 容器内容底边」，**与分组自身高度无关**：不像卡高那样有
       「用输出当输入」的自反馈（那个必须靠 naturalCardH 摘掉行内值才量得准）。

       ⚠️ **必须排在行高之前算**：表格行高拿它当锚（见下 fillRowH 的 maxBox），
       放到后面就会晚一帧、退回那个 3 秒才收敛的环。 */
    const subs = document.querySelectorAll(subgroupSelector)
    const last = subs.length ? subs[subs.length - 1] : null
    let fh = 0
    let pagerBox = 0
    if (last) {
      const subTop = last.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop
      const padB = parseFloat(getComputedStyle(scroller).paddingBottom) || 0
      fh = fillHeightFor({ viewH: scroller.clientHeight, subTop, padBottom: padB })
      if (fh !== fillH.value) fillH.value = fh
      /* 换页栏（含它的上边距）从分组垫高里让位 —— 卡片拿到的才是真正能给表格的行区 */
      const pg = last.querySelector('.ds-pager')
      if (pg) {
        const pcs = getComputedStyle(pg)
        pagerBox = pg.offsetHeight + (parseFloat(pcs.marginTop) || 0) + (parseFloat(pcs.marginBottom) || 0)
      }
    }

    /* 卡片：行高反推自 gridPlan（模板写进 `grid-auto-rows`，卡片随之长高、吃掉底部死缝）。
       表格：行高由**实测行区**算（模板写进 `--ds-row-h`），让表格底边恒贴换页栏。
       plan.rowH 是给网格用的（按网格顶边估），表格上写它没有意义 —— 锚点差十几像素，
       逐行累积就是一条几十像素的缝。 */
    if (table) {
      /* 分母 = plan.pageRows（整页行数），**不是** items.length：末页只有 7 行时若按 7 摊，
         行高会比第 1 页的 10 行高出 40%+，同一屏幕尺寸下两页行高不一致。
         maxBox = 分组垫高 − 换页栏占位：把行区钉在分组高度上，断开「wrap 高 ← 表格高」
         那个每帧只掉 7px、要 3 秒才收敛的环（见 fillRowH 注释）。减 4 = 卡片/容器的
         内边距与描边，实测 1280×800 这样算出来正好是收敛值 94px。 */
      const maxBox = fh > 0 && pagerBox > 0 ? fh - pagerBox - 4 : 0
      const rh = fillRowH(grid.parentElement, grid.querySelector('thead'), plan.pageRows, maxBox)
      if (rh && rh !== rowH.value) rowH.value = rh
    } else if (plan.rowH !== rowH.value) {
      rowH.value = plan.rowH
    }
    /* 状态翻转后 DOM 会变（指标行进出），网格顶边跟着挪 → 靠 hideMetrics 的 watcher 触发重量 */
    if (hide !== hideMetrics.value) hideMetrics.value = hide
  }

  /* rAF 去抖：ResizeObserver 拖窗口时会连发，每帧最多量一次 */
  function remeasure() {
    if (typeof requestAnimationFrame !== 'function') { measure(); return }
    if (raf) cancelAnimationFrame(raf)
    raf = requestAnimationFrame(() => { raf = 0; measure() })
  }

  onMounted(() => {
    /* ResizeObserver 先建、measure 后跑：measure 顺便把**列表自己**挂上观察，
       反过来的话首帧这一量没人盯着，内容后来一折行页数就再也纠正不回来了。 */
    if (typeof ResizeObserver === 'function') {
      const scroller = document.querySelector('.main-body')
      if (scroller) {
        ro = new ResizeObserver(remeasure)
        ro.observe(scroller)
      }
    }
    /* 同步量：改 pageSize 触发的重渲染在微任务里，浏览器首帧画的就是量过的结果 */
    measure()
    window.addEventListener('resize', remeasure)
  })
  onUnmounted(() => {
    if (raf) cancelAnimationFrame(raf)
    if (ro) { ro.disconnect(); ro = null }
    window.removeEventListener('resize', remeasure)
  })

  /* 指标行进出 DOM 会改变网格顶边，必须重量一次，否则下一步还算在旧位置上 */
  watch(hideMetrics, () => nextTick(remeasure))

  /* deps 变了 = 数据换了（换文件夹 / 切视图）：清掉条目高度的纪元让它重新学 ——
     新文件夹的卡/行可能比旧的矮，不清的话「只增不减」会把页数一直压在偏小的一边。
     单独一个 watcher，是为了不去动下面那个带 NUL 分隔符的既有 watch。 */
  if (typeof deps === 'function') {
    /* 监听的是 deps() **返回的数组**（每次都是新数组 → 只要里面任一依赖变了就会触发），
       不能写 deps().length —— 长度恒定，那个 watcher 一次都不会响。 */
    watch(() => deps(), () => { epoch = ''; itemH = 0 })
    watch(() => deps().join(' '), () => nextTick(remeasure), { flush: 'post' })
  }

  return { pageSize, rowH, fillH, hideMetrics, remeasure }
}
