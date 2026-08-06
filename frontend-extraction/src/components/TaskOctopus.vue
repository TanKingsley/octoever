<template>
  <div class="extract-octopus">
    <!-- 对话气泡 -->
    <div class="speech-bubble">
      <div class="bubble-text">
        {{ displayText }}
        <span v-if="isTyping" class="cursor"></span>
      </div>
    </div>

    <!-- 章鱼舞台 -->
    <div class="octopus-stage">
      <!-- 装饰气泡 -->
      <div class="deco-bubble b1"></div>
      <div class="deco-bubble b2"></div>
      <div class="deco-bubble b3"></div>

      <!-- 触手 SVG -->
      <svg class="tentacles-svg" viewBox="0 0 200 160">
        <defs>
          <linearGradient id="tentGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#5B7CF7"/>
            <stop offset="100%" stop-color="#4A63D9"/>
          </linearGradient>
        </defs>
        <path class="tent" d="M 60 85 Q 45 110 35 130" stroke="url(#tentGrad)" stroke-width="7" fill="none" stroke-linecap="round"/>
        <path class="tent" d="M 72 88 Q 65 115 58 138" stroke="url(#tentGrad)" stroke-width="6.5" fill="none" stroke-linecap="round"/>
        <path class="tent" d="M 84 90 Q 82 118 80 142" stroke="url(#tentGrad)" stroke-width="6" fill="none" stroke-linecap="round"/>
        <path class="tent" d="M 96 92 Q 98 120 100 145" stroke="url(#tentGrad)" stroke-width="5.5" fill="none" stroke-linecap="round"/>
        <path class="tent" d="M 108 92 Q 112 120 118 145" stroke="url(#tentGrad)" stroke-width="5.5" fill="none" stroke-linecap="round"/>
        <path class="tent" d="M 120 90 Q 126 118 132 142" stroke="url(#tentGrad)" stroke-width="6" fill="none" stroke-linecap="round"/>
        <path class="tent" d="M 132 88 Q 145 115 152 138" stroke="url(#tentGrad)" stroke-width="6.5" fill="none" stroke-linecap="round"/>
        <path class="tent" d="M 144 85 Q 165 110 175 130" stroke="url(#tentGrad)" stroke-width="7" fill="none" stroke-linecap="round"/>
      </svg>

      <!-- 身体 -->
      <div class="octopus-body">
        <div class="body-shine"></div>

        <div class="eyes">
          <div class="eye">
            <div class="sclera">
              <div class="pupil"><div class="pupil-shine"></div></div>
            </div>
            <div class="eyelid"></div>
          </div>
          <div class="eye">
            <div class="sclera">
              <div class="pupil"><div class="pupil-shine"></div></div>
            </div>
            <div class="eyelid"></div>
          </div>
        </div>

        <div class="brow left"></div>
        <div class="brow right"></div>

        <div class="cheek left"></div>
        <div class="cheek right"></div>

        <div class="mouth">
          <div class="mouth-inner"></div>
        </div>

        <div class="sleep-bubble" v-if="showSleepBubble"></div>
      </div>
    </div>

    <!-- 三种提取方式 -->
    <div class="extract-methods">
      <div class="method-card" @click="onSelect('database')">
        <div class="method-icon">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <ellipse cx="12" cy="5" rx="9" ry="3"/>
            <path d="M3 5v14a9 3 0 0 0 18 0V5"/>
            <path d="M3 12a9 3 0 0 0 18 0"/>
          </svg>
        </div>
        <div class="method-title">从数据库提取</div>
        <div class="method-desc">SQL 查询 · 定时跑批 · 落库导出</div>
      </div>

      <div class="method-card" @click="onSelect('file')">
        <div class="method-icon">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/>
            <polyline points="14 2 14 8 20 8"/>
            <line x1="16" y1="13" x2="8" y2="13"/>
            <line x1="16" y1="17" x2="8" y2="17"/>
            <line x1="10" y1="9" x2="8" y2="9"/>
          </svg>
        </div>
        <div class="method-title">从文件提取</div>
        <div class="method-desc">Excel / CSV / JSON · 自动解析</div>
      </div>

      <div class="method-card" @click="onSelect('server')">
        <div class="method-icon">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <rect x="2" y="2" width="20" height="8" rx="2" ry="2"/>
            <rect x="2" y="14" width="20" height="8" rx="2" ry="2"/>
            <line x1="6" y1="6" x2="6.01" y2="6"/>
            <line x1="6" y1="18" x2="6.01" y2="18"/>
          </svg>
        </div>
        <div class="method-title">从服务器目录</div>
        <div class="method-desc">目录扫描 · 增量同步 · 批量导入</div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'

