<template>
  <div class="skv-view">
    <!-- 🆕 2026-10-05（用户）：「上传技能」⇒「技能管理」。侧栏那一项同批改，
         两处必须**逐字相同** —— 点进去标题却是另一个名字，会被读成"进错了页"。 -->
    <h2 class="page-title">技能管理</h2>
    <!-- 🆕 2026-11-26（客户侧可用性批）：第二句原来在解释"系统提示词""技能的组"，
         客户不知道那在哪。改成一句能照做的话：装完还要去哪个屏勾一下。 -->
    <p class="page-intro">
      把一个技能包（zip）装上平台 —— 包内一个 <code>SKILL.md</code> 写明它是什么。
      <span class="skv-dim">装上来只是「平台有了这条」；要让某个空间真的用上，还得在「对话」屏左侧的「技能」组里勾选。</span>
    </p>

    <!-- 🔄 2026-10-05（用户）：「**去工作台勾选**」那颗按钮 + 它旁边那句说明**整块撤掉**。
         它原先在这里的理由是"本屏是超管装完之后停下来说'然后呢'的地方"—— 但上面那句
         `<p>` 里已经写着同一件事（「要让它进某个空间的系统提示词，还得在工作台的
         「技能」组里勾上」），两块说同一件事 ⇒ 撤掉重复的那一块。
         ⚠️ 撤掉的是**入口**（那颗按钮），⛔ 不是那句话本身：信息仍在上面那段 `<p>` 里
         （`skillsupload_struct_check` 有一条断言逐字盯着它，撤这里不会让它变绿或变红）。
         ⛔ 别顺手加回来：要加，先想清楚它跟上面那段 `<p>` 的关系（重复就是坏味道，
         而这里已经不是第一次为了同一个理由动这块地方了）。 -->

    <!-- 🔴 与「统计」屏（`AgentStatsView.vue` 的 `.stv-scope`）同一条纪律：
         这一屏画的是**平台级**的东西 —— 装进来的技能对**全部空间**可见（各空间再各自勾选），
         所以它不属于任何一个空间的配置面。不说出来，管理员会以为"只影响我这个空间"。 -->
    <div class="skv-scope">
      <span v-html="Icons.shield" class="skv-scope-ico"></span>
      <div>
        <b>这是平台级操作</b> —— 装上的技能对<b>全部空间</b>可见，各空间再各自勾选启用。
        <span class="skv-dim">仅超管可见（服务端按超管判定，非超管打开本屏会读到 403）。</span>
      </div>
    </div>

    <!-- ══ 上传卡 ══════════════════════════════════════════════════════════
         🆕 2026-10-05：**整张卡是拖拽落点**（`@drop` 挂在卡上，⛔ 不是挂在按钮上）
         —— 拖拽时鼠标的自然落点就是"那张写着上传的卡"，而一颗 11px 的按钮太窄，
         拖过去多半会掉在卡上的别处，那时什么都不会发生。
         🔴 `@dragover.prevent` **不是可选的**：不 `preventDefault`，浏览器按默认行为
         处理（把这个文件**打开**），`drop` 事件根本不触发 —— 表现为"拖进去没反应，
         反而跳走了"。 -->
    <div class="skv-card" :class="{ 'skv-drop': dragOn }"
         @dragover.prevent="dragOn = true" @dragleave="dragOn = false" @drop.prevent="onDrop">
      <div class="skv-card-h">
        <span v-html="Icons.upload" class="skv-h-ico"></span>
        <span>上传技能包</span>
      </div>
      <div class="skv-row">
        <label class="skv-check">
          <input type="checkbox" v-model="overwrite">覆盖同 id 的已装技能
        </label>
        <button class="tk-btn primary" @click="pickZip" :disabled="uploading">
          <span v-if="uploading" class="tk-spin" style="width:11px;height:11px"></span>
          {{ uploading ? '上传中…' : '选择 zip 并上传' }}
        </button>
        <!-- ⚠️ 这句话是**拖拽功能的唯一可发现性来源**：不给字的话没人会去试，
             而这个功能的价值恰恰在"手上已经开着一个压缩包"的时候。 -->
        <span class="skv-dim">或把 zip 直接拖到这张卡上</span>
      </div>
      <!-- 🔴 提示归**调用点**（`stores/app.js::api()` 自己一字不弹）—— 这是本仓
           反馈层的既有纪律，⛔ 别把成功/失败提示搬进 store。 -->
      <div v-if="msg" class="skv-msg" :class="msgOk ? 'ok' : 'err'">{{ msg }}</div>

      <!-- ⚠️ 这一屏的**上限口径来自服务端**（`max_skills` / `max_description_chars` /
           `max_body_chars` 就在 GET 的响应里）：写死一份 = 第二个事实源，后端一改这里就说谎。
           ⛔ 也**不**在这里写 zip 的字节上限 —— 它没随响应下发，而 400 的提示里已经写清了
           （宁可不写，也不编一个数）。这条与门户那份是逐字同一条纪律。 -->
      <!-- 🆕 2026-10-05：两段说明**折进 `<details>`**（用户：「上传技能的提示信息太长了，
           折叠起来吧，你可以看下其他 tab 页面咋做的」）。原先它们常显，合计约 260 字，
           是本屏常显文字最多的一块，而只有在"第一次打包"时用得到。做法照
           `AgentStatsView` 的 `.stv-more`（同一件事：长口径说明折进原生 `<details>`
           —— 本仓零折叠库，summary 的语义 / 键盘操作 / aria 展开态全白送）。
           🔴 **`<summary>` 里必须是结论**：本仓那条既定纪律是"**收的是依据、不是结论**"
           （`ExtSkillForm` 第四十六批同款）。收起态若只剩一个组名，管理员就少了
           "要不要先把 version 升上去"这个判据 —— 而那恰恰是他此刻要决定的事。
           🔴 `class="skv-help"` 必须挂在 `<details>` **自己**身上：`agent.css` 那几条
           都是子选择器（`.skv-help>summary`），中间套一层 wrapper 就**静默不匹配**，
           而 build 与大部分断言照旧全绿（`.ext-fold` / `.proc` 踩过的同款）。 -->
      <details class="skv-help">
        <summary><span>包内必须有一个 <code>SKILL.md</code>（格式与上限）</span></summary>
        <div class="skv-help-in">
          包内必须有一个 <code>SKILL.md</code>（开头一段 YAML：<code>id</code> / <code>name</code> /
          <code>description</code> / <code>version</code>）。同类 zip 会被当场校验（防目录穿越、
          防符号链接、防解压炸弹），不合规一律拒收。
          <template v-if="maxSkills">上限：最多 <strong>{{ maxSkills }}</strong> 条 ·
            说明 ≤ <strong>{{ limits.maxDescriptionChars || '—' }}</strong> 字 ·
            正文 ≤ <strong>{{ limits.maxBodyChars || '—' }}</strong> 字。</template>
        </div>
      </details>

      <!-- 🔴 这条**必须写在按下按钮之前**：同 id 同 version 换内容会被服务端拒，
           而拒绝理由（"改回原来的内容，或把 version 升上去"）如果只在失败之后才
           出现，管理员的第一反应是"平台抽风了"，然后重传同一个包（再被拒一次）。
           与服务端那句 `SkillInstallError` **说的是同一件事**，⛔ 别只留一边。
           ⚠️ 折起来之后这条纪律**全靠 `<summary>` 兜住**：结论 + 出路都摆在它上面，
           展开才看"为什么"。⛔ 别把 summary 简化成"版本规矩"三个字 —— 那正好把这句
           "必须写在按下按钮之前"作废：收起态看不见，等于又变回"只在失败之后才说"。
           （`skillsupload_struct_check.js` 有一条判据钉着这件事。） -->
      <details class="skv-help">
        <summary><span><strong>同一个版本号的内容必须一字不变</strong> —— 改了内容就升 <code>version</code> 再传</span></summary>
        <div class="skv-help-in">
          装过的 id + version 再传一次、而正文或附件改了，会被<b>拒收</b>
          （不然按版本号归类的历史记录会混进两套正文，事后看不出来）。
          改过内容就把 <code>SKILL.md</code> 里的 <code>version</code> 升上去再传，
          并在上面勾「覆盖同 id 的已装技能」。
        </div>
      </details>
    </div>

    <!-- 🔴 「盘上有目录、却读不出来」必须有一处看得见（同 `catalog.unknown_ids` 的理由）：
         没有它，用户会以为"我传过了"，而实际是某个字节让它没成为一条技能。 -->
    <div v-if="problems.length" class="skv-card skv-card-bad">
      <div class="skv-card-h bad">
        <span v-html="Icons.alert" class="skv-h-ico"></span>
        <span>读不出来的目录 ({{ problems.length }})</span>
      </div>
      <ul class="skv-problems">
        <li v-for="p in problems" :key="p">{{ p }}</li>
      </ul>
    </div>

    <!-- ══ 已装清单 ════════════════════════════════════════════════════════ -->
    <div class="skv-card">
      <div class="skv-card-h">
        <!-- 🆕 2026-10-05：与侧栏那一档**同一个** `Icons.cube`（一个立方体 = 一包技能）。
             ⛔ 别用上面那张上传卡的 `upload`（上箭头）：那说的是**往里塞这个动作**，
             这张卡说的是**已经装好的东西** —— 两个卡头长得一样，用户就分不出哪张是哪张。 -->
        <span v-html="Icons.cube" class="skv-h-ico"></span>
        <span>已装技能 ({{ rows.length }})</span>
        <!-- 🔴 与「外部工具」屏那两颗**同形**（`Icons.doc` + 选中数）：同一个动作
             在两个屏上长得不一样，会被读成两件不同的事。
             ⚠️ 选中 N 条 = **N 次下载**（一条技能一个 zip，见下面 `exportPicked`）。 -->
        <!-- 🆕 2026-10-05（用户：「这个导出选中应该放在刷新按钮的左边，列表的右上角。
             然后默认是隐藏的」）：两颗键**同属一个贴右的组** —— `margin-left:auto`
             （`.skv-h-act`）挪到**这一个恒在的外层 div** 上，⛔ 两颗自己都不挂。
             🔴 三种挂法只有这一种对，另两种都是**静默错位**（屏上看着只是"位置有点怪"）：
               · auto 挂「导出选中」⇒ 它带 `v-if`，没勾选时它一消失，刷新掉回标题右边；
               · auto 挂「刷新」⇒ 没勾选时对，一勾上「导出选中」就落在**标题后头**
                 —— 它在 DOM 里排在前面，可贴右是那块 auto 空档在它**右边**撑出来的；
               · auto 挂这个外层 div ⇒ 两种状态下两颗都**整体贴右**，左右次序即 DOM 次序。
             ⛔ 别把这层 div 拆掉、也别把 auto 挪回某一颗键上。 -->
        <div class="skv-h-act skv-h-grp">
          <!-- 🔄 2026-10-05：`v-if` 由 `rows.length` 改成 `picked.length` —— **默认隐藏**，
               勾上至少一条才出现（勾了才有得导）。⚠️ 那个 N 与它同源，都是**直接读选中集**，
               ⛔ 不另存一个数（存了会与勾选态漂开）。
               ⚠️ 与「刷新」的**次序有讲究**：导出在左、刷新在右（用户点名）。 -->
          <button v-if="picked.length" class="tk-btn sm"
                  :disabled="exporting" @click="exportPicked">
            <span v-html="Icons.doc"></span> 导出选中（{{ picked.length }}）
          </button>
          <!-- 🆕 2026-10-05：这颗「刷新」是本屏**唯一**的重读入口 —— 在此之前 `load()`
               只在 `onMounted` 与上传/卸载之后跑 ⇒ 别的超管刚传了一条、或盘上新冒出一个
               「读不出来的目录」，你这一屏**永远看不到**，只能切走再切回。
               （对照：统计屏 `.stv-bar` 那颗、效果评估屏 ③ 卡头那颗 —— 三张平台屏里
               只有这一张没有。）
               ⚠️ 它是 `.skv-h-grp` 里**恒在**的那一颗（对照那颗带 `v-if` 的）——
               整个组的贴右**不靠它**，靠外层那层 auto（见上）。 -->
          <button class="tk-btn sm" :disabled="state === 'loading'" @click="load()">
            <span v-html="Icons.refresh"></span> 刷新
          </button>
        </div>
      </div>

      <!-- 🔴 三态：**别让「还没读到」渲染成「一条都没有」** —— 本仓反复吃过的形状。
           本屏尤其致命：一个假空态会让人以为"上传失败了"，然后重传一次。 -->
      <div v-if="state === 'loading'" class="empty-fill mid">
        <span class="tk-spin" style="width:14px;height:14px"></span>
        <div style="margin-top:10px">正在读取已装技能…</div>
      </div>

      <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div><b>读取失败</b><br>{{ msg }}</div>
      </div>

      <div v-else-if="!rows.length" class="empty-fill">
        <div class="empty-ico" v-html="Icons.upload"></div>
        <div class="eh">平台还没有上传过技能</div>
        <div class="es">用上面的「选择 zip 并上传」装第一条 —— 它随后会出现在每个工作台左栏的「技能」组里。</div>
      </div>

      <!-- 🔴 表宽是**固定 px** 合计出来的（8 列 ~784）⇒ 侧栏展开 + 窄窗下必然超出行宽。
           不包这一层，横向溢出会让**整屏**（连同标题）被横拖走 —— `.skv-view` 自己
           带 `overflow-y:auto`，`overflow-x` 因此计算成 `auto`。见 `agent.css::.tk-scroll-x`。
           🆕 2026-10-05：外面再套一层 `<template v-else>` 好把**换页栏**放进同一个分支
           （⛔ 用 `<template>` 而**不是**再加一个 `<div>`：多一层块级 div 对布局没有意义，
           而 `.tk-scroll-x` 的宽度仍由 `.skv-view` 给）。 -->
      <template v-else>
      <div class="tk-scroll-x">
        <table class="skv-table">
          <thead><tr>
            <th style="width:34px">
              <!-- ⚠️ 全选走 `@change`，⛔ 不是 `@click`：`@click` 在"勾上"这件事上
                   与浏览器自己的 toggle 抢同一个动作（本仓在服务级导出那批踩过，
                   现场是**永远勾不上**）。`@change` 才是状态落定之后那一次。
                   🔄 2026-10-05 起它是**「全选本页」**（⛔ 不再是全量）：有了换页之后
                   "勾上表头"却把另外几页也勾走，是这一屏最容易被误读的一处。
                   照抄爬虫「任务历史」那颗（`TasksView.vue` 的 `title="全选本页任务"`）。
                   ⚠️ `:checked` 读 `allPagePicked`（本页满选）；**半选态**是原生属性、
                   `v-bind` 绑不了 ⇒ 由 `headSel` + 一条 `watch` 写 `indeterminate`。 -->
              <input ref="headSel" type="checkbox" :checked="allPagePicked"
                     @change="togglePage($event)" title="全选本页">
            </th>
            <th style="width:150px">名称</th>
            <th style="width:150px">id</th>
            <th style="width:88px">版本</th>
            <th>说明</th>
            <th style="width:130px">包内文件</th>
            <th style="width:80px">正文字数</th>
            <th style="width:250px">操作</th>
          </tr></thead>
          <tbody>
            <tr v-for="s in paged" :key="s.id">
              <td><input type="checkbox" :value="s.id" v-model="picked"></td>
              <td><span class="skv-nm">{{ s.name || s.id }}</span></td>
              <td><code class="skv-id">{{ s.id }}</code></td>
              <!-- 🆕 2026-10-05（用户：「技能版本这个字段……现在是空的」）：这一格以前是
                   `s.version || '—'` ⇒ 未版本化（`SKILL.md` 没写 version，一条合法状态）
                   的技能**整格是空的**，读起来像坏了 / 没填。
                   🔴 **改法是换显示，⛔ 不是补一个 `1.0.0` 默认值**：那等于替作者声明一件
                   他没声明的事，会把「同一个版本号的内容必须一字不变」那道闸重新武装成
                   最糟的形状 —— 下次改了正文再传，报错让他去升 `SKILL.md` 里的 `version`，
                   而那个文件里**根本没有这一行**（取舍记在 `uploaded.build_id` 的 docstring）。
                   ⇒ 未版本化时显示服务端算的 `s.build`（内容摘要前 8 位）：
                     · **恒有值**（算不出来服务端也给 `unknown`，⛔ 不是空串）；
                     · **内容真变了才变**（它是摘要，不是计数器 —— 原样重传记号不动）；
                     · 与运行记录 `agent_turns.skill_versions` 里的 `未版本化+<同一串>`
                       **逐字相同** ⇒ 拿这一栏能对上一次运行到底用的哪份正文。
                   ⚠️ 🔴 **它不是版本号**：⛔ 别拿它排序、⛔ 别拿它判"谁更新"
                   （版本比较在上传技能这条线上**根本不存在**，只有语义包那边有 `is_newer`）。 -->
              <td class="skv-c">
                <template v-if="s.version">{{ s.version }}</template>
                <code v-else class="skv-build"
                      title="这条技能没写 version。这是它内容摘要的前 8 位 —— 正文或附件一改就变，与运行记录里的「未版本化+这个号」对得上">{{ s.build || 'unknown' }}</code>
              </td>
              <td class="skv-c skv-desc">{{ s.description || '—' }}</td>
              <td class="skv-c">{{ (s.files || []).join('、') || '—' }}</td>
              <td class="skv-c">{{ s.body_chars }}</td>
              <td style="white-space:nowrap">
                <!-- 🆕 2026-10-05（用户：「那个已装技能的操作列，里面三个按钮分别 hover 时
                     添加不同颜色」）：操作列三颗键**各占一个色相**，复用的全是 `agent.css`
                     里既有的档（⛔ 本批**没有**新增任何色对 / CSS 规则）：
                        · 导出    → `.go`     蓝   （主操作：把东西拿到手）
                        · 复制 id → `.leave`  琥珀 （轻量、无害）
                        · 卸载    → `.danger` 红   （本屏唯一不可撤销的那一件）
                     🔴 琥珀在本仓的既有含义是「轻量**终止**」（结束对话、但采集照跑完）。
                     用在这里是用户 2026-10-05 拍的选择，本屏没有"结束/终止"那件事
                     ⇒ 同屏不撞义。⛔ **别把这个映射抄去别的屏**：那边一旦有"结束对话"这类
                     动作，琥珀就一色两义了（本仓"一键一义"是硬约束）。
                     ⚠️ 三条 hover 填充的对比度由
                     `tests/test_agent_css_scale.py::test_三颗键的_hover_填充各自达_AA` 现算把守
                     —— 本批一个 CSS 字节都没改，那条断言照旧覆盖这三档。
                     🔴 导出**没有二次确认**（卸载才有）：它只读、盘上一个字节都不动，
                     而且浏览器自己还有"另存为"那一步。给它加确认 = 让安全的动作
                     比危险的动作更贵，用户会学会闭着眼点"确定"。 -->
                <button class="tk-btn go sm" :disabled="exporting" @click="exportOne(s)">
                  <span v-html="Icons.doc"></span> 导出
                </button>
                <!-- 🆕 复制 id：这串 id 是**要填到别处去**的（工作台左栏的技能组、
                     外部配置、接口调用），手选那几行 `code` 很容易漏字符。
                     🔴 走 `lib/clipboard.js`（⛔ 不自己写 `navigator.clipboard`）：
                     本平台是 `http://<内网 IP>:8000` 部署，那个 API **只在安全上下文里存在**
                     ⇒ 只写现代 API 的那句会**静默失效**。图标 `Icons.copy`。
                     🔄 2026-10-05（用户：「点击不要右上角 toast，直接原按键显示已复制即可」）：
                     成功反馈**就地**落在这颗键上（文字与描边转绿、图标撤掉，2.4 秒回落）。
                     🔴 两条既有口径都支持这么做，⛔ 不是"顺手改的"：
                       ① `ChatView::copyAnswer` 那条注释写死了——「复制成功**不需要任何人
                          改行为**」，而 `crawl-no-toast-policy` 判据正是"用户据此改行为才弹"；
                          那儿只有**失败**才 `app.t`。**失败仍然弹**（见 `copyId`）。
                       ② 顶栏 toast 会盖在**屏幕右上角**，而用户的眼睛此刻正落在**这一行**上
                          —— 越远越容易错过，"我刚点的那颗键变了吗"才是最省事的确认。
                     ⚠️ 标记存的是 **id**（`copiedId`）⛔ 不是布尔：一行一个标记，且同一时刻
                       只会亮**一颗**（复制另一行时 `copiedId` 被覆盖 ⇒ 上一颗自己灭）。
                     ⚠️ 图标在"已复制"态**撤掉**（与 `ChatView` 那颗逐字同款）：
                       图标 + 「已复制」两段会把键撑宽，而它右边还挨着「卸载」。 -->
                <button class="tk-btn leave sm" @click="copyId(s.id)"
                        :style="copiedId === s.id
                          ? 'color:var(--c-success);border-color:var(--c-success)' : ''">
                  <span v-if="copiedId !== s.id" v-html="Icons.copy"></span>
                  {{ copiedId === s.id ? '已复制' : '复制 id' }}
                </button>
                <!-- 🔄 2026-10-05（用户：「卸载，弄成武装，初次点击文字变成确认卸载，二次点击才删除」）：
                     原先那套「确定卸载？ [确认] [取消]」被换成本仓的**两击武装**（`lib/arm.js`，
                     与 `ExtView` 那四颗删除键**同一个装置**）。换掉它有三条理由：
                       ① 多一颗「取消」= 一次误点之后还得再找一次按钮才能退出，
                          而"反悔"的成本（再点一次「卸载」）本来就比它低；
                       ② `arm.js` **4s 无第二击自动撤防**，比常驻一个待确认框更不容易留成"忘了关"；
                       ③ 本仓的成语是「**红实心只有一个意思：已武装**」—— 原来那种「确定卸载？」
                          与武装态是两套"待删"长相，同一屏里出现两种，成语就散了。
                     🔴 键统一 `String(s.id)`：`press()` 内部按 `===` 比。技能 id 是**用户可控的
                     字符串**，现在传原始值也照样算得出，但这个 String 是为了将来某个 id 恰好
                     长得像数字时，不会出现"两次都判成第一击"那种**静默不删**。
                     ⚠️ 武装态里图标**撤掉**（与 `ExtView` 那几颗逐字同款）：垃圾桶 + 「确认卸载」
                     两段会把键撑宽，而首击那一下最怕的就是"键跳了、第二击落空"。 -->
                <button class="tk-btn danger sm" :class="armed === String(s.id) ? 'arm-on' : ''"
                        @click="uninstall(s.id)"
                        :title="armed === String(s.id) ? '再点一次确认卸载' : '卸载这条技能（直接删盘上的目录，不可撤销）'">
                  <span v-if="armed === String(s.id)" class="arm-txt">确认卸载</span>
                  <span v-else><span v-html="Icons.trash"></span> 卸载</span>
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <!-- 🆕 2026-10-05 换页栏（用户：「能学习外部工具 tab 页，也加上换页控件，一样的样式即可」）——
           八件逐字照搬 `ToolsView.vue` 的 `.tv-pager`（那一版又是照抄爬虫「任务历史」
           的 `.pagination`）：共 N 条 / ◀ 上一页 / 「第 X 页」药丸 / / 共 Y 页 /
           下一页 ▶ / 跳至 / [输入] / 页。**类名换前缀**（`.skv-pg-*`）：`tv-` 是
           ToolsView 的，而 `tp-` 在本文件所属的 `agent.css` 里**已被 TracePanel 占了**。
           🔴 **放在 `.tk-scroll-x` 之外**：那是横向滚动容器，换页栏跟着横拖走是荒谬的。
           🔴 **唯一与 ToolsView 不同的一处**：那边每页条数**量行区实测**
           （`measurePageSize`，因为它的清单卡是**定高**、行区自己滚）；这一屏是
           **整屏一个滚动条**（`.skv-view{overflow-y:auto}`，见上面 `.tk-scroll-x` 那段），
           没有"行区可用高"可量 ⇒ 固定 **10 条**。⚠️ 与爬虫「站点卡」同档
           （那边也写死每页 10 条）。⛔ 别为它加 `<select>` 手选档：那会多出第二份事实源。
           🔴 `v-if="totalPages > 1"`（🔄 2026-10-05 用户：「如果条数不多，就不需要换页，
           可以先不用展示」）—— **只有真需要翻的时候才出现**：
             · 一条都没有时行区已经是大字空态，摆一条"第 1 / 1 页"就是给空清单发号施令；
             · 装到 3 条、8 条时同样不摆 —— 那些情况下它**一件都点不动**
               （两颗键都 `disabled`、跳页框跳到哪都是第 1 页），却要占掉表下一整行。
           ⚠️ 判据是 **`totalPages > 1`**，⛔ **不是 `rows.length > PAGE_SIZE`** ——
           两者今天等价，但前者把"几页"这件事**只留在 `totalPages` 一处**；
           写成后者就是第二份"每页几条"的真值源，改 `PAGE_SIZE` 时静默失配。
           ⚠️ 「共 N 条」读 `rows.length`（**读到的总数**）⛔ 不是 `paged.length`（那是
           本页条数）—— 后者会让"共 10 条"永远不变。 -->
      <div v-if="totalPages > 1" class="skv-pager">
        <span class="skv-pg-total">共 {{ rows.length }} 条</span>
        <button type="button" class="skv-pg-b" :disabled="page <= 1"
                @click="gotoPage(page - 1)">◀ 上一页</button>
        <span class="skv-pg-pill">第 {{ page }} 页</span>
        <span class="skv-pg-gap">/ 共 {{ totalPages }} 页</span>
        <button type="button" class="skv-pg-b" :disabled="page >= totalPages"
                @click="gotoPage(page + 1)">下一页 ▶</button>
        <span class="skv-pg-goto">跳至</span>
        <input v-model.number="jumpPage" class="skv-pg-in" :placeholder="String(page)"
               aria-label="跳到指定页" @keyup.enter="goJump" @keyup.esc="jumpPage = null">
        <span class="skv-pg-gap">页</span>
      </div>
      </template>

      <!-- 🔄 2026-10-05：这块常显提示（「卸载是直接删掉这个目录、不检查谁在用；
           勾过它的空间会变成『勾了但平台没有这条技能』」）**按用户要求去掉**。
           ⚠️ 去掉的只是**这块字**，事实一个字没变：卸载仍是**真删目录**、仍**不检查引用面**
           （`uploaded.uninstall` 的拍板），被勾过它的空间也仍会照旧显示。
           想知道后果的人在两处还看得到 ——
             ① 操作列那颗键自己的 `title`：「卸载这条技能（直接删盘上的目录，不可撤销）」；
             ② 空间侧：`AgentConfigPanel` 会列出「本空间还存着 N 条平台已撤下的技能」
                （`card.py::unknown_ids`）。
           ⛔ 别把这一整块又贴回来 —— 结构检查④g 有一条负断言盯着。 -->
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { copyText } from '../lib/clipboard.js'
import { useArmConfirm } from '../lib/arm.js'

