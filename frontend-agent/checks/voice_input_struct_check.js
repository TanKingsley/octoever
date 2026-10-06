/* 语音输入：**输入框右侧那颗键的三态** + 录音链路里那几处会静默坏掉的形状（2026-10-07）。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = SFC AST + JS 文本 + CSS 文本 + 变异。
 * 每条断言都必须能被打红（本仓铁律：没红的断言是空断言）。
 *
 * ## 用户要的是什么
 *
 * 「输入框右侧目前是一个发送的按钮，先默认展示一个录音机的按钮。如果用户文字输入则改为
 *   原有的发送按钮，相当于用户现在文字输入，如果是点击了录音机按钮，则开始进行语音输入」。
 * ⇒ **三态、顺序是 停止 > 发送（有字）> 麦克风（空）**，判据只有一个：输入框里有没有字。
 *
 * ## 🔴🔴 本文件最贵的两条
 *
 * 1. **中间那支的判据必须逐字是 `input.trim()`**。改成 `!input.trim()`（或 `input`）之后，
 *    三个分支**都还在、顺序也没变**，界面看上去完全正常 —— 但空输入时显示的是发送键、
 *    有字时显示麦克风，与用户要的**正好相反**。这是本屏唯一一处"改一个字符、行为整个反过来、
 *    而所有静态检查与 build 全绿"的地方。
 *
 * 2. **那颗键上不能留着 `:disabled="!input.trim()"`**（旧发送键的属性），而它恰恰是
 *    "最顺手的那一版"—— 从发送键抄过来时它本来就在。留着它的后果是**空输入时那颗麦克风
 *    永远是灰的、点不动**：麦克风只在"有字"时才可取用，而有字时它又已经被发送键顶掉了
 *    ⇒ 功能**整个**不可达，而模板读起来一字不差。
 *
 * ## 另外几条各自会静默坏掉的形状
 *
 * 3. 🔴 **图标抄成 `Icons.send`**：那颗键看起来还是发送键 ⇒ 等于没做，而结构全对。
 * 4. 🔴🔴 **`_encodeWav` 的钳位去掉** ⇒ 解码样本略微越界时 `× 32767` 会绕回一个反向大尖峰
 *    （一声爆音）。**不报错**，只是识别悄悄变差 —— 本仓最想避免的那一类失败。
 * 5. 🔴 **重采样改成 48k** ⇒ 侧车 400（格式闸门是硬的）。这条**有回执**，但它守的是
 *    "全链路只有一处产出格式"：前端一旦自己产错，用户拿到的是一句他看不懂的格式报错。
 * 6. 🔴 **store 里直连 `:8003`**：那个地址浏览器**够不着**（跨源 + 侧车无 CORS；
 *    容器里还没发布端口）⇒ 一定是网络错，而代码看着更"直"。
 * 7. 🔴 **卸载时不关麦克风** ⇒ 标签页上"正在录音"的红点一直亮着，界面已经换走了。
 *
 * ⚠️ 断言前**必须剥注释**：ChatView.vue / app.js / agent.css 里逐字写着 `input.trim()`、
 * `Icons.mic`、`OfflineAudioContext`、`/agent/asr` 这些词（注释与代码互为解释）⇒ 不剥就是
 * 满分自欺（[[false-green-test-traps]] 第 25 条那一族）。脚本侧用 babel 的 `ast.comments`
 * 偏移**等长填空**；CSS 侧剥 `/* * /`；模板侧走 AST，天然没有注释。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const REPO = path.join(ROOT, '..')          // 仓根
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const ELEM = 1
const CHAT = 'src/views/ChatView.vue'
// ⚠️ 相对**仓根**（下面 `path.join(REPO, CSS)` 用），⛔ 别跟 MUTATIONS 的 `target` 混了
//    —— 那些是相对 `frontend-agent/`（`mutate.js` 的 ROOT），要带 `../`。
const CSS = 'src/octoever/static/css/agent.css'

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  fn(node)
  for (const k of ['children', 'branches', 'elseBranch']) {
    const v = node[k]
    if (Array.isArray(v)) v.forEach(n => walk(n, fn))
    else if (v) walk(v, fn)
  }
}

/** 绑定属性的**原文**（`loc.source` 是整条指令，如 `v-else-if="input.trim()"`）。
 *  ⚠️ 指令的 `name` 去掉了 `v-` / `:` / `@` 前缀（`@click` ⇒ name `'on'` + arg `click`）。 */
