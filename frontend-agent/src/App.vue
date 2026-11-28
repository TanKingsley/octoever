<template>
  <!-- 🔴 空态判据是「**一个可显示的屏都没有**」，**不是** `!moduleOn`。
       平台级配置屏（外部工具）不归模块开关管：某个空间关掉智能调度时，
       平台管理员仍必须改得动它 —— 否则那个空间一关，全平台的配置入口一起消失。
       （改写前就是 `v-if="!app.moduleOn"` 包住整壳，搬进来的屏会跟着一起没。）

       🔴 **服务端拦不住这个页面壳**：`/agent` 同时列在 middleware/tenant.py 的
       `_PUBLIC_EXACT` 与 main.py 的 `_PAGES` 里、**匿名可达**（壳公开、数据接口另有 JWT 门）。
       所以直接敲 URL 仍会进这个 SPA —— 空态只能在 SPA 内渲染，封壳只会把「空态」变成白屏 401。 -->
  <div v-if="!tabs.length" class="module-off">
    <div class="module-off-card">
      <h1>智能调度未开通</h1>
      <p>当前空间未开通「智能调度」模块。</p>
      <p class="module-off-hint">该模块由管理员在门户「系统配置 → 空间管理」中按空间开通，开通后刷新本页即可使用。</p>
      <a class="module-off-btn" href="/">← 返回工作台</a>
    </div>
  </div>

  <div v-else id="app">
    <aside class="sidebar" :class="{ collapsed: sidebarCollapsed }">
      <div class="sidebar-resize" @mousedown="startResize"></div>
      <div class="sidebar-brand">
        <a href="/" class="logo" title="返回工作台">←</a>
        <h1 v-show="!sidebarCollapsed">智能调度</h1>
      </div>
      <nav class="sidebar-nav">
        <template v-for="t in tabs" :key="t.key">
          <!-- 🆕 2026-11-26 分组小标题（用户：「作为客户侧…体验很差」）。
               11 项平铺一列，客户看不出「对话/任务」「研判六屏」「报告/文件」是三类东西。
               分组只是**标题**，不改任何 tab 的归属、顺序或准入 —— `tabs` 里给每组首项
               一个 `group` 字段即可（⛔ 别改成嵌套数组：主区 / 守卫 / 检查都按扁平列表找项）。
               收起态整块隐藏（`.sidebar.collapsed .nav-group`），此时只剩图标栏。 -->
          <div v-if="t.group" class="nav-group">{{ t.group }}</div>
          <!-- 屏与屏之间的分界线。现在只有**一条**（`tabs` 里按顺序给 `sep`）：
                 业务屏（对话 / 任务 / 可用能力）│ 平台配置（外部工具）。
               平台配置**不是**本模块的业务功能 —— 这个区分在界面上要看得见
               （docs/archive/mcp-skill-design.md §5.1），否则它会被当成给用户的功能。
               ⚠️ 2026-09-24 两屏合一后「内部调试」那一组没了：原来它在
               业务屏与平台配置**之间**，分的是三类东西；现在「对话」本身就是
               那张编排面，再给它单列一组就等于把业务屏劈成两半。 -->
          <div v-if="t.sep" class="nav-sep"></div>
          <!-- 🔴 「文件」那一项上的**未读角标**（🆕 2026-10-07）。
               用户原话：「既然导出了文件，是不是左边栏的文件 tab 页要有个标识，
               这样用户清楚知道出现在了哪里」—— 模型导出之后文件落在**这一屏**里，
               而用户正看着对话屏，此前没有任何信号。

               ⚠️ 判据 `t.key === 'files'` 与 `app.filesUnread` **两件都要**：
               前者把角标钉在这一项上（⛔ 别写成"第几个 tab"—— 顺序会变），
               后者是那个数（0 时整块不渲染，⛔ 不显示「0」）。

               🔴 `:title` **要跟着换**：折叠时这一项只剩图标（`font-size:0`），
               角标是唯一的信号 —— 不换 title 的话，折叠态下把鼠标放上去
               得到的是「文件」，而看不到"有几份新的"。

               🔴🆕 角标现在挂在**图标自己**的右上角（用户：「能不能用红色啊，
               然后在对应 svg 的右上角，目前是在 svg 正上方了」）⇒ 图标与角标
               一起套进 `.nav-icon-wrap`（那一层是 `position:relative`，角标靠它定位）。
               ⛔ 别把角标提回 `.nav-item` 的子元素：`.nav-item` 本身也是定位元素，
               提回去就是**静默飞回旧位置**（在图标正上方 `right:8px`），而 build
               与所有结构断言**全绿**（`Ⓐ4` + `Ⓩ7` + 变异 `A4` 钉的就是这一条）。 -->
          <div class="nav-item" :class="{ active: app.activeTab === t.key }"
               @click="switchTab(t.key, t.label)"
               :title="t.key === 'files' && app.filesUnread
                 ? `${t.label} · ${app.filesUnread} 份还没看过`
                 : t.label"
               style="justify-content:flex-start;">
            <span class="nav-icon-wrap">
              <span v-html="t.icon" class="nav-icon"></span>
              <span v-if="t.key === 'files' && app.filesUnread" class="nav-badge">{{ app.filesUnread }}</span>
            </span>
            <!-- 🆕 2026-11-08 手机端：底部标签栏**必须显示 label**。
                 ⛔ 不能只判 `!sidebarCollapsed` —— 窄窗初始化就会收起侧栏（见 `onMounted`），
                 而那正是 `v-show` 把 label 藏掉的时候 ⇒ 底部栏只剩图标，认不出「外部工具」。 -->
            <span v-show="!sidebarCollapsed || isPhone">{{ t.label }}</span>
          </div>
        </template>
      </nav>
      <!-- 侧栏底部的收起 / 展开。2026-11-26（用户：「左下角那个展开折叠的 icon 能不能换个
           更为精致点的，现在有点突兀」）—— 原来是一枚 24px 的**方框**图标，压在一条
           通栏顶边线上，两个同样的 1px 横线叠在一起，看着像一条分节符，不像按钮。
           现在：字形换成「短竖栏 + 单个折入箭头」（比方框轻一档，与导航图标同为 18px），
           视觉上只剩一枚小幽灵钮（样式在 `agent.css` 的 `.sidebar-fold-btn` 那一段）。
           🔴 通栏仍可点（点击区大、好点），⛔ 别把点击区缩到那 28px 里。 -->
      <div class="sidebar-fold-btn" role="button" tabindex="0"
           @click="toggleSidebar"
           @keydown.enter.prevent="toggleSidebar" @keydown.space.prevent="toggleSidebar"
           :title="sidebarCollapsed ? '展开侧栏' : '折叠侧栏'"
           :aria-label="sidebarCollapsed ? '展开侧栏' : '折叠侧栏'">
        <svg class="sidebar-fold-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
          <path d="M5 6v12"/>
          <polyline points="15 8.5,11.5 12,15 15.5"/>
        </svg>
      </div>
    </aside>

    <div v-if="app.busy > 0" style="position:fixed;top:0;left:0;right:0;z-index:150;height:2px;background:var(--c-accent);opacity:.8;"></div>

    <main class="main">
      <!-- ⚠️ 每一屏都用 v-if（不是 v-if/v-else），新增一屏不必回头改结构。
           但 `tabs` 与这里必须**逐一同步** —— 漏一个的症状是「点了没反应」，不是报错。 -->
      <TasksView v-if="app.activeTab === 'tasks'" />
      <ToolsView v-if="app.activeTab === 'tools'" />
      <InvestigationOverview v-if="app.activeTab === 'investigation'" />
      <InvestigationCockpit v-if="app.activeTab === 'cockpit'" />
      <GraphView v-if="app.activeTab === 'graph'" />
      <InvestigationClusters v-if="app.activeTab === 'clusters'" />
      <InvestigationFinance v-if="app.activeTab === 'finance'" />
      <InvestigationPlans v-if="app.activeTab === 'plans'" />
      <FilesView v-if="app.activeTab === 'files'" />
      <ReportsView v-if="app.activeTab === 'reports'" />
      <ExtView v-if="app.activeTab === 'ext'" />
      <SkillUploadView v-if="app.activeTab === 'upload'" />
      <AgentStatsView v-if="app.activeTab === 'stats'" />
      <EvalView v-if="app.activeTab === 'eval'" />

      <!-- 「对话」屏 = Header + 三栏（Agent 配置 │ 对话调试 │ Trace 观测）。
           见 `docs/archive/agent-workbench-design.md` §3（三栏骨架）、§5（Header）。

           🔴 **它曾经是两屏**（2026-09-24 用户拍板合并）：老的「对话」= 光板 `ChatView`，
           老的「调试工作台」= 这一坨。两者挂的是**同一个 `ChatView`**、指向
           **同一条会话**（`conversationId` 在 store 里，不分屏）⇒ 切 tab 只是
           卸载重挂 + `loadConversation()` 把同一串消息**再拉一遍**，
           功能重合约九成。用户原话：「正常的对话 tab 就应该长成调试工作台这样」。

           ⇒ **合并后这一屏的形状按权限降解**（两个开关都问过用户，别自行放大）：
             · 门 = **`moduleOn`**，不再是 `moduleOn && canConfigureExternal`。
               这条是**硬要求**：`canConfigureExternal` 是超管专属，不收宽的话
               除超管外**所有人就没有对话屏了**（只剩「任务」「可用能力」两个 tab）。
             · 左栏 Agent 配置 + Header 的应用名/草稿/两态灯 = **`admin`+**（设计稿 B8）。
               普通用户这一栏**整个不渲染**，对话占满宽度 —— ⛔ 不做「渲染出来但禁用」：
               那正是本文件下面骂过的「教用户去点一个必然失败的东西」。
             · 右侧「观测」开关 = **所有能进这一屏的人**（用户拍板）。
               判据：`TracePanel` 读的是**你自己这条会话**的轨迹（`messages` 就是
               中栏那一份，`conversation_store.turns()` 的 JOIN 钉死了 `username`），
               不构成越权；它也正是"这一屏凭什么和普通聊天不一样"的那点内容。

           三处从旧 `.dbg-wrap` 继承下来的结构，别改回去：
             · 左栏**不装 `ExtView`**。能力包曾因"没有别的落点"被塞在这里；现在它在
               「外部工具」屏有独立入口（`app.activeTab==='ext'`），而这一栏的语义已是
               「Agent 配置」⇒ 继续复用就是**两份真值**。
               🔴 它的正式归属是**「外部工具」屏**（2026-09-29 用户拍板搬回；A2 那批
               一度放在「可用能力」屏，那一屏现在只读）。
             · 右栏（Trace）由 **它自己左边缘那颗开关**控制（🆕 2026-10-05 从 Header
               搬过去，用户拍板：对齐主页面 `.rightbar-toggle` 那个形状）。默认值与
               「记住上次的开合」仍在本文件（`readTraceOpen` / `TRACE_OPEN_KEY`），
               ChatView 只发 `toggle-trace` 事件回来。它仍是 `ChatView` 内部的一列
               （`show-trace` prop）—— 因为它与中栏**共用同一份 messages 状态**，
               拎出来就得把那份状态提到 store。
             · 左栏可收起（收成 34px 竖条），两栏都能拖（`.col-handle`）。 -->
      <div v-if="app.activeTab === 'chat'" class="wb-wrap">
        <!-- 🆕 2026-10-05（第二改）：整条 Header 的存在条件 = **那盏两态灯该不该出现**。
           它现在**只有这一个成员**了 —— 见下面「默认应用 / 草稿没了」那一整段。
           为什么必须绑着灯：`.wb-head` 带着 `border-bottom`，一个没有内容的 Header 就是
           屏幕上**一条空横线**（比不留更糟）；而灯的 `idle` 态按设计**整个不渲染**
           ⇒ "Header 在不在"与"灯亮不亮"本来就是**同一件事**，写成两个条件就是两处真值。
           ⛔ 别再给它加回"常驻"的成员（加一个常量成员就会把那条空横线带回来）。 -->
      <div v-if="canConfigAgent && app.cfgSave !== 'idle'" class="wb-head">
          <!-- 🗑️ 2026-10-05 删掉了 `默认应用` + `草稿` 徽章。
               用户原话：「因为我们现在对话没有所谓的保存发布的概念，所以左上方的默认应用、
               草稿这个概念是不是可以删掉呢」—— 判断是**对**的，而且比"用不上"更硬：
               两个都是**给一个还没建的层预留的占位**，而占位上的字**当时就不成立**：
                 · `默认应用` —— B1 定的是「**不建** Agent 应用实体」⇒ 它指的是**本空间那一份
                   配置**，不是一个应用。而左栏**自己就有准确的题头**：`AgentConfigPanel`
                   的 `Agent 配置` + `本空间`（`wb-cfg-head`）。⇒ 这条 Header 说的是
                   **同一件事、却用了一个会让人以为"还有其它应用"的词**。
                 · `草稿` —— **硬编码字面量**（没有任何绑定）。而设计稿「应用下拉」那一行
                   本来就写着「版本标签恒「草稿」**或直接不显**」，B5/B9 又把"保存态"整个
                   交给了两态灯 ⇒ 它断言的是一个**不存在**的状态（没有发布，哪来草稿）。
               🔴 **不是"以后都不许有"**：B1 推迟的是**应用实体**，等它落地时这里要回来 ——
                  但那时它该是**绑着真状态的下拉 + 真版本号**，⛔ 不是这两个字面量。
                  ⇒ 这里**刻意不加"⛔ 别加回来"的负断言**：那种断言会跟一个**已排期的未来**
                  打架（对比：「去工作台勾选」那颗按钮是同一天撤的，但那是**真撤销**，
                  所以那边判据反转成了负断言）。⚠️ 这也是本屏**唯一**一处把"删掉的东西"
                  记在**注释**里而不是判据里的地方 —— 因为这里真正怕的是**误删那盏灯**，
                  而那盏灯的存在性**现在没有任何判据守着**（已登记未验清单 205）。
               ⛔ 也别为了"填满这条 Header"把灯搬走、或再塞点什么：`自动保存失败` 是**唯一的
                  失败反馈**，它必须留在看得见的地方（设计稿 B9）。
               ⛔ 「观测」开关 2026-10-05 已搬进 ChatView（右栏左边缘那颗 `.trace-toggle`），
                  不在这里 —— 别再往这条 Header 里加常驻成员。 -->
          <!-- B9 两态灯：只在**正在保存 / 保存失败**时出现，**不表示"脏"**。
               删除手动保存后，"有未持久化修改"这个状态几乎不存在（防抖 800ms 就落了），
               所以红点表示脏只会闪 800ms。⇒ 它现在报的是**保存这件事本身的进行态**。
               `idle` 时**整个不渲染** —— 常驻一个灰灯只会让人去猜它为什么灰。
               ⚠️ 这颗上**没有 `v-if`**：门的判断整个搬到了外层 `.wb-head`（两边是同一个
               条件），留两份就是"两处真值"。 -->
          <span class="wb-lamp" :class="app.cfgSave">
            <span class="wb-lamp-dot"></span>{{ app.cfgSave === 'saving' ? '正在保存…' : '自动保存失败' }}
          </span>
        </div>

        <div class="wb-cols">
          <AgentConfigPanel v-if="canConfigAgent && cfgOpen" :style="{ width: cfgW + 'px' }" @collapse="cfgOpen = false" />
          <!-- 收起态是**另一个元素**（不是同一元素的窄态）：只留一个 chevron，
               拖拽把手也一起消失 —— 对着 34px 的竖条调宽度没有意义。
               用 `v-if` 而不是「宽度 0」：后者会让整张配置面板**先生成再被裁掉**。 -->
          <div v-else-if="canConfigAgent" class="wb-cfg-rail" title="展开 Agent 配置" @click="cfgOpen = true">
            <span v-html="Icons.chevronRight" class="wb-cfg-rail-ico"></span>
          </div>
          <div v-if="canConfigAgent && cfgOpen" class="col-handle" @mousedown="startCfgResize"></div>
          <!-- ⚠️ 事件名是 `trace-obs`、**不是** `toggle-*`：ChatView 的脚本里不许出现
               那个词（`chatview_fold_check.js` 的守卫，理由见那边的注释）。 -->
          <ChatView :show-trace="traceOpen" @trace-obs="traceOpen = !traceOpen" />
        </div>
      </div>
    </main>

    <!-- 🔴 白字压在 `--c-success`/`--c-danger` 实底上只有约 2.5:1（低于 AA），且这两枚
         token 深浅两套主题同值。改用仓库自己那对"浅底 + 深字"，与 `.ev-msg` / `.ext-msg`
         同一口径。⚠️ 注释⛔ 写进 `:style` 表达式里 —— `@vue/compiler-core` 解析不了表达式内的块注释。 -->
    <div class="toast-container" style="position:fixed;top:16px;right:16px;z-index:9999;display:flex;flex-direction:column;gap:6px;">
      <div v-for="(t, i) in app.toasts" :key="i"
           :style="{ padding:'10px 18px', borderRadius:'8px', fontSize:'13px',
                     boxShadow:'0 4px 12px rgba(0,0,0,.15)',
                     color: t.ty === 'error' ? 'var(--c-danger-text)' : 'var(--c-success-text)',
                     background: t.ty === 'error' ? 'var(--c-danger-light)' : 'var(--c-success-light)' }">
        {{ t.msg }}
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, provide, defineAsyncComponent } from 'vue'
import { useAppStore } from './stores/app.js'
import { Icons } from './components/icons.js'
/* 🔴 只有**对话**这一屏静态引入：它是默认落点，异步化等于把首屏白屏时间往后挪。
   其余八屏**一次只显示一屏**（下面每条 `v-if` 都钉着 `activeTab`）⇒ 全静态引入
   会让第一次打就开始下载并解析报告屏（`ReportsView` 5.3k 行）与外部工具屏，
   而这些字节多数会话一次都用不上。改成 `defineAsyncComponent` 后，Vite 会为每个
   `import()` 单独切块（并自动预加载它自己的依赖）。
   ⚠️ 换屏时会有一帧空白（等 chunk）——这是"点一下才下载"的必然代价；
   ⛔ 别为此给每屏加 `loadingComponent` 占位：本仓的空态纪律要求"说清为什么空"，
   而"正在下载代码"对用户是一句纯噪音。 */
