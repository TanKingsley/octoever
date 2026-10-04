<template>
  <div class="skv-view">
    <h2>上传技能</h2>
    <p>
      把一个技能包（zip）装上平台 —— 包内一个 <code>SKILL.md</code> 写明它是什么。
      <span class="skv-dim">装上来只是「平台有了这条」；要让它进某个空间的系统提示词，
      还得在工作台的「技能」组里勾上。</span>
    </p>

    <!-- 🔴 与「统计」屏（`AgentStatsView.vue` 的 `.stv-scope`）同一条纪律：
         这一屏画的是**平台级**的东西 —— 装进来的技能对**全部空间**可见（各空间再各自勾选），
         所以它不属于任何一个空间的配置面。不说出来，管理员会以为"只影响我这个空间"。 -->
    <div class="skv-scope">
      <span v-html="Icons.shield" class="skv-scope-ico"></span>
      <div>
        <b>这是平台级操作</b> —— 装上的技能对<b>全部空间</b>可见，各空间再各自勾选启用。
        <span class="skv-dim">仅超管可见（服务端按超管判定，非超管打开本屏会读到 403）。</span>
      </div>
    </div>

    <!-- ══ 上传卡 ══════════════════════════════════════════════════════════ -->
    <div class="skv-card">
      <div class="skv-card-h">
        <span v-html="Icons.upload" class="skv-h-ico"></span>
        <span>上传技能包</span>
      </div>
      <div class="skv-row">
        <label class="skv-check">
          <input type="checkbox" v-model="overwrite">覆盖同 id 的已装技能
        </label>
        <button class="tk-btn primary" @click="pickZip" :disabled="uploading">
          <span v-if="uploading" class="tk-spin" style="width:11px;height:11px"></span>
          {{ uploading ? '上传中…' : '选择 zip 并上传' }}
        </button>
      </div>
      <!-- 🔴 提示归**调用点**（`stores/app.js::api()` 自己一字不弹）—— 这是本仓
           反馈层的既有纪律，⛔ 别把成功/失败提示搬进 store。 -->
      <div v-if="msg" class="skv-msg" :class="msgOk ? 'ok' : 'err'">{{ msg }}</div>

      <!-- ⚠️ 这一屏的**上限口径来自服务端**（`max_skills` / `max_description_chars` /
           `max_body_chars` 就在 GET 的响应里）：写死一份 = 第二个事实源，后端一改这里就说谎。
           ⛔ 也**不**在这里写 zip 的字节上限 —— 它没随响应下发，而 400 的提示里已经写清了
           （宁可不写，也不编一个数）。这条与门户那份是逐字同一条纪律。 -->
      <div class="skv-help">
        包内必须有一个 <code>SKILL.md</code>（开头一段 YAML：<code>id</code> / <code>name</code> /
        <code>description</code> / <code>version</code>）。同类 zip 会被当场校验（防目录穿越、
        防符号链接、防解压炸弹），不合规一律拒收。
        <template v-if="maxSkills">上限：最多 <strong>{{ maxSkills }}</strong> 条 ·
          说明 ≤ <strong>{{ limits.maxDescriptionChars || '—' }}</strong> 字 ·
          正文 ≤ <strong>{{ limits.maxBodyChars || '—' }}</strong> 字。</template>
      </div>

      <!-- 🔴 这条**必须写在按下按钮之前**：同 id 同 version 换内容会被服务端拒，
           而拒绝理由（"改回原来的内容，或把 version 升上去"）如果只在失败之后才
           出现，管理员的第一反应是"平台抽风了"，然后重传同一个包（再被拒一次）。
           与服务端那句 `SkillInstallError` **说的是同一件事**，⛔ 别只留一边。 -->
      <div class="skv-help">
        <strong>同一个版本号的内容必须一字不变</strong>：装过的 id + version 再传一次、
        而正文或附件改了，会被<b>拒收</b>（不然按版本号归类的历史记录会混进两套正文，
        事后看不出来）。改过内容就把 <code>SKILL.md</code> 里的 <code>version</code>
        升上去再传，并在上面勾「覆盖同 id 的已装技能」。
      </div>
    </div>

    <!-- 🔴 「盘上有目录、却读不出来」必须有一处看得见（同 `catalog.unknown_ids` 的理由）：
         没有它，用户会以为"我传过了"，而实际是某个字节让它没成为一条技能。 -->
    <div v-if="problems.length" class="skv-card skv-card-bad">
      <div class="skv-card-h bad">
        <span v-html="Icons.alert" class="skv-h-ico"></span>
        <span>读不出来的目录 ({{ problems.length }})</span>
      </div>
      <ul class="skv-problems">
        <li v-for="p in problems" :key="p">{{ p }}</li>
      </ul>
    </div>

    <!-- ══ 已装清单 ════════════════════════════════════════════════════════ -->
    <div class="skv-card">
      <div class="skv-card-h">
        <span v-html="Icons.upload" class="skv-h-ico"></span>
        <span>已装技能 ({{ rows.length }})</span>
        <!-- 🔴 与「外部工具」屏那两颗**同形**（`Icons.doc` + 选中数）：同一个动作
             在两个屏上长得不一样，会被读成两件不同的事。
             ⚠️ 选中 N 条 = **N 次下载**（一条技能一个 zip，见下面 `exportPicked`）。 -->
        <button v-if="rows.length" class="tk-btn sm skv-h-act"
                :disabled="!picked.length || exporting" @click="exportPicked">
          <span v-html="Icons.doc"></span> 导出选中（{{ picked.length }}）
        </button>
      </div>

      <!-- 🔴 三态：**别让「还没读到」渲染成「一条都没有」** —— 本仓反复吃过的形状。
           本屏尤其致命：一个假空态会让人以为"上传失败了"，然后重传一次。 -->
      <div v-if="state === 'loading'" class="empty-fill" style="padding:30px 0;">
        <span class="tk-spin" style="width:14px;height:14px"></span>
        <div style="margin-top:10px">正在读取已装技能…</div>
      </div>

      <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div><b>读取失败</b><br>{{ msg }}</div>
      </div>

      <div v-else-if="!rows.length" class="empty-fill">
        <div class="eh">平台还没有上传过技能</div>
        <div class="es">用上面的「选择 zip 并上传」装第一条 —— 它随后会出现在每个工作台左栏的「技能」组里。</div>
      </div>

      <table v-else class="skv-table">
        <thead><tr>
          <th style="width:34px">
            <!-- ⚠️ 全选走 `@change`，⛔ 不是 `@click`：`@click` 在"勾上"这件事上
                 与浏览器自己的 toggle 抢同一个动作（本仓在服务级导出那批踩过，
                 现场是**永远勾不上**）。`@change` 才是状态落定之后那一次。 -->
            <input type="checkbox" :checked="allPicked" @change="toggleAll($event)"
                   title="全选 / 全不选">
          </th>
          <th style="width:150px">名称</th>
          <th style="width:150px">id</th>
          <th style="width:70px">版本</th>
          <th>说明</th>
          <th style="width:130px">包内文件</th>
          <th style="width:80px">正文字数</th>
          <th style="width:170px">操作</th>
        </tr></thead>
        <tbody>
          <tr v-for="s in rows" :key="s.id">
            <td><input type="checkbox" :value="s.id" v-model="picked"></td>
            <td><span class="skv-nm">{{ s.name || s.id }}</span></td>
            <td><code class="skv-id">{{ s.id }}</code></td>
            <td class="skv-c">{{ s.version || '—' }}</td>
            <td class="skv-c skv-desc">{{ s.description || '—' }}</td>
            <td class="skv-c">{{ (s.files || []).join('、') || '—' }}</td>
            <td class="skv-c">{{ s.body_chars }}</td>
            <td style="white-space:nowrap">
              <!-- 🔴 导出**没有二次确认**（卸载才有）：它只读、盘上一个字节都不动，
                   而且浏览器自己还有"另存为"那一步。给它加确认 = 让安全的动作
                   比危险的动作更贵，用户会学会闭着眼点"确定"。 -->
              <button class="tk-btn sm" :disabled="exporting" @click="exportOne(s)">
                <span v-html="Icons.doc"></span> 导出
              </button>
              <!-- 🔴 卸载要**二次确认**：它是真删盘上的目录、且不可撤销。 -->
              <template v-if="deletingId === s.id">
                <span class="skv-confirm">确定卸载？
                  <button class="tk-btn danger sm" @click="uninstall(s.id)">确认</button>
                  <button class="tk-btn sm" @click="deletingId = null">取消</button>
                </span>
              </template>
              <button v-else class="tk-btn danger sm" @click="deletingId = s.id">
                <span v-html="Icons.trash"></span> 卸载
              </button>
            </td>
          </tr>
        </tbody>
      </table>

      <!-- ⚠️ 卸载是**真删目录**、且**不检查引用面**（`uploaded.uninstall` 的拍板）：
           某个空间正勾着它也照删 —— 那边会如实列出「勾了但平台没有这条」，用户能自己清掉。
           这句话必须写在这里，否则"删完那个空间悄悄少了一段指令"没有任何地方交代。 -->
      <div class="skv-help">
        卸载是<strong>直接删掉这个目录</strong>，且不检查谁在用：已经勾选了它的空间会变成
        「勾了但平台没有这条技能」，需要在那边自己取消勾选。
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'

