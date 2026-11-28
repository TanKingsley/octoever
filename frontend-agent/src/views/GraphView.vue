<template>
  <div class="eg-view">
    <h2 class="page-title">研判图谱</h2>
    <!-- 🆕 2026-11-26（客户侧可用性批）：这段原来 133 字、满是内部口径（「过闸」
         「可核实不承诺可复现」），客户第一眼读不到「这屏能干什么」。压成两句：
         第一句说是什么，第二句说怎么点。细节（闸门记录 = 权限/成本/列权限三道）
         留给点开那一步时屏上自己呈现的内容。 -->
    <p class="page-intro">
      模型<strong>逐步写 SQL</strong>、程序逐步校验，结果按它声明的映射画成关系图。
      <span class="eg-dim">左边是结果图谱，右边是执行过程：点一步看它的 SQL 与校验记录，点图上的点反查它是哪一步查出来的。</span>
    </p>

    <!-- 提问与预算。⛔ 不把 depth/steps 写成「必填」：留空走平台配置的默认值，
         被服务端夹过时 query_started 会回 clamped，界面如实写出来（⛔ 静默改用户的数）。 -->
    <div class="eg-bar">
      <textarea v-model="question" class="eg-q" rows="2"
                placeholder="例如：13600010001 这个号码牵出了哪些人、账户和案件？"
                @keydown.ctrl.enter="run" :disabled="state === 'running'"></textarea>
      <div class="eg-ctl">
        <label class="eg-lab">起始实体</label>
        <div class="eg-seeds">
          <div v-for="(s, i) in seeds" :key="i" class="eg-seed">
            <select v-model="s.type" class="eg-sel" :disabled="state === 'running'">
              <option v-for="t in legend.nodes" :key="t.key" :value="t.key">{{ t.label }}</option>
            </select>
            <input v-model="s.id" class="eg-input" placeholder="号码 / 账号 / 姓名（可空）"
                   :disabled="state === 'running'" />
            <button class="eg-x" :disabled="seeds.length <= 1 || state === 'running'"
                    title="删掉这一行" @click="seeds.splice(i, 1)">×</button>
          </div>
        </div>
        <button class="eg-add" :disabled="seeds.length >= 5 || state === 'running'"
                @click="seeds.push({ type: 'suspect', id: '' })">+ 再加一个</button>
        <label class="eg-lab">预算</label>
        <div class="eg-bud">
          <span>跳数</span>
          <input v-model="depth" type="number" min="1" class="eg-num" placeholder="默认"
                 :disabled="state === 'running'" />
          <span>步数</span>
          <input v-model="steps" type="number" min="1" class="eg-num" placeholder="默认"
                 :disabled="state === 'running'" />
          <span class="eg-dim">留空 = 平台配置的默认值；超上限会被夹到上限。</span>
        </div>
        <div class="eg-actions">
          <button v-if="state !== 'running'" class="eg-run" :disabled="!question.trim()" @click="run">
            <span v-html="Icons.play"></span> 开始研判
          </button>
          <button v-else class="eg-stop" @click="stop">
            <span v-html="Icons.stop"></span> 停止
          </button>
          <span v-if="runningNote" class="eg-dim">{{ runningNote }}</span>
          <button class="eg-runs-btn" :class="{ on: runsOpen }"
                  title="本空间最近的研判运行记录（统计 + 步骤摘要；结果图不落库）"
                  @click="toggleRuns">运行记录</button>
        </div>
      </div>
    </div>

    <!-- 🆕 E8 运行台账：入口在顶栏（模块关掉时整页一起消失）。
         🔴 只展示统计与步骤摘要 —— 结果图不落库，这里**本来就没有**可回放的行。 -->
    <div v-if="runsOpen" class="eg-runs">
      <div class="eg-runs-h">
        <span class="eg-runs-t">运行记录</span>
        <span class="eg-dim">{{ runsTotal }} 次 · {{ retentionText }}</span>
        <button class="eg-runs-x" :disabled="runsLoading" title="刷新"
                @click="loadRuns">↻</button>
        <button class="eg-runs-x" title="收起" @click="runsOpen = false">✕</button>
      </div>
      <div v-if="runsErr" class="eg-runs-err">{{ runsErr }}</div>
      <div v-else-if="runsLoading && !runs.length" class="eg-runs-empty">读取中…</div>
      <div v-else-if="!runs.length" class="eg-runs-empty">
        {{ runsEnabled ? '还没有运行记录' : '运行台账已关闭（平台配置）' }}
      </div>
      <div v-else class="eg-runs-list">
        <div v-for="r in runs" :key="r.id" class="eg-run-row"
             :class="{ open: openRun === r.id }"
             @click="openRun = openRun === r.id ? '' : r.id">
          <span class="eg-run-time">{{ fmtRunTime(r.created_at) }}</span>
          <span class="eg-run-q" :title="r.question">{{ r.question || '（无问题）' }}</span>
          <span class="eg-run-state" :class="runStateClass(r)">{{ runStateText(r) }}</span>
          <span class="eg-run-n">{{ r.steps_used }} 步{{ r.steps_dropped ? '+' + r.steps_dropped : '' }}</span>
          <span class="eg-run-n">{{ fmtRunMs(r.elapsed_ms) }}</span>
          <div v-if="openRun === r.id" class="eg-run-detail" @click.stop>
            <div class="eg-run-meta">
              <span>终止：{{ reasonLabel(r.termination) }}</span>
              <span v-if="r.username">发起：{{ r.username }}</span>
              <span>节点 {{ r.nodes }} · 边 {{ r.edges }}</span>
              <span>调用模型 {{ fmtRunMs(r.llm_ms) }}</span>
              <span>提示词 {{ r.prompt_version || '—' }}</span>
            </div>
            <div v-if="r.failed_steps || r.denied_steps || r.empty_steps" class="eg-run-counts">
              <span v-if="r.denied_steps" class="warn">策略拦截 {{ r.denied_steps }}</span>
              <span v-if="r.failed_steps" class="bad">失败 {{ r.failed_steps }}</span>
              <span v-if="r.empty_steps">空结果 {{ r.empty_steps }}</span>
            </div>
            <div class="eg-run-steps">
              <div v-for="s in r.steps" :key="s.step_id" class="eg-run-step">
                <span class="eg-run-sid">#{{ s.step_id }}</span>
                <span class="eg-run-sp" :title="s.purpose">{{ s.purpose }}</span>
                <span class="eg-run-ss" :class="'st-' + s.state">{{ stateLabel(s.state) }}</span>
                <span class="eg-run-n">{{ s.row_count }} 行</span>
                <span class="eg-run-n">{{ fmtRunMs(s.elapsed_ms) }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div v-if="state === 'error'" class="chat-banner err" style="margin:0 0 12px;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>请求失败</b><br>{{ err }}</div>
    </div>

    <!-- 🔴 三态：还没开始 / 正在进行 / 已有结果，⛔ 别把「还没跑」渲染成「没有数据」。
         两者的下一步动作完全相反（一个是"去提问"，一个是"改条件再问"）。 -->
    <div v-if="state === 'idle'" class="empty-fill eg-idle">
      <div class="empty-ico" v-html="Icons.nodes"></div>
      <div class="eh">还没有开始研判</div>
      <div class="es">填一个问题（可选填起始实体），点「开始研判」。结果图出现在左边，
        执行过程逐步出现在右边；点某一步，会在最右侧展开它的 SQL、参数与闸门记录。</div>
    </div>

    <div v-else class="eg-panes">
      <!-- 左：结果图谱（主视图）。🔴 图谱在前、过程在后：研判时先看结论，
           再按需往右核对过程；⛔ 别把过程放在最显眼的位置。 -->
      <section class="eg-pane eg-graphpane">
        <div class="eg-pane-h">
          <span class="eg-pane-t">结果图谱</span>
          <span class="eg-dim">{{ countsText }}</span>
          <span v-if="summary" class="eg-summary" :title="summary">{{ summary }}</span>
          <!-- 🔴 有高亮时必须有一个**显式**的回去的路：点一步会让其余点变暗，用户不能
               靠「再点空白」猜（ECharts 空白处不一定触发 click）。清 selected/hit/detail 三样。 -->
          <button v-if="selected > 0 || hitSteps.length" class="eg-clear-btn"
                  title="取消高亮，恢复显示全部节点与关系" @click="clearFocus">显示全部</button>
          <!-- 取证摘要：后端确定性生成（`done.brief`），这里只下载，⛔ 不在前端另拼一份。 -->
          <button v-if="brief" class="eg-brief-btn" title="下载取证摘要（Markdown）"
                  @click="downloadBrief">取证摘要</button>
          <!-- 证据包：摘要 + 图 + 步骤 + manifest 打成一个 zip（`POST /entity-graph/export`）。
               🔴 请求体就是 `done` 载荷，stats/counts **照抄**屏上这份 —— ⛔ 在这里另算统计。
               只在拿到 `done` 之后出现：过程没跑完时导出，包里会少最后几步。 -->
          <button v-if="state === 'done'" class="eg-export-btn" :disabled="exporting"
                  :title="exporting ? '正在打包…' : '导出证据包（zip：摘要 + 图 + 步骤 + manifest）'"
                  @click="exportPack">{{ exporting ? '打包中…' : '导出证据包' }}</button>
          <span v-if="exportErr" class="eg-export-err">{{ exportErr }}</span>
        </div>

        <div v-if="!graph.nodes.length" class="eg-empty eg-empty-graph">
          <div class="empty-ico" v-html="Icons.nodes"></div>
          <div class="eh">{{ emptyGraphTitle }}</div>
          <div class="es">{{ emptyGraphHint }}</div>
        </div>

        <!-- 画布 + 浮在右上角的操作条。⚠️ 操作条**只动视图**（缩放 / 复位 / 查找 / 存图），
             ⛔ 不重画 option —— 重画一次就重跑力导向，图当场重排（`lib/chart.js` 有实测）。
             「查找」只高亮、⛔ 过滤：一个点都不许从图上消失（"少了一块"没有解释）。 -->
        <div v-show="graph.nodes.length" class="eg-graphwrap">
          <div ref="graphEl" class="eg-graph"></div>
          <div class="eg-tools">
            <button class="eg-tool" :disabled="!graph.nodes.length" title="放大一档"
                    @click="zoomBy(1.25)">放大</button>
            <button class="eg-tool" :disabled="!graph.nodes.length" title="缩小一档"
                    @click="zoomBy(0.8)">缩小</button>
            <button class="eg-tool" :disabled="!graph.nodes.length"
                    title="缩放回 100%，视图回到中心（节点位置不动）" @click="resetView">复位</button>
            <input v-model="findQ" class="eg-find" :disabled="!graph.nodes.length"
                   placeholder="找实体（名称或号码）" title="回车高亮命中的点（Esc 取消）"
                   @keydown.enter="doFind" @keydown.esc="clearFind" />
            <button class="eg-tool" :disabled="!graph.nodes.length"
                    title="把当前视图下载为 PNG 图片" @click="savePng">存图</button>
            <!-- 🆕 A8 · 路径：与缩放/查找/存图同一层（**有图就能点**）。
                 ⚠️ 早先它藏在「选点浮条」里 ⇒ 不先点一个结点就看不见入口。 -->
            <button class="eg-tool eg-tool-toggle" :disabled="!graph.nodes.length"
                    :class="{ on: pathMode }" @click="togglePathMode"
                    title="在当前结果图里找两个实体之间的最短关系链（⛔ 不查数据库）">路径</button>
          </div>
          <!-- 🆕 A2 时间维度：只按边的「首次 / 最近」粗筛。窗外**变暗 ⛔ 不从图上删**；
               跨窗的边保留（只知首末，无法断言窗口内真有事件）。 -->
          <div v-if="graph.nodes.length" class="eg-timebar">
            <button class="eg-tool eg-tool-toggle" :class="{ on: timeMode }" @click="toggleTimeMode"
                    title="按每条关系的「首次 / 最近」时间粗筛（⛔ 不查数据库、⛔ 不删点）">时间窗</button>
            <template v-if="timeMode">
              <input v-model="timeLo" class="eg-time-input" type="date"
                     :min="timeMin" :max="timeMax" title="窗口起点（含当天）" />
              <span class="eg-dim">至</span>
              <input v-model="timeHi" class="eg-time-input" type="date"
                     :min="timeMin" :max="timeMax" title="窗口终点（含当天）" />
              <button class="eg-tool" @click="clearTime">清除</button>
            </template>
          </div>
          <div v-if="timeMode && timeNote" class="eg-timenote">
            <span>{{ timeNote }}</span>
            <span v-if="timeWindow" class="eg-time-hint">只是区间重叠，不代表窗口内确有事件。</span>
          </div>
          <!-- 🆕 A8：从节点继续 / 路径计数。两者都是**视图级**操作，⛔ 不改图数据。
               ⚠️ 「路径」开关在右上操作条里（有图就能点），这条浮条只管「已选了谁」。 -->
          <div v-if="focusNode || pathMode" class="eg-pickbar">
            <template v-if="focusNode">
              <span class="eg-pick-n">已选：<b>{{ focusNode.label }}</b></span>
              <button class="eg-tool" @click="continueFromNode"
                      title="把这个实体设成下一次研判的起点（只预填，⛔ 不自动开跑）">以它为起点</button>
            </template>
            <template v-if="pathMode">
              <span class="eg-dim">{{ pathPicks.length }} / 2 个端点</span>
              <button v-if="pathPicks.length" class="eg-tool" @click="clearPath">清除</button>
            </template>
          </div>
          <div v-if="pathMode && (pathNote || pathChain)" class="eg-pathnote">
            <div v-if="pathNote" class="eg-path-hint">{{ pathNote }}</div>
            <div v-if="pathChain" class="eg-path-row">
              <span class="eg-path-k">当前图内路径</span>
              <span class="eg-path-v">{{ pathChain }}</span>
            </div>
          </div>
          <div v-if="toolNote || findNote" class="eg-toolnote">
            <span>{{ toolNote || findNote }}</span>
            <button v-if="findNote" class="eg-toolnote-x" title="取消高亮（Esc）"
                    @click="clearFind">×</button>
          </div>
        </div>

        <div v-if="legendShown" class="eg-legend">
          <div class="eg-lg-group">
            <span class="eg-lg-t">实体</span>
            <span v-for="n in presentNodeTypes" :key="n.key" class="eg-lg-item">
              <i class="eg-swatch" :style="{ background: tokenColor(n.token) }"></i>{{ n.label }}
            </span>
          </div>
          <div class="eg-lg-group">
            <span class="eg-lg-t">关系</span>
            <span v-for="e in presentEdgeKinds" :key="e.key" class="eg-lg-item">
              <i class="eg-line" :class="{ dashed: e.key === 'custom' }"
                 :style="{ background: tokenColor(e.token) }"></i>{{ e.label }}<template v-if="e.key === 'custom'">（自定义，单独计数）</template>
            </span>
          </div>
          <!-- 标签（E5）：阈值与口径来自领域包（只读），命中数来自 `done.labels.hits`。
               🔴 「本次未判」必须与「0 命中」分开写 —— 前者是没查，后者是查了没有。 -->
          <div v-if="labelShown" class="eg-lg-group eg-lg-labels">
            <span class="eg-lg-t">标签</span>
            <label v-for="t in labelDefs" :key="t.key" class="eg-lg-item eg-lg-pick"
                   :class="{ on: activeLabels.includes(t.key) }"
                   :title="'≥' + t.threshold + t.unit + (t.note ? '；' + t.note : '')">
              <input type="checkbox" :checked="activeLabels.includes(t.key)"
                     @change="toggleLabel(t.key)" />
              <span>{{ t.label }}</span>
              <span class="eg-lg-count">{{ labelCounts[t.key] || 0 }}</span>
            </label>
            <span class="eg-dim">
              单档阈值（≥ 显示的数字），口径由领域包固定、⛔ 不可改；勾选＝只看带标实体，
              其余变暗但<b>不从图上删</b>。命中值、阈值、口径见点的悬浮提示。
            </span>
          </div>
          <div v-if="labelsNote" class="eg-lg-group">
            <span class="eg-warn">本次未判标签</span>
            <span class="eg-dim">{{ labelsNote }}</span>
          </div>
          <!-- 串并案（E6）：跨 ≥2 起案件共用的身份实体（号码/账户/设备/银行卡）。
               🔴 组是**候选**：后端只走身份关系（⛔ 转账/通话不进连通性），要人工确认。
               点一下 = 只看这一组（其余变暗，⛔ 不从图上删）。 -->
          <div v-if="clusterShown" class="eg-lg-group eg-lg-clusters">
            <span class="eg-lg-t">串并案</span>
            <button v-for="(c, i) in clusters" :key="c.id" type="button"
                    class="eg-lg-item eg-cl-pick"
                    :class="{ on: activeCluster === c.id }"
                    :title="c.label + '；点一下只看这一组（再点一次取消）'"
                    @click="toggleCluster(c.id)">
              <i class="eg-cl-swatch" :style="{ borderColor: clusterColor(i) }"></i>
              <span>{{ c.label }}</span>
              <span class="eg-lg-count">{{ clusterCases(c) }} 案</span>
            </button>
            <span v-if="clustersTruncated" class="eg-warn">
              另有 {{ clustersTruncated }} 组未显示（超出单次上限）
            </span>
            <span class="eg-dim">
              按「同一号码/账户/设备/银行卡挂在 ≥2 起案件上」分组，只算身份关系，
              <b>转账与通话不算</b>；合并后仍可能同属多组时取第一组着色。
              这是<b>候选</b>，需人工核实。聚焦时其余变暗但<b>不从图上删</b>。
            </span>
          </div>

          <div v-if="graph.custom_edges.length" class="eg-lg-group">
            <span class="eg-custombadge">本次 {{ graph.custom_edges.length }} 条自定义关系</span>
            <span class="eg-dim">虚线 + 标签；不与标准关系合并计数。</span>
          </div>
          <div v-if="graph.unresolved.length" class="eg-lg-group">
            <span class="eg-warn">有 {{ graph.unresolved.length }} 条边指向了未出现的实体，未画出</span>
            <span class="eg-dim">（不算进边数；补到端点属于后续步骤的事）</span>
          </div>
          <div v-if="isolateCount" class="eg-lg-group eg-iso">
            <label class="eg-iso-l">
              <input type="checkbox" v-model="showIsolated" />
              <span>显示未连接实体（{{ isolateCount }} 个）</span>
            </label>
            <span class="eg-dim">没有边接回主图的实体默认隐藏；它们只能当线索，⛔ 不作为继续展开的起点。</span>
          </div>
          <!-- 大图渐进：先画前 N（选中的步与种子优先），展开是**显式操作**。 -->
          <div v-if="hiddenCount > 0 || renderAll" class="eg-lg-group eg-more">
            <template v-if="hiddenCount > 0">
              <span class="eg-warn">
                图较大：先画 {{ drawnCount }} / {{ drawnCount + hiddenCount }} 个节点（按关系数），
                还有 {{ hiddenCount }} 个未画
              </span>
              <button class="eg-more-btn" @click="renderAll = true">画出全部</button>
            </template>
            <span v-else class="eg-dim">已画出全部 {{ drawnCount }} 个节点。</span>
          </div>
          <!-- 圆大小 = 距起点的跳数：不写出来，用户只会觉得大小忽大忽小。 -->
          <div v-if="hasLayer" class="eg-lg-group eg-depthnote">
            <span class="eg-lg-t">先后</span>
            <span class="eg-dim">
              圆从大到小 = 距起点 <b>0 / 1 / 2 … 跳</b>；越小离起点越远，悬浮可看确切层级。
              与起点连不上的点画得最小。
            </span>
          </div>
          <!-- 🔴 边宽口径：**只在同一种关系内**有意义。不写这句，用户会拿转账金额的粗细
               去和通话次数比 —— 两个单位不是一把尺子。 -->
          <div v-if="strengthNote" class="eg-lg-group eg-widthnote">
            <span class="eg-lg-t">边宽</span>
            <span class="eg-dim">
              线越粗 = <b>同一种关系内</b>的量越大（单位见悬浮提示）；
              不同关系之间<b>不可比</b> —— 金额、次数、分数不是一把尺子。
              没带强度属性的边一律画细线，<b>不代表量小</b>。
            </span>
          </div>
          <!-- 🔴 根是**画出来的脚手架**，不是实体、不是证据：说清它为什么出现、它代表什么。 -->
          <div v-if="hasRoot" class="eg-lg-group eg-rootnote">
            <span class="eg-lg-t">本次研判</span>
            <span class="eg-dim">
              虚线根只是把互不相连的几组结果挂在同一个起点上，<b>不是实体关系</b>，
              也不计入节点/边数。组与组之间这次没有查到关系。
            </span>
          </div>
        </div>

        <!-- 实体归一（E7）：同一人的候选对。🔴 **不改图** —— 这里只做「人看过并做了判断」
             的留痕；节点 id / 边 / 计数一个都不动（归一错了比不做更糟）。
             点一行 = 高亮这两个点（其余变暗，⛔ 不从图上删）；虚线描边 = 它是候选。 -->
        <div v-if="mergeShown || !mergeEvaluated" class="eg-merges">
          <div class="eg-mg-h">
            <span class="eg-mg-t">实体归一</span>
            <span v-if="mergeShown" class="eg-dim">
              {{ mergeCandidates.length }} 对疑似同一人
            </span>
            <span v-if="mergeTruncated" class="eg-warn">
              另有 {{ mergeTruncated }} 对未显示（超出单次上限）
            </span>
          </div>
          <div v-for="m in mergeCandidates" :key="m.id" class="eg-mg-row"
               :class="{ on: activeMerge === m.id, done: !!mergeDecisions[m.id] }"
               :title="'点一下高亮这两个点（再点一次取消）'"
               @click="toggleMerge(m.id)">
            <i class="eg-mg-swatch"></i>
            <div class="eg-mg-main">
              <div class="eg-mg-pair">{{ mergePairText(m) }}</div>
              <div class="eg-mg-why">{{ m.label }}<template v-if="m.note">；{{ m.note }}</template></div>
              <div v-if="mergeDecisionText(m.id)" class="eg-mg-done">
                {{ mergeDecisionText(m.id) }}
              </div>
            </div>
            <div class="eg-mg-acts" @click.stop>
              <button v-if="mergeDecisions[m.id] !== 'confirmed'" type="button"
                      class="eg-mg-btn ok" :disabled="!!mergeBusy"
                      @click="decideMerge(m, 'confirmed')">确认</button>
              <button v-if="mergeDecisions[m.id] !== 'rejected'" type="button"
                      class="eg-mg-btn no" :disabled="!!mergeBusy"
                      @click="decideMerge(m, 'rejected')">驳回</button>
              <button v-if="mergeDecisions[m.id]" type="button"
                      class="eg-mg-btn undo" :disabled="!!mergeBusy"
                      @click="undoMerge(m)">撤消</button>
            </div>
          </div>
          <div v-if="mergeGuards.length" class="eg-mg-note">
            <span v-for="g in mergeGuards" :key="g.key" class="eg-dim">
              {{ g.label }}命中但{{ g.reason }} {{ g.count }} 次
            </span>
          </div>
          <div v-if="mergeSkipped.length" class="eg-mg-note">
            <span v-for="(sk, i) in mergeSkipped" :key="i" class="eg-warn">
              {{ sk.reason }}
            </span>
          </div>
          <div v-if="!mergeEvaluated" class="eg-mg-note">
            <span class="eg-warn">本次未判实体归一</span>
            <span class="eg-dim">{{ mergeNote }}</span>
          </div>
          <div v-if="mergeActionErr" class="eg-mg-note">
            <span class="eg-warn">{{ mergeActionErr }}</span>
          </div>
          <div v-if="mergeShown" class="eg-mg-note">
            <span class="eg-dim">
              按「两侧证件号一致 / 号码有交集且证件号不冲突 / 姓名+生日一致」判候选，
              空值不算相等；<b>只出候选，不合并节点</b>，确认结果留痕供人工复核。
            </span>
          </div>
        </div>

        <div v-if="termination" class="eg-term">
          <b>{{ reasonLabel(termination.reason) }}</b>
          <span class="eg-dim">{{ termination.message }}</span>
        </div>
      </section>

      <!-- 中右：执行时间线（点一行 ⇒ 最右侧出现详情栏） -->
      <section class="eg-pane eg-stepspane">
        <div class="eg-pane-h">
          <span class="eg-pane-t">执行过程</span>
          <span class="eg-dim">{{ timeline.length }} 步</span>
          <span v-if="truncatedText" class="eg-warn">{{ truncatedText }}</span>
        </div>

        <div v-if="!timeline.length" class="eg-empty">
          <span v-if="state === 'running'" class="tk-spin" style="width:13px;height:13px"></span>
          {{ state === 'running' ? '模型正在生成第一步…' : '这次没有执行任何步骤。' }}
        </div>

        <div class="eg-timeline">
          <div v-for="row in timeline" :key="row.step_id" class="eg-row"
               :class="['st-' + row.state, { sel: selected === row.step_id,
                         hit: hitSteps.includes(row.step_id) }]"
               @click="pick(row)">
            <span class="eg-dot"></span>
            <span class="eg-no">#{{ row.step_id }}</span>
            <div class="eg-main">
              <div class="eg-purpose">{{ row.purpose || (row.state === 'queued' ? '等待模型输出…' : '（模型没写用途）') }}</div>
              <div class="eg-meta">
                <span class="eg-state">{{ stateLabel(row.state) }}</span>
                <span v-if="row.elapsed_ms != null">{{ row.elapsed_ms }} ms</span>
                <span v-if="row.row_count != null">{{ row.row_count }} 行</span>
                <!-- 🔴 「查过了、没有」≠「没查」：带意图的 0 行单独标出来。 -->
                <span v-if="row.intent && row.state === 'empty'" class="eg-negchip">已查无</span>
                <!-- 失败归因：与状态文字并列（状态说「怎么失败的」，归因说「该修哪里」）。 -->
                <span v-if="row.cause" class="eg-cause" :title="row.cause_detail || ''">{{ causeLabel(row.cause) }}</span>
                <span v-if="row.delta">新增 {{ row.delta.added_nodes.length }} 点 / {{ row.delta.added_edges.length }} 边</span>
              </div>
              <!-- 🔴 被拒/失败的原因**就写在行上**（⛔ 藏进详情 = 看起来像"它没跑过"）。 -->
              <div v-if="row.verdict && row.verdict.message" class="eg-reason">
                {{ row.verdict.message }}
              </div>
            </div>
          </div>
        </div>

        <!-- 🔴 负证据汇总：它**不是**执行失败，也不是"没查"——是模型写出了意图、
             真的执行了、结果 0 行。埋在步骤表里等于没告诉用户。 -->
        <div v-if="negatives.length" class="eg-negbox">
          <div class="eg-neg-h">已查无 · {{ negatives.length }} 条（查过了、0 行）</div>
          <div v-for="n in negatives" :key="n.step_id" class="eg-neg-row"
               title="点开该步详情" @click="pickStep(n.step_id)">
            <span class="eg-no">#{{ n.step_id }}</span>
            <span class="eg-neg-intent">{{ n.intent }}</span>
            <span class="eg-dim">0 行</span>
          </div>
        </div>
      </section>

      <!-- 最右：步骤详情（选中某一步才出现）。
           🔴 它是**独立兄弟栏**，⛔ 不再盖住时间线：过程与详情可以对照着看。
           关它只关详情，⛔ 不清选中（选中还带着图上的高亮）。 -->
      <section v-if="drawerRow" class="eg-pane eg-detailpane">
        <div class="eg-pane-h">
          <span class="eg-pane-t">步骤详情</span>
          <span class="eg-no">#{{ drawerRow.step_id }}</span>
          <span class="eg-state" :class="'st-' + drawerRow.state">{{ stateLabel(drawerRow.state) }}</span>
          <button class="eg-x eg-detail-x" title="关闭详情" @click="drawer = 0">×</button>
        </div>
        <div class="eg-detail-b">
          <div class="eg-detail-purpose">{{ drawerRow.purpose }}</div>
          <!-- 🔴 意图 = 这一步想证明/排除什么。0 行时它就是**负证据**：
               「查过了、没有」，⛔ 别让用户读成"这条没跑"或"数据缺失"。 -->
          <div v-if="drawerRow.intent" class="eg-intentnote">
            <b>{{ drawerRow.state === 'empty' ? '已查无' : '本步意图' }}</b>
            <span>{{ drawerRow.intent }}</span>
            <div v-if="drawerRow.state === 'empty'" class="eg-dim">
              带意图执行、结果 0 行 —— 已记为负证据。它与「没查」不同：这次查过了、没有。
            </div>
          </div>
          <!-- 🔴 图上点选带过来的**具体行**（`provenance.row_ref` 后端一直有，⛔ 别再丢）。 -->
          <div v-if="pickedRefsForStep.length" class="eg-refnote">
            图上点选带来的来源行：
            <b v-for="(r, i) in pickedRefsForStep" :key="i" class="eg-refchip">{{ r || '（空）' }}</b>
          </div>
          <div v-if="drawerRow.cause" class="eg-gate eg-causenote">
            <b>失败归因：{{ causeLabel(drawerRow.cause) }}</b>
            <div v-if="drawerRow.cause_detail">{{ drawerRow.cause_detail }}</div>
            <div class="eg-dim">归因是确定性判定：只看这一步的闸门与错误码，不重放查询。</div>
          </div>
          <div v-if="drawerRow.verdict" class="eg-gate">
            <b>闸门记录</b>
            <div>gate = {{ drawerRow.verdict.gate }} · code = {{ drawerRow.verdict.code }}</div>
            <div>{{ drawerRow.verdict.message }}</div>
            <div v-if="drawerRow.verdict.hints && drawerRow.verdict.hints.length" class="eg-dim">
              提示：{{ drawerRow.verdict.hints.join('；') }}
            </div>
          </div>
          <template v-else>
            <div class="eg-facts">
              <span>行数 <b>{{ drawerRow.row_count }}</b></span>
              <span>执行 <b>{{ drawerRow.elapsed_ms }} ms</b></span>
              <span v-if="drawerRow.llm_ms != null">模型 <b>{{ drawerRow.llm_ms }} ms</b></span>
              <span v-if="drawerRow.trimmed_count">被裁列 <b>{{ drawerRow.trimmed_count }}</b> 列（列名不显示）</span>
              <span v-if="drawerRow.truncated" class="eg-warn">结果被截断</span>
              <span v-if="drawerRow.rls && drawerRow.rls.applied" class="eg-dim">已套用行级权限</span>
              <span v-if="drawerRow.cost_guard && drawerRow.cost_guard.blocked" class="eg-warn">成本闸拦截</span>
            </div>
            <!-- 本步产出：计数来自 `graph_delta`，名称按图上 `provenance.step_id` 回溯；
                 增量只有 id（run 中图还没到）⇒ 直接显示 id，⛔ 不猜名字。 -->
            <div class="eg-lab">本步产出</div>
            <div class="eg-output">
              <div class="eg-out-counts">
                <span v-if="drawerRow.delta">
                  新增 <b>{{ drawerRow.delta.added_nodes.length }}</b> 点 ·
                  合并 <b>{{ drawerRow.delta.merged_nodes.length }}</b> 点 ·
                  新增 <b>{{ drawerRow.delta.added_edges.length }}</b> 边 ·
                  合并 <b>{{ drawerRow.delta.merged_edges.length }}</b> 边
                </span>
                <span v-else class="eg-dim">没有收到这一步的增量事件（以图上的溯源为准）</span>
                <span v-if="drawerRow.delta && drawerRow.delta.pending_edges && drawerRow.delta.pending_edges.length"
                      class="eg-dim">待补端点 {{ drawerRow.delta.pending_edges.length }} 边</span>
                <span v-if="drawerRow.delta && drawerRow.delta.dropped_edges && drawerRow.delta.dropped_edges.length"
                      class="eg-warn">丢弃悬挂边 {{ drawerRow.delta.dropped_edges.length }}</span>
              </div>
              <div v-if="stepOut.nodes.length" class="eg-chips">
                <span v-for="n in stepOut.nodes.slice(0, 24)" :key="n.id" class="eg-chip" :title="n.id">
                  {{ n.label }}
                </span>
                <span v-if="stepOut.nodes.length > 24" class="eg-dim">等 {{ stepOut.nodes.length }} 个</span>
              </div>
              <div v-if="stepOut.edges.length" class="eg-chips">
                <span v-for="e in stepOut.edges.slice(0, 16)" :key="e.id" class="eg-chip eg-chip-e" :title="e.id">
                  {{ e.label }}
                </span>
                <span v-if="stepOut.edges.length > 16" class="eg-dim">等 {{ stepOut.edges.length }} 条</span>
              </div>
              <div v-if="!stepOut.nodes.length && !stepOut.edges.length" class="eg-dim">
                这一步没有画出节点或边。
              </div>
            </div>
            <div class="eg-col2">
              <div>
                <div class="eg-lab">SQL 原文（模型写的，权限注入前）</div>
                <pre class="eg-pre">{{ drawerRow.sql || '（无）' }}</pre>
                <div class="eg-lab">参数</div>
                <pre class="eg-pre">{{ paramsText(drawerRow) }}</pre>
              </div>
              <div>
                <div class="eg-lab">结果前 {{ drawerRow.rows ? drawerRow.rows.length : 0 }} 行</div>
                <div v-if="drawerRow.rows && drawerRow.rows.length" class="eg-tablewrap">
                  <table class="eg-table">
                    <thead><tr><th v-for="c in drawerRow.columns" :key="c">{{ c }}</th></tr></thead>
                    <tbody>
                      <tr v-for="(r, i) in drawerRow.rows" :key="i"
                          :class="{ 'eg-hitrow': isPickedRow(drawerRow.step_id, i, r) }">
                        <td v-for="c in drawerRow.columns" :key="c">{{ cell(r[c]) }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <div v-else class="eg-dim">{{ emptyRowText(drawerRow) }}</div>
              </div>
            </div>
          </template>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { mountGraph, disposeGraph, graphZoom, graphResetView, graphFind,
         graphClearFind, graphHighlightIds, graphPng } from '../lib/chart.js'
import {
  buildGraphOption, clusterColor, graphTimeBounds, isSeedNode, MAX_DRAWN, tokenColor,
} from '../lib/entity-graph-option'
import { exportEvidence } from '../lib/evidence-export.js'

const app = useAppStore()

/* 七档状态：与 `entity_graph/gates.py::StepOutcome.state` 逐字对应。
   🔴 文案三档**必须不同**：没有数据 / 执行失败 / 被安全策略拒绝（K4）。 */
const STATE_LABEL = {
  queued: '排队',
  running: '执行中',
  ok: '成功',
  empty: '没有数据',
  failed: '执行失败',
  denied: '被拒绝',
  truncated: '已截断',
}
/* 失败归因（E4）：与 `entity_graph/attribution.py::LABELS` 逐字对应。
   ⚠️ 只有 `done.steps` 带 `cause`（实时 `step_result` 帧不带）；成功步为空串 ⇒ 不显示。 */
const CAUSE_LABEL = {
  schema_mapping: '表/列映射错',
  exec_error: 'SQL 执行失败',
  produce_shape: 'produces 形状错',
  budget: '预算耗尽',
  drift: '模型偏航',
  unknown: '归不了因',
}
const causeLabel = c => CAUSE_LABEL[c] || c
const REASON_LABEL = {
  complete: '模型自报完成',
  depth: '跳数预算用尽',
  steps: '步数预算用尽',
  nodes: '结果图节点数达到上限',
  time: '时间预算用尽',
  model_error: '模型调用失败',
  cancelled: '已取消',
}

const state = ref('idle')
const err = ref('')
const question = ref('')
const seeds = ref([{ type: 'phone', id: '' }])
const depth = ref('')
const steps = ref('')
const timeline = ref([])
// 负证据（「已查无」）：`done.negatives`。带意图且 0 行的步，⛔ 不埋在 steps 里。
const negatives = ref([])
const graph = ref(emptyGraph())
const legend = ref({ nodes: [], edges: [] })
// 节点标签（E5）：`done.labels` 原样三段 —— defs（口径）/ hits（按节点分组的实测值）/
// evaluated（🔴 false = 没判，⛔ 不是「0 命中」）。activeLabels 是界面上的聚焦勾选。
const labelDefs = ref([])
const labelHits = ref({})
const labelsEvaluated = ref(true)
const labelsNote = ref('')
const activeLabels = ref([])
// 串并案（E6）：`done.clusters` 原样两段 —— clusters（跨案共享实体的组）/ truncated
// （超出上限没报的组数，🔴 如实计数，⛔ 静默截断）。activeCluster 是聚焦的组 id。
// 🔴 组是**候选**（后端只走身份关系、跨 ≥2 起案件），⛔ 当成已确认的团伙。
const clusters = ref([])
const clustersTruncated = ref(0)
const activeCluster = ref('')
// 实体归一（E7）：`done.merges` 原样四段 —— candidates（候选对）/ guards（证件号冲突
// 被否决的次数）/ skipped（没判或截断的原因）/ truncated。🔴 候选**不改图**：
// 节点 id、边、计数一个都不动，只描边 + 悬浮说明；确认/驳回写进 `entity_graph_merges`。
const mergeCandidates = ref([])
const mergeTruncated = ref(0)
const mergeEvaluated = ref(true)
const mergeNote = ref('')
const mergeGuards = ref([])
const mergeSkipped = ref([])
const mergeDecisions = ref({})
const activeMerge = ref('')
const mergeBusy = ref('')
const mergeActionErr = ref('')
// 🆕 E8 运行台账（统计 + 步骤摘要；结果图不落库）。
const runsOpen = ref(false)
const runsLoading = ref(false)
const runsErr = ref('')
const runs = ref([])
const runsTotal = ref(0)
const runsEnabled = ref(true)
const retentionDays = ref(30)
const openRun = ref('')
const summary = ref('')
// 后端 `done.brief`：取证摘要（Markdown）。前端只负责展示/下载，⛔ 再拼一份。
const brief = ref('')
const requestId = ref('')
// 证据包导出：两态（打包中 / 失败原因）。⛔ 不弹 toast —— 失败要留在原地可复读。
const exporting = ref(false)
const exportErr = ref('')
const termination = ref(null)
const stats = ref(null)
const scope = ref(null)
const clamped = ref(null)
const selected = ref(0)
// 🔴 默认隐藏 0 度节点（种子除外）：它们没有边接回主图，只会把 force 布局撑成散点。
//    后端 `counts` 仍按全量算 —— 这里只是**画不画**，⛔ 不改数据、不改计数口径。
const showIsolated = ref(false)
const hitSteps = ref([])
const drawer = ref(0)
const renderAll = ref(false)
const drawnCount = ref(0)
const hiddenCount = ref(0)
const hasRoot = ref(false)
// 有起点、才有「第几层」这个口径；没有种子（纯条件题）⇒ 退回按关系数给大小。
const hasLayer = ref(false)
// 图上最后点选的溯源条目（`{step_id, row_ref}`）：用来在详情里标出**具体行**。
const pickedRefs = ref([])
// 🆕 A8 交互（2026-11-22）：① 从节点继续 ② 当前图内路径。
// 两者都只**预填**，⛔ 不自动开跑 —— 点一下图就花一次模型调用是不可接受的行为。
const focusNode = ref(null)      // { id, label, type }
const pathMode = ref(false)
const pathPicks = ref([])        // [起点 id, 终点 id]
// 🆕 A2 时间维度（2026-11-22）：只按**边自带的「首次 / 最近」**粗筛。
// 🔴 区间重叠 ≠ 窗口内确有事件（边上没有逐笔明细）；⛔ 没时间的边当窗外。
const timeMode = ref(false)
const timeLo = ref('')           // 'YYYY-MM-DD'
const timeHi = ref('')
const timeStats = ref(null)      // { inside, crossing, outside, untimed }
const runningNote = ref('')
const graphEl = ref(null)
// 画布操作条：查找框 + 两句即时反馈（"高亮 N 个" / "图还没画好"）。
// 🔴 两条分开存：`toolNote` 是**操作没生效**，`findNote` 是**查找结果**，含义不同。
const findQ = ref('')
const findNote = ref('')
const toolNote = ref('')
let abortCtl = null
let lastResultId = 0

/* 🆕 从对话里的内嵌卡「去图谱页」过来时，把**同一个问题**带到输入框里。
   只填不问：是否重跑由用户自己按「开始研判」决定（⛔ 一进屏就自动花一次钱）。
   取走即清 —— 否则下次切回这一屏，旧问题又冒出来。 */
if (app.graphPrefill && app.graphPrefill.question) {
  question.value = app.graphPrefill.question
}
app.graphPrefill = null

/* ── 画布操作（只动视图，⛔ 不重建 option）──────────────────────────── */
const NOT_READY = '图还没画好，请稍候'
function zoomBy(f) {
  if (!graphZoom(graphEl.value, f)) { toolNote.value = NOT_READY; return }
  toolNote.value = ''
}
function resetView() {
  if (!graphResetView(graphEl.value)) { toolNote.value = NOT_READY; return }
  toolNote.value = ''
}
function doFind() {
  const r = graphFind(graphEl.value, findQ.value)
  if (!r) { toolNote.value = NOT_READY; return }
  toolNote.value = ''
  const q = findQ.value.trim()
  // 🔴 找不到就说"没有匹配的实体"，并且明确**图一个点都没少** ——
  //    否则用户会以为筛选把东西藏起来了。
  findNote.value = !q ? ''
    : (r.found ? `高亮 ${r.found} 个实体（共 ${r.total} 个点）`
               : '没有匹配的实体（图里的点一个都没少）')
}
function clearFind() {
  findQ.value = ''
  findNote.value = ''
  graphClearFind(graphEl.value)
}
function savePng() {
  const stamp = requestId.value || new Date().toISOString().slice(0, 19).replace(/[:T]/g, '')
  if (!graphPng(graphEl.value, '研判图谱-' + stamp + '.png')) toolNote.value = NOT_READY
}

function emptyGraph() {
  return { nodes: [], edges: [], custom_edges: [], unresolved: [],
           counts: { nodes: 0, edges: 0, custom_edges: 0, unresolved: 0 } }
}

const stateLabel = s => STATE_LABEL[s] || s
const reasonLabel = r => REASON_LABEL[r] || r
const cell = v => (v == null ? '' : String(v))

const drawerRow = computed(() => timeline.value.find(r => r.step_id === drawer.value) || null)

// 图上点选的那条溯源，落到详情当前这一步上（去重、保序）。
const pickedRefsForStep = computed(() => {
  const out = []
  for (const p of pickedRefs.value) {
    if (Number(p.step_id) !== Number(drawer.value)) continue
    const r = p.row_ref == null ? '' : String(p.row_ref)
    if (!out.includes(r)) out.push(r)
  }
  return out
})

const nodeLabel = id => {
  const n = (graph.value.nodes || []).find(x => x.id === id)
  return n ? (n.label || n.id) : id
}
const edgeKindLabel = k => (legend.value.edges.find(x => x.key === k) || {}).label || k

// 本步产出：图上的按 `provenance.step_id` 回溯；图还没到时用 `graph_delta` 的 id 占位。
const stepOut = computed(() => {
  const sid = Number(drawer.value)
  const row = drawerRow.value
  if (!sid || !row) return { nodes: [], edges: [] }
  const delta = row.delta || {}
  const allEdges = [...(graph.value.edges || []), ...(graph.value.custom_edges || [])]
  const nodes = []
  const seenN = new Set()
  for (const n of graph.value.nodes || []) {
    if (!(n.provenance || []).some(p => Number(p.step_id) === sid)) continue
    if (seenN.has(n.id)) continue
    seenN.add(n.id)
    nodes.push({ id: n.id, label: n.label || n.id })
  }
  const edges = []
  const seenE = new Set()
  for (const e of allEdges) {
    if (!(e.provenance || []).some(p => Number(p.step_id) === sid)) continue
    const id = [e.kind, e.source, e.target, e.label || ''].join('|')
    if (seenE.has(id)) continue
    seenE.add(id)
    edges.push({ id, label: `${nodeLabel(e.source)} → ${nodeLabel(e.target)}（${edgeKindLabel(e.kind)}）` })
  }
  // 🔴 图里还没有这一步（run 中只有 `graph_delta`）⇒ 用 id 占位，⛔ 猜名字。
  //    一旦图到了就以**图**为准：增量的边 id 与图上的 id 形态不同，混着用会重复一遍。
  const graphHasStep = nodes.length > 0 || edges.length > 0
  if (!graphHasStep) {
    for (const nid of [...(delta.added_nodes || []), ...(delta.merged_nodes || [])]) {
      if (seenN.has(nid)) continue
      seenN.add(nid)
      nodes.push({ id: nid, label: nid })
    }
    for (const eid of [...(delta.added_edges || []), ...(delta.merged_edges || [])]) {
      if (seenE.has(eid)) continue
      seenE.add(eid)
      edges.push({ id: eid, label: eid })
    }
  }
  return { nodes, edges }
})

// row_ref 有两种形状：`#行号`（后端拿不到映射列时）或**映射列的值**（人能对上号）。
function isPickedRow(stepId, idx, row) {
  const refs = pickedRefs.value.filter(p => Number(p.step_id) === Number(stepId))
  if (!refs.length) return false
  const vals = Object.values(row || {}).map(v => (v == null ? '' : String(v)))
  for (const p of refs) {
    const r = p.row_ref == null ? '' : String(p.row_ref)
    if (!r) continue
    if (r.startsWith('#')) {
      if (Number(r.slice(1)) === idx) return true
    } else if (vals.includes(r)) return true
  }
  return false
}
const countsText = computed(() => {
  const c = graph.value.counts || {}
  return `${c.nodes || 0} 点 · ${c.edges || 0} 标准边`
    + (c.custom_edges ? ` · ${c.custom_edges} 自定义边` : '')
})
const isolateCount = computed(() =>
  graph.value.nodes.filter(n => !(Number(n.degree) > 0) && !isSeedNode(n)).length)
const legendShown = computed(() => graph.value.nodes.length > 0)
const presentNodeTypes = computed(() => {
  const seen = new Set(graph.value.nodes.map(n => n.type))
  return legend.value.nodes.filter(n => seen.has(n.key))
})
const presentEdgeKinds = computed(() => {
  const seen = new Set([...graph.value.edges, ...graph.value.custom_edges].map(e => e.kind))
  // custom 永远在最后：它不是标准图例的一部分，单独一段说明。
  return legend.value.edges
    .filter(e => seen.has(e.key))
    .sort((a, b) => (a.key === 'custom' ? 1 : 0) - (b.key === 'custom' ? 1 : 0))
})
// 标签口径 + 本次命中数。🔴 数字全部来自后端 `done.labels`（⛔ 前端不按阈值重算）。
const labelCounts = computed(() => {
  const out = {}
  for (const hits of Object.values(labelHits.value)) {
    for (const h of hits) out[h.key] = (out[h.key] || 0) + 1
  }
  return out
})
const labelShown = computed(() => labelDefs.value.length > 0)
const toggleLabel = key => {
  const i = activeLabels.value.indexOf(key)
  if (i >= 0) activeLabels.value.splice(i, 1)
  else activeLabels.value.push(key)
}
// 串并案（E6）：有组才显示图例。聚焦一次一个组（组之间可能共享实体，同时勾两个会画成「全亮」）。
const clusterShown = computed(() => clusters.value.length > 0)
const toggleCluster = id => { activeCluster.value = activeCluster.value === id ? '' : id }
const clusterCases = c => (c.cases || []).length
// 实体归一（E7）：面板只在有候选时出现；聚焦一次一对（其余变暗，⛔ 不从图上删）。
const mergeShown = computed(() => mergeCandidates.value.length > 0)
const mergeNodeMap = computed(() => {
  const m = {}
  for (const n of graph.value.nodes || []) m[n.id] = n
  return m
})
const typeLabel = t => ((legend.value.nodes || []).find(x => x.key === t) || {}).label || t
const mergePairText = m => (m.node_ids || []).map(id => {
  const n = mergeNodeMap.value[id] || {}
  return (n.label || id) + (n.type ? '（' + typeLabel(n.type) + '）' : '')
}).join(' ↔ ')
const mergeDecisionText = id => mergeDecisions.value[id] === 'confirmed'
  ? '已确认：同一人'
  : mergeDecisions.value[id] === 'rejected' ? '已驳回：不是同一人' : ''
const toggleMerge = id => { activeMerge.value = activeMerge.value === id ? '' : id }

/* 读回这批候选各自的判断（缺席 = 还没判）。🔴 读失败不阻断研判，但按钮仍可用；
   写失败**必须留在原地**（`mergeActionErr`），⛔ 弹一下就消失。 */
async function loadMergeDecisions() {
  const ids = mergeCandidates.value.map(m => m.id).filter(Boolean)
  if (!ids.length) { mergeDecisions.value = {}; return }
  try {
    const r = await fetch('/api/v1/entity-graph/merges?candidate_ids='
      + encodeURIComponent(ids.join(',')), { credentials: 'include' })
    if (r.status === 401) { app.forceLogin(); return }
    if (!r.ok) return
    const j = await r.json()
    const out = {}
    for (const [cid, it] of Object.entries(j.items || {})) out[cid] = it.decision
    mergeDecisions.value = out
  } catch (e) { /* 读判断失败：面板仍可操作，写的时候会报错 */ }
}
async function decideMerge(m, decision) {
  if (mergeBusy.value) return
  mergeBusy.value = m.id
  mergeActionErr.value = ''
  try {
    const r = await fetch('/api/v1/entity-graph/merges', {
      method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ candidate_id: m.id, rule: m.rule,
                             node_ids: m.node_ids, decision, note: '' }),
    })
    if (r.status === 401) { app.forceLogin(); return }
    let detail = ''
    try { const j = await r.json(); detail = j.detail || '' } catch (e) { /* 非 JSON */ }
    if (!r.ok) { mergeActionErr.value = detail || ('保存失败（HTTP ' + r.status + '）'); return }
    mergeDecisions.value = { ...mergeDecisions.value, [m.id]: decision }
  } catch (e) {
    mergeActionErr.value = '保存失败：' + ((e && e.message) || e)
  } finally {
    mergeBusy.value = ''
  }
}
async function undoMerge(m) {
  if (mergeBusy.value) return
  mergeBusy.value = m.id
  mergeActionErr.value = ''
  try {
    const r = await fetch('/api/v1/entity-graph/merges/' + encodeURIComponent(m.id), {
      method: 'DELETE', credentials: 'include',
    })
    if (r.status === 401) { app.forceLogin(); return }
    let detail = ''
    try { const j = await r.json(); detail = j.detail || '' } catch (e) { /* 非 JSON */ }
    if (!r.ok && r.status !== 404) {
      mergeActionErr.value = detail || ('撤消失败（HTTP ' + r.status + '）')
      return
    }
    const next = { ...mergeDecisions.value }
    delete next[m.id]
    mergeDecisions.value = next
  } catch (e) {
    mergeActionErr.value = '撤消失败：' + ((e && e.message) || e)
  } finally {
    mergeBusy.value = ''
  }
}
// 有任一条**画出**的关系声明了强度 ⇒ 图例里要写「边宽只在同种关系内可比」。
// 口径来自后端 `legend().edges[].strength`，⛔ 前端不另抄一份声明。
const strengthNote = computed(() => presentEdgeKinds.value.some(e => !!e.strength))
const truncatedText = computed(() => {
  const t = graph.value.truncated
  if (!t || (!t.nodes && !t.edges)) return ''
  return '图被截断：' + (t.why || []).join(' / ')
})
const paramsText = row => {
  const p = row.params || {}
  const keys = Object.keys(p)
  return keys.length ? JSON.stringify(p, null, 2) : '（无）'
}
const emptyRowText = row => {
  if (row.state === 'denied') return '被拒绝，没有执行，所以没有结果行。'
  if (row.state === 'failed') return '执行失败，没有结果行。'
  if (row.state === 'empty') return '查询成功但返回 0 行 —— 这是"没有数据"，不是失败。'
  return '（没有结果行）'
}

