<template>
  <!-- v0.90：告警通知 / 成本管理曾搬到独立顶层页 /alerts（供爬虫、主壳、根门户统一进入）。
       v0.96：**告警通知已并回本模块侧栏**（`#/alerts`，就在「数据审校」下面），
       所以本页从那时起只剩 审核 / 调度 / 权限 三项 —— 而且**本来就该只剩这三项**：
       它们是「系统设置」flyout 的成员，告警通知不是。
       setupSplitDrag 保留 —— SettingsReview 仍用 .review-stats-divider。 -->
  <div class="main-body">
    <SettingsReview v-if="active==='review'" ref="reviewRef" />
    <SettingsSchedule v-if="active==='schedule'" ref="scheduleRef" />
    <SettingsPerm v-if="active==='perm'" ref="permRef" />
  </div>
</template>

<script setup>
import { ref, watch, onMounted, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import SettingsReview from './SettingsReview.vue'
import SettingsSchedule from './SettingsSchedule.vue'
import SettingsPerm from './SettingsPerm.vue'

const app = useAppStore()
const active = ref('review')

const reviewRef = ref(null)
const scheduleRef = ref(null)
const permRef = ref(null)

const loaderMap = {
  review: () => reviewRef.value?.loadReview?.(),
  schedule: () => scheduleRef.value?.loadSched?.(),
  perm: () => permRef.value?.loadPerm?.(),
}

function loadTab(k) {
  active.value = k
  nextTick(() => {
    const fn = loaderMap[k]
    if (fn) fn()
  })
}

watch(() => app.sysTabVersion, () => {
  if (app.activeTab === 'sys') loadTab(app.sysTab)
})

function setupSplitDrag() {
  document.addEventListener('mousedown', function(e) {
    const d = e.target.closest('.split-divider,.review-stats-divider,.cost-split-divider')
    if (!d) return
    const pane = d.parentElement
    const left = pane.querySelector('.split-left,.review-stats-left,.cost-split-left')
    const right = pane.querySelector('.split-right,.review-stats-right,.cost-split-right')
    if (!left || !right) return
    const sX = e.clientX, sL = left.offsetWidth, sR = right.offsetWidth
    function move(ev) { const dx = ev.clientX - sX; const nl = sL + dx, nr = sR - dx; if (nl < 180 || nr < 180) return; left.style.flex = '0 0 ' + nl + 'px'; right.style.flex = '0 0 ' + nr + 'px' }
    function up() { document.removeEventListener('mousemove', move); document.removeEventListener('mouseup', up) }
    document.addEventListener('mousemove', move); document.addEventListener('mouseup', up)
  })
}

onMounted(() => {
  loadTab(app.sysTab)
  setupSplitDrag()
})
</script>
