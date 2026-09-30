<template>
  <!-- 本 SPA **零 modal 依赖**：`v-if` 挂载 + `position:fixed` 遮罩 + 既有 `.ext-*` 类。
       不引组件库、不新造设计语言（照 `ExtView.vue` 的既有形状）。 -->
  <div class="ext-sk-mask">
    <div class="ext-sk-modal">
      <div class="ext-sk-head">
        <span v-html="Icons.tool"></span>
        <span>{{ isNew ? '新建能力包' : '编辑能力包' }}</span>
        <code class="ext-sk-sid">{{ serverId }}<span v-if="form.id">/{{ form.id }}</span></code>
        <button class="ext-btn" style="margin-left:auto" @click="cancel" title="关闭（不保存）">
          <span v-html="Icons.close"></span>
        </button>
      </div>

      <div class="ext-sk-body">
        <!-- ① 基础 -->
        <div class="ext-sk-group">
          <div class="ext-sk-gtitle">基础</div>
          <div class="ext-grid">
            <div class="ext-field">
              <label>能力包 ID（字母/数字/下划线/点/连字符，1-64 位）</label>
              <!-- 🔴 **新建后不可改**：id 出现在工具名 `mcp__<服务id>__<能力包id>` 里，
                   而工具名是缓存键 / 审计文本 / 成本 label / 超时判据的共用键
                   ⇒ 改 id = 换了一个工具，不是"重命名"。 -->
              <input v-model="form.id" class="mono" :disabled="!isNew"
                     :placeholder="isNew ? '如 law_search' : ''">
            </div>
            <div class="ext-field">
              <label>封装的远端工具</label>
              <select v-model="form.tool">
                <option value="">（请选择）</option>
                <option v-for="n in toolOptions" :key="n" :value="n">{{ n }}</option>
                <!-- 🔴 必须有手填这条路：候选来自"检测过的工具清单"，
                     而一个**还没点过检测**的服务候选是空的 —— 没有这一条，
                     管理员在这个屏上对着空白下拉框**无法新建任何包**。 -->
                <option :value="FREE">（手填工具名…）</option>
              </select>
              <input v-if="form.tool === FREE" v-model="form.toolFree" class="mono"
                     placeholder="远端工具名（照检测结果里的名字填）" style="margin-top:4px">
            </div>
            <div class="ext-field">
              <label>界面上的名称（留空 = 用 ID 显示）</label>
              <input v-model="form.name" placeholder="如 法规检索">
            </div>
            <div class="ext-field">
              <!-- ⚠️ 本批**不做图标库/选择器**（§8 第二档）。留一个文本框只为**不丢数据**：
                   接口写进去的 `icon` 若在这里没有落点，保存一次就被清成空串（静默改动）。 -->
              <label>图标（可留空；本批只透传，不做选择器）</label>
              <input v-model="form.icon" placeholder="如 doc">
            </div>
          </div>
          <div v-if="isNew" class="ext-dim" style="margin-top:5px">
            新建的能力包默认是<strong>启用</strong>的 —— 保存后若不想让它被模型调用，
            到下面的清单里关掉它那一行的开关（停用的包<strong>不会</strong>被装配）。
          </div>
        </div>

        <!-- ② 说明（D3） -->
        <div class="ext-sk-group">
          <div class="ext-sk-gtitle">给模型的说明</div>
          <div class="ext-field">
            <label>
              🔴 <strong>模型会直接读到这段</strong>（它是这个工具唯一的发现面 —— 模型完全据此
              决定用不用、用哪个）。写「什么时候该用我」，别写实现细节。
              留空则回落到远端自己的描述。
            </label>
            <textarea v-model="form.description" rows="3"
                      placeholder="例：查法规原文（含地方性法规）。当用户问某条法规的具体条文时用这个，不要用 SQL 查业务库。"></textarea>
          </div>
        </div>

        <!-- ③ 入参规矩（§4.2）——分组，别平铺 -->
        <div class="ext-sk-group">
          <div class="ext-sk-gtitle">入参规矩（只能收紧，不能放宽）</div>

          <div class="ext-dim" style="margin-bottom:6px">
            每行一个参数。<strong>允许域名留空 = 不限制域名</strong>（不是"什么都不许"）；
            内网 / 环回地址由<strong>工具行的「URL 类入参」</strong>那道的白名单单独把守，
            与本表取并集（两边都只能收紧）。
          </div>

          <!-- 🔴 `:key="r._uid"`，**不是下标** —— 删掉中间一行时下标 key 会让 Vue 把
               下面那一行的 DOM（连同输入框的 caret/焦点）复用给它，用户看到"我删了这行，
               光标却跳到了下一行"。`_uid` 只在本组件内生成，`submit()` 不读它（逐字段重建
               spec）⇒ 绝不会进请求体。 -->
          <div v-for="(r, ri) in form.rules" :key="r._uid" class="ext-sk-rule">
            <input v-model="r.arg" class="mono" :list="knownParams ? DL_ID : null"
                   placeholder="参数名，如 url / channel_id" style="width:150px">
            <input v-model="r.hosts" placeholder="允许的域名（逗号分隔，留空=不限制）" style="flex:1;min-width:130px">
            <input v-model="r.max_len" placeholder="最长" style="width:62px" :title="'这个参数的最长字符数（留空 = 不限制）'">
            <input v-model="r.one_of" placeholder="只能取这些值（逗号分隔）" style="flex:1;min-width:130px">
            <button class="ext-btn" @click="form.rules.splice(ri, 1)" title="删掉这一行">
              <span v-html="Icons.trash"></span>
            </button>
            <div v-if="ruleHint(r)" class="ext-sk-rulehint">{{ ruleHint(r) }}</div>
          </div>
          <button class="ext-btn" @click="form.rules.push(_blankRule())">
            <span v-html="Icons.plus"></span> 加一个参数
          </button>
          <!-- 参数名候选来自**本次检测**的 schema。一行 datalist 供全表共用。 -->
          <datalist v-if="knownParams" :id="DL_ID">
            <option v-for="p in knownParams" :key="p.name" :value="p.name"
                    :label="p.required ? '必填' : ''"></option>
          </datalist>

          <div class="ext-grid" style="margin-top:8px">
            <div class="ext-field ext-span2">
              <label>只允许调用这些参数（逗号分隔，留空 = 不限制；写了的参数<strong>必须</strong>全部都在入参里）</label>
              <input v-model="form.allow_args" class="mono" placeholder="如 query, channel_id">
            </div>
            <div class="ext-field">
              <label>禁止出现的参数（逗号分隔，出现即拒绝）</label>
              <input v-model="form.deny_args" class="mono" placeholder="如 debug, raw">
            </div>
          </div>

          <!-- 有本次检测的清单 ⇒ 说清候选从哪来；没有 ⇒ 明说"不知道"，
               别让管理员以为"没提示 = 参数名都对"。 -->
          <div class="ext-sk-paramhint">
            <template v-if="knownParams">
              参数名候选来自<strong>本次检测</strong>拿到的入参清单（<code>{{ form.tool }}</code>
              共 {{ knownParams.length }} 个：{{ knownParams.map(p => p.name + (p.required ? '*' : '')).join(', ') }}，
              <code>*</code> = 必填）。
            </template>
            <template v-else>
              这个工具<strong>本次没有检测过</strong>（或它已经不在对方的清单里）⇒
              参数名只能手填，平台无法替你核对是否写对。
            </template>
          </div>
          <div v-if="unknownListArgs.length" class="ext-sk-rulehint" style="flex-basis:100%">
            本次检测的入参清单里没有
            <code v-for="a in unknownListArgs" :key="a">{{ a }}</code>
            —— 这两栏是<strong>整调用</strong>的谓词，名字对不上就永远不会命中。
          </div>
        </div>

        <!-- ④ 逐次点头与重放（阶段 2）——两个旗标，方向**相反**，别合并成一句 -->
        <div class="ext-sk-group">
          <div class="ext-sk-gtitle">人工确认与重放</div>

          <div class="ext-field">
            <label>
              <span class="ext-inline">
                <label class="ext-toggle">
                  <input type="checkbox" v-model="form.needs_approval"><span></span>
                </label>
                <strong>每次调用都要人先点头（人工确认）</strong>
              </span>
            </label>
            <div class="ext-dim">
              打开后，模型每一次调用这个工具都会<strong>先停下来问你</strong>（在对话里出待决卡片），
              你批准那次调用才真的发出去；拒绝只是跳过这一次，任务会换条路继续。<br>
              🔴 这是<strong>逐步闸门</strong>，与「这个工具装不装」是两件事 ——
              它拦的是<strong>每一次</strong>调用，而不是整个工具。只读、无副作用的工具打开它多半是自找麻烦。
            </div>
          </div>

          <div class="ext-field" style="margin-top:8px">
            <label>
              <span class="ext-inline">
                <label class="ext-toggle">
                  <input type="checkbox" v-model="form.replayable"><span></span>
                </label>
                <strong>被打断之后可以重放（可重放）</strong>
              </span>
            </label>
            <div class="ext-dim">
              只在「暂停/终止时这个工具正在调用中」时有意义：可重放 ⇒ 恢复时<strong>再调一次</strong>；
              关着（默认）⇒ 恢复时如实告诉模型「那次调用被中断了、结果未知，别当它没发生」，
              <strong>不会再发一次</strong>。<br>
              🔴 判断标准是<strong>重复执行一次会不会有额外后果</strong>：查询类可以打开，
              写、提交、发消息、扣配额的一律别打开 —— 重放一次就是<strong>真的又做了一次</strong>。
            </div>
          </div>
        </div>

        <!-- ⑤ 结果收尾（D7 / D8） -->
        <div class="ext-sk-group">
          <div class="ext-sk-gtitle">结果收尾</div>
          <div class="ext-dim" style="margin-bottom:6px">
            ⚠️ 这是<strong>尽力而为</strong>的过滤：降低敏感信息进入模型上下文的概率，<strong>不是脱敏保证</strong>
            （模式表是有限的，别的东西一概不管）。
          </div>
          <div class="ext-inline" style="margin-bottom:6px">
            <label v-for="m in MASK_MODES" :key="m" class="ext-sk-check">
              <input type="checkbox" v-model="form.post[m]"><span>{{ MASK_LABEL[m] }}</span>
            </label>
          </div>
          <div class="ext-grid">
            <div class="ext-field">
              <label>去掉 HTML 标签</label>
              <div class="ext-inline">
                <label class="ext-toggle"><input type="checkbox" v-model="form.post.strip_html"><span></span></label>
                <span class="ext-dim">先去标签、再脱敏（号码被标签切碎时先脱敏匹配不到）</span>
              </div>
            </div>
            <div class="ext-field">
              <label>结果最长字符数（留空 = 用平台上限；这个值只能<strong>收紧</strong>，填大了会被压回上限）</label>
              <input v-model="form.post.max_chars" placeholder="如 4000">
            </div>
          </div>
        </div>

        <!-- ⑥ 试跑（工作台步 5）—— "配置时先试再存"，与 `POST /crawl/preview` 同一个思路。
             🔴 它跑的是**表单里这份还没保存的草稿**（这正是它存在的理由：保存前就能验证），
             并复用生产路径的四段闸门（SSRF / 入参规矩 / 出口脱敏 / 并发名额），
             但**不碰**每日配额 / 熔断 / 指标（见后端 `loader.run_skill_once` 的 docstring 那张表）。 -->
        <div class="ext-sk-group">
          <div class="ext-sk-gtitle">试跑（真的调一次）</div>

          <div class="ext-dim" style="margin-bottom:6px">
            🔴 点下去会<strong>真的出网</strong>调一次对方服务，用的是<strong>上面这份还没保存</strong>的配置
            —— 所以它证明得了"生产能不能过"（走的是同一条 SSRF 闸门、同一套入参规矩、同一个出口脱敏）。<br>
            它<strong>不占</strong>每日额度、<strong>不动</strong>熔断状态、<strong>不记</strong>调用量 ——
            一次配置测试不该顺手改生产可用性。
          </div>

          <div class="ext-inline">
            <button type="button" class="ext-btn" @click="fetchHints" :disabled="running || !form.id.trim()">
              <span v-html="Icons.refresh"></span>
              {{ runHints === null ? '取入参清单' : '重新取' }}
            </button>
            <button type="button" class="ext-btn primary" @click="runOnce" :disabled="running || !canRun">
              <span v-html="Icons.tool"></span> {{ running ? '调用中…' : '试跑一次' }}
            </button>
            <span class="ext-dim">
              {{ runHints === null
                 ? '先取一次清单，就知道这个工具要哪些参数（不必先去「外部工具」屏点检测）。'
                 : '清单来自对方此刻的声明 —— 与下面「入参规矩」的候选用的是同一份。' }}
            </span>
          </div>

          <!-- 入参：按对方声明的清单逐项填。没有清单（对方没声明参数 / 名字不对）⇒ 手写 JSON，
               ⛔ 绝不显示成"这个工具没有参数"。 -->
          <div v-if="runHints && runHints.length" class="ext-grid" style="margin-top:8px">
            <div v-for="h in runHints" :key="h.name" class="ext-field">
              <label class="mono">{{ h.name }}<span v-if="h.required" style="color:var(--c-danger)"> *必填</span></label>
              <input v-model="runArgs[h.name]" :placeholder="h.required ? '（必填）' : '（可留空 = 不发这个参数）'">
            </div>
          </div>
          <div v-else-if="runHints" class="ext-field" style="margin-top:8px">
            <label>对方<strong>没有声明任何入参</strong>（或工具名对不上）⇒ 需要入参就手写一个 JSON 对象</label>
            <textarea v-model="runRaw" rows="2" placeholder='例：{"query": "试用期规定"}'></textarea>
          </div>

          <div v-if="runErr" class="ext-msg err">{{ runErr }}</div>

          <div v-if="runOut" class="cap-run-out">
            <div class="ext-msg" :class="runOut.ok === false ? 'err' : (runOut.ok ? 'ok' : '')">
              <template v-if="runOut.ok === null">
                ℹ️ 只取了入参清单，<strong>还没有真的调用</strong> —— 填好参数后点「试跑一次」。
              </template>
              <template v-else-if="runOut.ok">✅ 对方正常应答（{{ runOut.elapsed_ms }} ms）</template>
              <template v-else>❌ {{ runOut.error || '调用失败' }}</template>
            </div>
            <template v-if="runOut.result">
              <div class="ext-dim" style="margin-top:4px">
                远端返回（{{ runOut.post_applied ? '已按本包的「结果收尾」处理' : '本包没有配「结果收尾」' }}）：
              </div>
              <pre class="cap-run-body">{{ runOut.result }}</pre>
            </template>
            <div v-for="(n, i) in runOut.notes" :key="i" class="ext-dim" style="margin-top:3px">{{ n }}</div>
          </div>
        </div>

        <div v-if="err" class="ext-msg err">{{ err }}</div>
      </div>

      <div class="ext-sk-foot">
        <!-- 🔴 灰按钮**必须自己说差哪一格**（判据与 `canSubmit` 同源：`_missing`）——
             一个点不动的按钮 + 屏上不提任何要求 = 用户只能问"是什么没有填写"。 -->
        <div v-if="submitHint" class="ext-msg err" style="flex-basis:100%;margin:0 0 4px">{{ submitHint }}</div>
        <span class="ext-dim">🔴 数据出境口径（`data_egress`）在<strong>工具行</strong>上，不在这里 —— 它是准入条件，一个远端工具声明一次。</span>
        <button class="ext-btn" @click="cancel">取消</button>
        <button class="ext-btn primary" @click="submit" :disabled="canSubmit === false">
          <span v-html="Icons.check"></span> 确定
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { Icons } from '../components/icons.js'
import { useAppStore } from '../stores/app.js'

