<template>
  <!-- 🔴 抽屉挂在 `body` 上：`.rpt-view` 自己就是滚动容器（`overflow:auto`），
       任何 `position:absolute` 的浮层都会被它裁掉一截 —— 这一点这一屏已经吃过两次亏。 -->
  <Teleport to="body">
    <div v-if="open" class="rpt-fg-mask" @click.self="onClose">
      <aside class="rpt-fg" role="dialog" aria-modal="true" aria-label="自由生成报告">
        <div class="rpt-fg-head">
          <span class="rpt-fg-ico" aria-hidden="true" v-html="Icons.sparkle"></span>
          <div class="rpt-fg-ht">
            <h3 class="rpt-fg-title">自由生成</h3>
            <p class="rpt-fg-sub">不选模板，由模型按目标自己规划章节与取数；出件前仍会做数字核对。</p>
          </div>
          <button type="button" class="rpt-fg-x" aria-label="关闭" @click="onClose"
                  v-html="Icons.close"></button>
        </div>

        <div class="rpt-fg-body">
          <div class="rpt-fg-hint">
            <span class="rpt-fg-hintico" aria-hidden="true" v-html="Icons.crosshair"></span>
            <span>只填<b>最小目标卡</b>就够了：给谁看、为什么看、看哪段时间。剩下的章节与指标交给模型。</span>
          </div>

          <!-- ① 给谁看 + ③ 时间范围：宽屏**并排**（两项都是短选择，各占一行只会白白拉长抽屉）。
               🔴 收件对象走**两级下拉**（行业 → 角色）：出厂角色不可能覆盖所有部门，
                   所以末项是「自定义…」，选中后给一个真正的输入框自行填 —— 只给几个芯片
                   等于把用户钉在名单里（2026-11-01 用户：「我觉得需要支持自行编辑」）。 -->
          <div class="rpt-fg-stack">
            <!-- ① 给谁看 -->
            <section class="rpt-fg-card">
              <div class="rpt-fg-cardhead">
                <span class="rpt-fg-cardico" aria-hidden="true" v-html="Icons.user"></span>
                <h4 class="rpt-fg-cardtitle">给谁看</h4>
                <span class="rpt-fg-cardhint">选行业与角色，或自己写</span>
              </div>
              <div class="rpt-fg-cardbody">
                <div class="rpt-fg-pair">
                  <label class="rpt-fg-field">
                    <span class="rpt-fg-fh">所属行业</span>
                    <select v-model="industry" class="rpt-in rpt-select" aria-label="所属行业">
                      <option v-for="ind in AUDIENCE_INDUSTRIES" :key="ind.key"
                              :value="ind.key">{{ ind.label }}</option>
                      <option :value="CUSTOM_INDUSTRY">自定义…</option>
                    </select>
                  </label>
                  <label class="rpt-fg-field">
                    <span class="rpt-fg-fh">对应角色</span>
                    <select v-model="role" class="rpt-in rpt-select" aria-label="对应角色">
                      <option v-for="r in roleOptions" :key="r" :value="r">{{ r }}</option>
                      <option :value="CUSTOM_ROLE">自定义…</option>
                    </select>
                  </label>
                </div>
                <!-- 🔴 **两级都能自定义**（2026-11-01 用户：「行业也可以自定义呀」）：
                     自填的行业没有配套角色表 ⇒ 角色切到一组通用角色，仍可再自定义。 -->
                <label v-if="isCustomIndustry" class="rpt-fg-field rpt-fg-field-full">
                  <span class="rpt-fg-fh">行业名称</span>
                  <input v-model="customIndustry" class="rpt-in" :maxlength="MAX_AUDIENCE"
                         placeholder="例：生态环境执法" aria-label="自己写行业" />
                </label>
                <label v-if="role === CUSTOM_ROLE" class="rpt-fg-field rpt-fg-field-full">
                  <span class="rpt-fg-fh">角色名称</span>
                  <input v-model="customRole" class="rpt-in" :maxlength="MAX_AUDIENCE"
                         placeholder="例：市局党委委员、每月局务会" aria-label="自己写角色" />
                </label>
                <div class="rpt-fg-help">报告写给：{{ audience || '还没填' }}<span v-if="audienceTooLong">（已按 40 字上限截断）</span></div>
              </div>
            </section>

            <!-- ② 支撑什么决策（必填） -->
            <section class="rpt-fg-card">
              <div class="rpt-fg-cardhead">
                <span class="rpt-fg-cardico" aria-hidden="true" v-html="Icons.crosshair"></span>
                <h4 class="rpt-fg-cardtitle">支撑什么决策 <span class="rpt-fg-req">必填</span></h4>
                <span class="rpt-fg-cardhint">一句话，模型据此定章节重点</span>
              </div>
              <div class="rpt-fg-cardbody">
                <div class="rpt-fg-tawrap">
                  <textarea v-model="decision" class="rpt-fg-ta" :maxlength="MAX_DECISION"
                            placeholder="例：判断本周是否需要向重点区域加派警力"></textarea>
                  <!-- 🔴 魔法棒只**改写这一格**，原文先留着：润色失败 / 空回时不改动用户写的东西。 -->
                  <button type="button" class="rpt-fg-wand" :disabled="!decision.trim() || !!polishing"
                          :title="polishing === 'decision' ? '正在润色…' : '让 AI 把这句话写得更具体'"
                          aria-label="让 AI 润色「支撑什么决策」" @click="polish('decision')">
                    <span aria-hidden="true" v-html="Icons.wand"></span>
                  </button>
                </div>
                <div class="rpt-fg-help">{{ decision.length }}/{{ MAX_DECISION }}
                  <span v-if="decisionDraft && decision === decisionDraft" class="tk-dim">
                    · 这句是从参考报告预填的草稿，可以改</span>
                </div>
                <div v-if="polishErr" class="rpt-fg-help bad">{{ polishErr }}</div>
              </div>
            </section>

            <!-- ③ 时间范围 -->
            <section class="rpt-fg-card">
              <div class="rpt-fg-cardhead">
                <span class="rpt-fg-cardico" aria-hidden="true" v-html="Icons.calendar"></span>
                <h4 class="rpt-fg-cardtitle">时间范围</h4>
                <span class="rpt-fg-cardhint">{{ range === 'custom' ? customHint : rangeHint }}</span>
              </div>
              <div class="rpt-fg-cardbody">
                <div class="rpt-fg-chips">
                  <button v-for="r in RANGES" :key="r.key" type="button"
                          class="rpt-fg-chip" :class="{ on: range === r.key }"
                          @click="range = r.key">{{ r.label }}</button>
                </div>
                <div v-if="range === 'custom'" class="rpt-fg-custom">
                  <!-- 🔴 自定义不是"两个空框自己敲"：常用区间一键填好，再按需要微调日期。 -->
                  <div class="rpt-fg-chips">
                    <button v-for="q in QUICKS" :key="q.key" type="button"
                            class="rpt-fg-chip rpt-fg-chip-s" @click="applyQuick(q.key)">{{ q.label }}</button>
                  </div>
                  <div class="rpt-fg-dates">
                    <input v-model="dateFrom" class="rpt-in" type="date" :max="dateTo || undefined"
                           aria-label="开始日期" />
                    <span class="rpt-fg-to">至</span>
                    <input v-model="dateTo" class="rpt-in" type="date" :min="dateFrom || undefined"
                           aria-label="结束日期" />
                  </div>
                  <div class="rpt-fg-help" :class="{ bad: customIssue }">{{ customHint }}</div>
                </div>
              </div>
            </section>

            <!-- ④ 写作偏好（可选） -->
            <section class="rpt-fg-card">
              <div class="rpt-fg-cardhead">
                <span class="rpt-fg-cardico" aria-hidden="true" v-html="Icons.edit"></span>
                <h4 class="rpt-fg-cardtitle">写作偏好 <span class="rpt-fg-opt">可选</span></h4>
                <span class="rpt-fg-cardhint">结论放哪、要不要表格</span>
              </div>
              <div class="rpt-fg-cardbody">
                <div class="rpt-fg-tawrap">
                  <textarea v-model="prompt" class="rpt-fg-ta rpt-fg-ta-s" :maxlength="MAX_PROMPT"
                            placeholder="补充偏好，如「多放两张表，结论前置」"></textarea>
                  <button type="button" class="rpt-fg-wand" :disabled="!prompt.trim() || !!polishing"
                          :title="polishing === 'prompt' ? '正在润色…' : '让 AI 把偏好转成写作要求'"
                          aria-label="让 AI 润色提示词" @click="polish('prompt')">
                    <span aria-hidden="true" v-html="Icons.wand"></span>
                  </button>
                </div>
              </div>
            </section>

            <!-- ⑤ 参考报告（可选）🆕 2026-11-04
                 🔴 只借**章节结构与关注点**：数字一律按本空间重算（提示词里三条禁令）。
                 🔴 上传件不进文档库、也不留在抽屉里 —— 服务端只回一份提纲，原文在
                    这一次请求结束后就不存在了（所以这里 ⛔ 别假装能"预览全文"）。 -->
            <section class="rpt-fg-card">
              <div class="rpt-fg-cardhead">
                <span class="rpt-fg-cardico" aria-hidden="true" v-html="Icons.upload"></span>
                <h4 class="rpt-fg-cardtitle">参考报告 <span class="rpt-fg-opt">可选</span></h4>
                <span class="rpt-fg-cardhint">给一份现成的，照它的章节来规划</span>
              </div>
              <div class="rpt-fg-cardbody">
                <div v-if="!refName" class="rpt-fg-file">
                  <!-- 🔴 隐藏 `<input>` 挂 `<label>` 上：文件框自己长得各平台不一样，
                       而且要能把整块做成可点区域（只让那行小字可点等于没做）。 -->
                  <label class="rpt-fg-filebtn" :class="{ busy: refBusy }">
                    <input type="file" class="rpt-fg-filein" :disabled="refBusy"
                           accept=".pdf,.docx,.doc,.txt,.md,.csv,.xlsx,.xls,.pptx"
                           aria-label="选择参考报告文件" @change="onRefPick" />
                    <span aria-hidden="true" v-html="Icons.upload"></span>
                    {{ refBusy ? '正在解析…' : '选一份报告文件' }}
                  </label>
                  <div class="rpt-fg-help">
                    PDF / Word / Excel / PPT / 纯文本。只读它的章节结构与关注点，
                    里面的数字一律不用 —— 数按本空间数据重算。
                  </div>
                </div>
                <div v-else class="rpt-fg-ref">
                  <div class="rpt-fg-refhead">
                    <span class="rpt-fg-refname" :title="refName">{{ refName }}</span>
                    <button type="button" class="rpt-fg-del" title="不用这份参考"
                            aria-label="不用这份参考" @click="clearRef">×</button>
                  </div>
                  <div class="rpt-fg-help">{{ refSummary }}</div>
                </div>
                <div v-if="refErr" class="rpt-fg-help bad">{{ refErr }}</div>
              </div>
            </section>
          </div>

          <!-- 回执：错误（这一步没成） -->
          <div v-if="errMsg" class="rpt-fg-alert">{{ errMsg }}</div>

          <!-- 规划结果 -->
          <div v-if="plan" class="rpt-fg-plan">
            <div class="rpt-fg-planhead">
              <b>{{ plan.title || '未命名' }}</b>
              <span class="rpt-fg-plancount">{{ plan.sections.length }} 章 · {{ slotTotal }} 个指标</span>
            </div>
            <!-- 🔴 只允许**删**章与槽位，不允许改指标口径：换了口径就解释不了
                 "这个数是怎么算的"，而报告读者看不到那一层（设计稿 §6-3）。 -->
            <div class="rpt-fg-edithint">
              删掉不需要的章或指标即可，口径不让改 —— 改了没法解释这个数是怎么算的。
              <button v-if="edited" type="button" class="rpt-fg-undo" @click="resetPlan">恢复规划</button>
            </div>
            <ol class="rpt-fg-secs">
              <li v-for="(s, i) in plan.sections" :key="'s' + i" class="rpt-fg-sec">
                <span class="rpt-fg-secno">{{ String(i + 1).padStart(2, '0') }}</span>
                <div class="rpt-fg-secbody">
                  <div class="rpt-fg-sechead">
                    {{ s.heading }}
                    <button type="button" class="rpt-fg-del" title="删掉这一章"
                            :aria-label="'删掉这一章：' + s.heading"
                            @click="delSection(i)">×</button>
                  </div>
                  <div v-if="s.intent" class="rpt-fg-intent">{{ s.intent }}</div>
                  <div v-if="s.slots.length" class="rpt-fg-slots">
                    <span v-for="(sl, j) in s.slots" :key="'l' + j" class="rpt-fg-slot"
                          :title="sl.metric">{{ sl.label }}<em v-if="sl.group_by"
                          class="rpt-fg-dim" :title="'分组：' + sl.group_by">{{ dimLabel(sl.group_by) }}</em><button type="button" class="rpt-fg-delslot"
                          :aria-label="'删掉这一项：' + sl.label" @click="delSlot(i, j)">×</button></span>
                  </div>
                  <div v-else class="rpt-fg-none">无需指标 · 文字章节</div>
                </div>
              </li>
            </ol>
            <!-- 🔴 被丢掉的槽位必须念出来：静默少两行数据，看着就像"这周没有"。
                 🆕 2026-11-04：参考件里提到、本空间没有的指标走这一条 —— 光念名字
                 没有出口（用户只能删掉它重新规划）。所以每一项都给**改绑**下拉与删除：
                 改绑 = 把它按已有指标补进那一章；⛔ 不自动猜一个"最像的"顶上
                 （猜错就是一份数字全错、而章名看起来完全正常的报告）。 -->
            <div v-if="plan.unresolved.length" class="rpt-fg-alert">
              <div>
                有 {{ plan.unresolved.length }} 项指标在本空间指标库里找不到，还没挂上
                <template v-if="plan.reference_name">（来自参考件「{{ plan.reference_name }}」）</template>：
              </div>
              <div v-for="(u, i) in plan.unresolved" :key="'u' + i" class="rpt-fg-rebind">
                <span class="rpt-fg-rebname" :title="u.metric">{{ u.heading }} · {{ u.label }}</span>
                <select v-if="metricOptions.length" class="rpt-in rpt-select rpt-fg-rebsel"
                        :disabled="busy" :aria-label="'把「' + u.label + '」改绑到已有指标'"
                        @change="rebind(i, $event.target.value)">
                  <option value="">改绑到已有指标…</option>
                  <option v-for="o in metricOptions" :key="o.id" :value="o.id">{{ o.name }}</option>
                </select>
                <button type="button" class="rpt-fg-delslot" :disabled="busy"
                        :aria-label="'不要这一项：' + u.label" @click="dropUnresolved(i)">×</button>
              </div>
              <div class="rpt-fg-help">
                指标库里没有的，去「指标」屏建一条再重来；或改绑到口径相近的已有指标。
              </div>
            </div>
            <div v-if="plan.notes.length" class="rpt-fg-note">
              <div v-for="(n, i) in plan.notes" :key="'n' + i">{{ n }}</div>
            </div>
          </div>

          <!-- 出件回执 -->
          <div v-if="result" class="rpt-fg-done">
            <div class="rpt-fg-donet">
              <span aria-hidden="true" v-html="Icons.check"></span>
              {{ result.ok ? '已生成' : '没能出件' }}
            </div>
            <div v-if="result.ok" class="rpt-fg-doneb">
              {{ result.filename || '文件' }} 已归档到「文件」屏
              <span v-if="result.gaps && result.gaps.length"> · {{ result.gaps.length }} 个槽位缺数据（报告里已标注）</span>
            </div>
            <div v-else class="rpt-fg-doneb">{{ result.error || '原因不明' }}</div>
            <!-- 🆕 2026-11-05 一键存起来（用户：「让模型根据最新的数据去生成类似的报告」）。
                 🔴 存**计划**才带得走指标绑定 —— 模板里只有结构（`report_template` 没有
                 绑定列），只存模板的话下次一开就是满屏「缺数据」且**不报错**。
                 ⚠️ 计划增删改是 `admin`+（它会在后台以你的身份长期取数）⇒ 非管理员
                 只能存模板，屏上要说清"绑定下次再配"。 -->
            <div v-if="result.ok && plan" class="rpt-fg-save">
              <button type="button" class="tk-btn" :disabled="saving || saveDone"
                      @click="saveAsPlan">
                {{ saving ? '正在保存…' : (saveDone ? '已保存'
                  : (canPlan ? '存成计划（默认停用）' : '存成模板')) }}
              </button>
              <span class="rpt-fg-help">{{ saveHint }}</span>
              <div v-if="saveMsg" class="rpt-fg-help" :class="{ bad: saveErr }">{{ saveMsg }}</div>
            </div>
          </div>
        </div>

        <div class="rpt-fg-foot">
          <span class="rpt-fg-footnote">
            自由生成不进入定期计划，产物仍归档到「文件」屏
          </span>
          <div class="rpt-fg-footbtns">
            <button type="button" class="tk-btn" :disabled="busy" @click="onClose">取消</button>
            <button v-if="!plan" type="button" class="tk-btn rpt-fg-go"
                    :disabled="!canPreview" @click="doPreview">
              <span aria-hidden="true" v-html="Icons.sparkle"></span>
              {{ busy ? busyLabel : '先看规划' }}
            </button>
            <button v-else type="button" class="tk-btn rpt-fg-go"
                    :disabled="!canGenerate" @click="doGenerate">
              {{ busy ? busyLabel : '按这个规划出报告' }}
            </button>
          </div>
          <!-- 🔴 灰着要说明缺什么：只说"必填"而不说当前缺哪一项，人就卡在原地。 -->
          <span v-if="!plan && !canPreview" class="rpt-fg-why">先写一句「支撑什么决策」</span>
          <span v-else-if="plan && !plan.sections.length" class="rpt-fg-why">
            一章都不剩了，点「恢复规划」再删
          </span>
        </div>
      </aside>
    </div>
  </Teleport>
