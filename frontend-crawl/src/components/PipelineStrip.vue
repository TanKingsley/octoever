<template>
  <!-- 四阶段均为实时采集管线（全空间汇总），非某单个采集源 → 底部有口径说明 -->
  <div class="pipeline" title="实时采集管线 · 当前为全部采集源汇总">
    <div v-for="s in steps" :key="s.name" class="pipe-step active">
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

const steps = computed(() => [
  { icon: app.icons.database, name: '采集 Crawl', desc: `${store.kpis.total} 个采集源 · ${store.kpis.enabled} 个启用` },
  { icon: app.icons.filter, name: '解析 Parse', desc: `累计产出 ${store.runItems} 条（去重后）` },
  { icon: app.icons.settings, name: '结构化 Structure', desc: `跨源去重 ${store.dedupTotal} 条` },
  { icon: app.icons.download, name: '入库 Store', desc: `快照 ${store.versionStats.count} 个 · 落库 ${store.versionStats.rows} 行` },
])
</script>
