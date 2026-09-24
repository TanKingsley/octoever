<template>
  <div class="ext-view">
    <h2>外部工具</h2>
    <p>
      让「智能调度」能调用<strong>本平台之外</strong>的服务（第三方 MCP 工具）。
      这里是<strong>平台级</strong>配置 —— 与「本空间有没有开通智能调度」无关，所以它不在上面那组业务屏里。
    </p>

    <div class="ext-notice">
      <span v-html="Icons.shield" class="ext-notice-ico"></span>
      <div>
        🔴 开通后模型可能把<strong>业务数据</strong>当入参发给对方 —— 所以每个工具都要在此
        <strong>先勾选启用、再声明数据出境口径</strong>，缺一条本平台就不装配它。
        只读性<strong>不是装配条件</strong>（远端怎么标只影响这里的提示）；
        内网 / 环回地址默认全部拒绝，只有写进白名单的主机才放行。<br>
        <span class="ext-dim">各空间还要在空间管理里单独开通，才可能用上。</span>
      </div>
    </div>

    <!-- 🔴 三态，别让「还没读到」渲染成「没有」（`extCfg` 的初值长得就像一个
         已停用、零服务的平台）。加载失败与加载中都不许落进表单。 -->
    <div v-if="state === 'loading'" class="empty-fill" style="padding:40px 0;">
      <span class="ext-spin"></span> 正在读取…
    </div>

    <div v-else-if="state === 'error'" class="chat-banner err" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div><b>读取失败</b><br>{{ msg }}</div>
    </div>

    <template v-else>
      <div class="ext-card">
        <div class="ext-card-title"><span v-html="Icons.nodes"></span> 平台开关与现状</div>
        <div class="ext-grid">
          <div class="ext-field">
            <label>外部工具总开关</label>
            <div class="ext-inline">
              <label class="ext-toggle">
                <input type="checkbox" v-model="cfg.enabled"><span></span>
              </label>
              <span class="ext-dim">{{ cfg.enabled ? '已启用（各空间仍需单独开通）' : '已停用（任何空间都不挂外部工具）' }}</span>
            </div>
          </div>
          <div class="ext-field ext-span2">
            <label>内网地址白名单（每行一个主机名或域后缀，如 corp.local / 127.0.0.1 —— 端口与路径不参与匹配，贴整条地址也可以）</label>
            <textarea v-model="cfg.allowText" rows="2" placeholder="corp.local&#10;mcp.internal"></textarea>
          </div>
        </div>
        <div class="ext-dim" style="margin-top:6px">
          已配置 {{ status.servers_configured || 0 }} 个服务 · 已连通 {{ status.servers_ready || 0 }} 个 ·
          已发现 {{ status.discovered || 0 }} 个工具<span v-if="status.last_error"> · 最近一次失败：{{ status.last_error }}</span>
        </div>

        <!-- 🔴 P1 运行态：跳闸 / 今日调用量。两者在**装配层**与「服务都不可用」完全同形
             （都是不挂工具、都是空列表），所以必须在这一屏分开说 —— 否则管理员唯一的
             动作方向是「重新检测」，而真相可能是「在冷却期」或「今天调太多了」。
             数据源 = `GET /api/v1/admin/mcp-ext` 的 `status`（后端 `loader.status()`，
             键契约有用例钉住：`tests/test_mcp_ext_status_keys.py`）。 -->
        <div v-if="breakerOpen.length || callsToday > 0" class="ext-health">
          <span v-if="breakerOpen.length" class="ext-badge warn">
            <span v-html="Icons.alert"></span>
            {{ breakerOpen.join('、') }} 连续多次连接失败，已<strong>暂时暂停</strong>（约 1 分钟后自动重试）
          </span>
          <span v-if="callsToday > 0" class="ext-badge">
            今日外部调用 {{ callsToday }} 次<template v-if="quotaLimit > 0"> · 每空间每日上限 {{ quotaLimit }} 次</template>
          </span>
          <span class="ext-dim">
            跳闸是<strong>本进程</strong>的内存态（多副本部署时各进程各说各话）；
            调用量是<strong>平台级合计</strong>，不是某个空间的用量 ——
            某个空间超额时，用户那边会看到「已达上限」的说明。
          </span>
        </div>
      </div>

      <div v-for="(s, si) in cfg.servers" :key="si" class="ext-card">
        <div class="ext-card-title">
          <span v-html="Icons.service"></span> 服务 {{ si + 1 }}
          <span class="ext-title-actions">
            <button class="ext-btn" @click="probe(s, si)" :disabled="probing[si]">
              <span v-html="Icons.refresh"></span> {{ probing[si] ? '检测中…' : '检测' }}
            </button>
            <button class="ext-btn danger" @click="delServer(si)" title="移除这个外部服务（保存后生效）">
              <span v-html="Icons.trash"></span> 移除
            </button>
          </span>
        </div>

        <div class="ext-grid">
          <div class="ext-field">
            <label>服务 ID（小写字母/数字/下划线，用作工具名前缀）</label>
            <input v-model="s.id" placeholder="如 legal">
          </div>
          <div class="ext-field ext-span2">
            <label>地址（MCP Streamable HTTP 端点）</label>
            <input v-model="s.url" placeholder="https://mcp.example.com/mcp">
          </div>
        </div>

        <div class="ext-inline" style="margin:6px 0">
          <label class="ext-toggle"><input type="checkbox" v-model="s.enabled"><span></span></label>
          <span class="ext-dim">{{ s.enabled ? '启用该服务' : '停用该服务' }}</span>
          <span v-if="s.credentials_set" class="ext-badge"><span v-html="Icons.shield"></span> 已存凭据</span>
        </div>

        <div class="ext-field">
          <label>请求头（凭据）：已保存的值回显为 ****，<strong>留空 = 保留原值</strong>；要<strong>删除</strong>请点行尾按钮（保存后生效）</label>
          <div v-for="(h, hi) in s.headers" :key="hi" class="ext-hrow" :class="{ del: h.del }">
            <input v-model="h.k" placeholder="Authorization" style="width:190px">
            <input v-model="h.v" placeholder="Bearer ...（留空保留原值）" style="flex:1;min-width:120px">
            <button class="ext-btn" @click="h.del = !h.del"
                    :title="h.del ? '撤销删除' : '删除这个请求头（保存后生效）'">
              <span v-html="h.del ? Icons.restore : Icons.trash"></span>
            </button>
          </div>
          <button class="ext-btn" @click="s.headers.push({ k: '', v: '', del: false })" style="margin-top:2px">
            + 请求头
          </button>
        </div>

        <div v-if="s.tools.length" style="margin-top:10px">
          <div class="ext-dim" style="margin-bottom:4px">
            🔴 每个工具都要<strong>先勾选启用、再声明数据出境口径</strong> —— 缺一条本平台就不装配它（不表态 = 不允许）。<br>
            只读性<strong>不是装配条件</strong>：远端怎么标只影响这里的提示（「对方标为可写」才是值得留意的
            —— 那是对方逆着自己利益说的唯一一句话），装不装只看上面那两个勾。
          </div>
          <div v-for="(t, ti) in s.tools" :key="ti" class="ext-tool">
            <label class="ext-toggle" :title="'启用工具 ' + t.name">
              <input type="checkbox" v-model="t.enabled"><span></span>
            </label>
            <input v-model="t.name" placeholder="工具名" class="mono" style="width:170px">
            <select v-model="t.data_egress" style="width:190px">
              <option value="">（未表态，不装配）</option>
              <option value="none">不含业务数据</option>
              <option value="business">含业务数据</option>
            </select>
            <input v-model="t.url_fields" placeholder="URL 类入参字段名（逗号分隔）" style="flex:1;min-width:150px">
            <span v-if="s.toolReasons[t.name]" class="ext-reason">{{ s.toolReasons[t.name] }}</span>
            <div v-if="s.toolNotes[t.name]" class="ext-note">{{ s.toolNotes[t.name] }}</div>
          </div>
          <button class="ext-btn" @click="s.tools.push({ name: '', enabled: false, data_egress: '', url_fields: '' })"
                  style="margin-top:6px">+ 手工添加工具</button>
        </div>
        <div v-else class="ext-dim" style="margin-top:10px">
          还没有工具清单 —— 填好地址后点「检测」，本平台会连一次并列出对方提供的工具。
        </div>

        <div v-if="s.probeMsg" class="ext-msg" :class="s.probeOk ? 'ok' : 'err'">{{ s.probeMsg }}</div>

        <!-- ── 能力包（⑥）──────────────────────────────────────────────
             一个远端工具可以被封装成 **N 个**能力包（不同的说明 / 入参规矩 / 结果收尾），
             每个包在空间侧单独授权。工具名从 `mcp__<服务id>__<远端名>` 变成
             `mcp__<服务id>__<能力包id>`。
             ⚠️ 本屏只列**已经配好的**包。一个远端工具**没有**任何包 ⇒ 它不会被装配
             （这是有意的：远端新增工具不再自动变成可调工具）。 -->
        <div class="ext-sk">
          <div class="ext-sk-bar" @click="toggleSk(s.id)">
            <span v-html="Icons.tool"></span>
            <strong>能力包</strong>
            <span class="ext-dim">{{ s.skills.length }} 个<template v-if="enabledCount(s)"> · {{ enabledCount(s) }} 个启用</template></span>
            <span v-if="orphanCount(s)" class="ext-badge warn">
              <span v-html="Icons.alert"></span> {{ orphanCount(s) }} 个指向的远端工具已不存在
            </span>
            <span class="ext-sk-chev" :class="{ open: skOpen[s.id] }" v-html="Icons.chevronRight"></span>
          </div>

          <div v-if="skOpen[s.id]" class="ext-sk-list">
            <div v-if="!s.skills.length" class="ext-dim" style="padding:4px 0 8px">
              还没有能力包 —— <strong>没有包的工具不会被装配</strong>。先点「检测」拿到工具清单，
              再给要用的那个建一个包（可以建多个，各自配不同的说明与规矩）。
            </div>

            <!-- 🔴 `:key="sk.id"`，**不是下标** —— 后端保证 server 内 `id` 唯一、且非空
                 （新建只能走弹窗，所以列表里永远是已定名的包）。用下标的话删掉中间一个包
                 会让 DOM 被复用给下面那一行，勾选框/焦点落在错误的包上。
                 ⚠️ id 编辑态是**禁用**的（见 `ExtSkillForm`），所以 key 不会中途改。 -->
            <div v-for="(sk, ki) in s.skills" :key="sk.id" class="ext-sk-row">
              <label class="ext-toggle" :title="sk.enabled ? '停用这个能力包' : '启用这个能力包'">
                <input type="checkbox" v-model="sk.enabled"><span></span>
              </label>
              <code class="ext-sk-id">{{ sk.id }}</code>
              <span class="ext-dim">→ {{ sk.tool }}</span>
              <span v-if="sk.name" class="ext-sk-name">{{ sk.name }}</span>
              <span v-if="isOrphan(s, sk)" class="ext-badge warn"
                    :title="'远端的发现结果里已经没有 ' + sk.tool + ' 了 —— 这个包不会被装配（远端恢复后会自动回来，别急着删）'">
                <span v-html="Icons.alert"></span> 远端已无此工具
              </span>
              <span class="ext-sk-flags">
                <span v-if="hasRules(sk)" class="ext-badge" title="配了入参规矩">规矩</span>
                <span v-if="hasPost(sk)" class="ext-badge" title="配了结果收尾">收尾</span>
                <!-- 🆕 阶段 2：这两个旗标必须在**列表上**看得见。藏在编辑弹窗里的话，
                     「这个工具的每次调用都会停下来问人」这件事只对刚配过它的人可见。 -->
                <span v-if="sk.needs_approval" class="ext-badge warn"
                      title="每次调用都会先停下来等人确认（在对话里出待决卡片）">需确认</span>
                <span v-if="sk.replayable" class="ext-badge"
                      title="被暂停/终止打断后，恢复时会重新调用一次">可重放</span>
              </span>
              <span class="ext-title-actions">
                <button class="ext-btn" @click="editSkill(si, ki)">
                  <span v-html="Icons.edit"></span> 编辑
                </button>
                <button class="ext-btn danger" @click="delSkill(si, ki)" title="删掉这个能力包（保存后生效）">
                  <span v-html="Icons.trash"></span>
                </button>
              </span>
            </div>

            <div v-if="dupHint(s)" class="ext-sk-hint">
              ⚠️ {{ dupHint(s) }} —— 同一个远端工具挂多个启用中的能力包时，<strong>模型是照着各自的说明来选的</strong>。
              请确认这些说明彼此<strong>互斥且可判别</strong>（哪句话该用哪个包），否则它会在两者间随机挑。
            </div>

            <button class="ext-btn" style="margin-top:7px" @click="addSkill(si)">
              <span v-html="Icons.plus"></span> 新建能力包
            </button>
          </div>
        </div>
      </div>

      <div class="ext-actions">
        <button class="ext-btn" @click="addServer"><span v-html="Icons.plus"></span> 添加外部服务</button>
        <button class="ext-btn primary" @click="save" :disabled="saving">
          <span v-html="Icons.save"></span> {{ saving ? '保存中…' : '保存外部工具配置' }}
        </button>
      </div>
      <div v-if="msg" class="ext-msg" :class="msgOk ? 'ok' : 'err'">{{ msg }}</div>
    </template>

    <!-- 能力包编辑弹窗（⑥）。`v-if` 挂载 —— 本仓零 modal 依赖。 -->
    <ExtSkillForm v-if="skEdit"
                  :server-id="cfg.servers[skEdit.si] ? cfg.servers[skEdit.si].id : ''"
                  :skill="skEdit.ki === null ? null : cfg.servers[skEdit.si].skills[skEdit.ki]"
                  :remote-tools="skillToolOptions(skEdit.si)"
                  :param-hints="cfg.servers[skEdit.si] ? (cfg.servers[skEdit.si].paramHints || {}) : {}"
                  @save="onSkillSave" @cancel="skEdit = null" />
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import ExtSkillForm from '../components/ExtSkillForm.vue'

