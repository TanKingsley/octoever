#!/usr/bin/env node
/* 通用变异跑法（**js 侧**）—— 与 `scripts/mutate.py` 同一个形状、同一套判据。
 *
 * ## 为什么有这个文件
 *
 * 本仓铁律：**没红的用例是空用例**。`steps/checks/` 这四份结构检查是 `frontend-agent`
 * 仅有的真检查，可它们的变异串原先住在 `/tmp` 的四个 shell 脚本里
 * （`step2b_mutate.sh` / `step5_mutate.sh` / `js_mutate_trace.sh` / `taskcard_mutate.js`）——
 * `/tmp` 换会话就没了，而且那四个脚本用 `perl -0pi` 裸替换：**锚点漂了就静默 no-op**，
 * 读起来像「这条变异无效」。本文件是它们的**唯一实现**，权威设计稿
 * `docs/archive/verification-harness-design.md`。
 *
 * ## 用法
 *
 *     cd frontend-agent
 *     node checks/mutate.js checks/step2b_struct_check.js
 *     node checks/mutate.js --list checks/step5_struct_check.js
 *     node checks/mutate.js --preflight checks/step5_struct_check.js
 *     node checks/mutate.js --only T94,T99 checks/toolsview_list_detail_check.js   # 只跑这几条
 *
 * 🆕 2026-09-30 · `--only`（与 `scripts/mutate.py` 的逐条同义）：一条变异 = 一次完整检查
 * 进程，toolsview 那份已经 99 条 ⇒ 「改完一处判据只想验它守着的那两三条」不该再跑全量。
 * token 可以是编号（`T94`，取名字的第一个词）、子串、或 1 起的序号；非数字时**编号精确
 * 优先**、一条都没精确命中才退回子串（`T9` 是 `T93`…`T99` 的子串，⛔ 别一口捎上十来条）。
 * ⚠️ 筛过的绿**不是**全量绿 ⇒ 抬头与结尾都会打「筛掉 N 条（这趟没验它们）」。
 * ⛔ 一个 token 都没匹配上会当场 `die` —— 静默成空集会让本器跑 0 条、打「0 条失败」。
 *
 * 变异清单住在**检查文件自己**的模块级 `const MUTATIONS` 里（数据挨着判据 ⇒ 不会漂）：
 *
 *     const MUTATIONS = [
 *       // (名字, 目标文件, [(原文, 改成), …], red?)
 *       ['M1 新组 v-for 改遍历 builtinCatalog', 'src/components/AgentConfigPanel.vue',
 *        [['v-for="r in app.extCatalog"', 'v-for="r in app.builtinCatalog"']],
 *        'extCatalog'],
 *     ]
 *
 * 🔴 `red` 声明「这条变异**该**让检查报出哪一句」——一个**子串**（或一串）。给了它，
 * 本器就真用它判，于是有四种结局（与 py 侧逐条对齐）：
 *
 *     ✅ 非 0 退出 且 red 出现在不符行里   —— 这条断言确实守着这个行为
 *     ❌ 退出码 0（没红）                  —— 这条变异是空操作，或断言是空的
 *     🔴 红了，但**红的不是这条**          —— 别处也守它；补声明或查清是谁
 *     🔴 退出码非 0 但一条不符都没有       —— **检查自己崩了**，⛔ 不能记成「红了」
 *
 * ⛔ **不 `require` 检查文件**：它们是顶层脚本，`require` 会把断言跑一遍并 `process.exit`
 * —— 于是「抠清单」这件事本身就成了「跑检查」。本器按 AST 取 `MUTATIONS` 的**字面量切片**。
 * ⛔ **不用 `/tmp` 副本**：读真文件 → 改一处 → 跑 → **立刻**还原（`finally`）→
 * 收尾逐字节复校 + 复跑全绿。`/tmp` 副本正是「陈旧备份盖回改动」那类事故的温床。
 * ⛔ **不进 CI**：每条变异是一次完整检查进程。这是**人工**装置，不是闸门。
 */

const fs = require('fs')
const path = require('path')
const { spawnSync } = require('child_process')

const ROOT = path.join(__dirname, '..')          // frontend-agent/
const parser = require(path.join(ROOT, 'node_modules/@babel/parser'))

/* 🔴 判「检查是不是报了红」用的是**输出里的标记行**，⛔ 不是退出码：
 * 崩溃与「变异被抓住」在退出码上长得一样（2026-09-28 真踩过：python 抛了
 * StopIteration ⇒ 副本压根没写出来 ⇒ 检查「读不到文件」照样非 0 退出 ⇒ 被记成红了）。 */
