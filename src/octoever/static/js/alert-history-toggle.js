/* 告警历史面板折叠/展开按钮组件 */

const AlertHistoryToggle = {
  template: `
<div class="alert-octopus-empty" @click="$emit('toggle')" style="cursor:pointer;">
  <!-- 对话气泡 -->
  <div class="speech-bubble" :key="currentLine">
    <div class="bubble-text">
      {{ displayText }}
      <span v-if="isTyping" class="cursor"></span>
    </div>
  </div>

  <!-- 告警八爪鱼 -->
  <div class="octopus-container">
    <div class="tentacles-back">
      <div v-for="i in 4" :key="'tb'+i" :class="'tentacle-back tb'+i"></div>
    </div>
    <div class="octopus-body" :class="{ alarm: isAlarm }">
      <div class="siren"><div class="siren-light" :class="{ flash: isFlashing }"></div><div class="siren-base"></div></div>
      <div class="eyes">
        <div class="eye left" :class="{ blink: isBlinking }"><div class="eyebrow left" :class="{ angry: isAlarm }"></div><div class="pupil"></div><div class="eye-shine"></div></div>
        <div class="eye right" :class="{ blink: isBlinking }"><div class="eyebrow right" :class="{ angry: isAlarm }"></div><div class="pupil"></div><div class="eye-shine"></div></div>
      </div>
      <div class="cheek left" :class="{ red: isAlarm }"></div>
      <div class="cheek right" :class="{ red: isAlarm }"></div>
      <div class="mouth" :class="mouthClass"></div>
      <div v-if="isAlarm" class="sweat left">💧</div>
      <div v-if="isAlarm" class="sweat right">💧</div>
    </div>
    <div class="tentacles-front">
      <div v-for="i in 4" :key="'tf'+i" :class="'tentacle-front tf'+i"></div>
    </div>
    <div v-if="isAlarm" class="alarm-ring ring1"></div>
    <div v-if="isAlarm" class="alarm-ring ring2"></div>
  </div>

  <div class="hint"><span class="hint-arrow">👈</span>{{ hintText }}</div>
</div>`,
  emits: ['toggle'],
  setup() {
    const { ref, computed, onMounted, onUnmounted } = Vue;

    const lines = [
      "警报！警报！左边还没有配置任何规则！",
      "我的 8 只触手都在发抖，因为一条规则都没有...",
      "再不加规则，我就要自己写一条告警自己了 🚨",
      "本章鱼已开启 panic 模式，请立即配置规则",
      "0 条规则 = 100% 焦虑，这是章鱼算出来的",
      "左边空空如也，右边空空如也，心里也空空如也",
      "触手一伸——啥也没抓到，规则呢？",
      "我的 KPI 是监控 100 个任务，现在监控 0 个",
      "再不配置规则，我就要给老板发告警邮件了",
      "当前系统安全指数：🐙（就是我自己，啥也没干）",
      "左边点一下，右边就不 panic",
      "本章鱼已经准备好接收告警了，你倒是发啊",
      "规则为 0，心情为负，触手打结",
      "我数了 8 遍，确实是 0 条规则，没数错",
      "配置规则送触手按摩，不配置规则触手敲你",
    ];
    const hintLines = [
      "点左边新建规则，让本章鱼有活干",
      "← 往这边看，新建规则",
      "没有规则 = 没有监控 = 章鱼失业",
      "加个规则吧，我的触手已经饥渴难耐了",
      "左边点一下，右边就不 panic",
    ];

    const currentLineIndex = ref(0);
    const currentHintIndex = ref(0);
    const displayText = ref('');
    const isTyping = ref(true);
    const isBlinking = ref(false);
    const isAlarm = ref(false);
    const isFlashing = ref(false);

    const currentLine = computed(() => lines[currentLineIndex.value]);
    const hintText = computed(() => hintLines[currentHintIndex.value]);
    const mouthClass = computed(() => {
      if (isAlarm.value) return 'panic';
      const moods = ['worried', 'sad', 'o-shape', 'flat'];
      return moods[currentLineIndex.value % moods.length];
    });

    let typeTimer = null;
    let lineTimer = null;
    let blinkTimer = null;
    let flashTimer = null;

    function typeLine() {
      const line = currentLine.value;
      let charIndex = 0;
      displayText.value = '';
      isTyping.value = true;
      isAlarm.value = currentLineIndex.value % 3 === 0;
      function typeChar() {
        if (charIndex < line.length) {
          displayText.value = line.substring(0, charIndex + 1);
          charIndex++;
          typeTimer = setTimeout(typeChar, 25 + Math.random() * 40);
        } else {
          isTyping.value = false;
          lineTimer = setTimeout(() => {
            currentLineIndex.value = (currentLineIndex.value + 1) % lines.length;
            currentHintIndex.value = (currentHintIndex.value + 1) % hintLines.length;
            typeLine();
          }, 3000);
        }
      }
      typeChar();
    }

    function randomBlink() {
      isBlinking.value = true;
      setTimeout(() => { isBlinking.value = false; }, 150);
      blinkTimer = setTimeout(randomBlink, 1500 + Math.random() * 3000);
    }

    function flashSiren() {
      isFlashing.value = !isFlashing.value;
      flashTimer = setTimeout(flashSiren, 600);
    }

    onMounted(() => { typeLine(); randomBlink(); flashSiren(); });
    onUnmounted(() => { clearTimeout(typeTimer); clearTimeout(lineTimer); clearTimeout(blinkTimer); clearTimeout(flashTimer); });

    return { currentLine, hintText, displayText, isTyping, isBlinking, isAlarm, isFlashing, mouthClass };
  }
};

if (typeof module !== 'undefined') module.exports = AlertHistoryToggle;