function propSource(node, name, argName) {
  const p = (node.props || []).find(x =>
    x.type === 7 && x.name === name && (!argName || (x.arg && x.arg.content === argName)))
  return p && p.loc ? p.loc.source : null
}

function classOf(node) {
  const p = (node.props || []).find(x => x.type === 6 && x.name === 'class')
  return (p && p.value && p.value.content) || ''
}

/** 把注释**等长填空**（换行保留）⇒ 偏移不变，同一份 AST 的 `start`/`end` 仍可用。 */
function blankRanges(text, ranges) {
  let out = text
  for (const r of [...ranges].sort((a, b) => b.start - a.start)) {
    out = out.slice(0, r.start) + text.slice(r.start, r.end).replace(/[^\n]/g, ' ') + out.slice(r.end)
  }
  return out
}

const flat = s => (s || '').replace(/\s+/g, ' ')

// ══ ① 模板：那颗键的三态 ═══════════════════════════════════════════════════
const chatSrc = fs.readFileSync(path.join(ROOT, CHAT), 'utf8')
const parsed = sfc.parse(chatSrc, { filename: CHAT })
assert(parsed.errors.length === 0,
  'SFC 解析无错' + (parsed.errors.length ? ' —— ' + parsed.errors[0].message : ''))
const descriptor = parsed.descriptor
/* 🔴 `descriptor.template.ast` 是 `type:0` 的 **ROOT 容器**，⛔ 不是 `.chat-wrap` 那个根元素。
   照 `walk([ast])` 写会**一个元素都遍历不到** ⇒ 下面每条都恒红
   （见 [[vue-sfc-template-ast-root]]：恒红是装置自己造的，先怀疑装置再怀疑被测物）。 */
const tplRoot = descriptor.template.ast.children[0]

const sendBtns = []
walk(tplRoot, n => {
  if (n.type === ELEM && /(^|\s)composer-send(\s|$)/.test(classOf(n))) sendBtns.push(n)
})
/* 阳性对照：取不到节点时下面整段会**静默跳过**（本仓栽过的那种"全绿的空洞"）。 */
assert(sendBtns.length === 3,
  `① 输入框右侧恰好三支 \`.composer-send\`（停止 / 发送 / 麦克风，实得 ${sendBtns.length} 支）`
  + ' —— 少一支说明某一态被合并掉了，而"三态"正是用户要的形态')

// 按**源码位置**排序 ⇒ 下面判的是**顺序**，⛔ 不是"三支都在"。
const ordered = sendBtns.slice().sort((a, b) => a.loc.start.offset - b.loc.start.offset)
const ifs = ordered.map(n => propSource(n, 'if') || propSource(n, 'else-if') || propSource(n, 'else'))

assert(ordered.length === 3
  && /^v-if="sending"$/.test(ifs[0] || '')
  && /(^|\s)stop(\s|$)/.test(classOf(ordered[0])),
  '② 第一支是「停止」：`v-if="sending"` + `.composer-send.stop`'
  + `（实得 ${JSON.stringify(ifs[0])} / \`${classOf(ordered[0])}\`）`
  + ' —— ⚠️ `sending` 那条必须排在最前：流式期间那格是「停止」，与输入框里有没有字无关')

/* 🔴🔴 **本文件最贵的一条**（见抬头 1）：判据必须逐字是 `input.trim()`。
   写成 `!input.trim()` / `input`，三支顺序一字不变、build 全绿，行为整个反过来。 */
assert(ordered.length === 3 && /^v-else-if="input\.trim\(\)"$/.test(ifs[1] || ''),
  '③ 🔴🔴 中间那支的判据**逐字**是 `v-else-if="input.trim()"`'
  + `（实得 ${JSON.stringify(ifs[1])}）`
  + ' —— ⛔ 别改成 `!input.trim()` 或裸 `input`：前者让"空输入显示发送键"（与用户要的正好相反），'
  + '后者把"打了一个空格"也算有字（麦克风静默消失），两种都只差一个字符')

assert(ordered.length === 3 && /^v-else$/.test(ifs[2] || '')
  && /(^|\s)mic(\s|$)/.test(classOf(ordered[2])),
  '④ 最后一支是「麦克风」：`v-else` + `.composer-send.mic`'
  + `（实得 ${JSON.stringify(ifs[2])} / \`${classOf(ordered[2])}\`）`
  + ' —— 它是 `v-else`（**兜底**）而不是又一个 `v-else-if`：再加一个条件表达式，'
  + '就多出一处能漂的判据 —— 三支必须同源于「有没有字」这一件事')

