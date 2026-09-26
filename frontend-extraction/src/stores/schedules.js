import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from './app'

export const useScheduleStore = defineStore('schedules', () => {
  const items = ref([])
  const page = ref(1)
  const pageSize = 10
  const filter = ref('')

  const filtered = computed(() => {
    let list = items.value
    if (filter.value === 'enabled') list = list.filter(s => s.schedule_enabled !== false)
    else if (filter.value === 'disabled') list = list.filter(s => s.schedule_enabled === false)
    else if (filter.value) {
      const q = filter.value.toLowerCase()
      list = list.filter(s => s.name.toLowerCase().includes(q))
    }
    return list
  })

  const paged = computed(() => {
    const s = (page.value - 1) * pageSize
    return filtered.value.slice(s, s + pageSize)
  })

  const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / pageSize)))

  async function load() {
    const app = useAppStore()
    try {
      const r = await app.api('/api/v1/extraction/schedules')
      items.value = await r.json()
    } catch (e) {}
  }

  async function toggle(id) {
    const app = useAppStore()
    try {
      await app.api(`/api/v1/extraction/tasks/${id}/schedule/toggle`, { method: 'POST' })
      load()
    } catch (e) { app.t(e.message || '启停调度失败', 'error') }
  }

  function schType(t) {
    const m = { hourly: '每小时', daily: '每天 08:00', weekly: '每周一 08:00', cron: 'Cron' }
    return m[t] || t
  }

  return { items, page, filter, filtered, paged, totalPages, load, toggle, schType }
})
