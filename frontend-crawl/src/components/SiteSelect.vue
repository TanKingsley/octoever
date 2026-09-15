<!-- 站点选择自定义下拉（SourceFormModal 三处站点下拉统一替换原生 <select>）。
     原生 select 的弹出列表由 OS 渲染，在玻璃主题下文字灰、行灰、未选整框像禁用均不可控；
     本组件自绘列表（颜色走 --c-token，浅/深主题一致），并用 Teleport 到 body + fixed 定位，
     绕开 .form-card{overflow:hidden} 裁剪。样式全部在 crawl.css（.ssel-*），本文件不内联样式。

     v0.86 面板**限高 + 顶部搜索**（用户报「站点一多就选不到，不要这么长去展示」）：
     ① 旧实现把算出来的 panelH(≤240) **只用于判断向上/向下弹**，从没写进 panelStyle，而
        .ssel-panel 本身也没有 max-height —— 站点一多，面板从触发器一路铺到视口之外；它是
        fixed，页面滚动带不动它，于是底下的站点**既滚不到也点不到**（用户看到的就是「一长条
        列表」）。现在按**视口该侧剩余空间**算出 maxHeight 写进 panelStyle，面板内部滚动。
     ② 顺带加搜索（按名称 + 域名过滤）：站点几十个时滚动翻找仍然累，打两个字才是出路。
        搜索框**常驻顶部**（面板改 flex 列、只有列表区滚），不做「站点少就不显示」的条件显隐
        —— 同一控件时而出现时而不出现比多余更让人困惑。
     键盘只做 Esc 关闭 + Enter 选中首个匹配（这两条是打了字之后的自然期待）；↑/↓ 移动高亮
     刻意不做 —— 有搜索框后它的价值大减，而半吊子的高亮态反而要多一套状态与滚动跟随。 -->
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
        <div class="ssel-search">
          <input ref="searchRef" v-model="q" class="ssel-search-inp" type="text" spellcheck="false"
                 role="combobox" :aria-label="searchPlaceholder" :placeholder="searchPlaceholder"
                 @keydown.esc="open = false" @keydown.enter.prevent="chooseFirst" />
        </div>
        <div class="ssel-list">
          <button v-for="o in shown" :key="o.id" type="button" role="option"
                  class="ssel-item" :class="{ selected: o.id === modelValue }"
                  :aria-selected="o.id === modelValue" @mousedown.prevent @click="choose(o)">
            <span class="ssel-i-name">{{ o.name }}</span>
            <span class="ssel-i-domain">{{ o.domain }}</span>
            <span v-if="o.id === modelValue" class="ssel-i-check" v-html="app.icons.check"></span>
          </button>
          <!-- 两种「空」必须分开说：站点本来就一个都没有（去站点档案建）vs 筛没了（改搜索词）——
               合成一句话会让用户对着「暂无可用站点」去建一个其实已经存在的站点。 -->
          <div v-if="!shown.length" class="ssel-empty">{{ options.length ? '没有匹配的站点' : emptyText }}</div>
        </div>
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
  searchPlaceholder: { type: String, default: '输入站点名或域名筛选' },
  emptyText: { type: String, default: '暂无可用站点 —— 请先到「站点档案」创建站点' },
})
const emit = defineEmits(['update:modelValue', 'pick'])

const app = useAppStore()
const wrapRef = ref(null)
const panelRef = ref(null)
const searchRef = ref(null)
const open = ref(false)
const panelStyle = ref({})
const q = ref('')

const sel = computed(() => props.options.find(o => o.id === props.modelValue) || null)
/* 过滤口径：名称 + 域名拼成一个串做**大小写不敏感的子串**匹配。
   不做分词/拼音/模糊——站点数在几十到几百量级，子串足够，且行为可预测（用户敲什么就找什么）。 */
const shown = computed(() => {
  const kw = q.value.trim().toLowerCase()
  if (!kw) return props.options
  return props.options.filter(o => `${o.name || ''} ${o.domain || ''}`.toLowerCase().includes(kw))
})

const _MAX_H = 320   // 面板高度上限 ≈ 8 行 + 搜索框，再多就该用搜索而不是滚动翻找
const _MIN_H = 160   // 下限：可用空间再小也保证能看见几行（否则限高反而把面板压成一条缝）

async function openPanel() {
  open.value = true
  q.value = ''       // 每次打开清空过滤词 —— 否则上次筛剩的结果会被读成「站点没了」
  await nextTick()
  const el = wrapRef.value
  if (!el) return
  const r = el.getBoundingClientRect()
  // Teleport 到 body → fixed 相对视口；打开瞬间量好 trigger 位置。贴近底部自动向上弹。
  const rows = props.options.length
  const want = rows ? Math.min(_MAX_H, 12 + rows * 34 + 8) : _MIN_H
  const below = window.innerHeight - r.bottom - 8
  const above = r.top - 8
  const up = below < want && above > below
  // maxHeight 取**该侧真实剩余空间**并钳在 [_MIN_H,_MAX_H]：这一条才是「站点多了选不到」的解药，
  // 旧代码算了高度却只拿它判上/下，从没写进 panelStyle（面板无上限 → 一路铺到视口外）。
  const maxH = Math.max(_MIN_H, Math.min(_MAX_H, up ? above : below))
  panelStyle.value = {
    left: `${r.left}px`,
    top: up ? `${Math.max(8, r.top - maxH - 6)}px` : `${r.bottom + 4}px`,
    width: `${Math.max(200, r.width)}px`,
    maxHeight: `${maxH}px`,
  }
  await nextTick()
  searchRef.value?.focus()   // 打开即可打字，不必再点一次
  // 打开即定位到当前选中项：站点多时它常在滚动区之外，用户会以为「没选中/选丢了」
  panelRef.value?.querySelector('.ssel-item.selected')?.scrollIntoView({ block: 'nearest' })
}
function toggle() { open.value ? (open.value = false) : openPanel() }
function choose(o) {
  emit('update:modelValue', o.id)
  emit('pick', o)   // 父（快捷模式）借此置 link_mode=linked 并同步域名（= 原生 onQuickSite 语义）
  open.value = false
}
function chooseFirst() { if (shown.value.length) choose(shown.value[0]) }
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
