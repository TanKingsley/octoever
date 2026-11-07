// 结构性核对：「上传技能」屏（`src/views/SkillUploadView.vue`，2026-10-02）。
//
// 缘起（用户原话）：「这个上传技能的放在智能调度页面，放在外部工具下方」
// ⇒ 该屏从**门户的用户中心**（`static/user.html` 的 `agent-skills` tab）**搬**到智能调度页。
//
// 🔴 这一屏有四件事会出错，而**四件都是静默的**：
//   ① **搬成了抄**：门户那份没删干净 ⇒ 从此两条真值（上限口径 / 删除语义 /"装上来只是
//      平台有了这条"那句话），任何一处改了另一处会静默说谎，而界面上两处都"看着对"；
//   ② **读失败却留着旧清单**：403 之后屏幕上那份**看起来与成功一模一样** ——
//      管理员会以为平台真有这些技能（这条判据是从门户那份逐字继承的，⛔ 别因为
//      "这次是 SPA"就省掉）；
//   ③ **上限写死在界面里**：`max_skills` / `max_description_chars` / `max_body_chars`
//      服务端每个响应都带，写死一份 = 第二个事实源，后端一改这里就开始说谎；
//   ④ **坏目录没人报**：盘上有目录却读不出来时，没有这一块用户会以为"我传过了"。
//
// ⚠️ 本脚本只读仓库文件，不写任何东西。
// ⚠️ 坑与 `trace_struct_check.js` 同源：静态 `class` 是 prop type 6；带 `v-if` 的元素
//    不是 type 1 而是 type 9（孩子叫 `branches`）—— 只按 type===1 走树会**整棵断掉**。
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const DIST = path.join(REPO, 'src/octoever/static/agent-dist')
const { parse, compileTemplate } = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))

let bad = 0
function assert(cond, msg) {
  if (!cond) { bad++; console.log('  🔴 ' + msg) } else { console.log('  ✅ ' + msg) }
}

/* 变异清单（`node checks/mutate.js checks/skillsupload_struct_check.js` 读它）。
   ⚠️ `mutate.js` 是**改真文件再立刻还原文**（无 `/tmp` 副本）；跑之前先 `--preflight`。
   ⚠️ 目标跨三个目录（`src/` / `src/octoever/static/` / 仓根）⇒ 一律用 **5 元组**
   `(名, 目标, 旧, 新, 红串)`。⛔ 别写成 4 元组：那样第 2 个元素会被当成**目标文件**，
   报错是「变异目标文件不存在：<一段源码>」，看着像"文件被删了"，实际是形状不对。
   ⚠️ `.vue` 的锚点串里如果有**相邻隐式拼接**（本文件的 `rows.value = []; problems.value = []`
   那种），ruff 的 ISC004 **不管 JS** —— 这条只对 `.py` 变异成立，写在这里是提醒别串台。 */
