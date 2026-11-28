<template>
  <div class="pl-view">
    <div class="pl-head">
      <div>
        <h2 class="page-title">自动研判</h2>
        <p class="page-intro">
          按计划在后台自动跑研判，结果落在「研判驾驶舱」的运行记录里。
          <span class="tk-dim">v1 只跑不推送；执行身份是计划的创建者（列级权限 / 行级规则按 TA 的身份裁）。</span>
        </p>
      </div>
      <div class="pl-tools">
        <button class="tk-btn" :disabled="state === 'loading'" @click="load()">
          <span v-if="state === 'loading'" class="tk-spin" style="width:11px;height:11px"></span>
          <span v-else v-html="Icons.refresh"></span>
          {{ state === 'loading' ? '读取中…' : '刷新' }}
        </button>
        <button class="tk-btn primary" :disabled="plans.length >= maxPlans"
                :title="plans.length >= maxPlans ? `最多 ${maxPlans} 条计划` : ''"
                @click="openForm()">
          <span v-html="Icons.plus"></span> 新建计划
        </button>
      </div>
    </div>

    <div v-if="err" class="tk-note err pl-note">{{ err }}</div>
    <div v-if="okMsg" class="tk-note pl-note pl-note-ok">{{ okMsg }}</div>

    <div v-if="state === 'loading' && !plans.length" class="pl-empty">
      <span class="tk-spin" style="width:13px;height:13px"></span>
      <span class="pl-mute">正在读取计划…</span>
    </div>

    <!-- 🆕 2026-11-27（客户侧可用性批）：改用共用空态壳（圆盘图标 + 17px 结论 + 13px 解释）。
         原来连图标都没有，是三屏里最像"出错了"的一个。 -->
    <div v-else-if="!plans.length" class="empty-fill">
      <div class="empty-ico" v-html="Icons.calendar"></div>
      <div class="eh">还没有自动研判计划</div>
      <div class="es">
        建一条计划，到点就会在后台跑；跑完的结果进「研判驾驶舱」的运行记录。
        起始实体类型写错时，计划行会如实写「起始实体不合法」。
      </div>
      <button class="tk-btn primary sm empty-act" @click="openForm()">新建第一条计划</button>
    </div>

    <section v-for="p in plans" :key="p.id" class="pl-card" :class="{ off: !p.enabled }">
      <div class="pl-card-hd">
        <span class="pl-name">{{ p.name }}</span>
        <span class="pl-cron" :title="p.cron">{{ cronText(p.cron) }}</span>
        <span class="pl-state" :class="stateClass(p)">{{ stateText(p) }}</span>
        <label class="pl-switch" :title="p.enabled ? '暂停后不再自动触发' : '启用后会按时间自动触发'">
          <input type="checkbox" :checked="p.enabled" @change="toggle(p)" />
          <span>{{ p.enabled ? '已启用' : '已暂停' }}</span>
        </label>
      </div>
      <p class="pl-q">{{ p.question }}</p>
      <div class="pl-meta">
        <span v-if="(p.seeds || []).length" class="pl-seeds">
          <span class="pl-mute">起始：</span>
          <span v-for="s in p.seeds" :key="s.type + s.id" class="pl-chip">{{ s.type }} · {{ s.id }}</span>
        </span>
        <span v-else class="pl-mute">起始：无（纯条件 / 统计题）</span>
        <span class="pl-mute">每天最多 {{ p.max_runs_per_day || 1 }} 次</span>
        <span v-if="p.created_by" class="pl-mute">创建者 {{ p.created_by }}</span>
      </div>
      <div v-if="p.last_status === 'failed' && p.last_error" class="pl-err">
        上次没跑成：{{ p.last_error }}
      </div>
      <div class="pl-acts">
        <button class="tk-btn" :disabled="runningId === p.id" @click.stop="runNow(p)">
          <span v-html="Icons.play"></span>
          {{ runningId === p.id ? '试跑已开始…' : '试跑一次' }}
        </button>
        <button class="tk-btn" @click.stop="openForm(p)">编辑</button>
        <button class="tk-btn danger" :class="{ armed: armedId === p.id }" @click.stop="remove(p)">
          {{ armedId === p.id ? '确认删除？' : '删除' }}
        </button>
      </div>
    </section>

    <!-- 编辑面板：新建与编辑共用一份表单（「有没有 id」区分，与后端同一条）。 -->
    <section v-if="formOpen" class="pl-form">
      <div class="pl-form-hd">
        <span class="pl-form-t">{{ form.id ? '编辑计划' : '新建计划' }}</span>
        <button class="pl-x" title="收起" @click="closeForm()">×</button>
      </div>
      <div v-if="formErr" class="tk-note err pl-note">{{ formErr }}</div>

      <label class="pl-field">
        <span class="pl-lab">名称</span>
        <input v-model="form.name" class="pl-input" maxlength="40"
               placeholder="例如：每日新增涉案关联" />
      </label>

      <label class="pl-field">
        <span class="pl-lab">研判问题</span>
        <textarea v-model="form.question" class="pl-textarea" rows="3" maxlength="2000"
                  placeholder="例如：最近一天里，这批号码新牵出了哪些人和账户？"></textarea>
      </label>

      <div class="pl-field">
        <span class="pl-lab">触发时间</span>
        <div class="pl-presets">
          <button v-for="x in PRESETS" :key="x.key" class="pl-preset"
                  :class="{ on: form.preset === x.key }" @click="pickPreset(x)">
            {{ x.label }}
          </button>
        </div>
        <input v-if="form.preset === 'custom'" v-model="form.cron" class="pl-input pl-cron-input"
               placeholder="5 字段 cron，例如 30 7 * * *（每天 07:30）；周日写 7" />
        <span class="pl-hint">按服务器本地时间；计划不会补跑错过的那一次。</span>
      </div>

      <div class="pl-field">
        <span class="pl-lab">起始实体（可空）</span>
        <div v-for="(s, i) in form.seeds" :key="i" class="pl-seedrow">
          <input v-model="s.type" class="pl-input pl-seed-type" maxlength="32"
                 placeholder="类型键，如 phone" />
          <input v-model="s.id" class="pl-input" maxlength="200"
                 placeholder="号码 / 账号 / 姓名" />
          <button class="pl-x" title="删掉这一行" @click="form.seeds.splice(i, 1)">×</button>
        </div>
        <button class="pl-add" :disabled="form.seeds.length >= 20"
                @click="form.seeds.push({ type: '', id: '' })">+ 再加一个</button>
        <span class="pl-hint">
          只填「条件 / 统计」题时可以留空；类型键取本空间领域包里的键（如 phone / id_card / suspect）。
        </span>
      </div>

      <div class="pl-field pl-row2">
        <label class="pl-field pl-half">
          <span class="pl-lab">每天最多跑几次</span>
          <input v-model.number="form.max_runs_per_day" type="number" min="1" max="24"
                 class="pl-input" />
        </label>
        <label class="pl-check">
          <input v-model="form.enabled" type="checkbox" />
          <span>保存后立即启用</span>
        </label>
      </div>

      <div class="pl-form-acts">
        <button class="tk-btn" :disabled="saving" @click="closeForm()">取消</button>
        <button class="tk-btn primary" :disabled="saving" @click="save()">
          <span v-if="saving" class="tk-spin" style="width:11px;height:11px"></span>
          <span v-else v-html="Icons.save"></span>
          {{ saving ? '保存中…' : '保存计划' }}
        </button>
      </div>
    </section>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { useAppStore } from '../../stores/app.js'
