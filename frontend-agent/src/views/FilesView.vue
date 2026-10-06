<template>
  <div class="files-view">
    <h2>文件</h2>
    <p>
      你在这个空间里<strong>传过和导出过的</strong>文件 —— 对话里上传的附件，
      以及模型用「导出文件」生成的文档。每一条都能<strong>下载回原样</strong>。
      <span class="tk-dim">这里看不到别的空间、也看不到别人传的文件。</span>
    </p>

    <div class="tk-bar">
      <button class="tk-btn" :disabled="state === 'loading'" @click="load()">
        <span v-html="Icons.refresh"></span> 刷新
      </button>
      <!-- 🔴 **不要"顺手加个上传按钮"**：附件的作用域是**会话级**（它是"这次对话挂着
           的文件"）。从这一屏上传就得先**凭空建一条线程**，而那条线程在这一屏里
           **不可见**（这一屏按用户列、不按会话）—— 用户会看到一份文件出现，
           却不知道它属于哪次对话，下次提问也不会带上它。上传的入口是对话屏。 -->
      <span class="tk-dim">在「对话」里上传文件；模型导出的文档也会出现在这里</span>
      <span v-if="note" class="tk-note" style="margin:0 0 0 auto">{{ note }}</span>
      <span v-if="err" class="tk-note err" style="margin:0 0 0 auto">{{ err }}</span>
    </div>

    <div v-if="state === 'loading'" class="empty-fill" style="padding:40px 0;">
      <span class="tk-spin" style="width:14px;height:14px"></span>
      <div style="margin-top:10px">正在读取文件…</div>
    </div>

    <!-- 🔴 `ok=false` ≠ 没有文件（`stores/app.js::listMyFiles` 那段）。
         两者合成一个空态的话，数据库抖一下界面就说「你还没有文件」——
         那是句**假话**，用户据此以为自己传丢了。 -->
    <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>读取失败</b><br>{{ err }}</div>
    </div>

    <div v-else-if="!rows.length" class="empty-fill">
      <div class="eh">还没有文件</div>
      <div class="es">去「对话」里把一份文档拖进输入框上方的那一条，或者让模型
        「把结果导出成 docx」—— 两种都会出现在这里。</div>
    </div>

    <template v-else>
      <div class="fl-rows">
        <div v-for="r in rows" :key="r.id" class="fl-row">
          <span class="fl-ico" v-html="Icons.doc"></span>
          <div class="fl-main">
            <!-- 🆕 2026-10-07：**哪几份是新的**。
                 侧栏角标只回答了"有没有"，回答不了"是哪一份" —— 而后者才是用户
                 点进来要的东西（一列文件名里认不出哪份是刚导出的）。
                 🔴 标记放在**名字里面、文字之前**（⛔ 不是另起一行、也不是放名字后面）：
                 · 另起一行 ⇒ `.fl-main` 是竖排的，会多出一行空档；
                 · 放名字后面 ⇒ 这个名字正好被 `text-overflow:ellipsis` 截断时，
                   标记跟着一起被吃掉 —— 而**长文件名恰恰是最需要标出来的**那种。
                 放前面则无论名字多长都看得见。
                 ⚠️ 不为此把 `.fl-name` 改成 flex：那三条（`nowrap` / `overflow`
                 / `ellipsis`）被 Ⓩ2 与变异 Z3 钉子，改名/挪走就是**改松一条判据**。
                 🔴 只在**这一次访问**里标：`newIds` 是进屏那一刻算的（见 `load()`），
                 水位同时被推走 ⇒ 刷新之后它们就是"看过的"了，标记也该没。 -->
            <div class="fl-name" :title="r.filename"><span v-if="newIds.includes(r.id)" class="fl-new">新</span>{{ r.filename }}</div>
            <div class="tk-dim">
              <span>{{ sizeText(r.size_bytes) }}</span>
              <span> · {{ timeText(r.created_at) }}</span>
              <span> · 会话 {{ shortId(r.conversation_id) }}</span>
              <span v-if="r.text_chars"> · 解析出 {{ r.text_chars }} 字</span>
            </div>
            <!-- 🆕 2026-10-07：这一份**不再在那次对话里展示**（⛔ 不是删除）。
                 🔴 不标出来的话，用户在对话里点了 chip 上那颗 `×`、回这一屏找不到
                 任何变化，只会以为"文件没了" —— 而它其实**一行一字节都没动**，
                 只是那条对话不再读它了（真删是这一屏上那颗「删除」，逐份 + 确认）。
                 ⚠️ 与 `.fl-bad` **可以同时出现**（不展示 + 解析失败），两条各占一行、
                 互不覆盖。⛔ 别用红色（那是失败的颜色）。 -->
            <div v-if="r.detached_at" class="fl-detached">
              已从该对话移除展示 —— 文件还在，可下载
            </div>
            <!-- 🔴 失败**必须说出来**，而且要把 `error` 那句原文带上：
                 它是服务端给的一句话（"扫描件读不出文字" / "缺少解析依赖"）——
                 只显示一个"失败"标记，用户唯一能做的就是再传一遍，然后一样失败。 -->
            <div v-if="r.status !== 'ready'" class="fl-bad">
              {{ r.error || '这份文件没有解析成功（内容这轮用不了，但文件本身能下载）' }}
            </div>
          </div>
          <a class="tk-btn" :href="app.attachmentUrl(r.conversation_id, r.id)" download>下载</a>
          <button v-if="armed === r.id" class="tk-btn danger armed" @click="doDelete(r)">确认删除</button>
          <button v-else class="tk-btn danger" @click="armed = r.id"
                  @blur="armed = ''" title="删掉这份文件（文件本身与解析产物一起删）">删除</button>
        </div>
      </div>
      <p v-if="truncated" class="tk-note" style="margin-top:10px">
        只显示了最近的 {{ limit }} 条 —— 更早的文件没有列出来。
      </p>
    </template>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
