<template>
  <div class="pd-mask" v-escape="onClose" @click.self="onClose">
    <div class="pd-panel" role="dialog" aria-modal="true" aria-label="试抓预览调试工作台">
      <!-- 顶栏 -->
      <div class="pd-head">
        <div class="pd-head-l">
          <span class="pd-title">试抓预览调试</span>
          <span v-if="typeLabel" class="tag status-pill pd-type" :title="'采集源类型：' + typeLabel">{{ typeLabel }}</span>
          <span class="pd-sub">小样本抓取 · 不入库 · 规则改动仅本次生效</span>
        </div>
        <div class="pd-head-r">
          <div class="pd-seg" role="tablist" aria-label="抓取模式">
            <button type="button" :class="{ active: mode === 'static' }" @click="mode = 'static'">轻量静态</button>
            <button type="button" class="gated" disabled title="浏览器完整渲染通道待二期接入（B轮快照接口合入后开启）">浏览器渲染<span class="pd-tt">二期</span></button>
          </div>
          <div v-if="staleRules" class="pd-stale" :title="auto ? '规则已改动，稍后自动重抓…' : '右侧规则已改动，结果仍对应上次规则，点「重新抓取」更新'">
            <span v-html="app.icons.alert"></span>待重抓
          </div>
          <div class="pd-state" :class="status">
            <span v-if="status === 'running'" class="spinner"></span>{{ stateText }}
          </div>
          <button class="btn btn-primary pd-run" :disabled="running" @click="startRun">
            <span v-if="running" class="spinner"></span>
            <span v-else v-html="app.icons.refresh"></span>
            {{ result ? '重新抓取' : '开始抓取' }}
          </button>
          <button class="btn" @click="onClose">关闭</button>
        </div>
      </div>

      <!-- 错误横幅（必填缺失 / 后端 message / 语义校验失败） -->
      <div v-if="errText" class="pd-banner err">
        <span class="pd-banner-ic" v-html="app.icons.alert"></span>{{ errText }}
      </div>

      <!-- 主体：左舞台（可视化/快照）+ 右规则草稿 -->
      <div class="pd-main">
        <section class="pd-stage">
          <div class="pd-stage-head">
            <div class="pd-seg" role="tablist" aria-label="预览视图">
              <button type="button" :class="{ active: viewTab === 'viz' }" @click="viewTab = 'viz'">可视化预览</button>
              <button type="button" :class="{ active: viewTab === 'html' }" @click="viewTab = 'html'">HTML 快照</button>
            </div>
            <div v-if="result" class="pd-stage-stat">
              <span><b>{{ result.fetched }}</b> 次抓取</span><i></i><span><b>{{ result.count }}</b> 条命中</span>
            </div>
          </div>

          <div class="pd-stage-body">
            <!-- 可视化：快照通道未接入前，用「本次引擎实际命中样例」填充舞台（接入后替换为 iframe 高亮） -->
            <div v-if="viewTab === 'viz'" class="pd-feed">
              <div v-if="result && result.items && result.items.length" class="pd-feed-inner">
                <div class="pd-feed-note"><span v-html="app.icons.eye"></span> 实时渲染待快照通道接入 —— 下方为本次引擎命中的条目（引擎 parse 实抓结果）</div>
                <div v-for="(it, i) in result.items" :key="i" class="pd-feed-item">
                  <div class="pd-feed-t">{{ it.title || '（无标题）' }}</div>
                  <div class="pd-feed-u mono">{{ it.url }}</div>
                </div>
              </div>
              <div v-else class="pd-empty">
                <div class="pd-empty-ic" v-html="app.icons.eye"></div>
                <b>实时渲染预览未接入（B轮后启用）</b>
                <p class="pd-empty-p muted">{{ running ? '正在抓取…' : '页面快照通道接入后，这里将渲染目标页并高亮「条目 / 内容」选择器命中区域；当前先看下方「解析样例 + 过程日志」。' }}</p>
              </div>
            </div>
            <!-- HTML 快照：同样待快照通道回传源码 -->
            <div v-else class="pd-empty">
              <div class="pd-empty-ic" v-html="app.icons.eye"></div>
              <b>HTML 快照未接入（B轮后启用）</b>
              <p class="pd-empty-p muted">接入后将展示抓取页源码，并高亮当前选择器命中的行。</p>
            </div>
          </div>
        </section>

        <aside class="pd-rules">
          <div class="pd-rules-head">
            <div class="pd-rules-head-l">
              <b>解析规则草稿</b>
              <span class="pd-rules-note">不回写表单</span>
            </div>
            <label class="chk-row pd-auto" :title="auto ? '规则改动防抖 1.2s 后自动重抓（即改即抓）' : '关闭自动：手动点「重新抓取」'">
              <input type="checkbox" v-model="auto" />自动重抓
            </label>
          </div>
          <div class="pd-rules-fields">
            <div class="pd-rf">
              <label class="pd-lbl">条目选择器 <span class="pd-opt">列表条目链接 / 容器</span></label>
              <input class="form-input pd-mono" v-model="draft.selector" placeholder="CSS 或 XPath（// 开头）" spellcheck="false" />
              <div class="pd-note">列表页抽条目；single/api 源留空即按种子本身取内容</div>
            </div>
            <div class="pd-rf">
              <label class="pd-lbl">内容选择器 <span class="pd-opt">正文提取</span></label>
              <input class="form-input pd-mono" v-model="draft.content_selector" placeholder="CSS 或 XPath（// 开头）" spellcheck="false" />
              <div class="pd-note">如 article.main · 或 //article[@class='main']</div>
            </div>
            <div class="pd-rf">
              <label class="pd-lbl">分页选择器 <span class="pd-opt">翻页链接（留空=单页）</span></label>
              <input class="form-input pd-mono" v-model="draft.pagination" placeholder="如 a.next" spellcheck="false" />
            </div>
            <template v-if="typeKey === 'list_page'">
              <div class="pd-rf">
                <label class="pd-lbl">JSON 数据路径 <span class="pd-opt">接口列表源专用</span></label>
                <input class="form-input pd-mono" v-model="draft.data_path" placeholder="如 result.data（留空=根即数组）" spellcheck="false" />
              </div>
              <div class="pd-rf">
                <label class="pd-lbl">条目 URL 字段 <span class="pd-opt">默认 url</span></label>
                <input class="form-input pd-mono" v-model="draft.url_field" placeholder="url" spellcheck="false" />
              </div>
            </template>
            <div class="pd-rf-tip">
              <span v-html="app.icons.eye"></span>「抓取」仅按此草稿跑一次引擎解析验证，不会写入采集源配置。
            </div>
          </div>
        </aside>
      </div>

      <!-- 底部：解析样例 + 过程日志 -->
      <div class="pd-bottom">
        <section class="pd-result">
          <div class="pd-sec-head">
            <b>解析样例</b>
            <span class="pd-sec-sub muted">引擎按上方草稿规则实抓 · 样本上限 5</span>
          </div>
          <div class="pd-result-body">
            <div v-if="running" class="pd-hint"><span class="spinner"></span> 抓取中：请求目标页并跑解析，稍候…</div>
            <template v-else-if="result && result.ok">
              <div v-if="result.items && result.items.length" class="pd-list">
                <div v-for="(it, i) in result.items" :key="i" class="pd-item">
                  <div class="pd-item-t">{{ it.title || '（无标题）' }}</div>
                  <div class="pd-item-u mono">{{ it.url }}</div>
                  <div v-if="it.content" class="pd-item-c">{{ it.content }}</div>
                </div>
              </div>
              <div v-else class="pd-empty small">
                <b>0 条命中</b>
                <p class="pd-empty-p muted">检查「条目选择器」是否匹配目标页实际 DOM；若页面为 JS 动态渲染，需浏览器渲染通道（二期）。过程日志见右侧。</p>
              </div>
            </template>
            <div v-else-if="result && !result.ok" class="pd-empty small">
              <b>预览失败</b>
              <p class="pd-empty-p muted">{{ result.message || errText || '抓取失败，见右侧过程日志' }}</p>
            </div>
            <div v-else class="pd-empty small">
              <b>{{ errText ? '预览未执行' : '尚未抓取' }}</b>
              <p class="pd-empty-p muted">{{ errText ? '请先处理上方提示后重试。' : '点右上「开始抓取」按当前表单 + 规则草稿跑一次小样本。' }}</p>
            </div>
          </div>
        </section>
        <section class="pd-logs">
          <div class="pd-sec-head"><b>过程日志</b></div>
          <div class="pd-logs-body" ref="logBox">
            <div v-if="running" class="pd-hint">日志将随抓取更新…</div>
            <div v-else-if="logLines.length" class="pd-loglist">
              <div v-for="(l, i) in logLines" :key="i" class="pd-log" :class="{ warn: l.startsWith('WARN') }">{{ l }}</div>
            </div>
            <div v-else class="pd-hint muted">暂无日志</div>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, watch, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'

