<template>
  <div class="ds-page">
    <!-- 指标行（纯前端真实计数，无伪造健康/归档） -->
    <!-- 指标行「收起后真能多放一行才收」—— 与站点档案同一条判据（判据在 useGridPageSize）。
         生产库实测：1280×800 每页 3→6 张、1680×1050 8→12、1920×1080 10→15；
         1440×900 收起也换不来一行 → 不触发，四张卡照旧在。 -->
    <div v-if="!metricsHidden" class="ds-metrics" aria-label="采集源概览">
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">采集源总数</div>
          <div class="ds-metric-val total">{{ store.sources.length }}</div>
          <div class="ds-metric-sub">全量台账</div>
        </div>
        <div class="ds-metric-badge total" v-html="app.icons.database"></div>
      </div>
      <div class="ds-metric" title="已启用且挂了自动定时（每天/cron）的源、当前空闲没在抓——等待下一轮定时触发（真·单行持续父行在轮次间空闲即此态）。此刻正在抓的源会显示「抓取中」胶囊，不计入本卡。">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">待定时</div>
          <div class="ds-metric-val running">{{ waitingCount }}</div>
          <div class="ds-metric-sub">等下一轮定时</div>
        </div>
        <div class="ds-metric-badge running" v-html="app.icons.clock"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">已停用</div>
          <div class="ds-metric-val off">{{ disabledCount }}</div>
          <div class="ds-metric-sub">启停开关关闭</div>
        </div>
        <div class="ds-metric-badge off" v-html="app.icons.stop"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">运行异常</div>
          <div class="ds-metric-val alert">{{ failedCount }}</div>
          <div class="ds-metric-sub">最近任务失败</div>
        </div>
        <div class="ds-metric-badge alert" v-html="app.icons.alert"></div>
      </div>
    </div>

    <!-- 工具栏两态（v0.80）：
         ① 常态 = 5 筛选 + 刷新 + 新建入口（卡片墙为唯一视图，无 卡片/表格 切换）
         ② 批量态 = 勾选卡片后**整行换成**批量操作（原先是一个 fixed 底部浮层，会把换页栏顶上去）
         两态**必须等高**——工具条在滚动容器内，变高不会触发分页重量，会顶出滚动条。
         高度靠 `filterTbH` 实测（只记筛选态的值），行内垫给批量态；首帧布局保持原样。
         详见 crawl.css 里 `.ds-toolbar.tb-batch` 那段注释。 -->
    <div ref="tbEl" class="ds-toolbar" :style="tbStyle"
         :class="{ 'tb-batch': !!sel.length, 'is-busy': !!sel.length && store.loading }">
      <template v-if="!sel.length">
        <input class="search-input" v-model="q" placeholder="搜索名称 / 域名 / 种子 URL…" />
        <select class="mini-select" v-model="siteId" title="按归属站点筛选">
          <option value="">全部站点</option>
          <option v-for="d in dsStore.dataSources" :key="d.id" :value="d.id">{{ d.name }}</option>
        </select>
        <select class="mini-select" v-model="st" title="按状态筛选">
          <option value="">全部状态</option>
          <option v-for="(l,k) in STATUS_LABEL" :key="k" :value="k">{{ l }}</option>
        </select>
        <select class="mini-select" v-model="ty" title="按类型筛选">
          <option value="">全部类型</option>
          <option v-for="(l,k) in TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
        </select>
        <select class="mini-select" v-model="sched" title="按调度方式筛选">
          <option value="">全部调度</option>
          <option value="daily">每天定时</option>
          <option value="cron">cron 表达式</option>
          <option value="manual">仅手动</option>
        </select>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="refreshing" @click="refreshSources">
          <span v-if="refreshing" class="spinner"></span>
          <span v-else v-html="app.icons.reload"></span>
          刷新
        </button>
        <template v-if="store.canEdit">
          <!-- 直接新建 = 唯一入口（PICK 首屏已含「快捷模式」=原 从站点创建），主操作贴最右侧 -->
          <button class="btn btn-ghost btn-sm" @click="$emit('fromTemplate')">
            <span v-html="app.icons.zap"></span> 从模板创建
          </button>
          <button class="btn btn-primary btn-sm" @click="$emit('newCustom')">
            <span v-html="app.icons.plusCircle"></span> 直接新建
          </button>
        </template>
      </template>

      <template v-else>
        <span class="tb-batch-hint">已选 <strong class="mono-num">{{ sel.length }}</strong> 项</span>
        <button v-if="store.isSuper" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(true)"><span v-if="batchBusy" class="spinner"></span>批量启用</button>
        <button v-if="store.isSuper" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(false)"><span v-if="batchBusy" class="spinner"></span>批量停用</button>
        <button class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="exportCsv"><span v-html="app.icons.download"></span>导出清单</button>
        <button class="btn btn-danger btn-sm" :class="{ 'arm-on': armed === 'batch' }" :disabled="batchBusy" @click="batchRemove"><span v-if="batchBusy" class="spinner"></span><span v-if="armed === 'batch'" class="arm-txt">确认删除</span><template v-else>批量删除</template></button>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="sel = []">取消选择</button>
      </template>
    </div>

    <!-- ═══ 卡片墙（唯一视图） ═══ -->
    <!-- 加载骨架：占位卡 -->
    <div v-if="store.loading && !store.sources.length" class="ds-card-grid src-grid" aria-hidden="true">
      <div v-for="n in 6" :key="n" class="source-card skel">
        <div class="skel"><div class="skel-bar" style="width:60%"></div><div class="skel-bar" style="width:38%"></div></div>
        <div class="skel" style="margin-top:10px"><div class="skel-bar" style="width:92%"></div><div class="skel-bar" style="width:70%"></div></div>
      </div>
    </div>

    <!-- 卡片墙：外面这层 .ds-subgroup 只为了给换页栏兜底（最后一个分组垫到一屏高，
         换页栏 margin-top:auto 掉到底部）—— 见 crawl.css 的 .ds-pager 段。 -->
    <div v-else-if="filtered.length" class="ds-subgroup" :class="{ 'has-pager': pages > 1 }" :style="fillStyle">
      <!-- gridAutoRows：行高由可用高反推（useGridPageSize 的 gridPlan），让这一页正好铺满；
           末页放不满就空着，不逐页重算行高（同一屏幕尺寸下行高恒定）。 -->
      <div class="ds-card-grid src-grid" :style="rowH ? { gridAutoRows: `minmax(${rowH}px, auto)` } : null">
        <div v-for="s in paged" :key="s.id" class="source-card" :class="{ selected: sel.includes(s.id) }"
             :data-tone="toneOf(s)" role="button" tabindex="0" :aria-label="s.name"
             :title="'查看详情：' + s.name" @click="go('/sources/' + s.id)" @keyup.enter="go('/sources/' + s.id)">
          <span class="sc-checkbox" :class="{ checked: sel.includes(s.id) }" role="checkbox"
                :aria-checked="sel.includes(s.id)" :tabindex="0"
                @click.stop="toggleSel(s)" @keyup.enter.stop="toggleSel(s)">
            <span v-html="app.icons.check"></span>
          </span>
          <!-- ══ 卡内布局 v2：标题行 = 名称(+弱化副标) + 右簇(运行态胶囊 + 操作)；状态胶囊 = 最近一次运行
                (绿正常/紫抓取中/橙失败/灰未抓取，复用详情页 .sc-run-tag 色板)。归属/审批/启停收进下方单条 meta ══ -->
          <div class="sc-header">
            <div class="sc-id">
              <div class="sc-title" :title="s.name">{{ s.name }}</div>
              <div class="sc-sub" :title="(s.allowed_domains || []).join('，') + (subExtra(s).length ? ' · ' + subExtra(s).join(' · ') : '')">
                <span class="sc-sub-item sc-domain">{{ firstDomain(s) }}<template v-if="(s.allowed_domains || []).length > 1"> +{{ s.allowed_domains.length - 1 }}</template></span>
                <template v-for="(t, i) in subExtra(s)" :key="'s' + i"><span class="sc-sub-sep">·</span><span class="sc-sub-item">{{ t }}</span></template>
              </div>
            </div>
            <div class="sc-cluster">
              <!-- 编辑 / 提交重审 / 立即抓取 / 删除；整卡点进详情页，编辑走 ✎ -->
              <span class="sc-run-tag" :class="runTag(s).k" :title="runTag(s).tip">{{ runTag(s).label }}</span>
              <div class="sc-actions">
                <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="icon-btn op-edit" title="编辑" aria-label="编辑" @click.stop="$emit('edit', s)"><span v-html="app.icons.edit"></span></button>
                <!-- 复制：权限只到 canEdit（不带编辑/删除那层「已批准需超管」）—— 复制不碰原源，
                     是纯新建，与工具栏「直接新建」同权限面，已批准源也允许复制 -->
                <button v-if="store.canEdit" class="icon-btn op-copy" title="复制该采集源（含凭据，副本为草稿，需重新审批）" aria-label="复制该采集源" :disabled="busyCopy.has(s.id)" @click.stop="duplicate(s)"><span v-if="busyCopy.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.copy"></span></button>
                <button v-if="resubmittable(s) && store.canEdit" class="icon-btn op-submit" :title="submitTitle(s)" :aria-label="submitLabel(s)" :disabled="busySubmit.has(s.id)" @click.stop="submitSource(s.id)"><span v-if="busySubmit.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.send"></span></button>
                <button v-if="canRun(s)" class="icon-btn primary" title="立即抓取" aria-label="立即抓取" :disabled="busyRun.has(s.id)" @click.stop="runSource(s)"><span v-if="busyRun.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.play"></span></button>
                <!-- 运行中 → ▶ 原地换 ⏸（v-else-if 保证两者互斥：canRun 只看进程内 live 实况，
                     不认 crawl_runs 的 running 行，各自 v-if 会在「有 running 行但 live 实况缺失」时并排渲染两个按钮）。
                     本轮页边界优雅收手，已抓部分落库，run 记 paused（可到任务历史「继续」） -->
                <button v-else-if="canPause(s)" class="icon-btn op-pause" :class="{ 'is-pausing': isPausing(s) }"
                        :title="isPausing(s) ? '暂停已受理：引擎在页面边界收手，已抓部分照常保留' : '暂停本次抓取（本轮优雅收手，已抓部分保留；之后到「任务历史」该行点「继续」再抓一次）。注：这是停当前这一轮；右上「启用」开关管的是后续定时触发，关掉不影响正在跑的这轮'"
                        :aria-label="isPausing(s) ? '暂停已受理' : '暂停本次抓取'"
                        :disabled="busyPause.has(s.id) || isPausing(s)" @click.stop="pauseRun(s)"><span v-if="busyPause.has(s.id) || isPausing(s)" class="spinner"></span><span v-else v-html="app.icons.pause"></span></button>
                <!-- 持续任务/账本轮：后端 409（父行被下一 tick 刷回 running）→ 禁用 + 说明，不给可点的死路 -->
                <button v-else-if="pauseBlocked(s)" class="icon-btn" disabled :title="pauseBlockedTip(s)" aria-label="持续任务不支持暂停"><span v-html="app.icons.pause"></span></button>
                <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="icon-btn hover-red" :class="{ 'arm-on': armed === s.id }" :title="armed === s.id ? '再次点击确认删除' : '删除'" aria-label="删除" @click.stop="remove(s)"><span v-if="armed === s.id" class="arm-txt">确认删除</span><span v-else v-html="app.icons.trash"></span></button>
              </div>
            </div>
          </div>

          <!-- P1 #6/B轮 反爬暂停徽标（站点级/源级）+ 已拒绝原因：任一出现才占一行 -->
          <div v-if="sitePaused(s) || isPaused(s) || (s.status === 'rejected' && s.reject_reason)" class="src-badges">
            <template v-if="sitePaused(s)">
              <span class="drift-badge anti-pause" :title="sitePauseTip(s)">
                <span v-html="app.icons.alert" style="opacity:.85"></span>站点已暂停至 {{ sitePauseUntil(s) }}
              </span>
              <button v-if="store.isSuper" class="btn btn-ghost btn-sm" style="margin-left:2px"
                      title="站点级反爬暂停：恢复整站抓取（清站点访问风控暂停态、冷却期立即解除）"
                      @click.stop="resume(s)"><span v-html="app.icons.play"></span>恢复站点</button>
            </template>
            <template v-else-if="isPaused(s)">
              <span class="drift-badge anti-pause" :title="pauseTip(s)">
                <span v-html="app.icons.alert" style="opacity:.85"></span>已暂停至 {{ pauseUntil(s) }}
              </span>
              <button v-if="store.isSuper" class="btn btn-ghost btn-sm" style="margin-left:2px"
                      title="手动恢复采集（清反爬暂停、冷却期立即解除）"
                      @click.stop="resume(s)"><span v-html="app.icons.play"></span>恢复</button>
            </template>
            <!-- 已拒绝：显示拒绝原因（可编辑修正后重新提交） -->
            <div v-if="s.status === 'rejected' && s.reject_reason" class="reject-note" :title="s.reject_reason">{{ s.reject_reason }}</div>
          </div>

          <!-- ══ 主体带（v0.81）：**上下两段** —— 上 = meta 单行（左簇 类型/审批态/创建人，
               右簇 归属 chip + 启停开关），下 = 1×4 统计带（限速/可达率/采集率/累计采集）。
               统计格从 2×2 摊成 1×4 后只占一行，meta 也不再被挤进窄栏里折成四行。
               ⚠️ DOM 里 props 在前、meta 在后，视觉顺序靠 CSS 的 `order` 翻过来（见 crawl.css 的
               `.sc-body` 块）—— 统计格不可聚焦，所以不存在「视觉顺序与 Tab 顺序不一致」的问题。 ══ -->
          <div class="sc-body">
            <!-- 限速 / 可达率 / 采集率 / 累计采集 统计带（同色水洗 + 发丝分格） -->
            <div class="sc-props">
              <div class="sc-prop">
                <div class="sc-prop-lbl">{{ rateLabel(s) }}</div>
                <div class="sc-prop-val mono-num" :title="rateTip(s)">{{ rateText(s) }}</div>
              </div>
              <div class="sc-prop">
                <div class="sc-prop-lbl">可达率</div>
                <div class="sc-prop-val mono-num" :title="ratePctTip(s)">{{ ratePct(s) }}</div>
              </div>
              <div class="sc-prop">
                <div class="sc-prop-lbl">采集率</div>
                <div class="sc-prop-val mono-num" :title="collectRateTip(s)">{{ collectRate(s) }}</div>
              </div>
              <div class="sc-prop">
                <div class="sc-prop-lbl">累计采集</div>
                <div class="sc-prop-val mono-num" :title="producedTip(s)">{{ producedOf(s) }} 条</div>
              </div>
            </div>

            <!-- meta 单行：左簇 = 类型 · 审批态 · 创建人；右簇 =
                 归属站点 chip(端标) → 启停开关(超管玻璃开关 / 非超管只读 pill)。
                 创建人**只留名字**（2026-09-15 用户要求去掉「创建人」三字以让窄卡不折行）。 -->
            <div class="sc-meta">
              <span v-if="s.type" class="tag sc-type-tag">{{ TYPE_LABEL[s.type] || s.type }}</span>
              <template v-if="store.isSuper">
                <span class="tag status-pill" :style="statusPill(s.status)">{{ STATUS_LABEL[s.status] }}</span>
              </template>
              <template v-else-if="s.status !== 'approved'">
                <span class="muted sc-approval-muted">{{ STATUS_LABEL[s.status] }}</span>
              </template>
              <span v-if="s.has_consumers" class="tag handoff-badge"
                    title="有提取任务在消费本源的落库数据（详情页「下游联动」可看链路与重放）">下游联动</span>
              <span class="src-creator" :title="'创建人 ' + (s.created_by || '—')">{{ s.created_by || '—' }}</span>
              <span class="sc-meta-right">
                <span v-if="linkedSite(s)" class="tag src-site-chip" role="link" tabindex="0"
                      :title="'查看归属站点档案（' + (s.data_source_name || '') + '）'"
                      @click.stop="openDs(s)" @keyup.enter.stop="openDs(s)">
                  <span v-html="app.icons.database" style="margin-right:4px;vertical-align:-1px"></span>{{ s.data_source_name }}
                </span>
                <span v-else class="tag src-unlinked-tag">未关联站点</span>
                <!-- 措辞用「停用」而非「暂停」：与卡片上「暂停本次抓取」区分（本开关管后续调度，
                     当前正在跑的这一轮不受影响）—— 两者混用是这套 UI 最主要的误读源 -->
                <label v-if="store.isSuper && s.status === 'approved'" class="toggle mini"
                       :title="s.enabled ? '停用调度：停止该源后续定时/手动触发（正在跑的这一轮不受影响），配置保留，可随时恢复' : '恢复调度：沿用原定时配置，恢复后续触发'" @click.stop>
                  <input type="checkbox" :checked="s.enabled" :aria-label="s.enabled ? '停用调度' : '恢复调度'" @change="store.toggleEnabled(s)" />
                  <span class="slider"></span>
                </label>
                <span v-else-if="s.status === 'approved'" class="tag pill-ds" :class="s.enabled ? 'on' : 'off'">{{ s.enabled ? '已启用' : '已停用' }}</span>
              </span>
            </div>
          </div>

          <div class="sc-footer">
            <div class="sc-metric">
              <div class="sc-metric-lbl">最近运行</div>
              <div class="sc-lastrow">
                <span class="sc-last-time" :class="footLive(s) ? 'run-running' : (footText(s) ? '' : 'is-empty')"
                      :title="runTag(s).tip">{{ footText(s) || '尚无运行' }}</span>
              </div>
            </div>
            <svg v-if="tileSparkPts(s) || tileSparkDot(s)" class="src-tile-spark" :viewBox="'0 0 92 26'"
                 preserveAspectRatio="none" aria-hidden="true">
              <polyline v-if="tileSparkPts(s)" :points="tileSparkPts(s)" fill="none" stroke="var(--c-accent)"
                        stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
              <circle v-else :cx="tileSparkDot(s).x" :cy="tileSparkDot(s).y" r="2.4" fill="var(--c-accent)">
                <title>仅 1 次运行 —— 单点连不成折线，如需看走势请等第 2 次运行</title>
              </circle>
            </svg>
            <span v-else class="src-no-spark" :title="sparkHintTip(s)">{{ sparkHint(s) }}</span>
          </div>
        </div>
      </div>
      <!-- 换页栏：与站点档案层内**同一套**（.ds-pager / .tp-*，观感与吸底见 crawl.css） -->
      <div v-if="pages > 1" class="pagination ds-pager">
        <span class="tp-total">共 {{ filtered.length }} 个采集源</span>
        <button class="tp-btn" :disabled="curPage <= 1" @click="gotoPage(curPage - 1)">◀ 上一页</button>
        <span class="tp-pill">第 {{ curPage }} 页</span>
        <span class="tp-gap">/ 共 {{ pages }} 页</span>
        <button class="tp-btn" :disabled="curPage >= pages" @click="gotoPage(curPage + 1)">下一页 ▶</button>
        <span class="tp-goto">跳至</span>
        <input v-model.number="jumpPage" class="tp-input" @keyup.enter="gotoPage(jumpPage)"
               @keyup.esc="jumpPage = null" :placeholder="String(curPage)" aria-label="跳到指定页">
        <span class="tp-gap">页</span>
      </div>
    </div>

    <!-- 空态：无匹配 / 尚无采集源引导 -->
    <div v-else class="src-list-empty src-wall-empty">
      <template v-if="store.sources.length">
        <div class="icon" v-html="app.icons.filter"></div>
        <h3>没有匹配的采集源</h3>
        <p>调整上方筛选或搜索关键词试试。</p>
      </template>
      <template v-else>
        <div class="icon" v-html="app.icons.octopus"></div>
        <h3>还没有采集源</h3>
        <p class="start-example">这样开始：</p>
        <ol class="start-steps">
          <li>点右上角「直接新建」：想从一个站点的预设栏目起步选「快捷模式」，想粘一个列表页 URL 选「简单模式」</li>
          <li>点「自动识别」→ 判定类型 + 推荐模板，一键应用</li>
          <li>保存 → 提交（合规检查）→ 批准后点「立即抓取」</li>
        </ol>
      </template>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { useDataSourceStore } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { statusPill } from '../utils/style.js'
