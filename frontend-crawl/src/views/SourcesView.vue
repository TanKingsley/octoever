<template>
  <div class="ds-page">
    <!-- 指标行（纯前端真实计数，无伪造健康/归档） -->
    <div class="ds-metrics" aria-label="采集源概览">
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">采集源总数</div>
          <div class="ds-metric-val total">{{ store.sources.length }}</div>
          <div class="ds-metric-sub">全量台账</div>
        </div>
        <div class="ds-metric-badge total" v-html="app.icons.database"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">运行中</div>
          <div class="ds-metric-val running">{{ runningCount }}</div>
          <div class="ds-metric-sub">抓取进行中</div>
        </div>
        <div class="ds-metric-badge running" v-html="app.icons.play"></div>
      </div>
      <div class="ds-metric">
        <div class="ds-metric-info">
          <div class="ds-metric-lbl">已暂停</div>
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

    <!-- 工具栏：5 筛选 + 视图切换 + 刷新 + 新建入口 -->
    <div class="ds-toolbar">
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
      <div class="ds-view-toggle" role="group" aria-label="视图切换">
        <button type="button" :class="{ active: view === 'card' }" @click="view = 'card'">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7"/><rect x="14" y="3" width="7" height="7"/><rect x="14" y="14" width="7" height="7"/><rect x="3" y="14" width="7" height="7"/></svg>
          卡片
        </button>
        <button type="button" :class="{ active: view === 'table' }" @click="view = 'table'">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
          表格
        </button>
      </div>
      <button class="btn btn-ghost btn-sm" :disabled="refreshing" @click="refreshSources">
        <span v-if="refreshing" class="spinner"></span>
        <span v-else v-html="app.icons.refresh"></span>
        刷新
      </button>
      <template v-if="store.canEdit">
        <button class="btn btn-primary btn-sm" @click="$emit('fromSite')">
          <span v-html="app.icons.link"></span> 从站点创建
        </button>
        <button class="btn btn-ghost btn-sm" @click="$emit('fromTemplate')">
          <span v-html="app.icons.zap"></span> 从模板创建
        </button>
        <button class="btn btn-ghost btn-sm" @click="$emit('newCustom')">
          <span v-html="app.icons.plus"></span> 直接新建
        </button>
      </template>
    </div>

    <!-- ═══ 卡片视图（主从布局） ═══ -->
    <div v-show="view === 'card'" class="src-master">
      <!-- 左：采集任务列表 -->
      <div class="src-list-panel">
        <div class="src-panel-head">
          <div class="src-panel-title">采集任务列表</div>
          <div class="src-panel-count">{{ filtered.length }}</div>
        </div>
        <div class="src-list">
          <div v-for="s in paged" :key="s.id" class="src-card"
               :class="{ active: selectedId === s.id, running: s.run_state && s.run_state.running }"
               role="button" tabindex="0" :aria-label="s.name" @click="selectedId = s.id" @keyup.enter="selectedId = s.id">
            <span class="src-card-checkbox" :class="{ checked: sel.includes(s.id) }" role="checkbox"
                  :aria-checked="sel.includes(s.id)" :tabindex="0"
                  @click.stop="toggleSel(s)" @keyup.enter.stop="toggleSel(s)">
              <span v-html="app.icons.check"></span>
            </span>
            <div class="src-card-top">
              <div class="src-card-title-group">
                <div class="src-card-title" :title="s.name">{{ s.name }}</div>
                <div class="src-card-domain" :title="(s.allowed_domains || []).join('，')">
                  {{ firstDomain(s) }}
                  <template v-if="(s.allowed_domains || []).length > 1"> +{{ s.allowed_domains.length - 1 }}</template>
                </div>
              </div>
              <div class="src-card-actions">
                <button class="icon-btn" title="详情" aria-label="详情" @click.stop="go('/sources/' + s.id)"><span v-html="app.icons.eye"></span></button>
                <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="icon-btn" title="编辑" aria-label="编辑" @click.stop="$emit('edit', s)"><span v-html="app.icons.edit"></span></button>
                <button v-if="resubmittable(s) && store.canEdit" class="icon-btn" :title="submitTitle(s)" :aria-label="submitLabel(s)" :disabled="busySubmit.has(s.id)" @click.stop="submitSource(s.id)"><span v-if="busySubmit.has(s.id)" class="spinner"></span><span v-else v-html="s.status === 'rejected' ? app.icons.refresh : app.icons.check"></span></button>
                <button v-if="canRun(s)" class="icon-btn primary" title="立即抓取" aria-label="立即抓取" :disabled="busyRun.has(s.id)" @click.stop="runSource(s)"><span v-if="busyRun.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.play"></span></button>
                <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="icon-btn hover-red" title="删除" aria-label="删除" @click.stop="remove(s)"><span v-html="app.icons.trash"></span></button>
              </div>
            </div>
            <div class="src-card-status">
              <!-- gaps doc D 状态合并：超管看全量，非超管折叠成 运行中/已停止/异常 三态 -->
              <template v-if="store.isSuper">
                <span class="tag status-pill" :style="statusPill(s)">{{ STATUS_LABEL[s.status] }}</span>
              </template>
              <template v-else>
                <span class="dot" :class="'d-' + collapsedStatus(s).key"></span>
                <span class="collapsed">{{ collapsedStatus(s).label }}</span>
                <span v-if="s.status !== 'approved'" class="muted" style="font-size:11px">· {{ STATUS_LABEL[s.status] }}</span>
                <span v-else-if="!s.enabled" class="muted" style="font-size:11px">· 未启用</span>
              </template>
              <!-- P1 #6/B轮 反爬暂停徽标：已归属源看站点级（封整站），无归属源维持源级；超管恢复分别走站点/源 -->
              <template v-if="sitePaused(s)">
                <span class="drift-badge anti-pause" :title="sitePauseTip(s)">
                  <span v-html="app.icons.alert" style="opacity:.85"></span>站点已暂停至 {{ sitePauseUntil(s) }}
                </span>
                <button v-if="store.isSuper" class="btn btn-ghost btn-sm" style="margin-left:6px"
                        title="站点级反爬暂停：恢复整站抓取（清站点访问风控暂停态、冷却期立即解除）"
                        @click.stop="resume(s)"><span v-html="app.icons.play"></span>恢复站点</button>
              </template>
              <template v-else-if="isPaused(s)">
                <span class="drift-badge anti-pause" :title="pauseTip(s)">
                  <span v-html="app.icons.alert" style="opacity:.85"></span>已暂停至 {{ pauseUntil(s) }}
                </span>
                <button v-if="store.isSuper" class="btn btn-ghost btn-sm" style="margin-left:6px"
                        title="手动恢复采集（清反爬暂停、冷却期立即解除）"
                        @click.stop="resume(s)"><span v-html="app.icons.play"></span>恢复</button>
              </template>
              <!-- 已拒绝：显示拒绝原因（可编辑修正后重新提交） -->
              <div v-if="s.status === 'rejected' && s.reject_reason" class="reject-note" :title="s.reject_reason">{{ s.reject_reason }}</div>
            </div>
            <div class="src-card-meta">
              <span class="tag">{{ TYPE_LABEL[s.type] || s.type }}</span>
              <a v-if="s.data_source_name" class="ds-count-link" :title="'查看归属站点档案'" @click.stop="openDs(s)">{{ s.data_source_name }}</a>
              <span v-else class="muted">未关联站点</span>
            </div>
            <div class="src-card-footer">
              <svg class="src-card-spark" width="60" height="24" viewBox="0 0 60 24" preserveAspectRatio="none" aria-hidden="true">
                <polyline v-if="srcSpark(s)" :points="srcSpark(s)" fill="none" stroke="var(--c-accent)"
                          stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
              </svg>
              <div class="last-run">
                <template v-if="s.run_state && s.run_state.running">
                  <span class="run-tag"><span class="spinner"></span> 抓取中 {{ s.run_state.fetched || 0 }}</span>
                </template>
                <template v-else-if="runState(s).running">
                  <span class="run-tag"><span class="spinner"></span> 抓取中</span>
                </template>
                <template v-else-if="runState(s).failed">
                  <span class="run-tag err" :title="runState(s).error">失败</span>
                </template>
                <template v-else-if="runState(s).finished_at">
                  <span class="last-time" :title="runTip(s)">{{ fmt(runState(s).finished_at) }}</span>
                </template>
                <template v-else><span class="muted" style="font-size:11px">暂无运行</span></template>
              </div>
            </div>
          </div>

          <!-- 卡片视图空态 -->
          <div v-if="store.loading && !store.sources.length" class="src-list-empty">
            <div class="skel"><div class="skel-bar" style="width:70%"></div><div class="skel-bar" style="width:45%"></div><div class="skel-bar" style="width:55%"></div></div>
          </div>
          <div v-else-if="!filtered.length" class="src-list-empty">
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
                <li>点击右上角「从站点创建」，选一个站点预设栏目；或「直接新建」粘一个列表页 URL</li>
                <li>点「自动识别」→ 判定类型 + 推荐模板，一键应用</li>
                <li>保存 → 提交（合规检查）→ 批准后点「立即抓取」</li>
              </ol>
            </template>
          </div>
        </div>
      </div>

      <!-- 右：粘性详情面板 -->
      <div class="src-detail-panel">
        <SourceDetailPanel :source="selected" @edit="$emit('edit', $event)" />
      </div>
    </div>

    <!-- ═══ 表格视图（保留） ═══ -->
    <div v-show="view === 'table'" class="card">
      <div class="table-wrap">
        <table class="src-table">
          <thead>
            <tr>
              <th style="width:34px"><input type="checkbox" :checked="allChecked" @change="toggleAll" /></th>
              <th>采集源</th>
              <th>状态</th>
              <th>类型</th>
              <th>域名</th>
              <th>所属站点</th>
              <th>限速</th>
              <th v-if="store.isSuper">启用</th>
              <th>创建人</th>
              <th>最近运行</th>
              <th style="width:220px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in paged" :key="s.id" :class="{ running: s.run_state && s.run_state.running }"
                class="row-link" @click="go('/sources/' + s.id)">
              <td @click.stop><input type="checkbox" :value="s.id" v-model="sel" /></td>
              <td>
                <div class="src-name">
                  <span class="nm" :title="s.name">{{ s.name }}</span>
                </div>
              </td>
              <td>
                <!-- gaps doc D 状态合并：非超管只见「运行中/已停止/异常」，审批/启用细节折叠进详情页 -->
                <span v-if="store.isSuper" class="td-status">
                  <span class="dot" :class="'d-' + s.status"></span>{{ STATUS_LABEL[s.status] }}
                </span>
                <span v-else class="td-status">
                  <span class="dot" :class="'d-' + collapsedStatus(s).key"></span>{{ collapsedStatus(s).label }}
                  <span v-if="s.status !== 'approved'" class="muted" style="font-size:11px">· {{ STATUS_LABEL[s.status] }}</span>
                  <span v-else-if="!s.enabled" class="muted" style="font-size:11px">· 未启用</span>
                </span>
                <!-- 已拒绝：显示拒绝原因（可编辑修正后重新提交） -->
                <div v-if="s.status === 'rejected' && s.reject_reason" class="reject-note" :title="s.reject_reason">{{ s.reject_reason }}</div>
                <!-- P1 #6/B轮 反爬暂停徽标：已归属源看站点级（site_paused 注解，封整站），无归属源维持源级；到期即隐 -->
                <template v-if="sitePaused(s)">
                  <span class="drift-badge anti-pause" :title="sitePauseTip(s)">
                    <span v-html="app.icons.alert" style="opacity:.85"></span>站点已暂停至 {{ sitePauseUntil(s) }}
                  </span>
                  <button v-if="store.isSuper" class="btn btn-ghost btn-sm" style="margin-left:6px"
                          title="站点级反爬暂停：恢复整站抓取（清站点访问风控暂停态、冷却期立即解除）"
                          @click.stop="resume(s)"><span v-html="app.icons.play"></span>恢复站点</button>
                </template>
                <template v-else-if="isPaused(s)">
                  <span class="drift-badge anti-pause" :title="pauseTip(s)">
                    <span v-html="app.icons.alert" style="opacity:.85"></span>已暂停至 {{ pauseUntil(s) }}
                  </span>
                  <!-- A1 超管手动恢复反爬暂停源：后端 POST /sources/{id}/resume 清暂停态、冷却期立即解除 -->
                  <button v-if="store.isSuper" class="btn btn-ghost btn-sm" style="margin-left:6px"
                          title="手动恢复采集（清反爬暂停、冷却期立即解除）"
                          @click.stop="resume(s)"><span v-html="app.icons.play"></span>恢复</button>
                </template>
              </td>
              <td class="muted">{{ TYPE_LABEL[s.type] || s.type }}</td>
              <td class="muted dom" :title="(s.allowed_domains || []).join('，')">
                {{ firstDomain(s) }}
                <template v-if="(s.allowed_domains || []).length > 1"> +{{ s.allowed_domains.length - 1 }}</template>
              </td>
              <td>
                <a v-if="s.data_source_name" class="ds-count-link" :title="'查看归属站点档案'" @click.stop="openDs(s)">{{ s.data_source_name }}</a>
                <span v-else class="muted">—</span>
              </td>
              <td class="muted">{{ (s.fetch && s.fetch.rate_per_min) || 0 }}/分</td>
              <td v-if="store.isSuper">
                <label v-if="s.status === 'approved'" class="toggle"
                       :title="s.enabled ? '停用' : '启用'">
                  <input type="checkbox" :checked="s.enabled"
                         @change.stop="store.toggleEnabled(s)" />
                  <span class="slider"></span>
                </label>
                <span v-else class="muted">—</span>
              </td>
              <td class="muted">{{ s.created_by || '—' }}</td>
              <td class="muted">
                <template v-if="s.run_state && s.run_state.running">
                  <span class="run-tag"><span class="spinner"></span> 抓取中 {{ s.run_state.fetched || 0 }}</span>
                </template>
                <template v-else>
                  <span v-if="runState(s).running" class="run-tag"><span class="spinner"></span> 抓取中</span>
                  <span v-else-if="runState(s).failed" class="run-tag err" :title="runState(s).error">失败</span>
                  <span v-else-if="runState(s).finished_at" class="run-tag" :title="runTip(s)">{{ fmt(runState(s).finished_at) }}</span>
                  <span v-else>—</span>
                </template>
              </td>
              <td @click.stop>
                <div class="btn-group">
                  <button class="btn btn-ghost btn-sm" title="详情" aria-label="详情" @click="go('/sources/' + s.id)"><span v-html="app.icons.eye"></span></button>
                  <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="btn btn-ghost btn-sm" title="编辑" aria-label="编辑" @click="$emit('edit', s)"><span v-html="app.icons.edit"></span></button>
                  <button v-if="resubmittable(s) && store.canEdit" class="btn btn-ghost btn-sm" :title="submitTitle(s)" :aria-label="submitLabel(s)" :disabled="busySubmit.has(s.id)" @click="submitSource(s.id)"><span v-if="busySubmit.has(s.id)" class="spinner"></span><span v-else v-html="s.status === 'rejected' ? app.icons.refresh : app.icons.check"></span></button>
                  <button v-if="canRun(s)" class="btn btn-primary btn-sm" title="立即抓取" aria-label="立即抓取" :disabled="busyRun.has(s.id)" @click="runSource(s)"><span v-if="busyRun.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.play"></span></button>
                  <button v-if="store.canEdit && (s.status !== 'approved' || store.isSuper)" class="btn btn-ghost btn-sm hover-red" title="删除" aria-label="删除" @click="remove(s)"><span v-html="app.icons.trash"></span></button>
                </div>
              </td>
            </tr>
            <!-- E5 列表骨架屏：首屏加载中先占位，避免空态/内容闪烁 -->
            <tr v-if="store.loading && !store.sources.length" class="skel-row">
              <td colspan="11">
                <div class="skel">
                  <div class="skel-bar" style="width:28%"></div>
                  <div class="skel-bar" style="width:14%"></div>
                  <div class="skel-bar" style="width:18%"></div>
                  <div class="skel-bar" style="width:12%"></div>
                  <div class="skel-bar" style="width:10%"></div>
                </div>
              </td>
            </tr>
            <tr v-else-if="!filtered.length">
              <!-- gaps E 空态示例引导：非超管折叠掉「启用」列，colspan 随之少 1 -->
              <td :colspan="store.isSuper ? 11 : 10" class="empty-state empty-cell">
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
                    <li>点击右上角「新建采集源」，粘一个列表页 URL（如 <code>https://example.gov.cn/list</code>）</li>
                    <li>点「自动识别」→ 判定类型 + 推荐模板，一键应用</li>
                    <li>保存 → 提交（合规检查）→ 批准后点「立即抓取」</li>
                  </ol>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- ═══ 抓取热力图（两视图下方常显，真实 runs 缓存着色；列=当月逐日抓取量，行=采集源，默认当月可翻历史月） ═══ -->
    <div v-if="filtered.length" class="health-map-panel">
      <div class="health-map-header">
        <div class="health-map-title">采集抓取热力图<span class="hm-month-chip">{{ hmLabel }}</span></div>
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
          <div v-for="s in hmRows" :key="s.id" class="heatmap-row-label"
               :class="{ selected: selectedId === s.id }" :title="hmRowTip(s)">{{ s.name }}</div>
          <div v-if="hmExtra > 0" class="heatmap-row-label muted" title="其余采集源按本月抓取量排序，未展开">+{{ hmExtra }}</div>
        </div>
        <div class="heatmap-container">
          <div v-for="d in hmDays" :key="d.key" class="heatmap-col" :class="{ 'wk-end': d.wd === 0 }">
            <div class="heatmap-col-label" :class="{ 'is-today': d.isToday }" :title="hmDayTitle(d)">{{ d.dom }}</div>
            <div v-for="s in hmRows" :key="s.id" class="heatmap-cell"
                 :class="{ none: !hmHasRunOn(s, d.key), selected: selectedId === s.id }"
                 :style="hmCellStyle(s, d.key)" :title="cellTitle(s, d.key)"
                 role="button" @click="selectedId = s.id"></div>
          </div>
        </div>
      </div>
    </div>

    <!-- 分页（卡片/表格共用） -->
    <div v-if="filtered.length > pageSize" class="page-nav">
      <span class="hint">第 {{ page }} / {{ totalPages }} 页 · 共 {{ filtered.length }} 条</span>
      <div class="btn-group">
        <button class="btn btn-ghost btn-sm" :disabled="page <= 1" @click="page--">上一页</button>
        <button class="btn btn-ghost btn-sm" :disabled="page >= totalPages" @click="page++">下一页</button>
      </div>
    </div>

    <!-- 批量栏 -->
    <div v-if="sel.length" class="batch-bar" :class="{ disabled: store.loading }">
      <span class="hint">已选 {{ sel.length }} 项</span>
      <button v-if="store.isSuper" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(true)"><span v-if="batchBusy" class="spinner"></span>批量启用</button>
      <button v-if="store.isSuper" class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="batchToggle(false)"><span v-if="batchBusy" class="spinner"></span>批量停用</button>
      <button class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="exportCsv"><span v-html="app.icons.download"></span>导出清单</button>
      <button class="btn btn-danger btn-sm" :disabled="batchBusy" @click="batchRemove"><span v-if="batchBusy" class="spinner"></span>批量删除</button>
      <button class="btn btn-ghost btn-sm" :disabled="batchBusy" @click="sel = []">取消</button>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'
