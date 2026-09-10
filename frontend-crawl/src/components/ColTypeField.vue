<!-- 栏目类型（col_type）自绘可编辑组合框（替换原生 <datalist> 三处，2026-09-08）。
     原生 datalist 的问题：①选中后值 = 某 option，输入框再点开浏览器不再可靠弹出候选 → 「选了就换不了」；
     ②已选项本身仍出现在候选里 → 「选完还能看到自己」。本组件自绘列表解决：
       · trigger 仍是可编辑文本框（保留「自由键入新值、保存自动并入词表」）；
       · 输入框点开 / 右侧 ▾ 按钮点开都恒可重开候选（不再依赖浏览器对“已等于某项”的判定）；
       · 候选区永远剔除「与当前值（ci 相等）的词条」——已选项不再出现在下拉里，同时列全其余词可随时换选；
       · 值非空时右侧出现 × 清除（=未标注），点击后候选回到全表。
     候选逻辑：当前值命中词表任一项（=已选态）→ 列「全表 − 当前」；否则按键入文本子串过滤（正在敲新词）。
     面板 Teleport 到 body + fixed 定位，绕开 .form-card{overflow:hidden} 裁剪（同 SiteSelect 范式）。
     样式全部在 crawl.css（.cs-*），本文件不内联样式。 -->
<template>
  <div ref="wrapRef" class="cs">
    <input ref="inputRef" class="form-input cs-input" type="text"
           :value="draft" :placeholder="placeholder" maxlength="50" spellcheck="false"
           autocomplete="off"
           @input="onInput" @focus="onFocus" @click="onClick" @keydown="onKeydown" />
    <button v-if="draft" type="button" class="cs-clear" title="清除标注（=未标注）" aria-label="清除栏目类型"
            @mousedown.prevent @click="clear">
      <span v-html="app.icons.close"></span>
    </button>
    <button type="button" class="cs-caret" :class="{ up: open }" tabindex="-1"
            :title="open ? '收起候选' : '展开候选'" aria-label="展开候选"
            @mousedown.prevent @click="toggle">
      <span class="cs-caret-i"></span>
    </button>

    <Teleport to="body">
      <div v-if="open" ref="panelRef" class="cs-panel" role="listbox" aria-label="栏目类型建议" :style="panelStyle">
        <button v-for="(o, i) in list" :key="o" type="button" role="option"
                class="cs-item" :class="{ hi: i === hi }" :aria-selected="i === hi"
                @mousedown.prevent @click="pick(o)" @mouseenter="hi = i">
          <span class="cs-item-t">{{ o }}</span>
        </button>
        <div v-if="!list.length" class="cs-empty">
          <span v-if="cur && !selected">「<b class="cs-q">{{ cur }}</b>」暂无匹配建议 —— 保留为输入值</span>
          <span v-else-if="cur">已选「<b class="cs-q">{{ cur }}</b>」· 词表中暂无其他建议</span>
          <span v-else>暂无建议词 —— 可直接输入</span>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'

const props = defineProps({
  modelValue: { type: String, default: '' },
  options: { type: Array, default: () => [] },      // 建议词（有序，如词表/站点实标值）；组件内部 ci 去重
  placeholder: { type: String, default: '如：经济（可留空）' },
})
const emit = defineEmits(['update:modelValue'])

const app = useAppStore()
const wrapRef = ref(null)
const panelRef = ref(null)
const inputRef = ref(null)
const open = ref(false)
const panelStyle = ref({})
const hi = ref(-1)                 // 键盘/悬停高亮行（聚焦/输入时复位 -1）

/* 本地可编辑草稿：始终镜像 modelValue（自由输入实时上抛，父级即 v-model） */
const draft = ref(props.modelValue ?? '')
watch(() => props.modelValue, v => { draft.value = v ?? '' })

