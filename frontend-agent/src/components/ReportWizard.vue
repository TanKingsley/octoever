<template>
  <!-- 🆕 R4（2026-10-29）：向导占用**右栏**，不再是浮层。
       🔴 理由：`.rpt-view` 自己就是滚动容器，浮层在矮屏/窄屏上会把左栏的模板列表
       整个盖住 —— 而"选哪份模板"正是向导要回答的第一个问题。放进右栏之后，
       左栏仍可见、可点；关掉向导即回到原来的编辑器（父屏的 `v-else-if="cur"`）。
       ⚠️ 挂载由父屏的 `v-if="wizOpen"` 决定（拆壳第八块，2026-11-07）：本组件
       一挂载就是"向导开着"，所以这里不再写 `v-if`。 -->
  <section class="rpt-sec rpt-wiz">
    <div class="rpt-edhead">
      <h3 class="rpt-h3">用指标向导配计划</h3>
      <span class="rpt-tag">四步 · 每条候选都会真查一次库</span>
      <button class="tk-btn rpt-x" @click="closeWizard">关闭</button>
    </div>
    <div class="rpt-wiz-body">
    <!-- 🆕 批 E：向导拆成 4 步（PRD §6 的顺序即认知顺序：先想清楚要什么，再谈口径）。
         🔴 用 `v-show` 而不是 `v-if`：`v-if` 会把 Step 3 的候选表整个卸载再重挂，
         已勾选的 checkbox 与滚动位置都会丢 —— 而状态本来就在 `wiz` / `sel` 里。 -->
    <ol class="rpt-wiz-steps">
      <li v-for="(s, i) in WIZ_STEPS" :key="s.key" class="rpt-wiz-step"
          :class="{ on: wizStep === s.key, done: wizStep > s.key }">
        <button type="button" class="rpt-wiz-stepbtn"
                :disabled="s.key > wizStep" @click="goStep(s.key)">
          <b>{{ s.key }}</b>{{ s.label }}
        </button>
      </li>
    </ol>
    <!-- 🆕 2026-11-01：每一步是一张**卡**（`.rpt-wiz-panel`）——
         原来题与题之间只有一条 1px 分隔线，整屏与右栏编辑器的底色糊在一起，
         读起来像一张长表单而不是"一步一问"。 -->
    <div v-show="wizStep === 1" class="rpt-wiz-panel">
    <!-- 选项读不到：如实说，并**保留**"跳过业务对象"这条路
         （服务端 object 可空 ⇒ 只按指标库命中给候选，仍能给出东西）。 -->
    <div v-if="wizOptState === 'loading'" class="tk-dim">正在读取可选的业务对象…</div>
    <div v-else-if="wizOptState === 'error'" class="rpt-gaps">
      <b>可选业务对象没读到</b>：{{ wizOptErr }} ——
      可以跳过第 ① 题直接生成候选（那样只按指标库命中）。
    </div>

    <!-- 生成目标**先说清楚**：用户点的每一条最后会落到哪一章哪一格，
         以及"带维度的槽位才有图"这条规则（不然会问"为什么我的报告没图"）。 -->
    <div class="ext-sk-note">
      按「{{ templateName || '数据概览报告（默认）' }}」生成结构：
      第一条进「总览 · 核心指标」，其余各占「分项」一个槽位；带分类维度的会配一张图。
      确认后仍可手改结构。
    </div>

    <div class="rpt-wiz-q">
      <label for="wz-object">① 看哪个业务对象</label>
      <select id="wz-object" v-model="wiz.object" class="rpt-in rpt-select">
        <option value="">（不限 · 只按指标库命中）</option>
        <option v-for="o in wizOpts.objects" :key="o.name" :value="o.name">
          {{ o.name }}{{ o.comment ? ' — ' + o.comment : '' }}{{ o.is_view ? '（视图）' : '' }}
        </option>
      </select>
    </div>

    <div class="rpt-wiz-q">
      <label for="wz-focus">② 关心什么数</label>
      <input id="wz-focus" v-model="wiz.focus" class="rpt-in" maxlength="60"
             placeholder="例：受案数、损失金额、破案率" />
      <span class="tk-dim">
        按关键词找指标库里已发布、你可见的口径。没命中时，给的是按表结构推的草案，列名取自内省。
      </span>
    </div>

    </div>
    <div v-show="wizStep === 2" class="rpt-wiz-panel">
    <div class="rpt-wiz-q">
      <label for="wz-time">③ 按什么时间看</label>
      <div class="rpt-wiz-row">
        <select id="wz-time" v-model="wiz.time_column" class="rpt-in rpt-select">
          <option value="">（不按时间）</option>
          <option v-for="c in wizCols" :key="c.name" :value="c.name">{{ colText(c) }}</option>
        </select>
        <select v-model="wiz.grain" class="rpt-in rpt-select"
                :disabled="!wiz.time_column" aria-label="时间粒度">
          <option value="">（不折算粒度）</option>
          <option v-for="g in wizOpts.grains" :key="g" :value="g">{{ grainText(g) }}</option>
        </select>
      </div>
    </div>

    <!-- 🆕 批 E（PRD §6「时间/期次由后端生成」）：起止时间**只作用于现在这一次**
         （屏上预览 / 先试一次）。🔴🔴 它 ⛔ 不进计划：写死日期以后，定时报告每周都会
         取同一段数，而屏幕上写着"本周"。存计划走 `overrideOf()`，那条路里**没有**它。 -->
    <div class="rpt-wiz-q">
      <label for="wz-start">起止时间（只作用于这一次）</label>
      <div class="rpt-wiz-row">
        <input id="wz-start" v-model="wiz.start" type="date" class="rpt-in"
               :disabled="!wiz.time_column" aria-label="起始日期" />
        <span class="tk-dim">~</span>
        <input id="wz-end" v-model="wiz.end" type="date" class="rpt-in"
               :disabled="!wiz.time_column" aria-label="结束日期" />
        <button type="button" class="tk-btn" :disabled="!wiz.start && !wiz.end"
                @click="clearWizRange">清空</button>
      </div>
      <span v-if="!wiz.time_column" class="tk-dim">
        先选「按哪个时间列」，否则起止时间无处可落。
      </span>
      <span v-else class="tk-dim">
        只作用于这一次预览 / 试跑，按「{{ wiz.time_column }}」取这一段。保存成定期计划时不写死日期，每次按周期取数。
      </span>
      <span v-if="wizRangeErr" class="rpt-gaps">{{ wizRangeErr }}</span>
    </div>

    <div class="rpt-wiz-q">
      <label for="wz-group">④ 按什么分类</label>
      <select id="wz-group" v-model="wiz.group_column" class="rpt-in rpt-select">
        <option value="">（不分类）</option>
        <option v-for="c in wizCols" :key="c.name" :value="c.name">{{ colText(c) }}</option>
      </select>
      <span v-if="wizColState === 'error'" class="tk-dim">
        这张表的列没读到（{{ wizColErr }}）。第 ③④ 题先空着也能生成候选。
      </span>
    </div>

    <div class="rpt-wiz-q">
      <label for="wz-aud">⑤ 给谁看</label>
      <select id="wz-aud" v-model="wiz.audience" class="rpt-in rpt-select">
        <option value="">（不限）</option>
        <option v-for="a in wizOpts.audiences" :key="a" :value="a">{{ a }}</option>
      </select>
      <span class="tk-dim">
        只影响叙述的口吻，不影响口径。
      </span>
    </div>

    </div>
    <div v-show="wizStep === 3" class="rpt-wiz-panel">
    <div v-if="wizNote" class="ext-sk-note">{{ wizNote }}</div>

    <!-- 🆕 2026-11-01：**空态**。原来走到这一步是一片空白 —— 正文什么都不渲染，
         唯一的按钮在页脚，人要自己发现"得先点那个"。这里把「这一步要干什么」
         和那颗按钮直接摆在正文里；页脚那颗只在已生成过候选时出现（叫「重新生成候选」），
         两个不同时出现。 -->
    <div v-if="wizState === 'idle' && !wizOut" class="rpt-wiz-empty">
      <div class="rpt-wiz-emptyh">还没有候选</div>
      <p class="tk-dim">
        每条候选都会按你的权限真查一次库（限 20 行），跑不通的不能勾选。
      </p>
      <button type="button" class="tk-btn primary rpt-wiz-run" @click="runWizard">
        生成候选
      </button>
    </div>

    <!-- 候选结果 -->
    <div v-if="wizState === 'error'" class="rpt-gaps">
      <b>{{ wizErrTitle }}</b>：{{ wizErr }}
    </div>
    <div v-if="wizState === 'loading'" class="rpt-wiz-loading">
      <span class="tk-spin" style="width:14px;height:14px"></span>
      <span>正在逐条试跑（每条都会真的查一次库，限 20 行）…</span>
    </div>

    <div v-if="wizOut && wizState !== 'loading'" class="rpt-wiz-out">
      <div class="rpt-wiz-sum">
        <b>{{ wizOut.total }} 条候选</b> ·
        <span class="rpt-st" :class="wizOut.ok_count ? 'ok' : 'warn'">
          跑通 {{ wizOut.ok_count }} 条
        </span>
        <span v-if="wizOut.total && !wizOut.ok_count" class="tk-dim">
          （一条都没跑通 —— 先解决下面的原因，别在跑不通的口径上建报告）
        </span>
      </div>
      <div v-for="(n, ni) in wizOut.notes" :key="'wn' + ni" class="ext-sk-note">{{ n }}</div>
      <div v-if="!wizOut.candidates.length" class="empty-fill" style="padding:20px 0;">
        <div class="eh">这次一条候选都没给出来</div>
        <div class="es">把第 ① 题换成一张具体的表，或在第 ② 题里填一两个业务词再试。</div>
      </div>

      <!-- 🆕 批 E：候选从**卡片**改成**表格** —— 一屏能横着比"口径 / 维度 / 跑没跑通"。
           🔴 三档如实保留：跑不通 ⇒ 原因写在**这一行**（⛔ 只给一个"失败"标记）；
           跑通但零行 ⇒ 明说"零行"；⛔ 都不许画成 0。
           🔴 勾选框挂 `@change`、⛔ 不挂 `@click`（本仓踩过：勾选框上挂 click 会
           与 v-model 的受控值打架，判据还会被写成反向的而焊成绿）。 -->
      <div v-if="wizOut" class="rpt-wiz-picknote">
        <b>待确认</b> = 这次向导新生成、<b>还没写进指标库</b>的候选 —— 它只活在这一屏的内存里；
        <b>已落库</b> = 指标库里治理过的口径，确认时直接绑定。
        勾选<b>只改内存</b>，向导最后那一下「确认」才写入语义资产库。
        <!-- 🆕 2026-11-01：三句**逐行重复**的说明（跑不通/直接绑定/新建为指标）上提到这里。
             原来它们挂在每一行里，20 条候选就重复 20 遍 —— 把表格撑高、把差异淹掉。
             🔴 这两句说的都是**行上的状态怎么读**，不是行自己的数据。 -->
        <span class="rpt-wiz-leg">
          勾选框<b>灰着</b> = 跑不通（原因看「试跑」列）；<b>待确认</b>的在确认时新建为指标（分组「报告向导」）再绑槽位。
        </span>
      </div>
      <!-- 🔴🆕 2026-11-01：候选表 **6 列 → 4 列**。原来「口径 / 维度」各占一列，
           整表 `min-width:760px`，而右栏 = 内容宽 − 344px ⇒ 窗口窄于 ~1280 时
           表面必须横向滚，「详情」那颗按钮永远在滚动外面。
           现在口径/维度降成指标单元格里的第二、三行（本来也不是拿来横比的），
           表宽跟着内容走，右侧按钮不再被推出屏外。 -->
      <div v-if="wizOut.candidates.length" class="rpt-wiz-tblwrap">
        <table class="rpt-table rpt-wiz-tbl">
          <thead>
            <tr>
              <th class="rpt-wiz-thpick">选</th>
              <th>指标（含口径 / 维度）</th>
              <th class="rpt-wiz-thrun">试跑（限 20 行）</th>
              <th class="rpt-wiz-thact">详情</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="c in wizOut.candidates" :key="c.id" :class="{ bad: !c.preview.ok }">
              <td class="rpt-wiz-tdpick">
                <input type="checkbox" :checked="sel.includes(c.id)"
                       :disabled="!c.preview.ok" :aria-label="'把「' + c.name + '」加进这份报告'"
                       @change="togglePick(c)" />
              </td>
              <td>
                <div class="rpt-row-head">
                  <b class="rpt-name">{{ c.name }}</b>
                  <!-- 🔴 状态两档**按 `metric_id` 判**（后端说它是不是指标库里的口径），
                       ⛔ 按 `source` 猜：草案推出来的名字可能已经在库里。 -->
                  <span class="rpt-st" :class="c.metric_id ? 'ok' : 'warn'">
                    {{ c.metric_id ? '已落库' : '待确认' }}
                  </span>
                  <span class="rpt-chip">{{ c.source === 'library' ? '指标库' : '草案' }}</span>
                  <span v-if="c.metric_id" class="tk-dim">id：{{ c.metric_id }}</span>
                </div>
                <div class="rpt-hint">{{ c.definition }}</div>
                <div class="rpt-wiz-meta">
                  <span class="rpt-wiz-metak">口径</span>
                  <code class="rpt-wiz-expr">{{ c.expr }}</code>
                  <span v-if="c.default_table" class="tk-dim">表：{{ c.default_table }}</span>
                  <span class="rpt-wiz-metak">维度</span>
                  <span class="tk-dim">{{ (c.dimensions || []).length ? c.dimensions.join('、') : '—' }}</span>
                </div>
              </td>
              <td>
                <template v-if="!c.preview.ok">
                  <span class="rpt-st warn">跑不通</span>
                  <div class="rpt-gaps">{{ c.preview.reason || '执行失败（服务端没有给出原因）' }}</div>
                </template>
                <template v-else-if="!c.preview.columns.length">
                  <span class="rpt-st warn">零行</span>
                  <div class="tk-dim">能跑通，但一行数据都没有（空表，或者过滤条件太严）。</div>
                </template>
                <template v-else>
                  <span class="rpt-st ok">跑通</span>
                  <div class="tk-dim">
                    {{ c.preview.row_count }} 行<span v-if="c.preview.truncated">（还有更多：只取了 {{ c.preview.row_count }} 行）</span>
                    <span v-if="c.preview.rls_applied"> · 已按数据权限过滤</span>
                  </div>
                </template>
              </td>
              <td class="rpt-wiz-thact">
                <!-- 🆕 批 B（PRD §5.3）：口径 / SQL / 样例数据 / 图。跑不通的也能点。 -->
                <button type="button" class="tk-btn" @click="openPreview(c)">预览</button>
                <div class="tk-dim rpt-wiz-picked">
                  {{ sel.includes(c.id) ? '已加入' : '' }}
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    </div>

    <!-- 第 4 步：确认 —— 把"要生成什么"在按下去之前摆清楚。
         🔴 数据区间若填了，**必须在这里再说一遍「只作用于这一次」** ——
         否则用户会以为它进了计划，下周看到"本周"的标题就会以为平台算错了。 -->
    <div v-show="wizStep === 4" class="rpt-wiz-panel">
      <div class="rpt-aud-kv rpt-wiz-summary">
        <span class="tk-dim">业务对象</span><span>{{ wiz.object || '（不限 · 只按指标库命中）' }}</span>
        <span class="tk-dim">关心什么数</span><span>{{ wiz.focus || '（没填）' }}</span>
        <span class="tk-dim">按什么时间看</span>
        <span>{{ wiz.time_column ? (wiz.time_column + (wiz.grain ? ' · ' + grainText(wiz.grain) : '')) : '（不按时间）' }}</span>
        <span class="tk-dim">按什么分类</span><span>{{ wiz.group_column || '（不分类）' }}</span>
        <span class="tk-dim">给谁看</span><span>{{ wiz.audience || '（不限）' }}</span>
        <span class="tk-dim">已选指标</span>
        <span>{{ sel.length }} 条：{{ pickedNames || '（还没选）' }}</span>
        <span class="tk-dim">结构起点</span>
        <span>{{ templateName || '数据概览报告（默认）' }}</span>
        <!-- 🆕 批 3（规格 S3-1）：两遍式开关**在向导里就定**，别让人在生成之后
             再去计划编辑器里找 —— 找到的人少，而"叙述串数"正是报告最容易出错的地方。 -->
        <span class="tk-dim">叙述方式</span>
        <span class="rpt-wiz-2pass">
          <label>
            <input type="radio" name="wiz-2pass" value="1" v-model="wizTwoPass" />
            开启（默认）
          </label>
          <label>
            <input type="radio" name="wiz-2pass" value="0" v-model="wizTwoPass" />
            兼容单遍（存量模板）
          </label>
          <em>开启 = 各章独立调用模型，数字不会被相邻章节串；单遍只调一次，成本低但可能串数。</em>
        </span>
      </div>
      <div v-if="wizRange" class="ext-sk-note">
        数据区间 <b>{{ wizRange.start }} ~ {{ wizRange.end }}</b>（按「{{ wizRange.field }}」）
        <b>只作用于现在这一次试跑</b>；保存成定期计划时<b>不写死日期</b> ——
        定时跑每次按计划周期取数。
      </div>
      <div v-if="!sel.length" class="rpt-gaps">
        还没有选任何指标 —— 回第 3 步勾选（一条都没选就确认，等于建一份全缺数据的报告）。
      </div>
    </div>
    </div>
    <div class="rpt-wiz-foot">
    <!-- 🆕 批 E：步进。🔴 「下一步」的灰必须有**理由**（见 `canNext` 与下面那行 hint）：
         灰着却不说是缺什么，人就卡在原地反复点。 -->
    <button v-if="wizStep > 1" type="button" class="tk-btn rpt-wiz-prev"
            :disabled="wizConfirming" @click="prevStep">上一步</button>
    <button v-if="wizStep < 4" type="button" class="tk-btn rpt-wiz-next"
            :disabled="!canNext" @click="nextStep">下一步</button>
    <span v-if="wizStep < 4 && !canNext" class="tk-dim rpt-wiz-why">{{ nextWhy }}</span>
    <!-- 🆕 2026-11-01：这颗只在**已经生成过**（或上一次失败）时出现，叫「重新生成候选」；
         第一次进来时正文本里那颗「生成候选」才是主入口 —— 两颗不同时出现，
         免得人在同一屏看到两个一样的按钮、不知道该点哪个。 -->
    <button v-if="wizStep === 3 && (wizOut || wizState === 'error')"
            class="tk-btn rpt-wiz-run"
            :disabled="wizState === 'loading' || wizConfirming"
            @click="runWizard">
      {{ wizState === 'loading' ? '正在试跑…' : '重新生成候选' }}
    </button>
    <button v-if="wizStep === 4" class="tk-btn rpt-wiz-confirm"
            :disabled="!sel.length || wizConfirming" @click="confirmWizard">
      {{ wizConfirming ? '正在写入…' : ('确认 ' + sel.length + ' 条 → 生成结构与绑定') }}
    </button>
    <span class="tk-dim rpt-wiz-foothint">
      候选按你的权限真查一次库（限 20 行），这里看到的数就是报告里的数。确认只填表单，不建计划。
    </span>
    </div>
  </section>