/* 试跑要发请求 ⇒ 走 store 的 `api()`（401 跳登录 + 把后端的 `detail` 提成 message）。
   ⛔ 不在这里直接 `fetch` —— 那等于把这两件事各抄一份（本仓最贵的一类重复）。 */
const app = useAppStore()

/* 🔴 只认这四个**模式名**（`postproc.MASK_MODES` 的镜像）—— 本层没有"写正则"
   这种能力，那是代码执行面（RCE），永不开放（D4）。 */
const MASK_MODES = ['id_card', 'phone', 'email', 'bank_card']
const MASK_LABEL = { id_card: '身份证', phone: '手机号', email: '邮箱', bank_card: '银行卡号' }

const props = defineProps({
  serverId: { type: String, default: '' },
  //: 编辑中的能力包（`null` = 新建）。**父组件传的是它自己的草稿对象**，
  //: 本组件只读它、把用户改的结果在 `submit` 里发回去。
  skill: { type: Object, default: null },
  //: 这个服务已发现的远端工具名（下拉候选；也允许填表里没有的名字 —— 那只会在
  //: 保存后变成**孤儿**，由列表上的 ⚠️ 标出来）。
  remoteTools: { type: Array, default: () => [] },
  //: `{工具名: [{name, required}]}` —— **本次检测**拿到的入参清单，只用来做候选与提醒。
  //: 空对象 = 这个会话没检测过 ⇒ 全部回落成自由填写（**不是**"这个工具没有参数"）。
  //: ⚠️ 搬进「可用能力」屏之后这里通常是空的（那屏没有探针结果）；入参候选改由下面的
  //: **试跑**取回（`/skills/test` 的 `args_hints`，与这里同源同形状）。两条都给 `knownParams`
  //: 供件，本条留着是为了"从外部工具屏带着探针结果进来"这条路仍然成立。
  paramHints: { type: Object, default: () => ({}) },
  //: 这个服务的地址。🔴 试跑的载荷要**与 `/probe` 完全同形**（服务草稿 + 包草稿），
  //: 而草稿里必须带 `url`（后端 400）；凭据那一半后端会回落库里解密后的那份。
  //: 空串 = 拿不到地址 ⇒ 试跑按钮整个禁用（⛔ 不静默用一个假地址去试）。
  serverUrl: { type: String, default: '' },
})
const emit = defineEmits(['save', 'cancel'])

