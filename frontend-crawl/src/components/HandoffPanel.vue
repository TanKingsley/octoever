<template>
  <!-- 下游联动面板：源详情卡 与 采集源配置向导第 ⑦ 步**共用这一份**
       —— 两处各写一套文案必然漂移（状态名 / 合批窗口话术 / 空态引导）。 -->
  <div class="handoff-panel">
    <!-- ⓪ 输出未落库 ⇒ 这条链路**永远不可能触发**：没有落库就没有真·新增行，
         也没有可读的落地表。必须放在最上面，⛔ 不能只在建任务那块提一句
         （用户会以为"配了联动"就成了）。 -->
    <div v-if="outputMode !== 'db'" class="handoff-warn">
      本源输出是「{{ outputMode === 'file' ? '输出到文件' : '不落库' }}」，<b>不会写业务库</b>
      ⇒ 没有真·新增行、也没有可读的落地表 ⇒ <b>下游联动永远不会触发</b>。
      先在本源「⑤ 输出配置」改成「落库到数据库」，再回来配置。
    </div>

    <!-- ① 新建源（还没有 id）：**先把要接的任务选好**，保存后由调用方一并接入。
         ⛔ 不做「先保存→等审批→再回来编辑」那条长链路。 -->
    <template v-if="!sourceId">
      <div class="handoff-lead">
        源还没保存 —— 先勾好要接入的任务，保存时一并接入。<b>未审批 / 未启用前不会触发</b>。
      </div>
      <div v-if="cand.error" class="handoff-err">{{ cand.error }}</div>
      <div v-else-if="!cand.loaded" class="handoff-none">加载中…</div>
      <template v-else>
        <section class="handoff-sec">
          <div class="handoff-sec-h">
            <span>接入已有任务</span>
            <span class="handoff-sec-meta">共 {{ cand.items.length }} 个</span>
          </div>
          <div v-if="!cand.items.length" class="handoff-empty">
            还没有可接入的提取任务。<a :href="newTaskHref" target="_blank">去新建 →</a>
          </div>
          <template v-else>
            <input class="handoff-search" v-model="pendingQuery" placeholder="按任务名 / id 搜索…" />
            <div v-if="!pendingList.length" class="handoff-none">没有匹配的任务。</div>
            <div v-else class="handoff-list">
              <div v-for="c in pendingList" :key="c.id" class="handoff-cand">
                <label class="handoff-cand-pick">
                  <input type="checkbox" :checked="pending.includes(c.id)"
                         :disabled="!store.canManageTemplates" @change="togglePending(c)" />
                  <span class="handoff-cand-name">{{ c.name || '未命名任务' }}</span>
                </label>
                <div class="handoff-cand-meta">
                  <span class="handoff-meta mono">{{ c.id }}</span>
                  <span class="handoff-meta mono">{{ (c.created_at || '').slice(0, 16) }}</span>
                  <span v-if="c.consume_mode === 'landing'" class="handoff-tag">消费其它源</span>
                  <span v-else class="handoff-tag">现场重抓</span>
                  <span v-if="c.has_schedule" class="handoff-tag warn">有定时</span>
                </div>
              </div>
            </div>
            <div v-if="!store.canManageTemplates" class="handoff-note">
              接入会把提取任务改成事件驱动（并清掉它的定时），需要管理员权限 —— 当前账号只能建源。
            </div>
          </template>
        </section>
      </template>
    </template>

    <!-- ② 已有源：消费方 + 回执 + 直接接入 -->
    <template v-else>
      <div v-if="!sourceRunnable" class="handoff-lead">
        本源<b>未审批 / 未启用</b>，联动不会触发（可以先配好，启用后自动开始）。
      </div>
      <div v-if="ho.error" class="handoff-err">{{ ho.error }}</div>
      <div v-else-if="!ho.loaded" class="handoff-none">加载中…</div>
      <template v-else>
        <template v-if="ho.consumers.length">
          <div class="handoff-sum">
            <div class="kv"><span class="kv-k">触发条件</span>
              <span class="kv-v handoff-rule">每趟真·新增行 &gt; 0</span>
            </div>
            <div class="kv"><span class="kv-k">合批窗口</span>
              <span class="kv-v">{{ windowText }}
                <button v-if="store.canManageTemplates" class="btn btn-ghost btn-sm"
                        @click="startEditWindow">{{ editingWindow ? '取消' : '调整' }}</button>
              </span>
            </div>
          </div>
          <div class="handoff-win-hint">定时采集按此窗口合批；手动「立即运行」不排队，落库完成即触发。</div>
          <div v-if="editingWindow" class="handoff-win-edit">
            <label>累计新增 <input v-model.number="winDraft.min_batch" type="number" min="1" max="500"
                                 class="handoff-num" /> 行</label>
            <label>或最老一行等满 <input v-model.number="winDraft.min_wait_seconds" type="number" min="0" max="86400"
                                       class="handoff-num" /> 秒</label>
            <button class="btn btn-primary btn-sm" :disabled="busyWindow" @click="saveWindow">
              <span v-if="busyWindow" class="spinner"></span><span v-else>保存</span>
            </button>
          </div>
          <InlineErr :msg="winErr.err" @close="winErr.clear" />
          <div class="handoff-consumers">
            <div v-for="c in ho.consumers" :key="c.id" class="handoff-consumer">
              <div class="handoff-ctitle">
                <span class="handoff-cname">{{ c.name }}</span>
                <span class="handoff-cid mono">{{ c.id }}</span>
                <span class="handoff-sec-meta">{{ c.recent.length }} 条回执</span>
              </div>
              <div v-if="!c.recent.length" class="handoff-none">还没有回执</div>
              <div v-else class="handoff-lines">
                <div v-for="h in c.recent" :key="h.id" class="handoff-line">
                  <span class="handoff-st" :class="'st-' + h.status">{{ hoStatus(h.status) }}</span>
                  <span class="handoff-run">run #{{ h.run_id }}</span>
                  <span class="handoff-meta mono">{{ h.created_at || '—' }}</span>
                  <span class="handoff-meta">{{ h.rows_new }} 行新增</span>
                  <span v-if="h.reason" class="handoff-reason" :title="h.reason">{{ h.reason }}</span>
                  <button v-if="store.canReplay && canReplayRow(h)" class="btn btn-ghost btn-sm"
                          @click="doReplay(h)">重放</button>
                </div>
              </div>
            </div>
          </div>
        </template>
        <div v-else class="handoff-empty">
          暂无提取任务消费本源。
          <button v-if="!manage" class="btn btn-ghost btn-sm" @click="emit('edit')">去编辑源接入 →</button>
        </div>

        <!-- 在本侧直接选：⛔ 不再要求用户跳到「智能提取」去配一遍。
             🔴 只在**可编辑/新建**的面出现：详情页的职责是"这个源绑定了什么"，
                把全平台的候选任务铺开既噪声又容易误点（接入/解绑都会改任务本身）。 -->
        <section v-if="manage" class="handoff-sec">
          <div class="handoff-sec-h">
            <span>接入已有任务</span>
            <span class="handoff-sec-meta">不用跳去提取模块</span>
          </div>
          <div v-if="!ho.candidates.length" class="handoff-empty">
            还没有可接入的提取任务。<a :href="newTaskHref" target="_blank">去新建 →</a>
          </div>
          <template v-else>
            <input class="handoff-search" v-model="bindQuery" placeholder="按任务名 / id 搜索…" />
            <div class="handoff-list">
              <div v-for="c in bindList" :key="c.id" class="handoff-cand">
                <div class="handoff-cand-main">
                  <span class="handoff-cand-name">{{ c.name || '未命名任务' }}</span>
                </div>
                <div class="handoff-cand-meta">
                  <span class="handoff-meta mono">{{ c.id }}</span>
                  <span class="handoff-meta mono">{{ (c.created_at || '').slice(0, 16) }}</span>
                  <span v-if="c.bound" class="handoff-tag on">已接入本源</span>
                  <span v-else-if="c.consume_mode === 'landing'" class="handoff-tag">消费其它源</span>
                  <span v-else class="handoff-tag">现场重抓</span>
                  <span v-if="!c.source_ids.length" class="handoff-tag">无采集源</span>
                  <span v-if="!c.bound && c.has_schedule" class="handoff-tag warn">有定时</span>
                  <button v-if="store.canManageTemplates && !c.bound"
                          class="btn btn-ghost btn-sm" :disabled="busyBind === c.id" @click="doBind(c)">
                    <span v-if="busyBind === c.id" class="spinner"></span><span v-else>接入</span>
                  </button>
                  <button v-else-if="store.canManageTemplates && c.bound"
                          class="btn btn-ghost btn-sm" :disabled="busyBind === c.id" @click="doUnbind(c)">
                    <span v-if="busyBind === c.id" class="spinner"></span><span v-else>解除</span>
                  </button>
                </div>
              </div>
            </div>
          </template>
          <InlineErr :msg="hoErr.err" @close="hoErr.clear" />
        </section>
      </template>
    </template>

    <!-- ③ 两态共用：**用已有提取配置直接建任务**。
         配置（模板）本身不能当消费者 —— 需要「配置 + 模型 + 数据源」才是一条可跑的任务，
         所以这里把缺的两样（模型、数据源=本源）就地补齐，⛔ 不再让用户跳去提取模块走 4 步。 -->
    <section v-if="outputMode === 'db' && manage" class="handoff-sec">
      <div class="handoff-sec-h">
        <span>用配置新建任务</span>
        <span class="handoff-sec-meta">一次可勾多个</span>
        <!-- 新标签页打开：当前表单（含未保存的源）原样留在本页，⛔ 不需要先保存 -->
        <a class="handoff-sec-link" :href="configsHref" target="_blank">管理配置 →</a>
      </div>
      <div v-if="link.error" class="handoff-err">{{ link.error }}</div>
      <div v-else-if="!link.loaded" class="handoff-none">加载中…</div>
      <div v-else-if="!link.configs.length" class="handoff-empty">
        还没有<b>启用中</b>的提取配置 —— 字段与提示词在「智能提取 → 提取配置」里定义。
        <a :href="configsHref" target="_blank">去建配置 →</a>
      </div>
      <template v-else>
        <div class="handoff-new">
          <select class="handoff-new-sel" v-model="newModelId">
            <option value="">选择模型…</option>
            <option v-for="m in link.models" :key="m.id" :value="m.id">{{ m.name }}</option>
          </select>
          <input class="handoff-new-name" v-model="newTaskName"
                 :placeholder="sourceName ? `任务名前缀（留空 = ${sourceName} · 配置名）` : '任务名前缀（留空 = 配置名）'" />
          <button class="btn btn-primary btn-sm" :disabled="!canCreateFromCfg || busyCreate"
                  @click="doCreateFromCfg">
            <span v-if="busyCreate" class="spinner"></span>
            <span v-else>{{ createLabel }}</span>
          </button>
        </div>
        <input v-if="link.configs.length > 6" class="handoff-search" v-model="cfgQuery"
               placeholder="按配置名搜索…" />
        <!-- 可一次勾多个：一条任务 = 一个配置 + 模型；同一模型下批量建，名称自动带配置名 -->
        <div class="handoff-list">
          <div v-for="c in cfgList" :key="c.id" class="handoff-cand">
            <label class="handoff-cand-pick">
              <!-- 输出没落库时**连勾选也不让**：勾了却建不出任务，等于骗用户"配好了" -->
              <input type="checkbox" :checked="pickCfgIds.includes(c.id)"
                     :disabled="!store.canManageTemplates || outputMode !== 'db'"
                     @change="toggleCfg(c.id)" />
              <span class="handoff-cand-name">{{ c.name }}</span>
            </label>
            <div class="handoff-cand-meta">
              <span class="handoff-tag">{{ c.field_count || 0 }} 字段</span>
              <span class="handoff-tag">{{ c.rule_type === 'mapping' ? '映射' : '直取' }}</span>
            </div>
          </div>
        </div>
        <div v-if="cfgQuery.trim() && !cfgList.length" class="handoff-none">没有匹配的配置。</div>
        <!-- 新建源时任务要等源拿到 id 才能建：先在这里登记，父组件保存后补做 -->
        <div v-if="pendingCreate && pendingCreate.length" class="handoff-staged">
          <span>保存时创建 {{ pendingCreate.length }} 个：</span>
          <b v-for="it in pendingCreate" :key="it.config_id" class="handoff-staged-item">{{ it.name }}</b>
          <button class="btn btn-ghost btn-sm" @click="clearPendingCreate">清空</button>
        </div>
        <div v-if="!store.canManageTemplates" class="handoff-note">
          需要管理员权限。
        </div>
        <div v-else class="handoff-note">
          新任务采用提取模块默认参数（模型并发 5 · 超时 120 秒 · 失败重试 1 次），不带定时，由本源触发。
        </div>
        <InlineErr :msg="createErr.err" @close="createErr.clear" />
      </template>
    </section>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch, onMounted } from 'vue'
