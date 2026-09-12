import { describe, it, expect, vi } from 'vitest'
import { createPaginationPreview, fetchPaginationPreview } from '../paginationPreview.js'

/* 分页模板配置期预览的前端侧（v0.64）。

   本模块只做三件事：组装请求、**静默降级**、**最新回包胜出**。展开判定一律在后端
   （`POST /crawl/preview-pagination`，展开走 engine._expand_page_url 单一实现）——
   分页展开有 6 条分派规则，前端复刻一份必然漂移（同 selectorLint 的约定）。

   必须钉死的点：
   1. 取不到后端 / 响应形状异常 → `null`（宁可不报，也不误报 → 组件整块不渲染）；
   2. `state` 读出来是**普通值**而非 Ref（同 actionError / createSelectorLinter 的坑）；
   3. 模板留空 = 未配分页 → **不发请求**（既有说明已交代「留空=单页」，不必打扰）。 */

/** 造一个假的 app.api：resolve 成给定的预览结构。 */
function fakeApi(payload, { throwOn = false } = {}) {
  const calls = []
  const api = vi.fn(async (url, opts) => {
    calls.push({ url, opts })
    if (throwOn) throw new Error('network down')
    return { json: async () => payload }
  })
  api.calls = calls
  return api
}

const BARE = { ok: false, kind: 'bare_placeholder', message: '模板只有页码占位、没有落点', pages: [], total: 0, truncated: false }
const GOOD = {
  ok: true, kind: 'numbered', message: '按编号模板展开：种子是第 1 页，下列为后续页。',
  note: '', total: 2, truncated: false, budget_declared: true,
  pages: [{ n: 2, url: 'https://a.example/index_1.html' }, { n: 3, url: 'https://a.example/index_2.html' }],
}

describe('fetchPaginationPreview', () => {
  it('正常回包原样返回', async () => {
    expect(await fetchPaginationPreview(fakeApi(GOOD), { seed: 's', template: 'index_{n-1}.html' }))
      .toEqual(GOOD)
  })

  /* `budget_declared` 必须**原样透传**（组件靠它决定显不显示「共 N 页」）——
     本层不得改写、不得因缺省而补 true。入口链接层的预算未声明 → false → 计数隐藏。 */
  it('budget_declared 透传，缺省不补 true', async () => {
    const undeclared = { ...GOOD, budget_declared: false }
    expect((await fetchPaginationPreview(fakeApi(undeclared), { seed: 's', template: 'p{n}' })).budget_declared)
      .toBe(false)
    const { budget_declared: _drop, ...noField } = GOOD
    expect('budget_declared' in await fetchPaginationPreview(fakeApi(noField), { seed: 's', template: 'p{n}' }))
      .toBe(false)   // 旧后端没这字段 → 组件 v-if 取 falsy → 不显示（保守侧）
  })

  it('模板留空 / 全空白 → null，且**不发请求**', async () => {
    const api = fakeApi(GOOD)
    expect(await fetchPaginationPreview(api, { seed: 's', template: '' })).toBeNull()
    expect(await fetchPaginationPreview(api, { seed: 's', template: '   ' })).toBeNull()
    expect(await fetchPaginationPreview(api, { seed: 's' })).toBeNull()
    expect(api).not.toHaveBeenCalled()
  })

  it('后端抛错 → null（静默降级，不误报）', async () => {
    const r = await fetchPaginationPreview(fakeApi(null, { throwOn: true }),
                                           { seed: 's', template: 'p{n}' })
    expect(r).toBeNull()
  })

  it('响应形状异常（无 kind / 非对象）→ null', async () => {
    expect(await fetchPaginationPreview(fakeApi({}), { seed: 's', template: 'p{n}' })).toBeNull()
    expect(await fetchPaginationPreview(fakeApi(null), { seed: 's', template: 'p{n}' })).toBeNull()
  })

  it('api 不是函数 → null（组件可能在 store 就绪前挂载）', async () => {
    expect(await fetchPaginationPreview(null, { seed: 's', template: 'p{n}' })).toBeNull()
  })

  it('请求体形状 + _silent（背景预览不该闪全局忙指示）', async () => {
    const api = fakeApi(GOOD)
    await fetchPaginationPreview(api, { seed: 'https://a.example/x', template: 'p{n}', maxPages: 8 })
    expect(api.calls[0].url).toBe('/api/v1/crawl/preview-pagination')
    expect(api.calls[0].opts._silent).toBe(true)
    expect(api.calls[0].opts.body).toEqual({
      seed: 'https://a.example/x', template: 'p{n}', max_pages: 8,
    })
  })

  it('缺省 maxPages → null 上送（后端按全局默认钳制）；seed 非串转字符串', async () => {
    const api = fakeApi(GOOD)
    await fetchPaginationPreview(api, { seed: undefined, template: 'p{n}' })
    expect(api.calls[0].opts.body).toEqual({ seed: '', template: 'p{n}', max_pages: null })
  })
})

