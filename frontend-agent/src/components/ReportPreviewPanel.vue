<template>
  <div class="rpt-prev">
    <div class="rpt-prev-head">
      <b>{{ previewOut.title || '预览' }}</b>
      <span class="tk-dim">{{ previewOut.narrative_note
        || '只核对数与图；不生成文件、不发信，文字叙述在生成报告时写。' }}</span>
    </div>
    <!-- 🆕 批 4（规格 S4-1）：数值校验是**三态**，⛔ 别合并成一句。
         ① 跑了、有告警 ⇒ 橙色条（不阻断：正文照原样，导出不被拦）；
         ② 跑了、没写出来 ⇒ 说清原因 + 说清"核对没做"；
         ③ 没跑 ⇒ 明说"核对没执行"，并给一个当场跑一次的入口。 -->
    <div v-if="previewOut.narrative_ran && (previewOut.narrative_warnings || []).length"
         class="rpt-gaps">
      <b>数值校验：{{ previewOut.narrative_warnings.length }} 章有可疑数字</b>
      <div>{{ previewOut.narrative_warnings.join('；') }}</div>
      <div class="tk-dim">只是提示：正文照原样保留、导出不被拦 —— 以表格里的数为准。</div>
    </div>
    <div v-else-if="previewOut.narrative_ran && previewOut.narrative_error" class="rpt-gaps">
      <b>叙述没写成</b>：{{ previewOut.narrative_error }} —— 因此<b>数值核对没有做</b>。
    </div>
    <div v-else-if="previewOut.narrative_ran" class="rpt-hint">
      叙述已写；逐章数值核对<b>通过</b>（没有"在本章数据里找不到出处"的数字）。
    </div>
    <div v-else class="rpt-hint">
      ⓘ 这一跑<b>没有写叙述</b> ⇒ <b>数值核对没有执行</b>。
      <button type="button" class="tk-btn rpt-prev-narrbtn" :disabled="previewing"
              @click="previewNow(true)">连叙述一起预览（调一次模型，约 20~45s）</button>
    </div>
    <div v-if="previewOut.gaps && previewOut.gaps.length" class="rpt-gaps">
      <b>缺数据（{{ previewOut.gaps.length }} 处）</b>：{{ previewOut.gaps.join('；') }}
    </div>
    <div v-if="previewOut.chart_failures && previewOut.chart_failures.length" class="rpt-gaps">
      <b>图表没画出来</b>：{{ previewOut.chart_failures.join('；') }}
      <br /><span class="tk-dim">可在下面那个槽位点「指定画图用哪几列」自己点名，不必等生成完再看。</span>
    </div>
    <!-- 🆕 2026-11-04：填了统计区间、但这些指标没声明时间列 ⇒ 区间对它们不生效。
         🔴 不说就是"我配了区间，报告还是全量"，而两处都不报错。 -->
    <div v-if="previewOut.range_unapplied && previewOut.range_unapplied.length" class="rpt-gaps">
      <b>统计区间对这些指标不生效</b>（没有声明时间列，仍按各自的默认口径取数）：{{ previewOut.range_unapplied.join('、') }}
    </div>
    <div v-for="(sec, si) in blocks" :key="'pv' + si" class="rpt-prev-sec">
      <div class="rpt-prev-h">{{ sec.heading }}</div>
      <!-- 🆕 批 4（规格 S4-2）：告警**行内**贴在那一章下面，⛔ 不删原文、⛔ 不整块抹掉。 -->
      <div v-if="previewWarnOf(sec.heading)" class="rpt-prev-warn">
        本章叙述里有数字在数据里找不到出处：{{ previewWarnOf(sec.heading) }}
      </div>
      <div v-if="sec.narrative" class="rpt-prev-narr">{{ sec.narrative }}</div>
      <!-- 🆕 2026-11-04：示意图就地画出来（与对话屏同一份 `v-mermaid`）。
           🔴 渲染失败时它**保留代码块**，不换成红色报错图 —— 那份指令的
           既有降级行为，这里⛔ 别自己另写一套。 -->
      <div v-if="sec.diagram" class="rpt-prev-narr rpt-prev-mmd"
           v-html="mmdHtml(sec.diagram)" v-mermaid></div>
      <div v-for="(b, bi) in sec.blocks" :key="'pvb' + si + '-' + bi" class="rpt-prev-slot">
        <div class="rpt-prev-label">
          {{ b.label }}<span v-if="b.metric" class="tk-dim"> · {{ b.metric }}</span>
        </div>
        <div v-if="!b.ok" class="rpt-prev-gap">缺数据：{{ b.reason }}</div>
        <template v-else>
          <!-- 🆕 BR-6：上期对比。🔴 只在**真比得了**时后端才给这个键
               （签名不同 / 上期是文本 / 同一期跑两遍 ⇒ 没有这行），
               ⛔ 前端不许自己拿两列数去凑一个"变化"。 -->
          <div v-if="b.compare" class="rpt-prev-cmp">
            上期对比 ·「{{ b.compare.column }}」：{{ b.compare.prev_period || '上一次' }}
            {{ cmpNum(b.compare.prev) }} → 本次 {{ cmpNum(b.compare.cur) }}，
            <span v-if="b.compare.delta === null">上期为 0，不计算变化率</span>
            <span v-else>变化 {{ (b.compare.delta > 0 ? '+' : '') + Number(b.compare.delta).toFixed(1) }}%</span>
          </div>
          <!-- 🆕 批 3：**只出图**且图画出来了 ⇒ 预览不画这张表（与出件同口径）。
               图没画出来时 `chart_key` 是空串，仍显示表 —— 服务端也是这么回落的。 -->
          <table v-if="b.columns && b.columns.length && !(b.output === 'chart' && b.chart_key)"
                 class="rpt-prev-tbl">
            <thead><tr><th v-for="(c, ci) in b.columns" :key="ci">{{ c }}</th></tr></thead>
            <tbody>
              <tr v-for="(row, ri) in b.rows" :key="ri">
                <td v-for="(cell, ci) in row" :key="ci">
                  {{ cell === null || cell === '' ? '—' : cell }}
                </td>
              </tr>
            </tbody>
          </table>
          <div v-if="b.row_count > (b.rows || []).length" class="tk-dim">
            只显示前 {{ (b.rows || []).length }} 行（执行器返回 {{ b.row_count }} 行）
          </div>
          <img v-if="b.chart_key && previewOut.images[b.chart_key]"
               class="rpt-prev-img" :src="previewOut.images[b.chart_key]"
               :alt="b.label + ' 图表'" />
          <!-- 🔴 没图就说"没有图"：⛔ 沉默会让用户以为是没加载完。 -->
          <div v-else class="tk-dim rpt-prev-nochart">这个槽位没有图（没声明维度或推不出轴）。</div>
          <!-- 🆕 2026-11-05：**先查数、再指定列**。用户原话：「能不能先去查询，
               然后让用户先去指定好对应的列……不能说是生成报告之后再去暴露问题」。
               🔴 只对单指标槽位开放：多指标槽位的数据集固定是「指标 / 值」两列。 -->
          <div v-if="!b.parts && b.ok && b.columns && b.columns.length" class="rpt-colmap">
            <button type="button" class="tk-btn" @click.stop="openColEdit(b)">
              {{ colEditKey === colKeyOf(b) ? '收起列映射' : '指定画图用哪几列' }}
            </button>
            <span v-if="colMapHintOf(b)" class="tk-dim rpt-colmap-cur">{{ colMapHintOf(b) }}</span>
            <div v-if="colEditKey === colKeyOf(b)" class="rpt-colmap-box">
              <label>图型
                <select :value="colDraft.kind" @change="onColKind($event.target.value)">
                  <option v-for="o in slotKindOptions" :key="o.value" :value="o.value">
                    {{ o.label }}
                  </option>
                </select>
              </label>
              <label>横轴 / 分类列
                <select v-model="colDraft.x">
                  <option value="">（请选择）</option>
                  <option v-for="c in b.columns" :key="'x' + c" :value="c">{{ c }}</option>
                </select>
              </label>
              <label v-if="colDraft.kind === 'heatmap'">纵轴分类列
                <select v-model="colDraft.group">
                  <option value="">（请选择）</option>
                  <option v-for="c in b.columns" :key="'g' + c" :value="c">{{ c }}</option>
                </select>
              </label>
              <label v-if="colDraft.kind === 'map'">地图包
                <select v-model="colDraft.map">
                  <option value="">（请选择）</option>
                  <option v-for="m in mapOptions" :key="m.key" :value="m.key">
                    {{ m.city }}（{{ m.key }}）
                  </option>
                </select>
              </label>
              <div class="rpt-colmap-series">
                <span class="tk-dim">数值列（最多 {{ maxSeriesOf(colDraft.kind) }} 个）</span>
                <label v-for="c in numColsOf(b)" :key="'s' + c" class="rpt-colmap-chk">
                  <input type="checkbox"
                         :checked="(colDraft.series || []).indexOf(c) >= 0"
                         :disabled="(colDraft.series || []).indexOf(c) < 0
                           && (colDraft.series || []).length >= maxSeriesOf(colDraft.kind)"
                         @change="toggleColSeries(c)" /> {{ c }}
                </label>
                <span v-if="!numColsOf(b).length" class="tk-dim">
                  结果集里没有识别到数值列，先确认指标口径。
                </span>
              </div>
              <div class="rpt-colmap-act">
                <button type="button" class="tk-btn primary" @click="applyColEdit(b)">
                  用这些列重画
                </button>
                <span class="tk-dim">改完会立刻重新取一次数并预览。</span>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- 🆕 批 5（规格 S4-4）：预览页底部两个出口。
         🔴 审计详情是**已有**那个弹窗（批 D），⛔ 不另开一份"预览版审计"：
         它读的就是运行记录，而一次没生成的预览根本没有运行记录。 -->
    <div class="rpt-prev-foot">
      <button type="button" class="tk-btn" @click="openExportCfg">导出配置</button>
      <button type="button" class="tk-btn" :disabled="!lastRunId"
              @click="lastRunId && openAuditById(lastRunId)">审计详情</button>
      <span v-if="!lastRunId" class="tk-dim">
        先「先试一次」生成一次，才有运行记录可审计
      </span>
    </div>
  </div>
