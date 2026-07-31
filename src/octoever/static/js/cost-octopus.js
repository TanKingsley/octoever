/* 成本管理空状态八爪鱼动画组件 */

const CostOctopus = {
  template: `
<div style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:360px;padding:20px;">
  <div class="octo-bubble-pop" :key="currentLine" style="position:relative;background:var(--c-surface);border:2px solid var(--c-border-light);border-radius:20px;padding:14px 20px;max-width:340px;margin-bottom:24px;box-shadow:0 4px 20px rgba(0,0,0,.06);text-align:center;">
    <div style="position:absolute;bottom:-12px;left:50%;transform:translateX(-50%);width:0;height:0;border-left:12px solid transparent;border-right:12px solid transparent;border-top:12px solid var(--c-border-light);"></div>
    <div style="position:absolute;bottom:-9px;left:50%;transform:translateX(-50%);width:0;height:0;border-left:12px solid transparent;border-right:12px solid transparent;border-top:12px solid var(--c-surface);"></div>
    <div style="font-size:14px;color:var(--c-text);line-height:1.6;">{{displayText}}<span v-if="isTyping" class="octo-cursor-blink"></span></div>
  </div>
  <div style="position:relative;width:200px;height:200px;margin:8px 0;">
    <div class="octo-body" :class="{wiggle:isWiggling}" style="position:absolute;top:35px;left:50px;width:100px;height:88px;background:#5B7CF7;border-radius:50% 50% 48% 48%;z-index:2;">
      <div style="position:absolute;top:26px;left:0;right:0;display:flex;justify-content:center;gap:20px;">
        <div :class="isBlinking?'octo-eye-blink':''" style="width:24px;height:28px;background:#fff;border-radius:50%;position:relative;overflow:hidden;border:2.5px solid #2d3a8c;"><div style="position:absolute;width:13px;height:14px;background:#1a1a2e;border-radius:50%;top:5px;left:3px;transition:transform .3s;" :style="{transform:'translate('+pupilX+'px,'+pupilY+'px)'}"></div><div style="position:absolute;width:6px;height:6px;background:#fff;border-radius:50%;top:4px;right:4px;"></div></div>
        <div :class="isBlinking?'octo-eye-blink':''" style="width:24px;height:28px;background:#fff;border-radius:50%;position:relative;overflow:hidden;border:2.5px solid #2d3a8c;"><div style="position:absolute;width:13px;height:14px;background:#1a1a2e;border-radius:50%;top:5px;left:3px;transition:transform .3s;" :style="{transform:'translate('+pupilX+'px,'+pupilY+'px)'}"></div><div style="position:absolute;width:6px;height:6px;background:#fff;border-radius:50%;top:4px;right:4px;"></div></div>
      </div>
      <div style="position:absolute;width:16px;height:10px;background:#FFB6C1;border-radius:50%;opacity:.5;top:50px;left:14px;"></div>
      <div style="position:absolute;width:16px;height:10px;background:#FFB6C1;border-radius:50%;opacity:.5;top:50px;right:14px;"></div>
      <div style="position:absolute;bottom:16px;left:50%;transform:translateX(-50%);width:24px;height:14px;border-bottom:4px solid #1a1a2e;border-radius:0 0 24px 24px;"></div>
    </div>
    <div v-for="i in 4" :key="'tb'+i" class="octo-tb" :class="'octo-tb'+i" :style="{position:'absolute',width:'11px',height:i%2===0?'56px':'62px',background:'#4A63D9',borderRadius:'0 0 14px 14px',top:i%2===0?'105px':'100px',left:55+i*25+'px',transformOrigin:'top center',transform:'rotate('+(-35+i*22)+'deg)',zIndex:1}"></div>
    <div v-for="i in 4" :key="'tf'+i" class="octo-t" :class="'octo-t'+i" :style="{position:'absolute',width:'11px',height:'50px',background:'#5B7CF7',borderRadius:'0 0 14px 14px',top:'114px',left:68+i*20+'px',transformOrigin:'top center',transform:'rotate('+(-20+i*13)+'deg)',zIndex:3}"></div>
  </div>
  <div style="margin-top:12px;font-size:12px;color:var(--c-text-muted);"><span class="octo-hint-arrow">👈</span>{{hintText}}</div>
</div>`,
  setup() {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "我的八只触手都伸累了，还没等到你选模型...", "左边！左边！你的鼠标往左滑一点点就行！",
      "再不选模型，我就要用触手敲你屏幕了 🐙", "选个模型吧，算完价格我请你吃电子小鱼干",
      "本八爪鱼掐指一算——你还没选模型", "我的触手们已经摆好姿势了，就等你点一下左边",
      "左边空空如也？不，左边有模型！点它！", "再不给本章鱼派活干，我就要去隔壁写bug了",
      "触手一伸，价格立现；模型不选，章鱼流泪", "我的 KPI 是算够 100 单，现在 0 单，你忍心吗",
      "算完这单我就下班，球球你点一下左边", "本章鱼已经泡好咖啡了，就等你派活",
      "我的触手都耷拉下来了...选个模型哄哄我嘛 🥺", "8 个触手 8 倍焦虑，因为你还没选模型",
      "选模型送触手按摩服务，先到先得",
    ];
    const hints = [
      "点左边选个模型，本触手好给你算算命", "左边有宝藏（模型），快去看看",
      "← 往这边看，有模型", "选个模型，让我活动活动触手", "左边点一下，右边马上出结果",
    ];

    const currentLine = ref(0);
    const displayText = ref('');
    const hintText = ref('');
    const isTyping = ref(true);
    const isBlinking = ref(false);
    const isWiggling = ref(false);
    const pupilX = ref(0);
    const pupilY = ref(0);

    let typeTimer = null, lineTimer = null, blinkTimer = null, wiggleTimer = null, pupilTimer = null;

    function typeLine() {
      const line = lines[currentLine.value];
      let i = 0;
      displayText.value = '';
      isTyping.value = true;
      function go() {
        if (i < line.length) { displayText.value = line.substring(0, i + 1); i++; typeTimer = setTimeout(go, 30 + Math.random() * 50); }
        else { isTyping.value = false; lineTimer = setTimeout(() => { currentLine.value = (currentLine.value + 1) % lines.length; hintText.value = hints[currentLine.value % hints.length]; typeLine(); }, 3000); }
      }
      go();
    }

    function randomBlink() { isBlinking.value = true; setTimeout(() => { isBlinking.value = false; }, 200); blinkTimer = setTimeout(randomBlink, 2000 + Math.random() * 4000); }
    function randomWiggle() { isWiggling.value = true; setTimeout(() => { isWiggling.value = false; }, 500); wiggleTimer = setTimeout(randomWiggle, 3000 + Math.random() * 5000); }
    function randomPupil() { pupilX.value = (Math.random() - .5) * 6; pupilY.value = (Math.random() - .5) * 4; pupilTimer = setTimeout(randomPupil, 1500 + Math.random() * 2000); }

    onMounted(() => { typeLine(); randomBlink(); randomWiggle(); randomPupil(); });
    onUnmounted(() => { clearTimeout(typeTimer); clearTimeout(lineTimer); clearTimeout(blinkTimer); clearTimeout(wiggleTimer); clearTimeout(pupilTimer); });

    return { currentLine, displayText, hintText, isTyping, isBlinking, isWiggling, pupilX, pupilY };
  }
};

if (typeof module !== 'undefined') module.exports = CostOctopus;
