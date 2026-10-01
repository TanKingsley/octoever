<template>
  <div ref="root" class="ext-view">
    <h2>外部工具</h2>
    <p>
      让「智能调度」能调用<strong>本平台之外</strong>的服务（第三方 MCP 工具）。
      这里是<strong>平台级</strong>配置 —— 与「本空间有没有开通智能调度」无关，所以它不在上面那组业务屏里。
    </p>

    <!-- 🔴 2026-09-30 收纳批（PRD §4.1）：这里过去是**四行常驻黄字**（装配缺哪一条不装、
         只读性、白名单口径、各空间单独开通）。现在只留**一行**，完整原文进
         「查看完整安全说明」浮层。
         ⚠️ 留下的这一行是**挑过的**：它必须让管理员不点浮层也能决定"这个开关我按不按"。
         进浮层的是**依据**（远端怎么标、白名单怎么匹配），⛔ 不是"会不会发数据出去"这个结论。 -->
    <div class="ext-notice">
      <span v-html="Icons.shield" class="ext-notice-ico"></span>
      <div style="flex:1;min-width:0">
        🔴 开通后模型可能把<strong>业务数据</strong>当入参发给第三方：每个工具都要
        <strong>先勾选启用、再声明数据出境口径</strong>，内网地址默认全部拒绝。
      </div>
      <button class="ext-btn" style="flex:none" @click="noticeOpen = true">查看完整安全说明</button>
    </div>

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
        <div class="ext-card-title"><span v-html="Icons.nodes"></span> 平台开关与现状</div>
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
        <div class="ext-dim" style="margin-top:6px">
          已配置 {{ status.servers_configured || 0 }} 个服务 · 已连通 {{ status.servers_ready || 0 }} 个 ·
          已发现 {{ status.discovered || 0 }} 个工具<span v-if="status.last_error"> · 最近一次失败：{{ status.last_error }}</span>
        </div>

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

      <div v-for="(s, si) in cfg.servers" :key="si" class="ext-card">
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
            <span v-html="Icons.service"></span> 服务 {{ si + 1 }}
            <span class="ext-dim">{{ s.id || '（未命名）' }} · {{ isStdio(s) ? 'stdio' : 'http' }}</span>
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
              <!-- 🆕 第七批：服务级导出勾选框。🔴 `@click.prevent.stop` 是**承重**的 ——
                   `<summary>` 的默认动作**不看 target**，少了它点一下勾选就把整张卡抖开/收起
                   （与旁边那两颗按钮、卡头那颗胶囊是同一个坑）。
                   ⚠️ 勾选键是**服务 id**（⛔ 不是下面能力包那种 `服务:能力包`）。 -->
              <label class="ext-pick" title="选中它以「导出选中」">
                <input type="checkbox" :checked="srvPicked.has(s.id)"
                       @click.prevent.stop @change="toggleSrvPick(s.id)">
              </label>
              <!-- 🔴 这两颗在 `summary` 里 ⇒ 必须 `.prevent`：`<summary>` 的默认动作不看 target，
                   漏了就是「点一下检测，卡片被弹开/收起」。`.stop` 是防御性的（别再往上传）。 -->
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
            </span>
            <!-- 🔴🔴 **本批的命门**：卡一收起，卡内那条「不会装配」横幅就看不见了 ⇒
                 这一行是**收起状态下唯一的**信号。少了它，就是「装配 0 个工具、而全屏
                 一句报错都没有」原地复活（正是本屏 2026-09-30 之前的状态）。
                 ① 出现的条件与卡内横幅**逐字相同**（同一个 v-if 源串），⛔ 别在这里另写条件；
                 ② 文案只由 `cardWarn(s)` 一处派生，且 ⛔ 不许把 `cardWarn` 放进 v-if
                    （可见性不能由文案函数决定 —— 文案一改，收起态就静默）；
                 ③ ⛔ 别用 `chat-banner`：它既是块级横幅（塞进 flex 行是灾难），
                    又会被 ⑦(h) 当成"卡内那条横幅"取到（当场变 2 条）。 -->
            <span v-if="missingEgress(s).length || packGap(s)" class="ext-card-warn">
              ⚠️ 不会装配：{{ cardWarn(s) }} —— 展开这一行看怎么修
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
                 （已在 `docs/ext-view-ui-refactor-prd.md` §6 记一笔）。 -->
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
              <label>{{ credName(s) }}（凭据）：已保存的值回显为 ****，<strong>留空 = 保留原值</strong>；要<strong>删除</strong>请点行尾按钮（保存后生效）</label>
              <div v-for="(h, hi) in credRows(s)" :key="hi" class="ext-hrow" :class="{ del: h.del }">
                <input v-model="h.k" :placeholder="isStdio(s) ? 'API_KEY' : 'Authorization'" style="width:190px">
                <input v-model="h.v" :placeholder="isStdio(s) ? 'sk-...（留空保留原值）' : 'Bearer ...（留空保留原值）'"
                       style="flex:1;min-width:120px">
                <button class="ext-btn" @click="h.del = !h.del"
                        :title="h.del ? '撤销删除' : '删除这一项（保存后生效）'">
                  <span v-html="h.del ? Icons.restore : Icons.trash"></span>
                </button>
              </div>
              <button class="ext-btn" @click="addCred(s)" style="margin-top:2px">
                + {{ credName(s) }}
              </button>
            </div>

            <div v-if="s.tools.length" style="margin-top:10px">
              <!-- 🔴 **缺哪一条就说哪一条**（这个横幅存在的全部理由：装配其实有**两道**闸门，
                   而本屏过去只讲了第一道 ⇒ 管理员把①②做全了、模型那边却是空的，且**不报错**）。
                   两个判据互相独立，都只用本屏已有的数据（⛔ 不动 API）。
                   ⚠️ 判据收在 `missingEgress` / `packGap` 里 —— 模板里不另写一遍条件。
                   🔴🔴 **⛔ 不许挪进下面的折叠面板**（2026-09-30 第三批的命门）：把它折起来
                   = 退回本批之前的状态 —— 装配 0 个工具、而全屏一句报错都没有。 -->
              <div v-if="missingEgress(s).length || packGap(s)" class="chat-banner warn" style="margin:0 0 6px">
                <div v-if="missingEgress(s).length">
                  ⚠️ <strong>{{ missingEgress(s).join('、') }}</strong> 勾了<strong>启用</strong>，
                  却还没声明<strong>数据出境口径</strong> —— 这一条不表态就不装配（不表态 = 不允许）。
                </div>
                <div v-if="packGap(s)">{{ packGap(s) }}</div>
                <div v-if="draftableTools(s).length" style="margin-top:6px">
                  <button class="ext-btn" @click="draftPacks(s)"
                          :title="draftableTools(s).length
                            ? '按工具名各建一个同名的能力包（装配名与后端合成时一致）。草稿默认【启用】，说明与入参规矩留空 —— 请到下面的能力包列表里补充，或把不想要的停用。保存后才生效'
                            : '先给上面的工具选好数据出境口径：没表态的工具不该生成包'">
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
                  <span class="ext-dim" style="flex:1;min-width:0">需同时满足：① 勾选启用 ② 数据出境口径 ③ 有一个启用中的能力包</span>
                  <!-- 🔴 `.prevent` 是**承重**的：`<summary>` 里的按钮，不 `preventDefault`
                       就等于点「查看规则」时把面板一起开合（浮层照开，但行区被抖开）。
                       ⚠️ `.prevent` **不会**挡住 `rulesOpen = true`（那是我们自己的处理函数）；
                       `.stop` 只是双保险，⛔ 别把它当成承重的那一半。 -->
                  <button class="ext-btn" style="flex:none" @click.prevent.stop="rulesOpen = true">ⓘ 查看装配完整规则</button>
                </summary>
                <div class="ext-fold-in">
                  <!-- 🔴 原文逐字（含三个 `<strong>`）：短版在 `<summary>` 上，**这里一个字节没删**。
                       ⚠️ 所以本句的第三件事与标题行上那句**逐字不同**（这里多「这个工具」「有」
                       两个词）—— `M37` 与 `M51` 两条变异各锚一份，⛔ 别把两句抄成一模一样
                       （那样两条锚点会都变成 2 次命中，`mutate.js` 直接拒收）。 -->
                  <div class="ext-dim" style="margin-bottom:4px">
                    🔴 需要同时满足：① 本行<strong>勾选启用</strong>、② 本行声明<strong>数据出境口径</strong>、
                    ③ 这个工具有<strong>一个启用中的能力包</strong> —— 平台才会把它装配给模型。
                  </div>
                  <div v-for="(t, ti) in s.tools" :key="ti" class="ext-tool">
                    <label class="ext-toggle" :title="'启用工具 ' + t.name">
                      <input type="checkbox" v-model="t.enabled"><span></span>
                    </label>
                    <input v-model="t.name" placeholder="工具名" class="mono" style="width:170px">
                    <!-- 🔴 这一格**必须有可见标签**：它过去是一个裸「（未表态，不装配）」的下拉，
                         管理员在屏上找不到"数据出境口径"这七个字，于是根本不知道要表态。
                         ⚠️ 标签是 `.ext-dim` 的 span、不是 `<label>`：`.ext-tool` 是 gap 布局的
                         flex 行，多一个 inline 项不影响别的格子（⛔ 不改 CSS 文件）。 -->
                    <span class="ext-dim">数据出境口径</span>
                    <select v-model="t.data_egress" style="width:190px"
                            title="这个工具的入参会不会被发到平台之外。选一档 = 本平台同意装配它（不表态 = 不允许）">
                      <option value="">（未表态，不装配）</option>
                      <option value="none">不含业务数据</option>
                      <option value="business">含业务数据</option>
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
                    <span v-if="s.toolReasons[t.name]" class="ext-reason">{{ s.toolReasons[t.name] }}</span>
                    <div v-if="s.toolNotes[t.name]" class="ext-note">{{ s.toolNotes[t.name] }}</div>
                  </div>
                  <!-- 🔴 添加入口也在折叠里：它属于"行区"（PRD §4.4.1），⛔ 别留在面板外
                       —— 留一个孤零零的按钮在收起的面板下面，看着像另一个东西。 -->
                  <button class="ext-btn" @click="s.tools.push({ name: '', enabled: false, data_egress: '', url_fields: '' })"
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

                 🔴 **整屏只有一个保存按钮**（下面那颗「保存外部工具配置」），能力包行上的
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
                    <!-- 导出勾选（与「导出选中」那颗按钮配套） -->
                    <input type="checkbox" :checked="capPicked.has(s.id + ':' + sk.id)"
                           title="选中它以「导出选中」"
                           @change="togglePick(s.id, sk.id)">
                    <span class="ext-sk-id mono">{{ sk.id }}</span>
                    <span class="ext-sk-name">{{ sk.name || '（没写显示名）' }}</span>
                    <span class="ext-sk-hint">
                      → {{ sk.tool }} ·
                      <!-- 🔴 **装配名由后端下发**（`config_for_api` 的 `tool_name`），⛔ 前端绝不
                           自己拼 `mcp__<服务id>__<包id>`：这名字**不可反解**，拼错了没有任何红灯，
                           症状是"模型叫不出这个名字"而屏上看着一切正常。
                           ⇒ 这一格正是管理面该回答的那个问题：「它装上去之后叫什么」。 -->
                      装配名 <code>{{ sk.tool_name || '（后端没下发装配名）' }}</code>
                    </span>
                    <span class="ext-sk-flags">
                      <span v-if="sk.needs_approval" class="ext-badge warn">需确认</span>
                      <span v-if="sk.replayable" class="ext-badge">可重放</span>
                      <span v-if="hasRules(sk)" class="ext-badge">规矩</span>
                      <span v-if="hasPost(sk)" class="ext-badge">收尾</span>
                      <!-- 「我的能力包怎么不见了」——远端把这个工具下架了，只有这一屏能自助查到。 -->
                      <span v-if="isOrphan(s.id, sk.id)" class="ext-badge warn" title="远端已没有这个工具了">孤儿</span>
                    </span>
                    <!-- 🔴 `.ext-toggle input:checked+span` 是**相邻**兄弟选择器 ⇒ span 必须紧跟
                         input（写反了一条都不匹配，而 build 全绿、症状是"开关点了没反应"）。
                         只改草稿，不发请求 —— 写库由下面那颗「保存外部工具配置」一次性完成。 -->
                    <label class="ext-toggle" :title="sk.enabled ? '停用这个能力包' : '启用这个能力包'">
                      <input type="checkbox" v-model="sk.enabled"><span></span>
                    </label>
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

      <div class="ext-actions">
        <button class="ext-btn" @click="addServer"><span v-html="Icons.plus"></span> 添加外部服务</button>
        <!-- 🔴 必须写 `save()` —— `@click="save"` 会把 MouseEvent 当真值实参传进去 -->
        <button class="ext-btn primary" @click="save()" :disabled="saving">
          <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存外部工具配置' }}
        </button>
      </div>
      <div v-if="msg" class="ext-msg" :class="msgOk ? 'ok' : 'err'">{{ msg }}</div>

      <!-- ── 🆕 第七批：**服务级**导出 / 导入（设备迁移通道）──────────────────
           🔴 放在能力包那节**之上**：用户问的原话就是「服务是不是直接导入导出，
           这样方便迁移」—— 搬设备时先要的是**服务**，能力包只是挂在服务里的一层。
           🔴 门同样是 `canConfigureExternal`（超管专属）：这一节会**凭空建服务**，
           其中 STDIO 那批的 `command`/`args` 会在本机起进程。
           ⚠️ 与下面那节的差别只有一句：这一节搬服务**本身**，下面那节搬服务**里**的包。
           两份都**不含凭据** —— 服务级多回一份"这个服务有哪几个凭据要补"的清单。 -->
      <section v-if="app.canConfigureExternal" class="srv-sec">
        <h3 class="cap-h">服务 · 导出 / 导入</h3>
        <p class="ext-dim">
          导出的是<strong>服务本身</strong>（地址 / 启动命令 / 工具开关 / 数据出境口径 / 能力包），
          <strong>不含凭据</strong> —— 落地后按结果里那份清单手工补。
          导入<strong>先预演、再确认</strong>；STDIO 服务导进来一律<strong>默认停用</strong>，
          它要跑的命令会逐字列出来。
        </p>
        <div class="ext-actions">
          <button class="ext-btn" @click="exportServers" :disabled="srvPicked.size === 0">
            <span v-html="Icons.doc"></span> 导出选中（{{ srvPicked.size }}）
          </button>
          <button class="ext-btn" @click="exportServers" :disabled="srvPicked.size > 0"
                  title="不勾选任何服务 = 导出全部">
            <span v-html="Icons.doc"></span> 导出全部
          </button>
          <button class="ext-btn" @click="pickSrvFile"><span v-html="Icons.plus"></span> 导入 JSON</button>
          <input ref="srvFileEl" type="file" accept=".json,application/json" style="display:none" @change="onSrvFile">
          <span v-if="saving" class="ext-dim">正在处理…</span>
        </div>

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
      </section>

      <!-- ── 能力包的导出 / 导入（🆕 2026-09-29 从「可用能力」屏搬来）──────────
           🔴 **门 = `canConfigureExternal`（超管专属），⛔ 不是"这个 tab 恰好只给超管看"。**
           这一节直接写平台配置（导入会建包），靠"外层恰好挡住了"来保证安全，
           等于把闸门留在比界面更先生效的地方（D25 那个错误的同一形状）。
           ⚠️ 类名 `.cap-sec` **逐字保留**（只换了祖先：CSS 从 `.tools-view .cap-sec`
           改成了 `.ext-view .cap-sec`），迁移时刻意不动它 —— 动一个类名会让
           "这一节还在不在"这件事变得没法用选择器断言。 -->
      <section v-if="app.canConfigureExternal" class="cap-sec">
        <h3 class="cap-h">能力包 · 导出 / 导入</h3>
        <p class="ext-dim">
          这一节只搬<strong>能力包</strong>，落到平台上<strong>已有</strong>的服务里 ——
          要搬<strong>服务本身</strong>（地址 / 启动命令 / 工具开关 / 数据出境口径 / 能力包）
          请用上面那一节。两节的文件都<strong>不含凭据</strong>。
          导出的是一个服务的能力包 JSON（可按需勾选）；导入<strong>先预演、再确认</strong> ——
          发错文件是不可逆的，所以第一次只给判决、不写库。
        </p>
        <div class="ext-actions">
          <button class="ext-btn" @click="exportPicked" :disabled="capPicked.size === 0">
            <span v-html="Icons.doc"></span> 导出选中（{{ capPicked.size }}）
          </button>
          <button class="ext-btn" @click="exportPicked" :disabled="capPicked.size > 0"
                  title="不勾选任何包 = 导出全部">
            <span v-html="Icons.doc"></span> 导出全部
          </button>
          <button class="ext-btn" @click="pickFile"><span v-html="Icons.plus"></span> 导入 JSON</button>
          <input ref="fileEl" type="file" accept=".json,application/json" style="display:none" @change="onFile">
          <span v-if="capSaving" class="ext-dim">正在处理…</span>
        </div>

        <div v-if="impReport" class="ext-card cap-imp">
          <div class="ext-card-title">
            <span v-html="Icons.alert"></span>
            导入{{ impReport.dry_run ? '预演' : '' }}结果 ·
            新增 {{ impReport.added.length }} · 跳过 {{ impReport.skipped.length }}
          </div>
          <div v-if="impReport.note" class="ext-msg err" style="margin:0 0 6px">⚠️ {{ impReport.note }}</div>
          <div v-for="(a, i) in impReport.added" :key="'a' + i" class="cap-imp-row">
            <span class="ext-badge">新增</span>
            <code>{{ a.item }}</code>
            <span v-if="a.eligible === false" class="ext-msg err" style="margin:0">
              ⚠️ {{ a.eligible_reason }}
            </span>
            <span v-else-if="a.eligible === true" class="ext-msg ok" style="margin:0">✅ 导入后可被模型调用</span>
            <span v-if="a.note" class="ext-dim">{{ a.note }}</span>
          </div>
          <div v-for="(k, i) in impReport.skipped" :key="'s' + i" class="cap-imp-row">
            <span class="ext-badge warn">跳过</span>
            <code>{{ k.item }}</code>
            <span class="ext-dim">{{ k.reason }}</span>
          </div>
          <div v-if="impReport.dry_run && impReport.added.length" class="ext-actions">
            <button class="ext-btn primary" @click="doImport(false)" :disabled="capSaving">
              <span v-html="Icons.check"></span> 确认导入（写入 {{ impReport.added.length }} 个）
            </button>
            <span class="ext-dim">预演没有写任何东西 —— 上表是"如果导入会发生什么"。</span>
          </div>
        </div>

        <div v-if="sklMsg" class="ext-msg" :class="sklOk ? 'ok' : 'err'">{{ sklMsg }}</div>
      </section>
    </template>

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
            <strong>先勾选启用、再声明数据出境口径</strong>，缺一条本平台就不装配它。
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
         🔴 正文是**从屏上逐字搬来的**（⛔ 不是重写）：屏上留三条件（结论），
         浮层留"①② 管准不准发出去 / ③ 管模型看不看得见"与"只读性不是装配条件"（依据）。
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
            一个远端工具要被装配给模型，要<strong>三件事同时成立</strong>：① 本行<strong>勾选启用</strong>；
            ② 本行声明<strong>数据出境口径</strong>（不表态 = 不允许）；
            ③ 这个工具<strong>有一个启用中的能力包</strong>（行尾的「新建能力包」，或上面那条提示里的批量按钮）。
          </div>
          <div class="ext-sk-group">
            ①② 管的是<strong>准不准把数据发出去</strong>；③ 才是<strong>模型看不看得见它</strong> ——
            只有①② 的话，模型那边是<strong>空的</strong>，而且<strong>不会报错</strong>。
          </div>
          <div class="ext-sk-group">
            只读性<strong>不是装配条件</strong>：远端怎么标只影响这里的提示（「对方标为可写」才是值得留意的
            —— 那是对方逆着自己利益说的唯一一句话），装不装只看上面那三条。
          </div>
        </div>
      </div>
    </div>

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
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { useArmConfirm } from '../lib/arm.js'
import ExtSkillForm from '../components/ExtSkillForm.vue'

