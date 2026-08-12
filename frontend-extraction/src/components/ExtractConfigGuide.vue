<template>
  <div class="extract-empty" :class="{ exiting: isExiting }">
    <!-- 配置舞台 -->
    <div class="extract-stage">
      <svg class="extract-svg" viewBox="0 0 600 400" preserveAspectRatio="xMidYMid meet">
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
          <linearGradient id="shimmerGrad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stop-color="#fff" stop-opacity="0" />
            <stop offset="50%" stop-color="#fff" stop-opacity="0.5" />
            <stop offset="100%" stop-color="#fff" stop-opacity="0" />
          </linearGradient>
          <filter id="softBlur" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="6" />
          </filter>
          <filter id="bodyGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="14" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        <!-- 地面阴影 -->
        <ellipse cx="280" cy="355" rx="60" ry="8" fill="rgba(91,124,247,0.08)" filter="url(#softBlur)" />

        <!-- ===== 左侧：字段定义 ===== -->
        <g
          class="config-box"
          :class="{ active: hoverDir === 'left' }"
          @mouseenter="onBoxEnter('left')"
          @mouseleave="onBoxLeave"
          @click="onCreate"
        >
          <rect x="55" y="85" width="125" height="80" rx="10" fill="none" stroke="#d0d5dd" stroke-width="1.5" stroke-dasharray="5 3" />
          <rect x="20" y="85" width="40" height="80" fill="url(#shimmerGrad)" opacity="0.4">
            <animate attributeName="x" values="20;220" dur="2.5s" repeatCount="indefinite" />
          </rect>
          <text x="117" y="115" text-anchor="middle" font-size="12" fill="#bbb" font-family="sans-serif" font-weight="500">字段定义</text>
          <line x1="75" y1="130" x2="160" y2="130" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
          <line x1="75" y1="143" x2="150" y2="143" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
          <line x1="75" y1="156" x2="140" y2="156" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
        </g>

        <!-- ===== 右上：提示词模板 ===== -->
        <g
          class="config-box"
          :class="{ active: hoverDir === 'topRight' }"
          @mouseenter="onBoxEnter('topRight')"
          @mouseleave="onBoxLeave"
          @click="onCreate"
        >
          <rect x="420" y="65" width="125" height="75" rx="10" fill="none" stroke="#d0d5dd" stroke-width="1.5" stroke-dasharray="5 3" />
          <rect x="385" y="65" width="40" height="75" fill="url(#shimmerGrad)" opacity="0.4">
            <animate attributeName="x" values="385;585" dur="2.5s" repeatCount="indefinite" begin="0.8s" />
          </rect>
          <text x="482" y="92" text-anchor="middle" font-size="12" fill="#bbb" font-family="sans-serif" font-weight="500">提示词模板</text>
          <line x1="440" y1="105" x2="525" y2="105" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
          <line x1="440" y1="118" x2="515" y2="118" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
          <line x1="440" y1="131" x2="505" y2="131" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
        </g>

        <!-- ===== 右下：输出格式 ===== -->
        <g
          class="config-box"
          :class="{ active: hoverDir === 'bottomRight' }"
          @mouseenter="onBoxEnter('bottomRight')"
          @mouseleave="onBoxLeave"
          @click="onCreate"
        >
          <rect x="420" y="175" width="125" height="75" rx="10" fill="none" stroke="#d0d5dd" stroke-width="1.5" stroke-dasharray="5 3" />
          <rect x="385" y="175" width="40" height="75" fill="url(#shimmerGrad)" opacity="0.4">
            <animate attributeName="x" values="385;585" dur="2.5s" repeatCount="indefinite" begin="1.6s" />
          </rect>
          <text x="482" y="202" text-anchor="middle" font-size="12" fill="#bbb" font-family="sans-serif" font-weight="500">输出格式</text>
          <line x1="440" y1="215" x2="525" y2="215" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
          <line x1="440" y1="228" x2="515" y2="228" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
          <line x1="440" y1="241" x2="505" y2="241" stroke="#e5e5e5" stroke-width="1.5" stroke-linecap="round" />
        </g>

        <!-- ===== 章鱼 ===== -->
        <!-- 身体光晕 -->
        <circle cx="280" cy="200" r="78" fill="rgba(168,196,255,0.12)" filter="url(#bodyGlow)" />

        <!-- 支撑触手 - 左（八字外撇） -->
        <path class="tentacle tent-support-l" d="M 250 250 Q 228 285 212 318" stroke="url(#tentGrad)" stroke-width="7.5" fill="none" stroke-linecap="round" />
        <circle cx="212" cy="318" r="5" fill="#7B9CFA" />

        <!-- 支撑触手 - 右（八字外撇） -->
        <path class="tentacle tent-support-r" d="M 310 250 Q 332 285 348 318" stroke="url(#tentGrad)" stroke-width="7.5" fill="none" stroke-linecap="round" />
        <circle cx="348" cy="318" r="5" fill="#7B9CFA" />

        <!-- 左侧触手：拿笔指向字段定义 -->
        <path class="tentacle tent-pen" d="M 230 208 Q 193 194 165 175" stroke="url(#tentGrad)" stroke-width="7" fill="none" stroke-linecap="round" />
        <circle cx="165" cy="175" r="4.5" fill="#7B9CFA" />
        <!-- 笔 -->
        <g transform="translate(165, 175) rotate(-38)">
          <rect x="-1" y="-2" width="14" height="4" rx="1" fill="#f9a825" />
          <polygon points="-1,0 -6,-1.5 -6,1.5" fill="#999" />
        </g>

        <!-- 右侧触手：叉腰/撑腰（缩短一半） -->
        <path class="tentacle tent-waist" d="M 330 208 Q 355 225 358 240" stroke="url(#tentGrad)" stroke-width="7" fill="none" stroke-linecap="round" />
        <circle cx="358" cy="240" r="4.5" fill="#7B9CFA" />

        <!-- 身体 - 宽度保持60，拉高到52，更椭圆 -->
        <ellipse cx="280" cy="195" rx="60" ry="52" fill="url(#bodyGrad)" />
        <!-- 身体高光 -->
        <ellipse cx="258" cy="172" rx="18" ry="11" fill="rgba(255,255,255,0.18)" transform="rotate(-12 258 172)" />
        <ellipse cx="266" cy="180" rx="6.5" ry="4.5" fill="rgba(255,255,255,0.3)" transform="rotate(-12 266 180)" />

        <!-- 眼睛 - 随头部拉高上移 -->
        <g transform="translate(262, 180)">
          <ellipse cx="0" cy="0" rx="12" ry="14" fill="#fff" stroke="#2d3a8c" stroke-width="1.8" />
          <circle class="pupil" :cx="pupilX" :cy="pupilY" r="6.5" fill="#1a1a2e" />
          <circle cx="2.5" cy="-2.5" r="2.5" fill="#fff" />
          <circle cx="-1.5" cy="3.5" r="1" fill="#fff" opacity="0.8" />
        </g>
        <g transform="translate(298, 180)">
          <ellipse cx="0" cy="0" rx="12" ry="14" fill="#fff" stroke="#2d3a8c" stroke-width="1.8" />
          <circle class="pupil" :cx="pupilX" :cy="pupilY" r="6.5" fill="#1a1a2e" />
          <circle cx="2.5" cy="-2.5" r="2.5" fill="#fff" />
          <circle cx="-1.5" cy="3.5" r="1" fill="#fff" opacity="0.8" />
        </g>

        <!-- 眉毛 - 微蹙（学者沉思） -->
        <path d="M 252 170 Q 262 167 272 170" stroke="#2d3a8c" stroke-width="1.5" fill="none" stroke-linecap="round" opacity="0.35" />
        <path d="M 288 170 Q 298 167 308 170" stroke="#2d3a8c" stroke-width="1.5" fill="none" stroke-linecap="round" opacity="0.35" />

        <!-- 腮红 -->
        <ellipse cx="248" cy="196" rx="9" ry="6" fill="#FFB6C1" opacity="0.35" filter="url(#softBlur)" />
        <ellipse cx="312" cy="196" rx="9" ry="6" fill="#FFB6C1" opacity="0.35" filter="url(#softBlur)" />

        <!-- 嘴巴 - 沉思小圆 -->
        <ellipse cx="280" cy="207" :rx="mouthRx" :ry="mouthRy" fill="#1a1a2e" />
        <ellipse cx="280" cy="208" rx="2" ry="1.8" fill="#ff6b8a" opacity="0.5" />

        <!-- 小闪光 -->
        <g transform="translate(232, 164) scale(0.7)">
          <path d="M0 -6 L1.5 -1.5 L6 0 L1.5 1.5 L0 6 L-1.5 1.5 L-6 0 L-1.5 -1.5 Z" fill="#FFE4B5" opacity="0.5" />
        </g>
      </svg>
    </div>

  </div>
