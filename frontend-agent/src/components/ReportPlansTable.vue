<template>
  <section class="rpt-sec">
    <div class="rpt-sechead">
      <h3 class="rpt-h3">定期计划</h3>
      <button v-if="canPlan" class="tk-btn" @click="startNewPlan">＋ 新建计划</button>
    </div>

    <div v-if="state === 'loading'" class="tk-dim">正在读取计划…</div>
    <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>计划读取失败</b><br>{{ err }}</div>
      <button class="tk-btn" @click="loadPlans">重试</button>
    </div>
    <!-- 🆕 2026-11-27（客户侧可用性批 · 报告屏第二轮）：原来只有一行灰字「还没有定期计划。」
         —— 非管理员进来（本屏「＋ 新建计划」不渲染）就是一个**死胡同**：既没有说明，
         也没有回去的路。改成共用空态壳 + 一颗「去模板库」，两档受众各说各的那一句。 -->
    <div v-else-if="!plans.length" class="empty-fill mid">
      <div class="empty-ico" v-html="Icons.calendar"></div>
      <div class="eh">还没有定期计划</div>
      <div class="es">{{ canPlan
        ? '在「模板库」里选一份模板、填好绑定与周期，点「保存为定期计划」，到点就会自动出一份。'
        : '定期计划由空间管理员创建。你可以先在「模板库」里填好绑定，点「先试一次」立刻生成一份 —— 只是不会自动重跑。' }}</div>
      <button class="tk-btn primary sm empty-act" @click="goLibrary">去模板库</button>
    </div>
    <!-- 🆕 R3：计划 = **表格**（一行看完：哪份、什么状态、什么时候再来、发给谁）。
         展开行才放收件人逐个 / 创建者 / 失败原因 / 绑定与视觉 —— 这些是"要处理时"才看的，
         ⛔ 不在默认视野里铺四行字。 -->
    <div v-else class="rpt-tablewrap">
      <!-- 🆕 批 A：四张统计卡。数全部从 `GET /plans` 现算 ⇒ ⛔ 别把"通过率 / 耗时"
           这种没有落库的指标画上来（运行记录与计划表都没有这两个字段）。 -->
      <div class="rpt-stats">
        <div class="rpt-stat"><b>{{ stats.total }}</b><span>计划总数</span></div>
        <div class="rpt-stat"><b>{{ stats.on }}</b><span>运行中</span></div>
        <div class="rpt-stat"><b>{{ stats.off }}</b><span>已停用</span></div>
        <div class="rpt-stat" :class="{ bad: stats.failed > 0 }">
          <b>{{ stats.failed }}</b><span>上次失败</span>
        </div>
      </div>
      <div class="rpt-tablecard">
      <table class="rpt-table rpt-plans">
        <thead>
          <tr>
            <th>名称</th><th>模板</th><th>状态</th><th>周期</th>
            <th>下次执行</th><th>收件人</th><th class="rpt-th-act">操作</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="p in plans" :key="p.id">
            <tr class="rpt-tr" :class="{ open: openPlanId === p.id }"
                tabindex="0" @click="togglePlanRow(p)"
                @keydown.enter.prevent="togglePlanRow(p)">
              <td class="rpt-td-name">
                <span class="rpt-caret" aria-hidden="true">▸</span>{{ p.name || p.report_id }}
                <!-- 失败过的计划在名称后留一个标记：不展开也看得出"这条出过事"。 -->
                <span v-if="p.last_error" class="rpt-flag"
                      :title="p.last_status === 'failed' ? '上次执行失败' : '上次执行有问题'">!</span>
              </td>
              <td>{{ templateName(p.report_id) }}</td>
              <td><span class="rpt-st" :class="planStateCls(p)">{{ planStateText(p) }}</span></td>
              <td><code>{{ p.cron }}</code></td>
              <td>{{ nextFireText(p) }}</td>
              <td>{{ (p.recipients || []).length ? (p.recipients || []).length + ' 人' : '—' }}</td>
              <!-- 操作列挂 `@click.stop`：点按钮⛔ 不该顺手把行展开/收起。 -->
              <td class="rpt-td-act" @click.stop>
                <!-- 🆕 7c「立即跑一次」：让人**先看见**这份长什么样，再决定要不要留着定时。
                     🔴 它不发信、也不写计划行（服务端 `run_plan_once` 的三条纪律）；
                     回执落在**展开行**里，所以点完必须顺手把行展开。 -->
                <button class="tk-btn" :disabled="runningPlan === p.id" @click="runPlanNow(p)"
                        title="按这条计划立刻生成一份（不发邮件、不改动「上次执行」那些状态）">
                  {{ runningPlan === p.id ? '正在跑…' : '跑一次' }}
                </button>
                <button class="tk-btn" :disabled="busyPlan === p.id" @click="togglePlan(p)">
                  {{ p.enabled ? '停用' : '启用' }}
                </button>
                <button class="tk-btn" @click="editPlan(p)">编辑</button>
                <!-- 🆕 7c「复制为新计划」：同一份模板/绑定/收件人，换个周期再来一条。
                     它**不落库**，只是把表单填好（⛔ 别做成"点一下就多出一条计划"：
                     多出来的那条会立刻开始按原周期发信）。 -->
                <button class="tk-btn" @click="copyPlan(p)"
                        title="按这条计划填好一份新的（不会立刻保存，也不会立刻发信）">复制</button>
                <!-- 🔴 删除是**武装态**（第一次点只换字），与文件屏同一条纪律：
                     定时计划删掉就没了，而误点一下的代价是「以后每周都不再来了」。
                     ⚠️ 样式必须同时写 `.armed` 与 `.armed:hover`（见 `agent.css` 那段）。 -->
                <button class="tk-btn danger" :class="{ armed: armedDel === p.id }"
                        :disabled="busyPlan === p.id" @click="delPlan(p)">
                  {{ busyPlan === p.id ? '删除中…' : (armedDel === p.id ? '再点一次确认删除' : '删除') }}
                </button>
              </td>
            </tr>

            <tr v-if="openPlanId === p.id" class="rpt-tr-detail">
              <td colspan="7">
                <div class="rpt-row-head">
                  <span class="tk-dim">收件人：</span>
                  <span v-for="who in (p.recipients || [])" :key="who" class="rpt-chip">{{ who }}</span>
                  <span v-if="!(p.recipients || []).length" class="tk-dim">（无）</span>
                  <span class="tk-dim">创建者：{{ p.created_by }}</span>
                  <span v-if="p.last_run_at" class="tk-dim">上次跑：{{ relTime(p.last_run_at) }}</span>
                </div>
                <!-- 失败原因原样显示：定时任务最坏的形态是「每周静默不出」，
                     而这条错误是用户唯一能看到的失败证据。 -->
                <div v-if="p.last_error" class="rpt-gaps">
                  <b>{{ p.last_status === 'failed' ? '上次失败' : '上次的问题' }}</b>：{{ p.last_error }}
                </div>
                <!-- 🆕 7c：手工试跑的回执。🔴 `ok=false` 也可能 HTTP 200（同 `/generate`）
                     ⇒ 判据是这个布尔，⛔ 不是请求有没有报错。 -->
                <div v-if="runOut && runOut.planId === p.id && !runOut.ok" class="rpt-gaps">
                  <b>这次没有生成</b>：{{ runOut.error || '原因不明（服务端没给）' }}
                </div>
                <div v-else-if="runOut && runOut.planId === p.id" class="rpt-row-head">
                  <span class="tk-dim">已生成：</span>
                  <span>{{ runOut.title }}</span>
                  <span v-if="runOut.run_id" class="tk-dim">· 运行记录 #{{ runOut.run_id }}</span>
                  <span v-if="runOut.gaps && runOut.gaps.length" class="tk-dim">
                    · {{ runOut.gaps.length }} 个槽位缺数据（明细在运行记录里）
                  </span>
                  <!-- 🔴 附件按**创建者**作用域列 ⇒ 点按钮的人不是创建者时，
                       他能在运行记录里看到这条，但文件不在他的「文件」屏里。
                       ⛔ 别说成"下载一下就有"。 -->
                  <span class="tk-dim">· 产物归档在 {{ runOut.owner }} 的「文件」里</span>
                </div>
                <div class="rpt-row-head">
                  <span class="tk-dim">槽位绑定：</span>
                  <span class="tk-dim">{{ bindingSummary(p.bindings) }}</span>
                </div>
                <div class="rpt-row-head">
                  <span class="tk-dim">视觉：{{ p.visual || '跟随模板' }}</span>
                  <span class="tk-dim">· 封面：{{ coverText(p.cover) }}</span>
                  <span class="tk-dim">· 格式：{{ p.format || '跟随模板' }}</span>
                  <!-- 🆕 S4：二态用**服务端**判据 `follows_template`（后端按
                       `spec_override` 空不空算）。⛔ 别在前端自己数键：两处各算一遍，
                       迟早一处改了一处没改 —— 那时屏幕上写"跟随"，跑的却是 fork。 -->
                  <span class="tk-dim">· 结构：{{ p.follows_template === false
                    ? '自定义（fork，不随模板变）' : '跟随模板' }}</span>
                  <span class="tk-dim">· 文风：{{ p.tone || '标准' }}</span>
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
      </div><!-- /.rpt-tablecard -->
    </div>
  </section>