const app = useAppStore()

const state = ref('loading')          // loading | ok | error
const msg = ref('')
const msgOk = ref(false)
const saving = ref(false)
const probing = ref({})
const status = ref({})
const cfg = ref({ enabled: false, allowText: '', servers: [] })
/* ⑥ 孤儿能力包：`{<服务id>: [{skill_id, remote_tool}, ...]}`，只有**有孤儿**的服务出现。
   来自 `GET` 的**顶层** `orphans`（不进 `status` —— 见后端 `loader.orphans_by_server` 的注释：
   要给全部服务逐个比对发现缓存，而 `status()` 在每次问答的装配热路径上）。 */
const orphans = ref({})
/* 能力包折叠区的展开态（`{<卡片下标>: bool}`）。本仓无 accordion 组件 ⇒ 一个 `ref` 记下来，
   不引组件库。 */
const skOpen = ref({})
/* 正在编辑的能力包：`{si, ki}`（`ki === null` = 新建）。 */
const skEdit = ref(null)

/* 🔴 走 `computed` 而不是在模板里写 `status.xxx || []`/`?.`：
   ① 键**可能整个不在**（后端回退到旧版本、或端点回了个更窄的形状）——
      在模板里做可选链要写两遍，算一次更稳；
   ② `calls_today` 直接 `> 0` 比数字型字符串也判得对（后端回的是 int，
      但这一屏的值经过一次 `JSON.parse`，别赌）。
   键的权威定义在 `loader.status()`，有 `tests/test_mcp_ext_status_keys.py` 钉住。 */
