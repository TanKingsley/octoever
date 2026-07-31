/* 告警历史面板折叠/展开按钮组件 — 待集成到 extraction.html */

const AlertHistoryToggle = {
  template: `
  <div style="display:flex;align-items:center;justify-content:center;padding:20px;cursor:pointer;" @click="$emit('toggle')">
    <div class="toggle-btn">
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" style="margin-right:6px;">
        <polyline points="15 18 9 12 15 6"/>
      </svg>
      <span>展开告警历史</span>
    </div>
  </div>
  `,
  props: {},
  emits: ['toggle'],
};

if (typeof module !== 'undefined') module.exports = AlertHistoryToggle;
