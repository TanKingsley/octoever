<template>
  <div class="tools-view">
    <!-- 左栏：模型视角的清单（🆕 2026-09-29 起**纯只读** —— 原本住在这里的能力包管理面
         已搬回「外部工具」屏，本屏只剩"呈现"。见脚本里 `rows` 那段）。
         🔴 右栏 `.tools-detail` 必须是它的**兄弟**，⛔ 不能嵌进来：两栏各自滚动靠的就是这个。 -->
    <div class="tools-main">
      <!-- 🆕 2026-09-30：说明整块收起来之后，入口就是标题后面这颗 `?` ——
           🔴 它住在 `<h2>` **里面**（检查 ㉓）：这一栏的直接子元素一个都不许为它增加，
           否则 `.tools-main` 就多一节、卡被挤扁（正是上一批刚修掉的那件事）。
           ⛔ 不给 `icons.js` 加"问号"图标：那个文件的规矩是**从主仓逐字拷**，而全仓没有
           可复用的问号（`alert` 是感叹号语义、且已被本屏三条横幅占着）⇒ 就用一个字符。
           🔄 🆕 2026-10-01 第五十一批：那颗 `?` 现在是 **toggle**（用户：「为啥又开了一个
           弹窗，能不能在原位置加一块文字信息」）—— 上面那条约束**照旧成立**，但它守的
           从来不是"这一栏一个子元素都不许加"，而是**默认态零占位**：说明块是 `v-if` +
           `ref(false)`，不点的时候**一个像素都不占**（下面那块有完整记录）。 -->
      <h2>可用能力<button v-if="canHint" type="button" class="tools-hint-btn"
                          title="外部服务怎么接上？" aria-label="外部服务怎么接上？"
                          :aria-expanded="hintOpen" @click="hintOpen = !hintOpen">?</button><span
            v-if="countsOn" class="tools-cnts"><span class="tools-cnt">共 {{ app.tools.length }} 项</span><span
              class="tools-cnt danger">可写 {{ nWrite }}</span></span></h2>
      <!-- ══ 🆕 2026-10-01 第五十一批：说明**就地展开**（`?` 点开就长在标题下面）═══════
           用户原话：「目前里面问号的详细注释部分为啥又开了一个弹窗，能不能在原位置加一块
           文字信息更好呢，看看有没有这种合理的方案」。已请他复核并拍板：**就地展开、
           默认收起**（当初那句「已请他复核」写在 `docs/archive/agent-workbench-design.md`）。

           🔴 第十批那三条"为什么不做浮层"的理由**对着"锚在旁边的气泡"成立，对着"就地块"
           一条都不适用** —— 记在这里，免得下一批有人把它读成"推翻了既有结论"：
             ① 红线说的是「浮层要挂在根节点上、⛔ 别为它再写一套遮罩」—— 就地块**没有遮罩、
                没有定位**，压根不是浮层；
             ② 「`.tools-main` 自己就是滚动容器 ⇒ 气泡原地放会被裁掉或跟着滚走」—— 那是
                **绝对定位**才有的病，普通流里的块**不会被裁**（容器自己滚）；
             ③ 真做气泡要 Teleport + `getBoundingClientRect` + 三套监听 + 视口夹取 ——
                这里一样都不需要。
           ⇒ 本批分辨的是「锚在旁边的气泡」与「就地一块文字」这两件事，⛔ 不是把旧结论翻回去。

           🔴 **落点只能是 `.tools-main` 的直接子元素**（`mainKids[1]`，紧跟 `<h2>`）：
           塞进卡（`.tv-list`）里是不行的 —— 卡只在 `v-else` 那个分支渲染，而**空态**
           恰恰是最需要这块说明的时候（空态行里那句「为什么？」点的就是它）⇒ 塞进卡里
           就变成"空态点 `?` 没有任何反应"。

           ⚠️ **如实记账**：这一栏**确实**多了一节（原先只有 `<h2>` / intro `<p>` /
           空态那一行 / 卡）。上面那条"直接子元素一个都不许增加"的口径据此**收窄成它
           真正守住的东西**：**默认态（`hintOpen === false`）零占位** —— `v-if` + 初值
           `false` ⇒ 不点的时候一个像素都不占。用户自己点开、再点一下就没的一节，
           与"常态下平白多一节"是两回事。
           🔴 它 `flex:none`（`agent.css` 的 `.ext-sk-note` 那条）：卡
           （`.tv-list{flex:1;min-height:0}`）是这一栏**唯一**可伸缩的一节。
           ⚠️ 矮屏下展开它会让行区**变矮**（不是唤醒兜底滚动条 —— `.tv-list` 有
           `min-height:0`）⇒ 已记进 `memory/pending-browser-verification.md`。

           ⚠️ 正文 = 原先浮层里那一整段，**逐字照搬**（⛔ 不重写）：那句话与那段"怎么修"
           只此一处，检查 ⑰ 钉着「没有任何外部能力」那句⛔ 不许在这里重复（它住在下面
           那行 `.tools-hint-warn` 上）。 ═══════════════════════════════════ -->
      <div v-if="hintOpen" class="ext-sk-note">
        外部服务由平台统一配置：先<strong>勾选启用</strong>、再给它<strong>一个启用中的能力包</strong>，缺一条这里就不会出现。
        <span v-if="!hasExternal">也可能是本空间把它停用了（左栏「外部能力包」里能看见原因并勾回来），
          或平台刚重启过 —— 这一屏每次进来都会重新读一次。</span>
        <a href="#" @click.prevent="app.activeTab = 'ext'">前往左侧「外部工具」</a>
        <span style="color:var(--c-text-muted)">（各空间还要在空间管理里单独开通）</span>
      </div>

      <!-- 🆕 2026-09-30：这段从 6 行压到 2 句（用户：「这一段话是否可以再精简下呢」）。
           砍掉的是**两处冗余**（⛔ 不是把信息丢给用户自己猜）：
             · **「内置三件：查业务库 / 检索知识库」这个枚举** —— 内置工具早就不止三件，
               而且列表的「类型」列已经**逐行**标了 内置 / 外部，枚举在这里只会过期；
             · 🔄 **「每个工具都要先勾选启用、再声明数据出境口径」那半句**（2026-10-01 起
               措辞已随口径反转改成「再给它一个启用中的能力包」，下面那段浮层里跟着改了）
               —— 标题旁那颗 `?` 就地展开的那一块里**逐字**说着同一件事（它还是可操作的那一份）。
           留下的是两根轴（内置模块 / 平台配置的外部服务）+ 「列的是能力，不是每次都用」
           + 「实际用了哪些看过程卡」这条下一跳。 -->
      <p>
        模型能调用的能力 = 本空间开通的<strong>内置</strong>模块 + 平台配置的<strong>外部服务</strong>；
        列在这里 ≠ 每次都会用到 —— 实际用了哪些，看对话里那张过程卡。
      </p>

      <!-- 🆕 🔴 **一个外部行都没有时必须把这件事说出来**（用户 2026-09-29：
           「另外，外部能力怎么没有在列表里面展示了啊」）。本批删掉了"未装配的能力包
           补行"（用户拍板）之后，「包被挡住」与「平台压根没配」在这一屏**长得一模一样**
           —— 都是一行 `mcp__` 都没有、也没有任何解释，于是看起来像功能坏了。
           这与本屏下面那三条 banner、以及后端 `empty_toolset_reason` 是**同一条纪律**：
           **为空必须给原因，⛔ 不静默退化**（⚠️ 后端那一支的闸是"工具集为空"，
           本屏这一支补的正是它够不着的那半段：内置还在、只是外部没有）。

           🆕 2026-09-30（用户：「下方的提示语句，能不能支持折叠，不要默认展示，弄成一个浮窗
           可以吗…我需要默认不去看，要去看的时候自己展开即可」）：原来那一大块常驻说明
           （第十批刚从卡**下方**搬到卡**上方**的那块）收了起来 —— 收起来的代价是
           "又变成一行 `mcp__` 都没有、也没有解释"，而**他不会去点那个 `?`**（上面那两次报障
           证明的正是这一点）⇒ **空态这一行留在外面**，且它自己就是**第二扇门**
           （点了照样展开标题下那一块）。
           有外部能力时**一行都不渲染**，"默认不去看"在常态下 100% 成立。
           🔴 那句话**只此一处**：标题下那块就地说明里⛔ 不再重复「没有外部能力」那句，
             下一跳（「勾回来」+ 去「外部工具」屏）住在就地块里。
           🔴 行上的门 = `canHint && !hasExternal`：少了 `!hasExternal` ⇒ 明明有外部能力也
             照样说"没有任何外部能力"；少了 `canHint`（⚠️ `toolsLoaded` 在**失败态也是 true**，
             挡不住）⇒ 请求失败时这一行与紧接着那条"没读到"横幅说相反的话。
           ⚠️ 本屏**不许**自己去读平台配置来判因（那是第二个读面，检查 ⑨ 钉着）⇒ 只说"没有"
             这个**事实** + 下一跳，⛔ 不猜是哪一条（怎么修见标题下那块）。 -->
      <div v-if="canHint && !hasExternal" class="tools-hint-warn">
        这一屏现在没有任何外部能力。
        <a href="#" @click.prevent="hintOpen = true">为什么？</a>
      </div>

      <!-- 🆕 2026-09-29：本屏**回归只读呈现面**，于是读取中只看**一条腿** ——
           `app.toolsLoaded`。能力包那份清单已经搬回「外部工具」屏（那里才是它的编辑面），
           本屏不再去取 ⇒ 原来那句"等两条腿"（`capLoading`）连同 `loadCaps()` 一起删掉了。 -->
      <div v-if="!app.toolsLoaded" class="empty-fill">正在读取…</div>

      <!-- 🔴 **没读到 ≠ 一个都没有**（三态见 `stores/app.js` 的 `toolsFailed` 那段）：
           合成一条的话，一次请求失败会被渲染成"该空间未开通模块"这个**假结论**，
           而它的处置方向与真因（重试）正好相反。 -->
      <div v-else-if="app.toolsFailed" class="chat-banner warn" style="margin:0;">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div>
          <b>工具清单没读到</b><br>
          这不代表本空间没有可用能力 —— 这一次请求没成功。刷新页面重试。
        </div>
      </div>

      <!-- 🔴 为空时**必须给出原因**（`note` 来自服务端），不能只显示「暂无数据」：
           「没开通模块」和「模型没选工具」是两回事，排障路径完全不同。
           🆕 门**收回 `app.tools.length`**（2026-09-29 之前一度是 `rows.length`）：
           那时清单里还会补"未装配的能力包"行，而本批之后**一个包只可能以"已装配的
           工具行"的形式出现**（未装配的包不在这张清单里）⇒ 两个条件重新等价，
           用 `app.tools.length` 更直白（它就是这一屏的全部数据源）。 -->
      <div v-else-if="!app.tools.length" class="chat-banner warn" style="margin:0;">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div>
          <b>当前空间没有可作为工具的能力</b><br>
          {{ app.toolsNote || '服务端没有给出原因。' }}
        </div>
      </div>

      <!-- 🆕 v-else：上面三态之下才渲染清单。原来是 `v-for` 无条件渲染 0 行，
           等价；显式写出来是为了让"没读到 / 一个都没有"这两态**不摆一张空表**。 -->
      <div v-else class="tv-list">
        <!-- 🆕 筛选栏 + 汇总数（用户 2026-09-29：「列表需要添加筛选栏，以及汇总数展示」）。
             🔴 它是 `.tv-list` 的**第一个子元素**，而且**自己不带任何条件** —— 那三态
             （读取中 / 没读到 / 一个都没有）由上面那条链兜住 ⇒ 那些状态下**不可能**
             出现一条筛选栏（也就不可能出现"没有能力"的横幅旁边还摆着一排筛选项）。
             🔴 两组的词**从 `KIND` / `SE` 派生**（⛔ 不写第二份词表）；读写是**四档**
             （全部 / 只读 / 可写 / 未声明），理由见脚本里 `matchRow` 那一段。
             ⚠️ 组名（类型 / 读写）**必须可见**：两组都以「全部」开头，没有组名的话
             用户分不清哪个「全部」是哪一个 —— 这两个词与表头逐字一致。
             🆕 2026-09-30（用户：「上方的筛选，能不能改为下拉筛选项」）：两组从**分段按钮**
             换成**原生 `<select>`**。
             🔴 **为什么原生可以、自绘浮层不行**：`.tv-list` 确实有 `overflow:hidden`，自绘的
             绝对定位浮层会被它裁掉（所以那一块说明宁可**就地长在普通流里**、也⛔ 不做气泡）；
             而原生 `<select>`
             的弹层是**浏览器/系统在页面绘制树之外**画的一层，不是 DOM 盒子，祖先的 overflow
             裁不到它。⚠️ 这是**规格推理**，不是本仓验过的事（无头 Chrome 不画原生弹层，
             `toolsview_render_smoke_check.js` 跑的又是空态）⇒ 真机那一眼记在
             `pending-browser-verification.md`。
             🔴 唯一会让这件事**变成真的**的写法：给控件加 `size` / `multiple` —— 那一刻它从
             "弹出层"变成**页内列表框**，就**真的**会被裁。⛔ 永远别加（`⑲` 与 `T106` 守着）。 -->
        <div class="tv-flt">
          <input v-model="q" class="tv-flt-in" type="search" placeholder="搜索名称或说明" />
          <div class="tv-flt-g">
            <span class="tv-flt-lb">类型</span>
            <select v-model="fKind" class="tv-flt-sel">
              <option v-for="o in KIND_OPTS" :key="o.v" :value="o.v">{{ o.t }}</option>
            </select>
          </div>
          <div class="tv-flt-g">
            <span class="tv-flt-lb">读写</span>
            <select v-model="fEff" class="tv-flt-sel">
              <option v-for="o in EFF_OPTS" :key="o.v" :value="o.v">{{ o.t }}</option>
            </select>
          </div>
          <button v-if="fltOn" type="button" class="tv-flt-clear" @click="clearFlt()">清除</button>
          <!-- 汇总小字：`共 N 项 · 内置 X · 外部 Y` 是**全量**，`筛出 M` 才随筛选变
               —— 两个口径混成一个数就分不清"是我筛掉了"还是"平台就这么多"。 -->
          <span class="tv-flt-n">{{ cap }}</span>
        </div>

        <div class="tv-head">
          <span>名称</span>
          <span>介绍</span>
          <span>类型</span>
          <!-- 🔴 「读写」而不是「增删改查」：后端只有**读 / 写**这一根轴的数据
               （外部工具 = 对方的两个布尔注解，`destructive_hint` 一律折成 write，
               分不出删与改；内置工具的 `write_op` 只有 create/update 且刻意不回吐界面）。
               表头写「增删改查」= 承诺一件平台上查不到的事。 -->
          <span>读写</span>
        </div>

        <!-- 🆕 行区：卡里的**第三节**，也是这一屏**唯一自己滚的地方**（用户 2026-09-29：
             「目前是整个页面可以下拉，我不希望页面动。数据多的话，我觉得列表内部有
             下划控件即可」）。上面两节（筛选栏 / 表头）**不在这一层里** ⇒ 能力再多
             它们也不会滚走 —— 原来整栏一起滚，看起来就是"整个页面在动"。
             ⚠️ 这一层与 `.tv-body` 那条 CSS 是一对：卡是竖排 flex 容器、行区吃满
             余下的高度（为什么不是定高 / 不是 sticky，见 agent.css 那段注释）。
             ⛔ 别把筛选栏或表头搬进来：搬进来 = 本批要消掉的那个现象原样回来。 -->
        <div ref="bodyEl" class="tv-body">
          <!-- 🔴 清单只有**这一次** `v-for`、也只剩**一种**行（2026-09-29 本屏回归只读）。
               本批删掉的两样东西（都别再长回来）：
               · **服务抬头行**（`.tv-svc*`）：用户「外部能力包无法实现扁平吗，就和上方的
                 内部能力一致」—— 外部行现在与内置行**完全同形**，抬头整条删掉；
               · **第五格「操作」**（勾选 / 启用 / 编辑 / 删除）：那是**写面**，
                 随能力包管理面一起搬回「外部工具」屏。
               行的身份仍是 `t.key` ＝ 工具名字，⛔ 不是下标：`app.tools` 每次 fetch
               整份替换，下标方案下一次刷新就会指向**另一个工具**。 -->
          <!-- ⚠️ 循环源是 **`paged`**（筛过 + 换过页的那一份），⛔ 不是 `rows`：忘了换的话
               筛选栏按下去什么都不会发生，而界面一点错都不报（第十二批起 `paged` 是
               `shown` 再切一页 —— `paged` 忘了接上 `shown` 就是同一类错：筛了没用）。 -->
          <template v-for="t in paged" :key="t.key">
            <!-- 🔴 选中键是**名字**（与行的 `:key` 同一口径），⛔ 不是下标：`app.tools` 每次
                 fetch 都是**整份替换**，下标方案下一次刷新就能让"选中的第 3 项"变成**另一个
                 工具**，而界面看不出换了人 —— 详情栏静默换成别人的说明，看着完全正常。
                 🔴 介绍那格显示的是 `t.intro.short`（**短句**：剥掉给模型看的机器头 +
                 只到第一个句号），`:title` 挂的才是**整串原文** —— 两者缺一不可：
                 只截断不挂 title ⇒ 被省掉的字永远看不到；只挂 title 不截断 ⇒ 那一格
                 被机器头占满，正文一个词都看不见（见脚本里 `introOf` 那段）。
                 🔴 `.tv-desc` 的单行截断是这一屏能变短的**全部**依据（列只有 2/3 宽），
                 `:title` 是它的补偿；`.tv-row.w` 那条红边＝"这一行会改数据"。 -->
            <div class="tv-row"
                 :class="{ on: cur && cur.name === t.name, w: writes(t) }"
                 role="button" tabindex="0"
                 @click="selName = t.name" @keydown.enter.prevent="selName = t.name">
              <!-- 🔴 名字格是**两截**：外部行把平台前缀（`mcp__`）单独染灰、去掉粗体，
                   余下仍是原来的粗体等宽 —— 一列名字里"哪一段是平台拼的"一眼可见。
                   🆕 2026-11-27（客户侧可用性批）：正文那截换成 `t.dn` = **人话名**（内置工具
                   查 `TOOL_CN`），查不到就回落 `t.nm.rest`（外部工具全走这条）⇒ 一列里
                   内置是中文、外部仍是 id，两种本来就该长得不一样。
                   ⚠️ 前缀截 + `t.dn` 都来自 `rows` 里算好的那份，⛔ 别再写一份 `t.name`：
                   那样外部行会把前缀显示**两遍**（`mcp__mcp__demo__lorem`）；id 本身留在
                   `:title="t.name"` 上（悬停看全），右栏标题下面还有一整行。 -->
              <span class="tv-name" :title="t.name"><span
                  class="tv-name-p" v-if="t.nm.pre">{{ t.nm.pre }}</span>{{ t.dn }}</span>
              <span class="tv-desc" :title="t.description">{{ t.intro.short }}</span>
              <span class="tv-kind" :class="t.kind.cls">{{ t.kind.label }}</span>
              <!-- 第四格：读写。🔴 显示的是 `short`（56px 装不下「未声明只读性」），
                   完整语义挂 `:title` 上（悬停可读）+ 右栏那颗 chip 上是全称。
                   ⚠️ 这一格与行最左那条红边**不是同一件事**：红边只标"会改数据"（两支合一），
                   这一格是四态（内置三态 + 外部两态）⇒ ⛔ 别把两者合并。 -->
              <span class="chip" :class="t.eff.cls"
                    :title="t.eff.label">{{ t.eff.short }}</span>
            </div>
          </template>

          <!-- 🔴 **两种"空"是两句不同的话**（⛔ 不许合成一句）：
               · 上面那一支 `!app.tools.length` ＝ 这一屏**一个工具都没有**（给的是服务端的原因）；
               · 这一支 `!shown.length` ＝ **你自己筛掉了**。
               合成一句 = 把"你筛掉了"渲染成"这个空间没有能力"，而两者的处置方向**正相反**
               （前者要改筛选，后者要找管理员）。
               ⚠️ 它在**行区里**（与行同一层）：留在外面的话，筛选空态时这句话会顶在
               表头下面 —— 与"满屏是行"时不是一个位置。 -->
          <div v-if="!shown.length" class="tv-d-none tv-flt-none">
            没有符合条件的能力 —— 换个词，或者把筛选切回「全部」。
          </div>
        </div>

        <!-- 🆕 换页栏（2026-09-30 用户：「下方的列表，还是需要换页控件，每页展示条数需
             动态调整」）—— 卡里的**第四节**，与筛选栏 / 表头同属"钉住不滚"那一类。
             ⛔ 别把它搬进 `.tv-body`：搬进去它就跟着行一起滚走，而换页栏要的正是
             "翻页的手**永远在同一个地方**"（那正是它替代掉内部滚动条的理由）。
             🔴 那道 `shown.length` 门：一条都没筛出来时换页没有意义 —— 行区里已经有一句
             「没有符合条件的能力」，再摆一条"第 1 / 1 页"就等于给空清单发号施令。
             🔴 这里照样**不**给每页条数配 `<select>`（第十二批定的是"条数随行区实测"），
             但理由**不是** `overflow:hidden` —— 原来写的那条理由是**错的**：原生 `<select>`
             的弹层不在页面绘制树里，祖先裁不到它（筛选栏那两组下拉就是原生 `<select>`）。
             真理由：条数是**实测**出来的（行区高 ÷ 行高，见 `measurePageSize`），
             再给一个手选档就是第二份事实源，两者迟早打架。
             ⚠️ 别把这条与浮层那条混了：右侧那颗 `?` 的浮层是**根节点上**的遮罩弹窗 ——
             它才是**真**受 `overflow:hidden` 约束的那个（自绘浮层会被裁掉）。

             🆕 **2026-09-30 第十五批：形状整套换成爬虫「任务历史」那一款**
             （用户：「目前换页控件能不能弄成爬虫采集当中那个任务历史的那个控件，另外就是
             距离页面底部目前太高了，近一点。再就是控件是永远不动的」）——
             件从三件变八件：共 N 条 / ◀ 上一页 / 「第 X 页」药丸 / `/ 共 Y 页` /
             下一页 ▶ / 跳至 / [输入] / 页，逐字照抄 `frontend-crawl/src/views/TasksView.vue`
             的那个 `.pagination`（类名改前缀：`tp-*` 在本文件所属的 agent.css 里
             **已经被 TracePanel 占了**）。
             ⚠️ 「共 N 条」读 `shown.length`（**筛出来的**），⛔ 不是 `app.tools.length`
             —— 后者是全量口径，与页数打架（筛选栏那行"共 N 项 · 内置 X · 外部 Y"才是全量）。
             ⚠️ 两个按钮的标签、`disabled` 边界、`gotoPage(page ± 1)` 三样**一个字没改**
             （它们被旧判据钉着，改了就是白改）。
             ⚠️ 「跳至」那个格子是**受控输入**，判据只有一条：回车交给 `goJump`（夹取全在
             `gotoPage` 里，⛔ 这里不再夹第二遍），Esc 只清空。 -->
        <div v-if="shown.length" class="tv-pager">
          <span class="tv-pg-total">共 {{ shown.length }} 条</span>
          <button type="button" class="tv-pg-b" :disabled="page <= 1"
                  @click="gotoPage(page - 1)">◀ 上一页</button>
          <span class="tv-pg-pill">第 {{ page }} 页</span>
          <span class="tv-pg-gap">/ 共 {{ totalPages }} 页</span>
          <button type="button" class="tv-pg-b" :disabled="page >= totalPages"
                  @click="gotoPage(page + 1)">下一页 ▶</button>
          <span class="tv-pg-goto">跳至</span>
          <input v-model.number="jumpPage" class="tv-pg-in" :placeholder="String(page)"
                 aria-label="跳到指定页" @keyup.enter="goJump" @keyup.esc="jumpPage = null">
          <span class="tv-pg-gap">页</span>
        </div>
      </div>

    </div>

    <!-- ── 右栏：常驻详情 ─────────────────────────────────────────────────────
         `v-if` 只看**有没有行**，⛔ 不看有没有选中 —— 选中态由 `cur` 的回落兜底
         （默认第一行；选中的工具从清单里消失时自愈回家）。三态下整块不渲染：
         那时"没有可显示的工具"是事实，摆一个空右栏只会让人以为坏了。
         🆕 2026-11-07（全局 UI 批 4）：**行已经键盘可达** —— `.tv-row` 挂
         `role="button"` + `tabindex="0"` + `@keydown.enter`，形状照报告屏
         `.rpt-tr` / `.rpt-sumrow` 的既有约定（那批起本仓已有 `tabindex`/`role`，
         旧注释写的"0 处"早已过期）。焦点环见 `.tv-row:focus-visible`。 -->
    <aside v-if="app.tools.length" class="tools-detail">
      <!-- 🔴 0 命中时**不许**把 `cur` 的回落（`app.tools[0]`）露出来 —— 那是**清单里
           根本没有的一行**，而列表上"没有符合条件的能力"这句话正好与它矛盾。
           用户拍板的是"右栏跟着筛选走" ⇒ 没有结果时这一栏也跟着空，如实说一句。 -->
      <template v-if="shown.length">
        <div class="tv-d-head">
          <!-- 🆕 2026-11-27（客户侧可用性批）：标题换成人话，id 退到下一行。
               ⛔ 表里没有的工具回落显示 id（与 `cnOf` 同一条路），⛔ 不留空。 -->
          <span class="tv-d-name" :title="cur.name">{{ cnOf(cur.name) || cur.name }}</span>
          <span class="tv-kind" :class="kindOf(cur).cls">{{ kindOf(cur).label }}</span>
          <span class="chip" :class="effect(cur).cls">{{ effect(cur).label }}</span>
        </div>
        <p v-if="cnOf(cur.name)" class="tv-d-id">{{ cur.name }}</p>
        <!-- 🆕 右栏 = **详细**那一份（用户：「在右侧详情处可以详细点」）：列里省掉的机器头
             在这儿变成一行**来源**（服务 / 远端工具 ·「包名」），正文给**全文**。
             🔴 来源行**带门**：内置工具的说明没有头 ⇒ 那一行整个不渲染，⛔ 不留一条空段
             （"没有来源"与"有来源但没读到"在界面上必须是两件事）。 -->
        <p v-if="curIntro.prov" class="tv-d-prov">{{ curIntro.prov }}</p>
        <p class="tv-d-desc">{{ curIntro.body }}</p>
        <!-- 🔴 下面两句是**逐字搬自列表行**的，一个字都不许减 —— 它们原本长在卡片上，
             现在列表行装不下（行必须是一行），但"用户第一次撞见确认框时以为平台坏了"
             这件事只有第②句能解释。 -->
        <!-- ① 只有 `write` 才有这一句：那是**对方逆着自己利益**说的唯一一句话
             （承认有副作用 = 降低被调用的概率）⇒ 值得单独提。`unknown` 零信息量，
             再刷一句只会把真提醒淹掉（与后端 `_side_effect_note` 同一口径）。 -->
        <p v-if="cur.side_effect === 'write'" class="tv-d-warn">
          对方自己把这个工具标为非只读/破坏性 —— 调用它可能在对方系统里产生副作用。
        </p>
        <!-- ② 内置写工具：与上面那一句**不是同一件事**（那是第三方的自述，
             这是平台自己的准入结论）⇒ 另起一句，⛔ 别合并。它要说清的也**不是**
             "危险"，而是**接下来会发生什么**：模型不会直接调它，用户会在任务卡上
             看到一条「批准并执行」。不写这一句的话，用户第一次撞见确认框时
             会以为平台出错了。 -->
        <p v-else-if="!cur.side_effect && !cur.readonly" class="tv-d-warn">
          这是平台的<strong>写工具</strong>：调用会真的改动平台上的数据/状态。
          ⇒ 执行前会停下来等你确认（在对话或「任务」屏的卡片上点「批准并执行」），
          不会自动跑掉。
        </p>

        <!-- ── 入参 ────────────────────────────────────────────────────────────
             位置在两句披露**之后**：披露是危险信息、要紧贴说明；入参是参考资料。
             🔴 三态（拿不到 / 真没有 / 对方没说）**不许压成两态** —— 见 `paramRowsOf` 那段。 -->
        <div class="tv-d-sec">
          <div class="tv-d-sec-h">入参</div>
          <p v-if="params === null" class="tv-d-none">
            没有拿到这个工具的入参说明。
          </p>
          <p v-else-if="!params.length" class="tv-d-none">
            {{ isExternal(cur) ? '外部服务没有声明这个工具的入参。' : '这个工具没有入参。' }}
          </p>
          <div v-else class="tv-params">
            <div v-for="p in params" :key="p.name" class="tv-p">
              <div class="tv-p-h">
                <code class="tv-p-name">{{ p.name }}</code>
                <span class="tv-p-type">{{ p.type }}</span>
                <span class="tv-p-tag" :class="{ req: p.required }">{{ p.required ? '必填' : '可选' }}</span>
                <span v-if="p.def !== ''" class="tv-p-tag">默认 {{ p.def }}</span>
              </div>
              <!-- 参数自己那句说明：**对方/平台写的原文**，⛔ 不翻译、不改写 -->
              <p v-if="p.desc" class="tv-p-desc">{{ p.desc }}</p>
              <!-- 🆕 示例 / 可选值：schema 里真写了才渲染（内置工具的 schema 目前都没写，
                   外部工具的 JSON Schema 可能带 `examples` / `enum`）—— 有就照原文显示，
                   ⛔ 不替对方编一个"看起来合理"的例子。 -->
              <p v-if="p.ex" class="tv-p-ex">示例 <code>{{ p.ex }}</code></p>
              <p v-else-if="p.en" class="tv-p-ex">可选 <code>{{ p.en }}</code></p>
            </div>
          </div>
          <!-- 🔴 出参：**平台没有这个概念** —— 工具的返回值是一段直接交给模型的文本
               （处理器的契约就是 `async (args, ctx) -> str`），没有结构可列。
               这是"不存在"，⛔ 不是"还没做"：写成待办会让下一个人去实现一个不该存在的东西。 -->
          <p class="tv-d-none">
            平台不提供出参说明 —— 工具的返回值是一段直接交给模型的文本，没有结构可列。
          </p>
        </div>
      </template>
      <p v-else class="tv-d-none">当前筛选没有匹配的能力。</p>
    </aside>

  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, onUnmounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'

