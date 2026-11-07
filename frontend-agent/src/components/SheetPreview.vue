<template>
  <!-- 🔴 纯展示：不 fetch、不 import SheetJS、不持有 blob URL（模型由 `lib/sheet.js` 给）。
       ⛔ 单元格一律 `{{ }}` 插值 —— 上传的表格里一个 `<img onerror=…>` 字符串必须
       原样显示成**文字**，⛔ 不能变成元素。这一屏**0 处 `v-html`**（结构判据 Ⓕ30 钉着）。
       🆕 2026-11-07：唯一新增的交互是"点一格、改这一格"，写回仍由父屏
       （`FilesView` → 服务端 `PUT …/cell`）负责 —— 这里**不拼 URL、不发请求**。 -->
  <div class="pv-sheet">
    <div class="pv-sheet-tabs" v-if="model.sheets.length > 1">
      <button v-for="(s, i) in model.sheets" :key="s.name" type="button"
              class="tk-btn" :class="{ on: i === active }" @click="active = i">
        {{ s.name }}
      </button>
    </div>
    <div class="pv-sheet-note" v-if="model.omittedSheets">
      另有 {{ model.omittedSheets }} 张工作表没有列出来 —— 要看请下载原件。
    </div>
    <!-- 截断要**说出来**（静默少几行 == 用户以为表就这么长）。 -->
    <div class="pv-sheet-note" v-if="cur && (cur.truncatedRows || cur.truncatedCols)">
      只显示了前 {{ cur.rows.length }} 行 / {{ cur.cols.length }} 列
      （共 {{ cur.rowsTotal }} 行 / {{ cur.colsTotal }} 列）—— 其余请下载原件。
    </div>
    <div class="pv-sheet-note err" v-if="err">{{ err }}</div>
    <div class="pv-sheet-wrap" v-if="cur">
      <table v-if="!cur.empty">
        <thead>
          <tr>
            <th class="rn"></th>
            <th v-for="(c, i) in cur.cols" :key="i">{{ c }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, ri) in cur.rows" :key="ri">
            <th class="rn">{{ cur.rowNumbers[ri] }}</th>
            <td v-for="(cell, ci) in row" :key="ci"
                :class="{ 'cell-on': editable && !saving }"
                :title="cellTitle(cell, ri, ci)"
                @click="begin(ri, ci)">
              <input v-if="isEditing(ri, ci)" v-focus class="pv-cell-edit"
                     v-model="edit.draft" spellcheck="false"
                     :disabled="saving"
                     @keydown.enter.prevent="commit()"
                     @keydown.esc.prevent="cancel()"
                     @blur="onBlur()">
              <template v-else>{{ cell.v }}</template>
            </td>
          </tr>
        </tbody>
      </table>
      <!-- 工作表在、只是没内容 —— ⛔ 不是"解析失败"，也不是 `none`（那一档是"工作簿里没有表"）。 -->
      <div v-else class="pv-sheet-note">这张表是空的。</div>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'

/* `onSave` 是**函数 prop**（不是事件）—— 理由只有一个：输入框要**等结果**再关。
   用 `emit('save')` 收不到"成没成"，失败时输入框只能关掉、用户刚打的字当场没了；
   而事件 + 父屏回灌状态（`saving` / `err` 再传回来）要三份状态两地同步。
   父屏只需要 `async ({sheet, cell, value}) => row`，失败就 throw。 */
const props = defineProps({
  model: { type: Object, required: true },
  editable: { type: Boolean, default: false },
  onSave: { type: Function, default: null },
})

const active = ref(0)
/* 换一份文件 ⇒ 回到第一张表。不做的话，上一份停在第 3 张、这一份只有 1 张时，
   下面那个 `cur` 会是 undefined ⇒ 整块空白（而数组本身没问题）。 */
watch(() => props.model, () => { active.value = 0 })

const cur = computed(() => props.model.sheets[active.value])

const edit = ref(null)      // { ri, ci, cell, base, draft }
const saving = ref(false)
const err = ref('')

/* 输入框出现即聚焦（`script setup` 里叫 `vFocus` 的变量会被当成指令 `v-focus`）。
   ⚠️ 每次都是**新元素**（`v-if` 换的就是它），所以 `mounted` 只会跑一次。 */
const vFocus = { mounted: (el) => el.focus() }

function isEditing(ri, ci) {
  return !!edit.value && edit.value.ri === ri && edit.value.ci === ci
}

/** 单元格坐标（`B12` 这样）—— 🔴 用模型里的**绝对**列字母与行号，⛔ 不用 `ri + 1`：
 *  表格可能从 B3 开始（模型带着 `colStart` / `rowStart` 一起给的）。 */
function refOf(sheet, ri, ci) {
  return String(sheet.cols[ci]) + String(sheet.rowNumbers[ri])
}

function cellTitle(cell, ri, ci) {
  if (props.editable) {
    const r = refOf(cur.value, ri, ci)
    return (cell.title ? cell.title + '\n' : '') + `单击可直接改这一格（${r}）`
  }
  return cell.title || null
}

function begin(ri, ci) {
  if (!props.editable || saving.value || !cur.value || cur.value.empty) return
  if (isEditing(ri, ci)) return
  const cell = cur.value.rows[ri][ci]
  // 🔴 回填的是**未格式化**的值（`cell.raw`），⛔ 不是显示的 `cell.v`：
  // 显示串可能是 "1,234.50" / "2026/11/7"，写回去就变成了文本。
  edit.value = { ri, ci, cell, base: cell.raw, draft: String(cell.raw ?? '') }
  err.value = ''
}

function cancel() {
  edit.value = null
  err.value = ''
}

/* Enter 与 blur 都会走到这里（Enter 之后浏览器还会补一次 blur）⇒ 两道闸：
   ① `edit` 已经空 ⇒ 什么都不做；② `saving` 期间不重复提交。 */
async function onBlur() {
  if (saving.value) return
  await commit()
}

async function commit() {
  const e0 = edit.value
  if (!e0 || saving.value || !cur.value) return
  if (String(e0.draft) === String(e0.base ?? '')) {   // 没改 ⇒ 不发请求
    edit.value = null
    return
  }
  if (!props.onSave) { edit.value = null; return }
  saving.value = true
  err.value = ''
  const sheet = cur.value.name
  const cell = refOf(cur.value, e0.ri, e0.ci)
  const value = String(e0.draft)
  try {
    await props.onSave({ sheet, cell, value })
    /* 写成功了才关输入框。⚠️ 这里就地改模型（`v` / `title` / `raw`）而不是让父屏重解析：
       重解析会把页签弹回第一张（`watch(props.model)` 那条），而用户刚在另一张表上改的。
       代价如实记着：这一格此后显示的是**写入的原值**，不再带原来的数字格式
       （要恢复格式，刷新 / 重新打开这一份即可）。 */
    e0.cell.v = value
    e0.cell.title = ''
    e0.cell.raw = value
    edit.value = null
  } catch (e) {
    // 🔴 失败**留在输入框里**（用户刚打的字是最贵的东西）。服务端那句人话优先。
    err.value = (e && e.message) || '保存失败'
  } finally {
    saving.value = false
  }
}
</script>
