/* 台账层解析配置（站点 parse_default / 入口链接 parse_override）统一形态工具（v0.50）。
   一处集中「编辑形态 ↔ 规范落库形态」转换 + 自定义字段类型工具，取代此前散在各组件的
   PO_TEXT_KEYS/PD_TEXT_KEYS/poClean 三份镜像，避免加键后四处漂移。

   编辑形态（编辑器持有，含空占位与字段行内参数）：
     { content_selector,title_selector,selector,pagination,data_path,url_field: string(''占位),
       html_under_json: bool,
       max_pages?: int | undefined,               // undefined = 不声明（随源级）
       include_title?/include_content?: bool,     // 仅真布尔；undefined = 不声明（视觉按 !==false 显示已勾）
       fields?: [{ name, selector, type, length?, precision?, scale? }] }  // type=基类型，参数独立键
   规范形态（落库/后端归一，随 _SITE_PARSE_KEYS + 运行时行为键）：
     { 文本键: 非空 trim 串, html_under_json?: true, max_pages?: int≥1,
       include_*?: 真布尔, fields?: [{ name, selector, type: 规范串 'varchar(100)'/'int' }] }

   后端口径镜像见 source_store._normalize_site_parse / _normalize_fields / parse_coltype·canon_coltype。 */

/* 6 文本选择器键（与后端结构键一致；html_under_json 单独布尔） */
export const PARSE_TEXT_KEYS = ['content_selector', 'title_selector', 'selector', 'pagination', 'data_path', 'url_field']

/* ── 自定义字段列类型（与采集源解析卡同源；v0.42 放开常用 SQL 类型）── */
export const FIELD_SPECS = [
  { value: 'text', label: 'TEXT' },
  { value: 'varchar', label: 'VARCHAR(n)' },
  { value: 'int', label: 'INT' },
  { value: 'bigint', label: 'BIGINT' },
  { value: 'float', label: 'FLOAT' },
  { value: 'double', label: 'DOUBLE' },
  { value: 'decimal', label: 'DECIMAL(p,s)' },
  { value: 'date', label: 'DATE' },
  { value: 'datetime', label: 'DATETIME' },
]
export const FIELD_MAX = 24  // 与后端 _FIELD_MAX 一致

function _clampInt(n, lo, hi, dft) {
  const x = Number(n)
  if (!Number.isFinite(x) || String(n).trim() === '') return dft
  return Math.max(lo, Math.min(hi, Math.trunc(x)))
}
function _hasKind(k) { return FIELD_SPECS.some(s => s.value === k) }

/* 规范串 → 编辑态基类型+参数 {type, length?, precision?, scale?}；无法解析/缺省 → {type:'text'} */
export function parseSpec(spec) {
  if (typeof spec !== 'string') return { type: 'text' }
  const m = /^([a-z]+)(?:\((\d+)(?:,\s*(\d+))?\))?$/.exec(spec.trim().toLowerCase())
  const kind = m && m[1]
  if (!kind || !_hasKind(kind)) return { type: 'text' }
  if (kind === 'varchar') return { type: 'varchar', length: m[2] != null ? _clampInt(m[2], 1, 1000, 255) : 255 }
  if (kind === 'decimal') {
    return {
      type: 'decimal',
      precision: m[2] != null ? _clampInt(m[2], 1, 65, 10) : 10,
      scale: m[3] != null ? _clampInt(m[3], 0, 30, 0) : 0,
    }
  }
  return { type: kind }
}
/* 编辑态 → 规范串（与后端 canon_coltype 同口径：varchar 钳 1-1000 缺省 255；decimal 精度 1-65、小数 0-30 ≤精度 缺省 (10,2)） */
export function composeSpec(f) {
  const kind = f && _hasKind(f.type) ? f.type : 'text'
  if (kind === 'varchar') return `varchar(${_clampInt(f.length, 1, 1000, 255)})`
  if (kind === 'decimal') {
    const p = _clampInt(f.precision, 1, 65, 10)
    const s = Math.min(_clampInt(f.scale, 0, 30, 2), p)
    return `decimal(${p},${s})`
  }
  return kind
}
/* 切到参数化类型时补缺省参数（避免漏填默认成空参）；varchar→255、decimal→(10,2) */
export function seedFieldParams(f) {
  if (f.type === 'varchar' && (f.length == null || f.length === '')) f.length = 255
  if (f.type === 'decimal') {
    if (f.precision == null || f.precision === '') f.precision = 10
    if (f.scale == null || f.scale === '') f.scale = 2
  }
}

/* ── 台账解析配置形态转换 ── */

