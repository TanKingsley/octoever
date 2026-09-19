import { createApp, ref, onMounted, onUnmounted, nextTick, computed, watch, reactive } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { Icons } from './components/icons.js'
import CostOctopus from './components/CostOctopus.vue'
import ReviewOctopus from './components/ReviewOctopus.vue'
// v0.90：AlertHistoryToggle 已随告警通知页搬去独立 SPA frontend-alerts/，本壳不再引用。
import TaskChainOctopus from './components/TaskChainOctopus.vue'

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
// alert-history-toggle 不注册 —— 它跟着 SettingsAlerts 去了 /alerts。

app.mount('#app')
