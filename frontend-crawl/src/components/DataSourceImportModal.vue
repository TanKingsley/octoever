<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <div class="drawer drawer-form" role="dialog" aria-modal="true" aria-label="批量导入站点">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <span class="modal-title">批量导入站点</span>
          <span class="muted" style="font-size:12px">选「批量导出」出的那个 zip ⇒ 站点与入口链接一次还原 · 也可回导 CSV 或每行「名称, 域名[, 分类]」速录</span>
        </div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="drawer-body">
        <div class="form-card">
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group full">
                <label class="form-label"><span>导入内容</span></label>

                <!-- 归档包（zip）：整包交给后端一次导入；CSV/TXT：读入下方编辑区（后端按表头自动识别全字段还原） -->
                <label class="import-drop" :class="{ has: !!fileName }">
                  <span class="import-drop-ic" v-html="app.icons.importFile"></span>
                  <span class="import-drop-tx">
                    <b>{{ fileName ? '重新选择文件' : '选择「批量导出」出的 zip，或站点档案导出的 CSV' }}</b>
                    <template v-if="zipFile">
                      <small title="fileName">已选 {{ fileName }} · 将按归档包导入（站点 + 入口链接），下方文本不参与</small>
                    </template>
                    <template v-else-if="fileName">
                      <small title="fileName">已选 {{ fileName }} · 已读入下方编辑区，可直接导入</small>
                    </template>
                    <small v-else>zip = 站点 + 入口链接一次导入；CSV 文本可粘到下方，表头自动识别、分类/主题词/启停/访问风控一并还原</small>
                  </span>
                  <input type="file" accept=".zip,.csv,.txt,application/zip,text/csv,text/plain" @change="onPickFile" />
                </label>

                <textarea class="form-textarea" :class="{ 'req-invalid': !!errs.text }" data-req="import-text" rows="9" v-model="text"
                          :disabled="!!zipFile"
                          @input="errs.text = ''" placeholder="示例（导出 CSV 表头行自带，粘全文件即可回导）：
反诈通报-省厅, https://www.gov.cn/, 政务
农业农村部官网, moa.gov.cn, 农业"></textarea>
                <div v-if="errs.text" class="field-err">{{ errs.text }}</div>
              </div>
            </div>
          </div>
        </div>

        <div v-if="result" class="import-result">
          <div class="kv"><span class="kv-k">新增站点</span><span class="kv-v mono-num">{{ result.added }}</span></div>
          <!-- 「跳过」= 表头行 + 已存在的站点行（后端两套导入同一口径）。归档包两组计数分列，
               否则一个「跳过 2」看不出说的是站点还是入口链接。 -->
          <div class="kv"><span class="kv-k">跳过{{ hasUrls ? '站点' : '' }}</span><span class="kv-v mono-num">{{ result.skipped }}</span></div>
          <!-- 归档包才有这两行：入口链接是**并入已有站点**的，与站点计数不是一回事 -->
          <div v-if="hasUrls" class="kv"><span class="kv-k">新增入口链接</span><span class="kv-v mono-num">{{ result.urls_added }}</span></div>
          <div v-if="hasUrls" class="kv"><span class="kv-k">跳过入口链接</span><span class="kv-v mono-num">{{ result.urls_skipped }}</span></div>
          <div class="kv"><span class="kv-k">失败</span><span class="kv-v mono-num">{{ result.errors.length }}</span></div>
          <ul v-if="result.errors.length" class="import-errors">
            <li v-for="(e, i) in result.errors" :key="i">{{ loc(e) }}：{{ e.reason }}</li>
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
import { ref, reactive, computed } from 'vue'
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
const zipFile = ref(null)             // 选中的归档包（非空 = 走 importArchive，编辑区不参与）

/* 归档包的结果比 CS 文本多一对计数（入口链接是并入已有站点的，与站点新增数不是一回事）。
   判据取响应字段而不是「是不是 zip 文件」—— 后端才是权威，前端别自己复述一遍语义。 */
const hasUrls = computed(() => !!result.value && ('urls_added' in result.value))

function close() { emit('close') }

/* 失败行的位置：归档包的两张表各报各的（error 带 `file`），纯文本路径没有 file。 */
function loc(e) {
  return e && e.file ? `${e.file} 第 ${e.line} 行` : `第 ${e && e.line} 行`
}

function onPickFile(e) {
  const file = e.target && e.target.files && e.target.files[0]
  e.target.value = ''   // 允许重复选同一文件
  if (!file) return
  fileName.value = file.name
  result.value = null
  errs.text = ''
  // 归档包：**不读进编辑区**（它是二进制，读成文本只会得到一堆乱码）；
  // 判据用文件名后缀 —— 后端两道闸（不是 zip / 没有 sites.csv）会把给错的东西说清楚。
  if (/\.zip$/i.test(file.name) || file.type === 'application/zip') {
    zipFile.value = file
    text.value = ''
    return
  }
  zipFile.value = null
  const reader = new FileReader()
  reader.onload = () => { text.value = String(reader.result || '') }
  reader.onerror = () => { fileName.value = ''; app.t('读取文件失败', 'error') }
  reader.readAsText(file, 'utf-8')   // 表头 BOM 由后端 lstrip 处理
}

async function run() {
  if (!zipFile.value && !text.value.trim()) {
    revealFieldError(errs, 'text', '请先选择文件或填写导入内容', '[data-req="import-text"]')
    return
  }
  busy.value = true
  try {
    result.value = zipFile.value
      ? await dsStore.importArchive(zipFile.value)
      : await dsStore.batchImportSources(text.value)
  } catch (e) {
    app.t(e.message, 'error')
  } finally {
    busy.value = false
  }
}
</script>