const app = useAppStore()

const rows = ref([])
const problems = ref([])
const maxSkills = ref(0)
/* 🔴 两个上限**照服务端原样存放**（缺键就是 `undefined`，界面上画 `—`）：
   给个兜底数字会让"服务端没下发"与"服务端说 200"长得一样。 */
const limits = ref({ maxDescriptionChars: undefined, maxBodyChars: undefined })

/* `state` 只描述**清单**的三态；上传/卸载的提示走 `msg` + `msgOk` ——
   两者会同时出现在屏上（上传失败时清单可能是好的），⛔ 别合成一个。 */
const state = ref('loading')
const msg = ref('')
const msgOk = ref(false)

const uploading = ref(false)
const overwrite = ref(false)
const deletingId = ref(null)

/* 多选导出的选中集（存 **id**，⛔ 不存行对象：`load()` 之后行对象会整批换新的，
   存对象会让"选中态"在刷新后静默失效 —— 界面上看着还勾着、导出的却是空集）。 */
const picked = ref([])
const exporting = ref(false)
const allPicked = computed(() =>
  rows.value.length > 0 && picked.value.length === rows.value.length)

function toggleAll(e) {
  picked.value = e.target.checked ? rows.value.map(s => s.id) : []
}

/* 🔴 **逐条发请求**：后端 `GET .../skills/{id}/export` 一次只导**一条**
   （包根有且只有一个 `SKILL.md`，`zipguard.read_pack:220` 卡死了这个形状）
   ⇒ "选中 3 条"就是 3 次下载。⛔ 别"优化"成打一次拿回一个合并包：
   那个包 `read_pack` 根本读不回来，而现场是"导出成功、导入失败"。
   ⚠️ **串行**，⛔ 不 `Promise.all`：同源并发下载会互相打断（后一个把前一个顶掉），
   "选了 5 条只下来 1 个"不会有任何提示。 */
