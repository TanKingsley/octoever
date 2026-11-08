<template>
  <div class="wb-cfg">
    <div class="wb-cfg-head">
      <strong>Agent 配置</strong>
      <span class="wb-cfg-space" title="这一栏的配置只作用于这个空间">{{ spaceLabel }}</span>
      <button class="wb-cfg-fold" title="收起配置栏" @click="$emit('collapse')">
        <span v-html="Icons.chevronRight" class="wb-cfg-fold-ico"></span>
      </button>
    </div>

    <div class="wb-cfg-body">
      <!-- ══ 分组 1 · 提示词 ══════════════════════════════════════════════
           PRD 分组 1。后端那份东西在 `PromptTemplate` 表（`agent_default_<md5(tenant)[:6]>`
           一行）+ `deps.py::get_aux_prompt` 的惰性种子化里。
           🔴 **本组走 `/agent/prompt` 那三个端点**，⛔ 不是管理后台那个「提示词模板」屏：
           写面刻意**只放一处**（设计稿 §8.4「别在两处各放一份写面」）。

           🔴 **编辑面只回显提示词本身**：`loop.py` 每轮现拼
           `_agent_sys_prompt(tid) + _tool_catalog(specs)`，工具清单**运行时生成**、
           **不是模板的一部分**。弹窗里若把清单也回显，用户一保存就把它冻进模板 ——
           而种子提示词是客户资产（见 `docs/archive/agent-tools-design.md`）。
           ✅ 服务端守着同一条线，且有一把哨兵用例钉着
           （`test_agent_prompt_api.py::test_get_never_echoes_the_runtime_tool_catalog`）
           ⇒ 前端**只管别自己拼**，不需要再做一次防御。 -->
      <!-- 🔴 **默认收起**（2026-10-01 用户：「还有提示词和记忆设置都默认折叠吧」）。
           本栏六组里**只有**「外部能力包」与「知识库」两组默认摊开 —— 那两组是
           "进来就要动手选"的；这四组（提示词 / 内部能力包 / 记忆设置 / 预算）是
           **看一眼参数、偶尔改一次**，摊开会把真正要动的两组挤到屏幕外。
           ⛔ 别加 `open`：判据在 `checks/step2b_struct_check.js` ③，配了变异 M2c/M2d。 -->
      <details class="cfg-grp">
        <summary>
          提示词<span v-if="promptOn && prompt.versions.length" class="cfg-n">
            历史 {{ prompt.versions.length }}</span>
          <!-- 🆕🔴 说明搬到这里（2026-10-01 用户：「有部分里面有提示信息，如提示词与知识库下方，
               这种就放在对应标题列的右侧，只展示图标，换个 svg。光标悬浮时，显示对应信息即可」）。
               原来是**组内**下方那行 `.cfg-note`。🔴🔴 **第一版用原生 `title`，当天被用户打回**
               （2026-10-01：「光标悬停在这个 svg 上面时，**显示一个问号**。但是没有看到…内容」——
               `title` 明明在 DOM 里、`cursor:help` 也生效，**悬浮就是不弹**）⇒ 改**自绘气泡**：
               文本存 `data-tip`，由 `agent.css` 的 `.cfg-hint::after{content:attr(data-tip)}` 画出来。
               ⛔ **别把 `title` 加回来** —— 修好了这边，两条 tooltip 会**一起弹**。
               ⚠️ 图标是 `Icons.info`（圈+i），**⛔ 不是** ExtView
               那个 `?` —— 那个是**可点**的 toggle，这里**只悬浮**；同一个字形不许有两个交互含义。
               ⚠️ 它是**提示不是警告**：色走 muted、`cursor:help`，⛔ 别染成 `.cfg-miss` 那种红。 -->
          <span class="cfg-hint" data-tip="不含工具清单 —— 它由平台每轮现拼（随「内部能力包 / 外部能力包」两组开关变），所以改这两组的开关不必回来重存提示词。" v-html="Icons.info"></span>
        </summary>
        <div class="cfg-in">
          <!-- 🔴 三态必须分开说（见 store 里 `loadAgentPrompt` 的注释）：
               把「读不到」画成空白框 = 告诉用户"你的提示词是空的"，那是个**假结论**，
               而他下一步的动作（重写一份）会把真提示词覆盖掉。 -->
          <div v-if="!prompt.loaded" class="cfg-none">正在读取提示词…</div>
          <div v-else-if="prompt.failed" class="cfg-miss">
            读不到提示词 —— 这<strong>不是</strong>「本空间没有提示词」。刷新重试。
          </div>
          <template v-else>
            <!-- 全文回显（不截断、不加省略号）：种子只有 18 行，而截断会让用户
                 在"我到底改了哪一段"上瞎猜。长了由 CSS 限高 + 滚动兜住。 -->
            <pre class="cfg-prompt">{{ prompt.systemPrompt }}</pre>
            <div class="cfg-acts">
              <button class="ext-btn" @click="openPromptEdit">
                <span v-html="Icons.edit"></span>编辑…
              </button>
              <button class="ext-btn" @click="openPromptHistory">
                <span v-html="Icons.history"></span>历史版本
                <span class="cfg-n">{{ prompt.versions.length }}/{{ prompt.maxVersions }}</span>
              </button>
              <!-- `is_seed_prompt` 是**逐字比较**出来的提示，⛔ 不是存储里的一个标记位 ——
                   用户完全可能改完又手动敲回一模一样的文本，那时这里会重新亮，
                   而"他从没改过"这句话是**推不出来**的（所以措辞只说"当前与内置一致"）。 -->
              <span v-if="prompt.isSeedPrompt" class="cfg-tag">与内置一致</span>
            </div>
            <!-- 🆕 2026-09-29 用户「左侧配置的提示内容太多太长了」⇒ 从三行压成一行。
                 ⛔ **整条没删**，因为上面那段注释里那个失效形态真的会发生：用户看不见
                 工具清单 ⇒ 以为"提示词缺东西" ⇒ **手写一份清单进去存下来** ⇒ 冻进模板、
                 从此与每轮现拼的那份**不一致**（而它看起来是对的）。
                 压掉的只是"内部能力包/外部能力包**两组**开关"这半句 —— 那是本栏自己的分组名，
                 用户找得到；"不必重存"这半句必须留，它省掉一次**没必要的版本存盘**。
                 🔄 **2026-10-01：这一句搬去标题右侧那个 `.cfg-hint` 的 tooltip 了**
                 （用户要求把组内提示收到标题行）—— 文案逐字保留，只是不再占正文一行。
                 上面"必须留"那条判断**仍然成立**：它换了个位置，⛔ 别连 tooltip 一起删。 -->
          </template>
        </div>
      </details>

      <!-- ══ 分组 2b · 外部能力包 ═════════════════════════════════════════
           🔴 **不是**「内部能力包」组的一部分（B3：内置工具）—— 所以另起一组，
           ⛔ 别往下一组（「内部能力包」）里塞。
           🆕 **2026-09-29 位置变了，编号没变**：用户拍板「在对话中是否启用」该在这里选，
           于是本组从第 3 位**上提到第 2 位**（提示词之后、内部能力包之前）。编号仍叫 2b ——
           它是设计稿的历史编号，⛔ 别为对齐位置去改它（改了会撞下面那句"不对应 PRD 编号"）。
           它也不是「可用能力 / 外部工具」那两屏的副本：那两屏是**平台侧**的建/编面（超管），
           本组只做**本空间粒度的停用/恢复**（减法）。
           🔴 **「可用能力」屏已回归只读**（2026-09-29 同一批）：那屏的开关已全部撤掉，
           ⇒ **本组是空间级启停的唯一界面**，⛔ 别再把开关搬回那边。

           🔴 **数据源是 `app.extCatalog`，⛔ 不是 `app.tools`，也不是 `app.builtinCatalog`。**
           它与 `builtinCatalog` 同性质（恒定源、**含已停用与平台侧装不上的**）：
           拿 `tools` 画的失效形态是「停用一个 ⇒ 那行消失 ⇒ **再也没有勾回来的入口**」。
           ⇒ 后端的完整交代见 `mcp_ext/loader.py::configurable_external`。

           🔴 **`null` / `[]` / 非空 三态**：`null` = 读不到（非 admin 或后端未下发）
           ⇒ **整组不渲染**（连标题都不给，否则非 admin 会读到"平台一个包都没有"这句假话）。 -->
      <details v-if="app.extCatalog" class="cfg-grp" open>
        <summary>
          外部能力包<span class="cfg-n">{{ extOnCount }}/{{ extTotal }}</span>
        </summary>
        <div class="cfg-in">
          <!-- 「还没拉到」与「确实一个都没有」**必须分开说** —— 同上一组的纪律。 -->
          <div v-if="!app.extCatalogLoaded" class="cfg-none">正在读取外部能力包清单…</div>
          <div v-else-if="!app.extCatalog.length" class="cfg-none">
            平台还没有接入任何外部能力包。
          </div>

          <!-- 🔴 勾选态读 **`agentCfg.disabledSkills`（本地乐观值）**，
               ⛔ 不是 `r.space_disabled`（目录快照）—— 用后者点一下会**弹回原状**。
               目录只负责"有哪些、平台侧各自挡在哪一层"，状态归 `agentCfg`。
               🔴 判据「给不给勾选框」= 除 `space_disabled` 之外没有别的阻断，
               **或者**这行现在就停用着（`isExtOff`）—— 后半句是必需的：
               本空间停用一个平台侧也装不上的包时，**取消停用是唯一能清掉它的动作**，
               不给框就等于那个键永远清不掉。 -->
          <label v-for="r in app.extCatalog" :key="r.key" class="cfg-tool"
                 :class="{ off: isExtOff(r.key) }" :title="r.key">
            <input v-if="canToggleExt(r)" type="checkbox" :checked="!isExtOff(r.key)"
                   @change="toggleExtSkill(r)">
            <span class="cfg-tool-nm">{{ r.name || r.skill_id }}</span>
            <!-- 🔴 装不上时**照实说挡在哪一层**，⛔ 不画一个"点了没有任何作用的框"
                 （`agent/tools.py::space_toggleable` 点名要避免的那一族）。
                 着色：照 `agent.css` 那条判据「这个标记指向的动作，用户做得到吗」
                 —— 这几层**全是超管专属** ⇒ 一律 `.cfg-note`（灰、**不染色**），
                 ⛔ 别用 `.cfg-miss`：那会让人去"处理"一件他处理不了的事。 -->
            <span v-if="extBlockedOther(r).length" class="cfg-note">
              装不上：{{ extBlockedText(r) }}
            </span>
            <!-- 🔴 **批 15（D4）：包照装，但里面几个工具用不了。**
                 ⛔ 别把它并进上面那支说"装不上"：这个包**正在挂着一部分工具**，
                 说"装不上"会让管理员去查一个不存在的故障（也正是后端刻意新开两条码、
                 而不是复用 `tool_off`/`orphan` 的原因）。
                 ⚠️ `v-else-if`：整包都装不上时，"部分"已经是无关信息。
                 名字来自后端 `tools` 数组（码里不带名字）。 -->
            <span v-else-if="extPartialOther(r).length" class="cfg-note">
              部分工具用不了：{{ extPartialText(r) }} —— {{ extDeadTools(r).join('、') }}
            </span>
            <code>{{ r.key }}</code>
          </label>
        </div>
      </details>

      <!-- ══ 分组 2 · 内部能力包 ══════════════════════════════════════════
           🔄 **2026-10-01 改名**（用户：「把左侧的技能能不能改为内部能力包」）：
           这一组原叫「技能」，现在叫「内部能力包」—— 为的是与上面那组「外部能力包」
           成对读（一个说平台**内置**的工具，一个说平台**接入**的第三方包）。

           🔴 **语义一个字没变**：本组装的是**内置工具**（设计稿 B3），**不是**能力包。
           判据是 PRD 自己举的例子「高危技能（爬虫、写库等）」—— 那是内置工具。
           ⇒ ⛔ **别因为名字里多了「能力包」三个字就把外部那套数据搬进来**：
           `extCatalog` 归上面那组，平台侧的建/编面在「可用能力 / 外部工具」那两屏。

           🔴 **数据源是 `app.builtinCatalog`，⛔ 不是 `app.tools`。** 两者是两条口径：
           `tools` = 模型**这次能调什么**（后端装配时已把停用的滤掉），
           `builtinCatalog` = 平台**有什么、各自停没停**（**含已停用的**）。
           拿 `tools` 画的失效形态是：停用一个 ⇒ 那行从界面上**消失** ⇒
           再也没有勾回来的入口，而用户以为"平台本来就没这个工具"。
           ⇒ 后端的完整交代见 `agent/tools.py::configurable_builtins`。 -->
      <!-- 🔴 **默认收起，⛔ 别加 `open`**（2026-10-01 用户：「然后默认折叠，这一块
           **单独**不要展开」—— 别的组都 `open`，只有这一组不要）。
           收起**不丢东西**：计数（N/M）就在标题里，点标题仍能展开、勾选框照旧。
           判据在 `checks/step2b_struct_check.js` ③，配了变异 M2c。 -->
      <details class="cfg-grp">
        <summary>
          内部能力包<span class="cfg-n">{{ enabledCount }}/{{ app.builtinCatalog.length }}</span>
          <!-- 🆕 2026-11-08：高危是**少数派**（22 项里 4 项），而它是这面墙里唯一
               需要多看一眼的东西 ⇒ 收起时也在标题行露一个数，展开后有整行汇总。 -->
          <span v-if="highRiskOn.length" class="cfg-n cfg-risk-n">⚠ {{ highRiskOn.length }} 高危</span>
        </summary>
        <div class="cfg-in">
          <!-- 🔴 **三态**（`toolsLoaded` + `toolsFailed` 这一对，见 `stores/app.js`）：
               「还没拉到」/「没读到」/「确实一个都没有」—— 合成一句的话，接口慢半秒
               时用户会读到"本空间没有内部能力包"这句话，那是个**假的结论**。
               ⚠️ 第二态（没读到）是 2026-09-27 补的：那之前失败与"确实为空"合流，
               而失败恰恰是**最需要说出来**的一种（模块名还曾被说错成「数据问答」）。 -->
          <div v-if="!app.toolsLoaded" class="cfg-none">正在读取内部能力包清单…</div>
          <div v-else-if="app.toolsFailed" class="cfg-none">
            内部能力包清单没读到（这一次请求没成功）—— 这不代表本空间没有内部能力，刷新页面重试。
          </div>
          <div v-else-if="!app.builtinCatalog.length" class="cfg-none">
            本空间还没有可配置的内置能力 —— 可能只是「数据问答」等模块未开通。
          </div>

          <template v-else>
            <!-- 🆕 2026-11-08（用户点单）：22 行复选框墙 ⇒ 搜索 + 业务分组 + 高危汇总。
                 🔴 三样都只改**呈现**：数据源仍只有 `app.builtinCatalog`、勾选态仍读
                 `agentCfg.disabledTools`（⛔ 别按 `app.tools` 过滤 —— 停用一行就
                 整行消失，再也没有勾回来的入口）。分组表在 `lib/tool-labels.js`。 -->
            <div class="cfg-tsearch">
              <input v-model="toolQuery" type="search" class="cfg-tsearch-in"
                     placeholder="搜中文名或 id，例如：采集 / crawl"
                     aria-label="筛选内部能力包" />
              <button v-if="toolQuery || riskOnly" type="button" class="cfg-tfilter-x"
                      @click="clearToolFilter">清除</button>
            </div>

            <!-- 高危汇总：⛔ 不是"再列一遍"，是**少数派视图** —— 22 项里只有 4 项会
                 改数据，把它们从墙里提出来。点它 = 只看这几项（再点回全部）。
                 着色走 warning：它不是错误，是"这几项请多看一眼"（同 `.cfg-tag.hi`）。 -->
            <button v-if="highRiskOn.length" type="button" class="cfg-risk"
                    :class="{ on: riskOnly }" @click="riskOnly = !riskOnly">
              <span class="cfg-risk-ic" aria-hidden="true">!</span>
              <!-- 🔴 只报**个数**，⛔ 不在条上把名字铺开（用户 2026-11-08：四项名字一长，
                   这一行自己就变成第二面墙）；要看具体是哪几项，点右侧「查看」。 -->
              <span>已启用 <b class="cfg-risk-count">{{ highRiskOn.length }}</b> 项高危能力</span>
              <span class="cfg-risk-act">{{ riskOnly ? '显示全部' : '查看' }}</span>
            </button>

            <div v-if="!visibleTools.length" class="cfg-none">
              没有匹配的能力 —— 换个词，或者点「清除」。
            </div>

            <!-- 🔴 分组只是**摆放**：勾选态、停用表、落库格式一个字都没变。
                 组头那颗框是**三态**（全开 / 半选 / 全关），一次提交整组。
                 ⚠️ 默认**全部收起**：22 行全摊开正是这面墙本身；组头的 `已选/总数`
                 与标题行的 `N 高危` 让人不展开也知道大概。 -->
            <div v-for="g in toolGroups" :key="g.name" class="cfg-tgrp">
              <div class="cfg-tgrp-hd">
                <input type="checkbox" :checked="groupOn(g) === g.items.length"
                       :indeterminate="groupOn(g) > 0 && groupOn(g) < g.items.length"
                       @change="toggleGroupTools(g)" :aria-label="'整组启用：' + g.name" />
                <button type="button" class="cfg-tgrp-btn" @click="toggleGroupOpen(g.name)"
                        :aria-expanded="isGroupOpen(g.name) ? 'true' : 'false'">
                  <span class="cfg-tgrp-nm">{{ g.name }}</span>
                  <span class="cfg-n">{{ groupOn(g) }}/{{ g.items.length }}</span>
                  <span class="cfg-tgrp-chev" :class="{ open: isGroupOpen(g.name) }"
                        aria-hidden="true"></span>
                </button>
              </div>
              <div v-show="isGroupOpen(g.name)" class="cfg-tgrp-bd">
                <!-- 🔴 勾选态读本地乐观值，⛔ 不是 `t.disabled`（目录快照）——
                     用后者点一下会**弹回原状**（看着像点不动）。 -->
                <label v-for="t in g.items" :key="t.name" class="cfg-tool"
                       :class="{ off: isToolOff(t.name) }" :title="t.description">
                  <input type="checkbox" :checked="!isToolOff(t.name)" @change="toggleTool(t)">
                  <span class="cfg-tool-nm">{{ labelOf(t.name) }}</span>
                  <!-- 🔴 id 只在**它不是名字本身**时出现：缺 label 的工具此前会把 id
                       连画两遍（`metrics_dictionary metrics_dictionary`，用户 11-08 点名）。 -->
                  <code v-if="labelOf(t.name) !== t.name" class="cfg-tool-id"
                        :title="t.name">{{ t.name }}</code>
                  <!-- 🔴 判定用 `readonly`，⛔ **不是** `side_effect === 'write'` ——
                       后者对内置工具**恒假**（它们没有 `side_effect` 字段）。
                       写工具批起 `space_toggleable` 已放宽到写工具 ⇒ 这个标真的会亮。
                       ⚠️ 「高危」只说明**它会改东西**，⛔ 不是"用户要额外做什么"：
                       那一层的动作是**批准**（`TaskCard.vue` 的批准条），与本屏互不替代。
                       🔴 「普通」标已撤（用户 11-08：22 项里 18 项都是它 = 纯噪音）：
                       只标少数派，未勾选的行由 `.off` 灰显。 -->
                  <!-- 🔴 2026-11-08 用户：「高危的用红色标识」⇒ 走 danger 一族。
                       ⚠️ 刻意**不复用** `.cfg-tag.hi`：那一对（warning 琥珀）还被知识库
                       行上的「⚠ 此处检不到」用着，染红会把"提示"读成"出错"。 -->
                  <span v-if="!t.readonly" class="cfg-tag danger">高危</span>
                </label>
              </div>
            </div>
          </template>
        </div>
      </details>

      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════
           PRD 分组 3。**多选**已拍（B4，上限 5）。 -->
      <details class="cfg-grp" open>
        <summary>
          知识库<span v-if="app.agentCfg.kbIds.length" class="cfg-n">
            {{ app.agentCfg.kbIds.length }}/{{ app.agentCfg.kbMax }}</span>
          <!-- 🆕🔴 说明搬到这里（2026-10-01 用户：「有部分里面有提示信息，如提示词与知识库下方，
               这种就放在对应标题列的右侧，只展示图标，换个 svg。光标悬浮时，显示对应信息即可」）。
               原来是**组内**下方那行 `.cfg-note`。🔴🔴 **第一版用原生 `title`，当天被用户打回**
               （2026-10-01：「光标悬停在这个 svg 上面时，**显示一个问号**。但是没有看到…内容」——
               `title` 明明在 DOM 里、`cursor:help` 也生效，**悬浮就是不弹**）⇒ 改**自绘气泡**：
               文本存 `data-tip`，由 `agent.css` 的 `.cfg-hint::after{content:attr(data-tip)}` 画出来。
               ⛔ **别把 `title` 加回来** —— 修好了这边，两条 tooltip 会**一起弹**。
               ⚠️ 图标是 `Icons.info`（圈+i），**⛔ 不是** ExtView
               那个 `?` —— 那个是**可点**的 toggle，这里**只悬浮**；同一个字形不许有两个交互含义。
               ⚠️ 它是**提示不是警告**：色走 muted、`cursor:help`，⛔ 别染成 `.cfg-miss` 那种红。 -->
          <span class="cfg-hint" data-tip="库里单独调过的重排 / 阈值 / 检索方式在这里一律按默认值走（标着「默认」的库更是整个检不到）。" v-html="Icons.info"></span>
        </summary>
        <div class="cfg-in">
          <div v-if="!app.kbLoaded" class="cfg-none">正在读取知识库列表…</div>
          <div v-else-if="!app.kbList.length" class="cfg-none">本空间还没有知识库。</div>

          <!-- 到上限后**只禁用未勾选的**：已勾的若一起禁掉，用户就删不掉勾选了
               （而他唯一的取消手段就是取消勾选）。 -->
          <label v-for="k in app.kbList" :key="k.id" class="cfg-tool"
                 :class="{ off: !isKbOn(k.id) && atKbCap }" :title="k.id">
            <input type="checkbox" :checked="isKbOn(k.id)"
                   :disabled="!isKbOn(k.id) && atKbCap" @change="toggleKb(k.id)">
            <span class="cfg-tool-nm">{{ k.name }}</span>
            <!-- 「（默认）」紧跟库名：它**修饰这个名字**（"不勾任何框时走的就是它"），
                 所以 ⛔ 不能像标签那样 `margin-left:auto` 飘到行尾 —— 那会让它看起来
                 在修饰右边的 id。库里没勾任何框时，用户就是靠这一处知道"到底在问哪个库"。
                 判据来自服务端（`/kb/tree` 的 `default_kb_id`），前端算不出来。 -->
            <span v-if="k.isDefault" class="cfg-kb-def">（默认）</span>
            <!-- 文件夹名只在**有**的时候显示（根级库没有）—— 它的用处是分辨重名的库，
                 给每个库都补一句"（根目录）"只是噪音。 -->
            <span v-if="k.folder" class="cfg-tool-fd">{{ k.folder }}</span>
            <!-- 🔴 这个 ⚠ 长在**受影响的这一行**上 —— 那是本栏最要命的一件事
                 （勾了它，检索**一声不响地什么都不返回**），而它逐行就能判出来。
                 判据 = 生效向量模型 ≠ 系统默认，**不是**"配置里填了 embed_model"：
                 填了系统默认那个字符串的库走的是同一个集合，完全没问题。
                 位置在 id 之前：`<code>` 是行尾的机器口径，人话标注都排在它左边。 -->
            <span v-if="k.modelMismatch" class="cfg-tag inline hi">⚠ 此处检不到</span>
            <!-- 🆕 2026-11-08：12 位 hex 直接外露（`44c2023ad556`）⇒ 截断 + 等宽 +
                 悬浮看全 + 点击复制。🔴 复制按钮**嵌在 `<code>` 里面**：
                 `checks/trace_struct_check.js` 钉着「这一行的 `<code>` 排在最后」
                 （它是行尾的机器口径），按钮挪到外面就把那条判据打成红的。 -->
            <code class="cfg-tool-id" :title="k.id">{{ shortId(k.id) }}<button
              type="button" class="cfg-copy" :class="{ ok: copiedKb === k.id }"
              :title="'复制 id：' + k.id" :aria-label="'复制 id：' + k.id"
              @click.stop.prevent="copyKbId(k.id)">{{ copiedKb === k.id ? '已复制' : '复制' }}</button></code>
          </label>

          <!-- 🔴 这段**已知代价**必须留在界面上，不是只写进代码注释。
               ⚠️ 措辞**分两级、别写轻**（我第一版把最重的那条写成了"按默认走"）：
                 · `embed_model` ⇒ **整个库检不到**（chunk 在另一个集合里，不报错）
                 · 重排 / 阈值 / 检索方式 ⇒ 质量降级
               ⛔ 不写的话，这一栏看上去比单选"更强"，而它在非默认库上其实**更弱**。
               完整交代见 `utils/agent_config_store.py`。

               🆕 2026-09-24 从**两段散文**（7 行）压成**一行**：最重的那条"哪个库检不到"
               已改成**行上的 ⚠ 标**（逐行给，比一段面向所有人的散文精确），
               所以正文只需要交代**不能逐行表达**的那一半（重排/阈值降级）。
               🔴 被删掉的那句「勾选只对本空间生效 —— 服务端会核对归属」**不是**因为
               不成立了：校验还在（写侧 400 + 读侧交集，`utils/doc_store.py::owned_kb_ids`），
               而是因为**这个屏幕做不出那个动作**（列表只列本空间的库，越权 id 根本传不进来），
               所以那句话守的是一件用户在这里做不了的事。⛔ 别当成"校验被删了"再加回来。
               🔄 **2026-10-01：下面那句搬去标题右侧那个 `.cfg-hint` 的 tooltip 了**（同上；
               那个气泡是**自绘**的 —— 原生 `title` 当天被用户打回，见提示词组那段注释）。 -->
        </div>
      </details>

      <!-- ══ 分组 4 · 记忆设置 ════════════════════════════════════════════
           🔴 「轮数」与「持久记忆」**是两个独立维度**（B6），别画成互相依赖。
           ⚠️ 2026-09-29：界面上那句「持久记忆…本批不做」被用户要求删掉了（提示太长的
           B 批）。🔄 **2026-10-06 批 5 本组多了第二个东西**：长期记忆真的做出来了
           （因此不再有 B6 那条「别把两者画成滑块的两端」的余地 —— 它**不是**滑块，
           是下面那颗「清空我的记忆」按钮）。⚠️ 但"两个独立维度"仍然成立：
           轮数是**进上下文的几轮对话**，记忆是**跨会话存下来的事实**，两者正交。
           🔴 2026-10-02 本组与「预算」组的措辞**一起改**（用户：「记忆设置里面…现在预算
           里面也有，不是重复了吗」）：两边原本都写「N 轮」，指的却是完全不同的两件事 ——
           本组 `context_turns` = **带几轮历史对话**进上下文，预算组 `max_iters` =
           **一条任务最多调几次模型**。两者正交（可以「带 10 轮历史 + 最多调 15 次」）。
           ⇒ 本组一律说「**带 N 轮历史**」，预算组说「**最多 N 次模型调用**」。
           ⛔ 别把任一侧改回光秃秃的「N 轮」—— 那正是这两个组看起来重复的原因。 -->
      <!-- 🔴 **默认收起**（2026-10-01，同上一组）：轮数是"一次设定、长期不动"的参数。
           ⛔ 别加 `open` —— 判据在 `checks/step2b_struct_check.js` ③。 -->
      <details class="cfg-grp">
        <summary>
          记忆设置<span class="cfg-n">带 {{ app.agentCfg.contextTurns }} 轮历史</span>
        </summary>
        <div class="cfg-in">
          <!-- ⚠️ 「读不到」在这里读起来像一句无害的提示，但它与"配置确实是这个值"
               不是一回事 —— 所以这句话里**写明了**这个状态会一直停着。
               （⛔ 不画一个可拖的滑块：那会用一个**可能是旧值**的数字让用户以为配置好了。） -->
          <div v-if="!app.agentCfg.loaded" class="cfg-none">
            正在读取记忆设置…（读不到就会一直停在这句，刷新重试）
          </div>
          <template v-else>
            <div class="cfg-slider">
              <!-- ⚠️ 用 `@change`（松手/键盘提交）而不是 `v-model`：`input` 每拖一格就发一次，
                   800ms 防抖也压不住"拖到底 = 几十次 PUT"，而每次 PUT 都要写一遍租户配置。
                   `@input` 只更新**草稿**（数字跟着手指走），提交只在松手时发生。 -->
              <!-- 🔴 滑块左半段那道蓝色填充靠 `--slider-p`（`fillStyle()` 按**草稿**算的
                   百分比），⛔ 别只留 `accent-color` —— 见 `agent.css` 那条规则上的注释。 -->
              <input type="range" :min="app.agentCfg.contextTurnsMin"
                     :max="app.agentCfg.contextTurnsMax" step="1"
                     :style="fillStyle(turnsDraft, app.agentCfg.contextTurnsMin, app.agentCfg.contextTurnsMax)"
                     :value="turnsDraft" @input="onTurnsInput" @change="commitTurns">
              <span class="cfg-slider-v">带 {{ turnsDraft }} 轮历史</span>
            </div>
            <!-- 🔄 **2026-10-05：这里原来那行「跟随平台默认 / 不再跟随」的 `.cfg-note` 已撤掉**
                 （用户：「文字信息可以去掉」，逐字点了这句）。连「预算」组同款那一行一起撤。
                 ⚠️ **撤掉的是一句关于单向门的提示**：后端 `context_turns=None`（没表态）与
                 `=N`（表态了）是两条路，而这个版本**刻意不做**"改回跟随默认"的入口 ⇒
                 真拖过一次之后，平台再改默认就不会影响本空间了，而屏上现在**不再说这件事**。
                 这是用户看过后拍的板（⛔ 不是我顺手删的），代价如实记在这里：`followDefaults`
                 这个 computed 随之删除——⛔ 别在别处再拿 `contextTurnsDefault` /
                 `maxItersDefault` / `totalTimeoutSDefault` / `contextInputMaxDefault` 拼一句话
                 加回正文（那正是这次要消掉的东西）。
                 🔴 同批删掉的两条见下面 `turnsDraft === 0` 那条注释的末尾（别再加回来）。 -->
            <!-- `0` 是个**合法且有意义的**值（服务端与前端都刻意不用真值判它），
                 所以它值得一句自己的话 —— 否则拖到 0 的用户会以为滑块坏了。

                 🆕 2026-09-29 同批删掉的两条（用户「提示内容太多太长」，⛔ 别再加回来）：
                 · 「轮数越多…输入 token 也越多。上限 N 轮。」—— 上限滑块自己就到头，
                   而"轮数多 = 上下文长"是读者已知的常识，不构成一条**会改变动作**的信息
                   （判据同 `docs/archive/agent-workbench-design.md` 那次"7 行 ⇒ 1 行"的瘦身）。
                 · 「持久记忆…子系统，不是开关，本批不做，已登记为待办。」—— 界面在解释一个
                   **不存在**的功能，而"本批不做 / 已登记为待办"是**我们自己的排期语言**，
                   用户读到只会去问"那什么时候做"。它没有对应的控件、也没有第二个维度
                   要跟「轮数」区分开（原注释 B6 那句"别画成互相依赖"随之失效）。 -->
          </template>

          <!-- 🔴🆕 2026-10-06 批 5：**「清空我的记忆」**（设计稿 §8.1 方案 B，用户 10-05 拍的板）。
               ⛔ 它**不是**"记忆的开关"：抽取与召回全自动、用户零操作 ⇒ 本组**没有开关**
               （§8.1 原话「'用它'确实不需要前端」）。
               🔴 这一个按钮的**存在理由不是 UI 完整性**，是 §8.1 第 1 条那个**知情差**：
               轮次有 30 天 TTL，而**记忆不进 TTL、永久留着** ⇒
               「我的记录过一阵就没了」这个预期被打破，用户**完全看不到**。
               所以下面那半句 `.cfg-note` 要说的**就是这件事**，
               ⛔ 不是「清空会删除记忆」这种同义反复（说了等于没说）。
               ⚠️ §8.1 已明写**不做**完整列表 / 逐条删（方案 C）⇒ ⛔ 别顺手加一个列表。

               ⚠️ 措辞与交互都照对话列表那颗 🗑（`ConversationList.vue::onTrash`）：
               **武装态**两下才真删。⛔ 本仓不用原生 `confirm`、⛔ 不做二级窗，
               「就地做」是既有纪律（那条注释里写了第一版被用户打回的原话）。 -->
          <div class="cfg-mem-clear">
            <button class="cfg-btn cfg-btn-danger" :class="{ armed: memArmed }"
                    :disabled="memBusy" @click="onClearMemories">
              {{ memArmed ? '再点一次即清空' : '清空我的记忆' }}
            </button>
            <span class="cfg-note">平台记住的事不会跟着 30 天记录一起清理。</span>
          </div>
        </div>
      </details>

      <!-- ══ 分组 6 · 预算 ════════════════════════════════════════════════
           🆕 2026-10-02（平台化路线图 阶段 1 · 批 1）。这两个数以前**只能改 `.env` 再重启**
           （`config.py` 的 `agent_max_iters` / `agent_total_timeout`）—— 界面上连
           "这个空间到底跑几轮"都看不到（`GET /agent/config` 当时根本没下发轮次）。
           现在它们落在 `Tenant.config["agent_config"]`，改完**当场生效**
           （`agent/loop.py::_effective_budget` 每个任务开头读一次，⛔ 不是每轮）。

           🆕 批 9 加了**第三个**旋钮（输入上限，`context_input_max`）：它是**独立**的一项
           （服务端对它的约束是"上限必须大于输出预留"，与轮次无关）⇒ **单独提交**
           （`commitInputMax`），⛔ 别并进下面那个成对提交 —— 并进去的话，"只拖了上限"
           会把两个预算也一起冻结，而用户根本没碰过它们。

           🔴 **前两个滑块一起提交**（`commitBudget` 发的是一**对**）—— 它们是一条约束的
           两半：轮次 × 每轮最坏 ≲ 整轮预算。逐滑块提交的失效形态是"先松手的那一个"
           撞 400（用户想 8 轮 / 120s，可当前是 2 轮 / 120s ⇒ 先把轮次拖到 8 就超了），
           而成对提交让他**两个都摆好再松手**，一次落库。
           ⚠️ 那条算式**不在前端**：权威是服务端 `agent_config_store.budget_mismatch`，
           前端复制一份就是第二份真值（漂移形态 = "界面说能存、服务端 400"）。
           不自洽时服务端回一句**带算式**的人话，由 `_flushAgentConfig` 的失败分支
           弹出并把界面回滚到服务端真值。
           🔴 2026-10-02 措辞与「记忆设置」组**一起改**（详见那一组的注释）：本组说
           「**最多 N 次模型调用**」而不是「N 轮」，因为「轮」字在两个组里指的是两件事。
           ⚠️ 第二个滑块**故意保持「单轮最长」**（与工作台页脚同一口径）：那个「单轮」
           指的是一次提问到一次作答，是这个仓里既有且正确的用法，⛔ 别跟着一起改掉。
           ⚠️ 上下界（`maxItersMin/Max`、`totalTimeoutSMin/Max`、`contextInputMaxMin/Max`）
           **全部由后端下发**，⛔ 前端不写死 30 / 1200 / 16000~1000000 —— 与 `kbMax`、
           `contextTurnsMin/Max` 同一条理由。
           🔴 秒滑块用 `step="1"` **不是 30**：`step` 会把不在栅格上的值**吸附**到最近一格
           （`<input type=range min=30 step=30 value=137>` 读出来是 150）⇒ 平台默认若被
           改成一个非 30 倍数的值，界面会显示一个**谁也不认得的数字**，而它正是
           "界面上的数字与真正执行的那个对不上"这条要修的老毛病。 -->
      <!-- 🔴 **默认收起**（同上面三组）：预算是"一次设定、长期不动"的参数。
           ⛔ 别加 `open` —— 判据在 `checks/step2b_struct_check.js` ③ 的 `FOLDED` 表里。 -->
      <details class="cfg-grp">
        <summary>
          预算<span v-if="!app.agentCfg.loaded" class="cfg-n">—</span>
          <!-- 🆕 2026-11-08：从一行字改成**两条进度条**（当前设置 / 平台允许上限）。
               ⚠️ 不是「已用」—— 本屏没有用量数据源，⛔ 别编一个出来
               （用量在 `agent_turns` / 成本表里，不在这条读面上）。
               🔴 `!loaded` 时仍显示「—」：未知 ≠ 零（同 `budgetSummary` 原口径）。 -->
          <span v-else class="cfg-n cfg-budgetsum">
            <span class="cfg-mb" :class="meterClass(app.agentCfg.maxIters, app.agentCfg.maxItersMax)"
                  :title="'调用次数：当前 ' + app.agentCfg.maxIters + ' / 平台上限 ' + app.agentCfg.maxItersMax">
              <i :style="meterStyle(app.agentCfg.maxIters, app.agentCfg.maxItersMax)"></i>
            </span>{{ app.agentCfg.maxIters }} 次
            <span class="cfg-mb" :class="meterClass(app.agentCfg.totalTimeoutS, app.agentCfg.totalTimeoutSMax)"
                  :title="'单轮预算：当前 ' + app.agentCfg.totalTimeoutS + ' 秒 / 平台上限 ' + app.agentCfg.totalTimeoutSMax + ' 秒'">
              <i :style="meterStyle(app.agentCfg.totalTimeoutS, app.agentCfg.totalTimeoutSMax)"></i>
            </span>{{ fmtTimeout(app.agentCfg.totalTimeoutS) }}
          </span>
          <!-- 🆕 2026-10-05（用户：「左边的预算当中的提示信息太长了，要么就 hover 时显示，
               要么直接删掉，要么学习知识库右侧的提示符」）⇒ 走**第三条**（= 前两条的合体）：
               两段散文搬进标题行那颗 `Icons.info` 的 tooltip，**文案逐字保留**，
               只是不再各占正文一行（与「提示词 / 知识库」两组 2026-10-01 那次同款处置）。
               ⛔ **别把 `title` 加回来**：自绘气泡才是真的会弹的那个（原生 `title` 当天被
               用户打回过，见提示词组那段注释）；⛔ 也别删掉 `v-html` —— 空 span 既画不出图标
               也**悬不到**（浏览器只对**有内容**的元素弹提示）⇒ 那两段说明对用户彻底消失。
               🔴 留在正文里的**只剩**下面那行「跟随平台默认」（`followDefaults`）——
               它是**状态**（本组三项里哪几项还没被冻结），不是知识：把它藏进 hover 就等于
               "平时看不见、要悬停才知道自己是不是已经脱离了平台默认"，方向正相反。
               ⚠️ `agentconfig_render_smoke_check.js` ⑤ 正是拿它那句连写
               （`输入上限目前`）判"输入上限从载荷一路走到屏幕上"⇒ ⛔ 那一行删不得。 -->
          <span class="cfg-hint"
                data-tip="「输入上限」说的是这一次能发多少进去：估算超了就把最老的那条工具结果换成一句省略说明（不删消息，也不重跑已经做完的事），这样一次长任务不会因为越跑越长而整轮失败。「调用次数」跨恢复累计（人工审批 / 挂起唤醒之后接着算），而「单轮预算」每次恢复重开 —— 两者要自洽：次数 × 每次最坏 ≲ 预算，否则任务会全部以「整轮超时」结束。"
                v-html="Icons.info"></span>
        </summary>
        <div class="cfg-in">
          <!-- ⚠️ 「读不到」与"确实是这个值"**必须分开说** —— 同上面几组的纪律：
               画一个可拖的滑块会让用户以为配置好了，而那两个数可能根本没读到。 -->
          <div v-if="!app.agentCfg.loaded" class="cfg-none">
            正在读取预算…（读不到就会一直停在这句，刷新重试）
          </div>
          <template v-else>
            <div class="cfg-slider">
              <input type="range" :min="app.agentCfg.maxItersMin"
                     :max="app.agentCfg.maxItersMax" step="1"
                     :style="fillStyle(itersDraft, app.agentCfg.maxItersMin, app.agentCfg.maxItersMax)"
                     :value="itersDraft" @input="onItersInput" @change="commitBudget">
              <span class="cfg-slider-v">最多 {{ itersDraft }} 次模型调用</span>
            </div>
            <div class="cfg-slider">
              <input type="range" :min="app.agentCfg.totalTimeoutSMin"
                     :max="app.agentCfg.totalTimeoutSMax" step="1"
                     :style="fillStyle(timeoutDraft, app.agentCfg.totalTimeoutSMin, app.agentCfg.totalTimeoutSMax)"
                     :value="timeoutDraft" @input="onTimeoutInput" @change="commitBudget">
              <span class="cfg-slider-v">单轮最长 {{ timeoutDraftLabel }}</span>
            </div>
            <!-- 🆕 批 9：**输入上限**（本组第三个旋钮）。它管的是"这一次能发多少 token 进去"。
                 ⚠️ `step="1"`（⛔ 不是 1000）与上面那个秒滑块**同一条理由**：`step` 会把
                 不在栅格上的值**吸附**到最近一格 —— 平台默认值随时可能不是 1000 的倍数，
                 那时界面会显示一个**谁也不认得的数字**，而它正是"界面上的数字与真正执行
                 的那个对不上"这条要修的老毛病。标注走**草稿**（跟手指走），⛔ 不做四舍五入
                 （写成「N 千」就又是一次"显示的不是真值"）。
                 🔴 它与上面两个滑块**不是一对**：上面那两个是一条耦合约束的两半
                 （见组头），这一个是**独立**的一项（服务端对它的约束是"上限必须大于输出
                 预留"，与轮次无关）⇒ `commitInputMax` 单独提交，⛔ 别并进 `commitBudget`
                 （并进去的话，只拖了这一格也会把两个预算一起冻结，而用户没碰过它们）。 -->
            <div class="cfg-slider">
              <input type="range" :min="app.agentCfg.contextInputMaxMin"
                     :max="app.agentCfg.contextInputMaxMax" step="1"
                     :style="fillStyle(inputMaxDraft, app.agentCfg.contextInputMaxMin, app.agentCfg.contextInputMaxMax)"
                     :value="inputMaxDraft" @input="onInputMaxInput" @change="commitInputMax">
              <span class="cfg-slider-v">最多 {{ inputMaxDraft }} token 进模型</span>
            </div>
            <!-- 🔄 **2026-10-05：这里原有的两段 `.cfg-note` 已搬去标题行那颗
                 `Icons.info` 的 tooltip**（用户：「提示信息太长了…学习知识库右侧的提示符」）——
                 原来那两段是「输入上限是什么意思」与「调用次数 / 单轮预算要自洽」。
                 文案**逐字保留**，只是不再占正文两行。
                 ⛔ 别把它们抄回来：抄回来 = 屏上又是三段散文，而 hover 那颗图标也还在。
                 🔴 **同一天晚些时候：正文最后那行「跟随平台默认」也撤掉了**
                 （用户：「文字信息可以去掉」，与上面那条同一句话）。它原来是 `followDefaults`
                 拼出来的**状态**（本组三项里哪几项还没被冻结），撤掉之后本组正文
                 **一个 `.cfg-note` 都没有**。⚠️ 代价与「记忆设置」组那条逐字相同：
                 单向门（拖过一次就永久脱离平台默认）现在**不再有屏上提示**。
                 ⛔ 别用 `maxItersDefault` / `totalTimeoutSDefault` / `contextInputMaxDefault`
                 再拼一句话放回正文（那正是这次要消掉的东西）——
                 `followDefaults` 这个 computed 已随本批删除。 -->
          </template>
        </div>
      </details>

      <!-- ══ 分组 7 · 技能（`skill`：方案 + 流程，**一张目录、一条线**）═══════════
           🆕 2026-10-02（路线图批 6 起，S3′ 合并）。一条「技能」= 平台写好的一段**指令**
           （进系统提示词）+ 它引用到的**已有工具**的名单 + （流程那档）固定几步。
           本组只做**本空间粒度的启用/停用**（加法）。

           🔴 **显示名是「技能」**：⛔ 不叫「能力包」「语义包」——那两个名字全仓已被占
           （外部工具的策略外壳 / 知识库内容包）。代码标识符走 `skill`。

           🔴 **本组的键是「启用表」（白名单），⛔ 不是「停用表」** ——
           与上一组（内部能力包 `disabled_tools`）**方向正好相反**：
           内部能力包是"默认全开、列进去=关掉"，本组是"缺键=一条都没有、勾上=加进去"。
           写反的表现：界面上勾一个，别的**全消失**。
           ⇒ 后端为此单独开了一个键（`skill_ids`），⛔ 别想着与 `disabled_tools` 合并。

           🔴 **它只做提示层**：勾上一条**不会**让别的工具消失（工具集不收窄），
           也**不保证**模型一定照做。⛔ 界面上别写"启用后模型将按此执行"这类话。

           🔴 **门是 `app.agentCfg.loaded`**（与其余六组同一道），⛔ 不是"目录在不在"：
           本端点的读面**没有角色门**（详见 `api/routes_agent.py` 那个 docstring），
           目录恒定下发 ⇒ 用"在不在"当门的话，"还没读到"与"平台一条技能都没有"
           会画成同一个空组。
           ⚠️ 与「外部能力包」组（门是 `app.extCatalog`）**刻意不同**：那边是平台侧目录、
           只有 admin+ 拿得到，拿不到时**整组不渲染**是对的；这边没有那层门。

           🔴 **默认收起**（同上面四组）：技能是"一次挑定、长期不动"的东西。
           ⛔ 别加 `open` —— 判据在 `checks/step2b_struct_check.js` ③ 的 `FOLDED` 表里。

           🔴🔴 **"一块" ≠ "一个扁平的复选框列表"**（S3′ 最要紧的一条）：
           两种驱动模式在界面上**必须保持两种控件** ——
             · `drive_mode === 'prompt'`（方案）= **多选**（复选框）
             · `drive_mode === 'staged'`（流程）= **互斥单选**（单选框，`name="agent-skills-flow"`）
           把流程也画成复选框的后果**不是**"多选了看着不整齐"：后端按 `drive_mode` 数出
           两条 staged 会**整单 400**，于是用户点一下第二个流程 ⇒ 整个保存失败 ——
           而他做的是一个界面上**看起来完全合法**的动作。⚠️ 那条 400 是**对的**
           （互斥性是硬约束，见 `agent/skills/catalog.py`），要改的是这里。 -->
      <details class="cfg-grp">
        <summary>
          技能<span class="cfg-n">{{ skillOnCount }}/{{ app.agentCfg.skills.items.length }}</span>
        </summary>
        <div class="cfg-in">
          <div v-if="!app.agentCfg.loaded" class="cfg-none">
            正在读取技能清单…（读不到就会一直停在这句，刷新重试）
          </div>
          <template v-else>
            <!-- 🔴 2026-10-05：出厂**零内容**（`docs/archive/agent-skills-removal-plan.md` §0.5：
                 只删内容、留机制）⇒ 这一屏平时就是这个样子。
                 ⛔ 别把文案改回"平台还没有声明任何技能" —— 那句读起来像"等平台更新"，
                 而现在**等不来**：内容一律由管理员上传。 -->
            <div v-if="!app.agentCfg.skills.items.length" class="cfg-none">
              平台没有内置技能。要加能力，去「技能管理」上传技能包。
            </div>

            <!-- 🔴 勾选态读 **`agentCfg.skills.skillIds`（本地乐观值）**，
                 ⛔ 不是 `s.enabled`（目录快照）—— 用后者点一下会**弹回原状**。
                 目录只负责"平台声明了哪些、各自卡在哪一层"，状态归 `agentCfg`。
                 （同「外部能力包」组那条纪律，见那边的注释。） -->
            <label v-for="s in promptSkills" :key="s.id" class="cfg-tool"
                   :class="{ off: !isOn(s.id) && atCap }" :title="s.description">
              <input type="checkbox" :checked="isOn(s.id)"
                     :disabled="!isOn(s.id) && capFor(s.id)" @change="toggleSkill(s.id)">
              <span class="cfg-tool-nm">{{ s.name }}</span>
              <!-- 版本紧跟名字（同知识库那行的「（默认）」）：它**修饰这条技能**，
                   飘到行尾会看起来在修饰右边的 id。 -->
              <span class="cfg-tool-fd">v{{ s.version }}</span>
              <!-- 🔴 用不了时**照实说挡在哪一层**，⛔ 不画一个"点了没有任何作用的框"。
                   注意这里的"用不了"**只是它不会进系统提示词**，不是"整个功能坏了"：
                   勾选仍然合法、仍然会存下来（模块改天开通了它就自动生效）——
                   所以这里**不禁用勾选框**，只是旁边说一句。 -->
              <span v-if="s.blocked_by.length" class="cfg-note">
                {{ blockedText(s) }}
              </span>
              <!-- 🔴 本次个别工具没装配好（名单里那几项）—— 对管理员要**点名**：
                   模型那边只会看到"这几项不可用"，而管理员需要知道是哪几项、
                   才能去查为什么（模块关着 / 能力包没装 / 空间里停用了）。
                   ⛔ 别合并进上面那句"挡在哪一层"：那是**整条技能**的判定，这是**逐工具**的。 -->
              <span v-else-if="goneTools(s).length" class="cfg-note">
                其中 {{ goneTools(s).join('、') }} 本次没装配
              </span>
              <code>{{ s.id }}</code>
            </label>

            <!-- ══ 「流程」那一档（同一个分组里的**另一段**，⛔ 不是另一块面板）════════
                 🔴 形态刻意不同：流程会让平台**持有进度**（走完一步才给下一步），
                 而进度是**单个**的 ⇒ `agent_config["flow_id"]` 是单个串
                 （⛔ 不是列表：单值让"两条流程抢同一轮"**结构上不可能**）。
                 ⇒ `name="agent-skills-flow"` 是这一屏最要紧的一个属性。 -->
            <div v-if="stagedSkills.length" class="cfg-flowsec">
              <p class="cfg-note">
                <strong>流程</strong>：让平台把这件事拆成<strong>固定几步</strong>，
                每步只给模型那一步的指示（⛔ 不改工具集，它<strong>不会</strong>让别的工具消失）。
                与上面的方案可以同时用，但流程<strong>只能选一条</strong>。
              </p>

              <!-- 🔴 「不启用」是**一个真的选项**，不是"没选"：点它 = 把那条 staged id
                   从 `skill_ids` 里拿掉。⚠️ 但**不能因此不发这个请求** ——
                   只发"少了一条"的列表与"这次没提到技能"是两件事，
                   后者服务端一个字都不动（见 store 里 `saveAgentConfig` 那段注释）。 -->
              <label class="cfg-tool" :class="{ off: !!stagedOn }">
                <input type="radio" name="agent-skills-flow" :checked="!stagedOn"
                       @change="pickStaged('')">
                <span class="cfg-tool-nm">不启用流程</span>
                <span class="cfg-tool-fd">每轮由模型自己判断怎么做</span>
              </label>

              <label v-for="f in stagedSkills" :key="f.id" class="cfg-tool"
                     :class="{ off: !f.usable }" :title="f.description">
                <!-- 🔴 勾选态读**本地乐观值**（`stagedOnId`），⛔ 不是目录快照 `f.enabled` ——
                     与上面 `isOn` 逐字同一条纪律（读快照 ⇒ 点一下弹回原状）。 -->
                <input type="radio" name="agent-skills-flow" :checked="stagedOnId === f.id"
                       @change="pickStaged(f.id)">
                <span class="cfg-tool-nm">{{ f.name }}</span>
                <!-- 步数紧跟名字（同「外部能力包」那行的 `v{{version}}`）：它**修饰这条流程**。 -->
                <span class="cfg-tool-fd">{{ f.steps.length }} 步</span>
                <!-- 🔴 用不了时**照实说挡在哪一层**（同方案那行）：
                     ⛔ 不禁用单选框 —— 选项本身是合法的、存下来也合法（模块改天开通就自动生效），
                     这里只是说一句"它这次不会生效"。 -->
                <span v-if="f.blocked_by.length" class="cfg-note">
                  {{ blockedText(f) }}
                </span>
                <code>{{ f.id }}</code>
              </label>

              <!-- 🔴🔴 这一句是本屏**唯一**能解释"我明明选了流程、模型却没按步骤走"的地方：
                   选中了、也存住了，但**本次装配没挂上**（模块没开通）⇒ 运行期等于没启用。
                   不说的话，管理员只会去怀疑模型。
                   ⚠️ S3′：读的是**选中那条 item 自己的 `blocked_by`**（⛔ 不再是后端另给的
                   `enabled_spec_blocked_by` —— 那与 item 的是同一个函数的同一个结果，
                   一个数据两个键迟早只更新一个）。 -->
              <p v-if="stagedOn && stagedOn.blocked_by.length" class="cfg-note">
                ⚠️ 已选中的流程<strong>本次没有生效</strong>（{{
                  blockedText(stagedOn) }}）——这一轮模型是**没有流程在跑**的。
              </p>
            </div>

            <!-- ══ 「上传」那一档（同一个分组里的**第三段**）════════════════════
                 🔴 **与上面的方案形态刻意不同**：上传技能的正文**不进** system ——
                 常驻的只有名片（名字 + 一句话 + id），模型要正文时自己调
                 `load_skill("<id>")` 取。理由：上传**没有发版那道摩擦**
                 （`agent/skills/uploaded.py` 抬头那段），让一次上传把一大段任意文本
                 塞进每一轮上下文，等于把"谁能上传"变成"谁能改模型每轮的上下文"。

                 🔴 **配额是独立的一份**（`maxUploadedIds`），与方案**不互相占名额**：
                 共用方案那个上限的表现是勾满 3 条方案之后，上传这条**点了没反应**
                 （不是报错 —— 用户无从查）。

                 ⚠️ 判据是 `source`（见脚本里 `uploadedSkills`）：⛔ 别按 `drive_mode` 归批，
                 它只说"正文怎么注入"，说不了"谁产出的"。 -->
            <div v-if="uploadedSkills.length" class="cfg-skillsec"
                 :class="{ split: promptSkills.length || stagedSkills.length }">
              <!-- 🔴 这里**原来有一段开场白**（「由管理员上传，常驻的只有名字与一句话……与上面的
                   方案分开计数，各自最多 N 条」），2026-10-05 用户点名撤掉 ⇒ **别再加回来**。
                   它撤掉之后本段靠两样东西自我说明：行尾那枚「上传」标记（`cfg-src`）、
                   以及勾满时**复选框自己变灰**（`atUploadedCap`）。⚠️ 代价：**屏上不再有
                   任何地方写出那个配额数** —— 上限只在勾满那一刻由禁用态体现。

                   🔴 `split` 那个条件类是**第二批的补丁**（同日，用户：「技能上面咋还有一排虚线」）：
                   那排虚线（`border-top`）的全部意义是"这一批与**上面那批**不是一回事"，
                   而上面那批（方案 / 流程）出厂是空的（`SCENARIOS = {}` / 无流程注册表）
                   ⇒ 虚线上头**什么都没有**，只剩一排光秃秃的线。⚠️ 而这时候那句
                   `.cfg-none`「平台没有内置技能…」**也不渲染**（`items` 里含上传技能、
                   非空）⇒ 虚线上是**完全空白** —— 一个"分隔符"隔开了空气。
                   ⇒ 有条件地画：`promptSkills.length || stagedSkills.length`。
                   ⛔ 别改成恒画（回到今天这个 bug），也⛔ 别整个删掉（平台哪天再发一条
                   内置方案，它就是那两批之间唯一的视觉分界）。 -->
              <label v-for="s in uploadedSkills" :key="s.id" class="cfg-tool"
                     :class="{ off: !isOn(s.id) && atUploadedCap }" :title="s.description">
                <input type="checkbox" :checked="isOn(s.id)"
                       :disabled="!isOn(s.id) && atUploadedCap" @change="toggleSkill(s.id)">
                <span class="cfg-tool-nm">{{ s.name }}</span>
                <!-- 版本紧跟名字（同方案那行）：它**修饰这条技能**。 -->
                <span class="cfg-tool-fd">v{{ s.version }}</span>
                <!-- 🔴 来源标记，⛔ 不是装饰：它区分"正文整段注入"与"只挂名片"
                     两种**对模型行为不同**的东西 —— 管理员据此判断该不该指望模型
                     已经读过正文。 -->
                <span class="cfg-src">上传</span>
                <span v-if="s.blocked_by.length" class="cfg-note">
                  {{ blockedText(s) }}
                </span>
                <code>{{ s.id }}</code>
              </label>
            </div>

            <!-- 🔴 存着、但注册表里已经没有的**必须单独说**：不说的话界面显示
                 "勾了 3 条、列表里只有 2 条"，而用户没有任何办法知道第 3 条去哪了。
                 后半句（"下次改动会清掉"）是**如实交代**：`skill_ids` 是整表替换，
                 而写回来的表从这个列表重建 ⇒ 那些 id 会被自然丢掉。
                 ⛔ 别把它写成"点这里清理"的按钮：本组没有那种"顺手删一下"的动作，
                 而且真正该动的是平台侧（把它加回来才是用户的目的）。 -->
            <p v-if="app.agentCfg.skills.unknownIds.length" class="cfg-note">
              本空间还存着 {{ app.agentCfg.skills.unknownIds.length }} 条平台已撤下的技能
              （<code>{{ app.agentCfg.skills.unknownIds.join('、') }}</code>）——
              它们不会生效，也不在上面的列表里；在这里改动任何一项时会被一并清掉。
            </p>

            <!-- 🔴 这一段解释的是**方案**（`promptSkills`）；一条方案都没有时，它整段都在
                 描述一个**不存在的东西** ⇒ 必须跟着方案一起消失（⛔ 别只删最后那句：
                 前两句同样是关于方案的）。⚠️ 出厂是"零方案"的常态 ⇒ 这里平时不渲染。 -->
            <p v-if="promptSkills.length" class="cfg-note">
              这些给的是<strong>怎么干活的提示</strong>：勾上它
              <strong>不会</strong>让别的工具消失，也<strong>不保证</strong>模型一定照做。
              方案最多同时启用 {{ app.agentCfg.skills.maxIds }} 条。
            </p>
          </template>
        </div>
      </details>
    </div>

    <!-- ══ 提示词的两个弹窗 ══════════════════════════════════════════════
         🔴 挂在**根节点上、`.wb-cfg-body` 之外**：`.wb-cfg-body` 是 `overflow-y:auto`
         的滚动容器，弹窗留在里面虽然 `position:fixed` 也能跑，但一旦哪天有人给某个
         祖先加上 `transform`（本仓零 modal 依赖，全靠 fixed），它就会被**裁进滚动区** ——
         而那个症状（弹窗只露一半、拖不动）跟"样式写错了"长得一样，排查方向全错。

         🔴 复用 `.ext-sk-mask` / `.ext-sk-modal` / `.ext-btn`（同在 `agent.css`）：
         ⛔ 别为这两个弹窗再写一套遮罩 —— 同一个形状两处维护，第二次改必然漏一处。 -->
    <div v-if="editOpen" class="ext-sk-mask" @click.self="closePromptEdit">
      <div class="ext-sk-modal" style="width:min(760px,100%)">
        <div class="ext-sk-head">
          <span v-html="Icons.doc"></span>
          <span>编辑系统提示词</span>
          <code class="ext-sk-sid">{{ prompt.tplId }}</code>
          <button class="ext-btn" style="margin-left:auto" @click="closePromptEdit"
                  :disabled="promptSave === 'saving'" title="关闭（不保存）">
            <span v-html="Icons.close"></span>
          </button>
        </div>
        <div class="ext-sk-body">
          <!-- ⚠️ 编辑框里是**存储里的那份 system_prompt**（= 当前生效的那段），
               ⛔ 不是"当前 + 工具清单"：清单是每轮现拼的，冻进模板就成了会过期的假说明。 -->
          <textarea v-model="promptDraft" class="cfg-prompt-edit" spellcheck="false"
                    placeholder="系统提示词…"></textarea>
          <p class="cfg-note">
            保存时会<strong>先把当前这份存进历史</strong>，所以改错了能在「历史版本」里回滚。
            🔴 这里<strong>只有提示词本身</strong> —— 工具清单由平台每轮现拼（它随「内部能力包 /
            外部能力包」两组开关变），⛔ 别把清单粘进来。
          </p>
          <!-- 「改回内置」走**同一条 PUT**（⛔ 不单做一个"恢复默认"端点）：
               那样这条恢复动作会**绕过留档**，于是"恢复默认"本身不可撤销。 -->
          <p v-if="editErr" class="ext-msg err">{{ editErr }}</p>
        </div>
        <div class="ext-sk-foot">
          <button class="ext-btn primary" :disabled="editBusy || !promptDraft.trim()"
                  @click="submitPromptEdit">
            {{ editBusy ? '保存中…' : '保存' }}
          </button>
          <button class="ext-btn" :disabled="editBusy" @click="closePromptEdit">取消</button>
          <button class="ext-btn" :disabled="editBusy || promptDraft === prompt.defaultSystemPrompt"
                  title="把内置原文填进编辑框（仍然要点保存才生效）"
                  @click="promptDraft = prompt.defaultSystemPrompt">
            填入内置原文
          </button>
          <span class="cfg-note" style="margin-left:auto">保存后下一次提问生效</span>
        </div>
      </div>
    </div>

    <div v-if="historyOpen" class="ext-sk-mask" @click.self="historyOpen = false">
      <div class="ext-sk-modal" style="width:min(760px,100%)">
        <div class="ext-sk-head">
          <span v-html="Icons.history"></span>
          <span>提示词历史版本</span>
          <span class="cfg-n">{{ prompt.versions.length }}/{{ prompt.maxVersions }}（留最近这些）</span>
          <button class="ext-btn" style="margin-left:auto" @click="historyOpen = false"
                  :disabled="promptSave === 'saving'" title="关闭">
            <span v-html="Icons.close"></span>
          </button>
        </div>
        <div class="ext-sk-body">
          <!-- 🔴 这句是这一屏最要紧的一句实话：列表里**每一行都是"被替换掉的那一版"**，
               ⛔ 不含当前值。不写清楚的话，用户会以为"第一行不见了 = 丢了"，
               或者把最后一行当成"最新一版"（它其实是**上一次被顶掉的那个值**）。 -->
          <p class="cfg-note">
            每保存一次，<strong>被替换掉的那一版</strong>就存一条到这里（⛔ 列表里没有"当前值"）。
            回滚会把选中的那一版写回，<strong>并且先把当前值也存一条</strong> ⇒ 回滚本身也能再回滚。
          </p>
          <div v-if="!prompt.versions.length" class="cfg-none">
            还没有历史版本 —— 这个空间的提示词还是内置原文，或者所有改动都发生在留档功能上线之前。
          </div>
          <div v-for="v in prompt.versions" :key="v.id" class="cfg-ver">
            <div class="cfg-ver-hd">
              <span class="cfg-ver-time">{{ v.created_at }}</span>
              <span v-if="v.author" class="cfg-ver-by">{{ v.author }}</span>
              <button class="ext-btn" style="margin-left:auto"
                      :disabled="promptSave === 'saving'" @click="doRollback(v)">
                <span v-html="Icons.restore"></span>回滚到这一版
              </button>
            </div>
            <div class="cfg-ver-pv">{{ v.preview }}</div>
          </div>
          <p v-if="histErr" class="ext-msg err">{{ histErr }}</p>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { groupOf, labelOf, TOOL_GROUP_ORDER, TOOL_GROUP_OTHER } from '../lib/tool-labels.js'