const app = useAppStore()

/* 标签（D24 + 写工具批）。**两条轴不要混**：
   ① `side_effect` = **外部工具**的自述三态；② `readonly` = **内置工具**的平台结论。

   🔴 外部那边 **`readonly=false` 不能一律叫「可写」** —— 它把两件事压成了一句话：
   「对方明确标了可写」（逆着对方利益说的，有信息量）与
   「对方什么都没说」（零信息量）。合并显示 = 把唯一值得看的那个信号抹掉。

   ✅ **写工具批（2026-09-25）改掉了一处会被这屏放大的错标**：`side_effect` 只有
   外部工具才有（内置工具恒空串），原来的回落是
   `readonly ? 只读 : 未声明只读性` ⇒ 平台新加的**内置写工具**（`schema_reindex`）
   会被标成「**未声明只读性**」。而事实**正相反**：平台声明了，还声明了两遍
   （`needs_approval` + `write_op ∈ WRITE_OPS`，见 `agent/tools.py::space_toggleable`）。
   把那句"不知道"摆在用户面前，比不标更坏 —— 它会让人以为平台自己心里没数。
   ⇒ 空串这一支再按 `readonly` 分成「只读 / 平台的写工具」两态。 */
const SE = {
  read: { label: '只读', short: '只读', cls: 'ro' },
  write: { label: '对方标为可写', short: '可写', cls: 'rw' },
  unknown: { label: '未声明只读性', short: '未声明', cls: 'unk' },
  // 🆕 内置写工具：平台的准入结论，⛔ 与「对方标为可写」不是同一件事（别合并色块文字）
  builtin_write: { label: '写操作', short: '可写', cls: 'rw' },
}
/* 🔴 `label` 与 `short` 是**同一个对象里的两种渲染**，⛔ 不是两处定义：
   `label` 是完整语义（右栏那颗 chip 用，那儿有整栏宽）；`short` 是列表第四格用的
   两三个字（那一格只有 56px，「未声明只读性」放不下）。两个词同一份数据 ⇒ 改文案
   时不会漏改一边，也就不会出现"列表说 A、详情说 B"。⛔ 别在模板里就地写中文短词。 */