import { sparkDot, sparkPoints, sparkVals } from '../utils/spark.js'
import { categoryTone } from '../utils/tone.js'
import { useArmConfirm } from '../utils/arm.js'
import { useGridPageSize, slicePage } from '../utils/useGridPageSize.js'
import { byUpdatedDesc } from '../utils/recentFirst.js'
import { go } from '../router.js'

const emit = defineEmits(['edit', 'fromTemplate', 'newCustom'])
const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()
/* 两击删除（v0.38.3）：首击武装红钮「确认删除」，二击才删；无弹窗/toast */
const { armed, press, disarm } = useArmConfirm()

function openDs(s) { if (s.data_source_id) ui.openDsDetail(s.data_source_id, 'info') }  // 采集源 → 归属站点档案

/* 卡片水洗 tone：只有「已批准且启用」的采集源才按归属站点 category 上分类色；
   未批准 / 已停用（approved && !enabled）→ 中性灰蓝 off；
   启用中但无归属 → 专属 rainbow（玻璃底 + 彩虹顶带 + 未关联 chip 彩点，区别于单色分类/灰态）。 */
function isInactive(s) { return s.status !== 'approved' || !s.enabled }
/* 归属站点对象（无归属 → null）；toneOf 与 meta chip 共用，避免两处 find 漂移 */
function linkedSite(s) {
  if (!s.data_source_id) return null
  return dsStore.dataSources.find(d => d.id === s.data_source_id) || null
}
function toneOf(s) {
  if (isInactive(s)) return 'off'
  const site = linkedSite(s)
  return site ? categoryTone(site.category) : 'rainbow'
}