/* ⚠️ 三份检查用的标记**不统一**（历史）：`step2b`/`step5` 是 `❌`、`trace`/`task_trace`
 * 是 `🔴`、`taskcard_replayable` 是 `✗`。本器三个都认 —— ⛔ 别只认前两个，
 * 那样第三份的红会被读成「检查自己崩了」。 */
const FAIL_RE = /(🔴|❌|✗)/
const FAIL_MARK = /^\s*(🔴|❌|✗)/m

function die(msg) { console.log('❌ ' + msg); process.exit(1) }

/** 按 AST 抠出模块级 `const MUTATIONS = [...]` 的**字面量切片**并求值。 */
function loadMutations(checkFile) {
  const src = fs.readFileSync(checkFile, 'utf8')
  const ast = parser.parse(src, { sourceType: 'unambiguous', errorRecovery: false })
  let init = null
  for (const node of ast.program.body) {
    if (node.type === 'VariableDeclaration') {
      for (const d of node.declarations) {
        if (d.id && d.id.name === 'MUTATIONS' && d.init) init = d.init
      }
    }
  }
  if (!init) die(`${checkFile} 里没有模块级 \`MUTATIONS\` —— 本器只跑「检查自带变异清单」的文件`)
  // 只求值那段**字面量**（字符串/数组/元组），⛔ 不执行文件里任何别的代码。
  const literal = src.slice(init.start, init.end)
  let value
  try {
    value = new Function('return (' + literal + ')')()
  } catch (e) {
    die(`${checkFile} 的 \`MUTATIONS\` 不是字面量（⛔ 不能用变量拼接/f-string 味的模板串）：${e.message}`)
  }
  if (!Array.isArray(value) || !value.length) die(`${checkFile} 的 \`MUTATIONS\` 不是非空数组`)

  const out = []
  value.forEach((item, i) => {
    const where = `${checkFile} 的 MUTATIONS[${i}]`
    if (!Array.isArray(item) || item.length < 3 || item.length > 4) die(`${where} 形状不对：${JSON.stringify(item)}`)
    const [name, target, edits, red] = item
    if (typeof name !== 'string' || typeof target !== 'string') die(`${where} 的名字/目标不是字符串`)
    if (!Array.isArray(edits) || !edits.length) die(`${where} 没有编辑`)
    for (const p of edits) {
      if (!Array.isArray(p) || p.length !== 2 || typeof p[0] !== 'string' || typeof p[1] !== 'string') {
        die(`${where} 的编辑不是 [原文, 改成] 两元组：${JSON.stringify(p)}`)
      }
      if (!p[0]) die(`${where} 有一处编辑的原文是空串`)
      if (p[0] === p[1]) die(`${where} 有一处编辑的「原文」与「改成」逐字相同 —— 那是空操作，跑了必然绿`)
    }
    const reds = red == null ? [] : (typeof red === 'string' ? [red] : red)
    if (!reds.every(r => typeof r === 'string')) die(`${where} 的 red 不是字符串或字符串数组`)
    out.push({ name, target, edits, reds })
  })
  return out
}

/** 跑一次检查。返回 `{ rc, out, fails }`；`fails` = 输出里的不符行。 */
function runCheck(checkFile) {
  const r = spawnSync(process.execPath, [checkFile], { cwd: ROOT, encoding: 'utf8' })
  const out = (r.stdout || '') + (r.stderr || '')
  const fails = out.split('\n').filter(l => FAIL_RE.test(l) && FAIL_MARK.test(l))
  return { rc: r.status, out, fails }
}

/* 🆕 2026-09-30 · `--only <编号/子串/序号,…>` —— 与 `scripts/mutate.py` 的 `--only`
   **逐条同义**（那边是同一条纪律的实现，这边一直缺）。缘起很直白：toolsview 那份
   现在 99 条，而「改完一处判据只想验它守着的那两三条」用不着重新验另外九十几条。

   🔴 **筛过的绿不是全量绿** ⇒ 抬头与结尾都必须打「筛掉 N 条」。
   🔴 **一个 token 都没匹配上就 `die`**：静默成空集会让本器跑 0 条、打「0 条失败」，
   与「全都如期红了」在输出上几乎一样 —— 那正是本仓最怕的那种绿。
   🔴 非数字 token **编号精确优先、一条都没精确命中才退回子串**（同 py 侧那条理由：
   `T9` 是 `T93`…`T99` 的子串，只按子串选的话 `--only T9` 会一口捎上十来条）。 */
