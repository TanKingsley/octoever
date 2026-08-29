<template>
  <div class="modal-overlay" @click.self="close">
    <div class="modal-box wide">
      <div class="modal-header">
        <span class="modal-title">{{ isEdit ? '编辑采集源' : '新建采集源' }}</span>
        <button class="btn btn-ghost btn-icon" @click="close"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="modal-body modal-scroll">
        <div class="form-grid">

          <!-- 基础 -->
          <div class="form-group full">
            <label class="form-label">采集源名称 *</label>
            <input class="form-input" v-model="form.name" placeholder="如：反诈通报-省厅网站" />
          </div>
          <div class="form-group">
            <label class="form-label">采集源类型 *</label>
            <select class="form-select" v-model="form.type">
              <option v-for="(l,k) in TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">User-Agent</label>
            <input class="form-input" v-model="form.user_agent" placeholder="OctoEverDataBot/1.0" />
          </div>
          <div class="form-group full">
            <label class="form-label">种子 URL *（每行一个，http/https）</label>
            <textarea class="form-textarea" v-model="form.seeds" rows="2" placeholder="https://example.gov.cn/list" />
          </div>
          <div class="form-group full">
            <label class="form-label">授权域名 *（每行一个，仅爬取这些域名）</label>
            <textarea class="form-textarea" v-model="form.allowed_domains" rows="2" placeholder="example.gov.cn" />
          </div>
          <div class="form-group">
            <label class="form-label chk-row" style="justify-content:flex-start;margin:0">
              <input type="checkbox" v-model="form.respect_robots" /> 遵守 robots.txt
            </label>
          </div>

          <!-- 抓取反爬 -->
          <div class="form-group full" style="margin-top:6px">
            <div class="sec-head" style="margin-bottom:10px"><h3 style="font-size:13px">抓取 &amp; 反爬</h3></div>
          </div>
          <div class="form-group">
            <label class="form-label">限速 rate/min</label>
            <input class="form-input" type="number" v-model.number="form.fetch.rate_per_min" min="1" />
          </div>
          <div class="form-group">
            <label class="form-label">超时（秒）</label>
            <input class="form-input" type="number" v-model.number="form.fetch.timeout" min="1" />
          </div>
          <div class="form-group">
            <label class="form-label">重试次数</label>
            <input class="form-input" type="number" v-model.number="form.fetch.retry" min="0" />
          </div>
          <div class="form-group">
            <label class="form-label">代理地址</label>
            <input class="form-input" v-model="form.fetch.proxy" placeholder="http://host:port（留空=直连）" />
          </div>
          <div class="form-group full">
            <label class="form-label">代理池（每行一个）</label>
            <textarea class="form-textarea" v-model="form.fetch.proxies" rows="1" placeholder="http://p1:port&#10;http://p2:port" />
          </div>
          <div class="form-group">
            <label class="form-label">JS 渲染</label>
            <input class="form-input" v-model="form.fetch.render" placeholder="playwright（留空=不渲染）" />
          </div>
          <div class="form-group full">
            <label class="form-label">静态 Cookies（JSON 对象）</label>
            <textarea class="form-textarea" v-model="form.fetch.cookies" rows="2" placeholder='{"sessionid":"abc123"}' />
          </div>
          <div class="form-group">
            <label class="form-label">登录地址 URL</label>
            <input class="form-input" v-model="form.fetch.login_url" placeholder="https://…/login" />
          </div>
          <div class="form-group full">
            <label class="form-label">登录表单字段（JSON 对象）</label>
            <textarea class="form-textarea" v-model="form.fetch.login_form" rows="2" placeholder='{"username":"u","password":"p"}' />
          </div>

          <!-- 解析 -->
          <div class="form-group full" style="margin-top:6px">
            <div class="sec-head" style="margin-bottom:10px"><h3 style="font-size:13px">解析</h3></div>
          </div>
          <div class="form-group">
            <label class="form-label">条目选择器</label>
            <input class="form-input" v-model="form.parse.selector" placeholder="如 ul.list li.item" />
          </div>
          <div class="form-group">
            <label class="form-label">内容选择器</label>
            <input class="form-input" v-model="form.parse.content_selector" placeholder="如 article.main" />
          </div>
          <div class="form-group full">
            <label class="form-label">分页选择器</label>
            <input class="form-input" v-model="form.parse.pagination" placeholder="如 a.next（留空=单页）" />
          </div>
          <div class="form-group full">
            <label class="form-label">字段（每行一个，如 title / url / pub_time）</label>
            <textarea class="form-textarea" v-model="form.fields" rows="2" placeholder="title&#10;url&#10;published_at" />
          </div>
          <div class="form-group">
            <label class="form-label">关联提取配置 ID（可选）</label>
            <input class="form-input" v-model="form.extract_config_id" placeholder="ec_…（留空=按字段抽取）" />
          </div>

          <!-- 调度与入库 -->
          <div class="form-group full" style="margin-top:6px">
            <div class="sec-head" style="margin-bottom:10px"><h3 style="font-size:13px">调度 &amp; 入库</h3></div>
          </div>
          <div class="form-group">
            <label class="form-label">调度类型</label>
            <select class="form-select" v-model="form.schedule.type">
              <option value="daily">每天定时</option>
              <option value="cron">cron 表达式</option>
              <option value="manual">仅手动抓取</option>
            </select>
          </div>
          <div class="form-group" v-if="form.schedule.type === 'daily'">
            <label class="form-label">每天时刻（时）</label>
            <input class="form-input" type="number" v-model.number="form.schedule.hour" min="0" max="23" />
          </div>
          <div class="form-group" v-else-if="form.schedule.type === 'cron'">
            <label class="form-label">cron 表达式</label>
            <input class="form-input" v-model="form.schedule.cron" placeholder="0 8 * * *" />
          </div>
          <div class="form-group">
            <label class="form-label">原始数据保留（天）</label>
            <input class="form-input" type="number" v-model.number="form.raw_retention_days" min="1" />
          </div>

          <!-- 输出配置：立即抓取落库目标 -->
          <div class="form-group full" style="margin-top:6px">
            <div class="sec-head" style="margin-bottom:10px"><h3 style="font-size:13px">输出配置（落库目标）</h3></div>
          </div>
          <div class="form-group">
            <label class="form-label">目标表</label>
            <input class="form-input" v-model="form.output.target_table" placeholder="留空 = 采集源ID 自动建表" />
          </div>
          <div class="form-group">
            <label class="form-label">冲突策略</label>
            <select class="form-select" v-model="form.output.conflict_strategy">
              <option value="skip">跳过重复（幂等）</option>
              <option value="overwrite">覆盖已有</option>
              <option value="append">追加（保留重复）</option>
            </select>
          </div>
          <div class="form-group" v-if="dsOk">
            <label class="form-label">目标数据源</label>
            <select class="form-select" v-model="form.output.datasource_id">
              <option value="">空间默认库</option>
              <option v-for="d in dss" :key="d.id" :value="d.id">{{ d.name }}</option>
            </select>
          </div>
          <div class="form-group" v-else>
            <label class="form-label">目标数据源 ID</label>
            <input class="form-input" v-model="form.output.datasource_id" placeholder="ds_…（留空 = 空间默认库，自动注册可查）" />
          </div>
          <div class="form-group full">
            <label class="form-label chk-row" style="justify-content:flex-start"><input type="checkbox" v-model="form.incremental" /> 增量抓取（去重已见 URL）</label>
            <label class="form-label chk-row" style="justify-content:flex-start;margin-top:2px"><input type="checkbox" v-model="form.to_rag" /> 同步入知识库（RAG）</label>
          </div>

          <!-- 漂移告警 -->
          <div class="form-group full" style="margin-top:6px">
            <div class="sec-head" style="margin-bottom:10px"><h3 style="font-size:13px">漂移告警</h3></div>
          </div>
          <div class="form-group">
            <label class="form-label">告警渠道</label>
            <div style="display:flex;flex-wrap:wrap;gap:4px">
              <label v-for="c in CHANNELS" :key="c.k" class="chk-row"><input type="checkbox" :value="c.k" v-model="form.drift.channels" /> {{ c.l }}</label>
            </div>
          </div>
          <div class="form-group">
            <label class="form-label chk-row" style="justify-content:flex-start"><input type="checkbox" v-model="form.drift.enabled" /> 开启漂移监控</label>
          </div>
          <div class="form-group" v-if="form.drift.enabled">
            <label class="form-label">触发阈值（成功率 &lt; %）</label>
            <input class="form-input" type="number" v-model.number="form.drift.threshold" min="0" max="100" />
          </div>
          <div class="form-group" v-if="form.drift.enabled">
            <label class="form-label">连续次数</label>
            <input class="form-input" type="number" v-model.number="form.drift.consecutive" min="1" />
          </div>

        </div>
      </div>
      <div class="modal-footer">
        <button class="btn" @click="close">取消</button>
        <button class="btn btn-primary" :disabled="saving" @click="submit">
          <span v-if="saving" class="spinner"></span>
          {{ isEdit ? '保存修改' : '创建草稿' }}
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, TYPE_LABEL } from '../stores/sources.js'

