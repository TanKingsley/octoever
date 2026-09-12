<template>
  <div class="wb-page">
    <!-- 区域1：顶部标题 & 快捷操作栏 -->
    <header class="wb-head">
      <div>
        <h2>数据采集工作台</h2>
        <p class="sub">从公网站点到可查询数据集的统一工作台</p>
      </div>
      <div class="wb-head-actions">
        <!-- 新建/模板入口收敛到下方快速创建 + 采集源管理「从模板创建」，此处只保留刷新 -->
        <span v-if="lastSync" class="wb-last-sync" :title="'大盘数据最后同步时间（每 60s 自动静默刷新）'">
          <i class="sync-dot" aria-hidden="true"></i>更新于 {{ lastSync }}
        </span>
        <button class="btn wb-btn-ghost btn-sm" :disabled="refreshing" @click="manualRefresh">
          <span v-if="refreshing" class="spinner"></span>
          <span v-else v-html="app.icons.reload"></span> 刷新大盘
        </button>
      </div>
    </header>

    <template v-if="!empty">
      <!-- 区域2：左侧 5/6（流转资产 + 今日概览/任务状态） + 右侧 1/6 资源与风险单卡 -->
      <section class="wb-flow-row" aria-label="数据资产流转与资源风险">
        <div class="wb-flow-sec">
          <!-- 2.1 流转资产：四张小卡 + 波浪连接线（cockpit_widget 定稿） -->
          <div class="wb-flow-glass">
            <div class="wb-flow-title">流转资产</div>
            <div class="wb-flow">
              <template v-for="(n, i) in nodes" :key="n.key">
                <WorkflowNodeCard :node-class="n.nodeClass" :label="n.label" :count="n.count"
                                  :caption="n.caption" :href="n.href"
                                  :first="i === 0" :last="i === nodes.length - 1" />
                <!-- 节点间流动管线：5 线（上 2 曲线 + 中直线 + 下 2 曲线），上下两两曲线间填两节点主题渐变色（偏下一节点），中直线带白色星光点 -->
                <div v-if="i < nodes.length - 1" class="pipe" aria-hidden="true">
                  <svg viewBox="0 0 200 160" preserveAspectRatio="none">
                    <defs>
                      <!-- 玻璃管内淡色填充带（两两曲线之间）：source→next 弱渐变。
                           userSpaceOnUse 铺满管宽（x1=0→x2=200），否则中直线等零高度包围盒上渐变退化消失 -->
                      <linearGradient :id="'pf' + i" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="200" y2="0">
                        <stop offset="0%" :style="{ 'stop-color': n.hue, 'stop-opacity': .08 }"/>
                        <stop offset="100%" :style="{ 'stop-color': nodes[i + 1].hue, 'stop-opacity': .18 }"/>
                      </linearGradient>
                      <!-- 玻璃管壁实线（内壁+中芯，偏实）：source→next 渐变描边 -->
                      <linearGradient :id="'pg' + i" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="200" y2="0">
                        <stop offset="0%" :style="{ 'stop-color': n.hue, 'stop-opacity': .5 }"/>
                        <stop offset="100%" :style="{ 'stop-color': nodes[i + 1].hue, 'stop-opacity': .65 }"/>
                      </linearGradient>
                      <!-- 玻璃管壁浅线（外缘，偏浅）：source→next 弱渐变描边 -->
                      <linearGradient :id="'pl' + i" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="200" y2="0">
                        <stop offset="0%" :style="{ 'stop-color': n.hue, 'stop-opacity': .12 }"/>
                        <stop offset="100%" :style="{ 'stop-color': nodes[i + 1].hue, 'stop-opacity': .22 }"/>
                      </linearGradient>
                      <!-- 流动渐变：source→next 亮色彗尾（周期=管宽 200），渐变元素挂 .flow-anim 由 CSS transform translateX(0→200px) 平移满一周无缝循环
                           → 颜色沿管线滑动流动（非虚线）。spreadMethod=repeat 使 0%/100% 透明衔接，平移满一周图案不变 → 循环无跳变。
                           不用 SMIL animateTransform：新版 Chromium（v135+）默认停用 SMIL，gradientTransform 不再随 animateTransform 平移 -->
                      <linearGradient :id="'pfw' + i" class="flow-anim" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="200" y2="0" spreadMethod="repeat">
                        <stop offset="0%" :style="{ 'stop-color': n.hue, 'stop-opacity': 0 }"/>
                        <stop offset="10%" :style="{ 'stop-color': n.hue, 'stop-opacity': 0 }"/>
                        <stop offset="22%" :style="{ 'stop-color': n.hue, 'stop-opacity': 1 }"/>
                        <stop offset="48%" :style="{ 'stop-color': nodes[i + 1].hue, 'stop-opacity': 1 }"/>
                        <stop offset="66%" :style="{ 'stop-color': nodes[i + 1].hue, 'stop-opacity': 0 }"/>
                        <stop offset="100%" :style="{ 'stop-color': n.hue, 'stop-opacity': 0 }"/>
                      </linearGradient>
                    </defs>
                    <path v-for="(f, j) in PIPE_FILLS[i]" :key="'f' + j" class="pipe-fill"
                          :fill="'url(#pf' + i + ')'" :d="f"/>
                    <!-- 5 线每管独立指定实/浅：PIPE_LINE_SOLID[i] 命中=内壁实线 line-core（pgN 强渐变），否则=外缘浅线 line-faint（plN 弱渐变） -->
                    <path v-for="(c, j) in PIPE_CURVES[i]" :key="'l' + j"
                          class="pipe-line" :class="PIPE_LINE_SOLID[i].includes(j) ? 'line-core' : 'line-faint'"
                          :stroke="PIPE_LINE_SOLID[i].includes(j) ? 'url(#pg' + i + ')' : 'url(#pl' + i + ')'"
                          :d="c.d"/>
                    <!-- 流光覆盖：只加在实线（line-core）上，用 pfwN 滑动渐变描边 → 亮色彗尾沿管线流动（无虚线）；浅线保持静止作结构对比 -->
                    <template v-for="(c, j) in PIPE_CURVES[i]" :key="'g' + j">
                      <path v-if="PIPE_LINE_SOLID[i].includes(j)" class="pipe-line line-flow"
                            :stroke="'url(#pfw' + i + ')'" :d="c.d"/>
                    </template>
                    <circle v-for="x in PIPE_SPARKS" :key="'s' + x" class="spark"
                            :cx="x" :cy="PIPE_MID" r="1.6"/>
                  </svg>
                </div>
              </template>
            </div>
          </div>

          <!-- 2.2 今日抓取概览 | 任务运行状态 双栏 -->
          <div class="wb-grid2">
            <div class="wb-panel wb-today">
              <div class="wb-panel-head">
                <div class="wb-panel-title">今日抓取概览</div>
                <span class="wb-today-prod" title="今日增量产出（去重后条目数）">{{ todayProduced.toLocaleString() }} 条产出</span>
                <a class="wb-panel-link" @click="go('/tasks')">任务历史</a>
              </div>
              <div class="wb-today-stats">
                <div class="wb-today-stat">
                  <div class="wb-today-lbl">成功</div>
                  <div class="wb-today-val ok">{{ todaySuccess.toLocaleString() }}</div>
                </div>
                <div class="wb-today-stat">
                  <div class="wb-today-lbl">部分采集</div>
                  <div class="wb-today-val partial">{{ todayPartial.toLocaleString() }}</div>
                </div>
                <div class="wb-today-stat">
                  <div class="wb-today-lbl">未采集到</div>
                  <div class="wb-today-val empty">{{ todayEmpty.toLocaleString() }}</div>
                </div>
                <div class="wb-today-stat">
                  <div class="wb-today-lbl">失败</div>
                  <div class="wb-today-val err">{{ todayFailed.toLocaleString() }}</div>
                </div>
              </div>
              <div class="wb-today-chart-wrap">
                <div class="wb-chart-legend" aria-hidden="true">
                  <span class="lg lg-fetch"><i></i>抓取量</span>
                  <span class="lg lg-prod"><i></i>增量产出</span>
                </div>
                <div class="wb-today-y" aria-hidden="true">
                  <span v-for="t in yTicks" :key="t.label" :style="{ top: t.top + '%' }">{{ t.label }}</span>
                </div>
                <div class="wb-today-chart" @mousemove="onChartMove" @mouseleave="hover.i = -1">
                  <svg ref="svgEl" viewBox="0 0 300 90" preserveAspectRatio="none" aria-label="近 7 日每日抓取量趋势">
                    <defs>
                      <linearGradient id="wbArea" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stop-color="var(--c-running)" stop-opacity=".55"/>
                        <stop offset="62%" stop-color="var(--c-running)" stop-opacity=".18"/>
                        <stop offset="100%" stop-color="var(--c-running)" stop-opacity=".04"/>
                      </linearGradient>
                    </defs>
                    <line v-for="t in yTicks" :key="'g' + t.label" x1="0" :y1="t.y" x2="300" :y2="t.y"
                          vector-effect="non-scaling-stroke" class="wb-today-grid"/>
                    <path :d="areaPath" fill="url(#wbArea)"/>
                    <path :d="linePath" class="wb-today-line" vector-effect="non-scaling-stroke" fill="none"/>
                    <path :d="producedPath" class="wb-prod-line" vector-effect="non-scaling-stroke" fill="none"/>
                    <line v-if="hover.i >= 0" :x1="hover.x" :y1="12" :x2="hover.x" :y2="80"
                          vector-effect="non-scaling-stroke" class="wb-today-guide"/>
                    <circle v-if="hover.i >= 0" :cx="hover.x" :cy="hover.y" r="4" class="wb-today-dot"/>
                  </svg>
                  <div v-if="hover.i >= 0" class="wb-today-tip"
                       :style="{ left: hover.left + 'px', top: (hover.y / 90 * 100) + '%' }">
                    <div class="wb-tip-date">{{ chartDates[hover.i] }}</div>
                    <div class="wb-tip-row">抓取量 <b>{{ (chartFetched[hover.i] || 0).toLocaleString() }}</b></div>
                    <div class="wb-tip-row">增量产出 <b>{{ (chartProduced[hover.i] || 0).toLocaleString() }}</b></div>
                  </div>
                </div>
              </div>
              <div class="wb-today-x" aria-hidden="true">
                <span v-for="l in chartXLabels" :key="l.text"
                      :style="{ left: l.pct + '%' }">{{ l.text }}</span>
              </div>
            </div>

            <div class="wb-panel wb-status">
              <div class="wb-panel-head">
                <div class="wb-panel-title">任务运行状态</div>
                <a class="wb-panel-link" @click="go('/tasks')">查看全部任务状态 &gt;</a>
              </div>
              <div class="wb-task-list">
                <div v-for="t in statusTasks" :key="(t.round_of ? 'o' : 'n') + t.id" class="wb-task-row" role="button"
                     @click="openDetail(t)">
                  <div class="wb-task-top">
                    <span class="wb-task-ic" :style="{ background: tintOf(t.status), color: statusColor(t.status) }"
                          v-html="app.icons.database"></span>
                    <span class="wb-task-name" :title="taskNameTip(t)">{{ t.source_name || '任务 #' + t.id }}</span>
                    <span class="wb-task-st" :class="t.status">{{ runStatus(t.status) }}</span>
                    <span v-if="isCont(t)" class="wb-rounds" :title="'已合并 ' + (t.rounds || 0) + ' 轮定时抓取（单行持续任务，本行=累计 + 最近一轮终局）'">已并 {{ t.rounds || 0 }} 轮</span>
                  </div>
                  <div class="wb-task-mid">
                    <span class="tm">{{ t.trigger === 'schedule' ? '定时' : '手动' }}</span>
                    <span v-if="t.status === 'running'" class="tm live" :title="'开始于 ' + runWhen(t)">{{ runElapsed(t) }}</span>
                    <span v-else class="tm" :title="isCont(t) ? '最近一轮开始 ' + runWhen(t) : undefined">{{ runWhen(t) }}</span>
                    <span v-if="isCont(t) && t.status === 'running' && (rl(t).fetched || rl(t).produced)" class="tm live"
                          :title="'本轮实时：已抓 ' + fullV(rl(t).fetched) + ' 页 · 产出 ' + fullV(rl(t).produced) + ' 条'">
                      本轮 +{{ fmtCnt(rl(t).fetched) }}/+{{ fmtCnt(rl(t).produced) }}</span>
                    <span v-if="t.target_table" class="tm tbl" :title="'落库表 ' + t.target_table">落库 {{ t.target_table }}</span>
                  </div>
                  <div class="wb-task-foot">
                    <div class="wb-task-stats">
                      <span class="wb-stat" :title="statTip(t, 'fetched')">
                        <b :key="liveKey(t, 'f', t.fetched)" :class="{ 'live-num': t.status === 'running' }">{{ fmtCnt(t.fetched) }}</b><em>抓取</em>
                      </span>
                      <span class="wb-stat" :title="statTip(t, 'produced')">
                        <b :key="liveKey(t, 'p', t.produced)" :class="{ 'live-num': t.status === 'running' }">{{ fmtCnt(t.produced) }}</b><em>产出</em>
                      </span>
                      <span class="wb-stat" :class="{ bad: runFail(t) > 0 }" :title="statTip(t, 'fail')">
                        <b>{{ fmtCnt(runFail(t)) }}</b><em>失败</em>
                      </span>
                    </div>
                    <div class="wb-task-bar" :class="{ run: t.status === 'running' }">
                      <i v-if="t.status === 'running'"></i>
                      <i v-else :style="{ width: taskPct(t) + '%', background: statusColor(t.status) }"></i>
                    </div>
                    <div v-if="t.status === 'error' && t.error" class="wb-task-err" :title="t.error">{{ t.error }}</div>
                  </div>
                </div>
                <div v-if="!statusTasks.length" class="wb-risk-none">近 7 天暂无任务记录</div>
              </div>
            </div>
          </div>
        </div>

        <!-- 2.3 右侧 1/6：资源与风险单卡（环形图 + 三条进度 + 告警） -->
        <aside class="wb-risk-col" aria-label="资源与风险">
          <div class="wb-risk-card wb-resource">
            <div class="wb-panel-head">
              <div class="wb-panel-title">资源与风险</div>
            </div>
            <div class="wb-donut">
              <svg viewBox="0 0 176 176" aria-label="资源占用环形图">
                <circle cx="88" cy="88" r="78" fill="none"
                        stroke="color-mix(in srgb, var(--wb-muted) 16%, transparent)" stroke-width="18"/>
                <circle v-for="s in donutSegs" :key="s.key" cx="88" cy="88" r="78" fill="none"
                        :stroke="s.color" stroke-width="18" stroke-linecap="round"
                        :stroke-dasharray="s.len + ' ' + s.C" :stroke-dashoffset="s.off"
                        transform="rotate(-90 88 88)"/>
                <!-- 环形图空腔聚合：显示三项中占用最高的「最紧约束」，一眼给决策信号（图例右下图腾色与各段对齐） -->
                <text x="88" y="84" text-anchor="middle" class="wb-donut-center">{{ donutTopLabel }}</text>
                <text x="88" y="102" text-anchor="middle" class="wb-donut-sub">{{ donutTopName }}</text>
              </svg>
              <div class="wb-donut-legend">
                <span v-for="s in donutSegs" :key="s.key" class="legend-item">
                  <span class="wb-dot" :style="{ background: s.color }"></span>{{ s.label }}
                </span>
              </div>
            </div>
            <div class="wb-res-sep"></div>
            <div class="wb-res-bar" role="button" @click="go('/usage')">
              <div class="wb-res-lbl"><span>磁盘预警</span><b>{{ diskPct === null ? '—' : diskPct + '%' }}</b></div>
              <div class="wb-res-track"><i :style="{ width: (diskPct ?? 0) + '%' }"></i></div>
            </div>
            <div class="wb-res-bar" role="button" @click="go('/usage')">
              <div class="wb-res-lbl"><span>代理预警</span><b>{{ proxyInfo.pct === null ? '—' : proxyInfo.pct + '%' }}</b></div>
              <div class="wb-res-track"><i :style="{ width: (proxyInfo.pct ?? 0) + '%' }"></i></div>
            </div>
            <div class="wb-res-bar" role="button" @click="go('/usage')">
              <div class="wb-res-lbl"><span>平台配额</span><b>{{ quotaDisabled ? '不限' : (quotaPct === null ? '—' : quotaPct + '%') }}</b></div>
              <div class="wb-res-track"><i :style="{ width: (quotaPct ?? 0) + '%' }"></i></div>
            </div>
            <p class="wb-rc-hint">代理为配置覆盖，非实时健康巡检</p>
            <div class="wb-res-sep"></div>
            <div class="wb-risks">
              <RiskAlertItem v-for="(r, i) in risks" :key="i" v-bind="r" />
              <div v-if="!risks.length" class="wb-risk-none">
                <span v-html="app.icons.check" style="opacity:.7"></span> 当前无告警，一切正常
              </div>
            </div>
          </div>
        </aside>
      </section>

      <!-- 区域3：快速创建入口（整体大卡容器 + 内部横排入口；空态时已放大到空态引导区，此处隐藏；无任何可建权限时不渲染空网格） -->
      <section v-if="quickCards.length" class="wb-quick-panel" aria-label="快速创建">
        <div class="wb-panel-head">
          <div class="wb-panel-title">快速创建</div>
          <span class="wb-quick-hint">从快捷入口直接新建采集资产</span>
        </div>
        <div class="wb-quick">
          <QuickCreateCard v-for="(c, i) in quickCards" :key="i" v-bind="c" />
        </div>
      </section>
    </template>

    <!-- 空页面兼容：无任何资产时放大快速创建 + 引导文案 -->
    <template v-else>
      <div class="wb-empty">
        <div class="e-ic" v-html="app.icons.link"></div>
        <h3>暂未创建任何采集资产</h3>
        <p>从公网站点到可查询数据集的完整数据工作台。点击下方按钮开始搭建您的数据采集任务，支持 5 种采集类型与智能反爬策略。</p>
        <div v-if="store.canEdit" class="wb-empty-btns">
          <button class="btn wb-btn-primary btn-sm" @click="ui.open('form')">
            <span v-html="app.icons.plus"></span> 新建采集源
          </button>
          <button class="btn wb-btn-ghost btn-sm" @click="ui.open('templates')">从模板创建</button>
        </div>
      </div>
    </template>

    <!-- 任务详情抽屉（480px） -->
    <TaskDetailDrawer v-if="detailTask" :task="detailTask" @close="detailTask = null" @changed="onDrawerChanged" />
  </div>