/* 编辑空形态（无任何声明键；fields 给空数组让「添加字段」按钮可点） */
export function lpBlank() {
  const o = { html_under_json: false }
  for (const k of PARSE_TEXT_KEYS) o[k] = ''
  o.fields = []
  return o
}

/* 规范落库形态（或另一编辑形态）→ 编辑形态：文本回填、html 布尔、max_pages 正整数才带、
   include 真布尔才带、fields 逐条 parseSpec 展开并剔空白行（参数已带的裸基类型行原样保留）。 */
export function lpFill(src) {
  const s = (src && typeof src === 'object') ? src : {}
  const o = lpBlank()
  for (const k of PARSE_TEXT_KEYS) o[k] = String(s[k] || '').trim()
  if (s.html_under_json === true) o.html_under_json = true
  const mp = _pagesOf(s.max_pages)
  if (mp !== undefined) o.max_pages = mp
  for (const k of ['include_title', 'include_content']) {
    if (typeof s[k] === 'boolean') o[k] = s[k]
  }
  if (Array.isArray(s.fields)) {
    o.fields = s.fields
      .map(f => (f && typeof f === 'object')
        ? { name: String(f.name || '').trim(), selector: String(f.selector || '').trim(),
            type: String(f.type || 'text'), length: f.length, precision: f.precision, scale: f.scale }
        : null)
      .filter(Boolean)
      .map(rowToEdit)
      .filter(f => f.name || f.selector)  // 存量空行剔除，避免白占一行
  }
  return o
}