const props = defineProps({ source: { type: Object, default: null } })
const emit = defineEmits(['close', 'saved'])

const app = useAppStore()
const store = useSourceStore()
const saving = ref(false)
const isEdit = !!props.source

/* 目标数据源下拉：仅管理员可访问 GET /datasources；403 回退文本输入（留空=空间默认库） */
const dss = ref([])
const dsOk = ref(false)
onMounted(async () => {
  try {
    const r = await app.api('/api/v1/datasources', { _silent: true })
    const arr = await r.json()
    if (Array.isArray(arr)) { dss.value = arr; dsOk.value = true }
  } catch (e) { dsOk.value = false }
})

const CHANNELS = [
  { k: 'email', l: '邮件' }, { k: 'webhook', l: 'Webhook' },
  { k: 'feishu', l: '飞书' }, { k: 'sms', l: '短信' },
]

function txt(v) { return (v || []).join('\n') }
function lst(s) { return String(s || '').split('\n').map(x => x.trim()).filter(Boolean) }
function safeJson(s, label) {
  try {
    const v = JSON.parse(s)
    return v && typeof v === 'object' && !Array.isArray(v) ? v : null
  } catch (e) { app.t(`${label} JSON 格式错误`, 'error'); return null }
}

function blank() {
  return {
    name: '', type: 'list_page', seeds: '', allowed_domains: '',
    respect_robots: true, user_agent: 'OctoEverDataBot/1.0',
    fetch: { rate_per_min: 30, timeout: 15, retry: 2, proxy: '', proxies: '', cookies: '', render: '', login_url: '', login_form: '' },
    parse: { selector: '', content_selector: '', pagination: '' },
    fields: '', extract_config_id: '',
    schedule: { type: 'daily', cron: '', hour: 8 },
    output: { datasource_id: '', target_table: '', conflict_strategy: 'skip' },
    incremental: true, to_rag: false, raw_retention_days: 7,
    drift: { enabled: false, threshold: 50, consecutive: 3, channels: [] },
  }
}