/*: `<select>` 里"手填"那一项的值。用一个不可能撞上真实工具名的哨兵串。 */
const FREE = '\u0000free'
/* 🔴🔴 **"新建"的判据是"这个包还没有 id"，⛔ 不是"父组件传没传对象"**。
   `ExtView.newSkill()` 在**新建**时传进来的正是一份**空草稿**（`{id: '', tool, …}`，
   父组件靠它预填工具名与那个 id）—— 拿 `!props.skill` 当判据的话，**从工具行点
   「新建能力包」进来会被当成"编辑"**：标题写「编辑能力包」、ID 框 `:disabled="!isNew"`
   **被禁用且是空的** ⇒ ID 填不进去、「确定」永远点不动。2026-09-30 用户报障的原文
   就是这一条：「选择数据出境口径后，新建能力包时还是没有默认填充对应能力包 id……
   这样导致我完全用不了」。
   ⚠️ 反过来也成立且更安全：**已存在的包**一定带一个非空 id（`_SKILL_ID_RE` 是准入
   条件，`_norm_skill` 缺 id 直接丢包）⇒ `!id` 是"没建出来"的**充分判据**，
   ⛔ 别改成"看父组件有没有传"或"看是不是从某个按钮进来的"。 */
const isNew = computed(() => !props.skill || !props.skill.id)
const err = ref('')

