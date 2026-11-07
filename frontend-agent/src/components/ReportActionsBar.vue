<template>
  <div class="rpt-actions rpt-actions-bar">
    <!-- 校验摘要只对"真会挡住保存"的事亮红：槽位留空是**合法结果**。
         🆕 2026-11-01（用户：「后下角三个操作按钮是不是也需要参考下我发的代码」，
         指原型 `config.jsx` 的 `.actionbar`）：左侧从"一行灰字"改成**带底的状态药丸**，
         图标与配色都由 `precheck.tone` 驱动 —— 纯文字时它和按钮组同高，看不出是
         "一个结论"还是"又一段说明"。 -->
    <div class="rpt-precheck" :class="precheck.tone">
      <!-- 🆕 2026-11-06：图标跟着**档**走（绿=勾 / 黄=警示 / 红=警示）——
           ⛔ 只换底色不换图标：屏上会出现"绿底 + 信息圈"，两处各说各的。 -->
      <span class="rpt-precheck-i" aria-hidden="true"
            v-html="precheck.tone === 'ok' ? Icons.check : Icons.alert"></span>
      <span class="rpt-precheck-t">{{ precheck.text }}</span>
      <span v-if="precheck.warn" class="rpt-precheck-w">{{ precheck.warn }}</span>
    </div>
    <div class="rpt-footacts">
      <button class="tk-btn" :disabled="running" @click="runNow">
        <span v-html="Icons.play"></span> {{ running ? '正在生成…' : '先试一次' }}
      </button>
      <!-- 🆕 预览：只取数 + 画图，不落运行记录、不导出、不发信。
           用户之前的原话是「我到现在没有看到任何的图表」—— 生成后只有一行回执，
           内容要去「文件」屏下载才看得见 ⇒ 这一屏必须能直接看数与图。 -->
      <!-- 🔴 必须**显式传 `false`**：`@click="previewNow"` 会把 MouseEvent 当参数，
           于是每次预览都去调一次模型（20~45s），而用户以为只是看看数。 -->
      <!-- 🆕 2026-11-01（原型 `.ab-right`）：三颗都是**有框的按钮**、各带一枚图标，
           主次由"保存实心"表达。上一版把预览做成纯文字来拉开三档 ——
           结果是它在按钮组里像一句标签，用户会以为**点不动**（原型里它不是这样）。 -->
      <button class="tk-btn" :disabled="running || previewing"
              @click="previewNow(false)">
        <span v-html="Icons.doc"></span> {{ previewing ? '正在预览…' : '预览（不发信）' }}
      </button>
      <button v-if="canPlan && editing" class="tk-btn" @click="cancelEdit">取消编辑</button>
      <!-- 🔴 阻断时**直接禁用**（结构不合法 / 周期没填）：让用户点了、等 400、
           再从红字里反推，比按钮灰着更慢 —— 原因就写在旁边那行红字里。 -->
      <button v-if="canPlan" class="tk-btn primary" :disabled="saving || checkBlocked"
              @click="save">
        <span v-html="Icons.save"></span>
        {{ saving ? '正在保存…' : (editing ? '保存修改' : '保存为定期计划') }}
      </button>
    </div>
  </div>
</template>

<script setup>
/* 「右栏操作条」—— 从 `ReportsView.vue` 拆出来的**第四块**（拆壳，2026-11-07）。
 *
 * 它横跨整个右栏、落在右栏底部（不滚），底必须不透明（`--c-surface`）：
 * 没底时下面的输入框会透上来。⚠️ 这些都靠**父屏**决定它挂在哪
 * （`.rpt-editor-scroll` 外面、`.rpt-editor-cols` 之后）—— 结构检查里
 * "它不在 `.rpt-editor-main` 里"那一半在拆完之后**看不见父屏的层层包裹**了，
 * 所以父屏那一半另有一条判据盯着（见 `reports_struct_check.js`）。
 *
 * 🔴 搬的是**画**：`runNow` / `previewNow` / `cancelEdit` / `save` 的实现全在父屏，
 * 这里只有同名薄壳 —— ⛔ 别内联成 `$emit('x')`：结构检查按表达式字面找
 * `@click="previewNow(false)"` 这类绑定（那条"必须显式传 false"的红线就在里面）。
 */
import { Icons } from './icons.js'

defineProps({
  /** `{ tone: 'ok'|'warn'|'bad', text, warn }` —— 左栏那颗状态药丸的全部内容。 */
  precheck: { type: Object, default: () => ({ tone: 'ok', text: '', warn: '' }) },
  running: { type: Boolean, default: false },
  previewing: { type: Boolean, default: false },
  saving: { type: Boolean, default: false },
  /** 校验挡住了保存（结构不合法 / 周期没填）⇒ 按钮灰着，原因在药丸里。 */
  checkBlocked: { type: Boolean, default: false },
  editing: { type: Boolean, default: false },
  canPlan: { type: Boolean, default: false },
})

const emit = defineEmits(['run', 'preview', 'cancel-edit', 'save'])

function runNow() { emit('run') }
function previewNow(force) { emit('preview', force) }
function cancelEdit() { emit('cancel-edit') }
function save() { emit('save') }
</script>