const MUTATIONS = [
  /* ⚠️ 红串要写**第一条**被它打红的判据里的字。删掉整行之后最先炸的是「挂在
     `canConfigureExternal` 那一组里」那条，⛔ 不是「显示名是「技能管理」」那条
     —— 写错位装置会判「红了，但红的不是这条」（等于这条变异白做）。 */
  ['N1 侧栏那一项丢了（搬上来却没接线 ⇒ 点了没反应）', 'src/App.vue',
    [["    out.push({ key: 'upload', label: '技能管理', icon: Icons.cube })\n", '']],
    'canConfigureExternal'],
  ['N2 主区的挂载漏了（`tabs` 与主区必须逐一同步）', 'src/App.vue',
    [['      <SkillUploadView v-if="app.activeTab === \'upload\'" />\n', '']],
    '主区'],
  ['N3 读失败却留着上一次的清单（403 之后那份看起来与成功一模一样）', 'src/views/SkillUploadView.vue',
    [['    rows.value = []; problems.value = []\n    state.value = \'error\'',
      '    state.value = \'error\'']],
    '清掉'],
  ['N4 上传也挂了 `_silent`（几十 MB 的包，顶栏连在动都不说）', 'src/stores/app.js',
    [["      { method: 'POST', body: form })", "      { method: 'POST', body: form, _silent: true })"]],
    '_silent'],
  ['N5 条数上限写死在界面里（后端一改这里就说谎）', 'src/views/SkillUploadView.vue',
    [["    maxSkills.value = typeof d.max_skills === 'number' ? d.max_skills : 0",
      '    maxSkills.value = 200']],
    '服务端'],
  /* ⚠️ 目标路径按 `path.resolve(ROOT, target)` 解析（`ROOT` = `frontend-agent/`）
     ⇒ 门户那份在**仓根**，必须带 `../`。少了它会报「变异目标文件不存在」，
     而那句话看着像"文件被删了"，实际是路径写错了。 */
  ['N6 门户那条 tab 又加回来（搬成了抄 ⇒ 两条真值）', '../src/octoever/static/user.html',
    [['      <div class="sidebar-footer">',
      '      <div class="sidebar-tab" @click="tab=\'agent-skills\'">上传技能</div>\n      <div class="sidebar-footer">']],
    'agent-skills'],
  ['N7 坏目录不再渲染（用户以为"我传过了"，实际某个字节让它没读出来）', 'src/views/SkillUploadView.vue',
    [['<div v-if="problems.length" class="skv-card skv-card-bad">',
      '<div v-if="false" class="skv-card skv-card-bad">']],
    '读不出来'],

  /* ══ 🆕 V3 导出（2026-10-04 批 13）══
     ⚠️ 红串写**第一条**被它打红的判据里的字，⛔ 别写第二条（写错位装置会判
     「红了，但红的不是这条」，那条变异等于白做）。 */
  ['N8 文件名在界面里自己拼（`${id}-${version}.zip`）⇒ 服务端改了命名规则这里照样绿',
   'src/stores/app.js',
    [["    const m = /filename=\"([^\"]+)\"/.exec(cd)\n"
      + "    return { blob: await r.blob(), filename: m ? m[1] : (id + '.zip') }",
      "    return { blob: await r.blob(), filename: id + '.zip' }"]],
   '以服务端为准'],
  ['N9 多选导出只导第一条（"选中 5 条只下来 1 个"，而界面上没有任何提示）',
   'src/views/SkillUploadView.vue',
    [['  for (const id of [...picked.value]) {',
      '  for (const id of [...picked.value].slice(0, 1)) {']],
   '逐条发请求'],
  ['N10 刷新后不剪选中集（卸载过的 id 还留着 ⇒「导出选中（N）」那个 N 说谎）',
   'src/views/SkillUploadView.vue',
    [['    picked.value = picked.value.filter(id => alive.has(id))\n', '']],
   '剪掉'],
  ['N11 全选勾选框改挂 `@click`（与浏览器自己的 toggle 抢同一个动作 ⇒ 永远勾不上）',
   'src/views/SkillUploadView.vue',
    [['@change="togglePage($event)"', '@click="togglePage($event)"']],
   '不是 `@click`'],
  ['N12 同版本换内容那条提示整条删掉（管理员被拒后只会以为平台抽风、然后重传一次）',
   'src/views/SkillUploadView.vue',
    [['        <summary><span><strong>同一个版本号的内容必须一字不变</strong> —— 改了内容就升 <code>version</code> 再传</span></summary>',
      '        <summary><span>版本规矩</span></summary>']],
   /* 🔴 🆕 2026-11-07 改锚：原来是 `'写在按钮之前'`（V2 那条**按字面 grep** 的断言）。
      那句话在 `SkillUploadView.vue:217` 的说明正文里**又出现了一次** ⇒ 删掉 `<summary>`
      之后它照旧匹配得上（第 25 条陷阱：断言匹配到邻居）。真守住位置的只有下面那条
      **按 `indexOf` 判层次**的断言，所以红串改挂它。
      ⚠️ 这条在 HEAD 上就已经是空转的（被 `App.vue` 那条红挡在后面没露出来）。 */
   '住在 `<summary>` 里'],

  /* ══ 🆕 2026-10-05「卡头那组键」══
     ⚠️ 四条的红串都挑了**只可能出现在自己那条判据里**的字：`fails` 只收"不符行"，
     但红串若与同一屏别的判据撞字，将来判据挪位时就会静默错配。 */
  ['N13 那组键的外层 div 丢了 `.skv-h-act`（整组失去载体 ⇒ 掉回标题右边）',
   'src/views/SkillUploadView.vue',
    [['<div class="skv-h-act skv-h-grp">', '<div class="skv-h-grp">']],
   '恒在的外层 div'],
  ['N14 把 `.skv-h-act` 挪回「刷新」那一颗上（勾上了才露出错位：导出被那口空档甩到标题后头）',
   'src/views/SkillUploadView.vue',
    [['<button class="tk-btn sm" :disabled="state === \'loading\'" @click="load()">',
      '<button class="tk-btn sm skv-h-act" :disabled="state === \'loading\'" @click="load()">']],
   /* ⚠️ 红串必须**逐字**出现在那条判据的文案里 —— 第一版写的是「都不挂 `.skv-h-act`」，
      而真身那句是「**都不**挂 `.skv-h-act`」（星号夹在中间）⇒ 变异确实红了、
      但装置判它"红的不是这条"（红串没出现在不符行里）。挑的是文案里一段连续原文。 */
   'auto 只属于外层那一层'],
  ['N15 「导出选中」的 `v-if` 写回 `rows.length`（"清单非空就常驻"，而用户点名要默认隐藏）',
   'src/views/SkillUploadView.vue',
    [['<button v-if="picked.length" class="tk-btn sm"',
      '<button v-if="rows.length" class="tk-btn sm"']],
   '默认不渲染'],
  /* ⚠️ 这一条是**唯一**表达"次序反了"的变异：harness 只会做查找替换、不会搬块，
     所以要**两刀**才换得过来 —— 先整块删掉「导出选中」，再把它插到「刷新」收口之后。
     第二刀的锚点（刷新那颗的 `</button>` + 组的 `</div>`）是逐字唯一的。 */
  ['N16 把「导出选中」挪到「刷新」**右边**（两颗都在、都在组里，只有次序反了）',
   'src/views/SkillUploadView.vue',
    [['          <button v-if="picked.length" class="tk-btn sm"\n                  :disabled="exporting" @click="exportPicked">\n            <span v-html="Icons.doc"></span> 导出选中（{{ picked.length }}）\n          </button>\n', ''],
     ['            <span v-html="Icons.refresh"></span> 刷新\n          </button>\n        </div>',
      '            <span v-html="Icons.refresh"></span> 刷新\n          </button>\n'
      + '          <button v-if="picked.length" class="tk-btn sm"\n                  :disabled="exporting" @click="exportPicked">\n            <span v-html="Icons.doc"></span> 导出选中（{{ picked.length }}）\n          </button>\n        </div>']],
   '导出在左、'],

  /* ══ 🆕 2026-10-05 ④d 那五条（宽表滚动 / 拖拽 / ~~去工作台~~ / 复制 id）══
     ⚠️ 这五条改的**都不是"坏掉"**，是"看起来更省事的那一版"：
     桌子不包容器（短内容下完全看不出来）、拖拽不 `preventDefault`（拖一下文件被打开）、
     拖拽另起一条上传路径（一半入口没有覆盖勾选框）、跳转不带模块门（模块关掉时白屏）、
     复制自己写 `navigator.clipboard`（http 内网部署上静默失效）。
     🔄 **N18 于 2026-10-05 当天翻转**：「去工作台」那颗按钮被用户要求撤掉（「这个提示去掉」）
     ⇒ 判据从"必须带 `moduleOn` 门"改成"⛔ 别再加回来"，变异随之从"丢掉那道门"
     改成"**把按钮加回来**"。上面那句"跳转不带模块门"现在只剩历史意义。 */
  ['N15 宽表不包横向滚动容器（`.tk-scroll-x` 退回不滚 ⇒ 整屏连标题一起被横拖走）',
   '../src/octoever/static/css/agent.css',
    [['.tk-scroll-x{overflow-x:auto}', '.tk-scroll-x{overflow-x:hidden}']],
   '被横拖走'],
  ['N16 拖拽落点少了 `@dragover.prevent`（浏览器按默认行为处理 ⇒ 拖一下把这个文件打开了）',
   'src/views/SkillUploadView.vue',
    [['         @dragover.prevent="dragOn = true" @dragleave="dragOn = false" @drop.prevent="onDrop">',
      '         @dragleave="dragOn = false" @drop.prevent="onDrop">']],
   '根本不触发'],
  ['N17 拖进来的包另起一条上传路径（覆盖勾选框 / 上限提示 / 失败提示只在按钮那条上生效）',
   'src/views/SkillUploadView.vue',
    [['  upload(f)\n}\n\n/* 「复制 id」', "  msg.value = '拖进来的：' + f.name\n}\n\n/* 「复制 id」"]],
   '不另起一条上传路径'],
  /* 🔄 2026-10-05：N18 原来的锚（那颗按钮的 `v-if="app.moduleOn"`）随按钮一起没了。
     判据**反过来**了 ⇒ 变异也反过来：**把按钮加回去**，看负断言红不红。 */
  ['N18「去工作台勾选」那颗按钮又被加回来了（与上面 `<p>` 里那句话重复）',
   'src/views/SkillUploadView.vue',
    [['      还得在工作台的「技能」组里勾上。</span>\n    </p>\n',
      '      还得在工作台的「技能」组里勾上。</span>\n    </p>\n'
      + '    <div v-if="app.moduleOn" class="skv-row">\n'
      + '      <button class="tk-btn sm" @click="app.activeTab = \'chat\'">去工作台勾选</button>\n'
      + '    </div>\n']],
   '切到工作台'],
  ['N19 复制走了裸 `navigator.clipboard`（http 内网部署上那个 API 根本不存在 ⇒ 静默失效）',
   'src/views/SkillUploadView.vue',
    [["import { copyText } from '../lib/clipboard.js'\n", '']],
   '只在安全上下文里存在'],

  /* ══ 🆕 2026-10-05 两段说明折进 `<details>` 之后的两条 ══
     ⚠️ 两条改的也都**不是"坏掉"**，是"看起来更省事的那一版"：结论折进正文、
     `class` 挪到外层 div —— 两种改法下**页面照常渲染、build 照旧全绿**。 */
  ['N20 结论折进正文、`<summary>` 只剩一个组名（字还在文件里 ⇒ 上面那条按字面 grep 的判据照样绿）',
   'src/views/SkillUploadView.vue',
    [['<summary><span><strong>同一个版本号的内容必须一字不变</strong> —— 改了内容就升 <code>version</code> 再传</span></summary>',
      '<summary><span>版本规矩</span></summary>'],
     ['        <div class="skv-help-in">\n          装过的 id + version 再传一次',
      '        <div class="skv-help-in">\n          <strong>同一个版本号的内容必须一字不变</strong> —— 改了内容就升 <code>version</code> 再传\n          装过的 id + version 再传一次']],
   '住在 `<summary>` 里'],
  ['N21 `.skv-help` 挪到外层 div / 里面的 `.skv-help-in`（子选择器静默不匹配 ⇒ 折叠三角没了）',
   'src/views/SkillUploadView.vue',
    [['      <details class="skv-help">\n        <summary><span>包内必须有一个',
      '      <details>\n        <summary><span>包内必须有一个'],
     ['        <div class="skv-help-in">\n          包内必须有一个',
      '        <div class="skv-help skv-help-in">\n          包内必须有一个']],
   '各是一个 `<details class="skv-help">`'],
  /* 🆕 2026-10-05（改名 / 换图标那一批）。三条各自对着一条新判据 ——
     ⛔ 别指望其中一条顺手把另一条也打红：装置只看**第一条**红的，分不出来就是白做。 */
  ['N22 屏内标题没跟着侧栏改（点「技能管理」进去、标题写着「上传技能」⇒ 以为进错了页）',
   'src/views/SkillUploadView.vue',
    [['    <h2 class="page-title">技能管理</h2>', '    <h2 class="page-title">上传技能</h2>']],
   '屏内标题与侧栏那一项'],
  ['N23 侧栏图标换回 `Icons.upload`（上箭头说的是"动作"，而这一档管的是"装了哪些包"）',
   'src/App.vue',
    [['icon: Icons.cube }', 'icon: Icons.upload }']],
   '图标是 `Icons.cube`'],
  ['N24 上传卡头也改用 `cube`（一键两义：同一个形状既是"一包技能"又是"往里塞"）',
   'src/views/SkillUploadView.vue',
    [['<span v-html="Icons.upload" class="skv-h-ico"></span>',
      '<span v-html="Icons.cube" class="skv-h-ico"></span>']],
   '恰好两处引用'],
  ['N25「已装技能」卡头换成上传箭头（与上面那张卡头一模一样 ⇒ 分不出哪张是哪张）',
   'src/views/SkillUploadView.vue',
    [['<span v-html="Icons.cube" class="skv-h-ico"></span>',
      '<span v-html="Icons.upload" class="skv-h-ico"></span>']],
   '「已装技能」卡头用的是'],
  ['N26 导出那颗退回裸 `.tk-btn`（三颗键少一个色相 ⇒ 悬停起来又长得一样，而这正是用户 10-05 报的那件事）',
   'src/views/SkillUploadView.vue',
    [['<button class="tk-btn go sm" :disabled="exporting" @click="exportOne(s)">',
      '<button class="tk-btn sm" :disabled="exporting" @click="exportOne(s)">']],
   '操作列的「导出」那颗'],
  ['N27 卸载的两击守卫没了（`press()` 挪到请求之后 / 整句删掉 ⇒ **单击即删**，'
   + '而界面上照样会渲染武装态，肉眼看不出来）',
   'src/views/SkillUploadView.vue',
    [['  if (!press(String(id))) return\n', '']],
   '的守卫**在 `app.uninstallSkill` 之前**'],
  ['N28 旧的「确定卸载？[确认][取消]」那套又加回来（同一屏两套"待删"长相 + `armed` 之外多了第二个真值源）',
   'src/views/SkillUploadView.vue',
    [['const { armed, press } = useArmConfirm()',
      'const deletingId = ref(null)\nconst { armed, press } = useArmConfirm()']],
   '不许再回来'],
  ['N29 🔴【空间引用数】前端不取那个数（`const n = 0`）⇒ 服务端回了、'
   + '界面一个字不说（"我改了 N 个空间的行为"退回没人知道）',
   'src/views/SkillUploadView.vue',
    [['    const n = ((d && d.affected_tenants) || []).length', '    const n = 0']],
   '上传成功的提示里带上了'],
  /* 🔄 2026-10-05：屏底那块「卸载不检查谁在用」的常显提示**按用户要求去掉** ⇒ 判据反转成
     负断言，这条变异也跟着反过来：**把它贴回去**，看负断言红不红（同 N18 的处置）。 */
  ['N30 屏底那块「卸载不检查谁在用 / 去那边自己取消勾选」的提示又贴回来'
   + '（用户 2026-10-05 明确要去掉；信息在 title 与空间侧的 `unknown_ids` 里）',
   'src/views/SkillUploadView.vue',
    [['      <!-- 🔄 2026-10-05：这块常显提示（「卸载是直接删掉这个目录、不检查谁在用；\n',
      '      <div class="skv-help">\n        卸载是<strong>直接删掉这个目录</strong>，且不检查谁在用。\n      </div>\n'
      + '      <!-- 🔄 2026-10-05：这块常显提示（「卸载是直接删掉这个目录、不检查谁在用；\n']],
   '不许贴回来'],
  /* ══ 🆕 2026-10-05 换页栏三条 ══
     ⚠️ 三条改的**都不是"坏掉"**，是"看起来还能跑的那一版"：栏照旧渲染、页码照旧会动、
     `build` 照旧全绿，而三处各说各的谎。 */
  ['N31 `v-for` 还迭代 `rows`（换页栏与页码照旧全都在动、什么都不报错，而每页都把全部行画出来）',
   'src/views/SkillUploadView.vue',
    [['<tr v-for="s in paged" :key="s.id">', '<tr v-for="s in rows" :key="s.id">']],
   '迭代的是 **`paged`**'],
  ['N32 表头那颗又勾**全量**（勾一下 50 条被选中，而屏幕上只看得见 10 条）',
   'src/views/SkillUploadView.vue',
    [['  for (const r of paged.value) {', '  for (const r of rows.value) {']],
   '全选本页'],
  ['N33 条数变小后不把越界页码夹回来（第 3 页卸载掉仅剩那条 ⇒ 行区空着，而栏里写着「第 3 / 2 页」）',
   'src/views/SkillUploadView.vue',
    [['watch(totalPages, n => { if (page.value > n) page.value = n })', '']],
   '夹回来'],
  ['N34 换页栏改回"只要有行就摆"（3 条技能时也占一整行，而它一件都点不动）',
   'src/views/SkillUploadView.vue',
    [['v-if="totalPages > 1" class="skv-pager"', 'v-if="rows.length" class="skv-pager"']],
   '只有真需要翻的时候才出现'],
  /* ══ 🆕 2026-10-05 ④i 就地「已复制」四条 ══
     ⚠️ 四条改的**都不是"坏掉"**：界面照旧渲染、点了照旧有反应、`build` 照旧全绿。 */
  ['N35 🔴【成功又弹 toast】成功那支也再发一条 `app.t(...)`（「已复制」）⇒ '
   + '反馈又回到屏幕右上角，而用户的眼睛正落在那一行上',
   'src/views/SkillUploadView.vue',
    [['  copiedId.value = id\n', "  copiedId.value = id\n  app.t('已复制', 'success')\n"]],
   '`app.t(` **只此一处**'],
  ['N36 🔴【标记换成布尔】`copiedId` 存 `ref(false)` 而不是 id ⇒ `copiedId === s.id` '
   + '**一颗都不亮**（点了没反应），而代码看着还挺像是"标记了一下"',
   'src/views/SkillUploadView.vue',
    [['const copiedId = ref(null)', 'const copiedId = ref(false)']],
   '存的是 **id**'],
  ['N37 🔴【键上不换字】那颗键永远写「复制 id」（用户要的"原按键显示已复制"没了，'
   + '而点击照旧有反应、控制台一个字不报）',
   'src/views/SkillUploadView.vue',
    [["{{ copiedId === s.id ? '已复制' : '复制 id' }}", "复制 id"]],
   '**就地**落在那颗键上'],
  ['N38 🔴【计时器不收尾】卸载时不再清那个回落计时器（组件没了它还醒着，'
   + '去写一个已拆掉的 ref —— 静默，且只在"2.4 秒内切走了这一屏"时才现形）',
   'src/views/SkillUploadView.vue',
    [['onUnmounted(() => { if (copyTimer) { clearTimeout(copyTimer); copyTimer = null } })',
      '']],
   '**两处都清**'],
  ['N39 🔴【有版本号的也印摘要】`v-if` 恒假 ⇒ 两档**全走摘要那一支**（装了 v1.2.0 的'
   + '技能，界面上看不出它声明过版本 —— 而"同版本号内容一字不变"那道闸**还在按它判**）',
   'src/views/SkillUploadView.vue',
    [['<template v-if="s.version">{{ s.version }}</template>',
      '<template v-if="false">{{ s.version }}</template>']],
   '版本号那一支还在'],
  ['N40 🔴【两档不再互斥】把 `v-else` 去掉 ⇒ 两个分支各自独立渲染，有版本号的技能'
   + '**同时**印出版本号和摘要（一格两义：左边是"第几版"、右边是"哪一份内容"，'
   + '而读的人分不出哪个是哪个）',
   'src/views/SkillUploadView.vue',
    [['<code v-else class="skv-build"', '<code class="skv-build"']],
   '两支必须互斥'],
  ['N41 🔴【取不到就空】摘要那半去掉 `|| \'unknown\'` ⇒ 服务端算不出摘要时那一格'
   + '**又是空的**（就是用户报的那个样子；而这一档只在"目录读不出来"时才出现，'
   + '平时全绿）',
   'src/views/SkillUploadView.vue',
    [["{{ s.build || 'unknown' }}", '{{ s.build }}']],
   '摘要取不到也不留空'],
]

