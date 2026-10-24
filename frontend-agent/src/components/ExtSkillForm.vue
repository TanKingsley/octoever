<template>
  <!-- 本 SPA **零 modal 依赖**：`v-if` 挂载 + `position:fixed` 遮罩 + 既有 `.ext-*` 类。
       不引组件库、不新造设计语言（照 `ExtView.vue` 的既有形状）。 -->
  <div class="ext-sk-mask">
    <div class="ext-sk-modal">
      <div class="ext-sk-head">
        <span v-html="Icons.tool"></span>
        <span>{{ isNew ? '新建能力包' : '编辑能力包' }}</span>
        <code class="ext-sk-sid">{{ serverId }}<span v-if="form.id">/{{ form.id }}</span></code>
        <button class="ext-btn" style="margin-left:auto" @click="cancel" title="关闭（不保存）">
          <span v-html="Icons.close"></span>
        </button>
      </div>

      <div class="ext-sk-body">
        <!-- ① 基础 -->
        <div class="ext-sk-group">
          <div class="ext-sk-gtitle">基础</div>
          <div class="ext-grid">
            <div class="ext-field">
              <!-- 🆕 2026-10-01 第四十八批：**那段括注整段从 `label` 搬到输入框下面**。
                   第四十七批把它挂到 `v-if="isNew"` 上（编辑档的标签只剩名字），方向对，
                   但**没量过** —— 真机量出来（880px 弹窗、`.ext-grid` 三列、列宽 276.7px）：
                   新建档那一格的 `label` 折成 **两行（42px）**，于是它的输入框比旁边两格
                   **低 21px 整整一行**（① top=138 / ②③ top=117）。
                   ⚠️ 这**不是第四十七批造成的**：那段文字改之前两档都常显 ⇒ ① 一直是折的。
                   ⇒ 本批的判据是「**label 里放不下就别放 label**」：`label` 两档都只剩名字
                     （逐字「能力包 ID」），规矩改由输入框**下面**那句 `.ext-dim` 说。
                   🔴 **"在输入框后面" 是承重的、不是排版偏好**：`.ext-field` 是纵向 flex，
                     把那句挪到 `<input>` **之前**（或塞回 label）⇒ 输入框当场又被推下去，
                     而**屏上看着只是"说明在上面"**（判据 ⑥(h) 有一条专守这件事）。
                   🔴 **门的极性同样承重**：`v-if="isNew"` 写成 `!isNew` 就是**反的** ——
                     唯一会打字的档反而看不到格式规则（打个空格吃 400 而屏上没提过），
                     编辑档却对着一个灰框读「1-64 位」。
                   🔴 **格式那半⛔ 删不得**：后端 `_SKILL_ID_RE`（`config_store.py:169`）
                     就按它校验。 -->
              <label>能力包 ID</label>
              <!-- 🔴 **新建后不可改**：id 出现在工具名 `mcp__<服务id>__<能力包id>` 里，
                   而工具名是缓存键 / 审计文本 / 成本 label / 超时判据的共用键
                   ⇒ 改 id = 换了一个工具，不是"重命名"。 -->
              <input v-model="form.id" class="mono" :disabled="!isNew"
                     :placeholder="isNew ? '如 law_search' : ''">
              <!-- 🆕 第四十八批：**新建档的格式规矩**（从上面 label 里搬下来的整段，一字未改）
                   —— 与下面编辑档那句**同一个形状**（`.ext-dim` + 门 + 在输入框之后），
                   两档终于对称：短标签 + 一句说明。 -->
              <div v-if="isNew" class="ext-dim" style="margin-top:4px">
                字母/数字/下划线/点/连字符，1-64 位；保存后不可改
              </div>
              <!-- 🆕 2026-10-01 第四十六批：**编辑档下把"为什么这一格是灰的"写在屏上**
                   （第四十五批留档的第 3 条，也是那一批自己点名的"解释预算分配反了"：
                   为一个复选框写了 145 字，却没说一句「ID 保存后不可改」—— 理由原先
                   只活在代码注释里，管理员看到的是一个**点不动又不解释**的输入框）。
                   🔴 **`v-if="!isNew"` 是承重的**：这一句只在"框是灰的"那一档才有意义 ——
                   新建档它既不准（那会儿还能改）、又是纯噪声，而新建正是最常见的路径。
                   它与下面那段 `v-if="isNew"`（默认启用）**互斥**，屏上永不同时出现。 -->
              <div v-if="!isNew" class="ext-dim" style="margin-top:4px">
                🔴 保存后不可改 —— 它被拼进工具名 <code>mcp__服务__包</code>，
                而那个名字是缓存键 / 审计文本 / 成本归属共用的同一把钥匙，
                改它等于换了一个工具，不是"重命名"。
              </div>
            </div>
            <!-- 🆕 批 15（设计稿 D6）：单个 `<select>` → **复选框列表**（一个包封装 N 个工具）。
                 🔴🔴 **勾选态本身就是「已在包里」**——⛔ 别再加一句文字把同一件事说第二遍。
                 🔴 **候选里缺了包里的那一项 ⇒ 复选框根本渲不出来 ⇒ 保存时静默丢掉它**，
                 而多选之后"数组里少一项"在屏上**没有任何症状**（1:1 时代那个单选至少会
                 显示成空白）⇒ `toolOptions` 必须把 `form.tools` 里每个名字都并进候选，
                 见那边那条注释（原注释说的"一保存就把 tool 改没了"就是这个失效形态）。 -->
            <div class="ext-field">
              <label>封装的远端工具</label>
              <div class="ext-inline">
                <label v-for="n in toolOptions" :key="n" class="ext-sk-check">
                  <input type="checkbox" :value="n" v-model="form.tools"><span>{{ n }}</span>
                  <em v-if="!remoteSet.has(n)" class="ext-dim">（本次检测的清单里没有 ⇒ 孤儿）</em>
                </label>
              </div>
              <!-- 🔴 批 15 收尾：那句「可多选」原先写在 `label` 里 ⇒ 这一格的 label 在
                   276.7px 的列宽里**折成两行**，控件比旁边两格低**整整一行**
                   （量尺实测 label 高 [21,42,21] / 控件 top [43,65.5,43]；新建档与
                   编辑档**同时**中招，而 build / 结构断言 / SSR 三家全绿）。
                   第四十七/四十八批在 ①「能力包 ID」那格已经定过形状：
                   **短标签 + 说明放控件侧**（`docs/archive/ext-view-ui-refactor-prd.md:1917`
                   把这条性质写成了"① 的标签与下面第二格的行高是否还齐"）。
                   ⚠️ ⛔ 不许把这句搬回 `label` —— `checks/skillsform_layout_probe.js`
                   量的就是"三格齐不齐"，它现在照真实结构摆了复选行。 -->
              <div class="ext-dim" style="margin-top:4px">
                可多选 —— 这个包封装勾选的<strong>全部</strong>工具（手填的也算一个）。
              </div>
              <!-- 🔴 必须有手填这条路：候选来自"检测过的工具清单"，
                   而一个**还没点过检测**的服务候选是空的 —— 没有这一条，
                   管理员在这个屏上对着空白清单**无法新建任何包**。 -->
              <input v-model="form.toolFree" class="mono" style="margin-top:4px"
                     placeholder="再手填一个远端工具名（照检测结果里的名字填；没有就留空）">
            </div>
            <!-- 🔴 「当前聚焦的那个工具」：入参候选与**试跑**都只能针对**一个**远端工具
                 （试跑一次真拨号一个，后端 `run_skill_once` 明确拒收多工具草稿）。
                 ⛔ 别图省事拿 `form.tools[0]` 当默认 —— 管理员勾了 3 个、想看第 2 个的入参时，
                 屏上会拿第 1 个的清单**骗他**（而两边都不报错，与本仓那条
                 「被测值由谁生产」是同一族）。只有一个工具时这一格**不显示**：焦点是显然的，
                 多一个只有一个选项的下拉纯是密度。 -->
            <div v-if="allTools.length > 1" class="ext-field">
              <label>下面「入参规矩」与「试跑」针对哪一个工具</label>
              <select v-model="focused">
                <option v-for="n in allTools" :key="n" :value="n">{{ n }}</option>
              </select>
            </div>
            <div class="ext-field">
              <label>界面上的名称（留空 = 用 ID 显示）</label>
              <input v-model="form.name" placeholder="如 法规检索">
            </div>
            <!-- 🔄 🆕 第四十五批：**「图标」输入框撤下**（用户：「这些内容都是必要的吗」
                 → 我实测后确认它是**假字段**：`skill.icon` 在整个 `frontend-agent/src` 里
                 只有写（`buildSkill()`）与回填（`_init()`），**零消费** —— 管理员填进去的值
                 全平台没有任何地方会显示。填了看不到效果，就是纯粹的密度。）
                 🔴 撤掉的是**这个框**，⛔ 不是 `icon` 这个字段：`_init()` 照旧回填、
                 `buildSkill()` 照旧原样带回 ⇒ 库里已有的 icon **不会被清掉**
                 （逐字段重建的表单，漏一个键就是"保存一次静默改一次"，见那条注释）。 -->
          </div>
          <div v-if="isNew" class="ext-dim" style="margin-top:5px">
            新建的能力包默认是<strong>启用</strong>的 —— 保存后若不想让它被模型调用，
            到下面的清单里关掉它那一行的开关（停用的包<strong>不会</strong>被装配）。
          </div>
        </div>

        <!-- ② 说明（D3） -->
        <div class="ext-sk-group">
          <!-- 🆕 第四十五批 / 🔄 第五十一批：那段 76 字的写法指导收进 `?`，屏上只留一行
               「这是什么字段」。判据与 ExtView 那条逐字相同：**屏上留结论、说明块放依据**
               —— 不点那颗 `?` 的人也要能决定"这一格我填不填"。
               🔄 第五十一批起它是**就地一块**（⛔ 不再是浮层），见下面那块的总注释。 -->
          <div class="ext-sk-gtitle">给模型的说明 <button type="button" class="tools-hint-btn"
            title="这段说明该怎么写" @click="toggleHelp('desc')">?</button></div>
          <!-- ══ 🆕 2026-10-01 第五十一批：六块**就地说明**的落点与理由 ═══════════════
               用户原话：「目前里面问号的详细注释部分为啥又开了一个弹窗，能不能在原位置加
               一块文字信息更好呢，看看有没有这种合理的方案」。已请他复核并拍板：**就地
               展开、默认收起**（第三批那句"已请他复核"写在 `docs/archive/agent-workbench-design.md`）。

               🔴 第四十五批那三条"为什么不做浮层"的理由**对着"锚在旁边的气泡"成立，
               对着"就地块"一条都不适用** —— 记在这里，免得下一批有人读成"翻旧案"：
                 ① 红线说的是「浮层要挂在根节点上、⛔ 别为它再写一套遮罩」—— 就地块
                    **没有遮罩、没有定位**，压根不是浮层；
                 ② 「`.ext-sk-body` 是滚动容器 ⇒ 会被裁掉」—— 那是**绝对定位**才有的病，
                    普通流里的块**不会被裁**（容器自己滚）；
                 ③ 真做气泡要 Teleport + `getBoundingClientRect` + 三套监听 + 视口夹取
                    —— 这里一样都不需要。

               🔴 **落点规则**：紧贴在挂了 `?` 的那一行旁边（默认在其**下方**）。
                 · ② desc       → 组标题之后、`<textarea>` 之前
                 · ③ rules      → **`<details>` 之前**（唯一一个"上方"，理由见那边注释）
                 · ④ approval / replay → 各自的 `.ext-field` **之后**（⚠️ 必须是
                   `.ext-field` 的兄弟，⛔ 不能进 `.ext-inline` —— 那是
                   `display:flex;flex-wrap:wrap`，进去就变成同一行的 flex item）
                 · ⑤ post / ⑥ run → 组标题之后、屏上那句 🔴 结论**之前**
               🔴 **正文纪律**：原来是"从屏上逐字搬进浮层"（怕两边各改写一次会漂）。
               就地展开之后两处**同屏可见**，逐字重复会变成肉眼可见的重复 ⇒ 升级成
               **每个意思只有一处**：结论留屏上（⛔ 一个字不动），这块只放屏上没有的依据。
               ⇒ ⑤⑥ 两块**砍掉**了与屏上重复的那半（`post` 砍「尽力而为…不是脱敏保证」，
               `run` 砍「真的出网 / 不占每日额度」）。②③④ 那四块屏上没有对应结论 ⇒ 整段照搬。
               ⛔ 检查 ⑥(f) 钉着的那六句**逐字字面量**一个字都不许改（它们挑的本来就是依据那半）。
               ⚠️ 六块**共用**一个 `ref="noteEl"`（`helpKey` 单值 ⇒ 至多一块挂载），
               配脚本里那个 `watch` —— 展开的那块要**自己滚进视野**，否则 ⑥ 那颗
               （在弹窗底部）点了屏幕上纹丝不动。 ═══════════════════════════════════ -->
          <div v-if="helpKey === 'desc'" ref="noteEl" class="ext-sk-note">
            🔴 <strong>模型会直接读到这段</strong>（它是这个工具唯一的发现面 —— 模型完全据此
            决定用不用、用哪个）。写「什么时候该用我」，别写实现细节。
            留空则回落到远端自己的描述。
          </div>
          <div class="ext-field">
            <label>这个工具是干什么的（留空 = 用远端自己的描述）</label>
            <textarea v-model="form.description" rows="3"
                      placeholder="例：查法规原文（含地方性法规）。当用户问某条法规的具体条文时用这个，不要用 SQL 查业务库。"></textarea>
          </div>
        </div>

        <!-- ③ 入参规矩（§4.2）——分组，别平铺 -->
        <div class="ext-sk-group">
          <!-- 🆕 第四十五批：标题里那个括号「（只能收紧，不能放宽）」收了起来
               （它就是这段说明的**结论**，常显在组标题上等于每屏都说一遍）；
               组头那段 78 字的并集语义搬进 `?`（🔄 第五十一批起是就地一块，不是浮层）。
               ⚠️ **「留空 = 不限制域名」这条反直觉的边界没有跟着搬** —— 它已经在下面
               第一个输入框的 `placeholder` 里逐字写着（`允许的域名（逗号分隔，留空=不限制）`）
               ⇒ 不点那颗 `?` 的人照样看得到。⛔ 别把 placeholder 也一起删掉。 -->
          <!-- 🆕 2026-10-01 第四十六批：**整组折进 `<details class="ext-fold">`**
               （用户：「嗯嗯，把该做的做完吧」—— 第四十五批留档的第 1 条）。
               它是本弹窗常显文字最多的一组（复算 206 字，占当时常显 750 的 27%），
               而它**平时根本用不到**：只读工具一条参数规矩都不需要。
               🔴 **`<summary>` 必须自己交代里面现在是什么状态**（`ruleState`）——
               ⛔ 不能只写一个组名："没配规矩"的包与"配了 5 条参数"的包在收起态会
               **长得一模一样**，而这两件事的后果差得很远（没配 = 这个工具的参数不设限）。
               这就是本仓那条既定纪律：**收的是依据、不是结论**
               （ExtView 第 1 批同款：顶部那一行必须仍能独立决定"这个开关按不按"）。
               🔴 **默认收起 = 不写 `open`**（口径见 `agent.css` 的 `.ext-fold` 家族注释：
               折叠态 ⛔ 不进 `ref`，一旦进了就会长出"保存 / 刷新后记不记得"这类新问题）。
               🔴🔴 **那枚 `?` 必须 `@click.prevent.stop`**：它住在 `<summary>` 里，
               而 `<summary>` 的默认动作**不看 target** —— 少了 `.prevent`，用户想读说明，
               结果把这一组**折回去**了（与 ④ 那条 `<label>` 的按钮同型、同一条理由）。
               ⚠️ `class="ext-fold"` 必须挂在 `<details>` **自己**身上：CSS 那三条都是
               子选择器（`.ext-fold>summary`），中间套一层 wrapper 就**静默不匹配**，
               而 build 与大部分断言照旧全绿（`.proc` / `.cfg-grp` 踩过的同款）。 -->
          <!-- 🔴🔴 ③ 的落点是**六个里唯一一个"在那一行上方"的** —— 两条互相独立的坏结果
               都足以否掉"放进 `<details>` 里"：
                 · `<summary>` 的内容模型是 phrasing content ⇒ 块级说明**塞不进**；
                 · 放进 `.ext-fold-in` ⇒ **组收起时点 `?` 什么都不会出现**（说明被
                   `<details>` 一起藏了）—— 那正是本仓最忌讳的**静默无反应**。
               ⚠️ ⛔ 也别改成"点 `?` 时顺手把这一组展开"（`:open="helpKey === 'rules'"`）：
               那要把折叠态放进 `ref`（上面第四十六批 + `agent.css` 那条的**双重红线**），
               而且装置 ⑥(g) 明**禁止**任何 `open` / `:open` 绑定。
               ⇒ 只能在 `<details>` **外面**；而在外面又分前后：**组展开**时"之后"会让这块
               落在整张规矩表**下面**、离刚点的那颗 `?` 很远（用户点了以为没反应），
               "之前"则**两种折叠状态下都紧挨着那一行** ⇒ 取"之前"。 -->
          <div v-if="helpKey === 'rules'" ref="noteEl" class="ext-sk-note">
            每行一个参数。<strong>允许域名留空 = 不限制域名</strong>（不是"什么都不许"）；
            内网 / 环回地址由<strong>工具行的「URL 类入参」</strong>那道的白名单单独把守，
            与本表取并集（两边都只能收紧）。
          </div>
          <details class="ext-fold" style="margin-top:0;border-top:none">
            <summary>
              <span>入参规矩</span>
              <span class="ext-dim">{{ ruleState }}</span>
              <button type="button" class="tools-hint-btn"
                title="这几条规矩是怎么起作用的" @click.prevent.stop="toggleHelp('rules')">?</button>
            </summary>
            <div class="ext-fold-in">
              <!-- 🔴 `:key="r._uid"`，**不是下标** —— 删掉中间一行时下标 key 会让 Vue 把
                   下面那一行的 DOM（连同输入框的 caret/焦点）复用给它，用户看到"我删了这行，
                   光标却跳到了下一行"。`_uid` 只在本组件内生成，`submit()` 不读它（逐字段重建
                   spec）⇒ 绝不会进请求体。 -->
              <div v-for="(r, ri) in form.rules" :key="r._uid" class="ext-sk-rule">
                <input v-model="r.arg" class="mono" :list="knownParams ? DL_ID : null"
                       placeholder="参数名，如 url / channel_id" style="width:150px">
                <input v-model="r.hosts" placeholder="允许的域名（逗号分隔，留空=不限制）" style="flex:1;min-width:130px">
                <input v-model="r.max_len" placeholder="最长" style="width:62px" :title="'这个参数的最长字符数（留空 = 不限制）'">
                <input v-model="r.one_of" placeholder="只能取这些值（逗号分隔）" style="flex:1;min-width:130px">
                <!-- 🔴 2026-10-01（第五十三批已拍板）：这一颗**故意保持单击**，⛔ 别"顺手统一"
                     给它加两击武装。用户那条「所有的删除按钮都需要武装」指的是**写库的那些**
                     （本屏那三颗：卡上「移除」/ 批量「删除选中」/ 凭据行尾）；而这一颗删的是
                     **这个弹窗里还没保存的草稿行** —— 不写库、按「取消」整份丢掉、
                     不可逆性为零。武装挡的是"不可逆的写"，这里没有可逆性问题：
                     清理五行规矩要点十下，是纯摩擦。（同族：本组件里 `form.rules` 只在
                     `submit()` 那一刻才进请求体 —— 见文件头那段。） -->
                <button class="ext-btn" @click="form.rules.splice(ri, 1)" title="删掉这一行">
                  <span v-html="Icons.trash"></span>
                </button>
                <div v-if="ruleHint(r)" class="ext-sk-rulehint">{{ ruleHint(r) }}</div>
              </div>
              <button class="ext-btn" @click="form.rules.push(_blankRule())">
                <span v-html="Icons.plus"></span> 加一个参数
              </button>
              <!-- 参数名候选来自**本次检测**的 schema。一行 datalist 供全表共用。 -->
              <datalist v-if="knownParams" :id="DL_ID">
                <option v-for="p in knownParams" :key="p.name" :value="p.name"
                        :label="p.required ? '必填' : ''"></option>
              </datalist>

              <div class="ext-grid" style="margin-top:8px">
                <div class="ext-field ext-span2">
                  <label>只允许调用这些参数（逗号分隔，留空 = 不限制；写了的参数<strong>必须</strong>全部都在入参里）</label>
                  <input v-model="form.allow_args" class="mono" placeholder="如 query, channel_id">
                </div>
                <div class="ext-field">
                  <label>禁止出现的参数（逗号分隔，出现即拒绝）</label>
                  <input v-model="form.deny_args" class="mono" placeholder="如 debug, raw">
                </div>
              </div>

              <!-- 有本次检测的清单 ⇒ 说清候选从哪来；没有 ⇒ 明说"不知道"，
                   别让管理员以为"没提示 = 参数名都对"。 -->
              <div class="ext-sk-paramhint">
                <template v-if="knownParams">
                  参数名候选来自<strong>本次检测</strong>拿到的入参清单（<code>{{ focused }}</code>
                  共 {{ knownParams.length }} 个：{{ knownParams.map(p => p.name + (p.required ? '*' : '')).join(', ') }}，
                  <code>*</code> = 必填）。
                </template>
                <template v-else>
                  这个工具<strong>本次没有检测过</strong>（或它已经不在对方的清单里）⇒
                  参数名只能手填，平台无法替你核对是否写对。
                </template>
              </div>
              <div v-if="unknownListArgs.length" class="ext-sk-rulehint" style="flex-basis:100%">
                本次检测的入参清单里没有
                <code v-for="a in unknownListArgs" :key="a">{{ a }}</code>
                —— 这两栏是<strong>整调用</strong>的谓词，名字对不上就永远不会命中。
              </div>
            </div>
          </details>
        </div>

        <!-- ④ 逐次点头与重放（阶段 2）——两个旗标，方向**相反**，别合并成一句 -->
        <div class="ext-sk-group">
          <div class="ext-sk-gtitle">人工确认与重放</div>

          <!-- 🆕 第四十五批：两段（131 + 145 字）收进各自的 `?` —— 这一组原来
               是整屏最密的地方：两个复选框配了 276 字解释。
               屏上留下的就是**开关名本身**（它就是结论："每次调用都要人先点头"）——
               判据同 ExtView：不点那颗 `?` 的人也要能决定这个开关按不按。
               🔄 第五十一批起是两块**就地说明**（不是浮层），各自长在自己那一行下面。
               🔴🔴 `?` **必须挂在包裹开关的那层 `<label>` 外面**：`<button>` 落在
               `<label>` 内部时，点它会**先把 `label` 的默认行为触发掉**
               —— 用户想读说明，结果把开关切了（而且屏上看着一切正常）。
               ⇒ 结构是「`.ext-inline` 容器 > `label`(开关+名字) + `button`(说明)」，
               ⛔ 别为了少一层 div 把按钮塞回 `<label>` 里。 -->
          <div class="ext-field">
            <div class="ext-inline">
              <label>
                <span class="ext-inline">
                  <label class="ext-toggle">
                    <input type="checkbox" v-model="form.needs_approval"><span></span>
                  </label>
                  <strong>每次调用都要人先点头（人工确认）</strong>
                </span>
              </label>
              <button type="button" class="tools-hint-btn"
                title="这个开关到底拦住了什么" @click="toggleHelp('approval')">?</button>
            </div>
          </div>
          <!-- 🔴 必须是 `.ext-field` 的**兄弟**，⛔ 不能塞进上面那个 `.ext-inline` ——
               那个容器是 `display:flex;flex-wrap:wrap`，进去就变成同一行的一个 flex item，
               与那颗 `?` 挤在一排（`.ext-inline` 是"开关 + 按钮"那一行专用的）。 -->
          <div v-if="helpKey === 'approval'" ref="noteEl" class="ext-sk-note">
            打开后，模型每一次调用这个工具都会<strong>先停下来问你</strong>（在对话里出待决卡片），
            你批准那次调用才真的发出去；拒绝只是跳过这一次，任务会换条路继续。<br>
            🔴 这是<strong>逐步闸门</strong>，与「这个工具装不装」是两件事 ——
            它拦的是<strong>每一次</strong>调用，而不是整个工具。只读、无副作用的工具打开它多半是自找麻烦。
          </div>

          <div class="ext-field" style="margin-top:8px">
            <div class="ext-inline">
              <label>
                <span class="ext-inline">
                  <label class="ext-toggle">
                    <input type="checkbox" v-model="form.replayable"><span></span>
                  </label>
                  <strong>失败可自动重试、被打断可重放（可重放）</strong>
                </span>
              </label>
              <button type="button" class="tools-hint-btn"
                title="什么样的工具才该打开它" @click="toggleHelp('replay')">?</button>
            </div>
          </div>
          <div v-if="helpKey === 'replay'" ref="noteEl" class="ext-sk-note">
            这个开关管的是<strong>「这个工具可不可以被真的调用第二次」</strong>，有两处会用到它：<br>
            ① <strong>失败自动重试</strong>：它<strong>超时</strong>、或撞上暂时性故障（连接断了、对方 5xx）时，
               平台会在自己的重试预算内<strong>再试一次</strong>，既不用你点、也不用模型再发起一次；
            ② <strong>被打断后的重放</strong>：暂停/终止时它正在调用中，恢复时<strong>再调一次</strong>。<br>
            关着（默认）⇒ 超时/故障如实回报给模型，让它自己决定要不要换个问法；
            恢复时如实告诉模型「那次调用被中断了、结果未知，别当它没发生」，
            <strong>不会再发一次</strong>。
            ⚠️ 凭据错、参数错这类<strong>确定不会自己变好</strong>的失败，开着也<strong>不会重试</strong>。<br>
            🔴 判断标准是<strong>重复执行一次会不会有额外后果</strong>：查询类可以打开，
            写、提交、发消息、扣配额的一律别打开 —— 重放一次就是<strong>真的又做了一次</strong>。
          </div>
        </div>

        <!-- ⑤ 结果收尾（D7 / D8） -->
        <div class="ext-sk-group">
          <!-- 🆕 第四十五批：免责声明**留主句、砍括号**（括号里那句"模式表是有限的"搬进 `?`），
               `strip_html` 那句 25 字的顺序说明也搬进去。
               🔴 主句**必须留在屏上**：它说的是"这不是保证"—— 那是管理员据此改变行为的结论，
               ⛔ 不是可以收起来的依据（同 ExtView 那条"屏上留结论、说明块放依据"）。
               🔄 第五十一批：那段依据现在是**就地一块**，与上面这句结论**同屏可见**
               ⇒ 依据那半砍掉了与这句重复的措辞（见下面那块自己的注释）。 -->
          <div class="ext-sk-gtitle">结果收尾 <button type="button" class="tools-hint-btn"
            title="这些过滤到底做了什么、不做什么" @click="toggleHelp('post')">?</button></div>
          <!-- 🔴 这一块**只放屏上没有的那半**：屏上那句「⚠️ 尽力而为，不是脱敏保证」是
               **结论**（管理员据此决定勾不勾），一个字都不动；而「尽力而为 / 不是脱敏保证」
               这两个词就⛔ 不再在这里重复 —— 同屏可见的逐字重复会被读成"写重了"。
               这里留的是**依据**：概率口径 + `strip_html` 的先后顺序。 -->
          <div v-if="helpKey === 'post'" ref="noteEl" class="ext-sk-note">
            降低敏感信息进入模型上下文的<strong>概率</strong>（模式表是有限的，别的东西一概不管）。
            <div style="margin-top:6px">
              「去掉 HTML 标签」的顺序是<strong>先去标签、再脱敏</strong>
              （号码被标签切碎时先脱敏匹配不到）。
            </div>
          </div>
          <div class="ext-dim" style="margin-bottom:6px">
            ⚠️ 尽力而为，<strong>不是脱敏保证</strong>。
          </div>
          <div class="ext-inline" style="margin-bottom:6px">
            <label v-for="m in MASK_MODES" :key="m" class="ext-sk-check">
              <input type="checkbox" v-model="form.post[m]"><span>{{ MASK_LABEL[m] }}</span>
            </label>
          </div>
          <div class="ext-grid">
            <div class="ext-field">
              <label>去掉 HTML 标签</label>
              <div class="ext-inline">
                <label class="ext-toggle"><input type="checkbox" v-model="form.post.strip_html"><span></span></label>
              </div>
            </div>
            <div class="ext-field">
              <label>结果最长字符数（留空 = 用平台上限；这个值只能<strong>收紧</strong>，填大了会被压回上限）</label>
              <input v-model="form.post.max_chars" placeholder="如 4000">
            </div>
          </div>
        </div>

        <!-- ⑥ 试跑（工作台步 5）—— "配置时先试再存"，与 `POST /crawl/preview` 同一个思路。
             🔴 它跑的是**表单里这份还没保存的草稿**（这正是它存在的理由：保存前就能验证），
             并复用生产路径的四段闸门（SSRF / 入参规矩 / 出口脱敏 / 并发名额），
             但**不碰**每日配额 / 熔断 / 指标（见后端 `loader.run_skill_once` 的 docstring 那张表）。 -->
        <div class="ext-sk-group">
          <!-- 🆕 第四十五批：标题括号「（真的调一次）」与那段 118 字说明搬进 `?`，
               屏上换成**一行结论**（"点下去会发生什么、会不会影响生产"）。
               🔴 这一行的**取舍理由与 ExtView 那条逐字相同**：不点那颗 `?` 的人也要能决定
               "这颗按钮我按不按" —— 而"会真的出网"正是那个决定所依赖的事实，
               ⛔ 不能整段收起来。说明块里放的是**依据**（走哪几道闸门、为什么不动生产指标）。
               🔄 第五十一批：它是**就地一块**、与上面那句结论**同屏可见** ⇒
               依据那半砍掉了与这句重复的措辞（见下面那块自己的注释）。 -->
          <div class="ext-sk-gtitle">试跑 <button type="button" class="tools-hint-btn"
            title="试跑到底动了什么、没动什么" @click="toggleHelp('run')">?</button></div>

          <!-- 🔴 同 ⑤：这一块**只放屏上没有的那半**。屏上那句「🔴 点下去会真的出网…
               不影响生产可用性」是**结论**（"这颗按钮我按不按"就靠它），一个字都不动；
               而「真的出网」「不占每日额度 / 不动熔断 / 不记调用量」就⛔ 不再在这里重复。
               这里留的是**依据**：它走的是哪几道闸门（所以在"生产能不能过"这件事上算数）。 -->
          <div v-if="helpKey === 'run'" ref="noteEl" class="ext-sk-note">
            它证明得了「生产能不能过」—— <strong>走的是同一条 SSRF 闸门</strong>、同一套入参规矩、
            同一个出口脱敏。
          </div>

          <div class="ext-dim" style="margin-bottom:6px">
            🔴 点下去会<strong>真的出网</strong>调一次，用的是上面这份<strong>还没保存</strong>的配置；
            但它<strong>不影响</strong>生产可用性（每日额度 / 熔断 / 调用量都不动）。
            <!-- 🆕 批 15：一个包装 N 个工具，试跑只调**一个** ⇒ 必须明说调的是哪个。
                 ⛔ 不能只靠上面那个焦点下拉 —— 它在这一屏的**很远处**（工具那一栏），
                 而这里才是"我这就按下去"的地方。 -->
            <template v-if="allTools.length > 1">
              这次调的是<strong><code>{{ focused }}</code></strong>
              （这个包封装了 {{ allTools.length }} 个工具，改上面那一栏可以换一个再跑）。
            </template>
          </div>

          <div class="ext-inline">
            <button type="button" class="ext-btn" @click="fetchHints" :disabled="running || !form.id.trim()">
              <span v-html="Icons.refresh"></span>
              {{ runHints === null ? '取入参清单' : '重新取' }}
            </button>
            <button type="button" class="ext-btn primary" @click="runOnce" :disabled="running || !canRun">
              <span v-html="Icons.tool"></span> {{ running ? '调用中…' : '试跑一次' }}
            </button>
            <span class="ext-dim">
              {{ runHints === null
                 ? '先取一次清单，就知道这个工具要哪些参数（不必先去「外部工具」屏点检测）。'
                 : '清单来自对方此刻的声明 —— 与下面「入参规矩」的候选用的是同一份。' }}
            </span>
          </div>

          <!-- 入参：按对方声明的清单逐项填。没有清单（对方没声明参数 / 名字不对）⇒ 手写 JSON，
               ⛔ 绝不显示成"这个工具没有参数"。 -->
          <div v-if="runHints && runHints.length" class="ext-grid" style="margin-top:8px">
            <div v-for="h in runHints" :key="h.name" class="ext-field">
              <label class="mono">{{ h.name }}<span v-if="h.required" style="color:var(--c-danger)"> *必填</span></label>
              <input v-model="runArgs[h.name]" :placeholder="h.required ? '（必填）' : '（可留空 = 不发这个参数）'">
            </div>
          </div>
          <div v-else-if="runHints" class="ext-field" style="margin-top:8px">
            <label>对方<strong>没有声明任何入参</strong>（或工具名对不上）⇒ 需要入参就手写一个 JSON 对象</label>
            <textarea v-model="runRaw" rows="2" placeholder='例：{"query": "试用期规定"}'></textarea>
          </div>

          <div v-if="runErr" class="ext-msg err">{{ runErr }}</div>

          <div v-if="runOut" class="cap-run-out">
            <div class="ext-msg" :class="runOut.ok === false ? 'err' : (runOut.ok ? 'ok' : '')">
              <template v-if="runOut.ok === null">
                ℹ️ 只取了入参清单，<strong>还没有真的调用</strong> —— 填好参数后点「试跑一次」。
              </template>
              <template v-else-if="runOut.ok">● 对方正常应答（{{ runOut.elapsed_ms }} ms）</template>
              <template v-else>❌ {{ runOut.error || '调用失败' }}</template>
            </div>
            <template v-if="runOut.result">
              <div class="ext-dim" style="margin-top:4px">
                远端返回（{{ runOut.post_applied ? '已按本包的「结果收尾」处理' : '本包没有配「结果收尾」' }}）：
              </div>
              <pre class="cap-run-body">{{ runOut.result }}</pre>
            </template>
            <div v-for="(n, i) in runOut.notes" :key="i" class="ext-dim" style="margin-top:3px">{{ n }}</div>
          </div>
        </div>

        <div v-if="err" class="ext-msg err">{{ err }}</div>
      </div>

      <div class="ext-sk-foot">
        <!-- 🔴 灰按钮**必须自己说差哪一格**（判据与 `canSubmit` 同源：`_missing`）——
             一个点不动的按钮 + 屏上不提任何要求 = 用户只能问"是什么没有填写"。 -->
        <div v-if="submitHint" class="ext-msg err" style="flex-basis:100%;margin:0 0 4px">{{ submitHint }}</div>
        <span class="ext-dim">🔴 数据出境口径（`data_egress`）在<strong>工具行</strong>上，不在这里 —— 它是<strong>一句声明</strong>（默认「含业务数据」），一个远端工具声明一次，不影响装不装。</span>
        <button class="ext-btn" @click="cancel">取消</button>
        <button class="ext-btn primary" @click="submit" :disabled="canSubmit === false">
          <span v-html="Icons.check"></span> 确定
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { Icons } from '../components/icons.js'
import { useAppStore } from '../stores/app.js'

