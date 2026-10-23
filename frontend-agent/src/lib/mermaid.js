/* ── 对话屏 Mermaid 渲染（**全仓唯一一份**）────────────────────────────────
   把一个 ```mermaid 围栏**就地**画成图，并给每张图两个下载按钮（PNG / SVG）。
   它不参与导出：导出那条路在服务端用 playwright + 同一份 `mermaid.min.js` 出图
   （`src/octoever/utils/mermaid_render.py`）。两边**共用同一个 JS 文件**，
   ⛔ 别再 npm 装一份 `mermaid` —— 两份会各自升级、各自漂，症状是"界面正常、导出
   报语法错"（或反过来），而且 agent-dist 会平白多 2.5MB。

   ## 三条红线（与导出侧同源，别只在一边加固）

   1. 🔴 **`securityLevel: 'strict'`** —— 源码是模型写的，按不可信输入处理。
   2. 🔴 **源码走 `textContent`** —— 这里天然满足：marked 已经把它渲进 `<code>` 里，
      我们只读 `code.textContent`，⛔ 不要改从 `innerHTML` 取（那会把 `<` 吃成标签）。
   3. 🔴 **不发网络请求** —— 脚本从本站 `/static` 取（`main.py` 挂的静态目录），
      ⛔ 不要改成 CDN。离线部署取不到，而且等于把"加载哪个 JS"交给外部。

   ## 为什么用指令 + 缓存重放

   `v-html` 在**每次组件重渲染**时把容器 `innerHTML` 整个换掉（Vue 对 `innerHTML`
   不做语义比较）⇒ 我们插进去的 `<svg>` 会被抹掉、退回成代码块。触发点不止流式输出：
   复制按钮改 `m.copiedAt` 也会重渲染一次。

   所以不能用「渲染完就完事」的写法，而要：
     · `updated` 每一轮**先扫一遍**，命中缓存的图**同步**换回去（不打网络、不重新渲染）；
     · 只有缓存里没有的源码才进 mermaid（防抖 300ms）。

   缓存键 = 主题 + 源码。主题换了颜色不一样，不能共用同一张图。

   ## 流式输出

   流式期间最后一个围栏往往还没闭合，mermaid 会解析失败。**失败就保留代码块**
   （⛔ 不要换成 mermaid 那张红色报错图），下次内容变了再试 —— 这是刻意的，
   半截源码画出来的图比代码块更容易误导人。
*/

/** 与服务端导出共用的一份（`src/octoever/static/js/lib/mermaid/mermaid.min.js`）。 */
const SCRIPT_SRC = '/static/js/lib/mermaid/mermaid.min.js'

/** 流式期间每来一个 token 都会 `updated` 一次，攒一下再画。 */
const DEBOUNCE_MS = 300

let _api = null          // mermaid 实例
let _loading = null      // 加载中的 Promise（并发多个图只插一次 <script>）
let _initedTheme = ''    // initialize 时用的主题
let _seq = 0             // mermaid.render 要求唯一 id

/** 源码 → 渲染结果（SVG 字符串）。键见模块头「缓存键」。 */
const MAX_CACHE = 200
const _cache = new Map()
/** 容器 → 防抖计时器 */
const _timers = new WeakMap()

function currentTheme() {
  return document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'default'
}

function cacheKey(src) {
  return (currentTheme() === 'dark' ? 'd' : 'l') + '\u0000' + src
}

function load() {
  if (_api) return Promise.resolve(_api)
  if (_loading) return _loading
  _loading = new Promise((resolve, reject) => {
    const s = document.createElement('script')
    s.src = SCRIPT_SRC
    s.onload = () => {
      const m = window.mermaid
      if (!m) { _loading = null; reject(new Error('mermaid 未挂到 window')); return }
      _api = m
      resolve(m)
    }
    s.onerror = () => {
      // ⚠️ 失败要清 `_loading`，否则一次失败会把后续所有图**永久**钉死在"加载中"
      _loading = null
      reject(new Error('mermaid 脚本加载失败：' + SCRIPT_SRC))
    }
    document.head.appendChild(s)
  })
  return _loading
}

