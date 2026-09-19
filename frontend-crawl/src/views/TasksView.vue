<template>
  <div class="tv-root" :class="{ 'tv-hug': store.tasks.length < pageSize && totalPages === 1 }">
    <section class="sec">
      <!-- 采集抓取热力图：任务历史月历导览（store.runs 缓存着色；列=当月逐日抓取量，行=采集源 Top5）——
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

      <!-- 任务记录筛选工具栏（紧贴任务表格上方）：左侧=当前筛选范围整段汇总；右侧=源/状态/时间筛选 + 刷新 -->
      <div class="sec-head">
        <span v-if="store.taskSums" class="task-sum-ov" title="当前筛选范围整段汇总（不随翻页截断）：任务条数 · 抓取页数 · 产出条数">
          <span class="st"><b>{{ fmtInt(store.tasksTotal) }}</b><i>任务</i></span>
          <span class="st"><b>{{ fmtInt(store.taskSums.fetched) }}</b><i>抓取页</i></span>
          <span class="st"><b>{{ fmtInt(store.taskSums.produced) }}</b><i>产出条</i></span>
        </span>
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
          <option value="partial">部分采集</option>
          <option value="empty">未采集到</option>
          <option value="error">失败</option>
          <option value="cancelled">已终止</option>
          <option value="paused">已暂停</option>
        </select>
        <select class="mini-select" v-model="timeFilter" title="按开始时间筛选（选预设会覆盖热力图下钻的日期）">
          <option value="">全部时间</option>
          <option value="1h">最近 1 小时</option>
          <option value="24h">最近 24 小时</option>
          <option value="7d">最近 7 天</option>
        </select>
        <button class="btn btn-ghost btn-sm" :disabled="refreshing" @click="loadAll">
          <span v-if="refreshing" class="spinner"></span>
          <span v-else v-html="app.icons.reload"></span>
          刷新
        </button>
      </div>

      <div class="card">
        <div v-if="store.canEdit && sel.length" class="task-selbar">
          <span v-html="app.icons.check" style="flex:none;opacity:.9"></span>
          <span class="tsb-txt">已选 <b class="tsb-n">{{ sel.length }}</b> 个任务</span>
          <span v-if="selRunning.length" class="tsb-note hint">含运行中 {{ selRunning.length }} 条（删除将自动跳过）</span>
          <span v-if="selCont.length" class="tsb-note hint">含在用持续任务 {{ selCont.length }} 条（删除自动跳过，先停用采集源）</span>
          <span v-if="retryableSrcCount" class="tsb-note hint">可重新抓取 {{ retryableSrcCount }} 个源</span>
          <div class="spacer"></div>
          <button class="btn btn-ghost btn-sm" :disabled="busyBatchRetry" @click="batchRetry"
                  :title="retryableSrcCount ? '失败 / 空产出的任务逐源重新触发' : '仅失败 / 空产出任务可重新抓取'">
            <span v-if="busyBatchRetry" class="spinner"></span><span v-else v-html="app.icons.refresh" style="opacity:.85"></span>
            {{ retryableSrcCount ? '重新抓取 ' + retryableSrcCount + ' 个源' : '重新抓取' }}
          </button>
          <button class="btn btn-ghost btn-sm tsb-del" :class="{ 'arm-on': armed === 'batch' }"
                  :disabled="busyBatchDel" @click="batchDelete"
                  :title="armed === 'batch' ? '再次点击确认删除' : '删除勾选任务记录（连同各自留存快照/导出文件；已落库数据保留）'">
            <span v-if="busyBatchDel" class="spinner"></span>
            <span v-else-if="armed === 'batch'" class="arm-txt">确认删除</span>
            <template v-else><span v-html="app.icons.trash" style="opacity:.9"></span>删除记录</template>
          </button>
          <button class="btn btn-ghost btn-sm" :disabled="busyBatchDel || busyBatchRetry" @click="clearBatchSel">取消选择</button>
        </div>
        <div class="table-wrap" ref="twrap">
          <table class="run-tbl run-tasks-tbl" :class="{ 'tv-fill': store.tasks.length === pageSize }">
            <colgroup>
              <col v-if="store.canEdit" class="col-sel">
              <col class="col-name">
              <col class="col-trig">
              <col class="col-stat">
              <col class="col-time">
              <col class="col-time">
              <col class="col-num">
              <col class="col-num">
              <col class="col-tbl">
              <col class="col-err">
              <col class="col-ops">
            </colgroup>
            <thead>
              <tr>
                <th v-if="store.canEdit" class="sel-col">
                  <input ref="headSel" type="checkbox" class="row-check"
                         :checked="allPageSelected" :disabled="!store.tasks.length"
                         @change="togglePageSel" title="全选本页任务">
                </th>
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
                  :class="{ 'sel-row': sel.includes(t.id), 'row-cont': isCont(t) }" :style="rowStyle()"
                  @click="go('/sources/' + t.source_id)">
                <td v-if="store.canEdit" class="sel-col" @click.stop>
                  <input type="checkbox" class="row-check" :value="t.id" v-model="sel"
                         :title="'选择任务 #' + t.id" :aria-label="'选择任务 #' + t.id">
                </td>
                <td :title="t.source_name"><b>{{ t.source_name }}</b></td>
                <td>
                  <span v-if="isCont(t)" class="ts-continuous" :title="contTip(t)">持续{{ t.trigger === 'schedule' ? ' · 定时' : '' }}</span>
                  <span v-else class="muted">{{ t.trigger === 'schedule' ? '定时' : '手动' }}</span>
                </td>
                <td>
                  <span class="task-status" :class="'ts-' + t.status">
                    <span v-if="t.status==='running'" class="spinner"></span>
                    {{ statusText(t.status) }}
                  </span>
                  <span v-if="isCont(t)" class="rounds-chip" :title="'已合并 ' + (t.rounds || 0) + ' 轮定时抓取，单行持续追加（本行=累计 + 最近一轮终局）'">已并 {{ t.rounds || 0 }} 轮</span>
                  <span v-if="t.status==='error' && t.next_retry_at" class="task-status ts-retry"
                        :title="'自动重试已排期：' + fmt(t.next_retry_at) + '（第 ' + t.retry_count + ' 次尝试后）'">
                    待重试 {{ retryAtTime(t.next_retry_at) }}
                  </span>
                  <!-- status='empty' 时状态列已写「未采集到」，此处不再叠一枚同义徽标（避免一行两个说法） -->
                  <span v-if="qualityFlags(t).empty && t.status !== 'empty'" class="task-status ts-quality" :title="qualityTitle(t)">空产出</span>
                  <span v-if="incrDelta(t)" class="task-status ts-incr"
                        :title="'本轮新增 ' + incrDelta(t).new + ' · 跳过已见 ' + incrDelta(t).skipped">新增 {{ incrDelta(t).new }} · 跳过 {{ incrDelta(t).skipped }}</span>
                </td>
                <td class="muted" :title="fmt(t.started_at)">{{ fmtC(t.started_at) }}</td>
                <td class="muted" :title="fmt(t.finished_at)">{{ fmtC(t.finished_at) }}</td>
                <td class="mono-num">
                  <!-- 运行中任务行 = 实时进度：fetched/produced 来自引擎每页回传（live），数值变化即跳动一次。
                       持续父行 fetched/produced = 多轮累计；running 时累计不动，本轮实况以「本轮 +N」小字追加 -->
                  <template v-if="isCont(t)">
                    <span :class="{ 'live-num': t.status === 'running' }">{{ t.fetched }}</span>
                    <span v-if="rl(t).fetched" class="cont-live" :title="'本轮实时抓取 ' + rl(t).fetched + ' 页'">本轮 +{{ rl(t).fetched }}</span>
                  </template>
                  <template v-else>
                    <span :key="t.status === 'running' ? 'f' + t.fetched : 'f'" :class="{ 'live-num': t.status === 'running' }">{{ t.fetched }}</span>
                  </template>
                </td>
                <td class="mono-num">
                  <template v-if="isCont(t)">
                    <span :class="[t.produced === 0 && t.status !== 'running' ? 'zero' : '', { 'live-num': t.status === 'running' }]">{{ t.produced }}</span>
                    <span v-if="rl(t).produced" class="cont-live" :title="'本轮实时产出 ' + rl(t).produced + ' 条'">本轮 +{{ rl(t).produced }}</span>
                  </template>
                  <template v-else>
                    <span :key="t.status === 'running' ? 'p' + t.produced : 'p'"
                          :class="[t.produced === 0 && t.status !== 'running' ? 'zero' : '', { 'live-num': t.status === 'running' }]">{{ t.produced }}</span>
                  </template>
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
                  <!-- 提取任务同款「分段工具组」：同排紧凑钮 + 细分隔，按用途 hover 上色（看=主色/止=红/投=绿/导=蓝/重=橙） -->
                  <span class="op-group">
                    <button class="icon-btn op-view" title="查看任务详情" aria-label="查看任务详情" @click="openDrawer(t)"><span v-html="app.icons.eye"></span></button>
                    <!-- 终止：**点击即发、无确认框**（用户 2026-09-10：「不需要弹窗提示，直接通过按钮的变化
                         来看就行」）。受理后转 spinner「终止已受理」；不可逆的说明从原弹窗移进 title。 -->
                    <button v-if="t.status === 'running'" class="icon-btn op-stop"
                            :class="{ 'is-stopping': isStopping(t) }"
                            :title="isStopping(t) ? '终止已受理：引擎在页面边界收手' : '终止任务（本轮立即收手，已抓部分照常保留；终止不可逆——之后只能重新发起一次抓取）'"
                            :aria-label="isStopping(t) ? '终止已受理' : '终止任务'"
                            :disabled="busyStop.has(t.id) || isStopping(t)" @click="stopTask(t)">
                      <span v-if="busyStop.has(t.id) || isStopping(t)" class="spinner"></span><span v-else v-html="app.icons.stop"></span>
                    </button>
                    <!-- 暂停：仅非持续任务（持续父行会被下一 tick 刷回 running，后端 409）。
                         账本轮（round_of）属持续父行，一并排除。
                         **点击即发、无确认框**：按钮自身表达状态（受理后转 spinner「暂停已受理」，见 pauseTask）。 -->
                    <button v-if="t.status === 'running' && !isCont(t) && !t.round_of" class="icon-btn op-pause"
                            :class="{ 'is-pausing': isPausing(t) }"
                            :title="isPausing(t) ? '暂停已受理：引擎在页面边界收手，已抓部分照常保留' : '暂停任务（本轮优雅收手，已抓部分保留；可在本行「继续」再抓一次）'"
                            :aria-label="isPausing(t) ? '暂停已受理' : '暂停任务'"
                            :disabled="busyStop.has(t.id) || isPausing(t)" @click="pauseTask(t)">
                      <span v-if="busyStop.has(t.id) || isPausing(t)" class="spinner"></span><span v-else v-html="app.icons.pause"></span>
                    </button>
                    <!-- 继续：轻量语义 = 对该源重新发起一次采集（等价「立即抓取」），非游标续跑。
                         如实说明（是否真能跳过已抓 URL + 追加策略警告）挂在 title 上、**不弹确认框**。 -->
                    <button v-if="t.status === 'paused'" class="icon-btn op-resume"
                            :title="store.resumeTip(t)"
                            aria-label="继续抓取" :disabled="busyRetry.has(t.id)" @click="resumeTask(t)">
                      <span v-if="busyRetry.has(t.id)" class="spinner"></span><span v-else v-html="app.icons.play"></span>
                    </button>
                    <button v-if="needsDelivery(t) && store.canEdit" class="icon-btn op-deliver" title="推送落库 / 导出（未落库任务投放）" aria-label="推送落库" @click="deliverTask = t">
                      <span v-html="app.icons.database" style="opacity:.85"></span>
                    </button>
                    <button v-if="canExportRun(t)" class="icon-btn op-export" title="导出结果 CSV" aria-label="导出结果 CSV" :disabled="busyCsv.has(t.id)" @click="downloadCsv(t)">
                      <span v-if="busyCsv.has(t.id)" class="spinner"></span><span v-else v-html="app.icons.download"></span>
                    </button>
                    <button v-if="t.status === 'error' || t.status === 'empty'"
                            class="icon-btn op-retry" title="重新抓取该源" aria-label="重新抓取该源" :disabled="busyRetry.has(t.id)" @click="retry(t)">
                      <span v-if="busyRetry.has(t.id)" class="spinner"></span><span v-else v-html="app.icons.refresh"></span>
                    </button>
                    <button v-if="store.canEdit && t.status !== 'running' && !contInUse(t)"
                            class="icon-btn op-del" :class="{ 'arm-on': armed === delKey(t) }"
                            :title="armed === delKey(t) ? '再次点击确认删除' : '删除该任务记录（连同其留存快照/导出文件；已落库的业务表数据保留）'"
                            aria-label="删除该任务记录" :disabled="busyDel.has(t.id)" @click="deleteRow(t)">
                      <span v-if="busyDel.has(t.id)" class="spinner"></span>
                      <span v-else-if="armed === delKey(t)" class="arm-txt">确认删除</span>
                      <span v-else v-html="app.icons.trash"></span>
                    </button>
                  </span>
                </td>
              </tr>
              <!-- E5 列表骨架屏：首屏加载中先占位，避免空态/内容闪烁 -->
              <tr v-if="refreshing && !store.tasks.length" class="skel-row">
                <td :colspan="store.canEdit ? 11 : 10">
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
                <td :colspan="store.canEdit ? 11 : 10" class="empty-state empty-cell">
                  <div class="icon" v-html="app.icons.history"></div>
                  <h3>{{ noDataTitle }}</h3>
                  <p v-if="isFiltered">试试调整上方筛选，或清除过滤查看全部任务。<button class="btn btn-ghost btn-sm" style="margin-left:8px" @click="clearAll">清除筛选</button></p>
                  <p v-else>在「采集源管理」或「驾驶舱」中对已启用采集源触发「立即抓取」后，运行记录会持久化到这里。</p>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-if="store.tasksTotal > pageSize" class="pagination task-pager">
          <span class="tp-total">共 {{ store.tasksTotal }} 条</span>
          <button class="tp-btn" :disabled="page <= 1" @click="gotoPage(page - 1)">◀ 上一页</button>
          <span class="tp-pill">第 {{ page }} 页</span>
          <span class="tp-gap">/ 共 {{ totalPages }} 页</span>
          <button class="tp-btn" :disabled="page >= totalPages" @click="gotoPage(page + 1)">下一页 ▶</button>
          <span class="tp-goto">跳至</span>
          <input v-model.number="jumpPage" class="tp-input" @keyup.enter="goJump"
                 @keyup.esc="jumpPage = null" :placeholder="String(page)" :aria-label="'跳到指定页'">
          <span class="tp-gap">页</span>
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
          <div class="kv"><span class="kv-k">触发方式</span><span class="kv-v">{{ drawer.trigger === 'schedule' ? (isCont(drawer) ? '定时调度 · 持续任务' : '定时调度') : '手动触发' }}</span></div>
          <div v-if="isCont(drawer)" class="kv"><span class="kv-k">已并轮次</span><span class="kv-v">已合并 <b>{{ drawer.rounds || 0 }}</b> 轮，本行只显示最近一轮终局 + 多轮累计</span></div>
          <div class="kv">
            <span class="kv-k">状态</span>
            <span class="kv-v">
              <span class="task-status" :class="'ts-' + drawer.status">
                <span v-if="drawer.status==='running'" class="spinner"></span>
                {{ statusText(drawer.status) }}
              </span>
              <span v-if="isCont(drawer) && drawer.finished_at" class="muted" style="margin-left:6px">最近一轮 {{ fmt(drawer.started_at) }} → {{ fmt(drawer.finished_at) }}</span>
            </span>
          </div>
          <div class="kv"><span class="kv-k">开始时间</span><span class="kv-v">{{ fmt(drawer.started_at) }}</span></div>
          <div class="kv"><span class="kv-k">结束时间</span><span class="kv-v">{{ fmt(drawer.finished_at) }}</span></div>
          <div class="kv"><span class="kv-k">耗时</span><span class="kv-v">{{ duration(drawer) }}</span></div>

          <div class="drawer-sec">抓取统计</div>
          <div class="kv"><span class="kv-k">{{ isCont(drawer) ? '抓取 · 累计' : '抓取' }}</span>
            <span class="kv-v mono-num">{{ drawer.fetched }}
              <span v-if="rl(drawer).fetched" class="cont-live">+{{ rl(drawer).fetched }} 本轮实时</span>
            </span>
          </div>
          <div class="kv"><span class="kv-k">{{ isCont(drawer) ? '产出 · 累计' : '产出' }}</span>
            <span class="kv-v mono-num">{{ drawer.produced }}
              <span v-if="rl(drawer).produced" class="cont-live">+{{ rl(drawer).produced }} 本轮实时</span>
            </span>
          </div>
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

          <!-- v0.96：失败时给一条去看告警历史的路。**改成模块内跳转**（`goAlerts('history')`）——
               原先它是一条 `target="_blank"` 的整页导航到另一个 SPA，新开标签是**被迫**的
               （整页跳转会把当前页冲掉）。并进本模块后不再新开标签。
               ⚠️ **知情接受**：ROUTE 一变 `App.vue` 就用 v-if 卸载本视图，**抽屉状态会没**
               （浏览器后退回来是一个没有抽屉的任务列表）。要两者兼得只能把抽屉状态提到全局，
               那是另一件事，本次不做 —— 别为此把 target="_blank" 加回来。
               float 而非 flex：.drawer-sec 是块级、只有 border-bottom 与文字样式，float:right 直接生效。 -->
          <div v-if="drawer.error" class="drawer-sec">错误摘要 <a href="javascript:void(0)" @click="goAlerts('history')" style="float:right;font-weight:500">查看告警历史 →</a></div>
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
            <button v-if="drawer.status === 'running' && !isCont(drawer) && !drawer.round_of" class="btn btn-ghost btn-sm"
                    :class="{ 'is-pausing': isPausing(drawer) }"
                    :title="isPausing(drawer) ? '暂停已受理：引擎在页面边界收手，已抓部分照常保留' : '暂停任务（本轮优雅收手，已抓部分保留；可点「继续抓取」再抓一次）'"
                    :disabled="busyStop.has(drawer.id) || isPausing(drawer)" @click="pauseTask(drawer)">
              <span v-if="busyStop.has(drawer.id) || isPausing(drawer)" class="spinner"></span>
              <span v-else v-html="app.icons.pause"></span> {{ isPausing(drawer) ? '暂停已受理' : '暂停' }}
            </button>
            <button v-if="drawer.status === 'paused'" class="btn btn-primary btn-sm" :title="store.resumeTip(drawer)"
                    :disabled="busyRetry.has(drawer.id)" @click="resumeTask(drawer)">
              <span v-if="busyRetry.has(drawer.id)" class="spinner"></span><span v-else v-html="app.icons.play"></span> 继续抓取
            </button>
            <button v-if="drawer.status === 'running'" class="btn btn-danger btn-sm"
                    :class="{ 'is-stopping': isStopping(drawer) }"
                    :title="isStopping(drawer) ? '终止已受理：引擎在页面边界收手' : '终止任务（本轮立即收手，已抓部分照常保留；终止不可逆）'"
                    :disabled="busyStop.has(drawer.id) || isStopping(drawer)" @click="stopTask(drawer)">
              <span v-if="busyStop.has(drawer.id) || isStopping(drawer)" class="spinner"></span><span v-else v-html="app.icons.stop"></span> {{ isStopping(drawer) ? '终止已受理' : '终止任务' }}
            </button>
            <template v-else>
              <button v-if="needsDelivery(drawer) && store.canEdit" class="btn btn-primary btn-sm" @click="deliverTask = drawer">
                <span v-html="app.icons.database" style="opacity:.9"></span> 推送落库
              </button>
              <button v-if="canExportRun(drawer)" class="btn btn-ghost btn-sm" :disabled="busyCsv.has(drawer.id)" @click="downloadCsv(drawer)">
                <span v-if="busyCsv.has(drawer.id)" class="spinner"></span><span v-else v-html="app.icons.download"></span> 导出 CSV
              </button>
            </template>
            <button v-if="drawer.status === 'error' || drawer.status === 'empty'"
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
import { computed, ref, reactive, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, canExportRun, needsDelivery } from '../stores/sources.js'
import { useConfirmStore } from '../stores/confirm.js'
import { useArmConfirm } from '../utils/arm.js'
import { saveBlob } from '../utils/download.js'
import TaskDeliverModal from '../components/TaskDeliverModal.vue'
import { go, goAlerts } from '../router.js'

