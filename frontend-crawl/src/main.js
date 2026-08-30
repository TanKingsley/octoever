import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import './crawl.css'
import { Icons } from './components/icons.js'

window.Icons = Icons

const app = createApp(App)
app.use(createPinia())

/* C3：全局 v-escape 指令 —— 弹窗根节点按 Esc 触发其关闭（与 @click.self 的鼠标关闭对齐）。
   用模块级 LIFO 栈保证嵌套弹窗（如试抓预览叠在新建表单抽屉上）只关最顶层：
   只有栈顶（= 最后挂载的）handler 会响应 Esc。元素销毁时从栈摘除并移除监听。
   用法：<div class="modal-overlay" v-escape="close"> */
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
