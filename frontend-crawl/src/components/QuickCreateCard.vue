<template>
  <div class="wb-quick-card" role="button" tabindex="0" :aria-label="title"
       @click="on && on()" @keyup.enter="on && on()">
    <span class="q-ic" v-html="icon"></span>
    <div class="q-title">{{ title }}</div>
    <div class="q-desc">{{ desc }}</div>
  </div>
</template>

<script setup>
defineProps({
  icon: { type: String, default: '' },
  title: { type: String, required: true },
  desc: { type: String, default: '' },
  on: { type: Function, default: null },
})
</script>