function ensureInit(m) {
  const t = currentTheme()
  if (_initedTheme === t) return
  m.initialize({
    startOnLoad: false,
    // 🔴 红线 1
    securityLevel: 'strict',
    theme: t,
    // 🔴 导出 PNG 的前提，**必须写根级**。默认 `htmlLabels: true` 会把节点文字放进
    // `<foreignObject>`（真 HTML），把这张 SVG 塞进 `<img>` 再画到 canvas 上，画布会被
    // 判成**跨源污染** ⇒ `toBlob()` 直接抛 `SecurityError`，PNG 按钮点了没反应。
    //   实测（headless chromium，2026-10-23，mermaid 11.4.1）：
    //     · 只写 `flowchart:{htmlLabels:false}` —— 仍残留 **4 个 foreignObject**（边标签走
    //       的是另一条渲染路径），画布照样污染；
    //     · 根级 `htmlLabels:false` —— foreignObject **0 个**、纯 `<text>` 8 个，
    //       rasterize 出 119364 个非底色像素、58KB PNG。
    //   ⇒ 根级那条是**唯一有效的**，下面两条只是不同图类型的局部覆盖，留着不亏。
    htmlLabels: false,
    flowchart: { htmlLabels: false },
    class: { htmlLabels: false },
    fontFamily: getComputedStyle(document.body).fontFamily || 'sans-serif',
  })
  _initedTheme = t
  // 主题换了，缓存里的颜色全作废
  _cache.clear()
}

/* ── DOM 换装 ─────────────────────────────────────────────────────────── */

function wrap(src, svg) {
  const box = document.createElement('div')
  box.className = 'mmd'
  box.setAttribute('data-mmd-src', src)
  box.innerHTML =
    '<div class="mmd-tools">' +
      '<button type="button" data-mmd-act="png" title="下载为 PNG 图片">PNG</button>' +
      '<button type="button" data-mmd-act="svg" title="下载为 SVG 矢量图">SVG</button>' +
    '</div><div class="mmd-canvas"></div>'
  // mermaid 自己生成的 SVG（strict 模式已消毒），不是模型原文
  box.querySelector('.mmd-canvas').innerHTML = svg
  return box
}

/** 把容器里源码**逐字等于** `src` 的每一处代码块换成图（异步渲染回来时用）。 */
function applyTo(el, src, svg) {
  for (const code of el.querySelectorAll('pre > code.language-mermaid')) {
    if (code.textContent !== src) continue
    const pre = code.parentElement
    if (pre) pre.replaceWith(wrap(src, svg))
  }
}

/** 同步扫一遍：缓存命中的**当场**换回去（`v-html` 刚把它们抹掉）。返回还要渲染的源码。
    ⚠️ 这一步必须是同步的、且不防抖：流式期间每个 token 都会重设 `innerHTML`，
    要是等 300ms 再去补，那张图会**肉眼可见地**在"图 ↔ 代码块"之间来回跳。 */
function scan(el) {
  const pending = []
  const seen = new Set()
  for (const code of el.querySelectorAll('pre > code.language-mermaid')) {
    const src = code.textContent
    const svg = _cache.get(cacheKey(src))
    if (svg) {
      const pre = code.parentElement
      if (pre) pre.replaceWith(wrap(src, svg))
      continue
    }
    if (seen.has(src)) continue
    seen.add(src)
    pending.push(src)
  }
  return pending
}

async function renderPending(el, sources) {
  let m
  try {
    m = await load()
  } catch (e) {
    // 脚本没加载出来：**保留代码块**，不弹窗、不重试（刷新页面会重试）
    console.warn('[mermaid]', e.message)
    return
  }
  ensureInit(m)
  for (const src of sources) {
    if (_cache.has(cacheKey(src))) continue
    try {
      const { svg } = await m.render('mmd-' + (++_seq), src)
      if (!svg) continue
      _cache.set(cacheKey(src), svg)
      // 一张 SVG 几十 KB，聊一整天会一直涨 ⇒ 按插入顺序丢最旧的（Map 有序）
      while (_cache.size > MAX_CACHE) _cache.delete(_cache.keys().next().value)
      // ⚠️ 渲染是异步的，这段期间 `v-html` 可能已经重建过整个容器 ⇒ 必须重新定位，
      // ⛔ 不能拿渲染前抓到的那个 `<pre>` 直接 `replaceWith`（那是个已脱离文档的节点，
      // 换了等于什么都没换，而且一声不响）。
      applyTo(el, src, svg)
    } catch (e) {
      // 语法错 / 围栏还没闭合：保留代码块。下次 `updated` 会再试。
    }
  }
}

async function run(el) {
  if (!el.isConnected) return
  const pending = scan(el)
  if (pending.length) await renderPending(el, pending)
}