import { Icons } from '../../components/icons.js'

const app = useAppStore()

// 预设只覆盖最常见的几种；其余走自定义 cron（后端用 `is_valid_cron` 校验）。
const PRESETS = [
  { key: 'd0730', label: '每天 07:30', cron: '30 7 * * *' },
  { key: 'd0900', label: '每天 09:00', cron: '0 9 * * *' },
  { key: 'work0830', label: '工作日 08:30', cron: '30 8 * * 1-5' },
  { key: 'mon0800', label: '每周一 08:00', cron: '0 8 * * 1' },
  { key: 'custom', label: '自定义', cron: '' },
]
const WEEK = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

const plans = ref([])
const maxPlans = ref(20)
const state = ref('loading')
const err = ref('')
const okMsg = ref('')
const armedId = ref('')
const runningId = ref('')
const formOpen = ref(false)
const form = ref(blankForm())
const formErr = ref('')
const saving = ref(false)

function blankForm() {
  return {
    id: '', name: '', question: '', cron: '30 7 * * *', preset: 'd0730',
    seeds: [], max_runs_per_day: 1, enabled: true,
  }
}

function toForm(p) {
  const preset = PRESETS.find(x => x.cron && x.cron === p.cron)
  return {
    id: p.id || '',
    name: p.name || '',
    question: p.question || '',
    cron: p.cron || '30 7 * * *',
    preset: preset ? preset.key : 'custom',
    seeds: (p.seeds || []).map(s => ({ type: s.type || '', id: s.id || '' })),
    max_runs_per_day: p.max_runs_per_day || 1,
    enabled: p.enabled !== false,
  }
}

function openForm(p) {
  form.value = p ? toForm(p) : blankForm()
  formErr.value = ''
  formOpen.value = true
  armedId.value = ''
}
function closeForm() {
  formOpen.value = false
  formErr.value = ''
}
function pickPreset(x) {
  form.value.preset = x.key
  if (x.cron) form.value.cron = x.cron
}

// ── 展示口径 ────────────────────────────────────────────────