</template>

<script setup>
/* 「用指标向导配计划」—— 从 `ReportsView.vue` 拆出来的**第八块**（拆壳，2026-11-07）。
 *
 * 🔴 状态归属（拆的时候定的，⛔ 别随手挪）：
 *   - **向导自己的**（问句 / 步骤 / 选项 / 候选 / 试跑态 / 两遍式）住在这里，
 *     父屏不再持有 —— 它们只在向导开着时有意义，`v-if` 卸载即整组消失；
 *   - **与父屏共用的只有三样**，都走 props/emits：
 *       `sel`（勾选）—— 预览弹窗在父屏，`pvPick` / `pvUnpick` 也会改它；
 *       `range` / `rangeErr` —— 父屏的 `previewOverride()` 要用（只作用于这一次）；
 *       `apply` —— 确认成功把 `{out, twoPass}` 交回父屏铺表单，**本组件不碰计划**。
 *
 * ⚠️ 确认失败时父屏仍要说话（"模板列表里没有这份模板"）：父屏经 `defineExpose`
 *    的 `fail(msg)` 回灌到这里的错误位 —— 与 `ReportPreviewDialog.mount()` 同一套路。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { grainText } from '../lib/report-text.js'

const props = defineProps({
  /** 结构起点（当前选中的模板名）；空 = 数据概览报告。 */
  templateName: { type: String, default: '' },
  /** 确认时要落的模板 id；空 = `data_overview`。 */
  templateId: { type: String, default: '' },
})
const emit = defineEmits(['close', 'apply', 'preview', 'update:sel', 'update:range', 'update:range-err'])

