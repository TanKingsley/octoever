<template>
  <!-- Prompt Template Modal -->
  <TplModal :open="App.tplModalOpen" @close="App.tplModalOpen = false" />

  <!-- Insight Template Modal -->
  <InsightTplModal :open="App.insightTplOpen" @close="App.insightTplOpen = false" />

  <!-- Semantic Modal -->
  <SemanticModal :open="App.semanticOpen" @close="App.semanticOpen = false" />

  <!-- Parameter Templates Modal -->
  <ParamModal :open="App.paramModalOpen" @close="App.paramModalOpen = false" />

  <!-- Shortcuts Modal -->
  <ShortcutsModal :open="App.shortcutsOpen" @close="App.shortcutsOpen = false" />

  <!-- Settings Modal -->
  <SettingsModal :open="App.settingsOpen" @close="App.settingsOpen = false" />
</template>

<script setup>
import { AppStore as App } from '../stores/app-store.js'
import TplModal from './TplModal.vue'
import InsightTplModal from './InsightTplModal.vue'
import SemanticModal from './SemanticModal.vue'
import ParamModal from './ParamModal.vue'
import ShortcutsModal from './ShortcutsModal.vue'
import SettingsModal from './SettingsModal.vue'
</script>
