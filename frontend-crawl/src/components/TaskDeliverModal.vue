<template>
  <div class="modal-overlay" v-escape="close" @click.self="close">
    <div class="modal-box compact" role="dialog" aria-modal="true" aria-label="任务投放">
      <div class="modal-header">
        <span class="modal-title">任务投放 #{{ props.task.id }}</span>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="modal-body modal-scroll">
        <div class="kv"><span class="kv-k">采集源</span><span class="kv-v">{{ props.task.source_name || meta.source_name || '—' }}</span></div>
        <div class="kv"><span class="kv-k">产出</span><span class="kv-v mono-num">{{ meta.produced ?? props.task.produced }}</span></div>

        <!-- 已落库：只读信息 + 可继续导出文件 -->
        <template v-if="meta.landed">
          <div class="deliver-banner ok">
            <span v-html="app.icons.check" style="opacity:.8"></span>
            该任务已落库到 <b class="mono">{{ meta.target_table }}</b>（{{ meta.datasource_id || '空间默认库' }}）——无需重复推送。
          </div>
          <button v-if="meta.target_table" class="btn btn-ghost btn-sm" style="margin-top:8px"
                  @click="openInNl2sql(meta.target_table)"><span v-html="app.icons.link" style="opacity:.65"></span> 在 NL2SQL 中查询</button>
          <div class="deliver-sec">导出文件</div>
          <div class="deliver-row">
            <select class="form-select" v-model="fmt" style="max-width:220px" :disabled="exportBusy">
              <option value="csv">CSV（.csv）</option>
              <option value="xlsx">Excel（.xlsx）</option>
            </select>
            <button class="btn btn-primary btn-sm" :disabled="exportBusy || downloading" @click="download">
              <span v-if="downloading" class="spinner"></span><span v-else v-html="app.icons.download"></span>
              {{ downloading ? '导出中…' : '下载' }}
            </button>
          </div>
        </template>

        <!-- 未落库但留存的快照：可推送落库（editor）+ 导出文件 -->
        <template v-else-if="meta.retained">
          <div class="deliver-banner" v-if="meta.mode === 'none' || !meta.mode">
            <span v-html="app.icons.clock" style="opacity:.7"></span>
            本任务<b>未落库</b>，留存快照 <b>{{ meta.retained.row_count }}</b> 行（快照 #{{ meta.retained.id }}）——可推送落库，或先导出文件。
          </div>
          <div class="deliver-banner" v-else-if="meta.mode === 'file'">
            <span v-html="app.icons.download" style="opacity:.7"></span>
            本任务<b>输出到文件</b>（未落库），留存快照 <b>{{ meta.retained.row_count }}</b> 行
            <template v-if="meta.artifact && meta.artifact.exists"> · 产物文件已就绪（{{ meta.artifact.name }}）</template>
            ——可推送落库或重新导出。
          </div>

          <template v-if="store.canEdit">
            <div class="deliver-sec">推送落库 <span class="hint muted" style="font-weight:400">写入后该任务落库表列出现，可到 NL2SQL 查询 / 恢复</span></div>
            <div class="form-grid deliver-form">
              <div class="form-group" v-if="dsOk">
                <label class="form-label">目标数据库（NL2SQL）</label>
                <select class="form-select" v-model="body.datasource_id">
                  <option value="__generated__">生成数据专用库（自动创建，推荐）</option>
                  <option value="">空间默认库（业务库，会混入生成表）</option>
                  <option v-for="d in selectableDss" :key="d.id" :value="d.id">{{ d.name }}</option>
                </select>
              </div>
              <div class="form-group" v-else>
                <label class="form-label">目标数据库 ID（NL2SQL）</label>
                <input class="form-input" v-model="body.datasource_id" placeholder="ds_…（留空 = 空间默认库）" />
              </div>
              <div class="form-group">
                <label class="form-label">目标表</label>
                <input class="form-input" v-model="body.target_table" placeholder="留空 = 采集源ID 自动建表" />
              </div>
              <div class="form-group">
                <label class="form-label">冲突策略</label>
                <select class="form-select" v-model="body.conflict_strategy">
                  <option value="skip">跳过重复（幂等）</option>
                  <option value="overwrite">覆盖已有</option>
                  <option value="append">追加（保留重复）</option>
                </select>
              </div>
            </div>
            <div class="deliver-actions">
              <button class="btn btn-primary btn-sm" :disabled="pushing" @click="push">
                <span v-if="pushing" class="spinner"></span>
                <span v-else v-html="app.icons.database" style="opacity:.9"></span>
                {{ pushing ? '推送中…' : '推送落库' }}
              </button>
              <span v-if="pushedMsg" class="deliver-msg ok"><span v-html="app.icons.check"></span>{{ pushedMsg }}</span>
              <span v-else-if="pushErr" class="deliver-msg err">{{ pushErr }}</span>
            </div>
          </template>
          <div v-else class="field-note" style="color:var(--c-hint);font-size:12px">
            当前账号无编辑权限，无法推送落库；可导出文件后由管理员导入。
          </div>

          <div class="deliver-sec">导出文件</div>
          <div class="deliver-row">
            <select class="form-select" v-model="fmt" style="max-width:220px" :disabled="exportBusy">
              <option value="csv">CSV（.csv）</option>
              <option value="xlsx">Excel（.xlsx）</option>
            </select>
            <button class="btn btn-primary btn-sm" :disabled="exportBusy || downloading" @click="download">
              <span v-if="downloading" class="spinner"></span><span v-else v-html="app.icons.download"></span>
              {{ downloading ? '导出中…' : '下载' }}
            </button>
          </div>
        </template>

        <!-- 未落库且无留存：原因由后端下发（`retained_missing`，单一事实源）。
             原先这里写死一句「（可能产出为空）」—— 产出 144 行而快照写失败时那句猜测正好反了。 -->
        <div v-else class="deliver-banner err">
          <span v-html="app.icons.alert"></span>
          该任务未落库且无留存快照 —— {{ meta.retained_missing || '无可推送/导出的数据。' }}
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { saveBlob } from '../utils/download.js'

