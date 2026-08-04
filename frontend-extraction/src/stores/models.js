import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from './app'

export const useModelStore = defineStore('models', () => {
  const items = ref([])
  const editing = ref(null)
  const testing = ref(null)
  const testResult = ref(null)

  async function load() {
    const app = useAppStore()
    try { const r = await app.api('/api/v1/extraction/models'); items.value = await r.json() } catch (e) {}
  }

  async function save(m) {
    const app = useAppStore()
    if (m.id) await app.api(`/api/v1/extraction/models/${m.id}`, { method: 'PUT', body: m })
    else await app.api('/api/v1/extraction/models', { method: 'POST', body: m })
    editing.value = null; load()
  }

  async function remove(id) {
    const app = useAppStore()
    await app.api(`/api/v1/extraction/models/${id}`, { method: 'DELETE' }); load()
  }

  async function test(id) {
    const app = useAppStore()
    testing.value = id; testResult.value = null
    try {
      const r = await app.api(`/api/v1/extraction/models/${id}/test`, { method: 'POST' })
      testResult.value = await r.json()
    } catch (e) { testResult.value = { status: 'failed', error: e.message } }
    testing.value = null
  }

  function openEdit(m) {
    editing.value = m ? { ...m } : { id: '', name: '', mode: 'public', base_url: '', api_key: '', model_name: 'deepseek-chat', temperature: 0.1, timeout: 60, max_tokens: 4096 }
  }

  return { items, editing, testing, testResult, load, save, remove, test, openEdit }
})
