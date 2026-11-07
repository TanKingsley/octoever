<template>
  <!-- 🆕 B2 模板结构（可选）—— 只有**能存计划**的人才改：
       结构存在计划行上，⛔ 不改平台模板、⛔ 不影响别的计划。
       放在①之后：先填数、后改骨架，改骨架是少数情况。 -->
  <section data-g="struct" class="rpt-group" :class="{ flash: flashKey === 'struct' }">
    <button type="button" class="rpt-ghead" :aria-expanded="structOpen"
            @click="toggleGroup('struct')">
      <span class="rpt-gicon gi-struct" :class="structState" aria-hidden="true" v-html="Icons.list"></span>
      <span class="rpt-gtitle">模板结构</span>
      <span class="rpt-gsum" :class="structState">{{ struct ? '已改 ' + struct.length + ' 章' : (cur.editable ? '模板自带结构' : '出厂结构（只读）') }}</span>
      <span class="rpt-gchev" aria-hidden="true">▾</span>
    </button>
    <div v-show="structOpen" class="rpt-gbody">
      <!-- 🆕 2026-10-31（按原型 `docs/报告模块配置页优化原型/config.jsx` 的 `secdesc`）：
           这句话原来是折在 `<details>说明</details>` 里的 —— 只有一句、还要点开才看得到，
           等于没有。原型把每组的一句话说明**直接铺在组头下面**。 -->
      <!-- 🆕 2026-11-01（用户：「这个默认的模板，里面的模板结构应该不允许修改吧；
           只有说自己复制一份出来，才能看到模板结构，是不是更加合理呢」）：
           出厂模板这一组**只读** —— 章节由平台维护，改章节的唯一出口是
           「另存一份可改的副本」（存下来的是**可编辑的**模板）。
           🔴 别把计划级的那颗改结构键放回这一支（`editStructure`）：它会把出厂
           结构固化到计划上（`spec_override`），屏上看起来却像"在改平台模板"。 -->
      <p class="rpt-gdesc">
        <template v-if="cur.editable">改章节名、增删章节与槽位；不动平台模板，也不影响别的计划。<b>槽位名改了以后，原来的绑定会跟着搬到新名字下。</b></template>
        <template v-else>出厂模板的章节由平台维护，这里只读。要改章节，先另存一份可改的副本 —— 改的是副本，不影响这份模板和其他计划。</template>
      </p>
      <template v-if="!cur.editable">
        <ol class="rpt-outline">
          <li v-for="(s, i) in activeSections" :key="'sv' + i" class="rpt-oitem">
            <span class="rpt-ono">{{ String(i + 1).padStart(2, '0') }}</span>
            <div class="rpt-obody">
              <div class="rpt-otitle">{{ s.heading }}</div>
              <div class="rpt-ochips">
                <span v-for="label in s.slots" :key="label" class="rpt-oslot"
                      :title="label"><span class="d" aria-hidden="true"></span>{{ label }}</span>
                <span v-if="!s.slots.length" class="rpt-oslot none">无需指标 · 文字章节</span>
              </div>
              <!-- 🆕 2026-10-31（用户：「相关的提示词需要显示出来啊，只读没问题，但是可以学习看看」）：
                   只读也要把**每章的写作要求**摆出来 —— 它就是喂给模型写这一章的提示词片段
                   （`narrative_hint`，随结构走）。⛔ 别改成输入框：这一支刻意零输入控件。 -->
              <div v-if="s.narrative" class="rpt-ohint">
                <span class="rpt-ohint-k">写作要求</span>
                <span class="rpt-ohint-v" :class="{ none: !s.narrative_hint }">{{ s.narrative_hint || '（没写 —— 模型只按文风与本报告的数据自己组织）' }}</span>
              </div>
              <div v-else class="rpt-ohint plain">
                <span class="rpt-ohint-k">不写叙述</span>
                <span class="rpt-ohint-v none">这章只出指标，没有模型写的文字</span>
              </div>
            </div>
          </li>
        </ol>
        <div class="rpt-actions" style="margin:10px 0 0;">
          <button type="button" class="tk-btn" :disabled="tplBusy" @click="openSaveAs()">
            另存一份可改的副本
          </button>
          <span class="rpt-hint">另存后要新建计划才会用上副本；跟随这份出厂模板的计划不会自动换过去。</span>
        </div>
      </template>

      <template v-else>
      <div v-if="!struct" class="rpt-actions" style="margin:0 0 10px;">
        <button class="tk-btn" @click="editStructure">改成自定义结构</button>
      </div>

      <template v-else>
        <div class="rpt-struct">
          <div v-for="(sec, si) in struct" :key="'st' + si" class="rpt-struct-sec">
            <div class="rpt-struct-head">
              <span class="tk-dim">第 {{ si + 1 }} 章</span>
              <input v-model="sec.heading" class="rpt-in" maxlength="40"
                     :aria-label="'第 ' + (si + 1) + ' 章标题'"
                     @focus="onHeadingFocus(sec)" @change="onHeadingChange(sec)" />
              <label class="rpt-struct-check">
                <input type="checkbox" v-model="sec.narrative" /> 让模型写一段
              </label>
              <!-- 🆕 2026-11-04：计划自己的结构 ⇒ `diagram` 写在章节对象上
                   （走 `sections`，不发顶层 `diagram_sections`）。 -->
              <label v-if="sec.narrative" class="rpt-struct-check">
                <input type="checkbox" v-model="sec.diagram" /> 可画一张示意图
              </label>
              <button class="tk-btn rpt-x" :disabled="struct.length <= 1"
                      @click="removeSection(si)">删掉这章</button>
            </div>
            <!-- 🆕 每章的写作要求（`narrative_hint`）—— **勾了「让模型写一段」才有意义**，
                 所以只在勾上时出现。它进的是这一章叙述那一段的提示词，
                 ⛔ 不改取数（取哪些数由 ① 的绑定决定），也⛔ 覆盖不了平台红线。 -->
            <div v-if="sec.narrative" class="rpt-struct-hint">
              <label :for="'rpt-nh' + si">写作要求</label>
              <input :id="'rpt-nh' + si" v-model="sec.narrative_hint" class="rpt-in"
                     maxlength="200"
                     :aria-label="'第 ' + (si + 1) + ' 章的写作要求'"
                     placeholder="可留空 —— 例：先给结论，再列两条原因，最后一句提示风险" />
              <span class="rpt-hint">{{ String(sec.narrative_hint || '').length }}/200</span>
            </div>
            <div v-for="(lb, li) in sec.slots" :key="'st' + si + '-' + li"
                 class="rpt-struct-slot">
              <input v-model="sec.slots[li]" class="rpt-in" maxlength="40"
                     :aria-label="'第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 名称'"
                     @focus="onLabelFocus(sec, li)" @change="onLabelChange(sec, li)" />
              <select class="rpt-kindsel" :value="planSlotKind(sec.slots[li])"
                      @change="setPlanSlotKind(sec.slots[li], $event.target.value)"
                      :aria-label="'第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 图型'">
                <option value="__inherit">跟随模板（{{ inheritKindHint(sec.slots[li]) }}）</option>
                <option value="auto">自动（按数据形状）</option>
                <option v-for="o in slotKindOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
              <!-- 🆕 2026-11-05：地图包与图型同一处选。 -->
              <select v-if="planSlotKind(sec.slots[li]) === 'map' && mapOptions.length"
                      class="rpt-mapsel" :value="planSlotMap(sec.slots[li])"
                      @change="setPlanSlotMap(sec.slots[li], $event.target.value)"
                      :aria-label="'第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 地图包'">
                <option v-if="!planSlotMap(sec.slots[li])" value="">请选择地图包</option>
                <option v-for="m in mapOptions" :key="m.key" :value="m.key">{{ m.city }}（{{ m.key }}）</option>
              </select>
              <span v-else-if="planSlotKind(sec.slots[li]) === 'map'" class="rpt-kindhint">
                {{ mapStateHint || '正在读取地图包…' }}
              </span>
              <select class="rpt-outsel" :value="planSlotOutput(sec.heading + '.' + sec.slots[li])"
                      @change="setPlanSlotOutput(sec.heading + '.' + sec.slots[li], $event.target.value)"
                      :aria-label="'第 ' + (si + 1) + ' 章的槽位 ' + (li + 1) + ' 输出形式'">
                <option value="__inherit">跟随模板（{{ inheritOutputHint(sec.slots[li]) }}）</option>
                <option v-for="o in slotOutputOptions" :key="o.value" :value="o.value">{{ o.label }}</option>
              </select>
              <button class="tk-btn rpt-x" @click="removeSlot(sec, li)">删掉</button>
              <!-- 🆕 2026-11-05：同上 —— 选图型的地方就要说清字段前提。 -->
              <p v-if="slotKindHint(planSlotKind(sec.slots[li]))" class="rpt-kindhint">{{ slotKindHint(planSlotKind(sec.slots[li])) }}</p>
            </div>
            <button class="tk-btn" @click="addSlot(sec)">+ 加一个槽位</button>
          </div>
        </div>
        <div class="rpt-actions" style="margin:0 0 8px;">
          <button class="tk-btn" :disabled="struct.length >= 20" @click="addSection">
            + 加一章
          </button>
          <button class="tk-btn" @click="resetStructure">恢复出厂结构</button>
        </div>
        <!-- 🔴 结构不合法时**当场说**并挡住保存：服务端也会 400，
             但让人等到点保存才知道，等于白填一遍。 -->
        <p v-if="structErr" class="rpt-hint warn">结构还有问题：{{ structErr }}</p>
      </template>
      </template>

      <!-- 🆕 2026-11-04：**跟随模板**时也能开示意图（出厂模板只读）。
           🔴 这一块必须在「只读出厂结构」与「可编辑结构」**两支之外** ——
           第一版误放进可编辑那支，结果只有自建模板能看到勾选，出厂模板屏上
           一个勾都没有（用户：「默认模版里面都没有吗」）。
           🔴 放在 `v-if` 与 `v-else` 之间也不行：Vue 会判 `v-else` 没有相邻的 `v-if`。
           🔴 不进 `sections` ⇒ 计划不固化结构：模板以后改章节仍然跟着变。
           没勾「让模型写一段」的章节没有正文可挂，勾了也不生效 ⇒ 置灰。 -->
      <div v-if="!struct && activeSections.length" class="rpt-diagpick">
        <div class="rpt-hint">
          示意图：勾选的章节允许模型在叙述里画一张结构图 / 流程图 / 思维导图。
          只画结构与流程，不画数字；没有值得画的结构时它不会硬画。
        </div>
        <div class="rpt-diagpick-list">
          <label v-for="s in activeSections" :key="'dg-' + s.heading" class="rpt-struct-check">
            <input type="checkbox" :checked="planDiagrams.includes(s.heading)"
                   :disabled="!s.narrative"
                   @change="togglePlanDiagram(s.heading, $event.target.checked)" />
            {{ s.heading }}<span v-if="!s.narrative" class="tk-dim">（不写叙述）</span>
          </label>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup>
