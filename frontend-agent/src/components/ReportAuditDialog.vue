<template>
  <!-- ══════════════════════════════════════ 审计详情（批 D / PRD §5.7）—— 从 `views/ReportsView.vue` 整块搬出来的**展示**组件。
       🔴 为什么拆：它是整屏里唯一"只读一份既成事实"的面，数据入口只有一个（父组件已经取回来的 `audit`），
          与编辑器/计划那些可写状态**没有**交集。搬出来之后视图少 200 行。
       🔴 **五 Tab 全部只读**：这里看到的是"这次运行真实用了什么"—— 结构与调用都是既成事实，
          不在这里改口径/改结构（要改去计划与模板）。
       🔴 同样 `Teleport` 到 body（`.rpt-view` 是滚动容器）；**点遮罩不关闭**（PRD §6）。
       🔴 每一块都有三态：读出来了 / 采了但是空 / **当初就没采**（`*_error` 有话说）
          —— ⛔ 把第三态渲染成"0 条"，那是在替一次没做的检查背书。
       ⚠️ 取数**不在这里**：`openAudit` 仍留在视图里（它还要把新行补进运行记录列表）。
       ⚠️ 模板里的标识符（`auditRow` / `audit` / `audHead` / `audStats` …）与搬家前**逐字相同**
          —— 结构检查与变异都逐字钉着这些形态，⛔ 别顺手改名。
       ⚠️ 这里**不用** `/* */` 文件头：SFC 的 `<template>` 之外只认顶层块，
          一段裸注释会被当成模板外文本（`compiler-sfc` 不报错但会丢掉），
          而且表情闸门只抹 HTML 注释 ⇒ 文件头里的 ⛔ 会让那条断言变红。 -->
  <Teleport to="body">
    <div v-if="auditRow" class="rpt-aud-mask" role="dialog" aria-modal="true"
         :aria-label="'审计详情：#' + (audHead.id || '')">
      <div class="rpt-aud">
        <div class="rpt-aud-head">
          <span v-if="audHead.status" class="rpt-st" :class="runStatusCls(audHead.status)">
            {{ runStatusText(audHead.status) }}
          </span>
          <b class="rpt-aud-name">审计详情</b>
          <span class="tk-dim">#{{ audHead.id }}</span>
          <!-- 🆕 批 6（A1）：来自哪条计划。⛔ 不显示计划名 —— 名字改过，
               审计要回答的是"当时是哪一个"，id 才不会漂。 -->
          <span v-if="audHead.plan_id" class="rpt-chip">计划 #{{ audHead.plan_id }}</span>
          <span class="tk-dim">{{ audHead.created_at }}</span>
          <button type="button" class="tk-btn rpt-pv-x" aria-label="关闭审计详情"
                  @click="closeAudit">×</button>
        </div>

        <div class="rpt-aud-tabs" role="tablist">
          <button v-for="t in AUD_TABS" :key="t.key" type="button" role="tab"
                  class="rpt-pv-tab" :class="{ on: audTab === t.key }"
                  :aria-selected="audTab === t.key ? 'true' : 'false'"
                  @click="setAudTab(t.key)">{{ t.label }}</button>
        </div>

        <div class="rpt-aud-body">
          <div v-if="audit.state === 'loading'" class="tk-dim">正在读取这次运行的审计内容…</div>
          <div v-else-if="audit.state === 'error'" class="rpt-gaps">
            <b>审计内容读取失败</b>：{{ audit.err || '服务端没有给出原因' }}
          </div>
          <template v-else-if="audit.data">
            <!-- ① 概要：这次是谁、什么时候、因何触发、跑成什么样 -->
            <div v-if="audTab === 'base'" class="rpt-aud-kv">
              <span class="tk-dim">标题</span>
              <span>{{ audit.data.title || '（没有标题）' }}</span>
              <span class="tk-dim">模板</span>
              <span>{{ templateName(audit.data.report_id) }}
                <span class="tk-dim">（v{{ audit.data.report_version || '—' }}）</span></span>
              <span class="tk-dim">触发</span><span>{{ triggerText(audit.data.trigger) }}</span>
              <span class="tk-dim">发起人</span><span>{{ audit.data.username || '（系统）' }}</span>
              <span class="tk-dim">期次</span>
              <span>{{ audit.data.period_text || '未识别时间区间' }}</span>
              <span class="tk-dim">运行时间</span><span>{{ audit.data.created_at }}</span>
              <span class="tk-dim">状态</span>
              <span>{{ runStatusText(audit.data.status) }}</span>
              <template v-if="audit.data.error">
                <span class="tk-dim">失败原因</span>
                <!-- 🔴 原样显示，⛔ 折叠进"详情"里 —— 定时报告最坏的形态是"每周静默不出"。 -->
                <span class="rpt-aud-err">{{ audit.data.error }}</span>
              </template>
            </div>

            <!-- 🆕 批 6（A2）：统计汇总 —— 每个数都是**已采集的那份证据**算出来的 -->
            <div v-if="audTab === 'base'" class="rpt-aud-sec">
              <div class="rpt-blockhead">统计汇总</div>
              <div v-if="audit.data.sections_error" class="rpt-gaps">
                逐槽位证据没读出来（{{ audit.data.sections_error }}）⇒ 这四项**没有分母**，
                不显示成 0。
              </div>
              <div v-else class="rpt-aud-kv">
                <span class="tk-dim">取到数</span><span>{{ audStats.okSlots }} 个槽位</span>
                <span class="tk-dim">缺数据</span><span>{{ audStats.gapSlots }} 个槽位</span>
                <span class="tk-dim">缺口 / 告警</span>
                <span>{{ audStats.gaps }} / {{ audStats.warnings }} 条</span>
                <span class="tk-dim">叙述调用</span><span>{{ audStats.calls }} 次</span>
              </div>
            </div>

            <!-- 🆕 批 6（A2）：合规清单。三态：✅ 有据可查 / ⚠️ 这次没做 / 未知 -->
            <div v-if="audTab === 'base'" class="rpt-aud-sec">
              <div class="rpt-blockhead">合规清单</div>
              <div v-for="(c, i) in audCompliance" :key="i" class="rpt-aud-check">
                <span class="rpt-st" :class="c.s">{{ c.t }}</span>
                <span class="tk-dim">{{ c.note }}</span>
              </div>
            </div>

            <!-- 🆕 批 6（A2）：产物。下载走 run_id（⛔ 不把 attachment_id 交给界面） -->
            <div v-if="audTab === 'base'" class="rpt-aud-sec">
              <div class="rpt-blockhead">产物</div>
              <a v-if="audit.data.has_file" class="tk-btn"
                 :href="app.reportRunFileUrl(audHead.id)" download>下载本次 docx</a>
              <span v-else class="tk-dim">
                这次没有留下文件（失败或被中断的跑次不会产出文档）
              </span>
            </div>

            <!-- ② 章节与槽位：逐章逐槽取到数 / 缺数据 + 行数 + 数据权限 + SQL -->
            <div v-else-if="audTab === 'sections'">
              <!-- 证据不完整要单独说：⛔ 别让"读不出来"长成"每个槽位都成功"。 -->
              <div v-if="audit.data.sections_error" class="rpt-gaps">
                <b>这次没有逐槽位证据</b>：{{ audit.data.sections_error }}
              </div>
              <div v-if="!audit.data.sections.length && !audit.data.sections_error"
                   class="tk-dim">这次没有留下槽位结果。</div>
              <!-- 🆕 批 6（A3）：规格要「逐槽位耗时」，而**运行记录里没有存**这项。
                   ⛔ 不按整次总耗时均摊（那是编的），如实说没有。 -->
              <p v-if="audit.data.sections.length" class="rpt-hint">
                ⓘ 逐槽位耗时不记录（只有行数与状态），不按整次耗时均摊 —— 那是编的。
              </p>
              <div v-for="(sec, i) in audit.data.sections" :key="i" class="rpt-block">
                <div class="rpt-blockhead">{{ sec.heading || '（无标题章节）' }}</div>
                <div v-if="!(sec.slots || []).length" class="tk-dim">这一章没有槽位（纯叙述）。</div>
                <div v-for="(s, j) in (sec.slots || [])" :key="j" class="rpt-slot">
                  <div class="rpt-row-head">
                    <span class="tk-dim">{{ j + 1 }}</span>
                    <span class="rpt-st" :class="s.ok ? 'ok' : 'warn'">{{ s.ok ? '取到数' : '缺数据' }}</span>
                    <span class="rpt-name">{{ s.label }}</span>
                    <span v-if="s.metric" class="tk-dim">指标：{{ s.metric }}</span>
                    <span v-if="s.ok" class="tk-dim">{{ s.row_count }} 行</span>
                    <span v-if="s.kind" class="rpt-chip">{{ slotKindText(s.kind) }}</span>
                  </div>
                  <div v-if="!s.ok && s.reason" class="rpt-gaps">{{ s.reason }}</div>
                  <div v-if="s.rls_applied || (s.masked_columns || []).length" class="rpt-row-head">
                    <span v-if="s.rls_applied" class="rpt-chip">已按数据权限过滤</span>
                    <span v-if="(s.masked_columns || []).length" class="rpt-chip">
                      已脱敏：{{ s.masked_columns.join('、') }}
                    </span>
                  </div>
                  <details v-if="s.sql" class="rpt-sqlbox">
                    <summary>看这个槽位的 SQL</summary>
                    <code class="rpt-sql">{{ s.sql }}</code>
                  </details>
                </div>
              </div>
            </div>

            <!-- ③ 缺口与告警 -->
            <div v-else-if="audTab === 'gaps'">
              <div v-if="audit.data.alerts_error" class="rpt-gaps">
                <b>缺口与告警没读出来</b>：{{ audit.data.alerts_error }}
              </div>
              <template v-else>
                <div v-if="!audit.data.gaps.length && !audit.data.warnings.length" class="tk-dim">
                  这次没有记录到缺口或告警。
                </div>
                <div v-for="(g, i) in audit.data.gaps" :key="'g' + i" class="rpt-gaps">{{ g }}</div>
                <div v-for="(w, i) in audit.data.warnings" :key="'w' + i" class="rpt-aud-warn">· {{ w }}</div>
              </template>
            </div>

            <!-- ④ 叙述调用：每次 LLM 调用一条（单遍 / 两遍式各章） -->
            <div v-else-if="audTab === 'llm'">
              <div v-if="audit.data.llm_calls_error" class="rpt-gaps">
                <b>LLM 调用记录没读出来</b>：{{ audit.data.llm_calls_error }}
              </div>
              <div v-else-if="!audit.data.llm_calls.length" class="tk-dim">
                这次没有记录到叙述调用。
              </div>
              <table v-else class="rpt-table rpt-aud-llm">
                <thead>
                  <tr><th>#</th><th>模式</th><th>覆盖章节</th><th>提示字数</th><th>输出字数</th><th>耗时</th><th>结果</th></tr>
                </thead>
                <tbody>
                  <tr v-for="(c, i) in audit.data.llm_calls" :key="i">
                    <td>{{ i + 1 }}</td>
                    <td>{{ c.mode === 'two_pass' ? '两遍式' : '单遍' }}</td>
                    <td>{{ (c.sections || []).length ? c.sections.join('、') : '—' }}</td>
                    <td>{{ c.prompt_chars }}</td>
                    <td>{{ c.out_chars }}</td>
                    <td>{{ c.elapsed_ms }} ms</td>
                    <td>
                      <span class="rpt-st" :class="c.ok ? 'ok' : 'warn'">{{ c.ok ? '成功' : '失败' }}</span>
                      <div v-if="!c.ok && c.error" class="rpt-gaps">{{ c.error }}</div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <!-- ⑤ 生效结构：这次真正用的那份 spec（不是模板、不是计划表单） -->
            <div v-else-if="audTab === 'spec'">
              <div v-if="audit.data.spec_snapshot_error" class="rpt-gaps">
                <b>生效结构没读出来</b>：{{ audit.data.spec_snapshot_error }}
              </div>
              <div v-else-if="!specText" class="tk-dim">这次没有留下生效结构快照。</div>
              <template v-else>
                <p class="rpt-hint">
                  这次运行<b>真正用到</b>的结构（三层叠完）；不是模板库那份，也不是表单上填的。
                </p>
                <div class="rpt-row-head">
                  <button type="button" class="tk-btn" @click="copySpecJson">复制 JSON</button>
                  <span class="tk-dim" role="status">
                    {{ audCopied === 'ok' ? '已复制到剪贴板'
                      : (audCopied === 'fail' ? '复制失败 —— 手动选中下面那段文字' : '') }}
                  </span>
                </div>
                <pre class="rpt-aud-json">{{ specText }}</pre>
              </template>
            </div>
          </template>
        </div>

        <div class="rpt-aud-foot">
          <button type="button" class="tk-btn" @click="closeAudit">关闭</button>
          <span class="tk-dim">全只读 —— 这里的内容是一次运行的既成事实；要改口径或结构请回计划与模板。</span>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { runStatusText, runStatusCls, slotKindText, triggerText, templateNameOf } from '../lib/report-text.js'
