/* 产出趋势火花线纯几何单测 —— 重点是三态与「全等值不塌到卡片下缘」。
   回归背景（2026-09-10）：旧版只处理 ≥2 点，0/1 点静默返回 ''，UI 退化成占位文案
   「产出趋势」，用户看到「已抓取但趋势图为空」误以为没抓到数据。 */
import { describe, it, expect } from 'vitest'
import { sparkVals, sparkPoints, sparkDot, SPARK_W, SPARK_H } from '../spark.js'

const runs = (...produced) => produced.map((p, i) => ({ id: i + 1, source_id: 'cs_1', produced: p }))

describe('sparkVals', () => {
  it('只取本源、限量、时间正序（旧→新 = 左→右）', () => {
    const all = [
      ...runs(9, 8, 7),                       // store.runs 是 started_at 倒序：9 最新
      { id: 99, source_id: 'cs_2', produced: 100 },
    ]
    expect(sparkVals(all, 'cs_1')).toEqual([7, 8, 9])
    expect(sparkVals(all, 'cs_1', 2)).toEqual([8, 9])   // 取最近 2 次仍是正序
    expect(sparkVals(all, 'cs_2')).toEqual([100])
    expect(sparkVals(all, 'cs_none')).toEqual([])
    expect(sparkVals(null, 'cs_1')).toEqual([])
  })

  it('produced 缺失/非数字 → 0（不产生 NaN 点）', () => {
    expect(sparkVals([{ source_id: 'cs_1' }, { source_id: 'cs_1', produced: null },
                      { source_id: 'cs_1', produced: 'x' }], 'cs_1')).toEqual([0, 0, 0])
  })
})

describe('sparkPoints', () => {
  it('0/1 点 → 空串（单点 polyline 渲染不出东西，调用方改画圆点）', () => {
    expect(sparkPoints([])).toBe('')
    expect(sparkPoints([5])).toBe('')
  })

  it('两点直线：左=x 最小、右=x 最大，y 按 min/max 铺满', () => {
    const pts = sparkPoints([0, 10], SPARK_W, SPARK_H).split(' ')
    expect(pts).toEqual(['3.0,23.0', '89.0,3.0'])
  })

  it('多点按等距 x 分布，端点贴 pad', () => {
    const xs = sparkPoints([1, 2, 3], SPARK_W, SPARK_H).split(' ').map(p => Number(p.split(',')[0]))
    expect(xs).toEqual([3, 46, 89])
  })

  it('全等值 → 落中线（旧版落底边 y=23，贴着卡片下缘易被当成没有线）', () => {
    const ys = sparkPoints([0, 0, 0], SPARK_W, SPARK_H).split(' ').map(p => Number(p.split(',')[1]))
    expect(ys).toEqual([13, 13, 13])
  })

  it('非数字项被剔除，不产生 NaN 坐标', () => {
    const out = sparkPoints([1, NaN, 3, undefined])
    expect(out).not.toContain('NaN')
    expect(out.split(' ')).toHaveLength(2)
  })
})

describe('sparkDot', () => {
  it('恰好 1 点 → 居中圆点；其余 → null', () => {
    expect(sparkDot([7])).toEqual({ x: 46, y: 13 })
    expect(sparkDot([])).toBeNull()
    expect(sparkDot([1, 2])).toBeNull()
  })

  it('归一化后判断（非数字项不算点）', () => {
    expect(sparkDot([NaN])).toBeNull()
  })
})