import { useDataSourceStore } from '../stores/dataSources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { statusPill } from '../utils/style.js'
import { go } from '../router.js'
import SourceDetailPanel from '../components/SourceDetailPanel.vue'

defineEmits(['edit', 'fromSite', 'fromTemplate', 'newCustom'])
const app = useAppStore()
const store = useSourceStore()
const dsStore = useDataSourceStore()
const ui = useUiStore()
const confirm = useConfirmStore()

function openDs(s) { if (s.data_source_id) ui.openDsDetail(s.data_source_id, 'info') }  // 采集源 → 归属站点档案

/* gaps doc D 状态合并：非超管列表把审批/启停状态折叠成「运行中/已停止/异常」三态（详情页看全量） */
function collapsedStatus(s) {
  const rs = s.run_state || {}
  if (rs.running) return { key: 'running', label: '运行中' }
  if (rs.failed) return { key: 'error', label: '异常' }
  return { key: 'stopped', label: '已停止' }
}

const q = ref('')
const st = ref('')
const ty = ref('')
const sched = ref('')
const siteId = ref('')
const sel = ref([])
const view = ref('card')
const selectedId = ref(null)

/* A5 防双击：每行 in-flight guard（reactive Set 驱动按钮 disabled+spinner，防双 POST） */
const busyRun = reactive(new Set())
const busySubmit = reactive(new Set())
const batchBusy = ref(false)
async function runSource(s) {
  busyRun.add(s.id)
  try { await store.runSource(s.id) } finally { busyRun.delete(s.id) }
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

/* G2.3 刷新反馈：loadSources 不置 store.loading（那是 loadAll 全量口径），本地 refreshing 驱动 spinner+禁用 */
const refreshing = ref(false)
async function refreshSources() {
  refreshing.value = true
  try { await store.loadSources() } finally { refreshing.value = false }
}

/* 指标行计数（真实）：已暂停=已批准但启停开关关闭（草稿/待审无开关，不算暂停） */
const runningCount = computed(() => store.sources.filter(s => (s.run_state && s.run_state.running) || runState(s).running).length)
const disabledCount = computed(() => store.sources.filter(s => s.status === 'approved' && !s.enabled).length)
const failedCount = computed(() => store.sources.filter(s => runState(s).failed).length)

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
}))

