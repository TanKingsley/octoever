<template>
  <div>
    <section class="sec">
      <div class="sec-head">
        <h3>抓取任务 <span class="count">{{ store.tasksTotal }}<template v-if="isFiltered"> / {{ store.tasksAllTotal }}</template></span></h3>
        <span class="hint">crawl_runs 持久化任务记录（立即抓取 / 定时调度）</span>
        <span v-if="filterSource" class="filter-chip" :title="'仅看采集源：' + filterSource">
          <span v-html="app.icons.history" style="opacity:.8"></span>
          仅看：{{ filterSource }}
          <button class="chip-x" @click="clearSrc" title="清除过滤">×</button>
        </span>
        <span v-if="isDayDrill" class="filter-chip" :title="'按开始时间过滤：' + timeFilter + '（可叠加上方采集源过滤）'">
          <span v-html="app.icons.history" style="opacity:.8"></span>
          {{ timeFilter }}
          <button class="chip-x" @click="clearDay" title="清除日期过滤">×</button>
        </span>
        <div class="spacer"></div>
        <select class="mini-select" v-model="srcFilter" title="按采集源筛选">
          <option value="">全部采集源</option>
          <option v-for="s in sourceOptions" :key="s.id" :value="s.id">{{ s.name }}</option>
        </select>
        <select class="mini-select" v-model="stFilter" title="按状态筛选">
          <option value="">全部状态</option>
          <option value="running">运行中</option>
          <option value="success">完成</option>
          <option value="error">失败</option>
          <option value="cancelled">已终止</option>
        </select>
        <select class="mini-select" v-model="timeFilter" title="按开始时间筛选（选预设会覆盖热力图下钻的日期）">
          <option value="">全部时间</option>
          <option value="1h">最近 1 小时</option>
          <option value="24h">最近 24 小时</option>
          <option value="7d">最近 7 天</option>
        </select>
        <button class="btn btn-ghost btn-sm" :disabled="refreshing" @click="loadAll">
          <span v-if="refreshing" class="spinner"></span>
          <span v-else v-html="app.icons.refresh"></span>
          刷新
        </button>
      </div>

      <!-- 采集抓取热力图：任务历史月历导览（store.runs 缓存着色；列=当月逐日抓取量，行=采集源 Top15）——
           点行名=按源过滤下方记录；点格子=按「源 × 日」过滤（服务端 time=YYYY-MM-DD） -->
      <div v-if="store.runs.length && hmRows.length" class="health-map-panel">
        <div class="health-map-header">
          <div class="health-map-title">采集抓取热力图<span class="hm-month-chip">{{ hmLabel }}</span>
            <span class="hint" style="margin-left:12px;font-weight:400;letter-spacing:0;font-size:11.5px;color:var(--c-text-muted)">点行按源 · 点格按「源×日」过滤下方运行记录</span>
          </div>
          <div class="health-map-tools">
            <div class="heatmap-nav">
              <button class="btn btn-ghost btn-sm hm-nav-btn" title="上一个月" @click="hmMove(-1)">‹</button>
              <button v-if="!hmIsCur" class="btn btn-ghost btn-sm" title="回到当前月" @click="hmJumpCur">当月</button>
              <button class="btn btn-ghost btn-sm hm-nav-btn" :disabled="hmIsCur" title="下一个月" @click="hmMove(1)">›</button>
            </div>
          </div>
        </div>
        <div class="heatmap-wrapper">
          <div class="heatmap-row-labels">
            <div v-for="s in hmRows" :key="s.id" role="button" tabindex="0"
                 class="heatmap-row-label" :class="{ selected: srcFilter === s.id }"
                 :title="hmRowTip(s)" @click="hmDrillSrc(s.id)" @keyup.enter="hmDrillSrc(s.id)">{{ s.name }}</div>
            <div v-if="hmExtra > 0" class="heatmap-row-label muted" title="其余采集源按本月抓取量排序，未展开">+{{ hmExtra }}</div>
          </div>
          <div class="heatmap-container">
            <div v-for="d in hmDays" :key="d.key" class="heatmap-col" :class="{ 'wk-end': d.wd === 0 }">
              <div class="heatmap-col-label" :class="{ 'is-today': d.isToday }" :title="hmDayTitle(d)">{{ d.dom }}</div>
              <div v-for="s in hmRows" :key="s.id" class="heatmap-cell"
                   :class="{ none: !hmHasRunOn(s, d.key), selected: srcFilter === s.id && isDayDrill && timeFilter === d.key }"
                   :style="hmCellStyle(s, d.key)" :title="hmCellTip(s, d.key)"
                   role="button" @click="hmDrillCell(s.id, d.key)"></div>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>采集源</th>
                <th>触发</th>
                <th>状态</th>
                <th>开始时间</th>
                <th>结束时间</th>
                <th>抓取</th>
                <th>产出</th>
                <th>落库表</th>
                <th>错误信息</th>
                <th style="text-align:right">操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="t in store.tasks" :key="t.id" class="row-link"
                  @click="go('/sources/' + t.source_id)">
                <td><b>{{ t.source_name }}</b></td>
                <td class="muted">{{ t.trigger === 'schedule' ? '定时' : '手动' }}</td>
                <td>
                  <span class="task-status" :class="'ts-' + t.status">
                    <span v-if="t.status==='running'" class="spinner"></span>
                    {{ statusText(t.status) }}
                  </span>
                  <span v-if="t.status==='error' && t.next_retry_at" class="task-status ts-retry"
                        :title="'自动重试已排期：' + fmt(t.next_retry_at) + '（第 ' + t.retry_count + ' 次尝试后）'">
                    待重试 {{ retryAtTime(t.next_retry_at) }}
                  </span>
                  <span v-if="qualityFlags(t).empty" class="task-status ts-quality" :title="qualityTitle(t)">空产出</span>
                  <span v-if="incrDelta(t)" class="task-status ts-incr"
                        :title="'本轮新增 ' + incrDelta(t).new + ' · 跳过已见 ' + incrDelta(t).skipped">新增 {{ incrDelta(t).new }} · 跳过 {{ incrDelta(t).skipped }}</span>
                </td>
                <td class="muted">{{ fmt(t.started_at) }}</td>
                <td class="muted">{{ fmt(t.finished_at) }}</td>
                <td class="mono-num">{{ t.fetched }}</td>
                <td class="mono-num">
                  <span :class="{ zero: t.produced === 0 && t.status !== 'running' }">{{ t.produced }}</span>
                </td>
                <td>
                  <button v-if="t.target_table" class="table-link mono" :title="'在 NL2SQL 中查询 ' + t.target_table + '（数据源: ' + (t.datasource_id || '空间默认库') + '）'"
                          @click.stop="openInNl2sql(t.target_table)">
                    <span v-html="app.icons.link" style="opacity:.65"></span>{{ t.target_table }}
                  </button>
                  <span v-else class="muted mono">—</span>
                </td>
                <td class="muted err" :title="errText(t)">{{ errText(t) }}</td>
                <td class="ops" @click.stop>
                  <button class="icon-btn" title="查看任务详情" aria-label="查看任务详情" @click="openDrawer(t)"><span v-html="app.icons.eye"></span></button>
                  <button v-if="t.status === 'running'" class="icon-btn hover-red" title="终止任务" aria-label="终止任务" :disabled="busyStop.has(t.id)" @click="stopTask(t)">
                    <span v-if="busyStop.has(t.id)" class="spinner"></span><span v-else v-html="app.icons.stop"></span>
                  </button>
                  <button v-if="needsDelivery(t) && store.canEdit" class="icon-btn hover-green" title="推送落库 / 导出（未落库任务投放）" aria-label="推送落库" @click="deliverTask = t">
                    <span v-html="app.icons.database" style="opacity:.85"></span>
                  </button>
                  <button v-if="canExportRun(t)" class="icon-btn" title="导出结果 CSV" aria-label="导出结果 CSV" :disabled="busyCsv.has(t.id)" @click="downloadCsv(t)">
                    <span v-if="busyCsv.has(t.id)" class="spinner"></span><span v-else v-html="app.icons.download"></span>
                  </button>
                  <button v-if="t.status === 'error' || (t.status === 'success' && t.produced === 0)"
                          class="icon-btn" title="重新抓取该源" aria-label="重新抓取该源" :disabled="busyRetry.has(t.id)" @click="retry(t)">
                    <span v-if="busyRetry.has(t.id)" class="spinner"></span><span v-else v-html="app.icons.refresh"></span>
                  </button>
                </td>
              </tr>
              <!-- E5 列表骨架屏：首屏加载中先占位，避免空态/内容闪烁 -->
              <tr v-if="refreshing && !store.tasks.length" class="skel-row">
                <td colspan="10">
                  <div class="skel">
                    <div class="skel-bar" style="width:22%"></div>
                    <div class="skel-bar" style="width:10%"></div>
                    <div class="skel-bar" style="width:12%"></div>
                    <div class="skel-bar" style="width:16%"></div>
                    <div class="skel-bar" style="width:14%"></div>
                    <div class="skel-bar" style="width:9%"></div>
                  </div>
                </td>
              </tr>
              <tr v-else-if="!store.tasks.length">
                <td colspan="10" class="empty-state empty-cell">
                  <div class="icon" v-html="app.icons.history"></div>
                  <h3>{{ noDataTitle }}</h3>
                  <p v-if="isFiltered">试试调整上方筛选，或清除过滤查看全部任务。<button class="btn btn-ghost btn-sm" style="margin-left:8px" @click="clearAll">清除筛选</button></p>
                  <p v-else>在「采集源管理」或「驾驶舱」中对已启用采集源触发「立即抓取」后，运行记录会持久化到这里。</p>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="store.tasksTotal > pageSize" class="page-nav">
          <span class="hint">第 {{ page }} / {{ totalPages }} 页 · 共 {{ store.tasksTotal }} 条</span>
          <div class="btn-group">
            <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="gotoPage(page - 1)">上一页</button>
            <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="gotoPage(page + 1)">下一页</button>
          </div>
        </div>
      </div>
    </section>

    <!-- 任务详情抽屉 -->
    <div v-if="drawer" class="drawer-mask" @click.self="drawer = null">
      <aside class="drawer right" role="dialog" aria-modal="true" :aria-label="'任务详情 #' + drawer.id">
        <div class="drawer-head">
          <b>任务详情 #{{ drawer.id }}</b>
          <button class="btn btn-ghost btn-icon" @click="drawer = null" title="关闭" aria-label="关闭"><span v-html="app.icons.close"></span></button>
        </div>
        <div class="drawer-body">
          <div class="drawer-sec">任务</div>
          <div class="kv"><span class="kv-k">采集源</span><span class="kv-v">{{ drawer.source_name }}</span></div>
          <div class="kv"><span class="kv-k">触发方式</span><span class="kv-v">{{ drawer.trigger === 'schedule' ? '定时调度' : '手动触发' }}</span></div>
          <div class="kv">
            <span class="kv-k">状态</span>
            <span class="kv-v">
              <span class="task-status" :class="'ts-' + drawer.status">
                <span v-if="drawer.status==='running'" class="spinner"></span>
                {{ statusText(drawer.status) }}
              </span>
            </span>
          </div>
          <div class="kv"><span class="kv-k">开始时间</span><span class="kv-v">{{ fmt(drawer.started_at) }}</span></div>
          <div class="kv"><span class="kv-k">结束时间</span><span class="kv-v">{{ fmt(drawer.finished_at) }}</span></div>
          <div class="kv"><span class="kv-k">耗时</span><span class="kv-v">{{ duration(drawer) }}</span></div>

          <div class="drawer-sec">抓取统计</div>
          <div class="kv"><span class="kv-k">抓取</span><span class="kv-v mono-num">{{ drawer.fetched }}</span></div>
          <div class="kv"><span class="kv-k">产出</span><span class="kv-v mono-num">{{ drawer.produced }}</span></div>
          <div v-if="incrDelta(drawer)" class="kv">
            <span class="kv-k">增量</span>
            <span class="kv-v">
              <span class="task-status ts-incr">新增 {{ incrDelta(drawer).new }}</span>
              <span class="muted" style="margin-left:6px">跳过已见 {{ incrDelta(drawer).skipped }}</span>
            </span>
          </div>
          <div v-if="qualityFlags(drawer).empty" class="kv">
            <span class="kv-k">质量</span>
            <span class="kv-v quality-hint">{{ qualityTitle(drawer) }}</span>
          </div>
          <div v-if="drawer.status !== 'running'" class="kv">
            <span class="kv-k">结果</span>
            <span class="kv-v" :class="{ err: resultText(drawer) !== '正常完成' && !drawer.error }">{{ resultText(drawer) }}</span>
          </div>
          <div v-if="drawer.next_retry_at" class="kv">
            <span class="kv-k">自动重试</span>
            <span class="kv-v">已重试 <b>{{ drawer.retry_count }}</b> 次 · 下次 {{ fmt(drawer.next_retry_at) }}</span>
          </div>
          <div v-else-if="drawer.status === 'error' && drawer.retry_count" class="kv">
            <span class="kv-k">自动重试</span>
            <span class="kv-v">已重试 <b>{{ drawer.retry_count }}</b> 次（已耗尽，此为终局失败）</span>
          </div>

          <div class="drawer-sec">输出目标</div>
          <div class="kv">
            <span class="kv-k">落库表</span>
            <span class="kv-v mono">
              <button v-if="drawer.target_table" class="table-link mono" @click="openInNl2sql(drawer.target_table)">
                <span v-html="app.icons.link" style="opacity:.65"></span>{{ drawer.target_table }}
              </button>
              <span v-else>—</span>
            </span>
          </div>
          <div class="kv"><span class="kv-k">数据源</span><span class="kv-v">{{ drawer.datasource_id || '空间默认库' }}</span></div>

          <div v-if="drawer.error" class="drawer-sec">错误摘要</div>
          <div v-if="drawer.error" class="err-box">{{ drawer.error }}</div>

          <template v-if="drawer.failed_urls && drawer.failed_urls.length">
            <div class="drawer-sec">失败 URL 样本 <span class="count">{{ drawer.failed_urls.length }}</span></div>
            <div class="fail-list">
              <div v-for="(f, i) in drawer.failed_urls" :key="i" class="fail-item">
                <span class="fail-reason">{{ f.reason }}</span>
                <span class="mono fail-url" :title="f.url">{{ f.url }}</span>
              </div>
            </div>
          </template>

          <div class="drawer-foot">
            <button v-if="drawer.status === 'running'" class="btn btn-danger btn-sm" :disabled="busyStop.has(drawer.id)" @click="stopTask(drawer)">
              <span v-if="busyStop.has(drawer.id)" class="spinner"></span><span v-else v-html="app.icons.stop"></span> 终止任务
            </button>
            <template v-else>
              <button v-if="needsDelivery(drawer) && store.canEdit" class="btn btn-primary btn-sm" @click="deliverTask = drawer">
                <span v-html="app.icons.database" style="opacity:.9"></span> 推送落库
              </button>
              <button v-if="canExportRun(drawer)" class="btn btn-ghost btn-sm" :disabled="busyCsv.has(drawer.id)" @click="downloadCsv(drawer)">
                <span v-if="busyCsv.has(drawer.id)" class="spinner"></span><span v-else v-html="app.icons.download"></span> 导出 CSV
              </button>
            </template>
            <button v-if="drawer.status === 'error' || (drawer.status === 'success' && drawer.produced === 0)"
                    class="btn btn-primary btn-sm" :disabled="busyRetry.has(drawer.id)" @click="retry(drawer)">
              <span v-if="busyRetry.has(drawer.id)" class="spinner"></span><span v-else v-html="app.icons.refresh"></span> 重新抓取该源
            </button>
            <button v-else class="btn btn-ghost btn-sm" @click="drawer = null">关闭</button>
          </div>
        </div>
      </aside>
    </div>

    <!-- 任务投放（推送落库 / 导出文件）：未落库留存任务的跑后投放弹窗 -->
    <TaskDeliverModal v-if="deliverTask" :task="deliverTask" @close="deliverTask = null" @delivered="onDelivered" />
  </div>
