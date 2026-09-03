<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <div class="drawer drawer-form" role="dialog" aria-modal="true" aria-label="批量导入站点">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <span class="modal-title">批量导入站点</span>
          <span class="muted" style="font-size:12px">每行「名称, 域名[, 分类]」· 逗号中英文均可 · 空行 / # 注释跳过</span>
        </div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="drawer-body">
        <div class="form-card">
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group full">
                <label class="form-label"><span>导入内容</span></label>
                <textarea class="form-textarea" rows="10" v-model="text" placeholder="示例：
反诈通报-省厅, https://www.gov.cn/, 政务
农业农村部官网, moa.gov.cn, 农业"></textarea>
              </div>
            </div>
          </div>
        </div>

        <div v-if="result" class="import-result">
          <div class="kv"><span class="kv-k">新增</span><span class="kv-v mono-num">{{ result.added }}</span></div>
          <div class="kv"><span class="kv-k">跳过</span><span class="kv-v mono-num">{{ result.skipped }}</span></div>
          <div class="kv"><span class="kv-k">失败</span><span class="kv-v mono-num">{{ result.errors.length }}</span></div>
          <ul v-if="result.errors.length" class="import-errors">
            <li v-for="e in result.errors" :key="e.line">第 {{ e.line }} 行：{{ e.reason }}</li>
          </ul>
        </div>
      </div>
      <div class="drawer-foot">
        <div class="drawer-foot-nav"><span class="muted" style="font-size:11.5px">导入后可在站点档案卡片/表格批量编辑</span></div>
        <div class="drawer-foot-ops">
          <button class="btn" @click="close">取消</button>
          <button class="btn btn-primary" :disabled="busy" @click="run">
            <span v-if="busy" class="spinner"></span>
            导入
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore } from '../stores/dataSources.js'

const emit = defineEmits(['close'])
const app = useAppStore()
const dsStore = useDataSourceStore()

const text = ref('')
const result = ref(null)
const busy = ref(false)

function close() { emit('close') }

async function run() {
  if (!text.value.trim()) { app.t('请先填写导入内容', 'error'); return }
  busy.value = true
  try {
    result.value = await dsStore.batchImportSources(text.value)
  } catch (e) {
    app.t(e.message, 'error')
  } finally {
    busy.value = false
  }
}
</script>
