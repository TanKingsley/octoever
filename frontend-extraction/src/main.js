import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'

const app = createApp(App)
app.use(createPinia())

// 注册外部 octopus 动画组件
app.component('review-octopus', window.ReviewOctopus || { template: '<div></div>' })
app.component('cost-octopus', window.CostOctopus || { template: '<div></div>' })
app.component('alert-history-toggle', window.AlertHistoryToggle || { template: '<div></div>' })
app.component('task-chain-octopus', window.TaskChainOctopus || { template: '<div></div>' })

app.mount('#app')