const allChecked = computed(() => filtered.value.length > 0 && sel.value.length === filtered.value.length)
function toggleAll(e) {
  sel.value = e.target.checked ? filtered.value.map(s => s.id) : []
}
function toggleSel(s) {
  const i = sel.value.indexOf(s.id)
  if (i >= 0) sel.value.splice(i, 1)
  else sel.value.push(s.id)
}

/* 客户端分页（与站点档案同款，卡片/表格共用） */
const page = ref(1)
const pageSize = 10
const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize)))
const paged = computed(() => filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize))

/* 筛选变化归位第一页 + 自动选中首卡 */
watch([q, st, ty, sched, siteId], () => {
  page.value = 1
  selectedId.value = filtered.value[0]?.id ?? null
})
watch(() => store.sources.length, () => { if (page.value > totalPages.value) page.value = totalPages.value })
/* 翻页后选中卡不在当前页 → 回指本页第一张 */
watch(paged, list => {
  if (!list.some(s => s.id === selectedId.value)) selectedId.value = list[0]?.id ?? null
}, { immediate: true })

const selected = computed(() => store.sources.find(s => s.id === selectedId.value) || null)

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

/* 卡片迷你火花线：本源最近 12 次运行 produced（与详情面板同款数学） */
function sparkPoints(vals, w, h) {
  const s = vals.filter(v => typeof v === 'number' && !isNaN(v))
  if (s.length < 2) return ''
  const min = Math.min(...s), max = Math.max(...s)
  const range = max - min || 1
  const pad = 3
  return s.map((v, i) => {
    const x = pad + i * (w - pad * 2) / (s.length - 1)
    const y = h - pad - (v - min) / range * (h - pad * 2)
    return `${x.toFixed(1)},${y.toFixed(1)}`
  }).join(' ')
}
function srcSpark(s) {
  const runs = store.runs.filter(r => r.source_id === s.id).slice(0, 12).map(r => Number(r.produced) || 0).reverse()
  return sparkPoints(runs, 60, 24)
}

