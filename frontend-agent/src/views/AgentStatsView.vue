<template>
  <div class="stats-view">
    <h2 class="page-title">统计</h2>
    <p class="page-intro">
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

    <!-- 🔴 P1-7：刷新失败时屏上仍是**旧数字** —— 必须在数字上方说清楚。
         ⛔ 不能只靠工具条末尾那行 `msg`：那些数字看起来与刚读回来的一模一样。 -->
    <div v-if="stale" class="tk-note err" style="margin:10px 0 0">
      ⚠️ 这次没读到新数据 —— 屏上是<b>{{ since || '上次' }}</b>那一份的读数，
      <b>不是最新的</b>。别拿它回答"现在怎么样"；改窗口或点刷新重试。
    </div>

    <div class="stv-bar">
      <label class="stv-lab">回看窗口</label>
      <select class="stv-sel" :value="days" @change="changeDays($event)">
        <option v-for="d in DAYS" :key="d.value" :value="d.value">{{ d.label }}</option>
      </select>
      <button class="tk-btn" :disabled="state === 'loading' || refreshing" @click="load()">
        <span v-html="Icons.refresh"></span> 刷新
      </button>
      <!-- 刷新期间**只在这里转**，⛔ 不换整屏（理由见下面 `load()` 那段注释）。 -->
      <span v-if="refreshing" class="tk-spin" style="width:12px;height:12px"></span>
      <span v-if="since" class="stv-dim">自 {{ since }} 起</span>
      <!-- 🔴 改了窗口但这次没读上时，下拉与屏上数字**不是同一件事** —— 说出来。 -->
      <span v-if="windowMismatch" class="stv-dim">屏上仍是「{{ shownLabel }}」的读数</span>
      <span v-if="msg" class="tk-note err" style="margin:0 0 0 auto">{{ msg }}</span>
    </div>

    <!-- 🔴 三态：**别让「还没读到」渲染成「一条都没有」**。本屏尤其致命 ——
         统计面上一排 `0` 与"真的没有失败"长得一模一样，而它正是用来判断
         "问题严不严重"的数字。 -->
    <div v-if="state === 'loading'" class="empty-fill">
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
        <div class="empty-ico" v-html="Icons.statistics"></div>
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
        <h3 class="stv-h"><span class="stv-h-ico" v-html="Icons.nodes"></span>未完成归因</h3>
        <p class="stv-note">
          判据是<strong>轮次里那句原文</strong>，不是数值推导 —— 触顶与"最后一轮模型失败"
          都可能让轮次等于上限，光看数字分不出来。
        </p>
        <div class="stv-rows">
          <details v-for="b in bucketRows" :key="b.key" class="stv-bw" :class="{ zero: !b.count, warn: b.key === 'other' && b.count > 0 }">
            <summary class="stv-brow">
              <span class="stv-brow-k">{{ b.label }}</span>
              <!-- 🔴 计数为 0 时**整条不画**（`v-if="b.count"`）：一条 0% 的灰道会被读成
                   "有那么一点"，而这一屏最忌的正是「零 / 判不了」与「有量」长得一样。
                   分母为 0 时同样画不出非零值（`bar()` 只负责宽度，不负责判断要不要画）。 -->
              <span class="stv-brow-track" aria-hidden="true"><span v-if="b.count" class="stv-brow-fill" :style="{ width: bar(b.count, unfinishedTotal) }"></span></span>
              <span class="stv-brow-v">{{ b.count }}</span>
            </summary>
            <!-- 🆕 2026-10-21（用户：「原文明细放到图表名称上」）：原文挂到**它自己那一桶**
                 的行上，点开看。
                 ⚠️ 用 `<details>` 而不是 hover：① 自己画的浮层逃不出 `.stv-rows` 的
                 `overflow:hidden` 与 `.stats-view` 的 `overflow-y:auto`；② 这段原文是要复制
                 去 grep `loop.py` 的，气泡里选不中；③ 键盘 / 触屏够不着。
                 🔴 `texts` 按**服务端给的** `r.bucket` 分好组（见 `bucketRows`），
                 ⛔ 前端不按前缀再分一次。 -->
            <div v-if="b.texts.length" class="stv-raw">
              <div v-for="r in b.texts" :key="r.text" class="stv-raw-row">
                <span class="stv-raw-c">{{ r.count }}</span>
                <span class="stv-raw-x">{{ r.text }}</span>
              </div>
            </div>
            <!-- 🔴 展开出来必须**有话说**：空盒子会让人分不清"这一桶是空的"还是"展开坏了"
                 （同 `.stv-tb-none` 那条）。 -->
            <div v-else class="stv-bw-none">这个桶窗口内没有原文。</div>
          </details>
        </div>

        <!-- 🔴 兜底桶非空**必报**：它非零只说明一件事 —— 服务端多了一个失败分支，
             而前端这张表/服务端那张分桶表没跟上。⛔ 不许静默并进"其它"。 -->
        <div v-if="otherCount" class="chat-banner warn" style="margin:12px 0 0;">
          <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
          <div><b>有 {{ otherCount }} 条没能归类</b><br>
            说明服务端多了一个失败说法，而分桶表没跟上。展开上方「未归类（分桶表没跟上）」那一行看原文。</div>
        </div>
        </section>


        <section class="stv-sec">
        <h3 class="stv-h"><span class="stv-h-ico" v-html="Icons.crosshair"></span>覆盖率</h3>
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



        <!-- 🆕 2026-10-21：窗口内连一次工具失败都没有 ⇒ **整节不出现**（不是显示一屏"没有数据"）。
             有失败但全都落在最后一笔 ⇒ 只留**一句**实话，不画条、不列脚注：
             那两项（`pairs` / `turn_ended`）只有一个非零时，条和外框全是形式。 -->
        <section class="stv-sec" v-if="af.pairs || af.turn_ended">
        <h3 class="stv-h"><span class="stv-h-ico" v-html="Icons.sync"></span>失败恢复率</h3>
        <template v-if="af.pairs">
          <p class="stv-note">
            分母是<strong>有下一笔</strong>的失败次数；这一轮就此结束的失败没得恢复，单独列。
          </p>
          <!-- 🔴 这一节天生是一条**二选一**（换招成功 / 仍失败），分母是 `pairs` ——
               原来那五行里只有三行属于这条分母。⇒ 条只画属于它的两段，
               「这一轮就此结束」那两个数**留在条外**：把它们塞进同一条，
               等于把"没得换招"算成"换招失败"，而两者处置方向完全不同。 -->
          <div class="stv-af">
            <div class="stv-af-track" role="img"
                 :aria-label="'有下一笔的失败 ' + af.pairs + ' 次：换招后成功 ' + af.next_ok + ' 次，仍失败 ' + af.next_fail + ' 次'">
              <span class="stv-af-seg ok" :style="{ width: bar(af.next_ok, af.pairs) }"></span>
              <span class="stv-af-seg bad" :style="{ width: bar(af.next_fail, af.pairs) }"></span>
            </div>
            <div class="stv-af-legend">
              <span class="stv-af-key"><span class="stv-af-dot ok"></span>下一笔成功 <b>{{ af.next_ok }}</b><span class="stv-gap">占 {{ pct(af.next_ok_ratio, af.pairs) }}</span></span>
              <span class="stv-af-key"><span class="stv-af-dot bad"></span>仍然失败 <b>{{ af.next_fail }}</b></span>
            </div>
          </div>
          <p class="stv-af-foot">
            有下一笔（可恢复）{{ af.pairs }} 次；这一轮就此结束（没得恢复）{{ af.turn_ended }} 次，
            其中最后没做完 {{ af.turn_ended_unfinished }} 次。
          </p>
        </template>
        <!-- 🔴 没有可恢复的失败时**不画条**，并且必须说清这是"判不了"而不是
             "每次都恢复成功" —— 空条 / 全绿条在这里是一句假话（三态纪律）。 -->
        <p v-else class="stv-af-none">
          窗口内 {{ af.turn_ended }} 次工具失败都发生在这一轮的最后一笔，后面没得恢复 ——
          这条线<strong>判不了</strong>（不是"每次都恢复成功"）。
        </p>
        </section>

        <section class="stv-sec">
        <h3 class="stv-h"><span class="stv-h-ico" v-html="Icons.building"></span>按空间</h3>
        <div class="stv-rows">
          <!-- 🆕 2026-10-21：这一表多一列**条**（该空间内的做不完占比）。
               🔴 条长 = `unfinished / turns`，分子分母都在**这一行里** ⇒ 3 次里的 3 次
               与 300 次里的 300 次画得一样长；跨空间的**绝对量**仍由「轮次」那一列表达
               （⛔ 别用条长去表达绝对量：那会让一个只跑过 3 次的空间比跑过 3000 次的更醒目）。
               ⚠️ 表头那两格必须显式落到第 3/4 列（`stv-col-*`）：条只出现在下面每行里，
               表头不跟着落列就会整体左移一格，与数值列错位。 -->
          <div class="stv-row stv-row-head tbar">
            <span class="stv-row-k">空间</span>
            <span class="stv-row-m stv-col-3">轮次</span>
            <span class="stv-row-m stv-col-4">做不完</span>
          </div>
          <!-- 🆕 2026-10-05：每行可摊开看**这个空间卡在哪**。数据早就在响应里
               （`per_tenant[].buckets`，服务端现算的），前端此前一个字节没读 ⇒ 这张表
               只说得出"哪个空间做不完多"。⚠️ 用 `<details>`：与 `.stv-more` 同族，键盘
               可达、零 JS 状态，也不会长出"刷新后记不记得展开"这类新问题。
               🔴 `class="stv-tw"` 必须挂在 `<details>` **自己**身上：CSS 那几条是子选择器，
               中间套一层 wrapper 就静默不匹配（`.skv-help` / `.ext-fold` 踩过的同款）。
               ⛔ 别把那句"没有做不完的轮次"省掉：展开出来一个空盒子，读的人分不清
               是"这个空间很干净"还是"展开坏了"。 -->
          <details v-for="p in perTenant" :key="p.tenant_id || '(空)'" class="stv-tw">
            <summary class="stv-row tbar">
              <span class="stv-row-k">{{ p.tenant_id || '（无空间）' }}</span>
              <span class="stv-tbar-track" aria-hidden="true"><span v-if="p.unfinished" class="stv-tbar-fill" :style="{ width: bar(p.unfinished, p.turns) }"></span></span>
              <span class="stv-row-m">{{ p.turns }}</span>
              <span class="stv-row-m" :class="{ warn: p.unfinished > 0 }">{{ p.unfinished }}</span>
            </summary>
            <div class="stv-tb">
              <div v-for="b in tenantBuckets(p)" :key="b.key" class="stv-tb-row">
                <span>{{ b.label }}</span><span class="stv-tb-v">{{ b.count }}</span>
              </div>
              <div v-if="!tenantBuckets(p).length" class="stv-tb-none">这个空间窗口内没有做不完的轮次。</div>
            </div>
          </details>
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
import { num, pct, dur, bar } from '../lib/statfmt.js'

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
  await_unread: '采集跑完了但内容没读出来',
  other: '未归类（分桶表没跟上）',
}

