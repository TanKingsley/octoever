<template>
  <div class="pipeline-empty" :class="{ exiting: isExiting }">
    <!-- 对话气泡 -->
    <div class="speech-bubble">
      <span class="bubble-text">{{ displayText }}</span>
      <span v-if="isTyping" class="cursor">|</span>
    </div>

    <!-- DAG 舞台：章鱼 + 节点占位符 -->
    <div class="pipeline-stage">
      <svg class="pipeline-svg" viewBox="0 0 520 360" preserveAspectRatio="xMidYMid meet">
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
        <ellipse cx="260" cy="340" rx="50" ry="8" fill="rgba(91,124,247,0.1)" filter="url(#softBlur)" />

        <!-- ===== 节点占位符（虚线）===== -->
        <!-- 顶部：开始 -->
        <g
          class="node-placeholder"
          :class="{ active: hoverDir === 'top' }"
          @mouseenter="onNodeEnter('top')"
          @mouseleave="onNodeLeave"
        >
          <rect x="220" y="22" width="80" height="50" rx="10" fill="none" stroke="#d0d5dd" stroke-width="1.5" stroke-dasharray="5 3" />
          <g transform="translate(252, 34)">
            <circle cx="8" cy="8" r="7" fill="none" stroke="#bbb" stroke-width="1.5" />
            <polygon points="6,5 6,11 11,8" fill="#bbb" stroke="none" />
          </g>
          <text x="260" y="60" text-anchor="middle" font-size="10" fill="#bbb" font-family="sans-serif">开始</text>
        </g>

        <!-- 左侧：大模型 -->
        <g
          class="node-placeholder"
          :class="{ active: hoverDir === 'left' }"
          @mouseenter="onNodeEnter('left')"
          @mouseleave="onNodeLeave"
        >
          <rect x="28" y="152" width="90" height="56" rx="10" fill="none" stroke="#d0d5dd" stroke-width="1.5" stroke-dasharray="5 3" />
          <g transform="translate(60, 164)">
            <circle cx="8" cy="8" r="7" fill="none" stroke="#bbb" stroke-width="1.5" />
            <path d="M8 3 L9.5 6.5 L13 6.5 L10.2 8.8 L11.2 12.5 L8 10.2 L4.8 12.5 L5.8 8.8 L3 6.5 L6.5 6.5 Z" fill="#bbb" stroke="none" transform="scale(0.55) translate(5,5)" />
          </g>
          <text x="73" y="198" text-anchor="middle" font-size="10" fill="#bbb" font-family="sans-serif">大模型</text>
        </g>

        <!-- 右侧：代码执行 -->
        <g
          class="node-placeholder"
          :class="{ active: hoverDir === 'right' }"
          @mouseenter="onNodeEnter('right')"
          @mouseleave="onNodeLeave"
        >
          <rect x="402" y="152" width="90" height="56" rx="10" fill="none" stroke="#d0d5dd" stroke-width="1.5" stroke-dasharray="5 3" />
          <g transform="translate(434, 164)">
            <rect x="1" y="1" width="14" height="14" rx="2" fill="none" stroke="#bbb" stroke-width="1.5" />
            <polyline points="4,6 6.5,8.5 4,11" fill="none" stroke="#bbb" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round" />
            <line x1="8" y1="11" x2="11" y2="11" stroke="#bbb" stroke-width="1.2" stroke-linecap="round" />
          </g>
          <text x="447" y="198" text-anchor="middle" font-size="10" fill="#bbb" font-family="sans-serif">代码执行</text>
        </g>

        <!-- 底部：结束 -->
        <g
          class="node-placeholder"
          :class="{ active: hoverDir === 'bottom' }"
          @mouseenter="onNodeEnter('bottom')"
          @mouseleave="onNodeLeave"
        >
          <rect x="220" y="288" width="80" height="50" rx="10" fill="none" stroke="#d0d5dd" stroke-width="1.5" stroke-dasharray="5 3" />
          <g transform="translate(252, 300)">
            <circle cx="8" cy="8" r="7" fill="none" stroke="#bbb" stroke-width="1.5" />
            <rect x="5" y="5" width="6" height="6" rx="1.5" fill="#bbb" stroke="none" />
          </g>
          <text x="260" y="326" text-anchor="middle" font-size="10" fill="#bbb" font-family="sans-serif">结束</text>
        </g>

        <!-- ===== 光环 ===== -->
        <g class="halo-group">
          <circle cx="260" cy="180" r="82" fill="none" stroke="#c8ddff" stroke-width="16" filter="url(#haloGlow)" opacity="0.3" class="halo-bloom" />
          <circle cx="260" cy="180" r="80" fill="none" stroke="#a8c8ff" stroke-width="2.5" opacity="0.45" class="halo-ring" />
          <circle cx="260" cy="180" r="75" fill="none" stroke="#d4e6ff" stroke-width="1.2" opacity="0.35" class="halo-inner" />
          <circle cx="190" cy="125" r="3" fill="#a1c6ff" class="spark spark-1" />
          <circle cx="330" cy="130" r="2.5" fill="#a1c6ff" class="spark spark-2" />
          <circle cx="260" cy="98" r="2" fill="#d4e6ff" class="spark spark-3" opacity="0.5" />
        </g>

        <!-- ===== 触手（伸向节点）===== -->
        <path class="tentacle tent-top" d="M 250 140 Q 245 90 245 72" stroke="url(#tentGrad)" stroke-width="8" fill="none" stroke-linecap="round" />
        <circle cx="245" cy="72" r="5" fill="#7B9CFA" />
        <path class="tentacle tent-left" d="M 210 175 Q 150 180 118 180" stroke="url(#tentGrad)" stroke-width="8" fill="none" stroke-linecap="round" />
        <circle cx="118" cy="180" r="5" fill="#7B9CFA" />
        <path class="tentacle tent-right" d="M 310 175 Q 370 180 402 180" stroke="url(#tentGrad)" stroke-width="8" fill="none" stroke-linecap="round" />
        <circle cx="402" cy="180" r="5" fill="#7B9CFA" />
        <path class="tentacle tent-bottom" d="M 270 220 Q 275 270 275 288" stroke="url(#tentGrad)" stroke-width="8" fill="none" stroke-linecap="round" />
        <circle cx="275" cy="288" r="5" fill="#7B9CFA" />
        <path class="tentacle tent-dangle1" d="M 230 225 Q 215 265 210 300" stroke="url(#tentGrad)" stroke-width="7" fill="none" stroke-linecap="round" opacity="0.8" />
        <circle cx="210" cy="300" r="4.5" fill="#7B9CFA" opacity="0.8" />
        <path class="tentacle tent-dangle2" d="M 290 225 Q 305 265 310 300" stroke="url(#tentGrad)" stroke-width="7" fill="none" stroke-linecap="round" opacity="0.8" />
        <circle cx="310" cy="300" r="4.5" fill="#7B9CFA" opacity="0.8" />

        <!-- ===== 身体 ===== -->
        <ellipse cx="260" cy="180" rx="68" ry="58" fill="url(#bodyGrad)" />
        <ellipse cx="238" cy="158" rx="20" ry="12" fill="rgba(255,255,255,0.2)" transform="rotate(-15 238 158)" />
        <ellipse cx="246" cy="166" rx="7" ry="4.5" fill="rgba(255,255,255,0.32)" transform="rotate(-15 246 166)" />

        <!-- 眼睛 — 专注 -->
        <g transform="translate(238, 168)">
          <ellipse cx="0" cy="0" rx="13" ry="15" fill="#fff" stroke="#2d3a8c" stroke-width="2" />
          <circle class="pupil" :cx="pupilX" :cy="pupilY" r="7.5" fill="#1a1a2e" />
          <circle cx="2.5" cy="-2.5" r="2.8" fill="#fff" />
          <circle cx="-1.5" cy="3.5" r="1.1" fill="#fff" opacity="0.8" />
        </g>
        <g transform="translate(282, 168)">
          <ellipse cx="0" cy="0" rx="13" ry="15" fill="#fff" stroke="#2d3a8c" stroke-width="2" />
          <circle class="pupil" :cx="pupilX" :cy="pupilY" r="7.5" fill="#1a1a2e" />
          <circle cx="2.5" cy="-2.5" r="2.8" fill="#fff" />
          <circle cx="-1.5" cy="3.5" r="1.1" fill="#fff" opacity="0.8" />
        </g>

        <!-- 眉毛 — 微抬（期待） -->
        <path d="M 228 158 Q 238 154 248 158" stroke="#2d3a8c" stroke-width="1.8" fill="none" stroke-linecap="round" opacity="0.4" />
        <path d="M 272 158 Q 282 154 292 158" stroke="#2d3a8c" stroke-width="1.8" fill="none" stroke-linecap="round" opacity="0.4" />

        <!-- 腮红 -->
        <ellipse cx="224" cy="188" rx="10" ry="7" fill="#FFB6C1" opacity="0.4" filter="url(#cheekGlow)" />
        <ellipse cx="296" cy="188" rx="10" ry="7" fill="#FFB6C1" opacity="0.4" filter="url(#cheekGlow)" />

        <!-- 嘴巴 -->
        <ellipse cx="260" cy="200" :rx="mouthRx" :ry="mouthRy" fill="#1a1a2e" />
        <ellipse cx="260" cy="201.5" rx="3" ry="2.5" fill="#ff6b8a" opacity="0.6" />

        <!-- 闪光 -->
        <g transform="translate(210, 145)">
          <path d="M0 -6 L1.5 -1.5 L6 0 L1.5 1.5 L0 6 L-1.5 1.5 L-6 0 L-1.5 -1.5 Z" fill="#FFE4B5" opacity="0.6" />
        </g>
        <g transform="translate(314, 150) scale(0.7)">
          <path d="M0 -6 L1.5 -1.5 L6 0 L1.5 1.5 L0 6 L-1.5 1.5 L-6 0 L-1.5 -1.5 Z" fill="#FFE4B5" opacity="0.4" />
        </g>
      </svg>
    </div>

    <!-- 创建按钮 -->
    <button class="create-btn" @click="onCreate">
      <span class="btn-icon">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <circle cx="12" cy="12" r="3" />
          <path d="M12 1v4m0 14v4M4.22 4.22l2.83 2.83m9.9 9.9l2.83 2.83M1 12h4m14 0h4M4.22 19.78l2.83-2.83m9.9-9.9l2.83-2.83" />
        </svg>
      </span>
      <span class="btn-label">创建数据流</span>
      <span class="btn-sub">从零编排 Pipeline</span>
    </button>

    <!-- 提示 -->
    <div class="hint-text">拖拽节点，章鱼会帮你自动连线</div>
  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'

