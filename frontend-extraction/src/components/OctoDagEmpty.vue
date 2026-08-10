<template>
  <div class="octoever-empty-state">
    <!-- 顶部对话气泡 -->
    <div class="chat-bubble">
      <span class="bubble-text">我的触手已待命，帮你串联任务节点</span>
      <div class="bubble-tail"></div>
    </div>

    <!-- 章鱼主体 SVG -->
    <svg class="octopus-svg" viewBox="0 0 460 400" xmlns="http://www.w3.org/2000/svg">
      <defs>
        <!-- 身体径向渐变：上半亮，下半深 -->
        <radialGradient id="bodyGrad" cx="0.5" cy="0.35" r="0.7">
          <stop offset="0%" stop-color="#3B82F6" />
          <stop offset="50%" stop-color="#2563EB" />
          <stop offset="100%" stop-color="#1D4ED8" />
        </radialGradient>
        <!-- 触手线性渐变 -->
        <linearGradient id="tentacleGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#2563EB" />
          <stop offset="100%" stop-color="#1E40AF" />
        </linearGradient>
      </defs>

      <style>
        @keyframes haloBreath {
          0%, 100% { transform: scale(1); opacity: 0.4; }
          50% { transform: scale(1.1); opacity: 0.7; }
        }
        @keyframes bodyBreathe {
          0%, 100% { transform: scale(1); }
          50% { transform: scale(1.015); }
        }
        @keyframes tentacleSwayL {
          0% { transform: rotate(-1.5deg); }
          100% { transform: rotate(1.5deg); }
        }
        @keyframes tentacleSwayR {
          0% { transform: rotate(1.5deg); }
          100% { transform: rotate(-1.5deg); }
        }
        @keyframes starBlink {
          0%, 100% { opacity: 0.3; }
          50% { opacity: 0.8; }
        }
        @keyframes dotFloat {
          0%, 100% { opacity: 0.15; transform: translateY(0); }
          50% { opacity: 0.4; transform: translateY(-6px); }
        }
      </style>

      <!-- 氛围点缀：散落小圆点 -->
      <circle cx="60" cy="150" r="2.5" fill="#93C5FD" style="animation: dotFloat 5s infinite;" />
      <circle cx="400" cy="170" r="2" fill="#93C5FD" style="animation: dotFloat 6s infinite 1s;" />
      <circle cx="75" cy="300" r="2" fill="#93C5FD" style="animation: dotFloat 5.5s infinite 2s;" />
      <circle cx="390" cy="320" r="2.5" fill="#93C5FD" style="animation: dotFloat 4.5s infinite 0.5s;" />
      <circle cx="45" cy="230" r="1.5" fill="#93C5FD" style="animation: dotFloat 7s infinite 1.2s;" />
      <circle cx="420" cy="250" r="2" fill="#93C5FD" style="animation: dotFloat 6s infinite 2.5s;" />

      <!-- 四角星光 -->
      <g transform="translate(150, 75)" style="animation: starBlink 3s infinite;">
        <path d="M0,-7 L1.8,-1.8 L7,0 L1.8,1.8 L0,7 L-1.8,1.8 L-7,0 L-1.8,-1.8 Z" fill="#60A5FA" />
      </g>
      <g transform="translate(310, 70)" style="animation: starBlink 3.5s infinite 0.8s;">
        <path d="M0,-6 L1.5,-1.5 L6,0 L1.5,1.5 L0,6 L-1.5,1.5 L-6,0 L-1.5,-1.5 Z" fill="#60A5FA" />
      </g>

      <!-- 顶部空心椭圆光环 -->
      <g transform="translate(230, 65)" style="transform-origin: center; animation: haloBreath 4s ease-in-out infinite;">
        <ellipse cx="0" cy="0" rx="32" ry="8" fill="none" stroke="#93C5FD" stroke-width="1.5" opacity="0.7" />
      </g>

      <!-- ===== 触手（8根，向两侧展开，自然下垂） ===== -->
      <!-- 左后1：最外侧，向左下方展开 -->
      <g style="transform-origin: 165px 240px; animation: tentacleSwayL 5s ease-in-out infinite alternate;">
        <path d="M165 240 C130 255, 105 285, 95 320 C90 340, 100 355, 112 348 C122 342, 128 320, 135 295 C145 270, 155 252, 172 245" fill="url(#tentacleGrad)" />
        <circle cx="104" cy="332" r="4" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="112" cy="345" r="3.5" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
      </g>
      <!-- 左后2 -->
      <g style="transform-origin: 180px 250px; animation: tentacleSwayL 5.3s ease-in-out infinite alternate;">
        <path d="M180 250 C150 268, 128 300, 120 335 C116 355, 125 368, 136 362 C145 356, 152 335, 158 310 C166 285, 172 265, 185 258" fill="url(#tentacleGrad)" />
        <circle cx="128" cy="322" r="4" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="124" cy="340" r="3.5" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="132" cy="355" r="3" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
      </g>
      <!-- 左前1 -->
      <g style="transform-origin: 195px 258px; animation: tentacleSwayL 5.6s ease-in-out infinite alternate;">
        <path d="M195 258 C170 278, 152 312, 145 348 C142 368, 150 380, 162 375 C170 370, 176 350, 182 325 C188 300, 192 280, 200 268" fill="url(#tentacleGrad)" />
        <circle cx="152" cy="335" r="4" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="158" cy="355" r="3.5" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="166" cy="368" r="3" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
      </g>
      <!-- 左前2（中间偏左，接近垂直） -->
      <g style="transform-origin: 210px 265px; animation: tentacleSwayL 5.1s ease-in-out infinite alternate;">
        <path d="M210 265 C192 285, 178 320, 172 358 C170 378, 178 390, 190 385 C198 380, 204 360, 210 335 C215 310, 218 290, 218 278" fill="url(#tentacleGrad)" />
        <circle cx="178" cy="348" r="4" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="184" cy="368" r="3.5" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
      </g>

      <!-- 右后1：最外侧，向右下方展开 -->
      <g style="transform-origin: 295px 240px; animation: tentacleSwayR 5.2s ease-in-out infinite alternate;">
        <path d="M295 240 C330 255, 355 285, 365 320 C370 340, 360 355, 348 348 C338 342, 332 320, 325 295 C315 270, 305 252, 288 245" fill="url(#tentacleGrad)" />
        <circle cx="356" cy="332" r="4" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="348" cy="345" r="3.5" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
      </g>
      <!-- 右后2 -->
      <g style="transform-origin: 280px 250px; animation: tentacleSwayR 5.5s ease-in-out infinite alternate;">
        <path d="M280 250 C310 268, 332 300, 340 335 C344 355, 335 368, 324 362 C315 356, 308 335, 302 310 C294 285, 288 265, 275 258" fill="url(#tentacleGrad)" />
        <circle cx="332" cy="322" r="4" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="336" cy="340" r="3.5" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="328" cy="355" r="3" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
      </g>
      <!-- 右前1 -->
      <g style="transform-origin: 265px 258px; animation: tentacleSwayR 5.8s ease-in-out infinite alternate;">
        <path d="M265 258 C290 278, 308 312, 315 348 C318 368, 310 380, 298 375 C290 370, 284 350, 278 325 C272 300, 268 280, 260 268" fill="url(#tentacleGrad)" />
        <circle cx="308" cy="335" r="4" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="302" cy="355" r="3.5" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="294" cy="368" r="3" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
      </g>
      <!-- 右前2（中间偏右，接近垂直） -->
      <g style="transform-origin: 250px 265px; animation: tentacleSwayR 5.3s ease-in-out infinite alternate;">
        <path d="M250 265 C268 285, 282 320, 288 358 C290 378, 282 390, 270 385 C262 380, 256 360, 250 335 C245 310, 242 290, 242 278" fill="url(#tentacleGrad)" />
        <circle cx="282" cy="348" r="4" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
        <circle cx="276" cy="368" r="3.5" fill="white" opacity="0.6" stroke="#60A5FA" stroke-width="0.6" />
      </g>

      <!-- ===== 身体（扁圆微椭圆，压在触手上方） ===== -->
      <g style="transform-origin: 230px 175px; animation: bodyBreathe 5s ease-in-out infinite;">
        <!-- 主球体：扁圆 -->
        <ellipse cx="230" cy="175" rx="82" ry="68" fill="url(#bodyGrad)" stroke="#60A5FA" stroke-width="1" />

        <!-- 顶部高光（制造上半亮下半深） -->
        <ellipse cx="195" cy="138" rx="28" ry="18" fill="#93C5FD" opacity="0.5" transform="rotate(-25 195 138)" />
        <ellipse cx="218" cy="128" rx="10" ry="6" fill="#93C5FD" opacity="0.6" transform="rotate(-20 218 128)" />
        <!-- 右侧小高光 -->
        <circle cx="280" cy="152" r="3.5" fill="#93C5FD" opacity="0.4" />
        <circle cx="292" cy="168" r="2" fill="#93C5FD" opacity="0.3" />

        <!-- 正圆形淡粉色腮红，眼睛斜下方 -->
        <circle cx="168" cy="198" r="13" fill="#F9A8D4" opacity="0.55" />
        <circle cx="292" cy="198" r="13" fill="#F9A8D4" opacity="0.55" />

        <!-- 眼睛（正圆形，占脑袋宽度约45%，1个小高光） -->
        <circle cx="200" cy="172" r="22" fill="#ffffff" />
        <circle cx="260" cy="172" r="22" fill="#ffffff" />
        <!-- 瞳孔 -->
        <circle cx="203" cy="175" r="11" fill="#1E3A8A" />
        <circle cx="263" cy="175" r="11" fill="#1E3A8A" />
        <!-- 每个眼睛1个小高光 -->
        <circle cx="208" cy="170" r="4.5" fill="#ffffff" />
        <circle cx="268" cy="170" r="4.5" fill="#ffffff" />

        <!-- 微笑嘴（圆润弧线，线条略细） -->
        <path d="M 222 205 Q 230 213 238 205" stroke="#1E3A8A" stroke-width="1.8" fill="none" stroke-linecap="round" />
      </g>
    </svg>

    <!-- 上方小箭头指向章鱼 -->
    <div class="up-arrow">↑</div>

    <!-- 下方 DAG 虚线框链路 -->
    <div class="dag-container">
      <div class="dag-box">
        <!-- 起始节点 -->
        <div class="dag-node active">
          <div class="node-line"></div>
          <div class="node-block"></div>
        </div>
        <!-- 连接1 -->
        <div class="dag-connector">
          <div class="connector-line"></div>
          <svg class="connector-arrow" viewBox="0 0 8 6"><path d="M0 0 L7 3 L0 6 Z" fill="#93C5FD"/></svg>
          <div class="connector-dot"></div>
        </div>
        <!-- 中间节点 -->
        <div class="dag-node active">
          <div class="node-line"></div>
          <div class="node-line"></div>
          <div class="node-line"></div>
        </div>
        <!-- 连接2 -->
        <div class="dag-connector">
          <div class="connector-line"></div>
          <svg class="connector-arrow" viewBox="0 0 8 6"><path d="M0 0 L7 3 L0 6 Z" fill="#93C5FD"/></svg>
          <div class="connector-dot"></div>
        </div>
        <!-- 中间节点2 -->
        <div class="dag-node active">
          <div class="node-line short"></div>
          <div class="node-line"></div>
          <div class="node-line short"></div>
        </div>
        <!-- 连接3 -->
        <div class="dag-connector">
          <div class="connector-line"></div>
          <svg class="connector-arrow" viewBox="0 0 8 6"><path d="M0 0 L7 3 L0 6 Z" fill="#93C5FD"/></svg>
          <div class="connector-dot"></div>
        </div>
        <!-- 终点空白节点 -->
        <div class="dag-node inactive">
          <div class="node-line gray"></div>
          <div class="node-block gray"></div>
        </div>
      </div>
    </div>

    <!-- 底部文案 -->
    <p class="bottom-text">从左侧拖拽节点，搭建数据流任务链</p>
  </div>
