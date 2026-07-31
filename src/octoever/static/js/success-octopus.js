/* 成功状态八爪鱼动画组件 */

const SuccessOctopus = {
  emits: ['confirm'],
  template: `
<div class="so-wrap">
  <!-- 对话气泡 -->
  <div class="so-bubble" :key="currentLine">
    <div class="so-bubble-arrow"></div>
    <div class="so-bubble-arrow so-bubble-arrow-fill"></div>
    <div class="so-bubble-text">
      {{ displayText }}
      <span v-if="isTyping" class="so-cursor"></span>
    </div>
  </div>

  <!-- 八爪鱼容器 -->
  <div class="so-stage">
    <!-- 彩带 -->
    <div v-for="c in confetti" :key="'cf'+c.i"
         class="so-confetti"
         :style="{background:c.color,left:c.left+'px',top:c.top+'px',animationDelay:c.delay+'s'}">
    </div>

    <!-- 星星 -->
    <div class="so-star so-star-1">⭐</div>
    <div class="so-star so-star-2">✨</div>
    <div class="so-star so-star-3">🌟</div>

    <!-- 举手触手（传入 --r 给 waveUp 动画） -->
    <div v-for="t in armsUp" :key="'au'+t.i"
         class="so-arm-up"
         :style="{'--r':t.angle+'deg',height:t.height+'px',top:t.top+'px',left:t.left+'px',animationDelay:t.delay+'s'}">
    </div>

    <!-- 身体 -->
    <div class="so-body">
      <!-- 皇冠 -->
      <div class="so-crown">👑</div>

      <!-- 开心弯眼 -->
      <div class="so-eyes">
        <div class="so-eye so-eye-left">
          <div class="so-happy-eye"></div>
        </div>
        <div class="so-eye so-eye-right">
          <div class="so-happy-eye"></div>
        </div>
      </div>

      <!-- 腮红 -->
      <div class="so-cheek so-cheek-left"></div>
      <div class="so-cheek so-cheek-right"></div>

      <!-- 大笑嘴巴 -->
      <div class="so-mouth">
        <div class="so-tongue"></div>
      </div>
    </div>

    <!-- 下垂触手（传入 --r 给 sway 动画） -->
    <div v-for="t in armsDown" :key="'ad'+t.i"
         class="so-arm-down"
         :style="{'--r':t.angle+'deg',height:t.height+'px',top:t.top+'px',left:t.left+'px',animationDelay:t.delay+'s'}">
    </div>
  </div>

  <!-- 确认按钮 -->
  <button class="so-btn" @click="$emit('confirm')">
    🎉 太棒了，继续！
  </button>
</div>`,
  setup() {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "耶！任务完成！触手们可以休息啦！",
      "8 只触手同时举手欢呼！成功啦！",
      "本章鱼今天的工作 KPI 超额完成！",
      "完美！我的触手都要跳起舞来了 💃",
      "成功啦！奖励自己一条电子小鱼干！",
      "触手们表现优异，今晚加鸡腿！",
      "又搞定一单，离章鱼界 MVP 更近一步！",
      "耶！数据已经乖乖躺在目的地了",
    ];

    // 彩带
    const confetti = [
      { i:1, color:'#ff6b6b', left:20,  top:-20, delay:0   },
      { i:2, color:'#4ecdc4', left:60,  top:-30, delay:0.5 },
      { i:3, color:'#ffe66d', left:100, top:-15, delay:1   },
      { i:4, color:'#a8e6cf', left:140, top:-25, delay:1.5 },
      { i:5, color:'#ff8b94', left:50,  top:-40, delay:2   },
      { i:6, color:'#c7ceea', left:120, top:-35, delay:2.5 },
    ];

    // 举手触手
    const armsUp = [
      { i:1, angle:-50, height:50, top:20, left:45,  delay:0   },
      { i:2, angle:-25, height:55, top:15, left:65,  delay:0.2 },
      { i:3, angle:25,  height:55, top:15, left:115, delay:0.4 },
      { i:4, angle:50,  height:50, top:20, left:135, delay:0.6 },
    ];

    // 下垂触手
    const armsDown = [
      { i:1, angle:-20, height:40, top:120, left:55,  delay:0   },
      { i:2, angle:-5,  height:35, top:125, left:75,  delay:0.3 },
      { i:3, angle:5,   height:35, top:125, left:105, delay:0.6 },
      { i:4, angle:20,  height:40, top:120, left:125, delay:0.9 },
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

    return { confetti, armsUp, armsDown, currentLine, displayText, isTyping };
  }
};

if (typeof module !== 'undefined') module.exports = SuccessOctopus;
