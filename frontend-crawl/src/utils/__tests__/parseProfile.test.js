/* parseProfile 字段名自检单测（v0.51）——自定义字段的**两类静默失败**：
   ① 撞系统保留名（后端 _normalize_fields 保存时直接丢弃，不报错不回传）；
   ② 重名（归一与 lpClean 均「首条生效」）。
   保留名清单由后端 GET /crawl/config 下发（setReservedFieldNames 装载），故测试里显式装载，
   并覆盖「未装载 = 不提示」的降级口径。node 环境，无需 mount 组件。 */
import { describe, it, expect, afterEach } from 'vitest'
import { fieldNameIssue, lpSaveIssues, lpFill, lpClean, lpMeaningful, lpDeclaredCount, parseOverrideDiff, parseUsedLabel, presetUrlsOf, runtimeParseRows, runtimeRuleRows, seedEmptyNote, setReservedFieldNames } from '../parseProfile.js'

const RESERVED = ['content', 'id', 'index', 'ref', 'site_domain', 'site_name', 'source_ref',
                  'task_id', 'title', 'url', 'created_at', '_crawled_at', '_title', '_url']

afterEach(() => setReservedFieldNames([]))  // 模块级状态，逐例复位避免串味

describe('fieldNameIssue', () => {
  it('空名 / 纯空白行不算错（由 lpClean 与后端整体剔除）', () => {
    setReservedFieldNames(RESERVED)
    expect(fieldNameIssue('', 0, [])).toBe('')
    expect(fieldNameIssue('   ', 0, [])).toBe('')
    expect(fieldNameIssue(undefined, 0, [])).toBe('')
  })

  it('撞系统保留名 → 报错并点名（title/content 最坑：落库本就有这两列，看着像配成功了）', () => {
    setReservedFieldNames(RESERVED)
    expect(fieldNameIssue('title', 0, [])).toContain('「title」是系统保留字段名')
    expect(fieldNameIssue('content', 0, [])).toContain('静默丢弃')
    expect(fieldNameIssue('site_name', 0, [])).toContain('「site_name」是系统保留字段名')
    expect(fieldNameIssue('_url', 0, [])).toContain('「_url」是系统保留字段名')
  })

  it('名字两侧空白按 trim 后判定（与后端 _normalize_fields 同口径）', () => {
    setReservedFieldNames(RESERVED)
    expect(fieldNameIssue('  url  ', 0, [])).toContain('「url」是系统保留字段名')
  })

  it('普通名字不报错', () => {
    setReservedFieldNames(RESERVED)
    expect(fieldNameIssue('author', 0, [])).toBe('')
    expect(fieldNameIssue('publish_time', 0, [])).toBe('')
  })

  it('与前面某行重名 → 报错并给出靠前行的行号；与后面重名不报（首条生效，后者才是被丢的）', () => {
    setReservedFieldNames(RESERVED)
    const rows = [{ name: 'author' }, { name: 'time' }, { name: 'author' }]
    expect(fieldNameIssue('author', 0, rows)).toBe('')          // 第一行是保留的那条
    expect(fieldNameIssue('time', 1, rows)).toBe('')
    expect(fieldNameIssue('author', 2, rows)).toContain('与第 1 行重名')
  })

  it('清单未装载（config 没加载到）→ 整体不提示：宁可不提示也不误报', () => {
    setReservedFieldNames([])
    expect(fieldNameIssue('title', 0, [])).toBe('')
    setReservedFieldNames(undefined)
    expect(fieldNameIssue('url', 0, [])).toBe('')
  })
})

describe('lpSaveIssues', () => {
  it('= 结构缺参（lpIssues）+ 逐条字段名问题；结构问题在前', () => {
    setReservedFieldNames(RESERVED)
    const out = lpSaveIssues({
      html_under_json: true,                      // 结构问题：缺 data_path / selector
      fields: [{ name: 'title', selector: 'h1' }],
    })
    expect(out.length).toBe(3)
    expect(out[0]).toContain('列表数据路径')
    expect(out[1]).toContain('条目选择器')
    expect(out[2]).toContain('「title」是系统保留字段名')
  })

  it('结构正常 + 字段名正常 → 空数组（保存放行）', () => {
    setReservedFieldNames(RESERVED)
    expect(lpSaveIssues({ data_path: 'r.data', selector: 'a.fl', fields: [{ name: 'author', selector: '.a' }] })).toEqual([])
  })

  it('非对象 / 缺 fields 兜底不炸', () => {
    setReservedFieldNames(RESERVED)
    expect(lpSaveIssues(null)).toEqual([])
    expect(lpSaveIssues({ fields: 'nope' })).toEqual([])
  })
})

