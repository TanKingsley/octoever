/* 任务到头时界面对用户说的那几句 —— 必须与**事实**一致。
 *
 * 本文件守 2026-09-28 用户报障带出来的**两句话**，它们是两个独立的缺陷：
 *
 *   ① `TaskCard.vue`「跳过等待，继续」旁边那句：「采集会在后台继续跑完」+「要停它去哪儿点」。
 *      用户点完「跳过等待，继续」看到采集还在跑，问「为啥后台还在跑」。原状是这句话**只写在
 *      按钮的 `title` 里**（悬停才看得见）——而报障时那句 `title` 里**已经写着**
 *      「不会取消那条采集任务」，他仍然读成了「暂停」。⇒ 结论：必须**常显**。
 *      🆕 同一天更晚，用户又问「调度页面…无法实现手动暂停的吗」⇒ 卡片上直接加了
 *      「终止采集」按钮，那一节因此变成**两档分支**（角色够给按钮、不够给指路）。
 *      ⛔ 指路那一档**不能删**：后端端点对角色不够的人回 403（详见 ① 前那段注释）。
 *   ② `ChatView.vue` 的终局小结：`status === 'completed'` **不许单独作数**。
 *      它唯一的意思是「模型把话说完了」，而模型如实回答「我没等到那件事，状态未知」时
 *      **照样为真** ⇒ 只看它就会把残缺的一轮说成「已完成」（用户报障的原句）。
 *      服务端 `alerts/task_notice.py` 的站内/站外两份**同一条判据**（那边由 pytest 守）。
 *   ③ 🆕 2026-10-05 `ChatView.vue`：**唤醒链唯一的送达通道不许被一句说明顶掉**。
 *      采集挂起 → 唤醒这条路**没有 SSE**（`awaiter.sweep_awaited` 传 `emit=lambda _e: None`），
 *      答案只落库 ⇒ 前端**唯一**能看到它的方式就是「任务翻终态 ⇒ 重画会话」。
 *      而「刷新过 / 切走再回来」的待决任务**必然**走 `!m` 那一支（`restore()` 回放出来的
 *      消息没有 `taskId`）⇒ 那里若只推一句说明就返回，答案是**永远不上屏**的
 *      （用户报障原话：「只显示…那条任务已完成」，一刷新答案才出来）。
 *
 * ## 🔴 为什么这里用**源码切片**，而 `taskcard_replayable_check.js` 用 AST 遍历
 *
 * 那两个判据都是**字面源码串**（`const done = row.status === 'completed' && !row.unfinished`），
 * 不是"某个选择器匹配上了没有"。用 AST 去认「这个三元表达式的判据里有没有
 * `!x.unfinished`」等于把一半的语义再实现一遍 —— 那才是会漂的东西。
 * ⇒ 这里做的是 `false-green-test-traps` 里那种**文本钉**（与 py 侧扫 `loop.py` 同款）：
 *   `count(串) === 1` 或 `∈ / ∉`，判据本身也是可被人一眼读懂的。
 * ⚠️ 但**注释要排除掉** —— 否则「把判据写在注释里」就能让断言变绿。
 *   `stripComments` 用的是 babel 的 `ast.comments` 各自的**区间**（⛔ 不用正则剥 `//`：
 *   ChatView 里有 `https://` 这样的串，正则剥法会把代码一起吃掉）。
 *
 * frontend-agent 无测试运行器 ⇒ 唯一真检查 = 结构核对 + 变异（`checks/mutate.js`）。
 */
const fs = require('fs')
const path = require('path')
const ROOT = path.join(__dirname, '..')     // frontend-agent/
const sfc = require(path.join(ROOT, 'node_modules/@vue/compiler-sfc'))
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

const fail = []
const ok = []
function assert(cond, msg) { (cond ? ok : fail).push(msg) }

const ELEM = 1, TEXT = 2, COMMENT = 3

function walk(node, fn) {
  if (!node || typeof node !== 'object') return
  fn(node)
  for (const k of ['children', 'branches', 'elseBranch']) {
    const v = node[k]
    if (Array.isArray(v)) v.forEach(n => walk(n, fn))
    else if (v) walk(v, fn)
  }
}

/** `v-if` / `v-for` / `:title` 的**原文**。🔴 `exp` 常是 COMPOUND_EXPRESSION
 *  （没有 `.content`）⇒ 只有 `loc.source` 是原文。 */
function propSource(node, name, argName) {
  const p = (node.props || []).find(x =>
    x.type === 7 && x.name === name && (!argName || (x.arg && x.arg.content === argName)))
  return p && p.loc ? p.loc.source : null
}

/** 静态属性与绑定属性**都**取（`title="…"` 是静态的那种，`propSource` 认不到）。 */
function attrValue(node, name) {
  const p = (node.props || []).find(x =>
    (x.type === 6 && x.name === name) || (x.type === 7 && x.name === name))
  if (!p) return null
  if (p.type === 6) return p.value ? p.value.content : ''
  return p.loc ? p.loc.source : null
}

/** 元素**后代**里出现过的标签名（小写；不含元素自己）。用来问「键名包在哪个标签里」。 */
function tagsIn(el) {
  const out = new Set()
  walk(el, n => { if (n.type === ELEM && n.tag) out.add(n.tag) })
  return out
}

