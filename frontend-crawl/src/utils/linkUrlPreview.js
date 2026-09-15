import { reactive, ref } from 'vue'

/**
 * 条目链接正则**配置期体检**（行内提示）—— 判定在后端 `POST /crawl/preview-link-url`，前端只渲染。
 *
 * 为什么不在前端自己判：判据是 `parser.link_url_verdict`（正则能不能编译 / 捕获组是不是恰好 1 个 /
 * 模板有没有 `{1}` / `{1}` 之前那段是不是裸相对路径），**唯一实现**在抽取热路径上，运行时与这里
 * 共用同一份。前端复刻一份必然漂移 —— 与选择器体检、分页预览同一条约定（见 `selectorLint.js` 头注）：
 * **后端是单一事实源，前端不维护镜像**。
 *
 * 解决的静默失败：锚点若写成 `<a href="javascript:toXxs('<hex>')">`，普通抽取把整条丢弃（parser
 * 只认 href 里的真链接），而合规只看「选择器命中几个元素」→ **审批通过、实跑产出 0 行**。
 * 本体检就是那个「配了却用不上」的出口。
 *
 * 口径：**取不到后端就整体不提示**（网络失败 / 未登录 / 接口异常 → `null`）。宁可不报，也不误报。
 */

const ENDPOINT = '/api/v1/crawl/preview-link-url'

/**
 * 拉一次体检。返回后端结构 `{ok, kind, message, note, attr_order, results, tested}`；
 * 两键都没填（kind='empty'）或任何异常 → `null`（调用方据此不渲染）。
 *
 * `samples` 可选：页面上真实的锚点属性值。给了就**顺带试跑**，一条不中也判不通过
 * （`kind='no_match'`）—— 那是最危险的形态（骨架看着对、实跑产出 0）。
 */
export async function fetchLinkUrlPreview(apiFn, { regex, template, samples } = {}) {
  const rx = String(regex ?? '')
  const tpl = String(template ?? '')
  if (!rx.trim() && !tpl.trim()) return null   // 两键都没填 → 不打扰（默认路径本就如此）
  if (typeof apiFn !== 'function') return null
  const list = Array.isArray(samples) ? samples.filter(s => typeof s === 'string' && s) : []
  try {
    // _silent：别为逐次输入闪全局忙指示（本调用是背景预览，不是用户动作）
    const r = await apiFn(ENDPOINT, {
      method: 'POST',
      body: { link_url_regex: rx, link_url_template: tpl, samples: list },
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
 * 防抖 + **丢弃过期回包**的体检器。用法：
 *   const lv = createLinkUrlPreview(app.api)
 *   watch(() => [props.regex, props.template, props.samples], () => lv.schedule({...}))
 *
 * ⚠️ 返回 `reactive({...})` 而**不是** `{state, schedule}`（同 `useActionError` / `createSelectorLinter`
 * / `createPaginationPreview` 的坑）：模板里 `lv.state` 才会被自动拆 Ref，否则拿到 Ref 对象本身
 * （恒真 ⇒ 空态也渲染）。故**不能解构**。
 */
export function createLinkUrlPreview(apiFn, { debounce = 350 } = {}) {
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
    const res = await fetchLinkUrlPreview(apiFn, args)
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
