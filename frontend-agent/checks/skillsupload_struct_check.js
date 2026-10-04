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
     `canConfigureExternal` 那一组里」那条，⛔ 不是「显示名是「上传技能」」那条
     —— 写错位装置会判「红了，但红的不是这条」（等于这条变异白做）。 */
  ['N1 侧栏那一项丢了（搬上来却没接线 ⇒ 点了没反应）', 'src/App.vue',
    [["    out.push({ key: 'upload', label: '上传技能', icon: Icons.upload })\n", '']],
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
    [['@change="toggleAll($event)"', '@click="toggleAll($event)"']],
   '不是 `@click`'],
  ['N12 同版本换内容那条提示不写了（管理员被拒后只会以为平台抽风、然后重传一次）',
   'src/views/SkillUploadView.vue',
    [['        <strong>同一个版本号的内容必须一字不变</strong>：装过的 id + version 再传一次、',
      '        <strong>技能包格式</strong>：装过的 id + version 再传一次、']],
   '写在按钮之前'],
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
  '「上传技能」挂在 `canConfigureExternal`（= 超管）那一组里 —— 后端 `agent_skill_routes._require_super_admin` 是同一道门（**连读面也收在里面**：回的是上传者写进系统提示词的原文）')
assert(/label: '上传技能'/.test(cfgBlock), '显示名是「上传技能」')
assert(/icon: Icons\.upload/.test(cfgBlock),
  '图标是 `Icons.upload`（从主仓逐字拷来的那一枚）；⛔ 自己画一个会在窄屏图标态下与另外五个撞形')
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
assert(/import SkillUploadView from '\.\/views\/SkillUploadView\.vue'/.test(appv.src), '`App.vue` 导入了它')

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
assert(/@change="toggleAll\(\$event\)"/.test(viewSrc) && !/@click="toggleAll/.test(viewSrc),
  '🔴 全选勾选框挂 **`@change`**，⛔ **不是 `@click`**（本仓在服务级导出那批踩过：`@click` 与浏览器自己的 '
  + 'toggle 抢同一个动作，现场是**永远勾不上**，而旧断言反着写就成了焊死的绿）')
assert(/同一个版本号的内容必须一字不变/.test(viewSrc),
  '🔴 V2 那条拒绝理由**写在按钮之前**（"改回原来的内容 / 把 version 升上去"两条出路）—— '
  + '只在失败之后才说，管理员的第一反应是"平台抽风了"、然后重传同一个包（再被拒一次）')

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
const js = bundles.length ? fs.readFileSync(distJs + '/' + bundles[0], 'utf8') : ''
assert(js.indexOf('/api/v1/admin/agent/skills') >= 0,
  '产物里有那个端点（改了源码忘了重建 ⇒ 线上仍是旧那份）')
assert(js.indexOf('skv-view') >= 0, '产物里有 `.skv-view`（这一屏真的进了构建）')
assert(js.indexOf('skv-h-act') >= 0,
  '产物里有 `.skv-h-act`（卡头那颗「导出选中」的定位类）⇒ 导出那颗按钮真的进了构建'
  + '（源码加了、忘了 `npm run build` 的话线上那份还没有它）')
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