import { copyText } from '../lib/clipboard.js'

/* 左栏 = PRD 的「Agent 配置」。
 *
 * ⚠️ 施工状态：**步 1 骨架 + 步 2 技能启停 + 步 3 知识库多选 + 步 4 提示词与记忆轮数
 * + 步 5 外部能力包**都已落地。
 * 🆕 「外部能力包」编为**分组 2b**：它**不对应 PRD 的任何编号**，
 * 编号取 2b 是为了不动既有那几处「分组 N」注释。
 * 🆕 **2026-09-29 位置变过一次**：用户拍板「对话中是否启用」在这里选 ⇒ 本组从第 3 位
 * 上提到第 2 位（提示词之后、内部能力包之前）。⇒ **编号与位置从此不一致**，这是有意的：
 * 判据是模板里 `cfg-grp` 的**出现顺序**，⛔ 别按编号数位次、也别为对齐去改编号。
 *
 * 🔴 步 4 的两组各有一条**「读不到」与「确实是空/默认」必须分开说**的纪律：
 * 提示词读不到时**不许画输入框**（那等于告诉用户"你的提示词是空的"——假结论，
 * 他据此重写一份就把真提示词覆盖了）；轮数读不到时不许画滑块（同理）。见各组的模板注释。
 *
 * 🗑️ PRD 的「**分组 5 · 环境变量**」**已删除**（2026-09-26 用户拍板）。它平台侧零对应物、
 * 当初留着只是让 PRD 的五个分组在界面上"数得齐" —— 而**凑数位本身是误导**：它让面板
 * 看起来"还有一个待建功能"，那个功能却连"删掉它损失什么"都答不上来。
 * ⇒ 分组编号**从此与 PRD 的五个编号不再一一对应**（缺 5），这是有意的，⛔ 别为对齐再补回来。
 *
 * 🔴 这里不做权限判定。左栏的写权限（B8：空间管理员及以上）在**壳**上定，
 * 同 `ChatView.showTrace` 那条注释的理由：能不能看到这一栏是**准入**问题，
 * 不该由组件内部放一个"点了会 403"的按钮来表达。
 * ✅ 壳上判的是 `App.vue::canConfigAgent`（`app.level >= 100`，即 B8 的 `admin`+），
 * **与这一栏的设计意图对齐**。
 * 🔴 后端**自己再判一次**：`PUT /agent/config` 走 `_require_admin` + 模块闸门，
 * 前端门只是不给用户看一个必然失败的东西，**不是**安的防线。
 */