</template>

<script setup>
// 静态展示，无复杂逻辑
</script>

<style scoped>
.octoever-empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: 40px 20px;
  background: #f8fafc;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
}

/* ===== 气泡 ===== */
.chat-bubble {
  position: relative;
  border: 1.5px solid #93C5FD;
  border-radius: 28px;
  padding: 14px 28px;
  background: #ffffff;
  font-size: 15px;
  color: #1E3A8A;
  max-width: 400px;
  text-align: center;
  margin-bottom: 24px;
  box-shadow: 0 2px 12px rgba(147, 197, 253, 0.2);
}

.bubble-text {
  font-weight: 500;
  line-height: 1.5;
}

.bubble-tail {
  position: absolute;
  left: 50%;
  top: 100%;
  transform: translateX(-50%);
  width: 0;
  height: 0;
  border: 8px solid transparent;
  border-top-color: #93C5FD;
}

/* ===== 章鱼 SVG ===== */
.octopus-svg {
  width: 360px;
  height: 320px;
  max-width: 100%;
  overflow: visible;
}

/* ===== 上方箭头 ===== */
.up-arrow {
  font-size: 16px;
  color: #93C5FD;
  margin: 4px 0 10px 0;
  line-height: 1;
}

/* ===== DAG 虚线框 ===== */
.dag-container {
  width: 100%;
  max-width: 520px;
  padding: 0 8px;
}