assert(ordered.length === 3 && /Icons\.mic/.test(ordered[2].loc.source),
  '⑤ 麦克风那支的图标**逐字**是 `Icons.mic` —— ⛔ 抄成 `Icons.send` 的话那颗键看起来'
  + '还是发送键，等于这条功能没做，而结构（三支、顺序、判据）**一条都不红**')

/* 🔴🔴 抬头 2：`:disabled="!input.trim()"` 是发送键的旧属性，"从发送键抄过来"时它本来就在。
   留着它的后果：空输入时那颗麦克风**永远是灰的、点不动** —— 而有字时它又已被发送键顶掉
   ⇒ 录音这条路**整个**不可达，模板却读起来一字不差。 */
assert(ordered.length === 3 && /^:disabled="transcribing"$/.test(propSource(ordered[2], 'bind', 'disabled') || ''),
  '⑥ 🔴🔴 麦克风那支的 `:disabled` 判据是 `transcribing`（正在转写），'
  + `⛔ **不是** \`!input.trim()\`（实得 ${JSON.stringify(propSource(ordered[2], 'bind', 'disabled'))}）`
  + ' —— 后者是发送键扫过来的旧属性：空输入时它恒真 ⇒ 那颗键永远是灰的、点不动，'
  + '而有字时它又已经被发送键顶掉了 ⇒ **录音整个不可达**，且模板看着毫无问题')

assert(ordered.length === 3
  && /:class="\{ rec: recording \}"/.test(ordered[2].loc.source),
  '⑦ 麦克风那支在录音中换外观（`:class="{ rec: recording }"`）—— 没有它，"正在录音"'
  + '与"待命"在屏上长得一模一样，用户按了不知道有没有开始录')

// ══ ② 脚本侧：录音链路 ═════════════════════════════════════════════════════
const script = sfc.compileScript(descriptor, { id: 'x' }).content
const jsAst = parser.parse(script, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
const code = blankRanges(script, jsAst.comments || [])
/** `function <name>(…) {…}` 的**源码切片**（已剥注释）。
 *  ⚠️ 必须**递归全树**：`compileScript` 把 `<script setup>` 的语句全塞进
 *  `export default { setup() { … } }` 里 ⇒ 只扫 `program.body` 是一个都取不到的。 */
function fnSource(name) {
  let out = null
  ;(function scan(n) {
    if (!n || typeof n !== 'object' || out) return
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) { out = code.slice(n.start, n.end); return }
    for (const k of Object.keys(n)) {
      if (k === 'loc' || k === 'start' || k === 'end') continue
      scan(n[k])
      if (out) return
    }
  })(jsAst)
  return out
}

const NAMES = ['toggleRec', 'startRec', 'onRecStopped', 'finishRec', 'toWav16kMono', '_encodeWav']
const missing = NAMES.filter(n => !fnSource(n))
// ⚠️ 阳性对照：取不到时下面整段会**静默跳过**。
assert(missing.length === 0,
  `⑧ 取到录音链路六个函数声明（阳性对照：取不到时下面整段会静默跳过）`
  + (missing.length ? ` —— 缺 ${missing.join('、')}` : ''))

/* 🔴 全链路只有**一处**产出格式，而侧车那道闸门是硬的（"格式不对就 400、绝不重采样"）
   ⇒ 这里一旦产错，用户拿到的是一句他看不懂的格式报错。 */
assert(/new OfflineAudioContext\(1, frames, 16000\)/.test(flat(fnSource('toWav16kMono'))),
  '⑨ 🔴 重采样逐字是 `new OfflineAudioContext(1, frames, 16000)`（**单声道 + 16kHz**）'
  + ' —— 侧车只收 16k/单声道/PCM16 且**刻意不重采样**；改成 48000 或 2 声道会当场 400，'
  + '而"设备原生就是 48k"这件事在前端看起来完全正常')

/* 🔴🔴 解码出来的样本**可以**略微越界；直接 `× 32767` 会绕回一个反向大尖峰（一声爆音）。
   不报错，只是识别悄悄变差 —— 本仓最想避免的那一类失败。 */
assert(/Math\.max\(-1, Math\.min\(1, samples\[i\]\)\)/.test(flat(fnSource('_encodeWav'))),
  '⑩ 🔴🔴 `_encodeWav` 逐样本**先钳到 [-1,1]**（`Math.max(-1, Math.min(1, samples[i]))`）'
  + ' —— 去掉它，越界样本 `× 32767` 会绕回反向大尖峰：**不报错**，只是识别悄悄变差')

