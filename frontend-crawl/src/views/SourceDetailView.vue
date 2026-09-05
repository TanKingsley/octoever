<template>
  <div v-if="src">
    <button class="btn btn-ghost btn-sm mb-14" @click="go('/sources')">
      <span v-html="app.icons.chevronDown" style="transform:rotate(90deg);display:inline-block"></span> 返回采集源管理
    </button>

    <!-- 头部 -->
    <div class="detail-head">
      <div class="dh-left">
        <h3>{{ src.name }}</h3>
        <div class="dh-pills">
          <span class="tag status-pill" :style="pill">{{ STATUS_LABEL[src.status] }}</span>
          <span class="field-tag">{{ TYPE_LABEL[src.type] || src.type }}</span>
          <span v-if="incrOn" class="field-tag ok" title="增量模式：每轮只抓「已见基线」之外的新 URL">增量模式</span>
          <span v-if="src.status === 'approved'" class="field-tag" :class="src.enabled ? 'ok' : 'off'">{{ src.enabled ? '已启用' : '已停用' }}</span>
        </div>
      </div>
      <div class="dh-meta">创建 {{ fmt(src.created_at) }} · {{ src.created_by || '—' }}<template v-if="src.approved_by"> · 批准 {{ src.approved_by }} {{ fmt(src.approved_at) }}</template></div>
    </div>

    <!-- 运行状态 -->
    <div class="run-card" v-if="rs.running || rs.error || rs.finished_at">
      <span v-if="rs.running" class="spinner"></span>
      <span v-else v-html="app.icons.check" style="opacity:.8"></span>
      <div class="run-card-txt">
        <b>{{ rs.running ? '抓取进行中' : (rs.error ? '上次抓取失败' : '上次抓取完成') }}</b>
        <span class="muted">
          <template v-if="rs.running">已抓 {{ rs.fetched || 0 }} 条 · 开始于 {{ fmt(rs.started_at) }}</template>
          <template v-else-if="rs.error">{{ rs.error }}</template>
          <template v-else>产出 {{ rs.produced || 0 }} 条 · 抓取 {{ rs.fetched || 0 }} 条 · {{ fmt(rs.finished_at) }}</template>
        </span>
      </div>
      <div class="spacer"></div>
      <!-- A1 超管手动恢复反爬暂停源（仅 paused 且超管可见；后端 POST /sources/{id}/resume 清暂停态） -->
      <button v-if="isPaused && store.isSuper" class="btn btn-ghost btn-sm" style="margin-right:8px" :disabled="busyResume"
              title="清反爬暂停、冷却期立即解除" @click="resume"><span v-if="busyResume" class="spinner"></span><span v-else v-html="app.icons.play"></span> 恢复采集</button>
      <button v-if="canRun" class="btn btn-primary btn-sm" :disabled="busyRun" @click="runNow"><span v-if="busyRun" class="spinner"></span><span v-else v-html="app.icons.play"></span> 立即抓取</button>
    </div>

    <!-- 配置回显 -->
    <div class="detail-grid">
      <div class="card detail-sec">
        <div class="ds-title">基础信息</div>
        <div class="kv"><span class="kv-k">采集类型</span><span class="kv-v">{{ TYPE_LABEL[src.type] || src.type }}</span></div>
        <div class="kv"><span class="kv-k">种子 URL</span><span class="kv-v mono">{{ seeds }}</span></div>
        <div class="kv"><span class="kv-k">允许域名</span><span class="kv-v">{{ arr(src.allowed_domains) }}</span></div>
        <div class="kv"><span class="kv-k">归属站点</span>
          <span class="kv-v"><a v-if="src.data_source_id" class="ds-count-link" @click="openDs">{{ src.data_source_name || '台账' }}</a><span v-else>—</span></span>
        </div>
        <div class="kv"><span class="kv-k">遵守 robots</span><span class="kv-v">{{ yesNo(src.respect_robots) }}</span></div>
        <div class="kv"><span class="kv-k">User-Agent</span><span class="kv-v mono">{{ src.user_agent }}</span></div>
      </div>

      <div class="card detail-sec">
        <div class="ds-title">抓取与反爬</div>
        <div class="kv"><span class="kv-k">限速</span><span class="kv-v">{{ fetch.rate_per_min }} 次/分</span></div>
        <div class="kv"><span class="kv-k">超时</span><span class="kv-v">{{ fetch.timeout }} 秒</span></div>
        <div class="kv"><span class="kv-k">重试</span><span class="kv-v">{{ fetch.retry }} 次</span></div>
        <div class="kv"><span class="kv-k">代理池</span><span class="kv-v">{{ arr(fetch.proxies) || '—' }}</span></div>
        <div class="kv"><span class="kv-k">静态代理</span><span class="kv-v mono">{{ fetch.proxy || '—' }}</span></div>
        <div class="kv"><span class="kv-k">JS 渲染</span><span class="kv-v">{{ fetch.render || '关' }}</span></div>
        <div class="kv"><span class="kv-k">Cookie 注入</span><span class="kv-v">{{ cookieKeys }}</span></div>
        <div class="kv"><span class="kv-k">表单登录</span><span class="kv-v">{{ loginInfo }}</span></div>
      </div>

      <div class="card detail-sec">
        <div class="ds-title">解析</div>
        <div class="kv"><span class="kv-k">列表选择器</span><span class="kv-v mono">{{ srcParse.selector || '—' }}</span></div>
        <div class="kv"><span class="kv-k">内容选择器</span><span class="kv-v mono">{{ srcParse.content_selector || '—' }}</span></div>
        <div class="kv"><span class="kv-k">翻页规则</span><span class="kv-v mono">{{ srcParse.pagination || '—' }}</span></div>
      </div>

      <div class="card detail-sec">
        <div class="ds-title">调度与输出</div>
        <div class="kv"><span class="kv-k">调度方式</span><span class="kv-v">{{ SCHED_LABEL[srcSched.type] || srcSched.type }}</span></div>
        <div class="kv"><span class="kv-k">cron</span><span class="kv-v mono">{{ srcSched.cron || '—' }}</span></div>
        <div class="kv"><span class="kv-k">执行时刻</span><span class="kv-v">{{ srcSched.hour }} 时</span></div>
        <div class="kv"><span class="kv-k">产出去向</span>
          <span class="kv-v">
            <template v-if="outMode === 'none'">不落库（留存快照）</template>
            <template v-else-if="outMode === 'file'">输出到文件（{{ outFmt }}）</template>
            <template v-else>自动落库</template>
          </span>
        </div>
        <template v-if="outMode === 'db'">
          <div class="kv"><span class="kv-k">落库目标表</span><span class="kv-v mono">{{ output.target_table || '（自动：源 ID）' }}</span></div>
          <div class="kv"><span class="kv-k">冲突策略</span><span class="kv-v">{{ output.conflict_strategy }}</span></div>
          <div class="kv"><span class="kv-k">落库数据库</span><span class="kv-v mono">{{ output.datasource_id || '空间默认库' }}</span></div>
          <div class="kv"><span class="kv-k">闭环联动</span>
            <span class="kv-v" style="font-size:11.5px;color:var(--c-text-muted)">
              {{ store.crawlConfig.extraction_link
                ? '已开启 · 落库表自动注册数据源 + 入 schema，NL2SQL 可立即查询'
                : '已关闭 · 仅落库到目标库，不自动注册数据源（爬虫板块独立运行）' }}
            </span>
          </div>
        </template>
        <template v-else>
          <div class="kv"><span class="kv-k">闭环联动</span>
            <span class="kv-v" style="font-size:11.5px;color:var(--c-text-muted)">
              当前不落库 —— 每次抓取结果留存快照，可到任务历史里推送落库（届时自动注册可查）或导出文件。
            </span>
          </div>
        </template>
        <div class="kv"><span class="kv-k">原文保留</span><span class="kv-v">{{ src.raw_retention_days }} 天</span></div>
        <!-- 持续增量（v0.34）：徽标 + 已见基线规模 + 重置（editor；seen_count 单源 GET 返回） -->
        <div class="kv" v-if="incrOn">
          <span class="kv-k">增量基线</span>
          <span class="kv-v">
            <span class="muted">已见 {{ seenInfo ? seenInfo.seen_count : '—' }} 条</span>
            <button v-if="store.canEdit" class="btn btn-ghost btn-sm" style="margin-left:8px" :disabled="busySeen"
                    title="清空已见 URL → 下一轮恢复全量重抓（不改源配置、不触发重新审批）"
                    @click="resetSeenNow"><span v-if="busySeen" class="spinner"></span><span v-else v-html="app.icons.refresh"></span> 重置基线</button>
          </span>
        </div>
      </div>

      <div class="card detail-sec">
        <div class="ds-title">漂移告警</div>
        <div class="kv"><span class="kv-k">启用</span><span class="kv-v">{{ yesNo(srcDrift.enabled) }}</span></div>
        <div class="kv"><span class="kv-k">产出阈值</span><span class="kv-v">{{ srcDrift.threshold }}%</span></div>
        <div class="kv"><span class="kv-k">连续触发</span><span class="kv-v">{{ srcDrift.consecutive }} 次</span></div>
        <div class="kv"><span class="kv-k">通知渠道</span><span class="kv-v">{{ arr(srcDrift.channels) }}</span></div>
        <div class="kv"><span class="kv-k">当前状态</span>
          <span class="kv-v">
            <span class="drift-badge" :class="ds.triggered ? 'drift-alert' : 'drift-ok'">{{ ds.triggered ? '已触发' : '正常' }}</span>
            <span class="muted" style="margin-left:8px">近次 {{ ds.last_rate }}% · 连续低 {{ ds.consecutive_low }}</span>
          </span>
        </div>
      </div>

      <div class="card detail-sec">
        <div class="ds-title">合规与审批</div>
        <div class="kv"><span class="kv-k">自动检查</span>
          <span class="kv-v">
            <span v-if="!hasCheckItems" class="check-chip ok">✓ 自动检查通过</span>
            <template v-else>
              <span v-for="it in (src.last_check.items || [])" :key="it.name" class="check-chip" :class="it.ok?'ok':'fail'" :title="it.detail||''">{{ it.ok?'✓':'✗' }} {{ it.name }}</span>
            </template>
          </span>
        </div>
        <div class="kv" v-if="src.reject_reason"><span class="kv-k">拒绝原因</span><span class="kv-v" style="color:var(--c-danger)">{{ src.reject_reason }}</span></div>
        <div class="kv" v-if="src.approved_by"><span class="kv-k">批准人</span><span class="kv-v">{{ src.approved_by }} · {{ fmt(src.approved_at) }}</span></div>
      </div>
    </div>

    <!-- 本源版本快照 -->
    <section class="sec mt-6">
      <div class="sec-head">
        <h3>版本快照 <span class="count">{{ versions.length }}</span></h3>
        <span class="hint">入库快照，可查看数据 / 源配置 / 恢复（超管）/ 删除（超管）。{{ ttlHint }}</span>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="busyVersions" @click="loadVersions"><span v-if="busyVersions" class="spinner"></span><span v-else v-html="app.icons.refresh"></span> 刷新</button>
      </div>
      <div class="card">
        <div class="table-wrap">
          <table>
            <thead><tr><th>版本 ID</th><th>目标表</th><th>行数</th><th>快照时间</th><th>操作</th></tr></thead>
            <tbody>
              <tr v-for="v in versions" :key="v.id">
                <td class="mono" style="color:var(--c-text-secondary)">#{{ v.id }}</td>
                <td class="mono">
                  <template v-if="v.target_table">{{ v.target_table }}</template>
                  <span v-else class="ts-retention" title="留存快照（未落库）——推送落库后生成的具体投放快照才可恢复">保留</span>
                </td>
                <td class="mono-num">{{ v.row_count }}</td>
                <td style="color:var(--c-text-secondary)">{{ fmt(v.snapshot_at) }}</td>
                <td>
                  <div class="btn-group">
                    <button class="btn btn-ghost btn-sm" title="查看快照数据" @click="$emit('snapshot', v)"><span v-html="app.icons.eye"></span> 查看</button>
                    <button class="btn btn-ghost btn-sm" title="查看当时的源配置" @click="$emit('config', v)"><span v-html="app.icons.settings"></span> 配置</button>
                    <button v-if="store.isSuper" class="btn btn-ghost btn-sm hover-green"
                            :title="v.target_table ? '恢复到目标表' : '留存快照（未落库）——需先在该任务推送落库后才可恢复'"
                            :disabled="busyRestore.has(v.id) || !v.target_table" @click="restore(v)"><span v-if="busyRestore.has(v.id)" class="spinner"></span><span v-else v-html="app.icons.refresh"></span> 恢复</button>
                    <button v-if="store.isSuper" class="btn btn-ghost btn-sm hover-red" :class="{ 'arm-on': armed === v.id }" :title="armed === v.id ? '再次点击确认删除' : '删除快照'" aria-label="删除快照" :disabled="busyVerDel.has(v.id)" @click="removeVer(v)"><span v-if="busyVerDel.has(v.id)" class="spinner"></span><span v-else-if="armed === v.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
                  </div>
                </td>
              </tr>
              <tr v-if="!versions.length">
                <td colspan="5" class="empty-state empty-cell">暂无版本快照 —— 触发「立即抓取」或定时任务后自动生成</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- 本源任务历史 -->
    <section class="sec mt-6">
      <div class="sec-head">
        <h3>任务历史 <span class="count">{{ sourceRuns.length }}</span></h3>
        <span class="hint">该源每次执行 = 手动任务 ∪ 持续任务各定时轮次（持续任务不逐轮新起 crawl_runs 行，此处按轮次展开）</span>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="busyRuns" @click="loadRuns"><span v-if="busyRuns" class="spinner"></span><span v-else v-html="app.icons.refresh"></span> 刷新</button>
        <button class="btn btn-ghost btn-sm" @click="goTasks" title="在任务历史页查看该源全部记录（可筛选/重试）">
          在任务历史查看全部 <span v-html="app.icons.link" style="opacity:.6"></span>
        </button>
      </div>
      <div class="card">
        <div class="table-wrap">
          <table class="run-tbl run-src-tbl">
            <colgroup>
              <col class="col-trig">
              <col class="col-stat">
              <col class="col-time">
              <col class="col-num">
              <col class="col-num">
              <col class="col-tbl">
              <col class="col-err">
              <col class="col-ops">
            </colgroup>
            <thead><tr><th>触发</th><th>状态</th><th>开始时间</th><th>抓取</th><th>产出</th><th>落库表</th><th>错误信息</th><th style="text-align:right">操作</th></tr></thead>
            <tbody>
              <tr v-for="r in sourceRuns" :key="(r.round_of ? 'o' : 'n') + r.id" class="row-link" @click="goTasks">
                <td class="muted">
                  <template v-if="isRound(r)">
                    <span :title="'持续任务第 ' + roundNoOf(r) + ' 轮（归属单行持续任务 #' + r.round_of + '，不另起任务行）'">持续 · 轮{{ roundNoOf(r) }}</span>
                  </template>
                  <template v-else>{{ r.trigger === 'schedule' ? '定时' : '手动' }}</template>
                </td>
                <td>
                  <span class="task-status" :class="'ts-' + r.status">
                    <span v-if="r.status==='running'" class="spinner"></span>
                    {{ statusText(r.status) }}
                  </span>
                  <span v-if="runIncr(r)" class="task-status ts-incr"
                        :title="'本轮新增 ' + runIncr(r).new + ' · 跳过已见 ' + runIncr(r).skipped">新增 {{ runIncr(r).new }} · 跳过 {{ runIncr(r).skipped }}</span>
                </td>
                <td class="muted" :title="fmt(r.started_at)">{{ fmtC(r.started_at) }}</td>
                <td class="mono-num">{{ r.fetched }}</td>
                <td class="mono-num">{{ r.produced }}</td>
                <td>
                  <button v-if="r.target_table" class="table-link mono" :title="'在 NL2SQL 中查询 ' + r.target_table" @click.stop="openInNl2sql(r.target_table)">
                    <span v-html="app.icons.link" style="opacity:.65"></span>{{ r.target_table }}
                  </button>
                  <span v-else class="muted mono">—</span>
                </td>
                <td class="muted err" :title="errText(r)">{{ errText(r) }}</td>
                <td class="ops" @click.stop>
                  <button v-if="r.status === 'running'" class="icon-btn hover-red" title="终止任务" aria-label="终止任务" :disabled="busyStop.has(r.id)" @click="stopTask(r)">
                    <span v-if="busyStop.has(r.id)" class="spinner"></span><span v-else v-html="app.icons.stop"></span>
                  </button>
                  <button v-if="needsDelivery(r) && store.canEdit && !isRound(r)" class="icon-btn hover-green" title="推送落库 / 导出（未落库任务投放；持续任务请到任务历史对单行父记录操作）" aria-label="推送落库" @click="deliverTask = opRun(r)">
                    <span v-html="app.icons.database" style="opacity:.85"></span>
                  </button>
                  <button v-if="exportable(r)" class="icon-btn" :title="isRound(r) ? '导出该持续任务整份累积 CSV（' + (r.rounds || 0) + ' 轮合并）' : '导出结果 CSV'" aria-label="导出结果 CSV" :disabled="busyCsv.has(r.id)" @click="downloadCsv(r)">
                    <span v-if="busyCsv.has(r.id)" class="spinner"></span><span v-else v-html="app.icons.download"></span>
                  </button>
                </td>
              </tr>
              <tr v-if="!sourceRuns.length">
                <td colspan="8" class="empty-state empty-cell">暂无任务记录 —— 触发「立即抓取」或定时任务后持久化到这里</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>
  </div>

  <!-- E5 深链竞态：首屏 sources 未加载时先显示骨架占位，绝不闪「采集源不存在」 -->
  <div v-else-if="store.loading" class="empty-state" style="padding:60px">
    <div class="skel" style="max-width:420px;margin:0 auto;flex-direction:column;gap:14px">
      <div class="skel-bar" style="width:40%"></div>
      <div class="skel-bar" style="width:90%"></div>
      <div class="skel-bar" style="width:70%"></div>
      <div class="skel-bar" style="width:80%"></div>
    </div>
    <p class="hint" style="margin-top:16px">采集源加载中…</p>
  </div>

  <div v-else class="empty-state" style="padding:60px">
    <div class="icon" v-html="app.icons.database"></div>
    <h3>采集源不存在</h3>
    <p>该采集源可能已被删除，或链接有误。</p>
    <button class="btn btn-primary" @click="go('/sources')">返回采集源管理</button>
  </div>

  <!-- 任务投放（推送落库 / 导出文件）：本源任务历史里未落库 run 的跑后投放 -->
  <TaskDeliverModal v-if="deliverTask" :task="deliverTask" @close="deliverTask = null" @delivered="onDelivered" />
