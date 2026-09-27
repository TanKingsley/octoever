/* 全仓「零原生弹窗」闸门 —— 原生 `confirm` / `alert` / `prompt` 一律不许再出现。
   删除按钮统一走「两击武装」（首击点亮 + 文字「确认删除」，二击才执行），非删除类的确认直接执行。

   为什么挂在 extraction 的 vitest 里：三个前端里只有它既有 vitest 又已经依赖 `@babel/parser` /
   `@vue/compiler-sfc`，而三个工程都**没有** DOM 测试运行器 ⇒ 「构建通过」证明不了任何一处弹窗。
   跨工程扫源码的先例是 `frontend-crawl/src/main-ui-smoke.test.js`。

   🔴 **必须走 AST / 真编译器，不能「去注释再 grep」**：`frontend-crawl/src/utils/download.js` 里有一个
   含引号的正则字面量（`/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i`），手写分词器会从那里起失去字符串态，
   然后**静默漏掉后面真正的 `confirm(`**。走 AST 时，「注释里写了 confirm」与「字符串里写了 confirm」
   在结构上就不可能被当成调用 —— 本文件的合成用例把这个对照钉住了。

   ⛔ 本文件**不留任何例外清单**：全仓零命中。所以 `frontend-crawl/src/views/cockpit_widget.html`
   那 4 个不打包的设计稿里的 `onclick="alert(…)` 是**直接把属性删掉**的，不是加白名单。 */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative, basename } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse as babelParse } from '@babel/parser'
import { parse as sfcParse } from '@vue/compiler-sfc'
import { parse as compileDomParse } from '@vue/compiler-dom'
import { describe, it, expect } from 'vitest'

const REPO = fileURLToPath(new URL('../../../', import.meta.url)) // frontend-extraction/src/__tests__/ → 仓根
export const NATIVE = ['confirm', 'alert', 'prompt']

/* 被扫的根（相对仓根）。`js/lib/` 是第三方（CodeMirror 等），不扫。 */
const JS_ROOTS = [
  'frontend-crawl/src',
  'frontend-agent/src',
  'frontend-extraction/src',
  'src/octoever/static/js',
]
const HTML_ROOTS = ['src/octoever/static', 'frontend-crawl/src']

const SKIP_SEGMENT = new Set(['node_modules', '__tests__'])      // 按路径段判
const SKIP_DIRNAME = /(^|-)dist$|^\./                            // crawl-dist / extraction-dist / agent-dist / .git …
const SKIP_PATH = /(^|\/)js\/lib(\/|$)/                          // 第三方 vendored 包（CodeMirror / echarts / vue.global…）
/* ⚠️ `js/lib` 必须按**路径**判，不能当成单个目录名匹配：调用方传进来的是相对仓根的整条路径
   （`src/octoever/static/js/lib/...`），拿 `=== 'js/lib'` 比永远不成立 ⇒ 9 个压缩过的第三方包
   一直被扫（我第一版就是这样的）。 */
function shouldSkip(p) {
  if (SKIP_PATH.test(p)) return true
  return p.split(/[/\\]/).some(s => SKIP_SEGMENT.has(s) || SKIP_DIRNAME.test(s))
}

function walk(dir, exts, out = []) {
  let names
  try {
    names = readdirSync(dir)
  } catch {
    return out // 该根不存在（例如部分 checkout）⇒ 由用例里的「清单哨兵」兜底
  }
  for (const name of names) {
    const full = join(dir, name)
    const rel = relative(REPO, full).split('\\').join('/')
    if (shouldSkip(rel) || shouldSkip(name)) continue
    const st = statSync(full)
    if (st.isDirectory()) walk(full, exts, out)
    else if (exts.test(name)) out.push(rel)
  }
  return out
}

/* ── AST 工具 ── */

/* 遍历任意 AST（babel 与 @vue/compiler-dom 两种）：先回调自身，再递归所有子节点（跳过位置字段）。
   🔴 `type` 两种形状都有：babel 是**字符串**（'CallExpression'），compiler-dom 是**数字**
   （1=ELEMENT / 5=INTERPOLATION / 7=DIRECTIVE）—— 只认字符串的话编译器那棵树一个节点都不会回调，
   模板侧的用例会**恒绿**（这正是我第一版踩的坑）。 */