const breakerOpen = computed(() => status.value.breaker_open_servers || [])
const callsToday = computed(() => Number(status.value.calls_today || 0))
const quotaLimit = computed(() => Number(status.value.quota_limit || 0))

/* ── 与后端契约对齐的三条（改这里之前先看 `mcp_ext/config_store.py`）────────
   ① **`headers` 的三种意图**（`merge_headers`）：键不存在 = 整体不动；
      值为 `null` = **删掉**；值为 `""`/掩码 = **保留原值**。
      ⇒ 删除必须显式发 `null`。光把输入框清空是"保留"，把行删掉是"这次不动它"
      （保存后会回来）—— 这就是 `del` 标记存在的唯一理由。
   ② **`data_egress` 没有默认值**：未表态（空串）就**不发这个键**，后端据此判「不装配」。
      写成 `t.data_egress || 'none'` = 替管理员做了"不含业务数据"的声明。
   ③ 工具名 / 服务 id 的格式**由后端校验**（400），不在这里预判。 */

function newServer(over) {
  return Object.assign({
    id: '', url: '', enabled: true, credentials_set: false,
    headers: [], tools: [], toolReasons: {}, toolNotes: {}, probeMsg: '', probeOk: false,
    skills: [],
    /* 🔴 `paramHints` = **只活在这一个会话里的提示**，`{工具名: [{name, required}]}`。
       它**绝不进 `save()` 的载荷**（`save()` 是逐字段映射，这里不加映射就出不去），
       也**不落库** —— 它是对方**这一刻**的入参清单快照，存下来就是第二份事实源、
       必然与对方漂移。第 398 行那条注释说的就是这件事。
       用途只有一个：能力包的「入参规矩」写参数名时给个候选 + 一句"没有这个参数"的提醒。 */
    paramHints: {},
  }, over || {})
}

