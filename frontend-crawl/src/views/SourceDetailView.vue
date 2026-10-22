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
    <!-- 「恢复采集」失败就地落位（按钮在运行状态卡内，卡片是 flex 行，故红条挂在卡外下方） -->
    <InlineErr :msg="headErr.err" @close="headErr.clear" />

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
        <!-- 已归属源：传输键在源级被剥离（源级 fetch 里根本没有），下面几行读的是站点档回显值 -->
        <div v-if="siteDriven" class="field-note" style="font-size:11.5px;color:var(--c-hint);margin:-4px 0 9px">
          <span v-html="app.icons.lock" style="opacity:.7;margin-right:4px;vertical-align:-2px"></span>
          限速/超时/重试/代理/渲染/TLS 兼容随所属站点档案，此处只读——改动请到站点档案「访问风控」；Cookies / 登录等会话凭据仍属本源。
        </div>
        <div class="kv"><span class="kv-k">限速</span><span class="kv-v">{{ tpRate }}</span></div>
        <div class="kv"><span class="kv-k">超时</span><span class="kv-v">{{ tpTimeout }}</span></div>
        <div class="kv"><span class="kv-k">重试</span><span class="kv-v">{{ tpRetry }}</span></div>
        <div class="kv"><span class="kv-k">代理池</span><span class="kv-v">{{ siteDriven ? '随站点（凭据不回显）' : (arr(fetch.proxies) || '—') }}</span></div>
        <div class="kv"><span class="kv-k">静态代理</span><span class="kv-v mono">{{ siteDriven ? '随站点（凭据不回显）' : (fetch.proxy || '—') }}</span></div>
        <div class="kv"><span class="kv-k">JS 渲染</span><span class="kv-v">{{ tpRender }}</span></div>
        <div class="kv"><span class="kv-k">兼容旧版 TLS</span><span class="kv-v">{{ tpLegacyTls }}</span></div>
        <div class="kv"><span class="kv-k">Cookie 注入</span><span class="kv-v">{{ cookieKeys }}</span></div>
        <div class="kv"><span class="kv-k">表单登录</span><span class="kv-v">{{ loginInfo }}</span></div>
      </div>

      <!-- 解析：显示**运行时实际生效**的值（v0.55）。归属源生效值来自站点台账、装配源来自
           parse_rules，源级 parse 只是快照 —— 直读 srcParse 会显示「不是真正跑的」选择器。
           只读页，改动入口仍在源表单/站点档案；与上方「抓取与反爬」的站点回显同一范式。 -->
      <div class="card detail-sec">
        <div class="ds-title">解析</div>

        <div v-if="rtParse.mode === 'site'" class="field-note" style="font-size:11.5px;color:var(--c-hint);margin:-4px 0 9px">
          <span v-html="app.icons.lock" style="opacity:.7;margin-right:4px;vertical-align:-2px"></span>
          <template v-if="rtFromSite || rtRules.length">本卡显示<strong>运行时实际生效</strong>的解析，随所属站点档案「{{ rtParse.site }}」，此处只读——改动请到站点档案「解析默认 / 入口链接独立解析」。</template>
          <template v-else>所属站点「{{ rtParse.site }}」未声明解析默认，本卡全部按<strong>源级配置</strong>生效。</template>
        </div>
        <div v-else-if="rtParse.mode === 'ledger'" class="field-note" style="font-size:11.5px;color:var(--c-hint);margin:-4px 0 9px">
          <span v-html="app.icons.link" style="opacity:.7;margin-right:4px;vertical-align:-2px"></span>
          装配源：解析按<strong>种子域名</strong>逐站取站点档案的解析默认（站点改了即时同步）；未列出的键按源级配置。
        </div>
        <div v-else-if="rtDangling" class="field-note" style="font-size:11.5px;color:var(--c-hint);margin:-4px 0 9px">
          <span v-html="app.icons.alert" style="opacity:.7;margin-right:4px;vertical-align:-2px"></span>
          所属站点已不存在（悬链），按无归属运行，本卡为源级配置。
        </div>

        <!-- 规则块（引擎口径 = base ∪ rule.parse，故只列规则声明的键）：
             装配源 = 按域名分组的站点解析默认；归属源 = 按入口链接的独立解析（v0.58） -->
        <template v-if="rtRules.length">
          <div v-for="(g, i) in rtRules" :key="i" class="rt-rule">
            <div class="rt-rule-head">
              <span v-html="app.icons.link" style="opacity:.65"></span>{{ rtRuleHead(g) }}
            </div>
            <div v-if="!g.rows.length" class="rt-empty">该{{ g.kind === 'url' ? '入口链接' : '站' }}在站点档案里未配置解析键。</div>
            <div v-for="r in g.rows" :key="r.key" class="kv">
              <span class="kv-k">{{ r.label }}</span><span class="kv-v mono">{{ r.display }}</span>
            </div>
          </div>
        </template>
        <div v-else-if="rtParse.mode === 'ledger'" class="rt-empty">未命中任何站点规则，当前全部按源级配置生效。</div>

        <!-- 归属源 / 手配源：生效值逐行 + 出处；被站点覆盖的键标出源级那个值不生效 -->
        <template v-if="rtParse.mode !== 'ledger'">
          <div v-if="!rtRows.length" class="rt-empty">该源未声明任何解析配置（走引擎默认解析）。</div>
          <div v-for="r in rtRows" :key="r.key" class="kv rt-row">
            <span class="kv-k">{{ r.label }}</span>
            <span class="kv-v mono">
              {{ r.display || '—' }}<span v-if="r.from" class="rt-from">{{ r.from }}</span>
              <span v-if="r.overridden" class="rt-bad">源级此处填的「{{ r.mine || '（空）' }}」运行时<strong>不生效</strong></span>
            </span>
          </div>
        </template>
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
          <div class="kv"><span class="kv-k">落库目标表</span><span class="kv-v mono">{{ output.target_table || ('（自动：' + autoTable + '）') }}</span></div>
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
        <InlineErr :msg="incrErr.err" @close="incrErr.clear" />
      </div>

      <!-- 下游联动（爬虫 → 提取）：状态与原因全部来自后端，⛔ 前端不另造文案。
           面板与配置向导第 ⑦ 步共用 HandoffPanel —— 两处各写一套必然漂移。 -->
      <div class="card detail-sec handoff-card">
        <div class="ds-title">下游联动
          <span v-if="ho.consumers.length" class="count">{{ ho.consumers.length }}</span>
        </div>
        <HandoffPanel :source-id="props.id" :source-runnable="sourceBindable" :manage="false"
                      @edit="$emit('edit', src)"
                      :source-name="src?.name || ''"
                      :target-table="src?.output?.target_table || ''"
                      :output-mode="src?.output?.mode || 'db'" />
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
        <button class="btn btn-ghost btn-sm" :disabled="busyVersions" @click="loadVersions"><span v-if="busyVersions" class="spinner"></span><span v-else v-html="app.icons.reload"></span> 刷新</button>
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
        <!-- 版本「恢复」失败就地落位（文案自带 #版本号，行内表格无槽位，挂卡底即可定位） -->
        <InlineErr :msg="verErr.err" @close="verErr.clear" />
      </div>
    </section>

    <!-- 本源任务历史 -->
    <section class="sec mt-6">
      <div class="sec-head">
        <h3>任务历史 <span class="count">{{ sourceRuns.length }}</span></h3>
        <span class="hint">该源每次执行 = 手动任务 ∪ 持续任务各定时轮次（持续任务不逐轮新起 crawl_runs 行，此处按轮次展开）</span>
        <div class="spacer"></div>
        <button class="btn btn-ghost btn-sm" :disabled="busyRuns" @click="loadRuns"><span v-if="busyRuns" class="spinner"></span><span v-else v-html="app.icons.reload"></span> 刷新</button>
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
              <template v-for="r in sourceRuns" :key="(r.round_of ? 'o' : 'n') + r.id">
              <tr class="row-link" @click="goTasks">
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
                <!-- 运行中的实时进度：值与 /crawl/tasks 的 `_live_overlay` 同源，由本页心跳 2s 刷；
                     :key 随数值变化重建节点以重放跳动动画（.live-num，与任务历史同款） -->
                <td class="mono-num"><span :key="r.status === 'running' ? 'f' + r.fetched : 'f'" :class="{ 'live-num': r.status === 'running' }">{{ r.fetched }}</span></td>
                <td class="mono-num"><span :key="r.status === 'running' ? 'p' + r.produced : 'p'" :class="[r.produced === 0 && r.status !== 'running' ? 'zero' : '', { 'live-num': r.status === 'running' }]">{{ r.produced }}</span></td>
                <td>
                  <button v-if="r.target_table" class="table-link mono" :title="'在 NL2SQL 中查询 ' + r.target_table" @click.stop="openInNl2sql(r.target_table)">
                    <span v-html="app.icons.link" style="opacity:.65"></span>{{ r.target_table }}
                  </button>
                  <span v-else class="muted mono">—</span>
                </td>
                <td class="muted err" :title="errText(r)">{{ errText(r) }}</td>
                <td class="ops" @click.stop>
                  <!-- 下游联动：展开这趟 run 的回执（一次 GET，不逐行拉）。无消费方时不显示 -->
                  <button v-if="ho.consumers.length" class="icon-btn"
                          :title="downstreamOpen(r) ? '收起下游联动' : '查看这趟的下游联动'"
                          aria-label="下游联动" @click="toggleDownstream(r)">
                    <span v-html="app.icons.link"></span>
                  </button>
                  <!-- 终止：**点击即发、无确认框**（用户 2026-09-10）；不可逆说明从原弹窗移进 title。
                       受理后转 spinner「终止已受理」，由本页心跳把行刷到 cancelled 后自动复位。 -->
                  <button v-if="r.status === 'running'" class="icon-btn hover-red op-stop"
                          :class="{ 'is-stopping': isStopping(r) }"
                          :title="isStopping(r) ? '终止已受理：引擎在页面边界收手' : '终止任务（本轮立即收手，已抓部分照常保留；终止不可逆）'"
                          :aria-label="isStopping(r) ? '终止已受理' : '终止任务'"
                          :disabled="busyStop.has(r.id) || isStopping(r)" @click="stopTask(r)">
                    <span v-if="busyStop.has(r.id) || isStopping(r)" class="spinner"></span><span v-else v-html="app.icons.stop"></span>
                  </button>
                  <!-- 暂停：仅非持续任务（持续父行会被下一 tick 刷回 running，后端 409）；账本轮亦排除。
                       无确认框、点击即发；"pausing" 只是已受理，故 spinner +「暂停已受理」等行落到 paused。 -->
                  <button v-if="r.status === 'running' && !r.continuous && !isRound(r)" class="icon-btn op-pause"
                          :class="{ 'is-pausing': isPausing(r) }"
                          :title="isPausing(r) ? '暂停已受理（引擎到页边界才收手）' : '暂停任务（本轮优雅收手，已抓部分保留；之后可点「继续」再抓一次）'" aria-label="暂停任务"
                          :disabled="isPausing(r)" @click="pauseTask(r)">
                    <span v-if="isPausing(r)" class="spinner"></span><span v-else v-html="app.icons.pause"></span>
                  </button>
                  <!-- 继续：轻量语义 = 对该源重新发起一次采集（非游标续跑）。title 走 store.resumeTip
                       （任务历史 / 任务详情抽屉 / 本页三处入口共用一份文案，勿再本地拼）。 -->
                  <button v-if="r.status === 'paused'" class="icon-btn"
                          :title="store.resumeTip(r)"
                          aria-label="继续抓取" :disabled="busyRetry.has(r.id)" @click="resumeTask(r)">
                    <span v-if="busyRetry.has(r.id)" class="spinner"></span><span v-else v-html="app.icons.play"></span>
                  </button>
                  <button v-if="needsDelivery(r) && store.canEdit && !isRound(r)" class="icon-btn hover-green" title="推送落库 / 导出（未落库任务投放；持续任务请到任务历史对单行父记录操作）" aria-label="推送落库" @click="deliverTask = opRun(r)">
                    <span v-html="app.icons.database" style="opacity:.85"></span>
                  </button>
                  <button v-if="exportable(r)" class="icon-btn" :title="isRound(r) ? '导出该持续任务整份累积 CSV（' + (r.rounds || 0) + ' 轮合并）' : '导出结果 CSV'" aria-label="导出结果 CSV" :disabled="busyCsv.has(r.id)" @click="downloadCsv(r)">
                    <span v-if="busyCsv.has(r.id)" class="spinner"></span><span v-else v-html="app.icons.download"></span>
                  </button>
                </td>
              </tr>
              <!-- 这趟 run 的下游回执（展开行；状态原样来自后端） -->
              <tr v-if="downstreamOpen(r)" class="handoff-drill">
                <td colspan="8">
                  <div v-if="downstream.loading" class="muted">加载中…</div>
                  <div v-else-if="downstream.error" class="handoff-err">{{ downstream.error }}</div>
                  <div v-else-if="!downstream.rows.length" class="muted handoff-none">
                    这趟没有下游回执（未产生真·新增行、无快照，或当时还没有消费方）。
                  </div>
                  <template v-else>
                    <div v-for="h in downstream.rows" :key="h.id" class="handoff-line">
                      <span class="handoff-st" :class="'st-' + h.status">{{ hoStatus(h.status) }}</span>
                      <span class="mono">{{ h.created_at || '—' }}</span>
                      <span>{{ h.extraction_task_name || h.extraction_task_id }}</span>
                      <span>{{ h.rows_new }} 新增</span>
                      <span class="muted handoff-reason" :title="h.reason">{{ h.reason || '' }}</span>
                      <button v-if="store.canReplay && canReplayRow(h)" class="btn btn-ghost btn-sm"
                              @click="doReplay(h, true)">重放</button>
                    </div>
                  </template>
                </td>
              </tr>
              </template>
              <tr v-if="!sourceRuns.length">
                <td colspan="8" class="empty-state empty-cell">暂无任务记录 —— 触发「立即抓取」或定时任务后持久化到这里</td>
              </tr>
            </tbody>
          </table>
        </div>
        <!-- 任务行「终止/暂停/继续/导出」失败就地落位（行内表格无槽位，且这些动作一次只跑一个，
             单槽位不串行；文案自带动作名，足以定位是哪一下没成） -->
        <InlineErr :msg="runErr.err" @close="runErr.clear" />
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
import { ref, reactive, computed, watch, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, STATUS_LABEL, TYPE_LABEL, canExportRun, needsDelivery } from '../stores/sources.js'
import { useUiStore } from '../stores/ui.js'
import { useConfirmStore } from '../stores/confirm.js'
import { statusPill } from '../utils/style.js'
import { useArmConfirm } from '../utils/arm.js'
import { useActionError } from '../utils/actionError.js'
import { saveBlob } from '../utils/download.js'
import TaskDeliverModal from '../components/TaskDeliverModal.vue'
import InlineErr from '../components/InlineErr.vue'
import HandoffPanel from '../components/HandoffPanel.vue'
import { hoStatus, canReplayRow } from '../utils/handoff.js'
import { go } from '../router.js'
import { runtimeParseRows, runtimeRuleRows } from '../utils/parseProfile.js'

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
const pausing = reactive(new Set())   // 已受理暂停的 run_id（后端"pausing"只是受理，行仍 running）
const stopping = reactive(new Set())  // 已受理终止的 run_id（同理：页边界才收手）
const busyCsv = reactive(new Set())
const busyRetry = reactive(new Set())