const emit = defineEmits(['select'])

const lines = [
  "暂无提取任务，章鱼正在待机中……",
  "我可以从数据库、文件或服务器目录帮你提取数据",
  "选一个入口，让我开始工作吧",
  "支持定时跑批，数据自动落库导出",
  "数据库连接已就绪，等待你的指令",
  "文件解析引擎已预热",
  "服务器目录扫描器已就位",
  "所有提取任务都会实时同步状态",
  "结构化数据提取，错漏无处遁形",
  "点击上方卡片，开启第一次提取",
]

const displayText = ref('')
const isTyping = ref(true)
const currentLineIndex = ref(0)
const showSleepBubble = ref(false)

let typeTimer = null
let lineTimer = null
let sleepTimer = null

function typeLine() {
  const line = lines[currentLineIndex.value]
  let charIndex = 0
  displayText.value = ''
  isTyping.value = true
  showSleepBubble.value = false

  function typeChar() {
    if (charIndex < line.length) {
      displayText.value = line.substring(0, charIndex + 1)
      charIndex++
      typeTimer = setTimeout(typeChar, 30 + Math.random() * 40)
    } else {
      isTyping.value = false
      if (Math.random() > 0.55) {
        showSleepBubble.value = true
        sleepTimer = setTimeout(() => { showSleepBubble.value = false }, 2200)
      }
      lineTimer = setTimeout(() => {
        currentLineIndex.value = (currentLineIndex.value + 1) % lines.length
        typeLine()
      }, 3500)
    }
  }
  typeChar()
}

function onSelect(method) {
  emit('select', method)
}

onMounted(() => typeLine())
onUnmounted(() => {
  clearTimeout(typeTimer)
  clearTimeout(lineTimer)
  clearTimeout(sleepTimer)
})
</script>

<style scoped>
.extract-octopus {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 480px;
  padding: 40px 24px;
  background: #f8f9fa;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  gap: 18px;
}