import { useSourceStore } from '../stores/sources.js'
import { useConfirmStore } from '../stores/confirm.js'
import { useActionError } from '../utils/actionError.js'
import { hoStatus, canReplayRow, handoffWindowText, landingTaskHref, handoffTaskName } from '../utils/handoff.js'
import InlineErr from './InlineErr.vue'

const props = defineProps({
  sourceId: { type: String, default: '' },
  // 源是否能真的跑（已审批 + 已启用）。未满足时联动**不会触发**，必须如实说
  sourceRunnable: { type: Boolean, default: true },
  // 新建态：用户先勾好的提取任务 id（由父组件在保存后补做绑定）
  pending: { type: Array, default: () => [] },
  // 本源名字（建任务的默认名）与输出配置（target_table / mode）——
  // target_table 决定提取结果表建议名；mode≠db 时后端会 400，先讲清楚
  sourceName: { type: String, default: '' },
  targetTable: { type: String, default: '' },
  outputMode: { type: String, default: 'db' },
  // 新建态：用户先选好的若干「配置 + 模型」，保存源后由父组件批量建任务（还拿不到 sourceId）
  pendingCreate: { type: Array, default: () => [] },
  // 是否展示「接入已有任务 / 用配置新建任务」这类**改配置**的入口：
  // 详情页只看本源绑定了什么（manage=false），编辑/新建向导才给操作面。
  manage: { type: Boolean, default: true },
})
const emit = defineEmits(['update:pending', 'update:pendingCreate', 'edit'])

