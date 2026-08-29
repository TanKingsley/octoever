<template>
  <section class="sec">
    <div class="sec-head">
      <h3>版本快照 <span class="count">{{ filteredVersions.length }}</span></h3>
      <select class="mini-select" v-model="fSource" title="按采集源筛选">
        <option value="">全部来源</option>
        <option v-for="s in store.sources" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
      <div class="spacer"></div>
      <button class="btn btn-ghost btn-sm" @click="store.loadVersions()"><span v-html="app.icons.refresh"></span> 刷新</button>
    </div>

    <div class="card" style="margin-bottom:0">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>版本 ID</th><th>来源</th><th>目标表</th><th>行数</th><th>快照时间</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="v in shownVersions" :key="v.id">
              <td style="font-family:var(--font-mono);color:var(--c-text-secondary)">#{{ v.id }}</td>
              <td>{{ v.source_name || '—' }}</td>
              <td style="font-family:var(--font-mono)">{{ v.target_table }}</td>
              <td style="font-variant-numeric:tabular-nums">{{ v.row_count }}</td>
              <td style="color:var(--c-text-secondary)">{{ fmt(v.snapshot_at) }}</td>
              <td>
                <div class="btn-group">
                  <button class="btn btn-ghost btn-sm" title="查看快照数据" @click="$emit('snapshot', v)"><span v-html="app.icons.eye"></span> 查看</button>
                  <button class="btn btn-ghost btn-sm" title="查看当时的源配置" @click="$emit('config', v)"><span v-html="app.icons.settings"></span> 配置</button>
                  <button v-if="store.isSuper" class="btn btn-ghost btn-sm hover-green" title="恢复到目标表" @click="restore(v)"><span v-html="app.icons.refresh"></span> 恢复</button>
                  <button v-if="store.isSuper" class="btn btn-ghost btn-sm hover-red" title="删除快照" @click="remove(v)"><span v-html="app.icons.trash"></span></button>
                </div>
              </td>
            </tr>
            <tr v-if="!filteredVersions.length">
              <td colspan="6" class="empty-state" style="padding:40px">
                暂无版本快照 —— 触发「立即抓取」或定时任务后自动生成
              </td>
            </tr>
          </tbody>
        </table>
        <!-- 查看全部（PRD：驾驶舱默认仅展示最近 10 条） -->
        <div v-if="filteredVersions.length > MAX_SHOWN" class="view-all-bar">
          <button class="btn btn-ghost btn-sm" @click="expanded = !expanded">
            {{ expanded ? '收起' : `查看全部 ${filteredVersions.length} 条 →` }}
          </button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'

defineEmits(['snapshot', 'config'])
const app = useAppStore()
const store = useSourceStore()
const fSource = ref('')

const MAX_SHOWN = 10 // PRD：驾驶舱仅展示最近 10 条
const expanded = ref(false)

const filteredVersions = computed(() =>
  fSource.value ? store.versions.filter(v => v.source_id === fSource.value) : store.versions
)
const shownVersions = computed(() =>
  expanded.value ? filteredVersions.value : filteredVersions.value.slice(0, MAX_SHOWN)
)

function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }
async function restore(v) {
  if (!confirm(`将版本 #${v.id}（${v.row_count} 行）恢复到表 ${v.target_table}？当前表数据将被覆盖。`)) return
  await store.restoreVersion(v.id)
}
async function remove(v) {
  if (!confirm(`确定删除版本快照 #${v.id}？`)) return
  await store.removeVersion(v.id)
}
</script>