/* 试跑要发请求 ⇒ 走 store 的 `api()`（401 跳登录 + 把后端的 `detail` 提成 message）。
   ⛔ 不在这里直接 `fetch` —— 那等于把这两件事各抄一份（本仓最贵的一类重复）。 */
const app = useAppStore()

/* 🔴 只认这四个**模式名**（`postproc.MASK_MODES` 的镜像）—— 本层没有"写正则"
   这种能力，那是代码执行面（RCE），永不开放（D4）。 */
const MASK_MODES = ['id_card', 'phone', 'email', 'bank_card']
const MASK_LABEL = { id_card: '身份证', phone: '手机号', email: '邮箱', bank_card: '银行卡号' }

const props = defineProps({
  serverId: { type: String, default: '' },
  //: 编辑中的能力包（`null` = 新建）。**父组件传的是它自己的草稿对象**，
  //: 本组件只读它、把用户改的结果在 `submit` 里发回去。
  skill: { type: Object, default: null },
  //: 这个服务已发现的远端工具名（复选框候选；也允许填候选里没有的名字 —— 那只会在
  //: 保存后变成**孤儿**，由列表上的 ⚠️ 标出来）。🆕 批 15：一个包可以勾多个。
  remoteTools: { type: Array, default: () => [] },
  //: `{工具名: [{name, required}]}` —— **本次检测**拿到的入参清单，只用来做候选与提醒。
  //: 空对象 = 这个会话没检测过 ⇒ 全部回落成自由填写（**不是**"这个工具没有参数"）。
  //: ⚠️ 搬进「可用能力」屏之后这里通常是空的（那屏没有探针结果）；入参候选改由下面的
  //: **试跑**取回（`/skills/test` 的 `args_hints`，与这里同源同形状）。两条都给 `knownParams`
  //: 供件，本条留着是为了"从外部工具屏带着探针结果进来"这条路仍然成立。
  paramHints: { type: Object, default: () => ({}) },
  //: 这个服务的地址。🔴 试跑的载荷要**与 `/probe` 完全同形**（服务草稿 + 包草稿），
  //: 而草稿里必须带 `url`（后端 400）；凭据那一半后端会回落库里解密后的那份。
  //: 空串 = 拿不到地址 ⇒ 试跑按钮整个禁用（⛔ 不静默用一个假地址去试）。
  serverUrl: { type: String, default: '' },
})
const emit = defineEmits(['save', 'cancel'])