function walkAst(node, cb) {
  if (!node || typeof node !== 'object') return
  if (Array.isArray(node)) {
    for (const n of node) walkAst(n, cb)
    return
  }
  if (typeof node.type === 'string' || typeof node.type === 'number') cb(node)
  for (const k of Object.keys(node)) {
    if (k === 'loc' || k === 'start' || k === 'end' || k === 'leadingComments' || k === 'trailingComments' || k === 'innerComments') continue
    const v = node[k]
    if (v && typeof v === 'object') walkAst(v, cb)
  }
}

/* 从一棵 babel AST 里收集原生弹窗调用点。返回 [{name, line}]。 */
export function findNativeCalls(ast, hits = [], lineOffset = 0) {
  walkAst(ast, node => {
    if (node.type !== 'CallExpression' && node.type !== 'OptionalCallExpression' && node.type !== 'NewExpression') return
    const c = node.callee
    if (!c) return
    if (c.type === 'Identifier' && NATIVE.includes(c.name)) {
      hits.push({ name: c.name, line: (node.loc ? node.loc.start.line : 0) + lineOffset })
    } else if (c.type === 'MemberExpression' && !c.computed && c.property && c.property.type === 'Identifier' &&
               NATIVE.includes(c.property.name) && c.object && c.object.type === 'Identifier' &&
               ['window', 'globalThis', 'self'].includes(c.object.name)) {
      // window.confirm(...) 这种写法也拦（形同裸调用）
      hits.push({ name: c.object.name + '.' + c.property.name, line: (node.loc ? node.loc.start.line : 0) + lineOffset })
    }
  })
  return hits
}

function parseJs(code) {
  return babelParse(code, {
    sourceType: 'unambiguous',
    errorRecovery: true,
    plugins: ['jsx', 'topLevelAwait', 'classProperties', 'optionalChaining', 'nullishCoalescingOperator'],
  })
}

/* 解析一段 JS 源码（语句表）并找原生调用。`where` 只用于报错定位。 */
export function scanJs(code, where) {
  let ast
  try {
    ast = parseJs(code)
  } catch (e) {
    // 解析不了 = 这条判据的**盲区**，必须响，不能静默跳过（静默跳过正是假绿的来源）。
    throw new Error(`${where}: 无法解析为 JS，闸门在这里看不见 —— ${e.message}`)
  }
  const hits = []
  findNativeCalls(ast.program || ast, hits)
  return hits
}

/* 属性值 / `{{ }}` 里的东西：可能是**表达式**（`a ? b : c`），也可能是**语句表**（`doA(); doB()`）。
   先按语句表解析；不行再包一层括号按表达式解析 —— 否则 `{a:1}` 这种会按块语句解析、`(a,b)` 之外的
   写法会误报解析失败。两条路都不通 ⇒ 抛（= 闸门在这里看不见，必须响）。 */
export function scanExpr(code, where) {
  const src = String(code == null ? '' : code)
  if (!src.trim()) return []
  let lastErr = null
  for (const attempt of [src, '(' + src + '\n)']) {
    let ast
    try {
      ast = parseJs(attempt)
    } catch (e) {
      lastErr = e
      continue
    }
    const hits = []
    findNativeCalls(ast.program || ast, hits)
    return hits
  }
  throw new Error(`${where}: 无法解析为 JS 表达式，闸门在这里看不见 —— ${lastErr && lastErr.message}`)
}

/* 服务端注入的占位符**只有这两个**（`main.py:480` 的 `{{CACHE_VER}}` 与 `main.py:526` 的
   `{{UPLOAD_MAX_BATCH}}`，都是 `str.replace` 精准替换）。它们不是 JS，直接喂 babel 会炸 ⇒ 先换成 `0`。
   ⛔ **不能笼统地把所有 `{{…}}` 都换掉**：脚本正文里的 `{{message}}` / `{{name}}`（`user.html` 的告警
   模板文案）是**字符串内容**，babel 本来就能正常解析；一律替换反而会去解析 `// …{{…}}…` 注释里的
   省略号。将来服务端若新增占位符，这里会以 PARSE-FAIL 的方式**响起**（不是静默），把这行补上即可。 */
