<template>
  <div class="models-view">
    <div class="toolbar">
      <button class="btn btn-primary" @click="store.openEdit(null)">+ 新建模型</button>
      <span class="text-muted">共 {{ store.items.length }} 个</span>
    </div>

    <div class="card-grid">
      <div v-for="m in store.items" :key="m.id" class="card">
        <div class="card-header">
          <span class="card-title">{{ m.name }}</span>
          <div class="card-actions">
            <button class="btn-sm" @click="store.openEdit(m)">编辑</button>
            <button class="btn-sm" @click="store.test(m.id)" :disabled="store.testing === m.id">
              {{ store.testing === m.id ? '测试中...' : '测试' }}
            </button>
            <button class="btn-sm btn-danger" @click="store.remove(m.id)">删除</button>
          </div>
        </div>
        <div class="card-body">
          <span class="badge">{{ m.mode }}</span>
          <span class="text-muted">{{ m.model_name }}</span>
          <span class="text-muted" v-if="m.last_test_ok">✅ {{ m.last_test_msg }}</span>
        </div>
        <div v-if="store.testResult && store.testing === null" class="test-result" :class="store.testResult.status">
          {{ store.testResult.status === 'success' ? `✅ ${store.testResult.message} (${store.testResult.duration_ms}ms)` : `❌ ${store.testResult.error}` }}
        </div>
      </div>
    </div>

    <!-- 编辑弹窗 -->
    <div v-if="store.editing" class="modal-overlay" @click.self="store.editing = null">
      <div class="modal">
        <h3>{{ store.editing.id ? '编辑模型' : '新建模型' }}</h3>
        <label>名称 <input v-model="store.editing.name" class="input" style="width:100%" /></label>
        <label>模式
          <select v-model="store.editing.mode" class="input" style="width:100%">
            <option value="public">默认 (OpenAI 兼容)</option>
            <option value="anthropic">Anthropic</option>
            <option value="poweragent">PowerAgent</option>
            <option value="fastgpt">FastGPT</option>
            <option value="dify">Dify</option>
          </select>
        </label>
        <label>Base URL <input v-model="store.editing.base_url" class="input" style="width:100%" /></label>
        <label>Model Name <input v-model="store.editing.model_name" class="input" style="width:100%" /></label>
        <label>API Key <input v-model="store.editing.api_key" class="input" style="width:100%" type="password" /></label>
        <div class="modal-actions">
          <button class="btn" @click="store.editing = null">取消</button>
          <button class="btn btn-primary" @click="store.save(store.editing)">保存</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { useModelStore } from '../stores/models.js'

const store = useModelStore()
onMounted(() => store.load())
</script>

<style scoped>
.models-view { display: flex; flex-direction: column; gap: 16px; }
.toolbar { display: flex; gap: 12px; align-items: center; }
.card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; }
.card-header { display: flex; justify-content: space-between; align-items: center; }
.card-title { font-weight: 600; font-size: 14px; }
.card-actions { display: flex; gap: 6px; }
.card-body { display: flex; gap: 8px; align-items: center; margin-top: 8px; font-size: 12px; flex-wrap: wrap; }
.badge { background: var(--c-bg-alt); padding: 2px 8px; border-radius: 4px; font-size: 11px; }
.test-result { margin-top: 8px; padding: 6px 10px; border-radius: 6px; font-size: 12px; }
.test-result.success { background: #ecfdf5; color: #059669; }
.test-result.failed { background: #fef2f2; color: #dc2626; }
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--c-surface); border-radius: 12px; padding: 24px; max-width: 500px; width: 90%; max-height: 80vh; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
.modal h3 { margin: 0; font-size: 16px; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 8px; }
.input { padding: 6px 10px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 13px; background: var(--c-bg); color: var(--c-text); width: 100%; }
.btn { padding: 6px 14px; border: 1px solid var(--c-border); border-radius: 6px; cursor: pointer; font-size: 13px; background: var(--c-surface); color: var(--c-text); }
.btn-primary { background: #3b82f6; color: #fff; border-color: #3b82f6; }
.btn-sm { padding: 3px 8px; border: 1px solid var(--c-border); border-radius: 4px; cursor: pointer; font-size: 11px; background: var(--c-surface); }
.btn-danger { color: #ef4444; border-color: #ef4444; }
.text-muted { color: var(--c-text-muted); font-size: 12px; }
</style>