/** 等待期两档说明块的**外观判据**（两档共用一份，⛔ 别各写各的 —— 一份漏了另一份照样绿）。

 *  「有按钮」与「没按钮」是同一份说明的两个**互斥**变体，视觉处理必须一致：
 *  只框其中一处，看起来就像另一处漏了。
 *  ⚠️ `<b>` 的**个数**是判据的一部分：等于这一档讲到的键数 —— 多一个就说明有别的句子
 *  被当成键名加粗了，而那种"看着还好"的错误没有任何别的检查会碰它。 */
function legend(where, el, keys) {
  const cls = attrValue(el, 'class') || ''
  assert(/\btk-legend\b/.test(cls),
    `${where}必须挂 \`tk-legend\`（用户 2026-09-28 要的虚线框）：实得 ${JSON.stringify(cls)}`)
  const tags = tagsIn(el)
  assert(tags.has('b'),
    `${where}的键名要包在 \`<b>\` 里（加粗 + 主题色）：实得标签 ${[...tags].join('/')}`)
  assert(!tags.has('em'),
    `${where}里还留着 \`<em>\` —— 中文没有真斜体，浏览器只是把字强行倾斜，` +
    `用户认不出来（他 2026-09-28 的原话：「目前是斜体吗」）：实得标签 ${[...tags].join('/')}`)
  let n = 0
  walk(el, x => { if (x.type === ELEM && x.tag === 'b') n++ })
  assert(n === keys,
    `${where}的 \`<b>\` 个数应是 ${keys}（= 这一档讲到的键数），实得 ${n}`)
}

/** 元素的**可见文本**（只收 TEXT 节点 ⇒ 注释、属性、表达式**都不是**它）。
 *  🔴 这正是 ① 要的那个区分：「只写在 `title` 里」/「只写在注释里」都过不了这一关。 */
function visibleText(el) {
  let s = ''
  walk(el, n => { if (n.type === TEXT) s += n.content })
  return s
}

/** 按钮里那个图标 `<span v-html="Icons.x">` 的**原文**（`v-html="…"`，取不到则空串）。
 *  ⚠️ 只认**后代**里的第一个 —— 按钮自己身上没有 `v-html`。
 *  🆕 2026-09-28 起用它钉「图标与按键语义对得上」（用户两条报障都在这一条上）。 */
function iconOf(el) {
  let hit = ''
  walk(el, n => {
    if (hit || n.type !== ELEM) return
    const s = propSource(n, 'html')
    if (s) hit = s
  })
  return hit
}

