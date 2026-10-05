<template>
  <div class="stats-view">
    <h2>统计</h2>
    <p>
      窗口内<strong>全平台</strong>的执行情况 —— 做不完的比例、分桶原因、工具失败率。
      <span class="stv-dim">用来回答「要不要给智能调度做任务地基」这类问题：先有数字，再谈架构。</span>
    </p>

    <!-- 🔴 这一条**必须显眼**，它防的是最容易发生的一种误读：把这里的数字当成
         "我这个空间的用量"。端点刻意**不取调用者自己的租户**（`admin/agent_routes.py`
         的 docstring 写了理由），所以界面必须把这件事说出来 —— 否则超管看自己的空间
         只跑了 3 次，界面却报 4000，第一反应是"数据错了"。 -->
    <div class="stv-scope">
      <span v-html="Icons.shield" class="stv-scope-ico"></span>
      <div>
        <b>这是全平台口径</b> —— 跨所有空间的汇总，<b>不是</b>你当前所在空间的用量。
        <span class="stv-dim">仅超管可见（服务端按超管判定，非超管打开本屏会读到 403）。</span>
      </div>
    </div>

    <div class="stv-bar">
      <label class="stv-lab">回看窗口</label>
      <select class="stv-sel" :value="days" @change="changeDays($event)">
        <option v-for="d in DAYS" :key="d.value" :value="d.value">{{ d.label }}</option>
      </select>
      <button class="tk-btn" :disabled="state === 'loading'" @click="load()">
        <span v-html="Icons.refresh"></span> 刷新
      </button>
      <span v-if="since" class="stv-dim">自 {{ since }} 起</span>
      <span v-if="msg" class="tk-note err" style="margin:0 0 0 auto">{{ msg }}</span>
    </div>

    <!-- 🔴 三态：**别让「还没读到」渲染成「一条都没有」**。本屏尤其致命 ——
         统计面上一排 `0` 与"真的没有失败"长得一模一样，而它正是用来判断
         "问题严不严重"的数字。 -->
    <div v-if="state === 'loading'" class="empty-fill" style="padding:40px 0;">
      <span class="tk-spin" style="width:14px;height:14px"></span>
      <div style="margin-top:10px">正在统计…</div>
    </div>

    <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>读取失败</b><br>{{ msg }}</div>
    </div>

    <template v-else-if="data">
      <!-- 🔴 窗口内一行都没有时**不画卡片**：一整屏 `0` 会被读成"系统很健康"，
           而真相是"这个窗口里没有数据"。两者处置方向完全相反。 -->
      <div v-if="!turns" class="empty-fill">
        <div class="eh">这个窗口内没有执行记录</div>
        <div class="es">把窗口调大一点再看 —— 这一屏的 `0` 只代表"这段时间没人用过"，不代表"没有问题"。</div>
      </div>

      <template v-else>
        <!-- 采样被截断时必须先说，否则下面所有比例都是**子集**上的比例 -->
        <div v-if="cov.truncated" class="chat-banner warn" style="margin:0 0 12px;">
          <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
          <div><b>采样被截断</b><br>
            窗口内轮次超过 {{ cov.row_cap }} 行上限，下面的数字只统计了被取到的那部分
            ⇒ <b>比例可用，绝对量偏小</b>。</div>
        </div>

        <!-- 🆕 2026-10-05：四张卡各挂一枚图标。⚠️ 选形**渲出来看过**（13px 真实尺寸，
             不是纸面推形）——`restart` 与 `chart` 都在那个尺寸下与同屏已有的 `refresh`
             / 侧栏的 `activity` 撞形，两枚都落选，见 `icons.js` 那段的记录。
             ⚠️ 复用本模块**已有**的键（`alert` / `history` / `tool`）而不是新拷一颗
             同义字形 —— 同一个意思在本模块只该有一颗。 -->
        <div class="stv-grid">
          <div class="stv-card">
            <div class="stv-k"><span class="stv-k-ico" v-html="Icons.alert"></span>做不完</div>
            <div class="stv-v" :class="{ warn: totals.unfinished > 0 }">
              {{ totals.unfinished }} <span class="stv-u">/ {{ totals.turns }}</span>
            </div>
            <div class="stv-sub">占 {{ pct(totals.unfinished_ratio, totals.turns) }}</div>
          </div>
          <div class="stv-card">
            <div class="stv-k"><span class="stv-k-ico" v-html="Icons.statistics"></span>平均轮次</div>
            <div class="stv-v">{{ num(totals.avg_iters) }}</div>
            <div class="stv-sub">窗口内平均</div>
          </div>
          <div class="stv-card">
            <div class="stv-k"><span class="stv-k-ico" v-html="Icons.history"></span>平均耗时</div>
            <div class="stv-v">{{ dur(totals.avg_elapsed_ms) }}</div>
            <div class="stv-sub">窗口内平均</div>
          </div>
          <div class="stv-card">
            <div class="stv-k"><span class="stv-k-ico" v-html="Icons.tool"></span>工具失败</div>
            <div class="stv-v" :class="{ warn: t.failed > 0 }">{{ t.failed }} <span class="stv-u">/ {{ t.calls }}</span></div>
            <div class="stv-sub">占 {{ pct(t.fail_ratio, t.calls) }}</div>
          </div>
        </div>

        <!-- 🆕 2026-10-05：四节各成一块（用户：「布局稍微有点乱」）。⚠️ 每节的图标
             与 KPI 卡那四枚**不重复**，且都在 13px 下与同屏其它字形分得开。 -->
        <section class="stv-sec">
        <h3 class="stv-h"><span class="stv-h-ico" v-html="Icons.filter"></span>为什么做不完（分桶）</h3>
        <p class="stv-note">
          判据是<strong>轮次里那句原文</strong>，不是数值推导 —— 触顶与"最后一轮模型失败"
          都可能让轮次等于上限，光看数字分不出来。
        </p>
        <div class="stv-rows">
          <div v-for="b in bucketRows" :key="b.key" class="stv-row" :class="{ zero: !b.count, warn: b.key === 'other' && b.count > 0 }">
            <span class="stv-row-k">{{ b.label }}</span>
            <span class="stv-row-v">{{ b.count }}</span>
          </div>
        </div>

        <!-- 🔴 兜底桶非空**必报**：它非零只说明一件事 —— 服务端多了一个失败分支，
             而前端这张表/服务端那张分桶表没跟上。⛔ 不许静默并进"其它"。 -->
        <div v-if="otherCount" class="chat-banner warn" style="margin:12px 0 0;">
          <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
          <div><b>有 {{ otherCount }} 条没能归类</b><br>
            说明服务端多了一个失败说法，而分桶表没跟上。看下面的原文明细定位是哪一条。</div>
        </div>

        <!-- ⚠️ 原文明细**跟着分桶那一节走**（上面那句"看下面的原文明细"指的就是它）⇒
             它在这张卡**里面**。⛔ 别为了"卡片整齐"把它提成独立一块：那样引路的那句话
             与被引的东西隔着一层卡片边界，读的人要在两块之间找。 -->
        <div class="stv-raw" v-if="reasons.length">
          <div class="stv-raw-t">原文明细（{{ reasons.length }} 种说法）</div>
          <div v-for="r in reasons" :key="r.text" class="stv-raw-row">
            <span class="stv-raw-c">{{ r.count }}</span>
            <span class="stv-raw-x">{{ r.text }}</span>
          </div>
        </div>
        </section>

        <section class="stv-sec">
        <h3 class="stv-h"><span class="stv-h-ico" v-html="Icons.crosshair"></span>覆盖率（这份统计盖住了多少）</h3>
        <p class="stv-note">
          <strong>0 不等于"没问题"，也可能等于"判不了"</strong> —— 所以判不了的行数一律并列报出来。
        </p>
        <div class="stv-rows">
          <div class="stv-row"><span class="stv-row-k">窗口内轮次</span><span class="stv-row-v">{{ cov.turns }}</span></div>
          <div class="stv-row" :class="{ warn: traceGap > 0 }">
            <span class="stv-row-k">其中有轨迹</span><span class="stv-row-v">{{ cov.turns_with_trace }}<span v-if="traceGap > 0" class="stv-gap">（{{ traceGap }} 条没有）</span></span>
          </div>
          <div class="stv-row" :class="{ warn: iterGap > 0 }">
            <span class="stv-row-k">其中有轮号</span><span class="stv-row-v">{{ cov.turns_with_iter }}<span v-if="iterGap > 0" class="stv-gap">（{{ iterGap }} 条没有）</span></span>
          </div>
        </div>
        <p v-if="iterGap > 0" class="stv-note">
          <strong>跨轮 / 分组口径只覆盖有轮号的那 {{ cov.turns_with_iter }} 条</strong> ——
          轮号是后加的列，在此之前落库的历史行没有它 ⇒ 上面对应数字<strong>偏小</strong>，
          别读成"最近变好了"。
        </p>
        </section>

        <section class="stv-sec">
        <h3 class="stv-h"><span class="stv-h-ico" v-html="Icons.sync"></span>失败之后换招了吗</h3>
        <p class="stv-note">
          分母是<strong>有下一笔</strong>的失败次数；"这一轮就此结束"的失败没得换，单独列。
        </p>
        <div class="stv-rows">
          <div class="stv-row"><span class="stv-row-k">有下一笔（可换招）</span><span class="stv-row-v">{{ af.pairs }}</span></div>
          <div class="stv-row"><span class="stv-row-k">换招后成功</span><span class="stv-row-v">{{ af.next_ok }} <span class="stv-gap">占 {{ pct(af.next_ok_ratio, af.pairs) }}</span></span></div>
          <div class="stv-row"><span class="stv-row-k">换招后还是失败</span><span class="stv-row-v">{{ af.next_fail }}</span></div>
          <div class="stv-row"><span class="stv-row-k">这一轮就此结束</span><span class="stv-row-v">{{ af.turn_ended }}</span></div>
          <div class="stv-row"><span class="stv-row-k">其中最后没做完</span><span class="stv-row-v">{{ af.turn_ended_unfinished }}</span></div>
        </div>
        </section>

        <section class="stv-sec">
        <h3 class="stv-h"><span class="stv-h-ico" v-html="Icons.building"></span>按空间</h3>
        <div class="stv-rows">
          <div class="stv-row stv-row-head">
            <span class="stv-row-k">空间</span>
            <span class="stv-row-m">轮次</span>
            <span class="stv-row-m">做不完</span>
          </div>
          <div v-for="p in perTenant" :key="p.tenant_id || '(空)'" class="stv-row">
            <span class="stv-row-k">{{ p.tenant_id || '（无空间）' }}</span>
            <span class="stv-row-m">{{ p.turns }}</span>
            <span class="stv-row-m" :class="{ warn: p.unfinished > 0 }">{{ p.unfinished }}</span>
          </div>
        </div>
        </section>

        <!-- 交叉校验与口径说明**照抄服务端**，⛔ 不在前端自己解释一遍：
             口径的唯一真值是 `agent/stats.py`，前端复述一遍就是第二份真值。 -->
        <details class="stv-more">
          <summary>口径与交叉校验（服务端原文）</summary>
          <p>{{ data.note }}</p>
          <div class="stv-rows">
            <div class="stv-row"><span class="stv-row-k">触顶（按每行落库的上限）</span><span class="stv-row-v">{{ cc.iters_exhausted }}<span class="stv-gap">判不了 {{ cc.iters_unknown }}</span></span></div>
            <div class="stv-row"><span class="stv-row-k">超时（按每行落库的预算）</span><span class="stv-row-v">{{ cc.timeout }}<span class="stv-gap">判不了 {{ cc.timeout_unknown }}</span></span></div>
            <div class="stv-row"><span class="stv-row-k">此刻配置的总预算</span><span class="stv-row-v">{{ cc.total_timeout_ms_configured }} ms<span class="stv-gap">仅参照，不解释超时</span></span></div>
          </div>
          <p>{{ cc.note }}</p>
        </details>
      </template>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { num, pct, dur } from '../lib/statfmt.js'

