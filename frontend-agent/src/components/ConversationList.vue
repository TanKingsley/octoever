<!-- 历史对话浮层（2026-10-05）——「我刚才那条对话去哪了」。

     入口在 composer 那一排（`views/ChatView.vue` 的 `.foot-right`，紧挨「新对话」）。
     🔴 **为什么是那一排**：它**所有人可见**；而左边那根栏是 `level>=100` 才渲染的
     （`App.vue` 的 `canConfigAgent`）——「找回我刚才的对话」是**全员**需求。

     🔴🔴 **为什么是这个文件而不是塞进 `ChatView.vue`**：那个文件已经 1389 行（本仓最大）。
     本仓既有分法 = 有状态的子面板放 `components/`（`AgentConfigPanel` / `TracePanel`），
     `views/` 只放页面壳。

     🔴 **列表不进 store 常驻**：`stores/app.js` 明写「每次挂载都从服务端重新还原，
     比在 store 里维护一份易失副本更不容易漂」⇒ 本组件**打开时现取、关闭即弃**。

     ⚠️ **本仓 `frontend-agent` 里没有任何 popover / dropdown 先例**（grep 零命中）
     ⇒ 层级与裁剪是**自己写清**的，⛔ 别指望抄一个现成的：
     · 挂 `.chat-wrap` 的定位上下文（它有 `position:relative`）；
     · ⛔ **不放进 `.msg-area`** —— 那是滚动容器，`position:absolute` 的孩子会跟着内容滚走
       （「回到最新」那颗按钮踩过同一个坑，`ChatView.vue` 顶部那段注释记着完整理由）；
     · `.chat-wrap` 是 `overflow-y:hidden` ⇒ 浮层自己要有 `max-height` + 内部滚动，
       否则超出上边界会被**裁掉**，而裁掉多少取决于窗口高度（是个**活**的东西）。

     🔴🔴 **「点浮层外面关掉」用的是 document 监听 + 触发按钮上的 `@click.stop`**，
     ⛔ 不是"铺一层全屏遮罩"：遮罩也在 `.chat-wrap` 里，一样会被 `overflow-y:hidden` 裁。
     ⛔ 也**不是** `cursor:help` 那一类（用户为那个问号光标报过两次）—— 这里没有任何
     `title` 之外的悬停依赖，`title` 是原生 tooltip，不换光标。 -->
<template>
  <div v-if="open" ref="popEl" class="conv-pop" @click.stop>
    <div class="conv-pop-head">
      <span>历史对话</span>
      <button class="conv-act" title="关闭" @click="close">
        <span v-html="Icons.close"></span></button>
    </div>

    <div v-if="loading" class="conv-hint">读取中…</div>
    <!-- 🔴 拉失败**必须说出来**：⛔ 不能渲染成"还没有对话" ——
         那会让用户以为记录被清了（真实原因是这次没读到）。 -->
    <div v-else-if="err" class="conv-hint conv-hint-err">{{ err }}</div>
    <div v-else-if="!rows.length" class="conv-hint">还没有对话。</div>

    <ul v-else class="conv-rows">
      <li v-for="r in rows" :key="r.conversation_id" class="conv-row"
          :class="{ on: r.conversation_id === currentId }">

        <!-- ── 改名态：就地变输入框（⛔ 不叠二级层）──────────────────────── -->
        <template v-if="editing === r.conversation_id">
          <input class="conv-input" v-model="draft" maxlength="200"
                 @keydown.enter.stop.prevent="commitRename(r)"
                 @keydown.esc.stop.prevent="cancelEdit" />
          <button class="conv-act" title="保存" :disabled="busy === r.conversation_id"
                  @click="commitRename(r)"><span v-html="Icons.check"></span></button>
          <button class="conv-act" title="取消" @click="cancelEdit">
            <span v-html="Icons.close"></span></button>
        </template>

        <!-- ── 常态（🗑 自己是「武装态」的载体，见 `onTrash`）────────────── -->
        <template v-else>
          <button class="conv-open" :disabled="sending" :title="rowTitle(r)"
                  @click="pick(r)">
            <span class="conv-title">{{ r.title || '新对话' }}</span>
            <!-- 🔴 武装时那半句元信息**换成一句话**（`12 轮 · 3 天前` → `ARMED_TEXT`）：
                 武装态只有一个红色图标是不够的 —— 用户得知道"再点会发生什么"。
                 ⚠️ 它落在 `.conv-open` **里面**：点它等于点这一行（`pick`），
                 而 `pick` → 浮层关闭 → `watch(open)` 把武装清掉，所以不会留下悬空的武装态。 -->
            <span class="conv-meta" :class="{ 'conv-meta-armed': isArmed(r) }">{{
              isArmed(r) ? ARMED_TEXT : metaOf(r) }}</span>
          </button>
          <button class="conv-act" title="重命名" @click="startEdit(r)">
            <span v-html="Icons.edit"></span></button>
          <button class="conv-act conv-danger" :class="{ armed: isArmed(r) }"
                  :title="isArmed(r) ? ARMED_TEXT : delTitle(r)"
                  :disabled="delDisabled(r)" @click="onTrash(r)">
            <span v-html="Icons.trash"></span></button>
        </template>
      </li>
    </ul>

    <div class="conv-pop-foot">最多 100 条 · 仅最近 30 天</div>
  </div>
