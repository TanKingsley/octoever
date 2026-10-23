/* Global application state — Vue 3 reactive store */
var reactive = Vue.reactive, ref = Vue.ref, computed = Vue.computed;

// 会话 = httpOnly cookie（B3）：不再从 localStorage 读 token / 注入 Authorization / 写 X-Refresh-Token。
// 每请求 credentials:'include'（同源 + 开发跨端口都带 cookie）；续期由后端滑动 Set-Cookie 完成。
// 401 → 清本地身份键 + 跳登录（cookie 态下无可读 token，登录靠 cookie 驱动）。
(function() {
  // B3 迁移：清掉旧版遗留的 localStorage token——凭据此后只存 httpOnly cookie
  if (localStorage.getItem('nl2sql_token')) localStorage.removeItem('nl2sql_token');
  const orig = window.fetch;
  window.fetch = function(url, opts = {}) {
    opts.credentials = opts.credentials || 'include';
    return orig(url, opts).then(r => {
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
  async logout() {
    // B3：先请服务端清 httpOnly cookie（前端清不了），成功/失败都继续本地清理跳登录
    try { await fetch('/api/v1/auth/logout', { method:'POST', credentials:'include' }); }
    catch(e) {}
    localStorage.clear();
    // 产品文档 FAB 的"首次引导"标记存在 sessionStorage 里（localStorage.clear 清不到它）。
    // 清掉它，下次登录才会再完整展示一次那 6 秒的引导 —— 这就是「每次登录后的第一次」。
    try { sessionStorage.removeItem('nl2sql_help_fab_intro'); } catch(e) {}
    window.location.href = '/login';
  },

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
  // 手机/窄窗（≤1024px，CSS 已将两侧栏转浮层盖主区）：默认收起左右栏，避免首屏盖住对话——
  // 窄窗一律 false（覆盖层开在首帧盖内容）；宽窗才读 localStorage 记忆用户开合偏好，无记录则左开右关。
  // 写入只在用户显式 toggle 时发生——app.js 窄窗自动收折直接置 false 不落库，避免盖掉宽窗存储的「开」偏好。
  sidebarOpen: (function() {
    try { if (window.matchMedia('(max-width: 1024px)').matches) return false; } catch(e) {}
    try { const s = localStorage.getItem('nl2sql_sidebar_open'); if (s !== null) return s === '1'; } catch(e) {}
    return true;
  })(),
  rightbarOpen: (function() {
    try { if (window.matchMedia('(max-width: 1024px)').matches) return false; } catch(e) {}
    try { const s = localStorage.getItem('nl2sql_rightbar_open'); if (s !== null) return s === '1'; } catch(e) {}
    return false;
  })(),
  // ⚠️ 这一行**必须存在**。2026-09-27 删「标注」tab 时误把它连同上面那条注释一起删成了
  // 纯注释 ⇒ `rightTab` 变成未声明的键 ⇒ 初值 `undefined` ⇒ 面板体三个
  // `v-if="App.rightTab==='…'"` 一个都不成立 ⇒ **右栏一展开就是空白**（点一下 tab 又能用，
  // 因为 Vue 3 响应式允许新增键，所以只有首帧这一屏是坏的）。
  rightTab: 'history',
  // 取值 'history' | 'favorites' | 'approvals'（'annotations' 已于 2026-09-27 删除：
  // 那枚 tab 的按钮在、面板体三个 rightTab 分支里一个都没有 ⇒ 点开全白，
  // 后端 /annotations 全仓也只有前端零调用的一条管线）。
  tplModalOpen: false,
  paramModalOpen: false,
  settingsOpen: false,
  profileOpen: false,
  insightTplOpen: false,
  semanticOpen: false,
  // ⚠️ 这里原先有一段描述「语料库弹窗 / corpusOpen」的注释，而那个键**已经不存在了** ——
  // 语料屏现在挂在语义层配置弹窗的第 5 个 tab 上（`tab==='corpus'`）。孤注释必须删：
  // 它紧挨着的下一行是 `datasourceOpen`，留着会让下一个人以为它描述的是数据源弹窗。
  datasourceOpen: false,  // 数据源管理弹窗
  docsOpen: false,  // 业务文档面板
  insightFormat: localStorage.getItem('nl2sql_insight_format') || 'card', // 'text' | 'card'
  setInsightFormat(f) { this.insightFormat = f; localStorage.setItem('nl2sql_insight_format', f); },
  maskConfigOpen: false,
  rlsOpen: false,   // 行级权限配置弹层（与「脱敏与分级」同属数据安全簇）
  emailScheduleOpen: false,
  shareListOpen: false,
  // v0.93.2：告警渠道由「系统配置 → 工具栏按钮」改挂**弹窗第 4 个 tab**（原「快捷键」那个位置），
  // 快捷键则挪到工具栏。这里只留一个「这次打开落在哪一屏」的交接字段：
  // 深链 `/?open=alert-channels` 写 'alerts'，`settings-modal` 在 `data()` 读走后**立刻清空**
  // （见该组件的 mounted）——不清的话之后每次开设置都会停在告警渠道屏。
  settingsTab: '',
  shortcutsOpen: false,   // 快捷键弹窗（v0.93.2：从设置弹窗的 tab 挪到工具栏）
  userManageOpen: false,
  auditLogOpen: false,
  // 产品文档抽屉（右侧滑出，三 tab：产品逻辑 / 使用手册 / 接口文档）。
  // 与这里其它 xxxOpen 同族：**不落 localStorage**，刷新即回到关闭态 —— 没有"记住上次开着"的需求。
  // 内容与开关状态都留在组件内，这里只放"开没开"这一个信号，好让 ESC 链和将来可能的左栏入口共用。
  helpOpen: false,

  // 能力表**由服务端下发**（/auth/me 的 `permissions`，见 utils/permissions.py 的注释：
  // 前端只比大小，判据仍以服务端为准）。下面这份只是**拿不到时的兜底**（/auth/me 失败路径
  // 不返回 permissions）—— 别往这里加新键当权威用：加了 `cost` 这类新能力，
  // 真值只有服务端那份有，前端抄一份必然漂移（`can('cost')` 会因未知键默认 100 而被静默收窄到 admin）。
  // 与 role / roleLevel 一样从 localStorage 冷启动（`/user` 等页面不一定会调 loadRole，
  // 靠这份存量值也能在首帧给出正确的 `can()` 结果）。
  permissions: (() => { try { return JSON.parse(localStorage.getItem('nl2sql_perms')) || {} } catch (e) { return {} } })(),
  can(permission) { const fallback={query:20,favorite:20,export:20,share:20,board_view:20,board_create:40,board_delete:60,semantic:60,masking_config:60,system_config:100,user_manage:100}; const levels=Object.keys(this.permissions||{}).length?this.permissions:fallback; return this.roleLevel >= (levels[permission]||100); },

  // 模块能力开关（商业分层 ①）：当前空间开通了哪几个模块，服务端在 /auth/me 里全量下发。
  // 🔴 **绝不复用 `can()`**：`permissions` 里根本没有 `crawl` 这个键，而 `can()` 对未知键
  // 默认阈值 100 ⇒ `can('crawl')` 会把 analyst/editor 全部误挡。两者判的是完全不同的东西：
  // `can()` = 「这个人有没有这个权限」，`featureOn()` = 「这个空间买没买这个模块」。
  // 🔴 **缺键=开**（`!== false`）：与后端 `features_of()` 同一条不变式 —— 读不到 ≠ 没开通。
  // 写成 falsy 判定（`!!this.features[name]`）会让首帧/离线/接口失败时整个模块消失。
  // 冷启动先读 localStorage（`/user`、`/cost` 这些页面不一定会调 loadRole）。
  features: (() => { try { return JSON.parse(localStorage.getItem('nl2sql_features') || '{}') } catch (e) { return {}; } })(),
  featureOn(name) { return (this.features || {})[name] !== false; },

  async loadRole() { try { const r=await fetch('/api/v1/auth/me'); const d=await r.json(); this.role=d.role||'viewer'; this.roleLevel=d.level||0; this.permissions=d.permissions||{}; this.features=d.features||{}; this.tenant_id=d.tenant_id||this.tenant_id; this.tenant_ids=d.tenant_ids||this.tenant_ids; this.tenant_info=d.tenant_info||[]; localStorage.setItem('nl2sql_role',this.role); localStorage.setItem('nl2sql_level',this.roleLevel); localStorage.setItem('nl2sql_perms',JSON.stringify(this.permissions)); localStorage.setItem('nl2sql_features',JSON.stringify(this.features)); localStorage.setItem('nl2sql_tenant',this.tenant_id); localStorage.setItem('nl2sql_tenant_ids',JSON.stringify(this.tenant_ids)); localStorage.setItem('nl2sql_tenant_info',JSON.stringify(this.tenant_info)); } catch(e) {} },

  toggleSidebar() { this.sidebarOpen = !this.sidebarOpen; try { localStorage.setItem('nl2sql_sidebar_open', this.sidebarOpen ? '1' : '0'); } catch(e) {} },
  toggleRightbar() { this.rightbarOpen = !this.rightbarOpen; try { localStorage.setItem('nl2sql_rightbar_open', this.rightbarOpen ? '1' : '0'); } catch(e) {} },
});

/* Init theme on load */
document.documentElement.setAttribute('data-theme', AppStore.theme);

console.log('[OctoEver] AppStore loaded, theme:', AppStore.theme);
window.AppStore = AppStore;
