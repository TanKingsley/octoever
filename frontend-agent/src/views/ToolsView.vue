<template>
  <div class="tools-view">
    <h2>可用能力</h2>
    <p>
      模型在一次提问里<strong>能调用什么</strong>，由三样东西共同决定 ——
      这个空间已开通的模块（内置三件：查业务库 / 检索知识库）、
      平台管理员配置的<strong>外部服务</strong>（下面带 <code>mcp__</code> 前缀的那些），
      以及每个外部工具是否被逐条勾选启用、是否声明了数据出境口径。
    </p>

    <div v-if="!app.toolsLoaded" class="empty-fill" style="padding:40px 0;">正在读取…</div>

    <!-- 🔴 **没读到 ≠ 一个都没有**（三态见 `stores/app.js` 的 `toolsFailed` 那段）：
         合成一条的话，一次请求失败会被渲染成"该空间未开通模块"这个**假结论**，
         而它的处置方向与真因（重试）正好相反。 -->
    <div v-else-if="app.toolsFailed" class="chat-banner warn" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div>
        <b>工具清单没读到</b><br>
        这不代表本空间没有可用能力 —— 这一次请求没成功。刷新页面重试。
      </div>
    </div>

    <!-- 🔴 为空时**必须给出原因**（`note` 来自服务端），不能只显示「暂无数据」：
         「没开通模块」和「模型没选工具」是两回事，排障路径完全不同。 -->
    <div v-else-if="!app.tools.length" class="chat-banner warn" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div>
        <b>当前空间没有可作为工具的能力</b><br>
        {{ app.toolsNote || '服务端没有给出原因。' }}
      </div>
    </div>

    <div v-for="t in app.tools" :key="t.name" class="tool-card">
      <div class="tc-head">
        <span class="tc-name">{{ t.name }}</span>
        <span class="chip" :class="effect(t).cls">{{ effect(t).label }}</span>
      </div>
      <div class="tc-desc">{{ t.description }}</div>
      <!-- 🔴 只有 `write` 才有这一句：那是**对方逆着自己利益**说的唯一一句话
           （承认有副作用 = 降低被调用的概率）⇒ 值得单独提。`unknown` 零信息量，
           再刷一句只会把真提醒淹掉（与后端 `_side_effect_note` 同一口径）。 -->
      <div v-if="t.side_effect === 'write'" class="tc-warn">
        对方自己把这个工具标为非只读/破坏性 —— 调用它可能在对方系统里产生副作用。
      </div>
      <!-- 🆕 内置写工具：与上面那一句**不是同一件事**（那是第三方的自述，
           这是平台自己的准入结论）⇒ 另起一句，⛔ 别合并。它要说清的也**不是**
           "危险"，而是**接下来会发生什么**：模型不会直接调它，用户会在任务卡上
           看到一条「批准并执行」。不写这一句的话，用户第一次撞见确认框时
           会以为平台出错了。 -->
      <div v-else-if="!t.side_effect && !t.readonly" class="tc-warn">
        这是平台的<strong>写工具</strong>：调用会真的改动平台上的数据/状态。
        ⇒ 执行前会停下来等你确认（在对话或「任务」屏的卡片上点「批准并执行」），
        不会自动跑掉。
      </div>
    </div>

    <p v-if="app.tools.length" style="margin-top:16px;font-size:11.5px;color:var(--c-text-muted);line-height:1.9;">
      ⚠️ 这里列出的是<strong>能力</strong>，不是每次提问都会用到 —— 简单问题（「你好」）不会调用任何工具。
      一次提问用了哪些能力，看对话里那张过程卡。
    </p>

    <!-- 指路：外部工具是**平台级**的（不在本模块的模块开关里），所以它的配置屏
         在侧栏单独一项、带分隔线。这里只做一次切屏，不重复那套表单。
         超管才看得到（旗标由服务端下发 —— `GET /api/v1/auth/me`，**不是**本屏调的
         `/agent/tools`：那个端点挂着模块闸，模块一关就取不到旗标了）。 -->
    <div v-if="app.toolsLoaded && app.canConfigureExternal" class="tools-config-hint">
      外部服务（<code>mcp__</code> 开头的那些）由平台统一配置 ——
      每个工具都要在那里<strong>先勾选启用、再声明数据出境口径</strong>，缺一条这里就不会出现。<br>
      <a href="#" @click.prevent="app.activeTab = 'ext'">前往左侧「外部工具」</a>
      <span style="color:var(--c-text-muted)">（各空间还要在空间管理里单独开通）</span>
    </div>

    <!-- ── 能力包（A2 步 5：编辑面从「外部工具」搬到这里）───────────────────
         🔴 **门 = `canConfigureExternal`（超管专属）**，⛔ 不是这一屏本身。
         非超管看到的"可用能力"就是上面那张模型视角的清单 —— 那正是用户拍板的
         「只读清单、不渲染按钮」，**零额外工作**：能力包早就经 `loader._describe`
         拼进了每个工具的说明里（`GET /agent/tools`）。⛔ 别为它再开一条读路径
         （那等于给平台级配置开第二个读面）。
         ⚠️ 诚实记一笔：非超管因此**看不到**平台级 `enabled` 与空间级 `disabled_skills`
         造成的差异（停用的包直接从表里消失），本批如实如此。 -->
    <section v-if="app.canConfigureExternal" class="cap-sec">
      <h3 class="cap-h">能力包</h3>
      <p class="ext-dim">
        一个远端工具可以被封装成<strong>多个</strong>能力包 —— 各自写不同的「给模型的说明」、
        不同的入参规矩与结果收尾，在空间侧单独授权。工具名从
        <code>mcp__&lt;服务id&gt;__&lt;远端名&gt;</code> 变成 <code>mcp__&lt;服务id&gt;__&lt;能力包id&gt;</code>。<br>
        连接配置（地址 / 凭据 / 数据出境口径 / 裸工具的增删）在
        <a href="#" @click.prevent="app.activeTab = 'ext'">「外部工具」屏</a>，这里只管包本身。
      </p>

      <div v-if="capState === 'loading'" class="empty-fill" style="padding:20px 0;">
        <span class="ext-spin"></span> 正在读取…
      </div>
      <div v-else-if="capState === 'error'" class="chat-banner err" style="margin:0;">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div><b>读取失败</b><br>{{ capMsg }}</div>
      </div>

      <!-- 🔴 空态**必须说原因**：一个服务都没有（= 没接入任何外部服务）与
           "服务都在、只是还没给任何工具建包"是两件事，下一步动作完全不同。 -->
      <div v-else-if="!capServers.length" class="chat-banner warn" style="margin:0;">
        <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
        <div>
          <b>平台还没有接入任何外部服务</b><br>
          能力包要挂在某个外部服务的<strong>裸工具</strong>上 —— 先去
          <a href="#" @click.prevent="app.activeTab = 'ext'">「外部工具」屏</a>接入一个服务。
        </div>
      </div>

      <div v-else>
        <div v-for="s in capServers" :key="s.id" class="ext-card">
          <div class="ext-card-title">
            <span v-html="Icons.service"></span>
            <code class="mono">{{ s.id }}</code>
            <span class="ext-dim">{{ s.skills.length }} 个能力包<template v-if="s.enabledCount"> · {{ s.enabledCount }} 个启用</template></span>
            <span v-if="!s.enabled" class="ext-badge warn" title="这个服务被停用了 —— 它的能力包一个都不会装配">服务已停用</span>
            <span v-if="s.orphanCount" class="ext-badge warn">
              <span v-html="Icons.alert"></span> {{ s.orphanCount }} 个指向的远端工具已不存在
            </span>
            <span class="ext-title-actions">
              <button class="ext-btn" @click="newSkill(s.id, '')">
                <span v-html="Icons.plus"></span> 新建能力包
              </button>
            </span>
          </div>

          <div v-if="!s.skills.length" class="ext-dim">
            还没有能力包 —— <strong>没有包的工具不会被装配</strong>（这是有意的：远端新增工具
            不会再自动变成可调工具）。可用的裸工具：
            <code v-for="n in s.tools" :key="n" class="cap-toolname">{{ n }}</code>
            <template v-if="!s.tools.length">（这个服务还没检测过，去「外部工具」屏点一次「检测」）</template>
          </div>

          <!-- 🔴 `:key="sk.id"`，**不是下标** —— 后端保证服务内 `id` 唯一且非空，
               用下标的话删掉中间一个包会让 DOM 被复用给下面那一行（勾选框落到错误的包上）。 -->
          <div v-for="sk in s.skills" :key="sk.id" class="ext-sk-row">
            <input type="checkbox" :checked="capPicked.has(s.id + ':' + sk.id)"
                   @change="togglePick(s.id, sk.id)" title="选中它以便「导出选中」">
            <label class="ext-toggle" :title="sk.enabled ? '停用这个能力包' : '启用这个能力包'">
              <input type="checkbox" v-model="sk.enabled" @change="commit()"><span></span>
            </label>
            <code class="ext-sk-id">{{ sk.id }}</code>
            <span class="ext-dim">→ {{ sk.tool }}</span>
            <span v-if="sk.name" class="ext-sk-name">{{ sk.name }}</span>
            <span v-if="s.orphanIds.includes(sk.id)" class="ext-badge warn"
                  :title="'远端的发现结果里已经没有 ' + sk.tool + ' 了 —— 这个包不会被装配（远端恢复后会自动回来，别急着删）'">
              <span v-html="Icons.alert"></span> 远端已无此工具
            </span>
            <span class="ext-sk-flags">
              <span v-if="hasRules(sk)" class="ext-badge" title="配了入参规矩">规矩</span>
              <span v-if="hasPost(sk)" class="ext-badge" title="配了结果收尾">收尾</span>
              <!-- 🆕 阶段 2：这两个旗标必须在**列表上**看得见。藏在编辑弹窗里的话，
                   「这个工具的每次调用都会停下来问人」只对刚配过它的人可见。 -->
              <span v-if="sk.needs_approval" class="ext-badge warn" title="每次调用都会先停下来等人确认（在对话里出待决卡片）">需确认</span>
              <span v-if="sk.replayable" class="ext-badge" title="被暂停/终止打断后，恢复时会重新调用一次">可重放</span>
            </span>
            <span class="ext-title-actions">
              <button class="ext-btn" @click="editSkill(s.id, sk)"><span v-html="Icons.edit"></span> 编辑</button>
              <button class="ext-btn danger" :class="armed==='skill:'+s.id+':'+sk.id?'arm-on':''" @click="delSkill(s.id, sk)" :title="armed==='skill:'+s.id+':'+sk.id?'再点一次确认删除':'删掉这个能力包（保存后生效）'">
                <span v-if="armed==='skill:'+s.id+':'+sk.id" class="arm-txt">确认删除</span><span v-else v-html="Icons.trash"></span>
              </button>
            </span>
          </div>

          <div v-if="dupHint(s)" class="ext-sk-hint">
            ⚠️ {{ dupHint(s) }} —— 同一个远端工具挂多个启用中的能力包时，
            <strong>模型是照着各自的说明来选的</strong>，请确认这些说明彼此<strong>互斥且可判别</strong>，
            否则它会在两者间随机挑。
          </div>
        </div>

        <div class="ext-actions">
          <button class="ext-btn" @click="exportPicked" :disabled="capPicked.size === 0">
            <span v-html="Icons.doc"></span> 导出选中（{{ capPicked.size }}）
          </button>
          <button class="ext-btn" @click="exportPicked" :disabled="capPicked.size > 0"
                  title="不勾选任何包 = 导出全部">
            <span v-html="Icons.doc"></span> 导出全部
          </button>
          <button class="ext-btn" @click="pickFile"><span v-html="Icons.plus"></span> 导入 JSON</button>
          <input ref="fileEl" type="file" accept=".json,application/json" style="display:none" @change="onFile">
          <span v-if="capSaving" class="ext-dim">正在保存…</span>
        </div>

        <!-- 导入的两步：先**预演**（同一套判决、不落库），确认之后才真写。
             发错文件是不可逆的，这几行买的就是那一次后悔药。 -->
        <div v-if="impReport" class="ext-card cap-imp">
          <div class="ext-card-title">
            <span v-html="Icons.alert"></span>
            导入{{ impReport.dry_run ? '预演' : '' }}结果 ·
            新增 {{ impReport.added.length }} · 跳过 {{ impReport.skipped.length }}
          </div>
          <div v-if="impReport.note" class="ext-msg err" style="margin:0 0 6px">⚠️ {{ impReport.note }}</div>
          <div v-for="(a, i) in impReport.added" :key="'a' + i" class="cap-imp-row">
            <span class="ext-badge">新增</span>
            <code>{{ a.item }}</code>
            <span v-if="a.eligible === false" class="ext-msg err" style="margin:0">
              ⚠️ {{ a.eligible_reason }}
            </span>
            <span v-else-if="a.eligible === true" class="ext-msg ok" style="margin:0">✅ 导入后可被模型调用</span>
            <span v-if="a.note" class="ext-dim">{{ a.note }}</span>
          </div>
          <div v-for="(k, i) in impReport.skipped" :key="'s' + i" class="cap-imp-row">
            <span class="ext-badge warn">跳过</span>
            <code>{{ k.item }}</code>
            <span class="ext-dim">{{ k.reason }}</span>
          </div>
          <div v-if="impReport.dry_run && impReport.added.length" class="ext-actions">
            <button class="ext-btn primary" @click="doImport(false)" :disabled="capSaving">
              <span v-html="Icons.check"></span> 确认导入（写入 {{ impReport.added.length }} 个）
            </button>
            <span class="ext-dim">预演没有写任何东西 —— 上表是"如果导入会发生什么"。</span>
          </div>
        </div>

        <div v-if="capMsg" class="ext-msg" :class="capOk ? 'ok' : 'err'">{{ capMsg }}</div>
      </div>
    </section>

    <!-- 能力包编辑弹窗。`v-if` 挂载 —— 本仓零 modal 依赖。 -->
    <ExtSkillForm v-if="capEdit"
                  :server-id="capEdit.sid"
                  :server-url="capEdit.url"
                  :skill="capEdit.skill"
                  :remote-tools="capEdit.tools"
                  :param-hints="{}"
                  @save="onSkillSave" @cancel="capEdit = null" />
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { useArmConfirm } from '../lib/arm.js'
import ExtSkillForm from '../components/ExtSkillForm.vue'

