<template>
  <div class="rpt-view">
    <h2>报告</h2>
    <!-- 🔴 导语只留**一句**（L2）；「产物落在哪 / 模板只能选不能建」是 L3 ⇒ 收进折叠。
         判据同 `docs/reports-ui-redesign.md` §3：L3 铺在首屏正是「文字密度太大」的来源。 -->
    <p class="rpt-lede">
      模板决定骨架，绑定决定<strong>这份报告在本空间里取哪些数</strong>。
    </p>
    <details class="rpt-note">
      <summary>说明</summary>
      <p>产物落在「文件」屏与「定期报告」会话里；模板由平台提供，这里只能选、不能建。</p>
    </details>

    <!-- 页内三 tab。🔴 ⛔ 不加侧栏 tab：`App.vue` 的 `tabs` 被结构检查按 `indexOf` 钉着先后
         （Ⓐ0 那条），而这是**一屏内的视图切换**，不是新模块。 -->
    <div class="rpt-tabs">
      <button v-for="tb in TABS" :key="tb.key" type="button"
              class="rpt-tab" :class="{ on: tab === tb.key }" @click="tab = tb.key">
        {{ tb.label }}
        <span v-if="tb.key === 'plans' && plans.length" class="rpt-tab-n">{{ plans.length }}</span>
      </button>
      <button class="tk-btn rpt-refresh" :disabled="tplState === 'loading'" @click="loadAll">
        <span v-html="Icons.refresh"></span> 刷新
      </button>
    </div>

    <!-- 提示条放在 tab 外面：三个 tab 共用同一个位置，⛔ 别让同一件事在三个地方各说一遍。 -->
    <div v-if="note || err" class="tk-bar">
      <span v-if="note" class="tk-note">{{ note }}</span>
      <span v-if="err" class="tk-note err">{{ err }}</span>
      <!-- 「SMTP 未配置」必须**带一条能直达修复点的地址**：真正的写入口在门户的
           「推送」弹窗里，这一屏自己配不了。⛔ 别只把原因打在屏上就完事。 -->
      <a v-if="smtpInErr" class="rpt-link" :href="SMTP_CONSOLE_URL"
         target="_blank" rel="noopener">去配置邮件 ↗</a>
    </div>

    <!-- ══════════════════════════════════════════════════════════════ 模板库 -->
    <template v-if="tab === 'lib'">
      <!-- 🆕 主从两栏：左栏只回答"选哪份"，右栏只回答"这份怎么配"。
           ⛔ 模板变多时右栏位置不动（旧版把配置面板堆在网格下面，模板越多滚得越远）。 -->
      <div class="rpt-shell">
        <aside class="rpt-rail">
          <div class="rpt-rail-head">
            <input v-model="tplQuery" class="rpt-in rpt-search" type="search"
                   placeholder="搜索模板（名称 / 用途）" aria-label="搜索模板" />
            <!-- 向导入口在左栏顶部：它回答的正是"我该选哪份、要哪些数"，
                 与下面的模板列表是同一个问题的两半。 -->
            <button class="tk-btn rpt-wizbtn" @click="openWizard">
              <span v-html="Icons.database"></span> 向导建报告
            </button>
          </div>
          <div class="rpt-filters" role="group" aria-label="模板筛选">
            <button v-for="f in TPL_FILTERS" :key="f.key" type="button"
                    :aria-pressed="tplFilter === f.key"
                    class="rpt-filter" :class="{ on: tplFilter === f.key }"
                    @click="tplFilter = f.key">
              {{ f.label }}<span class="rpt-filter-n">{{ tplCount(f.key) }}</span>
            </button>
          </div>

          <!-- 🔴 三态分开：**别让「还没读到」渲染成「一份模板都没有」**。 -->
          <div v-if="tplState === 'loading'" class="rpt-rail-body tk-dim">正在读取模板…</div>
          <div v-else-if="tplState === 'error'" class="rpt-rail-body">
            <div class="rpt-rail-err"><b>模板读取失败</b><br />{{ tplErr }}</div>
            <button class="tk-btn" @click="loadAll">重试</button>
          </div>
          <div v-else-if="!templates.length" class="rpt-rail-body tk-dim">
            平台还没有可用的报告模板（模板由平台随版本声明，这一屏只能选、不能建）。
          </div>
          <div v-else class="rpt-rail-list" role="listbox" aria-label="报告模板">
            <!-- 🔴 依赖模块缺的模板**灰显而不是隐藏**：隐藏 = 用户不知道为什么
                 没有他要的那份。`title` 里给出原因，行尾一个 `!` 角标。 -->
            <button v-for="t in visibleTemplates" :key="t.id" type="button"
                    class="rpt-item" :class="{ sel: picked === t.id, off: !tplReady(t) }"
                    role="option" :aria-selected="picked === t.id"
                    :disabled="!tplReady(t)"
                    :title="t.error ? t.error
                      : (tplReady(t) ? t.description
                        : '依赖的模块「' + t.requires_modules.join('、') + '」在本空间没有开通')"
                    @click="pickTemplate(t)">
              <span class="rpt-item-dot" aria-hidden="true"></span>
              <span class="rpt-item-main">
                <!-- ⚠️ 名字与角标**分成两个 flex 子项**：`.rpt-item-name` 上一版是
                     `overflow:hidden;text-overflow:ellipsis`，角标塞在里面 ⇒
                     名字一长就被省略号**连角标一起吃掉**（看不出来是自定义那份）。 -->
                <span class="rpt-item-name"><span class="rpt-item-title">{{ t.name }}</span
                  ><span v-if="t.custom" class="rpt-item-badge mine">自定义</span></span>
                <!-- 第二行**必须能解释"这份为什么不能选"**：`title` 在禁用按钮上常常不弹
                     （禁用元素不派发鼠标事件）⇒ 光有一个 `!` 等于什么都没说。
                     🆕 S4：坏掉的自定义模板也走这条 —— 它躺在库里、界面却"没有它"，
                     用户就查不出"为什么引用了它的计划每期都失败"。 -->
                <span v-if="t.error" class="rpt-item-meta">结构不可用：{{ t.error }}</span>
                <span v-else-if="t.modules_ready" class="rpt-item-meta">
                  {{ t.format }} · v{{ t.version }} · {{ t.sections.length }} 章
                </span>
                <span v-else class="rpt-item-meta">缺模块：{{ t.requires_modules.join('、') }}</span>
              </span>
              <span v-if="!tplReady(t)" class="rpt-item-warn" aria-hidden="true">!</span>
            </button>
            <div v-if="!visibleTemplates.length" class="rpt-rail-body tk-dim">
              没有匹配「{{ tplQuery }}」的模板。
            </div>
          </div>
        </aside>

        <!-- 右栏：选中模板的配置。⛔ 不做浮层（`.rpt-view` 是滚动容器，会被裁）。 -->
        <main class="rpt-pane">
        <!-- 🆕 R4（2026-10-29）：向导占用**右栏**，不再是浮层。
             🔴 理由：`.rpt-view` 自己就是滚动容器，浮层在矮屏/窄屏上会把左栏的模板列表
             整个盖住 —— 而"选哪份模板"正是向导要回答的第一个问题。放进右栏之后，
             左栏仍可见、可点；关掉向导即回到原来的编辑器（`v-else-if="cur"`）。 -->
        <section v-if="wizOpen" class="rpt-sec rpt-wiz">
          <div class="rpt-edhead">
            <h3 class="rpt-h3">用向导建报告</h3>
            <span class="rpt-tag">问 5 句 → 给候选 → 每条当场跑一次</span>
            <button class="tk-btn rpt-x" @click="closeWizard">关闭</button>
          </div>
          <div class="rpt-wiz-body">
          <!-- 🆕 批 E：向导拆成 4 步（PRD §6 的顺序即认知顺序：先想清楚要什么，再谈口径）。
               🔴 用 `v-show` 而不是 `v-if`：`v-if` 会把 Step 3 的候选表整个卸载再重挂，
               已勾选的 checkbox 与滚动位置都会丢 —— 而状态本来就在 `wiz` / `wizSel` 里。 -->
          <ol class="rpt-wiz-steps">
            <li v-for="(s, i) in WIZ_STEPS" :key="s.key" class="rpt-wiz-step"
                :class="{ on: wizStep === s.key, done: wizStep > s.key }">
              <button type="button" class="rpt-wiz-stepbtn"
                      :disabled="s.key > wizStep" @click="goStep(s.key)">
                <b>{{ s.key }}</b>{{ s.label }}
              </button>
            </li>
          </ol>
          <div v-show="wizStep === 1">
          <!-- 选项读不到：如实说，并**保留**"跳过业务对象"这条路
               （服务端 object 可空 ⇒ 只按指标库命中给候选，仍能给出东西）。 -->
          <div v-if="wizOptState === 'loading'" class="tk-dim">正在读取可选的业务对象…</div>
          <div v-else-if="wizOptState === 'error'" class="rpt-gaps">
            <b>可选业务对象没读到</b>：{{ wizOptErr }} ——
            可以跳过第 ① 题直接生成候选（那样只按指标库命中）。
          </div>

          <!-- 生成目标**先说清楚**：用户点的每一条最后会落到哪一章哪一格，
               以及"带维度的槽位才有图"这条规则（不然会问"为什么我的报告没图"）。 -->
          <div class="ext-sk-note">
            结构会按模板「{{ cur ? cur.name : '数据概览报告（默认）' }}」生成：
            确认的<b>第一条</b>进「总览 · 核心指标」，<b>其余</b>各占「分项」一个槽位；
            选了分类维度的那几条会配一张图。确认之后你可以继续手改结构。
          </div>

          <div class="rpt-wiz-q">
            <label for="wz-object">① 看哪个业务对象</label>
            <select id="wz-object" v-model="wiz.object" class="rpt-in rpt-select">
              <option value="">（不限 · 只按指标库命中）</option>
              <option v-for="o in wizOpts.objects" :key="o.name" :value="o.name">
                {{ o.name }}{{ o.comment ? ' — ' + o.comment : '' }}{{ o.is_view ? '（视图）' : '' }}
              </option>
            </select>
          </div>

          <div class="rpt-wiz-q">
            <label for="wz-focus">② 关心什么数</label>
            <input id="wz-focus" v-model="wiz.focus" class="rpt-in" maxlength="60"
                   placeholder="例：受案数、损失金额、破案率" />
            <span class="tk-dim">
              按关键词去指标库里找<b>已发布且你可见</b>的口径；一个都没命中时，
              下面给的是按表结构推的草案（列名逐字来自内省，不是编的）。
            </span>
          </div>

          </div>
          <div v-show="wizStep === 2">
          <div class="rpt-wiz-q">
            <label for="wz-time">③ 按什么时间看</label>
            <div class="rpt-wiz-row">
              <select id="wz-time" v-model="wiz.time_column" class="rpt-in rpt-select">
                <option value="">（不按时间）</option>
                <option v-for="c in wizCols" :key="c.name" :value="c.name">{{ colText(c) }}</option>
              </select>
              <select v-model="wiz.grain" class="rpt-in rpt-select"
                      :disabled="!wiz.time_column" aria-label="时间粒度">
                <option value="">（不折算粒度）</option>
                <option v-for="g in wizOpts.grains" :key="g" :value="g">{{ grainText(g) }}</option>
              </select>
            </div>
          </div>

          <!-- 🆕 批 E（PRD §6「时间/期次由后端生成」）：起止时间**只作用于现在这一次**
               （屏上预览 / 先试一次）。🔴🔴 它 ⛔ 不进计划：写死日期以后，定时报告每周都会
               取同一段数，而屏幕上写着"本周"。存计划走 `overrideOf()`，那条路里**没有**它。 -->
          <div class="rpt-wiz-q">
            <label for="wz-start">起止时间（只作用于这一次）</label>
            <div class="rpt-wiz-row">
              <input id="wz-start" v-model="wiz.start" type="date" class="rpt-in"
                     :disabled="!wiz.time_column" aria-label="起始日期" />
              <span class="tk-dim">~</span>
              <input id="wz-end" v-model="wiz.end" type="date" class="rpt-in"
                     :disabled="!wiz.time_column" aria-label="结束日期" />
              <button type="button" class="tk-btn" :disabled="!wiz.start && !wiz.end"
                      @click="clearWizRange">清空</button>
            </div>
            <span v-if="!wiz.time_column" class="tk-dim">
              先在上一行选**按哪个时间列** —— 没有时间列，起止时间无从落。
            </span>
            <span v-else class="tk-dim">
              只作用于<b>现在这一次</b>（预览 / 先试一次）：按「{{ wiz.time_column }}」取这一段。
              <b>保存成定期计划时不写死日期</b> —— 定时跑每次按计划周期取数。
            </span>
            <span v-if="wizRangeErr" class="rpt-gaps">{{ wizRangeErr }}</span>
          </div>

          <div class="rpt-wiz-q">
            <label for="wz-group">④ 按什么分类</label>
            <select id="wz-group" v-model="wiz.group_column" class="rpt-in rpt-select">
              <option value="">（不分类）</option>
              <option v-for="c in wizCols" :key="c.name" :value="c.name">{{ colText(c) }}</option>
            </select>
            <span v-if="wizColState === 'error'" class="tk-dim">
              这张表的列没读到（{{ wizColErr }}）—— 第 ③④ 题先空着也能生成候选。
            </span>
          </div>

          <div class="rpt-wiz-q">
            <label for="wz-aud">⑤ 给谁看</label>
            <select id="wz-aud" v-model="wiz.audience" class="rpt-in rpt-select">
              <option value="">（不限）</option>
              <option v-for="a in wizOpts.audiences" :key="a" :value="a">{{ a }}</option>
            </select>
            <span class="tk-dim">
              只影响<b>说话的口吻</b>（叙述那一段），⛔ 不影响口径 —— 同一个数给谁看都是同一个数。
            </span>
          </div>

          </div>
          <div v-show="wizStep === 3">
          <div v-if="wizNote" class="ext-sk-note">{{ wizNote }}</div>

          <!-- 候选结果 -->
          <div v-if="wizState === 'error'" class="rpt-gaps">
            <b>生成候选失败</b>：{{ wizErr }}
          </div>
          <div v-if="wizState === 'loading'" class="rpt-wiz-loading">
            <span class="tk-spin" style="width:14px;height:14px"></span>
            <span>正在逐条试跑（每条都会真的查一次库，限 20 行）…</span>
          </div>

          <div v-if="wizOut && wizState !== 'loading'" class="rpt-wiz-out">
            <div class="rpt-wiz-sum">
              <b>{{ wizOut.total }} 条候选</b> ·
              <span class="rpt-st" :class="wizOut.ok_count ? 'ok' : 'warn'">
                跑通 {{ wizOut.ok_count }} 条
              </span>
              <span v-if="wizOut.total && !wizOut.ok_count" class="tk-dim">
                （一条都没跑通 —— 先解决下面的原因，别在跑不通的口径上建报告）
              </span>
            </div>
            <div v-for="(n, ni) in wizOut.notes" :key="'wn' + ni" class="ext-sk-note">{{ n }}</div>
            <div v-if="!wizOut.candidates.length" class="empty-fill" style="padding:20px 0;">
              <div class="eh">这次一条候选都没给出来</div>
              <div class="es">把第 ① 题换成一张具体的表，或在第 ② 题里填一两个业务词再试。</div>
            </div>

            <!-- 🆕 批 E：候选从**卡片**改成**表格** —— 一屏能横着比"口径 / 维度 / 跑没跑通"。
                 🔴 三档如实保留：跑不通 ⇒ 原因写在**这一行**（⛔ 只给一个"失败"标记）；
                 跑通但零行 ⇒ 明说"零行"；⛔ 都不许画成 0。
                 🔴 勾选框挂 `@change`、⛔ 不挂 `@click`（本仓踩过：勾选框上挂 click 会
                 与 v-model 的受控值打架，判据还会被写成反向的而焊成绿）。 -->
            <div v-if="wizOut" class="rpt-wiz-picknote">
              <b>🟡 待确认</b> = 这次向导新生成、<b>还没写进指标库</b>的候选 —— 它只活在这一屏的内存里；
              <b>🟢 已落库</b> = 指标库里治理过的口径，确认时直接绑定。
              勾选<b>只改内存</b>，向导最后那一下「确认」才写入语义资产库。
            </div>
            <div v-if="wizOut.candidates.length" class="rpt-wiz-tblwrap">
              <table class="rpt-table rpt-wiz-tbl">
                <thead>
                  <tr>
                    <th class="rpt-wiz-thpick">选</th>
                    <th>指标 / 人话</th>
                    <th>口径</th>
                    <th>维度</th>
                    <th>试跑（限 20 行）</th>
                    <th class="rpt-wiz-thact">详情</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="c in wizOut.candidates" :key="c.id" :class="{ bad: !c.preview.ok }">
                    <td class="rpt-wiz-tdpick">
                      <input type="checkbox" :checked="wizSel.includes(c.id)"
                             :disabled="!c.preview.ok" :aria-label="'把「' + c.name + '」加进这份报告'"
                             @change="togglePick(c)" />
                    </td>
                    <td>
                      <div class="rpt-row-head">
                        <b class="rpt-name">{{ c.name }}</b>
                        <!-- 🔴 状态两档**按 `metric_id` 判**（后端说它是不是指标库里的口径），
                             ⛔ 按 `source` 猜：草案推出来的名字可能已经在库里。 -->
                        <span class="rpt-st" :class="c.metric_id ? 'ok' : 'warn'">
                          {{ c.metric_id ? '已落库' : '待确认' }}
                        </span>
                        <span class="rpt-chip">{{ c.source === 'library' ? '指标库' : '草案' }}</span>
                        <span v-if="c.metric_id" class="tk-dim">id：{{ c.metric_id }}</span>
                      </div>
                      <div class="rpt-hint">{{ c.definition }}</div>
                      <div class="tk-dim">
                        <template v-if="!c.preview.ok">跑不通的不能加进报告 —— 原因在「试跑」那列。</template>
                        <template v-else-if="c.metric_id">指标库里已有 ⇒ 确认时<b>直接绑定</b>，不新建。</template>
                        <template v-else>确认时<b>新建为指标</b>（分组「报告向导」）再绑到槽位 —— 在那之前它只是个待确认的草案。</template>
                      </div>
                    </td>
                    <td>
                      <code class="rpt-wiz-expr">{{ c.expr }}</code>
                      <div v-if="c.default_table" class="tk-dim">表：{{ c.default_table }}</div>
                    </td>
                    <td class="tk-dim">
                      {{ (c.dimensions || []).length ? c.dimensions.join('、') : '—' }}
                    </td>
                    <td>
                      <template v-if="!c.preview.ok">
                        <span class="rpt-st warn">跑不通</span>
                        <div class="rpt-gaps">{{ c.preview.reason || '执行失败（服务端没有给出原因）' }}</div>
                      </template>
                      <template v-else-if="!c.preview.columns.length">
                        <span class="rpt-st warn">零行</span>
                        <div class="tk-dim">能跑通，但一行数据都没有（空表，或者过滤条件太严）。</div>
                      </template>
                      <template v-else>
                        <span class="rpt-st ok">跑通</span>
                        <div class="tk-dim">
                          {{ c.preview.row_count }} 行<span v-if="c.preview.truncated">（还有更多：只取了 {{ c.preview.row_count }} 行）</span>
                          <span v-if="c.preview.rls_applied"> · 已按数据权限过滤</span>
                        </div>
                      </template>
                    </td>
                    <td class="rpt-wiz-thact">
                      <!-- 🆕 批 B（PRD §5.3）：口径 / SQL / 样例数据 / 图。跑不通的也能点。 -->
                      <button type="button" class="tk-btn" @click="openPreview(c)">预览</button>
                      <div class="tk-dim rpt-wiz-picked">
                        {{ wizSel.includes(c.id) ? '✓ 已加入' : '' }}
                      </div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
          </div>

          <!-- 第 4 步：确认 —— 把"要生成什么"在按下去之前摆清楚。
               🔴 数据区间若填了，**必须在这里再说一遍「只作用于这一次」** ——
               否则用户会以为它进了计划，下周看到"本周"的标题就会以为平台算错了。 -->
          <div v-show="wizStep === 4">
            <div class="rpt-aud-kv rpt-wiz-summary">
              <span class="tk-dim">业务对象</span><span>{{ wiz.object || '（不限 · 只按指标库命中）' }}</span>
              <span class="tk-dim">关心什么数</span><span>{{ wiz.focus || '（没填）' }}</span>
              <span class="tk-dim">按什么时间看</span>
              <span>{{ wiz.time_column ? (wiz.time_column + (wiz.grain ? ' · ' + grainText(wiz.grain) : '')) : '（不按时间）' }}</span>
              <span class="tk-dim">按什么分类</span><span>{{ wiz.group_column || '（不分类）' }}</span>
              <span class="tk-dim">给谁看</span><span>{{ wiz.audience || '（不限）' }}</span>
              <span class="tk-dim">已选指标</span>
              <span>{{ wizSel.length }} 条：{{ pickedNames || '（还没选）' }}</span>
              <span class="tk-dim">结构起点</span>
              <span>{{ cur ? cur.name : '数据概览报告（默认）' }}</span>
              <!-- 🆕 批 3（规格 S3-1）：两遍式开关**在向导里就定**，别让人在生成之后
                   再去计划编辑器里找 —— 找到的人少，而"叙述串数"正是报告最容易出错的地方。 -->
              <span class="tk-dim">叙述方式</span>
              <span class="rpt-wiz-2pass">
                <label>
                  <input type="radio" name="wiz-2pass" value="1" v-model="wizTwoPass" />
                  开启（默认）
                </label>
                <label>
                  <input type="radio" name="wiz-2pass" value="0" v-model="wizTwoPass" />
                  兼容单遍（存量模板）
                </label>
                <em>开启 = 各章独立调用模型，数字不会被相邻章节串；单遍只调一次，成本低但可能串数。</em>
              </span>
            </div>
            <div v-if="wizRange" class="ext-sk-note">
              数据区间 <b>{{ wizRange.start }} ~ {{ wizRange.end }}</b>（按「{{ wizRange.field }}」）
              <b>只作用于现在这一次试跑</b>；保存成定期计划时<b>不写死日期</b> ——
              定时跑每次按计划周期取数。
            </div>
            <div v-if="!wizSel.length" class="rpt-gaps">
              还没有选任何指标 —— 回第 3 步勾选（⛔ 一条都没选就确认，等于建一份全缺数据的报告）。
            </div>
          </div>
          </div>
          <div class="rpt-wiz-foot">
          <!-- 🆕 批 E：步进。🔴 「下一步」的灰必须有**理由**（见 `canNext` 与下面那行 hint）：
               灰着却不说是缺什么，人就卡在原地反复点。 -->
          <button v-if="wizStep > 1" type="button" class="tk-btn rpt-wiz-prev"
                  :disabled="wizConfirming" @click="prevStep">上一步</button>
          <button v-if="wizStep < 4" type="button" class="tk-btn rpt-wiz-next"
                  :disabled="!canNext" @click="nextStep">下一步</button>
          <span v-if="wizStep < 4 && !canNext" class="tk-dim rpt-wiz-why">{{ nextWhy }}</span>
          <button v-if="wizStep === 3" class="tk-btn rpt-wiz-run"
                  :disabled="wizState === 'loading' || wizConfirming"
                  @click="runWizard">
            <span v-html="Icons.refresh"></span>
            {{ wizState === 'loading' ? '正在试跑…' : (wizOut ? '重新生成候选' : '生成候选') }}
          </button>
          <button v-if="wizStep === 4" class="tk-btn rpt-wiz-confirm"
                  :disabled="!wizSel.length || wizConfirming" @click="confirmWizard">
            {{ wizConfirming ? '正在写入…' : ('确认 ' + wizSel.length + ' 条 → 生成结构与绑定') }}
          </button>
          <span class="tk-dim rpt-wiz-foothint">
            候选按<b>你</b>的权限真查一次库（限 20 行）—— 这里看到的数就是报告里的数。
            <b>确认</b>只填表单，不建计划。
          </span>
          </div>
        </section>

      <section v-else-if="cur" class="rpt-sec rpt-editor">
        <div class="rpt-edhead">
          <h3 class="rpt-h3">{{ cur.name }}</h3>
          <span class="rpt-tag">{{ cur.format }}</span>
          <span class="rpt-tag">v{{ cur.version }}</span>
          <span class="rpt-tag">{{ cur.sections.length }} 章</span>
          <span v-if="visualLabel" class="rpt-tag">{{ visualLabel }}</span>
          <span v-if="cur.cover" class="rpt-tag">有封面</span>
          <!-- 🆕 S4：这件事**必须写在屏幕上**。出厂模板改了会随发版消失；
               自定义模板改了所有「跟随模板」的计划下一期就跟着变。⛔ 不能长得一样。 -->
          <span class="rpt-tag" :class="{ warn: !cur.editable }">{{ cur.editable ? '自定义模板' : '出厂模板（只读）' }}</span>
          <span v-if="editing" class="rpt-tag warn">正在编辑计划</span>
          <!-- 草稿恢复必须**说出来**：否则用户会以为自己上次真的保存了。 -->
          <span v-if="draftRestored" class="rpt-tag">已恢复上次没保存的填写</span>
          <button class="tk-btn rpt-x" @click="closeEditor">收起</button>
        </div>
        <p class="rpt-hint">{{ cur.description }}</p>
        <p v-if="pickedNotInList" class="rpt-hint warn">
          当前模板不在左栏的筛选结果里（选中项保留，清空搜索即可看到它）。
        </p>
        <details v-if="activeSectionsText" class="rpt-note">
          <summary>章节</summary>
          <p>{{ activeSectionsText }}</p>
        </details>

        <!-- 🆕 S4：模板写入口。🔴 只给 `canPlan`（= 空间管理员）看 ——
             后端同样收 `admin`+；给普通用户看见按钮、点了 403 比不放按钮更糟。 -->
        <div v-if="canPlan" class="rpt-tplacts">
          <template v-if="!cur.editable">
            <div class="rpt-actions" style="margin:0 0 8px;">
              <button class="tk-btn" @click="saveAsOpen ? cancelSaveAs() : openSaveAs()">
                {{ saveAsOpen ? '取消' : '另存为自定义模板' }}
              </button>
              <span class="rpt-hint">出厂模板只读：要改就先另存一份。</span>
            </div>
            <!-- 内联表单，⛔ 不做浮层（`.rpt-view` 是滚动容器，浮层会被裁）。 -->
            <div v-if="saveAsOpen" class="rpt-actions" style="margin:0 0 8px;">
              <input v-model="saveAsName" class="rpt-in" maxlength="60"
                     style="max-width:300px" aria-label="自定义模板名称"
                     placeholder="给这份模板起个名字" />
              <button class="tk-btn" :disabled="tplBusy" @click="saveAsTemplate">确定另存</button>
            </div>
          </template>
          <div v-else class="rpt-actions" style="margin:0 0 8px;">
            <!-- 🔴 存进模板 = **所有跟随它的计划**下一期都跟着变。
                 所以按钮上写明是"存进模板"，⛔ 别只写"保存"。 -->
            <button class="tk-btn" :disabled="tplBusy || !struct" @click="saveStructToTemplate"
                    :title="struct ? '把③里改过的结构存进这份模板' : '先到③里改结构'">
              把③的结构存进这份模板
            </button>
            <button class="tk-btn" :disabled="tplBusy" @click="removeCustomTemplate">
              {{ delArmed ? '再点一次确认删除' : '删除这份模板' }}
            </button>
            <span v-if="!struct" class="rpt-hint">③里还没改过结构。</span>
          </div>
          <div v-if="tplMsg" class="ext-sk-note">{{ tplMsg }}</div>
        </div>

        <!-- 🔴 非管理员**也能填绑定**（按自己的权限试跑）。这条横幅说的只是"存不了计划"，
             ⛔ 不是"你没资格用这一屏"。 -->
        <div v-if="!canPlan" class="chat-banner warn rpt-banner">
          <span v-html="Icons.lock" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
          <div>定期计划的<b>新建 / 修改 / 删除</b>需要<b>空间管理员</b>。
            你仍然可以填好绑定后点「先试一次」立刻生成一份（按你自己的权限取数）。</div>
        </div>

        <!-- 🆕 三组折叠：默认只展开 ① —— ② 是管理员偶尔改的，③ 是"要改结构才点"。
             ⛔ 折叠≠隐藏信息：每组标题行都带一句摘要（几项已绑 / 什么周期），
             不展开也知道现在是什么状态（见 `docs/reports-ui-redesign.md` §3）。 -->
        <div class="rpt-groups">
          <!-- ① 绑定指标槽位 —— 🔴 **所有人都能填**（不是只有管理员）。
               试跑是按「你自己」的权限取数，非管理员也有这份权力；把输入框藏起来
               等于让他只能跑一份**全槽位缺数据**的报告（原先就是这个毛病）。 -->
          <section class="rpt-group">
            <button type="button" class="rpt-ghead" :aria-expanded="openGroups.binds"
                    @click="toggleGroup('binds')">
              <span class="rpt-gnum">①</span>
              <span class="rpt-gtitle">绑定指标槽位</span>
              <span class="rpt-gsum">{{ boundCount }}/{{ slotRows.length }} 已绑定</span>
              <span class="rpt-gchev" aria-hidden="true">▾</span>
            </button>
            <div v-show="openGroups.binds" class="rpt-gbody">
              <p class="rpt-hint">留空 = 报告里写<b>「⚠️ 缺数据」</b>，⛔ 不写 0</p>
              <p v-if="dictState === 'error'" class="rpt-hint warn">
                指标候选没读到（{{ dictErr }}）—— 仍可手打指标名。
              </p>

              <div v-if="slotRows.length" class="rpt-binds">
                <!-- 🔴🆕 2026-10-28：已绑定的指标是**一颗颗药丸**，输入框只当"再加一个"的草稿。
                     ⛔ 别退回"把逗号串直接 `v-model` 进输入框"那一版（用户报的就是它）：
                     原生 `<datalist>` 的候选**按当前输入过滤** ⇒ 框里已经有「销售额」时，
                     想加第二个指标，候选里只剩它自己；而想清空候选就得清空输入框，
                     清空又等于**把已绑定那个一起删了**（同一个串）。
                     用户原话：「选中之后必须删除清空才能更换其他标签，无法通过逗号选中多个」。
                     ⇒ 药丸承载**已绑定**，草稿框**永远是空的**（候选永远全量），
                     逗号 / 分号 / 回车 / 失焦即落一颗；`form.bindings` 仍是逗号串（后端
                     `_split_metrics` 逐字认它），药丸只是这份串的**显示**。 -->
                <div v-for="r in slotRows" :key="r.key" class="rpt-bind">
                  <label :for="'rb-' + r.key">{{ r.heading }} · {{ r.label }}</label>
                  <div class="rpt-bind-box">
                    <!-- 只在**字典读到了**（`dictState === 'ok'`）且查无此名时才标红：
                         字典没读到时是「未核对」，⛔ 不是「字典里没有」（拿没做的检查当结论）。 -->
                    <span v-for="(n, i) in _bindingNames(r.key)" :key="n + '#' + i" class="rpt-chip"
                          :class="{ bad: dictState === 'ok' && !metricLookup(n) }">
                      {{ n }}<button type="button" class="rpt-chip-x" :title="'移除 ' + n"
                              @click="dropBinding(r.key, i)">×</button>
                    </span>
                    <!-- 🔴 有了药丸就**不再显示提示语**（用户 2026-10-28：「选中一个之后就不要
                         还显示提示文字吧」）—— 那片字挨着药丸，看着像"已经填进去的内容"。
                         ⚠️ 但草稿框**仍要占满剩下的那一行**（`flex:1`，⛔ 别按"有药丸就收窄"）：
                         原生 `<datalist>` 那个向下的小箭头画在**输入框的右端**，框一收窄，
                         箭头就跑到整格的中间去了（用户当天第二句就是这么发现的）。 -->
                    <input :id="'rb-' + r.key" v-model="drafts[r.key]" class="rpt-in rpt-bind-draft"
                           list="rpt-metric-list"
                           :placeholder="_bindingNames(r.key).length
                             ? ''
                             : '指标名或 id；多个用逗号分隔'"
                           @keydown="onBindKey($event, r.key)"
                           @change="commitDraft(r.key)"
                           @blur="commitDraft(r.key)" />
                  </div>
                  <span class="rpt-bstate" :class="bindingState(r.key)">{{ bindingText(r.key) }}</span>
                </div>
                <!-- 原生 `datalist`：可搜索、可自由输入，且**弹层由浏览器画在 DOM 之外**
                     ⇒ 不会被 `.rpt-view` 的滚动容器裁掉（本仓踩过那一类）。 -->
                <datalist id="rpt-metric-list">
                  <option v-for="m in metricOptions" :key="m.id" :value="m.name"
                          :label="(m.category ? m.category + ' · ' : '') + (m.definition || '')" />
                </datalist>
              </div>
              <p v-else class="rpt-hint">这份模板没有指标槽位。</p>

              <!-- 🔴 结果槽位**在计划里绑不了**：它引用的是「对话里刚查好的那条结果」，
                   而后台定时执行时**没有上一次查询**。硬绑一个 qid = 每次跑都指向不存在的结果。
                   ⇒ 如实说清，⛔ 不给一个注定落空的输入框。 -->
              <p v-if="resultRows.length" class="rpt-hint">
                还有 {{ resultRows.length }} 个<b>结果槽位</b>（{{ resultRows.join('、') }}）引用对话里的数据：
                只能在<b>对话</b>里用，计划绑不了。
              </p>
            </div>
          </section>

          <!-- ② 周期与收件人 —— 只有管理员填：计划会在后台以**创建者身份**长期反复取数。 -->
          <section v-if="canPlan" class="rpt-group">
            <button type="button" class="rpt-ghead" :aria-expanded="openGroups.sched"
                    @click="toggleGroup('sched')">
              <span class="rpt-gnum">②</span>
              <span class="rpt-gtitle">周期与收件人</span>
              <span class="rpt-gsum">{{ form.cron || '未设周期' }} · {{ recipientCount }} 位收件人</span>
              <span class="rpt-gchev" aria-hidden="true">▾</span>
            </button>
            <div v-show="openGroups.sched" class="rpt-gbody">
              <div class="rpt-form">
                <label for="rpt-name">名称</label>
                <input id="rpt-name" v-model="form.name" class="rpt-in" placeholder="这份计划在列表里叫什么" />

                <label for="rpt-cron">执行周期</label>
                <input id="rpt-cron" v-model="form.cron" class="rpt-in"
                       placeholder="5 段 cron，例如 0 8 * * 1（每周一 08:00）" />
                <span></span>
                <span class="rpt-hint">分 时 日 月 周 · 建议 {{ cur.periodic_default || '—' }}</span>

                <label for="rpt-visual">视觉风格</label>
                <select id="rpt-visual" v-model="form.visual" class="rpt-in">
                  <option value="">跟随模板（默认）</option>
                  <option v-for="t in themes" :key="t.name" :value="t.name">{{ t.label }}</option>
                </select>
                <span></span>
                <span class="rpt-hint">留空 = 跟随模板（只改颜色，不改版式）</span>

                <label for="rpt-cover">封面与页码</label>
                <select id="rpt-cover" v-model="form.cover" class="rpt-in">
                  <option value="">跟随模板（默认）</option>
                  <option value="1">加封面页 + 页眉页脚页码</option>
                  <option value="0">不加封面</option>
                </select>
                <span></span>
                <span class="rpt-hint">只对 <b>docx</b> 生效</span>

                <label for="rpt-rcpt">收件人</label>
                <!-- 🆕 7c「多选 chip」：填过的每个人一颗，点 × 摘掉。
                     🔴 真值仍然只有一份 —— `form.recipients` 那个逗号串（保存路径不变）；
                     `rcptDraft` 只是"正在打的这一段"。⛔ 别新开一个数组当真值，
                     那会让"保存时到底发了什么"多出一个来源。 -->
                <div class="rpt-chips" id="rpt-rcpt">
                  <span v-for="who in recipientsParsed()" :key="who" class="rpt-chip">
                    {{ who }}<button type="button" class="rpt-chip-x"
                                    :title="'移除 ' + who" :aria-label="'移除 ' + who"
                                    @click="removeRecipient(who)">×</button>
                  </span>
                  <input v-model="rcptDraft" class="rpt-chip-in"
                         placeholder="用户名或邮箱，回车添加；留空 = 只发给自己"
                         aria-label="添加收件人"
                         @keydown="onRecipientKey" @blur="addRecipients()" />
                </div>
                <span></span>
                <span class="rpt-hint">本空间用户名或邮箱；留空 = 只发给自己</span>
              </div>
              <details class="rpt-note">
                <summary>说明</summary>
                <p>保存时会校验「接下来 7 天里至少触发一次」—— 写得出语法但永不触发的组合会被拦下。
                   填错了不会立刻发信，保存计划后才会。邮箱收件人只发邮件，没有站内通知。</p>
              </details>
            </div>
          </section>

          <!-- 🆕 B2 模板结构（可选）—— 只有**能存计划**的人才改：
               结构存在计划行上，⛔ 不改平台模板、⛔ 不影响别的计划。
               放在①②之后：先填数、后改骨架，改骨架是少数情况。 -->
          <section v-if="canPlan" class="rpt-group">
            <button type="button" class="rpt-ghead" :aria-expanded="openGroups.struct"
                    @click="toggleGroup('struct')">
              <span class="rpt-gnum">③</span>
              <span class="rpt-gtitle">模板结构</span>
              <span class="rpt-gsum">{{ struct ? '已改 ' + struct.length + ' 章' : '出厂结构' }}</span>
              <span class="rpt-gchev" aria-hidden="true">▾</span>
            </button>
            <div v-show="openGroups.struct" class="rpt-gbody">
              <!-- 组标题的摘要已经是「出厂结构 / 已改 N 章」⇒ 这里⛔ 不再重复一遍 -->
              <details class="rpt-note">
                <summary>说明</summary>
                <p>改章节名、增删章节与槽位；⛔ 不动平台模板，也⛔ 不影响别的计划。
                   <b>槽位名改了以后，原来的绑定会跟着搬到新名字下。</b></p>
              </details>

              <div v-if="!struct" class="rpt-actions" style="margin:0 0 10px;">
                <button class="tk-btn" @click="editStructure">改成自定义结构</button>
              </div>

              <template v-else>
                <div class="rpt-struct">
                  <div v-for="(sec, si) in struct" :key="'st' + si" class="rpt-struct-sec">
                    <div class="rpt-struct-head">
                      <span class="tk-dim">第 {{ si + 1 }} 章</span>
                      <input v-model="sec.heading" class="rpt-in" maxlength="40"
                             :aria-label="'第 ' + (si + 1) + ' 章标题'"
                             @focus="onHeadingFocus(sec)" @change="onHeadingChange(sec)" />
                      <label class="rpt-struct-check">
                        <input type="checkbox" v-model="sec.narrative" /> 让模型写一段
                      </label>
                      <button class="tk-btn rpt-x" :disabled="struct.length <= 1"
                              @click="removeSection(si)">删掉这章</button>
                    </div>
                    <!-- 🆕 每章的写作要求（`narrative_hint`）—— **勾了「让模型写一段」才有意义**，
                         所以只在勾上时出现。它进的是这一章叙述那一段的提示词，
                         ⛔ 不改取数（取哪些数由 ① 的绑定决定），也⛔ 覆盖不了平台红线。 -->
                    <div v-if="sec.narrative" class="rpt-struct-hint">
                      <label :for="'rpt-nh' + si">写作要求</label>
                      <input :id="'rpt-nh' + si" v-model="sec.narrative_hint" class="rpt-in"
                             maxlength="200"
                             :aria-label="'第 ' + (si + 1) + ' 章的写作要求'"
                             placeholder="可留空 —— 例：先给结论，再列两条原因，最后一句提示风险" />
                      <span class="rpt-hint">{{ String(sec.narrative_hint || '').length }}/200</span>
                    </div>
                    <div v-for="(lb, li) in sec.slots" :key="'st' + si + '-' + li"
                         class="rpt-struct-slot">
                      <input v-model="sec.slots[li]" class="rpt-in" maxlength="40"
                             :aria-label="'第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 名称'"
                             @focus="onLabelFocus(sec, li)" @change="onLabelChange(sec, li)" />
                      <button class="tk-btn rpt-x" @click="removeSlot(sec, li)">删掉</button>
                    </div>
                    <button class="tk-btn" @click="addSlot(sec)">+ 加一个槽位</button>
                  </div>
                </div>
                <div class="rpt-actions" style="margin:0 0 8px;">
                  <button class="tk-btn" :disabled="struct.length >= 20" @click="addSection">
                    + 加一章
                  </button>
                  <button class="tk-btn" @click="resetStructure">恢复出厂结构</button>
                </div>
                <!-- 🔴 结构不合法时**当场说**并挡住保存：服务端也会 400，
                     但让人等到点保存才知道，等于白填一遍。 -->
                <p v-if="structErr" class="rpt-hint warn">结构还有问题：{{ structErr }}</p>
              </template>
            </div>
          </section>

          <!-- ④ 叙述文风 —— 🔴 **所有人都能用**（后端：任何登录用户都能建自己的文风）。
               它只决定**每章那一段叙述怎么写**（一次模型调用），⛔ 不改取数、不改图表。
               放在最后：大多数人不用改它，但"看不到提示词"曾经是用户的原话问题。 -->
          <section class="rpt-group">
            <button type="button" class="rpt-ghead" :aria-expanded="openGroups.prompt"
                    @click="toggleGroup('prompt')">
              <span class="rpt-gnum">④</span>
              <span class="rpt-gtitle">叙述文风</span>
              <span class="rpt-gsum">{{ promptSummary }}</span>
              <span class="rpt-gchev" aria-hidden="true">▾</span>
            </button>
            <div v-show="openGroups.prompt" class="rpt-gbody">
              <div class="rpt-form">
                <label for="rpt-prompt">文风</label>
                <select id="rpt-prompt" v-model="form.prompt_id" class="rpt-in">
                  <option value="">不用文风（只用平台红线）</option>
                  <option v-for="p in reportPrompts" :key="p.id" :value="p.id">
                    {{ p.name }}（{{ p.mine ? '我建的' : (p.scope === 'tenant' ? '空间公共' : '他人个人') }}）
                  </option>
                </select>
                <span></span>
                <span class="rpt-hint">只影响每章的叙述那段，不改取数与图表。</span>
              </div>

              <!-- 🆕 批 B（PRD §5.4）：两遍式叙述开关。三态 —— 留空 = **跟随模板**。
                   🔴 拨它会把结构**固化**成这份计划自己的：服务端的覆盖格式里「只钉开关」
                   不存在（`apply_override` 要求带 `sections`）⇒ 拨一下就不再跟随模板章节。
                   这件事必须**当场**说出来，⛔ 让人以为只是换了个写法。 -->
              <div class="rpt-form">
                <label for="rpt-2pass">两遍式叙述</label>
                <select id="rpt-2pass" v-model="form.two_pass" class="rpt-in"
                        @change="onTwoPass">
                  <option value="">跟随模板（现在是{{ templateTwoPass ? '开' : '关' }}）</option>
                  <option value="1">开 —— 先逐章写，再写总述</option>
                  <option value="0">关 —— 一次写全篇</option>
                </select>
                <span></span>
                <span class="rpt-hint">
                  开 = 每章各调一次模型（更贴数据、更贵）；关 = 一次写全篇。
                  <b v-if="struct && form.two_pass !== ''">拨过它 ⇒ 结构固化，模板改章节不再跟随。</b>
                </span>
              </div>

              <!-- 🔴 读不到列表 ≠ 平台没有文风：两句话必须分开说，
                   并且**仍然可用**「不用文风」生成（⛔ 别把整屏弄成不可用）。 -->
              <p v-if="promptsErr" class="rpt-hint warn">
                文风列表没读到（{{ promptsErr }}）—— 仍可用「不用文风」生成。
                <button class="tk-btn" style="margin-left:6px;" @click="loadReportPrompts">重试</button>
              </p>
              <!-- 计划钉的文风不在可见范围（被删 / 是别人的个人文风）⇒ 保存会被服务端 400 挡下，
                   在这里**先**说清楚，⛔ 让人点保存才发现。 -->
              <p v-else-if="form.prompt_id && !promptPicked" class="rpt-hint warn">
                这份计划选的文风已不在你的可见范围里（可能被删了，或是别人的个人文风）。
                请重新选一条，或选「不用文风」。
              </p>
              <p v-else-if="promptPicked" class="rpt-hint">
                {{ promptPicked.description || '（这条文风没有写说明）' }}
                <span class="tk-dim">· v{{ promptPicked.version }}</span>
                <button v-if="canEditPrompt(promptPicked)" class="tk-btn"
                        style="margin-left:6px;" :disabled="promptBusy" @click="editPrompt">编辑</button>
              </p>

              <!-- 新建 / 编辑同一份内联表单（⛔ 不弹窗：`.rpt-view` 是滚动容器）。 -->
              <div v-if="promptDraft" class="rpt-promptform">
                <div class="rpt-form">
                  <label for="rpt-p-name">名称</label>
                  <input id="rpt-p-name" v-model="promptDraft.name" class="rpt-in" maxlength="64"
                         placeholder="叫得出来就行，例：对外报送口吻" />
                  <label for="rpt-p-desc">说明</label>
                  <input id="rpt-p-desc" v-model="promptDraft.description" class="rpt-in"
                         maxlength="200" placeholder="一句话：这份文风适合什么场合（可留空）" />
                  <label for="rpt-p-body">文风正文</label>
                  <textarea id="rpt-p-body" v-model="promptDraft.system_prompt"
                            class="rpt-in rpt-textarea" maxlength="2000" rows="8"
                            placeholder="例：面向领导，先给结论；数字后面补一句为什么；不写推测。"></textarea>
                  <span></span>
                  <span class="rpt-hint">≤2000 字 · 平台合规红线会自动追加，⛔ 不用重复写。</span>
                </div>
                <div class="rpt-actions" style="margin:0 0 8px;">
                  <button class="tk-btn primary" :disabled="promptBusy" @click="savePrompt">
                    {{ promptBusy ? '正在保存…' : (promptDraft.id ? '保存修改' : '建这条文风') }}
                  </button>
                  <button class="tk-btn" :disabled="promptBusy" @click="promptDraft = null">取消</button>
                  <span v-if="promptErr" class="rpt-hint warn" style="margin:0;">{{ promptErr }}</span>
                </div>
              </div>
              <div v-else class="rpt-actions" style="margin:0 0 8px;">
                <button class="tk-btn" @click="newPrompt">＋ 新建我的文风</button>
                <span v-if="promptErr" class="rpt-hint warn" style="margin:0;">{{ promptErr }}</span>
              </div>

              <!-- 红线是**平台写的**，只读。不摆出来的话，用户改完没生效只会以为平台坏了。 -->
              <details v-if="promptsRedline" class="rpt-note">
                <summary>平台红线（只读，每次都会自动附加）</summary>
                <pre class="rpt-redline">{{ promptsRedline }}</pre>
              </details>
            </div>
          </section>
        </div>

        <div class="rpt-actions">
          <button class="tk-btn go" :disabled="running" @click="runNow">
            <span v-html="Icons.play"></span> {{ running ? '正在生成…' : '先试一次' }}
          </button>
          <button v-if="canPlan" class="tk-btn primary" :disabled="saving || !!structErr"
                  @click="save">
            {{ saving ? '正在保存…' : (editing ? '保存修改' : '保存为定期计划') }}
          </button>
          <button v-if="canPlan && editing" class="tk-btn" @click="cancelEdit">取消编辑</button>
          <!-- 🆕 预览：只取数 + 画图，不落运行记录、不导出、不发信。
               用户之前的原话是「我到现在没有看到任何的图表」—— 生成后只有一行回执，
               内容要去「文件」屏下载才看得见 ⇒ 这一屏必须能直接看数与图。 -->
          <!-- 🔴 必须**显式传 `false`**：`@click="previewNow"` 会把 MouseEvent 当参数，
               于是每次预览都去调一次模型（20~45s），而用户以为只是看看数。 -->
          <button class="tk-btn" :disabled="running || previewing" @click="previewNow(false)">
            {{ previewing ? '正在预览…' : '预览（不发信）' }}
          </button>
        </div>

        <!-- 预览面板：章节 → 槽位表格 + 图。⛔ 不写叙述（那是一次模型调用）。 -->
        <div v-if="previewOut" class="rpt-prev">
          <div class="rpt-prev-head">
            <b>{{ previewOut.title || '预览' }}</b>
            <span class="tk-dim">{{ previewOut.narrative_note
              || '只核对数与图；不生成文件、不发信，文字叙述在生成报告时写。' }}</span>
          </div>
          <!-- 🆕 批 4（规格 S4-1）：数值校验是**三态**，⛔ 别合并成一句。
               ① 跑了、有告警 ⇒ 橙色条（不阻断：正文照原样，导出不被拦）；
               ② 跑了、没写出来 ⇒ 说清原因 + 说清"核对没做"；
               ③ 没跑 ⇒ 明说"核对没执行"，并给一个当场跑一次的入口。 -->
          <div v-if="previewOut.narrative_ran && (previewOut.narrative_warnings || []).length"
               class="rpt-gaps">
            <b>⚠️ 数值校验：{{ previewOut.narrative_warnings.length }} 章有可疑数字</b>
            <div>{{ previewOut.narrative_warnings.join('；') }}</div>
            <div class="tk-dim">只是提示：正文照原样保留、导出不被拦 —— 以表格里的数为准。</div>
          </div>
          <div v-else-if="previewOut.narrative_ran && previewOut.narrative_error" class="rpt-gaps">
            <b>叙述没写成</b>：{{ previewOut.narrative_error }} —— 因此<b>数值核对没有做</b>。
          </div>
          <div v-else-if="previewOut.narrative_ran" class="rpt-hint">
            叙述已写；逐章数值核对<b>通过</b>（没有"在本章数据里找不到出处"的数字）。
          </div>
          <div v-else class="rpt-hint">
            ⓘ 这一跑<b>没有写叙述</b> ⇒ <b>数值核对没有执行</b>。
            <button type="button" class="tk-btn rpt-prev-narrbtn" :disabled="previewing"
                    @click="previewNow(true)">连叙述一起预览（调一次模型，约 20~45s）</button>
          </div>
          <div v-if="previewOut.gaps && previewOut.gaps.length" class="rpt-gaps">
            <b>⚠️ 缺数据（{{ previewOut.gaps.length }} 处）</b>：{{ previewOut.gaps.join('；') }}
          </div>
          <div v-if="previewOut.chart_failures && previewOut.chart_failures.length" class="rpt-gaps">
            <b>图表没画出来</b>：{{ previewOut.chart_failures.join('；') }}
          </div>
          <div v-for="(sec, si) in previewBlocks" :key="'pv' + si" class="rpt-prev-sec">
            <div class="rpt-prev-h">{{ sec.heading }}</div>
            <!-- 🆕 批 4（规格 S4-2）：告警**行内**贴在那一章下面，⛔ 不删原文、⛔ 不整块抹掉。 -->
            <div v-if="previewWarnOf(sec.heading)" class="rpt-prev-warn">
              ⚠️ 本章叙述里有数字在数据里找不到出处：{{ previewWarnOf(sec.heading) }}
            </div>
            <div v-if="sec.narrative" class="rpt-prev-narr">{{ sec.narrative }}</div>
            <div v-for="(b, bi) in sec.blocks" :key="'pvb' + si + '-' + bi" class="rpt-prev-slot">
              <div class="rpt-prev-label">
                {{ b.label }}<span v-if="b.metric" class="tk-dim"> · {{ b.metric }}</span>
              </div>
              <div v-if="!b.ok" class="rpt-prev-gap">⚠️ 缺数据：{{ b.reason }}</div>
              <template v-else>
                <!-- 🆕 BR-6：上期对比。🔴 只在**真比得了**时后端才给这个键
                     （签名不同 / 上期是文本 / 同一期跑两遍 ⇒ 没有这行），
                     ⛔ 前端不许自己拿两列数去凑一个"变化"。 -->
                <div v-if="b.compare" class="rpt-prev-cmp">
                  上期对比 ·「{{ b.compare.column }}」：{{ b.compare.prev_period || '上一次' }}
                  {{ cmpNum(b.compare.prev) }} → 本次 {{ cmpNum(b.compare.cur) }}，
                  <span v-if="b.compare.delta === null">上期为 0，不计算变化率</span>
                  <span v-else>变化 {{ (b.compare.delta > 0 ? '+' : '') + Number(b.compare.delta).toFixed(1) }}%</span>
                </div>
                <table v-if="b.columns && b.columns.length" class="rpt-prev-tbl">
                  <thead><tr><th v-for="(c, ci) in b.columns" :key="ci">{{ c }}</th></tr></thead>
                  <tbody>
                    <tr v-for="(row, ri) in b.rows" :key="ri">
                      <td v-for="(cell, ci) in row" :key="ci">
                        {{ cell === null || cell === '' ? '—' : cell }}
                      </td>
                    </tr>
                  </tbody>
                </table>
                <div v-if="b.row_count > (b.rows || []).length" class="tk-dim">
                  只显示前 {{ (b.rows || []).length }} 行（执行器返回 {{ b.row_count }} 行）
                </div>
                <img v-if="b.chart_key && previewOut.images[b.chart_key]"
                     class="rpt-prev-img" :src="previewOut.images[b.chart_key]"
                     :alt="b.label + ' 图表'" />
                <!-- 🔴 没图就说"没有图"：⛔ 沉默会让用户以为是没加载完。 -->
                <div v-else class="tk-dim rpt-prev-nochart">这个槽位没有图（没声明维度或推不出轴）。</div>
              </template>
            </div>
          </div>

          <!-- 🆕 批 5（规格 S4-4）：预览页底部两个出口。
               🔴 审计详情是**已有**那个弹窗（批 D），⛔ 不另开一份"预览版审计"：
               它读的就是运行记录，而一次没生成的预览根本没有运行记录。 -->
          <div class="rpt-prev-foot">
            <button type="button" class="tk-btn" @click="openExportCfg">导出配置</button>
            <button type="button" class="tk-btn" :disabled="!lastRunId"
                    @click="lastRunId && openAuditById(lastRunId)">审计详情</button>
            <span v-if="!lastRunId" class="tk-dim">
              先「先试一次」生成一次，才有运行记录可审计
            </span>
          </div>
        </div>

        <!-- 生成回执：🔴 `ok=false` 也是 HTTP 200 ⇒ **必须看这个字段**。 -->
        <div v-if="genOut" class="rpt-gen" :class="genOut.ok ? 'ok' : 'bad'">
          <template v-if="genOut.ok">
            <div><b>已生成</b>{{ genOut.title ? '：' + genOut.title : '' }}
              <span v-if="genOut.filename" class="tk-dim"> · {{ genOut.filename }}</span>
            </div>
            <div class="tk-dim">已归档到「文件」屏与「定期报告」会话。
              <span v-if="genOut.run_id">
                运行记录 <a class="rpt-link" href="#" @click.prevent="openAuditById(genOut.run_id)">#{{ genOut.run_id }}</a>
              </span>
            </div>
            <!-- 🆕 7c：试跑完**当场**能给到产物。以前只有"运行记录 #id"可点，
                 想看这份长什么样的人得自己去「文件」屏翻（而文件按创建者列，
                 他翻到的可能是自己上周传的东西）。 -->
            <div v-if="genOut.run_id" class="rpt-actions" style="margin-top:6px">
              <a class="tk-btn" :href="app.reportRunFileUrl(genOut.run_id)" download
                 :title="'下载 ' + (genOut.filename || '这一份')">下载这份</a>
              <button class="tk-btn" @click="app.activeTab = 'files'"
                      title="到「文件」屏预览版面（图表 / 表格按真实排版渲染）">去「文件」屏预览</button>
            </div>
            <!-- 槽位缺数据是**合法**结果，不是失败 —— 但必须让用户看见"哪几个没取到数"，
                 否则他会以为报告是完整的。 -->
            <div v-if="genOut.gaps && genOut.gaps.length" class="rpt-gaps">
              <b>⚠️ 缺数据（{{ genOut.gaps.length }} 处）</b>：{{ genOut.gaps.join('；') }}
            </div>
            <div v-if="genOut.chart_failures && genOut.chart_failures.length" class="rpt-gaps">
              <b>图表没画出来的槽位</b>：{{ genOut.chart_failures.join('；') }}
            </div>
            <!-- 叙述是"锦上添花"：失败不影响数据，但用户有权知道这份为什么没有那段文字。 -->
            <div v-if="genOut.narrative_error" class="rpt-gaps">
              <b>叙述没生成</b>：{{ genOut.narrative_error }}
            </div>

            <!-- 🔴 「先试一次」**不发邮件**（送达只在计划到点触发时发生）。填了收件人
                 却什么都不提示，用户会以为已经发出去了 —— 这正是 2026-10-28 报上来的
                 那件事。所以这里要么说清"没发"，要么给一个当场发的出口。 -->
            <div v-if="recipientsParsed().length" class="rpt-gaps">
              <b>这份还没有发给收件人</b>：「先试一次」只生成文件、不发邮件。
              <!-- 🔴 配不出 SMTP 时**在点之前**就指路：点一次再看到失败，用户已经
                   白等了一轮，而"这封信注定发不出去"是服务端当场就知道的事。 -->
              <div v-if="mailState === 'missing'" class="rpt-smtp-fix">
                <b>本空间还没有可用的发信配置</b>：{{ mailReason }}
                <a class="rpt-link" :href="SMTP_CONSOLE_URL" target="_blank" rel="noopener"
                   @click="draftSave()">去配置邮件 ↗</a>
                <span class="tk-dim">（新标签页打开，这一页的填写不会丢；配好保存后回来点「刷新」，再发一次。）</span>
              </div>
              <div class="rpt-actions" style="margin-top:6px">
                <button v-if="canPlan" class="tk-btn primary" :disabled="sending"
                        @click="sendNow">
                  {{ sending ? '正在发送…' : `发送给 ${recipientsParsed().length} 位收件人` }}
                </button>
                <span v-else class="tk-dim">发邮件需要管理员操作，或保存成定期计划让它自动发。</span>
              </div>
            </div>
            <div v-if="sendOut" class="rpt-gaps">
              <!-- 🔴 「已发送」必须拆成**三条腿**。原来只有一句「已发送 N 位」，
                   而"只写了站内铃铛（这人没填邮箱）"也被算进去 —— 2026-10-28 用户
                   看着「已发送 1 位」，一封邮件都没收到，就是被这句糊住的。 -->
              <template v-if="sendTally.mail">
                <div>
                  <b>邮件已交寄 {{ sendTally.mail }} 位</b>
                  <span class="tk-dim">（发件服务器已收下 —— 进不进收件箱还取决于对方地址对不对、
                    是否被判成垃圾邮件）</span>
                </div>
                <div v-for="r in sendOut.results.filter(x => x.ok && channelOf(x) !== 'inbox')"
                     :key="'m' + r.who" class="tk-dim">· {{ r.who }}</div>
              </template>
              <template v-if="sendTally.inbox">
                <div>
                  <b>仅站内通知 {{ sendTally.inbox }} 位</b>
                  <span class="tk-dim">（这些人没填邮箱，只会出现在铃铛里 —— ⛔ 没有邮件）</span>
                </div>
                <div v-for="r in sendOut.results.filter(x => x.ok && channelOf(x) === 'inbox')"
                     :key="'i' + r.who" class="tk-dim">· {{ r.who }}</div>
              </template>
              <template v-if="sendTally.failed">
                <div>
                  <b>⚠️ {{ sendTally.failed }} 位没发出去</b>：
                  <span v-for="r in sendOut.results.filter(x => !x.ok)" :key="'f' + r.who">
                    {{ r.who }}（{{ r.reason }}）
                  </span>
                </div>
                <!-- 配 SMTP 要离开这一屏（门户是另一套 SPA）⇒ 新标签页打开，
                     原来的回执与「发送」按钮都还在。回来直接再点一次即可，
                     ⛔ 不用重新生成报告。 -->
                <div v-if="smtpInSendOut" class="rpt-smtp-fix">
                  <a class="rpt-link" :href="SMTP_CONSOLE_URL" target="_blank" rel="noopener"
                     @click="draftSave()">去配置邮件 ↗</a>
                  <span class="tk-dim">（新标签页打开；填过的绑定 / 收件人已自动存成本机草稿，
                    配好回来再点一次「发送」即可，不用重新生成。）</span>
                </div>
              </template>
            </div>
          </template>
          <div v-else><b>没有生成成功</b>：{{ genOut.error || '服务端没有给出原因' }}</div>
        </div>
      </section>

      <!-- 没选模板时的右栏：两句话回答"这一屏能干什么"。 -->
      <section v-else class="rpt-sec rpt-pane-empty">
        <h3 class="rpt-h3">先选一份模板</h3>
        <p class="rpt-hint">
          没有合适的？用
          <button type="button" class="rpt-link" @click="openWizard">向导</button>
          从问题和指标反推一份。
        </p>
      </section>
        </main>
      </div>
    </template>

    <!-- ══════════════════════════════════════════════════════════════ 计划 -->
    <section v-else-if="tab === 'plans'" class="rpt-sec">
      <div class="rpt-sechead">
        <h3 class="rpt-h3">定期计划</h3>
        <button v-if="canPlan" class="tk-btn" @click="startNewPlan">＋ 新建计划</button>
      </div>

      <div v-if="planState === 'loading'" class="tk-dim">正在读取计划…</div>
      <div v-else-if="planState === 'error'" class="chat-banner err" style="margin:0;">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div><b>计划读取失败</b><br>{{ planErr }}</div>
        <button class="tk-btn" @click="loadPlans">重试</button>
      </div>
      <div v-else-if="!plans.length" class="tk-dim">
        还没有定期计划{{ canPlan ? ' —— 在「模板库」里选一份模板、填好绑定与周期后保存。' : '。' }}
      </div>
      <!-- 🆕 R3：计划 = **表格**（一行看完：哪份、什么状态、什么时候再来、发给谁）。
           展开行才放收件人逐个 / 创建者 / 失败原因 / 绑定与视觉 —— 这些是"要处理时"才看的，
           ⛔ 不在默认视野里铺四行字。 -->
      <div v-else class="rpt-tablewrap">
        <table class="rpt-table rpt-plans">
          <thead>
            <tr>
              <th>名称</th><th>模板</th><th>状态</th><th>周期</th>
              <th>下次执行</th><th>收件人</th><th class="rpt-th-act">操作</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="p in plans" :key="p.id">
              <tr class="rpt-tr" :class="{ open: openPlanId === p.id }"
                  tabindex="0" @click="togglePlanRow(p)"
                  @keydown.enter.prevent="togglePlanRow(p)">
                <td class="rpt-td-name">
                  <span class="rpt-caret" aria-hidden="true">▸</span>{{ p.name || p.report_id }}
                  <!-- 失败过的计划在名称后留一个标记：不展开也看得出"这条出过事"。 -->
                  <span v-if="p.last_error" class="rpt-flag"
                        :title="p.last_status === 'failed' ? '上次执行失败' : '上次执行有问题'">!</span>
                </td>
                <td>{{ templateName(p.report_id) }}</td>
                <td><span class="rpt-st" :class="planStateCls(p)">{{ planStateText(p) }}</span></td>
                <td><code>{{ p.cron }}</code></td>
                <td>{{ nextFireText(p) }}</td>
                <td>{{ (p.recipients || []).length ? (p.recipients || []).length + ' 人' : '—' }}</td>
                <!-- 操作列挂 `@click.stop`：点按钮⛔ 不该顺手把行展开/收起。 -->
                <td class="rpt-td-act" @click.stop>
                  <!-- 🆕 7c「立即跑一次」：让人**先看见**这份长什么样，再决定要不要留着定时。
                       🔴 它不发信、也不写计划行（服务端 `run_plan_once` 的三条纪律）；
                       回执落在**展开行**里，所以点完必须顺手把行展开。 -->
                  <button class="tk-btn" :disabled="runningPlan === p.id" @click="runPlanNow(p)"
                          title="按这条计划立刻生成一份（不发邮件、不改动「上次执行」那些状态）">
                    {{ runningPlan === p.id ? '正在跑…' : '跑一次' }}
                  </button>
                  <button class="tk-btn" :disabled="busyPlan === p.id" @click="togglePlan(p)">
                    {{ p.enabled ? '停用' : '启用' }}
                  </button>
                  <button class="tk-btn" @click="editPlan(p)">编辑</button>
                  <!-- 🆕 7c「复制为新计划」：同一份模板/绑定/收件人，换个周期再来一条。
                       它**不落库**，只是把表单填好（⛔ 别做成"点一下就多出一条计划"：
                       多出来的那条会立刻开始按原周期发信）。 -->
                  <button class="tk-btn" @click="copyPlan(p)"
                          title="按这条计划填好一份新的（不会立刻保存，也不会立刻发信）">复制</button>
                  <!-- 🔴 删除是**武装态**（第一次点只换字），与文件屏同一条纪律：
                       定时计划删掉就没了，而误点一下的代价是「以后每周都不再来了」。
                       ⚠️ 样式必须同时写 `.armed` 与 `.armed:hover`（见 `agent.css` 那段）。 -->
                  <button class="tk-btn danger" :class="{ armed: armedDel === p.id }" @click="delPlan(p)">
                    {{ armedDel === p.id ? '再点一次确认删除' : '删除' }}
                  </button>
                </td>
              </tr>

              <tr v-if="openPlanId === p.id" class="rpt-tr-detail">
                <td colspan="7">
                  <div class="rpt-row-head">
                    <span class="tk-dim">收件人：</span>
                    <span v-for="who in (p.recipients || [])" :key="who" class="rpt-chip">{{ who }}</span>
                    <span v-if="!(p.recipients || []).length" class="tk-dim">（无）</span>
                    <span class="tk-dim">创建者：{{ p.created_by }}</span>
                    <span v-if="p.last_run_at" class="tk-dim">上次跑：{{ relTime(p.last_run_at) }}</span>
                  </div>
                  <!-- 失败原因原样显示：定时任务最坏的形态是「每周静默不出」，
                       而这条错误是用户唯一能看到的失败证据。 -->
                  <div v-if="p.last_error" class="rpt-gaps">
                    <b>{{ p.last_status === 'failed' ? '上次失败' : '上次的问题' }}</b>：{{ p.last_error }}
                  </div>
                  <!-- 🆕 7c：手工试跑的回执。🔴 `ok=false` 也可能 HTTP 200（同 `/generate`）
                       ⇒ 判据是这个布尔，⛔ 不是请求有没有报错。 -->
                  <div v-if="runOut && runOut.planId === p.id && !runOut.ok" class="rpt-gaps">
                    <b>这次没有生成</b>：{{ runOut.error || '原因不明（服务端没给）' }}
                  </div>
                  <div v-else-if="runOut && runOut.planId === p.id" class="rpt-row-head">
                    <span class="tk-dim">已生成：</span>
                    <span>{{ runOut.title }}</span>
                    <span v-if="runOut.run_id" class="tk-dim">· 运行记录 #{{ runOut.run_id }}</span>
                    <span v-if="runOut.gaps && runOut.gaps.length" class="tk-dim">
                      · {{ runOut.gaps.length }} 个槽位缺数据（明细在运行记录里）
                    </span>
                    <!-- 🔴 附件按**创建者**作用域列 ⇒ 点按钮的人不是创建者时，
                         他能在运行记录里看到这条，但文件不在他的「文件」屏里。
                         ⛔ 别说成"下载一下就有"。 -->
                    <span class="tk-dim">· 产物归档在 {{ runOut.owner }} 的「文件」里</span>
                  </div>
                  <div class="rpt-row-head">
                    <span class="tk-dim">槽位绑定：</span>
                    <span class="tk-dim">{{ bindingSummary(p.bindings) }}</span>
                  </div>
                  <div class="rpt-row-head">
                    <span class="tk-dim">视觉：{{ p.visual || '跟随模板' }}</span>
                    <span class="tk-dim">· 封面：{{ coverText(p.cover) }}</span>
                    <!-- 🆕 S4：二态用**服务端**判据 `follows_template`（后端按
                         `spec_override` 空不空算）。⛔ 别在前端自己数键：两处各算一遍，
                         迟早一处改了一处没改 —— 那时屏幕上写"跟随"，跑的却是 fork。 -->
                    <span class="tk-dim">· 结构：{{ p.follows_template === false
                      ? '自定义（fork，不随模板变）' : '跟随模板' }}</span>
                    <span class="tk-dim">· 文风：{{ p.prompt_name || '不用' }}</span>
                  </div>
                  <div v-if="p.prompt_drift" class="rpt-gaps">
                    <b>文风提示词</b>：{{ p.prompt_drift }}
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </section>

    <!-- ══════════════════════════════════════════════════════════ 运行记录 -->
    <section v-else class="rpt-sec">
      <h3 class="rpt-h3">运行记录</h3>
      <p class="rpt-hint">每次生成（对话 / 即时 / 定时）都留一行，失败也在。点开看每个槽位取到了什么。</p>

      <div v-if="runState === 'loading'" class="tk-dim">正在读取运行记录…</div>
      <div v-else-if="runState === 'error'" class="chat-banner err" style="margin:0;">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div><b>运行记录读取失败</b><br>{{ runErr }}</div>
        <button class="tk-btn" @click="loadRuns">重试</button>
      </div>
      <div v-else-if="!runs.length" class="tk-dim">还没有运行记录。</div>
      <!-- 🆕 R3：运行记录 = 表格（时间 / 触发 / 模板 / 状态 / 谁），点行展开逐槽位证据。
           🔴 失败也在表里，⛔ 不筛掉 —— 证据链的价值就在于"坏的那次也留痕"。
           ⚠️ 没有「缺口」「耗时」两列：运行记录行**根本没存这两个数**
           （`report/store.py::list_runs` 只回 id/report_id/trigger/status/title/username/
           error/created_at）。要加列得先加字段 + 迁移，⛔ 别在前端用别的数凑一列。 -->
      <div v-else class="rpt-tablewrap">
        <table class="rpt-table rpt-runs">
          <thead>
            <tr>
              <th>时间</th><th>触发</th><th>模板 / 标题</th><th>状态</th><th>谁</th>
              <th class="rpt-th-act">明细</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="r in runs" :key="r.id">
              <tr class="rpt-tr" :class="{ open: auditRow && auditRow.id === r.id }"
                  tabindex="0" @click="openAudit(r)"
                  @keydown.enter.prevent="openAudit(r)">
                <td class="rpt-td-name">
                  <span class="rpt-caret" aria-hidden="true">▸</span>{{ r.created_at }}
                </td>
                <td>{{ triggerText(r.trigger) }}</td>
                <td>{{ r.title || templateName(r.report_id) }}</td>
                <!-- 🔴 三档不是两档：`partial` = 有槽位缺数据但整份出来了，
                     把它写成「成功」是谎报「一份都没有缺」。 -->
                <td><span class="rpt-st" :class="runStatusCls(r.status)">{{ runStatusText(r.status) }}</span></td>
                <td>{{ r.username }}</td>
                <td class="rpt-td-act">
                  <!-- 🆕 BR-5：产物下载。`has_file` 由服务端给（`''` = 没有归档文件，
                       归档失败 / 早于本次升级那次 / 生成时没落盘），⛔ 别用 status 反推
                       「成功就一定有文件」。 -->
                  <!-- 🔴 `@click.stop`：整行 `@click` 是「看审计」，不拦就一点下载
                       顺手把审计详情也展开/收起（本仓在报告屏踩过一次）。 -->
                  <a v-if="r.has_file" class="rpt-dl"
                     :href="app.reportRunFileUrl(r.id)" download
                     :title="'下载 #' + r.id + ' 的产物'"
                     @click.stop>下载</a>
                  <span class="rpt-act-sep" v-if="r.has_file"> · </span>
                  {{ auditRow && auditRow.id === r.id ? '审计详情已打开' : '看审计' }} · #{{ r.id }}
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </section>


    <!-- ══════════════════════════════════════════ 指标预览弹窗（🆕 批 B / PRD §5.3）
       🔴 `Teleport` 到 body：`.rpt-view` 是**滚动容器**，里面放 `position:absolute/fixed`
       的浮层会被它的 overflow 裁掉（本仓在能力包那屏踩过）。
       🔴 **点遮罩不关闭**（PRD §6）：mask 上刻意**不挂** `@click.self` —— 这里数字多，
       手一抖点偏就把正在看的东西关了。只认右上角那个 ✕ / 底部「关闭」。
       📌 弹窗内容**全部只读**：这里的数是"报告里会出现的那一份"，不许在这里改口径。 -->
  <Teleport to="body">
    <div v-if="pvCand" class="rpt-pv-mask" role="dialog" aria-modal="true"
         :aria-label="'指标预览：' + pvCand.name">
      <div class="rpt-pv">
        <div class="rpt-pv-head">
          <span class="rpt-st" :class="pvCand.preview.ok ? 'ok' : 'warn'">
            {{ pvCand.preview.ok ? '跑通' : '跑不通' }}
          </span>
          <b class="rpt-pv-name">指标预览｜{{ pvCand.name }}</b>
          <button type="button" class="tk-btn rpt-pv-x" aria-label="关闭预览"
                  @click="closePreview">✕</button>
        </div>

        <div class="rpt-pv-tabs" role="tablist">
          <button v-for="t in PV_TABS" :key="t.key" type="button" role="tab"
                  class="rpt-pv-tab" :class="{ on: pvTab === t.key }"
                  :aria-selected="pvTab === t.key ? 'true' : 'false'"
                  @click="setPvTab(t.key)">{{ t.label }}</button>
        </div>

        <!-- 🔴 跑不通的主因**常驻在 Tab 外**：默认停在第一个 Tab（口径说明）时，那一页
             本来没有数也没有图 —— 少了这条横幅，"跑不通"会被读成"这条没问题"。 -->
        <div v-if="!pvCand.preview.ok" class="rpt-pv-alert">
          <b>这条口径跑不通</b>：{{ pvCand.preview.reason || '服务端没有给出原因' }}
          —— 先解决它，⛔ 别在跑不通的口径上建报告。
        </div>

        <!-- ① 口径说明 -->
        <div v-if="pvTab === 'def'" class="rpt-pv-body">
          <p class="rpt-pv-def">{{ pvCand.definition || '（这条口径没有写人话定义）' }}</p>
          <div class="rpt-form rpt-pv-kv">
            <span class="tk-dim">表达式</span><code class="rpt-sql">{{ pvCand.expr }}</code>
            <span class="tk-dim">取数表</span><span>{{ pvCand.default_table || '—' }}</span>
            <span class="tk-dim">时间列</span><span>{{ pvCand.time_column || '—' }}</span>
            <span class="tk-dim">统计粒度</span><span>{{ pvGrain }}</span>
            <!-- 🔴 时间窗口说的是**这次试跑真取的那一段**：`_preview` 只传分组维度、
                 不带起止时间 ⇒ 这里⛔ 把向导里填的日期写上去（那是"以后会取"的一段）。 -->
            <span class="tk-dim">时间窗口</span><span>{{ pvWindow }}</span>
            <span class="tk-dim">分组维度</span>
            <span>{{ (pvCand.dimensions || []).length ? pvCand.dimensions.join('、') : '—' }}</span>
            <span class="tk-dim">来源</span>
            <span>{{ pvCand.source === 'library' ? '指标库（治理过的口径）' : '按表结构推的草案' }}</span>
            <span class="tk-dim">状态</span>
            <span class="rpt-pv-state">
              <span class="rpt-st" :class="pvCand.metric_id ? 'ok' : 'warn'">
                {{ pvCand.metric_id ? '已落库' : '待确认' }}
              </span>
              <em>{{ pvCand.metric_id ? '指标库里已有的口径' : '还没写进指标库 —— 向导「确认」那一步才建' }}</em>
            </span>
            <span class="tk-dim">指标 id</span>
            <span>{{ pvCand.metric_id || '（确认这一步会新建）' }}</span>
          </div>
        </div>

        <!-- ② 执行 SQL —— 这里显示的是**服务端真跑的那一句**（限行后的），⛔ 不用模板拼一份。 -->
        <div v-else-if="pvTab === 'sql'" class="rpt-pv-body">
          <div v-if="pvCand.preview.sql" class="rpt-pv-sqlbar">
            <button type="button" class="tk-btn" @click="copyPvSql">复制 SQL</button>
            <span class="tk-dim" role="status">{{ pvCopied === 'ok' ? '已复制到剪贴板' : (pvCopied === 'fail' ? '复制失败 —— 手动选中上面那段文字' : '') }}</span>
          </div>
          <pre v-if="pvCand.preview.sql" class="rpt-pv-sql">{{ pvCand.preview.sql }}</pre>
          <p v-else class="rpt-hint">
            这条口径连 SQL 都没编译出来 —— {{ pvCand.preview.reason || '原因未给出' }}
          </p>
          <!-- 🔴 这是路径-A 的承诺：报告里的数**不由大模型改写 SQL** 得到。
               删掉这句，用户会以为"AI 报告"和对话里的自由 SQL 是同一条路。 -->
          <p class="rpt-hint">
            只读：上报的就是这一句 SQL（含数据权限与列权限），<b>不改写 SQL</b>，模型只写正文。
          </p>
        </div>

        <!-- ③ 样例数据 —— 最多 20 行（服务端 `PREVIEW_ROWS` 限死），⛔ 不在这里翻页。 -->
        <div v-else-if="pvTab === 'rows'" class="rpt-pv-body">
          <div v-if="!pvCand.preview.ok" class="rpt-gaps">
            跑不通：{{ pvCand.preview.reason || '执行失败（服务端没有给出原因）' }}
          </div>
          <p v-else-if="!pvCand.preview.rows.length" class="rpt-hint">
            能跑通，但一行数据都没有（空表，或者过滤条件太严）。
          </p>
          <template v-else>
            <div class="rpt-pv-tablewrap">
              <table class="rpt-wiz-table">
                <thead>
                  <tr><th v-for="h in pvCand.preview.columns" :key="h">{{ h }}</th></tr>
                </thead>
                <tbody>
                  <tr v-for="(row, ri) in pvCand.preview.rows" :key="ri">
                    <td v-for="(cell, ci) in row" :key="ci">{{ cell === null ? '（空）' : cell }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
          <!-- 🔴 三件事必须**分开**说，⛔ 合成一句"已处理"：
               耗时要说清是**执行**那一段；行数是**取回来的**行数（`truncated` 只表示"还有更多"）；
               脱敏这条路径**没有**脱敏（只读 SQL 直连，不走指标执行器那层）。 -->
          <div class="rpt-pv-meta">
            <span>耗时 {{ pvCand.preview.elapsed_ms }} ms</span>
            <span>取回 {{ pvCand.preview.row_count }} 行<template v-if="pvCand.preview.truncated">（还有更多，只取前 20 行）</template></span>
            <span>{{ pvCand.preview.rls_applied ? '已按数据权限过滤' : '这次查询没附加数据权限条件' }}</span>
            <span v-if="(pvCand.preview.masked_columns || []).length">
              已脱敏：{{ pvCand.preview.masked_columns.join('、') }}
            </span>
            <span v-else class="rpt-pv-warn">
              未脱敏（这条路径直接取原始值；报告导出走的是另一条）
            </span>
          </div>
        </div>

        <!-- ④ 图表预览 —— option 是**服务端**拼好的（`build_option`），这里只负责画。
             ⛔ 前端不许建 option：两份实现会漂成"弹窗里的图和报告里的图不是同一张"。
             ⇒ 图表类型下拉**不重建 option**，只是换用服务端算好的另一份（`chart.options[kind]`）；
                「表格视图」就是那张样例数据表，压根没有图。 -->
        <div v-else class="rpt-pv-body">
          <div class="rpt-pv-chartbar">
            <label class="tk-dim" for="rpt-pv-kind">图表类型</label>
            <select id="rpt-pv-kind" :value="pvKind" @change="setPvKind($event.target.value)">
              <option v-for="k in PV_KINDS" :key="k.key" :value="k.key">{{ k.label }}</option>
            </select>
            <span class="tk-dim">导出 docx 时图会转成图片嵌进去 —— Word 里点不动，但数是对的。</span>
          </div>
          <template v-if="pvCand.preview.ok">
            <table v-if="pvKind === 'table'" class="rpt-wiz-table">
              <thead><tr><th v-for="h in pvCand.preview.columns" :key="h">{{ h }}</th></tr></thead>
              <tbody>
                <tr v-for="(row, ri) in pvCand.preview.rows.slice(0, 20)" :key="ri">
                  <td v-for="(cell, ci) in row" :key="ci">{{ cell === null ? '（空）' : cell }}</td>
                </tr>
              </tbody>
            </table>
            <!-- 🔴 `:key` 跟着类型走：换类型必须换一个**新**节点。复用同一个 div 时，
                 ECharts 的 `init` 可能落在一份还没 dispose 的实例上（异步 load 的竞态），
                 而它只丢一行 console 警告。 -->
            <div v-else-if="pvKindOpt" :key="pvKind" ref="pvChartEl" class="rpt-pv-chart"></div>
            <p v-else class="rpt-hint">
              {{ pvKindWhy || ((pvCand.preview.chart && pvCand.preview.chart.reason)
                 || '这条口径没有可画的图') }}
            </p>
          </template>
          <p v-else class="rpt-hint">先让它跑通 —— 没有数据就没有图。</p>
        </div>

        <div class="rpt-pv-foot">
          <button type="button" class="tk-btn" @click="closePreview">关闭</button>
          <!-- 🔴 这两颗**只改内存**（`wizSel`），⛔ 不调任何保存接口：
               写库的唯一路径是向导底部的「确认 N 条 → 生成结构与绑定」。 -->
          <button type="button" class="tk-btn" :disabled="!pvSelected"
                  @click="pvUnpick">取消选用</button>
          <button type="button" class="tk-btn rpt-pv-pick" :disabled="!pvCanPick"
                  @click="pvPick">✅ 确认选用该指标</button>
          <span class="tk-dim">{{ pvFootHint }}</span>
        </div>
      </div>
    </div>
  </Teleport>

  <!-- ══════════════════════════════════════ 导出配置（🆕 批 5 / 规格 §8）
       🔴 同样 `Teleport` 到 body（`.rpt-view` 是滚动容器），**点遮罩不关闭**。
       🔴 三处**如实置灰并写明原因**（用户拍板："先做能立刻做的"）：
       · 自动目录 —— 全仓没有 TOC 域，勾上也只会拿到一份没有目录的文档；
       · 文末审计摘要 —— 文档侧没有这块渲染（审计摘要在「审计详情」里看）；
       · 保存为计划 —— 写计划全仓只有右栏那一份载荷（`save()`），这里再存一次就是第二份。
       ⛔ 不要"点了没反应"或者"点了悄悄不生效"：灰着那颗旁边就把原因写出来。 -->
  <Teleport to="body">
    <div v-if="expOpen" class="rpt-exp-mask" role="dialog" aria-modal="true"
         aria-label="导出配置">
      <div class="rpt-exp">
        <div class="rpt-exp-head">
          <b>导出配置</b>
          <span class="tk-dim">这次导出用；⛔ 不改模板</span>
          <button type="button" class="tk-btn rpt-pv-x" aria-label="关闭导出配置"
                  @click="expOpen = false">✕</button>
        </div>

        <div class="rpt-exp-body">
          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">版式</label>
            <div class="rpt-exp-row">
              <label v-for="o in EXP_LAYOUTS" :key="o.key" class="rpt-exp-opt">
                <input type="radio" name="rpt-exp-lay" :value="o.key"
                       v-model="expLayout" :disabled="expBusy" />
                {{ o.label }}
              </label>
            </div>
            <p class="rpt-exp-note">
              brief / official 只在 docx 里完整生效（字体、编号、落款）；选它们时 PDF 会灰掉。
            </p>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">格式</label>
            <div class="rpt-exp-row">
              <label v-for="o in EXP_FORMATS" :key="o.key" class="rpt-exp-opt">
                <input type="radio" name="rpt-exp-fmt" :value="o.key"
                       v-model="expFmt" :disabled="expBusy || !expFmtOk(o.key)" />
                {{ o.label }}
              </label>
            </div>
            <p v-if="expFmtWhy" class="rpt-exp-note warn">{{ expFmtWhy }}</p>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">文档附属</label>
            <label class="rpt-exp-opt">
              <input type="checkbox" checked disabled /> 自动目录
              <span class="tk-dim">— 全仓没有目录域（TOC），勾了也只会得到一份没有目录的文档</span>
            </label>
            <label class="rpt-exp-opt">
              <input type="checkbox" v-model="expRange" /> 每章追加数据区间
            </label>
            <label class="rpt-exp-opt">
              <input type="checkbox" disabled /> 文末审计摘要
              <span class="tk-dim">— 文档侧没有这块渲染，审计摘要在「审计详情」里看</span>
            </label>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">落款（brief / official 才出现）</label>
            <div class="rpt-exp-row">
              <input class="rpt-in" v-model="expUnit" maxlength="40"
                     placeholder="出具单位（留空 = 空间名）" aria-label="出具单位" />
              <span class="tk-dim">报告日期：运行时刻自动写，⛔ 不可改</span>
            </div>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">告警输出策略</label>
            <div class="rpt-exp-row">
              <label class="rpt-exp-opt">
                <input type="radio" name="rpt-exp-warn" value="1" v-model="expWarnDoc" />
                文档内追加
              </label>
              <label class="rpt-exp-opt">
                <input type="radio" name="rpt-exp-warn" value="0" v-model="expWarnDoc" />
                仅页面
              </label>
            </div>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-opt">
              <input type="checkbox" disabled /> 保存为计划
              <span class="tk-dim">
                — 写计划的路径只有右栏那一份载荷；在这里再存一次 = 第二份要各自维护的载荷
              </span>
            </label>
          </div>
        </div>

        <div class="rpt-exp-foot">
          <span class="tk-dim rpt-exp-sum">{{ expSummary }}</span>
          <button type="button" class="tk-btn" @click="expOpen = false">取消</button>
          <button type="button" class="tk-btn" :disabled="expBusy" @click="expPreview">
            预览生成
          </button>
          <button type="button" class="tk-btn rpt-pv-pick" :disabled="expBusy"
                  @click="expConfirm">✅ 确认导出</button>
        </div>
      </div>
    </div>
  </Teleport>

  <!-- ══════════════════════════════════════ 审计详情（🆕 批 D / PRD §5.7）
       🔴 **五 Tab 全部只读**：这里看到的是"这次运行真实用了什么"—— 结构与调用都是既成事实，
       不在这里改口径/改结构（要改去计划与模板）。
       🔴 同样 `Teleport` 到 body（`.rpt-view` 是滚动容器）；**点遮罩不关闭**（PRD §6）。
       🔴 每一块都有三态：读出来了 / 采了但是空 / **当初就没采**（`*_error` 有话说）
       —— ⛔ 把第三态渲染成"0 条"，那是在替一次没做的检查背书。 -->
  <Teleport to="body">
    <div v-if="auditRow" class="rpt-aud-mask" role="dialog" aria-modal="true"
         :aria-label="'审计详情：#' + (audHead.id || '')">
      <div class="rpt-aud">
        <div class="rpt-aud-head">
          <span v-if="audHead.status" class="rpt-st" :class="runStatusCls(audHead.status)">
            {{ runStatusText(audHead.status) }}
          </span>
          <b class="rpt-aud-name">审计详情</b>
          <span class="tk-dim">#{{ audHead.id }}</span>
          <!-- 🆕 批 6（A1）：来自哪条计划。⛔ 不显示计划名 —— 名字改过，
               审计要回答的是"当时是哪一个"，id 才不会漂。 -->
          <span v-if="audHead.plan_id" class="rpt-chip">计划 #{{ audHead.plan_id }}</span>
          <span class="tk-dim">{{ audHead.created_at }}</span>
          <button type="button" class="tk-btn rpt-pv-x" aria-label="关闭审计详情"
                  @click="closeAudit">✕</button>
        </div>

        <div class="rpt-aud-tabs" role="tablist">
          <button v-for="t in AUD_TABS" :key="t.key" type="button" role="tab"
                  class="rpt-pv-tab" :class="{ on: audTab === t.key }"
                  :aria-selected="audTab === t.key ? 'true' : 'false'"
                  @click="setAudTab(t.key)">{{ t.label }}</button>
        </div>

        <div class="rpt-aud-body">
          <div v-if="audit.state === 'loading'" class="tk-dim">正在读取这次运行的审计内容…</div>
          <div v-else-if="audit.state === 'error'" class="rpt-gaps">
            <b>审计内容读取失败</b>：{{ audit.err || '服务端没有给出原因' }}
          </div>
          <template v-else-if="audit.data">
            <!-- ① 概要：这次是谁、什么时候、因何触发、跑成什么样 -->
            <div v-if="audTab === 'base'" class="rpt-aud-kv">
              <span class="tk-dim">标题</span>
              <span>{{ audit.data.title || '（没有标题）' }}</span>
              <span class="tk-dim">模板</span>
              <span>{{ templateName(audit.data.report_id) }}
                <span class="tk-dim">（v{{ audit.data.report_version || '—' }}）</span></span>
              <span class="tk-dim">触发</span><span>{{ triggerText(audit.data.trigger) }}</span>
              <span class="tk-dim">发起人</span><span>{{ audit.data.username || '（系统）' }}</span>
              <span class="tk-dim">期次</span>
              <span>{{ audit.data.period_text || '未识别时间区间' }}</span>
              <span class="tk-dim">运行时间</span><span>{{ audit.data.created_at }}</span>
              <span class="tk-dim">状态</span>
              <span>{{ runStatusText(audit.data.status) }}</span>
              <template v-if="audit.data.error">
                <span class="tk-dim">失败原因</span>
                <!-- 🔴 原样显示，⛔ 折叠进"详情"里 —— 定时报告最坏的形态是"每周静默不出"。 -->
                <span class="rpt-aud-err">{{ audit.data.error }}</span>
              </template>
            </div>

            <!-- 🆕 批 6（A2）：统计汇总 —— 每个数都是**已采集的那份证据**算出来的 -->
            <div v-if="audTab === 'base'" class="rpt-aud-sec">
              <div class="rpt-blockhead">统计汇总</div>
              <div v-if="audit.data.sections_error" class="rpt-gaps">
                逐槽位证据没读出来（{{ audit.data.sections_error }}）⇒ 这四项**没有分母**，
                ⛔ 不显示成 0。
              </div>
              <div v-else class="rpt-aud-kv">
                <span class="tk-dim">取到数</span><span>{{ audStats.okSlots }} 个槽位</span>
                <span class="tk-dim">缺数据</span><span>{{ audStats.gapSlots }} 个槽位</span>
                <span class="tk-dim">缺口 / 告警</span>
                <span>{{ audStats.gaps }} / {{ audStats.warnings }} 条</span>
                <span class="tk-dim">叙述调用</span><span>{{ audStats.calls }} 次</span>
              </div>
            </div>

            <!-- 🆕 批 6（A2）：合规清单。三态：✅ 有据可查 / ⚠️ 这次没做 / 未知 -->
            <div v-if="audTab === 'base'" class="rpt-aud-sec">
              <div class="rpt-blockhead">合规清单</div>
              <div v-for="(c, i) in audCompliance" :key="i" class="rpt-aud-check">
                <span class="rpt-st" :class="c.s">{{ c.t }}</span>
                <span class="tk-dim">{{ c.note }}</span>
              </div>
            </div>

            <!-- 🆕 批 6（A2）：产物。下载走 run_id（⛔ 不把 attachment_id 交给界面） -->
            <div v-if="audTab === 'base'" class="rpt-aud-sec">
              <div class="rpt-blockhead">产物</div>
              <a v-if="audit.data.has_file" class="tk-btn"
                 :href="app.reportRunFileUrl(audHead.id)" download>下载本次 docx</a>
              <span v-else class="tk-dim">
                这次没有留下文件（失败或被中断的跑次不会产出文档）
              </span>
            </div>

            <!-- ② 章节与槽位：逐章逐槽取到数 / 缺数据 + 行数 + 数据权限 + SQL -->
            <div v-else-if="audTab === 'sections'">
              <!-- 证据不完整要单独说：⛔ 别让"读不出来"长成"每个槽位都成功"。 -->
              <div v-if="audit.data.sections_error" class="rpt-gaps">
                <b>这次没有逐槽位证据</b>：{{ audit.data.sections_error }}
              </div>
              <div v-if="!audit.data.sections.length && !audit.data.sections_error"
                   class="tk-dim">这次没有留下槽位结果。</div>
              <!-- 🆕 批 6（A3）：规格要「逐槽位耗时」，而**运行记录里没有存**这项。
                   ⛔ 不按整次总耗时均摊（那是编的），如实说没有。 -->
              <p v-if="audit.data.sections.length" class="rpt-hint">
                ⓘ 逐槽位耗时不记录（只有行数与状态），⛔ 不按整次耗时均摊 —— 那是编的。
              </p>
              <div v-for="(sec, i) in audit.data.sections" :key="i" class="rpt-block">
                <div class="rpt-blockhead">{{ sec.heading || '（无标题章节）' }}</div>
                <div v-if="!(sec.slots || []).length" class="tk-dim">这一章没有槽位（纯叙述）。</div>
                <div v-for="(s, j) in (sec.slots || [])" :key="j" class="rpt-slot">
                  <div class="rpt-row-head">
                    <span class="tk-dim">{{ j + 1 }}</span>
                    <span class="rpt-st" :class="s.ok ? 'ok' : 'warn'">{{ s.ok ? '取到数' : '缺数据' }}</span>
                    <span class="rpt-name">{{ s.label }}</span>
                    <span v-if="s.metric" class="tk-dim">指标：{{ s.metric }}</span>
                    <span v-if="s.ok" class="tk-dim">{{ s.row_count }} 行</span>
                    <span v-if="s.kind" class="rpt-chip">{{ slotKindText(s.kind) }}</span>
                  </div>
                  <div v-if="!s.ok && s.reason" class="rpt-gaps">{{ s.reason }}</div>
                  <div v-if="s.rls_applied || (s.masked_columns || []).length" class="rpt-row-head">
                    <span v-if="s.rls_applied" class="rpt-chip">已按数据权限过滤</span>
                    <span v-if="(s.masked_columns || []).length" class="rpt-chip">
                      已脱敏：{{ s.masked_columns.join('、') }}
                    </span>
                  </div>
                  <details v-if="s.sql" class="rpt-sqlbox">
                    <summary>看这个槽位的 SQL</summary>
                    <code class="rpt-sql">{{ s.sql }}</code>
                  </details>
                </div>
              </div>
            </div>

            <!-- ③ 缺口与告警 -->
            <div v-else-if="audTab === 'gaps'">
              <div v-if="audit.data.alerts_error" class="rpt-gaps">
                <b>缺口与告警没读出来</b>：{{ audit.data.alerts_error }}
              </div>
              <template v-else>
                <div v-if="!audit.data.gaps.length && !audit.data.warnings.length" class="tk-dim">
                  这次没有记录到缺口或告警。
                </div>
                <div v-for="(g, i) in audit.data.gaps" :key="'g' + i" class="rpt-gaps">⚠️ {{ g }}</div>
                <div v-for="(w, i) in audit.data.warnings" :key="'w' + i" class="rpt-aud-warn">· {{ w }}</div>
              </template>
            </div>

            <!-- ④ 叙述调用：每次 LLM 调用一条（单遍 / 两遍式各章） -->
            <div v-else-if="audTab === 'llm'">
              <div v-if="audit.data.llm_calls_error" class="rpt-gaps">
                <b>LLM 调用记录没读出来</b>：{{ audit.data.llm_calls_error }}
              </div>
              <div v-else-if="!audit.data.llm_calls.length" class="tk-dim">
                这次没有记录到叙述调用。
              </div>
              <table v-else class="rpt-table rpt-aud-llm">
                <thead>
                  <tr><th>#</th><th>模式</th><th>覆盖章节</th><th>提示字数</th><th>输出字数</th><th>耗时</th><th>结果</th></tr>
                </thead>
                <tbody>
                  <tr v-for="(c, i) in audit.data.llm_calls" :key="i">
                    <td>{{ i + 1 }}</td>
                    <td>{{ c.mode === 'two_pass' ? '两遍式' : '单遍' }}</td>
                    <td>{{ (c.sections || []).length ? c.sections.join('、') : '—' }}</td>
                    <td>{{ c.prompt_chars }}</td>
                    <td>{{ c.out_chars }}</td>
                    <td>{{ c.elapsed_ms }} ms</td>
                    <td>
                      <span class="rpt-st" :class="c.ok ? 'ok' : 'warn'">{{ c.ok ? '成功' : '失败' }}</span>
                      <div v-if="!c.ok && c.error" class="rpt-gaps">{{ c.error }}</div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <!-- ⑤ 生效结构：这次真正用的那份 spec（不是模板、不是计划表单） -->
            <div v-else-if="audTab === 'spec'">
              <div v-if="audit.data.spec_snapshot_error" class="rpt-gaps">
                <b>生效结构没读出来</b>：{{ audit.data.spec_snapshot_error }}
              </div>
              <div v-else-if="!specText" class="tk-dim">这次没有留下生效结构快照。</div>
              <template v-else>
                <p class="rpt-hint">
                  这次运行<b>真正用到</b>的结构（三层叠完）；⛔ 不是模板库那份，也不是表单上填的。
                </p>
                <div class="rpt-row-head">
                  <button type="button" class="tk-btn" @click="copySpecJson">复制 JSON</button>
                  <span class="tk-dim" role="status">
                    {{ audCopied === 'ok' ? '已复制到剪贴板'
                      : (audCopied === 'fail' ? '复制失败 —— 手动选中下面那段文字' : '') }}
                  </span>
                </div>
                <pre class="rpt-aud-json">{{ specText }}</pre>
              </template>
            </div>
          </template>
        </div>

        <div class="rpt-aud-foot">
          <button type="button" class="tk-btn" @click="closeAudit">关闭</button>
          <span class="tk-dim">全只读 —— 这里的内容是一次运行的既成事实；要改口径或结构请回计划与模板。</span>
        </div>
      </div>
    </div>
  </Teleport>

  </div>

</template>

<script setup>
import { ref, reactive, computed, nextTick, onBeforeUnmount, onMounted, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { relTime } from '../lib/reltime.js'
/* 🆕 批 B：预览弹窗的「图表」Tab。🔴 只用 `mountOption` 把**服务端给的** option 画出来，
   ⛔ 这里（或任何前端）都不建 option —— 见 `lib/chart.js` 模块头那条红线。 */
import { mountOption } from '../lib/chart.js'

/* 报告（B1d / BR-7）—— 定期报告的配置面。
   🔴 端点前缀是 `/api/v1/reports`（独立资源族），但**闸门是 agent 模块**
   （`api/routes_reports.py` 抬头）：所以这一屏跟着 `moduleOn` 出现在侧栏里，
   ⛔ 别把它挂到 `canConfigureExternal`（那是平台配置的档）—— 它读的是本空间的运行时数据。

   ## 为什么是三个页内 tab 而不是一张长表单
   挑模板 / 配计划 / 查历史是三件事，串在一条竖线上会让人以为"必须先填完上面才能看下面"。
   ⛔ 不加侧栏 tab（`App.vue` 的 `tabs` 被结构检查按 `indexOf` 钉着先后）。

   ## 🔴 三处刻意保留 / 修正的行为
   1. 删除计划仍是**武装态**（第一次点只换字），见 `delPlan`。
   2. 计划的 `last_error` **原样显示** —— 定时任务最坏的形态是"每周静默不出"。
   3. 运行状态是**三档**（`ok`/`partial`/`failed`）：`partial` 写成"成功"就是谎报。 */
const app = useAppStore()

/* 计划写面 = `admin`+（与后端 `_require_admin` 同档、与 `App.vue` 的 `canConfigAgent` 同阈值）。
   🔴 阈值写字面 100、不写角色名：与后端 `PERMISSIONS` 的级别同源。 */
const canPlan = computed(() => app.level >= 100)

const TABS = [
  { key: 'lib', label: '模板库' },
  { key: 'plans', label: '计划' },
  { key: 'runs', label: '运行记录' },
]
const tab = ref('lib')

const templates = ref([])
/* 🆕 S4：模板来源与写操作。🔴 判据一律用服务端下发的 `custom` / `editable`，
   ⛔ 别比对 id 前缀 —— 前缀是内部约定，改了就变成"按钮还在、点了 400"。 */
const tplBusy = ref(false)
const tplMsg = ref('')
const saveAsOpen = ref(false)
const saveAsName = ref('')
const delArmed = ref(false)
/* 🆕 视觉风格清单（随模板列表一起下发）。 */
const themes = ref([])
const tplState = ref('loading')   // loading | ok | error —— **三态**，见模板那段注释
const tplErr = ref('')
const picked = ref('')

/* 🆕 左栏状态：搜索 + 三档筛选。
   ⚠️ 筛选**不隐藏**缺模块的模板 —— 灰显 + `!` 角标（隐藏 = 用户不知道为什么没有他要的那份）。 */
const tplQuery = ref('')
const tplFilter = ref('all')
const TPL_FILTERS = [
  { key: 'all', label: '全部' },
  { key: 'ready', label: '可用' },
  { key: 'missing', label: '缺模块' },
]
const visibleTemplates = computed(() => {
  const q = tplQuery.value.trim().toLowerCase()
  const f = tplFilter.value
  return templates.value.filter((t) => {
    if (f === 'ready' && !t.modules_ready) return false
    if (f === 'missing' && t.modules_ready) return false
    if (!q) return true
    return [t.name, t.description, t.id].some((x) => String(x || '').toLowerCase().includes(q))
  })
})
function tplCount(key) {
  if (key === 'ready') return templates.value.filter((t) => t.modules_ready).length
  if (key === 'missing') return templates.value.filter((t) => !t.modules_ready).length
  return templates.value.length
}
/* 🔴 搜索/筛选后**当前选中项可能不在结果里** ⇒ 右栏保留，但顶部要说一句（U4）。
   ⛔ 别静默清掉选中：那等于用户在搜索框里打一个字就把填了一半的表单丢了。 */
const pickedNotInList = computed(() => !!picked.value && !!templates.value.length
  && !visibleTemplates.value.some((t) => t.id === picked.value))

/* 🆕 分组折叠：**默认只展开 ①**（用户 2026-10-29 拍板）。
   🔴 折叠≠隐藏：标题行带摘要；结构不合法 / 保存失败时自动展开出问题那组（U1）。 */
/* 🔴 三处必须同形：这里、`pickTemplate` 的复位、以及结构检查里钉的那份字面量。
   漏一个键 ⇒ `openGroups.prompt` 是 `undefined` ⇒ `v-show` 恒假 ⇒ **整组永远打不开**，
   而页面不报错（折叠标题还在，点了没反应）。 */
const openGroups = ref({ binds: true, sched: false, struct: false, prompt: false })
function toggleGroup(k) {
  openGroups.value = { ...openGroups.value, [k]: !openGroups.value[k] }
}

const plans = ref([])
const planState = ref('loading')
const planErr = ref('')

const runs = ref([])
const runState = ref('loading')
const runErr = ref('')

/* 指标候选。`dictState` 三态：读不到时**不许**把候选当空列表用 ——
   那会让"填不了"与"平台没有指标"看起来一样（同模板那三态一条理由）。 */
const metrics = ref([])
const dictState = ref('loading')
const dictErr = ref('')

/* 🆕 批 D：审计详情弹窗。
   🔴 `auditRow` 只用来"有没有打开"和首行摘要；**内容一律以 `audit.data` 为准**
   （从回执按 id 点进来时，那一行可能还不在列表里 ⇒ 没有 `status` / `created_at`）。 */
const auditRow = ref(null)
const audit = ref({ state: '', data: null, err: '' })
const audTab = ref('base')
const AUD_TABS = [
  { key: 'base', label: '概要' },
  { key: 'sections', label: '章节与槽位' },
  { key: 'gaps', label: '缺口与告警' },
  { key: 'llm', label: '叙述调用' },
  { key: 'spec', label: '生效结构' },
]
const audHead = computed(() => audit.value.data || auditRow.value || {})
const specText = computed(() => {
  const sn = (audit.value.data && audit.value.data.spec_snapshot) || null
  /* 空对象 ⇒ 空串（界面按"没有留下快照"说）；⛔ 别渲染成 `{}` 让人以为是"结构是空的"。 */
  return sn && Object.keys(sn).length ? JSON.stringify(sn, null, 2) : ''
})

/* ── 🆕 批 6：审计详情（规格 §9 A1~A6）的汇总与合规清单 ─────────────── */
const audCopied = ref('')
let _audCopiedTimer = null

/** 复制这次运行的 spec 快照原文。 */
async function copySpecJson() {
  if (!specText.value) return
  audCopied.value = await writeClipboard(specText.value)
  if (_audCopiedTimer) clearTimeout(_audCopiedTimer)
  _audCopiedTimer = setTimeout(() => { audCopied.value = '' }, 2500)
}

/** 统计汇总：**只用已采集的证据**数，⛔ 不拿总耗时/状态去反推。 */
const audStats = computed(() => {
  const d = audit.value.data || {}
  let okSlots = 0
  let gapSlots = 0
  let rls = 0
  let masked = 0
  for (const sec of (d.sections || [])) {
    for (const sl of (sec.slots || [])) {
      if (sl.ok) okSlots += 1
      else gapSlots += 1
      if (sl.rls_applied) rls += 1
      if ((sl.masked_columns || []).length) masked += 1
    }
  }
  return {
    okSlots, gapSlots, rls, masked,
    gaps: (d.gaps || []).length,
    warnings: (d.warnings || []).length,
    calls: (d.llm_calls || []).length,
  }
})

/** 合规清单。🔴 每一行都是三态：有据可查 / 这次没做 / 没读出来 ——
 *  ⛔ 不把"没做"渲染成"通过"（那是在替一次没发生的检查背书）。 */
const audCompliance = computed(() => {
  const d = audit.value.data || {}
  const st = audStats.value
  const out = []
  out.push(d.sections_error
    ? { t: '逐槽位证据', s: 'warn', note: `没读出来：${d.sections_error}` }
    : { t: '逐槽位证据', s: 'ok',
        note: `${st.okSlots + st.gapSlots} 个槽位逐个留证（取到数 ${st.okSlots} / 缺数据 ${st.gapSlots}）` })
  out.push(st.rls
    ? { t: '数据权限', s: 'ok', note: `${st.rls} 个槽位按数据权限过滤过` }
    : { t: '数据权限', s: 'warn',
        note: '这次没有槽位触发权限过滤 —— 不等于没有权限约束（也可能规则没配）' })
  out.push(st.masked
    ? { t: '脱敏', s: 'ok', note: `${st.masked} 个槽位有列被脱敏` }
    : { t: '脱敏', s: 'warn', note: '没有槽位报告脱敏列 —— 不等于没有敏感列' })
  if (d.alerts_error) {
    out.push({ t: '缺口如实标注', s: 'warn', note: `缺口记录没读出来：${d.alerts_error}` })
  } else {
    out.push(st.gaps
      ? { t: '缺口如实标注', s: 'warn', note: `${st.gaps} 条缺口已写进文档与运行记录` }
      : { t: '缺口如实标注', s: 'ok', note: '这次没有缺口' })
  }
  /* 🔴 数值核对的三态：两遍式才做；单遍式/没写叙述 ⇒ **没做**（⛔ 说成通过）。 */
  if (!st.calls) {
    out.push({ t: '叙述数值核对', s: 'warn', note: '这次没写叙述或没留下调用记录 ⇒ 核对没有执行' })
  } else if ((d.llm_calls || []).some((c) => c.mode === 'two_pass')) {
    out.push(st.warnings
      ? { t: '叙述数值核对', s: 'warn', note: `${st.warnings} 条数字在数据里找不到出处` }
      : { t: '叙述数值核对', s: 'ok', note: '已逐章核对，没有可疑数字' })
  } else {
    out.push({ t: '叙述数值核对', s: 'warn', note: '单遍式不核对数字 ⇒ 这项没有执行' })
  }
  return out
})

/* 🆕 R3：计划表行展开（一次只开一行，与运行记录同一套交互）。 */
const openPlanId = ref('')
function togglePlanRow(p) {
  openPlanId.value = openPlanId.value === p.id ? '' : p.id
}

/* 窄屏滚到右栏（<1080px 时主从是上下堆叠）。`behavior:'auto'` 刻意不用 smooth：
   本仓出现过"容器上的 `scroll-behavior:smooth` 把所有 scrollTop= 变成动画"。 */
function _scrollPaneIntoView() {
  setTimeout(() => {
    const el = document.querySelector('.rpt-pane')
    if (el) el.scrollIntoView({ block: 'start', behavior: 'auto' })
  }, 0)
}

/* 下次执行：停用的计划**永远不跑** ⇒ 写「已停用」，⛔ 不给一个时间；
   服务端算不出来（空串）也如实说，⛔ 不编。 */
function nextFireText(p) {
  if (!p || !p.enabled) return '已停用'
  return p.next_fire_at || '算不出来'
}

/* 展开行里的绑定概览。`display_bindings` 已把 metric id 换成**当前名字**，
   这里只做"填了几个、叫什么"的摘要（多指标槽位值是逗号串）。 */
function bindingSummary(b) {
  const names = []
  for (const v of Object.values(b || {})) {
    const s = String(Array.isArray(v) ? v.join(',') : v || '').trim()
    if (!s) continue
    for (const x of s.split(/[,，;；]/)) {
      const t = x.trim()
      if (t) names.push(t)
    }
  }
  if (!names.length) return '还没有绑定 —— 运行时每个槽位都会显示「⚠️ 缺数据」'
  const head = names.slice(0, 8).join('、')
  return names.length > 8 ? `${head} 等 ${names.length} 个` : `${head}（${names.length} 个）`
}

/* 计划的 `cover` 是三态：`null` = 跟随模板。⛔ 别把 null 说成"不加封面"。 */
function coverText(v) {
  if (v === null || v === undefined) return '跟随模板'
  return v ? '加封面' : '不加封面'
}

const form = ref({ name: '', cron: '', recipients: '', bindings: {}, visual: '', cover: '',
                   prompt_id: '',
                   /* 🆕 批 B：两遍式叙述，三态 —— `''` = 跟随模板（⛔ 别回填成模板的值：
                      那样"跟随"就被焊死成一个具体值，模板以后改它也不跟了）。 */
                   two_pass: '' })
const editing = ref('')          // 正在编辑的计划 id；空 = 新建

/* 🆕 ④ 叙述文风。`reportPrompts` 是**列表形状**（每条只有 80 字 `preview`）——
   编辑前必须走 `getReportPrompt` 拿全文，⛔ 别拿 preview 回填（见 store 那段注释）。 */
const reportPrompts = ref([])
const promptsRedline = ref('')
const promptsErr = ref('')
const promptDraft = ref(null)    // null = 收起；否则 `{ id, name, description, system_prompt }`
const promptBusy = ref(false)
const promptErr = ref('')

const promptPicked = computed(() => reportPrompts.value
  .find((p) => p.id === form.value.prompt_id) || null)
const promptSummary = computed(() => {
  if (promptsErr.value) return '列表没读到'
  const p = promptPicked.value
  return p ? p.name : '不用文风'
})
/* 能否改这条：个人模板只有建它的人能改；空间公共的只有管理员能改。
   ⚠️ 列表形状里**没有** `can_edit`（`_shape()` 只给 `mine`/`scope`），所以这里算；
   服务端才是真值（越权会 403），这里只是别把必然失败的按钮画出来。 */
function canEditPrompt(p) {
  return !!p && (!!p.mine || (p.scope === 'tenant' && canPlan.value))
}
const note = ref('')
const err = ref('')
const saving = ref(false)
const running = ref(false)
const busyPlan = ref('')
/** 🆕 7c：哪条计划正在「跑一次」（按钮文字跟着变，⛔ 不叠第二次请求）。 */
const runningPlan = ref('')
/** 🆕 7c：手工试跑的回执。⚠️ 带 `planId` —— 只画在**那条**计划的展开行里，
 *  否则点了 A、展开 B，会以为 B 跑过了。 */
const runOut = ref(null)
const sending = ref(false)       // 「发送给收件人」进行中
const sendOut = ref(null)        // 逐人送达结果 `{results, sent, failed}`
const armedDel = ref('')         // 武装了删除的那条计划的 id（一次一个）
const genOut = ref(null)         // 生成回执（`ok` 可能为 false —— 见模板那段）
/** 🆕 批 5：预览面板「审计详情」要看的那次运行 —— ⛔ 别拿别的运行顶。 */
const lastRunId = computed(() => String((genOut.value && genOut.value.run_id) || ''))
const previewOut = ref(null)     // 🆕 屏上预览（只取数与图；不落库、不发信）
const previewing = ref(false)

/* SMTP 配不出来时给的**修复入口**：门户的「推送」弹窗（`PUT /email-schedule`）。
   深链 `?open=email-smtp` 在 `static/js/app.js` 末尾的 mount 前置位里认。 */
const SMTP_CONSOLE_URL = '/?open=email-smtp'

/* 判据 = 服务端回来的原因串里带 `SMTP`，⛔ 不是前端自己猜"配没配"：
   后端那一族措辞全部含 `SMTP`（`utils/email_scheduler.py::smtp_status` /
   `send_single` 的每一句都是「SMTP 未配置（…请到设置页…配置）」）。
   自己再开一个读端点去判，会和服务端真正的发送结果打架（读到了但连不上 ≠ 能发）。 */
function _mentionsSmtp(s) { return String(s || '').toUpperCase().includes('SMTP') }
const smtpInErr = computed(() => _mentionsSmtp(err.value))
const smtpInSendOut = computed(() =>
  ((sendOut.value && sendOut.value.results) || []).some(r => !r.ok && _mentionsSmtp(r.reason)))

/* 🔴 「发了没有」**必须分三条腿**：`ok` 只回答"这个收件人送到没有"，回答不了
   "走的是哪条腿"。用户名收件人没填邮箱时 `ok=true` 其实**只写了站内铃铛**，
   旧文案把它算进「已发送 N 位」⇒ 2026-10-28 用户看着「已发送 1 位」却一封邮件
   都没收到。`channel` 由 `report/delivery.py::deliver` 逐人回。
   后端未重启（旧响应没有 `channel`）时按原因串兜底 —— 那句「站内通知（该用户
   没填邮箱）」是唯一的"只写了铃铛"信号。 */
function channelOf(r) {
  if (!r) return 'none'
  if (r.channel) return r.channel
  if (!r.ok) return 'none'
  return /站内通知/.test(String(r.reason || '')) ? 'inbox' : 'email'
}
const sendTally = computed(() => {
  const tally = { mail: 0, inbox: 0, failed: 0 }
  for (const r of ((sendOut.value && sendOut.value.results) || [])) {
    if (!r.ok) { tally.failed += 1; continue }
    if (channelOf(r) === 'inbox') tally.inbox += 1
    else tally.mail += 1            // `email` 与 `inbox+email` 都算"信寄出去了"
  }
  return tally
})

/* 发信可用性 = `GET /reports/mail-status` ⇒ `'loading' | 'ready' | 'missing' | 'unknown'`。
   🔴 四态是刻意的：`'unknown'`（没读到）**绝不能**画成 `'missing'`（未配置）——
   那是拿一次没做的检查当结论（本仓反复踩的那一类）。只有服务端明确说"配不出来"
   才给「去配置邮件」的指路。 */
const mailState = ref('loading')
const mailReason = ref('')

/* ── 表单草稿自动保存 ────────────────────────────────────────────
   🔴 为什么需要：「去配置邮件」是**整页跳转**（门户是另一套 SPA）。填了半天的
   槽位绑定 / 收件人 / cron 会随这一跳一起没掉，修完配置回来还得重填一遍 ——
   而那是整屏最费手的一段。
   草稿**只存"当前这一份编辑"**（模板 id + 正在编辑的计划 id + 表单），
   保存计划成功 / 收起面板时清掉。⛔ 不做多模板多份草稿：会变成看不见的垃圾堆。
   ⚠️ 只在这台浏览器里有效；存不进（隐私模式、配额满）**静默放弃** ——
   草稿是锦上添花，绝不能因为它失败就让填写本身失败。 */
const DRAFT_KEY = 'octoever.report-draft.v1'
const DRAFT_TTL_MS = 7 * 24 * 3600 * 1000
const draftRestored = ref(false)   // 这次进来恢复了上次的草稿 ⇒ 界面上说一句

/* ── 🆕 B2 模板结构 ────────────────────────────────────────────────────────
   `struct === null` = **按出厂结构跑**（⛔ 不要把出厂结构复制一份塞进 `struct`：
   那样"没改过"与"改了又改回一模一样"就分不开，保存时会白白写一份覆盖上去）。
   结构里的键统一叫 `slots`（出厂 payload 里叫 `metrics`，`_normSections` 收口）。 */
const struct = ref(null)

/* 🆕 批 5：向导给出的**槽位属性**（按槽位名存 `{dimensions, chart}`）。
   🔴 它必须活到「保存为定期计划」那一刻：`overrideOf()` 会把它合进槽位对象
   （只写 label 的话 `apply_override` 给的是"干净槽位" ⇒ 图永远出不来，设计稿 §1）。
   ⚠️ 声明位置在这里而不是向导那段：下面 `if (_draft)` 在**模块顶层**就会读它，
   引到还没初始化的 `const` 是 ReferenceError（同 `struct` 那条注释）。 */
const wizSlotMeta = ref({})

function _normSections(list, key) {
  const out = []
  for (const s of Array.isArray(list) ? list : []) {
    if (!s || typeof s !== 'object') continue
    out.push({
      heading: String(s.heading || ''),
      narrative: !!s.narrative,
      narrative_hint: String(s.narrative_hint || ''),
      slots: (Array.isArray(s[key]) ? s[key] : []).map(x => String(x || '')),
      results: (Array.isArray(s.results) ? s.results : []).map(x => String(x || '')),
    })
  }
  return out
}

function draftClear() {
  try { localStorage.removeItem(DRAFT_KEY) } catch (e) { /* 见上 */ }
  draftRestored.value = false
}

function draftLoad() {
  try {
    const raw = localStorage.getItem(DRAFT_KEY)
    if (!raw) return null
    const d = JSON.parse(raw)
    /* 形状逐项验：localStorage 是用户可改的，坏形状直接当没有草稿，
       ⛔ 不能把 `form.bindings` 塞成一个字符串再 `v-model` 上去。 */
    if (!d || typeof d !== 'object') return null
    if (typeof d.picked !== 'string' || !d.picked) return null
    if (!d.form || typeof d.form !== 'object') return null
    const b = d.form.bindings
    if (b !== undefined && (b === null || typeof b !== 'object' || Array.isArray(b))) return null
    /* `struct` 只接受 null / 数组：localStorage 是用户可改的，塞一个字符串进来
       会在 `v-for` 里变成"逐字符一章"。坏形状 ⇒ 当没有结构（⛔ 不整份草稿丢掉）。 */
    if (d.struct !== undefined && d.struct !== null && !Array.isArray(d.struct)) return null
    /* 🆕 批 5：向导给的槽位属性（维度/图）。**不存它**的话，"向导确认 → 去配 SMTP →
       回来"这条路会把图静默丢掉：结构还在、绑定还在、只有图没了，而保存不报错。 */
    if (d.slotMeta !== undefined && d.slotMeta !== null
        && (typeof d.slotMeta !== 'object' || Array.isArray(d.slotMeta))) return null
    if (typeof d.at === 'number' && Date.now() - d.at > DRAFT_TTL_MS) {
      localStorage.removeItem(DRAFT_KEY)
      return null
    }
    return d
  } catch (e) { return null }   // 坏 JSON / 隐私模式读不到 ⇒ 当作没有草稿
}

let draftTimer = null
function draftSave() {
  if (!picked.value) return
  clearTimeout(draftTimer)
  draftTimer = setTimeout(() => {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify({
        picked: picked.value,
        editing: editing.value || '',
        form: form.value,
        // 🆕 B2：结构也是"填了一半"的一部分 —— 不存它，去配一轮 SMTP 回来
        // 自定义结构就没了（而改结构的成本比填绑定高得多）。
        struct: struct.value,
        slotMeta: wizSlotMeta.value,
        at: Date.now(),
      }))
    } catch (e) { /* 见上：草稿存不下不影响填写 */ }
  }, 300)
}

