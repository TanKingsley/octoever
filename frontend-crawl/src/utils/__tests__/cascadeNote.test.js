/* cascadeNote —— 入口链接改/删级联到采集源后的行内说明文案（2026-09-11）。
   重点覆盖「无级联对象不渲染」与「>3 个折叠」，以及脏入参不炸（旧后端无 cascaded_sources 键）。 */
import { describe, it, expect } from 'vitest'
import { cascadeNoteText, cascadeSourcesLabel } from '../cascadeNote.js'

describe('cascadeSourcesLabel', () => {
  it('单个 / 多个源名各自带书名号', () => {
    expect(cascadeSourcesLabel(['源甲'])).toBe('采集源「源甲」')
    expect(cascadeSourcesLabel(['源甲', '源乙'])).toBe('采集源「源甲」「源乙」')
  })

  it('>3 个折叠为「前三个」等 N 个（N 是总数，不是剩余数）', () => {
    expect(cascadeSourcesLabel(['a', 'b', 'c', 'd'])).toBe('采集源「a」「b」「c」等 4 个')
    expect(cascadeSourcesLabel(['a', 'b', 'c', 'd', 'e', 'f'])).toBe('采集源「a」「b」「c」等 6 个')
  })

  it('重名去重（同一源多个种子命中同一条入口链接）', () => {
    expect(cascadeSourcesLabel(['源甲', '源甲'])).toBe('采集源「源甲」')
  })

  it('空 / 非数组 / 脏项 → 空串（调用方据此不渲染）', () => {
    expect(cascadeSourcesLabel([])).toBe('')
    expect(cascadeSourcesLabel(undefined)).toBe('')
    expect(cascadeSourcesLabel(null)).toBe('')
    expect(cascadeSourcesLabel('源甲')).toBe('')
    expect(cascadeSourcesLabel(['  ', null, 3, '源甲'])).toBe('采集源「源甲」')
  })
})

describe('cascadeNoteText', () => {
  it('改写 / 摘除 两种动作文案分明', () => {
    expect(cascadeNoteText(['源甲'], 'rewrite')).toBe('已将采集源「源甲」的种子同步为新 URL')
    expect(cascadeNoteText(['源甲', '源乙'], 'remove')).toBe('已从采集源「源甲」「源乙」的种子中移除该 URL')
  })

  it('verb 缺省当作改写（不抛）', () => {
    expect(cascadeNoteText(['源甲'])).toContain('同步为新 URL')
  })

  it('无级联对象 → 空串（无人引用该入口链接时不该冒出一句空话）', () => {
    expect(cascadeNoteText([], 'rewrite')).toBe('')
    expect(cascadeNoteText(undefined, 'remove')).toBe('')
  })
})
