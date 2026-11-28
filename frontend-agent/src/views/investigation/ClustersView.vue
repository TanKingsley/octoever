<template>
  <div class="cv-view">
    <div class="cv-head">
      <div>
        <h2 class="page-title">串并案</h2>
        <p class="page-intro">
          跨案件共用身份实体的组（号码 / 账户 / 设备 / 银行卡）。
          <span class="tk-dim">只看本会话最近一次运行；结果图不落库，处置记录会留下。</span>
        </p>
      </div>
      <button class="tk-btn" :disabled="!clusters.length" @click="reload()">
        <span v-html="Icons.refresh"></span> 刷新
      </button>
    </div>

    <div v-if="err" class="tk-note err cv-note">{{ err }}</div>
    <div v-if="writeErr" class="tk-note err cv-note">{{ writeErr }}</div>

    <!-- 没跑过：这屏没有自己的数据源（结果图不落库）⇒ 空态必须给出路。
         🆕 2026-11-27（客户侧可用性批）：改用共用壳 `.empty-fill`，与「任务 / 文件」同形
         （原来 22px 裸图标 + 13px 字，比别的屏小一号、位置也偏上）。 -->
    <div v-if="!runInfo" class="empty-fill">
      <div class="empty-ico" v-html="Icons.link"></div>
      <div class="eh">还没有可看的簇</div>
      <div class="es">串并案来自最近一次研判运行 —— 先在「研判图谱」跑一次，回来这里就有。</div>
      <button class="tk-btn primary sm empty-act" @click="app.activeTab = 'graph'">去研判图谱</button>
    </div>

    <!-- 跑过但没簇：这不是「0 组」，是「这次没有满足条件的组」，两种话不一样。 -->
    <div v-else-if="!clusters.length" class="empty-fill">
      <div class="empty-ico" v-html="Icons.link"></div>
      <div class="eh">这次没有跨案共享的实体组</div>
      <div class="es">只报「≥2 起案件共用同一身份实体」的组；同一个实体只牵涉一起案件时不报。</div>
      <button class="tk-btn sm empty-act" @click="app.activeTab = 'graph'">回研判图谱</button>
    </div>

    <template v-else>
      <div class="cv-summary">
        <span class="cv-sum-q">本会话运行：{{ runInfo.question || '（未记录问题）' }}</span>
        <span>{{ clusters.length }} 组</span>
        <span v-if="decOk">已处置 {{ decidedCount }}</span>
        <span v-if="truncated" class="cv-warn">另有 {{ truncated }} 组未显示（超出单次上限）</span>
      </div>

      <div v-for="c in clusters" :key="c.id" class="cv-card">
        <div class="cv-card-hd">
          <div class="cv-card-t">
            <span class="cv-name">{{ c.label }}</span>
            <span class="cv-id">{{ c.id }}</span>
          </div>
          <span class="cv-state" :class="stateClass(c.id)">{{ stateText(c.id) }}</span>
        </div>

        <div class="cv-meta">
          <span>{{ c.size }} 个实体</span>
          <span>{{ c.cases.length }} 起案件</span>
          <span>{{ c.bridges.length }} 座桥</span>
        </div>

        <div class="cv-chips">
          <span v-for="b in c.bridges" :key="b.id" class="cv-chip">
            {{ typeLabel(b.type) }} · {{ b.cases.length }} 起
          </span>
        </div>

        <div class="cv-acts">
          <button class="tk-btn" :disabled="busyId === c.id"
                  @click="setDecision(c, 'confirmed')">确认并案</button>
          <button class="tk-btn" :disabled="busyId === c.id"
                  @click="setDecision(c, 'excluded')">排除</button>
          <button v-if="decisionOf(c.id)" class="tk-btn" :disabled="busyId === c.id"
                  @click="clearDecision(c)">转待核</button>
          <button class="cv-toggle" type="button" @click="toggle(c.id)">
            {{ openId === c.id ? '收起成员' : '成员明细' }}
          </button>
        </div>

        <div v-if="openId === c.id" class="cv-members">
          <div v-for="nid in c.nodes" :key="nid" class="cv-m-row">
            <span class="cv-m-type">{{ typeLabel(nodeType(nid)) }}</span>
            <span class="cv-m-label">{{ nodeLabel(nid) }}</span>
          </div>
          <div class="cv-m-cases">
            <span class="cv-m-k">案件</span>
            <span v-for="cid in c.cases" :key="cid" class="cv-chip">{{ shortId(cid) }}</span>
          </div>
          <div class="cv-m-note">
            成员明细只到「实体 + 所属案件」—— 行样本不落库，这里不显示具体时间 / 地点。
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useAppStore } from '../../stores/app.js'
import { Icons } from '../../components/icons.js'