/* 开屏就恢复 —— 必须在 `loadAll()` 之前：模板还没到也能先置 `picked`，
   `cur` 等模板回来后自然解析出来（模板没了的那条在 `loadTemplates` 里兜底）。 */
const _draft = draftLoad()
if (_draft) {
  picked.value = _draft.picked
  editing.value = typeof _draft.editing === 'string' ? _draft.editing : ''
  const f = _draft.form
  /* 绑定值一律烘成字符串：`v-model` 挂在 `<input>` 上，喂进对象/数组会渲染成
     `[object Object]`（而 `bindingsOf()` 又会把它当有值送上去）。 */
  const binds = {}
  for (const [k, v] of Object.entries(f.bindings || {})) {
    if (typeof v === 'string' || typeof v === 'number') binds[String(k)] = String(v)
  }
  form.value = {
    name: String(f.name || ''),
    cron: String(f.cron || ''),
    recipients: String(f.recipients || ''),
    bindings: binds,
    // 🔴 草稿里是用户可改的任意值 ⇒ 只认字符串；不认识的值服务端会 400，
    //    但那要等用户点保存才知道，所以这里至少挡住"对象/数组"。
    visual: typeof f.visual === 'string' ? f.visual : '',
    // 三态：`''` = 跟随模板（⛔ 别把草稿里的 false 变成显式"不要封面"）。
    // 草稿存的是下拉的字符串值，服务端回的是布尔/null —— 两种形状都要认。
    cover: (f.cover === '1' || f.cover === true) ? '1'
      : ((f.cover === '0' || f.cover === false) ? '0' : ''),
    // 文风：只认字符串（草稿是用户可改的任意值）。不在列表里的 id 由界面**明说**，
    // ⛔ 别在这里静默清掉 —— 那会让"我选过一条"变成"我自己没选"。
    prompt_id: typeof f.prompt_id === 'string' ? f.prompt_id : '',
  }
  const st = _normSections(_draft.struct, 'slots')
  struct.value = st.length ? st : null
  /* 槽位属性（维度/图）只收"值是对象"的项：坏形状的单条丢掉，⛔ 不整份草稿丢掉
     —— 结构与绑定都还在，比什么都没有强。 */
  const meta = {}
  for (const [k, v] of Object.entries(_draft.slotMeta || {})) {
    if (v && typeof v === 'object' && !Array.isArray(v)) meta[String(k)] = v
  }
  wizSlotMeta.value = meta
  draftRestored.value = true
}
watch([picked, editing, form, struct, wizSlotMeta], draftSave, { deep: true })