/* 🔴 批 15（D6）：原来那个 `<select>` 里"手填"那一项用的哨兵串（`FREE`）**整条撤下**。
   多选之后"手填"不再是一种**选项**，而是与勾选**并列**的另一条来源（`form.toolFree`），
   `buildSkill()` 把两者并成一个去重数组。⛔ 别把哨兵留着 —— 它一旦进了 `form.tools`
   就会变成一个**看起来像工具名的成员**，而它其实是"另一个输入框有内容"的意思。 */

/* 🔴🔴 **"新建"的判据是"这个包还没有 id"，⛔ 不是"父组件传没传对象"**。
   `ExtView.newSkill()` 在**新建**时传进来的正是一份**空草稿**（`{id: '', tools, …}`，
   父组件靠它预填工具名与那个 id）—— 拿 `!props.skill` 当判据的话，**从工具行点
   「新建能力包」进来会被当成"编辑"**：标题写「编辑能力包」、ID 框 `:disabled="!isNew"`
   **被禁用且是空的** ⇒ ID 填不进去、「确定」永远点不动。2026-09-30 用户报障的原文
   就是这一条：「选择数据出境口径后，新建能力包时还是没有默认填充对应能力包 id……
   这样导致我完全用不了」。
   ⚠️ 反过来也成立且更安全：**已存在的包**一定带一个非空 id（`_SKILL_ID_RE` 是准入
   条件，`_norm_skill` 缺 id 直接丢包）⇒ `!id` 是"没建出来"的**充分判据**，
   ⛔ 别改成"看父组件有没有传"或"看是不是从某个按钮进来的"。 */