const form = reactive(blank())
if (isEdit) {
  const s = props.source
  const f = s.fetch || {}, p = s.parse || {}, sc = s.schedule || {}, d = s.drift || {}
  form.name = s.name || ''
  form.type = s.type || 'list_page'
  form.seeds = txt(s.seeds)
  form.allowed_domains = txt(s.allowed_domains)
  form.respect_robots = s.respect_robots !== false
  form.user_agent = s.user_agent || ''
  form.fetch = {
    rate_per_min: f.rate_per_min ?? 30, timeout: f.timeout ?? 15, retry: f.retry ?? 2,
    proxy: f.proxy || '', proxies: txt(f.proxies),
    cookies: f.cookies && Object.keys(f.cookies).length ? JSON.stringify(f.cookies, null, 2) : '',
    render: f.render || '',
    login_url: (f.login && f.login.url) || '',
    login_form: f.login && f.login.form && Object.keys(f.login.form).length ? JSON.stringify(f.login.form, null, 2) : '',
  }
  form.parse = { selector: p.selector || '', content_selector: p.content_selector || '', pagination: p.pagination || '' }
  form.fields = txt(s.fields)
  form.extract_config_id = s.extract_config_id || ''
  form.schedule = { type: sc.type || 'daily', cron: sc.cron || '', hour: sc.hour ?? 8 }
  const out = s.output || {}
  form.output = { datasource_id: out.datasource_id || '', target_table: out.target_table || '', conflict_strategy: out.conflict_strategy || 'skip' }
  form.incremental = s.incremental !== false
  form.to_rag = !!s.to_rag
  form.raw_retention_days = s.raw_retention_days ?? 7
  form.drift = { enabled: !!d.enabled, threshold: d.threshold ?? 50, consecutive: d.consecutive ?? 3, channels: d.channels || [] }
}

