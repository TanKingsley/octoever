<template>
  <div id="app-root" :data-theme="App.theme">
    <div class="app-layout">
      <LeftNav />
      <SchemaPanel />
      <ChatArea />
      <RightPanel />
    </div>
    <StatusBar />
    <Modals />
  </div>
</template>

<script setup>
import { onMounted } from 'vue'
import { AppStore as App } from './stores/app-store.js'
import { QueryStore as Q } from './stores/query-store.js'
import LeftNav from './components/LeftNav.vue'
import SchemaPanel from './components/SchemaPanel.vue'
import ChatArea from './components/ChatArea.vue'
import RightPanel from './components/RightPanel.vue'
import StatusBar from './components/StatusBar.vue'
import Modals from './components/Modals.vue'

onMounted(() => {
  const el = document.getElementById('app-loading')
  if (el) { el.style.opacity = '0'; setTimeout(() => { if (el) el.style.display = 'none' }, 300) }

  App.checkHealth()
  App.loadRole()
  Q.loadSchema()
  Q.loadConversations()
  Q.loadHistory()
  Q.loadTemplates()
  Q.loadInsightTemplates()
  Q.initMaskDefault()
  Q.loadHotQueries()

  setInterval(() => App.checkHealth(), 30000)

  document.addEventListener('keydown', e => {
    const mod = e.ctrlKey || e.metaKey
    if (mod && e.key === 'k') { e.preventDefault(); App.toggleTheme() }
    if (mod && e.key === 'b') { e.preventDefault(); App.toggleSidebar() }
    if (mod && e.key === 'h') { e.preventDefault(); App.toggleRightbar() }
  })
})
</script>

<style>
#app-root { height: 100vh; display: flex; flex-direction: column; }
.app-layout { flex: 1; display: flex; overflow: hidden; }
</style>
