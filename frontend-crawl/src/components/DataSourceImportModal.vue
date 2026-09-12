<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <div class="drawer drawer-form" role="dialog" aria-modal="true" aria-label="批量导入站点">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <span class="modal-title">批量导入站点</span>
          <span class="muted" style="font-size:12px">支持站点档案导出的 CSV 直接回导（全字段还原）· 或每行「名称, 域名[, 分类]」速录</span>
        </div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="drawer-body">
        <div class="form-card">
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group full">
                <label class="form-label"><span>导入内容</span></label>

                <!-- 站点档案导出 CSV 文件回导：读入下方编辑区（后端按表头自动识别全字段还原） -->
                <label class="import-drop" :class="{ has: !!fileName }">
                  <span class="import-drop-ic" v-html="app.icons.importFile"></span>
                  <span class="import-drop-tx">
                    <b>{{ fileName ? '重新选择文件' : '选择站点档案导出的 CSV 文件' }}</b>
                    <small v-if="fileName" :title="fileName">已选 {{ fileName }} · 已读入下方编辑区，可直接导入</small>
                    <small v-else>也可直接把导出的 CSV 文本粘到下方，表头自动识别、分类/主题词/启停/访问风控一并还原</small>
                  </span>
                  <input type="file" accept=".csv,.txt,text/csv,text/plain" @change="onPickFile" />
                </label>

                <textarea class="form-textarea" :class="{ 'req-invalid': !!errs.text }" data-req="import-text" rows="9" v-model="text"
                          @input="errs.text = ''" placeholder="示例（导出 CSV 表头行自带，粘全文件即可回导）：
反诈通报-省厅, https://www.gov.cn/, 政务
农业农村部官网, moa.gov.cn, 农业"></textarea>
                <div v-if="errs.text" class="field-err">{{ errs.text }}</div>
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
import { ref, reactive } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore } from '../stores/dataSources.js'
import { revealFieldError } from '../utils/fieldError.js'

const emit = defineEmits(['close'])
const app = useAppStore()
const dsStore = useDataSourceStore()

const text = ref('')
const errs = reactive({ text: '' })   // 就地错误：文案真值驱动红框/定位闪烁
const result = ref(null)
const busy = ref(false)
const fileName = ref('')              // 已选文件（无 = 纯手粘/手录模式）

function close() { emit('close') }

function onPickFile(e) {
  const file = e.target && e.target.files && e.target.files[0]
  e.target.value = ''   // 允许重复选同一文件
  if (!file) return
  fileName.value = file.name
  result.value = null
  const reader = new FileReader()
  reader.onload = () => { text.value = String(reader.result || '') }
  reader.onerror = () => { fileName.value = ''; app.t('读取文件失败', 'error') }
  reader.readAsText(file, 'utf-8')   // 表头 BOM 由后端 lstrip 处理
}

async function run() {
  if (!text.value.trim()) {
    revealFieldError(errs, 'text', '请先选择文件或填写导入内容', '[data-req="import-text"]')
    return
  }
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