</template>

<script setup>
import { ref, reactive, computed, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL, canExportRun, needsDelivery } from '../stores/sources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { statusPill } from '../utils/style.js'
import { useArmConfirm } from '../utils/arm.js'
import TaskDeliverModal from '../components/TaskDeliverModal.vue'
import { go } from '../router.js'

const props = defineProps({ id: { type: String, required: true } })
defineEmits(['edit', 'snapshot', 'config'])
const app = useAppStore()
const store = useSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()
/* 两击删除（v0.38.3）：版本快照删除首击武装红钮「确认删除」，二击才删；无弹窗/toast */
const { armed, press } = useArmConfirm()

const SCHED_LABEL = { daily: '每日定时', cron: 'cron 表达式', manual: '仅手动抓取' }

/* A5 防双击：in-flight guard（立即抓取/恢复采集/版本恢复删除/终止/导出，防双 POST/双导出） */
const busyRun = ref(false)
const busyResume = ref(false)
const busyRestore = reactive(new Set())
const busyVerDel = reactive(new Set())
const busyStop = reactive(new Set())
const busyCsv = reactive(new Set())
async function runNow() {
  busyRun.value = true
  try { await store.runSource(src.value.id) } finally { busyRun.value = false }
  loadSeen()  // 跑完基线可能已累积，刷新「已见 N 条」
}