/* 勾选「加入这份报告」的候选 id（只存 id，候选本体在 `wizOut` 里）。
   ⚠️ 每次重新生成候选都要清空 —— 旧 id 与新候选对不上，留着就是"确认了 3 条，
   实际只写进 1 条"那种算不清的账。
   🔴 它同时被父屏的预览弹窗改（`pvPick`/`pvUnpick`）⇒ 必须是双向绑定的 model。 */
const sel = defineModel('sel', { type: Array, default: () => [] })

const app = useAppStore()

const wizOptState = ref('idle')   // idle | loading | ok | error
const wizOptErr = ref('')
const wizOpts = ref({ objects: [], grains: [], audiences: [] })
const wizColState = ref('idle')   // 同上三态 + idle
const wizColErr = ref('')
const wizCols = ref([])
const wiz = ref({ object: '', focus: '', time_column: '', grain: '',
                  group_column: '', audience: '', start: '', end: '' })
/* 🆕 批 E：四步。⛔ 别做成"四页各存一份答案" —— 答案始终只在这一个 `wiz` 里，
   步进只控制看得见哪一段（`v-show`），`v-if` 会把 Step 3 的勾选与滚动位置一起丢掉。 */
/* 🆕 2026-11-01（用户：「用指标向导配计划 这个打开的编辑页面是不是也要优化下」）：
   🔴🔴 题号必须**写进步进条** —— 原来条上是 1/2/3/4、正文里却是 ①~⑤，而 ③④⑤ 全挤在
   「第 2 步」里 ⇒ 屏幕上同时存在两套编号，人对着「第 2 步」找不到「第 2 题」。
   现在条上的前缀就是那一步包含的题号；第 3、4 步没有问卷题，就不带前缀。
   第 4 步原叫「生成」—— 它**什么都不生成**（`confirm` 只把结构与绑定铺回计划表单），
   改名「确认并铺结构」跟屏幕上的真事对齐。 */
