<template>
  <!-- 🆕 2026-10-31（用户提出，按 `docs/报告模块配置页优化原型/config.jsx` 对齐）：
       右栏两张只读卡 ——「模板结构」（逐章 × 槽位芯片）与「配置摘要」
       （五行摘要 + 下次运行 + 一句警示）。
       🔴 仍然**只读**：⛔ 这里不出现任何输入控件（结构与文风都去 ②/③ 改）。
       🔴 拆壳（2026-11-07）：**所有取值都由父屏算好传进来** —— 这里不重新推导
       结构/绑定/周期那一套。两处各算一遍时，改 ③ 之后右边会悄悄停在旧结构上。
       ⛔ 别在子件里写 `v-if`：挂载开关只归父屏（这里跟着 `.rpt-editor-cols` 走）。 -->
  <aside class="rpt-aside" aria-label="模板结构与配置摘要">
    <!-- ① 模板结构：逐章 · 每章消费的槽位做成芯片（绑上了变绿） -->
    <div class="rpt-aside-card">
      <div class="rpt-aside-head">
        <span class="rpt-aside-title">模板结构</span>
        <span class="rpt-aside-meta">{{ structMetaText }}</span>
      </div>
      <p class="rpt-aside-sub">每章消费的槽位，绑定后才会填数</p>
      <ol class="rpt-outline">
        <li v-for="(s, i) in activeSections" :key="'ch' + i" class="rpt-oitem">
          <span class="rpt-ono">{{ String(i + 1).padStart(2, '0') }}</span>
          <div class="rpt-obody">
            <div class="rpt-otitle">{{ s.heading }}</div>
            <div class="rpt-ochips">
              <span v-for="label in s.slots" :key="label"
                    class="rpt-oslot" :class="{ bound: isSlotBound(s.heading, label) }"
                    :title="label"><span class="d" aria-hidden="true"></span>{{ label }}</span>
              <span v-if="!s.slots.length" class="rpt-oslot none">无需指标 · 文字章节</span>
            </div>
          </div>
        </li>
      </ol>
      <p v-if="structErr" class="rpt-aside-bad">{{ structErr }}</p>
    </div>

    <!-- ② 配置摘要：五行 + 下次运行 + 警示条 -->
    <div class="rpt-aside-card">
      <div class="rpt-aside-head">
        <span class="rpt-aside-title">配置摘要</span>
      </div>
      <dl class="rpt-sum">
        <div class="rpt-sumrow"><dt>模板</dt>
          <dd><b>{{ cur.name }}</b> · {{ cur.version }}</dd></div>
        <!-- 🆕 第六轮（PRD §6.8A）：没配好的行**整行可点** → 中栏对应组展开、滚过去、亮 1.6s。
             🔴 配好的行不可点（`role`/`tabindex` 都不给）：可点的行里一半没反应更像坏了。 -->
        <div class="rpt-sumrow" :class="{ jump: !allBound }"
             :role="allBound ? null : 'button'" :tabindex="allBound ? null : 0"
             @click="jumpIf('binds', allBound)"
             @keydown.enter.prevent="jumpIf('binds', allBound)">
          <dt>指标</dt><dd>{{ boundNamesText }}</dd>
        </div>
        <div class="rpt-sumrow" :class="{ jump: canPlan && !cronSet }"
             :role="!canPlan || cronSet ? null : 'button'"
             :tabindex="!canPlan || cronSet ? null : 0"
             @click="jumpIf('sched', !canPlan || cronSet)"
             @keydown.enter.prevent="jumpIf('sched', !canPlan || cronSet)">
          <dt>周期</dt><dd>{{ cronText }} · {{ recipientCount }} 位收件人</dd>
        </div>
        <div class="rpt-sumrow"><dt>产物</dt>
          <dd>{{ cur.format || 'docx' }} · 归档至「文件」屏</dd></div>
        <div class="rpt-sumrow"><dt>文风</dt><dd>{{ toneLabel }}</dd></div>
      </dl>
      <div class="rpt-railnext">
        <div class="rpt-railnext-lab">下次运行</div>
        <div class="rpt-railnext-val">{{ asideNext }}</div>
      </div>
    </div>
  </aside>
</template>

<script setup>
/* 🔴 只读件的接口守则：**只收数据，不收"再算一遍"的权力**。
   `isSlotBound` 走父屏那一份（`_bindingNames` 的唯一实现），这里⛔ 别自己再拆
   `form.bindings` —— 拆分口径一变，右栏与 ① 会各说各的，而两处都不报错。 */
defineProps({
  cur: { type: Object, required: true },
  activeSections: { type: Array, default: () => [] },
  structMetaText: { type: String, default: '' },
  structErr: { type: String, default: '' },
  boundNamesText: { type: String, default: '' },
  toneLabel: { type: String, default: '' },
  cronText: { type: String, default: '' },
  asideNext: { type: String, default: '' },
  recipientCount: { type: Number, default: 0 },
  allBound: { type: Boolean, default: false },
  canPlan: { type: Boolean, default: false },
  cronSet: { type: Boolean, default: false },
  isSlotBound: { type: Function, required: true },
})

const emit = defineEmits(['jump'])

/* 通过的行点了什么都不做（连 `jump` 类父屏都没给）—— 一行可点、点了没反应，比不可点更像坏了。
   所以这里**先把闸门判掉再 emit**，⛔ 别让父屏去猜"这一下该不该动"。 */
function jumpIf(key, ok) {
  if (ok) return
  emit('jump', key)
}
</script>
