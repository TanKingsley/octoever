/* 网络断开八爪鱼动画组件 */

const OfflineOctopus = {
  props: {
    lastOnline: { type: String, default: '刚刚' }
  },
  emits: ['retry'],
  template: `
<div class="oo-wrap">
  <!-- 对话气泡 -->
  <div class="oo-bubble" :key="currentLine">
    <div class="oo-bubble-arrow"></div>
    <div class="oo-bubble-arrow oo-bubble-arrow-fill"></div>
    <div class="oo-bubble-text">
      {{ displayText }}
      <span v-if="isTyping" class="oo-cursor"></span>
    </div>
  </div>

  <!-- 八爪鱼容器 -->
  <div class="oo-stage">
    <!-- 断开的网线 - 左 -->
    <div class="oo-cable oo-cable-left">
      <div class="oo-cable-line"></div>
      <div class="oo-cable-connector"></div>
      <div class="oo-spark oo-spark-1">✦</div>
      <div class="oo-spark oo-spark-2">✦</div>
    </div>
    <!-- 断开的网线 - 右 -->
    <div class="oo-cable oo-cable-right">
      <div class="oo-cable-line"></div>
      <div class="oo-cable-connector"></div>
    </div>

    <!-- WiFi 断开 -->
    <div class="oo-wifi">
      <div class="oo-wifi-arc oo-wifi-a1"></div>
      <div class="oo-wifi-arc oo-wifi-a2"></div>
      <div class="oo-wifi-arc oo-wifi-a3"></div>
      <div class="oo-wifi-x">✕</div>
    </div>

    <!-- 身体 -->
    <div class="oo-body">
      <!-- 睡帽 -->
      <div class="oo-cap">
        <div class="oo-cap-pom"></div>
      </div>

      <!-- 晕眩螺旋眼 -->
      <div class="oo-eyes">
        <div class="oo-eye oo-eye-left">
          <div class="oo-spiral"></div>
        </div>
        <div class="oo-eye oo-eye-right">
          <div class="oo-spiral"></div>
        </div>
      </div>

      <!-- 腮红 -->
      <div class="oo-cheek oo-cheek-left"></div>
      <div class="oo-cheek oo-cheek-right"></div>

      <!-- 嘴巴 + Zzz -->
      <div class="oo-mouth">
        <div class="oo-zzz">Z</div>
      </div>
    </div>

    <!-- 耷拉触手（静态） -->
    <div v-for="t in limpArms" :key="'lm'+t.i"
         class="oo-arm-limp"
         :style="{transform:'rotate('+t.angle+'deg)',height:t.height+'px',top:t.top+'px',left:t.left+'px'}">
    </div>
  </div>

  <!-- 网络状态 -->
  <div class="oo-status">
    <div class="oo-status-icon">📡</div>
    <div class="oo-status-text">网络连接已断开</div>
    <div class="oo-status-sub">最后在线: {{ lastOnline }}</div>
  </div>

  <!-- 重试按钮 -->
  <button class="oo-btn-retry" @click="$emit('retry')">
    🔄 重新连接
  </button>
</div>`,
  setup() {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "网线被我的触手扯断了...",
      "8 只触手同时掉线，这网彻底废了",
      "服务器说它也困了，想休息一下",
      "本章鱼正在尝试用触手重新拨号",
      "网络已断开，但章鱼的灵魂还在线",
      "我的触手够不到路由器，帮帮我",
      "WiFi 信号: 0 格，章鱼心情: 0 分",
      "断网了，但我的触手还在空中挥舞",
      "服务器拒绝连接，可能也在午睡",
      "本章鱼正在用触手修网线，稍等",
      "网络断开，建议检查触手是否插紧",
      "8 核触手处理器无法连接 0 核网络",
      "网线断了，但我们的友谊没断",
      "正在尝试用心灵感应连接服务器...",
      "断网了，章鱼开始思考人生意义",
    ];

    const limpArms = [
      { i:1, angle:-60, height:40, top:110, left:50  },
      { i:2, angle:-40, height:35, top:115, left:62  },
      { i:3, angle:-20, height:30, top:118, left:75  },
      { i:4, angle:-5,  height:28, top:120, left:88  },
      { i:5, angle:5,   height:28, top:120, left:102 },
      { i:6, angle:20,  height:30, top:118, left:115 },
      { i:7, angle:40,  height:35, top:115, left:128 },
      { i:8, angle:60,  height:40, top:110, left:140 },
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
          typeTimer = setTimeout(typeChar, 30 + Math.random() * 40);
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

    return { limpArms, currentLine, displayText, isTyping };
  }
};

if (typeof module !== 'undefined') module.exports = OfflineOctopus;
