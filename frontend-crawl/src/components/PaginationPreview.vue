<!-- 分页模板**配置期预览**（v0.64）—— 把「这条分页模板会展开出哪些列表页」填完即见。

解决的问题：
  ① `{n-K}` 的偏移 K 该怎么定：此前只能自己数站点第 2 页 URL 里的编号再心算（全部说明只有源表单
     一条 11.5px 密集文本，台账层连说明都没有）。这里按你填的种子+模板展开出真会抓的页，对一眼。
  ② 「模板只写 `{n}` / `{n-1}`（没有落点）」会被引擎当 paramJson 片段解析失败 → **静默不翻页**；
     后端回 `kind="bare_placeholder"` 诊断，这里如实报出来。

**两种形态**（刻意不对称）：正常配置只出一行摘要（头两页的 URL 末段），因为那时本就无话可说 ——
铺 10 行 URL 是噪音、还占掉表单版面；只有**偏离态**（`ok=false`，或有页因 `n-K<1` 被作废）才铺
完整清单 + 警告。价值全在偏离，正常态越安静越好。

判定**全在后端**（`POST /crawl/preview-pagination`，展开走 engine._expand_page_url 单一实现）——
前端不自己算，与选择器体检同一条约定（见 utils/paginationPreview.js 头注）：
展开规则有 6 条分派，前端复刻一份必然漂移。**「是否偏离」也由后端的 `ok`/`skipped` 结构化字段给**，
不靠前端去 match `note` 的措辞（那等于镜像后端判定）。**页数计数的显隐同理走 `budget_declared`**：
它是「本层有没有显式声明预算」的事实，不是前端能从 `maxPages` prop 反推的（0/非法值都回落默认，
两处各判一份必然漂移）。

`（共 N 页）` 为什么要有条件：`total` = 预算 −1（种子算第 1 页），是**页数上限内的展开条数**，
不是站点真实页数。入口链接层的 `parse_override` 里没有 `max_pages` 键（该键属源级/站点层），
于是 `maxPages` 恒传 null → 后端回落全局默认 50 → **恒等于 49**，与归属源真实会抓多少页无关。
2026-09-12 用户报的「怎么提示每次都是固定的，总是显示 49 条」即此。

口径：取不到后端就整块不渲染（宁可不报也不误报）；模板留空 / 「下一页」CSS 选择器也不渲染
（前者既有说明已交代「留空=单页」，后者无法静态展开 —— 后端回了 `follow`，没必要占版面）。
样式：`.field-note` 沿用既有惯例配内联色（同 SourceFormModal）；`.pp-*` 族加在 crawl.css。 -->
<template>
  <div v-if="view" class="pagination-preview">
    <!-- 诊断级（模板有毛病 / 种子不合法）—— 用 warning 色，与选择器体检的 .sel-hint.warn 同观感 -->
    <div v-if="!view.ok" class="field-note"
         style="color:var(--c-warning-strong);font-size:11.5px;margin-top:6px">
      {{ view.message }}
    </div>

    <template v-else>
      <!-- **一行摘要**：只放头两页的 URL 末段 —— 末段（+query）才是随页码变化的部分，
           也正是要拿去跟目标站第 2、3 页对照的东西；完整 URL 挂在 title 上，悬停可得。
           正常配置到此为止，不铺清单（10 行 URL 常驻是噪音，价值全在偏离态）。 -->
      <div v-if="!head.length" class="field-note"
           style="color:var(--c-hint);font-size:11.5px;margin-top:6px">{{ view.message }}</div>
      <div v-else class="pp-line">
        <span>第 {{ nsLabel }} 页：</span>
        <template v-for="(p, i) in head" :key="p.n">
          <span v-if="i" class="pp-sep">·</span>
          <code :title="p.url">{{ shortUrl(p.url) }}</code>
        </template>
        <!-- 页数计数只在**本层显式声明了预算**时才出（后端 budget_declared）。
             否则 total 只是「全局默认 50 − 1 = 49」这个常数，与归属源真实会抓多少页无关 ——
             入口链接层恒如此（`parse_override` 里没有 max_pages 键），把它当「这站有 49 页」读就错了。 -->
        <span v-if="view.budget_declared && view.total > head.length" class="pp-more">
          （共 {{ view.total }} 页）
        </span>
      </div>
      <!-- 偏离态（有页因 n−K<1 被作废）：铺完整清单 + 说明。 -->
      <ol v-if="view.skipped" class="pp-pages">
        <li v-for="p in view.pages" :key="p.n">第 {{ p.n }} 页 <code>{{ p.url }}</code></li>
      </ol>
      <div v-if="view.note" class="field-note"
           style="color:var(--c-warning-strong);font-size:11.5px">{{ view.note }}</div>
    </template>
  </div>
</template>

<script setup>
import { computed, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { createPaginationPreview } from '../utils/paginationPreview.js'

const props = defineProps({
  seed: { type: String, default: '' },          // 预览锚点：种子就是第 1 页
  template: { type: String, default: '' },      // parse.pagination
  maxPages: { type: Number, default: null },    // parse.max_pages（页数预算，含种子页）
})

const app = useAppStore()
const pv = createPaginationPreview(app.api)     // ⚠️ 不得解构：模板里需靠 reactive 自动拆 Ref（同 createSelectorLinter）

/* 「下一页」CSS 选择器与「未配分页」都不渲染：前者后端如实说无法静态展开，后者既有说明已交代。
   留着只会占版面、把真正有用的展开结果挤下去。 */
const view = computed(() => {
  const s = pv.state
  if (!s || s.kind === 'empty' || s.kind === 'follow') return null
  return s
})

const _HEAD = 2   // 摘要里放几页：头两页足够对照「第 2/3 页是不是那个编号」
const head = computed(() => (view.value?.pages || []).slice(0, _HEAD))
const nsLabel = computed(() => head.value.map((p) => p.n).join('、'))

/** 摘要只留 **path + query**（去掉 scheme/主机）：随页码变化的、要拿去跟目标站对照的都在这里，
    而主机在同一批结果里是常量、又是种子的复制品（种子就在上方输入框里），略去不丢有效信息。
    只取末段（`2`）则太隐晦 —— `page/{n}` 会变成光秃秃一个 `2`，故整条 path 保留。
    主机与完整 URL 由 :title 兜底；解析失败（非绝对 URL）原样返回，宁可长也不显示错的。 */
function shortUrl(u) {
  try {
    const x = new URL(u)
    return x.pathname + (x.search || '')
  } catch { return String(u ?? '') }
}

/* 值序列化后比对：watch 的数组每次都是新引用，按引用比会恒判「变了」→ 每渲染都发请求
   （与 LedgerParseEditor.lintMap 同款技巧）。 */
watch(
  () => JSON.stringify([props.seed, props.template, props.maxPages]),
  () => pv.schedule({ seed: props.seed, template: props.template, maxPages: props.maxPages }),
  { immediate: true },
)
</script>