const app = useAppStore()
const store = useSourceStore()
const confirm = useConfirmStore()
/* 真·单行持续任务辅助（见 stores/sources.js）：父行 continuous=1（本表 lines 视图单行展示），
   账本轮出现于 view=runs 的 occurrences 消费面（不在此表）。 */
const isCont = store.isContinuousTask
const rl = store.roundLive
/* 两击删除（与采集源批量同款）：首击武装红钮「确认删除」，二击才真删；无弹窗/toast */
const { armed, press, disarm } = useArmConfirm()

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
/* 工具栏汇总数字格式化：千分位分组；空/非数 → 占位符 */
function fmtInt(n) {
  if (n === null || n === undefined || n === '') return '–'
  const v = Number(n)
  return Number.isFinite(v) ? v.toLocaleString('en-US') : '–'
}

/* ── 服务端分页：当前页=store.tasks，总数=store.tasksTotal ──
   v2.6b 定稿：固定每页 10 行。屏矮时 10 行放不下 → 行区内部出竖向滚动（.table-wrap）；
   屏高时 10 行不占满 → 由 .tv-fill 让 10 行行高均摊填满整段可用高（纯 CSS height:100%，
   表头不受拉伸）。不再按屏高改每页行数。 */
const page = ref(1)
const pageSize = 10
const totalPages = computed(() => Math.max(1, Math.ceil(store.tasksTotal / pageSize)))
async function reload(silent = false) {
  await store.loadTasks({
    page: page.value, pageSize,
    sourceId: srcFilter.value, status: stFilter.value, time: timeFilter.value,
    silent,
  })
}
watch([srcFilter, stFilter, timeFilter], () => { page.value = 1; sel.value = []; reload() })
async function gotoPage(p) {
  if (p < 1 || p > totalPages.value || p === page.value) return
  page.value = p
  sel.value = []  // 批选只作用于当前页（服务端分页），翻页即清，避免带跨页残留 id
  await reload()
}