const app = useAppStore()

const rows = ref([])
const problems = ref([])
const maxSkills = ref(0)
/* 🔴 两个上限**照服务端原样存放**（缺键就是 `undefined`，界面上画 `—`）：
   给个兜底数字会让"服务端没下发"与"服务端说 200"长得一样。 */
const limits = ref({ maxDescriptionChars: undefined, maxBodyChars: undefined })

/* `state` 只描述**清单**的三态；上传/卸载的提示走 `msg` + `msgOk` ——
   两者会同时出现在屏上（上传失败时清单可能是好的），⛔ 别合成一个。 */
const state = ref('loading')
const msg = ref('')
const msgOk = ref(false)

const uploading = ref(false)
const overwrite = ref(false)
/* 🆕 2026-10-05：卸载改成**两击武装**（用户：「初次点击文字变成确认卸载，二次点击才删除」）。
   ⛔ `deletingId` 那个 `ref` 随之删掉了 —— 它是"常驻待确认框"那套的载体，
   留着会变成第二个"当前待删 id"的真值源（`armed` 才是），两者不同步就是静默的谎。
   🔴 键 = `String(s.id)`，模板与这里**必须逐字同形**（`press()` 按 `===` 比）。 */
const { armed, press } = useArmConfirm()

/* 多选导出的选中集（存 **id**，⛔ 不存行对象：`load()` 之后行对象会整批换新的，
   存对象会让"选中态"在刷新后静默失效 —— 界面上看着还勾着、导出的却是空集）。 */