/* 「模板结构」—— 从 `ReportsView.vue` 拆出来的**第十三块**（拆壳，2026-11-07）。
 * 它画的是右栏 ② 组：出厂模板的**只读**大纲（章节 / 槽位 / 每章写作要求）+ 可编辑结构的
 * 章节与槽位编辑器（标题 / 让模型写一段 / 示意图勾选 / 写作要求 / 图型 / 地图包 / 输出形式）
 * + 「跟随模板」时的计划级示意图勾选。
 *
 * 🔴 与 ④ 同一种切法：`struct` / `cur` / `planDiagrams` 都是**对象/数组真值**，直接传进来，
 * 子件用 `v-model` 改**字段与元素**（标题 / 勾选 / 写作要求 / 槽位名）；**增删与重建**
 * （`editStructure` / `addSection` / `removeSection` / `addSlot` / `removeSlot` /
 * `resetStructure`）一律回父屏 —— 那些函数要和 `form` / `wizSlotMeta` / 绑定搬迁一起动，
 * 拆两份必然漂。
 *
 * ⚠️ 六个**只读**判定函数走函数 props（`planSlotKind` / `planSlotMap` / `planSlotOutput` /
 * `inheritKindHint` / `inheritOutputHint` / `slotKindHint`）：它们读父屏的 `cur` /
 * `planCharts` / `wizSlotMeta` / `form.slot_charts`，"跟随模板"时还要回落模板声明 ——
 * 拷一份进子件必然与父屏漂开。⛔ 子件别自己再判一遍"跟随模板是哪一档"。
 * ⚠️ `SLOT_KIND_OPTIONS` / `SLOT_OUTPUT_OPTIONS` 在子件叫 `slotKindOptions` /
 * `slotOutputOptions`（prop）；父屏那两个 `const` 名字不变（检查按它们抠清单）。
 *
 * ⚠️ 其余动作走同名薄壳：结构检查按表达式字面找 `@click="editStructure"`、
 * `setPlanSlotKind(sec.slots[li], $event.target.value)`、`slotKindHint(planSlotKind(...))`
 * 这类绑定，⛔ 别内联成 `$emit('x')`。
 */
