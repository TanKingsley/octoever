<template>
  <div>
    <!-- ① KPI 一排 -->
    <KpiRow @go="go" />

    <!-- ①½ 配额：后端计数/拦截已接入（CRAWL_QUOTA_DAILY_PAGES），未启用时保持轻量提示。
         E5：quotaLoaded 前不渲染（初始 quota.enabled=false 会误显「未启用·每日无限」，加载完可能翻脸） -->
    <div v-if="quotaLoaded && !store.quota.enabled" class="quota-hint">
      <span v-html="app.icons.zap"></span> 配额：未启用 · 每日抓取量无限（默认）。设置 <code>CRAWL_QUOTA_DAILY_PAGES</code> 启用租户级每日配额。
    </div>
    <div v-else-if="quotaLoaded" class="quota-hint" :class="{ 'quota-exhausted': exhausted }">
      <span v-html="app.icons.zap"></span>
      每日配额：<b>{{ store.quota.used_today }}</b> / {{ store.quota.daily_pages }} 页
      <span class="quota-bar"><i :style="{ width: quotaPct + '%' }"></i></span>
      <!-- C5：remaining 可能为 null（后端未设上限）—— `null <= 0` 在 JS 里恒真，直接比较会误显「已用尽」 -->
      <template v-if="exhausted">今日配额已用尽 —— 新抓取将被拒绝（429），明日 0:00 重置</template>
      <template v-else-if="unlimited">今日配额无限（后端未设上限）</template>
      <template v-else>剩余 {{ store.quota.remaining }} 页</template>
    </div>

    <!-- ① 闭环联动（爬虫→抽取引擎）：超管可运行时切换，持久化 meta 库，重启不丢 -->
    <div class="quota-hint link-bar" :class="{ 'link-on': store.crawlConfig.extraction_link }">
      <span v-html="app.icons.link"></span>
      闭环联动：
      <b>{{ store.crawlConfig.extraction_link ? '已开启' : '已关闭' }}</b>
      <span class="link-desc">
        {{ store.crawlConfig.extraction_link
          ? '落库表自动注册数据源 + 入 schema，NL2SQL 可立即查询'
          : '仅落库到目标库，不自动注册数据源（爬虫板块独立运行）' }}
      </span>
      <label v-if="store.isSuper" class="toggle link-toggle"
             :title="store.crawlConfig.extraction_link ? '切换为关闭（独立模式）' : '切换为开启（接入闭环）'">
        <input type="checkbox" :checked="!!store.crawlConfig.extraction_link"
               @change="store.setExtractionLink($event.target.checked)" />
        <span class="slider"></span>
      </label>
    </div>

    <!-- E4 审批流开关：超管可运行时切换（自动审批=合规检查通过直接批准，免人工审批） -->
    <div class="quota-hint link-bar" :class="{ 'link-on': store.crawlConfig.auto_approve }">
      <span v-html="app.icons.shield"></span>
      审批流：
      <b>{{ store.crawlConfig.auto_approve ? '自动审批' : '人工审批' }}</b>
      <span class="link-desc">
        {{ store.crawlConfig.auto_approve
          ? '合规检查通过后直接置已批准，无需超管人工审批'
          : '合规检查通过后进入待审批，由超管批准启用' }}
      </span>
      <label v-if="store.isSuper" class="toggle link-toggle"
             :title="store.crawlConfig.auto_approve ? '切换为人工审批' : '切换为自动审批（免人工）'">
        <input type="checkbox" :checked="!!store.crawlConfig.auto_approve"
               @change="store.setAutoApprove($event.target.checked)" />
        <span class="slider"></span>
      </label>
    </div>

    <!-- ② 管线 -->
    <PipelineStrip />

    <!-- ③ 无采集源引导：列表/任务/审批/资源大盘各自有独立 Tab 页，驾驶舱只保留 KPI + 状态条 + 管线；
         仅当还没有任何采集源时展示一张引导卡，避免空驾驶舱没有入口 -->
    <section class="sec" v-if="!store.sources.length">
      <div class="card">
        <div class="empty-state">
          <div class="icon" v-html="app.icons.octopus"></div>
          <h3>还没有采集源</h3>
          <p>创建第一个采集源，让 OctoEver 开始为你的数据域巡航。</p>
          <div class="quick-actions" v-if="store.canEdit">
            <button class="btn btn-primary" @click="$emit('templates')"><span v-html="app.icons.plus"></span> 新建采集源</button>
            <button class="btn btn-ghost" @click="$emit('new')" title="跳过模板，直接进简单模式填 URL"><span v-html="app.icons.edit"></span> 手动新建</button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { go } from '../router.js'
import KpiRow from '../components/KpiRow.vue'
import PipelineStrip from '../components/PipelineStrip.vue'

defineEmits(['new', 'templates'])
const app = useAppStore()
const store = useSourceStore()

const quotaLoaded = computed(() => store.quotaLoaded)
const quotaPct = computed(() => {
  const cap = Number(store.quota.daily_pages) || 0
  if (!cap) return 0
  return Math.min(100, Math.round((Number(store.quota.used_today) || 0) / cap * 100))
})
const exhausted = computed(() => store.quota.remaining !== null && store.quota.remaining <= 0)
const unlimited = computed(() => store.quota.remaining === null)
</script>
