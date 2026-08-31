<template>
  <div v-if="store.visible" class="modal-overlay" v-escape="store.cancel" @click.self="store.cancel">
    <div class="modal-box confirm" role="dialog" aria-modal="true" :aria-label="store.opts.title" ref="box"
         @keydown="onKey">
      <div class="modal-header">
        <span class="modal-title" :class="{ danger: store.opts.danger }">{{ store.opts.title }}</span>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="store.cancel"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="modal-body">
        <p class="confirm-msg">{{ store.opts.message }}</p>
      </div>
      <div class="modal-footer">
        <div class="spacer"></div>
        <button class="btn" @click="store.cancel">取消</button>
        <button ref="okBtn" class="btn" :class="store.opts.danger ? 'btn-danger' : 'btn-primary'" @click="store.ok">
          {{ store.opts.confirmText }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, watch, nextTick } from 'vue'
import { useConfirmStore } from '../stores/confirm.js'
import { useAppStore } from '../stores/app.js'

const store = useConfirmStore()
const app = useAppStore()
const box = ref(null)
const okBtn = ref(null)
let lastFocused = null

/* 焦点陷阱：打开时记住原焦点并聚焦确认按钮（回车=确认）；关闭后还原焦点 */
watch(() => store.visible, async v => {
  if (v) {
    lastFocused = document.activeElement
    await nextTick()
    okBtn.value && okBtn.value.focus()
  } else if (lastFocused && lastFocused.focus) {
    lastFocused.focus()
    lastFocused = null
  }
})

function onKey(e) {
  if (e.key === 'Tab') trapTab(e)
}
/* Tab 在确认框内循环，不逃逸到背景页面 */
function trapTab(e) {
  const focusables = box.value.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')
  if (!focusables.length) return
  const first = focusables[0]
  const last = focusables[focusables.length - 1]
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
}
</script>