/* 增量基线规模（v0.34）：seen_count 仅单源 GET 返回，页面按需拉一次（读失败置 null，不挡页面） */
const seenInfo = ref(null)
const busySeen = ref(false)
async function loadSeen() {
  if (!incrOn.value) { seenInfo.value = null; return }
  try {
    const r = await app.api('/api/v1/crawl/sources/' + props.id, { _silent: true })
    const j = await r.json()
    seenInfo.value = { seen_count: Number(j.seen_count) || 0 }
  } catch { seenInfo.value = null }
}
async function resetSeenNow() {
  const n = seenInfo.value ? seenInfo.value.seen_count : 0
  if (!(await confirm.ask({
    title: '重置增量基线',
    message: `删除「${src.value.name}」全部已见 URL（当前 ${n} 条）？\n下一轮将恢复全量重抓（任务历史保留），已抓内容不受影响。`,
    danger: true, confirmText: '重置基线',
  }))) return
  busySeen.value = true
  try {
    await store.resetSeen(props.id)
    seenInfo.value = { seen_count: 0 }
    app.t('已重置增量基线：下一轮将全量重抓', 'success')
  } catch (e) { app.t(e.message, 'error') }
  finally { busySeen.value = false }
}
/* 快照 TTL 提示（超期自动清理；0=永久保留） */
const ttlHint = computed(() => {
  const ttl = Number(store.crawlConfig.snapshot_ttl_days) || 0
  return ttl > 0 ? `快照保留 ${ttl} 天，超期每日自动清理` : '快照永久保留'
})