const isNew = computed(() => !props.skill || !props.skill.id)
const err = ref('')

/* ── 🆕 第四十五批 / 🔄 第五十一批：六块**就地说明** ────────────────────────
   空串 = 都收着。六个键一一对应屏上那六颗 `?`（② desc / ③ rules / ④ approval ·
   replay / ⑤ post / ⑥ run），**正文在模板里**（那边要写 `<strong>` / `<br>`，
   走 `v-html` 才是真把一段 HTML 拼进 DOM，本仓不用那个形状）。
   🔄 第五十一批（用户：「为啥又开了一个弹窗，能不能在原位置加一块文字信息」）：
   说明**不再是一枚共用浮层**，而是六块**就地块**，各自长在挂了 `?` 的那一行旁边
   （落点表见模板里 `desc` 那一块的注释）。⇒ 浮层那套东西（`HELP_TITLE` 标题映射、
   遮罩、✕）整条撤下：就地展开之后**标题就是那一行自己的组名**，再留一份映射就是
   第二份会漂的事实源。 */
const helpKey = ref('')

/* 🔴🔴 **是 toggle，⛔ 不是 `helpKey.value = k`**：浮层删掉之后屏上既没有遮罩可点、
   也没有 ✕ —— 点第二下若没有任何反应，唯一的关法就只剩 Esc，而再按一次就是
   `cancel()`（**丢掉这份还没保存的配置**，本组件没有任何 dirty 保护）。 */
