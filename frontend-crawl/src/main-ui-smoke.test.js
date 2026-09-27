/* 主前端（CDN 无构建，src/octoever/static/js 直接运行）关键交互冒烟 ——
   复用 frontend-crawl 的 vitest 环境跑 main 前端的纯交互逻辑：
   store 是浏览器全局脚本（window.X 挂载），用 node:vm 注入 Vue/document/
   localStorage/fetch/confirm 桩后按依赖序加载；HTML 反闪结构用 fs 直读断言。

   覆盖 P2 ④-2 两项前端修复的回归：
   - toast() 恢复真实实现：push → 自动消失，空文本不弹（④-2a）
   - 暗色闪白：全部页面 head 必须有 data-theme 反闪脚本，且先于样式表（④-2a）
   另覆盖关键 store 交互：主题切换持久化、参数模板保存/应用、清历史的**两击武装**闸。

   🔴 原生 confirm / alert / prompt 全部换成**绊线**（被调用即抛）：旧桩 `() => true` 会把
   重新引入的原生弹窗静默放行，用例照样绿 —— 那种绿是零信息。 */
import { readFileSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'
import { describe, it, expect, vi } from 'vitest'
import * as Vue from 'vue'  // 命名导出（vue 包无 default）；Vue.reactive/ref/computed 供 store 加载

const __dirname = dirname(fileURLToPath(import.meta.url))
const STATIC = resolve(__dirname, '../../src/octoever/static')
const JS = resolve(STATIC, 'js')
// 全部顶层页面：缺一个就说明新页面漏了反闪脚本（暗色用户会白屏）。
// 注：旧 crawl.html 已删除，爬虫页由 Vite 构建的 crawl-dist/index.html 提供（/crawl 路由），
// 其反闪结构不同（html 标签无静态 data-theme，靠脚本运行时设置），单独断言于下方用例。
const PAGES = [
  'board.html', 'dashboard.html', 'docs.html',
  'index.html', 'login.html', 'share.html', 'spaces.html', 'user.html',
]

function makeLocalStorage() {
  const m = new Map()
  return {
    getItem: k => (m.has(k) ? m.get(k) : null),
    setItem: (k, v) => m.set(k, String(v)),
    removeItem: k => m.delete(k),
    clear: () => m.clear(),
  }
}

function makeDocument() {
  const attrs = {}
  return {
    documentElement: {
      setAttribute: (k, v) => { attrs[k] = String(v) },
      getAttribute: k => (k in attrs ? attrs[k] : null),
    },
    addEventListener: () => {},
    removeEventListener: () => {},
    querySelector: () => null,
    getElementById: () => null,
    querySelectorAll: () => [],
    activeElement: null,
  }
}

/* fetch 桩：记录每次调用的 method/url 供断言（如 clearHistory 是否真的发 DELETE）。
   `ctl.fail` 置真则所有请求返回 `ok:false` —— 用来验失败分支有提示而不是被静默吞掉。
   `ctl.status` 指定失败时的状态码（缺省 500）—— 有些失败的**文案按码分档**（403 要明说
   「需要编辑及以上权限」），只造一种码就分不出文案有没有真的分档。
   `ctl.json` 是 **URL → 响应体** 的映射（缺省 `{}`）—— 用来验「按服务端返回的形状分档播报」
   （发布那条路的 `corpus` 字段有 7 种形状，只造一种就分不出文案有没有真的分档）。
   默认形状照抄真实 Response（调用方可能读 `r.ok`，桩少了这个键就会 TypeError）。 */
function makeFetch(requests, ctl = {}) {
  return async (url, opts = {}) => {
    if (ctl.throwErr) throw new TypeError('Failed to fetch')   // 网络层直接抛（断网/DNS）
    requests.push({ method: opts.method || 'GET', url })
    const status = ctl.fail ? (ctl.status || 500) : 200
    return {
      ok: status < 400, status,
      headers: { get: () => null },
      json: async () => ((ctl.json && ctl.json[url] !== undefined) ? ctl.json[url] : {}),
      text: async () => '',
      blob: async () => ({ size: 0 }),
    }
  }
}

/* 原生弹窗绊线：被调到就抛，返回的函数本身不计次（用例只关心「有没有被调」）。 */
function nativeDialogTripwire(name) {
  return () => { throw new Error('原生 ' + name + ' 已从门户移除，不该再被调用') }
}

/* 按浏览器加载顺序执行四个 store（共享同一 sandbox / window）。
   theme 可预设 localStorage，模拟暗色用户刷新首屏。
   ⚠️ 连 `setTimeout`/`clearTimeout` 一起注入 sandbox ⇒ 用例若要用 `vi.useFakeTimers()`，
   **必须先 useFakeTimers 再 makeHarness**，否则 sandbox 抓到的是宿主真计时器。 */
function makeHarness({ theme } = {}) {
  const localStorage = makeLocalStorage()
  if (theme) localStorage.setItem('nl2sql-theme', theme)
  const document = makeDocument()
  const requests = []
  const ctl = { fail: false }
  const fetch = makeFetch(requests, ctl)
  const window = { location: { pathname: '/login', href: '' }, fetch }
  const sandbox = {
    Vue, window, document, localStorage, fetch,
    confirm: nativeDialogTripwire('confirm'),
    alert: nativeDialogTripwire('alert'),
    prompt: nativeDialogTripwire('prompt'),
    navigator: { clipboard: { writeText: async () => {} } },
    App: null,
    console, setTimeout, clearTimeout,
  }
  vm.createContext(sandbox)
  const run = f => vm.runInContext(readFileSync(resolve(JS, f), 'utf8'), sandbox, { filename: f })
  run('i18n.js')          // 定义全局 I18n（var I18n 落 sandbox，window.I18n 同对象）
  run('stores/app-store.js')
  sandbox.App = sandbox.window.AppStore
  run('stores/query-store.js')
  run('stores/query-history.js')
  run('stores/query-schema.js')
  return { Q: sandbox.window.QueryStore, App: sandbox.window.AppStore, I18n: sandbox.I18n, document, localStorage, requests, ctl }
}

describe('toast 轻提示（④-2a 恢复）', () => {
  it('push 进 toasts，id/text/type 齐备，duration 后自动消失', async () => {
    const { Q } = makeHarness()
    Q.toast('保存成功', 'success')
    expect(Q.toasts).toHaveLength(1)
    expect(Q.toasts[0].text).toBe('保存成功')
    expect(Q.toasts[0].type).toBe('success')
    expect(Q.toasts[0].id).toBeTruthy()

    Q.toast('bye', 'info', 1)
    await new Promise(r => setTimeout(r, 30))
    // 3000ms 的「保存成功」仍在，1ms 的 bye 已消失
    expect(Q.toasts).toHaveLength(1)
    expect(Q.toasts[0].text).toBe('保存成功')
  })

  it('空文本/纯空白不弹（避免空盒）', () => {
    const { Q } = makeHarness()
    Q.toast('', 'error')
    Q.toast('   ', 'info')
    expect(Q.toasts).toHaveLength(0)
  })
})

describe('主题（④-2a 暗色闪白）', () => {
  it('加载时应用持久化主题到 documentElement（暗色用户不白闪）', () => {
    const { App, document } = makeHarness({ theme: 'dark' })
    expect(App.theme).toBe('dark')
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
  })

  it('未持久化时默认浅色', () => {
    const { App, document } = makeHarness()
    expect(App.theme).toBe('light')
    expect(document.documentElement.getAttribute('data-theme')).toBe('light')
  })

  it('toggleTheme 翻转并持久化到 localStorage', () => {
    const { App, document, localStorage } = makeHarness({ theme: 'dark' })
    App.toggleTheme()
    expect(App.theme).toBe('light')
    expect(document.documentElement.getAttribute('data-theme')).toBe('light')
    expect(localStorage.getItem('nl2sql-theme')).toBe('light')
    App.toggleTheme()
    expect(localStorage.getItem('nl2sql-theme')).toBe('dark')
  })

  it('全部页面首屏 head 有反闪脚本，且先于样式表（漏页即白屏）', () => {
    for (const page of PAGES) {
      const html = readFileSync(resolve(STATIC, page), 'utf8')
      expect(html.slice(0, 240)).toMatch(/<html[^>]*\sdata-theme=/)
      const scriptIdx = html.indexOf("document.documentElement.setAttribute('data-theme'")
      expect(scriptIdx, `${page}: 缺少主题反闪脚本`).toBeGreaterThan(-1)
      const firstCss = html.indexOf('rel="stylesheet"')
      if (firstCss !== -1) {
        expect(scriptIdx, `${page}: 反闪脚本必须先于样式表加载`).toBeLessThan(firstCss)
      }
    }
  })

  it('Vite 构建的爬虫页 crawl-dist/index.html 反闪脚本先于样式表（html 标签无静态 data-theme，靠脚本运行时设置）', () => {
    const html = readFileSync(resolve(STATIC, 'crawl-dist/index.html'), 'utf8')
    const scriptIdx = html.indexOf("document.documentElement.setAttribute('data-theme'")
    expect(scriptIdx, '爬虫页: 缺少主题反闪脚本').toBeGreaterThan(-1)
    const firstCss = html.indexOf('rel="stylesheet"')
    expect(scriptIdx, '爬虫页: 反闪脚本必须先于样式表加载').toBeLessThan(firstCss)
  })
})

describe('门户右侧栏初始态（rightTab）', () => {
  /* 🔴 2026-09-27 的真回归：删死的「标注」tab 时，`app-store.js` 里
     `rightTab: 'history', // 'history' | ...` 被**整行删成纯注释**（键没了、注释留着）
     ⇒ `App.rightTab` 初值 `undefined` ⇒ 右栏体三个 `v-if="App.rightTab==='…'"` 一个都不成立
     ⇒ **右栏一展开就是空白**。
     ⚠️ 它极难自行暴露：`undefined === 'history'` 不报错不告警、模板 compile 照样绿，而且
     **点一下 tab 就恢复**（Vue 3 响应式允许新增键）⇒ 只有首帧那一屏坏、随手点两下就复现不出来。
     ⛔ 判据刻意**不是**"等于 history"——`favorites` 也是合法的初值；判的是"落在真有面板体的 tab 上"。
     变异：① 删成注释 ⇒ 红；② 改 `'favorites'` ⇒ 绿（合法）；③ 改 `'history2'` ⇒ 红。 */
  it('初值必须落在**真有面板体**的那个 tab 上（undefined / 拼错 ⇒ 首帧空白）', () => {
    const { App } = makeHarness()
    const app = readFileSync(resolve(JS, 'app.js'), 'utf8')
    // 面板体 = history-panel 模板里那几个 `v-if="App.rightTab==='x'"` 分支。
    const bodies = new Set([...app.matchAll(/v-if="App\.rightTab==='([a-z_]+)'"/g)].map(m => m[1]))
    expect(bodies.size, '没扫到 rightTab 的面板体分支，抽取退化了').toBeGreaterThanOrEqual(2)
    expect(
      bodies.has(App.rightTab),
      `App.rightTab 初值是 ${JSON.stringify(App.rightTab)}，而面板体只有 ${[...bodies]}`
        + ' ⇒ 三个分支全不成立，右栏一展开就是空白（点一下 tab 才恢复）',
    ).toBe(true)
  })
})

describe('i18n 抽象层（④-2c）', () => {
  it('zh 默认：t() 回退 fallback 原文，{var} 插值生效，缺 fallback 回退 key', () => {
    const { I18n } = makeHarness()
    expect(I18n.t('toast.export_failed', '导出失败')).toBe('导出失败')
    expect(I18n.t('toast.copied', '已复制 {fmt}', { fmt: 'CSV' })).toBe('已复制 CSV')
    expect(I18n.t('toast.unknown_key', '未定义回退')).toBe('未定义回退')
    expect(I18n.t('toast.no_fallback')).toBe('toast.no_fallback')
  })

  it('setLocale 持久化到 localStorage，en 译文与插值生效', () => {
    const { I18n, localStorage } = makeHarness()
    expect(I18n.getLocale()).toBe('zh')
    I18n.setLocale('en')
    expect(localStorage.getItem('nl2sql-locale')).toBe('en')
    expect(I18n.t('toast.export_failed', '导出失败')).toBe('Export failed')
    expect(I18n.t('toast.db_sel_multi', '已选择 {n} 个数据库', { n: 3 })).toBe('Selected 3 databases')
  })

  it('store toast 走 i18n：zh 下输出与迁移前完全一致（零行为变化回归）', () => {
    const { Q } = makeHarness()
    Q.saveParamTemplate('月度汇总', '本月各月销售额', 'SELECT 1')
    expect(Q.toasts[0].text).toBe('参数模板已保存: 月度汇总')
    Q.toasts = []
    Q.resetAll()
    expect(Q.toasts[0].text).toBe('工作区已重置')
  })
})

describe('关键 store 交互', () => {
  it('参数模板：保存入 localStorage，应用回填输入框', () => {
    const { Q, localStorage } = makeHarness()
    Q.saveParamTemplate('月度汇总', '本月各月销售额', 'SELECT 1')
    expect(Q.paramTemplates).toHaveLength(1)
    expect(JSON.parse(localStorage.getItem('nl2sql-params'))).toHaveLength(1)
    Q.applyParamTemplate(Q.paramTemplates[0])
    expect(Q.question).toBe('本月各月销售额')
  })

  /* 清空历史 = 两击武装（原生 confirm 已删）。三条用例合起来才钉住语义：
     ① 首击只武装不发请求 ② 二击才删且撤防 ③ 别的键会顶掉武装 + 4s 自动撤防。 */
  it('清空历史：首击只武装，不发 DELETE', async () => {
    const { Q, requests } = makeHarness()
    Q.history = [{ id: 1, favorite: true }, { id: 2, favorite: false }]
    await Q.clearHistory()
    expect(Q.history).toHaveLength(2)       // 一条都没删
    expect(requests).toHaveLength(0)        // 也没发请求
    expect(Q.delArm).toBe('history')       // 只是点亮了
  })

  it('清空历史：二击才删未收藏、保留收藏并提示，且删完撤防', async () => {
    const { Q, requests } = makeHarness()
    Q.history = [{ id: 1, favorite: true }, { id: 2, favorite: false }]
    await Q.clearHistory()                  // 第一击：武装
    await Q.clearHistory()                  // 第二击：真删
    expect(Q.history).toHaveLength(1)
    expect(Q.history[0].favorite).toBe(true)
    expect(Q.toasts.some(t => t.text.includes('收藏保留'))).toBe(true)
    // 只对未收藏的 id=2 发过 DELETE
    expect(requests.filter(r => r.method === 'DELETE').map(r => r.url)).toEqual(['/api/v1/history/2'])
    expect(Q.delArm).toBe(null)            // 第二击顺手撤防，不会留在点亮态
  })

  it('清空历史：别的删除键会顶掉武装，4s 无第二击自动撤防', async () => {
    vi.useFakeTimers()                      // ⚠️ 必须先起假计时器再建 sandbox（见 makeHarness 注释）
    try {
      const { Q } = makeHarness()
      Q.history = [{ id: 1, favorite: true }, { id: 2, favorite: false }]
      expect(Q.armDelete('conv:9')).toBe(false)   // t=0：别处先武装（它的撤防点在 t=4s）
      vi.advanceTimersByTime(3000)
      await Q.clearHistory()                      // t=3s：键不同 ⇒ 武装转移过来，仍未删
      expect(Q.history).toHaveLength(2)
      expect(Q.delArm).toBe('history')
      // 🔴 这一段是「转移时必须 clearTimeout 掉旧计时器」的唯一判据：旧计时器 t=4s 到点，
      //    若没被清掉，它会把**新**的武装（本应 t=7s 才到点）提前 3s 撤掉。
      vi.advanceTimersByTime(1500)                // t=4.5s：已越过旧键的 4s，未到新键的 4s
      expect(Q.delArm).toBe('history')
      vi.advanceTimersByTime(3000)                // t=7.5s：新键自己的 4s 到点
      expect(Q.delArm).toBe(null)
      await Q.clearHistory()                      // 撤防后这一击又重新只武装
      expect(Q.history).toHaveLength(2)
      expect(Q.delArm).toBe('history')
    } finally {
      vi.useRealTimers()
    }
  })

  /* 收藏删除 = 两击武装（原为单击即发 DELETE，且失败被空 catch 吞掉，删了/失败了都没声）。
     这两条同时钉住「武装键必须前缀化」：不前缀化的话 'fav:' 会和同屏的 conv:/group: 等键互相顶掉武装。 */
  it('收藏删除：首击只武装，一个请求都不发', async () => {
    const { Q, requests } = makeHarness()
    Q.favorites = [{ id: 7, name: '月度汇总' }]
    await Q.deleteFavorite(7)
    expect(requests).toHaveLength(0)        // 连列表都没重载
    expect(Q.favorites).toHaveLength(1)
    expect(Q.delArm).toBe('fav:7')          // 只是点亮了
  })

  it('收藏删除：二击才发 DELETE 并撤防；请求失败要提示而不是静默', async () => {
    const { Q, requests, ctl } = makeHarness()
    Q.favorites = [{ id: 7, name: '月度汇总' }]
    await Q.deleteFavorite(7)               // 第一击：武装
    await Q.deleteFavorite(7)               // 第二击：真删
    expect(requests.filter(r => r.method === 'DELETE').map(r => r.url)).toEqual(['/api/v1/favorites/7'])
    expect(Q.delArm).toBe(null)             // 第二击顺手撤防

    ctl.fail = true                         // 之后所有请求都返回 ok:false
    await Q.deleteFavorite(9)
    await Q.deleteFavorite(9)
    expect(Q.toasts.some(t => t.text.includes('删除失败') && t.type === 'error')).toBe(true)
  })
})

/* 语料库（few-shot 示例）—— 2026-09-27 新批。
   🔴 这一组的存在理由：发布（40 级）与收录进语料（60 级）是**两档权限**，
   editor 点发布时「已发布」是绿的、语料写入却被跳过。若只播一句「已发布」，
   那次收录失败在界面上就是**静默 no-op** —— 正是这批要消灭的东西。
   所以每个 corpus 形状都必须有**自己的**文案与等级（success/warn/error 三档不能混）。 */
describe('发布 → 语料库：按服务端 corpus 形状分档播报', () => {
  const PUB = id => '/api/v1/favorites/' + id + '/published'
  const lastToast = Q => Q.toasts[Q.toasts.length - 1]

  async function publish(corpus, published = true) {
    const ctl = { json: { [PUB(1)]: { published, corpus } } }
    const h = makeHarness()
    // makeHarness 内部自己造 ctl，这里把映射塞给它用的那份（同对象引用）
    Object.assign(h.ctl, ctl)
    await h.Q.publishFavorite(1, published)
    return h
  }

  it('收录成功 ⇒ success，且文案说「收录为示例」', async () => {
    const { Q } = await publish({ action: 'ingested', example_id: 'abc', indexed: true, warnings: [] })
    expect(lastToast(Q).type).toBe('success')
    expect(lastToast(Q).text).toContain('收录为示例')
  })

  it('收录成功但向量写失败 ⇒ **error** 且指向「重建索引」（不能当成功播）', async () => {
    const { Q } = await publish({ action: 'ingested', indexed: false, reason: 'retriever_error' })
    expect(lastToast(Q).type).toBe('error')
    expect(lastToast(Q).text).toContain('重建索引')
  })

  it('收录成功但表/字段未过校验 ⇒ warn 且说「待核」', async () => {
    const { Q } = await publish({ action: 'ingested', indexed: true, warnings: ['表 orders 不存在'] })
    expect(lastToast(Q).type).toBe('warn')
    expect(lastToast(Q).text).toContain('待核')
  })

  it('权限不足（editor 发布）⇒ warn，明说未收录且门槛是分析师', async () => {
    const { Q } = await publish({ action: 'skipped', reason: 'insufficient_permission' })
    expect(lastToast(Q).type).toBe('warn')
    expect(lastToast(Q).text).toContain('未收录')
    expect(lastToast(Q).text).toContain('分析师')
    expect(lastToast(Q).type).not.toBe('success')   // 反断言：不许被当成成功
  })

  it('知识库问答（无 SQL）⇒ warn，与「权限不足」文案不同', async () => {
    const { Q } = await publish({ action: 'skipped', reason: 'empty_sql' })
    expect(lastToast(Q).type).toBe('warn')
    expect(lastToast(Q).text).toContain('知识库问答')
    expect(lastToast(Q).text).not.toContain('分析师')  // 分档真的分了，不是一个 else 兜的
  })

  it('SQL 语法错 ⇒ warn，明说未收录', async () => {
    const { Q } = await publish({ action: 'skipped', reason: 'syntax_error' })
    expect(lastToast(Q).type).toBe('warn')
    expect(lastToast(Q).text).toContain('语法')
  })

  it('响应没有 corpus 字段 ⇒ 退回老文案（不崩、不误报已收录）', async () => {
    const { Q } = await publish(undefined)
    expect(lastToast(Q).type).toBe('success')
    expect(lastToast(Q).text).not.toContain('收录为示例')
  })

  it('下架：移出了语料 ⇒ 文案带「移出语料库」', async () => {
    const { Q } = await publish({ action: 'removed', count: 1 }, false)
    expect(lastToast(Q).type).toBe('success')
    expect(lastToast(Q).text).toContain('移出语料库')
  })

  it('下架：本来就没收录 ⇒ 不谎称「移出语料库」', async () => {
    const { Q } = await publish({ action: 'none' }, false)
    expect(lastToast(Q).type).toBe('success')
    expect(lastToast(Q).text).not.toContain('移出语料库')
  })

  it('整个请求失败 ⇒ error，且一条 success 都不该有', async () => {
    const h = makeHarness()
    h.ctl.fail = true
    await h.Q.publishFavorite(1, true)
    expect(lastToast(h.Q).type).toBe('error')
    expect(h.Q.toasts.some(t => t.type === 'success')).toBe(false)
  })
})

/* 改收藏（`PUT /favorites/{id}`）—— 2026-09-27 新批。
   🔴 这条路由原先**完全无权限门**（改内容等于绕过「发布」那道 40 级门），补上 library(40)
   之后 viewer 会拿到 403；而 store 里原先只有 `catch` 网络错、**不看 `r.ok`**
   ⇒ 403 在界面上是「点回车、列表不变、一句提示都没有」。下面三条钉住失败不再是静默。 */
describe('改收藏：失败必须出声（原先空 catch + 不看 r.ok）', () => {
  const lastToast = Q => Q.toasts[Q.toasts.length - 1]

  it('403 ⇒ 明说「需要编辑及以上权限」，并重拉列表', async () => {
    const { Q, ctl, requests } = makeHarness()
    ctl.fail = true; ctl.status = 403
    await Q.updateFavorite(1, { name: '改名' })
    expect(lastToast(Q).type).toBe('error')
    expect(lastToast(Q).text).toContain('需要编辑及以上权限')
    // 重拉列表：不拉的话输入框里还留着刚敲的字，看着像改成了
    expect(requests.some(r => r.method === 'GET' && r.url.startsWith('/api/v1/favorites'))).toBe(true)
  })

  it('别的失败码 ⇒ 仍是 error，不套用 403 的措辞（分档真的分了）', async () => {
    const { Q, ctl } = makeHarness()
    ctl.fail = true                     // 500
    await Q.updateFavorite(1, { name: '改名' })
    expect(lastToast(Q).type).toBe('error')
    expect(lastToast(Q).text).not.toContain('需要编辑及以上权限')
  })

  it('网络异常（fetch 直接抛）⇒ 也要有提示', async () => {
    const { Q, ctl } = makeHarness()
    ctl.throwErr = true
    await Q.updateFavorite(1, { name: '改名' })
    expect(lastToast(Q).type).toBe('error')
  })

  it('成功 ⇒ 不弹（列表自己会变，本屏口径是「失败才出声」）', async () => {
    const { Q, requests } = makeHarness()
    await Q.updateFavorite(1, { name: '改名' })
    expect(Q.toasts).toHaveLength(0)
    expect(requests.some(r => r.method === 'PUT' && r.url === '/api/v1/favorites/1')).toBe(true)
  })
})

describe('语料库删除 / 重建 / 补收（两击武装）', () => {
  /* 武装键必须前缀化：同一屏上还有 fav:/group:/history 等键，不前缀化会互相顶掉武装
     （表现是「点了别处，这边的确认态莫名其妙没了」）。 */
  it('单条删除：首击只武装、零请求', async () => {
    const { Q, requests } = makeHarness()
    Q.corpus = [{ id: 'abc123', question: '月度汇总', sql: 'SELECT 1', tags: [] }]
    await Q.deleteCorpusExample('abc123')
    expect(requests).toHaveLength(0)
    expect(Q.corpus).toHaveLength(1)
    expect(Q.delArm).toBe('corpus:abc123')
  })

  it('单条删除：二击才发 DELETE 到 /examples/{id} 并撤防', async () => {
    const { Q, requests } = makeHarness()
    await Q.deleteCorpusExample('abc123')
    await Q.deleteCorpusExample('abc123')
    expect(requests.filter(r => r.method === 'DELETE').map(r => r.url)).toEqual(['/api/v1/examples/abc123'])
    expect(Q.delArm).toBe(null)
  })

  it('重建索引：首击只武装，二击才 POST（键 corpus-rebuild 与单条删除不撞）', async () => {
    const { Q, requests } = makeHarness()
    await Q.rebuildCorpusIndex()
    expect(requests).toHaveLength(0)
    expect(Q.delArm).toBe('corpus-rebuild')
    await Q.rebuildCorpusIndex()
    expect(requests.filter(r => r.method === 'POST').map(r => r.url)).toEqual(['/api/v1/examples/rebuild-index'])
    expect(Q.delArm).toBe(null)
  })

  it('补收：二击才 POST /examples/sync，并如实报出补收条数', async () => {
    const { Q, requests } = makeHarness()
    await Q.syncCorpus()
    expect(requests).toHaveLength(0)
    await Q.syncCorpus()
    expect(requests.filter(r => r.method === 'POST').map(r => r.url)).toEqual(['/api/v1/examples/sync'])
  })

  it('读语料失败（非 60 级 ⇒ 403）要有提示，不能静默空列表', async () => {
    const { Q, ctl } = makeHarness()
    ctl.fail = true
    await Q.loadCorpus()
    expect(Q.corpus).toEqual([])
    expect(Q.toasts.some(t => t.type === 'error')).toBe(true)
  })

  /* 🔴 成功**不发**右上角提示（2026-09-27 用户拍板）：这一屏的三个动作**屏幕本身就是反馈** ——
     删除直接让那一行消失、补收直接让列表多几条、重建的条数就在弹窗标题的「共 N 条」上。
     下面三条因此是**反断言**（钉的是"别弹"），变异 = 把对应的 toast 加回去 ⇒ 逐条打红。 */
  it('单条删除成功 ⇒ 一条提示都不弹（那一行消失本身就是反馈）', async () => {
    const { Q } = makeHarness()
    await Q.deleteCorpusExample('abc123')
    await Q.deleteCorpusExample('abc123')
    expect(Q.toasts).toHaveLength(0)
  })

  it('重建索引成功 ⇒ 不弹（条数在弹窗标题里，不另发提示）', async () => {
    const { Q } = makeHarness()
    await Q.rebuildCorpusIndex()
    await Q.rebuildCorpusIndex()
    expect(Q.toasts).toHaveLength(0)
  })

  it('补收成功 ⇒ 不弹（收进来的条目直接出现在列表里）', async () => {
    const { Q } = makeHarness()
    await Q.syncCorpus()
    await Q.syncCorpus()
    expect(Q.toasts).toHaveLength(0)
  })

  /* 反面：**失败仍然要弹** —— 失败时列表不会变，不弹就是静默 no-op（与上面三条是一对）。 */
  it('删除失败 ⇒ 仍然弹 error（列表不会变，静默就等于没发生）', async () => {
    const { Q, ctl } = makeHarness()
    ctl.fail = true
    await Q.deleteCorpusExample('abc123')
    await Q.deleteCorpusExample('abc123')
    expect(Q.toasts.some(t => t.type === 'error')).toBe(true)
  })

  it('重建/补收失败 ⇒ 仍然弹 error', async () => {
    const a = makeHarness(); a.ctl.fail = true
    await a.Q.rebuildCorpusIndex(); await a.Q.rebuildCorpusIndex()
    expect(a.Q.toasts.some(t => t.type === 'error')).toBe(true)
    const b = makeHarness(); b.ctl.fail = true
    await b.Q.syncCorpus(); await b.Q.syncCorpus()
    expect(b.Q.toasts.some(t => t.type === 'error')).toBe(true)
  })
})

/* 语料行内编辑（`PUT /examples/{id}`）—— 2026-09-27 新批，store 侧。
   🔴 与上面那一屏的口径**刻意不同**：`updateCorpusExample` 成败都**不在 store 里播报**，
   而是把结果 `{ok, resp, detail}` **返回**给调用点。理由：编辑成功后屏幕**不会变**（展开区里
   还是刚敲的那几个字），所以成功要的是**行内**一枚「已保存」，不是右上角一句会飘走的话；
   而失败要弹、还得带上后端那句语法错 —— 两件事都只有拿得到上下文的调用点做得对。
   ⚠️ 下面钉的是**返回值的形状**，不是「弹了什么」：`corpus-panel.save` 那三分支（行内 errMsg /
   403 分档 / indexed:false 的重文案）在本 harness 里跑不到（它不加载 app.js、也没有 DOM），
   那部分的判据只有 `test_portal_templates_compile.py` 的模板闸门 + 真机。 */
describe('语料编辑：store 只返回结果，播报归调用点', () => {
  const OK = { status: 'ok', id: 'abc123', warnings: [], source_state: 'ok', indexed: true }

  it('成功 ⇒ ok:true + 响应原样透传，发 PUT 并随后重拉列表（不重拉就还是旧内容）', async () => {
    const { Q, ctl, requests } = makeHarness()
    ctl.json = { '/api/v1/examples/abc123': OK }
    const res = await Q.updateCorpusExample('abc123', { question: '新问题', sql: 'SELECT 2' })
    expect(res.ok).toBe(true)
    expect(res.resp).toEqual(OK)
    expect(requests.find(r => r.method === 'PUT').url).toBe('/api/v1/examples/abc123')
    expect(requests.some(r => r.method === 'GET' && r.url === '/api/v1/examples')).toBe(true)
    expect(Q.toasts).toHaveLength(0)   // 成功不弹（要的是行内那枚「已保存」）
  })

  /* 🔴 「已保存」与「索引写失败」是**两件事**：DB 已是新内容、向量还是旧的（检索是从向量反解
     内容的、不读 DB）⇒ 这是「屏幕对、模型错」，不是保存失败。当失败播报的话，用户会以为白改了、
     再敲一遍，而真相是去点「重建索引」。 */
  it('向量写失败（indexed:false）⇒ 仍然 ok:true，标记与文案原样透传', async () => {
    const { Q, ctl } = makeHarness()
    ctl.json = { '/api/v1/examples/abc123': { ...OK, indexed: false,
      detail: '已保存，但向量索引写入失败（boom）；模型仍在用旧内容，请在语料屏点「重建索引」' } }
    const res = await Q.updateCorpusExample('abc123', { question: 'q', sql: 'SELECT 1' })
    expect(res.ok).toBe(true)
    expect(res.resp.indexed).toBe(false)
    expect(res.resp.detail).toContain('重建索引')
  })

  it('403 ⇒ 说「分析师及以上」（这一屏是 analyst 60，别抄收藏那条的「编辑」）', async () => {
    const { Q, ctl } = makeHarness()
    ctl.fail = true; ctl.status = 403
    const res = await Q.updateCorpusExample('abc123', { question: 'q', sql: 'SELECT 1' })
    expect(res.ok).toBe(false)
    expect(res.detail).toContain('分析师')
    expect(res.detail).not.toContain('编辑')
  })

  it('400 ⇒ 把后端那句话原样透出（语法错要看得见错在哪）', async () => {
    const { Q, ctl } = makeHarness()
    ctl.fail = true; ctl.status = 400
    ctl.json = { '/api/v1/examples/abc123': { detail: 'SQL 语法错误: Expected FROM at 1:8' } }
    const res = await Q.updateCorpusExample('abc123', { question: 'q', sql: 'SELEC' })
    expect(res.ok).toBe(false)
    expect(res.detail).toContain('Expected FROM')
  })

  it('网络异常 ⇒ ok:false 且不抛（调用点才有机会提示）', async () => {
    const { Q, ctl } = makeHarness()
    ctl.throwErr = true
    const res = await Q.updateCorpusExample('abc123', { question: 'q', sql: 'SELECT 1' })
    expect(res.ok).toBe(false)
    expect(res.detail).toContain('网络')
  })
})

/* 读语料的形状护栏 —— 后端把裸数组包成 `{items:[…]}` 时，`Q.corpus` 会变成一个**对象**，
   而 `list()` 的 `|| []` 挡不住真值 ⇒ v-for 去遍历对象属性、界面一片静默的怪列表。
   这里钉的是「非数组一律落到 []」，⛔ 不是「支持两种形状」这个功能。 */
describe('读语料：非数组形状一律落到空列表（防静默假屏）', () => {
  it('裸数组 ⇒ 原样（正常路径不能被我改坏）', async () => {
    const { Q, ctl } = makeHarness()
    ctl.json = { '/api/v1/examples': [{ id: 'a' }, { id: 'b' }] }
    await Q.loadCorpus()
    expect(Q.corpus.map(e => e.id)).toEqual(['a', 'b'])
  })

  it('包成 {items:[…]} ⇒ 取 items（后端真改了形状时整屏不至于空掉）', async () => {
    const { Q, ctl } = makeHarness()
    ctl.json = { '/api/v1/examples': { items: [{ id: 'a' }] } }
    await Q.loadCorpus()
    expect(Q.corpus.map(e => e.id)).toEqual(['a'])
  })

  it('别的形状 ⇒ []，且**不是**那个对象（对象塞进去 v-for 会静默渲染成怪列表）', async () => {
    const { Q, ctl } = makeHarness()
    ctl.json = { '/api/v1/examples': { total: 3, ok: true } }
    await Q.loadCorpus()
    expect(Array.isArray(Q.corpus)).toBe(true)
    expect(Q.corpus).toHaveLength(0)
  })
})

/* 编辑态存 store（照 `Q._editingFav` 的先例），⛔ 不拷进组件 data —— 拷一份 `ex.question`
   就等于又开了一张会不同步的副本（同屏已有一条闸门在防这类 bug）。 */
describe('语料编辑态：三键进 store，取消要清干净', () => {
  it('startEditCorpus 填三键；cancelEditCorpus 三键都清空', () => {
    const { Q } = makeHarness()
    Q.startEditCorpus({ id: 'abc', question: '旧问题', sql: 'SELECT 1' })
    expect([Q._editCorpusId, Q._editCorpusQuestion, Q._editCorpusSql])
      .toEqual(['abc', '旧问题', 'SELECT 1'])
    Q.cancelEditCorpus()
    expect([Q._editCorpusId, Q._editCorpusQuestion, Q._editCorpusSql]).toEqual(['', '', ''])
  })

  it('字段缺失（老条目没有 sql）⇒ 兜成空串，v-model 不会拿到 undefined', () => {
    const { Q } = makeHarness()
    Q.startEditCorpus({ id: 'abc' })
    expect(Q._editCorpusQuestion).toBe('')
    expect(Q._editCorpusSql).toBe('')
  })
})