const cur = computed(() => templates.value.find(t => t.id === picked.value) || null)

/* 头部胶囊用的视觉档中文名（`themes` 随模板列表一起下发；查不到就原样显示）。 */
const visualLabel = computed(() => {
  const name = (cur.value && cur.value.visual) || ''
  if (!name) return ''
  const t = themes.value.find((x) => x.name === name)
  return t ? t.label : name
})

/* ⚠️ `struct` / `_normSections` 声明在**草稿那段之前**（草稿在模块顶层就恢复，
   引到还没初始化的 `const` 会直接 ReferenceError）。 */
function factorySections(t) { return _normSections(t && t.sections, 'metrics') }

/** 当前**生效**的章节（自定义优先，否则出厂）。绑定行也从这里长出来。 */
const activeSections = computed(() => struct.value || factorySections(cur.value))

const activeSectionsText = computed(() => activeSections.value
  .map(s => s.heading + '：' + ([...s.slots, ...s.results].join(' / ') || '叙述'))
  .join('；'))

/* 🔴 前端先判一遍的**唯一理由**是"别让人填到点保存才知道"：服务端
   `apply_override` 才是真值（这里能放过、那边 400 的组合以那边为准）。 */
const structErr = computed(() => {
  if (!struct.value) return ''
  const hs = struct.value.map(s => String(s.heading || '').trim())
  if (!hs.length) return '至少要有一章'
  if (hs.some(h => !h)) return '章节标题不能为空'
  const dupH = hs.find((h, i) => hs.indexOf(h) !== i)
  if (dupH) return `章节标题重复：${dupH}`
  for (const s of struct.value) {
    const ls = s.slots.map(x => String(x || '').trim())
    if (ls.some(x => !x)) return `「${s.heading}」里有空的槽位名`
    const dupL = ls.find((x, i) => ls.indexOf(x) !== i)
    if (dupL) return `「${s.heading}」里槽位名重复：${dupL}`
  }
  /* 🆕 批 3（规格 S3-3）：**至少一个槽位绑一个指标**，否则这份报告整份缺数据 ——
     而"整份缺数据"的报告照样能生成、能定时发信，只在正文里写一排「⚠️ 缺数据」。
     ⚠️ 只在结构里**真的有指标槽位**时才拦：只有结果槽位的模板（看板转报告那条路）
     本来就不该有指标绑定。绑定的真值是 `form.bindings`（槽位名 → 指标），空串不算。 */
  const hasMetricSlot = struct.value.some(s => (s.slots || []).length > 0)
  if (hasMetricSlot && !Object.keys(bindingsOf()).length) {
    return '至少给一个槽位绑上指标 —— 现在一条都没绑，这份报告会整份缺数据'
  }
  return ''
})