const src = computed(() => store.sources.find(s => s.id === props.id) || null)
const rs = computed(() => (src.value && src.value.run_state) || {})
function openDs() { if (src.value && src.value.data_source_id) ui.openDsDetail(src.value.data_source_id, 'info') }
const fetch = computed(() => (src.value && src.value.fetch) || {})
const ds = computed(() => (src.value && src.value.drift_state) || {})
const output = computed(() => (src.value && src.value.output) || {})
/* 旧源缺嵌套键兜底（store.list 不做读侧规范化，draft 期之前的存量源可能无 parse/schedule/drift）：
   与右侧 SourceDetailPanel 同款 `|| {}` 守卫，杜绝整页空白 */
const srcParse = computed(() => (src.value && src.value.parse) || {})
const srcSched = computed(() => (src.value && src.value.schedule) || {})
const srcDrift = computed(() => (src.value && src.value.drift) || {})

/* 持续增量（v0.34）：仅「发现新 URL」的列表/站点地图源 + 源级开关才生效（与后端白名单同口径） */
const incrOn = computed(() => !!src.value && src.value.incremental === true
                        && ['list_page', 'sitemap'].includes(src.value.type))
/* 增量基线联动：incrOn 翻真才拉「已见 N 条」，翻假置空。
   watch 必须放在 incrOn 声明之后——Vue 非 immediate watch 也会在创建时同步跑一次 getter 播种 oldValue
   （reactivity doWatch：cb 非 immediate → oldValue = effect.run()），放在前面会在 const incrOn 初始化前访问 → TDZ ReferenceError（曾致整页空白） */