// ══ ① TaskCard.vue：等待期那几句必须是**常显**的，且停采集这件事必须有出口 ═══════
//
// 🔴 2026-09-28 这一节**改过一次形状**，判据跟着改成**两档分支**（⛔ 不是把旧断言删掉）：
//    用户先报「我暂停，为啥后台还在跑」⇒ 那时唯一的出口是**文案指路**（去爬虫采集屏），
//    所以旧判据钉的是「那句话必须常显、且给出『爬虫采集 → 任务历史』」。
//    同一天稍后用户又问「调度页面…无法实现手动暂停的吗」⇒ 卡片上**直接给了按钮**。
//    ⇒ 于是「去哪儿停」现在有**两条路**，而两条路都必须在：
//      · 角色够（`level >= 40` = `editor`）⇒ 有「终止采集」按钮，文案只管讲清代价；
//      · 角色不够 ⇒ 后端那个端点会 **403**，所以**必须**留着指路文案。
//    少任何一档，都有一群用户被堵死（或看到一颗点下去必然 403 的按钮）。
{
  const rel = 'src/components/TaskCard.vue'
  const src = fs.readFileSync(path.join(ROOT, rel), 'utf8')
  const { descriptor, errors } = sfc.parse(src, { filename: rel })
  assert(errors.length === 0, `① ${rel} 解析无错` + (errors.length ? ' —— ' + errors[0].message : ''))

  const tpl = descriptor.template && descriptor.template.ast

  // 等待期会渲染的块 = `v-if` / `v-else-if` 的表达式里出现 `waiting`。
  // ⚠️ `v-else-if` 是**独立的名字**（`propSource(n,'if')` 认不到它）—— 只认 `if`
  //    会把 else 那一档整个漏掉，而它正是"没按钮时必须留着"的那一档。
  const waitingish = []
  walk(tpl, n => {
    if (n.type !== ELEM) return
    const s = propSource(n, 'if') || propSource(n, 'else-if')
    if (s && /\bwaiting\b/.test(s)) waitingish.push({ el: n, src: s })
  })

  const withBtn = waitingish.filter(b => /^v-if="waiting && can\.stopCrawl"$/.test(b.src))
  const withoutBtn = waitingish.filter(b => /^v-else-if="waiting"$/.test(b.src))
  assert(withBtn.length === 1, `① 找到「有按钮那一档」说明块（实得 ${withBtn.length}）`)
  assert(withoutBtn.length === 1, `① 找到「没按钮那一档」说明块（实得 ${withoutBtn.length}）`)

  // ⚠️ 判据是**互补**（一个 v-if、一个 v-else-if），⛔ 不是"两个块都存在" ——
  //    两块各写各的条件（比如 else 那档写成 `v-if="waiting && !can.stopCrawl"`）看着等价，
  //    实际上**两块会同时渲染**（Vue 的 else-if 链断了），于是角色够的用户看到两份说明。
  assert(withBtn.length === 1 && withoutBtn.length === 1,
    '① 两档必须是 v-if / v-else-if **互补**的一对：两块各写各的条件会同时渲染')

  if (withBtn.length === 1) {
    const t = visibleText(withBtn[0].el)
    assert(/跳过等待，继续/.test(t), `① 有按钮那一档必须讲清「跳过等待，继续」是什么（实得 ${JSON.stringify(t)}）`)
    assert(/采集照跑完|采集会在后台继续跑完/.test(t),
      `① 有按钮那一档的**可见文本**里写着「跳过等待，继续」的代价（采集照跑完）` +
      `（⛔ 只写在 title / 注释里过不了这关：报障时那句 title 里已经有了，他还是没看见。` +
      `实得 ${JSON.stringify(t)}）`)
    // 🆕 2026-09-28 用户：「结束对话为啥没有提示信息」——这一档**三颗键一颗都不许漏**
    //    （那一档当时只讲了前两颗，而第三颗恰恰是"把整个任务扔掉"的那一颗）。
    for (const k of ['跳过等待，继续', '终止采集', '结束对话']) {
      assert(t.includes(k),
        `① 有按钮那一档漏讲了「${k}」——` +
        `同一天报障的原话就是「结束对话为啥没有提示信息」（实得 ${JSON.stringify(t)}）`)
    }
    // 🆕 2026-09-28 二次报障（「目前是斜体吗」+「这三行能不能用个比较浅的虚线框框住」）：
    //    ① 键名从 `<em>` 换成 `<b>` —— 中文没有真斜体，浏览器只是把字**强行倾斜**，
    //       用户压根没认出来（他那一问就是这个事实）；
    //    ② 整块要用 `tk-legend` 框起来（虚线框 + 键名主题色在 `agent.css`，那边由
    //       `tests/test_agent_css_scale.py::test_虚线框在两个主题下都看得见` 管色对）。
    legend('① 有按钮那一档', withBtn[0].el, 3)
  }

  if (withoutBtn.length === 1) {
    const t = visibleText(withoutBtn[0].el)
    assert(/爬虫采集/.test(t) && /任务历史/.test(t),
      '① 没按钮那一档必须给出**去哪儿停**（「爬虫采集」→ 任务历史）—— ' +
      '后端那个端点对角色不够的人回 403，⛔ 删掉这一档等于把人堵死')
    // 这一档没有「终止采集」（角色不够），但另外两颗键**在这档也都在**。
    for (const k of ['跳过等待，继续', '结束对话']) {
      assert(t.includes(k), `① 没按钮那一档漏讲了「${k}」（实得 ${JSON.stringify(t)}）`)
    }
    // 两档是同一份说明的两个互斥变体 ⇒ 视觉处理必须相同（只框一处会看着像漏了）。
    legend('① 没按钮那一档', withoutBtn[0].el, 2)
  }

  // 提醒那句的**前提条件**不许省（没配过个人渠道的人收不到，写成无条件承诺
  // = 让他关掉页面白等一条永远不来的提醒）。
  const reminder = waitingish.filter(b => /用户中心/.test(visibleText(b.el)))
  assert(reminder.length === 1,
    `① 提醒那句必须常显、且带前提（「用户中心」）（实得 ${reminder.length} 块提到它）`)

  // 🔴 说明块与按钮**同源**：条件表达式都必须是 `waiting_event`。
  //    不同源的后果是「按钮在、警告不在」（或者反过来）—— 而报障那一刻正是前者。
  assert((src.match(/const waiting = computed\(\(\) => props\.task\.status === 'waiting_event'\)/g) || []).length === 1,
    '① `waiting` 的判据是 `status === \'waiting_event\'`（说明块按它显示）')
  assert(/skip: st === 'waiting_event',/.test(src),
    '① `can.skip`（「跳过等待，继续」按钮）的判据同源 = `waiting_event` —— 两者必须同时出现')

  // ══ 「终止采集」那颗键 ═════════════════════════════════════════════════════
  const stopCrawlBtn = []
  walk(tpl, n => { if (n.type === ELEM && propSource(n, 'if') === 'v-if="can.stopCrawl"') stopCrawlBtn.push(n) })
  assert(stopCrawlBtn.length === 1, `① 找到「终止采集」按钮（实得 ${stopCrawlBtn.length}）`)
  if (stopCrawlBtn.length === 1) {
    const t = visibleText(stopCrawlBtn[0])   // ⚠️ 这里 push 的就是元素本身（`waitingish` 那个数组才包了一层 `.el`）
    assert(/终止采集/.test(t), `① 按钮文案是「终止采集」（实得 ${JSON.stringify(t)}）`)
    // 🔴 标签里必须带 **run 号**：一屏可能同时有好几张卡在等不同的采集，
    //    不写号就分不清按下去停的是哪一条。
    //    ⚠️ 判据只能是**这个元素的子节点原文**：
    //      · `visibleText` 收不到它 —— 那是 TEXT/INTERPOLATION 之别（`{{ x }}` 是后者）；
    //      · 整个元素的 `loc.source` 也不行 —— `:title` 里本来就有 `#${task.await_ref}`，
    //        于是「标签里有没有号」这件事**永远为真**（这条断言会变成空断言）。
    const label = (stopCrawlBtn[0].children || []).map(c => (c.loc ? c.loc.source : '')).join('')
    assert(/task\.await_ref/.test(label),
      `① 按钮**标签**里带 run 号（实得 ${JSON.stringify(label)}）—— 同时等两条时否则分不清停的是哪条`)
  }

  // 🔴 `can.stopCrawl` 的角色判据必须是**数字 40**（= 后端 `_require_role("editor")`
  //    的 `levels` 表里那个值），⛔ 不按角色名判 —— 与 `App.vue::canConfigAgent`
  //    写 `level >= 100` 是同一条纪律（加一个中间档位时角色名会静默错判）。
  //    ⚠️ 两处不同源的后果是「看得见但点下去 403」。
  assert(/stopCrawl:[^,]*app\.level >= 40/s.test(src),
    '① `can.stopCrawl` 按 `app.level >= 40` 判（与后端 editor 门同源）')

  // 🔴 等待期那颗「终止」必须**改叫「结束对话」**：它从来只结束这条对话，而旁边
  //    现在多了一颗「终止采集」⇒ 两颗都叫"终止"必然被读成同一件事（用户上一轮
  //    就是这么读的：「我看这两个按键应该都不是暂停的意思对吧」）。
  assert(/\{\{ waiting \? '结束对话' : '终止' \}\}/.test(src),
    '① 等待期那颗 stop 键的文案分档（`waiting ? \'结束对话\' : \'终止\'`）—— ' +
    '与旁边的「终止采集」区分开')

  const skipBtn = []
  walk(tpl, n => { if (n.type === ELEM && propSource(n, 'if') === 'v-if="can.skip"') skipBtn.push(n) })
  assert(skipBtn.length === 1, `① 找到「跳过等待，继续」按钮（实得 ${skipBtn.length}）`)
  if (skipBtn.length === 1) {
    const title = attrValue(skipBtn[0], 'title') || ''
    // ⚠️ 判据**收窄过一次**：旧版要求 title 里「代价」排在「爬虫采集」之前（那时指路
    //    只活在 title 里）。现在指路由**按钮或 else 档**承担，所以 title 只须说清代价。
    assert(/采集本身会继续跑完/.test(title),
      `① 按钮的 title 说清代价（采集会继续跑完，不取消）：${JSON.stringify(title)}`)
    assert(!/暂停/.test(title),
      `① ⛔ title 里不许出现「暂停」——「跳过等待，继续」不是暂停采集，这正是报障时被读错的那个词：${JSON.stringify(title)}`)
  }

  // ══ 三颗键的图标 ═══════════════════════════════════════════════════════════
  // 🔴 2026-09-28 用户两条报障全在这一块：「跳过等待，继续」画的是**上传箭头**、
  //    「终止采集」与「结束对话」是**同一个方块**。⇒ 判据不是「有个图标」，
  //    而是**每一颗都指它自己那件事**：往前走 / 停掉采集 / 离开对话。
  //    同一个形状出现在两颗键上 = 只能靠读字分辨，而这正是报障时被读错的那一步。
  const stopBtn = []
  walk(tpl, n => { if (n.type === ELEM && propSource(n, 'if') === 'v-if="can.stop"') stopBtn.push(n) })
  assert(stopBtn.length === 1, `① 找到「终止 / 结束对话」按钮（实得 ${stopBtn.length}）`)

  const icons = {}
  if (skipBtn.length === 1) {
    icons.skip = iconOf(skipBtn[0])
    assert(/Icons\.play/.test(icons.skip),
      `① 「跳过等待，继续」的图标是 \`play\`（▶ = 往前走）（实得 ${JSON.stringify(icons.skip)}）`)
    assert(!/restore/.test(icons.skip),
      `① ⛔ 别拿 \`restore\` 当"继续"：那是**上传箭头**，而且在这张卡上已经是「恢复」的意思` +
      `（用户 2026-09-28 报障的原话：「这不是一个上传的图标吗」）（实得 ${JSON.stringify(icons.skip)}）`)
  }
  if (stopCrawlBtn.length === 1) {
    icons.crawl = iconOf(stopCrawlBtn[0])
    assert(/Icons\.stop/.test(icons.crawl),
      `① 「终止采集」的图标是 \`stop\`（方块 = 终止）（实得 ${JSON.stringify(icons.crawl)}）`)
  }
  if (stopBtn.length === 1) {
    icons.stop = iconOf(stopBtn[0])
    // 🔴 **与「终止采集」同形**（用户 2026-09-28 拍板：「结束对话要不还是和「终止采集」
    //    一样，都用同一个 svg 吧」）—— 这与上一天"两两不同"的判据**方向相反**，
    //    ⚠️ 是用户看过效果后的明确选择，⛔ 别把这条当回归又改回去。
    //    ⇒ 两颗键的**区分责任**因此转移到「文案分档」（上面那条断言）与
    //      「hover 档位」（下面那条断言）上，二者缺一，用户就又只能靠读字分辨了。
    assert(/^v-html="Icons\.stop"$/.test(icons.stop),
      `① 「结束对话 / 终止」的图标是 \`stop\`，**与「终止采集」同形**（用户拍板）` +
      `（实得 ${JSON.stringify(icons.stop)}）`)
    assert(!/logout/.test(icons.stop),
      `① ⛔ 别再给这一颗单独找图标（\`logout\` 已按用户要求撤下）：` +
      `两颗键同形是有意的，区分靠文案与 hover 色相（实得 ${JSON.stringify(icons.stop)}）`)
  }
  // ── hover 档位：三颗键**各自的填充色**靠这个 class 选中 ─────────────────────
  // 🔴 2026-09-28 用户：「三个按钮 hover 时能不能加点不一样的颜色填充呢」——
  //    三档色相是 **go 蓝 / danger 红 / leave 琥珀**，规则在 `agent.css`
  //    （⛔ 这里只钉"组件挂对了哪个档"，色对与对比度由
  //    `tests/test_agent_css_scale.py::test_三颗键的_hover_填充各自达_AA` 管）。
  // ⚠️ `:class` 在 AST 里是 `name === 'bind'` + `arg === 'class'`（⛔ 不是 `name:'class'`），
  //    所以这里必须给 **`argName`**；静态 `class="…"` 才走 `attrValue` 那一路。
  //    （`propSource` 只认绑定 ⇒ 两者不会互相冒充。）
  const cls = (el) => propSource(el, 'bind', 'class') || attrValue(el, 'class') || ''
  if (skipBtn.length === 1) {
    assert(/\bgo\b/.test(cls(skipBtn[0])),
      `① 「跳过等待，继续」挂 \`go\` 档（蓝）（实得 ${JSON.stringify(cls(skipBtn[0]))}）`)
  }
  if (stopCrawlBtn.length === 1) {
    assert(/\bdanger\b/.test(cls(stopCrawlBtn[0])),
      `① 「终止采集」挂 \`danger\` 档（红）（实得 ${JSON.stringify(cls(stopCrawlBtn[0]))}）`)
  }
  if (stopBtn.length === 1) {
    // ⚠️ 与文案**同一个分档**：等待期是「结束对话」⇒ `leave`（琥珀），
    //    其余状态是「终止」⇒ `danger`（红）。✂️ 只分一半 ⇒ 等待期那颗键 hover 起来
    //    和「终止采集」一个颜色，而它们现在**图标也一样** —— 那就真的分不出来了。
    assert(/^:class="waiting \? 'leave' : 'danger'"$/.test(cls(stopBtn[0])),
      `① 「结束对话 / 终止」的 hover 档位必须跟文案**一起分档**` +
      `（等待期 \`leave\`、其余 \`danger\`）（实得 ${JSON.stringify(cls(stopBtn[0]))}）`)
  }

  // ── 同一批的第四处：**暂停 ≠ 终止** ────────────────────────────────────────
  // 🔴 用户报障的是「终止采集 vs 结束对话」，我顺着同一条判据查出第二对撞脸的：
  //    「暂停」原本也画方块（`Icons.stop`），而方块在这张卡上已经被
  //    「终止 / 终止采集」（`request_signal`，**不可恢复**）占了。暂停只是踩刹车、
  //    之后还能「恢复」⇒ 两颗键一个形状，用户又是只能靠读字分辨。
  const pauseBtn = []
  walk(tpl, n => { if (n.type === ELEM && propSource(n, 'if') === 'v-if="can.pause"') pauseBtn.push(n) })
  assert(pauseBtn.length === 1, `① 找到「暂停」按钮（实得 ${pauseBtn.length}）`)
  if (pauseBtn.length === 1) {
    const ic = iconOf(pauseBtn[0])
    assert(/Icons\.pause/.test(ic),
      `① 「暂停」的图标是 \`pause\`（⏸ 圆圈+两竖）（实得 ${JSON.stringify(ic)}）`)
    assert(!/Icons\.stop/.test(ic),
      `① ⛔ 「暂停」不许用 \`stop\`（■ 方块）—— 那个形状是「终止 / 终止采集」` +
      `（不可恢复），两者语义不同（实得 ${JSON.stringify(ic)}）`)
  }
  // 状态徽章跟着走：`已暂停` 那颗小图标与按钮同源，别一边改了另一边没改。
  //    ⚠️ `STATES` 在 **script** 里（`src`），不是在模板里。
  assert(/paused:\s*\{[^}]*icon:\s*Icons\.pause/.test(src),
    '① 「已暂停」状态徽章的图标也要跟着换成 `pause`（与按钮同源，别只改一处）')

  // 🔴 **跨文件同口径**：`ChatView.vue` 的对话流里另有一颗「暂停」（内联流控制），
  //    两处各写一份 ⇒ 这里钉住"两边一致"。⚠️ 这是**原文**比对（不是 AST）：判据里
  //    图标与文案**同处一个字符串**，所以「图标 X 配文案 Y」这层关系是真的被钉住了；
  //    ⛔ 但它证明不了"这颗键在界面上一定渲染"——那由 ② 的上游（`m.streaming`）管。
  const chatRaw = fs.readFileSync(path.join(ROOT, 'src/views/ChatView.vue'), 'utf8')
  assert((chatRaw.match(/v-html="Icons\.pause"><\/span> 暂停/g) || []).length === 1,
    '① ChatView 的「暂停」也必须用 `pause`（与 TaskCard 同口径）')
  assert(!/v-html="Icons\.stop"><\/span> 暂停/.test(chatRaw),
    '① ⛔ ChatView 的「暂停」不许退回 `stop`（方块 = 终止）')
}