</template>

<script setup>
/* 「预览面板」—— 从 `ReportsView.vue` 拆出来的**第十一块**（拆壳，2026-11-07）。
 * 它画的是「预览 / 先试一次」回来的整段结果：标题与三态数值校验、缺数据/图表/区间三类
 * 说明、逐章叙述与示意图、逐槽位的表格与图、**列映射编辑器**、底部两个出口。
 *
 * 🔴 搬的是**画**：`previewOut` / `blocks`（父屏 `previewBlocks`）/ `previewing` /
 * `lastRunId` / 列映射的 `colEditKey` + `colDraft` / `mapOptions` / `slotKindOptions`
 * 全在父屏算好传进来。
 *
 * ⚠️ 七个方法做成同名薄壳（`previewNow` / `openColEdit` / `onColKind` / `toggleColSeries` /
 * `applyColEdit` / `openExportCfg` / `openAuditById`）：结构检查按表达式字面找
 * 「连叙述一起预览」那颗与「指定画图用哪几列」那颗的绑定，⛔ 别内联成 `$emit('x')`。⛔ 列映射的**状态机**（`openColEdit` / `onColKind` / `toggleColSeries` /
 * `applyColEdit` / `saveBlockChart`）留在父屏：它写的是 `planCharts` / `wizSlotMeta`，
 * 且「改完立刻 `await previewNow(false)` 重查」那条判据钉在父屏函数体里。
 *
 * 🔴 六个只读函数走**函数 props**（`colKeyOf` / `colMapHintOf` / `numColsOf` /
 * `maxSeriesOf` / `cmpNum` / `mmdHtml` / `previewWarnOf`）：`colMapHintOf` 依赖父屏的
 * `struct` / `planCharts` / `wizSlotMeta` / `cur`（"当前：跟随模板 / 图型 · 横轴 …"那一行），
 * 拷一份进子件必然与父屏漂开 ⇒ 单一实现只能留父屏。
 * ⚠️ `SLOT_KIND_OPTIONS` 在子件叫 `slotKindOptions`（prop），父屏那个 `const` 名字不变 ——
 * `reports_struct_check.js` 要按 `const SLOT_KIND_OPTIONS = [` 抠那份清单比对图型集合。
 */
