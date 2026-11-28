<template>
  <!-- ④ 周期与收件人（2026-10-31 用户：「运行设置放在这四块的最下方比较好」）——
       只有管理员填：计划会在后台以**创建者身份**长期反复取数。 -->
  <section data-g="sched" class="rpt-group" :class="{ flash: flashKey === 'sched' }">
    <button type="button" class="rpt-ghead" :aria-expanded="schedOpen"
            @click="toggleGroup('sched')">
      <span class="rpt-gicon gi-sched" :class="schedState" aria-hidden="true" v-html="Icons.history"></span>
      <span class="rpt-gtitle">运行设置</span>
      <span class="rpt-gsum" :class="schedState">{{ schedFreqText }} · {{ recipientCount }} 位收件人</span>
      <span class="rpt-gchev" aria-hidden="true">▾</span>
    </button>
    <div v-show="schedOpen" class="rpt-gbody">
      <p class="rpt-gdesc">周期决定它什么时候自动出；收件人收到一张会话卡片，产物同时归档到「文件」屏。</p>
      <!-- 🆕 第十轮（2026-10-31，用户按原型 `docs/报告模块配置页优化原型/config.jsx` 点单）：
           从「四行汇总卡」改成**一张名称行 + 三张平铺小卡**（周期 / 收件人 / 呈现与提醒）。
           原型里「周期与收件人」本来就是一段连续的内容；四行折叠在这块是反的 ——
           整组只有 6 个字段、每项一眼能看完，折起来等于"点两下才看到同一个数"。
           🔴 真值仍然只有一份：周期与时刻都写 `form.cron` 那个 5 段串，芯片与下拉
           只是它的两种**视图**（点芯片 = 改写 cron，⛔ 别另存一份 period/time 当真值，
           那会让"保存时到底发了什么"多出一个来源）。
           ⚠️ 控件 id（`rpt-name/cron/rcpt/visual/cover/notify`）原样保留：
           校验、右栏定位、结构断言认的都是它们，换 id = 静默断线。 -->
      <div class="rpt-form rpt-sname">
        <label for="rpt-name">计划名称</label>
        <input id="rpt-name" v-model="form.name" class="rpt-in"
               placeholder="这份计划在列表里叫什么；留空 = 用模板名" />
      </div>

      <!-- ① 周期：芯片 + 时刻 + 下次运行（原型 `.period-row` / `.nextrun`） -->
      <div class="rpt-scard" :class="{ flash: jumpRow === 'cron' }">
        <div class="rpt-sechead">
          <span class="rpt-secicon" aria-hidden="true" v-html="Icons.history"></span>
          <span class="rpt-sectitle">周期</span>
          <span class="rpt-secmeta">{{ schedFreqText }}</span>
        </div>
        <div class="rpt-period-row">
          <button v-for="p in schedPeriods" :key="p.key" type="button"
                  class="rpt-pchip" :class="{ on: schedPeriod === p.key }"
                  :aria-pressed="schedPeriod === p.key" @click="pickPeriod(p.key)">{{ p.label }}</button>
          <!-- 🔴 自定义周期时时刻不由这个下拉决定（cron 是手写的）⇒ 必须禁用，
               ⛔ 留着可点会让人以为改它能生效。 -->
          <select class="rpt-timepick" :value="schedTime" :disabled="schedPeriod === 'custom'"
                  aria-label="运行时刻" @change="pickTime($event.target.value)">
            <option v-if="!schedTime" value="">时刻写在 cron 里</option>
            <option v-for="t in schedTimeOptions" :key="t" :value="t">{{ t }}</option>
          </select>
        </div>
        <div class="rpt-nextrun">
          <span class="rpt-nextrun-lbl">下次运行</span>
          <b>{{ schedNextText }}</b>
          <span class="rpt-nextrun-note">产物落入「文件」屏</span>
        </div>
        <div class="rpt-form">
          <label for="rpt-cron">执行周期</label>
          <input id="rpt-cron" ref="cronEl" v-model="form.cron" class="rpt-in"
                 placeholder="5 段 cron，例如 0 8 * * 1（每周一 08:00）" />
          <span></span>
          <span class="rpt-hint">{{ schedCronHint }}</span>
        </div>
      </div>

      <!-- 🆕 批 3d（用户 2026-11-04）：「一个是运行的时间周期，一个是统计数据的周期，
           还是需要区分开吧」⇒ 统计区间**单独一张卡**。
           周期回答「什么时候跑」，这张回答「取哪一段数」；塞在同一张卡里最容易被
           读成一个设置的两个字段 —— 配成"每周跑、却取上月数据"而屏上完全正常。 -->
      <div class="rpt-scard">
        <div class="rpt-sechead">
          <span class="rpt-secicon" aria-hidden="true" v-html="Icons.calendar"></span>
          <span class="rpt-sectitle">统计区间</span>
          <span class="rpt-secmeta">{{ planRangeText }}</span>
        </div>
        <div class="rpt-form">
          <label for="rpt-rstart">起止日期</label>
          <div class="rpt-wiz-row">
            <input id="rpt-rstart" v-model="form.range_start" type="date" class="rpt-in"
                   aria-label="统计起点" />
            <span class="tk-dim">~</span>
            <input id="rpt-rend" v-model="form.range_end" type="date" class="rpt-in"
                   aria-label="统计终点" />
            <button type="button" class="tk-btn"
                    :disabled="!form.range_start && !form.range_end"
                    @click="clearPlanRange">清空</button>
          </div>
          <span></span>
          <span class="rpt-hint">留空 = 每次按上面的运行周期自动推（如每周取上一整周）；
            填了就每期都取这一段，文档里的期次也写这一段。只有声明了时间列的指标会按它取数。
            与右栏「本次试跑区间」是同一对日期 —— 在那里填了又保存，这里就变成每期都取这一段。</span>
          <span v-if="planRangeErr" class="rpt-gaps">{{ planRangeErr }}</span>
        </div>
      </div>

      <!-- ② 收件人（原型 `.recips` + `.channel-note`） -->
      <div class="rpt-scard" :class="{ flash: jumpRow === 'rcpt' }">
        <div class="rpt-sechead">
          <span class="rpt-secicon" aria-hidden="true" v-html="Icons.user"></span>
          <span class="rpt-sectitle">收件人</span>
          <span class="rpt-secmeta">{{ recipientCount ? recipientCount + ' 位' : '只发给自己' }}</span>
        </div>
        <!-- 🆕 7c「多选 chip」：填过的每个人一颗，点 × 摘掉。
             🔴 真值仍然只有一份 —— `form.recipients` 那个逗号串（保存路径不变）；
             `rcptDraft` 只是"正在打的这一段"。⛔ 别新开一个数组当真值，
             那会让"保存时到底发了什么"多出一个来源。 -->
        <div class="rpt-chips" id="rpt-rcpt">
          <span v-for="who in recipientsParsed()" :key="who" class="rpt-chip">
            {{ who }}<button type="button" class="rpt-chip-x"
                            :title="'移除 ' + who" :aria-label="'移除 ' + who"
                            @click="removeRecipient(who)">×</button>
          </span>
          <input v-model="rcptDraft" class="rpt-chip-in"
                 placeholder="用户名或邮箱，回车添加；留空 = 只发给自己"
                 aria-label="添加收件人"
                 @keydown="onRecipientKey" @blur="addRecipients()" />
        </div>
        <div class="rpt-channel-note">
          <span class="rpt-channel-lbl">渠道</span>
          <span class="rpt-ch">会话卡片</span>
          <span class="rpt-ch">文件屏</span>
          <span class="rpt-hint">本空间用户名或邮箱</span>
        </div>
      </div>

      <!-- ③ 呈现与提醒 -->
      <div class="rpt-scard">
        <div class="rpt-sechead">
          <span class="rpt-secicon" aria-hidden="true" v-html="Icons.report"></span>
          <span class="rpt-sectitle">呈现与提醒</span>
          <span class="rpt-secmeta">{{ schedLook }}</span>
        </div>
        <div class="rpt-form">
          <label for="rpt-visual">视觉风格</label>
          <select id="rpt-visual" v-model="form.visual" class="rpt-in">
            <option value="">跟随模板（默认）</option>
            <option v-for="t in themes" :key="t.name" :value="t.name">{{ t.label }}</option>
          </select>
          <span></span>
          <span class="rpt-hint">留空 = 跟随模板（只改颜色，不改版式）</span>

          <label for="rpt-cover">封面与页码</label>
          <select id="rpt-cover" v-model="form.cover" class="rpt-in">
            <option value="">跟随模板（默认）</option>
            <option value="1">加封面页 + 页眉页脚页码</option>
            <option value="0">不加封面</option>
          </select>
          <span></span>
          <span class="rpt-hint">只对 <b>docx</b> / <b>pdf</b> 生效</span>

          <label for="rpt-format">导出格式</label>
          <select id="rpt-format" v-model="form.format" class="rpt-in">
            <option value="">跟随模板（默认）</option>
            <option v-for="f in expFormats" :key="f.key" :value="f.key">
              {{ f.label }}
            </option>
          </select>
          <span></span>
          <span class="rpt-hint">每期送达的文件格式 · 非 Word / PDF 只走通用版式、没有封面</span>

          <label for="rpt-notify">失败时通知</label>
          <!-- 🆕 批 C②：收件人常常不是创建者 ⇒ 计划悄悄失败时只有创建者该知道
               却永远收不到。这条只写**站内铃铛**（不发信、不花钱）。 -->
          <label class="rpt-check">
            <input id="rpt-notify" type="checkbox" v-model="form.notify_on_failure" />
            <span>取数失败或有槽位缺数据时，给<b>创建者</b>发一条站内提醒</span>
          </label>
          <span></span>
          <span class="rpt-hint">默认开 · 只发站内、不额外发信 · 创建者已在收件人里时不重复发</span>
        </div>
      </div>
      <details class="rpt-note">
        <summary>说明</summary>
        <p>保存时会校验「接下来 7 天里至少触发一次」—— 写得出语法但永不触发的组合会被拦下。
           填错了不会立刻发信，保存计划后才会。邮箱收件人只发邮件，没有站内通知。</p>
      </details>
    </div>
  </section>