import ChatView from './views/ChatView.vue'
const TasksView = defineAsyncComponent(() => import('./views/TasksView.vue'))
const ToolsView = defineAsyncComponent(() => import('./views/ToolsView.vue'))
const FilesView = defineAsyncComponent(() => import('./views/FilesView.vue'))
const ReportsView = defineAsyncComponent(() => import('./views/ReportsView.vue'))
const ExtView = defineAsyncComponent(() => import('./views/ExtView.vue'))
const SkillUploadView = defineAsyncComponent(() => import('./views/SkillUploadView.vue'))
const AgentStatsView = defineAsyncComponent(() => import('./views/AgentStatsView.vue'))
const EvalView = defineAsyncComponent(() => import('./views/EvalView.vue'))
const GraphView = defineAsyncComponent(() => import('./views/GraphView.vue'))
/* 🆕 研判产品壳（第一步）：独立目录 `views/investigation/`。
   🔴 这是**为将来单卖留的缝**，不是第五个模块：闸门仍是 `moduleOn`，
   端点仍归 agent（`/api/v1/investigation` 是独立前缀，见 routes_investigation.py）。
   ⛔ 这一屏不许 import `ChatView` 或对话 store 的私有逻辑 —— 判据是
   「删掉对话屏，这屏还能 build」（`entitygraph_struct_check.js` 有断言）。 */
