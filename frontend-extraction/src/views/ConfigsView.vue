<template>
  <div class="configs-view">
    <div class="main-header"><div><h2>提取配置</h2><p>定义目标输出字段与提示词模板 — 让模型按你的规则提取</p></div><button class="btn btn-primary" @click="openNew">＋ 新建配置</button></div>
    <div class="toolbar">
      <input v-model="store.filter" placeholder="搜索配置..." class="input" style="width:200px" @input="store.page=1" />
      <button class="btn btn-primary" @click="openNew">+ 新建配置</button>
      <span class="text-muted">共 {{ store.items.length }} 条</span>
    </div>
    <div class="card-grid">
      <div v-for="c in store.paged" :key="c.id" class="card" :class="{ disabled: !c.enabled }">
        <div class="card-header">
          <span class="card-title">{{ c.name }}</span>
          <div class="card-actions">
            <button class="btn-sm" @click="store.openEdit(c)">编辑</button>
            <button class="btn-sm" @click="store.toggleEnabled(c)">{{ c.enabled ? '停用' : '启用' }}</button>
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
    <div class="pager" v-if="store.totalPages > 1">
      <button :disabled="store.page <= 1" @click="store.page--">上一页</button>
      <span>{{ store.page }} / {{ store.totalPages }}</span>
      <button :disabled="store.page >= store.totalPages" @click="store.page++">下一页</button>
    </div>

    <div v-if="store.editing" class="modal-overlay" @click.self="store.editing = null">
      <div class="modal">
        <h3>{{ store.editing.id ? '编辑配置' : '新建配置' }}</h3>
        <label>名称 <input v-model="store.editing.name" class="input" style="width:100%" /></label>
        <label>字段定义</label>
        <div v-for="(f, i) in store.editing.fields" :key="i" class="field-row">
          <input v-model="f.name" placeholder="字段名" class="input" style="width:100px" />
          <input v-model="f.label" placeholder="标签" class="input" style="width:100px" />
          <select v-model="f.type" class="input" style="width:80px">
            <option value="string">string</option><option value="number">number</option><option value="enum">enum</option>
          </select>
          <label class="checkbox-label"><input type="checkbox" v-model="f.required" /> 必填</label>
          <button class="btn-sm" @click="store.moveField(i, -1)" :disabled="i===0">↑</button>
          <button class="btn-sm" @click="store.moveField(i, 1)" :disabled="i===store.editing.fields.length-1">↓</button>
          <button class="btn-sm btn-danger" @click="store.removeField(i)">×</button>
        </div>
        <button class="btn" @click="store.addField">+ 添加字段</button>
        <label style="margin-top:12px">System Prompt <textarea v-model="store.editing.system_prompt" class="input" rows="3"></textarea></label>
        <label>User Prompt <textarea v-model="store.editing.user_prompt" class="input" rows="4"></textarea></label>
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
.field-row { display: flex; gap: 6px; align-items: center; }
.checkbox-label { font-size: 12px; display: flex; align-items: center; gap: 4px; flex-direction: row; }
</style>