watch(() => incrOn.value, on => { if (on) loadSeen(); else seenInfo.value = null }, { immediate: true })
/* 产出去向回显：存量源无 mode → legacy db；none/file 源显式标出（详情/空表快照徽标共用） */
const outMode = computed(() => {
  const m = (output.value.mode || '').toString().trim().toLowerCase()
  return m === 'db' || m === 'none' || m === 'file' ? m : 'db'
})
const outFmt = computed(() => (output.value.mode === 'file' && output.value.file_format === 'xlsx') ? 'xlsx' : 'csv')
const seeds = computed(() => (src.value && src.value.seeds || []).join('\n'))
const canRun = computed(() => src.value && src.value.status === 'approved' && src.value.enabled && store.canEdit && !rs.value.running)

/* A1 反爬自动暂停判定（paused_until 到期即隐去，与服务端惰性恢复同口径） */
const isPaused = computed(() => {
  const ac = src.value && src.value.anti_crawl
  if (!ac || !ac.paused) return false
  const until = ac.paused_until ? new Date(String(ac.paused_until).replace(' ', 'T')) : null
  return !!(until && !isNaN(until.getTime()) && until.getTime() > Date.now())
})
async function resume() {
  if (!(await confirm.ask({ title: '恢复采集', message: `确定立即恢复采集源「${src.value.name}」？反爬暂停冷却期将立即解除，可能再次触发反爬拦截。`, confirmText: '恢复采集' }))) return
  busyResume.value = true
  try {
    await store.resumeSource(src.value.id)
  } catch (e) {
    app.t(e.message, 'error')
  } finally {
    busyResume.value = false
  }
}

