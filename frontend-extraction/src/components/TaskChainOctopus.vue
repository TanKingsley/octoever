<template>
  <div class="otc-wrap">
    <div class="otc-bubble">
      <span>{{ displayText }}</span>
      <span v-if="isTyping" class="otc-cursor">|</span>
    </div>

    <div class="otc-scene">
      <div class="otc-nodes">
        <div class="otc-node otc-n1" data-label="数据源" @click="onNodeClick('数据源')"><div class="otc-npulse"></div></div>
        <div class="otc-node otc-n2" data-label="清洗" @click="onNodeClick('清洗')"><div class="otc-npulse"></div></div>
        <div class="otc-node otc-n3" data-label="转换" @click="onNodeClick('转换')"><div class="otc-npulse"></div></div>
        <div class="otc-node otc-n4" data-label="校验" @click="onNodeClick('校验')"><div class="otc-npulse"></div></div>
        <div class="otc-node otc-n5" data-label="归档" @click="onNodeClick('归档')"><div class="otc-npulse"></div></div>
        <div class="otc-node otc-n6" data-label="通知" @click="onNodeClick('通知')"><div class="otc-npulse"></div></div>
      </div>

      <svg class="otc-svg" viewBox="0 0 660 300" preserveAspectRatio="none">
        <defs>
          <marker id="otcArrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
            <path d="M0,0 L6,3 L0,6 L1.5,3 Z" fill="#d0d5dd"/>
          </marker>
        </defs>
        <path class="otc-edge" d="M -83 151 Q 15 110 121 76" marker-end="url(#otcArrow)"/>
        <path class="otc-edge" d="M -83 151 Q 30 195 169 226" marker-end="url(#otcArrow)"/>
        <path class="otc-edge" d="M 121 76 Q 260 100 409 141" marker-end="url(#otcArrow)"/>
        <path class="otc-edge" d="M 169 226 Q 280 190 409 141" marker-end="url(#otcArrow)"/>
        <path class="otc-edge" d="M 409 141 Q 500 115 601 101" marker-end="url(#otcArrow)"/>
        <path class="otc-edge" d="M 409 141 Q 520 185 649 226" marker-end="url(#otcArrow)"/>
      </svg>

      <div class="otc-octopus">
        <svg class="otc-body-svg" viewBox="0 0 140 190" preserveAspectRatio="xMidYMid meet">
          <defs>
            <radialGradient id="cuteGrad" cx="40%" cy="35%" r="60%">
              <stop offset="0%" stop-color="#B8D0FF" />
              <stop offset="35%" stop-color="#8AABFF" />
              <stop offset="100%" stop-color="#5B7CF7" />
            </radialGradient>
            <filter id="cuteBlur">
              <feGaussianBlur stdDeviation="4" />
            </filter>
          </defs>

          <circle cx="70" cy="75" r="60" fill="rgba(168,196,255,0.18)" filter="url(#cuteBlur)" />

          <path class="otc-tentacle-path" d="M 50 95 Q 32 85 20 78" stroke="url(#cuteGrad)" stroke-width="5" fill="none" stroke-linecap="round" />
          <circle cx="20" cy="78" r="3.5" fill="#7B9CFA" />
          <path class="otc-tentacle-path" d="M 42 105 Q 24 112 14 125" stroke="url(#cuteGrad)" stroke-width="5" fill="none" stroke-linecap="round" />
          <circle cx="14" cy="125" r="3.5" fill="#7B9CFA" />
          <path class="otc-tentacle-path" d="M 48 115 Q 38 142 34 170" stroke="url(#cuteGrad)" stroke-width="6" fill="none" stroke-linecap="round" />
          <circle cx="34" cy="170" r="4" fill="#7B9CFA" />
          <path class="otc-tentacle-path" d="M 58 118 Q 54 148 50 176" stroke="url(#cuteGrad)" stroke-width="6" fill="none" stroke-linecap="round" />
          <circle cx="50" cy="176" r="4" fill="#7B9CFA" />

          <path class="otc-tentacle-path" d="M 90 95 Q 108 85 120 78" stroke="url(#cuteGrad)" stroke-width="5" fill="none" stroke-linecap="round" />
          <circle cx="120" cy="78" r="3.5" fill="#7B9CFA" />
          <path class="otc-tentacle-path" d="M 98 105 Q 116 112 126 125" stroke="url(#cuteGrad)" stroke-width="5" fill="none" stroke-linecap="round" />
          <circle cx="126" cy="125" r="3.5" fill="#7B9CFA" />
          <path class="otc-tentacle-path" d="M 82 118 Q 86 148 90 176" stroke="url(#cuteGrad)" stroke-width="6" fill="none" stroke-linecap="round" />
          <circle cx="90" cy="176" r="4" fill="#7B9CFA" />
          <path class="otc-tentacle-path" d="M 92 115 Q 102 142 106 170" stroke="url(#cuteGrad)" stroke-width="6" fill="none" stroke-linecap="round" />
          <circle cx="106" cy="170" r="4" fill="#7B9CFA" />

          <ellipse cx="70" cy="75" rx="48" ry="44" fill="url(#cuteGrad)" />
          <ellipse cx="52" cy="58" rx="15" ry="10" fill="rgba(255,255,255,0.22)" transform="rotate(-10 52 58)" />
          <ellipse cx="60" cy="66" rx="5.5" ry="4" fill="rgba(255,255,255,0.38)" transform="rotate(-10 60 66)" />

          <path d="M 52 55 Q 60 57 68 55" stroke="#2d3a8c" stroke-width="1.5" fill="none" stroke-linecap="round" opacity="0.3" />
          <path d="M 72 55 Q 80 57 88 55" stroke="#2d3a8c" stroke-width="1.5" fill="none" stroke-linecap="round" opacity="0.3" />

          <g transform="translate(58, 65)">
            <ellipse cx="0" cy="0" rx="13" ry="14" fill="#fff" stroke="#2d3a8c" stroke-width="1.6" />
            <circle cx="0" cy="1" r="7" fill="#1a1a2e" />
            <circle cx="3" cy="-3" r="3" fill="#fff" />
            <circle cx="-2" cy="4" r="1.2" fill="#fff" opacity="0.8" />
          </g>
          <g transform="translate(82, 65)">
            <ellipse cx="0" cy="0" rx="13" ry="14" fill="#fff" stroke="#2d3a8c" stroke-width="1.6" />
            <circle cx="0" cy="1" r="7" fill="#1a1a2e" />
            <circle cx="3" cy="-3" r="3" fill="#fff" />
            <circle cx="-2" cy="4" r="1.2" fill="#fff" opacity="0.8" />
          </g>

          <ellipse cx="48" cy="82" rx="9" ry="7" fill="#FFB6C1" opacity="0.5" filter="url(#cuteBlur)" />
          <ellipse cx="92" cy="82" rx="9" ry="7" fill="#FFB6C1" opacity="0.5" filter="url(#cuteBlur)" />

          <ellipse cx="70" cy="92" rx="4" ry="5" fill="#1a1a2e" />
          <ellipse cx="70" cy="93.5" rx="2.5" ry="2" fill="#ff6b8a" opacity="0.6" />

          <g transform="translate(42, 52) scale(0.7)">
            <path d="M0 -6 L1.5 -1.5 L6 0 L1.5 1.5 L0 6 L-1.5 1.5 L-6 0 L-1.5 -1.5 Z" fill="#FFE4B5" opacity="0.55" />
          </g>

          <rect x="48" y="38" width="44" height="8" rx="2" fill="#2d3a8c" />
          <rect x="53" y="26" width="34" height="14" rx="4" fill="#2d3a8c" />
          <text x="70" y="37" text-anchor="middle" font-size="10" fill="#f9a825">☀</text>
        </svg>
      </div>
    </div>

    <div class="otc-actions">
      <button class="otc-btn otc-btn-primary" @click="onNewChain">
        <span class="otc-btn-icon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="5" cy="12" r="3"/><circle cx="19" cy="12" r="3"/><line x1="8" y1="12" x2="16" y2="12"/><line x1="12" y1="8" x2="12" y2="16"/></svg></span>
        <span class="otc-btn-label">新建任务链</span><span class="otc-btn-sub">从零开始编排</span>
      </button>
      <button class="otc-btn otc-btn-secondary" @click="onDataFlow">
        <span class="otc-btn-icon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 14h4v7H4z"/><path d="M10 10h4v11h-4z"/><path d="M16 6h4v15h-4z"/><path d="M2 20h20"/></svg></span>
        <span class="otc-btn-label">数据流编排</span><span class="otc-btn-sub">创建 DAG 模板</span>
      </button>
    </div>

    <div class="otc-hint">{{ hintText }}</div>
  </div>
