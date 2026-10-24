<!-- 附件正文字段块（v0.65）—— 政务站常态是「正文以 PDF/Word 附件发布」：详情页 `.content` 里只有
     一个 <a href="…pdf">，HTML 抽出来的「正文」就是文件名（几十个字）。配好本块后引擎会下载该附件、
     抽其文本，按「取材」方式并入正文（v0.63 后端能力）；「取材」第三档「只下载原件，不并入正文」
     （v0.66）则只落盘原件、正文保持网页抽取结果，连附件解析都不做。

     抽出来的原因：原先这套字段在 SourceFormModal.vue（源级）与 LedgerParseEditor.vue（台账层）里
     各有一份**拷贝**，且文案已经分叉（源级「留空 = 关闭本特性」 vs 台账层「留空 = 不声明」+ 多一个
     「随源级」选项）。改一处必然要记得改另一处 —— 而 LedgerParseEditor 又被三个入口复用
     （站点「解析默认」、入口链接「独立解析」、UrlLinkEditor），漏改的代价是四处界面不一致。

     **只渲染字段，不渲染标题**：标题留在各自父级。两处的标题样式本就不同 —— 源表单里它是一张独立
     虚线块的块头（`.form-label`，与「内容提取配置」对齐），台账层里它是卡内并列的一个小节
     （`.ce-sub.ce-sub-t`，与「自定义字段」对齐）。塞进组件反而要多加一个 heading 开关。

     三个决定：
     ① `v-model="m.attachment_selector"` 改写的是**父级那个对象**（`m` 的 get 直接返回 modelValue）。
        与 LedgerParseEditor / ParseOverrideField 的代理写法逐字同款：源级传 `form.parse`、台账层传 `m`，
        都是父级自己的 reactive 容器，成员赋值照常触发响应。不新造对象、不发新事件 —— 否则父级每次
        敲一个字符都要重建整个 parse 对象。
     ② `lintError` 走 prop，**组件不自建选择器体检实例**。两个父级的 lint map 本就把 attachment_selector
        纳入同一批，一次请求体检全部选择器；组件内自建会把这一条拆成第二次请求，口径也分裂。
        判定始终在后端（utils/selectorLint.js → POST /crawl/validate-selectors），此处只负责显示。
     ③ 两套文案用 `declarative` 各写一份，不用 v-html、不引插槽：文案里含 <strong>/<code>，v-html 引入
        注入面；为两句固定文案开插槽则徒增父级噪声。

     样式全部复用 crawl.css 既有类（.ce-row / .ce-name / .sel-hint / .field-note / .mono），本文件不新增样式。 -->
