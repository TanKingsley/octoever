/* ===== OctoEver Icons — 细线风格 18px =====
   与 frontend-extraction / frontend-crawl / static/js/icons.js 同一套画法（逐字同形），
   但**只收本模块真正用得到的那几个** —— 抄全量只会让以后「改了主仓图标」的人
   以为这里也会跟着变。新增图标时从主仓 icons.js 原样拷过来，别自己画。 */
const I = d => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round" style="width:18px;height:18px;vertical-align:middle;flex-shrink:0">${d}</svg>`

export const Icons = {
  // 「智能调度」的图标：`robot`（圆角方头 + 两只圆眼 + 一条嘴线）。
  // 🆕 2026-09-29 用户拍板：把原来的 `brain`（脑）换掉。三处引用（侧栏「对话」那一项、
  //    助手头像、「模型思考」行首）一起换 —— 同一个字形在同一模块里只能有一个意思。
  // ⚠️ 换掉的是**本模块**的 `brain`，⛔ 不是主仓那个：主仓 `static/js/icons.js` 里
  //    `brain` 仍在用，且那两处**不属于智能调度** —— 门户「LLM 设置」tab（`app.js:3215`）
  //    与「洞察 Prompt 模板」弹窗标题（`app.js:2104`）⇒ 改主仓那个字形会把它们一起涂掉。
  // 🔴 侧栏默认是 50px **纯图标态**（无文字），所以换字形时判据是「与另外几个互不相似」：
  //    `select`（敞口框+大勾，它接替了 `list`/`todo`）/ `tool`（扳手）/ `nodes`（三圆+连线）
  //    / `activity`（折线+点）—— 宽矩形头 + 两点与这几个都不同形。
  //    见 `docs/agent-workbench-design.md` §6 那条。
  // 从主仓 `static/js/icons.js` 的 `robot` **逐字拷来**（本文件的既定规矩，别自己画）。
  // ⚠️ 本模块的 `brain` 随之**删掉**（换完之后零引用）—— 照上面 `logout` 那条先例：
  //    本模块的规矩是「只收真正用得到的」，⛔ 别当"以后可能要用"留着一份没人引用的字形。
  robot:    I('<rect x="3" y="7" width="18" height="12" rx="3"/><circle cx="8.5" cy="13" r="1" fill="currentColor" stroke="none"/><circle cx="15.5" cy="13" r="1" fill="currentColor" stroke="none"/><path d="M8 19h8"/>'),
  // 聊天气泡里的**用户侧**头像（与上面 `robot` 是同一对）。
  // 🆕 2026-09-29 用户问「用户侧的头像，也就是 svg 能换一个吗」。
  // 🔴 原来这一侧用的是 `doc`（文稿），而 `doc` 在本产品里是**「知识库」的意思** ——
  //    门户顶栏通往 `/docs` 的入口就是它（`static/js/app.js:168`），本模块里还兼着
  //    「导出」（`ToolsView.vue`）与配置屏标题（`AgentConfigPanel.vue`）。
  //    ⇒ 一个提问的人顶着「知识库」站在这儿，不只是不好看，是**同一个字形在两个
  //    意思之间串了** —— 正是本文件头上那条「同一形状两颗键」的毛病（见 `pause` 那条）。
  // 换成 `user`（圆头 + 肩线）：这**本来就**是本产品表示「人 / 账号」的那颗字形 ——
  //    门户顶栏通往 `/user` 的入口、成员列表、修改密码弹窗标题、工单提交人全用它
  //    （`app.js:170 / 1779 / 3057 / 3654`）。与助手侧的 `robot`（机器头）正好成对：
  //    **人是人、机器是机器**，一眼分得开（侧栏那条「五形互不相似」的判据不管这里）。
  // 从主仓 `static/js/icons.js` 的 `user` **逐字拷来**（本文件的既定规矩，别自己画）。
  // ⚠️ `doc` **不删** —— 上面那三处仍在用（与 `brain` / `logout` 那两条「换完零引用
  //    就删」的情形不同）。
  user:     I('<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>'),
  tool:     I('<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.8-3.8a6 6 0 0 1-7.9 7.9l-6.9 6.9a2.1 2.1 0 0 1-3-3l6.9-6.9a6 6 0 0 1 7.9-7.9l-3.8 3.8z"/>'),
  send:     I('<path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z"/>'),
  stop:     I('<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>'),
  check:    I('<polyline points="20 6 9 17 4 12"/>'),
  close:    I('<path d="M18 6L6 18M6 6l12 12"/>'),
  alert:    I('<circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="13"/><circle cx="12" cy="16" r=".5" fill="currentColor" stroke="none"/>'),

  // 🆕 2026-10-01：左栏分组**标题右侧**那个"悬浮看说明"的图标（`.cfg-hint`，见
  //    `AgentConfigPanel.vue` 的提示词 / 知识库两组）。⚠️ 它**只悬浮**、不可点 ——
  //    ⛔ 别拿 ExtView 那个 `?` 来顶：那个是**可点**的 toggle，同一个字形在本模块里
  //    只能有一个交互含义。⚠️ 与上面的 `alert`（圈 + 叹号）在 18px 下形状相近，但
  //    **点/线位置相反**（alert 点在下、info 点在上）—— 已按本文件既有规矩**渲 50px
  //    并排看过再定**，且两者不在同一列出现（alert 用在中栏横幅）。
  // 从主仓 `static/js/icons.js:178` 的 `info` **逐字拷来**（本文件既定规矩，别自己画）。
  info:     I('<circle cx="12" cy="12" r="9"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/><circle cx="12" cy="7.5" r=".8" fill="currentColor" stroke="none"/>'),
  lock:     I('<rect x="3" y="11" width="18" height="10" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>'),
  database: I('<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.7 4 3 9 3s9-1.3 9-3V5"/><path d="M3 12c0 1.7 4 3 9 3s9-1.3 9-3"/>'),
  doc:      I('<path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/>'),
  folder:   I('<path d="M3 6a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6z"/>'),
  refresh:  I('<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>'),
  history:  I('<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 15"/>'),
  // 🔴 2026-09-29：**侧栏「任务」那一项改用下面的 `select` 了**，这颗键现在只剩
  //    对话屏「任务」区标题在用（`ChatView.vue` 的 `.chat-tasks-head`，13px 内联在
  //    「任务」两个字旁边）。⚠️ 那两处**是同一个词**，所以两边用不同字形这件事
  //    是**已知的**、登记在案的；要不要一起收成 `select` 等用户拍板（13px 下那颗
  //    的敞口框 + 大勾比这三横线密，这也是没有顺手一起换的理由）。
  // ⛔ 别用时钟/历史替它：那一屏列的是**还在动**的任务，历史复盘在驾驶舱（`/admin`）
  //    —— 图标跟着语义走，别让两者在界面上长得一样。
  list:     I('<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><circle cx="3.5" cy="6" r="1.2" fill="currentColor" stroke="none"/><circle cx="3.5" cy="12" r="1.2" fill="currentColor" stroke="none"/><circle cx="3.5" cy="18" r="1.2" fill="currentColor" stroke="none"/>'),
  // 侧栏「任务」那一项（2026-09-29 用户拍板，原先是 `list`）：「贴合任务的语义」。
  // 主仓里**字面就叫 `select`** 的那颗：方框的**右上角是敞口的**，一个大对勾从缺口里
  // 穿出去 —— 也是 50px 下与另外四个轮廓差得最开的一颗。
  // ⛔ 上一版用的 `todo`（框里两个小折勾）**用户当天又换掉了** ⇒ 那一颗随之**删掉**
  //    （零引用就删，照 `logout` / `brain` 的先例，⛔ 别当"以后可能要用"留着）。
  // ⚠️ 侧栏默认是 **50px 纯图标态**（无文字，见 `App.vue`），所以判据是**与另外四个
  //    互不相似**：`robot`（宽方框 + 两点 + 嘴线）/ `tool`（扳手）/ `nodes`（三圆+连线）
  //    / `activity`（折线+点）。被排除的候选**都是渲成 50px 并排看过的**（⛔ 不是纸面推形，
  //    我纸面上判错过一次：曾以为 `todo` 也和 `robot` 撞）：
  //      · `task`     —— 与 `robot` 同一份配方（宽方框 + 圆点 + 横线），50px 下几乎分不开；
  //      · `todo`     —— 框里放的也是"勾"，与 `select` 只差"勾在框内还是穿出框外"；
  //      · `approval` —— 同上，只多一条表头线；
  //      · `calendar` —— 轮廓最不像，但语义是**日期/排程**，而这一屏列的是还在动的任务。
  // 从主仓 `static/js/icons.js` 的 `select` **逐字拷来**（本文件的既定规矩，别自己画）。
  select:   I('<path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>'),
  plus:     I('<path d="M12 5v14M5 12h14"/>'),
  // ── 以下为「外部工具」配置屏（⑥ 起，见 docs/mcp-skill-design.md §5）所用 ──
  // 与主仓 `static/js/icons.js` 逐字同形（那里也有 nodes/shield/trash/restore/service/save）。
  nodes:    I('<circle cx="5" cy="6" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="12" cy="18" r="2"/><line x1="5" y1="8" x2="5" y2="14"/><line x1="19" y1="8" x2="19" y2="14"/><path d="M5 14a4 4 0 0 0 7 4M19 14a4 4 0 0 1-7 4"/>'),
  shield:   I('<path d="M12 2L3 7v5c0 5 3.5 9.5 9 12 5.5-2.5 9-7 9-12V7l-9-5z"/><path d="M9 12l2 2 4-4"/>'),
  trash:    I('<path d="M4 7h16M6 7v12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V7M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>'),
  restore:  I('<path d="M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>'),
  service:  I('<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="12" cy="12" r="2"/><path d="M10 12H6M18 12h-4"/><path d="M12 10V8M12 16v-2"/>'),
  // 🆕 2026-10-02「上传技能」屏（`views/SkillUploadView.vue`）。
  // 照本文件抬头第 4 行的规矩**从主仓 `static/js/icons.js:59` 逐字拷来**，⛔ 没自己画。
  // 🔴 **它与本模块的 `restore`（`:87`）几乎同形**，只差托盘那段弧的扫掠方向
  //    （`a2 2 0 0 1` vs `0 0 0`）—— 主仓自己那两枚就是这样的（`:59` / `:134`）。
  // 🔄 **2026-10-05 缩小了它的地盘**：它原来还当**侧栏那一档的图标**，靠"同形但同义"
  //    勉强放行（ext 导入那处 `restore` 也是"把一个包弄进来"）。改名「技能管理」之后
  //    那一档换成了下面这枚 `cube`，`upload` 现在**只**出现在本屏的**上传卡卡头**
  //    —— 一个形状一件事，撞形的辩解不再需要。⛔ 别再把它挂回侧栏。
  upload:   I('<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/>'),
  // 🆕 2026-10-05：侧栏那一档（「技能管理」）+ 本屏「已装技能」卡头。
  // 同样**从主仓 `static/js/icons.js:61` 逐字拷来**（本文件的既定规矩，⛔ 不自己画）。
  // 🔴 选它的理由 = **一个立方体就是一包东西**：这一档管的是"平台装了哪些技能包"，
  //    ⛔ 不是"上传"这个动作 —— 旧那枚上箭头正是被这个名字误导的产物。
  // ✅ 本文件此前**没有任何一处**用过 `cube`（grep 过），所以不产生「一键两义」；
  //    与侧栏另外六枚（机器头 / 敞口框 / 扳手 / 节点图 / 折线 / 清单）形状也互不相似，
  //    50px 图标态下认得出。
  cube:     I('<path d="M21 16V8a2 2 0 0 0-1-1.7l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.7l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.3 7 12 12 20.7 7"/><line x1="12" y1="22" x2="12" y2="12"/>'),
  save:     I('<path d="M15 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8l-6-5z"/><path d="M15 3v5h5M9 21v-7h6v7"/>'),
  edit:     I('<path d="M12 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-6"/><path d="M16 2.5a1.5 1.5 0 0 1 2.1 2.1L11 16l-3 .7.7-3 7.3-7.2z"/>'),
  // 「复制答案」（2026-09-27）。从主仓 `static/js/icons.js` 的 `copy` **逐字拷来**
  // —— 门户的 SQL 结果行用的是同一个形状、同一套「复制 → 已复制」交互（`app.js::copySql`）。
  copy:     I('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/>'),
  // ── 2026-09-28：等待采集那三颗键的图标（用户报障：「跳过等待，继续」画的是**上传箭头**）─
  // 🔴 图标必须与按键**干的事**对上：同一个形状出现在两颗键上 = 用户只能靠读字分辨，
  //    而这正是报障时被读错的那一步。
  // ⛔ 别再拿 `restore`（上传箭头）当"继续"：它在这张卡上已经是「恢复」的意思。
  // 从主仓 `static/js/icons.js` **逐字拷来**（本文件的既定规矩）。
  play:     I('<polygon points="5 3 19 12 5 21 5 3" fill="currentColor" stroke="none" opacity=".8"/>'),
  // ⚠️ 这里曾有过一个 `logout`（门+向外箭头），是给「结束对话」与「终止采集」**分形**用的。
  //    **用户当天拍板撤掉**：「结束对话要不还是和「终止采集」一样，都用同一个 svg 吧」
  //    ⇒ 两颗键都回到 `stop` 方块，本模块对 `logout` **零引用**，
  //    按本文件开头的规矩（「只收本模块真正用得到的」）**删掉**，⛔ 别当成"以后可能要用"留着。
  //    区分这两颗键的责任现在落在**文案 + hover 色相**上（`.tk-btn.leave` / `.tk-btn.danger`）。
  // 🔴 同一批顺出来的另一处撞脸：「暂停」与「终止 / 终止采集」原本共用 `stop` **方块**
  //    —— 又是"同一形状两颗键"。方块在采集屏是 `request_signal` 的「终止」，
  //    而暂停只是踩下刹车、之后还能「恢复」⇒ 两条不同的语义。
  //    `pause`（圆圈+两竖）同样从主仓 `static/js/icons.js` **逐字拷来**（本文件的既定规矩）。
  pause:    I('<circle cx="12" cy="12" r="9"/><line x1="9" y1="8" x2="9" y2="16"/><line x1="15" y1="8" x2="15" y2="16"/>'),
  // 折叠箭头（⑥ 能力包列表用）。与主仓 `static/js/icons.js` 的 `chevronRight` **逐字同形**：
  // 那是给 `v-html` 内联的裸 svg（不带 `I()` 的 18px 包装）—— 本屏要的就是小尺寸，
  // 于是按主仓原样拷过来，展开态用 CSS `transform:rotate(90deg)` 转成朝下。
  chevronRight: '<svg viewBox="0 0 14 14" width="10" height="10" style="flex-shrink:0"><polyline points="5 3 9 7 5 11" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  // ⚠️ **当前无引用**：它原本是「执行轨迹」那一屏（后改名「调试工作台」）的 tab 图标，
  // 2026-09-24 两屏合一后那个 tab 没了。**刻意留着** —— 图标是纯数据、零成本，
  // 而设计稿的后续步骤还要动这一屏（`docs/agent-workbench-design.md` §9 步 2/3）。
  // 从主仓 `static/js/icons.js` 的 `activity` **逐字拷来**（本文件的既定规矩）。
  activity: I('<polyline points="3 12 7 8 11 14 16 6 21 10"/><circle cx="7" cy="8" r="1.2" fill="currentColor" stroke="none"/><circle cx="11" cy="14" r="1.2" fill="currentColor" stroke="none"/><circle cx="16" cy="6" r="1.2" fill="currentColor" stroke="none"/>'),

  // ════ 🆕 2026-10-05：「统计」屏的分节卡片（用户：「加一些图标之类的」）════
  // 🔴 本文件头上那条规矩：新增图标**从主仓 `static/js/icons.js` 原样拷过来**，
  //    ⛔ 不自己画。下面五颗全部逐字来自主仓，一个坐标都没动。
  //
  // 🔴🔴 选它们之前**渲出来看过**（`qlmanage` 光栅成 PNG，13px / 26px / 52px 三档并排）——
  //    本仓吃过"纸面推形"的亏（`docs` 里 `todo` / `approval` 纸面上都像 `robot`，
  //    渲出来只有一颗真撞）。这一轮**纸面推形当场就错了两次**：
  //    · 给「平均轮次」本已挑好主仓的 `restart`，渲出来 13px 下它与本模块已有的
  //      `refresh`（**就是统计屏右下角那颗刷新键**）几乎同形 —— 都是"圆 + 顶上一小记号"；
  //    · 备选的 `chart` 13px 下与侧栏那颗 `activity`（**就是「统计」这一屏自己的图标，
  //      永远挂在左边**）同形：坐标轴在 13px 下糊掉，两颗都只剩一条折线。
  //    ⇒ 两枚都落选，换成 `statistics`（三根柱，与折线分得开）。
  // ⚠️ 判据是"**在它将被使用的那个尺寸下**互不相似"，⛔ 不是"源码里长得不一样"。
  //
  // 一键一义（**本模块**的口径，⛔ 不管主仓拿它们表示什么）：
  //   `statistics` → 「这是个量」      （KPI 卡「平均轮次」）
  //   `filter`     → 「把说法归成桶」  （「为什么做不完（分桶）」那一节）
  //   `crosshair`  → 「盖住了多少」    （「覆盖率」那一节）
  //   `sync`       → 「换一手再试」    （「失败之后换招了吗」那一节）
  //   `building`   → 「空间 / 租户」   （「按空间」那一节）
  // 另外三枚直接复用本模块**已有的**、在这里**同义**的字形（⛔ 不新增重复的键）：
  //   `alert`（圆圈+感叹号 = "有问题"）· `history`（钟面 = 时间）· `tool`（扳手 = 工具）。
  // ⚠️ `Icons.activity` **⛔ 不能**拿来表示本屏里的任何东西 —— 它已经 = 「统计」本屏。
  statistics: I('<path d="M3 3v18h18"/><rect x="5" y="12" width="3" height="8" rx=".5"/><rect x="10.5" y="7" width="3" height="13" rx=".5"/><rect x="16" y="10" width="3" height="10" rx=".5"/>'),
  filter:   I('<polygon points="22 3 2 3 10 12.5V19l4 3v-9.5z"/>'),
  crosshair:I('<circle cx="12" cy="12" r="8"/><line x1="12" y1="7" x2="12" y2="9"/><line x1="12" y1="15" x2="12" y2="17"/><line x1="7" y1="12" x2="9" y2="12"/><line x1="15" y1="12" x2="17" y2="12"/>'),
  sync:     I('<path d="M21 2v6h-6M3 22v-6h6"/><path d="M3.5 9a9 9 0 0 1 14.8-3.4L21 8M20.5 15a9 9 0 0 1-14.8 3.4L3 16"/>'),
  building: I('<path d="M3 21h18"/><path d="M5 21V8l7-5.5 7 5.5v13"/><line x1="9" y1="21" x2="9" y2="14"/><line x1="15" y1="21" x2="15" y2="14"/><rect x="7" y="10.5" width="2" height="2"/><rect x="15" y="10.5" width="2" height="2"/><rect x="11" y="17" width="2" height="4"/>'),
}

export default Icons
