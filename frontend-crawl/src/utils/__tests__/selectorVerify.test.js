import { describe, it, expect, vi } from 'vitest'
import { buildVerifyDraft, fetchSelectorVerify, pickSiteSample, verifyBadge } from '../selectorVerify.js'

/* 选择器「验一下」（匹配级）的前端侧。

   与 selectorLint（语法、自动、零 IO）刻意分开：本模块只做「点一次 → 发一次 → 渲染三态」，
   ⛔ 不挂 watch/防抖；判定一律在后端。三个必须钉死的点：
   1. 取不到后端 → null（不显示任何结论，宁可不报也不误报）；
   2. **None ≠ 0**：`count:null + 选择器无效` 与 `count:0` 给用户的下一步动作相反；
   3. 草稿组装规则：无真实样本 URL / api 源 ⇒ null（按钮自隐），⛔ 不编 URL。 */

function fakeApi(data, { throwOn = false } = {}) {
  const calls = []
  const api = vi.fn(async (url, opts) => {
    calls.push({ url, opts })
    if (throwOn) throw new Error('network down')
    return { json: async () => data }
  })
  api.calls = calls
  return api
}

describe('verifyBadge 三态', () => {
  it('命中 N → ok 绿档，文案带数字', () => {
    expect(verifyBadge({ count: 3, error: '' })).toMatchObject({ text: '命中 3', cls: 'ok' })
  })

  it('0 命中 → warn 琥珀档（合法但页面上没有）', () => {
    const b = verifyBadge({ count: 0, error: '样本页上 0 命中' })
    expect(b).toMatchObject({ text: '0 命中', cls: 'warn' })
    expect(b.detail).toBe('样本页上 0 命中')
  })

  it('选择器无效 → bad 红档（count 为 null 也不许读成 0）', () => {
    const b = verifyBadge({ count: null, error: '选择器无效：XPathEvalError …' })
    expect(b).toMatchObject({ text: '选择器无效', cls: 'bad' })
    expect(b.detail).toContain('XPathEvalError')
  })

  it('无样本页 / 字段未执行 → muted 显示原因，不伪装成 0', () => {
    const b = verifyBadge({ count: null, error: '本次未抓到样本页（重试，或把抓取条数调大）' })
    expect(b.cls).toBe('muted')
    expect(b.text).toContain('未抓到样本页')
  })

  it('缺行 / 非对象 → null（不渲染空徽标）', () => {
    expect(verifyBadge(null)).toBeNull()
    expect(verifyBadge({})).toBeNull()
  })
})

describe('fetchSelectorVerify', () => {
  it('POST 到 verify-selectors，带完整草稿，_silent 不闪全局忙指示', async () => {
    const api = fakeApi({ ok: true, cached: false, results: { selector: { count: 2 } } })
    const draft = { type: 'list_page', seeds: ['https://e.com/l'], parse: {} }
    const r = await fetchSelectorVerify(api, draft)
    expect(api.calls[0].url).toBe('/api/v1/crawl/verify-selectors')
    expect(api.calls[0].opts.method).toBe('POST')
    expect(api.calls[0].opts.body).toBe(draft)
    expect(api.calls[0].opts._silent).toBe(true)
    expect(r).toEqual({ ok: true, cached: false, results: { selector: { count: 2 } } })
  })

  it('后端回 ok:false → null（不把失败当结论）', async () => {
    const api = fakeApi({ ok: false, message: '超时' })
    expect(await fetchSelectorVerify(api, { seeds: ['https://e.com'] })).toBeNull()
  })

  it('网络异常 → null（静默降级）', async () => {
    const api = fakeApi({}, { throwOn: true })
    expect(await fetchSelectorVerify(api, { seeds: ['https://e.com'] })).toBeNull()
  })

  it('缺 api / 缺草稿 → null，且不发请求', async () => {
    const api = fakeApi({ ok: true })
    expect(await fetchSelectorVerify(null, { seeds: ['https://e.com'] })).toBeNull()
    expect(await fetchSelectorVerify(api, null)).toBeNull()
    expect(api).not.toHaveBeenCalled()
  })
})