const _renameFrom = { sec: null, old: '', slot: -1 }

function editStructure() {
  if (!cur.value) return
  struct.value = factorySections(cur.value)
}

function resetStructure() {
  // ⚠️ 绑定键不会跟着还原：对不上的键在报告里表现为「该槽位未绑定指标」，
  //    是**看得见**的缺口（⛔ 不静默拿别的值顶上，也不静默删数据）。
  struct.value = null
  // 向导给的维度/图是挂在**槽位名**上的；回出厂结构之后那些名字已经不在了，
  // 留着只会在下次同名槽位出现时"复活"一段谁也说不清来历的图配置。
  wizSlotMeta.value = {}
}

function addSection() {
  if (!struct.value) editStructure()
  if (!struct.value || struct.value.length >= 20) return
  struct.value.push({ heading: '新章节', narrative: false, narrative_hint: '',
                      slots: [], results: [] })
}

function removeSection(i) {
  if (!struct.value || struct.value.length <= 1) return
  struct.value.splice(i, 1)
}

function addSlot(sec) { sec.slots.push('新槽位') }
function removeSlot(sec, i) {
  /* 槽位没了 ⇒ 它的草稿也一起扔（留着的话，将来同名槽位再加回来，
     草稿会**凭空重现**上一份没落盘的输入）。 */
  delete drafts[sec.heading + '.' + String(sec.slots[i] || '')]
  sec.slots.splice(i, 1)
}