// ══ ② ChatView.vue：`completed` 不许单独作数 ══════════════════════════════════
{
  const rel = 'src/views/ChatView.vue'
  const raw = fs.readFileSync(path.join(ROOT, rel), 'utf8')
  const { descriptor, errors } = sfc.parse(raw, { filename: rel })
  assert(errors.length === 0, `② ${rel} 解析无错` + (errors.length ? ' —— ' + errors[0].message : ''))

  const script = sfc.compileScript(descriptor, { id: 'x' }).content
  const ast = parser.parse(script, { sourceType: 'module', plugins: ['jsx'] })

  // 🔴 剥注释：⛔ 不能用正则剥 `//`（`https://` 会被吃掉），用 babel 给每个注释的**区间**。
  const ranges = (ast.comments || []).map(c => [c.start, c.end]).sort((a, b) => a[0] - b[0])
  let code = '', pos = 0
  for (const [s, e] of ranges) { if (s < pos) continue; code += script.slice(pos, s); pos = e }
  code += script.slice(pos)

  const count = (s) => code.split(s).length - 1

  // 两处：`note()`（终局小结）与 `onTaskEnd` 里那次 `m.unfinished = …`。
  assert(count("row.status === 'completed' && !row.unfinished") === 2, (
    `② 「`+'`completed`'+` 还要再看 `+'`unfinished`'+`」这条判据必须**两处都在**（实得 ` +
    `${count("row.status === 'completed' && !row.unfinished")} 处）—— ` +
    '少一处就有一处会把「模型说它不知道」说成「已完成」，而这一句正是用户报障的原句'))

  assert(count("done ? '已完成' : '已结束'") === 1,
    '② 小结那一行必须按 `done`（= completed 且没有 unfinished）分档')
  assert(count("row.status === 'completed' ? '已完成'") === 0, (
    '② ⛔「只看 `status` 就断言已完成」的**原形不在**（它正是用户报障的那句，' +
    '⛔ 也不许用同义词替换 —— 被用户引用的就是「已完成」三个字）'))

  // 🔴 脚本里 `row.status === 'completed'` **一共只该有三处**，且其中两处必须带守卫：
  //   · `note()` 里的 `done`            —— 带守卫（小结那一行按它分档）
  //   · `onTaskEnd` 里的 `m.unfinished` —— 带守卫（别的线程跑完时屏幕上那行说明）
  //   · 重画那一支（`if (row.status === 'completed' && sameThread …)`）—— **刻意不带**：
  //     它只负责"去服务端重画"，而重画回来的轮次自带 `unfinished` 页脚
  //     （模板 `:160` 那块），诚实性由那一处负责；在这里加守卫反而会把
  //     「跑完但残缺」的答案**整段丢掉不显示**。
  // ⇒ 这条 count 的意义是：**加新分支时必须回到这里想一次**
  //   「我这次拿 `completed` 判的东西，需不需要先看 `unfinished`」。
  //   多一处就红，是刻意的（本仓对"见过面才好改"的既有做法）。
  assert(count("row.status === 'completed'") === 3, (
    `② 脚本里按 \`completed\` 分支的地方是 3 处（重画那一处刻意不带守卫，见注释），` +
    `实得 ${count("row.status === 'completed'")} —— 新加的那一处需不需要先看 \`unfinished\`？`))

  // ══ ③ 唤醒链**唯一**的送达通道：任务翻终态 ⇒ 重画 ═══════════════════════════
  //
  // 🔴 2026-10-05 用户报障：采集跑完，屏幕上只多了一句「你问「…」的那条任务已完成」，
  //    模型的答案要**刷新页面**才出来。
  //    真身＝`if (!m) { note(); return }` 抢在重画判据**之前**返回，而
  //    **刷新过 / 切走再回来**的那条待决任务必然 `!m`：`restore()` 只回放轮次、
  //    回放出来的消息上没有 `taskId`（所以它只活在 `pinnedAll` 里）。
  //    🔴 而唤醒这条路**没有第二条把答案送上屏的路** —— `awaiter.sweep_awaited` 传的是
  //    `emit=lambda _e: None`（那边注释写着"前端靠任务翻终态 ⇒ 重新拉一次"）
  //    ⇒ 这一支一旦只推一句说明，答案就**永远不上屏**。两条一起钉：
  //      ① 判据（`showable`）必须算在 `!m` **之前**；
  //      ② `!m` 那一支**也要**去重画，且重读失败时退回一句说明（⛔ 不能跟着静默）。
  const iShowable = code.indexOf('const showable =')
  const iNoM = code.indexOf('if (!m) {')
  assert(iShowable !== -1 && iNoM !== -1 && iShowable < iNoM, (
    '③ 重画判据 `showable` 必须**算在 `!m` 那一支之前**（实得 showable@' + iShowable +
    ' / `!m`@' + iNoM + '）—— 报障时的原形正是 `if (!m) { note(); return }` 抢在它前面，'
    + '而「刷新/切屏回来」的待决任务必然 `!m` ⇒ 答案永远不上屏'))
  assert(count('if (!applied) note()') === 1, (
    '③ `!m` 那一支必须**也**去重画（`reloadFromServer()`），且**重读失败时退回一句说明**'
    + '（`if (!applied) note()`）—— 少了它，重读一旦失败，用户既没有答案也没有说明'))
  assert(count('if (showable) {\n    reloadFromServer()\n    return\n  }') === 1, (
    '③ 消息流里那一条照旧重画（⛔ 别为了修 `!m` 把这一支删了或改成 `note()`）'))
}