</template>

<script setup>
/* 「运行设置」—— 从 `ReportsView.vue` 拆出来的**第十二块**（拆壳，2026-11-07）。
 * 它画的是右栏 ④ 组：计划名称 / 四张平铺卡（周期 / 统计区间 / 收件人 / 呈现与提醒）/ 说明。
 *
 * 🔴 **`form` 整个对象传进来、子件直接写它的字段**：这组控件全是 `v-model="form.xxx"`
 * （名称 / cron / 统计区间 / 视觉 / 封面 / 格式 / 失败通知），而 `form` 是整屏
 * 「唯一真值」，三处重建（草稿 / 换模板 / 打开计划）都在父屏 —— 拆成十来个
 * `defineModel` 只会让"哪个键属于 ④"变成第二份清单。⚠️ 只改字段，⛔ 别整个替换 `form`。
 * ⚠️ `rcptDraft` 例外：它**不是真值**（真值永远是 `form.recipients`），走 `v-model:rcpt-draft`。
 *
 * ⚠️ 状态与派生全在父屏算好传进来（`schedState` / `schedFreqText` / `schedNextText` /
 * `schedCronHint` / `schedPeriod` / `schedTime` / `schedTimeOptions` / `schedLook` /
 * `planRangeText` / `planRangeErr` / `recipientCount`）—— `schedPeriod` 是从 `form.cron`
 * 反解的**唯一**口径，⛔ 子件别自己再解析一遍。
 * ⚠️ `SCHED_PERIODS` / `EXP_FORMATS` 在子件叫 `schedPeriods` / `expFormats`（prop）；
 * 父屏那两个 `const` 名字不变 —— `reports_struct_check.js` 按它们抠清单。
 *
 * 🔴 `cronEl` 随模板搬过来了：`pickPeriod('custom')` 只把光标放进 cron 输入框
 * （⛔ 不改写 cron，改写会抹掉用户手写的表达式）—— 这一半必须在**持有那个输入框**的
 * 子件里做；写 `form.cron` 那一半仍归父屏（`pick-period` 事件）。
 * ⚠️ 七个动作走同名薄壳（`toggleGroup` / `pickPeriod` / `pickTime` / `clearPlanRange` /
 * `removeRecipient` / `addRecipients` / `onRecipientKey`）：结构检查按表达式字面找
 * `pickPeriod(p.key)` / `pickTime($event.target.value)` 这类绑定，⛔ 别内联成 `$emit('x')`。
 */