const q = ref('')
const st = ref('')
const ty = ref('')
const sched = ref('')
const siteId = ref('')
const sel = ref([])

/* ── 工具条两态等高（v0.80）────────────────────────────────────────────────
   筛选态的高度是**内容驱动**的（flex-wrap：1280×800 下含 4 个按钮会换行到 99px，
   1440 以上才是一行 59px），所以不能用常数 `min-height`。这里盯住工具条、只把
   **筛选态**的高度记下来，切到批量态时用行内 `--tb-h` 垫到同一值 —— 两态等高于
   任何分辨率都成立，换页栏因此恒不移动（工具条变高会顶出滚动条，而分页的
   deps 里没有 `sel`，不会重量）。首帧布局保持原样，别改成 `display:contents` 占位。 */
const tbEl = ref(null)
const filterTbH = ref(0)
const tbStyle = computed(() => (sel.value.length && filterTbH.value
  ? { '--tb-h': filterTbH.value + 'px' } : null))
let tbRo = null
onMounted(() => {
  if (!tbEl.value || typeof ResizeObserver === 'undefined') return
  tbRo = new ResizeObserver(els => {
    /* 只在筛选态记录：批量态的高度是我们自己垫出来的，记它会把误差累积进去 */
    if (sel.value.length) return
    const h = els[0] && els[0].borderBoxSize && els[0].borderBoxSize[0]
      ? els[0].borderBoxSize[0].blockSize : tbEl.value.offsetHeight
    if (h) filterTbH.value = Math.round(h)
  })
  tbRo.observe(tbEl.value)
})
onBeforeUnmount(() => { if (tbRo) { tbRo.disconnect(); tbRo = null } })