import { Icons } from '../components/icons.js'

const props = defineProps({
  /** 计划自己的结构（`null` = 跟随模板）。⚠️ 只改字段/元素，⛔ 别整个替换。 */
  struct: { type: Array, default: null },
  /** 当前模板（`cur.editable` 决定只读还是可编辑）。 */
  cur: { type: Object, required: true },
  /** 生效章节（跟随模板时从模板来，改了结构时从 `struct` 来）。 */
  activeSections: { type: Array, default: () => [] },
  /** 折叠态（父屏 `openGroups.struct`）。 */
  structOpen: { type: Boolean, default: false },
  /** 从右栏点「模板结构」组时整组闪一下（`'struct' | ''`）。 */
  flashKey: { type: String, default: '' },
  /** 组序号点与摘要药丸的状态（`'done' | 'warn'`）。 */
  structState: { type: String, default: 'done' },
  /** 结构不合法的那一句（空串 = 合法）。 */
  structErr: { type: String, default: '' },
  /** 「另存一份可改的副本」进行中。 */
  tplBusy: { type: Boolean, default: false },
  /** 计划级示意图名单（只管"跟随模板"那一支，⛔ 不是章节对象上的 `diagram`）。 */
  planDiagrams: { type: Array, default: () => [] },
  /** 已装的地图包（父屏 `mapOptions`）。 */
  mapOptions: { type: Array, default: () => [] },
  /** 地图包还没读到时的那句提示。 */
  mapStateHint: { type: String, default: '' },
  /** 图型下拉的选项（父屏 `const SLOT_KIND_OPTIONS`）。 */
  slotKindOptions: { type: Array, default: () => [] },
  /** 输出形式下拉的选项（父屏 `const SLOT_OUTPUT_OPTIONS`）。 */
  slotOutputOptions: { type: Array, default: () => [] },
  /** 这个槽位**生效**的图型（跟随模板时回落模板声明）。 */
  planSlotKind: { type: Function, required: true },
  /** 这个槽位生效的地图包键。 */
  planSlotMap: { type: Function, required: true },
  /** 这个槽位（按 `章节.槽位` 键）生效的输出形式。 */
  planSlotOutput: { type: Function, required: true },
  /** 「跟随模板」时模板给这个槽位声明的图型（下拉里那句提示）。 */
  inheritKindHint: { type: Function, required: true },
  /** 「跟随模板」时模板给这个槽位声明的输出形式。 */
  inheritOutputHint: { type: Function, required: true },
  /** 图型的数据前提提示（`KIND_DIM_NEEDS`）。 */
  slotKindHint: { type: Function, required: true },
})

