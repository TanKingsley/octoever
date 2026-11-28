<template>
  <!-- 🔴 这是**内部调试观测面板**（`docs/archive/agent-cockpit-plan.md` §1.2），不是业务界面：
       它读的是 `trace`/`unfinished` 这些排障字段，措辞可以直接用工程术语。
       业务版驾驶舱要另起一份（阶段 3），**别把这个直接改造成那个** ——
       两者的读者不同（这里是排障的人，那里是业务用户），要求的安全边界也不同。

       🔴 它**不做**"反思/思考"视图 —— 这条 **2026-09-24 之后仍然成立**，但理由换了：
       旧理由是"后端恒发 `reasoning: ""`"（那条结论是**错的**，见 `loop.py` 模块头订正：
       被剥掉的是 langchain-openai 的转换层，不是通道性质，现在已接回）。
       新理由是**这份数据本身的性质**：思考是**轮次级、且不落库**的 ——
       `trace` 的每一行只有 `tool/iter/args/ok/elapsed_ms/summary/attempts`，没有思考；
       思考只在实时那一轮经 SSE 推给**对话流**（`ChatView` 里那张「模型思考」卡）。
       ⇒ 面板这里按轮次摆一个"思考"区，对**历史轮次**永远只能是空的，
       那比不做更糟：看的人会以为"模型没思考"。边界行里如实写着。

       🆕 2026-09-26：**这一轮模型说的话（正文）现在落库了**，并显示在每个轮次分组
       标题下面（`.tp-round-say`）。⚠️ 这**没有**推翻上面那条 —— 落的是 `content`
       （模型对外说的话），不是 `reasoning_content`（它的思考）。两者是两种东西，
       而且看到正文那一行的人最容易把前者当成后者 ⇒ 三条注释里都刻意分成两句写
       （模板头 / 边界行第 4 条 / 导出的 `_excluded`），⛔ 别合并回去。 -->
  <aside class="trace-panel">
    <div class="tp-head">
      <!-- 🔴 标题是「Trace 观测」，**不是**「执行轨迹」—— 2026-09-24 用户改的。
           那个旧名字在 `docs/archive/agent-workbench-design.md` 里曾经是**有意保留**的
           （「面板自己那一层的含义仍然准确」），所以那两处记录也一并订正了；
           ⛔ 别照旧文档把它改回去。
           ⚠️ 正文里「执行轨迹回放」那句**不动** —— 它说的是**这份数据的性质**
           （已发生事实的回放，无暂停/续跑），与标题叫什么是两件事。 -->
      <h3>Trace 观测</h3>
      <!-- 导出**永远导全部轮次**（`turn_count` 与筛选无关）—— ⛔ 别改成"导出你看到的那几行"：
           筛完再导，拿到的文件会**静默**缺掉没命中的那些，而排障恰恰要看全量。
           当前筛选只作为 `filter_at_export` 记进文件（"导出时你在看什么"）。 -->
      <button class="tp-export" :disabled="!turns.length" @click="doExport"
              title="导出本线程全部轮次的 trace（当前筛选不影响导出范围）">导出 JSON</button>
    </div>

    <!-- 边界提示行：**收成一行、可展开**（2026-09-24 用户拍的）。
         每一句都是**读这份数据时必须知道的事**，漏一句就会得出错误结论
         （尤其「截断 ≠ 脱敏」那句：看到一段短摘要会以为它被脱敏处理过了，
         其实只是被截断了 —— 实核在 `agent/loop.py::_brief_text`，
         它**只截断、零掩码**；而 `_run_post_process` 只在能力包配了掩码时才改 summary）。

         🔴 **收起态那一行必须自带最要紧的两条信号**（args 从不脱敏 / 严禁外发），
         ⛔ 不能只写「ⓘ 边界说明」：折叠着 = 没人会展开，而这两条恰恰是
         **"看错了也不会去查文档"** 的那一类 —— 剩下的三条读错顶多是想偏，
         这两条读错是**把明文数据发出去**。措辞与 `docs/archive/agent-cockpit-plan.md`
         §1.5、§1.2 的边界表**同义**，改一处要回去看那两处。 -->
    <details class="tp-note">
      <!-- 🆕 2026-11-26：收起态那一行满是内部缩写（args / 脱敏 / 外发），客户读不懂。
           正文一个字不改（它被文档与检查钉着），只在 summary 上补一句白话：悬停即得。
           ⚠️ 别把 `title` 当成唯一说明 —— 手机上悬停不存在，展开后的正文照旧是全文。 -->
      <summary title="使用执行轨迹前要知道的五件事：工具入参原文照录（只截断、不隐藏）、这些内容严禁外发、只显示你自己的线程等">
        <span>5 条边界：<strong>args 从不脱敏</strong> · <strong>严禁外发</strong></span>
      </summary>
      <div class="tp-note-body">
        <div>· 这是<strong>执行轨迹回放</strong>，不是任务规划器 —— 看到的都是<strong>已经发生的事实</strong>；无暂停/续跑。</div>
        <div>· <strong>截断 ≠ 脱敏</strong>：<code>args</code> <strong>从不脱敏</strong>（只截 160 字）；
          <code>summary</code> 截 120 字，是否脱敏取决于该能力包配没配掩码规则，未配（默认）就是原文。</div>
        <div>· 只看得到<strong>你自己的线程</strong>（服务端按租户 + 用户过滤，超管也不例外）。</div>
        <div>· <strong>没有「模型思考」栏</strong>：思考（<code>reasoning_content</code>）<strong>不落库</strong>
          （只在实时那一轮推给左边对话流），`trace` 的每一行也不带它 ⇒ 历史轮次无从还原。
          它是有意不做的，不是漏了。
          🆕 但每轮标题下面那行是<strong>模型说的话</strong>（落库的正文，截 200 字）——
          那是"它打算干什么"，<strong>不是它的思考</strong>，别当成同一个东西。</div>
        <div>· <strong>严禁交付给业务操作人员查看。</strong></div>
      </div>
    </details>

    <div v-if="!turns.length" class="tp-empty">
      还没有可看的轨迹 —— 问一句话，这里会显示它调了什么工具、哪一步失败了。
    </div>

    <template v-else>
      <!-- ── 汇总卡片 ────────────────────────────────────────────────────
           🔴 **它数的是本线程全部轮次，与上面的筛选无关** —— 筛选只改下面渲染哪几轮。
           让计数跟着筛选走的话，「失败调用 3」会在筛成 1 轮后变成「1」，
           而那个 3 正是要人看见的东西。两者不一致时由 `tp-hit` 那行说明。
           4 个数字**逐个都来自 trace 本身**，不在前端另算口径（跨租户的那一份在
           `agent/stats.py`）。 -->
      <div class="tp-card" title="本线程全部轮次的计数 —— 与下面的筛选无关">
        <div class="tp-stats">
          <div class="tp-stat"><b>{{ turns.length }}</b><span>轮</span></div>
          <div class="tp-stat"><b>{{ sum.calls }}</b><span>工具调用</span></div>
          <div class="tp-stat" :class="{ hot: sum.fails }"><b>{{ sum.fails }}</b><span>失败调用</span></div>
          <!-- 🔴 「未得出结论」只在**非 0**时出现（2026-11-08 用户：内部术语、0 时别占位）。
               它是一档**坏**信号（触顶/超时/模型故障/空答案），常态 0 ⇒ 常驻一个 0
               反而在喊"你有问题"。⚠️ 不改成「被拦截」：这一档不含权限拦截，
               把它叫成"被拦截"会把这四种故障说成一件没发生过的事。 -->
          <div v-if="sum.bad" class="tp-stat" :class="{ hot: sum.bad }"><b>{{ sum.bad }}</b><span>未得出结论</span></div>
        </div>
      </div>

      <!-- 🆕 2026-11-08 用户：四个筛选器**并排一行**，形状是**四角带弧的方块**、
           **不填底色**（只有一根细边）。仍是原生 `<select>` —— 点开就是选项，
           选中值直接写在按钮上，不需要额外的标签（选项文字自带"轮次/状态"语义）。
           卡片只留四个数字：那四个数说的是本线程全量，而筛选是"看哪几条"的开关，
           两件事不该挤在同一块里抢注意力（同 `.tp-card` 那段注释）。
           ⚠️ 原生下拉的**层叠**由浏览器画，不受 `.chat-wrap` 裁剪影响 —— 这正是
           它比自制浮层稳的地方（本仓那条「浮层被 `.chat-wrap` 裁」的教训）。 -->
      <div class="tp-filters">
        <select v-model="filter" class="tp-sel" title="轮次筛选">
          <option v-for="(label, k) in FILTERS" :key="k" :value="k">{{ label }}</option>
        </select>
        <!-- 🆕 调用级筛选（2026-11-08 用户：「98 次调用里一旦有失败，要能快速定位」）。
             它只影响**渲染哪几条**，⛔ 不动上面四个数字（那四个数本线程全量，
             理由见 `.tp-card` 那段注释）。 -->
        <select v-model="stFilter" class="tp-sel" title="调用状态筛选">
          <option value="all">全部调用</option>
          <option value="fail">仅失败</option>
          <option value="retry">仅重试</option>
        </select>
        <select v-model="toolFilter" class="tp-sel" title="按工具筛选">
          <option value="">全部工具</option>
          <option v-for="n in toolNames" :key="n" :value="n">{{ labelOf(n) }}</option>
        </select>
        <select v-model="sortMode" class="tp-sel" title="执行时序排序">
          <option value="time">按时间</option>
          <option value="dur">按耗时</option>
        </select>
      </div>

      <!-- 「命中 N / 共 M」与「清除」**另起一行**：它们在四个下拉的同一行里会挤掉
           下拉本身的宽度（右栏内容宽只有 352px），而用户点名要的是"四个并排一行"
           ⇒ 那一行只放四个 `<select>`，提示另起。 -->
      <div v-if="filter !== 'all' || callFilterOn" class="tp-hits">
        <span v-if="filter !== 'all'" class="tp-hit">
          命中 {{ shown.length }} / 共 {{ turns.length }} 轮
        </span>
        <span v-if="callFilterOn" class="tp-hit">
          调用筛选中：
          <button type="button" class="tp-filter-x" @click="clearCallFilter">清除</button>
        </span>
      </div>

      <div v-if="!shown.length" class="tp-none">
        没有符合「{{ FILTERS[filter] }}」的轮次 —— 本线程共 {{ turns.length }} 轮，切回「全部轮次」看。
      </div>

      <template v-else>
        <!-- 「默认只看最新 + 收起历史」：默认**只渲染最后那一轮**，历史整段不渲染
             （不是渲染成一排折叠行 —— 30 轮就是 30 行，在窄栏（默认 380px）里仍是一堵墙）。
             🔴 筛选一激活就自动展开全部命中（见下面那个 `watch`）：
             人点筛选是想**找**东西，把命中的行藏在折叠区后面等于"点开筛选什么都没看到"。 -->
        <button v-if="shown.length > 1" class="tp-more" @click="showAll = !showAll">
          {{ showAll ? '只看最新一轮' : `展开前 ${shown.length - 1} 轮` }}
        </button>

        <!-- 🆕 双向联动（2026-11-08 用户）：「悬停消息 ⇒ 高亮这一轮的 trace 节点」。
             这里只负责**报**悬停的是哪一轮，⛔ 不自己去看 DOM —— 跟「定位」同一条理由。 -->
        <div v-for="(t, k) in list" :key="t.mi" class="tp-turn"
             :class="{ xref: t.mi === activeMi }"
             @mouseenter="emit('hover', t.mi)" @mouseleave="emit('hover', -1)">
          <!-- 最新的那一轮默认展开，历史折叠（<details> 是原生元素，零依赖、零状态） -->
          <details :open="k === list.length - 1">
            <summary>
              <span class="tp-status" :class="t.cls">{{ t.statusText }}</span>
              <!-- 🔴 这里数的是**模型循环的迭代次数**，而卡片的「轮」和筛选的「轮次」
                   数的是**问答轮次**。同一个字两个意思、而且就挨在下面那排「第 N 轮」上方，
                   读起来会像是重复了一遍。⇒ 改成「迭代 N 次」，把「轮」留给底下那层。
                   🔴 进行中的这一轮 `m.meta` 还是 `null`（`done` 帧才带它）⇒ 那时
                   「迭代 **0** 次 · 0.00 s」是**编造**的：循环可能已经跑了 3 轮，
                   只是这一屏还没收到汇总帧。未知 ≠ 零（`lib/duration.js` 同一条口径）
                   ⇒ 整段显示 `—`，⛔ 不显示 0。 -->
              <span class="tp-sum-line">
                迭代 {{ t.hasMeta ? t.iters : '—' }} 次 · {{ t.hasMeta ? secs(t.ms) : '—' }} · 工具 {{ t.rows.length }} 次
              </span>
              <!-- 「定位」到中栏那条消息。🔴 传的是 `messages` 的**下标**（见 ChatView
                   的 `locateTurn`）：轮次 id 只有回放出来的轮次才有（`done` 帧不带它），
                   用 id 会让**实时**那一轮点了没反应。 -->
              <!-- 🆕 2026-11-08：原按钮只写「定位」，用户看不出它跳到哪 ⇒ 改成
                   说清动作的「跳到消息」；绑定没变（仍是 `messages` 下标 + `locateTurn`）。
                   ⚠️ 悬停联动是**另一条**路（`emit('hover')`），两者互不替代。 -->
              <button class="tp-loc" title="在中栏跳到这一轮对应的消息（悬停可与左侧消息互相高亮）"
                      @click.stop="emit('locate', t.mi)">
                跳到消息
              </button>
            </summary>

            <!-- 「未得出结论」的**原文**照摆，不在前端重新分桶：分桶口径只在服务端
                 （`agent/stats.py`）有一份，这里再写一份就会两处漂移。 -->
            <div v-if="t.unfinished" class="tp-why">{{ t.unfinished }}</div>
            <div v-if="t.err" class="tp-why err">{{ t.err }}</div>

            <!-- 1. 执行时序：**按迭代轮次分组**。"同一轮调了两个"与"两轮各调一个"
                 在扁平时序上长得一样，而排障时这个区别是第一个要看的
                 （哪一轮开始走偏）。`iter` 是阶段 1 才加进 trace 的 ⇒ 老数据没有它。

                 🔴 这一层是**可折叠的分组**（2026-09-24 用户要求）：
                 原先「第 N 轮」只是一行文字，本轮的工具调用全部平铺在它下面，
                 一轮调了八次就是**八张卡竖着铺满一栏**，想单看某一轮只能靠滚。
                 现在 summary 自带 `M 次调用` + 成功/失败，**不过折叠也知道该收哪一段**。
                 ⚠️ 这是**嵌套 `<details>`**（外面那层是"轮次"）。原生行为是对的：
                 点内层 summary 只切内层，不会把外层一起收掉 —— ⛔ 别为此改成手写状态机。 -->
            <!-- 🆕 执行时序（2026-11-08 用户两次订正）：**一行 = 一轮迭代**，条内**堆叠
                 模型段 + 工具段**（两族不同色），条长 = 该轮耗时。
                 🔴 **每轮都从最左边起算**，分母 = 本线程最慢的一轮 ⇒ 直接比长短；
                 ⛔ 不做首尾相接的累计轴（用户明确否掉了：他要的是"每轮各花多少"，
                 不是"什么时候发生"）。「排序」只决定行序。 -->
            <div class="tp-sec">执行时序 · 总耗时 {{ t.hasMeta ? secs(t.ms) : '—' }}</div>
            <div v-if="!t.tl.rows.length" class="tp-none">没有匹配的调用</div>
            <div v-else class="tp-tl">
              <div v-for="r in t.tl.rows" :key="r.key" class="tp-tl-row" :title="r.tip">
                <span class="tp-tl-k">{{ r.label }}</span>
                <span class="tp-tl-track">
                  <i v-for="(s, x) in r.segs" :key="x" class="tp-tl-seg"
                     :class="{ model: s.model, fail: !s.ok }"
                     :style="{ left: s.left + '%', width: s.width + '%' }"
                     :title="s.tip"></i>
                </span>
              </div>
              <div class="tp-tl-legend">
                <span><i class="tp-tl-dot model"></i>模型</span>
                <span><i class="tp-tl-dot tool"></i>工具</span>
                <span><i class="tp-tl-dot fail"></i>失败</span>
              </div>
            </div>

            <div class="tp-sec">调用明细</div>
            <div v-if="!t.groups.length" class="tp-none">这一轮没有调用工具</div>
            <!-- ⚠️ `class="tp-round"` 挂在 **`<details>` 自己身上**，⛔ 不是外面再套一个 div：
                 套了 div 的话 `.tp-round > summary` 全都匹配不到（summary 是 details 的孩子），
                 而那是一种**不报错的失效** —— 界面还是能用，只是折叠标记和排版静悄悄没了。 -->
            <!-- 🔴 `rc0`~`rc7` 是**左边条的颜色档**（只给颜色，语义在 CSS 里）。
                 取的是 `idx % 8`（**出现顺序**）而不是 `iter`：老数据 `iter` 是 null，
                 而按顺序取色对它们一样成立。
                 🔴 **唯一还成立的耦合是「这里的取模数 == `agent.css` 的档数」**
                 （`checks/trace_struct_check.js` 钉它）。两者不等 ⇒ 超出的那几个类名
                 没有对应样式，色条**褪成默认色**且不报错。
                 🔄 **这里与 `agent_max_iters` 的耦合已于 2026-10-02 解除**：那天轮次上限
                 抬到 30、色档**保持 8**，理由是色相环 30 等分后相邻两色人眼分不出来，
                 扩档只会让判据变绿而不是让界面更好读。⇒ 现在**接受第 9 轮起重复**。
                 仍然成立的性质只剩「**相邻两段必不同色**」（`idx` 每段 +1，档数 ≥ 2）。
                 ⚠️ 2026-09-29 用户发现的旧洞：档数原为 5，而 `agent_max_iters` 已在
                 v0.137.0（`6b5b3af`）由 5 抬到 8 ⇒ 跑满 8 轮时第 6/7/8 段会退回
                 rc0/rc1/rc2 与前几段同色。当时那句注释写的是「`max_iters` 默认 4
                 ⇒ 正常情况根本轮不到重复」—— 它在写下时是对的，抬档的人不会想到
                 要去看前端一个 CSS 类的个数。⇒ 此后判据钉的是**相邻不同色**，
                 不再是"一条任务内不重复"（那条随 10-02 的决策**有意作废**）。 -->
            <details v-for="g in t.groups" :key="g.key" class="tp-round" :class="'rc' + (g.idx % 8)" open>
              <!-- 默认 **open**：这一屏就是拿来逐条读 args 的，
                   默认收起等于每次进来都要先点开 N 下（"折叠"在这里是**给控制**，
                   不是"默认替你藏起来"）。 -->
              <summary>
                <span class="tp-round-n">{{ g.iter === null ? '轮次未知' : ('第 ' + (g.iter + 1) + ' 轮') }}</span>
                <!-- 🆕 批 ⑦：这一轮挂在流程的哪一步（**流程**步，⛔ 不是轮次）。
                     🔴 位置紧挨轮号是**有意**的：两者都是"这是哪一段"，分开摆会让人
                     以为其中一个是另一处的合计。⛔ 不新增一行 —— 收起时那一行看不见。
                     🔴 判 `!== null` 不是判真值：`step` 是 **0 基**，`0` 是**合法的
                     第一步**（下面 `+ 1` 才是给人看的 1 基）。⛔ `v-if="g.step"` 会让
                     第 1 步整个消失，而其余步一个不少。
                     ⚠️ 没挂流程的轮 `g.step` 是 `null` ⇒ 这一段**整个不渲染**
                     （绝大多数任务没有流程，别让所有人天天看一个空位）。
                     措辞与注入给模型的那句**逐字同源**（`skills/staged.py`）——
                     复盘时人工对得上。 -->
                <span v-if="g.step !== null" class="tp-round-s">
                  {{ '第 ' + (g.step + 1) + ' 步 / 共 ' + g.steps + ' 步' }}
                </span>
                <span class="tp-round-c">{{ g.items.length }} 次调用</span>
                <span class="tp-status" :class="g.fails ? 'warn' : 'ok'">
                  {{ g.fails ? ('失败 ' + g.fails) : '成功' }}
                </span>
                <!-- 🆕 这一轮**模型自己**花的：耗时 · token · 金额（批 3，随 `rounds` 行落库）。
                     🔴 三个数**各自可能缺席**（老数据没有这些键 / 采集失败 / 算不出钱），
                     `build()` 已统一折成 `null`，由 `lib/usage.js` 显示 `—`；⛔ 别在这
                     一层写 `|| 0` —— 那正是这次要修掉的那类谎报。
                     🔴 **不含工具执行的时间**：工具耗时在下面每张卡自己的 `secs(r.ms)` 上，
                     两者相加才是这一轮的墙钟。别把这段读成"这轮一共花了多久"。
                     ⛔ 也别并进 `.tp-round-c`：那句数的是**调用次数**，单位不同。 -->
                <span v-if="g.usage" class="tp-round-u">
                  <span class="tp-round-u-t">模型 {{ secs(g.usage.ms) }}</span>
                  <span class="tp-round-u-k">{{ toks(g.usage.in) }} → {{ toks(g.usage.out) }} tok</span>
                  <!-- 🔴 判 `!== null` 不是判真值：`0` 是**合法金额**（本地模型真的免费），
                       而 `null` 才是"算不出钱"（没启用成本模型 / 定价为 0 / 包月）。
                       后者整个不渲染 —— 显示 `¥0.00` 会把"不知道"说成"不花钱"。 -->
                  <span v-if="g.usage.cost !== null" class="tp-round-u-c">
                    {{ money(g.usage.cost, g.usage.cur) }}
                  </span>
                </span>
              </summary>
              <!-- 🆕 这一轮模型**自己说的话**（落库的 `content`，截 200 字）——
                   它回答的是「为什么又开了一轮」，而下面每张卡只答得出"干了什么"。
                   🔴 位置是硬约束，只有这里对：放进 `<summary>` ⇒ 折叠起来才看得见
                   （而这一屏的默认是展开、要的是**逐条读**）；放进下面某张
                   `.tp-call` ⇒ 变成"某一次工具调用的附属说明"，而它属于**整轮**。
                   ⚠️ 它是 `.tp-round` 的**直接子节点**（与下面那串卡片同级）——
                   因此 CSS 里不能给它加 `margin-left` 缩进，否则它会看起来像
                   某张卡的子项（缩进阶梯见 `agent.css` 里那段注释）。
                   ⛔ 不显示 `reasoning`（思考）：它照旧不落库，也没有这个字段。 -->
              <!-- 🆕 行首那个标签（2026-09-26 用户报「不够显目」时加的）：
                   把"这是模型自己的话"写出来，不让读者自己推。
                   🔴 **刻意用「模型说」而不是「思路」**：它落的是 `content`（正文），
                   而 `reasoning`（思考）**不落库、不展示**（模板头那三处注释在守这条线）。
                   「思路」在中文里就是 reasoning 的近义词 ⇒ 会把两件事重新搅在一起。
                   ⛔ 别改成「思路」/「思考」/「想法」。
                   ⚠️ 文案与样式各占一半：`.tp-say-tag` 的规则在 `agent.css`，
                   改类名要两处一起改（只改一处 = 静默套不上样式，构建照样绿）。 -->
              <div v-if="g.text" class="tp-round-say"><span class="tp-say-tag">模型说</span>{{ g.text }}</div>
              <!-- 🔴 调用筛只**藏**不删：命中数写在上面，让"这一组本来有几条"始终可读 ——
                   一排全空的组最容易被误读成"这一轮没调工具"。 -->
              <div v-if="callFilterOn && visItems(g).length !== g.items.length" class="tp-filter-hit">
                {{ visItems(g).length }} / {{ g.items.length }} 条调用命中筛选
              </div>
              <div v-for="(r, j) in visItems(g)" :key="j" class="tp-call" :class="{ fail: !r.ok }">
                <div class="tp-call-head">
                  <span class="tp-dot"></span>
                  <code>{{ r.tool }}</code>
                  <!-- 秒、两位小数；**几毫秒的调用显示 `<0.01 s` 而不是 `0.00 s`** ——
                       这一格正是"哪一步慢"的读数，把 4ms 写成 0.00 就是编造事实。
                       口径与理由（含"恰好 0 为什么反而是 `0.00 s`"）在 `lib/duration.js`，
                       五处共用那一份，⛔ 别在这里就地写 toFixed。 -->
                  <span class="tp-ms">{{ secs(r.ms) }}</span>
                  <!-- 🆕 批 10：平台**自动重试过**才显示（`attempts > 1`）。
                       🔴 缺键 = **未知**（本行上线前的 `trace` 行里没有这个键）⇒ 这里
                       一个字都不出现，⛔ 不写"重试 0 次"/"未重试"——
                       那是把"不知道"说成一个确定的结论，而复盘这一屏的全部意义就在
                       分清「一次就成了」与「试了三次才成」。 -->
                  <span class="tp-rt" v-if="r.attempts > 1">重试 {{ r.attempts - 1 }} 次</span>
                </div>
                <!-- 🆕 参数（2026-11-08 用户：「原始 args 一大坨裸文本」）。
                     `k=v | k=v` 拆成两列；长值（content / sql / 正文）默认折成一行，
                     点了才铺全文。拆不出形状就**原样回落**成旧的那行 —— 猜格式比不拆更糟。
                     首屏优先读的 title / format 天然排在最前（`ARG_ORDER`）。 -->
                <div v-if="r.args" class="tp-args">
                  <template v-if="r.kv">
                    <div v-for="(kv, x) in r.kv" :key="x" class="tp-kv">
                      <span class="tp-kv-k">{{ kv.k }}</span>
                      <span v-if="kv.v.length <= 60" class="tp-kv-v">{{ kv.v }}</span>
                      <details v-else class="tp-kv-long">
                        <summary><span class="tp-kv-v">{{ kv.v.slice(0, 60) }}…</span></summary>
                        <div class="tp-kv-full">{{ kv.v }}</div>
                      </details>
                    </div>
                  </template>
                  <div v-else class="tp-args-raw">{{ r.args }}</div>
                  <button type="button" class="tp-args-cp" :class="{ ok: copied === r.uid }"
                          title="复制格式化后的这次调用（工具 · 耗时 · 状态 · 参数 · 结果）"
                          @click.stop="copyCall(r)">{{ copied === r.uid ? '已复制' : '复制' }}</button>
                </div>
                <div v-if="r.summary" class="tp-sum">{{ r.summary }}</div>
              </div>
            </details>

            <!-- 2. 工具聚合：同一轮里哪个工具在反复失败。逐个数字都来自 trace 本身，
                 不在前端另算口径（服务端 `agent/stats.py` 是跨轮的那一份）。
                 🆕 2026-11-08 用户：「两个标签页内容互相关联但分开看」⇒ 收进**同一轮**里
                 一个默认收起的折叠块。它说的是时间线同一件事（谁慢/谁失败多），
                 并列两个大标题会让人以为这是两个互不相干的视图。 -->
            <details class="tp-agg-wrap">
              <summary>工具聚合 · {{ t.agg.length }} 种</summary>
              <div v-if="!t.agg.length" class="tp-none">—</div>
              <div v-for="a in t.agg" :key="a.tool" class="tp-agg">
                <code>{{ labelOf(a.tool) }}</code>
                <span class="tp-agg-n">{{ a.calls }} 次</span>
                <span v-if="a.fails" class="tp-agg-f">失败 {{ a.fails }}</span>
                <span class="tp-agg-n">中位 {{ secs(a.median) }}</span>
              </div>
            </details>
          </details>
        </div>
      </template>
    </template>
  </aside>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { secs } from '../lib/duration.js'
