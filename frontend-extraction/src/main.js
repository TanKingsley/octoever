import { createApp, ref, onMounted, onUnmounted, nextTick, computed, watch, reactive } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { Icons } from './components/icons.js'
import CostOctopus from './components/CostOctopus.vue'
import ReviewOctopus from './components/ReviewOctopus.vue'
// v0.90：AlertHistoryToggle 随告警通知页搬去独立 SPA frontend-alerts/ 时本壳不再引用；
// v0.96 告警通知并回本模块，它跟着 AlertsView.vue 以**普通 SFC import** 回来
// （见该文件的 import），**不需要**在这里全局注册。
import TaskChainOctopus from './components/TaskChainOctopus.vue'
import { useAppStore } from './stores/app.js'
import { installHashSync } from './stores/hash.js'

// 纯 Vite 模式 — 所有组件均为 SFC，无 CDN 依赖
window.Vue = { ref, onMounted, onUnmounted, nextTick, computed, watch, reactive }

// Icons: Vite 内置
if (typeof window !== 'undefined') window.Icons = Icons

const app = createApp(App)
app.use(createPinia())

// Octopus 组件：全部 Vite SFC 原生导入
app.component('cost-octopus', CostOctopus)
app.component('review-octopus', ReviewOctopus)
app.component('task-chain-octopus', TaskChainOctopus)
// alert-history-toggle 不注册 —— 它跟着 AlertsView.vue 走了（v0.90 去 /alerts、v0.96 并回来）。

/* v0.96：hash ↔ activeTab 的同步（`/extraction#/alerts` 等深链）。
   ⚠️ 这一行**必须在 `app.use(createPinia())` 之后**（`useAppStore()` 要有 active pinia）——
   而 store 的创建期正读 `?sys=`，本层的 `fromHash()` 随后才跑 —— 这个先后顺序就是
   `stores/hash.js` 约定 ③「两个都给时 hash 优先」的实现，别把它挪到前面去。 */
installHashSync(useAppStore())
app.mount('#app')
