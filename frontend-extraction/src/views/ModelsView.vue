<template>
  <div class="models-view">
    <div class="main-header"><div><h2>模型配置</h2><p>配置 LLM 调用参数与认证信息</p></div><button class="btn btn-primary" @click="openNew">＋ 新建模型</button></div>

    <!-- 卡片网格 -->
    <div v-if="store.items.length>0" class="model-grid">
      <div v-for="m in store.items" :key="m.id" class="model-card" :class="{selected:selectedIds.includes(m.id)}"
        :style="{background:m.last_test_ok===true?'linear-gradient(135deg,#ecfdf5,#d1fae5)':m.last_test_ok===false?'linear-gradient(135deg,#fef2f2,#fecaca)':'linear-gradient(135deg,#fff7ed,#fed7aa)',boxShadow:m.last_test_ok===true?'0 4px 16px -4px rgba(16,185,129,.2)':m.last_test_ok===false?'0 4px 16px -4px rgba(239,68,68,.2)':'0 4px 16px -4px rgba(249,115,22,.15)'}"
        @click="store.openEdit(m)">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px">
          <div style="display:flex;align-items:center;gap:8px">
            <input type="checkbox" :value="m.id" v-model="selectedIds" @click.stop>
            <span class="mode-icon" :style="{color:modeColor(m.mode)}">{{modeIcon(m.mode)}}</span>
            <span class="status-dot" :class="{ok:m.last_test_ok===true,fail:m.last_test_ok===false,untested:m.last_test_ok===undefined}"></span>
          </div>
        </div>
        <div class="card-name">{{m.name}}</div>
        <div class="card-detail">{{m.model_name||'未设置模型'}}</div>
        <div style="font-size:11px;color:#6b7280;margin-top:4px">{{m.mode}} · {{m.base_url?m.base_url.slice(0,40)+'...':'未配置'}}</div>
        <div v-if="store.testing===m.id" class="test-status testing">⏳ 测试中...</div>
        <div v-else-if="store.testResult&&store.lastTestId===m.id" :class="['test-status',store.testResult.status]">
          {{store.testResult.status==='success'?'✅ '+store.testResult.message+' ('+store.testResult.duration_ms+'ms)':'❌ '+store.testResult.error}}
        </div>
        <div class="card-actions"><button class="btn-sm" @click.stop="store.test(m.id)">🔌 测试</button><button class="btn-sm btn-danger" @click.stop="store.remove(m.id)">删除</button></div>
      </div>
    </div>
    <div v-else><cost-octopus></cost-octopus><div class="quick-actions" style="justify-content:center;margin-top:16px"><button class="btn btn-primary" @click="openNew;store.openEdit(null);store.editing.mode='public'">🔵 添加公网模型</button><button class="btn" @click="openNew;store.openEdit(null);store.editing.mode='poweragent'">🟠 添加业务平台</button></div></div>

    <!-- 编辑弹窗 -->
    <div v-if="store.editing" class="modal-overlay" @click.self="store.editing=null"><div class="modal modal-mdl">
      <h3>{{store.editing.id?'编辑大模型配置':'新建大模型配置'}}</h3>
      <div class="form-row"><label>名称 <input v-model="store.editing.name" class="form-input" style="width:100%" placeholder="例：DeepSeek-V3" /></label><label>模式 <select v-model="store.editing.mode" class="form-select"><option value="public">🔵 OpenAI</option><option value="anthropic">🟣 Anthropic</option><option value="poweragent">🟠 PowerAgent</option><option value="fastgpt">🟢 FastGPT</option><option value="dify">🟡 Dify</option></select></label></div>

      <!-- OpenAI/Anthropic -->
      <template v-if="store.editing.mode==='public'||store.editing.mode==='anthropic'">
        <label>Base URL <input v-model="store.editing.base_url" class="form-input" style="width:100%" :placeholder="store.editing.mode==='anthropic'?'https://api.anthropic.com':'https://api.deepseek.com/v1'" /></label>
        <label>API Key <div style="position:relative"><input :type="showKey?'text':'password'" v-model="store.editing.api_key" class="form-input" style="width:100%;padding-right:40px" placeholder="sk-..." /><span @click="showKey=!showKey" class="eye-btn">👁</span></div></label>
      </template>

      <!-- PowerAgent -->
      <template v-if="store.editing.mode==='poweragent'">
        <label>Base URL <input v-model="store.editing.base_url" class="form-input" style="width:100%" /></label>
        <label>Agent ID <input v-model="store.editing.agent_id" class="form-input" style="width:100%" /></label>
        <div class="form-row"><label>Access Key <input v-model="store.editing.access_key" class="form-input" style="width:100%" /></label><label>Secret Key <div style="position:relative"><input :type="showSecret?'text':'password'" v-model="store.editing.secret_key" class="form-input" style="width:100%;padding-right:40px" /><span @click="showSecret=!showSecret" class="eye-btn">👁</span></div></label></div>
      </template>

      <!-- FastGPT -->
      <template v-if="store.editing.mode==='fastgpt'">
        <label>Base URL <input v-model="store.editing.base_url" class="form-input" style="width:100%" /></label>
        <label>App ID <input v-model="store.editing.app_id" class="form-input" style="width:100%" /></label>
        <label>Authorization <div style="position:relative"><input :type="showSecret?'text':'password'" v-model="store.editing.authorization" class="form-input" style="width:100%;padding-right:40px" /><span @click="showSecret=!showSecret" class="eye-btn">👁</span></div></label>
      </template>

      <!-- Dify -->
      <template v-if="store.editing.mode==='dify'">
        <label>Base URL <input v-model="store.editing.base_url" class="form-input" style="width:100%" /></label>
        <label>Authorization <div style="position:relative"><input :type="showSecret?'text':'password'" v-model="store.editing.authorization" class="form-input" style="width:100%;padding-right:40px" /><span @click="showSecret=!showSecret" class="eye-btn">👁</span></div></label>
      </template>

      <label>Model Name <input v-model="store.editing.model_name" class="form-input" style="width:100%" /></label>
      <div class="form-row"><label>Temperature <input v-model.number="store.editing.temperature" type="number" class="form-input" style="width:100%" step="0.1" min="0" max="2" /></label><label>Timeout(s) <input v-model.number="store.editing.timeout" type="number" class="form-input" style="width:100%" /></label></div>
      <div class="modal-actions">
        <button class="btn btn-sm" @click="store.test(store.editing.id||'_new')" :disabled="store.testing">🔌 测试连接</button>
        <template v-if="store.testing"><span class="text-muted">⏳ 测试中...</span></template>
        <template v-else-if="store.testResult&&store.lastTestId===(store.editing.id||'_new')"><span :style="{color:store.testResult.status==='success'?'#10b981':'#ef4444',fontSize:'12px'}">{{store.testResult.status==='success'?'✅ '+store.testResult.message:'❌ '+store.testResult.error}}</span></template>
        <div style="flex:1"></div><button class="btn" @click="store.editing=null">取消</button><button class="btn btn-primary" @click="store.save(store.editing)">保存</button>
      </div>
    </div></div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useModelStore } from '../stores/models.js'