const app = useAppStore()
const { armed, press } = useArmConfirm()

/* 标签（D24 + 写工具批）。**两条轴不要混**：
   ① `side_effect` = **外部工具**的自述三态；② `readonly` = **内置工具**的平台结论。

   🔴 外部那边 **`readonly=false` 不能一律叫「可写」** —— 它把两件事压成了一句话：
   「对方明确标了可写」（逆着对方利益说的，有信息量）与
   「对方什么都没说」（零信息量）。合并显示 = 把唯一值得看的那个信号抹掉。

   ✅ **写工具批（2026-09-25）改掉了一处会被这屏放大的错标**：`side_effect` 只有
   外部工具才有（内置工具恒空串），原来的回落是
   `readonly ? 只读 : 未声明只读性` ⇒ 平台新加的**内置写工具**（`schema_reindex`）
   会被标成「**未声明只读性**」。而事实**正相反**：平台声明了，还声明了两遍
   （`needs_approval` + `write_op ∈ WRITE_OPS`，见 `agent/tools.py::space_toggleable`）。
   把那句"不知道"摆在用户面前，比不标更坏 —— 它会让人以为平台自己心里没数。
   ⇒ 空串这一支再按 `readonly` 分成「只读 / 平台的写工具」两态。 */
const SE = {
  read: { label: '只读', cls: 'ro' },
  write: { label: '对方标为可写', cls: 'rw' },
  unknown: { label: '未声明只读性', cls: 'unk' },
  // 🆕 内置写工具：平台的准入结论，⛔ 与「对方标为可写」不是同一件事（别合并色块文字）
  builtin_write: { label: '写操作', cls: 'rw' },
}
function effect(t) {
  if (t.side_effect) return SE[t.side_effect] || SE.unknown
  return t.readonly ? SE.read : SE.builtin_write
}