function effect(t) {
  if (t.side_effect) return SE[t.side_effect] || SE.unknown
  return t.readonly ? SE.read : SE.builtin_write
}

/* ── 列表 / 右栏详情（2026-09-29 改版）─────────────────────────────────────

   🔴 **选中的键是名字，⛔ 不是下标**。`app.tools` 每次 fetch 都是**整份替换**
   （`stores/app.js`：`tools.value = d.tools || []`），内容随模块开关与平台配置变。
   下标方案下一次刷新就能让"选中的第 3 项"变成**另一个工具**，而界面没有任何地方
   看得出换了人 —— 详情栏静默换成别人的说明，看着完全正常。
   名字是后端目录的主键（`mcp_ext.tool_name()` 保证外部名唯一），行的 `:key="t.name"`
   已经是它 ⇒ 同一个列表里不许有两种身份口径。

   回落 `|| app.tools[0]` 一举两得：① 默认选中第一行（不用额外初始化）；
   ② 自愈 —— 选中的工具从清单里消失（模块被关 / 能力包被停用）时回落到第一行，
   ⛔ 而不是让详情栏停在一个**已经不在清单里**的工具上（那是**错的信息**）。

   🆕 **2026-09-29 本批（添加筛选栏）另加了一处写点**（下面那个 `watch`），
   这一段原先写着「因此**没有第二处写点**」—— 那句话现在**只对手动点选与 fetch 成立**，
   必须说明为什么这一处不算破例，⛔ 不能只把这句话删掉：
   · 原来防的是 **fetch 驱动**的静默换人 —— 用户**没点任何东西**，`app.tools` 整份换了，
     选中项跟着变成另一个工具，而界面看不出换过人；
   · 新加的那一处是**用户自己按下的筛选**：可见、可逆、他正看着列表变短。
     这时**不动**才是错的信息 —— 右栏会停在一个**不在可见清单里**的工具上
     （列表里没有它，而右栏在讲它，用户没有任何办法把两栏对上）。
   ⇒ 两者的区别是「**谁改的**」：一个是系统，一个是用户本人。
   ⚠️ 写点仍然**只写名字**（`list[0].name`），⛔ 不写下标、⛔ 不写整个对象 —— 与上面第一条同源。 */