/* 气泡 */
.speech-bubble {
  position: relative;
  background: #fff;
  transform: translateX(-110px);
  border: 1.5px solid #5B7CF7;
  border-radius: 16px;
  padding: 14px 24px;
  max-width: 400px;
  box-shadow: 0 4px 20px rgba(91, 124, 247, 0.08);
  animation: bubblePop 0.4s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.speech-bubble::before {
  content: '';
  position: absolute;
  bottom: -10px;
  left: 50%;
  transform: translateX(-50%);
  border-left: 10px solid transparent;
  border-right: 10px solid transparent;
  border-top: 10px solid #5B7CF7;
}
.speech-bubble::after {
  content: '';
  position: absolute;
  bottom: -7px;
  left: 50%;
  transform: translateX(-50%);
  border-left: 10px solid transparent;
  border-right: 10px solid transparent;
  border-top: 10px solid #fff;
}
.bubble-text {
  font-size: 15px;
  color: #333;
  line-height: 1.6;
  text-align: center;
}
.cursor {
  display: inline-block;
  width: 2px;
  height: 18px;
  background: #5B7CF7;
  animation: blink 1s step-end infinite;
  vertical-align: middle;
  margin-left: 2px;
}

/* 舞台 */
.octopus-stage {
  position: relative;
  width: 220px;
  height: 180px;
  margin: 6px 0;
  transform: translateX(-110px);
}

/* 装饰气泡 */
.deco-bubble {
  position: absolute;
  border-radius: 50%;
  background: rgba(91,124,247,0.08);
  border: 1px solid rgba(91,124,247,0.15);
}
.deco-bubble.b1 { width: 8px; height: 8px; left: 30px; bottom: 20px; animation: decoFloat 3s ease-in-out infinite 0s; }
.deco-bubble.b2 { width: 5px; height: 5px; right: 40px; bottom: 40px; animation: decoFloat 2.5s ease-in-out infinite 0.8s; }
.deco-bubble.b3 { width: 6px; height: 6px; left: 50px; top: 10px; animation: decoFloat 3.5s ease-in-out infinite 1.5s; }

/* 触手 SVG */
.tentacles-svg {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 100%;
  z-index: 1;
  overflow: visible;
}
.tent {
  transform-origin: top center;
  opacity: 0.95;
}
.tent:nth-child(2) { animation: tent1 2.8s ease-in-out infinite; }
.tent:nth-child(3) { animation: tent2 3.0s ease-in-out infinite 0.2s; }
.tent:nth-child(4) { animation: tent3 2.6s ease-in-out infinite 0.4s; }
.tent:nth-child(5) { animation: tent4 3.2s ease-in-out infinite 0.6s; }
.tent:nth-child(6) { animation: tent5 2.9s ease-in-out infinite 0.3s; }
.tent:nth-child(7) { animation: tent6 3.1s ease-in-out infinite 0.5s; }
.tent:nth-child(8) { animation: tent7 2.7s ease-in-out infinite 0.7s; }
.tent:nth-child(9) { animation: tent8 3.3s ease-in-out infinite 0.1s; }

/* 身体 */
.octopus-body {
  position: absolute;
  top: 32px;
  left: 50%;
  transform: translateX(-50%);
  width: 96px;
  height: 82px;
  background: #5B7CF7;
  border-radius: 50% 50% 46% 46%;
  z-index: 2;
  animation: bodyAlive 3.5s ease-in-out infinite;
  box-shadow: 0 8px 24px rgba(91,124,247,0.15);
}
.body-shine {
  position: absolute;
  top: 12px;
  left: 18px;
  width: 28px;
  height: 18px;
  background: rgba(255,255,255,0.12);
  border-radius: 50%;
  transform: rotate(-20deg);
}

/* 眼睛 */
.eyes {
  position: absolute;
  top: 22px;
  left: 0;
  right: 0;
  display: flex;
  justify-content: center;
  gap: 14px;
}
.eye {
  width: 26px;
  height: 30px;
  position: relative;
}
.sclera {
  width: 100%;
  height: 100%;
  background: #fff;
  border-radius: 50%;
  border: 2.5px solid #2d3a8c;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  position: relative;
}
.pupil {
  width: 14px;
  height: 16px;
  background: #1a1a2e;
  border-radius: 50%;
  position: relative;
  animation: pupilMove 4s ease-in-out infinite;
}
.pupil-shine {
  position: absolute;
  top: 3px;
  right: 3px;
  width: 5px;
  height: 5px;
  background: rgba(255,255,255,0.9);
  border-radius: 50%;
}
.eyelid {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 0%;
  background: #5B7CF7;
  border-radius: 50% 50% 0 0;
  animation: blinkEye 4.5s ease-in-out infinite;
  z-index: 3;
}

/* 眉毛 */
.brow {
  position: absolute;
  top: 16px;
  width: 12px;
  height: 2.5px;
  background: #2d3a8c;
  border-radius: 2px;
  opacity: 0.5;
}
.brow.left { left: 24px; transform: rotate(-12deg); }
.brow.right { right: 24px; transform: rotate(12deg); }

/* 腮红 */
.cheek {
  position: absolute;
  width: 14px;
  height: 10px;
  background: #FFB6C1;
  border-radius: 50%;
  opacity: 0.35;
  top: 48px;
  animation: cheekGlow 3s ease-in-out infinite;
}
.cheek.left { left: 14px; }
.cheek.right { right: 14px; animation-delay: 1.5s; }

/* 嘴巴 */
.mouth {
  position: absolute;
  bottom: 16px;
  left: 50%;
  transform: translateX(-50%);
  width: 14px;
  height: 14px;
  background: #1a1a2e;
  border-radius: 50%;
  animation: mouthBreathe 3s ease-in-out infinite;
  overflow: hidden;
}
.mouth-inner {
  position: absolute;
  bottom: 2px;
  left: 50%;
  transform: translateX(-50%);
  width: 8px;
  height: 6px;
  background: #ff6b8a;
  border-radius: 50%;
  opacity: 0.6;
}

/* 睡泡 */
.sleep-bubble {
  position: absolute;
  top: 6px;
  right: 16px;
  width: 14px;
  height: 14px;
  border: 1.5px solid #5B7CF7;
  border-radius: 50%;
  background: rgba(91,124,247,0.08);
  animation: sleepFloat 2.2s ease-out forwards;
  z-index: 5;
}
.sleep-bubble::after {
  content: '';
  position: absolute;
  top: -10px;
  right: -8px;
  width: 8px;
  height: 8px;
  border: 1.5px solid #5B7CF7;
  border-radius: 50%;
  background: rgba(91,124,247,0.06);
}

/* 提取方式卡片 */
.extract-methods {
  display: flex;
  gap: 12px;
  width: 100%;
  max-width: 560px;
  justify-content: center;
  flex-wrap: wrap;
  margin-top: 4px;
}
.method-card {
  flex: 1;
  min-width: 150px;
  max-width: 180px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 20px 16px;
  background: #fff;
  border: 1.5px solid #e4e7ec;
  border-radius: 12px;
  cursor: pointer;
  transition: all 0.25s ease;
  text-align: center;
}
.method-card:hover {
  border-color: #5B7CF7;
  transform: translateY(-3px);
  box-shadow: 0 8px 24px rgba(91, 124, 247, 0.12);
}
.method-card:active { transform: translateY(-1px); }
.method-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  border-radius: 12px;
  background: #f5f7ff;
  color: #5B7CF7;
  transition: all 0.25s ease;
}
.method-card:hover .method-icon {
  background: #5B7CF7;
  color: #fff;
}
.method-title {
  font-size: 14px;
  font-weight: 600;
  color: #1a1a2e;
}
.method-desc {
  font-size: 11px;
  color: #999;
  line-height: 1.4;
}

