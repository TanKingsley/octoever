<template>
  <section class="rpt-sec">
    <h3 class="rpt-h3">运行记录</h3>
    <p class="rpt-hint">每次生成（对话 / 即时 / 定时）都留一行，失败也在。点开看每个槽位取到了什么。</p>

    <div v-if="state === 'loading'" class="tk-dim">正在读取运行记录…</div>
    <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>运行记录读取失败</b><br>{{ err }}</div>
      <button class="tk-btn" @click="$emit('retry')">重试</button>
    </div>
    <div v-else-if="!rows.length" class="tk-dim">还没有运行记录。</div>
    <!-- 🆕 R3：运行记录 = 表格（时间 / 触发 / 模板 / 状态 / 缺口 / 谁），点行展开逐槽位证据。
         🔴 失败也在表里，⛔ 不筛掉 —— 证据链的价值就在于"坏的那次也留痕"。
         🆕 批 C：「缺口」列的数由服务端从 `gaps_json` **现算**下发（`gap_count` + `gap_note`）。
         🔴 三态：`0` = 这次一个缺口都没有 · 非 0 = 有几个槽位缺数据 ·
         **不是数字** = 不知道（旧记录 / 这次没采 / 记录读不出来），此时照 `gap_note` 写一句，
         ⛔ 别画成 0 —— "没有记录"与"没有缺口"是两件相反的事。
         ⚠️ 仍然**没有「耗时」列**：这张表压根没存开始/结束时间，⛔ 别用 `created_at` 反推。 -->
    <div v-else class="rpt-tablewrap">
      <div class="rpt-tablecard">
      <table class="rpt-table rpt-runs">
        <thead>
          <tr>
            <th>时间</th><th>触发</th><th>模板 / 标题</th><th>状态</th><th>缺口</th><th>谁</th>
            <th class="rpt-th-act">明细</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="r in rows" :key="r.id">
            <tr class="rpt-tr" :class="{ open: activeId === r.id }"
                tabindex="0" @click="openAudit(r)"
                @keydown.enter.prevent="openAudit(r)">
              <td class="rpt-td-name">
                <span class="rpt-caret" aria-hidden="true">▸</span>{{ r.created_at }}
              </td>
              <td>{{ triggerText(r.trigger) }}</td>
              <td>{{ r.title || templateName(r.report_id) }}</td>
              <!-- 🔴 三档不是两档：`partial` = 有槽位缺数据但整份出来了，
                   把它写成「成功」是谎报「一份都没有缺」。 -->
              <td><span class="rpt-st" :class="runStatusCls(r.status)">{{ runStatusText(r.status) }}</span></td>
              <!-- 🆕 批 C：缺口数。判据是 `typeof === 'number'`（⛔ 不是 `=== null`）：
                   老后端根本没有这个字段，`undefined` 会被"非 null"放行 ⇒ **整列谎报「无」。**
                   不知道就照实写「不知道」，⛔ 不写 0（见 `_gap_count_of` 的三态）。 -->
              <td>
                <span v-if="typeof r.gap_count !== 'number'" class="tk-dim">{{ r.gap_note || '未记录' }}</span>
                <span v-else-if="r.gap_count" class="rpt-gap-n">{{ r.gap_count }}</span>
                <span v-else class="tk-dim">无</span>
              </td>
              <td>{{ r.username }}</td>
              <td class="rpt-td-act">
                <!-- 🆕 BR-5：产物下载。`has_file` 由服务端给（`''` = 没有归档文件，
                     归档失败 / 早于本次升级那次 / 生成时没落盘），⛔ 别用 status 反推
                     「成功就一定有文件」。 -->
                <!-- 🔴 `@click.stop`：整行 `@click` 是「看审计」，不拦就一点下载
                     顺手把审计详情也展开/收起（本仓在报告屏踩过一次）。 -->
                <a v-if="r.has_file" class="rpt-dl"
                   :href="app.reportRunFileUrl(r.id)" download
                   :title="'下载 #' + r.id + ' 的产物'"
                   @click.stop>下载</a>
                <span class="rpt-act-sep" v-if="r.has_file"> · </span>
                {{ activeId === r.id ? '审计详情已打开' : '看审计' }} · #{{ r.id }}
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
/* 「运行记录」那一节 —— 从 `ReportsView.vue` 拆出来的**第一块**（拆壳，2026-11-07）。
 * 取出它的理由：它是一节**自足的表格**（三个态 + 表 + 行上两个动作），
 * 与左栏/右栏的表单状态**零耦合** —— 外面只用得到"现在什么态 / 有哪些行 / 哪行展开着"。
 *
 * 🔴 拆出来时**一句交互与样式都没改**：`agent.css` 里的 `.rpt-*` 原样适用，
 * `openAudit(r)` 那个名字也逐字保留 —— 结构检查判的是**这个表达式**，
 * 改成 `$emit('open', r)` 会让判据失效（那不是改名，是判据看不见了）。
 *
 * ⚠️ 新增/搬动这一节时**同批**把它加进 `checks/reports_struct_check.js` 的 `SOURCES`：
 * 只读 `ReportsView.vue` 的断言在搬走之后 `byCls(...)` 会返回 0 条 ——
 * "恰好 1 条"那类会红，`some(...)` 那类**静默放过**（拆文件 = 悄悄取消判据）。
 */
import { useAppStore } from '../stores/app.js'
import { Icons } from './icons.js'
import { runStatusText, runStatusCls, triggerText, templateNameOf } from '../lib/report-text.js'

const app = useAppStore()

const props = defineProps({
  /** 'loading' | 'error' | 'ok' —— 三个态由外面管（轮询/刷新的时机在父屏）。 */
  state: { type: String, default: 'loading' },
  err: { type: String, default: '' },
  rows: { type: Array, default: () => [] },
  /** 左栏模板清单：标题缺省时用模板名兜底。 */
  templates: { type: Array, default: () => [] },
  /** 当前展开着审计详情的那条运行的 id（`null` = 没展开）。 */
  activeId: { type: [Number, String], default: null },
})

const emit = defineEmits(['retry', 'open'])

function templateName(id) { return templateNameOf(props.templates, id) }

/* 🔴 这个名字与搬走之前**逐字相同**（`openAudit(r)`）：结构检查按表达式字面比对，
   ⛔ 别改成 `$emit('open', r)` —— 判据会失效，而用例只是变红/变绿，没人会注意到。 */
function openAudit(r) { emit('open', r) }
</script>
