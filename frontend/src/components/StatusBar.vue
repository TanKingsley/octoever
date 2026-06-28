<template>
  <div id="status-bar">
    <span>
      <span class="dot" :class="App.health.database_connected ? 'ok' : 'down'" />
      {{ App.health.database_dialect || 'DB' }}
    </span>
    <span>
      <span class="dot" :class="App.health.chroma_ok ? 'ok' : 'down'" />
      Cache
    </span>
    <span>
      <span class="dot" :class="App.health.llm_configured ? 'ok' : 'down'" />
      LLM
    </span>
    <span class="flex-1" />
    <span v-if="App.username">{{ App.userInfo }}</span>
    <span style="margin-left:8px;cursor:pointer" @click="App.logout()">🚪</span>
  </div>
</template>

<script setup>
import { AppStore as App } from '../stores/app-store.js'
</script>