</template>

<script setup>
/* 「定期计划」那一节 —— 从 `ReportsView.vue` 拆出来的**第三块**（拆壳，2026-11-07）。
 * 与运行记录表同一副形状：三个态 + 统计卡 + 表格 + 展开行，外面只需要"有哪些行 /
 * 哪个按钮正在跑 / 武装了哪一条"。
 *
 * 🔴 搬的是**画**，不是**写**：`togglePlan` / `delPlan` / `editPlan` / `copyPlan` /
 * `runPlanNow` / `startNewPlan` / `togglePlanRow` 的实现全在父屏（它们动的是计划列表与
 * 表单、武装态、跑一次的请求）。这里只留**同名薄壳**转发事件。
 * ⚠️ 名字必须与搬走之前**逐字相同**：结构检查按表达式字面找
 * `@click="togglePlanRow(p)"` / `@click="runPlanNow(p)"`，改名会让判据失效。
 *
 * ⚠️ 新增/搬动这一节时**同批**把它加进 `checks/reports_struct_check.js` 的 `SOURCES`。
 */
import { Icons } from './icons.js'
import { relTime } from '../lib/reltime.js'
import { nextFireText, templateNameOf } from '../lib/report-text.js'

const props = defineProps({
  /** 'loading' | 'error' | 'ok' */
  state: { type: String, default: 'loading' },
  err: { type: String, default: '' },
  plans: { type: Array, default: () => [] },
  /** 四张统计卡（父屏从同一份 `plans` 现算，⛔ 不新增请求）。 */
  stats: { type: Object, default: () => ({ total: 0, on: 0, off: 0, failed: 0 }) },
  canPlan: { type: Boolean, default: false },
  /** 正在启停/删除的那条（同一条只允许一个写操作在途）。 */
  busyPlan: { type: [Number, String], default: '' },
  /** 正在「跑一次」的那条。 */
  runningPlan: { type: [Number, String], default: '' },
  /** 已经点亮"再点一次确认删除"的那条。 */
  armedDel: { type: [Number, String], default: '' },
  /** 展开着的那条。 */
  openPlanId: { type: [Number, String], default: '' },
  /** 手工试跑的回执（带 `planId`，只画在它自己那一行里）。 */
  runOut: { type: Object, default: null },
  templates: { type: Array, default: () => [] },
})

