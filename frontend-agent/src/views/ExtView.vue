<template>
  <div ref="root" class="ext-view">
    <h2>
      外部工具
      <!-- 🆕 第八批（FR-P0-02）：主操作从**列表之下**搬到标题行右侧。
           它原来长在服务列表**末尾**的 `.ext-actions` 里（要滚到底才看得见），
           与行内的检测/移除混在一起 —— 用户初稿点名的"位置不明确"。
           🔴 `.ext-title-actions` 是**既有**的右对齐槽（`margin-left:auto`），
           ⛔ 不新造一套、⛔ 不给 h2 单开 CSS 类。
           🔴 2026-10-10 第六十二批：**保存那一颗整条搬出了 h2** —— 用户第三次提同一件事
           「保存按钮放在屏幕右上角……应该放在对应编辑服务的表单当中」，并且**否决**了我
           先做的 `.ext-save-bar`（「你的保存按钮一直是在 ext-body……和我说的需求完全不一样」）。
           ⇒ 现在 `.ext-view` 里**没有**屏幕级保存：每张 `.ext-card` 的标题行右端各有一颗
           （平台卡 ⇒ `/platform`，服务卡 ⇒ `/servers/{id}`）。
           ⇒ 这一格**只剩「添加外部服务」**，"两颗按钮的顺序"与下面那段"让位"不变式随之**一起退役**
           （那两条都只对"这里有一颗保存"成立）。⛔ 别再把"别的按钮"往这里塞 ——
           那是漂移回旧形态的第一步。 -->
      <span class="ext-title-actions">
        <!-- 🆕 第五十八批（2026-10-01）。用户原话（第一次）：「把调度里面外部工具tab页面，
             右上角的添加外部服务按钮添加蓝色，内部svg、文字用白色」；
             （第二次，**本行现在的形状**）：「如果点击了添加外部服务，能不能**先去掉填充色**，
             因为我想**突出保存全部更改**这个按钮」。
             🔵 机制是**复用既有的 `.ext-btn.primary`** —— 本批**没有为蓝色新增任何 CSS
             规则**（`agent.css` 那条 `:1123` 本来就写着 `background:var(--c-accent)`）。
             图标自动跟着白：`Icons.plus` 出自 `icons.js:5` 的 `I(...)`，那个 `<svg>` 是
             `stroke="currentColor"`、**没有自己的颜色** ⇒ 字色即图标色，`.ext-btn.primary`
             的 `color` 一句话就把两者一起管了（⛔ 不用给 svg 补一条规则）。
             ⚠️ **不是硬编码 `#fff`**：深色主题的 `--c-on-accent` 是 `#0f1117`
             （`agent.css:146`）—— 那一档的 accent 是**浅蓝**（`#93a5fb`），白字压上去
             只有约 2:1，反而读不了。语义 token 才是"实心底上该用什么颜色"的唯一事实源。
             🔴🔴 **填色原来是"让位"的意义上存在的**（`primary` 当且仅当保存按钮不在场，
             条件逐字是 `dirty || saving` 的取反）。🆕 第六十二批：**它让位的那个对象搬出 h2 了**
             ⇒ 不变式的前提消失。⚠️ 保留原样就是个真缺陷：改任何一格都会让**添加这颗变灰，
             而没有任何一颗变蓝**（屏上读起来像"按钮死掉了"）⇒ 本批改成**无条件 `primary`**。
             ⛔ 别把它改回去"看着等价"的条件式：这一格现在**只有这一颗**，没有可让的对象。
             ⚠️ 与 `agent.css` 的 `.ext-btn.primary{transition:none}`（第六十批那一下"闪"）
             无关，那条继续有效。
             ⚠️ 用户那句话里的"点击了添加之后"当时指的就是这件事：`addServer` 会往
             `cfg.servers` 里加一张卡 ⇒ 签名变 ⇒ `dirty` 变真 ⇒ 旧形态下保存按钮出现。

             🆕 第六十批（2026-10-01）用户追问：「刚才那个颜色切换，为啥**一闪而过**，
             不能是**按键实时触发**吗，这种动作人眼都能看出请求」。核过两件事：
             · 这一颗**不发任何请求**（`addServer()` 里 0 处 `api(`）—— 那一下"闪"
               是 CSS：`agent.css` 的 `.ext-btn` 带了 `transition:all .15s`，填色因此
               在 150ms 里**渐变**过去。已修在 `.ext-btn.primary{transition:none}`。
             · 他真正"隔着屏幕看见请求"的地方是**保存那颗的消失**：它落在 `save()` 的
               `await load(true)` **之后**（那时 `dirty` 才翻假）。🔴 **这一条刻意不改** ——
               与本屏「移除即保存」同一条纪律（见 `delServer` 那段）：**成功了才从画面上
               拿掉**。若按键就清 `dirty`，一次**失败**的保存会与成功的长得一模一样
               （按钮消失、只剩一行红字），而那正是最容易漏看的东西。⛔ 别改成乐观清基线。 -->
        <button class="ext-btn primary" @click="addServer"><span v-html="Icons.plus"></span> 添加外部服务</button>
      </span>
    </h2>

    <!-- 🆕 2026-10-24（O-1）：未保存修改的**离开确认** —— 侧栏切屏被拦下的那一次。
         位置在 `h2` 与 `.ext-body` 之间 = **钉住的那一段**：滚到哪儿都看得见。
         ⛔ 别挪进 `.ext-body` —— 那会跟着滚走，用户滚到下半屏点侧栏时只看到
         "点了没反应"（而拦截事实已经发生），比不拦更糟。 -->
    <div v-if="leaveAsk" class="ext-leave-ask">
      <span class="ext-leave-txt">有还没保存的修改 —— 现在离开会丢掉它们。</span>
      <button class="ext-btn danger" @click="leaveNow">放弃修改，去「{{ leaveAsk.label }}」</button>
      <button class="ext-btn" @click="leaveAsk = null">留下继续编辑</button>
    </div>

    <!-- 🆕 2026-10-01 第十批：**钉住的那一段到此为止** —— 从这个 div 开始，全部交给
         `.ext-body` 自己滚。
         🔴 **别把浮层搬进来**：下面那两个（`noticeOpen` 遮罩 / `ExtSkillForm`）留在
         `.ext-body` **之外**，它们是 `position:fixed`、本来就不吃滚动，且本屏的注释
         一直写着"浮层不挂进滚动内容里"。
         ⚠️ 里面那些行的缩进**刻意不动**（少改 700 行、diff 里只看得到这两行）——
         ⛔ 别为了对齐重排整个模板。 -->
    <div class="ext-body">
    <!-- 🆕 第六十二批（2026-10-10）：**保存按钮搬进每一张卡自己的表单里**。
         对我上一版（第六十一批的 `.ext-save-bar`）用户的评价是：「不对吧，我们服务清单的
         卡片是在 ext-card 里面，但是你的保存按钮一直是在 ext-body，你这样不是只有一个
         全局的按钮了吗？**和我说的需求完全不一样**」—— 他说得对：`sticky` 那版仍然是
         **屏幕级的一颗**，只是钉在了表单顶上，而他要的是「n 个服务清单编辑页里面都要有」。
         ⇒ 现在每张卡在自己的**标题行右端**各有一颗，**写范围也真的收窄了**：
             · 平台卡那颗 ⇒ `PUT /mcp-ext/platform`（只写总开关 + 内网白名单）
             · 服务卡那颗 ⇒ `PUT /mcp-ext/servers/{id}`（只写这一条）
         🔴🔴 **为什么必须配套那两个端点、⛔ 不能继续发整份 PUT**：`save_config` 对缺键是
         **清空**语义（`servers` 缺 ⇒ 全删、`enabled` 缺 ⇒ 关、白名单缺 ⇒ 空），
         而一张卡的载荷天然只带自己那一格 —— 拿整份 PUT 发出去，点一下「保存」
         就把**其他所有服务删光**，而 HTTP 是 **200**、提示还是绿的。
         ⛔ 也别走成"载荷拼齐全量、只是按钮挂在卡上"：那等于按钮在撒谎
         （改完 A 没保存，去点 B 的保存，A 一起被提交了）。
         🔴 收尾**也不再是整份 `load(true)`**：那会把**其他卡上还没保存的改动丢掉**，
         而这正是"每张卡各存各的"要避免的事 ⇒ 见 `_reloadOne()`（只换这张卡）。
         ⚠️ `.ext-view` / `.ext-body` 那两层滚动一个字没动，本节不再往里插任何东西
         （`.ext-save-bar` 与它的 `position:sticky` 规则已整条撤掉）。 -->
    <p>
      让「智能调度」能调用<strong>本平台之外</strong>的服务（第三方 MCP 工具）。
    </p>

    <!-- 🆕 第三十九批：**第八批那行「首屏摘要」已搬进下面的 `.ext-srv-box`**（见框内那段注释）。
         起因是用户：「我觉得这个提示需要放在这个虚线框内部上方」。它讲的是"这一组服务的现状"，
         挨着卡列本来就比悬在标题下更贴题。
         ⚠️ **代价要说清**：它因此落到了「平台开关与现状」那张卡**下面**，
         ⛔ 不再是"标题正下方第一眼"。用户已就此拍板（"就放框内顶部"）。
         ⚠️ 第八批那条判据「`h2` 与第一张卡之间只有它」随之作废 —— 判据现在问的是
         **父元素是不是那个框**（`checks/step5_struct_check.js` ⑨），⛔ 别再按旧位置写。 -->

    <!-- 🔴 三态，别让「还没读到」渲染成「没有」（`extCfg` 的初值长得就像一个
         已停用、零服务的平台）。加载失败与加载中都不许落进表单。 -->
    <div v-if="state === 'loading'" class="empty-fill" style="padding:40px 0;">
      <span class="ext-spin"></span> 正在读取…
    </div>

    <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>读取失败</b><br>{{ msg }}</div>
    </div>

    <template v-else>
      <div class="ext-card">
        <div class="ext-card-title">
          <span v-html="Icons.nodes"></span> 平台开关与现状

          <!-- 🔴 2026-09-30 收纳批（PRD §4.1）：这里过去是**四行常驻黄字**（装配缺哪一条不装、
               只读性、白名单口径、各空间单独开通）。现在只留**一行**，完整原文进
               「查看完整安全说明」浮层。
               ⚠️ 留下的这一行是**挑过的**：它必须让管理员不点浮层也能决定"这个开关我按不按"。
               进浮层的是**依据**（远端怎么标、白名单怎么匹配），⛔ 不是"会不会发数据出去"这个结论。
               🆕 2026-10-01 第八批（FR-P0-01）：**整块从屏顶搬进这张卡**，文字一字未动。
               理由：它讲的就是上面这个总开关的后果，本就是这张卡的一部分；而留在屏顶，
               它在"标题 → 服务列表"之间**多占一整块横幅**的注意力。
               ⚠️ 老老实实说清本批**没有**做到的事：它搬进来之后，**这一屏的总高度没有变**
               （横幅从卡外挪到卡内）⇒ 用户初稿那句"服务列表顶部明显上移"**要等第 9 批**把这张
               平台卡整个挪进右栏才会兑现。⛔ 别在文档里写成"已上移"。
               🔄 🆕 2026-10-01 第四十一批：**再搬一次 —— 进标题那一行的右端**（用户：
               「这句提示能放在对应标题右侧吗？」）。文字逐字未动，改的只有落点与外观。
               🔴 三件必须**自己**声明的事：`font-size:13px` / `font-weight:400` /
               `color:var(--c-warning-text)` —— 父级 `.ext-card-title` 是 15px/600，
               ⛔ 别指望"搬过去就继承了"（那会让警示语长得跟标题一模一样）。
               🔴 窄屏（≤1080px）**只留那颗按钮**，文字与图标整块隐藏（用户拍板）。
               代价要说清：窄屏用户不点浮层就看不到这条红线警示。 -->
          <span class="ext-title-note">
            <span v-html="Icons.shield" class="ext-title-note-ico"></span>
            <span class="ext-title-note-txt">开通后模型可能把<strong>业务数据</strong>当入参发给第三方：每个工具都要<strong>先勾选启用、再给它一个启用中的能力包</strong>，内网地址默认全部拒绝。</span>
            <button class="ext-btn" @click="noticeOpen = true">查看完整安全说明</button>
          </span>
          <!-- 🆕 第六十二批：**这张卡自己那颗保存按钮**（范围 = 只这卡的两格：
               总开关 + 内网白名单）。它落在标题行右端 —— `.ext-title-note` 自带
               `margin-left:auto` ⇒ 这一对（警示语 + 这颗）整组贴右，⛔ 不给它自己再加
               `margin-left:auto`（两个 auto 会**平分**空白，把警示语挤到行中间去）。
               🔴 走 `/platform` 而不是整份 PUT：那张端点只收这两格、服务清单逐条原样保留。
               ⛔ 别拿 `save()` 顶替 —— 这张卡的载荷里没有 `servers`，一保存就把所有外部
               服务删光（200 绿，界面上看不出来）。判据在 `checks/step5_struct_check.js` ⑨。 -->
          <button v-if="platDirty || saving" class="ext-btn primary" :disabled="saving"
                  @click="savePlatform()"
                  :title="'只保存平台总开关与内网白名单（各服务卡上还没保存的改动不动）'">
            <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存' }}
          </button>
        </div>

        <div class="ext-grid">
          <div class="ext-field">
            <label>外部工具总开关</label>
            <div class="ext-inline">
              <label class="ext-toggle">
                <input type="checkbox" v-model="cfg.enabled"><span></span>
              </label>
              <span class="ext-dim">{{ cfg.enabled ? '已启用（各空间仍需单独开通）' : '已停用（任何空间都不挂外部工具）' }}</span>
            </div>
          </div>
        </div>
        <!-- 🆕 第八批：这一行（「已配置 N 个服务 · 已连通 M 个 · 已发现 K 个工具 · 最近一次失败」）
             **整行上移到标题下的 `.ext-sum`**（首屏摘要）。⛔ 别在这里再写一份 ——
             同一屏两处数字，迟早会出现"上面说 3、下面说 2"。
             🔴 唯一改动的那一格：`status.servers_configured` → `cfg.servers.length`，
             理由是摘要要与**屏上的卡数**、与「N 项需处理」同源（见 `.ext-sum` 那段注释）。 -->

        <!-- 🆕 2026-09-30 收纳批（PRD §4.2.2）：白名单折进子面板、**默认收起**。
             🔴 折叠的只是**显隐** —— `v-model="cfg.allowText"` 一个字没动，存量配置
             展开即可见（这正是本批敢说"零兼容风险"的全部理由）。
             ⚠️ 标题行上那枚小字**不是装饰**：收起之后"白名单是空的"这件事就看不见了，
             而它恰恰是"内网服务连不上"的头号原因 —— 收起态必须能自证这一条。 -->
        <details class="ext-fold">
          <summary>
            内网地址白名单（未列出的主机一律拒绝）
            <span class="ext-dim" style="margin-left:auto">
              {{ allowCount ? '已配置 ' + allowCount + ' 条' : '为空 = 内网全部拒绝' }}
            </span>
          </summary>
          <div class="ext-fold-in">
            <div class="ext-field">
              <label>每行一个主机名或域后缀，如 corp.local / 127.0.0.1 —— 端口与路径不参与匹配，贴整条地址也可以</label>
              <textarea v-model="cfg.allowText" rows="3" placeholder="corp.local&#10;mcp.internal"></textarea>
            </div>
          </div>
        </details>

        <!-- 🔴 P1 运行态：跳闸 / 今日调用量。两者在**装配层**与「服务都不可用」完全同形
             （都是不挂工具、都是空列表），所以必须在这一屏分开说 —— 否则管理员唯一的
             动作方向是「重新检测」，而真相可能是「在冷却期」或「今天调太多了」。
             数据源 = `GET /api/v1/admin/mcp-ext` 的 `status`（后端 `loader.status()`，
             键契约有用例钉住：`tests/test_mcp_ext_status_keys.py`）。

             🆕 2026-09-30 收纳批（PRD §4.2.3）：整块折进子面板、默认收起 ——
             它是"平时不用看、出问题时才看"的信息。
             🔴 **但跳闸是故障态，不许跟着面板一起藏起来** ⇒ 收起时它仍以一枚徽章出现在
             **标题行**上（下面那个 `v-if="breakerOpen.length"`）。这是本节唯一"条件徽章常显"
             的判据，别顺手把它也收进 `-in`：那样"熔断静默失效"就会从后端一路静默到界面上
             （[[external-tools-three-gates]] 里那条同族的 bug）。 -->
        <details v-if="breakerOpen.length || callsToday > 0" class="ext-fold">
          <summary>
            运行态（跳闸 / 今日调用量）
            <span v-if="breakerOpen.length" class="ext-badge warn" style="margin-left:8px">
              <span v-html="Icons.alert"></span> 已跳闸 {{ breakerOpen.length }} 个
            </span>
          </summary>
          <div class="ext-fold-in">
            <div class="ext-health" style="margin-top:0">
              <span v-if="breakerOpen.length" class="ext-badge warn">
                <span v-html="Icons.alert"></span>
                {{ breakerOpen.join('、') }} 连续多次连接失败，已<strong>暂时暂停</strong>（约 1 分钟后自动重试）
              </span>
              <span v-if="callsToday > 0" class="ext-badge">
                今日外部调用 {{ callsToday }} 次<template v-if="quotaLimit > 0"> · 每空间每日上限 {{ quotaLimit }} 次</template>
              </span>
              <span class="ext-dim">
                跳闸是<strong>本进程</strong>的内存态（多副本部署时各进程各说各话）；
                调用量是<strong>平台级合计</strong>，不是某个空间的用量 ——
                某个空间超额时，用户那边会看到「已达上限」的说明。
              </span>
            </div>
          </div>
        </details>
      </div>

      <!-- 🆕 2026-10-01 第九批：**顺序 = 数组顺序**，由人拖出来。
           🔴🔴 上一批的「按风险自动排序」（需处理 > 失败 > 未检测 > 正常）**已撤** ——
           用户原话：「这个不需要，支持拖拽排序…顺序永远是顺序排列，别乱序」。
           自动排序与拖拽是**互斥**的：一个是系统每次重算顺序，一个是人定的顺序。
           所以现在 `si` **就是** `cfg.servers` 的下标（拖完就换人），不再有"原始下标"这层间接。
           本屏按下标认人的四处（`probing[si]` / `armed==='srv:'+si` / `delServer(si)` /
           `addServer` 的那次命令式查询）照旧 —— 代价是**拖动落位时得把它们清掉**
           （见 `onDrop`：`disarm()` + `probing = {}`，否则症状是"删掉的是隔壁那张"、
           "在转的是别人的卡"，而四个闸门全绿）。
           ⚠️ `:key="si"` **刻意不改**：它是下标键 ⇒ Vue 就地打补丁、不搬 DOM 节点 ⇒
           **`<details>` 的展开态跟着格子走，不跟着卡走**（展开着 A 把 B 拖到 A 前面，
           展开的是 B）。这是**刻意的取舍**：换成 `:key="s"`（对象身份）能让展开态跟着卡，
           但 `save()` 末尾那次 `load(true)` 会把**所有** `s` 换成新对象 ⇒ **每存一次档，
           全屏卡片一起弹回收起**（这一屏最常发生的事）。两害相权，取"展开态跟格子"。
           ⛔ 也别改成 `:key="s.id"`：`newServer()` 播的 id 是**空串** ⇒ 两张新卡 key 撞车；
           且 id 框一打字 key 就变 ⇒ 卡片**打完第一个字就弹回收起**。
           ✅ **用户 2026-10-01 看过这段取舍后拍板「可以留着」⇒ 别再翻这条。**
           🔴 拖拽的手柄 = 卡头那截文字（见下面 `.ext-grip`），⛔ 卡片根**不是** `draggable`
           —— 这张卡里全是 input（id / 地址 / 启动命令 / 凭据行 / 工具行），整卡可拖会让
           "按住选一段文字"变成"把整张卡拖走"（爬虫那边的行是可拖的，因为它只有名字）。
           落点 = **卡片根**（`@dragover` / `@drop` 挂在这一层，⛔ 不是 `summary` 上：
           `summary` 收起时只剩卡头一条，落点会小得对不准）。 -->

      <!-- 🆕 第三十八批：**服务清单的区域外框**（用户：「我想所有的服务都放在一个大卡片
           里面……比如一个虚线框……突出服务这块属于页面的核心内容」）。
           🔴 它读起来是"区域边界"、⛔ 不是"又一个盒子" —— 所以**只有虚线描边，没有底色、
           没有阴影**：加了底就等于把框里的字挪到一个没验过的底色上（本仓第 22 条陷阱），
           而 `tests/test_agent_css_scale.py::test_虚线框在两个主题下都看得见` 会把这条钉住。
           取值理由全写在 `agent.css` 那条规则上。
           ⛔ **下面那行 `.ext-msg`（整份保存的回执）与 `srv-sec`（导出 / 导入）刻意留在
           框外**：前者不分哪张卡，后者根本不是"服务" —— 圈进"服务区"是错的语义。
           🔄 🆕 第三十九批：**那个 `v-if="cfg.servers.length"` 撤了** —— 摘要搬进框内之后，
           框里就不再"只有卡"了（一个服务都没有时它装着「0 个服务 · 连通 0 · 工具 0」，
           那正是要看见的一句话）。⚠️ 留着的代价也说清：0 个服务时屏上会有一个**只有一行字
           的虚线框**，用户若觉得像坏了再回来商量，⛔ 别自己把 `v-if` 加回去
           （那会让"0 个服务"彻底看不见）。
           🔴 判据在 `checks/step5_struct_check.js` ③：`ext-srv-box` 恰好一处，**且**服务
           卡（`v-for` 含 `cfg.servers` 的那张 `ext-card`）的**直接父元素就是它** ——
           所以 ⛔ 别让别的元素也挂这个类名。
           ⚠️ 里面那些行的缩进**刻意不动**（少改 460 行、diff 里只看得到这两行）——
           ⛔ 别为了对齐重排整个模板块。 -->
      <div class="ext-srv-box">
      <!-- 🆕 第三十九批：**首屏摘要搬到框内顶部**（用户：「这个提示需要放在这个虚线框内部上方」）。
           🔴 四个数**全部取自这一屏自己算得出来的东西**，⛔ 一个都不另立数据源：
             · 服务数 = `cfg.servers.length`（**屏上的卡数**，⛔ 不是 `status.servers_configured`
                        —— 那一格与卡数会不一致，症状是"摘要说 3 个、我数到 4 张卡"）；
             · 需处理 = `needsWork()`（与卡头那行警示**同一个函数**）；
             · 连通 / 工具 = 后端 `status`（平台自己的口径，本屏算不出来）。
           ⚠️ 「连通」是**平台侧**合计，与卡头那颗胶囊（**检测回执**）是两件事 —— 所以给它
              留着那条 `title`，⛔ 别把两者当成同一份事实。
           🔴 「最近一次失败」只取失败原因的**第一句**（走 `lastFail`）：
              `status.last_error` 是 `mcp_ext/errors.py::describe_exception()` 产出的、
              **写给模型看**的整句（第二句「你可以基于已有信息作答，或换个不需要该工具的路径」
              是对模型的建议）—— 原样摆到管理员首屏就是替模型说话，还把一行摘要撑成一段。
              ⛔ **别挪到后端去截**：同一串在 `agent/tools.py::empty_toolset_reason` 里要整句用。
           🔄 🆕 第四十三批：**这一行上面多了一行标题**（`.ext-srv-title`「服务清单」），
           而原来挂在它右端的那组按钮**上移进了那行标题** ⇒ 它回到**纯现状**：
           左边讲数字、右边不再有动作。⛔ 别把按钮搬回来（那会让标题行右端空着，
           而按钮反而挂在一行 13px 的小字上）。 -->
      <!-- 🆕 2026-10-01 第四十三批：**这块区域升到独立标题行**（用户：「是的，还是需要升到
           独立标题行」）—— 第四十二批那个"并进行首"的克制版被否了。翻案的理由写在
           `agent.css` 那条 `.ext-srv-title` 上，⛔ 别只改代码不读那条。
           🔴 它**同时挂着 `.ext-card-title`**：15px / 600 / gap / 对齐 / 下边距全部**继承**
           那一条，⛔ 这里一个字都不重抄 —— 抄一遍就是第二份能漂的事实源
           （同 `.ext-card-id`、第四十二批 `.ext-sum-h` 那条注释的理由）。
           🔄 第四十二批走的是"并进行首、零新增高度"，代价是那个名字只有 13px、只靠字重与
           颜色撑场面 —— 用户硬刷新看过之后说「还是需要升到独立标题行」。这次敢花那 ≈30px，
           是因为这一行**同时承接了原来挂在摘要行右端的那组按钮**：本屏另两处标题行
           （`h2` 那行、平台卡头那行）本来就是「左名字 + 右动作」，现在三行终于一个形状，
           而摘要行回到**纯现状**（左边讲数字，右边不再有动作）。
           ⛔ **不许复用 `.ext-title-actions`**：装置 ⑨ 钉着那个类名全屏只有一处、且必须是
           `h2` 的直接子元素（见 `checks/step5_struct_check.js` ⑨ 那一组）。
           🔴 **图标必须是第一个元素子节点**：`.ext-card-title>span:first-child` 那条规则
           （`display:inline-flex` + 灰）只有落在第一个 span 上才生效。挑 `Icons.service`
           是因为它是本模块**唯一一枚零引用**的现成字形 —— `nodes` 已被上面那张
           「平台开关与现状」占了、`shield` 已被第四十一批那段安全提示占了
           （本文件的既定规矩：同一个字形在同一模块里只能有一个意思）。
           ⚠️ `.ext-srv-title-txt` **没有任何 CSS 规则**：它是装置取名字用的抓手
           （名字逐字是「服务清单」），⛔ 别为了"对称"给它补一条空规则。
           🔴 判据在 `checks/step5_struct_check.js` ⑨：它必须是**外框的第一个元素子节点**、
           且同时挂 `.ext-card-title` —— 只判"屏上某处有 `ext-srv-title`"是**恒真**的
           （挪到框尾、挪进卡头、挪出框，三种坏形状全都照样绿）。 -->
      <div class="ext-card-title ext-srv-title">
        <span v-html="Icons.service"></span>
        <span class="ext-srv-title-txt">服务清单</span>
        <!-- 🆕 第四十批：**服务级导出 / 导入的三个动作搬进框内右上角**
             （用户：「服务导入导出底部的可以删掉了，让在虚线框内部右上方。通过勾选可以
             导出选中，可以删除选中，可以导入即可，其他的不需要了」）。
             它原来在屏底单独一节 `.srv-sec` 里 —— 与它操作的对象（这些卡）隔着一整屏，
             要先把卡滚上去勾选、再滚到底按导出。现在虚线框 = 完整的"服务区"
             （标题 + 摘要 + 清单 + 动作）。
             🔄 🆕 第四十三批：**整组从 `.ext-sum` 的右端又上移了一层**，住进上面那行
             标题的右端（用户拍板）。⚠️ 槽还是 `.ext-sum-act`（它只声明 `margin-left:auto`
             那几件），**类名一个字没改** —— ⛔ 别为了"名副其实"重命名：会作废 ④ 的产物
             指纹与 M82 / M125 两条变异的锚点，而收益只是好看。
             🔴 **门必须自己带**：本屏**没有**外层 `canConfigureExternal` 闸门
             （全文件只有这一处用这个词）—— 少了它就是"靠这个 tab 恰好只给超管看兜底"，
             正是 `checks/step5_struct_check.js` 头部「最贵的三条断言」第 3 条点名的 D25 形状。
             ⚠️ 搬家时那条判据**跟着搬**，⛔ 不是删掉 —— 只是它现在判的父元素从 `.ext-sum`
             换成了那行标题（屏上看不出差别，但"这几个动作属于**服务区**"落点换了）。
             🔴 **没有「导出全部」**：那颗按钮已撤（用户只说三个动作）。⇒ 全模板**不许**
             再出现 `srvPicked.size > 0` 这个互补禁用 —— `exportServers()` 里"没勾 = 导出全部"
             那半截也一并删了（留着它，标签说"导出选中"、真跑起来导出全部）。
             ⚠️ 用 `.ext-actions`（既有 flex 行成语）而不是另起类名 ⇒ ⑨(f) 那条
             `strayActs` 断言会**顺带盯住这一组**（⛔ 别在这里放保存 / 添加这类主操作）。
             🔴 勾选框那边补了 `:disabled="!s.id"`（见卡头那颗 `.ext-pick` 的注释）——
             没有它，"删除选中"能删掉的比它显示的多。
             ───────────────────────────────────────────────────────────────
             🔄 🆕 第四十四批（用户：「'导入 / 导出说明'删掉，不需要；然后导出选中与
             删除选中这两个按钮默认隐藏，等勾选时才出现。再就是，三个按钮优化下」）：
             🔴 ① 那颗「导入 / 导出说明」按钮**连同它背后的浮层一起删了**。
             ⚠️ 删掉的不是"一段多余的说明"：那几句是点导出**之前**唯一的告知
             （文件里不带凭据 / 导入先预演 / STDIO 一律默认停用）。所以它们**不是消失，
             是换了个携带者** —— 落进下面两颗按钮的 `title` 里（「不含凭据」在导出那颗、
             「默认停用」在导入那颗）。装置 ③b 那条断言**跟着换锚**（⛔ 不是删掉）：
             它现在判的就是这两个 title 里那两句，理由与它原来判浮层正文时**逐字相同**。
             ⛔ 别因为"浮层没了"就把那两句也从 title 里删掉 —— 那才是真把告知弄丢。
             🔴 ② **「导出选中」「删除选中」改成 `v-if="srvPicked.size"`**：没勾选时
             屏上只剩一颗「导入 JSON」。⚠️ 是**藏**不是**灰** —— 原来那两颗一直占着位、
             挂着"先勾选"的 title，属于"看得见但按不动"。
             🔴🔴 **必须配一条撤防**：`删除选中` 是两击武装的。若用户武装之后把勾全取消，
             那颗按钮会**消失**而 `armed` 还亮着 ⇒ 再勾回来时它一出现就是「确认删除」态，
             一下就是 N 个服务没了（而本屏「保存」是整份 PUT、撤不回来）。
             见脚本里 `watch(() => srvPicked.value.size, …)` 那句 `disarm()`。
             ⛔ 别删它 —— 那条 watch 有自己的红。
             🔴 ③ 三颗按钮的**静止态**（`agent.css` 的 `.ext-btn` / `.ext-btn.danger`）：
             三颗统一不吃标题行的 600 字重。
             🔄 2026-10-01（第五十六批）：「删除选中」**又回到"只在 hover 才变红"**了 ——
             用户：「删除按钮**初始状态不要有颜色**，hover 时再显示红色」⇒
             `.ext-btn.danger` 那条静止态规则**整条删掉**（第四十四批「危险色常显」翻案）。
             ⚠️ 与原文不同的是：那时只有它一颗是 `.danger`，现在**本屏四颗删除键都是** ——
             红只出现在**悬停**与**已武装**两处，平时它们与旁边那颗普通按钮长得一模一样。 -->
        <div v-if="app.canConfigureExternal" class="ext-actions ext-sum-act">
          <button v-if="srvPicked.size" class="ext-btn" @click="exportServers"
                  :title="'把勾选的 ' + srvPicked.size + ' 个服务导出成一个 JSON 文件'
                    + '（不含凭据 —— 落地后按结果里那份清单手工补）'">
            <span v-html="Icons.doc"></span> 导出选中（{{ srvPicked.size }}）
          </button>
          <!-- 🔴 两击武装（`armed === 'srv:batch'`）：一次误点就是**N 个服务**没了，
               而本屏「保存」是整份 PUT、撤不回来。键刻意不与 `'srv:' + 下标` 撞
               （那个下标是数字，永远拼不出 `'batch'`）。 -->
          <button v-if="srvPicked.size" class="ext-btn danger"
                  :class="armed === 'srv:batch' ? 'arm-on' : ''"
                  @click="delPicked" :disabled="saving"
                  :title="armed === 'srv:batch' ? '再点一次确认删除' : '把勾选的服务从配置里移除（保存后生效）'">
            <span v-html="Icons.trash"></span>
            <span v-if="armed === 'srv:batch'" class="arm-txt">确认删除</span>
            <span v-else>删除选中（{{ srvPicked.size }}）</span>
          </button>
          <button class="ext-btn" @click="pickSrvFile" :disabled="saving"
                  title="选一个之前导出的 JSON —— 会先预演一遍、确认后才真导入；导入的服务里 STDIO 那一类一律默认停用（它要跑的命令会逐字列出来）">
            <span v-html="Icons.restore"></span> 导入 JSON
          </button>
          <input ref="srvFileEl" type="file" accept=".json,application/json" style="display:none" @change="onSrvFile">
        </div>
      </div>
      <div class="ext-sum">
        {{ nServers }} 个服务 · <span :title="'平台侧统计（服务配置齐全、能装配），'
          + '与卡头那颗胶囊的检测回执不是同一件事'">连通 {{ status.servers_ready || 0 }}</span> ·
        工具 {{ status.discovered || 0 }}<span v-if="lastFail"> · 最近一次失败：{{ lastFail }}</span>
        <b v-if="nTodo" class="ext-sum-todo">· ⚠️ {{ nTodo }} 项需处理</b>
        <span v-else-if="nServers" class="ext-sum-ok">· ● 没有待处理项</span>
      </div>
      <div v-for="(s, si) in cfg.servers" :key="si" class="ext-card" :data-si="si"
           :class="{ 'is-dragging': dragSi === si, 'is-dragover': dragOverSi === si }"
           @dragover="onDragOver($event, si)" @dragleave="onDragLeave($event, si)"
           @drop="onDrop($event, si)">
        <details class="ext-fold ext-fold-card">
          <!-- 🆕 2026-10-01 第四批：**服务卡整卡折叠**（用户：「服务能不能也做到折叠呢」）。
               每张卡都很长（`.ext-grid` + STDIO 高级配置 + 凭据行 + 工具清单 + 能力包区），
               四个服务滚一屏看不完 ⇒ 默认**全部收起**：一眼扫完所有服务、谁有事点谁。
               🔴 折叠态**不引入任何 JS 状态**：「默认收起」就是「不写 `open`」（口径见
               `agent.css` 的 `.ext-fold` 家族注释）。唯一的一次性例外是「新建的卡自动展开」
               （`addServer` 里 `nextTick` 后命令式 `.open = true`，写完即忘、不被读回）。
               ⛔ 别改成 `:open="!s.id"` / 任何绑定 —— 绑定的值一变真，Vue 就摘掉 `open`，
               用户往 ID 框打第一个字时**卡片会当场弹回关闭**（本轮已实测这条推理）。
               ⛔ 也别在卡头放 input / select（点击会连带开合卡片，见下面两颗按钮的 `.prevent`）。 -->
          <summary class="ext-card-title">
            <!-- 🆕 2026-10-01 第三十六批：**挪到卡头最左**（用户：「**我觉得勾选框放在最左侧更合适**」）。
                 它原来是 `.ext-title-actions` 里的第一颗（检测 / 移除的左边）——
                 而它是**这一行的选择框**（「导出选中 / 导出全部」按它算），
                 要落在扫视的起点，⛔ 不是挤在右边那组动作按钮里。
                 ⚠️ 它前面只剩 `<summary>` 自己，⛔ 别在它前面再插任何元素
                 （那样 `.ext-card-title>span:first-child` 那条保险就指向别人了；
                 装置 ③b 按"是不是卡头第一个元素"判，见 step5）。 -->
            <!-- 🆕 第七批：服务级导出勾选框。
                 🔴🔴 2026-10-01 **本行是 bug 修复 —— 别照着旧注释把 `.prevent` 加回来**。
                 这里原来写的是 `@click.prevent.stop`，理由是"`.ext-pick` 长在 `<summary>` 里，
                 而 `<summary>` 的默认动作**不看 target**，少了 `.prevent` 点一下勾选就把整张卡
                 抖开/收起"。**这半句经实测不成立，而 `.prevent` 本身把勾选框弄死了**：
                   · `preventDefault()` 取消的**正是** checkbox 的默认动作（切换 `checked`），
                     连带 `change` **也不触发** ⇒ `toggleSrvPick` 永远不跑、`:checked` 绑的
                     `srvPicked` 永远为空 ⇒ 用户报「**无法勾选**」，而全屏**一句报错都没有**
                     （勾选框看着还在、点下去毫无反应 —— 与"这一屏本来就是只读"长得一样）。
                   · 实测（Chrome 154 无头）：`<summary>` 里一个**裸** checkbox、一个 `<button>`，
                     点击后 `details.open` 始终 `false` —— **点 summary 里的控件不会抖开卡片**。
                     ⇒ `.prevent` 从一开始就是多余的，代价却是一颗点不动的勾选框。
                 ⇒ 与**同文件既有**的能力包勾选框对齐（`:574`，**只有 `@change`、不挂 `@click`**）：
                   那条路在真机上已经跑通，是这一屏的**先例**（⛔ 别为这颗另发明一套）。
                 ⚠️ 勾选键是**服务 id**（⛔ 不是下面能力包那种 `服务:能力包`）。 -->
            <!-- 🔴 🆕 第四十批：`:disabled="!s.id"` —— **这不是顺手加的**。
                 勾选键是 `s.id`，而 `newServer()` 播的 id 是**空串**。没有这道禁用：
                 勾中一张还没填 id 的新卡 ⇒ `srvPicked` 变成 `{''}` ⇒
                 **所有**没 id 的卡**同时显示成已勾**（它们共用一个键），
                 而「导出选中（1）」会带着空串去请求（旧实现里那等于"导出全部"）、
                 「删除选中（1）」会删光**每一张**新卡。屏幕上全是对勾，看不出是它。
                 ⛔ 别改成"点的时候判空串"：那要 `toggleSrvPick` / `exportServers` /
                 `delPicked` 三处同步，迟早漏一处；禁用这颗勾是**一处**的修法。 -->
            <label class="ext-pick" :title="s.id ? '选中它以「导出选中」/「删除选中」'
              : '这张卡还没有 id —— 先填一个并保存，才能被勾选'">
              <input type="checkbox" :checked="srvPicked.has(s.id)" :disabled="!s.id"
                     @change="toggleSrvPick(s.id)">
            </label>
            <!-- 🆕 2026-10-01 用户拍板：**撤掉卡头最左那枚服务图标**（「不需要最左侧图标」）。
                 手柄自带 ⠿ 之后，两个字形挨着反而更花。⚠️ `icons.js` 里那个 `service`
                 ⛔ 别删 —— 它与主仓 `static/js/icons.js` 有"逐字同形"契约。
                 ⚠️ 撤掉后 `.ext-card-title>span:first-child` 这条规则**会落到手柄头上**
                 （把「服务 N」染灰）⇒ 见 `agent.css` 里那条平手靠后取胜的覆盖。
                 🔄 2026-10-01 第三十六批勾选框挪到最左之后，卡头首位是一枚 `<label>`
                 ⇒ 那条规则**一个元素都不匹配**了（两种情形下 `.ext-grip` 表现相同）。 -->
            <!-- 🆕 第九批：**拖拽手柄** —— 全屏唯一能发起拖动的地方。
                 🔴 它必须是个**独立的元素**（⛔ 不是让整张 `.ext-card` 可拖）：卡里全是
                 input，整卡可拖的话"按住选一段 URL"会变成"把整张卡拖走"。
                 🔴 `draggable="true"` 写死（⛔ 不做成 `:draggable`）：这一屏没有"某些卡
                 不许拖"的情形，而多一个响应式绑定就是多一处能漂的地方。
                 ⚠️ 手柄**不挂 `@click.prevent`**：点一下它是"开合这张卡"（`<summary>` 的
                 本分），拖走它才轮到排序 —— 拖动收尾浏览器不发 click，两件事不会互相误触。
                 ⚠️ `:title` 里那句「松手即写入」是本屏的承诺，与卡头那颗「移除」同一口径。
                 🆕 2026-10-01 第十一批：这截文字**降了一档**（15px/600 → 12px 灰，见
                 `agent.css` 的 `.ext-card-title>span.ext-grip`）—— 它是**位置号**，
                 拖一下就会变，不该占着卡头最重的那一档字。⚠️ 降档**不减可拖信号**：
                 ⠿ 字形、`cursor:grab`、悬停变色三样都还在（用户 2026-10-01 报过
                 「我没看到可以支持拖拽」，那一条就是靠这三样解决的）。 -->
            <span class="ext-grip" draggable="true"
                  title="按住拖动可以调整服务顺序（松手即写入，不用再点保存）"
                  @dragstart="onDragStart($event, si)" @dragend="onDragEnd">
              <!-- 🔴 手柄**必须看得出来**（用户 2026-10-01：「怎么支持拖拽啊，我没看到可以支持拖拽啊」）。
                   只有 `cursor:grab` 是不够的 —— 纯文字「服务 1」与副标题长得一样，没有任何可拖的样子。
                   ⠿ 是通用拖拽手柄字形（U+283F），⛔ 不走 `icons.js`（那里的图标有"逐字同形"契约，
                   加一个拖拽图标要动四处色值，为这一处不值得）。
                   ⚠️ 字形**单独一个元素**、类名 ⛔ **不许**含 `ext-grip` 子串（所以叫 `ext-dots`
                   而不是 `ext-grip-i`）：装置是 `els('ext-grip').length === 1`，`hasClass` 走
                   `split(/\s+/).includes` 精确比 token、眼下不会误伤，但一个子串类名会让下一个人
                   以为这里有两处手柄。 -->
              <span class="ext-dots" aria-hidden="true">⠿</span>服务 {{ si + 1 }}
            </span>
            <!-- 🆕 2026-10-01 第十一批：**服务名与传输方式拆成两件**（用户：「服务表头能不能
                 设计一下……http 或 stdio 使用药丸……服务名称字体目前也太小了」）。
                 🔴 **拆的是"一件"不是"两件"**：原来是**一枚** `.ext-dim` 里
                 `{{ s.id }} · {{ isStdio(s) ? … }}` —— 12px 灰、中间一个 `·` 粘着。
                 后果有两层，都不是"不好看"：
                   ① 名字（`s.id`）是**这张卡的身份**（它同时是工具名前缀 `mcp__<id>__…`），
                      却与旁边的说明同字号同色 ⇒ 扫视时先看到的是「服务 N」这个**会变的序号**；
                   ② 传输方式只是半句话，不是一枚能扫的标记。
                 ⇒ 名字升成卡头那一档（15px/600/`--c-text`，等宽体，见 `.ext-card-id`）、
                   传输方式独立成一枚药丸（`.ext-badge.http` / `.ext-badge.stdio`）。
                 ⚠️ `{{ isStdio(s) ? 'stdio' : 'http' }}` 这个**字面插值必须留在 summary 里**：
                 ⑦(i)-4 是拿 `summary` 子树的插值节点判"卡头逐字交代四件事"的
                 （`s.id` / `isStdio(s)` / `s.enabled` / `s.tools.length`），
                 把它挪进一个 helper 函数 ⇒ 那条断言当场红。
                 ⛔ 也别把药丸塞进 `.ext-dim`：⑧ 那类判据是按"按钮的父元素"读那一行的。 -->
            <span class="ext-card-id">{{ s.id || '（未命名）' }}</span>
            <span class="ext-badge" :class="isStdio(s) ? 'stdio' : 'http'"
                  :title="tpTitle(s)">{{ isStdio(s) ? 'stdio' : 'http' }}</span>
            <!-- 🆕 2026-09-30 第二批（状态胶囊，PRD §4.3.2）。四态**全部由回执派生**
                 （`probeMsg` / `probeOk` / `probeStale` / `probeAt`），派生逻辑只在
                 `probeChip` 一处（⛔ 别在模板里写条件）。
                 ⚠️ 🆕 **翻案**（同一天，PRD §8 第 ⑦ 条）：回执由后端记着（进程内 + 时间戳，
                 `mcp_ext/probe_state.py`）⇒ 刷新 / 保存后**还在**（改过连接面则回「未检测」），
                 超过 24 小时降级成中性档「⏱ 上次检测 …」。
                 🆕 第四批它长在 `summary` 上 ⇒ **收起态也看得见**（它本来就是给"一眼扫"用的）。
                 🔄 🆕 **第五批就地翻案**（PRD §6.6）：它从"只能看的回执"变成**点开的落点** ——
                 下面那行 `.ext-msg` 现在只活 10 秒（用户：「提示信息不会过会就消失吗？」），
                 完整原文（成功档那串 STDIO argv 也在里面）改由它点开看。
                 🔴 所以它必须是 `<button>` 且带 `@click.prevent.stop`：
                 `<summary>` 的默认动作**不看 target**，少了 `.prevent` 就是"点胶囊把卡片抖开"
                 （与卡头那两颗按钮同一个坑）。`.ext-pbtn` 只重置 UA 的按钮边框与字体。
                 ⛔ 两种状态都要能点：成功那行的 STDIO argv 在别处**再也看不到**。 -->
            <button class="ext-badge ext-pbtn" :class="probeChip(s).cls"
                    :title="probeChip(s).title"
                    @click.prevent.stop="openMsg(s)">{{ probeChip(s).text }}</button>
            <span class="ext-dim">{{ s.enabled ? '● 启用中' : '○ 未启用' }} · {{ s.tools.length }} 个工具</span>
            <span class="ext-title-actions">
              <!-- 🔴 这三颗在 `summary` 里 ⇒ 必须 `.prevent`（`移除` 那颗同）：`<summary>` 的
                   默认动作**不看 target**，漏了就是「点一下检测，卡片被弹开/收起」。
                   `.stop` 是防御性的（别再往上传）。 -->
              <button class="ext-btn" @click.prevent.stop="probe(s, si)" :disabled="probing[si]">
                <span v-html="Icons.refresh"></span> {{ probing[si] ? '检测中…' : '检测' }}
              </button>
              <!-- 🆕 2026-10-01：这颗现在是**当场写回**的（原来是"只改草稿、等底部保存"，
                   用户报「点了移除，刷新又出现」）⇒ 落库期间禁掉，别让两击落在同一个下标上。 -->
              <button class="ext-btn danger" :class="armed==='srv:'+si?'arm-on':''" :disabled="saving"
                      @click.prevent.stop="delServer(si)"
                      :title="armed==='srv:'+si?'再点一次确认删除':'移除这个外部服务（立即写入，不用再点保存）'">
                <span v-if="armed==='srv:'+si" class="arm-txt">确认删除</span><span v-else><span v-html="Icons.trash"></span> 移除</span>
              </button>
              <!-- 🆕🔄 第六十二批之二：**每张服务卡自己那颗保存按钮**（范围 = 只这一条服务）。
                   🔄 用户看过第一版（它排在这组动作的**第一位**）之后说：
                   「编辑之后，未保存，保存这个按钮是不是可以放在**最右侧**，也就是移除按钮右边」
                   ⇒ 移到**行末最后一位**。🔴 三个理由（不是"随便放放"）：
                     ① 平台那张卡的保存按钮**本来就在标题行最右端**（住 `.ext-title-note` 之后）
                        ⇒ 两颗同一个位置，读法只有一种；
                     ② 这一组是**右锚定**的（`.ext-title-actions{margin-left:auto}`）⇒ 插在**末尾**
                        时它自己贴着行右沿（提交类动作的固定位），插在**开头**时会挤进
                        「检测 / 移除」左边，像"混在中间的一颗"；
                     ③ 提交类主按钮在本屏的落点一贯是容器右端（同 `h2` 那格的「添加外部服务」）。
                   ⚠️ 代价（已量，别当成 bug）：右锚定下插在末尾会把 `检测` / `移除` 整体**左推**
                   约一个按钮宽（~60px）—— "提交贴右沿"要付的就是这笔钱。
                   🔴 用户同时问过「或者暂时先把移除按钮隐藏」—— ⛔ **不采用**：
                     · 本屏纪律是「**禁用而不是消失**」（没 ID 的新卡禁用、`skAdd` 同理）——
                       一个**此刻仍然可用**的动作被藏起来，是界面替用户做主；
                     · `移除` **本身就是一条写路径**（"移除即保存"：整份 PUT 会把草稿一起落库）
                       ⇒ 藏它既保护不了草稿，又让用户在最想删的时候找不到它；
                     · 它有两击武装（`arm-on`）当闸门，误触本来就有二次确认。
                   🔴 必须在 `summary` 里 ⇒ `.prevent.stop`（同上面两颗）。
                   🔴 走 `/servers/{id}` 而不是整份 PUT：这张卡的载荷只带它自己，
                   而整份 PUT 对缺键是**清空**语义 ⇒ 一点保存就把别的服务全删掉（200 绿）。
                   ⛔ 也别改成"先拼齐全量再发" —— 那是"按钮在撒谎"（见模板顶上那段）。
                   ⚠️ 门是 `cardDirty(s, si) || saving`：**这一张**脏了才出现（FR-P0-03），
                   与平台卡那颗同一个形状。
                   🔴 没 ID 的新卡**禁用而不是消失**（同上面 `skAdd` 那条纪律）：路径是
                   `/servers/{id}`，空 id 会打到 `/servers/`（404）⇒ 只能禁用，但旁边
                   必须把原因写出来 —— `title` 换成「先给它一个 ID」，⛔ 不是一句灰按钮
                   扔在那儿让人猜（`saveOne` 里还有同一道守卫，别只靠禁用：禁用只挡鼠标）。 -->
              <button v-if="cardDirty(s, si) || saving" class="ext-btn primary"
                      :disabled="saving || !s.id" @click.prevent.stop="saveOne(si)"
                      :title="!s.id ? '这张卡还没有 ID —— 先给它起个名字再保存'
                                    : '只保存这个外部服务（其他卡上还没保存的改动不动）'">
                <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存' }}
              </button>
            </span>
            <!-- 🔴🔴 **本批的命门**：卡一收起，卡内那条「配置缺失」横幅就看不见了 ⇒
                 这一行是**收起状态下唯一的**信号。少了它，就是「装配 0 个工具、而全屏
                 一句报错都没有」原地复活（正是本屏 2026-09-30 之前的状态）。
                 ① 出现的条件 = 卡内横幅那份条件（🔄 2026-10-01 起**只剩** `packGap(s)`）
                    **原样** + 一层红色守卫，⛔ 别在这里另写一份条件；
                 ② 🔴🔴 **红色档优先**（用户 2026-10-01 拍的第 2 条）：连接失败时卡头
                    **只留那颗 ❌ 胶囊**，⛔ 不再同时挂这条黄线 —— 两件事同时成立时
                    （连不上 + 口径也没配），管理员的下一步只有"先把它连上"。
                    ⚠️ 卡内那条横幅**照旧显示**：那是"展开细看"的地方，信息要给全；
                    卡头这一行才是"一眼扫"的落点，一次只说一件事。
                 ③ 文案只由 `cardWarn(s)` 一处派生，且 ⛔ 不许把 `cardWarn` 放进 v-if
                    （可见性不能由文案函数决定 —— 文案一改，收起态就静默）；
                 ④ `:title` 由 `warnTip(s)` 给**后果**（缺包 = 模型那边是空的、且不报错），
                    ⛔ 不复述"点哪儿展开"（卡片左边本来就有 ▸ 三角）；
                 ⑤ ⛔ 别用 `chat-banner`：它既是块级横幅（塞进 flex 行是灾难），
                    又会被 ⑦(h) 当成"卡内那条横幅"取到（当场变 2 条）。
                 🪦 **退役（2026-10-01）**：这里的条件原来还有"口径没声明"那一半
                 （`missingEgress(s).length || packGap(s)`）。口径不再是准入条件之后，
                 `missingEgress` 永远回空表 ⇒ 那一半是**结构上不可达**的死码，已删。
                 ⛔ 别加回来：它今天只会让这一行**永远不出现**（`[] .length || packGap(s)`
                 里左半边恒假、右半边才是真判据 —— 留着只会让下一个读代码的人算错）。 -->
            <span v-if="packGap(s) && !srvFailed(s)"
                  class="ext-card-warn" :title="warnTip(s)">
              ⚠️ 配置缺失：{{ cardWarn(s) }}
            </span>
          </summary>
          <div class="ext-fold-in">

            <div class="ext-grid">
              <div class="ext-field">
                <label>服务 ID（小写字母/数字/下划线，用作工具名前缀）</label>
                <input v-model="s.id" placeholder="如 legal">
              </div>
              <div class="ext-field">
                <!-- 🆕 2026-09-30：传输方式。默认 http（与后端"缺键 ⇒ http"同口径）。
                     改这一格会**换掉下面整组连接字段**（地址 ⇄ 启动命令），
                     所以放在最靠前的位置，别让人填了半天才发现选错了。 -->
                <label>传输方式</label>
                <select v-model="s.transport">
                  <option value="http">HTTP（Streamable HTTP 端点）</option>
                  <option value="stdio">STDIO（在本平台服务器上起子进程）</option>
                </select>
              </div>
              <div v-if="!isStdio(s)" class="ext-field ext-span2">
                <label>地址（MCP Streamable HTTP 端点）</label>
                <input v-model="s.url" placeholder="https://mcp.example.com/mcp">
              </div>
            </div>

            <template v-if="isStdio(s)">
              <div class="ext-grid">
                <div class="ext-field">
                  <label>启动命令（解释器名或绝对路径）</label>
                  <input v-model="s.command" placeholder="npx">
                </div>
                <div class="ext-field ext-span2">
                  <label>参数（<strong>每行一个</strong>，不经 shell，一个参数一行）</label>
                  <textarea v-model="s.args" rows="3" class="mono"
                            placeholder="-y&#10;@modelcontextprotocol/server-everything"></textarea>
                </div>
              </div>
              <!-- 🔴 这条警告**必须留在界面上**：本能力让平台在服务器上跑第三方代码，
                   而"起子进程"这件事在表单上看起来和填一个网址没区别。

                   🆕 2026-09-30 收纳批**就地降级**（用户拍板「可以的」，PRD §8.1）：
                   钉在这里的**理由一个字没变**，变的是**哪一行是承重的** ——
                   「会在**本平台服务器上**跑第三方代码」这一句常显（它就是上面那条理由本身），
                   而操作细节（`ps` 可见、别把凭据写进参数）与 `cwd` 一起折进【高级配置】。
                   ⇒ 留下来的这一行**只许是结论**：⛔ 别把"请只接入你信任的包"也搬走，
                   它是管理员在按「检测」之前唯一需要做的判断。 -->
              <div class="ext-note" style="margin:4px 0 8px;padding-left:0">
                ⚠️ STDIO = 在<strong>本平台服务器上</strong>启动一个本地子进程，以
                <code>octoever</code> 用户身份在容器内运行<strong>任意代码</strong>。
                请只接入<strong>你信任的包</strong>。
              </div>
            </template>

            <!-- 🆕 2026-09-30 收纳批（PRD §4.3.5）：【高级配置】默认收起。
                 🔴 **只有 STDIO 渲染它** —— HTTP 侧该收的两样按 PRD §3 的定稿**留在基础区**
                 （凭据行是功能必需：折起来会出现"保存成功却连不上、且看不出为什么"），
                 于是 HTTP 那一档会是一个**空面板**；一个点开什么都没有的折叠比不折更糟。
                 ⚠️ PRD §3 线框里那句 "HTTP：请求头说明…" 是初稿遗留，第 1 批按定稿实施
                 （已在 `docs/archive/ext-view-ui-refactor-prd.md` §6 记一笔）。 -->
            <details v-if="isStdio(s)" class="ext-fold">
              <summary>高级配置（工作目录 · 子进程权限说明）</summary>
              <div class="ext-fold-in">
                <div class="ext-field">
                  <label>工作目录（可选，留空 = 平台默认）</label>
                  <input v-model="s.cwd" placeholder="/app/data/my-mcp">
                </div>
                <div class="ext-note" style="margin-top:6px;padding-left:0">
                  以 npx / uvx / python 启动的第三方包会以 <code>octoever</code> 用户身份
                  在容器内运行<strong>任意代码</strong>；平台只保证子进程<strong>看不到平台凭据</strong>
                  （环境变量已按白名单裁剪）。凭据放<strong>环境变量</strong>里，
                  <strong>不要写在参数里</strong> ——
                  参数在宿主机的 <code>ps</code> 里对任何用户都可见。
                </div>
              </div>
            </details>

            <div class="ext-inline" style="margin:6px 0">
              <label class="ext-toggle"><input type="checkbox" v-model="s.enabled"><span></span></label>
              <span class="ext-dim">{{ s.enabled ? '启用该服务' : '停用该服务' }}</span>
              <span v-if="s.credentials_set" class="ext-badge"><span v-html="Icons.shield"></span> 已存凭据</span>
            </div>

            <!-- 🆕 凭据行编辑器：http 编 `headers`、stdio 编 `env` —— **同一套标记**（`credRows`）。
                 两者在后端是同一份实现（`_decrypt_secret_map` + `merge_headers`），
                 所以界面也不该长出两套长得不一样的编辑器。 -->
            <div class="ext-field">
              <!-- 🔴 2026-10-01（用户：「为啥删除只是里面加一点删除线，而不是直接删掉呢」）：
                   点行尾那颗**当场写库**，⛔ 不再等底部的「保存全部更改」。
                   为什么原来只能划一道删除线 —— 本屏只有**一条写路径**（整份 PUT，`save()`），
                   而后端 `merge_headers` 的合并表是「**键缺席 / 空串 / 掩码 ⇒ 保留原值**，
                   只有显式 `null` 才删」⇒ 光把这一行从数组里摘掉，协议上等于"没提这个键"
                   = **保留**（屏上看着删了，保存后它原样回来）。所以删除必须真的发一发写请求。
                   🔴 而在那一发回来**之前**，行还得占着位（`delServer` 那条纪律：**成功才从画面上
                   拿掉**，⛔ 别反过来先摘掉 —— 那就退回"屏幕上没了、库里还在"，正是用户报过的那个
                   现象）。⇒ 这段窗口里它显示成**红色的「删除中…」**，落地后自己消失。
                   🔴🔴 2026-10-01 翻案（用户：「不能单击删除啊，**所有的删除按钮都需要武装**，
                   也就是二次点击才能删」）：这一颗原来是**单击即删**，本屏唯一一颗不武装的删除键。
                   现在走 `useArmConfirm`（与卡上「移除」、能力包那颗删除同一个 `src/lib/arm.js`）
                   ⇒ 首击只点亮、二击才发那一发 PUT。⛔ 别退回单击：本屏的删除**全都是**
                   现金操作（整份 PUT 一落库就撤不回来），"少点一次"换不来任何东西。
                   🔄 2026-10-01（第五十五批，用户：「删除按键的 hover 颜色至少是红色吧，
                   **调度里面所有的删除按钮都是**」）：这颗从 `danger-solid`（常驻红实心）
                   改回 `.ext-btn.danger`，与「调度」那几颗 `.tk-btn.danger` 以及本屏另三颗
                   删除键**同款**。
                   🔴 好处是**红实心从此只有一种意思：已武装**（`.arm-on`）——
                   常驻实心的时候，"首击"那一下只有字变了，看不出来武装了。
                   🔄 2026-10-01（第五十六批，用户：「删除按钮**初始状态不要有颜色**，
                   hover 时再显示红色」）：`.ext-btn.danger` 的**静止态也去掉了** ⇒
                   这颗平时与旁边那颗普通按钮**长得一模一样**（灰空心），红只在**悬停**
                   那一下出现，加上武装后的红实心。
                   ⚠️ 于是这一颗的"看得见"就只剩两条线索：**悬停变红** + **首击变字**，
                   两样都在（脚本里 (i)-7d 与 (g) 各钉一半）；⛔ 别只留其一。 -->
              <label>{{ credName(s) }}（凭据）：已保存的值回显为 ****，<strong>留空 = 保留原值</strong>；点行尾按钮<strong>两击删除</strong>（第二击即刻写库，不等保存）</label>
              <div v-for="(h, hi) in credRows(s)" :key="hi" class="ext-hrow" :class="{ del: h.del }">
                <input v-model="h.k" :disabled="h.del" :placeholder="isStdio(s) ? 'API_KEY' : 'Authorization'" style="width:190px">
                <input v-model="h.v" :disabled="h.del" :placeholder="isStdio(s) ? 'sk-...（留空保留原值）' : 'Bearer ...（留空保留原值）'"
                       style="flex:1;min-width:120px">
                <!-- 🔴 三个态**按优先级**排：删除中（`h.del`，那一发还没回来）> 武装态（`armed`）
                     > 静止态。⛔ 别把「删除中…」并进武装那支 —— 那时 `press()` 已经撤防了
                     （二击返回 true 时 `arm.js` 自己清 `armed`），并进去的话行在删的路上会
                     先闪回垃圾桶图标，看着像"我刚才那一下没生效"。 -->
                <button class="ext-btn danger" :class="armed === credKey(si, hi) ? 'arm-on' : ''"
                        @click="delCred(s, hi, si)" :disabled="saving"
                        :title="h.del ? '正在删除这一项…'
                              : (armed === credKey(si, hi) ? '再点一次确认删除'
                                 : '删掉这一项（点两次；第二击会立刻写进库里，⛔ 不等底部的保存按钮）')">
                  <span v-if="h.del" class="arm-txt">删除中…</span>
                  <span v-else-if="armed === credKey(si, hi)" class="arm-txt">确认删除</span>
                  <span v-else v-html="Icons.trash"></span>
                </button>
              </div>
              <button class="ext-btn" @click="addCred(s)" style="margin-top:2px">
                + {{ credName(s) }}
              </button>
            </div>

            <div v-if="s.tools.length" style="margin-top:10px">
              <!-- 🔴 **缺哪一条就说哪一条**（这个横幅存在的全部理由：装配其实有**两道**闸门，
                   而本屏过去只讲了第一道 ⇒ 管理员把①②做全了、模型那边却是空的，且**不报错**）。
                   判据只用本屏已有的数据（⛔ 不动 API）。
                   ⚠️ 判据收在 `packGap` 里 —— 模板里不另写一遍条件。
                   🪦 **退役（2026-10-01 口径反转）**：这一段原来有**两行** —— 上面那行点名
                   "哪几个工具勾了启用却没声明数据出境口径"。口径不再是准入条件之后，
                   `missingEgress(s)` **永远回空表** ⇒ 那一行与包着它的 `v-if` 都是不可达的死码，
                   已删；外层条件也从 `missingEgress(s).length || packGap(s)` 收成 `packGap(s)`。
                   ⛔ **别把它加回来**（理由见 `missingEgress` 的墓志）：加回来 = 屏上开始报告
                   一件**不影响装配**的事，管理员照着修完发现毫无变化。
                   🔴🔴 **⛔ 不许挪进下面的折叠面板**（2026-09-30 第三批的命门）：把它折起来
                   = 退回本批之前的状态 —— 装配 0 个工具、而全屏一句报错都没有。 -->
              <div v-if="packGap(s)" class="chat-banner warn" style="margin:0 0 6px">
                <div>{{ packGap(s) }}</div>
                <div v-if="draftableTools(s).length" style="margin-top:6px">
                  <button class="ext-btn" @click="draftPacks(s)"
                          :title="'按工具名各建一个同名的能力包（装配名与后端合成时一致）。草稿默认【启用】，说明与入参规矩留空 —— 请到下面的能力包列表里补充，或把不想要的停用。保存后才生效'">
                    <span v-html="Icons.plus"></span> 为这 {{ draftableTools(s).length }} 个可用工具各建一个能力包
                  </button>
                </div>
              </div>
              <!-- 🆕 2026-09-30 第二批（说明搬迁）→ 🔄 同日晚 第三批（工具清单折叠，PRD §4.4）：
                   第二批把七行常驻灰字收成**一行结论 + ⓘ 浮层**；第三批把**工具行区**折进面板，
                   于是这一行搬到了 `<summary>` 上（**短版**，收起也看得见），**面板首行留原文逐字**。
                   🔴 留下的仍是**结论**：三件事 = "我该做什么"。⛔ 搬走的不是"少说一句"，
                   而是**依据**（为什么要三件、只读性算什么）—— 管理员照着这一行就能把装配做对。
                   ⚠️ 它与上面那条**条件**告警横幅是两回事（PRD §1①）：那条只在真缺条件时出现、
                   且**必须常显**（它点名哪个工具缺哪一条，是"模型什么都看不到"的唯一信号）；
                   这一行是**恒在的说明书** —— 所以只能挂在 `<summary>` 上（收起也看得见），
                   ⛔ 不能跟着行区一起收进 `ext-fold-in`。 -->
              <details class="ext-fold ext-fold-tools">
                <!-- 🔴 `ext-fold-tools` 是**独占** class，且是**唯一**新增的字面量：
                     `step5` 的 ④ 按它判"改了源码忘了 `npm run build`"（旧产物里没有任何
                     `ext-fold-tools`）。⚠️ class 必须挂在 `<details>` **自己**身上 —— CSS 是
                     `.ext-fold>summary` 四条**子选择器**，中间套一层 wrapper 就静默不匹配
                     （三角消失、点不开，而 build 与其它断言全绿）。 -->
                <summary>
                  工具清单（{{ s.tools.length }} 个）
                  <span class="ext-dim" style="flex:1;min-width:0">需同时满足：① 勾选启用 ② 有一个启用中的能力包 · 数据出境口径默认「含业务数据」，可按工具改</span>
                  <!-- 🔴 `.prevent` 是**承重**的：`<summary>` 里的按钮，不 `preventDefault`
                       就等于点「查看规则」时把面板一起开合（浮层照开，但行区被抖开）。
                       ⚠️ `.prevent` **不会**挡住 `rulesOpen = true`（那是我们自己的处理函数）；
                       `.stop` 只是双保险，⛔ 别把它当成承重的那一半。 -->
                  <button class="ext-btn" style="flex:none" @click.prevent.stop="rulesOpen = true">ⓘ 查看装配完整规则</button>
                </summary>
                <div class="ext-fold-in">
                  <!-- 🔴 原文逐字（🔄 2026-10-01 起含**两个** `<strong>`，原为三个）：
                       短版在 `<summary>` 上，**这里一个字节没删**。
                       ⚠️ 所以本句的第二件事与标题行上那句**逐字不同**（这里多「这个工具」「有」
                       两个词）—— `M37` 与 `M51` 两条变异各锚一份，⛔ 别把两句抄成一模一样
                       （那样两条锚点会都变成 2 次命中，`mutate.js` 直接拒收）。
                       🔴 **句末那句中性说明是刻意留的**：它把「数据出境口径」四个字**留在了
                       这一行里**，于是 `step5` 的 ⑦ 那条"首行必须含四个词"的锚**不用改**
                       （口径已不是闸门，但它是本行的一个字段，说明里得提到它 —— ⛔ 别删）。 -->
                  <div class="ext-dim" style="margin-bottom:4px">
                    🔴 需要同时满足：① 本行<strong>勾选启用</strong>、② 这个工具有<strong>一个启用中的能力包</strong>
                    —— 平台才会把它装配给模型。数据出境口径默认「含业务数据」，可按本行改。
                  </div>
                  <div v-for="(t, ti) in s.tools" :key="ti" class="ext-tool">
                    <label class="ext-toggle" :title="'启用工具 ' + t.name">
                      <input type="checkbox" v-model="t.enabled"><span></span>
                    </label>
                    <input v-model="t.name" placeholder="工具名" class="mono" style="width:170px">
                    <!-- 🔴 这一格**必须有可见标签**：它过去是一个裸「（未表态，不装配）」的下拉，
                         管理员在屏上找不到"数据出境口径"这七个字，于是根本不知道要表态。
                         ⚠️ 标签是 `.ext-dim` 的 span、不是 `<label>`：`.ext-tool` 是 gap 布局的
                         flex 行，多一个 inline 项不影响别的格子（⛔ 不改 CSS 文件）。
                         🔄 **2026-10-01**：`<option value="">（未表态，不装配）</option>` 撤了
                         —— 它代表的那道闸门已退役（见 `loader._tool_blockers` 的墓志），
                         留着就是一个**选不得的空档**（选了它反而把已填的这一格清空）。
                         ⛔ 别加回来，也⛔ 别加任何 `value=""` 的档。
                         🔴 `business` **必须排在最前**：它同时是 `DEFAULT_EGRESS`，原生
                         `<select>` 在 `value` 对不上任何 `<option>` 时会**渲染成空白**
                         （不是渲染成第一项）—— 排第一保证"开箱即含业务数据"看得见。
                         ⚠️ 但那**不是**兜底手段（空串照样渲染空白）⇒ 兜底在 `fromApi` /
                         `docSig`，见那两处的注释。 -->
                    <span class="ext-dim">数据出境口径</span>
                    <select v-model="t.data_egress" style="width:190px"
                            title="这个工具的入参会不会被发到平台之外。这是**声明**（默认「含业务数据」），不影响装配">
                      <option value="business">含业务数据</option>
                      <option value="none">不含业务数据</option>
                    </select>
                    <input v-model="t.url_fields" placeholder="URL 类入参字段名（逗号分隔）" style="flex:1;min-width:150px">
                    <!-- 🆕 2026-09-29 搬家反转：能力包的定义面搬回**本屏**（表单就在下面弹），
                         ⛔ 不再是跨屏跳转 —— 于是 `app.pendingNewSkill`（store）与
                         `newSkillFor()` 一起拆掉了。
                         ⚠️ `t.name` 非空：空名的行是"刚点开还没填"，点它只会预填一个空工具名。
                         ⚠️ 这里**不再**有 `v-if="app.moduleOn"`：那条件是"跨屏跳过去"时代的产物
                         （模块关掉时目的地那屏不存在），本屏自己就是目的地。 -->
                    <button v-if="t.name" class="ext-btn" style="margin-left:auto"
                            :disabled="s.skills === null"
                            :title="newPackHint(s, t.name)"
                            @click="newSkill(s.id, t.name)">
                      <span v-html="Icons.plus"></span> 新建能力包
                    </button>
                    <!-- 🔴 2026-10-08（用户：「**不要出现 ✅ 这个 icon，要么就换成绿色圆心**」）：
                         记号与文案拆成两个节点 —— 只有记号上色。`toolReasons` 的契约仍是
                         「一句人话」、记号就在那句开头（由 `probe()` 一处产出），这里只是把它
                         切出来单独染绿；整行染色会把后面「未声明只读性」这类**中性尾巴**也染绿。 -->
                    <span v-if="s.toolReasons[t.name]" class="ext-reason"><b class="ext-rdot" :class="{ ok: reasonDot(s.toolReasons[t.name]) === '●' }">{{ reasonDot(s.toolReasons[t.name]) }}</b>{{ reasonRest(s.toolReasons[t.name]) }}</span>
                    <!-- 🆕 2026-10-01（第五十九批）：工具行的删除键。用户报
                         「我看添加请求头一切都很正常……可以正常删除。但是为啥工具清单，我点击手工添加，
                          新增行为啥没有删除按钮」—— 这一行**从 v0.115.0 起就没有删除键**
                         （`cae25849` 加「+ 手工添加工具」时没配"删"，全文件 `s.tools` **零处 `splice`**）。
                         唯一一条暗路是「把工具名清空再保存」（`toolsOf()` 丢弃空名行），
                         而屏幕上**没有任何一处**说过这件事。
                         🔴 它长得像凭据行那颗，**语义却不同**，所以生效方式也不同 ——
                         见 `delTool()` 的头注释（凭据的"空值"= 保留原值 ⇒ 那行只能即改即存；
                         工具没有这层保留 ⇒ 这一颗走本地草稿，与同行的启用/口径/`url_fields`
                         **同一个时机**，随这张卡右上角那颗「保存」生效）。
                         ⚠️ 落点在 `.ext-reason` **之后**（行尾，与第 57 批「删改钉行尾」同一条纪律）、
                         `.ext-note` 之前 —— 后者是 `flex-basis:100%` 的整行提示，必须留在最后一行。
                         ⛔ 别给它加 `margin-left:auto`：那会与「新建能力包」那颗**平分**剩余空间，
                         把它从行尾推到行中间。 -->
                    <button class="ext-btn danger" :class="armed === toolKey(si, ti) ? 'arm-on' : ''"
                            :title="toolDelHint(s, t)"
                            @click="delTool(s, ti, si)">
                      <span v-if="armed === toolKey(si, ti)" class="arm-txt">确认删除</span>
                      <span v-else v-html="Icons.trash"></span>
                    </button>
                    <div v-if="s.toolNotes[t.name]" class="ext-note">{{ s.toolNotes[t.name] }}</div>
                  </div>
                  <!-- 🔴 添加入口也在折叠里：它属于"行区"（PRD §4.4.1），⛔ 别留在面板外
                       —— 留一个孤零零的按钮在收起的面板下面，看着像另一个东西。 -->
                  <!-- ⚠️ 新行的 `data_egress` 播种 `DEFAULT_EGRESS`（⛔ 不是 `''`）：空串在
                       下拉里渲染成**空白**（原生 `<select>` 的 `value` 对不上任何 `<option>`
                       就是空白），而新行本来就该是"含业务数据"那一档。 -->
                  <button class="ext-btn" @click="s.tools.push({ name: '', enabled: false, data_egress: DEFAULT_EGRESS, url_fields: '' })"
                          style="margin-top:6px">+ 手工添加工具</button>
                </div>
              </details>
            </div>
            <div v-else class="ext-dim" style="margin-top:10px">
              还没有工具清单 —— 填好地址后点「检测」，本平台会连一次并列出对方提供的工具。
            </div>


            <!-- ── 能力包（🆕 2026-09-29 搬回本屏）──────────────────────────────
                 用户：「开关也不该是这里开启啊……何况我们还有单独的外部能力tab页，这里可以进行
                 是否启用的选择，然后当前的可用能力只用于呈现展示而已啊」
                 ⇒ 能力包的**建 / 改 / 删 / 启停 / 导入导出**全在这一屏；「可用能力」屏回归**只读**。

                 🔴 这次反转**记在案**（判据文件 `checks/step5_struct_check.js` 的头注释里也有一份）：
                 2026-09-24 那次搬走的理由（本屏答"连不连得上"、能力包答"模型看得见什么"；
                 一份配置两个编辑入口 ⇒ 谁最后保存谁赢）**本身没错**，它只是被
                 "「可用能力」要名副其实"这条更重的理由压过去了。
                 ⛔ 所以下一次读到「本屏不许有包面」这类注释时：那是**已作废**的旧判据。

                 🔴 **整屏只有一个保存按钮**（🆕 第八批起在**标题行右侧**，只在 dirty 时出现），能力包行上的
                 开关 / 删除都只改**本地草稿**，不各自发请求 ⇒
                 从根上不存在"两个入口谁最后写谁赢"。
                 🆕 2026-10-01 一个例外：**服务卡**上的「移除」是**当场写回**的
                 （用户报「点了移除、刷新又出现」—— 草稿模型在"这一张卡从画面上消失了"
                 这件事上给不出任何反馈）。它走 `save()` 同一份载荷 ⇒ **写路径仍然只有一条**，
                 多的只是**触发点**。 -->
            <div style="margin-top:10px">
              <div class="ext-sk-hd">
                <span>
                  能力包 —— 把某个远端工具封装成<strong>模型可见</strong>的工具
                  （说明 / 入参规矩 / 结果收尾 / 需确认 / 可重放）。
                  🔴 一个远端工具**没有**任何能力包 ⇒ 它**不会被装配**。
                </span>
                <!-- 服务块抬头这一个**不预填**工具名：一个服务可以有多个工具。 -->
                <!-- 🔴 `:disabled="s.skills === null"`：**读不到**那份清单时不许建包 ——
                     新包要写进 `s.skills`，而一个"读不到"的位置上凭空造一个**只含新包**的
                     数组发出去，后端的"整份替换"会把库里那些看不见的包**全部删掉**，提示还是绿的。 -->
                <button class="ext-btn" style="margin-left:auto"
                        :disabled="s.skills === null"
                        :title="s.skills === null ? '没读到这个服务的能力包清单，现在建包会误删它们'
                                                  : '给这个服务下的某个远端工具新建能力包'"
                        @click="newSkill(s.id, '')">
                  <span v-html="Icons.plus"></span> 新建能力包
                </button>
              </div>

              <!-- 🔴 **三态，⛔ 不许压成两态**：`null` = 这次**没读到**（后端没下发这个键）。
                   把它渲染成"这个服务没有能力包"是**假结论** —— 管理员据此会以为
                   "包都没了"而重配一遍；更致命的是保存时若把 `null` 当"空"发出去，
                   后端的"整份替换"语义会把库里那些**真包全部删掉**，而提示是绿的。
                   ⇒ 这一支只解释、不渲染清单，且**不碰** `s.skills`（保持 `null` 原样发回 ⇒ 后端保留）。 -->
              <div v-if="s.skills === null" class="chat-banner warn" style="margin:0 0 6px">
                ⚠️ <strong>没有读到这个服务的能力包清单</strong>（后端这次没下发 <code>skills</code>）。
                保存<strong>不会</strong>动它们（原样保留），但本屏现在<strong>改不了</strong>它们 ——
                刷新页面或确认后端已升级后重试。
              </div>
              <template v-else>
                <div v-if="!s.skills.length" class="ext-dim">
                  这个服务还没有能力包 —— 裸工具<strong>不会</strong>被装配给模型（有意的：远端新增工具
                  不会自动变成可调工具）。可以用<strong>上面工具清单那条提示里的批量按钮</strong>一次建齐，
                  也可以逐行用「新建能力包」。
                </div>
                <div v-else>
                  <div v-if="dupHint(s)" class="ext-dim" style="margin-bottom:4px">{{ dupHint(s) }}</div>
                  <div v-for="sk in s.skills" :key="sk.id" class="ext-sk-row">
                    <!-- 🆕 第五十七批（2026-10-01）：**开关独占行首**，两颗动作键钉在行尾。
                         用户原话：「我觉得工具清单里面的编辑、删除按钮放在所在行的最右侧会不会
                         更好，只有开关按钮放在左侧」（经确认，指的就是**这一行**）。
                         🔴 真身是**折行**，不是"顺序不好看"：这一行是 `flex-wrap:wrap`，内容在
                         窄屏一定会折（实测 1440 不折、1200 就折）—— 折行之后那两颗键连同前一项
                         落到**下一行行首**，右边空出几百 px。用户读到的就是"按钮不在最右边"。
                         ⇒ 只调 DOM 顺序不够，`agent.css` 里
                         `.ext-sk-row > .ext-btn:first-of-type{margin-left:auto}` 那句才是钉住它的
                         东西（为什么是这么写的，看那条规则的注释）。
                         ⚠️ 开关留在行首还有一层：它是这一行**唯一**的"状态"控件，
                         四行扫下来眼睛有落点。
                         🔴 `.ext-toggle input:checked+span` 是**相邻**兄弟选择器 ⇒ span 必须紧跟
                         input（写反了一条都不匹配，而 build 全绿、症状是"开关点了没反应"）。
                         只改草稿，不发请求 —— 写库由这张卡右上角那颗「保存」一次性完成。 -->
                    <label class="ext-toggle" :title="sk.enabled ? '停用这个能力包' : '启用这个能力包'">
                      <input type="checkbox" v-model="sk.enabled"><span></span>
                    </label>
                    <!-- 🔄 2026-10-01（第三十七批）：这一格原来是一颗**导出勾选**方框
                         （配套「能力包 · 导出 / 导入」那节的「导出选中」）。
                         那一节整条撤下 ⇒ 勾选框的**唯一消费者没了** —— 留着就是一颗
                         点了没反应、也说不清干嘛的死控件 ⇒ 一起删。
                         ⛔ 别再加回来：没有任何按钮读它，而
                         `checks/step5_struct_check.js` 有一条负断言按"这一行的**首个**
                         元素是不是它"判 —— 第五十七批之后那个位置是开关，所以插在哪儿都
                         过不去（这一格现在是**名字紧随开关之后**，`span.ext-sk-id`）。 -->
                    <span class="ext-sk-id mono">{{ sk.id }}</span>
                    <span class="ext-sk-name">{{ sk.name || '（没写显示名）' }}</span>
                    <span class="ext-sk-hint">
                      <!-- 🔴 批 15：后端下发的这两个键都是**数组**（一个能力包一个工具 → N 个）。
                           ⛔ 写成 `sk.tool` / `sk.tool_name` 的症状是**静默的** ——
                           取到 `undefined`、被 `|| []` / `|| '（…）'` 兜住 ⇒ 这一格
                           看起来只是"没填"，而它恰恰是这一屏的**排障入口**。 -->
                      → {{ (sk.tools || []).join('、') }} ·
                      <!-- 🔴 **装配名由后端下发**（`config_for_api` 的 `tool_names`），⛔ 前端绝不
                           自己拼 `mcp__<服务id>__<包id>__<工具>`：这名字**不可反解**，拼错了
                           没有任何红灯，症状是"模型叫不出这个名字"而屏上看着一切正常。
                           ⇒ 这一格正是管理面该回答的那个问题：「它装上去之后叫什么」。 -->
                      装配名 <code>{{ (sk.tool_names || []).join('、') || '（后端没下发装配名）' }}</code>
                    </span>
                    <span class="ext-sk-flags">
                      <span v-if="sk.needs_approval" class="ext-badge warn">需确认</span>
                      <span v-if="sk.replayable" class="ext-badge">可重放</span>
                      <span v-if="hasRules(sk)" class="ext-badge">规矩</span>
                      <span v-if="hasPost(sk)" class="ext-badge">收尾</span>
                      <!-- 「我的能力包怎么不见了」——远端把这个工具下架了，只有这一屏能自助查到。 -->
                      <span v-if="isOrphan(s.id, sk.id)" class="ext-badge warn" title="远端已没有这个工具了">孤儿</span>
                    </span>
                    <!-- 🔄 2026-10-01（第五十四批，**范围订正**）：这一行两颗图标按钮**回到空心**。
                         用户原话：「不对，对应能力的编辑与删除按钮不需要填充颜色」。
                         🔴⛔ **这不是推翻"要填色"本身** —— 第五十二批那句「不然根本看不出来有
                         对应按钮」说的是**凭据行尾**那颗：它孤零零坐在一排输入框右边，空心时
                         确实看不出是个按钮（那颗**仍然**填红，见 `delCred` 那颗）。而这两颗两旁
                         就是徽标 / 开关 / 文字，本来就在 ⇒ 填色只是把这一行弄花。
                         🔴 **更要紧的一条：红实心在本屏只有一个意思 —— 已武装**（`.arm-on`）。
                         删除那颗首击才变红实心 + 「确认删除」；常驻填色之后，这个唯一的
                         状态变化就读不出来了（第五十三批刚把武装补齐）。
                         ⚠️ 若哪天真要给这一行加色，先想清楚武装态拿什么区分。
                         🔄 2026-10-01（第五十五批）：「**删除**」那颗补上 `danger`。
                         用户原话：「删除按键的 hover 颜色至少是红色吧，**调度里面所有的
                         删除按钮都是**」（`.tk-btn.danger`）。⛔ 少了这个类，它悬停会跟
                         普通按钮一样变**主色蓝** —— 一颗删除键悬停泛蓝，是本屏最不该有的样子。
                         「编辑」那颗**不加**（它不是危险动作）。
                         ⚠️ 这正是 `agent.css` 第四十四批那段注释里写的「本模块另两颗危险按钮
                         （卡上「移除」、**能力包删除**）用的是同一个类 ⇒ 一起受益」——
                         第五十二批把它换掉了，这一批补回来。
                         🔄 2026-10-01（第五十六批）：`.danger` 的**静止色整条撤掉**（用户：
                         「删除按钮**初始状态不要有颜色**，hover 时再显示红色」）⇒ 这一行
                         现在**三颗字母/图标控件在静止时都是同一副灰空心**，唯一的红是
                         **悬停**（这颗与「编辑」就此分了家：指到删除上变红、指到编辑上变蓝）。
                         ⚠️ 与上面第五十四批那句"红实心只有一个意思"合起来读：本屏的红现在
                         **只剩两个来源 —— 悬停、已武装**；⛔ 别再加第三处。
                         🔄 2026-10-01（第五十七批）：这两颗**搬到行尾**（这一行现在是
                         开关在**最前**、这两颗在**最后**，中间依次是名字 / 装配名 / 徽标）。
                         ⚠️ 位置本身不写在这里，钉它的是 `agent.css` 那条
                         `.ext-sk-row > .ext-btn:first-of-type{margin-left:auto}`。 -->
                    <button class="ext-btn" @click="editSkill(s.id, sk)" title="编辑这个能力包">
                      <span v-html="Icons.edit"></span>
                    </button>
                    <button class="ext-btn danger" :class="armed === 'skill:' + s.id + ':' + sk.id ? 'arm-on' : ''"
                            @click="delSkill(s.id, sk)"
                            :title="armed === 'skill:' + s.id + ':' + sk.id ? '再点一次确认删除' : '删掉这个能力包（保存后生效）'">
                      <span v-if="armed === 'skill:' + s.id + ':' + sk.id" class="arm-txt">确认删除</span><span v-else v-html="Icons.trash"></span>
                    </button>
                  </div>
                </div>
              </template>
            </div>
          </div>
        </details>
        <!-- 🆕 第五批：**这一行只活 10 秒**（用户：「提示信息不会过会就消失吗？我看目前
             也是持久的，这不对」）。`v-if` 的两个条件是**两件事**，⛔ 别合成一个：
             · `s.probeMsg` = **回执在不在**（后端记着、刷新还在、`probeChip` 三态靠它）；
             · `s.flash`    = **现在要不要显示这一行**（`flashMsg` 开门、10 秒后自己关）。
             少了后半截 ⇒ 又变回"永久"（用户报的就是这个）。
             🔄 **就地翻案**（PRD §1④ / §6.6）：它以前是"失败原文的**唯一**落点"，现在
             **落点搬到卡头那颗胶囊**（点开是浮层，可选中复制，且**成功档也带 STDIO argv**）。
             ⛔ 所以别再把"排错的唯一出口"这句话挂在它身上 —— 它十秒就走。
             ⚠️ 它仍在 `</details>` **之后**（第四批挪出来的，⛔ 别挪回卡内）：收起态也看得见，
             而排错那一刻本来就不该再点一次展开。 -->

        <div v-if="s.probeMsg && s.flash" class="ext-msg" :class="s.probeOk ? 'ok' : 'err'">{{ s.probeMsg }}</div>
      </div>
      </div><!-- /.ext-srv-box -->

      <!-- 🆕 第八批：这一格 `.ext-actions`（「添加外部服务」+「保存外部工具配置」）**整个上移到
           `h2` 右侧**（FR-P0-02：主操作要在任何滚动位置都能按页面结构预期找到）。
           🔴 这里**不再补一颗同样的按钮** —— 两颗保存按钮＝本屏又长出第二个入口，
           而"一份草稿只有一个保存口"是这一屏自 2026-09-29 起的承重纪律（见能力包那段注释）。
           ⚠️ `save()` 的**语义没变**（整份 PUT），变的只是它在屏上的位置。 -->
      <div v-if="msg" class="ext-msg" :class="msgOk ? 'ok' : 'err'">{{ msg }}</div>

      <!-- ── 🆕 第七批：**服务级**导出 / 导入（设备迁移通道）—— 判决结果 ──────────
           🔴 起于用户原话「服务是不是直接导入导出，这样方便迁移」—— 搬设备时先要的是
           **服务**（地址 / 启动命令 / 工具开关 / 数据出境口径 / 能力包）。
           ⚠️ **不含凭据** —— 文件里只带一份"这个服务有哪几个凭据要补"的清单。
           🔄 **2026-10-01（第三十七批）**：原先它下面还有一节「能力包 · 导出 / 导入」，
           两节长得几乎一样 ⇒ 已整条撤下（界面 + 后端 + 审计分类）。理由：这一节导出的
           文件**本来就带着每个服务的 `skills`** ⇒ 迁移用途被完全覆盖。⛔ 别加回来。
           🔄 🆕 **第四十批**：它的**动作**（导出 / 删除 / 导入）搬进了服务区外框的
           右上角（`.ext-sum` 里的 `.ext-sum-act`），`.srv-sec` 那一节的壳
           （标题 `.cap-h` + 说明段 + 动作行）整个撤下。用户原话：「服务导入导出底部的
           可以删掉了，让在虚线框内部右上方……其他的不需要了」。
           ⚠️ **搬走的是动作，不是这段正文**：第四十批把说明搬进了「导入 / 导出说明」浮层，
           🔄 🆕 **第四十四批那颗按钮与浮层一起撤下**（用户：「删掉，不需要」）——
           那两句告知**没丢**，现在住在标题行两颗按钮的 `title` 里。⛔ 别当成"顺带删掉的东西"。
           🔴 **留着这一段的位置**：下面那张判决卡与 `srvMsg` 仍**在框外** ——
           判决结果不是"某个服务"，圈进服务区是错的语义。
           ⚠️ 门（`canConfigureExternal`）跟着动作搬走了 ⇒ 这一段自己**不需要**门：
           没有写面就只剩一段只读文字。 -->

      <div v-if="srvImpReport" class="ext-card cap-imp">
        <div class="ext-card-title">
          <span v-html="Icons.alert"></span>
          导入{{ srvImpReport.dry_run ? '预演' : '' }}结果 ·
          新增 {{ srvImpReport.created.length }} · 跳过 {{ srvImpReport.skipped.length }}
        </div>
        <div v-if="srvImpReport.note" class="ext-msg err" style="margin:0 0 6px">⚠️ {{ srvImpReport.note }}</div>
        <div v-for="(a, i) in srvImpReport.created" :key="'c' + i" class="cap-imp-row">
          <span class="ext-badge">新增</span>
          <code>{{ a.item }}</code>
          <span class="ext-dim">{{ a.transport }} · {{ a.enabled ? '启用' : '未启用' }}</span>
          <!-- 🔴 迁移里**唯一可执行**的线索：这个服务该补哪几个凭据 -->
          <span v-if="a.secrets_to_fill.length" class="ext-msg err" style="margin:0">
            ⚠️ 有 {{ a.secrets_to_fill.length }} 个凭据要补：{{ a.secrets_to_fill.join('、') }}
          </span>
          <span v-if="!a.tools_ready.length" class="ext-dim">
            这个服务里没有口径齐全的远端工具 ⇒ 装配后模型看不到它
          </span>
          <span v-if="a.ssrf_warning" class="ext-dim">⚠️ {{ a.ssrf_warning }}</span>
        </div>
        <div v-for="(k, i) in srvImpReport.skipped" :key="'s' + i" class="cap-imp-row">
          <span class="ext-badge warn">跳过</span>
          <code>{{ k.item }}</code>
          <span class="ext-dim">{{ k.reason }}</span>
        </div>
        <!-- 🔴 STDIO：要跑的命令**逐字**列出来（`{{ }}` 插值渲染，⛔ 不是 `v-html`）——
             这是"确认无误后再手动启用"的唯一依据。 -->
        <div v-for="(d, i) in srvImpReport.disabled_for_safety" :key="'d' + i" class="cap-imp-row">
          <span class="ext-badge warn">已停用</span>
          <code>{{ d.item }}</code>
          <span class="ext-dim">
            导入后<strong>不会运行</strong>。它将在本机执行：<code>{{ stdioCmdLine(d) }}</code>
            —— 确认无误后再手动启用。
          </span>
        </div>
        <div v-if="srvImpReport.dry_run && srvImpReport.created.length" class="ext-actions">
          <button class="ext-btn primary" @click="doSrvImport(false)" :disabled="saving">
            <span v-html="Icons.check"></span> 确认导入（写入 {{ srvImpReport.created.length }} 个）
          </button>
          <span class="ext-dim">预演没有写任何东西 —— 上表是"如果导入会发生什么"。</span>
        </div>
      </div>

      <div v-if="srvMsg" class="ext-msg" :class="srvOk ? 'ok' : 'err'">{{ srvMsg }}</div>

    </template>
    </div><!-- /.ext-body（第十批：钉住 `h2` 之后，余下的全部在这里滚） -->

    <!-- 「查看完整安全说明」浮层（🆕 2026-09-30 收纳批，PRD §4.1.2）。
         🔴 **复用 `.ext-sk-mask` / `.ext-sk-modal`**（与下面 ExtSkillForm、以及
         `ToolsView` 那颗 `?` 是同一套）—— ⛔ 别为本屏再写第二套遮罩：
         `agent.css` 那条注释钉着"浮层本体不新增任何规则"。
         三条关法：点遮罩（`.self`，少了它浮层内部的点击会冒泡上来直接关掉）· Esc · ✕。
         ⚠️ 挂在这一层（与 ExtSkillForm 并列）而不是 `.ext-view` 的滚动内容里 ——
         `position:fixed` 本来就不吃滚动，但两个浮层挨着放才看得出它们是同一种东西。 -->
    <div v-if="noticeOpen" class="ext-sk-mask" @click.self="noticeOpen = false">
      <div class="ext-sk-modal" style="width:min(620px,100%)">
        <div class="ext-sk-head">
          <span v-html="Icons.shield"></span>
          <span>外部工具 · 安全说明</span>
          <button class="ext-btn" style="margin-left:auto" @click="noticeOpen = false" title="关闭">
            <span v-html="Icons.close"></span>
          </button>
        </div>
        <!-- 🔴 这里放的是顶部那行摘要**删掉的那些字**（逐字搬来的，⛔ 不是重写）：
             摘要只留结论，依据全在这一屏 —— 两边都改写一遍就会出现"屏上说的"与
             "浮层里说的"不一致，而管理员只可能照着其中一处行动。 -->
        <div class="ext-sk-body" style="font-size:12px;line-height:1.9">
          <div class="ext-sk-group">
            开通后模型可能把<strong>业务数据</strong>当入参发给对方 —— 所以每个工具都要在此
            <strong>先勾选启用、再给它一个启用中的能力包</strong>，缺一条本平台就不装配它。
            只读性<strong>不是装配条件</strong>（远端怎么标只影响这里的提示）；
            内网 / 环回地址默认全部拒绝，只有写进白名单的主机才放行。
          </div>
          <div class="ext-sk-group ext-dim">
            各空间还要在空间管理里单独开通，才可能用上。
          </div>
        </div>
      </div>
    </div>

    <!-- 「查看装配完整规则」浮层（🆕 2026-09-30 第二批，PRD §4.4.3）。
         与上面那个安全说明浮层**同形同源**（同一套 `.ext-sk-mask` / `.ext-sk-modal`），
         ⛔ 两个浮层不再各造一套遮罩。
         🔴 正文是**从屏上逐字搬来的**（⛔ 不是重写）：屏上留两条件（结论），
         浮层留"① 管准不准发出去 / ② 管模型看不看得见"与"只读性不是装配条件"（依据）。
         🔄 原来是**三**条件（中间那条是"本行声明数据出境口径"）—— 2026-10-01 口径反转后
         那一条退出准入层（见 `loader._tool_blockers` 的墓志），屏上与这里同步收成两条。
         两边各改写一遍就会出现"屏上说的"与"浮层里说的"不一致，而管理员只可能照其中一处行动。 -->
    <div v-if="rulesOpen" class="ext-sk-mask" @click.self="rulesOpen = false">
      <div class="ext-sk-modal" style="width:min(620px,100%)">
        <div class="ext-sk-head">
          <span v-html="Icons.nodes"></span>
          <span>外部工具 · 装配完整规则</span>
          <button class="ext-btn" style="margin-left:auto" @click="rulesOpen = false" title="关闭">
            <span v-html="Icons.close"></span>
          </button>
        </div>
        <div class="ext-sk-body" style="font-size:12px;line-height:1.9">
          <div class="ext-sk-group">
            一个远端工具要被装配给模型，要<strong>两件事同时成立</strong>：① 本行<strong>勾选启用</strong>（这就是
            本平台"准不准用它"的显式同意）；② 这个工具<strong>有一个启用中的能力包</strong>
            （行尾的「新建能力包」，或上面那条提示里的批量按钮）。
          </div>
          <div class="ext-sk-group">
            ① 管的是<strong>准不准把数据发出去</strong>；② 才是<strong>模型看不看得见它</strong> ——
            只有① 的话，模型那边是<strong>空的</strong>，而且<strong>不会报错</strong>。
            ⚠️ 本行的<strong>数据出境口径</strong>是一句**声明**（默认「含业务数据」），不是装配条件。
          </div>
          <div class="ext-sk-group">
            只读性<strong>不是装配条件</strong>：远端怎么标只影响这里的提示（「对方标为可写」才是值得留意的
            —— 那是对方逆着自己利益说的唯一一句话），装不装只看上面那两条。
          </div>
        </div>
      </div>
    </div>

    <!-- 🔄 🆕 第四十四批：「导入 / 导出说明」浮层**整块撤下**（用户：「删掉，不需要」）。
         ⚠️ 它原来钉着的那条理由（"那几句是点导出之前唯一的告知，⛔ 别当成顺带删掉的东西"）
         **依然成立** —— 所以本批不是把告知删了，是**换了个携带者**：那两句搬进了标题行
         两颗按钮的 `title` 里（「不含凭据」→ `导出选中`，「默认停用」→ `导入 JSON`）。
         装置 ③b 那条断言跟着换锚（判的还是这两句），见 `checks/step5_struct_check.js`。
         ⛔ 别因为这里空了就把 title 里那两句也删掉。 -->

    <!-- 「检测原文」浮层（🆕 2026-10-01 第五批，PRD §6.6）。
         🔴 **它就是失败原文的新落点** —— 卡片下方那行 `.ext-msg` 现在只活 10 秒
         （用户：「提示信息不会过会就消失吗？我看目前也是持久的，这不对」），
         而"为什么没通"必须有一个**随时能回来、能选中复制**的地方。
         ✅ 成功档**也要能点开**：那一行带着 STDIO 实际起的 argv（`stdioLine`），
         提示行一走，这里是**唯一**还能看到它的地方。
         三条关法同前两个浮层（点遮罩 / Esc / ✕），监听器仍然是**同一个** `_extOverlayEsc`。 -->
    <div v-if="msgOpen" class="ext-sk-mask" @click.self="msgOpen = null">
      <div class="ext-sk-modal" style="width:min(620px,100%)">
        <div class="ext-sk-head">
          <span v-html="msgOpen.probeOk ? Icons.check : Icons.alert"></span>
          <span>检测原文 · {{ msgOpen.id || '（未命名）' }}</span>
          <button class="ext-btn" style="margin-left:auto" @click="msgOpen = null" title="关闭">
            <span v-html="Icons.close"></span>
          </button>
        </div>
        <div class="ext-sk-body" style="font-size:12px;line-height:1.9">
          <div class="ext-sk-group">
            <!-- 🔴 正文**逐字**就是 `probeMsg`，⛔ 不在这里另拼一句结论（⛔ 也别塞进 `title`：
                 悬停才看得见 = 又变回"选不中、复制不了"）。两处各拼一遍的漂移形态是
                 "浮层里说的"与"屏上刚才说的"不一样，而两处**都看着对**。 -->
            <div class="ext-msg" :class="msgOpen.probeOk ? 'ok' : 'err'">{{ msgOpen.probeMsg }}</div>
          </div>
          <div class="ext-sk-group ext-dim">
            <span v-if="msgOpen.probeAt">检测于 {{ probedAt(msgOpen.probeAt) }} · </span>这是那一刻的原文；现在通不通看卡头那颗胶囊。
          </div>
        </div>
      </div>
    </div>

    <!-- 能力包编辑弹窗（🆕 2026-09-29 随管理面一起搬回本屏）。
         `v-if` 挂在**这里**（不是弹窗内部）：`ExtSkillForm` 是"父组件传草稿进来、
         改完在 `save` 事件里交回"的形状 ⇒ 必须让父组件控制生命周期，
         否则关掉再开还是上一份草稿。 -->
    <ExtSkillForm v-if="skEdit"
                  :server-id="skEdit.sid"
                  :server-url="skEdit.url"
                  :skill="skEdit.skill"
                  :remote-tools="skEdit.tools"
                  :param-hints="skEdit.hints"
                  @save="onSkillSave" @cancel="skEdit = null" />
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick, inject } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { useArmConfirm } from '../lib/arm.js'
import ExtSkillForm from '../components/ExtSkillForm.vue'