const InvestigationOverview = defineAsyncComponent(() => import('./views/investigation/OverviewView.vue'))
const InvestigationCockpit = defineAsyncComponent(() => import('./views/investigation/CockpitView.vue'))
const InvestigationClusters = defineAsyncComponent(() => import('./views/investigation/ClustersView.vue'))
const InvestigationFinance = defineAsyncComponent(() => import('./views/investigation/FinanceView.vue'))
const InvestigationPlans = defineAsyncComponent(() => import('./views/investigation/PlansView.vue'))
import AgentConfigPanel from './components/AgentConfigPanel.vue'
import { useColumnResize } from './lib/useColumnResize.js'

const app = useAppStore()

/* 「Agent 配置」那道门 = 设计稿 B8（`admin`+，level ≥ 100）。
   🔴 **阈值写数字、不写角色名**：与后端 `PERMISSIONS` 的级别口径同源
   （`utils/permissions.py:9-15`：super_admin 200 / admin 100 / analyst 60 / …），
   这样将来插入一个介于 admin 与 analyst 之间的档位时不会静默错判。
   🔴 **它与 `canConfigureExternal`（超管专属）不是一个东西**，两者**不能互相顶替**：
   后者管的是「外部工具」那一整屏平台配置，比 B8 更窄。
   ⚠️ `level` 取不到时是 0 ⇒ 配置面不渲染（fail-closed，见 store 里 `role`/`level` 的注释）。 */
const canConfigAgent = computed(() => app.level >= 100)

