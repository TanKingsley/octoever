#!/usr/bin/env node
/* 依次跑本目录下的结构检查；任一红即以非 0 退出。
 *
 * ## 为什么需要它
 *
 * `frontend-agent` **没有** eslint / vitest（`ci.yml` 的 frontend-agent job 明写
 * 「写了就是 `command not found` 直接红」）⇒ `checks/` 下这八个脚本是这半个前端
 * **唯一**的真检查（合计 275 条断言）。聚合器让 CI 只需一行 `node checks/run_all.js`。
 *
 * 🔴 这个「合计」是**手抄**的（逐个数：51 + 33 + 26 + 32 + 23 + 51 + 16 + 43）。⚠️ 加检查时
 *    必须回到这里改「八个」与总数 —— 它不推导（推导得跑一遍每个子进程，而这里
 *    只想知道"规模大概多少"）。
 *
 * ## 为什么每个检查是**独立进程**
 *
 * 一个检查抛异常不该让另外几个静默不跑 —— 那样 CI 报的「1 个失败」会掩盖另外几个
 * 的真实状态，而"没跑到"与"跑过了"在界面上长得一样。
 *
 * ⚠️ 这里是**结构**检查，不是渲染测试：它钉「这一段在不在、选择器对不对」。
 * ⛔ 别把它读成「前端有测试了」。
 *
 * ⚠️ 这七个文件各自带一份 `MUTATIONS`（「没红的用例是空用例」那条铁律的凭据），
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
  // 2026-09-28 用户报障带出来的两句话：「跳过等待，继续」的代价必须常显、终局小结不许只看
  // `status`（`completed` 只说"模型把话说完了"）。服务端那半在
  // `tests/test_agent_task_notice.py`（同一判据，那边由 pytest 守）。
  'task_end_truthfulness_check.js',
  // 🆕 2026-09-28：等待采集的**百分比进度条**——守「三档不同形」（缺键 / 零分母 / 真百分比）。
  // 服务端那半在 `tests/test_crawl_engine.py`（分母的口径）与 `tests/test_agent_await_event.py`
  // （A24~A28，读面怎么附上去）。
  'taskcard_await_progress_check.js',
  // 🆕 2026-09-29 用户：「中间的内容其实占据了蛮大板块……输出回答后可以折叠或怎样」。
  // 守中栏「过程卡 / 模型思考」的三态折叠（跑完且全绿 ⇒ 收起；失败 / 未得出结论 /
  // 报错 / 正在跑 ⇒ 展开；用户手动点过 ⇒ 永久听他的）。三条最值钱的不变式：
  // 宽松的 `!= null`、⛔ 不用 `@toggle`、`@click` 挂 `<summary>` 不挂 `<details>`。
  'chatview_fold_check.js',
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