</template>

<script setup>
import { computed, ref, reactive, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { useDataSourceStore } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { go } from '../router.js'
import WorkflowNodeCard from '../components/WorkflowNodeCard.vue'
import RiskAlertItem from '../components/RiskAlertItem.vue'
import QuickCreateCard from '../components/QuickCreateCard.vue'
import TaskDetailDrawer from '../components/TaskDetailDrawer.vue'

const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const ui = useUiStore()

/* 真·单行持续任务父行判定 / 本轮实况（辅助定义见 sources.js；与任务历史 TasksView 同源） */
const isCont = store.isContinuousTask
const rl = store.roundLive

/* 空态：两个 store 初始加载完成（booted）后仍无采集源且无站点档案 → 才渲染空态引导。
   首帧 sources/dataSources 皆空但尚未加载完成，不能提前判定为空（否则每次进驾驶舱都闪空态）。 */
const empty = computed(() => store.booted && dsStore.booted && !store.sources.length && !dsStore.dataSources.length)

/* 任务详情抽屉 */
const detailTask = ref(null)
function openDetail(t) { detailTask.value = t }
function onDrawerChanged() { refresh(true) }

/* ── 流转资产四节点（小卡 + 波浪线） ── */
const distinctTables = computed(() => {
  const set = new Set()
  for (const r of [...store.runs, ...store.recentTasks]) if (r.target_table) set.add(r.target_table)
  return [...set]
})
/* 采集数据集/快照/累计产出：优先读 /crawl/usage totals（权威全量，轮询随 usage 刷新），usage 未加载时回退本地 */
const tableCount = computed(() => store.usage?.totals?.distinct_tables ?? distinctTables.value.length)
const snapshotCount = computed(() => store.usage?.totals?.snapshots ?? store.versions.length)
const totalProduced = computed(() => store.usage?.totals?.produced ?? store.runItems)
const nodes = computed(() => {
  const dss = dsStore.dataSources
  const srcs = store.sources
  const running = srcs.filter(s => s.run_state && s.run_state.running).length
  const enabledSrc = srcs.filter(s => s.enabled).length
  const draftSrc = srcs.filter(s => s.status === 'draft').length
  const dsEnabled = dss.filter(d => d.enabled).length
  const dsDisabled = dss.length - dsEnabled
  const totalRuns = (store.usage && store.usage.totals && store.usage.totals.runs) ?? store.runs.length
  /* nodeClass=本节点圆球配色 / hue=主题渐变端点（管线线条/填充都由它做 source→next 渐变描边与填充） */
  return [
    { key: 'ds', nodeClass: 'node-purple', hue: 'var(--c-primary)',
      label: '站点档案', count: dss.length, caption: `启用 ${dsEnabled} · 停用 ${dsDisabled}`, href: '/data-sources' },
    { key: 'src', nodeClass: 'node-blue', hue: 'var(--c-running)',
      label: '采集源', count: srcs.length, caption: `已启用 ${enabledSrc} · 草稿 ${draftSrc}`, href: '/sources' },
    { key: 'task', nodeClass: 'node-teal', hue: 'var(--c-teal)',
      label: '执行任务', count: totalRuns, caption: running ? `运行中 ${running}` : '近 7 天无运行中任务', href: '/tasks' },
    { key: 'dsets', nodeClass: 'node-output', hue: '#38bdf8',
      label: '采集数据集', count: tableCount.value, caption: `快照 ${snapshotCount.value} · 产出 ${totalProduced.value}`, href: '/tasks' },
  ]
})

/* 流动管线几何（不规则凹凸波浪，居中 y=80）：
   每段 5 线 = 2 上曲线 + 1 中直线 + 2 下曲线，两端都落在节点外圈白圆上（x=0/200 ↔ 两节点 outline）；
   上/下两两曲线间的填充带用两节点主题色做渐变（偏下一节点）；白色星光点只放在中直线上。
   波浪 = Catmull-Rom→三次贝塞尔 过站控点：上方线 凹→凸→凹（左凹口→中央凸峰→右凹口），
   下方线正好相反 凸→凹→凸（左凸口→中央凹谷→右凸口）；中间缓两侧陡的外廓不变，靠两侧凹凸口破除凸函数感 → 流动形态 */
const PIPE_MID = 80
/* 上/下各 2 曲线 + 中直线（每管 5 线）。每线 8 个站控点（x≈0/28/55/105/135/165/185/200）驱动凹凸波：
   两侧贴节点收窄≈1px、中段鼓宽≈16px；三管振幅/相位/陡缓各不相同 → 不规则 */
const PIPE_CURVES = [
  [ /* 站点档案→采集源：舒缓、左侧凹口浅右侧凹口深、波幅=原 2/3 */
    { d: 'M0 78 C4.7 76.3, 18.8 68.7, 28 68 C37.2 67.3, 42.2 78.2, 55 74 C67.8 69.8, 91.7 44.3, 105 43 C118.3 41.7, 125 60.7, 135 66 C145 71.3, 156.7 74.2, 165 75 C173.3 75.8, 179.2 70.5, 185 71 C190.8 71.5, 197.5 76.8, 200 78' },
    { d: 'M0 79 C4.7 78.2, 18.8 74.2, 28 74 C37.2 73.8, 42.2 81.3, 55 78 C67.8 74.7, 91.7 55.2, 105 54 C118.3 52.8, 125 67, 135 71 C145 75, 156.7 77.3, 165 78 C173.3 78.7, 179.2 74.8, 185 75 C190.8 75.2, 197.5 78.3, 200 79' },
    { d: `M0 ${PIPE_MID} L200 ${PIPE_MID}` },
    { d: 'M0 81 C4.7 81.7, 18.8 84.8, 28 85 C37.2 85.2, 42.2 78.5, 55 82 C67.8 85.5, 91.7 104.8, 105 106 C118.3 107.2, 125 93.3, 135 89 C145 84.7, 156.7 80.8, 165 80 C173.3 79.2, 179.2 83.8, 185 84 C190.8 84.2, 197.5 81.5, 200 81' },
    { d: 'M0 82 C4.7 83.5, 18.8 90, 28 91 C37.2 92, 42.2 83.7, 55 88 C67.8 92.3, 91.7 115.7, 105 117 C118.3 118.3, 125 101.3, 135 96 C145 90.7, 156.7 86, 165 85 C173.3 84, 179.2 90.5, 185 90 C190.8 89.5, 197.5 83.3, 200 82' },
  ],
  [ /* 采集源→执行任务：居中对称、波幅=原 2/3（波峰 y41，用户指定矮一点） */
    { d: 'M0 78 C5 75.8, 19.7 66, 30 65 C40.3 64, 50.3 76, 62 72 C73.7 68, 87.3 42.2, 100 41 C112.7 39.8, 126.7 59.3, 138 65 C149.3 70.7, 159.7 74.2, 168 75 C176.3 75.8, 182.7 69.5, 188 70 C193.3 70.5, 198 76.7, 200 78' },
    { d: 'M0 79 C5 77.8, 19.7 72.3, 30 72 C40.3 71.7, 50.3 80.3, 62 77 C73.7 73.7, 87.3 53.2, 100 52 C112.7 50.8, 126.7 65.7, 138 70 C149.3 74.3, 159.7 77.3, 168 78 C176.3 78.7, 182.7 73.8, 188 74 C193.3 74.2, 198 78.2, 200 79' },
    { d: `M0 ${PIPE_MID} L200 ${PIPE_MID}` },
    { d: 'M0 81 C5 82, 19.7 86.7, 30 87 C40.3 87.3, 50.3 79.2, 62 83 C73.7 86.8, 87.3 108.7, 100 110 C112.7 111.3, 126.7 95.7, 138 91 C149.3 86.3, 159.7 82.8, 168 82 C176.3 81.2, 182.7 86.2, 188 86 C193.3 85.8, 198 81.8, 200 81' },
    { d: 'M0 82 C5 83.8, 19.7 91.8, 30 93 C40.3 94.2, 50.3 84.3, 62 89 C73.7 93.7, 87.3 119.5, 100 121 C112.7 122.5, 126.7 103.8, 138 98 C149.3 92.2, 159.7 87.2, 168 86 C176.3 84.8, 182.7 91.7, 188 91 C193.3 90.3, 198 83.5, 200 82' },
  ],
  [ /* 执行任务→采集数据集：波峰略偏左、间距最宽、波幅=原 2/3 */
    { d: 'M0 78 C9.2 76.5, 41.3 69.8, 55 69 C68.7 68.2, 71.2 77.5, 82 73 C92.8 68.5, 108.7 43, 120 42 C131.3 41, 140 61.5, 150 67 C160 72.5, 173 74.2, 180 75 C187 75.8, 188.7 71.5, 192 72 C195.3 72.5, 198.7 77, 200 78' },
    { d: 'M0 79 C9.2 78.3, 41.3 75.2, 55 75 C68.7 74.8, 71.2 81.5, 82 78 C92.8 74.5, 108.7 55, 120 54 C131.3 53, 140 68, 150 72 C160 76, 173 77.3, 180 78 C187 78.7, 188.7 75.8, 192 76 C195.3 76.2, 198.7 78.5, 200 79' },
    { d: `M0 ${PIPE_MID} L200 ${PIPE_MID}` },
    { d: 'M0 81 C9.2 82.2, 41.3 87.5, 55 88 C68.7 88.5, 71.2 80.8, 82 84 C92.8 87.2, 108.7 106, 120 107 C131.3 108, 140 94.2, 150 90 C160 85.8, 173 83, 180 82 C187 81, 188.7 84.2, 192 84 C195.3 83.8, 198.7 81.5, 200 81' },
    { d: 'M0 82 C9.2 84.2, 41.3 93.7, 55 95 C68.7 96.3, 71.2 86, 82 90 C92.8 94, 108.7 117.8, 120 119 C131.3 120.2, 140 102.5, 150 97 C160 91.5, 173 87.2, 180 86 C187 84.8, 188.7 90.7, 192 90 C195.3 89.3, 198.7 83.3, 200 82' },
  ],
]
/* 渐变填充带 = 外曲线正走 + 内曲线反走闭合；中段宽、两端贴 0（带形随凹凸波起伏） */
const PIPE_FILLS = [
  [ 'M0 78 C4.7 76.3, 18.8 68.7, 28 68 C37.2 67.3, 42.2 78.2, 55 74 C67.8 69.8, 91.7 44.3, 105 43 C118.3 41.7, 125 60.7, 135 66 C145 71.3, 156.7 74.2, 165 75 C173.3 75.8, 179.2 70.5, 185 71 C190.8 71.5, 197.5 76.8, 200 78 M200 79 C197.5 78.3, 190.8 75.2, 185 75 C179.2 74.8, 173.3 78.7, 165 78 C156.7 77.3, 145 75, 135 71 C125 67, 118.3 52.8, 105 54 C91.7 55.2, 67.8 74.7, 55 78 C42.2 81.3, 37.2 73.8, 28 74 C18.8 74.2, 4.7 78.2, 0 79 Z',
    'M0 81 C4.7 81.7, 18.8 84.8, 28 85 C37.2 85.2, 42.2 78.5, 55 82 C67.8 85.5, 91.7 104.8, 105 106 C118.3 107.2, 125 93.3, 135 89 C145 84.7, 156.7 80.8, 165 80 C173.3 79.2, 179.2 83.8, 185 84 C190.8 84.2, 197.5 81.5, 200 81 M200 82 C197.5 83.3, 190.8 89.5, 185 90 C179.2 90.5, 173.3 84, 165 85 C156.7 86, 145 90.7, 135 96 C125 101.3, 118.3 118.3, 105 117 C91.7 115.7, 67.8 92.3, 55 88 C42.2 83.7, 37.2 92, 28 91 C18.8 90, 4.7 83.5, 0 82 Z' ],
  [ 'M0 78 C5 75.8, 19.7 66, 30 65 C40.3 64, 50.3 76, 62 72 C73.7 68, 87.3 42.2, 100 41 C112.7 39.8, 126.7 59.3, 138 65 C149.3 70.7, 159.7 74.2, 168 75 C176.3 75.8, 182.7 69.5, 188 70 C193.3 70.5, 198 76.7, 200 78 M200 79 C198 78.2, 193.3 74.2, 188 74 C182.7 73.8, 176.3 78.7, 168 78 C159.7 77.3, 149.3 74.3, 138 70 C126.7 65.7, 112.7 50.8, 100 52 C87.3 53.2, 73.7 73.7, 62 77 C50.3 80.3, 40.3 71.7, 30 72 C19.7 72.3, 5 77.8, 0 79 Z',
    'M0 81 C5 82, 19.7 86.7, 30 87 C40.3 87.3, 50.3 79.2, 62 83 C73.7 86.8, 87.3 108.7, 100 110 C112.7 111.3, 126.7 95.7, 138 91 C149.3 86.3, 159.7 82.8, 168 82 C176.3 81.2, 182.7 86.2, 188 86 C193.3 85.8, 198 81.8, 200 81 M200 82 C198 83.5, 193.3 90.3, 188 91 C182.7 91.7, 176.3 84.8, 168 86 C159.7 87.2, 149.3 92.2, 138 98 C126.7 103.8, 112.7 122.5, 100 121 C87.3 119.5, 73.7 93.7, 62 89 C50.3 84.3, 40.3 94.2, 30 93 C19.7 91.8, 5 83.8, 0 82 Z' ],
  [ 'M0 78 C9.2 76.5, 41.3 69.8, 55 69 C68.7 68.2, 71.2 77.5, 82 73 C92.8 68.5, 108.7 43, 120 42 C131.3 41, 140 61.5, 150 67 C160 72.5, 173 74.2, 180 75 C187 75.8, 188.7 71.5, 192 72 C195.3 72.5, 198.7 77, 200 78 M200 79 C198.7 78.5, 195.3 76.2, 192 76 C188.7 75.8, 187 78.7, 180 78 C173 77.3, 160 76, 150 72 C140 68, 131.3 53, 120 54 C108.7 55, 92.8 74.5, 82 78 C71.2 81.5, 68.7 74.8, 55 75 C41.3 75.2, 9.2 78.3, 0 79 Z',
    'M0 81 C9.2 82.2, 41.3 87.5, 55 88 C68.7 88.5, 71.2 80.8, 82 84 C92.8 87.2, 108.7 106, 120 107 C131.3 108, 140 94.2, 150 90 C160 85.8, 173 83, 180 82 C187 81, 188.7 84.2, 192 84 C195.3 83.8, 198.7 81.5, 200 81 M200 82 C198.7 83.3, 195.3 89.3, 192 90 C188.7 90.7, 187 84.8, 180 86 C173 87.2, 160 91.5, 150 97 C140 102.5, 131.3 120.2, 120 119 C108.7 117.8, 92.8 94, 82 90 C71.2 86, 68.7 96.3, 55 95 C41.3 93.7, 9.2 84.2, 0 82 Z' ],
]
/* 中直线上的白色星光点（x 坐标，y=PIPE_MID） */
const PIPE_SPARKS = [65, 100, 135]
/* 每管哪几条线偏实（其余偏浅）：用户指定 前两管=上方第一条+下方第一条 实、第三管=上方第一条+下方第二条 实。
   j=0 上方外缘 / j=1 上方内缘 / j=2 中直线（恒实）/ j=3 下方内缘 / j=4 下方外缘；自上而下 上方第1=j0、下方第1=j3、下方第2=j4 */
const PIPE_LINE_SOLID = [
  [0, 2, 3],
  [0, 2, 3],
  [0, 2, 4],
]

/* ── 今日抓取概览（usage.daily 后端聚合：末位=今日） ── */
const daily = computed(() => (store.usage && store.usage.daily) || [])
const todayDaily = computed(() => daily.value[daily.value.length - 1] || {})  // daily 恒含今天，末位即今日
const todaySuccess = computed(() => Number(todayDaily.value.success) || 0)
/* 采集成效两态（2026-09-10）：部分采集（有产出但不完整）/ 空采（一条都没提出）。
   两者原先都混在「成功」里，用户看到的「全是 100%」就是这么来的。 */
const todayPartial = computed(() => Number(todayDaily.value.partial) || 0)
const todayEmpty = computed(() => Number(todayDaily.value.empty) || 0)
const todayFailed = computed(() => Number(todayDaily.value.error) || 0)
const todayProduced = computed(() => Number(todayDaily.value.produced) || 0)

/* 抓取面积图：近 7 日按天展示（含今日；今日数字卡=头部 today* 读 daily 末位），横轴=每日时间点、
   纵轴=按这 7 日数据峰值动态刻度；面积=抓取量(fetched，渐变蓝) + 叠线=增量产出(produced)，Catmull-Rom 平滑三次曲线；
   成功/失败是任务数、抓取/产出是页/行数，量纲悬殊不可叠面积，成功/失败保留顶部数字卡 */
const chartDaily = computed(() => daily.value.slice(-7))
const chartFetched = computed(() => chartDaily.value.map(d => Number(d.fetched) || 0))
const chartProduced = computed(() => chartDaily.value.map(d => Number(d.produced) || 0))
const chartDates = computed(() => chartDaily.value.map(d => (d.date || '').slice(5)))  // 'YYYY-MM-DD' → 'MM-DD'
const chartMax = computed(() => Math.max(1, ...chartFetched.value))

/* x 点 viewBox 坐标（宽 300，左侧留 10），n 动态 */
function xPos(i, n) { return n > 1 ? 10 + i * 280 / (n - 1) : 10 }
function toPath(series) {
  const w = 300, h = 90
  const max = Math.max(1, ...series)
  const n = series.length
  const pts = series.map((v, i) => [
    xPos(i, n),
    h - 8 - (v / max) * (h - 16),
  ])
  let d = `M${pts[0][0]},${pts[0][1]}`
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)], p1 = pts[i], p2 = pts[i + 1], p3 = pts[Math.min(n - 1, i + 2)]
    d += ` C${(p1[0] + (p2[0] - p0[0]) / 6).toFixed(1)},${(p1[1] + (p2[1] - p0[1]) / 6).toFixed(1)} ` +
         `${(p2[0] - (p3[0] - p1[0]) / 6).toFixed(1)},${(p2[1] - (p3[1] - p1[1]) / 6).toFixed(1)} ${p2[0].toFixed(1)},${p2[1].toFixed(1)}`
  }
  return d
}
const linePath = computed(() => (chartFetched.value.length ? toPath(chartFetched.value) : ''))
const areaPath = computed(() => (linePath.value ? linePath.value + ' L300,90 L10,90 Z' : ''))
const producedPath = computed(() => (chartProduced.value.length ? toPath(chartProduced.value) : ''))
/* 横轴标签：近 7 日全显（n≤7），冗余抽稀守卫保留以防未来窗口扩大拥挤 */
const chartXLabels = computed(() => {
  const n = chartDaily.value.length
  if (!n) return []
  const k = Math.min(n, 7)
  return Array.from({ length: k }, (_, i) => {
    const idx = Math.round(i * (n - 1) / (k - 1))
    return { text: chartDates.value[idx], pct: xPos(idx, n) / 300 * 100 }
  })
})
/* 纵轴刻度：0/25/50/75/100% 峰值，与 toPath 同一映射（y=82 - frac*74） */
function fmtAxis(v) {
  if (v >= 1000) { const k = v / 1000; return (k >= 10 ? Math.round(k) : Math.round(k * 10) / 10) + 'k' }
  return String(Math.round(v))
}
const yTicks = computed(() => [0, .25, .5, .75, 1].map(f => {
  const y = 82 - f * 74
  return { y, top: y / 90 * 100, label: fmtAxis(chartMax.value * f) }
}))
/* 悬停提示：最近数据点 + 垂直引导线 + 数据 tooltip */
const svgEl = ref(null)
const hover = reactive({ i: -1, x: 0, y: 82, left: 0 })
function onChartMove(e) {
  const rect = svgEl.value && svgEl.value.getBoundingClientRect()
  if (!rect) return
  const n = chartFetched.value.length
  if (!n) return
  const step = n > 1 ? 280 / (n - 1) : 1
  const i = Math.min(n - 1, Math.max(0, Math.round((e.clientX - rect.left) / rect.width * 300 / step - 10 / step)))
  const x = xPos(i, n)
  const y = 82 - (chartFetched.value[i] || 0) / chartMax.value * 74
  hover.i = i; hover.x = x; hover.y = y
  hover.left = Math.min(Math.max(x / 300 * rect.width, 60), rect.width - 60)
}

