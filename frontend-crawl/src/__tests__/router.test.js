import { describe, it, expect } from 'vitest'

/* v0.96：告警并进本模块后，`/crawl#/alerts` 成了对外真实存在的深链（侧栏、任务抽屉、
   以及用户自己存的 URL 都会用它）。
   🔴 **路由表写错是静默的**：`parse()` 里是 `MAP[h] || 'dashboard'` —— 键名拼错不会报错，
   只是把用户丢回驾驶舱，看起来像「点了没反应」。所以这里逐个钉住。

   ⚠️ 本仓 vitest 的 environment 是 **node**（vitest.config.js），没有 window。
   `router.js` 的模块级代码整段包在 `typeof window !== 'undefined'` 里，直接 import 只会拿到
   几个 ref 的**初值**，测不到解析。这里在 import 之前手工塞一个最小 window 桩 ——
   比为一个断言给整个仓库引 jsdom 便宜得多。 */
async function loadRouter(hash) {
  globalThis.window = { location: { hash }, addEventListener() {} }
  // 模块级代码只在**首次** import 时执行，所以要配上 query 强制重新求值，
  // 否则第二次调用拿到的是第一次的缓存（ROUTE 会停在上一轮解析出来的值）。
  const mod = await import(/* @vite-ignore */ '../router.js?t=' + encodeURIComponent(hash))
  return mod
}

describe('crawl 路由表 stores/../router.js', () => {
  const CASES = {
    '#/alerts': 'alerts',
    '#/tasks': 'tasks',
    '#/dashboard': 'dashboard',
    '#/data-sources': 'data-sources',
    '#/sources': 'sources',
    '#/usage': 'usage',
    '#/approval': 'approval',
  }

  for (const [hash, route] of Object.entries(CASES)) {
    it(`${hash} → ${route}`, async () => {
      const { ROUTE } = await loadRouter(hash)
      expect(ROUTE.value).toBe(route)
    })
  }

  it('#/sources/{id} 仍走详情分支（没被 /alerts 抢走）', async () => {
    const { ROUTE, PARAMS } = await loadRouter('#/sources/cs_abc')
    expect(ROUTE.value).toBe('source-detail')
    expect(PARAMS.value).toEqual({ id: 'cs_abc' })
  })

  it('未知 hash 落回驾驶舱（既有兜底，不是本次改动）', async () => {
    const { ROUTE } = await loadRouter('#/nope')
    expect(ROUTE.value).toBe('dashboard')
  })

  it('ALERT_TAB 默认 overview —— 子屏状态刻意不进 hash', async () => {
    const { ALERT_TAB } = await loadRouter('#/alerts')
    expect(ALERT_TAB.value).toBe('overview')
  })
})
