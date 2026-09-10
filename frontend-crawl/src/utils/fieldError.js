/* 字段级错误的统一落地（2026-09-08）：输入类问题不再只靠 toast —— 就地文案 + 定位 + 红框闪烁。
 *
 * 用法：
 *   const errs = reactive({ seeds: '', domain: '' })      // key 的串即就地文案；真值同时驱动 req-invalid 红框
 *   revealFieldError(errs, 'seeds', '种子 URL 命中内网…', '[data-req="seeds"]')   // 写入文案 + 滚动居中 + 聚焦 + 闪烁
 *   watch(vm.seeds, () => clearFieldError(errs, 'seeds'))                          // 用户改了就清（样式随 reactive 自灭）
 *
 * 闪烁 class 挂在控件上，animationend 自动摘除；重复触发靠 reflow 重启动画。
 * 目标可用选择器（自动取可见的那个）或元素。滚动优先 smooth + 居中；聚焦带 preventScroll 避免与滚动打架。
 */

/** 选择器可能命中多个同名控件（如 简单/向导 两个 seeds 文本域）：取 DOM 中可见的那一个。 */
export function visibleQuery(sel) {
  const list = document.querySelectorAll(sel)
  for (const el of list) { if (el.offsetParent !== null) return el }
  return list[0] || null
}

/** 触发一次字段闪烁动画（reflow 重启，animationend 后自摘）。 */
export function blinkEl(el) {
  if (!el) return
  el.classList.remove('field-blink')
  void el.offsetWidth
  el.classList.add('field-blink')
  el.addEventListener('animationend', () => el.classList.remove('field-blink'), { once: true })
}

/**
 * 写入就地错误 + 滚动定位 + 聚焦 + 闪烁。
 * @param {object} errObj 响应式错误对象（组件内 reactive，须已存在该 key）
 * @param {string} key    errObj 的键（同时驱动该字段的 req-invalid / 就地文案）
 * @param {string} message 就地文案
 * @param {string|Element} target 控件选择器（可用 data-req）或元素；true 时仅写文案不定位
 */
export function revealFieldError(errObj, key, message, target) {
  errObj[key] = message
  if (!target) return
  const el = typeof target === 'string' ? visibleQuery(target) : target
  if (!el) return
  el.scrollIntoView({ behavior: 'smooth', block: 'center' })
  const ctl = (el.matches && el.matches('input,textarea,select')) ? el : el.querySelector('input,textarea,select')
  if (ctl && ctl.focus) { try { ctl.focus({ preventScroll: true }) } catch { ctl.focus() } }
  blinkEl(el)
}

/** 清掉某字段的就地错误（值被用户修正时调用；也可不调，改值时连同样式一起消失）。 */
export function clearFieldError(errObj, key) { if (errObj[key]) errObj[key] = '' }
