<template>
  <div class="rpt-view">
    <!-- 🔴 页头按原型重排（2026-10-31 用户：「完全参照我的来设计」）：
         左侧 = 标题 + 来源标签 + 一句副标题；右侧 = 动作（自由生成 / 刷新）。
         ⛔ 页头不再出现「说明」折叠（2026-10-30 用户原话：「没有所谓的说明」）。 -->
    <div class="rpt-pagebar">
      <div class="rpt-pagebar-main">
        <div class="rpt-title-row">
          <h2>报告</h2>
          <span class="rpt-tag rpt-tag-solid">模板由平台提供</span>
        </div>
        <p class="rpt-lede">
          模板决定骨架，绑定决定<strong>这份报告在本空间里取哪些数</strong>。产物落在「文件」屏与「计划」页。
        </p>
      </div>
      <div class="rpt-pagebar-actions">
        <!-- 自由生成**不用模板** ⇒ 放在页头动作区，⛔ 只挂在某张模板卡里。 -->
        <button class="tk-btn rpt-freebtn" type="button" @click="freeOpen = true">
          <span v-html="Icons.sparkle"></span> 自由生成
        </button>
        <button class="tk-btn rpt-refresh" type="button" :disabled="tplState === 'loading'"
                aria-label="刷新" title="重新读取模板、计划与运行记录" @click="loadAll">
          <span v-html="Icons.refresh"></span>
        </button>
      </div>
    </div>

    <!-- 页内三 tab。🔴 ⛔ 不加侧栏 tab：`App.vue` 的 `tabs` 被结构检查按 `indexOf` 钉着先后
         （Ⓐ0 那条），而这是**一屏内的视图切换**，不是新模块。 -->
    <div class="rpt-tabs">
      <button v-for="tb in TABS" :key="tb.key" type="button"
              class="rpt-tab" :class="{ on: tab === tb.key }" @click="tab = tb.key">
        {{ tb.label }}
        <span v-if="tb.key !== 'runs' && tabCount(tb.key) > 0"
              class="rpt-tab-n">{{ tabCount(tb.key) }}</span>
      </button>
    </div>

    <!-- 提示条放在 tab 外面：三个 tab 共用同一个位置，⛔ 别让同一件事在三个地方各说一遍。
         🆕 2026-11-04（用户：「这个提示怎么在左下角啊，一点都不醒目。提示放在右下角以
         卡片形式展示，主动滑出 3s 主动淡出」）⇒ **失败**走右下角浮卡 `.rpt-errcard`，
         成功回执（`note`）仍留在页内。⛔ 别把 `note` 也搬过去（那是"做成了"的回执，
         会自动消失），也⛔ 别把这条当成全仓口径 —— 本仓默认仍是「就地显示、不弹 toast」。 -->
    <div v-if="note" class="tk-bar">
      <span class="tk-note">{{ note }}</span>
    </div>

    <!-- 🆕 2026-11-04：**失败** = 右下角浮卡（滑入 → 3s → 淡出）。
         🔴 `Teleport` 到 body：`.rpt-view` 是滚动容器，留在里面会被它裁掉
         （本仓「浮层被裁剪」踩过两回）。`role="alert"` 让读屏也立刻读出来。
         🔴 「SMTP 未配置」必须**带一条能直达修复点的地址**：真正的写入口在门户的
         「推送」弹窗里，这一屏自己配不了 ⇒ 这条错误**不参与 3s 自动淡出**
         （见脚本里那个 `watch`），否则 3 秒后连入口一起没了。
         ⛔ 别只把原因打在屏上就完事。 -->
    <Teleport to="body">
      <Transition name="rpt-errcard">
        <div v-if="err" class="rpt-errcard" role="alert" aria-live="assertive">
          <span class="rpt-errcard-t">{{ err }}</span>
          <a v-if="smtpInErr" class="rpt-link" :href="SMTP_CONSOLE_URL"
             target="_blank" rel="noopener">去配置邮件 ↗</a>
        </div>
      </Transition>
    </Teleport>

    <!-- ══════════════════════════════════════════════════════════════ 模板库 -->
    <template v-if="tab === 'lib'">
      <!-- 🆕 主从两栏：左栏只回答"选哪份"，右栏只回答"这份怎么配"。
           ⛔ 模板变多时右栏位置不动（旧版把配置面板堆在网格下面，模板越多滚得越远）。 -->
      <div class="rpt-shell">
        <aside class="rpt-rail">
          <div class="rpt-rail-head">
            <!-- 🆕 2026-10-30：放大镜放在框**里面**（左侧），⛔ 不是框外单独一颗 ——
                 框外那颗要跟着框一起排高度，窄屏/换字号时左右会错开半行。
                 `pointer-events:none`：它是装饰，点它也算点框（否则点在图标上不聚焦）。 -->
            <div class="rpt-search-wrap">
              <span class="rpt-search-ico" aria-hidden="true" v-html="Icons.search"></span>
              <input v-model="tplQuery" class="rpt-in rpt-search" type="search"
                     placeholder="搜索模板（名称 / 用途）" aria-label="搜索模板" />
            </div>
            <!-- 🆕 2026-10-30（第十一轮，用户提出）：「向导建报告」放回**搜索框正下方**，
                 与它**同高同宽**（两件 CSS 都是 45px）。⛔ 别退回那一行淡色文字链 ——
                 用户的原话是「哪个向导建报告也需要一样的高宽度，放在搜索模版下方」：
                 它是一个**动作**，挤在「6 份模板」右侧时既点不准，也看不出是按钮。
                 模板数退成下面那行淡字（信息还在，只是不再占按钮的位置）。 -->
            <!-- 🆕 2026-11-01（用户：「向导建报告…不是已经有了自由生成了嘛」）：
                 🔴 向导**不建报告、也不建模板** —— 它只把「指标库 + schema 候选」铺成
                 一份**计划**的结构与绑定（`confirm` 只回给前端，计划仍走 `savePlan`），
                 而计划只有管理员能存 ⇒ 对普通用户这是一条走不出去的入口。
                 所以：① 改名为「指标向导 · 配计划」（别再叫"建报告"）；
                       ② 挂 `canPlan`；③ 位置仍在搜索框正下方（它需要一个模板作结构起点）。
                 普通用户不受影响：他们仍可手动绑定 +「先试一次」，也能建/改自己的个人模板。 -->
            <button v-if="canPlan" type="button" class="tk-btn rpt-wizard-btn" @click="openWizard">
              <span aria-hidden="true" v-html="Icons.sparkle"></span>指标向导 · 配计划
            </button>
            <!-- 🆕 2026-11-01（用户：「新建空白模板…只是一个 svg 放在这行右侧；
                 可用与缺模块可以删掉」）：筛选行只剩「全部」计数，右端放新建图标键。
                 ⛔ 别把新建键单独占一行（一行文字链比一个 26px 图标更占地方，
                 也让这一行的高度和图标对不齐）。派生副本仍走模板卡片底部的「另存」。 -->
            <div class="rpt-filterrow">
              <span v-if="tplState === 'ok'" class="rpt-filter on">全部<b>{{ visibleTemplates.length }}</b></span>
              <button type="button" class="rpt-newtpl" :class="{ on: newTplOpen }"
                      :aria-label="newTplOpen ? '取消新建' : '新建空白模板'"
                      :title="newTplOpen ? '取消新建' : '新建空白模板'"
                      @click="newTplOpen ? cancelNewTpl() : openNewTpl()">
                <span aria-hidden="true" v-html="Icons.plus"></span>
              </button>
            </div>
            <template v-if="newTplOpen">
              <input v-model="newTplName" class="rpt-in rpt-newtpl-in" maxlength="60"
                     placeholder="给这份模板起个名字" aria-label="新模板名称" />
              <div class="rpt-actions">
                <button class="tk-btn" :disabled="tplBusy" @click="createBlankTemplate">确定新建</button>
                <!-- 🔴 入口按角色分：管理员走 ②「模板结构」+「存进这份模板」，
                     普通用户走卡片底部的「编辑模板结构」（他们没有 ②）。 -->
                <span class="rpt-hint">{{ canPlan ? '建好去右侧「模板结构」改章节，改完点「存进这份模板」' : '建好去右侧「编辑模板结构」改章节' }}</span>
              </div>
            </template>
          </div>

          <!-- 🔴 三态分开：**别让「还没读到」渲染成「一份模板都没有」**。 -->
          <div v-if="tplState === 'loading'" class="rpt-rail-body tk-dim">正在读取模板…</div>
          <div v-else-if="tplState === 'error'" class="rpt-rail-body">
            <div class="rpt-rail-err"><b>模板读取失败</b><br />{{ tplErr }}</div>
            <button class="tk-btn" @click="loadAll">重试</button>
          </div>
          <div v-else-if="!templates.length" class="rpt-rail-body tk-dim">
            平台还没有可用的报告模板；右上「新建空白模板」可以自己建一份。
          </div>
          <div v-else class="rpt-rail-list" role="listbox" aria-label="报告模板">
            <!-- 🆕 2026-10-31：按业务域分组（用户：「默认模板太少了，只适用于公安行业」）。
                 🆕 同日晚：组头变成**折叠开关**（用户：「默认需要折叠吧」）—— 模板长到
                 10 份以上时，一屏全展开会把「我的模板」挤出视野。
                 🔴 默认**收起**；但**搜索时全部展开**、**选中模板所在的组自动展开**：
                 否则用户搜到一个名字、却看见组头下面一片空白（以为是"没搜到"）。 -->
            <template v-for="grp in templateGroups" :key="grp.domain">
              <button type="button" class="rpt-group-h" :aria-expanded="isGroupOpen(grp.domain)"
                      @click="toggleRailGroup(grp.domain)">
                <span class="rpt-group-caret" :class="{ open: isGroupOpen(grp.domain) }"
                      aria-hidden="true">›</span>
                <span class="rpt-group-name">{{ grp.domain }}</span>
                <span class="rpt-group-n">{{ grp.items.length }}</span>
              </button>
            <div v-if="isGroupOpen(grp.domain)" class="rpt-group-body">
            <!-- 🔴 依赖模块缺的模板**灰显而不是隐藏**：隐藏 = 用户不知道为什么
                 没有他要的那份。`title` 里给出原因，行尾一个 `!` 角标。 -->
            <template v-for="t in grp.items" :key="t.id">
            <!-- 🆕 2026-11-01（用户：「自建模板改名与删除放在模板列表这一侧，删除按键武装删除，
                 改名双击即可」；再追加「双击之后直接在原名称处修改，不需要下方再加输入框」）：
                 删：右侧 22px 图标键，第一下武装（变红 + 「再点一次」），第二下才真删。
                 改：双击行名，**整条行换成编辑态**，输入框就落在名字原来的位置。
                 🔴 编辑态必须是 `<div>`：`<input>` 是交互内容，HTML 不允许出现在
                 `<button>` 里（嵌进去轻则聚焦/回车行为错乱，重则内层被丢掉）。 -->
            <div class="rpt-item-wrap"
                 :class="{ sel: picked === t.id, off: !tplReady(t), act: canEditRow(t) }">
            <div v-if="renameId === t.id" class="rpt-item rpt-item-edit"
                 :class="{ sel: picked === t.id, off: !tplReady(t) }">
              <span class="rpt-item-dot" aria-hidden="true"></span>
              <span class="rpt-item-main">
                <span class="rpt-item-name">
                  <input :ref="setRenameInput" v-model="renameName" class="rpt-rename-in"
                         maxlength="60" placeholder="模板新名字" aria-label="模板新名字"
                         @keydown.enter.prevent="doRename"
                         @keydown.esc.prevent="cancelRowRename"
                         @blur="cancelRowRename" />
                </span>
                <span class="rpt-item-meta">Enter 保存 · Esc 取消</span>
              </span>
            </div>
            <button v-else type="button"
                    class="rpt-item" :class="{ sel: picked === t.id, off: !tplReady(t) }"
                    role="option" :aria-selected="picked === t.id"
                    :disabled="!tplReady(t)"
                    :title="t.error ? t.error
                      : (tplReady(t) ? t.description
                        : '依赖的模块「' + t.requires_modules.join('、') + '」在本空间没有开通')"
                    @click="pickTemplate(t)"
                    @dblclick="startRowRename(t)">
              <span class="rpt-item-dot" aria-hidden="true"></span>
              <span class="rpt-item-main">
                <!-- ⚠️ 名字与角标**分成两个 flex 子项**：`.rpt-item-name` 上一版是
                     `overflow:hidden;text-overflow:ellipsis`，角标塞在里面 ⇒
                     名字一长就被省略号**连角标一起吃掉**（看不出来是自定义那份）。 -->
                <span class="rpt-item-name"><span class="rpt-item-title">{{ t.name }}</span
                  ><span v-if="t.custom" class="rpt-item-badge mine">自定义</span
                  ><span v-if="t.visibility === 'private'" class="rpt-item-badge priv">个人</span></span>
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
              <!-- 🆕 2026-10-30：可点行右侧给一枚**弱化的行进入箭头**。六行长得一样、
                   又都不带下划线，"这一行能点"原本只能靠悬停变色才知道。
                   `aria-hidden` —— 语义已经由 `role="option"` 承担，读屏不需要重复。 -->
              <span v-else class="rpt-item-go" aria-hidden="true">›</span>
            </button>
            <!-- 编辑态不显示删除键：两枚动作挤在同一行右侧会让人以为"删的是输入的那份草稿"。 -->
            <button v-if="canEditRow(t) && renameId !== t.id" type="button"
                    class="rpt-item-del" :class="{ armed: delArmedId === t.id }"
                    :aria-label="delArmedId === t.id ? '再点一次确认删除' : '删除这份模板'"
                    :title="delArmedId === t.id ? '再点一次确认删除' : '删除这份模板'"
                    @click.stop="removeTemplate(t)">
              <span v-if="delArmedId === t.id" class="rpt-item-del-t">确认删</span>
              <span v-else v-html="Icons.close" aria-hidden="true"></span>
            </button>
            </div>
            </template>
            </div>
            </template>
            <div v-if="!visibleTemplates.length" class="rpt-rail-body tk-dim">
              没有匹配「{{ tplQuery }}」的模板。
            </div>
          </div>
          <!-- 列表脚（原型 `list-foot`）：左 = 总数，右 = 可用性一句话。
               ⛔ 只在读到之后出现：加载中/失败时写"共 0 个"就是拿没读到当没有。 -->
          <div v-if="tplState === 'ok' && templates.length" class="rpt-rail-sub">
            <span class="rpt-rail-count">共 {{ templates.length }} 个模板</span>
            <span class="rpt-rail-note" :class="{ warn: railBlockedCount > 0 }">
              {{ railBlockedCount > 0 ? railBlockedCount + ' 个缺模块' : '全部可用' }}
            </span>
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
            <h3 class="rpt-h3">用指标向导配计划</h3>
            <span class="rpt-tag">四步 · 每条候选都会真查一次库</span>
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
          <!-- 🆕 2026-11-01：每一步是一张**卡**（`.rpt-wiz-panel`）——
               原来题与题之间只有一条 1px 分隔线，整屏与右栏编辑器的底色糊在一起，
               读起来像一张长表单而不是"一步一问"。 -->
          <div v-show="wizStep === 1" class="rpt-wiz-panel">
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
            按「{{ cur ? cur.name : '数据概览报告（默认）' }}」生成结构：
            第一条进「总览 · 核心指标」，其余各占「分项」一个槽位；带分类维度的会配一张图。
            确认后仍可手改结构。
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
              按关键词找指标库里已发布、你可见的口径。没命中时，给的是按表结构推的草案，列名取自内省。
            </span>
          </div>

          </div>
          <div v-show="wizStep === 2" class="rpt-wiz-panel">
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
              先选「按哪个时间列」，否则起止时间无处可落。
            </span>
            <span v-else class="tk-dim">
              只作用于这一次预览 / 试跑，按「{{ wiz.time_column }}」取这一段。保存成定期计划时不写死日期，每次按周期取数。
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
              这张表的列没读到（{{ wizColErr }}）。第 ③④ 题先空着也能生成候选。
            </span>
          </div>

          <div class="rpt-wiz-q">
            <label for="wz-aud">⑤ 给谁看</label>
            <select id="wz-aud" v-model="wiz.audience" class="rpt-in rpt-select">
              <option value="">（不限）</option>
              <option v-for="a in wizOpts.audiences" :key="a" :value="a">{{ a }}</option>
            </select>
            <span class="tk-dim">
              只影响叙述的口吻，不影响口径。
            </span>
          </div>

          </div>
          <div v-show="wizStep === 3" class="rpt-wiz-panel">
          <div v-if="wizNote" class="ext-sk-note">{{ wizNote }}</div>

          <!-- 🆕 2026-11-01：**空态**。原来走到这一步是一片空白 —— 正文什么都不渲染，
               唯一的按钮在页脚，人要自己发现"得先点那个"。这里把「这一步要干什么」
               和那颗按钮直接摆在正文里；页脚那颗只在已生成过候选时出现（叫「重新生成候选」），
               两个不同时出现。 -->
          <div v-if="wizState === 'idle' && !wizOut" class="rpt-wiz-empty">
            <div class="rpt-wiz-emptyh">还没有候选</div>
            <p class="tk-dim">
              每条候选都会按你的权限真查一次库（限 20 行），跑不通的不能勾选。
            </p>
            <button type="button" class="tk-btn primary rpt-wiz-run" @click="runWizard">
              生成候选
            </button>
          </div>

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
              <b>待确认</b> = 这次向导新生成、<b>还没写进指标库</b>的候选 —— 它只活在这一屏的内存里；
              <b>已落库</b> = 指标库里治理过的口径，确认时直接绑定。
              勾选<b>只改内存</b>，向导最后那一下「确认」才写入语义资产库。
              <!-- 🆕 2026-11-01：三句**逐行重复**的说明（跑不通/直接绑定/新建为指标）上提到这里。
                   原来它们挂在每一行里，20 条候选就重复 20 遍 —— 把表格撑高、把差异淹掉。
                   🔴 这两句说的都是**行上的状态怎么读**，不是行自己的数据。 -->
              <span class="rpt-wiz-leg">
                勾选框<b>灰着</b> = 跑不通（原因看「试跑」列）；<b>待确认</b>的在确认时新建为指标（分组「报告向导」）再绑槽位。
              </span>
            </div>
            <!-- 🔴🆕 2026-11-01：候选表 **6 列 → 4 列**。原来「口径 / 维度」各占一列，
                 整表 `min-width:760px`，而右栏 = 内容宽 − 344px ⇒ 窗口窄于 ~1280 时
                 表面必须横向滚，「详情」那颗按钮永远在滚动外面。
                 现在口径/维度降成指标单元格里的第二、三行（本来也不是拿来横比的），
                 表宽跟着内容走，右侧按钮不再被推出屏外。 -->
            <div v-if="wizOut.candidates.length" class="rpt-wiz-tblwrap">
              <table class="rpt-table rpt-wiz-tbl">
                <thead>
                  <tr>
                    <th class="rpt-wiz-thpick">选</th>
                    <th>指标（含口径 / 维度）</th>
                    <th class="rpt-wiz-thrun">试跑（限 20 行）</th>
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
                      <div class="rpt-wiz-meta">
                        <span class="rpt-wiz-metak">口径</span>
                        <code class="rpt-wiz-expr">{{ c.expr }}</code>
                        <span v-if="c.default_table" class="tk-dim">表：{{ c.default_table }}</span>
                        <span class="rpt-wiz-metak">维度</span>
                        <span class="tk-dim">{{ (c.dimensions || []).length ? c.dimensions.join('、') : '—' }}</span>
                      </div>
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
                        {{ wizSel.includes(c.id) ? '已加入' : '' }}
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
          <div v-show="wizStep === 4" class="rpt-wiz-panel">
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
              还没有选任何指标 —— 回第 3 步勾选（一条都没选就确认，等于建一份全缺数据的报告）。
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
          <!-- 🆕 2026-11-01：这颗只在**已经生成过**（或上一次失败）时出现，叫「重新生成候选」；
               第一次进来时正文本里那颗「生成候选」才是主入口 —— 两颗不同时出现，
               免得人在同一屏看到两个一样的按钮、不知道该点哪个。 -->
          <button v-if="wizStep === 3 && (wizOut || wizState === 'error')"
                  class="tk-btn rpt-wiz-run"
                  :disabled="wizState === 'loading' || wizConfirming"
                  @click="runWizard">
            {{ wizState === 'loading' ? '正在试跑…' : '重新生成候选' }}
          </button>
          <button v-if="wizStep === 4" class="tk-btn rpt-wiz-confirm"
                  :disabled="!wizSel.length || wizConfirming" @click="confirmWizard">
            {{ wizConfirming ? '正在写入…' : ('确认 ' + wizSel.length + ' 条 → 生成结构与绑定') }}
          </button>
          <span class="tk-dim rpt-wiz-foothint">
            候选按你的权限真查一次库（限 20 行），这里看到的数就是报告里的数。确认只填表单，不建计划。
          </span>
          </div>
        </section>

      <section v-else-if="cur" class="rpt-sec rpt-editor">
        <!-- 🆕 2026-10-30：模板标题单独一档字（20px），标签收到标题**下面**一行。
             原来标题与七八枚标签挤在同一行，字号 15px 与组标题一样 ——
             "当前在看哪份模板"看不出层级。 -->
        <!-- 🆕 2026-10-31（用户提出）：「右侧的标题弄成一张**独立的卡片**」——
             标题 / 标签 / 一句说明 / 底部那排信息（结构·版式·周期·计划·最近使用）收进
             同一张白卡；⛔ 原来它们散在 `.rpt-editor`（`--c-surface-alt` 底）上，
             与下面的表单没有边界，"当前在看哪份模板"和"要改什么"糊成一团。 -->
        <div class="rpt-tplcard">
        <div class="rpt-edhead">
          <div class="rpt-edhead-main">
            <!-- 原型 `config.jsx` 的 crumb：编号 · 版本 · 来源，一行小字压在标题上面。
                 ⚠️ 版本只在这里出现一次（下面标签排里不再重复）。 -->
            <p class="rpt-crumb">
              <span class="rpt-crumb-code">{{ cur.id }}</span>
              <span class="rpt-crumb-sep">·</span>
              <span>V{{ cur.version }}</span>
              <span class="rpt-crumb-sep">·</span>
              <span>{{ cur.editable ? '自定义模板' : '平台模板' }}</span>
            </p>
            <h3 class="rpt-tpl-title">{{ cur.name }}</h3>
            <div class="rpt-tags">
              <span class="rpt-tag">{{ cur.format }}</span>
              <span class="rpt-tag">{{ cur.sections.length }} 章</span>
              <span v-if="visualLabel" class="rpt-tag">{{ visualLabel }}</span>
              <span v-if="cur.cover" class="rpt-tag">有封面</span>
              <!-- 🆕 S4：这件事**必须写在屏幕上**。出厂模板改了会随发版消失；
                   自定义模板改了所有「跟随模板」的计划下一期就跟着变。⛔ 不能长得一样。 -->
              <span class="rpt-tag" :class="{ warn: !cur.editable }">{{ cur.editable ? '自定义模板' : '出厂模板（只读）' }}</span>
              <span v-if="editing" class="rpt-tag warn">正在编辑计划</span>
              <!-- 草稿恢复必须**说出来**：否则用户会以为自己上次真的保存了。 -->
              <span v-if="draftRestored" class="rpt-tag">已恢复上次没保存的填写</span>
            </div>
          </div>
          <!-- 🆕 2026-10-31（用户：「数据概览报告右侧的自由生成」）：卡片右端一枚弱化按钮。
               🔴 它与左上角那个入口**同一个抽屉**（`freeOpen`）—— 只是位置不同：
               在卡片里看模板时，人想到的是"这份模板不合适，那我干脆不按模板来"。 -->
          <button type="button" class="rpt-tplfree" @click="freeOpen = true">
            <span aria-hidden="true" v-html="Icons.sparkle"></span> 自由生成
          </button>
        </div>
        <!-- 🔴 描述里带 Markdown 的 `**加粗**`（出厂模板就是这么写的）：直接插值会把星号
             原样画到屏上（「按一到两个**指标口径**」）。这里只做**去标记**，不解析成 HTML
             —— 那段文字来自服务端，插 `v-html` 等于给自己开一条注入面。 -->
        <p class="rpt-tpl-desc">{{ descText }}</p>
        <!-- 🆕 2026-10-31（用户第二次改口）：「下方的一些信息…参考我的代码」⇒
             这排规格从**卡片右下角**挪到**说明下面**，按原型 `config.jsx` 的 `meta-chips`
             做成一到两行小字（`·` 分隔、⛔ 不用 dt/dd 那种双色对照表）。
             🔴 它必须在 `v-if="canPlan"` **之外**：普通用户也要看得到这份模板的规格
             —— 之前它挂在底栏里正是为了这条，这次挪位置**不能把它挪进管理员分支**。
             ⚠️ 每一项都必须是**服务端真有的**：`最近使用` 取这一份模板
             名下计划的 `last_run_at` 最大值，一条计划都没有就如实说「还没有计划用过」——
             ⛔ 别用"今天/刚刚"凑一个好看的时间（编出来的时间会让"这份到底跑过没有"永远查不清）。 -->
        <!-- 🆕 2026-11-01（用户：「结构 … 是不是都有必要留着」）：
             「结构」那项删掉 —— 上面两枚标签（`自定义模板` / `出厂模板（只读）`）已经说过
             同一件事，两处并排只会显得卡里塞了两份状态。空值项也不再占位：
             没有任何计划时不显示「近期使用」（`计划 0 条` 已经答了）；没有建议周期时
             不显示「未建议」。⛔ 别为了凑满五项把空话写回屏上。 -->
        <dl class="rpt-tplmeta">
          <div class="rpt-tplmeta-i"><dt>版式</dt><dd>{{ layoutLabelOf(cur.layout) }}</dd></div>
          <div v-if="cur.periodic_default" class="rpt-tplmeta-i">
            <dt>默认周期</dt><dd>{{ cur.periodic_default }}</dd>
          </div>
          <div class="rpt-tplmeta-i"><dt>计划</dt><dd>{{ tplPlanCount }} 条</dd></div>
          <div v-if="tplPlanCount" class="rpt-tplmeta-i">
            <dt>最近使用</dt><dd>{{ tplLastUsedText }}</dd>
          </div>
        </dl>
        <!-- 🔴 出厂模板的「派生一份可改的副本」入口**必须存在**：向导是从指标反推新建，
             不是从这份模板派生 —— 删掉它就等于这份模板永远不能改章节。用户口头要删的是
             **那一整行按钮**，所以这里收成卡片底部一枚弱化文字动作。
             ⚠️ 这一行现在只装这一个动作（规格已挪到上面），所以整行跟着它一起 `v-if`。 -->
        <!-- 🆕 2026-10-31（用户：「支持自建，所有用户」）：另存**不再只给管理员**——
             普通用户存下来的是**个人模板**（只有自己看得到、选得到）。 -->
        <div v-if="!cur.editable" class="rpt-tplcard-foot">
          <div class="rpt-tplfoot">
            <button type="button" class="rpt-linkbtn"
                    @click="saveAsOpen ? cancelSaveAs() : openSaveAs()">
              {{ saveAsOpen ? '取消另存' : '另存一份可改的副本' }}
            </button>
            <template v-if="saveAsOpen">
              <input v-model="saveAsName" class="rpt-in" maxlength="60"
                     style="max-width:260px" aria-label="自定义模板名称"
                     placeholder="给这份模板起个名字" />
              <button class="tk-btn" :disabled="tplBusy" @click="saveAsTemplate">确定另存</button>
            </template>
            <!-- 🆕 2026-10-31（用户问「另存一份可改的副本有用吗」）：这句话是**必要**的 ——
                 另存完屏幕上几乎什么都不变（只有模板头一个角标），而真正改结构要跑到下面
                 第三组、再回来点一次「存进这份模板」。不说清楚"什么时候才需要它"，
                 用户就会觉得这个按钮没用。
                 🆕 2026-11-01（用户：「只有自己复制一份出来，才能看到模板结构」）：
                 出厂模板的结构已锁成只读 ⇒ 这里不再说"只改一份计划就不必另存"
                 （那句话现在会把人引到一条**不存在**的路上）。 -->
            <span class="rpt-tplwhy">出厂模板的章节<b>只读</b>；另存后在副本上改，改完给新计划用</span>
          </div>
        </div>
        <!-- 🆕 2026-11-01（用户：「这个『编辑模板结构』是否可以去掉呢」）：
             管理员能看见 ②「模板结构」（`canPlan` 是 level>=100），在那边改完点
             「存进这份模板」就能写回模板本体 ⇒ 卡片底部这颗只剩**看不见 ③ 的普通用户**需要。
             🔴 同时收进 `canEditTpl`：别人的空间模板上这颗键点了什么都不会发生
             （编辑器容器在 `.rpt-tplacts` 里，本来就挂在 `canEditTpl` 上）。 -->
        <div v-else-if="!canPlan && canEditTpl" class="rpt-tplcard-foot">
          <div class="rpt-tplfoot">
            <button type="button" class="rpt-linkbtn"
                    title="保存后，跟随这份模板的计划下一期开始用新结构"
                    @click="tplStructOpen ? closeTplStruct() : openTplStruct()">
              {{ tplStructOpen ? '收起结构编辑' : '编辑模板结构' }}
            </button>
          </div>
        </div>
        </div><!-- /.rpt-tplcard -->
        <p v-if="pickedNotInList" class="rpt-hint warn">
          当前模板不在左栏的筛选结果里（选中项保留，清空搜索即可看到它）。
        </p>

        <!-- 🆕 S4：模板写入口。🆕 2026-10-31：**自己的私有模板自己管** ——
             `canEditTpl` = 管理员，或这份是我建的（服务端同样只认"创建者本人或管理员"）。
             ⛔ 别让普通用户看见改不了的那份的按钮：点了 403 比不放按钮更糟。 -->
        <div v-if="canEditTpl" class="rpt-tplacts">
          <!-- 🆕 2026-10-31：出厂模板的「另存」已收进卡片底部（`.rpt-tplfoot`），
               这里只剩自定义模板的写操作。
               🆕 2026-11-01（用户：「为啥自定义的模板要单独弄一块文字，显示 把「模板结构」
               的结构存进这份模板 / 一句说明「还没改过结构」/ 编辑模板结构 / …」）：
               「把计划级结构存进这份模板」只在**真的有计划级改动**（`struct` 非空）时出现，
               ⛔ 不再常驻一颗灰按钮 + 一句「还没改过结构」去解释它 —— 对刚建好模板的人是纯噪声。
               改名/删除已在左栏（双击 / 行右端武装键），⛔ 别再搬回来。 -->
          <div v-if="cur.editable && (struct || (canPlan && cur.visibility === 'private'))"
               class="rpt-actions" style="margin:0 0 8px;">
            <!-- 🔴 存进模板 = **所有跟随它的计划**下一期都跟着变。
                 所以按钮上写明是"存进模板"，⛔ 别只写"保存"。 -->
            <button v-if="struct" class="tk-btn" :disabled="tplBusy" @click="saveStructToTemplate"
                    title="把「模板结构」里改过的结构存进这份模板">
              把「模板结构」的结构存进这份模板
            </button>
            <!-- 🆕 2026-10-31：个人模板 → 空间模板（**只有管理员能拨**，服务端同权）。
                 不写明"拨完同事都能用"的话，管理员会把它当成一次普通的重命名。 -->
            <button v-if="canPlan && cur.visibility === 'private'" class="tk-btn"
                    :disabled="tplBusy" @click="promoteTemplate"
                    title="拨完之后全空间的人都能看到、都能用这份模板">
              设为空间模板
            </button>
          </div>
          <!-- 🆕 2026-11-01（用户：「希望用户都可以去建一份全新模板」）：
               自定义模板**自己那份**章节/槽位编辑器。
               🔴 为什么必须有它：上面那组「模板结构」只在 `canPlan` 时出现
               （它改的是**计划**的结构），普通用户建的个人模板在那里**根本改不到** ——
               从零新建的模板没有出厂结构可继承，没有这一块就等于"建出来不能再改"。
               ⚠️ 保存的是**模板本身**（`PUT /templates/{id}`），跟随它的计划下一期生效。 -->
          <!-- 🔴 `v-if` 必须带上 `tplStructOpen`：`.rpt-tplstruct` 自带一条分隔线与
               上边距，收起时若还渲染，卡片下面会平白多出一条线和一段空白。 -->
          <div v-if="cur.editable && tplStructOpen" class="rpt-tplstruct">
            <template v-if="tplStructOpen">
              <div class="rpt-struct">
                <div v-for="(sec, si) in tplStruct" :key="'ts' + si" class="rpt-struct-sec">
                  <div class="rpt-struct-head">
                    <span class="tk-dim">第 {{ si + 1 }} 章</span>
                    <input v-model="sec.heading" class="rpt-in" maxlength="40"
                           :aria-label="'模板第 ' + (si + 1) + ' 章标题'" />
                    <label class="rpt-struct-check">
                      <input type="checkbox" v-model="sec.narrative" /> 让模型写一段
                    </label>
                    <!-- 🆕 2026-11-04：示意图只能在「写一段」的章里画 —— 没勾那一项
                         就没有正文可挂，勾了也静默不生效 ⇒ 这里跟着隐藏。 -->
                    <label v-if="sec.narrative" class="rpt-struct-check">
                      <input type="checkbox" v-model="sec.diagram" /> 可画一张示意图
                    </label>
                    <button class="tk-btn rpt-x" :disabled="tplStruct.length <= 1"
                            @click="removeTplSection(si)">删掉这章</button>
                  </div>
                  <div v-if="sec.narrative" class="rpt-struct-hint">
                    <label :for="'rpt-th' + si">写作要求</label>
                    <input :id="'rpt-th' + si" v-model="sec.narrative_hint" class="rpt-in"
                           maxlength="200"
                           :aria-label="'模板第 ' + (si + 1) + ' 章的写作要求'"
                           placeholder="可留空 —— 例：先给结论，再列两条原因，最后一句提示风险" />
                    <span class="rpt-hint">{{ String(sec.narrative_hint || '').length }}/200</span>
                  </div>
                  <div v-for="(sl, li) in sec.slots" :key="'ts' + si + '-' + li"
                       class="rpt-struct-slot">
                    <input v-model="sl.label" class="rpt-in" maxlength="40"
                           :aria-label="'模板第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 名称'" />
                    <select class="rpt-kindsel" :value="tplSlotKind(sl)"
                            @change="setTplSlotKind(sl, $event.target.value)"
                            :aria-label="'模板第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 图型'">
                      <option value="__inherit">跟随模板（{{ inheritKindHint(sl.label) }}）</option>
                      <option value="auto">自动（按数据形状）</option>
                      <option v-for="o in SLOT_KIND_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
                    </select>
                    <!-- 🆕 2026-11-05：地图包与图型**同一处选**。⛔ 不让人猜城市代码。 -->
                    <select v-if="tplSlotKind(sl) === 'map' && mapOptions.length"
                            class="rpt-mapsel" :value="tplSlotMap(sl)"
                            @change="setTplSlotMap(sl, $event.target.value)"
                            :aria-label="'模板第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 地图包'">
                      <option v-if="!tplSlotMap(sl)" value="">请选择地图包</option>
                      <option v-for="m in mapOptions" :key="m.key" :value="m.key">{{ m.city }}（{{ m.key }}）</option>
                    </select>
                    <span v-else-if="tplSlotKind(sl) === 'map'" class="rpt-kindhint">
                      {{ mapStateHint || '正在读取地图包…' }}
                    </span>
                    <select class="rpt-outsel" :value="tplSlotOutput(sl)"
                            @change="setTplSlotOutput(sl, $event.target.value)"
                            :aria-label="'模板第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 输出形式'">
                      <option value="__inherit">跟随模板（{{ inheritOutputHint(sl.label) }}）</option>
                      <option v-for="o in SLOT_OUTPUT_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
                    </select>
                    <button class="tk-btn rpt-x" @click="removeTplSlot(sec, li)">删掉</button>
                    <!-- 🆕 2026-11-05：选图型时就说清**要什么字段**（⛔ 等试跑失败才说）。 -->
                    <p v-if="slotKindHint(tplSlotKind(sl))" class="rpt-kindhint">{{ slotKindHint(tplSlotKind(sl)) }}</p>
                  </div>
                  <button class="tk-btn" @click="addTplSlot(sec)">+ 加一个槽位</button>
                </div>
              </div>
              <div class="rpt-actions" style="margin:0 0 8px;">
                <button class="tk-btn" :disabled="tplStruct.length >= 20" @click="addTplSection">
                  + 加一章
                </button>
                <button class="tk-btn" :disabled="tplBusy || !!tplStructErr"
                        @click="saveTplStruct">保存结构</button>
              </div>
              <!-- 🔴 不合法当场说：服务端会 400，但等到点保存才知道等于白填一遍。 -->
              <p v-if="tplStructErr" class="rpt-hint warn">结构还有问题：{{ tplStructErr }}</p>
            </template>
          </div>
          <div v-if="tplMsg" class="ext-sk-note">{{ tplMsg }}</div>
        </div>

        <!-- 🔴 非管理员**也能填绑定**（按自己的权限试跑）。这条横幅说的只是"存不了计划"，
             ⛔ 不是"你没资格用这一屏"。 -->
        <div v-if="!canPlan" class="chat-banner warn rpt-banner">
          <span v-html="Icons.lock" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
          <div>定期计划的<b>新建 / 修改 / 删除</b>需要<b>空间管理员</b>。
            你仍然可以填好绑定后点「先试一次」立刻生成一份（按你自己的权限取数）；
            「另存一份可改的副本」存下来的是<b>个人模板</b>，只有你自己看得到、用得上。</div>
        </div>

        <!-- 🆕 四组折叠（2026-10-31 顺序：① 绑定 → ② 结构 → ③ 文风 → ④ 运行设置）：
             默认只展开 ① —— ② 是"要改结构才点"，③ 是措辞、④ 是管理员偶尔改的。
             ⛔ 折叠≠隐藏信息：每组标题行都带一句摘要（几项已绑 / 什么周期），
             不展开也知道现在是什么状态（见 `docs/reports-ui-redesign.md` §3）。 -->
        <!-- 🆕 批 B：右辅栏（只读摘要）。⚠️ ② 结构编辑与 ③ 文风**仍然在表单里可编辑** ——
             辅栏只是"一眼看全现在是什么状态"，⛔ 不在两处都能改（两个真值迟早漂）。
             窄屏（≤1280）自动落到表单**下面**（不是藏掉：信息本身仍然有用）。 -->
        <!-- 🔴 2026-10-31（用户提出，第二次）：「哪怕卡片展开，也不能和底部按钮紧挨着，
             必须要有空白，让人视觉上看出这是不同的操作区域」。
             上一版只给了"流里的 20px"，可操作条是 `sticky` **盖在**滚动内容上 ——
             滚动过程中卡片仍然从它底下穿过，视觉上就是紧挨着。⇒ 改成**两个真区域**：
             这里这一层才是滚动容器（`.rpt-editor-scroll`），操作条留在它**外面**，
             于是任何滚动位置下两者之间都恒有一段空白（滚动区的内边距 12 + 操作条的上边距 16）。 -->
        <div class="rpt-editor-scroll">
        <div class="rpt-editor-cols">
        <div class="rpt-editor-main">
        <div class="rpt-groups">
          <!-- ① 绑定指标槽位 —— 🔴 **所有人都能填**（不是只有管理员）。
               🆕 2026-10-31（用户：「『绑定指标槽位』和『编辑模版』的 svg 换一下，现在不好看」，
               随即订正：「不是让你对调，是让你替换成不一样的」）：
               ① 与「模板结构」换成**两枚新字形**（① `crosshair` 准星 = 把指标对准槽位 / 结构 `list`
               章节清单），⛔ **不是**把两颗原有字形互相交换（`nodes` 在侧栏是「外部工具」、
               `database` 是库表，换过来两个意思都会串）。四组图标各走一档身份色（`gi-*`）。
               试跑是按「你自己」的权限取数，非管理员也有这份权力；把输入框藏起来
               等于让他只能跑一份**全槽位缺数据**的报告（原先就是这个毛病）。 -->
          <section data-g="binds" class="rpt-group" :class="{ flash: flashKey === 'binds' }">
            <button type="button" class="rpt-ghead" :aria-expanded="openGroups.binds"
                    @click="toggleGroup('binds')">
              <span class="rpt-gicon gi-binds" :class="bindsState" aria-hidden="true" v-html="Icons.crosshair"></span>
              <span class="rpt-gtitle">绑定指标槽位</span>
              <span class="rpt-gsum" :class="bindsState">{{ boundCount }}/{{ slotRows.length }} 已绑定</span>
              <span class="rpt-gchev" aria-hidden="true">▾</span>
            </button>
            <div v-show="openGroups.binds" class="rpt-gbody">
              <!-- 🆕 2026-11-01（用户：「这是啥意思」）：原来这段说明尾句和下面那句
                   「「写 0」不提供 —— …」说的是同一件事，且段选本身已经把两档摆在屏幕上
                   ⇒ 压成一句：说明句里带上「不会当成 0」，被禁用的那一档的原因只留
                   `title`（悬停时给，不占版面）。⛔ 别再往这一行后面加解释性长句。 -->
              <!-- 🆕 2026-10-30（第五轮）：空槽位在报告里写什么，是**策略**不是说明
                   （用户原话：「别埋在说明文字里，做成单选 segmented」）。
                   🆕 2026-11-01（用户：「上面一句话已经描述了，这是不是可以删掉了」）：
                   那组单选框已删 —— 它只有一档真能选、另一档是永久禁用的，摆在屏上
                   不是控件而是又一块状态牌，而说明句已经交代了后果。
                   唯一剩下的那个口径仍然成立：槽位空 ⇒ 标「缺数据」，**绝不写成 0**
                   （`report/builder.py` 的 `GAP_PREFIX`）。⛔ 别再加回任何"写 0"的档。 -->
              <p class="rpt-gdesc">槽位决定这份报告在本空间里取哪些数。没绑上的槽位会标「缺数据」，不会当成 0。</p>
              <!-- 🆕 2026-11-05：三颗动作按钮的闸门提示（只提示、不阻断，见 `bindGuard`）。
                   ⛔ 别做成常驻红：空槽位是**合法结果**，常驻红会把「选择」说成「故障」。 -->
              <p v-if="gapNotice" class="rpt-hint rpt-bind-miss" role="status">{{ gapNotice }}</p>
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
                <div v-for="r in slotRows" :key="r.key" class="rpt-bind"
                     :class="{ filled: _bindingNames(r.key).length,
                               need: gapWarn.includes(r.key) && !_bindingNames(r.key).length }">
                  <!-- 🆕 2026-10-30（第五轮）：一行 = 清单项，⛔ 不是「标签 + 输入框」那种表单行。
                       先扫**状态点**（认得出 / 半认 / 认不出），再读槽位名，右边是这一行唯一的主动作。
                       ⛔ 别退回 `<label for>` 那一版：那会把"选指标"说成"填字段"。 -->
                  <div class="rpt-bind-head">
                    <span class="rpt-bind-dot" :class="bindingState(r.key)" aria-hidden="true"></span>
                    <span class="rpt-bind-title">{{ r.heading }} · {{ r.label }}</span>
                    <!-- 🆕 2026-10-31：「必选 / 可选」跟名字走。🔴 服务端没给 `required`
                         的槽位**不渲染**（⛔ 别默认成"可选"：不知道 ≠ 不是必选）。 -->
                    <span v-if="typeof r.required === 'boolean'" class="rpt-bind-req"
                          :class="{ opt: !r.required }">{{ r.required ? '必选' : '可选' }}</span>
                    <span v-if="bindingText(r.key)" class="rpt-bind-tag"
                          :class="bindingState(r.key)">{{ bindingText(r.key) }}</span>
                    <!-- 🆕 批 3b：**计划级**输出形式。🔴 放在 ① 每一行里、不锁结构：
                         出厂模板的「模板结构」是只读的，没有这一行就永远配不出
                         「只出图」；而它只进覆盖的 `slot_outputs`，⛔ 不固化结构。 -->
                    <label class="rpt-bind-out" :for="'rb-out-' + r.key">
                      <span class="rpt-bind-outk">输出</span>
                      <select :id="'rb-out-' + r.key" class="rpt-outsel"
                              :value="planSlotOutput(r.key)"
                              @change="setPlanSlotOutput(r.key, $event.target.value)"
                              :aria-label="r.heading + ' · ' + r.label + ' 输出形式'">
                        <option value="__inherit">跟随模板（{{ inheritOutputHint(r.label) }}）</option>
                        <option v-for="o in SLOT_OUTPUT_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
                      </select>
                    </label>
                    <!-- 🆕 2026-11-04：**计划级**图型。🔴 与「输出」同样只进覆盖的
                         `slot_charts`、**不带 `sections`** ⇒ 不固化结构。
                         没有它，换图型只能「改成自定义结构」⇒ 计划从此不跟出厂模板。 -->
                    <label class="rpt-bind-out" :for="'rb-kind-' + r.key">
                      <span class="rpt-bind-outk">图型</span>
                      <select :id="'rb-kind-' + r.key" class="rpt-kindsel"
                              :value="planSlotKindOf(r.key)"
                              @change="setPlanSlotKindOf(r.key, $event.target.value)"
                              :aria-label="r.heading + ' · ' + r.label + ' 图型'">
                        <option value="__inherit">跟随模板（{{ inheritKindHintRow(r) }}）</option>
                        <option value="auto">自动（按数据形状）</option>
                        <option v-for="o in SLOT_KIND_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
                      </select>
                    </label>
                    <!-- 🆕 2026-11-05：地图包（计划级图型是对象 `{type,map}`）。
                         ⚠️ 必须**在 label 外**：label 的 `for` 已指向图型下拉，
                         再塞一个控件进去，点地图包会先被标签转发到图型上。 -->
                    <label v-if="planSlotKindOf(r.key) === 'map' && mapOptions.length"
                           class="rpt-bind-out" :for="'rb-map-' + r.key">
                      <span class="rpt-bind-outk">地图包</span>
                      <select :id="'rb-map-' + r.key" class="rpt-mapsel"
                              :value="planSlotMapOf(r.key)"
                              @change="setPlanSlotMapOf(r.key, $event.target.value)"
                              :aria-label="r.heading + ' · ' + r.label + ' 地图包'">
                        <option v-if="!planSlotMapOf(r.key)" value="">请选择地图包</option>
                        <option v-for="m in mapOptions" :key="m.key" :value="m.key">{{ m.city }}（{{ m.key }}）</option>
                      </select>
                    </label>
                    <span v-else-if="planSlotKindOf(r.key) === 'map'" class="rpt-kindhint">
                      {{ mapStateHint || '正在读取地图包…' }}
                    </span>
                    <button type="button" class="rpt-link rpt-bind-pick"
                            @click="focusDraft(r.key)">选择指标</button>
                  </div>
                  <!-- 🆕 2026-11-05：图型的数据前提（选中具体档时才出现；跟随 / 自动另有说明）。 -->
                  <p v-if="slotKindHint(planSlotKindOf(r.key))" class="rpt-kindhint">{{ slotKindHint(planSlotKindOf(r.key)) }}</p>
                  <div class="rpt-bind-box">
                    <!-- 只在**字典读到了**（`dictState === 'ok'`）且查无此名时才标红：
                         字典没读到时是「未核对」，⛔ 不是「字典里没有」（拿没做的检查当结论）。 -->
                    <!-- 🆕 批 A：药丸带上「版本 / 责任人」小字（字典列表本来就下发这两个字段）。
                         🔴 查不到 / 字典没读到 ⇒ 一个字都不加，⛔ 不写「—」冒充"没有版本"。 -->
                    <span v-for="(n, i) in _bindingNames(r.key)" :key="n + '#' + i" class="rpt-chip"
                          :class="{ bad: dictState === 'ok' && !metricLookup(n) }">
                      <span class="rpt-chip-name">{{ n }}</span><span v-if="metricMeta(n)" class="rpt-chip-meta">{{ metricMeta(n) }}</span><button type="button" class="rpt-chip-x" :title="'移除 ' + n"
                              @click="dropBinding(r.key, i)">×</button>
                    </span>
                    <!-- 🔴 有了药丸就**不再显示提示语**（用户 2026-10-28：「选中一个之后就不要
                         还显示提示文字吧」）—— 那片字挨着药丸，看着像"已经填进去的内容"。
                         ⚠️ 但草稿框**仍要占满剩下的那一行**（`flex:1`，⛔ 别按"有药丸就收窄"）：
                         原生 `<datalist>` 那个向下的小箭头画在**输入框的右端**，框一收窄，
                         箭头就跑到整格的中间去了（用户当天第二句就是这么发现的）。 -->
                    <!-- 🆕 批 B2：卡式候选面板（Teleport 到 body + 视口定位）。
                         🔴 不再用原生 `datalist`：弹层交给浏览器 ⇒ 样式/深色不受控、也带不出
                         「版本 · 责任人 · 口径」。面板挂在 body 上 ⇒ 不会被滚动容器裁掉。 -->
                    <!-- 🔴 输入框必须**单独**有 `@click`：按 Esc / 选完 / 点面板外关掉之后，
                         焦点仍留在输入框里 ⇒ `@focus` 不会重放，用户再点一下毫无反应
                         （用户 2026-10-31：「不顺手的地方也需要修」）。 -->
                    <input :id="'rb-' + r.key" v-model="drafts[r.key]" class="rpt-in rpt-bind-draft"
                           role="combobox" aria-autocomplete="list"
                           :aria-expanded="pickKey === r.key"
                           :placeholder="_bindingNames(r.key).length
                             ? '再加一个'
                             : '未绑定 —— 点击选择指标'"
                           @focus="openPicker(r.key, $event.target)"
                           @click="openPicker(r.key, $event.target)"
                           @input="openPicker(r.key, $event.target)"
                           @keydown="onBindKey($event, r.key)"
                           @change="commitDraft(r.key)"
                           @blur="onBindBlur(r.key)" />
                  </div>
                  <!-- 🆕 批 3b：没有分组维度时**当场说**为什么出不了图，⛔ 别等生成后
                       在报告正文里看到「没有可作横轴的分类列」。两个指标以上会走
                       指标对比图（`builder._parts_chart_dataset`），所以只在 1 个时提示。
                       🆕 2026-11-05：输出是「只出表」⇒ 这条提示不出现（用户没要图）；
                       文案也不再劝"再绑一个指标做对比图"。 -->
                  <!-- 🔴 画不出图是**问题**，不是提示 ⇒ 用警示色（用户 2026-11-05：
                       「这两段提示文字是不是可以用红色显示」）。 -->
                  <p v-if="chartHint(r.key)" class="rpt-hint rpt-hint-bad">{{ chartHint(r.key) }}</p>
                  <!-- 🆕 2026-11-05：**按这条指标真实返回的列**补图（不动业务 SQL）。
                       🔴 只有用户点了按钮才真跑一次 SQL —— 不点不花钱。 -->
                  <div v-if="colPickEligible(r.key)" class="rpt-colpick">
                    <button v-if="!sampleOf(r.key)" type="button" class="rpt-colpick-btn"
                            @click="fetchSlotSample(r.key)">
                      取一次数据，看看能按哪一列画
                    </button>
                    <span v-else-if="sampleOf(r.key).state === 'loading'" class="rpt-colpick-note">
                      正在取数…
                    </span>
                    <template v-else-if="sampleOf(r.key).state === 'error'">
                      <span class="rpt-colpick-note rpt-colpick-bad">
                        取不到数：{{ sampleOf(r.key).error }}
                      </span>
                      <!-- 🔴 失败必须留一条**再试**的路：错误态里那颗按钮被 `v-if` 挡掉了，
                           不补这颗就只剩一句红字，用户得刷新整页才能重来。 -->
                      <button type="button" class="rpt-colpick-btn"
                              @click="fetchSlotSample(r.key)">再试一次</button>
                    </template>
                    <template v-else>
                      <label class="rpt-dimpick-one" :for="'rb-cx-' + r.key">
                        <span class="rpt-dimpick-k">分类列</span>
                        <select :id="'rb-cx-' + r.key" class="rpt-dimsel"
                                :value="slotColPickOf(r.key, 'x')"
                                @change="setSlotColPick(r.key, 'x', $event.target.value)"
                                :aria-label="r.heading + ' · ' + r.label + ' 分类列'">
                          <option value="">不选</option>
                          <option v-for="c in sampleColsOf(r.key)" :key="c.name" :value="c.name">
                            {{ c.name }}{{ c.numeric ? '（数值）' : '' }}
                          </option>
                        </select>
                      </label>
                      <label class="rpt-dimpick-one" :for="'rb-cy-' + r.key">
                        <span class="rpt-dimpick-k">数值列</span>
                        <select :id="'rb-cy-' + r.key" class="rpt-dimsel"
                                :value="slotColPickOf(r.key, 'y')"
                                @change="setSlotColPick(r.key, 'y', $event.target.value)"
                                :aria-label="r.heading + ' · ' + r.label + ' 数值列'">
                          <option value="">不选</option>
                          <option v-for="c in sampleColsOf(r.key)" :key="c.name" :value="c.name">
                            {{ c.name }}{{ c.numeric ? '' : '（分类）' }}
                          </option>
                        </select>
                      </label>
                      <span v-if="sampleOf(r.key).note" class="rpt-colpick-note">
                        {{ sampleOf(r.key).note }}
                      </span>
                      <span class="rpt-colpick-note">取到 {{ sampleOf(r.key).rows.length }} 行 · 只读这一次，生成报告时按计划重新取数</span>
                    </template>
                  </div>
                  <!-- 🆕 2026-11-05：把缺的那一列**当场选好**（用户：「这个 sql 没有选择
                       着色的列…前端是不是应该让其选择好呢」）。
                       🔴 选项只取指标自己声明的可分组列（`group_columns`）：维度会进
                       GROUP BY，⛔ 不能让人随便挑一列 —— 那就成了"按身份证号分组"。
                       🔴 选完立刻走 `/reports/bindings/check` 复验（`setPlanDimOf`）。 -->
                  <div v-if="dimPickEligible(r.key)" class="rpt-dimpick">
                    <label v-for="i in dimSlots(r.key)" :key="'d' + i"
                           class="rpt-dimpick-one" :for="'rb-dim-' + r.key + '-' + i">
                      <span class="rpt-dimpick-k">分组列{{ dimSlots(r.key) > 1 ? ' ' + i : '' }}</span>
                      <select :id="'rb-dim-' + r.key + '-' + i" class="rpt-dimsel"
                              :value="planDimOf(r.key, i - 1)"
                              @change="setPlanDimOf(r.key, i - 1, $event.target.value)"
                              :aria-label="r.heading + ' · ' + r.label + ' 分组列'">
                        <option value="">不分组（只出一个总数）</option>
                        <option v-for="c in dimOptionsOf(r.key)" :key="c" :value="c">{{ c }}</option>
                      </select>
                    </label>
                  </div>
                  <!-- 🆕 批 A：口径摊在行下（字典 `definition`）。🔴 一个都查不到 ⇒ 整行不出，
                       ⛔ 不写「口径：—」（"没填口径"和"口径是空的"不是一回事）。 -->
                  <p v-if="_bindingDefs(r.key).length" class="rpt-bind-def">
                    口径：{{ _bindingDefs(r.key).join('；') }}
                  </p>
                  <!-- 🆕 2026-11-01：已绑上的指标**跑不通这个槽位**时当场说清。
                       原因就是取数时会报的那句（服务端同一份判定），⛔ 别在这里改写。 -->
                  <p v-if="slotIssue(r.key)" class="rpt-hint warn rpt-bind-warn">
                    这格取不到数：{{ slotIssue(r.key) }}
                  </p>
                </div>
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

          <!-- 🆕 B2 模板结构（可选）—— 只有**能存计划**的人才改：
               结构存在计划行上，⛔ 不改平台模板、⛔ 不影响别的计划。
               放在①之后：先填数、后改骨架，改骨架是少数情况。 -->
          <section v-if="canPlan" data-g="struct" class="rpt-group" :class="{ flash: flashKey === 'struct' }">
            <button type="button" class="rpt-ghead" :aria-expanded="openGroups.struct"
                    @click="toggleGroup('struct')">
              <span class="rpt-gicon gi-struct" :class="structState" aria-hidden="true" v-html="Icons.list"></span>
              <span class="rpt-gtitle">模板结构</span>
              <span class="rpt-gsum" :class="structState">{{ struct ? '已改 ' + struct.length + ' 章' : (cur.editable ? '模板自带结构' : '出厂结构（只读）') }}</span>
              <span class="rpt-gchev" aria-hidden="true">▾</span>
            </button>
            <div v-show="openGroups.struct" class="rpt-gbody">
              <!-- 🆕 2026-10-31（按原型 `docs/报告模块配置页优化原型/config.jsx` 的 `secdesc`）：
                   这句话原来是折在 `<details>说明</details>` 里的 —— 只有一句、还要点开才看得到，
                   等于没有。原型把每组的一句话说明**直接铺在组头下面**。 -->
              <!-- 🆕 2026-11-01（用户：「这个默认的模板，里面的模板结构应该不允许修改吧；
                   只有说自己复制一份出来，才能看到模板结构，是不是更加合理呢」）：
                   出厂模板这一组**只读** —— 章节由平台维护，改章节的唯一出口是
                   「另存一份可改的副本」（存下来的是**可编辑的**模板）。
                   🔴 别把计划级的那颗改结构键放回这一支（`editStructure`）：它会把出厂
                   结构固化到计划上（`spec_override`），屏上看起来却像"在改平台模板"。 -->
              <p class="rpt-gdesc">
                <template v-if="cur.editable">改章节名、增删章节与槽位；不动平台模板，也不影响别的计划。<b>槽位名改了以后，原来的绑定会跟着搬到新名字下。</b></template>
                <template v-else>出厂模板的章节由平台维护，这里只读。要改章节，先另存一份可改的副本 —— 改的是副本，不影响这份模板和其他计划。</template>
              </p>
              <template v-if="!cur.editable">
                <ol class="rpt-outline">
                  <li v-for="(s, i) in activeSections" :key="'sv' + i" class="rpt-oitem">
                    <span class="rpt-ono">{{ String(i + 1).padStart(2, '0') }}</span>
                    <div class="rpt-obody">
                      <div class="rpt-otitle">{{ s.heading }}</div>
                      <div class="rpt-ochips">
                        <span v-for="label in s.slots" :key="label" class="rpt-oslot"
                              :title="label"><span class="d" aria-hidden="true"></span>{{ label }}</span>
                        <span v-if="!s.slots.length" class="rpt-oslot none">无需指标 · 文字章节</span>
                      </div>
                      <!-- 🆕 2026-10-31（用户：「相关的提示词需要显示出来啊，只读没问题，但是可以学习看看」）：
                           只读也要把**每章的写作要求**摆出来 —— 它就是喂给模型写这一章的提示词片段
                           （`narrative_hint`，随结构走）。⛔ 别改成输入框：这一支刻意零输入控件。 -->
                      <div v-if="s.narrative" class="rpt-ohint">
                        <span class="rpt-ohint-k">写作要求</span>
                        <span class="rpt-ohint-v" :class="{ none: !s.narrative_hint }">{{ s.narrative_hint || '（没写 —— 模型只按文风与本报告的数据自己组织）' }}</span>
                      </div>
                      <div v-else class="rpt-ohint plain">
                        <span class="rpt-ohint-k">不写叙述</span>
                        <span class="rpt-ohint-v none">这章只出指标，没有模型写的文字</span>
                      </div>
                    </div>
                  </li>
                </ol>
                <div class="rpt-actions" style="margin:10px 0 0;">
                  <button type="button" class="tk-btn" :disabled="tplBusy" @click="openSaveAs()">
                    另存一份可改的副本
                  </button>
                  <span class="rpt-hint">另存后要新建计划才会用上副本；跟随这份出厂模板的计划不会自动换过去。</span>
                </div>
              </template>

              <template v-else>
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
                      <!-- 🆕 2026-11-04：计划自己的结构 ⇒ `diagram` 写在章节对象上
                           （走 `sections`，不发顶层 `diagram_sections`）。 -->
                      <label v-if="sec.narrative" class="rpt-struct-check">
                        <input type="checkbox" v-model="sec.diagram" /> 可画一张示意图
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
                      <select class="rpt-kindsel" :value="planSlotKind(sec.slots[li])"
                              @change="setPlanSlotKind(sec.slots[li], $event.target.value)"
                              :aria-label="'第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 图型'">
                        <option value="__inherit">跟随模板（{{ inheritKindHint(sec.slots[li]) }}）</option>
                        <option value="auto">自动（按数据形状）</option>
                        <option v-for="o in SLOT_KIND_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
                      </select>
                      <!-- 🆕 2026-11-05：地图包与图型同一处选。 -->
                      <select v-if="planSlotKind(sec.slots[li]) === 'map' && mapOptions.length"
                              class="rpt-mapsel" :value="planSlotMap(sec.slots[li])"
                              @change="setPlanSlotMap(sec.slots[li], $event.target.value)"
                              :aria-label="'第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 地图包'">
                        <option v-if="!planSlotMap(sec.slots[li])" value="">请选择地图包</option>
                        <option v-for="m in mapOptions" :key="m.key" :value="m.key">{{ m.city }}（{{ m.key }}）</option>
                      </select>
                      <span v-else-if="planSlotKind(sec.slots[li]) === 'map'" class="rpt-kindhint">
                        {{ mapStateHint || '正在读取地图包…' }}
                      </span>
                      <select class="rpt-outsel" :value="planSlotOutput(sec.heading + '.' + sec.slots[li])"
                              @change="setPlanSlotOutput(sec.heading + '.' + sec.slots[li], $event.target.value)"
                              :aria-label="'第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 输出形式'">
                        <option value="__inherit">跟随模板（{{ inheritOutputHint(sec.slots[li]) }}）</option>
                        <option v-for="o in SLOT_OUTPUT_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
                      </select>
                      <button class="tk-btn rpt-x" @click="removeSlot(sec, li)">删掉</button>
                      <!-- 🆕 2026-11-05：同上 —— 选图型的地方就要说清字段前提。 -->
                      <p v-if="slotKindHint(planSlotKind(sec.slots[li]))" class="rpt-kindhint">{{ slotKindHint(planSlotKind(sec.slots[li])) }}</p>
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
              </template>

              <!-- 🆕 2026-11-04：**跟随模板**时也能开示意图（出厂模板只读）。
                   🔴 这一块必须在「只读出厂结构」与「可编辑结构」**两支之外** ——
                   第一版误放进可编辑那支，结果只有自建模板能看到勾选，出厂模板屏上
                   一个勾都没有（用户：「默认模版里面都没有吗」）。
                   🔴 放在 `v-if` 与 `v-else` 之间也不行：Vue 会判 `v-else` 没有相邻的 `v-if`。
                   🔴 不进 `sections` ⇒ 计划不固化结构：模板以后改章节仍然跟着变。
                   没勾「让模型写一段」的章节没有正文可挂，勾了也不生效 ⇒ 置灰。 -->
              <div v-if="!struct && activeSections.length" class="rpt-diagpick">
                <div class="rpt-hint">
                  示意图：勾选的章节允许模型在叙述里画一张结构图 / 流程图 / 思维导图。
                  只画结构与流程，不画数字；没有值得画的结构时它不会硬画。
                </div>
                <div class="rpt-diagpick-list">
                  <label v-for="s in activeSections" :key="'dg-' + s.heading" class="rpt-struct-check">
                    <input type="checkbox" :checked="planDiagrams.includes(s.heading)"
                           :disabled="!s.narrative"
                           @change="togglePlanDiagram(s.heading, $event.target.checked)" />
                    {{ s.heading }}<span v-if="!s.narrative" class="tk-dim">（不写叙述）</span>
                  </label>
                </div>
              </div>
            </div>
          </section>

          <!-- ③ 叙述文风 —— 🔴 2026-10-31（用户：「这个口味就是文风」）：
               原来的「文风提示词」整层下线 ⇒ 这一段只剩 文风三档 + 撰写方式 + 平台红线。
               🆕 2026-10-31 第二轮（用户：「叙述口味不好听，叙述文风好点」「下方口味改为文风、
               『两遍式叙述』不好听」「现在这个无法选择有问题」）⇒ 组名与标签都叫「文风」，
               下拉改名「撰写方式」并**不再禁用**（出厂模板也能拨，固化的是计划自己的快照）。
               它只决定**每章那一段叙述怎么写**（一次模型调用），⛔ 不改取数、不改图表。
               放在结构之后、运行设置之前：大多数人不用改它，但"看不到提示词"曾经是用户的原话问题。 -->
          <section class="rpt-group">
            <button type="button" class="rpt-ghead" :aria-expanded="openGroups.prompt"
                    @click="toggleGroup('prompt')">
              <span class="rpt-gicon gi-prompt" :class="promptState" aria-hidden="true" v-html="Icons.report"></span>
              <span class="rpt-gtitle">叙述文风</span>
              <span class="rpt-gsum" :class="promptState">{{ toneLabel }}</span>
              <span class="rpt-gchev" aria-hidden="true">▾</span>
            </button>
            <div v-show="openGroups.prompt" class="rpt-gbody">
              <p class="rpt-gdesc">三档文风，只决定措辞的粗细，不改数字与结论；
                平台红线每次自动附加在最后（见下方只读块）。</p>
              <!-- 🆕 批 C③：三档粗调，也是**唯一**那层用户措辞。 -->
              <div class="rpt-form">
                <label id="rpt-tone-label">文风</label>
                <div class="rpt-tones" role="radiogroup" aria-labelledby="rpt-tone-label">
                  <button v-for="t in TONE_TIERS" :key="t.key" type="button"
                          class="rpt-tone" :class="{ on: (form.tone || '') === t.key }"
                          role="radio" :aria-checked="(form.tone || '') === t.key"
                          @click="form.tone = t.key">
                    <b>{{ t.label }}</b><span>{{ t.desc }}</span>
                  </button>
                </div>
                <span></span>
                <span class="rpt-hint">只改措辞的粗细，不改数字与结论。</span>
              </div>

              <!-- 🆕 批 B（PRD §5.4）：「撰写方式」开关。三态 —— 留空 = **跟随模板**。
                   🔴 拨它会把结构**固化**成这份计划自己的：服务端的覆盖格式里「只钉开关」
                   不存在（`apply_override` 要求带 `sections`）⇒ 拨一下就不再跟随模板章节。
                   这件事必须**当场**说出来，⛔ 让人以为只是换了个写法。
                   🆕 2026-10-31 第二轮（用户：「现在这个无法选择有问题」）：出厂模板上**也允许拨**
                   —— 固化的是**这份计划自己的快照**，⛔ 不动平台模板；下面那行当场说明后果。 -->
              <div class="rpt-form">
                <label for="rpt-2pass">撰写方式</label>
                <select id="rpt-2pass" v-model="form.two_pass" class="rpt-in"
                        @change="onTwoPass">
                  <option value="">跟随模板（现在是{{ templateTwoPass ? '逐章写' : '整篇一次' }}）</option>
                  <option value="1">逐章写，再写总述</option>
                  <option value="0">整篇一次写完</option>
                </select>
                <span></span>
                <span class="rpt-hint">
                  逐章写 = 每章各调一次模型（更贴数据、更贵）；整篇一次 = 一次写全篇。
                  <b v-if="struct && form.two_pass !== ''">拨过它 ⇒ 这份计划的结构固化成自己的，模板以后改章节不再跟随它。</b>
                </span>
              </div>

              <!-- 红线是**平台写的**，只读。不摆出来的话，用户改完没生效只会以为平台坏了。
                   🔴 读不到就**如实说**（⛔ 别拿前端写死的一份顶上），并且说明不影响生成。 -->
              <p v-if="promptsErr" class="rpt-hint warn">
                平台红线没读到（{{ promptsErr }}）—— 不影响生成：红线在服务端每次都会附加。
                <button class="tk-btn" style="margin-left:6px;" @click="loadReportNarrative">重试</button>
              </p>
              <details v-else-if="promptsRedline" class="rpt-note">
                <summary>平台红线（只读，每次都会自动附加）</summary>
                <pre class="rpt-redline">{{ promptsRedline }}</pre>
              </details>
            </div>
          </section>
          <!-- ④ 周期与收件人（2026-10-31 用户：「运行设置放在这四块的最下方比较好」）——
               只有管理员填：计划会在后台以**创建者身份**长期反复取数。 -->
          <section v-if="canPlan" data-g="sched" class="rpt-group" :class="{ flash: flashKey === 'sched' }">
            <button type="button" class="rpt-ghead" :aria-expanded="openGroups.sched"
                    @click="toggleGroup('sched')">
              <span class="rpt-gicon gi-sched" :class="schedState" aria-hidden="true" v-html="Icons.history"></span>
              <span class="rpt-gtitle">运行设置</span>
              <span class="rpt-gsum" :class="schedState">{{ schedFreqText }} · {{ recipientCount }} 位收件人</span>
              <span class="rpt-gchev" aria-hidden="true">▾</span>
            </button>
            <div v-show="openGroups.sched" class="rpt-gbody">
              <p class="rpt-gdesc">周期决定它什么时候自动出；收件人收到一张会话卡片，产物同时归档到「文件」屏。</p>
              <!-- 🆕 第十轮（2026-10-31，用户按原型 `docs/报告模块配置页优化原型/config.jsx` 点单）：
                   从「四行汇总卡」改成**一张名称行 + 三张平铺小卡**（周期 / 收件人 / 呈现与提醒）。
                   原型里「周期与收件人」本来就是一段连续的内容；四行折叠在这块是反的 ——
                   整组只有 6 个字段、每项一眼能看完，折起来等于"点两下才看到同一个数"。
                   🔴 真值仍然只有一份：周期与时刻都写 `form.cron` 那个 5 段串，芯片与下拉
                   只是它的两种**视图**（点芯片 = 改写 cron，⛔ 别另存一份 period/time 当真值，
                   那会让"保存时到底发了什么"多出一个来源）。
                   ⚠️ 控件 id（`rpt-name/cron/rcpt/visual/cover/notify`）原样保留：
                   校验、右栏定位、结构断言认的都是它们，换 id = 静默断线。 -->
              <div class="rpt-form rpt-sname">
                <label for="rpt-name">计划名称</label>
                <input id="rpt-name" v-model="form.name" class="rpt-in"
                       placeholder="这份计划在列表里叫什么；留空 = 用模板名" />
              </div>

              <!-- ① 周期：芯片 + 时刻 + 下次运行（原型 `.period-row` / `.nextrun`） -->
              <div class="rpt-scard" :class="{ flash: jumpRow === 'cron' }">
                <div class="rpt-sechead">
                  <span class="rpt-secicon" aria-hidden="true" v-html="Icons.history"></span>
                  <span class="rpt-sectitle">周期</span>
                  <span class="rpt-secmeta">{{ schedFreqText }}</span>
                </div>
                <div class="rpt-period-row">
                  <button v-for="p in SCHED_PERIODS" :key="p.key" type="button"
                          class="rpt-pchip" :class="{ on: schedPeriod === p.key }"
                          :aria-pressed="schedPeriod === p.key" @click="pickPeriod(p.key)">{{ p.label }}</button>
                  <!-- 🔴 自定义周期时时刻不由这个下拉决定（cron 是手写的）⇒ 必须禁用，
                       ⛔ 留着可点会让人以为改它能生效。 -->
                  <select class="rpt-timepick" :value="schedTime" :disabled="schedPeriod === 'custom'"
                          aria-label="运行时刻" @change="pickTime($event.target.value)">
                    <option v-if="!schedTime" value="">时刻写在 cron 里</option>
                    <option v-for="t in schedTimeOptions" :key="t" :value="t">{{ t }}</option>
                  </select>
                </div>
                <div class="rpt-nextrun">
                  <span class="rpt-nextrun-lbl">下次运行</span>
                  <b>{{ schedNextText }}</b>
                  <span class="rpt-nextrun-note">产物落入「文件」屏</span>
                </div>
                <div class="rpt-form">
                  <label for="rpt-cron">执行周期</label>
                  <input id="rpt-cron" ref="cronEl" v-model="form.cron" class="rpt-in"
                         placeholder="5 段 cron，例如 0 8 * * 1（每周一 08:00）" />
                  <span></span>
                  <span class="rpt-hint">{{ schedCronHint }}</span>
                </div>
              </div>

              <!-- 🆕 批 3d（用户 2026-11-04）：「一个是运行的时间周期，一个是统计数据的周期，
                   还是需要区分开吧」⇒ 统计区间**单独一张卡**。
                   周期回答「什么时候跑」，这张回答「取哪一段数」；塞在同一张卡里最容易被
                   读成一个设置的两个字段 —— 配成"每周跑、却取上月数据"而屏上完全正常。 -->
              <div class="rpt-scard">
                <div class="rpt-sechead">
                  <span class="rpt-secicon" aria-hidden="true" v-html="Icons.calendar"></span>
                  <span class="rpt-sectitle">统计区间</span>
                  <span class="rpt-secmeta">{{ planRangeText }}</span>
                </div>
                <div class="rpt-form">
                  <label for="rpt-rstart">起止日期</label>
                  <div class="rpt-wiz-row">
                    <input id="rpt-rstart" v-model="form.range_start" type="date" class="rpt-in"
                           aria-label="统计起点" />
                    <span class="tk-dim">~</span>
                    <input id="rpt-rend" v-model="form.range_end" type="date" class="rpt-in"
                           aria-label="统计终点" />
                    <button type="button" class="tk-btn"
                            :disabled="!form.range_start && !form.range_end"
                            @click="clearPlanRange">清空</button>
                  </div>
                  <span></span>
                  <span class="rpt-hint">留空 = 每次按上面的运行周期自动推（如每周取上一整周）；
                    填了就每期都取这一段，文档里的期次也写这一段。只有声明了时间列的指标会按它取数。</span>
                  <span v-if="planRangeErr" class="rpt-gaps">{{ planRangeErr }}</span>
                </div>
              </div>

              <!-- ② 收件人（原型 `.recips` + `.channel-note`） -->
              <div class="rpt-scard" :class="{ flash: jumpRow === 'rcpt' }">
                <div class="rpt-sechead">
                  <span class="rpt-secicon" aria-hidden="true" v-html="Icons.user"></span>
                  <span class="rpt-sectitle">收件人</span>
                  <span class="rpt-secmeta">{{ recipientCount ? recipientCount + ' 位' : '只发给自己' }}</span>
                </div>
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
                <div class="rpt-channel-note">
                  <span class="rpt-channel-lbl">渠道</span>
                  <span class="rpt-ch">会话卡片</span>
                  <span class="rpt-ch">文件屏</span>
                  <span class="rpt-hint">本空间用户名或邮箱</span>
                </div>
              </div>

              <!-- ③ 呈现与提醒 -->
              <div class="rpt-scard">
                <div class="rpt-sechead">
                  <span class="rpt-secicon" aria-hidden="true" v-html="Icons.report"></span>
                  <span class="rpt-sectitle">呈现与提醒</span>
                  <span class="rpt-secmeta">{{ schedLook }}</span>
                </div>
                <div class="rpt-form">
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

                  <label for="rpt-format">导出格式</label>
                  <select id="rpt-format" v-model="form.format" class="rpt-in">
                    <option value="">跟随模板（默认）</option>
                    <option v-for="f in EXP_FORMATS" :key="f.key" :value="f.key">
                      {{ f.label }}
                    </option>
                  </select>
                  <span></span>
                  <span class="rpt-hint">每期送达的文件格式 · 非 Word 只走通用版式、没有封面</span>

                  <label for="rpt-notify">失败时通知</label>
                  <!-- 🆕 批 C②：收件人常常不是创建者 ⇒ 计划悄悄失败时只有创建者该知道
                       却永远收不到。这条只写**站内铃铛**（不发信、不花钱）。 -->
                  <label class="rpt-check">
                    <input id="rpt-notify" type="checkbox" v-model="form.notify_on_failure" />
                    <span>取数失败或有槽位缺数据时，给<b>创建者</b>发一条站内提醒</span>
                  </label>
                  <span></span>
                  <span class="rpt-hint">默认开 · 只发站内、不额外发信 · 创建者已在收件人里时不重复发</span>
                </div>
              </div>
              <details class="rpt-note">
                <summary>说明</summary>
                <p>保存时会校验「接下来 7 天里至少触发一次」—— 写得出语法但永不触发的组合会被拦下。
                   填错了不会立刻发信，保存计划后才会。邮箱收件人只发邮件，没有站内通知。</p>
              </details>
            </div>
          </section>

        </div>

        <!-- （操作条已移到 `.rpt-editor-cols` 之后 —— 它要横跨整个右栏、钉在屏幕底部，
             ⛔ 住在表单列里就只能占半屏宽，右边的辅栏下沿是一片空白。） -->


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
            <b>数值校验：{{ previewOut.narrative_warnings.length }} 章有可疑数字</b>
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
            <b>缺数据（{{ previewOut.gaps.length }} 处）</b>：{{ previewOut.gaps.join('；') }}
          </div>
          <div v-if="previewOut.chart_failures && previewOut.chart_failures.length" class="rpt-gaps">
            <b>图表没画出来</b>：{{ previewOut.chart_failures.join('；') }}
            <br /><span class="tk-dim">可在下面那个槽位点「指定画图用哪几列」自己点名，不必等生成完再看。</span>
          </div>
          <!-- 🆕 2026-11-04：填了统计区间、但这些指标没声明时间列 ⇒ 区间对它们不生效。
               🔴 不说就是"我配了区间，报告还是全量"，而两处都不报错。 -->
          <div v-if="previewOut.range_unapplied && previewOut.range_unapplied.length" class="rpt-gaps">
            <b>统计区间对这些指标不生效</b>（没有声明时间列，仍按各自的默认口径取数）：{{ previewOut.range_unapplied.join('、') }}
          </div>
          <div v-for="(sec, si) in previewBlocks" :key="'pv' + si" class="rpt-prev-sec">
            <div class="rpt-prev-h">{{ sec.heading }}</div>
            <!-- 🆕 批 4（规格 S4-2）：告警**行内**贴在那一章下面，⛔ 不删原文、⛔ 不整块抹掉。 -->
            <div v-if="previewWarnOf(sec.heading)" class="rpt-prev-warn">
              本章叙述里有数字在数据里找不到出处：{{ previewWarnOf(sec.heading) }}
            </div>
            <div v-if="sec.narrative" class="rpt-prev-narr">{{ sec.narrative }}</div>
            <!-- 🆕 2026-11-04：示意图就地画出来（与对话屏同一份 `v-mermaid`）。
                 🔴 渲染失败时它**保留代码块**，不换成红色报错图 —— 那份指令的
                 既有降级行为，这里⛔ 别自己另写一套。 -->
            <div v-if="sec.diagram" class="rpt-prev-narr rpt-prev-mmd"
                 v-html="mmdHtml(sec.diagram)" v-mermaid></div>
            <div v-for="(b, bi) in sec.blocks" :key="'pvb' + si + '-' + bi" class="rpt-prev-slot">
              <div class="rpt-prev-label">
                {{ b.label }}<span v-if="b.metric" class="tk-dim"> · {{ b.metric }}</span>
              </div>
              <div v-if="!b.ok" class="rpt-prev-gap">缺数据：{{ b.reason }}</div>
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
                <!-- 🆕 批 3：**只出图**且图画出来了 ⇒ 预览不画这张表（与出件同口径）。
                     图没画出来时 `chart_key` 是空串，仍显示表 —— 服务端也是这么回落的。 -->
                <table v-if="b.columns && b.columns.length && !(b.output === 'chart' && b.chart_key)"
                       class="rpt-prev-tbl">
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
                <!-- 🆕 2026-11-05：**先查数、再指定列**。用户原话：「能不能先去查询，
                     然后让用户先去指定好对应的列……不能说是生成报告之后再去暴露问题」。
                     🔴 只对单指标槽位开放：多指标槽位的数据集固定是「指标 / 值」两列。 -->
                <div v-if="!b.parts && b.ok && b.columns && b.columns.length" class="rpt-colmap">
                  <button type="button" class="tk-btn" @click.stop="openColEdit(b)">
                    {{ colEditKey === colKeyOf(b) ? '收起列映射' : '指定画图用哪几列' }}
                  </button>
                  <span v-if="colMapHintOf(b)" class="tk-dim rpt-colmap-cur">{{ colMapHintOf(b) }}</span>
                  <div v-if="colEditKey === colKeyOf(b)" class="rpt-colmap-box">
                    <label>图型
                      <select :value="colDraft.kind" @change="onColKind($event.target.value)">
                        <option v-for="o in SLOT_KIND_OPTIONS" :key="o.value" :value="o.value">
                          {{ o.label }}
                        </option>
                      </select>
                    </label>
                    <label>横轴 / 分类列
                      <select v-model="colDraft.x">
                        <option value="">（请选择）</option>
                        <option v-for="c in b.columns" :key="'x' + c" :value="c">{{ c }}</option>
                      </select>
                    </label>
                    <label v-if="colDraft.kind === 'heatmap'">纵轴分类列
                      <select v-model="colDraft.group">
                        <option value="">（请选择）</option>
                        <option v-for="c in b.columns" :key="'g' + c" :value="c">{{ c }}</option>
                      </select>
                    </label>
                    <label v-if="colDraft.kind === 'map'">地图包
                      <select v-model="colDraft.map">
                        <option value="">（请选择）</option>
                        <option v-for="m in mapOptions" :key="m.key" :value="m.key">
                          {{ m.city }}（{{ m.key }}）
                        </option>
                      </select>
                    </label>
                    <div class="rpt-colmap-series">
                      <span class="tk-dim">数值列（最多 {{ maxSeriesOf(colDraft.kind) }} 个）</span>
                      <label v-for="c in numColsOf(b)" :key="'s' + c" class="rpt-colmap-chk">
                        <input type="checkbox"
                               :checked="(colDraft.series || []).indexOf(c) >= 0"
                               :disabled="(colDraft.series || []).indexOf(c) < 0
                                 && (colDraft.series || []).length >= maxSeriesOf(colDraft.kind)"
                               @change="toggleColSeries(c)" /> {{ c }}
                      </label>
                      <span v-if="!numColsOf(b).length" class="tk-dim">
                        结果集里没有识别到数值列，先确认指标口径。
                      </span>
                    </div>
                    <div class="rpt-colmap-act">
                      <button type="button" class="tk-btn primary" @click="applyColEdit(b)">
                        用这些列重画
                      </button>
                      <span class="tk-dim">改完会立刻重新取一次数并预览。</span>
                    </div>
                  </div>
                </div>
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
              <b>缺数据（{{ genOut.gaps.length }} 处）</b>：{{ genOut.gaps.join('；') }}
            </div>
            <div v-if="genOut.chart_failures && genOut.chart_failures.length" class="rpt-gaps">
              <b>图表没画出来的槽位</b>：{{ genOut.chart_failures.join('；') }}
            </div>
            <!-- 🆕 2026-11-04：同 `/preview` —— 区间没作用到的指标必须点名。 -->
            <div v-if="genOut.range_unapplied && genOut.range_unapplied.length" class="rpt-gaps">
              <b>统计区间对这些指标不生效</b>（没有声明时间列，仍按各自的默认口径取数）：{{ genOut.range_unapplied.join('、') }}
            </div>
            <!-- 叙述是"锦上添花"：失败不影响数据，但用户有权知道这份为什么没有那段文字。 -->
            <div v-if="genOut.narrative_error" class="rpt-gaps">
              <b>叙述没生成</b>：{{ genOut.narrative_error }}
            </div>
            <!-- 🆕 2026-11-04：示意图没渲染出来时**如实说**（文档里是源码块）。 -->
            <div v-if="genOut.diagram_note" class="rpt-gaps">
              <b>示意图</b>：{{ genOut.diagram_note }}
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
                  <span class="tk-dim">（这些人没填邮箱，只会出现在铃铛里 —— 没有邮件）</span>
                </div>
                <div v-for="r in sendOut.results.filter(x => x.ok && channelOf(x) === 'inbox')"
                     :key="'i' + r.who" class="tk-dim">· {{ r.who }}</div>
              </template>
              <template v-if="sendTally.failed">
                <div>
                  <b>{{ sendTally.failed }} 位没发出去</b>：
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
        </div><!-- /.rpt-editor-main -->

        <!-- 🆕 2026-10-31（用户提出，按 `docs/报告模块配置页优化原型/config.jsx` 对齐）：
             右栏两张只读卡 ——「模板结构」（逐章 × 槽位芯片）与「配置摘要」
             （五行摘要 + 下次运行 + 一句警示）。
             🔴 仍然**只读**：⛔ 这里不出现任何输入控件（结构与文风都去 ②/③ 改）。 -->
        <aside class="rpt-aside" aria-label="模板结构与配置摘要">
          <!-- ① 模板结构：逐章 · 每章消费的槽位做成芯片（绑上了变绿） -->
          <div class="rpt-aside-card">
            <div class="rpt-aside-head">
              <span class="rpt-aside-title">模板结构</span>
              <span class="rpt-aside-meta">{{ structMetaText }}</span>
            </div>
            <p class="rpt-aside-sub">每章消费的槽位，绑定后才会填数</p>
            <ol class="rpt-outline">
              <li v-for="(s, i) in activeSections" :key="'ch' + i" class="rpt-oitem">
                <span class="rpt-ono">{{ String(i + 1).padStart(2, '0') }}</span>
                <div class="rpt-obody">
                  <div class="rpt-otitle">{{ s.heading }}</div>
                  <div class="rpt-ochips">
                    <span v-for="label in s.slots" :key="label"
                          class="rpt-oslot" :class="{ bound: isSlotBound(s.heading, label) }"
                          :title="label"><span class="d" aria-hidden="true"></span>{{ label }}</span>
                    <span v-if="!s.slots.length" class="rpt-oslot none">无需指标 · 文字章节</span>
                  </div>
                </div>
              </li>
            </ol>
            <p v-if="structErr" class="rpt-aside-bad">{{ structErr }}</p>
          </div>

          <!-- ② 配置摘要：五行 + 下次运行 + 警示条 -->
          <div class="rpt-aside-card">
            <div class="rpt-aside-head">
              <span class="rpt-aside-title">配置摘要</span>
            </div>
            <dl class="rpt-sum">
              <div class="rpt-sumrow"><dt>模板</dt>
                <dd><b>{{ cur.name }}</b> · {{ cur.version }}</dd></div>
              <!-- 🆕 第六轮（PRD §6.8A）：没配好的行**整行可点** → 中栏对应组展开、滚过去、亮 1.6s。
                   🔴 配好的行不可点（`role`/`tabindex` 都不给）：可点的行里一半没反应更像坏了。 -->
              <div class="rpt-sumrow" :class="{ jump: !allBound }"
                   :role="allBound ? null : 'button'" :tabindex="allBound ? null : 0"
                   @click="onSumRow('binds', allBound)"
                   @keydown.enter.prevent="onSumRow('binds', allBound)">
                <dt>指标</dt><dd>{{ boundNamesText }}</dd>
              </div>
              <div class="rpt-sumrow" :class="{ jump: canPlan && !cronSet }"
                   :role="!canPlan || cronSet ? null : 'button'"
                   :tabindex="!canPlan || cronSet ? null : 0"
                   @click="onSumRow('sched', !canPlan || cronSet)"
                   @keydown.enter.prevent="onSumRow('sched', !canPlan || cronSet)">
                <dt>周期</dt><dd>{{ cronText }} · {{ recipientCount }} 位收件人</dd>
              </div>
              <div class="rpt-sumrow"><dt>产物</dt>
                <dd>{{ cur.format || 'docx' }} · 归档至「文件」屏</dd></div>
              <div class="rpt-sumrow"><dt>文风</dt><dd>{{ toneLabel }}</dd></div>
            </dl>
            <div class="rpt-railnext">
              <div class="rpt-railnext-lab">下次运行</div>
              <div class="rpt-railnext-val">{{ asideNext }}</div>
            </div>
          </div>
        </aside>
        </div><!-- /.rpt-editor-cols -->
        </div><!-- /.rpt-editor-scroll -->

        <!-- 🆕 2026-10-30：操作条**横跨整个右栏**、落在右栏底部（不滚）。
             左边一眼校验（批 A 的 `precheck`），右边三颗主操作；⛔ 住在表单列里
             就只能占半屏宽，右边的辅栏下沿是一片空白。
             🔴 底必须**不透明**（`--c-surface`）：没底时下面的输入框会透上来。
             🔴 2026-10-31：它在 `.rpt-editor-scroll` **外面** —— 这不是排版口味：
             放进滚动区里就只能靠 `sticky` 盖在卡片上，而"压着"和"有间隙"在视觉上
             是两件事（用户两次提出同一个问题）。 -->
        <div class="rpt-actions rpt-actions-bar">
          <!-- 校验摘要只对"真会挡住保存"的事亮红：槽位留空是**合法结果**。
               🆕 2026-11-01（用户：「后下角三个操作按钮是不是也需要参考下我发的代码」，
               指原型 `config.jsx` 的 `.actionbar`）：左侧从"一行灰字"改成**带底的状态药丸**，
               图标与配色都由 `precheck.tone` 驱动 —— 纯文字时它和按钮组同高，看不出是
               "一个结论"还是"又一段说明"。 -->
          <div class="rpt-precheck" :class="precheck.tone">
            <!-- 🆕 2026-11-06：图标跟着**档**走（绿=勾 / 黄=警示 / 红=警示）——
                 ⛔ 只换底色不换图标：屏上会出现"绿底 + 信息圈"，两处各说各的。 -->
            <span class="rpt-precheck-i" aria-hidden="true"
                  v-html="precheck.tone === 'ok' ? Icons.check : Icons.alert"></span>
            <span class="rpt-precheck-t">{{ precheck.text }}</span>
            <span v-if="precheck.warn" class="rpt-precheck-w">{{ precheck.warn }}</span>
          </div>
          <div class="rpt-footacts">
            <button class="tk-btn" :disabled="running" @click="runNow">
              <span v-html="Icons.play"></span> {{ running ? '正在生成…' : '先试一次' }}
            </button>
            <!-- 🆕 预览：只取数 + 画图，不落运行记录、不导出、不发信。
                 用户之前的原话是「我到现在没有看到任何的图表」—— 生成后只有一行回执，
                 内容要去「文件」屏下载才看得见 ⇒ 这一屏必须能直接看数与图。 -->
            <!-- 🔴 必须**显式传 `false`**：`@click="previewNow"` 会把 MouseEvent 当参数，
                 于是每次预览都去调一次模型（20~45s），而用户以为只是看看数。 -->
            <!-- 🆕 2026-11-01（原型 `.ab-right`）：三颗都是**有框的按钮**、各带一枚图标，
                 主次由"保存实心"表达。上一版把预览做成纯文字来拉开三档 ——
                 结果是它在按钮组里像一句标签，用户会以为**点不动**（原型里它不是这样）。 -->
            <button class="tk-btn" :disabled="running || previewing"
                    @click="previewNow(false)">
              <span v-html="Icons.doc"></span> {{ previewing ? '正在预览…' : '预览（不发信）' }}
            </button>
            <button v-if="canPlan && editing" class="tk-btn" @click="cancelEdit">取消编辑</button>
            <!-- 🔴 阻断时**直接禁用**（结构不合法 / 周期没填）：让用户点了、等 400、
                 再从红字里反推，比按钮灰着更慢 —— 原因就写在旁边那行红字里。 -->
            <button v-if="canPlan" class="tk-btn primary" :disabled="saving || checkBlocked"
                    @click="save">
              <span v-html="Icons.save"></span>
              {{ saving ? '正在保存…' : (editing ? '保存修改' : '保存为定期计划') }}
            </button>
          </div>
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
        <!-- 🆕 批 A：四张统计卡。数全部从 `GET /plans` 现算 ⇒ ⛔ 别把"通过率 / 耗时"
             这种没有落库的指标画上来（运行记录与计划表都没有这两个字段）。 -->
        <div class="rpt-stats">
          <div class="rpt-stat"><b>{{ planStats.total }}</b><span>计划总数</span></div>
          <div class="rpt-stat"><b>{{ planStats.on }}</b><span>运行中</span></div>
          <div class="rpt-stat"><b>{{ planStats.off }}</b><span>已停用</span></div>
          <div class="rpt-stat" :class="{ bad: planStats.failed > 0 }">
            <b>{{ planStats.failed }}</b><span>上次失败</span>
          </div>
        </div>
        <div class="rpt-tablecard">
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
                  <button class="tk-btn danger" :class="{ armed: armedDel === p.id }"
                          :disabled="busyPlan === p.id" @click="delPlan(p)">
                    {{ busyPlan === p.id ? '删除中…' : (armedDel === p.id ? '再点一次确认删除' : '删除') }}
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
                    <span class="tk-dim">· 格式：{{ p.format || '跟随模板' }}</span>
                    <!-- 🆕 S4：二态用**服务端**判据 `follows_template`（后端按
                         `spec_override` 空不空算）。⛔ 别在前端自己数键：两处各算一遍，
                         迟早一处改了一处没改 —— 那时屏幕上写"跟随"，跑的却是 fork。 -->
                    <span class="tk-dim">· 结构：{{ p.follows_template === false
                      ? '自定义（fork，不随模板变）' : '跟随模板' }}</span>
                    <span class="tk-dim">· 文风：{{ p.tone || '标准' }}</span>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
        </div><!-- /.rpt-tablecard -->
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
      <!-- 🆕 R3：运行记录 = 表格（时间 / 触发 / 模板 / 状态 / 缺口 / 谁），点行展开逐槽位证据。
           🔴 失败也在表里，⛔ 不筛掉 —— 证据链的价值就在于"坏的那次也留痕"。
           🆕 批 C：「缺口」列的数由服务端从 `gaps_json` **现算**下发（`gap_count` + `gap_note`）。
           🔴 三态：`0` = 这次一个缺口都没有 · 非 0 = 有几个槽位缺数据 ·
           **不是数字** = 不知道（旧记录 / 这次没采 / 记录读不出来），此时照 `gap_note` 写一句，
           ⛔ 别画成 0 —— "没有记录"与"没有缺口"是两件相反的事。
           ⚠️ 仍然**没有「耗时」列**：这张表压根没存开始/结束时间，⛔ 别用 `created_at` 反推。 -->
      <div v-else class="rpt-tablewrap">
        <div class="rpt-tablecard">
        <table class="rpt-table rpt-runs">
          <thead>
            <tr>
              <th>时间</th><th>触发</th><th>模板 / 标题</th><th>状态</th><th>缺口</th><th>谁</th>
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
                <!-- 🆕 批 C：缺口数。判据是 `typeof === 'number'`（⛔ 不是 `=== null`）：
                     老后端根本没有这个字段，`undefined` 会被"非 null"放行 ⇒ **整列谎报「无」。**
                     不知道就照实写「不知道」，⛔ 不写 0（见 `_gap_count_of` 的三态）。 -->
                <td>
                  <span v-if="typeof r.gap_count !== 'number'" class="tk-dim">{{ r.gap_note || '未记录' }}</span>
                  <span v-else-if="r.gap_count" class="rpt-gap-n">{{ r.gap_count }}</span>
                  <span v-else class="tk-dim">无</span>
                </td>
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
        </div><!-- /.rpt-tablecard -->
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
                  @click="closePreview">×</button>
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
          —— 先解决它，别在跑不通的口径上建报告。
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
              <!-- 🆕 2026-11-05：原生 `<option>` 只画文本（塞不进 SVG）⇒ 推荐在这里用**文字**标，
                   小图标放在下拉外面那颗标记上。 -->
              <option v-for="k in PV_KINDS" :key="k.key" :value="k.key">{{ k.label }}{{ (k.key === pvRecKind && pvRecFrom === 'pick') ? ' · 推荐' : '' }}</option>
            </select>
            <!-- 🆕 2026-11-05：这份数据更像哪一档 —— 取服务端 `default_kind`（同 `pick_kind`，
                 ⛔ 前端另算一套）。`type` 是模板/用户钉的 ⇒ 只说「已指定」不冒充推荐。 -->
            <span v-if="pvRecKind" class="rpt-pv-rec">
              <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false">
                <path d="M8 1.4l1.7 4.3 4.3 1.7-4.3 1.7L8 13.4 6.3 9.1 2 7.4l4.3-1.7z" fill="currentColor"/>
              </svg>
              {{ pvRecFrom === 'pick' ? '推荐' : '已指定' }}：{{ pvRecLabel }}
            </span>
            <span v-if="pvRecReason" class="rpt-pv-recreason">{{ pvRecReason }}</span>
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
                  @click="pvPick">确认选用该指标</button>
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
          <span class="tk-dim">这次导出用；不改模板</span>
          <button type="button" class="tk-btn rpt-pv-x" aria-label="关闭导出配置"
                  @click="expOpen = false">×</button>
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
              <span class="tk-dim">报告日期：运行时刻自动写，不可改</span>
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
                  @click="expConfirm">确认导出</button>
        </div>
      </div>
    </div>
  </Teleport>

  <!-- 审计详情（🆕 2026-10-30 拆成组件 `components/ReportAuditDialog.vue`）：
       取数仍在本文件（`openAudit` 要把新行补进运行记录），组件只负责画。 -->
  <ReportAuditDialog :audit-row="auditRow" :audit="audit" :templates="templates"
                     @close="closeAudit" />

  <!-- 🆕 2026-10-31 自由生成抽屉（用户：「右上角的自由生成以及数据概览报告右侧的自由生成」）。
       两个入口共用**同一个** `freeOpen`：⛔ 别做成两套表单 —— 那样一处改了另一处会忘。 -->
  <ReportFreeDrawer :open="freeOpen" :can-plan="canPlan" @close="freeOpen = false"
                      @generated="onFreeGenerated" />

  <!-- 🆕 批 B2：指标候选面板。🔴 必须 Teleport 到 body（`.rpt-view` 是滚动容器，
       面板若挂在表单里会被裁）+ `position:fixed` 视口定位（`absolute` 一样会被裁）。 -->
  <Teleport to="body">
    <div v-if="pickKey" class="rpt-pick" role="listbox" aria-label="指标候选"
         :style="{ top: pickPos.top + 'px', left: pickPos.left + 'px',
                   width: pickPos.width + 'px', maxHeight: pickPos.maxH + 'px' }">
      <div v-if="!pickOptions.length" class="rpt-pick-empty">
        {{ metricOptions.length
          ? '没有匹配的候选 —— 直接敲名字后回车也能绑（字典里没有的会被标红）'
          : '指标字典没读到 —— 直接敲名字后回车' }}
      </div>
      <!-- 🆕 2026-11-01：挂不上这个槽位的候选**标红并禁点**，原因原样写在行里。
           🔴 只标不拦是不够的：用户选完照样生成，只在正文里看到「⚠️ 缺数据」。 -->
      <button v-for="(m, i) in pickOptions" :key="m.id" type="button" class="rpt-pick-row"
              :class="{ on: i === pickIndex, bad: pickBad(m) }" role="option"
              :aria-selected="i === pickIndex" :disabled="pickBad(m)"
              @mousedown.prevent="choosePick(m)" @mouseenter="pickIndex = i">
        <span class="rpt-pick-name">{{ m.name }}</span>
        <span v-if="metricMeta(m.name)" class="rpt-pick-meta">{{ metricMeta(m.name) }}</span>
        <!-- 🔴 口径原样显示；没有就**不占行**（⛔ 写「—」） -->
        <span v-if="m.definition" class="rpt-pick-def">{{ m.definition }}</span>
        <span v-if="pickBad(m)" class="rpt-pick-bad">{{ pickChecks[m.name].reason }}</span>
      </button>
    </div>
  </Teleport>

  </div>