const picked = ref([])
const exporting = ref(false)
/* 「复制 id」就地反馈的标记：存 **id**（见 `copyId`）—— 一行一个，同刻只亮一颗。 */
const copiedId = ref(null)

/* ── 换页（🆕 2026-10-05 用户：「能学习外部工具 tab 页，也加上换页控件，一样的样式即可」）──
   🔴 每页条数是**固定 10**，⛔ 不照 ToolsView 那套"量行区实测"：那一套成立的前提是
   清单卡**定高**、行区自己滚（`measurePageSize` 抬头写着这件事）；这一屏是
   **整屏一个滚动条**（`.skv-view{overflow-y:auto}`）⇒ 量不出"行区可用高"，
   硬搬会得到一个自我指涉的数（行数 → 页高 → 行数）。档位与爬虫「站点卡」一致。
   🔴 `pageSize` 是**常量**、⛔ 不是 `ref`：它没有第二个写面，做成 ref 只会让人以为
   哪块 UI 能改它（这一屏刻意**没有**手选条数的 `<select>`）。
   ⚠️ `rows.length === 0` 时 `totalPages` 仍会算出 1（`Math.max(1, …)`）——
   那是故意的：换页栏本身由 `v-if="rows.length"` 挡在空清单之外，而 `第 1 / 1 页`
   在"刚好一条"时是**对的**。⛔ 别把它改成 0。 */