// ── 收尾 ────────────────────────────────────────────────────────────────────
console.log(ok.map(m => '  ✓ ' + m).join('\n'))
if (fail.length) {
  console.log('\n' + fail.map(m => '  ✗ ' + m).join('\n'))
  console.log(`\n${fail.length} 条不通过`)
}
console.log(fail.length ? '' : `\n全部 ${ok.length} 条通过`)

/* 🔴 收尾用 `process.exitCode` 而**不是** `process.exit()` —— 2026-10-05 实测：
   `mutate.js` 是用 `spawnSync` 抓 stdout 的（**管道**），而管道下 Node 的 stdout
   是**异步**的 ⇒ `process.exit()` 会把还没刷出去的尾部**丢掉**（同一份检查连跑三次，
   抓到的字节数都不一样：3957 / 3719 / 3719）。
   症状极具误导性：**每一条变异都被判成「检查自己崩了」**（退出码非 0 却一条不符行也
   没有），而人手工在终端里跑同一条变异**永远是红的** —— 终端是 TTY，写是同步的。
   ⇒ 那会让这整个文件的变异集**集体变成装置假绿**（`false-green-test-traps` 第 24 条
   「检查自己崩掉 ⇒ 装置判它没红」正是这个形状）。
   同款修法与理由见 `agentstats_struct_check.js` 收尾那段。 */