const props = defineProps({
  init: { type: Object, default: () => ({}) },   // 打开时快照的当前解析配置
  typeLabel: { type: String, default: '' },      // 采集源类型展示名
  typeKey: { type: String, default: '' },        // 采集源类型键（list_page 额外显示 JSON 路径字段）
  run: { type: Function, required: true },       // async (draft) => {ready:true,data} | {ready:false,missing?,reason?}
})
const emit = defineEmits(['close'])
const app = useAppStore()

/* 规则草稿：仅面板内生效，不回写父表单（父表单「保存」仍以原 parse 落库） */
const draft = reactive({
  selector: props.init.selector || '',
  content_selector: props.init.content_selector || '',
  pagination: props.init.pagination || '',
  data_path: props.init.data_path || '',
  url_field: props.init.url_field || '',
})

/* 抓取模式：轻量静态 = 当前可用；浏览器渲染通道待二期（B轮快照接口），按钮置灰 + tooltip */
const mode = ref('static')
const viewTab = ref('viz')   // viz 可视化预览 | html HTML 快照
const running = ref(false)
const status = ref('idle')   // idle | running | done | fail
const result = ref(null)     // /crawl/preview 响应 {ok, fetched, count, items, logs, message}
const errText = ref('')

const stateText = computed(() =>
  status.value === 'running' ? '抓取中…' :
  status.value === 'done' ? '完成' :
  status.value === 'fail' ? '失败' : '待抓取')
