import { describe, it, expect, vi } from 'vitest'
import { createSelectorLinter, fetchSelectorLint, lintPayload } from '../selectorLint.js'

/* 选择器语法体检的前端侧（v0.52，2026-09-11 湖北事故复盘）。

   本模块只做三件事：组装请求、**静默降级**、**最新回包胜出**。判定一律在后端
   （`POST /crawl/validate-selectors`）—— 前端 `querySelector` 是另一套引擎，两套判据必然漂移。

   三个必须钉死的点：
   1. 取不到后端 → `{}`（宁可不报，也不误报）；
   2. `errors` 读出来是**普通对象**而非 Ref（同 actionError 的坑，模板里才会自动拆）；
   3. 连续输入时先发的回包若后到，**不能**覆盖新结论。 */

/** 造一个假的 app.api：resolve 成 `{ results }`。 */
function fakeApi(results, { throwOn = false } = {}) {
  const calls = []
  const api = vi.fn(async (url, opts) => {
    calls.push({ url, opts })
    if (throwOn) throw new Error('network down')
    return { json: async () => ({ ok: true, results }) }
  })
  api.calls = calls
  return api
}

const BAD = { ok: false, kind: 'fullwidth', message: '选择器里有全角字符「｜」(U+FF5C)' }

describe('lintPayload', () => {
  it('只送非空值（空串不体检，后端也会省略）', () => {
    expect(lintPayload({ a: '', b: '   ', c: null, d: 'li a' })).toEqual({ d: 'li a' })
  })

  it('非字符串值转字符串（键只当不透明标识）', () => {
    expect(lintPayload({ 'fields.0': 'div[' })).toEqual({ 'fields.0': 'div[' })
  })

  it('超过 64 键先丢弃（整批 400 会连合法键一起报没）', () => {
    const map = {}
    for (let i = 0; i < 70; i++) map[`k${i}`] = 'li a'
    expect(Object.keys(lintPayload(map))).toHaveLength(64)
  })
})

describe('fetchSelectorLint', () => {
  it('只保留有 message 的键（ok 且无话可说 → 不渲染）', async () => {
    const api = fakeApi({
      a: { ok: true, kind: 'ok', message: '' },
      b: BAD,
      c: { ok: true, kind: 'fullwidth_warn', message: '语法能过但会 0 命中' },
    })
    expect(await fetchSelectorLint(api, { a: 'li a', b: '｜', c: 'div ｜ p' })).toEqual({
      b: { ok: false, kind: 'fullwidth', message: BAD.message },
      c: { ok: true, kind: 'fullwidth_warn', message: '语法能过但会 0 命中' },
    })
  })

  it('警告级也保留（ok:true + 有 message = 不阻断但要提示）', async () => {
    const api = fakeApi({ s: { ok: true, kind: 'fullwidth_warn', message: '注意' } })
    const out = await fetchSelectorLint(api, { s: '｜' })
    expect(out.s.ok).toBe(true)
  })

  it('后端抛错 → 静默返回 {}（宁可不报也不误报）', async () => {
    expect(await fetchSelectorLint(fakeApi(null, { throwOn: true }), { s: '｜' })).toEqual({})
  })

  it('响应体没有 results（异常形状）→ {}', async () => {
    const api = vi.fn(async () => ({ json: async () => ({}) }))
    expect(await fetchSelectorLint(api, { s: '｜' })).toEqual({})
  })

  it('全空 map → 不发请求', async () => {
    const api = fakeApi({})
    expect(await fetchSelectorLint(api, { a: '', b: ' ' })).toEqual({})
    expect(api).not.toHaveBeenCalled()
  })

  it('调用带 _silent（背景校验不该闪全局忙指示）', async () => {
    const api = fakeApi({ s: BAD })
    await fetchSelectorLint(api, { s: '｜' })
    expect(api.calls[0].opts._silent).toBe(true)
    expect(api.calls[0].url).toBe('/api/v1/crawl/validate-selectors')
  })
})

describe('createSelectorLinter', () => {
  it('errors 读出来是普通对象（不是 Ref —— 否则模板 v-if 恒真）', () => {
    const lint = createSelectorLinter(fakeApi({}))
    expect(lint.errors).toEqual({})
    expect(typeof lint.errors).not.toBe('function')
    expect(lint.errors.value).toBeUndefined()
  })

  it('run 写入结果', async () => {
    const lint = createSelectorLinter(fakeApi({ s: BAD }))
    await lint.run({ s: '｜' })
    expect(lint.errors.s.message).toBe(BAD.message)
  })

  it('schedule 防抖：连打多次只发一次请求', async () => {
    vi.useFakeTimers()
    try {
      const api = fakeApi({ s: BAD })
      const lint = createSelectorLinter(api, { debounce: 300 })
      lint.schedule({ s: 'a' })
      lint.schedule({ s: 'ab' })
      lint.schedule({ s: 'abc' })
      expect(api).not.toHaveBeenCalled()
      await vi.advanceTimersByTimeAsync(300)
      expect(api).toHaveBeenCalledTimes(1)
      expect(api.calls[0].opts.body.selectors).toEqual({ s: 'abc' })
    } finally {
      vi.useRealTimers()
    }
  })

  it('丢弃过期回包：先发的慢响应不能覆盖后发的新结论', async () => {
    const resolvers = []
    const api = vi.fn(() => new Promise((res) => resolvers.push(res)))
    const lint = createSelectorLinter(api)

    const p1 = lint.run({ s: 'old' })
    const p2 = lint.run({ s: 'new' })
    // 后发的先回来
    resolvers[1]({ json: async () => ({ results: { s: { ok: true, kind: 'ok', message: '新' } } }) })
    await p2
    // 先发的后回来 —— 必须被丢掉
    resolvers[0]({ json: async () => ({ results: { s: { ok: false, kind: 'syntax', message: '旧' } } }) })
    await p1
    expect(lint.errors.s.message).toBe('新')
  })

  it('clear 清空并作废在途回包', async () => {
    let resolveIt
    const api = vi.fn(() => new Promise((res) => { resolveIt = res }))
    const lint = createSelectorLinter(api)
    const p = lint.run({ s: '｜' })
    lint.clear()
    resolveIt({ json: async () => ({ results: { s: BAD } }) })
    await p
    expect(lint.errors).toEqual({})
  })

  it('clear 取消防抖中的待发请求', async () => {
    vi.useFakeTimers()
    try {
      const api = fakeApi({ s: BAD })
      const lint = createSelectorLinter(api, { debounce: 300 })
      lint.schedule({ s: '｜' })
      lint.clear()
      await vi.advanceTimersByTimeAsync(500)
      expect(api).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })
})