/* ── 任务运行状态（运行中优先 + 最新，top5；进度=produced/fetched 入库比例） ──
   数据源 = store.mergedTasks（lines 视图，任务历史列表同款）：定时持续任务折叠成父行单行
   （fetched/produced=多轮累计、rounds=已并轮次），手动/非持续行照旧——与任务历史「已并轮」
   口径一致，持续源不再逐轮铺满 top5。失败告警样本仍读 occurrences 的 recentTasks（见 risks），
   逐轮失败不漏报；两者的 60s 刷新已分离见 refresh()。 */
const statusTasks = computed(() => {
  const ts = store.mergedTasks
  return [...ts.filter(t => t.status === 'running'), ...ts.filter(t => t.status !== 'running')].slice(0, 5)
})
function taskPct(t) {
  if (t.status === 'running') return null
  if (t.status === 'error' || t.status === 'cancelled') return 100
  // 空采：产出 0 → 进度条真正归零（此前 success+0产出 会走下面 f>0 分支得 0，但 f==0 时返回 100 是假象）
  if (t.status === 'empty') return 0
  const f = Number(t.fetched) || 0
  return f ? Math.min(100, Math.round((Number(t.produced) || 0) / f * 100)) : 100
}
function statusColor(s) {
  if (s === 'running') return 'var(--wb-ts-running)'
  if (s === 'success') return 'var(--wb-ts-success)'
  if (s === 'error') return 'var(--wb-ts-error)'
  if (s === 'paused') return 'var(--wb-ts-paused)'   // 任务暂停（可「继续」）：不回落成终止雾蓝灰
  if (s === 'partial') return 'var(--wb-ts-partial)' // 部分采集：琥珀，与正常绿/失败红都可区分
  if (s === 'empty') return 'var(--wb-ts-empty)'     // 未采集到：暗琥珀，不回落成终止雾蓝灰
  return 'var(--wb-ts-cancelled)'
}
function tintOf(s) { return `color-mix(in srgb, ${statusColor(s)} 14%, transparent)` }
function stateIcon(t) {
  if (t.status === 'success') return app.icons.check
  if (t.status === 'error') return app.icons.alert
  if (t.status === 'cancelled') return app.icons.clock
  if (t.status === 'paused') return app.icons.pause      // 不回落成 play（play 会被读成「待运行/可开始」）
  if (t.status === 'partial') return app.icons.alert     // 部分采集：默认分支会回落 play（读成「待运行」）
  if (t.status === 'empty') return app.icons.clock
  return app.icons.play
}
/* 任务运行状态卡内文案（同任务历史口径）：
   runStatus=状态文字；runWhen=开始时间紧凑 MM-DD HH:MM；
   runFail=失败 URL **样本**数（failed_urls，含抓取失败 + 选择器未命中，列上限 20 —— 不是真实失败总数） */