const hasCheckItems = computed(() => src.value && src.value.last_check && src.value.last_check.items && src.value.last_check.items.length)
const cookieKeys = computed(() => {
  const c = fetch.value.cookies || {}
  const k = Object.keys(c)
  return k.length ? k.join('，') : '—'
})
const loginInfo = computed(() => {
  const l = fetch.value.login || {}
  return l.username ? `用户名 ${l.username}（${l.method || 'form'}）` : '—'
})

function yesNo(v) { return v ? '是' : '否' }
function arr(a) { return (a || []).length ? (a || []).join('，') : '—' }
function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }
/* 任务表紧凑时间：MM-DD HH:MM（去年份与秒，列宽省 ~40%；完整时间放 title） */
function fmtC(s) {
  const full = fmt(s)
  return full !== '—' && full.length >= 16 ? full.slice(5, 16) : full
}
const pill = computed(() => statusPill(src.value.status))

/* A5 防双击：版本 / 任务历史两处刷新按钮各自 in-flight busy */
const busyVersions = ref(false)
const busyRuns = ref(false)

/* 本源版本列表 */
const versions = ref([])
async function loadVersions() {
  if (!props.id) return
  busyVersions.value = true
  try { versions.value = await store.loadVersions(props.id) }
  finally { busyVersions.value = false }
}
watch(() => props.id, loadVersions, { immediate: true })
store.loadCrawlConfig()  // 一次性拉取爬虫运行配置（快照 TTL 提示）