/* 识别为空是**合法**结果（用户没说话），但必须说出来：静默什么都不做，用户看到的是
   "按了没反应"（同 `asr_service.py` 里 `empty` 那个字段存在的理由，两边是同一件事的两端）。 */
assert(/没识别到内容/.test(fnSource('finishRec') || ''),
  '⑪ 识别为空时**明说**（`recError.value = \'这段录音里没识别到内容\'`）—— 静默返回的话'
  + '用户看到的是"按了没反应"，而那与服务坏了长得一样')

assert(/recError\.value =/.test(fnSource('finishRec') || ''),
  '⑫ 转写失败**就地写进 `recError`**（⛔ 不吞）—— `api()` 自己一字不弹，'
  + '失败提示归调用点；吞掉它就是一种最安静的失败')

/* 🔴 卸载（切去别的屏）时 `MediaRecorder` **不会**因为组件没了就停，轨道还开着
   ⇒ 标签页上"正在录音"的红点一直亮着，而界面已经换走了。 */
assert(/if \(mediaRec\) \{ mediaRec\.onstop = null; mediaRec\.stop\(\); mediaRec = null \}/.test(flat(code)),
  '⑬ 🔴 卸载时**把麦克风关掉**（`onstop = null` + `mediaRec.stop()` + `_stopTracks()`）'
  + ' —— 漏了它浏览器那个"正在录音"的红点会一直亮着，而组件已经卸载、界面上看不见任何异常')

// ══ ③ store：那一跳必须走本站（浏览器够不着侧车）═══════════════════════════
const appSrc = fs.readFileSync(path.join(ROOT, 'src/stores/app.js'), 'utf8')
const appAst = parser.parse(appSrc, { sourceType: 'module', plugins: ['jsx'], attachComment: false })
const appCode = blankRanges(appSrc, appAst.comments || [])

/* 🔴🔴 侧车绑 127.0.0.1、**无鉴权、无 CORS**，而 `audio/wav` 不在 CORS 安全列表
   ⇒ 跨源必触发预检必失败；容器部署里那个端口**根本没发布**。 */