/* 动作失败就地落位（v0.56）：本页 7 处动作失败原先一律弹全局 toast，提示飘在屏幕右下角、
   说明不了是哪张卡失败的。这里按**卡片**给四个槽位 —— 详情页卡片本身就是天然容器：
   head=运行状态卡（恢复采集）· incr=增量基线 · ver=版本快照 · run=任务历史。 */
const headErr = useActionError()
const incrErr = useActionError()
const verErr = useActionError()
const runErr = useActionError()

async function runNow() {
  busyRun.value = true
  try { await store.runSource(src.value.id) } finally { busyRun.value = false }
  loadDetail()  // 跑完基线可能已累积，刷新「已见 N 条」
}

/* 单源详情回显（一次 GET 取两样，读失败一律置 null，不挡页面）：
   - `seen_count`（v0.34）增量基线规模，只对持续增量源有意义（非增量置 null）；
   - `runtime_parse`（v0.55）**运行时实际生效**的解析 + 逐键出处 —— 与增量无关，**所有源都要**：
     归属源生效值来自站点台账、装配源来自 parse_rules，源级 parse 只是快照，不拉就会显示
     「不是真正跑的」选择器（与上方传输键同一类「源级已剥离/已被接管」问题）。
   注意本函数读 incrOn（在所有源类型都要拉 runtime_parse 的前提下不再提前 return）——
   `incrOn` 是 const 声明在下方，故本函数**只能在 incrOn 初始化之后**被调用（watch 注册在其后）。 */