function cronText(cron) {
  const f = String(cron || '').trim().split(/\s+/)
  if (f.length !== 5) return cron || '—'
  const [mi, hr, dom, mon, dow] = f
  if (!/^\d+$/.test(mi) || !/^\d+$/.test(hr)) return cron
  const hm = `${String(hr).padStart(2, '0')}:${String(mi).padStart(2, '0')}`
  if (dom === '*' && mon === '*' && dow === '*') return `每天 ${hm}`
  if (dom === '*' && mon === '*' && dow === '1-5') return `工作日 ${hm}`
  if (dom === '*' && mon === '*' && /^\d$/.test(dow) && Number(dow) >= 1 && Number(dow) <= 7) {
    return `每${WEEK[Number(dow) % 7]} ${hm}`
  }
  return cron
}

function stateText(p) {
  if (!p.enabled) return '已暂停'
  if (p.last_status === 'ok') return '上次成功'
  if (p.last_status === 'failed') return '上次失败'
  return '等待首次触发'
}
function stateClass(p) {
  if (!p.enabled) return 'off'
  if (p.last_status === 'ok') return 'ok'
  if (p.last_status === 'failed') return 'bad'
  return 'wait'
}

// ── 读取 / 写入 ─────────────────────────────────────────────

async function load() {
  state.value = 'loading'
  err.value = ''
  try {
    const r = await app.api('/api/v1/investigation/plans')
    const j = await r.json()
    if (!r.ok) throw new Error(j.detail || ('HTTP ' + r.status))
    plans.value = j.items || []
    maxPlans.value = j.max_plans || 20
    state.value = 'ready'
  } catch (e) {
    // 🔴 读取失败**不清屏**：旧列表仍在，只加一条红条（与研判总览同一条纪律）。
    err.value = '读取计划失败：' + ((e && e.message) || e)
    state.value = 'error'
  }
}

function payloadFromForm() {
  const f = form.value
  return {
    ...(f.id ? { id: f.id } : {}),
    name: f.name,
    question: f.question,
    cron: f.cron,
    seeds: f.seeds
      .map(s => ({ type: s.type.trim(), id: s.id.trim() }))
      .filter(s => s.type && s.id),
    max_runs_per_day: f.max_runs_per_day,
    enabled: f.enabled,
  }
}

async function save() {
  saving.value = true
  formErr.value = ''
  okMsg.value = ''
  try {
    const r = await app.api('/api/v1/investigation/plans', {
      method: 'POST',
      body: payloadFromForm(),
    })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(j.detail || ('HTTP ' + r.status))
    formOpen.value = false
    okMsg.value = form.value.id ? '计划已更新。' : '计划已创建，到点会自动跑。'
    await load()
  } catch (e) {
    // 🔴 保存失败**不收面板**：用户填的东西还在，改一处再点保存即可。
    formErr.value = '保存失败：' + ((e && e.message) || e)
  } finally {
    saving.value = false
  }
}

function planPayload(p, extra) {
  return {
    id: p.id,
    name: p.name,
    question: p.question,
    cron: p.cron,
    seeds: (p.seeds || []).map(s => ({ type: s.type, id: s.id, label: s.label })),
    max_runs_per_day: p.max_runs_per_day || 1,
    enabled: p.enabled !== false,
    ...extra,
  }
}

async function toggle(p) {
  okMsg.value = ''
  err.value = ''
  try {
    const r = await app.api('/api/v1/investigation/plans', {
      method: 'POST',
      body: planPayload(p, { enabled: !p.enabled }),
    })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(j.detail || ('HTTP ' + r.status))
    await load()
  } catch (e) {
    err.value = '切换启用状态失败：' + ((e && e.message) || e)
  }
}

async function runNow(p) {
  okMsg.value = ''
  err.value = ''
  runningId.value = p.id
  try {
    const r = await app.api(`/api/v1/investigation/plans/${p.id}/run`, { method: 'POST' })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(j.detail || ('HTTP ' + r.status))
    okMsg.value = j.started
      ? `「${p.name}」已开始试跑 —— 跑完去「研判驾驶舱」看这次的结果（可能要几分钟）。`
      : '这条计划上一次还在跑，等它跑完再试。'
  } catch (e) {
    err.value = '试跑没启动：' + ((e && e.message) || e)
  } finally {
    runningId.value = ''
  }
}

async function remove(p) {
  if (armedId.value !== p.id) {
    armedId.value = p.id
    return
  }
  armedId.value = ''
  okMsg.value = ''
  err.value = ''
  try {
    const r = await app.api(`/api/v1/investigation/plans/${p.id}`, { method: 'DELETE' })
    const j = await r.json().catch(() => ({}))
    if (!r.ok) throw new Error(j.detail || ('HTTP ' + r.status))
    okMsg.value = `已删除「${p.name}」。`
    await load()
  } catch (e) {
    err.value = '删除失败：' + ((e && e.message) || e)
  }
}

onMounted(load)
</script>