/* ⚠️ 解析/编译失败**不 `process.exit`**（那是 `agentstats` 那条 `compile()` 的写法）：
   管道下 `process.exit(1)` 会丢掉尾部输出 ⇒ 装置把它记成「检查自己崩了」而不是
   「模板编错了」（第 24 条陷阱）。这里返回错误、由下面那条断言去报。 */
function tryCompile(file) {
  const src = fs.readFileSync(file, 'utf8')
  try {
    const { descriptor, errors } = parse(src, { filename: file })
    if (errors.length) return { src, err: errors.map(e => e.message).join('; ') }
    const r = compileTemplate({ source: descriptor.template.content, filename: file, id: 'check' })
    if (r.errors && r.errors.length) return { src, err: r.errors.map(e => e.message).join('; ') }
    return { src, ast: r.ast }
  } catch (e) { return { src, err: String(e && e.message || e) } }
}

const appv = tryCompile(path.join(ROOT, 'src/App.vue'))
const viewPath = path.join(ROOT, 'src/views/SkillUploadView.vue')
const view = tryCompile(viewPath)
const viewSrc = view.src
const store = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
const portal = fs.readFileSync(path.join(REPO, 'src/octoever/static/user.html'), 'utf8')

// ── ① 侧栏那一项（`App.vue` 的 `tabs`）──────────────────────────────
const cfgBlock = (/if \(app\.canConfigureExternal\) \{([\s\S]*?)return out/.exec(appv.src) || [, ''])[1]
assert(/key: 'upload'/.test(cfgBlock),
  '「技能管理」挂在 `canConfigureExternal`（= 超管）那一组里 —— 后端 `agent_skill_routes._require_super_admin` 是同一道门（**连读面也收在里面**：回的是上传者写进系统提示词的原文）')
// 🆕 2026-10-05（用户）：「上传技能」⇒「技能管理」。🔴 改的是**显示名**，
// ⛔ `key` 仍是 `upload`（见上面两条断言）—— 名字漂了不影响 `activeTab` 接线。
assert(/label: '技能管理'/.test(cfgBlock),
  '显示名是「技能管理」（10-05 由「上传技能」改名：这一屏干的是**装 + 列 + 删 + 导出**四件事，上传只占一件）')
assert(/icon: Icons\.cube/.test(cfgBlock),
  '图标是 `Icons.cube`（主仓 `static/js/icons.js:61` 逐字拷来）。⛔ 别换回 `Icons.upload`：上箭头说的是**动作**，而这一档管的是"平台装了哪些包"；那枚当时还与 `restore` 几乎同形，是靠"同形但同义"勉强放行的')
// 🔴 两处显示名**必须逐字相同**：点侧栏进去、标题却是另一个名字，会被读成"进错了页"。
//    这条跨文件比对是唯一能兑现上面那句注释的东西 —— 只写注释没人守。
const h2 = (/<h2[^>]*>([^<]*)<\/h2>/.exec(viewSrc) || [, ''])[1]
assert(h2 === '技能管理',
  `屏内标题与侧栏那一项**逐字相同**（现在侧栏是「技能管理」、屏内是「${h2}」）`)
// 🔴「已装技能」卡头的图标：**往前找**最近的那一个 `Icons.`，⛔ 不用 `[\s\S]{0,80}?` 那种
//    区间匹配 —— 区间匹配会从**文件里第一个** `cube` 开始数，把它挂在哪张卡上都可能蒙对。
const installedAt = viewSrc.indexOf('<span>已装技能 (')
const iconBefore = viewSrc.lastIndexOf('Icons.', installedAt)
assert(installedAt > 0 && viewSrc.startsWith('Icons.cube', iconBefore),
  '「已装技能」卡头用的是 `Icons.cube`（⛔ 不是上传卡那枚 `upload`：两张卡头长得一样，用户分不出哪张是哪张）')
// 🔴 一键一义：`cube` 在本模块**只**许有这两个引用点（侧栏那一档 + 「已装技能」卡头）。
//    多出来的那处一定是有人把它当成"包/容器"的通用图标顺手复用到了别处。
// ⚠️ 只数**接线形态**（`icon: Icons.cube` / `v-html="Icons.cube"`），⛔ 不数裸的
//    `Icons.cube` —— 注释里提到这个符号名是**好事**（上面那几条解释就得提它），
//    按裸串数会把"写了注释"判成违规（我第一版就是这么红的：实报 4 处）。
const cubeRefs = (appv.src.match(/icon: Icons\.cube\b/g) || []).length +
  (viewSrc.match(/v-html="Icons\.cube"/g) || []).length
assert(cubeRefs === 2,
  `\`Icons.cube\` 恰好两处引用（侧栏那一档 + 「已装技能」卡头），实际 ${cubeRefs} 处 —— 多了就是一键两义`)
const uploadLine = (/out\.push\(\{ key: 'upload'[^\n]*/.exec(cfgBlock) || [''])[0]
assert(uploadLine && !/sep/.test(uploadLine),
  '⛔ 不带 `sep`：它与「外部工具」是**同一组**（平台配置），⛔ 不是第三个分组 —— 分界线要说的正是"平台配置不是本模块的业务功能"')
assert(/out\.push\(\{ key: 'ext'[\s\S]*?out\.push\(\{ key: 'upload'/.test(cfgBlock),
  '它**紧跟在「外部工具」之下**（用户原话：「放在外部工具下方」）—— 顺序不是审美：这一屏与外部工具同类，插在业务屏那一段里会被读成"给用户的功能"')
assert(!/key: 'upload'[^\n]*\bmoduleOn\b/.test(cfgBlock),
  '⛔ 它的门**不是** `moduleOn`：装上的技能是**平台级**的，模块关掉时恰恰最需要它（与「对话」「任务」方向相反，别统一）')

// ── ② 主区那一屏 ───────────────────────────────────────────────────
assert(/<SkillUploadView v-if="app\.activeTab === 'upload'" \/>/.test(appv.src),
  '主区挂了这一屏（`tabs` 与主区必须逐一同步：漏一个的症状是"点了没反应"，不是报错）')
/* 🆕 2026-11-07：八屏改成 `defineAsyncComponent`（按需块）⇒ 静态 `import` 那一行没了。 */
assert(/import SkillUploadView from '\.\/views\/SkillUploadView\.vue'|defineAsyncComponent\(\(\) => import\('\.\/views\/SkillUploadView\.vue'\)\)/.test(appv.src), '`App.vue` 导入了它')

// ── ③ store：三个函数与它们各自的纪律 ──────────────────────────────
function fnBody(name) {
  const m = new RegExp('async function ' + name + '\\(([^)]*)\\)\\s*\\{([\\s\\S]*?)\\n  \\}').exec(store)
  return m ? m[2] : ''
}
const listFn = fnBody('listUploadedSkills')
assert(!!listFn, '`stores/app.js` 里有 `listUploadedSkills()`')
assert(/'\/api\/v1\/admin\/agent\/skills'/.test(listFn),
  '打的是 `/api/v1/admin/agent/skills`（路径逐字）')
assert(/_silent/.test(listFn),
  '列表读挂 `_silent`：它是一次快速目录扫描，而这一屏自己有 loading 三态 —— 再顶一条全局进度条是在为同一件事亮两次灯')

const upFn = fnBody('uploadSkillZip')
assert(!!upFn, '`stores/app.js` 里有 `uploadSkillZip()`')
assert(/new FormData\(\)/.test(upFn) && /form\.append\('file', file\)/.test(upFn),
  '上传走 `FormData`（字段名 `file` 逐字，后端是 `Annotated[UploadFile, File()]`）')
assert(!/overwrite=.*form\.append/.test(upFn) && /\?overwrite=' \+ \(overwrite \? 'true' : 'false'\)/.test(upFn),
  '`overwrite` 走**查询串**（后端是 `bool` 查询参）—— ⛔ 别塞进 FormData，那样它会被静默忽略、覆盖永远不生效')
assert(!/_silent/.test(upFn),
  '🔴 上传⛔ **不过** `_silent`：这是本模块最重的一次请求（几十 MB 的 zip + 服务端两遍法校验），顶栏那条进度条是"它在动，别急着点第二次"的唯一反馈')

const delFn = fnBody('uninstallSkill')
assert(!!delFn, '`stores/app.js` 里有 `uninstallSkill()`')
assert(/method: 'DELETE'/.test(delFn) && /encodeURIComponent\(id\)/.test(delFn),
  '卸载是 `DELETE` + `encodeURIComponent`（技能 id 里可能出现 URL 保留字符）')

/* ── ③b 🆕 V3 导出（2026-10-04 批 13）────────────────────────────────
   🔴 守的是**换机器**那条路：没有它，一条技能装上来就出不去（改一个字也只能
   翻出当初那个原始 zip，而它多半已经烂在某个人的下载目录里）。 */
const exFn = fnBody('exportSkillZip')
assert(!!exFn, '`stores/app.js` 里有 `exportSkillZip()`')
assert(/'\/api\/v1\/admin\/agent\/skills\/' \+ encodeURIComponent\(id\) \+ '\/export'/.test(exFn),
  '导出打的是 `.../skills/{id}/export`（**一条技能一个 zip**：包根有且只有一个 `SKILL.md`，'
  + '`zipguard.read_pack` 卡死了这个形状 ⇒ ⛔ 别改成一次导出多条、也别加 `/skills/export` 那种批量路径）')
assert(/_silent/.test(exFn),
  '导出的读挂 `_silent`：它在服务端只是把本地目录打个包（毫秒级），行内那颗按钮自己就是反馈 —— '
  + '再顶一条全局进度条是在为同一件事亮两次灯')
/* 🔴 判据必须落在**返回值那一行**上（`filename: m ? m[1]`），⛔ 不能落在
 *  `Content-Disposition` 这个**串**上。本批第一版写的是
 *  `assert(/content-disposition/.test(exFn) && ...)`，跑变异时 N8 报「没红」：
 *  那只变异删掉的是**下一行**（`const m = /filename=.../.exec(cd)`），而
 *  `const cd = r.headers.get('content-disposition')` 还在 —— 于是"有没有这个词"
 *  照样成立。**断言匹配到了同一切片的邻居**（假绿陷阱第 25 条）。
 *  ⇒ 判据要问的是"最终那个文件名**是从哪来的**"，那就得看 `filename:` 后面跟的是谁。 */
assert(/filename: m \? m\[1\]/.test(exFn) && !/filename: id/.test(exFn),
  '🔴 **文件名以服务端为准**（`filename:` 后面跟的是从 `Content-Disposition` 里解析出来的 '
  + '`m[1]`），⛔ 不在界面里再按 `${id}-${version}.zip` 拼一份 —— 那是第二个事实源：'
  + '服务端改了命名规则，界面照样绿')

assert(/listUploadedSkills, uploadSkillZip, uninstallSkill, exportSkillZip,/.test(store),
  '四个都出现在 store 的 return 导出里（漏一个 ⇒ 视图里 `app.xxx is not a function`，整屏白）')

// ── ④ 屏本体的四条语义 ─────────────────────────────────────────────
assert(/rows\.value = \[\]; problems\.value = \[\]/.test(viewSrc),
  '🔴 读失败时**必须把旧清单清掉**（`catch` 里那句）—— 403 之后留在屏幕上的那份看起来与成功一模一样，用户会以为平台真有这些技能')
assert(/v-if="problems\.length"/.test(viewSrc),
  '「读不出来的目录」有一处渲染 —— 同 `catalog.unknown_ids` 的理由：没有它，用户会以为"我传过了"')
assert(/d\.max_skills/.test(viewSrc) && /max_description_chars/.test(viewSrc) && /max_body_chars/.test(viewSrc),
  '三个上限**都从服务端响应里取**（`max_skills` / `max_description_chars` / `max_body_chars`）—— 界面里写死一份 = 第二个事实源')
assert(/403/.test(viewSrc),
  '403 有一句自己的措辞（本屏仅超管）—— 与"清单读取失败"分开说，两者的处置方向不同')
assert(/装上来只是「平台有了这条」/.test(viewSrc),
  '🔴 那句话必须在：**装上来只是平台有了这条**，还要在工作台的「技能」组里勾上 —— 少了它，管理员传完就以为生效了')
assert(/不检查谁在用/.test(viewSrc),
  '卸载那段交代必须在：**真删目录、且不检查引用面** —— 少了它，"删完那个空间悄悄少了一段指令"没有任何地方交代')
assert(/state === 'loading'/.test(viewSrc) && /state === 'error'/.test(viewSrc),
  '三态齐全（loading / error / 空）—— 本仓反复吃过的形状：一条**假的空态**会让人以为"上传失败了"，然后重传一次')

// ── ④b 🆕 V3 导出面（视图侧）─────────────────────────────────────
assert(/@click="exportOne\(s\)"/.test(viewSrc),
  '每一行有一颗「导出」（按行对象整个传进去 —— 文件名要问服务端，而 id 只是它的入参）')
assert(/@click="exportPicked"/.test(viewSrc) && /导出选中（\{\{ picked\.length \}\}）/.test(viewSrc),
  '卡头那颗「导出选中（N）」在，且 N **直接读选中集**（⛔ 不另存一个数：那个数会与勾选态漂开）')
assert(/for \(const id of \[\.\.\.picked\.value\]\)/.test(viewSrc),
  '🔴 多选导出**逐条发请求**（"选中 3 条" = 3 次下载）—— 一条技能一个 zip，'
  + '⛔ 别"优化"成打一次拿回一个合并包：那个包 `read_pack` 读不回来（现场是"导出成功、导入失败"）')
assert(/picked\.value = picked\.value\.filter\(id => alive\.has\(id\)\)/.test(viewSrc),
  '🔴 刷新后把已经不存在的 id 从选中集里剪掉 —— 卸载过的 id 留在里面会让「导出选中（N）」那个 N 说谎：'
  + '点下去静默少导一个，而界面上数得对')
assert(/@change="togglePage\(\$event\)"/.test(viewSrc) && !/@click="togglePage/.test(viewSrc),
  '🔴 全选勾选框挂 **`@change`**，⛔ **不是 `@click`**（本仓在服务级导出那批踩过：`@click` 与浏览器自己的 '
  + 'toggle 抢同一个动作，现场是**永远勾不上**，而旧断言反着写就成了焊死的绿）。'
  + '🔄 2026-10-05 起名字里的 `All` 换成了 `Page` —— 它**只勾本页**了，见 ④h')
assert(/同一个版本号的内容必须一字不变/.test(viewSrc),
  '🔴 V2 那条拒绝理由**写在按钮之前**（"改回原来的内容 / 把 version 升上去"两条出路）—— '
  + '只在失败之后才说，管理员的第一反应是"平台抽风了"、然后重传同一个包（再被拒一次）')

/* 🆕 2026-10-05：上面那两段说明改成**折进 `<details>`** 之后，上面那条 V2 纪律就
   **只靠 `<summary>` 兜着**了 —— 收起态是管理员默认看到的**唯一**形态。若把结论折进
   正文，上面那条断言（按字面 grep 全文件）**照旧全绿**：字还在文件里，而现场已经变回
   "被拒之后才第一次听说"（第 25 条陷阱：断言匹配到了同一切片里的"邻居"）。
   ⇒ 结论住在**哪一层**，必须单独钉一条。 */
const v2i = viewSrc.indexOf('同一个版本号的内容必须一字不变')
const v2SumEnd = viewSrc.indexOf('</summary>', v2i)
assert(v2i >= 0 && v2SumEnd > v2i && viewSrc.indexOf('class="skv-help-in"', v2i) > v2SumEnd,
  '🔴 V2 那条结论**住在 `<summary>` 里**，⛔ 不是折进 `.skv-help-in` 正文：'
  + '收起态下 `<summary>` 是管理员唯一看得见的形态，结论一旦折进去，'
  + '"必须写在按下按钮之前"就作废了（被拒后才听说，然后重传同一个包）')

/* 🔴 `class` 挂错一层是 `.ext-fold` / `.proc` / `.cfg-grp` 踩过三次的同款：
   `agent.css` 里那四条全是**子选择器**（`.skv-help>summary`），中间隔一层就
   **静默不匹配** —— 折叠三角没了、收起与展开看不出差别，而 build、语法、其余断言全绿。
   ⚠️ 判据用「**行首即锚点**」⛔ 不是 `indexOf`：本文件上面那条注释里**写到了**
   `class="skv-help"` 这个串，`indexOf` 会被自己那句话命中 ⇒ 判据恒绿。 */
const helpFold = viewSrc.split('\n').filter(l => /^\s*<details class="skv-help">/.test(l))
assert(helpFold.length === 2,
  '🔴 那两段说明各是一个 `<details class="skv-help">`（`class` 挂在 **`<details>` 自己**'
  + '身上，⛔ 不是外层 div、也不是里面的 `.skv-help-in`）：CSS 四条全是子选择器，'
  + '隔一层就静默不匹配，而 build 与观感都不报错')

// ── ④c 🆕 2026-10-05 卡头那组键（「导出选中」+「刷新」）──────────────
/* 🔴 这一屏此前是**三张平台屏里唯一没有刷新入口的**（统计屏有 `.stv-bar` 那颗、
   效果评估屏 ③ 卡头有那颗）：`load()` 只在 `onMounted` 与上传 / 卸载之后跑 ⇒
   别的超管刚传了一条、或盘上新冒出一个「读不出来的目录」，你这一屏**永远看不到**，
   只能切走再切回。
   🔄 2026-10-05（用户：「这个导出选中应该放在刷新按钮的左边，列表的右上角。然后默认是
   隐藏的」）：两颗键**同属一个贴右的组**，`.skv-h-act`（`margin-left:auto`）挂在
   **那层恒在的外层 div** 上 —— ⛔ 不是里面任何一颗。
   🔴 判据是**类挂在哪一层 / 组内次序**，⛔ 不是"看起来在右边"（观感量尺不进本批判据）。 */
/* ⚠️ 取法是**从那个 `<span>已装技能` 起、到它后面第一个 `</div>` 止**，⛔ 不是
   `/已装技能[\s\S]*?<\/div>/` —— 全文件第一处「已装技能」在**加载态那句**
   （`正在读取已装技能…`）里，那样切出来的头一段是上传卡的 `.skv-help`，
   于是判据**恒红**（本批第一版就是这么写的，当场就红）。
   ⚠️ 那第一个 `</div>` 现在落在外层组的收口上（2026-10-05 起组外又包了一层），
   两颗键都还在切片之内 —— 以后再挪布局，先确认这一刀仍切得着那两颗。 */
const hdrFrom = viewSrc.indexOf('<span>已装技能')
const hdr = hdrFrom < 0 ? '' : viewSrc.slice(hdrFrom, viewSrc.indexOf('</div>', hdrFrom))
const grpTag = /<div class="skv-h-act skv-h-grp">/.exec(hdr)
const expIdx = hdr.indexOf('@click="exportPicked"')
const refIdx = hdr.indexOf('@click="load()"')
assert(!!grpTag && expIdx >= 0 && refIdx >= 0 && expIdx < refIdx,
  '卡头那组键**整体贴右**（`.skv-h-act` 挂在**恒在的外层 div** 上），且组内**导出在左、'
  + '刷新在右**（用户点名）—— 实得：外层 ' + (grpTag ? '在' : '**没了**')
  + '，exportPicked@' + expIdx + ' / load@' + refIdx
  + '。⛔ 别把 auto 挪回某一颗键上：挂「导出选中」⇒ 没勾选时它一消失，刷新掉回标题右边；'
  + '挂「刷新」⇒ 一勾上导出就落到标题后头（auto 那口空档在刷新**左边**，而导出排在它前面）')
assert(/<button v-if="picked\.length" class="tk-btn sm"/.test(hdr),
  '「导出选中」**默认不渲染**（`v-if="picked.length"` —— 勾上至少一条才出现），'
  + '⛔ 别写回 `rows.length`（那会变成"清单非空就常驻"，而用户 2026-10-05 点名要默认隐藏）')
const hdrBtnTags = hdr.match(/<button[^>]*>/g) || []
const carryAct = hdrBtnTags.filter(t => /class="[^"]*\bskv-h-act\b/.test(t))
assert(hdrBtnTags.length === 2 && carryAct.length === 0,
  '卡头那两颗键⛔ **都不**挂 `.skv-h-act`（auto 只属于外层那一层）—— 实得两颗里 '
  + carryAct.length + ' 颗挂着它。⚠️ 挂哪一颗都错，且都只在**某一种勾选状态下**才露出来')
assert(/@click="load\(\)"/.test(hdr) && /Icons\.refresh/.test(hdr),
  '那颗**刷新**还在（`@click="load()"` + `Icons.refresh`）—— 它是本屏唯一的重读入口')

// ── ④k 🆕 2026-10-05 「版本」那一栏未版本化时显示内容摘要 ──────────────
/* 🔴 起因（用户：「我觉得版本默认v1.0.0呗，如果没有的话……因为现在是空的」）：
   这一格原先是 `s.version || '—'`，而 `SKILL.md` 不写 version 是一条**合法状态**
   （2026-10-05 拍板，生态里流通的技能包普遍只有 name + description）⇒ 未版本化的
   技能**整格是空的**，读起来像坏了 / 没填。
   🔴🔴 取舍：⛔ **不补一个默认 `1.0.0`** —— V2 闸（「同一个版本号的内容必须一字不变」）
   的前提是**作者声明过那个版号**。平台替他声明 = 拿他没做过的声明去拒他：改了正文
   再传 ⇒ 报错让他去升 `SKILL.md` 里的 `version`，而那个文件里**根本没有这一行**。
   ⇒ 改成显示 `s.build`（服务端 `uploaded.build_id` 算的内容摘要前 8 位）：
   恒有值 · 内容真变了才变 · 与 `agent_turns.skill_versions` 的 `未版本化+<同一串>`
   **逐字相同**（用户才拿这一栏对得上"某次运行到底用的哪份正文"）。
   ⚠️ 它**不是版本号**：⛔ 别拿它排序、⛔ 别拿它判"谁更新"。
   ⚠️ 取法：**从 id 那格之后起、到紧随其后的第一个 `<td class="skv-c">` 的 `</td>` 止**。
   🔴 切片特意**从 `<td class="skv-c">` 起**（上面那段说明在它**之前**）——
   说明里正写着 `s.build` / `unknown` / `version` 这些词，从注释里切就会**自己撞自己**
   （[[false-green-test-traps]] 第 25 / 32 条：判据匹配到"邻居"或注释）。 */
const idCell = '<td><code class="skv-id">{{ s.id }}</code></td>'
const idAt = viewSrc.indexOf(idCell)
const afterId = idAt < 0 ? '' : viewSrc.slice(idAt + idCell.length)
const vTd = afterId.indexOf('<td class="skv-c">')
const vCell = vTd < 0 ? '' : afterId.slice(vTd, afterId.indexOf('</td>', vTd) + 5)
assert(/<template v-if="s\.version">\{\{ s\.version \}\}<\/template>/.test(vCell),
  '版本号那一支还在 —— 写了 version 的技能**照显 version**，⛔ 不是两档都印摘要'
  + '（实得切片：' + JSON.stringify(vCell.slice(0, 100)) + '）。⚠️ 少了这一支，'
  + '「这条到底是不是我声明的那一版」当场答不出来')
assert(/<code v-else class="skv-build"/.test(vCell),
  '未版本化时走摘要那一支，且两档**两支必须互斥**（`v-if` / `v-else`）—— '
  + '⛔ 别写成两个独立 `v-if`：那样有版本号的技能会**同时**印出版本号和摘要，一格两义')
assert(/\{\{ s\.build \|\| 'unknown' \}\}/.test(vCell),
  '摘要取不到也不留空（`{{ s.build || \'unknown\' }}` —— 服务端算不出摘要时给的是 '
  + '`unknown`）—— ⛔ 别退回"空就画一个破折号"：那**正是**用户报的那一格')

// ── ④d 🆕 2026-10-05 宽表滚动 / 拖拽上传 / ~~去工作台~~（当天撤掉）/ 复制 id ──
/* 🔴 与 `agentstats_struct_check.js` 那条 `SKIN` 判据**分工不同**：那边钉"三屏共用的
   规则里每个前缀都还在"，这里钉"本屏**用没用上**它"。两条互不覆盖。 */
const cssNow = fs.readFileSync(path.join(REPO, 'src/octoever/static/css/agent.css'), 'utf8')
const scrollRule = /\.tk-scroll-x\{([^}]*)\}/.exec(cssNow)
assert(!!scrollRule && /overflow-x:auto/.test(scrollRule[1])
  && /<template v-else>\s*<div class="tk-scroll-x">\s*<table class="skv-table">/.test(viewSrc),
  '宽表包在 `.tk-scroll-x`（`overflow-x:auto`）里 —— 这张表 8 列**固定 px**（~784），'
  + '不包的话横向溢出会让**整屏连标题一起**被横拖走（`.skv-view` 自己带 `overflow-y:auto`，'
  + '`overflow-x` 因此计算成 `auto`）')

/* ⚠️ 取法是 `<div class="skv-card"` 起、到该标签的 `>` 止 —— 全文件第一处就是**上传卡**
   （另一个 `.skv-card` 是后面的「已装技能」，它在它之后）。 */
const dropCard = (/<div class="skv-card"[\s\S]{0,300}?>/.exec(viewSrc) || [''])[0]
assert(/@drop\.prevent="onDrop"/.test(dropCard) && /@dragover\.prevent/.test(dropCard),
  '上传卡是**拖拽落点**（`@drop.prevent` 且 `@dragover.prevent`）—— 后者不是可选的：'
  + '不 `preventDefault` 浏览器按默认行为处理（把这个文件**打开**），`drop` 根本不触发')
assert(/function onDrop\([\s\S]*?upload\(f\)/.test(viewSrc),
  '拖进来的包走**同一个 `upload()`**（⛔ 不另起一条上传路径 —— 两条必然漂：覆盖勾选框 / '
  + '上限提示 / 失败提示只会在一半的入口上生效）')

/* 🔄 2026-10-05（用户）：「**去工作台勾选**」那颗按钮 + 它旁边那句说明**整块撤掉了**
   —— 原文是「这个提示去掉」。它原先的判据是"必须有 `v-if="app.moduleOn"`"
   （模块关掉时侧栏没有「对话」，切过去 = 主区空白且不报错），现在那颗不存在了
   ⇒ 判据**反过来**：⛔ 别再加回来。
   ⚠️ 撤掉的是**入口**，⛔ 不是那句话：信息仍在上面那段 `<p>` 里，
   `装上来只是「平台有了这条」` 那条断言（本文件 ③ 段）照旧盯着它。
   ⚠️ 若哪天真要恢复入口，先删这条、再按老写法把 `moduleOn` 那道门一起加回来。 */
assert(!/app\.activeTab\s*=\s*'chat'/.test(viewSrc),
  '⛔ 本屏**不再**有"切到工作台"的入口 —— 那颗按钮 2026-10-05 按用户要求撤掉'
  + '（它和上面 `<p>` 里那句「还得在工作台的『技能』组里勾上」是同一件事说两遍）')

/* ⚠️ 这两条钉的是**开头**（`<button class="…" @click="…"`），⛔ **不带收尾的 `>`**：
   2026-10-05 这颗键上又挂了 `:style`（就地反馈），开标签变成了多行 ——
   钉到 `>` 的那一版会静默失配，而红字说的是"没有复制键"，指错方向。 */
assert(/<button class="tk-btn leave sm" @click="copyId\(s\.id\)"/.test(viewSrc)
  && /import \{ copyText \} from '\.\.\/lib\/clipboard\.js'/.test(viewSrc),
  '每行有「复制 id」，且走 `lib/clipboard.js` 的 `copyText`（⛔ 不自己写 '
  + '`navigator.clipboard` —— 本平台是 `http://<内网 IP>:8000` 部署，那个 API '
  + '**只在安全上下文里存在** ⇒ 只写现代 API 的那句会静默失效）')

/* ── ④i 🆕 2026-10-05（用户：「那个复制 id，点击不要右上角 toast，直接原按键显示已复制即可」）──
   把成功反馈从顶栏 toast 挪到**那颗键自己身上**。四条判据钉四件不同的事，⛔ 不合并：
   标记的**类型** / 键上的**长相** / 成功的**静默** / 计时的**收尾**。 */

/* ① 标记存的是 **id**，⛔ 不是布尔。
   ⚠️ 布尔不是"也能跑"：`true` 会让**每一行**同时显示「已复制」（`copiedId === s.id`
   恒假 ⇒ 反过来说是**一颗都不亮**）—— 两种写法在界面上都"看着有反应"，而变异
   N36 就是把它换成布尔，看这条红不红。 */
assert(/const copiedId = ref\(null\)/.test(viewSrc)
  && /copiedId === s\.id/.test(viewSrc)
  && /copiedId !== s\.id/.test(viewSrc),
  '「已复制」的标记存的是 **id**（`copiedId`，初值 `null`），⛔ 不是布尔：'
  + '一行一个标记，复制另一行时被覆盖 ⇒ 上一颗**自己**灭、同刻只亮一颗')

/* ② 就地反馈的**长相**：文字换成「已复制」、图标撤掉、描边走 `--c-success`。
   三条必须同在一颗键上 —— 只换字不撤图标会把键撑宽，而它右边紧挨着「卸载」。 */
assert(/copiedId === s\.id \? '已复制' : '复制 id'/.test(viewSrc)
  && /v-if="copiedId !== s\.id" v-html="Icons\.copy"/.test(viewSrc)
  && /color:var\(--c-success\);border-color:var\(--c-success\)/.test(viewSrc),
  '复制成功的反馈**就地**落在那颗键上（文字转「已复制」+ 图标撤掉 + 描边转 '
  + '`--c-success`）—— ⛔ 别退回顶栏 toast：用户的眼睛此刻正落在**这一行**上'
  + '（口径见 `ChatView::copyAnswer` 与 `crawl-no-toast-policy`）')

/* ③ 成功那一支**一个 `app.t` 都不发**，而**失败那一支照旧发**。
   判据落在 `copyId` 的**函数体**上（⛔ 不是全文件 grep：全文件里 toast 多得很，
   那样写等于什么都没判）。`app.t(` **恰好一次**是关键的一半 —— 只判"失败发得出来"
   的话，成功那支又加一条 toast 照样绿。 */
const copyFnSrc = (/async function copyId\(id\) \{[\s\S]*?\n\}/.exec(viewSrc) || [''])[0]
assert(copyFnSrc !== ''
  && (copyFnSrc.match(/app\.t\(/g) || []).length === 1
  && /if \(!ok\)[^\n]*\{?[^\n]*app\.t\(/.test(copyFnSrc),
  '`copyId` 里 `app.t(` **只此一处**，且在 `if (!ok)` 那一支内 —— 成功**静默**'
  + '（不需要任何人改行为），失败**必须弹**（剪贴板被拒 / 非安全上下文 / 浏览器不支持，'
  + '三种都表现为"点了没反应"，用户会以为复制好了、粘出来是空的，而那颗键没有自己的错误位）')

/* ④ 计时器两处收尾：重击时先 `clearTimeout`（否则连点两次，第一颗计时器先醒、
   把刚亮的标记提前抹掉），卸载时也清（组件没了它还醒着，会去写一个拆掉的 ref）。 */
assert(/if \(copyTimer\) clearTimeout\(copyTimer\)/.test(viewSrc)
  && /onUnmounted\(\(\) => \{ if \(copyTimer\) \{ clearTimeout\(copyTimer\); copyTimer = null \} \}\)/
    .test(viewSrc),
  '「已复制」的回落计时器**两处都清**：重击时 `clearTimeout`（连点两次不会提前灭）+ '
  + '`onUnmounted` 里清（本屏只此一个计时器，新加一个就要在这里也加一句）')

/* ── ④e 🆕 2026-10-05（用户）：「三个按钮分别 hover 时添加不同颜色」+「卸载弄成武装」──
   🔴 两条判据都**只判字面**（`class="…"` / `String(s.id)`），⛔ 不判"渲染出来是不是真有色"：
   颜色由 `.tk-btn.go/.leave/.danger` 那三条既有规则给，而它们的对比度另有
   `tests/test_agent_css_scale.py::test_三颗键的_hover_填充各自达_AA` 现算把守
   —— 也就是说**这一屏的色相正确性不在本文件里**，本文件只管"接线接对了没有"。 */
const actTiers = [
  ['<button class="tk-btn go sm" :disabled="exporting" @click="exportOne(s)">',
    '导出', 'go', '蓝'],
  ['<button class="tk-btn leave sm" @click="copyId(s.id)"', '复制 id', 'leave', '琥珀'],
  ['<button class="tk-btn danger sm"', '卸载', 'danger', '红'],
]
for (const [lit, label, tier, hue] of actTiers) {
  assert(viewSrc.includes(lit),
    `操作列的「${label}」那颗是 \`.tk-btn.${tier}\`（${hue}的 hover 填充）—— `
    + '这一列三颗键**各占一个色相**，2026-10-05 用户点名要的；⛔ 别退回裸 `.tk-btn`'
    + '（裸档 hover 只变描边和字色、**没有填充**，三颗键悬停起来长得一样）')
}

/* 🔴 卸载 = **两击武装**。这条判据必须落在**模板**上（⛔ 不是只判脚本里有 `press(`）：
   `press()` 在脚本里、按钮在模板里 —— 两者只接上一半时的症状是**点第一下什么都不发生**
   （没有任何红灯），而那恰好与控制台里"忘了 import"长得不一样，很难查。 */
assert(/class="tk-btn danger sm" :class="armed === String\(s\.id\) \? 'arm-on' : ''"/.test(viewSrc)
  && /<span v-if="armed === String\(s\.id\)" class="arm-txt">确认卸载<\/span>/.test(viewSrc),
  '卸载那颗是**两击武装**：`:class` 挂 `arm-on`（红实心）+ 武装态文字逐字是「确认卸载」，'
  + '且键与 `press()` 同样是 `String(s.id)`（两处不同形 ⇒ 第一击点了没反应，而全屏无报错）')

/* ⚠️ 判据抠的是**接线形态**（`const deletingId = ref(` / `class="skv-confirm"`），
   ⛔ 不是裸串 —— 裸串第一版就红在自己身上：`.vue` 里那句解释性注释正写着
   "`deletingId` 那个 `ref` 随之删掉了"。这就是本仓第 25 条陷阱的同族
   （**判据自己也是代码，也会被注释里的字面量骗**，我在 `cube` 那条上刚踩过一次）。 */
assert(!/const deletingId\s*=\s*ref\(/.test(viewSrc) && !/class="skv-confirm"/.test(viewSrc),
  '⛔ 旧的「确定卸载？[确认][取消]」那套**不许再回来**：常驻一个待确认框 = 同一屏里'
  + '两套"待删"长相（本仓成语是"红实心只有一个意思：已武装"），而且推翻它要点「取消」'
  + '比直接再点一次「卸载」还贵；`armed` 是"当前待删 id"的**唯一**真值源，'
  + '`deletingId` 留着就是第二个（不同步即静默的谎）')

/* 🔴 两击守卫必须在**发请求之前**。`arm.js` 的 `press()` 第一击返回 false ⇒ 这里必须
   当场 return；漏了它 = 单击即删，而**界面上仍然会渲染武装态**（第二击那句永远看不到），
   也就是说肉眼看不出区别、只有真删了才发现。 */
const unFn = (/async function uninstall\(id\)[\s\S]*?\n\}/.exec(viewSrc) || [''])[0]
assert(unFn.indexOf('press(String(id))') > 0
  && unFn.indexOf('press(String(id))') < unFn.indexOf('app.uninstallSkill'),
  '`uninstall()` 里 `press(String(id))` 的守卫**在 `app.uninstallSkill` 之前**'
  + '（⛔ 别把 `press()` 挪到请求之后：那样两次点击落在同一个武装态上 = 单击即删）')

/* ── ④g 🆕 2026-10-05：屏底那块常显提示**按用户要求去掉**了 ─────────────
   （「卸载是直接删掉这个目录、不检查谁在用；勾过它的空间会变成『勾了但平台没有这条技能』」）
   🔄 与「去工作台勾选」那颗按钮同一天、同一处置：**去掉的是那个东西本身，事实一个字没变**
   ⇒ 判据也跟着**反转成负断言**，而不是整条删掉（删掉 = 下次谁再贴回来没有任何东西会响）。
   ⚠️ 判据钉的是**元素形状**（`<div` + 那个 class）⛔ 不是那句话的文案：`.vue` 里解释
   "这块为什么没了"的注释**必然要说起它**，拿文案当判据会红在自己身上 —— 本文件已吃过三次
   （`cubeRefs` / `deletingId` / `affected_tenants`，见 `false-green-test-traps` 第 25 条）。
   上面 73 行那条注释里也有 `class="skv-help"` 这个串，所以判据必须连**标签名一起**钉。 */
assert(!/<div class="skv-help">/.test(viewSrc),
  '⛔ 屏底那块「卸载不检查谁在用 / 去那边自己取消勾选」的常显提示**不许贴回来**'
  + '（2026-10-05 按用户要求去掉）：信息仍在操作列那颗键的 `title` 里、'
  + '空间侧也仍由 `AgentConfigPanel` 的 `unknown_ids` 那一行交代')

/* ── ④h 🆕 2026-10-05 换页栏（用户：「能学习外部工具 tab 页，也加上换页控件，一样的样式即可」）──
   ⚠️ 这一组⛔ 不是在钉"有没有一个换页栏"，而是钉**三处会静默说谎的地方**：
     ① `v-for` 还迭代 `rows`（栏在、页码也在动，而每一页都把 50 行全画出来 —— 什么都不报错）；
     ② 「共 N 条」读成 `paged.length`（永远是 10）；
     ③ 表头那颗仍勾**全量**（勾一下 50 条被选中，而屏幕上只看得见 10 条）。
   另有一条与"翻页手感"无关、但会真出错的：页码越界（卸载掉本页仅剩那条 / 窗口变矮）后
   停在**不存在的页码**上 —— 行区空着，而换页栏还写着「第 3 / 2 页」。 */
const pagerSrc = (/<div v-if="totalPages > 1" class="skv-pager">[\s\S]*?<\/div>/.exec(viewSrc) || [''])[0]
assert(pagerSrc.length > 0,
  '换页栏在，门是 `v-if="totalPages > 1"` —— **只有真需要翻的时候才出现**'
  + '（🔄 2026-10-05 用户：「如果条数不多，就不需要换页，可以先不用展示」）：'
  + '一条都没有时行区已是大字空态，而 3 条 / 8 条时它⛔ 一件都点不动却照占一整行。'
  + '⚠️ 判据要认 `totalPages > 1`，⛔ **不是** `rows.length > PAGE_SIZE`：'
  + '后者是第二份"每页几条"的真值源，改 `PAGE_SIZE` 时会静默失配')
const pagerParts = ['skv-pg-total', 'skv-pg-b', 'skv-pg-pill', 'skv-pg-gap', 'skv-pg-goto', 'skv-pg-in']
assert(pagerParts.every(c => pagerSrc.includes(c))
  && (pagerSrc.match(/skv-pg-b/g) || []).length === 2,
  '换页栏是**八件**（照 `ToolsView` 的 `.tv-pager` 逐字搬，类名只换前缀）：'
  + '共 N 条 · ◀ 上一页 · 「第 X 页」药丸 · / 共 Y 页 · 下一页 ▶ · 跳至 · 输入框 · 页')
assert(/\.slice\(\(page\.value - 1\) \* PAGE_SIZE, page\.value \* PAGE_SIZE\)/.test(viewSrc)
  && /<tr v-for="s in paged" :key="s\.id">/.test(viewSrc),
  '🔴 表格迭代的是 **`paged`**（切过页的那一份），⛔ 不是 `rows`：迭代 `rows` 的话换页栏与页码'
  + '**照旧全都在动**、什么都不报错，而每一页都把全部行画出来')
assert(/<span class="skv-pg-total">共 \{\{ rows\.length \}\} 条<\/span>/.test(pagerSrc),
  '🔴 「共 N 条」读 **`rows.length`**（读到的总数），⛔ 不是 `paged.length` —— 后者是本页条数，'
  + '写上去会永远显示「共 10 条」，而用户以为平台就这么多')
assert(/\.every\(s => picked\.value\.includes\(s\.id\)\)/.test(viewSrc)
  && /function togglePage\(e\) \{[\s\S]*?for \(const r of paged\.value\)/.test(viewSrc),
  '🔴 表头那颗是**「全选本页」**（`allPagePicked` / `togglePage` 都只看 `paged`）：有了换页之后，'
  + '「勾上表头却把另外几页也勾走」是这一屏最容易被误读的一处，而「导出选中（N）」那个 N 会跟着跳')
assert(/const headSel = ref\(null\)/.test(viewSrc)
  && /headSel\.value\.indeterminate = on > 0 && on < paged\.value\.length/.test(viewSrc)
  && /watch\(\[picked, page, rows\]/.test(viewSrc),
  '🔴 半选态是**原生属性**（`indeterminate` 没有 `:prop` 绑定）⇒ 必须 `ref` + 一条 `watch` 手写，'
  + '而依赖里**必须有 `page`**：翻页换了一批行，半选态要跟着重算'
  + '（少了它，第 1 页的半选态会留在第 2 页）')
assert(/function gotoPage\(n\) \{ page\.value = Math\.min\(Math\.max\(1, n\), totalPages\.value\) \}/
  .test(viewSrc)
  && /function goJump\(\) \{[\s\S]*?if \(n !== page\.value\) gotoPage\(n\)\n\}/.test(viewSrc),
  '🔴 页码夹取**只此一处**（在 `gotoPage`）：`goJump` 只取整、把夹取整件事交出去 —— 与 `ToolsView`'
  + '那条纪律同源（爬虫那版在两处各夹一遍，改了一处另一处还留着旧边界）')
assert(/watch\(totalPages, n => \{ if \(page\.value > n\) page\.value = n \}\)/.test(viewSrc),
  '🔴 条数变小后要把越界页码**夹回来**：少了它，用户在第 3 页卸载掉本页仅剩的那条，'
  + '会停在一个**不存在的页码**上 —— 行区空着，而换页栏还写着「第 3 / 2 页」')
const pagerCss = /\.skv-pager\{([^}]*)\}/.exec(cssNow)
const pillCss = /\.skv-pg-pill\{([^}]*)\}/.exec(cssNow)
assert(!!pagerCss && /\.skv-pg-b\{/.test(cssNow) && /--c-surface-alt/.test(pagerCss[1]),
  '🔴 换页栏的 CSS 在 `agent.css` 里，底走 `--c-surface-alt` —— ⛔ **别照抄爬虫那份的纯白底**'
  + '（本文件的卡底就是它，照抄等于看不见那块底）')
assert(!!pillCss && /var\(--grad-page\)/.test(pillCss[1]) && !/linear-gradient/.test(pillCss[1]),
  '🔴 页码药丸复用 `:root` 里**同一个** `--grad-page` —— ⛔ 别在这里写第三处 `linear-gradient(`'
  + '（那个 token 存在的全部理由就是"全文件只此两处渐变"）')

/* 🆕 2026-10-05：同 id 的包装上去，改的是**每一个勾着它的空间**的系统提示词
   —— 上传侧必须把「有几个空间正勾着它」说出来（服务端在装成功之后回吐
   `affected_tenants`，见 `admin/agent_skill_routes.py`）。

   🔴 判据判的是**这条数有没有喂进那句话**，⛔ 不是"文件里出现过 `affected_tenants`"：
   只判字面的话，把 `const n = ...` 留着、却把 `+ (n ? …)` 那段删掉，
   界面照样全绿而用户一个字都看不到 —— 这正是本仓第 25/27 条那一族
   （「值接上了」≠「这一屏会去取它」，反过来也成立）。
   ⚠️ 取法是**从函数头到它自己那个顶格 `}`**：函数体内所有闭合花括号都是缩进的，
   所以 `\n}` 第一次出现必定是它的结尾。
   🔴🔴 **取 `n` 这一半必须是接线形态**（`const n = <含 affected_tenants 的表达式>`），
   ⛔ 不能是 `indexOf('affected_tenants')` —— 上面那段说明**自己就写着这个词**，
   于是 `const n = 0` 照样命中、变异静默变绿（2026-10-05 实测：N29 第一次就是这么没红的，
   与 `cubeRefs` / `deletingId` 那两次同一个坑）。 */
const upViewFn = (/async function upload\(file\)[\s\S]*?\n\}/.exec(viewSrc) || [''])[0]
const nIdx = upViewFn.search(/const n = [^\n]*affected_tenants/)
const msgIdx = upViewFn.indexOf("msg.value = '已装：'")
assert(nIdx >= 0 && msgIdx > 0 && nIdx < msgIdx && /\+ \(n \?/.test(upViewFn.slice(msgIdx)),
  '上传成功的提示里带上了「有几个空间正勾着它」：`affected_tenants` 要**先取出来**'
  + '（`const n = …`）、再**喂进那句 `msg.value`**（`+ (n ? …)`）。'
  + '⚠️ 判据是 `n > 0` 而不是覆盖勾选框：卸载过再传的情形下勾选框是**没勾**的，'
  + '而那恰恰是"空间侧没人同意过、却被自动恢复了挂载"的那一步')

// ── ⑤ 门户那边**真的搬走了**（而不是抄了一份）──────────────────────
assert(!/agent-skills/.test(portal),
  '🔴 `user.html` 里已经**没有** `agent-skills` 了 —— 搬成了抄的代价是两条真值（上限口径 / 删除语义 / 那句话），任何一处改了另一处会**静默说谎**')
assert(!/loadAgentSkills/.test(portal),
  '`user.html` 里也没有 `loadAgentSkills` 这个死方法（删站点不删方法 ⇒ 下次有人照着它写第三份）')

// ── ⑥ SFC 编得过 + 产物侧 ─────────────────────────────────────────
assert(!view.err, '`SkillUploadView.vue` 模板/SFC **编得过**（少一个 `</div>` 之类在这里就红，⛔ 不是等白屏）'
  + (view.err ? '：' + view.err : ''))
assert(!appv.err, '`App.vue` 编得过（新加的 import / 那一行 push 写坏了在这里就红）'
  + (appv.err ? '：' + appv.err : ''))

const distJs = path.join(DIST, 'js')
const bundles = fs.readdirSync(distJs).filter(f => /^index\..+\.js$/.test(f))
assert(bundles.length === 1, 'dist 里恰好一个 index.<hash>.js（实际：' + bundles.join(', ') + '）')
/* 🔄 🆕 2026-11-07：八屏改成 `defineAsyncComponent`（`App.vue`）之后，本屏的静态类名
   住在**自己的按需块**里，入口块里一个都没有 ⇒ 只读入口块会把"真的进了构建"判成红。
   ⚠️ `bundles.length === 1`（入口块唯一）**不动** —— 那是另一件事。 */
const js = bundles.length
  ? [bundles[0], ...fs.readdirSync(distJs).filter(f => f.endsWith('.js') && f !== bundles[0])]
      .map(f => fs.readFileSync(distJs + '/' + f, 'utf8')).join('\n')
  : ''
assert(js.indexOf('/api/v1/admin/agent/skills') >= 0,
  '产物里有那个端点（改了源码忘了重建 ⇒ 线上仍是旧那份）')
assert(js.indexOf('skv-view') >= 0, '产物里有 `.skv-view`（这一屏真的进了构建）')
assert(js.indexOf('skv-h-act') >= 0,
  '产物里有 `.skv-h-act`（卡头那组键的定位类，2026-10-05 起挂在**包着两颗键的外层 div** 上）'
  + '⇒ 它真的进了构建（源码加了、忘了 `npm run build` 的话线上那份还没有它）')
/* 🆕 2026-10-05：新类 `.skv-h-grp` 也走同一道产物闸 —— 它只出现在**本屏**，
   ⛔ 不像 `skv-h-act` 那样可能与别处撞名（那条断言挑的正是"本屏独有"的类）。 */
assert(js.indexOf('skv-h-grp') >= 0,
  '产物里有 `.skv-h-grp`（组内那层 flex 间距）⇒ 新包的那层 div 真的重建进了线上那份')
/* 🔴 **指纹挑静态 class 名，⛔ 别挑中文按钮文案**：本批第一版这里写的是
 *  `js.indexOf('导出选中')`，而**它当时就已经是绿的** —— 产物里那个串来自
 *  `ExtView.vue` 里另一颗**同名按钮**（`导出选中（N）`）。也就是说那条断言
 *  在源码改动之前就成立，**它测的从来不是这一屏**（假绿陷阱：断言匹配到了邻居）。
 *  `.skv-h-act` 是本批新加的类名，今天产物里 0 次 —— 它只会因为我改了源码并重建才变绿。
 *  ⚠️ 同文件上面那条注释写的正是这条纪律（"判据是**子串**匹配 ⇒ 挑静态 class 名"），
 *  我在同一处又犯了一次。 */

console.log(bad ? '\n🔴 ' + bad + ' 条不符' : '\n✅ 结构核对全部通过')
/* 收尾用 `process.exitCode` 而**不是** `process.exit()`：stdout 是管道时（`mutate.js`
   就是这么调它的）`process.exit()` 会丢掉还没刷出去的尾部 ⇒ "报了红"与"没报红"
   在装置眼里长得一样，被记成「检查自己崩了」。 */
process.exitCode = bad ? 1 : 0