async function restore(v) {
  if (!(await confirm.ask({ title: `恢复版本 #${v.id}`, message: `版本 #${v.id}（${v.row_count} 行）恢复到表 ${v.target_table}？当前表数据将被覆盖。`, danger: true, confirmText: '恢复覆盖' }))) return
  busyRestore.add(v.id)
  try {
    await store.restoreVersion(v.id)
  } catch (e) {
    app.t(e.message, 'error')
  } finally {
    busyRestore.delete(v.id)
  }
}
async function removeVer(v) {
  if (!press(v.id)) return  // 两击删除：首击武装，二击才真删（无弹窗/toast）
  busyVerDel.add(v.id)
  try {
    await store.removeVersion(v.id)
  } catch (e) {
    /* 静默：守卫拦截快照保留（两击删除无 toast） */
  } finally {
    busyVerDel.delete(v.id)
  }
}

/* 本源任务历史 = occurrences（view=runs）：manual 行 ∪ 持续任务各轮账本，每条=一次执行。
   账本轮（round_of）的终止/导出/投放等深操作归属其连续父行（导出/推送=整份累积）。 */
const sourceRuns = computed(() => store.runs.filter(r => r.source_id === props.id))
const taskIdOf = store.taskIdOf
const isRound = (r) => !!(r && r.round_of && r.round_of !== r.id)   // 账本轮（occurrence 非 crawl_runs 行）
const roundNoOf = store.roundNo
function opRun(r) {
  return (r && r.round_of && r.round_of !== r.id) ? { ...r, id: r.round_of } : r
}
/* 账本轮导出可点：本轮有产出即可（导出=整份累积，由父行 id 承担）；
   普通任务行维持 canExportRun（需 success）。 */