assert(/api\('\/api\/v1\/agent\/asr'/.test(flat(appCode)),
  '⑭ 🔴🔴 `transcribeAudio` 发的是本站的 `/api/v1/agent/asr`'
  + ' —— ⛔ 别直连 `:8003`：那个地址浏览器**够不着**（跨源 + 侧车无 CORS；'
  + '容器里那个端口压根没发布）⇒ 一定是网络错，而代码看着更"直"')

assert(!/8003/.test(appCode.replace(/\/\/[^\n]*/g, '').replace(/^\s*\*.*$/gm, '')),
  '⑮ 🔴 前端源码里**不出现 `:8003`**（侧车地址只活在服务端配置 `asr_service_url` 里）'
  + ' —— 它一旦出现在前端，就是上面那条的另一种写法')

// ══ ④ CSS：录音态与失败行 ══════════════════════════════════════════════════
const css = fs.readFileSync(path.join(REPO, CSS), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '')
assert(/\.composer-send\.mic\.rec\s*\{/.test(css),
  '⑯ 🔴 `.composer-send.mic.rec` 有规则（录音中换底色的落点）—— ⑦ 那个 `:class` 绑了'
  + '而这里没有对应规则的话，录音态**一点外观变化都没有**，两个判据各自都"对"')
assert(/^\.rec-err\s*\{/m.test(css),
  '⑰ 🔴 `.rec-err` 有规则（失败那一行的落点）—— 这条与⑫成对：写了 `recError` 而没有'
  + '任何样式承接，那一行会是裸文字，与光标定在同一层但读不出是"出错了"')
assert(/\.rec-err svg\s*\{[^}]*!important/.test(css),
  '⑱ `.rec-err svg` 的尺寸带 `!important` —— `I()` 发的是**行内** `style="width:18px…"`，'
  + '按规范**优先级高于任何不带 `!important` 的选择器**（本文件里那一族"没生效过"的规则'
  + '就是这么来的，见 `agent.css` 里那段实测）')

// ── 收尾 ────────────────────────────────────────────────────────────────────
console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  console.log(`\n${fail.length} 条不通过`)
  process.exit(1)
}
console.log(`\n全部 ${ok.length} 条通过`)

// ── 变异数据：`checks/mutate.js` 读它（⛔ 不 require 本文件）───────────────────
/* ⚠️ 每条改的都是**"看起来更省事 / 更顺手的那一版"**，⛔ 不是"明显坏掉"。
   共同症状：build 全绿、其余检查全绿、界面上那一屏**看着完全正常**。
   ⚠️ 锚串一律带足前后缀 —— 只写尾缀会打到别的规则上，而目标判据**照样红**
   （第 21 条陷阱，`false-green-test-traps`）。
   ⚠️ `red` 是**断言原文的逐字子串**，⛔ 别照自己的话写（第 33 条陷阱）。 */
const MUTATIONS = [
  ['V1 🔴🔴 中间那支的判据取反（空输入显示发送键、有字显示麦克风，与用户要的正相反）',
   'src/views/ChatView.vue',
   [['v-else-if="input.trim()" class="composer-send" @click="send"',
     'v-else-if="!input.trim()" class="composer-send" @click="send"']],
   '中间那支的判据**逐字**是'],

  ['V2 🔴 判据不 trim（打一个空格 ⇒ 麦克风静默消失）',
   'src/views/ChatView.vue',
   [['v-else-if="input.trim()" class="composer-send" @click="send"',
     'v-else-if="input" class="composer-send" @click="send"']],
   '中间那支的判据**逐字**是'],

  ['V3 🔴🔴 麦克风那支留着发送键的旧 `:disabled` 属性（空输入时那颗键永远是灰的、点不动）',
   'src/views/ChatView.vue',
   [['                  :disabled="transcribing" @click="toggleRec" :title="recTitle">',
     '                  :disabled="!input.trim()" @click="toggleRec" :title="recTitle">']],
   '麦克风那支的 `:disabled` 判据是 `transcribing`'],

  ['V4 图标抄成 `Icons.send`（那颗键看起来还是发送键，等于没做）',
   'src/views/ChatView.vue',
   [['@click="toggleRec" :title="recTitle">\n            <span v-html="Icons.mic"></span>',
     '@click="toggleRec" :title="recTitle">\n            <span v-html="Icons.send"></span>']],
   '麦克风那支的图标**逐字**是 `Icons.mic`'],

  ['V5 🔴 录音中不换外观（"正在录"与"待命"在屏上一模一样）',
   'src/views/ChatView.vue',
   [[':class="{ rec: recording }"', ':class="{ rec: false }"']],
   '在录音中换外观'],

  ['V6 🔴 重采样改成 48k（侧车那道硬闸门当场 400，而"设备原生就是 48k"看着很正常）',
   'src/views/ChatView.vue',
   [['const off = new OfflineAudioContext(1, frames, 16000)', 'const off = new OfflineAudioContext(1, frames, 48000)']],
   '重采样逐字是'],

  ['V7 🔴🔴 `_encodeWav` 不钳位（越界样本绕回反向大尖峰：一声爆音，**不报错**、识别悄悄变差）',
   'src/views/ChatView.vue',
   [['    const v = Math.max(-1, Math.min(1, samples[i]))', '    const v = samples[i]']],
   '逐样本**先钳到 [-1,1]**'],

  ['V8 🔴🔴 store 直连侧车 `:8003`（浏览器够不着：跨源 + 无 CORS；容器里端口没发布）',
   'src/stores/app.js',
   [["const r = await api('/api/v1/agent/asr', { method: 'POST', body: form })",
     "const r = await fetch('http://localhost:8003/asr', { method: 'POST', body: form })"]],
   '发的是本站的 `/api/v1/agent/asr`'],

  ['V9 🔴 卸载时不关麦克风（标签页那个"正在录音"的红点一直亮着，界面已经换走了）',
   'src/views/ChatView.vue',
   [['  if (mediaRec) { mediaRec.onstop = null; mediaRec.stop(); mediaRec = null }',
     '  if (false) { mediaRec.onstop = null; mediaRec.stop(); mediaRec = null }']],
   '卸载时**把麦克风关掉**'],

  ['V10 🔴 `.rec-err svg` 的 `!important` 去掉（`I()` 的行内样式压住普通选择器，尺寸形同虚设）',
   '../src/octoever/static/css/agent.css',
   [['.rec-err svg{width:12px!important;height:12px!important;flex-shrink:0;margin-top:2px}',
     '.rec-err svg{width:12px;height:12px;flex-shrink:0;margin-top:2px}']],
   '`!important`'],
]