/* 可显示的屏 —— 状态机不引 vue-router（没有真路由需求）。
   🔴 **两组的开关不是同一个**，这是本文件最容易写错的地方：
     · 对话 / 任务 / 可用能力 —— 归**模块开关**（`features.agent`，缺键=开，① 商业分层）
     · 外部工具       —— 归**平台配置权**（`can_configure_external_tools`，缺键=关）
   平台配置必须在该模块关掉时仍可达，所以它**不**在 `moduleOn` 里。
   ⚠️ 非超管**连骨架都不给**（而不是"渲染出来、点了 403" —— 后者教用户去点一个必然失败的东西）。

   🔴 **「对话」这一屏的门 2026-09-24 收窄过一次，改回去会出事**：
   它原来是两个 tab（光板「对话」+ 三栏「调试工作台」，后者门是
   `moduleOn && canConfigureExternal`）。合并成这一屏后门取 **`moduleOn`** ——
   这是**硬要求**不是放宽：`canConfigureExternal` 是**超管专属**，若沿用，
   除超管外**所有人就没有对话屏了**（只剩「任务」「可用能力」）。
   这也是 `docs/archive/mcp-client-design.md` D25 那个错误的**反向**形状：
   别把"决定界面显不显示的开关"留在比界面更先生效的闸门后面。

   ⚠️ 而 `ext` 那一屏**必须**留在 `moduleOn` 之外 —— **两者方向相反，别统一**：
     · 外部工具是**平台配置**，模块关掉时恰恰最需要它 ⇒ 不归模块开关管；
     · 对话读的是**这个模块的运行时数据**，模块关掉时根本没有数据可读 ⇒ 必须归它管。

   ⚠️ Trace 面板只能看**自己的线程**（`conversation_store.turns()` 的 JOIN 钉死了
   `username`）⇒ 超管**看不到别人的业务轨迹**。这是已知且刻意的：看别人的会话
   需要独立权限 + 一条新的读路径，属阶段 2 的评审项，本批不做。
   ★ 也正因为如此，「观测」开关才敢对所有能进这一屏的人开放（用户拍板）：
   它读的就是中栏那一份 `messages`，不构成越权。 */