/* A5 防双击：每行 in-flight guard（reactive Set 驱动按钮 disabled+spinner，防双 POST） */
const busyRun = reactive(new Set())
const busySubmit = reactive(new Set())
const busyCopy = reactive(new Set())
const busyPause = reactive(new Set())
const batchBusy = ref(false)
async function runSource(s) {
  busyRun.add(s.id)
  try { await store.runSource(s.id) } finally { busyRun.delete(s.id) }
}

/* 暂停本次抓取：**无确认框，点击即发**（用户 2026-09-10 定），按钮自身表达全部状态。
   不做乐观翻转 status —— 后端返回 "pausing"（已受理、引擎在页边界才收手，此刻 run 行仍是 running），
   把行改成 paused 会说谎。改用 `pausing` 集合如实标注「已受理未收手」：
   按钮即刻转 spinner「暂停已受理」，待心跳把行刷成 paused 后自动失效（见下方 watch）。
   与「启用」开关的区别写在 title 里（原弹窗那句），不再用模态打断。 */
const pausing = reactive(new Set())   // run_id：已受理暂停、尚未收手
function isPausing(s) { const r = runningRow(s); return !!r && pausing.has(r.id) }
/* 收手完成后清账：run 行不再是 running（转 paused / 被接管）即从集合移除，防长会话内堆积 */
watch(() => store.runs, () => {
  if (!pausing.size) return
  for (const id of [...pausing]) {
    const r = store.runs.find(x => x.id === id)
    if (!r || r.status !== 'running') pausing.delete(id)
  }
})
async function pauseRun(s) {
  const r = runningRow(s)
  if (!r || isPausing(s) || busyPause.has(s.id)) return
  busyPause.add(s.id)
  try {
    await store.pauseTask(r.id)
    pausing.add(r.id)   // 受理成功 → 转为「暂停中…」，直到行落 paused
    await Promise.allSettled([store.loadRuns(true), store.loadSources(true)])
  } catch (e) {
    app.t(e.message || '暂停失败', 'error')
  } finally { busyPause.delete(s.id) }
}
/* 提交审核：draft 首次提交；rejected 修正后重新提交（后端 submit 均支持） */
function resubmittable(s) { return s.status === 'draft' || s.status === 'rejected' }
function submitLabel(s) { return s.status === 'rejected' ? '重新提交审核' : '提交审核' }
function submitTitle(s) {
  if (s.status !== 'rejected') return '提交审核（自动合规检查）'
  return s.reject_reason
    ? `已拒绝：${s.reject_reason} —— 可先编辑修正，再重新提交审核`
    : '重新提交审核（该源曾被拒绝，可先编辑修正）'
}
async function submitSource(id) {
  busySubmit.add(id)
  try { await store.submitSource(id) } finally { busySubmit.delete(id) }
}
/* 复制采集源：服务端读**未脱敏**原源全量拷贝（凭据一并带过），副本落 draft/未启用。
   duplicateSource 内部已 loadAll()（列表+运行+大盘三域同刷），故这里不再手动刷新。 */
async function duplicate(s) {
  busyCopy.add(s.id)
  try {
    await store.duplicateSource(s.id)   // 副本落 draft 后由 store 内部 loadAll 刷进列表（静默，无 toast）
  } catch (e) {
    app.t(e.message || '复制失败', 'error')
  } finally { busyCopy.delete(s.id) }
}

/* G2.3 刷新反馈：loadSources 不置 store.loading（那是 loadAll 全量口径），本地 refreshing 驱动 spinner+禁用。
   手动刷新须刷卡片全数据域（run_state 实况 + runs 聚合 + metrics 实时率），否则只刷 sources
   仍看不见落库后才变化的 累计采集 —— allSettled 让个别端点失败不阻塞整批。 */
const refreshing = ref(false)
async function refreshSources() {
  refreshing.value = true
  try {
    await Promise.allSettled([store.loadSources(), store.loadRuns(), store.loadMetrics()])
  } finally { refreshing.value = false }
}

/* 卡片数字自动刷新：卡片数据分两个数据域，刷新节奏各自独立——
   A. store.runs（累计采集 producedOf / 成功率落库兜底 / 火花线 / 最近完成 lastFinish / runState 终态）
      只被 loadRuns 刷新，而 loadRuns 仅在 loadAll（启动/写操作后）触发 → 定时/其他端跑完的任务
      crawl_runs 已落库但 runs 不重拉 → 卡片数字冻结在手动刷新前。
   B. store.sources[].run_state（实时 已抓 N 条 runTag/footText live 分支）只被 loadSources 刷新，
      App.vue 仅在「已有源 running」时 3s 轮询 loadSources —— 空闲挂页时定时轮次启动/收尾都不触发。
   故本视图持一个自适应心跳：有源在跑 → 2s 双刷（source 实况 + runs 在终局写库后随即带出最终 produced/fetched）；
   空闲 → 慢速兜底刷新，保证别的会话/定时器跑完的轮次回显无需手动点刷新。路由 v-if 挂载 → onBeforeUnmount 停表。

   2s 说明：两个 GET 都是小响应（sources 百行级、runs 200 行级），单标签页 60 req/min 量级；
   真正吃资源的是后端 view=runs 的 O(全量历史) 装载（list_occurrences 无 SQL LIMIT，全查全排后
   再切页）—— 该成本随运行历史总量增长，与轮询间隔只成线性。故 2s 本身安全，但历史量上万后
   应优先给 view=runs 加分页下推而非调回 3s。 */
