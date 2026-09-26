import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { setActivePinia, createPinia } from 'pinia'
import { useAppStore } from '../app.js'

/* 提示队列：失败 8s / 部分成功 8s / 同文案合并 / 上限优先挤非 error。
   这套语义与采集前端 `frontend-crawl/src/stores/app.js` **逐字同口径**（用户在那边拍过两次板）。
   这些是「提示会不会被用户读到」的契约 ⇒ 别再退回「一律 3s + shift()」的旧写法：
   `shift()` 删的是队首，前一条常驻时会把后一条的计时删错对象（见 app.js 顶部注释）。 */
describe('提示队列 stores/app.js', () => {
  let app
  beforeEach(() => {
    vi.useFakeTimers()
    setActivePinia(createPinia())
    app = useAppStore()
  })
  afterEach(() => { vi.useRealTimers() })

  const msgs = () => app.toasts.map(x => x.msg)

  it('error 8s 自走（第 7999ms 仍在，过 8s 才没）', () => {
    app.t('保存失败', 'error')
    vi.advanceTimersByTime(7999)
    expect(msgs()).toEqual(['保存失败'])
    vi.advanceTimersByTime(2)
    expect(msgs()).toEqual([])
  })

  it('error 消失前可手动关（8s 不是唯一出路）', () => {
    app.t('保存失败', 'error')
    app.closeToast(app.toasts[0].id)
    expect(msgs()).toEqual([])
  })

  it('warning 8s 自走（第 7999ms 仍在，过 8s 才没）', () => {
    app.t('已导入 3 条，1 条失败', 'warning')
    vi.advanceTimersByTime(7999)
    expect(app.toasts.length).toBe(1)
    vi.advanceTimersByTime(2)
    expect(app.toasts.length).toBe(0)
  })

  it('success 默认 3s', () => {
    app.t('已保存')
    expect(app.toasts[0].ty).toBe('success')
    vi.advanceTimersByTime(3001)
    expect(app.toasts.length).toBe(0)
  })

  it('同级别 + 同文案合并计数，不新增条目', () => {
    app.t('连接超时', 'error')
    app.t('连接超时', 'error')
    app.t('连接超时', 'error')
    expect(app.toasts.length).toBe(1)
    expect(app.toasts[0].n).toBe(3)
  })

  it('同文案但级别不同 → 各算一条（error 与 warning 语义不同，不该并）', () => {
    app.t('同一句话', 'error')
    app.t('同一句话', 'warning')
    expect(app.toasts.length).toBe(2)
    expect(app.toasts.map(x => x.n)).toEqual([1, 1])
  })

  it('warning 被合并后重新计时（不是沿用第一次的倒计时）', () => {
    app.t('部分失败', 'warning')
    vi.advanceTimersByTime(7000)
    app.t('部分失败', 'warning')
    vi.advanceTimersByTime(7000)
    expect(app.toasts.length).toBe(1)     // 距第二次才 7s < 8s
    vi.advanceTimersByTime(1500)
    expect(app.toasts.length).toBe(0)
  })

  it('超上限时先挤掉非 error，失败条目不会被新来的挤走', () => {
    app.t('w1', 'warning')
    app.t('e1', 'error'); app.t('e2', 'error'); app.t('e3', 'error')
    expect(app.toasts.length).toBe(4)
    app.t('e4', 'error')                   // 第 5 条 → 牺牲 warning，不牺牲更早的 error
    expect(msgs()).toEqual(['e1', 'e2', 'e3', 'e4'])
  })

  it('非 error 在**队中**也要先被挤掉（不只是队首那个）', () => {
    /* 🔴 上一条用例里 warning 恰好在队首 ⇒「优先挤非 error」与「一律 FIFO」**结果相同**，
       那条变异是空操作、证明不了这条语义。这条把 warning 埋在中间，两种实现才分得开：
       期望挤 w1；FIFO 会挤 e1。 */
    app.t('e1', 'error'); app.t('e2', 'error'); app.t('w1', 'warning'); app.t('e3', 'error')
    expect(msgs()).toEqual(['e1', 'e2', 'w1', 'e3'])
    app.t('e4', 'error')
    expect(msgs()).toEqual(['e1', 'e2', 'e3', 'e4'])
  })

  it('全是 error 超上限 → 才 FIFO 丢最老的', () => {
    for (const m of ['e1', 'e2', 'e3', 'e4', 'e5']) app.t(m, 'error')
    expect(msgs()).toEqual(['e2', 'e3', 'e4', 'e5'])
  })

  it('closeToast 按 id 关，且只关那一条（不是 shift 队首）', () => {
    app.t('a', 'error'); app.t('b', 'error')
    app.closeToast(app.toasts[0].id)
    expect(msgs()).toEqual(['b'])
    app.closeToast('不存在的 id')            // 未知 id 静默，不抛
    expect(msgs()).toEqual(['b'])
  })

  it('clearToasts 清空后，先前排的计时不会把已清的条目「复活」', () => {
    app.t('a', 'error'); app.t('b', 'warning')
    app.clearToasts()
    expect(app.toasts.length).toBe(0)
    vi.advanceTimersByTime(60000)
    expect(app.toasts.length).toBe(0)
  })

  it('空 / 空白文案不入队（免得弹一个没有内容的空气泡）', () => {
    app.t('', 'error'); app.t(null, 'error'); app.t('   ', 'error'); app.t(undefined, 'error')
    expect(app.toasts.length).toBe(0)
  })

  it('文案两端空白被裁掉（合并判据用裁剪后的值）', () => {
    app.t(' 连接超时 ', 'error')
    app.t('连接超时', 'error')
    expect(app.toasts.length).toBe(1)
    expect(app.toasts[0].msg).toBe('连接超时')
    expect(app.toasts[0].n).toBe(2)
  })
})
