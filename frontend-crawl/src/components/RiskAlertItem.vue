<template>
  <div class="wb-risk" :class="level" role="button" tabindex="0" :aria-label="title"
       @click="on && on()" @keyup.enter="on && on()">
    <span class="ri" v-html="icon"></span>
    <span class="rtc">
      <span class="rt">{{ title }}</span>
      <span v-if="desc" class="rd">{{ desc }}</span>
    </span>
    <span class="arr" v-html="app.icons.chevronDown"></span>
  </div>
</template>

<script setup>
import { useAppStore } from '../stores/app.js'

defineProps({
  level: { type: String, default: 'warn' },   // 'warn' | 'err'
  icon: { type: String, default: '' },
  title: { type: String, required: true },
  desc: { type: String, default: '' },
  on: { type: Function, default: null },
})

const app = useAppStore()
</script>
