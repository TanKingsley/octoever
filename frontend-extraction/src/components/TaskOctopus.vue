<template>
  <div class="extract-empty">
    <!-- 对话气泡 -->
    <div class="speech-bubble">
      <span class="bubble-text">{{ displayText }}</span>
      <span v-if="isTyping" class="cursor">|</span>
    </div>

    <!-- 章鱼舞台 -->
    <div class="octopus-stage">
      <svg class="octopus-svg" viewBox="0 0 400 400" preserveAspectRatio="xMidYMid meet">
        <defs>
          <radialGradient id="bodyGrad" cx="35%" cy="30%" r="65%">
            <stop offset="0%" stop-color="#A8C4FF" />
            <stop offset="40%" stop-color="#7B9CFA" />
            <stop offset="100%" stop-color="#4A6BE5" />
          </radialGradient>
          <linearGradient id="tentGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#7B9CFA" />
            <stop offset="100%" stop-color="#4A6BE5" />
          </linearGradient>
          <filter id="haloGlow" x="-100%" y="-100%" width="300%" height="300%">
            <feGaussianBlur stdDeviation="8" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <filter id="softBlur" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="4" />
          </filter>
          <filter id="cheekGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="2" />
          </filter>
        </defs>

        <!-- 地面阴影 -->
        <ellipse cx="200" cy="370" rx="55" ry="10" fill="rgba(91,124,247,0.12)" filter="url(#softBlur)" />

        <!-- ===== 头顶光环（包裹整个脑袋） ===== -->
        <g class="halo-group">
          <circle cx="200" cy="170" r="95" fill="none" stroke="#c8ddff" stroke-width="18"
            filter="url(#haloGlow)" opacity="0.35" class="halo-bloom" />
          <circle cx="200" cy="170" r="92" fill="none" stroke="#a8c8ff" stroke-width="3"
            opacity="0.5" class="halo-ring" />
          <circle cx="200" cy="170" r="86" fill="none" stroke="#d4e6ff" stroke-width="1.5"
            opacity="0.4" class="halo-inner" />
          <!-- 闪烁光点 -->
          <circle cx="118" cy="115" r="3.5" fill="#a1c6ff" class="spark spark-1" />
          <circle cx="285" cy="125" r="2.8" fill="#a1c6ff" class="spark spark-2" />
          <circle cx="130" cy="95" r="2" fill="#c4d8ff" class="spark spark-3" opacity="0.5" />
          <circle cx="270" cy="100" r="1.5" fill="#c4d8ff" class="spark spark-4" opacity="0.4" />
          <circle cx="200" cy="78" r="2.5" fill="#d4e6ff" class="spark spark-5" opacity="0.6" />
        </g>

        <!-- 后触手 -->
        <path d="M 155 245 Q 130 305 125 352" stroke="url(#tentGrad)" stroke-width="13"
          fill="none" stroke-linecap="round" opacity="0.7" />
        <path d="M 245 245 Q 270 305 275 352" stroke="url(#tentGrad)" stroke-width="13"
          fill="none" stroke-linecap="round" opacity="0.7" />

        <!-- 前触手 -->
        <path class="tentacle" d="M 140 240 Q 105 272 95 314" stroke="url(#tentGrad)"
          stroke-width="15" fill="none" stroke-linecap="round" />
        <circle cx="95" cy="314" r="10" fill="#7B9CFA" />
        <path class="tentacle" d="M 165 250 Q 150 302 148 344" stroke="url(#tentGrad)"
          stroke-width="13" fill="none" stroke-linecap="round" />
        <circle cx="148" cy="344" r="9" fill="#7B9CFA" />
        <path class="tentacle" d="M 235 250 Q 250 302 252 344" stroke="url(#tentGrad)"
          stroke-width="13" fill="none" stroke-linecap="round" />
        <circle cx="252" cy="344" r="9" fill="#7B9CFA" />
        <path class="tentacle" d="M 260 240 Q 295 272 305 314" stroke="url(#tentGrad)"
          stroke-width="15" fill="none" stroke-linecap="round" />
        <circle cx="305" cy="314" r="10" fill="#7B9CFA" />

        <!-- 身体 -->
        <ellipse cx="200" cy="178" rx="76" ry="66" fill="url(#bodyGrad)" />
        <ellipse cx="174" cy="152" rx="24" ry="15" fill="rgba(255,255,255,0.22)"
          transform="rotate(-15 174 152)" />
        <ellipse cx="184" cy="162" rx="9" ry="5.5" fill="rgba(255,255,255,0.35)"
          transform="rotate(-15 184 162)" />

        <!-- 眼睛 -->
        <g transform="translate(172, 165)">
          <ellipse cx="0" cy="0" rx="14" ry="16" fill="#fff" stroke="#2d3a8c" stroke-width="2" />
          <circle class="pupil" :cx="pupilOffsetX" cy="1" r="8" fill="#1a1a2e" />
          <circle cx="3" cy="-3" r="3" fill="#fff" />
          <circle cx="-2" cy="4" r="1.2" fill="#fff" opacity="0.8" />
        </g>
        <g transform="translate(228, 165)">
          <ellipse cx="0" cy="0" rx="14" ry="16" fill="#fff" stroke="#2d3a8c" stroke-width="2" />
          <circle class="pupil" :cx="pupilOffsetX" cy="1" r="8" fill="#1a1a2e" />
          <circle cx="3" cy="-3" r="3" fill="#fff" />
          <circle cx="-2" cy="4" r="1.2" fill="#fff" opacity="0.8" />
        </g>

        <!-- 腮红 -->
        <ellipse cx="156" cy="186" rx="11" ry="8" fill="#FFB6C1" opacity="0.45"
          filter="url(#cheekGlow)" />
        <ellipse cx="244" cy="186" rx="11" ry="8" fill="#FFB6C1" opacity="0.45"
          filter="url(#cheekGlow)" />

        <!-- 嘴巴 -->
        <ellipse cx="200" cy="200" :rx="mouthRx" :ry="mouthRy" fill="#1a1a2e" />
        <ellipse cx="200" cy="202" rx="3.5" ry="3" fill="#ff6b8a" opacity="0.6" />

        <!-- 闪光星星 -->
        <g transform="translate(144, 140)">
          <path d="M0 -7 L1.8 -1.8 L7 0 L1.8 1.8 L0 7 L-1.8 1.8 L-7 0 L-1.8 -1.8 Z"
            fill="#FFE4B5" opacity="0.7" />
        </g>
        <g transform="translate(264, 146) scale(0.7)">
          <path d="M0 -7 L1.8 -1.8 L7 0 L1.8 1.8 L0 7 L-1.8 1.8 L-7 0 L-1.8 -1.8 Z"
            fill="#FFE4B5" opacity="0.5" />
        </g>

        <!-- 漂浮气泡 -->
        <circle cx="120" cy="75" r="4" fill="none" stroke="#A8C4FF" stroke-width="1.5"
          opacity="0.5" />
        <circle cx="290" cy="90" r="3" fill="none" stroke="#A8C4FF" stroke-width="1.2"
          opacity="0.4" />
        <circle cx="105" cy="105" r="2.5" fill="none" stroke="#A8C4FF" stroke-width="1"
          opacity="0.35" />
        <circle cx="305" cy="115" r="2" fill="none" stroke="#A8C4FF" stroke-width="0.8"
          opacity="0.3" />

        <!-- 睡泡 zzz -->
        <g :opacity="showZzz ? 0.6 : 0" class="zzz-group">
          <text x="275" y="98" font-size="14" fill="#5B7CF7" font-family="sans-serif"
            font-weight="600">z</text>
          <text x="285" y="86" font-size="10" fill="#5B7CF7" font-family="sans-serif"
            font-weight="600">z</text>
        </g>
      </svg>
    </div>

    <!-- 提取方式卡片 -->
    <div class="extract-methods">
      <div
        v-for="card in cards"
        :key="card.type"
        class="method-card"
        @mouseenter="onCardEnter(card)"
        @mouseleave="onCardLeave"
        @click="onCardClick(card)"
      >
        <div class="method-icon" v-html="card.icon" />
        <div class="method-title">{{ card.title }}</div>
        <div class="method-desc">{{ card.desc }}</div>
      </div>
    </div>

    <!-- 底部提示 -->
    <div class="hint-text">{{ hintText }}</div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'