const app = useAppStore()
defineEmits(['collapse'])

/* 🆕 2026-10-05 · 题头那枚药丸：原来恒写着字面量「本空间」，现在写**这个空间叫什么**。
   四挡回退，⛔ 一挡都不能少（每一挡的失效形态都是**看着正常**）：
     ① 服务端给了名字 —— 正常路径；
     ② 名字没给但 id 是 `default` ⇒「默认空间」（口径照抄门户 `static/js/app.js::tenantName`，
        这两个 SPA 显示的是同一个东西，⛔ 别各写一套）；
     ③ 名字没给、id 有 ⇒ 显示 id（它**是真的**，只是不好看）；
     ④ 连身份都没读到（`/auth/me` 失败）⇒ 回落到原来那三个字。
   🔴 **⛔ 不能直接渲染 `app.tenantName`**：读不到时它是空串 ⇒ 那枚药丸变成
   **一块空白灰底**（看着像"加载中"或"坏了"），而 build 与全部结构检查**全绿**。
   ⚠️ 这枚只是**范围声明**（"这些配置属于这个空间"），不是页面标题 —— 所以它跟在
   「Agent 配置」后面、刻意做得比标题轻。悬停给一句范围说明，把"本空间"这层意思补回来。 */
const spaceLabel = computed(() =>
  app.tenantName || (app.tenantId === 'default' ? '默认空间' : '') || app.tenantId || '本空间')