import { money, toks } from '../lib/usage.js'
import { copyText } from '../lib/clipboard.js'
import { useAppStore } from '../stores/app.js'

const props = defineProps({
  // 就是 ChatView 的 `messages`（**共用同一份状态**）：实时那轮与刷新恢复那轮
  // 因此长得一模一样 —— 面板不需要自己的取数逻辑，也就不会与主界面漂移。
  messages: { type: Array, default: () => [] },
  // 工具名 → 人话（与主界面同一张表，由 ChatView 传进来，避免两份）。
  labelOf: { type: Function, default: (n) => n },
  // 🆕 2026-11-08：中栏正悬停的那条消息下标（-1 = 没有）。用来给对应轮次打高亮。
  activeMi: { type: Number, default: -1 },
})

// 「定位」是**中栏的事**（滚到那条消息 / 闪一下）—— 面板只报"哪一条"，
// ⛔ 不在这里去查 DOM：面板与对话列是两个组件，跨组件摸 DOM 会把两边的
// 结构耦死（中栏换个容器，这里静默失效且不报错）。悬停同理：只报 `hover`。
const emit = defineEmits(['locate', 'hover'])

const app = useAppStore()

/* 筛选项 → 人话。键是**判据名**，值是**给人看的词**。
   ⛔ 别把键写成中文再在下面比字符串：那样加一项要改两处，且拼错一个字就静默恒假。 */