const props = defineProps({ task: { type: Object, required: true } })
const emit = defineEmits(['close', 'delivered'])
const app = useAppStore()
const store = useSourceStore()

const meta = ref({})          // GET /tasks/{id}/delivery 响应
const loading = ref(true)
const metaErr = ref('')
/* 默认落「生成数据专用库」：生成表不混进业务库（与采集源默认一致） */
const body = reactive({ datasource_id: '__generated__', target_table: '', conflict_strategy: 'skip' })
const fmt = ref('csv')        // 导出格式（拉 meta 后按 default_format 覆盖）
const pushing = ref(false)
const pushErr = ref('')
const pushedMsg = ref('')
const downloading = ref(false)

const dsOk = computed(() => store.adminDsLoaded)
/* 平台自动创建的两条（生成库本体 / 业务库自动注册行）不单列：上面已有等价的内置选项 */
const selectableDss = computed(() =>
  (store.adminDatasources || []).filter(d => !d.is_generated && !d.is_space_default))

onMounted(async () => {
  // 目标库下拉（admin 可读；403 回退手填 ds_）
  if (!store.adminDsLoaded) await store.fetchAdminDatasources()
  try {
    meta.value = await store.getDeliveryMeta(props.task.id)
    if (meta.value.default_format === 'xlsx') fmt.value = 'xlsx'
    fmt.value = fmt.value === 'xlsx' ? 'xlsx' : 'csv'
  } catch (e) {
    metaErr.value = e.message || '投放信息加载失败'
  } finally { loading.value = false }
})

async function push() {
  pushErr.value = ''
  pushedMsg.value = ''
  pushing.value = true
  try {
    const res = await store.deliverToDb(props.task.id, {
      datasource_id: (body.datasource_id || '').trim(),
      target_table: (body.target_table || '').trim(),
      conflict_strategy: body.conflict_strategy || 'skip',
    })
    pushedMsg.value = `已写入 ${res.target_table}（${res.saved} 行）`
    emit('delivered', res)
    // 刷新本 modal 的投放状态（landed=true），无需关闭即可看到落库信息
    try { meta.value = await store.getDeliveryMeta(props.task.id) } catch { /* 忽略 */ }
  } catch (e) {
    pushErr.value = e.message || '推送失败'
    app.t(pushErr.value, 'error')
  } finally { pushing.value = false }
}

async function download() {
  downloading.value = true
  try {
    const r = await store.exportRun(props.task.id, fmt.value)
    if (!r.ok) {
      let msg = '导出失败'
      try { const j = await r.json(); msg = j.detail || j.message || msg } catch { /* ignore */ }
      throw new Error(msg)
    }
    // 文件名以服务端为准：正文超长的导出会自动从 csv/xlsx 变成 zip（见 export.build_rows_export）
    await saveBlob(r, 'task_' + props.task.id + '.' + fmt.value)
  } catch (e) {
    app.t(e.message || '导出失败', 'error')
  } finally { downloading.value = false }
}

function openInNl2sql(table) {
  if (!table) return
  localStorage.setItem('nl2sql_preset_table', table)
  window.location.href = '/'
}

function close() { emit('close') }
</script>