function _csv(v) {
  return (v || '').split(',').map(x => x.trim()).filter(Boolean)
}

/* 规则行的稳定 key（见模板里那条注释）。**只在本组件内存在**，`submit()` 逐字段重建
   spec ⇒ 它不会被发到后端（后端对 `rules` 的未知键是 400，所以这一点必须是确定的）。 */
let _seq = 0
const _uid = () => 'r' + (++_seq)
const _blankRule = () => ({ _uid: _uid(), arg: '', hosts: '', max_len: '', one_of: '' })

function _init() {
  const s = props.skill || {}
  const rules = Object.entries(s.rules || {}).map(([arg, spec]) => ({
    _uid: _uid(),
    arg,
    hosts: (spec.hosts || []).join(', '),
    max_len: spec.max_len == null ? '' : String(spec.max_len),
    one_of: (spec.one_of || []).join(', '),
  }))
  const post = { id_card: false, phone: false, email: false, bank_card: false,
                 strip_html: false, max_chars: '' }
  const p = s.post || {}
  MASK_MODES.forEach(m => { post[m] = p[m] === true })
  post.strip_html = p.strip_html === true
  post.max_chars = p.max_chars == null ? '' : String(p.max_chars)
  return {
    /* 🔴 **新建档把 ID 默认填成远端工具名**（框里可以再改）= 用户要的"默认填充对应
       能力包 id"。命名与 `ExtView.draftPacks`（批量建包）+ 后端 `_skills_from_tools`
       （老配置合成包）**逐字一致** —— `_TOOL_NAME_RE` 与 `_SKILL_ID_RE` 是同一条正则
       ⇒ 工具名一定是个合法 id；这也让"手工建的包"与"自动合成的包"名字同一套。
       ⛔ 由**本组件**填、⛔ 不是让父组件把 `id` 放进草稿里：草稿的 `id` 是 `isNew`
       的判据（见上面那条注释），一预填就会被判成"编辑档"，ID 框当场被禁用。
       编辑档（`s.id` 非空）**一律原样** —— 那是已存在的包，⛔ 不许改写。
       ⚠️ 工具还没选（服务块抬头那颗进来时）就是空串，由下面那条 `watch` 在选中时补。 */
    id: s.id || (isNew.value ? (s.tool || '') : ''),
    tool: s.tool || '',
    toolFree: '',
    name: s.name || '',
    icon: s.icon || '',
    description: s.description || '',
    rules,
    allow_args: (s.allow_args || []).join(', '),
    deny_args: (s.deny_args || []).join(', '),
    // 🔴 这两个字段**一个都不能漏**（见 `ExtView.skillFromApi` 那条注释）：
    // 表单是「编辑 → 逐字段重建 → 保存」，漏掉的字段后端会按缺键归一成
    // `false`（严格的 `is True`）⇒ 管理员点一次保存就把刚配好的人工确认**静默关掉**，
    // 而界面会绿字提示"已保存"、探针照旧通过。
    needs_approval: s.needs_approval === true,
    replayable: s.replayable === true,
    post,
  }
}