/* 参数（有哪些工具/库）在这里读；**状态**（各自开没开）归 `app.agentCfg`。
   两条分开的理由写在模板里那段注释上 —— 合成一条的失效形态是"点了弹回原状"。 */
onMounted(() => {
  // ⚠️ 三者都在 store 里自带守卫：`loadAgentConfig` 会放过未落库的修改，
  // `loadKbs` 只真拉一次，`loadAgentPrompt` 每次真拉（提示词可能被**别的**管理员
  // 在另一处改过 —— 这条读面本来就该是新的一次）。面板是 v-if 挂载的
  // （收起再展开会重建），所以这里的重复调用是常态，不是异常。
  app.loadAgentConfig()
  app.loadKbs()
  app.loadAgentPrompt()
})

// ── 提示词（分组 1）───────────────────────────────────────────────────────
const prompt = computed(() => app.agentPrompt)
/** 「拿得到内容」才算这一组话能说 —— 读失败时**连历史条数都不显示**：
 *  那个 `0` 是假的（历史读不到 ≠ 没有历史），而它是用户判断"能不能回滚"的唯一依据。 */
const promptOn = computed(() => prompt.value.loaded && !prompt.value.failed)

const editOpen = ref(false)
const promptDraft = ref('')
const editErr = ref('')
/** 🔴 保存中 = 编辑器**整个锁住**（按钮 disabled + 关闭按钮也锁）。
 *  不锁的话：连点两次保存 = 两次 PUT = 历史里两条（第二轮 `record` 拿到的 current
 *  已经被第一次改了，值不同 ⇒ **去重拦不住**）⇒ 把 50 条上限白白吃掉两条。 */