const PAGE_SIZE = 10
const page = ref(1)
const totalPages = computed(() =>
  Math.max(1, Math.ceil(rows.value.length / PAGE_SIZE)))
const paged = computed(() =>
  rows.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE))
/* 🔴 夹取**只此一处**（照 `ToolsView.gotoPage` 那条纪律）：`goJump` 只取整、
   夹取全交给它，⛔ 别在两处各夹一遍 —— 两份边界规则迟早有一份是旧的。 */
function gotoPage(n) { page.value = Math.min(Math.max(1, n), totalPages.value) }
const jumpPage = ref(null)
function goJump() {
  const n = Math.round(Number(jumpPage.value) || 1)
  jumpPage.value = null
  if (n !== page.value) gotoPage(n)
}
/* 条数变小（刷新后少了 / 卸载掉最后一条）时把越界的页码夹回来 —— 少了它，用户在第 3 页
   卸载掉本页仅剩的那条，会停在一个**不存在的页码**上：行区空着、而换页栏还写着"第 3 / 2 页"。 */
watch(totalPages, n => { if (page.value > n) page.value = n })

/* 🔄 2026-10-05：全选从**全量**改成**本页**（用户：「一样的样式即可」⇒ 形状照爬虫
   「任务历史」`TasksView.vue` 那颗 `title="全选本页任务"`）。
   🔴 理由不是"好看"：有了换页之后，表头那颗勾上却把**另外几页**也勾走，是这一屏
   最容易被误读的一处 —— 而「导出选中（N）」那个 N 会跟着跳到 50，用户根本看不到
   自己"还选了谁"。⚠️ 选中集 `picked` 仍**跨页保留**（翻回来勾还亮着）：这是刻意的，
   否则"先在第 2 页挑两条、再回第 1 页挑一条"就做不到。 */