/* 空图的三档文案：优先说**为什么**没有图。⛔ 不把"被拒"写成"没有数据"。 */
const emptyGraphTitle = computed(() => {
  if (state.value === 'running') return '图谱正在生成'
  const states = timeline.value.map(r => r.state)
  const ok = states.some(s => s === 'ok' || s === 'truncated')
  if (!ok && states.some(s => s === 'denied')) return '查询被安全策略拒绝'
  if (!ok && states.some(s => s === 'failed')) return '查询执行失败'
  if (!ok && states.length) return '没有查回任何实体'
  return '还没有画出图谱'
})
const emptyGraphHint = computed(() => {
  if (state.value === 'running') return '每一步执行完，右栏会出现一行；全部结束后这里画出结果图。'
  const states = timeline.value.map(r => r.state)
  if (!states.some(s => s === 'ok' || s === 'truncated') && states.includes('denied')) {
    return '点开右栏那一步可以看到 gate 与原因。这**不是**"数据库里没有"——安全闸拒绝了执行。'
  }
  if (!states.some(s => s === 'ok' || s === 'truncated') && states.includes('failed')) {
    return '点开右栏那一步可以看到数据库返回的错误。换一种问法或缩小范围再试。'
  }
  return '成功执行了，但模型声明的映射没有产出节点。换一种问法、或者补一个起始实体再试。'
})

