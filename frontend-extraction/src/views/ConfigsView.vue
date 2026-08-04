<template>
  <div class="configs-view">
    <!-- 工具栏 -->
    <div class="toolbar">
      <input v-model="store.filter" placeholder="搜索配置..." class="input" style="width:200px" @input="store.page=1" />
      <button class="btn btn-primary" @click="openNew">+ 新建配置</button>
      <span class="text-muted">共 {{ store.items.length }} 条</span>
    </div>

    <!-- 卡片列表 -->
    <div class="card-grid">
      <div v-for="c in store.paged" :key="c.id" class="card" :class="{ disabled: !c.enabled }">
        <div class="card-header">
          <span class="card-title">{{ c.name }}</span>
          <div class="card-actions">
            <button class="btn-sm" @click="store.openEdit(c)">编辑</button>
            <button class="btn-sm" @click="store.toggleEnabled(c)">{{ c.enabled ? '启用' : '停用' }}</button>
            <button class="btn-sm btn-danger" @click="confirmDelete(c)">删除</button>
          </div>
        </div>
        <div class="card-body">
          <span class="badge">{{ c.field_count }} 字段</span>
          <span class="badge" v-if="c.rule_type !== 'direct'">{{ c.rule_type }}</span>
          <span class="text-muted">调用 {{ c.usage_count || 0 }} 次</span>
        </div>
      </div>
    </div>

    <!-- 分页 -->
    <div class="pager" v-if="store.totalPages > 1">
      <button :disabled="store.page <= 1" @click="store.page--">上一页</button>
      <span>{{ store.page }} / {{ store.totalPages }}</span>
      <button :disabled="store.page >= store.totalPages" @click="store.page++">下一页</button>
    </div>

    <!-- 编辑弹窗 -->
    <div v-if="store.editing" class="modal-overlay" @click.self="store.editing = null">
      <div class="modal">
        <h3>{{ store.editing.id ? '编辑配置' : '新建配置' }}</h3>
        <label>名称 <input v-model="store.editing.name" class="input" /></label>

        <label>字段定义</label>
        <div v-for="(f, i) in store.editing.fields" :key="i" class="field-row">
          <input v-model="f.name" placeholder="字段名" class="input" style="width:100px" />
          <input v-model="f.label" placeholder="标签" class="input" style="width:100px" />
          <select v-model="f.type" class="input" style="width:80px">
            <option value="string">string</option>
            <option value="number">number</option>
            <option value="enum">enum</option>
          </select>
          <label class="checkbox-label"><input type="checkbox" v-model="f.required" /> 必填</label>
          <button class="btn-sm" @click="store.moveField(i, -1)" :disabled="i === 0">↑</button>
          <button class="btn-sm" @click="store.moveField(i, 1)" :disabled="i === store.editing.fields.length - 1">↓</button>
          <button class="btn-sm btn-danger" @click="store.removeField(i)">×</button>
        </div>
        <button class="btn" @click="store.addField">+ 添加字段</button>

        <label style="margin-top:12px">System Prompt
          <textarea v-model="store.editing.system_prompt" class="input" rows="3"></textarea>
        </label>
        <label>User Prompt
          <textarea v-model="store.editing.user_prompt" class="input" rows="4"></textarea>
        </label>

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
import { useConfigStore } from '../stores/configs.js'

const store = useConfigStore()

onMounted(() => store.load())

function openNew() { store.openEdit(null) }

function confirmDelete(c) {
  if (store.confirmingDelete === c.id) { store.remove(c.id); store.confirmingDelete = null }
  else store.confirmingDelete = c.id
}
</script>

<style scoped>
.configs-view { display: flex; flex-direction: column; gap: 16px; height: 100%; }
.toolbar { display: flex; gap: 12px; align-items: center; }
.card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; }
.card { background: var(--c-surface); border: 1px solid var(--c-border); border-radius: 10px; padding: 14px; }
.card.disabled { opacity: 0.5; }
.card-header { display: flex; justify-content: space-between; align-items: center; }
.card-title { font-weight: 600; font-size: 14px; }
.card-actions { display: flex; gap: 6px; }
.card-body { display: flex; gap: 8px; align-items: center; margin-top: 8px; font-size: 12px; }
.badge { background: var(--c-bg-alt); padding: 2px 8px; border-radius: 4px; font-size: 11px; }
.pager { display: flex; gap: 8px; align-items: center; justify-content: center; }
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,.4); display: flex; align-items: center; justify-content: center; z-index: 100; }
.modal { background: var(--c-surface); border-radius: 12px; padding: 24px; max-width: 640px; width: 90%; max-height: 80vh; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
.modal h3 { margin: 0; font-size: 16px; }
.modal-actions { display: flex; gap: 8px; justify-content: flex-end; margin-top: 8px; }
.field-row { display: flex; gap: 6px; align-items: center; }
.input { padding: 6px 10px; border: 1px solid var(--c-border); border-radius: 6px; font-size: 13px; background: var(--c-bg); color: var(--c-text); }
.btn { padding: 6px 14px; border: 1px solid var(--c-border); border-radius: 6px; cursor: pointer; font-size: 13px; background: var(--c-surface); color: var(--c-text); }
.btn-primary { background: #3b82f6; color: #fff; border-color: #3b82f6; }
.btn-sm { padding: 3px 8px; border: 1px solid var(--c-border); border-radius: 4px; cursor: pointer; font-size: 11px; background: var(--c-surface); }
.btn-danger { color: #ef4444; border-color: #ef4444; }
.text-muted { color: var(--c-text-muted); font-size: 12px; }
.checkbox-label { font-size: 12px; display: flex; align-items: center; gap: 4px; }
</style>
