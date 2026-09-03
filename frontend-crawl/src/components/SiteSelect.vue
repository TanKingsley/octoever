<!-- 站点选择自定义下拉（SourceFormModal 三处站点下拉统一替换原生 <select>）。
     原生 select 的弹出列表由 OS 渲染，在玻璃主题下文字灰、行灰、未选整框像禁用均不可控；
     本组件自绘列表（颜色走 --c-token，浅/深主题一致），并用 Teleport 到 body + fixed 定位，
     绕开 .form-card{overflow:hidden} 裁剪。样式全部在 crawl.css（.ssel-*），本文件不内联样式。 -->
<template>
  <div ref="wrapRef" class="ssel">
    <button type="button" class="ssel-trigger" :class="{ open }"
            :aria-expanded="open" aria-haspopup="listbox"
            @click="toggle" @keydown.esc="open = false">
      <span class="ssel-txt">
        <template v-if="sel"><span class="ssel-name">{{ sel.name }}</span><span class="ssel-domain">{{ sel.domain }}</span></template>
        <span v-else class="ssel-ph">{{ placeholder }}</span>
      </span>
      <span class="ssel-caret" :class="{ up: open }"></span>
    </button>

    <Teleport to="body">
      <div v-if="open" ref="panelRef" class="ssel-panel" role="listbox" :aria-label="placeholder" :style="panelStyle">
        <button v-for="o in options" :key="o.id" type="button" role="option"
                class="ssel-item" :class="{ selected: o.id === modelValue }"
                :aria-selected="o.id === modelValue" @mousedown.prevent @click="choose(o)">
          <span class="ssel-i-name">{{ o.name }}</span>
          <span class="ssel-i-domain">{{ o.domain }}</span>
          <span v-if="o.id === modelValue" class="ssel-i-check" v-html="app.icons.check"></span>
        </button>
        <div v-if="!options.length" class="ssel-empty">{{ emptyText }}</div>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'

const props = defineProps({
  modelValue: { type: String, default: '' },
  options: { type: Array, default: () => [] },        // [{id, name, domain}]
  placeholder: { type: String, default: '选择站点…' },
  emptyText: { type: String, default: '暂无可用站点 —— 请先到「站点档案」创建站点' },
})
const emit = defineEmits(['update:modelValue', 'pick'])

const app = useAppStore()
const wrapRef = ref(null)
const panelRef = ref(null)
const open = ref(false)
const panelStyle = ref({})

const sel = computed(() => props.options.find(o => o.id === props.modelValue) || null)

async function openPanel() {
  open.value = true
  await nextTick()
  const el = wrapRef.value
  if (!el) return
  const r = el.getBoundingClientRect()
  // Teleport 到 body → fixed 相对视口；打开瞬间量好 trigger 位置。贴近底部自动向上弹。
  const rows = props.options.length
  const panelH = rows ? Math.min(240, 12 + rows * 34 + 8) : 60
  const below = window.innerHeight - r.bottom
  const up = below < panelH + 10 && r.top > below
  panelStyle.value = {
    left: `${r.left}px`,
    top: up ? `${Math.max(8, r.top - panelH - 6)}px` : `${r.bottom + 4}px`,
    width: `${Math.max(200, r.width)}px`,
  }
}
function toggle() { open.value ? (open.value = false) : openPanel() }
function choose(o) {
  emit('update:modelValue', o.id)
  emit('pick', o)   // 父（快捷模式）借此置 link_mode=linked 并同步域名（= 原生 onQuickSite 语义）
  open.value = false
}
/* 点击 trigger/面板之外 → 关闭（面板 Teleport 到 body，须同时排除两者） */
function onDocDown(e) {
  if (!open.value) return
  if (wrapRef.value && wrapRef.value.contains(e.target)) return
  if (panelRef.value && panelRef.value.contains(e.target)) return
  open.value = false
}
onMounted(() => document.addEventListener('mousedown', onDocDown, true))
onBeforeUnmount(() => document.removeEventListener('mousedown', onDocDown, true))
</script>