/* ── 流 ─────────────────────────────────────────────────────────────── */

function byId(id) {
  return timeline.value.find(r => r.step_id === id)
}

function ensureRow(id) {
  let row = byId(id)
  if (!row) {
    row = { step_id: id, state: 'queued', purpose: '', sql: '', params: {},
            verdict: null, delta: null }
    timeline.value.push(row)
  }
  return row
}

function handleEvent(evt) {
  if (!evt || !evt.event) return
  const d = evt.data || {}
  switch (evt.event) {
    case 'query_started':
      scope.value = d.scope || null
      requestId.value = d.request_id || ''
      clamped.value = d.clamped || null
      if (d.legend) legend.value = d.legend
      if (clamped.value && (clamped.value.depth || clamped.value.steps)) {
        runningNote.value = '预算被夹到上限：'
          + [clamped.value.depth ? '跳数' : '', clamped.value.steps ? '步数' : '']
            .filter(Boolean).join('、')
      }
      break
    case 'step_started':
      ensureRow(d.step_id)
      break
    case 'step_sql': {
      const row = ensureRow(d.step_id)
      row.purpose = d.purpose || row.purpose
      row.sql = d.sql || ''
      row.params = d.params || {}
      if (row.state === 'queued') row.state = 'running'
      break
    }
    case 'step_verdict': {
      const row = ensureRow(d.step_id)
      row.verdict = { gate: d.gate, code: d.code, message: d.message, hints: d.hints || [] }
      // 形状/跳数被拒的步不会再有 step_result 覆盖状态的话，至少先落成 denied。
      if (row.state === 'queued' || row.state === 'running') row.state = 'denied'
      break
    }
    case 'step_result': {
      const row = ensureRow(d.step_id)
      lastResultId = d.step_id
      Object.assign(row, {
        state: d.state, row_count: d.row_count, elapsed_ms: d.elapsed_ms,
        llm_ms: d.llm_ms, truncated: d.truncated, trimmed_count: d.trimmed_count,
        columns: d.columns || [], rows: d.rows || [],
        rls: d.rls || {}, cost_guard: d.cost_guard || {},
        purpose: row.purpose || '',
      })
      // 被拒的步也有 step_result ⇒ 原因以 verdict 为准，但状态以 result 为准。
      if (d.state === 'denied' && !row.verdict) {
        row.verdict = { gate: 'shape', code: 'denied', message: '被安全策略拒绝', hints: [] }
      }
      break
    }
    case 'graph_delta': {
      // 增量紧跟它那一步的 step_result（后端顺序如此）⇒ 挂到最后一行结果上。
      // 🔴 只用来在时间线上写「新增 N 点 / M 边」；图本身以 `done.graph` 为准
      //    （增量事件只有 id，没有节点详情，前端拼不出来也⛔ 不猜）。
      const row = byId(lastResultId)
      if (row && !row.delta) row.delta = d
      break
    }
    case 'done':
      applyDone(d)
      break
    default:
      break
  }
}