</template>

<script setup>
import { computed, ref, reactive, onMounted, onUnmounted, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, canExportRun, needsDelivery } from '../stores/sources.js'
import { useConfirmStore } from '../stores/confirm.js'
import TaskDeliverModal from '../components/TaskDeliverModal.vue'
import { go } from '../router.js'

const app = useAppStore()
const store = useSourceStore()
const confirm = useConfirmStore()

/* ── 筛选器：采集源 / 状态 / 时间范围（G3 服务端过滤 + 分页，TasksView 专用 loadTasks） ── */
const srcFilter = ref(store.runsFilter || '')
const stFilter = ref('')
const timeFilter = ref('')  // 预设(1h/24h/7d) 或热力图下钻的自然日 YYYY-MM-DD（同走 time 参数）
const drawer = ref(null)
const deliverTask = ref(null)  // 任务投放弹窗（推送落库 / 导出文件，投放可选化）

async function onDelivered() {
  deliverTask.value = null
  drawer.value = null
  await reload()  // 落库表列随之出现；未落库 run 上的投放按钮收起
}

/* 卡片「运行记录」→ 驾驶舱置 runsFilter 时，同步进本页采集源下拉（srcFilter watch 会触发重查） */
watch(() => store.runsFilter, v => { if (v) srcFilter.value = v })