</template>

<script setup>
/* 🔴 这个组件**可以直接发请求**（先例 = `components/ExtSkillForm.vue` 里调 `app.api(...)`），
   但会话动作仍然全部走 store 那四个动作 —— 它们的注释写明了「指针的改动只有一个入口」。 */
import { ref, computed, watch, nextTick, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from './icons.js'
import { relTime } from '../lib/reltime.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  currentId: { type: String, default: '' },
  /* 在跑的那轮还没结束。用途**只有两个**（见 `pick` 与 `delDisabled`）。 */
  sending: { type: Boolean, default: false },
})
const emit = defineEmits(['close', 'pick', 'changed'])

const app = useAppStore()
const convs = ref([])
const loading = ref(false)
const err = ref('')
const editing = ref('')
const confirming = ref('')
const draft = ref('')
const busy = ref('')
const popEl = ref(null)

/** 列表 + **顶部常驻当前那行**。
 *
 *  🔴 为什么必须常驻：服务端只列**有轮次的**线程（那道 INNER JOIN 就是筛选本身）。
 *  用户一点「新对话」，当前线程就是一条**零轮次**的线程 ⇒ 它在列表里**根本不存在**
 *  ⇒ 整个浮层没有任何一行是"当前"，「我在哪」没有答案。
 *  ⇒ 当前 id 不在返回列表里时，顶部补一行 `virtual` 占位（标题如实显示「新对话」）。
 *
 *  ⚠️ 占位行的轮次数**只能是 0** —— 它就是因为"零轮次"才不在列表里的，不是我们懒得查。
 *  ⚠️ 空串（前端还没定线程）**不补**：那是"还没有线程"，不是"有一条空线程"。
 *  ✅ 顺带：这也让「当前线程是空的」这个状态**看得见**（§2.4 的代价就在这儿收口）。 */
const rows = computed(() => {
  const list = convs.value
  const id = props.currentId
  if (!id || list.some(c => c.conversation_id === id)) return list
  return [{ conversation_id: id, title: '新对话', turns: 0, updated_at: '' }, ...list]
})

/** 行右侧那半句：`12 轮 · 3 天前`。
 *  🔴 `turns` 是**服务端数的**（SQL `COUNT`），⛔ 不是前端拿轮次数组 `length` 算的 ——
 *  那个有 200 条上限，长线程会**算少**，而"算少"正好把"轮次跳号"这个事实藏起来。 */
function metaOf(r) {
  const n = Number(r.turns) || 0
  const t = relTime(r.updated_at)
  return t ? `${n} 轮 · ${t}` : `${n} 轮`
}

function rowTitle(r) {
  return props.sending ? '正在作答，等这一轮结束再切换' : '打开这条对话'
}