const props = defineProps({
  /** 预览响应原文（父屏 `previewOut`）。 */
  previewOut: { type: Object, required: true },
  /** 父屏 `previewBlocks`：普通槽位一块，多指标槽位按 `parts` 拆成多块。 */
  blocks: { type: Array, default: () => [] },
  /** 有预览请求在飞 ⇒「连叙述一起预览」那颗要灰。 */
  previewing: { type: Boolean, default: false },
  /** 最近一次运行记录 id（空串 ⇒ 审计入口灰着并给原因）。 */
  lastRunId: { type: String, default: '' },
  /** 正在编辑列映射的块键（`章节.槽位`；空串 = 都收起）。 */
  colEditKey: { type: String, default: '' },
  /** 列映射草稿（图型 / 横轴 / 分组 / 数值列 / 地图包）。 */
  colDraft: { type: Object, default: () => ({ kind: 'bar', x: '', group: '', series: [], map: '' }) },
  /** 已装的地图包（父屏 `mapOptions`）。 */
  mapOptions: { type: Array, default: () => [] },
  /** 图型下拉的选项（父屏 `const SLOT_KIND_OPTIONS`）。 */
  slotKindOptions: { type: Array, default: () => [] },
  /** 块键 = `章节.槽位`（与服务端 `slot_key` 同形）。 */
  colKeyOf: { type: Function, required: true },
  /** 这个槽位当前画图口径的一行说明。 */
  colMapHintOf: { type: Function, required: true },
  /** 结果集里看起来是数值的列。 */
  numColsOf: { type: Function, required: true },
  /** 各图型最多几根数值列。 */
  maxSeriesOf: { type: Function, required: true },
  /** 后端 `_fmt_num` 的同一口径。 */
  cmpNum: { type: Function, required: true },
  /** Mermaid 源码 → 可 `v-html` 的 HTML。 */
  mmdHtml: { type: Function, required: true },
  /** 某章的数值核对告警（只回"数字那段"）。 */
  previewWarnOf: { type: Function, required: true },
})

const emit = defineEmits([
  'preview', 'open-col-edit', 'col-kind', 'toggle-series', 'apply-col-edit',
  'export-cfg', 'audit',
])

function previewNow(narrative) { emit('preview', narrative) }
function openColEdit(b) { emit('open-col-edit', b) }
function onColKind(kind) { emit('col-kind', kind) }
function toggleColSeries(col) { emit('toggle-series', col) }
function applyColEdit(b) { emit('apply-col-edit', b) }
function openExportCfg() { emit('export-cfg') }
function openAuditById(id) { emit('audit', id) }
</script>