const selName = ref('')
const cur = computed(() =>
  app.tools.find(t => t.name === selName.value) || app.tools[0] || null)

/* 内置 / 外部：判据 = **名字前缀**。⛔ 别新造第二套判据 —— 后端 `mcp_ext.PREFIX = "mcp__"`
   是唯一实现，`agent/loop.py` 自己也用它区分外部工具的超时与目录（`_tool_timeout` /
   `_tool_catalog`）。词汇用本屏既有的**内置 / 外部**（intro 写「内置模块」，配置面板写
   「内置工具 / 外部工具」），⛔ 不引入「内部」。
   ⚠️ 名字**不可反解**（`mcp__a__b__c` 的边界有歧义）⇒ 只准做前缀判断，绝不解析。 */
const KIND = {
  builtin: { label: '内置', cls: 'in' },
  external: { label: '外部', cls: 'ext' },
}
/* 🔴 平台前缀在**前端只此一处**：`isExternal` 与名字格的分色都从它派生。后端
   `mcp_ext.PREFIX`（`mcp_ext/__init__.py`）是唯一实现，这里逐字同形 —— 漂开了
   界面上只是"名字看着有点怪"（检查 ⑳ 有一条跨 py/js 的封条钉着这件事）。 */
const EXT_PREFIX = 'mcp__'
function isExternal(t) { return t.name.startsWith(EXT_PREFIX) }
function kindOf(t) { return isExternal(t) ? KIND.external : KIND.builtin }
/* 名字格的两截：外部行把平台前缀摘出来单独上色（灰 + 常规字重），余下的仍是原样的
   粗体等宽 —— 一列灰名字里，"这一截是平台拼的"一眼可见。
   🔴 两条硬要求：① `pre + rest` 必须**逐字等于**原名字（名字是这一屏的主键，
   切错一个字符就是另一行）；② **内置行不切**（`pre` 是空串），否则 `schema_reindex`
   会被砍成 `reindex`，而那看起来就像"名字本来就长这样"。
   ⛔ 只切前缀，绝不去反解 `mcp__a__b__c` 的边界（`KIND` 上面那段注释：反解有歧义）。 */
