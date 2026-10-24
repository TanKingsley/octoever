<!-- 入口链接级解析覆盖（urls[].parse_override，v0.49.1→v0.50）——站点「入口链接」编辑面专用；与站点卡③
     共用 LedgerParseEditor 内芯（v0.50：键面含列表页预算 max_pages / 默认抓取字段 include_* / 自定义字段
     fields，镜像后端 _normalize_site_parse 白名单）。v-model 绑定一个**编辑形态** parse_override 对象
     （父级经 utils/parseProfile.js lpFill/lpBlank 保证键完整）：
     顶部开关「关 → 清空对象（=不覆盖/清除）」，开 → 展开编辑器。
     声明式：未声明的键照常继承站点「解析默认」→ 源级；fields 本层仅在源级无自写字段时补入（源级自写优先）。
     样式：容器/开关在 crawl.css .po-*（玻璃风格）；编辑器字段/内容提取配置卡在 .form-*/.ce-*（v0.51 起与采集源同款）。 -->
<template>
  <div class="po-field">
    <div class="po-head">
      <label class="po-toggle">
        <input type="checkbox" :checked="on" @change="toggle" />
        <span class="po-toggle-tx">
          <b>入口链接独立解析</b>
          <small>仅该链接覆盖站点「解析默认」——归属此链接的采集源，<b>这条入口链接及其详情页</b>按它解析（同源其它种子不受影响）；不勾选 = 完全按站点默认</small>
        </span>
      </label>
      <span v-if="on" class="tag u-po-inline" title="该入口链接当前带独立解析覆盖">覆盖中</span>
    </div>
    <div v-if="on" class="po-body">
      <LedgerParseEditor v-model="m" :seed="seed" :verify-draft="verifyDraft" />
      <div class="form-hint" style="color:var(--c-hint);font-size:11.5px;margin-top:6px">
        只取代<strong>上面声明的字段</strong>；未声明的字段照常继承站点「解析默认」→ 采集源。生效优先级：本覆盖 &gt; 站点解析默认 &gt; 采集源（采集源只对本站点与覆盖都没声明的键生效）。「默认抓取字段」未点过 = 不声明；勾或取消勾才把标题/正文开关真正落键，点「撤销本层开关声明」可回到不声明。清空全部字段 = 该链接不参与覆盖。
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch } from 'vue'
import LedgerParseEditor from './LedgerParseEditor.vue'  // v0.50 覆盖编辑器内芯（含 max_pages/include/fields）
import { lpMeaningful, lpBlank } from '../utils/parseProfile.js'  // v0.50 形态/意义判定（替换本地 PO_TEXT_KEYS/poBlank/poMeaningful）

const props = defineProps({
  modelValue: { type: Object, default: () => lpBlank() },  // parse_override 编辑形态对象（父级 lpFill/lpBlank 保证键完整）
  /* 该入口链接的 URL（v0.64）：仅作分页预览的种子传给内芯编辑器 —— 分页模板配在这个链接上，
     预览就必须用这条链接的种子展开，否则「所见」与「实际会抓的」对不上。 */
  seed: { type: String, default: '' },
  /* 「验一下」草稿组装函数（可选，v0.1xx）：透传给内芯编辑器。本层**只透传不组装** ——
     组装要整份源（含 urlForm 的类型/抓取条件），那是父级才有的事实；这里拿种子拼会造出错误的抓取形状。 */
  verifyDraft: { type: Function, default: null },
})
const emit = defineEmits(['update:modelValue'])

const on = ref(lpMeaningful(props.modelValue))
/* m 直接代理 modelValue 对象：编辑器 v-model 走成员赋值（改的是父级 urlForm.parse_override 的键）；
   兜底（modelValue 非对象）时返回临时空白对象避免模板崩溃。 */
const m = computed({
  get: () => (props.modelValue && typeof props.modelValue === 'object' ? props.modelValue : lpBlank()),
  set: v => emit('update:modelValue', v),
})
function toggle() {
  on.value = !on.value
  if (!on.value) emit('update:modelValue', lpBlank())  // 关 = 清空对象（后端归一为空 → 不落键 / 清除）
}
/* 父级换对象（另开一行 / 顶部新增 / 取消后重开）→ 跟随外部覆盖态 */
watch(() => props.modelValue, v => { on.value = lpMeaningful(v) })
</script>
