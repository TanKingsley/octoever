<template>
  <div class="modal-overlay" v-escape="close" @click.self="close">
    <div class="modal-box compact" role="dialog" aria-modal="true" aria-label="模板编辑">
      <div class="modal-header">
        <span class="modal-title">{{ isEdit ? '编辑模板' : '新建模板' }}</span>
        <span v-if="isEdit" class="tag status-pill" :style="editPillStyle">{{ isEditBuiltin ? '内置 · 全局预设' : '自定义' }}</span>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="modal-body modal-scroll">
        <!-- 内置 = 平台全局预设：超管编辑保存 → 对所有租户模板市场生效（全局改版），不写回代码常量 -->
        <div v-if="isEditBuiltin" class="tpl-edit-banner">
          <span class="dot"></span>正在编辑平台内置预设 —— 保存后<em>对所有租户</em>的模板市场生效（卡片会标「已改版」）；删除则该预设从全租户市场隐藏。
        </div>

        <!-- 三来源（仅新建）：内置基座 / 从采集源导入 / 复制模板 -->
        <div v-if="!isEdit" class="tpl-edit-base">
          <div class="drawer-sec" style="margin-top:0">从以下来源起手（保存为一份新模板）</div>
          <div class="form-grid" style="grid-template-columns:1fr 1fr">
            <div class="form-group">
              <label class="form-label">以内置为基座</label>
              <select class="form-select" v-model="baseId" @change="onBasePick">
                <option v-for="b in builtins" :key="b.id" :value="b.id">{{ b.name }}</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">从采集源导入结构</label>
              <select class="form-select" v-model="pickSourceId" @change="onImportSource">
                <option value="">选择现有采集源…</option>
                <option v-for="s in store.sources" :key="s.id" :value="s.id">{{ s.name }}</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">复制模板再改</label>
              <select class="form-select" v-model="pickCopyId" @change="onCopyTemplate">
                <option value="">选择内置或自定义模板…</option>
                <option v-for="t in store.templates" :key="t.id" :value="t.id">{{ t.builtin ? '' : '自定义·' }}{{ t.name }}</option>
              </select>
            </div>
            <div class="form-group" style="align-self:flex-end">
              <div class="field-note" style="color:var(--c-hint);font-size:11.5px">切换基座/导入会覆盖下方结构字段（名称与说明保留）</div>
            </div>
          </div>
        </div>

        <!-- 元数据 -->
        <div class="form-card" style="margin-top:14px">
          <div class="form-card-head"><span class="num">①</span><b>基本信息</b></div>
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group full" data-req="name">
                <label class="form-label"><span>模板名称 <span class="req">*</span></span></label>
                <input class="form-input" :class="{ 'req-invalid': !!errs.name }" data-req="name-input" v-model="form.name"
                       @input="errs.name = ''" maxlength="100" placeholder="如：政务公告-列表抓正文" />
                <div v-if="errs.name" class="field-err">{{ errs.name }}</div>
              </div>
              <div class="form-group">
                <label class="form-label">分类 <span style="color:var(--c-hint);font-weight:400">（≤24）</span></label>
                <input class="form-input" v-model="form.category" maxlength="24" placeholder="自定义" />
              </div>
              <div class="form-group">
                <label class="form-label">说明 <span style="color:var(--c-hint);font-weight:400">（≤300）</span></label>
                <input class="form-input" v-model="form.description" maxlength="300" placeholder="这个模板适合抓什么" />
              </div>
              <div class="form-group full">
                <label class="form-label">使用提示 <span style="color:var(--c-hint);font-weight:400">（≤300，显示在模板卡/表单横幅）</span></label>
                <textarea class="form-textarea" v-model="form.hint" rows="2" maxlength="300"
                          placeholder="如：种子填公告列表页；正文选不中可改内容选择器" />
              </div>
            </div>
          </div>
        </div>

        <!-- 结构字段（MVP 精简集：类型 + 解析 + 抓取基础；其余随基座保留） -->
        <div class="form-card">
          <div class="form-card-head"><span class="num">②</span><b>结构字段</b>
            <span class="muted" style="margin-left:8px;font-size:11.5px">调度 / 去向 / 告警等高级参数沿用基座，建源后再细调</span>
          </div>
          <div class="form-card-body">
            <div class="form-grid">
              <div class="form-group">
                <label class="form-label">采集源类型</label>
                <select class="form-select" v-model="form.source.type">
                  <option v-for="(l,k) in TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label chk-row" style="justify-content:flex-start">
                  <input type="checkbox" v-model="form.source.respect_robots" /> 遵守 robots.txt
                </label>
              </div>
              <div class="form-group">
                <label class="form-label">条目选择器</label>
                <input class="form-input" v-model="form.source.parse.selector" placeholder="CSS 或 XPath（// 开头）" />
              </div>
              <div class="form-group">
                <label class="form-label">内容选择器</label>
                <input class="form-input" v-model="form.source.parse.content_selector" placeholder="正文区域（空=整页兜底）" />
              </div>
              <div class="form-group full">
                <label class="form-label">分页选择器</label>
                <input class="form-input" v-model="form.source.parse.pagination" placeholder="如 a.next · index_{n-1}.html（留空=单页）" />
              </div>
              <div class="form-group">
                <label class="form-label">限速 rate/min</label>
                <input class="form-input" type="number" v-model.number="form.source.fetch.rate_per_min" min="1" />
              </div>
              <div class="form-group">
                <label class="form-label">超时（秒）</label>
                <input class="form-input" type="number" v-model.number="form.source.fetch.timeout" min="1" />
              </div>
              <div class="form-group">
                <label class="form-label">重试次数</label>
                <input class="form-input" type="number" v-model.number="form.source.fetch.retry" min="0" />
              </div>
              <div class="form-group full">
                <div class="field-note" style="color:var(--c-hint);font-size:11.5px">
                  <span v-html="app.icons.lock" style="opacity:.7;margin-right:4px;vertical-align:-2px"></span>
                  代理 / Cookies / 登录凭据与种子、授权域名、落库去向不会随模板保存（建源时按目标站点填写）
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="tpl-edit-summary" v-if="summaryText">
          <span v-html="app.icons.settings" style="opacity:.6;margin-right:5px;vertical-align:-2px"></span>{{ summaryText }}
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn btn-primary" :disabled="saving" @click="save">
          <span v-if="saving" class="spinner"></span>{{ isEdit ? '保存修改' : '保存模板' }}
        </button>
        <div class="spacer"></div>
        <button class="btn" @click="close">取消</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, TYPE_LABEL } from '../stores/sources.js'