/* 跨层解析覆盖 diff（v0.53）——优先级倒置「入口 > 站点 > 源级，按键无条件覆盖」的可见化基础：
   只说真话：higher 声明即生效，但「变了没有」才决定要不要惊动用户。 */
describe('parseOverrideDiff', () => {
  const BASE = { content_selector: '.src-body', title_selector: 'h1' }

  it('值不同 → changed（这才叫「被盖掉」，UI 要警示）', () => {
    const d = parseOverrideDiff(BASE, { content_selector: '.site-body' })
    expect(d.content_selector).toEqual({ mine: '.src-body', theirs: '.site-body', changed: true })
    expect(d.title_selector).toBeUndefined()      // higher 没声明的键不列
  })

  it('上层声明但与源级同值 → 列出但 changed=false（不制造惊吓）', () => {
    const d = parseOverrideDiff(BASE, { title_selector: 'h1' })
    expect(d.title_selector).toEqual({ mine: 'h1', theirs: 'h1', changed: false })
  })

  it('源级为空、上层有值 → changed（源级那个空缺会被上层补上，同样要说明）', () => {
    const d = parseOverrideDiff({}, { content_selector: '.site-body' })
    expect(d.content_selector).toEqual({ mine: '', theirs: '.site-body', changed: true })
  })

  it('两侧都 trim 后比（与 lpClean / 后端 _normalize_site_parse 同口径）', () => {
    const d = parseOverrideDiff({ content_selector: '  .x  ' }, { content_selector: '.x' })
    expect(d.content_selector.changed).toBe(false)
    expect(d.content_selector.mine).toBe('.x')
  })

  it('html_under_json 只认 === true 才算出声明', () => {
    expect(parseOverrideDiff({}, { html_under_json: false })).toEqual({})
    expect(parseOverrideDiff({}, { html_under_json: true }).html_under_json)
      .toEqual({ mine: false, theirs: true, changed: true })
    expect(parseOverrideDiff({ html_under_json: true }, { html_under_json: true })
      .html_under_json.changed).toBe(false)
  })

  it('higher 为空 / 非法 → {}（无覆盖，走原有单层展示）', () => {
    expect(parseOverrideDiff(BASE, {})).toEqual({})
    expect(parseOverrideDiff(BASE, null)).toEqual({})
    expect(parseOverrideDiff(null, { content_selector: '.x' }).content_selector.theirs).toBe('.x')
  })

  it('空白串不算声明（与 undefined 等价）', () => {
    expect(parseOverrideDiff(BASE, { content_selector: '   ', title_selector: undefined })).toEqual({})
  })
})

/* parseUsedLabel（v0.54）——试抓面板「这行的解析值来自哪一层」。
   归属源的台账值是被 effective_source 静默并进 base parse 的（引擎看的 rules 恒空），
   不读 row.ledger 就会把站点来的值标成「源级配置」—— 2026-09-11 那次误标即此。 */