const tabs = computed(() => {
  const out = []
  if (app.moduleOn) {
    // 「对话」现在**本身就是**那张三栏编排面（左配置 │ 中对话 │ 右轨迹），
    // 不再是"光板聊天"。旧名「调试工作台」已撤 —— 它意味着两个屏，而两屏已合一，
    // 且顶部那个「← 返回工作台」指的是**门户**，留着同名会让人以为是同一个地方。
    out.push({ key: 'chat',  label: '对话',     icon: Icons.robot, group: '问答' })
    /* 🆕 阶段 2：「任务」= 还没走完的那几次提问（暂停的、等你确认的）。
       🔴 它归**模块开关**（同「对话」）而不是平台配置权：读的是这个模块的运行时数据，
       模块关掉时根本没有数据可读 —— 与「外部工具」那一屏**方向相反**（见下面那段）。
       判据是「用户点过暂停/正在等确认」，所以它必须**看得见**：没有这一屏，
       一条 `waiting_human` 的任务在刷新之后就再也没有任何入口。 */
    out.push({ key: 'tasks', label: '任务',     icon: Icons.select })
    out.push({ key: 'tools', label: '可用能力', icon: Icons.tool })
    /* 🆕 研判图谱（实体关系检索 v0.3，P0-4）：模型逐步写 SQL、程序逐步过闸执行，
       左栏看执行过程，右栏看结果图谱。
       🔴 **独立一项，⛔ 不塞进「可用能力」或「对话」**：它读的是业务数据、跑的是
       真实 SQL（会花钱、受 ACL/RLS 约束），与"我能用哪些工具"不是同一件事；
       而塞进对话屏就等于把"可核实的执行轨迹"藏进一条聊天记录里。
       🔴 归属 = `moduleOn`（同「对话」「任务」「文件」「报告」）：模块关掉时没有
       业务数据可读，这一屏必须一起消失。⛔ 别挂 `canConfigureExternal`。
       ⚠️ 图标 `Icons.graph`（三角相连）与「外部工具」的 `Icons.nodes`（Y 形）不同形 ——
       两枚在侧栏里会同时出现。 */
    /* 🆕 研判总览（产品壳第一步）：先看本空间的运行概况，再进「研判图谱」。
       🔴 归属同「研判图谱」= `moduleOn`：读的是本空间的运行台账，模块关掉时没有数据。
       ⚠️ 它是**独立屏**而不是塞进图谱顶部的一条：总览回答"用得怎么样"，
       图谱回答"这一次查什么"，两个问题的数据来源与刷新节奏都不同。 */
    out.push({ key: 'investigation', label: '研判总览', icon: Icons.database, group: '研判' })
    /* 🆕 研判驾驶舱（批 2）：窗口内的趋势 / 失败归因 / 耗时分位 / 领域包分布。
       🔴 与总览的分工：总览回答「现在怎么样」（最近一次与生效包），驾驶舱回答
       「一段时间里怎么变的」（趋势与分布）。数据同源（运行台账），⛔ 不新增采集。
       ⚠️ 图标 `Icons.statistics`（柱形）：侧栏「统计」已占 `activity`（波形），
       同一颗字形在两个入口会串意思；柱形与总览的 `database` 也不同形。 */
    out.push({ key: 'cockpit', label: '研判驾驶舱', icon: Icons.statistics })
    out.push({ key: 'graph', label: '研判图谱', icon: Icons.graph })
    /* 🆕 串并案（批 1）：把 E6 算出的跨案共享簇做成可处置的对象（确认并案 / 排除）。
       🔴 数据只在**本会话**：结果图不落库 ⇒ 进 tab 没跑过就是空态；
       处置（决策）落库，簇 id 跨次运行稳定 ⇒ 下次同一个簇自动带出上次的判断。
       ⚠️ 图标 `Icons.link`（相扣的环）与图谱的三角、外部工具的 Y 形都不同形。 */
    out.push({ key: 'clusters', label: '串并案', icon: Icons.link })
    /* 🆕 资金链（批 3）：把本次研判里带金额的资金类边做成「流向 / 过账 / 链条」三块。
       🔴 数据只在**本会话**（结果图不落库，与串并案同命运）：没跑过就是空态。
       🔴 金额是「一对来源→去向」的**累计**（attrs 合并方式 `sum`），⛔ 说成单笔。
       ⚠️ 图标 `Icons.sync`（两段回环箭头 = 流转）：与 link（相扣环）、
       activity（波形）、statistics（柱）都不同形。 */
    out.push({ key: 'finance', label: '资金链', icon: Icons.sync })
    /* 🆕 自动研判（A9）：按 cron 在后台定时跑研判，结果进运行台账 / 驾驶舱。
       🔴 与「资金链」「串并案」的区别：那两屏读的是**本会话**的结果图（不落库），
       这一屏读的是**落库的计划**（`Tenant.config`），关掉页面照样跑。
       🔴 归属 = `moduleOn`（同研判其余屏）：计划跑的就是 agent 运行时与业务数据，
       模块关掉时既没有数据可读、调度器也自己停（`entity_graph/scheduler.py::module_ok`）。
       ⚠️ 图标 `Icons.calendar`（带日期的方框）：侧栏其余项没有日历形；
       history（时钟）已被「历史版本」用掉，别拿来表示"定时"。 */
    out.push({ key: 'plans', label: '自动研判', icon: Icons.calendar })
    /* 🆕 报告（B1d）：定期报告的配置面 —— 选模板 / 绑指标 / 填周期 / 看运行记录。
       🔴 归属判据同「对话」「任务」「文件」，⛔ **不是**「外部工具」那一类：这一屏读的是
       **这个空间的运行时数据**（本空间的模板清单、本空间的计划与运行记录），
       模块关掉时根本没有数据可读。也⛔ 别挂 `canConfigureExternal`（那是平台配置的档）。
       ⚠️ 端点前缀是独立的 `/api/v1/reports`（资源族），但**闸门是 agent 模块**
       （`api/routes_reports.py` 抬头）—— 前缀与归属不是一回事，别被前缀骗了。
       🔴 图标用 `Icons.report`（闭合外框 + 页眉带 + 三条正文线）：主仓自己就叫 `report`，
       语义就是"报告"。🆕 2026-10-30 用户提出换掉原来的 `Icons.doc`（页面 + 右上折角）——
       那一枚在「文件」屏里还是按后缀兜底的文档字形，"报告"在侧栏上没有自己的形状。
       ⚠️ `doc` **没删**：`FilesView` 兜底 / 几处「导出」按钮还挂着它。
       它排在「文件」那一枚 `folder`（左上带页签的文件夹）**之前** —— 闭合框 + 横线
       与"带页签的夹子"不是同形；`list`（三横线 + 三圆点、无外框）也不是同形。
       ⚠️ 这一行刻意放在「文件」那一行**之前**：`filesview_struct_check.js` 的变异
       `A1`（把「文件」那一项挪到超管门里）锚定的是「files 那一行紧跟着 `}`、
       下一句就是超管门那个 `if`」。挤进两者之间，那条变异会**找不到锚点**，
       而装置报的是"没红"（= 假绿），不是"检查坏了"。
       ⛔ 这段注释里**别写出那个门表达式本身**（`app.` + 键名）：同文件那条 Ⓐ0
       是按 `indexOf` 取**第一次出现的位置**判先后 —— 注释里出现一次，它量到的就是
       注释而非代码，于是"文件项在模块门里"这条会因为**注释的位置**变红。
       （我刚踩过一次：`项@2077 / 超管门@1240` ⇒ Ⓐ0 红，而代码完全是对的。） */
    out.push({ key: 'reports', label: '报告', icon: Icons.report, group: '产出' })
    /* 🆕 2026-10-06：会话附件 + 导出产物的**下载面**（设计稿 §10 的文件板块）。
       🔴 **归属判据同「对话」「任务」，⛔ 不是「外部工具」那一类**：这一屏读的是
       **这个模块的运行时数据**（我的附件行），模块关掉时根本没有数据可读。
       ⛔ 别挂 `canConfigureExternal` —— 附件是**业务数据**（用户自己传的文件、
       模型导出的产物），不是平台级配置；挂错了的表现是"普通用户在自己的空间里
       传了文件却看不到它"。
       ⚠️ **它不是「对话」的子页**：作用域**刻意不同**（§4 D3 的两个量）——
       对话屏附件条是**这次对话**的（检索作用域、上传先后），这一屏是
       **我全部会话**的（可见性作用域、最新在前）。并成一个的话，
       "别处传过的文件在哪"这个问题就没有答案了。
       🔴 图标用 `Icons.folder` —— 主仓已有、**本模块此前从未用过**（`grep -rn Icons.folder src/`
       在加这一行之前命中 0）。形状是**左上带页签的文件夹**，与侧栏其余八枚
       （机器头 / 翻口托盘 / 扳手 / 文档页 / 节点图 / 立方体 / 折线 / 清单）不相似：
       最接近的 `select` 是**圆角托盘 + 一道穿过上缘的对勾**，没有页签那一角。 */
    out.push({ key: 'files', label: '文件', icon: Icons.folder })
  }
  if (app.canConfigureExternal) {
    out.push({ key: 'ext', label: '外部工具', icon: Icons.nodes, sep: out.length > 0, group: '平台' })
    /* 🆕 2026-10-02（用户拍板）：「上传技能」从**门户的用户中心**搬到这里，
       位置是「外部工具」**正下方**。原话：「这个上传技能的放在智能调度页面，放在外部工具下方」。
       🔴 是**搬不是抄** —— 门户 `user.html` 那条 `agent-skills` tab（连同它的
       模板 / 数据 / 三个方法）同批删掉了。留两份的代价是两条真值：
       上限口径、删除语义、"装上来只是平台有了这条"那句话，任何一处改了另一处会静默说谎。
       （同一条纪律的先例：能力包管理面从「可用能力」搬回「外部工具」屏。）
       🔴 **门取 `canConfigureExternal`（超管）而不是 `moduleOn`**：它与「外部工具」是
       同一类东西 —— **平台级配置**，装上的技能对全部空间可见；模块关掉时恰恰最需要它。
       后端 `admin/agent_skill_routes._require_super_admin` 是同一道门（连读面也收在里面：
       回的是上传者写进系统提示词的原文）。⚠️ 方向与「对话」「任务」**相反**，⛔ 别统一。
       🔴 **`key` 叫 `upload` 而不是 `skills`**：`skills` 在本模块已是**空间级启用表**
       （`app.agentCfg.skills`，左栏第七组）的意思。两个"技能"共用一个词，grep 会失去判别力。 */
    /* 🆕 2026-10-05（用户）：「上传技能」⇒ **「技能管理」**。原话：「上传技能改为技能管理
       会不会更好」。⇒ 改对了：这一屏干的是**装 + 列 + 删 + 导出**四件事，上传只是其中一件，
       而侧栏那一项是这一屏**唯一**的入口（没有 vue-router）——名字写成动作，
       用户就不会想到"已经装上的东西能在这里看"。
       🔴 图标同批从 `Icons.upload`（托盘 + 上箭头）换成 `Icons.cube`（立方体 = 包）。
       原来那枚**与 `restore` 几乎同形**（只差托盘弧的扫掠方向），旧注释里是靠
       "同形但同义"勉强放行的；现在这一屏的主语是**一包一包的技能**而不是上传动作，
       撞形的理由没了 ⇒ 顺手换成主仓已有、本模块**从未用过**的 `cube`。
       ⛔ `key` 仍是 `upload`：它只是 `activeTab` 的一个字符串，改名会牵动 `App.vue`
       的两处 `activeTab === 'upload'` 判据与结构检查的锚点，收益为零。 */
    out.push({ key: 'upload', label: '技能管理', icon: Icons.cube })
    /* 🆕 平台化路线图批 4：「统计」= 全平台执行统计（`GET /admin/agent/stats`）。
       🔴 它挂 `canConfigureExternal`（= 超管）**不是**新造一道门：那个端点自己就是
       `_require_super_admin`，且它算的是**跨所有空间**的数字。挂上模块开关更错 ——
       它读的是全平台数据，不是"这个空间的运行时数据"（与「任务」那一屏方向相反）。
       ⚠️ **不叫「驾驶舱」**：那个名字已被门户 `/admin` 的爬虫总览占用
       （`manual.md`；`TasksView.vue` 里那句"复盘要去门户的驾驶舱"指的就是它），
       而 `TracePanel.vue` 抬头写明**业务版驾驶舱**是阶段 3 的另一件事。
       同名的三类东西混在一起，grep 会失去判别力。 */
    out.push({ key: 'stats', label: '统计', icon: Icons.activity })
    /* 🆕 批 12：效果评估（`/admin/agent/eval/*`）。
       🔴 **挂 `canConfigureExternal`（超管）的理由与「统计」同**：那一组端点自己就是
       `_require_super_admin`。⛔ 别挂模块开关 —— 它虽然不是全平台口径，但它是**评测
       平台自身能力**的配置面，模块关掉时恰恰最需要它（同「上传技能」那一屏）。
       ⚠️ **与「统计」的口径方向相反，所以是两个 tab 而不是一个 tab 的两个子页**：
       「统计」= 全平台（端点刻意不传租户），本屏 = **跑在你自己的空间里**（回放会真的
       烧配额、按调用者身份读业务数据）。并成一个 tab 的话，"当前是哪一种口径"会随着
       一次点击静默翻转，而两屏顶部那两条横幅说的正好是相反的话。
       ⚠️ **不叫「效果评估」以外的名字**：「评估」在本仓没有别的占用，而「驾驶舱」
       （门户爬虫总览）、「TracePanel 业务版驾驶舱」（阶段 3）都已被占用 —— 见「统计」
       那条注释，同一条纪律。
       ⚠️ 图标用 `Icons.list`（清单）—— 这一屏的主体就是那份**问题清单**，
       与 `list` 在本仓既有的那三处（列表/清单）**同义**。⛔ 别顺手改成 `check`
       （那在本仓已经是"完成/确认"的意思，一键两义）或 `activity`（那是「统计」）。 */
    out.push({ key: 'eval', label: '效果评估', icon: Icons.list })
  }
  return out
})