</template>

<script setup>
import { ref, computed, watch, onBeforeUnmount } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from './icons.js'

const props = defineProps({
  open: { type: Boolean, default: false },
  /* 🔴 计划增删改是 `admin`+（`POST /reports/plans` 收门）：计划会在后台以创建者身份
     长期取数。⛔ 别为了"一键"把这个门在界面上抹掉 —— 服务端仍会 403。 */
  canPlan: { type: Boolean, default: false },
})
const emit = defineEmits(['close', 'generated'])
const app = useAppStore()

/* 收件对象的**两级**出厂名单：行业 → 角色。
   🔴 名单只是**起点**，不是白名单：角色下拉末项是「自定义…」（选中后给输入框）。
   加行业/角色就加在这里，⛔ 别在前端另抄一份（后端只收那一句拼好的 `audience`）。 */
const AUDIENCE_INDUSTRIES = [
  { key: 'police', label: '公安交管', roles: ['局领导', '支队领导', '派出所', '指挥中心', '事故处理岗', '宣传科'] },
  { key: 'transport', label: '交通运输', roles: ['运输管理处', '路网运行中心', '执法支队'] },
  { key: 'emergency', label: '应急管理', roles: ['应急指挥中心', '值班调度', '预案管理'] },
  { key: 'city', label: '城市治理', roles: ['城运中心', '街道办', '网格中心'] },
  { key: 'insurance', label: '保险理赔', roles: ['理赔审核', '风控合规'] },
  { key: 'finance', label: '金融风控', roles: ['反欺诈岗', '合规审查'] },
]
const CUSTOM_ROLE = '__custom__'
const CUSTOM_INDUSTRY = '__custom_industry__'
/* 自填行业没有配套角色表 ⇒ 用这组通用角色打底（仍可在角色上再选「自定义…」）。 */
const GENERIC_ROLES = ['局领导', '分管领导', '科室负责人', '业务岗', '跨部门专班']
const RANGES = [
  { key: 'week', label: '本周' },
  { key: 'month', label: '本月' },
  { key: 'last_quarter', label: '上季度' },
  { key: 'custom', label: '自定义' },
]
/* 自定义区间的**一键常用值**：填好两个日期，再按需要微调。 */
const QUICKS = [
  { key: 'd7', label: '近 7 天' },
  { key: 'd30', label: '近 30 天' },
  { key: 'd90', label: '近 90 天' },
  { key: 'm0', label: '本月' },
  { key: 'm-1', label: '上月' },
]
const MAX_DECISION = 200
const MAX_PROMPT = 400
/* 与后端 `str(req.audience).strip()[:40]` 同一上限：⛔ 界面允许写到 80 而服务端悄悄截到 40。 */
const MAX_AUDIENCE = 40