</template>
<script setup>
import { ref, onMounted, onUnmounted } from 'vue'

const emit = defineEmits(['new-chain', 'data-flow', 'node-click'])

const lines = [
  "你好！我是任务链编排章鱼",
  "8 条触手已就绪，随时为你串联任务节点",
  "点击「新建任务链」从零开始构建 DAG",
  "或者先「数据流编排」创建可复用的模板",
  "每个节点都可以拖拽调整依赖关系",
  "我的触手会自动重新布线，保持拓扑正确",
  "任务链就像我的神经网络，高效且有序",
  "准备好开始了吗？选一个入口吧 👆",
  "DAG 模板可以保存，下次一键复用",
  "所有任务节点状态实时同步，错漏无处遁形",
]

const hintLines = [
  "点击按钮开始编排你的任务链",
  "拖拽节点可调整 DAG 拓扑",
  "策略模板让复用更高效",
  "章鱼触手会自动优化连线",
]

const displayText = ref('')
const isTyping = ref(true)
const currentLineIndex = ref(0)
const currentHintIndex = ref(0)
const hintText = ref(hintLines[0])

let typeTimer = null, lineTimer = null

function typeLine() {
  const line = lines[currentLineIndex.value]
  let charIndex = 0
  displayText.value = ''
  isTyping.value = true
  function typeChar() {
    if (charIndex < line.length) {
      displayText.value = line.substring(0, charIndex + 1)
      charIndex++
      typeTimer = setTimeout(typeChar, 30 + Math.random() * 40)
    } else {
      isTyping.value = false
      lineTimer = setTimeout(() => {
        currentLineIndex.value = (currentLineIndex.value + 1) % lines.length
        currentHintIndex.value = (currentHintIndex.value + 1) % hintLines.length
        hintText.value = hintLines[currentHintIndex.value]
        typeLine()
      }, 3500)
    }
  }
  typeChar()
}

