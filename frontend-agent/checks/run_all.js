#!/usr/bin/env node
/* 依次跑本目录下的结构检查；任一红即以非 0 退出。
 *
 * ## 为什么需要它
 *
 * `frontend-agent` **没有** eslint / vitest（`ci.yml` 的 frontend-agent job 明写
 * 「写了就是 `command not found` 直接红」）⇒ `checks/` 下这五个脚本是这半个前端
 * **唯一**的真检查（合计 165 条断言）。聚合器让 CI 只需一行 `node checks/run_all.js`。
 *
 * ## 为什么每个检查是**独立进程**
 *
 * 一个检查抛异常不该让另外四个静默不跑 —— 那样 CI 报的「1 个失败」会掩盖另外四个
 * 的真实状态，而"没跑到"与"跑过了"在界面上长得一样。
 *
 * ⚠️ 这里是**结构**检查，不是渲染测试：它钉「这一段在不在、选择器对不对」。
 * ⛔ 别把它读成「前端有测试了」。
 *
 * ⚠️ 这五个文件各自带一份 `MUTATIONS`（「没红的用例是空用例」那条铁律的凭据），
 *    由 `node checks/mutate.js <check 文件>` 跑。⛔ 本聚合器**不**跑变异（每条变异是
 *    一次完整检查进程，那是**人工**装置）。
 */
const { spawnSync } = require('child_process')
const path = require('path')

const CHECKS = [
  'step2b_struct_check.js',
  'step5_struct_check.js',
  'trace_struct_check.js',
  'task_trace_struct_check.js',
  // 2026-09-28 从 `/tmp` 搬进仓库（原先它**不在** CI 里，只在人肉跑变异时才被调到）。
  'taskcard_replayable_check.js',
]

let failed = 0
for (const name of CHECKS) {
  console.log(`\n════ ${name} ════`)
  const r = spawnSync(process.execPath, [path.join(__dirname, name)], { stdio: 'inherit' })
  if (r.error) {
    failed++
    console.log(`🔴 ${name} 起不来：${r.error.message}`)
  } else if (r.status !== 0) {
    failed++
    console.log(`🔴 ${name} 退出码 ${r.status}`)
  }
}

console.log(failed
  ? `\n🔴 ${failed}/${CHECKS.length} 个结构检查红了`
  : `\n✅ ${CHECKS.length} 个结构检查全绿`)
process.exit(failed ? 1 : 0)
