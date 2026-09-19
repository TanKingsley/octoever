<template>
  <!-- 采集源告警总览 —— 爬虫模块的「告警通知」子页首屏。

       🔴 **为什么不是一张规则表。** `/alerts` 原先那张「规则」屏读的是 `alert_rules`，由
       `alerts/trigger.py` **对提取任务求值**（task.config_id / total_count / status）——
       它天生只属于提取。爬虫告警是**另一套机制**：按采集源配在 `source["alerts"]["rules"]`
       （`crawl/source_store.py _normalize_alert_rules`，事件 task_failed / anticrawl_pause /
       quality，外加走 `source["drift"]` 的漂移），由 `crawl/alerts_rules.py alert_rule_spec`
       门控，从 `crawl/{runner,drift,quality}.py` 发出。所以给爬虫看提取的规则表是**错位的**，
       这里换成「一行一个采集源」的总览。

       **零后端改动**：数据来自 `GET /api/v1/alerts/targets`（`channel` 是**可选**参数），
       过滤 `module === 'crawl'` 后按 `target_id` 分组即可。该端点每行已经带齐
       target_id / event / channels / audience / subscribed / last / condition。 -->
  <div>
    <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:12px;color:var(--c-text-muted);padding:0 2px 10px;">
      <span>共 <b style="color:var(--c-text);">{{groups.length}}</b> 个采集源</span>
      <span v-if="groups.length">·</span>
      <span v-if="groups.length">已开启告警 <b style="color:var(--c-text);">{{configuredCount}}</b> 个</span>
      <span style="flex:1;"></span>
      <button class="btn btn-xs" @click="load" :disabled="loading" style="height:24px;font-size:10px;"><span v-html="app.icons.reload" style="width:12px;height:12px;display:inline-flex;vertical-align:-2px;margin-right:3px;"></span>刷新</button>
    </div>

    <!-- 今天的**常态**是「有源、一个都没配」。这里刻意用一条平静的横幅而不是八爪鱼空状态：
         章鱼那 14 句台词全是「0 条规则」，说的是**这个租户一条规则都没有**，语义不对
         （爬虫这边规则是逐源配的，源本身好端端地跑着）。而且它是运行时模板组件，
         爬虫这份构建刻意不带运行时编译器（见 vite.config.js 注释）。 -->
    <div v-if="groups.length && !configuredCount" class="banner-line">
      <span v-html="app.icons.info" style="opacity:.7;vertical-align:-3px;margin-right:6px;"></span>
      还没有采集源开启告警。告警是<b>按源</b>配置的：采集源管理 → 编辑 → ⑥ 告警。
      <button class="btn btn-xs" style="margin-left:10px;height:22px;font-size:10px;" @click="go('/sources')">去采集源管理</button>
    </div>

    <div v-if="loading && !groups.length" class="empty-fill" style="padding:24px;">正在加载…</div>
    <div v-else-if="!groups.length" class="empty-fill">
      <span v-html="app.icons.database" style="width:34px;height:34px;display:inline-flex;opacity:.3;margin-bottom:12px;"></span>
      <div style="font-size:13px;font-weight:600;margin-bottom:4px;">还没有采集源</div>
      <div style="font-size:11px;margin-bottom:16px;">告警是挂在采集源上的，先建一个源</div>
      <a href="javascript:void(0)" @click="go('/sources')">去采集源管理</a>
    </div>

    <div v-else class="card fill">
      <div class="table-wrap" style="flex:1;min-height:0;overflow:auto;">
        <table>
          <thead><tr>
            <th style="width:200px;">采集源</th>
            <th style="width:280px;">触发事件</th>
            <th style="width:140px;">通知渠道</th>
            <th style="width:130px;">接收人</th>
            <th style="width:150px;">最近投递</th>
            <th style="width:180px;text-align:center;">操作</th>
          </tr></thead>
          <tbody>
            <tr v-for="g in groups" :key="g.id">
              <td>
                <div style="font-weight:600;font-size:12px;max-width:190px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" :title="g.name">{{g.name}}</div>
                <div v-if="!g.enabled" style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">已停用（调度不会跑，告警自然也不会发）</div>
              </td>
              <td>
                <span v-for="(e, i) in g.events" :key="i" class="ev-chip" :title="e">{{e}}</span>
              </td>
              <td>
                <span v-if="g.channels.length" style="font-size:11px;">{{g.channels.map(chanName).join('、')}}</span>
                <span v-else class="muted-pill">未配置</span>
              </td>
              <td style="font-size:11px;color:var(--c-text-muted);">{{audienceLabel(g.audience)}}</td>
              <td>
                <span v-if="g.last" style="display:inline-flex;align-items:center;gap:5px;font-size:11px;">
                  <span style="display:inline-block;width:7px;height:7px;border-radius:50%;" :style="{background:lastDot(g.last.status)}"></span>
                  <span :title="g.last.error || ''">{{(g.last.at||'').slice(0,16)}}</span>
                </span>
                <span v-else style="font-size:11px;color:var(--c-text-muted);" :title="NO_LAST_TIP">—</span>
              </td>
              <td style="text-align:center;" @click.stop>
                <div class="btn-group" style="gap:4px;justify-content:center;">
                  <button class="btn btn-xs" :style="g.subscribed?{color:'var(--c-accent)',borderColor:'var(--c-accent)'}:{}"
                          @click="toggleSub(g)" :title="g.subscribed?'已订阅：该源的告警会额外通知你本人（点击取消）':'订阅：该源的告警额外通知你本人'">
                    <span v-html="app.icons.star" style="width:12px;height:12px;display:inline-flex;vertical-align:-2px;"></span>
                  </button>
                  <button v-if="canEdit" class="btn btn-xs" @click="configure(g)">配置告警</button>
                  <span v-else style="font-size:10px;color:var(--c-text-muted);">只读</span>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { useUiStore } from '../stores/ui.js'
