#!/usr/bin/env node
/* 🆕 2026-10-25：**真跑一次** Excel 网格预览的解析层与展示层
 * （`src/lib/sheet.js` + `src/components/SheetPreview.vue`）。
 *
 * ## 为什么需要它（不是"再加一道保险"）
 *
 * 这一批的两条判据**静态检查都抓不住**：
 *   1. `XLSX.read()` 对**任意**字节都"成功"—— 2026-10-25 实测：喂一段乱码它回落到
 *      CSV 解析器、返回一个叫 `Sheet1` 的工作簿**且不抛错**（文件抬头的魔数闸就是
 *      为它写的）。只断言"源码里有 `looksLikeWorkbook`"证明不了它真的拦住了。
 *   2. 日期 / 截断 / 转义这三件事，**只有把真字节喂进去再渲出来**才看得见。
 *      `filesview_struct_check.js` 断的是"源码里有没有这一段"，而渲染坏了时那一段**全都在**。
 *
 * ## 它做什么（四步，产物全在 `os.tmpdir()`，⛔ 不落进仓库）
 *
 * 1. `src/` 整树复制到临时目录 + **软链 `node_modules`**（同 `filesview_render_smoke_check.js`：
 *    `--ssr` 要把 `vue` / `xlsx` 标成外部依赖，那一步就得解析到它们）；
 * 2. `vite build --ssr` 打两份：`lib/sheet.js` 与 `components/SheetPreview.vue`；
 * 3. 用 `xlsx` **现造**夹具（⛔ 不往仓里塞二进制文件）：2 张表 / 日期格 / 长格 /
 *    一个 `<img onerror>` 字符串；写 → 读 → 归一 → 断言；
 * 4. `createSSRApp` + `renderToString` 把模型渲染成 HTML，断言**渲出来的样子**。
 *
 * ⚠️ 与其余检查同一套收尾纪律：**不 `process.exit(1)`**、意料之外的形状**报红不抛异常**，
 *    且构建失败时也**必须走 `report()`**（否则装置收到一段空输出 ⇒ 判"这条变异没红"）。
 *
 * ## 成对断言（`false-green-test-traps` 第 25 条）
 * 凡"不出现 X"的判据都配一条"该出现 X 的时候出现了"的阳性对照：
 *   ⑥ 空表说"空的" / 损坏说"解析不了"、⑦ 截断说"共 300 行" / 3 行那份**不**说。
 */

const fs = require('fs')
const os = require('os')
const path = require('path')
const { spawnSync } = require('child_process')
const { pathToFileURL } = require('url')

const ROOT = path.join(__dirname, '..')

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

process.on('uncaughtException', e => {
  console.log('  ✗ 🔴 检查自身抛异常（多半是临时目录/构建产物没取到就往下用）：'
    + String(e && e.message ? e.message : e).split('\n')[0])
  process.exitCode = 1
})

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'octo-sheet-smoke-'))
function cleanup() {
  try { fs.rmSync(tmp, { recursive: true, force: true }) } catch (e) { /* 清不掉不算红 */ }
}

let copyErr = null
try {
  fs.cpSync(path.join(ROOT, 'src'), path.join(tmp, 'src'), { recursive: true })
  fs.writeFileSync(path.join(tmp, 'vite.config.mjs'),
    "import vue from '@vitejs/plugin-vue'\n"
    + "export default { plugins: [vue()], logLevel: 'error' }\n")
  fs.symlinkSync(path.join(ROOT, 'node_modules'), path.join(tmp, 'node_modules'), 'dir')
} catch (e) { copyErr = e }

const VITE = path.join(ROOT, 'node_modules', 'vite', 'bin', 'vite.js')
function build(entry, out) {
  if (copyErr !== null || !fs.existsSync(VITE)) return null
  return spawnSync(process.execPath, [VITE, 'build', '--ssr', entry,
    '--outDir', out, '--emptyOutDir'], { cwd: tmp, encoding: 'utf8' })
}
const bLib = build('src/lib/sheet.js', 'out-lib')
const bComp = build('src/components/SheetPreview.vue', 'out-comp')