function selectOnly(mutations, spec) {
  const toks = spec.split(',').map(t => t.trim()).filter(Boolean)
  if (!toks.length) die('--only 给的是空串（要么别给，要么给编号/子串）')
  const picked = []
  for (const tok of toks) {
    const low = tok.toLowerCase()
    let hit
    if (/^\d+$/.test(tok)) {
      const i = Number(tok) - 1
      if (!(i >= 0 && i < mutations.length)) die(`--only ${tok} 越界（共 ${mutations.length} 条）`)
      hit = [mutations[i]]
    } else {
      const exact = mutations.filter(m => (m.name.split(/\s+/)[0] || '').toLowerCase() === low)
      hit = exact.length ? exact : mutations.filter(m => m.name.toLowerCase().includes(low))
    }
    if (!hit.length) die(`--only ${tok} 没匹配到任何一条变异（名字/编号看 \`--list\`）`)
    for (const m of hit) if (!picked.includes(m)) picked.push(m)
  }
  return picked
}

/* 🔴 **锚点唯一性**检出的**唯一实现**（本器存在的主要理由，见 `false-green-test-traps`
   第 21 条：改到**别处的同一段文本**，红了却被读成本条有效）。逐处编辑分别判。
   🆕 2026-09-30 抽成函数，好让 `--preflight` 只跑这一步（下面的用法说明）。
   ⛔ 「新旧两串相同 ⇒ 空操作」那条不在这里：`loadMutations` 装载时已经 die 掉了。 */
function anchorError(m, original) {
  return m.edits.map(([old]) => {
    const n = original.split(old).length - 1
    if (n === 0) return '一次都没出现（写了就是空操作）'
    if (n > 1) return `出现了 ${n} 次（改的是哪一处？）`
    return ''
  }).find(Boolean) || ''
}