/** 章节/槽位改名 ⇒ 把旧绑定键搬到新键下（⛔ 不删旧值、也⛔ 不留两份）。 */
function _moveBinding(from, to) {
  if (!from || !to || from === to) return
  const b = form.value.bindings
  if (!Object.prototype.hasOwnProperty.call(b, from)) return
  b[to] = b[from]
  delete b[from]
  /* 还没落盘的那半颗也一起搬 —— 否则改完槽位名，用户刚敲进草稿框、
     光标还停在那里的那个指标会**凭空消失**（药丸没落，草稿也丢了）。 */
  if (Object.prototype.hasOwnProperty.call(drafts, from)) {
    drafts[to] = drafts[from]
    delete drafts[from]
  }
}

function onHeadingFocus(sec) { _renameFrom.sec = sec; _renameFrom.old = sec.heading }
function onHeadingChange(sec) {
  if (_renameFrom.sec !== sec) return
  const old = String(_renameFrom.old || '')
  _renameFrom.old = sec.heading
  for (const lb of sec.slots) _moveBinding(old + '.' + lb, sec.heading + '.' + lb)
}

function onLabelFocus(sec, i) {
  _renameFrom.sec = sec
  _renameFrom.slot = i
  _renameFrom.old = String(sec.slots[i] || '')
}
function onLabelChange(sec, i) {
  if (_renameFrom.sec !== sec || _renameFrom.slot !== i) return
  const old = _renameFrom.old
  _renameFrom.old = sec.slots[i]
  _moveBinding(sec.heading + '.' + old, sec.heading + '.' + sec.slots[i])
}

