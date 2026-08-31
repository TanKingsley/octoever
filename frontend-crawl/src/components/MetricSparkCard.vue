<template>
  <div class="wb-metric" :class="riskCls" role="button" tabindex="0" :aria-label="label"
       @click="href && go(href)" @keyup.enter="href && go(href)">
    <div class="wb-metric-left">
      <div class="wb-metric-lbl">{{ label }}</div>
      <div class="wb-metric-val">{{ display }}</div>
      <div v-if="subText" class="wb-metric-sub" :class="subCls">{{ subText }}</div>
    </div>
    <div class="wb-metric-right">
      <svg class="wb-spark" width="80" height="32" viewBox="0 0 80 32" aria-hidden="true">
        <polyline v-if="sparkPoints" :points="sparkPoints" :stroke="sparkColor" fill="none"
                  stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { go } from '../router.js'

const props = defineProps({
  label: { type: String, required: true },
  value: { type: [Number, String], default: 0 },
  spark: { type: Array, default: () => [] },      // 近 7 天数值序列
  decimal: { type: Number, default: 0 },           // 小数位（成功率 1 位）
  suffix: { type: String, default: '' },           // 数值后缀，如 '%'
  na: { type: Boolean, default: false },           // 无数据占位：直接显示 —，跳过动画
  sub: { type: Object, default: null },            // { text, up: true|false|null }（null → 中性灰）
  sparkColor: { type: String, default: '' },       // 显式 sparkline 颜色；缺省按涨跌自动
  risk: { type: String, default: '' },             // '' | 'warn' | 'err'（失败数标红）
  href: { type: String, default: '' },
})

function fmtVal(n) {
  const t = Number(n) || 0
  const body = props.decimal > 0 ? t.toFixed(props.decimal) : Math.round(t).toLocaleString()
  return body + props.suffix
}

/* 数字滚动：首次挂载 800ms 从 0 到目标；reduced-motion 跳过；刷新只更新不重播 */
const display = ref('0')
const hasAnimated = ref(false)
const reduce = typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches

function countUp(target) {
  const t = Number(target) || 0
  if (reduce || hasAnimated.value) { display.value = fmtVal(t); hasAnimated.value = true; return }
  const start = performance.now(); const dur = 800
  function step(now) {
    const p = Math.min(1, (now - start) / dur)
    const eased = 1 - Math.pow(1 - p, 3)
    const cur = t * eased
    display.value = props.decimal > 0 ? cur.toFixed(props.decimal) + props.suffix
      : Math.round(cur).toLocaleString() + props.suffix
    if (p < 1) requestAnimationFrame(step)
  }
  requestAnimationFrame(step)
  hasAnimated.value = true
}

onMounted(() => { if (props.na) { display.value = '—'; hasAnimated.value = true; return } countUp(props.value) })
watch(() => props.value, v => { if (hasAnimated.value) display.value = props.na ? '—' : fmtVal(v) })

const riskCls = computed(() => props.risk ? 'risk-' + props.risk : '')

const subText = computed(() => (props.sub && props.sub.text) || '')
const subCls = computed(() => {
  const up = props.sub && props.sub.up
  if (up === null || up === undefined) return ''
  return up ? 'up' : 'down'
})

const sparkPoints = computed(() => {
  const s = props.spark.filter(v => typeof v === 'number')
  if (s.length < 2) return ''
  const min = Math.min(...s), max = Math.max(...s)
  const range = max - min || 1
  const w = 80, h = 32, pad = 3
  return s.map((v, i) => {
    const x = pad + i * (w - pad * 2) / (s.length - 1)
    const y = h - pad - (v - min) / range * (h - pad * 2)
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
})

/* 显式色优先（原型：抓取/成功 teal、增量 primary、失败 danger）；否则按涨跌自动 */
const sparkColor = computed(() => {
  if (props.sparkColor) return props.sparkColor
  const s = props.spark.filter(v => typeof v === 'number')
  if (s.length < 2) return 'var(--wb-muted)'
  return (s[s.length - 1] > s[0]) ? 'var(--c-teal)' : 'var(--wb-muted)'
})
</script>