/* 🔴 `activeTab` 的初值不能写死 `'chat'`：超管进**未开通**的空间时根本没有 chat，
   主区会是一片空白 —— **不报错，只是什么都没有**。跟着可用的屏走。 */
watch(tabs, (list) => {
  if (!list.some(t => t.key === app.activeTab)) {
    app.activeTab = list.length ? list[0].key : 'chat'
  }
}, { immediate: true })

/* 🆕 2026-10-24（O-1）：「改了字段不保存就切走，静默丢失」的**离开守卫**。
   🔴 **本 SPA 没有 vue-router**（上面 `tabs` 的抬头就写着），所以没有 `beforeRouteLeave`
   可挂：换屏的**唯一入口**就是下面侧栏那一行（`App.vue` 之外只有 `ToolsView` 的一条
   "前往左侧外部工具"，那是**进**这一屏）。⇒ 守卫挂在**那个入口**上，⛔ 别去找不存在的
   router，也别为此引入 vue-router —— 屏与准入的真值全在 `tabs` 里（同上面那句抬头）。
   机制：需要防丢的屏在挂载时注册 `fn(key, label) => boolean`（`true` = 放行；`false` =
   已拦下并自己给出确认条），本文件记住目标屏，等那一屏确认「放弃修改」后调 `leave()`
   真正切过去。
   ⚠️ 通道用 `provide` 而**不是** pinia store：守卫是**挂载期的临时状态**，放进全局 store
   之后"哪一屏注册了 / 谁忘了注销"就变成跨屏的隐式状态，而这种失配的症状（切屏被一个
   已经不存在的组件拦住）不会有任何报错。
   🔴 `leave()` 只由**发起拦截的那一屏**调用 —— 本文件不替用户猜"他想走"，否则"改完
   不保存直接切走"又会从另一条路回来。 */
const _leaveGuard = { fn: null, target: null }
const leaveGuardApi = {
  register(fn) {
    _leaveGuard.fn = fn
    return () => { if (_leaveGuard.fn === fn) _leaveGuard.fn = null }
  },
  /** 被拦下的那次换屏：确认丢弃草稿之后由拦截它的那一屏调用。 */
  leave() {
    const t = _leaveGuard.target
    _leaveGuard.target = null
    /* 目标屏可能在"被拦下"与"确认"之间消失（角色/模块开关变了）——
       直接赋值会落进一个没有视图的 key，主区一片空白且没有任何报错。 */
    if (t && tabs.value.some(x => x.key === t.key)) app.activeTab = t.key
  },
}
provide('leaveGuard', leaveGuardApi)

/** 侧栏点击用的**唯一**换屏实现。
 *  🔴 ⛔ 别把模板改回 `@click="app.activeTab = t.key"` —— 那样绕过守卫，本批修的
 *  「未保存修改静默丢失」会**原样回来**，而 build 与全部结构断言照样绿。
 *  ⚠️ 上面 `watch(tabs)` 那处**刻意不走这里**：它不是用户动作，而是"当前屏已不在可显示
 *  清单里"的自我纠正；拦下它只会把界面留在一片空白上，比切走更糟。 */
function switchTab(key, label) {
  if (key === app.activeTab) return
  if (_leaveGuard.fn && _leaveGuard.fn(key, label) === false) {
    _leaveGuard.target = { key, label }
    return
  }
  _leaveGuard.target = null
  app.activeTab = key
}

/* 🔴 侧栏**默认就是图标态**（50px），不是 188px（2026-09-24 改，用户提出）。
   它是**唯一**的换屏入口（这个 SPA 没有 vue-router），所以**不能撤**；
   但 50px 的图标态与 188px 的功能完全相同 —— 省下的 138px 正是工作台左栏要的宽度。
   🆕 2026-10-02 加了这一档（当时叫「上传技能」，10-05 改名「技能管理」）⇒ 九个图标形状互不相似
   （机器头 / 翻口托盘 / 扳手 / **报表页** / **文件夹** / 节点图 / 立方体 / 折线 / 清单）
   + 各带 `title` 悬停，撑得住无文字；
   底部那个折叠按钮随时能把文字展开。
   ⚠️ 那句「九个」是**手抄的**，`agentstats_struct_check` 里有一条断言逐字盯着它
   （「加一项而不改那句 ⇒ 注释从"说明"变成"误导"」）—— 加减侧栏项时它会同批红。
   ⚠️ 10-30 「报告」那一枚换成了 `Icons.report`（闭合外框 + 页眉带 + 三条正文线，
       主仓原名字形）：10-28 起用的 `Icons.doc` 与「文件」屏里按后缀兜底的文档字形是同一颗。
       ⚠️ 它与「文件」那枚 `folder`（左上带页签的文件夹）不是同形，与「清单」那枚 `list`
       （三横线 + 三圆点、**无外框**）也不是同形 —— 外框是分水岭。
   ⚠️ 10-06 那一枚是 `Icons.folder`（主仓已有、本模块从未用过）：见 `tabs` 里
   「文件」那条注释末尾，它为什么与 `select` 那一枚不是同形。
   ✅ 10-05 顺手解掉一处**勉强放行**的撞形：原来那枚是 `upload`（托盘 + 上箭头），
   与 `restore` 几乎同形，当时靠"同形但同义"过关；改名之后这一屏的主语是"一包一包的
   技能"，于是换成 `cube`（主仓已有、本模块从未用过）—— 撞形的理由随之消失。
   🔴 **2026-11-26 初值翻成「展开」**（用户：「作为客户侧，如果这么去使用，体验很差」）。
   原注释里那句「如果首次进入少一层可发现性碍事，就把初值改回 false」正是今天这一步：
   11 个屏在收起态下只剩 11 枚图标，只有 `title` 提示 —— 客户第一次进来**认不出任何一屏**，
   这不是"少一层可发现性"，是"没有可发现性"。窄窗仍会自动收起（`onMounted` /
   `onViewportResize`，见下面 `NARROW_MQ`），所以翻初值只影响 ≥1021px。
   🆕 同批补上**本机偏好持久化**：用户明确点过收起就记住，刷新不再弹回展开。
   ⚠️ 自动收起（窄窗触发的那些调用）**不写偏好** —— 那反映的是窗口宽度，不是用户的意愿；
   写进去的话，一次把窗口拖窄就永久收起了。 */