const seenInfo = ref(null)
const busySeen = ref(false)
const runtimeParse = ref(null)
async function loadDetail() {
  try {
    const r = await app.api('/api/v1/crawl/sources/' + props.id, { _silent: true })
    const j = await r.json()
    runtimeParse.value = (j && j.runtime_parse) || null
    seenInfo.value = incrOn.value ? { seen_count: Number(j.seen_count) || 0 } : null
  } catch {
    runtimeParse.value = null
    seenInfo.value = null
  }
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
  } catch (e) { incrErr.set(e, '重置增量基线失败') }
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
/* 传输值显示（限速/超时/重试/渲染）：**已归属源**（站点权威）这些键在源级已被
   source_store._strip_transport 剥离 —— 源级 fetch 里根本没有 rate_per_min/timeout/retry，
   直接从 fetch 读会整片空白（旧版 `{{ fetch.rate_per_min }} 次/分` 就渲染成「 次/分」）。
   故已归属源改读后端回显的站点档 site_access；代理是站点凭据，API 不回显（见 redact 同口径）。
   限速 0 = 不限速（合法值）→ 一律显示 `—`，避免被读成「限速 0 次/分」。 */
const sa = computed(() => (src.value && src.value.site_access) || null)
const siteDriven = computed(() => !!(src.value && src.value.data_source_id && sa.value))
const tpRate = computed(() => {
  const v = siteDriven.value ? sa.value.rate_per_min : fetch.value.rate_per_min
  return v ? `${v} 次/分` : '—'
})
const tpTimeout = computed(() => {
  const v = siteDriven.value ? sa.value.timeout : fetch.value.timeout
  return v == null || v === '' ? '—' : `${v} 秒`
})
const tpRetry = computed(() => {
  const v = siteDriven.value ? sa.value.retry : fetch.value.retry
  return v == null || v === '' ? '—' : `${v} 次`
})
const tpRender = computed(() => (siteDriven.value ? sa.value.render : fetch.value.render) || '关')
/* 老式 TLS 兼容：归属源该键随站点档（源级已被服务端剥离），独立源读源级 fetch */
const tpLegacyTls = computed(() => ((siteDriven.value ? sa.value.legacy_tls : fetch.value.legacy_tls) ? '开启' : '关闭'))
const ds = computed(() => (src.value && src.value.drift_state) || {})
const output = computed(() => (src.value && src.value.output) || {})
/* 空表名的实际落库表名：与后端 `suggest_table_name` 同口径（crawl_<源ID后6位>）。
   🔴 这里是**展示**值，不写回配置 —— 写回会让「自动命名」变成固定值，再也跟不上源 ID。 */