const toggleHelp = (k) => { helpKey.value = helpKey.value === k ? '' : k }

/* 🔴 展开的那一块**必须自己滚进视野**：`.ext-sk-body` 是滚动容器（`agent.css`），
   而 ⑥「试跑」那颗 `?` 在弹窗很下面 —— 不滚的话用户点了屏幕上**纹丝不动**，
   与"点了没反应"是同一个症状（本仓 2026-09-30 那次报障的同一类）。
   `block:'nearest'` 是关键：已经在视野里就**一动不动**（⛔ 不是 `'start'`，
   那会把整个弹窗跳一下）。六块**共用**一个 `ref` 名是安全的：`helpKey` 是单值
   ⇒ 任何时刻至多一块挂载，Vue 在替换时先卸旧再挂新。
   🔴🔴 这个 `watch` 必须写在 `helpKey` / `noteEl` **之后** —— 写在前面就是
   「注册那一刻求值」⇒ TDZ ⇒ **整屏白页**，而 build / 结构断言 / 变异**全绿**
   （`toolsview_render_smoke_check.js` 存在的唯一理由就是这一条）。 */
const noteEl = ref(null)
watch(helpKey, async (k) => {
  if (!k) return
  await nextTick()
  noteEl.value?.scrollIntoView({ block: 'nearest' })
})