export const SERVER_PLACEHOLDERS = ['CACHE_VER', 'UPLOAD_MAX_BATCH']

export function normalizePlaceholders(code) {
  let out = code
  for (const name of SERVER_PLACEHOLDERS) {
    out = out.split('{{' + name + '}}').join('0')
  }
  return out
}

/* HTML：把 `<script>` 块切出来单独喂 babel（script 是 RAWTEXT，切法按 HTML 规范：找 `</script`）。
   切错了（比如脚本里出现字面量 `</script>`）结果是一段语法不成立的 JS ⇒ babel 抛错 ⇒ **响**，不会静默。 */
export function extractScripts(html) {
  const out = []
  const re = /<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi
  let m
  while ((m = re.exec(html))) {
    const attrs = m[1] || ''
    if (/\bsrc\s*=/i.test(attrs)) continue                                  // 外链脚本不由本仓维护
    const type = (attrs.match(/\btype\s*=\s*["']?([^"'\s>]+)/i) || [])[1]
    if (type && !/javascript|module/i.test(type)) continue                  // application/json 之类跳过
    out.push({ code: m[2], line: html.slice(0, m.index).split('\n').length })
  }
  return out
}

/* HTML 里所有**承载 JS 的位置**（标签属性里的处理器 + `{{ }}` 插值）的原文。
   - 为什么连 Vue 的 `@`/`v-on:` 也要扫：`.html` 里有几页是「三无」（无构建 Vue 应用），
     处理器直接写在属性里，光扫 `<script>` 会漏掉。
   - 为什么要扫 `{{ }}`：那几页的**在 DOM 模板**就写在文档里（`user.html` 一处 246 个插值），
     表达式同样能调原生弹窗，而 `<script>` 里一个字都没有。
   - `<script>` 与 `<style>` 先摘掉：前者由 `extractScripts` 单独管，后者的 CSS 不是 JS
     （`board.html` 的 `data:image/svg+xml;utf8,<svg …>` 内联背景还会把 CSS 里的引号配对带跑偏）。 */
export function extractMarkupJs(html) {
  const out = []
  // 🔴 摘掉的部分**换成空格、保留换行**（不是删掉）：行号必须还是文件里的真行号。
  const blank = m => m.replace(/[^\n]/g, ' ')
  const markup = html
    .replace(/<(script|style)\b[^>]*>[\s\S]*?<\/\1\s*>/gi, blank)
    .replace(/<!--[\s\S]*?-->/g, blank)   // HTML 注释不参与模板编译（user.html:1252 就在注释里写 `{{…}}`）
  const lineOf = idx => markup.slice(0, idx).split('\n').length
  const attrRe = /(?:^|[\s"'])((?:on[a-z]+|@[a-zA-Z][\w.:-]*|v-on:[\w.:-]+))\s*=\s*(?:"([^"]*)"|'([^']*)')/g
  let m
  while ((m = attrRe.exec(markup))) {
    const value = m[2] !== undefined ? m[2] : m[3]
    if (!value || !value.trim()) continue
    out.push({ where: m[1], code: value, line: lineOf(m.index) })
  }
  const mustacheRe = /\{\{([^{}]*)\}\}/g
  while ((m = mustacheRe.exec(markup))) {
    if (!m[1].trim()) continue
    out.push({ where: '{{ }}', code: m[1], line: lineOf(m.index) })
  }
  return out
}

/* Vue SFC：`<script>` 走 babel，`<template>` 走真编译器（表达式的**位置与边界**由编译器给，不靠正则）。
   返回 `{hits, seen}`：`seen` = 解析过的片段数（script 块 + 模板表达式），供上层做覆盖度哨兵。 */
export function scanVue(code, where) {
  const { descriptor, errors } = sfcParse(code, { filename: where })
  if (errors && errors.length) throw new Error(`${where}: SFC 解析失败 —— ${errors[0].message}`)
  const hits = []
  let seen = 0
  for (const block of [descriptor.script, descriptor.scriptSetup]) {
    if (!block) continue
    hits.push(...scanJs(block.content, `${where} <script>`))
    seen++
  }
  if (descriptor.template) {
    const errs = []
    const ast = compileDomParse(descriptor.template.content, {
      onError: e => errs.push(String(e.message || e)),
    })
    if (errs.length) throw new Error(`${where}: template 编译失败（同一份模板 vite 也编不过）—— ${errs[0]}`)
    const exprs = []
    walkAst(ast, n => {
      if (typeof n.type !== 'number') return
      if (n.type === 7 /* DIRECTIVE */ && n.exp && typeof n.exp.content === 'string') exprs.push({ code: n.exp.content, line: (n.loc ? n.loc.start.line : 1) })
      if (n.type === 5 /* INTERPOLATION */) {
        const c = n.content
        const s = typeof c === 'string' ? c : (c && typeof c.content === 'string' ? c.content : '')
        if (s) exprs.push({ code: s, line: (n.loc ? n.loc.start.line : 1) })
      }
    })
    for (const e of exprs) {
      for (const h of scanExpr(e.code, `${where}:${e.line} 模板表达式`)) hits.push({ ...h, line: h.line + e.line - 1 })
      seen++
    }
  }
  return { hits, seen }
}

/* 全仓扫描。返回 {files, hits, seen}：
   `seen[rel]` = 这个文件里**真的被解析过的 JS 片段数**（`.js` 整份算 1；`.vue` = script 块 + 每个模板
   表达式；`.html` = 每个 `<script>` 块 + 每个内联处理器/插值）。它是「闸门到底看进去了多少」的度量，
   用来钉住「抽片段的活儿悄悄退化成 0 ⇒ 永远绿」这种假绿。 */
export function scanRepo() {
  const files = [
    ...walk(join(REPO, 'frontend-crawl/src'), /\.(js|vue|html)$/),
    ...walk(join(REPO, 'frontend-agent/src'), /\.(js|vue|html)$/),
    ...walk(join(REPO, 'frontend-extraction/src'), /\.(js|vue|html)$/),
    ...walk(join(REPO, 'src/octoever/static'), /\.(js|vue|html)$/),
  ]
  const hits = []
  const seen = {}
  const scripts = {}
  const bump = (rel, n) => { seen[rel] = (seen[rel] || 0) + n }
  for (const rel of files) {
    const full = join(REPO, rel)
    const src = readFileSync(full, 'utf8')
    const name = basename(rel)
    try {
      if (name.endsWith('.vue')) {
        const r = scanVue(src, rel)
        for (const h of r.hits) hits.push({ file: rel, ...h })
        bump(rel, r.seen)
      } else if (name.endsWith('.html')) {
        const blocks = extractScripts(src)
        scripts[rel] = blocks.length
        for (const s of blocks) {
          const where = rel + ':' + s.line + ' <script>'
          for (const h of scanJs(normalizePlaceholders(s.code), where)) hits.push({ file: rel, line: h.line + s.line - 1, name: h.name })
          bump(rel, 1)
        }
        for (const a of extractMarkupJs(src)) {
          for (const h of scanExpr(a.code, `${rel}:${a.line} ${a.where}`)) hits.push({ file: rel, line: h.line + a.line - 1, name: h.name })
          bump(rel, 1)
        }
      } else {
        for (const h of scanJs(src, rel)) hits.push({ file: rel, ...h })
        bump(rel, 1)
      }
    } catch (e) {
      hits.push({ file: rel, line: 0, name: 'PARSE-FAIL', detail: e.message })
    }
  }
  return { files, hits, seen, scripts }
}

function describeHits(hits) {
  return hits.map(h => `${h.file}:${h.line} → ${h.name}${h.detail ? ' (' + h.detail + ')' : ''}`).join('\n')
}

describe('扫描器自测（合成输入，钉住「AST 看得见什么」）', () => {
  it('真调用会被抓到：裸调用与 window. 调用', () => {
    const hits = scanJs("alert('x'); window.confirm('y'); globalThis.prompt('z')", 'synthetic')
    expect(hits.map(h => h.name)).toEqual(['alert', 'window.confirm', 'globalThis.prompt'])
  })

  it('🔴 注释里的 confirm / alert **不算命中**（这是「去注释再 grep」做不到的那一半）', () => {
    const hits = scanJs([
      "// 这里以前是 confirm('删掉吗'）",
      "/* alert('x') */",
      "const s = \"confirm('y')\"",
      "const t = `prompt('z')`",
      "const re = /filename\\*?=(?:UTF-8'')?\"?([^\";]+)\"?/i",
      "doThing()",
    ].join('\n'), 'synthetic')
    expect(hits).toEqual([])
  })

  it('正则里带引号也不会让后面的真调用漏掉（手写分词器会在这里失去字符串态）', () => {
    const hits = scanJs([
      "const re = /filename\\*?=(?:UTF-8'')?\"?([^\";]+)\"?/i",
      "if (re.test(x)) confirm('真的删吗')",
    ].join('\n'), 'synthetic')
    expect(hits.map(h => h.name)).toEqual(['confirm'])
  })

  it('HTML：`<script>` 里的调用 + 标签内联处理器里的调用都算', () => {
    const html = '<div onclick="alert(\'内联\')"><script>if (x) { confirm(\'块里\') }</script></div>'
    const scriptHits = extractScripts(html).flatMap(s => scanJs(s.code, 'synthetic'))
    expect(scriptHits.map(h => h.name)).toEqual(['confirm'])
    const handlerHits = extractMarkupJs(html).flatMap(a => scanExpr(a.code, 'synthetic'))
    expect(handlerHits.map(h => h.name)).toEqual(['alert'])
  })

  it('HTML：`@click` / `v-on:` 也抓（无构建 Vue 页的处理器就写在属性里）', () => {
    const html = '<button @click="prompt(\'名字\')" v-on:keydown="alert(1)">x</button>'
    expect(extractMarkupJs(html).flatMap(a => scanExpr(a.code, 's')).map(h => h.name))
      .toEqual(['prompt', 'alert'])
  })

  it('HTML：在 DOM 模板的 `{{ }}` 插值也抓（user.html 一处就有 246 个，`<script>` 里一个字没有）', () => {
    const html = '<div>{{ confirm(\'插值\') }}</div>'
    expect(extractMarkupJs(html).flatMap(a => scanExpr(a.code, 's')).map(h => h.name)).toEqual(['confirm'])
  })

  it('HTML：`<style>` 段里的 CSS 不算（board.html 的内联 SVG 背景就在里面）', () => {
    const html = '<style>.x{background:url("data:image/svg+xml;utf8,<svg xmlns=%22http://www.w3.org/2000/svg%22/>")}</style><b>x</b>'
    expect(extractMarkupJs(html)).toEqual([])
  })

  it('HTML：服务端占位符被换掉（不炸），字符串里的 `{{message}}` 原样留着也不炸', () => {
    const ok = extractScripts('<script>window.N = {{UPLOAD_MAX_BATCH}};</script>')[0]
    expect(() => scanJs(normalizePlaceholders(ok.code), 'synthetic')).not.toThrow()
    // `{{…}}` 只换白名单那两个：其余是**内容**（user.html 的告警模板文案 / 注释里的省略号）
    const tpl = extractScripts('<script>const T = { ph: \'{"m":"{{message}}"}\' }</script>')[0]
    expect(normalizePlaceholders(tpl.code)).toContain('{{message}}')
    expect(() => scanJs(normalizePlaceholders(tpl.code), 'synthetic')).not.toThrow()
    // 反向：白名单里的名字必须真的被服务端替换（不许自己编一个 ⇒ 那样会把代码位置的 `{{…}}` 一起抹掉）
    const main = readFileSync(join(REPO, 'src/octoever/main.py'), 'utf8')
    for (const name of SERVER_PLACEHOLDERS) {
      expect(main, `main.py 里没有替换 {{${name}}} —— 白名单与它不同步`).toContain('"{{' + name + '}}"')
    }
  })

  it('Vue SFC：script 与 template 两侧都扫（🔴 编译器那棵树是**数字** type，只认字符串会一个都收不到）', () => {
    const sfc = `<template><button @click="confirm('t')">x</button><i>{{ prompt('i') }}</i></template>
<script>export default { methods: { f(){ alert('s') } } }</script>`
    const r = scanVue(sfc, 'synthetic.vue')
    expect(r.hits.map(h => h.name).sort()).toEqual(['alert', 'confirm', 'prompt'])
    expect(r.seen).toBe(3)   // 1 个 script 块 + 2 个模板表达式（`@click` 与 `{{ }}`）
  })

  it('SFC 的 `<template>` 编译不过 ⇒ 抛（同一份模板 vite 也编不过，不许静默跳过）', () => {
    expect(() => scanVue('<template><div></template>', 'bad.vue')).toThrow()
  })
})

describe('全仓零原生弹窗', () => {
  const { files, hits, seen, scripts } = scanRepo()
  const total = Object.values(seen).reduce((a, b) => a + b, 0)
  const scriptTotal = Object.values(scripts).reduce((a, b) => a + b, 0)

  it('清单哨兵：四个根都真的扫到了文件（防「glob 写错 ⇒ 0 个文件 ⇒ 永远绿」）', () => {
    expect(files.length).toBeGreaterThan(40)
    for (const root of ['frontend-crawl/src', 'frontend-agent/src', 'frontend-extraction/src', 'src/octoever/static']) {
      expect(files.some(f => f.startsWith(root + '/')), `${root} 下一个文件都没扫到`).toBe(true)
    }
    // 再钉几个「必须有」的具体文件：它们的路径/后缀变了，本闸门会立刻红
    expect(files).toContain('src/octoever/static/js/app.js')
    expect(files).toContain('src/octoever/static/board.html')
    expect(files).toContain('frontend-extraction/src/App.vue')
    expect(files.some(f => f.startsWith('frontend-agent/src/views/'))).toBe(true)
  })

  /* 覆盖度哨兵：光有「文件数」还不够 —— 真看不看得见代码，取决于**每个文件里被解析的 JS 片段数**。
     抽片段的活儿一坏（脚本正则断了 / 模板走不到 / 插值没抓），片段数会掉到 0，而下面的
     「零命中」照样绿。阈值取实测值的一半左右：正常漂移不打扰，退化立刻红。 */
  it('覆盖度哨兵：解析到的 JS 片段数够多，且关键文件都真的看进去了', () => {
    expect(total).toBeGreaterThan(1500)   // 实测 7139
    // `<script>` 块的抽取也要单独钉住：只数「片段总数」时，脚本正则悄悄断掉还能被插值撑住
    expect(scriptTotal).toBeGreaterThanOrEqual(10)   // 实测 16：留一半余量，退化才红
    for (const rel of ['src/octoever/static/user.html', 'src/octoever/static/docs.html', 'src/octoever/static/board.html']) {
      expect(scripts[rel], `${rel} 的内联 <script> 一个都没抽到`).toBeGreaterThanOrEqual(1)
    }
    expect(seen['src/octoever/static/user.html']).toBeGreaterThan(150)   // 246 个插值 + 大段 script
    expect(seen['src/octoever/static/js/app.js']).toBe(1)                // 整份 .js 算 1 片
    expect(seen['frontend-extraction/src/App.vue']).toBeGreaterThan(10)  // script + 一堆模板表达式
    expect(seen['src/octoever/static/docs.html']).toBeGreaterThan(3)
    // 第三方 vendored 包不进闸门（压缩过的产物没法改，混进来只会制造噪声）
    expect(files.some(f => f.includes('/js/lib/'))).toBe(false)
  })

  it('没有任何原生 confirm / alert / prompt', () => {
    expect(hits, '\n' + describeHits(hits) + '\n').toEqual([])
  })
})
