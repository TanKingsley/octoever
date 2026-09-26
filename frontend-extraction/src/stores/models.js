import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useAppStore } from './app'

export const useModelStore = defineStore('models', () => {
  const items = ref([])
  const editing = ref(null)
  const testing = ref(null)
  const testResult = ref(null)
  const lastTestId = ref(null)

  async function load() {
    const app = useAppStore()
    try { const r = await app.api('/api/v1/extraction/models'); items.value = await r.json() } catch (e) {}
  }

  async function save(m) {
    const app = useAppStore()
    try {
      if (m.id) {
        await app.api(`/api/v1/extraction/models/${m.id}`, { method: 'PUT', body: m })
        const idx=items.value.findIndex(x=>x.id===m.id)
        if(idx>=0){ const cur=items.value[idx]; Object.assign(cur,m); items.value[idx]=cur }
      } else {
        const r=await app.api('/api/v1/extraction/models', { method: 'POST', body: m })
        load()
      }
      editing.value = null
    } catch (e) { app.t(e.message || '保存模型失败', 'error') }   // 弹窗保持打开，别丢表单
  }

  async function remove(id) {
    const app = useAppStore()
    try {
      await app.api(`/api/v1/extraction/models/${id}`, { method: 'DELETE' }); load()
    } catch (e) { app.t(e.message || '删除模型失败', 'error') }
  }

  /* ⛔ `@no-toast-ok` 理由：失败走**内联结果面板**，不弹 toast ——
     `testResult.value = { status:'failed', error }`（catch 里那句），面板就渲染在按钮旁边。
     弹一条 toast 反而是重复：用户刚点完「测试」，眼睛就在那个位置上。 */
  async function test(id, body) {
    // body 传入 = 测弹窗表单里的当前参数（新建 _new 或编辑已有模型）；
    // 否则 = 测已保存的模型配置（卡片 ⚡ 图标 / 批量测试）。
    const app = useAppStore()
    testing.value = id; testResult.value = null; lastTestId.value = id
    const useForm = !!(body || id === '_new')
    try {
      let r
      if (useForm) {
        // 未保存的新配置：走 _test_unsaved，直接用表单参数测（/models/_new/test 会 404「模型配置不存在」）
        r = await app.api('/api/v1/extraction/models/_test_unsaved', { method: 'POST', body: body || editing.value })
      } else {
        r = await app.api(`/api/v1/extraction/models/${id}/test`, { method: 'POST' })
      }
      testResult.value = await r.json()
      // 表单测试（新建/编辑中）只影响弹窗内展示，不动已保存模型的 last_test_ok
      if (useForm) { testing.value = null; setTimeout(()=>{testResult.value=null;lastTestId.value=null},3000); return }
      if(testResult.value.status==='success'){
        const m=items.value.find(x=>x.id===id)
        if(m){m.last_test_ok=true;m.last_test_msg=testResult.value.duration_ms+'ms'}
        if(editing.value&&editing.value.id===id){editing.value.last_test_ok=true;editing.value.last_test_msg=testResult.value.duration_ms+'ms'}
      }else{
        const m=items.value.find(x=>x.id===id)
        if(m){m.last_test_ok=false;m.last_test_msg=testResult.value.error||'连接失败'}
        if(editing.value&&editing.value.id===id){editing.value.last_test_ok=false;editing.value.last_test_msg=testResult.value.error||'连接失败'}
      }
    } catch (e) { testResult.value = { status: 'failed', error: e.message } }
    testing.value = null
    setTimeout(()=>{testResult.value=null;lastTestId.value=null},3000)
  }

  function openEdit(m) {
    editing.value = m ? { ...m, max_tokens: m.max_tokens||4096 } : { id: '', name: '', mode: 'public', base_url: '', api_key: '', model_name: 'deepseek-chat', temperature: 0.1, timeout: 60, max_tokens: 4096, dify_inputs: '[]' }
  }

  return { items, editing, testing, testResult, lastTestId, load, save, remove, test, openEdit }
})
