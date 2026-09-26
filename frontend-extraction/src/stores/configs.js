import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from './app'

export const useConfigStore = defineStore('configs', () => {
  const items = ref([])
  const editing = ref(null)
  const selectedIds = ref([])
  const filter = ref('')
  const page = ref(1)
  const pageSize = 10
  const confirmingDelete = ref(null)

  const filtered = computed(() => {
    let list = items.value
    if (filter.value) list = list.filter(c => c.name.toLowerCase().includes(filter.value.toLowerCase()))
    return list
  })

  const paged = computed(() => {
    const s = (page.value - 1) * pageSize
    return filtered.value.slice(s, s + pageSize)
  })

  const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize)))

  async function load() {
    try {
      const app = useAppStore()
      const r = await app.api('/api/v1/extraction/configs')
      items.value = await r.json()
    } catch (e) {}
  }

  /* 写操作：catch 后弹 error；**失败不关编辑弹窗**（`editing=null` 只在成功路径上）——
     关掉弹窗等于把用户刚填的表单丢掉，而失败恰恰是他还想再试一次的时候。 */
  async function save(c) {
    const app = useAppStore()
    try {
      if (c.id) await app.api(`/api/v1/extraction/configs/${c.id}`, { method: 'PUT', body: c })
      else await app.api('/api/v1/extraction/configs', { method: 'POST', body: c })
      editing.value = null
      load()
    } catch (e) { app.t(e.message || '保存配置失败', 'error') }
  }

  async function remove(id) {
    const app = useAppStore()
    try {
      await app.api(`/api/v1/extraction/configs/${id}`, { method: 'DELETE' })
      load()
    } catch (e) { app.t(e.message || '删除配置失败', 'error') }
  }

  async function toggleEnabled(c) {
    const app = useAppStore()
    try {
      await app.api(`/api/v1/extraction/configs/${c.id}/toggle`, { method: 'POST' })
      load()
    } catch (e) { app.t(e.message || '启停失败', 'error') }
  }

  async function openEdit(cfg) {
    if (cfg && cfg.id) {
      try {
        const app = useAppStore()
        const r = await app.api('/api/v1/extraction/configs/' + cfg.id)
        editing.value = await r.json()
      } catch (e) { editing.value = { ...cfg } }
    } else {
      editing.value = { id: '', name: '', mode: 'public', fields: [], system_prompt: '你是一位专业的数据提取助手。请从以下内容中提取指定字段，以 JSON 格式返回。', user_prompt: '请提取:\n\n{{content}}\n\n字段:\n{{field_definitions}}', output_example: '', rule_type: 'direct', rule_mappings: [], block_on_required: false }
    }
  }

  function addField() {
    if (!editing.value) return
    editing.value.fields.push({ name: '', label: '', type: 'string', required: false, description: '', validation: '', enum_values: '' })
  }

  function removeField(i) {
    if (!editing.value) return
    editing.value.fields.splice(i, 1)
  }

  function moveField(i, dir) {
    if (!editing.value) return
    const f = editing.value.fields
    const j = i + dir
    if (j < 0 || j >= f.length) return
    const tmp = f[i]; f[i] = f[j]; f[j] = tmp
  }

  return { items, editing, selectedIds, filter, page, confirmingDelete, filtered, paged, totalPages, load, save, remove, toggleEnabled, openEdit, addField, removeField, moveField }
})
