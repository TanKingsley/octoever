/* Excel 预览的**解析层**：字节 → 归一化网格模型。⛔ 这里不碰 DOM、不碰 Vue。
 *
 * ## 为什么自己在浏览器里解析（而不是读服务端的解析产物）
 *
 * 服务端那份 `.parsed.txt` 是**给模型看的**，被有损压过两次（`utils/doc_parser.py`）：
 * ① 每行用 `" | "` 拼平 ⇒ **列位置没了**；② 只取前 51 行。它还带一个业务特化：
 * 表头是 `q/question/问题` + `a/answer/sql/答案` 时改排成 Q/A 对、其余列整列丢掉。
 * ⇒ 界面要的"格式、位置"在那一份里**根本不存在**，不是渲染得差。
 *
 * ## 🔴🔴 魔数闸：**必须有**（2026-10-25 实测出来的，⛔ 别删）
 *
 * `XLSX.read()` 对**任意**字节都"成功"：喂 `not a workbook at all` 它回落到
 * CSV/文本解析器，返回一个叫 `Sheet1` 的工作簿（一格里是那串字），**不抛错**；
 * 喂空 Buffer 也一样。⇒ 没有这道闸的话，一个损坏的/改错后缀的文件会被
 * **安安静静画成一张表** —— 用户看到内容不对，界面却什么都没说。
 * 闸的判据（只放三种真身）：
 *   · ZIP（`50 4b 03 04`）—— xlsx / xlsm / xlsb
 *   · OLE2（`d0 cf 11 e0`）—— 97-2003 的 .xls
 *   · 以 `<` 开头的文本 —— Word/WPS「另存为」出来的 HTML 伪 Excel（本仓 `doc_parser`
 *     也认这一类），SheetJS 的 HTML 解析器能读
 * 其余一律 `not-workbook`。⚠️ **普通 CSV 改了后缀也会被拦** —— 这是有意的：
 * 后缀白名单说它是工作簿，内容说不是，就该说出来。
 *
 * ## 上限（与设计稿 §4 一致，改一处就要改那一段文案与判据）
 *
 * `sheetRows` 只限制**行**：zip 解压与工作簿骨架照样全量做 ⇒ 字节闸是挡"解压炸弹"
 * 的唯一一道。截断时 SheetJS 把 `!ref` 改成截断后的范围，原始范围留在 `!fullref`
 * （实测：300 行 + `sheetRows:201` ⇒ `!ref=A1:B201`、`!fullref=A1:B300`；
 * 正好 201 行时**没有** `!fullref`）⇒ 「共 N 行」优先读 `!fullref`，拿不到就如实说
 * 「至少」。
 */

import * as XLSX from 'xlsx'

export const SHEET_CAPS = Object.freeze({
  //: 超过它**不解析**（不是"截断着解析"）：20MB 的 xlsx 解开可能是数百 MB 的对象图。
  maxBytes: 10 * 1024 * 1024,
  //: 显示行数。解析期多读一行（`sheetRows: maxRows + 1`）用来判"还有更多"。
  maxRows: 200,
  //: 显示列数（40 列 = A…AN）。
  maxCols: 40,
  //: 单格显示字数。完整值进 `title`（悬浮可见），⛔ 不静默丢。
  maxCellChars: 300,
  //: 页签数量。
  maxSheets: 20,
})

/** 解析失败。`kind` 决定界面上说哪句话（见 `FilesView` 的 `sheetbad` 一档）。
 *  ⚠️ 三档都**不是**"读不到文件"：字节已经取回来了，是内容的问题。 */
export class SheetParseError extends Error {
  constructor(kind, message) {
    super(message)
    this.name = 'SheetParseError'
    this.kind = kind
  }
}

const KIND_NOT_WORKBOOK = 'not-workbook'
const KIND_CORRUPT = 'corrupt'
const KIND_ENCRYPTED = 'encrypted'
const KIND_TOO_LARGE = 'too-large'

/** 魔数闸（见文件抬头）。`head` 是前若干字节。 */
function looksLikeWorkbook(head) {
  const b = head
  if (b.length >= 4 && b[0] === 0x50 && b[1] === 0x4b && b[2] === 0x03 && b[3] === 0x04) return true
  if (b.length >= 4 && b[0] === 0xd0 && b[1] === 0xcf && b[2] === 0x11 && b[3] === 0xe0) return true
  // HTML / XML 伪 Excel：跳过 BOM 与空白再看第一个字符。
  let i = 0
  if (b.length >= 3 && b[0] === 0xef && b[1] === 0xbb && b[2] === 0xbf) i = 3
  while (i < b.length && (b[i] === 0x20 || b[i] === 0x09 || b[i] === 0x0a || b[i] === 0x0d)) i++
  return i < b.length && b[i] === 0x3c /* '<' */
}

/** 0 → A、25 → Z、26 → AA ……（只用到 40，但别写成 26 个字母的数组）。 */
function colName(i) {
  let s = ''
  let n = i
  while (n >= 0) {
    s = String.fromCharCode(65 + (n % 26)) + s
    n = Math.floor(n / 26) - 1
  }
  return s
}

/** 单格归一：值转字符串、超长截断 + 完整值留给 `title`。 */
function normCell(raw, caps) {
  const v = raw === null || raw === undefined ? '' : String(raw)
  if (v.length <= caps.maxCellChars) return { v, title: '' }
  return { v: v.slice(0, caps.maxCellChars - 1) + '…', title: v }
}

