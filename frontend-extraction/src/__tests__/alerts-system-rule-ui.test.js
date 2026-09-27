/* 告警规则屏里「系统规则」（平台巡检那两条）的界面契约。

   背景：`alerts/store.py::ensure_patrol_rule` 会给每个租户补种两条**巡检规则行**
   （`trigger_type` = `patrol_quota` / `patrol_mcp_quota`）。它们出现在规则列表里是为了
   **可见·可改**（改渠道/名称/启停），但触发条件由平台维护 —— 服务端
   `AlertStore._protect_patrol_fields` 会把 `trigger_type` / `conditions` / `scope_type` 那几项
   静默保留原值。本文件钉的是**界面那一半**：别让用户看到一个改了没用的编辑器、
   也别让列表显示 `patrol_quota` 这样的英文原串。

   🔴 **为什么走 AST / 真编译器而不是 grep**：模板里的分支是 `v-if`，脚本里的分支是 `if`；
   文本搜「有没有 `is_system`」在**任何一条**断言上都会因为别处的同名字符串而假绿
   （这条屏里 `is_system` 出现在 5 个地方）。`@vue/compiler-dom` 的 `parse` 产出的就是
   带指令 props 的 AST，`@babel/parser` 产出语句树 —— 两者都不看注释、不做字符串匹配。

   ⚠️ 本工程**没有 DOM 运行器**（vitest 环境是 node，见 `vitest.config.js`）⇒ 这里能证明的
   只有「结构在不在」，证明不了「渲染出来长什么样」。真正的验收是手工点一遍。 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse as babelParse } from '@babel/parser'
import { parse as sfcParse } from '@vue/compiler-sfc'
import { parse as domParse } from '@vue/compiler-dom'
import { describe, it, expect } from 'vitest'

const SRC = fileURLToPath(new URL('../views/AlertsView.vue', import.meta.url))
const RAW = readFileSync(SRC, 'utf-8')
const DES = sfcParse(RAW).descriptor
const TEMPLATE_SRC = DES.template.content
const SCRIPT_SRC = DES.scriptSetup.content
const TPL_AST = domParse(TEMPLATE_SRC)
const SCRIPT_AST = babelParse(SCRIPT_SRC, { sourceType: 'module' })

/* 通用遍历：把每个节点连同**祖先链**交给回调 —— 「这个 push 是不是在某个 if 里」这类
   判断离不开祖先，只看节点自己是不够的。 */
function walk(node, visit, parents = []) {
  if (!node || typeof node !== 'object') return
  if (Array.isArray(node)) { node.forEach(n => walk(n, visit, parents)); return }
  /* ⚠️ `type` 在 babel 里是**字符串**（`'IfStatement'`）、在 Vue 模板 AST 里是**数字**
     （`1` = ELEMENT）—— 判 `typeof === 'string'` 会让模板那边一个节点都走不到，
     而症状是「指令数 = 0」，看着像模板里真的没有指令。 */
  if (typeof node.type === 'string' || typeof node.type === 'number') {
    visit(node, parents)
    parents = [...parents, node]
  }
  for (const k of Object.keys(node)) {
    if (k === 'loc' || k === 'start' || k === 'end' || k === 'parent') continue
    const v = node[k]
    if (v && typeof v === 'object') walk(v, visit, parents)
  }
}
const slice = (node) => SCRIPT_SRC.slice(node.start, node.end)

/* 收集模板里所有元素的指令（`v-if` / `:disabled` …），附上所属标签名。 */
function templateDirectives() {
  const out = []
  walk(TPL_AST, (n) => {
    if (n.type !== 1 /* ELEMENT */ || !Array.isArray(n.props)) return
    n.props.forEach(p => {
      if (p.type === 7 /* DIRECTIVE */) {
        out.push({ tag: n.tag, name: p.name, arg: p.arg && p.arg.content, src: p.exp && p.exp.content })
      }
    })
  })
  return out
}
function functions(name) {
  const out = []
  walk(SCRIPT_AST, (n) => {
    if (n.type === 'FunctionDeclaration' && n.id && n.id.name === name) out.push(n)
  })
  return out
}