const FILTERS = { all: '全部轮次', bad: '仅异常', tool: '仅工具调用' }
const filter = ref('all')

/* 🆕 调用级筛选（2026-11-08 用户：「98 次调用里一旦有失败，要能快速定位」）。
   三档彼此独立、任意组合；⚠️ 它们**只**决定渲染哪几条（时间线 + 执行时序），
   ⛔ 不动上面四个统计数 —— 那四个数说的是本线程全量。 */
const stFilter = ref('all')
const toolFilter = ref('')
const sortMode = ref('time')
const callFilterOn = computed(() => stFilter.value !== 'all' || !!toolFilter.value)
function clearCallFilter() { stFilter.value = 'all'; toolFilter.value = '' }

const copied = ref('')
let copiedTimer = null

/* 参数串 `k=v | k=v` → `[{k,v}]`。🔴 只在**每一截都以 `key=` 开头**时才拆，
   否则返回 `null`、模板回落成原文。⛔ 别硬猜形状：`content` 里常自带 ` | `
   （markdown 表格），硬切会把正文劈成两半、再给它编一个假的键名。
   切分用**前瞻** `(?=key=)` ⇒ 正文里的 ` | ` 不会被当成字段边界。 */
function parseArgs(raw) {
  const s = String(raw || '')
  if (!s) return null
  const parts = s.split(/\s\|\s(?=[A-Za-z_][\w-]*=)/)
  const out = []
  for (const p of parts) {
    const m = /^([A-Za-z_][\w-]*)=([\s\S]*)$/.exec(p)
    if (!m) return null
    out.push({ k: m[1], v: m[2] })
  }
  // 首屏优先读的字段排前面（用户：「顶部优先展示 title / format / 文件大小」）。
  // ⚠️ 只调**顺序**、不删任何键 —— 认不出的键排在后面，照样可见。
  const order = ['title', 'format', 'filename', 'file', 'path', 'size', 'bytes',
    'query', 'sql', 'url', 'content', 'text']
  return out.map((kv, i) => ({ kv, i }))
    .sort((a, b) => {
      const ia = order.indexOf(a.kv.k), ib = order.indexOf(b.kv.k)
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.i - b.i
    })
    .map(x => x.kv)
}