const app = useAppStore()
const { armed, press, disarm } = useArmConfirm()

const root = ref(null)                // 只为「新建的卡自动展开」那一处命令式查询（见 addServer）
const state = ref('loading')          // loading | ok | error
const msg = ref('')
const msgOk = ref(false)
const saving = ref(false)
const probing = ref({})
const status = ref({})
const cfg = ref({ enabled: false, allowText: '', servers: [] })

/* 🔴 走 `computed` 而不是在模板里写 `status.xxx || []`/`?.`：
   ① 键**可能整个不在**（后端回退到旧版本、或端点回了个更窄的形状）——
      在模板里做可选链要写两遍，算一次更稳；
   ② `calls_today` 直接 `> 0` 比数字型字符串也判得对（后端回的是 int，
      但这一屏的值经过一次 `JSON.parse`，别赌）。
   键的权威定义在 `loader.status()`，有 `tests/test_mcp_ext_status_keys.py` 钉住。 */
const breakerOpen = computed(() => status.value.breaker_open_servers || [])
const callsToday = computed(() => Number(status.value.calls_today || 0))
const quotaLimit = computed(() => Number(status.value.quota_limit || 0))

/* 🆕 2026-09-30 收纳批：白名单**折起来之后**，"它是空的"就看不见了 ——
   而"为空 = 内网全部拒绝"正是"内网服务连不上"的头号原因 ⇒ 把条数提到折叠面板的
   标题行上自证（`allowCount` 与 `save()` 的 `split('\n').map(trim).filter(Boolean)`
   是**同一条口径**：标题说 3 条、实际发出去 2 条就是界面在说假话）。 */