function main() {
  const argv = process.argv.slice(2)
  const listOnly = argv.includes('--list')
  const preflight = argv.includes('--preflight')
  // `--only` 两种写法都收：`--only T94`（下个 token 就是值）与 `--only=T94,T95`。
  let onlySpec = ''
  const rest = []
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i]
    if (a === '--only') { onlySpec = argv[++i] || ''; continue }
    if (a.startsWith('--only=')) { onlySpec = a.slice('--only='.length); continue }
    if (a === '--list' || a === '--preflight') continue
    rest.push(a)
  }
  const checkArg = rest[0]
  if (!checkArg) die('用法：node checks/mutate.js [--list|--preflight] [--only <编号/子串/序号,…>] <检查脚本，如 checks/step2b_struct_check.js>')
  const checkFile = path.resolve(ROOT, checkArg)
  if (!fs.existsSync(checkFile)) die(`检查脚本不存在：${checkFile}`)

  const all = loadMutations(checkFile)
  const mutations = onlySpec ? selectOnly(all, onlySpec) : all
  /* ⚠️ 一趟筛过的运行**看着像全绿**，而它没验被筛掉的那些 ⇒ 抬头与结尾都打出来。 */
  const skipNote = all.length > mutations.length
    ? ` · ⚠️ --only 筛掉 ${all.length - mutations.length} 条（这趟**没验**它们）` : ''
  if (listOnly) {
    let edits = 0, withRed = 0
    for (const m of mutations) { edits += m.edits.length; if (m.reds.length) withRed++ }
    console.log(`══ ${path.relative(ROOT, checkFile)} 的 ${mutations.length} 条变异（${edits} 处编辑 · ${withRed} 条带 red）${skipNote}══`)
    for (const m of mutations) {
      console.log(`  · ${m.name}   →  ${m.target}`)
      if (m.reds.length) console.log(`      应报：${m.reds.join('、')}`)
    }
    return 0
  }

  // ① 先把被改文件的原文读进**内存**（⛔ 不是磁盘副本）。
  const originals = new Map()
  for (const m of mutations) {
    const p = path.resolve(ROOT, m.target)
    if (!fs.existsSync(p)) die(`变异目标文件不存在：${m.target}`)
    if (!originals.has(p)) originals.set(p, fs.readFileSync(p, 'utf8'))
  }

  /* 🆕 2026-09-30 · `--preflight`：**只**做锚点唯一性检查（几秒，不跑任何检查进程、
     不碰任何文件）。用途 = 改完源码/判据之后、真跑全量之前先来一发 —— 漂了的锚点
     在全量跑里只表现为"某条没红"，读起来像"这条变异无效"，而一次全量是几分钟。 */
  if (preflight) {
    let bad = 0
    for (const m of mutations) {
      const err = anchorError(m, originals.get(path.resolve(ROOT, m.target)))
      if (err) { console.log(`  ❌ ${m.name} —— 原文校验不过：${err}（锚在 ${m.target}）`); bad++ }
    }
    console.log(`══ 预检：${path.relative(ROOT, checkFile)} · ${mutations.length} 条变异的锚点${skipNote}══`)
    console.log(bad
      ? `\n🔴 ${bad}/${mutations.length} 处锚点有问题（改掉它们再跑全量）`
      : `\n✅ ${mutations.length} 条变异的每一处锚点都**恰好命中 1 次**`)
    return bad ? 1 : 0
  }

  console.log(`══ 变异跑法：${path.relative(ROOT, checkFile)} · ${mutations.length} 条${skipNote}══`)
  const bad = []
  for (const m of mutations) {
    const p = path.resolve(ROOT, m.target)
    const original = originals.get(p)
    const rejected = anchorError(m, original)
    if (rejected) {
      console.log(`  ❌ ${m.name} —— 原文校验不过：${rejected}（锚在 ${m.target}）`)
      bad.push(m.name)
      continue
    }

    // 🔴 **累加**应用：同一文件的多处编辑要一处接一处地改（第二处得看见第一处的结果）。
    let text = original
    for (const [old, newS] of m.edits) text = text.replace(old, newS)
    if (text === original) {                    // 第二道防空操作闸
      console.log(`  ❌ ${m.name} —— 替换后与原文逐字节相同 —— 空操作`)
      bad.push(m.name)
      continue
    }
    fs.writeFileSync(p, text)
    let verdict, detail
    try {
      const { rc, out, fails } = runCheck(checkFile)
      if (rc === 0) {
        verdict = 'empty'
        detail = '**没红**（退出码 0）—— 这条变异是空操作，或它守的断言是空的'
      } else if (!fails.length) {
        verdict = 'broken'
        detail = `退出码 ${rc} 但**一条 🔴/❌ 都没有**（像检查自己崩了）：${(out.trim().split('\n').pop() || '').slice(0, 140)}`
      } else if (m.reds.length && !m.reds.every(r => fails.some(l => l.includes(r)))) {
        const missed = m.reds.filter(r => !fails.some(l => l.includes(r)))
        verdict = 'wrong'
        detail = `红了，但**红的不是这条**：${missed.join('、')} 没出现在不符行里。实红：${fails[0].trim().slice(0, 140)}`
      } else {
        verdict = 'ok'
        detail = m.reds.length ? `如期红了：${m.reds.join('、')}` : `红了：${fails[0].trim().slice(0, 140)}`
      }
    } finally {
      fs.writeFileSync(p, original)             // 每条**立刻**还原，⛔ 不等收尾
    }
    const isBad = verdict !== 'ok'
    if (isBad) bad.push(m.name)
    console.log(`  ${{ ok: '✅', empty: '❌', wrong: '🔴', broken: '🔴' }[verdict]} ${m.name} —— ${detail}`)
  }

  // ② 逐字节校验还原。
  for (const [p, original] of originals) {
    if (fs.readFileSync(p, 'utf8') !== original) {
      console.log(`🔴 还原失败（与原文不等）：${path.relative(ROOT, p)}`)
      return 2
    }
  }
  console.log(`\n✅ ${originals.size} 个被改文件逐字节还原`)

  // ③ 还原后复跑 —— 证明这轮没留下任何改动。
  const { rc, fails } = runCheck(checkFile)
  console.log(`${rc === 0 ? '✅' : '🔴'} 还原后复跑：${rc === 0 ? '全绿' : `${fails.length} 条不符`}`)

  if (bad.length) {
    console.log(`\n🔴 ${bad.length}/${mutations.length} 条没达到「必须红」：`)
    for (const n of bad) console.log(`   · ${n}`)
  } else if (skipNote) {
    /* 🔴 收尾再打一遍：本行的读者常常只翻最后几行。⛔ 别让这趟被读成「全量绿」。 */
    console.log(`\n⚠️ 本趟是**局部**的：${mutations.length} 条如期红了，但${skipNote.trim().replace(/^· /, '')}`)
  }
  return (rc === 0 && !bad.length) ? 0 : 1
}

process.exit(main())
