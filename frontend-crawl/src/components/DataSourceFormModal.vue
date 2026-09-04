<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <div class="drawer drawer-form" role="dialog" aria-modal="true" :aria-label="isEdit ? '编辑站点' : '新建站点'">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <span class="modal-title">{{ isEdit ? '编辑站点' : '新建站点' }}</span>
          <span class="muted" style="font-size:12px">站点资产台账：基础信息 + 预设栏目（入口链接）</span>
        </div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>

      <!-- 两步向导 -->
      <div class="step-nav ds-wizard-nav" aria-label="创建步骤">
        <button type="button" class="step" :class="{ active: step === 1, done: step > 1 }" @click="goStep(1)">
          <span class="step-num">{{ step > 1 ? '✓' : '1' }}</span>基础信息
        </button>
        <span class="step-connector" :class="{ done: step > 1 }" aria-hidden="true"><i></i></span>
        <button type="button" class="step" :class="{ active: step === 2 }" @click="goStep(2)">
          <span class="step-num">2</span>预设栏目
        </button>
      </div>

      <div class="drawer-body">
        <!-- Step1 基础信息 -->
        <div v-show="step === 1">
          <div class="form-card">
            <div class="form-card-head"><span class="num">①</span><b>基础信息</b></div>
            <div class="form-card-body">
              <div class="form-grid">
                <div class="form-group full" data-req="ds-name">
                  <label class="form-label"><span>站点名称 <span class="req">*</span></span></label>
                  <input class="form-input" :class="{ 'req-invalid': missing.name }" v-model="form.name" placeholder="如：XX 省公安厅官网" />
                </div>
                <div class="form-group full" data-req="ds-domain">
                  <label class="form-label">
                    <span>主域名 <span class="req">*</span></span>
                    <span v-if="isEdit && linkedCount" class="sens-tag" title="存在关联采集源，主域名不可修改">已被引用</span>
                  </label>
                  <input class="form-input" :class="{ 'req-invalid': missing.domain }" :disabled="isEdit && linkedCount" v-model="form.domain"
                         placeholder="如：gov.cn 或 https://www.gov.cn/" />
                  <div class="form-hint" v-if="isEdit && linkedCount">该站点存在关联采集源，主域名不可修改（请先解除关联）</div>
                </div>
                <div class="form-group full">
                  <label class="form-label">
                    <span>附加授权域名 <span class="muted" style="font-weight:400">（可选，每行一个）</span></span>
                    <span v-if="isEdit && linkedCount" class="sens-tag" title="关联采集源存在也可随时增补/收回">关联中可改</span>
                  </label>
                  <textarea class="form-textarea" v-model="extraText" rows="2"
                            :placeholder="'如：api.' + (form.domain || '主域名') + '（JS 动态渲染 / 真实接口请求域名与主域名不一致时登记）'" />
                  <div class="form-hint">归属该站的采集源授权范围 = 主域名 + 这里的附加域名；种子/接口请求落在此范围即放行，运行期即时生效（改完无需重存采集源）。与主域名同受内网/黑名单防护。</div>
                </div>
                <div class="form-group full">
                  <!-- 启用/停用 = 玻璃开关行（与采集源抽屉「增量模式」/详情抽屉入口链接启停同款） -->
                  <div class="incr-row">
                    <label class="toggle" :title="form.enabled ? '已启用：站点可归属新建采集源' : '已停用：新建采集源不可归属'">
                      <input type="checkbox" v-model="form.enabled" />
                      <span class="slider"></span>
                    </label>
                    <div class="incr-text">
                      <b>启用站点</b>
                      <div class="field-note" style="color:var(--c-hint);font-size:11.5px">停用后：新建采集源不可归属，已有采集源可继续执行</div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div class="form-card">
            <div class="form-card-head"><span class="num">②</span><b>业务属性</b></div>
            <div class="form-card-body">
              <div class="form-grid">
                <div class="form-group" data-req="ds-category">
                  <label class="form-label"><span>业务分类 <span class="req">*</span></span></label>
                  <select class="form-select" :class="{ 'req-invalid': missing.category }" v-model="form.category">
                    <option v-for="c in CATEGORIES" :key="c" :value="c">{{ c }}</option>
                  </select>
                </div>
                <div class="form-group">
                  <label class="form-label"><span>标签</span><span class="form-hint" style="font-weight:400">逗号分隔</span></label>
                  <input class="form-input" v-model="tagsText" placeholder="如：反诈, 政务公开, 数据要闻" />
                </div>
              </div>
            </div>
          </div>

          <div class="form-card">
            <div class="form-card-head"><span class="num">③</span><b>备注</b></div>
            <div class="form-card-body">
              <div class="form-grid">
                <div class="form-group full">
                  <label class="form-label"><span>简介</span></label>
                  <textarea class="form-textarea" rows="2" v-model="form.description" placeholder="一句话介绍该站点…"></textarea>
                </div>
                <div class="form-group full">
                  <label class="form-label"><span>站点备注</span></label>
                  <textarea class="form-textarea" rows="3" v-model="form.site_remark"
                            placeholder="运维备注：账号依赖、登录方式、更新频率等…"></textarea>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- Step2 预设栏目 = 入口链接（保存时经 /urls 真实落库） -->
        <div v-show="step === 2">
          <div class="preset-editor">
            <div class="preset-editor-head">
              <span class="hint">维护该站点常用抓取入口，新建采集源时可作为种子 URL 快速复用（保存后生效）</span>
              <button class="btn btn-ghost btn-sm" @click="addLink"><span v-html="app.icons.plus"></span> 新增栏目</button>
            </div>
            <div v-if="links.length" class="preset-list">
              <div v-for="(lk, i) in links" :key="lk.key" class="preset-row">
                <span class="preset-row-idx">{{ i + 1 }}</span>
                <div class="preset-fields">
                  <div class="form-group">
                    <!-- v0.35 只读血缘徽标：编辑带 lineage 的入口链接时提示关联模板（此编辑器不提供模板下拉，见站点详情抽屉） -->
                    <label class="form-label"><span>种子 URL <span class="req">*</span></span>
                      <span v-if="urlTplInfo(lk)" class="tag" :style="tplBadgeStyle(urlTplInfo(lk).builtin)"
                            :title="'关联模板：' + urlTplInfo(lk).name">{{ urlTplInfo(lk).builtin ? '内置' : '模板' }}·{{ urlTplInfo(lk).name }}</span>
                    </label>
                    <input class="form-input" :class="{ 'req-invalid': badSeedRow === i }" :data-req="'ds-seed-' + i"
                           v-model="lk.url" placeholder="如 /xxgk/tzgg 或完整 URL" />
                  </div>
                  <div class="form-group">
                    <label class="form-label"><span>栏目名称</span></label>
                    <input class="form-input" v-model="lk.url_desc" placeholder="如：通知公告" />
                  </div>
                  <div class="form-group">
                    <label class="form-label"><span>类型</span></label>
                    <select class="form-select" v-model="lk.url_type">
                      <option v-for="(label, key) in URL_TYPE_LABEL" :key="key" :value="key">{{ label }}</option>
                    </select>
                  </div>
                  <div class="form-group">
                    <label class="chk-row"><input type="checkbox" v-model="lk.enabled" /> 启用</label>
                  </div>
                </div>
                <button class="btn btn-ghost btn-icon hover-red" title="删除栏目" aria-label="删除栏目" @click="removeLink(i)"><span v-html="app.icons.trash"></span></button>
              </div>
            </div>
            <div v-else class="preset-empty">
              <div class="icon" v-html="app.icons.link"></div>
              <p>暂无预设栏目</p>
              <p class="muted">点击「新增栏目」添加入口链接，或跳过此步直接保存</p>
            </div>
          </div>
        </div>
      </div>

      <div class="drawer-foot">
        <div class="drawer-foot-nav">
          <span class="muted" style="font-size:11.5px">第 {{ step }} 步 / 共 2 步 · {{ step === 1 ? '填写站点基础信息' : '维护预设栏目（可选）' }}</span>
        </div>
        <div class="drawer-foot-ops">
          <button class="btn" :disabled="saving" @click="close">取消</button>
          <button v-if="step === 2" class="btn" :disabled="saving" @click="prev">上一步</button>
          <button class="btn btn-primary" :disabled="saving" @click="next">
            <span v-if="saving" class="spinner"></span>{{ step === 2 ? (isEdit ? '保存' : '创建') : '下一步' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore, CATEGORIES, URL_TYPE_LABEL } from '../stores/dataSources.js'
import { useSourceStore } from '../stores/sources.js'
import { useConfirmStore } from '../stores/confirm.js'

const props = defineProps({ ds: { type: Object, default: null } })
const emit = defineEmits(['close', 'saved'])
const app = useAppStore()
const dsStore = useDataSourceStore()
const srcStore = useSourceStore()  // v0.35 血缘徽标读模板目录
const confirm = useConfirmStore()

const isEdit = computed(() => !!(props.ds && props.ds.id))
const linkedCount = computed(() => (props.ds && props.ds.linked_source_count) || 0)
const form = ref(blank())
const tagsText = ref('')
const extraText = ref('')      // 附加授权域名（每行一个 ↔ form.extra_domains 数组双向同步）
const links = ref([])          // 预设栏目（入口链接）：{ key, id?, url, url_desc, url_type, enabled }
const step = ref(1)
const saving = ref(false)      // A5 防双击：保存中禁用提交按钮
const dirty = ref(false)
const hydrated = ref(false)    // 首次回填完成前不判定 dirty（避免打开即弹「放弃编辑」）
const missing = ref({ name: false, domain: false, category: false })  // 必填红框：与采集源表单同款（无 toast）
const badSeedRow = ref(null)                                          // 预设栏目中首个未填「种子 URL」的行下标
let linkSeq = 0

function blank() {
  return { name: '', domain: '', category: '其他', tags: [], extra_domains: [], description: '', site_remark: '', enabled: true }
}

function reset() {
  const d = props.ds
  if (d && d.id) {
    form.value = {
      name: d.name || '', domain: d.domain || '', category: d.category || '其他',
      tags: (d.tags || []).slice(), extra_domains: (d.extra_domains || []).slice(),
      description: d.description || '',
      site_remark: d.site_remark || '', enabled: !!d.enabled,
    }
    tagsText.value = form.value.tags.join(', ')
    extraText.value = form.value.extra_domains.join('\n')
    links.value = (d.urls || []).map(u => ({
      key: 'lk_' + (++linkSeq), id: u.id, url: u.url || '', url_desc: u.url_desc || '',
      url_type: u.url_type || 'list', enabled: u.enabled !== false,
      template_id: (u.template_id || '').trim(), remark: (u.remark || '').trim(),  // v0.35 双键回填防抹除
    }))
  } else {
    form.value = blank()
    tagsText.value = ''
    extraText.value = ''
    links.value = []
  }
  missing.value = { name: false, domain: false, category: false }
  badSeedRow.value = null
  step.value = 1
}
watch(() => props.ds, () => {
  reset()
  nextTick(() => { hydrated.value = true })
}, { immediate: true })

/* 标签输入「逗号分隔」↔ 数组双向同步 */
watch(tagsText, v => {
  form.value.tags = v.split(/[,，]/).map(s => s.trim()).filter(Boolean)
})

/* 附加授权域名「每行一个」↔ 数组双向同步（归一化去重/剔主域交后端做，前端只分拆去空） */
watch(extraText, v => {
  form.value.extra_domains = (v || '').split(/\n+/).map(s => s.trim()).filter(Boolean)
})

/* 表单/链接任一变化即标记未保存（回填期除外） */
watch([form, links], () => { if (hydrated.value) dirty.value = true }, { deep: true })

function addLink() {
  links.value.push({ key: 'lk_' + (++linkSeq), id: '', url: '', url_desc: '', url_type: 'list', enabled: true, template_id: '', remark: '' })
}
function removeLink(i) { links.value.splice(i, 1) }

/* v0.35 只读血缘徽标：查模板目录（缺失时后端下拉也有同名兜底）；目录加载完成后响应式自动补显 */
function urlTplInfo(u) { return (u && u.template_id) ? srcStore.templateInfo(u.template_id) : null }
function tplBadgeStyle(builtin) {
  return builtin
    ? { marginLeft: '8px', background: 'var(--c-accent-soft)', color: 'var(--c-accent)', borderColor: 'transparent' }
    : { marginLeft: '8px', background: 'var(--c-success-light)', color: 'var(--c-success)', borderColor: 'transparent' }
}
onMounted(() => { if (!srcStore.templates.length) srcStore.loadTemplates() })

function validateStep1() {
  missing.value.name = !form.value.name.trim()
  missing.value.domain = !form.value.domain.trim()
  missing.value.category = !form.value.category
  const order = [['name', 'ds-name'], ['domain', 'ds-domain'], ['category', 'ds-category']]
  const hit = order.find(([k]) => missing.value[k])
  if (!hit) return true
  focusReq(hit[1])
  return false
}
function validateSeedRows() {
  const idx = links.value.findIndex(l => !(l.url || '').trim())
  if (idx < 0) { badSeedRow.value = null; return true }
  badSeedRow.value = idx
  focusReq('ds-seed-' + idx)
  return false
}
function focusReq(dataReq) {
  const el = document.querySelector(`[data-req="${dataReq}"]`)
  if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
}
/* 填上即消除对应高亮（与采集源表单 missing 清除同款） */
watch(() => form.value.name, v => { if (v.trim()) missing.value.name = false })
watch(() => form.value.domain, v => { if (v.trim()) missing.value.domain = false })
watch(() => form.value.category, v => { if (v) missing.value.category = false })
watch(links, () => {
  if (badSeedRow.value != null) {
    const row = links.value[badSeedRow.value]
    if (!row || (row.url || '').trim()) badSeedRow.value = null
  }
}, { deep: true })

function goStep(n) {
  if (n === 2 && step.value === 1 && !validateStep1()) return
  step.value = n
}
function prev() { if (step.value > 1) step.value-- }
function next() {
  if (step.value === 1) { if (validateStep1()) step.value = 2 }
  else submit()
}

async function close() {
  if (dirty.value) {
    const ok = await confirm.ask({
      title: '确认放弃编辑？',
      message: '当前表单存在未保存的配置内容，关闭后将丢失已填写的信息，确定要放弃吗？',
      confirmText: '确认放弃',
    })
    if (!ok) return
  }
  emit('close')
}

async function submit() {
  if (!validateStep1()) return
  if (!validateSeedRows()) return
  saving.value = true
  try {
    const payload = { ...form.value }
    const existing = isEdit.value ? (props.ds.urls || []) : []
    const saved = await dsStore.saveDataSource(payload, isEdit.value ? props.ds.id : '')
    const id = saved && saved.id ? saved.id : props.ds.id
    const failures = await dsStore.syncUrls(id, links.value, existing)
    if (failures.length) {
      app.t(`站点已保存，${failures.length} 条入口链接未生效（${failures[0].reason}）`, 'warning')
    }
    emit('saved')
  } catch (e) { app.t(e.message, 'error') }
  finally { saving.value = false }
}
</script>
