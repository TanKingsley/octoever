import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'

const app = createApp(App)
app.use(createPinia())

// 注册外部 octopus 动画组件（CDN classic scripts 用 const 声明，ES module 需通过 eval 桥接）
function _getGlobal(name) { try { return eval(name) } catch(e) { return null } }
app.component('review-octopus', _getGlobal('ReviewOctopus') || { template: '<div></div>' })
app.component('cost-octopus', _getGlobal('CostOctopus') || { template: '<div></div>' })
app.component('alert-history-toggle', _getGlobal('AlertHistoryToggle') || { template: '<div></div>' })
app.component('task-chain-octopus', _getGlobal('TaskChainOctopus') || { template: '<div></div>' })

app.mount('#app')