describe('parseUsedLabel', () => {
  it('归属源 ledger 逐键优先：site vs override 两种出处分开说', () => {
    const ledger = { site: '示例站点', keys: { content_selector: 'site', title_selector: 'override' } }
    expect(parseUsedLabel({ source: 'source', ledger }, 'content_selector')).toBe('站点「示例站点」解析默认')
    expect(parseUsedLabel({ source: 'source', ledger }, 'title_selector')).toBe('站点「示例站点」入口链接独立解析')
  })

  it('ledger 存在但该键不在其中 → 该键仍是源级（逐键判，不整行一刀切）', () => {
    const ledger = { site: '示例站点', keys: { content_selector: 'site' } }
    expect(parseUsedLabel({ source: 'source', ledger }, 'title_selector')).toBe('源级配置')
  })

  it('不传 key → 概览取 keys 里第一条的出处', () => {
    const ledger = { site: '示例站点', keys: { content_selector: 'override' } }
    expect(parseUsedLabel({ source: 'source', ledger })).toBe('站点「示例站点」入口链接独立解析')
  })

  it('site 缺失 → 「该站点」兜底，不吐空书名号', () => {
    expect(parseUsedLabel({ ledger: { keys: { selector: 'site' } } })).toBe('站点「该站点」解析默认')
  })

  it('装配源（无 ledger）：域名单列并写明「按域名生效」', () => {
    expect(parseUsedLabel({ source: 'site:example.com' })).toBe('站点规则 example.com（按域名生效）')
    expect(parseUsedLabel({ source: 'site:a.com·b.com' })).toBe('站点规则 a.com · b.com（按域名生效）')
  })

  it('入口链接独立解析（v0.58）：source=link:<url> 单列该链接，不说成源级/按域名', () => {
    expect(parseUsedLabel({ source: 'link:https://g.gov.cn/zc.json' }))
      .toBe('入口链接独立解析 https://g.gov.cn/zc.json（仅此链接及其详情页）')
  })

  it('无出处/空行 → 源级配置（不抛）', () => {
    expect(parseUsedLabel({ source: 'source' })).toBe('源级配置')
    expect(parseUsedLabel({})).toBe('源级配置')
    expect(parseUsedLabel(null)).toBe('源级配置')
  })
})

/* 预设栏目（v0.54.1）——2026-09-11 实测：站点档案里明明有「公开制度」这条入口链接，
   采集源表单却说「该站点暂无启用的入口链接 —— 请先…添加」，用户跑去添加只会撞「URL 已存在」。
   根因 = seedLinks 只取 enabled，而那句提示把「没有」与「全被停用」说了同一句话。 */
describe('presetUrlsOf', () => {
  it('只取启用的；停用的不算预设栏目（与运行时口径一致）', () => {
    const urls = [{ id: 1, enabled: true }, { id: 2, enabled: false }, { id: 3 }]
    expect(presetUrlsOf(urls).map(u => u.id)).toEqual([1])
  })

  it('非数组 / null / 含空项 → 不抛', () => {
    expect(presetUrlsOf(null)).toEqual([])
    expect(presetUrlsOf(undefined)).toEqual([])
    expect(presetUrlsOf('nope')).toEqual([])
    expect(presetUrlsOf([null, { enabled: true }]).length).toBe(1)
  })
})

describe('seedEmptyNote', () => {
  const TIP = '或手动填写种子 URL。'

  it('有 N 条但全被停用 → 点明「停用」并给出正确动作（启用），不误导去「添加」', () => {
    const note = seedEmptyNote([{ enabled: false }, { enabled: false }], TIP)
    expect(note).toContain('有 2 条入口链接')
    expect(note).toContain('停用状态')
    expect(note).toContain('启用')
    expect(note).not.toContain('暂无入口链接')
    expect(note.endsWith(TIP)).toBe(true)
  })

  it('真·一条都没有 → 维持「暂无…添加」原文案', () => {
    expect(seedEmptyNote([], TIP)).toBe(`该站点暂无入口链接 —— 请先到「站点档案 → 入口链接」添加，${TIP}`)
    expect(seedEmptyNote(null, TIP)).toContain('暂无入口链接')
  })

  it('单条停用也报数（不是「有若干」这种含糊说法）', () => {
    expect(seedEmptyNote([{ enabled: false }], TIP)).toContain('有 1 条入口链接')
  })
})

/* 采集源详情页解析卡（v0.55）：显示**运行时实际生效**的解析 —— 归属源生效值来自站点台账、
   装配源来自 parse_rules，源级 parse 只是快照。直读源级快照 = 显示「不是真正跑的」选择器。 */