/* 采集源下拉：以 store.sources 为准（服务端分页后不再持有全量 runs），
   再合并 runs 缓存里已删除源的名字兜底 */
const sourceOptions = computed(() => {
  const m = {}
  for (const s of store.sources) if (!m[s.id]) m[s.id] = s.name || s.id
  for (const r of store.runs) if (!m[r.source_id]) m[r.source_id] = r.source_name || r.source_id
  return Object.entries(m).map(([id, name]) => ({ id, name }))
})
const filterSource = computed(() => {
  if (!srcFilter.value) return ''
  const r = sourceOptions.value.find(s => s.id === srcFilter.value)
  if (r) return r.name
  const s = store.sources.find(s => s.id === srcFilter.value)
  return s ? s.name : srcFilter.value
})
/* timeFilter 同时承载：预设值(''/1h/24h/7d) 与热力图下钻自然日(YYYY-MM-DD)；isDayDrill 用于日期 chip 显示 */
const isDayDrill = computed(() => /^\d{4}-\d{2}-\d{2}$/.test(timeFilter.value))
const isFiltered = computed(() => !!(srcFilter.value || stFilter.value || timeFilter.value))
const noDataTitle = computed(() => isFiltered.value ? '无符合条件的任务' : '尚无抓取任务')

/* ── 服务端分页：当前页=store.tasks，总数=store.tasksTotal ── */
const page = ref(1)
const pageSize = 10
const totalPages = computed(() => Math.max(1, Math.ceil(store.tasksTotal / pageSize)))
async function reload() {
  await store.loadTasks({
    page: page.value, pageSize,
    sourceId: srcFilter.value, status: stFilter.value, time: timeFilter.value,
  })
}
watch([srcFilter, stFilter, timeFilter], () => { page.value = 1; reload() })
async function gotoPage(p) {
  if (p < 1 || p > totalPages.value || p === page.value) return
  page.value = p
  await reload()
}