/* ── 不足整页（<10 行）时行高放大填满可用视口（v2.6e）：固定每页 10 行是上限，
   行少了就该把空间分给每行，而不是 6 条数据只占屏幕 2/5。──
   满页（=pageSize）仍走 .tv-fill 均摊不碰；此处只在 <10 行时给每行算一个内联高：
   实时量取表头（wrapTop）→ 目标 = 表底到视口底留 ~14px 呼吸，除 N 行均摊，
   钳制 [56,150]px。多页末页给下方换页栏多留位。
   async 后置（热力面板晚挂载会下推表格）用 ResizeObserver 观测 .card 重算。 */
const twrap = ref(null)
const rowH = ref(null)
let rowRo = null
let rowRaf = 0
async function refreshRowHeights() {
  const n = store.tasks.length
  if (!n || n >= pageSize) { rowH.value = null; return }
  await nextTick()
  const wrap = twrap.value
  if (!wrap) return
  const vh = window.innerHeight || document.documentElement.clientHeight
  const top = Math.round(wrap.getBoundingClientRect().top)
  const th = wrap.querySelector('thead')
  const theadH = th ? th.offsetHeight : 32
  /* 表下留位 = 换页栏实高 + 13px 呼吸（= 满页页 .tv-fill 落点的距屏底距离）。
     曾硬编码 88 —— 比换页栏实高（~41）多出 33px，末页因此比满页页多空 33px，
     换页栏看着「没贴屏底」。实测换页栏，单页（无换页栏）自然退化成纯 13px 呼吸。 */
  const pagEl = wrap.closest('.card') && wrap.closest('.card').querySelector('.task-pager')
  const pagH = pagEl ? Math.round(pagEl.getBoundingClientRect().height) : 0
  const avail = vh - top - (pagH + 13) - theadH
  if (avail <= 0) { rowH.value = null; return }
  /* 下限不再是硬编码 56 —— 那是「行高得够体面」的美学门槛，但它会把「本来就放不下」的页
     顶出卡外：9 行 @1440 时 avail/9 = 49 < 56 → 被抬到 56 → 表格比行区高 19px，
     直接溢出卡底（.table-wrap 那时是 flex:none/overflow:visible）。现在按真实可用高走，
     只保留 36px 这个「再矮就别拉了」的兜底 —— 低于它就交回自然行高，由行区自己滚动。 */
  const want = Math.floor(avail / n)
  rowH.value = want < 36 ? null : Math.min(150, want)
}
function rowStyle() { return rowH.value ? { height: rowH.value + 'px' } : null }
function scheduleRowResize() {  // rAF 去抖：热力面板/换页栏等异步布局变化后自纠
  if (rowRaf) return
  rowRaf = requestAnimationFrame(() => { rowRaf = 0; refreshRowHeights() })
}
watch(() => store.tasks, () => { scheduleRowResize(); refreshRowHeights() })
onMounted(() => {
  refreshRowHeights()
  window.addEventListener('resize', scheduleRowResize)
  const cardEl = twrap.value && twrap.value.closest('.card')
  if (cardEl && typeof ResizeObserver !== 'undefined') {
    rowRo = new ResizeObserver(scheduleRowResize)
    rowRo.observe(cardEl)
  }
})
onUnmounted(() => {
  if (rowRaf) cancelAnimationFrame(rowRaf)
  if (rowRo) { rowRo.disconnect(); rowRo = null }
  window.removeEventListener('resize', scheduleRowResize)
})