describe('runtimeParseRows', () => {
  // 源级存储形态（_normalize_parse 产物：恒带 max_pages/include_*/html_under_json/fields）
  const SRC = { selector: 'li.item a', content_selector: '.src', pagination: '',
                title_selector: '', data_path: '', url_field: '',
                max_pages: 50, include_title: true, include_content: true,
                html_under_json: false, fields: [] }

  it('归属源：显示站点生效值、出处标签，并把被盖掉的源级值点出来', () => {
    const rows = runtimeParseRows(
      { mode: 'site', site: '示例站点', list_pages_default: 50,
        parse: { ...SRC, content_selector: '.detail' }, from: { content_selector: 'site' } }, SRC)
    const cs = rows.find(r => r.key === 'content_selector')
    expect(cs.display).toBe('.detail')                       // 生效值，不是源级的 .src
    expect(cs.from).toBe('站点「示例站点」解析默认')
    expect(cs.overridden).toBe(true)
    expect(cs.mine).toBe('.src')
    // 台账两层都没声明的键：无出处标签、不标被盖（改源级仍生效）
    const sel = rows.find(r => r.key === 'selector')
    expect(sel.display).toBe('li.item a')
    expect(sel.from).toBe('')
    expect(sel.overridden).toBe(false)
  })

  it('入口链接 override 与站点默认的出处措辞区分开（同一条规则两键两出处）', () => {
    const rows = runtimeParseRows(
      { mode: 'site', site: 'S', list_pages_default: 50,
        parse: { ...SRC, content_selector: '.ovr', title_selector: 'h1.t' },
        from: { content_selector: 'override', title_selector: 'site' } }, SRC)
    expect(rows.find(r => r.key === 'content_selector').from).toBe('站点「S」入口链接独立解析')
    expect(rows.find(r => r.key === 'title_selector').from).toBe('站点「S」解析默认')
  })

  it('台账声明了但取值与源级相同 → 出行标出处、不标「不生效」（同值不制造惊吓）', () => {
    const rows = runtimeParseRows(
      { mode: 'site', site: 'S', list_pages_default: 50,
        parse: { ...SRC }, from: { content_selector: 'site' } }, SRC)
    const cs = rows.find(r => r.key === 'content_selector')
    expect(cs.from).toBe('站点「S」解析默认')
    expect(cs.overridden).toBe(false)
    expect(cs.mine).toBe('')
  })

  it('站点声明的行为键盖掉源级 False → 出行、值走人话、标被盖', () => {
    const base = { ...SRC, include_content: false }          // 源级关了正文
    const rows = runtimeParseRows(
      { mode: 'site', site: 'S', list_pages_default: 50,
        parse: { ...base, include_content: true }, from: { include_content: 'site' } }, base)
    const r = rows.find(x => x.key === 'include_content')
    expect(r.display).toBe('是')
    expect(r.overridden).toBe(true)
    expect(r.mine).toBe('否')
  })

  it('默认值/空值不冒行：只出实际声明的键', () => {
    // max_pages=50 即全局默认、include_* 皆 True、fields 空、html_under_json False、pagination 空
    const rows = runtimeParseRows({ mode: 'source', list_pages_default: 50, parse: { ...SRC } }, SRC)
    expect(rows.map(r => r.key)).toEqual(['content_selector', 'selector'])
  })

  it('源级自定义 max_pages / 关抓取开关 → 出行且值可读', () => {
    const p = { ...SRC, max_pages: 200, include_content: false }
    const rows = runtimeParseRows({ mode: 'source', list_pages_default: 50, parse: p }, p)
    expect(rows.find(r => r.key === 'max_pages').display).toBe('200 页')
    expect(rows.find(r => r.key === 'include_content').display).toBe('否')
  })

  it('runtime 未拉到（null，接口失败/加载中）→ 降级为源级展示，不炸也不出 undefined 行', () => {
    const rows = runtimeParseRows(null, SRC)
    expect(rows.map(r => r.key)).toEqual(['content_selector', 'selector'])
    expect(rows.every(r => r.from === '' && !r.overridden)).toBe(true)
    expect(rows.every(r => !String(r.display).includes('undefined'))).toBe(true)
  })

  it('fields 非空 → 出行并列出字段名', () => {
    const p = { ...SRC, fields: [{ name: '作者' }, { name: '发布时间' }] }
    const rows = runtimeParseRows({ mode: 'source', list_pages_default: 50, parse: p }, p)
    expect(rows.find(r => r.key === 'fields').display).toBe('2 个：作者、发布时间')
  })
})

