<template>
  <div class="modal-overlay" :class="{ open }" @click.self="$emit('close')">
    <div class="modal-box settings-box">
      <div class="settings-header">
        <h2>⚙️ 系统配置 <button class="modal-close" @click="$emit('close')">✕</button></h2>
        <div class="settings-tabs">
          <button v-for="t in tabs" :key="t.key" @click="switchTab(t.key)"
            :class="{ active: tab === t.key }" :title="t.label">{{ t.icon }}</button>
        </div>
      </div>
      <div v-if="loading" class="loading"><span class="spinner" /></div>
      <div v-else class="settings-body">

        <!-- LLM Tab -->
        <div v-if="tab==='llm'" class="tab-content">
          <div class="card"><div class="card-title">🔑 API 连接</div>
            <div class="grid-2">
              <div><label class="lbl">Provider</label><select v-model="cfg.llm_provider" class="inp"><option value="openai">OpenAI / 兼容</option><option value="anthropic">Anthropic</option></select></div>
              <div><label class="lbl">Base URL</label><input v-model="cfg.openai_base_url" class="inp" /></div>
              <div class="span-2"><label class="lbl">API Key</label><input v-model="cfg.openai_api_key" type="password" class="inp" /></div>
            </div>
            <button @click="testLLM" :disabled="testing" class="btn-test">{{ testing?'⏳':'🔌' }} 测试 LLM 连接</button>
            <div v-if="llmMsg" class="msg" :class="msgClass(llmMsg)">{{ llmMsg }}</div>
          </div>
          <div class="card"><div class="card-title">🧠 模型选择</div>
            <div class="grid-2">
              <div><label class="lbl">主模型</label><input v-model="cfg.sql_gen_model" class="inp" /></div>
              <div><label class="lbl">轻量模型</label><input v-model="cfg.light_model" class="inp" /></div>
            </div>
          </div>
        </div>

        <!-- DB Tab -->
        <div v-if="tab==='db'" class="tab-content">
          <div class="card"><div class="card-title">🗄️ 连接信息</div>
            <div class="grid-3">
              <div><label class="lbl">类型</label><select v-model="cfg.db.db_type" class="inp"><option value="sqlite">SQLite</option><option value="mysql">MySQL</option><option value="postgresql">PostgreSQL</option><option value="oracle">Oracle</option><option value="mssql">MSSQL</option></select></div>
              <template v-if="!isSQLite">
                <div><label class="lbl">主机</label><input v-model="cfg.db.db_host" class="inp" /></div>
                <div><label class="lbl">端口</label><input v-model="cfg.db.db_port" class="inp" /></div>
                <div><label class="lbl">用户名</label><input v-model="cfg.db.db_user" class="inp" /></div>
                <div><label class="lbl">密码</label><input v-model="cfg.db.db_pass" type="password" class="inp" /></div>
              </template>
              <div><label class="lbl">{{ isSQLite?'文件路径':'数据库名' }}</label><input v-model="cfg.db.db_name" class="inp" /></div>
            </div>
          </div>
          <div><label class="lbl">连接串预览</label><input :value="dbPreview" disabled class="inp preview" /></div>
          <button @click="testConnection" :disabled="testing" class="btn-test">{{ testing?'⏳':'🔌' }} 测试连接</button>
          <div v-if="testMsg" class="msg" :class="msgClass(testMsg)">{{ testMsg }}</div>
        </div>

        <!-- Advanced Tab -->
        <div v-if="tab==='other'" class="tab-content">
          <div class="card"><div class="card-title">Embedding</div>
            <div class="grid-2">
              <div><label class="lbl">Provider</label><select v-model="cfg.embedding_provider" class="inp"><option value="local">本地</option><option value="openai">OpenAI</option></select></div>
              <div><label class="lbl">Model <span class="warn">⚠ 改后重启</span></label><input v-model="cfg.embedding_model" class="inp" /></div>
            </div>
          </div>
          <div class="card"><div class="card-title">⚡ 缓存与性能</div>
            <div class="grid-3">
              <div><label class="lbl">语义缓存</label><select v-model="cfg.cache_enabled" class="inp"><option value="true">启用</option><option value="false">禁用</option></select></div>
              <div><label class="lbl">相似度</label><input v-model="cfg.cache_similarity_threshold" class="inp" /></div>
              <div><label class="lbl">超时(s)</label><input v-model="cfg.sql_timeout" class="inp" /></div>
              <div><label class="lbl">最大行数</label><input v-model="cfg.max_result_rows" type="number" min="1" max="5000" class="inp" /></div>
            </div>
          </div>
        </div>

      </div>
      <div class="settings-footer">
        <span class="msg" :class="msgClass(msg)">{{ msg }}</span>
        <button class="btn btn-primary" @click="save" :disabled="loading">💾 保存配置</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'

const props = defineProps({ open: Boolean })
const emit = defineEmits(['close'])

