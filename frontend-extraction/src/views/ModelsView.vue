<template>
  <div class="main-header"><div><h2>模型配置</h2><p>配置 LLM 调用参数与认证信息</p></div><button v-if="canAdmin" class="btn btn-primary" @click="openNew">＋ 新建模型</button></div>
  <div class="main-body" style="background:radial-gradient(ellipse at 20% 30%,rgba(99,102,241,.08),transparent 50%),radial-gradient(ellipse at 80% 70%,rgba(16,185,129,.08),transparent 50%);">
    <div v-if="store.items.length>0" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:16px;">
      <div v-for="m in store.items" :key="m.id" class="model-card" :class="{selected:selectedIds.includes(m.id)}" :style="{background:m.last_test_ok===true?'var(--c-card-ok)':m.last_test_ok===false?'var(--c-card-bad)':'var(--c-card-orange-deep)',boxShadow:m.last_test_ok===true?'0 4px 16px -4px rgba(16,185,129,.2)':m.last_test_ok===false?'0 4px 16px -4px rgba(239,68,68,.2)':'0 4px 16px -4px rgba(249,115,22,.15)'}" @click="openCard(m)" @mouseenter="hoverIn($event,m)" @mouseleave="hoverOut($event,m)">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;">
          <div style="display:flex;align-items:center;gap:8px;"><input type="checkbox" :value="m.id" v-model="selectedIds" @click.stop style="width:14px;height:14px;cursor:pointer;"><span v-html="modeIcon(m.mode)"></span>
            <span style="width:12px;height:12px;border-radius:50%;display:inline-block;flex-shrink:0;" :style="{background:m.last_test_ok===true?'#10b981':m.last_test_ok===false?'#ef4444':'#f59e0b',boxShadow:m.last_test_ok===true?'0 0 8px #10b981':m.last_test_ok===false?'0 0 8px #ef4444':'0 0 8px #f59e0b',animation:m.last_test_ok===true?'breathe 2s infinite':m.last_test_ok===false?'blink .5s infinite':'none'}" :title="m.last_test_ok===true?'服务正常':m.last_test_ok===false?'连接失败':'未测试'"></span>
          </div>
          <span @click.stop="store.test(m.id)" v-html="app.icons.zap" style="width:16px;height:16px;display:inline-flex;color:var(--c-text-muted);cursor:pointer;opacity:.6;transition:all .15s;" :style="{pointerEvents:store.testing===m.id?'none':'auto',opacity:store.testing===m.id?'.3':''}" :title="store.testing===m.id?'测试中...':'测试连接'" @mouseenter="$event.target.style.opacity='1';$event.target.style.color='#3b82f6'" @mouseleave="$event.target.style.opacity='.6';$event.target.style.color=''"></span>
        </div>
        <div style="font-size:15px;font-weight:600;color:var(--c-text);margin-bottom:6px;">{{m.name}}</div>
        <div style="font-size:11px;color:var(--c-text-secondary);line-height:1.6;">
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
                <div><div style="font-size:10px;color:var(--c-text-muted);">响应速度</div><div style="font-size:18px;font-weight:700;" :style="{color:m.last_test_ok===true?'#34d399':'#f87171'}">{{m.last_test_ok===true?(m.last_test_msg||'OK'):(m.last_test_ok===false?'0 ms':'—')}}</div></div>
                <div><div style="font-size:10px;color:var(--c-text-muted);">调用次数</div><div style="font-size:18px;font-weight:700;color:#fbbf24;">{{m.today_call_count||0}} <span style="font-size:10px;">次</span></div></div>
              </div>
              <div style="margin-top:6px;height:20px;display:flex;align-items:flex-end;gap:1px;">
                <div v-for="(h,i) in (m._latencyHistory||[8,10,7,12,9,6,13,11,9,10])" :key="i" style="flex:1;background:#34d399;opacity:.5;border-radius:1px;min-height:2px;" :style="{height:h+'px'}"></div>
              </div>
            </div>
          </div>
        </div>