const form = ref(_init())

/* 🔴 **新建档**：选中远端工具那一刻，把还是空的 ID 补成**那个工具名**（与 `_init()` 里
   那条同一条命名）。这是给**服务块抬头**那颗「新建能力包」补的 —— 它进来时还不知道
   要选哪个工具（工具行那颗进来就已带着工具名，`_init()` 直接填好，不经过这里）。
   ⛔ 只在**框还是空的**时候补：用户自己打进去的字一个字都不许动 ——
   ID 建完就改不了（它是装配名 `mcp__服务__包` 的一截），静默改写比留空坏得多。 */
watch(() => form.value.tool, (n) => {
  if (isNew.value && n && n !== FREE && !form.value.id.trim()) form.value.id = n
})

/* 下拉候选 = 服务已发现的工具 ∪ 当前值（编辑一个**孤儿**时它的 tool 不在候选里，
   不补进去的话下拉会显示成空白，一保存就把 `tool` 改没了 —— 那是静默的数据改动）。 */
/* 🔴 缺哪一格**只有一个判据**：`_missing` 同时决定"按钮灰不灰"与"灰着时那句话"。
   两处各写一份的形态是「界面说 A 没填、判据其实卡在 B」—— 用户点着灰按钮，
   屏上却没有任何一句话告诉他差什么（原话：「我试着点击新建能力包，都无法确认保存啊，
   是什么没有填写的缘故吗」）。⛔ 别把这三个 `if` 再抄到模板里。 */