function clearSrc() { srcFilter.value = ''; store.runsFilter = '' }
function clearAll() { srcFilter.value = ''; stFilter.value = ''; timeFilter.value = ''; store.runsFilter = '' }
function clearDay() { timeFilter.value = '' }
/* 热力图下钻：行=仅按源过滤（清掉日期，回到该源全量）；格子=按「源 × 日」过滤（time=YYYY-MM-DD，服务端按自然日窗口过滤） */
function hmDrillSrc(id) { srcFilter.value = id; store.runsFilter = id; timeFilter.value = '' }
function hmDrillCell(id, day) { srcFilter.value = id; store.runsFilter = id; timeFilter.value = day }

/* ── 状态文案：running/error/cancelled 归一 ── */
function statusText(st) {
  return st === 'running' ? '运行中' : st === 'error' ? '失败' : st === 'cancelled' ? '已终止' : '完成'
}

/* ── 内容质量护栏（#7）：quality_flags 容错读取 + 空产出徽标文案 ── */
function qualityFlags(t) {
  const q = (t && t.quality_flags) || {}
  return q && typeof q === 'object' ? q : {}
}
function qualityTitle(t) {
  const q = qualityFlags(t)
  const parts = [`抓取 ${q.fetched ?? t.fetched ?? 0} 页但产出 0 条，疑似选择器/页面结构未命中`]
  if (q.dedup_ratio > 0) parts.push(`本次运行内容去重率 ${Math.round(q.dedup_ratio * 100)}%`)
  return parts.join('，')
}

