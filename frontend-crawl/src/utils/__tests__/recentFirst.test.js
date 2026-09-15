/* recentFirst —— 「最近操作在前」的排序键与比较器（站点档案 + 采集源列表共用）。
   重点：两种时间格式混排判对先后（同一天的空格格式不能被判成更旧）、空值沉底、
   相等不抖动（靠 sort 稳定性保原序）、latestOf 与排序键同口径。 */
import { describe, it, expect } from 'vitest'
import { updatedKey, latestOf, byUpdatedDesc } from '../recentFirst.js'

const ids = arr => arr.map(x => x.id)

describe('updatedKey', () => {
  it('对象与裸字符串都收，空格格式归一成 T（与后端 _now_iso 同形）', () => {
    expect(updatedKey({ updated_at: '2026-09-15T14:30:00' })).toBe('2026-09-15T14:30:00')
    expect(updatedKey('2026-09-15 14:30:00')).toBe('2026-09-15T14:30:00')
  })

  it('缺失 / 空串 / null / undefined 一律回落 ""（不是 "undefined" 这种脏值）', () => {
    expect(updatedKey({})).toBe('')
    expect(updatedKey({ updated_at: '' })).toBe('')
    expect(updatedKey({ updated_at: null })).toBe('')
    expect(updatedKey(undefined)).toBe('')
    expect(updatedKey({ updated_at: '   ' })).toBe('')
  })
})

describe('byUpdatedDesc', () => {
  it('新的在前', () => {
    const a = { id: 'old', updated_at: '2026-09-14T09:00:00' }
    const b = { id: 'new', updated_at: '2026-09-15T09:00:00' }
    expect(ids([a, b].sort(byUpdatedDesc))).toEqual(['new', 'old'])
    expect(ids([b, a].sort(byUpdatedDesc))).toEqual(['new', 'old'])
  })

  it('同一天的空格格式与 T 格式混排时按真实时刻判（归一化的意义所在）', () => {
    // 直接串比大小会把 '2026-09-15 10:00:00' 判成早于 '2026-09-15T09:00:00'（空格 < T）
    const spaced = { id: 'spaced', updated_at: '2026-09-15 10:00:00' }
    const t = { id: 't', updated_at: '2026-09-15T09:00:00' }
    expect(ids([t, spaced].sort(byUpdatedDesc))).toEqual(['spaced', 't'])
  })

  it('空值沉底（无时间戳的不该挤掉有时间戳的）', () => {
    const none = { id: 'none' }
    const some = { id: 'some', updated_at: '2026-01-01T00:00:00' }
    expect(ids([none, some].sort(byUpdatedDesc))).toEqual(['some', 'none'])
    expect(ids([some, none].sort(byUpdatedDesc))).toEqual(['some', 'none'])
  })

  it('相等返回 0 → 靠 sort 稳定性保持原相对顺序（= 采集源的后端插入序）', () => {
    const t = '2026-09-15T09:00:00'
    const arr = [{ id: 'a', updated_at: t }, { id: 'b', updated_at: t }, { id: 'c', updated_at: t }]
    expect(ids(arr.sort(byUpdatedDesc))).toEqual(['a', 'b', 'c'])
  })
})

describe('latestOf', () => {
  it('取最大键；空数组 → ""', () => {
    expect(latestOf([
      { updated_at: '2026-09-14T09:00:00' },
      { updated_at: '2026-09-15T09:00:00' },
      { updated_at: '2026-09-13T09:00:00' },
    ])).toBe('2026-09-15T09:00:00')
    expect(latestOf([])).toBe('')
    expect(latestOf(null)).toBe('')
  })

  it('空值不参与（不会因为一项缺时间戳就把整体判成 ""）', () => {
    expect(latestOf([{ id: 'x' }, { updated_at: '2026-09-15T09:00:00' }])).toBe('2026-09-15T09:00:00')
  })

  it('与 byUpdatedDesc 同口径：聚合值大的那个文件夹排在前面', () => {
    const folderA = [{ id: 'a1', updated_at: '2026-09-14T09:00:00' }]
    const folderB = [{ id: 'b1', updated_at: '2026-09-15 09:00:00' }]   // 空格格式也要判得对
    const folders = [
      { key: 'A', latest: latestOf(folderA) },
      { key: 'B', latest: latestOf(folderB) },
    ]
    folders.sort((x, y) => byUpdatedDesc(x.latest, y.latest))
    expect(folders.map(f => f.key)).toEqual(['B', 'A'])
  })
})