/** 复制**格式化后**的整次调用（工具 · 耗时 · 状态 · 参数 · 结果），⛔ 不复制原始一行。 */
async function copyCall(r) {
  const lines = ['工具: ' + r.tool, '耗时: ' + secs(r.ms), '状态: ' + (r.ok ? '成功' : '失败')]
  if (r.args) lines.push('参数:', r.kv ? r.kv.map(kv => kv.k + ': ' + kv.v).join('\n') : r.args)
  if (r.summary) lines.push('结果:', r.summary)
  if (!(await copyText(lines.join('\n')))) return
  copied.value = r.uid
  if (copiedTimer) clearTimeout(copiedTimer)
  copiedTimer = setTimeout(() => { if (copied.value === r.uid) copied.value = '' }, 1500)
}

function passCall(r) {
  if (stFilter.value === 'fail' && r.ok) return false
  if (stFilter.value === 'retry' && !r.retried) return false
  if (toolFilter.value && r.tool !== toolFilter.value) return false
  return true
}
function visItems(g) { return g.items.filter(passCall) }

const turns = computed(() => {
  const out = []
  props.messages.forEach((m, i) => { if (m.role === 'assistant') out.push(build(m, i)) })
  return out
})

/** 「异常」= **这一轮有任何一处不对**，三档并列，缺一不可：
 *   ① `err`（请求/流失败）② `unfinished` 非空（未得出结论）③ 有工具调用失败。
 *  ⚠️ 只判 ② 会漏掉最该看的一类：「工具全炸了、模型还是硬给了一个答案」的轮次 ——
 *  它的 `unfinished` 是空的。 */