const industry = ref(AUDIENCE_INDUSTRIES[0].key)
const role = ref(AUDIENCE_INDUSTRIES[0].roles[0])
const customIndustry = ref('')
const customRole = ref('')
const decision = ref('')
const range = ref('week')
const dateFrom = ref('')
const dateTo = ref('')
const prompt = ref('')
const polishing = ref('')
const polishErr = ref('')

const industryOf = (key) => AUDIENCE_INDUSTRIES.find((x) => x.key === key) || null
const isCustomIndustry = computed(() => industry.value === CUSTOM_INDUSTRY)
const roleOptions = computed(() => {
  const ind = industryOf(industry.value)
  return ind ? ind.roles : GENERIC_ROLES
})
/* ⚠️ 换行业要**换一组角色**：留着上一行业的角色名，等于让用户提交一个自己看不见的组合。 */
watch(industry, (k) => {
  const ind = industryOf(k)
  role.value = (ind ? ind.roles : GENERIC_ROLES)[0]
})

const industryName = computed(() => (isCustomIndustry.value
  ? customIndustry.value.trim()
  : (industryOf(industry.value) || AUDIENCE_INDUSTRIES[0]).label))
const roleName = computed(() => (role.value === CUSTOM_ROLE ? customRole.value.trim() : role.value))
const audienceRaw = computed(() => [industryName.value, roleName.value].filter(Boolean).join(' · '))
/* 🔴 与后端 `str(req.audience).strip()[:40]` 同一上限：屏上先截，并**说出来**。
   ⛔ 界面显示 60 字、服务端悄悄取前 40 —— 用户以为自己交给模型的是整句。 */
