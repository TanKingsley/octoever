/* 下游联动（爬虫 → 提取）的展示口径 —— 详情页与配置向导第 ⑦ 步**共用这一份**。
   ⛔ 别在页面里各自再写一套：状态名一旦两处不同，用户会以为是两个不同的状态。 */

export const HO_STATUS = {
  pending: '待认领', claimed: '处理中', done: '已提取',
  failed: '失败', dropped: '已放弃', cancelled: '已撤回',
}

export const hoStatus = s => HO_STATUS[s] || s || '—'

/* pending/claimed 是"正在处理中"，后端重放会 409；
   按钮干脆不出现，避免用户点了才报错。 */
export function canReplayRow(h) {
  return !['pending', 'claimed'].includes(h.status)
}

/* 合批窗口是**租户级**配置（`/crawl/config/handoff`），只有 admin+ 能改。
   0 是合法值（立即触发）⇒ 判 `is None` 语义要交给后端，这里只做展示。 */
export function handoffWindowText(w) {
  if (!w) return '—'
  const s = Number(w.min_wait_seconds) || 0
  const wait = s >= 120 ? `${Math.round(s / 60)} 分钟` : `${s} 秒`
  // 标签已经是「合批窗口」，正文只留判据（任一满足即触发是两条并列关系的默认读法）
  return `累计新增 ${w.min_batch} 行 / 最长等 ${wait}`
}

/* 深链：去「智能提取」新建一个消费本源的落地任务 */
export function landingTaskHref(sourceId) {
  return '/extraction?crawl_source=' + encodeURIComponent(sourceId) + '&consume=landing'
}

/* 「用已有提取配置新建（并接入）任务」的请求体 —— **只此一份**。
   提取配置只是模板（字段 / 提示词），任务是「配置 + 模型 + 数据源」的可跑单元；
   所以这里必须把 landing 的硬约束一次带齐，与提取向导 `doCreateTask` 同口径：
     - save_to_db=true / conflict_strategy=overwrite（消费侧自己的结果表要能覆盖）
     - store_source_content=false（正文已在采集侧落地表，⛔ 不存第二份）
     - schedule_type=once + cron 空串（事件触发 + 定时 = 双触发、成倍烧模型）
   漏一项**不会报错**，而是静默换一种运行行为 ⇒ 抽成纯函数并由单测钉住。 */
/* 批量建任务时的名称口径（一次勾多个配置）：
   有前缀 ⇒ 「前缀 · 配置名」；无前缀 ⇒ 「源名 · 配置名」（爬虫这一侧读起来更顺）。 */
export function handoffTaskName({ prefix, sourceName, configName }) {
  const p = String(prefix || '').trim()
  const c = String(configName || '').trim() || '提取'
  if (p) return `${p} · ${c}`
  const s = String(sourceName || '').trim()
  return s ? `${s} · ${c}` : c
}

export function buildLandingTaskPayload({ sourceId, configId, modelId, name, targetTable }) {
  const tbl = String(targetTable || '').trim()
  return {
    name: String(name || '').trim(),
    config_id: configId,
    model_id: modelId,
    source: {
      type: 'crawl',
      crawl_source_ids: [sourceId],
      consume_mode: 'landing',
      concurrency: 1,
      fetch_limit: 200,
      pk_field: 'id',
    },
    exec_settings: {
      call_mode: 'async',
      concurrency: 5,
      timeout: 120,
      max_retries: 1,
      retry_interval: 5,
      target_table: tbl ? tbl + '_ext' : '',
      save_to_db: true,
      conflict_strategy: 'overwrite',
      store_source_content: false,
      schedule_type: 'once',
      schedule_cron: '',
      schedule_overlap: 'skip',
      priority: 5,
      sampling: { mode: 'off', sample_size: 10, confidence_max: 0 },
    },
  }
}