const emit = defineEmits(['select'])

/* ========== 数据 ========== */
const idleLines = [
  "数据库空荡荡，章鱼在摸鱼…",
  "Excel 里的数据比我的头发还多？让我来拯救你",
  "服务器目录乱成一锅粥？章鱼帮你理清楚",
  "没有任务的日子，连触手都不知道往哪伸",
  "点我！不然我就要在这里漂到退休了",
  "SQL 查询已就绪，就差你的一个点击",
  "文件解析引擎已经等不及了，它说想加班",
  "定时跑批？不，是定时摸鱼...开玩笑的，点我",
  "数据提取，错漏无处遁形——除非数据本身就有问题",
]

const cardMap = {
  database: {
    bubble: "MySQL、PostgreSQL、ClickHouse 随便挑，连上就能跑 🏃",
    pupilX: -3,
  },
  file: {
    bubble: "Excel、CSV、JSON 来者不拒，字段类型我帮你猜 🔮",
    pupilX: 0,
  },
  server: {
    bubble: "目录扫描 + 增量同步，我比闹钟还准时 ⏰",
    pupilX: 3,
  },
}

const cards = [
  {
    type: 'database',
    title: '从数据库提取',
    desc: 'SQL 查询 · 定时跑批 · 落库导出',
    icon: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/></svg>`,
  },
  {
    type: 'file',
    title: '从文件提取',
    desc: 'Excel / CSV / JSON · 自动解析',
    icon: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><line x1="10" y1="9" x2="8" y2="9"/></svg>`,
  },
  {
    type: 'server',
    title: '从服务器目录',
    desc: '目录扫描 · 增量同步 · 批量导入',
    icon: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="2" width="20" height="8" rx="2" ry="2"/><rect x="2" y="14" width="20" height="8" rx="2" ry="2"/><line x1="6" y1="6" x2="6.01" y2="6"/><line x1="6" y1="18" x2="6.01" y2="18"/></svg>`,
  },
]

/* ========== 状态 ========== */
const displayText = ref('')
const isTyping = ref(false)
const currentLineIndex = ref(0)
const pupilOffsetX = ref(0)
const mouthRx = ref(5.5)
const mouthRy = ref(6.5)
const showZzz = ref(false)
const isExiting = ref(false)
const hintText = ref('点击卡片，让我从摸鱼模式切换到搬砖模式')

let typeTimer = null
let lineTimer = null

/* ========== 打字机引擎 ========== */
function typeLine() {
  const line = idleLines[currentLineIndex.value]
  let charIndex = 0
  displayText.value = ''
  isTyping.value = true

  // 摸鱼台词显示 zzz
  showZzz.value = /摸鱼|退休|加班|头发/.test(line)

  function typeChar() {
    if (charIndex < line.length) {
      displayText.value = line.substring(0, charIndex + 1)
      charIndex++
      typeTimer = setTimeout(typeChar, 28 + Math.random() * 36)
    } else {
      isTyping.value = false
      lineTimer = setTimeout(() => {
        currentLineIndex.value = (currentLineIndex.value + 1) % idleLines.length
        typeLine()
      }, 3600)
    }
  }
  typeChar()
}

function switchBubble(text) {
  clearTimeout(typeTimer)
  clearTimeout(lineTimer)
  isTyping.value = false
  showZzz.value = false
  displayText.value = text
}

function restoreIdle() {
  clearTimeout(typeTimer)
  clearTimeout(lineTimer)
  isTyping.value = false
  typeLine()
}

/* ========== 交互 ========== */
function onCardEnter(card) {
  const info = cardMap[card.type]
  switchBubble(info.bubble)
  pupilOffsetX.value = info.pupilX
  mouthRx.value = 7
  mouthRy.value = 4
}

function onCardLeave() {
  pupilOffsetX.value = 0
  mouthRx.value = 5.5
  mouthRy.value = 6.5
}

function onCardClick(card) {
  emit('select', card.type)
}

/* ========== 生命周期 ========== */
onMounted(() => typeLine())
onUnmounted(() => {
  clearTimeout(typeTimer)
  clearTimeout(lineTimer)
})
</script>

<style scoped>
.extract-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  padding: 20px;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
    "PingFang SC", "Microsoft YaHei", sans-serif;
  transition: opacity 0.5s ease;
}

/* ===== 退场动画 ===== */
.extract-empty.exiting .octopus-stage {
  animation: octoDive 0.8s cubic-bezier(0.4, 0, 0.6, 1) forwards;
}
.extract-empty.exiting .speech-bubble {
  animation: bubbleFade 0.35s ease forwards;
}
.extract-empty.exiting .extract-methods {
  animation: cardsFade 0.35s ease 0.15s forwards;
}

/* ===== 气泡 ===== */
.speech-bubble {
  position: relative;
  background: #fff;
  border: 1.5px solid #5B7CF7;
  border-radius: 14px;
  padding: 10px 20px;
  max-width: 420px;
  min-width: 180px;
  text-align: center;
  font-size: 13px;
  color: #333;
  line-height: 1.5;
  box-shadow: 0 4px 16px rgba(91, 124, 247, 0.1);
  z-index: 10;
  animation: bubblePop 0.4s cubic-bezier(0.34, 1.56, 0.64, 1);
}
.speech-bubble::before {
  content: '';
  position: absolute;
  bottom: -9px;
  left: 50%;
  transform: translateX(-50%);
  border-left: 9px solid transparent;
  border-right: 9px solid transparent;
  border-top: 9px solid #5B7CF7;
}
.speech-bubble::after {
  content: '';
  position: absolute;
  bottom: -6px;
  left: 50%;
  transform: translateX(-50%);
  border-left: 9px solid transparent;
  border-right: 9px solid transparent;
  border-top: 9px solid #fff;
}
.bubble-text {
  font-size: 13px;
  color: #333;
  line-height: 1.5;
}
.cursor {
  display: inline-block;
  color: #5B7CF7;
  font-weight: 300;
  animation: blink 1s step-end infinite;
  margin-left: 2px;
}

/* ===== 章鱼舞台 ===== */
.octopus-stage {
  position: relative;
  width: 100%;
  max-width: 400px;
  height: 400px;
  display: flex;
  align-items: center;
  justify-content: center;
}
.octopus-svg {
  width: 100%;
  height: 100%;
  overflow: visible;
  animation: bodyFloat 4s ease-in-out infinite;
}

/* 光环 */
.halo-bloom {
  animation: haloPulse 3s ease-in-out infinite;
}
.halo-ring {
  animation: haloPulse 3s ease-in-out infinite 0.3s;
}
.halo-inner {
  animation: haloPulse 3s ease-in-out infinite 0.6s;
}
.spark:nth-child(4) {
  animation: sparkTwinkle 2s ease-in-out infinite;
}
.spark:nth-child(5) {
  animation: sparkTwinkle 2.5s ease-in-out infinite 0.7s;
}
.spark:nth-child(6) {
  animation: sparkTwinkle 3s ease-in-out infinite 1.2s;
}
.spark:nth-child(7) {
  animation: sparkTwinkle 2.8s ease-in-out infinite 0.3s;
}
.spark:nth-child(8) {
  animation: sparkTwinkle 2.2s ease-in-out infinite 0.9s;
}

/* 触手 */
.tentacle {
  transform-origin: top center;
  animation: tentWave 3.5s ease-in-out infinite;
}
.tentacle:nth-of-type(3) {
  animation-delay: 0s;
}
.tentacle:nth-of-type(5) {
  animation-delay: 0.6s;
}
.tentacle:nth-of-type(7) {
  animation-delay: 1.2s;
}
.tentacle:nth-of-type(9) {
  animation-delay: 0.3s;
}

/* 瞳孔 */
.pupil {
  transition: cx 0.35s cubic-bezier(0.34, 1.56, 0.64, 1);
}

/* 睡泡 */
.zzz-group {
  transition: opacity 0.4s ease;
}

/* ===== 提取卡片 ===== */
.extract-methods {
  display: flex;
  gap: 12px;
  width: 100%;
  max-width: 540px;
  justify-content: center;
  flex-wrap: wrap;
}
.method-card {
  flex: 1;
  min-width: 140px;
  max-width: 170px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 18px 14px;
  background: #fff;
  border: 1.5px solid #e4e7ec;
  border-radius: 12px;
  cursor: pointer;
  transition: all 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
  text-align: center;
}
.method-card:hover {
  border-color: #5B7CF7;
  transform: translateY(-4px);
  box-shadow: 0 10px 28px rgba(91, 124, 247, 0.12);
}
.method-card:active {
  transform: translateY(-1px);
}
.method-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: 10px;
  background: #f5f7ff;
  color: #5B7CF7;
  margin-bottom: 2px;
  transition: all 0.25s ease;
}
.method-card:hover .method-icon {
  background: #5B7CF7;
  color: #fff;
}
.method-title {
  font-size: 13px;
  font-weight: 600;
  color: #1a1a2e;
}
.method-desc {
  font-size: 10px;
  color: #999;
  line-height: 1.4;
}

/* ===== 提示 ===== */
.hint-text {
  font-size: 11px;
  color: #bbb;
  text-align: center;
}

/* ===== 动画关键帧 ===== */
@keyframes blink {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0;
  }
}
@keyframes bubblePop {
  0% {
    transform: translateX(-50%) scale(0.85);
    opacity: 0;
  }
  100% {
    transform: translateX(-50%) scale(1);
    opacity: 1;
  }
}
@keyframes bodyFloat {
  0%,
  100% {
    transform: translateY(0) scale(1, 1);
  }
  25% {
    transform: translateY(-3px) scale(1.01, 0.99);
  }
  50% {
    transform: translateY(-1px) scale(0.99, 1.01);
  }
  75% {
    transform: translateY(-4px) scale(1.005, 0.995);
  }
}
@keyframes tentWave {
  0%,
  100% {
    transform: rotate(0deg);
  }
  50% {
    transform: rotate(4deg);
  }
}
@keyframes haloPulse {
  0%,
  100% {
    opacity: 0.25;
    transform: scale(1);
  }
  50% {
    opacity: 0.6;
    transform: scale(1.03);
  }
}
@keyframes sparkTwinkle {
  0%,
  100% {
    opacity: 0.15;
    transform: scale(0.7);
  }
  50% {
    opacity: 1;
    transform: scale(1.3);
  }
}
@keyframes octoDive {
  0% {
    transform: translateY(0);
    opacity: 1;
  }
  40% {
    transform: translateY(6px) scale(1.04, 0.94);
    opacity: 1;
  }
  100% {
    transform: translateY(50px) scale(0.9, 1.05);
    opacity: 0;
  }
}
@keyframes bubbleFade {
  to {
    opacity: 0;
    transform: translateY(-8px);
  }
}
@keyframes cardsFade {
  to {
    opacity: 0;
    transform: translateY(10px);
  }
}
</style>