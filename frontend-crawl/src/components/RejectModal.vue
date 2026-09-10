<template>
  <div class="modal-overlay" v-escape="close" @click.self="close">
    <div class="modal-box compact" role="dialog" aria-modal="true" aria-label="拒绝采集源 · {{ source.name }}">
      <div class="modal-header">
        <span class="modal-title">拒绝采集源 · {{ source.name }}</span>
        <button class="btn btn-ghost btn-icon" title="关闭" aria-label="关闭" @click="$emit('close')"><span v-html="app.icons.close"></span></button>
      </div>
      <div class="modal-body">
        <div class="form-group">
          <label class="form-label">拒绝原因（将反馈给提交者）</label>
          <textarea class="form-textarea" :class="{ 'req-invalid': !!errs.reason }" data-req="reject-reason" v-model="reason" rows="4"
                    @input="errs.reason = ''" placeholder="如：授权域名过宽、来源无权威性、种子 URL 不稳定…" />
          <div v-if="errs.reason" class="field-err">{{ errs.reason }}</div>
        </div>
      </div>
      <div class="modal-footer">
        <button class="btn" @click="$emit('close')">取消</button>
        <button class="btn btn-danger" :disabled="rejecting" @click="doReject">
          <span v-if="rejecting" class="spinner"></span>
          确认拒绝
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive } from 'vue'
import { useAppStore } from '../stores/app.js'
import { useSourceStore } from '../stores/sources.js'
import { revealFieldError } from '../utils/fieldError.js'

const props = defineProps({ source: { type: Object, required: true } })
const emit = defineEmits(['close', 'rejected'])
const app = useAppStore()
const store = useSourceStore()
/* v-escape 值在渲染期即求值，不能写 $emit('close')（会开起即关）——传 close 函数才安全 */
function close() { emit('close') }

const reason = ref('')
const errs = reactive({ reason: '' })   // 就地错误：文案真值驱动红框/定位闪烁
const rejecting = ref(false)

async function doReject() {
  if (!reason.value.trim()) {
    revealFieldError(errs, 'reason', '请填写拒绝原因', '[data-req="reject-reason"]')
    return
  }
  rejecting.value = true
  try {
    await store.rejectSource(props.source.id, reason.value.trim())
    emit('rejected')
  } finally { rejecting.value = false }
}
</script>
