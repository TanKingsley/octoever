<template>
  <div class="main-header"><div><h2>模型配置</h2><p>配置 LLM 调用参数与认证信息</p></div><button class="btn btn-primary" @click="openNew">＋ 新建模型</button></div>
  <div class="main-body" style="background:radial-gradient(ellipse at 20% 30%,rgba(99,102,241,.08),transparent 50%),radial-gradient(ellipse at 80% 70%,rgba(16,185,129,.08),transparent 50%);">
    <div v-if="store.items.length>0" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px;">
      <div v-for="m in store.items" :key="m.id" class="model-card" :class="{selected:selectedIds.includes(m.id)}" :style="{background:m.last_test_ok===true?'linear-gradient(135deg,#ecfdf5,#d1fae5)':m.last_test_ok===false?'linear-gradient(135deg,#fef2f2,#fecaca)':'linear-gradient(135deg,#fff7ed,#fed7aa)',boxShadow:m.last_test_ok===true?'0 4px 16px -4px rgba(16,185,129,.2)':m.last_test_ok===false?'0 4px 16px -4px rgba(239,68,68,.2)':'0 4px 16px -4px rgba(249,115,22,.15)'}" @click="store.openEdit(m)" @mouseenter="hoverIn($event,m)" @mouseleave="hoverOut($event,m)">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
          <div style="display:flex;align-items:center;gap:8px;"><input type="checkbox" :value="m.id" v-model="selectedIds" @click.stop style="width:14px;height:14px;cursor:pointer;"><span v-html="modeIcon(m.mode)"></span>
            <span style="width:12px;height:12px;border-radius:50%;display:inline-block;flex-shrink:0;" :style="{background:m.last_test_ok===true?'#10b981':m.last_test_ok===false?'#ef4444':'#f59e0b',boxShadow:m.last_test_ok===true?'0 0 8px #10b981':m.last_test_ok===false?'0 0 8px #ef4444':'0 0 8px #f59e0b',animation:m.last_test_ok===true?'breathe 2s infinite':m.last_test_ok===false?'blink .5s infinite':'none'}" :title="m.last_test_ok===true?'服务正常':m.last_test_ok===false?'连接失败':'未测试'"></span>
          </div>
        </div>
        <div style="font-size:15px;font-weight:600;color:#1f2937;margin-bottom:6px;">{{m.name}}</div>
        <div style="font-size:11px;color:#6b7280;line-height:1.6;">
          <div>{{m.model_name||'未设置模型'}}</div>
          <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">{{m.base_url||'默认地址'}}</div>
          <div style="margin-top:4px;">超时 {{m.timeout||60}}s · <span v-html="fmtUpdated(m.updated_at)"></span></div>
        </div>
        <!-- 展开面板：性能数据 -->
        <div style="margin-top:10px;padding:12px;background:#1f2937;border-radius:10px;animation:expandIn .3s ease;">
          <div style="display:flex;gap:12px;align-items:center;">
            <div style="position:relative;width:48px;height:48px;flex-shrink:0;">
              <svg viewBox="0 0 36 36" style="width:48px;height:48px;transform:rotate(-90deg);">
                <circle cx="18" cy="18" r="14" fill="none" stroke="#374151" stroke-width="3"/>
                <circle cx="18" cy="18" r="14" fill="none" :stroke="m.last_test_ok===true?'#34d399':'#f87171'" stroke-width="3" :stroke-dasharray="(m.last_test_ok!=null?88:0)+' 88'" stroke-linecap="round"/>
              </svg>
              <div style="position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);font-size:10px;font-weight:700;" :style="{color:m.last_test_ok===true?'#34d399':m.last_test_ok===false?'#f87171':'#9ca3af'}">{{m.last_test_ok===true?'✓':m.last_test_ok===false?'✗':'?'}}</div>
            </div>
            <div style="flex:1;">
              <div style="display:flex;gap:16px;">
                <div><div style="font-size:10px;color:#9ca3af;">响应速度</div><div style="font-size:18px;font-weight:700;" :style="{color:m.last_test_ok===true?'#34d399':'#f87171'}">{{m.last_test_ok===true?(m.last_test_msg||'OK'):(m.last_test_ok===false?'0 ms':'—')}}</div></div>
                <div><div style="font-size:10px;color:#9ca3af;">调用次数</div><div style="font-size:18px;font-weight:700;color:#fbbf24;">{{m.today_call_count||0}} <span style="font-size:10px;">次</span></div></div>
              </div>
              <div style="margin-top:6px;height:20px;display:flex;align-items:flex-end;gap:1px;">
                <div v-for="(h,i) in (m._latencyHistory||[8,10,7,12,9,6,13,11,9,10])" :key="i" style="flex:1;background:#34d399;opacity:.5;border-radius:1px;min-height:2px;" :style="{height:h+'px'}"></div>
              </div>
            </div>
          </div>
        </div>
        <div style="margin-top:8px;display:flex;gap:6px;">
          <button class="btn btn-xs btn-icon hover-blue" @click.stop="store.test(m.id)" :disabled="store.testing===m.id" title="测试" v-html="app.icons.zap"></button>
          <button class="btn btn-xs btn-icon hover-red" @click.stop="store.remove(m.id)" title="删除" v-html="app.icons.trash"></button>
        </div>
        <div v-if="store.testResult&&store.lastTestId===m.id" :class="['test-status',store.testResult.status]" style="margin-top:6px">{{store.testResult.status==='success'?'✅ '+store.testResult.message+' ('+store.testResult.duration_ms+'ms)':'❌ '+store.testResult.error}}</div>
      </div>
    </div>
    <div v-else><cost-octopus></cost-octopus><div class="quick-actions" style="justify-content:center;margin-top:16px"><button class="btn btn-primary" @click="openNew();store.editing.mode='public'"><span v-html="app.icons.octoFast||''" style="width:16px;height:16px;display:inline-flex;vertical-align:middle;margin-right:4px;color:#3b82f6;"></span>添加公网模型</button><button class="btn" @click="openNew();store.editing.mode='poweragent'"><span v-html="app.icons.octoGrab||''" style="width:16px;height:16px;display:inline-flex;vertical-align:middle;margin-right:4px;color:#f59e0b;"></span>添加业务平台</button></div></div>
    <div v-if="selectedIds.length" style="position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:var(--c-surface);border-radius:14px;padding:12px 24px;box-shadow:0 8px 32px rgba(0,0,0,.12);z-index:50;display:flex;align-items:center;gap:16px"><span style="font-size:13px;font-weight:600">已选择 {{selectedIds.length}} 个模型</span><button class="btn btn-sm" @click="batchTest"><span v-html="app.icons.zap" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>批量测试</button><button class="btn btn-sm" @click="batchDelete"><span v-html="app.icons.trash" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>批量删除</button></div>
  </div>
  <!-- 编辑弹窗 -->
  <div v-if="store.editing" class="modal-overlay" @click.self="store.editing=null"><div class="modal-box" style="max-width:640px;border-radius:16px"><div class="modal-header"><h3>{{store.editing.id?'编辑大模型配置':'新建大模型配置'}}</h3><button class="btn btn-ghost btn-sm" @click="store.editing=null"><span v-html="app.icons.close" style="width:14px;height:14px;display:inline-flex;vertical-align:middle;"></span></button></div><div class="modal-body">
    <div class="form-row"><div class="form-group"><label class="form-label">名称</label><input class="form-input" v-model="store.editing.name" placeholder="例：DeepSeek-V3"></div><div class="form-group"><label class="form-label">模式</label><select class="form-select" v-model="store.editing.mode"><option value="public">🔵 OpenAI</option><option value="anthropic">🟣 Anthropic</option><option value="poweragent">🟠 PowerAgent</option><option value="fastgpt">🟢 FastGPT</option><option value="dify">🟡 Dify</option></select></div></div>
    <template v-if="store.editing.mode==='public'||store.editing.mode==='anthropic'">
      <div class="form-group"><label class="form-label">Base URL</label><input class="form-input" v-model="store.editing.base_url" :placeholder="store.editing.mode==='anthropic'?'https://api.anthropic.com':'https://api.deepseek.com/v1'"></div>
      <div class="form-group"><label class="form-label">API Key</label><div style="position:relative"><input class="form-input" :type="showKey?'text':'password'" v-model="store.editing.api_key" style="padding-right:44px" placeholder="sk-..."><span @click="showKey=!showKey" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div>
    </template>
    <template v-if="store.editing.mode==='poweragent'">
      <div class="form-group"><label class="form-label">Base URL</label><input class="form-input" v-model="store.editing.base_url"></div>
      <div class="form-group"><label class="form-label">Agent ID</label><input class="form-input" v-model="store.editing.agent_id"></div>
      <div class="form-row"><div class="form-group"><label class="form-label">Access Key</label><input class="form-input" v-model="store.editing.access_key"></div><div class="form-group"><label class="form-label">Secret Key</label><div style="position:relative"><input class="form-input" :type="showSecret?'text':'password'" v-model="store.editing.secret_key" style="padding-right:44px"><span @click="showSecret=!showSecret" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div></div>
    </template>
    <template v-if="store.editing.mode==='fastgpt'">
      <div class="form-group"><label class="form-label">Base URL</label><input class="form-input" v-model="store.editing.base_url" placeholder="https://cloud.fastgpt.cn/api/v2/chat/completions"></div>
      <div class="form-group"><label class="form-label">App ID</label><input class="form-input" v-model="store.editing.app_id"></div>
      <div class="form-group"><label class="form-label">Authorization</label><div style="position:relative"><input class="form-input" :type="showSecret?'text':'password'" v-model="store.editing.authorization" style="padding-right:44px"><span @click="showSecret=!showSecret" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div>
    </template>
    <template v-if="store.editing.mode==='dify'">
      <div class="form-group"><label class="form-label">Base URL</label><input class="form-input" v-model="store.editing.base_url" placeholder="https://api.dify.ai/v1/workflows/run"></div>
      <div class="form-group"><label class="form-label">Authorization</label><div style="position:relative"><input class="form-input" :type="showSecret?'text':'password'" v-model="store.editing.authorization" style="padding-right:44px"><span @click="showSecret=!showSecret" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div>
    </template>
    <div class="form-group"><label class="form-label">Model Name</label><input class="form-input" v-model="store.editing.model_name"></div>
    <div class="form-group" v-if="!store.editing.id"><label class="form-label">快速预设</label><select class="form-select" v-model="llmPreset" @change="applyPreset"><option value="">手动填写</option><option value="deepseek">DeepSeek V3</option><option value="qwen">通义千问</option><option value="openai">OpenAI GPT-4o</option><option value="moonshot">Moonshot</option><option value="zhipu">智谱 GLM-4</option><option value="ollama">Ollama 本地</option></select></div>
    <div class="form-row"><div class="form-group"><label class="form-label">Temperature</label><input class="form-input" v-model.number="store.editing.temperature" type="number" step="0.1"></div><div class="form-group"><label class="form-label">Timeout(s)</label><input class="form-input" v-model.number="store.editing.timeout" type="number"></div></div>
    <div class="modal-actions">
      <button class="btn btn-sm" @click="store.test(store.editing.id||'_new')" :disabled="store.testing"><span v-html="app.icons.zap" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>测试连接</button>
      <template v-if="store.testResult&&store.lastTestId===(store.editing.id||'_new')"><span :style="{color:store.testResult.status==='success'?'#10b981':'#ef4444'}">{{store.testResult.status==='success'?'✅ '+store.testResult.message:'❌ '+store.testResult.error}}</span></template>
      <div style="flex:1"></div><button class="btn" @click="store.editing=null">取消</button><button class="btn btn-primary" @click="store.save(store.editing)" :disabled="!canSaveModel">保存</button>
    </div>
  </div></div></div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue';import { useModelStore } from '../stores/models.js';import { useAppStore } from '../stores/app.js'
