<template>
  <Teleport to="body">
    <div class="rpt-exp-mask" role="dialog" aria-modal="true"
         aria-label="导出配置">
      <div class="rpt-exp">
        <div class="rpt-exp-head">
          <b>导出配置</b>
          <span class="tk-dim">这次导出用；不改模板</span>
          <button type="button" class="tk-btn rpt-pv-x" aria-label="关闭导出配置"
                  @click="$emit('close')">×</button>
        </div>

        <div class="rpt-exp-body">
          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">版式</label>
            <div class="rpt-exp-row">
              <label v-for="o in layouts" :key="o.key" class="rpt-exp-opt">
                <input type="radio" name="rpt-exp-lay" :value="o.key"
                       v-model="layout" :disabled="busy" />
                {{ o.label }}
              </label>
            </div>
            <p class="rpt-exp-note">
              brief / official 只在 docx 里完整生效（字体、编号、落款）；选它们时 PDF 会灰掉。
            </p>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">格式</label>
            <div class="rpt-exp-row">
              <label v-for="o in formats" :key="o.key" class="rpt-exp-opt">
                <input type="radio" name="rpt-exp-fmt" :value="o.key"
                       v-model="fmt" :disabled="busy || !fmtOk(o.key)" />
                {{ o.label }}
              </label>
            </div>
            <p v-if="fmtWhy" class="rpt-exp-note warn">{{ fmtWhy }}</p>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">文档附属</label>
            <label class="rpt-exp-opt">
              <input type="checkbox" checked disabled /> 自动目录
              <span class="tk-dim">— 全仓没有目录域（TOC），勾了也只会得到一份没有目录的文档</span>
            </label>
            <label class="rpt-exp-opt">
              <input type="checkbox" v-model="range" /> 每章追加数据区间
            </label>
            <label class="rpt-exp-opt">
              <input type="checkbox" disabled /> 文末审计摘要
              <span class="tk-dim">— 文档侧没有这块渲染，审计摘要在「审计详情」里看</span>
            </label>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">落款（brief / official 才出现）</label>
            <div class="rpt-exp-row">
              <input class="rpt-in" v-model="unit" maxlength="40"
                     placeholder="出具单位（留空 = 空间名）" aria-label="出具单位" />
              <span class="tk-dim">报告日期：运行时刻自动写，不可改</span>
            </div>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-lb">告警输出策略</label>
            <div class="rpt-exp-row">
              <label class="rpt-exp-opt">
                <input type="radio" name="rpt-exp-warn" value="1" v-model="warnDoc" />
                文档内追加
              </label>
              <label class="rpt-exp-opt">
                <input type="radio" name="rpt-exp-warn" value="0" v-model="warnDoc" />
                仅页面
              </label>
            </div>
          </div>

          <div class="rpt-exp-grp">
            <label class="rpt-exp-opt">
              <input type="checkbox" disabled /> 保存为计划
              <span class="tk-dim">
                — 写计划的路径只有右栏那一份载荷；在这里再存一次 = 第二份要各自维护的载荷
              </span>
            </label>
          </div>
        </div>

        <div class="rpt-exp-foot">
          <span class="tk-dim rpt-exp-sum">{{ summary }}</span>
          <button type="button" class="tk-btn" @click="$emit('close')">取消</button>
          <button type="button" class="tk-btn" :disabled="busy" @click="$emit('preview')">
            预览生成
          </button>
          <button type="button" class="tk-btn rpt-pv-pick" :disabled="busy"
                  @click="$emit('confirm')">确认导出</button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup>
/* 「导出配置」弹窗 —— 从 `ReportsView.vue` 拆出来的**第二块**（拆壳，2026-11-07）。
 *
 * 🔴 拆的是**画**，不是**发**：`expTouched`（"有没有碰过这个弹窗"）与两条发送路径
 * （`expPreview` → `previewNow()` / `expConfirm` → `runNow()`）**留在父屏**。
 * 那三个东西决定的是"请求里带不带版式/格式"，与这个弹窗渲染成什么样无关；
 * 搬进来反而会让"唯一一份生成载荷"多一个出口。
 *
 * 六个可编辑值走 `defineModel`（Vue 3.5 稳定 API）：弹窗内部的 `v-model` 因此与
 * 搬走之前逐字一致，⛔ 没有改成 `:value` + `@change` —— 那会把每一处绑定
 * 重写一遍，而结构检查正是按这些表达式判断"控件还接在同一个变量上"。
 *
 * ⚠️ 新增/搬动这一节时**同批**把它加进 `checks/reports_struct_check.js` 的 `SOURCES`。
 */
defineProps({
  /** 词表由父屏给：`EXP_FORMATS` 在计划的格式下拉里也有一份消费点，⛔ 不在这里另抄。 */
  layouts: { type: Array, default: () => [] },
  formats: { type: Array, default: () => [] },
  busy: { type: Boolean, default: false },
  /** 非 docx 能不能选（口径与后端 `REPORT_FORMATS` 一致，函数住在父屏）。 */
  fmtOk: { type: Function, required: true },
  /** 灰着的原因（空串 = 没有原因要说）。 */
  fmtWhy: { type: String, default: '' },
  /** 底部那一行"这次导出会得到什么"。 */
  summary: { type: String, default: '' },
})
defineEmits(['close', 'preview', 'confirm'])

const layout = defineModel('layout', { type: String, default: 'plain' })
const fmt = defineModel('fmt', { type: String, default: 'docx' })
const range = defineModel('range', { type: Boolean, default: true })
const warnDoc = defineModel('warnDoc', { type: String, default: '1' })
const unit = defineModel('unit', { type: String, default: '' })
</script>
