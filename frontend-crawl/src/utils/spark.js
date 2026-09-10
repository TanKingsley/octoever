/* 采集源卡片「产出趋势」迷你火花线的纯几何 —— 无 DOM / store 依赖，便于单测。
   坐标约定：viewBox 92×26（与 .src-tile-spark 的 CSS 尺寸 1:1，故圆点无畸变）。

   三态（旧版只有「≥2 点」一态，其余静默空成占位文案，被误读成「已抓却没产出」）：
   - 0 点 → 调用方显示占位文案；
   - 1 点 → 单点连不成折线 → sparkPoints 返回 ''，调用方改画 sparkDot 圆点；
   - ≥2 点 → 折线；全等值 range=0 时落**中线**（旧版落底边，贴着卡片下缘易被当成没有线）。 */

export const SPARK_W = 92
export const SPARK_H = 26

/** 本源最近 limit 次运行的 produced 序列，**时间正序**（旧→新 = 折线左→右）。 */
export function sparkVals(runs, sourceId, limit = 12) {
  return (runs || [])
    .filter(r => r.source_id === sourceId)
    .slice(0, limit)
    .map(r => Number(r.produced) || 0)
    .reverse()
}

/** 折线点串 "x,y x,y …"；<2 点返回 ''（polyline 单点渲染不出任何东西）。 */
export function sparkPoints(vals, w = SPARK_W, h = SPARK_H) {
  const s = (vals || []).filter(v => typeof v === 'number' && !isNaN(v))
  if (s.length < 2) return ''
  const min = Math.min(...s)
  const max = Math.max(...s)
  const range = max - min
  const pad = 3
  const yOf = v => (range ? h - pad - ((v - min) / range) * (h - pad * 2) : h / 2)
  return s
    .map((v, i) => {
      const x = pad + (i * (w - pad * 2)) / (s.length - 1)
      return `${x.toFixed(1)},${yOf(v).toFixed(1)}`
    })
    .join(' ')
}

/** 单点圆点坐标（恰好 1 点时才有效，否则 null）；居中 = 中线。 */
export function sparkDot(vals, w = SPARK_W, h = SPARK_H) {
  const s = (vals || []).filter(v => typeof v === 'number' && !isNaN(v))
  return s.length === 1 ? { x: w / 2, y: h / 2 } : null
}