const allPagePicked = computed(() =>
  paged.value.length > 0 && paged.value.every(s => picked.value.includes(s.id)))

function togglePage(e) {
  const s = new Set(picked.value)
  for (const r of paged.value) {
    if (e.target.checked) s.add(r.id)
    else s.delete(r.id)
  }
  picked.value = [...s]
}

/* 表头复选框的**半选态**：`indeterminate` 是原生属性、`v-bind` 绑不上（只有
   `checked/selected/value` 那几个受控属性有 `:prop`），照爬虫那版用 `ref` + 一条 `watch`
   手写。⚠️ 依赖里必须有 `page`：翻页后本页换了一批行，半选态要跟着重算。 */
const headSel = ref(null)
watch([picked, page, rows], () => {
  if (!headSel.value) return
  const on = paged.value.filter(s => picked.value.includes(s.id)).length
  headSel.value.indeterminate = on > 0 && on < paged.value.length
}, { deep: true })

/* 🔴 **逐条发请求**：后端 `GET .../skills/{id}/export` 一次只导**一条**
   （包根有且只有一个 `SKILL.md`，`zipguard.read_pack:220` 卡死了这个形状）
   ⇒ "选中 3 条"就是 3 次下载。⛔ 别"优化"成打一次拿回一个合并包：
   那个包 `read_pack` 根本读不回来，而现场是"导出成功、导入失败"。
   ⚠️ **串行**，⛔ 不 `Promise.all`：同源并发下载会互相打断（后一个把前一个顶掉），
   "选了 5 条只下来 1 个"不会有任何提示。 */