const app = useAppStore()
const { armed, press } = useArmConfirm()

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

/* 三个浮层的开关（「安全说明」/「装配完整规则」/「检测原文」，🆕 第二批加了第二个、
   🆕 第五批加了第三个）。
   🔴 前两个初值都是 `false`（默认不去看，要看自己点）；第三个存的是**服务对象**
   （`null` = 没开），因为它要渲染的是那一条回执的原文。 */
const noticeOpen = ref(false)
const rulesOpen = ref(false)
const msgOpen = ref(null)             // 服务对象 | null（🆕 第五批：点胶囊看检测原文）

/* 🔴 **三个浮层共用一个 Esc 监听**（⛔ 别各挂一个）：两对 `onMounted`/`onBeforeUnmount`
   并存时，再加第三个浮层就会漏摘一个 —— 而"漏摘"的症状是**每次进出本屏多一个监听器**
   （不会有任何报错，只在下一次按 Esc 时同时关掉两个不该同时关的东西）。
   守卫（三个开关任一）不能省：本屏输入框很多，在输入框里按 Esc 是
   "清空 / 取消输入"，浮层没开时那一下必须**什么都不做**。
   ⚠️ 按 Esc 时不止一个开着是可能的（将来从浮层里再开浮层？—— 目前不会，但守卫
   按"任一个开着才动"写，多一个浮层只改这两行）。 */