.dag-box {
  border: 2px dashed #CBD5E1;
  border-radius: 20px;
  padding: 24px 20px;
  background: #ffffff;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

/* 节点 */
.dag-node {
  width: 64px;
  height: 44px;
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  flex-shrink: 0;
}

.dag-node.active {
  background: #EFF6FF;
  border: 1.5px solid #93C5FD;
}

.dag-node.inactive {
  background: #F8FAFC;
  border: 1.5px solid #E2E8F0;
}

.node-line {
  width: 36px;
  height: 4px;
  background: #BFDBFE;
  border-radius: 2px;
}

.node-line.short {
  width: 28px;
}

.node-line.gray {
  background: #E2E8F0;
}

.node-block {
  width: 44px;
  height: 14px;
  background: #BFDBFE;
  border-radius: 3px;
}

.node-block.gray {
  background: #E2E8F0;
}

/* 连接器 */
.dag-connector {
  flex: 1;
  display: flex;
  align-items: center;
  gap: 3px;
  min-width: 30px;
}

.connector-line {
  flex: 1;
  height: 1.5px;
  background: #93C5FD;
}

.connector-arrow {
  width: 8px;
  height: 6px;
  flex-shrink: 0;
}

.connector-dot {
  width: 8px;
  height: 8px;
  border: 1.5px solid #93C5FD;
  border-radius: 50%;
  background: #fff;
  flex-shrink: 0;
}

/* 底部文案 */
.bottom-text {
  font-size: 14px;
  color: #94A3B8;
  margin-top: 16px;
  text-align: center;
}

/* 响应式 */
@media (max-width: 480px) {
  .octopus-svg {
    width: 300px;
    height: 270px;
  }

  .dag-box {
    padding: 16px 12px;
    gap: 4px;
  }

  .dag-node {
    width: 52px;
    height: 38px;
  }

  .node-line {
    width: 28px;
    height: 3px;
  }

  .node-line.short {
    width: 22px;
  }

  .node-block {
    width: 36px;
    height: 12px;
  }

  .chat-bubble {
    font-size: 14px;
    padding: 12px 20px;
  }
}
</style>