const _missing = computed(() => {
  if (!form.value.id.trim()) return 'id'
  if (form.value.tool === FREE) return form.value.toolFree.trim() ? '' : 'toolFree'
  return form.value.tool ? '' : 'tool'
})
const canSubmit = computed(() => _missing.value === '')

/* 灰按钮旁边的"还差哪一格"。⚠️ 与 `submit()` 里那两句 err **不重复**：那两句在
   按钮点得动之后才可能触发（失败路径），这里说的是"按钮现在为什么点不动"。 */
const submitHint = computed(() => ({
  id: '还不能确定：能力包 ID 是空的（它会被拼进装配名 mcp__服务__包，新建后改不了）',
  tool: '还不能确定：还没选这个包封装的是哪个远端工具',
  toolFree: '还不能确定：选了「手填工具名」，但那一格还空着',
}[_missing.value] || ''))

const toolOptions = computed(() => {
  const out = [...(props.remoteTools || [])]
  if (form.value.tool && !out.includes(form.value.tool)) out.unshift(form.value.tool)
  return out
})

/* `input` 的 `list` 属性要一个 **文档内唯一** 的 id。本组件一屏只有一个实例，
   但把 id 做成常量仍然要靠 `v-if` 保证不并存 —— 用常量即可（`:id="DL_ID"`）。 */
const DL_ID = 'ext-sk-params-dl'

/* 当前选中的远端工具的入参清单。`undefined`/`[]` 一律当"不知道"：
   手填的工具名（还没检测过）与孤儿工具都会走到这里，此时**不提示任何东西**。 */