/* 能力包的读入。🔴 **一个字段都不能漏**：这里是"编辑→保存"的往返，
   漏掉的字段会在管理员点一次保存之后被后端归一成空值（静默丢掉一段配置）。
   ⚠️ `rules` / `post` 原样带过去（表单组件负责把它们编回同一形状）。 */
function skillFromApi(sk) {
  return {
    id: sk.id || '', tool: sk.tool || '', enabled: sk.enabled === true,
    name: sk.name || '', icon: sk.icon || '', description: sk.description || '',
    allow_args: [...(sk.allow_args || [])], deny_args: [...(sk.deny_args || [])],
    /* 🆕 阶段 2 的两个旗标。🔴 它们**必须**在这条往返里（这里 + `ExtSkillForm._init`
       + `ExtSkillForm.submit` + 下面的 `save()` 载荷，四处缺一不可）：
       保存是「整份 `skills` 全量发」，而后端对每个包跑 `_norm_skill` ——
       严格 `raw.get(k) is True` ⇒ **缺键就是 `false`**。少写一处的表现是
       「管理员点一次保存，刚配好的人工确认**静默消失**」，而保存成功、提示是绿的。 */
    needs_approval: sk.needs_approval === true,
    replayable: sk.replayable === true,
    rules: JSON.parse(JSON.stringify(sk.rules || {})),
    post: JSON.parse(JSON.stringify(sk.post || {})),
  }
}