let cardTimer = null
let cardDisposed = false
const IDLE_CARD_TICK = 15000
const LIVE_CARD_TICK = 2000
function hasLiveRun() { return store.sources.some(s => s.run_state && s.run_state.running) }
async function tickCards() {
  /* 用刚拉回的 sources 判 running（而非进入时的快照）：某 tick 拉完源正巧收尾 →
     本 tick 判定 false → 下一跳直接回空闲节奏，但 runs 已包含刚落库的终态 → 卡片数字已更新。 */
  await Promise.allSettled([store.loadSources(true), store.loadRuns(true)])
  if (cardDisposed) return
  cardTimer = setTimeout(tickCards, hasLiveRun() ? LIVE_CARD_TICK : IDLE_CARD_TICK)
}
onMounted(() => { tickCards() })  // 落地即先刷一遍（不 await），随后按心跳节奏自续
onBeforeUnmount(() => { cardDisposed = true; if (cardTimer) { clearTimeout(cardTimer); cardTimer = null } })

/* 指标行计数（真实）：
   待定时 = 已启用 + 已配自动定时（cron/每天）且此刻没在抓的源 —— 真·单行持续父行轮间空闲即此态（常驻累计、逐轮定时触发），
   排了定时但还没开始跑 = 待定时，等下一轮触发；正在抓的源实时显「抓取中」胶囊、不计入本卡。
   反爬/站点暂停、最近一轮失败的源不计入（后者走「运行异常」）。
   已停用 = 已批准但启停开关关闭（草稿/待审无开关，不算停用；「暂停」一词专指任务暂停）。 */
function hasAutoSched(s) { const ty = (s.schedule || {}).type; return ty === 'cron' || ty === 'daily' }
function runningNow(s) { return !!((s.run_state && s.run_state.running) || runState(s).running) }
function onDuty(s) {
  return !!(s.status === 'approved' && s.enabled && hasAutoSched(s)
    && !isPaused(s) && !sitePaused(s) && !runState(s).failed)
}
const waitingCount = computed(() => store.sources.filter(s => onDuty(s) && !runningNow(s)).length)
const disabledCount = computed(() => store.sources.filter(s => s.status === 'approved' && !s.enabled).length)
/* 运行异常 = 最近一轮失败 **或** 一条都没采集到（empty）。
   「没抓到东西」对用户就是异常，不该被算作正常（与 runTag「未采集到」同口径）；
   partial 有产出，不算异常。 */
const failedCount = computed(() => store.sources.filter(s => runState(s).failed || runState(s).empty).length)

/* 顺序 = **最近操作在前**（v0.86）：后端下发的是 JSON 数组的插入序（新源 append 到末尾），
   源一多新建那个就得翻页找。改成按 `updated_at` 倒序 —— 新建的、刚改过的都在最前。
   `updated_at` 只由用户改配置的写路径刷（后端两个运行态写法刻意不刷，见 recentFirst.js 注释）。
   ⚠️ `.filter()` 已返回新数组，这里的 `.sort()` **不会动 `store.sources`**；
   `filtered` 是分页 / 全选 / 概览计数的唯一上游，改这一处即可。 */
const filtered = computed(() => store.sources.filter(s => {
  if (st.value && s.status !== st.value) return false
  if (ty.value && s.type !== ty.value) return false
  if (sched.value && ((s.schedule || {}).type || '') !== sched.value) return false
  if (siteId.value && s.data_source_id !== siteId.value) return false
  if (!q.value) return true
  const t = q.value.toLowerCase()
  return (s.name || '').toLowerCase().includes(t)
    || (s.seeds || []).some(x => String(x).toLowerCase().includes(t))
    || (s.allowed_domains || []).some(x => String(x).toLowerCase().includes(t))
}).sort(byUpdatedDesc))

const allChecked = computed(() => filtered.value.length > 0 && sel.value.length === filtered.value.length)
function toggleAll(e) {
  sel.value = e.target.checked ? filtered.value.map(s => s.id) : []
}
function toggleSel(s) {
  const i = sel.value.indexOf(s.id)
  if (i >= 0) sel.value.splice(i, 1)
  else sel.value.push(s.id)
}

/* 客户端分页（与站点档案层内同款，算法见 utils/useGridPageSize.js）：
   每页张数由屏幕算出来，**不传 target** → 张数 = 当前容量（页页铺满；末页放不满就空着，不摊平）。 */
const { pageSize, rowH, fillH, hideMetrics } = useGridPageSize({
  enabled: () => filtered.value.length > 0,
  /* ⚠️ `filtered.length` 必须在内：本页数据是**挂载后异步到**的，首帧 `enabled()` 为假 →
     一次都没量过；数据到达时 `.main-body` 的盒子没变，ResizeObserver **不会响** ——
     不把条数放进 deps 就会一直停在 FALLBACK_PAGE_SIZE(=10)，直到用户手动拖一下窗口。
     （站点档案没这个坑：那里是「点开文件夹」才有网格，量的时候数据早就在了。） */
  deps: () => [filtered.value.length, q.value, st.value, ty.value, sched.value, siteId.value],
  selector: '.rv-sources .ds-card-grid.src-grid',
  itemSelector: '.source-card:not(.skel)',
  subgroupSelector: '.rv-sources .ds-subgroup',
})
/* 空态 / 加载中一律显式展开：那时 `enabled()` 为假、量不到东西，`hideMetrics` 可能还留着
   上一次会话的值 —— 不兜住就会出现「筛到 0 条，顶部连概览卡也不见了」。 */
const metricsHidden = computed(() => hideMetrics.value && filtered.value.length > 0)
const page = ref(1)
const paged_ = computed(() => slicePage(filtered.value, page.value, pageSize.value))
const pages = computed(() => paged_.value.pages)
/* 越界不在这里修 —— slicePage 读的时候就把页码钳回末页，所以窗口缩小 / 筛选后条数变少 /
   换页途中容量变了，残留的旧页码也不会切出空页。模板一律显示这个**钳过**的值。 */
const curPage = computed(() => paged_.value.page)
const paged = computed(() => paged_.value.items)
const jumpPage = ref(null)

function gotoPage(n) {
  page.value = Math.max(1, Math.floor(Number(n)) || 1)
  jumpPage.value = null
  pullTopIntoView()
}
/* 换页后把列表顶边拉回滚动容器顶部（与站点档案同款）—— 只有「算漏了一行、用户正滚在半空」
   时才会有实际动作，量准的情况下这一句是空操作。留一手是为了页面尺寸变化后不至于翻完页
   还停在半截。 */
function pullTopIntoView() {
  nextTick(() => {
    const el = document.querySelector('.rv-sources .ds-card-grid.src-grid')
    const sc = document.querySelector('.main-body')
    if (!el || !sc || !sc.scrollTo) return
    const dy = el.getBoundingClientRect().top - sc.getBoundingClientRect().top
    if (dy < -2) sc.scrollTo({ top: sc.scrollTop + dy - 8, behavior: 'auto' })
  })
}
/* 只有「有换页栏」时才垫：换页栏靠 margin-top:auto 兜底掉到容器底部（见 crawl.css）。
   单页没换页栏，垫了只会凭空多出一屏空白。 */
const fillStyle = computed(() =>
  pages.value > 1 && fillH.value ? { minHeight: `${fillH.value}px` } : null)
/* 筛选变化归位第一页。条数缩小后的越界由 slicePage 钳回末页（见 curPage 注释），
   这里不再夹 —— 夹的话每来一批数据都要写一次 page，反而把「翻到第 3 页再看筛选」这种
   正常操作打断。 */