<div v-if="store.testResult&&store.lastTestId===m.id" :class="['test-status',store.testResult.status]" style="margin-top:6px">{{store.testResult.status==='success'?'✅ '+store.testResult.message+' ('+store.testResult.duration_ms+'ms)':'❌ '+store.testResult.error}}</div>
      </div>
    </div>
    <div v-else><cost-octopus></cost-octopus><div v-if="canAdmin" class="quick-actions" style="justify-content:center;margin-top:16px"><button class="btn btn-primary" @click="openNew();store.editing.mode='public'"><span v-html="app.icons.octoFast||''" style="width:16px;height:16px;display:inline-flex;vertical-align:middle;margin-right:4px;color:var(--c-fg-blue);"></span>添加公网模型</button><button class="btn" @click="openNew();store.editing.mode='poweragent'"><span v-html="app.icons.octoGrab||''" style="width:16px;height:16px;display:inline-flex;vertical-align:middle;margin-right:4px;color:#f59e0b;"></span>添加业务平台</button></div></div>
    <div v-if="selectedIds.length" style="position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:var(--c-surface);border-radius:14px;padding:12px 24px;box-shadow:0 8px 32px rgba(0,0,0,.12);z-index:50;display:flex;align-items:center;gap:16px"><span style="font-size:13px;font-weight:600">已选择 {{selectedIds.length}} 个模型</span><button class="btn btn-sm" @click="batchTest"><span v-html="app.icons.zap" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>批量测试</button><button v-if="canAdmin" class="btn btn-sm" @click="batchDelete"><span v-html="app.icons.trash" style="width:13px;height:13px;display:inline-flex;vertical-align:middle;margin-right:4px;"></span>批量删除</button></div>
  </div>
  <!-- 编辑弹窗 -->
  <div v-if="store.editing" class="modal-overlay" @click.self="store.editing=null"><div class="modal-box" style="max-width:640px;border-radius:16px;overflow:hidden;">
    <div style="height:40px;background:var(--c-surface);display:flex;align-items:center;padding:0 20px;border-radius:16px 16px 0 0;position:relative;border-bottom:2px solid transparent;border-image:linear-gradient(90deg,#4ade80,#fbbf24,#f87171,#a78bfa) 1;">
      <span v-html="app.icons.octopus||''" style="color:var(--c-text);width:16px;height:16px;display:inline-flex;margin-right:8px;"></span>
      <span style="font-weight:600;font-size:16px;color:var(--c-text);">{{store.editing.id?'编辑大模型配置':'新建大模型配置'}}</span>
      <div style="flex:1;"></div>
      <button @click="store.editing=null" style="background:none;border:none;color:var(--c-text-muted);cursor:pointer;font-size:16px;padding:4px 8px;">✕</button>
    </div>
    <div class="modal-body" style="padding:0;">
      <!-- 连接配置区 -->
      <div style="padding:20px 24px;border-left:4px solid #3b82f6;border-bottom:1px solid var(--c-border);background:var(--c-surface-alt);">
        <div style="display:flex;align-items:center;gap:6px;font-size:14px;font-weight:700;color:var(--c-fg-blue);margin-bottom:14px;"><span v-html="app.icons.link" style="width:14px;height:14px;display:inline-flex;"></span>连接配置</div>
        <div class="form-row"><div class="form-group"><label class="form-label">名称 <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="store.editing.name" placeholder="例：DeepSeek-V3"></div><div class="form-group"><label class="form-label">模式</label><select class="form-select" v-model="store.editing.mode"><option value="public">🔵 OpenAI</option><option value="anthropic">🟣 Anthropic</option><option value="poweragent">🟠 PowerAgent</option><option value="fastgpt">🟢 FastGPT</option><option value="dify">🟡 Dify</option></select></div></div>
        <template v-if="store.editing.mode==='public'">
          <div class="form-group" v-if="!store.editing.id"><label class="form-label">快速选择</label><select class="form-select" v-model="llmPreset" @change="applyPreset"><option value="">手动填写</option><option value="deepseek">DeepSeek</option><option value="qwen">通义千问</option><option value="openai">OpenAI</option><option value="moonshot">月之暗面</option><option value="zhipu">智谱 GLM</option><option value="baidu">文心一言</option><option value="ollama">Ollama</option></select></div>
          <div class="form-group"><label class="form-label">Base URL <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="store.editing.base_url" placeholder="https://api.deepseek.com/v1"></div>
          <div class="form-group"><label class="form-label">API Key <span style="color:var(--c-danger);">*</span></label><div style="position:relative;"><input class="form-input" :type="showKey?'text':'password'" v-model="store.editing.api_key" style="padding-right:44px;" placeholder="sk-..."><span @click="showKey=!showKey" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div>
        </template>
        <template v-if="store.editing.mode==='anthropic'">
          <div class="form-group"><label class="form-label">Base URL <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="store.editing.base_url" placeholder="https://api.anthropic.com"></div>
          <div class="form-group"><label class="form-label">API Key <span style="color:var(--c-danger);">*</span></label><div style="position:relative;"><input class="form-input" :type="showKey?'text':'password'" v-model="store.editing.api_key" style="padding-right:44px;" placeholder="sk-ant-..."><span @click="showKey=!showKey" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div>
        </template>
        <template v-if="store.editing.mode==='poweragent'">
          <div class="form-group"><label class="form-label">Base URL <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="store.editing.base_url"></div>
          <div class="form-group"><label class="form-label">Agent ID <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="store.editing.agent_id" placeholder="app-xxx"></div>
          <div class="form-row"><div class="form-group"><label class="form-label">Access Key</label><input class="form-input" v-model="store.editing.access_key"></div><div class="form-group"><label class="form-label">Secret Key</label><div style="position:relative;"><input class="form-input" :type="showSecret?'text':'password'" v-model="store.editing.secret_key" style="padding-right:44px"><span @click="showSecret=!showSecret" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div></div>
        </template>
        <template v-if="store.editing.mode==='fastgpt'">
          <div class="form-group"><label class="form-label">Base URL <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="store.editing.base_url" placeholder="https://cloud.fastgpt.cn/api/v2/chat/completions"></div>
          <div class="form-group"><label class="form-label">App ID <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="store.editing.app_id"></div>
          <div class="form-group"><label class="form-label">Authorization <span style="color:var(--c-danger);">*</span></label><div style="position:relative;"><input class="form-input" :type="showSecret?'text':'password'" v-model="store.editing.authorization" style="padding-right:44px" placeholder="Bearer fastgpt-..."><span @click="showSecret=!showSecret" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div>
        </template>
        <template v-if="store.editing.mode==='dify'">
          <div class="form-group"><label class="form-label">Base URL <span style="color:var(--c-danger);">*</span></label><input class="form-input" v-model="store.editing.base_url" placeholder="https://api.dify.ai/v1/workflows/run"></div>
          <div class="form-group"><label class="form-label">Authorization <span style="color:var(--c-danger);">*</span></label><div style="position:relative;"><input class="form-input" :type="showSecret?'text':'password'" v-model="store.editing.authorization" style="padding-right:44px" placeholder="Bearer app-xxx"><span @click="showSecret=!showSecret" style="position:absolute;right:10px;top:50%;transform:translateY(-50%);cursor:pointer;color:var(--c-text-muted);"><span v-html="app.icons.eye" style="width:16px;height:16px;display:inline-flex;"></span></span></div></div>
          <div class="form-group"><label class="form-label">Inputs 变量映射 <span style="font-size:10px;color:var(--c-text-muted);">（{{content}} = 文件内容）</span></label>
            <div v-for="(item,i) in difyInputs" :key="'dk'+i" style="display:flex;gap:6px;align-items:center;margin-bottom:4px;">
              <input v-model="item.key" placeholder="变量名" style="flex:1;padding:6px 8px;border:1px solid var(--c-border);border-radius:4px;font-size:11px;">
              <input v-model="item.val" placeholder="值（支持 {{content}}）" style="flex:2;padding:6px 8px;border:1px solid var(--c-border);border-radius:4px;font-size:11px;">
              <span @click="difyInputs.splice(i,1)" style="cursor:pointer;color:var(--c-danger);flex-shrink:0;" title="删除">✕</span>
            </div>
            <button class="btn btn-xs" @click="difyInputs.push({key:'',val:''})" style="margin-top:4px;">＋ 添加变量</button>
          </div>
        </template>
        <!-- 连接测试 -->
        <div style="margin-top:14px;padding-top:12px;border-top:1px dashed var(--c-border-light);display:flex;align-items:center;justify-content:flex-end;gap:10px;">
          <template v-if="store.testResult&&store.lastTestId===(store.editing.id||'_new')">
            <span v-if="store.testResult.status==='success'" style="font-size:12px;color:var(--c-fg-green);">✅ 通过 · {{store.testResult.duration_ms}}ms</span>
            <span v-else style="font-size:12px;color:var(--c-fg-red);">❌ {{store.testResult.error||'连接失败'}}</span>
          </template>
          <button class="btn btn-sm" @click="testEditing" :disabled="store.testing" style="border:1px solid #3b82f6;background:var(--c-surface);display:flex;align-items:center;gap:6px;color:var(--c-fg-blue);"><span v-html="app.icons.zap" style="width:13px;height:13px;display:inline-flex;align-items:center;flex-shrink:0;"></span>{{store.testing?'连接中':'测试连接'}}<span v-if="store.testing" class="model-spinner"></span></button>
        </div>
      </div>
      <!-- 模型参数区 -->
      <div style="padding:16px 24px;background:var(--c-surface-alt);border-left:4px solid #8b5cf6;">
        <div style="display:flex;align-items:center;gap:6px;font-size:14px;font-weight:700;color:var(--c-fg-purple);margin-bottom:14px;"><span v-html="app.icons.settings" style="width:14px;height:14px;display:inline-flex;"></span>模型参数</div>
        <div class="form-row"><div class="form-group"><label class="form-label">模型名称</label><input class="form-input" v-model="store.editing.model_name" :placeholder="store.editing.mode==='anthropic'?'claude-sonnet-5':'deepseek-chat'"></div><div class="form-group"><label class="form-label">超时 (s)</label><input class="form-input" type="number" v-model.number="store.editing.timeout" style="width:120px;"><div style="font-size:10px;color:var(--c-text-muted);margin-top:3px;">建议 30-120s</div></div></div>
        <div class="form-group">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;">
            <label class="form-label" style="margin-bottom:0;display:inline;">随机性 · Temperature</label>
            <span style="font-size:12px;font-weight:600;background:var(--c-surface-alt);border:1px solid var(--c-border);border-radius:5px;padding:2px 10px;font-family:SF Mono,monospace;color:var(--c-text);flex-shrink:0;white-space:nowrap;">{{store.editing.temperature}}</span>
          </div>
          <div style="position:relative;height:40px;display:flex;align-items:center;">
            <div style="flex:1;height:6px;background:linear-gradient(90deg,#3b82f6,#a78bfa);border-radius:3px;"></div>
            <input type="range" min="0" max="2" step="0.1" v-model.number="store.editing.temperature" style="position:absolute;inset:0;width:100%;opacity:0;cursor:pointer;z-index:2;">
            <div :style="{position:'absolute',left:'calc('+(store.editing.temperature/2*100)+'% - 22px)',top:'0px',width:'44px',height:'44px',transform:'rotate('+(store.editing.temperature*90)+'deg)',transition:'transform .3s,left .3s'}" style="pointer-events:none;display:flex;align-items:center;justify-content:center;z-index:1;">
              <span v-html="app.icons.octopus||'🦑'" style="width:40px;height:40px;display:inline-flex;" :style="{color:store.editing.temperature<1?'#3b82f6':'#8b5cf6'}"></span>
            </div>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:2px;font-size:11px;">
            <span style="display:flex;align-items:center;gap:4px;color:var(--c-fg-blue);">精确·稳定</span>
            <span style="display:flex;align-items:center;gap:4px;color:var(--c-fg-purple);">创意·发散</span>
          </div>
          <div style="font-size:10px;color:var(--c-text-muted);margin-top:2px;">较低值输出更确定，较高值更有创造性</div>
        </div>
        <div class="form-group"><label class="form-label">Max Tokens</label><input class="form-input" type="number" v-model.number="store.editing.max_tokens" style="width:160px;"><div style="font-size:10px;color:var(--c-text-muted);margin-top:3px;">建议 ≤ 8192</div></div>
      </div>
    </div>
    <div class="modal-footer" style="display:flex;align-items:center;justify-content:space-between;padding:14px 24px;">
      <button class="btn btn-sm" @click="store.editing=null" style="color:var(--c-text-muted);background:var(--c-surface-alt);">取消</button>
      <button class="btn btn-sm" @click="beforeSave" :disabled="!canSaveModel" style="background:linear-gradient(135deg,#4ade80,#fbbf24,#f87171,#a78bfa);color:#fff;border:none;font-weight:600;padding:8px 20px;" :style="!canSaveModel?{opacity:.4,cursor:'not-allowed'}:{}">{{store.editing.id?'💾 保存修改':'🦑 接入大脑'}}</button>
    </div>
  </div></div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue';import { useModelStore } from '../stores/models.js';import { useAppStore } from '../stores/app.js'
