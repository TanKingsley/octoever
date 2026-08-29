<template>
  <div>
    <section class="sec">
      <div class="sec-head">
        <h3>抓取任务 <span class="count">{{ store.runStates.length }}</span></h3>
        <span class="hint">会话内运行记录（进程内存态）</span>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="store.loading" @click="store.loadSources()">
          <span v-if="store.loading" class="spinner"></span>
          <span v-else v-html="app.icons.refresh"></span>
          刷新
        </button>
      </div>

      <div class="notice">
        <span v-html="app.icons.alert" style="color:var(--c-warning)"></span>
        <span>任务记录目前为<strong>进程内存态</strong>（重启服务即清空）；后端任务表 <code>crawl_runs</code> 持久化、失败 URL 明细、重试入口待接入。前端表格列已按落库后的模型预留。</span>
      </div>

      <div class="card" style="margin-bottom:0">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>采集源</th><th>状态</th><th>开始时间</th><th>结束时间</th><th>抓取</th><th>产出</th><th>错误信息</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="t in store.runStates" :key="t.source_id + t.started_at" style="cursor:pointer"
                  @click="go('/sources/' + t.source_id)">
                <td><b>{{ t.source_name }}</b></td>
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
                <td class="muted err" :title="t.error">{{ t.error || '—' }}</td>
              </tr>
              <tr v-if="!store.runStates.length">
                <td colspan="7" class="empty-state" style="padding:40px">
                  <div class="icon" v-html="app.icons.history"></div>
                  <h3>尚无抓取任务</h3>
                  <p>在「采集源管理」或「驾驶舱」中对已启用采集源触发「立即抓取」后，运行记录会出现在这里。</p>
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
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { go } from '../router.js'

const app = useAppStore()
const store = useSourceStore()
function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }
</script>