const audienceTooLong = computed(() => audienceRaw.value.length > MAX_AUDIENCE)
const audience = computed(() => audienceRaw.value.slice(0, MAX_AUDIENCE))

const busy = ref(false)
const busyLabel = ref('')
const errMsg = ref('')
const plan = ref(null)
/* 🆕 2026-11-04 参考报告：服务端只回**提纲**（章节标题 + 每节开头一句）。
   🔴 原文不留在任何地方 —— 所以这里只存文件名与几句统计，⛔ 别指望能回看全文。 */
const refName = ref('')
const refOutline = ref('')
const refInfo = ref(null)
const refBusy = ref(false)
const refErr = ref('')
/* 🔴 预填的**那一句原文**：用来判"这一格还是不是草稿"。⛔ 别用布尔 ——
   用户把它改成另一句之后，屏上就不该再说"这是预填的"（说了就是在骗人）。 */
const decisionDraft = ref('')
/* 🆕 改绑下拉的候选：**只**在规划里有找不到的指标时由服务端带上（id + 名称）。 */
const metricOptions = ref([])
// 🔴 规划器回来的**原件**：用户删过之后要能一键回退，⛔ 别拿 plan 自己当基准
// （删完再存一次就把「原件」也删没了，恢复按钮就成了摆设）。
const planOrig = ref(null)
const result = ref(null)