function applyDone(d) {
  termination.value = d.termination || null
  summary.value = d.summary || ''
  brief.value = d.brief || ''
  stats.value = d.stats || null
  if (d.graph) graph.value = d.graph
  negatives.value = Array.isArray(d.negatives) ? d.negatives : []
  // 🔴 三态：`evaluated === false` 是「没判」（执行器未配 / 被闸门拒 / 开关关），
  //    ⛔ 不能渲染成「0 个实体命中」—— 那会把「没查」读成「干净」。
  const lb = d.labels || {}
  labelDefs.value = Array.isArray(lb.defs) ? lb.defs : []
  labelsEvaluated.value = lb.evaluated !== false
  labelsNote.value = labelsEvaluated.value ? ''
    : ((lb.skipped || []).map(s => s.reason).filter(Boolean).join('；') || '本次未判标签')
  const byNode = {}
  for (const h of lb.hits || []) {
    if (!h || !h.node_id) continue
    ;(byNode[h.node_id] = byNode[h.node_id] || []).push(h)
  }
  labelHits.value = byNode
  // 重跑后旧勾选可能已经没有对应规则 ⇒ 只保留还在的定义。
  const keys = new Set(labelDefs.value.map(x => x.key))
  activeLabels.value = activeLabels.value.filter(k => keys.has(k))
  // 实体归一（E7）：三态同上 —— `evaluated=false` 是「没判」，⛔ 不是「0 个候选」。
  // 候选 id 由后端按 (节点对, 规则) 算稳定哈希 ⇒ 下次研判还能对上这次的判断。
  const mg = d.merges || {}
  mergeCandidates.value = Array.isArray(mg.candidates) ? mg.candidates : []
  mergeTruncated.value = Number(mg.truncated) || 0
  mergeEvaluated.value = mg.evaluated !== false
  mergeGuards.value = Array.isArray(mg.guards) ? mg.guards : []
  mergeSkipped.value = Array.isArray(mg.skipped) ? mg.skipped : []
  mergeNote.value = mergeEvaluated.value ? ''
    : (mergeSkipped.value.map(x => x.reason).filter(Boolean).join('；') || '本次未判实体归一')
  mergeDecisions.value = {}
  mergeActionErr.value = ''
  if (activeMerge.value && !mergeCandidates.value.some(m => m.id === activeMerge.value)) {
    activeMerge.value = ''
  }
  if (mergeCandidates.value.length) loadMergeDecisions()
  // 串并案（E6）：组 id 是后端按成员集合算的稳定哈希 ⇒ 重跑后成员的组会保持同一个 id；
  // 但如果成员变了，旧 id 就不再存在 ⇒ 聚焦要跟着收掉（⛔ 留着一个不存在的组 = 图全暗）。
  const cl = d.clusters || {}
  clusters.value = Array.isArray(cl.clusters) ? cl.clusters : []
  clustersTruncated.value = Number(cl.truncated) || 0
  /* 🆕 让「串并案」tab 拿到本会话最近一次运行的簇（结果图不落库 ⇒ 只在内存里）。
     ⛔ 别在这里顺手读决策：簇空/切换时那次读没有意义，交给专题屏自己按 id 拉。 */
  app.graphClusters = clusters.value.slice()
  app.graphClustersTruncated = clustersTruncated.value
  app.graphNodesById = Object.fromEntries(
    (graph.value.nodes || []).map(n => [n.id, { label: n.label || n.id, type: n.type || '' }]))
  // 🔴 资金链专题屏读这份边（含 `strength` 金额）；⛔ 只存本会话，不落库。
  app.graphEdges = (graph.value.edges || []).slice()
  app.graphRunInfo = { question: question.value || '', at: Date.now() }
  if (activeCluster.value && !clusters.value.some(c => c.id === activeCluster.value)) {
    activeCluster.value = ''
  }
  // 以 done.steps 为准补齐（晚连上、或某帧坏了都不至于缺行）。
  for (const s of d.steps || []) {
    const row = ensureRow(s.step_id)
    Object.assign(row, {
      state: s.state, purpose: s.purpose || row.purpose, sql: s.sql || row.sql,
      row_count: s.row_count, elapsed_ms: s.elapsed_ms, llm_ms: s.llm_ms,
      truncated: s.truncated, trimmed_count: s.trimmed_count,
      columns: s.columns || row.columns || [], rows: s.rows || row.rows || [],
      rls: s.rls || {}, cost_guard: s.cost_guard || {},
      // 🔴 `intent` / 两个推进位都从 done 补齐：实时帧里没带时（晚连上/重放）
      //    导出包会缺列而**不报错**；0 行 + intent 的「已查无」也靠它。
      intent: s.intent || row.intent || '',
      advanced: s.advanced, advances_depth: s.advances_depth,
      // 失败归因（E4）：只在 `done.steps` 里有；实时帧没有 ⇒ 保留空串（不显示）。
      cause: s.cause || row.cause || '', cause_detail: s.cause_detail || row.cause_detail || '',
    })
    if (!row.verdict && s.state === 'denied' && s.gate) {
      row.verdict = { gate: s.gate, code: s.code, message: s.message || '', hints: s.hints || [] }
    }
  }
  state.value = 'done'
  runningNote.value = ''
  // 台账是**跑完才写**的（服务端在 done 帧写入）⇒ 打开着就顺手刷新一次。
  if (runsOpen.value) loadRuns()
  nextTick(drawGraph)
}