/** 送后端的覆盖结构。`null` = 没改过（⛔ 别送 `{sections: 出厂结构}`：
 *  那样平台以后改出厂结构，这条计划还会钉着今天这份旧结构）。 */
function overrideOf() {
  if (!struct.value) return null
  return {
    /* 🆕 批 B：两遍式开关跟着结构一起走。留空 = **不写这个键** ⇒ `apply_override`
       按模板继承（写 `false` 就等于把"跟随模板"焊成"关"）。
       ⚠️ 它只能在有结构时下发：服务端的覆盖格式里「只钉开关」不存在
       （`apply_override` 要求带 `sections`），所以 `onTwoPass` 会先固化结构。 */
    ...(form.value.two_pass === '' ? {}
        : { enable_two_pass_narrative: form.value.two_pass === '1' }),
    sections: struct.value.map(s => ({
      heading: String(s.heading || '').trim(),
      narrative: !!s.narrative,
      ...(s.narrative_hint ? { narrative_hint: String(s.narrative_hint) } : {}),
      /* 🔴 槽位可以写成对象：向导给的**维度与图**就挂在这里（按槽位名）。
         只发 label 的话 `apply_override` 给的是"干净槽位" ⇒ 向导造的分项永远没图，
         而保存与生成都不报错（设计稿 §1 的第 3 条）。 */
      slots: s.slots.map(x => String(x || '').trim()).filter(Boolean).map(lb => {
        const meta = wizSlotMeta.value[lb]
        return meta ? { label: lb, ...meta } : lb
      }),
      results: s.results,
    })),
  }
}

/** 🆕 批 E：**试跑用**的覆盖 = `overrideOf()` + 向导填的起止时间。
 *
 *  🔴🔴 两份**必须分开**：
 *  * `overrideOf()` 是「保存为定期计划」那条路 —— 起止时间 ⛔ 不许进它。
 *    写死日期以后，定时报告每周都会取同一段数，而正文标题写着"本周"
 *    （期次是后端按计划周期生成的）⇒ 一份**看起来完全正常**的错报告。
 *  * `previewOverride()` 是"现在这一次"：屏上预览与「先试一次」都用它。
 *    `time_range` 的形状是服务端认的 `{field, start, end}`（见 `spec.py`
 *    的 `_SLOT_OVERRIDE_KEYS`），执行器会把它放进指标请求体。
 *
 *  没填起止时间 ⇒ 原样返回 `overrideOf()`（逐字节等于没有这一批之前的预览）。
 */
function previewOverride() {
  const ov = overrideOf()
  const r = wizRange.value
  if (!ov || !r) return ov
  const tr = { field: r.field, start: r.start, end: r.end }
  return {
    ...ov,
    sections: (ov.sections || []).map((sec) => ({
      ...sec,
      slots: (sec.slots || []).map((sl) => (typeof sl === 'string'
        ? { label: sl, time_range: tr }
        : { ...sl, time_range: tr })),
    })),
  }
}

/** 当前模板自己的两遍式默认值（服务端 `GET /reports/templates` 下发）。
 *  ⚠️ 用 `=== true` 判，⛔ 不用 `!== false`：字段缺失时应当说"关"（与后端默认一致），
 *  而不是把 `undefined` 渲染成"开"。 */
const templateTwoPass = computed(() => !!(cur.value && cur.value.enable_two_pass_narrative === true))

/** 拨两遍式开关 ⇒ **先把结构固化下来**。
 *  服务端的覆盖格式里没有"只钉开关"这种形状（`apply_override` 要求带 `sections`）
 *  ⇒ 不固化就保存，会得到 400「至少要有一章」，而用户只是换了个写法。
 *  🔴 固化 = 这份计划从此不再跟随模板章节 —— 这句必须当场说出来（见 ④ 的 hint）。 */
function onTwoPass() {
  if (form.value.two_pass === '' || struct.value) return
  editStructure()
  note.value = '两遍式开关只存在于「这份计划自己的结构」上，已顺带把结构固化下来。'
}

/* 指标槽位 → 一行一个输入。键与后端同形：`章节.槽位`（`bindings` 的键）。 */
const slotRows = computed(() => {
  const out = []
  for (const sec of activeSections.value) {
    for (const label of sec.slots || []) {
      out.push({ key: sec.heading + '.' + label, heading: sec.heading, label })
    }
  }
  return out
})

/* 摘要行用的两个计数（折叠状态下一眼知道填到哪了）。 */
const boundCount = computed(() => slotRows.value.filter(
  (r) => _bindingNames(r.key).length > 0,
).length)
const recipientCount = computed(() => parseRecipients(form.value.recipients).length)

/* 结果槽位：只用来**说明为什么这里绑不了**，⛔ 不渲染输入框。 */
const resultRows = computed(() => {
  const out = []
  for (const sec of activeSections.value) {
    for (const label of sec.results || []) out.push(sec.heading + '.' + label)
  }
  return out
})

/* 候选：按名字排序，去重（同一指标可能既在字典里又被别名引用）。 */
const metricOptions = computed(() => {
  const seen = new Set()
  const out = []
  for (const m of metrics.value) {
    const name = String(m.name || '').trim()
    if (!name || seen.has(name)) continue
    seen.add(name)
    out.push(m)
  }
  return out.sort((a, b) => String(a.name).localeCompare(String(b.name), 'zh-Hans-CN'))
})

function metricLookup(value) {
  const v = String(value || '').trim()
  if (!v) return null
  return metrics.value.find(m => m.name === v || m.id === v) || null
}

/* 🔴 五态：`unchecked` 是必须有的 —— 字典读不到时**判不了**，
   ⛔ 不能把用户手打的名字说成"字典里没有"（那是拿一个没做的检查当结论）。 */
/* 🆕 B1i：一个槽位可以并列多个指标（逗号/分号分隔，后端 `_split_metrics`
   收半角与全角）。这里的分隔符**必须与后端逐字一致** —— 前端按逗号认、
   后端按逗号切，否则「已识别 2 个」而实际只取了一个。 */
function _bindingNames(key) {
  return String((form.value.bindings || {})[key] || '')
    .split(/[,，;；]/).map(s => s.trim()).filter(Boolean)
}

/* 🆕 2026-10-28：药丸 + 草稿框（模板里那两个元素，理由写在模板那一段）。
   🔴 真值只有一份 —— `form.bindings[key]` 那个**逗号串**（后端 `_split_metrics` 逐字认它）。
   药丸是这份串的**显示**、`drafts` 是还没落盘的那半颗，⛔ 别另造一份数组当数据源：
   那样章节/槽位改名时 `_moveBinding` 只搬得动一半（串搬了、数组没搬），
   而屏上药丸看着还在、保存上去是空的。 */
const drafts = reactive({})

function setBinding(key, list) {
  if (!form.value.bindings) form.value.bindings = {}
  const joined = list.join(',')
  if (joined) form.value.bindings[key] = joined
  else delete form.value.bindings[key]
}

/** 草稿落一颗（可以一次落多颗：粘贴进来一串逗号分隔的也算）。空草稿 ⇒ 什么都不做。 */
function commitDraft(key) {
  const raw = String(drafts[key] || '')
  if (!raw.trim()) { drafts[key] = ''; return }
  const names = _bindingNames(key)
  for (const n of raw.split(/[,，;；]/).map(s => s.trim()).filter(Boolean)) {
    if (!names.includes(n)) names.push(n)
  }
  setBinding(key, names)
  drafts[key] = ''
}

function dropBinding(key, i) {
  const names = _bindingNames(key)
  if (i < 0 || i >= names.length) return
  names.splice(i, 1)
  setBinding(key, names)
}

/** 分隔符 / 回车 = 「落了这一颗」。
 *  ⚠️ `keydown` 发生在 `input` **之前** ⇒ 此刻草稿里还没有那个逗号；
 *  `preventDefault` 之后它永远不会被拼进值里（否则会落一颗空名字，键变成 `a,,b`）。 */
function onBindKey(ev, key) {
  const sep = [',', '，', ';', '；']
  if (ev.key === 'Enter' || sep.includes(ev.key)) {
    ev.preventDefault()
    commitDraft(key)
  }
}

/** 换模板 / 载入另一条计划 ⇒ 草稿全部作废（它们只属于**刚才那一屏**的槽位键）。 */
function resetDrafts() {
  for (const k of Object.keys(drafts)) delete drafts[k]
}
function bindingState(key) {
  const names = _bindingNames(key)
  if (!names.length) return 'empty'
  if (dictState.value === 'loading') return 'checking'
  if (dictState.value !== 'ok') return 'unchecked'
  const miss = names.filter(n => !metricLookup(n))
  if (!miss.length) return 'known'
  // 🔴 部分命中**是单独一档**：全说「已识别」是谎报（那一份取不到数），
  // 全说「字典里没有」也不对（另一个明明识别了）。
  return miss.length === names.length ? 'unknown' : 'partial'
}

function bindingText(key) {
  const names = _bindingNames(key)
  const st = bindingState(key)
  if (st === 'known') return names.length > 1 ? `已识别 ${names.length} 个指标` : '已识别'
  if (st === 'partial') {
    const miss = names.filter(n => !metricLookup(n))
    return `有 ${miss.length} 个字典里没有：${miss.join('、')}`
  }
  return {
    /* 🔴 空槽位**不再在这里说一句话**（用户 2026-10-28：「留空 = 该槽位标缺数据 这个删掉」）。
       空着是**合法**的这件事已经由这一节头顶那句 `rpt-hint` 说过了（「留空的槽位在报告里
       显示「⚠️ 缺数据」—— 这是合法结果」），每行再复读一遍只是噪音。
       ⚠️ 但 `empty` 这个**档位本身不能删**：`bindingState` 仍要区分空/核对中/未核对
       （上面那几档的颜色与文案都挂在它上面），这里只是**不显示字**。 */
    empty: '',
    checking: '正在核对…',
    unknown: '字典里没有这个名字',
    unchecked: '未核对（字典未读到）',
  }[st]
}

function sectionsText(t) {
  return (t.sections || [])
    .map(s => {
      const slots = [...(s.metrics || []), ...(s.results || [])].join(' / ')
      // 纯叙述章（出厂模板的「结论」）没有槽位 —— 写「叙述」，
      // ⛔ 别在卡上留一个光秃秃的「结论：」（看着像模板坏了）。
      return s.heading + '：' + (slots || '叙述')
    })
    .join('；')
}

function templateName(id) {
  const t = templates.value.find(x => x.id === id)
  return t ? t.name : id
}

function planStateText(p) {
  if (!p.enabled) return '已停用'
  if (p.last_status === 'failed') return '上次失败'
  if (p.last_status === 'partial') return '上次有缺口'
  if (!p.last_run_at) return '等首次执行'
  return '正常'
}

function planStateCls(p) {
  if (!p.enabled) return 'off'
  if (p.last_status === 'failed') return 'failed'
  if (p.last_status === 'partial') return 'warn'
  return 'ok'
}

/* 🔴 运行状态三档：`partial`（有槽位缺数据但整份出来了）⛔ 不能折叠成"成功"。 */
function runStatusText(s) {
  return { ok: '成功', partial: '部分缺数据', failed: '失败' }[s] || (s || '未知')
}

function runStatusCls(s) {
  if (s === 'failed') return 'failed'
  if (s === 'partial') return 'warn'
  return 'ok'
}

function slotKindText(k) {
  return { metric: '指标槽位', result: '结果槽位' }[k] || (k || '')
}

function triggerText(t) {
  // 🆕 BR-3：`board` = 从看板上带过来生成的（`/reports/from-board`）。
  // ⛔ 别漏掉这一档：未知值会原样吐英文 `board`，看起来像个 bug。
  return { schedule: '定时', manual: '手点', chat: '对话', board: '看板' }[t] || (t || '未知')
}

/* 收件人输入是**一行逗号分隔**（用户名或裸邮箱）。⛔ 不在前端做存在性校验 ——
   那要查用户表，而服务端已经查过（`_recipients_error`）；这里再判一遍就是两份真值。 */
function parseRecipients(text) {
  return String(text || '').split(/[,，;；\s]+/).map(s => s.trim()).filter(Boolean)
}

/** 🆕 7c：正在输入的那一段（⛔ 不是真值 —— 真值永远是 `form.recipients`）。 */
const rcptDraft = ref('')

/** 把草稿并进真值（回车 / 逗号 / 失焦都走这里）。 */
function addRecipients() {
  const add = parseRecipients(rcptDraft.value)
  rcptDraft.value = ''
  if (!add.length) return
  // 已有人**不重复加**（否则同一个收件人会被发两遍，回执里也看不出重复）。
  const have = recipientsParsed()
  const merged = [...have]
  add.forEach(w => { if (!merged.includes(w)) merged.push(w) })
  form.value.recipients = merged.join(', ')
}

function removeRecipient(who) {
  form.value.recipients = recipientsParsed().filter(w => w !== who).join(', ')
}

/** 回车 / 逗号 / 分号 当场收一颗；其它键不管（Tab 走失焦那条）。 */
function onRecipientKey(e) {
  if (e.key === 'Enter' || e.key === ',' || e.key === '，' || e.key === ';' || e.key === '；') {
    e.preventDefault()
    addRecipients()
  }
}

/** 当前表单里的收件人（用户名或邮箱）。「先试一次」不发信，但填了就得说清楚。 */
function recipientsParsed() {
  return parseRecipients(form.value.recipients)
}

/** 把**刚生成的这份**发给收件人（独立于「保存计划」）。
 *  🔴 结果逐人展示 —— 服务端 SMTP 没配时每人都会回一句原因，
 *     用户能当场看到"没发出去"，而不是以为发了。 */
async function sendNow() {
  const list = recipientsParsed()
  if (!list.length || !genOut.value || !genOut.value.ok || sending.value) return
  err.value = ''
  sendOut.value = null
  sending.value = true
  try {
    sendOut.value = await app.deliverReport({
      attachment_id: genOut.value.attachment_id,
      conversation_id: genOut.value.conversation_id,
      filename: genOut.value.filename || '',
      title: genOut.value.title || '',
      run_id: genOut.value.run_id || '',
      recipients: list,
    })
  } catch (e) {
    err.value = (e && e.message) || '发送失败'
  } finally {
    sending.value = false
  }
}

function bindingsOf() {
  const out = {}
  for (const [k, v] of Object.entries(form.value.bindings || {})) {
    const s = String(v || '').trim()
    if (s) out[k] = s
  }
  return out
}

/* 选模板 = 换形态：把表单重置成这份模板的默认值。
   🔴 绑定**故意不跨模板保留**：两份模板的槽位键不同，带着上一份的绑定过去
   只会剩下一堆对不上的键，而保存时它们会被原样送上去（服务端不校验槽位名）。 */
function pickTemplate(t) {
  picked.value = t.id
  editing.value = ''
  genOut.value = null
  note.value = ''
  err.value = ''
  armedDel.value = ''
  // 换模板 = 换形态 ⇒ 结构回到出厂（旧结构里的章节未必还成立）
  struct.value = null
  // 向导给的槽位维度/图属于**上一份模板**的结构，换模板必须一起丢掉
  wizSlotMeta.value = {}
  draftRestored.value = false   // 主动换模板 = 放弃恢复出来的那份
  resetDrafts()
  // 换模板 = 换一套要填的东西 ⇒ 折叠组回到初始（只展开 ①）
  openGroups.value = { binds: true, sched: false, struct: false, prompt: false }
  // 窄屏下主从是上下堆叠：选完模板**自动滚到右栏顶部**，否则用户看不到刚选中的东西
  if (window.innerWidth < 1080) _scrollPaneIntoView()
  // 选模板 = 明确要这份 ⇒ 关掉向导（两者都占右栏，同时开着会互相盖住）
  if (wizOpen.value) closeWizard()
  form.value = {
    name: t.name,
    cron: t.periodic_default || '',
    recipients: '',
    bindings: {},
    visual: '',
    // 换模板 ⇒ 回到"跟随这份模板"（⛔ 别把上一份的显式开关带过来）
    cover: '',
    // 换模板 = 换一份新计划 ⇒ 文风也回到"不用"（带着上一份的选择存下去是静默继承）
    prompt_id: '',
    // 换模板 ⇒ 回到"跟随这份模板"的两遍式设定（⛔ 别把上一份的显式开关带过来）
    two_pass: '',
  }
}

function closeEditor() {
  picked.value = ''
  editing.value = ''
  struct.value = null
  genOut.value = null
  note.value = ''
  err.value = ''
  draftClear()   // 主动收起 = 放弃这份填写（与「离开页面去配 SMTP」不是一回事）
}

function startNewPlan() {
  tab.value = 'lib'
  picked.value = ''
  editing.value = ''
  struct.value = null
  genOut.value = null
  note.value = '先在下面选一份模板，填好绑定与周期后点「保存为定期计划」。'
}