<template>
  <div>
    <input class="form-input mono" :class="{ 'is-bad': lintError }"
           v-model="m.attachment_selector" :placeholder="selectorPlaceholder" />
    <!-- 「验一下」（匹配级）：草稿组装函数由父级给；没给（如站点层拿不到种子）就整颗不渲染。 -->
    <SelectorVerifyButton v-if="verifyDraft" :draft="verifyDraft" field-key="attachment_selector"
                          :value="m.attachment_selector" />
    <div v-if="lintError" class="sel-hint" :class="{ warn: lintError.ok }">{{ lintError.message }}</div>
    <div class="ce-row" style="margin-top:8px;grid-template-columns:auto 1fr auto 1fr">
      <span class="ce-name">取材</span>
      <select class="form-select" v-model="m.attachment_mode">
        <!-- 台账层多一档「不声明」：留空 = 不落键、随源级。源级没有上层，留空即关闭本特性。 -->
        <option v-if="declarative" value="">随源级（不声明）</option>
        <!-- 档位与文案都取自 parseProfile 的 ATTACHMENT_MODE_LABELS（单一事实源）——
             原先这里手写了一份拷贝，加档位必然要记得两边同步。 -->
        <option v-for="(lab, val) in ATTACHMENT_MODE_LABELS" :key="val" :value="val">{{ lab }}</option>
      </select>
      <span class="ce-name">过短阈值</span>
      <input class="form-input" type="number" min="0" v-model.number="m.attachment_min_chars"
             :disabled="isFileOnly" :title="isFileOnly ? '本档不并入正文，「过短」无从判起，阈值无效' : ''"
             :placeholder="minCharsPlaceholder" />
    </div>
    <!-- 阈值为 0 时把语义就地确认一遍：0 与「没填」都是空感输入，容易被当成未设，
         而 0 其实是最激进的一档 = 恒用附件（后端 _attachment_min_chars_value 同口径）。
         file_only 档必须不显示 —— 它讲的是**合成**语义，而这一档根本不合。 -->
    <div v-if="!isFileOnly && _minCharsOf(m.attachment_min_chars) === 0" class="field-note"
         style="color:var(--c-warning-strong);font-size:11.5px">
      阈值 <code>0</code> = <strong>恒用附件</strong>：正文多长都按上面「取材」方式用附件文本。
    </div>
    <!-- 源级只留三条**会改变用户下一步动作**的：填了盖过站点开关、附件在别域要加授权域、扫描件要 OCR。
         阈值 0 的语义由上面那条条件提示就地给，不在这里重复（提示一长就没人看，等于没有）。 -->
    <div v-if="!declarative" class="field-note" style="color:var(--c-hint);font-size:11.5px">
      <strong>填了就以此为准</strong>（盖过站点「自动识别附件」）。附件在别的域名 → 需把该域加进本站<strong>「附加授权域」</strong>；扫描件需服务端开 OCR。原件按<strong>本行标题</strong>命名（列表页写的「关于印发…的通知」会盖掉 `P0202….pdf` 这类编号名），标题自带的后缀不重复、过长按字节截断。
    </div>
    <!-- 台账层只讲**这一层特有的**两件事：留空 ≠ 关闭，以及留空时会落到自动识别。
         阈值 0 / OCR / 授权域都是全局或源级语义，已在该层与站点开关旁说过，此处不重复。 -->
    <div v-else class="field-note" style="color:var(--c-hint);font-size:11.5px">
      留空 = 不声明（随采集源），<strong>不是关闭</strong>。留空时若站点开了<strong>「自动识别附件」</strong>且源配了正文选择器，仍会走自动识别（在该源正文容器内找，另外还会读页面 JS 里内嵌的附件数组）；详情页 URL 自身是 PDF/Word 的也走自动识别，且不需要正文选择器。
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import SelectorVerifyButton from './SelectorVerifyButton.vue'  // 「验一下」：显式点击的匹配级校验
// 阈值夹紧口径全仓只此一份（与后端 _attachment_min_chars_value 同源）；档位文案与取值同源同理。
import { _minCharsOf, ATTACHMENT_MODE_LABELS } from '../utils/parseProfile.js'

const props = defineProps({
  /* 装 attachment_selector / attachment_mode / attachment_min_chars 三个键的容器：
     源级 = form.parse；台账层 = LedgerParseEditor 的 m（lpBlank/lpFill 形态，键名一致）。 */
  modelValue: { type: Object, default: () => ({}) },
  /* true = 台账层语义（声明式：留空 = 不声明，select 多一个「随源级」档、说明文案不同）。
     false（默认）= 源级语义（留空 = 关闭本特性）。 */
  declarative: { type: Boolean, default: false },
  /* 父级选择器体检结果 {ok, message}；无错时为 null/undefined。判定在后端，本组件不自己发请求。 */
  lintError: { type: Object, default: null },
  /* 「验一下」的源草稿组装函数（可选）：父级给得出完整种子/抓取条件时才传；null = 不渲染按钮。 */
  verifyDraft: { type: Function, default: null },
})
const emit = defineEmits(['update:modelValue'])

/* get 直接返回父级对象 → 模板里的 v-model="m.xxx" 编译成 m.xxx = $event，即改写父级那个响应式对象。
   set 只在父级整体替换对象时才走到（当前两个父级都不会），保留以维持 v-model 的完整契约。 */
const m = computed({
  get: () => (props.modelValue && typeof props.modelValue === 'object') ? props.modelValue : {},
  set: v => emit('update:modelValue', v),
})

/* 「只收原件」档：不并正文 → 「过短阈值」无意义（后端该档连解析都不做），输入框禁用并给出悬停说明。
   **只做置灰，不清理已填的值** —— 用户切回来时原阈值还在，不必重填。 */
const isFileOnly = computed(() => String(m.value.attachment_mode || '') === 'file_only')

const selectorPlaceholder = computed(() => props.declarative
  ? '附件链接选择器，如 div.content a（留空 = 本层不声明）'
  : '附件链接选择器，如 div.content a（留空 = 关闭本特性）')
const minCharsPlaceholder = computed(() => {
  if (isFileOnly.value) return '本档不用'
  return props.declarative ? '随源级（默认 200）' : '200'
})
</script>