const emit = defineEmits(['select'])

/* ========== 数据 ========== */
const idleLines = [
  "还没有数据流模板，章鱼的手都闲着呢…",
  "拖拽节点，让章鱼帮你串联整个流程",
  "大模型 → 代码执行 → 输出，三步搞定一个 Pipeline",
  "我的触手已经准备好了，就差你的节点来连接",
  "从「开始」节点出发，章鱼带你走完整个数据流",
  "空节点比空钱包还让人焦虑，快创建一个吧",
  "6 条触手，4 条伸向节点，2 条在等你的指令",
  "Pipeline 就像章鱼的神经网络，高效且有序",
  "点击「创建数据流」，开启你的第一个编排",
]

const nodeMap = {
  top: {
    bubble: "开始节点是 Pipeline 的起点，一切从这里出发",
    pupil: { x: 0, y: -1 },
  },
  left: {
    bubble: "大模型节点可以接入 GPT/Claude 等进行推理",
    pupil: { x: -3, y: 0 },
  },
  right: {
    bubble: "代码执行节点支持 Python/JS 自定义逻辑",
    pupil: { x: 3, y: 0 },
  },
  bottom: {
    bubble: "结束节点汇总结果，输出最终数据",
    pupil: { x: 0, y: 2 },
  },
}