const store = useSourceStore()
const confirm = useConfirmStore()
const hoErr = useActionError()
const winErr = useActionError()
const createErr = useActionError()
const ho = computed(() => store.handoffInfo)
const cand = computed(() => store.candidateTasks)
const link = computed(() => store.linkOptions)

/* 「用已有配置新建任务」：配置只是模板，任务 = 配置 + 模型 + 数据源 ⇒ 缺的两项在这里补。
   一次可勾多个配置（**同一模型**），名称自动带配置名 —— 14 个配置逐个点一遍太啰嗦。 */
const pickCfgIds = ref([])
const newModelId = ref('')
const newTaskName = ref('')
const cfgQuery = ref('')
const busyCreate = ref(false)
const cfgOf = id => (link.value.configs || []).find(c => c.id === id) || null
const _hitCfg = c => {
  const s = cfgQuery.value.trim().toLowerCase()
  return !s || String(c.name || '').toLowerCase().includes(s)
}
const cfgList = computed(() => (link.value.configs || []).filter(_hitCfg))
const canCreateFromCfg = computed(() => !!store.canManageTemplates && pickCfgIds.value.length > 0
  && !!newModelId.value && props.outputMode === 'db')
const createLabel = computed(() => {
  const n = pickCfgIds.value.length
  if (props.sourceId) return n ? `创建 ${n} 个并接入` : '创建并接入'
  return n ? `把 ${n} 个加入本次创建` : '加入本次创建'
})