describe('runtimeRuleRows', () => {
  it('装配源：按域名分组，只列规则自己声明的键（键在即声明，不看值）', () => {
    const groups = runtimeRuleRows({ mode: 'ledger', list_pages_default: 50, rules: [
      { domains: ['a.com'], parse: { content_selector: '.a', max_pages: 50 } },
      { domains: ['b.com', 'b.cn'], parse: { selector: 'li b' } },
    ] })
    expect(groups.length).toBe(2)
    expect(groups[0].domains).toEqual(['a.com'])
    // max_pages=50 与默认同值也要出 —— 它是该站**声明**的（与生效卡的「默认值不冒行」口径不同）
    expect(groups[0].rows.map(r => r.key)).toEqual(['content_selector', 'max_pages'])
    expect(groups[1].rows.map(r => r.key)).toEqual(['selector'])
  })

  it('空/非法规则 → 空数组（卡片据此出「未命中任何站点规则」说明）', () => {
    expect(runtimeRuleRows(null)).toEqual([])
    expect(runtimeRuleRows({ rules: [] })).toEqual([])
    expect(runtimeRuleRows({ rules: [{ domains: [], parse: {} }, null] })).toEqual([])
  })

  it('归属源：url_rules 按入口链接分组，kind=url（v0.58 入口链接独立解析）', () => {
    const groups = runtimeRuleRows({ mode: 'site', list_pages_default: 50, url_rules: [
      { urls: ['https://g.gov.cn/zc.json'], parse: { data_path: 'data', url_field: 'URL' },
        origin: { site: '某站', kind: 'override' } },
    ] })
    expect(groups.length).toBe(1)
    expect(groups[0].kind).toBe('url')
    expect(groups[0].urls).toEqual(['https://g.gov.cn/zc.json'])
    expect(groups[0].rows.map(r => r.key)).toEqual(['data_path', 'url_field'])
    // 行为键随 URL 规则也照出（不是被「默认值不冒行」滤掉的那类）
    const g2 = runtimeRuleRows({ url_rules: [{ urls: ['u'], parse: { include_content: false, max_pages: 3 } }] })
    expect(g2[0].rows.map(r => r.key)).toEqual(['max_pages', 'include_content'])
  })

  it('域名规则与 URL 规则可共存（同源同域两种覆盖面各出一组）', () => {
    const groups = runtimeRuleRows({ rules: [{ domains: ['a.com'], parse: { selector: 'li a' } }],
      url_rules: [{ urls: ['https://a.com/x.json'], parse: { data_path: 'd' } }] })
    expect(groups.map(g => g.kind)).toEqual(['domain', 'url'])
  })
})

describe('embedded_list（Jpage 内嵌列表）', () => {
  it('lpFill：缺键/垃圾值一律回填 auto；显式 off 才带 off', () => {
    expect(lpFill({}).embedded_list).toBe('auto')
    expect(lpFill({ embedded_list: 'auto' }).embedded_list).toBe('auto')
    expect(lpFill({ embedded_list: 'off' }).embedded_list).toBe('off')
    expect(lpFill({ embedded_list: 'OFF' }).embedded_list).toBe('auto')
    expect(lpFill({ embedded_list: true }).embedded_list).toBe('auto')
  })

  it('lpClean：只有 off 落库（auto 是缺省，写了等于没写，还会给台账 diff 添噪声行）', () => {
    expect(lpClean({ selector: 'li a' })).toEqual({ selector: 'li a' })
    expect(lpClean({ embedded_list: 'auto' }).embedded_list).toBeUndefined()
    expect(lpClean({ embedded_list: 'off' }).embedded_list).toBe('off')
  })

  it('lpMeaningful / lpDeclaredCount：off 算一层声明', () => {
    expect(lpMeaningful({ embedded_list: 'off' })).toBe(true)
    expect(lpMeaningful({ embedded_list: 'auto' })).toBe(false)
    expect(lpDeclaredCount({ embedded_list: 'off' })).toBe(1)
  })

  it('parseOverrideDiff：上层声明 off 才进 diff 表，且同值不算「被盖掉」', () => {
    expect(parseOverrideDiff({}, { embedded_list: 'auto' })).toEqual({})
    expect(parseOverrideDiff({}, { embedded_list: 'off' }).embedded_list)
      .toEqual({ mine: false, theirs: 'off', changed: true })
    expect(parseOverrideDiff({ embedded_list: 'off' }, { embedded_list: 'off' }).embedded_list.changed).toBe(false)
  })
})