function onNewChain() { emit('new-chain') }
function onDataFlow() { emit('data-flow') }
function onNodeClick(label) { emit('node-click', label) }

onMounted(() => typeLine())
onUnmounted(() => { clearTimeout(typeTimer); clearTimeout(lineTimer) })
</script>
<style scoped>
.otc-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 20px;
  padding: 24px;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
    "PingFang SC", "Microsoft YaHei", sans-serif;
}

/* ===== 气泡 ===== */
.otc-bubble {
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
.otc-bubble::after {
  content: '';
  position: absolute;
  bottom: -8px;
  left: 50%;
  transform: translateX(-50%);
  border-left: 8px solid transparent;
  border-right: 8px solid transparent;
  border-top: 8px solid #5B7CF7;
}
.otc-cursor {
  display: inline-block;
  color: #5B7CF7;
  font-weight: 300;
  animation: blink 1s step-end infinite;
  margin-left: 2px;
}

/* ===== 场景 ===== */
.otc-scene {
  position: relative;
  width: 550px;
  max-width: 550px;
  height: 300px;
  overflow: visible !important;
}

/* 节点 */
.otc-nodes {
  position: absolute;
  inset: 0;
}
.otc-node {
  position: absolute;
  width: 48px;
  height: 48px;
  border: 2px dashed #c8d4ff;
  border-radius: 50%;
  background: #fff;
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.3s ease;
  box-shadow: 0 2px 8px rgba(91, 124, 247, 0.08);
}
.otc-node:hover {
  border-color: #5B7CF7;
  border-style: solid;
  transform: scale(1.08);
  box-shadow: 0 4px 16px rgba(91, 124, 247, 0.15);
}
.otc-node::after {
  content: attr(data-label);
  position: absolute;
  bottom: -20px;
  left: 50%;
  transform: translateX(-50%);
  font-size: 11px;
  color: #bbb;
  white-space: nowrap;
}
.otc-npulse {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #c8d4ff;
  animation: nodePulse 2s ease-in-out infinite;
}
.otc-n1 { left: -90px; top: 130px; }
.otc-n2 { left: 80px; top: 55px; }
.otc-n3 { left: 120px; top: 205px; }
.otc-n4 { left: 320px; top: 120px; }
.otc-n5 { left: 480px; top: 80px; }
.otc-n6 { left: 520px; top: 205px; }

/* 连线 */
.otc-svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  overflow: visible !important;
  pointer-events: none;
}
.otc-edge {
  fill: none;
  stroke: #d0d5dd;
  stroke-width: 1.5;
  stroke-dasharray: 5 3;
}