function _extOverlayEsc(e) {
  if (e.key !== 'Escape') return
  if (!noticeOpen.value && !rulesOpen.value && !msgOpen.value) return
  noticeOpen.value = false
  rulesOpen.value = false
  msgOpen.value = null
}
onMounted(() => window.addEventListener('keydown', _extOverlayEsc))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', _extOverlayEsc)
  /* 🆕 第五批：离屏时把还没到点的闪现定时器一并收掉 —— 它们回调里写的是**本组件
     已经不会再渲染的那些服务对象**，留着只是让它们多活十秒（无害，但没必要）。
     🔴 这与上面那个监听器是**同一个** `onBeforeUnmount`（⛔ 别新挂一个：本屏已经
     因为"各挂各的"踩过一次，`checks/README.md` 里记着）。 */
  _msgTimers.forEach(clearTimeout)
  _msgTimers.clear()
})

/* ── 与后端契约对齐的三条（改这里之前先看 `mcp_ext/config_store.py`）────────
   ① **`headers` 的三种意图**（`merge_headers`）：键不存在 = 整体不动；
      值为 `null` = **删掉**；值为 `""`/掩码 = **保留原值**。
      ⇒ 删除必须显式发 `null`。光把输入框清空是"保留"，把行删掉是"这次不动它"
      （保存后会回来）—— 这就是 `del` 标记存在的唯一理由。
   ② **`data_egress` 没有默认值**：未表态（空串）就**不发这个键**，后端据此判「不装配」。
      写成 `t.data_egress || 'none'` = 替管理员做了"不含业务数据"的声明。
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
          return { name: n, enabled: t.enabled === true, data_egress: t.data_egress || '',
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

/* 每行一个 ⇒ 数组（空行丢弃）。stdio 的 `args` 用它。 */
function splitLines(v) { return (v || '').split('\n').map(x => x.trim()).filter(Boolean) }