/* ── 多选批处理：行勾选（sel=当前页任务 id）→ 批重试 / 批删除（editor+，按钮已随 canEdit 出现）──
   批重试 = 失败 / 空产出任务按 source_id 去重后逐源重新触发（每源新建一条记录，口径同单行重试）；
   批删除 = POST /tasks/batch-delete 删 crawl_runs 台账行 + 级联删该任务的留存快照与导出产物文件
   （运行中/在用持续父行跳过；已落库业务表数据不动，抓取原始 HTML 无法按 run 归属亦不动）。 */
const sel = ref([])
const headSel = ref(null)  // 表头全选框（供 indeterminate 半选态）
const selTasks = computed(() => store.tasks.filter(t => sel.value.includes(t.id)))
const selRunning = computed(() => selTasks.value.filter(t => t.status === 'running'))
const selCont = computed(() => selTasks.value.filter(isCont))
const allPageSelected = computed(() => !!store.tasks.length && store.tasks.every(t => sel.value.includes(t.id)))
const retryableSel = computed(() =>
  selTasks.value.filter(t => t.status === 'error' || t.status === 'empty'))
const retryableSrcCount = computed(() => new Set(retryableSel.value.map(t => t.source_id)).size)
const busyBatchRetry = ref(false)
const busyBatchDel = ref(false)

