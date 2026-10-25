/* syncUrls 写链 —— v0.88 入口链接级渲染覆盖（fetch_override）必须真的进 PUT/POST body。
   🔴 关键判据：`render:''` 是**显式关闭**，⛔ 不能被剔空成 {}（那会变成「清除 → 继承站点」）；
      非白名单键（timeout/proxy）必须被丢掉（与后端 `_normalize_url_fetch` 同口径）。
   台账 Step2（DataSourceFormModal）与采集源详情抽屉共用这条写链 ⇒ 这里钉住的是两屏的保存契约。 */
import { describe, it, expect, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAppStore } from '../app.js'
import { useDataSourceStore } from '../dataSources.js'

/* node 测试环境无 localStorage，app store 初始化会读角色/主题等 → 内存 shim */
const _storage = new Map()
globalThis.localStorage = {
  getItem: k => (_storage.has(k) ? _storage.get(k) : null),
  setItem: (k, v) => _storage.set(k, String(v)),
  removeItem: k => _storage.delete(k),
  clear: () => _storage.clear(),
}

function fresh() {
  setActivePinia(createPinia())
  const app = useAppStore()
  const store = useDataSourceStore()
  const api = vi.spyOn(app, 'api').mockResolvedValue({ ok: true, json: async () => [] })
  return { app, store, api }
}

/* 只取入口链接写请求（PUT /urls/{id} 或 POST /urls），排除末尾的列表刷新 */
const urlWrites = api => api.mock.calls.filter(([u]) => /\/data-sources\/[^/]+\/urls(\/|$)/.test(u))

const base = (over = {}) => ({
  key: 'lk_1', id: 'u1', url: 'https://a.gov.cn/x', url_desc: '', url_type: 'list',
  enabled: true, template_id: '', remark: '', col_type: '', parse_override: {},
  fetch_override: {}, _err: '', ...over,
})
const oldRow = (over = {}) => ({
  id: 'u1', url: 'https://a.gov.cn/x', url_desc: '', url_type: 'list',
  enabled: true, template_id: '', remark: '', col_type: '',
  parse_override: {}, fetch_override: {}, ...over,
})

describe('syncUrls · fetch_override', () => {
  it('render:""（显式关闭）原样进 body，⛔ 不被剔空', async () => {
    const { store, api } = fresh()
    await store.syncUrls('ds_1', [base({ fetch_override: { render: '' } })],
                         [oldRow({ fetch_override: { render: 'playwright', render_scope: 'all' } })])
    const puts = urlWrites(api)
    expect(puts.length).toBe(1)
    expect(puts[0][1].method).toBe('PUT')
    expect(puts[0][1].body.fetch_override).toEqual({ render: '' })
  })

  it('非白名单键被丢弃（timeout / proxy 不进 body）', async () => {
    const { store, api } = fresh()
    await store.syncUrls('ds_1', [base({
      fetch_override: { render: 'playwright', render_scope: 'list_only', timeout: 9, proxy: 'http://x' },
    })], [oldRow()])
    expect(urlWrites(api)[0][1].body.fetch_override).toEqual({ render: 'playwright', render_scope: 'list_only' })
  })

  it('切回「继承站点默认」⇒ body 空对象（后端 update 弹键 = 清除）', async () => {
    const { store, api } = fresh()
    await store.syncUrls('ds_1', [base()], [oldRow({ fetch_override: { render: 'playwright' } })])
    expect(urlWrites(api)[0][1].body.fetch_override).toEqual({})
  })

  it('渲染覆盖未变且其它字段也未变 ⇒ 不发写请求（diff 不误触发）', async () => {
    const { store, api } = fresh()
    await store.syncUrls('ds_1', [base({ fetch_override: { render: '' } })],
                         [oldRow({ fetch_override: { render: '' } })])
    expect(urlWrites(api).length).toBe(0)
  })

  it('新增行同样带上 fetch_override（POST /urls）', async () => {
    const { store, api } = fresh()
    await store.syncUrls('ds_1', [base({ id: '', fetch_override: { render: 'playwright', render_scope: 'all' } })], [])
    const posts = urlWrites(api)
    expect(posts.length).toBe(1)
    expect(posts[0][1].method).toBe('POST')
    expect(posts[0][1].body.fetch_override).toEqual({ render: 'playwright', render_scope: 'all' })
  })
})