/* 画布规格全在 `lib/entity-graph-option.js`（研判图谱页与对话内嵌卡**共用一份**）：
   颜色档 / 边标签规则 / 圆按跳数递减 / 多组时补虚根 / 悬浮提示。这里只做三件事：
   把 ref 摊成值、把结果写回界面状态、交给 `mountGraph` 挂载。
   🔴 ⛔ 在页面里再抄一份画法 —— 两份图都"能画出来"，但口径会静默分叉。 */
function drawGraph() {
  if (!graphEl.value) return
  const r = buildGraphOption({
    graph: graph.value, legend: legend.value,
    selected: selected.value, hitSteps: hitSteps.value,
    showIsolated: showIsolated.value, renderAll: renderAll.value,
    maxDrawn: MAX_DRAWN,
    labelHits: labelHits.value, activeLabels: activeLabels.value,
    clusters: clusters.value, activeCluster: activeCluster.value,
    merges: mergeCandidates.value, activeMerge: activeMerge.value,
    timeWindow: timeWindow.value,
  })
  drawnCount.value = r.drawnCount
  hiddenCount.value = r.hiddenCount
  timeStats.value = r.timeStats
  hasRoot.value = r.hasRoot
  hasLayer.value = r.hasLayer
  mountGraph(graphEl.value, r.option, onGraphPick)
}