const autoTable = computed(() => {
  const sid = String((src.value && src.value.id) || '').replace(/[^A-Za-z0-9]+/g, '').slice(-6)
  return `crawl_${sid || 'landing'}`
})
/* 旧源缺嵌套键兜底（store.list 不做读侧规范化，draft 期之前的存量源可能无 parse/schedule/drift）：
   与右侧 SourceDetailPanel 同款 `|| {}` 守卫，杜绝整页空白 */
const srcParse = computed(() => (src.value && src.value.parse) || {})

/* 解析卡（v0.55）：显示 runtime_parse（后端 effective_source 的产物），而非 srcParse 快照。
   未拉到（接口失败/加载中）→ 退化成「全按源级」展示，与改动前一致，不空白。
   `rtFromSite` = 台账真的声明了键（此时才说「随站点档案」；站点没配解析时 from 为空是合法常态，
   不能说成「被站点接管」，也不该上告警色）。`rtDangling` = 有归属 id 却拿不到 site_access
   （后端仅对在册站点回显该块），即悬链源。 */
const rtParse = computed(() => (runtimeParse.value && typeof runtimeParse.value === 'object')
  ? runtimeParse.value : { mode: 'source' })
const rtRows = computed(() => runtimeParseRows(runtimeParse.value, srcParse.value))
const rtRules = computed(() => runtimeRuleRows(runtimeParse.value))
/* 规则块分组头：入口链接级（v0.58）写明「仅此链接及其详情页」，站点级写明「按域名生效」——
   两者覆盖面不同，混用一句会让人以为站点默认也能精确到链接。 */