describe('告警规则屏 · 系统规则（巡检）的界面契约', () => {
  it('扫描本身有效（否则下面全是空过）', () => {
    expect(DES.template, 'SFC 里应能找到 <template>').toBeTruthy()
    expect(DES.scriptSetup, 'SFC 里应能找到 <script setup>').toBeTruthy()
    expect(templateDirectives().length).toBeGreaterThan(50)
    expect(functions('saveAlertRule').length).toBe(1)
    expect(functions('_normConds').length).toBe(1)
  })

  it('列表的触发类型 chip 走服务端下发的 trigger_label（不是英文原串）', () => {
    // `typeMap` 里没有 `patrol_quota` 这种键 ⇒ 不接管就会显示英文原串
    expect(RAW).toContain('alertTypeLabel(r,t)')
    const fn = functions('alertTypeLabel')[0]
    expect(fn, 'alertTypeLabel 应存在').toBeTruthy()
    const src = slice(fn)
    expect(src).toContain('is_system')
    expect(src).toContain('trigger_label')
    expect(src).toMatch(/typeMap\[t\]/, '非系统规则仍回落 typeMap')
  })

  it('列表给系统规则加「系统」徽标', () => {
    const has = templateDirectives().some(d => d.name === 'if' && d.src === 'r.is_system')
    expect(has, '列表行应有 v-if="r.is_system" 的徽标').toBe(true)
  })

  it('🔴 向导 Step 1 对系统规则改渲染说明、不渲染条件编辑器', () => {
    const dirs = templateDirectives()
    expect(dirs.some(d => d.name === 'if' && d.src === 'alertRuleEdit.is_system'),
      'Step 1 应有 v-if="alertRuleEdit.is_system" 的说明块').toBe(true)
    // 条件编辑器的入口（「添加条件组」）必须落在 `v-else` 那一支里 —— 否则说明块与编辑器同时出现
    expect(dirs.some(d => d.name === 'else'), '条件编辑器应包在 <template v-else> 里').toBe(true)
    expect(dirs.some(d => d.name === 'if' && d.src === '!alertRuleEdit.is_system'), false)
  })

  it('🔴 系统规则不许被 Step 1 的「条件非空」卡住（否则永远走不到保存）', () => {
    const next = templateDirectives().find(d => d.name === 'bind' && d.arg === 'disabled' &&
                                                (d.src || '').includes('alertWizStep===0'))
    expect(next, '应能找到「下一步」按钮的 :disabled').toBeTruthy()
    expect(next.src).toContain('!alertRuleEdit.is_system')
  })

  it('高级设置里系统规则的「生效范围」不给下拉（它是平台定死的）', () => {
    const scope = templateDirectives().filter(d => d.name === 'if' &&
                                                  d.src === '!alertRuleEdit.is_system')
    expect(scope.length, ':if="!alertRuleEdit.is_system" 用在生效范围那处').toBe(1)
  })

  it('🔴 保存系统规则时只发改得动的字段（不发 trigger_type / conditions）', () => {
    const fn = functions('saveAlertRule')[0]
    let guarded = false
    walk(fn, (n) => {
      if (n.type !== 'IfStatement') return
      const test = slice(n.test)
      if (test !== 'r.is_system') return
      // 分支体里必须**整体替换** body（只发改得动的白名单），而不是就地改几个键
      const body = slice(n.consequent)
      guarded = /body\s*=/.test(body) && /channels/.test(body) && !/trigger_type/.test(body)
    })
    expect(guarded, 'saveAlertRule 应有 `if (r.is_system)` 分支，用白名单整体替换 body').toBe(true)
  })

  it('🔴 系统规则没有条件时**不许凭空造一条**（那会把巡检改写成任务失败告警）', () => {
    const fn = functions('_normConds')[0]
    let pushNode = null
    walk(fn, (n) => {
      if (n.type === 'CallExpression' && n.callee && n.callee.type === 'MemberExpression' &&
          n.callee.property && n.callee.property.name === 'push') pushNode = n
    })
    expect(pushNode, '_normConds 里应有那条兜底 push').toBeTruthy()
    let enclosingIf = null
    walk(fn, (n, parents) => {
      if (n !== pushNode) return
      for (let i = parents.length - 1; i >= 0; i--) {
        if (parents[i].type === 'IfStatement') { enclosingIf = parents[i]; break }
      }
    })
    expect(enclosingIf, '兜底 push 必须落在某个 if 里（无条件执行 = 对系统规则也造条件）').toBeTruthy()
    expect(slice(enclosingIf.test), '那道 if 必须以 is_system 为条件').toContain('is_system')
  })

  it('复制出来的副本是普通规则（is_system 必须被清掉）', () => {
    const fn = functions('copyAlertRule')[0]
    expect(fn, 'copyAlertRule 应存在').toBeTruthy()
    const src = slice(fn)
    expect(src).toMatch(/d\.is_system\s*=\s*false/)
    expect(src).toMatch(/d\.trigger_label\s*=\s*''/)
  })
})