// 三个开关只影响画法（0 度是否显示 / 是否画全量 / 按标签聚焦）⇒ 切了就重画，⛔ 等下一次跑。
watch([showIsolated, renderAll, activeLabels, activeCluster, activeMerge],
  () => { if (graphEl.value) drawGraph() })

function onGraphPick(p) {
  // 点图 = 换焦点：查找高亮先收掉，⛔ 让两种"亮"叠在一起分不清哪个是哪个。
  if (findNote.value) clearFind()
  const data = (p && p.data) || {}
  // 🔴 根是脚手架：点它不展开、不清空已选步骤（它没有 provenance，也没有来源行）。
  if (data._virtual) return
  // 🆕 A8：实体点（不是边 —— 边带 source/target）先记下「已选」，供「以它为起点」。
  const isNode = data.id != null && data.source === undefined && data.target === undefined
  if (isNode) {
    focusNode.value = {
      id: String(data.id),
      label: String(data.name || data.id),
      type: String(data._type || ''),
    }
    // 路径模式：点图只选端点，⛔ 不打开步骤详情（否则左右两件事一起跳，用户跟不住）。
    if (pathMode.value) {
      const id = String(data.id)
      const picks = pathPicks.value.filter(x => x !== id)
      picks.push(id)
      pathPicks.value = picks.slice(-2)
      drawer.value = 0
      nextTick(applyPath)
      return
    }
  }
  const prov = data._prov || []
  const steps = prov.map(x => Number(x.step_id) || 0).filter(x => x > 0)
  if (!steps.length) {
    hitSteps.value = []
    pickedRefs.value = []
    return
  }
  // 🔴 双向：点图上的点/边 ⇒ 右栏那几步高亮（可能不止一步：合并过的节点有多条 provenance）。
  hitSteps.value = Array.from(new Set(steps))
  const first = hitSteps.value[0]
  selected.value = first
  // 点图上的点/边 ⇒ 详情直接开到它最早那一步：那里能**高亮具体行**。
  pickedRefs.value = prov.map(x => ({ step_id: Number(x.step_id) || 0, row_ref: x.row_ref }))
  drawer.value = first
  nextTick(drawGraph)
}

