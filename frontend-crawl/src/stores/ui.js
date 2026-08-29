/* UI store —— 弹窗状态（form/check/reject/snapshot）跨视图共享。
   视图组件只负责 emit 事件，App.vue 统一渲染弹窗。 */
import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useUiStore = defineStore('ui', () => {
  const modal = ref(null)          // form | templates | check | reject | snapshot
  const editing = ref(null)
  const modalSource = ref(null)
  const snapshotVersion = ref(null)
  const snapshotView = ref('data') // data | config（快照弹窗初始页签）
  const formTemplate = ref(null)   // 「从模板创建」选中模板（回填表单）

  function open(kind, payload = {}) {
    modal.value = kind
    editing.value = payload.editing ?? null
    modalSource.value = payload.source ?? null
    snapshotVersion.value = payload.version ?? null
    snapshotView.value = payload.view ?? 'data'
    formTemplate.value = payload.template ?? null
  }

  function close() {
    modal.value = null
    editing.value = null
    modalSource.value = null
    snapshotVersion.value = null
    snapshotView.value = 'data'
    formTemplate.value = null
  }

  return { modal, editing, modalSource, snapshotVersion, snapshotView, formTemplate, open, close }
})