function nameOf(t) {
  const n = t.name
  return isExternal(t)
    ? { pre: EXT_PREFIX, rest: n.slice(EXT_PREFIX.length) }
    : { pre: '', rest: n }
}

/* 🆕 本屏的清单里**有没有外部行** —— 只有一个消费者：标题下那行空态提醒（一个外部行都没有时，
   它要说一句"现在没有任何外部能力"，见模板里那段注释）。怎么修住在 `?` 的浮层里。
   ⚠️ 判据复用同一个 `isExternal`，⛔ 不重写一遍前缀判断（那会变成第二套实现）。 */
const hasExternal = computed(() => app.tools.some(t => isExternal(t)))

/* 🆕 2026-09-30：`?`（在 `<h2>` 里）与空态那一行**共用**的一份门 —— 两处消费者都只写
   `v-if="canHint"`，⛔ 别把下面这三条抄两遍：抄两遍之后"失败态也弹"那种改法会**只改一处**，
   而变异锚点（T65）也会因为不再唯一而静默失效。
   🔴 第三条 `!app.toolsFailed` 是**必须的**：`toolsLoaded` 在失败态**也是 true**，靠它挡不住 ——
   少了这条，请求失败时那一行会说"这一屏现在没有任何外部能力"，而紧接着的横幅正说相反的话。 */
const canHint = computed(() => app.toolsLoaded && app.canConfigureExternal && !app.toolsFailed)

/* 说明块的开关：🔴 初值必须是 `false`（用户：「我需要默认不去看，要去看的时候自己展开即可」）。
   🔄 🆕 第五十一批它是**就地展开**（⛔ 不再是遮罩弹窗）⇒ 关法只剩两条：**再点一次那颗 `?`**、
   Esc。🔴 因此 `?` 上那句**必须是 toggle**（`hintOpen = !hintOpen`）—— 只置位的话，用户
   点第二下**没有任何反应**，而浮层那三条关法（点遮罩 / ✕）已经一起没了。
   ⚠️ 下面空态那一行里那句「为什么？」**只开不关**（`= true`）：它是从"一个外部能力都没有"
   那行点进来的，想要的是"看到说明"；再点一次把它关掉是反直觉的（检查 ㉓ 钉着这一对差别）。 */
const hintOpen = ref(false)
function _hintEsc(e) { if (e.key === 'Escape' && hintOpen.value) hintOpen.value = false }

/* 🗑️ 曾经的第五态 `SE_NONE`（「未装配的能力包 ⇒ 读写口径取不到」）已随本批删除：
   未装配的包**不再进这张清单**（用户拍板），于是这一屏的每一行都是模型真能调的
   工具，也就**都有一份读写口径**。⛔ 别为"万一以后又有没口径的行"把它加回来 ——
   真有那一天，那一行该做的是**不进清单**，不是在格子里写 `—`。 */

/* 行上那条红边（`.tv-row.w`）：**两个判据合起来**才等于"这一行会改数据" ——
   与右栏那两句披露的条件**完全同一口径**（`side_effect === 'write'`＝对方自述可写；
   `!side_effect && !readonly`＝平台的写工具）。⛔ 别只写一支：漏掉后一支，闸门 A
   放行的那批内置写工具（`schema_reindex` 一类）会在列表上**隐形**。
   🗑️ 本批同时删掉的第三支 `if (t.unassembled) return false`：那一类行已经不在清单里。
   ⚠️ 判据本身**一字未动** —— 它只对"清单里的行"负责。 */
function writes(t) {
  return t.side_effect === 'write' || (!t.side_effect && !t.readonly)
}

/* ── 右栏「入参」────────────────────────────────────────────────────────────
   数据来自 `ToolSpec.input_schema`（`GET /agent/tools` 从 2026-09-29 起会带上它）。
   🔴 **三条分支，⛔ 不许压成两条**：
     ① `schema` 不是对象（后端还没重启 / 老 dist 混跑）→ `null` = **拿不到**；
     ② `properties` 为空 → `[]` = **确实没有入参** —— 内置那 9 个是平台自己写的
        `{"type":"object","properties":{}}`（是**事实**），外部那份空是**对方没声明**；
     ③ 有参 → 一行一个。
   压成两条的话，① 会被渲染成「这个工具没有入参」这个**假结论**（界面看不出区别）——
   与这一屏上面那三条 banner 防的是同一个错：「**没读到 ≠ 一个都没有**」。
   ⚠️ 与提取那屏的 `paramsOf`（`ExtView.vue`）口径相同，但那边回 `[]` 就够（它只做
   提示填充）；这边必须把"拿不到"和"真没有"分开 ⇒ 名字另起一个，⛔ 别互相冒充。
   ⚠️ 只读**顶层** `properties`（本仓 17 个 schema 全是平铺的）：嵌套对象只显示
   `object`，⛔ 不递归展开；`$ref` 也不解析（外部那份在装载期已被限制成内部 `#/`，
   见 `mcp_ext/loader.py` 的 `_normalize_tool`）。 */
function paramRowsOf(schema) {
  if (!schema || typeof schema !== 'object') return null
  const props = schema.properties
  if (!props || typeof props !== 'object') return []
  const req = new Set(Array.isArray(schema.required) ? schema.required : [])
  return Object.entries(props).map(([name, p]) => {
    const d = (p && typeof p === 'object') ? p : {}
    return {
      name,
      type: typeof d.type === 'string' ? d.type : '未声明',
      required: req.has(name),
      // `JSON.stringify`：字符串带引号，且 `false` / `0` 不会被当成"没有默认值"
      def: d.default === undefined ? '' : JSON.stringify(d.default),
      desc: typeof d.description === 'string' ? d.description : '',
      /* 示例优先取数组第一个；没有 `examples` 再看单数 `example`。字符串原样显示
         （不加引号），其余类型走 `JSON.stringify`。⛔ 两者都没有就是空串 ⇒ 不渲染。 */
      ex: Array.isArray(d.examples) && d.examples.length
        ? (typeof d.examples[0] === 'string' ? d.examples[0] : JSON.stringify(d.examples[0]))
        : (d.example === undefined ? ''
          : (typeof d.example === 'string' ? d.example : JSON.stringify(d.example))),
      // 枚举值：带引号，看出它是字符串
      en: Array.isArray(d.enum) ? d.enum.map(v => JSON.stringify(v)).join(' · ') : '',
    }
  })
}
const params = computed(() => paramRowsOf(cur.value && cur.value.input_schema))