function hasIssue(m, rows) {
  return !!(m.err || m.unfinished || rows.some(r => !r.ok))
}

const shown = computed(() => turns.value.filter(t => {
  if (filter.value === 'bad') return t.hasIssue
  if (filter.value === 'tool') return t.rows.length > 0
  return true
}))

/* 「只看最新」= 只渲染最后那一轮。`list` 就是**渲染范围**，⛔ 别在模板里用
   `v-show` 代替 —— 隐藏行仍会渲染整棵子树（每个工具调用一个节点），
   30 轮的历史在收起状态下白建 30 份 DOM。 */
const showAll = ref(false)
const list = computed(() => (showAll.value ? shown.value : shown.value.slice(-1)))

// 🔴 筛选一激活就展开全部命中（理由见模板里那段）。
// ⚠️ 是**单方向**的：切回「全部轮次」不自动收起 —— 那会把用户刚看的那几行
// 又藏起来，而他什么都没改（只是把筛选清掉了）。
watch(filter, (v) => { if (v !== 'all') showAll.value = true })

/* 汇总的四个数字。**口径与 `agent/stats.py` 不同**：那边是跨会话/跨用户的聚合，
   这边只数本线程、且只数面板手里这些行。⛔ 别为了"两边一致"把这里的口径改成那边的
   ——它们回答的不是同一个问题，混起来会让"本线程 3 次失败"和"全平台 3 次失败"看起来一样。 */
const sum = computed(() => {
  let calls = 0, fails = 0, bad = 0
  for (const t of turns.value) {
    calls += t.rows.length
    fails += t.rows.filter(r => !r.ok).length
    if (t.err || t.unfinished) bad++
  }
  return { calls, fails, bad }
})

/** 本线程出现过的工具（工具筛选的下拉项）。⚠️ 从**全量** rows 取，⛔ 不跟着筛选缩，
 *  否则筛过一次之后下拉里只剩那一个工具，再想切回来就只能刷新页面。 */
