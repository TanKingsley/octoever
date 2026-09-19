/* 告警历史屏（爬虫副本）里那些**不碰 DOM、不碰 store** 的部分 —— 抽出来是为了能单测。
   组件里只剩渲染与网络调用。

   ⚠️ 本仓没有跨 SPA 的共享源码（每个前端各自独立构建、`@ → /src`）。v0.96 的取舍就是
   「两个模块各持一份自己的副本」（用户明确选定）—— 因为**爬虫与提取的告警规则本来就不是
   同一套**：爬虫按采集源配在 `alerts.rules`，提取那套 `alert_rules` 的唯一消费方是
   `alerts/trigger.py`。所以这里**不去** import 另一个前端的任何东西。 */

/* `alert_history.status` → 人话。三分支与 `alerts/store.py` 写历史时的取值一一对应：
   success / failed / skipped（skipped = 受众里某个订阅者的个人渠道没配好，整条链路未必坏）。 */
export const HIST_STATUS_TEXT = { success: '推送成功', failed: '推送失败', skipped: '已抑制' }
export const HIST_STATUS_DOT = { success: '#10b981', failed: '#ef4444', skipped: '#f59e0b' }

export function histStatusText(s) { return HIST_STATUS_TEXT[s] || s || '—' }
export function histStatusColor(s) { return HIST_STATUS_DOT[s] || '#d1d5db' }

/* 重发端点。id 走 encodeURIComponent —— 表里的 id 是十六进制串，编码后逐字不变，
   但**别**因为「看着没用」就删掉：这是唯一一处把服务端 id 直接拼进 URL 的地方。 */
export function resendPath(id) {
  return '/api/v1/alerts/history/' + encodeURIComponent(String(id)) + '/resend'
}

/* 导出 CSV 的正文。
   🔴 **开头那个 U+FEFF（BOM）是必须的**（Excel 靠它认 UTF-8；去掉就是「中文全变乱码」，
   而浏览器下载下来打开前完全看不出来）。测试钉的就是它。
   ⚠️ 写法上必须用 `'\ufeff'` 转义而**不能**直接嵌一个字面量 BOM 字符 —— eslint 的
   `no-irregular-whitespace` 会直接报 error（这里踩过）。
   转义照 RFC 4180：每个字段都套双引号、字段内的 `"` 写成 `""`。表头行照原实现**不套**。 */
export function alertHistoryCsv(rows) {
  const lines = ['触发时间,规则,渠道,状态,内容']
  for (const h of rows || []) {
    const cells = [
      (h.triggered_at || h.created_at || '').slice(0, 16),
      h.rule_name || '', h.channel || '', h.status || '', h.message || '',
    ]
    lines.push(cells.map(v => '"' + String(v).replace(/"/g, '""') + '"').join(','))
  }
  return '\ufeff' + lines.join('\n')
}

export function csvFilename(d) {
  const day = (d || new Date()).toISOString().slice(0, 10)
  return 'alert_history_' + day + '.csv'
}
