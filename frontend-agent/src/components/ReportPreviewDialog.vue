<template>
<!-- ══════════════════════════════════════════ 指标预览弹窗（🆕 批 B / PRD §5.3）
   🔴 `Teleport` 到 body：`.rpt-view` 是**滚动容器**，里面放 `position:absolute/fixed`
   的浮层会被它的 overflow 裁掉（本仓在能力包那屏踩过）。
   🔴 **点遮罩不关闭**（PRD §6）：mask 上刻意**不挂** `@click.self` —— 这里数字多，
   手一抖点偏就把正在看的东西关了。只认右上角那个 ✕ / 底部「关闭」。
   📌 弹窗内容**全部只读**：这里的数是"报告里会出现的那一份"，不许在这里改口径。 -->
  <Teleport to="body">
<div v-if="pvCand" class="rpt-pv-mask" role="dialog" aria-modal="true"
     :aria-label="'指标预览：' + pvCand.name">
  <div class="rpt-pv">
    <div class="rpt-pv-head">
      <span class="rpt-st" :class="pvCand.preview.ok ? 'ok' : 'warn'">
        {{ pvCand.preview.ok ? '跑通' : '跑不通' }}
      </span>
      <b class="rpt-pv-name">指标预览｜{{ pvCand.name }}</b>
      <button type="button" class="tk-btn rpt-pv-x" aria-label="关闭预览"
              @click="closePreview">×</button>
    </div>

    <div class="rpt-pv-tabs" role="tablist">
      <button v-for="t in PV_TABS" :key="t.key" type="button" role="tab"
              class="rpt-pv-tab" :class="{ on: pvTab === t.key }"
              :aria-selected="pvTab === t.key ? 'true' : 'false'"
              @click="setPvTab(t.key)">{{ t.label }}</button>
    </div>

    <!-- 🔴 跑不通的主因**常驻在 Tab 外**：默认停在第一个 Tab（口径说明）时，那一页
         本来没有数也没有图 —— 少了这条横幅，"跑不通"会被读成"这条没问题"。 -->
    <div v-if="!pvCand.preview.ok" class="rpt-pv-alert">
      <b>这条口径跑不通</b>：{{ pvCand.preview.reason || '服务端没有给出原因' }}
      —— 先解决它，别在跑不通的口径上建报告。
    </div>

    <!-- ① 口径说明 -->
    <div v-if="pvTab === 'def'" class="rpt-pv-body">
      <p class="rpt-pv-def">{{ pvCand.definition || '（这条口径没有写人话定义）' }}</p>
      <div class="rpt-form rpt-pv-kv">
        <span class="tk-dim">表达式</span><code class="rpt-sql">{{ pvCand.expr }}</code>
        <span class="tk-dim">取数表</span><span>{{ pvCand.default_table || '—' }}</span>
        <span class="tk-dim">时间列</span><span>{{ pvCand.time_column || '—' }}</span>
        <span class="tk-dim">统计粒度</span><span>{{ pvGrain }}</span>
        <!-- 🔴 时间窗口说的是**这次试跑真取的那一段**：`_preview` 只传分组维度、
             不带起止时间 ⇒ 这里⛔ 把向导里填的日期写上去（那是"以后会取"的一段）。 -->
        <span class="tk-dim">时间窗口</span><span>{{ pvWindow }}</span>
        <span class="tk-dim">分组维度</span>
        <span>{{ (pvCand.dimensions || []).length ? pvCand.dimensions.join('、') : '—' }}</span>
        <span class="tk-dim">来源</span>
        <span>{{ pvCand.source === 'library' ? '指标库（治理过的口径）' : '按表结构推的草案' }}</span>
        <span class="tk-dim">状态</span>
        <span class="rpt-pv-state">
          <span class="rpt-st" :class="pvCand.metric_id ? 'ok' : 'warn'">
            {{ pvCand.metric_id ? '已落库' : '待确认' }}
          </span>
          <em>{{ pvCand.metric_id ? '指标库里已有的口径' : '还没写进指标库 —— 向导「确认」那一步才建' }}</em>
        </span>
        <span class="tk-dim">指标 id</span>
        <span>{{ pvCand.metric_id || '（确认这一步会新建）' }}</span>
      </div>
    </div>

    <!-- ② 执行 SQL —— 这里显示的是**服务端真跑的那一句**（限行后的），⛔ 不用模板拼一份。 -->
    <div v-else-if="pvTab === 'sql'" class="rpt-pv-body">
      <div v-if="pvCand.preview.sql" class="rpt-pv-sqlbar">
        <button type="button" class="tk-btn" @click="copyPvSql">复制 SQL</button>
        <span class="tk-dim" role="status">{{ pvCopied === 'ok' ? '已复制到剪贴板' : (pvCopied === 'fail' ? '复制失败 —— 手动选中上面那段文字' : '') }}</span>
      </div>
      <pre v-if="pvCand.preview.sql" class="rpt-pv-sql">{{ pvCand.preview.sql }}</pre>
      <p v-else class="rpt-hint">
        这条口径连 SQL 都没编译出来 —— {{ pvCand.preview.reason || '原因未给出' }}
      </p>
      <!-- 🔴 这是路径-A 的承诺：报告里的数**不由大模型改写 SQL** 得到。
           删掉这句，用户会以为"AI 报告"和对话里的自由 SQL 是同一条路。 -->
      <p class="rpt-hint">
        只读：上报的就是这一句 SQL（含数据权限与列权限），<b>不改写 SQL</b>，模型只写正文。
      </p>
    </div>

    <!-- ③ 样例数据 —— 最多 20 行（服务端 `PREVIEW_ROWS` 限死），⛔ 不在这里翻页。 -->
    <div v-else-if="pvTab === 'rows'" class="rpt-pv-body">
      <div v-if="!pvCand.preview.ok" class="rpt-gaps">
        跑不通：{{ pvCand.preview.reason || '执行失败（服务端没有给出原因）' }}
      </div>
      <p v-else-if="!pvCand.preview.rows.length" class="rpt-hint">
        能跑通，但一行数据都没有（空表，或者过滤条件太严）。
      </p>
      <template v-else>
        <div class="rpt-pv-tablewrap">
          <table class="rpt-wiz-table">
            <thead>
              <tr><th v-for="h in pvCand.preview.columns" :key="h">{{ h }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="(row, ri) in pvCand.preview.rows" :key="ri">
                <td v-for="(cell, ci) in row" :key="ci">{{ cell === null ? '（空）' : cell }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
      <!-- 🔴 三件事必须**分开**说，⛔ 合成一句"已处理"：
           耗时要说清是**执行**那一段；行数是**取回来的**行数（`truncated` 只表示"还有更多"）；
           脱敏这条路径**没有**脱敏（只读 SQL 直连，不走指标执行器那层）。 -->
      <div class="rpt-pv-meta">
        <span>耗时 {{ pvCand.preview.elapsed_ms }} ms</span>
        <span>取回 {{ pvCand.preview.row_count }} 行<template v-if="pvCand.preview.truncated">（还有更多，只取前 20 行）</template></span>
        <span>{{ pvCand.preview.rls_applied ? '已按数据权限过滤' : '这次查询没附加数据权限条件' }}</span>
        <span v-if="(pvCand.preview.masked_columns || []).length">
          已脱敏：{{ pvCand.preview.masked_columns.join('、') }}
        </span>
        <span v-else class="rpt-pv-warn">
          未脱敏（这条路径直接取原始值；报告导出走的是另一条）
        </span>
      </div>
    </div>

    <!-- ④ 图表预览 —— option 是**服务端**拼好的（`build_option`），这里只负责画。
         ⛔ 前端不许建 option：两份实现会漂成"弹窗里的图和报告里的图不是同一张"。
         ⇒ 图表类型下拉**不重建 option**，只是换用服务端算好的另一份（`chart.options[kind]`）；
            「表格视图」就是那张样例数据表，压根没有图。 -->
    <div v-else class="rpt-pv-body">
      <div class="rpt-pv-chartbar">
        <label class="tk-dim" for="rpt-pv-kind">图表类型</label>
        <select id="rpt-pv-kind" :value="pvKind" @change="setPvKind($event.target.value)">
          <!-- 🆕 2026-11-05：原生 `<option>` 只画文本（塞不进 SVG）⇒ 推荐在这里用**文字**标，
               小图标放在下拉外面那颗标记上。 -->
          <option v-for="k in PV_KINDS" :key="k.key" :value="k.key">{{ k.label }}{{ (k.key === pvRecKind && pvRecFrom === 'pick') ? ' · 推荐' : '' }}</option>
        </select>
        <!-- 🆕 2026-11-05：这份数据更像哪一档 —— 取服务端 `default_kind`（同 `pick_kind`，
             ⛔ 前端另算一套）。`type` 是模板/用户钉的 ⇒ 只说「已指定」不冒充推荐。 -->
        <span v-if="pvRecKind" class="rpt-pv-rec">
          <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false">
            <path d="M8 1.4l1.7 4.3 4.3 1.7-4.3 1.7L8 13.4 6.3 9.1 2 7.4l4.3-1.7z" fill="currentColor"/>
          </svg>
          {{ pvRecFrom === 'pick' ? '推荐' : '已指定' }}：{{ pvRecLabel }}
        </span>
        <span v-if="pvRecReason" class="rpt-pv-recreason">{{ pvRecReason }}</span>
        <span class="tk-dim">导出 docx 时图会转成图片嵌进去 —— Word 里点不动，但数是对的。</span>
      </div>
      <template v-if="pvCand.preview.ok">
        <table v-if="pvKind === 'table'" class="rpt-wiz-table">
          <thead><tr><th v-for="h in pvCand.preview.columns" :key="h">{{ h }}</th></tr></thead>
          <tbody>
            <tr v-for="(row, ri) in pvCand.preview.rows.slice(0, 20)" :key="ri">
              <td v-for="(cell, ci) in row" :key="ci">{{ cell === null ? '（空）' : cell }}</td>
            </tr>
          </tbody>
        </table>
        <!-- 🔴 `:key` 跟着类型走：换类型必须换一个**新**节点。复用同一个 div 时，
             ECharts 的 `init` 可能落在一份还没 dispose 的实例上（异步 load 的竞态），
             而它只丢一行 console 警告。 -->
        <div v-else-if="pvKindOpt" :key="pvKind" ref="pvChartEl" class="rpt-pv-chart"></div>
        <p v-else class="rpt-hint">
          {{ pvKindWhy || ((pvCand.preview.chart && pvCand.preview.chart.reason)
             || '这条口径没有可画的图') }}
        </p>
      </template>
      <p v-else class="rpt-hint">先让它跑通 —— 没有数据就没有图。</p>
    </div>

    <div class="rpt-pv-foot">
      <button type="button" class="tk-btn" @click="closePreview">关闭</button>
      <!-- 🔴 这两颗**只改内存**（`wizSel`），⛔ 不调任何保存接口：
           写库的唯一路径是向导底部的「确认 N 条 → 生成结构与绑定」。 -->
      <button type="button" class="tk-btn" :disabled="!pvSelected"
              @click="pvUnpick">取消选用</button>
      <button type="button" class="tk-btn rpt-pv-pick" :disabled="!pvCanPick"
              @click="pvPick">确认选用该指标</button>
      <span class="tk-dim">{{ pvFootHint }}</span>
    </div>
  </div>
</div>
  </Teleport>
</template>

<script setup>
/* 「指标预览弹窗」—— 从 `ReportsView.vue` 拆出来的**第六块**（拆壳，2026-11-07）。
 *
 * ⚠️ 这一块是**纯展示件**：口径说明 / 执行 SQL / 样例数据 / 图表预览四页，
 * 每个值都由父屏算好传进来（`pvGrain` / `pvWindow` / `pvKindOpt` / `pvRec*` … 都只算一份）。
 * ⛔ 别在子件里再推一遍（两份判断会漂成"弹窗里的图和报告里的图不是同一张"）。
 * 🔴 唯一的**有状态**部分是 ECharts 实例：它必须跟着 `ref` 走 ⇒ ref 与 dispose 在这里，
 * 由父屏通过 `mount(opt)` / `unmount()` 驱动（`defineExpose`）。
 * 状态（`pvTab` / `pvKind` / `pvCopied`）仍在父屏 —— 切 Tab / 换图型的时机在那边。
 */
import { ref, nextTick, onBeforeUnmount } from 'vue'
import { mountOption } from '../lib/chart.js'

defineProps({
  /** 当前预览的候选（`null` = 弹窗关着）。名字必须叫 `pvCand`：判据按 `v-if="pvCand"` 找它。 */
  pvCand: { type: Object, default: null },
  pvTab: { type: String, default: 'def' },
  pvKind: { type: String, default: 'bar' },
  pvCopied: { type: String, default: '' },
  pvGrain: { type: String, default: '' },
  pvWindow: { type: String, default: '' },
  pvKindOpt: { type: Object, default: null },
  pvKindWhy: { type: String, default: '' },
  pvRecKind: { type: String, default: '' },
  pvRecLabel: { type: String, default: '' },
  pvRecFrom: { type: String, default: '' },
  pvRecReason: { type: String, default: '' },
  pvSelected: { type: Boolean, default: false },
  pvCanPick: { type: Boolean, default: false },
  pvFootHint: { type: String, default: '' },
  pvTabs: { type: Array, default: () => [] },
  pvKinds: { type: Array, default: () => [] },
})

const emit = defineEmits(['close', 'copy-sql', 'set-tab', 'set-kind', 'pick', 'unpick'])

/* 🔴 六个**同名薄壳**（⛔ 别内联成 `$emit('x')`）：结构检查按表达式字面找
   `@click="setPvTab(t.key)"` / `@click="copyPvSql"` / `@click="pvPick"` 这些绑定。 */
function closePreview() { emit('close') }
function copyPvSql() { emit('copy-sql') }
function setPvTab(k) { emit('set-tab', k) }
function setPvKind(k) { emit('set-kind', k) }
function pvPick() { emit('pick') }
function pvUnpick() { emit('unpick') }

/* ── ECharts 实例：只在这里 ─────────────────────────────────────────────── */
const pvChartEl = ref(null)
let _dispose = null

function unmount() {
  if (_dispose) { _dispose(); _dispose = null }
}

async function mount(opt) {
  unmount()
  if (!opt) return
  /* ⚠️ 图必须**在容器真的显示出来之后**才 init（`v-if` 换 Tab / 换类型时容器是新建的），
     否则 ECharts 拿到的宽高是 0 ⇒ 画出来是一条缝，而且不报错。 */
  await nextTick()
  if (!pvChartEl.value) return
  _dispose = mountOption(pvChartEl.value, opt)
}

/* 关弹窗 / 整屏卸载时必须把实例放掉 —— 留着它，下次 `init` 落在同一份没 dispose 的实例上，
   只丢一行 console 警告。 */
onBeforeUnmount(unmount)

defineExpose({ mount, unmount })
</script>