const WIZ_STEPS = [
  { key: 1, label: '①② 看什么' },
  { key: 2, label: '③④⑤ 时间与分组' },
  { key: 3, label: '挑候选指标' },
  { key: 4, label: '确认并铺结构' },
]
const wizStep = ref(1)
const wizState = ref('idle')      // idle | loading | ok | error
const wizErr = ref('')
/* 🔴 失败横幅必须说**是哪一步**失败。原来写死「生成候选失败」，而确认那一步的
   `catch` 也复用它 ⇒ 候选明明生成好了、只是确认时断了，屏上却说生成失败，
   候选列表还好好地在下面 —— 用户会去重新生成，白等一轮。 */
const wizErrTitle = ref('生成候选失败')
const wizOut = ref(null)          // { candidates, notes, ok_count, total }
const wizNote = ref('')           // 「用这条」的结果 —— 绑上了 / 为什么绑不了
const wizConfirming = ref(false)
/* 🆕 批 3（规格 S3-1）：向导里选的两遍式（`'1'` 开 / `'0'` 兼容单遍）。
   ⚠️ 它只在确认成功时随 `apply` 交回父屏、落到 `form.two_pass` —— 那条路上的结构
   **已经定了**（就是向导刚生成的那份），所以不存在"只拨开关不固化结构"那个坑。 */