function runStatus(s) {
  return s === 'running' ? '运行中' : s === 'error' ? '失败'
    : s === 'cancelled' ? '已终止' : s === 'paused' ? '已暂停'
      : s === 'partial' ? '部分采集' : s === 'empty' ? '未采集到' : '完成'
}
function runWhen(t) {
  const s = String(t.started_at || t.finished_at || '').replace('T', ' ')
  return s ? (s.length >= 16 ? s.slice(5, 16) : s) : '—'
}
function runFail(t) { return Array.isArray(t.failed_urls) ? t.failed_urls.length : 0 }
/* 持续父行（merged 单行）文案：本行=多轮累计 + 最近一轮终局，tooltip 如实标注「累计」；
   非持续行沿用「本次」口径。kind∈{fetched,produced,fail} */
function taskNameTip(t) {
  if (!isCont(t)) return '任务 #' + t.id
  return (t.source_name || '任务 #' + t.id) + ' · 单行持续任务：已并 ' + (t.rounds || 0) +
    ' 轮定时抓取（本行=累计 + 最近一轮终局）'
}
function statTip(t, kind) {
  const run = t.status === 'running'
  if (!isCont(t)) {
    if (kind === 'fail') return '本次失败 URL 样本数（含抓取失败与选择器未命中，列上限 20）：' + fullV(runFail(t))
    const v = Number(t[kind === 'fetched' ? 'fetched' : 'produced']) || 0
    return (kind === 'fetched' ? '本次成功抓取的页面数：' : '本次落库产出条数：') + fullV(v) +
      (run ? '（运行中实时爬升）' : '')
  }
  if (kind === 'fail') return '最近一轮失败 URL 样本数（含抓取失败与选择器未命中，列上限 20）：' + fullV(runFail(t))
  const v = Number(t[kind === 'fetched' ? 'fetched' : 'produced']) || 0
  const lv = rl(t)
  const live = lv && (lv.fetched || lv.produced)
    ? '；' + (kind === 'fetched'
        ? '本轮实时抓取 ' + fullV(lv.fetched) + ' 页'
        : '本轮实时产出 ' + fullV(lv.produced) + ' 条')
    : ''
  return (kind === 'fetched' ? '累计抓取页面数' : '累计落库产出条数') + '（已并 ' + (t.rounds || 0) +
    ' 轮持续任务）：' + fullV(v) + live
}
/* 数字跳动键：非持续运行行 fetched/produced 实时爬升 → 值变重建触发 livePop；
   持续父行 running 时累计不动，本轮实况由「本轮 +N」标记体现，累计数字不逐 tick 跳动 */