/* ── 介绍：**同一份文本的两种渲染**（与上面 `SE` 的 `label`/`short` 同一手法）─────────

   用户 2026-09-29：「介绍改简短一点，在右侧详情处可以详细点」。

   外部工具的说明是后端 `mcp_ext/loader.py::_describe` 拼出来的
   `【外部工具：<服务> / <远端工具>】「<包名>」<正文>`。那截头部**不是给人读的** ——
   它是给模型的排障线索（工具名从能力包那批起不再含远端名，头部是唯一能把"模型调的
   是哪个包"对上远端日志的东西）。列只有 2/3 宽，头部一占，正文一个词都看不见
   ⇒ **列里只留正文的第一句**，头部拆成右栏那行来源。

   🔴 剥头部是**解析我们自己的契约**（`loader.py::_describe` 是唯一实现，
   `tests/test_mcp_ext_skill_adapter.py` 的 `_HEAD` 钉着同一串字面量），⛔ 不是猜第三方
   的格式 ⇒ 格式真漂了会**静默**退化成"列里显示整串原文"（难看，但**不错**：没有半句
   是编出来的）。检查 ⑯ 横跨 py/js 钉住这一串，漂了就红。

   ⚠️ 与 `paramRowsOf` 同一条纪律：**原文一个字不改写** —— 这里只做**切分与截取**，
   ⛔ 不去 markdown 星号、⛔ 不翻译、⛔ 不补句号。
   🔴 被省掉的字**都还有路可看**：列里那格的 `:title` 挂着**整串**原文，右栏给的是
   **全文**正文 —— 这正是用户要的"详情处详细点"。 */
const INTRO_MAX = 60
/* 🆕 2026-11-27（客户侧可用性批）：内置工具的**人话名**。
   🔴 只用于**显示**（右栏标题 / 行的悬停提示），⛔ 不改 `name`、⛔ 不碰入参、
   ⛔ 不进任何请求体 —— 名字是模型和 MCP 那边认的那个 `sql_query`，一个字都不能动。
   ⚠️ **没收录的回落显示 id**（`cnOf` 里 `|| ''` 那条路）：外部工具不在表里（它们
   的名字由服务端拼，人话名只能靠 `description` 正文），新加的内置工具漏收录时
   也只会退化成今天的样子，⛔ 不会变空、不会报错。
   放在这里的代价是"加工具要记得加一行"—— 与 CockpitView 的 `CAUSE_LABEL` 同一种
   取舍：那份表也没人校验，但漏了只影响观感不影响结论。 */
const TOOL_CN = {
  sql_query: '查业务数据库',
  kb_search: '查知识库',
  kb_list: '列知识库目录',
  schema_describe: '看有哪些表',
  schema_preview: '看表的样例数据',
  schema_reindex: '重建表索引',
  describe_capabilities: '看已开通的能力',
  metrics_dictionary: '查指标口径',
  metric_query: '按指标取数',
  questions_library: '查历史问答',
  corpus_examples_list: '查参考问答样例',
  sources_list: '列采集源',
  crawl_quota: '查采集配额',
  crawl_run: '跑一次采集',
  crawl_run_snapshot: '看某次采集明细',
  extraction_configs_list: '列提取模板',
  extraction_run: '跑一次提取',
  notifications_list: '查通知记录',
  send_notification: '发通知',
  file_export: '导出成文件',
  report_generate: '生成报告',
  entity_graph: '跑研判图谱',
  load_skill: '加载技能说明',
  read_skill_file: '读技能文件',
  run_python: '跑 Python 代码',
  run_subagent: '派一个子智能体',
  run_subagents: '派多个子智能体',
  dataset_join: '关联两份数据',
  dataset_filter: '筛选数据',
  dataset_aggregate: '汇总数据',
}
function cnOf(name) { return TOOL_CN[name] || '' }
/* 🔴 `「包名」` 那半段**可以没有**（`skills[].name` 为空 ⇒ 后端只拼前半段，后端用例
   `_HEAD` 就是这个形状）⇒ 必须写成可选组，⛔ 别拆成两条正则去各match一次。 */
const EXT_HEAD = /^【外部工具：([^】]+)】(?:「([^」]*)」)?/
function introOf(text) {
  const s = typeof text === 'string' ? text : ''
  const m = s.match(EXT_HEAD)
  // 右栏那行来源：`服务 / 远端工具 ·「包名」`（没有包名时只有前半段）
  const prov = m ? (m[2] ? `${m[1]} ·「${m[2]}」` : m[1]) : ''
  const body = (m ? s.slice(m[0].length) : s).trim()
  const dot = body.indexOf('。')
  let short = dot >= 0 ? body.slice(0, dot + 1) : body
  /* ⚠️ **只按中文句号切句**：英文的 `. ` 不切 —— `1.5` / `arcade.dev` / `e.g.` 都会被
     误切，判别代价大于收益 ⇒ 英文（远端那份描述最常见的形状）靠下面这条长度上限兜底。 */
  if (short.length > INTRO_MAX) {
    const cut = short.slice(0, INTRO_MAX)
    const sp = cut.lastIndexOf(' ')
    // 有空格就退到词边界：⛔ 不把英文单词切一半（`consectetu…` 那种）
    short = (sp > INTRO_MAX - 15 ? cut.slice(0, sp) : cut) + '…'
  }
  return { prov, body, short }
}
/* 右栏那两份：与 `params` 同一口径 —— 只从 `cur.value` 取（**当前选中那行**），
   ⛔ 不去别处取副本（那会出现"列表说 A、详情说 B"）。 */
const curIntro = computed(() => introOf(cur.value && cur.value.description))

/* ── 清单（2026-09-29 回归只读）─────────────────────────────────────────────
   就一件事：把每一行要显示的**三样都算好**（`kind` / `eff` / `intro`），模板只渲染。
   🔴 保留这个 `computed`、⛔ 不内联进模板：模板里 `t.kind.cls` / `t.eff.short`
   各用两处（列表行 + 右栏详情），就地展开会变成**同一份判据写四遍**。
   🆕 `intro` 也在这里算：它是**字符串变换**（剥头部 + 取首句），每帧对选中的那一行
   再算一遍是白算，而且会让"列里那句短"这件事长在模板里 —— 模板该只负责渲染。

   🗑️ 这个 computed 曾经是本屏最复杂的一段（服务抬头行 + 已装配/未装配两种行 +
   `asRow` 的旗标前缀 + 去重），随本批一起删掉：
   · 用户拍板「全平铺，抬头删掉」⇒ 外部行与内置行**完全同形**；
   · 用户拍板「未装配的能力包不留」⇒ 只剩 `app.tools.map(...)` 一条路。
   ⇒ 清单的数据源**只有** `app.tools` 一个（模型视角的清单，这屏的名字就是这么来的）。 */
const rows = computed(() => app.tools.map(t => {
  /* 🔴 `nameOf` **只算一次**：名字那两截（前缀 / 余下）与显示名都从这里派生 ——
     分头各调一次的话，两处迟早按不同口径切，而界面上看不出来。 */
  const nm = nameOf(t)
  return {
    ...t, key: t.name, kind: kindOf(t), eff: effect(t), intro: introOf(t.description),
    nm,
    /* 列表格子里那一行字：有中文名就用中文名（`TOOL_CN`），没有就回落余下那截 id。 */
    dn: cnOf(t.name) || nm.rest,
  }
}))

/* ── 筛选 + 汇总（用户 2026-09-29：「列表需要添加筛选栏，以及汇总数展示」）──────────

   这一屏的行数会随平台配置长（内置 17 行 + 外部**每个能力包一行**）⇒ 找某个工具
   原先只能拿眼睛扫。三个维度：**名称搜索 / 类型 / 读写**。

   🔴 把"筛什么"写成一个**纯函数**（`matchRow`），⛔ 不在 `computed` 里就地展开：
   就地展开的话它就只能被"读源码"证明，而"**未声明那一桶真的选得出来**"这件事
   只有跑起来才证得了（检查 ⑲ 会把 `matchRow` 抠出来`new Function` 跑一遍 ——
   与 `introOf` 同一手法、同一条纪律）。

   🔴 读写那一轴是**四档**（全部 / 只读 / 可写 / 未声明），⛔ 不是"只读 / 会写"两档：
   `SE.unknown`＝「**对方什么都没说**」的只读性，它与 `ro`（对方明确标了只读）在界面
   上必须分得开。压成两档 = 把那批"不知道"静默伪装成"确定只读" —— 那正是本屏
   `SE` / `KIND` / `.chip.unk` 整套设计要防的错（红/绿的语义见 agent.css 里那段注释：
   都染成红 = 把唯一值得看的信号稀释掉；反过来同样成立）。
   ⚠️ 判据取的是 `eff.cls`（`ro`/`rw`/`unk`），⛔ 不是 `label`/`short`：
   `SE.write.short` 与 `SE.builtin_write.short` 都是「可写」、cls 都是 `rw` ⇒
   用 cls 天然把这两支并成一个桶（正确）；用 label 会切出两个永不重叠的桶（错误）。 */