/* ── 能力包（A2 步 5）──────────────────────────────────────────────────────
   数据源 = `GET /api/v1/admin/mcp-ext` —— **与「外部工具」屏是同一个端点**。
   本屏**挂载时现取**（不在 store 里缓存一份）：两屏都是 `v-if` 挂载、不会并存，
   缓存只会带来"我改完切回来看到的还是旧值"这一类漂移。切屏即重取 = 永远当前。 */

const capState = ref('loading')       // loading | ok | error
const capMsg = ref('')
const capOk = ref(false)
const capSaving = ref(false)
const capOrphans = ref({})            // `{服务id: [{skill_id, remote_tool}]}`，顶层 `orphans`
const capPicked = ref(new Set())      // `"服务id:能力包id"`
const capEdit = ref(null)             // `{sid, url, tools, skill}`（`skill === null` = 新建）
const impDoc = ref(null)              // 最近一次读进内存的导入文件
const impReport = ref(null)           // 后端回的 `added/skipped/note`
const fileEl = ref(null)

/*: 后端**归一后**的配置（`config_for_api` 的形状）。本屏只用它里面与能力包有关的那几样：
   服务 id / 地址 / 启用态 / 裸工具名 / 能力包列表 —— 其余（凭据、URL 类入参…）一个字都不碰，
   但写回时**整条服务都要原样带上**（见 `commit` 那句注释）。 */
