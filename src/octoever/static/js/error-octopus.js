/* 错误状态八爪鱼动画组件 */

const ErrorOctopus = {
  props: {
    errorCode: { type: String, default: '' }
  },
  emits: ['retry', 'goHome'],
  template: `
<div class="eo-wrap">
  <!-- 对话气泡 -->
  <div class="eo-bubble" :key="currentLine">
    <div class="eo-bubble-arrow"></div>
    <div class="eo-bubble-arrow eo-bubble-arrow-fill"></div>
    <div class="eo-bubble-text">
      {{ displayText }}
      <span v-if="isTyping" class="eo-cursor"></span>
    </div>
  </div>

  <!-- 八爪鱼容器 -->
  <div class="eo-stage">
    <!-- 错误符号 -->
    <div class="eo-err-x eo-err-x1">❌</div>
    <div class="eo-err-x eo-err-x2">💥</div>
    <div class="eo-err-x eo-err-x3">⚠️</div>

    <!-- 烟雾 -->
    <div class="eo-smoke eo-smoke-1"></div>
    <div class="eo-smoke eo-smoke-2"></div>

    <!-- 瘫软触手 -->
    <div v-for="t in limpTentacles" :key="'lt'+t.i"
         class="eo-tentacle-limp"
         :style="{transform:'rotate('+t.angle+'deg)',top:t.top+'px',left:t.left+'px'}">
    </div>

    <!-- 身体（倒地） -->
    <div class="eo-body">
      <!-- 绷带 -->
      <div class="eo-bandage eo-bandage-1"></div>
      <div class="eo-bandage eo-bandage-2"></div>

      <!-- 叉叉眼 -->
      <div class="eo-eyes">
        <div class="eo-eye eo-eye-left">
          <div class="eo-x-eye">✕</div>
        </div>
        <div class="eo-eye eo-eye-right">
          <div class="eo-x-eye">✕</div>
        </div>
      </div>

      <!-- 痛苦嘴巴 -->
      <div class="eo-mouth"></div>

      <!-- 汗珠 -->
      <div class="eo-sweat">💧</div>
    </div>
  </div>

  <!-- 错误代码 -->
  <div class="eo-error-code" v-if="errorCode">
    错误代码: {{ errorCode }}
  </div>

  <!-- 操作按钮 -->
  <div class="eo-actions">
    <button class="eo-btn-retry" @click="$emit('retry')">
      🔄 再试一次
    </button>
    <button class="eo-btn-home" @click="$emit('goHome')">
      🏠 返回首页
    </button>
  </div>
</div>`,
  setup(props) {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "啊...本章鱼阵亡了...",
      "8 只触手同时抽筋，系统崩溃了",
      "错误来得太突然，触手都没来得及躲",
      "本章鱼需要重启一下，麻烦稍等",
      "系统挂了，但我的触手还在挣扎",
      "这不是 bug，这是章鱼特性...好吧是 bug",
      "触手打结了，需要人工解一下",
      "服务器说它也累了，想休息一下",
      "本章鱼的 CPU（触手）过热了",
      "错误代码：OCTOPUS_PANIC_8_TENTACLES",
      "别慌，8 只触手还有 7 只在工作",
      "点击 retry，给章鱼一次重生的机会",
      "失败是成功之母，本章鱼有很多妈妈",
      "触手一滑，数据全洒了...",
      "当前状态：🐙💀（章鱼倒地）",
    ];

    // 8 条瘫软触手
    const limpTentacles = [
      { i:1, angle:-70, top:110, left:40  },
      { i:2, angle:-50, top:115, left:55  },
      { i:3, angle:-30, top:120, left:70  },
      { i:4, angle:-10, top:122, left:85  },
      { i:5, angle:10,  top:122, left:105 },
      { i:6, angle:30,  top:120, left:120 },
      { i:7, angle:50,  top:115, left:135 },
      { i:8, angle:70,  top:110, left:150 },
    ];

    const currentLine = ref(0);
    const displayText = ref('');
    const isTyping = ref(true);

    let typeTimer = null;
    let lineTimer = null;

    function typeLine() {
      const line = lines[currentLine.value];
      let charIdx = 0;
      displayText.value = '';
      isTyping.value = true;

      function typeChar() {
        if (charIdx < line.length) {
          displayText.value = line.substring(0, charIdx + 1);
          charIdx++;
          typeTimer = setTimeout(typeChar, 35 + Math.random() * 50);
        } else {
          isTyping.value = false;
          lineTimer = setTimeout(() => {
            currentLine.value = (currentLine.value + 1) % lines.length;
            typeLine();
          }, 3000);
        }
      }
      typeChar();
    }

    onMounted(() => typeLine());
    onUnmounted(() => {
      clearTimeout(typeTimer);
      clearTimeout(lineTimer);
    });

    return { limpTentacles, currentLine, displayText, isTyping };
  }
};

if (typeof module !== 'undefined') module.exports = ErrorOctopus;