function bundleIn(dir) {
  const p = path.join(tmp, dir)
  if (!fs.existsSync(p)) return null
  const list = fs.readdirSync(p, { recursive: true })
    .filter(f => /\.m?js$/.test(String(f))).map(String)
  return list.length ? path.join(p, list[0]) : null
}
const libFile = bundleIn('out-lib')
const compFile = bundleIn('out-comp')

assert(!!bLib && bLib.status === 0 && !!libFile,
  '① `vite build --ssr` 能打出 `lib/sheet.js` —— 语法错 / 引错模块在这里就红'
  + `（退出码 ${bLib ? bLib.status : '没跑'}`
  + `${bLib && bLib.status !== 0 ? '，stderr：' + String(bLib.stderr || '').split('\n').slice(0, 3).join(' / ') : ''}）`)
assert(!!bComp && bComp.status === 0 && !!compFile,
  '①b `vite build --ssr` 能打出 `components/SheetPreview.vue` —— 模板编译错在这里就红'
  + `（退出码 ${bComp ? bComp.status : '没跑'}`)

async function main() {
  if (!libFile || !compFile || (bLib && bLib.status !== 0) || (bComp && bComp.status !== 0)) {
    // ⛔ 不抛：报红，让"构建失败"这件事在 ✗ 行里看得见（早退也必须走 report()）。
    for (const n of ['②', '③', '④', '⑤', '⑥', '⑦', '⑧', '⑨', '⑩', '⑪']) {
      assert(false, `${n} 🔴 上面两条构建没成功，没法判（记红，⛔ 不记"跳过"）`)
    }
    return
  }
  for (const d of ['out-lib', 'out-comp']) {
    fs.writeFileSync(path.join(tmp, d, 'package.json'), '{"type":"module"}')
  }

  const lib = await import(pathToFileURL(libFile).href)
  const Comp = (await import(pathToFileURL(compFile).href)).default
  const { createSSRApp } = await import('vue')
  const { renderToString } = await import('vue/server-renderer')

  // ⚠️ 用本仓 node_modules 里的那份（⛔ 不是另装一个）：夹具必须与线上同一版行为。
  const XLSX = require(path.join(ROOT, 'node_modules', 'xlsx'))

  async function render(model, extra = {}) {
    const app = createSSRApp(Comp, { model, ...extra })
    try { return { html: await renderToString(app), err: null } }
    catch (e) { return { html: '', err: e } }
  }

  /* ── 夹具一：2 张表 / 日期 / 长格 / HTML 字符串 ────────────────────────── */
  const wb = XLSX.utils.book_new()
  const ws = XLSX.utils.aoa_to_sheet([
    ['名称', '金额', '日期', '备注'],
    ['甲', 1234.5, null, '<img src=x onerror=1>'],
    ['乙', 2, null, 'x'.repeat(400)],
  ])
  // 日期必须是**带格式的数值格**（`z` 是显示格式）：`raw: false` 靠它拿到 '2026-10-25'。
  ws['C2'] = { t: 'n', v: 46320, z: 'yyyy-mm-dd' }
  XLSX.utils.book_append_sheet(wb, ws, '数据')
  XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([['第二张'], [1]]), '第二张')
  const bytes = XLSX.write(wb, { type: 'buffer', bookType: 'xlsx' })

  const m1 = lib.parseSheetBuffer(bytes)

  /* ② 真解析出两张表、位置与列标对得上 */
  const s0 = m1.sheets[0]
  assert(m1.sheets.length === 2 && s0.name === '数据' && m1.sheets[1].name === '第二张'
    && s0.cols.join('') === 'ABCD' && s0.rows.length === 3
    && s0.rowNumbers.join(',') === '1,2,3',
    '② 🔴 真解析出 2 张表，第一张 3 行 × 4 列，列标 `A B C D`、行号 `1 2 3`'
    + `（实得 ${m1.sheets.length} 张、列 ${JSON.stringify(s0.cols)}、`
    + `行号 ${JSON.stringify(s0.rowNumbers)}）`)

  /* ③ 日期是**显示格式**，⛔ 不是序列号 */
  assert(s0.rows[1][2].v === '2026-10-25',
    '③ 🔴 日期格按单元格格式显示成 `2026-10-25`（⛔ 不是 46320）—— 少了 `raw: false`，'
    + `用户看到的就是一串数字（实得 ${JSON.stringify(s0.rows[1][2].v)}）`)

  /* ④ 长格截断 + 完整值进 title */
  const longCell = s0.rows[2][3]
  assert(longCell.v.length <= lib.SHEET_CAPS.maxCellChars && /…$/.test(longCell.v)
    && longCell.title.length === 400,
    '④ 🔴 超长单元格截断到上限、末尾是 `…`、**完整值留在 `title`**（⛔ 不静默丢）'
    + `（实得长度 ${longCell.v.length}、title ${longCell.title.length}）`)

  /* ⑤ 单元格里的 HTML 是**文字**（安全红线；⛔ 这条不能只靠静态断言） */
  const r1 = await render(m1)
  assert(r1.err === null && r1.html.includes('&lt;img') && !r1.html.includes('<img src=x'),
    '⑤ 🔴🔴 单元格值 `<img src=x onerror=1>` 渲成**转义文本**、⛔ 不是元素 —— '
    + '`v-html` 一旦被换回来，上传的表格就能在本源里执行脚本'
    + `（渲染抛错=${r1.err ? r1.err.message : '无'}，转义=${r1.html.includes('&lt;img')}，`
    + `裸标签=${r1.html.includes('<img src=x')}）`)

  /* ⑥ 空表 → 「这张表是空的」；损坏 → 「解析不了」。**成对**，否则两条都可能恒真 */
  const emptyModel = lib.normalizeWorkbook({ SheetNames: ['空表'], Sheets: { 空表: {} } })
  assert(emptyModel.sheets.length === 1 && emptyModel.sheets[0].empty === true,
    '⑥a 前置：`normalizeWorkbook` 认得出空表（`!ref` 缺失 ⇒ empty）—— '
    + `拿不到它，下面那条渲不出东西（实得 ${JSON.stringify(emptyModel.sheets[0] || null)}）`)
  const rEmpty = await render(emptyModel)
  assert(rEmpty.err === null && rEmpty.html.includes('这张表是空的')
    && !rEmpty.html.includes('解析不了'),
    '⑥b 🔴 空表渲成「这张表是空的」，⛔ 不是「解析不了」—— 两者合成一句，'
    + '用户会把一张空表当成坏文件去重传（这正是"空 ≠ 失败"）')
  assert(lib.normalizeWorkbook({ SheetNames: [], Sheets: {} }).sheets.length === 0,
    '⑥c 零工作表 ⇒ 模型里 0 张表（界面据此走 `none`，⛔ 不是 `sheetbad`）')

  /* ⑦ 201 行 ⇒ 只显示 200 行且**说出来**；3 行那份**不**说（阳性/阴性成对） */
  const wbBig = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wbBig,
    XLSX.utils.aoa_to_sheet(Array.from({ length: 300 }, (_, i) => [i + 1, 'x'])), '大表')
  const mBig = lib.parseSheetBuffer(XLSX.write(wbBig, { type: 'buffer', bookType: 'xlsx' }))
  const rBig = await render(mBig)
  assert(mBig.sheets[0].rows.length === 200 && mBig.sheets[0].truncatedRows === true
    && mBig.sheets[0].rowsTotal === 300
    && rBig.html.includes('只显示了前 200 行') && rBig.html.includes('共 300 行'),
    '⑦a 🔴 300 行的表只显示 200 行，且**把「共 300 行」说出来**（`!fullref` 是总数的来源）'
    + `（实得 ${mBig.sheets[0].rows.length} 行、truncated=${mBig.sheets[0].truncatedRows}、`
    + `总数 ${mBig.sheets[0].rowsTotal}）`)
  assert(!r1.html.includes('只显示了前'),
    '⑦b 🔴 阳性/阴性对照：只有 3 行那份**不出现**截断提示 —— 少了这条，'
    + '⑦a 里那句"说出来"可能只是文案常显（恒真）')

  /* ⑧ 损坏 / 不是工作簿：**两种 kind 必须分得开**，且文案非空 */
  let corrupt = null
  try { lib.parseSheetBuffer(bytes.subarray(0, Math.floor(bytes.length / 2))) }
  catch (e) { corrupt = e }
  assert(corrupt && corrupt.name === 'SheetParseError' && corrupt.kind === 'corrupt'
    && String(corrupt.message || '').length > 10,
    '⑧a 🔴 截断的 zip ⇒ `SheetParseError(kind=corrupt)` 且文案非空 '
    + '（⛔ 只断言"抛了个错"：那对"抛错但文案是空串"恒绿）'
    + `（实得 ${corrupt ? corrupt.kind + ' / ' + corrupt.message : '没抛'}）`)

  /* 🔴 这条同时是**魔数闸存在理由**的证明：SheetJS 自己对乱码**不抛错**。 */
  let swAllowed = false
  try { swAllowed = XLSX.read(Buffer.from('not a workbook at all'), { type: 'buffer' }).SheetNames.length > 0 }
  catch (e) { swAllowed = false }
  let notWb = null
  try { lib.parseSheetBuffer(Buffer.from('not a workbook at all')) }
  catch (e) { notWb = e }
  assert(notWb && notWb.kind === 'not-workbook' && swAllowed,
    '⑧b 🔴🔴 魔数闸真的拦住了：SheetJS **自己**会把乱码当成一张叫 `Sheet1` 的可读工作簿'
    + '（不抛错），我们的 `parseSheetBuffer` 必须回 `not-workbook` —— 少了这道闸，'
    + '一个改错后缀的/损坏的文件会被**安安静静画成一张表**'
    + `（SheetJS 放行=${swAllowed}，我们=${notWb ? notWb.kind : '没抛'}）`)

  /* ⑨ 超过字节上限 ⇒ `too-large`（**没试**，不是"试了不成"） */
  let tooBig = null
  try { lib.parseSheetBuffer(new Uint8Array(lib.SHEET_CAPS.maxBytes + 1)) }
  catch (e) { tooBig = e }
  assert(tooBig && tooBig.kind === 'too-large' && /10 MB/.test(tooBig.message),
    '⑨ 🔴 超过 10 MB **不解析**、回 `too-large`，文案里写明上限 —— '
    + `与"解析失败"是两件事（实得 ${tooBig ? tooBig.kind : '没抛'}）`)

  /* ⑩ 多工作表页签 + 行号列真的渲出来了（⛔ 不是只有数据在模型里） */
  assert(r1.html.includes('第二张') && /class="rn"[^>]*>1</.test(r1.html),
    '⑩ 🔴 两张表的**页签**与行号列真的渲出来了 —— 模型对、模板没接上的话，'
    + '用户只看到一张表、且没有任何"位置"')

  /* ⑪ 🆕 2026-11-07 改一格：`editable` 真的接到了模板上，且回填用的是**存储值**。
     ⚠️ 这条钉的是一次真事故：`cellTitle` 里写了裸 `editable.value`（props 必须在
     `props.editable` 上）⇒ 整块渲染抛 `editable is not defined`，而 build 与
     结构断言**全绿**（那是运行期错误）。 */
  const ed = await render(m1, { editable: true })
  const ro = await render(m1, { editable: false })
  assert(!ed.err && /class="[^"]*cell-on/.test(ed.html),
    '⑪ 🔴 `editable` 为真时格子带 `cell-on`（可改要看得出来）—— 传了 prop 却没接进模板'
    + `（实得 err=${ed.err ? String(ed.err.message).split('\n')[0] : '无'}）`)
  assert(!ro.err && !/cell-on/.test(ro.html),
    '⑪b 🔴 阳性对照：`editable` 为假时**没有** `cell-on` —— 少了这条，上面那句'
    + '"可改看得出来"可能只是类名常显（恒真）')
  assert(String(s0.rows[1][2].raw) === '46320',
    '⑪c 🔴 日期格的 `raw` 是**存储值** 46320（⛔ 显示串 `2026-10-25`）—— 回填显示串再'
    + `保存，日期就变成文本了（实得 ${JSON.stringify(s0.rows[1][2].raw)}）`)
}