const editBusy = computed(() => app.promptSave === 'saving')

const historyOpen = ref(false)
const histErr = ref('')

function openPromptEdit() {
  promptDraft.value = prompt.value.systemPrompt
  editErr.value = ''
  editOpen.value = true
}

/** 🔴 关闭**只关弹窗，不回滚草稿**（草稿留在 `promptDraft` 里，下次打开会重新取当前值）。
 *  ⛔ 不做"未保存就拦一下"的二次确认：这个弹窗没有"脏了就丢重要东西"的形态
 *  （提示词在服务端有历史、且取消就是取消），多加一道确认只会训练用户无脑点"确定"。 */
function closePromptEdit() {
  editOpen.value = false
  editErr.value = ''
}

async function submitPromptEdit() {
  editErr.value = ''
  try {
    const d = await app.saveAgentPrompt(promptDraft.value)
    // ⚠️ `changed=false` 是**成功**语义（内容与当前值逐字相同，服务端没写也没留档），
    // 照实把它的话转出来，⛔ 别一律报"已保存" —— 那会让"我点了保存怎么历史没变"
    // 变成一个无法解释的现象。
    // ⚠️ 本仓的 toast 只有**两种颜色**（`App.vue`：error 红、其余绿）⇒ 这里不传第二参：
    // 那句"未做改动"是实话，但它**不是错误**（染红会让人以为白改了）。
    app.t(d.message || '已保存')
    closePromptEdit()
  } catch (e) {
    // 🔴 **留在弹窗里**：关掉的话，用户那段千字提示词随弹窗一起没了，
    // 而这次 400/403 **不会留下任何痕迹**（审计也不会有 —— 请求没走完）。
    editErr.value = e.message || '保存失败'
  }
}

