/* 反馈层扫描器（第 ⑤ 项）—— 被 `feedback-contract.test.js` 与一次性审计探针共用。
   ⛔ 放在 `__tests__/` 下是有意的：`walk()` 会跳过这个目录，所以本文件不会被当成被测源码。

   为什么要扫源码：本仓 `frontend-extraction` 没有 UI 测试运行器（没有 DOM 断言、没有
   `@vue/test-utils`），「构建通过」**证明不了**任何一处 catch 真的写了提示。这里退一步，
   用 AST 做**结构性**断言：每个 api 调用点有没有守护、写失败的守护里有没有回执。
   ⚠️ 它只保证「有回执」，不保证文案好、也不保证回执**看得见** —— 那要靠人眼看一遍。*/
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse as babelParse } from '@babel/parser'
import { parse as sfcParse } from '@vue/compiler-sfc'

export const SRC = fileURLToPath(new URL('..', import.meta.url))

/* 🔴 两类豁免标记，都必须带理由。**粒度有两档，按语义选**：
     · 函数头（函数自己的头注释里）—— 整个函数的写操作都免（例：逐文件上传的 `uploadOne`，
       它只有一个写点；函数名叫 `uploadOne` 就说明了粒度）；
     · 调用点（写在**那一行的行尾注释**里）—— 只有这一个调用免（例：主写之外附加的留痕请求）。
       🔴 用函数头去免「函数里只有一个调用点的特殊情形」，会把**同函数里真正该报错的主写**一起放过。*/
export const SILENT_OK = '@silent-ok'
export const NO_TOAST_OK = '@no-toast-ok'

/* `'success'` 白名单：只有「动作结果**在界面本身读不到**」的调用点才允许弹这条。
   已复制 / 已重新推送 —— 剪贴板与出站推送在这屏上没有任何别的回执。
   新增一条就会让用例红 ⇒ 逼一次有意识的决定，⛔ 别顺手往白名单里加。 */
export const SUCCESS_OK = [
  'views/AlertsView.vue::resendAlert',
  'views/ReviewDeskView.vue::copyJsonOutput',
  'views/TasksView.vue::copyJsonOutput',
]

/* 允许出现的**函数头**标记 —— 白名单，撒到别处就红。 */
export const MARK_OK = [
  'stores/models.js::test [no-toast]',
  'views/DagFlowView.vue::aiSummary [no-toast]',
  'views/DagView.vue::uploadOne [no-toast]',
  'views/TasksView.vue::batchSaveToDb [no-toast]',
  'views/TasksView.vue::resumeIfQueued [silent]',
  'views/TasksView.vue::saveOneToDb [no-toast]',
  'views/TasksView.vue::uploadOne [no-toast]',
  'views/TasksView.vue::validateDir [no-toast]',
]
/* 允许出现的**调用点**标记（行尾注释）—— 同样是白名单。 */
export const LINE_MARK_OK = [
  'views/TasksView.vue::saveResultEdit [silent]',
]

function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) { if (n !== '__tests__') walk(p, out) }
    else if (/\.(js|vue)$/.test(n)) out.push(p)
  }
  return out
}

function scriptsOf(file) {
  const raw = readFileSync(file, 'utf8')
  if (file.endsWith('.js')) return [raw]
  const { descriptor } = sfcParse(raw, { filename: file })
  return [descriptor.script?.content, descriptor.scriptSetup?.content].filter(Boolean)
}

const SKIP = new Set(['loc', 'start', 'end', 'range', 'tokens', 'comments',
                      'leadingComments', 'trailingComments', 'innerComments', 'extra'])
const FUNC = new Set(['FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression'])
const children = node => Object.keys(node).flatMap(k => {
  if (SKIP.has(k)) return []
  const v = node[k]
  if (Array.isArray(v)) return v.filter(c => c && typeof c.type === 'string')
  return v && typeof v.type === 'string' ? [v] : []
})

function fnName(node, parent) {
  if (node.type === 'FunctionDeclaration' && node.id) return node.id.name
  if (node.type === 'FunctionExpression' && node.id) return node.id.name
  if (parent?.type === 'VariableDeclarator' && parent.id?.type === 'Identifier') return parent.id.name
  if (parent?.type === 'ObjectProperty' || parent?.type === 'ObjectMethod') return parent.key?.name || parent.key?.value || '?'
  return '(匿名)'
}

const isApiCall = n => n.type === 'CallExpression' && n.callee?.type === 'MemberExpression' &&
                       !n.callee.computed && n.callee.property?.name === 'api'
/* `x.t(...)` —— 本仓的提示入口（store 里 `app.t`，宿主页面同） */
const isToastCall = n => n.type === 'CallExpression' && n.callee?.type === 'MemberExpression' &&
                         !n.callee.computed && n.callee.property?.name === 't'
const isSuccessToast = n => isToastCall(n) && n.arguments.some(a => a.type === 'StringLiteral' && a.value === 'success')
const isCatchChain = n => n.type === 'CallExpression' && n.callee?.type === 'MemberExpression' &&
                          !n.callee.computed && n.callee.property?.name === 'catch' &&
                          n.arguments[0] && FUNC.has(n.arguments[0].type)

function collectCalls(root) {
  const found = []
  const stack = [root]
  while (stack.length) {
    const n = stack.pop()
    if (!n || typeof n.type !== 'string') continue
    if (isApiCall(n) || isToastCall(n)) found.push(n)
    for (const c of children(n)) stack.push(c)
  }
  return found
}