/** 把**已经读出来的**工作簿归一成网格模型。单独导出是为了让检查能直接喂
 *  一个手工拼的工作簿对象（比如"零工作表"这种写不出来的形状）。 */
export function normalizeWorkbook(wb, caps = SHEET_CAPS) {
  const names = Array.isArray(wb && wb.SheetNames) ? wb.SheetNames : []
  const sheets = []
  for (const name of names.slice(0, caps.maxSheets)) {
    const ws = wb.Sheets ? wb.Sheets[name] : null
    if (!ws || !ws['!ref']) {
      // 空表：`!ref` 是 undefined（`aoa_to_sheet([])` 实测如此）⇒ 没有可显示的行。
      sheets.push({ name, cols: [], rows: [], rowNumbers: [],
                    rowStart: 0, colStart: 0, rowsTotal: 0, colsTotal: 0,
                    truncatedRows: false, truncatedCols: false, empty: true })
      continue
    }
    const full = ws['!fullref'] || ws['!ref']
    const start = XLSX.utils.decode_range(ws['!ref'])
    const end = XLSX.utils.decode_range(full)
    const rowStart = start.s.r
    const colStart = start.s.c
    // `!ref` 的起点是**真实位置**（实测：B3:C4 往返后仍是 B3:C4）⇒ 列标与行号从这里起。
    const rowsTotal = end.e.r - rowStart + 1
    const colsTotal = end.e.c - colStart + 1
    const raw = XLSX.utils.sheet_to_json(ws, {
      header: 1, raw: false, defval: '', blankrows: true,
    })
    /* 🔴 `raw`（**未格式化**的值）必须跟着每格一起给 —— 页面内改格子时回填的是它，
       ⛔ 不是 `v`。`v` 是 `raw:false` 的**显示串**：数字 `1234.5` 在千分位格式下是
       `"1,234.50"`、日期是 `"2026/11/7"`。拿显示串回填再保存，服务端会把
       `"1,234.50"` 当**文本**写进单元格（`_looks_numeric` 过不了逗号）——
       数字变成字符串、日期变不成日期，而界面上「已保存」。
       ⚠️ 代价如实记着：日期在文件里本来就是个**序列号**，改它时输入框里显示的就是
       那个数字（如 `45678`）。这是 Excel 的存储形态，不是显示 bug。 */
    const rawVals = XLSX.utils.sheet_to_json(ws, {
      header: 1, raw: true, defval: null, blankrows: true,
    })
    const rows = raw.slice(0, caps.maxRows).map((r, ri) => {
      const out = []
      const rv = rawVals[ri] || []
      for (let c = 0; c < Math.min(colsTotal, caps.maxCols); c++) {
        const cell = normCell(r[c], caps)
        const x = rv[c]
        cell.raw = (x === null || x === undefined || typeof x === 'object')
          ? cell.v : x
        out.push(cell)
      }
      return out
    })
    const cols = []
    for (let c = 0; c < Math.min(colsTotal, caps.maxCols); c++) cols.push(colName(colStart + c))
    const rowNumbers = rows.map((_, i) => rowStart + 1 + i)
    sheets.push({
      name, cols, rows, rowNumbers, rowStart, colStart,
      rowsTotal, colsTotal,
      truncatedRows: rows.length < rowsTotal,
      truncatedCols: cols.length < colsTotal,
      empty: rows.length === 0,
    })
  }
  return {
    sheets,
    sheetCount: names.length,
    omittedSheets: Math.max(0, names.length - sheets.length),
  }
}

/** 字节 → 模型。抛 `SheetParseError`（kind 见上）。 */
export function parseSheetBuffer(bytes, caps = SHEET_CAPS) {
  const buf = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes || 0)
  if (buf.length > caps.maxBytes) {
    const mb = (buf.length / 1024 / 1024).toFixed(1)
    throw new SheetParseError(
      KIND_TOO_LARGE,
      `这份表格约 ${mb} MB，超过在页面里解析的上限（10 MB）—— 请下载后用 Excel 打开。`)
  }
  if (!looksLikeWorkbook(buf.subarray(0, 64))) {
    throw new SheetParseError(
      KIND_NOT_WORKBOOK,
      '文件的内容不是一个 Excel 工作簿（后缀对、内容不对）。文件本身仍可下载。')
  }
  let wb
  try {
    wb = XLSX.read(buf, { type: 'array', sheetRows: caps.maxRows + 1 })
  } catch (e) {
    // ⚠️ 「加密」这一类**造不出夹具**：0.20.3 的 `write({password})` 实测没有真加密，
    //    社区版也解不开带密码的文件（会抛 zip 类错误）。所以这里只做**尽力而为**的
    //    文案分流，⛔ 别假装它被验证过。
    const msg = String((e && e.message) || e)
    if (/password|encrypt/i.test(msg)) {
      throw new SheetParseError(
        KIND_ENCRYPTED,
        '文件有打开密码（加密的工作簿），页面里解不开 —— 请下载后用 Excel 打开。')
    }
    throw new SheetParseError(
      KIND_CORRUPT,
      '文件的结构读不出来（可能已损坏，或者不是真正的 Excel 文件）。文件本身仍可下载。')
  }
  return normalizeWorkbook(wb, caps)
}
