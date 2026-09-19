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
  const formCreateFromSite = ref(false)  // 「从站点创建」进入快捷模式（PICK 首屏直达）
  const formSiteId = ref('')        // 快捷模式预选归属站点（空=弹空站点选择器）
  const formStep = ref(0)           // 源表单向导的初始步（v0.96：告警总览「配置告警」直达 ⑥）
  const dsDetailId = ref(null)     // 站点详情抽屉（跨视图打开：列表行/采集源归属列）
  const dsDetailTab = ref('info')  // info | urls | sources
  const dsDefaultCategory = ref('')  // 新建站点时预填的业务分类（= 当前所在文件夹名；根级为空串）

  function open(kind, payload = {}) {
    modal.value = kind
    editing.value = payload.editing ?? null
    modalSource.value = payload.source ?? null
    snapshotVersion.value = payload.version ?? null
    snapshotView.value = payload.view ?? 'data'
    formTemplate.value = payload.template ?? null
    formCreateFromSite.value = payload.createFromSite ?? false
    formSiteId.value = payload.siteId ?? ''
    formStep.value = payload.step ?? 0
    dsDefaultCategory.value = payload.defaultCategory ?? ''
  }

  function close() {
    modal.value = null
    editing.value = null
    modalSource.value = null
    snapshotVersion.value = null
    snapshotView.value = 'data'
    formTemplate.value = null
    formCreateFromSite.value = false
    formSiteId.value = ''
    formStep.value = 0
    dsDefaultCategory.value = ''
  }

  function openDsDetail(id, tab = 'info') {
    dsDetailId.value = id
    dsDetailTab.value = tab
  }

  function closeDsDetail() {
    dsDetailId.value = null
    dsDetailTab.value = 'info'
  }

  return { modal, editing, modalSource, snapshotVersion, snapshotView, formTemplate,
           formCreateFromSite, formSiteId, formStep,
           dsDetailId, dsDetailTab, dsDefaultCategory,
           open, close, openDsDetail, closeDsDetail }
})
