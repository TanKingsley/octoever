import { ref } from 'vue'

/**
 * 两击删除确认（v0.38.3）：删除按钮首次点击进入「武装态」（红实底 + 文字「确认删除」），
 * 二次点击才真正执行；**不弹任何弹窗 / toast**。
 *
 * 规则：同组件内任一时刻只亮一个武装键；点其它删除键会自动转移武装；4s 无第二击自动撤防；
 * 第二击返回 true 并撤防，由调用方执行删除。用法：
 *   const { armed, press } = useArmConfirm()
 *   <button :class="{ 'arm-on': armed === d.id }" @click="remove(d)">
 *     <span v-if="armed === d.id">确认删除</span>
 *     <span v-else v-html="app.icons.trash"></span></button>
 *   async function remove(d) { if (!press(String(d.id))) return; await store.remove(d.id) }
 */
export function useArmConfirm(timeout = 4000) {
  const armed = ref(null)   // 当前武装键（String(id) / 'batch'）
  let timer = null

  function isArmed(k) { return armed.value === k }
  function disarm() { clearTimeout(timer); timer = null; armed.value = null }
  /** 返回 true = 本次是第二击（确认），调用方应执行删除；false = 第一击仅武装 */
  function press(k) {
    if (armed.value === k) { disarm(); return true }
    clearTimeout(timer)
    armed.value = k
    timer = setTimeout(disarm, timeout)
    return false
  }

  return { armed, isArmed, press, disarm }
}