function _csv(v) {
  return (v || '').split(',').map(x => x.trim()).filter(Boolean)
}

/* 规则行的稳定 key（见模板里那条注释）。**只在本组件内存在**，`submit()` 逐字段重建
   spec ⇒ 它不会被发到后端（后端对 `rules` 的未知键是 400，所以这一点必须是确定的）。 */
let _seq = 0
const _uid = () => 'r' + (++_seq)
const _blankRule = () => ({ _uid: _uid(), arg: '', hosts: '', max_len: '', one_of: '' })

function _init() {
  const s = props.skill || {}
  /* 🔴 包里的工具名单（批 15：N 个）。**两种形状都收**，见下面 `tools` 那一格的长注释。 */
  const _src = Array.isArray(s.tools) ? s.tools : (s.tool ? [s.tool] : [])
  const tools = []
  for (const t of _src) {
    const n = typeof t === 'string' ? t.trim() : ''
    if (n && !tools.includes(n)) tools.push(n)
  }
  const rules = Object.entries(s.rules || {}).map(([arg, spec]) => ({
    _uid: _uid(),
    arg,
    hosts: (spec.hosts || []).join(', '),
    max_len: spec.max_len == null ? '' : String(spec.max_len),
    one_of: (spec.one_of || []).join(', '),
  }))
  const post = { id_card: false, phone: false, email: false, bank_card: false,
                 strip_html: false, max_chars: '' }
  const p = s.post || {}
  MASK_MODES.forEach(m => { post[m] = p[m] === true })
  post.strip_html = p.strip_html === true
  post.max_chars = p.max_chars == null ? '' : String(p.max_chars)
  return {
    /* 🔴 **新建档把 ID 默认填成远端工具名**（框里可以再改）= 用户要的"默认填充对应
       能力包 id"。命名与 `ExtView.draftPacks`（批量建包）+ 后端 `_skills_from_tools`
       （老配置合成包）**逐字一致** —— `_TOOL_NAME_RE` 与 `_SKILL_ID_RE` 是同一条正则
       ⇒ 工具名一定是个合法 id；这也让"手工建的包"与"自动合成的包"名字同一套。
       ⛔ 由**本组件**填、⛔ 不是让父组件把 `id` 放进草稿里：草稿的 `id` 是 `isNew`
       的判据（见上面那条注释），一预填就会被判成"编辑档"，ID 框当场被禁用。
       编辑档（`s.id` 非空）**一律原样** —— 那是已存在的包，⛔ 不许改写。
       🔄 批 15：多选之后取的是**第一个**工具（顺序 = 界面上的勾选顺序，
       `ExtView` 传草稿时是「工具行那一颗」，所以仍然逐字等于那个工具名）。
       ⚠️ 工具还没选（服务块抬头那颗进来时）就是空串，由下面那条 `watch` 在选中时补。 */
    id: s.id || (isNew.value ? (tools[0] || '') : ''),
    /* 🔴 批 15：从 `tool: str` 变成 `tools: [str]`。**读侧两种形状都收**
       （与后端 `config_store._norm_skill_tools` **同口径**：`tools` 在 ⇒ 以它为准，
       否则把 `tool` 归一成单项列表）—— 全仓有**两个生产者**（本函数面对的草稿来自
       `ExtView.newSkill/draftPacks/editSkill`，旧的那条也可能带 `tool`），
       只认一种的失效形态是"编辑老包时工具一栏是空的 ⇒ 保存一次就把它掏空"。
       ⚠️ 逐项 `String` 化并去重，判据与后端那条一致（重复名 ⇒ 装配出同名 ToolSpec）。 */
    tools,
    toolFree: '',
    name: s.name || '',
    /* 🔴🆕 第四十五批：**屏上那个「图标」输入框撤下了，但这个键必须留着** ——
       它只在 `_init()`（回填）与 `buildSkill()`（原样带回）之间往返，全平台没有任何
       地方读它。撤掉它的后果不是"少一个框"，而是**每一次保存都把库里已有的 icon 清成
       空串**（本表单是"逐字段重建"，漏一个键就是一次静默的数据改动，
       与 `needs_approval` / `replayable` 那两条同一条纪律）。 */
    icon: s.icon || '',
    description: s.description || '',
    rules,
    allow_args: (s.allow_args || []).join(', '),
    deny_args: (s.deny_args || []).join(', '),
    // 🔴 这两个字段**一个都不能漏**（见 `ExtView.skillFromApi` 那条注释）：
    // 表单是「编辑 → 逐字段重建 → 保存」，漏掉的字段后端会按缺键归一成
    // `false`（严格的 `is True`）⇒ 管理员点一次保存就把刚配好的人工确认**静默关掉**，
    // 而界面会绿字提示"已保存"、探针照旧通过。
    needs_approval: s.needs_approval === true,
    replayable: s.replayable === true,
    post,
  }
}

const form = ref(_init())

/* 🔴 **新建档**：勾中第一个远端工具那一刻，把还是空的 ID 补成**那个工具名**
   （与 `_init()` 里那条同一条命名）。这是给**服务块抬头**那颗「新建能力包」补的 ——
   它进来时还不知道要选哪个工具（工具行那颗进来就已带着工具名，`_init()` 直接填好，
   不经过这里）。
   ⛔ 只在**框还是空的**时候补：用户自己打进去的字一个字都不许动 ——
   ID 建完就改不了（它是装配名 `mcp__服务__包` 的一截），静默改写比留空坏得多。
   🔄 批 15：监听的是**数组**（`join` 出来的串当 key —— 数组字面量每次求值都是新引用，
   `watch` 逐引用比会**每次都触发**；本仓那条"watch 用 `ids` 拼接当 key"就是这一条）。
   ⚠️ 只看**第一个**：后面的勾选/取消**不动**已经填好的 ID（换工具 = 换装配名，
   那正是本组件最不该静默做的事）。 */
watch(() => form.value.tools.join('\u0000'), () => {
  const first = form.value.tools[0]
  if (isNew.value && first && !form.value.id.trim()) form.value.id = first
})

/* 🔴 缺哪一格**只有一个判据**：`_missing` 同时决定"按钮灰不灰"与"灰着时那句话"。
   两处各写一份的形态是「界面说 A 没填、判据其实卡在 B」—— 用户点着灰按钮，
   屏上却没有任何一句话告诉他差什么（原话：「我试着点击新建能力包，都无法确认保存啊，
   是什么没有填写的缘故吗」）。⛔ 别把这两个 `if` 再抄到模板里。
   🔄 批 15（D6）：`tool` / `toolFree` 两格合成**一格** —— 判据是「**至少一个**工具」
   （勾一个、手填一个、两个都来，都算）。⛔ 别改回"手填那条必须非空"：
   勾选与手填是**并列的两条来源**，不是"选择了手填模式"（哨兵 `FREE` 已撤下）。 */