const store=useModelStore();const app=useAppStore();const selectedIds=ref([]);const showKey=ref(false);const showSecret=ref(false);const llmPreset=ref('')
const difyInputs=ref([{key:'input',val:'{{content}}'}])
const llmPresets={deepseek:{base_url:'https://api.deepseek.com/v1',model_name:'deepseek-chat'},qwen:{base_url:'https://dashscope.aliyuncs.com/compatible-mode/v1',model_name:'qwen-plus'},openai:{base_url:'https://api.openai.com/v1',model_name:'gpt-4o'},moonshot:{base_url:'https://api.moonshot.cn/v1',model_name:'moonshot-v1-8k'},zhipu:{base_url:'https://open.bigmodel.cn/api/paas/v4',model_name:'glm-4-flash'},ollama:{base_url:'http://localhost:11434/v1',model_name:''}}
const canSaveModel=computed(()=>{if(!store.editing)return true;const m=store.editing;const isNew=!m.id;if(m.mode==='poweragent'){if(!(m.base_url||'').trim()||!(m.agent_id||'').trim())return false}return isNew?!!(store.testResult&&store.testResult.status==='success'):true})
/* 模型**写侧**全是 admin+：`create_model` / `update_model` / `delete_model` / `_test_unsaved`
   都过 `_require_role(request,"admin")`（`_test_unsaved` 是 SSRF 收口 —— base_url 由请求体给，
   服务端会向它发请求并把响应回吐）。本页只做**露不露脸**，判据永远在后端。
   阈值取 `/auth/me` 下发的能力表：表里没有「admin」这个键，取同为 100 的 `system_config`
   （同 `AlertsView.vue` 的口径，不写死 100）。刻意用**裸 fetch**：`app.api` 遇 401 会
   `localStorage.clear()` 并整页跳 /login，一个只读的准入判定不该带那种副作用。
   读不到 = 保持 false（只读），宁可少露按钮也不弹 403。 */
