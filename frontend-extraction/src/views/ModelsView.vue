<template>
  <div class="models-view">
    <div class="main-header"><div><h2>模型配置</h2><p>配置 LLM 调用参数与认证信息</p></div><button class="btn btn-primary" @click="store.openEdit(null)">＋ 新建模型</button></div>
    <div class="toolbar"><span class="text-muted">共 {{ store.items.length }} 个</span></div>
    <div class="card-grid">
      <div v-for="m in store.items" :key="m.id" class="card">
        <div class="card-header">
          <span class="card-title">{{ m.name }}</span>
          <div class="card-actions">
            <button class="btn-sm" @click="store.openEdit(m)">编辑</button>
            <button class="btn-sm" @click="store.test(m.id)" :disabled="store.testing===m.id">{{ store.testing===m.id?'测试中...':'测试' }}</button>
            <button class="btn-sm btn-danger" @click="store.remove(m.id)">删除</button>
          </div>
        </div>
        <div class="card-body">
          <span class="badge">{{ m.mode }}</span><span class="text-muted">{{ m.model_name }}</span>
          <span class="text-muted" v-if="m.last_test_ok">✅ {{ m.last_test_msg }}</span>
        </div>
        <div v-if="store.testResult&&store.testing===null" :class="['test-result',store.testResult.status]">
          {{ store.testResult.status==='success'?`✅ ${store.testResult.message} (${store.testResult.duration_ms}ms)`:`❌ ${store.testResult.error}` }}
        </div>
      </div>
    </div>
    <div v-if="store.editing" class="modal-overlay" @click.self="store.editing=null">
      <div class="modal">
        <h3>{{ store.editing.id?'编辑':'新建' }}模型</h3>
        <label>名称 <input v-model="store.editing.name" class="input" style="width:100%" /></label>
        <label>模式 <select v-model="store.editing.mode" class="input" style="width:100%"><option value="public">默认</option><option value="poweragent">PowerAgent</option><option value="fastgpt">FastGPT</option><option value="dify">Dify</option></select></label>
        <label>Base URL <input v-model="store.editing.base_url" class="input" style="width:100%" /></label>
        <label>Model Name <input v-model="store.editing.model_name" class="input" style="width:100%" /></label>
        <label>API Key <input v-model="store.editing.api_key" class="input" style="width:100%" type="password" /></label>
        <div class="modal-actions"><button class="btn" @click="store.editing=null">取消</button><button class="btn btn-primary" @click="store.save(store.editing)">保存</button></div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useModelStore } from '../stores/models.js'
const store = useModelStore(); onMounted(() => store.load())
</script>

<style scoped>
.models-view { display: flex; flex-direction: column; gap: 16px; }
.test-result { margin-top: 8px; padding: 6px 10px; border-radius: 6px; font-size: 12px; }
.test-result.success { background: #ecfdf5; color: #059669; }
.test-result.failed { background: #fef2f2; color: #dc2626; }
</style>
