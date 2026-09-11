<template>
  <div v-if="msg" class="inline-err" role="alert">
    <span class="inline-err-tx">{{ msg }}</span>
    <button class="inline-err-x" type="button" aria-label="关闭" title="关闭" @click="$emit('close')">×</button>
  </div>
</template>

<script setup>
/* 就地失败条（样式在 crawl.css 的 .inline-err）——配合 utils/actionError.js 使用：
   动作失败长在触发它的卡片/区块里，而不是飘到屏幕右下角的全局提示队列。
   msg 为空即不渲染（默认态零占位）；× 只是收起，用户可再点一次动作重试。 */
defineProps({ msg: { type: String, default: '' } })
defineEmits(['close'])
</script>
