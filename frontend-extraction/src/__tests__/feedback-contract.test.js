import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { SRC, RAW, SITES, at, SUCCESS_OK, MARK_OK, LINE_MARK_OK, SILENT_OK, NO_TOAST_OK } from './feedback-scan.js'

/* 反馈层契约（第 ⑤ 项）。扫描器在 `feedback-scan.js`（放在 `__tests__/` 下 ⇒ 它自己不被扫）。
   🔴 每条断言各自钉住一个**真实发生过的失败形态**（都是本批修掉的东西）：
     ① 放飞请求（不 try 不 catch，连 unhandled rejection 都没人接）；
     ② 写操作失败后**界面上没有任何回执**（弹窗照关、列表照旧 ⇒ 用户以为存上了）；
     ③ 成功类提示泛滥（本仓口径与采集一致：行状态自明就不该打断）。*/

describe(`反馈层契约（扫描 ${SITES.length} 个 api 调用点）`, () => {
  it('扫描本身有效（否则下面的断言全是空过）', () => {
    expect(SITES.length).toBeGreaterThan(100)
    expect(RAW.filter(s => s.kind === 'success').length).toBeGreaterThan(2)
  })

  it('每个调用点都被 try/catch 或 .catch() 兜住（不许放飞请求）', () => {
    expect(SITES.filter(s => !s.guards.length && !s.silent).map(at)).toEqual([])
  })

  it('写操作的失败必须在界面上有回执（提示或别的回执面板）', () => {
    const bad = SITES.filter(s => {
      if (s.method === 'GET' || s.silent || s.noToast) return false
      if (s.guards.length === 0) return true                    // 连 catch 都没有
      if (s.guards.some(g => /\.t\(/.test(g.src))) return false  // 某层守护里弹了提示
      return !s.fnHasToast                                       // 退一步：所在函数里有提示（批量循环累计后统一报）
    })
    expect(bad.map(at)).toEqual([])
  })

  it('写操作的 catch 体不许是空的（空 catch = 静默失败）', () => {
    /* 判空看**语句数**（`g.n`），不看源码切片 —— `catch (e) {}` 的切片是 `"{}"` 不是 `""`，
       用切片判空这条断言永远不会红（本批踩过：变异 M2 全绿才发现）。 */
    const bad = SITES.filter(s => s.method !== 'GET' && !s.silent && !s.noToast &&
                                  s.guards.some(g => g.n === 0))
    expect(bad.map(at)).toEqual([])
  })

  it('stores/app.js 的 api() 自己不许弹提示（提示归调用点，否则轮询会把队列刷成噪音）', () => {
    const src = readFileSync(join(SRC, 'stores/app.js'), 'utf8')
    const body = src.slice(src.indexOf('async function api('), src.indexOf('return { activeTab'))
    expect(body).not.toMatch(/\bt\(/)       // 它只负责把错误抛出去
    expect(body).toMatch(/catch/)
  })

  it("'success' 级提示只出现在白名单函数里", () => {
    const hits = RAW.filter(s => s.kind === 'success').map(s => `${s.file}::${s.fn}`)
    expect([...new Set(hits)].sort()).toEqual([...SUCCESS_OK].sort())
  })

  it('豁免标记必须带理由、粒度正确，且每一处都要能对上号', () => {
    const buckets = { fn: [], line: [] }
    for (const s of SITES) {
      if (!s.silent && !s.noToast) continue
      const kind = s.silent ? 'silent' : 'no-toast'
      buckets[s.markWhere].push({
        key: `${s.file}::${s.fn} [${kind}]`,
        near: s.markWhere === 'fn' ? s.fnHead : s.lineSrc,   // 理由必须写在**标记所在的那一处**
      })
    }
    for (const [where, list] of Object.entries(buckets)) {
      const uniq = [...new Map(list.map(x => [x.key, x])).values()]
      for (const { key, near } of uniq) {
        expect(near, `${key} 的 ${where} 标记缺理由`).toMatch(/理由|静默|回执|不弹/)
      }
    }
    /* 标记不许乱撒：两档各自是白名单，多一处少一处都红 */
    const keys = (list) => [...new Set(list.map(x => x.key))].sort()
    expect(keys(buckets.fn)).toEqual([...MARK_OK].sort())
    expect(keys(buckets.line)).toEqual([...LINE_MARK_OK].sort())
  })

  it('裸标记字样不许出现在别处（标记只写在函数头注释里）', () => {
    const bad = []
    for (const f of new Set(SITES.map(s => s.file))) {
      const src = readFileSync(join(SRC, f), 'utf8')
      const n = (src.match(new RegExp(`${SILENT_OK}|${NO_TOAST_OK}`, 'g')) || []).length
      const used = SITES.filter(s => s.file === f && (s.silent || s.noToast))
      /* 同一函数里若有两处 api 调用点会数两次 ⇒ 比的是「调用点数 ≥ 标记数」这个上界，
         真正钉住「有没有多余的标记」的是上面那条白名单相等断言。这里只抓**没有调用点却写了标记**。*/
      if (n > 0 && used.length === 0) bad.push(`${f} 有 ${n} 处标记字样，但没有任何调用点认领它`)
    }
    expect(bad).toEqual([])
  })
})