function toolsOf(s) {
  const out = {}
  ;(s.tools || []).forEach(t => {
    const n = (t.name || '').trim()
    if (!n) return
    const e = { enabled: t.enabled === true }
    if (t.data_egress) e.data_egress = t.data_egress      // 见头注释 ②
    e.url_fields = (t.url_fields || '').split(',').map(x => x.trim()).filter(Boolean)
    out[n] = e
  })
  return out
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
   🔴 写回也只有一条：`save()`（整份 PUT）—— 下面那颗「保存外部工具配置」和服务卡上的
   「移除」**共用一个函数**。能力包行上的开关 / 删除 / 表单保存都**只改本地草稿** ⇒
   不存在"两个入口谁最后写谁赢"（🆕 2026-10-01 服务卡的「移除」改成当场写回了，
   但它走的是**同一个** `save()`、同一份载荷形状 ⇒ 这里说的"一条"指的是**路径**，不是按钮数）。

   ⚠️ 已作废的旧判据（别照着它改回来）：2026-09-24 ~ 2026-09-29 之间，本屏
   **禁止**出现任何能力包的读/写面，跨屏跳转走的是 store 的 `app.pendingNewSkill`。
   那条通道连同 store 里那个 `ref` 一起拆掉了（判据与变异见 `checks/step5_struct_check.js`）。 */

const orphans = ref({})            // `{服务id: [{skill_id, remote_tool}]}`（顶层 `orphans`）
const capPicked = ref(new Set())   // `"服务id:能力包id"`（导出勾选用）
const capSaving = ref(false)
const sklMsg = ref('')             // 导出/导入那条通道的回执（⛔ 与整份保存的 `msg` 分开）
const sklOk = ref(false)
const skEdit = ref(null)           // `{sid, url, tools, hints, skill}`（`skill === null` = 新建）
const impDoc = ref(null)           // 最近一次读进内存的导入文件
const impReport = ref(null)        // 后端回的 `added/skipped/note`
const fileEl = ref(null)

/* 🆕 第七批：**服务级**导出 / 导入（设备迁移通道）。与上面那组**平行、不合并** ——
   ⛔ 别把两组 state 合成一份：两个节的文件 kind 不同（`skills` / `servers`），
   合成一份的形态是"导完服务，能力包那节的面板跟着变"，而两节隔着半屏。 */
const srvPicked = ref(new Set())   // 服务 id（⛔ 不是 `服务:能力包`）
const srvMsg = ref('')
const srvOk = ref(false)
const srvImpDoc = ref(null)
const srvImpReport = ref(null)
const srvFileEl = ref(null)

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
  for (const sk of s.skills) {
    if (sk.enabled === true) byTool[sk.tool] = (byTool[sk.tool] || 0) + 1
  }
  const n = Object.values(byTool).filter(c => c >= 2).length
  return n ? `有 ${n} 个远端工具挂了多个启用中的能力包` : ''
}

