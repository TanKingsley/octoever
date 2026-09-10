/* parseProfile 字段名自检单测（v0.51）——自定义字段的**两类静默失败**：
   ① 撞系统保留名（后端 _normalize_fields 保存时直接丢弃，不报错不回传）；
   ② 重名（归一与 lpClean 均「首条生效」）。
   保留名清单由后端 GET /crawl/config 下发（setReservedFieldNames 装载），故测试里显式装载，
   并覆盖「未装载 = 不提示」的降级口径。node 环境，无需 mount 组件。 */
import { describe, it, expect, afterEach } from 'vitest'
import { fieldNameIssue, lpSaveIssues, setReservedFieldNames } from '../parseProfile.js'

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