const app = useAppStore()

/*: 窗口选项。默认 30 与服务端 `stats.DEFAULT_WINDOW_DAYS` 一致 —— 前端不传 `days`
   时拿到的是哪个窗口，界面上必须显示成哪个，否则下拉与数字对不上。 */
const DAYS = [
  { value: 7, label: '最近 7 天' },
  { value: 30, label: '最近 30 天' },
  { value: 90, label: '最近 90 天' },
]

/*: 分桶的**显示名**。键名逐字抄服务端 `agent/stats.py::_REASON_BUCKETS` 的桶名 ——
   前端不自己定义桶，只把服务端的桶翻译成人话。多了/少了在界面上会显示成兜底桶。 */
const BUCKET_LABELS = {
  llm_error: '模型调用失败',
  iters_exhausted: '达到轮次上限',
  timeout: '处理超时',
  empty_answer: '模型没有返回内容',
  await_unknown: '等待的采集没有结果',
  other: '未归类（分桶表没跟上）',
}

const days = ref(30)
const data = ref(null)
const state = ref('loading')
const msg = ref('')

/* 三个显示口径在 `lib/statfmt.js`（⛔ 别搬回这里）—— 搬回来就没有**执行**判据了：
   `checks/agentstats_struct_check.js` 要**真的调** `pct(v, denom)` 才能钉住
   "分母为 0 时说 `—` 而不是 `0%`"这件事，读源码文本钉不住行为。
   🔴 `pct` 的第二个参数是**分母**，⛔ 不许省：服务端在没有样本时给的是 `0.0`。 */