/* 🔴 **`sending` 时禁用切换**（与「新对话」一致）。理由不是"会坏" ——
   `done` 那条守卫（`ChatView`）保证串台在**状态层面**已经被挡住；
   挡不住的是**观感**：切走会把 `messages` 整块换掉 ⇒ 眼前那条**正在生成**的答案
   凭空消失（服务端还在跑、结果照常落进**旧**线程）。对用户来说"看着没了"就是坏了。 */
function pick(r) {
  if (props.sending) return
  emit('pick', r.conversation_id)
}

/* 🔴 **删除：只有"当前那条 + 正在作答"才禁用**，删别的线程不受影响。
   不禁的话，正在跑的那轮会往一条**已删**的线程里落轮次。
   ⚠️ 服务端那半**没有**额外守卫（`append_turn` 在行已被删时静默返回 `False`），
   所以**这条前端门就是唯一的门** —— 别以为后端兜着。 */
function delDisabled(r) {
  return props.sending && r.conversation_id === props.currentId
}
/* 🔴🔴 **这个按钮一次删两样东西**（2026-10-06 批 5，设计稿 §8.3）：
   对话记录**和**从这条对话里提炼出的**长期记忆**（服务端 `conversation_store.delete`
   连带 `detach_sources`）。⇒ 措辞**必须说出来**，否则它就是一句谎 ——
   用户以为只丢了一屏聊天记录，实际丢的是「平台记住的关于我的事」，
   而后者**不会**跟着 30 天 TTL 走（`docs/archive/agent-long-term-memory-design.md` §8.1 第 1 条：
   记忆比记录活得久，且用户看不见）。
   ⚠️ 措辞只说"连带记忆"，⛔ 不写"不可恢复"这类空话：那句对每个删除动作都成立，
   不构成一条**会改变动作**的信息。 */
const ARMED_TEXT = '再点一次即删除（连带记忆）'
function delTitle(r) {
  return delDisabled(r) ? '正在作答，等这一轮结束再删除' : '删除这条对话（连带从它提炼的记忆）'
}

function close() { emit('close') }

async function fetchList() {
  loading.value = true
  err.value = ''
  try {
    convs.value = await app.listConversations()
  } catch (e) {
    err.value = '读取失败：' + ((e && e.message) || e)
    convs.value = []
  } finally {
    loading.value = false
  }
}

/* 打开时现取；**关闭即弃**（`convs` 清空）—— 见文件头那段"不进 store 常驻"。
   🔴 **`immediate: true` 不是风格**：它管的是"挂载时 `open` 已经是 `true`"这条路
   （父级哪天加了 `v-if`、或别的屏把本组件带着 `open=true` 挂上去）。
   没有它，`watch` 只在 `false → true` **变化**时跑 ⇒ 那条路上**永远不取数**，
   浮层停在"读取中…"，而 build 与全部结构检查全绿。`open=false` 时那支是空操作。 */
watch(() => props.open, async (v) => {
  if (v) {
    editing.value = ''; confirming.value = ''; draft.value = ''
    await fetchList()
    /* 🔴 回来之后**再判一次 `props.open`**：取数期间用户可能已经把它关了
       （点一下开、再点一下关，比一次往返快）。不判就会留下一个**没人摘掉的
       document 监听** —— `onDocClick` 里有 `if (props.open)` 所以点它没反应，
       但它会一直挂到组件卸载（`ChatView` 是 `v-if` 挂载的 ⇒ 可能挂很久）。
       ⚠️ 顺带：监听**注册在取数之后**是有意的 —— 打开的那一下点击就不会被它接住。 */
    if (props.open) document.addEventListener('click', onDocClick)
  } else {
    document.removeEventListener('click', onDocClick)
    convs.value = []
  }
}, { immediate: true })
onBeforeUnmount(() => document.removeEventListener('click', onDocClick))

/* ⛔ 触发按钮上有 `@click.stop`（`ChatView`），否则它自己那一下会冒泡到这里
   ⇒ 点开的那一瞬间立刻被关掉。 */
function onDocClick() { if (props.open) close() }

