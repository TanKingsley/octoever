/* confirm 确认框 store 单测（G4：替换原生 confirm()）。
   ask() 返回 Promise<boolean>：ok()→true 并关闭，cancel()→false 并关闭；
   未决期间再次 ask() 先结掉旧 Promise（不悬挂）。node 环境，无需 mount 组件。 */
import { describe, it, expect } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useConfirmStore } from '../confirm.js'

function freshStore() {
  setActivePinia(createPinia())
  return useConfirmStore()
}

describe('confirm store', () => {
  it('ask 返回未决 Promise，ok() 置 visible=false 并 resolve true', async () => {
    const c = freshStore()
    const p = c.ask({ title: '删除', message: '确定删除？', danger: true, confirmText: '删除' })
    expect(c.visible).toBe(true)
    expect(c.opts).toMatchObject({ title: '删除', message: '确定删除？', danger: true, confirmText: '删除' })
    c.ok()
    expect(c.visible).toBe(false)
    await expect(p).resolves.toBe(true)
  })

  it('cancel() resolve false 并关闭（取消/遮罩/Esc 同一出口）', async () => {
    const c = freshStore()
    const p = c.ask({ message: 'x' })
    c.cancel()
    expect(c.visible).toBe(false)
    await expect(p).resolves.toBe(false)
  })

  it('默认配置：非 danger、确认文案「确认」', async () => {
    const c = freshStore()
    c.ask()
    expect(c.opts).toMatchObject({ title: '请确认', confirmText: '确认', danger: false })
  })

  it('未决期间再次 ask：旧 Promise 以 false 结掉，不悬挂', async () => {
    const c = freshStore()
    const first = c.ask({ message: '1' })
    const second = c.ask({ message: '2' })
    expect(c.opts.message).toBe('2')
    await expect(first).resolves.toBe(false)  // 旧确认被安全取消
    c.ok()
    await expect(second).resolves.toBe(true)
  })
})