/* ── 持续增量（v0.34）：quality_flags.seen_new/seen_skipped → 本轮新增/跳过已见口径 ── */
function incrDelta(t) {
  const q = qualityFlags(t)
  const n = Number(q.seen_new) || 0
  const s = Number(q.seen_skipped) || 0
  return (n > 0 || s > 0) ? { new: n, skipped: s } : null
}

/* ── 错误信息：产出 0 也绝不空白（增量全已见空轮 ≠ 抓取失效） ── */
function errText(t) {
  if (t.status === 'running') return '—'
  if (t.status === 'cancelled') return '已手动终止'
  if (t.error) return t.error
  if (qualityFlags(t).all_seen) return '本轮无新增（增量全已见）'
  if (t.produced === 0) return '未提取到有效数据'
  return '—'
}

/* 抽屉结果行文案：error 优先，其次增量空轮 / 产出 0 / 正常 */
function resultText(t) {
  if (t.error) return t.error
  if (qualityFlags(t).all_seen) return '本轮无新增（增量全已见）'
  if (t.produced === 0) return '未提取到有效数据'
  return '正常完成'
}

/* A5 防双击：重试 / 终止 / 导出按任务行独立 in-flight guard（行按钮与抽屉共用，抽屉对象带 id） */
const busyRetry = reactive(new Set())
const busyStop = reactive(new Set())
const busyCsv = reactive(new Set())

