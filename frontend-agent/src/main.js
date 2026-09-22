import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'

// 纯 Vite 模式 —— 全部是 SFC，无 CDN 依赖、无运行时模板编译。
// （extraction 那句 `window.Vue = {...}` 是给 CDN 风格的八爪鱼组件用的，本工程没有，故不设。）
createApp(App).use(createPinia()).mount('#app')