const knownParams = computed(() => {
  /* 🔴 优先用**试跑取回**的那份（`runHints`）：它是同一刻从对方 `input_schema` 现取的
     （后端 `/skills/test` 的 `args_hints`），比探针那份更新。搬进「可用能力」屏之后
     这里通常也只有它 —— 那屏没有探针结果。
     ⚠️ `runHints` 定义在本文件下方（`computed` 是惰性的，求值发生在 setup 跑完之后），
     ⛔ 别把它挪到这里来"按顺序读"时改成普通 `const` 求值。 */
  const live = runHints.value
  if (live && live.length) return live
  const list = (props.paramHints || {})[form.value.tool]
  return (list && list.length) ? list : null
})
const knownSet = computed(() => new Set((knownParams.value || []).map(p => p.name)))

/* 🔴 **只提醒、不拦**（见上）：
   ① 这份清单是**刚才那一刻**的快照，对方随时会改（也可能规则本来就是对老版本写的）；
   ② 包可能指向一个**没检测过**的工具（孤儿）—— 那时 `knownParams` 是 null，本表为空。
   据它拒绝保存 = 拿"对方的表达意愿"当准入门槛，正是 D24 明确否掉的那件事。
   （逐行的判断在 `ruleHint` 里做，这里只管 `allow_args` / `deny_args` 两串 ——
   否则同一个名字会在行内和行外各报一次。） */
const unknownListArgs = computed(() => {
  if (!knownParams.value) return []
  const bad = []
  for (const a of [..._csv(form.value.allow_args), ..._csv(form.value.deny_args)]) {
    if (!knownSet.value.has(a) && !bad.includes(a)) bad.push(a)
  }
  return bad
})

/* 只做**能当场看懂**的提示，不在这里做后端那套 400 校验（两套校验必然漂移）。
   留空 ⇒ 不发这个键（不是发 `[]` —— 后端对 `hosts: []` 直接 400，D6）。 */
function ruleHint(r) {
  if (!r.arg.trim()) return '参数名不能为空（这一行会被丢掉）'
  const ml = r.max_len.trim()
  if (ml && !/^[1-9]\d*$/.test(ml)) return '最长只能是正整数（留空 = 不限制）'
  /* 🔴 这一句是本表单**最值钱**的一句：参数名写错的症状是"这条规矩永远不生效"，
     既不报错也不记日志 —— 全屏都是绿的、规矩却是死的（见后端 `probe` 里
     `input_schema` 那段注释）。只在**本次检测过**这个工具时才说得出来。 */
  if (knownParams.value && !knownSet.value.has(r.arg.trim())) {
    return `本次检测的入参清单里没有「${r.arg.trim()}」—— 这一行不会生效（对方改过版本？）`
  }
  return ''
}

/* 🔴 「确定」与「试跑」必须发**同一份**包 —— 这就是它单独成一个函数的原因。
   各拼一份的失效形态是：试跑绿了、保存后却不生效（或反过来），而两边都"看着对"。
   返回 `null` = 校验没过（原因已写进 `err`）。 */
function buildSkill() {
  err.value = ''
  const id = form.value.id.trim()
  if (!id) { err.value = '能力包 ID 不能为空'; return null }
  const tool = form.value.tool === FREE ? form.value.toolFree.trim() : form.value.tool.trim()
  if (!tool) { err.value = '请选择或填写它封装的是哪个远端工具'; return null }
  const rules = {}
  for (const r of form.value.rules) {
    const arg = r.arg.trim()
    if (!arg) continue
    const spec = {}
    const hosts = _csv(r.hosts)
    if (hosts.length) spec.hosts = hosts          // 🔴 空 ⇒ **不发这个键**（= 不限制域名）
    const ml = r.max_len.trim()
    if (ml) spec.max_len = Number(ml)
    const oneOf = _csv(r.one_of)
    if (oneOf.length) spec.one_of = oneOf
    if (Object.keys(spec).length) rules[arg] = spec
  }
  const post = {}
  MASK_MODES.forEach(m => { if (form.value.post[m]) post[m] = true })
  if (form.value.post.strip_html) post.strip_html = true
  const mc = String(form.value.post.max_chars || '').trim()
  if (mc) post.max_chars = Number(mc)
  return {
    id,
    tool,
    /* 🔴 新建档一律 `true`（编辑档原样带回去）。原来的写法是
       `props.skill ? props.skill.enabled === true : false` —— 而新建时 `props.skill`
       是**非空**的草稿 ⇒ 走的是"原样带回"那一支、草稿里是 `false` ⇒
       **每一个新建的能力包都是停用的**，保存后模型那边照样什么都看不到
       （2026-09-30 用户"完全用不了"的后半截：前一半见上面 `isNew` 那条注释）。
       与 `ExtView.draftPacks` 已落地的结论同源：生成一个停用中的包 = 把第三道
       隐形闸门（`loader` 的 `skill_off`）原地装回来。 */
    enabled: isNew.value ? true : props.skill.enabled === true,
    name: form.value.name.trim(),
    icon: form.value.icon.trim(),
    description: form.value.description.trim(),
    allow_args: _csv(form.value.allow_args),
    deny_args: _csv(form.value.deny_args),
    // 🆕 阶段 2 的两个旗标：**必须原样带回去**（见 `_init()` 里那条注释）
    needs_approval: form.value.needs_approval === true,
    replayable: form.value.replayable === true,
    rules,
    post,
  }
}