function toggleCfg(id) {
  const cur = pickCfgIds.value.slice()
  const i = cur.indexOf(id)
  if (i >= 0) cur.splice(i, 1)
  else cur.push(id)
  pickCfgIds.value = cur
}

/* 名称口径只有一份（utils/handoff.js::handoffTaskName），⛔ 别在这里再拼第二套 */
function taskNameFor(c) {
  return handoffTaskName({
    prefix: newTaskName.value, sourceName: props.sourceName, configName: c.name,
  })
}

function clearPendingCreate() {
  emit('update:pendingCreate', [])
}

async function doCreateFromCfg() {
  if (!canCreateFromCfg.value) return
  const items = pickCfgIds.value.map(cfgOf).filter(Boolean).map(c => ({
    config_id: c.id, model_id: newModelId.value, name: taskNameFor(c),
  }))
  if (!items.length) return
  // 新建源还没有 id：登记下来，父组件保存拿到 id 后建任务（⛔ 不能在这里发 POST）
  if (!props.sourceId) {
    emit('update:pendingCreate', items)
    pickCfgIds.value = []
    newTaskName.value = ''
    return
  }
  busyCreate.value = true
  const errs = []
  try {
    // 逐个建：一个失败不该挡住其余（配置之间互不依赖）
    for (const it of items) {
      try {
        await store.createLandingTask({
          sourceId: props.sourceId, configId: it.config_id,
          modelId: it.model_id, name: it.name, targetTable: props.targetTable,
        })
      } catch (e) {
        errs.push(`${it.name}：${e.message || '失败'}`)
      }
    }
    pickCfgIds.value = []
    newTaskName.value = ''
    await Promise.all([store.loadHandoffs(props.sourceId), store.loadCandidateTasks()])
    // 成功不弹右下角提示：面板自身已刷新（任务出现在「已接入」列表里），
    // 再弹一条只是噪音；失败仍走面板内联 `createErr`（要说明是哪几个失败）。
    if (errs.length) createErr.set(new Error(errs.join('；')), `${errs.length} 个任务创建失败`)
  } finally {
    busyCreate.value = false
  }
}

