import { reactive, ref } from 'vue'

/**
 * 就地失败条（v0.56）：把 catch 里那句全局 `app.t(e.message, 'error')` 换成一条**长在触发点
 * 旁边**的红字。全局提示队列位置固定（右下角），在详情面（详情页各卡 / 详情抽屉）里执行动作
 * 失败时说明不了「是哪一步」，而这些面本身就有天然容器 —— 卡片里、区块下。
 *
 * 与既有同族：`.ds-cascade-err`（守卫拦截）、`.err-box`（抽屉错误摘要）、`fieldError.js`
 * 的 `.field-err`（字段级）。本条补的是**动作级**：失败的是「按了某个按钮」而不是「某个字段」。
 *
 * 口径：**成功一律静默**（本模块既有约定），失败才落位；下一次成功或换一个动作会清掉上一条。
 *
 * 刻意只提供 `set(e)` 而**不是** `await guard(fn)` 那种包办式写法：后者会把异常吞掉，
 * 于是 catch 之后本该只在成功路径上跑的代码（清 busy、置已受理、刷新列表）会在失败时照跑。
 * 保持原来的 try/catch/finally 骨架，只把 catch 那一行换掉，改动面最小、语义最直白。用法：
 *   const ver = useActionError()
 *   try { await store.restoreVersion(v.id) } catch (e) { ver.set(e, '恢复失败') }
 *   <InlineErr :msg="ver.err" @close="ver.clear" />
 *
 * ⚠️ 返回的是 `reactive({...})` 而**不是** `{ err, clear, set }`，别改回去：
 * 模板里的 `ver.err` 编译成 `_unref(ver).err`，`_unref` 只拆外层对象 —— 若 `ver` 是普通对象，
 * `.err` 拿到的是 **Ref 对象本身**而非它的值。Ref 恒为真 ⇒ `v-if="msg"` 恒通过（红框必渲染），
 * 而 `{{ msg }}` 对 Ref 求值得 `''` ⇒ **只有 ⚠ 图标、没有文字**（v0.56 线上就是这个症状）。
 * 包一层 reactive 后属性读取自动拆 Ref，`ver.err` 在模板与 JS 里都是字符串。
 * 注意：因此**不能**对它解构（`const { err } = useActionError()` 会拿到非响应式快照）。
 */
export function useActionError() {
  const err = ref('')

  function clear() { err.value = '' }

  /** 在 catch 里调用：失败消息落位（后端守卫文案原样展示，无 message 才用兜底）。返回展示的文案。 */
  function set(e, fallback = '操作失败') {
    const m = e && e.message ? String(e.message).trim() : ''
    err.value = m || fallback
    return err.value
  }

  return reactive({ err, clear, set })
}