function fromApi(d) {
  return {
    enabled: d.enabled === true,
    allowText: (d.internal_host_allowlist || []).join('\n'),
    servers: (d.servers || []).map(s => newServer({
      id: s.id || '', url: s.url || '', enabled: s.enabled === true,
      credentials_set: s.credentials_set === true,
      headers: Object.keys(s.headers || {}).map(k => ({ k, v: s.headers[k], del: false })),
      tools: Object.keys(s.tools || {}).map(n => {
        const t = s.tools[n] || {}
        return { name: n, enabled: t.enabled === true, data_egress: t.data_egress || '',
                 url_fields: (t.url_fields || []).join(', ') }
      }),
      skills: (s.skills || []).map(skillFromApi),
    })),
  }
}

/* `dropDeleted` = 探针用（把待删的行整个拿掉）；保存用 false（发 null 让后端删）。 */
function headersOf(s, dropDeleted) {
  const out = {}
  ;(s.headers || []).forEach(h => {
    const k = (h.k || '').trim()
    if (!k) return
    if (h.del) { if (!dropDeleted) out[k] = null; return }
    out[k] = (h.v === undefined || h.v === null) ? '' : h.v
  })
  return out
}

function toolsOf(s) {
  const out = {}
  ;(s.tools || []).forEach(t => {
    const n = (t.name || '').trim()
    if (!n) return
    const e = { enabled: t.enabled === true }
    if (t.data_egress) e.data_egress = t.data_egress      // 见头注释 ②
    e.url_fields = (t.url_fields || '').split(',').map(x => x.trim()).filter(Boolean)
    out[n] = e
  })
  return out
}

/* `refresh` = 保存之后的重读（`PUT` 只回 `status_detail`，不回整份配置，
   所以要把掩码后的凭据、`credentials_set` 拿回来）。
   🔴 它**绝不许**把 `state` 打回 `loading` —— 那会把整个表单卸载重建，
   管理员刚填的东西连同探针结果一起消失（门户那份用 `extLoading` 与 `loading` 两个
   变量把它分开了，就是为这个）。刷新失败同理：保存本身是成功的，只补一句提示。 */