const allowCount = computed(() => (cfg.value.allowText || '')
  .split('\n').map(x => x.trim()).filter(Boolean).length)

/* ── 🆕 第五批：**检测提示行是瞬态**（10 秒）────────────────────────────────
   用户原话：「服务检测之后，状态是实现了持久化，但是提示信息不会过会就消失吗？
   我看目前也是持久的，这不对：✅ 连通，对方提供 1 个工具」。
   🔴 两个东西从今天起**寿命不同**，⛔ 别再把它们当成一件事：
     · `s.probeMsg` = **回执**（后端记着、刷新还在、`probeChip` 三态全靠它）—— ⛔ 一个字不动；
     · `s.flash`    = **这一行现在要不要显示**（只有它瞬态，没人读它做判断）。
   ⛔ 别用下标 `si` 当键（同屏的 `probing` / `armed` 就是那么写的）：删掉第 1 张卡会让
   第 2 张的提示行**永远不消失** —— 定时器掐的是别人的下标。这个字段跟着**对象**走，
   删卡即自然作废（那个孤儿对象再也不会被渲染）。 */
const MSG_MS = 10000                  // 用户拍板「约 10 秒」
const _msgTimers = new Map()          // 服务对象 → timer id（**非响应式**，只用来撤销）

function flashMsg(s) {
  const old = _msgTimers.get(s)
  /* 🔴 连点两次「检测」：**必须**先收掉上一次的定时器。少了这一句，第 1 次的定时器
     会在第 2 条消息刚露头时把它掐掉 —— 症状是"有时候一闪而过"，最难复现的那种。 */
  if (old) clearTimeout(old)
  s.flash = true
  _msgTimers.set(s, setTimeout(() => {
    _msgTimers.delete(s)
    s.flash = false
  }, MSG_MS))
}