/* ── 改名 ──────────────────────────────────────────────────────────────── */
function startEdit(r) {
  editing.value = r.conversation_id
  draft.value = r.title || ''
  confirming.value = ''
  nextTick(() => {
    const el = popEl.value && popEl.value.querySelector('.conv-input')
    if (el) { el.focus(); el.select() }
  })
}
function cancelEdit() { editing.value = ''; draft.value = '' }

/** 🔴 **提交前先判"trim 后为空"**，与服务端那道 400 是**同一条不变式**：
    空标题存进去的话，下一轮提问会被 `append_turn` 的
    `if not conv.title or conv.title == "新对话"` 当成"还没起过名"直接覆盖
    ⇒ 用户看到「我改的名字自己变回去了」，而且**不报错**。
    前端先拦只是省一次往返；**真判据在服务端**，别以为有这道就不用后端那道。 */
async function commitRename(r) {
  const title = (draft.value || '').trim()
  if (!title) { app.t('名字不能为空', 'error'); return }
  busy.value = r.conversation_id
  try {
    await app.renameConversation(r.conversation_id, title)
    editing.value = ''
    /* 🔴 改名成功后**重取列表**，⛔ 不本地改那一行：
       服务端**不 bump `updated_at`** ⇒ 那一行**不重排**（用户改完名字，
       那行不会当着他的面跳走）。本地排序会和这个打架 —— 排序真相在服务端。 */
    await fetchList()
    emit('changed')
  } catch (e) {
    app.t('改名失败：' + ((e && e.message) || e), 'error')
  } finally { busy.value = '' }
}

/* ── 删除：🗑 自己进「武装态」，第二下才真删（2026-10-06）──────────────────
   🔴 **用户原话**：「点击删除要不直接弄成武装态」。这一版换掉的是上一版
   —— 上一版第一下把**整行**换成「删除这条对话？[删除][取消]」。
   为什么换：① 整行换文字让**行高与列宽都跳一下**（同一行先变成三个文字宽的按钮）；
   ② 它多出两个**文字**按钮，而这一列本来全是图标，`min-height` 那套行高账当场被撑开；
   ③ 「这一行没了」这件事，用**那颗键自己的状态**表达比用"整行换一屏文字"更不含糊。
   ⛔ 不做二级窗、⛔ 不弹原生 `confirm` —— 本仓既有纪律是「就地做」（设计稿 §3.2）。

   ⚠️ 与上一版相比**不是**在降低保护：第一下仍然什么都不删，第二下才删，
   且第二下之前那颗键**明显变了样**（实心红 + 那半句元信息改成「再点一次即删除」）。 */
function isArmed(r) { return confirming.value === r.conversation_id }

/* 🔴 武装态只有**三个**入口/出口，⛔ 别在别处再写一份清除：
     · 点这一行的 🗑：未武装 ⇒ 武装；已武装 ⇒ 真删（本函数）
     · 点 ✎（`startEdit` 里清）—— 改名与删除是同一行的两种"待办"，不能同时挂着
     · 关掉再打开浮层（`watch(open)` 的 `if (v)` 那支清）
   ⚠️ 服务端那道门**没有**对应守卫（`append_turn` 在行已被删时静默返回 `False`），
   所以"删的是当前那条且正在作答"这条前端门（`delDisabled`）**是唯一的门**。 */
function onTrash(r) {
  if (!isArmed(r)) { confirming.value = r.conversation_id; editing.value = ''; return }
  commitDelete(r)
}

async function commitDelete(r) {
  busy.value = r.conversation_id
  try {
    const wasCurrent = await app.removeConversation(r.conversation_id)
    confirming.value = ''
    await fetchList()
    /* 🔴 **删的是当前那条** ⇒ 必须让 `ChatView` 把 `messages` 一起清。
       这条纪律与「切换」**完全一样**（指针与消息一起换）——
       ⛔ 别在这里自己清什么，store 只负责指针那半（`messages` 是 ChatView 的局部状态）。 */
    if (wasCurrent) emit('pick', '')
  } catch (e) {
    app.t('删除失败：' + ((e && e.message) || e), 'error')
  } finally { busy.value = '' }
}
</script>
