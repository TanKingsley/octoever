import { defineStore } from 'pinia'
import { ref } from 'vue'

/*: 任务的**终态** —— 服务端 `agent/task_store.py` 那两个 `STATUS_*` 的镜像。
   🔴 只有这两个。`paused` / `waiting_human` **都还在生命周期里**（各有自己的出口：
   恢复 / 决定）—— 把它们当"完了"处理，界面就会把一条还能救回来的任务渲染成结束，
   而那条待决的高危调用会从此没有任何入口。 */
export const TASK_TERMINAL = ['completed', 'failed']
export function isTerminal(status) { return TASK_TERMINAL.includes(status) }

// B3：会话 = httpOnly cookie。前端**不读 localStorage 的 token、不注入 Authorization** ——
// 续期由服务端滑动 Set-Cookie 完成；请求带 `credentials:'include'`（同源 + 跨端口开发都携 cookie）。
// 与 frontend-extraction/src/stores/app.js 是同一份实现，逐字对齐以保持行为一致。

export const useAppStore = defineStore('app', () => {
  // 换屏用状态机：**没有真路由需求** —— 屏的清单与准入全在 `App.vue` 的 `tabs` 里
  // （唯一的真值），本文件只存「现在在哪一屏」。
  // 不需要 extraction 那套 `stores/hash.js`（它服务的是「系统设置」flyout 的深链）。
  // ⚠️ 初值只是占位：`App.vue` 那个 `watch(tabs, …, {immediate:true})` 会立刻按
  // **可显示的屏**纠正它（超管进未开通的空间时没有对话屏，写死 `'chat'` 会留一片空白）。
  const activeTab = ref('chat')

  // 🆕 对话里的内嵌研判图 →「研判图谱」页：把**同一个问题**带过去（只填不问，
  // 是否重跑由用户自己按「开始研判」决定 —— ⛔ 一换屏就自动花一次研判预算）。
  // 形状 `{question}`；`null` = 没有待接管的问题。**读取方取走即清**
  // （⛔ 留着：下次再进那一屏，旧问题又会冒出来）。
  const graphPrefill = ref(null)
  /* 🆕 串并案专题屏（批 1）：跨 tab 共享「本会话最近一次运行」的簇。
     🔴 结果图不落库 ⇒ 这屏的数据只在**本会话**里存在；进 tab 没跑过就是空态。
     `graphNodesById` 用来把簇里的节点 id 映回图上那个标签（没有就用 id 兜底）。 */
  const graphClusters = ref([])
  const graphClustersTruncated = ref(0)
  const graphNodesById = ref({})
  /* 🆕 资金链专题屏（批 3）：边含 `attrs` / `strength`（金额在 `strength.value`，单位见
     `strength.unit`）。🔴 与簇同命运：结果图不落库，只在**本会话**里活着。 */
  const graphEdges = ref([])
  const graphRunInfo = ref(null)      // { question, at } —— 空态判「跑没跑过」

  const toasts = ref([])
  const busy = ref(0)

  // ── 模块开关（① 商业分层）──────────────────────────────────────────────
  // 🔴 **缺键=开**（`!== false`），与后端 `features_of()` 同一条不变式：
  // 匿名（401）、接口失败、老租户 features 为空 —— 都必须**照常显示**。
  // 写成 `!feats.agent` 会把 fail-open 变成 fail-closed（§7.2）：
  // 接口一挂，整个模块就「未开通」了。
  const moduleOn = ref(true)

  // ── 工具集（后端按已开通模块动态装配的结果）─────────────────────────────
  // 两个屏共用：对话屏用它决定要不要挂「没有可用工具」的告警条，
  // 工具屏直接渲染它。**只拉一次**（模块开关在会话期间不会变）。
  // 🔴 **三态，和 `extCatalog` 那条纪律同源，⛔ 别把它塌成两态**：
  //   · `!toolsLoaded`        = 还没拉到 ⇒ 三处渲染「正在读取…」
  //   · `toolsLoaded && toolsFailed` = **请求失败** ⇒ 必须说"没读到"，**不许**说"没有"
  //   · `toolsLoaded && !toolsFailed && tools.length === 0` = **确实为空**
  //     ⇒ 这句才轮到服务端那句 `note`（`empty_toolset_reason`，五个出口都带话）
  // 🆕 2026-09-27：`toolsFailed` 是补上的第三态。此前失败走的是"把 `toolsNote` 清空
  // 然后照样置 `toolsLoaded = true`" ⇒ 界面落进第三态、读到的是硬编码兜底
  // 「该空间未开通「数据问答」模块。」—— **一个请求失败被说成"模块没开"**，
  // 而两处注释当时都已经写着「界面靠 `toolsLoaded` 区分」⇒ 注释承诺了、代码没做。
  const tools = ref([])
  const toolsNote = ref('')
  const toolsLoaded = ref(false)
  const toolsFailed = ref(false)

  // ── 可配置目录（工作台左栏「内部能力包」组）───────────────────────────────────
  // 🔴 **它与 `tools` 是两条口径，绝不能用其中一个代替另一个**：
  //   · `tools`        = 模型**这次能调什么**（后端装配时已滤掉停用的）
  //   · `builtinCatalog` = 平台**有什么、各自停没停**（**含已停用的**）
  // 拿 `tools` 画勾选框的失效形态是：停用一个 ⇒ 那行从界面上消失 ⇒
  // **再也没有勾回来的入口**，而用户以为"平台本来就没这个工具"。
  // 后端那两条口径的完整交代见 `agent/tools.py::configurable_builtins`。
  const builtinCatalog = ref([])

  // ── 外部能力包目录（工作台左栏「外部能力包」组）─────────────────────────
  // 🔴 与 `builtinCatalog` **同性质**（含已停用的、含平台侧装不上的），
  // 与 `tools` 是两条口径 —— 理由逐字同上。
  // 🔴 **三态，⛔ 一个都不能混**：
  //   · `null`        = **读不到 / 后端没下发**（非 admin、或后端版本旧）⇒ **整组不渲染**
  //   · `[]`          = 平台**确实一个包都没有** ⇒ 显示"平台还没有接入任何外部能力包"
  //   · 非空          = 逐行画
  // 混掉 `null` 与 `[]` 的症状是：非 admin 读到一句**假话**"平台还没有配置任何外部能力包"。
  const extCatalog = ref(null)
  // ⚠️ 「还没拉到」≠「确实一个都没有」—— 照 `toolsLoaded` 那条既有纪律。
  const extCatalogLoaded = ref(false)

  // ── 冷启动兜底：有限重读 ──────────────────────────────────────────────────
  // 🔴 发现缓存是**进程内存**（`mcp_ext/loader.py::_CACHE`，重启即空），而这一栏读的
  // 就是它 —— 冷缓存的第一次读给每个包挂上 `orphan_unknown`（界面：「远端清单未就绪
  // （要平台管理员在「外部工具」屏点一次检测）」），**而后端那轮后台发现实测 ~4s 才落地**
  // （`loadTools` 的 docstring 记着这个数）。症状是「重启后第一次进这一栏满屏中文提示，
  // 刷新一下又没了」—— 不是配置坏了，是**那份冷快照没人重读**：SPA 启动时那次
  // `loadTools` 已经踢了后台发现，但取回来的冷结果一直没人再取一次。
  //
  // 🔴 **这不是新发明，是同一族里的第三处**（⛔ 别各写一套）：
  //   ① `ToolsView.vue` 的 `onMounted` 重读 —— 那次是用户报「外部工具**依旧**没有显示」；
  //   ② `ToolsView.vue` 的 `!hasExternal`「**再给一次机会、且只给一次**（6s 后一次，⛔ 不是轮询）」；
  //   ③ 本条（左栏「外部能力包」）。
  // 🔄 **2026-10-05 后端也补了启动预热**（`main.py` → `mcp_ext/loader.py::prewarm`）。
  // 两条**互补**，⛔ 别因为有了后端那条就把这里删掉：预热把窗口挪到"还没人看"，这条治的是
  // "**撞上了也不留在屏上**"（重启后立刻打开那一栏仍可能撞上）。
  //
  // 🔴 **不许改成无限重读**：`orphan_unknown` 是**两义**的 —— 既可能是"冷、几秒后自愈"，
  // 也可能是"这个服务**每次发现都失败**"（`refresh()` 失败会把条目换成 `tools` 为空的
  // `_Entry(error=...)`，`usable()` 恒假）。第二种情形下无限重读就是**打服务端的死循环**。
  // 计数**只在整表干净时归零** ⇒ 一旦有服务是真坏的，重读最多发生在本次页面会话的头几次。
  // ⚠️ 判据只认 `orphan_unknown`：`orphan` / `tools_partial_orphan` 要 `remote_ready` 为真
  // 才发得出来（`_per_tool_blockers`），冷缓存下**一条都不会有** ⇒ 它们是真孤儿，不是冷。
  const EXT_REWARM_TRIES = 3
  const EXT_REWARM_DELAY_MS = 4000
  let extRewarmTimer = null
  let extRewarmTries = 0

  // ── 左栏的两组配置（知识库勾选 + 工具停用表）────────────────────────────
  // 🔴 **服务端才是唯一真值**：这里存的是"最近一次从服务端读到的值"，
  // 每个勾选动作都**乐观更新本地 + 防抖落库**（B5），失败时**回滚**（见 `saveAgentConfig`）。
  // ⚠️ `kbMax` 从**后端**下发（`GET /agent/config` 的 `kb_max`），⛔ 不在这里写死 5 ——
  // 两处写死的话，后端调上限时界面会继续在旧值上禁用未勾选项。
  // 🔴 `loaded` = **权威的那份（`GET /agent/config`）读到过没有** —— ⛔ 不是"界面用没用上"，
  // 也不是"脏"。`bootstrap` 的兜底播种靠它决定该不该拿一份较旧的目录快照去覆盖
  // （见 `bootstrap` 里那段：不播的话，已停用的工具会被画成已勾选）。
  // ⚠️ 初值 `false` 是**声明的一部分、不是可省的字面量**：它把"还没读过"这件事写出来，
  // 读的人才知道这个键存在以及为什么 `false` 是安全的初值（= 允许播种）。
  // ⚠️ `disabledSkills` 的**初值 `[]` 是必须的**（⛔ 不是可有可无的占位）：
  // `loadAgentConfig` 是**整体替换**（`agentCfg.value = {...}`），漏了这个键那里
  // 就会把它写成 `undefined` ⇒ `toggleExtSkill` 里 `new Set(undefined)` **当场抛**
  // （"undefined is not iterable"），而症状看着像"外部那组点一下就白屏"。
  // 🆕 记忆轮数（分组 4）。**四个键都要有初值，理由同一个 `disabledSkills`**：
  // `loadAgentConfig` 是整体替换 ⇒ 漏键就是 `undefined` ⇒ 滑块 `:max="undefined"`
  // 会退化成浏览器默认的 100，而用户拖出来的数字随便就超了后端的 0~30 上限（400）。
  // ⚠️ `contextTurnsDefault = true` 是**声明**（不是占位）：它说"这个空间没配过轮数"，
  // 与"配过且恰好等于平台默认值"是两件事（后端用 `context_turns_is_default` 区分），
  // 界面上靠它决定要不要标「跟随平台默认」。
  // 🆕 `totalTimeoutS`（整轮总预算，秒）初值**必须是 `0`**，而 `0` 是**三态里的第三态**：
  // 「还没读到」，⛔ 不是"0 秒预算"。判据是 `> 0` 才认（见 ChatView 的 `budgetSec`）——
  // 于是配置没读到时**页脚那句整段不出现**（宁可不说，不说错），而中止定时器另走兜底。
  // ⛔ 别把服务端那个数（当时是 240，2026-09-28 起是 300）抄到这里当默认值：
  // 那就又变成"前端自己存了一份数字"，而这一条要修的正是
  // 「界面上的数字与真正执行它的配置对不上」。
  // 🆕 两个预算（分组 6 ·「预算」）。**七个键都要有初值，理由同一个 `disabledSkills`**：
  // `loadAgentConfig` 是整体替换 ⇒ 漏键就是 `undefined` ⇒ 滑块 `:max="undefined"`
  // 退化成浏览器默认的 100，而用户拖出来的轮次随便就超了后端 1~30 的上限（400）。
  // ⚠️ `maxItersMin` 与 `totalTimeoutSMin/Max` **一律由后端下发**（与 `kbMax` /
  // `contextTurnsMin/Max` 同一条理由：写死的话后端改范围时滑块会继续夹在旧范围上，
  // 表现是"我明明能拖到 8，第 5 格就拖不动了"）。
  // ⚠️ 两个 `*Default` 是**声明**（不是占位）：它说"这个空间没配过这一项"，
  // 与"配过且恰好等于平台默认值"是两件事（后端用 `*_is_default` 区分）。
  // 🔴 **前端不复制"预算撑不下轮次"那条算式**（后端 `budget_mismatch` 是唯一权威）：
  // 复制一份就是第二份真值，而两份漂移的形态恰恰是"界面说能存、服务端 400"。
  // 不自洽时服务端会回一句带算式的人话，由 `_flushAgentConfig` 的失败分支弹出来。
  const agentCfg = ref({ kbIds: [], kbMax: 5, disabledTools: [], disabledSkills: [],
                         contextTurns: 0, contextTurnsDefault: true,
                         contextTurnsMin: 0, contextTurnsMax: 30,
                         totalTimeoutS: 0, totalTimeoutSDefault: true,
                         totalTimeoutSMin: 30, totalTimeoutSMax: 1200,
                         maxIters: 0, maxItersDefault: true,
                         maxItersMin: 1, maxItersMax: 30,
                         // 🆕 输入上限（批 9 · 分组 6 的**第三个**旋钮）。**四个键都要有初值**，
                         // 理由同一个 `disabledSkills`：`loadAgentConfig` 是整体替换 ⇒ 漏键就是
                         // `undefined` ⇒ 滑块 `:max="undefined"` 会退化成浏览器默认的 100，
                         // 而这个旋钮的真实范围是 16000~1000000（退化得尤其离谱）。
                         // ⚠️ 初值只是"读到之前别炸"的占位，**权威永远是后端下发的那四个数**
                         // （与 `maxItersMin/Max` 同一条理由）。
                         contextInputMax: 0, contextInputMaxDefault: true,
                         contextInputMaxMin: 0, contextInputMaxMax: 0,
                         // 🆕 S3′ **统一技能目录**（分组 7；原先是 `scenarios` + `flow` 两块）。
                         // **目录整体**来自后端，前端只搬。
                         // 🔴 初值必须是**空目录而不是 `null`**：面板那一组的门是
                         // `app.agentCfg.loaded`（与其余六组同一道），不是"目录在不在" ——
                         // 用 `null` 会让"还没读到"与"读到了但一条技能都没有"长得一样，
                         // 而那正是本仓反复记的那条（「为空必须给原因」）。
                         // `skillIds` = 本空间**存着**的（白名单过滤后；方案那批 + 流程那条）；
                         // `items` = 注册表里**每一条**（含没启用的）+ `drive_mode` + 为什么用不了。
                         // 🔴 合并**只到"一块列表"为止**：两种模式在界面上的**控件仍然不同**
                         // （方案=复选框 / 流程=单选），理由见 `AgentConfigPanel.vue` 本组头注释。
                         // 🔴 这里的两个上限是**载荷到位前的回落值**，必须与服务端那个数一致
                         // （`prompt.MAX_SCENARIO_IDS` = 3 / `card.MAX_UPLOADED_IDS` = **5**，
                         // 2026-10-05 上传那份从 3 抬到 5）—— 两边不等时的症状是"配置还没读到
                         // 的那几百毫秒里，勾选框按错的上限禁用/放行"，而它**自己会恢复**，
                         // 所以永远没人报它。⚠️ 真正的读路在下面 `loadAgentConfig`（读 snake 键）。
                         skills: { skillIds: [], unknownIds: [], maxIds: 3,
                                   maxUploadedIds: 5, items: [] },
                         loaded: false })
  const kbList = ref([])
  const kbLoaded = ref(false)

  // ── 系统提示词（分组 1）───────────────────────────────────────────────
  // 🔴 **三态，⛔ 一个都不能混**（与 `extCatalog` 那条同款纪律，这里更险）：
  //   · `loaded=false`          = **还没读到**（正在读 / 读失败）⇒ 显示"正在读取…"，
  //                               ⛔ **绝不能画一个空白框**
  //   · `loaded=true` + 空文本   = 服务端确实回了一段空提示词（不该发生：`PUT` 拒空）；
  //                               ⛔ 也别画成"读取中"
  //   · `loaded=true` + 有文本   = 正常
  // 合成一句的症状：接口慢半秒 / 401 时，用户读到的是"我这个空间的提示词是空的" ——
  // 那是个**假结论**，而他下一步的动作（重新写一份）会把真正的提示词覆盖掉。
  // ⚠️ `versions` 里每项是**被替换掉的旧值**（不是当前值），回滚按钮写回的是它。
  const agentPrompt = ref({ loaded: false, failed: false, tplId: '',
                            systemPrompt: '', defaultSystemPrompt: '', isSeedPrompt: true,
                            versions: [], maxVersions: 50 })
  /** 提示词保存 / 回滚的**进行态**（弹窗里的按钮靠它禁用，防连点两次写两行历史）。
   *  ⚠️ 与 `cfgSave` **刻意分开**：那盏灯长在 Header 上、报的是左栏「自动保存」，
   *  而提示词是**手动保存**（弹窗里点确定）—— 两条路径共用一个灯，会出现
   *  "弹窗里正在保存、Header 上却什么都没变"这种读不懂的状态。 */
  const promptSave = ref('idle')

  /*: 上一次 `saveAgentConfig` 的防抖计时器 + 待发的合并补丁 + 请求序号。
     🔴 `_pending` 必须**累积合并**：800ms 内先勾一个工具、再勾一个库，两次调用带的是
     **不同的键** —— 只留最后一次的话，前一个键的修改**静默丢失**
     （用户看到勾上了、刷新就没了）。`{..._pending, ...patch}` 就是为这一句。
     ⚠️ 这三个**故意声明在 `loadAgentConfig` 之前**：那个函数要读它们来避开
     「回读盖掉未落库修改」的时序问题（见它的守卫），写在后面虽然运行时也不会错
     （store 的 setup 会整个跑完才有人调它），但读的人得先往下翻两百行才看得到定义。 */
  let _cfgTimer = null
  let _pending = null
  let _cfgSeq = 0
  /*: 内容 CAS 的基线 —— **上一次从服务端读到的两张停用表**（`loadAgentConfig` 里刷新）。
     🔴 只在**本次真会写**的那个子键上带它（见 `_flushAgentConfig`）：带上别的键会拦住
     一次本来碰不到它的写入（比如只改知识库的保存被停用表的并发改动卡住）。
     ⚠️ 成功后必须把它推进到**刚发出去的那份**，否则紧接着的第二次保存会拿着上一次的
     基线 ⇒ **自己把自己判成冲突**（连点两下，第二下必 409）。 */
  let _mcpBaseline = null
  // 🔴 由**服务端**判，不在前端镜像角色表（同 `App.can()` 那条教训）。
  // 用途：侧栏「外部工具」那一项渲不渲染（= 那**一整个平台配置屏**的开关）。
  //
  // 🔴🔴 它来自 `GET /api/v1/auth/me`，**不是** `/agent/tools` —— 这一点是刻意的，
  // 别为了"就近"挪回去。外部工具是**平台级**配置，跟「智能调度」开不开通无关；
  // 而 `/api/v1/agent/*` 整个挂着 `require_module("agent")`，模块一关整片 403 ⇒
  // 旗标在**最需要它的场景**（超管进未开通的空间）恰恰取不到。
  // 这也是 `docs/archive/mcp-client-design.md` D25 那个错误的**同一个形状**：
  // 把"决定界面显不显示的开关"留在了比界面更先生效的闸门后面。
  const canConfigureExternal = ref(false)

  /* 🗑️ `pendingNewSkill` **已删**（2026-09-29 能力包管理面搬回「外部工具」屏）。
     它曾是 A2 那次搬家的跨屏通道：外部工具屏的裸工具行把「服务 + 裸工具」交给
     「可用能力」屏去开新建弹窗（两屏是 `v-if` 挂载，谁也读不到对方的局部状态，
     所以必须借道 store）。
     🔴 现在**本屏自己就是目的地**（表单就在当前屏打开）⇒ 这条通道一天都不用存在了。
     ⛔ 别把它当成"以后可以再跨屏跳"的钩子加回来：留着它，下一个人会以为它是接线好的
     —— 而判据（`checks/step5_struct_check.js` ⑤ 与 ①）现在是**反向**的：
     这一屏与 ExtView 都必须**不出现**这个键。 */

  // ── 当前用户身份（`role` + `level`）────────────────────────────────────
  // 用途只有一个：工作台左栏「Agent 配置」这道门要按**设计稿 B8**（`admin`+，level ≥ 100）
  // 判，而 B8 比 `canConfigureExternal`（超管专属）**更宽** —— 两个旗标不能互相顶替。
  //
  // 🟢 **零后端改动**：`GET /auth/me` 早就一并下发 `role` / `level` / 整张 `PERMISSIONS`
  // （见 `utils/permissions.py:92-97` 的注释），此前只是前端没接。
  // 🔴 阈值**写 100，不写角色名** —— 与后端 `PERMISSIONS` 的级别口径同源，
  // 这样「新增一个介于 admin 与 analyst 之间的档位」不会静默错判（同 `App.can()` 的教训）。
  //
  // 🔴 **取不到一律按 `level = 0`**（= 谁都不是）—— **刻意不跟着 `features` fail-open**。
  // 理由与下面 `can_configure_external_tools` 逐字相同：模块开不开是「读不到 ≠ 没开通」，
  // 而这两个键决定的是**配置面要不要渲染**。真配得动的人刷新一次就回来了；
  // 反过来给一个身份未确认的会话摆出配置面，才是真的错。
  const role = ref('')
  const level = ref(0)

  /* ── 🆕 2026-10-05：**本空间叫什么** ────────────────────────────────────
     用途只有一处：左栏题头那枚药丸（原来恒显示字面量「本空间」）。
     🔴 **零后端改动**：`GET /auth/me` 早就一并下发 `tenant_id` 与
     `tenant_info: [{id, name}]`（`utils/permissions.py::get_user_info`），此前只是前端没接。

     🔴 名字**在这里解析、⛔ 不在组件里**：同一个 `tenant_info` 门户那边也读
     （`static/js/app.js::tenantName`），两处各解一遍必然漂 —— 而这两个 SPA 显示的
     是**同一个东西**。口径逐字照搬门户：`default` ⇒ 「默认空间」· 有名字用名字 ·
     ⛔ 名字读不到时才回落到 id。
     ⚠️ 回落到 id 而不是空串：空串会渲染成一枚**空白药丸**（看着像加载中/坏了），
     而 id 至少是**真的**（它就是这个空间的主键）。 */
  const tenantId = ref('')
  const tenantName = ref('')

  /* 🆕 2026-10-07：当前登录名。用途只有一处 —— 给下面「文件」角标的**已读水位**
     拼 localStorage 键（`{空间}.{用户}`）。⛔ 别拿 `role` 代替：`role` 是**角色**
     （`analyst` 可以有一百个人），拿它当键 = 同一个浏览器上两个分析师共用一份水位，
     其中一个人导出之后另一个人看见一个**说不清来历**的角标。 */
  const username = ref('')

  /* ── 🆕 2026-10-07：「文件」那一项上的**未读角标** ─────────────────────────
     用户原话：「既然导出了文件，是不是左边栏的文件 tab 页要有个标识，这样用户
     清楚知道出现在了哪里」。⇒ 模型导出之后，用户正看着对话屏，而文件落在
     **另一屏**（侧栏「文件」）里，此前**没有任何信号**。

     🔴 **"未读"的判据是"比水位新的文件"，⛔ 不是前端自己数的数**：
     前者对着**服务端的真值**（每一次文件列表刷新都能自愈），后者是个只会走偏的
     计数器（导出失败 +1、后台任务 +0、换设备不同步，三处都静默）。
     ⇒ 水位 = 上次进「文件」屏时看到的**最新一份的 `created_at`**。

     ⚠️ **水位存 localStorage，这是本仓少有的"观感状态落前端"**，理由是：
     它记的是「**这个人在这台设备上看到过没有**」—— 这本来就只存在于本地
     （同"滚动位置"）。丢了的后果是**角标又冒出来**（轻微），⛔ 不是"文件丢了"。
     ⇒ 与业务数据那条"真值只有一个"的纪律**不冲突**：它不是业务数据。

     ⚠️ 键里必须带 `tenantId` + `username`：不带的话换个人登录，看到的是**别人**的水位
     （表现是"我刚进来就显示有 3 份没看过"或"我明明没看过却是 0"），而两边都像是 bug。 */
  const filesUnread = ref(0)

  function _filesSeenKey() {
    return `agent.filesSeen.${tenantId.value || '?'}.${username.value || '?'}`
  }

  /** 上次进「文件」屏时看到的最新一份的时间串（`''` = 从没看过）。 */
  function _filesSeenWatermark() {
    try { return localStorage.getItem(_filesSeenKey()) || '' } catch (e) { return '' }
  }

  /** 数一份列表里**比水位新**的有几份。
   *
   *  ⚠️ 比的是**服务端给的 `created_at` 串**（`YYYY-MM-DD HH:MM:SS.ffffff`），
   *  ⛔ **不是**"现在的时间"：客户端时钟可能偏，而且"导出发生在几秒前"这件事
   *  只有服务端的时间戳说了才算。
   *  ⚠️ 水位为空（从没看过）时**返回 0 而不是全部** —— 把"没记录"当成"全都新的"，
   *  第一次打开这一屏的人会看到一个巨大的数字，而那是**假的**（他没有没见过它们，
   *  他只是刚用上这个功能）。 */
  function _countUnread(rows) {
    const wm = _filesSeenWatermark()
    if (!wm) return 0
    return (rows || []).filter(r => String(r.created_at || '') > wm).length
  }

  /** 把水位推到这份列表里**最新的那一刻**（= 「我现在看到的就是全部了」）。 */
  function _pushWatermark(rows) {
    const newest = (rows || []).reduce(
      (a, r) => { const t = String(r.created_at || ''); return t > a ? t : a }, '')
    if (!newest) return
    // ⚠️ `localStorage` 在**隐私模式 / 禁用 cookie** 下会**抛**（不是返回 null）⇒
    //    不包住的话，一次进「文件」屏就是整个 `load()` 断在这儿（白屏）。
    //    包住之后的表现是"角标每次都重新出现"—— 功能降级，但屏照常可用。
    try { localStorage.setItem(_filesSeenKey(), newest) } catch (e) { /* 降级：不记住 */ }
  }

  /** 这份列表里**比水位新**的那几份的 id（`FilesView` 据此打「新」标记）。
   *
   *  🔴 必须在 `markFilesSeen()` **之前**调 —— 那个函数会把水位推到最新，
   *  之后这份名单就永远是空的了。顺序反了的表现是「点击角标进去，一份都没标出来」。
   *  ⛔ 不用 `_countUnread(rows)` 替代：那是**数**，这里要的是**哪几份**。 */
  function newFileIds(rows) {
    const wm = _filesSeenWatermark()
    if (!wm) return []
    return (rows || []).filter(r => String(r.created_at || '') > wm).map(r => r.id)
  }

  /** 对着**服务端**重算未读数。
   *
   *  `seed` = 还没有水位时，**把当前最新的那一份设为水位**（只在冷启动那一次传 `true`）。
   *
   *  🔴 为什么必须有一个 seeding 时刻：没有水位时若判成"全是新的"，第一次用的人
   *  会看到一个几十的角标（假的，那些文件他早就见过）；若判成"全不是新的"，
   *  那**第一次导出永远不冒角标**（水位要等他手动进一次「文件」屏才建起来）。
   *  ⇒ 建水位的唯一正确时刻 = **冷启动**（那一刻列表里的一切，他确实都见过了）。
   *
   *  🔴 **读失败保持原值**（⛔ 不清零）：同 `ChatView::refreshAtts` 那条推理 ——
   *  服务端抖一下就把角标抹掉，用户会以为"没有新文件"，而其实只是没读到。 */
  async function syncFilesUnread({ seed = false } = {}) {
    if (!moduleOn.value) return
    try {
      const d = await listMyFiles()
      if (!d || !d.ok) return
      const rows = d.attachments || []
      if (!_filesSeenWatermark()) {
        if (seed) _pushWatermark(rows)
        filesUnread.value = 0
        return
      }
      filesUnread.value = _countUnread(rows)
    } catch (e) { /* 保持原值 */ }
  }

  /** 进「文件」屏时调：把水位推到最新 ⇒ 角标清零。`newIds` 要在调它**之前**取。 */
  function markFilesSeen(rows) {
    _pushWatermark(rows)
    filesUnread.value = 0
  }

  /** 模型刚**成功**导出了一份文件（对话屏收到 `file_export` 的结果时调）。
   *  ⚠️ 只在这一种结果上调 —— 导出失败 / 存盘失败**都没有文件落地**，
   *  那时冒角标就是让用户去找一份**不存在**的文件。
   *  🔴 重算走的是服务端那份列表（`syncFilesUnread`），⛔ 不是本地 `+1`。 */
  async function noteExported() {
    await syncFilesUnread()
  }

  // ── 工作台左栏的自动保存状态（B5 防抖自动保存 / B9 两态灯）──────────────
  // `'idle' | 'saving' | 'error'` —— **三态，不是布尔**。
  // 🔴 `idle` 时 Header 的灯**整个不渲染**（见 App.vue 那段）：删掉手动保存后，
  // "有未持久化修改"这个状态几乎不存在（改完 800ms 就落库了），所以这盏灯报的
  // **不是"脏"**，而是**保存这件事本身的进行态** —— 常驻一个灰灯只会让人去猜它为什么灰。
  // ✅ 它现在**有写入方了**：`saveAgentConfig`（左栏的两组配置，施工步 2/步 3）。
  // ⚠️ 「脏标记」**仍然是刻意不做的**：一个"改了还没保存"的红点在本设计里没有意义
  // （没有手动保存按钮可点，改完 800ms 就落了）。
  const cfgSave = ref('idle')

  // ── 会话线程（D1：每人一条「当前线程」）───────────────────────────────
  // 🔴 服务端才是**唯一真值**：这里只存「我接着哪条线程说话」。
  // 轮次本身不进 store —— ChatView 用 v-if 挂载，切到「可用能力」再切回来会**卸载重建**，
  // 每次挂载都从 `GET /agent/conversation` 重新还原，比在 store 里维护一份易失副本更不容易漂。
  // 空串 = 前端还没定线程 ⇒ 下次 run 让服务端懒建（`conversation_id: null`）。
  const conversationId = ref('')

  function t(msg, ty = 'success') {
    toasts.value.push({ msg, ty })
    setTimeout(() => toasts.value.shift(), 3000)
  }

  /** 🔴 401 只有一个口径，**只有这一份实现**：清掉本地缓存 + 送回登录页。
      抽出来是因为本模块有**一处不走 `api()`** 的请求 —— `ChatView` 的
      `/agent/run`（`fetch` + `ReadableStream` 读 SSE，`api()` 那层读不了流）。
      分开写两份的代价：那一处会**静默失效**（停在页面上读一句 HTTP 401，
      而同一屏点「新对话」却会跳登录 —— 同屏两种行为）。
      ⚠️ 清 `localStorage` 会连带清掉观测栏那个偏好（`oe_agent_trace_open`）——
      接受（沿用门户的做法），⛔ 别为了保住一个开关把整条会话过期路径绕开。 */
  function forceLogin() { localStorage.clear(); window.location.href = '/login' }

  /** 把服务端的错误 `detail` 变成**人能读的一句**。
   *  🔴 `detail` 有三种形状：字符串（400/404）、数组（Pydantic 422：`[{loc,msg,type}]`）、
   *  对象。直接塞进 `new Error(detail)` 时数组会变成 `[object Object]` ——
   *  用户看到的是一句谁也读不懂的错，等同于"点下去没反应"。 */
  function humanDetail(detail) {
    if (!detail) return ''
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      const bits = detail.map((x) => {
        if (!x) return ''
        if (typeof x === 'string') return x
        const loc = Array.isArray(x.loc) ? x.loc.slice(1).join('.') : ''
        return [loc, x.msg || x.message || ''].filter(Boolean).join(' ')
      }).filter(Boolean)
      return bits.join('；') || JSON.stringify(detail)
    }
    if (typeof detail === 'object') {
      return detail.msg || detail.message || JSON.stringify(detail)
    }
    return String(detail)
  }

  async function api(url, opts = {}) {
    let timer = null
    if (!opts._silent) { timer = setTimeout(() => { busy.value++ }, 200) }
    try {
      const h = opts.headers || {}
      if (opts.body && typeof opts.body === 'object' && !(opts.body instanceof FormData)) {
        h['Content-Type'] = 'application/json'
        opts.body = JSON.stringify(opts.body)
      }
      const r = await fetch(url, { ...opts, headers: h, credentials: 'include' })
      if (r.status === 401) { forceLogin(); throw new Error('Unauthorized') }
      if (!r.ok) {
        let detail = ''
        try { const ej = await r.json(); detail = ej.detail || ej.error || ej.message || '' } catch (e) {}
        /* 🔴 422 的 `detail` 是**数组**（Pydantic），404/400 是字符串。直接塞进
           `new Error(detail)` ⇒ 屏上只剩一句 `[object Object]`（这不是"没报错"，
           是**报了一个谁也读不懂的错**）—— 「另存副本按了没反应」就是这么来的。 */
        detail = humanDetail(detail)
        const err = new Error(detail || `HTTP ${r.status}`); err.status = r.status; throw err
      }
      return r
    } finally {
      if (timer) { clearTimeout(timer); timer = null }
      if (!opts._silent && busy.value > 0) busy.value--
    }
  }

  /** 探一次能力：模块开关 + 平台配置权 + 工具集。**失败一律保持「开」**（读不到 ≠ 没开通）。 */
  async function bootstrap() {
    // 🔴 `canConfigureExternal` 必须在这里赋值 —— **在下面那句早退之前**。
    // 它俩同出一个响应体，但一个走 `features`（缺键=开），一个走顶层键（缺键=关）：
    // 模块关掉时正是**只有它还需要被读出来**的场景（超管要在未开通的空间里配外部工具）。
    // 曾经它挂在 `/agent/tools` 上、赋值在早退之后 ⇒ 那一屏在最需要它的场景里永远是空的。
    try {
      const r = await api('/api/v1/auth/me', { _silent: true })
      if (r && r.ok) {
        const d = await r.json()
        moduleOn.value = (d.features || {}).agent !== false
        canConfigureExternal.value = d.can_configure_external_tools === true
        // 同一次响应、同一个赋值点：三个键要么一起拿到，要么一起保持默认。
        role.value = d.role || ''
        level.value = typeof d.level === 'number' ? d.level : 0
        // 🆕 同一次响应、同一个赋值点：本空间的身份。
        // 🔴 名字从 `tenant_info` 里**按 id 找**（⛔ 不取 `tenant_info[0].name`）：
        // `tenant_info` 下发的是**这个用户能进的每一个空间**（`tenant_ids`），
        // 取第 0 个 = 显示**别人**的空间名 —— 而那看上去完全正常。
        tenantId.value = d.tenant_id || ''
        const _ti = Array.isArray(d.tenant_info) ? d.tenant_info : []
        const _hit = _ti.find(x => x && x.id === tenantId.value)
        tenantName.value = (_hit && _hit.name) ? String(_hit.name) : ''
        // 🆕 2026-10-07：同上，本空间**这个人**是谁 —— 「文件」角标的水位键要用它。
        // ⚠️ 拼接顺序**不能颠倒**：上面的 `tenantId` 必须已经落值（键是
        // `agent.filesSeen.{空间}.{用户}`，空间那段在拼键时才读，见 `_filesSeenKey`）。
        username.value = d.username || ''
      }
    } catch (e) { /* 保持 true / false */ }

    /* 🆕 2026-10-07：**冷启动建「文件」角标的水位**（`seed` 的唯一调用点）。
       🔴 必须排在身份那次 `await` **之后** —— 键是 `{空间}.{用户}` 拼的，
       抢在前面跑就会拿着**空身份**去读写一个 `?.?` 的桶（读到的永远是"没看过"）。
       ⚠️ `await` 它（不是 fire-and-forget）：`moduleOn` 与 `username` 都是刚拿到的，
       而这一趟本身只读一次小表；抢跑省下的那点时间换不来任何东西。 */
    /* 🆕 2026-11-07：这两步**互不依赖**（前者读「文件」角标的本地水位、后者读工具目录），
       串行 await 等于白等一个来回。两处都在上面那次 `await` 之后起跑 —— 身份已经落值，
       抢跑的顾虑不存在（见上面那段注释）。 */
    await Promise.all([syncFilesUnread({ seed: true }), loadTools()])
  }

  /** 冷启动兜底：左栏还挂着「远端清单未就绪」⇒ 过几秒重读一次（**有限次**）。
   *
   *  形状与理由见上面 `EXT_REWARM_TRIES` 那段。这里只做三件事：**去重**（已排了就不再排）、
   *  **限次**（用完不再排）、**计数**（排一次就加一；归零由 `loadTools` 在整表干净时做）。
   */
  function scheduleExtRewarm() {
    if (extRewarmTimer !== null || extRewarmTries >= EXT_REWARM_TRIES) return
    extRewarmTries += 1
    extRewarmTimer = setTimeout(() => {
      extRewarmTimer = null
      loadTools()
    }, EXT_REWARM_DELAY_MS)
  }

  /** 读一次工具清单（`GET /agent/tools`）。**可重复调** —— 所以它必须有名字、有出口。
   *
   *  🔴 为什么不能继续内联在 `bootstrap` 里（2026-09-29 用户报障「外部工具**依旧**没有
   *  显示在可用能力的列表当中」）：后端的发现缓存是**进程内存 + TTL**，
   *  冷缓存的第一次读返回的是「一个外部工具都没有」—— 同一刻它才在后台排一次刷新
   *  （`mcp_ext/loader.py::_kick_refresh`，实测 ~4s 才落地，**第二问**才有）。
   *  这是后端**刻意的取舍**（那边头部写着：不做出站预热，好让启动永不外呼）。
   *  而"每次开页面只读一次"意味着**那一次冷的结果会被一直摆到用户手动刷新整页**。
   *  ⇒ 「可用能力」屏每次进入时重读一次（`ToolsView.vue` 的 `onMounted`；那一屏就是
   *  这份清单的宿主，它的数据只属于它）。
   *
   *  ⚠️ 幂等：判失败的 `toolsFailed` / 「读完了」的 `toolsLoaded` 都在本函数里归一
   *  （三态由这两个 ref 一起说，见上面那段），重读不会是第二套口径。
   */
  async function loadTools() {
    if (!moduleOn.value) return

    try {
      const r = await api('/api/v1/agent/tools', { _silent: true })
      const d = await r.json()
      tools.value = d.tools || []
      toolsNote.value = d.note || ''
      builtinCatalog.value = d.configurable || []
      // 🔴 **`|| null` 而不是 `|| []`**（`d.configurable_external` 非 admin 时是
      // 后端**显式**回的 `null`）—— 写成 `|| []` 就把"你看不到这份目录"
      // 和"平台一个包都没有"合并了，非 admin 会读到一句假话。
      // ⚠️ 老后端（没有这个键）⇒ `undefined` ⇒ 也回落 `null` = 整组不渲染。
      extCatalog.value = d.configurable_external ?? null
      // 走到了这里 ⇒ 这次读是成功的（三态里的第三态才允许渲染"没有工具"）。
      toolsFailed.value = false
      // 🔴 只有**读到过这份目录**才允许播种（见下面那段）。⛔ 别把它挪到 `catch` 外面
      // —— 那次请求失败时它还是 `false`，正好挡住"用空的目录把停用态抹掉"。
      extCatalogLoaded.value = true
      // 🔴 冷启动兜底（形状与理由见上面 `EXT_REWARM_TRIES` 那段）：还挂着
      // 「远端清单未就绪」就排一次有限重读；**整表干净才把计数归零**。
      // ⚠️ 放在 `try` 里、且在播种**之后** —— 重读只是把这个函数再跑一遍，
      // 播种那两条各自有 `loaded` 守卫，不会用新快照盖掉用户刚落的修改。
      if (extCatalog.value
          && extCatalog.value.some(x => (x.blocked_by || []).includes('orphan_unknown'))) {
        scheduleExtRewarm()
      } else {
        extRewarmTries = 0
      }
      // 🔴 **同一条兜底播种，理由逐字相同**：不播的话，已被本空间停用的外部包
      // 会被画成**已勾选**，用户一点就把它启用回来了，而他以为自己在"确认"。
      // ⚠️ 与 `disabledTools` 分开两个判断：`disabledTools` 有 `builtinCatalog` 兜底，
      // 而外部的播种**必须** `extCatalogLoaded` 为真（否则拿一份空表盖掉真值）。
      if (!agentCfg.value.loaded && extCatalog.value) {
        agentCfg.value.disabledSkills = extCatalog.value
          .filter(x => x.space_disabled).map(x => x.key)
      }
      // 🔴 **兜底播种**（不是"两份真值"）：权威的那一份在 `GET /agent/config`
      // （它同时带 `kb_max`），但那条路径可能失败而这条成功了。这时若什么都不播种，
      // 左栏会把**每一个已被停用的工具画成已勾选** —— 用户一点就把它启用回来了，
      // 而他以为自己在"确认"。
      // ⚠️ 只在**权威的那份还没读到过**时播（`agentCfg.loaded`）—— 否则会用
      // 一个较旧的服务端快照盖掉用户刚刚落库的修改。
      if (!agentCfg.value.loaded) {
        agentCfg.value.disabledTools = builtinCatalog.value
          .filter(x => x.disabled).map(x => x.name)
      }
    } catch (e) {
      // 工具清单拉不到**不等于**没有工具：不动 tools（保持空），也不编造原因。
      // 🔴 区分「还没拉到 / 没读到 / 确实为空」三态的是 `toolsLoaded` + `toolsFailed`
      // 这一对（见上面 ref 那段）—— ⛔ 别把 `toolsFailed` 去掉后只留 `toolsLoaded`：
      // 那样失败与"确实为空"又合流，界面就会把网络错说成"模块没开通"。
      toolsNote.value = ''
      toolsFailed.value = true
    }
    // ⚠️ 失败也置 `true`：它答的是"这一次读**结束了**"，不是"读成功了"
    // —— 否则那三处 `!toolsLoaded` 的「正在读取…」会在失败后**永远转下去**。
    toolsLoaded.value = true
  }

  /** 读左栏的**三组**配置（**权威的一份**）。失败**不动**现值 —— 见 `bootstrap` 里的兜底播种。
   *
   * 🔴 **有未落库的修改在飞时直接放弃这次回读。** 这条守卫不是洁癖：面板是
   * `v-if` 挂载的（收起再展开会**销毁重建**），重建时的 `onMounted` 会调到这里。
   * 若用户刚勾完一个工具就收起了面板，800ms 防抖还没到点 ⇒ 服务端此刻还是旧值 ⇒
   * 回读会用旧值盖掉刚勾上的那一个。而防抖到点后 PUT 仍会按**捕获的 body** 落库，
   * 于是**界面与服务端相反** —— 且这个错会一直摆到下次刷新。
   */
  /* 🆕 2026-11-07：**在途去重**。两处挂载点会同时要这份配置 —— `ChatView.onMounted`
     （页脚那句"单轮最长 N 分钟"，非 admin 也走）与 `AgentConfigPanel.onMounted`
     （左栏一展开）—— 它们都在同一个 tick 里起跑，上面那道 `_pending` 闸门**拦不住**
     （那个是"有 PUT 在飞"）。两个 GET 打同一份配置本身无害，但 `loadAgentConfig` 会
     **整体替换** `agentCfg`，后回来的那份若比先回来的旧（两个请求乱序），界面上刚读到的
     数字会被顶回去，而两次都"成功"，没有一处会报错。
     ⇒ 第二次直接拿第一次的 Promise，不另发请求。 */
  let _cfgGet = null
  async function loadAgentConfig() {
    if (_pending || _cfgTimer) return
    if (_cfgGet) return _cfgGet
    /* ⚠️ 体**必须留在本函数里**（用 IIFE 包一层，⛔ 别抽成另一个具名函数）：
       `step2b_struct_check.js:770` 是**按函数名取体**再逐条 grep 读数纪律的
       （`disabledSkills` / `skills` 顶层键逐个翻译成驼峰 …）—— 抽走的话那 4 条当场红，
       而红的原因看起来是"读数纪律没了"，实际只是它们搬了位置。 */
    _cfgGet = (async () => {
    try {
      const r = await api('/api/v1/agent/config', { _silent: true })
      const d = await r.json()
      // 🔴 内容 CAS 的基线：与 `agentCfg.value` **同一次读**刷新 —— 分两次读的话
      // 基线可能与界面不同源，于是"我明明刚回读过"却依然被 409 拦住。
      // ⛔ 别在这里只记其中一张表：另一个键就是下一次被静默覆盖的那个。
      _mcpBaseline = { disabled_tools: d.disabled_tools || [],
                       disabled_skills: d.disabled_skills || [] }
      agentCfg.value = {
        kbIds: d.kb_ids || [],
        // ⚠️ 上限**从后端下发**，⛔ 不写死 5：两处写死的话，后端调上限时前端会继续
        // 在旧值上禁用未勾选项（表现是"我明明能选 10 个，第 6 个点不动"）。
        kbMax: typeof d.kb_max === 'number' ? d.kb_max : agentCfg.value.kbMax,
        disabledTools: d.disabled_tools || [],
        // 🔴 这个键是**回滚的唯一来源**（`_flushAgentConfig` 的 catch 里调回本函数）：
        // `agentCfg.value` 是**整体替换** ⇒ 漏这一行的话，回滚会把 `disabledSkills`
        // 写成 `undefined`，而下一步点勾 `new Set(undefined)` 当场抛。
        disabledSkills: d.disabled_skills || [],
        // 🆕 记忆轮数。🔴 **服务端回的是解析后的值**（没配过的空间回平台默认值，
        // ⛔ 不是 `null`）⇒ 这里不需要、也**不许**在前端复制一份"默认是多少"
        // 的逻辑：两份默认值漂移的形态是"界面显示 5、实际按 3 跑"。
        // ⚠️ `*Default` 三/四个（`contextTurnsDefault` / `totalTimeoutSDefault` /
        // `maxItersDefault` / `contextInputMaxDefault`）**现在没有任何界面读它** ——
        // 2026-10-05 那句「跟随平台默认 / 不再跟随」按用户要求从界面上撤掉了
        // （见 `AgentConfigPanel.vue` 两处撤销注释）。⛔ 别把它们删掉：它们是**载荷里的
        // 事实**（服务端说这个空间表没表过态），只是暂时没有读侧；⛔ 更别拿它们重新拼一句话
        // 放回正文。写侧仍要维护（`saveAgentConfig` 成功后置 `false`）。
        // ⚠️ 上下界同样**从后端下发**（与 `kbMax` 同一条理由：写死的话后端改范围时
        // 滑块会继续夹在旧范围上，表现是"我明明能拖到 30，第 21 格就拖不动了"）。
        contextTurns: typeof d.context_turns === 'number' ? d.context_turns : agentCfg.value.contextTurns,
        contextTurnsDefault: d.context_turns_is_default !== false,
        contextTurnsMin: typeof d.context_turns_min === 'number' ? d.context_turns_min : agentCfg.value.contextTurnsMin,
        contextTurnsMax: typeof d.context_turns_max === 'number' ? d.context_turns_max : agentCfg.value.contextTurnsMax,
        // 🆕 整轮总预算（秒）—— 工作台页脚那句「单轮最长 N 分钟」与客户端中止定时器
        // 都从它推。🔴 这里**只搬不改**：⛔ 别在这里、也别在 ChatView 里对它做加工
        // （换算 / 取整 / 加缓冲都留给消费点，且只有消费点那一处知道为什么要这么加工）。
        // ⚠️ 回落 `agentCfg.value.totalTimeoutS`（= 上一次读到的值，或初值 `0`）——
        // 与 `kbMax` 同款；⛔ 不回落一个字面量（那就等于前端的第二份默认值）。
        totalTimeoutS: typeof d.total_timeout_s === 'number' ? d.total_timeout_s : agentCfg.value.totalTimeoutS,
        // 🆕 两个预算（分组 6）。同款读数纪律：**只搬不改**，上下界由后端下发。
        // ⚠️ 回落的是 `agentCfg.value.*`（上一次读到的值 / 初值），⛔ 不回落字面量。
        totalTimeoutSDefault: d.total_timeout_s_is_default !== false,
        totalTimeoutSMin: typeof d.total_timeout_s_min === 'number' ? d.total_timeout_s_min : agentCfg.value.totalTimeoutSMin,
        totalTimeoutSMax: typeof d.total_timeout_s_max === 'number' ? d.total_timeout_s_max : agentCfg.value.totalTimeoutSMax,
        maxIters: typeof d.max_iters === 'number' ? d.max_iters : agentCfg.value.maxIters,
        maxItersDefault: d.max_iters_is_default !== false,
        maxItersMin: typeof d.max_iters_min === 'number' ? d.max_iters_min : agentCfg.value.maxItersMin,
        maxItersMax: typeof d.max_iters_max === 'number' ? d.max_iters_max : agentCfg.value.maxItersMax,
        // 🆕 输入上限（批 9 · 分组 6 的第三个旋钮）。同款读数纪律：**只搬不改**，
        // 上下界由后端下发（与 `kbMax` / `maxItersMin/Max` 同一条理由）。
        // ⚠️ 回落的是 `agentCfg.value.*`（上一次读到的值 / 初值），⛔ 不回落字面量。
        contextInputMax: typeof d.context_input_max === 'number' ? d.context_input_max : agentCfg.value.contextInputMax,
        contextInputMaxDefault: d.context_input_max_is_default !== false,
        contextInputMaxMin: typeof d.context_input_max_min === 'number' ? d.context_input_max_min : agentCfg.value.contextInputMaxMin,
        contextInputMaxMax: typeof d.context_input_max_max === 'number' ? d.context_input_max_max : agentCfg.value.contextInputMaxMax,
        // 🆕 S3′ **统一技能目录**（原来是 `scenarios` + `flow` 两块）。
        // 🔴 **整体替换**，与上面 `disabledSkills` 同一条纪律：`agentCfg.value` 是整体替换
        // ⇒ 漏这一行的话，保存失败回滚会把 `skills` 写成上一份的旧目录（或初值空目录），
        // 表现是"回滚之后勾选全部消失"。
        // ⚠️ 后端**只在读失败时不回这个键** ⇒ 这里必须回落 `agentCfg.value.skills`
        // （上一次读到的值），⛔ 不回落字面量。
        //
        // 🔴🔴 **顶层键必须在这里翻译成驼峰，⛔ 不能把 `d.skills` 整个透传。**
        // 后端 `agent/skills/catalog.py::catalog` 给的是**蛇形**（`skill_ids` /
        // `unknown_ids` / `max_ids` / `max_steps`），而组件读的是**驼峰**（与 `kb_ids` →
        // `kbIds` 同一条口径）—— 透传的后果不是"某一格显示不对"，是**整块左栏一个字都不渲染**：
        // `skillOnCount` 这个 computed 里 `.skillIds.length` 撞 undefined 抛出去，
        // Vue 把**整个 `AgentConfigPanel` 的渲染**判失败 ⇒ 用户看到的是**左栏空白**，
        // 而 build / 结构检查 / 全部变异**一条都不会红**（它们不执行渲染）。
        // 📌 这不是推理出来的，是 2026-10-02 线上真发生的一次（我用真实载荷跑 SSR 复现，
        //    报错逐字：`TypeError: Cannot read properties of undefined (reading 'length')`）。
        //    🔄 S3′ 把两个键并成一个，**那一次的形态原样适用**（并表不改这条风险）。
        // ⚠️ 与 `extCatalog` 那条"逐字透传、外层不翻译"**刻意不同**：那个目录是**整块**塞给
        // 组件的（行内字段本来就是蛇形、组件自己按蛇形读），这个的**顶层键**是组件直接点的。
        // 🔴 加字段时**两边一起加**：`catalog()` 的返回、这里、以及组件里读的那个名字。
        skills: (d.skills && typeof d.skills === 'object')
          ? {
            skillIds: d.skills.skill_ids || [],
            unknownIds: d.skills.unknown_ids || [],
            // ⚠️ 两个上限**由后端下发**（同 `kbMax`）：写死的话后端改上限时
            // 界面会继续夹在旧值上。⚠️ 它们是**两条互斥的口径**（方案限条数、
            // 流程限步数），⛔ 别合成一个 `max`。
            maxIds: typeof d.skills.max_ids === 'number'
              ? d.skills.max_ids : agentCfg.value.skills.maxIds,
            // 🆕 S5′b：**上传那批的独立配额**（`max_ids` 只管内置那两条来源）。
            // 🔴 与 `maxIds` 是**两个数**，⛔ 别合并：合成一个的话，"3 条方案 + 3 条上传"
            // 会被同一个 3 夹住 ⇒ 勾满方案就再也勾不上传（反之亦然），而服务端两份配额
            // **各自算**（`catalog.MAX_UPLOADED_IDS` / `MAX_SCENARIO_IDS`）⇒ 界面比服务端
            // **更严**，表现是"点了没反应"（不是报错，用户无从查）。
            maxUploadedIds: typeof d.skills.max_uploaded_ids === 'number'
              ? d.skills.max_uploaded_ids : agentCfg.value.skills.maxUploadedIds,
            // ⛔ 不映射 `max_steps`：它是**声明期**的上限（平台写流程时自己受着），
            // 不是管理员能调的额度 ⇒ 界面上确实没有一处读它。映进来就是"没人读的状态"。
            // `items` 整块透传：里面 `blocked_by` / `drive_mode` / `tools[].available`
            // 这些**行内**字段本来就是蛇形，组件按蛇形读（与 `extCatalog` 的行同款）。
            items: d.skills.items || [],
          }
          : agentCfg.value.skills,
        loaded: true,
      }
    } catch (e) {
      // 读不到就保持现值（可能是 bootstrap 播的那份，也可能是空）——
      // ⛔ 不要 `agentCfg.value = {kbIds: [], ...}`：那会把"没读到"变成"用户什么都没选"。
    }
    })()
    try { return await _cfgGet } finally { _cfgGet = null }
  }

  /** 知识库平铺列表（勾选框的行）+ 行上两个标记要用的**服务端事实**。**只拉一次**。
   *
   * 两个标记（2026-09-24）：
   *   · `isDefault`     —— 哪个库是**不勾任何框**时的兜底（行上标「（默认）」）
   *   · `modelMismatch` —— 哪个库在这一栏勾了也**检不到**（行上标 ⚠）
   *
   * 🔴 `modelMismatch` 的判据是**生效向量模型 ≠ 系统默认**，⛔ 不是「`embed_model` 非空」：
   * 显式填了系统默认那个字符串的库**完全没问题**（同一个 base 集合），
   * 按"非空"判会给它打一个**假的 ⚠**。判据的根据已实核（`utils/doc_store.py`，
   * 按函数名找，⛔ 行号会漂）：
   *   · `_model_from_cfg`  —— 空值回落到 `settings.embedding_model`（即"生效模型"）
   *   · `_collection_name_for` —— 默认模型 → base 集合；**非默认 → 另一个带后缀的集合**
   *   · `_model_for`        —— 走列表路径，读的是 `get_config(list)` 的默认配置
   *                            ⇒ 恒等于系统默认 ⇒ **永远查 base 集合**
   * ⇒ 那些库的分块**从来不在被检索的那个集合里**，且**不报错、无日志**。
   *
   * ⚠️ **两个事实都从服务端取，⛔ 一个字都不许在本地推**：
   *   · 默认库 id 在服务端是 `md5("default_kb:" + 租户)` 算出来的 —— 前端算不出来，
   *     也**不许按名字猜**（`"默认知识库"` 只是建行时的初值，可改）。
   *   · 系统默认模型名由 `GET /kb/embed-models` 的 `default` 字段下发（`settings.embedding_model`）。
   * 两条取不到时**两个标记都不打**（fail-quiet）—— ⛔ 不是"当成不匹配"：
   * 打错的 ⚠ 会让用户把一个好库划掉，那比不标更糟。
   */
  async function loadKbs() {
    if (kbLoaded.value) return
    try {
      const r = await api('/api/v1/kb/list', { _silent: true })
      const d = await r.json()
      // 🔴 每一行的 `config` **本来就在响应里**（`routes_kb.py::_kb_dict` 带着
      // `_config_dict(k)`，其中就有 `embed_model`），此前这里把它丢了 ⇒
      // 只能写一段面向所有人的散文去描述「哪些库会检不到」，
      // 而那个答案**逐行就在手上**。
      const rows = Array.isArray(d) ? d : []
      const one = async (url, key) => {
        try {
          const x = await api(url, { _silent: true })
          const j = await x.json()
          return j[key] || ''
        } catch (e) { return '' }      // 取不到 ⇒ 后面按"判不了"处理，不打标记
      }
      const [defId, embDefault] = await Promise.all([
        one('/api/v1/kb/tree', 'default_kb_id'),
        one('/api/v1/kb/embed-models', 'default'),
      ])
      // 三个基础字段就够画勾选框了。`id` 与 `folder` 都是**为了分辨重名的库**：
      // 「客户资料」这种名字两个文件夹里各有一个是常态，只显示名字的话
      // 用户会勾错一个而看不出区别。
      // 🔴 `folder_name` 是 `/list` **路由自己**补上的（`routes_kb.py::kb_list` 里
      // `d["folder_name"] = ...`），⛔ 不在 `_kb_dict` 里 —— 只看 `_kb_dict` 会以为没有它。
      kbList.value = rows.map(k => {
        const eff = ((k.config || {}).embed_model || '').trim() || embDefault
        return {
          id: k.id, name: k.name || k.id, folder: k.folder_name || '',
          isDefault: !!defId && k.id === defId,
          // `!!embDefault` 是**守卫**：没拿到系统默认值时 `eff` 会等于它自己 ⇒
          // 恒不匹配。少这个守卫的表现是"整列表全是 ⚠"，而原因只是那个请求失败。
          modelMismatch: !!embDefault && eff !== embDefault,
        }
      })
    } catch (e) {
      kbList.value = []      // 拉不到 = 空列表；界面显示"本空间还没有知识库"
    }
    kbLoaded.value = true
  }

  /** 左栏配置的自动保存（B5：800ms 防抖）。**乐观更新 + 失败回滚**。
   *
   * ## 三件事按这个顺序，一件都不能省
   *
   * 1. **本地先改**（乐观）：勾选框立刻响应，否则用户点一下要等一个来回；
   * 2. **防抖 800ms 后 PUT**（`PUT /api/v1/agent/config` 只在带了才写两组）；
   * 3. **失败则回读服务端真值**（`loadAgentConfig`）—— 这是**回滚**。
   *    ⛔ 不回滚的话，界面会显示一个**服务端并不存在**的配置：用户以为配好了，
   *    而实际请求是那个 400（比如勾了一个不属于本空间的库，或超过 5 个）。
   *    这条路径在真实使用里会遇到 —— 归属校验是**服务端**才知道的事。
   *
   * 🔴 灯（`cfgSave`）报的是**保存这件事的进行态**，⛔ 不是"脏"（B9）：
   * 没有手动保存按钮可点，改完 800ms 就落库了，"改了还没保存"这个状态几乎不存在。
   */
  function saveAgentConfig(patch) {
    if (patch.kb_ids !== undefined) agentCfg.value.kbIds = patch.kb_ids
    if (patch.disabled_tools !== undefined) agentCfg.value.disabledTools = patch.disabled_tools
    // 🔴 **必须有这一行 `!== undefined` 的守卫**：无条件写会把"这次没带这个键"
    // 也当成"要清空它" —— 而服务端语义恰好相反（`None` = 不动它）。
    // 更要命的是**发键**那一侧：`disabled_skills` 一旦进 body 就是**整表替换**
    // ⇒ 误发 `[]` = **静默恢复本空间全部停用的包**、保存 200、提示还是绿的。
    if (patch.disabled_skills !== undefined) agentCfg.value.disabledSkills = patch.disabled_skills
    // 🆕 记忆轮数。⛔ **判 `!== undefined`，不是 `if (patch.context_turns)`**：
    // `0` 是**合法值**（= 这个空间明确不要历史），用真值判会把"关掉记忆"这一格
    // **静默吞掉**（服务端没收到这个键 = 不动它 = 用户拖到 0、刷新又弹回 5）。
    // 🔴 同理，服务端那句也不能写成 `or`：`None`（没表态）与 `0`（表态了）在两处
    // 必须是两条路（见 `utils/agent_config_store.py::context_turns`）。
    if (patch.context_turns !== undefined) {
      agentCfg.value.contextTurns = patch.context_turns
      // ⚠️ **本地立即翻掉这个标记**（乐观）：服务端此刻仍然认为它"没配过"，
      // 但界面上那句「跟随平台默认」必须在拖动的**当下**消失 —— 不翻的话，
      // 用户拖完 800ms 内看到的仍是"跟随平台默认（8）"却说不出到底跟不跟。
      // 失败回滚时 `loadAgentConfig()` 会把它照服务端真值盖回来。
      agentCfg.value.contextTurnsDefault = false
    }
    // 🆕 两个预算（分组 6）。判 `!== undefined`（同上面那条），乐观写本地 + 翻掉
    // 「跟随平台默认」标记 —— 不翻的话，用户拖完 800ms 内看到的仍是"跟随平台默认"。
    // ⚠️ 两个键**要么都不在、要么都在**（面板总是成对提交，见 `commitBudget`）：
    // 它们是一条耦合约束的两半，分开提交会在后端撞 400。
    if (patch.max_iters !== undefined) {
      agentCfg.value.maxIters = patch.max_iters
      agentCfg.value.maxItersDefault = false
    }
    if (patch.total_timeout_s !== undefined) {
      agentCfg.value.totalTimeoutS = patch.total_timeout_s
      agentCfg.value.totalTimeoutSDefault = false
    }
    // 🆕 输入上限（批 9 · 分组 6 的第三个旋钮）。判 `!== undefined`（同上面几条），
    // 乐观写本地 + 翻掉「跟随平台默认」标记。
    // ⚠️ 它**不并进上面那一对**：轮次 × 每轮最坏 ≲ 整轮预算 那条耦合与它无关，
    // 服务端对它的约束是**另一条**（上限必须 > 输出预留，见 `routes_agent.py`）。
    // ⇒ 单独成一路；并进 `commitBudget` 的话，"只拖了上限"会把两个预算也一起冻结
    // （而用户没碰过它们）—— 那正是本组那句单向门提示在防的事。
    if (patch.context_input_max !== undefined) {
      agentCfg.value.contextInputMax = patch.context_input_max
      agentCfg.value.contextInputMaxDefault = false
    }
    // 🆕 启用的技能 id（分组 7；S3′ 把方案与流程合成这**一条线**）。
    // 判 `!== undefined`（同上面那几条），乐观写本地。
    // 🔴🔴 **这一行不能省，而且方向是致命的**：服务端把 `skill_ids`
    // **不在 body 里** 读作"这次不动它"，但**在 body 里** 就是**整表替换**
    // （那一条线上于是同时决定了方案与流程 —— 少写一个 id 就是**把它关掉**）。
    // ⇒ 误发 `[]`（例如某个调用点忘了带守卫）会**静默关掉本空间全部技能**
    // —— 保存 200、灯是绿的、界面上勾一个个消失，而**没有任何红灯**。
    // 这与 `disabled_skills` 那条是同一个坑的两个方向（那边误发 `[]` = 全部恢复）。
    // ⚠️ **整对象换新**（`{ ...old, skillIds }`）而不是改嵌套字段：`agentCfg.value`
    // 是整体替换的语义，就地改嵌套字段会让"这份目录是回滚基线吗"变得没法一眼看出来。
    // ⚠️ 这里**只改 `skillIds`**，⛔ 不动 `items` 里那个 `enabled`
    // （它是后端快照；面板渲染勾选读的是**这里**的乐观值 —— 同外部能力包那组的纪律）。
    if (patch.skill_ids !== undefined) {
      agentCfg.value.skills = {
        ...(agentCfg.value.skills || {}),
        skillIds: patch.skill_ids,
      }
    }
    // ⚠️ `_pending` 的**累积合并**是必须的：800ms 内先点内部能力包再点外部能力包，
    // 两次调用带的是**不同的键** —— 只留最后一次的话，前一个键的修改**静默丢失**。
    _pending = { ...(_pending || {}), ...patch }
    cfgSave.value = 'saving'
    if (_cfgTimer) clearTimeout(_cfgTimer)
    _cfgTimer = setTimeout(() => {
      _cfgTimer = null
      const body = _pending
      _pending = null
      _flushAgentConfig(body)
    }, 800)
  }

  async function _flushAgentConfig(body) {
    // 🔴 序号用来判"我这一发是不是最新的"：两次保存叠在一起时，**先发出的那一发**
    // 无论是成功还是失败都不该改灯 —— 它的结论已经被后一发取代了。
    // ⛔ 少了这个判断的表现是：快速连点两下，服务端两次都成功，灯却停在
    // 「自动保存失败」或提前回到 idle。
    const seq = ++_cfgSeq
    // 🔴 内容 CAS：只给**本次真会写**的子键带基线（服务端按"基线里出现过的键"逐个比）。
    // 带上没写的那个键 = 一次只改知识库的保存会被停用表的并发改动卡住 —— 而他根本没碰它。
    const baseline = {}
    if (_mcpBaseline) {
      if (body.disabled_tools !== undefined) baseline.disabled_tools = _mcpBaseline.disabled_tools
      if (body.disabled_skills !== undefined) baseline.disabled_skills = _mcpBaseline.disabled_skills
    }
    const payload = Object.keys(baseline).length ? { ...body, mcp_ext_baseline: baseline } : body
    try {
      await api('/api/v1/agent/config', { method: 'PUT', body: payload, _silent: true })
      if (seq === _cfgSeq) cfgSave.value = 'idle'
      // 🔴 成功了就把基线推进到**刚发出去的那份**（服务端已按它落库）：
      // 不推进的话，紧接着的第二次保存会拿着上一次的基线 ⇒ **自己把自己判成冲突**
      // （症状：连点两下，第二下必 409 —— 而两次都是自己发的）。
      // ⚠️ 逐键推进（只推动这次写过的），与上面"只带写过的键"是同一条口径。
      if (_mcpBaseline) {
        if (baseline.disabled_tools !== undefined) _mcpBaseline.disabled_tools = body.disabled_tools
        if (baseline.disabled_skills !== undefined) _mcpBaseline.disabled_skills = body.disabled_skills
      }
    } catch (e) {
      if (seq !== _cfgSeq) return
      cfgSave.value = 'error'
      t(e.message || '自动保存失败', 'error')
      await loadAgentConfig()   // 回滚：界面必须与**服务端真值**一致
    }
  }

  // ── 系统提示词（分组 1：读 / 存 / 回滚）──────────────────────────────────
  //
  // 🔴 **三个端点回的是同一个形状**（`routes_agent.py::_prompt_payload`），所以
  // 下面三条路径成功后都走同一个 `_applyPrompt`。⛔ 写完之后再 GET 一次是**错**的：
  // 那不是"多一次保险"，而是多出一条会漂的路径 —— 而"保存完忘记再 GET"的失效形态是
  // **面板显示旧内容**（用户刚改完，界面上是自己改之前的样子），极难自查。

  /** 把三个端点的响应写进本地状态。**整体替换**（与 `agentCfg` 同款）。 */
  function _applyPrompt(d) {
    agentPrompt.value = {
      loaded: true,
      failed: false,
      tplId: d.tpl_id || '',
      systemPrompt: d.system_prompt || '',
      defaultSystemPrompt: d.default_system_prompt || '',
      isSeedPrompt: d.is_seed_prompt === true,
      versions: Array.isArray(d.versions) ? d.versions : [],
      maxVersions: typeof d.max_versions === 'number' ? d.max_versions : agentPrompt.value.maxVersions,
    }
  }

  /** 读当前提示词 + 内置原文 + 历史版本。
   *
   * 🔴 **失败时必须把 `failed` 翻起来**，⛔ 不能像 `loadAgentConfig` 那样"读不到就保持
   * 现值"：那一栏的现值恰好是**空字符串**（初值），于是"读失败"与"这个空间没有提示词"
   * 在界面上长得一模一样 —— 而后者是个**假结论**，用户据此重写一份就把真提示词覆盖了。
   *  ⇒ 这里必须让读失败**看得见**（面板画一句"读不到"，⛔ 不画输入框）。
   */
  async function loadAgentPrompt() {
    try {
      const r = await api('/api/v1/agent/prompt', { _silent: true })
      _applyPrompt(await r.json())
    } catch (e) {
      agentPrompt.value = { ...agentPrompt.value, loaded: true, failed: true }
    }
  }

  /** 保存提示词（**手动**，没有防抖）。成功时用响应覆盖本地状态。
   *
   * 🔴 **失败必须抛出去**（⛔ 不在这里吞掉 + toast）：调用方是弹窗，它要靠这个异常
   * 决定**不关闭**、并把服务端的原话显示在编辑框旁边。吞掉的话弹窗会照常关闭，
   * 用户以为存上了 —— 而那次 400（空提示词）或 403（不是空间管理员）**没有任何痕迹**，
   * 他改的那段千字提示词**当场丢了**。
   *  ⇒ 成功返回响应体（调用方拿 `message` / `changed` / `snapshot_saved` 去做提示），
   *    失败原样抛（调用方 catch 后留在弹窗里）。
   */
  async function saveAgentPrompt(text) {
    promptSave.value = 'saving'
    try {
      const r = await api('/api/v1/agent/prompt', {
        method: 'PUT', body: { system_prompt: text }, _silent: true,
      })
      const d = await r.json()
      _applyPrompt(d)
      return d
    } finally {
      promptSave.value = 'idle'
    }
  }

  /** 回滚到某个历史版本。语义与 `saveAgentPrompt` 逐条相同（**失败原样抛**）。
   *  ⚠️ 载荷是**版本 id**，⛔ 不是正文：正文在库里，前端不必来回搬运几 KB 文本；
   *  且回滚本身在服务端也会先给当前值留档 ⇒ 回滚是**可撤销**的。 */
  async function rollbackAgentPrompt(versionId) {
    promptSave.value = 'saving'
    try {
      const r = await api('/api/v1/agent/prompt/rollback', {
        method: 'POST', body: { version_id: versionId }, _silent: true,
      })
      const d = await r.json()
      _applyPrompt(d)
      return d
    } finally {
      promptSave.value = 'idle'
    }
  }

  /** 拉当前线程的轮次（刷新恢复 / 切屏回来）。
   *
   * 🔴 **失败时返回 `[]` 而不是抛** —— 恢复失败只该是「这次没恢复出来」，
   * 不该把用户已经打好字的输入框连带炸掉。但 `conversationId` **必须保持不动**：
   * 置空的话下一次提问会懒建一条新线程，用户会以为自己刚才的对话被清空了。
   */
  async function loadConversation() {
    try {
      const r = await api('/api/v1/agent/conversation', { _silent: true })
      const d = await r.json()
      conversationId.value = d.conversation_id || ''
      return d.turns || []
    } catch (e) {
      return []
    }
  }

  /** 「新对话」：**服务端**开一条空线程（D3）。
   *
   * 🔴 不能只在前端清空本地状态再靠下次提问懒建 —— 那样「点完新对话没提问就刷新」时，
   * `GET /agent/conversation` 仍会按 `updated_at` 返回库里最新那条**旧**线程，
   * 「新对话」静默失效。所以这个动作必须落库。
   * 抛错由调用方渲染（不能被吞掉：吞掉后界面清空了、服务端没建，刷新就退回旧线程）。
   */
  async function newConversation() {
    const r = await api('/api/v1/agent/conversation', { method: 'POST' })
    const d = await r.json()
    conversationId.value = d.conversation_id || ''
    return conversationId.value
  }

  /* ── 🆕 「历史对话」（2026-10-05）────────────────────────────────────────
     四个动作与上面三个**挨着放**（本仓既有分法：会话动作全在这两段里，⛔ 别拆两处）。

     🔴🔴 **这一层不存列表**：`listConversations()` **返回**数组，⛔ 不写进任何 `ref`。
     依据就是上面 `conversationId` 那段注释立的规矩 —— 「每次挂载都从服务端重新还原，
     比在 store 里维护一份易失副本更不容易漂」。数组由 `ConversationList.vue` 自己拿，
     浮层一关就丢。

     🔴 **改 `conversationId` 只有 `_setThread()` 这一个入口**：切换（`switchConversation`）
     与「删掉的是当前那条」（`removeConversation`）都要动它，两份实现迟早只改一份。

     ⚠️⚠️ **"指针与 `messages` 必须一起换"这条，store 只能安排、保不了。**
     `messages` 是 `ChatView` 的**局部** `ref`（`ChatView.vue:465`），**不在 store 里**
     —— 代码里**零处**：本文件出现的 `messages` **全在注释中**（含你正在读的这几行）。
     ⚠️ **核这件事⛔ 别用 `grep -c`**：它把注释一起数进来 ⇒ 既**恒不为 0**，
     又会随注释增删而变（本批写这几行时它就自己从 7 变 8）。
     ⇒ 要核就 `grep -n messages stores/app.js` **逐行看**，或直接
     `node -e` 走 AST 数标识符。**别把任何数字写进判据。**
     ⇒ 约定是：这三个动作**要么抛错、要么已经把指针换好了**；调用方拿到轮次后
     **在同一个 tick 里**赋给 `messages`。
     🔴 **两个入口，形状不同**（别以为只有一条路）：
     · `switchConversation(id)` —— **返回** `{ turns, firstSeq }`，调用方自己赋屏
       （`ChatView.onPickConversation`，`ChatView.vue:943`）；
     · `removeConversation(id)` —— **返回** `wasCurrent`，调用方据此转发
       `emit('pick', '')`，**合流进上面同一个函数**（`ConversationList.commitDelete`）。
     🔴 设计稿 §3.6 理由 1 原本写「`conversationId` 与 `messages` 都是 store 的」
     —— **那半句是错的**，10-05 当场核订正；理由 2（P1-E2 不随组件生命周期漂）与
     理由 3（与现有三个动作挨着）仍然成立，所以动作照样放这里。 */
  function _setThread(convId) { conversationId.value = convId || '' }

  /** 拉历史会话列表。**返回**数组，⛔ 不进 store 常驻（见上）。
      抛错交给调用方渲染 —— 拉不到列表要让人看见，⛔ 不能显示成"你没有历史对话"。 */
  async function listConversations() {
    const r = await api('/api/v1/agent/conversations', { _silent: true })
    const d = await r.json()
    return d.conversations || []
  }

  /** 切到某条线程。**取到了才动指针**，返回 `{turns, firstSeq}`。
      🔴 顺序是**先取后换**，⛔ 不是先换后取：先换的话，取失败就变成
      「屏幕上还是 A 的内容、下次提问却写进 B」—— 比"没切成功"糟得多，而且**不报错**。
      照 `loadConversation()` 的 docstring：失败时 `conversationId` 保持不动。 */
  async function switchConversation(id) {
    const r = await api(`/api/v1/agent/conversations/${encodeURIComponent(id)}`,
                        { _silent: true })
    const d = await r.json()
    _setThread(d.conversation_id || id)
    return { turns: d.turns || [], firstSeq: d.first_seq || 0 }
  }

  /** 改名。成功后**不本地改数组** ⇒ 由调用方重取列表：
      本地改会和"服务端不 bump `updated_at`"（§2.6）打架 —— **排序真相在服务端**。 */
  async function renameConversation(id, title) {
    const r = await api(`/api/v1/agent/conversations/${encodeURIComponent(id)}`,
                        { method: 'PATCH', body: { title } })
    return await r.json()
  }

  /** 删除。**删的若是当前那条**返回 `true`（指针已清空；调用方负责把 `messages` 一起清）。

      🔴 指针与 `messages` **必须一起清**：只清指针不清消息 ⇒ 屏幕上还留着一条
      **已经删掉**的对话，用户看得到内容、再提问却被服务端懒建进新线程 ⇒
      **内容凭空换掉**。这与「切换」是同一条纪律 ⇒ 与它共用 `_setThread`。

      🔴 **⛔ 这里不顺手 `newConversation()` 顶一条新的**：那会留下一行零轮次的新线程
      （`create()` 立刻建行），而列表恰好要把它筛掉 ⇒ 白建。
      空串态本来就是合法的 —— `GET /agent/conversation` 明写无线程返回 `{"", []}`「不是 404」。 */
  async function removeConversation(id) {
    const r = await api(`/api/v1/agent/conversations/${encodeURIComponent(id)}`,
                        { method: 'DELETE' })
    await r.json()
    const wasCurrent = conversationId.value === id
    if (wasCurrent) _setThread('')
    return wasCurrent
  }

  /** 清空**当前用户**的全部长期记忆（设计稿 §8.1 方案 B）。

      🔴 作用域由服务端按身份定死（`(空间, 用户名)`，`agent/memory_store.py` 的
      fail-closed 那条）—— ⛔ 这里**不传任何身份参数**，传了服务端也不读
      （同 `/cost/my-usage` 的 v0.94 红线）。

      ⚠️ 返回 `{deleted, detached}`：调用点要用 `deleted` 说「已清空 N 条」——
      一条都没有时一律说「已清空」是句**没有信息量的假话**。 */
  async function clearMemories() {
    const r = await api('/api/v1/agent/memories', { method: 'DELETE' })
    return await r.json()
  }

  /* ── 🆕 会话附件（2026-10-06，设计稿 `docs/archive/agent-attachment-design.md` §10）──

     🔴🔴 **两条读路径，⛔ 别合并成一个动作**（§4 D3 的两个量）：
     · `listAttachments(convId)` —— **检索**作用域：这次对话挂着什么（对话屏附件条）；
     · `listMyFiles()` —— **可见性**作用域：我全部会话里的文件（文件板块）。
     后端也是两条端点（`/attachments` 与 `/attachments/{conv_id}`），**顺序都不同**
     （前者最新在前、后者上传先后）。合并的表现是把一份隐私文件喂进另一个会话，
     或者反过来 —— 用户在别处传过的文件再也找不到。

     🔴 **下载⛔ 不在这里 fetch**：后端那条端点自带 `Content-Disposition: attachment`，
     而同源导航会自己带上会话 cookie ⇒ 视图侧一个 `<a :href="attachmentUrl(...)">`
     就够了。⛔ 别照 `exportSkillZip` 那套 fetch+blob：那是为**跨源读不到的响应头**
     （技能导出要自己定文件名）付的代价，这里不需要 —— 平白多一次内存里的大文件往返。
     ⚠️ 但**路径只在这里拼一份**（同 `_content_disposition` 的理由）：两处各拼一次，
     将来路由一改就是"列表里点得动、下载 404"。

     ⚠️ `_silent` 的分法照本仓既有口径：**列**表静默（那一屏自己有 loading 三态），
     **上传/删除**不静默（一次重请求、行内按钮就是它的反馈）。 */

  /** 这次对话挂着的**全部**附件（含解析失败的）—— 对话屏附件条。
   *  ⚠️ 不筛 `status`：筛掉 = 把"解析失败"显示成"用户没传"。 */
  async function listAttachments(convId) {
    const r = await api('/api/v1/agent/attachments/' + encodeURIComponent(convId),
                        { _silent: true })
    return await r.json()
  }

  /** **我全部会话**里的附件，最新在前 —— 文件板块（**可见性**作用域）。
   *
   *  🔴 回的是 `{attachments, count, limit, truncated, ok}`，**⛔ 不是一个数组**：
   *  `ok=false` 是「读失败」、⛔ 不是「没有文件」—— 两者合成一个空列表，
   *  界面在数据库抖一下之后会说「你还没有文件」，用户据此以为自己传丢了。
   *  `truncated` 同理：真截断了要说出来（静默少几个文件，界面上毫无异常）。
   */
  async function listMyFiles() {
    const r = await api('/api/v1/agent/attachments', { _silent: true })
    return await r.json()
  }

  /** 上传一批文件到某条会话；`convId` 为空 ⇒ **服务端懒建一条线程并回吐 id**。
   *
   *  🔴 **懒建出来的 id 必须被采纳**（照 `_setThread()` 那唯一的入口，
   *  ⛔ 不直接赋值 `conversationId.value`）：「先拖文件、再提问」是最自然的顺序，
   *  而线程是提问时才懒建的 —— 不采纳的话，用户紧接着提的那个问题会**又**建一条
   *  新线程，刚传的文件**不在里面**（表现成"传了但模型看不见"，两边都查不出来）。
   *
   *  ⚠️ 不设 `Content-Type`（`api()` 对 `FormData` 刻意跳过）—— 手写一个
   *  `multipart/form-data` 会丢掉 `boundary`，服务端直接解不出文件。
   *  ⚠️ 表单字段名是 `files`（复数，`File()` 收 list），⛔ 不是 `file`。
   *  ⚠️ 每条结果都带同一套六个键（`filename/attachment_id/status/kind/text_chars/error`），
   *  `rejected` 的那几种也一样 ⇒ 调用方**按 `status` 渲染，⛔ 别猜某个状态下有没有某个键**。
   */
  async function uploadAttachments(files, convId) {
    const form = new FormData()
    form.append('conversation_id', convId || '')
    for (const f of files) form.append('files', f)
    const r = await api('/api/v1/agent/attachments', { method: 'POST', body: form })
    const d = await r.json()
    if (d.conversation_id && d.conversation_id !== conversationId.value) {
      _setThread(d.conversation_id)
    }
    return d
  }

  /** 删**一份**附件（行 + 文件）。⚠️ 会话**外的**看不见也删不掉（作用域在服务端的 WHERE 里）。 */
  async function deleteAttachment(convId, attId) {
    await api('/api/v1/agent/attachments/' + encodeURIComponent(convId)
              + '/' + encodeURIComponent(attId), { method: 'DELETE' })
  }

  /* ── 文件分享（匿名只读链接）─────────────────────────────────────────
   * 🔴 路径**只在这里拼一份**（同 `attachmentUrl` 的理由）：创建 / 查看 / 撤销
   * 三条挨着，三处各拼一次的话，将来路由一改就是"能建、撤不掉"。
   * ⚠️ 返回的 `url` 是**服务端给的相对路径**（`/fs/{sid}`），展示时自己拼 origin ——
   * 反代 / 子路径部署下，写死绝对地址会把内网地址印给外部收件人。 */
  function attachmentShareUrl(convId, attId) {
    return '/api/v1/agent/attachments/' + encodeURIComponent(convId)
           + '/' + encodeURIComponent(attId) + '/share'
  }

  /** 这份文件当前有效的分享链接；没有 / 已过期 ⇒ `null`。 */
  async function getAttachmentShare(convId, attId) {
    const r = await api(attachmentShareUrl(convId, attId), { _silent: true })
    const d = await r.json()
    return d.share || null
  }

  /** 建一条分享。`expireHours=0` ⇒ 永久（服务端上限一年）。 */
  async function createAttachmentShare(convId, attId, expireHours) {
    const r = await api(attachmentShareUrl(convId, attId),
                        { method: 'POST', body: { expire_hours: expireHours } })
    const d = await r.json()
    return d.share || null
  }

  /** 撤销这份文件的分享（链接立刻 404）。 */
  async function revokeAttachmentShare(convId, attId) {
    await api(attachmentShareUrl(convId, attId), { method: 'DELETE' })
  }

  /** 🆕 2026-11-07：**页内就地改写**一份 `.md` / `.txt`（「文件」屏右栏的编辑器）。
   *
   *  🔴 只有 `.md` / `.txt` 能走这条 —— 判据是**解析产物就是原文**，写回 + 重算
   *  才无损。别的类型服务端**按后缀拒**（400），而且不是"还没做"：`csv` 的解析产物
   *  只取前 51 行、docx/xlsx/pdf 的解析产物是有损提取 ⇒ 那条路会把用户的原文件
   *  悄悄换成"文字对得上、版式全没了"的另一份。
   *
   *  🔴 `baseUpdatedAt` **必传**（服务端对不上回 409）：覆盖不可逆，两个标签页同时
   *  改同一份时，后写的那一次必须被挡住并告诉用户，⛔ 不能静默覆盖。
   *
   *  ⚠️ 不吃 `_silent`：保存是一次明确的用户动作，失败必须有回执（同 `deleteAttachment`）。
   *  ⚠️ 回来的 `attachment` 是**新的一行**（与 `listMyFiles` 同形）—— 调用点拿它
   *  替换列表里那一条，⛔ 别重拉整表（重拉会清掉「新」标记与选中态）。
   */
  async function saveAttachmentText(convId, attId, text, baseUpdatedAt) {
    const r = await api('/api/v1/agent/attachments/' + encodeURIComponent(convId)
                        + '/' + encodeURIComponent(attId) + '/content',
                        { method: 'PUT',
                          body: { text, base_updated_at: baseUpdatedAt } })
    return await r.json()
  }

  /** 🆕 2026-11-07 xlsx **改一格**。
   *
   *  🔴 只送**被改的那一格**（`sheet` / `cell` / `value`），⛔ 不送整张视图：
   *  前端这份网格是 SheetJS 的有损视图（样式、图表、切片器它都不建模），
   *  整份写回去 = 把这些全丢掉，而界面会显示"已保存"。
   *  `value` 一律是**字符串**，空串 = 清空这一格（`null` 服务端按 400 拒）。
   */
  async function saveAttachmentCell(convId, attId, sheet, cell, value, baseUpdatedAt) {
    const r = await api('/api/v1/agent/attachments/' + encodeURIComponent(convId)
                        + '/' + encodeURIComponent(attId) + '/cell',
                        { method: 'PUT',
                          body: { sheet, cell, value,
                                  base_updated_at: baseUpdatedAt } })
    return await r.json()
  }

  /** 「卸下」—— 把这次对话的若干份（或**全部**）收起来。
   *
   *  🔴 **这不是删除**，是"这条对话还喂不喂它"的一个开关：行 / 文件 / 解析产物 /
   *  向量**一个都不动** ⇒ 「文件」那一屏照样列着、照样能下载，一键就能挂回
   *  （`remountAttachments`）。真删只走 `deleteAttachment`（「文件」屏，逐份 + 确认）。
   *  ⚠️ 用户 2026-10-07 报的现场就是这条线走岔了：那颗按钮上写着"收起来"，
   *  做的事却是删除（`DELETE /attachments/{conv}`）—— 文件真的没了，而屏上没说过。
   *  ⛔ 别把调用点接回那条 `DELETE`：它是真删，本模块的界面**不再有**它的入口。
   *
   *  ⚠️ `ids` **省略 / `null` = 全部**（界面今天只传一份：`[a.id]`，
   *  「全部收起」那颗按钮已按用户 2026-10-07 的第二句拍板撤下）—— 但**接口形状不变**：
   *  服务端那条 `POST …/detach` 本来就支持不带 ids，留着它比让每个调用点自己拼 URL 好。
   *  🔴 **`[]` 不是"全部"**：服务端把 `[]` 读成"一份都不卸"（回 `{detached: 0}`）——
   *  在调用点顺手写 `ids.length ? ids : undefined` 这种回落，恰好在"一份都没有"时
   *  把整条对话卸光（`[]` 与 `undefined` 在 JS 里既同真也同假）。
   *  ⚠️ 不吃 `_silent`：它是一次明确的用户动作，失败必须有回执（同 `deleteAttachment`）。 */
  async function detachAttachments(convId, ids) {
    const r = await api('/api/v1/agent/attachments/' + encodeURIComponent(convId) + '/detach',
                        { method: 'POST', body: ids == null ? {} : { ids } })
    return r.json()
  }

  /** 下载地址（纯字符串，给 `<a :href>` 用）。见本节抬头那段"⛔ 别 fetch"。 */
  function attachmentUrl(convId, attId) {
    return '/api/v1/agent/attachments/' + encodeURIComponent(convId)
           + '/' + encodeURIComponent(attId)
  }

  /** 🆕 BR-5：一条**运行记录**的产物下载地址（`<a download>` 直用）。
   *
   *  🔴 同源导航会自己带上会话 cookie ⇒ 与 `attachmentUrl` **同一条理由**，
   *  ⛔ 别照 `exportSkillZip` 那套 fetch+blob（那是为跨源读不到的响应头付的代价，
   *  这里不需要，平白多一次内存里的大文件往返）。
   *  ⚠️ 路径**只在这里拼一份**：两处各拼一次，将来路由一改就是"列表里点得动、下载 404"。
   */
  function reportRunFileUrl(runId) {
    return '/api/v1/reports/runs/' + encodeURIComponent(runId) + '/file'
  }

  /** PDF 预览的 `<iframe src>`：下载端点 + `?inline=1` ⇒ 内联渲染**同一份原字节**。
   *
   *  🔴🔴 **为什么不是 blob**（2026-10-07 真机报障后改的，⛔ 别再改回去）：
   *  原先走 `URL.createObjectURL` + `<iframe>`，真机上浏览器直接拒了 ——
   *  Chrome ：「该内容被屏蔽了。请联系网站所有者以解决此问题。」
   *  根因**不在那条端点**上：**blob 文档会继承创建它的那个文档的 CSP**（本地 scheme
   *  的策略容器继承），而本站 HTML 页的 CSP 有 `frame-ancestors 'none'` +
   *  `object-src 'none'`（`middleware/security.py`）⇒ 那个 PDF 文档**自己拒绝被嵌、
   *  也拒绝起阅读器插件**。⚠️ 代码看着全对，只有那一片什么都不显示。
   *  ⇒ 换一条**同源、非 text/html** 的 URL：父页 `default-src 'self'` 允许嵌同源
   *  （`frame-src` 回落），而中间件只给 text/html 加 CSP ⇒ 这个响应自己没有 CSP 可继承。
   *  ⚠️ 光加 `?inline=1` 还不够（那只解决"带 attachment 的 `<iframe>` 会触发下载"）——
   *  两条必须**一起**：`inline` 决定浏览器渲不渲染，同源决定它**允不允许**被渲染。
   *
   *  ⚠️ 路径**复用 `attachmentUrl`**（⛔ 不在这儿再拼一份）：两处各拼一份的话，
   *  将来路由一改就是"列表里点得动、预览读不到"，而那个 404 看着像"文件被删了"。
   */
  function attachmentInlineUrl(convId, attId) {
    return attachmentUrl(convId, attId) + '?inline=1'
  }

  /** 一份附件的**原字节**（`Blob`）—— 「文件」屏预览**图片**那条用它。
   *
   *  🔴 图片**不是** PDF 那个坑：`<img>` 归 `img-src` 管（本站 CSP 那一条明确写了
   *  `blob:`），且 `Content-Disposition` 本来就管不着 `<img>`。⇒ 这一条照旧取字节。
   *  ⚠️ 它必须被撤销（一份 20MB 看十遍 = 十个 20MB 挂在内存里，见 `FilesView.vue`
   *  的 `releaseBlob`）—— PDF 那条改走 `attachmentInlineUrl` 之后**没有这个问题**。
   *
   *  ⚠️ 路径**复用 `attachmentUrl`**（⛔ 不在这儿再拼一份）：两处各拼一份的话，
   *  将来路由一改就是"列表里点得动、预览读不到"，而那个 404 看着像"文件被删了"。
   *  ⚠️ 静默（`_silent: true`）：预览区自己有 loading 三态 + 失败横幅。
   */
  async function attachmentBlob(convId, attId) {
    const r = await api(attachmentUrl(convId, attId), { _silent: true })
    return await r.blob()
  }

  /** 🆕 2026-11-07 **渲染预览的准备调用**：让服务端把这份 `.pptx` 转成 PDF。
   *
   *  🔴 为什么先调这一条、而不是直接把 `<iframe>` 挂到 `/render.pdf` 上：
   *  iframe **没法告诉我们"转失败了"还是"转得慢"** —— 转不出来时它只会显示浏览器
   *  阅读器自己的错误页（"文件已损坏"），而真相可能是**服务器根本没装转换引擎**。
   *  这一条把结论用 JSON 说清楚：`{ok:true}` / `{ok:false, reason, message}`，
   *  `reason` 是 `no_engine` / `failed` / `timeout` / `unsupported`。
   *  ⚠️ `ok:false` 走 **200**（"这份转不出来"是这份文件的一种正常结论，⛔ 不是接口故障）。
   *
   *  ⚠️ 静默（`_silent: true`）：预览区自己有 loading 三态 + 说明行。
   */
  async function prepareAttachmentRender(convId, attId) {
    const r = await api(attachmentUrl(convId, attId) + '/render', { _silent: true })
    return await r.json()
  }

  /** 转换产物的 `<iframe src>`（**只给 prepare 成功之后的 `.pptx` 用**）。
   *
   *  🔴 同 `attachmentInlineUrl` 那条：必须**同源**（⛔ 不用 blob —— blob 文档继承
   *  本页 CSP 的 `frame-ancestors 'none'`，阅读器自己拒绝被嵌）。服务端那条已经带
   *  `Content-Disposition: inline`，所以这里不需要 `?inline=1`。
   *  ⚠️ 路径**复用 `attachmentUrl`**（⛔ 不在这儿再拼一份，理由同上）。
   */
  function attachmentRenderUrl(convId, attId) {
    return attachmentUrl(convId, attId) + '/render.pdf'
  }

  /** 一份附件的**解析产物文本**（`{id}.parsed.txt`）—— 「文件」屏的预览读它。
   *
   *  🔴 它与下载是**两条不同的读面**，⛔ 别合并：下载要的是**原字节**
   *  （`attachmentUrl` 那条，带 `Content-Disposition: attachment`），预览要的是
   *  **能排版的文字**。对导出物来说这份文字就是**模型写的那段原文**（无损 ——
   *  见 `tools.py::_file_export` 的 docstring），对上传件是解析出来的文本（有损）。
   *
   *  ⚠️ `has_text=false` 是**正常状态**（图片 / 扫描件 / 解析失败本来就没有旁挂），
   *  ⛔ 别把它和"读失败"合成一件事：读失败走非 2xx ⇒ `api()` 抛，由调用点提示
   *  （本仓那条"空 ≠ 失败"的纪律，同 `listMyFiles` 的 `ok`）。
   *  ⚠️ 路径同 `attachmentUrl`：**只在这里拼一份**。
   */
  async function loadAttachmentText(convId, attId) {
    const r = await api('/api/v1/agent/attachments/' + encodeURIComponent(convId)
                        + '/' + encodeURIComponent(attId) + '/text', { _silent: true })
    return await r.json()
  }

  /** 语音输入：把浏览器录好的一段 **16k/单声道/PCM16 WAV** 送去转写，回 `{text, …}`。
   *
   *  🔴 **发的是本站的 `/agent/asr`，⛔ 不是 ASR 侧车的 `:8003`**：侧车绑 127.0.0.1、
   *  没有任何鉴权、也没有 CORS 中间件，浏览器**结构上够不着**（跨源 + 预检必失败；
   *  容器部署里那个端口**根本没发布**）。由服务端代理这一跳的理由写在
   *  `routes_agent.py::transcribe` 的 docstring 里。
   *
   *  ⚠️ 走 `FormData`（字段名 `audio`，与后端 `File()` 的形参同名）而**不是**裸 body：
   *  这样能直接复用 `api()` 那条"`FormData` 就跳过 `Content-Type`"的口径，
   *  否则手写 `Content-Type: audio/wav` 就绕开了 `api()` 的 401 处理与错误提取。
   *  真正的格式闸门在**侧车**（服务端逐字节转发），这里不判、也不转码。
   *
   *  🔴 **不做重试、不做转码兜底**：格式不对是录音端的问题，重试一万次还是 400；
   *  把失败原样抛给调用点（含服务端那句人话 `detail`），由它决定怎么显示。
   */
  async function transcribeAudio(blob) {
    const form = new FormData()
    form.append('audio', blob, 'voice.wav')
    const r = await api('/api/v1/agent/asr', { method: 'POST', body: form })
    return r.json()
  }


  /* ── 阶段 2：任务（`agent/tasks` 六个端点在这里各有一份实现）──────────
     🔴 三条调用方必须记住的契约（全在 `api/routes_agent.py` 的 docstring 里）：

     ① 控制类端点回 **202**，含义是「**请求已受理**」而**不是**「已经生效」——
        暂停要等执行体走到下一个检查点（不可重放的工具在途时最坏要等它自己的超时）
        ⇒ 界面上那是**第三态**「暂停中…」，不是「已暂停」。
     ② **状态一律以回读为准**：本层不本地推断、不本地改状态。202 之后由调用方
        轮询 `getTask` 拿真值，否则界面会领先于事实。
     ③ 越权一律 **404**（作用域写在服务端的 `WHERE` 里），所以前端**不判角色**、
        也不把 404 翻译成「没权限」——那等于承认这条 id 存在。

     `MAX_LIST_TASKS`（100）是服务端硬上限，且只回**非终态**的行。 */
  async function listTasks() {
    const r = await api('/api/v1/agent/tasks', { _silent: true })
    const d = await r.json()
    return d.tasks || []
  }

  /** 🆕 平台级执行统计（`GET /api/v1/admin/agent/stats`，**仅超管**）。
   *
   *  🔴 **不传 `tenant_id`**：留空 = 全平台。这是**有意**的 —— 端点的 docstring 写明
   *  它"不取调用者自己的租户"，因为超管看的是"全平台到底有多严重"；一旦这里顺手
   *  填上当前空间，那个数字会**静默**变成"我一个人的用量"，而界面上没有任何痕迹。
   *  ⚠️ 回看窗口也不在这里定：`days` 由调用方给（本屏有下拉框，界面显示哪个就该传哪个）。
   *
   *  🔴 **不过 `_silent`**：这个端点是同步 `def` 在服务端做 Python 侧聚合，
   *  数据一多就是几百毫秒到数秒的**阻塞**（见 `admin/agent_routes.py` 抬头）。
   *  顶栏那条进度条正是"它在算，别急着点第二次"的唯一反馈。 */
  async function agentStats(d) {
    const r = await api('/api/v1/admin/agent/stats' + (d ? '?days=' + encodeURIComponent(d) : ''))
    return await r.json()
  }

  /* ══════════════════════════════════════════════════════════════════════════
     报告定义（B1d）—— `/api/v1/reports/*`，**挂在 agent 模块的闸门下**。

     🔴 前缀是独立的 `/reports` 而不是 `/agent/*`（`api/routes_reports.py` 抬头）：
     报告是**资源族**（模板 / 运行 / 计划），门户 B1e 的结果卡也要打同一套接口。
     ⛔ 别为了"看起来统一"把这里改成 `/agent/reports` —— 那边根本没挂这组路由。

     ⚠️ 三档准入（以服务端为准，前端只是**别把必然失败的按钮渲染出来**）：
       读模板 / 读运行记录 / **即时生成** = 任何登录用户；
       计划增删改 = `admin`+（`App.vue` 的 `canConfigAgent` 同一档，见 `ReportsView`）。

     ⚠️ 全部 `_silent: true`：这一屏自己有 loading 三态，再顶全局进度条是同一次等待亮两次灯。
     **例外**是 `reportGenerate` 与计划的写操作 —— 生成要跑指标 + 导出，是秒级动作，
     顶栏那条细线是"别急着点第二次"的唯一反馈。 */

  /** 🆕 2026-11-05：离线地图包清单（`GET /api/v1/maps`）。
   *  🔴 返回 `{maps: [{key, city, province, towns, missing, ...}]}`；`key` 是城市代码
   *  （如 `3301`），它是图表配置里 `map` 键唯一合法的取值。读不到时**原样抛**，
   *  调用方要如实显示"读不到"，⛔ 别当成"一个包都没装"。 */
  async function listMaps() {
    const r = await api('/api/v1/maps', { _silent: true })
    const d = await r.json()
    return { maps: Array.isArray(d.maps) ? d.maps : [] }
  }

  /** 可用模板（含 `modules_ready`：依赖模块缺的仍**列出**，界面灰显）。
   *  🆕 同一个响应里带**视觉风格清单**（`themes`）：风格是平台常量，⛔ 不新开端点
   *  —— 用户就在这一屏选。
   *  🆕 2026-10-31：`domains` 是左栏**分组顺序**的单一真源（服务端 `spec.DOMAINS`）。
   *  🔴 漏转发它不会报错 —— 界面会静默退回"按第一次出现排序"，插一条模板就换组序。
   *  返回 `{templates, themes, domains}`。 */
  async function listReportTemplates() {
    const r = await api('/api/v1/reports/templates', { _silent: true })
    const d = await r.json()
    return {
      templates: d.templates || [],
      themes: d.themes || [],
      domains: Array.isArray(d.domains) ? d.domains : [],
    }
  }

  /** 🆕 S4：另存为**自定义模板**（`admin`+）。
   *  `structure` 与计划的 `spec_override` **同形**（`{sections,title_template,…}`）——
   *  ⛔ 别从列表里的 `sections` 反推：它只带 label，存回去会静默丢掉维度/图/口径。 */
  async function createReportTemplate(baseId, name, structure) {
    /* 🔴 这里⛔ 别再 `JSON.stringify`：`api()` 见到对象**自己会**序列化并补
       `Content-Type`。提前 stringify 一次，发出去的是一个 JSON **字符串字面量**
       （`"{\"base_id\":…}"`）⇒ 服务端 Pydantic 报
       `model_attributes_type` 422，界面只留一句 `[object Object]`。
       这一条断线让「另存一份可改的副本」从上线起**一次都没成功过**。 */
    const r = await api('/api/v1/reports/templates', {
      method: 'POST',
      body: { base_id: baseId, name, structure },
    })
    return await r.json()
  }

  /** 🆕 S4：改自定义模板（`name` / `structure` 各自可选）。出厂模板服务端 400。 */
  async function updateReportTemplate(templateId, patch) {
    const r = await api('/api/v1/reports/templates/' + encodeURIComponent(templateId),
      { method: 'PUT', body: patch })
    return await r.json()
  }

  /** 🆕 S4：删自定义模板。**还被计划引用时服务端 400 并点名**（⛔ 不级联）。 */
  async function deleteReportTemplate(templateId) {
    const r = await api('/api/v1/reports/templates/' + encodeURIComponent(templateId),
      { method: 'DELETE' })
    return await r.json()
  }

  /** 最近的运行记录（按空间隔离）。`reportId` 传空 = 全模板。 */
  async function listReportRuns(reportId = '', limit = 50) {
    const q = '?limit=' + encodeURIComponent(limit)
      + (reportId ? '&report_id=' + encodeURIComponent(reportId) : '')
    const r = await api('/api/v1/reports/runs' + q, { _silent: true })
    const d = await r.json()
    return d.runs || []
  }

  /** 运行记录的**明细**（逐槽位证据）。
   *  🔴 `sections_error` 非空 = 证据读不出来（坏 JSON / 超限截断），⛔ 别当成"零槽位"：
   *  那会让抽屉说「这次每个槽位都成功了」。 */
  async function getReportRun(runId) {
    const r = await api('/api/v1/reports/runs/' + encodeURIComponent(runId), { _silent: true })
    return await r.json()
  }

  /** 指标字典（业务前门：只含**已发布且本角色可见**的指标）。
   *  报告屏用它给槽位做候选 —— ⛔ 别用 `/api/v1/semantic`（那是数据团队的全量配置面，
   *  含草稿指标，且是要权限的）。 */
  async function listMetricDictionary() {
    const r = await api('/api/v1/semantic/dictionary', { _silent: true })
    return await r.json()
  }

  /** 🆕 2026-11-01：绑定预检 —— 「这条指标能不能挂到这个槽位」。
   *  `items = [{metric, dimensions}]`，回 `{results: [{metric, ok, reason}]}`。
   *  🔴 `ok=false` 的 `reason` 要**原样念给用户**（它就是取数时会报的那句）；
   *  ⛔ 别在这里自己判"维度在不在表里"—— 判定在服务端，与真取数共用同一份。 */
  async function checkReportBindings(items) {
    const r = await api('/api/v1/reports/bindings/check',
      { method: 'POST', body: { items }, _silent: true })
    return await r.json()
  }

  /** 🆕 2026-11-05：把一条指标**真跑一次**，回 `{columns, rows, row_count, executed, error}`。
   *
   *  报告屏用它回答一个此前只能靠猜的问题：「这条 SQL 到底返回了哪几列？」
   *  （用户原话：「最好是能基于拿到的数据、或者取出的列，让用户进行选择对应可分组的列」）。
   *
   *  🔴 走 `POST /metrics/query` —— 与报告取数**同一条**实现（RLS 注入、出口脱敏、
   *  结果缓存都在里面）。⛔ 别新开一个"预览"接口：预览和真取数分成两份实现，
   *  迟早一个能跑、一个报错，而用户是在报告发出去之后才发现。
   *  ⚠️ `executed=false` 也要回 —— 「没跑起来」和「跑出来 0 行」是两件事。 */
  async function queryMetricRows(metric, opts = {}) {
    const body = { metric, dimensions: opts.dimensions || [], limit: opts.limit || 50 }
    if (opts.datasource_id) body.datasource_id = opts.datasource_id
    if (opts.db_name) body.db_name = opts.db_name
    if (opts.time_range) body.time_range = opts.time_range
    const r = await api('/api/v1/metrics/query', { method: 'POST', body, _silent: true })
    return await r.json()
  }

  /** 🆕 2026-11-06：**报告屏产出的文件也是附件**（落进创建者的「定期报告」会话），
   *  而「文件」角标此前只在**对话导出**那条路上重算过（`noteExported` /
   *  `trackExportGate`）⇒ 在报告屏生成的文件，「文件」里看得见、角标却一直是旧数。
   *  用户报障原话：「调度主页生成的文件有角标，报告页面生成的没有」。
   *
   *  🔴 与对话那条**同一条纪律**：拿服务端列表**重算**，⛔ 不是本地 `+1` ——
   *  `ok=false`（导出失败 / 生成了但没能归档）时服务端本来没有新行，重算出来自然是旧数。
   *  ⚠️ 不 `await`：角标晚一拍出现可以接受，⛔ 不让它拖住「生成完成」的渲染；
   *  读失败在 `syncFilesUnread` 内部自己吞掉（保持原值），不会外抛。 */
  function noteReportSaved(out) {
    if (out && out.ok) void syncFilesUnread()
  }

  /** 立刻生成一份。
   *  🔴 **`ok=false` 也可能是 HTTP 200**（服务端 docstring 明写）：`error` 是给人看的原因
   *  （"导出失败" / "生成了但没能归档"）。⛔ 别只判 HTTP 状态 —— 那会把"没有产物"
   *  当成功展示，而用户去「文件」屏找不到东西。 */
  async function reportGenerate(body) {
    const r = await api('/api/v1/reports/generate', { method: 'POST', body })
    const out = await r.json()
    noteReportSaved(out)
    return out
  }

  /** 🆕 自由生成：**不选模板**，按目标卡现场规划。`preview=true` 只回规划树。
   *  🔴 两步是**两颗按钮**：先看规划（`preview`），确认后再真出件 —— 一次直接出件
   *  的话，用户要等几十秒才知道模型打算写哪些章，而这段时间他改不了任何东西。 */
  async function reportFreePreview(body) {
    const r = await api('/api/v1/reports/free', { method: 'POST', body: { ...body, preview: true } })
    return await r.json()
  }

  /** 自由生成 · 真出件。返回体与 `reportGenerate` 同形（另带 `plan` / `time_range`）。
   *  🔴 同样 **`ok=false` 也可能 HTTP 200**。 */
  async function reportFreeGenerate(body) {
    const r = await api('/api/v1/reports/free', { method: 'POST', body: { ...body, preview: false } })
    const out = await r.json()
    noteReportSaved(out)   // 同 `reportGenerate`：产物是附件 ⇒ 角标要重算
    return out
  }

  /** 🆕 2026-11-04 自由生成 · 参考报告：上传一份既有报告 ⇒ 服务端只回**提纲**
   *  （章节标题 + 每节开头一句，≤6k 字）。
   *  🔴 原文**不落库、也不回前端**：数字一律不采信（要按本空间数据重算），
   *  所以存下来只会多出一个"谁能删、谁能看"的问题。界面拿到的是摘要，⛔ 当全文用。
   *  ⚠️ 字段名是 `file`（单数）：后端形参就是 `File(...)`，⛔ 不是附件的 `files`。
   *  ⚠️ 400 的 `detail` 是给人看的原因（"这份文件解析不了：…"），由 `api()` 抛出。
   */
  async function reportFreeReference(file) {
    const form = new FormData()
    form.append('file', file)
    const r = await api('/api/v1/reports/free/reference', { method: 'POST', body: form })
    return await r.json()
  }

  /** 🆕 AI 润色（自由生成目标卡上的魔法棒）。`mode` 决定提示词口径：
   *  `decision` = 「支撑什么决策」那句 / `prompt` = 补充偏好。
   *  🔴 只回文本，**不落库、不进历史**（与 `/polish-text` 的既有语义一致）；
   *  写回哪一格由调用点决定 —— 这里 ⛔ 不碰任何界面状态。 */
  async function polishReportText(text, mode) {
    const r = await api('/api/v1/polish-text', { method: 'POST', body: { text, mode } })
    return await r.json()
  }

  /** 🆕 屏上预览：只取数 + 画图，**不落运行记录、不导出、不发信**。
   *  ⚠️ 也没有叙述（那一项是一次模型调用）—— 界面必须如实写这一句。 */
  async function reportPreview(body) {
    const r = await api('/api/v1/reports/preview', { method: 'POST', body })
    return await r.json()
  }

  async function listReportPlans() {
    const r = await api('/api/v1/reports/plans', { _silent: true })
    const d = await r.json()
    return d.plans || []
  }

  /** 把刚生成的报告直接发给收件人。🔴 回的是**逐人结果**（`failed>0` 也可能 200）——
   *  服务端 SMTP 没配时不会抛错，只会给每个收件人一句原因。 */
  async function deliverReport(body) {
    const r = await api('/api/v1/reports/deliver', { method: 'POST', body })
    return await r.json()
  }

  /** 本空间现在发不发得出邮件 ⇒ `{ready, reason}`。
   *  🔴 服务端按「设置页 → .env」逐字段回落算出来的（`smtp_status()`）；
   *  ⛔ 别在前端读 `GET /email-schedule` 的 `smtp_host` 自己判空 —— 那只反映设置页那份，
   *  `.env` 配好的空间会被误报成"未配置"。 */
  async function reportMailStatus() {
    const r = await api('/api/v1/reports/mail-status')
    return await r.json()
  }

  async function createReportPlan(body) {
    const r = await api('/api/v1/reports/plans', { method: 'POST', body })
    return await r.json()
  }

  /** 🆕 7c：按计划**立刻跑一次**（`admin`+）。
   *  🔴 回的是**这一次的运行结果**（`ok=false` 也可能 200）—— 它**不写计划行**，
   *  也不发信：计划上那两个状态字段答的是"定时那一次怎么样"，
   *  被手工试跑覆盖之后「上周它到底跑没跑」就查不出来了。
   *  🔴 产物按**创建者**作用域归档 ⇒ 点按钮的人不是创建者时，`run_id` 能看、文件不一定拿得到。 */
  async function runReportPlan(planId) {
    const r = await api('/api/v1/reports/plans/' + encodeURIComponent(planId) + '/run',
      { method: 'POST' })
    const out = await r.json()
    /* 同上；⚠️ 产物按**创建者**归档 ⇒ 点按钮的人不是创建者时，这次重算只统计
       他自己看得到的文件（服务端列表本来就是按当前用户取的，不会串号）。 */
    noteReportSaved(out)
    return out
  }

  /** 改计划。⚠️ `created_by`（执行身份）**改不了** —— 服务端结构上就没这个字段
   *  （`ReportPlanPatch`），前端也别把当前用户塞进去假装能改。 */
  async function updateReportPlan(planId, patch) {
    const r = await api('/api/v1/reports/plans/' + encodeURIComponent(planId),
      { method: 'PUT', body: patch })
    return await r.json()
  }

  async function deleteReportPlan(planId) {
    const r = await api('/api/v1/reports/plans/' + encodeURIComponent(planId),
      { method: 'DELETE' })
    return await r.json()
  }

  /* 🆕 ④ 叙述层：**只剩平台红线**（只读）。

     🔴 2026-10-31（用户：「这个口味就是文风」）：「文风提示词」整层下线 ——
     原来的 `listReportPrompts` / `getReportPrompt` / `createReportPrompt` /
     `updateReportPrompt` 与后端 `/api/v1/reports/prompts*` 一并删除，⛔ 别接回来。
     叙述现在只走「① 合规红线 + ③ 口味」；口味本身是计划上的一个键，不需要模板。

     红线**必须由服务端给**：前端写死一份 ⇒ 改了 `report/narrative.py::REDLINE`
     屏上还是旧的，而屏上正是**用户学习它**的地方。 */

  /** 平台红线原文与口味长度上限 ⇒ `{redline, max_tone_chars}`。 */
  async function getReportNarrative() {
    const r = await api('/api/v1/reports/narrative', { _silent: true })
    return await r.json()
  }

  /* ── 🆕 报告向导（批 4b 的界面用）—— 问卷 → 候选 → **每条真跑一次**。
     ⚠️ 三条都是只读（`_silent: true`），但 `reportWizardCandidates` **不是白读**：
     服务端会为每条候选真执行一句限行 SQL（要过 RLS / 列权限 / 成本闸门），
     耗时与"跑几次查询"成正比 ⇒ 那条**不 `_silent`**，让顶栏亮一下。 */

  /** 问卷可选项：业务对象（已按**列级权限**裁过）+ 时间粒度 + 常用受众。 */
  async function reportWizardOptions() {
    const r = await api('/api/v1/reports/wizard/options', { _silent: true })
    return await r.json()
  }

  /** 某张表的列（问卷第 3/4 题的候选）。表不在可见范围 ⇒ 服务端 404 = 抛错。 */
  async function reportWizardColumns(object) {
    const q = '?object=' + encodeURIComponent(object || '')
    const r = await api('/api/v1/reports/wizard/columns' + q, { _silent: true })
    return await r.json()
  }

  /** 生成候选。🔴 回体里每条都带 `preview`：**`ok=false` 也可能是 HTTP 200**，
   *  失败原因在 `preview.reason`（表达式不合法 / 表不可见 / 执行失败）。
   *  ⛔ 别按 HTTP 状态判"这一步成功" —— 那会把 8 条全跑不通当成 8 条都能用。 */
  async function reportWizardCandidates(body) {
    const r = await api('/api/v1/reports/wizard/candidates', { method: 'POST', body })
    return await r.json()
  }

  /** 🆕 批 5：把确认的候选**落成指标**，并拿回结构（`spec_override`）、`slot_meta` 与 `bindings`。
   *  🔴 这一条**会写语义库**（草案 → 口径），所以它 ⛔ 不带 `_silent`：顶栏必须亮。
   *  ⚠️ 它**不建计划** —— 计划仍走 `createReportPlan` / `updateReportPlan` 那一条写路径，
   *  用户能先看一眼结构和绑定再存。 */
  async function reportWizardConfirm(body) {
    const r = await api('/api/v1/reports/wizard/confirm', { method: 'POST', body })
    return await r.json()
  }

  /* ══════════════════════════════════════════════════════════════════════════
     效果评估（批 12）—— `GET·POST /api/v1/admin/agent/eval/…`，**仅超管**。

     🔴 与上面 `agentStats` **一条相反的纪律**：那一屏是**全平台**口径（所以接口刻意
     不传租户），这一组**跑在你自己的空间里**（服务端取调用者的认证结果，⛔ 不接受
     传租户进去）。回放会真的烧模型配额、按调用者身份读业务数据 ⇒ 边界必须收在空间内。
     界面上也必须把这件事说出来（`EvalView.vue` 顶部那条横幅）。
     ⚠️ 别因为"都是超级管理员看的屏"就把两处的口径统一 —— 方向相反是**故意的**。

     ⚠️ 全部走 `_silent: true` 的理由与 `listUploadedSkills` 同：这一屏自己有 loading
     三态，再顶一条全局进度条是在为同一件事亮两次灯。**唯一的例外是发起回放** ——
     它是一次会花钱的写操作，顶栏亮一下是"它在干活"的唯一反馈。 */

  /** 评估集列表。 */
  async function evalListSets() {
    const r = await api('/api/v1/admin/agent/eval/sets', { _silent: true })
    return await r.json()
  }

  /** 一个评估集 + 它的用例（按 `seq`）。 */
  async function evalGetSet(id) {
    const r = await api('/api/v1/admin/agent/eval/sets/' + encodeURIComponent(id),
                        { _silent: true })
    return await r.json()
  }

  /** 新建评估集（`questions` 可空：先建集、之后再从历史挑）。 */
  async function evalCreateSet(name, note, questions) {
    const r = await api('/api/v1/admin/agent/eval/sets', {
      method: 'POST', body: { name, note, questions }, _silent: true,
    })
    return await r.json()
  }

  /** 追加用例。⚠️ 超上限时服务端回 400 + 人话 `detail`，调用点原样显示。 */
  async function evalAddCases(id, questions) {
    const r = await api('/api/v1/admin/agent/eval/sets/' + encodeURIComponent(id) + '/cases', {
      method: 'POST', body: { questions }, _silent: true,
    })
    return await r.json()
  }

  /** 「从历史挑」的取源：本空间最近被问过的问题。
   *
   *  🔴 `note` **必须一起拿回来显示**（它说明"只列出出过答案的那些"）——
   *  服务端发的口径是唯一真值，⛔ 别在前端自己重写一句。 */
  async function evalRecentQuestions(limit) {
    const r = await api('/api/v1/admin/agent/eval/questions'
      + (limit ? '?limit=' + encodeURIComponent(limit) : ''), { _silent: true })
    return await r.json()
  }

  /** 某个评估集上的历次回放。 */
  async function evalListRuns(setId) {
    const r = await api('/api/v1/admin/agent/eval/sets/' + encodeURIComponent(setId) + '/runs',
                        { _silent: true })
    return await r.json()
  }

  /** 发起一次回放。**唯一不过 `_silent` 的一条** —— 它要花钱，顶栏必须亮。
   *
   *  ⚠️ 没有 `repeat`：v1 恒 R=1，界面写死，⛔ 别加一个会被服务端静默忽略的下拉框。 */
  async function evalStartRun(setId, payload) {
    const r = await api('/api/v1/admin/agent/eval/sets/' + encodeURIComponent(setId) + '/runs', {
      method: 'POST', body: payload,
    })
    return await r.json()
  }

  /** 一次回放的进度（`done_items` / `total_items` / 四态）。 */
  async function evalGetRun(runId) {
    const r = await api('/api/v1/admin/agent/eval/runs/' + encodeURIComponent(runId),
                        { _silent: true })
    return await r.json()
  }

  /** 请求中止。⚠️ 回 `stopped: false` **不等于没在跑**（可能在另一个副本上）——
   *  见 `admin/agent_routes.py::eval_stop_run` 那段注释，界面上别把它读成"已经停了"。 */
  async function evalStopRun(runId) {
    const r = await api('/api/v1/admin/agent/eval/runs/' + encodeURIComponent(runId) + '/stop', {
      method: 'POST', _silent: true,
    })
    return await r.json()
  }

  /** 删掉一次回放（连同它的全部条目与人评分）。
   *
   *  🔴 **进行中的回放删不掉**：服务端 409（执行体还在写条目，删完会留下孤儿行）
   *  —— 界面那颗按钮在 `running` 时就是 disabled（`EvalView.vue::canDelete`），
   *  这条 409 是**权威判据**，⛔ 别把它读成"前端漏拦了"。
   */
  async function evalDeleteRun(runId) {
    const r = await api('/api/v1/admin/agent/eval/runs/' + encodeURIComponent(runId),
                        { method: 'DELETE', _silent: true })
    return await r.json()
  }

  /** 一次回放的单组成效（分桶 / 三态 / 数值并列）。 */
  async function evalReport(runId) {
    const r = await api('/api/v1/admin/agent/eval/runs/' + encodeURIComponent(runId) + '/report',
                        { _silent: true })
    return await r.json()
  }

  /** 两次回放逐条配对。`a` / `b` 必须同属一个评估集，否则服务端 400。 */
  async function evalCompare(a, b) {
    const r = await api('/api/v1/admin/agent/eval/compare?a=' + encodeURIComponent(a)
      + '&b=' + encodeURIComponent(b), { _silent: true })
    return await r.json()
  }

  /** 🆕 人工评分（`POST /eval/items/{item_id}/rating`，**仅超管**）。
   *
   *  `rating` = `good` / `fair` / `bad`；**空串 = 清除**。
   *  🔴 评分落在**一条答案**上（item），⛔ 不是配对 —— 同一答案在任意两次对比里
   *  看到时是同一份判断。服务端只存人的判断并计数，⛔ 不算胜负。
   */
  async function evalRateItem(itemId, rating) {
    const r = await api('/api/v1/admin/agent/eval/items/' + encodeURIComponent(itemId)
      + '/rating', { method: 'POST', body: { rating: rating || '' }, _silent: true })
    return await r.json()
  }

  /** 🆕 已装技能清单（`GET /api/v1/admin/agent/skills`，**仅超管**）。
   *
   *  🔴 回的是**三个东西**，⛔ 不是一个数组：`skills` / `problems` / 三个上限
   *  （`max_skills` / `max_description_chars` / `max_body_chars`）。上限**必须从服务端拿**，
   *  在界面里写死一份 = 第二个事实源，后端一改那边就开始说谎。
   *  ⚠️ `problems` 是「盘上有目录、却没能成为一条技能」的原因 —— 没有它，
   *  用户会以为"我传过了"，而实际是某个字节让它没读出来（同 `catalog.unknown_ids`）。
   *
   *  ⚠️ 用 `_silent`：它是一次快速的目录扫描，而这一屏自己有 loading 三态
   *  —— 再顶一条全局进度条是在为同一件事亮两次灯。 */
  async function listUploadedSkills() {
    const r = await api('/api/v1/admin/agent/skills', { _silent: true })
    return await r.json()
  }

  /** 上传一个技能包（`POST .../skills/upload?overwrite=`）。
   *
   *  🔴 **不过 `_silent`**：这是本模块最重的一次请求（几十 MB 的 zip、服务端还要
   *  两遍法校验 + 落盘），顶栏那条进度条是"它在动，别急着点第二次"的一个反馈。
   *  ⚠️ `overwrite` 走**查询串**（后端是 `bool` 查询参），⛔ 别塞进 FormData。
   *  ⚠️ 不设 `Content-Type`：`api()` 对 `FormData` **刻意跳过**那一步 —— 手写一个
   *  `multipart/form-data` 会丢掉 `boundary`，服务端直接解不出文件。 */
  async function uploadSkillZip(file, overwrite) {
    const form = new FormData()
    form.append('file', file)
    const r = await api(
      '/api/v1/admin/agent/skills/upload?overwrite=' + (overwrite ? 'true' : 'false'),
      { method: 'POST', body: form })
    return await r.json()
  }

  /** 卸载一条已装技能（`DELETE .../skills/{id}`，**真删盘上的目录**）。
   *  ⚠️ 它**不检查引用面** —— 正勾着它的空间会变成「勾了但平台没有这条」，
   *  这是 `uploaded.uninstall` 的拍板，界面上有一句话交代（`SkillUploadView.vue` 底部）。
   *  ⚠️ `_silent`：删目录是瞬时的，行内的二次确认就是它的全部反馈。 */
  async function uninstallSkill(id) {
    await api('/api/v1/admin/agent/skills/' + encodeURIComponent(id),
              { method: 'DELETE', _silent: true })
  }

  /** 🆕 下载一条已装技能的**原样** zip（`GET .../skills/{id}/export`）。
   *
   *  🔴 **文件名以服务端为准**（`Content-Disposition`），⛔ 别在界面里按
   *  `${id}-${version}.zip` 再拼一份：那就成了第二个事实源 —— 服务端哪天改了命名
   *  规则，界面照样绿、而"下载下来的那个文件叫什么"没人再管。取不到时才兜底。
   *
   *  ⚠️ 返回 `{ blob, filename }` 而**不是** Response 本身：`Content-Disposition`
   *  不是 CORS 安全列表里的头，视图侧要读它就得知道这一层 —— 由 store 收口。
   *  ⚠️ `_silent`：一次导出是本地目录打包，行内按钮自己就是反馈。
   */
  async function exportSkillZip(id) {
    const r = await api(
      '/api/v1/admin/agent/skills/' + encodeURIComponent(id) + '/export',
      { _silent: true })
    const cd = r.headers.get('content-disposition') || ''
    const m = /filename="([^"]+)"/.exec(cd)
    return { blob: await r.blob(), filename: m ? m[1] : (id + '.zip') }
  }

  /** 单条任务（含待决的人工确认）。`grant_id` 已由服务端剥掉 —— 前端永远不需要它。 */
  async function getTask(id) {
    const r = await api('/api/v1/agent/tasks/' + encodeURIComponent(id), { _silent: true })
    return await r.json()
  }

  /** 🆕 按**任务**维度回放轨迹（`GET /agent/tasks/{id}/trace`）。
   *
   *  🔴 它是**两条互补的数据、不是一条**，调用方⛔ 不许把它们并成一条时间线：
   *   · `turns` —— **轮次级**，来自 `agent_turns`，而它**只记成功返回的工具调用**
   *     （中断的任务连轮次行都没有 ⇒ 这里会是 `[]`，这是**已知**的一条路径）；
   *   · `interrupted_snapshot` —— **中断那一刻**的步级状态（六档 `state`，说得出
   *     「这一步没跑完」），**或 `null`**。
   *   服务端把这两条分别标注好了（键名刻意长），前端照它的分层渲染即可。
   *   ⚠️ 库里对每个任务只留**最新一份**快照（unique 索引 + upsert 覆盖）⇒ 第二次中断
   *   会抹掉第一次；这条缺口是登记过的，不是本屏能补的。
   *
   *  ⚠️ 用 `_silent`：它是**展开折叠区时才取**的旁路数据（用户可能压根不展开），
   *  为它亮一次全局忙碌条是在为一个没发生的动作付代价。失败由调用点就地显示。
   */
  async function getTaskTrace(id) {
    const r = await api(`/api/v1/agent/tasks/${encodeURIComponent(id)}/trace`, { _silent: true })
    return await r.json()
  }

  /** 暂停 / 终止 / 恢复。
   *
   * ⚠️ `resume` **只对 `paused` 有效**：`waiting_human` 的出口是「批准/拒绝」
   * （服务端的 CAS 谓词是分开写死的）—— 拿恢复去放行一条待决任务，
   * 等于让一次**没有人批准过**的高危调用被重放。调用方**不许**给
   * `waiting_human` 渲染恢复按钮（`TaskCard.vue` 里那一处有完整交代）。 */
  async function controlTask(id, kind) {
    const r = await api(`/api/v1/agent/tasks/${encodeURIComponent(id)}/${kind}`,
                        { method: 'POST', _silent: true })
    return await r.json()
  }

  /** 🆕「在场」心跳：告诉服务端**有人正看着这条任务**。
   *
   *  🔴 它是"该不该推完成提醒"这件事的**唯一输入**（服务端 `alerts/task_notice.py`
   *  读 `last_viewed_at` 判在不在场）。服务端从 SSE 那侧**永远查不到**连接还在不在
   *  （uvicorn 断连是静默丢弃、也不取消任务）⇒ 只能由客户端主动落库。
   *  ⚠️ **调用方必须是"真的在看"的那一屏**（今天只有对话屏，见它的调用点）。
   *  在任务列表屏也打一次，会把「在场」的定义悄悄放宽成「打开过这个页面」，
   *  那样终局通知就再也不会发出去了。
   *
   *  ⚠️ 失败**一路吞掉**：它是一条**旁路事实**，丢了只会让通知更容易被推出去
   *  （fail-open 方向），不值得弹提示、更不该让轮询跟着断。
   *  ⚠️ 用 `_silent` 且不复用 `api()` 的抛错路径 —— 见上句；
   *  404（任务已不在作用域）也同样是"这一跳没意义"，由 `pollTask` 去收那个尾。 */
  async function markViewed(id) {
    try {
      await api(`/api/v1/agent/tasks/${encodeURIComponent(id)}/viewed`,
                { method: 'POST', _silent: true })
    } catch (e) { /* 旁路事实，失败不管 */ }
  }

  /** 🆕「跳过等待，继续」—— 只对 `waiting_event` 有效。
   *
   *  🔴 服务端走的是**与自动唤醒同一条路**（同一把 CAS），所以它没有"另一套语义"：
   *  成功即代表执行体已经接回去了。放行之后的采集状态记为**未知**，
   *  调用方文案⛔ 不许说成"采集已完成"。
   *  🔴 它**不取消**那条采集任务（采集照跑完，数据落在采集侧）。 */
  async function skipWait(id) {
    const r = await api(`/api/v1/agent/tasks/${encodeURIComponent(id)}/skip-wait`,
                        { method: 'POST', _silent: true })
    return await r.json()
  }

  /** 🆕「终止采集」—— 停掉这条任务正在等的那条 crawl run（2026-09-28）。
   *
   *  🔴 它走的是**采集屏那个终止按钮的同一个函数**（`crawl.runner.request_signal`），
   *  所以采集侧的收尾一样：已抓部分 `_persist_partial` 落库，终局 = `cancelled`。
   *  ⚠️ 与「跳过等待，继续」方向相反：那个是**放弃等待**（采集照跑），这个是**停掉采集**
   *  （对话立刻被唤醒，模型拿到的 outcome 是「已被终止」）。
   *  🔴 服务端返回的是 `"stopping"`（已受理，引擎在下一个页边界才收手）——
   *  调用方文案⛔ 不许说成"已终止"，状态由轮询回读。 */
  async function stopAwaitedRun(id) {
    const r = await api(`/api/v1/agent/tasks/${encodeURIComponent(id)}/await-stop`,
                        { method: 'POST', _silent: true })
    return await r.json()
  }

  /** 人工确认（HITL）。返回体里的 `resumed` 才是「这一票有没有把执行体接回去」——
   *  `false` 时决定**已经生效**（重试只会拿到 409「已经决过了」），所以文案要说
   *  「已生效但没接回执行体」，⛔ 不能说「请重试」。 */
  async function decideTask(id, decisionId, approve) {
    const r = await api(
      `/api/v1/agent/tasks/${encodeURIComponent(id)}/decisions/${encodeURIComponent(decisionId)}`
      + (approve ? '/approve' : '/reject'),
      { method: 'POST', _silent: true })
    return await r.json()
  }

  /** 轮询一条任务直到它进入终态。**返回停止函数**（组件卸载时必须调）。
   *
   * 🔴 停止函数必须被调用：不调的话组件卸载后回调仍会去写已经脱离的响应式对象，
   * 而且定时器会一直打服务端。本仓既有教训是「任务被 GC 掉」那一类**静默**
   * 失效 —— 这里反过来，漏掉的表现是**永远在打接口**（账单上看得见，界面上没有）。
   *
   * ⚠️ 失败**不终止轮询**：一次网络抖动不该让界面永久停在「进行中」。
   * 连续失败到 `giveUpAfter` 次才停 —— 那时把最后一次的错抛给调用方去显示。
   *
   * 🔴 **`onEnd(row, err)` 的三档不是同义词，调用方必须分**（`err.reason`）：
   *   · `row` 非空            ⇒ 真的进终态了，`row` 是权威行；
   *   · `err.status === 404`  ⇒ 这条任务**不在我的作用域里了**（换账号 / 被清）。
   *        ⛔ 这是**唯一**能断言「它不在了」的一档；
   *   · `err.reason` 是 `timeout` / `unreachable` ⇒ **只说明这一路轮询停了**，
   *        任务很可能**还在服务端活着**（一条 `waiting_human` 天生会等很久 ——
   *        等到超时是**正常**的）。把这一档也当成"没了"，界面就会对着一条
   *        正等着人点头的任务说「查不到了」，并把那张带「批准」按钮的卡抹掉。
   *        所以这一档**必须留着卡片**，只说「自动刷新停了」。 */
  function pollTask(id, { onTick, onEnd } = {}, opts = {}) {
    const interval = opts.interval || 1500
    const limitMs = opts.timeoutMs || 20 * 60 * 1000
    const deadline = Date.now() + limitMs
    let stopped = false
    let misses = 0
    let timer = null

    const tick = async () => {
      if (stopped) return
      try {
        const row = await getTask(id)
        misses = 0
        if (stopped) return
        onTick && onTick(row)
        if (isTerminal(row.status)) { stopped = true; onEnd && onEnd(row); return }
      } catch (e) {
        misses++
        // 404：已经不在我的作用域里了，再轮下去只会一直 404，直接收工。
        if (e && e.status === 404) {
          stopped = true
          onEnd && onEnd(null, e)
          return
        }
        if (misses >= 5) {
          stopped = true
          const err = new Error(`连续 ${misses} 次没读到状态`)
          err.reason = 'unreachable'   // ⚠️ 不等于「它不在了」，见上面那段
          onEnd && onEnd(null, err)
          return
        }
      }
      if (Date.now() > deadline) {
        stopped = true
        const err = new Error(`已连续轮询 ${Math.round(limitMs / 60000)} 分钟`)
        err.reason = 'timeout'         // ⚠️ 同上
        onEnd && onEnd(null, err)
        return
      }
      timer = setTimeout(tick, interval)
    }
    /* 🔴 第一跳**立即**（`setTimeout 0`，不是等一个 `interval`）：调用方都是在
       "状态刚变了"的那一刻起轮的（收到 `paused` 帧 / 流断了），那时手里那张卡
       还是**帧里那点字段拼的**（没有待决项 ⇒ 一条 `waiting_human` 的任务会有
       最多一个 `interval` 长的时间显示着「等你确认」却**没有批准按钮**）。
       ⚠️ 用 `setTimeout 0` 而不是直接 `tick()`：调用方是在本函数**返回之后**
       才把停止函数记进它自己的表里（`polls.set(...)`），而 `onEnd` 会去删那一条
       —— 同步跑完的话顺序就反了：表里留下一条**已经结束**的登记，
       之后 `watchTask(id)` 见"已经在轮"就早退 ⇒ **那条任务再也不会被轮询**。 */
    timer = setTimeout(tick, 0)

    return () => { stopped = true; if (timer) clearTimeout(timer) }
  }

  return { activeTab, graphPrefill, graphClusters, graphClustersTruncated,
           graphNodesById, graphEdges, graphRunInfo,
           toasts, busy, moduleOn, tools, toolsNote, toolsLoaded, toolsFailed,
           builtinCatalog, extCatalog, extCatalogLoaded,
           agentCfg, kbList, kbLoaded, loadAgentConfig, loadKbs, saveAgentConfig,
           agentPrompt, promptSave, loadAgentPrompt, saveAgentPrompt, rollbackAgentPrompt,
           canConfigureExternal, role, level, cfgSave, tenantId, tenantName, username,
           filesUnread, syncFilesUnread, markFilesSeen, newFileIds, noteExported,
           conversationId, loadConversation, newConversation,
           listConversations, switchConversation, renameConversation, removeConversation,
           clearMemories,
           listAttachments, listMyFiles, uploadAttachments, deleteAttachment,
           getAttachmentShare, createAttachmentShare, revokeAttachmentShare,
           detachAttachments, attachmentUrl, attachmentInlineUrl, attachmentBlob,
           prepareAttachmentRender, attachmentRenderUrl,
           reportRunFileUrl,
          loadAttachmentText, saveAttachmentText, saveAttachmentCell, transcribeAudio,
           listTasks, getTask, getTaskTrace, controlTask, skipWait, stopAwaitedRun, markViewed,
           agentStats,
           listReportTemplates, listMaps, listReportRuns, reportGenerate, reportPreview,
           reportFreePreview, reportFreeGenerate, reportFreeReference, polishReportText,
           createReportTemplate, updateReportTemplate, deleteReportTemplate,
           listReportPlans, createReportPlan, updateReportPlan, deleteReportPlan,
           runReportPlan,
           deliverReport, reportMailStatus,
           getReportNarrative,
           getReportRun, listMetricDictionary, checkReportBindings, queryMetricRows,
           reportWizardOptions, reportWizardColumns, reportWizardCandidates,
           reportWizardConfirm,
           evalListSets, evalGetSet, evalCreateSet, evalAddCases, evalRecentQuestions,
           evalListRuns, evalStartRun, evalGetRun, evalStopRun, evalDeleteRun, evalReport,
           evalCompare, evalRateItem,
           listUploadedSkills, uploadSkillZip, uninstallSkill, exportSkillZip,
           decideTask, pollTask,
           forceLogin, t, api, bootstrap, loadTools }
})
