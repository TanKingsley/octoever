/* 台账层解析配置（站点 parse_default / 入口链接 parse_override）统一形态工具（v0.50）。
   一处集中「编辑形态 ↔ 规范落库形态」转换 + 自定义字段类型工具，取代此前散在各组件的
   PO_TEXT_KEYS/PD_TEXT_KEYS/poClean 三份镜像，避免加键后四处漂移。

   编辑形态（编辑器持有，含空占位与字段行内参数）：
     { content_selector,title_selector,selector,pagination,data_path,url_field,
       attachment_selector, link_url_regex, link_url_template: string(''占位),
       html_under_json: bool, embedded_list: 'auto'|'off',
       request_method: ''|'POST', request_body: string(''占位),  // v0.67 直连 POST 列表接口
       max_pages?: int | undefined,               // undefined = 不声明（随源级）
       include_title?/include_content?: bool,     // 仅真布尔；undefined = 不声明（视觉按 !==false 显示已勾）
       fields?: [{ name, selector, type, length?, precision?, scale? }] }  // type=基类型，参数独立键
   规范形态（落库/后端归一，随 _SITE_PARSE_KEYS + 运行时行为键）：
     { 文本键: 非空 trim 串, html_under_json?: true, embedded_list?: 'off', max_pages?: int≥1,
       include_*?: 真布尔, fields?: [{ name, selector, type: 规范串 'varchar(100)'/'int' }] }

   后端口径镜像见 source_store._normalize_site_parse / _normalize_fields / parse_coltype·canon_coltype。 */

/* 文本选择器键（与后端结构键一致；html_under_json 单独布尔）。attachment_selector 是 v0.63 的
   附件链接选择器 —— 同为「非空即声明」的文本键，故并入本表，lpBlank/lpFill/lpClean/lpMeaningful
   与差异视图自动跟上。它的两个**行为**键（mode / min_chars）在下面单独带。
   v0.85 的 link_url_regex / link_url_template 同理并入：两键都是「非空即声明」的文本键，
   且**后端不做配对归一**（未配对的值照样落库，合法性交给合规配置自检驳回 —— 悄悄丢掉
   用户刚写的正则是本仓点名过的失败形态），所以它们必须是两条独立文本键，不能折成一条。 */
export const PARSE_TEXT_KEYS = ['content_selector', 'title_selector', 'selector', 'pagination', 'data_path', 'url_field', 'attachment_selector', 'link_url_regex', 'link_url_template']

/* 附件正文（v0.63）的两个行为键：台账层**声明式**——只有用户显式选/填才落键，留空=随源级。
   与 max_pages/include_* 同纪律（未声明键不参与覆盖，不能落默认值去盖归属源）。 */
export const ATTACHMENT_MODES = ['fallback', 'append', 'file_only']
/* 取值 → 人话（覆盖提示行会原样码出 `fallback` / `append`，用户对不上号；选择器类保持原文，
   那正是用户要找的东西，故只在行为键上做映射）。**措辞与 AttachmentFields.vue 的下拉同源**
   —— 下拉直接遍历本表生成选项，不再手写一份拷贝。 */
export const ATTACHMENT_MODE_LABELS = {
  fallback: '正文过短才用附件',
  append: '正文后追加附件',
  file_only: '只下载原件，不并入正文',
}
export const ATTACHMENT_MIN_CHARS_DEFAULT = 200

/* 直连 POST 列表接口（v0.67）的**请求形态**两个键：request_method / request_body。
   同为台账层**声明式**行为键（留空 = 随源级），但比附件那组更严 —— 后端 `_normalize_site_parse`
   只认字面 `"POST"`，故下拉只有 POST 一项（写 `GET` 的语义是「不改变源级」，落了键反而把
   归属源声明的 POST 顶掉）。 */
export const REQUEST_METHODS = ['POST']
export const REQUEST_METHOD_LABELS = { POST: 'POST 直连' }