async function exportPicked() {
  for (const id of [...picked.value]) {
    const s = rows.value.find(x => x.id === id)
    if (s) await exportOne(s)
  }
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = filename
  document.body.appendChild(a); a.click(); a.remove()
  /* ⚠️ `revokeObjectURL` **不能同步调**：那样 URL 在浏览器真正开始下载之前就
     失效了，部分浏览器会直接**取消**这次下载（而界面上什么都不会说）。 */
  setTimeout(() => URL.revokeObjectURL(url), 60000)
}

async function exportOne(s) {
  exporting.value = true
  try {
    const d = await app.exportSkillZip(s.id)
    saveBlob(d.blob, d.filename)
  } catch (e) {
    /* ⚠️ 提示归**调用点**（`api()` 自己一字不弹）—— 本文件既有纪律，⛔ 别搬进 store。
       失败走 `app.t`（顶栏），因为下载**没有自己的行内提示位**：不报的话
       用户看到的就是"点了没反应"。 */
    app.t(((e && e.message) || ('导出失败：' + s.id)), 'error')
  }
  exporting.value = false
}

async function load() {
  state.value = 'loading'
  msg.value = ''
  try {
    const d = await app.listUploadedSkills()
    // ⚠️ 两个数组都按 `Array.isArray` 收：形状坏掉时显示空表，也好过在渲染里炸掉整屏。
    rows.value = Array.isArray(d.skills) ? d.skills : []
    problems.value = Array.isArray(d.problems) ? d.problems : []
    maxSkills.value = typeof d.max_skills === 'number' ? d.max_skills : 0
    limits.value = {
      maxDescriptionChars: d.max_description_chars,
      maxBodyChars: d.max_body_chars,
    }
    /* 🔴 刷新后**把已经不存在的 id 从选中集里剪掉**：卸载过的 id 留在里面会让
       「导出选中（N）」那个 N 说谎 —— 点下去只会静默少导一个，而界面上数得对。 */
    const alive = new Set(rows.value.map(s => s.id))
    picked.value = picked.value.filter(id => alive.has(id))
    state.value = 'ok'
  } catch (e) {
    /* 🔴 失败时**必须把旧清单清掉**，⛔ 不能留着上一次的：403 之后留在屏幕上的那份
       看起来与成功一模一样（用户会以为平台真有这些技能）。这条是从门户那份
       `loadAgentSkills` 逐字继承的判据，⛔ 别因为"这次是 SPA"就省掉。 */
    rows.value = []; problems.value = []
    state.value = 'error'
    msg.value = (e && e.status === 403) ? '无权查看（本屏仅超级管理员）'
      : ((e && e.message) || '清单读取失败')
  }
}