async function exportPicked() {
  for (const id of [...picked.value]) {
    const s = rows.value.find(x => x.id === id)
    if (s) await exportOne(s)
  }
}

function saveBlob(blob, filename) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = filename
  document.body.appendChild(a); a.click(); a.remove()
  /* ⚠️ `revokeObjectURL` **不能同步调**：那样 URL 在浏览器真正开始下载之前就
     失效了，部分浏览器会直接**取消**这次下载（而界面上什么都不会说）。 */
  setTimeout(() => URL.revokeObjectURL(url), 60000)
}

async function exportOne(s) {
  exporting.value = true
  try {
    const d = await app.exportSkillZip(s.id)
    saveBlob(d.blob, d.filename)
  } catch (e) {
    /* ⚠️ 提示归**调用点**（`api()` 自己一字不弹）—— 本文件既有纪律，⛔ 别搬进 store。
       失败走 `app.t`（顶栏），因为下载**没有自己的行内提示位**：不报的话
       用户看到的就是"点了没反应"。 */
    app.t(((e && e.message) || ('导出失败：' + s.id)), 'error')
  }
  exporting.value = false
}

async function load() {
  state.value = 'loading'
  msg.value = ''
  try {
    const d = await app.listUploadedSkills()
    // ⚠️ 两个数组都按 `Array.isArray` 收：形状坏掉时显示空表，也好过在渲染里炸掉整屏。
    rows.value = Array.isArray(d.skills) ? d.skills : []
    problems.value = Array.isArray(d.problems) ? d.problems : []
    maxSkills.value = typeof d.max_skills === 'number' ? d.max_skills : 0
    limits.value = {
      maxDescriptionChars: d.max_description_chars,
      maxBodyChars: d.max_body_chars,
    }
    /* 🔴 刷新后**把已经不存在的 id 从选中集里剪掉**：卸载过的 id 留在里面会让
       「导出选中（N）」那个 N 说谎 —— 点下去只会静默少导一个，而界面上数得对。 */
    const alive = new Set(rows.value.map(s => s.id))
    picked.value = picked.value.filter(id => alive.has(id))
    state.value = 'ok'
  } catch (e) {
    /* 🔴 失败时**必须把旧清单清掉**，⛔ 不能留着上一次的：403 之后留在屏幕上的那份
       看起来与成功一模一样（用户会以为平台真有这些技能）。这条是从门户那份
       `loadAgentSkills` 逐字继承的判据，⛔ 别因为"这次是 SPA"就省掉。 */
    rows.value = []; problems.value = []
    state.value = 'error'
    msg.value = (e && e.status === 403) ? '无权查看（本屏仅超级管理员）'
      : ((e && e.message) || '清单读取失败')
  }
}