const canPreview = computed(() => !!decision.value.trim() && !busy.value)
const edited = computed(() =>
  !!plan.value && !!planOrig.value
  && JSON.stringify(plan.value.sections) !== JSON.stringify(planOrig.value.sections))
const slotTotal = computed(() =>
  (plan.value ? plan.value.sections : []).reduce((n, s) => n + (s.slots || []).length, 0))

/** 参考件的三件事都要说出来：认出几章、取了多少字、有没有被截断。
 *  🔴 一章都没认出来时**不能假装成功**：那是"按原文开头当参考"，效果差一截。 */
const refSummary = computed(() => {
  const i = refInfo.value || {}
  const parts = [`${Number(i.chars_out || 0)} 字`]
  if (!Number(i.headings || 0)) parts.push('没认出章节标题，按原文开头作参考')
  else parts.push(`认出 ${i.headings} 个章节`)
  if (i.truncated) parts.push('文件太长，只取了前面一部分')
  return parts.join(' · ')
})

/** 从提纲里拼一句**可改的**「支撑什么决策」草稿。
 *  🔴 它只借用参考件的**关注点**（章节标题），⛔ 不抄它的数字与结论 ——
 *  那些按本空间数据会重算，抄进来就是两个口径打架。 */
function refDecisionDraft(outline, filename) {
  const lines = String(outline || '').split('\n').map((l) => l.trim()).filter(Boolean)
  const heads = lines.map((l) => (l.match(/^【(.+?)】/) || [])[1]).filter(Boolean)
  if (heads.length) {
    return `按「${heads.slice(0, 3).join('」「')}」这几块重出一版，判断本期有没有需要处理的变化`
      .slice(0, MAX_DECISION)
  }
  const name = String(filename || '').replace(/\.[A-Za-z0-9]+$/, '').trim()
  return (name
    ? `按「${name}」的结构重出一版，判断本期有没有需要处理的变化`
    : '按参考报告的结构重出一版，判断本期有没有需要处理的变化').slice(0, MAX_DECISION)
}

