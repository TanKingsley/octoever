<template>
  <div class="wb-tl-item" role="button" tabindex="0"
       :aria-label="task.source_name + ' ' + statusText(task.status)"
       @click="$emit('open', task)" @keyup.enter="$emit('open', task)">
    <span class="wb-tl-dot" :class="task.status"></span>
    <span class="wb-tl-main">
      <span class="wb-tl-name" :class="{ running: task.status === 'running' }">{{ task.source_name || task.source_id }}</span>
      <span class="wb-tl-time">{{ fmt(task.started_at) }} · {{ statusText(task.status) }}</span>
    </span>
    <span class="wb-tl-result">{{ resultText }}</span>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({ task: { type: Object, required: true } })
defineEmits(['open'])

function statusText(st) {
  return st === 'running' ? '运行中' : st === 'error' ? '失败' : st === 'cancelled' ? '已终止' : '完成'
}
function fmt(s) { return s ? String(s).slice(5, 16).replace('T', ' ') : '—' }

const resultText = computed(() => {
  const t = props.task
  if (t.status === 'running') return '运行中…'
  return `抓取 ${t.fetched ?? 0} · 产出 ${t.produced ?? 0}`
})
</script>