function rtRuleHead(g) {
  if (g.kind === 'url') return `入口链接独立解析 · ${g.urls.join(' · ')}`
  return `${g.domains.join(' · ')}（按域名生效）`
}
const rtFromSite = computed(() => Object.keys(rtParse.value.from || {}).length > 0)
const rtDangling = computed(() => !!src.value && !!src.value.data_source_id && !siteDriven.value)
const srcSched = computed(() => (src.value && src.value.schedule) || {})
const srcDrift = computed(() => (src.value && src.value.drift) || {})

/* 持续增量（v0.34）：仅「发现新 URL」的列表/站点地图源 + 源级开关才生效（与后端白名单同口径） */
const incrOn = computed(() => !!src.value && src.value.incremental === true
                        && ['list_page', 'sitemap'].includes(src.value.type))
/* 增量基线联动：incrOn 翻真才拉「已见 N 条」，翻假置空。
   watch 必须放在 incrOn 声明之后——Vue 非 immediate watch 也会在创建时同步跑一次 getter 播种 oldValue
   （reactivity doWatch：cb 非 immediate → oldValue = effect.run()），放在前面会在 const incrOn 初始化前访问 → TDZ ReferenceError（曾致整页空白） */
watch(() => incrOn.value, on => { if (on) loadDetail(); else seenInfo.value = null }, { immediate: true })
/* 生效解析回显：与增量无关，按源 id 拉一次（放在 incrOn 声明之后 —— loadDetail 读它，否则 TDZ）。
   与上方 incrOn watch 的 initial run 会各触发一次，但非增量时前者不发起请求，实际仍是一次 GET。 */
