<template>
  <!-- 🔴 纯展示：不 fetch、不 import SheetJS、不持有 blob URL（模型由 `lib/sheet.js` 给）。
       ⛔ 单元格一律 `{{ }}` 插值 —— 上传的表格里一个 `<img onerror=…>` 字符串必须
       原样显示成**文字**，⛔ 不能变成元素。这一屏**0 处 `v-html`**（结构判据 Ⓕ30 钉着）。 -->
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
                :title="cell.title || null">{{ cell.v }}</td>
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

const props = defineProps({ model: { type: Object, required: true } })

const active = ref(0)
/* 换一份文件 ⇒ 回到第一张表。不做的话，上一份停在第 3 张、这一份只有 1 张时，
   下面那个 `cur` 会是 undefined ⇒ 整块空白（而数组本身没问题）。 */
watch(() => props.model, () => { active.value = 0 })

const cur = computed(() => props.model.sheets[active.value])
</script>