const canAdmin=ref(false)
async function checkAccess(){
  try{
    const r=await fetch('/api/v1/auth/me',{credentials:'include'})
    if(r.ok){const me=await r.json();canAdmin.value=(Number(me.level)||0)>=(Number((me.permissions||{}).system_config)||Infinity)}
  }catch(e){/* 网络失败 → 按只读处理 */}
}
onMounted(()=>{store.load();checkAccess()})
/* 卡片点击 = 打开编辑弹窗（唯一的写入口，弹窗内还有保存/测试连接）。非管理员不打开 ——
   `openNew` 与这里就是 `store.openEdit` 的**全部**调用点，堵这两处即全覆盖。 */
function openCard(m){if(canAdmin.value)store.openEdit(m)}
function openNew(){store.openEdit(null);store.editing.mode='public';showKey.value=false;showSecret.value=false;difyInputs.value=[{key:'input',val:'{{content}}'}]}
watch(()=>store.editing,(ed,old)=>{if(ed&&ed.mode==='dify'&&(!old||old.mode!=='dify')){try{const parsed=JSON.parse(ed.dify_inputs||'[]');if(parsed.length)difyInputs.value=parsed}catch(e){}}},{immediate:true})
function modeIcon(mode){const c={public:'#3b82f6',anthropic:'#8b5cf6',poweragent:'#f59e0b',fastgpt:'#10b981',dify:'#e6b422'};const m={public:app.icons.octoFast||'',anthropic:app.icons.octoThink||'',poweragent:app.icons.octoGrab||'',fastgpt:app.icons.octoFast||'',dify:app.icons.octoGrab||''};return'<span style="color:'+(c[mode]||'#f59e0b')+';width:24px;height:24px;display:inline-flex;">'+(m[mode]||app.icons.octoGrab||'')+'</span>'}
function hoverIn(e,m){e.currentTarget.style.transform='scale(1.03)';e.currentTarget.style.boxShadow=m.last_test_ok===true?'0 8px 24px -4px rgba(16,185,129,.35)':m.last_test_ok===false?'0 8px 24px -4px rgba(239,68,68,.35)':'0 8px 24px -4px rgba(249,115,22,.25)'}
function hoverOut(e,m){e.currentTarget.style.transform='';e.currentTarget.style.boxShadow=m.last_test_ok===true?'0 4px 16px -4px rgba(16,185,129,.2)':m.last_test_ok===false?'0 4px 16px -4px rgba(239,68,68,.2)':'0 4px 16px -4px rgba(249,115,22,.15)'}
/* 批量逐条成败：部分失败必须说出来（否则「点了一下，少了一个模型」没法归因）。全成功不弹。 */
async function batchDelete(){let ok=0,fail=0,first='';for(const id of selectedIds.value){try{await app.api('/api/v1/extraction/models/'+id,{method:'DELETE'});ok++}catch(e){fail++;if(!first)first=e.message||'删除失败'}};selectedIds.value=[];store.load();if(fail)app.t(`删除 ${ok} 个，${fail} 个失败（${first}）`,ok?'warning':'error')}
/* 批量测试：每条结果各自显示在卡片上（测试状态行），**完成不弹**——`已选了 N 条` 那一栏会消失就是结束信号。
   `store.test` 自己把失败写进 `testResult`，不会抛 ⇒ 这里无需 catch。 */
