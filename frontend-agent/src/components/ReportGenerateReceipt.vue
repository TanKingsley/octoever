<template>
        <!-- 生成回执：🔴 `ok=false` 也是 HTTP 200 ⇒ **必须看这个字段**。 -->
        <div v-if="genOut" class="rpt-gen" :class="genOut.ok ? 'ok' : 'bad'">
          <template v-if="genOut.ok">
            <div><b>已生成</b>{{ genOut.title ? '：' + genOut.title : '' }}
              <span v-if="genOut.filename" class="tk-dim"> · {{ genOut.filename }}</span>
            </div>
            <div class="tk-dim">已归档到「文件」屏与「定期报告」会话。
              <span v-if="genOut.run_id">
                运行记录 <a class="rpt-link" href="#" @click.prevent="openAuditById(genOut.run_id)">#{{ genOut.run_id }}</a>
              </span>
            </div>
            <!-- 🆕 7c：试跑完**当场**能给到产物。以前只有"运行记录 #id"可点，
                 想看这份长什么样的人得自己去「文件」屏翻（而文件按创建者列，
                 他翻到的可能是自己上周传的东西）。 -->
            <div v-if="genOut.run_id" class="rpt-actions" style="margin-top:6px">
              <a class="tk-btn" :href="app.reportRunFileUrl(genOut.run_id)" download
                 :title="'下载 ' + (genOut.filename || '这一份')">下载这份</a>
              <button class="tk-btn" @click="app.activeTab = 'files'"
                      title="到「文件」屏预览版面（图表 / 表格按真实排版渲染）">去「文件」屏预览</button>
            </div>
            <!-- 槽位缺数据是**合法**结果，不是失败 —— 但必须让用户看见"哪几个没取到数"，
                 否则他会以为报告是完整的。 -->
            <div v-if="genOut.gaps && genOut.gaps.length" class="rpt-gaps">
              <b>缺数据（{{ genOut.gaps.length }} 处）</b>：{{ genOut.gaps.join('；') }}
            </div>
            <div v-if="genOut.chart_failures && genOut.chart_failures.length" class="rpt-gaps">
              <b>图表没画出来的槽位</b>：{{ genOut.chart_failures.join('；') }}
            </div>
            <!-- 🆕 2026-11-04：同 `/preview` —— 区间没作用到的指标必须点名。 -->
            <div v-if="genOut.range_unapplied && genOut.range_unapplied.length" class="rpt-gaps">
              <b>统计区间对这些指标不生效</b>（没有声明时间列，仍按各自的默认口径取数）：{{ genOut.range_unapplied.join('、') }}
            </div>
            <!-- 叙述是"锦上添花"：失败不影响数据，但用户有权知道这份为什么没有那段文字。 -->
            <div v-if="genOut.narrative_error" class="rpt-gaps">
              <b>叙述没生成</b>：{{ genOut.narrative_error }}
            </div>
            <!-- 🆕 2026-11-04：示意图没渲染出来时**如实说**（文档里是源码块）。 -->
            <div v-if="genOut.diagram_note" class="rpt-gaps">
              <b>示意图</b>：{{ genOut.diagram_note }}
            </div>

            <!-- 🔴 「先试一次」**不发邮件**（送达只在计划到点触发时发生）。填了收件人
                 却什么都不提示，用户会以为已经发出去了 —— 这正是 2026-10-28 报上来的
                 那件事。所以这里要么说清"没发"，要么给一个当场发的出口。 -->
            <div v-if="recipientsCount" class="rpt-gaps">
              <b>这份还没有发给收件人</b>：「先试一次」只生成文件、不发邮件。
              <!-- 🔴 配不出 SMTP 时**在点之前**就指路：点一次再看到失败，用户已经
                   白等了一轮，而"这封信注定发不出去"是服务端当场就知道的事。 -->
              <div v-if="mailState === 'missing'" class="rpt-smtp-fix">
                <b>本空间还没有可用的发信配置</b>：{{ mailReason }}
                <a class="rpt-link" :href="SMTP_CONSOLE_URL" target="_blank" rel="noopener"
                   @click="draftSave()">去配置邮件 ↗</a>
                <span class="tk-dim">（新标签页打开，这一页的填写不会丢；配好保存后回来点「刷新」，再发一次。）</span>
              </div>
              <div class="rpt-actions" style="margin-top:6px">
                <button v-if="canPlan" class="tk-btn primary" :disabled="sending"
                        @click="sendNow">
                  {{ sending ? '正在发送…' : `发送给 ${recipientsCount} 位收件人` }}
                </button>
                <span v-else class="tk-dim">发邮件需要管理员操作，或保存成定期计划让它自动发。</span>
              </div>
            </div>
            <div v-if="sendOut" class="rpt-gaps">
              <!-- 🔴 「已发送」必须拆成**三条腿**。原来只有一句「已发送 N 位」，
                   而"只写了站内铃铛（这人没填邮箱）"也被算进去 —— 2026-10-28 用户
                   看着「已发送 1 位」，一封邮件都没收到，就是被这句糊住的。 -->
              <template v-if="sendTally.mail">
                <div>
                  <b>邮件已交寄 {{ sendTally.mail }} 位</b>
                  <span class="tk-dim">（发件服务器已收下 —— 进不进收件箱还取决于对方地址对不对、
                    是否被判成垃圾邮件）</span>
                </div>
                <div v-for="r in sendOut.results.filter(x => x.ok && channelOf(x) !== 'inbox')"
                     :key="'m' + r.who" class="tk-dim">· {{ r.who }}</div>
              </template>
              <template v-if="sendTally.inbox">
                <div>
                  <b>仅站内通知 {{ sendTally.inbox }} 位</b>
                  <span class="tk-dim">（这些人没填邮箱，只会出现在铃铛里 —— 没有邮件）</span>
                </div>
                <div v-for="r in sendOut.results.filter(x => x.ok && channelOf(x) === 'inbox')"
                     :key="'i' + r.who" class="tk-dim">· {{ r.who }}</div>
              </template>
              <template v-if="sendTally.failed">
                <div>
                  <b>{{ sendTally.failed }} 位没发出去</b>：
                  <span v-for="r in sendOut.results.filter(x => !x.ok)" :key="'f' + r.who">
                    {{ r.who }}（{{ r.reason }}）
                  </span>
                </div>
                <!-- 配 SMTP 要离开这一屏（门户是另一套 SPA）⇒ 新标签页打开，
                     原来的回执与「发送」按钮都还在。回来直接再点一次即可，
                     ⛔ 不用重新生成报告。 -->
                <div v-if="smtpInSendOut" class="rpt-smtp-fix">
                  <a class="rpt-link" :href="SMTP_CONSOLE_URL" target="_blank" rel="noopener"
                     @click="draftSave()">去配置邮件 ↗</a>
                  <span class="tk-dim">（新标签页打开；填过的绑定 / 收件人已自动存成本机草稿，
                    配好回来再点一次「发送」即可，不用重新生成。）</span>
                </div>
              </template>
            </div>
          </template>
          <div v-else><b>没有生成成功</b>：{{ genOut.error || '服务端没有给出原因' }}</div>
        </div>
