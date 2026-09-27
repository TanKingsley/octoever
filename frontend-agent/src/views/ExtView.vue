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
            <button class="ext-btn danger" :class="armed==='srv:'+si?'arm-on':''" @click="delServer(si)" :title="armed==='srv:'+si?'再点一次确认删除':'移除这个外部服务（保存后生效）'">
              <span v-if="armed==='srv:'+si" class="arm-txt">确认删除</span><span v-else><span v-html="Icons.trash"></span> 移除</span>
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
            <!-- 🔴 A2 搬家：能力包的定义面在「可用能力」屏（本屏只留**连接配置**）。
                 这里是**跨屏**跳转，所以走 `app.pendingNewSkill` 而不是本屏的 ref ——
                 目标屏挂载时读一次就清空（见 `ToolsView.onMounted`）。
                 ⚠️ `v-if="app.moduleOn"`：模块关掉时**根本没有「可用能力」这一屏**，
                 留着这个按钮就是指向空气（点了什么都不发生，用户以为坏了）。
                 ⚠️ 还要 `t.name` 非空：空名的行是"刚点开还没填"，跳过去只会预填一个空工具名。 -->
            <button v-if="app.moduleOn && t.name" class="ext-btn" style="margin-left:auto"
                    title="去「可用能力」屏给这个远端工具建能力包"
                    @click="newSkillFor(s.id, t.name)">
              <span v-html="Icons.plus"></span> 新建能力包
            </button>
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

        <!-- ── 能力包：**编辑面已搬到「可用能力」屏**（A2 步 5）──────────────
             🔴 本屏**只剩连接配置**（地址 / 凭据 / 环境变量 / 工具勾选与数据出境口径）。
             搬家理由见 `docs/agent-workbench-design.md` §11；一句话：本屏回答的是
             "连不连得上"，而能力包回答的是"模型看得见什么、怎么用"，
             两件事的**读者与出错时的排查路径都不一样**。
             ⛔ 别再在这里加任何能力包的读/写面：一份配置两个编辑入口，
             谁最后保存谁赢，而输的那边**不报错**。 -->
        <div class="ext-dim" style="margin-top:10px">
          能力包（把某个远端工具封装成模型可见的工具 —— 说明 / 入参规矩 / 结果收尾 / 需确认 / 可重放）
          已移到<strong>「可用能力」</strong>屏。上面每行的「新建能力包」按钮会带你过去并预填这个工具。<br>
          ⚠️ 一个远端工具<strong>没有</strong>任何能力包 ⇒ 它不会被装配（有意的：远端新增工具不会自动变成可调工具）。
          各行的启用/停用与孤儿状态也都在那一屏看。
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

    <!-- 能力包编辑弹窗已随编辑面搬到「可用能力」屏（A2 步 5）。 -->
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { useArmConfirm } from '../lib/arm.js'

const app = useAppStore()
const { armed, press } = useArmConfirm()

const state = ref('loading')          // loading | ok | error
const msg = ref('')
const msgOk = ref(false)
const saving = ref(false)
const probing = ref({})
const status = ref({})
const cfg = ref({ enabled: false, allowText: '', servers: [] })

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
    /* 🔴 `paramHints` = **只活在这一个会话里的提示**，`{工具名: [{name, required}]}`。
       它**绝不进 `save()` 的载荷**（`save()` 是逐字段映射，这里不加映射就出不去），
       也**不落库** —— 它是对方**这一刻**的入参清单快照，存下来就是第二份事实源、
       必然与对方漂移。
       ⚠️ 步 5 搬家后它在本屏**已经没有消费者**了：能力包表单搬到了「可用能力」屏，
       而那边的入参提示是**试跑端点现取**的（`run_skill_once` 回的 `args_hints`，
       比这里"上次探针那一刻"的快照更新）。留着这份计算是**有意**的：探针结果里的
       工具清单本身就是本屏要展示的东西，而 `paramsOf` 只是顺手把同一份 schema 解一遍；
       真正该删的是"拿它当语义输入"这件事 —— 已经没有了。 */
    paramHints: {},
  }, over || {})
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
      /* ⚠️ **不再读 `s.skills`**（步 5 搬家）：能力包的编辑面在「可用能力」屏，
         而 `save()` 也不再发 `skills` 键 ⇒ 这里读了也没人用。
         🔴 但**别顺手把 `skills` 键从 `save()` 的载荷里"补"回来** —— 见 `save()` 那段。 */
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

/* ── 能力包：**全部搬去「可用能力」屏**（步 5 / A2）────────────────────
   这里留的是**出站口**：每行裸工具一个「新建能力包」，跳过去并预填工具名。 */

/* 🔴 跨屏传参走 store，⛔ 不走 `activeTab` 之外的深链 —— 本模块的 tab 早已
   收成纯内存状态（D25 修订把 hash/query 路由删干净了），再造一条深链
   等于把"能从地址栏进到某一条能力包"重新发明一遍。
   目标屏挂载时读一次就清空（见 `ToolsView.onMounted`）。 */
function newSkillFor(sid, tool) {
  app.pendingNewSkill = { server_id: sid, tool }
  app.activeTab = 'tools'
}

/* JSON Schema（MCP 的 `input_schema`）→ `[{name, required}]`。
   ⚠️ 判据宽松：对方给的 schema 未必规范（`properties` 可能没有、`required` 可能是 null），
   任何取不到的情况一律**返回空数组**——调用方把空数组当"不知道"，回落成自由填写，
   绝不当"这个工具没有参数"（那会让管理员看到一屏假警告）。 */
function paramsOf(schema) {
  const props = (schema && schema.properties) || {}
  const req = new Set(Array.isArray(schema && schema.required) ? schema.required : [])
  return Object.keys(props).map(n => ({ name: n, required: req.has(n) }))
}

function addServer() { cfg.value.servers.push(newServer()) }

/* 两击武装（`src/lib/arm.js`）：首击只点亮（红实底 + 「确认删除」），二击才从草稿里移除；
   4s 无第二击自动撤防。原来是**原生 confirm**；键用行下标 —— 本列表按 `si` 增删。 */
function delServer(i) {
  if (!press('srv:' + i)) return
  cfg.value.servers.splice(i, 1)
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
        /* ⛔ **绝对不要在这里补一个 `skills` 键**（步 5 / A2 搬家后）。
           `config_store.save_config` 的语义是**按键在不在**分岔：
           载荷**带** `skills` ⇒ 整体替换这个服务的能力包；**缺键** ⇒ 原样保留库里的。
           ⇒ 本屏搬走编辑面之后**必须缺键**，这正是"我不编辑它，也不动它"的唯一正确表达。
           🔴 反面：写 `skills: []`（或 `(s.skills || []).map(...)`，而 `s.skills` 已经没人填）
           = 把平台**全部能力包删掉**，而保存返回 200、提示是**绿的**。
           历史提醒：搬家前这里写的是「整份 `skills` 都要发」—— 那条现在是**反向指示**，
           照着做就是删库。
           ⚠️ 对称的坑在 `tools` 上更狠：那个键**没有**"缺键=保留"的保护 ⇒ 它必须继续整份发。 */
        servers: cfg.value.servers.map(s => ({
          id: (s.id || '').trim(), url: (s.url || '').trim(), enabled: s.enabled === true,
          headers: headersOf(s, false), tools: toolsOf(s),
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
