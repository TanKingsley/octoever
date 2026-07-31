/* 搜索无结果八爪鱼动画组件 */

const EmptySearchOctopus = {
  props: {
    keyword: { type: String, default: '' },
    suggestions: { type: Array, default: () => ['深度学习', '自然语言处理', '计算机视觉'] }
  },
  emits: ['search'],
  template: `
<div class="es-wrap">
  <!-- 对话气泡 -->
  <div class="es-bubble" :key="currentLine">
    <div class="es-bubble-arrow"></div>
    <div class="es-bubble-arrow es-bubble-arrow-fill"></div>
    <div class="es-bubble-text">
      {{ displayText }}
      <span v-if="isTyping" class="es-cursor"></span>
    </div>
  </div>

  <!-- 八爪鱼容器 -->
  <div class="es-stage">
    <!-- 放大镜 -->
    <div class="es-magnifier">
      <div class="es-magnifier-glass"></div>
      <div class="es-magnifier-handle"></div>
    </div>

    <!-- 问号 -->
    <div class="es-question">?</div>

    <!-- 拿放大镜的触手 -->
    <div v-for="t in holdArms" :key="'ha'+t.i"
         class="es-arm-hold"
         :style="{'--r':t.angle+'deg',height:t.height+'px',top:t.top+'px',left:t.left+'px',animationDelay:t.delay+'s'}">
    </div>

    <!-- 身体 -->
    <div class="es-body">
      <!-- 侦探帽 -->
      <div class="es-hat">
        <div class="es-hat-top"></div>
        <div class="es-hat-brim"></div>
      </div>

      <!-- 眯眼搜索 -->
      <div class="es-eyes">
        <div class="es-eye es-eye-left">
          <div class="es-squint"></div>
        </div>
        <div class="es-eye es-eye-right">
          <div class="es-squint"></div>
        </div>
      </div>

      <!-- 腮红 -->
      <div class="es-cheek es-cheek-left"></div>
      <div class="es-cheek es-cheek-right"></div>

      <!-- 困惑嘴巴 -->
      <div class="es-mouth"></div>
    </div>

    <!-- 下垂触手 -->
    <div v-for="t in downArms" :key="'da'+t.i"
         class="es-arm-down"
         :style="{'--r':t.angle+'deg',height:t.height+'px',top:t.top+'px',left:t.left+'px',animationDelay:t.delay+'s'}">
    </div>
  </div>

  <!-- 搜索提示 -->
  <div class="es-hint">
    <span class="es-keyword">"{{ keyword }}"</span> 没有搜到任何结果
  </div>
  <div class="es-suggestions">
    <span class="es-tag" v-for="tag in suggestions" :key="tag" @click="$emit('search', tag)">
      {{ tag }}
    </span>
  </div>
</div>`,
  setup() {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "放大镜都找遍了，啥也没发现...",
      "本章鱼的 8 只眼睛同时搜索，结果 0 条",
      "是不是关键词打错了？我的触手不会拼写检查",
      "搜索范围已覆盖整个数据库，除了这一页",
      "0 条结果，但我的触手还在努力翻页",
      "也许换个关键词？我的触手打字很慢",
      "本章鱼侦探出动，但线索断了",
      "大海捞针至少还有针，你这是捞空气",
      "搜索完成，耗时 0.01 秒，结果 0 条，效率很高",
      "我的数据库说：不认识这个词",
      "试试用拼音？我的触手支持模糊搜索",
      "结果为空，但章鱼不为空，还有我陪着你",
    ];

    const holdArms = [
      { i:1, angle:60, height:40, top:80, left:130, delay:0   },
      { i:2, angle:75, height:35, top:85, left:140, delay:0.3 },
    ];

    const downArms = [
      { i:1, angle:-35, height:45, top:110, left:45,  delay:0   },
      { i:2, angle:-15, height:40, top:115, left:62,  delay:0.3 },
      { i:3, angle:15,  height:40, top:115, left:108, delay:0.6 },
      { i:4, angle:35,  height:45, top:110, left:125, delay:0.9 },
      { i:5, angle:-5,  height:35, top:105, left:78,  delay:1.2 },
      { i:6, angle:5,   height:35, top:105, left:92,  delay:1.5 },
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

    return { holdArms, downArms, currentLine, displayText, isTyping };
  }
};

if (typeof module !== 'undefined') module.exports = EmptySearchOctopus;