const SIDEBAR_COLLAPSED_KEY = 'octoever.agent.sidebarCollapsed'
function readSidebarCollapsed() {
  try { return localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === '1' } catch (e) { return false }
}
const sidebarCollapsed = ref(readSidebarCollapsed())

/* ── 工作台三栏的开合与宽度（`docs/archive/agent-workbench-design.md` §3 / §9 步 1）──
   左栏（Agent 配置）默认**展开** —— 这一屏的用途就是编排，"配置"是主内容。
   ⚠️ 左栏的开合**不持久化**：那是 460px 的布局变化，跨会话记住它的表现是
   "这次进来莫名其妙少一半宽度"（沿用改版前 `railOpen` 那条注释的理由）。
   ⚠️ 它**没有**"够宽才展开"那道门（与右栏不同）：460px 的左栏在窄屏上本来就
   没地方放，那与默认值无关 —— 改默认值只会把"本来就放不下"变成"还不显示"。
   🔴 **这一行很容易在改上面那段注释时被顺手删掉**：删掉之后构建**全绿**、
   模板也不报错，只是 `v-if` 拿到 `undefined` ⇒ **admin+ 的配置面静默地永不渲染**
   （整屏最贵的那块功能，没有一处会报错）。`/tmp/ast_budget.mjs` 里有一条
   "模板里用到的每个名字脚本里都得有"的断言专门守这个。 */
const cfgOpen = ref(true)

/* 🆕 🔴 **右栏（Trace）2026-09-26 翻了：默认展开 + 记住选择**（用户拍板）。
   翻掉的是设计稿 §3「可收起默认关闭」那一句 —— 理由：
     · **这一屏凭什么和普通聊天不一样，就是右栏那点内容**（见上面 `:76-79` 那段）。
       默认关等于把唯一的差异藏起来，首屏看起来只是个普通聊天框。
     · `TracePanel.turns` 是 `messages` 的 computed ⇒ **流式过程中就在长**，
       价值最高的一刻是"刚问完/正在跑"，而默认关恰好把那一刻挡在门外。
     · 空态自带指路语（「问一句话，这里会显示它调了什么工具、哪一步失败了」）
       ⇒ 首屏不是一根空柱子，它自己会解释自己是干什么的。
     · 入口只是 Header 上一个 12px 的文字按钮，中栏**零指向**；不知道它存在的人
       永远看不到 —— 而那正是这个屏存在的意义。
   ⚠️ **只翻默认值是不够的**：偏好关着的人每次刷新都得再关一遍，等于把麻烦从
   "第一次来的人"换给了"更常刷新的人"（排障时刷新极频繁）⇒ 这个选择一并记住。
   ⚠️ 存量偏好**永远压过默认值**：键一旦存在（用户明确选过），不论屏幕多窄都听他的。
   ⚠️ 取值的极性是「**只有明确写过 `'0'` 才算关**」（⛔ **不是** `=== '1'`）：
   `=== '1'` 会把"读不到"变成"关"，默认值就形同虚设了。

   🆕 🔴 **但"默认展开"有个下限：窄屏不默认展开** —— 这一条是**量出来的**，不是又拍一次脑袋：
   375px 视口下 50px 侧栏 + 380px 右栏 + 把手 ≈ 434px ⇒ 中栏是**负的**，而中栏是主内容。
   ⇒ 默认值改成"窗口够宽才展开"（`TRACE_DEFAULT_MIN_W`），**用户的选择仍然优先**。
   🔴 **2026-09-27：这个门从 900 提到 1032，而且不再"借"任何一个断点 —— 它是本布局自己算出来的**。
   门的含义就是**「四栏各自到最小宽度」之和**（再窄就一定有某一栏被挤破）：
       侧栏 50（`.sidebar.collapsed`）
     + 左栏下限 300（下面 `useColumnResize` 的 `min`）
     + 把手 2
     + 右栏默认宽 380（`ChatView` 的 `useColumnResize(380,…)` ＝ `.trace-panel{width}`）
     + 中栏下限 300（`.chat-col{min-width}`，同一天加的）
     = **1032**
   ⇒ 门一开，中栏就守得住 300。
   ⚠️ **原先那个 900 是错的，而且是"错得像对的"那种**：它取自
   `@media (max-width:900px)`（一个与本布局无关的断点，900 是它的口径但不是这里的），
   于是在 `900 ≤ w < 1032` 这一档里右栏**照样默认展开**、中栏掉到 168~300 以下
   —— 门开着却什么也没守住。（当时的注释还写着"~~admin 那一档中栏本来就紧，与右栏无关~~"，
   2026-09-27 已修掉：右栏在那一档**就是开着的**，与它直接相关。）
   🔴 `tests/test_agent_css_scale.py::test_三栏预算自洽` 钉着上面那个等式 ——
   **改任一项（左栏下限 / 右栏默认宽 / 中栏下限）都要一起改这个门**，⛔ 不是各自拍一个数。
   ⚠️ 窗口**中途**变窄不会自动收起 —— 这不是响应式布局，只是**初值**，
   变窄后拖一下把手就能关（`.col-handle` 一直在）。
   ⚠️ 读写都包 `try/catch`：`localStorage` 在隐私模式下是**抛异常**的（Safari），
   让它冒出去等于整个工作台白屏 —— 记住一个开关不值得（沿用门户
   `static/js/stores/query-store.js` 那套 `try/catch` 写法）。
   ⚠️ **左栏不跟着做**：见上面那段（它既没有宽度那道门、也不持久化，理由都在那里）。 */
const TRACE_OPEN_KEY = 'oe_agent_trace_open'
const TRACE_DEFAULT_MIN_W = 1032

/** 宽度这唯一的默认值（**只在这一处求值**，⛔ 别在别处再算一遍窗口宽）。 */
function traceDefault() { return window.innerWidth >= TRACE_DEFAULT_MIN_W }

/** 初值 = 用户存过的选择 > 宽度默认值。⛔ 两个分支都不许回落**字面量布尔**。 */
function readTraceOpen() {
  try {
    const v = localStorage.getItem(TRACE_OPEN_KEY)
    return v === null ? traceDefault() : v !== '0'
  } catch (e) { return traceDefault() }
}

const traceOpen = ref(readTraceOpen())
watch(traceOpen, (v) => {
  try { localStorage.setItem(TRACE_OPEN_KEY, v ? '1' : '0') } catch (e) { /* 存不下就别存，不影响这次使用 */ }
})