/* ===== 章鱼 ===== */
.otc-octopus {
  position: absolute;
  left: 169px;
  top: 85px;
  width: 150px;
  height: 204px;
  z-index: 5;
  transform: none;
}
.otc-body-svg {
  width: 100%;
  height: 100%;
  overflow: visible;
  animation: bodyFloat 4s ease-in-out infinite;
}
.otc-tentacle-path {
  transform-origin: top center;
  animation: tentIdle 3s ease-in-out infinite;
}
.otc-tentacle-path:nth-child(2) { animation-delay: 0s; }
.otc-tentacle-path:nth-child(4) { animation-delay: 0.3s; }
.otc-tentacle-path:nth-child(6) { animation-delay: 0.6s; }
.otc-tentacle-path:nth-child(8) { animation-delay: 0.9s; }
.otc-tentacle-path:nth-child(10) { animation-delay: 1.2s; }
.otc-tentacle-path:nth-child(12) { animation-delay: 1.5s; }
.otc-tentacle-path:nth-child(14) { animation-delay: 1.8s; }
.otc-tentacle-path:nth-child(16) { animation-delay: 2.1s; }

/* ===== 按钮 ===== */
.otc-actions {
  display: flex;
  gap: 16px;
  margin-top: 8px;
}
.otc-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 16px 28px;
  border-radius: 14px;
  border: 1.5px solid #e0e4f0;
  background: #fff;
  cursor: pointer;
  transition: all 0.3s cubic-bezier(0.34, 1.56, 0.64, 1);
  min-width: 160px;
  box-shadow: 0 2px 12px rgba(0,0,0,0.04);
}
.otc-btn:hover {
  transform: translateY(-2px);
  box-shadow: 0 8px 24px rgba(91, 124, 247, 0.12);
}
.otc-btn-primary {
  border-color: #5B7CF7;
}
.otc-btn-primary:hover {
  background: #f5f7ff;
}
.otc-btn-secondary:hover {
  border-color: #c8d4ff;
}
.otc-btn-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 10px;
  margin-bottom: 4px;
}
.otc-btn-primary .otc-btn-icon {
  background: linear-gradient(135deg, #5B7CF7, #7B9CFA);
  color: #fff;
}
.otc-btn-secondary .otc-btn-icon {
  background: #f0f2f8;
  color: #666;
}
.otc-btn-label {
  font-size: 14px;
  font-weight: 600;
  color: #333;
}
.otc-btn-sub {
  font-size: 11px;
  color: #999;
}

/* 提示 */
.otc-hint {
  font-size: 12px;
  color: #bbb;
  margin-top: 4px;
}

/* ===== 动画 ===== */
@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0; }
}
@keyframes bubblePop {
  0% { transform: translateX(-50%) scale(0.85); opacity: 0; }
  100% { transform: translateX(-50%) scale(1); opacity: 1; }
}
@keyframes nodePulse {
  0%, 100% { transform: scale(1); opacity: 0.6; }
  50% { transform: scale(1.3); opacity: 0.2; }
}
@keyframes bodyFloat {
  0%, 100% { transform: translateY(0) scale(1, 1); }
  25% { transform: translateY(-2px) scale(1.01, 0.99); }
  50% { transform: translateY(-1px) scale(0.99, 1.01); }
  75% { transform: translateY(-3px) scale(1.005, 0.995); }
}
@keyframes tentIdle {
  0%, 100% { transform: rotate(0deg) translateY(0); }
  50% { transform: rotate(1.5deg) translateY(-1px); }
}
</style>