function liveKey(t, k, v) {
  return isCont(t) ? k + '-c' + (t.rounds || 0) : (t.status === 'running' ? k + v : k)
}
/* 大数紧凑展示（2026-09-05）：抓取/产出/失败 数值随数据量变大后按量级动态缩写 —— ≥1万 → x.x万、
   ≥1亿 → x.x亿（去尾 0），<1万 保留千分位原数字；悬停 title（fullV）恒给精确值。宽度骤降根治三项横向重叠。 */
function fmtCnt(v) {
  const n = Number(v) || 0
  if (n >= 1e8) return trimWan(n / 1e8) + '亿'
  if (n >= 1e4) return trimWan(n / 1e4) + '万'
  return n.toLocaleString()
}
function trimWan(x) {
  const r = Math.round(x * 10) / 10
  return Number.isInteger(r) ? String(r) : r.toFixed(1)
}
function fullV(v) { return (Number(v) || 0).toLocaleString() }
/* 运行中任务的已耗时 MM:SS（随 3s 实时轮询每 tick 前进，配合首行绿色状态即「正在爬」的直观信号） */
function runElapsed(t) {
  const raw = String(t.started_at || '')
  const s = raw.replace('T', ' ').trim()
  if (!s) return '已跑 —'
  const iso = (s.length >= 19 ? s : s + ':00').replace(' ', 'T')
  const ms = Date.now() - new Date(iso).getTime()
  if (!(ms >= 0)) return '已跑 00:00'
  const sec = Math.floor(ms / 1000)
  return '已跑 ' + String(Math.floor(sec / 60)).padStart(2, '0') + ':' + String(sec % 60).padStart(2, '0')
}