</template>

<script setup>
import { ref, onMounted, onUnmounted } from 'vue'

const emit = defineEmits(['create'])

/* ========== 数据 ========== */
const boxMap = {
  left: {
    pupil: { x: -3, y: -0.5 },
  },
  topRight: {
    pupil: { x: 2, y: -2 },
  },
  bottomRight: {
    pupil: { x: 2, y: 2 },
  },
}

/* ========== 状态 ========== */
const hoverDir = ref(null)
const pupilX = ref(0)
const pupilY = ref(0.5)
const mouthRx = ref(4)
const mouthRy = ref(4.5)
const isExiting = ref(false)

/* ========== 交互 ========== */
function onBoxEnter(dir) {
  const info = boxMap[dir]
  hoverDir.value = dir
  pupilX.value = info.pupil.x
  pupilY.value = 0.5 + info.pupil.y
  mouthRx.value = 5
  mouthRy.value = 3.5
}

function onBoxLeave() {
  hoverDir.value = null
  pupilX.value = 0
  pupilY.value = 0.5
  mouthRx.value = 4
  mouthRy.value = 4.5
}

function onCreate() {
  isExiting.value = true
  emit('create')
  setTimeout(() => {
    isExiting.value = false
    pupilX.value = 0
    pupilY.value = 0.5
    mouthRx.value = 4
    mouthRy.value = 4.5
  }, 1500)
}
</script>