function report() {
  if (fail.length) {
    console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
    console.log(`\n${fail.length} 条不通过`)
    process.exitCode = 1
  } else {
    console.log(`\n全部 ${ok.length} 条通过`)
  }
  for (const m of ok) console.log('  ✓ ' + m)
  cleanup()
}

main().then(report, e => {
  assert(false, '🔴 检查主体抛异常：' + String(e && e.message ? e.message : e).split('\n')[0])
  report()
})

/* ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）─────
 * 🔴 red 串逐字抄上面 `assert` 的编号（`false-green-test-traps` 第 33 条）。 */
const MUTATIONS = [
  ['S1 魔数闸被删（乱码/改错后缀的文件被安安静静画成一张表）',
   'src/lib/sheet.js',
   [["  if (!looksLikeWorkbook(buf.subarray(0, 64))) {\n", "  if (false) {\n"]],
   '⑧b 🔴'],

  /* ⚠️ 这里改的是**切片**，不是 `sheetRows`：把 `sheetRows` 改成 0 之后，归一化那一步
     照样只留 200 行、「共 300 行」照样说得出来 ⇒ **一条断言都不会红**（实测过一次）。
     `sheetRows` 的另半边（解析期少读）本来就是**看不见**的内存行为，没有断言守它。 */
  ['S2 行上限失效（大表整张塞进 DOM，且不再说"共 N 行"）',
   'src/lib/sheet.js',
   [['    const rows = raw.slice(0, caps.maxRows).map(r => {', '    const rows = raw.map(r => {']],
   '⑦a 🔴'],

  ['S3 单元格不截断（长文本把整行撑爆，完整值也不再进 title）',
   'src/lib/sheet.js',
   [['  if (v.length <= caps.maxCellChars) return { v, title: \'\' }\n', '  return { v, title: \'\' }\n']],
   '④ 🔴'],

  ['S4 日期退回序列号（`raw: false` 被改成 true ⇒ 用户看到 46320）',
   'src/lib/sheet.js',
   [['header: 1, raw: false, defval: \'\', blankrows: true',
     'header: 1, raw: true, defval: \'\', blankrows: true']],
   '③ 🔴'],

  ['S5 截断提示被删（静默少 100 行，界面与"表就这么长"一模一样）',
   'src/components/SheetPreview.vue',
   [['    <div class="pv-sheet-note" v-if="cur && (cur.truncatedRows || cur.truncatedCols)">\n',
     '    <div class="pv-sheet-note" v-if="false">\n']],
   '⑦a 🔴'],

  ['S6 单元格改用 `v-html`（上传表格里的标签在本源里变成元素）',
   'src/components/SheetPreview.vue',
   [['              <template v-else>{{ cell.v }}</template>',
     '              <template v-else><span v-html="cell.v"></span></template>']],
   '⑤ 🔴'],

  ['S7 🆕 可改的格子看不出来（`cell-on` 类没了 ⇒ 用户不知道哪里能点）',
   'src/components/SheetPreview.vue',
   [["                :class=\"{ 'cell-on': editable && !saving }\"\n",
     "                :class=\"{}\""]],
   '⑪ 🔴'],

  ['S8 🆕 回填改成显示串（`cell.raw = cell.v` ⇒ 日期/千分位写回去变成文本）',
   'src/lib/sheet.js',
   [["        cell.raw = (x === null || x === undefined || typeof x === 'object')\n"
     + "          ? cell.v : x\n",
     "        cell.raw = cell.v\n"]],
   '⑪c 🔴'],
]
