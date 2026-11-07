<template>
  <!-- 🔴 这一屏**只负责把字节排成页面**：取字节、状态机、失败文案都在 `FilesView`。
       组件自己**不 fetch**、不持有 blob URL（`useBase64URL: true` ⇒ 图片走内嵌 data:）。
       🆕 2026-11-07：多了一个**缩放**（用户：「doc、pdf 预览显示区域有点小，而且不能放大缩小」）。
       缩放走 CSS `zoom` 而不是 `transform:scale`：`zoom` 参与布局，滚动条与"滚到底"都跟着对；
       `transform` 只是画的时候放大，内容仍按原尺寸占位 ⇒ 放大后右边一大片空白、还滚不到。 -->
  <div class="pv-docx">
    <div v-if="state === 'loading'" class="pv-docx-note">正在排版这份 Word…</div>
    <!-- 🔴 `@wheel.ctrl` 的 `.ctrl` **不是**修饰口味：不判 `ctrlKey` 的话，普通滚轮也会
         被下面那条 `.prevent` 吃掉 ⇒ 这份文档**再也滚不动**（读长文的人当场傻眼）。 -->
    <div ref="host" class="pv-docx-host" v-show="state === 'ready'"
         :style="{ '--docx-zoom': scale }" @wheel.ctrl.prevent="onWheel"></div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps({
  bytes: { type: [Uint8Array, ArrayBuffer], required: true },
  /* 🆕 2026-11-07 缩放。`zoom` 是百分比；`fit` = 「跟着栏宽走」（默认）。
     🔴 **两个都收**，而不是把"适应宽度"折成一个数字：适应值**随时会变**
     （窗口 / 栏宽一变就得重算），折成数字之后窗口一变它就停在旧值上，
     而界面上那颗「适应宽度」还亮着 —— 用户看到的比例与服务端算的不是一回事。 */
  zoom: { type: Number, default: 100 },
  fit: { type: Boolean, default: true },
})
const emit = defineEmits(['error', 'fitScale', 'zoomStep'])

const host = ref(null)
const state = ref('loading')
/* 纸张的**原始**像素宽（未缩放）与可视栏宽 —— 「适应宽度」由这两个数算出来。
   ⚠️ `natural` 只在排完之后量**一次**：缩放生效后 `offsetWidth` 量到的是缩放后的值，
   再量就会拿"放大的结果"去算比例 ⇒ 每调一次窗口比例就漂一点。 */
const natural = ref(0)
const hostW = ref(0)

const scale = computed(() => {
  if (!props.fit) return clamp(props.zoom / 100)
  if (!natural.value || !hostW.value) return 1
  // 24 = `.docx-wrapper` 左右内边距（10px 12px 那条），它也在这个缩放盒子里。
  return clamp((hostW.value - 2) / (natural.value + 24))
})

function clamp(x) {
  return Math.min(3, Math.max(0.3, Number.isFinite(x) ? x : 1))
}

/* 🔴 「这份还该不该往下渲」——用户在排版途中切到别的文件时，组件会被卸载，
   而 `renderAsync` 是异步的：不判这一下，回调会往一个**已经断开的容器**里写，
   表现是控制台一串 `Cannot read properties of null`（或者更糟：把上一份的页
   画进了这一份的框里）。 */
let alive = true
let ro = null
/* 「还没翻开」的重试次数上限：`v-show` 翻开那一帧量到 0 是正常的，但一直量到 0
   （父屏把它藏起来 / 宽度真是 0）不能无限 `requestAnimationFrame` 转下去。 */
let retry = 0

/** Ctrl+滚轮 ⇒ 交给父屏改 `zoom`（缩放状态只有一份，⛔ 别在这里另存一份比例：
 *  两边各算一个数，按钮与滚轮迟早显示成两个值）。方向只取符号 —— 触控板一次捏合
 *  会连发几十个带小数的大 `deltaY`，按数值算比例会一滑到底。 */
function onWheel(e) {
  emit('zoomStep', e.deltaY < 0 ? 1 : -1)
}

/** 量一次栏宽与纸张原始宽，并把"适应宽度"的实际百分比报给父屏（它要显示那个数）。 */
function measure() {
  if (!alive || !host.value) return
  hostW.value = host.value.clientWidth
  /* ⚠️ `v-show` 刚翻开那一瞬间量到的是 0（元素还是 `display:none`）—— 拿 0 去算会
     永远回落成 100%，也就是"适应宽度"按了没反应。等一帧再量。 */
  if (!hostW.value) { if (retry++ < 30) requestAnimationFrame(measure); return }
  retry = 0
  /* 🔴 只能挑**纸**：`querySelector('section')` 会先撞上包装层里的别的东西（页眉/页脚
     也渲染成 `<section>`），量错一张纸，比例就整份错。 */
  const sec = host.value.querySelector('section.pv-docx-page')
  if (sec) {
    /* ⚠️ 量之前把缩放置回 1：`offsetWidth` 是**布局后的**宽度，缩放一旦生效它就不再是
       纸张原宽。改完立刻读（强制同步布局），然后由 `:style` 绑定在下一帧重新盖回去。 */
    host.value.style.setProperty('--docx-zoom', '1')
    natural.value = sec.offsetWidth
    host.value.style.setProperty('--docx-zoom', String(scale.value))
  }
  emit('fitScale', Math.round(scale.value * 100))
}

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
    measure()
    /* 栏宽变了（窗口缩放 / 这一屏折成一栏）⇒ "适应宽度"要跟着重算。
       ⚠️ 观察的是**外层容器**：它由 flex 决定宽度，缩放不会改变它 ⇒ 不会自激。 */
    ro = new ResizeObserver(() => measure())
    ro.observe(host.value)
  } catch (e) {
    if (!alive) return
    /* ⚠️ 文案由**父组件**出（`docbad` 那一档），这里只把"排不出来"这件事报上去：
       两个地方各写一句，迟早一句被改、另一句没改。 */
    emit('error', (e && e.message) || '')
  }
})

onBeforeUnmount(() => {
  alive = false
  if (ro) { ro.disconnect(); ro = null }
  /* 🔴 大文档的 DOM 节点要主动放下：一个 50 页的 Word 能生成上万个元素，
     不清的话它们要等到父组件那个 `v-if` 整棵树被回收才走。 */
  if (host.value) host.value.innerHTML = ''
})
</script>