import { go } from '../router.js'

const app = useAppStore()
const store = useSourceStore()
const ui = useUiStore()

const rows = ref([])
const channels = ref([])
const loading = ref(false)
const canEdit = computed(() => store.canEdit)

/* 「最近投递」恒为空时给的解释。**绝不能写「从未触发」** —— 那是把一个数据索引的缺口
   说成了「这条告警没响过」。真实原因是 `crawl/runner.py:612` 那里
   `task_id=str(run_id)`（数字轮次 id，**不是** source id），而 `_history_index` 是
   按 (`rule_id`, `task_id`) 反查的 —— 见 `routes_alerts.py _hits` 的注释。 */
const NO_LAST_TIP = '暂无可回查的投递记录。注：「定时任务终局失败」不写历史索引（记的是轮次 id，回查不到源），所以它永远为空。'

const groups = computed(() => {
  /* 一行一个采集源 —— 后端是**一源多行**（每事件一行；存量源只发一行且 event === ''）。
     分组的三个坑都在下面：event '' 要折成一枚 chip、channels 取并集、last 取最大。 */
  const by = new Map()
  for (const t of rows.value) {
    if (t.module !== 'crawl') continue
    let g = by.get(t.target_id)
    if (!g) { g = { id: t.target_id, name: t.name, enabled: true, rows: [] }; by.set(t.target_id, g) }
    g.rows.push(t)
    if (!t.enabled) g.enabled = false
  }
  const out = []
  for (const g of by.values()) {
    /* 事件：**直接渲染后端给的 `condition`**，不在前端另立一张 event → 中文的表 ——
       「前端不镜像后端判断」是本仓的红线（同一个词在两处各写一遍必然漂移）。
       存量源（`alerts.rules` 空/缺失）后端只发一行且 `event === ''`，condition 已经是
       「全部事件（旧式配置，三事件共用一条渠道）」—— 照显即可，**别**当第四个事件处理。 */
    g.events = g.rows.map(r => r.condition || r.event || '—')
    g.channels = [...new Set(g.rows.flatMap(r => r.channels || []))]
    g.audience = (g.rows.find(r => r.audience) || {}).audience || ''
    const lasts = g.rows.map(r => r.last).filter(Boolean)
    g.last = lasts.length ? lasts.reduce((a, b) => ((a.at || '') >= (b.at || '') ? a : b)) : null
    g.subscribed = g.rows.some(r => r.subscribed)
    out.push(g)
  }
  out.sort((a, b) => String(a.name).localeCompare(String(b.name), 'zh'))
  return out
})