async function loadTemplates() {
  tplState.value = 'loading'
  tplErr.value = ''
  try {
    const tplOut = await app.listReportTemplates()
    templates.value = tplOut.templates
    themes.value = tplOut.themes
    tplState.value = 'ok'
    /* 草稿指向的模板已经不在（平台发版下线/改名）⇒ 如实说一句再丢，
       ⛔ 不能留着一份永远恢复不出来的草稿在 localStorage 里。 */
    if (picked.value && !templates.value.some(t => t.id === picked.value)) {
      picked.value = ''
      editing.value = ''
      draftClear()
      note.value = '上次没保存的填写对应的模板已不在了，那份草稿已丢弃。'
    }
  } catch (e) {
    /* 🔴 失败 ⇒ `state='error'`，**不是**空列表：两者在屏上长得一样，
       而"读不到"说成"平台没有模板"是句假话。 */
    tplState.value = 'error'
    tplErr.value = (e && e.message) || '读取失败'
  }
}

/** 模板能不能用：模块开通 **且** 结构没坏（坏掉的自定义模板照样列出来）。
 *  🔴 三态分开：`modules_ready` / `error` / 正常 —— 合成一个布尔就会把
 *  "缺模块"说成"结构坏了"（两种修法完全不同）。 */
function tplReady(t) { return !!t && !!t.modules_ready && !t.error }

/** 另存时的结构：编辑器里改过就存改后的，否则把出厂结构原样存一份。
 *  ⚠️ 出厂结构的槽位只带 label —— 但 `apply_override` 是**按同名继承**基础模板的，
 *  所以维度/图/过滤/时间口径都不会丢。 */
function saveAsStructure(t) {
  const ov = overrideOf()
  if (ov) return ov
  return {
    title_template: t.title_template || '',
    sections: (t.sections || []).map(s => ({
      heading: s.heading,
      narrative: !!s.narrative,
      ...(s.narrative_hint ? { narrative_hint: s.narrative_hint } : {}),
      slots: Array.isArray(s.metrics) ? s.metrics : [],
      ...(Array.isArray(s.results) && s.results.length ? { results: s.results } : {}),
    })),
  }
}

function openSaveAs() {
  delArmed.value = false
  tplMsg.value = ''
  saveAsName.value = (cur.value ? cur.value.name : '') + '（我的）'
  saveAsOpen.value = true
}
function cancelSaveAs() { saveAsOpen.value = false; saveAsName.value = '' }

async function saveAsTemplate() {
  if (!cur.value || tplBusy.value) return
  const name = String(saveAsName.value || '').trim()
  if (!name) { tplMsg.value = '模板名字不能为空'; return }
  if (cur.value.editable) {
    /* 🔴 只许从**出厂**模板另存（服务端同样 400）：链式继承答不出
       "这一份到底继承了什么"。 */
    tplMsg.value = '只能从出厂模板另存。请先在左栏选一份出厂模板。'
    return
  }
  tplBusy.value = true
  tplMsg.value = ''
  try {
    const out = await app.createReportTemplate(cur.value.id, name, saveAsStructure(cur.value))
    tplMsg.value = ''
    saveAsOpen.value = false
    saveAsName.value = ''
    await loadTemplates()
    /* 🔴 另存完**直接切到新的那一份**：用户下一步就是想改它。
       留在出厂模板上，他会以为"另存没成功"（屏幕上什么都没变）。 */
    /* ⚠️ 必须拿**刷新后的列表里那一行**去切：`pickTemplate` 要读 `t.name` /
       `t.periodic_default` 填表单，只给 `{id}` 会填出一个空名字的计划。 */
    const fresh = out && out.id ? templates.value.find(t => t.id === out.id) : null
    if (fresh) {
      pickTemplate(fresh)
      note.value = `已另存为「${fresh.name}」，现在改的是这一份。`
    }
  } catch (e) {
    /* 服务端 400 的原因（重名 / 与出厂同名 / 配额）**原样**给人看。 */
    tplMsg.value = (e && e.message) || '另存失败'
  } finally {
    tplBusy.value = false
  }
}

async function saveStructToTemplate() {
  if (!cur.value || !cur.value.editable || !struct.value || tplBusy.value) return
  tplBusy.value = true
  tplMsg.value = ''
  try {
    await app.updateReportTemplate(cur.value.id, { structure: overrideOf() })
    /* 🔴 存完就**清掉本地那份覆盖**：结构已经长在模板上了。留着的话 ③ 仍显示
       「已改 N 章」，用户接着点保存就顺手存了一份 fork —— 而他要的是"跟随"。 */
    struct.value = null
    wizSlotMeta.value = {}
    await loadTemplates()
    tplMsg.value = '已存进这份模板。跟随它的计划下一期开始用新结构；fork 的不受影响。'
  } catch (e) {
    tplMsg.value = (e && e.message) || '保存失败'
  } finally {
    tplBusy.value = false
  }
}

async function removeCustomTemplate() {
  if (!cur.value || !cur.value.editable || tplBusy.value) return
  /* 🔴 两段式：一次点击就删，误触的代价是"引用它的计划全部开始失败"。 */
  if (!delArmed.value) { delArmed.value = true; tplMsg.value = ''; return }
  tplBusy.value = true
  tplMsg.value = ''
  try {
    await app.deleteReportTemplate(cur.value.id)
    delArmed.value = false
    picked.value = ''
    await loadTemplates()
    note.value = '模板已删除。'
  } catch (e) {
    /* 还被计划引用时服务端 400 并点名 —— 原样显示，⛔ 别改写成"删除失败"。 */
    tplMsg.value = (e && e.message) || '删除失败'
    delArmed.value = false
  } finally {
    tplBusy.value = false
  }
}

async function loadPlans() {
  planState.value = 'loading'
  planErr.value = ''
  try {
    plans.value = await app.listReportPlans()
    planState.value = 'ok'
  } catch (e) {
    planState.value = 'error'
    planErr.value = (e && e.message) || '读取失败'
  }
}

/** 🆕 7c：按计划**立刻跑一次**。
 *
 * 🔴 三件事必须一起做对：
 * 1. **顺手展开那一行** —— 回执画在展开行里，不展开 = 点了像没反应；
 * 2. **按 `ok` 判成败**，⛔ 不是"请求没报错就算成功"（`ok=false` 也可能是 200）；
 * 3. **重读运行记录**：这次已经落库了（`trigger="manual"`），列表不刷新的话
 *    用户会以为没跑成，再点一次 —— 于是同一分钟出两份。
 * ⚠️ 409（上一次还在跑）走 catch，原样显示服务端那句原因。
 */
async function runPlanNow(p) {
  if (runningPlan.value) return
  runningPlan.value = p.id
  runOut.value = null
  openPlanId.value = p.id
  try {
    const out = await app.runReportPlan(p.id)
    runOut.value = { ...(out || {}), planId: p.id }
    await loadRuns()
  } catch (e) {
    runOut.value = { planId: p.id, ok: false,
                     error: (e && e.message) || '请求失败' }
  } finally {
    runningPlan.value = ''
  }
}

async function loadRuns() {
  runState.value = 'loading'
  runErr.value = ''
  try {
    runs.value = await app.listReportRuns('', 30)
    runState.value = 'ok'
  } catch (e) {
    runState.value = 'error'
    runErr.value = (e && e.message) || '读取失败'
  }
}

/* 指标候选。🔴 读不到只影响"填什么"，⛔ 不许让它拖垮模板/计划/运行三块
   （所以单独 catch，不进 `Promise.all` 的失败面）。 */
async function loadMetrics() {
  dictState.value = 'loading'
  dictErr.value = ''
  try {
    const d = await app.listMetricDictionary()
    metrics.value = (d && d.metrics) || []
    dictState.value = 'ok'
  } catch (e) {
    dictState.value = 'error'
    dictErr.value = (e && e.message) || '读取失败'
  }
}

/** 本空间发不发得出邮件。判词归服务端（`smtp_status()`），这里只做三态映射。 */
async function loadMail() {
  try {
    const d = await app.reportMailStatus()
    if (d && d.ready) {
      mailState.value = 'ready'
      mailReason.value = ''
    } else {
      mailState.value = 'missing'
      mailReason.value = (d && d.reason) || 'SMTP 未配置'
    }
  } catch (e) {
    /* 读不到 ⇒ `unknown`：屏上**不出现**「去配置邮件」，也不说"配好了"。 */
    mailState.value = 'unknown'
    mailReason.value = ''
  }
}

/* 🆕 ④ 叙述文风：列表 + 红线原文。🔴 读不到只影响"选哪条"，
   ⛔ 不许拖垮模板/计划/运行三块（与 `loadMetrics` 同一条纪律）。 */
async function loadReportPrompts() {
  promptsErr.value = ''
  try {
    const d = await app.listReportPrompts()
    reportPrompts.value = (d && Array.isArray(d.prompts)) ? d.prompts : []
    promptsRedline.value = String((d && d.redline) || '')
  } catch (e) {
    /* 失败 ⇒ **空列表 + 一句原因**：与"平台还没有任何文风"在屏上长得一样，
       而那时用户还能用「不用文风」，所以只降级不用拦。 */
    reportPrompts.value = []
    promptsErr.value = (e && e.message) || '读取失败'
  }
}

function newPrompt() {
  promptErr.value = ''
  promptDraft.value = { id: '', name: '', description: '', system_prompt: '' }
}

async function editPrompt() {
  const p = promptPicked.value
  if (!p || promptBusy.value) return
  promptErr.value = ''
  promptBusy.value = true
  try {
    // 🔴 先取全文：列表里的 `preview` 只有 80 字，拿它回填等于一保存就截断。
    const full = await app.getReportPrompt(p.id)
    promptDraft.value = {
      id: full.id,
      name: full.name || '',
      description: full.description || '',
      system_prompt: full.system_prompt || '',
    }
  } catch (e) {
    promptErr.value = (e && e.message) || '这条文风的正文没读到'
  } finally {
    promptBusy.value = false
  }
}

async function savePrompt() {
  const d = promptDraft.value
  if (!d || promptBusy.value) return
  const body = String(d.system_prompt || '').trim()
  /* 空正文服务端会 400；先在这里说一句，免得等一轮往返。 */
  if (!body) { promptErr.value = '文风正文不能为空'; return }
  promptErr.value = ''
  promptBusy.value = true
  const payload = {
    name: String(d.name || '').trim(),
    description: String(d.description || '').trim(),
    system_prompt: body,
  }
  try {
    const saved = d.id
      ? await app.updateReportPrompt(d.id, payload)
      : await app.createReportPrompt(payload)
    promptDraft.value = null
    await loadReportPrompts()
    /* 新建出来就**顺手选中**：不选的话用户会以为没建成（下拉还停在"不用文风"）。
       ⚠️ 只有当它真的出现在可见列表里才选 —— 别人的个人模板不会出现在这里。 */
    if (saved && saved.id && reportPrompts.value.some((p) => p.id === saved.id)) {
      form.value.prompt_id = saved.id
    }
  } catch (e) {
    promptErr.value = (e && e.message) || '保存失败'
  } finally {
    promptBusy.value = false
  }
}

async function loadAll() {
  note.value = ''
  err.value = ''
  /* 邮件状态跟着刷新走：用户可能刚在另一个标签页配好 SMTP 回来，
     点「刷新」就该看到缺口消失（⛔ 别只在 mounted 时取一次）。 */
  await Promise.all([loadTemplates(), loadPlans(), loadRuns(), loadMetrics(), loadMail(),
                     loadReportPrompts()])
}

/* ══════════════════════════════════════════════════════════════════════════
   报告向导（批 4b 的界面）—— 问卷 → 候选 → **每条真跑一次**。

   🔴 这一层**不解释数**，只把服务端回的三件事如实摆出来：
     ① 每条候选带 `preview.ok`；跑不通的**原因写在它自己那一行**（⛔ 不静默跳过）；
     ② 跑通但零行 ⇒ 说出"零行"（⛔ 不渲染成一张空格子表，看着像"这就是结果"）；
     ③ 预览 SQL 是执行器**唯一实现**生成的，⛔ 不在这里另拼一句。

   ⚠️ 草案（`source='schema'`）**不能绑**：绑定认的是指标库里的口径，
   把 `SUM(x)` 当名字塞进 `bindings` 只会得到「⚠️ 缺数据」。一键入库是下一步。 */
const wizOpen = ref(false)
const wizOptState = ref('idle')   // idle | loading | ok | error
const wizOptErr = ref('')
const wizOpts = ref({ objects: [], grains: [], audiences: [] })
const wizColState = ref('idle')   // 同上三态 + idle
const wizColErr = ref('')
const wizCols = ref([])
const wiz = ref({ object: '', focus: '', time_column: '', grain: '',
                  group_column: '', audience: '', start: '', end: '' })
/* 🆕 批 E：四步。⛔ 别做成"四页各存一份答案" —— 答案始终只在这一个 `wiz` 里，
   步进只控制看得见哪一段（`v-show`），`v-if` 会把 Step 3 的勾选与滚动位置一起丢掉。 */
const WIZ_STEPS = [
  { key: 1, label: '看什么' },
  { key: 2, label: '时间与分组' },
  { key: 3, label: '确认指标' },
  { key: 4, label: '生成' },
]
const wizStep = ref(1)
const wizState = ref('idle')      // idle | loading | ok | error
const wizErr = ref('')
const wizOut = ref(null)          // { candidates, notes, ok_count, total }
const wizNote = ref('')           // 「用这条」的结果 —— 绑上了 / 为什么绑不了
/* 🆕 批 5：勾选「加入这份报告」的候选 id（只存 id，候选本体在 `wizOut` 里）。
   ⚠️ 每次重新生成候选都要清空 —— 旧 id 与新候选对不上，留着就是"确认了 3 条，
   实际只写进 1 条"那种算不清的账。 */
const wizSel = ref([])
const wizConfirming = ref(false)
/* 🆕 批 3（规格 S3-1）：向导里选的两遍式（`'1'` 开 / `'0'` 兼容单遍）。
   ⚠️ 它只在 `applyWizardResult` 里落到 `form.two_pass` —— 那条路上的结构**已经定了**
   （就是向导刚生成的那份），所以不存在"只拨开关不固化结构"那个坑。 */
const wizTwoPass = ref('1')

/* 🆕 批 E：起止时间（PRD §6「时间/期次由后端生成」的例外只到"这一次"）。
   🔴 它**只进 `previewOverride()`**（屏上预览 / 先试一次），⛔ 不进 `overrideOf()`
   —— 后者是「保存为定期计划」那条路：写死日期以后，每周都会取同一段数而标题写着"本周"。
   三态如实：没填 = 不过滤；填一半 / 起始晚于结束 / 没选时间列 ⇒ **明说**，⛔ 静默忽略。 */
const wizRangeErr = computed(() => {
  const st = String(wiz.value.start || ''), en = String(wiz.value.end || '')
  if (!st && !en) return ''
  if (!wiz.value.time_column) return '起止时间要落在某个时间列上 —— 先在上一行选「按什么时间看」。'
  if (!st || !en) return '起止时间要成对填（现在只填了一头）。'
  if (st > en) return '起始日期晚于结束日期。'
  return ''
})
const wizRange = computed(() => {
  if (wizRangeErr.value) return null
  if (!wiz.value.start || !wiz.value.end || !wiz.value.time_column) return null
  return { field: wiz.value.time_column, start: wiz.value.start, end: wiz.value.end }
})
function clearWizRange() {
  wiz.value.start = ''
  wiz.value.end = ''
}

/* 🔴 「下一步」灰着必须给理由：`nextWhy` 就是那行字。 */
const canNext = computed(() => {
  if (wizStep.value >= 4) return false
  if (wizStep.value === 2) return !wizRangeErr.value
  if (wizStep.value === 3) return wizState.value !== 'loading' && wizSel.value.length > 0
  return true
})
const nextWhy = computed(() => {
  if (wizStep.value === 2 && wizRangeErr.value) return wizRangeErr.value
  if (wizStep.value === 3) {
    if (!wizOut.value) return '先在下面点「生成候选」—— 候选要一条条真跑过才能选。'
    if (!wizSel.value.length) return '至少勾一条指标：一条都没选就生成，等于建一份全缺数据的报告。'
  }
  return ''
})
const pickedNames = computed(() => {
  const cs = (wizOut.value && wizOut.value.candidates) || []
  return cs.filter((c) => wizSel.value.includes(c.id)).map((c) => c.name).join('、')
})
function goStep(k) {
  /* ⛔ 只许往回跳：往前跳会绕过 `canNext` 的理由，人就会带着一份不完整的问卷生成。 */
  if (Number(k) < wizStep.value) wizStep.value = Number(k)
}
function nextStep() {
  if (!canNext.value) return
  wizStep.value = Math.min(4, wizStep.value + 1)
}
function prevStep() {
  wizStep.value = Math.max(1, wizStep.value - 1)
}

/* 粒度的中文说法以服务端为准（`utils/metric_dimensions.DIM_GRANULARITY_LABELS`）；
   这里只做展示映射，⛔ 别在别处再编一套。 */
const GRAIN_TEXT = { day: '按日', week: '按周', month: '按月', hour4: '按 4 小时' }
function grainText(g) { return GRAIN_TEXT[g] || ('按 ' + g) }

/** 列的下拉项：`名字（注释）· 数值`。标出数值列，免得选了不能求和的列还以为能加。 */
function colText(c) {
  let s = c.name
  if (c.comment && c.comment !== c.name) s += '（' + c.comment + '）'
  if (c.numeric) s += ' · 数值'
  return s
}

function openWizard() {
  wizOpen.value = true
  wizNote.value = ''
  wizStep.value = 1
  wizTwoPass.value = '1'      // 每次打开都从「开启」开始，⛔ 记住上一次的选择

  if (wizOptState.value !== 'ok' && wizOptState.value !== 'loading') loadWizOptions()
  // 窄屏主从是上下堆叠 ⇒ 打开向导后**滚到右栏**，否则点了按钮像没反应
  if (window.innerWidth < 1080) _scrollPaneIntoView()
}

/** 关掉向导 = 放弃这次问卷（右栏回到编辑器/空态）。
 *  ⚠️ **刻意不留草稿**：5 题一分钟能重答一遍，留一份草稿只会让人下次对着上次的答案猜
 *  （`DRAFT_KEY` 那套是给"绑定 + 周期"这种填起来费劲的东西用的，⛔ 别顺手扩过来）。 */
function closeWizard() {
  wizOpen.value = false
  wizState.value = 'idle'
  wizErr.value = ''
  wizOut.value = null
}

async function loadWizOptions() {
  wizOptState.value = 'loading'
  wizOptErr.value = ''
  try {
    const d = await app.reportWizardOptions()
    wizOpts.value = {
      objects: (d && d.objects) || [],
      grains: (d && d.grains) || [],
      audiences: (d && d.audiences) || [],
    }
    wizOptState.value = 'ok'
  } catch (e) {
    wizOptState.value = 'error'
    wizOptErr.value = (e && e.message) || '读取失败'
  }
}

async function loadWizColumns() {
  const obj = wiz.value.object
  wizCols.value = []
  /* 换表 ⇒ 第 ③④ 题必须清空。留着上一张表的列名，服务端会逐条回
     「列「x」不在表里，已忽略」，而用户以为自己选的还在生效。 */
  wiz.value.time_column = ''
  wiz.value.group_column = ''
  wiz.value.grain = ''
  if (!obj) { wizColState.value = 'idle'; return }
  wizColState.value = 'loading'
  wizColErr.value = ''
  try {
    const d = await app.reportWizardColumns(obj)
    // 期间换了表 ⇒ 丢掉这次结果（否则 A 表的列会落进 B 表的下拉里）
    if (wiz.value.object !== obj) return
    wizCols.value = (d && d.columns) || []
    wizColState.value = 'ok'
  } catch (e) {
    if (wiz.value.object !== obj) return
    wizColState.value = 'error'
    wizColErr.value = (e && e.message) || '读取失败'
  }
}

watch(() => wiz.value.object, loadWizColumns)

async function runWizard() {
  if (wizState.value === 'loading') return
  wizState.value = 'loading'
  wizErr.value = ''
  wizOut.value = null
  wizNote.value = ''
  wizSel.value = []      // 旧勾选的 id 与新候选对不上，见那行注释
  try {
    wizOut.value = await app.reportWizardCandidates({
      object: wiz.value.object,
      focus: wiz.value.focus,
      time_column: wiz.value.time_column,
      grain: wiz.value.grain,
      group_column: wiz.value.group_column,
      audience: wiz.value.audience,
    })
    wizState.value = 'ok'
  } catch (e) {
    wizState.value = 'error'
    wizErr.value = (e && e.message) || '生成失败'
  }
}

/* ══════════════════════════════════════════════════════════════════════════
   🆕 批 B（PRD §5.3）：指标预览弹窗 —— 口径说明 / 执行 SQL / 样例数据 / 图表预览。

   三条纪律：
   1. **只读**：这里的数是"报告里会出现的那一份"，⛔ 不在这上面改口径；
   2. **不重新取数**：数据就是候选卡片上那次试跑的结果（再跑一次 = 两个数并排，人分不清）；
   3. **图不在这里算**：option 由服务端 `build_option` 拼好（`preview.chart.option`），
      前端只用 `mountOption` 画出来 —— 与导出/对话同一条实现。
   ══════════════════════════════════════════════════════════════════════════ */
const PV_TABS = [
  { key: 'def', label: '口径说明' },
  { key: 'sql', label: '执行 SQL' },
  { key: 'rows', label: '样例数据' },
  { key: 'chart', label: '图表预览' },
]
/* 图表类型的四档。前三档是**服务端算好的 option**（`preview.chart.options[kind]`），
   第四档「表格视图」就是样例数据表 —— 前端画的表，不是 ECharts。 */
const PV_KINDS = [
  { key: 'bar', label: '柱状图' },
  { key: 'line', label: '折线图' },
  { key: 'pie', label: '饼图' },
  { key: 'table', label: '表格视图' },
]
const pvCand = ref(null)
const pvTab = ref('def')
const pvKind = ref('bar')
const pvCopied = ref('')      // '' | 'ok' | 'fail'
const pvChartEl = ref(null)
let _pvDispose = null
let _pvCopiedTimer = null

function _unmountPvChart() {
  if (_pvDispose) { _pvDispose(); _pvDispose = null }
}

/* 口径说明那两个新行（M2）。**都只说这一条概率真的发生了什么**：
   - `dimensions` 里 `列@粒度` 那种写法就是服务端给的时间粒度（`DIM_GRANULARITIES`）；
   - 时间窗口 = 这次试跑真取的那一段。`_preview` 只传分组维度、不带起止时间
     ⇒ ⛔ 把向导里填的日期写上去（那是"以后会取"的一段，不是这一跑）。 */
const pvGrain = computed(() => {
  const c = pvCand.value
  if (!c) return ''
  const ds = (c.dimensions || []).map(String)
  const timed = ds.filter((d) => d.includes('@'))
  if (timed.length) {
    return timed.map((d) => {
      const i = d.lastIndexOf('@')
      return d.slice(0, i) + ' ' + grainText(d.slice(i + 1))
    }).join('、')
  }
  return ds.length ? '按所选分组列汇总' : '整表汇总（不分组）'
})
const pvWindow = computed(() => {
  const c = pvCand.value
  if (!c) return ''
  return c.time_column
    ? (c.time_column + ' —— 本次试跑取全量，没有按起止时间过滤')
    : '未按时间过滤（这条口径没有时间列）'
})

const pvPreview = computed(() => (pvCand.value && pvCand.value.preview) || {})
const pvSelected = computed(() => !!(pvCand.value && wizSel.value.includes(pvCand.value.id)))
const pvCanPick = computed(() => !!pvPreview.value.ok)
/* 服务端算好的那几份 option 里，当前这一种的那一份。
   ⚠️ `option` 是默认那种（向导给的是 `bar`）—— 老服务端没有 `options` 时只认它。 */
const pvKindOpt = computed(() => {
  const ch = pvPreview.value.chart
  if (!ch || pvKind.value === 'table') return null
  if (ch.options && ch.options[pvKind.value]) return ch.options[pvKind.value]
  return pvKind.value === 'bar' ? (ch.option || null) : null
})
const pvKindWhy = computed(() => {
  const ch = pvPreview.value.chart
  return (ch && ch.reasons && ch.reasons[pvKind.value]) || ''
})
/* 按钮灰着必须给理由（G4）。禁用元素的 `title` 在部分浏览器**不弹** ⇒ 写在这一行字里。 */
const pvFootHint = computed(() => {
  if (!pvCanPick.value) return '跑不通的指标不能加进报告 —— 先把上面那个原因解决。'
  if (pvSelected.value) return '已在这次报告里。点「取消选用」把它去掉（只改这里，不落库）。'
  return '「确认选用」只是把它加进这次向导的勾选，向导底部「确认」才写进指标库。'
})