watch([q, st, ty, sched, siteId], () => { page.value = 1 })
/* 列表**变长**（= 新建/复制）→ 回第 1 页：排序只保证新源落在第 1 页，用户要是正停在第 3 页，
   光排序他还是看不见新建的那个。只在变长时归位 —— **编辑不归位**，改一个老源不该把正在
   翻页的人拽走（那条只靠排序生效）。 */
watch(() => store.sources.length, (n, o) => { if (n > o) page.value = 1 })

/* P1 #6 反爬自动暂停：paused_until 到期即隐去（客户端只做展示判定，服务端惰性恢复同口径） */
function isPaused(s) {
  const ac = s.anti_crawl
  if (!ac || !ac.paused) return false
  const until = ac.paused_until ? new Date(String(ac.paused_until).replace(' ', 'T')) : null
  return !!(until && !isNaN(until.getTime()) && until.getTime() > Date.now())
}
function pauseUntil(s) {
  const until = (s.anti_crawl || {}).paused_until
  return until ? String(until).slice(5, 16).replace('T', ' ') : ''
}
function pauseTip(s) {
  const ac = s.anti_crawl || {}
  return '反爬自动暂停：' + (ac.pause_reason || '连续 403/429 被判定为反爬拦截')
}

/* B轮 站点级暂停：已归属源被封的是整站（routes 已按到期注解 site_paused，此处再判一次防跨页常驻） */
function pauseUntilFuture(u) {
  const t = u ? new Date(String(u).replace(' ', 'T')) : null
  return !!(t && !isNaN(t.getTime()) && t.getTime() > Date.now())
}
function sitePaused(s) {
  return !!(s && s.data_source_id && s.site_paused && pauseUntilFuture(s.site_paused_until))
}
function sitePauseUntil(s) {
  const u = (s && s.site_paused_until) || ''
  return u ? String(u).slice(5, 16).replace('T', ' ') : ''
}
function sitePauseTip(s) {
  const n = (s && s.data_source_name) || '所属站点'
  return `站点级反爬暂停：站点「${n}」被反爬判定拦截，其下全部已归属采集源暂停采集至冷却结束；超管可在站点详情「访问风控」或此处恢复`
}

function canRun(s) { return s.status === 'approved' && s.enabled && store.canEdit && !(s.run_state && s.run_state.running) }

/* ── 运行中「暂停本次抓取」（2026-09-10）──
   与右上「启用」开关**语义正交，勿混**：
   - 启用开关 = 调度开关，关掉只停**后续**定时/手动触发，当前这一轮照跑到底（PUT /sources/{id} 只写 enabled）；
   - 本按钮 = 停**当前这一轮**，走与「终止」同一套协作式收手机制（页边界收手 + 已抓部分落库），
     终局 status=paused，之后到「任务历史」点「继续」再抓一次。
   取 run_id 只认 crawl_runs 行（runBySource）：s.run_state 是进程内实况，不保证带 run_id。
   持续任务与账本轮**不支持暂停**（后端 409：父行会被下一 tick 无条件刷回 running）→ 按钮置禁用并说明。 */
function runningRow(s) { const r = runBySource.value[s.id]; return r && r.status === 'running' ? r : null }
function canPause(s) {
  const r = runningRow(s)
  return !!store.canEdit && !!r && !r.continuous && !r.round_of
}
function pauseBlocked(s) {
  const r = runningRow(s)
  return !!store.canEdit && !!r && !!(r.continuous || r.round_of)
}
function pauseBlockedTip(s) {
  return runningRow(s) && runningRow(s).round_of
    ? '本行是持续任务的一轮：暂停只会被下一轮定时刷回「运行中」。请到「任务历史」用「终止」结束本轮，或关掉右上「启用」开关停止后续轮次'
    : '持续任务不支持暂停（下一轮定时会照常开始）：请到「任务历史」用「终止」结束本轮，或关掉右上「启用」开关停止后续轮次'
}
function firstDomain(s) { return (s.allowed_domains || [])[0] || '—' }
function fmt(s) { return s ? String(s).slice(5, 16) : '—' }

/* 最近运行：优先 live run_state（进程内最实时）；否则取 crawl_runs 持久化任务的最近一条。
   任务行按 started_at 倒序，首个命中即该源最近一次运行。 */
const runBySource = computed(() => {
  const m = {}
  for (const r of store.runs) if (!m[r.source_id]) m[r.source_id] = r
  return m
})
function runState(s) {
  const r = runBySource.value[s.id]
  return {
    running: !!(r && r.status === 'running'),
    failed: !!(r && r.status === 'error'),
    paused: !!(r && r.status === 'paused'),
    partial: !!(r && r.status === 'partial'),
    empty: !!(r && r.status === 'empty'),
    error: (r && r.error) || '',
    finished_at: (r && r.finished_at) || '',
    trigger: (r && r.trigger) || '',
    fetched: (r && r.fetched) || 0,
    produced: (r && r.produced) || 0,
  }
}
function runTip(s) {
  const r = runState(s)
  return `trigger=${r.trigger} 抓取 ${r.fetched} 产出 ${r.produced}`
}

/* 卡脚「最近运行」状态小标：live running → 紫点脉冲「抓取中」；持久化 running → 同上；
   failed → 橙「失败」；有完成时间 → 绿「正常」；否则灰「未抓取」（与站点档案同语汇 .sc-run-tag） */
function runTag(s) {
  const live = s.run_state && s.run_state.running
  if (live) return { k: 'running', label: '抓取中', when: (s.run_state.fetched || 0) ? `已抓 ${s.run_state.fetched} 条` : '', tip: '抓取进行中（实时）' }
  const rs = runState(s)
  if (rs.running) return { k: 'running', label: '抓取中', when: rs.fetched ? `已抓 ${rs.fetched} 条` : '', tip: '抓取进行中' }
  if (rs.failed) return { k: 'err', label: '失败', when: fmt(rs.finished_at), tip: rs.error || '最近一次抓取失败' }
  /* 采集成效两态（2026-09-10）：有产出但不完整 / 一条都没提出。**必须排在下面「有完成时间
     → 绿正常」之前**，否则带 finished_at 的会回落成绿色「正常」——把没抓到东西谎报成跑了没事。 */
  if (rs.partial) return { k: 'partial', label: '部分采集', when: fmt(rs.finished_at), tip: '最近一次抓取有产出但不完整（部分页面未提取到内容或有请求失败）——到「任务历史」看详情' }
  if (rs.empty) return { k: 'empty', label: '未采集到', when: fmt(rs.finished_at), tip: '最近一次抓取未提取到任何数据（选择器失效 / 页面结构变更 / 被拦截）——到「任务历史」看详情' }
  /* 任务暂停：最近一次运行被用户暂停（终局态，finished_at 已置）——必须排在下面的
     「有完成时间 → 绿正常」之前，否则会被误报成「正常」。排在 onDuty 之前：暂停是更新的、更该被看见的事实。 */
  if (rs.paused) return { k: 'paused', label: '已暂停', when: fmt(rs.finished_at), tip: '最近一次抓取被暂停（已抓部分保留）——可到「任务历史」该行点「继续」再抓一次' }
  /* 待定时 = 已启用 + 已配自动定时且此刻没在跑（真·单行持续父行轮间空闲即此态）：并非实时抓取，
     只是排了定时、空闲等下一轮触发 —— 用「待定时」而非旧「采集中」，避免把「还没正式开始」误读成已在抓。
     上面 live running / rs.running / rs.failed 已提前 return，故到此处恒为未在跑。tooltip 给调度节奏 + 最近一轮。 */
  if (onDuty(s)) {
    const sch = dutyLabel(s)
    const last = rs.finished_at ? ('最近一轮 ' + fmt(rs.finished_at) + ' 正常') : '尚无完成运行'
    return { k: 'sched', label: '待定时', when: sch, tip: `已启用定时采集（${sch}），当前空闲 · ${last}；等待下一轮定时触发` }
  }
  if (rs.finished_at) return { k: 'ok', label: '正常', when: fmt(rs.finished_at), tip: runTip(s) }
  return { k: 'none', label: '未抓取', when: '', tip: '尚无运行记录 —— 触发「立即抓取」或定时任务后出现' }
}