/* 🔴 `sizeText` **不在这里定义**：对话屏的附件 chip 显示的是同一个数，
   两处各写一份迟早只改一处 —— 而那种漂移两边**都看着对**（同 `stores/app.js`
   里「下载路径只拼一份」那条推理）。 */
import { sizeText } from '../lib/format.js'

const app = useAppStore()

const rows = ref([])
const state = ref('loading')
const err = ref('')
const note = ref('')
const truncated = ref(false)
const limit = ref(0)
/* 删除的**武装态**（照 `ConversationList.vue` 的拍板）：一次点击只把按钮换成
   「确认删除」，⛔ 不弹 `confirm()` —— 那里是一次会话级删除，这里删的是**一份文件**，
   误删的代价与"再传一遍"相当，一个二次确认足够。 */
const armed = ref('')
/* 🆕 2026-10-07：进这一屏的那一刻**比水位新**的那几份（主区那一行上的「新」标记）。
   🔴 它只在**这一次挂载**里算一次（见 `load()` 里那个 `seen` 开关）：
   每刷一次都重算的话，删完一份触发的 `load()` 会让刚标出来的几个「新」
   **当场消失**（水位已经被推走了），而用户只是删了别的文件。 */
const newIds = ref([])
/** `newIds` 只在**本组件的这一条命**里算一次（⛔ 不是每次 `load()`）。见上面那段。 */
let seen = false

/** 收 `{attachments, count, limit, truncated, ok}` —— 见 `stores/app.js::listMyFiles`。 */
async function load() {
  state.value = 'loading'; err.value = ''; note.value = ''
  try {
    const d = await app.listMyFiles()
    if (!d.ok) {
      /* 🔴 这里**不是** `rows = d.attachments` 就完事：`ok=false` 是读失败，
         把它当成空列表就是那句「你还没有文件」的假话。 */
      state.value = 'error'
      err.value = '服务端读不到文件列表（不是"你没有文件"）。请稍后重试。'
      return
    }
    rows.value = d.attachments || []
    truncated.value = !!d.truncated
    limit.value = d.limit || 0
    /* 🆕 2026-10-07：进屏即"已读" —— 侧栏那颗角标就是在这儿清零的。
       🔴 **顺序反了就是空名单**：`newFileIds()` 要在 `markFilesSeen()` **之前**调
       （后者把水位推到最新，之后这份名单永远是空的）—— 反了的表现是
       「点了角标进来，一份都没标出来」，而角标**确实**清掉了，所以看着像标错了。
       🔴 只在**第一次**成功的 `load()` 里做：`load()` 同时服务于「刷新」按钮与
       删完重拉，每次都做的话，删掉一份别的文件会让手上的「新」标记全掉
       （水位已经推走、名单重算为空）。
       ⚠️ 走 `ok === false` 那一支时**什么也不做**（它在上面 `return` 掉了）：
       读失败等于**这一屏什么都没给用户看**，这时推水位 = 把没看过的文件
       当成看过了 —— 角标再也回不来，而用户确实没看见它们。 */
    if (!seen) {
      seen = true
      newIds.value = app.newFileIds(rows.value)
      app.markFilesSeen(rows.value)
    }
    state.value = 'ok'
  } catch (e) {
    state.value = 'error'
    err.value = (e && e.message) || '加载失败'
  }
}

async function doDelete(r) {
  armed.value = ''
  try {
    await app.deleteAttachment(r.conversation_id, r.id)
    /* 🔴 删完**重拉**而不是本地 `filter` 掉：本地删掉的话，"服务端其实没删成"
       （那条端点回 404 我们就当成功）在这一屏上永远看不出来 —— 刷新一下它又回来了。
       ⚠️ 那句提示必须写在 `await load()` **之后**：`load()` 开头会把 `note` 清空
       （它同时服务于"刷新"按钮），写在前面就是一行**永远看不见**的代码。 */
    await load()
    note.value = '已删除：' + r.filename
  } catch (e) {
    err.value = '删除失败：' + ((e && e.message) || e)
  }
}

function shortId(v) {
  return v ? String(v).slice(0, 6) : '—'
}

/** ⚠️ 服务端回的是 **naive** 时间串（无时区后缀）。`new Date()` 对无后缀的串按**本地时区**
 *  解析（ES 规范：date-time 形式缺时区 ⇒ 本地），而库里存的正是 `datetime.now()` 的本地值
 *  ⇒ 两边口径一致，⛔ 别给它补 `Z`（补了就是凭空加 8 小时）。 */
function timeText(v) {
  if (!v) return '—'
  const d = new Date(v)
  if (isNaN(d.getTime())) return String(v)
  const p = n => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

onMounted(load)
</script>