import { writeClipboard } from '../lib/clipboard.js'

/* 🔴 只收三样：**要不要开**（`auditRow`）、**取到的东西**（`audit` 三态）、模板清单（只为了把
   `report_id` 译成名字）。⛔ 别把 `openAudit` 也搬进来：它写的是视图里的 `runs` 列表。 */
const props = defineProps({
  auditRow: { type: Object, default: null },
  audit: { type: Object, default: () => ({ state: '', data: null, err: '' }) },
  templates: { type: Array, default: () => [] },
})
const emit = defineEmits(['close'])

const app = useAppStore()

/* ⚠️ 名字与视图里那个同名，实现只有 `lib/report-text.js` 一份（模板因此一字不改）。 */
const templateName = (id) => templateNameOf(props.templates, id)

const audTab = ref('base')
const AUD_TABS = [
  { key: 'base', label: '概要' },
  { key: 'sections', label: '章节与槽位' },
  { key: 'gaps', label: '缺口与告警' },
  { key: 'llm', label: '叙述调用' },
  { key: 'spec', label: '生效结构' },
]
const audHead = computed(() => props.audit.data || props.auditRow || {})
const specText = computed(() => {
  const sn = (props.audit.data && props.audit.data.spec_snapshot) || null
  /* 空对象 ⇒ 空串（界面按"没有留下快照"说）；⛔ 别渲染成 `{}` 让人以为是"结构是空的"。 */
  return sn && Object.keys(sn).length ? JSON.stringify(sn, null, 2) : ''
})

