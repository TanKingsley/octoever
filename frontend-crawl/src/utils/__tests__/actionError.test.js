import { describe, it, expect } from 'vitest'
import { useActionError } from '../actionError.js'

/* 就地失败条（v0.56）：动作失败落位到触发它的卡片里，替代全局 toast。
   契约很薄但有三个易错点 —— 后端守卫文案要原样透出、没有 message 时才用兜底、
   以及 `.err` **必须是字符串**（见下）。 */
describe('useActionError', () => {
  it('.err 是字符串而非 Ref 对象（v0.56 线上 bug：红框只有 ⚠ 没有文字）', () => {
    const a = useActionError()
    // 模板 `:msg="a.err"` 编译成 `_unref(a).err`，_unref 只拆外层对象：
    // 若返回普通对象，.err 传出去的是 Ref 本体 —— 恒为真 ⇒ 红框必现，
    // 而 toDisplayString(Ref) 求值成 '' ⇒ 只有 ⚠ 无文字。故钉死类型。
    expect(typeof a.err).toBe('string')
    a.set(new Error('炸了'))
    expect(typeof a.err).toBe('string')
    expect(a.err).toBe('炸了')
  })

  it('默认无错：err 为空串（模板 v-if 据此不渲染，零占位）', () => {
    const a = useActionError()
    expect(a.err).toBe('')
  })

  it('set 取后端 error.message 原样展示（守卫文案不加工）', () => {
    const a = useActionError()
    a.set(new Error('越域改写：目标主机不在站点授权域内'), '保存失败')
    expect(a.err).toBe('越域改写：目标主机不在站点授权域内')
  })

  it('异常没有 message 时退回兜底文案', () => {
    const a = useActionError()
    a.set(new Error(''), '导出失败')
    expect(a.err).toBe('导出失败')
    a.set(null, '读取文件失败')
    expect(a.err).toBe('读取文件失败')
    a.set({ message: '   ' }, '导入失败')
    expect(a.err).toBe('导入失败')
  })

  it('set 返回实际展示的文案（便于调用方自行决定要不要再做什么）', () => {
    const a = useActionError()
    expect(a.set(new Error('后端原文'), '兜底')).toBe('后端原文')
    expect(a.set(null, '兜底')).toBe('兜底')
  })

  it('clear 清空（成功路径 / 用户点 ×）', () => {
    const a = useActionError()
    a.set(new Error('炸了'))
    a.clear()
    expect(a.err).toBe('')
  })

  it('每个实例各自独立（详情页四张卡各持一条，互不串台）', () => {
    const a = useActionError()
    const b = useActionError()
    a.set(new Error('版本恢复失败'))
    expect(a.err).toBe('版本恢复失败')
    expect(b.err).toBe('')
  })
})