async function load(refresh = false) {
  if (!refresh) { state.value = 'loading'; msg.value = '' }
  try {
    const r = await app.api('/api/v1/admin/mcp-ext', { _silent: true })
    const d = await r.json()
    cfg.value = fromApi(d)
    status.value = d.status || {}
    orphans.value = d.orphans || {}
    state.value = 'ok'
  } catch (e) {
    if (refresh) {
      msg.value = '⚠️ 已保存，但重新读取失败：' + (e.message || '')
      msgOk.value = false
      return
    }
    msg.value = e.message || '加载失败'
    state.value = 'error'
  }
}

/* ── 能力包（⑥）──────────────────────────────────────────────────────
   列表上的这些计算都不落库：`skills` 原样进 `save()` 的载荷，后端归一后回读。 */

/* 🔴 用**服务 id**当键，不用数组下标：`load()` 会整份换掉 `cfg.servers`，
   下标含义随时会变 ⇒ 展开状态会挂到另一个服务上（用户看到的是"我展开的这屏自己合上了"）。
   同一个坑本仓踩过：站点下拉的「首次选站丢选」就是下标/身份混淆。 */
function toggleSk(sid) { skOpen.value = { ...skOpen.value, [sid]: !skOpen.value[sid] } }

function enabledCount(s) { return (s.skills || []).filter(x => x.enabled === true).length }

/* 孤儿：包指向的远端工具**这一轮发现结果里没有**。信号来自服务端
   （`orphans`），前端**不自己推断** —— 它必须区分"远端没这个工具了"与
   "我们还没连上过"，后者不该被标成孤儿（管理员会照着一个假信号删掉正确的配置）。 */
function isOrphan(s, sk) {
  return (orphans.value[s.id] || []).some(o => o.skill_id === sk.id)
}
function orphanCount(s) { return (orphans.value[s.id] || []).length }

function hasRules(sk) { return Object.keys(sk.rules || {}).length > 0 }
function hasPost(sk) { return Object.keys(sk.post || {}).length > 0 }

/* D14：同一个远端工具下**有 ≥2 个启用中的**包 ⇒ 一句存在性提示。
   🔴 只做存在性，**不做描述相似度检测**（那会变成"平台猜你的意图"，
   而猜错的代价是管理员按它的建议改坏一个本来正确的说明）。 */
function dupHint(s) {
  const byTool = {}
  for (const sk of (s.skills || [])) {
    if (sk.enabled === true) byTool[sk.tool] = (byTool[sk.tool] || 0) + 1
  }
  const n = Object.values(byTool).filter(c => c >= 2).length
  return n ? `有 ${n} 个远端工具挂了多个启用中的能力包` : ''
}

/* 表单里"远端工具"下拉的候选 = 这个服务**已发现**的工具名（探针把结果写进 `s.tools`）。
   ⚠️ 只有这一份事实源：另存一份发现结果必然与工具行漂移。没检测过的服务候选为空，
   表单那边有"手填"这一条兜底（否则在空白下拉框前连一个包都建不出来）。 */
/* JSON Schema（MCP 的 `input_schema`）→ `[{name, required}]`。
   ⚠️ 判据宽松：对方给的 schema 未必规范（`properties` 可能没有、`required` 可能是 null），
   任何取不到的情况一律**返回空数组**——调用方把空数组当"不知道"，回落成自由填写，
   绝不当"这个工具没有参数"（那会让管理员看到一屏假警告）。 */
function paramsOf(schema) {
  const props = (schema && schema.properties) || {}
  const req = new Set(Array.isArray(schema && schema.required) ? schema.required : [])
  return Object.keys(props).map(n => ({ name: n, required: req.has(n) }))
}

function skillToolOptions(si) {
  const s = cfg.value.servers[si]
  return s ? (s.tools || []).map(t => (t.name || '').trim()).filter(Boolean) : []
}

function addSkill(si) { skEdit.value = { si, ki: null } }
function editSkill(si, ki) { skEdit.value = { si, ki } }

function delSkill(si, ki) {
  const sk = cfg.value.servers[si].skills[ki]
  if (!confirm(`删掉能力包「${sk.name || sk.id}」？（保存后生效）`)) return
  cfg.value.servers[si].skills.splice(ki, 1)
  // 折叠区与"正在编辑"的下标都会因为这一行消失而错位 ⇒ 直接收起编辑态。
  if (skEdit.value && skEdit.value.si === si) skEdit.value = null
}

function onSkillSave(sk) {
  const { si, ki } = skEdit.value || {}
  const list = cfg.value.servers[si].skills
  if (ki === null) list.push(sk)
  else list.splice(ki, 1, sk)
  skEdit.value = null
}