function togglePageSel() {
  const s = new Set(sel.value)
  for (const t of store.tasks) allPageSelected.value ? s.delete(t.id) : s.add(t.id)
  sel.value = [...s]
}
/* 表头复选框半选态：整页选了部分 → indeterminate（native 属性无 v-bind，用 ref + watch 设） */
watch([sel, () => store.tasks], () => {
  if (!headSel.value) return
  const on = store.tasks.filter(t => sel.value.includes(t.id)).length
  headSel.value.indeterminate = on > 0 && on < store.tasks.length
}, { deep: true })
/* 两击删除安全兜底：勾选集合一变化即撤防（翻页 / 改筛 / 取消选择 / 行勾选增删都经此清武装态），
   避免「已武装 → 改选 → 仍显示确认删除」的错删窗口 */
watch(sel, () => { if (armed.value) disarm() }, { deep: true })

function clearBatchSel() { sel.value = [] }  // 取消选择 → 经上方 watch 自动撤防

async function batchRetry() {
  const targets = retryableSel.value
  if (!targets.length) return  // 无可重试行（仅失败/未采集到可重试）→ 静默，选中行原样留着即是结果
  const bySrc = new Map()
  for (const t of targets) if (!bySrc.has(t.source_id)) bySrc.set(t.source_id, t.source_name || t.source_id)
  const names = [...bySrc.values()]
  if (!(await confirm.ask({
    title: `重新抓取 ${bySrc.size} 个采集源`,
    message: `将重新触发抓取（每个源新建一条任务记录）：\n${names.join('、')}`,
    confirmText: '重新抓取',
  }))) return
  busyBatchRetry.value = true
  const fails = []
  for (const sid of bySrc.keys()) {
    try { await store.runSourceMuted(sid) }
    catch (e) { fails.push((bySrc.get(sid) || sid) + (e.message ? '：' + e.message : '')) }
  }
  busyBatchRetry.value = false
  sel.value = []
  await reload()
  schedule()   // 同上：批量起的 run 立刻提速心跳
  /* 全成功静默（行刷新=已触发）；部分失败才 warning（含失败源与原因） */
  if (fails.length) app.t(`已触发 ${bySrc.size - fails.length} 个源重新抓取，${fails.length} 个失败：${fails[0]}${fails.length > 1 ? ` 等${fails.length}个` : ''}`, 'warning')
}

async function batchDelete() {
  const del = selTasks.value.filter(t => t.status !== 'running')
  if (!del.length) { disarm(); return }  // 无可删行 → 静默（选中行原样留着即是结果）
  if (!press('batch')) return  // 两击删除：首击武装「确认删除」，二击才真删（无弹窗/toast）
  busyBatchDel.value = true
  try {
    await store.deleteTasks(del.map(t => t.id))
    sel.value = []
    await reload()
    /* 全静默（2026-09-10 用户定：不需要 toast 提醒）—— 行消失=已删、行还在=没删掉。
       含级联删掉的留存快照、以及「跳过运行中 / 在用持续任务」两种情况，都不再弹提示。 */
  } catch (e) {
    disarm()
    app.t(e.message || '删除失败', 'error')
  } finally { busyBatchDel.value = false }
}

/* ── 换页栏「跳至」输入（智能提取同款）：回车跳页，越界自动钳制 ── */
const jumpPage = ref(null)
function goJump() {
  const p = Math.max(1, Math.min(totalPages.value, Math.round(Number(jumpPage.value) || 1)))
  jumpPage.value = null
  if (p === page.value) return
  gotoPage(p)
}