const days = ref(30)
const data = ref(null)
const state = ref('loading')
const msg = ref('')
const refreshing = ref(false)
/* 🔴 刷新失败但屏上还有旧数字时必须**当场说**「这些是旧的」（P1-7）。只把错误写进
   `msg` 不够：那一行在工具条末尾，而整屏数字看上去与刚读回来的一模一样 —— 用户会
   拿上一轮的结论去回答"现在到底多严重"。 */
const stale = ref(false)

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

/* 分桶按服务端给的**固定顺序**摆（不按数值排序）：顺序稳定才看得出"哪一桶动了"。
   🆕 2026-10-21：每行带上**属于它的原文明细**（`texts`），展开那一行就能看到。
   🔴 分组键是服务端给的 `r.bucket`，⛔ 不是前端按前缀再分一次 —— 那是第二份分类表，
   而 `stats.py::_REASON_BUCKETS` 改一个字之后它不会跟着改、也不会有任何报错
   （本屏末尾那条「口径的唯一真值是 agent/stats.py」说的就是这件事）。 */
const bucketRows = computed(() => {
  const b = (data.value && data.value.buckets) || {}
  return Object.keys(BUCKET_LABELS).map(k => ({
    key: k,
    label: BUCKET_LABELS[k],
    count: Number(b[k] || 0),
    texts: reasons.value.filter(r => r.bucket === k),
  }))
})
const otherCount = computed(() => Number(((data.value && data.value.buckets) || {}).other || 0))
/* 分桶条的分母 = 服务端给的 `unfinished_total`（八桶之和）。
   ⚠️ ⛔ 别拿 `totals.unfinished` 顶替：两者今天相等，但分桶表的真值是它**自己**
   那一份 —— 将来服务端若把某类结局从分桶里单独拎出去，用错分母会让所有条**一起变长**，
   而屏上没有任何东西会报错。分母为 0 时模板整条不画（见 `bar()` 的注释）。 */