/* ========== 状态 ========== */
const displayText = ref('')
const isTyping = ref(false)
const currentLineIndex = ref(0)
const hoverDir = ref(null)
const pupilX = ref(0)
const pupilY = ref(1)
const mouthRx = ref(5)
const mouthRy = ref(5.5)
const isExiting = ref(false)

let typeTimer = null
let lineTimer = null

/* ========== 打字机引擎 ========== */
function typeLine() {
  const line = idleLines[currentLineIndex.value]
  let charIndex = 0
  displayText.value = ''
  isTyping.value = true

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
  displayText.value = text
}

function restoreIdle() {
  clearTimeout(typeTimer)
  clearTimeout(lineTimer)
  isTyping.value = false
  typeLine()
}

/* ========== 交互 ========== */
function onNodeEnter(dir) {
  const info = nodeMap[dir]
  hoverDir.value = dir
  switchBubble(info.bubble)
  pupilX.value = info.pupil.x
  pupilY.value = 1 + info.pupil.y
  mouthRx.value = 6
  mouthRy.value = 4
}

function onNodeLeave() {
  hoverDir.value = null
  restoreIdle()
  pupilX.value = 0
  pupilY.value = 1
  mouthRx.value = 5
  mouthRy.value = 5.5
}

function onCreate() {
  isExiting.value = true
  emit('select')
  setTimeout(() => {
    isExiting.value = false
    restoreIdle()
    pupilX.value = 0
    pupilY.value = 1
    mouthRx.value = 5
    mouthRy.value = 5.5
  }, 1500)
}