function pickZip() {
  const input = document.createElement('input')
  input.type = 'file'; input.accept = '.zip'
  input.onchange = () => { const f = input.files[0]; if (f) upload(f) }
  input.click()
}

async function upload(file) {
  uploading.value = true; msg.value = ''
  try {
    const d = await app.uploadSkillZip(file, overwrite.value)
    /* 🔴 成功提示里带上**装成了哪一条**：重名覆盖时"已上传"与"新装了一条"看起来一样，
       而这两件事对管理员的意义完全不同（覆盖会换掉全平台那条的正文）。 */
    const nm = (d.skill && (d.skill.name || d.skill.id)) || file.name
    msgOk.value = true
    msg.value = '已装：' + nm + (overwrite.value ? '（覆盖）' : '')
    await load()
  } catch (e) {
    /* ⚠️ `detail` 是后端写的**人话**（"包过大：上限 20MB" / "SKILL.md 缺 id" 之类），
       `api()` 已经把它取出来放进 `message` —— 原样显示；⛔ 别在这里再包一层
       "上传失败：上传失败"。 */
    msgOk.value = false
    msg.value = (e && e.message) || '上传失败'
  }
  uploading.value = false
}

async function uninstall(id) {
  deletingId.value = null
  try {
    await app.uninstallSkill(id)
    app.t('已卸载：' + id)
    await load()
  } catch (e) {
    app.t(((e && e.message) || '卸载失败'), 'error')
  }
}

onMounted(load)
</script>