/* 拖拽调宽。左栏 `dir:+1`（把手在它右边缘）。
   默认 380 / 下限 300 的依据是**最长的那一行**：`.cfg-tool` 是
   `复选框 + 中文名 + code(工具名) + 标签` 挤在一行，而最长的工具名是
   `extraction_configs_list`（23 个等宽字符）。
   ⚠️ **这个数是按字符数估的，不是量的** —— 真要看会不会折行得在浏览器里看。
   上限交给窗口宽的一半再收一道（见 `useColumnResize` 的 `onMove`）。

   🆕 **2026-09-25：380 → 506（+1/3，用户口径「再宽一点」）**。
   由头是**「外部能力包」组（分组 2b）比工具行更长**：那是
   `名称 + 原因行 + <server>/<包id>` 三行，而原因行最长的一条是
   `读不到平台配置，无法判断它还在不在（取消停用即可清掉这条）`（约 34 个字）
   —— 按 12.5px 中文 + 两侧内边距估，380 那一档必然折行。
   ⚠️ 仍然**是估的**，不是量的（沿用上面那条自我声明）。
   ⚠️ 下限 300 保持不变：那个宽度现在的用途是"临时让它窄一点看对话"，
   真要回到旧观感拖一下就够，不必把下限抬上来。
   🆕 🔴 **2026-09-27 修掉上面那条「已知边角」**：闸原来只在 `onMove` 里
   ⇒ 窄窗口下这 506 是**直赋值**，每次刷新都重新挤一次中栏。实测算下来：
   侧栏 50 + 本栏 506 + 把手 ~2 + 右栏 380（≥1032px 时才默认开着，见 `TRACE_DEFAULT_MIN_W`）
   ⇒ **窗口 ≤~940px 时中栏只剩不到 300**。⇒ `reserve` 把这个「其余各栏 + 最小中栏」
   交给 composable，让**初值也过同一道闸**。
   🆕 **同日：中栏自己也有了 300 的硬下限**（`.chat-col{min-width:300px}`）。在那之前它是
   `min-width:0`（能一路压到 0），而 `flex` 挤压的终点是**一片空白、连横向滚动条都没有**
   —— 这一屏的主内容正是中栏。现在挤不下改为在工作台里出横向滚动条（见 `.chat-wrap` 那条）。
   ⚠️ 为什么**不加**"窄屏不默认展开"那道门（与右栏不同）：`:224-225` 那段论证过
   —— 506 在窄屏上本来就放不下，改默认值只是把"放不下"变成"还不显示"；而左栏的
   开合**不持久化**，加门 = 每次进这一屏都要先点一下才能配。**收窄比藏起来好。**
   ⚠️ 阈值取「侧栏 50 + 右栏 380 + 把手 2 + 中栏 300」= 732 ⇒ **默认宽仍在预算内的门槛
   = 732 + 默认宽**（506 那阵是 ≥1238px），窄窗口才收，下限 300 兜住。
   ⚠️ 右栏那 380 计入预算**是刻意的保守**：900px 以下它默认不开，白留了一栏
   —— 宁可让左栏窄一点，也不要"刚好卡在 900px 那一档中栏又没了"。

   🆕 🔴 **2026-10-05：506 → 460，上限 760 → 530**（用户给的这一对数，两个都动）。
   ⇒ 门槛跟着挪：**≥1192px 的窗口默认宽一个像素都不变**（= 732 + 460，原 1238）；
   **收窄的终点没动**（仍在 1032px 处收到下限 300）—— 因为下限与 `reserve` 都没改。
   ⚠️ 上限收到 530 之后，**拖到顶**所需的窗口宽从 1520px 降到 **1262px**
   （`capNow` = `min(530, 窗口半宽, 窗口宽 − 732)`，三项里先撞到哪一项就是哪一项）。

   🆕 🔴 **2026-10-05 同日第二次：460 → 425**（用户：「能不能再窄一点，改为 425 差不多了」）
   —— **只动默认宽，上限 530 与下限 300 都没动**。
   ⇒ 门槛跟着往前挪：**≥1157px 的窗口吃到的默认宽是 425**（= 732 + 425，原 1192）。
   ⚠️ 比 1157px 更窄的窗口**看不出这次改动**：它们的默认宽本来就是 `capNow` 压出来的
   `窗口宽 − 732`（< 425），今天与昨天逐像素相同。
   ⚠️ **425 仍然只是按字符数估的**，不是量的（沿用上面那条自我声明）——
   真要确认「外部能力包」那条约 34 字的原因行折不折，还是得在浏览器里看。 */
const { width: cfgW, start: startCfgResize } = useColumnResize(
  425, { min: 300, max: 530, dir: 1, reserve: 50 + 380 + 2 + 300 })

// 统一收/展写宽路径（防 .collapsed 被残留内联 width 顶掉）—— 与 extraction/crawl 同形。
// `remember=false` 给窄窗自动收起用：那只反映窗口宽度，不该变成"用户偏好收起"。
function setCollapsed(v, remember = true) {
  const el = document.querySelector('.sidebar')
  sidebarCollapsed.value = v
  if (el) el.style.width = v ? '50px' : '188px'
  if (remember) {
    try { localStorage.setItem(SIDEBAR_COLLAPSED_KEY, v ? '1' : '0') } catch (e) { /* 隐私模式下存不了，忽略 */ }
  }
}
function toggleSidebar() { setCollapsed(!sidebarCollapsed.value) }

/* 手机/窄窗（≤1020px）自动收成 50px 图标栏：首屏 + 跨界只收不开（回宽屏保持用户态）。
   ⚠️ extraction 那份还带一个整页横向拖拽（startResize）；本模块的屏都很窄，
   拖宽没有意义，故**只留结构占位**（`.sidebar-resize` 的命中区），不实现拖拽。 */
function startResize() {}
const NARROW_MQ = window.matchMedia('(max-width: 1020px)')
/* 🆕 2026-11-08 · 手机端（≤720px）：侧栏改成**底部标签栏**（`agent.css` 文末那段
   `@media (max-width:720px)`）。这里只负责"label 要不要显示"：
   窄窗初始化会把侧栏收起（`setCollapsed(true)`），而 `v-show` 正是按那个状态藏字。 */
const PHONE_MQ = window.matchMedia('(max-width: 720px)')
const isPhone = ref(PHONE_MQ.matches)
function onPhoneChange(e) { isPhone.value = e.matches }
let _rszTimer = null
function onViewportResize() {
  clearTimeout(_rszTimer)
  _rszTimer = setTimeout(() => { if (NARROW_MQ.matches && !sidebarCollapsed.value) setCollapsed(true, false) }, 120)
}

onMounted(async () => {
  await app.bootstrap()
  // ⚠️ 响应式侧栏**不跟着模块开关早退**：超管在未开通的空间里仍会看到「外部工具」那一屏
  // （见 `tabs` 的注释），窄窗下同样要收成图标栏。
  if (NARROW_MQ.matches) setCollapsed(true, false)
  window.addEventListener('resize', onViewportResize)
  PHONE_MQ.addEventListener('change', onPhoneChange)
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', onViewportResize)
  PHONE_MQ.removeEventListener('change', onPhoneChange)
})
</script>