/** 🔴 **提示行的唯一出口**：写回执那一句 + 开一次闪现。
 *  ⛔ 别在别处直接 `s.probeMsg = …`（那样这一行就不会消失 = 用户报的 bug 原地复活）；
 *  ⛔ 也别让 `fromApi` 走这里 —— 刷新**不许**把提示行还原出来（它是回执，不是通知）。 */
function setProbeMsg(s, text, ok) {
  s.probeMsg = text
  s.probeOk = ok === true
  flashMsg(s)
}

/** 点卡头那颗胶囊 ⇒ 打开**回执原文**的浮层（🆕 第五批）。
 *  🔴 判据是 `s.probeMsg`（有没有回执），⛔ **不是"通没通"**：成功那一行也带着 STDIO
 *  实际起的 argv（`stdioLine`），那是弹层以外**唯一**还能看到它的地方 ——
 *  提示行十秒就走，只让失败档能点开 = 把成功档的排错信息永久弄丢。
 *  ⛔ 没有回执（未检测）时什么都不开：一个空盒子比点不动更糟。 */
function openMsg(s) {
  if (s.probeMsg) msgOpen.value = s
}

/* 三个浮层的开关（「安全说明」/「装配完整规则」/「检测原文」，
   🆕 第二批加了第二个、🆕 第五批加了第三个）。
   🔴 前两个初值都是 `false`（默认不去看，要看自己点）；
   第三个存的是**服务对象**（`null` = 没开），因为它要渲染的是那一条回执的原文。
   🔄 🆕 第四十四批：**第四个（`srvHelpOpen`）随那颗按钮整块撤下** —— 用户
   「'导入 / 导出说明'删掉，不需要」。⚠️ 那两句告知没丢，搬进了标题行两颗按钮的
   `title`（见模板里那段注释）。 */
const noticeOpen = ref(false)
const rulesOpen = ref(false)
const msgOpen = ref(null)             // 服务对象 | null（🆕 第五批：点胶囊看检测原文）

/* 🔴 **三个浮层共用一个 Esc 监听**（⛔ 别各挂一个）：两对 `onMounted`/`onBeforeUnmount`
   并存时，再加一个浮层就会漏摘一个 —— 而"漏摘"的症状是**每次进出本屏多一个监听器**
   （不会有任何报错，只在下一次按 Esc 时同时关掉两个不该同时关的东西）。
   守卫（三个开关任一）不能省：本屏输入框很多，在输入框里按 Esc 是
   "清空 / 取消输入"，浮层没开时那一下必须**什么都不做**。
   ⚠️ 按 Esc 时不止一个开着是可能的（将来从浮层里再开浮层？—— 目前不会，但守卫
   按"任一个开着才动"写）。
   ✅ 下面那句「多一个浮层只改这两行」在 🆕 第四十批**兑现过一次**、第四十四批
   **反向兑现过一次**（撤掉 `srvHelpOpen`：守卫少一个 `&&`、清理少一句赋值）。
   ⚠️ 装置里那条钉着"Esc 必须真的关掉第 N 个浮层"的断言**随本批一起撤下** ——
   第 N 个浮层已经不存在了，留一句没法生效的清理式才是真的坏形状。 */
