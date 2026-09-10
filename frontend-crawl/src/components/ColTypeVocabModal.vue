<template>
  <div class="drawer-mask" v-escape="close" @click.self="close">
    <div class="drawer drawer-form coltype-drawer" role="dialog" aria-modal="true" aria-label="栏目类型词表">
      <div class="drawer-head">
        <div class="drawer-head-l">
          <span class="modal-title">栏目类型词表</span>
          <span class="muted" style="font-size:12px">入口链接打标 datalist 与跨站装配共用的建议词</span>
        </div>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="close"><span v-html="app.icons.close"></span></button>
      </div>

      <div class="drawer-body">
        <div class="coltype-note">
          <span class="hint">词条按此顺序展示。删除仅移除建议、不改已打标入口链接；改名词条会把链接上的旧标一并改成新词。</span>
          <span class="tag pill-ds on" style="flex-shrink:0">{{ rows.length }} 个建议词</span>
        </div>

        <div v-if="rows.length" class="coltype-list">
          <div v-for="(row, i) in rows" :key="row._k" class="coltype-row">
            <div class="coltype-order">
              <button type="button" class="icon-btn" title="上移" :aria-label="'上移 ' + row.value" :disabled="i === 0" @click="move(i, -1)">↑</button>
              <button type="button" class="icon-btn" title="下移" :aria-label="'下移 ' + row.value" :disabled="i === rows.length - 1" @click="move(i, 1)">↓</button>
            </div>
            <input class="form-input coltype-input" v-model="row.value" maxlength="50"
                   :aria-label="'词条 ' + (i + 1)" placeholder="如：应急（≤50 字）" />
            <button type="button" class="icon-btn hover-red" title="删除词条" aria-label="删除词条" @click="removeRow(i)"><span v-html="app.icons.trash"></span></button>
          </div>
        </div>
        <div v-else class="preset-empty" style="padding:16px 0">
          <div class="icon" v-html="app.icons.text"></div>
          <p>还没有建议词</p>
          <p class="muted">点下方「新增词条」；或在入口链接上自填打标，会按实际使用自动并入词表</p>
        </div>
        <button type="button" class="btn btn-ghost btn-sm" :disabled="saving" @click="addRow">
          <span v-html="app.icons.plus"></span> 新增词条
        </button>
      </div>

      <div class="drawer-foot">
        <div class="drawer-foot-nav"><span class="muted" style="font-size:11.5px">保存 = 固化顺序 / 新增 / 删除；改名（含与他词合并）同步打标</span></div>
        <div class="drawer-foot-ops">
          <button class="btn" :disabled="saving" @click="close">取消</button>
          <button class="btn btn-primary" :disabled="saving" @click="save">
            <span v-if="saving" class="spinner"></span>保存
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useDataSourceStore } from '../stores/dataSources.js'
import { useConfirmStore } from '../stores/confirm.js'

const emit = defineEmits(['close'])
const app = useAppStore()
const dsStore = useDataSourceStore()
const confirm = useConfirmStore()

/* 行对象带稳定 _k：改名 diff 按 _k 而非下标 → 重排序后不误判为改名 */
const rows = ref([])     // [{ _k, value }] 可编辑有序词条
const orig = new Map()   // _k → 打开时词条原值（trim）
const saving = ref(false)
let seq = 0

function syncFromStore() {
  rows.value = dsStore.colTypeVocab.map(v => ({ _k: 'ct_' + (++seq), value: v }))
  orig.clear()
  for (const r of rows.value) orig.set(r._k, (r.value || '').trim())
}

onMounted(async () => {
  await dsStore.loadColTypeVocab()   // 每次打开拉新鲜（含别处打标自动并入的词）
  syncFromStore()
})

function move(i, d) {
  const j = i + d
  if (j < 0 || j >= rows.value.length) return
  const t = rows.value[i]; rows.value[i] = rows.value[j]; rows.value[j] = t
}
function addRow() { rows.value.push({ _k: 'ct_' + (++seq), value: '' }) }
function removeRow(i) { rows.value.splice(i, 1) }

function dirty() {
  const cur = rows.value.map(r => (r.value || '').trim())
  const snap = (dsStore.colTypeVocab || []).map(v => (v || '').trim())
  if (cur.length !== snap.length) return true
  for (let i = 0; i < cur.length; i++) if (cur[i] !== snap[i]) return true
  return false
}

async function close() {
  if (dirty() && !saving.value) {
    const ok = await confirm.ask({
      title: '确认放弃编辑？',
      message: '词表存在未保存的修改，关闭后将丢失，确定放弃吗？',
      confirmText: '确认放弃',
    })
    if (!ok) return
  }
  emit('close')
}

async function save() {
  const final = []
  for (const r of rows.value) { const v = (r.value || '').trim(); if (v) final.push(v) }
  saving.value = true
  try {
    /* 1) 改名（含合并）：对每个「原值 ci ≠ 现值」的词条调 rename——后端同步改写已打标入口链接。
       多行指向同一新值 → 逐次 rename 服务端合并；old 一律来自词表（本弹窗打开时的词条）。 */
    for (const r of rows.value) {
      const v = (r.value || '').trim()
      if (!v) continue
      const o = orig.get(r._k) || ''
      if (o && o.toLowerCase() !== v.toLowerCase()) {
        await dsStore.renameColTypeVocab(o, v)
      }
    }
    /* 2) 整表固化：顺序 / 新增 / 删除；同名（ci）重复行合并保留首个 */
    const seen = new Set()
    const words = []
    for (const v of final) { const k = v.toLowerCase(); if (!seen.has(k)) { seen.add(k); words.push(v) } }
    await dsStore.saveColTypeVocab(words)
    orig.clear()
    for (const r of rows.value) { const v = (r.value || '').trim(); if (v) orig.set(r._k, v) }
    emit('close')
  } catch (e) {
    app.t((e && e.message) || '词表保存失败', 'error')
  } finally {
    saving.value = false
  }
}
</script>