describe('buildVerifyDraft', () => {
  const base = { name: '某某厅', domain: 'e.gov.cn', extraDomains: ['api.e.gov.cn'] }

  it('列表类入口 → list_page，种子就是那条 URL', () => {
    const d = buildVerifyDraft({ ...base, entry: { url: 'https://e.gov.cn/news/', url_type: 'list' }, parse: { selector: 'li a' } })
    expect(d.type).toBe('list_page')
    expect(d.seeds).toEqual(['https://e.gov.cn/news/'])
    expect(d.parse).toEqual({ selector: 'li a' })
  })

  it('详情/首页入口 → single_page；专题页与列表页同构', () => {
    expect(buildVerifyDraft({ ...base, entry: { url: 'https://e.gov.cn/a.html', url_type: 'detail' } }).type).toBe('single_page')
    expect(buildVerifyDraft({ ...base, entry: { url: 'https://e.gov.cn/zt/', url_type: 'topic' } }).type).toBe('list_page')
  })

  it('授权域按表单：主域 + 附加域；开了「不限制域名」则为空数组', () => {
    const d = buildVerifyDraft({ ...base, entry: { url: 'https://e.gov.cn/l' } })
    expect(d.allowed_domains).toEqual(['e.gov.cn', 'api.e.gov.cn'])
    const u = buildVerifyDraft({ ...base, unrestrictedDomains: true, entry: { url: 'https://e.gov.cn/l' } })
    expect(u.allowed_domains).toEqual([])
  })

  it('无真实入口 URL → null（⛔ 不许编一个 URL 去打）', () => {
    expect(buildVerifyDraft({ ...base, entry: { url: '   ', url_type: 'list' } })).toBeNull()
    expect(buildVerifyDraft({ ...base, entry: null })).toBeNull()
  })

  it('api 入口 → null（HTML 选择器在接口源上没有意义，给按钮只会有误导的 0）', () => {
    expect(buildVerifyDraft({ ...base, entry: { url: 'https://e.gov.cn/api', url_type: 'api' } })).toBeNull()
  })

  it('探测口径固定：单页 15s、默认 UA、不受 robots 约束（被拦下只会得到假 0）', () => {
    const d = buildVerifyDraft({ ...base, entry: { url: 'https://e.gov.cn/l' } })
    expect(d.fetch).toEqual({ timeout: 15 })
    expect(d.respect_robots).toBe(false)
    expect(d.user_agent).toBeTruthy()
    expect(d.name).toBe('某某厅')
  })
})

describe('pickSiteSample', () => {
  it('优先第一条启用且列表类的链接（列表选择器只能在列表页上数）', () => {
    const links = [
      { url: 'https://e.gov.cn/a.html', url_type: 'detail', enabled: true },
      { url: 'https://e.gov.cn/list/', url_type: 'list', enabled: true },
    ]
    expect(pickSiteSample(links).url).toBe('https://e.gov.cn/list/')
  })

  it('跳过停用行与空 URL；全不可用 → null', () => {
    expect(pickSiteSample([
      { url: 'https://e.gov.cn/list/', url_type: 'list', enabled: false },
      { url: '  ', url_type: 'list', enabled: true },
    ])).toBeNull()
    expect(pickSiteSample([])).toBeNull()
  })

  it('没有列表类就退而取首条启用的（详情页上验标题/正文照样有意义）', () => {
    const links = [
      { url: 'https://e.gov.cn/x.html', url_type: 'detail', enabled: true },
      { url: 'https://e.gov.cn/y.html', url_type: 'home', enabled: true },
    ]
    expect(pickSiteSample(links).url).toBe('https://e.gov.cn/x.html')
  })
})