/* ── 右侧资源与风险：磁盘 / 配额 / 代理 ── */
const diskPct = computed(() => {
  const p = store.usage && store.usage.patrol && store.usage.patrol.disk
  if (!p || p.error) return null
  return Math.round(Number(p.pct) || 0)
})
const quotaDisabled = computed(() => !store.quota.enabled)
const quotaPct = computed(() => {
  if (quotaDisabled.value || !Number(store.quota.daily_pages)) return null
  return Math.min(100, Math.round(Number(store.quota.used_today || 0) / Number(store.quota.daily_pages) * 100))
})
/* 代理覆盖（无健康巡检数据 → 诚实标注为「配置覆盖」）：已批准源 proxies=池 / proxy=固定 / 皆无=直连 */
const proxyInfo = computed(() => {
  const srcs = store.sources.filter(s => s.status === 'approved')
  const total = srcs.length
  const pool = srcs.filter(s => !!(s.fetch && (s.fetch.proxies || []).length)).length
  const fixed = srcs.filter(s => !(s.fetch && (s.fetch.proxies || []).length) && !!(s.fetch && s.fetch.proxy)).length
  return { total, pool, fixed, direct: total - pool - fixed,
    pct: total ? Math.round((pool + fixed) / total * 100) : null }
})
/* 环形图三段：磁盘/配额/代理 占用，逐段 dashoffset 堆叠
   主题配色固定三色：磁盘=蓝(--c-running) / 配额=紫(--c-primary) / 代理=青(--c-teal)；
   段间留白：linecap round 两端各外扩 stroke/2=7，GAP 须含外扩才有可见空白（≈10 圆周单位） */
