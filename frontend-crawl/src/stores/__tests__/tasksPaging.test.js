/* loadTasks 服务端分页 store 单测（G3）：参数拼 query、解包 {items,total}、
   tasksAllTotal 只在无筛选时刷新（保留「全部」基数）。stub app.api，不触网。 */
import { describe, it, expect, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAppStore } from '../app.js'
import { useSourceStore } from '../sources.js'

/* node 测试环境无 localStorage，store 初始化会读角色/主题等 → 给个内存 shim */
const _storage = new Map()
globalThis.localStorage = {
  getItem: k => (_storage.has(k) ? _storage.get(k) : null),
  setItem: (k, v) => _storage.set(k, String(v)),
  removeItem: k => _storage.delete(k),
  clear: () => _storage.clear(),
}

function freshStores() {
  setActivePinia(createPinia())
  const app = useAppStore()
  const store = useSourceStore()
  return { app, store }
}

describe('loadTasks（G3 服务端分页）', () => {
  it('把 page/page_size/source_id/status/time 拼进 query，解包 {items,total}', async () => {
    const { app, store } = freshStores()
    const api = vi.spyOn(app, 'api').mockResolvedValue({
      json: async () => ({ items: [{ id: 9 }, { id: 8 }], total: 5 }),
    })
    await store.loadTasks({ page: 1, pageSize: 10, sourceId: 'cs_a', status: 'error', time: '7d' })
    // 第二参 = 错误提示开关（心跳轮询传 {_silent:true} 防 toast 刷屏）；手动加载恒 false
    expect(api).toHaveBeenCalledWith('/api/v1/crawl/tasks?page=1&page_size=10&source_id=cs_a&status=error&time=7d',
      { _silent: false })
    expect(store.tasks).toEqual([{ id: 9 }, { id: 8 }])
    expect(store.tasksTotal).toBe(5)
  })

  it('无筛选参数时 query 干净（不带问号），并同步 tasksAllTotal', async () => {
    const { app, store } = freshStores()
    const api = vi.spyOn(app, 'api').mockResolvedValue({ json: async () => ({ items: [], total: 0 }) })
    await store.loadTasks({})
    expect(api).toHaveBeenCalledWith('/api/v1/crawl/tasks', { _silent: false })
    expect(store.tasksAllTotal).toBe(0)
  })

  it('silent:true → 透传 {_silent:true}（心跳轮询不弹错）', async () => {
    const { app, store } = freshStores()
    const api = vi.spyOn(app, 'api').mockResolvedValue({ json: async () => ({ items: [], total: 0 }) })
    await store.loadTasks({ silent: true })
    expect(api).toHaveBeenCalledWith('/api/v1/crawl/tasks', { _silent: true })
  })

  it('筛选时不覆盖 tasksAllTotal（保留「全部」基数，header x/全部 用）', async () => {
    const { app, store } = freshStores()
    vi.spyOn(app, 'api')
      .mockResolvedValueOnce({ json: async () => ({ items: [], total: 42 }) })          // 无筛选
      .mockResolvedValueOnce({ json: async () => ({ items: [{ id: 1 }], total: 3 }) })  // 有筛选
    await store.loadTasks({})
    await store.loadTasks({ status: 'error' })
    expect(store.tasksAllTotal).toBe(42)
    expect(store.tasksTotal).toBe(3)
    expect(store.tasks).toEqual([{ id: 1 }])
  })
})
