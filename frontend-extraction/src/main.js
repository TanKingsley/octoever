import { createApp, ref, onMounted, onUnmounted, nextTick, computed, watch, reactive } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import { Icons } from './components/icons.js'
import CostOctopus from './components/CostOctopus.vue'
import ReviewOctopus from './components/ReviewOctopus.vue'
import AlertHistoryToggle from './components/AlertHistoryToggle.vue'
import TaskChainOctopus from './components/TaskChainOctopus.vue'

// CDN 八爪鱼已全部迁移完毕，全局 Vue 保留以兼容可能的外部引用
window.Vue = { ref, onMounted, onUnmounted, nextTick, computed, watch, reactive }

// Icons: Vite 内置
if (typeof window !== 'undefined') window.Icons = Icons

const app = createApp(App)
app.use(createPinia())

// Octopus 组件：Vite SFC 优先，task-chain 暂用 CDN 兜底
app.component('cost-octopus', CostOctopus)
app.component('review-octopus', ReviewOctopus)
app.component('alert-history-toggle', AlertHistoryToggle)
app.component('task-chain-octopus', TaskChainOctopus)

app.mount('#app')