function _extOverlayEsc(e) {
  if (e.key !== 'Escape') return
  if (!noticeOpen.value && !rulesOpen.value && !msgOpen.value) return
  noticeOpen.value = false
  rulesOpen.value = false
  msgOpen.value = null
}
/* ── 🆕 2026-10-24（O-1）：未保存修改的**离开确认** ────────────────────────────
   起因：改了字段不保存就点侧栏切走 —— 本屏是 `v-if` 挂载的，一卸载整份草稿就没了，
   而此前**没有任何提示**（按钮上那行「全部更改」还更容易让人以为已经提交过）。
   🔴 形态：**页内一条提示 + 一次表态**，⛔ 不是 `alert/confirm`（本仓不用原生弹窗）、
   ⛔ 不是 toast（见 `inline-notice-over-toast` 那条纪律）—— 它是被拦下的那次换屏的
   **唯一出口**，必须一直在、直到用户表态。
   🔴 判据是**整屏 `dirty`**（平台卡 + 全部服务卡，即下面 `docSig` 那一份），⛔ 不是
   `cardDirty`：离开时丢的是整屏所有未保存的改动，而逐卡那份只管"这张卡的保存键亮不亮"。
   ⚠️ `dirty` 在本文件靠后定义（`const`），本函数只在**挂载之后**被 `App.vue` 调用
   ⇒ 那时它已初始化；⛔ 别在 setup 期间就调它（会落进 TDZ）。
   🔴 本组件**不切屏**：真正的换屏在 `App.vue`（`step5_struct_check.js` ① 钉着
   "ExtView 不再写 `app.activeTab`"）⇒ 这里只把「用户确认放弃」这一个事实交回去。 */
const leaveGuardApi = inject('leaveGuard', null)
const leaveAsk = ref(null)   // { key, label } | null —— 被拦下的那次换屏
let _unregLeave = null

/** 供 `App.vue::switchTab` 调用：`true` = 放行；`false` = 已拦下并亮出确认条。
 *  ⚠️ 取**实时**的 `dirty.value` —— 保存成功之后 `load(true)` 会把基线回位 ⇒
 *  刚保存完就切屏不会被拦（这里⛔ 别另记一份"脏过没有"的旗标）。 */
function canLeave(key, label) {
  if (!dirty.value) { leaveAsk.value = null; return true }
  leaveAsk.value = { key, label: label || '别的屏' }
  return false
}

/** 「放弃修改，去 X」：只把决定交回 `App.vue`，由它真正切屏。 */
function leaveNow() {
  leaveAsk.value = null
  if (leaveGuardApi) leaveGuardApi.leave()
}

onMounted(() => {
  window.addEventListener('keydown', _extOverlayEsc)
  /* 🆕 O-1：把"有没有未保存的修改"注册给侧栏那个**唯一**换屏入口。 */
  if (leaveGuardApi) _unregLeave = leaveGuardApi.register(canLeave)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', _extOverlayEsc)
  /* 🆕 O-1：离屏时注销守卫 —— 不注销的话，`App.vue` 会一直以为本屏还在、继续拦换屏
     （而拦截回调写的是已经不会再渲染的那些 ref）。 */
  if (_unregLeave) { _unregLeave(); _unregLeave = null }
  /* 🆕 第五批：离屏时把还没到点的闪现定时器一并收掉 —— 它们回调里写的是**本组件
     已经不会再渲染的那些服务对象**，留着只是让它们多活十秒（无害，但没必要）。
     🔴 这与上面那个监听器是**同一个** `onBeforeUnmount`（⛔ 别新挂一个：本屏已经
     因为"各挂各的"踩过一次，`checks/README.md` 里记着）。 */
  _msgTimers.forEach(clearTimeout)
  _msgTimers.clear()
})

/** `data_egress` 的默认档 —— **唯一**归属，⛔ 别在别处再写一遍字面量。
 *
 *  🔄 **2026-10-01 口径反转（用户拍板）**：这个字段**不再是准入条件**，降级成一句
 *  **声明**。缺键（或后端读到不认得的档）⇒ 按 `business` 记，**照常装配**
 *  （落地在 `config_store._norm_tool`；闸门那一侧的墓志在 `loader._tool_blockers`）。
 *
 *  🔴 **为什么兜 `business` 而不是 `none`**：旧口径那条理由（「前端 ⛔ 不许兜
 *  `|| 'none'` —— 那等于**替管理员做了"不含业务数据"的声明**」）**仍然成立**，
 *  只是结论反过来了：既然必须兜一个，就兜**更保守**的那一档。
 *  ⛔ 别改成 `'none'`，也⛔ 别把它删掉退回"空串"（空串是**第四档**，见下）。
 *
 *  🔴🔴 **这个常量不是"显示兜底"**：原生 `<select>` 在 `v-model` 的值对不上任何
 *  `<option>` 时**渲染成空白**（⛔ 不是渲染成第一项）—— 存量配置里那些
 *  `data_egress` 为空串的工具，靠的正是 `fromApi` / `docSig` 里这一句兜回来。
 *  ⇒ 三处必须**同口径**：`fromApi`（进屏）、`docSig`（脏判定）、播种点（新建）。
 *  漏掉 `docSig` 那一处 = 一进屏 `dirty` 就是真、保存键常亮（见 `docSig` 的注释）。 */
const DEFAULT_EGRESS = 'business'

/* ── 与后端契约对齐的三条（改这里之前先看 `mcp_ext/config_store.py`）────────
   ① **`headers` 的三种意图**（`merge_headers`）：键不存在 = 整体不动；
      值为 `null` = **删掉**；值为 `""`/掩码 = **保留原值**。
      ⇒ 删除必须显式发 `null`。光把输入框清空是"保留"，把行删掉是"这次不动它"
      （保存后会回来）—— 这就是 `del` 标记存在的唯一理由。
   ② 🔄 **`data_egress` 有默认值了**（2026-10-01 翻转）。原文逐字留档：
      「**`data_egress` 没有默认值**：未表态（空串）就**不发这个键**，后端据此判「不装配」。
        写成 `t.data_egress || 'none'` = 替管理员做了"不含业务数据"的声明。」
      ⇒ 两条都变了：**要发这个键**（`toolsOf` 总是发），且兜的是 `DEFAULT_EGRESS`
      （`'business'`，⛔ 不是 `'none'` —— 上面那个常量的注释里解释了为什么两条理由
      并不矛盾）。**没变的是同一个顾虑**：⛔ 不许替管理员声明"不含业务数据"。
   ③ 工具名 / 服务 id 的格式**由后端校验**（400），不在这里预判。 */

function newServer(over) {
  return Object.assign({
    id: '', url: '', enabled: true, credentials_set: false,
    /* 🆕 传输方式（2026-09-30）：`http` 走 Streamable HTTP 端点，`stdio` 在本机起子进程。
       🔴 **默认必须是 `http`**，与后端 `_norm_server`/`_transport_of` 的"缺键 ⇒ http"同口径 ——
       一个老行程/老后端互操作时，"默认 stdio"会变成"静默开始起子进程"。
       ⚠️ `args` 是**每行一个**的字符串（同下面 `allowText`），`env` 与 `headers` **同形**
       （`[{k, v, del}]`）—— 它们是同一个东西：平台代第三方保管的那份凭据。 */
    transport: 'http', command: '', args: '', cwd: '',
    headers: [], env: [], tools: [], toolReasons: {}, toolNotes: {}, probeMsg: '', probeOk: false,
    /* 🆕 第五批：`probeMsg`（回执）与 `flash`（**这一行现在要不要显示**）是两件事，
       寿命不同 —— 见 `flashMsg` 那段。🔴 `flash` **恒为 false 出生**：`fromApi` 造出来
       的每一个服务都是"提示行不显示" ⇒ 刷新后胶囊照旧、下面那行不再长出来
       （用户原话就是这个）。⛔ 它绝不进 `save()` 的载荷（`save()` 是逐字段映射）。 */
    flash: false,
    /* 🆕 2026-09-30 **翻案批**：检测回执现在由后端记着（进程内 + 时间戳，
       见 `mcp_ext/probe_state.py` / PRD §8 第 ⑦ 条就地翻案）。
       这两个是**会话字段**：`probeAt` = 那次检测的 unix 秒（渲染成「N 分钟前」），
       `probeStale` = 后端判的"超过 24h 了"。🔴 **⛔ 两个都不进 `save()` 的载荷**
       （`save()` 是逐字段映射，这里不加映射就出不去）—— 它们不是配置，
       发上去后端也不认（`PUT` 只写白名单）。
       ⚠️ 「过期」这个判断**只在后端**做（一个时钟）：前端只负责把 `at` 画成人话。 */
    probeAt: 0, probeStale: false,
    /* 🆕 能力包清单（2026-09-29 搬回本屏）。🔴 **三态**：
       `[]` = 读到了、确实是空的（新加的服务就是这个 —— 它还没保存，不可能有包）；
       `null` = **这次没读到**（`GET` 没下发 `skills` 键，见 `fromApi`）⇒ 建/删/改全禁用。
       ⛔ 绝不用 `[]` 表示"没读到" —— 那一次保存就是"把库里全部包删掉"。 */
    skills: [],
    /* 🔴 `paramHints` = **只活在这一个会话里的提示**，`{工具名: [{name, required}]}`。
       它**绝不进 `save()` 的载荷**（`save()` 是逐字段映射，这里不加映射就出不去），
       也**不落库** —— 它是对方**这一刻**的入参清单快照，存下来就是第二份事实源、
       必然与对方漂移。
       🆕 2026-09-29：本屏**又有了消费者** —— 建/编能力包时当作入参候选传给表单
       （`skEdit.hints`）。⚠️ 它只是"上次点检测那一刻"的快照；表单里另有一条
       **试跑端点现取**的路（`/skills/test` 的 `args_hints`）比它更新，两条都给
       `knownParams` 供件。空对象 = 这个会话没检测过 ⇒ 全部回落成自由填写
       （**不是**"这个工具没有参数"）。 */
    paramHints: {},
  }, over || {})
}

function fromApi(d) {
  return {
    enabled: d.enabled === true,
    allowText: (d.internal_host_allowlist || []).join('\n'),
    /* 🆕 检测回执（`GET` 的第四个只读附加键）：`{服务id: 回执}`，**没有它的服务就没有条目**。
       🔴 只灌「回执」那几格（胶囊 + 那句人话的**文本**），⛔ **不灌** `toolReasons` /
       `paramHints`、⛔ **不** `s.tools.push(...)`：那些是**发现结果**（对方这一刻的工具清单
       与入参），它们有自己的 TTL 通道，塞进这里等于凭空多出第二份事实源、必然与对方漂移。
       🆕 第五批：也⛔ **不碰 `flash`** —— 那句话**文本**跟着回执活，**那一行**只在检测完的
       十秒里显示（`newServer` 里 `flash` 恒为 false）⇒ 刷新之后胶囊照旧、下面那行不再长出来。
       ⛔ 别在这个函数里调 `flashMsg` / `setProbeMsg`：那就是用户报的"提示信息也是持久的"。
       ⚠️ 缺键 = 这条服务没有回执（从没测过 / 库里那份换了连接面 / 过期被后端判掉了）。 */
    servers: (d.servers || []).map(s => {
      const rc = (d.probe_state || {})[s.id] || null
      return newServer({
        id: s.id || '', url: s.url || '', enabled: s.enabled === true,
        credentials_set: s.credentials_set === true,
        /* 🔴 `s.transport || 'http'`（⛔ 不是 `s.transport === 'stdio'` 之类的反向默认）：
           老后端不下发这个键，落到"未知"上时必须按 http 渲染 —— 反向默认会让每一次
           对老后端的读都把这条服务画成 STDIO 表单（地址那格消失，看着像配置丢了）。 */
        transport: s.transport || 'http',
        command: s.command || '', cwd: s.cwd || '',
        args: Array.isArray(s.args) ? s.args.join('\n') : '',
        headers: Object.keys(s.headers || {}).map(k => ({ k, v: s.headers[k], del: false })),
        env: Object.keys(s.env || {}).map(k => ({ k, v: s.env[k], del: false })),
        tools: Object.keys(s.tools || {}).map(n => {
          const t = s.tools[n] || {}
          /* 🔴 `|| DEFAULT_EGRESS` 而**不是** `|| ''`（2026-10-01）：存量配置里的
             空串/缺键必须在**进屏这一刻**就归一成 `'business'`，否则那一格在下拉里
             渲染成**空白**（原生 `<select>` 的 `value` 对不上任何 `<option>` 就是空白，
             ⛔ 不是回落到第一项）—— 而空白看起来像"这一格坏了"，不像"没设置"。 */
          return { name: n, enabled: t.enabled === true,
                   data_egress: t.data_egress || DEFAULT_EGRESS,
                   url_fields: (t.url_fields || []).join(', ') }
        }),
        /* 🆕 2026-09-29 搬回：能力包的清单**要认真读**（本屏现在就是它的编辑面）。
           🔴 **三态，判据是 `Array.isArray`**：读到了就存数组；**键不在 / 不是数组 ⇒ `null`**。
           ⛔ 不许写 `s.skills || []` —— 那会把"后端这次没下发"渲染成"这个服务没有能力包"，
           而那一次保存（`save()` 里按 `Array.isArray` 决定发不发这个键）就会**把它们删光**，
           且保存返回 200、提示是**绿的**。这种错最难查：它只和老后端/旧行程有关，
           而界面上"没读到"与"没有"长得**一模一样**。 */
        skills: Array.isArray(s.skills) ? s.skills : null,
        probeOk: rc ? rc.ok === true : false,
        probeAt: rc ? (rc.at || 0) : 0,
        probeStale: rc ? rc.stale === true : false,
        probeMsg: rc ? probeMsgOf(rc) : '',
      })
    }),
  }
}

/* `dropDeleted` = 探针用（把待删的行整个拿掉）；保存用 false（发 null 让后端删）。 */
function secretRowsOf(rows, dropDeleted) {
  const out = {}
  ;(rows || []).forEach(h => {
    const k = (h.k || '').trim()
    if (!k) return
    if (h.del) { if (!dropDeleted) out[k] = null; return }
    out[k] = (h.v === undefined || h.v === null) ? '' : h.v
  })
  return out
}

/* 🔴 `headers` 与 `env` 是**同一个东西的两副名字**（http / stdio 各叫各的），
   所以两者共用上面那份实现 —— 各写一遍的漂移形态是"请求头能删、环境变量删不掉"。
   后端同理（`config_store` 的 `_decrypt_secret_map` 一份实现吃两张表）。 */
function headersOf(s, dropDeleted) { return secretRowsOf(s.headers, dropDeleted) }
function envOf(s, dropDeleted) { return secretRowsOf(s.env, dropDeleted) }

/* 当前这条服务该编哪一张凭据表（模板里那组行编辑器两副面孔共用一套标记）。 */
function isStdio(s) { return (s.transport || 'http') === 'stdio' }
function credRows(s) { return isStdio(s) ? (s.env || []) : (s.headers || []) }
function addCred(s) { (isStdio(s) ? s.env : s.headers).push({ k: '', v: '', del: false }) }
function credName(s) { return isStdio(s) ? '环境变量' : '请求头' }

/** 🆕 2026-10-01（翻案批）：凭据行那颗删除键的**武装键**。
 *  🔴 必须带**服务下标**：只按 `hi` 拼的话，A 卡第 0 行武装着、去点 B 卡第 0 行
 *  ⇒ `press()` 见键相同 ⇒ **当场就删**（正是"单击即删"那个 bug 换个地方回来）。
 *  本屏没有别的地方能拼出这个形状；与 `'srv:' + si` 同族（都是下标认人，
 *  见文件头那段「本屏按下标认人的四处」—— 拖拽落位时 `onDrop` 的 `disarm()` 一起管）。 */
function credKey(si, hi) { return 'cred:' + si + ':' + hi }

/** 🆕 2026-10-01：**删掉这一行**（用户：「为啥删除只是里面加一点删除线，而不是直接删掉呢」）。
 *
 *  🔴 为什么不能"把这一行从数组里摘掉"就完事：本屏只有**一条写路径** —— 整份 PUT
 *  （`save()`），而后端 `merge_headers` 的合并表是「**键缺席 / 空串 / 掩码 ⇒ 保留原值**，
 *  只有显式 `null` 才删」（`config_store.py` 那份表）。**摘掉一行 = 协议上"没提这个键" = 保留**
 *  ⇒ 屏上看着删了、刷新回来它还在。所以删除**必须真的发一发写请求**（`del = true`
 *  让 `secretRowsOf(..., false)` 发 `null`）。
 *  🔴 走的是 `save()` 而不是新开一条写路径 —— 与卡上那颗「移除」**同一条路**
 *  （`delServer`：即改即存）。⚠️ 由此带来一个**本屏既有的**性质：整份 PUT 会把这屏上
 *  其它还没保存的草稿改动**一起落库**（`delServer` 的注释里也写着这一条）。
 *
 *  🔴 **成功才让它从画面上消失**（⛔ 不是先 `splice` 再等请求回来）：`save()` 末尾那次
 *  `load(true)` 让 `cfg` 整份换新，这一行自己就没了。失败（含整份 PUT 被后端 400）
 *  ⇒ 把 `del` 撤回来 ⇒ **行回到屏上** —— 画面与库里永远一致。
 *  先摘掉的形态是"屏幕上没了、库里还在"，而用户 2026-10-01 正是为这个报过一次障
 *  （「为啥我点击移除了服务，再次刷新又出现了啊」，见 `delServer` 那段头注释）。
 *
 *  🔴🔴 **两击武装**（同日翻案，用户：「不能单击删除啊，所有的删除按钮都需要武装」）：
 *  本函数原来**单击即删**。现在第一击只点亮（`arm.js` 给 `.arm-on`）、返回；
 *  第二击才走到下面的写请求。⛔ 别把 `press()` 挪到 `save()` 之后 —— 那就成了
 *  "点一次就发请求、只是晚一点亮红"，等于没武装。
 *  ⚠️ 真删仍然**只有这一条路**：下面的 `row.del = true` 让 `secretRowsOf(..., false)`
 *  在整份 PUT 里带 `null`，`save()` 末尾那次 `load(true)` 才让这行从屏上消失。
 */
async function delCred(s, hi, si) {
  if (saving.value) return                 // 整份写入进行中：不收第二次结构性改动
  if (!press(credKey(si, hi))) return      // 🔴 首击只武装；二击才往下走
  const rows = credRows(s)
  const row = rows[hi]
  if (!row || row.del) return              // 已经在删的路上了（按钮那时本来也 `:disabled`）
  /* key 空 ⇒ 后端**定位不到这一项**（`secretRowsOf` 本来就把无 key 的行整条跳过）
     ⇒ 发请求也删不掉任何东西，只会白写一次整份配置。只从草稿里拿掉。 */
  if (!(row.k || '').trim()) { rows.splice(hi, 1); return }
  row.del = true
  const ok = await save(null, '● 已删除这一项并保存，下一次问答即生效')
  if (!ok) row.del = false                 // 写失败 ⇒ 行**回到屏上**（画面与库里永远一致）
}

/* 🆕 2026-10-01 第十一批：卡头那枚传输药丸的悬停解释。
   🔴 是**两句话**而不是一个词：用户要的是"一眼看出差异也明了"，而这个差异
   **不是"两个单词不同"**，是"连接方式不同"—— http 是平台去连一个远程地址，
   stdio 是平台**在你自己的服务器上起一个子进程**（命令来自下面那张卡的启动配置）。
   ⚠️ 文案里 ⛔ 不许出现 markdown 星号：它走 `:title` 属性、是**纯文本**，
   星号会**逐字显示**（本屏第六批在提示文案上踩过同款，见 `srvWritable` 那条注释）。 */
function tpTitle(s) {
  return isStdio(s)
    ? 'stdio：平台在你自己的服务器上起一个子进程（命令与参数见下面那张卡的「启动命令」）'
    : 'http：平台去连一个远程地址（URL 见下面那张卡的「地址」）'
}

/* 每行一个 ⇒ 数组（空行丢弃）。stdio 的 `args` 用它。 */
function splitLines(v) { return (v || '').split('\n').map(x => x.trim()).filter(Boolean) }

function toolsOf(s) {
  const out = {}
  ;(s.tools || []).forEach(t => {
    const n = (t.name || '').trim()
    if (!n) return
    const e = { enabled: t.enabled === true }
    /* 🔄 **总是发**（2026-10-01）。原来这里是 `if (t.data_egress)` —— 未表态就**不发这个键**，
       后端据此判"不装配"。闸门退役后那个省略**只剩坏处**：键缺席时后端要自己兜一次默认，
       而前端屏上显示的与实际落库的**可能不是同一个档**。见头注释 ②。 */
    e.data_egress = t.data_egress || DEFAULT_EGRESS
    e.url_fields = (t.url_fields || '').split(',').map(x => x.trim()).filter(Boolean)
    out[n] = e
  })
  return out
}

/** 🆕 2026-10-01（第五十九批）：工具行那颗删除键的**武装键**。
 *  🔴 与 `credKey` 同一条理由 —— 必须带**服务下标**：只按行下标 `ti` 拼的话，
 *  A 卡第 2 行武装着、去点 B 卡第 2 行 ⇒ `press()` 见键相同 ⇒ **当场就删**
 *  （"单击即删"换个地方回来，而这一屏上两张卡同时开着是常态）。 */
function toolKey(si, ti) { return 'tool:' + si + ':' + ti }

/** 🆕 2026-10-01（第五十九批）：**把这个工具从清单里拿掉**。
 *
 *  起因：用户报「我点击手工添加，新增行为啥没有删除按钮」—— 工具行**从 v0.115.0
 *  （`cae25849` 带来「+ 手工添加工具」）起就没有删除键**，全文件 `s.tools` 零处 `splice`。
 *  当时唯一的暗路是**把工具名清空再保存**（`toolsOf()` 丢弃空名行 ⇒ 整份 `tools`
 *  映射少一项），而屏幕上没有任何一处说过它。
 *
 *  🔴 为什么它**不像凭据那行**那样当场写库（`delCred`）：那两行的"空"意思不同。
 *  凭据的空 **值** 是「保留原值」（掩码合并，`merge_headers`）⇒ 清空 ≠ 删除，
 *  删除**必须**发一个显式 `null`，所以那颗键只能即改即存。工具没有这层"保留"
 *  —— 名字没了这个工具就没了 ⇒ 摘掉一行本来就够（`toolsOf` 下次也不会再给它发键）。
 *  ⇒ 这一颗走 **本地草稿 + 随那张卡右上角的「保存」生效**（🆕 第六十二批：原来是"随标题行
 *  那颗保存全部更改"，那颗已经不在了），与同行的启用勾选 / 口径下拉 / `url_fields`
 *  **同一个时机**。⛔ 别改成"顺手发一发 PUT"：一行里两种生效时机才是最坏的那种
 *  "看不出哪一下生效了"，而且整份 PUT 会把这屏上别的草稿一起落库。
 *  ⚠️ 由此这张卡 `cardDirty` 变真 ⇒ **这张卡**右上角那颗「保存」自己出现，删掉的东西
 *  不会在用户没点头的情况下落地（这也是它**可以**本地化的前提）。
 *
 *  🔴 **两击武装**（第 53 批的定论，用户：「所有的删除按钮都需要武装」）——
 *  这颗是本屏第 5 颗删除键，`step5` 的 (h4) 扫描按 `@click` 提名到它。
 *  ⚠️ `press()` 在第二击返回 `true` 时**已经撤防**，所以下面 `splice` 把下标整体前移，
 *  不会留下一个张冠李戴的武装态（`armed` 是单值，且这里空名/非空名走同一支）。
 *  ⚠️ 与 `delCred` 一样带 `saving` 守卫：整份写入进行中不收第二次结构性改动
 *  （否则两次点击并发两发整份 PUT，后到的那发覆盖先到的）。 */
function delTool(s, ti, si) {
  if (saving.value) return
  if (!press(toolKey(si, ti))) return      // 🔴 首击只武装；二击才往下走
  if (!Array.isArray(s.tools)) return
  s.tools.splice(ti, 1)
}

/** 🆕 2026-10-01（第五十九批）：工具行那颗删除键的 `:title`。
 *  ⚠️ 纯文本属性，⛔ 不许出现 markdown 星号（星号会**逐字显示**，本屏第六批踩过）。
 *
 *  🔴 「检测」列出来的行要**如实说明它删不干净**：`probe()` 对"对方提供了、清单里
 *  没有"的工具一律 `push` 回来（`if (!s.tools.some(x => x.name === t.name))`）
 *  ⇒ 删掉它、保存之后，下次点「检测」它**会重新出现**（带着默认的"未启用、
 *  未表态口径"）。不说的话，用户只会把它当成"删不掉的 bug"。
 *  真想让它不被装配，正确的动作本来就是**取消左边的启用勾选**（`_tool_eligible`
 *  第一道门），而不是把行删掉 —— 那句话必须出现在这里，因为那是用户点这颗键的时刻。
 *  🔴 判据用 `toolReasons`：**只有 `probe()` 会给它写值** ⇒ 手工加的行不会被误报。 */
/** 🆕 2026-10-08（用户：「外部工具里面**无论是检测还是什么**都不要出现 ✅ 这个 icon，
 *  要么就换成绿色圆心也行」）—— 把工具行那句状态开头的**记号**单独切出来上色用。
 *
 *  🔴 为什么是"切一刀"而不是再存一个布尔：`toolReasons` 的契约是 `{工具名: 一句人话}`，
 *  记号本来就在那句话开头（`probe()` **一处**产出：`'● 可装配…'` / `'⚠ 不可用…'`）
 *  ⇒ 再存一份 `eligible` 就是第二份事实源，而两份漂移的症状只是**圆点颜色不对**，
 *  没有任何一处会报错。记号本身就是要判的那件事，所以直接判记号。
 *  ⚠️ `reasonRest` 顺手掐掉记号与文案之间那个空格（原本住在字符串里）。 */
function reasonDot(txt) { return (txt || '').slice(0, 1) }
function reasonRest(txt) { return (txt || '').slice(1).replace(/^\s+/, '') }

function toolDelHint(s, t) {
  const base = '把这个工具从清单里移除（点这张卡右上角的「保存」后生效）'
  if (t.name && s.toolReasons[t.name]) {
    return base + '。⚠️ 对方仍在提供它 ⇒ 下次点「检测」会重新列出；'
      + '不想装配它，取消左边的启用勾选即可'
  }
  return base
}