function matchRow(r, q, k, e) {
  if (k && r.kind.cls !== k) return false
  if (e && r.eff.cls !== e) return false
  /* ⚠️ 大小写不敏感 + **也搜介绍**：用户"记得的那句话"多半在 description 里，
     而那一格正是列表上唯一的散文（⛔ 只搜名字会让他搜不到自己刚看见过的东西）。 */
  const w = String(q || '').trim().toLowerCase()
  if (!w) return true
  /* 🆕 2026-11-27：也搜**列表上显示的那个词**（`r.dn`）—— 格子写「查知识库」而用户照着
     屏幕上那四个字敲，搜不到才是最费解的。`|| ''` 是给 `new Function` 那批只带
     `name` / `description` 的夹具留的路（否则会拼进字符串 "undefined"）。 */
  return `${r.name} ${r.dn || ''} ${r.description || ''}`.toLowerCase().includes(w)
}
/* 两张选项表都**从 `KIND` / `SE` 派生**，⛔ 不写第二份「内置 / 外部」「只读 / 可写 / 未声明」
   字面量：本屏已经各有一处定义，第三份就是"列里说的和筛选说的不是同一件事"的入口。
   ⚠️ 词的来源是 `KIND.*.label`（内置 / 外部），⛔ 不用「内部」（本屏明确否决过这个词）。 */
const KIND_OPTS = [
  { v: '', t: '全部' },
  { v: 'in', t: KIND.builtin.label },
  { v: 'ext', t: KIND.external.label },
]
const EFF_OPTS = [
  { v: '', t: '全部' },
  { v: 'ro', t: SE.read.short },
  { v: 'rw', t: SE.write.short },
  { v: 'unk', t: SE.unknown.short },
]
/* 筛选状态是**组件内**的：⛔ 不进 store、⛔ 不落 localStorage、⛔ 不带进 URL
   —— 本屏「只读呈现面」那条不变式里，"筛选"不是写（它不出这一屏、不落到任何地方）。 */
const q = ref('')
const fKind = ref('')
const fEff = ref('')
const shown = computed(() => rows.value.filter(r => matchRow(r, q.value, fKind.value, fEff.value)))
const fltOn = computed(() => !!(q.value.trim() || fKind.value || fEff.value))
function clearFlt() { q.value = ''; fKind.value = ''; fEff.value = '' }

/* 汇总小字：**全量**那一份（共 N 项 · 内置 X · 外部 Y）恒指整张清单，
   `筛出 M` 才随筛选变 —— 两个口径混成一个数的话，用户就再也分不清"是我筛掉了"
   还是"平台就这么多"（与门户那句 `共 N 条 · 人工 X · 自动 Y`、采集那句
   `全部 N · 筛出 M` 同一形状）。
   🔴 全部**本地现算**，⛔ 不调接口、⛔ 不读后端那个 `count`（它是目录条数，与
   "这一屏渲染了几行"是两回事；而且多一个读面就多一处能不同步的地方）。 */
const cap = computed(() => {
  const nAll = app.tools.length
  const nExt = rows.value.filter(r => r.kind.cls === KIND.external.cls).length
  return (fltOn.value ? `筛出 ${shown.value.length} / ` : '')
    + `共 ${nAll} 项 · 内置 ${nAll - nExt} · 外部 ${nExt}`
})

/* 🆕 头部两颗计数（2026-11-09 可用能力页观感批）：**整张清单**的口径，与筛选无关。
   🔴 `countsOn` 必须有：读取中 / 读失败时 `app.tools` 是空数组，直接显示「共 0 项」
   就是上面三条 banner 一直在防的那个假结论（"没读到" ≠ "一个都没有"）。
   ⚠️ `nWrite` 复用 `writes()`（与红边、右栏两句披露同一口径），⛔ 不在模板里就地判。 */
const countsOn = computed(() => app.toolsLoaded && !app.toolsFailed)
const nWrite = computed(() => rows.value.filter(r => writes(r)).length)

/* 🔴 右栏跟着筛选走（用户拍板「自动切到结果第一项」）—— 本屏的**第二处写点**，
   理由见上面 `selName` 那一段（"谁改的"不同类）。⛔ 写名字、⛔ 不写下标。 */
watch(shown, list => {
  // 0 命中时清单是空的、没有"第一项"可切 ⇒ 交给右栏那句灰字，⛔ 别乱指一个
  if (!list.length) return
  if (!list.some(t => t.name === selName.value)) selName.value = list[0].name
})

/* ── 换页（2026-09-30 用户：「下方的列表，还是需要换页控件，每页展示条数需动态调整」）────
   🔴 每页条数**量出来**，⛔ 不按断点写死、⛔ 不写第二份 CSS 常数：写死就是第二份事实源
   （改了 `.tv-row` 的 padding，一页就悄悄多出/少掉一行而没人发现）。算法抄采集
   「站点卡自适应分页」（`frontend-crawl/src/utils/useGridPageSize.js`，那边有单测 +
   78 条断言）：**实测行区高 ÷ 实测行高**。与之唯一的差别是那边还要按屏幕反推行高去
   **填满**，这里行高由内容定（名字/介绍都是单行截断 ⇒ 行是等高的），只算"一页放几行"。
   用户拍板：自适应铺满（⛔ 不是 10/20/50 手选档）。 */
const ROW_H_FALLBACK = 40        // 量不到行时的兜底（`.tv-row`：行盒 22.75 + 上下 padding 16 + 下边框 1）
const PAGE_SIZE_FALLBACK = 10    // 首帧、以及堆叠档（见 `measurePageSize`）的兜底
const bodyEl = ref(null)
const page = ref(1)
const pageSize = ref(PAGE_SIZE_FALLBACK)
const totalPages = computed(() => Math.max(1, Math.ceil(shown.value.length / pageSize.value)))
/* `paged` = 「筛过的」再切一页；`shown` **仍然是**"筛过的那一份"（⑲ 钉着汇总数与
   两个空态都读它 —— ⛔ 别让这一层把 `shown` 的含义改掉）。 */
const paged = computed(() => shown.value.slice((page.value - 1) * pageSize.value,
  page.value * pageSize.value))
function gotoPage(n) { page.value = Math.min(Math.max(1, n), totalPages.value) }
/* 🆕 2026-09-30：「跳至 [n] 页」那个输入框（照抄爬虫 `TasksView.vue` 的同名件）。
   🔴 与爬虫那版**故意不同的一处**：那边 `goJump` 自己 `Math.max(1, Math.min(…))` 夹一次、
   紧接着 `gotoPage` 又夹一次 —— 两份边界规则，改了一处另一处还留着旧边界。这里只取整、
   把**夹取整件事全交给 `gotoPage`**（㉔ 那条"夹取只此一处"对按钮说的就是它，输入框没理由
   例外）。空串 / 非数 → `Number(...) || 1` 落回第 1 页；清空 `jumpPage` 是为了让输入框
   回到 `:placeholder` 显示的当前页，⛔ 不是"记住上次跳过的数"。
   ⚠️ 声明位置**必须在下面两条 `watch` 之前**：`watch(totalPages, …)` 的**第一个实参在注册
   那一刻就求值**，`jumpPage` 若挪到后面 = 撞 TDZ ⇒ **整屏白页**（2026-09-30 刚发生过，
   见 `toolsview_render_smoke_check.js` 开头那段）。 */
const jumpPage = ref(null)
function goJump() {
  const n = Math.round(Number(jumpPage.value) || 1)
  jumpPage.value = null
  if (n !== page.value) gotoPage(n)
}