/* 卡内布局 v2 副标 / 卡脚 helpers：
   subExtra = 名称下弱化副标里的补充 token（调度方式，有才显，域主句在前）；
   footText = 卡脚「最近运行」文案 —— 运行中显进度，否则显最近一次完成的结束时间（fmt），从未运行置空（模板兜底「尚无运行」）。 */
function schedLabel(s) {
  const sc = s.schedule || {}
  if (!sc.type) return ''
  if (sc.type === 'daily') return '每天定时'
  if (sc.type === 'cron') return sc.cron ? 'cron · ' + sc.cron : 'cron 定时'
  if (sc.type === 'manual') return '仅手动'
  return sc.type
}
/* 「待定时」徽标节奏摘要：cron/每天 翻白话（每 N 分钟 / 每小时 / 每天 HH:MM），
   仅在卡徽标与 tooltip 用；解析不出的回落 cron 原串。 */
function cronShort(expr) {
  const p = String(expr || '').trim().split(/\s+/)
  if (p.length < 5) return '定时'
  const [m, h, dom, mon, dow] = p
  const all = x => x === '*'
  if (m.startsWith('*/') && all(h) && all(dom) && all(mon) && all(dow)) { const n = Number(m.slice(2)); if (n > 0) return `每 ${n} 分钟` }
  if (/^\d+$/.test(m) && all(h) && all(dom) && all(mon) && all(dow)) return '每小时'
  if (/^\d+$/.test(m) && /^\d+$/.test(h) && all(dom) && all(mon) && all(dow)) return `每天 ${h.padStart(2, '0')}:${m.padStart(2, '0')}`
  return 'cron ' + expr
}
function dutyLabel(s) {
  const sc = s.schedule || {}
  if (sc.type === 'daily') { const hh = sc.hour == null ? 8 : Number(sc.hour); return `每天 ${String(hh).padStart(2, '0')}:00` }
  if (sc.type === 'cron') return sc.cron ? cronShort(sc.cron) : '定时'
  return ''
}
function subExtra(s) {
  const out = []
  const sl = schedLabel(s)
  if (sl) out.push(sl)
  return out
}
function footLive(s) {
  return !!((s.run_state && s.run_state.running) || runState(s).running)
}
function lastFinish(s) {
  let best = ''
  for (const r of store.runs) if (r.source_id === s.id && r.finished_at && String(r.finished_at) > best) best = String(r.finished_at)
  return best
}
function footText(s) {
  const live = s.run_state && s.run_state.running
  const rs = runState(s)
  if (live || rs.running) {
    const n = (live && Number(s.run_state.fetched)) || rs.fetched || 0
    return n ? '已抓 ' + n + ' 条' : '首批抓取中…'
  }
  const f = lastFinish(s)
  return f ? fmt(f) : ''
}

/* 卡片统计带 —— 限速显示：已归属源（站点权威）读站点档回显 site_access。
   源级 fetch 里**根本没有** rate_per_min 这个键（_strip_transport 写入时已剥离），旧写法
   `(s.fetch && s.fetch.rate_per_min) || 0` 会把「无此键」渲染成 `0 次/分`，而 0 是合法的
   「不限速」值 → 「站点档接管」被误读成「没限速」。显示口径：0（不限速）与未配一律显示 `—`，
   真值才显示数字；「随站点」由标签注明，详见 tooltip。 */
function siteRate(s) {
  const sa = (s && s.site_access) || null
  return sa && sa.rate_per_min != null ? sa.rate_per_min : null
}
function rateOf(s) {
  const sr = siteRate(s)
  if (sr != null) return sr
  const f = (s && s.fetch) || {}
  return 'rate_per_min' in f ? f.rate_per_min : null
}
/* 标签用无空格中点（宽度≈4 字，与相邻「累计采集」同宽）→ 不会挤到换行错位 */
function rateLabel(s) { return siteRate(s) != null ? '限速·站点' : '限速' }
function rateText(s) { return rateOf(s) ? `${rateOf(s)} 次/分` : '—' }
function rateTip(s) {
  const n = rateOf(s)
  if (siteRate(s) != null) {
    return n
      ? `随站点档：${n} 次/分（约 ${Math.max(1, Math.round(60 / n))} 秒/次）—— 在站点档案「访问风控」里修改`
      : '随站点档：不限速（站点未配置节流）'
  }
  if (n == null) return '源级未配置限速（引擎按默认档兜底）'
  return n ? `${n} 次/分（约 ${Math.max(1, Math.round(60 / n))} 秒/次）` : '不限速（源级配置为 0 = 无节流）'
}
function ratePctTip(s) {
  const m = store.metricsBySource[s.id] || {}
  if (m.rate != null) return '可达率：URL 级 HTTP 可达比例 ok/(ok+4xx+5xx+错误)——进程内实时计数，后端重启后清零'
  return '可达率：URL 级 HTTP 可达比例，聚合近 200 次运行的落库页级计数（ok/4xx/5xx/错误），重启不丢'
}
function ratePct(s) {
  /* 可达率口径（URL 级，页粒度）——**这只是 HTTP 可达，不是采集成功率**，
     抽不抽得出内容看相邻的 collectRate：
     ① 进程内 fetch 计数（/metrics，含 ok/4xx/5xx/错误细分）实时优先；
     ② 无实时计数（后端重启 metrics 清零）→ 聚合 occurrences 落库的
        quality_flags.outcomes（engine._get 每页记一次 → runner 随 quality 落库），
        成功率持久化、可 <100% —— 不再用 run 状态兜底（run 只在其终局异常才 error，
        个别页 4xx/5xx 全被 success 吞掉 → 恒 100% 的假象）。
     ③ 两条路都无数据（老版本 run / 本轮零请求）→ '—'。 */
  const m = store.metricsBySource[s.id] || {}
  if (m.rate != null) return m.rate + '%'
  let ok = 0, bad = 0
  for (const r of store.runs) {
    if (r.source_id !== s.id) continue
    const o = (r.quality_flags && r.quality_flags.outcomes) || {}
    ok += Number(o.ok) || 0
    bad += (Number(o.http_4xx) || 0) + (Number(o.http_5xx) || 0) + (Number(o.error) || 0)
  }
  const n = ok + bad
  return n ? Math.round((ok / n) * 100) + '%' : '—'
}
function collectRateTip(s) {
  return '采集率：分阶段选择器命中比例 (列表命中+正文命中)/(列表页+详情页)——'
       + '与「可达率」正交：页面请求成功（可达）不等于抽得出内容（采集）；'
       + '聚合近 200 次运行的落库计数，零请求/无选择器信号的源显示 —'
}
function collectRate(s) {
  /* 采集率口径（阶段命中，非 HTTP）：
     分子 = list_hit + content_hit（列表页抽到链接 / 详情页抽到正文），
     分母 = list_total + detail_total（跑过解析的列表页 / 抓到的详情页）。
     与 drift.hit_rate 同口径，但**不读它**——它在 total==0 时返回 100.0 是假值，
     故这里用 runner 落库的原始计数自己算，total==0 一律显示 '—'（没有可判的）。 */
  let hit = 0, total = 0
  for (const r of store.runs) {
    if (r.source_id !== s.id) continue
    const q = r.quality_flags || {}
    hit += (Number(q.list_hit) || 0) + (Number(q.content_hit) || 0)
    total += (Number(q.list_total) || 0) + (Number(q.detail_total) || 0)
  }
  return total ? Math.round((hit / total) * 100) + '%' : '—'
}
function producedOf(s) {
  let n = 0
  for (const r of store.runs) if (r.source_id === s.id) n += Number(r.produced) || 0
  return n
}

