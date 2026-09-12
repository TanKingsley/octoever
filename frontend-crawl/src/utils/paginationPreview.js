import { reactive, ref } from 'vue'

/**
 * 分页模板**配置期预览**（行内提示）—— 判定在后端 `POST /crawl/preview-pagination`，前端只渲染。
 *
 * 为什么不前端自己展开：展开规则有 6 条分派（paramJson / 绝对模板 / 追加 / 根相对 / 替换末段路径…），
 * 唯一实现是 `engine._expand_page_url`。在前端复刻一份必然漂移 —— 与选择器体检同一条约定
 * （见 `selectorLint.js` 头注）：**后端是单一事实源，前端不维护镜像**。
 *
 * 解决两件事：(1) `{n-K}` 的偏移 K 该怎么定 —— 填完即见展开结果；
 * (2) 「模板只有 `{n}` 没有落点」会**静默不翻页** —— 后端回 `kind="bare_placeholder"` 的诊断。
 *
 * 口径：**取不到后端就整体不提示**（网络失败 / 未登录 / 接口异常 → `null`）。宁可不报，也不误报。
 */

const ENDPOINT = '/api/v1/crawl/preview-pagination'

/**
 * 拉一次预览。返回后端结构 `{ok, kind, message, note, pages:[{n,url}], total, truncated}`；
 * 模板为空（未配分页）或任何异常 → `null`（调用方据此不渲染）。
 */
export async function fetchPaginationPreview(apiFn, { seed, template, maxPages } = {}) {
  const tpl = String(template ?? '')
  if (!tpl.trim()) return null            // 未配分页 → 不打扰（既有说明已交代「留空=单页」）
  if (typeof apiFn !== 'function') return null
  try {
    // _silent：别为逐次输入闪全局忙指示（本调用是背景预览，不是用户动作）
    const r = await apiFn(ENDPOINT, {
      method: 'POST',
      body: { seed: String(seed ?? ''), template: tpl, max_pages: maxPages ?? null },
      _silent: true,
    })
    const data = await r.json()
    if (!data || typeof data !== 'object' || !data.kind) return null
    return data
  } catch (e) {
    return null
  }
}

/**
 * 防抖 + **丢弃过期回包**的预览器。用法：
 *   const pv = createPaginationPreview(app.api)
 *   watch(() => [props.seed, props.template, props.maxPages], () => pv.schedule({...}))
 *
 * ⚠️ 返回 `reactive({...})` 而**不是** `{state, schedule}`（同 `useActionError` / `createSelectorLinter`
 * 的坑）：模板里 `pv.state` 才会被自动拆 Ref，否则拿到 Ref 对象本身（恒真 ⇒ 空态也渲染）。故**不能解构**。
 */
export function createPaginationPreview(apiFn, { debounce = 350 } = {}) {
  const state = ref(null)
  const pending = ref(false)
  let timer = null
  let seq = 0

  function clear() {
    if (timer) { clearTimeout(timer); timer = null }
    seq += 1                              // 作废在途回包，免得清空后又被旧响应填回来
    state.value = null
    pending.value = false
  }

  async function run(args) {
    const my = ++seq
    pending.value = true
    const res = await fetchPaginationPreview(apiFn, args)
    if (my !== seq) return                // 已有更新的请求发出 → 丢弃本次
    pending.value = false
    state.value = res
  }

  function schedule(args) {
    if (timer) clearTimeout(timer)
    pending.value = false                 // 新输入进来，旧结果不再代表当前文本
    timer = setTimeout(() => { timer = null; run(args) }, debounce)
  }

  return reactive({ state, pending, schedule, run, clear })
}