/* ── 重试：失败 / 产出 0 的任务重新触发一次抓取（二次确认） ── */
async function retry(t) {
  const name = t.source_name || t.source_id
  if (!(await confirm.ask({ title: '重新抓取', message: `重新触发一次抓取？\n采集源：${name}\n（会为该源新建一条任务记录）`, confirmText: '重新抓取' }))) return
  drawer.value = null
  busyRetry.add(t.id)
  try {
    await store.runSource(t.source_id)
    await reload()
  }
  finally { busyRetry.delete(t.id) }
}

/* ── 详情抽屉：列表行不携带 failed_urls，打开时拉详情补全 ── */
async function openDrawer(t) {
  drawer.value = t
  try {
    const d = await store.loadRun(t.id)
    if (d && d.id) drawer.value = d
  } catch (e) { /* 列表数据够用，静默降级 */ }
}

/* ── 手动终止：运行中任务置位取消信号（二次确认），已抓取部分保留 ── */
async function stopTask(t) {
  const name = t.source_name || t.source_id
  if (!(await confirm.ask({ title: `终止任务 #${t.id}`, message: `采集源：${name}（已抓取 ${t.fetched || 0} 条）\n终止后不再继续抓取，已抓取部分照常保留。`, danger: true, confirmText: '终止任务' }))) return
  busyStop.add(t.id)
  try {
    await store.stopTask(t.id)
    app.t('已发送终止指令', 'success')
    drawer.value = null
    await reload()
  } catch (e) {
    app.t(e.message || '终止失败', 'error')
  }
  finally { busyStop.delete(t.id) }
}

/* ── 导出结果 CSV：fetch → blob → 触发浏览器下载（Bearer 鉴权，不能裸 <a href>） ── */
async function downloadCsv(t) {
  busyCsv.add(t.id)
  try {
    const r = await app.api('/api/v1/crawl/tasks/' + t.id + '/export', { _silent: true })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'task_' + t.id + '_' + (t.target_table || 'results') + '.csv'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    app.t('已导出 CSV', 'success')
  } catch (e) {
    app.t(e.message || '导出失败', 'error')
  }
  finally { busyCsv.delete(t.id) }
}