const app = useAppStore()

//: 簇 id → 处置行。**缺席 = 待确认**（后端不写 pending 行）。
const decisions = ref({})
const decOk = ref(true)          // 读处置记录失败 ≠ 未判（三态）
const err = ref('')
const writeErr = ref('')
const busyId = ref('')
const openId = ref('')

const clusters = computed(() => app.graphClusters || [])
const truncated = computed(() => Number(app.graphClustersTruncated) || 0)
const runInfo = computed(() => app.graphRunInfo)
const decidedCount = computed(() => Object.keys(decisions.value).length)

// 与 `entity_graph/cluster.py::_TYPE_LABEL` 同表（桥的四种身份实体）。
const TYPE = { phone: '号码', account: '账户', device: '设备', card: '银行卡' }
const typeLabel = t => TYPE[t] || (t ? String(t) : '实体')

function nodeOf(id) { return (app.graphNodesById || {})[id] || null }
function nodeLabel(id) { const n = nodeOf(id); return (n && n.label) || id }
function nodeType(id) {
  const n = nodeOf(id)
  return (n && n.type) || String(id || '').split(':')[0]
}
function shortId(v) {
  const s = String(v || '')
  return s.length > 18 ? s.slice(0, 16) + '…' : s
}

function decisionOf(id) {
  const it = decisions.value[id]
  return it ? it.decision : ''
}
function stateText(id) {
  if (!decOk.value) return '处置读取失败'
  const d = decisionOf(id)
  return d === 'confirmed' ? '已确认并案' : d === 'excluded' ? '已排除' : '待确认'
}
function stateClass(id) {
  if (!decOk.value) return 's-unknown'
  const d = decisionOf(id)
  return d === 'confirmed' ? 's-confirmed' : d === 'excluded' ? 's-excluded' : 's-pending'
}

async function loadDecisions() {
  const ids = clusters.value.map(c => c.id).filter(Boolean)
  if (!ids.length) { decisions.value = {}; decOk.value = true; return }
  try {
    const q = '/api/v1/investigation/clusters/decisions?cluster_ids=' + encodeURIComponent(ids.join(','))
    const r = await app.api(q)
    const j = await r.json()
    const m = {}
    for (const it of (j.items || [])) m[it.cluster_id] = it
    decisions.value = m
    decOk.value = true
    err.value = ''
  } catch (e) {
    // 🔴 读不到就**不许**把每个簇画成「待确认」：那是把未知说成未判。
    decOk.value = false
    decisions.value = {}
    err.value = '读取处置记录失败：' + ((e && e.message) || e)
  }
}

async function reload() { await loadDecisions() }

async function setDecision(c, decision) {
  busyId.value = c.id
  writeErr.value = ''
  try {
    const r = await app.api('/api/v1/investigation/clusters/decision', {
      method: 'POST',
      body: { cluster_id: c.id, decision, note: '' },
    })
    const j = await r.json()
    decisions.value = { ...decisions.value, [c.id]: j.item }
  } catch (e) {
    // 写路径不 fail-soft：没落库必须让用户看见。
    writeErr.value = '保存失败：' + ((e && e.message) || e)
  } finally {
    busyId.value = ''
  }
}

async function clearDecision(c) {
  busyId.value = c.id
  writeErr.value = ''
  try {
    await app.api('/api/v1/investigation/clusters/decisions/' + encodeURIComponent(c.id),
                  { method: 'DELETE' })
    const m = { ...decisions.value }
    delete m[c.id]
    decisions.value = m
  } catch (e) {
    writeErr.value = '转待核失败：' + ((e && e.message) || e)
  } finally {
    busyId.value = ''
  }
}

function toggle(id) { openId.value = openId.value === id ? '' : id }

watch(clusters, () => {
  openId.value = ''
  decisions.value = {}
  decOk.value = true
  if (clusters.value.length) loadDecisions()
})

onMounted(() => {
  if (clusters.value.length) loadDecisions()
})
</script>