/* ── 🆕 批 6：审计详情（规格 §9 A1~A6）的汇总与合规清单 ─────────────── */
const audCopied = ref('')
let _audCopiedTimer = null

/** 复制这次运行的 spec 快照原文。 */
async function copySpecJson() {
  if (!specText.value) return
  audCopied.value = await writeClipboard(specText.value)
  if (_audCopiedTimer) clearTimeout(_audCopiedTimer)
  _audCopiedTimer = setTimeout(() => { audCopied.value = '' }, 2500)
}

/** 统计汇总：**只用已采集的证据**数，⛔ 不拿总耗时/状态去反推。 */
const audStats = computed(() => {
  const d = props.audit.data || {}
  let okSlots = 0
  let gapSlots = 0
  let rls = 0
  let masked = 0
  for (const sec of (d.sections || [])) {
    for (const sl of (sec.slots || [])) {
      if (sl.ok) okSlots += 1
      else gapSlots += 1
      if (sl.rls_applied) rls += 1
      if ((sl.masked_columns || []).length) masked += 1
    }
  }
  return {
    okSlots, gapSlots, rls, masked,
    gaps: (d.gaps || []).length,
    warnings: (d.warnings || []).length,
    calls: (d.llm_calls || []).length,
  }
})

/** 合规清单。🔴 每一行都是三态：有据可查 / 这次没做 / 没读出来 ——
 *  ⛔ 不把"没做"渲染成"通过"（那是在替一次没发生的检查背书）。 */