import { revealFieldError } from '../utils/fieldError.js'
import { DEFAULT_UA } from '../ua.js'  // 默认 UA 唯一事实源（真实浏览器 UA）

const props = defineProps({
  /* isEdit = 传入 item（编辑用户模板）；null = 新建（三来源起手） */
  item: { type: Object, default: null },
})
const emit = defineEmits(['close', 'saved'])

const app = useAppStore()
const store = useSourceStore()

const isEdit = !!props.item
/* 编辑对象是平台内置全局预设（超管）：头部 pill/横幅切换为全局改版语义 */
const isEditBuiltin = computed(() => !!(props.item && props.item.builtin))
const editPillStyle = computed(() => isEditBuiltin.value
  ? { marginLeft: '8px', background: 'var(--c-surface-alt)', color: 'var(--c-text-secondary)', borderColor: 'var(--c-border)' }
  : { marginLeft: '8px', background: 'var(--c-accent-soft)', color: 'var(--c-accent)', borderColor: 'transparent' })
const errs = reactive({ name: '' })   // 就地错误：文案真值驱动红框/定位闪烁
const saving = ref(false)
const baseId = ref('gov_notice')
const pickSourceId = ref('')
const pickCopyId = ref('')

const builtins = computed(() => store.templates.filter(t => t.builtin))

const form = reactive({
  name: '', category: '', description: '', hint: '',
  source: emptySource(),
})

/* 模板预设限速默认：来自 GET /crawl/config（crawl_rate_per_min_default，config 键集中）；未加载回退 120 */
function _rateDefault() {
  const v = Number(store.crawlConfig.rate_per_min_default)
  return (Number.isFinite(v) && v >= 0) ? Math.floor(v) : 120
}

function emptySource() {
  return {
    type: 'list_page',
    parse: { selector: '', content_selector: '', pagination: '', max_pages: null },  // null = 沿基座解析（后端归一为默认）
    fetch: { rate_per_min: _rateDefault(), timeout: 15, retry: 2, render: '' },
    schedule: { type: 'daily', cron: '', hour: 8 },
    output: { conflict_strategy: 'skip' },
    drift: { enabled: false, threshold: 50, consecutive: 3, channels: [] },
    alerts: { enabled: false, channels: [] },
    respect_robots: true,
    user_agent: DEFAULT_UA,
    raw_retention_days: 7,
  }
}