const donutSegs = computed(() => {
  const C = 2 * Math.PI * 78
  const rows = [
    { key: 'disk', label: `磁盘 ${diskPct.value === null ? '—' : diskPct.value + '%'}`,
      color: 'var(--c-running)', pct: diskPct.value },
    { key: 'quota', label: quotaDisabled.value ? '配额 不限' : `配额 ${quotaPct.value === null ? '—' : quotaPct.value + '%'}`,
      color: 'var(--c-primary)', pct: quotaPct.value },
    { key: 'proxy', label: `代理 ${proxyInfo.value.pct === null ? '—' : proxyInfo.value.pct + '%'}`,
      color: 'var(--c-teal)', pct: proxyInfo.value.pct },
  ]
  const GAP = 28  /* 段间留白：减掉圆头线帽外扩 18 后实际可见空白 ≈10（≈7.3°） */
  let off = 0
  return rows.map(r => {
    const p = r.pct === null ? 0 : Math.min(100, Number(r.pct))
    const len = Math.max(0, p / 100 * C - GAP)
    const seg = { ...r, len: len.toFixed(2), off: -off, C: C.toFixed(1) }
    off += len + GAP
    return seg
  })
})
/* 环形图中心聚合「最紧约束」= 磁盘/配额两消耗项占用最高者（决策信号最强）。
   代理 pct 是「代理覆盖率」非占用（高反而是好事），且为配置覆盖口径非巡检 → 不参与比较。 */