function addServer() { cfg.value.servers.push(newServer()) }

function delServer(i) {
  if (!confirm('移除这个外部服务？（保存后生效）')) return
  cfg.value.servers.splice(i, 1)
  if (skEdit.value && skEdit.value.si === i) skEdit.value = null
}

async function probe(s, si) {
  if (!(s.id || '').trim() || !(s.url || '').trim()) {
    s.probeMsg = '❌ 请先填写服务 ID 与地址'; s.probeOk = false; return
  }
  probing.value = { ...probing.value, [si]: true }
  s.probeMsg = ''; s.probeOk = false
  try {
    const r = await app.api('/api/v1/admin/mcp-ext/probe', {
      method: 'POST',
      body: { id: s.id.trim(), url: s.url.trim(), headers: headersOf(s, true), tools: toolsOf(s) },
    })
    const d = await r.json()
    if (!d.ok) {
      s.probeMsg = '❌ ' + (d.error || '检测失败')
    } else {
      /* 🔴 只读性 / 副作用**不是装配条件**（D24）：`eligible` 只看"勾了启用 + 表态了口径"。
         `side_effect` 是**对方自己说的**，所以这里如实回显三态，不当闸门用。
         只有 `write`（逆着对方利益说的话，唯一值得信的那半边）才给一句提醒。 */
      const SE = { read: '只读', write: '对方标为可写', unknown: '未声明只读性' }
      const reasons = {}, notes = {}, hints = {}
      ;(d.tools || []).forEach(t => {
        reasons[t.name] = (t.eligible ? '✅ 可装配' : ('⚠ ' + (t.reason || '不可用')))
          + ' · ' + (SE[t.side_effect] || SE.unknown)
        if (t.note) notes[t.name] = t.note
        hints[t.name] = paramsOf(t.input_schema)
        if (!s.tools.some(x => x.name === t.name)) {
          s.tools.push({ name: t.name, enabled: false, data_egress: '', url_fields: '' })
        }
      })
      s.toolReasons = reasons; s.toolNotes = notes; s.paramHints = hints; s.probeOk = true
      s.probeMsg = '✅ 连通，对方提供 ' + (d.tools || []).length + ' 个工具'
    }
  } catch (e) {
    s.probeMsg = '❌ ' + (e.message || '检测失败')
  }
  probing.value = { ...probing.value, [si]: false }
}

async function save() {
  saving.value = true; msg.value = ''
  try {
    const r = await app.api('/api/v1/admin/mcp-ext', {
      method: 'PUT',
      body: {
        enabled: cfg.value.enabled === true,
        internal_host_allowlist: (cfg.value.allowText || '').split('\n').map(x => x.trim()).filter(Boolean),
        servers: cfg.value.servers.map(s => ({
          id: (s.id || '').trim(), url: (s.url || '').trim(), enabled: s.enabled === true,
          headers: headersOf(s, false), tools: toolsOf(s),
          // 🔴 ⑥：**整份 `skills` 都要发**。漏了它 = 后端按"载荷没带 skills"处理，
          // 于是带过库里已有的（老形状则**合成**）—— 界面上的新建/删除/改名全部白做，
          // 而保存是成功的、提示是绿的。
          skills: (s.skills || []).map(sk => ({
            id: (sk.id || '').trim(), tool: (sk.tool || '').trim(),
            enabled: sk.enabled === true,
            name: sk.name || '', icon: sk.icon || '', description: sk.description || '',
            allow_args: sk.allow_args || [], deny_args: sk.deny_args || [],
            // 🆕 阶段 2（见 `skillFromApi` 里那段：这四处少一处就是静默清掉旗标）
            needs_approval: sk.needs_approval === true,
            replayable: sk.replayable === true,
            rules: sk.rules || {}, post: sk.post || {},
          })),
        })),
      },
    })
    const d = await r.json()
    msg.value = '✅ 已保存，下一次问答即生效'; msgOk.value = true
    if (d.status_detail) status.value = d.status_detail
    await load(true)                   // 静默重读：凭据回显、探针状态都回到服务端口径
  } catch (e) {
    msg.value = '❌ ' + (e.message || '保存失败'); msgOk.value = false
  }
  saving.value = false
}

onMounted(() => load())
</script>
