<template>
  <nav id="leftnav">
    <div class="nav-top">
      <button :class="{ active: App.rightTab === 'history' }" @click="App.rightTab = 'history'; App.rightbarOpen = true" title="历史">📋</button>
      <button :class="{ active: App.rightTab === 'favorites' }" @click="App.rightTab = 'favorites'; App.rightbarOpen = true" title="收藏">⭐</button>
      <button @click="App.tplModalOpen = true" title="提示词模板">📝</button>
      <button @click="App.semanticOpen = true" title="语义层">🏷️</button>
      <button @click="App.insightTplOpen = true" title="洞察模板">💡</button>
      <button v-if="App.can('board_view')" @click="window.location.href='/board'" title="看板">📊</button>
      <button @click="window.location.href='/dashboard'" title="监控">📈</button>
    </div>
    <div class="nav-bottom">
      <button @click="App.toggleTheme()" :title="App.theme==='light'?'暗色':'亮色'">{{ App.theme === 'light' ? '🌙' : '☀️' }}</button>
      <button @click="App.shortcutsOpen = true" title="快捷键">⌨️</button>
      <button v-if="App.role === 'admin'" @click="App.settingsOpen = true" title="系统设置">⚙️</button>
      <a href="/user" class="nav-user-btn" :title="App.username+' @ '+App.tenant_id">👤</a>
    </div>
  </nav>
</template>

<script setup>
import { AppStore as App } from '../stores/app-store.js'
</script>

<style scoped>
#leftnav {
  width: 40px; background: var(--surface); border-right: 1px solid var(--border);
  display: flex; flex-direction: column; align-items: center; padding: 8px 0; gap: 2px;
}
.nav-top, .nav-bottom { display: flex; flex-direction: column; align-items: center; gap: 2px; }
.nav-bottom { margin-top: auto; }
.nav-user-btn, #leftnav button {
  width: 32px; height: 32px; border: none; background: transparent;
  border-radius: 6px; cursor: pointer; font-size: 14px; color: var(--text-muted);
  display: flex; align-items: center; justify-content: center; transition: all 0.15s;
  text-decoration: none;
}
.nav-user-btn:hover, #leftnav button:hover, #leftnav button.active { background: var(--primary-light); color: var(--primary); }
</style>