const store=useModelStore();const app=useAppStore();const selectedIds=ref([]);const showKey=ref(false);const showSecret=ref(false);const llmPreset=ref('')
const llmPresets={deepseek:{base_url:'https://api.deepseek.com/v1',model_name:'deepseek-chat'},qwen:{base_url:'https://dashscope.aliyuncs.com/compatible-mode/v1',model_name:'qwen-plus'},openai:{base_url:'https://api.openai.com/v1',model_name:'gpt-4o'},moonshot:{base_url:'https://api.moonshot.cn/v1',model_name:'moonshot-v1-8k'},zhipu:{base_url:'https://open.bigmodel.cn/api/paas/v4',model_name:'glm-4-flash'},ollama:{base_url:'http://localhost:11434/v1',model_name:''}}
const canSaveModel=computed(()=>{if(!store.editing)return true;const m=store.editing;const isNew=!m.id;if(m.mode==='poweragent'){if(!(m.base_url||'').trim()||!(m.agent_id||'').trim())return false}return isNew?!!(store.testResult&&store.testResult.status==='success'):true})
onMounted(()=>store.load())
function openNew(){store.openEdit(null);store.editing.mode='public';showKey.value=false;showSecret.value=false}
function modeIcon(mode){const c={public:'#3b82f6',anthropic:'#8b5cf6',poweragent:'#f59e0b',fastgpt:'#10b981',dify:'#e6b422'};const m={public:app.icons.octoFast||'',anthropic:app.icons.octoThink||'',poweragent:app.icons.octoGrab||'',fastgpt:app.icons.octoFast||'',dify:app.icons.octoGrab||''};return'<span style="color:'+(c[mode]||'#f59e0b')+';width:24px;height:24px;display:inline-flex;">'+(m[mode]||app.icons.octoGrab||'')+'</span>'}
function hoverIn(e,m){e.currentTarget.style.transform='scale(1.03)';e.currentTarget.style.boxShadow=m.last_test_ok===true?'0 8px 24px -4px rgba(16,185,129,.35)':m.last_test_ok===false?'0 8px 24px -4px rgba(239,68,68,.35)':'0 8px 24px -4px rgba(249,115,22,.25)'}
function hoverOut(e,m){e.currentTarget.style.transform='';e.currentTarget.style.boxShadow=m.last_test_ok===true?'0 4px 16px -4px rgba(16,185,129,.2)':m.last_test_ok===false?'0 4px 16px -4px rgba(239,68,68,.2)':'0 4px 16px -4px rgba(249,115,22,.15)'}
async function batchDelete(){for(const id of selectedIds.value){try{await app.api('/api/v1/extraction/models/'+id,{method:'DELETE'})}catch(e){}};selectedIds.value=[];store.load()}
async function batchTest(){for(const id of selectedIds.value){try{await store.test(id)}catch(e){}};app.t('批量测试完成','success')}
function applyPreset(){const p=llmPresets[llmPreset.value];if(p&&store.editing){store.editing.base_url=p.base_url;store.editing.model_name=p.model_name}}
function fmtUpdated(ts){if(!ts)return'';const d=ts.slice(0,10);const t=ts.slice(11,19);return'<span style="font-size:12px;">'+d+'</span> <span style="font-size:10px;color:var(--c-text-muted);">'+t+'</span>'}
</script>
<style scoped>
.test-status{margin-top:8px;padding:6px 10px;border-radius:6px;font-size:12px}
.test-status.success{background:#ecfdf5;color:#059669}.test-status.failed{background:#fef2f2;color:#dc2626}
@keyframes expandIn{from{opacity:0;transform:translateY(-8px)}to{opacity:1;transform:translateY(0)}}
</style>