const wizTwoPass = ref('1')

/* 🆕 批 E：起止时间（PRD §6「时间/期次由后端生成」的例外只到"这一次"）。
   🔴 它**只进 `previewOverride()`**（屏上预览 / 先试一次），⛔ 不进 `overrideOf()`
   —— 后者是「保存为定期计划」那条路：写死日期以后，每周都会取同一段数而标题写着"本周"。
   三态如实：没填 = 不过滤；填一半 / 起始晚于结束 / 没选时间列 ⇒ **明说**，⛔ 静默忽略。 */
const wizRangeErr = computed(() => {
  const st = String(wiz.value.start || ''), en = String(wiz.value.end || '')
  if (!st && !en) return ''
  if (!wiz.value.time_column) return '起止时间要落在某个时间列上 —— 先在上一行选「按什么时间看」。'
  if (!st || !en) return '起止时间要成对填（现在只填了一头）。'
  if (st > en) return '起始日期晚于结束日期。'
  return ''
})
const wizRange = computed(() => {
  if (wizRangeErr.value) return null
  if (!wiz.value.start || !wiz.value.end || !wiz.value.time_column) return null
  return { field: wiz.value.time_column, start: wiz.value.start, end: wiz.value.end }
})
function clearWizRange() {
  wiz.value.start = ''
  wiz.value.end = ''
}