function submit() {
  const sk = buildSkill()
  if (sk) emit('save', sk)
}

/* ── 试跑（工作台步 5）──────────────────────────────────────────────────── */

/*: 对方这一刻声明的入参清单。`null` = **还没取过**（⛔ 不等于"没有参数" ——
    那个要取过一次、拿到空数组才算，两者的界面文案完全不同）。 */
const runHints = ref(null)
const runArgs = ref({})
const runRaw = ref('')
const runOut = ref(null)
const runErr = ref('')
const running = ref(false)

const canRun = computed(() =>
  !!props.serverId && !!props.serverUrl && !!form.value.id.trim() &&
  (form.value.tool !== FREE ? !!form.value.tool.trim() : !!form.value.toolFree.trim()))

/* 🔴 换了远端工具 ⇒ 清单与上一次的结果**全部作废**：它们说的是**上一个**工具的入参与返回，
   留着会让人以为"改完名字试跑还是绿的"（实际是旧结果）。 */
watch(() => form.value.tool, () => {
  runHints.value = null; runArgs.value = {}; runRaw.value = ''; runOut.value = null; runErr.value = ''
})

async function _test(args) {
  const sk = buildSkill()
  if (!sk) return null
  const r = await app.api('/api/v1/admin/mcp-ext/skills/test', {
    // 载荷口径与 `/probe` **同源**（服务草稿 + 包草稿）：凭据不带 ⇒ 后端回落库里解密后的那份。
    body: { server: { id: props.serverId, url: props.serverUrl }, skill: sk, args },
  })
  return await r.json()
}

async function fetchHints() {
  running.value = true; runErr.value = ''; runOut.value = null
  try {
    const d = await _test(undefined)      // 🔴 `args` **这个键整个不发** ⇒ 后端只回清单、不拨号
    if (!d) return
    runHints.value = Array.isArray(d.args_hints) ? d.args_hints : []
    const a = {}
    runHints.value.forEach(h => { a[h.name] = '' })
    runArgs.value = a
    runOut.value = d                     // `ok === null` ⇒ 界面说"还没有真的调用"
  } catch (e) {
    runErr.value = '❌ ' + (e.message || '取入参清单失败')
  }
  running.value = false
}

async function runOnce() {
  running.value = true; runErr.value = ''; runOut.value = null
  try {
    let args = {}
    if (runHints.value && runHints.value.length) {
      // 留空的字段**不发**（"我没填"≠"我填了空串"）：发空串等于替管理员声明了一个值，
      // 而对方可能因此报参数错误 —— 那种红字会把人引向错误的排查方向。
      runHints.value.forEach(h => {
        const v = (runArgs.value[h.name] || '').trim()
        if (v) args[h.name] = v
      })
    } else {
      const raw = (runRaw.value || '').trim()
      if (raw) {
        let parsed
        try { parsed = JSON.parse(raw) } catch (e) {
          runErr.value = '❌ 入参不是一个合法的 JSON 对象'; running.value = false; return
        }
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          runErr.value = '❌ 入参必须是一个 JSON 对象（形如 {"关键字": "值"}）'; running.value = false; return
        }
        args = parsed
      }
    }
    const d = await _test(args)
    if (d) runOut.value = d
  } catch (e) {
    runErr.value = '❌ ' + (e.message || '试跑失败')
  }
  running.value = false
}

function cancel() { emit('cancel') }

function _esc(e) { if (e.key === 'Escape') cancel() }

onMounted(() => window.addEventListener('keydown', _esc))
onBeforeUnmount(() => window.removeEventListener('keydown', _esc))
</script>