</template>

<script setup>
import { ref, reactive, computed, nextTick, onBeforeUnmount, onMounted, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import ReportAuditDialog from '../components/ReportAuditDialog.vue'
import ReportFreeDrawer from '../components/ReportFreeDrawer.vue'
import { relTime } from '../lib/reltime.js'
/* 🆕 批 B：预览弹窗的「图表」Tab。🔴 只用 `mountOption` 把**服务端给的** option 画出来，
   ⛔ 这里（或任何前端）都不建 option —— 见 `lib/chart.js` 模块头那条红线。 */
import { mountOption } from '../lib/chart.js'
/* 🆕 2026-10-30：纯文案映射与剪贴板实现搬去 `lib/`（审计详情弹窗拆成组件时要共用）。
   ⚠️ 模板里的调用名**没变** —— 只是定义从本文件挪走。 */
import { runStatusText, runStatusCls, slotKindText, triggerText, nextFireText, templateNameOf } from '../lib/report-text.js'
import { writeClipboard } from '../lib/clipboard.js'
/* 🆕 2026-11-04：预览里的示意图（Mermaid）。🔴 与对话屏 / 「文件」屏用**同一份**
   `lib/mermaid.js`（它自己从 `/static` 取那份 `mermaid.min.js`，⛔ 不装 npm 包）；
   渲染不出来的图会**原样留在代码块**里（那份指令的既有降级行为）。 */
import { vMermaid } from '../lib/mermaid.js'
import { renderMarkdown } from '../lib/md.js'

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

/** 🆕 2026-10-31：能不能写**当前这份模板**。
 *  🔴 判据与服务端同一套：空间管理员（能管全部），或**这份是我建的**（个人模板）。
 *  ⛔ 别用 `cur.custom` 当判据 —— 自定义 ≠ 我能改（别人的私有模板我看不到，
 *  但管理员看得到却不能替他的创建者身份说话；统一走服务端下发的 `mine`）。 */
const canEditTpl = computed(() => {
  const t = cur.value
  if (!t) return false
  if (canPlan.value) return true
  return !!(t.editable && t.mine)
})

/* 🆕 2026-10-31 自由生成抽屉的开关。**两个入口共用它**（屏头右上 + 模板卡片右端）。 */
const freeOpen = ref(false)

/** 自由生成出件之后的收尾：把运行记录刷一遍，并在屏上留一句回执。
 *  🔴 只刷记录、⛔ 不动当前模板与表单 —— 那份报告不是任何模板出的，
 *  拿它去覆盖右栏等于把用户手上的配置改掉。 */
function onFreeGenerated(r) {
  if (r && r.ok) {
    note.value = '自由生成的报告已归档到「文件」屏'
    if (tab.value === 'runs') loadRuns()
  }
}

const TABS = [
  { key: 'lib', label: '模板库' },
  { key: 'plans', label: '计划' },
  { key: 'runs', label: '运行记录' },
]
const tab = ref('lib')
/* 🆕 2026-10-31（用户提出）：「模板库、计划后面显示对应个数」，
   随后又定：「如果数字为 0，就不要显示数字了啊」。
   ⇒ 计数药丸**只在 > 0 时出现**：0 是一颗空药丸配一个 0，读起来像"这一节坏了"，
   不如干脆不出现（⛔ 别在这里写 `|| ''`——那会留一颗空药丸）。
   ⛔ 运行记录不挂数字：它是最长的表，动辄几百行，一颗三位数药丸会把 tab 挤歪。 */
function tabCount(k) {
  if (k === 'lib') return templates.value.length
  if (k === 'plans') return plans.value.length
  return null
}

const templates = ref([])
/* 🆕 S4：模板来源与写操作。🔴 判据一律用服务端下发的 `custom` / `editable`，
   ⛔ 别比对 id 前缀 —— 前缀是内部约定，改了就变成"按钮还在、点了 400"。 */
const tplBusy = ref(false)
const tplMsg = ref('')
const saveAsOpen = ref(false)
const saveAsName = ref('')
/* 🆕 2026-11-01（用户：「希望用户都可以去建一份全新模板」）：
   ① 左栏「新建空白模板」的内联表单；② 模板卡片里那份**模板自己**的结构编辑器。
   🔴 后者与 `struct`（计划覆盖）是**两个不同的东西**：那个存到计划行 / 这份存到模板行。
   同名会静默互相覆盖 —— 所以前缀 `tpl*` 分开取。 */
const newTplOpen = ref(false)
const newTplName = ref('')
const tplStructOpen = ref(false)
const tplStruct = ref([])
/** 🆕 2026-11-01：改名与删除**在左栏行上**（用户：「放在模板列表这一侧」）。
 *  改名 = 双击行名，输入框展开在行下方（见 `.rpt-item-rename`）。
 *  删除 = 行右端图标键，**武装态按模板 id 记**（⛔ 别共用一个布尔：
 *  第一下点了 A、第二下点 B 会把 B 删掉 —— 用户以为自己在确认 A）。 */
const renameId = ref('')
const renameName = ref('')
/** 行内改名输入框：`v-for` 里用**函数 ref**（字符串 ref 会收集成数组）。
 *  同一时刻只可能有一行在编辑（`renameId` 单值），所以拿到最后一个就是它。 */
const renameInputEl = ref(null)
function setRenameInput(el) { renameInputEl.value = el }
const delArmedId = ref('')
/* 🆕 视觉风格清单（随模板列表一起下发）。 */
const themes = ref([])
/* 🆕 2026-11-05：离线地图包（`GET /api/v1/maps`）。地图图型必须带包键，
   所以选「地图」的同一处就要能选包 —— ⛔ 让用户猜一个 `3301` 是设计缺陷。
   `mapState`: loading / ok / empty / error —— 「没装」与「读不到」必须分开说。 */
const mapOptions = ref([])
const mapState = ref('loading')
const mapStateHint = computed(() => {
  if (mapState.value === 'empty') return '服务端一个地图包都没装 —— 地图画不了，请先装边界包'
  if (mapState.value === 'error') return '地图包清单读取失败（不是"没装"）'
  return ''
})
function defaultMapKey() {
  const first = mapOptions.value[0]
  return first ? String(first.key || '') : ''
}
async function loadMaps() {
  mapState.value = 'loading'
  try {
    const out = await app.listMaps()
    mapOptions.value = out.maps
    mapState.value = out.maps.length ? 'ok' : 'empty'
  } catch (e) {
    mapOptions.value = []
    mapState.value = 'error'
  }
}
/* 🆕 2026-10-31：**业务域顺序**（服务端 `spec.DOMAINS` 下发）。
   ⛔ 别按"第一次出现的顺序"分组 —— 注册表里插一条模板就会悄悄换组序，
   而屏上看着仍然像个正常的列表。 */
const tplDomains = ref([])
const tplState = ref('loading')   // loading | ok | error —— **三态**，见模板那段注释
const tplErr = ref('')
const picked = ref('')

/* 🆕 左栏状态：搜索 + 「全部」计数（2026-11-01 用户：「可用与缺模块可以删掉」）。
   ⚠️ 搜索**不隐藏**缺模块的模板 —— 灰显 + `!` 角标（隐藏 = 用户不知道为什么没有他要的那份）；
   缺模块的总数仍由列表脚说明，不再做成筛选档。 */
const tplQuery = ref('')
const railBlockedCount = computed(() => templates.value.filter((t) => !tplReady(t)).length)
const visibleTemplates = computed(() => {
  const q = tplQuery.value.trim().toLowerCase()
  let list = templates.value
  if (q) {
    list = list.filter(
      (t) => [t.name, t.description, t.id].some((x) => String(x || '').toLowerCase().includes(q)),
    )
  }
  return list
})
/* 🆕 2026-10-31（用户：「默认模板太少了，只适用于公安行业」）：左栏按**业务域**分组。
   🔴 三条口径：
   ① 组序取服务端 `domains`（⛔ 不按出现顺序）；**「我的模板」永远排第一**（2026-11-01
      用户：「我的模版放在最上方」）—— 自己攒的那几份是每天要动的，行业组是偶尔换的；
      ② **空组不渲染**（列一个点不出东西的行业，只会让人以为平台有那个能力）；
   ③ 搜索**跨组**：过滤后再分组，命中项所在的组照常显示计数。
   ⚠️ 这就是"文件夹"的等价物，但**只一层**：报告模板没有子模板，树形层级不存在。 */
const MY_GROUP = '我的模板'
const domainRank = computed(() => {
  const rank = {}
  tplDomains.value.forEach((d, i) => { rank[d] = i })
  return rank
})
/** 一份模板落在哪一组。🆕 2026-10-31：**自己的私有模板**一律进「我的模板」——
    它们虽然从某份出厂模板派生（因此有 domain），但对用户来说"这是我攒的那几份"，
    埋在「金融」这类行业组里等于找不到。空间级自定义模板仍按基础模板的域走。 */
function groupOf(t) {
  if (t.custom && t.visibility === 'private' && t.mine) return MY_GROUP
  return t.domain || MY_GROUP
}
const templateGroups = computed(() => {
  const buckets = {}
  for (const t of visibleTemplates.value) {
    const g = groupOf(t)
    if (!buckets[g]) buckets[g] = []
    buckets[g].push(t)
  }
  const names = Object.keys(buckets)
  /* 🔴 2026-11-01（用户：「我的模版放在最上方」）：`-1` 让「我的模板」永远第一组；
     未知域走 `1e6` 仍在行业组之后。⛔ 别改回 `Infinity`（那就退回"最后一组"）。 */
  const rankOf = (n) => (n === MY_GROUP ? -1 : (domainRank.value[n] ?? 1e6))
  /* `Array.prototype.sort` 自 ES2019 起**稳定** ⇒ 同档（同为 `1e6`）保持插入序。 */
  names.sort((a, b) => rankOf(a) - rankOf(b))
  return names.map((g) => ({ domain: g, items: buckets[g] }))
})
/* 🆕 2026-10-31：左栏组头 = 折叠开关，**默认全收起**（用户：「默认需要折叠吧」）。
   ⚠️ 名字刻意与右栏那组折叠状态（`openGroups`）分开：两者是**不同的东西**
   （这里是左栏模板分组，那边是右栏表单分组），同名会互相覆盖且**构建不报错**。 */
const railOpen = ref({})
function toggleRailGroup(name) {
  // ⚠️ 存**显式的 true/false**（不是取反"默认规则"）：默认规则里含"选中项那组开着"，
  // 直接取反会让用户**点不动**选中项所在组的组头（算出来永远是 true）。
  railOpen.value = { ...railOpen.value, [name]: !isGroupOpen(name) }
}
function isGroupOpen(name) {
  // ① 搜索中：全部展开 —— 命中项藏在收起的组里等于"搜不到"。
  if (tplQuery.value.trim()) return true
  // ② 用户手动拨过就听用户的（含"把选中项那组合上"）。
  const manual = railOpen.value[name]
  if (manual !== undefined) return manual
  // ③ 默认：只展开**当前选中那份**所在的组 —— 右栏正显示着它，左栏却找不到，
  //    比"全展开"更让人迷惑。其余组一律收起。
  const curTpl = templates.value.find((t) => t.id === picked.value)
  return !!curTpl && groupOf(curTpl) === name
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

/* 🆕 第十轮（用户按原型点单）：运行设置的周期从"手写 5 段 cron"改成
   **四个周期芯片 + 一个时刻下拉**（原型 `.period-row`）。
   🔴 真值仍然是 `form.cron`：芯片与下拉都只是它的**视图** ——
   点芯片/改时刻 = 直接改写那个串，`schedPeriod` / `schedTime` 是从串**反解**出来的。
   ⛔ 别把 period/time 存成 ref 当真值：那样"屏上选的是每周一、发出去的是别的 cron"
   会变成一种合法状态，而它不报任何错（`form.cron` 才是保存时唯一上送的东西）。 */
const SCHED_PERIODS = [
  { key: 'daily', label: '每日' },
  { key: 'weekly', label: '每周一' },
  { key: 'monthly', label: '每月 1 号' },
  { key: 'custom', label: '自定义' },
]
/* 原型给的是这三档；已有计划里别的时刻**必须原样留在选项里**（见 `schedTimeOptions`）。 */
const SCHED_TIMES = ['08:00', '09:00', '18:00']
/* 🆕 自定义 = "你在下面自己写" ⇒ 点它只把光标放进 cron 输入框，⛔ 不改写 cron：
   改写会把用户手上的自定义表达式直接抹掉。 */
const cronEl = ref(null)

/** 5 段 cron → `{ period, time }`。**认不出来就是 `custom`**（⛔ 猜一个近似的周期：猜错=静默改期）。 */
function parseSchedCron(text) {
  const parts = String(text || '').trim().split(/\s+/)
  if (parts.length !== 5) return { period: 'custom', time: '' }
  const [mi, hh, dom, mon, dow] = parts
  const two = (s) => (/^\d{1,2}$/.test(s) ? Number(s) : null)
  const m = two(mi)
  const h = two(hh)
  const time = (m !== null && h !== null && m < 60 && h < 24)
    ? String(h).padStart(2, '0') + ':' + String(m).padStart(2, '0') : ''
  const std = mon === '*'
  if (std && dom === '*' && dow === '*') return { period: 'daily', time }
  if (std && dom === '*' && dow === '1') return { period: 'weekly', time }
  if (std && /^0?1$/.test(dom) && dow === '*') return { period: 'monthly', time }
  return { period: 'custom', time }
}
const schedParsed = computed(() => parseSchedCron(form.value.cron))
const schedPeriod = computed(() => schedParsed.value.period)
const schedTime = computed(() => schedParsed.value.time)
/* 🔴 预置三档之外、**已存在**的那个时刻也要列为选项 —— 否则编辑一份 19:30 的计划时
   下拉里找不到当前值：Firefox 会把它显示成空白，人一碰就静默改成了别的点。 */
const schedTimeOptions = computed(() => {
  const set = new Set(SCHED_TIMES)
  if (schedParsed.value.time) set.add(schedParsed.value.time)
  return [...set].sort()
})
/** 周期 + 时刻 → 5 段 cron（与 `parseSchedCron` 严格互逆；`custom` 返回空串，调用方别用）。 */
function schedCron(period, hhmm) {
  const [h, m] = String(hhmm || '08:00').split(':').map(Number)
  const base = `${m || 0} ${h || 0} `
  if (period === 'daily') return base + '* * *'
  if (period === 'weekly') return base + '* * 1'
  if (period === 'monthly') return base + '1 * *'
  return ''
}
function pickPeriod(key) {
  if (key === 'custom') {
    nextTick(() => {
      const el = cronEl.value
      if (el && typeof el.focus === 'function') el.focus()
    })
    return
  }
  form.value.cron = schedCron(key, schedTime.value || '08:00')
}
function pickTime(v) {
  if (!v || schedPeriod.value === 'custom') return
  form.value.cron = schedCron(schedPeriod.value, v)
}
/** 组头药丸与卡片 meta 共用：「每日 08:00」/「每周一 09:00」/ 自定义时如实给原文。 */
const schedFreqText = computed(() => {
  const p = schedPeriod.value
  if (p === 'custom') return String(form.value.cron || '').trim() || '未设周期'
  const label = (SCHED_PERIODS.find((x) => x.key === p) || {}).label || ''
  return schedTime.value ? label + ' ' + schedTime.value : label
})
const schedCronHint = computed(() => schedPeriod.value === 'custom'
  ? '分 时 日 月 周 · 建议 ' + (cur.value ? cur.value.periodic_default || '—' : '—')
  : '由上面的周期与时刻生成；直接改这里也行，芯片会跟着认')
/* 🆕 批 3d（用户：「目前也没有指定时间区间的地方啊」）：计划的统计区间。
   🔴 它**同时**是期次文案与取数窗口（服务端 `_period_with_cron` + `range_window` 用同一对值）
   —— ⛔ 只写标题不改取数：那会做出"标题写着这一段、数是另一段"的报告，而屏上不报错。
   三态如实：都空 = 按周期推；填一半 / 起点晚于终点 ⇒ 明说（服务端也会 400，别让人等到点保存）。 */
const planRangeErr = computed(() => {
  const st = String(form.value.range_start || ''), en = String(form.value.range_end || '')
  if (!st && !en) return ''
  if (!st || !en) return '统计区间要成对填（现在只填了一头）。'
  if (st > en) return '统计起点晚于终点。'
  return ''
})
/* 卡片右上角那句：一眼看出"这段是钉死的还是跟着周期走"（⛔ 留空时别显示一段假日期）。 */
const planRangeText = computed(() => {
  if (planRangeErr.value) return '区间不完整'
  const st = String(form.value.range_start || ''), en = String(form.value.range_end || '')
  if (!st || !en) return '按运行周期自动推'
  return st + ' ~ ' + en
})
function clearPlanRange() {
  form.value.range_start = ''
  form.value.range_end = ''
}
/* 🔴 下次运行**永远不在这里推**（cron 推错一次就是"写着周一 9:00、实际跑的是别的点"，
   而这种错不会报错）：只有**编辑态且 cron 一个字都没改**时才敢用服务端算好的那个值。 */
const schedNextText = computed(() => {
  const cron = String(form.value.cron || '').trim()
  const p = asidePlan.value
  if (p && cron === String(p.cron || '').trim()) return nextFireText(p)
  return cron ? '保存后按「' + cron + '」由服务端计算' : '设置周期后由服务端计算'
})
/* 第四张卡的摘要：三件事（视觉 / 封面 / 失败提醒）先说结论，控件在下面。 */
const schedLook = computed(() => {
  const t = themes.value.find((x) => x.name === form.value.visual)
  const cover = form.value.cover === '1' ? '加封面'
    : (form.value.cover === '0' ? '不加封面' : '封面跟随模板')
  return (t ? t.label : '视觉跟随模板') + ' · ' + cover
    + (form.value.notify_on_failure === false ? ' · 失败不通知' : ' · 失败通知')
})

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

/* 🆕 批 C③：叙述口味三档。`key` 与后端 `report/narrative.py::TONES` 的**键**一一对应
   （`''` = 标准 ⇒ 只走红线，与加三档之前逐字节一致）。
   🔴 这里只写键 + 一句人话，⛔ 别把整段话术抄一份到前端：话术只有后端一份，
   抄一份之后改后端那句话，前端存下去的还是老说法，而两边都不报错。 */
const TONE_TIERS = [
  { key: '', label: '标准', desc: '按模板出厂措辞' },
  { key: '简明', label: '简明', desc: '只留结论与关键数' },
  { key: '详实', label: '详实', desc: '补口径、逐条展开' },
]

const form = ref({ name: '', cron: '', recipients: '', bindings: {}, visual: '', cover: '',
                   /* 🆕 轴 C：文件格式，三态 —— `''` = 跟随模板（⛔ 别回填成模板的值：
                      那样"跟随"就被焊死，模板以后改格式它也不跟了）。 */
                   format: '',
                   tone: '', notify_on_failure: true,
                   /* 🆕 批 B：两遍式叙述，三态 —— `''` = 跟随模板（⛔ 别回填成模板的值：
                      那样"跟随"就被焊死成一个具体值，模板以后改它也不跟了）。 */
                   two_pass: '' })
const editing = ref('')          // 正在编辑的计划 id；空 = 新建

/* 🆕 批 B：右辅栏的「下次运行」与那句提示。
   🔴 新建时服务端**还没算过**下次时间 ⇒ 只说"保存后按周期计算"，⛔ 在前端自己推 cron
   （推错一次就是"屏上写着周一 9:00、实际跑的是别的点"，而这种错不会报错）。
   编辑态读**这条计划自己**的 `next_fire_at`，停用 / 算不出来一律如实说（走 `nextFireText`）。 */
const asidePlan = computed(() => plans.value.find(p => p.id === editing.value) || null)
const asideNext = computed(() => {
  /* 🆕 第十轮：右栏与中栏周期卡**共用一套口径**（`schedNextText`）——
     两处各写一遍时，编辑态改了 cron 会出现"中栏说保存后重算、右栏还在报旧时间"。
     ⛔ 没设周期时也别再说"保存会被挡下"：上一行与底部操作条都已经说了。 */
  return schedNextText.value
})
/* 🆕 2026-10-31（用户提出，按其原型）：右栏两张只读卡。
   🔴 结构与中栏 ③ 同源（`activeSections`）—— ⛔ 不在这里另算一遍：
   两处各算一次，改 ③ 之后右边会悄悄停在旧结构上。 */
const structMetaText = computed(() => {
  if (struct.value) return '已改为自定义结构'
  return cur.value && cur.value.editable ? '模板自带 · 可编辑' : '出厂 · 不可编辑'
})
const isSlotBound = (heading, label) => _bindingNames(heading + '.' + label).length > 0
const boundNamesText = computed(() => {
  const names = []
  for (const r of slotRows.value) names.push(..._bindingNames(r.key))
  return names.length ? names.join('、') : '尚未绑定'
})
const cronSet = computed(() => !!String(form.value.cron || '').trim())
const cronText = computed(() => String(form.value.cron || '').trim() || '未设周期')
const allBound = computed(() => boundCount.value === slotRows.value.length)
const toneLabel = computed(() => {
  const hit = TONE_TIERS.find((t) => t.key === (form.value.tone || ''))
  return hit ? hit.label : '标准'
})
/* 🆕 2026-10-31（用户：「多了一块啊，最下面的去掉，只留下：下次运行 / 设置运行周期后自动运行」）：
   这里原本还有一条 `.rpt-railwarn` 警示条，现在**删掉**了 —— 它说的三句话底栏
   `.rpt-precheck` 逐字都有（`text` + `warn` 两个 span），于是同一句
   「设置运行周期后即可保存」在一屏上出现两次，看起来像两块不同的东西。
   ⛔ 别再往这张卡底部加提示：要加先看底栏是不是已经有了。
   留空槽位那句说明仍然在「绑定指标槽位」组的第一行（那里才是它管的地方）。 */

/* 🆕 2026-10-30（第三轮）：右栏那块"能不能保存"清单。
   🔴 `block` 只给**真会把保存打回来**的两件事：模板结构不合法、周期没填（服务端 400）。
   指标没绑满 / 收件人为 0 都是**合法状态**（报告里标注缺数据、没人收就不发信），
   ⇒ 只作提示，⛔ 跟阻断项一样亮红（那会把"选择"说成"故障"）。 */
const checkItems = computed(() => {
  const items = [{
    key: 'binds', name: '绑定指标', block: false,
    ok: boundCount.value > 0,
    value: boundCount.value + ' / ' + slotRows.value.length + ' 项',
  }]
  if (canPlan.value) {
    const cron = String(form.value.cron || '').trim()
    items.push({ key: 'cron', name: '运行周期', block: true, ok: !!cron, value: cron || '未设置' })
    items.push({
      key: 'rcpt', name: '收件人', block: false,
      ok: recipientCount.value > 0,
      value: recipientCount.value ? recipientCount.value + ' 位' : '未添加',
    })
  }
  items.push({
    key: 'struct', name: '模板结构', block: true,
    ok: !structErr.value,
    value: structErr.value ? '待修' : '正常',
  })
  return items
})
const checkBlocked = computed(() => checkItems.value.some((c) => c.block && !c.ok))

/* 🆕 2026-10-30（第八轮）：组标题的**完成度**。序号点与摘要药丸共用这一个来源 ——
   ⛔ 两处各算一遍，迟早一处绿一处灰，而屏上分不清哪个可信。
   🔴 只给**真会拦保存**的事上警示色：`warn` 只有「周期没填」与「结构待修」两种；
   指标没绑满 / 没设收件人都是**合法选择**（报告里标注缺数据 / 只发给自己）⇒ `idle`，
   ⛔ 画成红的等于把"选择"说成"故障"。 */
const bindsState = computed(() => {
  const total = slotRows.value.length
  return total && boundCount.value >= total ? 'done' : 'idle'
})
const schedState = computed(() => (
  !canPlan.value ? 'idle' : (String(form.value.cron || '').trim() ? 'done' : 'warn')
))
const structState = computed(() => (structErr.value ? 'warn' : 'done'))
/* 🆕 2026-10-31：④ 的状态恒为 `done` —— 口味永远有一个合法值（`''` = 标准），
   文风提示词那层下线后这里**没有**可失败的状态。⛔ 别把它画成 idle/warn：
   那是把"选择"说成"没配"/"故障"。 */
const promptState = computed(() => 'done')

/* 🆕 2026-10-30（第六轮）：右栏「还差什么」→ 中栏对应那一组的定位。
   🔴 三件事必须一起做，少一件这个动作就等于没发生：
   ① 把那一组**展开**（折叠着滚过去，滚到的是一个标题行）；
   ② 滚到**可视区**（容器是 `.rpt-pane`）；
   ③ 亮 1.6s 把视线钉住（滚过去但整屏长得一样时，人找不到刚才那一下是给谁亮的）。
   ⚠️ `data-g` 是给这里用的锚点（三组各一个），⛔ 别改成按序号 `nth-child`：
   ②③ 是 `v-if="canPlan"` 的，非管理员时序号会错位。 */
const JUMP_GROUP = { binds: 'binds', cron: 'sched', rcpt: 'sched', struct: 'struct' }
/* 🆕 第十轮：② 组现在是**三张平铺卡** ⇒ 滚到"这一组"还不够，得把**那一张卡**也点亮，
   否则滚过去看到的是三张卡横在那里，人还得自己找哪张是「周期」（等于没做定位）。
   与组级的 `flashKey` 分开：卡片亮的是自己那颗，⛔ 共用一个 ref 会让两张卡同时亮。 */
const JUMP_ROW = { cron: 'cron', rcpt: 'rcpt' }
const jumpRow = ref('')
let jumpRowTimer = 0
const flashKey = ref('')
let flashTimer = 0
function jumpTo(key) {
  const g = JUMP_GROUP[key]
  if (!g) return
  openGroups.value = { ...openGroups.value, [g]: true }
  if (JUMP_ROW[key]) {
    jumpRow.value = JUMP_ROW[key]
    clearTimeout(jumpRowTimer)
    jumpRowTimer = setTimeout(() => { jumpRow.value = '' }, 1600)
  }
  nextTick(() => {
    const el = document.querySelector('[data-g="' + g + '"]')
    if (!el) return
    el.scrollIntoView({ block: 'start', behavior: 'smooth' })
    flashKey.value = g
    clearTimeout(flashTimer)
    flashTimer = setTimeout(() => { flashKey.value = '' }, 1600)
  })
}
/* 通过的行点了什么都不做（`jump` 类也不给）—— 一行可点、点了没反应，比不可点更像坏了。 */
/* 🆕 2026-10-31：摘要行 → 中栏定位。🔴 只有**没配好**的行可点（`ok` 为真时是普通文本）。 */
function onSumRow(key, ok) {
  if (ok) return
  jumpTo(key)
}
onBeforeUnmount(() => { clearTimeout(flashTimer); clearTimeout(gapTimer) })

/* 🆕 ④ 叙述层（2026-10-31 起只剩平台红线）。
   🔴 红线原文**由服务端给**（`GET /reports/narrative`）：前端写死一份 ⇒ 改了
   `report/narrative.py::REDLINE` 屏上还是旧的，而屏上正是用户学习它的地方。
   ⛔ 别把「文风提示词」那套 UI/状态接回来（用户：「这个口味就是文风」）。 */
const promptsRedline = ref('')
const promptsErr = ref('')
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

/* 🆕 2026-11-04：失败浮卡 3s 自动淡出（用户：「主动滑出 3s 主动淡出」）。
   🔴 到点是**清空 `err`**，⛔ 不是只把卡片藏起来：`err` 不清，再点一次同样的操作
   赋的还是同一句话 ⇒ `watch` 不触发、卡片**永远不再出现**（静默）。
   🔴 `smtpInErr` 那一类**不自动走**：它存在的意义是带人去配置，3s 后消失等于没给入口。
   ⚠️ 计时器必须随组件卸载清掉：切走这一屏后 3s 才触发就是改一个已卸载组件的状态。 */
let errTimer = null
watch(err, (v) => {
  if (errTimer) { clearTimeout(errTimer); errTimer = null }
  if (!v || smtpInErr.value) return
  errTimer = setTimeout(() => { err.value = ''; errTimer = null }, 3000)
})
onBeforeUnmount(() => { if (errTimer) clearTimeout(errTimer) })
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
/* 🔴 键必须带**空间 + 用户**（v1 是单单一份，谁都能读到谁的）：
   草稿里装的是绑定、收件人、计划名 —— 换个空间登录还看到上一个空间的填写，
   等于把 A 空间的指标名绑进 B 空间的计划，而屏上一切正常、保存也不报错。
   同一条纪律见 `stores/app.js` 的 `agent.filesSeen`（那里连用户名一起进键）。
   ⚠️ 身份还没到时写 `?`（那一档只会在登录态的极短窗口里出现，不会串给别人）。 */
const DRAFT_SCOPE = (app.tenantId || '?') + '.' + (app.username || '?')
const DRAFT_KEY = 'octoever.report-draft.v2.' + DRAFT_SCOPE
/* v1 是**已经上线过**的旧键（不带身份）。⛔ 直接弃用 = 用户升级后昨天填的没了、
   屏上一句解释都没有。⇒ 读到就认一次，随即迁到 v2 并删掉旧的；
   ⚠️ 只在**身份已知**时迁（`?.?` 底下迁等于没迁，还会把别人那份留成孤儿）。 */
const DRAFT_LEGACY_KEY = 'octoever.report-draft.v1'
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
/* 🆕 批 3b：**计划级**输出形式，键 = `章节.槽位`（与绑定键同形）。
   🔴 与 `wizSlotMeta` 分开：它进覆盖的顶层 `slot_outputs`，**不带 `sections`**
   ⇒ 结构仍跟随模板。这样出厂模板上也能配「只出图」，而计划不会被固化。
   `''` / 缺键 = 跟随模板。 */
const planOutputs = ref({})
/* 🆕 2026-11-04：**计划级**图型，键 = `章节.槽位`（与 `planOutputs` 同形）。
   🔴 进覆盖的顶层 `slot_charts`，**不带 `sections`** ⇒ 计划不固化结构。
   没有它，换图型只能「改成自定义结构」⇒ 计划脱离出厂模板。 */
const planCharts = ref({})
/* 🆕 2026-11-05：**计划级**分组维度，键 = `章节.槽位`，值是维度数组。
   🔴 进覆盖的顶层 `slot_dims`，**不带 `sections`** ⇒ 计划仍跟随模板。
   用户原话：「这个 sql 没有选择着色的列…前端是不是应该让其选择好呢」——
   没有它，「这一格按哪一列分组」只能靠模板写死，或者是"改成自定义结构"
   （计划从此脱离出厂模板）。 */
const planDims = ref({})
/* 🆕 2026-11-04：**计划级**「哪些章允许画示意图」，值是章节标题数组。
   🔴 与 `struct` 互斥使用：有计划自己的结构时，`diagram` 写在章节对象上；
   只有**跟随模板**（`struct === null`）时才走顶层 `diagram_sections`
   —— 出厂模板只读，没有这条路就只能在"固化结构"与"没有示意图"之间二选一。 */
const planDiagrams = ref([])

function _normSections(list, key) {
  const out = []
  for (const s of Array.isArray(list) ? list : []) {
    if (!s || typeof s !== 'object') continue
    out.push({
      heading: String(s.heading || ''),
      narrative: !!s.narrative,
      narrative_hint: String(s.narrative_hint || ''),
      // 🆕 2026-11-04：漏读 ⇒ 一存就静默关掉示意图（与 narrative 同一条纪律）。
      diagram: !!s.diagram,
      slots: (Array.isArray(s[key]) ? s[key] : []).map(x => String(x || '')),
      results: (Array.isArray(s.results) ? s.results : []).map(x => String(x || '')),
    })
  }
  return out
}

function draftClear() {
  try {
    localStorage.removeItem(DRAFT_KEY)
    localStorage.removeItem(DRAFT_LEGACY_KEY)
  } catch (e) { /* 见上 */ }
  draftRestored.value = false
}

function draftLoad() {
  try {
    let raw = localStorage.getItem(DRAFT_KEY)
    if (!raw) {
      /* 老键那一份**认一次就搬走**：搬到当前身份名下再删旧的。
         ⚠️ 身份未知（`?`）时只读不搬 —— 搬进 `?.?` 等于把这份锁死给第一个进来的人。 */
      const old = localStorage.getItem(DRAFT_LEGACY_KEY)
      if (old) {
        if (DRAFT_SCOPE.indexOf('?') < 0) {
          try {
            localStorage.setItem(DRAFT_KEY, old)
            localStorage.removeItem(DRAFT_LEGACY_KEY)
            raw = old
          } catch (e) { raw = old }
        } else {
          raw = old
        }
      }
    }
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
    /* 🆕 批 3b：计划级输出形式。坏形状 ⇒ 当没有草稿（与上面同一条）。 */
    if (d.outputs !== undefined && d.outputs !== null
        && (typeof d.outputs !== 'object' || Array.isArray(d.outputs))) return null
    /* 🆕 2026-11-04：计划级图型。坏形状 ⇒ 当没有草稿（与上面同一条）。 */
    if (d.charts !== undefined && d.charts !== null
        && (typeof d.charts !== 'object' || Array.isArray(d.charts))) return null
    /* 🆕 2026-11-04：跟随模板时勾的示意图章节（数组）。坏形状 ⇒ 当没有草稿。 */
    if (d.diagrams !== undefined && d.diagrams !== null && !Array.isArray(d.diagrams)) return null
    if (typeof d.at === 'number' && Date.now() - d.at > DRAFT_TTL_MS) {
      localStorage.removeItem(DRAFT_KEY)
      return null
    }
    return d
  } catch (e) { return null }   // 坏 JSON / 隐私模式读不到 ⇒ 当作没有草稿
}

/* 🔴 草稿记的是**用户改过的东西**，不是"页面打开过"。`loadTemplates()` 把 `picked`
   从 `''` 填成模板 id 同样会触发下面那条 deep watch —— 没有基线的话，每次进来都会写一份
   默认值草稿，下次进来横幅说「已恢复上次没保存的填写」，而人什么都没改过。
   ⇒ 只在与**最近一次落地态**（模板默认 / 已存计划 / 刚保存 / 刚恢复）不同时才写。
   `draftReady` 之前的写一律跳过：首屏 `loadAll()` 还没回来时，300ms 定时器看到的
   只是半成品，落下去就是一份假草稿。 */
let draftBase = ''
let draftReady = false
function draftSig() {
  return JSON.stringify([picked.value, editing.value || '', form.value, struct.value, wizSlotMeta.value, planOutputs.value, planCharts.value, planDims.value, planDiagrams.value])
}
function draftMarkClean() {
  draftBase = draftSig()
  draftReady = true
}

let draftTimer = null
function draftSave() {
  if (!picked.value || !draftReady) return
  clearTimeout(draftTimer)
  draftTimer = setTimeout(() => {
    // 与落地态逐字段相同 ⇒ 没有"没保存的填写"，⛔ 别落一份让人下次以为丢过东西的草稿
    if (draftSig() === draftBase) return
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify({
        picked: picked.value,
        editing: editing.value || '',
        form: form.value,
        // 🆕 B2：结构也是"填了一半"的一部分 —— 不存它，去配一轮 SMTP 回来
        // 自定义结构就没了（而改结构的成本比填绑定高得多）。
        struct: struct.value,
        slotMeta: wizSlotMeta.value,
        outputs: planOutputs.value,
        charts: planCharts.value,
        dims: planDims.value,
        diagrams: planDiagrams.value,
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
    // 🆕 轴 C：三态格式，只认字符串；不认识的值服务端会 400。
    format: typeof f.format === 'string' ? f.format : '',
    // 三态：`''` = 跟随模板（⛔ 别把草稿里的 false 变成显式"不要封面"）。
    // 草稿存的是下拉的字符串值，服务端回的是布尔/null —— 两种形状都要认。
    cover: (f.cover === '1' || f.cover === true) ? '1'
      : ((f.cover === '0' || f.cover === false) ? '0' : ''),
    /* 🔴🔴 这一处是**白名单重建**：上面每一项都写死，漏一个键的表现是"刷新后那个控件是空的"
       —— 下拉没有匹配项（用户报的「撰写方式刷新后为空」就是漏了 `two_pass`）、
       单选一个都没选中（`tone`）、勾选悄悄变未勾（`notify_on_failure`）。
       ⇒ 新增任何 `form` 键，**三处**（这里 / `pickTemplate` / `editPlan`）必须同时加
       （结构检查把它们三处的键集合钉成相等，`DF1`）。未知值一律回落默认值，⛔ 原样喂给控件。 */
    tone: typeof f.tone === 'string' ? f.tone : '',
    notify_on_failure: f.notify_on_failure !== false,
    two_pass: (f.two_pass === '1' || f.two_pass === '0') ? f.two_pass : '',
    // 🆕 批 3d：统计区间（`YYYY-MM-DD`，都空 = 按周期推）。三态由 `planRangeErr` 判，
    //     ⛔ 在这里折成"只留一头"：半截区间服务端会 400，草稿里原样留着让人看见更好改。
    range_start: String(f.range_start || ''),
    range_end: String(f.range_end || ''),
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
  planOutputs.value = _normOutputs(_draft.outputs)
  planCharts.value = _normCharts(_draft.charts)
  planDims.value = _normDims(_draft.dims)
  planDiagrams.value = _normDiagramSections(_draft.diagrams)
  draftRestored.value = true
}
watch([picked, editing, form, struct, wizSlotMeta, planOutputs, planCharts, planDims,
       planDiagrams], draftSave, { deep: true })

const cur = computed(() => templates.value.find(t => t.id === picked.value) || null)

/** 预览里的示意图源码 → 一个 mermaid 围栏的 HTML。
    🔴 `v-mermaid` 只认 `pre > code.language-mermaid`（对话屏那条渲染链的入口），
    所以这里必须拼成**围栏**再走 `renderMarkdown`（它自带 `<` 转义 + DOMPurify 两道），
    ⛔ 别手拼 innerHTML —— 源码是模型写的，按不可信输入处理。 */
function mmdHtml(src) {
  return renderMarkdown('```mermaid\n' + String(src || '') + '\n```')
}

/* 🔴 说明里可能带 Markdown 的 `**加粗**`（出厂模板曾经就是这么写的，已改；但服务端文字
   还可能有别的来源）。插值会把星号原样画出来（用户看到的就是两个星号），所以只**去标记**：
   ⛔ 别改成 `v-html` 渲染成 <b>：那段文字来自服务端，等于给自己开一条注入面。 */
const descText = computed(() => String((cur.value && cur.value.description) || '')
  .replace(/\*\*/g, ''))

/* 🆕 2026-10-31（用户提出）：卡片底部那排信息。
   ⚠️ 全部从**已有数据**算，⛔ 不新增请求、⛔ 不编时间：
   - `计划`：模板 id 对计划的 `report_id`（后端就叫这个名字，别改成 template_id）；
   - `最近使用`：这一份模板名下计划的 `last_run_at` **最大值**。一条计划都没有 ⇒
     如实说「还没有计划用过」；有计划但从没跑过 ⇒ 「有 N 条计划，都还没跑过」。
     ⛔ 别拿 `updated_at` 冒充"使用" —— 改个名字就会显得"刚用过"。 */
const tplPlans = computed(() => (plans.value || []).filter(p => p.report_id === picked.value))
const tplPlanCount = computed(() => tplPlans.value.length)
const tplLastUsedText = computed(() => {
  const times = tplPlans.value.map(p => p.last_run_at).filter(Boolean)
  if (!times.length) {
    return tplPlans.value.length ? '计划都还没跑过' : '还没有计划用过'
  }
  /* 后端给的是本地朴素 ISO 串 ⇒ 按字典序比即可拿到最新的那条（同格式定长）。 */
  const newest = times.slice().sort().pop()
  return relTime(newest) || newest
})

/* 版式档的中文名：与「导出」弹窗**同一份词表**（`EXP_LAYOUTS`），此处只做查表。
   ⚠️ `EXP_LAYOUTS` 声明在文件后半段 —— 函数在渲染时调用，那时早已初始化。 */
function layoutLabelOf(k) {
  const hit = EXP_LAYOUTS.find((o) => o.key === (k || 'plain'))
  return hit ? hit.label : (k || '通用版式')
}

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

/* ⚠️ 原先还有一个 `activeSectionsText`（给「章节」折叠用）。2026-10-31 用户要求
   把那一块整个删掉 —— 章节名与槽位在下面的①里本来就逐条列着，"再抄一遍"没有增量信息。 */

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

/* 🆕 2026-11-01：**模板自身**结构的合法性（保存前当场说，服务端同样会 400）。
   🔴 这里 ⛔ 不判"绑没绑指标"：绑定是**计划**上的事（`form.bindings`），
   模板只是骨架 —— 同一份模板可以被多份计划绑不同的指标。
   其余规则与服务端 `validate_registry` 对齐：≥1 章、标题非空且唯一、槽位名非空且章内唯一、
   整份至少有一个槽位（数据槽位或结果槽位）。 */
const tplStructErr = computed(() => {
  if (!tplStructOpen.value) return ''
  const list = tplStruct.value
  if (!list.length) return '至少要有一章'
  const hs = list.map(s => String(s.heading || '').trim())
  if (hs.some(h => !h)) return '章节标题不能为空'
  const dupH = hs.find((h, i) => hs.indexOf(h) !== i)
  if (dupH) return `章节标题重复：${dupH}`
  let total = 0
  for (const s of list) {
    const ls = (s.slots || []).map(x => String(x.label || '').trim())
    if (ls.some(x => !x)) return `「${s.heading}」里有空的槽位名`
    const dupL = ls.find((x, i) => ls.indexOf(x) !== i)
    if (dupL) return `「${s.heading}」里槽位名重复：${dupL}`
    total += ls.length + (s.results || []).length
  }
  if (!total) return '一个槽位都没有（只有叙述 = 不是报告，是文章）'
  return ''
})

const _renameFrom = { sec: null, old: '', slot: -1 }

/** 原始 `structure.sections` 里**槽位对象**除 `label` 外的其余键（维度/图/过滤…），
 *  按槽位名收集。⚠️ 同名槽位出现在多章时后者覆盖前者 —— 与 `wizSlotMeta`
 *  本来的键法一致（`overrideOf()` 也是按名字并回去的）。 */
function _slotMetaFromRaw(sections) {
  const out = {}
  for (const s of Array.isArray(sections) ? sections : []) {
    for (const x of (Array.isArray(s && s.slots) ? s.slots : [])) {
      if (!x || typeof x !== 'object' || !x.label) continue
      const meta = Object.assign({}, x)
      delete meta.label
      if (Object.keys(meta).length) out[String(x.label)] = meta
    }
  }
  return out
}

function editStructure() {
  /* 🔴 出厂模板/别人的模板：结构只读 —— ③ 那一支根本不渲染「改成自定义结构」，
     这里再挡一道，防止其它入口（两遍式开关、向导回填）绕过。 */
  if (!cur.value || !cur.value.editable) return
  /* 🔴 自定义模板优先取**原始差量** `structure`：材料化的 `sections` 只剩槽位名，
     向导/高级设置挂在槽位上的维度与图已经不在了 —— 从它起手再「存进这份模板」，
     等于把这些配置**静默清空**（与模板自身编辑器 `openTplStruct()` 同一条红线）。
     出厂模板没有可写的 structure，仍按材料化结果起手。 */
  const raw = cur.value.editable && cur.value.structure
    && Array.isArray(cur.value.structure.sections)
    ? cur.value.structure.sections : []
  if (raw.length) {
    struct.value = raw.map(s => ({
      heading: String(s.heading || ''),
      narrative: !!s.narrative,
      narrative_hint: String(s.narrative_hint || ''),
      diagram: !!s.diagram,
      slots: (Array.isArray(s.slots) ? s.slots : [])
        .map(x => String((x && typeof x === 'object') ? (x.label || '') : (x || '')))
        .filter(Boolean),
      results: (Array.isArray(s.results) ? s.results : []).map(x => String(x || '')),
    }))
    /* 槽位对象上的其余键原样挂在 `wizSlotMeta` 上：`overrideOf()` 会把它们
       并回槽位对象 —— 少了这一步，光保住名字照样会丢配置。 */
    wizSlotMeta.value = _slotMetaFromRaw(raw)
    /* 🆕 批 3b：`output` 从槽位对象搬进计划级映射（键 = 章节.槽位），
       ⛔ 不留在 `wizSlotMeta` 里 —— 否则 `overrideOf()` 会同时发两份。 */
    const outs = Object.assign({}, planOutputs.value)
    for (const s of raw) {
      for (const x of (Array.isArray(s && s.slots) ? s.slots : [])) {
        if (!x || typeof x !== 'object' || !x.output) continue
        const val = String(x.output).trim().toLowerCase()
        if (val === 'both' || val === 'chart' || val === 'table') {
          outs[String(s.heading || '') + '.' + String(x.label || '')] = val
        }
      }
    }
    planOutputs.value = outs
    for (const k of Object.keys(wizSlotMeta.value)) {
      delete wizSlotMeta.value[k].output
      if (!Object.keys(wizSlotMeta.value[k]).length) delete wizSlotMeta.value[k]
    }
  } else {
    struct.value = factorySections(cur.value)
  }
}

function resetStructure() {
  // ⚠️ 绑定键不会跟着还原：对不上的键在报告里表现为「该槽位未绑定指标」，
  //    是**看得见**的缺口（⛔ 不静默拿别的值顶上，也不静默删数据）。
  struct.value = null
  // 向导给的维度/图是挂在**槽位名**上的；回出厂结构之后那些名字已经不在了，
  // 留着只会在下次同名槽位出现时"复活"一段谁也说不清来历的图配置。
  wizSlotMeta.value = {}
  // 🆕 批 3b：输出形式同理（键 = 章节.槽位）。
  planOutputs.value = {}
  // 🆕 2026-11-04：计划级图型同理。
  planCharts.value = {}
  // 🆕 2026-11-05：计划级分组维度同理（键 = 章节.槽位；旧名字存回去就是 400）。
  planDims.value = {}
  // 🆕 2026-11-04：跟随模板时的示意图名单同理（名字已经不在了）。
  planDiagrams.value = []
}

function addSection() {
  if (!struct.value) editStructure()
  if (!struct.value || struct.value.length >= 20) return
  struct.value.push({ heading: '新章节', narrative: false, narrative_hint: '',
                      diagram: false, slots: [], results: [] })
}

function removeSection(i) {
  if (!struct.value || struct.value.length <= 1) return
  /* 🆕 批 3b：这一章的输出键跟着走（留着就是保存时 400「槽位不存在」）。 */
  const sec = struct.value[i]
  for (const lb of (sec && Array.isArray(sec.slots) ? sec.slots : [])) {
    delete planOutputs.value[sec.heading + '.' + String(lb)]
    delete planCharts.value[sec.heading + '.' + String(lb)]
  }
  planOutputs.value = Object.assign({}, planOutputs.value)
  planCharts.value = Object.assign({}, planCharts.value)
  struct.value.splice(i, 1)
}

function addSlot(sec) { sec.slots.push('新槽位') }
function removeSlot(sec, i) {
  /* 槽位没了 ⇒ 它的草稿也一起扔（留着的话，将来同名槽位再加回来，
     草稿会**凭空重现**上一份没落盘的输入）。 */
  const key = sec.heading + '.' + String(sec.slots[i] || '')
  delete drafts[key]
  if (Object.prototype.hasOwnProperty.call(planOutputs.value, key)) {
    const next = Object.assign({}, planOutputs.value)
    delete next[key]
    planOutputs.value = next
  }
  // 🆕 2026-11-04：图型键同理（留着就是保存时 400「槽位不存在」）。
  if (Object.prototype.hasOwnProperty.call(planCharts.value, key)) {
    const next = Object.assign({}, planCharts.value)
    delete next[key]
    planCharts.value = next
  }
  // 🆕 2026-11-05：分组维度键同理（同上：存回去就是 400）。
  if (Object.prototype.hasOwnProperty.call(planDims.value, key)) {
    const next = Object.assign({}, planDims.value)
    delete next[key]
    planDims.value = next
  }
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

/** 槽位改名 ⇒ 挂在旧名下的维度/图跟着搬（⛔ 留旧键 = 存回去时新名字变"干净槽位"）。 */
function _moveSlotMeta(from, to) {
  if (!from || !to || from === to) return
  const m = wizSlotMeta.value
  if (!Object.prototype.hasOwnProperty.call(m, from)) return
  m[to] = m[from]
  delete m[from]
}

/** 🆕 批 3b：输出形式的键也是 `章节.槽位` ⇒ 改名必须一起搬。 */
function _moveOutput(from, to) {
  if (!from || !to || from === to) return
  const m = planOutputs.value
  if (!Object.prototype.hasOwnProperty.call(m, from)) return
  const next = Object.assign({}, m)
  next[to] = next[from]
  delete next[from]
  planOutputs.value = next
}

/** 🆕 2026-11-04：计划级图型的键同样是 `章节.槽位` ⇒ 改名必须一起搬。 */
function _moveChart(from, to) {
  if (!from || !to || from === to) return
  const m = planCharts.value
  if (!Object.prototype.hasOwnProperty.call(m, from)) return
  const next = Object.assign({}, m)
  next[to] = next[from]
  delete next[from]
  planCharts.value = next
}

/** 🆕 2026-11-05：计划级分组维度的键同样是 `章节.槽位` ⇒ 改名必须一起搬
 *  （⛔ 不搬 = 存回去 400「槽位不存在」，而屏上还显示着选好的那一列）。 */
function _moveDim(from, to) {
  if (!from || !to || from === to) return
  const m = planDims.value
  if (!Object.prototype.hasOwnProperty.call(m, from)) return
  const next = Object.assign({}, m)
  next[to] = next[from]
  delete next[from]
  planDims.value = next
}

/** 🆕 2026-11-04：章节标题数组的形状闸（草稿 / 后端回包都用它）。 */
function _normDiagramSections(raw) {
  const out = []
  for (const x of Array.isArray(raw) ? raw : []) {
    const h = String(x || '').trim()
    if (h && !out.includes(h)) out.push(h)
  }
  return out
}

/** 勾/取消「这一章允许画示意图」。🔴 换新数组，⛔ 原地 push/splice —— 后者不触发草稿 watch。 */
function togglePlanDiagram(heading, on) {
  const h = String(heading || '').trim()
  if (!h) return
  const rest = planDiagrams.value.filter(x => x !== h)
  planDiagrams.value = on ? rest.concat([h]) : rest
}

/** 🆕 2026-11-04：标题改名 ⇒ 计划级的示意图名单跟着搬（⛔ 留旧名 = 存回去 400）。 */
function _moveDiagram(from, to) {
  if (!from || !to || from === to) return
  if (!planDiagrams.value.includes(from)) return
  planDiagrams.value = planDiagrams.value.map(x => (x === from ? to : x))
}

function onHeadingFocus(sec) { _renameFrom.sec = sec; _renameFrom.old = sec.heading }
function onHeadingChange(sec) {
  if (_renameFrom.sec !== sec) return
  const old = String(_renameFrom.old || '')
  _renameFrom.old = sec.heading
  for (const lb of sec.slots) {
    _moveBinding(old + '.' + lb, sec.heading + '.' + lb)
    _moveOutput(old + '.' + lb, sec.heading + '.' + lb)
    _moveChart(old + '.' + lb, sec.heading + '.' + lb)
    _moveDim(old + '.' + lb, sec.heading + '.' + lb)
  }
  _moveDiagram(old, sec.heading)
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
  _moveSlotMeta(old, sec.slots[i])
  _moveOutput(sec.heading + '.' + old, sec.heading + '.' + sec.slots[i])
  _moveChart(sec.heading + '.' + old, sec.heading + '.' + sec.slots[i])
  _moveDim(sec.heading + '.' + old, sec.heading + '.' + sec.slots[i])
}

/** 送后端的覆盖结构。`null` = 没改过（⛔ 别送 `{sections: 出厂结构}`：
 *  那样平台以后改出厂结构，这条计划还会钉着今天这份旧结构）。 */
function overrideOf() {
  const outs = planOutputs.value
  const hasOut = Object.keys(outs).length > 0
  const charts = planCharts.value
  const hasChart = Object.keys(charts).length > 0
  const dims = planDims.value
  const hasDims = Object.keys(dims).length > 0
  const hasDiag = planDiagrams.value.length > 0
  /* 🆕 批 3b：只改输出 ⇒ 只发 `slot_outputs`，**不带 `sections`**
     ⇒ 计划不固化结构（模板以后改章节仍然跟着变）。
     🆕 2026-11-04：只改图型 / 只勾示意图同理（顶层键，⛔ 不固化结构）。 */
  if (!struct.value && !hasOut && !hasChart && !hasDims && !hasDiag) return null
  const ov = {}
  /* 🆕 批 B：两遍式开关跟着结构一起走。留空 = **不写这个键** ⇒ `apply_override`
     按模板继承（写 `false` 就等于把"跟随模板"焊成"关"）。
     ⚠️ 它只能在有结构时下发：服务端的覆盖格式里「只钉开关」不存在
     （`apply_override` 要求带 `sections`），所以 `onTwoPass` 会先固化结构。 */
  if (struct.value && form.value.two_pass !== '') {
    ov.enable_two_pass_narrative = form.value.two_pass === '1'
  }
  if (struct.value) {
    ov.sections = struct.value.map(s => ({
      heading: String(s.heading || '').trim(),
      narrative: !!s.narrative,
      ...(s.narrative_hint ? { narrative_hint: String(s.narrative_hint) } : {}),
      // 🆕 2026-11-04：结构里带了 `diagram` ⇒ 走下面 `if (hasDiag)` 的**互斥**分支。
      diagram: !!s.diagram,
      /* 🔴 槽位可以写成对象：向导给的**维度与图**就挂在这里（按槽位名）。
         只发 label 的话 `apply_override` 给的是"干净槽位" ⇒ 向导造的分项永远没图，
         而保存与生成都不报错（设计稿 §1 的第 3 条）。
         🆕 批 3b：`output` **不在这里发** —— 它统一走顶层 `slot_outputs`
         （只改输出的计划不带 `sections`，也就不会把结构固化下来）。 */
      slots: s.slots.map(x => String(x || '').trim()).filter(Boolean).map(lb => {
        const meta = wizSlotMeta.value[lb]
        if (!meta) return lb
        const clean = Object.assign({}, meta)
        delete clean.output
        return Object.keys(clean).length ? { label: lb, ...clean } : lb
      }),
      results: s.results,
    }))
  }
  if (hasOut) ov.slot_outputs = Object.assign({}, outs)
  if (hasChart) ov.slot_charts = Object.assign({}, charts)
  /* 🆕 2026-11-05：分组维度同理走顶层，⛔ 不进 `sections` ——
     进结构就等于把计划固化，出厂模板以后改章节它就再也跟不上。 */
  if (hasDims) ov.slot_dims = Object.assign({}, dims)
  /* 🔴 **只在跟随模板时**发 `diagram_sections`：计划有自己的结构时，示意图开关
     已经写在每一章的 `diagram` 上；再发一份顶层集合就是两个真值，
     后一个（顶层）会**覆盖**前一个，而屏上两处勾选看起来各说各话。 */
  if (!struct.value && hasDiag) ov.diagram_sections = planDiagrams.value.slice()
  return ov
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
  /* 🆕 批 3b：只有 `slot_outputs` 的覆盖**没有** `sections` ⇒ 起止时间无处安放。
     ⛔ 别硬塞一个空 `sections`（服务端会 400「至少要有一章」，而用户只是填了个日期）；
     与"没有结构时起止时间被忽略"的历史行为保持一致。 */
  if (!ov || !r || !ov.sections) return ov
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
  /* 🆕 2026-10-31 第二轮（用户：「现在这个无法选择有问题」）：
     出厂模板上**也允许拨** —— 固化的是**这份计划自己的快照**（计划级分叉），
     ⛔ 不动平台模板；下面那行当场说明「模板以后改章节不再跟随它」。
     ③ 的「模板结构」编辑仍然只读（`editStructure()` 的守卫不动）。 */
  if (!cur.value) return
  if (form.value.two_pass === '') {
    /* 拨回「跟随模板」：出厂模板的 ③ 只读 ⇒ 这份快照只可能是上一次拨开关留下的。
       留着就是「屏上写跟随、实际已分叉」，而保存与生成都不报错。 */
    if (!cur.value.editable && struct.value) {
      struct.value = null
      wizSlotMeta.value = {}
      note.value = '已拨回「跟随模板」，这份计划不再固化结构。'
    }
    return
  }
  if (!struct.value) {
    if (cur.value.editable) editStructure()
    else struct.value = factorySections(cur.value)
  }
  if (!struct.value) return
  note.value = '撰写方式只存在于「这份计划自己的结构」上，已顺带把结构固化下来（模板以后改章节，这份计划不再跟随）。'
}

/* 🆕 2026-10-31（用户：「哪些属于必选的都应该标注出来」）：
   模板下发的 `sections[].required` 与 `metrics` 同序等长 ⇒ 拼回 `章节.槽位 → 必选?`。
   ⚠️ 用 `=== true / === false` 判，**缺键不落进这张表** —— 用户自己加的槽位、
   老后端没有这个字段时，"不知道"不能冒充"不是必选"（界面就不出那颗标）。 */
const requiredSlotMap = computed(() => {
  const map = {}
  const secs = (cur.value && cur.value.sections) || []
  for (const s of secs) {
    const labels = Array.isArray(s.metrics) ? s.metrics : []
    const reqs = Array.isArray(s.required) ? s.required : []
    labels.forEach((label, i) => {
      if (typeof reqs[i] === 'boolean') map[String(s.heading) + '.' + String(label)] = reqs[i]
    })
  }
  return map
})

/* 指标槽位 → 一行一个输入。键与后端同形：`章节.槽位`（`bindings` 的键）。 */
const slotRows = computed(() => {
  const out = []
  for (const sec of activeSections.value) {
    for (const label of sec.slots || []) {
      const key = sec.heading + '.' + label
      out.push({ key, heading: sec.heading, label, required: requiredSlotMap.value[key] })
    }
  }
  return out
})

/* 摘要行用的两个计数（折叠状态下一眼知道填到哪了）。 */
const boundCount = computed(() => slotRows.value.filter(
  (r) => _bindingNames(r.key).length > 0,
).length)
const recipientCount = computed(() => parseRecipients(form.value.recipients).length)

/* 🆕 2026-11-05（用户：「页面上标着必选，可没绑也能生成、一路不报错，只有生成出来的文档才说没绑」）：
   🔴 判定只看**模板自己标了必选**（`required === true`）且**一个指标都没绑**的槽位。
   「槽位留空合法」这条**不变**（报告里写「⚠️ 缺数据」）⇒ 这里**不阻断**：
   第一次点下面三颗动作按钮 = 展开 ① + 滚到第一处 + 呼吸红 + 页内说明；同一组缺口再点一次才放行。
   ⛔ 别把 `required !== true` 的槽位算进来（用户自己加的槽位、老后端缺键 ⇒ 不知道 ≠ 必选，
   见 `requiredSlotMap` 那条注释）。 */
const requiredGaps = computed(() => slotRows.value.filter(
  (r) => r.required === true && _bindingNames(r.key).length === 0,
))
/** 缺口指纹：绑定一改就变 ⇒ 上一轮的"已提示"自动失效（不用额外 watch）。 */
const gapSig = computed(() => requiredGaps.value.map((r) => r.key).join('|'))
const gapWarn = ref([])   // 正在呼吸红的槽位键
const gapArmed = ref('')  // 已经提示过的那一组缺口（同一组再点一次才放行）
let gapTimer = 0
const gapNames = computed(() => requiredGaps.value.map((r) => r.heading + ' · ' + r.label))
const gapNotice = computed(() => {
  if (!gapWarn.value.length || !requiredGaps.value.length) return ''
  return requiredGaps.value.length + ' 个必选槽位还空着：' + gapNames.value.join('、')
    + '。已在下面标红。确实要留空，就再点一次刚才那颗按钮 —— 报告里会写「⚠️ 缺数据」。'
})

/** 三颗动作按钮（先试一次 / 预览 / 保存为定期计划）的共用闸门。`false` ⇒ 这一次不执行。 */
function bindGuard() {
  if (!requiredGaps.value.length) { gapArmed.value = ''; return true }
  if (gapArmed.value === gapSig.value) return true
  gapArmed.value = gapSig.value
  gapWarn.value = requiredGaps.value.map((r) => r.key)
  openGroups.value = { ...openGroups.value, binds: true }
  clearTimeout(gapTimer)
  gapTimer = setTimeout(() => { gapWarn.value = []; gapArmed.value = '' }, 8000)
  /* 滚到**第一处**缺口（组级 `jumpTo` 只能滚到组标题，这里要直接看到那一行）。 */
  nextTick(() => {
    const el = document.querySelector('.rpt-bind.need')
    if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' })
  })
  return false
}

/* 🆕 批 A：操作栏上方的校验摘要。
   🔴 「槽位留空」**不是问题**（报告里写「⚠️ 缺数据」是合法结果）⇒ 只进摘要、不上红灯；
   会真正挡住保存的只有两件事：结构不合法（前端先拦）、周期没填（服务端 400）。 */
const precheck = computed(() => {
  /* 🆕 2026-10-30：文案从**工程口径**改成人话 ——
     「已绑定 0/2 个槽位」「保存会被服务端挡下」这两句暴露了内部结构，
     用户既不知道"槽位"是什么，也不知道"挡下"之后该做什么。 */
  const text = '已绑定 ' + boundCount.value + ' / ' + slotRows.value.length + ' 项指标'
    + (canPlan.value
      ? ' · ' + (String(form.value.cron || '').trim() ? '已设周期' : '未设周期')
        + ' · ' + recipientCount.value + ' 位收件人'
      : '')
  /* 🆕 2026-11-06（原型 `.warntext` / `.warntext.ok`）：三档不是三个文案，是**三种颜色语义** ——
     红 = 真会把保存打回来（结构不合法 / 没设周期）；
     黄 = 合法但会留下缺口（必选槽位空着 ⇒ 保存要连点两次，报告里那几节标「缺数据」）；
     绿 = 现在就能直接存。
     🔴 槽位留空是**合法结果**（见 `checkItems` 那条注释），⛔ 不能并进红档 ——
     把"选择"说成"故障"是这块提示最容易犯的错。 */
  if (structErr.value) return { text, warn: '模板结构待修（在 ③）', tone: 'bad' }
  if (canPlan.value && !String(form.value.cron || '').trim()) {
    return { text, warn: '设置运行周期后即可保存', tone: 'bad' }
  }
  if (requiredGaps.value.length) {
    return {
      text,
      warn: requiredGaps.value.length + ' 个必选槽位还空着 · 保存后这几节会标「缺数据」',
      tone: 'warn',
    }
  }
  /* 绿档也带一句**后果**（原型的句式）：只说"绑了几项"回答不了"点了保存会怎样"。 */
  return { text, warn: canPlan.value ? '保存后按周期自动运行' : '', tone: 'ok' }
})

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

/* ── 🆕 2026-11-01：绑定预检（「这条指标能不能挂到这个槽位」） ──────────────
   🔴 槽位的分组维度是**模板**给的、指标是**用户**挑的，两边互不相识。没有这一层，
   跨表维度 / SQL 型指标带分组 / 指标没有默认表 这几种，只能等报告生成后在正文里
   看到「⚠️ 缺数据」——那时用户已经在读一份错报告了。
   ⛔ 判定不在前端写第二份：`/reports/bindings/check` 复用取数那一份 `build_metric_sql`，
   这里只负责把 `reason` 念出来。 */
const slotDimsMap = computed(() => {
  const map = {}
  const secs = (cur.value && cur.value.sections) || []
  for (const s of secs) {
    const labels = Array.isArray(s.metrics) ? s.metrics : []
    const dims = Array.isArray(s.dims) ? s.dims : []
    labels.forEach((label, i) => {
      const key = String(s.heading) + '.' + String(label)
      const fromTpl = Array.isArray(dims[i]) ? dims[i].map(String) : []
      const meta = wizSlotMeta.value[label] || {}
      map[key] = Array.isArray(meta.dimensions) ? meta.dimensions.map(String) : fromTpl
    })
  }
  /* 🆕 2026-11-05：**计划级**维度盖在最上面。层级：计划覆盖 > 结构里的槽位对象
     > 模板槽位声明 —— 与后端 `_apply_slot_dims` 的施加顺序一致（它在
     `sections` 建好之后跑）。 */
  for (const [k, v] of Object.entries(planDims.value)) {
    if (Array.isArray(v) && v.length) map[k] = v.map(String)
  }
  return map
})
const slotDimsOf = (key) => slotDimsMap.value[key] || []

/** 🆕 2026-11-05：这个槽位**会不会尝试画图**（有效输出 ≠「只出表」）。
 *  跟随链与后端一致：计划覆盖 → 模板槽位声明 → 缺省「表 + 图」
 *  （`builder.py` 那句 `want_chart = output != "table"`）。 */
function slotWillChart(key) {
  const plan = planSlotOutput(key)
  if (plan !== '__inherit') return plan !== 'table'
  const k = String(key || '')
  const lb = k.slice(k.indexOf('.') + 1)
  return String(slotOutputs.value[lb] || '').toLowerCase() !== 'table'
}

/** 🆕 2026-11-05：各图型**到底缺哪一列**。用户原话：「如果无法出图的话，需要说明原因啊…
 *  比如现在这个 sql 没有选择着色的列」。一句"没有分组维度"说不清是哪一列，
 *  用户没法据此去补。⛔ 别再退回那种万金油文案。
 *  键集与 `SLOT_KIND_OPTIONS` 的取值一致（不在表里 ⇒ 走下面那句通用兜底）。 */
const KIND_DIM_NEEDS = {
  map: '地图靠一列区域名着色',
  heatmap: '热力图要两个分类列（横轴、纵轴各一列）',
  pie: '饼图要一列分类来切扇区',
  donut: '环形图要一列分类来切扇区',
  funnel: '漏斗图要一列分类来分段',
  bar: '柱状图要一列分类作横轴',
  hbar: '条形图要一列分类作纵轴',
  line: '折线图要一列时间或分类作横轴',
  area: '面积图要一列时间或分类作横轴',
  stack: '堆叠柱要一列分类作横轴',
  stack_pct: '百分比堆叠柱要一列分类作横轴',
  waterfall: '瀑布图要一列分类来分段',
  scatter: '散点图要两个数值列',
}

/** 这个槽位**生效**的图型：计划覆盖 → 模板声明 → 自动（`auto`）。
 *  🔴 判"缺哪一列"必须用它，⛔ 不能用 `planSlotKindOf`：跟随模板时它答"__inherit"，
 *  于是用户明明选了地图、提示却说"没有分组维度"（用户就是这么撞上的）。 */
function effSlotKind(key) {
  const v = planSlotKindOf(key)
  if (v && v !== '__inherit') return v
  const k = String(key || '')
  const lb = k.slice(k.indexOf('.') + 1)
  return String(slotChartTypes.value[lb] || '').toLowerCase() || 'auto'
}

/** 绑定在这一格的**那一个**指标（旁边还有别的就不算）。 */
function _oneMetricOf(key) {
  const names = _bindingNames(key)
  return names.length === 1 ? metricLookup(names[0]) : null
}

/** 这一格可选的分组列 = 指标自己声明的 `group_columns`。
 *  ⚠️ 不用"整张表的列"：维度会进 GROUP BY，随便选一列等于让报告按身份证号分组。 */
function dimOptionsOf(key) {
  const m = _oneMetricOf(key)
  return m && Array.isArray(m.group_columns) ? m.group_columns.map(String).filter(Boolean) : []
}

/** 这个槽位要几列分组（热力图两轴）。 */
function dimSlots(key) {
  return effSlotKind(key) === 'heatmap' ? 2 : 1
}

/** 能不能在这里当场补分组列。
 *  🔴 只给**恰好 1 个指标**：两个以上走指标对比图（按指标名分系列），加维度会把它
 *  变成"指标 × 维度"簇状图 —— 那是另一种图，不是用户要的。
 *  🔴 SQL 型指标的分组写死在 SQL 里（请求带维度会 400）⇒ 不给选择器，
 *  由 `chartHint` 如实说明"得改指标口径"，⛔ 别放一个选了必报错的下拉。
 *  🔴 已经有了生效维度（模板/结构给的）且计划级没动过 ⇒ 不给第二套控件。 */
function dimPickEligible(key) {
  if (!slotWillChart(key)) return false
  const kind = effSlotKind(key)
  if (kind === 'scatter') return false       // 散点要两个数值列，不是分组列
  const m = _oneMetricOf(key)
  if (!m) return false
  if (String(m.source_kind || '').toLowerCase() === 'sql') return false
  if (!dimOptionsOf(key).length) return false
  if (slotDimsOf(key).length
      && !Object.prototype.hasOwnProperty.call(planDims.value, key)) return false
  return true
}

/* 🆕 2026-11-05：**按这条指标真实返回的列**补图。
   用户原话：「我需要的不只是提示，最好是能基于拿到的数据、或者取出的列，是不是让用户
   进行选择对应可分组的列呢？是不是更为合理，在不改变业务sql的前提下」。

   🔴 关键前提：**不动业务 SQL**。做法是把已经取回来的那几列**映射成图的轴**
   （`slot_charts` 的显式列映射 + `auto:false`，运行时 `build_option` 直接用它们），
   而不是往 SQL 里塞 GROUP BY —— 后者对 SQL 型指标是会 400 的另一回事。

   ⚠️ 哪些列能当轴**不靠前端猜**：真跑一次 `/metrics/query`（与报告取数同一条实现，
   RLS / 脱敏 / 缓存都在），拿回来的 `columns` 就是答案。只跑**一次**、按槽位缓存。 */
const slotSample = ref({})          // key → {state:'loading'|'ok'|'error', columns, rows, error}

function sampleOf(key) {
  return slotSample.value[key] || null
}

/** 这一格计划级已经指定的列映射（在 `slot_charts` 的对象值里）。 */
function slotColPlanOf(key) {
  const v = planCharts.value[key]
  if (v && typeof v === 'object'
      && String(v.x || '').trim()
      && Array.isArray(v.series) && v.series.length) return v
  return null
}

/** 能不能在这里按结果集的列补图：**会画图 + 恰好 1 个指标 + 还没有可用的分组列**。
 *  🔴 已经有生效维度（模板/结构）的不给 —— 那是另一套（`dimPickEligible`）。 */
function colPickEligible(key) {
  if (!slotWillChart(key)) return false
  if (_bindingNames(key).length !== 1) return false
  if (slotDimsOf(key).length) return false
  if (!_oneMetricOf(key)) return false
  // 已经选过列 ⇒ 只有这次真取过样例才继续显示（否则整屏都是"已解决"的控件）。
  if (slotColPlanOf(key)) return !!sampleOf(key)
  return true
}

/** 把样例里的值判成"数值列 / 分类列"。空值不算证据；混了字符串就按分类列。 */
function sampleColsOf(key) {
  const s = sampleOf(key)
  if (!s || s.state !== 'ok') return []
  const rows = Array.isArray(s.rows) ? s.rows : []
  return (s.columns || []).map((name) => {
    const vals = rows.map(r => (Array.isArray(r) ? r[s.columns.indexOf(name)] : r[name]))
      .filter(v => v !== null && v !== undefined && String(v).trim() !== '')
    const numeric = vals.length > 0 && vals.every((v) => {
      const t = String(v).trim().replace(/,/g, '')
      return t !== '' && Number.isFinite(Number(t))
    })
    return { name: String(name), numeric }
  })
}

function slotColPickOf(key, field) {
  const spec = slotColPlanOf(key)
  if (!spec) return ''
  if (field === 'x') return String(spec.x || '')
  return String((spec.series && spec.series[0]) || '')
}

/** 把「分类列 / 数值列」写进这一格的图配置。
 *  🔴 写的是**计划级覆盖**（`slot_charts` 对象值），⛔ 不改模板、⛔ 不动结构。 */
function setSlotColPick(key, field, col) {
  if (!key) return
  const x = field === 'x' ? String(col || '').trim() : slotColPickOf(key, 'x')
  const y = field === 'y' ? String(col || '').trim() : slotColPickOf(key, 'y')
  if (!x || !y) return
  if (x === y) return                       // 同一列既当轴又当值 ⇒ 不是一张图
  applySlotColumns(key, x, y)
}

/** 真正落覆盖。图型必须是**具体**的一档（后端 `_clean_slot_chart`：给了列就必须给 type）。 */
function applySlotColumns(key, x, y) {
  let kind = effSlotKind(key)
  if (!kind || kind === 'auto') kind = 'bar'   // 没声明图型时给一档可改的默认（下面能换）
  const cfg = { type: kind, x, series: [y], auto: false }
  if (kind === 'map') {
    const mapKey = planSlotMapOf(key) || defaultMapKey()
    if (!mapKey) return                     // 没有地图包 ⇒ 不落一个注定画不出来的配置
    cfg.map = mapKey
  }
  planCharts.value = Object.assign({}, planCharts.value, { [key]: cfg })
}

/** 取一次数据（用户点了才取：这是真 SQL，不点就不该花钱）。 */
async function fetchSlotSample(key) {
  if (sampleOf(key) && sampleOf(key).state === 'loading') return
  const m = _oneMetricOf(key)
  if (!m) return
  slotSample.value = Object.assign({}, slotSample.value,
    { [key]: { state: 'loading', columns: [], rows: [], error: '' } })
  let data = null
  try {
    data = await app.queryMetricRows(m.id || m.name, { limit: 50 })
  } catch (e) {
    slotSample.value = Object.assign({}, slotSample.value,
      { [key]: { state: 'error', columns: [], rows: [], error: e.message || '取数失败' } })
    return
  }
  if (!data || data.executed === false) {
    const why = String((data && (data.error || (data.cost_guard && data.cost_guard.reason))) || '取数失败')
    slotSample.value = Object.assign({}, slotSample.value,
      { [key]: { state: 'error', columns: [], rows: [], error: why } })
    return
  }
  slotSample.value = Object.assign({}, slotSample.value,
    { [key]: { state: 'ok', columns: data.columns || [], rows: data.rows || [], error: '' } })
  // 有"一列分类 + 一列数值"就**先替用户选好**（用户上一轮的原话：「前端是不是应该让其选择好呢」），
  // 选错了下面两个下拉随时改。
  const cols = sampleColsOf(key)
  const text = cols.find(c => !c.numeric)
  const num = cols.find(c => c.numeric)
  if (text && num && text.name !== num.name) applySlotColumns(key, text.name, num.name)
  else if (num && !text) {
    // 只有数值列、没有分类列 ⇒ 画不出图，别静默落一个画不出来的配置
    slotSample.value = Object.assign({}, slotSample.value, {
      [key]: Object.assign({}, slotSample.value[key], {
        note: '这次取数没有返回可分组的列（只有数值列），要按区域或类别看，得先在指标口径里把那一列取出来。',
      }),
    })
  }
}

function planDimOf(key, i) {
  const v = planDims.value[key]
  return Array.isArray(v) ? String(v[i] || '') : ''
}

/** 选/清一列分组。🔴 选完**立刻复验**：这一列到底能不能跟这个指标一起分组，
 *  判定在服务端（`/reports/bindings/check` 与取数共用一份），⛔ 前端不自己猜。 */
function setPlanDimOf(key, i, col) {
  if (!key) return
  const list = (planDims.value[key] || []).slice()
  const val = String(col || '').trim()
  while (list.length <= i) list.push('')
  list[i] = val
  const clean = list.filter(Boolean)
  const next = Object.assign({}, planDims.value)
  if (clean.length) next[key] = clean
  else delete next[key]
  planDims.value = next
  checkBound(key)
}

/** 🆕 批 3b / 2026-11-05：这个槽位为什么画不出图 —— **说清缺的是哪一列**。
 *  只在「**会画图** + 绑了 1 个指标 + 没有分组维度」时说。
 *  🔴 **输出是「只出表」时一个字都不说**：用户压根没要图（用户原话：「这个槽位没有分组维度…
 *     再绑一个指标会按指标名做对比图。我也没有让他输出对比图啊，一直显示这段提示文本不合适吧」）。
 *  🔴 文案**⛔ 不劝"再绑一个指标做对比图"** —— 提示只陈述事实与降级结果，不推销备选方案。
 *  🔴 按**生效图型**说（`effSlotKind`），⛔ 不再用一句"没有分组维度"打发：
 *     地图缺的是区域名列、热力图缺的是两列、折线缺的是时间列，用户要据此去补。 */
function chartHint(key) {
  const n = _bindingNames(key).length
  if (!n || n !== 1 || !slotWillChart(key) || slotDimsOf(key).length) return ''
  if (slotColPlanOf(key)) return ''          // 已经从结果集里选好列了 ⇒ 不再是问题
  const kind = effSlotKind(key)
  const need = KIND_DIM_NEEDS[kind] || '图要一列分类（按它分组）'
  const m = _oneMetricOf(key)
  if (kind === 'scatter') {
    return `这个槽位画不出图：${need}，而现在只有一个指标、取数只得到一个数。`
      + '报告里会按表格显示。'
  }
  if (m && String(m.source_kind || '').toLowerCase() === 'sql') {
    // 🔴 不再说"这里改不了"：能改的**不是 SQL**，而是"用返回的哪一列当轴"。
    return `这个槽位画不出图：${need}，而这条指标的分组写在 SQL 里（这里不改它）。`
      + '点下面「取一次数据」，看看它真正返回的列 —— 有一列分类就能选它当轴画出来。'
  }
  if (dimPickEligible(key)) {
    return `这个槽位画不出图：${need}，现在取数只会得到一个总数。`
      + '在下面选一列分组，就能画出来。'
  }
  return `这个槽位画不出图：${need}，而这条指标没有登记可分组列，取数只会得到一个总数。`
    + '点下面「取一次数据」看看它实际返回了哪几列，能选就选一列当轴。'
}

const checkKey = (key, name) => key + '｜' + name
/** 已绑定指标的预检结果（`槽位｜指标名` → `{ok, reason}`）。读失败 ⇒ 空对象，
 *  ⛔ 不许把"没做的检查"画成"不可用"。 */
const bindChecks = ref({})
/** 选择面板那一次批量预检（按**维度组合**缓存：同一组维度下指标结论相同）。 */
const pickChecks = ref({})
const pickCheckSig = ref('')
const pickCache = new Map()

function slotIssue(key) {
  for (const name of _bindingNames(key)) {
    const hit = bindChecks.value[checkKey(key, name)]
    if (hit && hit.ok === false) return `${name}：${hit.reason}`
  }
  return ''
}

async function checkBound(key) {
  const names = _bindingNames(key)
  if (!names.length) {
    const next = { ...bindChecks.value }
    for (const k of Object.keys(next)) if (k.startsWith(key + '｜')) delete next[k]
    bindChecks.value = next
    return
  }
  try {
    const out = await app.checkReportBindings(
      names.map(n => ({ metric: n, dimensions: slotDimsOf(key) })))
    const next = { ...bindChecks.value }
    for (const k of Object.keys(next)) if (k.startsWith(key + '｜')) delete next[k]
    for (const r of (out.results || [])) next[checkKey(key, r.metric)] = r
    bindChecks.value = next
  } catch (e) { /* 预检读不到 ⇒ 不标；真问题仍会在生成时以缺口如实出现 */ }
}

async function checkAllBound() {
  bindChecks.value = {}
  for (const r of slotRows.value) {
    if (_bindingNames(r.key).length) checkBound(r.key)
  }
}

/** 打开选择面板时，把**当前槽位维度下**所有候选一次判完。 */
async function checkPickOptions(key) {
  const dims = slotDimsOf(key)
  const sig = JSON.stringify(dims)
  pickCheckSig.value = sig
  if (pickCache.has(sig)) { pickChecks.value = pickCache.get(sig); return }
  pickChecks.value = {}
  try {
    const out = await app.checkReportBindings(
      metricOptions.value.map(m => ({ metric: m.name, dimensions: dims })))
    const map = {}
    for (const r of (out.results || [])) map[r.metric] = r
    pickCache.set(sig, map)
    if (pickCheckSig.value === sig) pickChecks.value = map
  } catch (e) { /* 同 `checkBound`：读不到就不标 */ }
}
const pickBad = (m) => pickChecks.value[m.name] && pickChecks.value[m.name].ok === false

function metricLookup(value) {
  const v = String(value || '').trim()
  if (!v) return null
  return metrics.value.find(m => m.name === v || m.id === v) || null
}

/* 🆕 批 A：已绑定指标的「版本 / 责任人」小字 + 「口径」一行。
   🔴 两个字段是 `GET /metrics` 列表**本来就下发**的（`_LIST_FIELDS` 含 `owner` / `version` /
   `definition`）⇒ 这里不新增任何请求，也⛔ 不要改成"每个槽位再去查一次字典"。
   🔴 查不到（手打的名字 / 字典没读到）⇒ 返回空串：屏上既不写「—」也不写「未维护」，
   因为"没读到"和"没维护"是两件事（与本组件 `unchecked` 那一档同一条纪律）。 */
function metricMeta(value) {
  const m = metricLookup(value)
  if (!m) return ''
  const parts = []
  const ver = String(m.version == null ? '' : m.version).trim()
  const owner = String(m.owner || '').trim()
  if (ver) parts.push('版本 ' + ver)
  if (owner) parts.push(owner)
  return parts.join(' · ')
}
function _bindingDefs(key) {
  return _bindingNames(key)
    .map(n => String((metricLookup(n) || {}).definition || '').trim())
    .filter(Boolean)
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
  // 绑定变了就重判这一格（⛔ 只在选择面板里判：手打进来的名字也要能撞出原因）
  checkBound(key)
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

/* 🆕 批 B2：卡式候选面板。
   🔴 两条硬约束：① 必须 Teleport 到 body（`.rpt-view` 是滚动容器，挂在表单里会被裁）；
   ② 面板是 `position:fixed` ⇒ **滚动 / 缩放时必须重算位置**，否则滚一下它就"留在原地"。
   ⛔ 也别退回原生 `<datalist>`：弹层交给浏览器 ⇒ 样式与深色不受控，也带不出口径与版本。 */
const pickKey = ref('')            // 哪个槽位开着候选面板（空 = 都关着）
/* 🔴🔴 初值必须是 `-1`（= 一条都不高亮）。⛔ 别写成 `0`：
   面板一开就替用户选了第一行，看着像"只有这个可选"；而回车又会把它悄悄绑上去
   （用户 2026-10-31：「既出现下拉选项，又多出现个案件数量」「刷新之后还是在」）。 */
const pickIndex = ref(-1)          // 键盘高亮的那一条；`-1` = 没有
const pickPos = reactive({ top: 0, left: 0, width: 260, maxH: 300 })
let pickAnchor = null              // 面板锚定的那个输入框（DOM 元素，不是响应式的）

/* 候选：按草稿里的字过滤（名字 / id / 别名），**已经绑上的不再列**。
   🔴 上限 40 条：几百个指标全画出来，面板就成了一堵墙，反而更难选。 */
const pickOptions = computed(() => {
  const key = pickKey.value
  if (!key) return []
  const q = String(drafts[key] || '').trim().toLowerCase()
  const taken = _bindingNames(key)
  return metricOptions.value.filter((m) => {
    const name = String(m.name || '')
    if (!name || taken.includes(name)) return false
    if (!q) return true
    const alias = Array.isArray(m.aliases) ? m.aliases.join(' ') : String(m.aliases || '')
    return name.toLowerCase().includes(q) || String(m.id || '').toLowerCase().includes(q)
      || alias.toLowerCase().includes(q)
  }).slice(0, 40)
})

function placePicker() {
  const el = pickAnchor
  if (!el || !el.getBoundingClientRect) return
  const r = el.getBoundingClientRect()
  const vh = window.innerHeight || 800
  const vw = window.innerWidth || 1200
  const width = Math.max(240, Math.min(420, r.width))
  const below = vh - r.bottom - 8
  /* 🔴 下方空间不够且上方更宽裕 ⇒ 翻到输入框**上面**。不翻的话面板底边会落在视口外，
     `.rpt-view` 又不会替它滚（它是 fixed）⇒ 底部的候选永远点不到。 */
  const up = below < 200 && r.top > below
  const maxH = Math.max(120, Math.min(320, up ? r.top - 12 : below))
  pickPos.width = width
  pickPos.maxH = maxH
  pickPos.top = up ? Math.max(8, r.top - maxH - 6) : r.bottom + 6
  pickPos.left = Math.max(8, Math.min(r.left, vw - width - 8))
}

function openPicker(key, el) {
  if (!key) return
  if (el) pickAnchor = el
  pickKey.value = key
  // 槽位维度决定"哪些候选根本挂不上"；面板一开就判，⛔ 等用户选完再报错。
  checkPickOptions(key)
  /* 每次开面板 / 每次敲字都回到"没有高亮"：候选是随草稿过滤的，留着上一轮的
     高亮下标，回车就会绑到一条用户没看过的候选上。 */
  pickIndex.value = -1
  placePicker()
}
function closePicker() {
  pickKey.value = ''
  pickAnchor = null
}

/** 🆕 2026-10-30（第五轮）：清单项右侧的「选择指标」。
 *  🔴 它**不另开一套选择面板**，只是把焦点交给这一行的草稿框 —— 候选面板锚在输入框上
 *  （`placePicker` 要一个 `getBoundingClientRect`）。⛔ 也**不许**因此删掉输入框：
 *  字典读不到（`dictState === 'error'`）时，用户还得能手打名字。 */
function focusDraft(key) {
  const el = document.getElementById('rb-' + key)
  if (!el) return
  el.focus()
  openPicker(key, el)
}

function choosePick(m) {
  const key = pickKey.value
  if (!key || !m) return
  const names = _bindingNames(key)
  if (!names.includes(m.name)) setBinding(key, [...names, m.name])
  drafts[key] = ''
  closePicker()
}

/* 点面板外面关掉。⚠️ 必须放行 `.rpt-pick` 自己：候选在 body 下、不在输入框里，
   漏掉这一条就会"一点先关、选择丢失"（mousedown.prevent 只挡住了 blur）。 */
function onPickOutside(ev) {
  if (!pickKey.value) return
  const t = ev.target
  if (pickAnchor && (t === pickAnchor || pickAnchor.contains(t))) return
  if (t && t.closest && t.closest('.rpt-pick')) return
  closePicker()
}

watch(pickKey, (k) => {
  if (k) {
    window.addEventListener('scroll', placePicker, true)
    window.addEventListener('resize', placePicker)
    document.addEventListener('pointerdown', onPickOutside, true)
  } else {
    window.removeEventListener('scroll', placePicker, true)
    window.removeEventListener('resize', placePicker)
    document.removeEventListener('pointerdown', onPickOutside, true)
  }
})
onBeforeUnmount(closePicker)

function onBindBlur(key) {
  commitDraft(key)
  if (pickKey.value === key) closePicker()
}

/** 分隔符 / 回车 = 「落了这一颗」。
 *  ⚠️ `keydown` 发生在 `input` **之前** ⇒ 此刻草稿里还没有那个逗号；
 *  `preventDefault` 之后它永远不会被拼进值里（否则会落一颗空名字，键变成 `a,,b`）。 */
function onBindKey(ev, key) {
  const sep = [',', '，', ';', '；']
  const opts = pickOptions.value
  const open = pickKey.value === key && opts.length > 0
  if (open && (ev.key === 'ArrowDown' || ev.key === 'ArrowUp')) {
    ev.preventDefault()
    const n = opts.length
    const down = ev.key === 'ArrowDown'
    /* `-1`（无高亮）时：↓ 落到第一条、↑ 落到**最后**一条。⛔ 别用 `(i±1+n)%n` 硬套：
       `-1` 走 ↑ 会算成 `n-2`，跳过最后一条。 */
    if (pickIndex.value < 0) pickIndex.value = down ? 0 : n - 1
    else pickIndex.value = down ? (pickIndex.value + 1) % n : (pickIndex.value - 1 + n) % n
    return
  }
  if (ev.key === 'Escape') { closePicker(); return }
  if (ev.key === 'Enter' || sep.includes(ev.key)) {
    ev.preventDefault()
    /* 🔴 空草稿 + 面板开着：**只有用户真的高亮了某条**（`pickIndex >= 0`，靠 ↓↑ 或悬停）
       回车才绑它。没有高亮 ⇒ 只关面板，绝不替用户拿第一条
       （`|| opts[0]` 那个兜底就是「多出现个案件数量」的根源）。
       草稿里有字 ⇒ 照旧当"自由输入"落：字典里没有的名字也允许绑（会被标红）。 */
    if (ev.key === 'Enter' && open && !String(drafts[key] || '').trim()) {
      const picked = pickIndex.value
      /* ⚠️ 顺序不能倒：`choosePick` 读的是 `pickKey.value` 当槽位键，
         先 `closePicker()` 它就成了空操作（静默不绑）。 */
      if (picked >= 0 && opts[picked]) choosePick(opts[picked])
      else closePicker()
      return
    }
    commitDraft(key)
    closePicker()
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

function templateName(id) { return templateNameOf(templates.value, id) }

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

/* 🆕 批 A：计划页四张统计卡的数 —— 全部从 `GET /plans` 现算，⛔ 不新增请求。
   🔴 「上次失败」只数 `last_status === 'failed'`；`partial`（有槽位缺数据但整份出来了）
   是**另一档**，⛔ 不能并进来（并进来会让"失败"虚高，也让人以为整份没出来）。 */
const planStats = computed(() => {
  const list = plans.value || []
  const on = list.filter(p => p.enabled).length
  return {
    total: list.length,
    on,
    off: list.length - on,
    failed: list.filter(p => p.last_status === 'failed').length,
  }
})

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
  // 🆕 在 A 上点开的「另存 / 改名 / 删除武装」⛔ 跟着跑到 B 上 ——
  // 那时它填的是 A 的名字、武装的是 A 的删除键。
  saveAsOpen.value = false
  saveAsName.value = ''
  renameId.value = ''
  renameName.value = ''
  delArmedId.value = ''
  // 🆕 2026-11-01：模板结构编辑器同理 —— 开着的是上一份的章节，带过去会改错模板。
  tplStructOpen.value = false
  tplStruct.value = []
  tplMsg.value = ''
  // 向导给的槽位维度/图属于**上一份模板**的结构，换模板必须一起丢掉
  wizSlotMeta.value = {}
  // 🆕 批 3b：输出形式的键是"章节.槽位"，换模板后可能一个都对不上 ⇒ 一起清
  planOutputs.value = {}
  // 🆕 2026-11-04：计划级图型同理。
  planCharts.value = {}
  // 🆕 2026-11-05：计划级分组维度同理（换模板后旧槽位名一个都对不上）。
  planDims.value = {}
  // 预检结果认的是「上一份模板的槽位」⇒ 一起清（选择面板那份缓存按维度组合存，可留）
  bindChecks.value = {}
  pickChecks.value = {}
  draftRestored.value = false   // 主动换模板 = 放弃恢复出来的那份
  resetDrafts()
  // 换模板 = 换一套要填的东西 ⇒ 折叠组回到初始（只展开 ①）
  openGroups.value = { binds: true, sched: false, struct: false, prompt: false }
  jumpRow.value = ''   // 换模板 = 换任务：上一份点亮过的那张卡不能还亮着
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
    // 同样是"跟随这份模板"：格式显式设成 PDF 时，模板以后改格式也不该跟着变
    format: '',
    // 同一条理由：口味回到「标准」（⛔ 别把上一份的「简明」带进新计划）
    tone: '',
    // 失败通知是**这份计划**的偏好：换模板就当新计划，回到默认「开」
    // （新计划最需要它 —— 没人替你盯着头几次跑得成不成）。
    notify_on_failure: true,
    // 换模板 ⇒ 回到"跟随这份模板"的两遍式设定（⛔ 别把上一份的显式开关带过来）
    two_pass: '',
    // 🆕 批 3d：换模板 = 换一份新计划 ⇒ 上一份写死的统计区间⛔ 带过来
    // （那会让新计划每期都取旧计划那一段数，而屏上写着"每期都用"）。
    range_start: '',
    range_end: '',
  }
  // 换模板 = 上一份的草稿作废（存着的那份属于别的模板/计划，留着重进会张冠李戴）
  draftClear()
  draftMarkClean()
}

/* 🆕 2026-10-31（用户提出）：「右上角收起按钮其实是不需要的」——
   连同函数一起去掉（按钮没了还留着函数就是死代码）。右栏不再有"什么都不选"那一态：
   换模板走左栏（`pickTemplate` 里同样 `draftClear()`，放弃填写的语义没丢）。 */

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
    tplDomains.value = Array.isArray(tplOut.domains) ? tplOut.domains : []
    tplState.value = 'ok'
    /* 🆕 2026-10-30：**进屏默认选中第一份可用模板**（原型行为 `activeId = TEMPLATES[0].id`）。
       不选的时候右栏只剩一句「先选一份模板」，一屏 1122px 全是白的 —— 用户原话
       「你这现在算个啥」。列表本来就是有序的，"选哪份"有默认答案。
       🔴 只在**还没选**的时候补：用户上次选的那份还在列表里就⛔ 别动它（下面那条
       分支专门处理"那份没了"的情况）。
       ⚠️ 优先 `modules_ready` 的：先选中一份缺模块的，等于一进屏就撞一堵"不可用"的墙；
       全都缺模块时退回第一份 —— 列表本身已经把原因写在各行第二行了。 */
    if (!picked.value && templates.value.length) {
      picked.value = (templates.value.find(t => t.modules_ready) || templates.value[0]).id
    }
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
  delArmedId.value = ''
  tplMsg.value = ''
  saveAsName.value = (cur.value ? cur.value.name : '') + '（我的）'
  saveAsOpen.value = true
}
/** 🆕 2026-11-01：**这一行**能不能改名/删除 —— 与 `canEditTpl` 同一套判据
 *  （管理员 或 这份是我建的），只是它对**任意一行**求值，⛔ 不绑当前选中项。 */
function canEditRow(t) {
  if (!t) return false
  return !!(t.editable && (canPlan.value || t.mine))
}
/** 双击行名开始改名。先把这一份选中（否则输入框开在一行、右栏还是上一份）。
 *  🔴 输入框渲染出来之后要**当场聚焦并全选**：双击的目的就是"直接改"，
 *  还让用户再点一下输入框等于双击只做了一半。 */
async function startRowRename(t) {
  if (!canEditRow(t) || tplBusy.value) return
  delArmedId.value = ''
  tplMsg.value = ''
  if (picked.value !== t.id) pickTemplate(t)
  renameId.value = t.id
  renameName.value = t.name || ''
  await nextTick()
  const el = renameInputEl.value
  if (el) { el.focus(); el.select() }
}
function cancelRowRename() { renameId.value = ''; renameName.value = '' }

/** 只改名字（服务端 `PUT /templates/{id}` 支持只发 `name`）。
 *  🔴 改完必须**重读列表**：左栏那行、计划下拉、`report_runs` 的回指都按 id 走，
 *  但屏上显示的是列表里的 `name` —— 不重读就会"改完了还叫旧名字"。 */
async function doRename() {
  const id = renameId.value
  const t = templates.value.find((x) => x.id === id)
  if (!id || !t || tplBusy.value) return
  const name = String(renameName.value || '').trim()
  if (!name) { tplMsg.value = '名字不能为空'; return }
  if (name === t.name) { cancelRowRename(); return }
  tplBusy.value = true
  tplMsg.value = ''
  try {
    await app.updateReportTemplate(id, { name })
    renameId.value = ''
    renameName.value = ''
    await loadTemplates()
    tplMsg.value = `已改名为「${name}」。引用它的计划不受影响。`
  } catch (e) {
    /* 重名 / 与出厂同名 / 太长 —— 服务端 400 的原因原样给人看。 */
    tplMsg.value = (e && e.message) || '改名失败'
  } finally {
    tplBusy.value = false
  }
}
function cancelSaveAs() { saveAsOpen.value = false; saveAsName.value = '' }

/* 🆕 2026-11-01：从零新建一份模板（所有登录用户）。
   🔴 开局的章节必须**自带一个槽位**：服务端 `validate_registry` 拒"一个数据槽位都没有"，
   而新建那一刻用户还没机会加槽位 —— 不给默认值的话，保存会直接 400。 */
function openNewTpl() {
  delArmedId.value = ''
  tplMsg.value = ''
  newTplName.value = ''
  newTplOpen.value = true
}
function cancelNewTpl() {
  newTplOpen.value = false
  newTplName.value = ''
}

async function createBlankTemplate() {
  if (tplBusy.value) return
  const name = String(newTplName.value || '').trim()
  if (!name) { tplMsg.value = '模板名字不能为空'; return }
  tplBusy.value = true
  tplMsg.value = ''
  try {
    /* 结构给一份**能跑的骨架**（本仓的报告必须有槽位才算报告）：
       总览带一个「核心指标」槽位，结论是纯叙述章。用户可以随手改成自己的样子。 */
    const structure = {
      title_template: name + '（{period}）',
      sections: [
        { heading: '总览', narrative: true, narrative_hint: '', slots: ['核心指标'] },
        { heading: '结论', narrative: true, narrative_hint: '', slots: [] },
      ],
    }
    const out = await app.createReportTemplate('', name, structure)
    newTplOpen.value = false
    newTplName.value = ''
    await loadTemplates()
    /* 🔴 建完直接切到这一份：不切的话屏幕上几乎没变化，用户会以为没建成。
       ⚠️ 必须拿刷新后列表里那一行（`pickTemplate` 要读 `periodic_default` 等字段）。 */
    const fresh = out && out.id ? templates.value.find(t => t.id === out.id) : null
    if (fresh) {
      pickTemplate(fresh)
      note.value = canPlan.value
        ? `已新建「${fresh.name}」，接着去右侧「模板结构」改章节，改完点「存进这份模板」。`
        : `已新建「${fresh.name}」，接着在右侧「编辑模板结构」里改章节。`
    }
  } catch (e) {
    /* 服务端 400 的原因（重名 / 与出厂同名 / 配额）原样给人看。 */
    tplMsg.value = (e && e.message) || '新建失败'
  } finally {
    tplBusy.value = false
  }
}

/* 🆕 批 2：每个槽位的**图型**。十二档 + 「自动」+「跟随模板」。
   🔴 `auto` 与「跟随模板」必须分开：前者写进槽位（`{auto:true}`，按数据形状挑），
   后者**删掉** `chart` 键、让基础模板的类型生效 —— 合成一档的话，选中「自动」
   会静默继承出一个饼图（用户以为自己在挑形状）。 */
const SLOT_KIND_OPTIONS = [
  { value: 'bar', label: '柱状图' },
  { value: 'hbar', label: '横向条形图' },
  { value: 'line', label: '折线图' },
  { value: 'area', label: '面积图' },
  { value: 'stack', label: '堆叠柱状图' },
  { value: 'stack_pct', label: '百分比堆叠柱' },
  { value: 'pie', label: '饼图' },
  { value: 'donut', label: '环形图' },
  { value: 'funnel', label: '漏斗图' },
  { value: 'heatmap', label: '热力图' },
  { value: 'waterfall', label: '瀑布图' },
  { value: 'scatter', label: '散点图' },
  { value: 'map', label: '地图' },
]
const SLOT_KIND_LABELS = Object.fromEntries(SLOT_KIND_OPTIONS.map(o => [o.value, o.label]))
/* 下拉的取值：`__inherit` = 跟随；`auto` = 按数据形状；其余 = 具体图型。 */
function slotKindValue(chart) {
  if (!chart || typeof chart !== 'object') return '__inherit'
  const t = String(chart.type || '').trim().toLowerCase()
  return t || 'auto'
}
function slotKindLabel(kind) {
  const t = String(kind || '').trim().toLowerCase()
  return SLOT_KIND_LABELS[t] || ''
}

/* 🆕 2026-11-05：每档图型的**数据前提**。⛔ 只写"要几列、什么符号"，⛔ 不写"该画什么" ——
   后者是业务判断，交给用户 / 模型。措辞与后端 `chart_spec` 的拒绝原因同义（不是新口径）：
   热力图要**两个**分类列、散点要**恰好两列**数值、瀑布要**带正负号**的逐行增减。
   🔴 这张表与 `SLOT_KIND_OPTIONS` **同键集**（结构检查盯着）：少一档 ⇒ 用户选到那档时
   屏上什么都没有，而保存 / 出件都成功 —— 等到试跑才看见「图表没画出来」。 */
const SLOT_KIND_HINTS = {
  bar: '需要 1 个分类列 + 1~4 个数值列',
  hbar: '需要 1 个分类列 + 1~4 个数值列（类别在纵轴，长名字更好读）',
  line: '需要 1 个分类列（通常是时间）+ 1~4 个数值列',
  area: '需要 1 个分类列（通常是时间）+ 1~4 个数值列',
  stack: '需要 1 个分类列 + 1~4 个数值列（多列叠成一摞）',
  stack_pct: '需要 1 个分类列 + 1~4 个非负数值列（按每行合计换算成占比）',
  pie: '需要 1 个分类列 + 1 个非负数值列',
  donut: '需要 1 个分类列 + 1 个非负数值列',
  funnel: '需要 1 个分类列 + 1 个非负数值列（行序就是阶段顺序）',
  heatmap: '需要 2 个分类列（横轴 + 纵轴）+ 1 个数值列，同一格只能有一个数',
  waterfall: '需要 1 个分类列 + 1 个带正负号的数值列（逐行增减，末位合计自动算）',
  scatter: '需要 1 个标签列 + 恰好 2 个数值列（依次作 x、y）',
  map: '需要 1 个区域名列 + 1 个数值列（区域名要和地图包里的名字对得上），并选择地图包',
}
/* `auto` 没有固定前提 —— 它按结果集形状挑，所以要说的恰恰是"别问我要几列"。 */
const AUTO_KIND_HINT = '按结果集形状挑：时间轴 → 折线，可加总的构成 → 饼图，其余 → 柱状'
/** 下拉当前值 → 那一行灰字提示；`__inherit` 返回空串（跟随时看模板本身的档）。 */
function slotKindHint(kind) {
  const t = String(kind || '').trim().toLowerCase()
  if (t === '__inherit') return ''
  if (t === 'auto') return AUTO_KIND_HINT
  return SLOT_KIND_HINTS[t] || ''
}
/** 下拉 → `chart` 对象；`null` = 删掉这个键（跟随模板）。 */
function slotKindChart(chart, value) {
  if (value === '__inherit') return null
  const out = Object.assign({}, chart || {})
  if (value === 'auto') delete out.type
  else out.type = value
  if (value === 'map') {
    /* 🔴 地图必须带包键（服务端保存时就会 400）。换过来时若还没选过，
       默认第一个已装包；一个包都没装则留空，由屏上的原因说明拦一下。 */
    out.map = String(out.map || defaultMapKey())
  } else {
    // 切离地图必须丢掉旧包键 —— 否则下次切回来会静默复活上一座城市。
    delete out.map
  }
  out.auto = true
  return out
}
/* 🆕 批 3：输出形式三档 + 「跟随」。⛔ 不能省掉 `both`：「跟随」与「表 + 图」
   在服务端等价，但用户改过一档后要靠 `both` 才能**明确**拨回来。 */
const SLOT_OUTPUT_OPTIONS = [
  { value: 'both', label: '表 + 图' },
  { value: 'chart', label: '只出图' },
  { value: 'table', label: '只出表' },
]
function slotOutputValue(output) {
  const t = String(output || '').trim().toLowerCase()
  return t || '__inherit'
}
function slotOutputSet(obj, value) {
  if (!obj || typeof obj !== 'object') return
  if (value === '__inherit') delete obj.output
  else obj.output = value
}
function tplSlotOutput(sl) { return slotOutputValue(sl.output) }
function setTplSlotOutput(sl, value) { slotOutputSet(sl, value) }
/** 计划级输出形式的键 = `章节.槽位`（与绑定键同形，⛔ 不用裸槽位名：
 *  同名槽位出现在两章时会互相顶掉）。 */
function _normOutputs(raw) {
  const out = {}
  for (const [k, v] of Object.entries(raw && typeof raw === 'object' ? raw : {})) {
    const t = String(v || '').trim().toLowerCase()
    if (t === 'both' || t === 'chart' || t === 'table') out[String(k)] = t
  }
  return out
}
function planSlotOutput(key) { return slotOutputValue(planOutputs.value[key]) }
function setPlanSlotOutput(key, value) {
  if (!key) return
  const next = Object.assign({}, planOutputs.value)
  if (value === '__inherit') delete next[key]
  else next[key] = value
  planOutputs.value = next
}
/** 🆕 2026-11-04：计划级图型（`slot_charts`）。取值：`auto` / `bar` / `line` /
 *  `area` / `pie`；缺键 = 跟随模板。🔴 `auto` 与「跟随」**是两档**：
 *  前者明确"按数据形状定"，后者让模板声明生效（与 ③ 结构那个下拉同一条理由）。 */
/** 🆕 2026-11-05：计划级维度的形状闸（草稿恢复 / 后端回包共用）。
 *  🔴 只留下**非空字符串**：坏形状整条丢掉 ⇒ 覆盖里就当没有这个槽位，
 *  比把 `[null]` 原样发给服务端（400「维度必须是字符串」）好。
 *  ⛔ 与后端 `_clean_dimensions` 同形（`列` / `列@粒度`），这里不再校粒度 ——
 *  封闭集合的权威在服务端，前端多写一份必然漂。 */
function _normDims(raw) {
  const out = {}
  for (const [k, v] of Object.entries(raw && typeof raw === 'object' ? raw : {})) {
    const key = String(k || '').trim()
    if (!key || !Array.isArray(v)) continue
    const list = v.map(x => String(x == null ? '' : x).trim()).filter(Boolean)
    if (list.length) out[key] = list
  }
  return out
}

function _normCharts(raw) {
  /* 🔴 这里**不能**用 `SLOT_KIND_LABELS`：`_normCharts` 在 setup 期就会被草稿恢复
     调到，而那两张表声明在文件后半段 ⇒ 取到的是 TDZ，整屏白。用字面量，
     取值与 `SLOT_KIND_OPTIONS` 保持一致（后端还会再校一遍）。 */
  const kinds = ['bar', 'hbar', 'line', 'area', 'stack', 'stack_pct', 'pie', 'donut',
                 'funnel', 'heatmap', 'waterfall', 'scatter', 'map']
  const out = {}
  for (const [k, v] of Object.entries(raw && typeof raw === 'object' ? raw : {})) {
    /* 🆕 2026-11-05：地图在计划级必须是对象（`{type:'map', map:'3301'}`）——
       字符串放不下包键。保存到计划的 `slot_charts` 后原样进覆盖。
       🆕 显式列映射（`x` / `series` / `group` + `auto:false`）同理：用户在预览里
       指定过画图用哪几列，恢复草稿时**必须原样带回来**，否则再生成又回到"猜轴"，
       而屏上还写着已经指定过。 */
    if (v && typeof v === 'object') {
      const t = String(v.type || '').trim().toLowerCase()
      const mapKey = String(v.map || '').trim()
      if (t === 'auto') out[String(k)] = 'auto'
      else if (kinds.includes(t)) {
        if (t === 'map' && !mapKey) continue   // 没有包键的地图配置是坏的，⛔ 别带回来
        const next = { type: t }
        if (t === 'map') next.map = mapKey
        const x = String(v.x || '').trim()
        const series = Array.isArray(v.series)
          ? v.series.map(s => String(s || '').trim()).filter(Boolean) : []
        if (x && series.length) {
          next.x = x
          next.series = series
          next.auto = false
          const g = String(v.group || '').trim()
          if (g) next.group = g
        }
        // 只有图型、没有列映射 ⇒ 运行时仍是"按数据形状定轴"（与旧草稿同形）。
        out[String(k)] = next
      }
      continue
    }
    const t = String(v || '').trim().toLowerCase()
    if (t === 'auto' || kinds.includes(t)) out[String(k)] = t
  }
  return out
}
function planSlotKindOf(key) {
  const v = planCharts.value[key]
  if (v && typeof v === 'object') {
    return String(v.type || '').trim().toLowerCase() || '__inherit'
  }
  return String(v || '').trim().toLowerCase() || '__inherit'
}
function setPlanSlotKindOf(key, value) {
  if (!key) return
  const next = Object.assign({}, planCharts.value)
  const t = String(value || '').trim().toLowerCase()
  const old = planCharts.value[key]
  /* 🔴 2026-11-05：换图型**不许丢掉已选好的列映射**。
     原先这里一律写字符串 / 新对象 ⇒ 用户选过"分类列=区域、数值列=案件数"之后
     改一下图型，两张表就白填了（而屏上不会有任何提示）。 */
  const keep = old && typeof old === 'object'
    ? { x: old.x, series: old.series, group: old.group, auto: old.auto }
    : {}
  const hasCols = !!(keep.x && Array.isArray(keep.series) && keep.series.length)
  if (!t || t === '__inherit') delete next[key]
  else if (t === 'map') {
    const oldMap = old && typeof old === 'object' ? String(old.map || '') : ''
    next[key] = hasCols
      ? Object.assign({ type: 'map', map: oldMap || defaultMapKey() }, keep, { auto: false })
      : { type: 'map', map: oldMap || defaultMapKey() }
  } else if (hasCols) {
    // 从地图切到别的图型：旧包键要丢掉（与后端 `_clean_slot_chart` 同一条形状）。
    next[key] = Object.assign({ type: t }, keep, { auto: false })
  } else next[key] = t
  planCharts.value = next
}
function planSlotMapOf(key) {
  const v = planCharts.value[key]
  return v && typeof v === 'object' ? String(v.map || '') : ''
}
function setPlanSlotMapOf(key, mapKey) {
  if (!key) return
  const v = planCharts.value[key]
  if (!v || typeof v !== 'object' || String(v.type || '').toLowerCase() !== 'map') return
  const next = Object.assign({}, planCharts.value)
  /* 🔴 换地图包**不许丢掉已选好的列映射**（同 `setPlanSlotKindOf`）。 */
  const cfg = { type: 'map', map: String(mapKey || '') }
  if (String(v.x || '').trim() && Array.isArray(v.series) && v.series.length) {
    cfg.x = v.x
    cfg.series = v.series
    cfg.auto = false
    if (v.group) cfg.group = v.group
  }
  next[key] = cfg
  planCharts.value = next
}
/** 当前模板**生效**的槽位输出形式（按槽位名收集，空串 = 表 + 图）。 */
const slotOutputs = computed(() => {
  const out = {}
  const secs = (cur.value && cur.value.sections) || []
  for (const s of secs) {
    const names = s.metrics || []
    const outputs = s.outputs || []
    names.forEach((lb, i) => { out[String(lb)] = String(outputs[i] || '') })
  }
  return out
})
function inheritOutputHint(lb) {
  const v = String(slotOutputs.value[String(lb || '')] || '').toLowerCase()
  if (v === 'chart') return '只出图'
  if (v === 'table') return '只出表'
  return '表 + 图'
}

/** 当前模板**生效**的槽位图型（材料化后的 `charts`，按槽位名收集）。
 *  用于「跟随模板（柱状图）」那行说明 —— ⛔ 别让用户以为"跟随"= 没图。 */
const slotChartTypes = computed(() => {
  const out = {}
  const secs = (cur.value && cur.value.sections) || []
  for (const s of secs) {
    const names = s.metrics || []
    const charts = s.charts || []
    names.forEach((lb, i) => { out[String(lb)] = String((charts[i] || {}).type || '') })
  }
  return out
})
function tplSlotKind(sl) { return slotKindValue(sl.chart) }
function setTplSlotKind(sl, value) {
  if (!sl || typeof sl !== 'object') return
  const chart = slotKindChart(sl.chart, value)
  if (chart) sl.chart = chart
  else delete sl.chart
}
function tplSlotMap(sl) {
  const c = sl && sl.chart
  return c && typeof c === 'object' ? String(c.map || '') : ''
}
function setTplSlotMap(sl, mapKey) {
  if (!sl || typeof sl !== 'object' || !sl.chart || typeof sl.chart !== 'object') return
  sl.chart = Object.assign({}, sl.chart, { map: String(mapKey || '') })
}
/** 计划结构：`wizSlotMeta` 按槽位名挂属性（`overrideOf()` 并回槽位对象）。 */
function planSlotKind(lb) {
  return slotKindValue((wizSlotMeta.value[lb] || {}).chart)
}
function setPlanSlotKind(lb, value) {
  const meta = Object.assign({}, wizSlotMeta.value[lb] || {})
  const chart = slotKindChart(meta.chart, value)
  if (chart) meta.chart = chart
  else delete meta.chart
  const next = Object.assign({}, wizSlotMeta.value)
  if (Object.keys(meta).length) next[lb] = meta
  else delete next[lb]
  wizSlotMeta.value = next
}
function planSlotMap(lb) {
  const c = (wizSlotMeta.value[lb] || {}).chart
  return c && typeof c === 'object' ? String(c.map || '') : ''
}
function setPlanSlotMap(lb, mapKey) {
  const meta = Object.assign({}, wizSlotMeta.value[lb] || {})
  if (!meta.chart || typeof meta.chart !== 'object') return
  meta.chart = Object.assign({}, meta.chart, { map: String(mapKey || '') })
  const next = Object.assign({}, wizSlotMeta.value)
  next[lb] = meta
  wizSlotMeta.value = next
}
function inheritKindHint(lb) {
  const kind = slotChartTypes.value[String(lb || '')]
  return kind ? slotKindLabel(kind) : '不画图'
}
/** 🆕 2026-11-04：① 每一行「跟随模板（…）」那句说明。🔴 与 ③ 那条的差别：
 *  多指标槽位即使模板没声明图型，后端也会画**指标对比图** —— 这里必须如实说，
 *  ⛔ 别写「不画图」让用户以为跟随=没图。 */
function inheritKindHintRow(r) {
  const kind = slotChartTypes.value[String((r && r.label) || '')]
  if (kind) return slotKindLabel(kind)
  return r && _bindingNames(r.key).length > 1 ? '按指标对比' : '不画图'
}

/* 🆕 2026-11-01：模板**自身**的结构编辑。
   🔴 初始值优先取 `cur.structure.sections`（**原始差量**）而不是 `cur.sections`：
   后者是材料化结果，槽位的 `dimensions/chart/filters/time_range` 已经不在了 ——
   从它反推再存回去，等于把向导/高级设置给这个槽位配的图与维度**静默清空**。 */
function openTplStruct() {
  if (!cur.value || !cur.value.editable) return
  const raw = cur.value.structure && Array.isArray(cur.value.structure.sections)
    ? cur.value.structure.sections : []
  const src = raw.length ? raw : (cur.value.sections || []).map(s => ({
    heading: s.heading, narrative: s.narrative, narrative_hint: s.narrative_hint,
    diagram: s.diagram, slots: s.metrics || [], results: s.results || [],
  }))
  tplStruct.value = src.map(s => ({
    heading: String(s.heading || ''),
    narrative: !!s.narrative,
    narrative_hint: String(s.narrative_hint || ''),
    diagram: !!s.diagram,
    /* 槽位可以是字符串（只给名字）或对象（带维度/图）。对象**原样保留**全部键，
       只把 `label` 拿出来编辑 —— 否则一存就丢维度（同上面那条红线的另一半）。 */
    slots: (Array.isArray(s.slots) ? s.slots : []).map(x =>
      (typeof x === 'string')
        ? { label: x }
        : Object.assign({}, x, { label: String(x.label || '') })),
    results: (Array.isArray(s.results) ? s.results : []).map(x => String(x || '')),
  }))
  tplStructOpen.value = true
}
function closeTplStruct() {
  tplStructOpen.value = false
  tplStruct.value = []
}
function addTplSection() {
  if (tplStruct.value.length >= 20) return
  tplStruct.value.push({ heading: '新章节', narrative: false, narrative_hint: '',
                         diagram: false, slots: [], results: [] })
}
function removeTplSection(i) {
  if (tplStruct.value.length <= 1) return
  tplStruct.value.splice(i, 1)
}
function addTplSlot(sec) { sec.slots.push({ label: '新槽位' }) }
function removeTplSlot(sec, i) { sec.slots.splice(i, 1) }

/** 编辑器 → 覆盖结构。🔴 章节对象只允许这五个键（服务端会拒未知键），
 *  非章节键（`format` / `layout` / `title_template` / `enable_two_pass_narrative`）
 *  从**模板当前的差量**原样带回去 —— PUT 是整体替换，漏带就是静默重置。 */
function tplStructPayload() {
  const base = (cur.value && cur.value.structure) || {}
  const sections = tplStruct.value.map(s => {
    const out = {
      heading: String(s.heading || '').trim(),
      narrative: !!s.narrative,
      narrative_hint: String(s.narrative_hint || ''),
      // 🆕 2026-11-04：存进模板结构 ⇒ 跟随它的所有计划下一期都带示意图开关。
      diagram: !!s.diagram,
      slots: (s.slots || []).map(sl => {
        const keys = Object.keys(sl)
        return (keys.length === 1 && keys[0] === 'label') ? String(sl.label) : Object.assign({}, sl)
      }),
    }
    if ((s.results || []).length) out.results = s.results.slice()
    return out
  })
  return Object.assign({}, base, { sections })
}

async function saveTplStruct() {
  if (!cur.value || !cur.value.editable || tplBusy.value) return
  if (tplStructErr.value) { tplMsg.value = '结构还有问题：' + tplStructErr.value; return }
  tplBusy.value = true
  tplMsg.value = ''
  try {
    await app.updateReportTemplate(cur.value.id, { structure: tplStructPayload() })
    /* 🔴 存完重读一遍再重开编辑器：材料化后的槽位属性可能与输入略有归一，
       接着在原对象上改，下一次保存会把归一前的旧值再写回去。 */
    await loadTemplates()
    openTplStruct()
    tplMsg.value = '模板结构已保存；跟随它的计划下一期生效'
  } catch (e) {
    tplMsg.value = (e && e.message) || '保存失败'
  } finally {
    tplBusy.value = false
  }
}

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

/** ③ 的覆盖 → 模板差量。🔴 PUT 是**整体替换**：只发 `{ sections }` 会把模板差量里
 *  的非章节键（`title_template` / `format` / `layout` …）静默重置 —— 与
 *  `tplStructPayload()` 同一条红线。 */
function _tplStructureOf(ov) {
  const base = (cur.value && cur.value.structure) || {}
  return Object.assign({}, base, ov)
}

async function saveStructToTemplate() {
  if (!cur.value || !cur.value.editable || !struct.value || tplBusy.value) return
  tplBusy.value = true
  tplMsg.value = ''
  try {
    await app.updateReportTemplate(cur.value.id, { structure: _tplStructureOf(overrideOf()) })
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

/** 🆕 2026-11-01（用户：「删除按键武装删除」）：左栏行右端的删除键。
 *  🔴 两段式**按模板 id** 记武装态，⛔ 不是共用一个布尔：先点 A 再点 B 时，
 *  共用布尔会让第二下直接删掉 B（用户以为自己在确认 A）。
 *  一次点击就删的代价是"引用它的计划全部开始失败"。 */
async function removeTemplate(t) {
  if (!t || !canEditRow(t) || tplBusy.value) return
  if (delArmedId.value !== t.id) { delArmedId.value = t.id; tplMsg.value = ''; return }
  tplBusy.value = true
  tplMsg.value = ''
  try {
    await app.deleteReportTemplate(t.id)
    delArmedId.value = ''
    renameId.value = ''
    if (picked.value === t.id) picked.value = ''
    await loadTemplates()
    note.value = `模板「${t.name}」已删除。`
  } catch (e) {
    /* 还被计划引用时服务端 400 并点名 —— 原样显示，⛔ 别改写成"删除失败"。 */
    tplMsg.value = (e && e.message) || '删除失败'
    delArmedId.value = ''
  } finally {
    tplBusy.value = false
  }
}

/** 🆕 2026-10-31：个人模板 → 空间模板（`admin`+）。
 *  🔴 这是**不可随手反悔**的一步：拨完同事的列表里就多出这一份。所以不做两段式
 *  确认、但把后果写在按钮的 `title` 里；失败原因（新范围里重名）原样显示 ——
 *  服务端会先按空间范围重查一遍名字，重名时 400 并说清是哪一种。 */
async function promoteTemplate() {
  if (!cur.value || !cur.value.editable || !canPlan.value || tplBusy.value) return
  tplBusy.value = true
  tplMsg.value = ''
  try {
    await app.updateReportTemplate(cur.value.id, { visibility: 'space' })
    await loadTemplates()
    tplMsg.value = '已设为空间模板：全空间的人现在都能看到并选用它。'
  } catch (e) {
    tplMsg.value = (e && e.message) || '设为空间模板失败'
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

/* 🆕 ④ 叙述层：只取**红线原文**（口味是计划上的一个键，不需要另取）。
   🔴 读不到只影响那块只读折叠，⛔ 不许拖垮模板/计划/运行三块（与 `loadMetrics` 同一条纪律）。 */
async function loadReportNarrative() {
  promptsErr.value = ''
  try {
    const d = await app.getReportNarrative()
    promptsRedline.value = String((d && d.redline) || '')
  } catch (e) {
    /* 🔴 失败就**说一句**：⛔ 拿前端写死的一份顶上 —— 那正是这一层要避免的谎报
       （屏上写着红线、服务端的其实已经改了）。 */
    promptsRedline.value = ''
    promptsErr.value = (e && e.message) || '读取失败'
  }
}

async function loadAll() {
  note.value = ''
  err.value = ''
  /* 邮件状态跟着刷新走：用户可能刚在另一个标签页配好 SMTP 回来，
     点「刷新」就该看到缺口消失（⛔ 别只在 mounted 时取一次）。 */
  await Promise.all([loadTemplates(), loadPlans(), loadRuns(), loadMetrics(), loadMail(),
                     loadReportNarrative(), loadMaps()])
  // 首屏落地（含恢复出来的那份草稿）= 基线；此后的改动才算"没保存的填写"
  draftMarkClean()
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
/* 🆕 2026-11-01（用户：「用指标向导配计划 这个打开的编辑页面是不是也要优化下」）：
   🔴🔴 题号必须**写进步进条** —— 原来条上是 1/2/3/4、正文里却是 ①~⑤，而 ③④⑤ 全挤在
   「第 2 步」里 ⇒ 屏幕上同时存在两套编号，人对着「第 2 步」找不到「第 2 题」。
   现在条上的前缀就是那一步包含的题号；第 3、4 步没有问卷题，就不带前缀。
   第 4 步原叫「生成」—— 它**什么都不生成**（`confirm` 只把结构与绑定铺回计划表单），
   改名「确认并铺结构」跟屏幕上的真事对齐。 */
const WIZ_STEPS = [
  { key: 1, label: '①② 看什么' },
  { key: 2, label: '③④⑤ 时间与分组' },
  { key: 3, label: '挑候选指标' },
  { key: 4, label: '确认并铺结构' },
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
/* 🆕 2026-11-05：预览弹窗的「推荐图型」标记。
   🔴 推荐 = 服务端 `default_kind`（下拉默认选中那一档），⛔ 前端再算一套（两份判断会漂）。
   🔴 `default_from === 'pick'` 才是按数据形状挑的；`type` 是模板/用户钉的 ⇒ 只说「已指定」，
      把钉住的档说成「推荐」会让用户以为还有更合适的。
   🔴 默认那档画不出来（`options` 里没有）时**不显示**：推荐一张画不出的图比不说更误导。 */
const pvRecKind = computed(() => {
  const ch = pvPreview.value.chart
  if (!ch || !ch.default_kind) return ''
  if (!ch.options || !ch.options[ch.default_kind]) return ''
  return String(ch.default_kind)
})
const pvRecFrom = computed(() => {
  const ch = pvPreview.value.chart
  return (ch && ch.default_from) || ''
})
const pvRecLabel = computed(() => {
  const k = PV_KINDS.find(x => x.key === pvRecKind.value)
  return k ? k.label : ''
})
const pvRecReason = computed(() => {
  const ch = pvPreview.value.chart
  return pvRecKind.value ? String((ch && ch.default_reason) || '') : ''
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
  // 🆕 默认图型跟服务端 `pick_kind` 走（时间轴 → 折线 / 可加总构成 → 饼图），
  // ⛔ 别再写死 bar —— 否则预览看到的是柱状，报告里却是另一张。
  pvTab.value = 'def'
  pvKind.value = (c.preview && c.preview.chart && c.preview.chart.default_kind) || 'bar'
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

/** 换图表类型 = 换一份**服务端**算好的 option（⛔ 前端不重建）。 */
async function setPvKind(k) {
  if (pvKind.value === k) return
  pvKind.value = k
  _rememberPvKind()
  await _mountPvChart()
}

/** 把预览里选的图型**记回这条候选**，确认选用后随 items 一起发给服务端。
 *  ⛔ 不落库：只改内存（与 `wizSel` 同一条纪律，写库仍只在向导底部「确认」）。
 *  选回默认那一档 ⇒ 删掉 `type`，回到「按数据形状挑」（⛔ 不把默认值钉死）。 */
function _rememberPvKind() {
  const c = pvCand.value
  if (!c || !(c.dimensions || []).length) return
  if (pvKind.value === 'table') return   // 「表格视图」只是预览，不是图型
  const def = (c.preview && c.preview.chart && c.preview.chart.default_kind) || 'bar'
  c.chart = pvKind.value === def
    ? { auto: true }
    : { auto: true, type: pvKind.value }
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
  checkAllBound()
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
  // 🆕 轴 C：pptx / md 后端一直支持（`REPORT_FORMATS`），只是这里没摆出来 ⇒
  // 用户只能改后端代码。两者同样**没有**公文版式与装帧层。
  { key: 'pptx', label: 'PPT（.pptx）' },
  { key: 'md', label: 'Markdown（.md）' },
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

/** 非 docx 能不能选：official/brief 只有 docx 那套渲染；封面也一样（那三套没有装帧层）。
    口径与后端 `report/spec.py::REPORT_FORMATS` 一致：pdf/pptx/md 都只走通用版式。 */
function expFmtOk(key) {
  if (key !== 'docx') return expLayout.value === 'plain' && form.value.cover !== '1'
  return true
}
const expFmtWhy = computed(() => {
  if (expLayout.value !== 'plain' && expFmt.value !== 'docx') {
    return '公文版式只有 Word 有 —— 选其他格式只会拿到一份通用版式的文件，而报告上看不出来。'
  }
  if (form.value.cover === '1' && expFmt.value !== 'docx') {
    return '这份要封面：只有 Word 有装帧层，先关掉封面或改用 Word。'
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
  /* 🆕 批 3d：两处区间任一填错都不发（计划的与向导的）；静默忽略 = 用户以为按这一段取的数。 */
  const _rErr = wizRangeErr.value || planRangeErr.value
  if (_rErr) { err.value = _rErr; return }
  /* 🆕 2026-11-05：必选槽位还空着 ⇒ 第一次只定位 + 标红（再点一次才生成）。 */
  if (!bindGuard()) return
  genOut.value = null
  // 生成完还留着预览面板，两份数挨着放，人分不清哪份是"真要发的"。
  previewOut.value = null
  sendOut.value = null
  running.value = true
  try {
    const out = await app.reportGenerate({
      report_id: cur.value.id,
      bindings: bindingsOf(),
      // 🆕 2026-11-04：不前端算期次 —— 把计划 cron 交给服务端，用与定时链路
      // **同一个** `derive_from_cron` 推上一完整周期（两套算法会漂）。
      period: '',
      cron: String(form.value.cron || ''),
      /* 🆕 批 3d：统计区间 —— 试出来的是**这份计划存下去之后**会得到的那份
         （标题与取数都按这一段），⛔ 不带它就会"试出来是上周、存下去是这一段"。 */
      range_start: String(form.value.range_start || ''),
      range_end: String(form.value.range_end || ''),
      // 「先试一次」必须与存下来的计划**长得一样**（结构/配色/装帧都一样），
      // 否则用户试出来的是出厂结构、存下去却是自定义结构。
      // 🆕 批 E：「先试一次」也算"现在这一次"⇒ 起止时间生效；⛔ 存计划时不带它。
      spec_override: previewOverride(),
      // `""` = 跟随模板（服务端据此继承 `spec.visual`）
      visual: String(form.value.visual || ''),
      // 三态：`null` = 跟随模板
      cover: form.value.cover === '' ? null : form.value.cover === '1',
      // 🆕 批 C③：口味同理 —— 试出来的腔调必须就是存下来那份会用的腔调。
      tone: String(form.value.tone || ''),
      /* 🆕 批 5：导出配置。`expTouched=false` ⇒ 版式/格式是空串（跟随模板）。
         🔴 这两个键⛔ 不能"总是带上"：那会把 official 模板静默降级成 plain。 */
      layout: expTouched.value ? expLayout.value : '',
      // 🆕 轴 C：「先试一次」必须试出**这份计划会得到的文件** ⇒ 弹窗没动过时
      // 跟随计划表单里的格式（空 = 跟随模板）。
      format: expTouched.value ? expFmt.value : String(form.value.format || ''),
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
  /* 🔴 起止时间填错就别发请求：静默忽略 = 用户以为按这一段取的数，其实是全量。
     🆕 批 3d：计划的统计区间同理，两处任一填错都不发。 */
  const _rErr = wizRangeErr.value || planRangeErr.value
  if (_rErr) { err.value = _rErr; return }
  /* 🆕 2026-11-05：同「先试一次」—— 必选槽位空着先标红，再点一次才预览。 */
  if (!bindGuard()) return
  previewing.value = true
  try {
    previewOut.value = await app.reportPreview({
      report_id: cur.value.id,
      bindings: bindingsOf(),
      // 🆕 与「先试一次」同一条：预览里的数据区间必须就是生成时会写的那一段。
      period: '',
      cron: String(form.value.cron || ''),
      /* 🆕 批 3d：预览里的期次与取数都按计划存的统计区间走（与生成同一条）。 */
      range_start: String(form.value.range_start || ''),
      range_end: String(form.value.range_end || ''),
      // 🆕 批 E：**试跑路**（含起止时间）；保存路仍走 `overrideOf()`。
      spec_override: previewOverride(),
      /* 🆕 批 4：默认**不写叙述**（一次真实模型调用）。`true` 由用户点
         「连叙述一起预览」触发 —— 只有那一次才有逐章数值核对。
         🔴 `!!` 是必须的：模板里 `@click="previewNow"` 会把**事件对象**当参数传进来。 */
      narrative: !!narrative,
      // 🆕 批 5：预览必须与**导出配置里那个开关**一致，否则预览上写着、
      // 发出去的 docx 里没有（最伤信任的一种"两份不一样"）。
      include_data_range: expRange.value,
      /* 🆕 批 C③：同一条纪律 —— 勾了「连叙述一起预览」时，写出来的腔调必须是
         这份表单**存下去之后**会用的那一档（口味），⛔ 不然人是在两份
         不一样的稿子上做决定的。 */
      tone: String(form.value.tone || ''),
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
        /* 🆕 批 3b：多指标槽位的**对比图**只有一张（画在槽位上，不在每个 part 上）。
           「只出图」且图画出来了 ⇒ 逐指标的表格不再画（与出件同口径）。 */
        if (s.chart_key) {
          blocks.push({ heading: sec.heading, label: s.label, metric: '', ok: true, reason: '',
                        columns: [], rows: [], row_count: 0, parts: true,
                        chart_key: s.chart_key, output: s.output || '' })
        }
        const hideParts = s.output === 'chart' && !!s.chart_key
        for (const p of s.parts) {
          if (hideParts) continue
          blocks.push({ heading: sec.heading, label: s.label, metric: p.metric,
                        ok: p.ok, reason: p.reason, parts: true,
                        columns: p.columns, rows: p.rows, row_count: p.row_count,
                        chart_key: '' })
        }
      } else {
        blocks.push({ heading: sec.heading, label: s.label, metric: s.metric,
                      ok: s.ok, reason: s.reason,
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

/* 🆕 2026-11-05：**先查数、再指定列**。
   用户原话：「能不能先去查询，然后让用户先去指定好对应的列；因为现在出现很多类似
   的问题了的，不能说是生成报告之后再去暴露问题吧」。
   ⇒ 预览已经把这个槽位的真实结果集取回来了（`b.columns` / `b.rows`），
   用户在**这里**点名画图用哪几列，保存进槽位图配置的 `x` / `series` / `group`，
   运行时 `auto:false` ⇒ ⛔ 不再调 `derive_spec` 猜。
   🔴 只对**单指标**槽位开放：多指标槽位的「数据集」是构造出来的「指标 / 值」两列
   （见 `_parts_chart_dataset`），让用户去选那两列没有意义。 */
const colEditKey = ref('')
const colDraft = ref({ kind: 'bar', x: '', group: '', series: [], map: '' })

/** 块的键 = `章节.槽位`（与服务端 `slot_key` 同形；⛔ 不用裸槽位名）。 */
function colKeyOf(b) {
  return String((b && b.heading) || '') + '.' + String((b && b.label) || '')
}
/** 模板**自身**给这个槽位声明的图配置（材料化后的 `cur.sections[].charts`）。
 *  ⚠️ 只在"跟随模板"且计划级没覆盖时用得上 —— 少了它，地图槽位的默认包键
 *  会退成"第一个已装包"，而不是模板里写的那座城市。 */
function templateChartOf(b) {
  const secs = (cur.value && cur.value.sections) || []
  for (const s of secs) {
    if (String(s.heading || '') !== String((b && b.heading) || '')) continue
    const i = (s.metrics || []).indexOf(String((b && b.label) || ''))
    if (i < 0) continue
    const c = (s.charts || [])[i]
    return c && typeof c === 'object' ? c : null
  }
  return null
}
/** 这个块**当前**生效的图配置（计划级覆盖 > 模板声明；自有结构 = `wizSlotMeta`）。 */
function blockChartOf(b) {
  if (!b) return null
  if (struct.value) {
    const c = (wizSlotMeta.value[b.label] || {}).chart
    return c && typeof c === 'object' ? c : null
  }
  const v = planCharts.value[colKeyOf(b)]
  if (v) return typeof v === 'object' ? v : { type: v }
  return templateChartOf(b)
}
/** 结果集里**看起来是数值**的列：至少一行的值能被 `Number()` 读成有限数。
 *  ⚠️ 空串 / null 不算 0 —— `Number('') === 0` 是这个判断唯一的坑。 */
function numColsOf(b) {
  const cols = Array.isArray(b && b.columns) ? b.columns : []
  const rows = Array.isArray(b && b.rows) ? b.rows : []
  return cols.filter((c, i) => rows.some((r) => {
    const v = Array.isArray(r) ? r[i] : undefined
    return v !== null && v !== undefined && String(v).trim() !== ''
      && Number.isFinite(Number(v))
  }))
}
/** 各图型**最多**几根数值列（与 `chart_spec.parse_spec` 同一个封闭集合）。 */
function maxSeriesOf(kind) {
  const t = String(kind || '').trim().toLowerCase()
  if (t === 'pie' || t === 'donut' || t === 'funnel' || t === 'heatmap'
      || t === 'waterfall' || t === 'map') return 1
  return t === 'scatter' ? 2 : 4
}
/** 槽位当前画图口径的一行说明（⛔ 不写「自动」就完事：用户要知道现在到底拿哪列画）。 */
function colMapHintOf(b) {
  const c = blockChartOf(b)
  if (!c) return '当前：跟随模板'
  const t = String(c.type || '').trim().toLowerCase()
  const kind = t && t !== 'auto' ? (slotKindLabel(t) || t) : '自动（按数据形状）'
  const x = String(c.x || '').trim()
  const series = Array.isArray(c.series) ? c.series.filter(Boolean) : []
  if (!x || !series.length) return '当前：' + kind
  return '当前：' + kind + ' · 横轴 ' + x + ' · 数值 ' + series.join('、')
}
function openColEdit(b) {
  const key = colKeyOf(b)
  if (colEditKey.value === key) { colEditKey.value = ''; return }
  const c = blockChartOf(b) || {}
  const cols = Array.isArray(b.columns) ? b.columns : []
  const nums = numColsOf(b)
  const cats = cols.filter((c0) => nums.indexOf(c0) < 0)
  const t = String(c.type || '').trim().toLowerCase()
  colEditKey.value = key
  colDraft.value = {
    kind: t && t !== 'auto' ? t : 'bar',
    x: String(c.x || '') || cats[0] || cols[0] || '',
    group: String(c.group || '') || (cats[1] && cats[1] !== cats[0] ? cats[1] : ''),
    series: Array.isArray(c.series) && c.series.length
      ? c.series.slice()
      : (nums[0] ? [nums[0]] : []),
    map: String(c.map || '') || defaultMapKey(),
  }
}
function onColKind(kind) {
  const d = Object.assign({}, colDraft.value, { kind })
  d.series = (d.series || []).slice(0, maxSeriesOf(kind))
  colDraft.value = d
}
function toggleColSeries(col) {
  const d = Object.assign({}, colDraft.value)
  const list = (d.series || []).slice()
  const i = list.indexOf(col)
  if (i >= 0) list.splice(i, 1)
  else if (list.length < maxSeriesOf(d.kind)) list.push(col)
  d.series = list
  colDraft.value = d
}
/** 把列映射写进**这个槽位**的图配置：跟随模板 ⇒ `planCharts`；自有结构 ⇒ `wizSlotMeta`。 */
function saveBlockChart(b, chart) {
  if (struct.value) {
    const meta = Object.assign({}, wizSlotMeta.value[b.label] || {})
    meta.chart = chart
    wizSlotMeta.value = Object.assign({}, wizSlotMeta.value, { [b.label]: meta })
  } else {
    planCharts.value = Object.assign({}, planCharts.value, { [colKeyOf(b)]: chart })
  }
}
async function applyColEdit(b) {
  const d = colDraft.value
  const kind = String(d.kind || '').trim().toLowerCase()
  const x = String(d.x || '').trim()
  const series = (Array.isArray(d.series) ? d.series : []).filter(Boolean)
  if (!x || !series.length) {
    note.value = '要先选好横轴列和至少一个数值列，再点「用这些列重画」。'
    return
  }
  const cap = maxSeriesOf(kind)
  if (series.length > cap) {
    note.value = '「' + (slotKindLabel(kind) || kind) + '」最多只能有 ' + cap + ' 根数值列。'
    return
  }
  if (kind === 'scatter' && series.length !== 2) {
    note.value = '散点图要恰好 2 根数值列（依次作 x、y）。'
    return
  }
  if (kind === 'heatmap' && !String(d.group || '').trim()) {
    note.value = '热力图还要选第二个分类列（纵轴），否则同一格会有多个数。'
    return
  }
  if (kind === 'map' && !String(d.map || '').trim()) {
    note.value = '地图要先选一个地图包。'
    return
  }
  const chart = { type: kind, x, series, auto: false }
  if (kind === 'heatmap') chart.group = String(d.group || '').trim()
  if (kind === 'map') chart.map = String(d.map || '').trim()
  saveBlockChart(b, chart)
  colEditKey.value = ''
  // 🔴 立刻按新口径重查一次：用户是在**生成之前**看效果的，不是保存完才发现画错了。
  await previewNow(false)
  note.value = '已按你选的列重画：' + (slotKindLabel(kind) || kind)
    + ' · 横轴 ' + x + ' · 数值 ' + series.join('、')
}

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
  /* 🆕 批 3d：区间填错就别发 —— 服务端会 400，但让人等到点保存才知道等于白填一遍。 */
  if (planRangeErr.value) {
    err.value = planRangeErr.value
    return
  }
  /* 🆕 2026-11-05：必选槽位空着先标红（再点一次才存）。存下来的计划**允许**空槽位，
     报告里照旧写「⚠️ 缺数据」—— 这里只是别让"忘了绑"和"故意留空"长得一样。 */
  if (!bindGuard()) return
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
    /* 🆕 轴 C：文件格式。`''` = 跟随模板（恒带 —— PATCH 判"发没发"看
       `model_fields_set`，不恒带的话"改回跟随模板"永远存不下去）。 */
    format: String(form.value.format || ''),
    /* 🆕 批 C③：叙述口味三档的**键**（`''` = 标准）。恒带 —— `''` 是"改回标准"的
       唯一表达，而 PATCH 里判"发没发"看的是 `model_fields_set`。 */
    tone: String(form.value.tone || ''),
    /* 🆕 批 C②：恒带 boolean（`false` 是有效值 —— 服务端判"带没带"用 `is not None`，
       ⛔ 不是 truthy；不恒带的话「关掉」永远存不下去）。 */
    notify_on_failure: form.value.notify_on_failure !== false,
    /* 🆕 批 3d：统计区间。**恒带两个键**（`''` 是"改回按周期推"的唯一表达；
       PATCH 判"带没带"看 `model_fields_set` ⇒ 只在一头清空时另一头会留下旧值）。 */
    range_start: String(form.value.range_start || ''),
    range_end: String(form.value.range_end || ''),
    // 🔴 **恒带这个键**：`null` 是"恢复出厂结构"的唯一表达（PATCH 里靠
    // `model_fields_set` 判"带没带"，⛔ 不是靠 `is not None`）。
    spec_override: overrideOf(),
  }
  saving.value = true
  try {
    let res = null
    if (editing.value) {
      res = await app.updateReportPlan(editing.value, body)
      note.value = '已保存修改'
      editing.value = ''
      tab.value = 'plans'
    } else {
      /* 「停用也保存」：`enabled` 恒为 true —— 停用是列表里的一个动作，
         ⛔ 不在新建时提供"先建成停用态"这种半状态。 */
      res = await app.createReportPlan({ report_id: cur.value.id, enabled: true, ...body })
      note.value = '计划已创建'
      tab.value = 'plans'
    }
    /* 🆕 2026-11-06（原型：「已保存，计划将于 X 首次运行」）：回执带上"下一次什么时候跑"。
       🔴 只认服务端回的 `next_fire_at`（⛔ 前端不推 cron —— 推错一次就是"写着周一 9:00、
       实际跑的是别的点"，而这种错不报错）；没有这个字段就只说到"已保存"为止。 */
    if (res && res.next_fire_at) note.value += '，下次运行 ' + res.next_fire_at
    /* 🆕 批 3d：区间存下去了，但有些指标根本没声明时间列 ⇒ 对它们不生效。
       🔴 必须在这里说出来：静默生效一半 = "我配了区间，报告还是全量"，而两处都不报错。 */
    const miss = (res && res.range_unapplied) || []
    if (miss.length) {
      note.value += '；统计区间对这些指标不生效（没有声明时间列）：' + miss.join('、')
    }
    draftClear()   // 已落库 ⇒ 草稿没有存在的理由了
    // 且这批值从此是"落地态"：不动它的前提下，watch 再响也不该再落一份草稿
    draftMarkClean()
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
  /* 🔴 槽位可能是**对象**（向导写的维度/图）。⛔ 不能走 `_normSections`：
     它把槽位 `String()` 成 `[object Object]`，一保存就把结构和配置全毁了。 */
  const rawSecs = p.spec_override && Array.isArray(p.spec_override.sections)
    ? p.spec_override.sections : []
  const ov = rawSecs.map(s => ({
    heading: String(s.heading || ''),
    narrative: !!s.narrative,
    narrative_hint: String(s.narrative_hint || ''),
    diagram: !!s.diagram,
    slots: (Array.isArray(s.slots) ? s.slots : [])
      .map(x => String((x && typeof x === 'object') ? (x.label || '') : (x || '')))
      .filter(Boolean),
    results: (Array.isArray(s.results) ? s.results : []).map(x => String(x || '')),
  }))
  struct.value = ov.length ? ov : null
  // 槽位属性（维度/图/过滤）按槽位名挂在 `wizSlotMeta` 上，与 `overrideOf()` 同一条路。
  wizSlotMeta.value = _slotMetaFromRaw(rawSecs)
  /* 🆕 批 3b：输出形式统一收进 `planOutputs`（键 = 章节.槽位）。
     ① 顶层 `slot_outputs` 是这一版存的；② 旧计划可能把 `output` 挂在槽位对象上
     （批 3 刚落地时的形状）⇒ 一起搬过来，⛔ 别让它们在下一次保存时静默消失。 */
  const outs = _normOutputs((p.spec_override || {}).slot_outputs)
  for (const s of rawSecs) {
    for (const x of (Array.isArray(s.slots) ? s.slots : [])) {
      if (!x || typeof x !== 'object' || !x.output) continue
      const val = String(x.output).trim().toLowerCase()
      if (val === 'both' || val === 'chart' || val === 'table') {
        outs[String(s.heading || '') + '.' + String(x.label || '')] = val
      }
    }
  }
  planOutputs.value = outs
  /* 🆕 2026-11-04：计划级图型（顶层 `slot_charts`）。不读回 ⇒ 屏上显示「跟随模板」，
     用户再保存一次就把它静默抹掉。槽位对象上的 `chart` **不往这里搬**：
     它是结构的一部分（`wizSlotMeta` 已经收好），搬过来会变成非结构覆盖。 */
  planCharts.value = _normCharts((p.spec_override || {}).slot_charts)
  /* 🆕 2026-11-05：计划级分组维度（顶层 `slot_dims`）。不读回 ⇒ 屏上那一格显示
     "没分组"，用户再保存一次就把它静默抹掉（取数又回到一个数）。 */
  planDims.value = _normDims((p.spec_override || {}).slot_dims)
  /* 🆕 2026-11-04：跟随模板时勾的示意图名单。不读回 ⇒ 屏上全空，再保存一次就抹掉。 */
  planDiagrams.value = _normDiagramSections((p.spec_override || {}).diagram_sections)
  for (const k of Object.keys(wizSlotMeta.value)) {
    delete wizSlotMeta.value[k].output
    if (!Object.keys(wizSlotMeta.value[k]).length) delete wizSlotMeta.value[k]
  }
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
    // `""` = 跟随模板（⛔ 别回填成模板的 format：那会把"跟随"焊成具体值）
    format: typeof p.format === 'string' ? p.format : '',
    // 🆕 批 C③：口味照原样回填（服务端已把「标准」归一成 `''`）。
    tone: typeof p.tone === 'string' ? p.tone : '',
    // 🆕 批 C②：老后端没有这个字段 ⇒ `undefined` ⇒ 当**开**（与列的默认值一致，
    // ⛔ 别折成 false：那会让"没这个字段"显示成"已关"）。
    notify_on_failure: p.notify_on_failure !== false,
    // 🆕 批 B：覆盖里**有这个键**才回填，没有 = 跟随模板（⛔ 用 `!!` 折成 `'0'`：
    // 那会把"跟随"焊成"关"，而模板可能是开的）。
    two_pass: typeof (p.spec_override || {}).enable_two_pass_narrative === 'boolean'
      ? ((p.spec_override || {}).enable_two_pass_narrative ? '1' : '0') : '',
    // 🆕 批 3d：计划里存的统计区间原样回填（老后端没有这两列 ⇒ 空串 = 按周期推）。
    range_start: String(p.range_start || ''),
    range_end: String(p.range_end || ''),
  }
  // 打开一条已存计划 = 换了个落点 ⇒ 上一份草稿作废；这份计划的内容就是基线
  draftClear()
  draftMarkClean()
  // 存的绑定可能早就跟槽位维度对不上了（指标改过表 / 模板改过维度）⇒ 一打开就判
  checkAllBound()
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
 *  第二下才真删；换任何一条计划/做任何别的动作都会解除武装。
 *  🔴 第二下之后还有**一档「删除中」**（复用 `busyPlan`，与 `togglePlan` 同一把锁）：
 *  在此之前从点击到那一行消失之间**界面一个字都不变**，网络慢时人会以为没点上而再点一次
 *  —— 第二发 DELETE 回来是 404，提示语是"删除失败"，而它其实已经删掉了。 */
async function delPlan(p) {
  if (busyPlan.value) return
  if (armedDel.value !== p.id) {
    armedDel.value = p.id
    note.value = '再点一次「确认删除」—— 已生成过的报告不会被删，只是以后不再自动跑。'
    return
  }
  armedDel.value = ''
  busyPlan.value = p.id
  note.value = ''
  err.value = ''
  try {
    await app.deleteReportPlan(p.id)
    if (editing.value === p.id) editing.value = ''
    note.value = '已删除计划「' + (p.name || p.report_id) + '」'
    await loadPlans()
  } catch (e) {
    err.value = (e && e.message) || '删除失败'
  } finally {
    busyPlan.value = ''
  }
}

/* 🆕 批 D：打开审计详情（点运行记录一行 / 从已生成回执按 id）。
   一次只开一个：换一条时直接把 `auditRow` 换掉，⛔ 不叠两层。 */
async function openAudit(r) {
  if (!r || !r.id) return
  auditRow.value = r
  audit.value = { state: 'loading', data: null, err: '' }
  try {
    audit.value = { state: 'ok', data: await app.getReportRun(r.id), err: '' }
  } catch (e) {
    audit.value = { state: 'error', data: null, err: (e && e.message) || '' }
  }
}

/* 组件发 `close` ⇒ 只在这里复位取数状态（组件自己负责 Tab / 已复制提示的复位）。 */
function closeAudit() {
  auditRow.value = null
  audit.value = { state: '', data: null, err: '' }
}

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