/** 选文件 ⇒ 立刻上传解析（后端只回提纲，原文不落库）。 */
async function onRefPick(e) {
  const f = e && e.target && e.target.files && e.target.files[0]
  // 🔴 先清 `value`：同一份文件（哪怕改过）再选一次也要触发 `change`，
  // 否则第二次点击**什么都不发生**，看着像"解析坏了"。
  if (e && e.target) e.target.value = ''
  if (!f) return
  refErr.value = ''
  refBusy.value = true
  try {
    const d = await app.reportFreeReference(f)
    const out = String((d && d.outline) || '')
    if (!out) { refErr.value = '这份文件里没读出可用的章节，换一份试试。'; return }
    refName.value = String((d && d.filename) || f.name || '参考报告')
    refOutline.value = out
    refInfo.value = (d && d.info) || null
    // 🆕 2026-11-05（用户：「上传了、也识别到了，上面一些表单数据还是需要填写是吗」）：
    // 「支撑什么决策」仍然必填 —— 它回答的是**这一次**要它干嘛，抄参考件的旧话会把
    // 重点带偏。所以只做一件事：这一格还空着时**预填一句草稿**，屏上标明可以改。
    // ⛔ 不覆盖用户已经写过的内容。
    if (!decision.value.trim()) {
      const draft = refDecisionDraft(out, refName.value)
      if (draft) {
        decisionDraft.value = draft
        decision.value = draft
      }
    }
  } catch (err) {
    refErr.value = '解析失败：' + ((err && err.message) || '请求没成')
  } finally {
    refBusy.value = false
  }
}

function clearRef() {
  refName.value = ''
  refOutline.value = ''
  refInfo.value = null
  refErr.value = ''
}
// 槽位上的分组维度（规划器给的 `列` 或 `列@粒度`）—— 有它的槽位才会在报告里多一张图，
// 所以屏上要说出来：⛔ 别让用户以为"多出来的图"是意外。
const DIM_GRAINS = { day: '日', week: '周', month: '月', hour4: '时段' }
function dimLabel(dim) {
  const [col, grain] = String(dim || '').split('@')
  return grain ? `按${DIM_GRAINS[grain] || grain}` : `按 ${col}`
}

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

/** 与后端 `free_plan.period_of` **同一口径**：都取上一个完整周期。
 *  🔴 这里只负责**屏上那句说明**（真算数在后端），⛔ 别让两边各推一个日期。 */
function rangeDates(key) {
  const day = new Date()
  const yesterday = new Date(day.getFullYear(), day.getMonth(), day.getDate() - 1)
  if (key === 'week') {
    const s = new Date(yesterday.getFullYear(), yesterday.getMonth(), yesterday.getDate() - 6)
    return [iso(s), iso(yesterday)]
  }
  if (key === 'month') {
    const first = new Date(day.getFullYear(), day.getMonth() - 1, 1)
    const last = new Date(day.getFullYear(), day.getMonth(), 0)
    return [iso(first), iso(last)]
  }
  if (key === 'last_quarter') {
    const qFirst = Math.floor((day.getMonth()) / 3) * 3 + 1
    const prevEnd = new Date(day.getFullYear(), qFirst - 1, 0)
    const start = new Date(prevEnd.getFullYear(), Math.floor(prevEnd.getMonth() / 3) * 3, 1)
    return [iso(start), iso(prevEnd)]
  }
  return ['', '']
}

const rangeHint = computed(() => {
  const [s, e] = rangeDates(range.value)
  return s && e ? `${s} 至 ${e}` : ''
})

/** 自定义区间的一键填充：结束日一律取**昨天**（与「本周 / 本月」的"上一个完整周期"同口径）。 */
function applyQuick(key) {
  const day = new Date()
  const y = new Date(day.getFullYear(), day.getMonth(), day.getDate() - 1)
  if (key === 'd7' || key === 'd30' || key === 'd90') {
    const n = key === 'd7' ? 7 : key === 'd30' ? 30 : 90
    const s = new Date(y.getFullYear(), y.getMonth(), y.getDate() - (n - 1))
    dateFrom.value = iso(s)
    dateTo.value = iso(y)
    return
  }
  if (key === 'm0') {
    dateFrom.value = iso(new Date(day.getFullYear(), day.getMonth(), 1))
    dateTo.value = iso(day)
    return
  }
  dateFrom.value = iso(new Date(day.getFullYear(), day.getMonth() - 1, 1))
  dateTo.value = iso(new Date(day.getFullYear(), day.getMonth(), 0))
}

const customIssue = computed(() =>
  !!dateFrom.value && !!dateTo.value && dateFrom.value > dateTo.value)

/** 自定义区间的旁注：天数 + 缺哪个端点 + 顺序错。⛔ 三件事都别只留在提交时报。 */
const customHint = computed(() => {
  if (!dateFrom.value && !dateTo.value) return '先点一个常用区间，或自己选两个日期'
  if (!dateFrom.value) return '还差开始日期'
  if (!dateTo.value) return '还差结束日期'
  if (customIssue.value) return '开始日期晚于结束日期'
  const days = Math.round(
    (new Date(dateTo.value + 'T00:00:00') - new Date(dateFrom.value + 'T00:00:00')) / 86400000) + 1
  return `共 ${days} 天（含首尾）`
})

