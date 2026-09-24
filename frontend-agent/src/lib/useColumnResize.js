import { ref, onBeforeUnmount } from 'vue'

/* 横向拖拽改一栏的宽度。工作台两处用它（左栏 Agent 配置 / 右栏 Trace），
 * **只有这一份实现** —— 同一个形状两处维护、第二次改必然漏一处，是本仓的既有教训。
 *
 * `dir` 是**方向**，不是开关：
 *   +1 ⇒ 向右拖变宽（左栏，把手在它的右边缘）
 *   -1 ⇒ 向左拖变宽（右栏，把手在它的左边缘）
 * 写成参数而不是两段反向的加减法，是因为「符号写反」的症状只是拖起来反向、
 * 不会报错，属于"看起来在工作但手感是错的"那一类。
 *
 * `max` 只是**上限常量**，实际还会按窗口宽的一半再收一道（见 `onMove`）：
 * 三栏都是 `flex-shrink:0` + 定宽 ⇒ 中栏可以被挤到负宽度，页面出现横向滚动条。
 */
export function useColumnResize(initial, { min = 200, max = 640, dir = 1 } = {}) {
  const width = ref(initial)
  let startX = 0
  let startW = 0
  let dragging = false

  function onMove(e) {
    if (!dragging) return
    const cap = Math.min(max, Math.round(window.innerWidth * 0.5))
    width.value = Math.max(min, Math.min(cap, startW + dir * (e.clientX - startX)))
    e.preventDefault()
  }

  function onUp() {
    if (!dragging) return
    dragging = false
    // 🔴 这两件必须在 mouseup **和** unmount 两条路上都做（`onBeforeUnmount(onUp)`）：
    // 拖到一半切屏，App.vue 的 v-if 会把整棵子树卸掉，`mouseup` 就再也到不了这里 ⇒
    // 全局 `user-select:none` 留在 body 上，**整个页面从此选不中任何文字**，
    // 而且看不出是谁干的。
    document.body.classList.remove('col-resizing')
    window.removeEventListener('mousemove', onMove)
    window.removeEventListener('mouseup', onUp)
  }

  function start(e) {
    // 只认左键：中键/右键拖拽在部分浏览器上不派发 mouseup，会卡在 dragging 上。
    if (e.button !== 0) return
    dragging = true
    startX = e.clientX
    startW = width.value
    document.body.classList.add('col-resizing')
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    e.preventDefault()
  }

  onBeforeUnmount(onUp)
  return { width, start, reset: () => { width.value = initial } }
}