describe('createPaginationPreview', () => {
  it('state 读出来是普通值（不是 Ref —— 否则模板 v-if 恒真）', async () => {
    const pv = createPaginationPreview(fakeApi(GOOD))
    expect(pv.state).toBeNull()
    expect(pv.pending).toBe(false)
    await pv.run({ seed: 's', template: 'p{n}' })
    expect(pv.state).toEqual(GOOD)          // 直接是值；Ref 才有的 .value 读不到
    expect(pv.state.value).toBeUndefined()
  })

  it('run 写入结果', async () => {
    const pv = createPaginationPreview(fakeApi(GOOD))
    await pv.run({ seed: 's', template: 'index_{n-1}.html' })
    expect(pv.state).toEqual(GOOD)
    expect(pv.pending).toBe(false)
  })

  it('schedule 防抖：连打多次只发一次，且用最后一次的输入', async () => {
    vi.useFakeTimers()
    try {
      const api = fakeApi(GOOD)
      const pv = createPaginationPreview(api, { debounce: 300 })
      pv.schedule({ seed: 's', template: 'p{n}' })
      pv.schedule({ seed: 's', template: 'page/{n}' })
      pv.schedule({ seed: 's', template: 'index_{n-1}.html' })
      expect(api).not.toHaveBeenCalled()
      await vi.advanceTimersByTimeAsync(300)
      expect(api).toHaveBeenCalledTimes(1)
      expect(api.calls[0].opts.body.template).toBe('index_{n-1}.html')
    } finally {
      vi.useRealTimers()
    }
  })

  it('丢弃过期回包：先发的慢响应不能覆盖后发的新结论', async () => {
    const resolvers = []
    const api = vi.fn(() => new Promise((res) => resolvers.push(res)))
    const pv = createPaginationPreview(api)

    const p1 = pv.run({ seed: 's', template: 'old{n}' })
    const p2 = pv.run({ seed: 's', template: 'new{n}' })
    // 后发的先回来
    resolvers[1]({ json: async () => ({ ...GOOD, message: '新' }) })
    await p2
    // 先发的后回来 —— 必须被丢掉
    resolvers[0]({ json: async () => ({ ...BARE }) })
    await p1
    expect(pv.state.message).toBe('新')
    expect(pv.state.kind).toBe('numbered')
  })

  it('clear 清空并作废在途回包', async () => {
    let resolveIt
    const api = vi.fn(() => new Promise((res) => { resolveIt = res }))
    const pv = createPaginationPreview(api)
    const p = pv.run({ seed: 's', template: 'p{n}' })
    pv.clear()
    resolveIt({ json: async () => GOOD })
    await p
    expect(pv.state).toBeNull()
  })

  it('clear 取消防抖中的待发请求', async () => {
    vi.useFakeTimers()
    try {
      const api = fakeApi(GOOD)
      const pv = createPaginationPreview(api, { debounce: 300 })
      pv.schedule({ seed: 's', template: 'p{n}' })
      pv.clear()
      await vi.advanceTimersByTimeAsync(500)
      expect(api).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('降级为 null 时 state 归零（组件据此不渲染）', async () => {
    const pv = createPaginationPreview(fakeApi(null, { throwOn: true }))
    await pv.run({ seed: 's', template: 'p{n}' })
    expect(pv.state).toBeNull()
  })
})
