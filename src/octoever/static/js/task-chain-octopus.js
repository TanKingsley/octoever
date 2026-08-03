/* 任务链八爪鱼动画组件 */

const TaskChainOctopus = {
  props: {
    pendingCount: { type: Number, default: 0 }
  },
  emits: ['new-chain', 'data-flow', 'node-click'],

  template: `
    <div class="otc-wrap">
      <div class="otc-bubble">
        <span>{{ displayText }}</span>
        <span v-if="isTyping" class="otc-cursor">|</span>
      </div>

      <div class="otc-scene">
        <div class="otc-nodes">
          <div class="otc-node otc-n1" data-label="数据源" @click="onNodeClick('数据源')"><div class="otc-npulse"></div></div>
          <div class="otc-node otc-n2" data-label="清洗" @click="onNodeClick('清洗')"><div class="otc-npulse"></div></div>
          <div class="otc-node otc-n3" data-label="转换" @click="onNodeClick('转换')"><div class="otc-npulse"></div></div>
          <div class="otc-node otc-n4" data-label="校验" @click="onNodeClick('校验')"><div class="otc-npulse"></div></div>
          <div class="otc-node otc-n5" data-label="归档" @click="onNodeClick('归档')"><div class="otc-npulse"></div></div>
          <div class="otc-node otc-n6" data-label="通知" @click="onNodeClick('通知')"><div class="otc-npulse"></div></div>
        </div>

        <svg class="otc-svg" viewBox="0 0 400 300" preserveAspectRatio="none">
          <defs>
            <marker id="otcArrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
              <path d="M0,0 L6,3 L0,6 L1.5,3 Z" fill="#d0d5dd"/>
            </marker>
          </defs>
          <path class="otc-edge" d="M 80 80 Q 130 60 180 90" marker-end="url(#otcArrow)"/>
          <path class="otc-edge" d="M 80 80 Q 130 110 180 130" marker-end="url(#otcArrow)"/>
          <path class="otc-edge" d="M 180 90 Q 230 90 280 110" marker-end="url(#otcArrow)"/>
          <path class="otc-edge" d="M 180 130 Q 230 130 280 110" marker-end="url(#otcArrow)"/>
          <path class="otc-edge" d="M 280 110 Q 330 90 360 80" marker-end="url(#otcArrow)"/>
          <path class="otc-edge" d="M 280 110 Q 330 130 360 140" marker-end="url(#otcArrow)"/>
        </svg>

        <div class="otc-octopus">
          <div class="otc-tentacle otc-t1"></div>
          <div class="otc-tentacle otc-t2"></div>
          <div class="otc-tentacle otc-t3"></div>
          <div class="otc-tentacle otc-t4"></div>
          <div class="otc-tentacle otc-t5"></div>
          <div class="otc-tentacle otc-t6"></div>
          <div class="otc-tentacle otc-t7"></div>
          <div class="otc-tentacle otc-t8"></div>

          <div class="otc-body">
            <div class="otc-hat">
              <div class="otc-hat-top"></div>
              <div class="otc-hat-brim"></div>
              <div class="otc-hat-icon">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M12 1v4m0 14v4M4.22 4.22l2.83 2.83m9.9 9.9l2.83 2.83M1 12h4m14 0h4M4.22 19.78l2.83-2.83m9.9-9.9l2.83-2.83"/></svg>
              </div>
            </div>
            <div class="otc-eyes">
              <div class="otc-eye"><div class="otc-pupil"></div><div class="otc-eshine"></div></div>
              <div class="otc-eye"><div class="otc-pupil"></div><div class="otc-eshine"></div></div>
            </div>
            <div class="otc-brow otc-bl"></div>
            <div class="otc-brow otc-br"></div>
            <div class="otc-cheek otc-cl"></div>
            <div class="otc-cheek otc-cr"></div>
            <div class="otc-mouth"></div>
          </div>
        </div>
      </div>

      <div class="otc-actions">
        <button class="otc-btn otc-btn-primary" @click="onNewChain">
          <span class="otc-btn-icon">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="5" cy="12" r="3"/><circle cx="19" cy="12" r="3"/><line x1="8" y1="12" x2="16" y2="12"/><line x1="12" y1="8" x2="12" y2="16"/></svg>
          </span>
          <span class="otc-btn-label">新建任务链</span>
          <span class="otc-btn-sub">从零开始编排</span>
        </button>
        <button class="otc-btn otc-btn-secondary" @click="onDataFlow">
          <span class="otc-btn-icon">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 14h4v7H4z"/><path d="M10 10h4v11h-4z"/><path d="M16 6h4v15h-4z"/><path d="M2 20h20"/></svg>
          </span>
          <span class="otc-btn-label">数据流编排</span>
          <span class="otc-btn-sub">创建 DAG 模板</span>
        </button>
      </div>

      <div class="otc-hint">{{ hintText }}</div>
    </div>
  `,

  setup(props, { emit }) {
    const { ref, onMounted, onUnmounted } = Vue;

    const lines = [
      "你好！我是任务链编排章鱼 🐙",
      "8 条触手已就绪，随时为你串联任务节点",
      "点击「新建任务链」从零开始构建 DAG",
      "或者先「数据流编排」创建可复用的模板",
      "每个节点都可以拖拽调整依赖关系",
      "我的触手会自动重新布线，保持拓扑正确",
      "任务链就像我的神经网络，高效且有序",
      "准备好开始了吗？选一个入口吧 👆",
      "DAG 模板可以保存，下次一键复用",
      "所有任务节点状态实时同步，错漏无处遁形",
    ];

    const hintLines = [
      "点击按钮开始编排你的任务链",
      "拖拽节点可调整 DAG 拓扑",
      "策略模板让复用更高效",
      "章鱼触手会自动优化连线",
    ];

    const displayText = ref('');
    const isTyping = ref(true);
    const currentLineIndex = ref(0);
    const currentHintIndex = ref(0);
    const hintText = ref(hintLines[0]);

    let typeTimer = null;
    let lineTimer = null;

    function typeLine() {
      const line = lines[currentLineIndex.value];
      let charIndex = 0;
      displayText.value = '';
      isTyping.value = true;

      function typeChar() {
        if (charIndex < line.length) {
          displayText.value = line.substring(0, charIndex + 1);
          charIndex++;
          typeTimer = setTimeout(typeChar, 30 + Math.random() * 40);
        } else {
          isTyping.value = false;
          lineTimer = setTimeout(() => {
            currentLineIndex.value = (currentLineIndex.value + 1) % lines.length;
            currentHintIndex.value = (currentHintIndex.value + 1) % hintLines.length;
            hintText.value = hintLines[currentHintIndex.value];
            typeLine();
          }, 3500);
        }
      }
      typeChar();
    }

    function onNewChain() {
      emit('new-chain');
    }

    function onDataFlow() {
      emit('data-flow');
    }

    function onNodeClick(label) {
      emit('node-click', label);
    }

    onMounted(() => typeLine());
    onUnmounted(() => {
      clearTimeout(typeTimer);
      clearTimeout(lineTimer);
    });

    return {
      displayText,
      isTyping,
      hintText,
      onNewChain,
      onDataFlow,
      onNodeClick,
    };
  }
};

if (typeof module !== 'undefined') module.exports = TaskChainOctopus;
