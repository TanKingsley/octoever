<template>
  <div id="app">
    <aside class="sidebar">
      <div class="sidebar-brand">
        <a href="/" class="logo">←</a><h1>智能提取</h1>
      </div>
      <nav class="sidebar-nav">
        <div class="nav-item" :class="{ active: app.activeTab === 'tasks' }" @click="app.activeTab = 'tasks'">
          <span v-html="icons.task" style="width:16px;height:16px;display:inline-flex;"></span> 任务中心
        </div>
        <div class="nav-item" :class="{ active: app.activeTab === 'dag' }" @click="app.activeTab = 'dag'">
          <span v-html="icons.link" style="width:16px;height:16px;display:inline-flex;"></span> 任务链
        </div>
        <div class="nav-item" :class="{ active: app.activeTab === 'schedules' }" @click="app.activeTab = 'schedules'">
          <span v-html="icons.clock" style="width:16px;height:16px;display:inline-flex;"></span> 定时任务
        </div>
        <div class="nav-item" :class="{ active: app.activeTab === 'configs' }" @click="app.activeTab = 'configs'">
          <span v-html="icons.config" style="width:16px;height:16px;display:inline-flex;"></span> 提取配置
        </div>
        <div class="nav-item" :class="{ active: app.activeTab === 'models' }" @click="app.activeTab = 'models'">
          <span v-html="icons.robot" style="width:16px;height:16px;display:inline-flex;"></span> 模型配置
        </div>
        <div class="nav-item" :class="{ active: app.activeTab === 'review-desk' }" @click="app.activeTab = 'review-desk'">
          <span v-html="icons.approval" style="width:16px;height:16px;display:inline-flex;"></span> 数据审校
        </div>
      </nav>
    </aside>

    <main class="main-content">
      <TasksView v-if="app.activeTab === 'tasks'" />
      <ConfigsView v-if="app.activeTab === 'configs'" />
      <ModelsView v-if="app.activeTab === 'models'" />
      <SchedulesView v-if="app.activeTab === 'schedules'" />
      <ReviewDeskView v-if="app.activeTab === 'review-desk'" />
      <SettingsView v-if="app.activeTab === 'sys'" />
      <DagView v-if="app.activeTab === 'dag'" />
      <div v-else-if="!['tasks','configs','models','schedules','review-desk','sys','dag'].includes(app.activeTab)" class="placeholder-tab">
        <p>📦 Tab "{{ app.activeTab }}" — 迁移中</p>
        <p style="color:var(--c-text-muted);">CDN 原版仍可用：<a href="/extraction">/extraction</a></p>
      </div>
    </main>

    <!-- Toast -->
    <div class="toast-container">
      <div v-for="(t, i) in app.toasts" :key="i" :class="'toast toast-' + t.ty">{{ t.msg }}</div>
    </div>
  </div>
</template>

<script setup>
import { useAppStore } from './stores/app.js'
import ConfigsView from './views/ConfigsView.vue'
import TasksView from './views/TasksView.vue'
import ModelsView from './views/ModelsView.vue'
import SchedulesView from './views/SchedulesView.vue'
import ReviewDeskView from './views/ReviewDeskView.vue'
import SettingsView from './views/SettingsView.vue'
import DagView from './views/DagView.vue'

const app = useAppStore()
const icons = window.Icons || {}
</script>

<style>
/* 复用 extraction.css，此处只补项目特有样式 */
.main-content { flex: 1; overflow-y: auto; padding: 20px; }
.placeholder-tab { display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100%; color: var(--c-text); font-size: 16px; gap: 8px; }
.toast-container { position: fixed; top: 12px; right: 12px; z-index: 9999; display: flex; flex-direction: column; gap: 6px; }
.toast { padding: 8px 16px; border-radius: 8px; font-size: 13px; color: #fff; }
.toast-success { background: #10b981; }
.toast-error { background: #ef4444; }
.toast-warning { background: #f59e0b; }
</style>
