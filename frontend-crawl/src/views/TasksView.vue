<template>
  <div>
    <section class="sec">
      <div class="sec-head">
        <h3>抓取任务 <span class="count">{{ filteredRuns.length }}<template v-if="store.runsFilter"> / {{ store.runs.length }}</template></span></h3>
        <span class="hint">crawl_runs 持久化任务记录（立即抓取 / 定时调度）</span>
        <span v-if="filterSource" class="filter-chip" :title="'仅看采集源：' + filterSource.name">
          <span v-html="app.icons.history" style="opacity:.8"></span>
          仅看：{{ filterSource.name }}
          <button class="chip-x" @click="store.runsFilter = ''" title="清除过滤">×</button>
        </span>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="store.loading" @click="loadAll">
          <span v-if="store.loading" class="spinner"></span>
          <span v-else v-html="app.icons.refresh"></span>
          刷新
        </button>
      </div>

      <div class="card" style="margin-bottom:0">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>采集源</th>
                <th>触发</th>
                <th>状态</th>
                <th>开始时间</th>
                <th>结束时间</th>
                <th>抓取</th>
                <th>产出</th>
                <th>落库表</th>
                <th>错误信息</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="t in filteredRuns" :key="t.id" style="cursor:pointer"
                  @click="go('/sources/' + t.source_id)">
                <td><b>{{ t.source_name }}</b></td>
                <td class="muted">{{ t.trigger === 'schedule' ? '定时' : '手动' }}</td>
                <td>
                  <span class="task-status" :class="'ts-' + t.status">
                    <span v-if="t.status==='running'" class="spinner"></span>
                    {{ t.status === 'running' ? '运行中' : (t.status === 'error' ? '失败' : '完成') }}
                  </span>
                </td>
                <td class="muted">{{ fmt(t.started_at) }}</td>
                <td class="muted">{{ fmt(t.finished_at) }}</td>
                <td style="font-variant-numeric:tabular-nums">{{ t.fetched }}</td>
                <td style="font-variant-numeric:tabular-nums">{{ t.produced }}</td>
                <td class="muted mono" :title="'数据源: ' + (t.datasource_id || '空间默认库')">{{ t.target_table || '—' }}</td>
                <td class="muted err" :title="t.error">{{ t.error || '—' }}</td>
              </tr>
              <tr v-if="!filteredRuns.length">
                <td colspan="9" class="empty-state" style="padding:40px">
                  <div class="icon" v-html="app.icons.history"></div>
                  <h3>{{ store.runsFilter ? '该采集源暂无任务记录' : '尚无抓取任务' }}</h3>
                  <p v-if="store.runsFilter">试试清除上方过滤，或在该源卡片点「立即抓取」。<button class="btn btn-ghost btn-sm" style="margin-left:8px" @click="store.runsFilter = ''">清除过滤</button></p>
                  <p v-else>在「采集源管理」或「驾驶舱」中对已启用采集源触发「立即抓取」后，运行记录会持久化到这里。</p>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { go } from '../router.js'

const app = useAppStore()
const store = useSourceStore()

/* 卡片「运行记录」→ 驾驶舱置 runsFilter，本页按源过滤显示 */
const filterSource = computed(() =>
  store.runsFilter ? store.sources.find(s => s.id === store.runsFilter) || null : null)
const filteredRuns = computed(() =>
  store.runsFilter ? store.runs.filter(r => r.source_id === store.runsFilter) : store.runs)

async function loadAll() {
  await Promise.all([store.loadRuns(), store.loadSources()])
}

let timer = null
function startPoll() {
  stopPoll()
  timer = setInterval(async () => {
    await store.loadRuns()
    if (!store.runs.some(r => r.status === 'running')) stopPoll()
  }, 3000)
}
function stopPoll() {
  if (timer) { clearInterval(timer); timer = null }
}

onMounted(async () => {
  await loadAll()
  if (store.runs.some(r => r.status === 'running')) startPoll()
})
onUnmounted(stopPoll)

function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }
</script>
