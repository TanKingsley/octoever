<template>
  <div class="wb-node" role="button" tabindex="0" :aria-label="name"
       @click="href && go(href)" @keyup.enter="href && go(href)">
    <div class="wb-node-top">
      <span class="wb-node-ic" :class="tone" v-html="icon"></span>
      <span class="wb-node-name">{{ name }}</span>
    </div>
    <div class="wb-node-count">{{ count }}</div>
    <div class="wb-node-pills">
      <span v-for="(p, i) in pills" :key="i" class="wb-pill" :class="p.tone">{{ p.label }}</span>
    </div>
    <div v-if="tooltip" class="wb-node-tip">{{ tooltip }}</div>
  </div>
</template>

<script setup>
import { go } from '../router.js'

defineProps({
  icon: { type: String, default: '' },
  tone: { type: String, default: 'site' },   // 'site'|'source'|'task'|'dataset'：彩色分类图标块
  name: { type: String, required: true },
  count: { type: [Number, String], default: 0 },
  pills: { type: Array, default: () => [] },   // [{ label, tone: 'ok'|'muted'|'warn'|'err'|'running' }]
  tooltip: { type: String, default: '' },
  href: { type: String, default: '' },
})
</script>