import { ref, nextTick } from 'vue'
import { Icons } from '../components/icons.js'

const props = defineProps({
  /** 计划表单**唯一真值**（父屏 `form`）。⚠️ 只改字段，⛔ 别整个替换。 */
  form: { type: Object, required: true },
  /** 折叠态（父屏 `openGroups.sched`）。 */
  schedOpen: { type: Boolean, default: false },
  /** 从右栏点「运行周期 / 收件人」时点亮的那张卡（`'cron' | 'rcpt' | ''`）。 */
  jumpRow: { type: String, default: '' },
  /** 从右栏点「运行设置」组时整组闪一下（`'sched' | ''`）。 */
  flashKey: { type: String, default: '' },
  /** 组序号点与摘要药丸的状态（`'done' | 'warn' | 'idle'`）。 */
  schedState: { type: String, default: 'idle' },
  /** 「每日 08:00」/自定义时的 cron 原文 /「未设周期」。 */
  schedFreqText: { type: String, default: '' },
  /** 「下次运行」：只有编辑态且 cron 没改过才敢用服务端算好的值。 */
  schedNextText: { type: String, default: '' },
  /** cron 输入框下面那行提示。 */
  schedCronHint: { type: String, default: '' },
  /** 从 `form.cron` 反解出的周期档（`daily|weekly|monthly|custom`）。 */
  schedPeriod: { type: String, default: 'custom' },
  /** 从 `form.cron` 反解出的时刻（`HH:MM`，认不出就是空串）。 */
  schedTime: { type: String, default: '' },
  /** 时刻下拉的选项 = 预置三档 ∪ 当前 cron 里的那个时刻。 */
  schedTimeOptions: { type: Array, default: () => [] },
  /** 第四张卡的摘要（视觉 / 封面 / 失败通知）。 */
  schedLook: { type: String, default: '' },
  /** 统计区间卡右上角那句（三态：按周期推 / 区间 / 不完整）。 */
  planRangeText: { type: String, default: '' },
  /** 统计区间不合法的那一句（空串 = 合法或没填）。 */
  planRangeErr: { type: String, default: '' },
  /** 收件人个数（`form.recipients` 那个逗号串的投影）。 */
  recipientCount: { type: Number, default: 0 },
  /** 周期芯片的那四档（父屏 `const SCHED_PERIODS`）。 */
  schedPeriods: { type: Array, default: () => [] },
  /** 导出格式下拉（父屏 `const EXP_FORMATS`）。 */
  expFormats: { type: Array, default: () => [] },
  /** 视觉风格清单（父屏 `themes`）。 */
  themes: { type: Array, default: () => [] },
  /** 当前收件人（父屏 `recipientsParsed()`，与发送/回执共用一份解析）。 */
  recipientsParsed: { type: Function, required: true },
})

/** 🔴 真值永远是 `form.recipients`；这一份只是"正在打的那一段"。 */
const rcptDraft = defineModel('rcptDraft', { type: String, default: '' })

const emit = defineEmits([
  'toggle-group', 'pick-period', 'pick-time', 'clear-range',
  'remove-recipient', 'add-recipients', 'recipient-key',
])

/** `pickPeriod('custom')` 只要光标进框 —— 那个输入框在本文件里。 */
const cronEl = ref(null)

function toggleGroup(k) { emit('toggle-group', k) }
function pickPeriod(key) {
  if (key === 'custom') {
    nextTick(() => {
      const el = cronEl.value
      if (el && typeof el.focus === 'function') el.focus()
    })
  }
  emit('pick-period', key)
}
function pickTime(v) { emit('pick-time', v) }
function clearPlanRange() { emit('clear-range') }
function removeRecipient(who) { emit('remove-recipient', who) }
function addRecipients() { emit('add-recipients') }
function onRecipientKey(e) { emit('recipient-key', e) }
</script>