const configuredCount = computed(() => groups.value.filter(g => g.channels.length).length)

function chanName(t) {
  const c = channels.value.find(x => x.type === t)
  return (c && c.name) || t
}
function audienceLabel(a) {
  if (a === 'tenant') return '仅租户级渠道'
  if (a === 'user') return '订阅者 + 发起人'
  return '—'
}
function lastDot(s) { return s === 'success' ? '#10b981' : s === 'failed' ? '#ef4444' : '#f59e0b' }

async function load() {
  loading.value = true
  try {
    // 不带 channel = 全部（该参数在 routes_alerts.py 是 Query("")，可选）。
    const j = await (await app.api('/api/v1/alerts/targets')).json()
    rows.value = j.targets || []
  } catch (e) {
    rows.value = []   // 静默：403 由外壳的准入闸门先挡住，其它失败给空表（空状态自会说明）
  } finally { loading.value = false }
}
async function loadChannels() {
  // 只为把渠道 type 翻成人话 —— **不**在这里编辑任何渠道配置（渠道的家在门户「系统配置」/ 用户中心）。
  try {
    const j = await (await app.api('/api/v1/alerts/channels')).json()
    channels.value = (j.channels || []).filter(c => c && c.type)
  } catch (e) { /* 拿不到就回落显示 type 本身，不影响主表 */ }
}

/* 订阅是**纯个人行为**（后端把 user_id 钉死成当前登录用户）。
   成功后整表重拉而不是本地翻标记 —— `subscribed` 是服务端算好的，本地翻转就是第二份会漂移的实现。 */
async function toggleSub(g) {
  try {
    if (g.subscribed) {
      await app.api('/api/v1/alerts/subscriptions?target_type=source&target_id=' + encodeURIComponent(g.id), { method: 'DELETE' })
      app.t('已取消订阅', 'success')
    } else {
      await app.api('/api/v1/alerts/subscriptions', { method: 'POST', body: { target_type: 'source', target_id: g.id } })
      app.t('已订阅，该采集源的告警将额外通知你本人', 'success')
    }
    load()
  } catch (e) { app.t(e.message || '操作失败', 'error') }
}

/* 行 → 该源的告警配置。
   ⚠️ 这里**没有**现成的深链：告警是源表单向导的第 ⑥ 步（`SourceFormModal` 的 `STEPS[5]`），
   由 `activeStep` 驱动、本身没有跳转入口。所以走 `ui.formStep`（v0.96 新增）→ `initialStep` prop。
   源不在 store 里（列表还没加载完 / 已被删）就退回源详情页，**不给死路**。 */
function configure(g) {
  const src = store.sources.find(s => s.id === g.id)
  if (!src) { go('/sources/' + g.id); return }
  ui.open('form', { editing: src, step: 5 })
}

onMounted(() => { load(); loadChannels() })
defineExpose({ load })
</script>

<style scoped>
/* 「触发事件」chip。条件文本会很长（漂移那条带阈值/连续次数），所以**封顶宽度 + 省略号**，
   全文挂在 title 上 —— 让长文本把整列撑开会把右边的「操作」列挤没。 */
.ev-chip{display:inline-block;max-width:250px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  vertical-align:middle;font-size:10px;padding:2px 8px;border-radius:10px;margin:1px 3px 1px 0;
  background:var(--c-accent-light);color:var(--c-accent);}
.muted-pill{font-size:10px;padding:2px 8px;border-radius:10px;
  background:color-mix(in srgb,var(--c-text-muted) 12%,transparent);color:var(--c-text-muted);}
.banner-line{display:flex;align-items:center;flex-wrap:wrap;font-size:12px;padding:9px 14px;margin-bottom:12px;
  border-radius:8px;border:1px dashed var(--c-border);background:var(--c-surface);color:var(--c-text-secondary);}
</style>