function clearSrc() { srcFilter.value = ''; store.runsFilter = '' }
function clearAll() { srcFilter.value = ''; stFilter.value = ''; timeFilter.value = ''; store.runsFilter = '' }
function clearDay() { timeFilter.value = '' }
/* 热力图下钻：行=仅按源过滤（清掉日期，回到该源全量）；格子=按「源 × 日」过滤（time=YYYY-MM-DD，服务端按自然日窗口过滤） */
function hmDrillSrc(id) { srcFilter.value = id; store.runsFilter = id; timeFilter.value = '' }
function hmDrillCell(id, day) { srcFilter.value = id; store.runsFilter = id; timeFilter.value = day }

/* ── 状态文案：running/error/cancelled/paused/partial/empty 归一 ──
   除 running/success 外**每个值都必须显式列出**：默认分支是「完成」，漏一个就会把
   未采集到/部分采集/已暂停静默谎报成跑完了。
   错误列文案不硬编码「已暂停，可继续」——errText 走 t.error 透出后端原文，避免三处漂移。 */
function statusText(st) {
  return st === 'running' ? '运行中' : st === 'error' ? '失败'
    : st === 'cancelled' ? '已终止' : st === 'paused' ? '已暂停'
      : st === 'partial' ? '部分采集' : st === 'empty' ? '未采集到' : '完成'
}

