import { ref } from 'vue'
import { defineStore } from 'pinia'

/**
 * 全局确认框（G4）：替换散落的原生 confirm()，统一 UI + 焦点陷阱。
 * 用法：const confirm = useConfirmStore()
 *       if (!(await confirm.ask({ title, message, danger, confirmText }))) return
 * ask() 返回 Promise<boolean> —— 点确认 true，取消 / 关闭 / Esc / 遮罩点击 false。
 * 组件本体 <ConfirmModal /> 由 App.vue 全局挂载一次，负责 focus-trap 与焦点还原。
 */
export const useConfirmStore = defineStore('confirm', () => {
  const visible = ref(false)
  const opts = ref({ title: '请确认', message: '', confirmText: '确认', danger: false })
  let resolver = null

  function ask(cfg = {}) {
    // 防御：上一个确认框仍挂着时，先结掉旧 Promise，避免悬挂未决
    if (resolver) settle(false)
    opts.value = {
      title: cfg.title || '请确认',
      message: cfg.message || '',
      confirmText: cfg.confirmText || '确认',
      danger: !!cfg.danger,
    }
    visible.value = true
    return new Promise(resolve => { resolver = resolve })
  }
  function settle(v) {
    visible.value = false
    if (resolver) { const r = resolver; resolver = null; r(v) }
  }
  function ok() { settle(true) }
  function cancel() { settle(false) }
  return { visible, opts, ask, ok, cancel }
})