/* `refresh` = 保存之后的重读（`PUT` 只回 `status_detail`，不回整份配置，
   所以要把掩码后的凭据、`credentials_set` 拿回来）。
   🔴 它**绝不许**把 `state` 打回 `loading` —— 那会把整个表单卸载重建，
   管理员刚填的东西连同探针结果一起消失（门户那份用 `extLoading` 与 `loading` 两个
   变量把它分开了，就是为这个）。刷新失败同理：保存本身是成功的，只补一句提示。 */
async function load(refresh = false) {
  if (!refresh) { state.value = 'loading'; msg.value = '' }
  try {
    const r = await app.api('/api/v1/admin/mcp-ext', { _silent: true })
    const d = await r.json()
    cfg.value = fromApi(d)
    /* 🔴 🆕 第四十批：**勾选集要跟着新清单收窄**。
       `cfg` 是整份换新的，而被删掉的服务 id 还留在 `srvPicked` 里 ⇒ 症状是
       「删除选中（2）」按下去、卡也没了、**计数还是 2**；「导出选中（2）」还会带着
       两个已经不存在的 id 发请求。一处修，`delServer` / `delPicked` / 导入三条路都沾光
       （它们最终都走 `load()`）。
       ⚠️ 别挪到 `save()` 里：`load()` 是**唯一**把服务端那份写进 `cfg` 的地方，
       放在写点旁边才是"读到了什么就按什么收窄"。 */
    const alive = new Set(cfg.value.servers.map(s => s.id))
    srvPicked.value = new Set([...srvPicked.value].filter(id => alive.has(id)))
    /* 🆕 第八批：**基线只在这里打**（`save()` 末尾也走 `load(true)` ⇒ 保存完自动回位）。
       ⛔ 别在别处再打一次：那样"用户改了 A、某处顺手重读一次"就会把 A 的改动洗掉、
       保存按钮无声消失 —— 而库里其实没存。
       🆕 第六十二批：三条基线（整屏 / 每张卡 / 平台两格）**在这里一起打、一起归零** ——
       ⛔ 别只更新其中一条：`_baseline` 归位而 `_baseCards` 停在旧值，症状正是
       "保存成功、卡上的保存键还亮着"（看起来像没存进去，其实存了）。
       ⚠️ `saveOne` / `savePlatform` **不走这里**（它们是"只重读刚保存的那一张"，见
       `_reloadOne`）—— 那一侧只动自己那一条基线，这是刻意的：整份重置会把
       **其他卡上还没保存的改动**一起洗掉，而那在屏幕上没有任何提示。 */
    _baseline.value = docSig()
    _platBase.value = JSON.stringify(platSig())
    _baseCards.value = Object.fromEntries(
      (cfg.value.servers || []).map((s, i) => [srvKey(s, i), JSON.stringify(srvSig(s))]))
    status.value = d.status || {}
    // 🔴 顶层 `orphans`：`{服务id: [{skill_id, remote_tool}]}`（`loader.orphans_by_server()`）。
    //   非空项才会出现 ⇒ 缺键是常态，回落 `{}` 是对的（**这里**的"没有"就是没有孤儿）。
    orphans.value = d.orphans || {}
    state.value = 'ok'
  } catch (e) {
    if (refresh) {
      msg.value = '⚠️ 已保存，但重新读取失败：' + (e.message || '')
      msgOk.value = false
      return
    }
    msg.value = e.message || '加载失败'
    state.value = 'error'
  }
}

/* ══ 能力包（🆕 2026-09-29 从「可用能力」屏搬回本屏）═════════════════════════
   数据源 = 本屏**已有的**那份 `GET /api/v1/admin/mcp-ext`（它的 `servers[].skills`
   就是 `config_for_api` 归一后的包清单）—— 没有新端点、没有第二条读路径。
   🔴 写回也只有一条：`save()`（整份 PUT）—— 服务卡上的「移除」和它**共用一个函数**。
   能力包行上的开关 / 删除 / 表单保存都**只改本地草稿** ⇒ 不存在"两个入口谁最后写谁赢"
   （🆕 2026-10-01 服务卡的「移除」改成当场写回了，但它走的是**同一个** `save()`、
   同一份载荷形状 ⇒ 这里说的"一条"指的是**路径**，不是按钮数）。
   🆕 第六十二批：卡上那颗保存走的是 **`saveOne(si)`**（只发这一个服务），**不经 `save()`**
   —— 它**共用的仍然是 `serverPayload()` 那份载荷形状**，所以"能力包整份回环"这条纪律
   对它一样成立（那正是把载荷抽成一个函数的原因）。

   ⚠️ 已作废的旧判据（别照着它改回来）：2026-09-24 ~ 2026-09-29 之间，本屏
   **禁止**出现任何能力包的读/写面，跨屏跳转走的是 store 的 `app.pendingNewSkill`。
   那条通道连同 store 里那个 `ref` 一起拆掉了（判据与变异见 `checks/step5_struct_check.js`）。 */

const orphans = ref({})            // `{服务id: [{skill_id, remote_tool}]}`（顶层 `orphans`）
const skEdit = ref(null)           // `{sid, url, tools, hints, skill}`（`skill === null` = 新建）

/* 🆕 第七批：**服务级**导出 / 导入（设备迁移通道）。本屏**只剩这一组** ——
   🔄 2026-10-01（第三十七批）：原先它上面还有一组**能力包级**的同款 state
   （`capPicked` / `capSaving` / `sklMsg` / `sklOk` / `impDoc` / `impReport` / `fileEl`），
   随那一节整条撤下。⛔ 别再按"两组"的旧形状加回来：服务级导出**本来就带 `skills`**。 */
const srvPicked = ref(new Set())   // 服务 id（⛔ 不是 `服务:能力包`）
const srvMsg = ref('')
const srvOk = ref(false)
const srvImpDoc = ref(null)
const srvImpReport = ref(null)
const srvFileEl = ref(null)

/* 🔴🆕 第四十四批：**勾选集清空 ⇒ 立刻撤防**（两击删除点着的那把火）。
   「删除选中」现在是 `v-if="srvPicked.size"`：武装之后把勾全取消，那颗按钮会**消失**，
   而 `armed` 还亮着 —— 再勾回来时它一出现就是「确认删除」态，**一下点掉 N 个服务**
   （本屏「保存」是整份 PUT、撤不回来）。按钮消失只是"视觉上忘了它"，`armed` 不会自己忘。
   ⚠️ 判据是 `.size === 0`（判**清空**），⛔ 不是"集合变过" —— 勾一个再取消另一个时
   size 没变，那种时候**不该**撤防（用户还在挑；撤防会让他刚点的第一下白点）。
   ⚠️ `disarm()` 同时清掉那个 4s 定时器（见 `lib/arm.js`），所以这里不用担心"按钮没了
   定时器还在跑"。 */
watch(() => srvPicked.value.size, n => { if (!n) disarm() })

function _srv(sid) { return cfg.value.servers.find(s => s.id === sid) }

/** 这个包在远端已经**没有对应的工具**了（远端下架）。
 *  🔴 数据来自后端顶层 `orphans`（`loader.orphans_by_server()`），⛔ 不在前端算 ——
 *  前端手上只有"这次读到的工具清单"，而**没检测过**的服务那份是空的，
 *  按它算会把每个包都标成孤儿。 */
function isOrphan(sid, skid) {
  return (orphans.value[sid] || []).some(o => o.skill_id === skid)
}

function hasRules(sk) { return Object.keys(sk.rules || {}).length > 0 }
function hasPost(sk) { return Object.keys(sk.post || {}).length > 0 }

/* D14：同一个远端工具下**有 ≥2 个启用中的**包 ⇒ 一句存在性提示。
   🔴 只做存在性，**不做描述相似度检测**（那会变成"平台猜你的意图"，猜错的代价是
   管理员按它的建议改坏一个本来正确的说明）。 */
function dupHint(s) {
  if (!Array.isArray(s.skills)) return ''
  const byTool = {}
  /* 🔄 批 15：一个包可能封装**多个**工具（`sk.tools` 是数组）⇒ 它对**每一个**都算挂了一个。
     ⛔ 别写成 `byTool[sk.tool]`：那是 1:1 时代的形状，取到 `undefined` 之后
     这行会造出一个 `"undefined"` 的键 —— 计数照跑、提示照出，只是**数的是个假工具**。 */
  for (const sk of s.skills) {
    if (sk.enabled !== true) continue
    for (const t of (sk.tools || [])) byTool[t] = (byTool[t] || 0) + 1
  }
  const n = Object.values(byTool).filter(c => c >= 2).length
  return n ? `有 ${n} 个远端工具挂了多个启用中的能力包` : ''
}

/* ── 「两道闸门」的诊断与批量建包（2026-09-30 修「加了工具却用不上」）──────────
   🔴 起因（用户原话）：「为啥我添加了 cnstock 这个外部工具，无法实时在可用工具里面
   进行使用呢？」—— 因为装配要**两件事**（勾启用 + **有一个启用中的包**），
   而本屏过去只讲了前一件。于是服务建好了、检测也绿了，模型那边却是空的，**不报错**。
   🔄 **2026-10-01**：原来这里是"三件事"（中间那件是"表态数据出境口径"）—— 那一道
   已退役（见 `loader._tool_blockers` 的墓志）⇒ 下面那个判据函数**整个删掉了**。

   🪦 **本章退役的两个函数（原文保留在上，⛔ 别加回来）**：
   ⚠️ 下面这份原文里**不能出现 `星号+斜杠`**（那串字符会把这个块注释**提前闭合**，
   整个 `<script>` 当场语法错 ⇒ 白屏；本仓有先例）⇒ 两个函数各自的 JSDoc 收尾行
   已写成 `星号 斜杠`：

   ```js
   // 🆕 第十一批：这张卡上**勾了「启用」**的工具（空名的不算）。
   // 它存在的唯一理由：让「**全部**工具都缺口径」与「只有**部分**缺」能被分开说。
   function activeTools(s) {
     return (s.tools || []).filter(t => t.name && t.enabled)
   }

   // 勾了启用、却没表态口径的工具名 —— ① 这一条不表态就不装配（不表态 = 不允许）。
   function missingEgress(s) {
     return activeTools(s).filter(t => !t.data_egress).map(t => t.name)
   }
   ```
   **为什么它们永远不会再返回非空**：`data_egress` 今天**只可能**是 `business` / `none`
   两个非空串之一 —— `fromApi` / `docSig` 把存量里的空串与缺键都兜成 `DEFAULT_EGRESS`
   了（那两处的注释写着为什么必须兜）。⇒ `t => !t.data_egress` 恒为 `false`
   ⇒ `missingEgress` 恒回 `[]`，`activeTools` 也随之没有消费者。
   ⛔ **别只删 `data_egress` 那个 `filter` 把它留成"启用工具清单"**：那会留下一个
   **没有消费者**的函数，下一个读代码的人会以为它还是判据的一部分。
   🔴 这一串连带退役的落点（都随本批删净，各自有注释）：卡头 `.ext-card-warn` 的条件、
   卡内横幅的第一行、`cardWarn` 的「全部 / 部分」两支、`warnTip` 的第一段、`needsWork`。 */

/** 🆕 第四批：卡头那行**精简**警示的文案（只此一处）。
 *  🔄 🆕 第十一批就地改口径（用户 2026-10-01）：
 *
 *  ① **去掉开发口语**。原话是「不会装配：2 个工具缺数据出境口径 —— 展开这一行看怎么修」，
 *    用户点名要去掉「不会装配、看怎么修」这半句 —— 它把**用户少配了一项**说成了
 *    **系统坏了**（「装配」还是平台内部的黑话）。⇒ 前缀改「**配置缺失**」（在模板里，
 *     不在本函数里），句子改成"**谁**没设置**什么**"。
 *  ③ **不再复述点击动作**（用户拍的第 4 条）：卡片左边本来就有 ▸ 三角，
 *     ⛔ 别在这里写"展开卡片…"（模板里也不写）。
 *  🪦 **退役（2026-10-01）**：原来这里还有 ②（**区分「全部 / 部分」**：全部启用中的工具
 *  都缺口径时说「**全部** N 个」）以及它前面那个 `miss` 分支。判据 `missingEgress` 已删
 *  ⇒ 那一支恒不执行，整块随本批删净。⛔ 别加回来（它今天只会让这个函数恒回空串，
 *  而模板那层的 `v-if` 已经不看它了）。
 *
 *  🔴 **"要不要报"不在这里**：模板上它的 `v-if` 就是 `packGap(s)`（+ 一层"这张卡现在
 *  不是红色档"，见模板注释）。
 *  ⛔ 别把 `cardWarn` 放进任何 `v-if` —— 那样"文案函数一改，收起态的可见性跟着变"，
 *  一个纯展示的函数就悄悄变成了判据（装置里有专门一条断言钉这件事）。
 *  ⚠️ 措辞与 `packGap` 的整句**刻意不同**：这里是卡头的一行，⛔ 不要把整句塞进来。 */
function cardWarn(s) {
  return packGap(s) ? '一个能力包都没有' : ''
}

/** 🆕 第十一批：卡头那行黄色警示的 **tooltip**（用户拍的第 3 条：「hover 告警增加 tooltip
 *  说明缺口径的影响」）。🔄 同批晚些时候口径反转 ⇒ 它今天只解释**能力包**那一件。
 *
 *  🔴 它补的是**后果**，而那一行本身只说了**事实**：一个【启用】的能力包都没有 ⇒
 *  这些工具**一个都不会装配给模型**，而模型那边**不会报任何错**（这正是本屏 2026-09-30
 *  那次报障的真身：「加了工具却用不上」）。⚠️ 只解释影响，⛔ 不复述"点哪儿展开"。
 *  ⚠️ `:title` 是**纯文本**：⛔ 别写 markdown（星号会原样显示出来，本仓有先例）。
 *  🪦 **退役（2026-10-01）**：原来这里还有第一段（口径没表态 ⇒ 平台当作不允许 …）。
 *  判据已删 ⇒ 那一段恒不执行；⛔ 别加回来（它指的是一条不存在的闸门）。 */
function warnTip(s) {
  return packGap(s)
    ? '这个服务还没有任何一个【启用】的能力包 —— 装好了工具，模型那边仍然是空的。'
      + '展开这张卡，在「能力包」一节为它建一个'
    : ''
}

/** 有工具却**一个能力包都没有** —— ② 只做完 ① 时模型那边是空的。
 *
 *  🔴 **三态守卫是承重的**：`s.skills === null` 是"**这次没读到**"（后端没下发这个键），
 *  不是"这个服务没有包"。在那上面报警 = 对管理员说假话 ——
 *  而那正是本批要消灭的那类 bug（`fromApi` 的注释、`step5` 的三态断言同一条纪律）。 */
function packGap(s) {
  if (!Array.isArray(s.skills)) return ''
  if (!(s.tools || []).length || s.skills.length) return ''
  return `这个服务有 ${s.tools.length} 个工具，却没有一个能力包 —— 一个都不会被装配给模型。`
}

/** 够格建包、且**还没有**包的裸工具：勾了启用 + 没有指向它的包。
 *  🔄 **2026-10-01**：判据里原来还有 `&& t.data_egress`（未表态不给建包）。
 *  口径不再是准入条件之后那一项**恒为真**（空串在进屏时就被兜成 `DEFAULT_EGRESS`），
 *  留着它只会让下一个读代码的人以为"还有个口径条件要过"。
 *  ⚠️ 三态守卫（`Array.isArray`）**承重**：`skills === null` 是"这次没读到"，
 *  不是"这个服务没有包" —— 在那上面给按钮 = 让管理员对着一个可能已经存在的包再建一个。 */
function draftableTools(s) {
  if (!Array.isArray(s.skills)) return []
  /* 🔄 批 15：判据从"有没有一个包指向这个工具"变成"**这个工具在不在某个包的名单里**"
     —— 1:N 之后一个包能覆盖多个工具，`x.tool === t.name` 是个**恒为假**的判据
     （`x.tool` 现在是 `undefined`）⇒ 每个工具都算"还没有包"，「一键建包」会把这些
     已经被某个包封装着的工具**再各建一个新包**（D14 允许，但这里给出的理由是假的）。 */
  return (s.tools || []).filter(t => t.name && t.enabled
    && !s.skills.some(x => (x.tools || []).includes(t.name)))
}

/* ══ 🆕 2026-10-01 第八批：首屏摘要 + 风险排序 + dirty ══════════════════════════
   三件事共用**同一份判据**，所以放在一起 —— 这是本批唯一的承重设计：

   🔴🔴 `needsWork()` 是本屏**第三处**写出「配置缺失」那个条件的地方（另两处是卡头那行
   `.ext-card-warn` 和卡内那条 `.chat-banner.warn` 的 `v-if`）。⚠️🆕 第十一批之后这三处
   **不再逐字相同**：卡头那处多挂了一层 `&& !srvFailed(s)`（红色档优先，见模板注释）。
   同源关系现在是「**卡头 = 横幅那份条件原样 + 一层红色守卫**」—— `step5` (i)-3 按这个形状判。
   ⛔ **别把这三处合成一个也要小心** —— 前两处是**模板字面量**，装置按它们取锚点；
   这一处是**函数**，给摘要计数与排序用。
   🔴 **摘要计数用 `needsWork`（口径本身），⛔ 不用卡头那个"红色优先"的显示条件**：
   一个连不上的服务**仍然**是"需处理"的一项，把它从计数里抹掉就是让摘要替管理员
   瞒掉一条真实存在的配置缺口（而卡头不显示它只是"一次只说一件事"的排序，不是"它不存在"）。
   ⚠️ 代价是"同一条判据写了三遍"：所以 `step5` 的 ⑨ 组加了一条断言，
   数全文件这个源串**恰好出现 6 次**（模板 3 + 脚本 3，减掉 `function packGap(s)` 那一行；
   🔄 2026-10-01 口径反转后从"那份 `… || packGap(s)` 条件"改数 `packGap(` 的**调用点**）。
   改这里必须连那条断言一起看。
   🪦 **退役（2026-10-01）**：原来这里写的是 `missingEgress(s).length || packGap(s)`。
   左半边恒为假（见那对函数的墓志）⇒ 收成 `!!packGap(s)`。⛔ 别加回来。 */
function needsWork(s) { return !!packGap(s) }

/* 🔴 服务数取**屏上的卡数**（`cfg.servers.length`），⛔ 不是 `status.servers_configured`：
   摘要就在卡列的上方，两个数不一致的症状是"摘要说 3 个、我数到 4 张卡"。
   它与下面 `nTodo` 也才是同源的（"4 个服务里 2 项需处理"读得通）。 */
const nServers = computed(() => (cfg.value.servers || []).length)
const nTodo = computed(() => (cfg.value.servers || []).filter(needsWork).length)

/* 🆕 第三十九批：摘要里那截「最近一次失败」**只取第一句**。
   🔴 为什么必须截：`status.last_error` 是 `mcp_ext/errors.py::describe_exception()` 拼出来的
   **给模型看**的话，形如「外部工具 X 所在的服务暂时连不上（ConnectError）。**你可以基于已有
   信息作答，或换个不需要该工具的路径。**」—— 后半句是对**模型**的建议，摆到管理员首屏上
   既像平台在替他做决定，又把一行摘要撑成一段。
   ⚠️ 判据是**按句号切**（`indexOf('。')` 找不到 / 在开头就整串返回）：那串里除了句号没有别的
   可靠分隔符，⛔ 别改成按字数截（中英文与异常类名长度差太多，截出来的东西时好时坏）。
   ⛔ **别把这件事挪到后端去截** —— 同一串在 `agent/tools.py::empty_toolset_reason` 里
   要**整句**用（它拼的是给模型的 tool 不可用说明）。这一层是**显示口径**，只属于本屏。 */
const lastFail = computed(() => {
  const s = String(status.value.last_error || '').trim()
  const i = s.indexOf('。')
  return i > 0 ? s.slice(0, i) : s
})

/* ── 🆕 第九批：**拖拽定顺序**（替代上一批的 `sortedServers` / `riskTier`）──────────
   用户原话：「风险排序…**这个不需要**，支持拖拽排序…**顺序永远是顺序排列，别乱序**」。
   ⇒ 列表**永远**按 `cfg.servers` 的顺序渲染，系统不再自己重排 —— 上一批那套
   「需处理 > 失败 > 未检测 > 正常」连同 `riskTier` 一起删掉了（自动排序与"人定的顺序"
   是互斥的，留着它就会每次重算、把人拖的结果冲掉）。

   🔴🔴 **三个状态量的"没在拖"一律是 `null`，⛔ 不是 `''` 也⛔ 不是 `0`**：
   `0` 是**合法下标**（第一张卡），拿它当哨兵 ⇒ 症状是**第一张卡永远拖不动、其余全好**；
   用 `''` 则在 `0` 上做 `=== ''` 判空时看着对、一换成索引算术就露馅。比较一律写 `=== null`。
   （本仓栽过同款：`x or 60` 吞掉合法的 0。）

   ⚠️ 拖的是**下标**、落点也是下标。从 `dragstart` 到 `drop` 之间数组不会变
   （写回路径被 `saving` 挡住），所以下标在这一小段里是稳定的身份。 */
const dragSi = ref(null)          // 正被拖的卡（null = 没在拖）
const dragOverSi = ref(null)      // 当前悬停的落点，只为画那一圈提示环

function onDragStart(e, si) {
  dragSi.value = si
  if (e.dataTransfer) {
    e.dataTransfer.effectAllowed = 'move'
    /* 🔴 Firefox 不调 `setData` 就**根本不会启动拖拽**（值用不上，但这一步不能省）。 */
    e.dataTransfer.setData('text/plain', String(si))
  }
}
function onDragOver(e, si) {
  if (dragSi.value === null || dragSi.value === si) return
  e.preventDefault()                        // 不 preventDefault ⇒ 不会触发 drop
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'
  dragOverSi.value = si
}
/** 🔴 `dragleave` 会从**子元素**冒泡上来：指针只是从卡面移到卡里某行小字上，
 *  不判 `relatedTarget` 这层的话，落点环会一直闪（爬虫那边同一个坑、同一句判断）。 */
function onDragLeave(e, si) {
  if (dragOverSi.value !== si) return
  const to = e.relatedTarget
  if (to && e.currentTarget.contains(to)) return
  dragOverSi.value = null
}
async function onDrop(e, si) {
  e.preventDefault()
  const from = dragSi.value
  dragSi.value = null; dragOverSi.value = null
  if (from === null || from === si) return
  if (saving.value) return                  // 整份写入进行中：不收第二次结构性改动
  await moveServer(from, si)
}
function onDragEnd() {
  dragSi.value = null; dragOverSi.value = null
}

/** 把第 `from` 张卡搬到第 `to` 格（**插入**，⛔ 不是交换 —— 与爬虫那边的落位口径一致），
 *  然后**当场写回**（与卡头那颗「移除」同一条承诺：松手即入库，不用再点保存）。
 *
 *  🔴🔴 有**两个按「下标」记人的状态必须跟着清**，漏掉任何一个的症状都是"动的是隔壁那张"、
 *  而四个闸门全绿：
 *   ① `disarm()` —— 武装键是 `'srv:' + 下标`。拖完下标换了人，用户之前点亮的那颗红按钮
 *      **已经把"确认删除"交给别人了** ⇒ 他再点一下，删掉的是**另一张卡**；
 *   ② `probing.value = {}` —— 同理，"检测中…"也按下标记；不清的话正在转的那张换了位置，
 *      转圈留在原地（几秒后自愈，但那几秒在骗人）。
 *
 *  ⚠️ 失败**退回原顺序**：`save()` 失败时 `cfg` 一个字没动，所以把本地那次 `splice`
 *  摆回去就行 —— 与 `delServer` 同一条纪律（画面与库里永远一致），红字由 `save()` 给。 */
async function moveServer(from, to) {
  const arr = cfg.value.servers
  const before = arr.slice()
  const [moved] = arr.splice(from, 1)
  if (!moved) return
  arr.splice(to, 0, moved)
  disarm()
  probing.value = {}
  /* 🔴🔴 **拖拽成功后一个字都不说**（空串 = 静默；用户 2026-10-01：「**这种拖拽之后的提示
     信息不需要，删掉吧**」—— 原话面是那条 `✅ 已把服务调到第 N 位（只影响清单次序…）`）。
     为什么这条提示本来就是多余的：卡片在**松手那一刻已经在新位置**了（上面那次 `splice`
     是同步的），而这屏"存进去了"的常规回执落在**每张卡右上角那颗保存**上（🆕 第六十二批：
     原来是"标题行那颗"，它已经不在了 —— 拖拽走整份 `save()`，回执仍是那行绿字）。
     ⚠️ 空串 ≠ "失败也不说话"：`save()` 的 `catch` 那支照旧写红字（下面 `!ok` 还会把顺序
     摆回去）—— 静默的只有**成功**。
     ⚠️ 别顺手把它改成"只在失败时说"以外的任何形态：这一屏在拖拽这条路上的反馈契约就是
     「**画面即回执**」，补一句"已保存"等于把一次不需要确认的动作变成需要确认。
     📌 留档（将来若要重新加回提示，先读这段）：装配确实按 `cfg["servers"]` 的**顺序**逐个挂
     工具（`external_specs()` 顺序遍历 ⇒ 工具在模型那份清单里的排列次序跟着变），但**模型不是
     按位置挑工具的**，对回答的实质影响≈0 —— 所以那句提示当年刻意**没有**照抄"下一次问答
     即生效"（用户当场质疑过「这个顺序和回答关系应该不大吧」）。 */
  const ok = await save(arr, '')
  if (!ok) cfg.value.servers = before
}

/* ── dirty：**这张卡**真的改过时才显示**这张卡**的「保存」（FR-P0-03）──────────
   🆕 第六十二批：判据从"整屏脏"变成"每张卡各脏各的"（`cardDirty` / `platDirty`）。
   🔴 `dirty`（整屏那份）**留着**，消费者是「添加外部服务」那格的样式、`moveServer`
   的调用，以及 🆕 2026-10-24（O-1）的**离开守卫**（`canLeave` —— 离开时丢的正是
   **整屏**这一份，逐卡那份管不了这件事）——⛔ 别把它接回任何一颗保存按钮的门上
   （那会退回"一颗管全屏"）。
   🔴⛔ **不是**"把整份 `cfg` 序列化后比较"：`cfg` 里混着**会话字段**
   （`probeMsg`/`probeOk`/`probeAt`/`probeStale`/`flash`/`credentials_set`/`paramHints`/
   `toolReasons`）—— 检测一次、或者十秒后 `flash` 自己翻回 false，都会让整份 JSON 变化 ⇒
   按钮凭空冒出来。所以只挑**会进载荷的那些字段**（与 `serverPayload` / `platPayload`
   的映射逐项对齐）。
   🔴 与载荷一样的坑：`skills` 的三态（`null` = 这次没读到）**原样**进签名 ——
   读不到的一趟不该被当成"改过"。
   ⚠️ 它只影响**按钮显不显示**，⛔ 不参与任何写判断（写不写由 `save` / `saveOne` /
   `savePlatform` 自己决定）。 */