const toolNames = computed(() => {
  const s = new Set()
  for (const t of turns.value) for (const r of t.rows) if (r.tool) s.add(r.tool)
  return [...s].sort()
})

/* 执行时序（2026-11-08 用户两次订正口径）：**一行 = 一轮迭代**，条内堆叠**模型 + 工具**
   两种色块，长度 = 该轮耗时。🔴 **每一轮都从最左边起算**、分母恒为「本线程最慢的一轮」
   ⇒ 一眼比长短就知道哪一轮慢。⛔ 不做"首尾相接的累计轴"：那是"什么时候发生"，
   而这一屏要回答的是"每一轮各花了多少"（也顺带绕开了"trace 没有起始时间戳、
   累计位置是编出来的相对值"那个坑）。「排序」只改行序（执行先后 / 耗时从长到短）。
   🔴🔴 每轮的具体耗时**不上屏**（用户 2026-11-08 明确要求）：时间只体现在**条长 / 段长**
   上，唯一露出来的数字是章节标题的「总耗时」。⛔ 别把 `secs(r.ms)` 加回行上或悬浮提示。
   ⚠️ 模型段只在这一轮有 `usage.ms` 时才有（老数据没有；**进行中有** —— 来自
   `roundLive`，见 `build()` 里那段）⇒ 缺的时候就只有工具段。 */
function makeTl(groups) {
  const rounds = []
  for (const g of groups) {
    const segs = []
    let ms = 0
    if (g.usage && typeof g.usage.ms === 'number' && g.usage.ms > 0) {
      segs.push({ model: true, ok: true, tool: '', ms: g.usage.ms })
      ms += g.usage.ms
    }
    let visible = 0
    for (const r of g.items) {
      if (!passCall(r)) continue
      visible++
      const d = Math.max(0, Number(r.ms) || 0)
      segs.push({ model: false, ok: r.ok, tool: r.tool, ms: d })
      ms += d
    }
    // 调用筛激活时，只剩模型时间的轮次**整行不画**：那不是"命中了什么"，
    // 而是一条没有工具的模型段混在筛选结果里，读起来像"这轮调了但被藏了"。
    if (callFilterOn.value && !visible) continue
    if (!segs.length) continue
    rounds.push({ key: g.key, iter: g.iter, segs, ms })
  }
  if (!rounds.length) return { rows: [], total: 0 }

  /* 🔴 2026-11-08 用户再订正：**每一轮都从最左边起算**，条长直接对比（谁长谁慢），
     ⛔ 不再把各轮首尾相接铺在一条累计轴上 —— 那样读的是"什么时候发生"，
     而这里要读的是"每一轮各花了多少"。⇒ 分母恒为**本线程最慢的一轮**。
     「排序」只决定**行的先后**（执行先后 / 耗时从长到短），不改变起点了。 */
  const isDur = sortMode.value === 'dur'
  const scale = Math.max(...rounds.map(r => r.ms)) || 1
  const ordered = isDur ? rounds.slice().sort((a, b) => b.ms - a.ms) : rounds
  const rows = ordered.map((r, i) => {
    /* 🔴 相邻段**共用同一个边界值**（上段的右端 === 下段的左端）：左端一次累加、
       宽度由两个边界相减得到。⛔ 不要各自算 `segAt/scale` 与 `ms/scale` ——
       两次独立除法在亚像素上取整不一致时，接缝会漏出 1px 底色，整条就读成断开的。
       末尾再叠 0.05%（约半个像素）把浮点缝盖住；超出的部分由轨道的
       `overflow:hidden` 裁掉。 */
    let acc = 0
    const bounds = r.segs.map(s => {
      const l = acc
      acc += s.ms
      return { s, l, rt: acc }
    })
    const segs = bounds.map(({ s, l, rt }) => ({
      ...s,
      left: l / scale * 100,
      width: Math.max(0.35, (rt - l) / scale * 100) + 0.05,
      // 🔴 悬浮提示**只报段是什么**，不报时间（时间只上标题那一处，见函数头）。
      tip: s.model ? '模型' : s.tool,
    }))
    return {
      key: r.key, i, segs,
      label: r.iter === null ? '轮次未知' : ('第 ' + (r.iter + 1) + ' 轮'),
      // ⚠️ `ms` 只为算条长 / 排序留着，⛔ 不上屏（用户明确要求不显示每轮耗时）。
      tip: (r.iter === null ? '轮次未知' : ('第 ' + (r.iter + 1) + ' 轮'))
        + (isDur ? ' · 按耗时排序' : ' · 按执行先后'),
    }
  })
  return { rows }
}

