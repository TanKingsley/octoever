/* 主前端（CDN 无构建，src/octoever/static/js 直接运行）关键交互冒烟 ——
   复用 frontend-crawl 的 vitest 环境跑 main 前端的纯交互逻辑：
   store 是浏览器全局脚本（window.X 挂载），用 node:vm 注入 Vue/document/
   localStorage/fetch/confirm 桩后按依赖序加载；HTML 反闪结构用 fs 直读断言。

   覆盖 P2 ④-2 两项前端修复的回归：
   - toast() 恢复真实实现：push → 自动消失，空文本不弹（④-2a）
   - 暗色闪白：全部页面 head 必须有 data-theme 反闪脚本，且先于样式表（④-2a）
   另覆盖关键 store 交互：主题切换持久化、参数模板保存/应用、清历史 confirm 闸。 */
import { readFileSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import vm from 'node:vm'
import { describe, it, expect } from 'vitest'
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

/* fetch 桩：记录每次调用的 method/url 供断言（如 clearHistory 是否真的发 DELETE）。 */
function makeFetch(requests) {
  return async (url, opts = {}) => {
    requests.push({ method: opts.method || 'GET', url })
    return {
      ok: true, status: 200,
      headers: { get: () => null },
      json: async () => ({}),
      text: async () => '',
      blob: async () => ({ size: 0 }),
    }
  }
}

/* 按浏览器加载顺序执行四个 store（共享同一 sandbox / window）。
   theme 可预设 localStorage，模拟暗色用户刷新首屏。 */
function makeHarness({ theme, confirm } = {}) {
  const localStorage = makeLocalStorage()
  if (theme) localStorage.setItem('nl2sql-theme', theme)
  const document = makeDocument()
  const requests = []
  const fetch = makeFetch(requests)
  const window = { location: { pathname: '/login', href: '' }, fetch }
  const sandbox = {
    Vue, window, document, localStorage, fetch,
    confirm: typeof confirm === 'function' ? confirm : () => true,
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
  return { Q: sandbox.window.QueryStore, App: sandbox.window.AppStore, I18n: sandbox.I18n, document, localStorage, requests }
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

  it('清空历史：confirm=true 删未收藏、保留收藏并提示', async () => {
    const { Q, requests } = makeHarness({ confirm: () => true })
    Q.history = [{ id: 1, favorite: true }, { id: 2, favorite: false }]
    await Q.clearHistory()
    expect(Q.history).toHaveLength(1)
    expect(Q.history[0].favorite).toBe(true)
    expect(Q.toasts.some(t => t.text.includes('收藏保留'))).toBe(true)
    // 只对未收藏的 id=2 发过 DELETE
    expect(requests.filter(r => r.method === 'DELETE').map(r => r.url)).toEqual(['/api/v1/history/2'])
  })

  it('清空历史：confirm=false 是 no-op（不发起删除）', async () => {
    const { Q, requests } = makeHarness({ confirm: () => false })
    Q.history = [{ id: 1, favorite: true }, { id: 2, favorite: false }]
    await Q.clearHistory()
    expect(Q.history).toHaveLength(2)
    expect(requests).toHaveLength(0)
  })
})
