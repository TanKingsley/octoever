<template>
  <!-- 流转资产圆形节点（流转资产.html 定稿）：径向渐变玻璃球 + 白边 outline + 左右发光白点 -->
  <div class="node" :class="[nodeClass, { 'node-start': first, 'node-end': last }]"
       role="button" tabindex="0" :aria-label="label"
       @click="href && go(href)" @keyup.enter="href && go(href)">
    <div class="node-count">{{ Number(count).toLocaleString() }}</div>
    <div class="node-label">{{ label }}</div>
    <div v-if="caption" class="node-caption">{{ caption }}</div>
  </div>
</template>

<script setup>
import { go } from '../router.js'

defineProps({
  nodeClass: { type: String, default: '' },
  label: { type: String, required: true },
  count: { type: [Number, String], default: 0 },
  caption: { type: String, default: '' },
  href: { type: String, default: '' },
  first: { type: Boolean, default: false },
  last: { type: Boolean, default: false },
})
</script>