const capRaw = ref([])

const capServers = computed(() => capRaw.value.map(s => ({
  id: s.id,
  url: s.url,
  enabled: s.enabled === true,
  tools: Object.keys(s.tools || {}),
  skills: s.skills || [],
  enabledCount: (s.skills || []).filter(x => x.enabled === true).length,
  orphanCount: (capOrphans.value[s.id] || []).length,
  orphanIds: (capOrphans.value[s.id] || []).map(o => o.skill_id),
})))

function hasRules(sk) { return Object.keys(sk.rules || {}).length > 0 }
function hasPost(sk) { return Object.keys(sk.post || {}).length > 0 }

/* D14：同一个远端工具下**有 ≥2 个启用中的**包 ⇒ 一句存在性提示。
   🔴 只做存在性，**不做描述相似度检测**（那会变成"平台猜你的意图"，而猜错的代价
   是管理员按它的建议改坏一个本来正确的说明）。 */
function dupHint(s) {
  const byTool = {}
  for (const sk of s.skills) {
    if (sk.enabled === true) byTool[sk.tool] = (byTool[sk.tool] || 0) + 1
  }
  const n = Object.values(byTool).filter(c => c >= 2).length
  return n ? `有 ${n} 个远端工具挂了多个启用中的能力包` : ''
}