/* 父屏要用这一段：屏上预览与「先试一次」都只作用于这一次。
   ⚠️ 关掉向导时**不清空**（与拆壳前逐字节一致：那段日期本来就留在 `wiz` 里）。 */
watch(wizRange, (v) => emit('update:range', v), { immediate: true })
watch(wizRangeErr, (v) => emit('update:range-err', v), { immediate: true })

/* 🔴 「下一步」灰着必须给理由：`nextWhy` 就是那行字。 */
const canNext = computed(() => {
  if (wizStep.value >= 4) return false
  if (wizStep.value === 2) return !wizRangeErr.value
  if (wizStep.value === 3) return wizState.value !== 'loading' && sel.value.length > 0
  return true
})
const nextWhy = computed(() => {
  if (wizStep.value === 2 && wizRangeErr.value) return wizRangeErr.value
  if (wizStep.value === 3) {
    if (!wizOut.value) return '先在下面点「生成候选」—— 候选要一条条真跑过才能选。'
    if (!sel.value.length) return '至少勾一条指标：一条都没选就生成，等于建一份全缺数据的报告。'
  }
  return ''
})
const pickedNames = computed(() => {
  const cs = (wizOut.value && wizOut.value.candidates) || []
  return cs.filter((c) => sel.value.includes(c.id)).map((c) => c.name).join('、')
})
function goStep(k) {
  /* ⛔ 只许往回跳：往前跳会绕过 `canNext` 的理由，人就会带着一份不完整的问卷生成。 */
  if (Number(k) < wizStep.value) wizStep.value = Number(k)
}
function nextStep() {
  if (!canNext.value) return
  wizStep.value = Math.min(4, wizStep.value + 1)
}
function prevStep() {
  wizStep.value = Math.max(1, wizStep.value - 1)
}