/* ── 落库表 → NL2SQL 工作台深链（与版本快照「在 NL2SQL 查询」同机制） ── */
function openInNl2sql(table) {
  if (!table) return
  localStorage.setItem('nl2sql_preset_table', table)
  window.location.href = '/'
}

function duration(t) {
  if (!t.finished_at || !t.started_at) return '—'
  const a = new Date(String(t.started_at).replace(' ', 'T')).getTime()
  const b = new Date(String(t.finished_at).replace(' ', 'T')).getTime()
  if (isNaN(a) || isNaN(b) || b < a) return '—'
  const s = Math.round((b - a) / 1000)
  if (s < 60) return s + ' 秒'
  return Math.floor(s / 60) + ' 分 ' + (s % 60) + ' 秒'
}

/* E5：刷新按钮 busy 绑定错位修复 —— loadAll 不置 store.loading（那是首页 loadAll 全量口径），
   本地 refreshing 驱动 spinner+禁用，与 SourcesView G2.3 同模式 */
const refreshing = ref(false)
async function loadAll() {
  refreshing.value = true
  try { await Promise.all([reload(), store.loadSources(), store.loadRuns(true)]) }
  finally { refreshing.value = false }
}

let timer = null
function startPoll() {
  stopPoll()
  timer = setInterval(async () => {
    await reload()
    if (!store.tasks.some(r => r.status === 'running')) stopPoll()
  }, 3000)
}
function stopPoll() {
  if (timer) { clearInterval(timer); timer = null }
}

onMounted(async () => {
  await loadAll()
  if (store.tasks.some(r => r.status === 'running')) startPoll()
})
onUnmounted(stopPoll)

function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }
/* 待重试徽标只显示 HH:MM（如 15:20），日期在 title 里 */
function retryAtTime(s) {
  const m = String(s || '').slice(11, 16)
  return m || ''
}

/* ═══ 采集抓取热力图（任务历史月历导览，2026-09-04 从采集源管理迁来）
   列=当月 1~末日、行=采集源 Top15（本月抓取量降序）；色深=当日抓取页面数相对当月单日最大值的归一化渐变。
   数据=store.runs 全量近 200 条缓存（loadAll 一并刷新）；点行名→仅按源过滤下方运行记录、
   点格子→按「源×日」过滤（timeFilter=YYYY-MM-DD 取代预设，服务端按自然日窗口过滤）。 */