async function loadCaps() {
  capState.value = 'loading'
  try {
    const r = await app.api('/api/v1/admin/mcp-ext', { _silent: true })
    const d = await r.json()
    capRaw.value = d.servers || []
    capOrphans.value = d.orphans || {}
    capEnabled.value = d.enabled === true
    capAllowlist.value = d.internal_host_allowlist || []
    capState.value = 'ok'
  } catch (e) {
    capMsg.value = e.message || '加载失败'
    capState.value = 'error'
  }
}

/* 🔴 写回是**整份 PUT**（`save_config` 要求每个服务都在，漏一个 = 删掉那个服务；
   每个服务的 `tools` / `headers` 也必须原样带上，否则工具勾选与凭据会被清掉）。
   ⇒ 载荷只由**刚刚读回来的那份** `capRaw` 拼，本地只改 `skills` 这一个键。
   🔴 `headers` **必须带**（哪怕是掩码）：`save_config` 里 `merge_headers(prev, None)`
   之后还有一句 `_encrypt_headers(merged or {})` ⇒ **整个键不发等于清空凭据**。 */
async function commit() {
  capSaving.value = true; capMsg.value = ''
  try {
    /* 🔴 **不做任何字段映射**：`capRaw` 里的包就是 `GET` 回来的 `_norm_skill` 形状，
       表单交回来的也是同一个形状（`ExtSkillForm.buildSkill()` 逐字段重建）。
       中间再"归一化"一遍的收益是零，代价是**多一处会漏字段的地方** ——
       而后端对包跑的是严格 `raw.get(k) is True`，漏一个键 = 静默关掉一个旗标。 */
    await app.api('/api/v1/admin/mcp-ext', {
      method: 'PUT',
      body: {
        enabled: capEnabled.value,
        internal_host_allowlist: capAllowlist.value,
        servers: capRaw.value.map(s => ({
          id: s.id, url: s.url, enabled: s.enabled === true,
          headers: s.headers || {},      // 🔴 见上：这个键不发出 = 清空凭据
          tools: s.tools || {},
          skills: s.skills,              // 🔴 带了它 ⇒ 后端整体替换；缺了 ⇒ 保留库里的
        })),
      },
    })
    capOk.value = true
    capMsg.value = '✅ 已保存，下一次问答即生效'
    await loadCaps()                     // 重读：拿回后端归一后的结果（含合成/孤儿）
  } catch (e) {
    capOk.value = false
    capMsg.value = '❌ ' + (e.message || '保存失败')
    await loadCaps()                     // 失败也要回到服务端口径，别让界面停在"改过的样子"
  }
  capSaving.value = false
}

