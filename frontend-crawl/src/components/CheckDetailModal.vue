<template>
  <div class="modal-overlay" @click.self="$emit('close')">
    <div class="modal-box compact">
      <div class="modal-header">
        <span class="modal-title">自动检查明细 · {{ source.name }}</span>
        <button class="btn btn-ghost btn-icon" @click="$emit('close')"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="modal-body">
        <div class="form-grid">
          <div class="form-group">
            <label class="form-label">状态</label>
            <span class="tag" :style="pill" style="padding:3px 10px">{{ STATUS_LABEL[source.status] }}</span>
          </div>
          <div class="form-group">
            <label class="form-label">创建时间</label>
            <div style="font-size:12.5px;color:var(--c-text-secondary)">{{ fmt(source.created_at) }}</div>
          </div>
          <div class="form-group">
            <label class="form-label">类型</label>
            <div style="font-size:12.5px;color:var(--c-text-secondary)">{{ TYPE_LABEL[source.type] || source.type }}</div>
          </div>
          <div class="form-group">
            <label class="form-label">检查时间</label>
            <div style="font-size:12.5px;color:var(--c-text-secondary)">{{ lastCheck.checked_at ? fmt(lastCheck.checked_at) : '—' }}</div>
          </div>
          <div class="form-group full">
            <label class="form-label">种子 URL</label>
            <div style="font-size:12px;color:var(--c-text-secondary);line-height:1.6;max-height:120px;overflow:auto;font-family:var(--font-mono)">
              <div v-for="(s,i) in source.seeds" :key="i">{{ s }}</div>
            </div>
          </div>
          <div class="form-group full">
            <label class="form-label">授权域名</label>
            <div style="font-size:12px;color:var(--c-text-secondary);line-height:1.6">{{ (source.allowed_domains || []).join('、') }}</div>
          </div>
        </div>

        <div class="sec-head" style="margin-top:8px"><h3 style="font-size:13px">检查项</h3></div>
        <div class="ac-checks" style="margin-bottom:10px">
          <span v-if="!checks.length" class="check-chip ok">自动检查通过</span>
          <span v-for="it in checks" :key="it.name" class="check-chip" :class="it.ok ? 'ok' : 'fail'">
            {{ it.ok ? '✓' : '✗' }} {{ it.name }}
          </span>
        </div>
        <div v-for="it in checks.filter(c => !c.ok)" :key="it.name + '-d'" class="form-hint" style="color:var(--c-danger);margin-bottom:4px">
          <b>{{ it.name }}</b>：{{ it.detail || '未通过' }}
        </div>

        <div v-if="source.reject_reason" class="run-line">
          <span class="run-err">拒绝原因：{{ source.reject_reason }}</span>
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn btn-primary" @click="$emit('close')">知道了</button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { STATUS_LABEL, TYPE_LABEL } from '../stores/sources.js'

const props = defineProps({ source: { type: Object, required: true } })
defineEmits(['close'])
const app = useAppStore()

const lastCheck = computed(() => props.source.last_check || {})
const checks = computed(() => (props.source.last_check && props.source.last_check.items) || [])
const pill = computed(() => {
  const map = {
    draft: { background: 'var(--c-surface-alt)', color: 'var(--c-text-muted)' },
    auto_check: { background: 'var(--c-info-light)', color: 'var(--c-info)' },
    pending_approval: { background: 'var(--c-warning-light)', color: '#d97706' },
    approved: { background: 'var(--c-success-light)', color: 'var(--c-success)' },
    rejected: { background: 'var(--c-danger-light)', color: 'var(--c-danger)' },
  }
  return map[props.source.status] || map.draft
})
function fmt(s) { return s ? String(s).slice(0, 19).replace('T', ' ') : '—' }
</script>
