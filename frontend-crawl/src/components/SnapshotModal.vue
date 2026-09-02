<template>
  <div class="modal-overlay" v-escape="close" @click.self="close">
    <div class="modal-box wide" role="dialog" aria-modal="true" aria-label="版本快照 #{{ version.id }} · {{ version.source_name }}">
      <div class="modal-header">
        <span class="modal-title">版本快照 #{{ version.id }} · {{ version.source_name }}</span>
        <div class="tabs" style="margin-left:18px">
          <button :class="['tab', view === 'data' && 'active']" @click="view = 'data'">快照数据</button>
          <button :class="['tab', view === 'config' && 'active']" @click="view = 'config'">源配置</button>
        </div>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="$emit('close')"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="modal-body">
        <div v-if="view === 'config'">
          <div class="hint" style="margin-bottom:10px">脱敏后的采集源配置快照（凭据如 cookies / login 已剥离）</div>
          <pre class="config-json" v-if="detail && detail.config && Object.keys(detail.config).length">{{ formatConfig(detail.config) }}</pre>
          <div v-else-if="loading" style="text-align:center;padding:40px"><span class="spinner" style="width:18px;height:18px"></span></div>
          <div v-else class="empty-state" style="padding:32px;text-align:center">该版本未留存源配置</div>
        </div>
        <template v-else>
        <div class="form-grid" v-if="detail">
          <div class="form-group">
            <label class="form-label">目标表</label>
            <div style="font-size:12.5px;font-family:var(--font-mono);color:var(--c-text-secondary)">{{ detail.target_table }}</div>
          </div>
          <div class="form-group">
            <label class="form-label">快照时间</label>
            <div style="font-size:12.5px;color:var(--c-text-secondary)">{{ fmt(detail.snapshot_at) }}</div>
          </div>
          <div class="form-group">
            <label class="form-label">行数</label>
            <div style="font-size:12.5px;color:var(--c-text-secondary)">{{ detail.row_count }}</div>
          </div>
          <div class="form-group">
            <label class="form-label">数据源</label>
            <div style="font-size:12.5px;color:var(--c-text-secondary)">{{ detail.datasource_id || '—' }}</div>
          </div>
        </div>

        <div class="table-wrap" v-if="detail && cols.length" style="border:1px solid var(--c-border);border-radius:8px">
          <table class="snapshot-data">
            <thead><tr><th style="min-width:40px">#</th><th v-for="c in cols" :key="c">{{ c }}</th></tr></thead>
            <tbody>
              <tr v-for="(row,i) in detail.data" :key="i">
                <td style="color:var(--c-text-muted)">{{ i + 1 }}</td>
                <td v-for="c in cols" :key="c">{{ fmtCell(row[c]) }}</td>
              </tr>
              <tr v-if="!detail.data || !detail.data.length">
                <td :colspan="cols.length + 1" class="empty-state" style="padding:32px">快照暂无数据</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else-if="loading" style="text-align:center;padding:40px"><span class="spinner" style="width:18px;height:18px"></span></div>
        </template>
      </div>
      <div class="modal-footer">
        <button class="btn btn-primary" @click="$emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'

const props = defineProps({
  version: { type: Object, required: true },
  view: { type: String, default: 'data' },
})
const emit = defineEmits(['close'])
const app = useAppStore()
/* v-escape 值在渲染期即求值，不能写 $emit('close')（会开起即关）——传 close 函数才安全 */
function close() { emit('close') }
const store = useSourceStore()

// 页签可切换：props.view 为初始值，本地 ref 覆盖
const view = ref(props.view)

const detail = ref(null)
const loading = ref(false)

const cols = computed(() => {
  const seen = []
  for (const row of (detail.value && detail.value.data) || []) {
    for (const k of Object.keys(row)) {
      if (k === 'id' || k.startsWith('_')) continue
      if (!seen.includes(k)) seen.push(k)
    }
  }
  return seen
})

function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }
function fmtCell(v) {
  if (v === null || v === undefined) return '—'
  if (typeof v === 'object') return JSON.stringify(v, null, 2)  // 对象单元格格式化换行（.snapshot-data td 换行包折）
  return String(v)
}
function formatConfig(cfg) {
  try { return JSON.stringify(cfg, null, 2) } catch { return String(cfg) }
}

onMounted(async () => {
  loading.value = true
  try { detail.value = await store.getVersionDetail(props.version.id) } finally { loading.value = false }
})
</script>