/** 列的下拉项：`名字（注释）· 数值`。标出数值列，免得选了不能求和的列还以为能加。 */
function colText(c) {
  let s = c.name
  if (c.comment && c.comment !== c.name) s += '（' + c.comment + '）'
  if (c.numeric) s += ' · 数值'
  return s
}

onMounted(loadWizOptions)

async function loadWizOptions() {
  wizOptState.value = 'loading'
  wizOptErr.value = ''
  try {
    const d = await app.reportWizardOptions()
    wizOpts.value = {
      objects: (d && d.objects) || [],
      grains: (d && d.grains) || [],
      audiences: (d && d.audiences) || [],
    }
    wizOptState.value = 'ok'
  } catch (e) {
    wizOptState.value = 'error'
    wizOptErr.value = (e && e.message) || '读取失败'
  }
}

async function loadWizColumns() {
  const obj = wiz.value.object
  wizCols.value = []
  /* 换表 ⇒ 第 ③④ 题必须清空。留着上一张表的列名，服务端会逐条回
     「列「x」不在表里，已忽略」，而用户以为自己选的还在生效。 */
  wiz.value.time_column = ''
  wiz.value.group_column = ''
  wiz.value.grain = ''
  if (!obj) { wizColState.value = 'idle'; return }
  wizColState.value = 'loading'
  wizColErr.value = ''
  try {
    const d = await app.reportWizardColumns(obj)
    // 期间换了表 ⇒ 丢掉这次结果（否则 A 表的列会落进 B 表的下拉里）
    if (wiz.value.object !== obj) return
    wizCols.value = (d && d.columns) || []
    wizColState.value = 'ok'
  } catch (e) {
    if (wiz.value.object !== obj) return
    wizColState.value = 'error'
    wizColErr.value = (e && e.message) || '读取失败'
  }
}

