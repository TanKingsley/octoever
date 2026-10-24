<!-- 选择器「验一下」按钮（方案 B，v0.1xx）—— 输入框旁的**匹配级**校验。

     与旁边的语法体检（`selectorLint` 的红字）分工不同：语法体检判「写得对不对」（零 IO、逐键防抖），
     本按钮判「在真实页面上中不中」—— 广西事故那条 `//div[class="zfxxgk-more"]//li/a` 语法合法
     （`class` 被当成子元素名），lint 永远放行，只有拿真实页面数才知道是 0 命中。

     🔴 **必须显式点击，不得 watch/防抖自动触发**：每次都可能真打目标站（与语法体检性质相反）。
     🔴 判定全在后端（`/crawl/verify-selectors`），本组件只渲染三态；取不到后端 ⇒ 整体不显示。
     🔴 `None ≠ 0`：无效选择器与「合法但没命中」给用户的下一步动作相反，不能合并（见 verifyBadge）。 -->
<template>
  <span v-if="show" class="sel-verify">
    <button type="button" class="sel-verify-btn" :disabled="loading" @click.stop="run"
            :title="'拿真实样本页数命中（会请求目标站点）'">{{ loading ? '验证中…' : '验一下' }}</button>
    <span v-if="badge" class="sel-verify-badge" :class="badge.cls"
          :title="badge.detail || ''">{{ badge.text }}</span>
  </span>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useAppStore } from '../stores/app.js'
import { fetchSelectorVerify, verifyBadge } from '../utils/selectorVerify.js'

const props = defineProps({
  /* 完整源草稿组装函数（与 `/preview` 同形）。返回 null ⇒ 当前上下文不具备验证条件（如站点层
     没有入口链接 URL），此时不渲染按钮 —— 同 selectorLint「取不到后端就不提示」的降级方向。 */
  draft: { type: Function, default: null },
  /* 结果里取哪一项：`selector` / `title_selector` / `content_selector` /
     `attachment_selector` / `fields.<i>`（与语法体检同键面）。 */
  fieldKey: { type: String, required: true },
  /* 当前值：空值不渲染按钮（没有东西可验）；改字后旧徽标立即作废。 */
  value: { type: String, default: '' },
})

const app = useAppStore()
const loading = ref(false)
const badge = ref(null)
let seq = 0

/* 三件事同时成立才渲染：有值（没东西可验）、有组装函数、**这一层现在组得出草稿**。
   第三条不能省 —— 台账层的 `verifyDraft` 恒有（父级总会传），但站点还没有任何可用入口链接时
   `draft()` 返回 null；只判前两条会留一颗点了没反应的按钮（静默无响应比没有按钮更糟）。
   组装函数是纯读（只读表单状态、无 IO），渲染期调用安全。 */
const show = computed(() => {
  if (!String(props.value || '').trim()) return false
  if (typeof props.draft !== 'function') return false
  try { return !!props.draft() } catch (e) { return false }
})

/* 用户改了选择器 ⇒ 旧结论立即作废（含在途回包）。⛔ 不要在这里自动重发请求。 */
watch(() => props.value, () => {
  seq += 1
  loading.value = false
  badge.value = null
})

async function run() {
  if (loading.value || typeof props.draft !== 'function') return
  const draft = props.draft()
  if (!draft) return
  const my = ++seq
  loading.value = true
  badge.value = null
  const res = await fetchSelectorVerify(app.api, draft)
  if (my !== seq) return  // 已有更新的点击或用户改字 → 丢弃本次回包
  loading.value = false
  if (!res) return  // 后端不可用：静默降级，不显示任何结论
  badge.value = verifyBadge(res.results[props.fieldKey])
}
</script>