/* 一个脚本里所有 `*.api(...)` 调用点 + 它的守护/回执信息。
   迭代 + 显式 `path`（递归版会静默漏掉命中，别改回去）。 */
export function scanScript(code) {
  const ast = babelParse(code, { sourceType: 'module', plugins: ['jsx'] })
  const out = []
  const stack = [{ node: ast.program, path: [] }]
  while (stack.length) {
    const { node, path } = stack.pop()
    if (!node || typeof node.type !== 'string') continue

    /* ── 提示调用：按**所在函数**记一次（用于 success 白名单） ── */
    if (isSuccessToast(node)) {
      let fn = '(顶层)'
      for (let i = path.length - 1; i >= 0; i--) if (FUNC.has(path[i].type)) { fn = fnName(path[i], path[i - 1]); break }
      out.push({ kind: 'success', fn, start: node.start, line: code.slice(0, node.start).split('\n').length })
    }

    if (isApiCall(node)) {
      /* 方法：第二参对象字面量里的 `method`（缺省 GET）。动态串按「写」处理 —— 宁可要求回执，也别漏一个写操作。 */
      const opt = node.arguments[1]
      let method = 'GET'
      if (opt && opt.type === 'ObjectExpression') {
        const m = opt.properties.find(p => p.key?.name === 'method')
        if (m) method = m.value.type === 'StringLiteral' ? m.value.value : '?动态'
      }
      /* 沿路径收集**全部**守护（不是一个）：`app.api(...).catch(()=>{})` 外面还可能套着 try，
         只认最近的那个会把「外层 try 里明明弹了提示」误判成静默 ⇒ 假红。 */
      const guards = []
      const pushGuard = (node) => {
        const body = node.type === 'BlockStatement' || node.type === 'Program' ? node.body : [node]
        guards.push({ src: code.slice(node.start, node.end), n: body.length })
      }
      for (let i = path.length - 1; i >= 0; i--) {
        const nd = path[i]
        if (nd.type === 'TryStatement' && nd.block === (path[i + 1] || node)) {
          /* 🔴 没有 catch 的 `try`（只有 finally）**不算守护** —— 错误照样飞出去。
             原来这里塞的是字符串 `'<try 无 catch>'`，而判空用的是 `src.trim() === ''` ⇒
             永远不相等 ⇒「catch 体不许是空的」是条**死断言**（绿是零信息）。改用语句数。 */
          if (nd.handler) pushGuard(nd.handler.body)
        } else if (isCatchChain(nd) && code.slice(nd.callee.object.start, nd.callee.object.end).includes('.api(')) {
          pushGuard(nd.arguments[0].body)
        }
      }
      let fn = '(顶层)', fnNode = null
      for (let i = path.length - 1; i >= 0; i--) if (FUNC.has(path[i].type)) { fn = fnName(path[i], path[i - 1]); fnNode = path[i]; break }
      const head = fnNode ? code.slice(fnNode.leadingComments?.[0]?.start ?? fnNode.start, fnNode.start) : ''
      const fnToasts = collectCalls(fnNode || ast.program).filter(isToastCall)
      /* 调用点级标记：写在**这一行**的行尾注释里。只认调用点自己那一行 ——
         不用「所在语句/前一条注释」是因为 Babel 对注释的挂载位置（leading / trailing）
         取决于它后面是 `}` 还是下一条语句，靠它做判据会静默漏判。 */
      const lineNo = code.slice(0, node.start).split('\n').length
      const lineText = code.split('\n')[lineNo - 1] || ''

      out.push({ kind: 'api', start: node.start, line: lineNo, method, fn,
                 guards, fnHasToast: fnToasts.length > 0, fnHead: head,
                 silent: head.includes(SILENT_OK) || lineText.includes(SILENT_OK),
                 noToast: head.includes(NO_TOAST_OK) || lineText.includes(NO_TOAST_OK),
                 markWhere: head.includes(SILENT_OK) || head.includes(NO_TOAST_OK) ? 'fn' : 'line',
                 lineSrc: lineText })
    }

    const next = [...path, node]
    for (const c of children(node)) stack.push({ node: c, path: next })
  }
  /* 🔴 按偏移排序 —— 遍历用的是**栈**（后进先出），`out` 的产出顺序既不是源码顺序也不是深度优先
     的直观顺序。不排的话 `SITES` 的点序看起来像乱序（`.map(at)` 的报错清单会东一条西一条），
     而且任何「第 N 个 = 文件里第 N 个」的直觉都是错的（本批写自测时踩到）。 */
  return out.sort((a, b) => a.start - b.start)
}

export const RAW = walk(SRC).sort().flatMap(f => {
  const rel = relative(SRC, f)
  return scriptsOf(f).flatMap(code => scanScript(code).map(s => ({ ...s, file: rel })))
})
export const SITES = RAW.filter(s => s.kind === 'api')
export const at = s => `${s.file}${s.method !== 'GET' ? ' [' + s.method + ']' : ''} ${s.fn}:${s.line}`

/* 写操作是否**通过了**回执判据，以及**靠哪一条**过的。审计/变异时用它看规则强弱。 */
export function feedbackTier(s) {
  if (s.method === 'GET') return 'read'
  if (s.silent || s.noToast) return 'marked'
  if (s.guards.length === 0) return 'unguarded'
  if (s.guards.some(g => /\.t\(/.test(g.src))) return 'guard-toast'
  return s.fnHasToast ? 'fn-level' : 'none'
}
