/* 加载状态八爪鱼动画组件 */

const LoadingOctopus = {
  template: `
<div class="lo-wrap">
  <!-- 对话气泡 -->
  <div class="lo-bubble" :key="currentLine">
    <div class="lo-bubble-arrow"></div>
    <div class="lo-bubble-arrow lo-bubble-arrow-fill"></div>
    <div class="lo-bubble-text">
      {{ displayText }}
      <span v-if="isTyping" class="lo-cursor"></span>
    </div>
  </div>

  <!-- 八爪鱼容器 -->
  <div class="lo-octopus-stage">
    <!-- 加载圆环 -->
    <div class="lo-ring-wrap">
      <div class="lo-ring lo-ring-1"></div>
      <div class="lo-ring lo-ring-2"></div>
    </div>

    <!-- 8 条旋转触手 -->
    <div v-for="t in tentacles" :key="'lt'+t.i"
         class="lo-tentacle"
         :style="{'--r':t.angle+'deg',animationDelay:t.delay+'s'}">
    </div>

    <!-- 身体 -->
    <div class="lo-body">
      <!-- 护目镜 -->
      <div class="lo-goggles">
        <div class="lo-goggle lo-goggle-left">
          <div class="lo-goggle-lens"></div>
        </div>
        <div class="lo-goggle lo-goggle-right">
          <div class="lo-goggle-lens"></div>
        </div>
        <div class="lo-goggle-strap"></div>
      </div>

      <!-- 螺旋眼（转晕效果） -->
      <div class="lo-eyes">
        <div class="lo-eye lo-eye-left">
          <div class="lo-spiral"></div>
        </div>
        <div class="lo-eye lo-eye-right">
          <div class="lo-spiral"></div>
        </div>
      </div>

      <!-- 嘴巴 -->
      <div class="lo-mouth"></div>
    </div>
  </div>

  <!-- 进度条 -->
  <div class="lo-progress-bar">
    <div class="lo-progress-fill" :style="{width:progress+'%'}"></div>
  </div>
  <div class="lo-progress-text">{{ progress }}%</div>
</div>`,
  setup() {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "触手正在全速运转中...",
      "8 核触手并行计算，稍等片刻",
      "本章鱼正在和服务器握手...",
      "加载中...我的触手都要打结了",
      "数据正在顺着触手爬上来...",
      "别急，8 只触手同时在干活呢",
      "正在用触手编织数据...",
      "快了快了，第 7 只触手已经回来了",
    ];

    // 8 条触手的角度与动画延迟
    const tentacles = Array.from({ length: 8 }, (_, i) => ({
      i: i + 1,
      angle: i * 45,
      delay: (i * 0.25).toFixed(2),
    }));

    const currentLine = ref(0);
    const displayText = ref('');
    const isTyping = ref(true);
    const progress = ref(0);

    let typeTimer = null;
    let lineTimer = null;
    let progressTimer = null;

    function typeLine() {
      const line = lines[currentLine.value];
      let charIdx = 0;
      displayText.value = '';
      isTyping.value = true;

      function typeChar() {
        if (charIdx < line.length) {
          displayText.value = line.substring(0, charIdx + 1);
          charIdx++;
          typeTimer = setTimeout(typeChar, 30 + Math.random() * 40);
        } else {
          isTyping.value = false;
          lineTimer = setTimeout(() => {
            currentLine.value = (currentLine.value + 1) % lines.length;
            typeLine();
          }, 2000);
        }
      }
      typeChar();
    }

    function animateProgress() {
      progressTimer = setInterval(() => {
        progress.value = Math.min(progress.value + Math.random() * 15, 100);
        if (progress.value >= 100) {
          clearInterval(progressTimer);
        }
      }, 800);
    }

    onMounted(() => {
      typeLine();
      animateProgress();
    });

    onUnmounted(() => {
      clearTimeout(typeTimer);
      clearTimeout(lineTimer);
      clearInterval(progressTimer);
    });

    return { tentacles, currentLine, displayText, isTyping, progress };
  }
};

if (typeof module !== 'undefined') module.exports = LoadingOctopus;
