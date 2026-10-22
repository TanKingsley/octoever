import { describe, it, expect } from 'vitest'
import { buildLandingTaskPayload, handoffTaskName } from '../handoff.js'

/* 「用已有提取配置新建任务」的请求体（2026-10-22）。

   配置是模板，任务才是可跑单元 ⇒ 请求体里必须补齐 landing 的四项硬约束。
   这四项**漏了不会报错**，只会静默换一种运行行为（双触发 / 覆盖口径不对），
   所以逐项钉死，而不是只断言「有几个键」。 */

const base = {
  sourceId: 'cs_abc',
  configId: 'cfg_1',
  modelId: 'mdl_1',
  name: '  笔录结构化 · 政策文件  ',
  targetTable: 'crawl_cs_abc',
}

describe('buildLandingTaskPayload', () => {
  it('数据源固定在本次采集源上，且是 landing 模式', () => {
    const p = buildLandingTaskPayload(base)
    expect(p.source.type).toBe('crawl')
    expect(p.source.crawl_source_ids).toEqual(['cs_abc'])
    expect(p.source.consume_mode).toBe('landing')
  })

  it('四项硬约束逐项在位（保存覆盖 / 不存第二份正文 / 无定时）', () => {
    const es = buildLandingTaskPayload(base).exec_settings
    expect(es.save_to_db).toBe(true)
    expect(es.conflict_strategy).toBe('overwrite')
    expect(es.store_source_content).toBe(false)
    expect(es.schedule_type).toBe('once')
    expect(es.schedule_cron).toBe('')
  })

  it('结果表建议名 = 采集源落地表 + _ext；落地表为空则留空（后端允许早于第一趟落库）', () => {
    expect(buildLandingTaskPayload(base).exec_settings.target_table).toBe('crawl_cs_abc_ext')
    expect(buildLandingTaskPayload({ ...base, targetTable: '' }).exec_settings.target_table).toBe('')
  })

  it('任务名去首尾空白；配置与模型原样带上', () => {
    const p = buildLandingTaskPayload(base)
    expect(p.name).toBe('笔录结构化 · 政策文件')
    expect(p.config_id).toBe('cfg_1')
    expect(p.model_id).toBe('mdl_1')
  })
})

describe('handoffTaskName', () => {
  it('有前缀 ⇒ 前缀 · 配置名（前缀去空白）', () => {
    expect(handoffTaskName({ prefix: '  夜间批  ', sourceName: '政策文件', configName: '笔录结构化' }))
      .toBe('夜间批 · 笔录结构化')
  })

  it('无前缀 ⇒ 源名 · 配置名；没有源名时只剩配置名', () => {
    expect(handoffTaskName({ sourceName: '政策文件', configName: '笔录结构化' }))
      .toBe('政策文件 · 笔录结构化')
    expect(handoffTaskName({ sourceName: '', configName: '笔录结构化' })).toBe('笔录结构化')
  })
})