function exportable(r) {
  if (!r || r.status === 'running') return false
  if (isRound(r)) return (Number(r.produced) || 0) > 0
  return canExportRun(r)
}
const deliverTask = ref(null)  // 任务投放弹窗（推送落库 / 导出文件）

async function onDelivered() {
  deliverTask.value = null
  // 推送成功：run 落库表列回填 + 新增「具体投放」快照 → 任务与版本列表一起刷新
  await Promise.all([store.loadRuns(), loadVersions()])
}
async function loadRuns() {
  if (!props.id) return
  busyRuns.value = true
  try { await store.loadRuns() }
  finally { busyRuns.value = false }
}
watch(() => props.id, loadRuns, { immediate: true })

/* 状态文案：running/error/cancelled 归一（与任务历史页一致） */
function statusText(st) {
  return st === 'running' ? '运行中' : st === 'error' ? '失败' : st === 'cancelled' ? '已终止' : '完成'
}

/* 错误信息：产出 0 也绝不空白（与任务历史页同文案） */
/* quality_flags 容错读取（任务行 JSON 列已由后端解析为对象） */
function _qf(t) {
  const q = (t && t.quality_flags) || {}
  return q && typeof q === 'object' ? q : {}
}
function runIncr(t) {
  const q = _qf(t)
  const n = Number(q.seen_new) || 0
  const s = Number(q.seen_skipped) || 0
  return (n > 0 || s > 0) ? { new: n, skipped: s } : null
}
function errText(t) {
  if (t.status === 'running') return '—'
  if (t.status === 'cancelled') return '已手动终止'
  if (t.error) return t.error
  if (_qf(t).all_seen) return '本轮无新增（增量全已见）'
  if (t.produced === 0) return '未提取到有效数据'
  return '—'
}

/* 手动终止运行中任务（二次确认，已抓取部分保留）。账本轮终止 → 归属其连续父行（终止当前轮）。 */
async function stopTask(r) {
  const runId = taskIdOf(r)
  if (!(await confirm.ask({ title: `终止任务 #${runId}`, message: `已抓取 ${r.fetched || 0} 条\n终止后不再继续抓取，已抓取部分照常保留。`, danger: true, confirmText: '终止任务' }))) return
  busyStop.add(r.id)
  try {
    await store.stopTask(runId)
    app.t('已发送终止指令', 'success')
    await store.loadRuns()
  } catch (e) {
    app.t(e.message || '终止失败', 'error')
  } finally {
    busyStop.delete(r.id)
  }
}

/* 导出结果 CSV（Bearer 鉴权，fetch → blob → 触发下载）。账本轮导出 → 连续父行整份累积。 */
async function downloadCsv(r) {
  const runId = taskIdOf(r)
  busyCsv.add(r.id)
  try {
    const res = await app.api('/api/v1/crawl/tasks/' + runId + '/export', { _silent: true })
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'task_' + runId + '_' + (r.target_table || 'results') + '.csv'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    app.t('已导出 CSV', 'success')
  } catch (e) {
    app.t(e.message || '导出失败', 'error')
  } finally {
    busyCsv.delete(r.id)
  }
}

/* 跳任务历史页并带上本源筛选（驾驶舱「运行记录」同机制） */
function goTasks() {
  store.runsFilter = props.id
  go('/tasks')
}

/* 落库表 → NL2SQL 工作台深链（与任务历史页/版本快照同机制） */
function openInNl2sql(table) {
  if (!table) return
  localStorage.setItem('nl2sql_preset_table', table)
  window.location.href = '/'
}
</script>