/* 卡片迷你火花线：几何在 utils/spark.js（纯函数，有单测）；此处只把 store.runs 接进去。
   三态：≥2 点 → 折线；恰好 1 点 → 圆点（单点连不成线，旧版直接空成占位，看着像「已抓却没产出」）；
   0 点 → 占位文案。 */
function tileSparkPts(s) { return sparkPoints(sparkVals(store.runs, s.id)) }
function tileSparkDot(s) { return sparkDot(sparkVals(store.runs, s.id)) }
function runCount(s) { return store.runs.filter(r => r.source_id === s.id).length }
/* 火花线占位文案：<2 条运行画不成线 —— 旧版恒显示「产出趋势」，看着像「已抓却没产出」。
   0 条保留中性标签（左列「尚无运行」已说明），1 条明说只有 1 次；tip 统一解释成线条件。 */
function sparkHint(s) { return runCount(s) === 1 ? '仅 1 次运行' : '产出趋势' }
function sparkHintTip(s) {
  const n = runCount(s)
  return n === 0
    ? '本源尚无运行记录；折线至少需要 2 次运行才能绘制'
    : `本源仅有 ${n} 次运行记录，折线至少需要 2 次才能绘制（到「任务历史」按本源筛选可看该次明细）`
}
/* 累计采集口径自证：数值 = 已载入的本源运行 produced 之和，而列表只载入**全租户最近 200 次**
   运行 → 超窗后更早的历史不再计入（数字会「缩水」）。除本 tooltip 外无其他口径说明。 */
function producedTip(s) {
  return `本源已载入的 ${runCount(s)} 次运行产出条数之和；列表仅载入全租户最近 200 次运行，`
    + '更早历史请到「任务历史」按本源筛选查看'
}

async function remove(s) {
  if (!press(s.id)) return  // 两击删除：首击武装，二击才真删（无弹窗/toast）
  await store.removeSource(s.id)
}

/* A1/B轮 超管手动恢复反爬暂停：已归属源被站点级暂停 → 恢复整站（dsStore.resumeSite 清 access.health）；
   无归属源维持源级恢复（resumeSource 清 cs anti_crawl） */
async function resume(s) {
  if (sitePaused(s)) {
    if (!(await confirm.ask({ title: '恢复站点抓取', message: `采集源「${s.name}」所属站点「${s.data_source_name || '—'}」处于站点级反爬暂停。立即恢复整站抓取（其下全部已归属采集源一并恢复）？冷却期立即解除，可能再次触发反爬拦截。`, confirmText: '恢复站点' }))) return
    try { await dsStore.resumeSite(s.data_source_id) }
    /* 失败提示归 store.resumeSite（它自吞异常+弹全局提示后再 rethrow）——此处再弹一遍是同一条
       提示的重复投递（旧全局 toast 会因此叠两条一模一样的）。 */
    catch (e) { /* store 已提示 */ }
    return
  }
  if (!(await confirm.ask({ title: '恢复采集', message: `确定立即恢复采集源「${s.name}」？反爬暂停冷却期将立即解除，可能再次触发反爬拦截。`, confirmText: '恢复采集' }))) return
  try {
    await store.resumeSource(s.id)
  } catch (e) {
    app.t(e.message, 'error')
  }
}

async function batchToggle(on) {
  const targets = sel.value.slice()
  // 与单条切换同口径：仅 approved 且状态相反的才可操作；其余静默跳过并明确告知
  const actionable = targets.filter(id => {
    const s = store.sources.find(x => x.id === id)
    return !!s && s.status === 'approved' && s.enabled !== on
  })
  const skipped = targets.length - actionable.length
  // 无可操作源（仅已批准且状态相反的源可操作）→ 静默返回，不弹 warning
  if (!actionable.length) return
  const extra = skipped ? `（${skipped} 个非已批准/状态一致将跳过）` : ''
  if (!(await confirm.ask({ title: on ? '批量启用' : '批量停用', message: `${on ? '启用' : '停用'}已选 ${actionable.length} 个采集源？${extra}`, confirmText: on ? '启用' : '停用' }))) return
  batchBusy.value = true
  try {
    for (const id of actionable) {
      const s = store.sources.find(x => x.id === id)
      if (s) await store.toggleEnabled(s)
    }
  } finally {
    batchBusy.value = false
  }
  sel.value = []
}
async function batchRemove() {
  const targets = sel.value.slice()
  // 与单条删除同口径：approved 源仅超管可删；编辑器勾选到的 approved 源在批量里跳过
  const deletable = targets.filter(id => {
    const s = store.sources.find(x => x.id === id)
    return !!s && (s.status !== 'approved' || store.isSuper)
  })
  // 全不可删（已批准的仅超管可删）→ 静默复位，不弹 warning（两击删除无 toast）
  if (!deletable.length) {
    disarm()
    return
  }
  if (!press('batch')) return  // 两击删除：首击武装「确认删除」，二击执行（无弹窗/toast）
  batchBusy.value = true
  try {
    for (const id of deletable) {
      await store.removeSource(id)  // removeSource 守卫失败自吞静默
    }
  } finally {
    batchBusy.value = false
  }
  sel.value = []
}

/* 导出清单：纯客户端 CSV（BOM + 公式注入防护 + 引号转义），无需鉴权 fetch */
function csvCell(v) {
  let s = String(v ?? '')
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s
  if (/[",\n]/.test(s)) s = '"' + s.replace(/"/g, '""') + '"'
  return s
}
function schedOf(s) {
  const sc = s.schedule || {}
  const map = { daily: '每天定时', cron: 'cron', manual: '仅手动' }
  return sc.type === 'cron' && sc.cron ? 'cron · ' + sc.cron : (map[sc.type] || sc.type || '—')
}
async function exportCsv() {
  const targets = sel.value.map(id => store.sources.find(s => s.id === id)).filter(Boolean)
  // 批量栏仅在 sel.length>0 时渲染，此处只在「勾选行已被外部删除」时兜底 → 静默
  if (!targets.length) return
  const head = ['名称', '主域名', '类型', '状态', '调度', '归属站点', '种子 URL', '最近运行']
  const rows = targets.map(s => [
    s.name,
    firstDomain(s),
    TYPE_LABEL[s.type] || s.type,
    STATUS_LABEL[s.status] || s.status,
    schedOf(s),
    s.data_source_name || '',
    (s.seeds || []).join('; '),
    fmt(runState(s).finished_at),
  ])
  const csv = '﻿' + [head, ...rows].map(r => r.map(csvCell).join(',')).join('\r\n')
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'crawl-sources-' + new Date().toISOString().slice(0, 10) + '.csv'
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>