/** AI 润色：只改**发起的那一格**，失败/空回一律不动原文。 */
async function polish(target) {
  const src = (target === 'decision' ? decision.value : prompt.value).trim()
  if (!src || polishing.value) return
  polishing.value = target
  polishErr.value = ''
  try {
    const d = await app.polishReportText(src, target)
    const out = String((d && d.polished) || '').trim()
    if (!out) { polishErr.value = '润色没有返回值，原文未改动。'; return }
    if (target === 'decision') decision.value = out.slice(0, MAX_DECISION)
    else prompt.value = out.slice(0, MAX_PROMPT)
  } catch (e) {
    polishErr.value = '润色失败：' + (e && e.message ? e.message : '请求没成') + '；原文未改动。'
  } finally {
    polishing.value = ''
  }
}

const canGenerate = computed(() =>
  !!plan.value && plan.value.sections.length > 0 && !busy.value && !result.value)

/* 用户一动手，这句就不算草稿了（屏上那行"预填的草稿"要跟着消失）。 */
watch(decision, (v) => {
  if (decisionDraft.value && v !== decisionDraft.value) decisionDraft.value = ''
})

watch(() => props.open, (v) => {
  if (!v) return
  // 每次打开都从干净状态开始：上一次的规划结果留在抽屉里会让人以为"这次也是它"。
  busy.value = false
  busyLabel.value = ''
  errMsg.value = ''
  polishing.value = ''
  polishErr.value = ''
  plan.value = null
  planOrig.value = null
  result.value = null
  metricOptions.value = []
  // 参考件也是**这一次**的输入：留着上一份会让下一次生成静默照着上次那份规划。
  clearRef()
})

/** 只有 Open 时才挂 Esc：抽屉关着也监听会让整屏的 Esc 都被吃掉。 */
watch(() => props.open, (v) => {
  if (typeof window === 'undefined') return
  window.removeEventListener('keydown', onKey)
  if (v) window.addEventListener('keydown', onKey)
}, { immediate: true })
onBeforeUnmount(() => {
  if (typeof window !== 'undefined') window.removeEventListener('keydown', onKey)
})
function onKey(e) {
  if (e.key === 'Escape') { e.stopPropagation(); onClose() }
}

function body(withPlan) {
  const b = {
    audience: audience.value,
    decision: decision.value.trim(),
    range: range.value,
    date_from: range.value === 'custom' ? dateFrom.value : '',
    date_to: range.value === 'custom' ? dateTo.value : '',
    prompt: prompt.value.trim(),
    // 🆕 参考报告：送的是**服务端刚吐回来那份提纲**（客户端只是转手，⛔ 不自己拼）。
    // 服务端还会再截一次 —— 这条与模型输出同等不可信。
    reference: refOutline.value || '',
    reference_name: refOutline.value ? refName.value : '',
  }
  // 🔴 传的是**界面上改过的那份**（删过章/槽位）：后端照它出件，⛔ 不重新规划
  // —— 重新规划会把用户刚删掉的章原样长回来，且静默。
  if (withPlan && plan.value) b.plan = plan.value
  return b
}

function delSection(i) {
  if (!plan.value || busy.value) return
  plan.value.sections.splice(i, 1)
}

function delSlot(i, j) {
  if (!plan.value || busy.value) return
  const s = plan.value.sections[i]
  if (!s || !s.slots) return
  s.slots.splice(j, 1)
}

function resetPlan() {
  if (!planOrig.value) return
  plan.value = JSON.parse(JSON.stringify(planOrig.value))
  errMsg.value = ''
}

/** 找不到的指标：改绑到一条**已有**的指标 ⇒ 按原槽位名补进那一章。
 *  🔴 只加用户**亲手选的**这一条：⛔ 不按名字相似度自动顶替（猜错 = 一份数字
 *  全错、而章名看着完全正常的报告）。 */
function rebind(i, metricId) {
  if (!plan.value || !metricId || busy.value) return
  const u = plan.value.unresolved[i]
  if (!u) return
  const sec = plan.value.sections.find((s) => s.heading === u.heading)
  if (!sec) {
    errMsg.value = `「${u.heading}」这一章已经删掉了，这一项挂不上去；先「恢复规划」再来。`
    return
  }
  if (!sec.slots) sec.slots = []
  if (sec.slots.some((sl) => sl.label === u.label)) {
    errMsg.value = `「${u.heading}」里已经有一个叫「${u.label}」的指标了。`
    return
  }
  sec.slots.push({ label: u.label, metric: metricId })
  plan.value.unresolved.splice(i, 1)
  errMsg.value = ''
}

/** 这一项不要了（参考件里有、本空间确实没有，也不打算建）。 */
function dropUnresolved(i) {
  if (!plan.value || busy.value) return
  plan.value.unresolved.splice(i, 1)
  errMsg.value = ''
}

