/**
 * 选择器**匹配级**校验（「验一下」按钮）—— 判定在后端 `POST /crawl/verify-selectors`。
 *
 * 与 `selectorLint.js`（语法级、逐键防抖自动触发）刻意分开：
 * - **必须是显式按钮**，不挂 `watch` / 防抖：每次点击都可能真打目标站；
 * - 只做「组装请求 / 渲染 / 丢弃过期回包」，不维护任何前端镜像判据；
 * - 取不到后端就**不显示**（返回 null），宁可不报也不误报 —— 同 selectorLint 的降级方向。
 *
 * 三态口径由后端给：`count = N`（命中 N）/ `0`（合法但没命中）/ `null` + `error`
 * （选择器无效，或本次没抓到样本页）。**`None ≠ 0`** 是本功能的硬纪律。
 */

import { DEFAULT_UA } from '../ua.js'  // 与采集源默认同源：探测 UA 与运行 UA 一致，结论才可迁移

const ENDPOINT = '/api/v1/crawl/verify-selectors'

/* 入口链接类型（台账 url_type）→ 采集源类型（SOURCE_TYPES）。台账层只有「栏目」概念，
   而探测要真跑一遍抓取，必须给出引擎认得的源类型。 */
const VERIFY_TYPE_BY_URLTYPE = {
  list: 'list_page', topic: 'list_page',          // 专题页与列表页同构：都是「一页多条目」
  home: 'single_page', detail: 'single_page',
  api: 'api',
}

/**
 * 台账层（站点「解析默认」/ 入口链接「独立解析覆盖」）→ 探测草稿。
 * 站点没有抓取条件（fetch 属于采集源）⇒ 只给默认超时 + 默认 UA，**不伪造站点档**；
 * 没有真实入口链接 ⇒ 返回 null（⛔ 不许编一个 URL 去打）；api 源不吃 HTML 选择器 ⇒ 同样 null
 * （否则「0 命中」是纯误导）。
 *
 * @param {{entry?: object, parse?: object, name?: string, domain?: string,
 *          extraDomains?: string[], unrestrictedDomains?: boolean}} o
 */
export function buildVerifyDraft(o) {
  const { entry, parse, name, domain, extraDomains, unrestrictedDomains } = (o || {})
  const url = String((entry && entry.url) || '').trim()
  const srcType = VERIFY_TYPE_BY_URLTYPE[(entry && entry.url_type) || 'list'] || 'list_page'
  if (!url || srcType === 'api') return null
  return {
    // _validate_source 要求源名非空；这是探测草稿，不落库
    name: String(name || '').trim() || '（站点校验）',
    type: srcType,
    seeds: [url],
    // 授权域按**表单**而不是已存站点档：站点停用/尚未保存时也要能验。运行期真正的授权
    // 仍由后端按已存站点档强制（_resolve_data_source_link），探测借的只是域名范围。
    allowed_domains: unrestrictedDomains
      ? []
      : [domain, ...(extraDomains || [])].map(s => String(s || '').trim()).filter(Boolean),
    // 单页探测不受 robots 约束：被 robots 拦下只会得到一个「0 命中」的假结论
    respect_robots: false,
    user_agent: DEFAULT_UA,
    fetch: { timeout: 15 },
    parse: parse || {},
  }
}

/** 站点「解析默认」→ 样本入口：优先第一条**启用且列表类**的链接（列表选择器只能在列表页上数），
    退而取首条启用的。没有可用入口 ⇒ null（按钮自隐）。 */
export function pickSiteSample(links) {
  const usable = (Array.isArray(links) ? links : []).filter(l => l && l.enabled !== false && String(l.url || '').trim())
  return usable.find(l => (VERIFY_TYPE_BY_URLTYPE[l.url_type] || 'list_page') === 'list_page') || usable[0] || null
}

/**
 * 点一次「验一下」→ `{ok, cached, results}`；失败/降级返回 `null`。
 * `draft` 是完整源草稿（与 `/preview` 同形：type/seeds/allowed_domains/fetch/parse…）。
 */
export async function fetchSelectorVerify(apiFn, draft) {
  if (typeof apiFn !== 'function' || !draft || typeof draft !== 'object') return null
  try {
    // _silent：这是背景探测，不为它闪全局忙指示（用户看到的是按钮自己的「验证中…」）
    const r = await apiFn(ENDPOINT, { method: 'POST', body: draft, _silent: true })
    const data = await r.json()
    if (!data || data.ok !== true) return null
    return { ok: true, cached: !!data.cached, results: data.results || {} }
  } catch (e) {
    return null
  }
}

/** 一次按键结果 → 徽标三态（纯函数，便于单测）。 */
export function verifyBadge(row) {
  if (!row || typeof row !== 'object') return null
  const err = String(row.error || '')
  if (err.startsWith('选择器无效')) return { text: '选择器无效', cls: 'bad', detail: err }
  if (row.count === 0) return { text: '0 命中', cls: 'warn', detail: err }
  if (typeof row.count === 'number' && row.count > 0) {
    return { text: `命中 ${row.count}`, cls: 'ok', detail: err }
  }
  // count = null 且不是"选择器无效" = 本次没样本页 / 字段未执行 / 未配置
  return err ? { text: err, cls: 'muted', detail: '' } : null
}
