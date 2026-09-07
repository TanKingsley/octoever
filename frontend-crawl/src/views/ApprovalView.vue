<template>
  <div>
    <!-- ① 生产就绪度（超管，原驾驶舱常驻横幅迁入）：出厂缺口（自动备份/告警渠道/编排 receiver）未消时提示 -->
    <div v-if="store.isSuper && ready && ready.items.length" class="wb-ready-banner" role="alert">
      <div class="wb-ready-head">
        <span class="wb-ready-dot" aria-hidden="true"></span>
        <strong>生产就绪度 · {{ ready.items.length }} 项待配置</strong>
        <button class="wb-ready-dismiss" aria-label="收起" title="收起（本会话）" @click="ready = null">×</button>
      </div>
      <ul class="wb-ready-list">
        <li v-for="it in ready.items" :key="it.key">
          <b>{{ it.title }}</b>
          <span class="wb-ready-detail">{{ it.detail }}</span>
          <a v-if="it.href" class="wb-ready-action" :href="it.href" target="_blank">{{ it.action }}</a>
          <span v-else class="wb-ready-hint">{{ it.action }}</span>
        </li>
      </ul>
    </div>

    <!-- ② 审批设置（超管）：闭环联动 + 审批流 -->
    <section v-if="store.isSuper" class="sec appr-cfg">
      <div class="sec-head">
        <h3>审批设置</h3>
        <span class="hint">闭环联动与审批流，仅超管可调</span>
      </div>
      <div class="card">
        <div class="cfg-row" :class="{ on: store.crawlConfig.extraction_link }">
          <span class="cfg-ic" v-html="app.icons.link"></span>
          <div class="cfg-txt">
            <div class="cfg-title">闭环联动 <b>{{ store.crawlConfig.extraction_link ? '已开启' : '已关闭' }}</b></div>
            <div class="cfg-desc">{{ store.crawlConfig.extraction_link
              ? '落库表自动注册数据源 + 入 schema，NL2SQL 可立即查询'
              : '仅落库到目标库，不自动注册数据源（爬虫板块独立运行）' }}</div>
          </div>
          <label class="toggle" :title="store.crawlConfig.extraction_link ? '切换为关闭（独立模式）' : '切换为开启（接入闭环）'">
            <input type="checkbox" :checked="!!store.crawlConfig.extraction_link"
                   @change="store.setExtractionLink($event.target.checked)" />
            <span class="slider"></span>
          </label>
        </div>
        <div class="cfg-row" :class="{ on: store.crawlConfig.auto_approve }">
          <span class="cfg-ic" v-html="app.icons.shield"></span>
          <div class="cfg-txt">
            <div class="cfg-title">审批流 <b>{{ store.crawlConfig.auto_approve ? '自动审批' : '人工审批' }}</b></div>
            <div class="cfg-desc">{{ store.crawlConfig.auto_approve
              ? '合规检查通过后直接置已批准，无需超管人工审批'
              : '合规检查通过后进入待审批，由超管批准启用' }}</div>
          </div>
          <label class="toggle" :title="store.crawlConfig.auto_approve ? '切换为人工审批' : '切换为自动审批（免人工）'">
            <input type="checkbox" :checked="!!store.crawlConfig.auto_approve"
                   @change="store.setAutoApprove($event.target.checked)" />
            <span class="slider"></span>
          </label>
        </div>
      </div>
    </section>

    <!-- ③ 超管审批队列 -->
    <ApprovalQueue v-if="store.isSuper" @view="s => $emit('check', s)" @reject="s => $emit('reject', s)" />

    <!-- ④ 我的提交 -->
    <section class="sec">
      <div class="sec-head">
        <h3>我的提交 <span class="count">{{ store.mySubmissions.length }}</span></h3>
        <span class="hint">我创建的采集源及审批状态</span>
        <div class="spacer"></div>
        <!-- 局部 refreshing：store.loadSources() 不置 store.loading（那是 loadAll 的口径），本地兜反馈 -->
        <button class="btn btn-ghost btn-sm" :disabled="refreshing" @click="refresh">
          <span v-if="refreshing" class="spinner"></span>
          <span v-else v-html="app.icons.refresh"></span>
          刷新
        </button>
      </div>

      <div class="card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>采集源</th><th>状态</th><th>类型</th><th>创建时间</th><th>批准人</th><th>拒绝原因</th><th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="s in store.mySubmissions" :key="s.id" class="row-link" @click="go('/sources/' + s.id)">
                <td><b>{{ s.name }}</b></td>
                <td>
                  <span class="tag status-pill" :style="statusPill(s.status)">{{ STATUS_LABEL[s.status] }}</span>
                </td>
                <td class="muted">{{ TYPE_LABEL[s.type] || s.type }}</td>
                <td class="muted">{{ fmt(s.created_at) }}</td>
                <td class="muted">{{ s.approved_by || '—' }}</td>
                <td class="muted" style="max-width:220px" :title="s.reject_reason">
                  <span v-if="s.reject_reason" class="err">{{ s.reject_reason }}</span>
                  <span v-else>—</span>
                </td>
                <td @click.stop>
                  <div class="btn-group">
                    <button class="btn btn-ghost btn-sm" title="详情" @click="go('/sources/' + s.id)"><span v-html="app.icons.eye"></span> 详情</button>
                    <button v-if="s.status === 'draft' && store.canEdit" class="btn btn-ghost btn-sm" title="提交审核" :disabled="busySubmit.has(s.id)" @click="submitSource(s.id)"><span v-if="busySubmit.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.send"></span> 提交审核</button>
                    <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="btn btn-ghost btn-sm" title="编辑" aria-label="编辑" @click="$emit('edit', s)"><span v-html="app.icons.edit"></span></button>
                  </div>
                </td>
              </tr>
              <tr v-if="!store.mySubmissions.length">
                <td colspan="7" class="empty-state empty-cell">
                  <div class="icon" v-html="app.icons.user"></div>
                  <h3>还没有我的提交</h3>
                  <p>新建采集源并提交审核后，审批状态会显示在这里。</p>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { statusPill } from '../utils/style.js'
import { go } from '../router.js'
import ApprovalQueue from '../components/ApprovalQueue.vue'

defineEmits(['check', 'reject', 'edit'])
const app = useAppStore()
const store = useSourceStore()

/* B2 生产就绪度（自驾驶舱迁入）：超管进审批页拉一次 /api/v1/admin/readiness，
   出厂缺口未消时顶部横幅提示；缺口清零（items=[]）自动隐藏。× 收起仅本会话。 */
const ready = ref(null)
async function loadReadiness() {
  if (!store.isSuper) return
  try {
    const r = await app.api('/api/v1/admin/readiness', { _silent: true })
    ready.value = await r.json()
  } catch (e) { ready.value = null }  // 非超管/接口异常 → 不显示横幅
}
onMounted(loadReadiness)

/* G2.3 刷新反馈：loadSources 不置 store.loading，本地 refreshing 驱动 spinner+禁用 */
const refreshing = ref(false)
async function refresh() {
  refreshing.value = true
  try { await store.loadSources() } finally { refreshing.value = false }
}
/* A5 防双击：提交审核 in-flight guard（后端同步自动检查可耗数秒，防双提交） */
const busySubmit = reactive(new Set())
async function submitSource(id) {
  busySubmit.add(id)
  try { await store.submitSource(id) } finally { busySubmit.delete(id) }
}

function fmt(s) { return s ? String(s).slice(0, 16).replace('T', ' ') : '—' }
</script>
