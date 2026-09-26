// echarts 的**惰性加载器** —— 三处用图表的屏共用这一份。
//
// 起因：`TasksView`（任务详情的「性能」页签）/ `SettingsSchedule`（设置→调度→资源监控）/
// `SettingsReview`（设置→审核→审核统计）原先各写一行 `import * as echarts from 'echarts'`。
// 静态 import 会把 echarts 钉进入口 chunk —— 实测它占整包 1.82MB 里的 **1.00MB**
// （gzip 336KB，占 gzip 总量的 **59%**），而这三处全是二级屏：首屏（默认 tab = tasks 列表）
// 为一份多数会话根本用不到的东西白付下载与解析成本。
// 改成动态 import ⇒ Rollup 自动切成独立 chunk，只有真打开那几屏才拉。
//
// 🔴 导出的是**缓存住的同一个 promise**：三处并发调用只发一次请求。
//    （打包器一般也会去重 preload，但显式缓存不依赖打包器行为。）
// ⚠️ **失败时把缓存清掉**（否则一次瞬时失败会被永久记住，那几屏到刷新前再也出不了图）。
//    调用方仍需自己 catch —— 这个 promise 是会 reject 的，而图表是装饰性的，
//    拉不到就静默不出图，别把 unhandled rejection 抛到 window 上。
let _pending = null

export function loadEcharts() {
  if (!_pending) {
    _pending = import('echarts').catch((e) => { _pending = null; throw e })
  }
  return _pending
}
