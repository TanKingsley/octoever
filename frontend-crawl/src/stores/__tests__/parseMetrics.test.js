/* parseMetrics 纯函数单测 —— 现有指标（成功率/解析失败/去重/产出/新鲜度）
   + P1 可观测性新增（#5：runs / run_duration / run_hit_rate）。node 环境，无需 mount 组件。 */
import { describe, it, expect } from 'vitest'
import { parseMetrics } from '../sources.js'

describe('parseMetrics', () => {
  it('空文本 → 空聚合', () => {
    expect(parseMetrics('')).toEqual({})
    expect(parseMetrics('非 crawl_ 开头的行')).toEqual({})
  })

  it('聚合抓取结果分桶并按 source_id 归组', () => {
    const text = [
      'crawl_fetches_total{tenant_id="default",source_id="cs_1",outcome="ok"} 42',
      'crawl_fetches_total{tenant_id="default",source_id="cs_1",outcome="http_4xx"} 3',
      'crawl_fetches_total{tenant_id="default",source_id="cs_1",outcome="http_5xx"} 2',
      'crawl_fetches_total{tenant_id="default",source_id="cs_1",outcome="error"} 1',
      'crawl_fetches_total{tenant_id="default",source_id="cs_2",outcome="ok"} 10',
    ].join('\n')
    const agg = parseMetrics(text)
    expect(agg.cs_1).toMatchObject({ ok: 42, e4xx: 3, e5xx: 2, err: 1 })
    expect(agg.cs_1.rate).toBe(88) // 42 / 48
    expect(agg.cs_2.rate).toBe(100)
  })

  it('解析失败/去重/产出/最近成功时间', () => {
    const text = [
      'crawl_parse_fail_total{tenant_id="default",source_id="cs_1",stage="detail"} 2',
      'crawl_dedup_skipped_total{tenant_id="default",source_id="cs_1",kind="content"} 5',
      'crawl_dedup_skipped_total{tenant_id="default",source_id="cs_1",kind="url"} 3',
      'crawl_items_produced_total{tenant_id="default",source_id="cs_1"} 30',
      'crawl_last_success_unixtime_seconds{tenant_id="default",source_id="cs_1"} 9999999999',
    ].join('\n')
    const agg = parseMetrics(text)
    expect(agg.cs_1).toMatchObject({ parse_fail: 2, dedup: 8, items: 30, last_success: 9999999999 })
  })

  it('#5 新指标：runs 各状态求和 / 时长均值 / 命中率快照', () => {
    const text = [
      'crawl_runs_total{tenant_id="default",source_id="cs_1",status="success"} 5',
      'crawl_runs_total{tenant_id="default",source_id="cs_1",status="error"} 2',
      'crawl_runs_total{tenant_id="default",source_id="cs_1",status="cancelled"} 1',
      'crawl_run_duration_seconds_count{tenant_id="default",source_id="cs_1"} 8',
      'crawl_run_duration_seconds_sum{tenant_id="default",source_id="cs_1"} 40.0',
      'crawl_run_duration_seconds_bucket{tenant_id="default",source_id="cs_1",le="0.1"} 0',
      'crawl_run_hit_rate{tenant_id="default",source_id="cs_1"} 87.5',
    ].join('\n')
    const agg = parseMetrics(text)
    expect(agg.cs_1.runs).toBe(8) // 5+2+1
    expect(agg.cs_1.run_duration_count).toBe(8)
    expect(agg.cs_1.avg_run_duration).toBe(5) // 40/8
    expect(agg.cs_1.run_hit_rate).toBe(87.5)
  })

  it('#5 无 source_id 的指标（running_sources / queue_depth）→ 跳过不报错', () => {
    const text = [
      'crawl_running_sources{tenant_id="default"} 3',
      'crawl_queue_depth{tenant_id="default"} 1',
      'crawl_runs_total{tenant_id="default",source_id="cs_1",status="success"} 1',
    ].join('\n')
    const agg = parseMetrics(text)
    expect(Object.keys(agg)).toEqual(['cs_1'])
    expect(agg.cs_1.runs).toBe(1)
  })

  it('未知/不匹配的 crawl_ 前缀行被忽略', () => {
    const text = [
      'crawl_fetches_total{tenant_id="default",source_id="cs_1",outcome="ok"} 42',
      'crawl_some_future_metric{tenant_id="default",source_id="cs_1"} 1',
      'crawl_created_时间戳{tenant_id="default",source_id="cs_1"} 123',
    ].join('\n')
    const agg = parseMetrics(text)
    expect(agg.cs_1.ok).toBe(42)
    expect(agg.cs_1.runs).toBe(0)
  })

  it('错误行格式被忽略（缺 source_id / 非数字）', () => {
    const text = [
      'crawl_fetches_total{tenant_id="default",outcome="ok"} 5', // 无 source_id
      'crawl_fetches_total{tenant_id="default",source_id="cs_1",outcome="ok"} abc', // 非数字
      'crawl_fetches_total{tenant_id="default",source_id="cs_1",outcome="ok"} 7',
    ].join('\n')
    const agg = parseMetrics(text)
    expect(agg.cs_1.ok).toBe(7)
    expect(agg.cs_2).toBeUndefined()
  })
})