const emit = defineEmits(['retry', 'new', 'toggle-row', 'run', 'toggle', 'edit', 'copy', 'del', 'go-lib'])

function templateName(id) { return templateNameOf(props.templates, id) }

/* 纯呈现用的三支：判据在服务端（`enabled` / `last_status` 都是下发字段），
   这里只决定"写哪三个字、配哪个色档"。 */
function planStateText(p) {
  if (!p.enabled) return '已停用'
  if (p.last_status === 'failed') return '上次失败'
  if (p.last_status === 'partial') return '上次有缺口'
  if (!p.last_run_at) return '等首次执行'
  return '正常'
}

function planStateCls(p) {
  if (!p.enabled) return 'off'
  if (p.last_status === 'failed') return 'failed'
  if (p.last_status === 'partial') return 'warn'
  return 'ok'
}

/* 展开行里的绑定概览。`display_bindings` 已把 metric id 换成**当前名字**，
   这里只做"填了几个、叫什么"的摘要（多指标槽位值是逗号串）。 */
function bindingSummary(b) {
  const names = []
  for (const v of Object.values(b || {})) {
    const s = String(Array.isArray(v) ? v.join(',') : v || '').trim()
    if (!s) continue
    for (const x of s.split(/[,，;；]/)) {
      const t = x.trim()
      if (t) names.push(t)
    }
  }
  if (!names.length) return '还没有绑定 —— 运行时每个槽位都会显示「⚠️ 缺数据」'
  const head = names.slice(0, 8).join('、')
  return names.length > 8 ? `${head} 等 ${names.length} 个` : `${head}（${names.length} 个）`
}

/* 计划的 `cover` 是三态：`null` = 跟随模板。⛔ 别把 null 说成"不加封面"。 */
function coverText(v) {
  if (v === null || v === undefined) return '跟随模板'
  return v ? '加封面' : '不加封面'
}

/* 🔴 以下七个是**同名薄壳**（⛔ 别改成 `$emit('x', p)` 内联 —— 那会让结构检查里
   "按表达式字面找按钮"的断言全部落空，而用例只是一片红/绿，没人会注意到）。 */
function loadPlans() { emit('retry') }
function startNewPlan() { emit('new') }
function togglePlanRow(p) { emit('toggle-row', p) }
function runPlanNow(p) { emit('run', p) }
function togglePlan(p) { emit('toggle', p) }
function editPlan(p) { emit('edit', p) }
function copyPlan(p) { emit('copy', p) }
function delPlan(p) { emit('del', p) }
/* 空态那颗按钮：切回「模板库」是**父件的视图状态**（`tab`），子件只转发，⛔ 不自己改。 */
function goLibrary() { emit('go-lib') }
</script>
