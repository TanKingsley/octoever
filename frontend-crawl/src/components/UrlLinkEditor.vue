<!-- 入口链接「字段网格」（DataSourceDetailDrawer 行内编辑/顶部新增共用，2026-09-08）。
     纯字段区，不带头尾 chrome：外层由父级按“行内展开 / 顶部新增卡”两种形态包裹，避免两处重复一套字段。
     表单数据 = 父级传入的响应式 urlForm 对象（此处仅改其字段，不改引用）；保存/取消由父级按钮触发。
     样式：字段区布局走 .form-grid/.form-group（既有），紧凑间隔由父级 .url-edit-fields 收窄；类全在 crawl.css。 -->
<template>
  <div class="url-edit-block">
    <div class="form-grid url-edit-fields">
      <div class="form-group full">
        <label class="form-label"><span>URL <span class="req">*</span></span></label>
        <input class="form-input mono" :class="{ 'req-invalid': missing }" data-req="ds-url" v-model="form.url"
               placeholder="https://…" />
        <div v-if="missingText" class="field-err">{{ missingText }}</div>
      </div>
      <div class="form-group">
        <label class="form-label"><span>链接描述</span></label>
        <input class="form-input" v-model="form.url_desc" placeholder="如：新闻列表页" />
      </div>
      <div class="form-group">
        <label class="form-label"><span>链接类型</span></label>
        <select class="form-select" v-model="form.url_type">
          <option v-for="(l, k) in URL_TYPE_LABEL" :key="k" :value="k">{{ l }}</option>
        </select>
      </div>
      <div class="form-group">
        <label class="form-label"><span>关联模板</span>
          <span class="form-hint" style="font-weight:400;display:inline">血缘标记，随建源下落</span>
        </label>
        <select class="form-select" v-model="form.template_id">
          <option value="">不关联</option>
          <option v-for="t in templates" :key="t.id" :value="t.id">{{ t.builtin ? '内置·' : '自定义·' }}{{ t.name }}</option>
        </select>
      </div>
      <div class="form-group">
        <label class="form-label"><span>备注</span></label>
        <input class="form-input" v-model="form.remark" maxlength="200" placeholder="如：改版后该栏目路径变化" />
      </div>
      <div class="form-group">
        <label class="form-label"><span>栏目类型</span>
          <span class="form-hint" style="font-weight:400;display:inline">可空；跨站装配据此筛选</span>
        </label>
        <ColTypeField v-model="form.col_type" :options="colOptions" placeholder="如：经济（可留空）" />
      </div>
      <div class="form-group">
        <label class="form-label"><span>渲染方式</span>
          <span class="form-hint" style="font-weight:400;display:inline">覆盖站点风控；仅本链接</span>
        </label>
        <!-- v0.88 入口链接级渲染覆盖：存成 fetch_override（后端只收 render/render_scope）。
             「继承站点默认」= 不发该键（逐字节沿用站点档），这是默认档，⛔ 别把空对象当"关闭"。 -->
        <select class="form-select" v-model="renderMode" title="该入口链接的渲染方式：继承站点默认 / 关闭 / 全部页面（列表+详情）/ 仅列表页">
          <option value="">继承站点默认</option>
          <option value="off">关闭渲染（静态抓取）</option>
          <option value="all">全部页面（列表 + 详情）</option>
          <option value="list_only">仅列表页</option>
        </select>
      </div>
      <div class="form-group">
        <label class="chk-row"><input type="checkbox" v-model="form.enabled" /> 启用</label>
      </div>
    </div>
    <!-- v0.49.1 入口链接级解析覆盖：新增卡 / 行内编辑共用（form.parse_override 由父级 urlForm 保证存在） -->
    <div class="url-edit-po">
      <ParseOverrideField v-model="form.parse_override" :seed="form.url || ''" :verify-draft="verifyDraft" />
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { URL_TYPE_LABEL } from '../stores/dataSources.js'
import ColTypeField from './ColTypeField.vue'
import ParseOverrideField from './ParseOverrideField.vue'

const props = defineProps({
  form: { type: Object, required: true },         // 字段对象（父级 urlForm）
  colOptions: { type: Array, default: () => [] },  // 栏目类型建议词（词表 ∪ 本站实标）
  templates: { type: Array, default: () => [] },   // 关联模板目录（血缘下拉）
  missing: { type: [Boolean, String], default: false },  // URL 就地错误：真值→红框；字符串→额外就地文案
  /* 「验一下」草稿组装函数（可选）：由父级（详情抽屉）给 —— 只有它知道本站域名范围；
     本组件只做透传，null 时按钮自隐。 */
  verifyDraft: { type: Function, default: null },
})
/* missing 为字符串时展示就地文案（URL 非空但非法，如非 http(s)） */
const missingText = computed(() => (typeof props.missing === 'string' ? props.missing : ''))

/* 渲染方式（fetch_override）——**一个下拉映射整个块**，因为它只有三种"有效形态"：
   继承（键不写）/ 关（render:''）/ 开（render:'playwright' + render_scope）。
   🔴 `render:''` 与"没声明"不是一回事：前者是显式关闭（站点开着渲染时也静态），
   后者是继承站点档。写成 `if (!f.render) → 继承` 会把"关闭"永远存不进去。 */
const renderMode = computed({
  get() {
    const f = props.form.fetch_override
    if (!f || typeof f !== 'object' || !('render' in f)) return ''
    if (!f.render) return 'off'
    return f.render_scope === 'list_only' ? 'list_only' : 'all'
  },
  set(v) {
    if (!v) props.form.fetch_override = {}
    else if (v === 'off') props.form.fetch_override = { render: '' }
    else props.form.fetch_override = { render: 'playwright', render_scope: v }
  },
})
</script>
