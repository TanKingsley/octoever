<template>
<aside class="rpt-rail">
<div class="rpt-rail-head">
  <!-- 🆕 2026-10-30：放大镜放在框**里面**（左侧），⛔ 不是框外单独一颗 ——
       框外那颗要跟着框一起排高度，窄屏/换字号时左右会错开半行。
       `pointer-events:none`：它是装饰，点它也算点框（否则点在图标上不聚焦）。 -->
  <div class="rpt-search-wrap">
    <span class="rpt-search-ico" aria-hidden="true" v-html="Icons.search"></span>
    <input v-model="tplQuery" class="rpt-in rpt-search" type="search"
           placeholder="搜索模板（名称 / 用途）" aria-label="搜索模板" />
  </div>
  <!-- 🆕 2026-10-30（第十一轮，用户提出）：「向导建报告」放回**搜索框正下方**，
       与它**同高同宽**（两件 CSS 都是 45px）。⛔ 别退回那一行淡色文字链 ——
       用户的原话是「哪个向导建报告也需要一样的高宽度，放在搜索模版下方」：
       它是一个**动作**，挤在「6 份模板」右侧时既点不准，也看不出是按钮。
       模板数退成下面那行淡字（信息还在，只是不再占按钮的位置）。 -->
  <!-- 🆕 2026-11-01（用户：「向导建报告…不是已经有了自由生成了嘛」）：
       🔴 向导**不建报告、也不建模板** —— 它只把「指标库 + schema 候选」铺成
       一份**计划**的结构与绑定（`confirm` 只回给前端，计划仍走 `savePlan`），
       而计划只有管理员能存 ⇒ 对普通用户这是一条走不出去的入口。
       所以：① 改名为「指标向导 · 配计划」（别再叫"建报告"）；
             ② 挂 `canPlan`；③ 位置仍在搜索框正下方（它需要一个模板作结构起点）。
       普通用户不受影响：他们仍可手动绑定 +「先试一次」，也能建/改自己的个人模板。 -->
  <button v-if="canPlan" type="button" class="tk-btn rpt-wizard-btn" @click="openWizard">
    <span aria-hidden="true" v-html="Icons.sparkle"></span>指标向导 · 配计划
  </button>
  <!-- 🆕 2026-11-01（用户：「新建空白模板…只是一个 svg 放在这行右侧；
       可用与缺模块可以删掉」）：筛选行只剩「全部」计数，右端放新建图标键。
       ⛔ 别把新建键单独占一行（一行文字链比一个 26px 图标更占地方，
       也让这一行的高度和图标对不齐）。派生副本仍走模板卡片底部的「另存」。 -->
  <div class="rpt-filterrow">
    <span v-if="tplState === 'ok'" class="rpt-filter on">全部<b>{{ visibleTemplates.length }}</b></span>
    <button type="button" class="rpt-newtpl" :class="{ on: newTplOpen }"
            :aria-label="newTplOpen ? '取消新建' : '新建空白模板'"
            :title="newTplOpen ? '取消新建' : '新建空白模板'"
            @click="newTplOpen ? cancelNewTpl() : openNewTpl()">
      <span aria-hidden="true" v-html="Icons.plus"></span>
    </button>
  </div>
  <template v-if="newTplOpen">
    <input v-model="newTplName" class="rpt-in rpt-newtpl-in" maxlength="60"
           placeholder="给这份模板起个名字" aria-label="新模板名称" />
    <div class="rpt-actions">
      <button class="tk-btn" :disabled="tplBusy" @click="createBlankTemplate">确定新建</button>
      <!-- 🔴 入口按角色分：管理员走 ②「模板结构」+「存进这份模板」，
           普通用户走卡片底部的「编辑模板结构」（他们没有 ②）。 -->
      <span class="rpt-hint">{{ canPlan ? '建好去右侧「模板结构」改章节，改完点「存进这份模板」' : '建好去右侧「编辑模板结构」改章节' }}</span>
    </div>
  </template>
</div>

<!-- 🔴 三态分开：**别让「还没读到」渲染成「一份模板都没有」**。 -->
<div v-if="tplState === 'loading'" class="rpt-rail-body tk-dim">正在读取模板…</div>
<div v-else-if="tplState === 'error'" class="rpt-rail-body">
  <div class="rpt-rail-err"><b>模板读取失败</b><br />{{ tplErr }}</div>
  <button class="tk-btn" @click="loadAll">重试</button>
</div>
<div v-else-if="!templates.length" class="rpt-rail-body tk-dim">
  平台还没有可用的报告模板；右上「新建空白模板」可以自己建一份。