</template>

<script setup>
/* 「生成回执」—— 从 `ReportsView.vue` 拆出来的**第十块**（拆壳，2026-11-07）。
 * 它画的是「先试一次」跑完之后的整段结果：成败、产物下载、缺数据、图表/区间/叙述的
 * 四类说明、以及「这份还没发给收件人」那一组（含 SMTP 未配的指路与三腿发送回执）。
 *
 * 🔴 搬的是**画**：`genOut` / `sendOut` / `sendTally` / `smtpInSendOut` / `mailState`
 * 全在父屏算好传进来 —— 这里不重新推导发送渠道、不自己拼文件 URL。
 * ⚠️ 三个方法做成同名薄壳（`openAuditById` / `sendNow` / `draftSave`）：结构检查按
 * 表达式字面找 `@click="sendNow"` 这类绑定，⛔ 别内联成 `$emit('x')`。
 *
 * 🔴 `app.reportRunFileUrl` 与 `app.activeTab` 两处**保留原本的表达式字面**
 * （`reports_struct_check.js` 逐字比对 `app.reportRunFileUrl(genOut.run_id)` 与
 * `app.activeTab = 'files'`）—— 别为了"纯 props"把它们改成 `fileUrl` 之类：
 * 那种改法会让两条判据静默失效。
 * ⚠️ `channelOf` 与 `SMTP_CONSOLE_URL` 与父屏**共用** `lib/report-text.js` 那一份。
 */
import { useAppStore } from '../stores/app.js'
import { channelOf, SMTP_CONSOLE_URL } from '../lib/report-text.js'

const app = useAppStore()

const props = defineProps({
  /** 生成回执原文。🔴 `ok=false` 也是 HTTP 200 ⇒ 成败**只看这个字段**（见模板）。 */
  genOut: { type: Object, required: true },
  /** 发送回执（可能是 `null` = 还没发过）。 */
  sendOut: { type: Object, default: null },
  /** 三条腿的人数（父屏算好 —— 口径只许一份，见 `sendTally` 那段）。 */
  sendTally: { type: Object, default: () => ({ mail: 0, inbox: 0, failed: 0 }) },
  /** 发送失败的原因里提到了 SMTP ⇒ 在回执里给「去配置」的入口。 */
  smtpInSendOut: { type: Boolean, default: false },
  /** 收件人个数（父屏 `recipientsParsed().length`）。 */
  recipientsCount: { type: Number, default: 0 },
  /** `'loading' | 'ready' | 'missing' | 'unknown'` —— 四态是刻意的。 */
  mailState: { type: String, default: 'loading' },
  mailReason: { type: String, default: '' },
  sending: { type: Boolean, default: false },
  canPlan: { type: Boolean, default: false },
})

const emit = defineEmits(['audit', 'send', 'save-draft'])

function openAuditById(id) { emit('audit', id) }
function sendNow() { emit('send') }
function draftSave() { emit('save-draft') }
</script>