/* 🆕 第六十二批（用户：「保存按钮…应该放在对应编辑服务的表单当中…n 个服务清单编辑页
   里面都要有保存按钮」）⇒ **每张卡各有一颗保存**，于是签名也要**按卡切一份**。
   🔴 `srvSig` / `platSig` 是**唯一实现**，`docSig()` 由它们拼出来 —— ⛔ 别各写一遍：
   两处漂移的症状是"卡上的保存键不亮，而整屏 `dirty` 是真的"（或反过来），
   两种都**没有任何报错**，用户只会觉得"我改的东西存不进去"。
   ⚠️ 它们**只**决定按钮显不显示，⛔ 不参与任何写判断（写什么由 `serverPayload` 定）。 */
function platSig() {
  const c = cfg.value || {}
  return {
    e: c.enabled === true,
    a: (c.allowText || '').split('\n').map(x => x.trim()).filter(Boolean),
  }
}
function srvSig(s) {
  return {
    id: s.id || '', tr: isStdio(s) ? 'stdio' : 'http', en: s.enabled === true,
    url: s.url || '', cmd: s.command || '', args: s.args || '', cwd: s.cwd || '',
    /* 凭据行**原样**（含 `del` 与空行）：空行不进 `save()` 的载荷，所以"点了一下
       + 建出一行空的"不算改动 —— 但"把一个键删掉"算。 */
    cr: credRows(s).map(h => [h.k || '', h.v || '', h.del === true]),
    /* 🔴 第三格用 `|| DEFAULT_EGRESS`，与 `fromApi` **同口径**（2026-10-01）：
       两边不一致的症状是「一进屏保存键就是亮的」—— 而它按 `dirty` 判，用户会以为
       "什么都没改凭什么让我保存"。⚠️ 别改成 `|| ''`：那正是不一致的那一半。 */
    tl: (s.tools || []).map(t => [t.name || '', t.enabled === true,
                                 t.data_egress || DEFAULT_EGRESS, t.url_fields || '']),
    sk: Array.isArray(s.skills) ? s.skills : null,
  }
}
function docSig() {
  const c = cfg.value || {}
  return JSON.stringify({ ...platSig(), s: (c.servers || []).map(srvSig) })
}
/* 基线 = **最近一次与服务端一致的那份草稿**（`load()` 成功之后打一次，`save()` 内部
   也走 `load(true)` ⇒ 保存完自动回位）。⚠️ 初值是空串 ⇒ 首屏还没读到之前 `dirty`
   恒为 false（否则加载中就会闪一颗保存按钮出来）。 */
const _baseline = ref('')
const dirty = computed(() => _baseline.value !== '' && docSig() !== _baseline.value)

/* 🆕 第六十二批：**每张卡各一条基线**，与 `_baseline` **同时**在 `load()` / 重读里打。
   🔴 键必须**稳定**：`id` 有就用 `id`（改名只是改草稿里的字符串，位置随便挪都追得住），
   没有 id（新加的那张）才退回下标 —— 新卡在 `load()` 之后就不存在了，这个键只活到
   它被保存（而没 id 的卡压根保存不了，见 `saveOne`）。
   ⚠️ 为什么不用下标做键：本屏的服务清单**是可以拖动排序的**（`moveServer`）⇒ 下标
   一挪，两张卡的基线就互换了，症状是"拖一下之后两张卡的保存键一起亮"，而库里没变。 */
function srvKey(s, si) { return s && s.id ? ('srv:' + s.id) : ('new:' + si) }
const _baseCards = ref({})
const _platBase = ref('')
const platDirty = computed(() =>
  _platBase.value !== '' && JSON.stringify(platSig()) !== _platBase.value)
/** 这张卡自己脏不脏。⚠️ `_baseCards` 里没有这张卡 ⇒ **算脏**（保守）：能到这种状态的
 *  只有"`load()` 之后才新加的一张卡"，它确实还没保存过。⛔ 别反转成 `!== undefined`
 *  的那种写法 —— 那会让新卡从一开始就不亮保存键，而它恰恰最需要保存。 */
/* 🆕 2026-11-07：签名改**一次算全表**（computed）。原来模板里每张卡各调一次
   `JSON.stringify(srvSig(s))`，而本屏每一个按键都会整屏重渲染 ⇒ N 张卡 = N 次
   序列化，且其中**只有正在编辑的那张变过**。computed 在 `cfg` 不动时直接回缓存
   （编辑别的草稿、开关折叠面板都不重算）。
   ⚠️ 键仍走 `srvKey`（`id` 优先、没有 id 才退回下标）—— 与 `_baseCards` **同一份键**，
   两处各写一套的话，拖一下排序就会让两张卡的脏标记互换。 */
const _cardSig = computed(() => {
  const out = {}
  const sv = (cfg.value && cfg.value.servers) || []
  sv.forEach((s, i) => { out[srvKey(s, i)] = JSON.stringify(srvSig(s)) })
  return out
})
function cardDirty(s, si) {
  const k = srvKey(s, si)
  const base = _baseCards.value[k]
  return base === undefined || _cardSig.value[k] !== base
}

/** 工具行上那颗「新建能力包」的 `title` —— **一个判据派生**（与 `ExtSkillForm.submitHint`
 *  同一条纪律：按钮为什么这样，旁边就该有一句话）。
 *
 *  🔴 第三种情况是**新包的默认 ID 会撞上已有包**的警告：新建档的 ID 默认填成工具名
 *  （见 `ExtSkillForm._init()`），而 `onSkillSave` 是**按 id 替换**（`findIndex` + `splice`）
 *  ⇒ 对一个**已经有包**的工具直接点确定，会把那个包整份换成表单里的空白值
 *  （说明 / 入参规矩 / 结果收尾全丢，而保存提示是绿的）。
 *  ⚠️ 这里⛔ **不禁用按钮**：D14 明确允许一个工具挂多个包（`dupHint` 只是提示一句），
 *  禁用等于把它禁掉，而该说的是"ID 要改掉"、⛔ 不是"不许建"。 */
function newPackHint(s, name) {
  if (s.skills === null) return '没读到这个服务的能力包清单，现在建包会误删它们'
  if ((s.skills || []).some(x => (x.tools || []).includes(name))) {
    return '这个工具已经有能力包了。这里建的是新包，而 ID 默认填的是工具名 ——'
         + ' ID 与已有包重名时「确定」会把那个包整份替换掉，请先把 ID 改掉'
  }
  return '给这个远端工具建一个能力包（表单在本屏打开）'
}

/** 给上面那些工具各造一个**草稿**包（就地写进 `s.skills`，⛔ 不发请求）。
 *
 *  🔴 `id` 逐字等于**远端工具名**：后端合成包（`config_store._skills_from_tools`）用的
 *  就是这个命名，而装配名 `mcp__服务__包` 由它拼出 —— 于是 Trace 文案、成本标签、
 *  审计里的工具名与"老配置合成出来的包"**完全一致**（`_TOOL_NAME_RE` 与 `_SKILL_ID_RE`
 *  是同一条正则，工具名一定合法）。
 *  🔴 **默认 `enabled: true`**：生成一个停用中的包等于把本批要拆掉的那个隐形闸门原地
 *  装回去 —— 管理员点完按钮，模型那边还是空的。说明与规矩**留空**（那要人写），
 *  按钮的 `title` 里已写明"到列表里补、或把不想要的停用"。
 *  ⚠️ 写库仍走既有的 `save()` + 后端 `validate` —— 本函数只是草稿，别在这里发请求。 */
function draftPacks(s) {
  if (!Array.isArray(s.skills)) return
  for (const t of draftableTools(s)) {
    /* 🔄 批 15：草稿的形状跟着后端走 —— `tools: [<工具名>]`（⛔ 不是 `tool: str`）。
       一个是 1:1 时代的老形状，发上去后端 `_norm_skill_tools` 虽然还认（读侧兼容），
       但**本屏自己的读面**（`dupHint` / `draftableTools` / 那一行提示）读的是数组
       ⇒ 混着写就是"刚建的包在本屏看起来没生效"。 */
    s.skills.push({ id: t.name, tools: [t.name], enabled: true, name: '', icon: '',
                    description: '', allow_args: [], deny_args: [], needs_approval: false,
                    replayable: false, rules: {}, post: {} })
  }
}

/* 表单入口两个：每行裸工具一个（预填工具名）、服务块抬头一个（不预填）。
   🔴 `skills === null` 时**直接不做事**（按钮那边也 disabled 了，这里是第二道）：
   在一个"没读到"的位置上从零拼一个数组 = 把看不见的包全部删掉。

   🔴🔴 草稿的 `id` **必须留空**（`''`），能力包 ID 由 `ExtSkillForm._init()` 从工具名
   现填 —— ⛔ 别"顺手"在这里把它预填成 `tools[0]`：草稿的 `id` 正是那边 `isNew` 的判据
   （非空 = 已存在的包），一预填就被判成**编辑档** ⇒ 标题变成「编辑能力包」、ID 框
   `:disabled` 当场禁用 ⇒ ID 填不进去、「确定」永远灰。2026-09-30 用户报障
   「选择数据出境口径后，新建能力包时还是没有默认填充对应能力包 id……完全用不了」
   就是这一条；"默认填充"改在那边做，**一处**（`_init` + 选中工具那条 `watch`）。 */
function newSkill(sid, tool) {
  const sv = _srv(sid)
  if (!sv || !Array.isArray(sv.skills)) return
  /* 🔴🔴 `sv.tools` 是**归一化之后的数组**（`[{name,enabled,data_egress,url_fields}]`，
     由 `fromApi` 造出来 —— 本文件其余每一处都按数组用它：`.length` / `.some` / `v-for`）。
     这里**曾经**写的是 `Object.keys(sv.tools || {})`，而 `Object.keys(数组)` 给的是
     `["0","1","2",…]` **下标字符串** ⇒「封装的远端工具」下拉里是一串**数字**。
     2026-10-01 用户报障「为啥封装的远端工具会有数字，不应该直接关联对应的能力名称就好了吗」
     就是这个。⚠️ 它不只是难看：选中「3」⇒ `form.tools = ["3"]`，而 `"3"` 恰好过得了后端
     `_TOOL_NAME_RE`（`^[A-Za-z0-9_.\-]{1,64}$`）⇒ 保存返回 200、提示是**绿的**，
     然后在 `loader.py` 撞上 `skill["tool"] not in by_remote` ⇒ 这个包**永远装配不上**，
     界面上挂着「孤儿」徽章 —— 一路没有任何一处报错。
     ⚠️ `.filter(Boolean)`：工具行可以加空行（`s.tools.push({name:''})`），
     空名字进下拉就是一个**选中了也不知道是什么**的空选项。 */
  const toolNames = (sv.tools || []).map(t => t.name).filter(Boolean)
  skEdit.value = {
    sid, url: sv.url, tools: toolNames,
    hints: sv.paramHints || {},      // 检测过就是对方这一刻的入参清单；没检测过 = 空（回落自由填写）
    /* 🔄 批 15：预填的那一个工具包成**单项数组**（形状见 `draftPacks` 那条注释）。 */
    skill: tool ? { id: '', tools: [tool], enabled: false, name: '', icon: '', description: '',
                    allow_args: [], deny_args: [], needs_approval: false, replayable: false,
                    rules: {}, post: {} } : null,
  }
}

function editSkill(sid, sk) {
  const sv = _srv(sid)
  if (!sv) return
  /* 🔴 深拷一份再进表单：表单是"编辑 → 逐字段重建 → 交回"，直接传引用的话，
     取消（`@cancel`）时用户改的东西**已经写在列表对象上了**（`v-model` 是双向的）。 */
  /* 🔴 同 `newSkill()`：**必须是 `sv.tools` 那个数组的 `name`**，⛔ 不是它的下标
     （`Object.keys(数组)` = `["0","1",…]`，见上面那段）。两个入口共用一个坑，改一处没用。 */
  skEdit.value = { sid, url: sv.url, tools: (sv.tools || []).map(t => t.name).filter(Boolean),
                   hints: sv.paramHints || {}, skill: JSON.parse(JSON.stringify(sk)) }
}

/* 两击武装（`src/lib/arm.js`）：首击只点亮（红实底 + 「确认删除」），二击才从草稿里摘掉；
   4s 无第二击自动撤防。键用 `'skill:'+服务id+':'+包id`：同屏可能有多个服务下的同名包，
   只按包 id 会串。⛔ 这里**不发请求** —— 写库交给下面那颗保存按钮（见文件头的"单写点"）。 */
function delSkill(sid, sk) {
  if (!press('skill:' + sid + ':' + sk.id)) return
  const s = _srv(sid)
  if (!s || !Array.isArray(s.skills)) return
  s.skills = s.skills.filter(x => x.id !== sk.id)
  skEdit.value = null
}

function onSkillSave(sk) {
  const { sid } = skEdit.value || {}
  skEdit.value = null
  const s = _srv(sid)
  if (!s || !Array.isArray(s.skills)) return
  const i = s.skills.findIndex(x => x.id === sk.id)
  if (i >= 0) s.skills.splice(i, 1, sk); else s.skills.push(sk)
}

/* ── 🆕 第七批：服务级导出 / 导入 ──────────────────────────────────────────── */

function toggleSrvPick(sid) {
  const s = new Set(srvPicked.value)
  if (s.has(sid)) s.delete(sid); else s.add(sid)
  srvPicked.value = s
}

/* 走 `api()` + Blob（⛔ 不是一个 `<a href>` 直链：直链在 400 时会把浏览器
   导航到一页 JSON 错误上，用户看到的是「下载变成一个白屏」）。
   文件里**不含凭据** —— 所以回执里把这句话说出来，
   否则用户会以为这份文件就是全部家当。
   🔄 🆕 第四十批：原先还有一条「**不勾选任何服务 = 导出全部**」的旁路（那颗
   「导出全部」按钮就是靠它实现的）。那颗按钮按用户要求撤下 ⇒ 这里也一并删掉：
   留着的形态是"标签写着导出选中、真跑起来导出全部"，而屏上**看不出来**。
   ⇒ 没勾选就**什么都不做**（按钮那边也灰着，这是第二道）。 */
async function exportServers() {
  if (!srvPicked.value.size) return
  srvMsg.value = ''
  const items = [...srvPicked.value].join(',')
  try {
    const r = await app.api('/api/v1/admin/mcp-ext/servers/export'
      + '?items=' + encodeURIComponent(items), { _silent: true })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'mcp_servers_' + new Date().toISOString().slice(0, 10) + '.json'
    document.body.appendChild(a); a.click(); a.remove()
    /* 🔴 不能同步撤销（2026-11-07）：`click()` 只是**开始**下载，浏览器还没把 blob
       读走，此时 `revokeObjectURL` 会让这次导出一句话都没有地失败。
       与 `SkillUploadView` 同一口径：留足够长再撤销。 */
    setTimeout(() => URL.revokeObjectURL(url), 60000)
    srvOk.value = true
    srvMsg.value = `● 已导出勾选的 ${srvPicked.value.size} 个服务（不含凭据）`
  } catch (e) {
    srvOk.value = false
    srvMsg.value = '❌ ' + (e.message || '导出失败')
  }
}

/** 🔴 STDIO 那串「将在本机执行的命令」。模板那边走 `{{ }}` **插值**渲染（⛔ 绝不 `v-html`）：
 *  它是别人给的字符串，当 HTML 渲染等于把 `args` 里可控的内容当代码跑。
 *  ⚠️ 与 `stdioLine`（服务草稿的形状）**不是一回事**，⛔ 别硬合并：那个吃 `d.stdio.*`，
 *  这个吃导入判决里的 `{command, args}`。 */
function stdioCmdLine(d) { return [d.command].concat(d.args || []).join(' ') }

function pickSrvFile() { srvImpReport.value = null; if (srvFileEl.value) srvFileEl.value.click() }

async function onSrvFile(ev) {
  const f = (ev.target.files || [])[0]
  ev.target.value = ''                       // 同一个文件连选两次也要触发 change
  if (!f) return
  srvMsg.value = ''
  try {
    srvImpDoc.value = JSON.parse(await f.text())
  } catch (e) {
    srvImpDoc.value = null; srvImpReport.value = null
    srvOk.value = false; srvMsg.value = '❌ 这个文件不是合法的 JSON'
    return
  }
  doSrvImport(true)                          // 🔴 先预演：不写库、只给判决
}

async function doSrvImport(dry) {
  if (!srvImpDoc.value) return
  /* 🔴🔴 **共用 `saving`，⛔ 不许新开一个标志**：导入与 `save()` 是**同一条整份写路径**
     （`save_config` 是整份替换，谁最后写谁作数）。各拿一个标志的话，
     「导入进行中」点一下卡头「移除」⇒ 两份互相覆盖，而两次请求**都是 200** ——
     屏幕上什么都看不出来，只是少了一个服务。 */
  saving.value = true; srvMsg.value = ''
  try {
    const r = await app.api('/api/v1/admin/mcp-ext/servers/import', {
      body: { payload: srvImpDoc.value, dry_run: dry },
    })
    srvImpReport.value = await r.json()
    if (!dry) {
      srvOk.value = true
      srvMsg.value = '● 已导入，下一次问答即生效'
      srvImpDoc.value = null
      await load(true)                       // 重读：导入建的服务要立刻出现在列表里
    }
  } catch (e) {
    srvOk.value = false
    srvMsg.value = '❌ ' + (e.message || '导入失败')
  }
  saving.value = false
}

/* JSON Schema（MCP 的 `input_schema`）→ `[{name, required}]`。
   ⚠️ 判据宽松：对方给的 schema 未必规范（`properties` 可能没有、`required` 可能是 null），
   任何取不到的情况一律**返回空数组**——调用方把空数组当"不知道"，回落成自由填写，
   绝不当"这个工具没有参数"（那会让管理员看到一屏假警告）。 */
function paramsOf(schema) {
  const props = (schema && schema.properties) || {}
  const req = new Set(Array.isArray(schema && schema.required) ? schema.required : [])
  return Object.keys(props).map(n => ({ name: n, required: req.has(n) }))
}

/* 🆕 第四批：新加的服务卡**自己展开** —— 刚建出来就是要填的，让它收着等于多一次点击。
   🔴 这是一次**命令式动作**，不是折叠状态：`nextTick` 等 `v-for` 把新卡渲出来，写一次
   `.open = true` 就完事，不参与渲染、不会被读回（同族先例：`pickFile()` 里的 `fileEl.click()`）。
   ⛔ **别改成 `:open="!s.id"` / `:open="s._isNew"` / 任何绑定或 computed** —— 绑定的值一变真，
   Vue 就会去摘 `open`：用户往 ID 框打**第一个字**时卡片会当场弹回关闭。
   ⚠️ 取最后一张 = 新卡在列表末尾（`push`）；`scrollIntoView` 顺带把它带进视野。 */
async function addServer() {
  cfg.value.servers.push(newServer())
  /* 🔴 **按 `data-si` 点名**（⛔ 不用 `querySelectorAll(...)` 取末尾那个）：
     🆕 第九批撤掉自动排序后，渲染顺序 = 数组顺序 ⇒ 新卡（`push` 进去的）**确实**是最后一张 ——
     但"它一定在最后"是个**要跟着渲染规则一起维护**的假设（上一批它就不是了：空的卡落在
     「未检测」那一档的**中间**，那次的老写法会去展开**别人的卡**，症状是"点了添加、
     展开的是上面那张"，而四个闸门全绿）。按下标点名则只要 `v-for` 还带下标就永远指得住。
     ⚠️ `data-si` 挂在卡根上，与 `:key="si"` 是同一个数（就是它在 `cfg.servers` 里的下标）。 */
  const si = cfg.value.servers.length - 1
  await nextTick()
  const el = root.value ? root.value.querySelector('.ext-fold-card[data-si="' + si + '"]') : null
  if (el) { el.open = true; el.scrollIntoView({ block: 'nearest' }) }
}

/** 这张卡**够不够格写回去**（⛔ 这不是第二份校验，是一道**粗筛闸门**）。
 *
 *  与 `probe()` 那句"够不够格连一次"、以及后端 `validate` 的必填三项同一口径，
 *  但刻意写得**更松**：判不准时宁可**不自动保存**（退回草稿模型 + 说一句），
 *  ⛔ 也不要发一个注定 400 的请求 —— 那会变成"点了移除、卡片还在、还多一句红字"，
 *  比原来的毛病更难懂。
 *  ⚠️ 漏判的代价是**可控**的：真发出去被后端拒了，卡片照样留在原地、红字给出原因，
 *  屏幕与库里仍然一致（就是多一次点击）。
 */
function srvWritable(s) {
  return !!(s.id || '').trim()
    && (isStdio(s) ? !!(s.command || '').trim() : !!(s.url || '').trim())
}

/* 两击武装（`src/lib/arm.js`）：首击只点亮（红实底 + 「确认删除」），二击才真的移除；
   4s 无第二击自动撤防。原来是**原生 confirm**；键用行下标 —— 本列表按 `si` 增删。
   🆕 2026-10-01（用户：「为啥我点击移除了服务，再次刷新又出现了啊」）：
   二击之后 **当场写回**，⛔ 不再等底部那颗保存按钮 —— 原来那条路是"卡片从画面上消失、
   库里还在"，而**屏幕上看不出这个区别**，用户只能靠刷新才发现（那时已经晚了）。
   🔴 **成功才把它从画面上拿掉**：写回失败时卡片留在原地 —— 画面与库里**永远一致**。
   ⛔ 别反过来（先 `splice` 再发请求）：失败时就退回"屏幕上没了、库里还在"，
   而那正是用户报的这个现象。 */
async function delServer(i) {
  if (!press('srv:' + i)) return
  if (saving.value) return                       // 整份写入进行中：不收第二次结构性改动
  const s = cfg.value.servers[i]
  if (!s) return
  /* 🆕 第五批：浮层里挂着的正是这一张卡就顺手关掉 —— 否则它会继续显示一个**已经不在
     屏上**的服务的原文（那段文本本身没错，但"服务 N / 移除"都已经指不到它了）。
     ⚠️ 这句必须在 `splice` **之前**：切掉之后 `servers[i]` 就是**下一张**卡了。 */
  if (msgOpen.value === s) msgOpen.value = null
  /* 从没保存过的新卡（`newServer()` 播的 `id` 是空串）：库里**没有**它 ⇒
     只从草稿里拿掉、⛔ 不发请求。白写一次整份配置会顺手把别的草稿改动也落库，
     而用户只是想撤掉一张空卡。 */
  if (!s.id) { cfg.value.servers.splice(i, 1); return }
  const rest = cfg.value.servers.filter((_, k) => k !== i)
  if (!rest.every(srvWritable)) {
    /* 这一屏上还有没填完的卡 ⇒ 整份 PUT 必被后端 400 ⇒ 退回**草稿模型**（原来那套），
       并把"这次没落库"明说出来。⛔ 别静默 —— 那正是用户踩的那个坑。 */
    cfg.value.servers.splice(i, 1)
    /* ⚠️ 这句走 `{{ msg }}` **插值**（⛔ 不是 `v-html`）⇒ 别在这里写 markdown 星号，
       它会**字面显示**出来。同屏其它提示也都是纯文本。 */
    msg.value = '⚠️ 已从草稿里移除，但【没有写入】：这张屏上还有没填完的服务'
      + '（缺 id / 地址 / 启动命令）。把它补齐后按那张卡右上角的「保存」才会真正落库。'
    msgOk.value = false
    return
  }
  /* 成功 ⇒ `save()` 末尾那次重读已经让 `cfg` 整份换新、这张卡**自己就没了**
     （⛔ 这里不许再 `splice`：下标已经换了人）。失败 ⇒ `cfg` 原样，卡片留着。 */
  await save(rest, '● 已移除服务 ' + s.id + '，下一次问答即生效')
}

/** 🆕 第四十批：**删除选中** —— 把勾中的服务整批从配置里拿掉。
 *
 *  🔴 与 `delServer` **同一条纪律**，逐条照搬（⛔ 别以为"批量"就能省掉哪一条）：
 *    · **两击武装**，键 `'srv:batch'` —— 一次误点就是 **N 个服务**没了，而 `save()`
 *      是整份 PUT、撤不回来。⚠️ 键刻意不与 `'srv:' + 下标` 撞（下标是数字，
 *      永远拼不出 `'batch'`）⇒ 卡上那颗「移除」与本按钮**各自武装、互不串**。
 *    · `saving` 守卫：整份写入进行中不收第二次结构性改动。
 *    · 🔴 **走 `save()` 写回**（⛔ 不是本地 `splice` 了事）—— 那正是用户
 *      2026-10-01 报的「点击移除了服务，再次刷新又出现了」：屏上没了、库里还在，
 *      而**屏幕上看不出这个区别**。
 *    · 成功才从画面上消失（`save()` 末尾那次 `load(true)` 让 `cfg` 整份换新，
 *      被删的卡自己就没了；失败则 `cfg` 原样、卡留着）—— 画面与库里**永远一致**。
 *    · 「这一屏上还有没填完的卡 ⇒ 整份 PUT 必被 400」那道粗筛照旧，
 *      并明说"这次没落库"（退回草稿模型）。
 *
 *  ⚠️ 勾选集里只可能是在库里**有 id** 的服务 —— 卡头那颗 `.ext-pick` 对
 *  `!s.id`（`newServer()` 播的空串）是 `:disabled` 的。少了那道禁用，
 *  这里会连带删掉所有还没保存过的新卡，而用户勾的只是其中一张。
 */
async function delPicked() {
  if (!press('srv:batch')) return
  if (saving.value) return
  const ids = new Set(srvPicked.value)
  if (!ids.size) return
  const rest = cfg.value.servers.filter(s => !ids.has(s.id))
  if (!rest.every(srvWritable)) {
    /* 同 `delServer`：整份 PUT 必被后端 400 ⇒ 退回**草稿模型**，并把"没落库"说出来。
       ⚠️ 走 `{{ msg }}` **插值**（⛔ 不是 `v-html`）⇒ 别在这里写 markdown 星号。 */
    cfg.value.servers = rest
    const n = cfg.value.servers.length
    msg.value = `⚠️ 已从草稿里移除这 ${ids.size} 个服务（现有 ${n} 个），但【没有写入】：`
      + '这张屏上还有没填完的服务（缺 id / 地址 / 启动命令）。'
      + '把它补齐后按那张卡右上角的「保存」才会真正落库。'
    msgOk.value = false
    return
  }
  await save(rest, `● 已移除 ${ids.size} 个服务，下一次问答即生效`)
}

