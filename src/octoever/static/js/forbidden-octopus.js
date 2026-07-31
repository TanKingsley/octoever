/* 权限不足八爪鱼动画组件 */

const ForbiddenOctopus = {
  props: {
    currentRole: { type: String, default: '访客' },
    requiredRole: { type: String, default: '管理员' }
  },
  emits: ['apply', 'goBack'],
  template: `
<div class="fo-wrap">
  <!-- 对话气泡 -->
  <div class="fo-bubble" :key="currentLine">
    <div class="fo-bubble-arrow"></div>
    <div class="fo-bubble-arrow fo-bubble-arrow-fill"></div>
    <div class="fo-bubble-text">
      {{ displayText }}
      <span v-if="isTyping" class="fo-cursor"></span>
    </div>
  </div>

  <!-- 八爪鱼容器 -->
  <div class="fo-stage">
    <!-- 禁止符号 -->
    <div class="fo-sign">
      <div class="fo-sign-circle"></div>
      <div class="fo-sign-line"></div>
    </div>

    <!-- 锁 -->
    <div class="fo-lock">
      <div class="fo-lock-body"></div>
      <div class="fo-lock-shackle"></div>
      <div class="fo-lock-keyhole"></div>
    </div>

    <!-- 被挡住的触手 -->
    <div v-for="t in blockedArms" :key="'ba'+t.i"
         class="fo-arm-blocked"
         :style="{'--r':t.angle+'deg',height:t.height+'px',top:t.top+'px',left:t.left+'px',animationDelay:t.delay+'s'}">
    </div>

    <!-- 身体 -->
    <div class="fo-body">
      <!-- 保安帽 -->
      <div class="fo-cap">
        <div class="fo-cap-badge">🛡️</div>
      </div>

      <!-- 严肃眼睛 -->
      <div class="fo-eyes">
        <div class="fo-eye fo-eye-left">
          <div class="fo-pupil"></div>
          <div class="fo-eye-shine"></div>
        </div>
        <div class="fo-eye fo-eye-right">
          <div class="fo-pupil"></div>
          <div class="fo-eye-shine"></div>
        </div>
      </div>

      <!-- 严肃眉毛 -->
      <div class="fo-eyebrow fo-eyebrow-left"></div>
      <div class="fo-eyebrow fo-eyebrow-right"></div>

      <!-- 腮红 -->
      <div class="fo-cheek fo-cheek-left"></div>
      <div class="fo-cheek fo-cheek-right"></div>

      <!-- 严肃嘴巴 -->
      <div class="fo-mouth"></div>
    </div>

    <!-- 站岗触手（静态） -->
    <div v-for="t in guardArms" :key="'ga'+t.i"
         class="fo-arm-guard"
         :style="{transform:'rotate('+t.angle+'deg)',height:t.height+'px',top:t.top+'px',left:t.left+'px'}">
    </div>
  </div>

  <!-- 权限信息 -->
  <div class="fo-info">
    <div class="fo-info-line">
      当前身份: <span class="fo-role-tag">{{ currentRole }}</span>
    </div>
    <div class="fo-info-line">
      需要身份: <span class="fo-role-tag fo-role-required">{{ requiredRole }}</span>
    </div>
  </div>

  <!-- 操作按钮 -->
  <div class="fo-actions">
    <button class="fo-btn-apply" @click="$emit('apply')">
      📝 申请权限
    </button>
    <button class="fo-btn-back" @click="$emit('goBack')">
      ← 返回
    </button>
  </div>
</div>`,
  setup() {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "站住！此路不通，你的触手权限不够",
      "本章鱼是这里的保安，没权限不让过",
      "8 只触手同时拦住你，这面子够大吧",
      "你的身份是访客，但这里需要 VIP 触手",
      "权限不足，但章鱼很足，有 8 只",
      "此区域需要管理员触手，你的触手太普通了",
      "本章鱼只认权限不认人，除非你给我小鱼干",
      "想进去？先升级你的触手等级",
      "这里是禁区，我的触手 24 小时站岗",
      "权限不够可以申，但别硬闯，我触手多",
      "当前角色：路人甲，需要角色：大佬",
      "我的触手说：你可以申请，但我不保证通过",
    ];

    const blockedArms = [
      { i:1, angle:-60, height:30, top:90, left:35, delay:0   },
      { i:2, angle:-45, height:25, top:95, left:45, delay:0.3 },
    ];

    const guardArms = [
      { i:1, angle:-30, height:45, top:110, left:50  },
      { i:2, angle:-10, height:40, top:115, left:68  },
      { i:3, angle:10,  height:40, top:115, left:112 },
      { i:4, angle:30,  height:45, top:110, left:130 },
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

    return { blockedArms, guardArms, currentLine, displayText, isTyping };
  }
};

if (typeof module !== 'undefined') module.exports = ForbiddenOctopus;