const _missing = computed(() => {
  if (!form.value.id.trim()) return 'id'
  return allTools.value.length ? '' : 'tools'
})
const canSubmit = computed(() => _missing.value === '')

/* 灰按钮旁边的"还差哪一格"。⚠️ 与 `submit()` 里那句 err **不重复**：那一句在
   按钮点得动之后才可能触发（失败路径），这里说的是"按钮现在为什么点不动"。 */
const submitHint = computed(() => ({
  id: '还不能确定：能力包 ID 是空的（它会被拼进装配名 mcp__服务__包，新建后改不了）',
  tools: '还不能确定：这个包还没封装任何远端工具（勾一个，或手填一个）',
}[_missing.value] || ''))

/* 🆕 第四十六批：③「入参规矩」折起来之后，**`<summary>` 自己交代里面是什么状态**。
   🔴 这一句不是装饰，它是那个折叠**唯一**的"收的是依据、不是结论"保证：
   少了它，一个没配任何规矩的包与一个配了 5 条参数的包在收起态**长得一模一样**，
   而两者的后果差得很远 —— 没配 = 这个工具的**参数不设限**。
   ⚠️ 只数**有参数名**的行（空行本来就存不下去，`buildSkill()` 会 `continue` 掉它们）
   —— 否则用户点一下「加一个参数」还没填，summary 就先宣称"已配 1 条"。 */
const ruleState = computed(() => {
  const n = form.value.rules.filter(r => r.arg.trim()).length
  const out = [n ? `已配 ${n} 条参数规矩` : '未配参数规矩（这个工具的参数不设限）']
  const ok = _csv(form.value.allow_args).length
  const no = _csv(form.value.deny_args).length
  if (ok) out.push(`白名单 ${ok} 个`)
  if (no) out.push(`黑名单 ${no} 个`)
  return out.join(' · ')
})

/* 复选框候选 = 服务已发现的工具 ∪ **包里现有的每一个名字**。
   🔴🔴 后半截是承重的（批 15 之前这里只补"当前那一个值"，多选之后要补**每一项**）：
   编辑一个**孤儿**包时它的工具名不在候选里，而复选框**渲不出来的项等于不存在** ——
   管理员点一次保存就把那一项**静默删掉**（`buildSkill()` 是逐字段重建的）。
   多选让这个失效形态**更隐蔽**：数组里少一项在屏上没有任何症状，而 1:1 时代那个
   单选至少会显示成空白。 */
const toolOptions = computed(() => {
  const out = [...(props.remoteTools || [])]
  for (const t of form.value.tools) if (t && !out.includes(t)) out.push(t)
  return out
})

/*: 本次检测拿到的工具名集合。用来把**孤儿**（包里那个名字这次没发现）在候选里标出来 ——
    勾选态 ⛔ 说明不了这件事：一个孤儿与一个正常工具勾上之后长得一模一样。 */
const remoteSet = computed(() => new Set(props.remoteTools || []))

/*: 这个包**实际会保存下来的**工具名单：勾选的 + 手填的，按出现顺序去重。
    🔴 与 `buildSkill()` 里那段**必须逐字同源** —— 各拼一份的失效形态是
    「屏上显示 3 个、保存下去 2 个」（或反过来），两边都"看着对"。
    ⚠️ 后端 `_norm_skill_tools` 也会去重，但**这里也要去**：界面上的数字
    （`allTools.length`）得是**保存之后真会有的那个数**。 */
const allTools = computed(() => {
  const out = []
  const push = (v) => {
    const n = typeof v === 'string' ? v.trim() : ''
    if (n && !out.includes(n)) out.push(n)
  }
  for (const t of form.value.tools) push(t)
  push(form.value.toolFree)
  return out
})

/*: **当前聚焦的那个工具** —— 入参候选（`knownParams`）与试跑都只能针对一个。
    🔄 批 15 新增（D6 表最后一格：「需要"当前工具"的 UI 概念」）。
    `focusTool` 存的是**用户显式选过的那个**；它可能已经不在名单里（取消勾选）
    ⇒ 回落成第一个。可写计算属性 ⇒ 模板里直接 `v-model="focused"`。
    ⚠️ ⛔ 别用 `form.value.tools[0]` 了事：勾了 3 个时，第 2 个工具的入参规矩会
    拿着第 1 个的清单做"这个名字不存在"的提示 —— 一句**很像真的假话**。 */
const focusTool = ref('')
const focused = computed({
  get: () => (focusTool.value && allTools.value.includes(focusTool.value))
    ? focusTool.value : (allTools.value[0] || ''),
  set: (v) => { focusTool.value = v },
})

/* `input` 的 `list` 属性要一个 **文档内唯一** 的 id。本组件一屏只有一个实例，
   但把 id 做成常量仍然要靠 `v-if` 保证不并存 —— 用常量即可（`:id="DL_ID"`）。 */
const DL_ID = 'ext-sk-params-dl'

/* 当前选中的远端工具的入参清单。`undefined`/`[]` 一律当"不知道"：
   手填的工具名（还没检测过）与孤儿工具都会走到这里，此时**不提示任何东西**。 */
const knownParams = computed(() => {
  /* 🔴 优先用**试跑取回**的那份（`runHints`）：它是同一刻从对方 `input_schema` 现取的
     （后端 `/skills/test` 的 `args_hints`），比探针那份更新。搬进「可用能力」屏之后
     这里通常也只有它 —— 那屏没有探针结果。
     ⚠️ `runHints` 定义在本文件下方（`computed` 是惰性的，求值发生在 setup 跑完之后），
     ⛔ 别把它挪到这里来"按顺序读"时改成普通 `const` 求值。 */
  const live = runHints.value
  if (live && live.length) return live
  /* 🔄 批 15：按**当前聚焦的那个工具**取（⛔ 不是 `tools[0]`，见 `focused` 那条注释）。 */
  const list = (props.paramHints || {})[focused.value]
  return (list && list.length) ? list : null
})
const knownSet = computed(() => new Set((knownParams.value || []).map(p => p.name)))

/* 🔴 **只提醒、不拦**（见上）：
   ① 这份清单是**刚才那一刻**的快照，对方随时会改（也可能规则本来就是对老版本写的）；
   ② 包可能指向一个**没检测过**的工具（孤儿）—— 那时 `knownParams` 是 null，本表为空。
   据它拒绝保存 = 拿"对方的表达意愿"当准入门槛，正是 D24 明确否掉的那件事。
   （逐行的判断在 `ruleHint` 里做，这里只管 `allow_args` / `deny_args` 两串 ——
   否则同一个名字会在行内和行外各报一次。） */
const unknownListArgs = computed(() => {
  if (!knownParams.value) return []
  const bad = []
  for (const a of [..._csv(form.value.allow_args), ..._csv(form.value.deny_args)]) {
    if (!knownSet.value.has(a) && !bad.includes(a)) bad.push(a)
  }
  return bad
})

/* 只做**能当场看懂**的提示，不在这里做后端那套 400 校验（两套校验必然漂移）。
   留空 ⇒ 不发这个键（不是发 `[]` —— 后端对 `hosts: []` 直接 400，D6）。 */
function ruleHint(r) {
  if (!r.arg.trim()) return '参数名不能为空（这一行会被丢掉）'
  const ml = r.max_len.trim()
  if (ml && !/^[1-9]\d*$/.test(ml)) return '最长只能是正整数（留空 = 不限制）'
  /* 🔴 这一句是本表单**最值钱**的一句：参数名写错的症状是"这条规矩永远不生效"，
     既不报错也不记日志 —— 全屏都是绿的、规矩却是死的（见后端 `probe` 里
     `input_schema` 那段注释）。只在**本次检测过**这个工具时才说得出来。 */
  if (knownParams.value && !knownSet.value.has(r.arg.trim())) {
    return `本次检测的入参清单里没有「${r.arg.trim()}」—— 这一行不会生效（对方改过版本？）`
  }
  return ''
}

/* 🔴 「确定」与「试跑」必须发**同一份**包 —— 这就是它单独成一个函数的原因。
   各拼一份的失效形态是：试跑绿了、保存后却不生效（或反过来），而两边都"看着对"。
   返回 `null` = 校验没过（原因已写进 `err`）。 */