async function doPreview() {
  if (!canPreview.value) return
  if (range.value === 'custom') {
    if (!dateFrom.value || !dateTo.value) { errMsg.value = '自定义范围要选开始和结束两个日期'; return }
    if (dateFrom.value > dateTo.value) { errMsg.value = '开始日期晚于结束日期'; return }
  }
  busy.value = true
  busyLabel.value = '正在规划…'
  errMsg.value = ''
  plan.value = null
  planOrig.value = null
  result.value = null
  // 上一份的保存回执不能留：新规划存进去的会是**另一份**，旧名字留着就是在骗人。
  saving.value = false
  saveDone.value = false
  saveMsg.value = ''
  saveErr.value = false
  try {
    const d = await app.reportFreePreview(body(false))
    if (d && d.ok && d.plan) {
      plan.value = d.plan
      planOrig.value = JSON.parse(JSON.stringify(d.plan))
      // 🔴 只在服务端真带了候选时才存：⛔ 别把空数组当"没有可选指标"的结论用 ——
      // 没有 `unresolved` 时服务端**刻意不下发**这份清单（少传一份全量指标表）。
      metricOptions.value = Array.isArray(d.metric_options) ? d.metric_options : []
    } else {
      errMsg.value = (d && (d.error || d.detail)) || '规划没有返回值'
    }
  } catch (e) {
    errMsg.value = e && e.message ? e.message : '规划请求失败'
  } finally {
    busy.value = false
    busyLabel.value = ''
  }
}

/* 🆕 2026-11-05 保存：自由生成的产物**只活这一次**（计划/模板都没有它）。
   保存要两步且**顺序固定**：先建模板（结构），再建计划（`report_id` 指那份模板 +
   绑定）。🔴 反过来做不了 —— 计划必须有 `report_id`，而自由生成没有模板 id。 */
const saving = ref(false)
const saveMsg = ref('')
const saveErr = ref(false)
const saveDone = ref(false)
/* 周期按目标卡上选的**时间范围**给一个合理默认：计划里 `cron` 不能为空，
   而"存完什么都不跑、等你去看"是唯一安全的默认（`enabled: false`）。 */
const CRON_OF_RANGE = {
  week: '0 8 * * 1', month: '0 8 1 * *',
  last_quarter: '0 8 1 1,4,7,10 *', custom: '0 8 1 * *',
}
const saveHint = computed(() => (props.canPlan
  ? '存成一条停用的计划：结构、指标绑定一起带走。去左栏「计划」里开启或改周期后才跑。'
  : '存成你自己的模板：下次在「我的模板」里选它；指标绑定要在计划表单里再配一次。'))

async function saveAsPlan() {
  if (!plan.value || busy.value || saving.value || saveDone.value) return
  // 🔴 标题会当 `title_template` 用（`{period}` 在那儿占位）：先把花括号剥掉，
  // 否则 `_safe_format` 会把用户标题里的 `{}` 当占位符。
  const title = String(plan.value.title || '自由生成的报告')
    .replace(/[{}]/g, '').trim().slice(0, 60) || '自由生成的报告'
  const sections = plan.value.sections.map((s) => ({
    heading: s.heading,
    // 与刚才那份出件**逐字一致**：自由生成的章节不写叙述（取值 + 表格）。
    narrative: false,
    slots: (s.slots || []).map((sl) => (sl.group_by
      ? { label: sl.label, dimensions: [sl.group_by] } : { label: sl.label })),
  }))
  const structure = { title_template: `${title}（{period}）`, sections }
  saving.value = true
  saveMsg.value = ''
  saveErr.value = false
  try {
    const tpl = await app.createReportTemplate('', title, structure)
    if (!tpl || !tpl.id) throw new Error('模板没存下来（服务端没有返回 id）')
    if (!props.canPlan) {
      saveDone.value = true
      saveMsg.value = `已存成模板「${tpl.name || title}」。去「我的模板」里选它；`
        + '指标绑定要在计划表单里再配一次。'
      return
    }
    // 🔴 键是 `章节.槽位`（与 `bindings` 同形），值是 `Metric.id` ——
    // 只写槽位名会让两个同名槽位互相顶替，只写 id 不写章节键则一条都绑不上。
    const bindings = {}
    for (const s of plan.value.sections) {
      for (const sl of s.slots || []) bindings[`${s.heading}.${sl.label}`] = sl.metric
    }
    const cron = CRON_OF_RANGE[range.value] || '0 8 1 * *'
    const p = await app.createReportPlan({
      report_id: tpl.id, name: title, cron, enabled: false, bindings,
    })
    saveDone.value = true
    saveMsg.value = `已存成计划「${(p && p.name) || title}」（当前停用，周期 ${cron}）。`
      + '去左栏「计划」里确认绑定、再开启。'
  } catch (e) {
    saveErr.value = true
    saveMsg.value = '没能存下来：' + ((e && e.message) || '请求没成')
  } finally {
    saving.value = false
  }
}

async function doGenerate() {
  if (!canGenerate.value) return
  busy.value = true
  busyLabel.value = '正在出件…'
  errMsg.value = ''
  try {
    const d = await app.reportFreeGenerate(body(true))
    result.value = d || { ok: false, error: '服务端没有返回值' }
    // 🔴 `ok=false` 也可能是 HTTP 200（同 `/generate`）：⛔ 别只看状态码。
    emit('generated', result.value)
  } catch (e) {
    result.value = { ok: false, error: e && e.message ? e.message : '请求失败' }
  } finally {
    busy.value = false
    busyLabel.value = ''
  }
}

function onClose() {
  if (busy.value) return
  emit('close')
}
</script>