function close() { emit('close') }

async function submit() {
  if (!form.name.trim()) { app.t('请填写采集源名称', 'error'); return }
  if (!lst(form.seeds).length) { app.t('至少提供一个种子 URL', 'error'); return }
  if (!lst(form.allowed_domains).length) { app.t('至少填写一个授权域名', 'error'); return }

  const cookies = form.fetch.cookies.trim() ? safeJson(form.fetch.cookies, 'Cookies') : {}
  if (cookies === null) return
  const loginForm = form.fetch.login_form.trim() ? safeJson(form.fetch.login_form, '登录表单') : {}
  if (loginForm === null) return

  const payload = {
    name: form.name.trim(),
    type: form.type,
    seeds: lst(form.seeds),
    allowed_domains: lst(form.allowed_domains),
    respect_robots: form.respect_robots,
    user_agent: form.user_agent.trim() || 'OctoEverDataBot/1.0',
    fetch: {
      rate_per_min: Number(form.fetch.rate_per_min) || 30,
      timeout: Number(form.fetch.timeout) || 15,
      retry: Number(form.fetch.retry) || 0,
      proxy: form.fetch.proxy.trim(),
      proxies: lst(form.fetch.proxies),
      cookies,
      render: form.fetch.render.trim(),
      login: form.fetch.login_url.trim() ? { url: form.fetch.login_url.trim(), form: loginForm } : {},
    },
    parse: {
      selector: form.parse.selector.trim(),
      content_selector: form.parse.content_selector.trim(),
      pagination: form.parse.pagination.trim(),
    },
    fields: lst(form.fields),
    extract_config_id: form.extract_config_id.trim(),
    schedule: { type: form.schedule.type, cron: form.schedule.cron.trim(), hour: Number(form.schedule.hour) || 8 },
    output: {
      datasource_id: (form.output.datasource_id || '').trim(),
      target_table: (form.output.target_table || '').trim(),
      conflict_strategy: form.output.conflict_strategy || 'skip',
    },
    incremental: form.incremental,
    to_rag: form.to_rag,
    raw_retention_days: Number(form.raw_retention_days) || 7,
    drift: form.drift,
  }

  saving.value = true
  try {
    await store.saveSource(payload, props.source ? props.source.id : '')
    app.t(props.source ? '采集源已更新' : '采集源已创建（草稿）')
    emit('saved')
  } finally { saving.value = false }
}
</script>