</div>
<div v-else class="rpt-rail-list" role="listbox" aria-label="报告模板">
  <!-- 🆕 2026-10-31：按业务域分组（用户：「默认模板太少了，只适用于公安行业」）。
       🆕 同日晚：组头变成**折叠开关**（用户：「默认需要折叠吧」）—— 模板长到
       10 份以上时，一屏全展开会把「我的模板」挤出视野。
       🔴 默认**收起**；但**搜索时全部展开**、**选中模板所在的组自动展开**：
       否则用户搜到一个名字、却看见组头下面一片空白（以为是"没搜到"）。 -->
  <template v-for="grp in templateGroups" :key="grp.domain">
    <button type="button" class="rpt-group-h" :aria-expanded="isGroupOpen(grp.domain)"
            @click="toggleRailGroup(grp.domain)">
      <span class="rpt-group-caret" :class="{ open: isGroupOpen(grp.domain) }"
            aria-hidden="true">›</span>
      <span class="rpt-group-name">{{ grp.domain }}</span>
      <span class="rpt-group-n">{{ grp.items.length }}</span>
    </button>
  <div v-if="isGroupOpen(grp.domain)" class="rpt-group-body">
  <!-- 🔴 依赖模块缺的模板**灰显而不是隐藏**：隐藏 = 用户不知道为什么
       没有他要的那份。`title` 里给出原因，行尾一个 `!` 角标。 -->
  <template v-for="t in grp.items" :key="t.id">
  <!-- 🆕 2026-11-01（用户：「自建模板改名与删除放在模板列表这一侧，删除按键武装删除，
       改名双击即可」；再追加「双击之后直接在原名称处修改，不需要下方再加输入框」）：
       删：右侧 22px 图标键，第一下武装（变红 + 「再点一次」），第二下才真删。
       改：双击行名，**整条行换成编辑态**，输入框就落在名字原来的位置。
       🔴 编辑态必须是 `<div>`：`<input>` 是交互内容，HTML 不允许出现在
       `<button>` 里（嵌进去轻则聚焦/回车行为错乱，重则内层被丢掉）。 -->
  <div class="rpt-item-wrap"
       :class="{ sel: picked === t.id, off: !tplReady(t), act: canEditRow(t) }">
  <div v-if="renameId === t.id" class="rpt-item rpt-item-edit"
       :class="{ sel: picked === t.id, off: !tplReady(t) }">
    <span class="rpt-item-dot" aria-hidden="true"></span>
    <span class="rpt-item-main">
      <span class="rpt-item-name">
        <input :ref="setRenameInput" v-model="renameName" class="rpt-rename-in"
               maxlength="60" placeholder="模板新名字" aria-label="模板新名字"
               @keydown.enter.prevent="doRename"
               @keydown.esc.prevent="cancelRowRename"
               @blur="cancelRowRename" />
      </span>
      <span class="rpt-item-meta">Enter 保存 · Esc 取消</span>
    </span>
  </div>
  <button v-else type="button"
          class="rpt-item" :class="{ sel: picked === t.id, off: !tplReady(t) }"
          role="option" :aria-selected="picked === t.id"
          :disabled="!tplReady(t)"
          :title="t.error ? t.error
            : (tplReady(t) ? t.description
              : '依赖的模块「' + t.requires_modules.join('、') + '」在本空间没有开通')"
          @click="pickTemplate(t)"
          @dblclick="startRowRename(t)">
    <span class="rpt-item-dot" aria-hidden="true"></span>
    <span class="rpt-item-main">
      <!-- ⚠️ 名字与角标**分成两个 flex 子项**：`.rpt-item-name` 上一版是
           `overflow:hidden;text-overflow:ellipsis`，角标塞在里面 ⇒
           名字一长就被省略号**连角标一起吃掉**（看不出来是自定义那份）。 -->
      <span class="rpt-item-name"><span class="rpt-item-title">{{ t.name }}</span
        ><span v-if="t.custom" class="rpt-item-badge mine">自定义</span
        ><span v-if="t.visibility === 'private'" class="rpt-item-badge priv">个人</span></span>
      <!-- 第二行**必须能解释"这份为什么不能选"**：`title` 在禁用按钮上常常不弹
           （禁用元素不派发鼠标事件）⇒ 光有一个 `!` 等于什么都没说。
           🆕 S4：坏掉的自定义模板也走这条 —— 它躺在库里、界面却"没有它"，
           用户就查不出"为什么引用了它的计划每期都失败"。 -->
      <span v-if="t.error" class="rpt-item-meta">结构不可用：{{ t.error }}</span>
      <span v-else-if="t.modules_ready" class="rpt-item-meta">
        {{ t.format }} · v{{ t.version }} · {{ t.sections.length }} 章
      </span>
      <span v-else class="rpt-item-meta">缺模块：{{ t.requires_modules.join('、') }}</span>
    </span>
    <span v-if="!tplReady(t)" class="rpt-item-warn" aria-hidden="true">!</span>
    <!-- 🆕 2026-10-30：可点行右侧给一枚**弱化的行进入箭头**。六行长得一样、
         又都不带下划线，"这一行能点"原本只能靠悬停变色才知道。
         `aria-hidden` —— 语义已经由 `role="option"` 承担，读屏不需要重复。 -->
    <span v-else class="rpt-item-go" aria-hidden="true">›</span>
  </button>
  <!-- 编辑态不显示删除键：两枚动作挤在同一行右侧会让人以为"删的是输入的那份草稿"。 -->
  <button v-if="canEditRow(t) && renameId !== t.id" type="button"
          class="rpt-item-del" :class="{ armed: delArmedId === t.id }"
          :aria-label="delArmedId === t.id ? '再点一次确认删除' : '删除这份模板'"
          :title="delArmedId === t.id ? '再点一次确认删除' : '删除这份模板'"
          @click.stop="removeTemplate(t)">
    <span v-if="delArmedId === t.id" class="rpt-item-del-t">确认删</span>
    <span v-else v-html="Icons.close" aria-hidden="true"></span>
  </button>
  </div>
  </template>
  </div>
  </template>
  <div v-if="!visibleTemplates.length" class="rpt-rail-body tk-dim">
    没有匹配「{{ tplQuery }}」的模板。
  </div>