/** 取消聚焦：回到「全部一样亮」的初始状态（选中步 / 图上高亮 / 详情栏一起收）。
    🔴 关详情按钮**不走这里**（它只收详情栏、保留高亮）——两者是不同的动作。 */
function clearFocus() {
  if (findNote.value) clearFind()
  selected.value = 0
  hitSteps.value = []
  pickedRefs.value = []
  drawer.value = 0
  if (pathPicks.value.length) {
    pathPicks.value = []
    graphClearFind(graphEl.value)
  }
  if (graphEl.value) nextTick(drawGraph)
}

/* 🆕 A8 · ① 从节点继续：把选中的实体预填成下一次的起点。
   🔴 只预填、⛔ 不自动开跑 —— 点一下图就花一次模型调用不可接受（与 `graphPrefill` 同一条纪律）。
   🔴 种子是「类型 + 值」两条：ECharts 点上的 `_type` 就是词表里的实体类型键；
      拿不到类型时**明说**不能当起点，⛔ 用 label 顶上去（那会查出一张空图且不报错）。 */
function continueFromNode() {
  const n = focusNode.value
  if (!n) return
  if (!n.id || !n.type) {
    toolNote.value = '这个点没有实体类型，不能当起点（种子要「类型 + 值」两条）'
    return
  }
  // 🔴 图上带的是**归一化节点 id**（`suspect:1` / `phone:136…`）；种子要的是**原始值**。
  //    原样喂回去，服务端会再归一一次 ⇒ `suspect:suspect:1`，起点静默不存在（跑出空图也不报错）。
  const prefix = n.type + ':'
  const rawId = n.id.startsWith(prefix) ? n.id.slice(prefix.length) : n.id
  seeds.value = [{ type: n.type, id: rawId || n.id }]
  if (!question.value.trim()) {
    question.value = '以「' + n.label + '」为中心，展开它直接相关的人和物'
  }
  toolNote.value = '已把起点设为「' + n.label + '」；问题可直接改，再点「开始研判」'
  focusNode.value = null
}

/* 🆕 A8 · ② 当前图内路径：只在**这一张结果图**上做无向 BFS。
   🔴 口径必须说死：找不到 ≠ 数据库里没有这条路 —— 结果图只是模型这轮取到的子图。
   ⛔ 不发新请求、不查库：那需要另做一个「路径查询」后端能力，本批不含。 */
const pathResult = computed(() => {
  const picks = pathPicks.value
  if (picks.length < 2) return null
  const nodes = graph.value.nodes || []
  const known = new Set(nodes.map(n => n.id))
  const a = String(picks[0])
  const b = String(picks[1])
  if (!known.has(a) || !known.has(b)) return { ok: false, nodes: [], edges: [] }
  const adj = new Map()
  const edgeList = [...(graph.value.edges || []), ...(graph.value.custom_edges || [])]
  for (const e of edgeList) {
    if (!e || e.source === e.target) continue
    if (!adj.has(e.source)) adj.set(e.source, [])
    if (!adj.has(e.target)) adj.set(e.target, [])
    adj.get(e.source).push({ to: e.target, e })
    adj.get(e.target).push({ to: e.source, e })
  }
  // 🔴 **无向** BFS：转账/通话的方向不决定「这两个人能不能连上」。
  //    按方向搜会把 A→B 的反向路径判成不连通，而界面上看着只是"没有路径"。
  const prev = new Map([[a, null]])
  const queue = [a]
  for (let i = 0; i < queue.length && !prev.has(b); i++) {
    for (const st of adj.get(queue[i]) || []) {
      if (prev.has(st.to)) continue
      prev.set(st.to, { from: queue[i], e: st.e })
      queue.push(st.to)
    }
  }
  if (!prev.has(b)) return { ok: false, nodes: [], edges: [] }
  const ids = [b]
  const edges = []
  let cur = b
  while (cur !== a) {
    const step = prev.get(cur)
    if (!step) break
    edges.unshift(step.e)
    ids.unshift(step.from)
    cur = step.from
  }
  return { ok: true, nodes: ids, edges }
})

const pathNote = computed(() => {
  if (!pathMode.value) return ''
  if (pathPicks.value.length === 0) return '路径模式：点两个实体，在当前结果图里找最短关系链（⛔ 不查数据库）。'
  if (pathPicks.value.length === 1) return '再点一个实体作为终点。'
  const r = pathResult.value
  if (r && !r.ok) return '这两个点在当前结果图里不连通 —— ⛔ 不代表数据库里没有路径。'
  return ''
})

const pathChain = computed(() => {
  const r = pathResult.value
  if (!r || !r.ok || !r.nodes.length) return ''
  const parts = []
  r.nodes.forEach((id, i) => {
    parts.push(nodeLabel(id))
    if (i < r.edges.length) parts.push('—' + edgeKindLabel(r.edges[i].kind) + '—')
  })
  return parts.join(' ')
})

function applyPath() {
  const r = pathResult.value
  if (!r || !r.ok) {
    graphClearFind(graphEl.value)
    return
  }
  graphHighlightIds(graphEl.value, r.nodes)
}

function togglePathMode() {
  pathMode.value = !pathMode.value
  pathPicks.value = []
  if (findNote.value) clearFind()
  graphClearFind(graphEl.value)
}

function clearPath() {
  pathPicks.value = []
  graphClearFind(graphEl.value)
}

watch(pathPicks, () => nextTick(applyPath))

/* ── 🆕 A2 时间维度（2026-11-22）──────────────────────────────────────────
   时间只在**边上**（`attrs.first_t/last_t`，后端对同一对关系取 min/max）。
   🔴 窗口按「区间重叠」粗筛：完全在窗外的变暗，**跨窗的仍保留** ——
   边上没有逐笔明细，⛔ 不能说"窗口内一定发生过"。⛔ 没时间的边永不变暗。 */
const timeBounds = computed(() => graphTimeBounds(graph.value))
const ymd = ms => {
  const d = new Date(ms)
  const p = n => String(n).padStart(2, '0')
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate())
}
const timeMin = computed(() => (timeBounds.value ? ymd(timeBounds.value.lo) : ''))
const timeMax = computed(() => (timeBounds.value ? ymd(timeBounds.value.hi) : ''))
const timeWindow = computed(() => {
  if (!timeMode.value || !timeLo.value || !timeHi.value) return null
  const lo = Date.parse(timeLo.value + 'T00:00:00')
  const hi = Date.parse(timeHi.value + 'T23:59:59')
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || lo > hi) return null
  return { lo, hi }
})
const timeNote = computed(() => {
  if (!timeMode.value) return ''
  if (!timeBounds.value) return '这批关系不带时间信息（边上没有「首次 / 最近」）—— 时间窗不适用。'
  if (!timeWindow.value) return '起止日期不完整，或起点晚于终点 ⇒ 暂不筛。'
  const st = timeStats.value || { inside: 0, crossing: 0, outside: 0, untimed: 0 }
  // 🔴 计数只覆盖**已画出的边**（大图默认只画 120 点）⇒ 标题里写明，⛔ 让它读成全量。
  return `已画出的边：窗内 ${st.inside} 条 · 跨窗 ${st.crossing} 条 · 窗外 ${st.outside} 条（变暗）`
    + ` · 无时间 ${st.untimed} 条（始终显示）`
})

