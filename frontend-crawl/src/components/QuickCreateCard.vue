<template>
  <div class="wb-quick-card" role="button" tabindex="0" :aria-label="title"
       @click="on && on()" @keyup.enter="on && on()">
    <!-- 横排（cockpit_widget 定稿）：图标块居左 + 标题/说明/行动提示居右 -->
    <span class="q-ic" v-html="icon"></span>
    <span class="q-txt">
      <span class="q-title">{{ title }}</span>
      <span v-if="desc" class="q-desc">{{ desc }}</span>
      <span class="q-go">{{ action }} <i>→</i></span>
    </span>
  </div>
</template>

<script setup>
defineProps({
  icon: { type: String, default: '' },
  title: { type: String, required: true },
  desc: { type: String, default: '' },
  action: { type: String, default: '立即开始' },
  on: { type: Function, default: null },
})
</script>