/* 建议词清洗：去空 + ci 去重保序 */
const words = computed(() => {
  const seen = new Set(); const out = []
  for (const o of props.options) {
    const v = String(o == null ? '' : o).trim()
    if (!v) continue
    const k = v.toLowerCase()
    if (seen.has(k)) continue
    seen.add(k); out.push(v)
  }
  return out
})
const cur = computed(() => draft.value.trim())
/* 当前值是否命中词表（=已选态；自由新词不在此列 → 走子串过滤窄化） */
const selected = computed(() => {
  const c = cur.value
  return c ? words.value.some(o => o.toLowerCase() === c.toLowerCase()) : false
})
/* 候选：剔除「与当前值 ci 相同」的项（已选项不再出现在下拉里） */
const list = computed(() => {
  const c = cur.value.toLowerCase()
  if (!c) return words.value
  if (selected.value) return words.value.filter(o => o.toLowerCase() !== c)
  return words.value.filter(o => o.toLowerCase().includes(c))
})

function onInput(e) {
  draft.value = e.target.value
  emit('update:modelValue', draft.value)
  hi.value = -1
  if (!open.value) openPanel()     // 键入时弹出候选并窄化（组合框语义）
}
function onFocus() { openPanel() } // 聚焦即弹：换选/复选从“再点一次”变为“点一下就弹”
function onClick() { if (!open.value) openPanel() } // 已聚焦再点（选完不 blur）→ 恒可重开
function clear() {
  draft.value = ''
  emit('update:modelValue', '')
  hi.value = -1
  openPanel()                      // 清空后回到全表便于改选
}
function toggle() { open.value ? close() : openPanel() }
function close() { open.value = false }
function pick(o) {
  draft.value = o
  emit('update:modelValue', o)
  hi.value = -1
  close()
  inputRef.value && inputRef.value.focus()
}
function onKeydown(e) {
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault()
    if (!open.value) { openPanel(); return }
    const n = list.value.length
    if (!n) return
    if (e.key === 'ArrowDown') hi.value = (hi.value + 1) % n
    else hi.value = hi.value <= 0 ? n - 1 : hi.value - 1
    // 高亮项滚入视野
    const el = panelRef.value
    if (el) {
      const row = el.querySelector('.cs-item.hi')
      if (row) row.scrollIntoView({ block: 'nearest' })
    }
  } else if (e.key === 'Enter') {
    if (open.value && hi.value >= 0 && hi.value < list.value.length) {
      e.preventDefault()
      pick(list.value[hi.value])
    } else {
      // 无高亮（自由新词/未导航）：Enter 即提交当前输入、收起并失焦
      e.preventDefault()
      close()
      inputRef.value && inputRef.value.blur()
    }
  } else if (e.key === 'Escape') {
    close()
  } else if (e.key === 'Tab') {
    close()                        // 允许原生跳焦点
  }
}

/* ── 面板定位（Teleport 到 body → fixed 相对视口；贴近底部自动向上弹）── */
async function openPanel() {
  if (open.value) { positionPanel(); return }
  open.value = true
  hi.value = -1
  await nextTick()
  positionPanel()
}
function positionPanel() {
  const el = wrapRef.value
  if (!el) return
  const r = el.getBoundingClientRect()
  const n = list.value.length
  const panelH = n ? Math.min(240, 12 + n * 32 + 8) : 56   // 行高估 32px（含内边距）
  const below = window.innerHeight - r.bottom
  const up = below < panelH + 10 && r.top > below
  panelStyle.value = {
    left: `${r.left}px`,
    top: up ? `${Math.max(8, r.top - panelH - 6)}px` : `${r.bottom + 4}px`,
    width: `${Math.max(200, r.width)}px`,
  }
}

/* 点 trigger / 面板之外 → 关闭（面板 Teleport 到 body，须同时排除两者） */
function onDocDown(e) {
  if (!open.value) return
  if (wrapRef.value && wrapRef.value.contains(e.target)) return
  if (panelRef.value && panelRef.value.contains(e.target)) return
  open.value = false
}
onMounted(() => document.addEventListener('mousedown', onDocDown, true))
onBeforeUnmount(() => document.removeEventListener('mousedown', onDocDown, true))
</script>