/* ── 「两道闸门」的诊断与批量建包（2026-09-30 修「加了工具却用不上」）──────────
   🔴 起因（用户原话）：「为啥我添加了 cnstock 这个外部工具，无法实时在可用工具里面
   进行使用呢？」—— 因为装配要**三件事**（勾启用 + 表态口径 + **有一个启用中的包**），
   而本屏过去只讲了前两件。于是服务建好了、检测也绿了，模型那边却是空的，**不报错**。
   两个判据各自独立，也各自被同一个名字的函数同时用于"要不要报警"与"报什么"。 */

/** 勾了启用、却没表态口径的工具名 —— ① 这一条不表态就不装配（不表态 = 不允许）。 */
function missingEgress(s) {
  return (s.tools || []).filter(t => t.name && t.enabled && !t.data_egress).map(t => t.name)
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

/** 🆕 第四批：卡头那行**精简**警示的文案（只此一处）。
 *
 *  它存在的唯一理由：整卡收起之后，卡内那条「不会装配」横幅（`.chat-banner.warn`）看不见了，
 *  于是「装配 0 个工具、全屏一句话都没有」会原地复活 —— 那正是本屏 2026-09-30 之前的状态。
 *
 *  🔴 **"要不要报"不在这里**：模板上它的 `v-if` 与卡内横幅**逐字相同**（同一个源串）。
 *  ⛔ 别把 `cardWarn` 放进任何 `v-if` —— 那样"文案函数一改，收起态的可见性跟着变"，
 *  一个纯展示的函数就悄悄变成了判据（装置里有专门一条断言钉这件事）。
 *  ⚠️ 措辞与 `packGap` 的整句**刻意不同**：这里是卡头的一行，⛔ 不要把整句塞进来。 */
function cardWarn(s) {
  const parts = []
  const miss = missingEgress(s)
  if (miss.length) parts.push(`${miss.length} 个工具缺数据出境口径`)
  if (packGap(s)) parts.push('一个能力包都没有')
  return parts.join('；')
}

/** 够格建包、且**还没有**包的裸工具：勾了启用 + 表态了口径 + 没有指向它的包。 */
function draftableTools(s) {
  if (!Array.isArray(s.skills)) return []       // 同 packedGap 的三态守卫（"没读到"不许动手）
  return (s.tools || []).filter(t => t.name && t.enabled && t.data_egress
                                 && !s.skills.some(x => x.tool === t.name))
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
  if ((s.skills || []).some(x => x.tool === name)) {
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
    s.skills.push({ id: t.name, tool: t.name, enabled: true, name: '', icon: '',
                    description: '', allow_args: [], deny_args: [], needs_approval: false,
                    replayable: false, rules: {}, post: {} })
  }
}

/* 表单入口两个：每行裸工具一个（预填工具名）、服务块抬头一个（不预填）。
   🔴 `skills === null` 时**直接不做事**（按钮那边也 disabled 了，这里是第二道）：
   在一个"没读到"的位置上从零拼一个数组 = 把看不见的包全部删掉。

   🔴🔴 草稿的 `id` **必须留空**（`''`），能力包 ID 由 `ExtSkillForm._init()` 从工具名
   现填 —— ⛔ 别"顺手"在这里把它预填成 `tool`：草稿的 `id` 正是那边 `isNew` 的判据
   （非空 = 已存在的包），一预填就被判成**编辑档** ⇒ 标题变成「编辑能力包」、ID 框
   `:disabled` 当场禁用 ⇒ ID 填不进去、「确定」永远灰。2026-09-30 用户报障
   「选择数据出境口径后，新建能力包时还是没有默认填充对应能力包 id……完全用不了」
   就是这一条；"默认填充"改在那边做，**一处**（`_init` + 选中工具那条 `watch`）。 */
function newSkill(sid, tool) {
  const sv = _srv(sid)
  if (!sv || !Array.isArray(sv.skills)) return
  skEdit.value = {
    sid, url: sv.url, tools: Object.keys(sv.tools || {}),
    hints: sv.paramHints || {},      // 检测过就是对方这一刻的入参清单；没检测过 = 空（回落自由填写）
    skill: tool ? { id: '', tool, enabled: false, name: '', icon: '', description: '',
                    allow_args: [], deny_args: [], needs_approval: false, replayable: false,
                    rules: {}, post: {} } : null,
  }
}

function editSkill(sid, sk) {
  const sv = _srv(sid)
  if (!sv) return
  /* 🔴 深拷一份再进表单：表单是"编辑 → 逐字段重建 → 交回"，直接传引用的话，
     取消（`@cancel`）时用户改的东西**已经写在列表对象上了**（`v-model` 是双向的）。 */
  skEdit.value = { sid, url: sv.url, tools: Object.keys(sv.tools || {}),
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
  capPicked.value.delete(sid + ':' + sk.id)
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

/* ── 导出 / 导入 ─────────────────────────────────────────────────────────── */

function togglePick(sid, skid) {
  const k = sid + ':' + skid
  const s = new Set(capPicked.value)
  if (s.has(k)) s.delete(k); else s.add(k)
  capPicked.value = s
}

/* 走 `api()` + Blob，**不是**一个 `<a href>` 直链：直链在 400 时会把浏览器导航到
   一页 JSON 错误上（用户看到的是"下载变成一个白屏"）；走 `api()` 则与全站同一条错误通道。 */
async function exportPicked() {
  sklMsg.value = ''
  const items = [...capPicked.value].join(',')
  try {
    const r = await app.api('/api/v1/admin/mcp-ext/skills/export'
      + (items ? '?items=' + encodeURIComponent(items) : ''), { _silent: true })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'skills_' + new Date().toISOString().slice(0, 10) + '.json'
    document.body.appendChild(a); a.click(); a.remove()
    URL.revokeObjectURL(url)
    sklOk.value = true
    sklMsg.value = items ? `✅ 已导出勾选的 ${capPicked.value.size} 个能力包` : '✅ 已导出全部能力包'
  } catch (e) {
    sklOk.value = false
    sklMsg.value = '❌ ' + (e.message || '导出失败')
  }
}

function pickFile() { impReport.value = null; if (fileEl.value) fileEl.value.click() }

async function onFile(ev) {
  const f = (ev.target.files || [])[0]
  ev.target.value = ''                       // 同一个文件连选两次也要触发 change
  if (!f) return
  sklMsg.value = ''
  try {
    impDoc.value = JSON.parse(await f.text())
  } catch (e) {
    impDoc.value = null; impReport.value = null
    sklOk.value = false; sklMsg.value = '❌ 这个文件不是合法的 JSON'
    return
  }
  doImport(true)                             // 🔴 先预演：不写库、只给判决
}

async function doImport(dry) {
  if (!impDoc.value) return
  capSaving.value = true; sklMsg.value = ''
  try {
    const r = await app.api('/api/v1/admin/mcp-ext/skills/import', {
      body: { payload: impDoc.value, dry_run: dry },
    })
    impReport.value = await r.json()
    if (!dry) {
      sklOk.value = true
      sklMsg.value = '✅ 已导入，下一次问答即生效'
      impDoc.value = null
      await load(true)                       // 重读：导入建的包要立刻出现在服务卡里
    }
  } catch (e) {
    sklOk.value = false
    sklMsg.value = '❌ ' + (e.message || '导入失败')
  }
  capSaving.value = false
}

/* ── 🆕 第七批：服务级导出 / 导入 ──────────────────────────────────────────── */

function toggleSrvPick(sid) {
  const s = new Set(srvPicked.value)
  if (s.has(sid)) s.delete(sid); else s.add(sid)
  srvPicked.value = s
}

/* 同样走 `api()` + Blob（理由与上面 `exportPicked` 逐字相同：直链在 400 时会把浏览器
   导航到一页 JSON 错误上）。文件里**不含凭据** —— 所以回执里把这句话说出来，
   否则用户会以为这份文件就是全部家当。 */
async function exportServers() {
  srvMsg.value = ''
  const items = [...srvPicked.value].join(',')
  try {
    const r = await app.api('/api/v1/admin/mcp-ext/servers/export'
      + (items ? '?items=' + encodeURIComponent(items) : ''), { _silent: true })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'mcp_servers_' + new Date().toISOString().slice(0, 10) + '.json'
    document.body.appendChild(a); a.click(); a.remove()
    URL.revokeObjectURL(url)
    srvOk.value = true
    srvMsg.value = items
      ? `✅ 已导出勾选的 ${srvPicked.value.size} 个服务（不含凭据）`
      : '✅ 已导出全部服务（不含凭据）'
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
      srvMsg.value = '✅ 已导入，下一次问答即生效'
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
  await nextTick()
  const els = root.value ? root.value.querySelectorAll('.ext-fold-card') : []
  const last = els[els.length - 1]
  if (last) { last.open = true; last.scrollIntoView({ block: 'nearest' }) }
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
      + '（缺 id / 地址 / 启动命令）。补齐后按底部「保存外部工具配置」才会真正落库。'
    msgOk.value = false
    return
  }
  /* 成功 ⇒ `save()` 末尾那次重读已经让 `cfg` 整份换新、这张卡**自己就没了**
     （⛔ 这里不许再 `splice`：下标已经换了人）。失败 ⇒ `cfg` 原样，卡片留着。 */
  await save(rest, '✅ 已移除服务 ' + s.id + '，下一次问答即生效')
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
    return { cls: 'ok', text: '✅ 连接正常 · ' + ago,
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
  return '✅ 连通，对方提供 ' + (d.tool_count || 0) + ' 个工具' + line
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
        reasons[t.name] = (t.eligible ? '✅ 可装配' : ('⚠ ' + (t.reason || '不可用')))
          + ' · ' + (SE[t.side_effect] || SE.unknown)
        if (t.note) notes[t.name] = t.note
        hints[t.name] = paramsOf(t.input_schema)
        if (!s.tools.some(x => x.name === t.name)) {
          s.tools.push({ name: t.name, enabled: false, data_egress: '', url_fields: '' })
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

/** 🔴 **整屏唯一的写回路径**（`save` 按钮与「移除即保存」共用一个函数、一份载荷形状）。
 *
 *  @param servers 要写回去的服务清单；不给 = 当前草稿。**只有 `delServer` 会传**
 *                 （传的是"去掉刚删那一条"之后的清单）。
 *  @param okText  成功提示。
 *  @returns 是否写成功（`delServer` 靠它决定那张卡留不留）。
 *
 *  ⚠️ **模板里必须写 `@click="save()"`，⛔ 不能写 `@click="save"`** —— 后者会把
 *  `MouseEvent` 当成第一个实参传进来，而它**是个真值对象** ⇒ `servers.map` 当场炸。
 *  （所以这里再加一层 `Array.isArray` 兜底：签名一旦被误用，宁可退回草稿也别发一个
 *  形状怪异的载荷。）
 */
async function save(servers = null, okText = '✅ 已保存，下一次问答即生效') {
  saving.value = true; msg.value = ''
  const list = Array.isArray(servers) ? servers : cfg.value.servers
  try {
    const r = await app.api('/api/v1/admin/mcp-ext', {
      method: 'PUT',
      body: {
        enabled: cfg.value.enabled === true,
        internal_host_allowlist: (cfg.value.allowText || '').split('\n').map(x => x.trim()).filter(Boolean),
        /* 🆕 `skills` 与 `tools` 同列：**必须整份回环**（2026-09-29 本屏拿回了编辑面）。
           `config_store.save_config` 的语义是**按键在不在**分岔：
           载荷**带** `skills` ⇒ 整体替换这个服务的能力包；**缺键** ⇒ 原样保留库里的
           （`config_store.py:734-759`）。
           🔴 两面都是坑，所以用**条件展开**，⛔ 不是无条件属性：
           · 写 `skills: []`（或 `s.skills || []`）= 把平台**全部能力包删掉**，
             而保存返回 200、提示是**绿的**；
           · 写 `skills: s.skills` 而 `s.skills === null`（这次**没读到**）⇒ 发的就是
             一个 `null`，后端按"带键"处理 ⇒ 同样是**静默清空**。
           ⇒ 判据只有一个：**读到了才带上**（`Array.isArray`）—— 读不到就走"缺键=保留"。
           ⚠️ 对称的坑在 `tools` 上更狠：那个键**没有**"缺键=保留"的保护 ⇒ 它必须继续整份发。 */
        /* 🔴 与上面 `skills` 同一条纪律：**按传输条件展开**，⛔ 不是无条件属性。
           后端 `validate` 对"填了另一侧的字段"是 400（stdio 条目带 `url`/`headers`
           ⇒ 整份配置保存失败）。所以：
           · stdio ⇒ 发 `command/args/cwd/env`，**不发** `url`/`headers`；
           · http  ⇒ 发 `url`/`headers`，**不发**那四个。
           ⚠️ `transport` 两边都要发（它决定后端读哪一组，缺键 = http）。 */
        servers: list.map(s => ({
          id: (s.id || '').trim(), enabled: s.enabled === true,
          transport: isStdio(s) ? 'stdio' : 'http', tools: toolsOf(s),
          ...(isStdio(s)
            ? { command: (s.command || '').trim(), args: splitLines(s.args),
                cwd: (s.cwd || '').trim(), env: envOf(s, false) }
            : { url: (s.url || '').trim(), headers: headersOf(s, false) }),
          ...(Array.isArray(s.skills) ? { skills: s.skills } : {}),
        })),
      },
    })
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
