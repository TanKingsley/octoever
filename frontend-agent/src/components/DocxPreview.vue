<template>
  <!-- 🔴 这一屏**只负责把字节排成页面**：取字节、状态机、失败文案都在 `FilesView`。
       组件自己**不 fetch**、不持有 blob URL（`useBase64URL: true` ⇒ 图片走内嵌 data:）。 -->
  <div class="pv-docx">
    <div v-if="state === 'loading'" class="pv-docx-note">正在排版这份 Word…</div>
    <div ref="host" class="pv-docx-host" v-show="state === 'ready'"></div>
  </div>
</template>

<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps({ bytes: { type: [Uint8Array, ArrayBuffer], required: true } })
const emit = defineEmits(['error'])

const host = ref(null)
const state = ref('loading')
/* 🔴 「这份还该不该往下渲」——用户在排版途中切到别的文件时，组件会被卸载，
   而 `renderAsync` 是异步的：不判这一下，回调会往一个**已经断开的容器**里写，
   表现是控制台一串 `Cannot read properties of null`（或者更糟：把上一份的页
   画进了这一份的框里）。 */
let alive = true

onMounted(async () => {
  try {
    /* ⚠️ **动态** import：docx-preview 是 51 kB gzip 级别（实测），而绝大多数人
       不会点开 Word。静态 import 会让每个进这一屏的人都付这笔下载。 */
    const mod = await import('docx-preview')
    if (!alive || !host.value) return
    const buf = props.bytes instanceof Uint8Array ? props.bytes : new Uint8Array(props.bytes)
    await mod.renderAsync(buf, host.value, host.value, {
      className: 'pv-docx-page',
      inWrapper: true,
      breakPages: true,
      /* 🔴 内嵌图片走 `data:`（CSP 的 `img-src` 已含 `data:`）——⛔ 不用 blob URL：
         切一次文件就漏一批，而这一屏没有任何地方能撤销它们。 */
      useBase64URL: true,
      /* 页眉/页脚/脚注默认不渲染：它们在侧栏里读不出来，只是白占高度。 */
      renderHeaders: false,
      renderFooters: false,
      renderFootnotes: false,
      renderEndnotes: false,
      ignoreLastRenderedPageBreak: true,
      experimental: false,
    })
    if (!alive) return
    state.value = 'ready'
  } catch (e) {
    if (!alive) return
    /* ⚠️ 文案由**父组件**出（`docbad` 那一档），这里只把"排不出来"这件事报上去：
       两个地方各写一句，迟早一句被改、另一句没改。 */
    emit('error', (e && e.message) || '')
  }
})

onBeforeUnmount(() => {
  alive = false
  /* 🔴 大文档的 DOM 节点要主动放下：一个 50 页的 Word 能生成上万个元素，
     不清的话它们要等到父组件那个 `v-if` 整棵树被回收才走。 */
  if (host.value) host.value.innerHTML = ''
})
</script>