const emit = defineEmits([
  'toggle-group', 'save-as', 'edit-structure',
  'heading-focus', 'heading-change', 'label-focus', 'label-change',
  'remove-section', 'add-section', 'remove-slot', 'add-slot', 'reset-structure',
  'set-slot-kind', 'set-slot-map', 'set-slot-output', 'toggle-plan-diagram',
])

function toggleGroup(k) { emit('toggle-group', k) }
function openSaveAs() { emit('save-as') }
function editStructure() { emit('edit-structure') }
function onHeadingFocus(sec) { emit('heading-focus', sec) }
function onHeadingChange(sec) { emit('heading-change', sec) }
function onLabelFocus(sec, li) { emit('label-focus', sec, li) }
function onLabelChange(sec, li) { emit('label-change', sec, li) }
function removeSection(si) { emit('remove-section', si) }
function addSection() { emit('add-section') }
function removeSlot(sec, li) { emit('remove-slot', sec, li) }
function addSlot(sec) { emit('add-slot', sec) }
function resetStructure() { emit('reset-structure') }
function setPlanSlotKind(name, v) { emit('set-slot-kind', name, v) }
function setPlanSlotMap(name, v) { emit('set-slot-map', name, v) }
function setPlanSlotOutput(key, v) { emit('set-slot-output', key, v) }
function togglePlanDiagram(heading, checked) { emit('toggle-plan-diagram', heading, checked) }
</script>
