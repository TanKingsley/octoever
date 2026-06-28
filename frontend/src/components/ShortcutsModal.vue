<template>
  <div class="modal-overlay" :class="{ open }" @click.self="$emit('close')">
    <div class="modal-box" style="max-width:500px">
      <h2>⌨️ 快捷键 <button class="modal-close" @click="$emit('close')">✕</button></h2>
      <table class="shortcut-table">
        <tr v-for="s in shortcuts" :key="s.key">
          <td class="key-cell">{{ s.key }}</td>
          <td>{{ s.desc }}</td>
        </tr>
      </table>
    </div>
  </div>
</template>

<script setup>
defineProps({ open: Boolean })
defineEmits(['close'])

const shortcuts = [
  { key: 'Ctrl + Enter', desc: '执行查询' },
  { key: 'Ctrl + K', desc: '切换主题' },
  { key: 'Ctrl + B', desc: '切换侧边栏' },
  { key: 'Ctrl + H', desc: '切换右侧面板' },
  { key: 'Esc', desc: '关闭弹窗' },
]
</script>

<style scoped>
.shortcut-table { width: 100%; font-size: 13px; border-collapse: collapse; }
.shortcut-table tr { border-bottom: 1px solid var(--border); }
.shortcut-table td { padding: 8px 12px; }
.key-cell { font-family: monospace; font-weight: 600; color: var(--primary); }
</style>
