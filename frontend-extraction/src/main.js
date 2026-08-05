import { createApp, ref, onMounted, onUnmounted, nextTick, computed, watch, reactive } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'

// 八爪鱼动画组件内部依赖 Vue 全局（const { ref } = Vue）
window.Vue = { ref, onMounted, onUnmounted, nextTick, computed, watch, reactive }

const app = createApp(App)
app.use(createPinia())

// 注册外部 octopus 动画组件（通过 index.html 桥接脚本挂到 window.__xxx）
app.component('review-octopus', window.__ReviewOctopus || { template: '<div></div>' })
app.component('cost-octopus', window.__CostOctopus || { template: '<div></div>' })
app.component('alert-history-toggle', window.__AlertHistoryToggle || { template: '<div></div>' })
app.component('task-chain-octopus', window.__TaskChainOctopus || { template: '<div></div>' })

app.mount('#app')