/* 持续任务徽标悬停：累计口径一句话说明（本行单行=整条持续任务，fetched/produced=多轮累计） */
function contTip(t) {
  const live = rl(t)
  const parts = ['单行持续任务：定时轮次并到本行，不逐轮新起任务']
  parts.push('已并 ' + (t.rounds || 0) + ' 轮')
  if (t.finished_at) parts.push('最近一轮 ' + fmt(t.finished_at))
  if (live && live.fetched) parts.push('本轮运行中：已抓 ' + live.fetched + ' 页 / ' + live.produced + ' 条')
  return parts.join('，')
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

/* ── 错误信息：产出 0 也绝不空白（增量全已见空轮 ≠ 抓取失效） ──
   partial/empty 走各自诚实文案（partial 有产出，靠 produced==0 那条兜不住）；
   顺序：all_seen 优先级仍最高（增量空轮是「正常无事发生」不是「抓不到」）。 */
function errText(t) {
  if (t.status === 'running') return '—'
  if (t.status === 'cancelled') return '已手动终止'
  if (t.error) return t.error
  if (qualityFlags(t).all_seen) return '本轮无新增（增量全已见）'
  if (t.status === 'partial') return '部分页面未提取到内容（已抓部分已保留）'
  if (t.status === 'empty') return '本轮未提取到任何数据'
  if (t.produced === 0) return '未提取到有效数据'
  return '—'
}

/* 抽屉结果行文案：error 优先，其次增量空轮 / 部分采集 / 未采集到 / 产出 0 / 正常 */
function resultText(t) {
  if (t.error) return t.error
  if (qualityFlags(t).all_seen) return '本轮无新增（增量全已见）'
  if (t.status === 'partial') return '部分采集（部分页面未提取到内容）'
  if (t.status === 'empty') return '未采集到（本轮未提取到任何数据）'
  if (t.produced === 0) return '未提取到有效数据'
  return '正常完成'
}

/* A5 防双击：重试 / 终止 / 导出按任务行独立 in-flight guard（行按钮与抽屉共用，抽屉对象带 id） */
const busyRetry = reactive(new Set())
const busyStop = reactive(new Set())
const busyCsv = reactive(new Set())
const busyDel = reactive(new Set())

/* ── 重试：失败 / 产出 0 的任务重新触发一次抓取（二次确认） ──
   持续父行点重试 = 对该源起一条 manual 独立新行（不并入持续父行），文案已注明。 */
async function retry(t) {
  const name = t.source_name || t.source_id
  const contNote = isCont(t) ? '\n持续任务点重试 = 新建一条手动任务记录，不改动持续父行；恢复定时请到「采集源管理」改调度。' : ''
  if (!(await confirm.ask({
    title: '重新抓取', confirmText: '重新抓取',
    message: `重新触发一次抓取？\n采集源：${name}\n（会为该源新建一条任务记录）${contNote}`,
  }))) return
  drawer.value = null
  busyRetry.add(t.id)
  try {
    await store.runSource(t.source_id)
    await reload()
    schedule()   // 同上：新 run 立刻提速心跳
  }
  finally { busyRetry.delete(t.id) }
}

/* ── 删除单条任务记录：editor+；两击删除（与批删除/采集源批量同款，走 useArmConfirm）——
   首击钮变红实底「确认删除」、4s 无二击自动撤防，二击才真删，不弹窗/toast。
   删的是 crawl_runs 台账行（POST /tasks/batch-delete 单 id）：运行中跳过、在用的持续父行跳过
   （contInUse 判定 = 源仍 approved+enabled，与服务端 _source_still_active 同语义，故在用持续行不出现删除钮）；
   源已停用/删除的持续父行可删，并级联清理其轮次账本。**同时级联删该任务的留存快照（crawl_versions）
   与导出产物文件** —— 连带后果：源档案「版本」少掉这些版本、NL2SQL as-of 时间回溯点随之消失
   （用户已确认"删任务要同步删快照"）。已落库业务表数据不动。 ── */
function delKey(t) { return 'del' + t.id }  // 武装键 = del{id}，与批删除 'batch' 互斥（任一时刻只亮一个）
function contInUse(t) {
  if (!isCont(t)) return false
  const s = store.sources.find(x => x.id === t.source_id)
  return !!(s && s.status === 'approved' && s.enabled)
}
async function deleteRow(t) {
  if (!press(delKey(t))) return  // 首击武装「确认删除」，二击返回 true 才继续
  busyDel.add(t.id)
  try {
    await store.deleteTasks([t.id])
    await reload()
    /* 全静默（2026-09-10 用户定：不需要 toast 提醒）—— 行消失=已删、行还在=没删掉。
       含级联删掉的留存快照、以及「运行中 / 在用持续任务被跳过」两种情况，都不再弹提示。 */
  } catch (e) { app.t(e.message || '删除失败', 'error') }
  finally { busyDel.delete(t.id) }
}

/* ── 详情抽屉：列表行不携带 failed_urls，打开时拉详情补全 ── */
async function openDrawer(t) {
  drawer.value = t
  try {
    const d = await store.loadRun(t.id)
    if (d && d.id) drawer.value = d
  } catch (e) { /* 列表数据够用，静默降级 */ }
}

/* ── 手动终止：运行中任务置位取消信号，已抓取部分保留。
   **不弹确认框**（用户 2026-09-10：与暂停/继续同款 —— 「不需要弹窗提示，直接通过按钮的变化来看就行」）；
   不可逆的说明从原弹窗移进按钮 title。后端 stop 也只在页边界生效，故与暂停同一套「受理 → 转 spinner →
   心跳把行刷成 cancelled 后自动复位」的表达，不乐观改行。 ── */
async function stopTask(t) {
  if (isStopping(t) || busyStop.has(t.id)) return
  busyStop.add(t.id)
  try {
    await store.stopTask(t.id)
    stopping.add(t.id)          // 受理成功 → 「终止已受理」，直到心跳把行刷成 cancelled
    if (drawer.value && drawer.value.id === t.id) drawer.value = null
    await reload()
  } catch (e) {
    app.t(e.message || '终止失败', 'error')
  }
  finally { busyStop.delete(t.id) }
}

/* 已受理暂停、尚未收手的 run_id：**不弹确认框**（用户 2026-09-10：「不需要弹窗提示，直接通过
   按钮的变化来看就行」，与「采集源管理」卡片 ⏸ 同款决定）。后端返回 "pausing" 只是已受理 ——
   引擎在页边界才收手，此刻行仍是 running，乐观改行会说谎 → 按钮自身转 spinner「暂停已受理」，
   由下面心跳把行刷成 paused 后自动失效。 */
const pausing = reactive(new Set())
function isPausing(t) { return pausing.has(t.id) }
/* 已受理终止、尚未收手的 run_id：与暂停同一套表达（无确认框、受理后转 spinner） */
const stopping = reactive(new Set())
function isStopping(t) { return stopping.has(t.id) }
watch(() => store.tasks, () => {
  if (!pausing.size && !stopping.size) return
  for (const id of [...pausing, ...stopping]) {
    const r = store.tasks.find(x => x.id === id)
    if (!r || r.status !== 'running') { pausing.delete(id); stopping.delete(id) }  // 收手完成 → 清账，防长会话堆积
  }
})

/* ── 任务暂停：与「终止」共用同一套协作式收手机制（页边界收手 + 已抓部分落库），
   只差终局状态 = paused，行上多一个「继续」。持续任务不支持（后端 409，按钮已按 isCont 隐藏）。
   不做乐观翻转：后端返回 "pausing"（引擎页边界才收手），由心跳把行刷成 paused。 ── */
async function pauseTask(t) {
  if (isPausing(t) || busyStop.has(t.id)) return
  busyStop.add(t.id)
  try {
    await store.pauseTask(t.id)
    pausing.add(t.id)   // 受理成功 → 「暂停已受理」，直到行落 paused
    await reload()
  } catch (e) {
    app.t(e.message || '暂停失败', 'error')
  }
  finally { busyStop.delete(t.id) }
}

/* ── 任务继续：轻量语义 = 对该源重新发起一次采集（等价「立即抓取」），**不是**游标续跑。
   只有开了「增量」的列表/站点地图源会靠 crawl_seen 跳过已抓 URL，其余源从头重抓 ——
   如实说明用 `store.resumeTip(t)` 挂按钮 title（**三处入口共用同一份文案**，见 stores/sources.js），
   不弹确认框。
   源已删/停用 → store.runSource 会 400/404 并透出后端原文，此处不预先拦截。 ── */
async function resumeTask(t) {
  busyRetry.add(t.id)
  try {
    await store.runSource(t.source_id)
    await reload()
    schedule()   // 新起的 run 立即接管心跳节奏（否则要等空闲档 15s 才提速）
  } catch (e) {
    app.t(e.message || '继续失败', 'error')
  }
  finally { busyRetry.delete(t.id) }
}

/* ── 导出任务结果：fetch → blob → 触发浏览器下载（Bearer 鉴权，不能裸 <a href>）。
      正文超长时后端改出 zip，文件名以服务端 Content-Disposition 为准（saveBlob 定名）。 ── */
async function downloadCsv(t) {
  busyCsv.add(t.id)
  try {
    const r = await app.api('/api/v1/crawl/tasks/' + t.id + '/export', { _silent: true })
    await saveBlob(r, 'task_' + t.id + '_' + (t.target_table || 'results') + '.csv')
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

/* 任务表自适应心跳（与 SourcesView.tickCards 同款，那边的长注释解释了来龙去脉）：
   旧实现是「onMounted 时若已有 running 才 setInterval」，于是**空闲挂页时之后才启动的 run
   永远等不到轮询** —— 本页点「继续 / 重试」、调度器到点触发、另一端发起，进度都冻在进入那一刻，
   用户看到「运行中」却不动、必须手动刷新。改自续心跳：有 running → 2s（与采集源卡片同节奏，
   运行进度才看得出在爬）；空闲 → 15s 慢速兜底，保证别处跑完的轮次回显无需手点刷新。
   用刚拉回的状态决定下一跳间隔：某跳正好收尾 → 下一跳自动降速。
   轮询走 silent（失败不弹 toast，否则抖动时按心跳频率刷屏）；路由 v-if 挂载 → onUnmounted 停表。 */
let timer = null
let disposed = false
const IDLE_TICK = 15000
const LIVE_TICK = 2000
function hasRunning() { return store.tasks.some(r => r.status === 'running') }
/* 幂等：先清掉未到点的定时器再排新的 —— 于是「起 run 后立刻 schedule()」
   只会重置节奏、不会叠出第二条心跳链（任意时刻至多 1 个 pending timer）。 */
function schedule() {
  if (disposed) return
  if (timer) clearTimeout(timer)
  timer = setTimeout(tick, hasRunning() ? LIVE_TICK : IDLE_TICK)
}
async function tick() {
  try { await reload(true) } catch { /* 单跳失败不打断心跳，下一跳自会重试 */ }
  schedule()
}
function stopPoll() { disposed = true; if (timer) { clearTimeout(timer); timer = null } }

onMounted(async () => {
  await loadAll()
  schedule()
})
onUnmounted(stopPoll)

function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }
/* 任务表紧凑时间：MM-DD HH:MM:SS（只去年份，列宽仍省 ~25%；完整时间放 title）。
   秒是排查必需：同一分钟内连发两轮、或"开始与结束同分钟"时，少了秒就分不出先后与耗时。 */
function fmtC(s) {
  const full = fmt(s)
  return full !== '—' && full.length >= 19 ? full.slice(5, 19) : full
}
/* 待重试徽标只显示 HH:MM（如 15:20），日期在 title 里 */
function retryAtTime(s) {
  const m = String(s || '').slice(11, 16)
  return m || ''
}

/* ═══ 采集抓取热力图（任务历史月历导览，2026-09-04 从采集源管理迁来）
   列=当月 1~末日、行=采集源 Top5（本月抓取量降序）；色深=当日抓取页面数相对当月单日最大值的归一化渐变。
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
  [...store.sources].sort((a, b) => (hmMonthVol.value.get(b.id) || 0) - (hmMonthVol.value.get(a.id) || 0)).slice(0, 5))
function hmRowTip(s) {
  const v = hmMonthVol.value.get(s.id) || 0
  return `${s.name} · 本月抓取 ${v} 页${v ? '（点击按此源过滤下方记录）' : '（本月无执行）'}`
}
/* 单日抓取量 → 颜色深浅：**对数**归一 α = 0.16 + 0.84·ln(1+v)/ln(1+当月单日峰值)。
   旧 √(v/峰值) 被月内单日大值（如 146 页）压扁小值——1~30 页全挤到 α≈0.23~0.49 的相近浅色，
   热力图看起来「都一个色」；对数把 1/3/9/27/81 拉开成视觉等差，1 vs 4 vs 22 页一眼可分。
   未执行留空位；执行了但抓到 0 页=最浅底+细描边（区别于「无活动」的空位）。 */
const hmVolMax = computed(() => {
  let mx = 0
  for (const s of hmRows.value) for (const d of hmDays.value) {
    // 必须传 d.key（YYYY-MM-DD 字符串）——hmDays 元素是 { key, dom, wd, isToday } 对象，
    // runsOn 用日期串比对，传整个对象恒不命中 → mx=0 → 分母兜底 1 → 全格子 α=1 实心（历史 bug）
    const v = runsOn(s, d.key).reduce((a, r) => a + (Number(r.fetched) || 0), 0)
    if (v > mx) mx = v
  }
  return mx
})
function hmAlpha(v, mx) {
  return 0.16 + 0.84 * Math.min(1, Math.log(1 + v) / Math.log(1 + (mx > 0 ? mx : 1)))
}
/* 取主题 accent 的 RGB 三元组（运行时读一次 --c-accent，hex/rgb 均可；读不到兜底 #4f6ef7）。
   用纯 rgba 而非 color-mix：部分 WebView / 旧内核不支持 color-mix 会把格子 background 整体丢弃
   → 深浅声明全失效，热力图就整片同色。rgba 全浏览器生效，深浅才真出得来。 */
let _accRgb = null
function accentRgb() {
  if (_accRgb) return _accRgb
  let v = ''
  try { v = getComputedStyle(document.documentElement).getPropertyValue('--c-accent').trim() } catch (e) { /* noop */ }
  const hex = v.match(/#([0-9a-fA-F]{6})/)
  if (hex) { const n = parseInt(hex[1], 16); _accRgb = [n >> 16 & 255, n >> 8 & 255, n & 255] }
  else { const rgb = v.match(/\d{1,3}/g); if (v.startsWith('rgb') && rgb && rgb.length >= 3) _accRgb = [+rgb[0], +rgb[1], +rgb[2]] }
  if (!_accRgb) _accRgb = [79, 110, 247]  // #4f6ef7（现行 accent，读不到时兜底）
  return _accRgb
}
/* 单元格取色：v 页/日 → accent rgba 深浅（v≤0 走调用方专用 12% 底，不落这） */
function hmColorFor(v) {
  const mx = hmVolMax.value || 1
  const [r, g, b] = accentRgb()
  return `rgba(${r}, ${g}, ${b}, ${hmAlpha(v, mx).toFixed(3)})`
}
/* 图例已删（2026-09-06），hmColorFor 仍供单元格取色用 */

function hmHasRunOn(s, day) { return !!runsOn(s, day).length }
function hmCellStyle(s, day) {
  const runs = runsOn(s, day)
  if (!runs.length) return null
  const v = runs.reduce((a, r) => a + (Number(r.fetched) || 0), 0)
  if (v <= 0) {
    const [r, g, b] = accentRgb()
    return {
      background: `rgba(${r}, ${g}, ${b}, 0.12)`,
      boxShadow: `inset 0 0 0 1px rgba(${r}, ${g}, ${b}, 0.38)`,
    }
  }
  return { background: hmColorFor(v) }
}
function hmCellTip(s, day) {
  const runs = runsOn(s, day)
  if (!runs.length) return `${s.name} · ${day}：未执行`
  const v = runs.reduce((a, r) => a + (Number(r.fetched) || 0), 0)
  const ok = runs.filter(r => r.status === 'success').length
  const par = runs.filter(r => r.status === 'partial').length
  const emp = runs.filter(r => r.status === 'empty').length
  const err = runs.filter(r => r.status === 'error').length
  const can = runs.filter(r => r.status === 'cancelled').length
  const pau = runs.filter(r => r.status === 'paused').length
  // 部分采集/未采集到/暂停「有则显」：不占常用提示长度（各桶互斥，求和恒 == runs.length，不会对不上）
  const parTxt = par ? ` / 部分 ${par}` : ''
  const empTxt = emp ? ` / 空采 ${emp}` : ''
  const pauTxt = pau ? ` / 暂停 ${pau}` : ''
  return `${s.name} · ${day}：抓取 ${v} 页 · ${runs.length} 次运行（成功 ${ok}${parTxt}${empTxt} / 失败 ${err} / 终止 ${can}${pauTxt}）——点击按「源×日」过滤`
}
</script>