function resetTimeRange() {
  timeLo.value = timeMin.value
  timeHi.value = timeMax.value
}

function toggleTimeMode() {
  timeMode.value = !timeMode.value
  if (timeMode.value) resetTimeRange()
  nextTick(drawGraph)
}

function clearTime() {
  timeMode.value = false
  timeLo.value = ''
  timeHi.value = ''
  timeStats.value = null
  nextTick(drawGraph)
}

// 只改透明度（⛔ 不动 nodes/links 名单）⇒ `graphSig` 不变，力导向不重排。
watch([timeMode, timeLo, timeHi], () => { if (graphEl.value) drawGraph() })

/** 负证据行点一下 = 选中该步（详情栏同步打开）。 */
function pickStep(id) {
  const row = byId(id)
  if (row) pick(row)
}

function pick(row) {
  if (findNote.value) clearFind()
  selected.value = row.step_id
  hitSteps.value = []
  pickedRefs.value = []
  drawer.value = drawer.value === row.step_id ? 0 : row.step_id
  if (graph.value.nodes.length) nextTick(drawGraph)
}

/* ── 运行台账（E8） ─────────────────────────────────────────────────── */

const retentionText = computed(() => (
  retentionDays.value > 0 ? `保留 ${retentionDays.value} 天` : '长期保留'
))
const runStateText = r => (r.primary_cause
  ? causeLabel(r.primary_cause)
  : (r.termination === 'complete' ? '完成' : reasonLabel(r.termination || '')))
const runStateClass = r => (r.primary_cause ? 'bad'
  : (r.termination === 'complete' ? 'ok' : 'warn'))
const fmtRunMs = ms => {
  const v = Number(ms) || 0
  return v >= 10000 ? `${(v / 1000).toFixed(1)} s` : `${v} ms`
}
const fmtRunTime = iso => {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso.slice(0, 16).replace('T', ' ')
  const p = n => String(n).padStart(2, '0')
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}
async function loadRuns() {
  if (runsLoading.value) return
  runsLoading.value = true
  runsErr.value = ''
  try {
    const r = await fetch('/api/v1/entity-graph/runs?limit=50', { credentials: 'include' })
    if (r.status === 401) { app.forceLogin(); return }
    if (!r.ok) { runsErr.value = '读取失败（HTTP ' + r.status + '）'; return }
    const j = await r.json()
    runs.value = Array.isArray(j.items) ? j.items : []
    runsTotal.value = Number(j.total) || 0
    runsEnabled.value = j.enabled !== false
    retentionDays.value = Number(j.retention_days) || 0
  } catch (e) {
    runsErr.value = '读取失败：' + ((e && e.message) || e)
  } finally {
    runsLoading.value = false
  }
}
function toggleRuns() {
  runsOpen.value = !runsOpen.value
  if (runsOpen.value) loadRuns()
}

/* 🔴 开屏先取一次图例：早先图例只随 `query_started` 下发 ⇒ 「起始实体」的类型下拉
   在第一次跑完之前是空的（界面写着"可空"，实际是"没有可选项"），且 ⛔ 不报错。
   取不到就保持空 —— 运行一开始 `query_started` 还会再下发一次，⛔ 拿空表盖掉已有图例。 */
async function loadLegend() {
  try {
    const r = await fetch('/api/v1/entity-graph/legend', { credentials: 'include' })
    if (r.status === 401) { app.forceLogin(); return }
    if (!r.ok) return
    const j = await r.json()
    if (j && Array.isArray(j.nodes) && j.nodes.length) legend.value = j
  } catch (e) { /* 静默：图例只影响下拉的选项，不影响已跑出的图 */ }
}
onMounted(loadLegend)

/* ── 发起与中止 ─────────────────────────────────────────────────────── */

function seedPayload() {
  return seeds.value
    .map(s => ({ type: s.type, id: (s.id || '').trim() }))
    .filter(s => s.id)
}

async function run() {
  const q = question.value.trim()
  if (!q || state.value === 'running') return
  state.value = 'running'
  err.value = ''
  timeline.value = []
  negatives.value = []
  graph.value = emptyGraph()
  legend.value = { nodes: [], edges: [] }
  // 标签跟着上一次结果走：新一次开跑先清空（⛔ 别让上一轮的高频号码留在新图上）。
  labelDefs.value = []
  labelHits.value = {}
  labelsEvaluated.value = true
  labelsNote.value = ''
  activeLabels.value = []
  // 串并案跟着上一次结果走：新一次开跑先清空（⛔ 别让上一轮的组留在新图上）。
  clusters.value = []
  clustersTruncated.value = 0
  activeCluster.value = ''
  // 专题屏跟着上一次结果走：新一次开跑先清空 + 清掉「跑过」的标记（否则空态判错）。
  app.graphClusters = []
  app.graphClustersTruncated = 0
  app.graphNodesById = {}
  app.graphEdges = []
  app.graphRunInfo = null
  // 实体归一跟着上一次结果走：新一次开跑先清空（⛔ 别让上一轮的候选留在新图上）。
  mergeCandidates.value = []
  mergeTruncated.value = 0
  mergeEvaluated.value = true
  mergeNote.value = ''
  mergeGuards.value = []
  mergeSkipped.value = []
  mergeDecisions.value = {}
  activeMerge.value = ''
  mergeBusy.value = ''
  mergeActionErr.value = ''
  summary.value = ''
  brief.value = ''
  requestId.value = ''
  termination.value = null
  stats.value = null
  scope.value = null
  clamped.value = null
  selected.value = 0
  hitSteps.value = []
  pickedRefs.value = []
  drawer.value = 0
  renderAll.value = false
  drawnCount.value = 0
  hiddenCount.value = 0
  hasRoot.value = false
  hasLayer.value = false
  runningNote.value = ''
  findQ.value = ''
  findNote.value = ''
  toolNote.value = ''
  // 🆕 A8：路径与「已选实体」都是**上一张图**的东西，换图必须清（否则旧路径静默画在新图上）。
  focusNode.value = null
  pathPicks.value = []
  lastResultId = 0
  // 🆕 A2：时间窗同理 —— 旧窗口套在新图上，会把新边静默变暗成「窗外」。
  timeMode.value = false
  timeLo.value = ''
  timeHi.value = ''
  timeStats.value = null

  abortCtl = new AbortController()
  try {
    const resp = await fetch('/api/v1/entity-graph/query', {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        question: q,
        seeds: seedPayload(),
        depth: depth.value === '' ? null : Number(depth.value),
        steps: steps.value === '' ? null : Number(steps.value),
      }),
      signal: abortCtl.signal,
    })
    /* 🔴 与 ChatView 同一条 401 口径：走 app.forceLogin()，⛔ 停在页面上读一句 HTTP 401。 */
    if (resp.status === 401) { app.forceLogin(); return }
    if (!resp.ok) {
      let detail = ''
      try { const ej = await resp.json(); detail = ej.detail || ej.error || '' } catch (e) { /* 非 JSON */ }
      err.value = detail || ('请求失败（HTTP ' + resp.status + '）')
      state.value = 'error'
      return
    }
    if (!resp.body) { err.value = '浏览器不支持流式响应。'; state.value = 'error'; return }

    const reader = resp.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line.startsWith('data: ')) continue
        try { handleEvent(JSON.parse(line.slice(6))) } catch (e) { /* 单帧坏不致命 */ }
      }
    }
    // 流断了但没收到 done：如实说，⛔ 把半张图当成"完成"。
    if (state.value === 'running') {
      state.value = 'done'
      termination.value = { reason: 'cancelled', message: '连接已断开，没有收到终止帧' }
    }
  } catch (e) {
    if (e && e.name === 'AbortError') {
      state.value = 'done'
      termination.value = { reason: 'cancelled', message: '你点了停止' }
    } else {
      err.value = '请求失败：' + ((e && e.message) || e)
      state.value = 'error'
    }
  } finally {
    abortCtl = null
    if (state.value === 'done' || state.value === 'error') nextTick(drawGraph)
  }
}

function stop() {
  if (abortCtl) abortCtl.abort()
  runningNote.value = '正在停止…'
}

/* 证据包：把屏上这份 `done` **原样**组成请求体（stats/counts 不重算）。
   🔴 `steps` 用时间线上的行：它们就是 `step_result` 逐帧落下来的同一批字段；
   包里的步骤表因此与右侧过程栏看得见的东西一致。 */
async function exportPack() {
  if (exporting.value) return
  exporting.value = true
  exportErr.value = ''
  try {
    const payload = {
      termination: termination.value || {},
      stats: stats.value || {},
      truncated: graph.value.truncated || {},
      graph: graph.value,
      // 只带步骤表真正要的那几列：时间线上的 `rows` / `columns` 是抽屉里的明细，
      // 进包只会把载荷撑大，而且 `steps.csv` 根本不写它们。
      steps: timeline.value.map(r => ({
        step_id: r.step_id, state: r.state, purpose: r.purpose || '',
        // 🔴 负证据在包里要能对回「当时想查什么」（`steps.csv` 的 intent 列）。
        intent: r.intent || '',
        sql: r.sql || '',
        row_count: r.row_count, elapsed_ms: r.elapsed_ms, llm_ms: r.llm_ms,
        advanced: r.advanced, advances_depth: r.advances_depth,
        gate: (r.verdict && r.verdict.gate) || '', code: (r.verdict && r.verdict.code) || '',
      })),
      negatives: negatives.value,
      brief: brief.value || '',
      summary: summary.value || '',
      scope: scope.value || null,
    }
    const r = await exportEvidence(payload)
    if (r.status === 401) { app.forceLogin(); return }
    if (!r.ok) exportErr.value = '导出失败：' + (r.detail || '未知原因')
  } finally {
    exporting.value = false
  }
}

// 取证摘要 = 后端 `done.brief` 原文；文件名带 request_id，便于与审计对账。
function downloadBrief() {
  if (!brief.value) return
  const stamp = requestId.value || new Date().toISOString().slice(0, 19).replace(/[:T]/g, '')
  const blob = new Blob([brief.value], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = '研判摘要-' + stamp + '.md'
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

onBeforeUnmount(() => {
  if (abortCtl) abortCtl.abort()
  if (graphEl.value) disposeGraph(graphEl.value)
})
</script>