function openPromptHistory() {
  histErr.value = ''
  historyOpen.value = true
}

async function doRollback(v) {
  histErr.value = ''
  try {
    const d = await app.rollbackAgentPrompt(v.id)
    app.t(d.message || '已回滚')
    // ⛔ **不关历史弹窗**：回滚成功后列表会刷新（响应里带新历史），
    // 用户很可能想接着往回或往前再走一步 —— 关掉他就得重新点开、
    // 而"重新点开"这一步在新手眼里等于"刚才那下到底成没成"。
  } catch (e) {
    histErr.value = e.message || '回滚失败'
  }
}

// ── 记忆轮数（分组 4）─────────────────────────────────────────────────────
// 🔴 草稿与真值**分开放**：滑块绑的是 `turnsDraft`（跟手指走），落库只发生在松手时
// （`@change`）。直接把滑块的 `input` 接到 `saveAgentConfig` 的话，拖到底会发几十次
// PUT —— 800ms 防抖能合并一部分，但中间那几次是**真写库**的（每次都要写一遍租户配置）。
const turnsDraft = ref(0)
// ⚠️ 用 `watch` 而不是在 `onMounted` 里赋一次：`loadAgentConfig` 是**异步**的，
// 挂载那一刻它还没回来 ⇒ 只赋一次会把草稿钉在初值 0 上，而滑块看上去是"设成 0 了"。
watch(() => app.agentCfg.contextTurns, v => { turnsDraft.value = v }, { immediate: true })

function onTurnsInput(e) {
  // `<input type=range>` 的 `value` 是**字符串** ⇒ 必须 `Number()`：
  // 直接存字符串的话，`turnsDraft === 0` 这个判断（下面那句 0 轮的说明）永远不成立
  // —— 而 `"0" === 0` 是 `false` 这种错**不会报任何东西**。
  turnsDraft.value = Number(e.target.value)
}

function commitTurns() {
  // 🔴 数字没变就**一个字节都不发** —— 哪怕这一格现在还是「跟随平台默认」。
  // 发的话会把 `None`（没表态）变成 `N`（表态了），而**数字上一个字都没变**：
  // 用户只是点了一下滑块、松了手，代价却是**永久脱离平台默认**（见下面那句单向门）。
  // ⚠️ `change` 事件在"点了但没拖动"时**照样会触发** ⇒ 少了这道守卫，
  // 误触一下就静默改了语义。
  if (turnsDraft.value === app.agentCfg.contextTurns) return
  app.saveAgentConfig({ context_turns: turnsDraft.value })
}

/* ── 「清空我的记忆」（分组 4 · 设计稿 §8.1 方案 B）───────────────────────────
   🔴 **武装态**（与对话列表那颗 🗑 同一条交互语言）：第一下什么都不删，
   只把这颗键自己变成「再点一次即清空」。⛔ 不用原生 `confirm`、⛔ 不做二级窗
   ——「就地做」是本仓既有纪律（`ConversationList.vue::onTrash` 那段注释里
   存着用户打回第一版时的原话）。

   ⚠️ **出口只有一个：再点一下**。这里**刻意不做**"关掉浮层就解除"那条
   （对话列表有，是因为那颗 🗑 在浮层里、关掉浮层是它的天然出口）：
   本组件挂在**常驻的左栏**里，收的只有 `<details>` 而**组件并不卸载**
   ⇒ 没有等价的"关掉了"信号可用。⇒ 改成 **8 秒自解武装**。
   取舍如实写在这里：不设超时的话，用户武装之后去干别的、回来随手一点就
   **静默清空全部记忆** —— 那比"武装态自己消失、用户得重新点一下"贵得多。 */
const memArmed = ref(false)
const memBusy = ref(false)
let memTimer = null

function disarmMemories() {
  memArmed.value = false
  if (memTimer !== null) { clearTimeout(memTimer); memTimer = null }
}

async function onClearMemories() {
  if (memBusy.value) return
  if (!memArmed.value) {
    memArmed.value = true
    memTimer = setTimeout(() => { memArmed.value = false; memTimer = null }, 8000)
    return
  }
  disarmMemories()
  memBusy.value = true
  try {
    const r = await app.clearMemories()
    /* 🔴 报**真删掉的条数**，⛔ 不是一律说「已清空」：一条都没有时说「已清空」
       是句没有信息量的假话（用户会以为"原来有、刚被我删了"）。
       服务端 `DELETE /agent/memories` 回的就是 `deleted`/`detached` 这两个数。 */
    const n = (r && r.deleted) || 0
    app.t(n ? `已清空 ${n} 条长期记忆` : '没有可清空的长期记忆')
  } catch (e) {
    app.t('清空失败：' + ((e && e.message) || e), 'error')
  } finally {
    memBusy.value = false
  }
}

// ── 两个预算（分组 6）─────────────────────────────────────────────────────
// 🔴 草稿与真值**分开放**（同 `turnsDraft`）：滑块绑草稿（跟手指走），落库只在松手时。
// ⚠️ 用 `watch` 而不是 `onMounted` 里赋一次：`loadAgentConfig` 是**异步**的，
// 挂载那一刻它还没回来 ⇒ 只赋一次会把草稿钉在初值上，而滑块看上去是"设成那个值了"。
const itersDraft = ref(1)
const timeoutDraft = ref(0)
// 🆕 输入上限（批 9）：同一套草稿/真值分离（⛔ 别把滑块的 `input` 直接接上 `saveAgentConfig`）。
const inputMaxDraft = ref(0)
watch(() => app.agentCfg.maxIters, v => { itersDraft.value = v }, { immediate: true })
watch(() => app.agentCfg.totalTimeoutS, v => { timeoutDraft.value = v }, { immediate: true })
watch(() => app.agentCfg.contextInputMax, v => { inputMaxDraft.value = v }, { immediate: true })

