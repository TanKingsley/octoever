/* 数据审校空状态八爪鱼动画组件 */

const ReviewOctopus = {
  props: {
    pendingCount: { type: Number, default: 0 }
  },
  template: `
<div class="ro-wrap">
  <!-- 对话气泡 -->
  <div class="ro-bubble" :key="currentLine">
    <div class="ro-bubble-arrow"></div>
    <div class="ro-bubble-arrow ro-bubble-arrow-fill"></div>
    <div class="ro-bubble-text">
      {{ displayText }}
      <span v-if="isTyping" class="ro-cursor"></span>
    </div>
  </div>

  <!-- 八爪鱼容器 -->
  <div class="ro-stage">
    <!-- 待审文件堆 -->
    <div class="ro-doc-stack">
      <div class="ro-doc ro-doc-1">
        <div class="ro-doc-lines">
          <div class="ro-doc-line"></div>
          <div class="ro-doc-line"></div>
          <div class="ro-doc-line ro-doc-line-short"></div>
        </div>
        <div class="ro-doc-stamp">待审</div>
      </div>
      <div class="ro-doc ro-doc-2">
        <div class="ro-doc-lines">
          <div class="ro-doc-line"></div>
          <div class="ro-doc-line"></div>
          <div class="ro-doc-line ro-doc-line-short"></div>
        </div>
        <div class="ro-doc-stamp">待审</div>
      </div>
      <div class="ro-doc ro-doc-3">
        <div class="ro-doc-lines">
          <div class="ro-doc-line"></div>
          <div class="ro-doc-line"></div>
          <div class="ro-doc-line ro-doc-line-short"></div>
        </div>
        <div class="ro-doc-stamp">待审</div>
      </div>
    </div>

    <!-- 放大镜 -->
    <div class="ro-magnifier">
      <div class="ro-mag-glass"></div>
      <div class="ro-mag-handle"></div>
      <div class="ro-mag-shine"></div>
    </div>

    <!-- 印章 -->
    <div class="ro-stamp" :class="{'ro-stamp-anim':isStamping}">
      <div class="ro-stamp-face">审</div>
      <div class="ro-stamp-ink" v-if="isStamping"></div>
    </div>

    <!-- 对勾 -->
    <div class="ro-check" v-if="showCheck">✓</div>

    <!-- 审核触手（传入 --r 给 reviewWave 动画） -->
    <div v-for="t in reviewArms" :key="'ra'+t.i"
         class="ro-arm-review"
         :style="{'--r':t.angle+'deg',height:t.height+'px',top:t.top+'px',left:t.left+'px',animationDelay:t.delay+'s'}">
    </div>

    <!-- 身体 -->
    <div class="ro-body">
      <!-- 法官帽 -->
      <div class="ro-hat">
        <div class="ro-hat-top"></div>
        <div class="ro-hat-brim"></div>
        <div class="ro-hat-badge">⚖️</div>
      </div>

      <!-- 眼睛（专注） -->
      <div class="ro-eyes">
        <div class="ro-eye ro-eye-left">
          <div class="ro-pupil"></div>
          <div class="ro-eye-shine"></div>
        </div>
        <div class="ro-eye ro-eye-right">
          <div class="ro-pupil"></div>
          <div class="ro-eye-shine"></div>
        </div>
      </div>

      <!-- 眉毛 -->
      <div class="ro-eyebrow ro-eyebrow-left"></div>
      <div class="ro-eyebrow ro-eyebrow-right"></div>

      <!-- 腮红 -->
      <div class="ro-cheek ro-cheek-left"></div>
      <div class="ro-cheek ro-cheek-right"></div>

      <!-- 嘴巴 -->
      <div class="ro-mouth"></div>
    </div>

    <!-- 下垂触手（传入 --r 给 roTentacleWave 动画） -->
    <div v-for="t in downArms" :key="'da'+t.i"
         class="ro-arm-down"
         :style="{'--r':t.angle+'deg',height:t.height+'px',top:t.top+'px',left:t.left+'px',animationDelay:t.delay+'s'}">
    </div>
  </div>

  <!-- 底部提示 -->
  <div class="ro-hint">
    <span class="ro-hint-arrow">👈</span>{{ hintText }}
  </div>

  <!-- 待审计数 -->
  <div class="ro-count" v-if="pendingCount > 0">
    <span class="ro-count-badge">{{ pendingCount }}</span>
    <span class="ro-count-text">项待审核</span>
  </div>
</div>`,
  setup() {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "本章鱼法官已就位，请提交待审案件",
      "8 只触手同时审核，效率翻倍",
      "左边有案件需要本章鱼过目",
      "我的放大镜已经擦亮了，就等你的文件",
      "审核员章鱼上线，请左侧提交材料",
      "待审文件堆积如山，我的触手已经饥渴难耐",
      "点击左侧，让本章鱼行使审判权",
      "我的印章已经蘸好墨水了",
      "8 只眼睛同时审阅，错漏无处遁形",
      "本章鱼的审核标准：严格但公平",
      "待审队列不为空，章鱼不休息",
      "提交文件，领取章鱼认证章",
      "我的触手正在热身，准备审核",
      "审核中...开玩笑的，还没开始，快提交",
      "章鱼法庭开庭了，请原告提交证据",
    ];

    const hintLines = [
      "点击左侧待审项开始审核",
      "← 左边有案件等你过目",
      "选个案件，让我盖上审核章",
      "左边点一下，右边马上审",
      "待审文件已就绪，请开始",
    ];

    // 4 条审核触手 + 4 条下垂触手
    const reviewArms = [
      { i:1, angle:-50, height:45, top:100, left:55,  delay:0   },
      { i:2, angle:-30, height:40, top:108, left:80,  delay:0.3 },
      { i:3, angle:30,  height:40, top:108, left:170, delay:0.6 },
      { i:4, angle:50,  height:45, top:100, left:195, delay:0.9 },
    ];

    const downArms = [
      { i:1, angle:-25, height:52, top:140, left:60,  delay:0   },
      { i:2, angle:-10, height:45, top:148, left:90,  delay:0.3 },
      { i:3, angle:10,  height:45, top:148, left:160, delay:0.6 },
      { i:4, angle:25,  height:52, top:140, left:190, delay:0.9 },
    ];

    const currentLine = ref(0);
    const currentHint = ref(0);
    const displayText = ref('');
    const hintText = ref(hintLines[0]);
    const isTyping = ref(true);
    const isStamping = ref(false);
    const showCheck = ref(false);

    let typeTimer = null;
    let lineTimer = null;

    function typeLine() {
      const line = lines[currentLine.value];
      let charIdx = 0;
      displayText.value = '';
      isTyping.value = true;

      // 随机触发盖章动画
      isStamping.value = Math.random() > 0.6;
      showCheck.value = false;

      function typeChar() {
        if (charIdx < line.length) {
          displayText.value = line.substring(0, charIdx + 1);
          charIdx++;
          typeTimer = setTimeout(typeChar, 30 + Math.random() * 40);
        } else {
          isTyping.value = false;
          if (isStamping.value) {
            showCheck.value = true;
            setTimeout(function () { showCheck.value = false; }, 1500);
          }
          lineTimer = setTimeout(function () {
            currentLine.value = (currentLine.value + 1) % lines.length;
            currentHint.value = (currentHint.value + 1) % hintLines.length;
            hintText.value = hintLines[currentHint.value];
            typeLine();
          }, 3000);
        }
      }
      typeChar();
    }

    onMounted(function () { typeLine(); });
    onUnmounted(function () {
      clearTimeout(typeTimer);
      clearTimeout(lineTimer);
    });

    return {
      currentLine, currentHint, displayText, hintText,
      isTyping, isStamping, showCheck,
      reviewArms, downArms
    };
  }
};

if (typeof module !== 'undefined') module.exports = ReviewOctopus;