function build(m, mi) {
  // 结束的轮次读 `meta.trace`（有 `iter`）；进行中的轮次只有 `procs`
  // （SSE `tool_call` 的 `idx` 是 `"轮.slot"` ⇒ 轮次号从它来，别丢）。
  const trace = (m.meta && m.meta.trace) || []
  const rows = trace.length
    ? trace.map((e, xi) => ({
        tool: e.tool || '',
        ok: e.ok !== false,
        ms: e.elapsed_ms || 0,
        args: e.args || '',
        summary: e.summary || '',
        iter: (typeof e.iter === 'number') ? e.iter : null,
        // 🆕 2026-11-08：复制按钮认的一次调用、参数展开、以及「仅重试」筛选。
        // `uid` 只在**渲染**内唯一（`m` 下标 + 行列号），⛔ 不是后端 id。
        uid: mi + '-t' + xi,
        kv: parseArgs(e.args || ''),
        // 缺键 = **未知**（老 trace 行没有这个键）⇒ `retried` 为 false，与
        // 「确实只试了一次」在筛选上同一档；界面上的「重试 N 次」仍是 `> 1` 判据。
        retried: (Number(e.attempts) || 1) > 1,
      }))
    : (m.procs || []).map((p, xi) => ({
        tool: p.tool || '',
        ok: p.status !== 'fail',
        ms: p.ms || 0,
        args: p.args || '',
        summary: p.summary || '',
        // `idx` 是 `"轮.slot"`；进行中的那一轮它比 trace 更即时
        iter: (() => { const n = parseInt(String(p.idx).split('.')[0], 10); return Number.isNaN(n) ? null : n })(),
        uid: mi + '-p' + xi,
        kv: parseArgs(p.args || ''),
        retried: (Number(p.attempts) || 1) > 1,
      }))

  // 分组**按出现顺序**建（不排序）：`iter` 为 null 的（上线前的历史行）自成一组，
  // 摆在它实际出现的那个位置 —— 把它们全并到开头或结尾都是在编造时序。
  const groups = []
  for (const r of rows) {
    const key = r.iter === null ? '?' : String(r.iter)
    let g = groups.find(x => x.key === key)
    // `idx` = **这一轮里的第几段**（出现顺序，0 基）—— 只用来选左边条的颜色。
    // `text` = 🆕 这一轮模型自己说的话（下面按 `iter` 从 `meta.rounds` 里并进来）；
    // 先给空串，模板才能一律写 `v-if="g.text"`。
    // `usage` = 🆕 这一轮**模型**的耗时/用量/金额（下面按 `iter` 从 `meta.rounds` 并进来）。
    // 先给 `null`，模板才能一律写 `v-if="g.usage"`（⛔ 不给 `{}` 空壳：那会让模板
    // 渲染出一排 `—`，看起来像"测了但没有"，而真相是"这一轮根本没这些数"）。
    // `step` / `steps` = 🆕 批 ⑦ 这一轮挂在流程的哪一步（0 基存、1 基显示）；
    // 先给 `null`，模板才能一律写 `v-if="g.step !== null"`（⛔ 不给 `0` ——
    // `0` 是**合法的第一步**，给了它就等于说"这一轮在第 1 步"，而真相是"没挂流程"）。
    if (!g) { g = { key, iter: r.iter, items: [], fails: 0, idx: groups.length, text: '', usage: null, step: null, steps: null }; groups.push(g) }
    g.items.push(r)
    // 失败数**数在分组上**（折叠面板收起时，summary 上那个"失败 N"是**唯一**
    // 还看得见的信号）。⛔ 别在模板里现算 `g.items.filter(...)` ——
    // 同一份口径出现两处，迟早只改一处。
    if (!r.ok) g.fails++
  }

  /* 🆕 每轮模型正文（`[{iter, text}]`）并进轮分组 —— 面板靠它回答
     「**为什么又开了一轮**」（`trace` 每行只说得出这一轮"干了什么"）。

     🔴 **按 `iter` 配、不是按数组下标**：`rounds` 与 `trace` 是**两条**服务端数组，
     前者不含退化轮、不含空正文的轮、也不含工具全失败后仍给出答案的那一轮 ⇒
     下标一定错位，而且错得**看不出来**（说明摆在第 2 轮标题下面，读的人只会
     以为模型在第 2 轮说了那句话）。`iter` 是两边同源同值的那个号（见 `loop.py`）。

     ⚠️ 找不到组的那条**丢掉**（`if (g)`）：出现在「模型说完话、第一个工具还没
     发出去就被暂停」—— 那一轮确实一条 `trace` 都没有，而它的正文已经作为
     **部分答案**显示在中栏了 ⇒ 这里丢掉不损失信息，反倒是凭空造一个
     「第 N 轮 · 0 次调用 · 成功」的分组在说一句没发生过的话。
     ⚠️ `m.meta` 判空是必须的：`done` 之前它是 `null`（进行中的轮次只有 `procs`）。 */
  /* 🆕 批 ⑦：**临时**那一份步号（`ChatView` 从实时流的轮级帧里抄下来的）。
     🔴 **顺序是判据**：先并它、再并下面的 `meta.rounds` —— 后者是**服务端的权威值**
     （`done` 帧 / 刷新后的 REST 是同一份），同键覆盖前者。反过来的话，跑着的时候
     看见的是权威值、`done` 一到反而被临时值顶掉，而那不会有任何红灯。
     ⚠️ 两份说的是同一件事（同一个服务端、同一次运行）⇒ 不需要"谁更可信"的裁决，
     只需要一个确定的先后。⛔ 别把这条读成"两份并存"：`restore()` 那一份的
     `roundSteps` 恒为 `{}`（见 `ChatView.restore` 里那段），回放只认 `meta.rounds`。 */
  for (const k of Object.keys(m.roundSteps || {})) {
    const e = m.roundSteps[k]
    if (!e || typeof e.step !== 'number' || typeof e.steps !== 'number') continue
    const g = groups.find(x => x.key === String(k))
    if (g) { g.step = e.step; g.steps = e.steps }
  }

  /* 🆕 2026-11-08：**实时副本**（`ChatView` 从 `llm_delta` / `round_end` 攒的）。
     🔴 存在的理由：`meta.rounds` 只在 `done` 帧里有 ⇒ 以前跑着的五轮要等流结束
     才一起长出「模型说」和时间条（用户报障）。这里的值由**同一次运行**产生，
     紧接着的 `meta.rounds` 覆盖它 —— 先后顺序与上面 `roundSteps` 同一条纪律：
     ⛔ 反过来的话，`done` 一到权威值会被实时值顶掉，而那是**倒退**。
     ⚠️ `rounds` 里没这一轮 ⇒ 这里也不造组（`if (g)`）：只有工具调用才建组，
     答案轮没有 trace 行，凭空造一个分组等于说"这一轮调了工具"。 */
  for (const k of Object.keys(m.roundLive || {})) {
    const e = m.roundLive[k]
    if (!e) continue
    const g = groups.find(x => x.key === String(k))
    if (!g) continue
    if (typeof e.text === 'string' && e.text) g.text = e.text
    if (typeof e.ms === 'number') {
      // ⚠️ 只填 `ms`，token/金额**未知就是 `null`**（模板显示 `—`）——
      // ⛔ 不补 0：那会把"还没拿到"说成"0 token / 免费"。
      g.usage = { ms: e.ms, in: null, out: null, cached: null, cost: null, cur: '' }
    }
  }

  for (const e of ((m.meta && m.meta.rounds) || [])) {
    if (!e || typeof e !== 'object' || typeof e.iter !== 'number') continue
    const g = groups.find(x => x.key === String(e.iter))
    if (!g) continue
    // 逐键合并（⛔ 不用 `Object.assign` 整行铺上去）：`text` 与用量是**两个可能各自
    // 缺席**的部分 —— 老数据只有 `text`，采集失败的行只有 `text` 没有 token。
    // 整行替换会把缺席的键写成 `undefined`，而 `undefined` 在模板里和"没这个键"
    // 长得一样 ⇒ 看起来没事，实际把"这一轮有正文"也一并抹了。
    if (typeof e.text === 'string') g.text = e.text
    g.usage = {
      // `ms` 缺 ⇒ `null`（`secs(null)` → `—`）；有则原样（`0` 是"测到 0"，照实说）
      ms: (typeof e.ms === 'number') ? e.ms : null,
      in: (typeof e.in === 'number') ? e.in : null,
      out: (typeof e.out === 'number') ? e.out : null,
      cached: (typeof e.cached === 'number') ? e.cached : null,
      // 🔴 `cost` **缺键** = 算不出钱（后端刻意不落该键）⇒ `null`；
      // `cost: 0` 是**真的免费** ⇒ 留 `0`。⛔ 别写 `e.cost || null`（会把 0 吞成 null）。
      cost: (typeof e.cost === 'number') ? e.cost : null,
      cur: (typeof e.cur === 'string') ? e.cur : '',
    }
    /* 🆕 批 ⑦：这一轮挂在流程的哪一步。🔴 上面那两句**只在真是数字时覆盖**，
     ⛔ 不做「缺键就清成 null」：`meta.rounds` 与临时那一份来自同一次运行，
     同键必同值；写成"以这里的缺席为准"会在旧服务端（不发这对键）上，
     把实时已经正确显示出来的步号在 `done` 一到就抹掉 —— 那是**倒退**。
     ⚠️ 一个数字都不判真值：`step` 可以是 `0`（合法的第一步）。 */
    if (typeof e.step === 'number' && typeof e.steps === 'number') {
      g.step = e.step
      g.steps = e.steps
    }
  }

  const byTool = new Map()
  for (const r of rows) {
    let a = byTool.get(r.tool)
    if (!a) { a = { tool: r.tool, calls: 0, fails: 0, mss: [] }; byTool.set(r.tool, a) }
    a.calls++
    if (!r.ok) a.fails++
    a.mss.push(r.ms)
  }
  const agg = [...byTool.values()].map(a => ({
    tool: a.tool, calls: a.calls, fails: a.fails,
    median: a.mss.slice().sort((x, y) => x - y)[Math.floor(a.mss.length / 2)] || 0,
  }))

  // 状态：`unfinished` 非空 = **没得出结论**（触顶/超时/模型故障/空答案四种，
  // 原文照摆 —— 分桶是服务端 `agent/stats.py` 的事，面板不重做一份口径）。
  const streaming = !!m.streaming
  const cls = m.err ? 'err' : (m.unfinished ? 'warn' : (streaming ? 'run' : 'ok'))
  const statusText = m.err ? '请求失败'
    : m.unfinished ? '未得出结论'
      : streaming ? '进行中' : '已完成'

  return {
    // `messages` 里的下标 —— 「定位」靠它（见上面 `emit('locate')` 那段）。
    mi,
    // 🔴 `done` 帧到达前 `m.meta` 是 `null`（进行中的轮次只有 `procs`）⇒ 下面两个
    // 数**不是 0 而是未知**。模板靠 `hasMeta` 决定显示数字还是 `—`
    // （`iters` / `ms` 本身仍是数字：导出要的是"当时有没有"，`hasMeta` 已经答了）。
    hasMeta: !!(m.meta),
    iters: (m.meta && m.meta.iters) || 0,
    ms: (m.meta && m.meta.total_elapsed_ms) || 0,
    // 回放出来的轮次带服务端的行 id / 落库时间（`ChatView.restore` 保留了它们）
    // ——**只进导出**，界面上不显示（窄栏里塞一行 UUID 只是噪音）。
    turnId: m.turnId || '',
    createdAt: m.createdAt || '',
    rows, groups, agg, cls, statusText,
    // 🆕 每轮耗时的堆叠条（一行一轮，段 = 模型 + 命中筛选的工具调用），
    // 位置/长度由 `makeTl` 定。
    tl: makeTl(groups),
    // 🆕 原始 `rounds`（`[{iter, text}]`）—— 界面上只经 `groups[].text` 显示，
    // 留着它是给**导出**用：`groups[].text` 已经把那条并进去了，但导出要如实
    // 还出服务端给的那份形状（含 `iter`），而不是让读文件的人从 DOM 结构里猜。
    rounds: (m.meta && m.meta.rounds) || [],
    hasIssue: hasIssue(m, rows),
    unfinished: m.unfinished || '',
    err: m.err || '',
  }
}