/* 缺字段一律回落成**空对象/0**：服务端的键都在，但这里是"读不到的屏"，
   一次键名拼错就整屏白 —— 与 `TasksView` 同一条纪律。 */
const cov = computed(() => (data.value && data.value.coverage) || {})
const totals = computed(() => (data.value && data.value.totals) || {})
const t = computed(() => (data.value && data.value.tools) || {})
const af = computed(() => t.value.after_failure || {})
const cc = computed(() => (data.value && data.value.cross_check) || {})
const reasons = computed(() => (data.value && data.value.unfinished_reasons) || [])
const perTenant = computed(() => (data.value && data.value.per_tenant) || [])
const since = computed(() => (data.value && data.value.window && data.value.window.since) || '')
const turns = computed(() => Number(totals.value.turns || 0))

/* 分桶按服务端给的**固定顺序**摆（不按数值排序）：顺序稳定才看得出"哪一桶动了"。 */
const bucketRows = computed(() => {
  const b = (data.value && data.value.buckets) || {}
  return Object.keys(BUCKET_LABELS).map(k => ({ key: k, label: BUCKET_LABELS[k], count: Number(b[k] || 0) }))
})
const otherCount = computed(() => Number(((data.value && data.value.buckets) || {}).other || 0))
const traceGap = computed(() => Math.max(0, Number(cov.value.turns || 0) - Number(cov.value.turns_with_trace || 0)))
const iterGap = computed(() => Math.max(0, Number(cov.value.turns || 0) - Number(cov.value.turns_with_iter || 0)))

async function load() {
  state.value = 'loading'
  msg.value = ''
  try {
    data.value = await app.agentStats(days.value)
    state.value = 'ok'
  } catch (e) {
    state.value = 'error'
    msg.value = (e && e.message) || '加载失败'
  }
}

function changeDays(ev) {
  days.value = Number(ev.target.value)
  load()
}

onMounted(load)
</script>
