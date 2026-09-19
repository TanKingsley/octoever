import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import './alerts.css'

const app = createApp(App)
app.use(createPinia())

/* v-escape：弹窗根节点按 Esc 触发其关闭（与 @click.self 的鼠标关闭对齐）。
   模块级 LIFO 栈保证嵌套弹窗只关最顶层。用法：<div class="modal-overlay" v-escape="close"> */
const escapeStack = []
app.directive('escape', {
  mounted(el, binding) {
    const item = { el }
    item.handler = e => {
      if (e.key !== 'Escape') return
      if (escapeStack[escapeStack.length - 1] === item) binding.value()
    }
    escapeStack.push(item)
    document.addEventListener('keydown', item.handler)
    el._escapeItem = item
  },
  unmounted(el) {
    const item = el._escapeItem
    if (!item) return
    const idx = escapeStack.indexOf(item)
    if (idx >= 0) escapeStack.splice(idx, 1)
    document.removeEventListener('keydown', item.handler)
    delete el._escapeItem
  },
})

app.mount('#app')
