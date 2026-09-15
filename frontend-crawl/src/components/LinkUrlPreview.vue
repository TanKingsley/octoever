<!-- 链接正则 + URL 模板**配置期体检**（v0.85）—— 两个输入框填完即见「这对配置能不能用」。

解决的问题：有些列表页的条目锚点写成 `<a href="javascript:toXxs('<hex>')">`（真 URL 由 JS 拼），
普通抽取把整条丢弃 —— 而合规只看「选择器命中几个元素」，于是**审批通过、实跑产出 0 行**。
配上这两个键能把真 URL 取回来，但配错（正则没捕获组 / 模板缺 `{1}` / `{1}` 前那段是裸相对路径）
同样是静默的：引擎不启用正则、退回普通抽取，用户只看到 0 产出、看不到原因。

**判定全在后端**（`POST /crawl/preview-link-url`，判据走 `parser.link_url_verdict` 这一份唯一实现，
与引擎运行时同一份）—— 前端不自己判 `ok/kind`，与选择器体检、分页预览同一条约定。
`attr_order`（逐个尝试的属性名顺序）也由后端下发，前端照它渲染，不自己列一份。

**两键都没填时整块不渲染**（`kind='empty'`，默认路径本就如此）；取不到后端也不渲染（宁可不报，
也不误报）。样本（`samples`）可选：给了就顺带试跑，一条不中也判不通过（最危险的形态）。 -->
<template>
  <div v-if="view" class="link-url-preview">
    <!-- 不通过：语法层（编译失败 / 捕获组数 / 缺占位符 / 裸相对 / 半配对）或样本层（一条不中） -->
    <div v-if="!view.ok" class="field-note"
         style="color:var(--c-warning-strong);font-size:11.5px;margin-top:6px">
      {{ view.message }}
    </div>

    <template v-else>
      <!-- 正常态：一行摘要（可用 + 逐个尝试的属性顺序，顺序由后端下发） -->
      <div class="lu-line">
        <span>{{ view.message }}</span>
        <span v-if="attrText" class="lu-sep">·</span>
        <span v-if="attrText">依次尝试锚点的 {{ attrText }}</span>
      </div>
      <!-- 样本回显只在调用方**给了样本**时才有（tested）——没给样本 ≠ 试了 0 命中，不当错误报 -->
      <div v-if="view.note" class="field-note"
           style="color:var(--c-hint);font-size:11.5px">{{ view.note }}</div>
      <ol v-if="view.results && view.results.length" class="lu-urls">
        <li v-for="(r, i) in view.results" :key="i">
          <code :title="r.value">{{ r.url }}</code>
        </li>
      </ol>
    </template>
  </div>
</template>

<script setup>
import { computed, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { createLinkUrlPreview } from '../utils/linkUrlPreview.js'

const props = defineProps({
  regex: { type: String, default: '' },      // parse.link_url_regex
  template: { type: String, default: '' },   // parse.link_url_template
  // 真实锚点属性值（可选）。调用方拿得到就传 —— 后端会顺带试跑并回显拼出的 URL。
  samples: { type: Array, default: () => [] },
})

const app = useAppStore()
const lv = createLinkUrlPreview(app.api)   // ⚠️ 不得解构：模板里需靠 reactive 自动拆 Ref（同 createPaginationPreview）

/* 两键都没填（kind='empty'）不渲染 —— 默认路径本就是「按 href 普通抽取」，不必常驻一行说明。 */
const view = computed(() => {
  const s = lv.state
  if (!s || s.kind === 'empty') return null
  return s
})

/* 属性名顺序**由后端下发**（`attr_order`），前端不写死一份 —— 日后加候选属性（如 data-href）
   前端自动跟上，不会出现「提示里的顺序与引擎真跑的顺序不是一回事」。 */
const attrText = computed(() => (view.value?.attr_order || []).join(' → '))

/* 值序列化后比对：watch 的数组每次都是新引用，按引用比会恒判「变了」→ 每渲染都发请求
   （与 PaginationPreview / LedgerParseEditor.lintMap 同款技巧）。 */
watch(
  () => JSON.stringify([props.regex, props.template, props.samples]),
  () => lv.schedule({ regex: props.regex, template: props.template, samples: props.samples }),
  { immediate: true },
)
</script>