/** `updated` 的入口：**同步**补回缓存图，只有需要新渲染的才进防抖。 */
function refresh(el) {
  const pending = scan(el)
  if (!pending.length) { clearTimeout(_timers.get(el)); return }
  clearTimeout(_timers.get(el))
  _timers.set(el, setTimeout(() => { run(el) }, DEBOUNCE_MS))
}

/* ── 下载 ─────────────────────────────────────────────────────────────── */

function svgSize(svg) {
  const vb = svg.viewBox && svg.viewBox.baseVal
  if (vb && vb.width > 0 && vb.height > 0) {
    return { w: Math.ceil(vb.width), h: Math.ceil(vb.height) }
  }
  const r = svg.getBoundingClientRect()
  return { w: Math.ceil(r.width) || 800, h: Math.ceil(r.height) || 600 }
}

function toBlobUrl(svg) {
  // 克隆 + 写死宽高：mermaid 原图的 `width="100%"` 在 `<img>` 里没有父容器可依，
  // 不写死会画成 0×0。
  const { w, h } = svgSize(svg)
  const clone = svg.cloneNode(true)
  clone.setAttribute('width', String(w))
  clone.setAttribute('height', String(h))
  const xml = new XMLSerializer().serializeToString(clone)
  return { url: URL.createObjectURL(new Blob([xml], { type: 'image/svg+xml;charset=utf-8' })), w, h }
}

function save(blob, name) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  // 立刻 revoke 在部分浏览器会把下载掐断，给一拍
  setTimeout(() => URL.revokeObjectURL(url), 1500)
}

function downloadSvg(svg) {
  const { url } = toBlobUrl(svg)
  const a = document.createElement('a')
  a.href = url
  a.download = 'mermaid-diagram.svg'
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1500)
}

function downloadPng(svg) {
  const { url, w, h } = toBlobUrl(svg)
  const img = new Image()
  img.onload = () => {
    try {
      const scale = 2                                // 2 倍图，贴进文档不糊
      const canvas = document.createElement('canvas')
      canvas.width = w * scale
      canvas.height = h * scale
      const ctx = canvas.getContext('2d')
      // 底色用页面底色，⛔ 不要透明：深色主题下黑字透明底，粘到白文档里就是一片空白
      ctx.fillStyle = (getComputedStyle(document.documentElement)
        .getPropertyValue('--c-bg') || '').trim() || '#fff'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
      URL.revokeObjectURL(url)
      canvas.toBlob(b => { if (b) save(b, 'mermaid-diagram.png') }, 'image/png')
    } catch (e) {
      // 画布被污染（SVG 里还有 `<foreignObject>` ⇒ `toBlob` 抛 SecurityError）。
      // ⛔ 不能让按钮**点了什么都不发生**：退成下载 SVG，并说明原因。
      URL.revokeObjectURL(url)
      console.warn('[mermaid] PNG 转换失败（画布被污染），改下 SVG：', e && e.name)
      downloadSvg(svg)
    }
  }
  img.onerror = () => {
    URL.revokeObjectURL(url)
    console.warn('[mermaid] PNG 转换失败（SVG 无法解码），改下 SVG')
    downloadSvg(svg)
  }
  img.src = url
}

function onClick(e) {
  const btn = e.target && e.target.closest && e.target.closest('[data-mmd-act]')
  if (!btn) return
  const box = btn.closest('.mmd')
  const svg = box && box.querySelector('svg')
  if (!svg) return
  if (btn.getAttribute('data-mmd-act') === 'svg') downloadSvg(svg)
  else downloadPng(svg)
}

/* ── 指令 ─────────────────────────────────────────────────────────────── */

/**
 * `v-mermaid` —— 挂在 `v-html` 的那个容器上（同一行，别拆到父级：
 * `v-html` 换的是**这个元素**的子节点，挂在父级就扫不到刚换上的那批）。
 */
export const vMermaid = {
  mounted(el) {
    el.__mmdClick = onClick
    el.addEventListener('click', onClick)
    refresh(el)
  },
  // ⚠️ 指令的 `updated` 在 DOM patch **之后**跑 ⇒ 这时的 `innerHTML` 已经是新内容，
  // 同步 scan 才有意义。
  updated(el) {
    refresh(el)
  },
  unmounted(el) {
    clearTimeout(_timers.get(el))
    _timers.delete(el)
    if (el.__mmdClick) {
      el.removeEventListener('click', el.__mmdClick)
      delete el.__mmdClick
    }
  },
}