/* 单条字段 → 编辑行：type 若是裸基类型且已带数值参数则原样保留；否则当规范串 parseSpec 展开 */
function rowToEdit(f) {
  const t = String(f.type || 'text').trim().toLowerCase()
  const bare = _hasKind(t) && !/\(/.test(t)
  if (bare) {
    return { name: f.name, selector: f.selector, type: t,
             length: f.length, precision: f.precision, scale: f.scale }
  }
  const { type, length, precision, scale } = parseSpec(t)
  return { name: f.name, selector: f.selector, type, length, precision, scale }
}

/* 编辑形态 → 规范落库形态（写前剔空/类型化；对应后端 _normalize_site_parse）。
   文本剔空、html 仅 true、max_pages 正整数、include 真布尔、fields 过滤 name+selector 非空后
   composeSpec 成规范串（去重名首留、上限 FIELD_MAX）。全空 → {}。 */
export function lpClean(o) {
  const s = (o && typeof o === 'object') ? o : {}
  const out = {}
  for (const k of PARSE_TEXT_KEYS) {
    const v = String(s[k] || '').trim()
    if (v) out[k] = v
  }
  if (s.html_under_json === true) out.html_under_json = true
  const mp = _pagesOf(s.max_pages)
  if (mp !== undefined) out.max_pages = mp
  for (const k of ['include_title', 'include_content']) {
    if (typeof s[k] === 'boolean') out[k] = s[k]
  }
  if (Array.isArray(s.fields)) {
    const rows = []
    const seen = new Set()
    for (const f of s.fields) {
      if (!f || typeof f !== 'object') continue
      const name = String(f.name || '').trim()
      const selector = String(f.selector || '').trim()
      if (!name || !selector || seen.has(name)) continue
      seen.add(name)
      rows.push({ name, selector, type: composeSpec(f) })
      if (rows.length >= FIELD_MAX) break
    }
    if (rows.length) out.fields = rows
  }
  return out
}

/* 判"本层有声明"：任一文本非空 / html true / max_pages / include 真布尔 / fields 非空 */
export function lpMeaningful(o) {
  const s = (o && typeof o === 'object') ? o : {}
  for (const k of PARSE_TEXT_KEYS) if (String(s[k] || '').trim()) return true
  if (s.html_under_json === true) return true
  if (_pagesOf(s.max_pages) !== undefined) return true
  if (typeof s.include_title === 'boolean' || typeof s.include_content === 'boolean') return true
  return Array.isArray(s.fields) && s.fields.some(f => String((f && f.name) || '').trim())
}

/* 规范形态的「声明键数」（站点台账继承提示用）：非空文本 / html true / max_pages / include 真布尔 /
   fields 有效条数（按 name 计），逐项各计 1。0 = 该层没声明任何解析。 */
export function lpDeclaredCount(o) {
  const s = (o && typeof o === 'object') ? o : {}
  let n = 0
  for (const k of PARSE_TEXT_KEYS) if (String(s[k] || '').trim()) n++
  if (s.html_under_json === true) n++
  if (_pagesOf(s.max_pages) !== undefined) n++
  for (const k of ['include_title', 'include_content']) if (typeof s[k] === 'boolean') n++
  if (Array.isArray(s.fields)) n += s.fields.filter(f => String((f && f.name) || '').trim()).length
  return n
}

/* ── 自定义字段名的两类**静默失败**（都以「配了却不生效」告终，与 include_* 开关那个坑同族）──

   ① 撞系统保留名：字段各自落成独立列，撞 url/content/title/… 会覆盖语义列，故 source_store
      `_normalize_fields` 保存时直接 `continue` 丢弃 —— 不报错、不回传任何信号，表里就是少一列。
      最坑的是 title/content：落库表本来就**有**这两列（引擎内置字段），用户看到列在、有值，
      会以为自定义那行配成功了，其实早被丢了。
   ② 重名：归一与 lpClean 均「首条生效」，后面的静默丢。

   保留名清单**由后端 GET /crawl/config 下发**（reserved_field_names），前端不维护镜像 ——
   后端加一个名字（如后加的 site_name/site_domain）前端自动跟上，不会漂移。配置没加载到就整体
   不提示（宁可不提示，也不误报）。 */
let _reservedFieldNames = []
/* 由 stores/sources.js 在 crawlConfig 装载后调用；传空/非数组 = 关闭该检查（降级，不误报） */
export function setReservedFieldNames(list) {
  _reservedFieldNames = Array.isArray(list) ? list.map(x => String(x)).filter(Boolean) : []
}

/* 单行字段名自检 → 文案（'' = 无问题）。index/rows 用于重名判定（与前序行比）。 */
export function fieldNameIssue(name, index, rows) {
  const n = String(name || '').trim()
  if (!n) return ''   // 空名行由 lpClean/_normalize_fields 整体剔除，不算错
  if (_reservedFieldNames.includes(n)) {
    return `「${n}」是系统保留字段名（与落库语义列 / 内部键撞名），保存时会被静默丢弃 —— 请改用别的名字`
  }
  const list = Array.isArray(rows) ? rows : []
  for (let i = 0; i < index && i < list.length; i++) {
    if (String((list[i] && list[i].name) || '').trim() === n) {
      return `「${n}」与第 ${i + 1} 行重名，只有靠前的那个会生效`
    }
  }
  return ''
}

/* 结构性缺参自检：返回问题文案数组（[] = 通过），编辑器就地红字提示与各保存入口提交前拦截共用。
   html_under_json 的语义是「data_path 指向的那段内容是 HTML 片段」，再由条目选择器在片段里二次抽链；
   缺 data_path 时合规/引擎会掉进 JSON 数组分支，报「未返回可用条目（data_path=根（响应须为数组）
   url_field=url）」这种看着像接口坏了的错，其实是本层配置缺参。 */
export function lpIssues(o) {
  const s = (o && typeof o === 'object') ? o : {}
  const out = []
  if (s.html_under_json === true) {
    if (!String(s.data_path || '').trim()) {
      out.push('勾选了「该列表数据路径是 HTML 片段」，但「列表数据路径」为空——该路径应指向 JSON 里那段 HTML 字符串（如 data.html）')
    }
    if (!String(s.selector || '').trim()) {
      out.push('「该列表数据路径是 HTML 片段」还需「条目选择器」在片段里二次抽链（如 a.fl）')
    }
  }
  return out
}

/* 保存前自检**总口径** = 结构缺参（lpIssues）+ 自定义字段名（保留名 / 重名）。
   各保存入口统一调这个；编辑器内联红字仍分别走 lpIssues（结构块）与 fieldNameIssue（逐行）——
   分开是为了不让同一句红字在卡里显示两遍。 */
export function lpSaveIssues(o) {
  const s = (o && typeof o === 'object') ? o : {}
  const out = lpIssues(o)
  if (Array.isArray(s.fields)) {
    s.fields.forEach((f, i) => {
      const msg = fieldNameIssue(f && f.name, i, s.fields)
      if (msg) out.push(msg)
    })
  }
  return out
}

/* 声明式正整数（镜像后端 _max_pages_declared：空/非法/0 → undefined = 不声明，不做 ceiling 钳制留待后端） */
function _pagesOf(raw) {
  if (raw === undefined || raw === null || raw === '') return undefined
  const x = Number(raw)
  if (!Number.isFinite(x) || x < 1) return undefined
  return Math.trunc(x)
}

/* include 开关视觉口径：与源级 parse 一致 —— 未声明也显示「保留」（源级缺省即抓） */
export function lpIncludeOn(v) { return v !== false }