watch(() => props.id, loadDetail, { immediate: true })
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
    headErr.set(e, '恢复采集失败')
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
/* 任务表紧凑时间：MM-DD HH:MM:SS（只去年份，列宽仍省 ~25%；完整时间放 title）。
   与 TasksView.fmtC 同口径——两张运行记录表别分叉（秒用于分辨同分钟内连发的两轮）。 */
function fmtC(s) {
  const full = fmt(s)
  return full !== '—' && full.length >= 19 ? full.slice(5, 19) : full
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
    verErr.set(e, `恢复版本 #${v.id} 失败`)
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

/* ── 下游联动（爬虫 → 提取）──
   状态与原因一律来自后端；本页只负责渲染、排序与展开。
   合批窗口是**租户级**配置（`/crawl/config/handoff`），只有 admin+ 能改。 */
const ho = computed(() => store.handoffInfo)
/* 提取侧只列「已通过审批 + 已启用」的采集源；未满足时接入按钮点过去是空的 */
const sourceBindable = computed(() => src.value?.status === 'approved' && !!src.value?.enabled)

/* 本页只剩单趟 run 展开行里的「重放」；面板那份重放在 HandoffPanel 里自己管 */
async function doReplay(h, fromDrill = false) {
  let confirmDone = false
  if (h.status === 'done') {
    const ok = await confirm.ask({
      title: `重放回执 #${h.id}`,
      message: '该回执已提取成功。重放会重新提取，并覆盖结果表同 source_ref 的行。继续？',
      danger: true, confirmText: '重放覆盖',
    })
    if (!ok) return
    confirmDone = true
  }
  try {
    await store.replayHandoff(h.id, confirmDone)
    await store.loadHandoffs(props.id)
    if (fromDrill && downstream.runId) downstream.rows = await store.loadRunHandoffs(downstream.runId)
  } catch (e) {
    /* 展开行自带错误位（downstream.error）⇒ 失败就地长在那一行上，不另起一条 */
    downstream.error = e?.message || '重放失败'
  }
}

/* 单趟 run 的下游回执：展开时一次 GET，⛔ 不逐行请求 */
const downstream = reactive({ runId: '', rows: [], loading: false, error: '' })
function downstreamOpen(r) { return downstream.runId === String(taskIdOf(r)) }
async function toggleDownstream(r) {
  const rid = String(taskIdOf(r))
  if (downstream.runId === rid) { downstream.runId = ''; return }
  downstream.runId = rid
  downstream.rows = []
  downstream.error = ''
  downstream.loading = true
  try {
    downstream.rows = await store.loadRunHandoffs(rid)
  } catch (e) {
    downstream.error = e.status === 404 ? '这趟运行记录不存在（可能已被历史清理）' : (e.message || '加载失败')
  } finally {
    downstream.loading = false
  }
}

async function onDelivered() {
  deliverTask.value = null
  // 推送成功：run 落库表列回填 + 新增「具体投放」快照 → 任务与版本列表一起刷新
  await Promise.all([store.loadRuns(), loadVersions()])
}
/* ── 自续心跳（2026-09-10）：本页原先只在挂载/操作后拉一次 runs，于是**运行中任务的进度冻在进入
   那一刻**（用户报「采集源详情里任务历史没有实时抓取进度」）。改与 TasksView 同款：有 running
   （或受理中的暂停/终止）→ 2s、空闲 → 15s；`schedule()` 幂等（先 clearTimeout 再排，任意时刻
   至多 1 条链）。数据侧后端零改动 —— `/crawl/tasks?view=runs` 本就带 `_live_overlay` 的进程内实况。
   顺带把「暂停/终止已受理」也一起刷到终局（清账交给上面的 watch）。 ── */
const IDLE_TICK = 15000
const LIVE_TICK = 2000
let timer = null
let disposed = false
let lastHoAt = 0            // 下游联动卡：心跳最快 2s，链路刷 5s 一次就够（回执不是秒级事务）
function hasLive() {
  return (pausing.size + stopping.size) > 0 || sourceRuns.value.some(r => r.status === 'running')
}
function schedule() {
  if (disposed || !props.id) return
  if (timer) clearTimeout(timer)
  timer = setTimeout(tick, hasLive() ? LIVE_TICK : IDLE_TICK)
}
async function tick() {
  // 有 live 时连 store.sources 一起刷 —— 顶部「运行状态」卡读的是 src.run_state（进程内实况），
  // 只刷 runs 会让它冻住。与 SourcesView.tickCards 的 2s 双刷同款。
  try {
    if (hasLive()) await Promise.allSettled([store.loadRuns(true), store.loadSources(true)])
    else await store.loadRuns(true)
  } catch { /* 单跳失败不打断心跳，下一跳自会重试 */ }
  // 链路状态按 5s 节流（心跳本身 2s/15s 两档；回执变化不是秒级）
  if (Date.now() - lastHoAt > 5000) {
    lastHoAt = Date.now()
    await store.loadHandoffs(props.id)
  }
  schedule()
}
onBeforeUnmount(() => { disposed = true; if (timer) { clearTimeout(timer); timer = null } })
watch(() => props.id, id => {
  lastHoAt = 0
  downstream.runId = ''
  store.loadHandoffs(id)
}, { immediate: true })

async function loadRuns() {
  if (!props.id) return
  busyRuns.value = true
  try { await store.loadRuns() }
  finally {
    busyRuns.value = false
    schedule()   // 幂等：重排下一跳（起 run / 受理暂停终止后立刻提速到 2s）
  }
}
watch(() => props.id, loadRuns, { immediate: true })

/* 状态文案：running/error/cancelled/paused/partial/empty 归一（与任务历史页一致）
   除 running/success 外每个值都必须显式列出：默认分支是「完成」，漏一个就会把
   未采集到/部分采集/已暂停静默谎报成跑完了。
   错误列文案不在此处（errText 走 t.error 透出后端写的「已暂停，可继续」，避免三处硬编码漂移）。 */
function statusText(st) {
  return st === 'running' ? '运行中' : st === 'error' ? '失败'
    : st === 'cancelled' ? '已终止' : st === 'paused' ? '已暂停'
      : st === 'partial' ? '部分采集' : st === 'empty' ? '未采集到' : '完成'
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
  if (t.status === 'partial') return '部分页面未提取到内容（已抓部分已保留）'
  if (t.status === 'empty') return '本轮未提取到任何数据'
  if (t.produced === 0) return '未提取到有效数据'
  return '—'
}

/* 手动终止运行中任务（**无确认框**，用户 2026-09-10 与暂停/继续同款；不可逆说明移进按钮 title）。
   账本轮终止 → 归属其连续父行（终止当前轮）。受理后转 spinner，由心跳把行刷成 cancelled 后自动复位。 */
async function stopTask(r) {
  const runId = taskIdOf(r)
  if (stopping.has(runId) || busyStop.has(r.id)) return
  busyStop.add(r.id)
  try {
    await store.stopTask(runId)
    stopping.add(runId)
    await store.loadRuns()
  } catch (e) {
    runErr.set(e, '终止失败')
  } finally {
    busyStop.delete(r.id)
  }
}

/* ── 任务暂停：与「终止」共用收手机制（页边界收手 + 已抓部分落库），只差终局状态 paused ──
   无确认框、点击即发（用户 2026-09-10 定）；后端 "pausing" 只是已受理，故不乐观翻 status，
   记 run_id 进 pausing 集合 → spinner +「暂停已受理」，行落到 paused 后由 watch 清账。 */
async function pauseTask(r) {
  const runId = taskIdOf(r)
  if (isPausing(r) || busyStop.has(r.id)) return
  busyStop.add(r.id)
  try {
    await store.pauseTask(runId)
    pausing.add(runId)
    await store.loadRuns()
  } catch (e) {
    runErr.set(e, '暂停失败')
  } finally {
    busyStop.delete(r.id)
  }
}
function isPausing(r) { return pausing.has(taskIdOf(r)) }
function isStopping(r) { return stopping.has(taskIdOf(r)) }
watch(() => store.runs, rows => {
  if (!pausing.size && !stopping.size) return
  for (const rid of [...pausing, ...stopping]) {
    const row = (rows || []).find(x => taskIdOf(x) === rid)
    if (!row || row.status !== 'running') { pausing.delete(rid); stopping.delete(rid) }
  }
}, { deep: false })

/* ── 任务继续：轻量语义 = 对该源重新发起一次采集（等价「立即抓取」），不是游标续跑。
   如实说明（断点续跑 vs 从头重抓 + append 警告）挂按钮 title，见 store.resumeTip —— 无确认框。 ── */
async function resumeTask(r) {
  busyRetry.add(r.id)
  try {
    /* 「继续」= 对源重发起一次采集，与「立即抓取」同一动作，失败提示归 store.runSource 统一所有
       （它**自吞异常**并弹全局提示，故这里没有 catch 可落位；改成 runSourceMuted 会连 loadAll 的
       刷新一起丢掉，得不偿失）。三处「继续」入口同此口径。 */
    await store.runSource(src.value.id)
    await store.loadRuns()
  } finally {
    busyRetry.delete(r.id)
  }
}

/* 导出任务结果（fetch → blob → 触发下载）。账本轮导出 → 连续父行整份累积。
   正文超长时后端自动改出 zip（表 + content/*.txt），文件名随服务端走，故由 saveBlob 定名。 */
async function downloadCsv(r) {
  const runId = taskIdOf(r)
  busyCsv.add(r.id)
  try {
    const res = await app.api('/api/v1/crawl/tasks/' + runId + '/export', { _silent: true })
    await saveBlob(res, 'task_' + runId + '_' + (r.target_table || 'results') + '.csv')
  } catch (e) {
    runErr.set(e, '导出失败')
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