watch(() => wiz.value.object, loadWizColumns)

async function runWizard() {
  if (wizState.value === 'loading') return
  wizState.value = 'loading'
  wizErr.value = ''
  wizErrTitle.value = '生成候选失败'
  wizOut.value = null
  wizNote.value = ''
  sel.value = []      // 旧勾选的 id 与新候选对不上，见那行注释
  try {
    wizOut.value = await app.reportWizardCandidates({
      object: wiz.value.object,
      focus: wiz.value.focus,
      time_column: wiz.value.time_column,
      grain: wiz.value.grain,
      group_column: wiz.value.group_column,
      audience: wiz.value.audience,
    })
    wizState.value = 'ok'
  } catch (e) {
    wizState.value = 'error'
    wizErr.value = (e && e.message) || '生成失败'
  }
}

/** 勾选 / 取消「加入这份报告」。⛔ 跑不通的候选在模板里已经禁点，这里再挡一次。 */
function togglePick(c) {
  if (!c.preview || !c.preview.ok) return
  const i = sel.value.indexOf(c.id)
  if (i >= 0) sel.value.splice(i, 1)
  else sel.value.push(c.id)
}

/** 预览弹窗在父屏（它还要被导出/其它屏复用）⇒ 这里只转发。 */
function openPreview(c) {
  emit('preview', c)
}

/** 关掉向导 = 放弃这次问卷（右栏回到编辑器/空态）。
 *  ⚠️ **刻意不留草稿**：5 题一分钟能重答一遍，留一份草稿只会让人下次对着上次的答案猜
 *  （`DRAFT_KEY` 那套是给"绑定 + 周期"这种填起来费劲的东西用的，⛔ 别顺手扩过来）。 */
function closeWizard() {
  emit('close')
}

/** 确认 → 落库（草案变指标）+ 拿回结构 / 槽位属性 / 绑定，**交回父屏**铺进计划表单。
 *
 *  🔴 这里**只准备**，不建计划：写计划的路径全仓只有 `savePlan` 那一条（载荷形状、
 *  `spec_override`、`saving` 闸门都在它里面）。在这里再发一个 POST = 第二份要各自维护的载荷，
 *  而两份漂了的表现是"向导建的计划跑不出图"。 */
async function confirmWizard() {
  if (!sel.value.length || wizConfirming.value) return
  const chosen = (wizOut.value && wizOut.value.candidates || [])
    .filter(c => sel.value.includes(c.id))
  const items = chosen.map(c => ({
    name: c.name,
    expr: c.expr,
    default_table: c.default_table || '',
    time_column: c.time_column || '',
    dimensions: c.dimensions || [],
    chart: c.chart || {},
    definition: c.definition || '',
    // 有 id = 指标库里已有 ⇒ 直接绑，不新建（服务端也是照这个分支走的）
    metric_id: c.metric_id || '',
  }))
  wizConfirming.value = true
  wizErr.value = ''
  wizErrTitle.value = '确认失败'
  try {
    const out = await app.reportWizardConfirm({
      template_id: props.templateId || 'data_overview',
      items,
    })
    emit('apply', { out, twoPass: wizTwoPass.value })
  } catch (e) {
    wizErr.value = (e && e.message) || '服务端没有给出原因'
    wizState.value = 'error'
  } finally {
    wizConfirming.value = false
  }
}

/** 父屏铺表单失败时（模板列表里没有这份）回灌一句错误 —— 与 `pvDlg.mount()` 同一套路。 */
function fail(msg) {
  wizErrTitle.value = '结构没能铺进表单'
  wizErr.value = msg
  wizState.value = 'error'
}
defineExpose({ fail })
</script>