const unfinishedTotal = computed(() => Number(((data.value && data.value.buckets) || {}).unfinished_total || 0))
const traceGap = computed(() => Math.max(0, Number(cov.value.turns || 0) - Number(cov.value.turns_with_trace || 0)))
const iterGap = computed(() => Math.max(0, Number(cov.value.turns || 0) - Number(cov.value.turns_with_iter || 0)))

/* 屏上这份数据属于**哪个窗口** —— `days` 是"我想看哪个"，两者会不一致（改了窗口
   但这次没读上）。界面必须按**屏上这份**说，否则下拉写着 7 天、数字是 30 天的，
   看起来像统计算错了。 */
const shownDays = computed(() => Number((data.value && data.value.window && data.value.window.days) || 0))
const windowMismatch = computed(() => shownDays.value > 0 && shownDays.value !== days.value)
const shownLabel = computed(() => {
  const d = DAYS.find(x => x.value === shownDays.value)
  return d ? d.label : ('最近 ' + shownDays.value + ' 天')
})

/* 某个空间的失败原因分布。服务端**已经算好**（`agent/stats.py` 的
   `per_tenant[].buckets`）—— 此前前端一个字节没读 ⇒ 这张表只说得出"哪个空间做不完
   多"，说不出"卡在哪"，而答案就在同一个响应里。按条数降序，与「原文明细」同一口径
   （服务端那边也是降序），⛔ 别在这里另定一套顺序。
   ⚠️ 标签走上面那张 `BUCKET_LABELS`：⛔ 不另造一套 —— 服务端加桶时这里不认，
   展开里会变成英文键名，而下面分桶那一节照旧正常，两处不一致没人看得出来。 */