function measurePageSize() {
  const body = bodyEl.value
  if (!body) return
  /* 🔴 只在行区**真的被限高**时按实测算。堆叠档（≤1080px）里 `.tools-main` 是
     `overflow-y:visible` ⇒ 卡高由内容决定 ⇒ 量出来的是"内容自己"，行数 → 页高 → 行数
     **自我指涉**（现象是"翻到第 2 页反而更多行"）。那一档按既有设计就是"整屏一个
     滚动条"（见 agent.css 那段），条数给固定档。

     🔴🔴 上面这段实测**成立的前提**是 `.tv-list{flex:1}`（卡**永远吃满** `.tools-main`
     余下的高度）。少了那个 `flex:1`，卡只在「行多到撑破容器」时才被 flex-shrink 压成
     铺满，这一页的行一少就退回**按内容定高** ⇒ `body.clientHeight` 量到的是「内容自己」
     ⇒ **同一个自指**：1 行 → 量出 1 行 → 永远 1 行（2026-09-30 用户报障「我咋只能看到
     一条呢？」就是它：**稳定不动点**、界面一点错都不报）。
     判据：只有 1 行时 `body.clientHeight` 也应该 ≈ 行区可用高（实测 1440×900 = 555，
     ⛔ 不是 37）。见 agent.css 里 `.tv-list` 那段。 */
  if (getComputedStyle(body).overflowY !== 'auto') { pageSize.value = PAGE_SIZE_FALLBACK; return }
  const row = body.querySelector('.tv-row')
  const h = (row && row.offsetHeight) || ROW_H_FALLBACK
  if (h > 0) pageSize.value = Math.max(1, Math.floor(body.clientHeight / h))
}
/* ⚠️ 量的是**卡**（`.tv-body` 的父元素），⛔ 不是行区自己：卡的高度由布局决定
   （视口变化 / 堆叠档切换都会动它），**与这一页有几行无关** ⇒ 观察它不会自我触发；
   观察行区则会在"换页栏出现/消失"时来回震荡。
   ⚠️ 必须挂在 `bodyEl` 的 watcher 上、⛔ 不是 `onMounted`：三态之下这张卡**根本还没渲染**
   （上面那条 `v-else`），mount 那一刻 `bodyEl` 是 `null`（清单要等 `loadTools` 回来才长出来）。
   `flush:'post'` 保证量的时候 DOM 已经打完补丁、尺寸是最终值。
   ⚠️ 这一段**不含** `onMounted` —— ⑱ 的判据取的是本文件**第一个** `onMounted`（清单那一次读），
   所以这里⛔ 别"顺手"把监听改成 onMounted 取 ref。 */
let ro = null
watch(bodyEl, el => {
  if (ro) { ro.disconnect(); ro = null }
  if (!el) return
  measurePageSize()
  if (typeof ResizeObserver !== 'undefined') {
    ro = new ResizeObserver(() => measurePageSize())
    ro.observe(el.parentElement)
  }
}, { immediate: true, flush: 'post' })

/* ── 换页的两条 watch ────────────────────────────────────────────────────────
   筛选一变就回到第 1 页。⚠️ 与右栏那条 `watch(shown)` 是**两件事**：那条管"选中谁"，
   这条管"看第几页" —— 同一个触发源、处置不同，⛔ 别合并（合并后任一条被改坏都会
   让另一条的变异锚点跟着漂）。
   🔴🔴 **位置有两条约束，别往上挪**：
   ① ⑲ 取的是本文件**第一个** `watch` 调用，判的是"右栏跟着筛选走"⇒ 挪到右栏那条
      `watch(shown)` **之前**，⑲ 就会拿它当判据（与 ⑱ 取第一个 `onMounted` 同一个坑）；
   ② **更要命的是**：`watch(totalPages, …)` 的**第一个实参在注册那一刻就求值**，
      挪到上面那几行 `const totalPages` **之前** = 撞 TDZ
      （`ReferenceError: Cannot access 'x' before initialization`，**整屏白页**）。
      ⚠️ 2026-09-30 **真踩过**：那一刻 build 全绿、194 条结构断言全绿、88 条变异全红
      —— 因为**没有一条在执行 `setup()`**。现在有 ㉕ 守着（它扫的就是这条规则）。 */
watch(shown, () => { page.value = 1 })
/* 条数变小（窗口变矮 / 侧栏展开把行区压扁）时把越界的页码夹回来 —— 少了它，用户在
   第 3 页把窗口拖高，就会停在一个**不存在的页码**上：行区空着，而换页栏还写着"第 3 / 2 页"。 */
watch(totalPages, n => { if (page.value > n) page.value = n })

/* ── 进这一屏就**重读**一次清单 ────────────────────────────────────────────────
   🔴 用户 2026-09-29 第二次报同一件事：「我看了外部工具**依旧**没有显示在可用能力的
   列表当中」。真因不是配置（`default` 空间里 `mcp__mcp_demo__lorem` 装得上，实测过），
   是**读的时机**：后端的发现缓存是**进程内存 + TTL**（`mcp_ext/loader.py::_CACHE`），
   冷缓存的第一次读返回「一个外部工具都没有」，而同一刻它才在后台排一次刷新
   （`_kick_refresh`，实测 ~4s 才落地 ⇒ **第二问**才有。那边头部写着这是**刻意的取舍**：
   不做出站预热，好让启动永不外呼）。
   而 store 那次读原先**只在开页面时发生一次** ⇒ 冷缓存的那一次结果会被一直摆在屏幕上，
   直到用户手动刷新整页。

   ⛔ 本屏**不许**自己去读平台配置来判因（那是第二个读面，检查 ⑨ 钉着）——
   这里做的只是"**再问一次**"，判断仍在同一个数据源上。

   🔄 2026-10-01（用户第三次报：「列表显示条数时不时变化…一刷新页面又正常了」）：
   原来这里**只给一次机会、6 秒**。那个 6 秒是按 **HTTP** 服务的实测（~4s）留的余量，
   而 **stdio** 服务不是这个量级 —— `loader.py` 自己注明「stdio 的发现会**真的起一次
   子进程**（每次调用现起现停）」，`npx` 冷缓存起进程十几秒很正常 ⇒ 6 秒那枪**还是读到空**，
   而且**不会再排第三枪** ⇒ 列表停在少几行的状态，干等多久都不会自己好，**只能刷新整页**。
   ⇒ 改成**退避阶梯**（下面 `REASK_DELAYS`）。
   ⛔ 仍然**不是轮询**：一共最多 3 枪、逐次拉开、且**任何一枪读到外部行就立刻停**。 */
const REASK_DELAYS = [6000, 15000, 30000]
let reask = null
let reaskIdx = 0
/* 🔴 卸载闩：定时器回调里有 `await`，而"离开这一屏"可能正好落在那次 `await` 中间 ——
   没有它的话，回调醒来会**再排一枪**，对着一个已经拆掉的组件发请求
   （`onUnmounted` 里那次 `clearTimeout` 拦不住已经在跑的回调）。 */
let alive = true
function reaskLater() {
  if (!alive || reaskIdx >= REASK_DELAYS.length) return
  reask = setTimeout(async () => {
    reask = null
    await app.loadTools()
    /* ⚠️ 判据是**读完这一枪之后**的清单（`hasExternal` 是 computed，读它即取当前值）：
       拿到了就**收工** —— 这一句就是"⛔ 不是轮询"的落点，⛔ 别为了"多试几次更保险"
       把它去掉：那会让这一屏在没有外部能力的空间上一直向服务端要。 */
    if (!hasExternal.value) reaskLater()
  }, REASK_DELAYS[reaskIdx++])
}
onMounted(async () => {
  await app.loadTools()
  /* ⚠️ 只在"进屏这一读一个外部行都没有"时起阶梯：有外部行时连定时器都不建；
     这个空间的清单真的没有外部能力（左栏关掉了 / 平台没配）时，白读三枪为止。 */
  if (!hasExternal.value) reaskLater()
})
// 离开这一屏 ⇒ 清掉那把定时器 + 落下卸载闩（否则它会对着一个已经拆掉的组件再发一次请求）。
onUnmounted(() => { alive = false; if (reask !== null) { clearTimeout(reask); reask = null } })

/* 🆕 2026-09-30：说明块的 Esc —— ⚠️ 上面**已经有一对** `onMounted` / `onUnmounted`（重读清单 +
   清定时器），这里**另起一对**，⛔ 别动上面那对、⛔ 也别为了"统一"把 `onUnmounted` 改成
   `onBeforeUnmount`（那是既有形状）。监听挂 `window`、清理挂 `onBeforeUnmount`
   —— 形状抄 `ExtSkillForm.vue` / `App.vue`；少了清理，切走这一屏之后 Esc 还在被一个已经
   卸掉的组件监听。⚠️ 这一段必须留在文件**末尾**（⑱ 的判据取的是**第一个** `onMounted`）。 */
onMounted(() => window.addEventListener('keydown', _hintEsc))
onBeforeUnmount(() => window.removeEventListener('keydown', _hintEsc))

</script>