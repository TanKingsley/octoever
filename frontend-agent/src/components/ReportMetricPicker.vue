<template>
  <!-- 🆕 批 B2：指标候选面板。🔴 必须 Teleport 到 body（`.rpt-view` 是滚动容器，
       面板若挂在表单里会被裁）+ `position:fixed` 视口定位（`absolute` 一样会被裁）。 -->
  <Teleport to="body">
    <div v-if="pickKey" class="rpt-pick" role="listbox" aria-label="指标候选"
         :style="{ top: pickPos.top + 'px', left: pickPos.left + 'px',
                   width: pickPos.width + 'px', maxHeight: pickPos.maxH + 'px' }">
      <div v-if="!pickOptions.length" class="rpt-pick-empty">
        {{ metricOptions.length
          ? '没有匹配的候选 —— 直接敲名字后回车也能绑（字典里没有的会被标红）'
          : '指标字典没读到 —— 直接敲名字后回车' }}
      </div>
      <!-- 🆕 2026-11-01：挂不上这个槽位的候选**标红并禁点**，原因原样写在行里。
           🔴 只标不拦是不够的：用户选完照样生成，只在正文里看到「⚠️ 缺数据」。 -->
      <button v-for="(m, i) in pickOptions" :key="m.id" type="button" class="rpt-pick-row"
              :class="{ on: i === pickIndex, bad: pickBad(m) }" role="option"
              :aria-selected="i === pickIndex" :disabled="pickBad(m)"
              @mousedown.prevent="choosePick(m)" @mouseenter="pickIndex = i">
        <span class="rpt-pick-name">{{ m.name }}</span>
        <span v-if="metricMeta(m.name)" class="rpt-pick-meta">{{ metricMeta(m.name) }}</span>
        <!-- 🔴 口径原样显示；没有就**不占行**（⛔ 写「—」） -->
        <span v-if="m.definition" class="rpt-pick-def">{{ m.definition }}</span>
        <span v-if="pickBad(m)" class="rpt-pick-bad">{{ pickChecks[m.name].reason }}</span>
      </button>
    </div>
  </Teleport>
</template>

<script setup>
/* 「指标候选浮层」—— 从 `ReportsView.vue` 拆出来的**第五块**（拆壳，2026-11-07）。
 *
 * 🔴 它是一个 **`Teleport` 到 body 的浮层**，位置由父屏的 `placePicker()` 算好后经
 * `pickPos` 传进来（滚动 / 缩放都要重算 —— 监听与重算都在父屏，这里只画）。
 * ⚠️ 之所以整块搬出来：`.rpt-pick` 的类名、`@mousedown.prevent`、"标红 + 禁点"这几条
 * 判据都按**表达式字面**钉着；搬的时候模板必须**逐字照搬**，否则判据会静默失效。
 * ⚠️ 新增/搬动这一节时**同批**把它加进 `checks/reports_struct_check.js` 的 `SOURCES`。
 */
const props = defineProps({
  /** 哪个槽位开着面板（空 = 全关）。名字必须叫 `pickKey`：判据按 `v-if="pickKey"` 找它。 */
  pickKey: { type: String, default: '' },
  /** 已过滤好的候选（父屏按草稿去重 + 取前 40 条）。 */
  pickOptions: { type: Array, default: () => [] },
  /** 槽位维度的预检结果（`{ [name]: { ok, reason } }`）。 */
  pickChecks: { type: Object, default: () => ({}) },
  /** 视口定位（父屏 `placePicker()` 写入；`fixed`，不跟着文档流走）。 */
  pickPos: { type: Object, default: () => ({ top: 0, left: 0, width: 260, maxH: 300 }) },
  /** 整本指标字典（只在空态里用来区分"没匹配"与"字典没读到"）。 */
  metricOptions: { type: Array, default: () => [] },
  /** 父屏的 `pickBad(m)` —— 只认 `ok === false`，预检没读到时⛔ 不算坏。 */
  badOf: { type: Function, default: () => false },
  /** 父屏的 `metricMeta(name)` —— 「版本 x · 责任人」小字；查不到回空串。 */
  metaOf: { type: Function, default: () => '' },
})

/** 键盘高亮的那一条；`-1` = 一条都不高亮（⛔ 别默认 0）。 */
const pickIndex = defineModel('pickIndex', { type: Number, default: -1 })

const emit = defineEmits(['choose'])

/* 🔴 两个**同名薄壳**（⛔ 别内联成 `$emit('x')` / 直接把父屏函数搬进来）：
   结构检查按 `@mousedown.prevent="choosePick(m)"` 与 `pickBad(m)` / `metricMeta(...)`
   的字面找绑定，改名或内联都会让判据落空。 */
function choosePick(m) { emit('choose', m) }
function pickBad(m) { return props.badOf(m) }
function metricMeta(name) { return props.metaOf(name) }
</script>