function buildSkill() {
  err.value = ''
  const id = form.value.id.trim()
  if (!id) { err.value = '能力包 ID 不能为空'; return null }
  /* 🔄 批 15：`tool: str` → `tools: [str]`。**去重**在这里做（后端也会，但界面上的数字
     得是保存后真会有的那个数，见 `allTools` 那条注释）。⛔ 别发 `[]`：后端
     `_norm_skill_tools` 对"归一后一个工具都不剩"返回 `None` ⇒ **整条包被丢掉**，
     而保存接口是绿的。 */
  const tools = allTools.value
  if (!tools.length) { err.value = '请勾选或填写它封装的是哪个远端工具（至少一个）'; return null }
  const rules = {}
  for (const r of form.value.rules) {
    const arg = r.arg.trim()
    if (!arg) continue
    const spec = {}
    const hosts = _csv(r.hosts)
    if (hosts.length) spec.hosts = hosts          // 🔴 空 ⇒ **不发这个键**（= 不限制域名）
    const ml = r.max_len.trim()
    if (ml) spec.max_len = Number(ml)
    const oneOf = _csv(r.one_of)
    if (oneOf.length) spec.one_of = oneOf
    if (Object.keys(spec).length) rules[arg] = spec
  }
  const post = {}
  MASK_MODES.forEach(m => { if (form.value.post[m]) post[m] = true })
  if (form.value.post.strip_html) post.strip_html = true
  const mc = String(form.value.post.max_chars || '').trim()
  if (mc) post.max_chars = Number(mc)
  return {
    id,
    tools,
    /* 🔴 新建档一律 `true`（编辑档原样带回去）。原来的写法是
       `props.skill ? props.skill.enabled === true : false` —— 而新建时 `props.skill`
       是**非空**的草稿 ⇒ 走的是"原样带回"那一支、草稿里是 `false` ⇒
       **每一个新建的能力包都是停用的**，保存后模型那边照样什么都看不到
       （2026-09-30 用户"完全用不了"的后半截：前一半见上面 `isNew` 那条注释）。
       与 `ExtView.draftPacks` 已落地的结论同源：生成一个停用中的包 = 把第三道
       隐形闸门（`loader` 的 `skill_off`）原地装回来。 */
    enabled: isNew.value ? true : props.skill.enabled === true,
    name: form.value.name.trim(),
    /* ⚠️ 屏上已经没有这个框了，但**必须照旧带回去**（见 `_init()` 那条注释）：
       `form.value.icon` 是回填进来的原值，不编辑它就不会变。 */
    icon: form.value.icon.trim(),
    description: form.value.description.trim(),
    allow_args: _csv(form.value.allow_args),
    deny_args: _csv(form.value.deny_args),
    // 🆕 阶段 2 的两个旗标：**必须原样带回去**（见 `_init()` 里那条注释）
    needs_approval: form.value.needs_approval === true,
    replayable: form.value.replayable === true,
    rules,
    post,
  }
}

function submit() {
  const sk = buildSkill()
  if (sk) emit('save', sk)
}

/* ── 试跑（工作台步 5）──────────────────────────────────────────────────── */

/*: 对方这一刻声明的入参清单。`null` = **还没取过**（⛔ 不等于"没有参数" ——
    那个要取过一次、拿到空数组才算，两者的界面文案完全不同）。 */
const runHints = ref(null)
const runArgs = ref({})
const runRaw = ref('')
const runOut = ref(null)
const runErr = ref('')
const running = ref(false)

const canRun = computed(() =>
  !!props.serverId && !!props.serverUrl && !!form.value.id.trim() && !!focused.value)

/* 🔴 换了远端工具 ⇒ 清单与上一次的结果**全部作废**：它们说的是**上一个**工具的入参与返回，
   留着会让人以为"改完名字试跑还是绿的"（实际是旧结果）。
   🔄 批 15：两件事都算"换了工具" —— ①名单本身变了（`join` 当 key，同上面那条 watch）；
   ②**焦点换了**（多选之后试跑打的就是焦点那个，换了焦点等于换了将拨号的对象）。
   ⚠️ 监听的是 `focusTool` 这个 **ref**，⛔ 不是 `focused` 那个计算属性：后者还依赖
   `form.toolFree`，手填框每敲一个字都会重建它 ⇒ 每敲一下就把上一次的试跑结果清掉
   （而手填的那一格**根本不影响**这次拨号打的是谁）。 */
watch([() => form.value.tools.join('\u0000'), focusTool], () => {
  runHints.value = null; runArgs.value = {}; runRaw.value = ''; runOut.value = null; runErr.value = ''
})

async function _test(args) {
  const sk = buildSkill()
  if (!sk) return null
  const r = await app.api('/api/v1/admin/mcp-ext/skills/test', {
    // 载荷口径与 `/probe` **同源**（服务草稿 + 包草稿）：凭据不带 ⇒ 后端回落库里解密后的那份。
    /* 🔴 `tool` = **这次真拨号的那一个**（批 15 新增的载荷键）：包草稿可以装 N 个工具，
       而"试跑"按定义只调**一个**（后端 `run_skill_once` 拒收多工具草稿）。
       ⛔ 别改成交"只含焦点那一个工具的草稿" —— 那样试跑跑的就不是**这份还没保存的包**了，
       而"试跑绿了、保存后不生效"正是本函数存在的理由（见 `buildSkill()` 那条注释）。
       ⚠️ `focused` 为空（一个工具都没有）时 `canRun` 已经挡住，这里不会发出空串。 */
    body: { server: { id: props.serverId, url: props.serverUrl }, skill: sk, args,
            tool: focused.value || undefined },
  })
  return await r.json()
}

async function fetchHints() {
  running.value = true; runErr.value = ''; runOut.value = null
  try {
    const d = await _test(undefined)      // 🔴 `args` **这个键整个不发** ⇒ 后端只回清单、不拨号
    if (!d) return
    runHints.value = Array.isArray(d.args_hints) ? d.args_hints : []
    const a = {}
    runHints.value.forEach(h => { a[h.name] = '' })
    runArgs.value = a
    runOut.value = d                     // `ok === null` ⇒ 界面说"还没有真的调用"
  } catch (e) {
    runErr.value = '❌ ' + (e.message || '取入参清单失败')
  }
  running.value = false
}

async function runOnce() {
  running.value = true; runErr.value = ''; runOut.value = null
  try {
    let args = {}
    if (runHints.value && runHints.value.length) {
      // 留空的字段**不发**（"我没填"≠"我填了空串"）：发空串等于替管理员声明了一个值，
      // 而对方可能因此报参数错误 —— 那种红字会把人引向错误的排查方向。
      runHints.value.forEach(h => {
        const v = (runArgs.value[h.name] || '').trim()
        if (v) args[h.name] = v
      })
    } else {
      const raw = (runRaw.value || '').trim()
      if (raw) {
        let parsed
        try { parsed = JSON.parse(raw) } catch (e) {
          runErr.value = '❌ 入参不是一个合法的 JSON 对象'; running.value = false; return
        }
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          runErr.value = '❌ 入参必须是一个 JSON 对象（形如 {"关键字": "值"}）'; running.value = false; return
        }
        args = parsed
      }
    }
    const d = await _test(args)
    if (d) runOut.value = d
  } catch (e) {
    runErr.value = '❌ ' + (e.message || '试跑失败')
  }
  running.value = false
}

function cancel() { emit('cancel') }

/* 🔴🔴 **Esc 必须先收说明、再关弹窗**：这个监听挂在 `window` 上且无条件 `cancel()`
   ⇒ 少了这一句，用户在**读说明的时候**按 Esc 会把**整个编辑弹窗**关掉
   （`cancel()` 只 emit 一个 `cancel` 事件，父组件那边等于放弃这份还没保存的配置）。
   说明块虽然改成了就地展开（第五十一批），但它在**语义**上仍是弹窗的**子层** ——
   有东西可收的时候，Esc 的语义只可能是"收这一层"。
   ⛔ 别把顺序调过来，也⛔ 别改成 `if (helpKey.value) ... else if (e.key === 'Escape')`——
   那样非 Esc 键也会被吞掉一次（这里只判一次 `key`）。 */
function _esc(e) {
  if (e.key !== 'Escape') return
  if (helpKey.value) { helpKey.value = ''; return }
  cancel()
}

onMounted(() => window.addEventListener('keydown', _esc))
onBeforeUnmount(() => window.removeEventListener('keydown', _esc))
</script>
