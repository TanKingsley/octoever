<template>
  <div class="wb-ring">
    <svg width="72" height="72" viewBox="0 0 72 72" aria-hidden="true">
      <circle cx="36" cy="36" r="30" fill="none" :stroke="track" stroke-width="6"/>
      <circle v-if="pct !== null && !isNaN(pct)" cx="36" cy="36" r="30" fill="none" :stroke="color" stroke-width="6"
              stroke-linecap="round" :stroke-dasharray="circ" :stroke-dashoffset="off"
              transform="rotate(-90 36 36)" style="transition:stroke-dashoffset .3s"/>
      <text x="36" y="41" text-anchor="middle" :fill="pct === null || isNaN(pct) ? 'var(--wb-muted)' : color"
            font-size="15" font-weight="700" style="font-variant-numeric:tabular-nums">{{ labelText }}</text>
    </svg>
    <div class="ring-lbl">{{ label }}</div>
    <div class="ring-sub">{{ sub }}</div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  pct: { type: Number, default: null },         // null → 无数据/未启用，环置灰
  label: { type: String, required: true },
  valueText: { type: String, default: '' },     // 环心文案（默认 pct%）
  sub: { type: String, default: '' },
  color: { type: String, default: 'var(--c-primary)' },
})

const C = 2 * Math.PI * 30
const circ = computed(() => String(C))
const off = computed(() => {
  if (props.pct === null || isNaN(props.pct)) return 0
  return String(C * (1 - Math.max(0, Math.min(100, props.pct)) / 100))
})
const track = 'var(--c-bg-soft)'
const labelText = computed(() => {
  if (props.valueText) return props.valueText
  if (props.pct === null || isNaN(props.pct)) return '--'
  return Math.round(props.pct) + '%'
})
</script>
