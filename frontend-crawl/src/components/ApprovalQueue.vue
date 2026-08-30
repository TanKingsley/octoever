<template>
  <section class="sec" v-if="store.pending.length">
    <div class="sec-head">
      <h3>审批队列 <span class="count">{{ store.pending.length }}</span></h3>
      <span class="hint">自动合规检查已通过，等待超管人工批准后启用</span>
      <div class="spacer"></div>
      <button class="btn btn-ghost btn-sm" @click="store.loadPending()">
        <span v-html="app.icons.refresh"></span> 刷新
      </button>
    </div>

    <div v-for="s in store.pending" :key="s.id" class="approval-card">
      <div class="ac-body">
        <div class="ac-name">
          {{ s.name }}
          <span class="tag status-pill" style="background:var(--c-warning-light);color:var(--c-warning-strong)">{{ TYPE_LABEL[s.type] || s.type }}</span>
          <span class="field-tag">seeds × {{ (s.seeds || []).length }}</span>
        </div>
        <div class="ac-sub">
          <span>创建于 {{ fmtDate(s.created_at) }}</span>
          <span v-if="s.last_check && s.last_check.checked_at">自动检查 {{ fmtDate(s.last_check.checked_at) }}</span>
          <span>{{ (s.allowed_domains || []).slice(0, 2).join(' · ') }}</span>
        </div>
        <div class="ac-checks">
          <span v-if="!(s.last_check && s.last_check.items && s.last_check.items.length)" class="check-chip ok">✓ 自动检查通过</span>
          <span v-for="it in (s.last_check && s.last_check.items || [])" :key="it.name"
                class="check-chip" :class="it.ok ? 'ok' : 'fail'" :title="it.detail || ''">
            {{ it.ok ? '✓' : '✗' }} {{ it.name }}
          </span>
        </div>
      </div>
      <div class="ac-actions">
        <button class="btn btn-ghost btn-sm" @click="$emit('view', s)">
          <span v-html="app.icons.eye"></span> 检查明细
        </button>
        <button class="btn btn-danger btn-sm" @click="$emit('reject', s)">
          <span v-html="app.icons.close"></span> 拒绝
        </button>
        <button class="btn btn-success btn-sm" :disabled="busyApprove.has(s.id)" @click="approve(s)">
          <span v-if="busyApprove.has(s.id)" class="spinner"></span><span v-else v-html="app.icons.check"></span> 批准
        </button>
      </div>
    </div>
  </section>
</template>

<script setup>
import { reactive } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore, TYPE_LABEL } from '../stores/sources.js'

const app = useAppStore()
const store = useSourceStore()
// A5 防双击：批准按卡片独立 in-flight guard（点击的卡显示 spinner+禁用，其余卡不受影响）
const busyApprove = reactive(new Set())

function fmtDate(s) { return s ? String(s).slice(0, 16).replace('T', ' ') : '—' }
async function approve(s) {
  busyApprove.add(s.id)
  try { await store.approveSource(s.id) } finally { busyApprove.delete(s.id) }
}
</script>