/** 那次检测发生在多久以前（后端给的 unix 秒 → 人话）。
 *
 *  ⚠️ 用了**本机时钟**算差值：回执的 `at` 来自服务端、渲染在浏览器里。两者是**同一个
 *  平台的同一台机器**（SPA 由后端自己发）⇒ 正常的部署里就是同一个时钟。
 *  真被调得离谱时最坏也只是"刚刚"与"3 分钟前"写得不准，**不影响"过期没过期"**
 *  （那个判断在后端，见 `probe_state.for_api` 的 `stale`）—— 这是刻意的分工。 */
function probedAt(at) {
  const t = Number(at) || 0
  if (!t) return ''
  const secs = Math.max(0, Math.floor(Date.now() / 1000 - t))
  if (secs < 60) return '刚刚'
  if (secs < 3600) return Math.floor(secs / 60) + ' 分钟前'
  if (secs < 86400) return Math.floor(secs / 3600) + ' 小时前'
  const d = new Date(t * 1000)
  const hm = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0')
  const sameDay = (a, b) => a.getFullYear() === b.getFullYear()
    && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
  const now = new Date()
  if (sameDay(d, now)) return hm
  if (sameDay(d, new Date(now.getTime() - 86400000))) return '昨天 ' + hm
  return (d.getMonth() + 1) + '月' + d.getDate() + '日 ' + hm
}

/** 卡片头部那颗**状态胶囊**（2026-09-30 第二批，PRD §4.3.2 / §8.2）。
 *
 *  🔴 **四态全部由回执派生**（`probeMsg` / `probeOk` / `probeStale` / `probeAt`），
 *  **本函数不自己判"过没过期"** —— 那是后端的 `stale`（一个时钟）。
 *  ⚠️ 🆕 **翻案**（同一天，PRD §8 第 ⑦ 条）：回执已由后端记着（进程内 + 时间戳，
 *  `mcp_ext/probe_state.py`）⇒ 刷新 / 换人 / 换机器进屏**都还在**，不再是会话态。
 *  这里改的是文案：⛔ 别再说"后端不存这个状态"（那是**假的**了，而且会让管理员
 *  在结果其实还在时反复重测 —— 本屏每一次检测都是一次真出站请求）。
 *  🔴 ⛔ **别拿 `status.servers_ready`（全局数字）当每卡状态**：它是平台级合计，
 *  与"这一张卡的这一次检测"根本不是一件事（PRD §1④ 逐字点了这条）。
 *  🔄 🆕 **第五批就地翻案**：它以前"只是回执、不是落点"（落点是卡片下方那行 `.ext-msg`）。
 *  那行改成 10 秒瞬态之后，**落点搬到这颗胶囊自己身上**（点开是浮层，可选中复制）⇒
 *  四条 tooltip 都要写明"点开看"，⛔ 再写"在卡片下方的红字里"就是**假话**了。
 *  ⚠️ ⛔ 别把 `probeMsg` 塞进 `title` 当作替代 —— 那就又变成"悬停才看得见"
 *  （`task_end_truthfulness` 那批踩过同款的坑）。 */
function probeChip(s) {
  if (!s.probeMsg) {
    return { cls: 'unk', text: '未检测',
             title: '还没有检测过这个服务 —— 点右边的「检测」连一次（这会真的拨一次它）' }
  }
  const ago = probedAt(s.probeAt)
  if (s.probeStale) {
    /* 🔴 过期 ⇒ **中性档**，⛔ 不是红：这句话已经不该再当结论了。
       染红等于把"很久以前失败过"说成"现在不通"（满屏红 = 没有红）。
       那段原文**仍然在**（点胶囊看得到）—— 它是**那一刻的记录**，与"现在通不通"是两件事。
       🆕 第五批：卡片下方那一行早就自己走了（只活 10 秒），原文改由胶囊承载。 */
    return { cls: 'unk', text: '⏱ 上次检测 ' + ago,
             title: '这条检测结果已经超过 24 小时，不再当作结论（对方可能早就恢复了，'
                  + '也可能刚坏）—— 点「检测」按现在的配置重来一次' }
  }
  if (s.probeOk) {
    /* 🆕 2026-10-01（第 12 批补记）：用户「**svg 从对勾换成圆吧**」⇒ `✅` → `●`。
       🔴 理由是**同一枚胶囊里两套字形**：旁边 `.ext-dim` 那句「`● 启用中` / `○ 未启用`」
       本来就是**印刷体圆点**，而 ✅ 是系统**彩色 emoji**（大小/基线/色相都不由本页 CSS 管）
       ⇒ 一行里两种"点"、emoji 那枚还比正文胖一圈。换成 `●` 之后三档共用同一套字形：
       `●` 正常 / `❌` 失败 / `⏱` 过期。⚠️ ⛔ 只换**这一颗**（用户点的是它）——
       `❌` / `⏱` 那两档是**另一个取舍**，没拍之前别顺手一起动。 */
    return { cls: 'ok', text: '● 连接正常 · ' + ago,
             title: '检测结果：连通（' + ago + '）。点这颗胶囊看这次检测的原文'
                  + '（对方提供了几个工具、STDIO 实际起的命令 —— 可选中复制）。'
                  + '结果由平台记着，刷新页面 / 换个管理员进来都还在；'
                  + '改动连接配置（地址、启动命令、凭据）并保存后会重新变成「未检测」' }
  }
  return { cls: 'err', text: '❌ 连接失败 · ' + ago,
           title: '检测结果：失败（' + ago + '）—— 点这颗胶囊看完整原文（可选中复制）。'
                + '结果由平台记着，刷新页面 / 换个管理员进来都还在；'
                + '改动连接配置并保存后会重新变成「未检测」' }
}

/** 🆕 第十一批：这张卡现在是不是**红色档**（连接失败）。
 *
 *  🔴 用户 2026-10-01 拍的第 2 条：「红色 = 服务连接失败（**整体不可用**）；
 *  黄色 = 缺口径（连通正常、工具无法给 Agent 使用）—— **两类问题分开展示，不要混淆**」。
 *  于是卡头那行黄色警示多了一层守卫：**红色档优先，一次只报一件事**。
 *
 *  🔴🔴 **它刻意是 `probeChip` 的一层壳，而不是自己再判一次**：四态（未检测 / 过期 /
 *  正常 / 失败）的派生只准有**一处**，第二处就是漂移的起点 —— 那种漂移的症状是
 *  「胶囊显示红的、黄线照样在」或反过来，而屏上**两边看着都"有道理"**。
 *  ⛔ 别把它展开写成 `!s.probeStale && !s.probeOk …`。 */
function srvFailed(s) { return probeChip(s).cls === 'err' }

/** 探针响应 → **回执**。🔴 形状与后端 `probe_state.record` 存下的那条**逐键相同** ——
 *  那是本功能的契约（`probeMsgOf` 只认这一种输入，见它的注释）。
 *  ⚠️ `tools` 只取**个数**：清单本身是**发现结果**，⛔ 不进回执、不进 `fromApi`
 *  （它有自己那条 TTL 通道，塞进来就是第二份事实源）。 */
function receiptOf(d) {
  return {
    ok: d.ok === true,
    error: d.error || '',
    transport: d.transport || 'http',
    stdio: d.stdio || null,
    tool_count: (d.tools || []).length,
  }
}

/** 回执 → 那一句人话（成功 / 失败两个分支都在这里）。
 *
 *  🔴 **`probe()` 与 `fromApi()` 共用这一份**，⛔ 别各拼一遍：漂移的形态是
 *  「刷新之后那句红字」与「当场看到的」不一样 —— 而两处**都看着对**，
 *  只有同一台机器上前后对比才看得出来。 */
function probeMsgOf(r) {
  const d = r || {}
  const line = stdioLine(d)
  if (d.ok !== true) {
    return '❌ ' + (d.error || '检测失败') + line
      + (d.transport === 'stdio' ? '（子进程自己的报错原文在服务端日志里）' : '')
  }
  return '● 连通，对方提供 ' + (d.tool_count || 0) + ' 个工具' + line
}

/** STDIO 服务「实际起了什么」那一行（成功/失败**两个分支共用**）。
 *
 *  🔴 失败的探针**同样**要回显它：`uvx` 不在 PATH、参数名敲错、工作目录不存在，
 *  这三件事的症状都是同一句 `FileNotFoundError: [Errno 2]` —— 不回显 argv 就只能猜
 *  （用户原话就是「显示 调用外部工具 yfinance-mcp 未成功（FileNotFoundError）」）。
 *  ⚠️ 只回**环境变量的个数**，绝不回值：`GET` 都把 env 打成掩码了，探针不能成为
 *  一条绕开它的洗白路径。⛔ 两个分支共用这一个函数（各写一份必然漂移）。 */
function stdioLine(d) {
  if (d.transport !== 'stdio' || !d.stdio) return ''
  const names = d.stdio.env_names || []
  return '（STDIO：' + [d.stdio.command].concat(d.stdio.args || []).join(' ')
    + (d.stdio.cwd ? ' · 工作目录 ' + d.stdio.cwd : '')
    + ' · 环境变量 ' + (names.length ? names.length + ' 个' : '未声明') + '）'
}

async function probe(s, si) {
  const stdio = isStdio(s)
  /* ⚠️ 按传输判"够不够格连一次"，与后端 `_require_connection_fields` 同一口径：
     STDIO 的服务**没有地址这一说**（`url` 恒为空串）⇒ 在这里要求地址 = 永远点不动。 */
  if (!(s.id || '').trim() || (stdio ? !(s.command || '').trim() : !(s.url || '').trim())) {
    setProbeMsg(s, '❌ 请先填写服务 ID 与' + (stdio ? '启动命令' : '地址'), false)
    /* 这一句是**本地**的拦下（连请求都没发）⇒ 后端没有回执 ⇒ 时间戳摆到"刚刚"，
       否则胶囊会拿上一条回执的时刻去说「3 分钟前」而底下挂着一句格式错误提示。 */
    s.probeAt = Math.floor(Date.now() / 1000); s.probeStale = false
    return
  }
  probing.value = { ...probing.value, [si]: true }
  /* 开跑先把上一次那行清掉（它十秒才自己走，而这里已经是一次新的检测了）。
     ⚠️ 这处**直接赋值**是**故意**的：`flashMsg` 会把它重新打开 —— 走后门等于
     "开跑就把旧消息又显示十秒"。旧行由 `probeMsg === ''` 自己消失。 */
  s.probeMsg = ''; s.probeOk = false
  try {
    /* 🔴 交叉字段**一个都不发**：stdio 发 `env`（不发 `headers`/`url`），http 反过来。
       后端 `validate` 对"填了另一侧的字段"是 400（探针不校验，但两条路的载荷必须同形，
       否则会出现"检测能过、保存报 400"）。 */
    const body = {
      id: s.id.trim(), transport: stdio ? 'stdio' : 'http',
      tools: toolsOf(s),
      ...(stdio
        ? { command: (s.command || '').trim(), args: splitLines(s.args),
            cwd: (s.cwd || '').trim(), env: envOf(s, true), url: '' }
        : { url: (s.url || '').trim(), headers: headersOf(s, true) }),
    }
    const r = await app.api('/api/v1/admin/mcp-ext/probe', { method: 'POST', body })
    const d = await r.json()
    /* 🆕 回执的**时间戳与过期旗**（胶囊那颗）。`at` 用本机时钟 —— 与后端记下的
       那一条是同一台机器（SPA 由后端自己发），"过期"则由后端的 `stale` 说（见 `probedAt`）。 */
    s.probeAt = Math.floor(Date.now() / 1000)
    s.probeStale = false
    if (!d.ok) {
      /* 🔴 那句原文（含失败**也**要回显的 argv、以及 stdio「去哪看子进程报错」的指路）
         现在住在 `probeMsgOf` 里，与 `fromApi` 读回执时**共用同一份**；
         🆕 第五批起**必须**走 `setProbeMsg` —— 直接赋值 = 这一行永不消失。 */
      setProbeMsg(s, probeMsgOf(receiptOf(d)), false)
    } else {
      /* 🔴 只读性 / 副作用**不是装配条件**（D24）：`eligible` 只看"勾了启用 + 表态了口径"。
         `side_effect` 是**对方自己说的**，所以这里如实回显三态，不当闸门用。
         只有 `write`（逆着对方利益说的话，唯一值得信的那半边）才给一句提醒。 */
      const SE = { read: '只读', write: '对方标为可写', unknown: '未声明只读性' }
      const reasons = {}, notes = {}, hints = {}
      ;(d.tools || []).forEach(t => {
        reasons[t.name] = (t.eligible ? '● 可装配' : ('⚠ ' + (t.reason || '不可用')))
          + ' · ' + (SE[t.side_effect] || SE.unknown)
        if (t.note) notes[t.name] = t.note
        hints[t.name] = paramsOf(t.input_schema)
        if (!s.tools.some(x => x.name === t.name)) {
          /* 检测新发现的工具：同样播 `DEFAULT_EGRESS`（同上面「手工添加」那条注释）。 */
          s.tools.push({ name: t.name, enabled: false, data_egress: DEFAULT_EGRESS, url_fields: '' })
        }
      })
      s.toolReasons = reasons; s.toolNotes = notes; s.paramHints = hints
      /* 那句话（含 STDIO 实际起子进程的那串 argv —— `args` 只有这里能看到结果）
         住在 `probeMsgOf` 里，与 `fromApi` 读回执时**共用同一份**；
         `probeOk` 也由 `setProbeMsg` 一并落（⛔ 别在这行再写一次）。 */
      setProbeMsg(s, probeMsgOf(receiptOf(d)), true)
    }
  } catch (e) {
    /* ⚠️ 走到这里连**回执**都没有（请求本身没发出去 / 500）⇒ 后端的 `probe_state`
       里也没有这一条 ⇒ 刷新之后它会回到「未检测」。这是对的：
       没有回执就不该装作有。 */
    setProbeMsg(s, '❌ ' + (e.message || '检测失败'), false)
  }
  probing.value = { ...probing.value, [si]: false }
}

/** 🆕 第六十二批：**整屏唯一的 `PUT` 收发点** —— 整份 / 平台两格 / 单个服务三条写路径
 *  共用这一个函数，⛔ 别在别处再写 `method: 'PUT'`。
 *  🔴 那份 `_silent` 的理由（2026-10-01 用户：「为啥拖拽我看屏幕上方还有运行进度一样的，
 *     看上去像是卡顿……不能静默吗，让用户察觉不到」）现在住在这里，三条路径一起沾光：
 *     · 那条线**不是本屏画的** —— 它是 `App.vue` 里那条全局 2px 指示条
 *       （`v-if="app.busy > 0"`，`position:fixed;top:0`，全宽、accent 色），由 `stores/app.js`
 *       的 `busy` 计数驱动，且 **200ms 之后才亮**（短请求根本看不见）；
 *     · 本屏唯一能让它亮的就是这几发 PUT（`load()` / 两条导出端点早就是 `_silent` 了）；
 *     · 本屏**不需要**它：每个调用点都已经有本地反馈（发起处那颗按钮变「保存中…」并
 *       `:disabled`；导入那节写着「正在处理…」）。拖拽尤其 —— `moveServer` 是先 `splice`
 *       本地再 `await`，卡片在松手那一刻**已经到位了**，屏幕上没有任何东西在等这一发请求。
 *  ⚠️ `_silent` **只管那条线**，⛔ 不是"不报错"：401 跳登录、非 2xx 抛错（`app.js` 的
 *     `api()` 里那两条）都在 `_silent` 之外，照旧生效。
 *  ⚠️ **它不缩短等待**：这几发在服务端会**有界地预热一次发现缓存**（`loader.refresh()`
 *     逐个真连启用中的服务，stdio 还会现起子进程，`_WARM_TIMEOUT=20s`）⇒ 该等还是等，
 *     只是不再挂一条"有人还在等"的暗示。 */
async function _put(path, body) {
  return app.api(path, { _silent: true, method: 'PUT', body })
}

/** 平台那两格的载荷（总开关 + 内网白名单）。
 *  🔴 **只有这两格**：`PUT /platform` 后端会**把服务清单逐条原样保留**（读库里那份、
 *  只盖这两个键）—— ⛔ 别顺手把 `servers` 也塞进来，那会让这条路径又变回一次整份覆盖。 */
function platPayload() {
  return {
    enabled: cfg.value.enabled === true,
    internal_host_allowlist: splitLines(cfg.value.allowText),
  }
}

/** 一个服务的**写回载荷** —— 唯一实现。🔴 整份 `save()` 与单卡 `saveOne()` **共用这一份**：
 *  两份各写一遍的漂移形态是"整份保存带 `skills`、单卡保存不带" ⇒ 单卡保存会把这个服务的
 *  能力包**静默删光**（返回 200、提示是绿的）。
 *
 *  `skills` 与 `tools`: **必须整份回环**（2026-09-29 本屏拿回了编辑面）。
 *  `config_store.save_config` 的语义是**按键在不在**分岔：载荷**带** `skills` ⇒ 整体替换这个
 *  服务的能力包；**缺键** ⇒ 原样保留库里的（`config_store.py:734-759`）。
 *  🔴 两面都是坑，所以用**条件展开**，⛔ 不是无条件属性：
 *    · 写 `skills: []`（或 `s.skills || []`）= 把平台**全部能力包删掉**，而保存返回 200、
 *      提示是**绿的**；
 *    · 写 `skills: s.skills` 而 `s.skills === null`（这次**没读到**）⇒ 发的是一个 `null`，
 *      后端按"带键"处理 ⇒ 同样是**静默清空**。
 *  ⇒ 判据只有一个：**读到了才带上**（`Array.isArray`）—— 读不到就走"缺键=保留"。
 *  ⚠️ 对称的坑在 `tools` 上更狠：那个键**没有**"缺键=保留"的保护 ⇒ 它必须继续整份发。
 *
 *  🔴 **按传输条件展开**，⛔ 不是无条件属性。后端 `validate` 对"填了另一侧的字段"是 400
 *  （stdio 条目带 `url`/`headers` ⇒ 整份配置保存失败）。所以：
 *    · stdio ⇒ 发 `command/args/cwd/env`，**不发** `url`/`headers`；
 *    · http  ⇒ 发 `url`/`headers`，**不发**那四个。
 *  ⚠️ `transport` 两边都要发（它决定后端读哪一组，缺键 = http）。 */
function serverPayload(s) {
  return {
    id: (s.id || '').trim(), enabled: s.enabled === true,
    transport: isStdio(s) ? 'stdio' : 'http', tools: toolsOf(s),
    ...(isStdio(s)
      ? { command: (s.command || '').trim(), args: splitLines(s.args),
          cwd: (s.cwd || '').trim(), env: envOf(s, false) }
      : { url: (s.url || '').trim(), headers: headersOf(s, false) }),
    ...(Array.isArray(s.skills) ? { skills: s.skills } : {}),
  }
}

/** 只把**刚保存的那一张**重读回来，⛔ **不打整份 `load(true)`**。
 *
 *  🔴 这是"每张卡各存各的"的**承重部分**：`load()` 里是 `cfg.value = fromApi(d)` —— 整份换掉。
 *  单卡保存之后走它，会把**其他卡上还没保存的改动**一起丢掉，而那些改动在屏幕上**看不出来**
 *  （输入框里的字直接变回旧值，用户只会觉得"我改的东西怎么没了"，且**没有任何报错**）。
 *  ⚠️ 反过来说，只换这一张也意味着**别处的服务端变化不会自动进来** —— 这是对的：本屏是单
 *  管理员的配置面，"我点了保存"只该刷新我保存的那一张。
 *  🔴 走 GET 而不是拿 PUT 的返回体：那条返回体只有 `{status, status_detail}`，**不带配置** ⇒
 *  拿它回填只能填一半（凭据掩码 / `credentials_set` / 探针回执全在 GET 里）。
 *
 *  @param kind `'plat'` = 平台那两格；其余 = 单个服务
 *  @param sid  服务 id（`kind === 'plat'` 时忽略）
 */
async function _reloadOne(kind, sid) {
  try {
    const d = await (await app.api('/api/v1/admin/mcp-ext', { _silent: true })).json()
    const fresh = fromApi(d)
    if (kind === 'plat') {
      /* ⚠️ 就地改这两个字段（⛔ 别 `cfg.value = fresh`）：服务清单上还没保存的改动全在
         `cfg.value.servers` 里，整份换掉就是上面那条注释说的那个坑。 */
      cfg.value.enabled = fresh.enabled
      cfg.value.allowText = fresh.allowText
      _platBase.value = JSON.stringify(platSig())
    } else {
      const i = cfg.value.servers.findIndex(x => (x.id || '') === sid)
      const g = fresh.servers.find(x => (x.id || '') === sid)
      if (i >= 0 && g) cfg.value.servers.splice(i, 1, g)
      /* 🔴 基线跟着这张卡走。⚠️ 用**读回来的那个对象**算签名（`g`），⛔ 不是本地草稿 `s` ——
         拿草稿算等于"自己给自己盖章"：库里的值与你刚发的不同（后端归一过 `url`、或
         `skills` 被拒收）时按钮会灭，而下次 `load()` 一眨眼又亮起来。 */
      if (g) _baseCards.value = { ..._baseCards.value, [srvKey(g, i)]: JSON.stringify(srvSig(g)) }
    }
    status.value = d.status || {}
    orphans.value = d.orphans || {}
  } catch (e) {
    /* 🔴 重读失败**不影响保存结果**（后端那一次已经落库了，`msg` 里刚写的那行绿字保留）。
       ⛔ 别在这里回滚基线与本地草稿 —— 那会让"保存成功、界面说没保存"。
       ⚠️ 代价：这一张卡上的凭据掩码 / 探针胶囊停在旧值，下一次 `load()` 自然归位。 */
    msg.value = '⚠️ 已保存，但重新读取失败：' + (e.message || '')
    msgOk.value = false
  }
}

/** 🆕 第六十二批 · 平台卡上那颗保存：**只存总开关与内网白名单**。
 *  🔴 各服务卡上还没保存的改动**一个字都不动**（后端 `/platform` 保证逐条原样保留）。 */
async function savePlatform() {
  saving.value = true; msg.value = ''
  try {
    const d = await (await _put('/api/v1/admin/mcp-ext/platform', platPayload())).json()
    msg.value = '● 已保存，下一次问答即生效'; msgOk.value = true
    if (d.status_detail) status.value = d.status_detail
    await _reloadOne('plat')
    saving.value = false
    return true
  } catch (e) {
    msg.value = '❌ ' + (e.message || '保存失败'); msgOk.value = false
    saving.value = false
    return false
  }
}

/** 🆕 第六十二批 · 服务卡上那颗保存：**只存这一个服务**（`PUT /servers/{id}`）。
 *  🔴 走这条而不是整份 `save()`：整份会把**其他卡上还没保存的改动一起写进库**，
 *  而那正是用户不想要的 —— "我只想存这一张"。 */
async function saveOne(si) {
  const s = cfg.value.servers[si]
  if (!s) return false
  const sid = (s.id || '').trim()
  /* 🔴 没 id 的新卡发不出去：路径是 `/servers/{id}`，空 id 会打到 `/servers/`（404）。
     模板那颗按钮已经 `:disabled` 了，这里再挡一层 —— ⛔ 别指望"按钮禁用了就没事"，
     禁用只挡鼠标。 */
  if (!sid) {
    msg.value = '❌ 这张卡还没有 ID —— 先给它一个再保存'; msgOk.value = false
    return false
  }
  saving.value = true; msg.value = ''
  try {
    const d = await (await _put('/api/v1/admin/mcp-ext/servers/' + encodeURIComponent(sid),
                                serverPayload(s))).json()
    msg.value = '● 已保存，下一次问答即生效'; msgOk.value = true
    if (d.status_detail) status.value = d.status_detail
    await _reloadOne('srv', sid)
    saving.value = false
    return true
  } catch (e) {
    msg.value = '❌ ' + (e.message || '保存失败'); msgOk.value = false
    saving.value = false
    return false
  }
}

/** **整份**写回（「保存全部更改」、「移除即保存」、拖拽排序共用）。
 *  🆕 第六十二批：⛔ 它**不再是**"整屏唯一的写回路径" —— 每张卡有自己那颗按钮，走的是
 *  `saveOne` / `savePlatform`（只写一格）。这一条留给"我确实要把整份交出去"的场合：
 *  删除服务、拖动排序、导入之后的落库。
 *
 *  @param servers 要写回去的服务清单；不给 = 当前草稿。**只有 `delServer` 会传**
 *                 （传的是"去掉刚删那一条"之后的清单）。
 *  @param okText  成功提示。**空串 = 成功后一声不吭**（`msg` 被写成 `''`，而模板那行是
 *                 `v-if="msg"` ⇒ 什么都不渲染）—— 目前只有拖拽用这一档，理由见 `moveServer`。
 *                 ⚠️ 它**只管成功那一支**：`catch` 里那条红字与它无关。
 *  @returns 是否写成功（`delServer` 靠它决定那张卡留不留）。
 *
 *  ⚠️ **模板里必须写 `@click="save()"`，⛔ 不能写 `@click="save"`** —— 后者会把
 *  `MouseEvent` 当成第一个实参传进来，而它**是个真值对象** ⇒ `servers.map` 当场炸。
 *  （所以这里再加一层 `Array.isArray` 兜底：签名一旦被误用，宁可退回草稿也别发一个
 *  形状怪异的载荷。）
 */
async function save(servers = null, okText = '● 已保存，下一次问答即生效') {
  saving.value = true; msg.value = ''
  const list = Array.isArray(servers) ? servers : cfg.value.servers
  try {
    const r = await _put('/api/v1/admin/mcp-ext',
      { ...platPayload(), servers: list.map(serverPayload) })
    const d = await r.json()
    msg.value = okText; msgOk.value = true
    if (d.status_detail) status.value = d.status_detail
    /* 🔴 重读之后 `cfg.value` 是**整份换掉**的（不是就地改）⇒ 调用方 ⛔ 别在 `save()`
       返回后再去 `splice` 那张卡：下标已经换了人，删掉的是**下一张**。
       「移除即保存」正是靠这一次重读让卡片自己消失的（它已经在库里没了）。 */
    await load(true)                   // 静默重读：凭据回显、探针状态都回到服务端口径
    saving.value = false
    return true
  } catch (e) {
    msg.value = '❌ ' + (e.message || '保存失败'); msgOk.value = false
    saving.value = false
    return false
  }
}

onMounted(() => load())
</script>