<style scoped>
.extract-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  padding: 20px;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
    "PingFang SC", "Microsoft YaHei", sans-serif;
  transition: opacity 0.5s ease;
}

/* ===== 退场动画 ===== */
.extract-empty.exiting .extract-stage {
  animation: octoDive 0.8s cubic-bezier(0.4, 0, 0.6, 1) forwards;
}

/* ===== 舞台 ===== */
.extract-stage {
  position: relative;
  width: 100%;
  max-width: 600px;
  height: 340px;
}
.extract-svg {
  width: 100%;
  height: 100%;
  overflow: visible;
  animation: bodyFloat 4s ease-in-out infinite;
}

/* 配置框 */
.config-box {
  cursor: pointer;
}
.config-box rect[fill="none"] {
  transition: all 0.3s ease;
}
.config-box text {
  transition: all 0.3s ease;
}
.config-box line {
  transition: all 0.3s ease;
}
.config-box:hover rect[fill="none"],
.config-box.active rect[fill="none"] {
  stroke: #5B7CF7;
  stroke-dasharray: none;
  fill: rgba(91, 124, 247, 0.04);
}
.config-box:hover text,
.config-box.active text {
  fill: #5B7CF7;
}
.config-box:hover line,
.config-box.active line {
  stroke: #c8d4ff;
}

/* 触手 */
.tentacle {
  transform-origin: top center;
}
.tent-pen {
  animation: penHesitate 2.5s ease-in-out infinite;
}
.tent-waist {
  animation: waistSway 3s ease-in-out infinite;
}
.tent-support-l {
  animation: supportSway 3.5s ease-in-out infinite;
}
.tent-support-r {
  animation: supportSway 3.5s ease-in-out infinite 0.5s;
}

/* 瞳孔 */
.pupil {
  transition: cx 0.35s cubic-bezier(0.34, 1.56, 0.64, 1),
    cy 0.35s cubic-bezier(0.34, 1.56, 0.64, 1);
}

/* ===== 动画关键帧 ===== */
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
@keyframes penHesitate {
  0%, 100% {
    transform: rotate(0deg) translateY(0);
  }
  20% {
    transform: rotate(1deg) translateY(-1px);
  }
  40% {
    transform: rotate(-0.5deg) translateY(0.5px);
  }
  60% {
    transform: rotate(0.5deg) translateY(-0.5px);
  }
  80% {
    transform: rotate(-1deg) translateY(1px);
  }
}
@keyframes waistSway {
  0%, 100% {
    transform: rotate(0deg) translateY(0);
  }
  33% {
    transform: rotate(1.5deg) translateY(-1px);
  }
  66% {
    transform: rotate(-0.5deg) translateY(0.5px);
  }
}
@keyframes supportSway {
  0%, 100% {
    transform: rotate(0deg) translateY(0);
  }
  50% {
    transform: rotate(2deg) translateY(-1.5px);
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
</style>