const logLines = computed(() => (result.value && result.value.logs) || [])

/* 自动重抓（防抖）：右侧规则改动即改即抓 —— PRD 静态通道的核心交互；
   必填缺失时父 run 在发请求前即返回，故自动触发零网络开销；running 中不叠加调度 */
const auto = ref(true)
let autoTimer = null
const appliedRules = ref('')          // 当前显示结果所对应的规则快照
const logBox = ref(null)
function rulesKey() {
  return [draft.selector, draft.content_selector, draft.pagination, draft.data_path, draft.url_field]
    .map(s => (s || '').trim()).join('¦')
}
const staleRules = computed(() => !!(appliedRules.value && appliedRules.value !== rulesKey()))
watch(rulesKey, () => {
  if (!auto.value || running.value) return
  clearTimeout(autoTimer)
  autoTimer = setTimeout(() => { if (!running.value) startRun() }, 1200)
})
watch(logLines, () => {
  if (logBox.value) logBox.value.scrollTop = logBox.value.scrollHeight
}, { flush: 'post' })

async function startRun() {
  if (running.value) return
  running.value = true
  status.value = 'running'
  appliedRules.value = rulesKey()   // 结果将与当前草稿规则对齐
  errText.value = ''
  try {
    const r = await props.run({ ...draft })
    if (!r || !r.ready) {
      result.value = null
      if (r && r.missing && r.missing.length) {
        errText.value = `必填未填：${r.missing.join('、')}。请关闭面板，在表单红框处补齐后重试。`
      } else {
        errText.value = (r && r.reason) || '预览未执行'
      }
      status.value = 'fail'
    } else {
      result.value = (r.data && r.data) || null
      status.value = (r.data && r.data.ok) ? 'done' : 'fail'
      if (!r.data || !r.data.ok) errText.value = (r.data && r.data.message) || '抓取失败（见右侧过程日志）'
    }
  } catch (e) {
    status.value = 'fail'
    errText.value = e.message || '抓取失败'
  } finally {
    running.value = false
    /* 运行期间规则被改动 → 结束后补一发对齐（避免结果长期对应旧规则） */
    if (auto.value && appliedRules.value !== rulesKey()) {
      clearTimeout(autoTimer)
      autoTimer = setTimeout(() => { if (!running.value) startRun() }, 400)
    }
  }
}

function onClose() { emit('close') }

/* 打开即按当前配置自动跑一次（延续旧「试抓预览」点击即抓的直觉） */
onMounted(startRun)
</script>