const audCompliance = computed(() => {
  const d = props.audit.data || {}
  const st = audStats.value
  const out = []
  out.push(d.sections_error
    ? { t: '逐槽位证据', s: 'warn', note: `没读出来：${d.sections_error}` }
    : { t: '逐槽位证据', s: 'ok',
        note: `${st.okSlots + st.gapSlots} 个槽位逐个留证（取到数 ${st.okSlots} / 缺数据 ${st.gapSlots}）` })
  out.push(st.rls
    ? { t: '数据权限', s: 'ok', note: `${st.rls} 个槽位按数据权限过滤过` }
    : { t: '数据权限', s: 'warn',
        note: '这次没有槽位触发权限过滤 —— 不等于没有权限约束（也可能规则没配）' })
  out.push(st.masked
    ? { t: '脱敏', s: 'ok', note: `${st.masked} 个槽位有列被脱敏` }
    : { t: '脱敏', s: 'warn', note: '没有槽位报告脱敏列 —— 不等于没有敏感列' })
  if (d.alerts_error) {
    out.push({ t: '缺口如实标注', s: 'warn', note: `缺口记录没读出来：${d.alerts_error}` })
  } else {
    out.push(st.gaps
      ? { t: '缺口如实标注', s: 'warn', note: `${st.gaps} 条缺口已写进文档与运行记录` }
      : { t: '缺口如实标注', s: 'ok', note: '这次没有缺口' })
  }
  /* 🔴 数值核对的三态：两遍式才做；单遍式/没写叙述 ⇒ **没做**（⛔ 说成通过）。 */
  if (!st.calls) {
    out.push({ t: '叙述数值核对', s: 'warn', note: '这次没写叙述或没留下调用记录 ⇒ 核对没有执行' })
  } else if ((d.llm_calls || []).some((c) => c.mode === 'two_pass')) {
    out.push(st.warnings
      ? { t: '叙述数值核对', s: 'warn', note: `${st.warnings} 条数字在数据里找不到出处` }
      : { t: '叙述数值核对', s: 'ok', note: '已逐章核对，没有可疑数字' })
  } else {
    out.push({ t: '叙述数值核对', s: 'warn', note: '单遍式不核对数字 ⇒ 这项没有执行' })
  }
  return out
})


function setAudTab(k) { audTab.value = k }

/* 关闭只发事件：真正的状态清理在父组件（它还要把 `audit` 复位）。 */
function closeAudit() { emit('close') }

/* 换一条记录 ⇒ Tab 回到「概要」、"已复制"提示清掉（⛔ 不能还亮着上一条的字）。 */
watch(() => props.auditRow, () => {
  audTab.value = 'base'
  audCopied.value = ''
})
</script>