async function batchTest(){for(const id of selectedIds.value){try{await store.test(id)}catch(e){}}}
function applyPreset(){const p=llmPresets[llmPreset.value];if(p&&store.editing){store.editing.base_url=p.base_url;store.editing.model_name=p.model_name}}
function beforeSave(){if(store.editing&&store.editing.mode==='dify')store.editing.dify_inputs=JSON.stringify(difyInputs.value);store.save(store.editing)}
function testEditing(){if(store.editing&&store.editing.mode==='dify')store.editing.dify_inputs=JSON.stringify(difyInputs.value);store.test(store.editing.id||'_new',store.editing)}
function fmtUpdated(ts){if(!ts)return'';const d=ts.slice(0,10);const t=ts.slice(11,19);return'<span style="font-size:12px;">'+d+'</span> <span style="font-size:10px;color:var(--c-text-muted);">'+t+'</span>'}
</script>
<style scoped>
.test-status{margin-top:8px;padding:6px 10px;border-radius:6px;font-size:12px}
.test-status.success{background:var(--c-soft-green);color:var(--c-fg-green)}.test-status.failed{background:var(--c-soft-red);color:var(--c-fg-red)}
@keyframes expandIn{from{opacity:0;transform:translateY(-8px)}to{opacity:1;transform:translateY(0)}}
.model-spinner{display:inline-block;width:12px;height:12px;border:2px solid var(--c-border);border-top-color:var(--c-accent);border-radius:50%;animation:spin .7s linear infinite}
@keyframes spin{to{transform:rotate(360deg)}}
/* 模型卡片 grid 自身无滚动容器 → 矮屏整页被裁；scoped 只命中本视图 main-body */
.main-body{ overflow-y:auto; }
</style>
