import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import './crawl.css'
import { Icons } from './components/icons.js'

window.Icons = Icons

const app = createApp(App)
app.use(createPinia())
app.mount('#app')