/* 顶层开关与白名单本屏不编辑，但要**原样回传**（整份 PUT 的语义）。
   ⚠️ 它们在 `loadCaps` 里赋值 —— `ref` 是 `const` 声明、`loadCaps` 在挂载后才跑，
   所以"用在声明之前"没有 TDZ 问题。 */
const capEnabled = ref(false)
const capAllowlist = ref([])

/* ── 行上的动作 ─────────────────────────────────────────────────────────── */

function newSkill(sid, tool) {
  const sv = capServers.value.find(s => s.id === sid)
  if (!sv) return
  capEdit.value = {
    sid, url: sv.url, tools: sv.tools,
    skill: tool ? { id: '', tool, enabled: false, name: '', icon: '', description: '',
                    allow_args: [], deny_args: [], needs_approval: false, replayable: false,
                    rules: {}, post: {} } : null,
  }
}
function editSkill(sid, sk) {
  const sv = capServers.value.find(s => s.id === sid)
  if (!sv) return
  /* 🔴 深拷一份再进表单：表单是"编辑 → 逐字段重建 → 保存"，直接传引用的话
     取消（`@cancel`）时用户改的东西**已经写在列表对象上了**（`v-model` 是双向的）。 */
  capEdit.value = { sid, url: sv.url, tools: sv.tools, skill: JSON.parse(JSON.stringify(sk)) }
}

/* 🔴 增删改**一律落在 `capRaw` 上**，⛔ 不落在 `capServers` 上。
   `capServers` 是 `computed` —— 它每次重算都产出**一批新的包装对象**
   （`skills: s.skills || []` 也是新数组）。往包装对象上写（`sv.skills = filter(...)`）
   的形态是：这次看着生效了（缓存没失效），**下一次重算就整份回退**，
   而重算是自动的（`capOrphans` 一变就发生）⇒ 用户看到的是"我删的包自己回来了"。
   改 `sk.enabled` 之所以没这个问题，是因为它改的是**被共享的那个包对象**本身。 */
function _rawOf(sid) { return capRaw.value.find(s => s.id === sid) }