/* 动画 */
@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}
@keyframes bubblePop {
  0% { transform: scale(0.8); opacity: 0; }
  100% { transform: scale(1); opacity: 1; }
}
@keyframes dotPulse {
  0%, 100% { opacity: 0.4; }
  50% { opacity: 1; }
}

@keyframes bodyAlive {
  0%, 100% { transform: translateX(-50%) translateY(0) scale(1, 1) rotate(0deg); }
  25% { transform: translateX(-50%) translateY(-3px) scale(1.02, 0.98) rotate(-1deg); }
  50% { transform: translateX(-50%) translateY(-1px) scale(0.98, 1.02) rotate(0.5deg); }
  75% { transform: translateX(-50%) translateY(-4px) scale(1.01, 0.99) rotate(-0.5deg); }
}

@keyframes tent1 {
  0%,100%{d:path("M 60 85 Q 45 110 35 130")} 50%{d:path("M 60 85 Q 38 112 28 132")}
}
@keyframes tent2 {
  0%,100%{d:path("M 72 88 Q 65 115 58 138")} 50%{d:path("M 72 88 Q 58 118 50 142")}
}
@keyframes tent3 {
  0%,100%{d:path("M 84 90 Q 82 118 80 142")} 50%{d:path("M 84 90 Q 78 120 74 146")}
}
@keyframes tent4 {
  0%,100%{d:path("M 96 92 Q 98 120 100 145")} 50%{d:path("M 96 92 Q 94 122 96 148")}
}
@keyframes tent5 {
  0%,100%{d:path("M 108 92 Q 112 120 118 145")} 50%{d:path("M 108 92 Q 110 122 114 148")}
}
@keyframes tent6 {
  0%,100%{d:path("M 120 90 Q 126 118 132 142")} 50%{d:path("M 120 90 Q 130 120 138 146")}
}
@keyframes tent7 {
  0%,100%{d:path("M 132 88 Q 145 115 152 138")} 50%{d:path("M 132 88 Q 148 118 156 142")}
}
@keyframes tent8 {
  0%,100%{d:path("M 144 85 Q 165 110 175 130")} 50%{d:path("M 144 85 Q 170 112 180 132")}
}

@keyframes pupilMove {
  0%, 100% { transform: translate(0, 0); }
  20% { transform: translate(2px, -2px); }
  40% { transform: translate(-1px, 1px); }
  60% { transform: translate(1px, 0); }
  80% { transform: translate(-2px, -1px); }
}

@keyframes blinkEye {
  0%, 45%, 55%, 100% { height: 0%; }
  48%, 52% { height: 100%; border-radius: 50%; }
}

@keyframes cheekGlow {
  0%, 100% { opacity: 0.3; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(1.1); }
}

@keyframes mouthBreathe {
  0%, 100% { transform: translateX(-50%) scale(1); }
  50% { transform: translateX(-50%) scale(1.15); }
}

@keyframes sleepFloat {
  0% { transform: translate(0, 0) scale(0.4); opacity: 0; }
  20% { opacity: 1; }
  100% { transform: translate(10px, -24px) scale(1.3); opacity: 0; }
}

@keyframes decoFloat {
  0%, 100% { transform: translateY(0); opacity: 0.3; }
  50% { transform: translateY(-8px); opacity: 0.7; }
}
</style>