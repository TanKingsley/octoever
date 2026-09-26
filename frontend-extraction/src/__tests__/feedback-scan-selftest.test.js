import { describe, it, expect } from 'vitest'
import { scanScript } from './feedback-scan.js'

/* 扫描器的**自测**（合成输入，不依赖仓库现状）。
   为什么单独要这一份：契约用例跑的是真实源码，而真实源码里每种形状只出现一次 ——
   一旦那处写法变了，判据就跟着退化，用例却仍然是绿的（**判据跟着被改动**是假绿的经典形态）。
   这里把每种形状**钉死在字符串里**，改判据就会红。*/
const one = (src) => {
  const sites = scanScript(src).filter(s => s.kind === 'api')
  expect(sites.length, '这份合成输入应当恰好有一个 api 调用点').toBe(1)
  return sites[0]
}

describe('反馈层扫描器自测', () => {
  it('链式 .catch 外面套着会弹提示的 try ⇒ **两层都算守护**', () => {
    /* 🔴 只认「最近的那层」会把这条判成静默（内层 `catch(()=>{})` 是空的）⇒ 假红。
       真实先例：`ConfigsView.doImport` 的逐项 catch 外面就是会报总数的 try。 */
    const s = one(`
      async function f() {
        try {
          await app.api('/x', { method: 'POST' }).catch(() => {})
        } catch (e) { app.t(e.message, 'error') }
      }`)
    expect(s.guards).toHaveLength(2)
    expect(s.guards.filter(g => /\.t\(/.test(g.src))).toHaveLength(1)
    expect(s.guards.map(g => g.n)).toEqual([0, 1])
  })

  it('只有 finally、没有 catch 的 try **不算守护**（错误照样飞出去）', () => {
    const s = one(`
      async function f() { try { await app.api('/x', { method: 'POST' }) } finally { done() } }`)
    expect(s.guards).toHaveLength(0)
  })

  it('空 catch 的语句数是 0（不是靠源码切片判空 —— `{}` 的切片是 "{}"）', () => {
    const s = one(`
      async function f() { try { await app.api('/x', { method: 'POST' }) } catch (e) {} }`)
    expect(s.guards).toHaveLength(1)
    expect(s.guards[0].n).toBe(0)
  })

  it('方法判定：缺省 GET、字面量取原值、动态串按「写了」处理', () => {
    expect(one(`app.api('/x')`).method).toBe('GET')
    expect(one(`app.api('/x', { method: 'DELETE' })`).method).toBe('DELETE')
    expect(one(`app.api(url, { method: m })`).method).toBe('?动态')
  })

  it('标记粒度：函数头 ⇒ fn（整个函数免）', () => {
    const fnHead = one(`
      /* \`@no-toast-ok\` 理由：内联回执 */
      async function f() { await app.api('/x', { method: 'POST' }).catch(() => {}) }`)
    expect([fnHead.noToast, fnHead.markWhere]).toEqual([true, 'fn'])
  })

  it('标记粒度：调用点同行 ⇒ line，且**同函数里另一条调用不受影响**', () => {
    /* 🔴 这条钉的是「粒度」本身：真实先例 `TasksView.saveResultEdit` ——
       主写 PUT 必须继续受「失败要弹」约束，只有它下面那条留痕请求该被豁免。
       用函数头去免会把主写一起放过（本批差点这么做）。 */
    const sites = scanScript(`
      async function f() {
        await app.api('/a', { method: 'POST' })
        await app.api('/b', { method: 'POST' }).catch(() => {})   // @silent-ok 理由：留痕
      }`).filter(s => s.kind === 'api')
    expect(sites).toHaveLength(2)
    expect([sites[0].silent, sites[0].markWhere]).toEqual([false, 'line'])
    expect([sites[1].silent, sites[1].markWhere]).toEqual([true, 'line'])
  })

  it('success 级提示按**所在函数**归位（顶层语句归到 (顶层)）', () => {
    const hits = scanScript(`
      app.t('已保存', 'success')
      async function g() { app.t('已推送', 'success') }`).filter(s => s.kind === 'success')
    expect(hits.map(h => h.fn).sort()).toEqual(['(顶层)', 'g'])
  })
})