</div>
<!-- 列表脚（原型 `list-foot`）：左 = 总数，右 = 可用性一句话。
     ⛔ 只在读到之后出现：加载中/失败时写"共 0 个"就是拿没读到当没有。 -->
<div v-if="tplState === 'ok' && templates.length" class="rpt-rail-sub">
  <span class="rpt-rail-count">共 {{ templates.length }} 个模板</span>
  <span class="rpt-rail-note" :class="{ warn: railBlockedCount > 0 }">
    {{ railBlockedCount > 0 ? railBlockedCount + ' 个缺模块' : '全部可用' }}
  </span>
</div>
</aside>
</template>

<script setup>
/* 「模板库 · 左栏」—— 从 `ReportsView.vue` 拆出来的**第七块**（拆壳，2026-11-07）。
 *
 * 左栏只回答一件事：**选哪份模板**。它不碰 `form`（右栏的表单状态一个都不在这里）。
 * ⚠️ 逻辑仍全在父屏：分组开关、能不能选（缺模块/结构坏）、改名的时序、删除的武装态、
 * 新建空白模板 —— 这里只有**同名薄壳**转发事件，模板表达式才能逐字保留
 * （结构检查按 `@click="toggleRailGroup(grp.domain)"` / `@click="pickTemplate(t)"` 这些字面找）。
 * 🔴 `isGroupOpen` / `tplReady` / `canEditRow` / `setRenameInput` 是**只读函数**，直接当 prop
 * 传下来并在模板里按原名调用；⛔ 别在子件里重写一份判据（两份会漂，而漂的那份不报错）。
 */
import { Icons } from './icons.js'

defineProps({
  /** 搜索框（`v-model`）。 */
  tplQuery: { type: String, default: '' },
  /** 「新建空白模板」那个输入框（`v-model`）。 */
  newTplName: { type: String, default: '' },
  /** 行内改名的输入框（`v-model`）；提交/取消的时序在父屏。 */
  renameName: { type: String, default: '' },
  canPlan: { type: Boolean, default: false },
  newTplOpen: { type: Boolean, default: false },
  /** 'loading' | 'error' | 'ok' —— 三态必须分开，⛔ 别让"还没读到"画成"一份都没有"。 */
  tplState: { type: String, default: 'loading' },
  tplErr: { type: String, default: '' },
  templates: { type: Array, default: () => [] },
  visibleTemplates: { type: Array, default: () => [] },
  templateGroups: { type: Array, default: () => [] },
  picked: { type: [String, Number], default: '' },
  renameId: { type: [String, Number], default: '' },
  delArmedId: { type: [String, Number], default: '' },
  tplBusy: { type: Boolean, default: false },
  railBlockedCount: { type: Number, default: 0 },
  isGroupOpen: { type: Function, default: () => false },
  tplReady: { type: Function, default: () => false },
  canEditRow: { type: Function, default: () => false },
  /** 行内改名输入框的 `:ref` 回调（父屏用它把焦点放进去）。 */
  setRenameInput: { type: Function, default: () => {} },
})

/* 三个 `v-model`：搜索词 / 新模板名 / 改名草稿。 */
const tplQuery = defineModel('tplQuery', { type: String, default: '' })
const newTplName = defineModel('newTplName', { type: String, default: '' })
const renameName = defineModel('renameName', { type: String, default: '' })

const emit = defineEmits(['open-wizard', 'toggle-group', 'pick', 'rename-start',
  'rename-commit', 'rename-cancel', 'remove', 'open-new', 'cancel-new',
  'create-blank', 'retry'])

/* 🔴 十一个**同名薄壳**：名字与搬走之前逐字相同。 */
function openWizard() { emit('open-wizard') }
function toggleRailGroup(name) { emit('toggle-group', name) }
function pickTemplate(t) { emit('pick', t) }
function startRowRename(t) { emit('rename-start', t) }
function doRename() { emit('rename-commit') }
function cancelRowRename() { emit('rename-cancel') }
function removeTemplate(t) { emit('remove', t) }
function openNewTpl() { emit('open-new') }
function cancelNewTpl() { emit('cancel-new') }
function createBlankTemplate() { emit('create-blank') }
function loadAll() { emit('retry') }
</script>