async function remove(s) {
  if (!(await confirm.ask({ title: '删除采集源', message: `确定删除采集源「${s.name}」？此操作不可恢复。`, danger: true, confirmText: '删除' }))) return
  await store.removeSource(s.id)
}

/* A1/B轮 超管手动恢复反爬暂停：已归属源被站点级暂停 → 恢复整站（dsStore.resumeSite 清 access.health）；
   无归属源维持源级恢复（resumeSource 清 cs anti_crawl） */
async function resume(s) {
  if (sitePaused(s)) {
    if (!(await confirm.ask({ title: '恢复站点抓取', message: `采集源「${s.name}」所属站点「${s.data_source_name || '—'}」处于站点级反爬暂停。立即恢复整站抓取（其下全部已归属采集源一并恢复）？冷却期立即解除，可能再次触发反爬拦截。`, confirmText: '恢复站点' }))) return
    try { await dsStore.resumeSite(s.data_source_id) }
    catch (e) { app.t(e.message, 'error') }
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
  if (!actionable.length) {
    app.t(`所选采集源均无需${on ? '启用' : '停用'}（仅已批准且状态相反的源可操作）`, 'warning')
    return
  }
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
  const skipped = targets.length - deletable.length
  if (!deletable.length) {
    app.t('所选采集源均不可删除（已批准的仅超管可删）', 'warning')
    return
  }
  const extra = skipped ? `（${skipped} 个已批准的将跳过，仅超管可删）` : ''
  if (!(await confirm.ask({ title: '批量删除采集源', message: `确定删除已选 ${deletable.length} 个采集源？此操作不可恢复。${extra}`, danger: true, confirmText: '删除' }))) return
  batchBusy.value = true
  try {
    for (const id of deletable) {
      try {
        await store.removeSource(id)
      } catch (e) {
        app.t(e.message, 'error')
      }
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
  if (!targets.length) { app.t('请先勾选要导出的采集源', 'warning'); return }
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
  app.t(`已导出 ${targets.length} 个采集源清单`)
}

/* ═══ 抓取热力图：按日历月展示（默认当前月；可上翻历史月回看；月历翻篇自动跟进到当月）。
   列=当月 1~末日、行=采集源（按本月抓取量降序）；色深=当日抓取页面数相对当月单日最大值的归一化渐变 */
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
  hmMonth.value = t > cur ? cur : t  // 不超前当前月（next 按钮已禁用，此处兜底）
}
function hmJumpCur() { hmMonth.value = curMonthStart() }
/* 月历翻篇自动跟进：仅当用户正停靠「当时的当前月」才顺滑滚进新月份（如 9 月停在当月，10 月 1 日自动转 10 月）；
   主动翻了历史月则停留不打扰，点「当月」即回。每分钟轻查一次，跨月自然日边界即可感知 */
let hmPrevCurKey = monthKeyOf(new Date())
let hmTickTimer = null
function hmMonthRoll() {
  const curKey = monthKeyOf(new Date())
  if (curKey === hmPrevCurKey) return
  if (monthKeyOf(hmMonth.value) === hmPrevCurKey) hmMonth.value = curMonthStart()
  hmPrevCurKey = curKey
}
onMounted(() => { hmTickTimer = setInterval(hmMonthRoll, 60000) })
onBeforeUnmount(() => { if (hmTickTimer) { clearInterval(hmTickTimer); hmTickTimer = null } })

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
  for (const s of filtered.value) {
    const rs = hmSrcRuns.value.get(s.id)
    m.set(s.id, rs ? rs.reduce((a, r) => String(r.started_at || '').slice(0, 7) === mk ? a + (Number(r.fetched) || 0) : a, 0) : 0)
  }
  return m
})
const hmRows = computed(() =>
  [...filtered.value].sort((a, b) => (hmMonthVol.value.get(b.id) || 0) - (hmMonthVol.value.get(a.id) || 0)).slice(0, 15))
const hmExtra = computed(() => Math.max(0, filtered.value.length - hmRows.value.length))
function hmRowTip(s) {
  const v = hmMonthVol.value.get(s.id) || 0
  return `${s.name} · 本月抓取 ${v} 页${v ? '（点击定位该源）' : '（本月无执行）'}`
}
/* 单日抓取量 → 浅→深蓝连续渐变：α = 0.16 + 0.84·√(当日量/当月单日最大量)（sqrt 压低大值、抬高中小值，
   使月内不同量级都能拉开梯度）；未执行留中性空位；有执行但抓到 0 给最浅底+细描边与空位区分 */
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
function cellTitle(s, day) {
  const runs = runsOn(s, day)
  if (!runs.length) return `${s.name} · ${day}：未执行`
  const v = runs.reduce((a, r) => a + (Number(r.fetched) || 0), 0)
  const ok = runs.filter(r => r.status === 'success').length
  const err = runs.filter(r => r.status === 'error').length
  const can = runs.filter(r => r.status === 'cancelled').length
  return `${s.name} · ${day}：抓取 ${v} 页 · ${runs.length} 次运行（成功 ${ok} / 失败 ${err} / 终止 ${can}）`
}
</script>