const donutTopLabel = computed(() => {
  const max = Math.max(diskPct.value ?? -1, quotaPct.value ?? -1)
  return max >= 0 ? Math.round(max) + '%' : '—'
})
const donutTopName = computed(() => {
  const pairs = [['磁盘', diskPct.value], ['配额', quotaPct.value]]
    .filter(([, v]) => v !== null && v !== undefined)
  if (!pairs.length) return '无占用数据'
  const [top] = pairs.reduce((a, b) => (b[1] > a[1] ? b : a))
  return `占用最高 · ${top}`
})

/* ── 风险告警 Top3（反爬暂停 / 合规失败 / 配额将尽 / 任务失败） ── */
const risks = computed(() => {
  const list = []
  for (const s of store.sources) {
    if (s.anti_crawl && s.anti_crawl.paused) {
      list.push({ level: 'err', icon: app.icons.alert, title: `反爬暂停 · ${s.name}`,
        desc: s.anti_crawl.pause_reason || '连续触发反爬阈值，已自动冷却', on: () => go('/sources/' + s.id), sev: 0 })
    }
    if (s.last_check && s.last_check.status === 'fail') {
      list.push({ level: 'err', icon: app.icons.shield, title: `合规检查失败 · ${s.name}`,
        desc: '待处理，建议人工复核', on: () => go('/sources/' + s.id), sev: 1 })
    }
  }
  if (store.quota.enabled && quotaPct.value !== null && quotaPct.value >= 80) {
    list.push({ level: 'warn', icon: app.icons.zap, title: '平台配额即将耗尽',
      desc: `今日已用 ${quotaPct.value}%，请关注剩余额度`, on: () => go('/usage'), sev: 2 })
  }
  const lastFail = {}
  for (const t of store.recentTasks) {
    if (t.status === 'error' && !lastFail[t.source_id]) lastFail[t.source_id] = t
  }
  for (const t of Object.values(lastFail)) {
    list.push({ level: 'warn', icon: app.icons.alert, title: `任务失败 · ${t.source_name || t.source_id}`,
      desc: `抓取 ${t.fetched} 条未产出，疑似页面结构变更`, on: () => go('/sources/' + t.source_id), sev: 3 })
  }
  return list.sort((a, b) => a.sev - b.sev).slice(0, 3).map(({ sev: _sev, ...r }) => r)
})

/* ── 快速创建（角色门控 + PRD 顺序；横排入口卡） ── */
const quickCards = computed(() => [
  { icon: app.icons.plus, title: '新建采集源', desc: '配置抓取规则、调度策略与反爬设置', action: '立即创建', on: () => ui.open('form'), show: store.canEdit },
  { icon: app.icons.link, title: '新增站点档案', desc: '登记公网站点资产，维护分类、主题词与入口链接', action: '立即登记', on: () => ui.open('datasource'), show: dsStore.canWrite },
  { icon: app.icons.database, title: '创建采集数据集', desc: '新建采集源并运行，产出落库数据集供 NL2SQL 查询', action: '立即创建', on: () => ui.open('form'), show: store.canEdit },
  { icon: app.icons.importFile, title: '批量导入配置', desc: '通过 Excel / JSON 批量导入站点档案与入口链接', action: '开始导入', on: () => ui.open('ds-import'), show: dsStore.canWrite },
].filter(c => c.show))

/* ── 刷新：60s 静默轮询 + 手动刷新（busy+禁用） ──
   成功/失败/产出/落库表/快照均来自 /crawl/usage 单次聚合；时间线 + 失败告警样本用 recentTasks(50)
   （occurrences，逐轮漏报兜底）；「任务运行状态」卡用 mergedTasks(50)（lines，持续父行单行）。 */
const refreshing = ref(false)
/* 头部「更新于 HH:MM:SS」：每次刷新（手动或 60s 静默轮询）落定后打点，让静默更新可见 */
const lastSync = ref('')
function stampSync() {
  const d = new Date()
  const p = n => String(n).padStart(2, '0')
  lastSync.value = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}
async function refresh(silent = false) {
  const jobs = silent
    ? [
        store.loadSources(true), store.loadRecentTasks(true), store.loadMergedTasks(true), store.loadQuota(true),
        store.loadUsage(1, 50, true), dsStore.loadDataSources(),
      ]
    : [
        store.loadSources(), store.loadRecentTasks(), store.loadMergedTasks(), store.loadQuota(),
        store.loadUsage(1, 50), dsStore.loadDataSources(),
      ]
  if (silent) {
    await Promise.allSettled(jobs)
    stampSync()
  } else {
    refreshing.value = true
    try { await Promise.allSettled(jobs); stampSync() }
    finally { refreshing.value = false }
  }
  ensureLivePoll()  // 有运行中任务 → 开启 3s 实时进度轻轮询
}
async function manualRefresh() { await refresh(false) }

let timer = null
function startPoll() {
  stopPoll()
  timer = setInterval(() => refresh(true), 60000)
}
function stopPoll() { if (timer) { clearInterval(timer); timer = null } stopLivePoll() }

/* 实时进度：任务运行状态卡只刷 mergedTasks（lines 轻查询，与卡片同源），有 running 就 3s tick、
   没了自动停。失败告警样本 recentTasks 属 60s 轮询，不在此高频刷。 */
let liveTimer = null
function stopLivePoll() { if (liveTimer) { clearInterval(liveTimer); liveTimer = null } }
function startLivePoll() {
  stopLivePoll()
  liveTimer = setInterval(() => {
    if (!store.mergedTasks.some(t => t.status === 'running')) { stopLivePoll(); return }
    store.loadMergedTasks(true)
  }, 3000)
}
function ensureLivePoll() {
  if (store.mergedTasks.some(t => t.status === 'running')) startLivePoll()
  else stopLivePoll()
}

onMounted(async () => {
  await store.loadRecentTasks()
  await store.loadMergedTasks()
  stampSync()
  startPoll()
  ensureLivePoll()
})
onBeforeUnmount(stopPoll)
</script>