/* 候选清单 = **全平台「数据源=公网爬取」的提取任务** ⇒ 任务一多就是一片噪声。
   给搜索 + 列表 5 行高内部滚动（`.handoff-list`），⛔ 不再按条数截断 ——
   截断会让"明明有这个任务却搜不到/滚不到"，而滚动已经解决了高度问题。 */
const pendingQuery = ref('')
const bindQuery = ref('')
const _hit = (c, q) => {
  const s = String(q || '').trim().toLowerCase()
  if (!s) return true
  return String(c.name || '').toLowerCase().includes(s) || String(c.id).toLowerCase().includes(s)
}
const pendingList = computed(() => cand.value.items.filter(c => _hit(c, pendingQuery.value)))
const bindList = computed(() => ho.value.candidates.filter(c => _hit(c, bindQuery.value)))

/* 空态深链 = 新建一个消费本源的落地任务（需要选提取配置/模型 ⇒ 只能去提取侧） */
const newTaskHref = computed(() => (props.sourceId ? landingTaskHref(props.sourceId) : '/extraction'))
/* 模版（= 提取配置）管理页：`?tab=configs` 由提取前端 `stores/app.js` 解析。
   ⚠️ 一律 `target="_blank"` —— 本页可能是**还没保存**的源配置向导，就地跳转会丢掉全部填写；
   开新标签页则两边互不影响，⛔ 不要为此加「自动保存草稿」（新建源还没有 id，存不了）。 */
const configsHref = '/extraction?tab=configs'

