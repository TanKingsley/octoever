import { reactive, ref } from 'vue'

/**
 * 选择器**语法**体检（行内提示）—— 判定在后端 `POST /crawl/validate-selectors`，前端只渲染文案。
 *
 * 为什么不前端自己判：运行时的判定就是 `parser._select`（lxml 按 `_is_xpath` 分派 CSS / XPath），
 * 前端 `document.evaluate` / `querySelector` 是**另一套引擎**，两套判据必然漂移。后端是单一事实源
 * —— 与「保留字段名由后端 GET /crawl/config 下发、前端不维护镜像」是同一条约定。
 *
 * 口径：**取不到后端就整体不提示**（网络失败 / 未登录 / 接口异常 → 返回 `{}`）。宁可不报，也不误报；
 * 与 `parseProfile.setReservedFieldNames` 的降级方向一致。
 *
 * 只判**语法**（非法表达式 / 引号外全角）。语法合法但**匹配不上**的（如 `@class="content"` 撞真实
 * class `content mt20`）这里判不出来 —— 那只能拿真实页面判，见试抓预览的 `selector_hits`。
 */

const ENDPOINT = '/api/v1/crawl/validate-selectors'

/** 一次最多送多少键（与后端上限一致；超出部分前端先丢，免得整批 400 连带把合法键也报没了） */
const MAX_KEYS = 64

/** 与后端 `selector_lint._SELECTOR_KEYS` 的标签保持同步（行内提示与保存拦截文案同源同措辞） */
export const LINT_KEY_LABELS = {
  selector: '条目选择器',
  title_selector: '标题选择器',
  content_selector: '正文选择器',
}

/** 组装请求体：只收**非空**键（空值不体检，后端也会省略）。 */
export function lintPayload(map) {
  const selectors = {}
  Object.keys(map || {}).slice(0, MAX_KEYS).forEach((k) => {
    const v = String((map || {})[k] ?? '')
    if (v.trim()) selectors[k] = v
  })
  return selectors
}

/**
 * 批量体检 → `{键: {ok, kind, message}}`；**只保留有 message 的键**（调用方按 message 非空渲染，
 * 故 `ok:true` + 有 message = 不阻断的警告，`ok:false` = 阻断级错误）。任何异常 → `{}`。
 */
export async function fetchSelectorLint(apiFn, map) {
  const selectors = lintPayload(map)
  const keys = Object.keys(selectors)
  if (!keys.length || typeof apiFn !== 'function') return {}
  try {
    // _silent：别为逐次输入闪全局忙指示（本调用是背景校验，不是用户动作）
    const r = await apiFn(ENDPOINT, { method: 'POST', body: { selectors }, _silent: true })
    const data = await r.json()
    const results = (data && data.results) || {}
    const out = {}
    keys.forEach((k) => {
      const it = results[k]
      if (!it || !it.message) return
      out[k] = { ok: it.ok !== false, kind: String(it.kind || ''), message: String(it.message) }
    })
    return out
  } catch (e) {
    return {}
  }
}

/**
 * 防抖 + **丢弃过期回包**的体检器。用法：
 *   const lint = createSelectorLinter(app.api)
 *   watch(() => [form.parse.selector, form.parse.title_selector], () => lint.schedule({...}))
 *   <div v-if="lint.errors.title_selector" class="pf-rowerr">{{ lint.errors.title_selector.message }}</div>
 *
 * ⚠️ 返回 `reactive({...})` 而**不是** `{errors, schedule}`（同 `useActionError` 的坑）：模板里
 * `lint.errors` 才会被自动拆 Ref，否则拿到 Ref 对象本身（恒真 ⇒ 空提示也渲染）。故**不能解构**。
 *
 * 丢弃过期回包是必需的：连续输入会并发多个请求，先发的后到就会用旧结论覆盖新结论。
 */
export function createSelectorLinter(apiFn, { debounce = 350 } = {}) {
  const errors = ref({})
  let timer = null
  let seq = 0

  function clear() {
    if (timer) { clearTimeout(timer); timer = null }
    seq += 1  // 作废在途回包，免得清空后又被旧响应填回来
    errors.value = {}
  }

  async function run(map) {
    const my = ++seq
    const res = await fetchSelectorLint(apiFn, map)
    if (my !== seq) return  // 已有更新的请求发出 → 丢弃本次
    errors.value = res
  }

  function schedule(map) {
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => { timer = null; run(map) }, debounce)
  }

  return reactive({ errors, schedule, run, clear })
}
