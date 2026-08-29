<template>
  <div class="pipeline">
    <div v-for="(s, i) in steps" :key="s.name" class="pipe-step" :class="{ active: i === activeIdx }">
      <div class="pipe-ic">
        <span class="pipe-dot"></span>
        <span v-html="s.icon" style="opacity:.85"></span>
        <span class="pipe-name">{{ s.name }}</span>
      </div>
      <div class="pipe-desc">{{ s.desc }}</div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'

const app = useAppStore()
const store = useSourceStore()

const activeIdx = 0 // 「采集」当前高亮——本页即采集驾驶舱

const steps = computed(() => [
  { icon: app.icons.database, name: '采集 Crawl', desc: `${store.kpis.total} 个采集源 · ${store.kpis.enabled} 个启用` },
  { icon: app.icons.filter, name: '解析 Parse', desc: '选择器抽取字段，可 JS 渲染' },
  { icon: app.icons.settings, name: '结构化 Structure', desc: '字段规范化 + 跨源去重' },
  { icon: app.icons.download, name: '入库 Store', desc: `累计产出 ${store.kpis.items} 条 · 版本快照` },
])
</script>
