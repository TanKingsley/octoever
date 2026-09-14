/* 自动检查未过的 toast 文案 —— 后端改「一次报全」后（2026-09-14）reject_reason 可能是长摘要，
   多项时只列项名。判据来自后端 last_check.items，前端不做二次判定。 */
import { describe, it, expect } from 'vitest'
import { rejectToastMsg } from '../rejectMsg.js'

const item = (name, ok) => ({ name, ok, detail: 'd' })

describe('rejectToastMsg', () => {
  it('单项未通过 → 完整原因（最常见情形，一句话说得完）', () => {
    const j = { reject_reason: 'robots.txt 禁止抓取: https://x/a', last_check: { items: [item('robots.txt', false)] } }
    expect(rejectToastMsg(j)).toBe('自动检查未通过：robots.txt 禁止抓取: https://x/a')
  })

  it('多项未通过 → 只列项名 + 指向卡片（避免长摘要糊成一大块）', () => {
    const j = {
      reject_reason: '共 3 项未通过：robots.txt —— …；种子可达性 —— …；选择器命中 —— …',
      last_check: { items: [item('结构校验', true), item('配置自检', true), item('robots.txt', false),
                            item('种子可达性', false), item('选择器命中', false)] },
    }
    expect(rejectToastMsg(j)).toBe('自动检查未通过（3 项：robots.txt、种子可达性、选择器命中）—— 详细原因见该源卡片')
  })

  it('前缀可换（保存敏感字段那条走同一份逻辑，别各写一份）', () => {
    const j = { reject_reason: 'r', last_check: { items: [item('配置自检', false), item('robots.txt', false)] } }
    expect(rejectToastMsg(j, '已保存：自动检查未通过'))
      .toBe('已保存：自动检查未通过（2 项：配置自检、robots.txt）—— 详细原因见该源卡片')
  })

  it('缺字段不炸（老响应 / 未跑检查）→ 退回裸原因', () => {
    expect(rejectToastMsg({})).toBe('自动检查未通过：')
    expect(rejectToastMsg({ reject_reason: 'x' })).toBe('自动检查未通过：x')
    expect(rejectToastMsg(null)).toBe('自动检查未通过：')
    expect(rejectToastMsg({ last_check: { items: null } })).toBe('自动检查未通过：')
  })
})