process.exitCode = fail.length ? 1 : 0

// ── 变异数据：`checks/mutate.js` 读它（AST 抠字面量，⛔ 不 require 本文件）───────
// 🔴 `red` 是**这条变异该让检查报出哪一句**（子串）。装置会核对"红的正是这一条"，
//    所以每条都必须写清 —— 写空的话「红了但红的不是这条」不会被发现。
const MUTATIONS = [
  // ⚠️ 2026-09-28 这一节的四条 M1~M4 是在「两档分支」那次改动**之后**重写的。
  //    旧稿的 M1/M2 锚的是单块文案（`<div v-if="waiting" class="tk-dim">` 已出现两次、
  //    那句长指路文案已删）⇒ 原文校验会直接拒（`出现了 2 次` / `一次都没出现`）。
  //    这正是本器该有的行为：**判据改形状，变异清单必须跟着重写**，⛔ 不是留着不管。
  ['M1 两档各写各的条件（互补的 else-if 链断掉，两块同时渲染）', 'src/components/TaskCard.vue',
   // ⚠️ 锚里的 class 跟着 2026-09-28 的 `tk-legend` 一起改过（说明块加虚线框那次）——
   //    本器只认**逐字**原文，锚过期就报「原文校验不过」= 记成"没红"。
   [['<div v-else-if="waiting" class="tk-dim tk-legend">',
     '<div v-if="waiting" class="tk-dim tk-legend">']],
   '两档必须是 v-if / v-else-if **互补**的一对'],

  // 🔴 M2 的 red 是**可见文本**那一条，⛔ 不是「找到有按钮那一档」——
  //    少写「采集照跑完」不会让那个块消失（它会以剩下那半句继续存在）。
  //    这也正是报障时的原状：代价写在 `title` 里、可见的那句不提它。
  ['M2 「跳过等待，继续」的代价从可见文本里去掉（回到报障前的原状）', 'src/components/TaskCard.vue',
   [['只让这条对话不再等，<strong>采集照跑完</strong>；', '只让这条对话不再等；']],
   '有按钮那一档的**可见文本**里写着'],

  ['M3 说明块的判据与按钮的判据分家（按钮在、警告不在）', 'src/components/TaskCard.vue',
   [["skip: st === 'waiting_event',", "skip: st === 'paused',"]],
   '的判据同源'],

  ['M4 「终止采集」的角色门降到 viewer（看得见、点下去 403）', 'src/components/TaskCard.vue',
   [['app.level >= 40,', 'app.level >= 20,']],
   '按 `app.level >= 40` 判'],

  // M5 只有**标签**里那个号没了，`:title` 里仍有 ⇒ 这一条同时是「上一条断言没有
  //    被 `:title` 蒙混过去」的证明（⛔ 若用元素 `loc.source` 判，这条会绿）。
  ['M5 「终止采集」按钮标签里去掉 run 号（分不清停的是哪条）', 'src/components/TaskCard.vue',
   [['<span v-html="Icons.stop"></span> 终止采集 #{{ task.await_ref }}',
     '<span v-html="Icons.stop"></span> 终止采集']],
   '按钮**标签**里带 run 号'],

  // ⚠️ M6 的锚**跟着改过一次**（2026-09-28 图标分档）：旧锚是整行 `<span v-html="Icons.stop">…`，
  //    那一行现在带三元表达式 ⇒ 旧锚一次都匹配不上，装置会**拒收**（而不是记成绿）。
  //    ⛔ 只锚**文案那半句**：图标那半句由 M12/M13 单独钉，两条各管一件事。
  ['M6 等待期那颗 stop 键退回「终止」（与旁边的「终止采集」混为一谈）', 'src/components/TaskCard.vue',
   [["{{ waiting ? '结束对话' : '终止' }}", '终止']],
   '等待期那颗 stop 键的文案分档'],

  ['M7 提醒那句写成无条件承诺（前提条件删掉）', 'src/components/TaskCard.vue',
   [['完成时会发一条提醒 —— 前提是你在「用户中心」配过个人告警渠道。', '完成时会发一条提醒。']],
   '提醒那句必须常显、且带前提'],

  ['M8 「跳过等待，继续」的 title 里出现「暂停」（报障时被读错的那个词）', 'src/components/TaskCard.vue',
   [['（采集本身会继续跑完，不取消）', '（相当于暂停采集：采集本身会继续跑完，不取消）']],
   'title 里不许出现「暂停」'],

  // ── 🆕 图标与"一颗键一行"（2026-09-28 用户三条报障的后两条）──────────────────
  ['M11 「跳过等待，继续」退回上传箭头（用户报障的原样）', 'src/components/TaskCard.vue',
   [['<span v-html="Icons.play"></span> 跳过等待，继续',
     '<span v-html="Icons.restore"></span> 跳过等待，继续']],
   '的图标是 `play`'],

  // ⚠️ M12/M13 曾经钉的是"图标与文案一起分档"（`waiting ? Icons.logout : Icons.stop`）。
  //    **2026-09-28 用户拍板撤掉分档**（「结束对话要不还是和「终止采集」一样」）⇒
  //    锚已经不在，两条按新判据重写。⛔ 别再按老锚恢复它们。
  ['M12 「结束对话」又被单独找了个图标（用户拍板要它与「终止采集」同形）', 'src/components/TaskCard.vue',
   [['<span v-html="Icons.stop"></span> {{ waiting ? \'结束对话\' : \'终止\' }}',
     '<span v-html="waiting ? Icons.logout : Icons.stop"></span> {{ waiting ? \'结束对话\' : \'终止\' }}']],
   '与「终止采集」同形'],

  ['M13 等待期那颗键的 hover 档位退回 danger（与「终止采集」同色，图标又同形 ⇒ 分不出来）',
   'src/components/TaskCard.vue',
   [["waiting ? 'leave' : 'danger'", "'danger'"]],
   'hover 档位必须跟文案**一起分档**'],

  ['M14 有按钮那一档不再提「结束对话」（报障时它就是这么被漏掉的）', 'src/components/TaskCard.vue',
   [['      <b>终止采集</b> —— 真停掉那条采集（已抓到的部分保留，停完不能再续）；<br>\n' +
     '      <b>结束对话</b> —— 结束这条对话、不留断点（采集继续跑完）。',
     '      <b>终止采集</b> —— 真停掉那条采集（已抓到的部分保留，停完不能再续）。']],
   '漏讲了「结束对话」'],

  // ── 🆕 说明块的外观（2026-09-28 二次报障：斜体 + 虚线框）──────────────────────
  ['M19 键名退回 `<em>`（斜体：中文没有真斜体，用户认不出来）', 'src/components/TaskCard.vue',
   [['      <b>跳过等待，继续</b> —— 只让这条对话不再等，',
     '      <em>跳过等待，继续</em> —— 只让这条对话不再等，']],
   '里还留着 `<em>`'],

  ['M20 有按钮那一档丢了虚线框（`tk-legend` 掉了）', 'src/components/TaskCard.vue',
   [['<div v-if="waiting && can.stopCrawl" class="tk-dim tk-legend">',
     '<div v-if="waiting && can.stopCrawl" class="tk-dim">']],
   '必须挂 `tk-legend`'],

  // ── 🆕 第四处撞脸：暂停 ≠ 终止（2026-09-28，同一条判据顺出来的）──────────────
  ['M15 「暂停」退回方块（与「终止 / 终止采集」撞脸）', 'src/components/TaskCard.vue',
   [['v-html="Icons.pause"></span> 暂停', 'v-html="Icons.stop"></span> 暂停']],
   '「暂停」的图标是 `pause`'],

  ['M16 只改按钮、不改「已暂停」徽章（两处图标分家）', 'src/components/TaskCard.vue',
   [['paused:        { label: \'已暂停\',     key: \'paused\',  spin: false, icon: Icons.pause },',
     'paused:        { label: \'已暂停\',     key: \'paused\',  spin: false, icon: Icons.stop },']],
   '徽章的图标也要跟着换成 `pause`'],

  ['M17 ChatView 那颗「暂停」没跟着改（两个文件分家）', 'src/views/ChatView.vue',
   [['v-html="Icons.pause"></span> 暂停', 'v-html="Icons.stop"></span> 暂停']],
   'ChatView 的「暂停」也必须用 `pause`'],

  ['M18 「跳过等待，继续」丢了 `go` 档（三颗键里它 hover 又没颜色了）', 'src/components/TaskCard.vue',
   [['class="tk-btn go"', 'class="tk-btn"']],
   '挂 `go` 档'],

  ['M9 终局小结只看 status（用户报障的原样复现）', 'src/views/ChatView.vue',
   [["const done = row.status === 'completed' && !row.unfinished",
     "const done = row.status === 'completed'"]],
   '这条判据必须**两处都在**'],

  ['M10 小结那行退回「completed 就说已完成」的原形', 'src/views/ChatView.vue',
   [["who + (done ? '已完成' : '已结束')", "who + (row.status === 'completed' ? '已完成' : '已结束')"]],
   '原形'],

  // ── 🆕 ③ 唤醒链唯一的送达通道（2026-10-05 报障）─────────────────────────────
  // ⚠️ M21 / M22 都改**同一小段**，但红的是**两条不同**的断言：
  //    M21 让「`!m` 那一支也去重画」消失（`.then` 那句没了），
  //    M22 只把判据挪到 `!m` **后面**（重画那一支原样留着）⇒ 红的是**顺序**那条。
  //    ⛔ 别拿一条顶两条：只看 M21 的话，「判据写在 `!m` 之后」这个**真身**不受任何检查。
  ['M21 `!m` 那一支退回原形（只推一句说明就返回 ⇒ 答案永远不上屏）', 'src/views/ChatView.vue',
   [['    if (showable) { reloadFromServer().then(applied => { if (!applied) note() }); return }\n',
     '']],
   '必须**也**去重画'],

  ['M22 把重画判据挪到 `!m` 之后（`!m` 那一支又看不到它了）', 'src/views/ChatView.vue',
   [["  const showable = row.status === 'completed' && sameThread && !sending.value\n\n  if (!m) {",
     "  if (!m) {\n    note(); return\n  }\n  const showable = row.status === 'completed' && sameThread && !sending.value\n  if (false) {"]],
   '必须**算在 `!m` 那一支之前**'],
]