/* 两击武装（`src/lib/arm.js`）：首击只点亮（红实底 + 「确认删除」），二击才从草稿里摘掉；
   4s 无第二击自动撤防。原来是**原生 confirm** —— 在页面里比「保存后生效」的其它操作都突兀。
   键用 `'skill:'+服务id+':'+包id`：同屏可能有多个服务下的同名包，只按包 id 会串。 */
function delSkill(sid, sk) {
  if (!press('skill:' + sid + ':' + sk.id)) return
  const s = _rawOf(sid)
  if (!s) return
  s.skills = (s.skills || []).filter(x => x.id !== sk.id)
  capPicked.value.delete(sid + ':' + sk.id)
  capEdit.value = null
  commit()
}

function onSkillSave(sk) {
  const { sid } = capEdit.value || {}
  capEdit.value = null
  const s = _rawOf(sid)
  if (!s) return
  const list = s.skills || (s.skills = [])
  const i = list.findIndex(x => x.id === sk.id)
  if (i >= 0) list.splice(i, 1, sk)
  else list.push(sk)
  commit()
}

/* ── 导出 / 导入 ─────────────────────────────────────────────────────────── */

function togglePick(sid, skid) {
  const k = sid + ':' + skid
  const s = new Set(capPicked.value)
  if (s.has(k)) s.delete(k); else s.add(k)
  capPicked.value = s
}

/* 走 `api()` + Blob，**不是**一个 `<a href>` 直链：直链在 400 时会把浏览器导航到
   一页 JSON 错误上（用户看到的是"下载变成一个白屏"）；走 `api()` 则与全站同一条错误通道。 */
async function exportPicked() {
  capMsg.value = ''
  const items = [...capPicked.value].join(',')
  try {
    const r = await app.api('/api/v1/admin/mcp-ext/skills/export'
      + (items ? '?items=' + encodeURIComponent(items) : ''), { _silent: true })
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'skills_' + new Date().toISOString().slice(0, 10) + '.json'
    document.body.appendChild(a); a.click(); a.remove()
    URL.revokeObjectURL(url)
    capOk.value = true
    capMsg.value = items ? `✅ 已导出勾选的 ${capPicked.value.size} 个能力包` : '✅ 已导出全部能力包'
  } catch (e) {
    capOk.value = false
    capMsg.value = '❌ ' + (e.message || '导出失败')
  }
}

function pickFile() { impReport.value = null; if (fileEl.value) fileEl.value.click() }

async function onFile(ev) {
  const f = (ev.target.files || [])[0]
  ev.target.value = ''                       // 同一个文件连选两次也要触发 change
  if (!f) return
  capMsg.value = ''
  try {
    impDoc.value = JSON.parse(await f.text())
  } catch (e) {
    impDoc.value = null; impReport.value = null
    capOk.value = false; capMsg.value = '❌ 这个文件不是合法的 JSON'
    return
  }
  doImport(true)                             // 🔴 先预演：不写库、只给判决
}

async function doImport(dry) {
  if (!impDoc.value) return
  capSaving.value = true; capMsg.value = ''
  try {
    const r = await app.api('/api/v1/admin/mcp-ext/skills/import', {
      body: { payload: impDoc.value, dry_run: dry },
    })
    impReport.value = await r.json()
    if (!dry) {
      capOk.value = true
      capMsg.value = '✅ 已导入，下一次问答即生效'
      impDoc.value = null
      await loadCaps()
    }
  } catch (e) {
    capOk.value = false
    capMsg.value = '❌ ' + (e.message || '导入失败')
  }
  capSaving.value = false
}

/* 「外部工具」屏的裸工具行那句话把目的地放在这里（跨屏 ⇒ 借道 store）。
   🔴 读完**立刻清空**，否则以后每次进本屏都会再弹一次新建弹窗。 */
onMounted(async () => {
  await loadCaps()
  const pend = app.pendingNewSkill
  if (pend) {
    app.pendingNewSkill = null
    if (capServers.value.some(s => s.id === pend.server_id)) newSkill(pend.server_id, pend.tool || '')
  }
})
</script>