function pickZip() {
  const input = document.createElement('input')
  input.type = 'file'; input.accept = '.zip'
  input.onchange = () => { const f = input.files[0]; if (f) upload(f) }
  input.click()
}

/* 🆕 拖拽上传（2026-10-05）。`dragOn` 只管**高亮**，⛔ 不参与任何判断。
   ⚠️ 已知的观感小毛病：在卡内的子元素之间移动时 `dragleave` 会闪一下 ——
   靠 `@dragover` 下一帧再置真，肉眼看是"边框闪了一下"。要彻底消掉得数
   `dragenter`/`dragleave` 配对数，收益不值那个复杂度。 */
const dragOn = ref(false)

function onDrop(e) {
  dragOn.value = false
  /* 上传中**静默忽略**（那颗按钮也是 `:disabled`）—— 同时进两个包会让
     "装上了哪一条"这句话变成谎话。 */
  if (uploading.value) return
  const files = (e.dataTransfer && e.dataTransfer.files) || []
  /* 🔴 只收**一个**：包根有且只有一个 `SKILL.md`（`zipguard.read_pack` 卡死了这个形状）
     ⇒ 收了多个却只传第一个 = 静默丢掉用户手里另外那几个包。 */
  if (files.length !== 1) { msgOk.value = false; msg.value = '一次只能拖一个 zip'; return }
  const f = files[0]
  /* ⚠️ 后缀判断**只在这里**做：`pickZip` 靠 `accept=".zip"` 让系统文件框筛，
     而**拖拽不受 `accept` 约束** ⇒ 不判的话会拿一个别的压缩包去撞服务端，
     回来的提示是"包格式不对"这种查不到点上的话。 */
  if (!/\.zip$/i.test(f.name)) { msgOk.value = false; msg.value = '只收 .zip：' + f.name; return }
  upload(f)
}