/* ── 导出 JSON ────────────────────────────────────────────────────────────
   🔴 这个文件会**离开这一屏**（存盘、贴进工单、发给别人），所以它必须自带
   那两行边界说明 —— 面板上那几行提示留在面板上，文件里不写就没人看得见。
   三处如实标注的缺口（`_excluded` / `_truncation` / 逐轮的 `turn_id: null`）
   宁可让文件"看起来不完整"，也不能让它看起来比实际知道的多。 */
function doExport() {
  const payload = {
    _warning: '内部调试数据。**严禁交付给业务操作人员查看。**',
    _truncation: 'args 由服务端截到 160 字、summary 截到 120 字、每轮模型正文'
      + '（rounds[].text）截到 200 字 —— 这里没有全文。'
      + 'args **从不脱敏**（短摘要是被截断的结果，不是被脱敏过）；'
      + 'summary 是否脱敏取决于该能力包的掩码配置，未配（默认）就是原文。',
    _excluded: '不含模型思考（reasoning_content）：服务端不落库，也不在 trace 里 —— '
      + '它只在实时生成时经 SSE 推给对话流（刷新即失）。'
      + '⚠️ 与此**不同**：每轮的 `rounds[].text` 是模型**说的话**（正文，已落库、已截断），'
      + '它是"这一轮打算干什么"，别把两者当成同一个东西读。',
    _scope: '本文件的 turns 是**本线程全部轮次**，与导出时面板上的筛选无关'
      + '（filter_at_export 只记录当时在看什么）。',
    _turn_id_gap: '实时生成的那几轮 turn_id / created_at 为 null：终止帧（done）不带轮次行 id，'
      + '只有从服务端回放出来的轮次才有。它不代表那一轮没落库。',
    exported_at: new Date().toISOString(),
    conversation_id: app.conversationId || '',
    filter_at_export: filter.value,
    summary: { turns: turns.value.length, ...sum.value },
    turns: turns.value.map((t, k) => ({
      turn_no: k + 1,
      turn_id: t.turnId || null,
      created_at: t.createdAt || null,
      status: t.statusText,
      iters: t.iters,
      elapsed_ms: t.ms,
      unfinished: t.unfinished || null,
      error: t.err || null,
      // 🆕 每个「要了工具的轮」里模型说的话（`[{iter, text}]`，服务端已截到 200 字）。
      // ⚠️ 与 `tool_calls` **并列**而不是塞进某一条调用里：它属于整轮。
      // 🔴 这里导的是**原始数组**（不是渲染用的 `groups[].text`）：读文件的人
      // 要能对上服务端那一列，而不是猜这段文字挂在哪一轮上。
      rounds: t.rounds,
      tool_calls: t.rows.map(r => ({
        tool: r.tool,
        // 0 基轮次号；`null` = 上线前的历史行没有这个字段（不是"第 0 轮"）
        iter: r.iter,
        ok: r.ok,
        elapsed_ms: r.ms,
        args: r.args,
        summary: r.summary,
      })),
    })),
  }
  // 文件名用**本地时间**（人对着文件名找东西时，本地时间才对得上），
  // 文件里的 `exported_at` 仍是 ISO/UTC（跨机器比对时那个才无歧义）—— 两个都要。
  // ⚠️ 别拿 `toISOString()` 去 `replace(/[-:T]/g,'')` 再切片：那串里还有一个小数点，
  // 切到 15 位会切出 `20260924134530.`，文件名带一个孤零零的点。
  const d = new Date()
  const p2 = n => String(n).padStart(2, '0')
  const stamp = `${d.getFullYear()}${p2(d.getMonth() + 1)}${p2(d.getDate())}`
    + `-${p2(d.getHours())}${p2(d.getMinutes())}${p2(d.getSeconds())}`
  const conv = (app.conversationId || 'live').slice(0, 8)
  download(`trace-${conv}-${stamp}.json`, JSON.stringify(payload, null, 2))
}

function download(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  // 🔴 延后一拍再释放：立刻 revoke 在部分浏览器上会把**还没开始读**的下载掐掉
  // （表现是"点了导出，什么都没发生"，且不报错）。不 revoke 则是泄漏一块
  // 直到刷新才释放的内存 —— 两个都要，所以用 0ms 的延时。
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
</script>
