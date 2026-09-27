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
 * `max` 只是**上限常量**，实际还会按两道闸再收（见 `capNow`）：
 * 三栏都是 `flex-shrink:0` + 定宽 ⇒ 中栏可以被挤到负宽度，页面出现横向滚动条。
 *
 * 🆕 🔴 **`reserve`：除本栏之外，这条布局里其余各栏 + 给中栏留的最小宽度**。
 * 只有「窗口宽的一半」那道闸**挡不住**真正的症状：谁都不让的定宽加起来超过窗口时，
 * 中栏（`flex:1;min-width:0`）先被挤到 0 —— 表现是**主内容区一片空白，且不报错**
 * （不是横向滚动条：`min-width:0` 让它连滚动条都不出）。加了 `reserve` 之后，
 * 窗口不够宽时**本栏自己先变窄**，中栏始终留得住。
 * ⚠️ 默认 `0` ⇒ 第二道闸退化成"整窗宽"，等于只留原来那一半的闸（既有调用不受影响）。
 */
export function useColumnResize(initial, { min = 200, max = 640, dir = 1, reserve = 0 } = {}) {
  /* 本栏能占的最大宽度 = `max` ／ 窗口半宽 ／ （窗口宽 − `reserve`）三者取小。
     ⚠️ 下限**不在这里**裁：`Math.max(min, …)` 由调用处统一收一道，两处各裁一次
     会让"下限 vs 预算"的关系变成两个地方各说一半。 */
  function capNow() {
    const w = Math.round(window.innerWidth)
    return Math.min(max, Math.round(w * 0.5), w - reserve)
  }

  /* 🔴 **初值也要过同一道闸**。`ref(initial)` 是直赋值 ⇒ 闸只在 `onMove` 里的话，
     窄窗口下每次刷新都会**重新复现一次**（拖一下能救，刷新就回来），
     而 `initial` 恰恰是默认值那一条路径 —— 最常走的那条。
     ⚠️ 只夹初值，⛔ **不在窗口 resize 时重夹**：用户手动拖过的宽度不该被窗口变化抹掉
     （这不是响应式布局，`App.vue` 那段注释有完整交代）。 */
  function clampInit(w) { return Math.max(min, Math.min(capNow(), w)) }

  const width = ref(clampInit(initial))
  let startX = 0
  let startW = 0
  let dragging = false

  function onMove(e) {
    if (!dragging) return
    width.value = Math.max(min, Math.min(capNow(), startW + dir * (e.clientX - startX)))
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
  // `reset` 今天**零调用方**（登记的清理项）；留着的这一份与初值同闸，免得将来有人
  // 用它"恢复默认"时，恢复出来的是一个把中栏挤没的宽度。
  return { width, start, reset: () => { width.value = clampInit(initial) } }
}