const cfg = ref({ db: { db_type: 'sqlite', db_host: '', db_port: '', db_user: '', db_pass: '', db_name: '' } })
const loading = ref(false), msg = ref(''), tab = ref('llm')
const testMsg = ref(''), llmMsg = ref(''), testing = ref(false)

const tabs = [
  { key: 'llm', label: 'LLM', icon: '🤖' },
  { key: 'db', label: '数据库', icon: '🗄️' },
  { key: 'other', label: '高级', icon: '🔧' },
]

function switchTab(k) { tab.value = k }

const isSQLite = computed(() => (cfg.value.db || {}).db_type === 'sqlite')

const dbPreview = computed(() => {
  const d = cfg.value.db || {}; if (!d.db_type) return ''
  if (d.db_type === 'sqlite') return d.db_name ? 'sqlite:///' + d.db_name : ''
  const dr = { mysql: 'pymysql', postgresql: 'psycopg2', oracle: 'oracledb', mssql: 'pyodbc' }[d.db_type] || ''
  const p = dr ? d.db_type + '+' + dr : d.db_type
  const parts = []
  if (d.db_user) parts.push(d.db_user + (d.db_pass ? ':***' : '') + '@')
  if (d.db_host) parts.push(d.db_host)
  if (d.db_port) parts.push(':' + d.db_port)
  if (d.db_name) parts.push('/' + d.db_name)
  return parts.length > 0 ? p + '://' + parts.join('') : p + '://'
})

function msgClass(s) { return s.includes('✅') ? 'msg-ok' : s.includes('❌') ? 'msg-err' : '' }

async function load() {
  loading.value = true
  try { const r = await fetch('/api/v1/admin/config'); const d = await r.json(); cfg.value = d.config || {}; if (!cfg.value.db) cfg.value.db = { db_type: 'sqlite', db_host: '', db_port: '', db_user: '', db_pass: '', db_name: '' } } catch (e) { }
  loading.value = false
}

async function save() {
  loading.value = true; msg.value = ''
  try {
    const r = await fetch('/api/v1/admin/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cfg.value) })
    const d = await r.json()
    msg.value = d.status === 'ok' ? '✅ 已保存，部分配置需重启生效' : '❌ 保存失败'
  } catch (e) { msg.value = '❌ 网络错误' }
  loading.value = false
}

async function testLLM() {
  testing.value = true; llmMsg.value = '⏳ 测试中...'
  try { const r = await fetch('/api/v1/admin/test-llm', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cfg.value) }); const d = await r.json(); llmMsg.value = d.ok ? '✅ 成功! 响应: ' + d.response : '❌ ' + (d.error || '失败') } catch (e) { llmMsg.value = '❌ 网络错误' }
  testing.value = false
}

async function testConnection() {
  testing.value = true; testMsg.value = '⏳'
  try { const r = await fetch('/api/v1/admin/test-db', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ db: cfg.value.db }) }); const d = await r.json(); testMsg.value = d.ok ? '✅ 连接成功! ' + (d.tables || []).length + ' 表' : '❌ ' + (d.error || '失败') } catch (e) { testMsg.value = '❌ 网络错误' }
  testing.value = false
}

onMounted(() => { if (props.open) load() })
</script>

<style scoped>
.settings-box { max-width: 640px; max-height: 85vh; overflow-y: auto; padding: 0; }
.settings-header { padding: 16px 20px 0; }
.settings-header h2 { margin-bottom: 8px; }
.settings-tabs { display: flex; gap: 2px; margin-top: 8px; flex-wrap: wrap; }
.settings-tabs button { flex: 1; padding: 8px 0; border: none; background: transparent; border-bottom: 2px solid transparent; cursor: pointer; color: var(--text-muted); font-size: 13px; }
.settings-tabs button.active { background: var(--surface); border-bottom-color: var(--primary); color: var(--primary); }
.settings-body { padding: 16px 20px; background: var(--bg); min-height: 200px; }
.tab-content { display: flex; flex-direction: column; gap: 8px; }
.card { background: var(--surface); padding: 12px; border-radius: 8px; }
.card-title { font-weight: 600; margin-bottom: 6px; }
.loading { padding: 40px; text-align: center; }
.settings-footer { padding: 12px 20px; background: var(--surface); border-top: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
.inp { width: 100%; padding: 5px; border: 1px solid var(--border); border-radius: 4px; font-size: 12px; background: var(--bg); color: var(--text); outline: none; }
.inp:focus { border-color: var(--primary); }
.lbl { font-size: 10px; color: var(--text-muted); display: block; margin-bottom: 2px; }
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.grid-3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; }
.span-2 { grid-column: 1 / -1; }
.btn-test { margin-top: 6px; width: 100%; padding: 6px; border: 1px solid var(--primary); border-radius: 4px; background: var(--surface); color: var(--primary); cursor: pointer; }
.msg { font-size: 11px; }
.msg-ok { color: var(--success); }
.msg-err { color: var(--danger); }
.preview { background: var(--bg); color: var(--text-dim); font-size: 11px; }
.warn { color: var(--warning); font-size: 9px; font-weight: 600; }
</style>
