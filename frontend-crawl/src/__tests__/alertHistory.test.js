import { describe, it, expect } from 'vitest'
import { alertHistoryCsv, csvFilename, resendPath, histStatusText } from '../utils/alertHistory.js'

/* 历史屏（爬虫副本）里那三个纯函数。都是「写错了不报错、只是结果不对」的类型：
   BOM 丢了 → Excel 打开中文全乱码；转义漏了 → 多一个分隔符、整行错位；
   resend 路径拼错 → 404 被 catch 折成一句「推送失败」。 */
describe('utils/alertHistory.js', () => {
  const one = [{
    triggered_at: '2026-08-29 09:34:16', rule_name: '采集源漂移告警', channel: 'webhook',
    status: 'failed', message: '连续 2 次低于 50%',
  }]

  it('CSV 开头必须有 BOM 且表头固定', () => {
    const csv = alertHistoryCsv(one)
    expect(csv.startsWith('﻿')).toBe(true)
    // 表头行**不套引号**（照抄原实现）—— 数据行才逐字段套。
    expect(csv.split('\n')[0].slice(1)).toBe('触发时间,规则,渠道,状态,内容')
  })

  it('字段内的双引号按 RFC 4180 写成两个', () => {
    const csv = alertHistoryCsv([{ triggered_at: '2026-01-01 00:00:00', message: '含"引号"的内容' }])
    expect(csv).toContain('"含""引号""的内容"')
  })

  it('字段里的逗号不会撑破列（整体套引号）', () => {
    const csv = alertHistoryCsv([{ triggered_at: '2026-01-01 00:00:00', message: 'a,b,c' }])
    const line = csv.split('\n')[1]
    // 5 列 → 去掉首尾引号后按 `","` 切成 5 段（逗号还在最后一段里，没被当分隔符）
    expect(line.split('","')).toHaveLength(5)
    expect(line.endsWith('"a,b,c"')).toBe(true)
  })

  it('时间取到分钟（slice 0,16），缺失字段落空串而不是 undefined', () => {
    const csv = alertHistoryCsv([{ triggered_at: '', created_at: '2026-03-04 05:06:07', status: 'success' }])
    expect(csv).toContain('"2026-03-04 05:06"')
    expect(csv).not.toContain('undefined')
  })

  it('空列表只出表头，不炸', () => {
    expect(alertHistoryCsv([]).split('\n')).toHaveLength(1)
    expect(alertHistoryCsv(null).split('\n')).toHaveLength(1)
  })

  it('resend 路径对 id 做编码（十六进制 id 逐字不变）', () => {
    expect(resendPath('ebd931eb2062')).toBe('/api/v1/alerts/history/ebd931eb2062/resend')
    expect(resendPath('a/b')).toBe('/api/v1/alerts/history/a%2Fb/resend')
  })

  it('文件名带日期', () => {
    expect(csvFilename(new Date('2026-09-19T10:00:00Z'))).toBe('alert_history_2026-09-19.csv')
  })

  it('状态文案：三档都给中文，认不得的回落原值', () => {
    expect(histStatusText('success')).toBe('推送成功')
    expect(histStatusText('failed')).toBe('推送失败')
    expect(histStatusText('skipped')).toBe('已抑制')
    expect(histStatusText('')).toBe('—')
    expect(histStatusText('weird')).toBe('weird')
  })
})