// `<input type=range>` 的 `value` 是**字符串** ⇒ 必须 `Number()`（同 `onTurnsInput`）。
function onItersInput(e) { itersDraft.value = Number(e.target.value) }
function onTimeoutInput(e) { timeoutDraft.value = Number(e.target.value) }
function onInputMaxInput(e) { inputMaxDraft.value = Number(e.target.value) }

/** 秒 → 人话。⛔ 未知（`0` = 还没读到）不显示成「0 秒」—— 未知 ≠ 零。 */
function fmtTimeout(s) {
  if (!s) return '—'
  return s % 60 === 0 ? `${s / 60} 分钟` : `${s} 秒`
}
// 标题行那两条进度条走**真值**，滑块旁边那个走**草稿** —— 拖动过程中本来就不同。
// 🔄 2026-11-08：原来的 `budgetSummary`（一行字）被进度条取代，那个 computed 已删。
const timeoutDraftLabel = computed(() => fmtTimeout(timeoutDraft.value))
/** 滑块左半段（已经走过的那一截）的填充百分比 —— 交给 CSS 变量 `--slider-p`，
 *  由 `agent.css` 的 `::-webkit-slider-runnable-track` 那条渐变读它。
 *  四个滑块（记忆轮数 + 本组三项）**都要绑**：漏一个的形态是那一格永远空轨，
 *  而旁边三格都填着，看着像"这一项没有值"（判据在 `checks/step2b_struct_check.js` ③g）。
 *  🔴 **分母守卫不是可选的**：`max <= min` 时 `(v-min)/0` 是 `NaN` ⇒ 拼出来 `NaN%`
 *  ⇒ 整条 `background` 在**计算值阶段**被判非法 ⇒ 轨道**整条变透明**（滑块看着"还在"，
 *  只是那道轨没了），而 build 与四个闸门全绿 —— 平台把某一项的上下界配成相等就命中。
 *  ⚠️ 结果夹到 0~100：草稿可能短暂落在界外（后端下发的值变了、草稿还是旧的），
 *  不夹的话渐变会画出界（Chrome 上表现为整条被填满，同样看不出是错的）。 */
function fillStyle(v, min, max) {
  const n = Number(v)
  const lo = Number(min)
  const hi = Number(max)
  let pct = 0
  if (hi > lo && Number.isFinite(n)) {
    pct = Math.min(100, Math.max(0, ((n - lo) / (hi - lo)) * 100))
  }
  return { '--slider-p': pct.toFixed(1) + '%' }
}

/** 两个预算**成对提交** —— 它们是一条耦合约束的两半，见模板那段注释。
 *  ⚠️ 「数字没变就一个字节都不发」的判据是**这一对**有没有变，⛔ 不是被拖的那一个：
 *  只拖轮次、预算没动时也把预算带上 —— 带的是用户**此刻在屏幕上看到的那两个数**，
 *  而服务端的耦合校验用的正是"生效的那一对"。只发一个的话，另一半在服务端取的是
 *  库里（或平台默认）的值，那可能与用户眼前显示的不是同一个数（例如平台默认被改过、
 *  而本空间还没冻结）⇒ 校验结论会**违背他看到的东西**。
 *  ⚠️ 副作用如实说：拖动**任一项**都会让两项一起从"跟随平台默认"变成"本空间自己的值"
 *  （界面那句单向门提示就是为它写的）。 */
function commitBudget() {
  const iters = itersDraft.value
  const budget = timeoutDraft.value
  if (iters === app.agentCfg.maxIters && budget === app.agentCfg.totalTimeoutS) return
  app.saveAgentConfig({ max_iters: iters, total_timeout_s: budget })
}

/** 🆕 输入上限（批 9）**单独提交** —— ⛔ 不并进 `commitBudget`：上面那一对是耦合约束的
 *  两半，这一项与"轮次 × 每次最坏 ≲ 预算"无关（服务端对它是另一条约束）。
 *  ⚠️ 同款守卫：数字没变就**一个字节都不发**（哪怕这一格现在还是「跟随平台默认」）——
 *  服务端把"带了这个键"读作**表态**⇒ 误触一下就会**永久脱离平台默认**。 */
function commitInputMax() {
  if (inputMaxDraft.value === app.agentCfg.contextInputMax) return
  app.saveAgentConfig({ context_input_max: inputMaxDraft.value })
}

/** 目录里那份停用态**只用于兜底播种**（`bootstrap` 里），界面一律读本地乐观值。 */
const enabledCount = computed(
  () => app.builtinCatalog.filter(t => !isToolOff(t.name)).length)

const atKbCap = computed(() => app.agentCfg.kbIds.length >= app.agentCfg.kbMax)

function isToolOff(name) { return app.agentCfg.disabledTools.includes(name) }
function isKbOn(id) { return app.agentCfg.kbIds.includes(id) }

/* ── 内部能力包：搜索 / 业务分组 / 高危汇总（2026-11-08，用户点单）─────────────
   🔴 三样都只改**呈现**：数据源仍只有 `app.builtinCatalog`（⛔ 不是 `app.tools` ——
   停用一个，那一行就整行消失、再也没有勾回来的入口），勾选态仍读
   `agentCfg.disabledTools`（本地乐观值）。分组表在 `lib/tool-labels.js`（纯装饰）。
   ⚠️ 「高危」的判据仍是 `readonly` —— 后端 `space_toggleable` 放宽到写工具时，
   这个标会自动亮（写工具批已兑现过一次），⛔ 别在这里另造一个字段。 */
const toolQuery = ref('')
const riskOnly = ref(false)
/** 组名 → 是否展开。缺键 = **默认收起**（22 行全摊开正是用户要消掉的那面墙）。 */
const toolGroupsOpen = ref({})

const highRiskTools = computed(() => app.builtinCatalog.filter(t => !t.readonly))
const highRiskOn = computed(() => highRiskTools.value.filter(t => !isToolOff(t.name)))

const visibleTools = computed(() => {
  const q = toolQuery.value.trim().toLowerCase()
  return app.builtinCatalog.filter(t => {
    if (riskOnly.value && t.readonly) return false
    if (!q) return true
    return t.name.toLowerCase().includes(q)
      || String(labelOf(t.name)).toLowerCase().includes(q)
  })
})

const toolGroups = computed(() => {
  const buckets = new Map()
  for (const t of visibleTools.value) {
    const g = groupOf(t.name)
    if (!buckets.has(g)) buckets.set(g, [])
    buckets.get(g).push(t)
  }
  const names = [...TOOL_GROUP_ORDER, TOOL_GROUP_OTHER].filter(g => buckets.has(g))
  // ⚠️ 兜底：`groupOf` 哪天返回一个不在顺序表里的组名，那几条⛔ 不能整组消失。
  for (const g of buckets.keys()) if (!names.includes(g)) names.push(g)
  return names.map(g => ({ name: g, items: buckets.get(g) }))
})

function groupOn(g) { return g.items.filter(t => !isToolOff(t.name)).length }
function isGroupOpen(name) {
  // 🔴 筛选时**一律展开**：搜到了却折叠着，用户会以为「没搜到」。
  if (toolQuery.value.trim() || riskOnly.value) return true
  return !!toolGroupsOpen.value[name]
}
function toggleGroupOpen(name) {
  toolGroupsOpen.value = { ...toolGroupsOpen.value, [name]: !isGroupOpen(name) }
}
/** 组头那颗三态框：一次提交**整组** ⇒ 只发一次 PUT。
 *  ⛔ 别在循环里逐条调 `toggleTool`（那是 N 次落库、N 次防抖，中间态还会闪）。 */
function toggleGroupTools(g) {
  const off = new Set(app.agentCfg.disabledTools)
  const allOn = g.items.every(t => !off.has(t.name))
  for (const t of g.items) { if (allOn) off.add(t.name); else off.delete(t.name) }
  app.saveAgentConfig({ disabled_tools: [...off].sort() })
}
function clearToolFilter() { toolQuery.value = ''; riskOnly.value = false }

/* ── 知识库 id：截断 + 悬浮看全 + 点击复制 ─────────────────────────────────
   🔴 复制走 `lib/clipboard.js`（⛔ 不自己写 `navigator.clipboard`：本平台 http
   内网部署下它**不存在**，只写现代 API 那条会点一下什么都不发生、也不报错）。 */
const copiedKb = ref('')
function shortId(id) {
  const s = String(id || '')
  return s.length > 8 ? s.slice(0, 8) + '…' : s
}
async function copyKbId(id) {
  if (!(await copyText(id))) return
  copiedKb.value = id
  setTimeout(() => { if (copiedKb.value === id) copiedKb.value = '' }, 1500)
}

/* ── 预算：**当前设置 / 平台允许上限**的进度条 ───────────────────────────────
   ⚠️ 不是「已用」—— 本屏没有用量数据源（用量在 `agent_turns` / 成本表里，
   不在这条读面上），⛔ 别编一个「已用」出来。 */
function meterStyle(v, max) {
  const n = Number(v); const m = Number(max)
  const pct = (m > 0 && Number.isFinite(n)) ? Math.min(100, Math.max(0, (n / m) * 100)) : 0
  return { '--meter-p': pct.toFixed(1) + '%' }
}
function meterClass(v, max) {
  const n = Number(v); const m = Number(max)
  return m > 0 && Number.isFinite(n) && n / m >= 0.8 ? 'warn' : ''
}

/* ── 外部能力包（分组 2b）──────────────────────────────────────────────────
   🔴 阻断码 → 人话。**码表与后端 `mcp_ext/loader.py::BLOCKERS` 一一对应**
   （那边是唯一权威，加新码时这里跟着加）。
   ⚠️ **缺码回落成码本身**（`|| code`）而不是空串：一个新码会露在界面上，
   而空串会表现成「装不上：」后面什么都没有 —— 后者看上去像渲染 bug、不指向答案。 */
const EXT_BLOCK_TEXT = {
  tenant_off: '本空间未开通外部工具（要平台管理员在空间管理里开通）',
  platform_off: '平台侧总开关关着',
  server_off: '这个服务没启用',
  orphan_unknown: '远端清单未就绪（要平台管理员在「外部工具」屏点一次检测）',
  skill_off: '平台侧这个能力包没启用',
  tool_off: '远端工具没勾选启用',
  // 🪦 2026-10-01 退役：这里原有 `egress_unset: '没声明数据出境口径'`。
  // 口径不再是准入条件 ⇒ 后端 `loader._tool_blockers` 不再产出这个码（见那边的墓志），
  // 前端这格跟着删。⛔ **别加回来** —— 留着它只会让"码表与后端 BLOCKERS 一一对应"
  // 那句注释变成假话（多出来的那一格永远不会被命中）。
  orphan: '远端已经没有这个工具了',
  pack_gone: '平台配置里已经没有这个能力包了',
  // 🔴 与上一行**不是同一件事**：这条是"读不到平台配置，判不了"（可能还在）。
  // 归一成 `pack_gone` 会让一次库抖动把每条停用记录都显示成"平台已无此包"。
  pack_gone_unknown: '读不到平台配置，无法判断它还在不在（取消停用即可清掉这条）',
  // 🔴🔴 **批 15（D4）新增两条**：包里的工具**一部分**坏了。
  // ⛔ 它们与上面九条**不是一类** —— 上面每一条都是"**整个包**装不上"，
  // 这两条是"包装得上、只是少几个工具" ⇒ 判"能不能装"必须把它们排除在外
  // （见 `EXT_PARTIAL_CODES`）。留在这里是因为它们**确实会出现在 `blocked_by` 里**，
  // 而码表与后端 `loader.BLOCKERS` 必须一一对应（缺一格就掉进"原样显示码"的兜底）。
  tools_partial_off: '包里有工具没勾选启用（其余照常可用）',
  tools_partial_orphan: '包里有工具远端已下架（其余照常可用）',
}

/** 🔴 上面那两条**不致命**的码（后端 `loader.PARTIAL_BLOCKERS` 的手写镜像）。
    ⚠️ Python 那边加了新码而这里不跟的症状：界面把它当致命 ⇒ 一个**正常挂着工具**的包
    被显示成"装不上"、连勾选框都不给；反之把致命的漏进来 ⇒ 装不上的包看着能用。 */
const EXT_PARTIAL_CODES = ['tools_partial_off', 'tools_partial_orphan']

/** 本空间停用了没（**本地乐观值**，⛔ 不是目录里的 `space_disabled`）。 */
function isExtOff(key) { return app.agentCfg.disabledSkills.includes(key) }