/* ⚠️ 模板里同一个空间调了**两次**（`v-for` 与空态那个 `v-if`）⇒ 每次重渲染都把
   桶排两遍。缓存键用 `p` **对象本身**（WeakMap）：每次刷新 `data` 换的是**新对象**，
   缓存自然失效 —— ⛔ 别按 `tenant_id` 做键：同一个空间换窗口后桶会变，而 id 不变。 */
const _bucketCache = new WeakMap()
function tenantBuckets(p) {
  const hit = (p && typeof p === 'object') ? _bucketCache.get(p) : null
  if (hit) return hit
  const b = (p && p.buckets) || {}
  const rows = Object.keys(b)
    .filter(k => Number(b[k] || 0) > 0)
    .map(k => ({ key: k, label: BUCKET_LABELS[k] || k, count: Number(b[k]) }))
    .sort((x, y) => y.count - x.count)
  if (p && typeof p === 'object') _bucketCache.set(p, rows)
  return rows
}

async function load() {
  /* 🔴 手上还有数据时**不清屏**：改窗口 / 点刷新是"再取一次"，不是"换一屏"。
     整屏换 spinner 有两个后果 —— ① 每次切窗口都闪一下；② 下面 catch 里那句
     无条件的 `state.value = 'error'` 会把**这次没读上**演成"统计坏了"，而屏上
     那些数字其实还是好的、也还能用。本屏开头守的那条三态纪律（"别让还没读到
     渲染成没有"）在**刷新**这条路上同样成立，⛔ 别把这两句的 `if` 去掉。 */
  refreshing.value = Boolean(data.value)
  if (!data.value) state.value = 'loading'
  msg.value = ''
  try {
    data.value = await app.agentStats(days.value)
    state.value = 'ok'
    stale.value = false
  } catch (e) {
    msg.value = (e && e.message) || '加载失败'
    if (!data.value) state.value = 'error'
    /* 有旧数据 ⇒ 屏上继续显示它，但**从这一刻起它不再是"现在"**（见 `stale` 的注释）。
       首次加载失败走上面的 `state='error'`，那条横幅只服务"刷新失败"这一种。 */
    else stale.value = true
  } finally {
    refreshing.value = false
  }
}

function changeDays(ev) {
  days.value = Number(ev.target.value)
  load()
}

onMounted(load)
</script>
