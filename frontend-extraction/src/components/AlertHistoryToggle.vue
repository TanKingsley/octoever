<template>
<div class="alert-octopus-empty" @click="$emit('toggle')" style="cursor:pointer;">
  <div class="speech-bubble" :key="currentLine">
    <div class="bubble-text">{{ displayText }}<span v-if="isTyping" class="cursor"></span></div>
  </div>
  <div class="octopus-container">
    <div class="tentacles-back"><div v-for="i in 4" :key="'tb'+i" :class="'tentacle-back tb'+i"></div></div>
    <div class="octopus-body" :class="{ alarm: isAlarm }">
      <div class="siren"><div class="siren-light" :class="{ flash: isFlashing }"></div><div class="siren-base"></div></div>
      <div class="eyes">
        <div class="eye left" :class="{ blink: isBlinking }"><div class="eyebrow left" :class="{ angry: isAlarm }"></div><div class="pupil"></div><div class="eye-shine"></div></div>
        <div class="eye right" :class="{ blink: isBlinking }"><div class="eyebrow right" :class="{ angry: isAlarm }"></div><div class="pupil"></div><div class="eye-shine"></div></div>
      </div>
      <div class="cheek left" :class="{ red: isAlarm }"></div><div class="cheek right" :class="{ red: isAlarm }"></div>
      <div class="mouth" :class="mouthClass"></div>
      <div v-if="isAlarm" class="sweat left">💧</div><div v-if="isAlarm" class="sweat right">💧</div>
    </div>
    <div class="tentacles-front"><div v-for="i in 4" :key="'tf'+i" :class="'tentacle-front tf'+i"></div></div>
    <div v-if="isAlarm" class="alarm-ring ring1"></div><div v-if="isAlarm" class="alarm-ring ring2"></div>
  </div>
  <div class="hint"><span class="hint-arrow">👆</span>{{ hintText }}</div>
</div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
defineEmits(['toggle'])

/* ⚠️ **本文件是 frontend-alerts 那份的副本**（v0.96 告警通知并回提取模块时抄的）。
   本仓没有跨 SPA 的共享源码，两个前端各自持一份自己的副本（用户明确选定）——
   改这里**不要**顺手去同步另一份，它们是两个会各自演化的产品面。

   v0.92：告警页拆成「规则 / 渠道 / 历史」三屏后，这章的落点从「历史面板关着时」变成
   「一条规则都没有时的规则屏空状态」—— 台词原本就全在讲「0 条规则」，原意是对得上的，
   只有那些指方向的（左/右）得改：三屏里没有左右了，可点的目标就是它自己。
   ⚠️ 其余「0 条规则」的玩笑一句都别动。
   （v0.96 并回提取后落点没变：仍是**提取规则屏**一条规则都没有时的空状态 —— 这一屏
   本来就只属于提取，它读的 `alert_rules` 由 `alerts/trigger.py` 对提取任务求值。） */
const lines = [
  "警报！警报！还没有配置任何规则！","我的 8 只触手都在发抖，因为一条规则都没有...","再不加规则，我就要自己写一条告警自己了 🚨",
  "本章鱼已开启 panic 模式，请立即配置规则","0 条规则 = 100% 焦虑，这是章鱼算出来的","空空如也，空空如也，心里也空空如也",
  "触手一伸——啥也没抓到，规则呢？","再不配置规则，我就要给老板发告警邮件了","当前系统安全指数：🐙（就是我自己，啥也没干）",
  "点我一下，就不 panic","本章鱼已经准备好接收告警了，你倒是发啊","规则为 0，心情为负，触手打结",
  "我数了 8 遍，确实是 0 条规则，没数错","配置规则送触手按摩，不配置规则触手敲你",
]
const hintLines = ["点我新建规则，让本章鱼有活干","上面就能新建规则","没有规则 = 没有监控 = 章鱼失业","加个规则吧，我的触手已经饥渴难耐了","点我一下，就不 panic"]

const currentLineIndex = ref(0); const currentHintIndex = ref(0)
const displayText = ref(''); const isTyping = ref(true)
const isBlinking = ref(false); const isAlarm = ref(false); const isFlashing = ref(false)

const currentLine = computed(() => lines[currentLineIndex.value])
const hintText = computed(() => hintLines[currentHintIndex.value])
const mouthClass = computed(() => { if (isAlarm.value) return 'panic'; const moods = ['worried', 'sad', 'o-shape', 'flat']; return moods[currentLineIndex.value % moods.length] })

let typeTimer = null; let lineTimer = null; let blinkTimer = null; let flashTimer = null

function typeLine() {
  const line = currentLine.value; let charIndex = 0; displayText.value = ''; isTyping.value = true; isAlarm.value = currentLineIndex.value % 3 === 0
  function typeChar() { if (charIndex < line.length) { displayText.value = line.substring(0, charIndex + 1); charIndex++; typeTimer = setTimeout(typeChar, 25 + Math.random() * 40) } else { isTyping.value = false; lineTimer = setTimeout(() => { currentLineIndex.value = (currentLineIndex.value + 1) % lines.length; currentHintIndex.value = (currentHintIndex.value + 1) % hintLines.length; typeLine() }, 3000) } }
  typeChar()
}
function randomBlink() { isBlinking.value = true; setTimeout(() => { isBlinking.value = false }, 150); blinkTimer = setTimeout(randomBlink, 1500 + Math.random() * 3000) }
function flashSiren() { isFlashing.value = !isFlashing.value; flashTimer = setTimeout(flashSiren, 600) }

onMounted(() => { typeLine(); randomBlink(); flashSiren() })
onUnmounted(() => { clearTimeout(typeTimer); clearTimeout(lineTimer); clearTimeout(blinkTimer); clearTimeout(flashTimer) })
</script>

<style scoped>
/* 共享表里 .hint-arrow 挂的是 pointLeft（水平方向，extraction.css:587）。三屏之后箭头改成朝上
   （指向页头的「新建规则」按钮），水平晃动就成了「指着上面却左右摇」，故在本组件 scope 内覆盖成
   竖直的 —— 不动那个只可链接、不可编辑的共享文件。 */
.hint-arrow{animation:octoPointUp 1.5s ease-in-out infinite}
@keyframes octoPointUp{0%,100%{transform:translateY(0)}50%{transform:translateY(-4px)}}
</style>