/** 除「本空间停用」与「部分工具坏了」之外的阻断码 —— 即**真会让整包装不上**的那些。
    ⛔ **必须排掉 `space_disabled`** —— 那个码说的是"这行是你自己关的"（可处置、
    且是下面那个框要管的事），留着它会让**每一行停用中的包**都多出一句"装不上"，
    把真正装不上的那些淹掉。
    🔴 **也必须排掉那两条"部分"码**（批 15）：它们不是"装不上"的理由
    ⇒ 留着会让 `extTotal`/`extOnCount`/`canToggleExt` 三个判据**一起判错**。
    ⚠️ ⛔ **不许改成"`blocked_by` 空不空"**：`blocked_by` 里带着部分码时**非空**，
    而那个包是装配得上的。 */
function extBlockedOther(r) {
  return (r.blocked_by || []).filter(
    c => c !== 'space_disabled' && !EXT_PARTIAL_CODES.includes(c))
}

function extBlockedText(r) {
  return extBlockedOther(r).map(c => EXT_BLOCK_TEXT[c] || c).join('、')
}

/** 「部分工具坏了」那两条码（包**照样装配**，只是少了下面列出来的那几个工具）。 */
function extPartialOther(r) {
  return (r.blocked_by || []).filter(c => EXT_PARTIAL_CODES.includes(c))
}

function extPartialText(r) {
  return extPartialOther(r).map(c => EXT_BLOCK_TEXT[c] || c).join('、')
}

/** 这个包里**用不了的**那几个工具名（后端 `tools` 数组里 `available` 为假的那几个）。
    🔴 名字**只从这个数组来** —— ⛔ 别从码里猜：码里刻意不带工具名
    （带参数会掉进上面那句"缺码回落成码本身"的兜底分支，界面上显示的是码）。 */
function extDeadTools(r) {
  return (r.tools || []).filter(t => t && !t.available).map(t => t.name)
}

/** 给不给勾选框：平台侧没有别的阻断 ⇒ 给；**或者**这行现在就停用着 ⇒ 也给
    （取消停用是清掉它的**唯一**动作，⛔ 不能因为"平台侧也装不上"就把这个入口收掉）。 */
function canToggleExt(r) {
  return extBlockedOther(r).length === 0 || isExtOff(r.key)
}

/* 计数**只数"可装配的那部分"**（平台侧没有致命阻断的）：
   把平台侧装不上的行算进分母，比例会永远到不了 M/M，看上去像坏了。
   ⚠️ 断言的基准是**目录里那份** `blocked_by`（平台事实，不随本地点击变），
   ⛔ 不是本地停用表 —— 拿本地那份数，用户刚点一下分母就跟着动。
   🔴 **批 15：判据是 `extBlockedOther`（排掉部分码），⛔ 不是"`blocked_by` 空不空"**
   —— 一个包可以有"部分工具坏了"而**照样装配**，判空会让它从分子分母里一起消失。 */
const extTotal = computed(
  () => (app.extCatalog || []).filter(r => extBlockedOther(r).length === 0).length)
const extOnCount = computed(
  () => (app.extCatalog || []).filter(
    r => extBlockedOther(r).length === 0 && !isExtOff(r.key)).length)

/* 🔴 发的是**整表**（后端对每张停用表是**整块替换**，不是增量）——
   增量发的失效形态是"停用一个把别的全恢复了"。用后端下发的 `r.key`，
   ⛔ 前端**不许**自己拼 `server_id + '/' + skill_id`（那是 `skill_key` 的第二个实现，
   两边分隔符漂移的症状是「永远停用不掉、且不报错」）。 */
function toggleExtSkill(r) {
  const off = new Set(app.agentCfg.disabledSkills)
  if (isExtOff(r.key)) off.delete(r.key)
  else off.add(r.key)
  // 排序只为让落库的值稳定（后端 `GET /config` 也回排好序的），⛔ 不是语义要求。
  app.saveAgentConfig({ disabled_skills: [...off].sort() })
}

/* 🔴 `disabled_tools` 是**停用表**（列在里面 = 停用；缺键 = 全开），
   ⛔ 不是启用表 —— 写反了的表现是"勾一个反而把其它的全停了"。
   两个 toggle 都把**整表**发上去（后端是整块替换，不是增量），
   因此这里必须基于当前值算出全量。 */
function toggleTool(t) {
  const off = new Set(app.agentCfg.disabledTools)
  if (isToolOff(t.name)) off.delete(t.name)
  else off.add(t.name)
  // 排序只为让落库的值稳定（后端 `GET /config` 也回排好序的），⛔ 不是语义要求。
  app.saveAgentConfig({ disabled_tools: [...off].sort() })
}

function toggleKb(id) {
  if (!isKbOn(id) && atKbCap.value) return   // 与 `:disabled` 同一条件，防住键盘触发
  const cur = app.agentCfg.kbIds
  const next = isKbOn(id) ? cur.filter(x => x !== id) : [...cur, id]
  // ⚠️ 发送的是**勾选顺序**：后端 `_ordered_unique` 去重保序（不是 sorted），
  // 顺序对用户有意义。归属校验与上限都在服务端再判一次。
  app.saveAgentConfig({ kb_ids: next })
}

/* ── 技能（分组 7：方案 + 流程，一张目录一条线）─────────────────────────────
   🔴 阻断码 → 人话。两张码表**分开**（码本身就不一样：`tool_gone` 只有方案有，
   `unknown_id` 的措辞两边不同）。
   ⚠️ **缺码回落成码本身**（`|| code`）而不是空串 —— 同 `EXT_BLOCK_TEXT` 那条：
   空串会表现成「用不了：」后面什么都没有，看上去像渲染 bug、不指向答案。 */
const SCEN_BLOCK_TEXT = {
  module_off: '本空间没开通它要用的模块',
  tool_gone: '它引用的工具一条都没装配上',
  unknown_id: '平台已经没有这条技能了',
}
const FLOW_BLOCK_TEXT = {
  module_off: '本空间没开通它要用的模块',
  unknown_id: '平台已经没有这条技能了',
  // 🆕 2026-10-02：本空间的**轮次预算**比这条流程的步数还少 ⇒ 整条不挂载
  // （判据在服务端 `staged._resolve`，⛔ 界面**不**自己拿 `agentCfg.maxIters` 重判一遍：
  //  那就是第二份判据，而"界面说能装、这一轮没挂"两边都不报错）。
  // ⚠️ 措辞要同时点出**两个**可调的东西（流程长短 / 轮次预算）——只说"用不了"
  // 管理员只会去怀疑模型。
  budget_too_small: '本空间的轮次预算比这条流程的步数少 —— 它走不到最后一步',
}

/* 🔴🔴 **两批都是 `prompt` 模式，但必须分开渲染、分开计数**（S5′b）。
   `drive_mode` 只说"正文怎么注入"，**说不了"谁产出的"** —— 而这两件事在这里正相反：
   · 内置方案：正文**整段**进 system，配额是 `max_ids`；
   · 上传技能：system 里**只挂名片**（正文由模型调 `load_skill` 按需展开），
     配额是 `max_uploaded_ids`。
   按 `drive_mode` 归成一批的后果有两个，**都静默**：① 上传的那条看着与内置一模一样
   （管理员不知道它的正文要模型自己去取）；② 两边**共用一个上限**
   （勾满 3 条方案 ⇒ 上传那条的框点了没反应，而服务端两份配额各自算）。
   ⚠️ 判据用 `source`（来源），⛔ 不是 `id` 前缀之类的猜测。 */
/** 目录里的**内置方案那批**（`drive_mode === 'prompt'` 且**不是**上传的，可多选）。 */
const promptSkills = computed(
  () => app.agentCfg.skills.items.filter(
    s => s.drive_mode !== 'staged' && s.source !== 'uploaded'))
/** 🆕 S5′b：**上传**那批（`source === 'uploaded'`，`drive_mode` 也是 `prompt`）。 */
const uploadedSkills = computed(
  () => app.agentCfg.skills.items.filter(s => s.source === 'uploaded'))
/** 目录里的**流程那批**（`drive_mode === 'staged'`，互斥单选）。 */
const stagedSkills = computed(
  () => app.agentCfg.skills.items.filter(s => s.drive_mode === 'staged'))

/** 选中的**那条流程的 id**（`''` = 明确没启用）。判"这一条选没选中"读它，⛔ 不读 `f.enabled`。 */
const stagedOnId = computed(() => {
  const ids = app.agentCfg.skills.skillIds
  const hit = stagedSkills.value.find(f => ids.includes(f.id))
  return hit ? hit.id : ''
})
/** 选中的那条流程（目录里找不到 = 已撤下 / 没选 ⇒ `null`）。 */
const stagedOn = computed(
  () => stagedSkills.value.find(f => f.id === stagedOnId.value) || null)

/** 本空间的总启用条数（summary 上的 `n/m`）。 */
const skillOnCount = computed(() => app.agentCfg.skills.skillIds.length)
/** 🔴 **上限只数方案那批**（`max_ids` 是方案的上限，⛔ 不是"总数"）：
    把它当成总数的话，选了一条流程之后方案就**少一个名额**，而界面上看起来
    像"没勾满却不让勾了"（那句提示写的是"方案最多启用 3 条"）。 */
const atCap = computed(
  () => app.agentCfg.skills.skillIds
    .filter(id => promptSkills.value.some(s => s.id === id)).length
    >= app.agentCfg.skills.maxIds)

/** 🆕 S5′b：**上传那批自己的上限**。🔴 与 `atCap` 是两个数，⛔ 别求"或"：
    求或的话勾满上传会连方案一起锁死（而服务端两份配额各自算）。 */
const atUploadedCap = computed(
  () => app.agentCfg.skills.skillIds
    .filter(id => uploadedSkills.value.some(s => s.id === id)).length
    >= app.agentCfg.skills.maxUploadedIds)

/** 这一条 id 该按哪一份配额判（`:disabled` 与 `toggleSkill` 的守卫**共用它**）。
    ⚠️ 两处各写一份的失效形态：键盘触发（Enter/空格）能绕过 `:disabled` 写进一条
    超出配额的记录，而界面上那个框**看起来是灰的**（同 `toggleKb` 那条注释）。 */
function capFor(id) {
  return uploadedSkills.value.some(s => s.id === id) ? atUploadedCap.value : atCap.value
}

function isOn(id) { return app.agentCfg.skills.skillIds.includes(id) }
/** 原因码 → 人话。⛔ 传的是**一条 item**，不是码数组：码表按 `drive_mode` 选（见上）。 */
function blockedText(s) {
  const table = s.drive_mode === 'staged' ? FLOW_BLOCK_TEXT : SCEN_BLOCK_TEXT
  return '用不了：' + s.blocked_by.map(c => table[c] || c).join('、')
}
/** 这条技能引用、但**本次没装配上**的工具名。空数组 = 全都装上了（流程那批没有 `tools` ⇒ `[]`）。 */
function goneTools(s) {
  return (s.tools || []).filter(t => !t.available).map(t => t.name)
}

/* 🔴 `skill_ids` 是**启用表**（勾选的 id；缺键 = 一条都没启用），
   ⛔ 不是停用表 —— 与上面 `toggleTool` 的方向**正好相反**，别照抄那一份。
   发送的是**整个表**（后端整表替换），因此这里必须基于当前值算出全量。
   ⚠️ 与 `toggleKb` 同款：发的是**勾选顺序**（后端去重保序，不是 sorted），
   顺序对用户有意义（它决定那段提示词里方案的先后）。
   ⚠️ 上限判据与 `:disabled` 同源，防住键盘触发（同 `toggleKb` 那条）。
   ⛔ **不在这里做"清掉 unknown_ids"**：本表是从 `skillIds` 重建的，
   而那些 id 本来就不在里面 —— 顺手清理是**副作用**，别把它写成一个有意的动作。 */
function toggleSkill(id) {
  if (!isOn(id) && capFor(id)) return
  const cur = app.agentCfg.skills.skillIds
  const next = isOn(id) ? cur.filter(x => x !== id) : [...cur, id]
  app.saveAgentConfig({ skill_ids: next })
}

/* 🔴🔴 选一条流程 = **先把原来的那条拿掉，再把新的放进去** ——「互斥」在这里落地。
   少了前半句的后果不是"存了两条"（后端会 400，那是**响的**），
   而是**用户点一下就被整单打回**：他只做了一个界面上完全合法的动作
   （单选框，name 也对了），却拿到一个"流程只能启用一条"的错，
   而屏幕上看起来根本不可能违反它 —— 那是**最贵的一种报错**（用户无从修）。
   ⚠️ 新选的那条**追加在末尾**（后端落库时 `flow_id` 是单值键，顺序对它无意义；
   但线上 `skill_ids` 的顺序要与 `catalog()` 回吐的**同序**，末尾正是它的位置）。 */
function pickStaged(id) {
  const cur = app.agentCfg.skills.skillIds
  const stagedIds = stagedSkills.value.map(f => f.id)
  const rest = cur.filter(x => !stagedIds.includes(x))
  app.saveAgentConfig({ skill_ids: id ? [...rest, id] : rest })
}
</script>
