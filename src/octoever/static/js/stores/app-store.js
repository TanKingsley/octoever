/* Global application state — Vue 3 reactive store */
var reactive = Vue.reactive, ref = Vue.ref, computed = Vue.computed;

// Token 管理：未登录跳转，所有 API 请求自动带 Token
(function() {
  if (window.location.pathname !== '/login' && window.location.pathname !== '/login.html') {
    if (!localStorage.getItem('nl2sql_token')) {
      window.location.href = '/login';
      return;
    }
  }
  // 全局 fetch 拦截：自动附加 Bearer Token + 滑动续期（后端在 token 接近过期时
  // 随响应头 X-Refresh-Token 返回新 token，静默替换，避免 401 闪退登出）
  const orig = window.fetch;
  window.fetch = function(url, opts = {}) {
    const token = localStorage.getItem('nl2sql_token');
    if (token && typeof url === 'string' && url.startsWith('/api/')) {
      opts.headers = { ...(opts.headers || {}), 'Authorization': 'Bearer ' + token };
    }
    return orig(url, opts).then(r => {
      const refreshed = r && r.headers && r.headers.get('X-Refresh-Token');
      if (refreshed) localStorage.setItem('nl2sql_token', refreshed);
      if (r.status === 401) { localStorage.clear(); window.location.href = '/login'; }
      return r;
    });
  };
})();

var AppStore = reactive({
  /* Auth */
  username: localStorage.getItem('nl2sql_user') || '',
  tenant_id: localStorage.getItem('nl2sql_tenant') || 'default',
  tenant_ids: (function() { try { return JSON.parse(localStorage.getItem('nl2sql_tenant_ids') || '["default"]'); } catch(e) { return ['default']; } })(),
  tenant_info: (function() { try { return JSON.parse(localStorage.getItem('nl2sql_tenant_info') || '[]'); } catch(e) { return []; } })(),
  role: localStorage.getItem('nl2sql_role') || 'viewer',
  roleLevel: parseInt(localStorage.getItem('nl2sql_level')) || 0,
  get userInfo() { return this.username ? `${this.username} @ ${this.tenant_id}` : ''; },
  logout() { localStorage.clear(); window.location.href = '/login'; },

  /* Theme */
  theme: localStorage.getItem('nl2sql-theme') || 'light',

  toggleTheme() {
    this.theme = this.theme === 'light' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', this.theme);
    localStorage.setItem('nl2sql-theme', this.theme);
  },

  /* Health */
  health: { status:'loading', database_connected:false, database_dialect:'', llm_configured:false, chroma_ok:false, embedding_ok:false },

  async checkHealth() {
    try {
      const r = await fetch('/api/v1/health').then(r => r.json());
      this.health = r;
    } catch(e) { this.health.status = 'down'; }
  },

  /* UI State */
  sidebarOpen: true,
  rightbarOpen: false,
  rightTab: 'history', // 'history' | 'favorites' | 'annotations'
  tplModalOpen: false,
  paramModalOpen: false,
  settingsOpen: false,
  profileOpen: false,
  insightTplOpen: false,
  semanticOpen: false,
  datasourceOpen: false,  // 数据源管理弹窗
  docsOpen: false,  // 业务文档面板
  insightFormat: localStorage.getItem('nl2sql_insight_format') || 'card', // 'text' | 'card'
  setInsightFormat(f) { this.insightFormat = f; localStorage.setItem('nl2sql_insight_format', f); },
  maskConfigOpen: false,
  emailScheduleOpen: false,
  shareListOpen: false,
  userManageOpen: false,
  auditLogOpen: false,

  can(permission) { const levels={query:20,favorite:20,export:20,share:20,board_view:20,board_create:40,board_delete:60,semantic:60,masking_config:60,system_config:100,user_manage:100}; return this.roleLevel >= (levels[permission]||100); },
  async loadRole() { try { const r=await fetch('/api/v1/auth/me'); const d=await r.json(); this.role=d.role||'viewer'; this.roleLevel=d.level||0; this.tenant_id=d.tenant_id||this.tenant_id; this.tenant_ids=d.tenant_ids||this.tenant_ids; this.tenant_info=d.tenant_info||[]; localStorage.setItem('nl2sql_role',this.role); localStorage.setItem('nl2sql_level',this.roleLevel); localStorage.setItem('nl2sql_tenant',this.tenant_id); localStorage.setItem('nl2sql_tenant_ids',JSON.stringify(this.tenant_ids)); localStorage.setItem('nl2sql_tenant_info',JSON.stringify(this.tenant_info)); } catch(e) {} },

  toggleSidebar() { this.sidebarOpen = !this.sidebarOpen; },
  toggleRightbar() { this.rightbarOpen = !this.rightbarOpen; },
});

/* Init theme on load */
document.documentElement.setAttribute('data-theme', AppStore.theme);

console.log('[OctoEver] AppStore loaded, theme:', AppStore.theme);
window.AppStore = AppStore;
