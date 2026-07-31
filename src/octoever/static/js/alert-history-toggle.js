/* 告警历史面板折叠/展开按钮组件 — 待集成到 extraction.html */

const AlertHistoryToggle = {
  template: `
  <div class="alert-octopus-empty">
    <!-- 气泡 -->
    <div class="speech-bubble" :key="currentLineIndex">
      <div class="bubble-text">
        {{ displayText }}
        <span v-if="isTyping" class="cursor"></span>
      </div>
    </div>

    <!-- 八爪鱼 -->
    <div class="octopus-container">
      <!-- 警灯 -->
      <div class="siren"><div class="siren-light" :class="{flash:isFlashing}"></div><div class="siren-base"></div></div>
      <!-- 身体 -->
      <div class="octopus-body" :class="{alarm:isAlarm}">
        <div class="eyes">
          <div class="eye" :class="{blink:isBlinking}"><div class="eyebrow left" :class="{angry:isAlarm}"></div><div class="pupil"></div><div class="eye-shine"></div></div>
          <div class="eye" :class="{blink:isBlinking}"><div class="eyebrow right" :class="{angry:isAlarm}"></div><div class="pupil"></div><div class="eye-shine"></div></div>
        </div>
        <div class="cheek left" :class="{red:isAlarm}"></div>
        <div class="cheek right" :class="{red:isAlarm}"></div>
        <div class="mouth" :class="mouthClass"></div>
      </div>
      <!-- 波纹 -->
      <div v-if="isAlarm" class="alarm-ring ring1"></div>
      <div v-if="isAlarm" class="alarm-ring ring2"></div>
    </div>

    <!-- 底部提示 -->
    <div class="hint">
      <span class="hint-arrow">👈</span>
      {{ hintText }}
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'

// 告警台词库（更焦虑、更紧迫）
const lines = [
  "警报！警报！左边还没有配置任何规则！",
  "我的 8 只触手都在发抖，因为一条规则都没有...",
  "再不加规则，我就要自己写一条告警自己了 🚨",
  "本章鱼已开启 panic 模式，请立即配置规则",
  "0 条规则 = 100% 焦虑，这是章鱼算出来的",
  "左边空空如也，右边空空如也，心里也空空如也",
  "触手一伸——啥也没抓到，规则呢？",
  "我的 KPI 是监控 100 个任务，现在监控 0 个",
  "再不配置规则，我就要给老板发告警邮件了",
  "当前系统安全指数：🐙（就是我自己，啥也没干）",
  "左边点一下，右边就不 panic",
  "本章鱼已经准备好接收告警了，你倒是发啊",
  "规则为 0，心情为负，触手打结",
  "我数了 8 遍，确实是 0 条规则，没数错",
  "配置规则送触手按摩，不配置规则触手敲你",
]

const hintLines = [
  "点左边新建规则，让本章鱼有活干",
  "← 往这边看，新建规则",
  "没有规则 = 没有监控 = 章鱼失业",
  "加个规则吧，我的触手已经饥渴难耐了",
  "左边点一下，右边就不 panic",
]

const currentLineIndex = ref(0)
const currentHintIndex = ref(0)
const displayText = ref('')
const isTyping = ref(true)
const isBlinking = ref(false)
const isAlarm = ref(false)
const isFlashing = ref(false)

const currentLine = computed(() => lines[currentLineIndex.value])
const hintText = computed(() => hintLines[currentHintIndex.value])
const mouthClass = computed(() => {
  if (isAlarm.value) return 'panic'
  const moods = ['worried', 'sad', 'o-shape', 'flat']
  return moods[currentLineIndex.value % moods.length]
})

let typeTimer = null
let lineTimer = null
let blinkTimer = null
let alarmTimer = null
let flashTimer = null

function typeLine() {
  const line = currentLine.value
  let charIndex = 0
  displayText.value = ''
  isTyping.value = true

  // 每 3 句触发一次 panic 模式
  isAlarm.value = currentLineIndex.value % 3 === 0

  function typeChar() {
    if (charIndex < line.length) {
      displayText.value = line.substring(0, charIndex + 1)
      charIndex++
      typeTimer = setTimeout(typeChar, 25 + Math.random() * 40)
    } else {
      isTyping.value = false
      lineTimer = setTimeout(() => {
        currentLineIndex.value = (currentLineIndex.value + 1) % lines.length
        currentHintIndex.value = (currentHintIndex.value + 1) % hintLines.length
        typeLine()
      }, 3000)
    }
  }
  typeChar()
}

function randomBlink() {
  isBlinking.value = true
  setTimeout(() => { isBlinking.value = false }, 150)
  blinkTimer = setTimeout(randomBlink, 1500 + Math.random() * 3000)
}

function flashSiren() {
  isFlashing.value = !isFlashing.value
  flashTimer = setTimeout(flashSiren, 600)
}

onMounted(() => {
  typeLine()
  randomBlink()
  flashSiren()
})

onUnmounted(() => {
  clearTimeout(typeTimer)
  clearTimeout(lineTimer)
  clearTimeout(blinkTimer)
  clearTimeout(alarmTimer)
  clearTimeout(flashTimer)
})
</script>

<style scoped>
.alert-octopus-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 420px;
  padding: 40px 20px;
  text-align: center;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: #fafbfc;
}

/* ===== 气泡（告警风格） ===== */
.speech-bubble {
  position: relative;
  background: #fff;
  border: 2px solid #ff6b6b;
  border-radius: 20px;
  padding: 16px 24px;
  max-width: 380px;
  margin-bottom: 20px;
  box-shadow: 0 4px 20px rgba(255, 107, 107, 0.15);
  animation: bubblePop 0.4s cubic-bezier(0.34, 1.56, 0.64, 1);
}

.speech-bubble::before {
  content: '';
  position: absolute;
  bottom: -12px;
  left: 50%;
  transform: translateX(-50%);
  border-left: 12px solid transparent;
  border-right: 12px solid transparent;
  border-top: 12px solid #ff6b6b;
}

.speech-bubble::after {
  content: '';
  position: absolute;
  bottom: -9px;
  left: 50%;
  transform: translateX(-50%);
  border-left: 12px solid transparent;
  border-right: 12px solid transparent;
  border-top: 12px solid #fff;
}

.bubble-text {
  font-size: 15px;
  color: #333;
  line-height: 1.6;
  min-height: 24px;
}

.cursor {
  display: inline-block;
  width: 2px;
  height: 18px;
  background: #ff6b6b;
  animation: blink 1s step-end infinite;
  vertical-align: middle;
  margin-left: 2px;
}

/* ===== 告警八爪鱼 ===== */
.octopus-container {
  position: relative;
  width: 200px;
  height: 200px;
  margin: 10px 0;
}

/* 身体 */
.octopus-body {
  position: absolute;
  top: 40px;
  left: 55px;
  width: 90px;
  height: 80px;
  background: #5B7CF7;
  border-radius: 50% 50% 48% 48%;
  z-index: 2;
  animation: bodyFloat 3s ease-in-out infinite;
  transition: background 0.3s ease;
}

.octopus-body.alarm {
  background: #ff8c42;
  animation: bodyFloat 3s ease-in-out infinite, bodyShake 0.5s ease-in-out infinite;
}

/* 警灯 */
.siren {
  position: absolute;
  top: -18px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 4;
}

.siren-light {
  width: 16px;
  height: 16px;
  background: #ff6b6b;
  border-radius: 50%;
  border: 2px solid #c0392b;
  opacity: 0.4;
  transition: opacity 0.2s;
}

.siren-light.flash {
  opacity: 1;
  box-shadow: 0 0 12px #ff6b6b, 0 0 24px rgba(255, 107, 107, 0.4);
}

.siren-base {
  width: 10px;
  height: 6px;
  background: #c0392b;
  margin: 0 auto;
  border-radius: 0 0 4px 4px;
}

/* 眼睛 */
.eyes {
  position: absolute;
  top: 24px;
  left: 0;
  right: 0;
  display: flex;
  justify-content: center;
  gap: 16px;
}

.eye {
  width: 22px;
  height: 26px;
  background: #fff;
  border-radius: 50%;
  position: relative;
  overflow: hidden;
  border: 2px solid #2d3a8c;
}

.eye.blink {
  animation: eyeBlink 0.15s ease-in-out;
}

/* 眉毛 */
.eyebrow {
  position: absolute;
  top: -6px;
  width: 18px;
  height: 3px;
  background: #2d3a8c;
  border-radius: 2px;
  transition: transform 0.3s;
}

.eyebrow.left { left: 0; transform: rotate(0deg); }
.eyebrow.right { right: 0; transform: rotate(0deg); }

.eyebrow.angry.left { transform: rotate(25deg); }
.eyebrow.angry.right { transform: rotate(-25deg); }

.pupil {
  position: absolute;
  width: 10px;
  height: 12px;
  background: #1a1a2e;
  border-radius: 50%;
  top: 6px;
  left: 4px;
  animation: lookAround 3s ease-in-out infinite;
}

.eye-shine {
  position: absolute;
  width: 5px;
  height: 6px;
  background: #fff;
  border-radius: 50%;
  top: 4px;
  right: 4px;
}

/* 腮红 */
.cheek {
  position: absolute;
  width: 14px;
  height: 10px;
  background: #FFB6C1;
  border-radius: 50%;
  opacity: 0.5;
  top: 48px;
  transition: all 0.3s;
}

.cheek.left { left: 10px; }
.cheek.right { right: 10px; }

.cheek.red {
  background: #ff6b6b;
  opacity: 0.6;
}

/* 嘴巴 */
.mouth {
  position: absolute;
  bottom: 14px;
  left: 50%;
  transform: translateX(-50%);
  transition: all 0.3s;
}

.mouth.worried {
  width: 18px;
  height: 8px;
  border-bottom: 3px solid #1a1a2e;
  border-radius: 0 0 18px 18px;
}

.mouth.sad {
  width: 14px;
  height: 8px;
  border-top: 3px solid #1a1a2e;
  border-radius: 14px 14px 0 0;
}

.mouth.o-shape {
  width: 12px;
  height: 14px;
  background: #1a1a2e;
  border-radius: 50%;
}

.mouth.flat {
  width: 16px;
  height: 3px;
  background: #1a1a2e;
  border-radius: 2px;
}

.mouth.panic {
  width: 20px;
  height: 16px;
  background: #1a1a2e;
  border-radius: 0 0 20px 20px;
  animation: mouthShake 0.3s ease-in-out infinite;
}

/* 汗珠 */
.sweat {
  position: absolute;
  font-size: 14px;
  top: 10px;
  z-index: 5;
  animation: sweatDrop 1.5s ease-in-out infinite;
}

.sweat.left { left: 5px; animation-delay: 0s; }
.sweat.right { right: 5px; animation-delay: 0.5s; }

/* 触手 - 后面 */
.tentacles-back {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  z-index: 1;
}

.tentacle-back {
  position: absolute;
  width: 10px;
  background: #4A63D9;
  border-radius: 0 0 12px 12px;
  transform-origin: top center;
}

.tentacle-back::after {
  content: '';
  position: absolute;
  bottom: -6px;
  left: -3px;
  width: 16px;
  height: 16px;
  background: #4A63D9;
  border-radius: 50%;
}

.tb1 { top: 95px; left: 58px; height: 50px; transform: rotate(-40deg); animation: tentacleWave 2s ease-in-out infinite 0s; }
.tb2 { top: 100px; left: 78px; height: 45px; transform: rotate(-20deg); animation: tentacleWave 2s ease-in-out infinite 0.3s; }
.tb3 { top: 100px; left: 112px; height: 45px; transform: rotate(20deg); animation: tentacleWave 2s ease-in-out infinite 0.6s; }
.tb4 { top: 95px; left: 132px; height: 50px; transform: rotate(40deg); animation: tentacleWave 2s ease-in-out infinite 0.9s; }

/* 触手 - 前面 */
.tentacles-front {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  z-index: 3;
}

.tentacle-front {
  position: absolute;
  width: 10px;
  background: #5B7CF7;
  border-radius: 0 0 12px 12px;
  transform-origin: top center;
}

.tentacle-front::after {
  content: '';
  position: absolute;
  bottom: -6px;
  left: -3px;
  width: 16px;
  height: 16px;
  background: #5B7CF7;
  border-radius: 50%;
}

.octopus-body.alarm ~ .tentacles-front .tentacle-front,
.octopus-body.alarm ~ .tentacles-front .tentacle-front::after {
  background: #ff8c42;
}

.octopus-body.alarm ~ .tentacles-back .tentacle-back,
.octopus-body.alarm ~ .tentacles-back .tentacle-back::after {
  background: #e67e22;
}

.tf1 { top: 105px; left: 68px; height: 40px; transform: rotate(-30deg); animation: tentacleWave 1.5s ease-in-out infinite 0.1s; }
.tf2 { top: 110px; left: 88px; height: 35px; transform: rotate(-10deg); animation: tentacleWave 1.5s ease-in-out infinite 0.4s; }
.tf3 { top: 110px; left: 102px; height: 35px; transform: rotate(10deg); animation: tentacleWave 1.5s ease-in-out infinite 0.7s; }
.tf4 { top: 105px; left: 122px; height: 40px; transform: rotate(30deg); animation: tentacleWave 1.5s ease-in-out infinite 1s; }

/* 警报波纹 */
.alarm-ring {
  position: absolute;
  top: 50%;
  left: 50%;
  transform: translate(-50%, -50%);
  border: 2px solid rgba(255, 107, 107, 0.3);
  border-radius: 50%;
  pointer-events: none;
}

.ring1 {
  width: 160px;
  height: 160px;
  animation: ringExpand 2s ease-out infinite;
}

.ring2 {
  width: 160px;
  height: 160px;
  animation: ringExpand 2s ease-out infinite 1s;
}

/* 底部提示 */
.hint {
  margin-top: 16px;
  font-size: 13px;
  color: #999;
}

.hint-arrow {
  display: inline-block;
  animation: pointLeft 1.5s ease-in-out infinite;
  margin-right: 4px;
}

/* ===== 动画 ===== */
@keyframes bubblePop {
  0% { transform: scale(0.7); opacity: 0; }
  100% { transform: scale(1); opacity: 1; }
}

@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}

@keyframes bodyFloat {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-5px); }
}

@keyframes bodyShake {
  0%, 100% { transform: translateY(-5px) rotate(0deg); }
  25% { transform: translateY(-5px) rotate(-2deg); }
  75% { transform: translateY(-5px) rotate(2deg); }
}

@keyframes eyeBlink {
  0%, 100% { transform: scaleY(1); }
  50% { transform: scaleY(0.1); }
}

@keyframes lookAround {
  0%, 100% { transform: translate(0, 0); }
  25% { transform: translate(2px, -1px); }
  50% { transform: translate(-1px, 1px); }
  75% { transform: translate(1px, 0); }
}

@keyframes mouthShake {
  0%, 100% { transform: translateX(-50%) scaleY(1); }
  50% { transform: translateX(-50%) scaleY(1.1); }
}

@keyframes sweatDrop {
  0% { transform: translateY(0) scale(1); opacity: 1; }
  100% { transform: translateY(20px) scale(0.6); opacity: 0; }
}

@keyframes tentacleWave {
  0%, 100% { transform: translateY(0) rotate(var(--r, 0deg)); }
  50% { transform: translateY(-6px) rotate(calc(var(--r, 0deg) + 5deg)); }
}

@keyframes ringExpand {
  0% { transform: translate(-50%, -50%) scale(0.8); opacity: 0.6; }
  100% { transform: translate(-50%, -50%) scale(1.4); opacity: 0; }
}

@keyframes pointLeft {
  0%, 100% { transform: translateX(0); }
  50% { transform: translateX(-6px); }
}
</style>
  <div style="display:flex;align-items:center;justify-content:center;padding:20px;cursor:pointer;" @click="$emit('toggle')">
    <div class="toggle-btn">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" style="margin-right:6px;">
        <polyline points="15 18 9 12 15 6"/>
      </svg>
      <span>展开告警历史</span>
    </div>
  </div>
  `,
  props: {},
  emits: ['toggle'],
};

if (typeof module !== 'undefined') module.exports = AlertHistoryToggle;