const store = useModelStore()
const selectedIds = ref([])
const showKey = ref(false); const showSecret = ref(false)

onMounted(()=>store.load())

function openNew(){store.openEdit(null);store.editing.mode='public';showKey.value=false;showSecret.value=false}
function modeColor(mode){const m={public:'#3b82f6',anthropic:'#8b5cf6',poweragent:'#f59e0b',fastgpt:'#10b981',dify:'#e6b422'};return m[mode]||'#f59e0b'}
function modeIcon(mode){const m={public:'🔵',anthropic:'🟣',poweragent:'🟠',fastgpt:'🟢',dify:'🟡'};return m[mode]||'🟠'}
</script>

<style scoped>
.models-view { display: flex; flex-direction: column; gap: 14px; height: calc(100vh - 50px); overflow-y: auto; padding-bottom: 20px; }
.model-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(280px,1fr)); gap: 16px; }
.model-card { border-radius: 12px; padding: 16px; cursor: pointer; transition: all .2s; position: relative; border: 2px solid transparent; }
.model-card:hover { transform: scale(1.03); }
.model-card.selected { border-color: var(--c-accent); }
.mode-icon { font-size: 20px; }
.status-dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; }
.status-dot.ok { background: #10b981; box-shadow: 0 0 8px #10b981; animation: breathe 2s infinite; }
.status-dot.fail { background: #ef4444; box-shadow: 0 0 8px #ef4444; }
.status-dot.untested { background: #f59e0b; box-shadow: 0 0 8px #f59e0b; }
@keyframes breathe { 0%,100%{opacity:1} 50%{opacity:.5} }
.card-name { font-size: 15px; font-weight: 600; color: #1f2937; margin-bottom: 6px; }
.card-detail { font-size: 11px; color: #6b7280; line-height: 1.6; }
.card-actions { display: flex; gap: 6px; margin-top: 10px; padding-top: 10px; border-top: 1px solid rgba(0,0,0,.06); }
.test-status { margin-top: 8px; padding: 6px 10px; border-radius: 6px; font-size: 12px; }
.test-status.success { background: #ecfdf5; color: #059669; }
.test-status.failed { background: #fef2f2; color: #dc2626; }
.test-status.testing { background: #fff7ed; color: #d97706; }
.form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.eye-btn { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); cursor: pointer; font-size: 14px; }
.modal-mdl { max-width: 600px !important; }
.empty-state { text-align: center; padding: 48px 20px; }
.empty-icon { font-size: 48px; margin-bottom: 12px; }
.empty-state h3 { font-size: 16px; margin: 0 0 4px; }
.empty-state p { font-size: 13px; color: var(--c-text-muted); margin: 0 0 16px; }
.quick-actions { display: flex; gap: 8px; justify-content: center; }
</style>