const windowText = computed(() => handoffWindowText(store.handoffInfo.window))

function togglePending(c) {
  const cur = props.pending.slice()
  const i = cur.indexOf(c.id)
  if (i >= 0) cur.splice(i, 1)
  else cur.push(c.id)
  emit('update:pending', cur)
}

const editingWindow = ref(false)
const busyWindow = ref(false)
const busyBind = ref('')
const winDraft = reactive({ min_batch: 20, min_wait_seconds: 300 })
function startEditWindow() {
  if (!editingWindow.value) {
    const w = store.handoffInfo.window || {}
    winDraft.min_batch = Number(w.min_batch) || 20
    winDraft.min_wait_seconds = Number.isFinite(Number(w.min_wait_seconds)) ? Number(w.min_wait_seconds) : 300
  }
  editingWindow.value = !editingWindow.value
}
async function saveWindow() {
  busyWindow.value = true
  try {
    await store.setHandoffWindow({
      min_batch: Number(winDraft.min_batch),
      min_wait_seconds: Number(winDraft.min_wait_seconds),
    })
    await store.loadHandoffs(props.sourceId)
    editingWindow.value = false
  } catch (e) {
    winErr.set(e, '保存合批窗口失败')
  } finally {
    busyWindow.value = false
  }
}

async function doBind(c) {
  const ok = await confirm.ask({
    title: `接入「${c.name || c.id}」`,
    message: '接入后该任务改为「消费已落库数据」：由本源的真·新增行触发，不再自己抓取。'
      + (c.has_schedule ? '\n该任务原有的定时调度会被清掉（事件 + 日历双触发会成倍消耗模型成本）。' : '')
      + (props.sourceRunnable ? '' : '\n本源尚未审批/启用，联动要等审批通过并启用后才会触发。'),
    confirmText: '接入',
  })
  if (!ok) return
  busyBind.value = c.id
  try {
    await store.bindConsumer(props.sourceId, c.id)
    await store.loadHandoffs(props.sourceId)
  } catch (e) {
    hoErr.set(e, '接入失败')
  } finally {
    busyBind.value = ''
  }
}

async function doUnbind(c) {
  const last = (c.source_ids || []).filter(id => id !== props.sourceId).length === 0
  const ok = await confirm.ask({
    title: `解除「${c.name || c.id}」`,
    message: '解除后本源不再触发该任务，已产生的回执保留。'
      + (last ? '\n这是它唯一的采集源：解除后该任务没有任何数据源，需要重新配置才能再跑。' : ''),
    danger: true, confirmText: '解除',
  })
  if (!ok) return
  busyBind.value = c.id
  try {
    await store.unbindConsumer(props.sourceId, c.id)
    await store.loadHandoffs(props.sourceId)
  } catch (e) {
    hoErr.set(e, '解除失败')
  } finally {
    busyBind.value = ''
  }
}

async function doReplay(h) {
  let confirmDone = false
  if (h.status === 'done') {
    const ok = await confirm.ask({
      title: `重放回执 #${h.id}`,
      message: '该回执已提取成功。重放会重新提取，并覆盖结果表同 source_ref 的行。继续？',
      danger: true, confirmText: '重放覆盖',
    })
    if (!ok) return
    confirmDone = true
  }
  try {
    await store.replayHandoff(h.id, confirmDone)
    await store.loadHandoffs(props.sourceId)
  } catch (e) {
    hoErr.set(e, '重放失败')
  }
}

function refresh() {
  // 每次挂载都拉一遍：配置/模型可能刚在提取模块里改过；并发由 store 合并
  if (props.sourceId) store.loadHandoffs(props.sourceId)
  else store.loadCandidateTasks()
  // 详情页不展示接入/新建入口 ⇒ 不拉候选任务与配置模型（省两次请求，也不制造无用的空状态）
  if (props.manage) store.loadLinkOptions(true)
}
onMounted(refresh)
watch(() => props.sourceId, refresh)
</script>