const WD = ['日', '一', '二', '三', '四', '五', '六']
const pad2 = n => String(n).padStart(2, '0')
const monthKeyOf = d => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}`
const curMonthStart = () => { const n = new Date(); return new Date(n.getFullYear(), n.getMonth(), 1) }
const todayKey = () => { const n = new Date(); return `${n.getFullYear()}-${pad2(n.getMonth() + 1)}-${pad2(n.getDate())}` }

const hmMonth = ref(curMonthStart())
const hmLabel = computed(() => `${hmMonth.value.getFullYear()} 年 ${hmMonth.value.getMonth() + 1} 月`)
const hmIsCur = computed(() => monthKeyOf(hmMonth.value) === monthKeyOf(new Date()))
const hmDays = computed(() => {
  const d = hmMonth.value
  const y = d.getFullYear(), m = d.getMonth()
  const n = new Date(y, m + 1, 0).getDate()
  const tk = todayKey()
  const arr = []
  for (let i = 1; i <= n; i++) {
    const key = `${y}-${pad2(m + 1)}-${pad2(i)}`
    arr.push({ key, dom: pad2(i), wd: new Date(y, m, i).getDay(), isToday: key === tk })
  }
  return arr
})
function hmDayTitle(d) { return `${d.key} 周${WD[d.wd]}${d.isToday ? '（今天）' : ''}` }
function hmMove(delta) {
  const t = new Date(hmMonth.value.getFullYear(), hmMonth.value.getMonth() + delta, 1)
  const cur = curMonthStart()
  hmMonth.value = t > cur ? cur : t  // 不超前当前月
}
function hmJumpCur() { hmMonth.value = curMonthStart() }
/* 月历翻篇自动跟进：仅当用户正停靠「当时的当前月」才顺滑滚进新月份；主动翻历史月则停留不打扰 */
let hmPrevCurKey = monthKeyOf(new Date())
let hmTickTimer = null
function hmMonthRoll() {
  const curKey = monthKeyOf(new Date())
  if (curKey === hmPrevCurKey) return
  if (monthKeyOf(hmMonth.value) === hmPrevCurKey) hmMonth.value = curMonthStart()
  hmPrevCurKey = curKey
}
onMounted(() => { hmTickTimer = setInterval(hmMonthRoll, 60000) })
onUnmounted(() => { if (hmTickTimer) { clearInterval(hmTickTimer); hmTickTimer = null } })

/* runs 先按源归桶一次（只扫一遍 200 条缓存），避免逐源 × 逐日重复过滤 */
const hmSrcRuns = computed(() => {
  const m = new Map()
  for (const r of store.runs) {
    if (!m.has(r.source_id)) m.set(r.source_id, [])
    m.get(r.source_id).push(r)
  }
  return m
})
function runsOn(s, day) {
  return (hmSrcRuns.value.get(s.id) || []).filter(r => String(r.started_at || '').slice(0, 10) === day)
}
/* 行=采集源：本月抓取页面总数（排序/悬停提示用）→ 按量降序排 Top15，活跃在上、闲置沉底 */
const hmMonthVol = computed(() => {
  const m = new Map()
  const mk = monthKeyOf(hmMonth.value)
  for (const s of store.sources) {
    const rs = hmSrcRuns.value.get(s.id)
    m.set(s.id, rs ? rs.reduce((a, r) => String(r.started_at || '').slice(0, 7) === mk ? a + (Number(r.fetched) || 0) : a, 0) : 0)
  }
  return m
})
const hmRows = computed(() =>
  [...store.sources].sort((a, b) => (hmMonthVol.value.get(b.id) || 0) - (hmMonthVol.value.get(a.id) || 0)).slice(0, 15))
const hmExtra = computed(() => Math.max(0, store.sources.length - hmRows.value.length))
function hmRowTip(s) {
  const v = hmMonthVol.value.get(s.id) || 0
  return `${s.name} · 本月抓取 ${v} 页${v ? '（点击按此源过滤下方记录）' : '（本月无执行）'}`
}
/* 单日抓取量 → 浅→深蓝连续渐变：α = 0.16 + 0.84·√(当日量/当月单日最大量)；未执行留空位；抓到 0 最浅底+细描边 */
const hmVolMax = computed(() => {
  let mx = 0
  for (const s of hmRows.value) for (const day of hmDays.value) {
    const v = runsOn(s, day).reduce((a, r) => a + (Number(r.fetched) || 0), 0)
    if (v > mx) mx = v
  }
  return mx
})
function hmHasRunOn(s, day) { return !!runsOn(s, day).length }
function hmCellStyle(s, day) {
  const runs = runsOn(s, day)
  if (!runs.length) return null
  const v = runs.reduce((a, r) => a + (Number(r.fetched) || 0), 0)
  if (v <= 0) return {
    background: 'color-mix(in srgb, var(--c-accent) 12%, transparent)',
    boxShadow: 'inset 0 0 0 1px color-mix(in srgb, var(--c-accent) 38%, transparent)',
  }
  const mx = hmVolMax.value || 1
  const a = 0.16 + 0.84 * Math.min(1, Math.sqrt(v / mx))
  return { background: `color-mix(in srgb, var(--c-accent) ${Math.round(a * 100)}%, transparent)` }
}
function hmCellTip(s, day) {
  const runs = runsOn(s, day)
  if (!runs.length) return `${s.name} · ${day}：未执行`
  const v = runs.reduce((a, r) => a + (Number(r.fetched) || 0), 0)
  const ok = runs.filter(r => r.status === 'success').length
  const err = runs.filter(r => r.status === 'error').length
  const can = runs.filter(r => r.status === 'cancelled').length
  return `${s.name} · ${day}：抓取 ${v} 页 · ${runs.length} 次运行（成功 ${ok} / 失败 ${err} / 终止 ${can}）——点击按「源×日」过滤`
}
</script>