/* ========== 生命周期 ========== */
onMounted(() => typeLine())
onUnmounted(() => {
  clearTimeout(typeTimer)
  clearTimeout(lineTimer)
})
</script>

<style scoped>
.pipeline-empty {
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
.pipeline-empty.exiting .pipeline-stage {
  animation: octoDive 0.8s cubic-bezier(0.4, 0, 0.6, 1) forwards;
}
.pipeline-empty.exiting .speech-bubble {
  animation: bubbleFade 0.35s ease forwards;
}
.pipeline-empty.exiting .create-btn {
  animation: btnFade 0.35s ease 0.15s forwards;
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

/* ===== 舞台 ===== */
.pipeline-stage {
  position: relative;
  width: 100%;
  max-width: 520px;
  height: 360px;
}
.pipeline-svg {
  width: 100%;
  height: 100%;
  overflow: visible;
  animation: bodyFloat 4s ease-in-out infinite;
}

/* 节点占位符 */
.node-placeholder {
  cursor: pointer;
  transition: all 0.3s ease;
}
.node-placeholder rect {
  transition: all 0.3s ease;
}
.node-placeholder text {
  transition: all 0.3s ease;
}
.node-placeholder circle,
.node-placeholder polygon,
.node-placeholder polyline,
.node-placeholder line,
.node-placeholder path {
  transition: all 0.3s ease;
}
.node-placeholder:hover rect,
.node-placeholder.active rect {
  stroke: #5B7CF7;
  stroke-dasharray: none;
  fill: rgba(91, 124, 247, 0.04);
}
.node-placeholder:hover text,
.node-placeholder.active text {
  fill: #5B7CF7;
}
.node-placeholder:hover circle,
.node-placeholder.active circle,
.node-placeholder:hover polygon,
.node-placeholder.active polygon,
.node-placeholder:hover polyline,
.node-placeholder.active polyline,
.node-placeholder:hover line,
.node-placeholder.active line,
.node-placeholder:hover path,
.node-placeholder.active path {
  stroke: #5B7CF7;
  fill: #5B7CF7;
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

/* 触手 */
.tentacle {
  transform-origin: top center;
  animation: tentIdle 3.5s ease-in-out infinite;
}
.tent-top {
  animation-delay: 0s;
}
.tent-left {
  animation-delay: 0.5s;
}
.tent-right {
  animation-delay: 1s;
}
.tent-bottom {
  animation-delay: 0.3s;
}
.tent-dangle1 {
  animation-delay: 0.8s;
}
.tent-dangle2 {
  animation-delay: 1.3s;
}

/* 瞳孔 */
.pupil {
  transition: cx 0.35s cubic-bezier(0.34, 1.56, 0.64, 1),
    cy 0.35s cubic-bezier(0.34, 1.56, 0.64, 1);
}

/* ===== 按钮 ===== */
.create-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  padding: 14px 28px;
  border-radius: 12px;
  border: 1.5px solid #5B7CF7;
  background: #5B7CF7;
  color: #fff;
  cursor: pointer;
  transition: all 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
  text-align: center;
  min-width: 160px;
}
.create-btn:hover {
  background: #4A63D9;
  transform: translateY(-3px);
  box-shadow: 0 8px 24px rgba(91, 124, 247, 0.25);
}
.create-btn:active {
  transform: translateY(-1px);
}
.btn-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.15);
  margin-bottom: 2px;
}
.btn-label {
  font-size: 14px;
  font-weight: 600;
}
.btn-sub {
  font-size: 10px;
  opacity: 0.8;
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
    transform: translateY(-2px) scale(1.01, 0.99);
  }
  50% {
    transform: translateY(-1px) scale(0.99, 1.01);
  }
  75% {
    transform: translateY(-3px) scale(1.005, 0.995);
  }
}
@keyframes tentIdle {
  0%,
  100% {
    transform: rotate(0deg) translateY(0);
  }
  50% {
    transform: rotate(2deg) translateY(-1px);
  }
}
@keyframes haloPulse {
  0%,
  100% {
    opacity: 0.25;
    transform: scale(1);
  }
  50% {
    opacity: 0.55;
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
@keyframes btnFade {
  to {
    opacity: 0;
    transform: translateY(10px);
  }
}
</style>