/* 请求方法归一（**只区分「是不是 POST」**）：与后端 `_request_method_value` /
   `routes._parse_sensitive_key` 三处同口径 —— 大小写不敏感，其余（含 `GET`/空/垃圾）一律
   折叠成 `''`（= 不声明）。折叠而非保留字面值，是因为存量源落库恒为 `"GET"`、而前端没配过时
   不带这个键，两边按字面比会让「只改个名保存」被判成敏感变更、无端打回重新审批。 */
export function _reqMethodOf(raw) {
  return String(raw || '').trim().toUpperCase() === 'POST' ? 'POST' : ''
}

/* 请求体归一：**原样保留**（JSON 的缩进/换行是用户自己的事，trim 内部会改字节）。
   空串/纯空白/非字符串 = 未声明。与后端 `_request_body_value` 同口径。 */
export function _reqBodyOf(raw) {
  return typeof raw === 'string' && raw.trim() ? raw : ''
}

/* ── 自定义字段列类型（与采集源解析卡同源；v0.42 放开常用 SQL 类型）── */
export const FIELD_SPECS = [
  { value: 'text', label: 'TEXT' },
  { value: 'longtext', label: 'LONGTEXT' },   // 正文类字段超 64KB 必须用它（TEXT 上限会静默丢行）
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
  // 附件两个行为键给 '' 空串占位（与文本键同形）：留空 = 不声明（随源级），lpClean 会剔掉。
  // 不给占位的话，编辑形态里是 undefined，select 的 v-model 匹配不到任何 option，
  // 「随源级」那一项显示成没选中 —— 用户看不出本层到底声明没声明。
  const o = { html_under_json: false, embedded_list: 'auto', attachment_mode: '', attachment_min_chars: '',
              request_method: '', request_body: '' }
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
  // embedded_list：只带非默认值 'off'（缺省 auto，与后端 _normalize_parse 同口径）
  if (String(s.embedded_list || '') === 'off') o.embedded_list = 'off'
  const mp = _pagesOf(s.max_pages)
  if (mp !== undefined) o.max_pages = mp
  // 附件行为键：只有**显式声明**才带（'fallback' 也算声明 —— 它是把站点的 append 拉回默认的立场）
  if (ATTACHMENT_MODES.includes(String(s.attachment_mode || ''))) o.attachment_mode = String(s.attachment_mode)
  const amc = _minCharsOf(s.attachment_min_chars)
  if (amc !== undefined) o.attachment_min_chars = amc
  // 请求形态（v0.67）：同样只带**显式声明**（`GET` 折叠成空 = 不声明，见 _reqMethodOf）
  o.request_method = _reqMethodOf(s.request_method)
  o.request_body = _reqBodyOf(s.request_body)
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
  // 只有 'off' 才落库（auto 是缺省，写了等于没写，还会把台账 diff 表撑出噪声行）
  if (String(s.embedded_list || '') === 'off') out.embedded_list = 'off'
  const mp = _pagesOf(s.max_pages)
  if (mp !== undefined) out.max_pages = mp
  // 附件行为键（v0.63）：同「显式声明才落」纪律；注意 `0` 是合法阈值，不能写成 `if (v)` 把它吞掉
  if (ATTACHMENT_MODES.includes(String(s.attachment_mode || ''))) out.attachment_mode = String(s.attachment_mode)
  const amc = _minCharsOf(s.attachment_min_chars)
  if (amc !== undefined) out.attachment_min_chars = amc
  // 请求形态（v0.67）：**成对**才落键。半声明在这里折掉（而非照落）—— 后端 _normalize_site_parse
  // 本来就不认半声明，前端若照发，落库结果与提交的 payload 不一致，源表单的「这次改了什么」
  // 比较会来回翻。用户的输入**不会**因此白填：lpIssues 在保存前就红字拦下了（各保存入口都调）。
  const rm = _reqMethodOf(s.request_method)
  const rb = _reqBodyOf(s.request_body)
  if (rm && rb) {
    out.request_method = rm
    out.request_body = rb
  }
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
  if (String(s.embedded_list || '') === 'off') return true
  if (_pagesOf(s.max_pages) !== undefined) return true
  if (ATTACHMENT_MODES.includes(String(s.attachment_mode || ''))) return true
  if (_minCharsOf(s.attachment_min_chars) !== undefined) return true
  // 请求形态：两键**成对**才算一层声明（后端 _normalize_site_parse 同口径 —— 半声明不落键，
  // 这里若按单键判「有声明」，开关会亮着但后端什么都没存）
  if (_reqMethodOf(s.request_method) && _reqBodyOf(s.request_body)) return true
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
  if (String(s.embedded_list || '') === 'off') n++
  if (_pagesOf(s.max_pages) !== undefined) n++
  if (ATTACHMENT_MODES.includes(String(s.attachment_mode || ''))) n++
  if (_minCharsOf(s.attachment_min_chars) !== undefined) n++
  // 请求形态两键算**一项**声明（成对落地，见 lpMeaningful；按两个键各计 1 会把「配了一个 POST」
  // 显示成「覆盖了 2 项」）
  if (_reqMethodOf(s.request_method) && _reqBodyOf(s.request_body)) n++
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
  /* 请求形态必须**成对**（v0.67）：后端 `resolve_post_request` 要求 method 与 body 都在，
     半声明会被判成「没声明」→ 引擎静默发 GET、后端归一也不落键 —— 用户看着下拉里写着
     「POST 直连」，实际一个 POST 都没发过。这条红字就是那个静默失败的出口。 */
  const rm = _reqMethodOf(s.request_method)
  const rb = _reqBodyOf(s.request_body)
  if (rm && !rb) out.push('选了「POST 直连」但「请求体」为空——请求体是 POST 的必填项（页码占位如 {"pageNo":{n}} 填在这里），留空则退回 GET')
  if (!rm && rb) out.push('填了「请求体」但没选「POST 直连」——请求体会被忽略，请把请求方法选上')
  /* 链接正则两键必须**成对**（v0.85，口径与后端 link_url_verdict 的 `unpaired` 同源）：
     引擎只在两键都非空时才启用正则，半配对 = 静默退回普通抽取 —— 而用户恰恰是为了救
     `<a href="javascript:…">` 这类锚点才配的它，退回普通路径的结果是**一条链接都抽不出来**，
     却看不到任何报错。这里只报「配对」这层；正则语法 / 捕获组数 / 模板占位符等**判据层级**
     的检查在保存前的合规配置自检里（带证据驳回），前端不镜像。 */
  const lr = String(s.link_url_regex || '').trim()
  const lt = String(s.link_url_template || '').trim()
  if (lr && !lt) out.push('填了「链接正则」但「链接 URL 模板」为空——两键必须成对，只填一个时正则不生效，会退回普通链接抽取')
  if (!lr && lt) out.push('填了「链接 URL 模板」但「链接正则」为空——两键必须成对，只填一个时模板不生效，会退回普通链接抽取')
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

/* 附件「过短」阈值（v0.63）：与 _pagesOf 同形，但**下界是 0** —— 0 = 恒用附件，是合法立场
   （后端 _attachment_min_chars_value 同口径）；只有负数/非法才算「没声明」。
   导出供 SourceFormModal 复用（`?? ATTACHMENT_MIN_CHARS_DEFAULT` 即缺省）——夹紧口径只此一份。 */
export function _minCharsOf(raw) {
  if (raw === undefined || raw === null || raw === '') return undefined
  const x = Number(raw)
  if (!Number.isFinite(x) || x < 0) return undefined
  return Math.trunc(x)
}

/* include 开关视觉口径：与源级 parse 一致 —— 未声明也显示「保留」（源级缺省即抓） */
export function lpIncludeOn(v) { return v !== false }

/* ── 跨层解析覆盖 diff（2026-09-11）────────────────────────────────────────────────

   背景：解析优先级自 v0.49.1 倒置为「入口 > 站点 > 源级，**按键无条件覆盖**」，但源表单上
   看不出「本卡这一项其实被站点台账接管了」—— 用户改了源级选择器却不生效，只看到抽出 0 条。

   把「上层（站点 parse_default / 入口 parse_override / 装配 parse_rules）盖掉了本层哪几个键、
   盖成什么」摊平成一份可渲染的表。键集 = 9 个文本选择器键（PARSE_TEXT_KEYS，不另立镜像）
   + html_under_json / embedded_list + 附件正文的两个**行为键**
   （attachment_mode / attachment_min_chars，v0.64 补 —— 它们同样按键无条件覆盖源级）。
   比较口径对齐 lpClean / 后端 _normalize_site_parse：文本键 trim 后非空才算声明，
   html_under_json 须 === true，attachment_mode 须 ∈ ATTACHMENT_MODES，min_chars 走 _minCharsOf
   （`''`/非法 = 未声明，**`0` 算声明**）。

   返回 `{ key: { mine, theirs, changed } }`，只含 **higher 声明过**的键（higher 声明即生效，
   见 engine._resolve_parse_for / access.effective_source）。`changed` 是**值真的不同** ——
   上层声明了但与源级同值时不算「被盖掉」，UI 不该制造惊吓（与 engine._note_parse_used 的
   `overridden` 同口径）。higher 为空 → `{}`（无覆盖，UI 走原有单层展示）。

   注：higher 用编辑形态还是规范形态都能吃（只读非空键），故源表单与台账编辑器可共用。 */
export function parseOverrideDiff(base, higher) {
  const b = (base && typeof base === 'object') ? base : {}
  const h = (higher && typeof higher === 'object') ? higher : {}
  const out = {}
  for (const k of PARSE_TEXT_KEYS) {
    const theirs = String(h[k] || '').trim()
    if (!theirs) continue
    const mine = String(b[k] || '').trim()
    out[k] = { mine, theirs, changed: mine !== theirs }
  }
  if (h.html_under_json === true) {
    out.html_under_json = { mine: b.html_under_json === true, theirs: true, changed: b.html_under_json !== true }
  }
  if (String(h.embedded_list || '') === 'off') {
    out.embedded_list = { mine: String(b.embedded_list || '') === 'off', theirs: 'off',
                          changed: String(b.embedded_list || '') !== 'off' }
  }
  /* 附件正文的两个**行为键**（v0.63 下沉到台账层，v0.64 补进覆盖提示）：
     它们和选择器一样会按键无条件盖掉源级，但既不在 PARSE_TEXT_KEYS 里、这里也没显式收，
     于是「本层的取材方式/阈值被台账接管了」完全不可见（只显示源级自己填的值）。
     声明口径对齐 `_rtNotable`：mode 须是 ATTACHMENT_MODES 之一；min_chars 用 `_minCharsOf` 判
     —— `''`/非法 = 未声明，而 **`0` 是合法声明**（= 恒用附件），绝不能用 `||` 吞掉。 */
  const am = String(h.attachment_mode || '')
  if (ATTACHMENT_MODES.includes(am)) {
    const mine = ATTACHMENT_MODES.includes(String(b.attachment_mode || '')) ? String(b.attachment_mode) : ''
    out.attachment_mode = { mine, theirs: am, changed: mine !== am }
  }
  const amc = _minCharsOf(h.attachment_min_chars)
  if (amc !== undefined) {
    const bmc = _minCharsOf(b.attachment_min_chars)
    out.attachment_min_chars = { mine: bmc === undefined ? '' : String(bmc),
                                 theirs: String(amc), changed: bmc !== amc }
  }
  /* 请求形态（v0.67）：同附件那组是**按键无条件覆盖**的行为键，不列进来 = 「源级配的 POST
     被台账顶掉了」完全不可见。按**成对**判声明（后端 _normalize_site_parse 只成对落键）；
     两键各自摊平一行，值就是原始串（请求体长，交给模板决定单行还是折叠）。 */
  if (_reqMethodOf(h.request_method) && _reqBodyOf(h.request_body)) {
    const bm = _reqMethodOf(b.request_method)
    const bb = _reqBodyOf(b.request_body)
    out.request_method = { mine: bm, theirs: 'POST', changed: bm !== 'POST' }
    out.request_body = { mine: bb, theirs: _reqBodyOf(h.request_body), changed: bb !== _reqBodyOf(h.request_body) }
  }
  return out
}

/* 解析键 → 中文名（覆盖提示/汇总文案统一口径；与 SourceFormModal.ruleSummary、详情抽屉
   poSummary 的措辞对齐，避免同一件事在三处叫三个名字） */
export const PARSE_KEY_LABELS = {
  content_selector: '正文',
  title_selector: '标题',
  selector: '条目',
  pagination: '分页',
  data_path: '列表数据路径',
  url_field: '条目 URL 字段',
  html_under_json: 'HTML 片段',
  embedded_list: 'Jpage 内嵌列表',
  // v0.55 详情页「展开全部键」补齐：行为键（台账层可声明，v0.50 下沉）与自定义字段
  max_pages: '列表页上限',
  include_title: '抓取标题',
  include_content: '抓取正文',
  fields: '自定义字段',
  // v0.63 附件正文（正文以 PDF 等文档发布时下载附件抽文本）
  attachment_selector: '附件选择器',
  attachment_mode: '附件取材方式',
  attachment_min_chars: '附件过短阈值',
  // v0.67 直连 POST 列表接口（列表数据只能 POST 拿到时）
  request_method: '请求方法',
  request_body: '请求体',
  // v0.85 条目链接由 JS 生成（锚点 href 是 javascript: 点击跳转）
  link_url_regex: '链接正则',
  link_url_template: '链接 URL 模板',
}

/* 试抓面板「这一行的解析值来自哪一层」→ 展示文案（v0.54）。单拎成纯函数只为可单测
   （组件测试栈不 mount 组件）；PreviewDebugPanel 的模板直接调它。

   三种形态，优先级从高到低：
   1. `row.ledger`（**归属源**专用痕迹）= access.effective_source 记的 `_parse_from`
      —— 归属源的台账值是被静默并进 base parse 的（引擎看到的 rules 恒空），不读它就会把
      站点来的值标成「源级配置」（2026-09-11 那次误标的根因）。`keys` 逐键给 site/override。
   2. `row.source === 'link:<入口链接>'`（v0.58 入口链接独立解析）= 该 URL 精确命中的 URL 规则
      ——不按域名、只作用于这一条入口链接及其详情页。与 3 分开：说成「源级配置」会指错改动位置。
   3. `row.source === 'site:<域>·<域>'`（无归属装配源）= 引擎按 URL host 选中的那一条规则；
      同时写明「按域名生效」——装配源无归属，站点与它只是域名相同。
   4. 其余 = 源级配置自己说了算。

   `key` 省略时返回整行的概览标签；给了 key 则只判该键的出处（面板已按行展示三条选择器，
   逐键更准：同一条规则可以只盖住正文、标题仍走源级）。 */
export function parseUsedLabel(row, key) {
  const r = (row && typeof row === 'object') ? row : {}
  const ledger = (r.ledger && typeof r.ledger === 'object') ? r.ledger : null
  const keys = (ledger && ledger.keys && typeof ledger.keys === 'object') ? ledger.keys : null
  if (keys && (!key || keys[key])) {
    const site = String(ledger.site || '').trim() || '该站点'
    const kind = (key && keys[key]) || Object.values(keys)[0]
    return `站点「${site}」${kind === 'override' ? '入口链接独立解析' : '解析默认'}`
  }
  const src = String(r.source || '').trim()
  if (src.startsWith('link:')) {
    return `入口链接独立解析 ${src.slice(5)}（仅此链接及其详情页）`
  }
  if (src && src !== 'source') {
    return `站点规则 ${src.replace(/^site:/, '').replace(/·/g, ' · ')}（按域名生效）`
  }
  return '源级配置'
}

/* ── 采集源详情页「实际生效的解析」逐行渲染（2026-09-11）────────────────────────────

   背景：详情页解析卡原本直读 `src.parse`（**源级存储值**），可归属源运行时用的是站点
   `parse_default` ∪ 入口链接 `parse_override`（按键无条件覆盖），装配源用的是 `parse_rules`
   —— 「显示的选择器不是真正跑的」。与 site_access 只读回显同一类问题，同样在只读页修。

   数据源 = 后端 `GET /sources/{id}` 的 `runtime_parse`（access.runtime_parse_display，
   内部直接调 effective_source，不另立口径）。本函数只把那份投影摊平成可渲染行。

   行的取舍：**只出「实际声明/生效」的键**，不出全部 11 个键的当前值 —— 否则每个源都会多出
   「抓取标题 是」「列表页上限 50」这类永不变化的噪声行。`max_pages` 的默认值取自后端下发的
   `list_pages_default`（来自 settings.crawl_list_pages_default，可配 → 前端不镜像常量，必漂）。

   `overridden` 与 parseOverrideDiff.changed / engine._note_parse_used 同口径：**值真不同**才算
   被盖掉，同值不制造惊吓。 */

const RT_TOGGLE_KEYS = ['include_title', 'include_content']

/* 收在末尾的**低频进阶**文本键：它们的正主（行为键/配套键）都排在后面，故不跟随
   PARSE_TEXT_KEYS 的常规序上浮，各自在自己的组里挨着排。 */
const TAIL_TEXT_KEYS = ['attachment_selector', 'link_url_regex', 'link_url_template']

/* 解析键展示顺序（文本键同 PARSE_TEXT_KEYS 序，再补 html_under_json / 行为键 / 自定义字段）。
   附件三键、请求形态两键、链接正则两键**收在最后**且各自挨着排：都是低频进阶能力，混进常规键里
   只会给差异视图添噪声。请求体紧跟在请求方法后（它是方法的载荷，中间插别的键读不成句）；
   链接正则紧跟模板（模板是正则的载荷，同理）。 */
export const PARSE_ROW_ORDER = [
  ...PARSE_TEXT_KEYS.filter(k => !TAIL_TEXT_KEYS.includes(k)),
  'html_under_json', 'embedded_list', 'max_pages', 'include_title', 'include_content', 'fields',
  'attachment_selector', 'attachment_mode', 'attachment_min_chars',
  'request_method', 'request_body',
  'link_url_regex', 'link_url_template',
]

/* 该键「值本身值得单独一行」吗（= 非默认 / 非空）。生效层用它过滤噪声行。 */
function _rtNotable(v, k, lpd) {
  if (v === undefined || v === null) return false
  if (k === 'html_under_json') return v === true
  if (k === 'embedded_list') return v === 'off'  // 默认 auto，只有显式关闭才值得单独一行
  // lpd 非有限数 = 后端没下发（旧接口/加载中）→ 无从判断「是不是默认值」，宁可不冒行
  if (k === 'max_pages') return Number.isFinite(lpd) && Number(v) !== lpd
  if (k === 'attachment_mode') return ATTACHMENT_MODES.includes(String(v))  // 未声明才不冒行
  if (k === 'attachment_min_chars') return _minCharsOf(v) !== undefined  // 0 也算声明
  // 请求方法只在**真是 POST** 时冒行（GET 是缺省，每个源都写一行「GET」是纯噪声）；
  // 请求体走下面那条「非空串」的通用判据（它不是 RT_TOGGLE_KEYS 成员）
  if (k === 'request_method') return _reqMethodOf(v) === 'POST'
  if (RT_TOGGLE_KEYS.includes(k)) return v === false
  if (k === 'fields') return Array.isArray(v) && v.length > 0
  return String(v).trim() !== ''
}

/* 值 → 人话（模板优先用它；拿不到再退原始 v） */
function _rtDisplay(k, v) {
  if (RT_TOGGLE_KEYS.includes(k)) return v ? '是' : '否'
  if (k === 'max_pages') return `${v} 页`
  if (k === 'html_under_json') return '是'
  if (k === 'embedded_list') return v === 'off' ? '关闭' : '自动'
  // 走 LABELS 而非二值三元：新增档位（file_only）在旧写法下会被误标成「正文过短才用」。
  // 副作用（有意）：另两档措辞由「追加到正文后 / 正文过短才用」对齐成下拉原词。
  if (k === 'attachment_mode') return ATTACHMENT_MODE_LABELS[String(v)] || String(v)
  if (k === 'attachment_min_chars') return Number(v) === 0 ? '0 字（恒用附件）' : `${v} 字`
  // 请求方法：走 LABELS 而非二值三元（同 attachment_mode —— 日后加方法不会静默标错）
  if (k === 'request_method') return REQUEST_METHOD_LABELS[_reqMethodOf(v)] || String(v)
  if (k === 'fields') {
    const names = (Array.isArray(v) ? v : []).map(f => (f && (f.name || f.key)) || '').filter(Boolean)
    return names.length ? `${names.length} 个：${names.join('、')}` : `${(Array.isArray(v) ? v : []).length} 个`
  }
  return String(v)
}

/* 比较用的归一值：默认就是「undefined/null → 空串，其余 String」。
   `request_method` 例外 —— 后端 `_normalize_parse` **恒写值**（缺键存 `"GET"`），若按字面比，
   每个归属源（站点 parse_default 被并进 base parse）都会多出一行「请求方法 GET」的噪声，
   而 `GET` 与「没声明」是同一件事。归一到 `''`/`'POST'` 后两者等价。 */
function _rtCmp(k, v) {
  if (k === 'request_method') return _reqMethodOf(v)
  return v === undefined || v === null ? '' : String(v)
}

/* 生效 dict + 源级 dict + 逐键出处 → 行（详情页生效卡与装配规则块共用一套渲染口径） */
function _rtRows(eff, base, fromKeys, site, lpd) {
  const rows = []
  for (const k of PARSE_ROW_ORDER) {
    const bv = base[k]
    // 生效层没给值 = 该键就是源级的（也是 runtime 未拉到时整个降级回源级的路径）→ 取源级值，
    // 否则降级路径上 max_pages 会渲染成「undefined 页」、且被 String 比较误判成「值不同」。
    const ev = eff[k] === undefined ? bv : eff[k]
    const differs = _rtCmp(k, ev) !== _rtCmp(k, bv)
    if (!_rtNotable(ev, k, lpd) && !differs) continue
    const fromLedger = !!fromKeys[k]
    rows.push({
      key: k,
      label: PARSE_KEY_LABELS[k] || k,
      value: ev,
      display: _rtDisplay(k, ev),
      // 出处标签；空串 = 该键就是源级自己的值（模板据此不渲染标签，别在模板里做字符串比对）
      from: fromLedger ? parseUsedLabel({ ledger: { site, keys: fromKeys } }, k) : '',
      // 源级那个值只在**真被盖掉**时才有话说（模板的「源级此处填的 X 运行时不生效」）；
      // 台账声明了但同值 → 不是被盖，不给 mine，免得拼出一句误导的文案
      mine: fromLedger && differs ? _rtDisplay(k, bv) : '',
      overridden: fromLedger && differs,
    })
  }
  return rows
}

/* mode=site / source：生效值 + （site 时）逐键出处。`sourceParse` = 该源的**存储** parse，
   用来标出「源级填了但运行时不生效」的值。 */
export function runtimeParseRows(runtime, sourceParse) {
  const rt = (runtime && typeof runtime === 'object') ? runtime : {}
  return _rtRows(
    (rt.parse && typeof rt.parse === 'object') ? rt.parse : {},
    (sourceParse && typeof sourceParse === 'object') ? sourceParse : {},
    (rt.from && typeof rt.from === 'object') ? rt.from : {},
    String(rt.site || ''),
    Number(rt.list_pages_default),
  )
}

/* 解析规则块（两种规则合并成同一渲染形状）：
   - **域名规则**（装配源，`runtime.rules`）= 站点解析默认快照，按 host 命中；
   - **URL 规则**（归属源，`runtime.url_rules`，v0.58）= 入口链接独立解析，按 URL 精确命中。

   引擎口径 = base ∪ rule.parse（规则键覆盖源级，未声明的键落回源级，见 engine._resolve_parse_for）
   —— 故块内**只列规则自己声明的键**（落库经 _normalize_site_parse，键在即声明，不看值）；
   其余键由卡片说明兜（「未列出的键按源级配置」）。此处刻意不像生效卡那样比 diff：规则是逐 URL
   命中的，全局没有「源级那个值被盖掉」这回事。 */
export function runtimeRuleRows(runtime) {
  const rt = (runtime && typeof runtime === 'object') ? runtime : {}
  const rules = [
    ...(Array.isArray(rt.rules) ? rt.rules : []),
    ...(Array.isArray(rt.url_rules) ? rt.url_rules : []),
  ]
  const out = []
  for (const r of rules) {
    const domains = (r && Array.isArray(r.domains)) ? r.domains.filter(Boolean) : []
    const urls = (r && Array.isArray(r.urls)) ? r.urls.filter(Boolean) : []
    if (!domains.length && !urls.length) continue
    const p = (r && r.parse && typeof r.parse === 'object') ? r.parse : {}
    const rows = []
    for (const k of PARSE_ROW_ORDER) {
      if (!Object.prototype.hasOwnProperty.call(p, k)) continue
      rows.push({ key: k, label: PARSE_KEY_LABELS[k] || k, value: p[k], display: _rtDisplay(k, p[k]) })
    }
    // kind=url → 入口链接级（仅此链接 + 其详情页）；kind=domain → 站点级（按域名生效）
    out.push({ kind: urls.length ? 'url' : 'domain', domains, urls, rows })
  }
  return out
}

/* ── 站点入口链接 → 采集源表单「预设栏目」───────────────
   只取**启用**的：停用的栏目不参与建源（与运行时/合规口径一致）。列表与下方空态文案共用
   这一个判据，避免「哪些算预设栏目」在两处各写一遍。 */
export function presetUrlsOf(urls) {
  return (Array.isArray(urls) ? urls : []).filter(u => u && u.enabled)
}

/* 预设栏目为空时的说明（采集源表单快捷/向导两处共用）——**必须区分两种空**，否则提示会骗人：
   ① 一条入口链接都没有   → 去「添加」；
   ② 有 N 条但全被停用   → 去「添加」只会撞「URL 已存在」，正确动作是**启用**。
   此前两种情况共用「暂无启用的入口链接 —— 请先…添加」一句：站点档案里明明看得见那条栏目，
   采集源这边却说「暂无」，用户被引向错误的动作（2026-09-11 实测，安徽省公安厅站点）。 */
export function seedEmptyNote(urls, manualTip) {
  const list = Array.isArray(urls) ? urls : []
  const off = list.filter(u => u && !u.enabled).length
  if (off) {
    return `该站点有 ${off} 条入口链接，但都处于停用状态 —— 到「站点档案 → 入口链接」启用后才会出现在这里，${manualTip}`
  }
  return `该站点暂无入口链接 —— 请先到「站点档案 → 入口链接」添加，${manualTip}`
}
