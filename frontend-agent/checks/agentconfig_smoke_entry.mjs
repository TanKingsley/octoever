/* SSR 烟测的**入口**（唯一的消费者：`checks/agentconfig_render_smoke_check.js`）。
 *
 * ## 为什么要多一个文件
 *
 * `toolsview_render_smoke_check.js` 直接把 `src/views/ToolsView.vue` 当入口就够了 ——
 * 它渲染的是**空态**（`onMounted` 在 SSR 下不跑，store 是初值）。
 * 本屏不能这么办：2026-10-02 那次线上白屏，**空态渲染是好的**，炸的是
 * **真实载荷落地之后**那一版（后端给蛇形 `scenario_ids`、组件读驼峰 `scenarioIds`
 * ⇒ `.length` 撞 `undefined` ⇒ 整个 `AgentConfigPanel` 渲染失败 ⇒ 左栏整块空白）。
 * ⇒ 烟测必须**自己把载荷灌进 store**，于是它同时需要**组件**与**store**两样东西。
 *
 * ⚠️ `vite build --ssr <entry>` 只收**一个**入口，所以只能在这里 re-export 两样。
 * ⛔ 别改成"渲染完再单独 import store" —— 那份 store 与组件用的**不是同一个模块实例**
 * （打了两遍包）⇒ 灌进去的载荷组件看不见，烟测变成永远绿的摆设。
 *
 * ⚠️ 本文件**不是**检查（不在 `run_all.js` 的 `CHECKS` 里、没有自己的 `MUTATIONS`），
 * 它是被构建的原料。`checks/` 的"只读仓库文件"纪律不受影响：vite 只**读**它，
 * 产物写 `os.tmpdir()`。
 */
import Comp from '../src/components/AgentConfigPanel.vue'
import { useAppStore } from '../src/stores/app.js'

export { Comp, useAppStore }