/* 「复制 id」——这串 id 是要**填到别处去**的，手选很容易漏字符。

   🔄 2026-10-05（用户：「点击不要右上角 toast，直接原按键显示已复制即可」）：
   **成功不再弹顶栏**，反馈就地落到**那一颗键**上（文字与描边转绿、图标撤掉，2.4 秒回落）。
   这不是"用户嫌烦"就改的，两条既有口径都指向同一处：
     · `ChatView::copyAnswer` 抬头写着「复制成功**不需要任何人改行为**」，而
       `crawl-no-toast-policy` 的判据正是"用户据此改行为才弹" —— 那儿也只有失败才 `app.t`；
     · 顶栏 toast 在**屏幕右上角**，而眼睛此刻落在**这一行**上；越远越容易错过。
   ⇒ 🔴 **失败仍然弹**（下面那一支原样保留，⛔ 别顺手删）：剪贴板权限被拒 / 非安全上下文 /
   浏览器不支持，三种都表现为"点了没反应"，用户会以为"复制好了"、粘出来是空的
   —— 那是判据「用户据此改变行为才弹」的正例，而且**只有 toast 这一条报路面**
   （那颗键没有自己的错误位）。
   ⚠️ 标记存 **id**（`copiedId`）⛔ 不是布尔、也不是"哪个索引"：复制另一行时它被覆盖
   ⇒ 上一颗**自己**灭掉，同一时刻只会亮一颗（`ChatView` 那条"同时只留一个已复制"同理）。
   ⚠️ 2.4 秒与 `ChatView::copyAnswer` 的 2500ms 是**同一个量级**、刻意不共用常量：
   两屏各活各的，共用会让改一处想不动另一处的人意外。 */
let copyTimer = null
async function copyId(id) {
  const ok = await copyText(id)
  if (!ok) { app.t('复制失败：请手动选中 id。', 'error'); return }
  copiedId.value = id
  if (copyTimer) clearTimeout(copyTimer)
  copyTimer = setTimeout(() => { copiedId.value = null; copyTimer = null }, 2400)
}

async function upload(file) {
  uploading.value = true; msg.value = ''
  try {
    const d = await app.uploadSkillZip(file, overwrite.value)
    /* 🔴 成功提示里带上**装成了哪一条**：重名覆盖时"已上传"与"新装了一条"看起来一样，
       而这两件事对管理员的意义完全不同（覆盖会换掉全平台那条的正文）。 */
    const nm = (d.skill && (d.skill.name || d.skill.id)) || file.name
    /* 🆕 2026-10-05：装一个同 id 的包**不是只有平台在变** —— 勾着它的空间下一步
       就会用上这份新内容（技能正文进的是它们的 `messages[0]`）。服务端在装成功
       之后回吐 `affected_tenants`（见 `admin/agent_skill_routes.py` 那一段），
       这里**只负责说**。
       🔴 判据是 `n > 0`，⛔ **不是** `overwrite.value`：这条数非零的两种情形都要说 ——
         ① 这条本来就在盘上 ⇒ 那些空间**已经在用**，新内容是**替换**；
         ② 这条先前被卸载过、空间侧还留着 id ⇒ 它们**下次提问直接恢复**挂载。
       情形 ② 恰恰出现在**覆盖勾选框没勾**的时候（盘上本来就没有它），
       ⇒ 挂到 `overwrite` 上会漏掉真正没人同意过的那一步。
       ⚠️ `d.affected_tenants` 可能缺（字段没回 / 老后端）⇒ `|| []`：
       缺了就是"少说一句"，⛔ 不报错、也⛔ 不编一个数出来。 */
    const n = ((d && d.affected_tenants) || []).length
    msgOk.value = true
    msg.value = '已装：' + nm + (overwrite.value ? '（覆盖）' : '')
      + (n ? ` —— ⚠️ 有 ${n} 个空间正勾着它，不需要再勾一次，它们下次提问就用这份内容`
           : '')
    await load()
  } catch (e) {
    /* ⚠️ `detail` 是后端写的**人话**（"包过大：上限 20MB" / "SKILL.md 缺 id" 之类），
       `api()` 已经把它取出来放进 `message` —— 原样显示；⛔ 别在这里再包一层
       "上传失败：上传失败"。 */
    msgOk.value = false
    msg.value = (e && e.message) || '上传失败'
  }
  uploading.value = false
}

/** 卸载（**两击**，`lib/arm.js`）：首击只武装（那颗键变红实心 + 文字「确认卸载」），
 *  第二击才真发 `DELETE`。
 *
 *  🔴 `press()` **在第二击里自己撤防**（返回 true 那一支 `arm.js` 内部已清 `armed`）
 *  ⇒ 这里 ⛔ 不要再调一次 `disarm()`，更⛔ 别把 `press()` 挪到请求之后：
 *  那样两次点击会落在**同一个武装态**上，等于单击即删（`ExtView` 那几颗的注释里
 *  记着同一个坑）。
 *  ⚠️ 失败时**不重新武装**：用户拿到一句错误提示，要不要再删由他自己决定 ——
 *  自动重新点亮会让"第二击"变成可重复触发的。 */
async function uninstall(id) {
  if (!press(String(id))) return
  try {
    await app.uninstallSkill(id)
    app.t('已卸载：' + id)
    await load()
  } catch (e) {
    app.t(((e && e.message) || '卸载失败'), 'error')
  }
}

onMounted(load)

/* 🔴 卸载时把「已复制」那个回落计时器清掉（照 `ChatView` 那两颗计时器的同一条纪律）：
   组件没了它还醒着，就会去写一个已经拆掉的组件的 ref。
   ⚠️ 本屏**只此一个**计时器 —— ⛔ 别在这里顺手再加别的东西：新加一个就要在这里
   也加一句 `clearTimeout`，漏掉的那个是静默的（不报错、也不影响别的功能）。 */
onUnmounted(() => { if (copyTimer) { clearTimeout(copyTimer); copyTimer = null } })
</script>