/* 把任意来源（内置/用户模板/采集源）结构合入 form.source（只取模板语义字段，剥种子/域名/凭据/落库去向） */
function mergeSource(src) {
  const s = src || {}
  const F = s.fetch || {}, P = s.parse || {}, SC = s.schedule || {}
  const O = s.output || {}, DR = s.drift || {}, AL = s.alerts || {}
  const type = Object.prototype.hasOwnProperty.call(TYPE_LABEL, s.type) ? s.type : 'list_page'
  form.source.type = type
  /* 最大抓取列表页透传：作者设的非默认页数在模板编辑保存时不被打回默认
     （模板自身无输入框，创建/编辑沿用基座值即可；空/null → 后端按全局默认归一） */
  const mp = P.max_pages
  form.source.parse = {
    selector: P.selector || '', content_selector: P.content_selector || '', pagination: P.pagination || '',
    max_pages: (mp === undefined || mp === null || mp === '') ? null : mp,
  }
  form.source.fetch = {
    rate_per_min: F.rate_per_min ?? _rateDefault(), timeout: F.timeout ?? 15, retry: F.retry ?? 2, render: F.render || '',
  }
  form.source.schedule = { type: SC.type || 'daily', cron: SC.cron || '', hour: SC.hour ?? 8 }
  form.source.output = { conflict_strategy: O.conflict_strategy || 'skip' }
  form.source.drift = { enabled: !!DR.enabled, threshold: DR.threshold ?? 50, consecutive: DR.consecutive ?? 3,
                        channels: Array.isArray(DR.channels) ? DR.channels.slice() : [] }
  /* alerts：带 rules（事件规则表）整份沿基座保留，套用模板时才可按事件逐条还原；
     旧形态（无 rules）→ 只留 enabled/channels 供派生，避免落空 rules 把模板告警静默关掉。 */
  const AL_EV = ['task_failed', 'anticrawl_pause', 'quality']
  const alRules = (Array.isArray(AL.rules) && AL.rules.length
    ? AL.rules.map(r => {
        if (!r || typeof r !== 'object') return null
        const ev = String(r.event || '').trim()
        if (!AL_EV.includes(ev)) return null
        return { id: String(r.id || `alert_${ev}`).trim() || `alert_${ev}`, event: ev,
                 enabled: r.enabled === true,
                 channels: Array.isArray(r.channels) ? r.channels.map(String).filter(Boolean) : [] }
      }).filter(Boolean) : null)
  const alBase = { enabled: !!AL.enabled, channels: Array.isArray(AL.channels) ? AL.channels.slice() : [] }
  form.source.alerts = alRules ? { ...alBase, rules: alRules } : alBase
  form.source.respect_robots = s.respect_robots !== false
  form.source.user_agent = s.user_agent || DEFAULT_UA
  form.source.raw_retention_days = s.raw_retention_days ?? 7
}

function onBasePick() {
  const t = builtins.value.find(x => x.id === baseId.value) || builtins.value[0]
  if (t) mergeSource(t.source)
}

function onImportSource() {
  const s = store.sources.find(x => x.id === pickSourceId.value)
  if (!s) return
  mergeSource(s)
  pickSourceId.value = ''
}

function onCopyTemplate() {
  const t = store.templates.find(x => x.id === pickCopyId.value)
  if (!t) return
  // 复制 = 名称自动带「（副本）」+ 元数据与结构全量载入（保存为一份新模板）
  form.name = (t.name || '') + '（副本）'
  form.category = t.category || '自定义'
  form.description = t.description || ''
  form.hint = t.hint || ''
  mergeSource(t.source)
  pickCopyId.value = ''
}

const summaryText = computed(() => {
  const sc = form.source.schedule || {}
  const out = form.source.output || {}
  const drift = form.source.drift || {}
  const alerts = form.source.alerts || {}
  const sched = sc.type === 'daily' ? '每天 ' + (sc.hour ?? 8) + ' 点' : sc.type === 'cron' ? (sc.cron || 'cron 表达式') : '仅手动'
  return `沿基座保留：调度 ${sched} · 漂移监控 ${drift.enabled ? '开' : '关'} · 失败告警 ${alerts.enabled ? '开' : '关'} · 落库冲突策略 ${out.conflict_strategy || 'skip'} · 原始数据保留 ${form.source.raw_retention_days ?? 7} 天`
})

onMounted(async () => {
  if (!store.templates.length) await store.loadTemplates()
  if (!store.sources.length) store.loadSources(true)
  if (isEdit) {
    const it = props.item || {}
    form.name = it.name || ''
    form.category = it.category || ''
    form.description = it.description || ''
    form.hint = it.hint || ''
    mergeSource(it.source)
  } else {
    const t = builtins.value.find(x => x.id === 'gov_notice') || builtins.value[0]
    if (t) { baseId.value = t.id; mergeSource(t.source) }
  }
})

async function save() {
  if (!form.name.trim()) {
    revealFieldError(errs, 'name', '模板名称不能为空', '[data-req="name-input"]')
    return
  }
  saving.value = true
  try {
    const payload = {
      name: form.name.trim(),
      category: form.category.trim() || '自定义',
      description: form.description.trim(),
      hint: form.hint.trim(),
      source: {
        type: form.source.type,
        parse: { ...form.source.parse },
        fetch: { ...form.source.fetch },
        schedule: { ...form.source.schedule },
        output: { conflict_strategy: form.source.output.conflict_strategy || 'skip' },
        drift: { ...form.source.drift },
        alerts: { ...form.source.alerts },
        respect_robots: form.source.respect_robots,
        user_agent: form.source.user_agent || DEFAULT_UA,
        raw_retention_days: Number(form.source.raw_retention_days) || 7,
      },
    }
    await store.saveTemplate(payload, isEdit ? props.item.id : '')
    emit('saved')
  } catch (e) {
    app.t(e.message || '保存失败', 'error')
  } finally { saving.value = false }
}

function close() { emit('close') }
</script>