function openPreview(c) {
  if (!c || !c.preview) return
  _unmountPvChart()
  pvCand.value = c
  // 规格 M1：默认停在第一个 Tab（口径说明）。跑不通时**不用**偷偷换页 ——
  // 那条原因挂在 Tab 外的横幅上，哪一页都看得见。
  pvTab.value = 'def'
  pvKind.value = 'bar'
  pvCopied.value = ''
}

function closePreview() {
  _unmountPvChart()
  pvCand.value = null
  pvTab.value = 'def'
  pvCopied.value = ''
}

/** 复制执行 SQL。`navigator.clipboard` 只在安全上下文有（本部署是 https；本地 http://
 *  localhost 也算），其余落到 `<textarea>` + `execCommand` —— 失败要如实说，⛔ 静默。 */
async function copyPvSql() {
  const sql = pvPreview.value.sql || ''
  if (!sql) return
  pvCopied.value = await writeClipboard(sql)
  if (_pvCopiedTimer) clearTimeout(_pvCopiedTimer)
  _pvCopiedTimer = setTimeout(() => { pvCopied.value = '' }, 2500)
}

/** 把一段文本写进剪贴板，返回 `'ok'` / `'fail'`（⛔ 静默失败）。
 *  🔴 只有这一份实现：`navigator.clipboard` 在非安全上下文没有，落 `execCommand`。
 *  两处各抄一份时，"有一处只写了 clipboard 分支"就会在 http 自建环境里静默失败。 */
async function writeClipboard(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
    } else {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.setAttribute('readonly', '')
      ta.style.position = 'fixed'
      ta.style.left = '-9999px'
      document.body.appendChild(ta)
      ta.select()
      const okCopy = document.execCommand('copy')
      document.body.removeChild(ta)
      if (!okCopy) throw new Error('execCommand copy 返回 false')
    }
    return 'ok'
  } catch (e) {
    return 'fail'
  }
}

/** 换图表类型 = 换一份**服务端**算好的 option（⛔ 前端不重建）。 */
async function setPvKind(k) {
  if (pvKind.value === k) return
  pvKind.value = k
  await _mountPvChart()
}

/** 切 Tab。⚠️ 图必须**在容器真的显示出来之后**才 init（`v-if` 换 Tab / 换类型时容器是新建的），
 *  否则 ECharts 拿到的宽高是 0 ⇒ 画出来是一条缝，而且不报错。 */
async function setPvTab(key) {
  if (pvTab.value === key) return
  pvTab.value = key
  await _mountPvChart()
}

async function _mountPvChart() {
  _unmountPvChart()
  if (pvTab.value !== 'chart') return
  const opt = pvKindOpt.value
  if (!opt) return
  await nextTick()
  if (!pvChartEl.value) return
  _pvDispose = mountOption(pvChartEl.value, opt)
}

/** 「取消选用」/「确认选用」：**只改内存** `wizSel`，⛔ 不调任何保存接口。
 *  写库的唯一路径是向导底部的「确认 N 条 → 生成结构与绑定」（`confirmWizard`）。 */
function pvPick() {
  if (!pvCanPick.value) return
  if (!wizSel.value.includes(pvCand.value.id)) wizSel.value.push(pvCand.value.id)
  closePreview()
}

function pvUnpick() {
  if (!pvSelected.value) return
  const i = wizSel.value.indexOf(pvCand.value.id)
  if (i >= 0) wizSel.value.splice(i, 1)
  closePreview()
}

onBeforeUnmount(_unmountPvChart)

/** 勾选 / 取消「加入这份报告」。⛔ 跑不通的候选在模板里已经禁点，这里再挡一次。 */
function togglePick(c) {
  if (!c.preview || !c.preview.ok) return
  const i = wizSel.value.indexOf(c.id)
  if (i >= 0) wizSel.value.splice(i, 1)
  else wizSel.value.push(c.id)
}

/** 确认 → 落库（草案变指标）+ 拿回结构 / 槽位属性 / 绑定，填进下面的计划表单。
 *
 *  🔴 这里**只准备**，不建计划：写计划的路径全仓只有 `savePlan` 那一条（载荷形状、
 *  `spec_override`、`saving` 闸门都在它里面）。在这里再发一个 POST = 第二份要各自维护的载荷，
 *  而两份漂了的表现是"向导建的计划跑不出图"。 */
async function confirmWizard() {
  if (!wizSel.value.length || wizConfirming.value) return
  const chosen = (wizOut.value && wizOut.value.candidates || [])
    .filter(c => wizSel.value.includes(c.id))
  const items = chosen.map(c => ({
    name: c.name,
    expr: c.expr,
    default_table: c.default_table || '',
    time_column: c.time_column || '',
    dimensions: c.dimensions || [],
    chart: c.chart || {},
    definition: c.definition || '',
    // 有 id = 指标库里已有 ⇒ 直接绑，不新建（服务端也是照这个分支走的）
    metric_id: c.metric_id || '',
  }))
  wizConfirming.value = true
  wizErr.value = ''
  try {
    const out = await app.reportWizardConfirm({
      template_id: picked.value || 'data_overview',
      items,
    })
    applyWizardResult(out)
  } catch (e) {
    wizErr.value = (e && e.message) || '确认失败'
    wizState.value = 'error'
  } finally {
    wizConfirming.value = false
  }
}

/** 把确认结果铺到计划表单上。⚠️ 顺序要紧：`pickTemplate` 会**重置**表单/结构/草稿，
 *  所以先换模板，再往上盖向导这份。 */
function applyWizardResult(out) {
  const t = templates.value.find(x => x.id === (out.template_id || 'data_overview'))
  if (!t) {
    wizErr.value = '模板列表里没有这份模板，先点「刷新」再试。'
    wizState.value = 'error'
    return
  }
  pickTemplate(t)                                    // 起点：这份模板的默认表单
  struct.value = _normSections(out.sections, 'slots') // 结构 = 向导生成的那份（可继续手改）
  wizSlotMeta.value = out.slot_meta || {}             // 维度/图按槽位名挂着
  // 🔴 药丸上是**指标名**，落库走 id（批 7）：`binding_names` 是后端给的显示形态。
  // 拿 `bindings`（id）直接回填，用户看到的就是 `m_7f3a…`。
  form.value.bindings = { ...(out.binding_names || out.bindings || {}) }
  /* 🆕 批 B（PRD §5.4）+ 批 3：**向导新建的报告默认开两遍式**，但以向导里那一步的选择为准。
     存量计划不受影响（`pickTemplate` / `editPlan` 都不是这条路）。
     ⚠️ 这里一定已经有结构（向导就是靠结构回来的）⇒ 开关能随 `overrideOf` 一起下发。 */
  form.value.two_pass = wizTwoPass.value
  resetDrafts()

  const ms = out.metrics || []
  const made = ms.filter(m => m.created).length
  let msg = `已按向导生成结构：确认 ${ms.length} 条口径`
  msg += made ? `（新建 ${made} 条指标）` : '（全部复用库里已有的）'
  msg += '。检查绑定与周期，再点「保存为定期计划」。'
  if ((out.notes || []).length) msg += '　' + out.notes.join('　')
  note.value = msg

  wizOpen.value = false
  wizOut.value = null
  wizSel.value = []
  wizState.value = 'idle'
}

/** 「先试一次」—— 立刻按当前绑定生成一份，走 `trigger=manual`。
 *
 *  🔴 成功判据是返回体里的 **`ok`**，⛔ 不是 HTTP 状态：`ok=false` 也可能是 200
 *  （"导出失败" / "生成了但没能归档"）。只看状态码会把**没有产物**当成功展示。 */
/* ═══════════════════════════════════════════════════════════
   🆕 批 5：导出配置（规格 §8 E1~E8）
   🔴 `expTouched` 是**唯一**决定"版式/格式要不要发给服务端"的开关：
      没打开过这个弹窗时它必须保持 `false` ⇒ 请求里 `layout`/`format` 是空串
      （= 跟随模板）。漏了它，一个从没碰过导出的「先试一次」会把 official
      模板静默降级成 plain，而界面上什么都没变。
   ═══════════════════════════════════════════════════════════ */
const EXP_LAYOUTS = [
  { key: 'plain', label: '通用版式' },
  { key: 'brief', label: '简版（公文排版、不编号）' },
  { key: 'official', label: '正式公文（层级编号 + 落款）' },
]
const EXP_FORMATS = [
  { key: 'docx', label: 'Word（.docx）' },
  { key: 'pdf', label: 'PDF' },
]
const expOpen = ref(false)
const expBusy = ref(false)
/** ⚠️ `false` = 这次请求**不带**版式/格式（跟随模板）。 */
const expTouched = ref(false)
const expLayout = ref('plain')
const expFmt = ref('docx')
const expRange = ref(true)
const expWarnDoc = ref('1')
const expUnit = ref('')

/** PDF 能不能选：official/brief 只有 docx 那套渲染；有封面也一样（PDF 没有装帧层）。 */
function expFmtOk(key) {
  if (key !== 'docx') return expLayout.value === 'plain' && form.value.cover !== '1'
  return true
}
const expFmtWhy = computed(() => {
  if (expLayout.value !== 'plain' && expFmt.value !== 'docx') {
    return '公文版式只有 Word 有 —— 选 PDF 只会拿到一份通用版式的文件，而报告上看不出来。'
  }
  if (form.value.cover === '1' && expFmt.value !== 'docx') {
    return '这份要封面：PDF 没有装帧层，先关掉封面或改用 Word。'
  }
  return ''
})
const expSummary = computed(() => {
  const lay = (EXP_LAYOUTS.find(o => o.key === expLayout.value) || {}).label || expLayout.value
  const fmt = (EXP_FORMATS.find(o => o.key === expFmt.value) || {}).label || expFmt.value
  return `${fmt} · ${lay} · ${expRange.value ? '每章带数据区间' : '不带数据区间'}`
    + ` · ${expWarnDoc.value === '1' ? '告警写进文档' : '告警只在页面'}`
    + (expUnit.value.trim() ? ` · 落款：${expUnit.value.trim()}` : '')
})

/** 打开弹窗：把**当前模板**的版式/格式显示出来（⛔ 别显示成"默认 plain"）。 */
function openExportCfg() {
  expLayout.value = String((cur.value && cur.value.layout) || 'plain')
  expFmt.value = String((cur.value && cur.value.format) || 'docx')
  expOpen.value = true
}

/** E8：刷新预览页，**不下载、不落运行记录、不存计划**。 */
async function expPreview() {
  expOpen.value = false
  expTouched.value = true
  await previewNow(false)
}

/** E7：确认导出 = 走「先试一次」那条路（唯一一份生成载荷）。 */
async function expConfirm() {
  if (expBusy.value) return
  expOpen.value = false
  expTouched.value = true
  await runNow()
}

async function runNow() {
  if (!cur.value || running.value) return
  note.value = ''
  err.value = ''
  if (wizRangeErr.value) { err.value = wizRangeErr.value; return }
  genOut.value = null
  // 生成完还留着预览面板，两份数挨着放，人分不清哪份是"真要发的"。
  previewOut.value = null
  sendOut.value = null
  running.value = true
  try {
    const out = await app.reportGenerate({
      report_id: cur.value.id,
      bindings: bindingsOf(),
      period: '',
      // 「先试一次」必须与存下来的计划**长得一样**（结构/配色/装帧都一样），
      // 否则用户试出来的是出厂结构、存下去却是自定义结构。
      // 🆕 批 E：「先试一次」也算"现在这一次"⇒ 起止时间生效；⛔ 存计划时不带它。
      spec_override: previewOverride(),
      // `""` = 跟随模板（服务端据此继承 `spec.visual`）
      visual: String(form.value.visual || ''),
      // 三态：`null` = 跟随模板
      cover: form.value.cover === '' ? null : form.value.cover === '1',
      // 🆕 文风：试跑必须与存下来的计划**用同一条文风**，否则试出来的腔调不是那份计划的
      prompt_id: String(form.value.prompt_id || ''),
      /* 🆕 批 5：导出配置。`expTouched=false` ⇒ 版式/格式是空串（跟随模板）。
         🔴 这两个键⛔ 不能"总是带上"：那会把 official 模板静默降级成 plain。 */
      layout: expTouched.value ? expLayout.value : '',
      format: expTouched.value ? expFmt.value : '',
      include_data_range: expRange.value,
      warnings_in_doc: expWarnDoc.value === '1',
      sign_off_unit: expTouched.value ? String(expUnit.value || '').trim() : '',
    })
    genOut.value = out
    if (out && out.ok) await loadRuns()
  } catch (e) {
    err.value = (e && e.message) || '生成失败'
  } finally {
    running.value = false
  }
}

/** 🆕 预览：与「先试一次」**同一份绑定与结构**，只是不导出、不落运行记录、不发信。
 *  多指标槽位（`parts`）拆成多块显示 —— 它们的列与行**没有可比性**，
 *  ⛔ 别拼成一张表（拼出来每行都可能配错数）。 */
async function previewNow(narrative) {
  if (!cur.value || previewing.value) return
  note.value = ''
  err.value = ''
  /* 🔴 起止时间填错就别发请求：静默忽略 = 用户以为按这一段取的数，其实是全量。 */
  if (wizRangeErr.value) { err.value = wizRangeErr.value; return }
  previewing.value = true
  try {
    previewOut.value = await app.reportPreview({
      report_id: cur.value.id,
      bindings: bindingsOf(),
      period: '',
      // 🆕 批 E：**试跑路**（含起止时间）；保存路仍走 `overrideOf()`。
      spec_override: previewOverride(),
      /* 🆕 批 4：默认**不写叙述**（一次真实模型调用）。`true` 由用户点
         「连叙述一起预览」触发 —— 只有那一次才有逐章数值核对。
         🔴 `!!` 是必须的：模板里 `@click="previewNow"` 会把**事件对象**当参数传进来。 */
      narrative: !!narrative,
      // 🆕 批 5：预览必须与**导出配置里那个开关**一致，否则预览上写着、
      // 发出去的 docx 里没有（最伤信任的一种"两份不一样"）。
      include_data_range: expRange.value,
    })
  } catch (e) {
    // 🔴 失败必须落在这一屏：预览不上却静默，用户会以为"数就是没有"。
    err.value = (e && e.message) || '预览失败'
    previewOut.value = null
  } finally {
    previewing.value = false
  }
}

/** 预览面板要画的块：普通槽位一块；多指标槽位按 `parts` 拆成多块。 */
/** 🆕 BR-6：后端 `_fmt_num` 的同一口径（千分位 / 最多 4 位小数 / 去尾零）。 */
function cmpNum(v) {
  const n = Number(v)
  if (!Number.isFinite(n)) return String(v === null || v === undefined ? '' : v)
  return n.toLocaleString('zh-CN', { maximumFractionDigits: 4 })
}

const previewBlocks = computed(() => {
  const out = []
  for (const sec of ((previewOut.value && previewOut.value.sections) || [])) {
    const blocks = []
    for (const s of (sec.slots || [])) {
      if (s.parts && s.parts.length) {
        for (const p of s.parts) {
          blocks.push({ label: s.label, metric: p.metric, ok: p.ok, reason: p.reason,
                        columns: p.columns, rows: p.rows, row_count: p.row_count,
                        chart_key: '' })
        }
      } else {
        blocks.push({ label: s.label, metric: s.metric, ok: s.ok, reason: s.reason,
                      columns: s.columns, rows: s.rows, row_count: s.row_count,
                      chart_key: s.chart_key || '',
                      // 🆕 BR-6：上期对比（后端只给比得了的那些槽位）。
                      compare: s.compare || null })
      }
    }
    // 🆕 批 4：连叙述一起预览时，章节正文在 `sec.narrative`（没跑就是空串）。
    out.push({ heading: sec.heading, blocks, narrative: String(sec.narrative || '') })
  }
  return out
})

/** 🆕 批 4：某章的数值核对告警。服务端给的是一章一句 `「章名：3.2、17」` ——
 *  按前缀取，**原样显示**（⛔ 在这里重新拼中文，两份说法迟早对不上）。 */
function previewWarnOf(heading) {
  const pre = String(heading) + '：'
  const ws = (previewOut.value && previewOut.value.narrative_warnings) || []
  const hit = ws.find((w) => String(w).indexOf(pre) === 0)
  // 只回"数字那段"：章名已经印在紧上一行，重复一遍反而像两句不同的告警。
  return hit ? String(hit).slice(pre.length) : ''
}

/** 保存计划（新建 / 修改）。
 *  🔴 `created_by` **一个字都不传**：它是执行身份，服务端结构上就不收。 */
async function save() {
  if (!cur.value || saving.value) return
  note.value = ''
  err.value = ''
  /* 结构不合法就停在这里说清楚（服务端也会 400，但让人等到点保存才知道
     等于白填一遍）。 */
  if (structErr.value) {
    err.value = '模板结构还有问题：' + structErr.value
    return
  }
  const body = {
    name: String(form.value.name || '').trim(),
    cron: String(form.value.cron || '').trim(),
    bindings: bindingsOf(),
    recipients: parseRecipients(form.value.recipients),
    /* 🆕 视觉风格：`''` = 跟随模板（服务端据此继承 `spec.visual`）。
       ⚠️ 不是"不加视觉层" —— 那会让用户在列表里选过深红、保存后变回深蓝。 */
    visual: String(form.value.visual || ''),
    /* 🆕 封面与页码：三态。`null` = 跟随模板（⛔ 不是 `false`：那会把
       "没表态"存成"明确不要封面"，模板以后改了就静默不生效）。 */
    cover: form.value.cover === '' ? null
      : (form.value.cover === '1'),
    /* 🆕 文风：`''` = 不用文风（只用平台红线）。后端按它**重新钉版本**；
       列表里没有的 id 会被服务端 400 挡下（界面在 ④ 里先说了原因）。 */
    prompt_id: String(form.value.prompt_id || ''),
    // 🔴 **恒带这个键**：`null` 是"恢复出厂结构"的唯一表达（PATCH 里靠
    // `model_fields_set` 判"带没带"，⛔ 不是靠 `is not None`）。
    spec_override: overrideOf(),
  }
  saving.value = true
  try {
    if (editing.value) {
      await app.updateReportPlan(editing.value, body)
      note.value = '已保存修改'
      editing.value = ''
      tab.value = 'plans'
    } else {
      /* 「停用也保存」：`enabled` 恒为 true —— 停用是列表里的一个动作，
         ⛔ 不在新建时提供"先建成停用态"这种半状态。 */
      await app.createReportPlan({ report_id: cur.value.id, enabled: true, ...body })
      note.value = '计划已创建'
      tab.value = 'plans'
    }
    draftClear()   // 已落库 ⇒ 草稿没有存在的理由了
    await loadPlans()
  } catch (e) {
    err.value = (e && e.message) || '保存失败'
  } finally {
    saving.value = false
  }
}

/* 编辑 → 回「模板库」的配置面板（全屏只有一份表单实现，⛔ 别在列表里再长一份）。 */
function editPlan(p) {
  tab.value = 'lib'
  picked.value = p.report_id
  editing.value = p.id
  genOut.value = null
  note.value = ''
  err.value = ''
  armedDel.value = ''
  // 🆕 B2：这条计划改过结构 ⇒ 编辑器里要**显出它**（⛔ 显出出厂结构，
  // 那样人一按保存就把自定义结构覆盖掉了）。
  const ov = p.spec_override && Array.isArray(p.spec_override.sections)
    ? _normSections(p.spec_override.sections, 'slots') : []
  struct.value = ov.length ? ov : null
  resetDrafts()
  form.value = {
    name: p.name || '',
    cron: p.cron || '',
    recipients: (p.recipients || []).join(', '),
    bindings: { ...(p.bindings || {}) },
    // `""` = 跟随模板（⛔ 别回填成模板的 visual：那会把"跟随"焊成具体值）
    visual: p.visual || '',
    // 三态：`null` = 跟随模板（⛔ 回填成 `false` = 把"跟随"焊成"不要封面"）
    cover: p.cover === true ? '1' : (p.cover === false ? '0' : ''),
    // 文风：照原样回填。它已不可见时界面会**明说**（见 ④ 那段 warn），
    // ⛔ 别在这里悄悄清空 —— 那等于"打开编辑再保存"就把文风弄丢了。
    prompt_id: p.prompt_id || '',
    // 🆕 批 B：覆盖里**有这个键**才回填，没有 = 跟随模板（⛔ 用 `!!` 折成 `'0'`：
    // 那会把"跟随"焊成"关"，而模板可能是开的）。
    two_pass: typeof (p.spec_override || {}).enable_two_pass_narrative === 'boolean'
      ? ((p.spec_override || {}).enable_two_pass_narrative ? '1' : '0') : '',
  }
}

/* 🆕 7c 余项：「复制为新计划」。
   🔴 与 `editPlan` 走**同一份**回填（⛔ 别抄第二份：两份回填迟早有一份漏了某个键，
   而漏的表现是"复制出来的计划比原计划少了点东西"，界面上看不出来）。
   差别只有两处：`editing` 空着（= 新建）、名字后面加「副本」。 */
function copyPlan(p) {
  editPlan(p)
  editing.value = ''
  form.value = { ...form.value, name: ((p.name || p.report_id) + '（副本）').slice(0, 60) }
  note.value = '已按这条计划填好一份新的（还没保存）—— 改完点「保存计划」。'
}

function cancelEdit() {
  editing.value = ''
  note.value = ''
  err.value = ''
  if (cur.value) pickTemplate(cur.value)
}

async function togglePlan(p) {
  if (busyPlan.value) return
  busyPlan.value = p.id
  note.value = ''
  err.value = ''
  armedDel.value = ''
  try {
    await app.updateReportPlan(p.id, { enabled: !p.enabled })
    note.value = p.enabled ? '已停用这条计划' : '已启用这条计划'
    await loadPlans()
  } catch (e) {
    err.value = (e && e.message) || '操作失败'
  } finally {
    busyPlan.value = ''
  }
}

/** 删除 = **两下**。第一下只把按钮换成"再点一次确认删除"（`armedDel`），
 *  第二下才真删；换任何一条计划/做任何别的动作都会解除武装。 */
async function delPlan(p) {
  if (armedDel.value !== p.id) {
    armedDel.value = p.id
    note.value = '再点一次「确认删除」—— 已生成过的报告不会被删，只是以后不再自动跑。'
    return
  }
  armedDel.value = ''
  note.value = ''
  err.value = ''
  try {
    await app.deleteReportPlan(p.id)
    if (editing.value === p.id) editing.value = ''
    note.value = '已删除计划「' + (p.name || p.report_id) + '」'
    await loadPlans()
  } catch (e) {
    err.value = (e && e.message) || '删除失败'
  }
}

/* 🆕 批 D：打开审计详情（点运行记录一行 / 从已生成回执按 id）。
   一次只开一个：换一条时直接把 `auditRow` 换掉，⛔ 不叠两层。 */
async function openAudit(r) {
  if (!r || !r.id) return
  auditRow.value = r
  audTab.value = 'base'
  audCopied.value = ''
  if (_audCopiedTimer) { clearTimeout(_audCopiedTimer); _audCopiedTimer = null }
  audit.value = { state: 'loading', data: null, err: '' }
  try {
    audit.value = { state: 'ok', data: await app.getReportRun(r.id), err: '' }
  } catch (e) {
    audit.value = { state: 'error', data: null, err: (e && e.message) || '' }
  }
}

function closeAudit() {
  /* 关掉就清掉"已复制"的提示：下次打开同一条记录时那颗字不能还亮着。 */
  audCopied.value = ''
  auditRow.value = null
  audit.value = { state: '', data: null, err: '' }
}

function setAudTab(k) { audTab.value = k }

/* 从「已生成」回执点进去：那条记录可能不在当前 30 条里
   ⇒ 切到运行记录、把它补进列表头（否则表格里没有"它"，人不知道看的是哪一条）。 */
async function openAuditById(runId) {
  tab.value = 'runs'
  await openAudit({ id: runId })
  const d = audit.value.state === 'ok' ? audit.value.data : null
  if (d && d.id && !runs.value.some(r => r.id === d.id)) {
    runs.value = [d, ...runs.value]
  }
}


/* 🔴 U1：结构校验失败时**自动展开 ③** —— 否则保存按钮是灰的，人不知道去哪儿改。 */
watch(structErr, (v) => {
  if (v) openGroups.value = { ...openGroups.value, struct: true }
})

onMounted(loadAll)
</script>
