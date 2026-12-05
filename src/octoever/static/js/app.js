/* ===== OctoEver Vue 3 Application — Core ===== */
console.log('[OctoEver] app.js loaded');
const { createApp } = Vue;
var App = window.AppStore, Q = window.QueryStore;
/* 语义层左栏的「未分组」伪分组：`category === ''` 的条目在界面上**没有别的地方能看到**
   （语义层按分组浏览，`folderItems()` 没选分组就是空）。用哨兵值是因为 '' 在模板里
   = `!selectedFolder` = 右侧显示「选择左侧分组」。⛔ 别让这个值真的落库。 */
const UNGROUPED_FOLDER = '__ungrouped__';

/* ===== echarts 懒加载注入器 =====
 * echarts.min.js(~1MB) 与 echarts-wordcloud.min.js(~16KB) 已从 index.html 首帧移除，
 * 改为 chart-view / ERModal / semantic 首次绘图时才注入。
 * URL 的 ?v= 必须与原标签及后端 NoCacheStatic「带 ?v= 则长期缓存」规则一致（升级 vendored 库须两处同改）。
 * 接口：ensureECharts(needWordcloud) -> Promise<void>
 *   false/省略：仅确保 echarts 全局可用（表关系图谱 / 语义图谱）
 *   true：先加载 echarts，再在其后加载 wordcloud（词云，必须在 echarts 之后，否则 UMD 读 window.echarts 抛错）
 * 幂等 + 并发去重 + onload 校验 + onerror 可重试（失败会删缓存条目，下次用户动作重新拉取）。 */
(function () {
  var ECH_URL = '/js/lib/echarts/echarts.min.js?v=20250713';
  var WC_URL  = '/js/lib/echarts/echarts-wordcloud.min.js?v=1';
  var cache = Object.create(null);            // url -> Promise<void>

  function inject(url, verify) {
    if (cache[url]) return cache[url];        // 同资源并发调用只发一次请求
    var p = new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = url;
      s.onload = function () {
        s.remove();
        if (verify && !verify()) { delete cache[url]; reject(new Error('脚本未生效: ' + url)); }
        else { resolve(); }
      };
      s.onerror = function () { s.remove(); delete cache[url]; reject(new Error('加载失败: ' + url)); };
      (document.head || document.documentElement).appendChild(s);
    });
    cache[url] = p;
    return p;
  }

  window.ensureECharts = function (needWordcloud) {
    var echartsReady = window.echarts
      ? Promise.resolve()
      : inject(ECH_URL, function () { return !!window.echarts; });
    return needWordcloud ? echartsReady.then(function () { return inject(WC_URL); }) : echartsReady;
  };

  // 三处调用点共用的容器内失败占位文案（缺库/离线时显示，不白屏）
  window.CHART_LOAD_ERR_HTML = '<div style="display:flex;align-items:center;justify-content:center;height:100%;min-height:180px;color:var(--text-muted);font-size:13px">图表组件加载失败，请稍后重试</div>';
})();

/* ===== Markdown 渲染（RAG / AI 回答的正文与代码块） =====
 * marked 解析 + DOMPurify 净化后输出安全 HTML（v-html 用）；代码块走 highlight.js
 * 语法高亮（language-x 命中→按语言高亮，未命中→自动检测）；任一库缺失或解析失败
 * → 回退 HTML 转义后的纯文本，杜绝 XSS / 白屏。 */
function mdEscape(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
if (window.marked) {
  const mdRenderer = new window.marked.Renderer();
  mdRenderer.code = function(code, infostring) {
    const lang = ((infostring || '').trim().match(/^\S*/) || [''])[0].replace(/[^A-Za-z0-9_+-]/g, '');
    let body;
    if (window.hljs) {
      try {
        body = (lang && window.hljs.getLanguage(lang))
          ? window.hljs.highlight(code, { language: lang, ignoreIllegals: true }).value
          : window.hljs.highlightAuto(code).value;
      } catch (e) { body = mdEscape(code); }
    } else {
      body = mdEscape(code);
    }
    return `<pre><code${lang ? ` class="hljs language-${lang}"` : ' class="hljs"'}>${body}\n</code></pre>`;
  };
  window.marked.use({ gfm: true, breaks: true, renderer: mdRenderer });  // GFM 表格 + 单换行转行
}
window.renderMarkdown = function(text) {
  if (text == null || text === '') return '';
  if (window.marked && window.DOMPurify) {
    try { return window.DOMPurify.sanitize(window.marked.parse(String(text))); }
    catch (e) { console.warn('[markdown] 渲染失败，回退纯文本', e); }
  }
  return mdEscape(text);
};


const app = createApp({
  setup() { return { App, Q }; },
  mounted() {
    const el = document.getElementById('app-loading'); if (el) { el.style.opacity = '0'; setTimeout(() => { if (el) el.style.display = 'none'; }, 300); }
    App.checkHealth(); App.loadRole();
    // 注释列要先有标注（403 ⇒ 空表 ⇒ 回落库里原生注释，不报错）
    Q.loadAnnotations();
    const schemaReady = Q.loadDatasources().then(()=>Q.loadDatabases(Q.opts.datasourceId).then(()=>Q.loadSchema(Q.opts.datasourceId||undefined, Q.opts.dbName||undefined)));
    // 深链：爬虫任务历史「落库表」/ 版本快照 跳入工作台，以指定表为上下文直接查询
    schemaReady.then(() => {
      const presetTable = localStorage.getItem('nl2sql_preset_table');
      if (presetTable) { localStorage.removeItem('nl2sql_preset_table'); Q.deeplinkTable(presetTable); }
      // 深链：board.html 问题库点精选问题 → 直接执行已审核 SQL（确定性答案，与收藏面板双击一致）
      const presetFav = localStorage.getItem('nl2sql_preset_favorite');
      if (presetFav) {
        localStorage.removeItem('nl2sql_preset_favorite');
        try { const fav = JSON.parse(presetFav); if (fav && (fav.question || fav.sql)) Q._executeSavedFav(fav); } catch(e) {}
      }
    });
    Q.loadConversations(); Q.loadHistory(); Q.loadTemplates(); Q.loadInsightTemplates(); Q.initMaskDefault(); Q.loadHotQueries(); Q.loadKbs(); Q.resumeLastConversation();
    setInterval(() => App.checkHealth(), 30000);
    // 手机/窄窗（≤1024px，CSS 已将两侧栏转浮层盖主区）跨界只收不开左右栏，防缩窄后盖住对话。
    // 直接置 false 不落库：桌面端存储的「开」偏好不因进窄窗被写掉（toggle 才写库）。
    const narrowMq = window.matchMedia('(max-width: 1024px)');
    if (narrowMq.matches && (App.sidebarOpen || App.rightbarOpen)) { App.sidebarOpen = false; App.rightbarOpen = false; }
    let narrowTimer = null;
    narrowMq.addEventListener('change', e => {
      clearTimeout(narrowTimer);
      narrowTimer = setTimeout(() => { if (e.matches && (App.sidebarOpen || App.rightbarOpen)) { App.sidebarOpen = false; App.rightbarOpen = false; } }, 120);
    });
    // 侧栏开合/旋转改变 #main 宽但无 window resize → ResizeObserver 派发合成 resize 驱动 ECharts 重绘
    const mainEl = document.getElementById('main');
    if (mainEl && 'ResizeObserver' in window) {
      let roTimer = null;
      new ResizeObserver(() => {
        clearTimeout(roTimer);
        roTimer = setTimeout(() => window.dispatchEvent(new Event('resize')), 150);
      }).observe(mainEl);
    }
    document.addEventListener('keydown', e => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key === 'Enter') { e.preventDefault(); Q.doQuery(); }
      if (mod && e.key === 'k') { e.preventDefault(); App.toggleTheme(); }
      if (mod && e.key === 'b') { e.preventDefault(); App.toggleSidebar(); }
      if (mod && e.key === 'h') { e.preventDefault(); App.toggleRightbar(); }
      if (e.key === 'Escape') {
        // 优先关弹窗（后进先出不够精确，按列表顺序即可——通常只开一个）
        if (App.settingsOpen) { App.settingsOpen = false; return; }
        if (App.semanticOpen) { App.semanticOpen = false; return; }
        if (App.datasourceOpen) { App.datasourceOpen = false; return; }
        if (App.tplModalOpen) { App.tplModalOpen = false; return; }
        if (App.insightTplOpen) { App.insightTplOpen = false; return; }
        if (App.paramModalOpen) { App.paramModalOpen = false; return; }
        if (App.maskConfigOpen) { App.maskConfigOpen = false; return; }
        if (App.rlsOpen) { App.rlsOpen = false; return; }
        if (App.emailScheduleOpen) { App.emailScheduleOpen = false; return; }
        if (App.shareListOpen) { App.shareListOpen = false; return; }
        if (App.userManageOpen) { App.userManageOpen = false; return; }
        if (App.auditLogOpen) { App.auditLogOpen = false; return; }
        if (App.profileOpen) { App.profileOpen = false; return; }
        if (Q.pinBoardOpen) { Q.closePinPicker(); return; }
        // ⚠️ 走 ERModal.close() 而不是直接置 open：ESC 关窗同样要摘 resize 监听、dispose 画布
        if (ERModal.open) { ERModal.close(); return; }
        // 产品文档抽屉：位置有讲究 —— 必须**晚于**上面所有 modal（modal 开着时 ESC 先关 modal），
        // **早于**下面的侧边面板（抽屉是覆盖层，压在右栏/左栏之上，先关它才符合层级直觉）。
        if (App.helpOpen) { App.helpOpen = false; return; }
        // 关侧边面板
        if (App.rightbarOpen) { App.rightbarOpen = false; return; }
        if (App.sidebarOpen) { App.sidebarOpen = false; return; }
        // 交给输入框层接着处理 @菜单 和 上下文表
      }
    });
  },
});

/* LeftNavBar — 最左侧图标导航栏（业务文档入口 → 知识库管理 tab 页面，其余模块保留） */
app.component('left-nav-bar', {
  template: `<nav id="leftnav" style="height:100%">
    <button @click="App.toggleSidebar()" title="切换Schema面板 (Ctrl+B)" :class="{active:App.sidebarOpen}">☰</button>
    <span class="nav-divider"></span>
    <div style="flex:1"></div>
    <!-- 顺序＝用户拍板（2026-10-26）：大屏 → 调度 → 爬虫 → 提取 → 知识库 → 语义 → 数据源 → 设置 → 用户。
         大屏排第一是有意的：先看跨模块全景，再进具体模块；⛔ 别按「数据读写先后」再挪回去。
         入口按租户能力开关显隐（① §14.4）：判据是 featureOn()（这个空间买没买），
         不是 can()（这个人有没有权限）—— 后者没有 crawl 键、未知键默认阈值 100，
         会把 analyst/editor 一起误挡。缺键=开，见 stores/app-store.js。
         ⚠️ 本段是模板字符串里的 HTML 注释，**不能出现反引号**（会提前结束模板串）。 -->
    <!-- 全局大屏：入口不判角色 —— 空间内登录用户都能进（敏感的三块由后端回 denied，
         普通用户看得到本空间的业务量）。⛔ 别加回角色门：那会让普通用户永远到不了这屏。
         ⛔ 也别用 featureOn：大屏要跨多个模块取数，任何一个模块没开都只该让那一块降级，
         而不是让入口整颗消失（那是「模块没开」与「无权查看」两种语义被合并）。 -->
    <a href="/bigscreen" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" title="全局大屏">${Icons.monitor}</a>
    <a v-if="App.featureOn('agent')" href="/agent" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" title="智能调度">${Icons.robot}</a>
    <!-- 智能研判：与「智能调度」**平级**（用户 2026-11-28 拍板：「运行大屏、智能调度下方」）。
         🆕 2026-11-30 起它是**独立模块** investigation，不再随 agent 开关一起消失。
         目标是独立静态壳（无构建，main.py::_PAGES 的 /investigation），进来就是整页。 -->
    <a v-if="App.featureOn('investigation')" href="/investigation" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" title="智能研判">${Icons.analysis}</a>
    <a v-if="App.featureOn('crawl')" href="/crawl" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" title="爬虫采集">${Icons.crawler}</a>
    <a v-if="App.featureOn('extraction')" href="/extraction" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" title="智能提取">${Icons.sparkle}</a>
    <a href="/docs" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" title="知识库管理">${Icons.doc}</a>
    <button v-if="App.can('semantic')" @click="App.semanticOpen=true" title="语义层配置">${Icons.tag}</button>
    <button v-if="App.can('system_config')" @click="App.datasourceOpen=true" title="数据源管理">${Icons.database}</button>
    <button @click="App.settingsOpen=true" title="系统配置">${Icons.settings}</button>
    <a href="/user" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" :title="App.username+' @ '+App.tenant_id">${Icons.user}</a>
  </nav>`,
});

/* StatusBar */
app.component('status-bar', {
  data() { return { tooltip: null, tooltipTimer: null, Icons, tenants: [], tenantMenuOpen: false,
    // 站内通知（铃铛）：只在**门户**这一半；agent SPA 里没有它。
    // `notifyUnread` 与 `notifyItems` 分开存：前者每 30s 轮询，后者只在抽屉打开时取一次。
    notifyOpen: false, notifyItems: [], notifyUnread: 0, notifyTimer: null }; },
  mounted() {
    this._loadTenantsIfAdmin();
    // 未读数按 30s 轮询（照 app.js 里 checkHealth 的节律），⛔ 不做 SSE：
    // 既有的订阅式推送是**进程内广播**，多副本下「A 副本写的通知、B 副本上的用户
    // 看不到」是一种静默失效。30s 延迟对「任务跑完了」够用；紧急那条腿由站外推送承担。
    this.refreshUnread();
    this.notifyTimer = setInterval(() => this.refreshUnread(), 30000);
    document.addEventListener('click', this._onDocClick = () => { this.tenantMenuOpen = false; this.notifyOpen = false; });
  },
  beforeUnmount() {
    if (this._onDocClick) document.removeEventListener('click', this._onDocClick);
    if (this.notifyTimer) clearInterval(this.notifyTimer);
  },
  methods: {
    _loadTenantsIfAdmin() {
      // App.loadRole() 是异步的，mounted 时角色可能还没加载完
      // 用 watch 确保角色就绪后再加载空间列表
      if (App.role === 'super_admin') { this.loadTenants(); return true; }
      if ((App.tenant_ids || []).length > 1) { this.loadMyTenants(); return true; }
      return false;
    },
    async loadTenants() { try { const r = await fetch('/api/v1/admin/tenants'); if (r.ok) this.tenants = await r.json(); } catch(e) {} },
    loadMyTenants() {
      // 后端 /auth/me 返回 tenant_info: [{id, name}]，空间切换器显示名称；缺名称时回退用 id
      const info = App.tenant_info || [];
      const nameById = {};
      info.forEach(t => { if (t && t.id) nameById[t.id] = t.name; });
      this.tenants = (App.tenant_ids || []).map(id => ({ id, name: nameById[id] || (id === 'default' ? '默认空间' : id) }));
    },
    tenantName(id) {
      if (id === 'default') return '默认空间';
      if (this.tenants && this.tenants.length) { const t = this.tenants.find(t => t.id === id); if (t && t.name) return t.name; }
      const info = App.tenant_info || [];
      const it = info.find(t => t.id === id);
      return (it && it.name) ? it.name : id;
    },
    async switchTenant(tid) {
      if (tid === App.tenant_id) { this.tenantMenuOpen = false; return; }
      try {
        const r = await fetch('/api/v1/auth/switch-tenant', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({tenant_id:tid}) });
        const d = await r.json();
        if (r.ok && d.token) {
          localStorage.removeItem('nl2sql_token');  // B3：凭据只存 httpOnly cookie，后端 switch-tenant 已 Set-Cookie
          localStorage.setItem('nl2sql_tenant', d.tenant_id);
          localStorage.setItem('nl2sql_tenant_ids', JSON.stringify(d.tenant_ids || [d.tenant_id]));
          if (d.tenant_info) localStorage.setItem('nl2sql_tenant_info', JSON.stringify(d.tenant_info));
          this.tenantMenuOpen = false;
          // 平滑淡出后刷新
          var el = document.getElementById('app');
          el.style.opacity = '0';
          el.style.transition = 'opacity .2s';
          setTimeout(function(){ window.location.reload(); }, 250);
        }
      } catch(e) {}
    },
    h(ok, details) {
      const h = App.health;
      if (h.status === 'loading') return '正在检查...';
      if (ok === 'db') return h.database_connected
        ? `${Q.activeDbDialect() || '已连接'} · ${Q.activeTableCount()} 张表`
        : '数据库断开，请检查配置';
      if (ok === 'llm') return h.llm_configured
        ? `${h.model || h.engine || '已配置'}`
        : 'LLM 未配置，请设置 API Key';
      if (ok === 'cache') return h.chroma_ok
        ? '语义缓存正常'
        : 'ChromaDB 不可用，缓存功能已降级';
      if (ok === 'embed') return h.embedding_ok
        ? (h.embedding_model || '已就绪')
        : '嵌入模型未配置或不可用';
      return '';
    },
    statusCls(ok) {
      const h = App.health;
      if (h.status === 'loading') return 'loading';
      if (ok === 'db') return h.database_connected ? 'ok' : 'down';
      if (ok === 'llm') return h.llm_configured ? 'ok' : 'degraded';
      if (ok === 'cache') return h.chroma_ok ? 'ok' : 'down';
      if (ok === 'embed') return h.embedding_ok ? 'ok' : 'down';
      return 'down';
    },
    clickDot(ok) {
      // 反馈一律回表结构面板的页内提示（⛔ toast）：这两处原来各弹一条角落浮层。
      if (ok === 'db') { Q.loadSchema().then(r => Q._schemaNotice(r ? '表结构已刷新' : '表结构刷新失败', !!r)); App.checkHealth(); }
      else if (ok === 'llm') { App.settingsOpen = true; }
      else if (ok === 'cache') { Q.reindexSchema(); }
      else if (ok === 'embed') { App.settingsOpen = true; }
    },

    /* ===== 站内通知（铃铛 + 抽屉） ===== */

    // 角标数字。**失败一律静默**（后端不可达 / 401 / 403 都不弹提示）：
    // 这是每 30s 自己发一次的轮询，弹一条提示就会变成一个自己刷屏的东西。
    // 用户主动做的那两件事（点行、全部已读）失败**才**弹，见 markRead/markAllRead。
    async refreshUnread() {
      try {
        const r = await fetch('/api/v1/notifications/unread-count');
        if (!r.ok) return;
        const d = await r.json();
        this.notifyUnread = d.count || 0;
      } catch (e) { /* 静默：见上 */ }
    },

    // 打开抽屉时才取列表（列表比未读数重得多：20 行 × 正文）。
    async toggleNotify() {
      this.notifyOpen = !this.notifyOpen;
      if (this.notifyOpen) { this.tenantMenuOpen = false; await this.loadNotify(); }
    },

    async loadNotify() {
      try {
        const r = await fetch('/api/v1/notifications?page=1&page_size=20');
        if (!r.ok) { this.notifyItems = []; return; }
        const d = await r.json();
        this.notifyItems = d.items || [];
      } catch (e) { this.notifyItems = []; }
    },

    // 点一行：先标已读（**等它回来**），再重取未读数。
    // 🔴 未读数**重取**而不是本地减一：标已读是幂等的，本地增减在「同一行被点两次」
    //    或「部分失败」时会漂，而漂了之后没有自愈点（下一次轮询会把它拨回真值，
    //    但那中间的一屏是错的）。
    async openNotify(n) {
      if (!n.read_at) {
        try {
          const r = await fetch('/api/v1/notifications/read', { method:'POST',
            headers:{'Content-Type':'application/json'}, body:JSON.stringify({ids:[n.id]}) });
          if (!r.ok) { Q.toast('标记已读失败', 'error'); return; }
          n.read_at = n.read_at || new Date().toISOString();   // 本地先亮（不等第二次取列表）
          await this.refreshUnread();
        } catch (e) { Q.toast('标记已读失败', 'error'); return; }
      }
      // ⚠️ 代价如实登记：门户与 agent SPA 是两个页面（`/agent` 不引 vue-router、
      //    不吃 query 路由）⇒ 这里只能整页跳过去，落点是**对话屏**而不是任务屏。
      //    ⛔ 别把它写成 /agent?task=xxx —— 那个 query 今天没有任何东西会读。
      // 布控命中是研判壳的通知；门户/agent SPA 都没有它的页面，统一落到壳的人员屏。
      if (n.kind === 'control_hit') {
        window.location.href = '/investigation#persons';
        return;
      }
      if (n.task_id) window.location.href = '/agent';
    },

    async markAllRead() {
      try {
        const r = await fetch('/api/v1/notifications/read-all', { method:'POST' });
        if (!r.ok) { Q.toast('标记已读失败', 'error'); return; }
        await this.refreshUnread();
        await this.loadNotify();
      } catch (e) { Q.toast('标记已读失败', 'error'); }
    },

    // 🔴 后端落的是**朴素 UTC**（`alerts/inbox.py::_now()` 把 tzinfo 摘掉了，
    //    所以 `isoformat()` 不带时区后缀），而不带后缀的日期时间串会被 JS 按
    //    **本地时间**解释 ⇒ 东八区会把「刚刚」显示成「8 小时前」。
    //    补 'Z' 钉回 UTC。⛔ 别把这里简化成 `new Date(s)`。
    fmtNotifyTime(s) {
      if (!s) return '';
      const iso = /[Zz]|[+-]\d{2}:?\d{2}$/.test(s) ? s : s + 'Z';
      const d = (Date.now() - new Date(iso).getTime()) / 1000;
      if (!isFinite(d)) return '';
      if (d < 60) return '刚刚';
      if (d < 3600) return Math.floor(d / 60) + ' 分钟前';
      if (d < 86400) return Math.floor(d / 3600) + ' 小时前';
      const t = new Date(iso);
      const p = n => (n < 10 ? '0' + n : '' + n);
      return (t.getMonth() + 1) + '月' + t.getDate() + '日 ' + p(t.getHours()) + ':' + p(t.getMinutes());
    },
  },
  watch: {
    'App.role'(v) { if (v === 'super_admin' && !this.tenants.length) this.loadTenants(); },
    'App.tenant_ids'(v) { if (v && v.length > 1 && App.role !== 'super_admin' && !this.tenants.length) this.loadMyTenants(); },
  },
  template: `<div id="status-bar">
    <span class="brand"><img src="/img/octopus.png" class="sb-logo"> OctoEver</span>
    <span class="sb-version">v1.0.0</span>
    <span class="sb-indicator" @click="clickDot('db')" @mouseenter="tooltip='db'" @mouseleave="tooltip=null">
      <span class="dot" :class="statusCls('db')"></span><span class="sb-label">DB</span>
      <span class="sb-tip" v-if="tooltip==='db'" v-text="h('db')"></span>
    </span>
    <span class="sb-indicator" @click="clickDot('llm')" @mouseenter="tooltip='llm'" @mouseleave="tooltip=null">
      <span class="dot" :class="statusCls('llm')"></span><span class="sb-label">LLM</span>
      <span class="sb-tip" v-if="tooltip==='llm'" v-text="h('llm')"></span>
    </span>
    <span class="sb-indicator" @click="clickDot('cache')" @mouseenter="tooltip='cache'" @mouseleave="tooltip=null">
      <span class="dot" :class="statusCls('cache')"></span><span class="sb-label">Cache</span>
      <span class="sb-tip" v-if="tooltip==='cache'" v-text="h('cache')"></span>
    </span>
    <span class="sb-indicator" @click="clickDot('embed')" @mouseenter="tooltip='embed'" @mouseleave="tooltip=null">
      <span class="dot" :class="statusCls('embed')"></span><span class="sb-label">Embed</span>
      <span class="sb-tip" v-if="tooltip==='embed'" v-text="h('embed')"></span>
    </span>
    <a href="/dashboard" class="sb-link" title="运维大盘">${Icons.chart}</a>
    <a href="/board" class="sb-link" title="业务看板">${Icons.trending}</a>
    <!-- 标注队列入口**刻意不在这里**（2026-10-23 用户拍板）：它挂在运维大盘右上角
         （dashboard.html 的「NL2SQL 标注队列 →」，同样只给 admin / super_admin）。
         理由：那里是「看正确率 → 去标注」的同一条链；侧栏那枚 check 图标既难认又占位。
         ⚠️ 深链 /nl2sql-eval 一直有效（main.py 的 _PAGES），别把页面本身删了。 -->
    <button class="sb-btn" @click="App.toggleTheme()" :title="App.theme==='light'?'暗色模式':'亮色模式'"><span v-html="App.theme==='light'?Icons.moon:Icons.sun"></span></button>
    <!-- 站内通知铃铛。位置是**决定性的**：在主题按钮之后、租户切换器之前 ——
         租户切换器是条件渲染的（超管或有多空间才在），铃铛放它之后会随角色左右跳动，
         一个入口位置不稳定用户就找不到它。两者语义也不同层：租户切换器是作用域选择器
         （自己有下拉菜单），铃铛与主题按钮是并列的图标动作。
         门用 featureOn('agent')：今天唯一的产出方是智能调度任务，模块关掉后
         老行仍可读，但一枚永远空着的铃铛是骗人的（缺键=开，所以首帧不会闪）。 -->
    <span class="notify-wrap" v-if="App.featureOn('agent')">
      <button class="notify-bell" @click.stop="toggleNotify()" :title="notifyUnread ? ('有 ' + notifyUnread + ' 条未读通知') : '通知'">${Icons.notification}<span class="notify-badge" v-if="notifyUnread > 0" v-text="notifyUnread > 99 ? '99+' : notifyUnread"></span></button>
      <div class="notify-drawer" v-if="notifyOpen" @click.stop>
        <div class="notify-head">
          <span class="notify-title">通知</span>
          <button class="notify-action" v-if="notifyUnread > 0" @click="markAllRead()">全部已读</button>
        </div>
        <div class="notify-list">
          <div v-for="n in notifyItems" :key="n.id" class="notify-item" :class="{unread: !n.read_at}" @click="openNotify(n)">
            <div class="notify-item-title" v-text="n.title"></div>
            <div class="notify-item-body" v-text="n.body"></div>
            <div class="notify-item-time" v-text="fmtNotifyTime(n.created_at)"></div>
          </div>
          <div class="notify-empty" v-if="!notifyItems.length">还没有通知</div>
        </div>
      </div>
    </span>
    <template v-if="App.role==='super_admin' || (App.tenant_ids && App.tenant_ids.length > 1)">
      <span class="sb-sep"></span>
      <div class="sb-tenant-switcher" @click.stop="tenantMenuOpen=!tenantMenuOpen; notifyOpen=false">
        <span class="sb-tenant-label"><span style="color:var(--primary)">${Icons.building}</span> {{ tenantName(App.tenant_id) }}</span>
        <span class="sb-tenant-arrow">▾</span>
        <div class="sb-tenant-menu" v-if="tenantMenuOpen" @click.stop>
          <div v-for="t in tenants" :key="t.id" class="sb-tenant-item" :class="{active:t.id===App.tenant_id}" @click.stop="switchTenant(t.id)">
            <span>{{ t.name }}</span>
            <span v-if="App.role==='super_admin'" style="font-size:9px;color:var(--text-dim)">{{ t.user_count }} 用户</span>
          </div>
          <div class="sb-tenant-menu-footer" v-if="App.role==='super_admin'">
            <a href="/user?tab=spaces" style="display:flex;align-items:center;gap:4px;">${Icons.cube}管理空间</a>
          </div>
        </div>
      </div>
    </template>
  </div>`,
});

/* SchemaPanel */
app.component('schema-panel', {
  data() { return { Icons, search:'', convSearch:'', expanded:{}, renamingId:null, renameTitle:'', showExport:false, previewOpen:false, previewData:null, previewLoad:false, previewName:'' }; },
  methods: {
    toggle(id) { this.expanded[id] = !this.expanded[id]; if(this.expanded[id]){const t=this.filtered[id];if(t)Q.loadProfiles(t.name);} },
    showER() { ERModal.schema=Q.schema; ERModal.open=true; setTimeout(()=>ERModal.render(),300); },
    async previewTable(t) {
      this.previewLoad=true; this.previewName=t.name;
      try {
        // 带 _dsQuery 限定到当前库（多库时 db_names 逗号分隔，单库时 db_name）
        const r=await fetch('/api/v1/schema/preview/'+encodeURIComponent(t.name)+(Q._dsQuery()||''));
        if (r.ok) { this.previewData=await r.json(); this.previewOpen=true; }
        else { Q.toast('加载失败','error'); }
      } catch(e) { Q.toast('网络错误','error'); }
      this.previewLoad=false;
    },
    expandAll() { Q.schema.forEach((_,i) => this.expanded[i] = true); },
    /* 左栏「库」下拉：'__multi__' 是多库态的显示占位，重选它不算切换（多选仍走工具栏勾选） */
    onDbPick(v) { if (v === '__multi__') return; Q.switchDb(v); },
    collapseAll() { this.expanded = {}; },
    /* 🔴 当前**没有入口**：全仓只有这一处定义，模板里没人调它。改成两击而不是直接删掉，是为了
       不在仓里留一份原生 confirm 的样板（回归闸扫到就会红）；要么补一个入口（比如对话区右键菜单），
       要么另开一单把它清掉 —— 但别再把原生 confirm 写回来。 */
    async clearAllConvs() { if(!Q.armDelete('convs'))return; await fetch('/api/v1/conversations',{method:'DELETE'}); Q.currentConvId=null; Q.messages=[]; Q.currentResult=null; await Q.loadConversations(); Q.toast('已清空','success'); },
    startRename(c) { this.renamingId=c.id; this.renameTitle=c.title||''; this.$nextTick(()=>{const inp=this.$el.querySelector('input');if(inp){inp.focus();inp.select();}}); },
    async finishRename(id) { if(!this.renameTitle.trim()||this.renamingId!==id){this.renamingId=null;return;} try{await fetch('/api/v1/conversations/'+id,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:this.renameTitle.trim()})});await Q.loadConversations();Q.toast('已重命名','success');}catch(e){} this.renamingId=null; },
  },
  computed: {
    filtered() { if (!this.search) return Q.schema; const q = this.search.toLowerCase(); return Q.schema.filter(t => t.name.toLowerCase().includes(q) || (t.columns||[]).some(c => c.name.toLowerCase().includes(q))); },
    filteredConvs() { const q = (this.convSearch || '').toLowerCase(); if (!q) return Q.conversations; return Q.conversations.filter(c => (c.title||'新对话').toLowerCase().includes(q)); },
    // 多库模式在 t.db_name 变化处插入库分组头；单库（db_name 为空）无分组头，外观不变
    schemaRows() {
      const rows = [];
      let lastDb = null;
      this.filtered.forEach((t, i) => {
        const db = t.db_name || '';
        if (db && db !== lastDb) rows.push({ type:'hdr', db });
        lastDb = db;
        rows.push({ type:'tbl', t, idx: i });
      });
      return rows;
    },
  },
  template: `<aside id="sidebar" :class="{closed:!App.sidebarOpen}">
    <div class="side-section conv"><div class="side-header"><span style="display:inline-flex;align-items:center;gap:5px">${Icons.chat} 对话</span><span><button class="btn-icon" @click.stop="showExport=!showExport" title="导出对话">${Icons.export}</button><div v-if="showExport" class="export-popover"><div class="export-item" @click.stop="Q.exportConv('md');showExport=false"><span class="export-fmt">MD</span> Markdown</div><div class="export-item" @click.stop="Q.exportConv('json');showExport=false"><span class="export-fmt">{ }</span> JSON</div></div><button class="btn-icon" @click="Q.newConversation()" title="新建对话">${Icons.plus}</button></span></div>
      <input class="conv-search" v-model="convSearch" placeholder="搜索对话..." autocomplete="off" name="conv-search" data-lpignore="true" @keydown.escape="convSearch=''">
      <div class="conv-list"><div v-if="!filteredConvs.length" class="empty-state">{{ Q.conversations.length?'无匹配对话':'暂无对话' }}</div>
        <div v-for="c in filteredConvs" :key="c.id" class="conv-item" :class="{active:c.id===Q.currentConvId}" @click="Q.switchConversation(c.id)"><span class="title" v-if="renamingId!==c.id" @dblclick.stop="startRename(c)">{{ c.title||'新对话' }}</span><input v-else v-model="renameTitle" @keydown.enter.prevent="finishRename(c.id)" @keydown.escape="renamingId=null;renameTitle=''" style="flex:1;font-size:11px;padding:2px 4px;border:1px solid var(--primary);border-radius:3px;outline:none;background:var(--bg);color:var(--text)"><span class="count">{{ c.turn_count }}轮</span><span style="font-size:9px;color:var(--text-dim);margin-left:4px">{{ (c.updated_at||c.created_at||'').slice(0,10) }}</span><button class="del" :class="{'arm-on': Q.delArm==='conv:'+c.id}" @click.stop="Q.deleteConversation(c.id)" :title="Q.delArm==='conv:'+c.id ? '再点一次确认删除' : '删除对话'"><span v-if="Q.delArm==='conv:'+c.id" class="arm-txt">确认删除</span><span v-else>${Icons.trash}</span></button></div>
      </div>
    </div>
    <div class="side-divider" @mousedown="Q.startResizeY($event)"></div>
    <div class="side-section schema" style="flex:2;display:flex;flex-direction:column;overflow:hidden">
      <div class="side-header"><span style="display:inline-flex;align-items:center;gap:5px">${Icons.table} 表结构</span><button class="btn-icon" @click="Q.reindexSchema()" title="重建索引">${Icons.refresh}</button></div>
      <!-- 页内反馈（⛔ toast）：成功蓝 / 失败红，3 秒后自己消失（见 Q._schemaNotice）。
           图标用 SVG（成功=铃铛、失败=警告），⛔ 不用 ✅/❌ 字符（各系统画出来长得都不一样）。 -->
      <div v-if="Q.schemaNotice" class="schema-notice"
           :style="{color: Q.schemaNoticeOk ? 'var(--primary)' : 'var(--danger)'}">
        <span class="schema-notice-ico" v-html="Q.schemaNoticeOk ? Icons.notification : Icons.warning"></span>
        <span>{{ Q.schemaNotice }}</span>
      </div>
      <div class="schema-dsbar">
        <label class="schema-ds-field" title="切换查询目标数据源：左侧表结构与问答目标一起跟随">
          <select class="schema-ds-select" :value="Q.opts.datasourceId" :disabled="Q.datasourceLoading" @change="Q.selectDs($event.target.value)">
            <option value="">默认数据库</option>
            <option v-for="d in Q.datasources" :key="d.id" :value="d.id">{{ d.name }}</option>
          </select>
        </label>
        <label class="schema-ds-field" v-if="Q.opts.datasourceId && Q._effectiveDatasource() && !Q._effectiveDatasource().db_name" title="选择要加载表结构的数据库（实例级数据源）">
          <span class="schema-ds-label">库</span>
          <select class="schema-ds-select" :value="Q.opts.dbName || ((Q.opts.dbNames && Q.opts.dbNames.length) ? '__multi__' : '')" :disabled="Q.dbLoading" @change="onDbPick($event.target.value)">
            <option value="">{{ Q.dbLoading ? '加载中…' : '请选择数据库' }}</option>
            <option v-if="Q.opts.dbNames && Q.opts.dbNames.length" value="__multi__">已选 {{ Q.opts.dbNames.length }} 个库</option>
            <option v-for="d in Q.databases" :key="d" :value="d">{{ d }}</option>
          </select>
        </label>
      </div>
      <div class="schema-actions"><button @click="expandAll" title="展开全部">${Icons.folder}</button><button @click="collapseAll" title="折叠全部" class="flip-icon">${Icons.folder}</button><button @click="showER" title="表关系图谱">${Icons.link}</button></div>
      <input class="schema-search" v-model="search" placeholder="搜索表或字段...">
      <div class="schema-wrap"><div v-if="Q.schemaLoading" class="empty-state"><span class="spinner"></span></div>
        <div v-if="!Q.schemaLoading && Q.opts.datasourceId && Q._effectiveDatasource() && !Q._effectiveDatasource().db_name && !Q.opts.dbName && !(Q.opts.dbNames && Q.opts.dbNames.length)" class="empty-state" style="font-size:12px;color:var(--text-dim);line-height:1.6">在上方「库」下拉选择一个数据库（或到右上角工具栏勾选多个库），即可加载对应库的表结构</div>
        <template v-for="row in schemaRows" :key="row.type==='hdr' ? 'hdr-'+row.db : row.t.name">
          <div v-if="row.type==='hdr'" class="schema-db-hdr">{{ row.db }}</div>
          <template v-else>
            <div class="table-node" @click="toggle(row.idx)" @dblclick="previewTable(row.t)" :title="'单击展开列 / 双击预览数据'">{{ row.t.name }} <span class="col-count">({{ (row.t.columns||[]).length }})</span></div>
            <div class="col-list" :class="{open:expanded[row.idx]}"><div v-for="c in (row.t.columns||[])" class="col-item" style="cursor:pointer" @click.stop="Q._fillInput('查询 '+row.t.name+' 的 '+c.name)" :title="'查询 '+row.t.name+' 的 '+c.name"><span class="pk" v-if="c.primary_key"><span v-html="Icons.key"></span></span> <span class="col-name">{{ c.name }}</span> <span class="col-note" :class="{own: Q.colNoteOf(row.t,c).own, edit: App.can('masking_config')}" :title="Q.colNoteTitle(row.t,c)" @click.stop="App.can('masking_config') && Q.openColNote(row.t,c)">{{ Q.colNoteOf(row.t,c).text || '—' }}</span> <span class="col-type">{{ c.type }}</span></div></div>
          </template>
        </template>
      </div>
    </div>
    <!-- 字段注释编辑器：就地改一句话。🔴 保存失败**留在弹层里**（写清原因）——
         静默关闭等于告诉用户「存上了」。留空 = 清除自定义，回到库里原生注释。 -->
    <!-- 🔴 从这个弹层里还能再开一个：modal-overlay 统一 z-index:100，DOM 里靠后的画在上面。
         这一块排在「表数据预览」前面，所以必须抬 z-index，否则编辑器被预览层整个盖住（点了像没反应）。
         ⛔ 这段注释里不许出现反引号：模板本身就是一段反引号串，一个反引号就把整串提前闭合。 -->
    <div v-if="Q.colNoteEdit" class="modal-overlay colnote-ov open" @click.self="Q.closeColNote()"><div class="modal-box colnote-box">
      <h2><span style="color:var(--primary)" v-html="Icons.edit"></span> 字段注释 <span class="colnote-ref">{{ Q.colNoteEdit.table }}.{{ Q.colNoteEdit.column }}</span><button class="modal-close" @click="Q.closeColNote()" v-html="Icons.close"></button></h2>
      <textarea class="colnote-input" v-model="Q.colNoteEdit.draft" rows="3" maxlength="500" placeholder="一句话说明这列是什么（会随提示词下发给模型）" @keydown.ctrl.enter.prevent="Q.saveColNote()"></textarea>
      <div class="colnote-db">{{ Q.colNoteEdit.db ? ('库里原生注释：' + Q.colNoteEdit.db) : '库里没有原生注释' }}</div>
      <div class="colnote-err" v-if="Q.colNoteEdit.error">{{ Q.colNoteEdit.error }}</div>
      <div class="colnote-acts"><span class="colnote-hint">留空并保存 = 清除自定义注释，回到库里那条</span><button class="btn btn-ghost" @click="Q.closeColNote()">取消</button><button class="btn btn-primary" :disabled="Q.colNoteEdit.saving" @click="Q.saveColNote()">{{ Q.colNoteEdit.saving ? '保存中…' : '保存' }}</button></div>
    </div></div>
    <div v-if="previewOpen" class="modal-overlay open" @click.self="previewOpen=false"><div class="modal-box" style="max-width:680px;max-height:85vh;overflow-y:auto;padding:0">
      <!-- Header -->
      <div style="display:flex;align-items:center;justify-content:space-between;padding:16px 20px;border-bottom:1px solid var(--border);background:var(--bg);position:sticky;top:0;z-index:1">
        <div style="display:flex;align-items:center;gap:10px">
          <span style="color:var(--primary)" v-html="Icons.database"></span>
          <div>
            <div style="font-weight:700;font-size:16px;color:var(--text)">{{ previewData?.table_name }}</div>
            <div style="font-size:11px;color:var(--text-muted)">{{ previewData?.columns?.length || 0 }} 列{{ previewData?.foreign_keys?.length ? ' · '+previewData.foreign_keys.length+' FK' : '' }}{{ previewData?.sample_count ? ' · '+previewData.sample_count+' 行样例' : '' }}</div>
          </div>
        </div>
        <button class="modal-close" @click="previewOpen=false" style="position:static" v-html="Icons.close"></button>
      </div>
      <div v-if="previewData" style="padding:20px">
        <!-- FK 关联 -->
        <div v-if="previewData.foreign_keys && previewData.foreign_keys.length" style="margin-bottom:20px">
          <div style="font-weight:600;font-size:13px;margin-bottom:8px;display:flex;align-items:center;gap:6px"><span v-html="Icons.link" style="color:var(--primary)"></span> 外键关联</div>
          <div style="display:flex;flex-wrap:wrap;gap:6px">
            <div v-for="fk in previewData.foreign_keys" style="display:inline-flex;align-items:center;gap:6px;padding:5px 10px;background:var(--primary-light);border:1px solid var(--primary);border-radius:6px;font-size:11px">
              <code style="font-weight:600">{{ fk.column }}</code>
              <span style="color:var(--text-muted)">→</span>
              <code style="font-weight:600">{{ fk.referred_table }}</code>
              <span style="color:var(--text-muted)">.</span>
              <code>{{ fk.referred_column }}</code>
            </div>
          </div>
        </div>
        <!-- 列信息 -->
        <div style="margin-bottom:20px">
          <div style="font-weight:600;font-size:13px;margin-bottom:8px;display:flex;align-items:center;gap:6px"><span v-html="Icons.table" style="color:var(--primary)"></span> 列定义</div>
          <table style="width:100%;border-collapse:collapse;font-size:12px;border-radius:8px;overflow:hidden;border:1px solid var(--border)">
            <thead><tr style="background:var(--bg)"><th style="padding:8px 12px;text-align:left;border-bottom:2px solid var(--border);font-weight:600">列名</th><th style="padding:8px 12px;text-align:left;border-bottom:2px solid var(--border);font-weight:600">类型</th><!-- 注释：自定义标注优先，回落库里原生注释；点了就地改 -->
              <th style="padding:8px 12px;text-align:left;border-bottom:2px solid var(--border);font-weight:600">注释</th><th style="padding:8px 12px;text-align:center;border-bottom:2px solid var(--border);font-weight:600;width:60px">必填</th><th style="padding:8px 12px;text-align:center;border-bottom:2px solid var(--border);font-weight:600;width:60px">主键</th></tr></thead>
            <tbody>
              <tr v-for="c in previewData.columns" :key="c.name" style="transition:background .1s" @mouseenter="$event.currentTarget.style.background='var(--bg)'" @mouseleave="$event.currentTarget.style.background=''">
                <td style="padding:6px 12px;border-bottom:1px solid var(--border)"><code style="font-size:12px">{{ c.name }}</code></td>
                <td style="padding:6px 12px;border-bottom:1px solid var(--border)"><span style="display:inline-block;padding:2px 8px;background:var(--bg);border-radius:4px;font-size:11px;color:var(--text-muted);font-family:var(--mono)">{{ c.type }}</span></td>
                <td style="padding:6px 12px;border-bottom:1px solid var(--border);max-width:280px"><span class="colnote-cell" :class="{own: Q.colNoteOf({name:previewName},c).own, edit: App.can('masking_config')}" :title="Q.colNoteTitle({name:previewName},c)" @click.stop="App.can('masking_config') && Q.openColNote({name:previewName},c)">{{ Q.colNoteOf({name:previewName},c).text || '—' }}</span></td>
                <td style="padding:6px 12px;border-bottom:1px solid var(--border);text-align:center"><span v-if="c.nullable === false" v-html="Icons.check" style="color:var(--success)"></span><span v-else style="color:var(--text-dim)">—</span></td>
                <td style="padding:6px 12px;border-bottom:1px solid var(--border);text-align:center"><span v-if="c.primary_key" v-html="Icons.key" style="color:#eab308"></span><span v-else style="color:var(--text-dim)">—</span></td>
              </tr>
            </tbody>
          </table>
        </div>
        <!-- 样例数据 -->
        <div>
          <div style="font-weight:600;font-size:13px;margin-bottom:8px"><span v-html="Icons.chart" style="color:var(--primary)"></span> 数据样例 <span style="font-weight:400;color:var(--text-muted);font-size:11px" v-if="previewData.sample_rows && previewData.sample_rows.length">（前 {{ previewData.sample_count }} 行）</span></div>
          <div v-if="previewData.sample_rows && previewData.sample_rows.length" style="overflow-x:auto;border:1px solid var(--border);border-radius:8px">
            <table style="width:100%;border-collapse:collapse;font-size:12px">
              <thead><tr style="background:var(--bg)"><th v-for="c in previewData.columns" :key="c.name" style="padding:8px 10px;text-align:left;border-bottom:2px solid var(--border);font-weight:600;white-space:nowrap;font-family:var(--mono);font-size:11px">{{ c.name }}</th></tr></thead>
              <tbody>
                <tr v-for="(row,ri) in previewData.sample_rows" :key="ri" style="transition:background .1s" @mouseenter="$event.currentTarget.style.background='var(--bg)'" @mouseleave="$event.currentTarget.style.background=''">
                  <td v-for="(v,ci) in row" :key="ci" style="padding:6px 10px;border-bottom:1px solid var(--border);max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px">
                    <span v-if="v === null" style="color:var(--text-dim);font-style:italic">NULL</span>
                    <code v-else-if="typeof v === 'number'" style="font-size:11px">{{ v }}</code>
                    <span v-else>{{ v }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else style="padding:24px;text-align:center;background:var(--bg);border-radius:8px;color:var(--text-muted);font-size:12px"><span v-html="Icons.alert" style="color:var(--text-muted);margin-right:4px"></span>{{ previewData.sample_error ? ('样例数据加载失败：' + previewData.sample_error) : '表为空或暂无样例数据' }}</div>
        </div>
      </div>
      <div v-if="previewLoad" style="text-align:center;padding:40px"><span class="spinner"></span></div>
    </div></div>
  </aside>`,
});

/* 模块未开通 —— 数据问答整页空态（① §7.3）
 *
 * 🔴 **为什么必须有这一页**：数据问答就是门户主壳 `/` 本身，**没有入口可以隐藏**。
 * D3（超管不豁免）之下，关掉 nl2sql 后连平台方自己进来也是满屏 403 ——
 * 没有这一页，看起来就是「系统坏了」，而不是「这个空间没买这个模块」。
 *
 * ⚠️ **没有直接复用 `welcome-view`**：那个组件里有示例卡片（点了直接 `Q.doQuery()`）、
 * 「大家都在问」热词（点了也直发），全是**对话入口**；而本页的要求恰恰是「不给对话入口」。
 * 复用的是它的**样式类**（`.welcome*`）与视觉形态，不是它的行为。
 * 表单式的「去开通」入口也刻意不给 —— 开关是超管在「系统配置 → 空间管理」里改的，
 * 普通用户点了只会拿到 403。
 */
app.component('module-off-view', {
  computed: {
    otherModules() {
      const out = [];
      if (App.featureOn('crawl')) out.push({href: '/crawl', label: '爬虫采集'});
      if (App.featureOn('extraction')) out.push({href: '/extraction', label: '智能提取'});
      // 智能调度也列进来：这个空态页的语义是「**其他**你还能用的模块」，
      // 空间开没开 agent 与 nl2sql 开没开是两件事（没有 nl2sql 时 agent 仍可对话，
      // 只是没有工具 —— 见 frontend-agent 的 toolsNote 提示）。不列就是漏报。
      if (App.featureOn('agent')) out.push({href: '/agent', label: '智能调度'});
      if (App.featureOn('investigation')) out.push({href: '/investigation', label: '智能研判'});
      return out;
    },
  },
  // 外层自己撑满 #main 并居中：`.welcome` 本身只是 max-width + auto 边距，
  // 原本靠 `#chat` 的 flex 布局定位；这里没有 #chat，得自己给一个居中容器。
  template: `<div style="flex:1;display:flex;align-items:center;justify-content:center;overflow-y:auto;padding:24px 0">
  <div class="welcome">
    <div class="welcome-hero">
      <video class="welcome-logo" src="/img/octoever_vedio.mp4" muted autoplay playsinline></video>
      <h1>数据问答未开通</h1>
      <p class="welcome-subtitle">当前空间（{{ App.tenant_id }}）未开通「数据问答」模块</p>
    </div>
    <div style="max-width:520px;text-align:center;line-height:1.9;color:var(--text-secondary);font-size:var(--text-base)">
      <p style="margin:0 0 12px">该模块由管理员在「系统配置 → 空间管理」中按空间开通。<br>开通后刷新本页即可使用。</p>
      <p v-if="otherModules.length" style="margin:0;color:var(--text-muted);font-size:var(--text-sm)">
        本空间已开通：
        <a v-for="m in otherModules" :key="m.href" :href="m.href"
           style="color:var(--primary);text-decoration:none;margin:0 4px">{{ m.label }}</a>
      </p>
    </div>
  </div>
  </div>`,
});

/* Welcome */
app.component('welcome-view', {
  data() { return {
    colors: this._shuffle(['#7c3aed','#2563eb','#059669','#d97706','#dc2626','#0891b2','#4f46e5','#b45309']),
    kbChecked: false,   // 知识库列表是否已确认过（区分「确实没有库」与「还没加载完」，免得闪一下引导）
    // RAG 示例**手写**、不从知识库派生：库里的文档内容不可预知，派生只会生成没意义的问题。
    // 点击**只填进输入框、不直接发送** —— RAG 得先选检索范围，且盲发十有八九未命中，
    // 首屏就撞一句「未检索到」是最坏的第一次体验。填进输入框正好把「选库再问」这个流程教出来。
    ragExamples: [
      '这份文件里规定的办理流程是什么',
      '文档中提到的适用条件有哪些',
      '相关规定对时间期限是怎么要求的',
    ],
  }; },
  async mounted() {
    // 启动时 app.js 的 init 已经并发调过一次 Q.loadKbs()；这里只在它还没落地时补一次，
    // 好让 kbReady 的判定有确定结果（否则空态会先渲染「去建库」再跳回示例）。
    if (!Q.kbs.length) { try { await Q.loadKbs(); } catch (e) {} }
    this.kbChecked = true;
  },
  methods: {
    _shuffle(a) { for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]];} return a; },
    focusInput() { const el = document.getElementById('question-input'); if (el) { el.focus(); el.scrollIntoView({behavior:'smooth',block:'center'}); } },
    // 切到 RAG 并只填入问题（不发送）；模式已是 rag 时 setQAMode 幂等。
    fillRag(q) { Q.setQAMode('rag'); Q._fillInput(q); this.focusInput(); },
  },
  computed: {
    kbReady() { const g = Q.kbGroups(); return g.groups.length > 0 || g.root.length > 0; },
    examples() {
      const tables = Q.schema || [];
      const ex = [];
      // 从 schema 中查找表的信息
      const findCol = (typeKeyword) => {
        for (const t of tables) {
          for (const c of t.columns || []) {
            const ct = (c.type||'').toLowerCase();
            const cn = (c.name||'').toLowerCase();
            if (ct.includes(typeKeyword) || cn.includes(typeKeyword)) return {table:t.name, col:c.name};
          }
        }
        return null;
      };
      const hasType = (typeKeyword) => {
        for (const t of tables) {
          for (const c of t.columns || []) {
            if ((c.type||'').toLowerCase().includes(typeKeyword)) return t.name;
          }
        }
        return null;
      };

      // 1. 数值列 → 统计/排名
      const numCol = findCol('decimal') || findCol('int') || findCol('number') || findCol('double') || findCol('float');
      if (numCol) {
        ex.push({q: '统计各分类的' + numCol.col + '总和', d: '按维度汇总 ' + numCol.table + ' 的 ' + numCol.col});
        ex.push({q: '查询' + numCol.table + '中' + numCol.col + '最高的前10条', d: numCol.col + ' 排名分析'});
      }

      // 2. 时间列 → 趋势/范围
      const timeCol = findCol('date') || findCol('time') || findCol('timestamp');
      if (timeCol) {
        ex.push({q: '最近30天' + timeCol.table + '的每日趋势', d: timeCol.col + ' 时间序列分析'});
        ex.push({q: '本月' + timeCol.table + '新增了多少', d: '按' + timeCol.col + '筛选本月数据'});
      }

      // 3. 多表 → JOIN 关联
      if (tables.length >= 2) {
        for (const t of tables) {
          for (const fk of (t.foreign_keys || [])) {
            if (ex.length < 5) {
              ex.push({q: '关联' + t.name + '和' + fk.referred_table + '查询', d: '通过 ' + fk.column + ' → ' + fk.referred_column + ' JOIN'});
            }
          }
        }
      }

      // 4. 兜底
      if (ex.length < 2 && tables.length) {
        ex.push({q: '查询所有' + tables[0].name, d: '查看 ' + tables[0].name + ' 全表数据'});
        if (tables.length > 1) {
          ex.push({q: '查看' + tables[1].name + '表结构', d: '了解 ' + tables[1].name + ' 有哪些字段'});
        }
      }
      if (ex.length < 3) ex.push({q: '有哪些表', d: '查看数据库表清单'});

      return ex.slice(0, 4);
    },
  },
  template: `<div class="welcome">
    <div class="welcome-hero">
      <video class="welcome-logo" src="/img/octoever_vedio.mp4" muted autoplay playsinline></video>
      <h1>OctoEver Insight</h1>
      <p class="welcome-subtitle">To Touch is to Know. To Grow is to Last.</p>
    </div>
    <div class="welcome-db">
      <span class="welcome-db-dot" :class="App.health.database_connected?'ok':'down'"></span>
      <span v-if="App.health.database_connected">{{ Q.activeDbDialect() }} · {{ Q.activeTableCount() }} 张表 · <em>在线</em></span>
      <span v-else>数据库未连接 <em>· 请检查配置</em></span>
    </div>
    <!-- 两种问法：与输入框上方那组 SQL/RAG 按钮**共用 Q.opts.qaMode**，两处永远同步 -->
    <div class="welcome-modes">
      <button class="welcome-mode-btn" :class="{active: Q.opts.qaMode!=='rag'}" @click="Q.setQAMode('sql')">SQL 问答</button>
      <button class="welcome-mode-btn" :class="{active: Q.opts.qaMode==='rag'}" @click="Q.setQAMode('rag')">RAG 问答</button>
    </div>
    <div v-if="Q.opts.qaMode!=='rag'" class="welcome-mode-note">问<b>数字</b> —— 多少、排名、趋势、对比，自动写成 SQL 查业务库</div>
    <div v-else class="welcome-mode-note">问<b>说法</b> —— 制度、条款、流程、说明，基于知识库文档回答并给出来源</div>

    <!-- SQL：示例仍由真实表结构派生（原有逻辑，未动） -->
    <template v-if="Q.opts.qaMode!=='rag'">
      <div class="welcome-section-title">试试这些 · 查业务库里的数据</div>
      <div class="welcome-cards">
        <div class="welcome-card" v-for="(ex,i) in examples" :key="ex.q" @click="$emit('query',ex.q)" :style="{borderColor:colors[i]+'40'}">
          <span class="welcome-card-dot" :style="{background:colors[i]}"></span>
          <span class="welcome-card-text">{{ ex.q }}</span>
        </div>
      </div>
    </template>

    <!-- RAG：有库才给示例；没库就地引导去建库（这是 RAG 唯一会卡死新人的地方） -->
    <template v-else>
      <template v-if="kbReady">
        <div class="welcome-section-title"><span v-html="Icons.robot"></span> 试试这些 · 从知识库文档里找答案</div>
        <div class="welcome-cards">
          <div class="welcome-card" v-for="(ex,i) in ragExamples" :key="ex" @click="fillRag(ex)" :style="{borderColor:colors[i]+'40'}">
            <span class="welcome-card-dot" :style="{background:colors[i]}"></span>
            <span class="welcome-card-text">{{ ex }}</span>
          </div>
        </div>
        <div class="welcome-rag-hint">点一下只<b>填入</b>输入框、不直接发送 —— 改成你文档里的说法，选好知识库后按 Enter</div>
      </template>
      <div v-else-if="kbChecked" class="welcome-rag-tip">
        <p><b>RAG 问答要先有知识库。</b><br>去「知识库管理」新建一个库并上传文档，回到这里选好库就能问了。</p>
        <a class="welcome-rag-btn" href="/docs"><span v-html="Icons.doc"></span> 去知识库管理</a>
      </div>
    </template>

    <div v-if="Q.hotQueries.length" class="welcome-hot">
      <div class="welcome-section-title"><span v-html="Icons.trending"></span> 大家都在问</div>
      <div class="welcome-hot-chips">
        <span v-for="h in Q.hotQueries.slice(0,6)" :key="h.question" class="welcome-hot-chip" @click="Q._fillInput(h.question);Q.doQuery()">{{ h.question }} <em>{{ h.count }}次</em></span>
      </div>
    </div>
  </div>`,
});

/* Messages */
app.component('msg-question', {
  props: ['text', 'index', 'sql'],
  data() { return { editing: false, editText: '', hover: false, _tick: Date.now() }; },
  mounted() { this._timer = setInterval(() => this._tick = Date.now(), 30000);
    // 触屏无 hover → 动作条常显（桌面 hover 驱动不变）
    if (window.matchMedia('(hover: none), (pointer: coarse)').matches) this.hover = true; },
  beforeUnmount() { clearInterval(this._timer); },
  computed: {
    favorited() { return (Q.favorites||[]).some(f => f.question === this.text); },
    // 「存为指标」要用的是**这条问答产生的那条 SQL**：与 `saveFav` 同一条取法
    // （相邻 result → 历史按问题匹配）。取不到就不出按钮 —— ⛔ 别让它点了才发现没 SQL。
    metricSql() {
      const resultMsg = (this.index != null) ? Q.messages[this.index + 1] : null;
      const data = (resultMsg && resultMsg.type === 'result') ? resultMsg.data : null;
      if (data && data.sql) return data.sql;
      if (this.sql) return this.sql;
      const match = (Q.history || []).find(e => e.question === this.text || e.question?.endsWith(this.text));
      return (match && match.sql) || '';
    },
    relTime() { void this._tick; const t=Q.messages[this.index]?.time; if(!t) return ''; const d=(Date.now()-new Date(t).getTime())/1000; if(d<60) return 'just now'; if(d<3600) return Math.floor(d/60)+'m ago'; if(d<86400) return Math.floor(d/3600)+'h ago'; return new Date(t).toLocaleDateString('en-US',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}); } },
  methods: {
    startEdit() { this.editText = this.text; this.editing = true; this.$nextTick(() => { const el = this.$el.querySelector('.edit-input'); if (el) { el.focus(); el.select(); } }); },
    // 编辑重问：作为新消息发送（追加到对话末尾，回复在底部出现），不做原地替换
    confirmEdit() { if (!this.editText.trim()) return; this.editing = false; Q._fillInput(this.editText.trim()); Q.doQuery(); },
    cancelEdit() { this.editing = false; },
    // 「⇪ 存为指标」：把这条 SQL 推成 SQL 型指标（口径的正式件，看板/报告能绑它）。
    // 与「☆ 收藏」是两件事：收藏是问题的副本（复现 + 喂 few-shot），指标进全空间指标库。
    toMetric() { if (!this.metricSql) return; Q.openMetricDraft(this.text, this.metricSql); },
    async saveFav() {
      // 立即收藏：点击即同步右侧栏收藏 + 星星变黄（与历史面板状态一致）
      const wasFav = this.favorited;
      const resultMsg = (this.index != null) ? Q.messages[this.index + 1] : null;
      // 相邻消息可能是 result(SQL) / rag(知识库) / chat(闲聊)；都视为可收藏内容
      const data = (resultMsg && resultMsg.type === 'result') ? resultMsg.data : null;
      const cardText = (resultMsg && (resultMsg.type === 'rag' || resultMsg.type === 'chat')) ? resultMsg.text : '';
      let historyId = data?.history_id || '';
      let insight = data?.insight || cardText || '';
      let sql = data?.sql || '';
      let analysisType = data?.analysis_type || (resultMsg && resultMsg.type === 'rag' ? 'rag' : '');
      // 历史里按问题匹配补齐 history_id（覆盖对话回放 / RAG 回答等无相邻 result 的场景）
      if (!historyId) {
        const match = Q.history.find(e => e.question === this.text || e.question?.endsWith(this.text));
        if (match) {
          historyId = match.id || '';
          if (!insight) insight = match.insight || '';
          if (!analysisType) analysisType = match.analysis_type || '';
          if (!sql) sql = match.sql || '';
        }
      }
      const h = {
        question: this.text || '',
        sql,
        favorite: wasFav,
        id: historyId,
        insight,
        followup_questions: data?.followup_questions || [],
        analysis_type: analysisType,
      };
      await Q.toggleFav(h);
    },
  },
  template: `
  <div class="chat-q" :data-mi="index" @mouseenter="hover=true" @mouseleave="hover=false" style="display:flex;flex-direction:column;align-items:flex-end">
    <div v-if="!editing" class="bubble" style="text-align:left" @dblclick="startEdit" title="双击编辑">{{ text }}</div>
    <div v-else style="display:flex;align-items:flex-end;gap:4px;max-width:90%">
      <textarea v-model="editText" @keydown.enter.prevent="confirmEdit" @keydown.escape="cancelEdit" rows="2" :cols="Math.max(30, (text||'').length)" style="padding:8px 14px;border:2px solid var(--primary);border-radius:16px 16px 4px 16px;font-size:13px;font-family:inherit;resize:none;outline:none;background:var(--bg);color:var(--text)"></textarea>
      <div style="display:flex;flex-direction:column;gap:2px">
        <button @click="confirmEdit" title="确认" class="edit-confirm-btn">${Icons.check}</button>
        <button @click="cancelEdit" title="取消" class="edit-cancel-btn">${Icons.close}</button>
      </div>
    </div>
        <div v-if="!editing && hover" class="msg-actions">
      <span v-if="relTime" class="msg-time">{{ relTime }}</span>
      <button @click="startEdit" title="编辑重问" class="msg-act-btn">✎</button>
      <button @click="saveFav" :title="favorited?'取消收藏':'收藏'" class="msg-act-btn" :class="{fav: favorited}">{{ favorited?'★':'☆' }}</button>
      <!-- 门比收藏高一档：指标进全空间字典，能收藏的人不一定能写指标（semantic = 分析师+） -->
      <button v-if="metricSql && App.can('semantic')" @click="toMetric" title="存为业务指标（看板 / 报告可绑）" class="msg-act-btn">⇪</button>
    </div>
  </div>`,
});
/* ── 「存为业务指标」 ────────────────────────────────────────────────────────
   把问答里这条 SQL 推成 SQL 型指标（`source_kind="sql"`）。

   🔴 存之前必须先问一句「这条 SQL 能不能按期跑」（`POST /metrics/sql/suggest`）：
   NL2SQL 生成的 SQL 通常把时间范围写死成字面量，原样存成指标**不会报错**，
   但定期报告每期都会取同一段（`sql_metric.render()` 里那条 400 挡的就是它）。
   改写建议**默认勾上、必须看得见**（面板并排显示「原 SQL / 将保存的 SQL」），
   ⛔ 不静默替换 —— 用户得知道自己存进去的到底是哪一句。

   ⛔ 与「收藏」互不替代：收藏是问题的副本（复现 + few-shot 语料），
   指标是口径的正式件（看板 / 报告的出口）。素材不同、生命周期不同，别合并。
   ─────────────────────────────────────────────────────────────────────── */
/* ⛔ 别在这里写 `Q.metricDraft = null` —— 键声明在 `stores/query-store.js` 的 reactive 字面量里
   （store 键闸门只认那一处；在这里赋值不算声明，首帧 `undefined` = 弹窗静默不开）。
   同理 `Q.metricFolders = []` 也不能在这里初始化。 */

/* 「分组」输入框的候选项 = 本空间**已有**的分组（存储的分组表 + 条目里出现过的分类）。
   它只喂 `<datalist>`，**不是**白名单：手填一个新分组照旧生效（后端允许任意分组名）。
   拉取失败静默留空 —— 候选是便利，⛔ 不该挡住保存。 */
Q.loadMetricFolders = async function() {
  try {
    const r = await fetch('/api/v1/semantic');
    if (!r.ok) return;
    const d = await r.json();
    const seen = [];
    (d.metric_folders || []).forEach(f => { if (f && !seen.includes(f)) seen.push(f); });
    (d.metrics || []).forEach(m => { if (m.category && !seen.includes(m.category)) seen.push(m.category); });
    Q.metricFolders = seen;
  } catch (e) { /* 断网/401：候选留空，手填照旧 */ }
};

Q.openMetricDraft = async function(question, sql) {
  const text = (sql || '').trim();
  if (!text) { Q.toast('这条回答没有可用的 SQL', 'error'); return; }
  Q.metricDraft = {
    question: question || '',
    sql: text,
    name: (question || '').slice(0, 200),
    definition: question || '',
    // 语义层**按分组浏览**（`folderItems()` 没选分组就是空）。留空 = 进「未分组」伪分组，
    // 不会丢；但用户下次想找它时，分组写得越具体越好找。
    category: '',
    suggest: null, useRewrite: true,
    loading: true, error: '', saving: false, notice: '',
  };
  // 🔴🔴 **改这份草稿必须走 `Q.metricDraft`（读回来拿到的是 Proxy）**。
  //    Vue 3 的 `reactive` 只跟踪代理上的写：留一个原始对象在手里改，界面**一声不响不更新**；
  //    更糟的是 `Q.metricDraft !== 原始对象` 恒为真 ⇒ 下面每处"用户已关掉"的判断全部误判，
  //    函数提前 return、`finally` 也跳过 ⇒ `loading` 永远是 true ⇒ 保存按钮永远灰着。
  const d = Q.metricDraft;
  Q.loadMetricFolders();                                  // 不 await：候选是便利，不该拖慢弹窗
  try {
    const r = await fetch('/api/v1/metrics/sql/suggest', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.assign({ sql_text: text }, Q._dsBody())),
    });
    const body = await r.json().catch(() => ({}));
    if (Q.metricDraft !== d) return;                       // 这期间用户关掉了
    if (!r.ok) d.error = body.detail || ('取建议失败：HTTP ' + r.status);
    else {
      d.suggest = body;
      // 服务端会**剥掉注释与结尾分号**（词法级，字符串里的不动）⇒ 以它回的那份为准，
      // 否则面板上显示的和真正存进去的差一截（注释看着还在，存进去没了）。
      if (body.sql) d.sql = body.sql;
    }
  } catch (e) {
    if (Q.metricDraft === d) d.error = '取建议失败：' + (e.message || e);
  } finally {
    if (Q.metricDraft === d) d.loading = false;
  }
};

Q.saveMetricDraft = async function() {
  const d = Q.metricDraft;
  if (!d || d.saving) return;
  const name = (d.name || '').trim();
  if (!name) { d.error = '指标名称不能为空'; return; }
  // 保存的**就是面板上显示的那份**（`finalSql` 与这里的判据必须逐字一致）
  const sql = (d.useRewrite && d.suggest && d.suggest.rewritten) ? d.suggest.rewritten : d.sql;
  d.saving = true; d.error = ''; d.notice = '';
  try {
    const r = await fetch('/api/v1/semantic/metrics', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name,
        definition: (d.definition || '').trim(),
        // ⛔ 别省 `category`：语义层按分组浏览，没有分组的老条目要靠左栏「未分组」才找得到，
        // 但没人愿意去那里找自己刚存的东西（用户报过「保存之后没有搜索到」）。
        category: (d.category || '').trim().slice(0, 50),
        source_kind: 'sql',
        sql_text: sql,
        published: true,
      }),
    });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) { d.error = body.detail || ('保存失败：HTTP ' + r.status); return; }
    // 保存成功必须**告诉人去哪儿看**：语义层是按分组浏览的，只说「已存为指标」
    // 等于让用户自己猜（2026-10-30 用户报「保存之后没有搜索到」）。
    const where = '（语义层配置 › 业务指标 › ' + ((d.category || '').trim() || '未分组') + '）';
    d.notice = body.pending
      ? '已提交，等审核通过后才会进指标库'
      : '已存为指标：' + name + where;
    setTimeout(() => { if (Q.metricDraft === d) Q.metricDraft = null; }, 1400);
  } catch (e) {
    d.error = '保存失败：' + (e.message || e);
  } finally {
    d.saving = false;
  }
};

app.component('to-metric-modal', {
  data() { return {}; },
  computed: {
    d() { return Q.metricDraft; },
    canRewrite() { const s = this.d && this.d.suggest; return !!(s && s.rewritten); },
    // 🔴 面板上「将保存的 SQL」与 `Q.saveMetricDraft` 里那份必须同源 —— 改一处忘另一处
    // 就是"看着改了、存进去还是老的"那类静默错。
    finalSql() {
      const d = this.d; if (!d) return '';
      return (d.useRewrite && d.suggest && d.suggest.rewritten) ? d.suggest.rewritten : d.sql;
    },
    windowCount() { const s = this.d && this.d.suggest; return (s && s.windows && s.windows.length) || 0; },
    notes() { const s = this.d && this.d.suggest; return (s && s.notes) || []; },
    hardLimit() { const s = this.d && this.d.suggest; return (s && s.limit) || 0; },
  },
  methods: {
    close() { if (!this.d || !this.d.saving) Q.metricDraft = null; },
    save() { Q.saveMetricDraft(); },
  },
  template: `
  <div class="modal-overlay" :class="{open: !!Q.metricDraft}" @click.self="close">
    <div v-if="Q.metricDraft" class="modal-box" style="max-width:760px;max-height:84vh;overflow-y:auto;display:flex;flex-direction:column;gap:8px">
      <h2><span class="h2-ico" v-html="Icons.tag"></span> 存为业务指标 <button class="modal-close" @click="close">✕</button></h2>
      <div style="font-size:11px;color:var(--text-muted);line-height:1.7">
        存进指标库后，<b>看板</b>与<b>报告</b>都能绑这条口径，定期报告也按它出数。<br>
        「☆ 收藏」只留一条问答记录（还会进问法语料），两者互不影响。
      </div>

      <label style="font-size:11px;color:var(--text-muted)">指标名称</label>
      <input v-model="Q.metricDraft.name" maxlength="200" placeholder="例如：近 30 天跨表销售额"
             style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text)">
      <label style="font-size:11px;color:var(--text-muted)">分组（语义层的左栏按它归类）</label>
      <!-- ⛔ 别改成原生 select：下拉弹层在带 overflow 的弹窗里会被裁掉（本仓踩过，
           见角色那一栏的注释）。用 datalist 同「责任人」那一栏：候选可选、也能手填新分组。 -->
      <input v-model="Q.metricDraft.category" list="to-metric-folder-opts" maxlength="50"
             placeholder="留空 ⇒ 未分组；也可选已有分组或手填新的"
             style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text)">
      <datalist id="to-metric-folder-opts"><option v-for="f in Q.metricFolders" :key="f" :value="f"></option></datalist>
      <span style="font-size:9px;color:var(--text-dim);margin-top:-4px">候选 = 本空间已有的分组；留空保存则进「未分组」</span>
      <label style="font-size:11px;color:var(--text-muted)">口径说明（可选，写给人看）</label>
      <textarea v-model="Q.metricDraft.definition" rows="2"
                style="font-family:inherit;font-size:12px;padding:6px 8px;border:1px solid var(--border);border-radius:4px;resize:vertical;background:var(--bg);color:var(--text)"></textarea>

      <div v-if="Q.metricDraft.loading" style="font-size:11px;color:var(--text-muted)">正在看这条 SQL 能不能按期出数…</div>

      <div v-else-if="canRewrite" style="border:1px solid var(--primary);border-radius:6px;padding:8px 10px;background:var(--primary-light)">
        <label style="display:flex;align-items:flex-start;gap:8px;font-size:12px;color:var(--text);cursor:pointer">
          <input type="checkbox" v-model="Q.metricDraft.useRewrite" style="margin-top:2px">
          <span>把 <b>{{ windowCount }}</b> 段写死的时间范围换成
            <code v-pre>{{start}}</code> / <code v-pre>{{end}}</code>（推荐）
            <div style="font-size:11px;color:var(--text-muted);line-height:1.6;margin-top:2px">
              不换的话，这条口径每一期都会取同一段日期 —— 数字看着正常，但永远不会变。
            </div>
          </span>
        </label>
      </div>

      <div v-if="hardLimit" style="font-size:11px;color:var(--warning,#d97706)">
        这条 SQL 自带 <b>LIMIT {{ hardLimit }}</b>：它会跟着进每一期结果，行多了会被截断。
      </div>
      <div v-for="(n,i) in notes" :key="'n'+i" style="font-size:11px;color:var(--text-muted)">· {{ n }}</div>

      <label style="font-size:11px;color:var(--text-muted)">将保存的 SQL</label>
      <pre style="margin:0;padding:8px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);font-family:var(--mono);font-size:11px;white-space:pre-wrap;word-break:break-all;max-height:150px;overflow:auto">{{ finalSql }}</pre>
      <details v-if="canRewrite && Q.metricDraft.useRewrite">
        <summary style="font-size:11px;color:var(--text-muted);cursor:pointer">看原 SQL（生成时的那份）</summary>
        <pre style="margin:6px 0 0;padding:8px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text-dim);font-family:var(--mono);font-size:11px;white-space:pre-wrap;word-break:break-all;max-height:150px;overflow:auto">{{ Q.metricDraft.sql }}</pre>
      </details>

      <div v-if="Q.metricDraft.error" style="font-size:12px;color:var(--danger);line-height:1.6">{{ Q.metricDraft.error }}</div>
      <div v-if="Q.metricDraft.notice" style="font-size:12px;color:var(--success);line-height:1.6">{{ Q.metricDraft.notice }}</div>

      <div style="display:flex;gap:8px;justify-content:flex-end">
        <button class="btn btn-sm btn-ghost" @click="close" :disabled="Q.metricDraft.saving">取消</button>
        <button class="btn btn-sm btn-primary" @click="save" :disabled="Q.metricDraft.saving || Q.metricDraft.loading">
          <span v-if="Q.metricDraft.saving" class="icon-spin" v-html="Icons.loading"></span>
          {{ Q.metricDraft.saving ? '保存中…' : '存为指标' }}
        </button>
      </div>
    </div>
  </div>`,
});

app.component('msg-loading', {
  props:['stage','text','stages','procVersion','rag'],
  data() { return { pinned: true }; },
  methods: {
    onScroll() {
      const el = this.$refs.panel;
      if (!el) return;
      // 距底部 <40px 视为钉在底部（自动滚动），否则暂停跟随让用户翻阅
      this.pinned = (el.scrollHeight - el.scrollTop - el.clientHeight) < 40;
    },
    scrollToBottom() {
      const el = this.$refs.panel;
      if (el) el.scrollTop = el.scrollHeight;
    },
    stepCap(b) {
      // RAG 独立语义 id（rag_*）→ 用标签表文案；SQL 沿用原数字前缀
      if (typeof b.id === 'string' && b.id.indexOf('rag_') === 0) return (b.label || b.id);
      return 'Step ' + b.id + ':';
    },
  },
  watch: {
    procVersion() {
      if (!this.pinned) return;
      this.$nextTick(() => this.scrollToBottom());
    },
  },
  mounted() { this.$nextTick(() => this.scrollToBottom()); },
  template: `<div class="chat-a" :class="{ 'chat-rag': rag }">
    <div class="proc-panel" ref="panel" @scroll="onScroll">
      <div class="proc-head">
        <span class="spinner"></span> <span class="proc-title">{{ text||'AI 正在处理...' }}</span>
      </div>
      <div v-if="stages && stages.length" class="proc-body">
        <template v-for="b in stages" :key="b.id">
          <div v-for="(l,li) in b.lines" :key="'l'+li" class="proc-line"><span class="proc-step">{{ stepCap(b) }}</span> {{ l }}</div>
          <div v-if="b.reasoning" class="proc-reasoning"><span class="proc-tag"><span v-html="Icons.thinking"></span></span> {{ b.reasoning }}</div>
          <div v-if="b.text" class="proc-output"><span class="proc-tag">▸</span> <code>{{ b.text }}</code></div>
        </template>
      </div>
    </div>
  </div>`
});
app.component('msg-error', { props:['text'], template: `<div class="error-box"><strong><span v-html="Icons.error"></span> 请求失败</strong><br>{{ text }}</div>` });
app.component('msg-chat', { props:['text'], template: `<div class="chat-a chat-card">
  <div class="chat-card-head"><span class="hd-ico" v-html="Icons.robot"></span><span>AI 助手</span></div>
  <div class="chat-card-body md-body" v-html="md(text)"></div>
</div>` });
app.component('msg-rag', {
  props:['text','snippets','reliability','selfCheck','totalElapsedMs'],
  data(){ return { snipOpen:false, expanded: new Set() }; },
  methods:{
    toggleSnip(i){ if(this.expanded.has(i)) this.expanded.delete(i); else this.expanded.add(i); },
    relBadge(){  // 可靠性徽标：按后端判定展示 🟢可靠 / 🟡需核实 / ⚪仅供参考
      const r = this.reliability;
      if(!r || !r.level) return null;
      const m = { high:{label:'可靠'}, medium:{label:'需核实'}, low:{label:'仅供参考'} }[r.level];
      if(!m) return null;
      return { label:m.label, cls:r.level, score:r.score, basis:r.basis, reason:r.reason };
    },
    srcLabel(s){ return s.source === 'rerank' ? '精排' : (s.source || 'vector'); },
    checkText(){  // 自检摘要：依据召回 + 置信度 + 引用片段
      const c = this.selfCheck;
      if(!c) return '';
      const parts = [];
      if(c.grounded) parts.push('依据召回:' + c.grounded);
      if(typeof c.confidence === 'number') parts.push('置信度 ' + Math.round(c.confidence*100) + '%');
      if(c.used && c.used.length) parts.push('引用片段 ' + c.used.join(','));
      return parts.join(' · ');
    },
    snipSrcSummary(){  // 召回片段去重后的来源文档摘要（头部行展示，替代独立来源卡片）
      const names = [];
      for (const s of (this.snippets || [])) {
        if (s.doc_name && names.indexOf(s.doc_name) === -1) names.push(s.doc_name);
      }
      if (names.length <= 2) return names.join('、');
      return names.slice(0, 2).join('、') + ` 等 ${names.length} 个文档`;
    },
  },
  template: `<div class="chat-a chat-card chat-rag">
  <div class="chat-card-head">
    <span class="hd-ico" v-html="Icons.robot"></span><span>知识库问答</span>
    <span v-if="totalElapsedMs" class="badge time" title="总耗时"><span v-html="Icons.clock"></span>{{ (totalElapsedMs/1000).toFixed(2) }}s</span>
    <span v-if="relBadge()" class="rag-reliability" :class="'rl-'+relBadge().cls" :title="relBadge().reason">
      <span class="rl-dot" v-html="Icons.dot"></span>{{ relBadge().label }}
      <span v-if="relBadge().score" class="rl-score">· {{ relBadge().basis === 'rerank' ? '精排' : '相似度' }} {{ relBadge().score.toFixed(2) }}</span>
    </span>
  </div>
  <div class="chat-card-body md-body" v-html="md(text)"></div>
  <div v-if="checkText()" class="rag-selfcheck" :title="selfCheck && selfCheck.reason">
    <span class="sc-item"><span class="sc-ico" v-html="Icons.search"></span>{{ checkText() }}</span>
    <span v-if="selfCheck && selfCheck.reason" class="sc-reason">{{ selfCheck.reason }}</span>
  </div>
  <div v-if="snippets && snippets.length" class="rag-snippets">
    <div class="rag-snippets-head" @click="snipOpen=!snipOpen" :title="'来源文档：' + snipSrcSummary()">
      <span class="rag-caret">{{ snipOpen ? '▾' : '▸' }}</span>
      <span class="rag-snip-title"><span class="rag-snip-ico" v-html="Icons.folderOpen"></span><span>召回片段（{{ snippets.length }}）</span></span>
      <span class="rag-snip-src">· 来源：{{ snipSrcSummary() }}</span>
    </div>
    <div v-show="snipOpen" class="rag-snippets-body">
      <div v-for="(s,i) in snippets" :key="i" class="rag-snippet" :class="{open: expanded.has(i)}">
        <div class="rag-snippet-head" @click="toggleSnip(i)">
          <span class="rag-caret">{{ expanded.has(i) ? '▾' : '▸' }}</span>
          <span class="rag-snippet-doc"><span class="rag-snippet-doc-ico" v-html="Icons.doc"></span><span class="rag-snippet-doc-name">{{ s.doc_name }}</span></span>
          <span class="rag-snippet-chunk">#{{ s.chunk_index }}</span>
          <span class="rag-snippet-src">{{ srcLabel(s) }}</span>
          <span class="rag-snippet-score" :title="s.source === 'rerank' ? '精排分' : '检索分'">{{ Math.round((s.score||0)*100) }}%</span>
        </div>
        <div v-show="expanded.has(i)" class="rag-snippet-text">{{ s.text }}</div>
      </div>
    </div>
  </div>
</div>` });

/* Scroll-to-bottom FAB + auto-scroll */
app.component('scroll-bottom-fab', {
  data() { return { show: false }; },
  methods: {
    check() {
      if (!this._el) this._el = document.getElementById('chat');
      if (!this._el) return;
      const dist = this._el.scrollHeight - this._el.scrollTop - this._el.clientHeight;
      this._lastDist = dist;
      this.show = dist > 200;
    },
    autoScrollIfNearBottom() {
      if (!this._el) this._el = document.getElementById('chat');
      if (!this._el) { this.check(); return; }
      // _lastDist 记录的是 DOM 变化前的距离；首次加载/发查询时为 undefined
      if (this._lastDist == null || this._lastDist <= 200) {
        this._el.scrollTo({ top: this._el.scrollHeight, behavior: 'instant' });
        this.show = false;
      } else {
        this.show = true;
      }
    },
    scrollToBottom() {
      const el = this._el || document.getElementById('chat');
      if (el) { el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' }); this.show = false; }
    },
  },
  mounted() {
    this._el = document.getElementById('chat');
    if (this._el) {
      this._el.addEventListener('scroll', this.check, { passive: true });
      this._el.addEventListener('wheel', this.check, { passive: true });
      this.$nextTick(() => this.check());
    }
    // 内容变化时：近底部自动跟滚，远离底部显示 FAB
    this._observer = new MutationObserver(() => { this.$nextTick(() => this.autoScrollIfNearBottom()); });
    if (this._el) this._observer.observe(this._el, { childList: true, subtree: true });
    this._timer = setInterval(() => {
      if (!this._el) this._el = document.getElementById('chat');
      if (this._el && this._el.scrollHeight > 0) { this.check(); }
    }, 800);
  },
  beforeUnmount() {
    if (this._el) {
      this._el.removeEventListener('scroll', this.check);
      this._el.removeEventListener('wheel', this.check);
    }
    if (this._observer) this._observer.disconnect();
    if (this._timer) clearInterval(this._timer);
  },
  template: `<button v-show="show" class="scroll-bottom-fab" @click="scrollToBottom" title="回到底部"><span class="sb-fab-circle"></span></button>`,
});

/* 悬停问句条（2026-10-25）：回答太长、自己那一问被滚出上沿时，把它钉在消息区上沿。
   **SQL 问答与 RAG 问答共用这一份** —— 两种模式是同一个 `#chat`（`qaMode` 只换回答组件），
   用户气泡都是 `msg-question`，所以不需要各做一遍。

   判据（两件都要，逐条与智能调度屏 `ChatView.syncPinnedQ` 相同）：
     ① 那一问**整条越过上沿**（`bottom <= 视口上沿`）；
     ② 视野里**没有别的问句露着头** —— 下一个还没越过的气泡若 `top < 视口下沿`，一条都不钉。
   第二件不是可省的礼貌：读长回答时**下一问**常正在底下露头，只按"最靠上可见"会把它换上去，
   而用户还没读到。

   ⚠️ 挂 `#main`（`position:relative`），⛔ 别放进 `#chat` —— 那是滚动容器，绝对定位的孩子会
   跟着消息一起滚走（`scroll-bottom-fab` 吃过这个亏，index.html 上有整段注释）。
   ⛔ 显隐走 `v-show` 不是 `v-if`：滚动中它会反复出现/消失，`v-if` 每次都要插/删 DOM，
   上沿高度在挂卸之间跳，正在读的字会抖。

   `MutationObserver` 不是为了好看：流式追加、切会话、载入历史都会换掉气泡；判据纯从当前
   DOM 现算 ⇒ 重跑一次就自然归零（旧气泡已卸载），**不需要**单独的"切线程清空"。
   侧栏收放改的是 `#chat` 的**宽度** ⇒ 气泡换行变高、位置变，但**不触发 scroll** ⇒ 再挂一个
   `ResizeObserver`。三处回调统一走 `schedule()`（rAF 去重），否则流式期间每个 token 一次
   `getBoundingClientRect`，每次都要强制布局。 */
app.component('pinned-question', {
  data() { return { text: '', mi: -1 }; },
  methods: {
    sync() {
      const el = this._el || (this._el = document.getElementById('chat'));
      if (!el) return;
      const box = el.getBoundingClientRect();
      let mi = -1;
      for (const n of el.querySelectorAll('.chat-q')) {
        const r = n.getBoundingClientRect();
        if (r.bottom > box.top + 1) {          // ① 这一问还没整条滚出上沿 ⇒ 到此为止
          if (r.top < box.bottom) mi = -1;     // ② 而且它本身还在视野里 ⇒ 一条都不钉
          break;
        }
        mi = Number(n.dataset.mi);             // 已整条越过 ⇒ 先记下，继续往上找
      }
      this.mi = mi;
      const m = mi >= 0 ? this.Q.messages[mi] : null;
      this.text = (m && m.text) || '';
    },
    schedule() {
      if (this._raf) return;
      this._raf = requestAnimationFrame(() => { this._raf = 0; this.sync(); });
    },
    jump() {
      if (this.mi < 0) return;
      const n = document.querySelector(`#chat .chat-q[data-mi="${this.mi}"]`);
      if (n) n.scrollIntoView({ behavior: 'smooth', block: 'start' });
      // 不手动收条：滚过去之后气泡自己进入视野，`sync` 会算出 -1 —— 与调度屏同一条纪律
    },
  },
  mounted() {
    const el = document.getElementById('chat');
    if (!el) return;
    this._el = el;
    this._onScroll = () => this.schedule();
    el.addEventListener('scroll', this._onScroll, { passive: true });
    this._mo = new MutationObserver(() => this.schedule());
    this._mo.observe(el, { childList: true, subtree: true });
    if (window.ResizeObserver) { this._ro = new ResizeObserver(() => this.schedule()); this._ro.observe(el); }
    this.schedule();
  },
  beforeUnmount() {
    if (this._el && this._onScroll) this._el.removeEventListener('scroll', this._onScroll);
    if (this._mo) this._mo.disconnect();
    if (this._ro) this._ro.disconnect();
    if (this._raf) cancelAnimationFrame(this._raf);
  },
  template: `<button v-show="text" class="pinned-q" @click="jump" :title="text + '（点一下回到这一问）'">
    <span class="pq-mark">问</span><span class="pq-text">{{ text }}</span>
  </button>`,
});

/* HelpCenter — 产品文档入口：右下角常驻 FAB + 右侧滑出抽屉（产品逻辑 / 使用手册 / 接口文档 / 技术架构）

   为什么是**抽屉**而不是独立页面：抽屉一个路由都不用加。走独立页要同时改
   `main.py` 的 `_PAGES` 和 `middleware/tenant.py` 的 `_PUBLIC_EXACT`，漏一处就是 401 白屏。
   抽屉方案下本轮**零 .py 改动**，也不需要重启服务。

   正文放 `static/help/*.md` 由 fetch 取，不走 JS 模板字面量 —— 那里面有 markdown 的代码围栏
   反引号，每次人工编辑都要转义，且写错就是**整站白屏**。放独立 .md 后文档故障半径只剩抽屉内部。
   `cache:'no-cache'`：`_cache_version()` 只扫 js/css，改 .md 不会顶 `?v=`，靠 ETag 重验证拿新内容。

   🔴 抽屉用 `v-if` 而不是常驻 + `.open` 类：v-if 让它的模板**首次打开时才编译**，
   模板万一写错只坏抽屉、不会波及首页。代价是没有退场动画，用 @keyframes 只做进场。

   渲染与样式全部复用既有的：正文交给全局 `md()`（app.js 的 app.mixin，底层 renderMarkdown
   = marked + DOMPurify + highlight.js，依赖已在 index.html 就位），排版交给 `.md-body`
   （css/app.css 里那套完整的 markdown 样式，含暗色覆盖）—— 本组件不新增一行正文样式。 */
// 产品文档 FAB 的位置记忆键。存的是 `{ side, y }` —— 按钮**永远贴左/右某一侧**，
// 用户能定的只有「靠哪边」和「纵向多高」，横向没有自由度，所以不存 x。
// 与其它 nl2sql_* 键同族；拖过才写，没拖过不存在这个键。
const HELP_FAB_POS_KEY = 'nl2sql_help_fab_pos';
// 首次引导标记。放 sessionStorage（localStorage 是"这台机器永久"），登出时显式清掉 → 「每次登录后的第一次」。
const HELP_FAB_INTRO_KEY = 'nl2sql_help_fab_intro';

// 位置存档规范化。认不出来的一律回 null（退回 CSS 默认位）——
// 手工改坏的 localStorage 不该把按钮定到 NaN 上，那等于入口消失。
function normalizeFabPos(p, vw) {
  if (!p || typeof p !== 'object' || typeof p.y !== 'number') return null;
  if (p.side === 'left' || p.side === 'right') return { side: p.side, y: p.y };
  // 兼容上一个提交（d25922d）存的自由坐标 { x, y }：按 x 落在哪半屏补出 side，
  // 免得已经拖过一次的用户升级后要再拖一次。
  if (typeof p.x === 'number') return { side: p.x < vw / 2 ? 'left' : 'right', y: p.y };
  return null;
}

// 目录层：给渲染后的正文 HTML 里的 h1–h3 **就地补锚点 id**，同时抽出目录条目。
// 输入输出都是字符串，纯 replace —— 刻意不用 DOMParser：校验脚本在 node 里跑 SSR，
// 那边没有 DOMParser，只有这样浏览器与校验脚本才是**同一份实现**、验的才算数。
// attrs 一并捕获是为了兼容「将来 marked 自己给标题带 id」：那种写法下若只匹配裸 `<h2>`，
// 目录会**静默变空**（比报错更难查）。marked 目前输出的标题是裸标签。
function buildToc(html) {
  const toc = [];
  const out = String(html == null ? '' : html)
    .replace(/<h([1-3])([^>]*)>([\s\S]*?)<\/h\1>/g, function(m, lv, attrs, inner) {
      let id = 'help-h' + toc.length;
      const has = attrs.match(/\sid="([^"]*)"/);
      if (has) id = has[1];                        // 已有 id 就沿用，绝不产出第二个 id
      else attrs += ' id="' + id + '"';
      // 标签文案取纯文本：标题里常带 `代码`，直接写进去会连 <code> 一起显示
      toc.push({ id: id, lv: +lv, label: decodeEntities(inner.replace(/<[^>]*>/g, '')).trim() });
      return '<h' + lv + attrs + '>' + inner + '</h' + lv + '>';
    });
  return { html: out, toc: toc };
}
// &amp; 必须最后替换，否则 "&amp;lt;" 会被二次解码成 "<"
function decodeEntities(s) {
  return String(s).replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'").replace(/&amp;/g, '&');
}

app.component('help-center', {
  data() {
    return {
      TABS: [
        { id: 'product', label: '产品逻辑', file: 'product-logic.md' },
        { id: 'manual',  label: '使用手册', file: 'manual.md' },
        { id: 'api',     label: '接口文档', file: 'api.md' },
        // 🔴 加 tab **必须同时**在下面 docs 里补同 id 的一条：load() 里 `const d = this.docs[id]`
        //    查不到就直接 return，标签会出现、点开永远空白，且一个字都不报错。
        { id: 'arch',    label: '技术架构', file: 'architecture.md' },
      ],
      tab: 'product',
      // 每个 tab 一份独立三态。按需加载 + 记 loaded：切回来不重复 fetch；
      // 失败**不置** loaded，所以切走再回来会自动重试一次，同时保留手动「重试」。
      docs: {
        product: { loading: false, error: '', text: '', loaded: false },
        manual:  { loading: false, error: '', text: '', loaded: false },
        api:     { loading: false, error: '', text: '', loaded: false },
        arch:    { loading: false, error: '', text: '', loaded: false },
      },
      // FAB 位置。**null = 用户没拖过 → 完全不写 inline style，继续吃 CSS 里那条默认位**
      // （右下角贴边、让开 #input-area）。拖过一次才落库、才接管纵向定位。
      pos: (function() {
        try {
          return normalizeFabPos(JSON.parse(localStorage.getItem(HELP_FAB_POS_KEY) || 'null'), window.innerWidth);
        } catch (e) { return null; }
      })(),
      dragging: false,
      // 目录里高亮的那一条（滚动时自动跟）。id 由 buildToc 发；空串 = 还没滚到任何标题。
      activeId: '',
      // 首次引导：完整展示几秒，让人知道右下角有这么个入口，然后自动收起成 1/3。
      intro: false,
    };
  },
  computed: {
    // 兜底空对象：tab 万一指向不存在的 id，模板也不会读到 undefined
    // （渲染期抛错 = 抽屉一片空白，且 prod 版 Vue 把警告剥掉了，现场查不出来）
    cur() { return this.docs[this.tab] || { loading: false, error: '', text: '', loaded: false }; },
    // 正文 HTML + 目录，一次算清（切 tab 才重算）。模板里直接吃 page.html / page.toc，
    // **不再各自调一次 md()** —— 两份渲染结果一旦分叉，锚点 id 就会对不上正文。
    page() { return buildToc(this.cur.text ? this.md(this.cur.text) : ''); },
    // 收起 = 只留靠屏外那 1/3（正好是问号）。三种情况必须完整可见：
    // 抽屉开着（用户正在用）、首次引导期间（要让人看清它是什么）、拖拽中（要跟手）。
    peek() { return !this.App.helpOpen && !this.intro && !this.dragging; },
    dockSide() { return this.pos && this.pos.side === 'left' ? 'left' : 'right'; },
    // 横向锚定交给 CSS（窄屏 media query 与 iOS 安全区照旧管用），这里只管纵向。
    // 🔴 拖拽中必须**同时**清掉 right：fixed 元素 left+right 都设上会横向拉伸；
    //    而且贴边那套 transform 会让实际位置与 left/top 对不上 —— 所以拖拽时也不挂 dock-* 类。
    fabStyle() {
      if (this.dragging) return { left: this.pos.x + 'px', top: this.pos.y + 'px', right: 'auto', bottom: 'auto' };
      if (this.pos) return { top: this.pos.y + 'px', bottom: 'auto' };
      return null;
    },
  },
  methods: {
    async load(id, force) {
      const d = this.docs[id];
      if (!d || (d.loaded && !force)) return;
      const t = this.TABS.filter(x => x.id === id)[0];
      if (!t) return;
      d.loading = true; d.error = ''; d.loaded = false;
      try {
        const r = await fetch('/static/help/' + t.file, { cache: 'no-cache' });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        d.text = await r.text();
        d.loaded = true;
      } catch (e) {
        d.error = (e && e.message) || '网络错误';
      } finally {
        d.loading = false;
      }
      this._syncSoon();
    },
    select(id) {
      this.tab = id;
      this.activeId = '';
      const box = this.$refs.body;
      if (box) box.scrollTop = 0;          // 换一篇就从头看，别继承上一篇的滚动位置
      this.load(id);
    },

    /* ---- 目录层 --------------------------------------------------------------
       目录与正文是**两个各自滚动的栏**，所以跳转不能用 scrollIntoView（它会连带滚外层），
       直接算目标相对滚动容器的偏移。滚动事件比帧密，activeId 用 rAF 节流。 */
    jump(id) {
      const box = this.$refs.body;
      const el = box && box.querySelector('#' + id);
      if (!el) return;
      box.scrollTop = el.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
      this.activeId = id;   // 立刻点亮，不等 scroll 事件回来（否则点完有一帧空窗）
    },
    onBodyScroll() {
      if (this._tick) return;
      this._tick = true;
      requestAnimationFrame(() => { this._tick = false; this._syncActive(); });
    },
    // 停在任何位置都该有一条亮着，而不是等用户先滚一下。抽屉是 v-if 整棵重建、
    // 组件实例却活着 —— 重开时 DOM 已回到顶部而 activeId 还停在上一轮的条目，
    // 所以 openDrawer 与 load 完成各同步一次。
    _syncSoon() { this.$nextTick(() => this._syncActive()); },
    _syncActive() {
      const box = this.$refs.body;
      if (!box) return;
      const top = box.getBoundingClientRect().top;
      let act = '';
      // 最后一个「已越过顶部 16px」的标题 = 当前所在章节
      box.querySelectorAll('.md-body h1[id], .md-body h2[id], .md-body h3[id]').forEach(h => {
        if (h.getBoundingClientRect().top - top <= 16) act = h.id;
      });
      this.activeId = act;
    },

    /* ---- FAB 拖拽 + 位置记忆 --------------------------------------------------
       用 Pointer Events（不是仓库 resize 那套 mousedown+document 监听）：一套代码同时管鼠标与触摸，
       且 setPointerCapture 之后事件天然只来这个元素，不必往 document 上挂监听再摘。
       🔴 纵向必须**始终夹在视口内**：这按钮是产品文档的**唯一入口**，一旦跑到屏幕外就等于功能没了，
          而用户没有别的办法把它弄回来。（横向已由贴边锚定保证，不会跑丢。） */
    _clampTop(y, h) {
      const M = 4;   // 留 4px 缝，别和视口边贴死
      return Math.min(Math.max(M, y), Math.max(M, window.innerHeight - h - M));
    },
    // 拖拽期间按钮是自由的（还没落位），横纵都要夹
    _clampFree(x, y, w, h) {
      const M = 4;
      const maxX = Math.max(M, window.innerWidth - w - M);
      return { x: Math.min(Math.max(M, x), maxX), y: this._clampTop(y, h) };
    },
    _savePos() {
      try {
        if (this.pos) localStorage.setItem(HELP_FAB_POS_KEY, JSON.stringify(this.pos));
        else localStorage.removeItem(HELP_FAB_POS_KEY);
      } catch (e) {}
    },
    onFabDown(e) {
      if (e.button) return;                       // 只认左键 / 触摸，右键不拖
      const r = e.currentTarget.getBoundingClientRect();
      this._drag = { id: e.pointerId, offX: e.clientX - r.left, offY: e.clientY - r.top,
                     sx: e.clientX, sy: e.clientY, w: r.width, h: r.height, moved: false };
      this._noClick = false;   // 每次按下复位：否则上一次拖拽的抑制标记会吃掉这一次的点击
      try { e.currentTarget.setPointerCapture(e.pointerId); } catch (err) {}
    },
    onFabMove(e) {
      const d = this._drag;
      if (!d || d.id !== e.pointerId) return;
      // 3px 阈值：手抖不该被当成拖拽，否则「点一下开抽屉」会偶发失灵
      if (!d.moved && Math.abs(e.clientX - d.sx) < 3 && Math.abs(e.clientY - d.sy) < 3) return;
      d.moved = true; this.dragging = true;
      this.pos = this._clampFree(e.clientX - d.offX, e.clientY - d.offY, d.w, d.h);
      e.preventDefault();
    },
    onFabUp(e) {
      const d = this._drag;
      if (!d || d.id !== e.pointerId) return;
      this._drag = null; this.dragging = false;
      if (!d.moved) return;                       // 没挪动 → 放行 click，照常开抽屉
      this._noClick = true;                       // 拖完抬手浏览器会补一个 click，必须吃掉
      // 落位：按**药丸中心**落在哪半屏决定贴哪边（"拖到哪边就贴哪边"），纵向保留用户拖到的高度。
      // 这里直接用拖拽期间累计的 free 坐标，不去读 DOM —— 同一 tick 里 DOM 还没 patch，
      // getBoundingClientRect 拿到的会是旧布局。
      const free = this.pos;
      this.pos = {
        side: (free.x + d.w / 2) < window.innerWidth / 2 ? 'left' : 'right',
        y: this._clampTop(free.y, d.h),
      };
      this._savePos();
    },
    onFabResize() {                               // 窗口变小后，存档的纵向高度可能已在视口外
      if (!this.pos) return;                      // 没拖过 → 纵向是 CSS 管的 bottom:96px，不用管
      const h = this.$refs.fab ? this.$refs.fab.getBoundingClientRect().height : 36;
      this.pos = { side: this.pos.side, y: this._clampTop(this.pos.y, h) };
      this._savePos();
    },

    // 打开抽屉：先亮出抽屉（loading 态立刻可见），再拉当前 tab 的内容
    openDrawer() {
      if (this._noClick) { this._noClick = false; return; }   // 刚拖完的那一下不算点击
      this.intro = false;                                     // 用户已经找到这个入口了，引导到此为止
      this.activeId = '';                                     // 重开时 DOM 在顶部，别留着上一轮的高亮
      this.App.helpOpen = true; this.load(this.tab);
      this._syncSoon();                                       // 内容已在手（切回来不重新 fetch）时也要点亮首条
    },
  },
  mounted() {
    this.onFabResize();   // 存档是在**别的窗口尺寸**下存的，开机先夹一次
    window.addEventListener('resize', this.onFabResize);
    // 每次登录后的第一次：完整展示几秒让人看见，之后自动收起成 1/3。
    // 用 sessionStorage（localStorage 是"这台机器永久"）；登出时显式清掉，见 app-store.logout。
    try {
      if (!sessionStorage.getItem(HELP_FAB_INTRO_KEY)) {
        sessionStorage.setItem(HELP_FAB_INTRO_KEY, '1');
        this.intro = true;
        this._introTimer = setTimeout(() => { this.intro = false; }, 6000);
      }
    } catch (e) {}
  },
  beforeUnmount() {
    window.removeEventListener('resize', this.onFabResize);
    clearTimeout(this._introTimer);
  },
  template: `<button type="button" ref="fab" class="help-fab"
    :class="{ dragging, peek, 'dock-left': !dragging && dockSide === 'left', 'dock-right': !dragging && dockSide === 'right' }"
    :style="fabStyle"
    @click="openDrawer" @pointerdown="onFabDown" @pointermove="onFabMove"
    @pointerup="onFabUp" @pointercancel="onFabUp"
    title="产品文档"><span class="help-fab-ico" v-html="Icons.question"></span><span class="help-fab-txt">产品文档</span></button>
  <div v-if="App.helpOpen" class="help-scrim" @click.self="App.helpOpen=false">
    <aside class="help-drawer" role="dialog" aria-label="产品文档">
      <div class="help-head"><span class="h2-ico" v-html="Icons.octopus"></span><span>产品文档</span>
        <button type="button" class="modal-close" @click="App.helpOpen=false" title="关闭 (Esc)">✕</button></div>
      <div class="help-tabs">
        <button v-for="t in TABS" :key="t.id" type="button" class="help-tab" :class="{active: tab===t.id}" @click="select(t.id)">{{ t.label }}</button>
      </div>
      <div class="help-main">
        <nav v-if="page.toc.length" class="help-toc" aria-label="本文目录">
          <button v-for="h in page.toc" :key="h.id" type="button" class="help-toc-item"
            :class="['lv' + h.lv, {active: activeId === h.id}]" @click="jump(h.id)">{{ h.label }}</button>
        </nav>
        <div class="help-body" ref="body" @scroll="onBodyScroll">
          <div v-if="cur.loading" class="help-state"><span class="spinner"></span> 正在加载…</div>
          <div v-else-if="cur.error" class="help-state help-err"><div>文档加载失败（{{ cur.error }}）</div><button type="button" class="btn btn-sm" @click="load(tab, true)">重试</button></div>
          <div v-else-if="!cur.text" class="help-state">文档内容为空</div>
          <div v-else class="md-body" v-html="page.html"></div>
        </div>
      </div>
    </aside>
  </div>`,
});

/* SQL Block with CodeMirror */
app.component('sql-block', {
  props: ['sql'],
  computed: { cmTheme() { return App.theme; } },
  mounted() { this.$nextTick(() => { const el=this.$el.querySelector('.cm-wrapper'); if(el&&!this._cm){this._cm=CodeMirror(el,{value:this.sql||'',mode:'text/x-sql',theme:App.theme==='dark'?'dracula':'default',lineNumbers:true,readOnly:true,viewportMargin:10,tabSize:2});this._cm.setSize(null,'auto');} }); },
  watch: { sql(v) { if(this._cm&&v!==this._cm.getValue())this._cm.setValue(v||''); }, cmTheme() { if(this._cm) this._cm.setOption('theme', App.theme==='dark'?'dracula':'default'); } },
  template: `<div v-if="sql" style="margin-bottom:10px"><div class="cm-wrapper" style="border-radius:6px;overflow:hidden;font-size:13px"></div></div>`,
});

/* Insight Card */
const PALETTE = [
  { bg:'#dcfce7', dot:'#16a34a', icon:'🟢' },
  { bg:'#dbeafe', dot:'#2563eb', icon:'🔵' },
  { bg:'#fee2e2', dot:'#dc2626', icon:'🔴' },
  { bg:'#fef9c3', dot:'#ca8a04', icon:'🟡' },
  { bg:'#ede9fe', dot:'#7c3aed', icon:'🟣' },
  { bg:'#e0f2fe', dot:'#0284c7', icon:'💰' },
  { bg:'#ffedd5', dot:'#ea580c', icon:'👤' },
  { bg:'#e2e8f0', dot:'#64748b', icon:'⚪' },
  { bg:'#fce7f3', dot:'#db2777', icon:'📌' },
  { bg:'#d1fae5', dot:'#059669', icon:'✅' },
];

app.component('insight-card', {
  props: ['insight', 'questions', 'analysisType', 'question', 'sql'],
  emits: ['followup'],
  data() { return { myRating: '', _usedColors: [], _colorCache: {} }; },
  methods: {
    async sendFeedback(rating) {
      this.myRating = rating;
      try {
        await fetch('/api/v1/insight-feedback', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ question: this.question||'', sql: this.sql||'', insight: this.insight||'', rating })
        });
      } catch(e) {}
    },
    parseCards(text) { this._usedColors = []; this._colorCache = {};
      try {
        const trimmed = (text||'').trim();
        let jsonStr = trimmed;
        const match = trimmed.match(/```(?:json)?\s*([\s\S]*?)```/);
        if (match) jsonStr = match[1].trim();
        if (jsonStr.startsWith('{')) {
          const data = JSON.parse(jsonStr);
          if (data.cards && Array.isArray(data.cards)) {
            return data.cards.map(c => ({
              title: c.title || '',
              body: c.body || '',
...(s => ({ bg:s.bg, icon:s.icon, dot:s.dot }))(this._cardStyle(c.title||''))
            }));
          }
        }
      } catch(e) {}
      if (!text) return null;
      const cleaned = text.replace(/\r/g, '').trim();
      const headingSplit = cleaned.split(/\n(?=(?:#{2,3}[\s\S]|[📌🔴🟢🔵🟡🟣⚪💰👤]\s|>\s))/);
      if (headingSplit.length >= 2) {
        const cards = [];
        for (const sec of headingSplit) {
          const lines = sec.trim().split('\n');
          let title = lines[0].replace(/^#{2,3}\s*/, '').replace(/^>\s*/, '').replace(/\*\*/g, '').replace(/[：:]$/, '').trim();
          if (!title) continue;
          const body = lines.slice(1).join('\n').trim();
          cards.push({ title, body, bg: this._cardBg(title), icon: this._cardIcon(title), dot: this._cardDot(title) });
        }
        if (cards.length >= 1) return cards;
      }
      return null;
    },
    _pickColor(text) {
      const key = (text||'').toLowerCase().replace(/\s+/g,'').slice(0,20);
      if (this._colorCache[key]) return this._colorCache[key];
      const t = (text||'').toLowerCase();
      // keyword priority
      const kw = [
        { re:/结论|总结|概述|判定/i, idx:0 },
        { re:/发现|分析|洞察|关键|特征|规律/i, idx:1 },
        { re:/关注|风险|预警|警告|异常|高危|嫌疑/i, idx:2 },
        { re:/建议|措施|方案|行动|对策|处置/i, idx:3 },
        { re:/趋势|变化|走势|对比|环比/i, idx:4 },
        { re:/资金|金额|交易|流水|账户/i, idx:5 },
        { re:/人员|身份|关系|团伙/i, idx:6 },
        { re:/摘要|概览|统计|数据|汇总|概况|总览/i, idx:7 },
      ];
      for (const m of kw) {
        if (m.re.test(t) && !this._usedColors.includes(m.idx)) {
          this._usedColors.push(m.idx); return this._colorCache[key] = PALETTE[m.idx];
        }
      }
      for (let i = 0; i < PALETTE.length; i++) {
        if (!this._usedColors.includes(i)) {
          this._usedColors.push(i); return this._colorCache[key] = PALETTE[i];
        }
      }
      return this._colorCache[key] = PALETTE[7];
    },
    _cardStyle(t) {
      const c = this._pickColor(t);
      return { bg: c.bg, icon: c.icon, dot: c.dot };
    },
    _cardBg(t) { return this._pickColor(t).bg; },
    _cardIcon(t) { return this._pickColor(t).icon; },
    _cardDot(t) { return this._pickColor(t).dot; },
    _renderTable(t) {
      // 将 markdown 表格 ( | col | col | ) 渲染为 HTML table
      return t.replace(/((?:^\|.+\|\n?)+)/gm, function(block) {
        const lines = block.trim().split('\n').filter(function(l) { return l.trim(); });
        if (lines.length < 2) return block;
        let html = '<div style="border:1px dashed #2563eb;border-radius:6px;overflow:hidden;margin:8px 0"><table style="width:100%;border-collapse:collapse;font-size:11px">';
        for (let i = 0; i < lines.length; i++) {
          const cells = lines[i].split('|').filter(function(c) { return c.trim(); });
          if (cells.length === 0) continue;
          if (i === 1 && /^[\s\-:]+$/.test(cells.join(''))) continue; // skip separator
          const isHeader = i === 0;
          html += '<tr>';
          cells.forEach(function(c) {
            html += '<td style="padding:4px 8px;border:1px dashed #2563eb;' +
                    (isHeader ? 'background:#2563eb;color:#fff;font-weight:600' : '') + '">' + c.trim() + '</td>';
          });
          html += '</tr>';
        }
        html += '</table></div>';
        return html;
      });
    },
    md2html(t) {
      if (!t) return '';
      t = t.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
      t = t.replace(/`([^`]+)`/g,'<code style="background:rgba(0,0,0,.06);padding:1px 5px;border-radius:3px;font-family:var(--mono);font-size:10px">$1</code>');
      t = t.replace(/\*\*(.+?)\*\*/g,'<strong style="color:var(--primary-dark)">$1</strong>');
      t = t.replace(/^### (.+)/gm,'<h4 style="margin:8px 0 4px;font-size:13px">$1</h4>');
      t = t.replace(/^## (.+)/gm,'<h3 style="margin:10px 0 4px;font-size:14px;color:var(--primary-dark)">$1</h3>');
            // 列表项统一为 • 前缀（- / · / ● / 数字序号）
      t = t.replace(/^[-•·●○▪▸]\s+(.+)/gm,'• $1');
      t = t.replace(/^\d+[\.\)、]\s*(.+)/gm,'• $1');
      t = t.replace(/^🚨\s*(.+)/gm,'<span style="color:var(--danger);font-weight:700">🚨 $1</span>');
      t = this._renderTable(t);
      t = this._renderTable(t);
      t = t.replace(/^> (.+)/gm,'<div style="background:var(--primary-light);padding:8px 12px;border-radius:6px;margin:8px 0;font-weight:600;border-left:3px solid var(--primary)">$1</div>');
      // 换行：双换行=段落间距，单换行=换行
      t = t.replace(/\n{2,}/g,'<br><br>');
      t = t.replace(/\n/g,'<br>');
      // 清理 block 元素 (div/h3/h4) 后面的多余 <br>
      t = t.replace(/<\/(div|h3|h4)><br>/g,'</$1>');
      return t;
    },
    renderCardBody(body, dotColor) {
      // 数组 body（模型把要点列表输出成数组）先归一为多行文本，避免 .trim() 抛错
      if (Array.isArray(body)) body = body.map(x => ('' + x).trim()).filter(Boolean).join('\n');
      // 先给 • 染色（在 \n→<br> 之前，^ 才能匹配所有行头）
      let t = (body||'').trim();
      if (!t) return '';
      t = t.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
      const dc = dotColor || 'var(--primary)';
      t = t.replace(/^[-•·●○▪▸]\s+(.+)/gm, '<span style="color:'+dc+';margin-right:4px">●</span> $1');
      t = t.replace(/^\d+[\.\)、]\s*(.+)/gm, '<span style="color:'+dc+';margin-right:4px">●</span> $1');
      t = t.replace(/^🚨\s*(.+)/gm, '<span style="color:var(--danger);font-weight:700">🚨 $1</span>');
      t = t.replace(/\*\*(.+?)\*\*/g,'<strong style="color:var(--primary-dark)">$1</strong>');
      t = this._renderTable(t);
      t = t.replace(/\n{2,}/g,'<br><br>');
      t = t.replace(/\n/g,'<br>');
      return t;
    }
  },
  computed: {
    useCard() { return this.App.insightFormat === 'card'; },
    cards() { return this.useCard ? this.parseCards(this.insight) : null; },
    renderedInsight() {
      let t = (this.insight || '');
      if (!t) return '';
      // 尝试解析 JSON cards → 格式化为文本
      try {
        const trimmed = t.trim();
        let js = trimmed;
        const m = trimmed.match(/```(?:json)?\s*([\s\S]*?)```/);
        if (m) js = m[1].trim();
        if (js.startsWith('{')) {
          const data = JSON.parse(js);
          if (data.cards && Array.isArray(data.cards)) {
            return data.cards.map(c =>
              '<div style="margin-bottom:16px"><div style="font-weight:700;color:var(--primary-dark);margin-bottom:4px;font-size:13px">'+(c.title||'')+'</div><div style="font-size:12px;line-height:1.8">'+this.md2html(c.body||'')+'</div></div>'
            ).join('');
          }
        }
      } catch(e) {}
      return this.md2html(t);
    }
  },
  template: `<div class="insight-card">
    <div class="insight-header">
      <span class="insight-badge" :class="analysisType"><span v-html="Icons.bulb"></span> 数据洞察</span>
      <span class="insight-type-tag">{{ analysisType }}</span>
    </div>
    <div v-if="!useCard" class="insight-body" v-html="renderedInsight"></div>
    <div v-if="useCard && cards" class="card-grid">
      <div v-for="c in cards" :key="c.title" class="insight-card-item" :style="{background:c.bg}">
        <div class="card-title">{{ c.icon }} {{ c.title }}</div>
        <div class="card-body" v-html="renderCardBody(c.body, c.dot)"></div>
      </div>
    </div>
    <div v-if="useCard && !cards" class="hint-warn" style="padding:12px;border-radius:8px;font-size:12px"><span v-html="Icons.bulb"></span> 提示：当前洞察内容无明确板块结构，已自动降级为文字模式。如需卡片展示，请在 Prompt 模板中优化 Prompt 模板以生成结构化内容。</div><div v-if="useCard && !cards" class="insight-body" v-html="renderedInsight"></div>
    <div style="display:flex;justify-content:flex-end;gap:2px;margin-top:6px">
      <button class="fb-btn" @click="sendFeedback('up')" :style="{opacity:myRating==='down'?'0.35':'1'}" title="有帮助"><span v-html="Icons.thumbUp"></span></button>
      <button class="fb-btn" @click="sendFeedback('down')" :style="{opacity:myRating==='up'?'0.35':'1'}" title="不够好"><span v-html="Icons.thumbDown"></span></button>
    </div>
    <div v-if="questions && questions.length" class="followup-section">
      <div class="followup-title"><span v-html="Icons.thinking"></span> 继续探索:</div>
      <div class="followup-chips">
        <button v-for="(q, i) in questions" :key="i" class="followup-chip"
                @click="$emit('followup', q)">{{ q }}</button>
      </div>
    </div>
  </div>`,
});

app.component('result-card', {
  props: ['data','thinkStages','thinkMeta'],
  /* 🆕「思考过程」面板（2026-10-26 用户三项要求）：
     · `thinkW` = 面板宽度，**360~460、默认 380**，拖动分割线改；⛔ 别再写死 33.333%。
     · `openG` = 五个分组的展开态（前三组默认展开、后两组默认折叠 —— 后两组最长）。
     · `thinkMeta` = 召回数 / 校验结论 / 修复前后 SQL / 原始 Prompt（见 query-store 的事件消费）。 */
  data() { return { tab:(this.data&&this.data.insight)?'insight':'table', editing:false, editedSql:'', dmlPreview:null, dmlLoading:false, thinkOpen:false,
    thinkW:380,
    openG:{ intent:true, schema:true, sql:true, reason:false, prompt:false },
    /* P2（2026-10-26）：expanded=长文本展开态（按 'psys'/'pusr'/'r<N>' 记）；
       logCopied=复制日志按钮的页内反馈（⛔ 不用 toast，与同排的「复制 / cURL」一致）。
       ⚠️ 「联动定位」当天设计当天否决，删干净了 —— 理由见 docs/pending-browser-verification
          与提交说明：方向一冗余（日志行本来就列了表名），方向二会误报（召回行只列前 6 张）。 */
    expanded:{}, logCopied:false }; },
  computed: {
    cmTheme() { return App.theme; },
    sqlWithExplain() { const e=this.data?.explanation; if(!e) return this.data?.sql||''; return e.split('\n').map(l=>l?'-- '+l:'--').join('\n')+'\n'+(this.data?.sql||''); },
    confidenceBadgeClass() { const l=this.data?.confidence?.level; return 'badge conf-'+l; },
    /* 顶部单行摘要：**不滚动就能看到**这次推理成没成。
       ⚠️ 三个数各回各的源，⛔ 不从话术行里正则抠（话术改措辞就会静默归零）：
       召回数 = `schema` 事件的 tables.length；修复次数 = `done` 的 retry_count；校验 = `validation` 事件的 status。 */
    thinkSummary() {
      const M = this.thinkMeta || {}, V = M.val || null, D = this.data || {}, parts = [];
      if (M.recall) parts.push('召回 ' + M.recall.n + ' 张表' + (M.recall.degraded ? '（降级）' : ''));
      parts.push('SQL 自动修复 ' + (D.retry_count || (V && V.retries) || 0) + ' 次');
      if (V && V.status === 'pass') parts.push('校验通过');
      else if (V && V.status === 'fail') parts.push('校验未通过');
      else parts.push('未走校验');
      if (D.execution_error) parts.push('执行报错');
      else if (D.executed) parts.push('已执行');
      return '本次推理：' + parts.join(' · ');
    },
    /* 「召回 vs 实际使用」对照（P2 替代联动定位）。
       数据全在本地：`schema` 事件本来就带**全量**表名，面板过去只显示了前 8 个。
       🔴 两边都**只陈述事实**，⛔ 不许写「幻觉」：SQL 里出现的表可能来自 CTE，召回清单也可能
          因降级被截断，措辞一重就是在冤枉人。降级时**不列**「不在召回里」那一行。 */
    recallUse() {
      const M = this.thinkMeta || {}, R = M.recall || null;
      if (!R || !R.names || !R.names.length) return null;   /* 缺键 = 不知道，⛔ 不画成 0 */
      const norm = (s) => String(s || '').split('.').pop().replace(/[`"\[\]]/g, '').toLowerCase();
      const recalled = R.names.map(n => ({ raw: n, key: norm(n) }));
      const recalledKeys = {}; recalled.forEach(r => { recalledKeys[r.key] = 1; });
      const sql = String((this.data || {}).sql || '');
      /* CTE 名要先排掉：`WITH t AS (...) ... FROM t` 里的 t 会被下面的 FROM 正则抓到，
         不排除就会把它报成「不在召回里」，白白吓人一次。 */
      const cte = {};
      (sql.match(/[A-Za-z_]\w*\s+as\s*\(/gi) || []).forEach(m => { cte[m.replace(/\s+as\s*\($/i, '').trim().toLowerCase()] = 1; });
      /* 标识符前面允许一个反引号/双引号/方括号：本仓主力方言是 MySQL，生成出来的 SQL
         常写成 FROM \`orders\`。不加这一段，带引号的表会被判成「没用上」—— 一个系统性的假警报。 */
      const used = [], seen = {}, re = /\b(?:from|join|update|into)\s+[`"'\[]?([A-Za-z_][\w.]*)/gi;
      let mm;
      while ((mm = re.exec(sql))) {
        const k = norm(mm[1]);
        if (!k || seen[k] || cte[k]) continue;
        seen[k] = 1; used.push(k);
      }
      const usedSet = {}; used.forEach(u => { usedSet[u] = 1; });
      return {
        n: recalled.length,
        used: used.filter(u => recalledKeys[u]),
        extra: R.degraded ? [] : used.filter(u => !recalledKeys[u]),
        unused: recalled.filter(r => !usedSet[r.key]).map(r => r.raw),
      };
    },
    /* 五个固定分组，step id 全部有家、⛔ 不丢任何一步：
       0.5/0/4/4.5 → 意图；1/1.5/2/3 → 召回；5/6/7/7b/8 → SQL 链路；
       第四组是**所有块的 reasoning**（不按 step 分，它本来就是模型原文）；
       第五组是后端新发的 `prompt` 事件。 */
    thinkGroups() {
      const S = this.thinkStages || [], M = this.thinkMeta || {}, D = this.data || {};
      const pick = (ids) => S.filter(b => ids.indexOf(String(b.id)) >= 0);
      /* 逐行分级：**正常日志弱化、告警/报错醒目**（用户 2026-10-26 指定）。
         判据只看这一行自己的文本 —— ⛔ 不看分组状态：一路顺利的分组里也可能有一条「缓存未命中」。
         ⚠️ 词表是**逐个对着 pipeline.py 的 _think 原文挑的**，别顺手加宽泛词（「修复」「未」这种会
            把「校验通过，无需修复」「未指定知识库」全刷成黄色，届时满屏黄 = 没有信号）。 */
      const LV_ERR = /失败|异常|错误|报错|超时|拒绝|拦截|未通过|幻觉|不可用|未检索到/;
      const LV_WARN = /降级|重试|未命中|无匹配|无相似|截断|回退|修复|跳过/;
      const lvlOf = (t) => (LV_ERR.test(t) ? 'err' : (LV_WARN.test(t) ? 'warn' : ''));
      const linesOf = (bs) => { const o = []; bs.forEach(b => (b.lines || []).forEach(t => o.push({ label: b.label || ('Step ' + b.id), text: t, lvl: lvlOf(t) }))); return o; };
      const bad = (ls) => ls.some(x => /失败|异常|降级|未检索到|未命中/.test(x.text));
      const i1 = linesOf(pick(['0.5','0','4','4.5']));
      const i2 = linesOf(pick(['1','1.5','2','3']));
      const i3 = linesOf(pick(['5','6','7','7b','8']));
      const V = M.val || null;
      /* 第 3 组是**结论级**徽章：执行报错 / 校验没过 = ❌；修过但最后通了 = ⚠️（有记录值得看）。
         ⚠️ 判「修过」要**三处都看**：事件里的 retries/errors、以及 done 里的 retry_count
         （O-12 之后 `retry_count` = 进过修复路径，与 V.retries 不等 —— 都得算）。 */
      let st3 = 'none';
      if (D.execution_error || (V && V.status === 'fail')) st3 = 'err';
      else if ((V && (V.retries || (V.errors || []).length)) || D.retry_count > 0) st3 = 'warn';
      else if (i3.length) st3 = 'ok';
      const rs = S.filter(b => b.reasoning);
      /* ⚠️ 这里**不再带装饰性 icon**：状态徽章已经占了最前面那一格（用户 2026-10-26 指定），
         两个 emoji 并排会互相抢，而且第 3 组的装饰图标本来就是 ✅ —— 和状态 ⚠️/❌ 撞在一起会读反。 */
      return [
        { key:'intent', title:'意图解析 & 问句改写', lines:i1,
          status: i1.length ? (bad(i1) ? 'warn' : 'ok') : 'none' },
        { key:'schema', title:'Schema 召回 & 语义匹配', lines:i2,
          status: i2.length ? (((M.recall && M.recall.degraded) || bad(i2)) ? 'warn' : 'ok') : 'none' },
        { key:'sql', title:'SQL 校验 & 自动修复记录', lines:i3, status:st3 },
        { key:'reason', title:'LLM 原始推理流水', blocks:rs, status: rs.length ? 'ok' : 'none' },
        { key:'prompt', title:'原始完整 Prompt', prompt: M.promptRaw || null,
          status: M.promptRaw ? 'ok' : 'none' },
      ];
    },
  },
  watch: { cmTheme() { if(this._editCM) this._editCM.setOption('theme', App.theme==='dark'?'dracula':'default'); } },
  methods: {
    /* 状态徽章改用**全站同一套细线图标**（icons.js，1.25px 描边），⛔ 不用 emoji：
       ✅ 是填色方块、⚠️ 是三角、❌ 是叉 —— 三个 emoji 的画风/粗细互不一致，放一排像三个人画的。
       改用 Icons 之后 `color` 才真正生效（emoji 字形不吃 CSS 颜色），颜色由 .think-badge.b-* 给。 */
    badgeOf(s) { return ({ ok: Icons.success, warn: Icons.warning, err: Icons.error })[s] || '—'; },
    toggleG(k) { this.openG[k] = !this.openG[k]; },
    /* 拖动分割线改面板宽度：**360~460，默认 380**（用户 2026-10-26 指定）。
       ⚠️ 上限还受「主区至少留 320px」约束 —— 卡片本身窄时硬拖到 460 会把 SQL 区再挤爆，
          而那正是这次要解决的问题。往**左**拖 = 变宽（面板在右侧）。 */
    startThinkResize(e) {
      e.preventDefault();
      const handle = e.currentTarget;
      const startX = e.clientX, startW = this.thinkW;
      const avail = (this.$el && this.$el.clientWidth) || 1000;
      const maxW = Math.max(360, Math.min(460, avail - 320));
      handle.classList.add('active');
      const onMove = (ev) => {
        this.thinkW = Math.round(Math.max(360, Math.min(maxW, startW + (startX - ev.clientX))));
      };
      const onUp = () => {
        handle.classList.remove('active');
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
      };
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
    },
    /* ── P2-1 · 一键复制全部推理日志（复现 badcase）──────────────────────────────
       ⚠️ 顺序走 **thinkStages 的原始时间线**，⛔ 不按五组：分组是为了扫视，复现要的是先后。
       原始 Prompt / 修复前后 SQL 附在最后 —— 它们是附加物，不是步骤，混进时间线会误导。 */
    buildThinkLog() {
      const D = this.data || {}, M = this.thinkMeta || {}, V = M.val || null, L = [];
      L.push('===== 问句 =====', D.question || '(无)', '');
      L.push('===== 摘要 =====', this.thinkSummary, '');
      L.push('===== SQL =====', D.sql || '(无)');
      if (D.execution_error) L.push('', '===== 执行错误 =====', D.execution_error);
      (this.thinkStages || []).forEach(b => {
        L.push('', '----- Step ' + b.id + (b.label ? ' · ' + b.label : '') + ' -----');
        (b.lines || []).forEach(t => L.push(String(t)));
        if (b.reasoning) L.push('[推理]', b.reasoning);
      });
      if (V && V.sql_before) L.push('', '===== 修复前 SQL =====', V.sql_before, '===== 修复后 SQL =====', V.sql_after || '');
      if (V && (V.errors || []).length) { L.push('', '===== 校验报错 ====='); V.errors.forEach(e => L.push(String(e))); }
      if (M.promptRaw) L.push('', '===== System Prompt =====', M.promptRaw.system || '', '', '===== User Prompt =====', M.promptRaw.user || '');
      return L.join('\n');
    },
    copyThinkLog() {
      const ok = () => { this.logCopied = true; setTimeout(() => { this.logCopied = false; }, 2000); };
      if (!(navigator.clipboard && navigator.clipboard.writeText)) { Q.toast('当前环境不支持剪贴板 API', 'error'); return; }
      navigator.clipboard.writeText(this.buildThinkLog()).then(ok)
        .catch(() => Q.toast('复制失败：浏览器拒绝了剪贴板', 'error'));
    },
    togglePre(k) { this.expanded[k] = !this.expanded[k]; },
    stepCap(b) {
      // RAG 独立语义 id（rag_*）→ 用标签表文案；SQL 沿用原数字前缀
      if (typeof b.id === 'string' && b.id.indexOf('rag_') === 0) return (b.label || b.id);
      return 'Step ' + b.id + ':';
    },
    async previewDml(d) {
      this.dmlLoading = true; this.dmlPreview = null;
      try {
        const r = await fetch('/api/v1/dml/preview', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({sql:d.sql}) });
        this.dmlPreview = await r.json();
      } catch(e) { Q.toast('预估失败','error'); }
      this.dmlLoading = false;
    },
    async submitApproval(d) {
      try {
        const r = await fetch('/api/v1/dml/submit', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({question:d.question, sql:d.sql}) });
        if (r.ok) Q.toast('已提交审批，请等待管理员处理','success');
        else { const j=await r.json(); Q.toast(j.detail||'提交失败','error'); }
      } catch(e) { Q.toast('网络错误','error'); }
    },
    /* 原来这里弹原生 confirm，把 SQL 摘要 + 预估影响拼进弹窗。已删（用户口径：非删除类确认直接执行、
       不加应用内弹窗）。信息没有丢：SQL 就在卡片里，预估行数点「预估影响」后渲染在按钮正上方 ——
       按钮的 :title 保留对这点的指路，免得有人以为预估没了。 */
    async executeDmlAsAdmin(d) {
      try {
        const r = await fetch('/api/v1/dml/execute', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({question:d.question, sql:d.sql}) });
        const j = await r.json();
        Q.toast(j.status==='executed'?'✅ 已执行 '+j.row_count+' 行':('❌ '+(j.error||'失败')), j.status==='executed'?'success':'error');
      } catch(e) { Q.toast('执行失败','error'); }
    },
    startEdit() { this.editedSql=this.data.sql; this.editing=true; this.$nextTick(()=>{ const el=this.$el.querySelector('.sql-edit-cm'); if(el&&!this._editCM){ this._editCM=CodeMirror(el,{value:this.editedSql,mode:'text/x-sql',theme:App.theme==='dark'?'dracula':'default',lineNumbers:true,viewportMargin:10,tabSize:2}); this._editCM.setSize(null,'auto'); this._editCM.focus(); } }); },
    _destroyEditCM() { if(this._editCM){ const cm=this._editCM; this._editCM=null; try { cm.toTextArea(); } catch(e) { /* DOM already removed */ } } },
    cancelEdit() { this._destroyEditCM(); this.editing=false; },
    async reRun() { if(this._editCM)this.editedSql=this._editCM.getValue(); if(!this.editedSql.trim())return; try{const r=await fetch('/api/v1/execute',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sql:this.editedSql.trim()})});const d=await r.json();Q.currentResult=d; const idx=Q.messages.findIndex(m=>m.type==='result'&&m.data===this.data); if(idx>=0)Q.messages[idx].data=d; this._destroyEditCM(); this.editing=false; Q.toast('SQL 已重新执行','success');}catch(e){this._destroyEditCM(); this.editing=false; Q.toast('执行失败: '+e.message,'error');} },
    flash(data, key) { try { data[key]=Date.now(); } catch(e){} setTimeout(()=>{ try { data[key]=null; } catch(e){} }, 2500); },
    copySql(data) { navigator.clipboard.writeText(data.sql).catch(()=>{}); this.flash(data,'_copiedAt'); },
    async copyCurl(data) {
      const s=(data.sql||'').replace(/\\/g,'\\\\').replace(/"/g,'\\"').replace(/\n/g,' ');
      let auth='';
      // B3：会话 token 已收敛 httpOnly cookie（浏览器读不到）。「复制 curl」是显式 CLI 导出动作——
      // 点按瞬时用会话 cookie 换一个 Bearer token 供终端脚本使用（refresh 端点 cookie 可鉴权，body 仍回 token）。
      try {
        const r = await fetch('/api/v1/auth/refresh', { method:'POST', credentials:'include' });
        if (r.ok) { const d = await r.json(); if (d.token) auth=' -H "Authorization: Bearer '+d.token+'"'; }
      } catch(e) {}
      navigator.clipboard.writeText('curl -X POST '+location.origin+'/api/v1/execute'+auth+' -H "Content-Type: application/json" -d \'{"sql":"'+s+'"}\'').catch(()=>{});
      this.flash(data,'_curlAt');
    },
    async formatAndUpdate(d) {
      const f = await Q.formatSql(d.sql);
      if (f !== d.sql) {
        // 记录原始 SQL 以便复原
        if (!d._origSql) d._origSql = d.sql;
        d.sql = f;
        if (Q.currentResult === d) Q.currentResult.sql = f;
        if (this._editCM) this._editCM.setValue(d.sql);
        Q.toast('SQL 已格式化 — 再次点击复原', 'success');
      } else if (d._origSql) {
        // 二次点击：复原原始 SQL
        d.sql = d._origSql;
        d._origSql = null;
        if (Q.currentResult === d) Q.currentResult.sql = d.sql;
        if (this._editCM) this._editCM.setValue(d.sql);
        Q.toast('已复原原始 SQL', 'success');
      } else {
        Q.toast('SQL 已是最简格式', 'success');
      }
    },
  },
  template: `<div class="chat-a result-wrap" :class="{split:thinkOpen}" :style="thinkOpen ? {'--think-w': thinkW+'px'} : null">
    <div class="result-main">
    <div class="meta-row"><span :class="data.from_cache?'badge cache':'badge llm'"><span v-html="data.from_cache?Icons.zap:Icons.robot"></span> {{ data.from_cache?'缓存命中':'LLM 生成' }}</span><span class="badge retry" v-if="data.retry_count>0"><span v-html="Icons.tool"></span> 修复 {{ data.retry_count }} 次</span><span :class="confidenceBadgeClass" v-if="data.confidence"><span class="conf-dot" v-html="Icons.dot"></span> 置信度 {{ data.confidence.score||0 }}</span><span class="badge asof" v-if="data.as_of_note" :style="data.as_of_note.indexOf('失败')>-1 ? 'background:#fef2f2;color:#991b1b' : 'background:#fef3c7;color:#92400e'" :title="data.as_of_note"><span v-html="Icons.clock"></span> 回溯</span><span class="badge time" v-if="data.total_elapsed_ms"><span v-html="Icons.clock"></span> {{ (data.total_elapsed_ms/1000).toFixed(2) }}s</span><button v-if="thinkStages && thinkStages.length" class="btn btn-sm btn-ghost think-toggle" @click="thinkOpen=!thinkOpen" title="查看思考过程"><span v-html="Icons.thinking"></span> 思考过程 {{ thinkOpen?'◂':'▸' }}</button></div>
    <div v-if="!editing&&data.sql"><sql-block :sql="sqlWithExplain"></sql-block><div style="display:flex;flex-wrap:wrap;gap:6px 4px;margin-bottom:8px"><button class="btn btn-sm btn-ghost" @click="copySql(data)" :style="{color:data._copiedAt?'var(--success)':''}"><span v-if="!data._copiedAt" v-html="Icons.copy"></span>{{ data._copiedAt?'已复制':'复制' }}</button><button class="btn btn-sm btn-ghost" @click="copyCurl(data)" :style="{color:data._curlAt?'var(--success)':''}"><span v-if="!data._curlAt" v-html="Icons.terminal"></span>{{ data._curlAt?'已复制':'cURL' }}</button><button class="btn btn-sm btn-ghost" @click="startEdit">${Icons.edit} 编辑</button><button class="btn btn-sm btn-ghost" @click="formatAndUpdate(data)">${Icons.zap} 格式化</button><button v-if="App.can('board_create')" class="btn btn-sm btn-ghost" @click="Q.openPinPicker(data)" title="固定到看板" :style="{color:data._pinnedAt?'var(--success)':''}"><span v-if="!data._pinnedAt" v-html="Icons.pin"></span>{{ data._pinnedAt?'已固定':'固定' }}</button><button class="btn btn-sm btn-ghost" @click="Q.exportReport(data)" title="下载报告">${Icons.download} 下载</button><button class="btn btn-sm btn-ghost" @click="Q.shareResult(data)" title="分享链接" :style="{color:data._sharedAt?'var(--success)':''}"><span v-if="!data._sharedAt" v-html="Icons.link"></span>{{ data._sharedAt?'已复制':'分享' }}</button></div></div>
    <div v-if="editing"><div class="sql-edit-cm" style="border:2px solid var(--primary);border-radius:6px;overflow:hidden;font-size:13px;margin-bottom:6px"></div><div style="display:flex;gap:6px"><button class="btn btn-sm btn-primary" @click="reRun"><span v-html="Icons.play"></span> 重新执行</button><button class="btn btn-sm btn-ghost" @click="cancelEdit">取消</button></div></div>
    <div class="error-box" v-if="data.execution_error"><strong><span v-html="Icons.error"></span> 执行错误</strong><br>{{ data.execution_error }}</div>
    <div class="hint-warn" v-if="!data.executed && data.validation_errors && data.validation_errors.length" style="padding:10px 14px;border-radius:8px;font-size:12px;line-height:1.5;margin-bottom:8px"><strong><span v-html="Icons.warning"></span> SQL 校验未通过</strong><div style="margin-top:4px" v-for="e in data.validation_errors">{{ e }}</div></div>
    <div class="hint-warn" v-if="data.schema_degraded" style="padding:10px 14px;border-radius:8px;font-size:12px;line-height:1.5;margin-bottom:8px"><strong><span v-html="Icons.warning"></span> 表结构不完整，本次校验已放宽</strong><div style="margin-top:4px" v-if="data.schema_degraded.reason==='schema_unavailable'">读取表结构失败，本次只做了语法校验；SQL 里的表名与字段可能拼错，执行结果请核对。</div><div style="margin-top:4px" v-else>有 {{ (data.schema_degraded.tables||[]).length }} 张表的结构没读到（{{ (data.schema_degraded.tables||[]).join('、') }}），涉及这些表的字段未做校验。</div></div>
    <!-- DML 操作确认 -->
    <div v-if="data.is_dml && !data.executed" class="hint-warn" style="padding:10px 14px;border-radius:8px;font-size:12px;margin-bottom:8px">
      <div style="display:flex;align-items:center;justify-content:space-between">
        <span><strong><span v-html="Icons.warning"></span> 数据修改操作</strong>（{{ data.sql.slice(0,6).toUpperCase() }}），需确认后执行。</span>
        <div style="display:flex;gap:4px">
          <button v-if="App.role!=='admin'" class="btn btn-sm btn-primary" style="font-size:11px" @click="submitApproval(data)"><span v-html="Icons.approval"></span> 提交审批</button>
          <template v-else>
            <button class="btn btn-sm btn-ghost" style="font-size:11px" @click="previewDml(data)" :disabled="dmlLoading"><span :class="dmlLoading?'icon-spin':''" v-html="dmlLoading?Icons.loading:Icons.search"></span> 预估影响</button>
            <button class="btn btn-sm" style="font-size:11px;background:var(--success);color:#fff;border:none;border-radius:4px" title="立即执行此数据修改（想先看影响行数请点左边「预估影响」）" @click="executeDmlAsAdmin(data)"><span v-html="Icons.zap"></span> 确认执行</button>
          </template>
        </div>
      </div>
      <div v-if="dmlPreview" style="margin-top:8px;padding:6px 10px;background:var(--bg);border-radius:4px;font-size:11px">
        <span v-if="dmlPreview.estimated_rows !== undefined"><span v-html="Icons.barChart"></span> 预估影响: <strong>{{ dmlPreview.estimated_rows }}</strong> 行 ({{ dmlPreview.type }})</span>
        <span v-else>{{ dmlPreview.note }}</span>
      </div>
    </div>
    <!-- 对话回放 / 无数据行但有洞察 -->
    <insight-card v-if="data.insight && !(data.executed&&data.rows&&data.rows.length)" :insight="data.insight" :questions="data.followup_questions" :analysis-type="data.analysis_type" :question="data.question" :sql="data.sql" @followup="Q.followUp($event)"></insight-card>
    <!-- 正常查询：有数据时带 tab 切换 -->
    <div v-if="data.executed&&data.columns&&data.columns.length&&data.rows&&data.rows.length">
      <div class="result-tabs"><button v-if="data.insight" class="result-tab" :class="{active:tab==='insight'}" @click="tab='insight'">${Icons.bulb} 洞察</button><button class="result-tab" :class="{active:tab==='table'}" @click="tab='table'">${Icons.table} 表格</button><button class="result-tab" :class="{active:tab==='chart'}" @click="tab='chart'">${Icons.chart} 图表</button></div>
      <insight-card v-if="tab==='insight' && data.insight" :insight="data.insight" :questions="data.followup_questions" :analysis-type="data.analysis_type" :question="data.question" :sql="data.sql" @followup="Q.followUp($event)"></insight-card>
      <result-table v-if="tab==='table'" :columns="data.columns" :rows="data.rows" :row-count="data.row_count" :truncated="data.truncated"></result-table>
      <chart-view v-if="tab==='chart'" :columns="data.columns" :rows="data.rows"></chart-view>
    </div>
    </div><!-- /result-main -->
    <!-- 思考过程：右上角按钮切换；**宽度可拖（360~460，默认 380）**、内容按 5 组折叠 -->
    <!-- ⚠️ 分割线必须是 result-think 的**兄弟**、⛔ 不是子元素：面板是 overflow:auto，
         放在里面会被裁掉（而且绝对定位会锚到 result-wrap 上去）。
         🔴 这段注释里**不许出现反引号**：整个模板是一个 JS 模板字符串，反引号会把它截断。 -->
    <div v-if="thinkOpen && thinkStages && thinkStages.length" class="think-resizer" @mousedown="startThinkResize" title="拖动调整面板宽度（360~460）"></div>
    <div v-if="thinkOpen && thinkStages && thinkStages.length" class="result-think">
      <div class="think-sum">
        <span class="think-sum-txt" :title="thinkSummary">{{ thinkSummary }}</span>
        <button class="think-act" :class="{done:logCopied}" title="复制全部推理日志（含原始 Prompt 与修复前后 SQL）" @click="copyThinkLog">{{ logCopied ? '已复制' : '复制日志' }}</button>
      </div>
      <div v-for="g in thinkGroups" :key="g.key" class="think-grp">
        <div class="think-grp-head" @click="toggleG(g.key)">
          <!-- 状态徽章占**最前一格**：扫面板时不必扫到最右侧才看见异常 -->
          <span class="think-badge" :class="'b-'+g.status" v-html="badgeOf(g.status)"></span>
          <span class="think-ttl">{{ g.title }}</span>
          <span class="think-caret">{{ openG[g.key] ? '▾' : '▸' }}</span>
        </div>
        <div v-if="openG[g.key]" class="think-grp-body">
          <div v-if="g.key==='prompt'">
            <template v-if="g.prompt">
              <div class="think-pre-h">System（{{ g.prompt.system.length }} 字符）</div>
              <pre class="think-pre" :class="{clamp: !expanded.psys, full: !!expanded.psys}">{{ g.prompt.system }}</pre>
              <div v-if="g.prompt.system.length>400" class="think-more" @click="togglePre('psys')">{{ expanded.psys ? '收起' : '展开全文' }}</div>
              <div class="think-pre-h">User（{{ g.prompt.user.length }} 字符）</div>
              <pre class="think-pre" :class="{clamp: !expanded.pusr, full: !!expanded.pusr}">{{ g.prompt.user }}</pre>
              <div v-if="g.prompt.user.length>400" class="think-more" @click="togglePre('pusr')">{{ expanded.pusr ? '收起' : '展开全文' }}</div>
            </template>
            <div v-else class="think-empty">本次没有调用模型生成（缓存复用 / 指标直出 / 未走到该步）—— 没有提示词可看</div>
          </div>
          <div v-else-if="g.key==='reason'">
            <template v-if="g.blocks.length">
              <div v-for="(b,bi) in g.blocks" :key="'r'+bi">
                <div class="think-pre-h">{{ b.label || ('Step '+b.id) }}</div>
                <div class="proc-reasoning" :class="{clamp: !expanded['r'+bi]}">{{ b.reasoning }}</div>
                <div v-if="(b.reasoning||'').length>400" class="think-more" @click="togglePre('r'+bi)">{{ expanded['r'+bi] ? '收起' : '展开全文' }}</div>
              </div>
            </template>
            <div v-else class="think-empty">本次模型没有返回思考内容（未开启推理输出 / 全部来自缓存）</div>
          </div>
          <template v-else>
            <div v-for="(x,xi) in g.lines" :key="'l'+xi" class="proc-line" :class="x.lvl ? 'lv-'+x.lvl : ''" :title="x.text"><span class="proc-step">{{ x.label }}</span> {{ x.text }}</div>
            <div v-if="!g.lines.length" class="think-empty">本次没有走到这一步</div>
            <!-- P2 替代方案：召回 vs 实际使用。静态对照，⛔ 不需要点击、不设开关。
                 「不在召回里」在降级态**恒为空**（见 recallUse），避免把截断当成异常。 -->
            <div v-if="g.key==='schema' && recallUse" class="think-recall">
              <div class="think-recall-h">召回 {{ recallUse.n }} 张 · SQL 实际用了 {{ recallUse.used.length }} 张</div>
              <div v-if="recallUse.used.length" class="think-recall-row"><span class="think-recall-k">用上了</span><span v-for="(u,ui) in recallUse.used" :key="'u'+ui" class="think-chip ok">{{ u }}</span></div>
              <div v-if="recallUse.extra.length" class="think-recall-row"><span class="think-recall-k">不在召回里</span><span v-for="(u,ui) in recallUse.extra" :key="'x'+ui" class="think-chip warn">{{ u }}</span></div>
              <div v-if="recallUse.unused.length" class="think-recall-row"><span class="think-recall-k">没用上</span><span v-for="(u,ui) in recallUse.unused" :key="'n'+ui" class="think-chip dim">{{ u }}</span></div>
            </div>
            <div v-if="g.key==='sql'">
              <template v-if="thinkMeta && thinkMeta.val && thinkMeta.val.sql_before">
                <div class="think-pre-h">修复前</div>
                <pre class="think-pre">{{ thinkMeta.val.sql_before }}</pre>
                <div class="think-pre-h">修复后</div>
                <pre class="think-pre">{{ thinkMeta.val.sql_after }}</pre>
              </template>
              <template v-if="thinkMeta && thinkMeta.val && (thinkMeta.val.errors||[]).length">
                <div class="think-pre-h">报错原因</div>
                <div v-for="(e,ei) in thinkMeta.val.errors" :key="'e'+ei" class="think-err">{{ e }}</div>
              </template>
            </div>
          </template>
        </div>
      </div>
    </div>
  </div>`,
});

app.component('result-table', {
  props: ['columns','rows','rowCount','truncated'],
  data() { return { sortCol:-1, sortAsc:true, page:1, filters:{}, pageSize:100 }; },
  computed: {
    filtered() { let r=[...this.rows||[]]; const af=Object.entries(this.filters).filter(([_,v])=>v); if(af.length) r=r.filter(row=>af.every(([ci,fv])=>String(row[ci]??'').toLowerCase().includes(fv.toLowerCase()))); return r; },
    sorted() { let r=[...this.filtered]; if(this.sortCol>=0) r.sort((a,b)=>{const va=a[this.sortCol]??'',vb=b[this.sortCol]??''; return typeof va==='number'&&typeof vb==='number'?this.sortAsc?va-vb:vb-va:this.sortAsc?String(va).localeCompare(String(vb)):String(vb).localeCompare(String(va));}); return r; },
    paged() { const s=(this.page-1)*this.pageSize; return this.sorted.slice(s,s+this.pageSize); },
    totalPages() { return Math.ceil(this.filtered.length/this.pageSize)||1; },
  },
  methods: {
    sort(idx) { if(this.sortCol===idx){this.sortAsc=!this.sortAsc}else{this.sortCol=idx;this.sortAsc=true} },
    filterBy(ci, val) {
      this.filters = { ...this.filters, [ci]: String(val ?? '') };
      this.page = 1;
    },
  },
  template: `<div><div class="result-table-wrap"><table class="result-table"><thead><tr><th v-for="(c,i) in columns" @click="sort(i)">{{ c }}<span v-if="Q._maskedCols&&Q._maskedCols.includes(c)" style="margin-left:2px" title="已脱敏"><span class="mask-ico" v-html="Icons.lock"></span></span><span class="sort-icon">{{ sortCol===i?(sortAsc?'▲':'▼'):'' }}</span></th></tr><tr><th v-for="(c,i) in columns"><input :value="filters[i]||''" @input="filters[i]=$event.target.value;page=1" placeholder="筛选..." style="width:100%;border:1px solid var(--border);border-radius:3px;padding:2px 4px;font-size:10px;background:var(--surface);color:var(--text)"></th></tr></thead><tbody><tr v-for="(r,ri) in paged"><td v-for="(v,ci) in r" @click.stop="filterBy(ci, v)" style="cursor:pointer" :title="'点击筛选: '+columns[ci]+' = '+v">{{ v??'' }}</td></tr></tbody></table></div><div class="result-info"><span>共 <strong>{{ rowCount }}</strong> 行{{ truncated?' (截断)':'' }} | 每页 <select v-model.number="pageSize" style="border:1px solid var(--border);border-radius:3px;padding:1px 4px;font-size:10px"><option :value="20">20</option><option :value="50">50</option><option :value="100">100</option><option :value="200">200</option></select> 行 <span v-if="filtered.length!==(rows||[]).length" style="color:var(--primary)">| 筛选 {{ filtered.length }} 行</span></span><div class="page-btns"><button :disabled="page<=1" @click="page--">◀</button><button v-for="p in Math.min(totalPages,10)" :key="p" :class="{active:p===page}" @click="page=p">{{ p }}</button><button :disabled="page>=totalPages" @click="page++">▶</button></div><span><button class="btn btn-sm btn-ghost" @click="Q.exportCSV()">${Icons.download} CSV</button> <button class="btn btn-sm btn-ghost" @click="Q.exportXLSX()">${Icons.chart} Excel</button></span></div></div>`,
});

/* Chart View */
app.component('chart-view', {
  props: ['columns','rows'],
  data() { return { type:'bar', xIdx:0, yIdx:1, y2Idx:2, chart:null, stackOn:false }; },
  mounted() { this.$nextTick(()=>this.render()); },
  methods: {
    render() {
      var el = document.getElementById('chart-container'); if (!el) return;
      var self = this; var needWordcloud = (this.type === 'wordcloud');
      ensureECharts(needWordcloud)
        .then(function () { if (!document.contains(el)) return; self._renderChart(el); })
        .catch(function () {
          if (self.chart) { try { self.chart.dispose(); } catch (e) {} self.chart = null; }
          if (document.contains(el)) el.innerHTML = window.CHART_LOAD_ERR_HTML;
          Q.toast('图表组件加载失败，请稍后重试', 'error');
        });
    },
    _renderChart(_el) { const el = _el || document.getElementById('chart-container'); if (!el) return; if (this.chart) this.chart.dispose(); this.chart = echarts.init(el); const xD=this.rows.map(r=>r[this.xIdx]); const yD=this.rows.map(r=>parseFloat(r[this.yIdx])||0); if(this.type==='metric-gauge'){ this.chart.setOption({series:[{type:'gauge',detail:{formatter:'{value}',fontSize:32},data:[{value:yD[0]||0,name:xD[0]||'值'}]}]}); return; } const t=this.type; const noAxis=t==='pie'||t==='funnel'||t==='treemap'||t==='sunburst'||t==='wordcloud'; const opt={tooltip:{trigger:'axis'},grid:{left:60,right:24,top:10,bottom:40},xAxis:noAxis?null:{type:'category',data:xD,axisLabel:{rotate:30,fontSize:10}},yAxis:t==='hbar'?{type:'category',data:xD,axisLabel:{fontSize:10}}:noAxis?null:{type:'value',axisLabel:{fontSize:10}}}; if(t==='pie'){ opt.series=[{type:'pie',radius:['30%','65%'],data:xD.map((n,i)=>({name:String(n),value:yD[i]}))}]; }else if(t==='funnel'){ opt.series=[{type:'funnel',sort:'descending',data:xD.map((n,i)=>({name:String(n),value:yD[i]}))}]; }else if(t==='scatter'){ opt.series=[{type:'scatter',data:yD.map((v,i)=>[xD[i],v])}]; opt.xAxis={type:'value'};opt.yAxis={type:'value'}; }else if(t==='hbar'){ opt.xAxis={type:'value',axisLabel:{fontSize:10}};opt.yAxis={type:'category',data:xD,axisLabel:{fontSize:10}};opt.grid={left:70,right:24,top:10,bottom:30};opt.series=[{type:'bar',data:yD}]; }else if(t==='combo'){ const yD2=this.rows.map(r=>parseFloat(r[this.y2Idx])||0); opt.series=[{type:'bar',data:yD},{type:'line',data:yD2,smooth:true}]; if(yD2.length>0)opt.yAxis=[{type:'value'},{type:'value'}]; }else if(t==='radar'){ opt.radar={indicator:xD.map(n=>({name:String(n),max:Math.max(...yD)*1.2}))};opt.series=[{type:'radar',data:[{value:yD}]}];opt.xAxis=null;opt.yAxis=null; }else if(t==='heatmap'){ opt.xAxis={type:'category',data:[''],axisLabel:{show:false}};opt.yAxis={type:'category',data:xD,axisLabel:{fontSize:10}};opt.series=[{type:'heatmap',data:xD.map((n,i)=>[0,i,yD[i]]),label:{show:true,fontSize:10}}];opt.visualMap={min:0,max:Math.max(...yD),calculable:true,orient:'vertical',right:0,top:'center'}; }else if(t==='treemap'){ opt.series=[{type:'treemap',data:xD.map((n,i)=>({name:String(n),value:yD[i]}))}]; }else if(t==='sunburst'){ opt.series=[{type:'sunburst',data:xD.map((n,i)=>({name:String(n),value:yD[i]})),radius:[0,'90%']}]; }else if(t==='wordcloud'){ opt.series=[{type:'wordCloud',shape:'circle',sizeRange:[14,48],rotationRange:[-45,45],gridSize:6,drawOutOfBound:false,data:xD.map((n,i)=>({name:String(n),value:Math.max(yD[i],1)}))}]; }else if(t==='area'){ opt.series=[{type:'line',areaStyle:{},data:yD,smooth:true}]; }else if(t==='stackBar'){ opt.series=[{type:'bar',data:yD,stack:'total'}]; }else{ opt.series=[{type:t,data:yD,smooth:t==='line'}]; } this.chart.setOption(opt); } },
  watch: { type() { this.$nextTick(()=>this.render()); }, xIdx() { this.render(); }, yIdx() { this.render(); }, y2Idx() { this.render(); } },
  template: `<div><div class="chart-config"><label>图表: <select v-model="type" style="max-width:90px"><option value="bar">柱状图</option><option value="hbar">条形图</option><option value="stackBar">堆叠柱状</option><option value="line">折线图</option><option value="area">面积图</option><option value="combo">组合图</option><option value="pie">饼图</option><option value="funnel">漏斗图</option><option value="scatter">散点图</option><option value="radar">雷达图</option><option value="heatmap">热力图</option><option value="treemap">矩形树图</option><option value="sunburst">旭日图</option><option value="metric-gauge">仪表盘</option><option value="wordcloud">词云</option></select></label><label>X轴: <select v-model.number="xIdx"><option v-for="(c,i) in columns" :value="i">{{ c }}</option></select></label><label v-if="type!=='metric-gauge'&&type!=='wordcloud'">Y轴: <select v-model.number="yIdx"><option v-for="(c,i) in columns" :value="i">{{ c }}</option></select></label><label v-if="type==='combo'">Y2: <select v-model.number="y2Idx"><option v-for="(c,i) in columns" :value="i">{{ c }}</option></select></label><button class="btn btn-sm btn-ghost" @click="render">${Icons.refresh}</button></div><div id="chart-container"></div></div>`,
});

/* HistoryPanel */
app.component('history-panel', {
  data() { return { expandedId: null, expandedFavId: null, pendingList:[], historyList:[], pendingCount:0, _approvalSub:null, expandedApprovalId:null }; },
  methods: {
    toggleExpand(id) { if (window.getSelection()?.toString()) return; this.expandedId = this.expandedId === id ? null : id; },
    toggleFavExpand(id) { if (window.getSelection()?.toString()) return; this.expandedFavId = this.expandedFavId === id ? null : id; },
    toggleApprovalExpand(id) { this.expandedApprovalId = this.expandedApprovalId === id ? null : id; },
    toggleExpand(id) { if (window.getSelection()?.toString()) return; this.expandedId = this.expandedId === id ? null : id; },
    toggleFavExpand(id) { if (window.getSelection()?.toString()) return; this.expandedFavId = this.expandedFavId === id ? null : id; },
    toggleApprovalExpand(id) { this.expandedApprovalId = this.expandedApprovalId === id ? null : id; },
    fillInput(text) { Q._fillInput(text); this.expandedId = null; },
    fillFav(text) { Q._fillInput(text); this.expandedFavId = null; },
    executeFav(text, fav) { Q._fillInput(text); this.expandedFavId = null; Q._executeSavedFav(fav); },
    async loadApprovals() {
      try {
        const [p, h] = await Promise.all([fetch('/api/v1/dml/pending'), fetch('/api/v1/dml/history')]);
        this.pendingList = await p.json(); this.historyList = await h.json();
        this.pendingCount = this.pendingList.length;
      } catch(e) {}
    },
    async doApprove(id) {
      try {
        const r = await fetch('/api/v1/dml/'+id+'/approve', { method:'POST' });
        const d = await r.json();
        Q.toast(d.status==='approved'?'✅ 已通过并执行':('❌ '+d.error), d.status==='approved'?'success':'error');
        this.loadApprovals();
      } catch(e) { Q.toast('操作失败','error'); }
    },
    async doReject(id) {
      try {
        await fetch('/api/v1/dml/'+id+'/reject', { method:'POST' });
        Q.toast('已拒绝','success'); this.loadApprovals();
      } catch(e) { Q.toast('操作失败','error'); }
    },
  },
  mounted() {
    // admin 订阅 SSE 审批通知
    if (App.role === 'admin') {
      var self = this;
      // B3：SSE 同源自动带 httpOnly cookie，无需（也不再允许）?token= URL 传参
      var es = new EventSource('/api/v1/dml/notifications/stream');
      es.onmessage = function(e) {
        try { var d = JSON.parse(e.data); if (d.type==='new_approval') self.pendingCount++; } catch(ex) {}
      };
      es.onerror = function() { es.close(); };
      this._approvalSub = es;
    }
  },
  beforeUnmount() { if (this._approvalSub) this._approvalSub.close(); },
  template: `<aside id="rightbar" :class="{closed:!App.rightbarOpen}">
    <div class="right-tabs"><button class="right-tab" :class="{active:App.rightTab==='history'}" @click="App.rightTab='history';Q.loadHistory()"><span v-html="Icons.history"></span> 历史</button><button class="right-tab" :class="{active:App.rightTab==='favorites'}" @click="App.rightTab='favorites';Q.favoriteGroupFilter='';Q.loadFavorites()"><span v-html="Icons.star"></span> 收藏</button><!-- 「标注」tab 已于 2026-09-27 删除：按钮在、面板体在三个 rightTab 分支里一个都没有
             ⇒ 点开是一块空白。后端那套 /annotations 前端零调用、export_training_data 无调用方，
             本批不复活那条管线，但也不能留一枚骗人的死按钮。 --><button class="right-tab" :class="{active:App.rightTab==='approvals'}" @click="App.rightTab='approvals';loadApprovals()"><span v-html="Icons.approval"></span> 审批<span v-if="pendingCount>0" class="pending-badge">{{ pendingCount }}</span></button></div>
    <div class="panel-content">
      <div v-if="App.rightTab==='history'"><div v-if="Q.history.length" style="display:flex;gap:4px;padding:4px 6px"><input v-model="Q._histSearch" placeholder="搜索历史..." style="flex:1;font-size:10px;padding:3px 6px;border:1px solid var(--border);border-radius:3px;outline:none;background:var(--bg);color:var(--text)"><button class="hist-clear" :class="{'arm-on': Q.delArm==='history'}" @click="Q.clearHistory()" :title="Q.delArm==='history' ? '再点一次确认删除' : '删除未收藏的历史记录（收藏的不受影响）'"><span v-if="Q.delArm==='history'" class="arm-txt">确认删除</span><span v-else>${Icons.trash}</span></button></div><div v-if="!Q.history.length" class="empty-state">暂无查询历史</div>
        <div v-for="h in Q._histFiltered" :key="h.id" class="hist-item" :class="{expanded: expandedId===h.id}" @click="toggleExpand(h.id)">
          <button class="star" :class="{on:h.favorite}" @click.stop="Q.toggleFav(h)">{{ h.favorite?'★':'☆' }}</button>
          <div class="q" @dblclick.stop="fillInput(h.question)" :title="'双击直接填入'">{{ h.question }}</div>
          <div class="sql" :class="{expanded: expandedId===h.id}" @contextmenu.stop>{{ h.sql }}</div>
          <div v-if="expandedId===h.id && h.insight" class="hist-insight" @contextmenu.stop><span class="hist-insight-tag">{{ h.analysis_type||'洞察' }}</span>{{ h.insight }}</div>
          <div class="hist-expand" v-if="expandedId===h.id">
            <button class="hist-fill-btn" @click.stop="fillInput(h.question)" title="填入输入框"><span class="hist-fill-icon"></span> 填入</button>
          </div>
          <div class="meta hist-meta"><span class="hist-mode-tag" :class="h.analysis_type==='rag'?'rag':'sql'">{{ h.analysis_type==='rag'?'RAG':'SQL' }}</span>{{ h.created_at?.slice(0,16) }} {{ h.row_count?h.row_count+'行':'' }}<span v-if="h.from_cache" v-html="Icons.zap"></span></div>
        </div>
      </div>
      <div v-if="App.rightTab==='favorites'" style="display:flex;flex-direction:column;height:100%">
        <!-- 搜索 + 分组管理 -->
        <div style="padding:6px 8px;display:flex;flex-direction:column;gap:6px;border-bottom:1px solid var(--border);margin-bottom:2px">
          <!-- 搜索行 -->
          <div style="display:flex;gap:6px">
            <div style="flex:1;position:relative">
              <input :value="Q.favoriteSearch" @input="Q.favoriteSearch=$event.target.value" placeholder="搜索收藏..." style="width:100%;font-size:11px;padding:5px 8px 5px 22px;border:1px solid var(--border);border-radius:6px;outline:none;background:var(--bg);color:var(--text)">
              <span style="position:absolute;left:7px;top:50%;transform:translateY(-50%);color:var(--text-dim);pointer-events:none"><span class="icon-12" v-html="Icons.search"></span></span>
            </div>
            <button @click="Q._showNewGroup=!Q._showNewGroup" style="font-size:10px;border:1px dashed var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;padding:5px 8px;white-space:nowrap;flex-shrink:0">+</button>
          </div>
          <!-- 新建分组输入 -->
          <div v-if="Q._showNewGroup" style="display:flex;gap:4px">
            <input v-model="Q._newGroup" class="new-group-input" @keydown.enter.prevent="Q.doCreateGroup()" placeholder="新分组名称，回车创建" autofocus style="flex:1;font-size:10px;padding:4px 8px;border:1px solid var(--primary);border-radius:6px;outline:none;background:var(--bg);color:var(--text)">
            <button @click="Q.doCreateGroup()" style="font-size:10px;border:none;border-radius:6px;background:var(--primary);color:#fff;cursor:pointer;padding:4px 10px;white-space:nowrap">创建</button>
          </div>
          <!-- 分组标签行 -->
          <div style="display:flex;align-items:center;gap:4px;overflow-x:auto;scrollbar-width:none">
            <span style="font-size:9px;color:var(--text-dim);flex-shrink:0;letter-spacing:.5px;text-transform:uppercase">分组</span>
            <button @click="Q.favoriteGroupFilter='';Q.loadFavorites()" :style="{padding:'2px 10px',fontSize:'10px',borderRadius:'10px',border:'1px solid var(--border)',cursor:'pointer',background:'var(--bg)',color:'var(--text-muted)',flexShrink:0,whiteSpace:'nowrap',fontWeight:!Q.favoriteGroupFilter?'600':'400',borderColor:!Q.favoriteGroupFilter?'var(--primary)':'var(--border)'}">全部</button>
            <template v-for="g in Q.favoriteGroups" :key="g">
              <span v-if="Q._renamingGroup!==g" style="display:inline-flex;align-items:center;flex-shrink:0;white-space:nowrap;border:1px solid var(--border);border-radius:10px;overflow:hidden;transition:border-color .15s" :style="{borderColor:Q.favoriteGroupFilter===g?'var(--primary)':'var(--border)'}">
                <button @click="Q.favoriteGroupFilter=g;Q.loadFavorites(g)" @dblclick="g!=='默认'&&Q.startRenameGroup(g)" @contextmenu.prevent="g!=='默认'&&Q.deleteGroup(g)" :title="g==='默认'?'默认分组':g+' — 双击改名，右键删除（收藏将移回默认）'" style="padding:2px 8px;font-size:10px;border:none;cursor:pointer;background:transparent;color:var(--text-muted);outline:none">{{ g }}</button>
                <button v-if="g!=='默认'" class="group-del" :class="{'arm-on': Q.delArm==='group:'+g}" @click="Q.deleteGroup(g)" :title="Q.delArm==='group:'+g ? '再点一次确认删除' : '删除分组（收藏将移回默认）'"><span v-if="Q.delArm==='group:'+g" class="arm-txt">确认删除</span><span v-else>✕</span></button>
              </span>
              <input v-else v-model="Q._renameGroupName" class="rename-group-input" @keydown.enter="Q.finishRenameGroup(g)" @keydown.escape="Q._renamingGroup=null" @blur="Q.finishRenameGroup(g)" style="width:70px;font-size:10px;padding:2px 6px;border:1px solid var(--primary);border-radius:10px;outline:none;background:var(--bg);color:var(--text);flex-shrink:0">
            </template>
          </div>
        </div>
        <!-- 收藏列表 -->
        <div style="flex:1;overflow-y:auto;padding:0 8px">
          <div v-if="!Q.filteredFavorites.length" class="empty-state" style="padding:24px 8px;text-align:center">
            <div class="empty-star" style="margin-bottom:6px"><span v-html="Icons.star"></span></div>
            <div style="font-size:11px;color:var(--text-muted)">{{ Q.favorites.length ? '无匹配结果' : '还没有收藏' }}</div>
            <div v-if="!Q.favorites.length" style="font-size:10px;color:var(--text-dim);margin-top:2px">悬停问题气泡，点击 ☆ 即可收藏</div>
          </div>
          <div v-for="f in Q.filteredFavorites" :key="f.id" class="fav-card" :class="{expanded: expandedFavId===f.id}" @click="toggleFavExpand(f.id)" @dblclick="executeFav(f.question, f)">
            <!-- 标题行 -->
            <div class="fav-card-head">
              <div v-if="Q._editingFav!==f.id" @click.stop="Q._editingFav=f.id;Q._editFavName=f.name" style="flex:1;font-weight:600;font-size:12px;color:var(--text);cursor:text;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0" :title="'双击执行查询'">{{ f.name }}</div>
              <input v-else v-model="Q._editFavName" @keydown.enter="Q.updateFavorite(f.id,{name:Q._editFavName});Q._editingFav=null" @keydown.escape="Q._editingFav=null" @blur="Q.updateFavorite(f.id,{name:Q._editFavName});Q._editingFav=null" @click.stop style="flex:1;font-size:11px;padding:2px 4px;border:1px solid var(--primary);border-radius:4px;outline:none;background:var(--bg);color:var(--text)" autofocus>
              <span style="font-size:9px;padding:1px 6px;border-radius:8px;background:var(--primary-light);color:var(--primary);white-space:nowrap;flex-shrink:0">{{ f.group }}</span>
              <span v-if="f.published" title="已发布到问题库，业务侧可见" style="font-size:9px;padding:1px 6px;border-radius:8px;background:var(--success);color:#fff;white-space:nowrap;flex-shrink:0">已发布</span>
              <!-- 收录状态。🔴 为什么发布成功还不够、必须单显这一枚：入语料只发生在**发布那一刻**，
                   且要 analyst+（60）—— editor 发布时语料写入被跳过，而「已发布」本身是绿的。
                   没有这枚徽标，「发布了但没被收录」在界面上就是一次静默 no-op。
                   判据是服务端算好的 f.corpus_ingested（不在前端猜 tag）。 -->
              <span v-if="f.published && f.corpus_ingested" title="已作为 few-shot 示例收录进语料库" style="font-size:9px;padding:1px 6px;border-radius:8px;background:var(--primary);color:#fff;white-space:nowrap;flex-shrink:0">已收录</span>
              <span v-else-if="f.published" title="已发布到问题库，但**未**收录为 few-shot 示例（收录需要分析师及以上；可由分析师在语料库点「补收」）" style="font-size:9px;padding:1px 6px;border-radius:8px;background:var(--warning-bg,#fef3c7);color:var(--warning-text,#92400e);white-space:nowrap;flex-shrink:0">未收录</span>
              <button v-if="Q.canCurate" @click.stop="Q.publishFavorite(f.id, !f.published)" class="fav-card-pub" :class="{on:f.published}" :title="f.published?'已发布到问题库（点击下架）':'发布到问题库，业务侧即可浏览'">{{ f.published?'下架':'发布' }}</button>
              <button class="fav-card-del" :class="{'arm-on': Q.delArm==='fav:'+f.id}" @click.stop="Q.deleteFavorite(f.id)" :title="Q.delArm==='fav:'+f.id ? '再点一次确认删除' : '删除'"><span v-if="Q.delArm==='fav:'+f.id" class="arm-txt">确认删除</span><span v-else>${Icons.trash}</span></button>
            </div>
            <!-- 问题 -->
            <div class="fav-q" style="font-size:10px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-bottom:3px"><span v-html="Icons.chat"></span> {{ f.question }}</div>
            <!-- SQL 预览 -->
            <div class="fav-sql" :class="{expanded: expandedFavId===f.id}" @contextmenu.stop style="font-size:9px;color:var(--text-dim);font-family:var(--mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;background:var(--bg);padding:3px 6px;border-radius:4px">{{ f.sql || (f.analysis_type==='rag' ? '知识库问答' : '') }}</div>
            <div v-if="expandedFavId===f.id && f.insight" class="hist-insight" @contextmenu.stop><span class="hist-insight-tag">{{ f.analysis_type||'洞察' }}</span>{{ f.insight }}</div>
            <!-- 展开操作 -->
            <div v-if="expandedFavId===f.id" class="hist-expand" style="justify-content:flex-end;gap:6px">
              <button class="hist-fill-btn" @click.stop="fillFav(f.question)" title="仅填入输入框"><span class="hist-fill-icon"></span> 填入</button>
              <button class="hist-exec-btn" @click.stop="executeFav(f.question, f)" title="填入并执行">▶</button>
            </div>
            <!-- 底部操作 -->
            <div style="display:flex;align-items:center;gap:6px;margin-top:6px;padding-top:4px;border-top:1px solid var(--border)">
              <select @click.stop @change="Q.updateFavorite(f.id,{group:$event.target.value})" :value="f.group" style="font-size:10px;border:1px solid var(--border);border-radius:4px;padding:2px 4px;background:var(--bg);color:var(--text-muted);flex-shrink:0;cursor:pointer;outline:none">
                <option v-for="g in Q.favoriteGroups" :value="g">{{ g }}</option>
              </select>
              <span style="flex:1"></span>
              <span style="font-size:9px;color:var(--text-dim)">{{ f.created_at?.slice(0,10) }}</span>
            </div>
          </div>
        </div>
      </div>
      <div v-if="App.rightTab==='approvals'">
        <div v-if="pendingList.length===0&&historyList.length===0" class="empty-state">暂无审批记录</div>
        <!-- 待审批 -->
        <div v-if="pendingList.length>0" style="margin-bottom:12px">
          <div style="font-weight:600;font-size:12px;padding:6px 8px;display:flex;align-items:center;gap:6px;color:var(--warning-text,#92400e)">
            <span style="width:6px;height:6px;border-radius:50%;background:var(--warning,#eab308);display:inline-block;animation:pulse 2s infinite"></span>
            待审批 ({{ pendingList.length }})
          </div>
          <div v-for="a in pendingList" :key="a.id" style="margin:0 6px 6px;background:var(--surface);border:1px solid var(--border);border-radius:8px;overflow:hidden;transition:all .15s;cursor:pointer" @click="toggleApprovalExpand(a.id)" :style="{borderColor:expandedApprovalId===a.id?'var(--primary)':'var(--border)'}">
            <div style="padding:10px">
              <div style="display:flex;align-items:flex-start;gap:8px">
                <div style="flex:1;min-width:0">
                  <div style="font-weight:600;font-size:12px;line-height:1.4;margin-bottom:4px">{{ a.question||'（无描述）' }}</div>
                  <div style="display:flex;gap:8px;font-size:10px;color:var(--text-muted)">
                    <span style="display:inline-flex;align-items:center;gap:3px"><span v-html="Icons.user"></span> {{ a.submitter }}</span>
                    <span style="display:inline-flex;align-items:center;gap:3px"><span v-html="Icons.clock"></span> {{ (a.created_at||'').slice(5,16) }}</span>
                  </div>
                </div>
                <div style="display:flex;gap:4px;flex-shrink:0">
                  <button class="btn btn-sm" style="font-size:10px;padding:4px 10px;background:var(--success);color:#fff;border:none;border-radius:6px;cursor:pointer" @click.stop="doApprove(a.id)">通过</button>
                  <button class="btn btn-sm" style="font-size:10px;padding:4px 10px;background:var(--danger);color:#fff;border:none;border-radius:6px;cursor:pointer" @click.stop="doReject(a.id)">拒绝</button>
                </div>
              </div>
              <div v-if="expandedApprovalId===a.id" style="margin-top:10px;padding-top:10px;border-top:1px solid var(--border)">
                <div class="sql-block" style="font-size:11px;max-height:150px;overflow-y:auto;padding:8px 10px">{{ a.sql }}</div>
              </div>
            </div>
          </div>
        </div>
        <!-- 审批历史 -->
        <div v-if="historyList.length>0">
          <div style="font-weight:600;font-size:12px;padding:6px 8px;color:var(--text-muted)">审批记录</div>
          <div v-for="a in historyList" :key="a.id" style="margin:0 6px 4px;padding:8px 10px;border-radius:6px;cursor:pointer;font-size:11px;transition:background .1s;border-left:3px solid transparent" :style="{borderLeftColor:a.status==='approved'?'var(--success)':'var(--danger)'}" @click="toggleApprovalExpand(a.id)" @mouseenter="$event.currentTarget.style.background='var(--bg)'" @mouseleave="$event.currentTarget.style.background=''">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <div style="flex:1;min-width:0">
                <div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-bottom:2px">{{ a.question||a.sql.slice(0,40) }}</div>
                <div style="font-size:10px;color:var(--text-muted)">{{ a.submitter }} · {{ (a.created_at||'').slice(5,16) }}</div>
              </div>
              <span style="font-size:10px;flex-shrink:0;margin-left:8px;padding:2px 8px;border-radius:10px;font-weight:500" :style="{background:a.status==='approved'?'var(--success-light,#dcfce7)':'var(--danger-light,#fee2e2)',color:a.status==='approved'?'var(--success,#166534)':'var(--danger,#991b1b)'}">{{ a.status==='approved'?'已通过':'已拒绝' }}</span>
            </div>
            <div v-if="expandedApprovalId===a.id" style="margin-top:8px;padding-top:8px;border-top:1px solid var(--border)">
              <div style="font-size:10px;color:var(--text-muted);margin-bottom:6px">{{ a.reviewer?'审批人: '+a.reviewer+' · '+(a.reviewed_at||'').slice(5,16):'' }}</div>
              <div class="sql-block" style="font-size:10px;max-height:100px;overflow-y:auto;padding:6px 8px">{{ a.sql }}</div>
            </div>
          </div>
        </div>
    </div>
    </div>
  </aside>`,
});

/* 通用自定义单选下拉（方言/Prompt/洞察等）：与「库/数据源」下拉一致的交互
   （veil 点击外部收起、Esc 收起、多个下拉互斥、靠近视口底部自动向上翻转） */
app.component('app-select', {
  props: {
    options: Array,        // [{value,label,sub?}] 或 [string]
    modelValue: [String, Number],
    placeholder: { type:String, default:'' },
    title: { type:String, default:'' },
    width: { type:Number, default:150 },   // 按钮 max-width（px）
    loading: { type:Boolean, default:false },
  },
  emits: ['update:modelValue', 'change'],
  data() { return { open:false, up:false, maxH:320 }; },
  computed: {
    items() {
      return (this.options||[]).map(o => typeof o === 'string' ? {value:o, label:o} : {value:o.value, label:o.label, sub:o.sub});
    },
    label() {
      if (this.loading) return '加载中…';
      const hit = this.items.find(i => String(i.value) === String(this.modelValue));
      return hit ? hit.label : (this.placeholder || '请选择');
    },
  },
  mounted() {
    document.addEventListener('app-select:open', this._onOtherOpen);
    document.addEventListener('keydown', this._onKey);
  },
  beforeUnmount() {
    document.removeEventListener('app-select:open', this._onOtherOpen);
    document.removeEventListener('keydown', this._onKey);
  },
  methods: {
    toggle() { if (this.open) this.close(); else this.openIt(); },
    openIt() {
      this.position(); this.open = true;
      document.dispatchEvent(new CustomEvent('app-select:open', {detail: this}));  // 通知其它 app-select 收起
      if (window.QueryStore) { window.QueryStore.dbSelOpen = false; window.QueryStore.dsSelOpen = false; }
    },
    close() { this.open = false; },
    _onOtherOpen(e) { if (e.detail !== this) this.open = false; },
    _onKey(e) { if (e.key === 'Escape') this.open = false; },
    position() {
      const btn = this.$el ? this.$el.querySelector('.db-multi-btn') : null;
      const vh = window.innerHeight || 600;
      const natural = Math.min(320, vh*0.55);
      if (!btn) { this.up=false; this.maxH=natural; return; }
      const r = btn.getBoundingClientRect();
      const below = vh - r.bottom, above = r.top;
      if (below < natural+8 && above >= below) { this.up=true; this.maxH=Math.min(320, Math.max(60, above-8)); }
      else { this.up=false; this.maxH=Math.min(320, Math.max(60, below-8)); }
    },
    pick(item) { this.$emit('update:modelValue', item.value); this.$emit('change', item.value); this.close(); },
  },
  template: `<span class="db-multi" :class="{ 'db-multi-up': up }" style="display:inline-flex;max-width:100%">
    <button type="button" class="db-multi-btn" :style="{maxWidth: (width||150)+'px'}" @click="toggle()" :title="title || label">
      <span class="db-multi-val" :class="{dim: !modelValue}">{{ label }}</span>
      <span class="db-multi-caret">▾</span>
    </button>
    <div v-if="open" class="db-multi-veil" @click="close()"></div>
    <div v-if="open" class="db-multi-menu" @click.stop :style="{ maxHeight: maxH + 'px' }">
      <div class="db-multi-body">
        <div v-if="!items.length" style="padding:10px 12px;color:var(--text-muted)">暂无选项</div>
        <div v-for="it in items" :key="it.value" class="db-multi-opt" :class="{checked: String(it.value)===String(modelValue)}" @click="pick(it)">
          <span class="db-multi-check">{{ String(it.value)===String(modelValue) ? '✓' : '' }}</span>
          <span class="db-multi-text">{{ it.label }}<span v-if="it.sub" class="db-multi-sub">{{ it.sub }}</span></span>
        </div>
      </div>
    </div>
  </span>`
});

/* QueryControls */
app.component('query-controls', {
  data() { return { settingsOpen: false }; },
  template: `<div class="controls">
    <svg class="ctrl-defs" aria-hidden="true"><defs>
      <linearGradient id="ctrl-rainbow" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="#ef4444"/><stop offset="16%" stop-color="#f97316"/><stop offset="33%" stop-color="#facc15"/><stop offset="50%" stop-color="#22c55e"/><stop offset="66%" stop-color="#06b6d4"/><stop offset="83%" stop-color="#3b82f6"/><stop offset="100%" stop-color="#8b5cf6"/>
      </linearGradient>
    </defs></svg>
      <label class="ctrl-toggle"><input type="checkbox" :checked="Q.opts.masking" @change="Q.toggleMasking()"><span class="mini-switch"></span><span class="toggle-label">脱敏</span></label>
    <span class="ctrl-sep"></span>
    <button class="ctrl-clear" @click="Q.messages=[];Q.currentResult=null" title="清屏">清屏</button>
    <div class="qa-controls">
      <div class="qa-switch">
        <button :class="{active: Q.opts.qaMode==='sql'}" @click="Q.setQAMode('sql')" title="SQL 问答（NL2SQL 生成并执行）">SQL 问答</button>
        <button :class="{active: Q.opts.qaMode==='rag'}" @click="Q.setQAMode('rag')" title="RAG 问答（基于知识库文档直接回答）">RAG 问答</button>
      </div>
      <div class="ctrl-group" :title="Q.opts.qaMode==='rag' ? 'RAG 问答使用的知识库：可选单个库，或整个文件夹（跨其下全部库检索）' : 'SQL 生成时使用的业务文档背景：选中才注入，不选则不注入'"><svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M1.5 2H6a2.5 2.5 0 0 1 2.5 2.5V14a2 2 0 0 0-2-2H1.5z"/><path d="M14.5 2H10a2.5 2.5 0 0 0-2.5 2.5V14a2 2 0 0 1 2-2h4.5z"/></svg><span class="ctrl-label">知识库</span>
        <div class="kb-picker">
          <button type="button" class="kb-picker-btn" @click="Q.kbSelOpen=!Q.kbSelOpen">
            <span class="kb-picker-val" :title="Q.kbSelLabel()"><span v-if="Q.opts.kbTarget==='folder'" v-html="Icons.folderOpen"></span> {{ Q.kbSelLabel() }}</span>
            <span class="kb-picker-caret">▾</span>
          </button>
          <div v-if="Q.kbSelOpen" class="kb-picker-veil" @click="Q.kbSelOpen=false"></div>
          <div v-if="Q.kbSelOpen" class="kb-picker-menu">
            <div class="kb-picker-head"><span>检索范围</span><span class="kb-picker-hint">点文件夹名 = 跨其下全部库检索</span></div>
            <div class="kb-picker-body">
              <div class="kb-picker-opt" :class="{active: Q.opts.kbTarget===''}" @click="Q.kbPick('','')">
                <span class="kb-picker-ico kb-picker-ico-muted" v-html="Icons.database"></span>
                <span class="kb-picker-text">{{ Q.opts.qaMode==='rag' ? '默认（租户默认库）' : '不使用知识库' }}</span>
              </div>
              <template v-if="Q.kbGroups().groups.length">
                <div class="kb-picker-sec">文件夹</div>
                <template v-for="g in Q.kbGroups().groups" :key="g.id">
                  <div class="kb-picker-folder" :class="{active: Q.opts.kbTarget==='folder' && Q.opts.kbId===g.id}">
                    <span class="kb-picker-fcaret" @click="Q.kbToggleFolder(g.id)">{{ Q.kbExpanded[g.id] ? '▾' : '▸' }}</span>
                    <span class="kb-picker-ico kb-picker-fico" v-html="Q.kbExpanded[g.id] ? Icons.folderOpen : Icons.folder"></span>
                    <span class="kb-picker-fname" @click="Q.kbPick('folder', g.id)" :title="'跨库检索文件夹：'+g.name">{{ g.name }}</span>
                    <span class="kb-picker-count">{{ g.kbs.length }}</span>
                  </div>
                  <template v-if="Q.kbExpanded[g.id]">
                    <div v-for="k in g.kbs" :key="k.id" class="kb-picker-opt kb-picker-kb" :title="k.name" :class="{active: Q.opts.kbTarget==='kb' && Q.opts.kbId===k.id}" @click="Q.kbPick('kb', k.id)">
                      <span class="kb-picker-ico" v-html="Icons.doc"></span>
                      <span class="kb-picker-text">{{ k.name }}</span>
                    </div>
                  </template>
                </template>
              </template>
              <template v-if="Q.kbGroups().root.length">
                <div class="kb-picker-sec">根级知识库</div>
                <div v-for="k in Q.kbGroups().root" :key="k.id" class="kb-picker-opt kb-picker-kb" :title="k.name" :class="{active: Q.opts.kbTarget==='kb' && Q.opts.kbId===k.id}" @click="Q.kbPick('kb', k.id)">
                  <span class="kb-picker-ico" v-html="Icons.doc"></span>
                  <span class="kb-picker-text">{{ k.name }}</span>
                </div>
              </template>
              <div v-if="Q.kbGroups().groups.length===0 && Q.kbGroups().root.length===0" class="kb-picker-empty">暂无知识库</div>
            </div>
          </div>
        </div>
      </div>
    </div>
    <button class="query-settings-btn" :class="{open: settingsOpen}" @click="settingsOpen=!settingsOpen" title="查询设置">${Icons.gear}</button>
    <div class="query-settings" v-show="settingsOpen">
    <div class="ctrl-group">
      <span class="ctrl-item" title="目标 SQL 方言"><svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 1.8h7a1.5 1.5 0 0 1 1.5 1.5v5a1.5 1.5 0 0 1-1.5 1.5H8.3L6 13.8V9.8H4.5a1.5 1.5 0 0 1-1.5-1.5v-5A1.5 1.5 0 0 1 4.5 1.8z"/><path d="M5.6 5.2h4.8"/><path d="M5.6 7.2h3.2"/></svg><span class="ctrl-label">方言</span> <app-select title="目标 SQL 方言" :model-value="Q.opts.dialect" :options="['SQL','MySQL','PostgreSQL','SQLite','Oracle']" @update:model-value="Q.opts.dialect=$event" width="130"></app-select></span>
      <span class="ctrl-item" title="查询目标数据源（空间级多库，切换后左侧 Schema 与查询目标跟随）"><svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="8" cy="4" rx="5.5" ry="2.2"/><path d="M2.5 4v4c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2V4"/><path d="M2.5 8v4c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2V8"/></svg><span class="ctrl-label">数据源</span>
        <div class="db-multi ds-multi" :class="{ 'db-multi-up': Q.dsSelUp }">
          <button type="button" class="db-multi-btn ds-multi-btn" @click="Q.toggleDsSel()" :title="Q.dsSelLabel()">
            <span class="db-multi-val">{{ Q.dsSelLabel() }}</span>
            <span class="db-multi-caret">▾</span>
          </button>
          <div v-if="Q.dsSelOpen" class="db-multi-veil" @click="Q.closeDsSel()"></div>
          <div v-if="Q.dsSelOpen" class="db-multi-menu" @click.stop :style="{ maxHeight: (Q._dsSelMenuMaxH||320) + 'px' }">
            <div class="db-multi-head"><span>选择数据源</span></div>
            <div class="db-multi-body">
              <div class="db-multi-section-title">默认连接</div>
              <div class="db-multi-opt" :class="{checked: !Q.opts.datasourceId}" @click="Q.selectDs('')"><span class="db-multi-check">{{ !Q.opts.datasourceId ? '✓' : '' }}</span><span class="db-multi-text">默认数据库</span></div>
              <div v-if="App.can('system_config') && !Q.datasources.length" class="db-multi-opt" @click="Q.closeDsSel();App.datasourceOpen=true" title="连接本空间的数据源"><span class="db-multi-check"></span><span class="db-multi-text"><span style="color:var(--primary);font-weight:600">＋</span> 连接本空间数据源</span></div>
              <div v-if="Q.datasources.length" class="db-multi-section-title">数据源</div>
              <div v-for="d in Q.datasources" :key="d.id" class="db-multi-opt" :class="{checked: Q.opts.datasourceId===d.id}" @click="Q.selectDs(d.id)"><span class="db-multi-check">{{ Q.opts.datasourceId===d.id ? '✓' : '' }}</span><span class="db-multi-text">{{ d.name }}<span class="db-multi-sub">{{ d.db_type }}{{ d.host ? (' · '+d.host) : '' }}</span></span></div>
            </div>
          </div>
        </div>
      </span>
      <span class="ctrl-item" v-if="Q.opts.datasourceId && Q._effectiveDatasource() && !Q._effectiveDatasource().db_name && Q._effectiveDatasource().db_type==='mysql'" title="实例级 MySQL 数据源：勾选一个或多个库，左侧 Schema 与查询目标跟随；跨库问答引用选中的全部库"><svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><rect x="2.8" y="1.8" width="10.4" height="12.4" rx="1.5"/><path d="M2.8 6.2h10.4"/><path d="M2.8 10.6h10.4"/></svg><span class="ctrl-label">库</span>
        <div class="db-multi" :class="{ 'db-multi-up': Q.dbSelUp }">
          <button type="button" class="db-multi-btn" @click="Q.toggleDbSel()" :title="Q.dbSelLabel()">
            <span class="db-multi-val" :class="{dim: !Q.opts.dbName && !(Q.opts.dbNames && Q.opts.dbNames.length)}">{{ Q.dbLoading ? '加载中…' : Q.dbSelLabel() }}</span>
            <span class="db-multi-caret">▾</span>
          </button>
          <div v-if="Q.dbSelOpen" class="db-multi-veil" @click="Q.closeDbSel()"></div>
          <div v-if="Q.dbSelOpen" class="db-multi-menu" @click.stop :style="{ maxHeight: (Q._dbSelMenuMaxH||320) + 'px' }">
            <div class="db-multi-head"><span>选择数据库</span><span class="db-multi-hint"><a @click.stop="Q.setDbSelAll()">全选</a><a @click.stop="Q.setDbSelNone()" style="margin-left:8px">清空</a></span></div>
            <div class="db-multi-body">
              <div v-if="Q.dbLoading" style="padding:12px;text-align:center"><span class="spinner"></span></div>
              <div v-for="d in Q.databases" :key="d" class="db-multi-opt" :class="{checked: Q._dbSelDraft.includes(d), disabled: Q.dbSelDisabled(d)}" @click="Q.toggleDb(d)" :title="Q.dbSelDisabled(d) ? '系统库不可作为问答目标' : ''"><span class="db-multi-check">{{ Q.dbSelDisabled(d) ? '✕' : (Q._dbSelDraft.includes(d) ? '✓' : '') }}</span><span class="db-multi-text">{{ d }}</span></div>
            </div>
            <div class="db-multi-foot"><button type="button" class="btn btn-primary" style="padding:3px 14px;font-size:12px" @click="Q.saveDbSelection()">应用</button></div>
          </div>
        </div>
      </span>
      <span class="ctrl-item" v-else-if="Q.opts.datasourceId && Q._effectiveDatasource() && !Q._effectiveDatasource().db_name" title="实例级数据源选中的库：选哪个库，左侧 Schema 与查询目标跟随哪个库"><svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><rect x="2.8" y="1.8" width="10.4" height="12.4" rx="1.5"/><path d="M2.8 6.2h10.4"/><path d="M2.8 10.6h10.4"/></svg><span class="ctrl-label">库</span> <select class="ctrl-narrow" v-model="Q.opts.dbName" @change="Q.switchDb($event.target.value)"><option value="">{{ Q.dbLoading ? '加载中…' : '请选择数据库' }}</option><option v-for="d in Q.databases" :value="d">{{ d }}</option></select></span>
    </div>
    <span class="ctrl-sep"></span>
    <div class="ctrl-group">
      <span class="ctrl-item" title="NL2SQL 生成提示词模板"><svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M5 1.8h4l3.2 3.2v7.3a1.7 1.7 0 0 1-1.7 1.7H5a1.7 1.7 0 0 1-1.7-1.7V3.5a1.7 1.7 0 0 1 1.7-1.7z"/><path d="M9 1.8v3.2h3.2"/><path d="M5.4 8.3h5.2"/><path d="M5.4 10.4h5.2"/><path d="M5.4 12.5h3.2"/></svg><span class="ctrl-label">Prompt</span> <app-select title="NL2SQL 生成提示词模板" :model-value="Q.selectedTplId" :options="[{value:'',label:'默认'}, ...(Q.templates||[]).map(t=>({value:t.id,label:t.name+(t.is_default?'⭐':'')}))]" @update:model-value="Q.selectedTplId=$event" width="130"></app-select></span>
      <button class="ctrl-edit" @click="App.tplModalOpen=true" title="编辑 Prompt 模板">✎</button>
    </div>
    <div class="ctrl-group">
      <span class="ctrl-item" title="洞察分析提示词模板"><svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M8 1.9a4.5 4.5 0 1 0 0 9a4.5 4.5 0 0 0 0-9z"/><path d="M6 11.7h4"/><path d="M6.6 13.6h2.8"/></svg><span class="ctrl-label">洞察</span> <app-select title="洞察分析提示词模板" :model-value="Q.insightTemplateId" :options="[{value:'',label:'默认通用'}, ...(Q.insightTemplates||[]).map(t=>({value:t.id,label:t.name+(t.is_default?'⭐':'')}))]" @update:model-value="Q.insightTemplateId=$event" width="130"></app-select></span>
      <button class="ctrl-edit" @click="App.insightTplOpen=true" title="编辑洞察模板">✎</button>
    </div>
    <div class="ctrl-group" title="时间回溯：本次查询按所选爬虫版本快照时刻的数据执行（不改动现网表）；留空=实时库">
      <span class="ctrl-item" title="时间回溯：选择 crawl 版本快照，本次查询按该时刻数据执行（不动现网表）；留空=实时库"><svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="8" r="5.6"/><path d="M8 4.6V8l2.4 1.6"/></svg><span class="ctrl-label" :style="Q.opts.asOf ? 'color:var(--primary);font-weight:600' : ''">回溯</span><select class="ctrl-narrow" :style="Q.opts.asOf ? 'border-color:var(--primary)' : ''" v-model="Q.opts.asOf" @click="Q.loadVersions()" @change="Q.asofOpen=false"><option value="">{{ Q.versions.length ? '实时库（默认）' : (Q._versionsLoaded ? '无版本快照' : '实时库') }}</option><option v-for="v in Q.versions" :key="v.id" :value="v.id">{{ v.label }}</option></select><button v-if="Q.opts.asOf" class="ctrl-edit" @click="Q.clearAsof()" title="清除回溯，回到实时库">✕</button></span>
    </div>
    <span class="ctrl-sep"></span>
    <div class="ctrl-group" title="本体增强（实验）：提示词里的关联列表只给本次问题相关的连表子图；开启后使用独立语义缓存。关闭 = 与原先完全一致">
      <span class="ctrl-item">
        <svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="3.4" r="1.9"/><circle cx="3.6" cy="11.4" r="1.9"/><circle cx="12.4" cy="11.4" r="1.9"/><path d="M7 5.1 4.5 9.7"/><path d="M9 5.1l2.5 4.6"/><path d="M5.5 11.4h5"/></svg>
        <label class="ctrl-toggle" title="本体增强（实验）：只改提示词与语义缓存，不改问题本身"><input type="checkbox" :checked="Q.opts.ontology" @change="Q.setOntology($event.target.checked)"><span class="toggle-label">本体增强</span><span class="mini-switch"></span></label>
      </span>
    </div>
    <span class="ctrl-sep"></span>
    <div class="ctrl-group" title="洞察输出风格：选择结果以文字段落还是结构化卡片展示">
      <svg class="ctrl-icon" viewBox="0 0 16 16" fill="none" stroke="url(#ctrl-rainbow)" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><rect x="1.3" y="2" width="4.7" height="12" rx="0.8"/><rect x="8" y="4" width="6.7" height="4.6" rx="0.8"/><rect x="8" y="10.7" width="2.7" height="3.3" rx="0.8"/><rect x="12" y="10.7" width="2.7" height="3.3" rx="0.8"/></svg><span class="ctrl-label">输出格式</span>
      <div class="seg" title="洞察输出风格：选择结果以文字段落还是结构化卡片展示">
        <button class="seg-opt" :class="{active: App.insightFormat==='text'}" @click="App.setInsightFormat('text')" title="自然语言连续段落，适合阅读型报告">文字</button>
        <button class="seg-opt" :class="{active: App.insightFormat==='card'}" @click="App.setInsightFormat('card')" title="按模板分块展示，适合仪表盘视图">卡片</button>
      </div>
      <label title="结果最多返回多少行"><span class="ctrl-label">最大行数</span> <input type="number" v-model.number="Q.opts.maxRows" min="1" max="500" @change="Q.opts.maxRows=Math.min($event.target.value,500)"></label>
      <label class="ctrl-toggle" title="在生成的 SQL 代码块上方显示中文解释（会增加一次 LLM 调用）"><input type="checkbox" :checked="Q.opts.explain" @change="Q.opts.explain=$event.target.checked"><span class="toggle-label">SQL 解释</span><span class="mini-switch"></span></label>
    </div>
    </div>
  </div>`,
});

/* ER Modal */
// 边的两个来源：① 数据库**真实外键**（实线，旧行为）② 语义层**表关联**（虚线，`GET /semantic`），
// 后者才是本体 `join_paths` 用的那份 —— 很多生产库没有外键（或跨库外键不可用），只画 ① 会让
// 「加了表却一根线都没有」。两条并存，线型/图例区分来源，⛔ 不静默合成一种线。
//
// 交互：滚轮/双指缩放、拖节点改布局、空白处拖动平移（`roam` + `draggable`），
// 工具条只留 复位 / 连接字段开关（曾放过 ± 按钮，用户反馈"没啥用" ⇒ 滚轮够了，别加回来）。
// 隐藏连接字段标签是刻意的：30+ 条边的标签会糊成一团，字段默认只进 tooltip（悬停看），
// 要看全貌时再点工具条打开。
// 分组**不写死表名正则**（那只有演示库好看，换行业全落「其他」）：优先用语义层的分类
// （`GET /semantic/table-groups`，从指标/术语的 category 反推「表→业务分类」），
// 语义里没提到的表再按**表名前缀**分组（`case_account` → `case_*`），最后才是「其他」。
const ER_PALETTE = ['#6366f1','#10b981','#f59e0b','#0ea5e9','#ec4899','#8b5cf6','#14b8a6','#ef4444','#84cc16','#f97316'];
const ERModal = Vue.reactive({ open:false, schema:[], chart:null,
                                rels:[], relLoaded:false, relDenied:false,
                                groups:{}, grpLoaded:false,
                                relShown:0, relAvail:0, showFields:false,
                                selName:'', selCols:[] });
ERModal.loadRels = () => {
  // 缺省可用：没有 semantic 权限 ⇒ 403 ⇒ 回落纯外键图（比整图不画好）。
  // 403 记进 relDenied，同一次会话不再反复打接口；正常取到后每次重开都重取（语义关联会改）。
  if (ERModal.relLoaded || ERModal.relDenied) return Promise.resolve();
  ERModal.relLoaded = true;
  return fetch('/api/v1/semantic')
    .then(r => { if(!r.ok){ ERModal.relDenied = (r.status === 403); return null; } return r.json(); })
    .then(d => { ERModal.rels = (d && d.relations) || []; })
    .catch(() => { ERModal.rels = []; });
};
// 表→业务分组：同样 fail-soft（没权限/没配语义 ⇒ 空表 ⇒ 前端按表名前缀回落）
ERModal.loadGroups = () => {
  if (ERModal.grpLoaded) return Promise.resolve();
  ERModal.grpLoaded = true;
  return fetch('/api/v1/semantic/table-groups')
    .then(r => (r.ok ? r.json() : null))
    .then(d => { ERModal.groups = (d && d.table_categories) || {}; })
    .catch(() => { ERModal.groups = {}; });
};
// 纯函数：把 schema + 关联算成 ECharts 的节点/边。⛔ 不碰 DOM，方便开关「连接字段」时只重算边。
ERModal.build = () => {
  const dark = App.theme === 'dark';
  const baseName = n => String(n || '').split('.').pop();
  // 分类三档：① 语义层给的业务分类（后端 `semantic/groups.py`）② 表名前缀 ③ 「其他」。
  const catOf = (n) => {
    const b = baseName(n).toLowerCase();
    const hit = ERModal.groups[b];
    if (hit) return hit;
    const i = b.indexOf('_');
    return i > 0 ? b.slice(0, i) + '_*' : '其他';   // 前缀组名带 `_*`，别让人误认成业务分类
  };
  // 顺序 = 表在 schema 里的出现顺序（稳定）；「其他」永远排最后（图例观感）
  const catNames = [];
  ERModal.schema.forEach(t => { const c = catOf(t.name); if (!catNames.includes(c)) catNames.push(c); });
  const othersAt = catNames.indexOf('其他');
  if (othersAt >= 0) { catNames.splice(othersAt, 1); catNames.push('其他'); }
  const cats = catNames.map((c, i) => ({
    name: c,
    color: c === '其他' ? (dark ? '#64748b' : '#94a3b8') : ER_PALETTE[i % ER_PALETTE.length],
  }));
  const catIdx = new Map(cats.map((c, i) => [c.name, i]));
  const nodes = ERModal.schema.map(t => ({
    name: t.name, category: catIdx.get(catOf(t.name)),
    value: (t.columns || []).length,
    symbolSize: 30 + Math.min(26, (t.columns || []).length * 2),
  }));
  // 表名大小写不敏感地解析两端。⚠️ `/schema` 可能给**限定名**（`库.表`），而语义关联里是
  // `表.列` ⇒ 两套键都登记；跨库同名表会串到最后一个，与 [⑭] 那条已知边界是同一件事。
  const byLower = new Map();
  nodes.forEach(n => {
    byLower.set(n.name.toLowerCase(), n.name);
    const b = baseName(n.name);
    if (b) byLower.set(b.toLowerCase(), n.name);
  });
  const links = [], seen = new Set();
  // 返回**是否真的画了**：图例里那个数字必须=画出的线，⛔ 不是"取到几条关联"
  // （外键与语义关联常常描述同一对列 ⇒ 去重后语义那条不再画，仍数它就是在谎报）。
  const addLink = (s, t, fromCol, toCol, kind) => {
    if (!s || !t || s === t) return false;
    const key = [s, t].sort().join('|') + '|' + [fromCol, toCol].sort().join('|');  // 无向去重：同一对列只画一条
    if (seen.has(key)) return false; seen.add(key);
    links.push({
      source: s, target: t, fromCol, toCol, kind,
      label: { show: ERModal.showFields, formatter: fromCol + '→' + toCol,
               fontSize: 9, color: dark ? '#94a3b8' : '#64748b' },
      lineStyle: kind === 'fk'
        ? { color: dark ? '#64748b' : '#94a3b8', width: 1.1 }
        : { color: '#d97706', width: 1.2, type: 'dashed' },
    });
    return true;
  };
  const splitCol = v => { const p = String(v || '').split('.'); return p.length >= 2 ? [p[p.length-2], p[p.length-1]] : null; };
  ERModal.schema.forEach(t => (t.foreign_keys || []).forEach(fk => {
    addLink(t.name, byLower.get(String(fk.referred_table || '').toLowerCase()),
            fk.column, fk.referred_column, 'fk');
  }));
  let sem = 0, avail = 0;
  const MAX_SEM = 400;   // 关联上千条时力导向图会变毛球：先设上界，超出请用聚焦
  ERModal.rels.forEach(rel => {
    const fp = splitCol(rel.from_col), tp = splitCol(rel.to_col); if (!fp || !tp) return;
    const s = byLower.get(fp[0].toLowerCase()), t = byLower.get(tp[0].toLowerCase()); if (!s || !t) return;
    avail++;                                  // 两端都是本屏可见的表（解析不到的不计入）
    if (sem >= MAX_SEM) return;
    if (addLink(s, t, fp[1], tp[1], 'sem')) sem++;
  });
  return { dark, cats, nodes, links, sem, avail };
};
ERModal.option = (b) => {
  const { dark, cats, nodes, links } = b;
  const esc = s => String(s == null ? '' : s)
    .replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
  return {
    backgroundColor: 'transparent',
    textStyle: { fontFamily: 'inherit' },
    tooltip: {
      confine: true,
      backgroundColor: dark ? '#1e293b' : '#fff',
      borderColor: dark ? '#334155' : '#e2e8f0',
      textStyle: { color: dark ? '#e2e8f0' : '#1e293b', fontSize: 12 },
      formatter: (p) => {
        if (p.dataType === 'edge') {
          const d = p.data || {};
          return `<b>${esc(d.source)}</b> → <b>${esc(d.target)}</b><br/>`
               + `<span style="opacity:.75">${esc(d.fromCol)} → ${esc(d.toCol)}</span><br/>`
               + `<span style="opacity:.55">${d.kind === 'fk' ? '数据库外键' : '语义关联'}</span>`;
        }
        return `<b>${esc(p.name)}</b><br/><span style="opacity:.7">`
             + (p.value == null ? '—' : `${p.value} 列`) + '</span>';
      },
    },
    legend: [{
      data: cats.map(c => c.name), top: 6, left: 10, itemWidth: 9, itemHeight: 9, itemGap: 14,
      textStyle: { color: dark ? '#94a3b8' : '#64748b', fontSize: 11 },
      inactiveColor: dark ? '#475569' : '#cbd5e1',
    }],
    series: [{
      type: 'graph', layout: 'force', roam: true, draggable: true,
      scaleLimit: { min: 0.25, max: 4 },
      force: { repulsion: 340, edgeLength: [120, 260], gravity: 0.08, friction: 0.2 },
      layoutAnimation: true,
      categories: cats.map(c => ({ name: c.name, itemStyle: { color: c.color } })),
      data: nodes, links,
      lineStyle: { color: dark ? '#475569' : '#cbd5e1', opacity: 0.9, curveness: 0.08 },
      itemStyle: { borderColor: dark ? '#0b1220' : '#fff', borderWidth: 2,
                   shadowBlur: 10, shadowColor: 'rgba(15,23,42,.18)' },
      label: { show: true, position: 'bottom', distance: 5, fontSize: 11,
               color: dark ? '#cbd5e1' : '#334155', fontWeight: 500 },
      emphasis: { focus: 'adjacency', scale: 1.08,
                  itemStyle: { borderWidth: 3 }, lineStyle: { width: 2.2, opacity: 1 } },
      // 悬停某张表时把不相干的节点/线压暗 —— 30 条边全亮着时根本看不出这张表连去哪
      blur: { itemStyle: { opacity: 0.15 }, label: { opacity: 0.15 }, lineStyle: { opacity: 0.05 } },
    }],
  };
};
// 点节点 ⇒ 右下角列出该表的列结构（数据就在 `ERModal.schema` 里，不再打接口）。
// `columns` 形状：`[{name, type, nullable, primary_key, comment}]`（db/connector.py:49）。
ERModal.select = (name) => {
  const t = ERModal.schema.find(x => x.name === name);
  if (!t) return;
  ERModal.selName = t.name;
  ERModal.selCols = (t.columns || []).slice();   // 复制：模板只读，别把 schema 里的数组交出去
};
ERModal.clearSel = () => {
  ERModal.selName = ''; ERModal.selCols = [];
  if (ERModal.chart) ERModal.chart.dispatchAction({ type:'unfocusNodeAdjacency', seriesIndex:0 });
};
ERModal.bindEvents = () => {
  const ch = ERModal.chart; if (!ch) return;
  ch.off('click');
  ch.on('click', (p) => {
    if (p.dataType === 'node') {
      ERModal.select(p.name);
      // 点中后保持"邻接高亮"（悬停时由 emphasis.focus 做，点中要靠 action 钉住）
      ch.dispatchAction({ type:'focusNodeAdjacency', seriesIndex:0, dataIndex: p.dataIndex });
      return;
    }
    if (p.dataType === 'edge' || p.componentType === 'legend') return;  // 边/图例不改变选择
    ERModal.clearSel();                                                  // 点空白 → 收起面板
  });
  // `chart.on('click')` 只在命中图元时触发；点画布空白要靠 zrender 的 click（`ev.target` 为空）。
  // ⚠️ 别写 `getZr().off('click')` —— 那会把 ECharts 自己的图元分发一并摘掉，节点点不动。
  ch.getZr().on('click', (ev) => { if (!ev.target) ERModal.clearSel(); });
};
ERModal.draw = () => {
  const el = document.getElementById('er-chart');
  if (!el || !ERModal.open || !document.contains(el)) return;   // 弹层已关 → 放弃，下次 open 会重绘
  if (ERModal.chart) ERModal.chart.dispose();
  ERModal.chart = echarts.init(el);
  // 弹层开着时改窗口大小/转屏 ⇒ 画布不跟着变就会被裁。⚠️ 监听只挂一次，close 时摘掉
  // （dispose 之后还留着的监听会对着死实例调 resize ⇒ 控制台报错）。
  if (!ERModal._onResize) {
    ERModal._onResize = () => { if (ERModal.chart) ERModal.chart.resize(); };
    window.addEventListener('resize', ERModal._onResize);
  }
  const b = ERModal.build();
  ERModal.relShown = b.sem; ERModal.relAvail = b.avail;
  ERModal.chart.setOption(ERModal.option(b));
  ERModal.bindEvents();   // setOption 不会清监听，但 resetView 会 dispose 重建 ⇒ 每次 init 都绑一遍
};
ERModal.render = () => {
  const el = document.getElementById('er-chart'); if(!el)return;
  ensureECharts(false)
    .then(() => ERModal.loadRels())
    .then(() => ERModal.loadGroups())
    .then(() => ERModal.draw())
    .catch(() => {
      if (document.contains(el) && ERModal.open) el.innerHTML = window.CHART_LOAD_ERR_HTML;
      Q.toast('关系图谱加载失败', 'error');
    });
};
ERModal.refreshLinks = () => {
  // 只换边（不动节点坐标/缩放）：merge 模式下 force 布局会沿用既有位置
  if (ERModal.chart) ERModal.chart.setOption({ series: [{ links: ERModal.build().links }] });
};
// 唯一收口：✕ 与 ESC 都走这里（手写两套关窗路径必有一处漏摘监听/dispose）
ERModal.close = () => {
  ERModal.open = false; ERModal.relLoaded = false;   // 下次打开重取关联（语义关联会改）
  ERModal.grpLoaded = false;                         // 分类同理：语义编辑后重开会重取
  ERModal.selName = ''; ERModal.selCols = [];        // 列结构面板不跨次保留
  if (ERModal._onResize) { window.removeEventListener('resize', ERModal._onResize); ERModal._onResize = null; }
  if (ERModal.chart) { ERModal.chart.dispose(); ERModal.chart = null; }
};
app.component('er-modal', {
  setup() { return { ER: ERModal }; },
  methods: {
    close() { ERModal.close(); },
    resetView() { ERModal.draw(); },
    toggleFields() { ERModal.showFields=!ERModal.showFields; ERModal.refreshLinks(); },
    clearSel() { ERModal.clearSel(); },
  },
  template: `<div class="modal-overlay" :class="{open:ER.open}" id="er-modal"><div class="modal-box er-box"><h2><span class="h2-ico" v-html="Icons.nodes"></span> 表关系图谱 <span class="er-count">{{ ER.schema.length }} 张表</span><button class="modal-close" @click="close">✕</button></h2><div class="er-bar"><div class="er-legend"><span><i class="er-line"></i>数据库外键</span><span v-if="ER.relAvail"><i class="er-line sem"></i>语义关联 {{ ER.relShown }}<template v-if="ER.relAvail > ER.relShown"> / 可见 {{ ER.relAvail }}</template></span><span class="er-tip">滚轮缩放 · 拖动节点 · 点表看列</span></div><div class="er-acts"><button :class="{on:ER.showFields}" @click="toggleFields">连接字段</button><button @click="resetView">复位</button></div></div><div class="er-stage"><div id="er-chart" class="er-canvas"></div><div class="er-cols" v-if="ER.selName"><div class="er-cols-head"><span class="er-cols-title" :title="ER.selName">{{ ER.selName }}</span><span class="er-cols-count">{{ ER.selCols.length }} 列</span><button class="er-cols-x" title="收起" @click.stop="clearSel">✕</button></div><div class="er-cols-list" v-if="ER.selCols.length"><div class="er-col" v-for="c in ER.selCols" :key="c.name" :title="c.comment || ''"><span class="er-col-name">{{ c.name }}</span><span v-if="c.primary_key" class="er-col-pk">PK</span><span class="er-col-type">{{ c.type }}</span></div></div><div class="er-cols-empty" v-else>（这张表没有列信息）</div></div></div></div></div>`,
});

/* Toast —— 外观全在 css/toast.css（`.toast-host` 管定位、`.toast-item` 管样子）。
   🔴 这里**刻意不留任何内联样式**：原来整块是内联的，正是它让提示条看着像浏览器原生弹窗，
   而且硬编码的 `#065f46`/`#fff`/`var(--primary)` 全不跟深色主题走。改回内联 = 这个 bug 复发。
   ⚠️ `:class="t.type"` 直接吃 `Q.toast(text, type)` 的 type（success/error/warn/info），
   所以 toast.css 里必须为**每一个** type 留一档配色 —— 见 tests/test_portal_toast_css.py。 */
app.component('toast-container', {
  template: `<div class="toast-host"><div v-for="t in Q.toasts" :key="t.id" class="toast-item" :class="t.type">{{ t.text }}</div></div>`,
});

/* Param Templates Modal */
app.component('param-templates', {
  props: ['open'],
  emits: ['close'],
  data() { return { name:'', question:'', sql:'' }; },
  methods: {
    save() { if(!this.name||!this.question)return; Q.saveParamTemplate(this.name,this.question,this.sql); this.name='';this.question='';this.sql=''; },
  },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="max-width:700px;max-height:75vh"><h2><span class="h2-ico" v-html="Icons.copy"></span> 查询参数模板 <button class="modal-close" @click="$emit('close')">✕</button></h2><div style="display:flex;gap:12px;flex:1;overflow:hidden"><div style="width:200px;border-right:1px solid var(--border);overflow-y:auto"><div v-if="!Q.paramTemplates.length" class="empty-state">暂无模板</div><div v-for="t in Q.paramTemplates" :key="t.id" style="padding:6px 8px;cursor:pointer;font-size:11px" @click="Q.applyParamTemplate(t)"><strong>{{ t.name }}</strong><div style="color:var(--text-muted);font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{{ t.question }}</div></div></div><div style="flex:1;display:flex;flex-direction:column;gap:6px"><input v-model="name" placeholder="模板名称" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><input v-model="question" placeholder="自然语言模板" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><textarea v-model="sql" placeholder="SQL 模板 (可选)" rows="6" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><button class="btn btn-sm btn-primary" @click="save"><span v-html="Icons.save"></span> 保存模板</button></div></div></div></div>`,
});

/* Shortcuts Modal */
/* TPL Modal */
app.component('tpl-modal', {
  props: ['open'], emits: ['close'],
  data() { return { editingId:null, name:'', desc:'', sys:'', usr:'', vars:{}, tplList:[], history:[], curVersion:1, maxVersions:50, showHistory:false, rollbackArm:null }; },
  async mounted() { try{const r=await fetch('/api/v1/prompts/variables').then(r=>r.json());this.vars=r.variables||{};}catch(e){} },
  methods: {
    async _initModal() { await this.load(); if(this.tplList.length)this.select(this.tplList[0].id); else this.newTpl(); },
    async load() { try{this.tplList=await fetch('/api/v1/prompts').then(r=>r.json());}catch(e){} },
    select(id) { const t=this.tplList.find(x=>x.id===id); if(!t)return; this.editingId=id; this.name=t.name; this.desc=t.description; this.sys=t.system_prompt; this.usr=t.user_prompt; this.curVersion=t.version||1; this.rollbackArm=null; this.history=[]; if(this.showHistory)this.loadHistory(); },
    /* P1-1 历史版本：默认收起（模板屏的主任务是编辑，不是考古）。 */
    async toggleHistory() { this.showHistory=!this.showHistory; if(this.showHistory)await this.loadHistory(); },
    async loadHistory() { if(!this.editingId||this.editingId==='__new__'){this.history=[];return;} try{const r=await fetch('/api/v1/prompts/'+this.editingId+'/history'); if(!r.ok){this.history=[];return;} const d=await r.json(); this.history=d.versions||[]; this.curVersion=d.current_version||this.curVersion; this.maxVersions=d.max_versions||50;}catch(e){this.history=[];} },
    /* 两击回滚（与删除同一条武装态纪律）：回滚写的是当前值，误点一次就得再找回旧版本。 */
    async rollback(v) { if(this.rollbackArm!==v){this.rollbackArm=v;return;} const r=await fetch('/api/v1/prompts/'+this.editingId+'/rollback',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({version:v})}); this.rollbackArm=null; if(!r.ok){Q.toast('回滚失败：该版本可能已被清理','error');return;} const t=await r.json(); await this.load(); this.select(t.id); await this.loadHistory(); Q.loadTemplates(); if(t.snapshot_saved===false)Q.toast('已回滚，但回滚前的内容没有留档成功','warn'); else Q.toast('✅ 已回滚到 v'+v,'success'); },
    newTpl() { this.editingId='__new__'; this.name=''; this.desc=''; this.sys=''; this.usr=''; this.curVersion=1; this.rollbackArm=null; this.history=[]; },
    insertVar(v) { this.sys += '{'+v+'}'; },
    /* 校验失败与「已保存」原来都用**原生 alert** 打断流程；改走本站既有的 toast（右下角）。
       成功那条留着：模板列表在左栏，用户改了正文后未必看得出「刚才那次保存成了」。 */
    async save() { if(!this.name||!this.sys)return Q.toast('名称和System Prompt不能为空','error'); const body=JSON.stringify({name:this.name,description:this.desc,system_prompt:this.sys,user_prompt:this.usr}); if(this.editingId==='__new__'){const r=await fetch('/api/v1/prompts',{method:'POST',headers:{'Content-Type':'application/json'},body}); if(!r.ok)return Q.toast('保存失败','error'); const t=await r.json();this.editingId=t.id;Q.toast('✅ 已保存','success');}else{const r=await fetch('/api/v1/prompts/'+this.editingId,{method:'PUT',headers:{'Content-Type':'application/json'},body}); if(!r.ok)return Q.toast('保存失败','error'); const t=await r.json();/* 🔴 留档失败必须说出来：否则用户以为有回滚点，而它恰好是空的 */ if(t.snapshot_saved===false)Q.toast('已保存，但旧版本没有留档成功（无法回滚到它）','warn'); else Q.toast('✅ 已保存','success');} await this.load(); this.select(this.editingId); if(this.showHistory)await this.loadHistory(); await Q.loadTemplates(); },
    async setDefault() { if(!this.editingId||this.editingId==='__new__')return; await fetch('/api/v1/prompts/'+this.editingId+'/default',{method:'POST'}); await this.load(); await Q.loadTemplates(); },
    /* 两击删除（原为原生 confirm）：首击只武装 —— 键 'tpl' 在本组件内唯一即可（弹窗一次只开一个）。 */
    async del() { if(!this.editingId||this.editingId==='__new__'||this.editingId.startsWith('builtin_'))return; if(!this.armDelete('tpl'))return; await fetch('/api/v1/prompts/'+this.editingId,{method:'DELETE'}); this.editingId=null; await this.load(); await Q.loadTemplates(); },
  },
  computed: { isBuiltin() { return (this.editingId||'').startsWith('builtin_'); } },
  mounted() { this._initModal(); },
  template: '<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:960px;height:80vh"><h2><span class="h2-ico" v-html="Icons.prompt"></span> Prompt 模板 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2><div style="display:flex;gap:14px;flex:1;overflow:hidden"><div style="width:200px;border-right:1px solid var(--border);overflow-y:auto"><button class="btn btn-sm btn-primary" @click="newTpl" style="width:100%;margin-bottom:6px">+ 新建</button><div v-for="t in tplList" :key="t.id" style="padding:6px 8px;cursor:pointer;border-radius:4px;font-size:11px;margin-bottom:1px" :style="{background:editingId===t.id?\'var(--primary-light)\':\'\',borderLeft:editingId===t.id?\'2px solid var(--primary)\':\'\'}" @click="select(t.id)">{{ t.name }} <span v-if="t.is_default" style="font-size:9px;color:var(--success)">默认</span><span v-if="(t.id||\'\').indexOf(\'builtin_\')===0" style="font-size:9px;color:var(--text-dim)"> 内置</span><span style="font-size:9px;color:var(--text-dim)"> v{{ t.version||1 }}</span></div></div><div style="flex:1;display:flex;flex-direction:column;gap:6px;overflow-y:auto"><div style="display:flex;flex-wrap:wrap;gap:3px"><span v-for="(desc,k) in vars" :key="k" style="font-size:10px;background:var(--primary-light);color:var(--primary);padding:2px 6px;border-radius:3px;cursor:pointer;font-family:monospace" @click="insertVar(k)" :title="desc">{{ \'{\'+k+\'}\' }}</span></div><input v-model="name" placeholder="模板名称" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><input v-model="desc" placeholder="用途说明" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><label style="font-size:11px;color:var(--text-muted)">System Prompt</label><textarea v-model="sys" rows="10" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><label style="font-size:11px;color:var(--text-muted)">User Prompt</label><textarea v-model="usr" rows="3" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><div style="display:flex;align-items:center;gap:8px"><button class="btn btn-sm btn-ghost" @click="toggleHistory" :disabled="isBuiltin||editingId===\'__new__\'" style="font-size:11px"><span class="icon-12" v-html="Icons.history"></span> 历史版本 v{{ curVersion }}{{ showHistory?\' ▲\':\' ▼\' }}</button><span v-if="showHistory" style="font-size:10px;color:var(--text-muted)">每模板只留最近 {{ maxVersions }} 版 · 回滚本身也留档</span></div><div v-if="showHistory" style="border:1px solid var(--border);border-radius:4px;max-height:170px;overflow-y:auto;flex-shrink:0"><div v-for="h in history" :key="h.version" style="padding:5px 8px;border-bottom:1px solid var(--border)"><div style="display:flex;align-items:center;gap:6px;font-size:11px"><strong style="color:var(--primary)">v{{ h.version }}</strong><span style="flex:1;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ h.name||\'(未命名)\' }} · {{ h.system_len }} 字</span><span style="font-size:10px;color:var(--text-dim);white-space:nowrap">{{ (h.created_at||\'\').slice(0,10) }} {{ h.author||\'\' }}</span><button class="btn btn-sm btn-ghost" :class="{\'arm-on\':rollbackArm===h.version}" @click="rollback(h.version)" style="font-size:10px;padding:1px 6px;color:var(--danger);white-space:nowrap">{{ rollbackArm===h.version?\'确认回滚\':\'回滚\' }}</button></div><div v-if="h.preview" style="font-size:10px;color:var(--text-dim);font-family:var(--mono);margin-top:2px;max-height:28px;overflow:hidden">{{ h.preview }}</div></div><div v-if="!history.length" style="padding:8px;font-size:11px;color:var(--text-muted)">暂无历史版本：旧内容在下次保存时才留档。</div></div><div style="display:flex;gap:6px;justify-content:flex-end"><button class="btn btn-sm btn-ghost" @click="insertJSON" style="color:var(--primary)"><span v-html="Icons.copy"></span> JSON示例</button><button class="btn btn-sm btn-ghost" @click="setDefault"><span v-html="Icons.star"></span> 设为默认</button><button class="btn btn-sm btn-ghost" :class="{\'arm-on\':delArm===\'tpl\'}" @click="del" style="color:var(--danger)" :disabled="isBuiltin"><span v-if="delArm===\'tpl\'" class="arm-txt">确认删除</span><template v-else><span v-html="Icons.trash"></span> 删除</template></button><button class="btn btn-sm btn-primary" @click="save" :disabled="isBuiltin"><span v-html="Icons.save"></span> 保存</button></div></div></div></div></div>',
});

/* Insight Template Modal */
app.component('insight-tpl-modal', {
  props: ['open'], emits: ['close'],
  data() { return { editingId:null, name:'', desc:'', insightPrompt:'', followupPrompt:'', jsonFormat:false, jsonTemplate:'', jsonError:'', showJsonPreview:false, saved:false, tplList:[] }; },
  methods: {
    async _initModal() { await this.load(); if(this.tplList.length)this.select(this.tplList[0].id); else this.newTpl(); },
    async load() { try{this.tplList=await fetch('/api/v1/insight-templates').then(r=>r.json());}catch(e){} },
    select(id) { const t=this.tplList.find(x=>x.id===id); if(!t)return; this.editingId=id; this.name=t.name; this.desc=t.description; this.insightPrompt=t.insight_system_prompt; this.followupPrompt=t.followup_system_prompt; this.jsonFormat=t.json_format==null?false:!!t.json_format; this.jsonTemplate=t.json_template||''; },
    newTpl() { this.editingId='__new__'; this.name=''; this.desc=''; this.insightPrompt=''; this.followupPrompt=''; this.jsonFormat=false; this.jsonTemplate=''; },
    async save() { if(this.isBuiltin) return; if(!this.name||!this.insightPrompt)return Q.toast('名称和洞察 Prompt 不能为空','error'); this.jsonError=''; if(this.jsonFormat && this.jsonTemplate.trim()){ try{ JSON.parse(this.jsonTemplate.trim()); }catch(e){ this.jsonError='❌ JSON格式错误: '+e.message; return; } } const body=JSON.stringify({name:this.name,description:this.desc,insight_system_prompt:this.insightPrompt,followup_system_prompt:this.followupPrompt,json_format:this.jsonFormat, json_template:this.jsonTemplate}); if(this.editingId==='__new__'){const r=await fetch('/api/v1/insight-templates',{method:'POST',headers:{'Content-Type':'application/json'},body});const t=await r.json();this.editingId=t.id;}else{await fetch('/api/v1/insight-templates/'+this.editingId,{method:'PUT',headers:{'Content-Type':'application/json'},body});} await this.load(); await Q.loadInsightTemplates(); this.saved=true; setTimeout(()=>{ this.saved=false; }, 2000); },
    async setDefault() { if(!this.editingId||this.editingId==='__new__')return; await fetch('/api/v1/insight-templates/'+this.editingId+'/default',{method:'POST'}); await this.load(); await Q.loadInsightTemplates(); },
    /* 两击删除（原为原生 confirm）：键 'itpl' 与上面 Prompt 模板弹窗的 'tpl' 分开 —— 两个弹窗是
       两个组件、各自的 delArm 本来就独立，分开命名只是为了调试时一眼看出是哪张表。 */
    async del() { if(!this.editingId||this.editingId==='__new__'||this.editingId.startsWith('builtin_'))return; if(!this.armDelete('itpl'))return; await fetch('/api/v1/insight-templates/'+this.editingId,{method:'DELETE'}); this.editingId=null; await this.load(); await Q.loadInsightTemplates(); },
    insertJSON() { this.showJsonPreview=!this.showJsonPreview; },
  },
  computed: { isBuiltin() { return (this.editingId||'').startsWith('builtin_'); } },
  mounted() { this._initModal(); },
  template: '<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:800px;height:75vh"><h2><span class="h2-ico" v-html="Icons.brain"></span> 洞察 Prompt 模板 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2><div style="display:flex;gap:14px;flex:1;overflow:hidden"><div style="width:200px;border-right:1px solid var(--border);overflow-y:auto"><button class="btn btn-sm btn-primary" @click="newTpl" style="width:100%;margin-bottom:6px">+ 新建</button><div v-for="t in tplList" :key="t.id" style="padding:6px 8px;cursor:pointer;border-radius:4px;font-size:11px;margin-bottom:1px" :style="{background:editingId===t.id?\'var(--primary-light)\':\'\',borderLeft:editingId===t.id?\'2px solid var(--primary)\':\'\'}" @click="select(t.id)">{{ t.name }} <span v-if="t.is_default" style="font-size:9px;color:var(--success)">默认</span><span v-if="(t.id||\'\').indexOf(\'builtin_\')===0" style="font-size:9px;color:var(--text-dim)"> 内置</span></div></div><div style="flex:1;display:flex;flex-direction:column;gap:6px;overflow-y:auto"><div v-if="isBuiltin" class="hint-info" style="border-radius:6px;padding:8px 12px;font-size:11px;display:flex;align-items:center;gap:6px"><span class="icon-12" v-html="Icons.lock"></span> 内置模板不可修改，请点 <strong>+ 新建</strong> 创建副本后自定义编辑</div><div style="display:flex;align-items:center;gap:8px;margin-bottom:4px"><label class="toggle"><input type="checkbox" v-model="jsonFormat" :disabled="isBuiltin"><span class="slider"></span></label><span style="font-size:12px;color:var(--text)">JSON 格式输出</span><span style="font-size:10px;color:var(--text-muted)">（卡片模式需要 JSON 格式）</span></div><input v-model="name" placeholder="模板名称" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px" :disabled="isBuiltin"><input v-model="desc" placeholder="用途说明" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><label style="font-size:11px;color:var(--text-muted)">洞察 System Prompt</label><textarea v-model="insightPrompt" rows="10" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><label style="font-size:11px;color:var(--text-muted)">追问 System Prompt</label><textarea v-model="followupPrompt" rows="4" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><div v-if="jsonFormat" style="margin-top:4px"><label style="font-size:11px;color:var(--text-muted)">🃏 JSON 卡片模板 (定义卡片标题和数量)</label><textarea v-model="jsonTemplate" rows="5" :disabled="isBuiltin"  style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--primary);border-radius:4px;resize:vertical;width:100%;background:var(--primary-light)" ></textarea><div v-if="jsonError" style="font-size:11px;color:var(--danger);margin-top:2px">{{ jsonError }}</div></div><div v-if="showJsonPreview" class="json-preview-card"><div class="json-preview-header"><strong><span v-html="Icons.copy"></span> JSON 输出格式预览</strong><button @click="showJsonPreview=false">✕</button></div><pre>{\n  &quot;cards&quot;: [\n    { &quot;title&quot;: &quot;标题1&quot;, &quot;body&quot;: &quot;内容1&quot; },\n    { &quot;title&quot;: &quot;标题2&quot;, &quot;body&quot;: &quot;内容2&quot; }\n  ]\n}</pre></div><div style="display:flex;gap:6px;justify-content:flex-end;align-items:center"><span v-if="saved" style="font-size:11px;color:var(--success);font-weight:500;display:inline-flex;align-items:center;gap:3px"><span class="icon-12" v-html="Icons.check"></span> 已保存</span><button class="btn btn-sm btn-ghost" @click="insertJSON" style="color:var(--primary)"><span v-html="Icons.copy"></span> JSON格式预览</button><button class="btn btn-sm btn-ghost" @click="setDefault"><span v-html="Icons.star"></span> 设为默认</button><button class="btn btn-sm btn-ghost" :class="{\'arm-on\':delArm===\'itpl\'}" @click="del" style="color:var(--danger)" :disabled="isBuiltin"><span v-if="delArm===\'itpl\'" class="arm-txt">确认删除</span><template v-else><span v-html="Icons.trash"></span> 删除</template></button><button class="btn btn-sm btn-primary" @click="save" :disabled="isBuiltin"><span v-html="Icons.save"></span> 保存</button></div></div></div></div></div>',
});

/* Corpus Panel —— 语料库（few-shot 示例）管理：看得到、能修剪「发布收藏」喂出来的那批示例。
   2026-09-27 从**独立弹窗**（旧的 `corpus-modal` + 左栏那枚 `Icons.cube` 入口）搬进「语义层配置」
   弹窗的语料 tab（用户拍板：左栏 10 枚图标里它不值一席，而这屏与术语/指标/语义包同属「让模型更准的配置」）。
   🔴 换容器不改**语义**：它仍是那条回路唯一的可视/可修面 —— 入语料只发生在**发布那一刻**
   （`PUT /favorites/{id}/published` 的副作用），所以必须能看见收进去了什么、能单条删、
   能补收漏掉的、能硬重建索引。读面要 analyst+（与 `GET /examples` 同档），入口门是
   `App.can('template')`（在 semantic-modal 的 tab 条上）；计数由服务端返回的 tags 现算，不缓存。 */
app.component('corpus-panel', {
  data() { return { loading: false, expandedId: '', busyId: '', savedId: '', errId: '', errMsg: '' }; },
  computed: {
    /* 🔴 `list` **必须**是 computed、指向 `Q.corpus`，⛔ 不能是 data 里的一份拷贝 ——
       拷贝只在 mounted 那一次同步；删除走的是 `Q.deleteCorpusExample` → `Q.loadCorpus()`，
       更新的是 `Q.corpus`，拷贝看不见 ⇒ 界面上「删了但那一行还在」，要关了重开才消失。
       ⚠️ 同理**不把 `ex.` 的字段拷进本地**（编辑态存 `Q._editCorpus*` 而不是 data）—— 拷一份
       `ex.question` 就等于又开了一张会不同步的副本，正是这条闸门要防的那类 bug。 */
    list() { return Q.corpus || []; },
    /* 计数口径 = **召回口径**：`badge` 判「来源」、这两个数判「会不会进用户问答的提示词」。
       🔴 两者是同一件事的两面（`human_only` 就是按 auto 家族过滤），所以这里也用 `isHuman`，
       ⛔ 不用老的 `isCurated`（它判标签，会把「手工加进来的、没有任何标签的」示例算进自动桶，
       与提示词里那句「用户问答只召回策展/手工」自相矛盾）。 */
    nCurated() { return this.list.filter(e => this.isHuman(e)).length; },
    nAuto() { return this.list.length - this.nCurated; },
  },
  methods: {
    /* 老口径（按标签分桶），只作**兜底**：服务端没下发 `ex.source` 时（旧版本）才用。 */
    isCurated(ex) {
      const t = (ex.tags) || [];
      return t.indexOf('curated') >= 0 || t.some(x => typeof x === 'string' && x.indexOf('fav:') === 0);
    },
    /* 这条示例**会不会被用户问答召回**（= 服务端 `retrieve(human_only=True)` 的判据）。
       判来源而不判标签，理由同上。 */
    isHuman(ex) {
      const k = ((ex.source) || {}).kind;
      if (k) return k !== 'auto' && k !== 'auto_agent';
      return this.isCurated(ex);
    },
    isUnverified(ex) { return ((ex.tags) || []).indexOf('unverified') >= 0; },
    /* 🔴 徽标以**服务端下发的 `ex.source.kind`** 为准，⛔ 别再用本地那套标签猜：编辑一条自动示例
       会给她补上 `curated` 标签（`PUT /examples/{id}` 的提升逻辑）⇒ 一条**没有任何来源收藏**的
       条目会被猜成「策展」，用户会问「这条是从哪儿来的」。本地那套只作兜底。 */
    badge(ex) {
      const k = ((ex.source) || {}).kind || '';
      if (k === 'curated') return '策展';
      if (k === 'auto_agent') return '自动·调度';
      if (k === 'auto') return '自动';
      if (k === 'manual') return '手工';
      return this.sourceOf(ex);
    },
    /* 兜底文案（服务端无 source 时）。⚠️ 与 `badge` 同一套词，⛔ 别再改回「人工」。 */
    sourceOf(ex) {
      const t = (ex.tags) || [];
      if (this.isCurated(ex)) return '策展';
      if (t.indexOf('auto_agent') >= 0) return '自动·调度';
      if (t.indexOf('auto') >= 0) return '自动';
      return '手工';
    },
    /* 收起时**顺手清掉编辑态**：不清的话下次展开会又跳进编辑框、里面是上一次没保存的字。 */
    toggle(id) {
      if (this.expandedId === id) { this.expandedId = ''; Q.cancelEditCorpus(); }
      else this.expandedId = id;
    },
    /* 只负责刷 `Q.corpus`（`list` 是它的 computed 视图，不在这里赋值）。 */
    async load() { this.loading = true; await Q.loadCorpus(); this.loading = false; },
    edit(ex) { Q.startEditCorpus(ex); this.expandedId = ex.id; this.savedId = ''; this.errId = ''; this.errMsg = ''; },
    cancelEdit() { Q.cancelEditCorpus(); },
    /* 🔴 保存的键盘入口只有两个：**Ctrl/Cmd+Enter** 与 **Esc**。
       ⛔ 不许 `@blur` 保存、也不许裸 `@keydown.enter` —— 多行 SQL 上两者都是错的：回车会被当成
       保存（敲个换行就提交），而 `@blur` + 点「保存」会各触发一次 PUT（blur 先到）。
       先例就在本文件的收藏改名（`app.js:1625` 同挂 enter/blur）—— 单行输入框受得住，多行 SQL 受不住。 */
    onKey(ex, e) {
      if (e.key === 'Escape') { e.preventDefault(); this.cancelEdit(); return; }
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); this.save(ex); }
    },
    async save(ex) {
      if (this.busyId) return;
      const q = (Q._editCorpusQuestion || '').trim();
      const s = (Q._editCorpusSql || '').trim();
      // 两个框**总是一起提交**，所以两个都必须非空（后端同口径地 400），先本地拦一次省个往返。
      if (!q || !s) {
        this.errId = ex.id;
        this.errMsg = !q ? '问题不能为空' : 'SQL 不能为空';
        Q.toast(this.errMsg, 'error');
        return;
      }
      this.busyId = ex.id; this.errId = ''; this.errMsg = '';
      const res = await Q.updateCorpusExample(ex.id, { question: q, sql: s });
      this.busyId = '';
      if (!res.ok) {
        // 列表不变 ⇒ 不出声就是静默 no-op。行内留一份 + 右上角弹一次（403 与 400 语法错都在这里分档）。
        this.errId = ex.id; this.errMsg = res.detail || '保存失败';
        Q.toast('保存失败：' + this.errMsg, 'error', 6000);
        return;
      }
      Q.cancelEditCorpus();
      const r = res.resp || {};
      if (r.indexed === false) {
        // 「屏幕对、模型错」：DB 已是新内容、向量还是旧的，而检索是从向量反解内容的、不读 DB。
        Q.toast(r.detail || '已保存，但向量索引写入失败 —— 模型仍在用旧内容，请在语料屏点「重建索引」', 'error', 8000);
      } else if ((r.warnings || []).length) {
        Q.toast('已保存（表/字段未通过校验，已标记「待核」）', 'warn', 6000);
      } else if (r.source_state === 'unpublished') {
        Q.toast('已保存到语料；来源收藏已下架，本次改动未回写收藏', 'warn', 6000);
      } else if (r.source_state === 'missing') {
        Q.toast('已保存到语料；来源收藏已被删除，本次改动只落在语料里', 'warn', 6000);
      }
      // 🔴 成功**必须出声**：本屏既有口径是「成功不弹」（因为删除/重建/补收成功时屏幕自己变了），
      //    但编辑成功后屏幕**不变**（展开区里还是刚敲的那些字）⇒ 破例给一枚**行内**的「已保存」。
      this.savedId = ex.id;
      clearTimeout(this._savedTimer);
      this._savedTimer = setTimeout(() => { this.savedId = ''; }, 4000);
    },
  },
  /* 挂载即读一次 —— 面板由 `v-if="tab==='corpus'"` 控制，所以是**切到语料 tab 那一刻**才发请求
     （不会因为打开语义弹窗就为所有角色拉一遍语料）。 */
  mounted() { this.load(); },
  unmounted() { clearTimeout(this._savedTimer); Q.cancelEditCorpus(); },
  template: `<div class="corpus-panel"><div class="corpus-toolbar"><span class="corpus-hint">few-shot 示例 · 共 {{ list.length }} 条 · 人工 {{ nCurated }} · 自动 {{ nAuto }} —— 生成 SQL 时按语义相似度检索、注入提示词；<strong>用户问答只召回「策展/手工」的示例</strong>，自动沉淀的那些只供智能调度自己使用。发布问题库收藏会自动收录（需分析师及以上）。</span><button class="btn btn-sm btn-ghost" :class="{'arm-on':Q.delArm==='corpus-sync'}" @click="Q.syncCorpus()" title="把「已发布到问题库、但不在语料里」的收藏补收进来（重复点幂等）"><span v-if="Q.delArm==='corpus-sync'" class="arm-txt">确认补收</span><span v-else><span v-html="Icons.download"></span> 补收已发布</span></button><button class="btn btn-sm btn-ghost" :class="{'arm-on':Q.delArm==='corpus-rebuild'}" @click="Q.rebuildCorpusIndex()" title="删掉向量集合、按当前语料全量重灌 —— 清掉幽灵向量（含入库时向量写失败的那些）"><span v-if="Q.delArm==='corpus-rebuild'" class="arm-txt">确认重建</span><span v-else><span v-html="Icons.refresh"></span> 重建索引</span></button></div><div v-if="!list.length" class="empty-state">语料库是空的 —— 在问题库里发布一条带 SQL 的收藏即可收录（需分析师及以上）；已被别的角色发布过的可在上方点「补收已发布」</div><div class="corpus-list"><div v-for="ex in list" :key="ex.id" class="corpus-row"><div class="corpus-row-head" @click="toggle(ex.id)"><span class="corpus-src" :class="isHuman(ex) ? 'curated' : 'auto'">{{ badge(ex) }}</span><span class="corpus-q" :title="ex.question">{{ ex.question }}</span><span v-if="isUnverified(ex)" class="corpus-badge-unverified" title="表名/字段不在当前空间默认库的白名单里（跨库收藏会落在这里）—— 已收录，但建议核对">待核</span><span class="corpus-id">{{ ex.id }}</span><button class="corpus-del" :class="{'arm-on':Q.delArm==='corpus:'+ex.id}" @click.stop="Q.deleteCorpusExample(ex.id)" :title="Q.delArm==='corpus:'+ex.id ? '再点一次确认删除' : '从语料库删除（该示例不再被检索）'"><span v-if="Q.delArm==='corpus:'+ex.id" class="arm-txt">确认删除</span><span v-else v-html="Icons.trash"></span></button></div><div v-if="expandedId===ex.id" class="corpus-detail"><div class="corpus-src-line"><template v-if="!ex.source">来源：{{ sourceOf(ex) }}（服务端未下发来源详情）</template><template v-else-if="ex.source.kind==='curated'"><span v-if="ex.source.unknown" class="corpus-src-warn">来源收藏这次读不出来（收藏服务异常，不等于被删除）—— 改动只落在语料里</span><span v-else-if="ex.source.missing" class="corpus-src-warn">来源收藏已被删除（这条成了孤儿）—— 改动只落在语料里</span><template v-else>来自收藏「<strong>{{ ex.source.name || '未命名' }}</strong>」<span v-if="ex.source.group"> · 分组：{{ ex.source.group }}</span><span v-if="ex.source.published"> · 已发布到问题库</span><span v-else class="corpus-src-warn"> · 已下架（改动不回写收藏）</span><span v-if="ex.source.favorited_at"> · 收藏于 {{ ex.source.favorited_at.slice(0,16) }}</span></template></template><template v-else-if="ex.source.kind==='auto' || ex.source.kind==='auto_agent'">自动沉淀的示例（未经人工审核，用户问答不召回）—— 编辑一次即转为人工</template><template v-else>手工添加的示例（没有来源收藏）</template></div><template v-if="Q._editCorpusId===ex.id"><label class="corpus-edit-label">问题</label><textarea class="corpus-edit" rows="2" v-model="Q._editCorpusQuestion" @keydown="onKey(ex,$event)"></textarea><label class="corpus-edit-label">SQL</label><textarea class="corpus-edit corpus-edit-sql" rows="7" v-model="Q._editCorpusSql" @keydown="onKey(ex,$event)"></textarea><div class="corpus-edit-actions"><span v-if="errId===ex.id" class="corpus-save-err">{{ errMsg }}</span><span v-else class="corpus-edit-hint">Ctrl / ⌘ + Enter 保存 · Esc 取消 —— 改的是收藏的问答内容，收藏卡片标题（名称）不变</span><button class="btn btn-sm btn-ghost" @click="cancelEdit">取消</button><button class="btn btn-sm btn-primary" :disabled="busyId===ex.id" @click="save(ex)">{{ busyId===ex.id ? '保存中…' : '保存' }}</button></div></template><template v-else><div class="corpus-sql-head"><span v-if="savedId===ex.id" class="corpus-saved">已保存 —— 模型下次检索即用新内容</span><button class="corpus-edit-btn" @click="edit(ex)" title="改这条示例的问题与 SQL（同步写回来源收藏，并立即更新向量索引）"><span class="icon-12" v-html="Icons.edit"></span> 编辑</button></div><pre class="corpus-sql">{{ ex.sql }}</pre></template></div></div></div></div>`,
});

/* 语义条目表单（术语 / 指标共用）—— **内联在条目卡片下方**展开（用户实测反馈）。
   独立成组件的原因：同一份表单要出现在**两个位置**（编辑=紧贴那条卡下方 / 新增=列表顶部），
   在父模板里复制两份迟早漂移。⛔ 别再把它挪回列表末尾：那样点哪条都一样、且看不出在编辑谁。 */
app.component('semantic-item-form', {
  /* `reviewOn` = 本空间开了审核 ⇒ 保存按钮如实写「提交审核」，别让人以为点完就生效。
     `revision` = `{version, pending}`（`version`=已生效的最新版本号，0 表示还没历史）；
     `pending` 时标题行挂「有待审改动」，因为**卡片与表单里的值仍是正式值**（待审内容不在 /semantic 里）。 */
  props: { tab: String, form: Object, editing: Object, aclRoles: Array,
    owners: { type: Array, default: () => [] },
    /* 上级术语候选（术语层级 ③）。父组件下发整份术语表，⛔ 不在子组件里自己拉。
       `form.id` 不在其中（新增）时全部可选。 */
    terms: { type: Array, default: () => [] },
    /* 试跑（SQL 型指标）：结果/忙态/错误由**父组件**持有 —— 保存成功后父组件会 `resetForm`
       收起表单，预览状态必须跟它一起清，放在子组件自己的 data 里会留下上一次的结果。 */
    preview: { type: Object, default: () => null },
    previewBusy: Boolean,
    previewError: { type: String, default: '' },
    /* AI 生成口径：忙态与结果都由**父组件**持有 —— 同试跑的理由（`resetForm` 要一起清，
       否则上一次的警告会挂在下一条新表单上）。`aiInfo` = `{error, warnings[], tables[]}`。 */
    aiBusy: Boolean,
    aiInfo: { type: Object, default: () => null },
    /* 正在润色的字段名。只点亮**被点的那个** sparkle（见父组件 `polishField` 注释）。 */
    polishField: { type: String, default: '' },
    reviewOn: Boolean, revision: { type: Object, default: () => ({ version: 0, pending: false }) } },
  emits: ['save', 'remove', 'polish', 'toggle-role', 'close', 'history', 'preview', 'ai-draft', 'ai-draft-sql'],
  data() {
    /* 上级术语的「分组」筛选：`null` = 自动（跟随当前上级/本条目的分组），
       字符串 = 用户**显式**选过的分组（'' 表示「未分组」，'__all__' 表示全部分组）。
       ⛔ 别把 `null` 和 `''` 混成一个值 —— 那样「未分组」和「还没选」分不开。 */
    return {
      parentFolder: null,
      /* 哪一级菜单开着：'' | 'folder' | 'term'。两级都自绘（见 .sem-pick 的注释）。 */
      parentOpen: '',
      /* 菜单的 fixed 定位（相对视口）。`width` 跟触发器等宽（最小 180px）。 */
      parentPos: { top: 0, left: 0, width: 0 },
    };
  },
  watch: {
    /* 换了一条记录（父组件 resetForm 会**换一个新对象**）⇒ 分组筛选回到自动，
       否则上一条记录选的分组会静默套用到新表单上，选项看起来像是少了。 */
    form(v, o) { if (v !== o) { this.parentFolder = null; this.parentOpen = ''; } },
  },
  mounted() {
    /* 菜单挂在 body（teleport），不在本组件 DOM 里 ⇒ 点外面/按 Esc/页面滚动都要显式关。 */
    document.addEventListener('mousedown', this._onParentDocDown, true);
    document.addEventListener('keydown', this._onParentKey);
    document.addEventListener('scroll', this._onParentScroll, true);
  },
  unmounted() {
    document.removeEventListener('mousedown', this._onParentDocDown, true);
    document.removeEventListener('keydown', this._onParentKey);
    document.removeEventListener('scroll', this._onParentScroll, true);
  },
  computed: {
    /* 🔴 缺键 = 表型（存量指标没有 `source_kind`）。⛔ 别写成 `!== 'table'`：
       那样所有老指标打开表单都会跳到 SQL 分支，表达式字段消失、一保存就把口径丢了。 */
    isSqlKind() { return ((this.form && this.form.source_kind) || 'table') === 'sql'; },
    /* 上级候选：**排除自己和自己的后代** —— 后端会 409，但下拉里根本不该出现。
       后代判据 = 沿 `parent_id` 往上走能碰到自己（`seen` 防库里已有的脏环挂死界面）。 */
    parentOptions() {
      const all = this.terms || [];
      const self = this.editing && this.editing.id;
      const banned = new Set(self ? [self] : []);
      if (self) {
        const byId = new Map(all.map(t => [t.id, t]));
        all.forEach(t => {
          let cur = t.id;
          const seen = new Set();
          while (cur && !seen.has(cur)) {
            seen.add(cur);
            if (cur === self) { banned.add(t.id); break; }
            const n = byId.get(cur);
            cur = n ? n.parent_id : '';
          }
        });
      }
      return all.filter(t => !banned.has(t.id))
                .slice().sort((a, b) => (a.name || '').localeCompare(b.name || ''));
    },
    /* 当前选中的上级（可能不在候选里：脏数据里存了个成了自己下级的上级 —— 只用于显示，
       ⛔ 不在这里偷偷清空 `form.parent_id`，那等于静默改用户的数据）。 */
    parentSelected() {
      const id = this.form && this.form.parent_id;
      return id ? ((this.terms || []).find(t => t.id === id) || null) : null;
    },
    /* 分组候选：只取**候选术语里出现过的分组**（空分组选进去只会得到一个空列表）。
       「未分组」= `''`，排在最后。 */
    parentFolders() {
      const seen = [];
      this.parentOptions.forEach(t => {
        const c = t.category || '';
        if (!seen.includes(c)) seen.push(c);
      });
      return seen.sort((a, b) => (a === '' ? 1 : b === '' ? -1 : a.localeCompare(b)));
    },
    /* 分组筛选的生效值。自动档 = 当前上级所在分组；没有上级就看本条目自己的分组；
       该分组里一条候选都没有（或本身就是空串且没有未分组候选）⇒ 放宽到全部分组，
       否则用户会看到一个只剩「（无 · 顶层）」的下拉，以为术语都丢了。 */
    parentFolderValue() {
      if (this.parentFolder !== null) return this.parentFolder;
      const cur = this.parentSelected;
      const f = cur ? (cur.category || '') : ((this.form && this.form.category) || '');
      return this.parentFolders.includes(f) ? f : '__all__';
    },
    /* 两级下拉的第二级：只列当前分组里的术语。
       🔴 已选的上级**必须**始终在选项里（它可能被分到别的组）。选中的 `form.parent_id`
       在 `<select>` 里找不到对应 `<option>` 时浏览器会显示成空白 —— 表现为「上级莫名其妙没了」，
       而后端其实还存着。 */
    parentTermOptions() {
      const f = this.parentFolderValue;
      const all = this.parentOptions;
      const list = f === '__all__' ? all : all.filter(t => (t.category || '') === f);
      const cur = this.parentSelected;
      if (cur && !list.some(t => t.id === cur.id)) return [cur].concat(list);
      return list;
    },
    /* 两个触发器上显示的文字（自绘控件不会自动取 option 文本）。 */
    parentFolderLabel() {
      const v = this.parentFolderValue;
      return v === '__all__' ? '全部分组' : (v || '未分组');
    },
    parentTermLabel() {
      const cur = this.parentSelected;
      return cur ? (cur.name || '（未命名）') : '（无 · 顶层）';
    },
  },
  methods: {
    /* 自绘两级菜单的开合。`which` = 'folder' | 'term'；再点同一格 = 收起。 */
    toggleParentPicker(which) {
      if (this.parentOpen === which) { this.parentOpen = ''; return; }
      this.openParentPicker(which);
    },
    openParentPicker(which) {
      const el = this.$refs[which + 'Trigger'];
      if (!el) return;
      const r = el.getBoundingClientRect();
      this.parentPos = { top: r.bottom + 4, left: r.left, width: Math.max(r.width, 180) };
      this.parentOpen = which;
      /* 菜单高度要等它渲染出来才知道 ⇒ 下一帧再按视口决定往上还是往下开 */
      this.$nextTick(() => this._placeParentMenu());
    },
    /* 🔴 空间不够时**往上开**（否则菜单底部被视口切掉，用户得先滚页面）；
       右侧溢出时左移贴边。 */
    _placeParentMenu() {
      const pop = this.$refs.parentPop;
      const el = this.$refs[this.parentOpen + 'Trigger'];
      if (!pop || !el) return;
      const r = el.getBoundingClientRect();
      const h = pop.offsetHeight;
      let top = r.bottom + 4;
      if (top + h > window.innerHeight - 8 && r.top - h - 4 >= 8) top = r.top - h - 4;
      const left = Math.max(8, Math.min(r.left, window.innerWidth - this.parentPos.width - 8));
      this.parentPos = { top, left, width: this.parentPos.width };
    },
    /* 选完分组顺手把术语列表摊开 —— 两级选择不该让人再点一次「术语」那格。 */
    pickParentFolder(v) {
      this.parentFolder = v;
      this.parentOpen = '';
      this.$nextTick(() => this.openParentPicker('term'));
    },
    pickParentTerm(id) { if (this.form) this.form.parent_id = id; this.parentOpen = ''; },
    _onParentDocDown(e) {
      if (!this.parentOpen) return;
      const t = e.target;
      if (t && t.closest && t.closest('.sem-pick')) return;   // 触发器自己 toggle
      const pop = this.$refs.parentPop;
      if (pop && pop.contains(t)) return;
      this.parentOpen = '';
    },
    _onParentKey(e) { if (e.key === 'Escape' && this.parentOpen) this.parentOpen = ''; },
    _onParentScroll(e) {
      const pop = this.$refs.parentPop;
      if (pop && pop.contains(e.target)) return;             // 菜单自己滚动不算
      if (this.parentOpen) this.parentOpen = '';
    },
    // 删除要两击：第一击只武装（.arm-on 红底 + 「确认删除」），第二击才真删。
    // 用独立键 'semform'，与卡片右侧那个键互不串（切换键本来就会撤防）。
    askRemove() { if (this.armDelete('semform')) this.$emit('remove'); },
    /* 切口径类型：只改 `source_kind`，**不动** `expr` / `sql_text` 的已有内容 ——
       来回切一下就把另一份口径清空，等于静默丢数据。 */
    setKind(kind) { if (this.form) this.form.source_kind = kind === 'sql' ? 'sql' : 'table'; },
  },
  template: `<div style="background:var(--bg);border:1px solid var(--primary);border-radius:10px;padding:14px">
            <!-- ⚠️ 标题行必须 flex，⛔ 别用 float:right：浮动元素不占父框高度 ⇒ 父框只剩那行 11px 文字
                 （~13px），而 ✕ 是 14px、历史键还带内边距 ⇒ 两者溢出到父框下沿，正下方的输入框网格
                 在绘制顺序里压在浮动元素之上 ⇒ 点历史键落在输入框上，表现为「点不动」。 -->
            <div style="display:flex;align-items:center;gap:6px;font-size:11px;font-weight:600;color:var(--primary);margin-bottom:10px">
              <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ editing?'编辑'+(tab==='terms'?'术语':'指标'):'新增'+(tab==='terms'?'术语':'指标') }}</span>
              <!-- 待审标记：⛔ 别把它做成"表单里显示待审内容" —— 表单里的值就是正在生效的那份 -->
              <span v-if="editing && revision && revision.pending" style="flex-shrink:0;font-size:9px;padding:1px 6px;border-radius:10px;background:var(--warning-bg,#fef3c7);color:var(--warning-text,#92400e);font-weight:400" title="这条有一条改动在等审核；页面上显示的是正在生效的旧值">有待审改动</span>
              <!-- 右侧一组（历史键 + 收起）走 margin-left:auto，顺序即视觉顺序：先历史、后 ✕ -->
              <span style="margin-left:auto;display:flex;align-items:center;gap:4px;flex-shrink:0">
                <!-- 入口**始终在**（编辑态）：没有历史时也点得开，面板里写「这条还没有历史」——
                     藏起来等于让人永远发现不了这个功能（用户反馈「不够显目」）。 -->
                <button v-if="editing" @click.stop="$emit('history')" class="sem-rev-btn" :title="(revision && revision.version) ? ('查看改版历史（最新 r'+revision.version+'），可回滚到任意一版') : '查看改版历史（这条还没有历史）'"><span class="icon-12" v-html="Icons.history"></span><span v-if="revision && revision.version" class="sem-rev-ver">r{{ revision.version }}</span></button>
                <span @click.stop="$emit('close')" style="cursor:pointer;font-size:14px;line-height:1;color:var(--text-dim);padding:2px 5px;user-select:none" title="收起">✕</span>
              </span>
            </div>
            <!-- AI 生成口径：整份草稿**只给指标**（定义是自然语言、机器验不了）。
                 术语页签只有一个字段级入口「✨ 生成 SQL」（见下方 SQL 片段），它走同一个
                 端点但 target=sql_fragment，并**严格**校验表/列都在当前 schema 里。
                 结果**不落库**，仍走下面的保存（审核流）；内联显示（⛔ 不用 toast）。 -->
            <template v-if="tab === 'metrics'">
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">
                <!-- 忙态必须**看得出来**：主色 + 呼吸动画（只靠禁用态在 ghost 按钮上几乎不可见）。 -->
                <button class="btn btn-sm btn-ghost" :class="{'sem-ai-busy': aiBusy}" :style="aiBusy ? {color:'var(--primary)',borderColor:'var(--primary)',cursor:'progress'} : {}" :disabled="aiBusy" @click="$emit('ai-draft')" :title="aiBusy ? '模型生成中，请稍候…' : '按名称 + 当前数据源的表结构生成定义与口径；生成后仍需你核对再保存'"><span class="icon-12" v-html="Icons.sparkle"></span> {{ aiBusy ? '生成中…' : 'AI 生成口径' }}</button>
                <span style="font-size:10px;color:var(--text-dim)">只看当前数据源可见的表/列；不会绕过审核，保存前请核对定义</span>
              </div>
            </template>
            <!-- 结果提示：两个页签共用（术语的 SQL 生成也要把「去掉了什么/依据哪些表」摆出来）。 -->
            <div v-if="aiInfo && aiInfo.error" style="margin-bottom:8px;padding:6px 8px;border-radius:6px;background:var(--danger-bg,#fee2e2);color:var(--danger-text,#991b1b);font-size:11px;line-height:1.5">{{ aiInfo.error }}</div>
            <div v-else-if="aiInfo && (aiInfo.warnings||[]).length" style="margin-bottom:8px;padding:6px 8px;border-radius:6px;background:var(--warning-bg,#fef3c7);color:var(--warning-text,#92400e);font-size:11px;line-height:1.5">
              <div v-for="(w,i) in aiInfo.warnings" :key="i">⚠️ {{ w }}</div>
              <div v-if="(aiInfo.tables||[]).length" style="margin-top:2px;opacity:.8">依据 {{ aiInfo.tables.length }} 张可见表：{{ aiInfo.tables.slice(0,8).join('、') }}{{ aiInfo.tables.length>8 ? ' 等' : '' }}</div>
            </div>
            <div v-else-if="aiInfo" style="margin-bottom:8px;font-size:10px;color:var(--text-dim)">已按 {{ (aiInfo.tables||[]).length }} 张可见表生成，请核对后保存</div>
            <template v-if="tab==='terms'">
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">名称 *</label><input v-model="form.name" placeholder="如: 高价值客户" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">别名</label><input v-model="form.aliases" placeholder="VIP, 大客户" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
              </div>
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">一句话定义</label>
              <div style="position:relative">
                <input v-model="form.definition" placeholder="累计消费金额超过 10,000 的用户" style="width:100%;padding:7px 30px 7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
                <button @click="$emit('polish','definition')" :style="polishField==='definition'?{color:'var(--primary)',cursor:'progress'}:{}" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);background:none;border:none;cursor:pointer;font-size:14px;padding:2px" :title="polishField==='definition'?'AI 润色中…':'AI 润色'"><span :class="{'sem-ai-busy':polishField==='definition'}" class="icon-12" v-html="Icons.sparkle"></span></button>
              </div>
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">SQL 片段</label>
              <div style="position:relative">
                <!-- ⛔ 这个 sparkle **不是**润色（/polish-text 会把 SQL 改写成中文句子），
                     它走 /semantic/ai-draft 的 target=sql_fragment：喂当前 schema，
                     只回一段 SQL，并严格校验表/列都存在。 -->
                <textarea v-model="form.sql_fragment" rows="3" placeholder="user_id IN (SELECT user_id FROM orders GROUP BY user_id HAVING SUM(amount) > 10000)" style="width:100%;padding:7px 30px 7px 10px;border:1px solid var(--border);border-radius:6px;font-size:11px;font-family:var(--mono);resize:vertical;background:var(--surface);color:var(--text);outline:none"></textarea>
                <button @click="$emit('ai-draft-sql')" :class="{'sem-ai-busy': aiBusy}" :style="aiBusy ? {color:'var(--primary)',cursor:'progress'} : {}" style="position:absolute;right:8px;top:8px;background:none;border:none;cursor:pointer;font-size:14px;padding:2px" :title="aiBusy ? '生成中…' : '按当前数据源的表/列生成 SQL 片段（会校验字段是否存在）'"><span class="icon-12" v-html="Icons.sparkle"></span></button>
              </div>
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">标签</label>
              <input v-model="form.tags" placeholder="用户, 分层" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">上级术语</label>
              <!-- 两级选：先分组、再术语（用户反馈：一个扁平长下拉，越往下滚整个表单越往上跑）。
                   🔴 触发器是**自绘按钮**、菜单 teleport 到 body + position:fixed：
                   原生 select 的系统控件样式（灰底/系统箭头/系统弹层）和旁边 input 永远不像，
                   而 position:absolute 的浮层会被滚动容器的 overflow 裁掉。 -->
              <div style="display:flex;gap:6px">
                <button type="button" ref="folderTrigger" class="sem-pick" :class="{'is-open': parentOpen==='folder'}" style="flex:0 0 38%;min-width:0" title="先选分组（只影响下一格列哪些术语）" @click="toggleParentPicker('folder')">{{ parentFolderLabel }}</button>
                <button type="button" ref="termTrigger" class="sem-pick" :class="{'is-open': parentOpen==='term'}" style="flex:1 1 auto;min-width:0" title="只列当前分组里的术语（不含自己与自己的下级）" @click="toggleParentPicker('term')">{{ parentTermLabel }}</button>
              </div>
              <teleport to="body">
                <div v-if="parentOpen" ref="parentPop" class="sem-menu" :style="{left:parentPos.left+'px',top:parentPos.top+'px',width:parentPos.width+'px'}" @mousedown.stop>
                  <template v-if="parentOpen==='folder'">
                    <div class="sem-menu-item" :class="{'is-on': parentFolderValue==='__all__'}" @click="pickParentFolder('__all__')"><span class="sem-menu-tick">✓</span>全部分组</div>
                    <div v-for="f in parentFolders" :key="f || '__none__'" class="sem-menu-item" :class="{'is-on': parentFolderValue===f}" @click="pickParentFolder(f)"><span class="sem-menu-tick">✓</span>{{ f || '未分组' }}</div>
                  </template>
                  <template v-else>
                    <div class="sem-menu-item" :class="{'is-on': !form.parent_id}" @click="pickParentTerm('')"><span class="sem-menu-tick">✓</span>（无 · 顶层）</div>
                    <div v-for="t in parentTermOptions" :key="t.id" class="sem-menu-item" :class="{'is-on': form.parent_id===t.id}" @click="pickParentTerm(t.id)"><span class="sem-menu-tick">✓</span>{{ t.name }}</div>
                    <div v-if="!parentTermOptions.length" class="sem-menu-empty">这个分组里没有可选的术语</div>
                  </template>
                </div>
              </teleport>
              <div style="font-size:9px;color:var(--text-dim);margin-top:2px">先选分组再选术语；命中这条术语时，会把上级的定义一并带进提示词（「它属于哪一类」）。</div>
            </template>
            <template v-if="tab==='metrics'">
              <!-- 口径类型：表型（单表 + 表达式）/ SQL 型（整条只读 SELECT，可 JOIN）。
                   两个按钮**都要写清代价**：SQL 型不支持外挂维度/过滤（分组与条件写在 SQL 里），
                   时间窗口只能用占位符 —— 这些都是服务端会 400 的硬约定，别让人保存后才发现。 -->
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:8px">
                <span style="font-size:10px;color:var(--text-muted)">口径类型</span>
                <label style="display:inline-flex;align-items:center;gap:5px;font-size:11px;cursor:pointer;padding:3px 8px;border:1px solid var(--border);border-radius:12px" :style="{background:!isSqlKind?'var(--primary-light)':'transparent',color:!isSqlKind?'var(--primary)':'var(--text-muted)'}"><input type="radio" name="sem-metric-kind" value="table" :checked="!isSqlKind" @change="setKind('table')" style="accent-color:var(--primary)"> 单表表达式</label>
                <label style="display:inline-flex;align-items:center;gap:5px;font-size:11px;cursor:pointer;padding:3px 8px;border:1px solid var(--border);border-radius:12px" :style="{background:isSqlKind?'var(--primary-light)':'transparent',color:isSqlKind?'var(--primary)':'var(--text-muted)'}"><input type="radio" name="sem-metric-kind" value="sql" :checked="isSqlKind" @change="setKind('sql')" style="accent-color:var(--primary)"> SQL 口径（可多表连接）</label>
                <span style="font-size:10px;color:var(--text-dim)">{{ isSqlKind ? '整条只读 SELECT；需要按期出数的时间条件写 ' : '单表 + 聚合表达式（报告绑定一直用的是这种）' }}<template v-if="isSqlKind"><code v-pre>{{start}}</code> / <code v-pre>{{end}}</code></template></span>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">指标名 *</label><input v-model="form.name" placeholder="如: 毛利率" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">别名</label><input v-model="form.aliases" placeholder="margin, 毛利" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
              </div>
              <template v-if="!isSqlKind">
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">SQL 表达式 *</label>
              <div style="position:relative">
                <!-- ⛔ 同上：表达式也不走自然语言润色；要生成整个表达式用上面「AI 生成口径」。 -->
                <textarea v-model="form.expr" rows="3" placeholder="(SUM(amount)-SUM(cost))/SUM(amount)*100" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:11px;font-family:var(--mono);resize:vertical;background:var(--surface);color:var(--text);outline:none"></textarea>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px">
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">默认表</label><input v-model="form.default_table" placeholder="orders o" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">默认过滤</label><input v-model="form.default_filter" placeholder="status='completed'" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px">
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block" title="填了它，「上月/近7天」这类问句才能直接按口径取数；不填则一律交模型自由写 SQL">时间列</label><input v-model="form.time_column" placeholder="发生时间" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block" title="列名，逗号分隔。问句里出现该列名且有「按/各/每」时才按它分组">可分组列</label><input :value="(form.group_columns||[]).join('，')" @input="form.group_columns=$event.target.value.split(/[,，\s]+/).filter(Boolean)" placeholder="事故形态，辖区" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
              </div>
              </template>
              <template v-else>
                <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">SQL 口径 *<span style="color:var(--text-dim);font-weight:400"> —— 只读 SELECT，可 JOIN / 子查询 / CTE。注释与结尾分号保存时自动去掉；⛔ 写操作、系统库、读文件类函数一律拒</span></label>
                <textarea v-model="form.sql_text" rows="8" spellcheck="false" placeholder="SELECT r.name AS 地区, SUM(o.amount) AS 金额&#10;FROM orders o JOIN regions r ON r.id = o.region_id&#10;GROUP BY r.name" style="width:100%;padding:8px 10px;border:1px solid var(--border);border-radius:6px;font-size:11px;font-family:var(--mono);line-height:1.6;resize:vertical;background:var(--surface);color:var(--text);outline:none"></textarea>
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:6px">
                  <button @click="$emit('preview')" class="btn btn-sm btn-ghost" :disabled="previewBusy || !(form.sql_text||'').trim()" title="用当前 SQL 跑一次看样例数据 —— 走与正式取数同一条链（行级权限 + 成本防护 + 出口脱敏）">{{ previewBusy ? '试跑中…' : '试跑一次' }}</button>
                  <span style="font-size:10px;color:var(--text-dim)">语句里有时间占位符时按近 30 天试跑 · 不写结果缓存 · 报告绑定后不支持外挂分组/过滤</span>
                </div>
                <div v-if="previewError" style="margin-top:6px;font-size:11px;color:var(--danger);white-space:pre-wrap">{{ previewError }}</div>
                <div v-if="preview && preview.executed" style="margin-top:6px;border:1px solid var(--border);border-radius:6px;overflow:hidden">
                  <div style="font-size:10px;color:var(--text-muted);padding:4px 8px;background:var(--bg)">{{ preview.row_count }} 行 · {{ (preview.columns||[]).length }} 列<span v-if="preview.rls_applied"> · 已注入行级权限</span><span v-if="(preview.masked_columns||[]).length"> · 脱敏 {{ preview.masked_columns.length }} 列</span></div>
                  <div style="max-height:200px;overflow:auto">
                    <table style="border-collapse:collapse;font-size:11px;width:100%">
                      <thead><tr><th v-for="c in preview.columns" :key="c" style="text-align:left;padding:3px 8px;border-bottom:1px solid var(--border);color:var(--text-muted);font-weight:600;white-space:nowrap">{{ c }}</th></tr></thead>
                      <tbody><tr v-for="(row,i) in preview.rows" :key="i"><td v-for="(v,j) in row" :key="j" style="padding:3px 8px;border-bottom:1px solid var(--border);color:var(--text);white-space:nowrap">{{ v }}</td></tr></tbody>
                    </table>
                  </div>
                </div>
                <div v-else-if="preview && !preview.executed" style="margin-top:6px;font-size:11px;color:var(--danger)">没跑通：{{ preview.error || '未知原因' }}</div>
              </template>
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">指标定义（业务字典展示）</label>
              <div style="position:relative">
                <textarea v-model="form.definition" rows="2" placeholder="如: 毛利占营业收入的比例，反映业务盈利能力" style="width:100%;padding:7px 30px 7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;resize:vertical;background:var(--surface);color:var(--text);outline:none"></textarea>
                <button @click="$emit('polish','definition')" style="position:absolute;right:8px;top:8px;background:none;border:none;cursor:pointer;font-size:14px;padding:2px" title="AI 润色"><span class="icon-12" v-html="Icons.sparkle"></span></button>
              </div>
              <div style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--border)">
                <div style="font-size:10px;color:var(--text-muted);margin-bottom:4px">口径治理：<span style="color:var(--text-dim)">用于业务字典与体检，⛔ 不进提示词（不花 token）</span></div>
                <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
                  <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">责任人 / 部门</label><input v-model="form.owner" list="sem-owner-opts" maxlength="64" placeholder="可选用户名，也可手填 数据组 / 张三" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"><datalist id="sem-owner-opts"><option v-for="o in owners" :key="o" :value="o"></option></datalist><span style="font-size:9px;color:var(--text-dim)">候选=本空间用户；部门/小组请直接手填</span></div>
                  <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">口径版本</label><input v-model="form.version" maxlength="32" placeholder="如: v1.2" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
                </div>
              </div>
              <div style="display:flex;align-items:center;gap:8px;margin-top:8px;flex-wrap:wrap">
                <label style="display:inline-flex;align-items:center;gap:6px;font-size:11px;color:var(--text-muted);cursor:pointer"><input type="checkbox" v-model="form.published" style="accent-color:var(--primary)"> 发布到业务指标字典</label>
                <span v-if="!form.published" style="font-size:10px;color:var(--text-dim)">草稿：业务侧字典不可见</span>
                <span v-else style="font-size:10px;color:var(--success)">已发布：业务侧字典可见</span>
              </div>
              <div style="margin-top:8px;padding-top:8px;border-top:1px dashed var(--border)">
                <div style="font-size:10px;color:var(--text-muted);margin-bottom:4px">可见角色（指标级 ACL）：<span style="color:var(--text-dim)">不勾选 = 发布后全员可见</span></div>
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                  <label style="display:inline-flex;align-items:center;gap:5px;font-size:11px;color:var(--text-muted);cursor:pointer;padding:3px 8px;border:1px solid var(--border);border-radius:12px" :style="{background:!form.visible_roles.length?'var(--primary-light)':'transparent'}"><input type="checkbox" :checked="!form.visible_roles.length" @change="form.visible_roles=[]" style="accent-color:var(--primary)"> 全员</label>
                  <label v-for="r in aclRoles" :key="r.key" style="display:inline-flex;align-items:center;gap:5px;font-size:11px;color:var(--text-muted);cursor:pointer;padding:3px 8px;border:1px solid var(--border);border-radius:12px" :style="{background:form.visible_roles.indexOf(r.key)>-1?'var(--primary-light)':'transparent'}"><input type="checkbox" :checked="form.visible_roles.indexOf(r.key)>-1" @change="$emit('toggle-role', r.key)" style="accent-color:var(--primary)"> {{ r.label }}</label>
                </div>
                <span v-if="form.visible_roles.length" style="font-size:10px;color:var(--danger);display:block;margin-top:4px">受限：仅 {{ form.visible_roles.join('、') }} 可见，其余角色在业务字典与自然语言查询中不可用</span>
                <span v-else style="font-size:10px;color:var(--text-dim);display:block;margin-top:4px">不限角色：发布后所有角色可见可用</span>
              </div>
            </template>
            <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px">
              <button v-if="editing" @click="askRemove()" :class="{'arm-on':delArm==='semform'}" class="btn btn-sm btn-ghost" style="color:var(--danger)" :title="delArm==='semform' ? '再点一次确认删除' : '删除'"><span v-if="delArm==='semform'" class="arm-txt">确认删除</span><template v-else>${Icons.trash} 删除</template></button>
              <button @click="$emit('save')" class="btn btn-sm btn-primary" :title="reviewOn ? '本空间开了口径审核：提交后进入待审核，通过前正在用的口径不变' : ''">${Icons.save} {{ reviewOn ? '提交审核' : (editing?'保存':'添加') }}</button>
            </div>
          </div>`,
});

/* Semantic Modal */
app.component('semantic-modal', {
  props: ['open'], emits: ['close'],
  data() { return { tab:'terms', sdata:{terms:[],metrics:[],relations:[],exclusions:[]}, loading:false, aiBusy:false,
    /* 正在润色哪个字段（'' = 空闲）。🔴 只给**被点的那个** sparkle 上色，⛔ 不要把全部
       图标一起变色 —— 那会让人以为别的字段也在生成。 */
    polishField:'',
    /* AI 生成口径（`/semantic/ai-draft`）：忙态 + 上一次结果。`aiInfo` 为 null 表示还没生成过。
       随 `resetForm` 一起清 —— 别让上一条的「依据了哪些表」挂在新表单上。 */
    aiDraftBusy:false, aiDraftInfo:null,
    /* 上一次 AI **自己写入**的字段值（`{字段: 值}`）。重新生成时只允许覆盖这些字段；
       用户手改过的、编辑已有条目带出来的值一律保留（见 `aiDraft()` 的 `put`）。 */
    aiFilled:{},
    /* 互斥约束（语义层 ②）：`exc` 是新增草稿（两端术语 id + 一句原因）。
       🔴 原因会**逐字进提示词**，所以占位文案要写「什么时候会混」而不是「打个备注」。 */
    exc:{a:'',b:'',reason:''}, excBusy:false, excErr:'',
    /* 互斥两端的选择器（自绘，同 `.sem-pick`）：`excPick` = '' | 'a' | 'b' 表示哪一格开着。
       ⛔ 别退回原生 `<select>` —— 它的系统控件自带**灰底**（用户 2026-11-15 又报了一次
       「底部不要灰色」），且弹层高度由系统决定、无法只铺十行。 */
    excPick:'', excPos:{top:0,left:0,width:0},
    /* 术语关系图（语义层 ③）：数据只从 `GET /semantic/graph` 取（⛔ 不在前端拿 terms 自己拼边 ——
       悬挂父/悬挂互斥的归一规则在服务端，前端再拼一份就是第二套口径）。
       ECharts 实例放 `this._graphChart`（非响应式），⛔ 别放进 data：代理对象会让 setOption 变慢。
       - `includeIsolated=false` 是**默认**：几十个一条边都没有的术语铺满画布，看起来像图坏了；
         打开开关才画全部（后端 `include_isolated=1`）。
       - `focus={id,name}` 走服务端 `?focus=&depth=` 子图（画边逻辑只有一份，⛔ 前端别自己求邻接）；
         `q` 是搜索框原文，回车按名字/别名找**一条**术语聚焦。 */
    graph:{loading:false,error:'',data:null,focus:null,depth:1,q:'',note:'',includeIsolated:false},
    // 「试跑一次」（SQL 型指标）：结果 / 忙态 / 错误都由这一层持有，随 resetForm 一起清。
    sqlPreview:null, sqlPreviewBusy:false, sqlPreviewError:'',
    selectedFolder:'', showNewFolder:false, newFolderName:'', showForm:false, search:'',
    // 模板里要用哨兵值比大小 ⇒ 必须挂到实例上（模板是 `new Function` 编的，看不到模块作用域的 const）
    UNGROUPED_FOLDER,
    // 左栏宽度（拖动分隔条可调）。localStorage 只是界面偏好，读写失败一律回落 175。
    folderWidth: (() => { try { const v = parseInt(localStorage.getItem('semantic.folderWidth') || '', 10); return (v >= 120 && v <= 420) ? v : 175; } catch(e) { return 175; } })(),
    selectedItems:[], batchMode:false, showBatchMove:false, testQuery:'', testResult:null,
    suggestions:[], showSuggest:false, suggestLoading:false,
    // ④ 语义包（原「技能包」，为「技能」让名）：packs 来自 GET /api/v1/skill-packs（**含未装的**，未装的显示为可装 chip）；
    // packBusy 是正在装卸的 pack_id，用来禁用那一个 chip 的重复点击。
    packs:[], packBusy:'',
    /* 导入预览（O-7）：先试跑再落库。`{file, report, busy, error}` ——
       `file` 只在「还没确认」时留着（确认后置 null，⛔ 别让同一份文件被点两次写两遍）。 */
    semImport:null,
    // P1a 指标体检：只读报告，⛔ 不阻断发布（docs/archive/data-governance-product-design.md §6.5）
    lint:{items:[],total:0,errors:0,warnings:0}, lintOpen:false, lintLoading:false,
    /* 保存被后端拒绝（今天只有一种：名字/别名撞了别的口径，409）。---
       ⛔ 不能吞掉：`save()` 原先不看 `r.ok`，409 会被当成保存成功、表单还会清空。 */
    saveError:'',
    /* 审核面（O-7 后半 + O-8）：
       `reviewOn` = 本空间开了口径审核（GET /semantic 下发）⇒ 保存按钮写「提交审核」；
       `pendingN` = 待审条数（同上；⚠️ 关掉审核后**存量待审仍在**，计数照报）；
       `saveNotice` = **页内**提示（⛔ 不用 toast：「保存了但没生效」是这一屏最容易被误解的一句话）；
       `rev` = 历史面板（编辑表单里的「改版历史」按钮打开，含回滚）；
       `revInfo` = 当前编辑条目的 `{version, pending}`，标题行那两个标记读它；
       `pend` = 待审核面板（工具条「待审核 N」，仅 `semantic_review` 权限可见）。 */
    reviewOn:false, pendingN:0, saveNotice:'', reviewBusy:false,
    rev:{open:false,name:'',items:[],loading:false,error:'',busy:0,showAll:false},
    revInfo:{version:0,pending:false},
    pend:{open:false,items:[],loading:false,error:'',notes:{},errId:0,busy:0},
    // 责任人候选（本空间用户）。**只是候选项**：⛔ 不校验、不拦手填 —— 责任人允许是部门/小组。
    owners:[], ownersLoaded:false,
    aclRoles:[{key:'viewer',label:'业务访客'},{key:'editor',label:'数据编辑'},{key:'analyst',label:'分析师'}],
    editing:null, form:{name:'',aliases:'',definition:'',sql_fragment:'',tags:'',category:'',parent_id:'',
      expr:'',default_table:'',default_filter:'',format:'',target:'',published:true,
      time_column:'',group_columns:[],
      visible_roles:[],from_col:'',to_col:'',join_type:'LEFT JOIN',description:''} }; },
  computed: {
    ownerOptions() {
      // 候选 = 本空间用户 + 已有指标里出现过的责任人（含手填的部门/小组），去重保序。
      const out = [...(this.owners || [])];
      (this.sdata.metrics || []).forEach(m => {
        const o = (m.owner || '').trim();
        if (o && out.indexOf(o) < 0) out.push(o);
      });
      return out;
    },
    folders() {
      // 保持存储顺序 + 追加数据中出现的未存储分组
      const stored = this.tab==='terms'?(this.sdata.term_folders||[]):(this.sdata.metric_folders||[]);
      const result = [...stored].filter(Boolean);
      const list = this.tab==='terms'?this.sdata.terms:this.tab==='metrics'?this.sdata.metrics:[];
      list.forEach(x => { if (x.category && !result.includes(x.category)) result.push(x.category); });
      /* 🔴 「未分组」是个**伪分组**（`category === ''`），只在真有这种条目时才出现。
         没有它，任何没写分组的东西在界面上一条都找不到 —— 语义层是**按分组浏览**的
         （`folderItems()` 没选分组就返回空），用户会以为「保存没成功」（2026-10-30 真踩：
         ⇪ 从问答存指标时没带 `category`，存进去了却在界面上搜不到）。 */
      if (list.some(x => !x.category)) result.push(UNGROUPED_FOLDER);
      return result;
    },
    folderItems() {
      const cat = this.selectedFolder || '';
      const list = this.tab==='terms'?this.sdata.terms:this.tab==='metrics'?this.sdata.metrics:[];
      if (!cat) return [];
      const q = this.search.toLowerCase();
      const hit = list.filter(x => (cat === UNGROUPED_FOLDER ? !x.category : x.category === cat) && (!q || x.name.toLowerCase().includes(q) || (x.aliases||'').toLowerCase().includes(q) || (x.definition||'').toLowerCase().includes(q)));
      /* 🔴 **新加的排最上面**（用户报「新增的都没有顺序」：原先是库的插入顺序 ⇒ 刚保存的那条
         沉在分组最末，一屏看不出来，像是没加进去）。排序键 `created_at`（服务端下发的
         `YYYY-MM-DD HH:MM:SS`，⛔ 别用 id —— id 是随机 hex，按它排等于乱排）。
         并列（同一秒，如整包导入/批量导入）保持原顺序：`sort` 是稳定排序，这里再显式带原始下标兜底。
         `created_at` 为空的历史行排最后（未知 ≠ 最新）。⛔ 改成 `name` 排序会打乱导入文件的编排顺序。 */
      const idx = new Map(list.map((x, i) => [x, i]));
      return hit.sort((a, b) =>
        (b.created_at || '').localeCompare(a.created_at || '') || (idx.get(a) - idx.get(b)));
    },
    relationItems() {
      // 表关联同一条口径（新加的在上）。没有分组维度，直接整表排。
      const idx = new Map(this.sdata.relations.map((x, i) => [x, i]));
      return [...this.sdata.relations].sort((a, b) =>
        (b.created_at || '').localeCompare(a.created_at || '') || (idx.get(a) - idx.get(b)));
    },
    /* 互斥表单的两端下拉：按分组聚拢（同分组的术语才可能互斥），组内按名字。
       ⚠️ 两端共用同一份清单 —— 只在一端去掉已选的另一端（见模板 :disabled）。 */
    termOptions() {
      const col = (x) => x.category || '';
      return [...(this.sdata.terms || [])].sort((a, b) =>
        col(a).localeCompare(col(b)) || (a.name || '').localeCompare(b.name || ''));
    },
    exclusionItems() {
      // 新加的在上（服务端按插入顺序下发）。`created_at` 可能为空（历史行）⇒ 排最后。
      const idx = new Map((this.sdata.exclusions || []).map((x, i) => [x, i]));
      return [...(this.sdata.exclusions || [])].sort((a, b) =>
        (b.created_at || '').localeCompare(a.created_at || '') || (idx.get(a) - idx.get(b)));
    },
  },
  methods: {
    /* 🔴 拉取失败（401/500/断网）必须**说出来**：此前是 `catch(e){}` 静默吞掉，界面只剩
       「分组目录 blank、0 条术语」——与「这个空间真的没有数据」长得一模一样（用户报过
       「选择了公安却没有分组目录」，一部分就来自这种静默空）。⛔ 别改回静默。 */
    async load() {
      this.loading=true; this.saveError='';
      this.sdata={terms:[],metrics:[],relations:[],exclusions:[],term_folders:[],metric_folders:[]};
      try{
        const r = await fetch('/api/v1/semantic');
        if (!r.ok) { this.saveError='语义层数据没加载出来（HTTP '+r.status+'）：下面看到的空列表**不代表没有数据**'; return; }
        this.sdata=await r.json();
        this.sdata.term_folders=this.sdata.term_folders||[];
        this.sdata.metric_folders=this.sdata.metric_folders||[];
        // 老后端不会下发这个键 ⇒ 缺省成 []（渲染路径上每处都读它）
        this.sdata.exclusions=this.sdata.exclusions||[];
        this.reviewOn=!!this.sdata.review_enabled;
        this.pendingN=this.sdata.pending_count||0;
        try{this.stats=await fetch('/api/v1/semantic/stats').then(r=>r.json());}catch(e){this.stats={};}
      }catch(e){ this.saveError='语义层数据没加载出来：'+((e&&e.message)||e); }
      finally { this.loading=false; this.loadPacks(); this.loadOwners(); }
    },
    heat(id) { const n= (this.stats||{})[id]||0; const f=(c)=>'<span class="sem-heat">'+Array(c).fill(Icons.flame).join('')+'</span>'; if(n>=20)return f(3); if(n>=10)return f(2); if(n>=5)return f(1); return ''; },
    resetForm() { this.form={name:'',aliases:'',definition:'',sql_fragment:'',tags:'',category:this._folderToCat(this.selectedFolder),parent_id:'',expr:'',default_table:'',default_filter:'',source_kind:'table',sql_text:'',format:'',target:'',published:true,time_column:'',group_columns:[],visible_roles:[],owner:'',version:'',from_col:'',to_col:'',join_type:'LEFT JOIN',description:''}; this.sqlPreview=null; this.sqlPreviewError=''; this.editing=null; this.showForm=false; this.saveError=''; this.revInfo={version:0,pending:false}; this.rev={open:false,name:'',items:[],loading:false,error:'',busy:0,showAll:false}; this.aiDraftInfo=null; this.aiFilled={}; },
    selectFolder(f) { this.selectedFolder=f; this.resetForm(); this.showSuggest=false; this.suggestions=[]; this.selectedItems=[]; this.batchMode=false; },
    /* 「未分组」伪分组 ↔ 真实 `category` 的唯一换算处。⛔ 别把哨兵值发给后端
       （否则库里会多出一个叫 `__ungrouped__` 的分组，而且它会出现在每个空间里）。 */
    _folderToCat(f) { return (f && f !== UNGROUPED_FOLDER) ? f : ''; },
    folderLabel(f) { return f === UNGROUPED_FOLDER ? '未分组' : f; },
    toggleSelect(item) { const idx=this.selectedItems.findIndex(x=>x.id===item.id); if(idx>=0) this.selectedItems.splice(idx,1); else this.selectedItems.push(item); this.batchMode=this.selectedItems.length>0; },
    toggleSelectAll() { if(this.selectedItems.length===this.folderItems.length) this.selectedItems=[]; else this.selectedItems=[...this.folderItems]; this.batchMode=this.selectedItems.length>0; },
    async batchDelete() { const t=this.tab==='terms'?'term':'metric'; const n=this.selectedItems.length; for(const item of this.selectedItems){await fetch('/api/v1/semantic/'+t+'s/'+item.id,{method:'DELETE'});} this.selectedItems=[];this.batchMode=false; this.saveNotice = this.reviewOn ? ('已提交 '+n+' 项删除，正在用的口径暂时不变（等审核通过后生效）') : ''; await this.load(); },
    toggleBatchMove() { this.showBatchMove=!this.showBatchMove; },
    async batchMoveTo(f) { const cat = this._folderToCat(f); const label = this.folderLabel(f); const t=this.tab==='terms'?'term':'metric'; const n=this.selectedItems.length; for(const item of this.selectedItems){await fetch('/api/v1/semantic/'+t+'s/'+item.id,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({category:cat})});} this.selectedItems=[];this.batchMode=false;this.showBatchMove=false; this.saveNotice = this.reviewOn ? ('已提交 '+n+' 项移动到「'+label+'」，正在用的口径暂时不变（等审核通过后生效）') : ''; await this.load(); },
    /* 试跑（SQL 型指标专用）：拿当前输入的 SQL 让服务端跑一次，回样例数据。
       🔴 与「保存」是两个动作：这里**不写库**、也不写结果缓存（那两件事各有端点）。
       时间窗口：语句里带了占位符才传近 30 天；⛔ 别反过来"没占位符也传窗口" ——
       那等于把服务端的渲染闸门判断挪到前端，后端那句 400 就成了摆设。 */
    async previewSql() {
      const sql = (this.form.sql_text || '').trim();
      if (!sql) { this.sqlPreviewError = '先写一条 SQL 再试跑'; return; }
      const hasTok = sql.indexOf('{{start}}') >= 0 || sql.indexOf('{{end}}') >= 0;
      const ymd = (d) => d.toISOString().slice(0, 10);
      this.sqlPreviewBusy = true; this.sqlPreviewError = ''; this.sqlPreview = null;
      try {
        const body = { sql_text: sql, limit: 20 };
        if (hasTok) { body.start = ymd(new Date(Date.now() - 30 * 86400000)); body.end = ymd(new Date()); }
        const r = await fetch('/api/v1/metrics/sql/preview', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { this.sqlPreviewError = (d && d.detail) ? String(d.detail) : ('试跑失败（HTTP ' + r.status + '）'); return; }
        this.sqlPreview = d;
      } catch (e) {
        this.sqlPreviewError = '试跑失败：' + ((e && e.message) || e);
      } finally {
        this.sqlPreviewBusy = false;
      }
    },
    async runLint() {
      // 指标体检：只报告缺什么，⛔ 不拦发布。失败要把话说出来（api 自身一字不弹）
      this.lintLoading = true;
      try {
        const r = await fetch('/api/v1/semantic/lint');
        if (!r.ok) throw new Error('HTTP ' + r.status);
        this.lint = await r.json();
        this.lintOpen = true;
      } catch(e) {
        Q.toast('体检失败：' + ((e && e.message) || e), 'error');
      } finally {
        this.lintLoading = false;
      }
    },
    editTerm(t) { this.resetForm(); this.editing={type:'term',id:t.id}; Object.assign(this.form,t); this.showForm=true; this.loadRevisions('term',t.id); },
    editMetric(m) { this.resetForm(); this.editing={type:'metric',id:m.id}; Object.assign(this.form,m); this.showForm=true; this.loadRevisions('metric',m.id); },
    editRelation(r) { this.resetForm(); this.editing={type:'relation',id:r.id}; Object.assign(this.form,r); this.showForm=true; this.loadRevisions('relation',r.id); },
    // 点条目 = 展开/收起（展开态由卡片底色 + ▾/▸ 指示；用户实测：原先看不出哪一条在编辑）
    openEdit(item) { this.tab==='terms' ? this.editTerm(item) : this.editMetric(item); },
    // 卡片上的「↑ 上级」。指向的行被删/被手工改坏时如实说「已删除」，⛔ 不静默留空白。
    parentName(id) { const t = (this.sdata.terms || []).find(x => x.id === id); return t ? t.name : '（上级已删除）'; },
    toggleEdit(item) {
      const same = this.showForm && this.editing && this.editing.id === item.id;
      // 🔴 收起编辑卡**只有一条路**：必须经 closeForm()。此前这里手写 `showForm=false`，
      // 漏了 `rev.open` ⇒ 点同一条目收起卡片后，上方粉色历史面板还挂着（用户 2026-11-15 报的）。
      if (same) { this.closeForm(); } else { this.openEdit(item); }
    },
    // 🔴 关掉编辑卡必须连带收起改版历史：面板在**列表上方**、卡片在下面，编辑区都收了
    // 还留一块粉色历史，看起来像「点了历史之后关不掉」（用户 2026-11-15 报的）。
    // 模板侧另有一道闸：面板 `v-if` 同时要求 `showForm`，将来新增折叠路径也漏不了。
    closeForm() { this.showForm = false; this.editing = null; this.rev.open = false; },
    // 左栏宽度：拖动分隔条调整（120~420），双击复位；记住上次宽度（纯界面偏好）
    startFolderDrag(e) {
      if (!e || e.button !== 0) return;
      const startX = e.clientX, startW = this.folderWidth;
      const move = (ev) => {
        this.folderWidth = Math.max(120, Math.min(420, startW + (ev.clientX - startX)));
      };
      const up = () => {
        document.removeEventListener('mousemove', move);
        document.removeEventListener('mouseup', up);
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
        this.saveFolderWidth();
      };
      document.addEventListener('mousemove', move);
      document.addEventListener('mouseup', up);
      // 拖动时锁光标/禁选中，否则指针一离开那条 6px 就变成文本光标
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';
    },
    resetFolderWidth() { this.folderWidth = 175; this.saveFolderWidth(); },
    saveFolderWidth() { try { localStorage.setItem('semantic.folderWidth', String(this.folderWidth)); } catch(e) {} },
    newItem() { this.resetForm(); this.form.category=this._folderToCat(this.selectedFolder); this.showForm=true; },
    toggleAclRole(key) { const i=this.form.visible_roles.indexOf(key); if(i>=0) this.form.visible_roles.splice(i,1); else this.form.visible_roles.push(key); },
    // ── 审核 / 历史 / 回滚（O-7 后半 + O-8） ───────────────────────────────────────────────────────
    editKind() { return this.editing ? this.editing.type : (this.tab==='terms'?'term':this.tab==='metrics'?'metric':'relation'); },
    async loadRevisions(kind, id) {
      /* 标题行的「改版历史」按钮与「有待审改动」都读这份。读不到 ⇒ 两个标记都不显示
         （⛔ 不弹错：它们只是辅助信息，别让审核面挂了拖垮保存）。
         `rev.key` 是请求竞态闸：快速切条目时，晚到的那份不能覆盖当前条目的历史。 */
      const key = kind+':'+id;
      if (this.rev.key !== key) this.rev.showAll = false;   // 换条目 ⇒ 折叠回「最新 8 版」
      this.rev.key = key; this.rev.loading = true;
      try {
        const r = await fetch('/api/v1/semantic/revisions?kind='+kind+'&entity_id='+encodeURIComponent(id));
        if (!r.ok) throw new Error('HTTP '+r.status);
        const d = await r.json();
        if (this.rev.key !== key) return;
        const items = Array.isArray(d.items) ? d.items : [];
        this.rev.items = items;
        let v=0, pending=false;
        items.forEach(x => { if (x.status==='approved' && (x.version||0) > v) v = x.version; if (x.status==='pending') pending = true; });
        this.revInfo = {version:v, pending:pending};
      } catch(e) {
        if (this.rev.key !== key) return;
        /* 🔴 拉不到必须**说出来**：原先静默清成空列表 ⇒ 面板显示「这条还没有历史」，
           与「历史上真的没有」长得一模一样（用户 2026-11-15 报「看不到历史记录」时，
           这条路径正好也会给出同样的画面）。⚠️ 标题行的 rN/待审标记仍按「读不到」处理，
           这里只影响打开着的面板。 */
        this.rev.items = []; this.revInfo = {version:0,pending:false};
        this.rev.error = '加载改版历史失败（' + ((e && e.message) || e) + '）——这不代表没有历史，请刷新重试';
      } finally { if (this.rev.key === key) this.rev.loading = false; }
    },
    // 面板渲染在弹层正文**顶部**，而「历史」键在第 N 张卡片的表单上 ⇒ 不滚过去就是「点了没反应」
    revealPanel(sel) {
      this.$nextTick(() => {
        const el = this.$el && this.$el.querySelector ? this.$el.querySelector(sel) : null;
        if (el && el.scrollIntoView) el.scrollIntoView({block:'nearest'});
      });
    },
    openHistory() {
      if (!this.editing) return;
      this.rev.error=''; this.rev.open=true;
      this.rev.name = this.form.name || ((this.form.from_col||'') + (this.form.from_col?' → '+(this.form.to_col||''):''));
      this.loadRevisions(this.editKind(), this.editing.id);
      this.revealPanel('.sem-rev-panel');
    },
    async rollbackRev(r) {
      // 回滚 = **追加**一条新记录（后端语义）⇒ 历史不会被改写，所以这里不弹「会覆盖」之类的吓人话
      if (this.rev.busy) return;
      this.rev.busy = r.id; this.rev.error='';
      try {
        const resp = await fetch('/api/v1/semantic/revisions/'+r.id+'/rollback',
          {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({note:''})});
        const d = await resp.json().catch(()=>({}));
        if (!resp.ok) { this.rev.error = (d && d.detail) || ('回滚失败（HTTP '+resp.status+'）'); return; }
        this.saveNotice = d.pending ? '已提交回滚，正在用的口径暂时不变（等审核通过后生效）' : ('已回滚到 r'+(r.version||''));
        this.rev.open = false;
        await this.load();
        if (this.editing) await this.loadRevisions(this.editKind(), this.editing.id);
      } catch(e) { this.rev.error = '回滚失败：' + ((e && e.message) || e); }
      finally { this.rev.busy = 0; }
    },
    async toggleReview(ev) {
      // 开关是**写库**的动作（不像筛选器）⇒ 失败必须把勾回到原位，
      // ⛔ 别让勾选框说一件没发生的事（界面上最贵的谎就是「已开启」）。
      const want = !!(ev && ev.target && ev.target.checked);
      if (this.reviewBusy) return;
      this.reviewBusy = true; this.saveError=''; this.saveNotice='';
      try {
        const resp = await fetch('/api/v1/semantic/review',
          {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({enabled: want})});
        const d = await resp.json().catch(()=>({}));
        if (!resp.ok) {
          if (ev && ev.target) ev.target.checked = !want;
          this.saveError = (d && d.detail) || ('开关没保存成功（HTTP '+resp.status+'）');
          return;
        }
        this.reviewOn = !!d.review_enabled;
        if (typeof d.pending_count === 'number') this.pendingN = d.pending_count;
        this.saveNotice = this.reviewOn
          ? '已开启口径审核：成员的保存会先进入待审核，通过后才生效（你自己的提交直接生效）'
          : '已关闭口径审核：成员的保存直接生效（改动仍记入改版历史，可随时回滚）';
        if (ev && ev.target) ev.target.checked = this.reviewOn;
      } catch(e) {
        if (ev && ev.target) ev.target.checked = !want;
        this.saveError = '开关没保存成功：' + ((e && e.message) || e);
      } finally { this.reviewBusy = false; }
    },
    async openPending() { this.pend.open = true; this.revealPanel('.sem-pend-panel'); await this.loadPending(); },
    async loadPending() {
      this.pend.loading = true; this.pend.error='';
      try {
        const r = await fetch('/api/v1/semantic/revisions/pending');
        if (!r.ok) throw new Error('HTTP '+r.status);
        const d = await r.json();
        this.pend.items = Array.isArray(d.items) ? d.items : [];
      } catch(e) {
        this.pend.items = []; this.pend.error = '待审列表读取失败：' + ((e && e.message) || e);
      } finally { this.pend.loading = false; }
    },
    async approveRev(it) {
      if (this.pend.busy) return;
      this.pend.busy = it.id; this.pend.error='';
      try {
        const r = await fetch('/api/v1/semantic/revisions/'+it.id+'/approve', {method:'POST'});
        const d = await r.json().catch(()=>({}));
        if (!r.ok) throw new Error((d && d.detail) || ('HTTP '+r.status));
        await this.loadPending(); await this.load();
      } catch(e) { this.pend.error = '通过失败：' + ((e && e.message) || e); }
      finally { this.pend.busy = 0; }
    },
    async rejectRev(it) {
      if (this.pend.busy) return;
      const note = (this.pend.notes[it.id] || '').trim();
      // 后端也拦 400；这里先拦是为了把「哪一行缺理由」指出来（后端那句只有一句话，不说是哪一条）
      if (!note) { this.pend.errId = it.id; this.pend.error = '驳回必须填写理由：提交者要看到为什么被拒'; return; }
      this.pend.busy = it.id; this.pend.error='';
      try {
        const r = await fetch('/api/v1/semantic/revisions/'+it.id+'/reject',
          {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({note:note})});
        const d = await r.json().catch(()=>({}));
        if (!r.ok) throw new Error((d && d.detail) || ('HTTP '+r.status));
        delete this.pend.notes[it.id];
        await this.loadPending(); await this.load();
      } catch(e) { this.pend.error = '驳回失败：' + ((e && e.message) || e); }
      finally { this.pend.busy = 0; }
    },
    revActionLabel(a) { return {create:'新增',update:'修改',delete:'删除'}[a] || a; },
    revStatusLabel(s) { return {approved:'已生效',pending:'待审核',rejected:'已驳回',superseded:'已被新提交取代'}[s] || s; },
    revStatusColor(s) { return s==='approved' ? 'var(--success)' : s==='pending' ? 'var(--warning-text,#92400e)' : s==='rejected' ? 'var(--danger)' : 'var(--text-dim)'; },
    // 来源：`ui` / `import` / `rollback` 之外还有脚本写的 `ai-bulk`、`seed` ⇒ 别把未知来源
    // 一律说成「界面」（那会让用户以为是人手改的）。未知来源原样显示，别吞。
    revSourceLabel(s) {
      if (!s) return '界面';
      return {ui:'界面', import:'导入', rollback:'回滚', 'ai-bulk':'AI 批量','seed':'预置数据'}[s] || s;
    },
    // ── 「这一版到底改了什么」────────────────────────────────────────────────────────────────────
    // 后端一直在下发 `payload`（新版全量快照）+ `before`（旧版快照）⇒ **不需要新接口**，
    // 在界面上把两份快照按同一份字段白名单比一遍即可。字段顺序 = 阅读优先级（⛔ 别用后端列顺序）。
    revFieldLabels(kind) {
      // 字段名/中文与后端 `revisions._FIELD_LABELS` 对齐（同一件事别两套说法）
      if (kind === 'metric') return [['name','名称'],['aliases','别名'],['expr','表达式'],['source_kind','口径类型'],['sql_text','SQL 口径'],['default_table','默认表'],['default_filter','默认过滤'],['time_column','时间列'],['group_columns','分组列'],['format','格式'],['target','目标值'],['category','分组'],['definition','定义'],['published','发布'],['visible_roles','可见角色'],['owner','负责人'],['version','口径版本']];
      if (kind === 'relation') return [['from_col','起点列'],['to_col','终点列'],['join_type','关联方式'],['description','说明']];
      return [['name','名称'],['aliases','别名'],['definition','定义'],['sql_fragment','SQL 片段'],['tags','标签'],['category','分组'],['parent_id','上级术语']];
    },
    // null / "" / 缺失一律读成空（与后端 `_EMPTY_AS_NULL` 同口径）；数组按内容比，别比引用
    _revVal(v) {
      if (v == null) return '';
      if (Array.isArray(v)) return JSON.stringify(v);
      if (typeof v === 'boolean') return v ? '是' : '否';
      return String(v);
    },
    _revChanged(x) {
      const b = x.before || {}, p = x.payload || {};
      // 🔴 `payload` **不一定是全量**：导入 / AI 批量刷新只写它动过的那几列，`_apply()` 也只
      // `setattr` 存在的键 ⇒ 只比 payload 里**有**的字段。缺键 = 本次没提交，≠ 清空；
      // 拿缺键当空串比，会把「AI 改了两列」显示成「删掉了七列」（实测 ai-bulk 行就是这样）。
      return this.revFieldLabels(x.entity_kind).filter((f) =>
        Object.prototype.hasOwnProperty.call(p, f[0]) &&
        this._revVal(b[f[0]]) !== this._revVal(p[f[0]]));
    },
    // 默认只铺最近 3 版（2026-11-15 用户定的），点「显示更早」再看全部 —— 后端只保留
    // 最近 8 版（`revisions.MAX_KEPT`），所以这里最多展开到 8 条。
    revShown() { return this.rev.showAll ? this.rev.items : this.rev.items.slice(0, 3); },
    revChange(x) {
      const pre = x.status === 'pending' ? '拟' : (x.status === 'rejected' ? '被驳回的' : '');
      if (x.action === 'create') {
        const set = this.revFieldLabels(x.entity_kind).filter((f) => this._revVal((x.payload||{})[f[0]]) !== '');
        if (!set.length) return pre + '新增（全部字段为空）';
        return pre + '新增：' + set.slice(0,4).map(f=>f[1]).join('、') + (set.length>4 ? ' 等 '+set.length+' 项' : '');
      }
      if (x.action === 'delete') return pre + '删除整条（仍可回滚恢复）';
      const ch = this._revChanged(x);
      if (!ch.length) return '无字段变化（提交内容与当时生效的一致）';
      return pre + '改动 ' + ch.length + ' 项：' + ch.slice(0,4).map(f=>f[1]).join('、') + (ch.length>4 ? ' 等' : '');
    },
    // 快照里的 `parent_id` 存的是术语 id（8 位随机串）⇒ 界面上要翻成名字，否则提示里是一串乱码
    _revShow(k, v) {
      if (k === 'parent_id') { const id = this._revVal(v); return id ? this.parentName(id) : '（顶层）'; }
      return this._revVal(v);
    },
    // 悬停看改前 → 改后（截断，整份快照不适合铺在行里）
    revDiffTip(x) {
      const b = x.before || {}, p = x.payload || {};
      const cut = (s) => { s = String(s || '').replace(/\s+/g,' ').trim(); return s ? (s.length>60 ? s.slice(0,60)+'…' : s) : '（空）'; };
      if (x.action === 'create') {
        const set = this.revFieldLabels(x.entity_kind).filter((f) => this._revVal(p[f[0]]) !== '');
        return set.length ? set.slice(0,4).map(f => f[1]+'：'+cut(this._revShow(f[0], p[f[0]]))).join('\n') : '新增了一条空记录';
      }
      if (x.action === 'delete') return '整条被删除；点「回滚到此版本」可把原值写回来（历史不会被改写）。';
      const ch = this._revChanged(x);
      if (!ch.length) return '字段值与当时生效的一致（可能只改了提交备注/审核理由）';
      return ch.slice(0,5).map(f => f[1]+'：'+cut(this._revShow(f[0], b[f[0]]))+' → '+cut(this._revShow(f[0], p[f[0]]))).join('\n');
    },
    pendKindLabel(k) { return {term:'术语',metric:'指标',relation:'表关联'}[k] || k; },
    /* 待审行的标题/摘要：**删除**那条的 `payload` 是空对象（内容在 `before` 里），
       所以两处都要 `payload → before → current` 依次回落，否则删一条术语会显示成「（无名称）」。 */
    _pendSrc(it) { const p = it.payload || {}; const b = it.before || {}; const c = it.current || {}; return {p:p, b:b, c:c}; },
    pendTitle(it) {
      const s = this._pendSrc(it);
      const name = s.p.name || s.b.name || s.c.name;
      if (it.entity_kind === 'relation') {
        const from = s.p.from_col || s.b.from_col || s.c.from_col || '?';
        const to = s.p.to_col || s.b.to_col || s.c.to_col || '?';
        return from + ' → ' + to;
      }
      return name || '（无名称）';
    },
    pendPreview(it) {
      const s = this._pendSrc(it);
      return s.p.definition || s.p.expr || s.p.sql_fragment
          || s.b.definition || s.b.expr || s.b.sql_fragment || '';
    },
    async save() {
      if (!this.form.name && !this.form.from_col) return;
      if (this.selectedFolder && !this.form.category) this.form.category = this._folderToCat(this.selectedFolder);
      const t=this.tab==='terms'?'term':this.tab==='metrics'?'metric':'relation';
      const url='/api/v1/semantic/'+t+'s'+(this.editing?'/'+this.editing.id:'');
      const method=this.editing?'PUT':'POST';
      this.saveError='';
      const r = await fetch(url,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(this.form)});
      if (!r.ok) {
        // 409 = 名字/别名与别的口径撞了。把后端那句原样显示（里面写了撞的是谁）——
        // ⛔ 别改成「保存失败」：用户不知道去改哪个字段。
        let msg = '保存失败（HTTP '+r.status+'）';
        try { const d = await r.json(); if (d && d.detail) msg = String(d.detail); } catch(e) {}
        this.saveError = msg;
        return;
      }
      /* 审核开时后端回 `pending:true` —— 那就是「**保存成功但没生效**」的唯一信号。
         这句话必须落在页内（⛔ 不用 toast：toast 会飘走，而用户此刻正盯着表单里已经消失的改动）。 */
      const d = await r.json().catch(()=>({}));
      const wasPending = !!(d && d.pending);
      await this.load();
      this.saveNotice = wasPending ? '已提交，正在用的口径暂时不变（等审核通过后生效）' : '';
      /* 存成功就**收起表单**，新增也一样（用户报「新增/提交审核之后编辑窗口常驻，干嘛呢」）。
         原先新增走「持续新增」：清空字段但**窗口留在原地** —— 审核开时尤其误导：待审的条目
         **不会**出现在列表里（没生效），屏幕上只剩一个空表单 + 一句「已提交」，看着像没存上。
         提示不会跟着消失：`saveNotice` 渲染在工具条下方（表单收起也看得见）。
         ⛔ 别改回「留在原地」——要再加一条就点「+ 新增」（分组仍回落 `selectedFolder`）。 */
      this.resetForm();
    },
    async del() {
      if(!this.editing)return;
      // 审核开时删除也进待审 ⇒ 条目不会消失。⛔ 静默会让用户以为删失败了（或以为删成功了）
      const r = await fetch('/api/v1/semantic/'+this.tab+'/'+this.editing.id,{method:'DELETE'});
      const d = await r.json().catch(()=>({}));
      this.saveNotice = (d && d.pending) ? '删除已提交，正在用的口径暂时不变（等审核通过后生效）' : '已删除';
      this.resetForm(); await this.load();
    },
    async loadOwners() {
      // 责任人候选：只影响输入框的下拉提示。读不到 ⇒ 静默空着（手填照旧可用），⛔ 不弹错。
      if (this.ownersLoaded) return;
      this.ownersLoaded = true;
      try {
        const r = await fetch('/api/v1/semantic/owners');
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const d = await r.json();
        this.owners = Array.isArray(d.items) ? d.items : [];
      } catch(e) { this.owners = []; }
    },
    async delClick(item) {
      // 卡片右侧的删除：第一击只武装，第二击才发请求（原先是单击直删）
      if (!this.armDelete('sem:' + this.tab + ':' + item.id)) return;
      if (this.editing && this.editing.id === item.id) this.closeForm();
      const r = await fetch('/api/v1/semantic/' + this.tab + '/' + item.id, { method:'DELETE' });
      const d = await r.json().catch(()=>({}));
      this.saveNotice = (d && d.pending) ? '删除已提交，正在用的口径暂时不变（等审核通过后生效）' : '';
      await this.load();
    },
    async autoDiscover() {
      try {
        const r = await fetch('/api/v1/semantic/auto-discover', { method:'POST' });
        const d = await r.json();
        Q.toast((d.note||'发现 ' + d.discovered + ' 条关联').replace(/^OK: /,''), 'success');
        await this.load();
      } catch(e) { Q.toast('自动发现失败', 'error'); }
    },
    async aiPolish(field) {
      const text = this.form[field];
      if (!text || this.aiBusy) return;
      this.aiBusy = true; this.polishField = field;
      try {
        const r = await fetch('/api/v1/polish-text', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ text }) });
        const d = await r.json();
        if (d.polished && d.polished.length > 3 && d.polished !== text) this.form[field] = d.polished.trim();
      } catch(e) {}
      this.aiBusy = false; this.polishField = '';
    },
    /* AI 生成口径（`POST /semantic/ai-draft`）：把**当前数据源可见的**表/列交给后端，
       拿回 definition + （default_table+expr | sql_text）。服务端已校验表、列与 SQL 只读性，
       不合格整份拒收（这里只显示 `detail`）。
       🔴 只填**还空着**的字段：用户已经写了的字段一律保留并如实列出 —— ⛔ 不静默覆盖口径。
       生成结果**不落库**，仍走表单下方的保存（审核流）。 */
    async aiDraft() {
      if (this.aiDraftBusy) return;
      const name = (this.form.name || '').trim();
      if (!name) { this.aiDraftInfo = { error:'先填名称，AI 按名称生成口径', warnings:[], tables:[] }; return; }
      const kind = this.tab === 'terms' ? 'term' : 'metric';
      this.aiDraftBusy = true; this.aiDraftInfo = null;
      try {
        const r = await fetch('/api/v1/semantic/ai-draft', { method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({
            kind, name,
            category: this._folderToCat(this.selectedFolder) || this.form.category || '',
            // 指标：把已写的定义当补充要求（模型按它对齐口径）；术语本身就是要生成定义，不传
            hint: kind === 'metric' ? (this.form.definition || '') : '',
            datasource_id: Q.opts.datasourceId || '',
            db_name: Q.opts.dbName || '',
          }) });
        const d = await r.json();
        if (!r.ok) { this.aiDraftInfo = { error: d.detail || ('HTTP '+r.status), warnings:[], tables:[] }; return; }
        const draft = d.draft || {};
        const kept = [];
        /* 🔴 覆盖判据：字段为空，或当前值**就是上一次 AI 写的**（与 `aiFilled` 快照相同）。
           用户手改过的、编辑已有条目时带出来的值 ⇒ 保留并列出。
           ⛔ 不能只用「非空就保留」：那样第二次点生成时，AI 自己的上次结果会被当成用户内容，
           界面就变成"永远不覆盖"，用户只能手动清空重来。 */
        const put = (key, val) => {
          if (val === undefined || val === null || val === '') return;
          const cur = this.form[key];
          const empty = Array.isArray(cur) ? !cur.length : !String(cur == null ? '' : cur).trim();
          const fromAI = Object.prototype.hasOwnProperty.call(this.aiFilled, key)
            && String(cur == null ? '' : cur) === String(this.aiFilled[key]);
          if (!empty && !fromAI && String(cur) !== String(val)) { kept.push(key); return; }
          this.form[key] = val;
          this.aiFilled[key] = val;
        };
        put('definition', draft.definition);
        if (Array.isArray(draft.aliases)) put('aliases', draft.aliases.filter(Boolean).join('，'));
        else put('aliases', draft.aliases);
        if (kind === 'term') {
          put('sql_fragment', draft.sql_fragment);
        } else if ((draft.source_kind || 'table') === 'sql') {
          // SQL 型：当前没写 SQL，或那段 SQL 是上次 AI 写的 ⇒ 覆盖并切到 SQL 口径
          const curSql = String(this.form.sql_text || '');
          const sqlFromAI = this.aiFilled.sql_text !== undefined && curSql === this.aiFilled.sql_text;
          if (!curSql.trim() || sqlFromAI) {
            this.form.sql_text = draft.sql_text || '';
            this.form.source_kind = 'sql';
            this.aiFilled.sql_text = this.form.sql_text;
            this.aiFilled.source_kind = 'sql';
          } else if (curSql !== draft.sql_text) kept.push('sql_text');
        } else {
          /* 表型：如果当前停在 SQL 口径、而那段 SQL 是 AI 上次写的 ⇒ 切回表型，
             否则新填的 default_table/expr 在界面上根本看不见（藏在另一个分支里）。 */
          const curSql = String(this.form.sql_text || '').trim();
          const sqlFromAI = this.aiFilled.sql_text !== undefined
            && String(this.form.sql_text || '') === this.aiFilled.sql_text;
          if (!curSql || sqlFromAI) {
            this.form.source_kind = 'table';
            this.aiFilled.source_kind = 'table';
          }
          put('default_table', draft.default_table);
          put('expr', draft.expr);
          put('time_column', draft.time_column);
        }
        const warnings = [...(d.warnings || [])];
        if (kept.length) warnings.push('这些字段已有你手动填写的内容，AI 没有覆盖：' + kept.join('、'));
        this.aiDraftInfo = { error:'', warnings, tables: (d.basis && d.basis.tables) || [] };
      } catch(e) {
        this.aiDraftInfo = { error: e.message || '生成失败', warnings:[], tables:[] };
      }
      this.aiDraftBusy = false;
    },
    /* 术语的「✨ 生成 SQL」：只产 `sql_fragment`（`target=sql_fragment`）。
       后端拿**当前数据源可见的表/列**做严格校验 —— 编造的表或列直接 400，不会落进输入框。
       这是显式要求生成该字段 ⇒ 直接覆盖它；现有内容会作为「现有片段」提示给模型参考。 */
    async aiDraftSql() {
      if (this.aiDraftBusy) return;
      const name = (this.form.name || '').trim();
      if (!name) {
        this.aiDraftInfo = { error:'先填名称，AI 按名称生成 SQL 片段', warnings:[], tables:[] };
        return;
      }
      this.aiDraftBusy = true; this.aiDraftInfo = null;
      try {
        const r = await fetch('/api/v1/semantic/ai-draft', { method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({
            kind:'term', target:'sql_fragment', name,
            definition: this.form.definition || '',
            current: this.form.sql_fragment || '',
            hint: '',
            datasource_id: Q.opts.datasourceId || '',
            db_name: Q.opts.dbName || '',
          }) });
        const d = await r.json();
        if (!r.ok) {
          this.aiDraftInfo = { error: d.detail || ('HTTP '+r.status), warnings:[], tables:[] };
          return;
        }
        const frag = (d.draft && d.draft.sql_fragment) || '';
        this.form.sql_fragment = frag;
        this.aiFilled.sql_fragment = frag;
        this.aiDraftInfo = {
          error:'', warnings: d.warnings || [],
          tables: (d.basis && d.basis.tables) || [],
        };
      } catch(e) {
        this.aiDraftInfo = { error: e.message || '生成失败', warnings:[], tables:[] };
      }
      this.aiDraftBusy = false;
    },
    async importPreset(name) {
      // 旧入口（未装/升级之前的老路径）。保留是因为 chips 之外的调用点可能还在用，
      // 语义上等价于 installPack(pack_id)，只是入参是中文预设名。
      try {
        const r = await fetch('/api/v1/semantic/presets/'+encodeURIComponent(name), { method:'POST' });
        const d = await r.json();
        if (r.ok) { Q.toast('已导入 '+d.imported.terms+' 术语, '+d.imported.metrics+' 指标', 'success'); await this.load(); }
        else Q.toast('导入失败', 'error');
      } catch(e) { Q.toast('导入失败', 'error'); }
    },
    // ── ④ 语义包（原「技能包」，为「技能」让名） ──────────────────────────────────────────────────────
    packChipStyle(p) {
      // 已装 = 实心强调（主色描边 + 主色淡底），未装 = 中性描边。
      // 底色必须用 color-mix 而不是 rgba：主题色变量在不同主题下不是固定 RGB。
      const base = 'font-size:10px;border-radius:14px;cursor:pointer;padding:3px 10px;white-space:nowrap;transition:all .15s;';
      return base + (p.installed
        ? 'border:1px solid var(--primary);background:color-mix(in srgb, var(--primary) 12%, transparent);color:var(--primary);'
        : 'border:1px solid var(--border);background:var(--bg);color:var(--text-muted);');
    },
    async loadPacks() {
      // fire-and-forget：包列表挂了不该拖垮术语/指标列表的渲染，所以整体 try 吞掉。
      try {
        const d = await fetch('/api/v1/skill-packs').then(r=>r.json());
        this.packs = d.packs || [];
      } catch(e) { this.packs = []; }
    },
    /* 安装/更新**不是**删除按钮 ⇒ 按口径「非删除类确认直接执行」。原 confirm 里那句
       「不覆盖你改过的行」是唯一的告知点，已搬进 chip 的 :title（见模板里 installPack 那个按钮）。 */
    async installPack(p) {
      if (this.packBusy) return;
      const verb = p.installed ? '更新' : '安装';
      this.packBusy = p.pack_id;
      try {
        const r = await fetch('/api/v1/skill-packs/'+encodeURIComponent(p.pack_id)+'/install', { method:'POST' });
        const d = await r.json();
        if (r.ok) {
          // 如实报告：跳过数是「你的同名词条没被覆盖」的证据，别藏起来。
          const sk = d.skipped ? (d.skipped.terms + d.skipped.metrics + d.skipped.relations) : 0;
          Q.toast('已'+verb+' '+d.name+' v'+d.version+'：新增 '+
                  (d.added.terms + d.added.metrics + d.added.relations) + ' 条' +
                  (sk ? '，跳过同名 '+sk+' 条' : ''), 'success');
          await this.load();
        } else Q.toast(d.detail || '操作失败', 'error');
      } catch(e) { Q.toast('操作失败', 'error'); }
      this.packBusy = '';
    },
    async uninstallPack(p) {
      if (this.packBusy) return;
      /* 卸载**是**删除按钮（删掉该包带来的术语/指标/表关联）⇒ 按用户主规则走两击武装，
         不走「非删除类直接执行」。键带 `pack:` 前缀，与同屏的其它删除键不撞。
         🔴 「删的是包带来的，不是你的」这句必须留在按钮的 :title 里 —— 这是卸载最容易被误解的一点。 */
      if (!this.armDelete('pack:' + p.pack_id)) return;
      this.packBusy = p.pack_id;
      try {
        const r = await fetch('/api/v1/skill-packs/'+encodeURIComponent(p.pack_id), { method:'DELETE' });
        const d = await r.json();
        if (r.ok) {
          Q.toast('已卸载 '+p.name+'：删除 '+(d.removed_total||0)+' 条', 'success');
          await this.load();
        } else Q.toast(d.detail || '卸载失败', 'error');
      } catch(e) { Q.toast('卸载失败', 'error'); }
      this.packBusy = '';
    },
    async exportSemantic() {
      try {
        const r = await fetch('/api/v1/semantic/export');
        const blob = await r.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a'); a.href=url; a.download='semantic_export.xlsx'; a.click();
        URL.revokeObjectURL(url);
      } catch(e) { Q.toast('导出失败', 'error'); }
    },
    async aiSuggest() {
      if (!this.selectedFolder) { Q.toast('请先选择左侧分组', 'error'); return; }
      this.suggestLoading = true; this.showSuggest = true;
      const t = this.tab==='terms'?'term':'metric';
      const items = this.folderItems.map(x=>x.name);
      try {
        const r = await fetch('/api/v1/semantic/suggest/'+t, { method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ category: this._folderToCat(this.selectedFolder), existing: items }) });
        const d = await r.json();
        this.suggestions = (d.suggestions||[]).map(s => {
          const parts = String(s).split(/[,，]/);
          return { raw: s, name: (parts[0]||'').trim(), alias: (parts[1]||'').trim(), detail: (parts[2]||'').trim(), editing: false, added: false };
        });
      } catch(e) { this.suggestions = []; }
      this.suggestLoading = false;
    },
    highlight(text) {
      if (!this.search || !text) return text;
      const q = this.search.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      const re = new RegExp('('+q+')', 'gi');
      return String(text).replace(re, '<mark class="hl">$1</mark>');
    },
    async doTest() {
      const q = this.testQuery.trim(); if (!q) { this.testResult=null; return; }
      try { const r = await fetch('/api/v1/semantic/test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q})}); this.testResult = await r.json(); } catch(e) { this.testResult = null; }
    },
    async addSuggestion(sug) {
      const t = this.tab==='terms'?'term':'metric';
      try {
        const body = t==='term'
          ? { name: sug.name, aliases: sug.alias, definition: sug.detail, category: this._folderToCat(this.selectedFolder) }
          : { name: sug.name, aliases: sug.alias, expr: sug.detail, category: this._folderToCat(this.selectedFolder) };
        const r = await fetch('/api/v1/semantic/'+t+'s', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
        if (r.ok) { sug.added = true; await this.load(); }
      } catch(e) {}
    },
    /* 导入 = 两步：先 `?preview=1` 试跑（⛔ 不写库），人看过再确认。
       🔴 预览与真导入在后端是**同一份 `plan_import`**，所以这里预告的数字就是落地结果。 */
    async importSemanticFile() {
      const input = document.createElement('input'); input.type='file'; input.accept='.xlsx';
      input.onchange = async () => {
        const file = input.files[0]; if (!file) return;
        this.semImport = { file, report:null, busy:true, error:'' };
        try {
          const form = new FormData(); form.append('file', file);
          const r = await fetch('/api/v1/semantic/import?preview=1', { method:'POST', body: form });
          const d = await r.json();
          if (!r.ok) throw new Error(d.detail || ('HTTP '+r.status));
          this.semImport = { file, report:d, busy:false, error:'' };
        } catch(e) { this.semImport = { file:null, report:null, busy:false, error: e.message }; }
      };
      input.click();
    },
    async confirmSemanticImport() {
      const file = this.semImport && this.semImport.file; if (!file || this.semImport.busy) return;
      this.semImport.busy = true;
      try {
        const form = new FormData(); form.append('file', file);
        const r = await fetch('/api/v1/semantic/import', { method:'POST', body: form });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || ('HTTP '+r.status));
        // 落库后只留结果摘要（`file` 置空 ⇒ 按钮不再可点，⛔ 别让同一份文件写两遍）
        this.semImport = { file:null, report:{ ...d, done:true }, busy:false, error:'' };
        await this.load();
      } catch(e) { this.semImport = { ...this.semImport, busy:false, error: e.message }; }
    },
    async createFolder() {
      const name = (this.newFolderName||'').trim();
      if (!name) return;
      const ftype = this.tab==='terms'?'terms':'metrics';
      try { await fetch('/api/v1/semantic/folders/'+ftype, { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({name}) }); } catch(e) {}
      this.selectedFolder = name;
      this.showNewFolder = false;
      this.newFolderName = '';
      this.resetForm();
      await this.load();
    },
    /* 新增互斥。失败一律**页内**说（⛔ 不 toast：这是表单，错误得贴着输入框）
       —— 400/404/409 的 `detail` 是后端逐字给的中文句子，直接展示。 */
    async addExclusion() {
      this.excErr='';
      const { a, b, reason } = this.exc;
      if (!a || !b) { this.excErr='两端都要选一条术语'; return; }
      if (a === b) { this.excErr='不能选同一条术语（自反没有意义）'; return; }
      this.excBusy=true;
      try {
        const r = await fetch('/api/v1/semantic/exclusions', { method:'POST',
          headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ a_term_id:a, b_term_id:b, reason:(reason||'').trim() }) });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) { this.excErr = d.detail || ('保存失败（HTTP '+r.status+'）'); return; }
        this.exc = { a:'', b:'', reason:'' };
        await this.load();
      } catch(e) { this.excErr='保存失败：'+((e&&e.message)||e); }
      finally { this.excBusy=false; }
    },
    /* 删除互斥：两击武装（全仓同一口径 —— 首击只是变红，3 秒后自动解除）。
       互斥**没有编辑面**：改一句原因就是删了重建，避免「同一条改写」与「新加一条」两种状态。 */
    delExclusion(x) {
      if (this.delArm !== 'exc:'+x.id) {
        this.delArm = 'exc:'+x.id;
        clearTimeout(this._excArm);
        this._excArm = setTimeout(() => { if (this.delArm === 'exc:'+x.id) this.delArm=''; }, 3000);
        return;
      }
      this.delArm=''; this.excErr=''; this.excBusy=true;
      fetch('/api/v1/semantic/exclusions/'+x.id, { method:'DELETE' })
        .then(r => { if (!r.ok && r.status !== 404) this.excErr='删除失败（HTTP '+r.status+'）'; return this.load(); })
        .catch(e => { this.excErr='删除失败：'+((e&&e.message)||e); })
        .finally(() => { this.excBusy=false; });
    },
    /* 互斥两端的选择器：自绘触发器 + teleport 菜单（与「上级术语」同一套 `.sem-pick`）。
       理由同上：原生 select 的系统灰底/系统弹层怎么调都不像旁边的 input，且弹层高度不可控。
       菜单最多铺 10 行（CSS `.sem-menu`），超出**菜单内部滚动**，⛔ 不是把整张列表往下撑。 */
    excPickLabel(which) {
      const id = this.exc[which];
      const t = (this.sdata.terms || []).find(x => x.id === id);
      if (t) return (t.category ? t.category + ' · ' : '') + (t.name || '（未命名）');
      return which === 'a' ? '选择一端术语…' : '选择另一端术语…';
    },
    toggleExcPicker(which) {
      if (this.excPick === which) { this.excPick = ''; return; }
      this.openExcPicker(which);
    },
    openExcPicker(which) {
      const el = this.$refs[which === 'a' ? 'excATrigger' : 'excBTrigger'];
      if (!el) return;
      const r = el.getBoundingClientRect();
      this.excPos = { top: r.bottom + 4, left: r.left, width: Math.max(r.width, 220) };
      this.excPick = which;
      // 菜单高度要等它渲染出来才知道 ⇒ 下一帧再决定往上开还是往下开
      this.$nextTick(() => this._placeExcMenu(which));
    },
    _placeExcMenu(which) {
      const pop = this.$refs.excPop;
      const el = this.$refs[which === 'a' ? 'excATrigger' : 'excBTrigger'];
      if (!pop || !el) return;
      const r = el.getBoundingClientRect();
      const h = pop.offsetHeight;
      let top = r.bottom + 4;
      if (top + h > window.innerHeight - 8 && r.top - h - 4 >= 8) top = r.top - h - 4;
      const left = Math.max(8, Math.min(r.left, window.innerWidth - this.excPos.width - 8));
      this.excPos = { top, left, width: this.excPos.width };
    },
    /* 另一端已选的术语不可选（与服务端口径一致）—— 在**选的时候**就挡，⛔ 别等保存才报错。 */
    pickExcTerm(id) {
      const which = this.excPick;
      if (!which) return;
      const other = which === 'a' ? this.exc.b : this.exc.a;
      if (id && id === other) return;
      this.exc[which] = id;
      this.excPick = '';
      this.excErr = '';
    },
    _onExcDocDown(e) {
      if (!this.excPick) return;
      const t = e.target;
      if (t && t.closest && t.closest('.sem-pick')) return;   // 触发器自己 toggle
      const pop = this.$refs.excPop;
      if (pop && pop.contains(t)) return;
      this.excPick = '';
    },
    _onExcKey(e) { if (e.key === 'Escape' && this.excPick) this.excPick = ''; },
    _onExcScroll(e) {
      const pop = this.$refs.excPop;
      if (pop && pop.contains(e.target)) return;             // 菜单自己滚动不算
      if (this.excPick) this.excPick = '';
    },
    // ── 术语图谱（语义层 ③）────────────────────────────────────────────────
    disposeGraph() {
      if (this._graphRO) { this._graphRO.disconnect(); this._graphRO = null; }
      if (this._graphChart) { this._graphChart.dispose(); this._graphChart = null; }
    },
    async loadGraph() {
      this.graph.loading = true; this.graph.error = '';
      try {
        let url = '/api/v1/semantic/graph';
        if (this.graph.focus) {
          url += '?focus=' + encodeURIComponent(this.graph.focus.id)
               + '&depth=' + (Math.max(0, Math.min(3, this.graph.depth | 0)));
        } else if (!this.graph.includeIsolated) {
          url += '?include_isolated=0';
        }
        const r = await fetch(url);
        if (!r.ok) throw new Error('HTTP ' + r.status);
        this.graph.data = await r.json();
      } catch(e) {
        this.graph.data = null;
        this.graph.error = '关系图加载失败：' + ((e && e.message) || e);
      } finally { this.graph.loading = false; }
      await this.$nextTick();
      this.renderGraph();
    },
    /* 搜索 → 聚焦：按「名字精确 → 名字包含 → 别名包含」找**第一条**术语。
       ⚠️ 找不到只写 `graph.note`（工具条上的灰字），⛔ 不塞 `graph.error` —— 那是整块画布的
       错误态，会把还在的图换成错误面板。 */
    focusTerm() {
      this.graph.note = '';
      const q = String(this.graph.q || '').trim();
      if (!q) return;
      const low = q.toLowerCase();
      const terms = this.sdata.terms || [];
      const hit = terms.find(t => String(t.name || '').toLowerCase() === low)
        || terms.find(t => String(t.name || '').toLowerCase().indexOf(low) >= 0)
        || terms.find(t => String(t.aliases || '').toLowerCase().indexOf(low) >= 0);
      if (!hit) { this.graph.note = '没找到包含「' + q + '」的术语'; return; }
      this.setFocus(hit);
    },
    setFocus(t) {
      this.graph.focus = { id: t.id, name: t.name };
      this.graph.q = '';
      this.graph.note = '';
      this.loadGraph();
    },
    clearFocus() { this.graph.focus = null; this.graph.note = ''; this.loadGraph(); },
    setDepth(d) { this.graph.depth = d; if (this.graph.focus) this.loadGraph(); },
    /* 「显示孤立术语」开关：孤立术语只有在**全量图**里才有意义 ⇒ 勾选/取消时自动取消聚焦。 */
    toggleIsolated() { this.graph.focus = null; this.loadGraph(); },
    renderGraph() {
      const el = this.$refs.graphEl;
      const d = this.graph.data;
      this.disposeGraph();
      if (!el || !d || !(d.nodes || []).length) return;
      ensureECharts(false).then(() => {
        // 等待图表库期间切走了 tab / 又重新加载了一次 ⇒ 放弃这一份，交给更新的那次
        if (!this.$refs.graphEl || this.tab !== 'graph' || this.graph.data !== d) return;
        const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
          (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
        const dark = App.theme === 'dark';
        const byId = {}; d.nodes.forEach(n => { byId[n.id] = n.name; });
        const degree = {};
        (d.edges || []).forEach(e => {
          degree[e.source] = (degree[e.source] || 0) + 1;
          degree[e.target] = (degree[e.target] || 0) + 1;
        });
        /* 🔴 配色口径（用户 2026-11-15 两次拍板）：**同一簇（category）一个颜色**，而且**要浅**。
           ⛔ 别再统一成一个深色（分不清簇），也⛔ 别上高饱和六色（看着乱）。
           每组给一对色：浅填充 + 同色相描边；随包术语只是把描边变虚线，**不另占一个颜色**。
           颜色按 cats 的下标取，超出调色板就循环 —— 加分组不会让某个簇没颜色。 */
        const cats = [];
        d.nodes.forEach(n => { const c = n.category || '未分组'; if (cats.indexOf(c) < 0) cats.push(c); });
        const PAIRS = dark
          ? [['#6366f1','#c7d2fe'], ['#0ea5e9','#bae6fd'], ['#14b8a6','#99f6e4'], ['#22c55e','#bbf7d0'],
             ['#eab308','#fef08a'], ['#f97316','#fed7aa'], ['#ef4444','#fecaca'], ['#a855f7','#e9d5ff']]
          : [['#c7d2fe','#6366f1'], ['#bfdbfe','#2563eb'], ['#bae6fd','#0284c7'], ['#bbf7d0','#16a34a'],
             ['#fde68a','#b45309'], ['#fed7aa','#c2410c'], ['#fecaca','#dc2626'], ['#e9d5ff','#9333ea']];
        const pairAt = (i) => PAIRS[((i % PAIRS.length) + PAIRS.length) % PAIRS.length];
        const data = d.nodes.map(n => {
          const [fill, stroke] = pairAt(Math.max(0, cats.indexOf(n.category || '未分组')));
          return {
            id: n.id, name: n.name,
            category: Math.max(0, cats.indexOf(n.category || '未分组')),
            symbolSize: 24 + Math.min(26, (degree[n.id] || 0) * 7),
            itemStyle: Object.assign({ color: fill, borderColor: stroke, borderWidth: 1.5 },
              n.pack_id ? { borderType: 'dashed', borderWidth: 2 } : {}),
          };
        });
        /* 🔴🔴 `source/target` 必须填**节点 id**，⛔ 不能按名字连边。
           ECharts 5.5.1 实测（无头 SSR 复现，2026-11-15）：节点同时给了 `id` 和 `name` 时，
           links 里写 `source:'术语名'` 会被**整条静默丢掉** —— 不报错、计数照旧，画面上只剩
           带描边的圆，看起来「根本不是关系图」。
           名字另存 `sName/tName` 只给 tooltip 用（tooltip 里出现 id 对用户没有意义）。 */
        const links = (d.edges || []).map(e => ({
          source: e.source, target: e.target,
          sName: byId[e.source] || e.source, tName: byId[e.target] || e.target,
          kind: e.kind, reason: e.reason || '',
          symbol: ['none', e.kind === 'parent' ? 'arrow' : 'none'],
          symbolSize: [0, 7],
          lineStyle: e.kind === 'exclusion'
            ? { color: '#ef4444', type: 'dashed', width: 2.2, curveness: 0.08 }
            : { color: '#94a3b8', width: 1.8, type: 'solid' },
        }));
        const chart = echarts.init(this.$refs.graphEl);
        this._graphChart = chart;
        chart.setOption({
          tooltip: {
            confine: true,
            // ⚠️ 名字/别名/分组是**用户写的**，而 ECharts tooltip 按 HTML 渲染 ⇒ 必须转义
            formatter: (p) => {
              if (p.dataType === 'edge') {
                const L = p.data;
                const head = L.kind === 'exclusion' ? '互斥' : '上级';
                const arrow = L.kind === 'exclusion' ? ' × ' : ' → ';
                return '<b>' + head + '</b>：' + esc(L.sName) + arrow + esc(L.tName)
                  + (L.reason ? '<br/>' + esc(L.reason) : '');
              }
              const n = d.nodes.find(x => x.name === p.name) || {};
              return '<b>' + esc(p.name) + '</b>'
                + (n.category ? '<br/>分组：' + esc(n.category) : '')
                + (n.aliases ? '<br/>别名：' + esc(n.aliases) : '')
                + (n.pack_id ? '<br/>随包：' + esc(n.pack_id) : '');
            },
          },
          /* 分组图例：唯一作用是「这个颜色是哪个簇」。线型/随包描边的说明仍只在模板那一行，
             两处不要重复（重复就会漂）。 */
          legend: [{ type: 'scroll', data: cats, bottom: 0, itemWidth: 9, itemHeight: 9,
                     itemGap: 12, textStyle: { color: dark ? '#cbd5e1' : '#475569', fontSize: 10 } }],
          series: [{
            type: 'graph', layout: 'force', roam: true, draggable: true,
            force: { repulsion: 320, edgeLength: [110, 190], gravity: 0.06 },
            categories: cats.map((c, i) => {
              const [fill] = pairAt(i);
              return { name: c, itemStyle: { color: fill } };
            }),
            data, links,
            label: { show: true, fontSize: 10, color: dark ? '#e2e8f0' : '#1a202c' },
            emphasis: { focus: 'adjacency', lineStyle: { width: 3 } },
          }],
        });
        /* 点节点 = 聚焦到它（走服务端 `?focus=&depth=` 子图）。
           ⛔ 不在这里自己求邻居：画边/子图口径只有 `semantic/graph.py` 一份。 */
        chart.on('click', (p) => {
          if (!p || p.dataType !== 'node') return;
          const n = d.nodes.find(x => x.name === p.name);
          if (n) this.setFocus({ id: n.id, name: n.name });
        });
        /* ECharts 只在 init 那一刻量一次尺寸（它**不**自己监听容器）。面板从 v-if 里新建、
           或用户拉窗口/侧栏时，画布会停在旧尺寸（典型表现：图只占一半、右下一大片空白）。
           这里挂 ResizeObserver，与 `.er-stage` 那边用手动 resize 同一个目的。 */
        if (window.ResizeObserver) {
          this._graphRO = new ResizeObserver(() => {
            if (this._graphChart) this._graphChart.resize();
          });
          this._graphRO.observe(this.$refs.graphEl);
        }
      }).catch(() => { this.graph.error = '图表库加载失败（echarts.min.js）'; });
    },
  },
  mounted() {
    this.load();
    // 互斥选择器的收起：点外面 / Esc / 页面滚动（与「上级术语」同一套；菜单自身滚动不算）
    document.addEventListener('mousedown', this._onExcDocDown, true);
    document.addEventListener('keydown', this._onExcKey);
    document.addEventListener('scroll', this._onExcScroll, true);
  },
  unmounted() {
    document.removeEventListener('mousedown', this._onExcDocDown, true);
    document.removeEventListener('keydown', this._onExcKey);
    document.removeEventListener('scroll', this._onExcScroll, true);
  },
  watch: {
    open(v) {
      if(v){this.load();this.resetForm();this.selectedFolder='';}
      if (this.tab === 'graph') { v ? this.$nextTick(() => this.loadGraph()) : this.disposeGraph(); }
    },
    tab(t) {
      this.selectedFolder=''; this.resetForm();
      // 图谱只在**看着它**的时候建实例：切走就 dispose（ECharts 的 rAF 循环不该在后台转）
      if (t === 'graph') this.$nextTick(() => this.loadGraph());
      else this.disposeGraph();
    },
  },
  /* 尺寸**跟「数据地图」「系统设置」同一组数**（`width:96vw;max-width:1440px;height:90vh`）：
     这一屏是三栏（分组目录 / 条目 / 编辑表单），860px 下右栏被挤成一条，长 `expr` 和定义基本没法看。
     ⛔ 别再单独调这一个值 —— 三处（本处 / 数据地图 / 系统设置）一起改，否则又漂回去。 */
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="width:96vw;max-width:1440px;height:90vh;max-height:90vh"><h2><span class="h2-ico" v-html="Icons.tag"></span> 语义层配置 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div style="display:flex;gap:0;border-bottom:2px solid var(--border);margin-bottom:0">
      <button @click="tab='terms'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='terms'?'var(--primary)':'transparent'),color:tab==='terms'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='terms'?'600':'400',display:'inline-flex',alignItems:'center',justifyContent:'center',gap:'4px'}"><span class="icon-14" v-html="Icons.tag"></span> 业务术语 <span style="font-size:10px;opacity:.6">({{ sdata.terms.length }})</span></button>
      <button @click="tab='metrics'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='metrics'?'var(--primary)':'transparent'),color:tab==='metrics'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='metrics'?'600':'400',display:'inline-flex',alignItems:'center',justifyContent:'center',gap:'4px'}"><span class="icon-14" v-html="Icons.barChart"></span> 业务指标 <span style="font-size:10px;opacity:.6">({{ sdata.metrics.length }})</span></button>
      <button @click="tab='relations'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='relations'?'var(--primary)':'transparent'),color:tab==='relations'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='relations'?'600':'400',display:'inline-flex',alignItems:'center',justifyContent:'center',gap:'4px'}"><span class="icon-14" v-html="Icons.link"></span> 表关联 <span style="font-size:10px;opacity:.6">({{ sdata.relations.length }})</span></button>
      <!-- 互斥 tab（语义层 ②）：只在提示词里提醒模型，不拒答。计数读 sdata.exclusions，
           老后端缺这个键时已在上面的 load() 里兜成 []。⚠️ 本段是模板字符串里的 HTML 注释，不能出现反引号。 -->
      <button @click="tab='exclusions'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='exclusions'?'var(--primary)':'transparent'),color:tab==='exclusions'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='exclusions'?'600':'400',display:'inline-flex',alignItems:'center',justifyContent:'center',gap:'4px'}"><span class="icon-14" v-html="Icons.shield"></span> 互斥 <span style="font-size:10px;opacity:.6">({{ sdata.exclusions.length }})</span></button>
      <!-- 术语关系 tab（语义层 ③）：2026-09-27 曾因**只有按钮、没有内容块**被删；本版是**真接线** ——
           数据来自 GET /semantic/graph，内容块在下方 v-if="tab==='graph'"，实例挂在 _graphChart。
           ⛔ 任何一条断了都等于把「全白 tab」放回来：删按钮要连内容块与 loadGraph 一起删。
           🔴 2026-11-15 从「图谱」改名：用户看到「图谱」以为能搜手机号/身份证展开实体关系。
           这屏画的是**术语之间的上级/互斥**，不是数据实体图（后者属 roadmap §4.3 C1，未落地）。 -->
      <button @click="tab='graph'" title="术语之间的上级 / 互斥关系；不是案件实体关系图" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='graph'?'var(--primary)':'transparent'),color:tab==='graph'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='graph'?'600':'400',display:'inline-flex',alignItems:'center',justifyContent:'center',gap:'4px'}"><span class="icon-14" v-html="Icons.nodes"></span> 术语关系 <span style="font-size:10px;opacity:.6">({{ sdata.terms.length }})</span></button>
      <!-- 语料 tab：把原来左栏那枚独立入口搬进来（2026-09-27 用户拍板）。🔴 门用 can('template')（后端 GET /examples 同档），⛔ 它**不能比弹窗自己的门（can('semantic')）更高** —— 否则这一屏对某些角色永久不可达；今天两者都是 60。⚠️ 本段是模板字符串里的 HTML 注释，**不能出现反引号**。 -->
      <button v-if="App.can('template')" @click="tab='corpus'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='corpus'?'var(--primary)':'transparent'),color:tab==='corpus'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='corpus'?'600':'400',display:'inline-flex',alignItems:'center',justifyContent:'center',gap:'4px'}"><span class="icon-14" v-html="Icons.cube"></span> 语料</button>
    </div>
<div v-if="saveError" style="margin:6px 0;padding:8px 10px;border:1px solid #dc2626;border-radius:8px;background:rgba(220,38,38,.06);color:#dc2626;font-size:12px;display:flex;align-items:flex-start;gap:8px"><span style="flex:1">{{ saveError }}</span><button @click="saveError=''" style="border:none;background:none;color:#dc2626;cursor:pointer;font-size:13px">✕</button></div>
<div v-if="['terms','metrics'].includes(tab)" style="display:flex;align-items:center;gap:6px;padding:4px 0;flex-wrap:wrap"><span style="font-size:10px;color:var(--text-dim)">语义包:</span><span v-for="p in packs" :key="p.pack_id" style="display:inline-flex;align-items:center;gap:2px"><button @click="installPack(p)" :disabled="packBusy===p.pack_id" :title="(p.description||'')+(p.installed?('（已装 v'+p.installed_version+(p.updatable?('，可更新到 v'+p.version):'')+'）'):('（未安装，共 '+(p.counts.terms+p.counts.metrics+p.counts.relations)+' 条）'))+' · 安装/更新不覆盖你改过或手工创建的同名词条'" :style="packChipStyle(p)" @mouseenter="$event.currentTarget.style.opacity='.8'" @mouseleave="$event.currentTarget.style.opacity='1'">{{ p.name }}<template v-if="p.installed"> ✓{{ p.installed_version }}</template><template v-if="p.updatable"> ↑{{ p.version }}</template></button><button v-if="p.installed" class="pack-del" :class="{'arm-on':delArm==='pack:'+p.pack_id}" @click="uninstallPack(p)" :disabled="packBusy===p.pack_id" :title="delArm==='pack:'+p.pack_id ? '再点一次确认删除' : '卸载（只删该包带来的术语/指标/表关联，你手工创建的不受影响）'"><span v-if="delArm==='pack:'+p.pack_id" class="arm-txt">确认删除</span><span v-else>✕</span></button></span><span v-if="!packs.length" style="font-size:10px;color:var(--text-dim)">加载中…</span><span style="flex:1"></span><button @click="exportSemantic()" title="导出本空间的术语/指标为 Excel" style="font-size:10px;border:1px solid var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;padding:3px 8px;white-space:nowrap;display:inline-flex;align-items:center;gap:3px"><span class="icon-12" v-html="Icons.download"></span> 导出</button><button @click="importSemanticFile()" title="从 Excel 导入术语/指标" style="font-size:10px;border:1px solid var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;padding:3px 8px;white-space:nowrap;display:inline-flex;align-items:center;gap:3px"><span class="icon-12" v-html="Icons.upload"></span> 导入</button></div>
      <!-- 导入预览（O-7）：先试跑、人看过再落库。页面内提示，⛔ 不用 toast -->
      <div v-if="semImport" style="margin:2px 0 6px;padding:8px 10px;border:1px solid var(--border);border-radius:6px;background:var(--surface);font-size:11px;display:flex;flex-direction:column;gap:4px;flex-shrink:0">
        <div v-if="semImport.busy" style="color:var(--text-dim)">正在试算…</div>
        <div v-else-if="semImport.error" style="color:#dc2626">导入失败：{{ semImport.error }}</div>
        <template v-else>
          <div v-if="semImport.report.done" style="color:var(--text)">已导入 {{ semImport.report.imported.terms }} 个术语、{{ semImport.report.imported.metrics }} 个指标。</div>
          <div style="color:var(--text)">将新增 <b>{{ semImport.report.add.terms }}</b> 个术语、<b>{{ semImport.report.add.metrics }}</b> 个指标；同名跳过 {{ semImport.report.skip.terms + semImport.report.skip.metrics }} 条（不覆盖库里已有的口径）</div>
          <div v-if="!semImport.report.scan.tables" style="color:#b45309">扫描范围：0 张表 ——「引用不存在的表/字段」这一项没查成，那部分不算「没问题」<template v-if="(semImport.report.scan.failures || []).length">（{{ semImport.report.scan.failures.map(f => f.datasource + '：' + f.reason).join('；') }}）</template></div>
          <div v-if="semImport.report.conflicts.length" style="color:#b45309">
            <div>有 {{ semImport.report.conflicts.length }} 行别名撞了别的口径，<b>这些行不会导入</b>：</div>
            <div v-for="(c,i) in semImport.report.conflicts.slice(0,20)" :key="'ic'+i" style="padding-left:10px">第 {{ c.row }} 行「{{ c.name }}」— {{ c.message }}</div>
          </div>
          <div v-if="semImport.report.dangling.length" style="color:#b45309">
            <div>有 {{ semImport.report.dangling.length }} 处在当前表结构里找不到（仍会导入，之后在「体检」里能看到）：</div>
            <div v-for="(x,i) in semImport.report.dangling.slice(0,20)" :key="'id'+i" style="padding-left:10px">第 {{ x.row }} 行「{{ x.name }}」— {{ x.message }}</div>
          </div>
          <div style="display:flex;gap:8px;margin-top:2px">
            <template v-if="!semImport.report.done && semImport.file">
              <button @click="confirmSemanticImport" style="font-size:11px;padding:3px 10px;border:1px solid var(--primary,#2563eb);border-radius:6px;background:var(--primary,#2563eb);color:#fff;cursor:pointer">确认导入</button>
              <button @click="semImport=null" style="font-size:11px;padding:3px 10px;border:1px solid var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer">取消</button>
            </template>
            <button v-else @click="semImport=null" style="font-size:11px;padding:3px 10px;border:1px solid var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer">知道了</button>
          </div>
        </template>
      </div>
    <!-- ⚠️ 这一屏的三处 tab 判据原先都是**否定式**（「tab 不等于 relations」那种写法）：
         **加一个 tab 就得记得再排除一次** —— 语料 tab 就是这么漏的（同屏三处里两处记得排除、
         一处没排）；而且写错只会多一块或少一块面板，构建与模板编译都照样全绿。
         现在一律**正向枚举**（见下方三处），并由 tests/test_portal_templates_compile.py 的
         test_no_negated_tab_predicate_in_semantic_modal 把否定式判据整个禁掉。
         ⚠️ 这是**有意的收紧**：搜索框那处（原本只排除 corpus）语义等价，也一并改成枚举。 -->
    <div v-show="!loading && ['terms','metrics','relations'].includes(tab)" style="display:flex;gap:6px;padding:6px 0"><input v-model="search" placeholder="搜索术语/指标..." style="flex:1;font-size:11px;padding:6px 10px;border:1px solid var(--border);border-radius:6px;outline:none;background:var(--bg);color:var(--text)"><button v-if="search" @click="search=''" style="font-size:11px;border:none;background:none;color:var(--text-dim);cursor:pointer">✕ 清除</button><button v-if="tab==='metrics'" @click="runLint()" :disabled="lintLoading" style="font-size:11px;padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);cursor:pointer;white-space:nowrap" title="口径体检：检查全部已发布指标，只报告不阻断发布"><span class="icon-12" v-html="Icons.activity"></span> {{ lintLoading?'检查中…':'体检' }}</button><button v-if="App.can('semantic_review') && pendingN>0" @click="pend.open ? (pend.open=false) : openPending()" style="font-size:11px;padding:6px 10px;border:1px solid var(--warning-text,#92400e);border-radius:6px;background:none;color:var(--warning-text,#92400e);cursor:pointer;white-space:nowrap" :title="pendingN+' 条口径改动在等审核；通过前正在用的口径不变'">待审核 {{ pendingN }}</button><!-- 审核开关：本空间级配置（Tenant.config），门同审核权限。⛔ 别放进「平台配置」——它是按空间的 -->
<label v-if="App.can('semantic_review')" style="display:inline-flex;align-items:center;gap:5px;flex-shrink:0;font-size:11px;color:var(--text-muted);cursor:pointer;white-space:nowrap" :title="reviewOn ? '成员的保存会先进入待审核、通过后才生效；你自己的提交直接生效（改动照样记入改版历史）' : '成员的保存直接生效（改动都记入改版历史，随时可回滚）'"><input type="checkbox" :checked="reviewOn" :disabled="reviewBusy" @change="toggleReview($event)" style="accent-color:var(--primary);cursor:pointer"> 口径审核{{ reviewOn ? '：开' : '：关' }}</label></div>
    <!-- 口径体检结果（P1a）。⛔ 不阻断发布：这是报告，不是闸门 -->
    <div v-if="tab==='metrics' && lintOpen" style="margin:4px 0;border:1px solid var(--border);border-radius:8px;background:var(--surface);font-size:11px">
      <div style="display:flex;align-items:center;gap:8px;padding:8px 10px;border-bottom:1px solid var(--border)">
        <span style="font-weight:600">口径体检</span>
        <span :style="{color:lint.errors?'var(--danger-text,#991b1b)':'var(--text-dim)'}">{{ lint.errors }} 错误 · {{ lint.warnings }} 提示</span>
        <span style="margin-left:auto;font-size:10px;color:var(--text-dim)">只报告，不影响发布</span>
        <button @click="lintOpen=false" style="border:none;background:none;color:var(--text-dim);cursor:pointer;font-size:13px">✕</button>
      </div>
      <!-- 🔴 扫不到 ≠ 没问题：没扫到数据源时把范围说出来（与标注体检同一纪律） -->
      <div v-if="lint.scan && (!lint.scan.tables || (lint.scan.failures || []).length)" style="padding:6px 10px;border-bottom:1px solid var(--border);color:#b45309">
        扫描范围：共 {{ lint.scan.tables }} 张表<template v-if="(lint.scan.failures || []).length">；{{ lint.scan.failures.length }} 个数据源没扫到（{{ lint.scan.failures.map(f => f.datasource + '：' + f.reason).join('；') }}）—— 那部分不算「没问题」</template><template v-else>；悬挂引用一条都没查成</template>
      </div>
      <div v-if="!lint.total" style="padding:12px;color:var(--text-dim)">{{ (lint.scan && !lint.scan.tables) ? '只跑了缺字段那几项检查（没扫到表结构）' : '没有发现口径问题' }}</div>
      <div v-else style="max-height:180px;overflow-y:auto">
        <div v-for="(i,idx) in lint.items" :key="idx" style="display:flex;align-items:center;gap:8px;padding:6px 10px;border-bottom:1px solid var(--border)">
          <span :style="{flexShrink:0,fontSize:'9px',padding:'1px 6px',borderRadius:'10px',background:i.level==='error'?'var(--danger-bg,#fee2e2)':'var(--warning-bg,#fef3c7)',color:i.level==='error'?'var(--danger-text,#991b1b)':'var(--warning-text,#92400e)'}">{{ i.level==='error'?'错误':'提示' }}</span>
          <span style="font-weight:600;flex-shrink:0;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ i.name }}</span>
          <span style="color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="i.message">{{ i.message }}</span>
        </div>
      </div>
    </div>
    <!-- 保存/删除的页内回执（O-7）：审核开时「成功但没生效」全靠这一条说清楚。
         ⛔ 不用 toast —— 用户此刻正盯着表单里已经消失的改动，飘走的话就等于没说过。 -->
    <div v-if="saveNotice" style="display:flex;align-items:center;gap:8px;margin:4px 0;padding:7px 10px;border:1px solid var(--primary);border-radius:8px;background:var(--primary-light);font-size:11px;color:var(--primary)">
      <span class="icon-12" v-html="Icons.check"></span>
      <span style="flex:1">{{ saveNotice }}</span>
      <button @click="saveNotice=''" style="border:none;background:none;color:var(--text-dim);cursor:pointer;font-size:13px" title="知道了">✕</button>
    </div>
    <!-- 待审核面板（O-7 后半）：门是 semantic_review（按钮同门）。⛔ 不加新 tab —— 它是工具条上的一枚按钮 + 内联面板 -->
    <div v-if="pend.open" class="sem-pend-panel" style="margin:4px 0;border:1px solid var(--border);border-radius:8px;background:var(--surface);font-size:11px">
      <div style="display:flex;align-items:center;gap:8px;padding:8px 10px;border-bottom:1px solid var(--border)">
        <span style="font-weight:600">待审核改动</span>
        <span style="color:var(--text-dim)">{{ pend.items.length }} 条</span>
        <span style="margin-left:auto;font-size:10px;color:var(--text-dim)">通过前正在用的口径不变</span>
        <button @click="loadPending()" :disabled="pend.loading" style="border:none;background:none;color:var(--text-dim);cursor:pointer;font-size:12px" title="刷新">↻</button>
        <button @click="pend.open=false" style="border:none;background:none;color:var(--text-dim);cursor:pointer;font-size:13px">✕</button>
      </div>
      <div v-if="pend.error" style="padding:7px 10px;border-bottom:1px solid var(--border);color:var(--danger)">{{ pend.error }}</div>
      <div v-if="pend.loading" style="padding:14px;text-align:center"><span class="spinner"></span></div>
      <div v-else-if="!pend.items.length" style="padding:12px;color:var(--text-dim)">没有待审核的改动</div>
      <div v-else style="max-height:260px;overflow-y:auto">
        <div v-for="it in pend.items" :key="it.id" style="padding:8px 10px;border-bottom:1px solid var(--border)">
          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
            <span style="font-size:9px;padding:1px 6px;border-radius:10px;background:var(--bg);border:1px solid var(--border);color:var(--text-muted)">{{ pendKindLabel(it.entity_kind) }}</span>
            <span style="font-weight:600">{{ pendTitle(it) }}</span>
            <span :style="{color: it.action==='delete' ? 'var(--danger)' : 'var(--text-muted)'}">{{ revActionLabel(it.action) }}</span>
            <span v-if="it.source==='import'" style="font-size:9px;color:var(--text-dim)">（导入）</span>
            <span style="margin-left:auto;font-size:9px;color:var(--text-dim)">{{ it.submitted_by || '—' }} · {{ it.submitted_at || '' }}</span>
          </div>
          <div v-if="pendPreview(it)" style="font-size:10px;color:var(--text-dim);margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ pendPreview(it) }}</div>
          <div style="display:flex;gap:6px;align-items:center;margin-top:6px;flex-wrap:wrap">
            <input v-model="pend.notes[it.id]" @input="pend.errId=0" placeholder="驳回必须写理由（会显示给提交者）" :style="{flex:'1 1 200px',minWidth:'140px',fontSize:'11px',padding:'4px 8px',border:'1px solid '+(pend.errId===it.id?'var(--danger)':'var(--border)'),borderRadius:'5px',background:'var(--bg)',color:'var(--text)',outline:'none'}">
            <button @click="approveRev(it)" :disabled="pend.busy===it.id" style="font-size:10px;padding:3px 10px;border:1px solid var(--success);border-radius:5px;background:none;color:var(--success);cursor:pointer;white-space:nowrap">通过</button>
            <button @click="rejectRev(it)" :disabled="pend.busy===it.id" style="font-size:10px;padding:3px 10px;border:1px solid var(--danger);border-radius:5px;background:none;color:var(--danger);cursor:pointer;white-space:nowrap">驳回</button>
          </div>
        </div>
      </div>
    </div>
    <!-- 改版历史（O-8）：编辑表单标题上的「改版历史」按钮打开。回滚 = 追加一版，历史不删。
         🔴 用户反馈「打开后这块不够显目，很难发现」⇒ 入口从小药丸改成带图标的按钮，面板改成
         左侧主色竖条 + 主色浅底标题行 + 版本数徽标（样式见 app.css 的 .sem-rev-*，⛔ 别再退回无框线）。 -->
    <!-- 🔴 showForm 是硬闸：历史只属于**当前展开的编辑卡**，卡片一收面板立即消失
         （用户 2026-11-15 报「折叠后改版历史卡片还在」）。⛔ 只判 rev.open 会让任何
         漏调 closeForm 的新折叠路径重新长回这个 bug。 -->
    <div v-if="rev.open && showForm" class="sem-rev-panel">
      <div class="sem-rev-head">
        <span class="sem-rev-title"><span class="icon-14" v-html="Icons.history"></span>改版历史<span class="sem-rev-count">{{ rev.loading ? '…' : (rev.items.length + ' 版') }}</span></span>
        <span v-if="rev.name" class="sem-rev-name" :title="rev.name">{{ rev.name }}</span>
        <span class="sem-rev-hint">回滚 = 追加一版，历史不删</span>
        <button class="sem-rev-close" @click="rev.open=false" title="收起改版历史">✕</button>
      </div>
      <div v-if="rev.error" class="sem-rev-error">{{ rev.error }}</div>
      <div v-if="rev.loading" style="padding:14px;text-align:center"><span class="spinner"></span></div>
      <div v-else-if="!rev.items.length && !rev.error" class="sem-rev-empty">这条还没有历史：第一次保存 / 导入 / 回滚之后，这里会逐版列出来，可随时回滚。</div>
      <div v-else-if="rev.items.length" class="sem-rev-list">
        <!-- 每行两行：上行是元信息，下行是「这一版改了什么」（revision 本就带 before/payload，
             界面直接比；⛔ 别再加一个 diff 接口）。下行悬停给改前 → 改后。
             🔴 payload **不一定是全量**（导入 / AI 批量只写动过的列）⇒ 只比 payload 里有的键，
             见 revChanged 的注释；拿缺键当空串比会把「改两列」说成「删七列」。 -->
        <div v-for="x in revShown()" :key="x.id" class="sem-rev-row">
          <div class="sem-rev-line">
            <span class="sem-rev-ver">r{{ x.version }}</span>
            <span class="sem-rev-act">{{ revActionLabel(x.action) }}</span>
            <span class="sem-rev-st" :style="{color:revStatusColor(x.status)}">{{ revStatusLabel(x.status) }}</span>
            <span class="sem-rev-meta">{{ revSourceLabel(x.source) }}<template v-if="x.submitted_by && x.submitted_by!==x.source"> · {{ x.submitted_by }}</template> · {{ x.submitted_at || '' }}<template v-if="x.review_note"> · 理由：{{ x.review_note }}</template></span>
            <button v-if="x.status==='approved'" class="sem-rev-rollback" @click="rollbackRev(x)" :disabled="rev.busy===x.id">回滚到此版本</button>
          </div>
          <div class="sem-rev-diff" :title="revDiffTip(x)">{{ revChange(x) }}</div>
        </div>
        <button v-if="rev.items.length>3 && !rev.showAll" class="sem-rev-more" @click="rev.showAll=true">显示更早的 {{ rev.items.length-3 }} 版（共 {{ rev.items.length }} 版）</button>
      </div>
    </div>
    <div v-if="loading" style="text-align:center;padding:40px"><span class="spinner"></span> 加载中...</div>
    <!-- 🔴 这层是**普通块级**容器（不是 flex）⇒ 里面的面板写 flex:1 一点用都没有。
         术语关系图靠自己的 height:100% 撑满（见下方 graph 面板），这里只要别再给它滚动条
         （图自己会 roam，双滚动条会让人以为图被裁掉）。 -->
    <div v-else style="flex:1;overflow-y:auto;margin-top:10px" :style="tab==='graph' ? {overflowY:'hidden'} : null">
      <!-- 术语/指标：左右布局 -->
      <div v-if="['terms','metrics'].includes(tab)" style="display:flex;gap:0;height:100%">
        <!-- 左栏宽度可拖（双击复位）。⛔ 别写死 175px —— 「新建分组」那行的「创建」按钮会被挤没 -->
        <div :style="{width:folderWidth+'px'}" style="border-right:1px solid var(--border);overflow-y:auto;flex-shrink:0;padding-right:10px;display:flex;flex-direction:column">
          <div style="font-size:9px;color:var(--text-dim);padding:0 8px 6px;letter-spacing:.5px;text-transform:uppercase">分组目录</div>
          <div v-if="!showNewFolder" style="margin-bottom:8px">
            <button @click="showNewFolder=true;newFolderName=''" style="width:100%;padding:6px;border:1px dashed var(--primary);border-radius:6px;background:var(--primary-light);color:var(--primary);cursor:pointer;font-size:11px;text-align:center;transition:all .15s">+ 新建分组</button>
          </div>
          <div v-if="showNewFolder" style="display:flex;gap:4px;margin-bottom:8px">
            <input v-model="newFolderName" @keydown.enter="createFolder()" @keydown.escape="showNewFolder=false;newFolderName=''" placeholder="分组名称" autofocus style="flex:1;min-width:0;font-size:11px;padding:5px 8px;border:1px solid var(--primary);border-radius:4px;outline:none;background:var(--bg);color:var(--text)">
            <button @click="createFolder()" style="flex-shrink:0;font-size:11px;border:none;border-radius:4px;background:var(--primary);color:#fff;cursor:pointer;padding:5px 10px;white-space:nowrap">创建</button>
            <button @click="showNewFolder=false" style="flex-shrink:0;font-size:11px;border:none;background:none;color:var(--text-dim);cursor:pointer;padding:5px 4px">✕</button>
          </div>
          <div v-for="f in folders" :key="f" @click="selectFolder(f)" style="padding:7px 10px;cursor:pointer;border-radius:6px;font-size:12px;margin-bottom:2px;display:flex;align-items:center;gap:6px;transition:all .1s" :style="{background:selectedFolder===f?'var(--primary-light)':'transparent',color:selectedFolder===f?'var(--primary)':'var(--text)'}">
            <span><span class="icon-14" v-html="selectedFolder===f?Icons.folderOpen:Icons.folder"></span></span>
            <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" v-html="highlight(folderLabel(f))"></span>
            <span style="font-size:9px;color:var(--text-dim);flex-shrink:0">{{ (tab==='terms'?sdata.terms:sdata.metrics).filter(x => f===UNGROUPED_FOLDER ? !x.category : x.category===f).length }}</span>
          </div>
        </div>
        <div @mousedown.prevent="startFolderDrag" @dblclick="resetFolderWidth()" title="拖动调整左栏宽度，双击恢复默认" style="width:6px;flex-shrink:0;cursor:col-resize;align-self:stretch;background:linear-gradient(90deg,transparent 2px,var(--border) 2px,var(--border) 4px,transparent 4px)"></div>
        <div style="flex:1;overflow-y:auto;padding-left:14px;display:flex;flex-direction:column;gap:10px">
          <div v-if="!selectedFolder" style="flex:1;display:flex;align-items:center;justify-content:center;color:var(--text-dim);font-size:13px">
            <div style="text-align:center"><div style="margin-bottom:8px;opacity:.4"><span class="big-ico" v-html="Icons.folder"></span></div><div>选择左侧分组或新建一个</div></div>
          </div>
          <template v-if="selectedFolder">
          <div style="display:flex;align-items:center;gap:8px;padding-bottom:6px;border-bottom:1px solid var(--border)">
            <span style="font-size:14px;font-weight:600;color:var(--text)" v-html="highlight(folderLabel(selectedFolder))"></span>
            <span @click="toggleSelectAll()" style="font-size:10px;color:var(--text-dim);cursor:pointer;user-select:none" :title="'全选/取消'">{{ folderItems.length }} 项{{ selectedItems.length?' (已选'+selectedItems.length+')':'' }}</span>
            <button @click="aiSuggest()" style="padding:5px 10px;border:1px dashed var(--primary);border-radius:5px;background:none;color:var(--primary);cursor:pointer;font-size:10px;white-space:nowrap;display:inline-flex;align-items:center;gap:4px" title="AI 根据分组和已有数据生成建议"><span class="icon-12" v-html="Icons.robot"></span> 生成</button>
            <button @click="newItem()" style="margin-left:auto;padding:5px 12px;border:none;border-radius:5px;background:var(--primary);color:#fff;cursor:pointer;font-size:11px;font-weight:500">+ 新增</button>
          </div>
          <!-- 新增表单贴在分组标题下（编辑表单则贴在对应卡片下方，见列表内 semantic-item-form） -->
          <semantic-item-form v-if="showForm && !editing" :tab="tab" :form="form" :editing="editing" :terms="sdata.terms" :acl-roles="aclRoles" :owners="ownerOptions" :review-on="reviewOn" :revision="revInfo" :preview="sqlPreview" :preview-busy="sqlPreviewBusy" :preview-error="sqlPreviewError" @save="save" @remove="del" @polish="aiPolish" @toggle-role="toggleAclRole" @history="openHistory" @preview="previewSql" :ai-busy="aiDraftBusy" :ai-info="aiDraftInfo" :polish-field="polishField" @ai-draft="aiDraft" @ai-draft-sql="aiDraftSql" @close="closeForm"></semantic-item-form>
          <!-- 条目卡片 -->
          <div v-if="folderItems.length" style="display:flex;flex-direction:column;gap:4px">
            <template v-for="item in folderItems" :key="item.id">
            <div @click="toggleEdit(item)" style="padding:10px 12px;cursor:pointer;border-radius:8px;border:1px solid var(--border);font-size:12px;display:flex;align-items:center;gap:8px;transition:all .15s" :style="{background:editing&&editing.id===item.id?'var(--primary-light)':'var(--surface)',borderColor:editing&&editing.id===item.id?'var(--primary)':selectedItems.some(x=>x.id===item.id)?'var(--primary)':'var(--border)'}">
              <input type="checkbox" :checked="selectedItems.some(x=>x.id===item.id)" @click.stop="toggleSelect(item)" style="flex-shrink:0;accent-color:var(--primary);cursor:pointer">
              <div style="display:flex;align-items:center;gap:8px;flex:1;min-width:0">
              <span class="icon-14" style="flex-shrink:0"><span v-html="tab==='terms'?Icons.prompt:Icons.barChart"></span></span>
              <div style="flex:1;min-width:0">
                <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" v-html="highlight(item.name)"></div><span v-if="tab==='metrics'" :style="{flexShrink:0,fontSize:'9px',padding:'1px 6px',borderRadius:'10px',marginLeft:'4px',background:item.published?'var(--success)':'var(--border)',color:item.published?'#fff':'var(--text-dim)'}">{{ item.published?'已发布':'草稿' }}</span><span v-if="tab==='metrics' && (item.visible_roles||[]).length" style="flex-shrink:0;font-size:9px;padding:1px 6px;border-radius:10px;margin-left:4px;background:var(--warning-bg,#fef3c7);color:var(--warning-text,#92400e)" :title="'仅 '+item.visible_roles.join('、')+' 可见'">受限</span><span v-if="heat(item.id)" style="font-size:10px;flex-shrink:0;margin-left:4px" :title="'命中 '+(stats[item.id]||0)+' 次'" v-html="heat(item.id)"></span>
                <div v-if="item.aliases" style="font-size:9px;color:var(--text-dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ item.aliases }}</div>
                <div v-if="item.definition" style="font-size:9px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:1px">{{ item.definition }}</div>
                <div v-if="tab==='terms' && item.parent_id" style="font-size:9px;color:var(--text-dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:1px" title="上级术语：命中这条时会把上级定义一并带进提示词">↑ 上级：{{ parentName(item.parent_id) }}</div>
                <div v-if="tab==='metrics' && (item.owner || item.version)" style="font-size:9px;color:var(--text-dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:1px" title="口径治理：责任人与版本"><span v-html="Icons.user" style="margin-right:2px"></span>{{ item.owner || '—' }}<span v-if="item.version"> · {{ item.version }}</span></div>
              </div>
              <!-- 删除两击：第一击武装（红底 + 「确认删除」），第二击才删；武装态必须显形，别让它停在 opacity:0 -->
              <button @click.stop="delClick(item)" :class="{'arm-on':delArm==='sem:'+tab+':'+item.id}" :title="delArm==='sem:'+tab+':'+item.id ? '再点一次确认删除' : '删除'" style="background:none;border:none;color:var(--text-dim);cursor:pointer;font-size:12px;padding:2px 6px;flex-shrink:0;transition:opacity .15s" :style="{opacity: delArm==='sem:'+tab+':'+item.id ? '1' : ''}"><span v-if="delArm==='sem:'+tab+':'+item.id" class="arm-txt">确认删除</span><span v-else v-html="Icons.trash"></span></button>
              </div>
              <!-- 展开/收起指示：这一条正在编辑时给 ▾ 且卡片换底，⛔ 别再让用户自己找表单在哪 -->
              <span style="flex-shrink:0;color:var(--text-dim);display:inline-flex;align-items:center" :title="editing&&editing.id===item.id?'收起编辑':'展开编辑'" v-html="editing&&editing.id===item.id?Icons.chevronDown:Icons.chevronRight"></span>
            </div>
            <semantic-item-form v-if="showForm && editing && editing.id===item.id" :tab="tab" :form="form" :editing="editing" :terms="sdata.terms" :acl-roles="aclRoles" :owners="ownerOptions" :review-on="reviewOn" :revision="revInfo" :preview="sqlPreview" :preview-busy="sqlPreviewBusy" :preview-error="sqlPreviewError" @save="save" @remove="del" @polish="aiPolish" @toggle-role="toggleAclRole" @history="openHistory" @preview="previewSql" :ai-busy="aiDraftBusy" :ai-info="aiDraftInfo" :polish-field="polishField" @ai-draft="aiDraft" @ai-draft-sql="aiDraftSql" @close="closeForm"></semantic-item-form>
            </template>
          </div>
          </template>
          <!-- 批量工具栏 -->
          <div v-if="batchMode" style="display:flex;flex-direction:column;gap:6px;padding:8px 12px;background:var(--primary-light);border-radius:8px;font-size:11px">
            <div style="display:flex;align-items:center;gap:8px">
              <span style="color:var(--primary);font-weight:600">已选 {{ selectedItems.length }} 项</span>
              <button @click="toggleBatchMove()" style="font-size:10px;border:1px solid var(--primary);border-radius:4px;background:none;color:var(--primary);cursor:pointer;padding:3px 8px;display:inline-flex;align-items:center;gap:3px"><span class="icon-12" v-html="Icons.folder"></span> 移动到</button>
              <button @click="batchDelete()" style="font-size:10px;border:1px solid var(--danger);border-radius:4px;background:none;color:var(--danger);cursor:pointer;padding:3px 8px;display:inline-flex;align-items:center;gap:3px"><span class="icon-12" v-html="Icons.trash"></span> 删除</button>
              <button @click="selectedItems=[];batchMode=false;showBatchMove=false" style="margin-left:auto;font-size:10px;border:none;background:none;color:var(--text-dim);cursor:pointer">取消选择</button>
            </div>
            <div v-if="showBatchMove" style="display:flex;gap:4px;flex-wrap:wrap">
              <button v-for="f in folders" :key="f" @click="batchMoveTo(f)" style="font-size:9px;border:1px solid var(--border);border-radius:12px;background:var(--bg);color:var(--text);cursor:pointer;padding:2px 10px;white-space:nowrap;transition:all .1s" @mouseenter="$event.currentTarget.style.borderColor='var(--primary)';$event.currentTarget.style.color='var(--primary)'" @mouseleave="$event.currentTarget.style.borderColor='var(--border)';$event.currentTarget.style.color='var(--text)'">{{ folderLabel(f) }}</button>
            </div>
          </div>
          <!-- AI 建议面板 -->
          <div v-if="showSuggest" style="background:var(--surface);border:1px solid var(--primary);border-radius:10px;padding:12px;margin-top:4px">
            <div style="display:flex;align-items:center;margin-bottom:8px"><span style="font-size:12px;font-weight:600;color:var(--primary);display:inline-flex;align-items:center;gap:4px"><span v-html="Icons.robot"></span> AI 建议</span><span style="font-size:9px;color:var(--text-dim);margin-left:6px">点击添加或编辑后添加</span><button @click="showSuggest=false;suggestions=[]" style="margin-left:auto;background:none;border:none;font-size:16px;cursor:pointer;color:var(--text-dim)">✕</button></div>
            <div v-if="suggestLoading" style="text-align:center;padding:16px"><span class="spinner"></span> 生成中...</div>
            <div v-else-if="!suggestions.length" style="font-size:11px;color:var(--text-muted);padding:8px">未能生成建议，请重试</div>
            <div v-else v-for="(sug,i) in suggestions" :key="i" style="display:flex;align-items:center;gap:6px;padding:6px 8px;border-bottom:1px solid var(--border);font-size:11px">
              <template v-if="!sug.editing">
                <span style="flex:1;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ sug.name||'未命名' }}</span>
                <span v-if="sug.alias" style="font-size:9px;color:var(--text-dim);flex-shrink:0;max-width:80px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ sug.alias }}</span>
                <button @click="sug.editing=true" style="background:none;border:1px solid var(--border);border-radius:4px;cursor:pointer;font-size:10px;padding:2px 6px;color:var(--text-muted);flex-shrink:0"><span class="icon-12" v-html="Icons.edit"></span></button>
                <button v-if="!sug.added" @click="addSuggestion(sug)" style="background:var(--primary);color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:10px;padding:3px 10px;flex-shrink:0;white-space:nowrap">+ 添加</button>
                <span v-else style="font-size:10px;color:var(--success);flex-shrink:0;white-space:nowrap;display:inline-flex;align-items:center;gap:3px"><span class="icon-12" v-html="Icons.check"></span> 已添加</span>
              </template>
              <template v-else>
                <input v-model="sug.name" placeholder="名称" style="flex:1;font-size:10px;padding:3px 6px;border:1px solid var(--primary);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
                <input v-model="sug.alias" placeholder="别名" style="width:80px;font-size:10px;padding:3px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
                <button @click="sug.editing=false" style="background:none;border:none;cursor:pointer;font-size:14px;color:var(--primary);flex-shrink:0">✓</button>
              </template>
            </div>
          </div>
        </div>
      </div>
      <!-- 关联关系 -->
      <div v-if="tab==='relations'" style="flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:8px">
        <!-- 说明卡片 -->
        <div style="background:var(--primary-light);border:1px solid var(--primary);border-radius:10px;padding:12px 16px;display:flex;align-items:center;gap:10px;flex-shrink:0">
          <span style="flex-shrink:0"><span class="big-ico" v-html="Icons.bulb"></span></span>
          <div style="flex:1;font-size:11px;line-height:1.6">
            <b style="color:var(--primary)">表关联</b> 告诉 LLM 两张表如何 JOIN。<br>
            问 <b>「每个用户的订单总额」</b> → LLM 自动写出 <code style="background:var(--bg);padding:1px 4px;border-radius:3px;font-size:10px">orders LEFT JOIN users ON orders.user_id = users.id</code>
          </div>
          <span style="font-size:9px;color:var(--text-dim);flex-shrink:0;writing-mode:vertical-rl;letter-spacing:2px">图谱可见</span>
        </div>
        <div style="display:flex;gap:6px;align-items:center;flex-shrink:0">
          <button @click="autoDiscover()" style="padding:6px 12px;border:none;border-radius:6px;background:var(--primary);color:#fff;cursor:pointer;font-size:11px;font-weight:500;display:inline-flex;align-items:center;gap:4px"><span class="icon-12" v-html="Icons.search"></span> 发现外键</button>
          <button @click="resetForm();showForm=true" style="padding:6px 12px;border:1px dashed var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;font-size:11px">+ 手动添加</button>
        </div>
        <!-- 关联卡片列表 -->
        <div v-if="sdata.relations.length" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:6px">
          <div v-for="r in relationItems" :key="r.id" @click="editRelation(r)" style="padding:10px 14px;cursor:pointer;border-radius:8px;font-size:11px;border:1px solid var(--border);background:var(--surface);display:flex;align-items:center;gap:8px;transition:all .1s" :style="{borderColor:editing&&editing.id===r.id?'var(--primary)':'var(--border)'}">
            <span style="font-size:9px;padding:1px 6px;border-radius:6px;background:#eef2ff;color:#4f46e5;flex-shrink:0;font-weight:500" :title="r.from_col">{{ (r.from_col||'').split('.')[0] }}</span>
            <span style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;text-align:right">{{ (r.from_col||'').split('.').slice(1).join('.') }}</span>
            <span style="color:var(--primary);font-size:9px;flex-shrink:0;font-weight:600">{{ r.join_type.replace(' JOIN','') }}</span>
            <span style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1">{{ (r.to_col||'').split('.').slice(1).join('.') }}</span>
            <span style="font-size:9px;padding:1px 6px;border-radius:6px;flex-shrink:0;font-weight:500" class="er-tag" :title="r.to_col">{{ (r.to_col||'').split('.')[0] }}</span>
            <button @click.stop="editRelation(r);del()" style="background:none;border:none;color:var(--text-dim);cursor:pointer;font-size:12px;padding:2px;flex-shrink:0;opacity:0" :style="{opacity:''}">${Icons.trash}</button>
          </div>
        </div>
        <div v-else style="padding:30px;text-align:center;color:var(--text-muted);font-size:12px;border:1px dashed var(--border);border-radius:10px">
          <div style="margin-bottom:8px;opacity:.4"><span class="big-ico" v-html="Icons.link"></span></div>
          <div>还没有表关联，点「发现外键」从数据库读取</div>
          <div style="font-size:10px;color:var(--text-dim);margin-top:4px">读取后，查询跨表问题时 LLM 自动知道怎么 JOIN</div>
        </div>
        <!-- 编辑表单 -->
        <div v-if="showForm" style="background:var(--bg);border:1px solid var(--primary);border-radius:10px;padding:12px;flex-shrink:0">
          <!-- 与 semantic-item-form 标题行同一口径（⛔ 不用 float:right，见那边的注释） -->
          <div style="display:flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:var(--primary);margin-bottom:8px"><span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ editing?'编辑':'添加' }}关联</span><span v-if="editing && revInfo.pending" style="flex-shrink:0;font-size:9px;padding:1px 6px;border-radius:10px;background:var(--warning-bg,#fef3c7);color:var(--warning-text,#92400e);font-weight:400" title="这条关联有一条改动在等审核；表单里显示的是正在生效的旧值">有待审改动</span><span style="margin-left:auto;display:flex;align-items:center;gap:4px;flex-shrink:0"><button v-if="editing" @click.stop="openHistory()" class="sem-rev-btn" :title="revInfo.version ? ('查看改版历史（最新 r'+revInfo.version+'），可回滚到任意一版') : '查看改版历史（这条还没有历史）'"><span class="icon-12" v-html="Icons.history"></span><span v-if="revInfo.version" class="sem-rev-ver">r{{ revInfo.version }}</span></button></span></div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <input v-model="form.from_col" placeholder="来源列: orders.user_id" style="flex:1;min-width:150px;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
            <select v-model="form.join_type" style="width:90px;padding:7px 8px;border:1px solid var(--border);border-radius:6px;font-size:11px;background:var(--surface);color:var(--text);outline:none;flex-shrink:0"><option>LEFT JOIN</option><option>INNER JOIN</option></select>
            <input v-model="form.to_col" placeholder="目标列: users.id" style="flex:1;min-width:150px;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
            <button @click="save" class="btn btn-sm btn-primary" :disabled="!form.from_col" :title="reviewOn ? '本空间开了口径审核：提交后进入待审核，通过前正在用的口径不变' : ''" style="flex-shrink:0">${Icons.save} {{ reviewOn ? '提交审核' : '保存' }}</button>
          </div>
        </div>
      </div>
      <!-- 互斥约束（语义层 ②）。⛔ 判据一律正向枚举（见上方注释里那条检查） -->
      <div v-if="tab==='exclusions'" style="flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:8px">
        <div style="background:var(--primary-light);border:1px solid var(--primary);border-radius:10px;padding:12px 16px;display:flex;align-items:center;gap:10px;flex-shrink:0">
          <span style="flex-shrink:0"><span class="big-ico" v-html="Icons.shield"></span></span>
          <div style="flex:1;font-size:11px;line-height:1.6">
            <b style="color:var(--primary)">互斥</b> 表示同一对象不能同时属于两者（如「流入」与「流出」）。<br>
            当一个问题<b>同时提到两端</b>时，模型会收到一句口径提醒 —— 它<b>不会拒绝回答</b>，只是先确认你要的是哪一个。
          </div>
          <span style="font-size:9px;color:var(--text-dim);flex-shrink:0;writing-mode:vertical-rl;letter-spacing:2px">进了提示词</span>
        </div>
        <!-- 新增：两端各一个下拉 + 一句原因。原因会逐字进提示词，占位文案要写「什么时候会混」 -->
        <div style="background:var(--bg);border:1px solid var(--primary);border-radius:10px;padding:12px;flex-shrink:0;display:flex;flex-direction:column;gap:8px">
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <!-- ⛔ 不用原生 select：系统控件自带灰底 + 弹层高度不可控（用户 2026-11-15 报
                 「术语越来越多」「底部不要灰色」）。自绘 sem-pick + teleport 菜单，
                 菜单最多铺 10 行，其余在菜单内部下滑。 -->
            <button type="button" ref="excATrigger" class="sem-pick" :class="{'is-open': excPick==='a'}" style="flex:1 1 0;min-width:130px" title="一端术语（按分组排列）" @click="toggleExcPicker('a')">{{ excPickLabel('a') }}</button>
            <span style="color:var(--text-dim);font-size:12px;flex-shrink:0">×</span>
            <button type="button" ref="excBTrigger" class="sem-pick" :class="{'is-open': excPick==='b'}" style="flex:1 1 0;min-width:130px" title="另一端术语（按分组排列）" @click="toggleExcPicker('b')">{{ excPickLabel('b') }}</button>
          </div>
          <teleport to="body">
            <div v-if="excPick" ref="excPop" class="sem-menu sem-menu-10" :style="{left:excPos.left+'px',top:excPos.top+'px',width:excPos.width+'px'}" @mousedown.stop>
              <div v-for="t in termOptions" :key="'ex-'+excPick+'-'+t.id" class="sem-menu-item" :class="{'is-on': exc[excPick]===t.id, 'is-disabled': (excPick==='a' ? exc.b : exc.a)===t.id}" :title="(excPick==='a' ? exc.b : exc.a)===t.id ? '另一端已经选了它 —— 不能和自己互斥' : t.name" @click="pickExcTerm(t.id)">
                <span class="sem-menu-tick">✓</span>{{ t.category ? t.category + ' · ' : '' }}{{ t.name }}
              </div>
              <div v-if="!termOptions.length" class="sem-menu-empty">还没有业务术语 —— 先在「业务术语」tab 里建至少两条</div>
            </div>
          </teleport>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <input v-model="exc.reason" maxlength="256" @keydown.enter.prevent="addExclusion" placeholder="一句原因：什么时候两者会被混起来、为什么不能合并（会写进提示词）" style="flex:1;min-width:200px;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:11px;background:var(--surface);color:var(--text);outline:none">
            <button @click="addExclusion" :disabled="excBusy || !exc.a || !exc.b" class="btn btn-sm btn-primary" style="flex-shrink:0">{{ excBusy ? '保存中…' : '添加互斥' }}</button>
          </div>
          <div v-if="excErr" style="font-size:11px;color:var(--danger)">{{ excErr }}</div>
          <div v-if="!termOptions.length" style="font-size:11px;color:var(--text-dim)">还没有业务术语 —— 先在「业务术语」tab 里建至少两条，或者装一个行业语义包。</div>
        </div>
        <!-- 列表：一条一对。⛔ 不改颜色语义：左端用主色、右端用警示色，两端是「对立」不是「主次」 -->
        <div v-if="exclusionItems.length" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:6px">
          <div v-for="x in exclusionItems" :key="x.id" style="padding:10px 12px;border-radius:8px;border:1px solid var(--border);background:var(--surface);display:flex;flex-direction:column;gap:6px">
            <div style="display:flex;align-items:center;gap:6px;font-size:12px;min-width:0">
              <b style="color:var(--primary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ x.a_name || '（术语已删除）' }}</b>
              <span style="color:var(--text-dim);flex-shrink:0">×</span>
              <b style="color:var(--warning-text,#92400e);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ x.b_name || '（术语已删除）' }}</b>
              <span v-if="x.pack_id" style="flex-shrink:0;font-size:9px;padding:1px 6px;border-radius:6px;background:var(--bg);color:var(--text-muted);border:1px solid var(--border)" :title="'随语义包安装，卸载该包时一起移除'">随包{{ x.pack_version ? ' v'+x.pack_version : '' }}</span>
              <button @click.stop="delExclusion(x)" :disabled="excBusy" class="pack-del" :class="{'arm-on':delArm==='exc:'+x.id}" :title="delArm==='exc:'+x.id ? '再点一次确认删除' : '删除这条互斥'" style="margin-left:auto;flex-shrink:0"><span v-if="delArm==='exc:'+x.id" class="arm-txt">确认删除</span><span v-else>✕</span></button>
            </div>
            <div v-if="x.reason" style="font-size:11px;color:var(--text-muted);line-height:1.5">{{ x.reason }}</div>
            <div v-else style="font-size:10px;color:var(--text-dim)">没写原因 —— 提示词里只会说这两者互斥，不会解释为什么</div>
          </div>
        </div>
        <div v-else style="padding:30px;text-align:center;color:var(--text-muted);font-size:12px;border:1px dashed var(--border);border-radius:10px">
          <div style="margin-bottom:8px;opacity:.4"><span class="big-ico" v-html="Icons.shield"></span></div>
          <div>还没有互斥约束</div>
          <div style="font-size:10px;color:var(--text-dim);margin-top:4px">装行业语义包会带一批出厂互斥（如公安的「流入 × 流出」）；也可以在这里手工加</div>
        </div>
      </div>
      <!-- 图谱（语义层 ③）：节点=术语，边=上级/互斥。数据只来自 GET /semantic/graph（悬挂关系已在
           服务端归一），所以这里的图与计数、与 lint 的 error 是同一套判据。 -->
      <!-- 🔴 高度必须写 height:100%，⛔ 不能只写 flex:1：父层（上面那层 v-else）是块级容器，
           flex:1 在这里不生效，结果图只剩 min-height 那么高 —— 表现就是「只占半屏」。 -->
      <div v-if="tab==='graph'" style="height:100%;min-height:0;overflow:hidden;display:flex;flex-direction:column;gap:8px;padding-top:8px">
        <div class="semg-bar" style="flex-shrink:0">
          <input v-model="graph.q" @keydown.enter.prevent="focusTerm" class="semg-search" placeholder="搜术语名 / 别名，回车聚焦" title="回车把图收窄到这个术语附近；点图上的节点同样可以聚焦">
          <button @click="focusTerm" :disabled="!String(graph.q||'').trim()" class="btn btn-sm" style="flex-shrink:0">聚焦</button>
          <span v-if="graph.focus" class="semg-focus" :title="'当前聚焦：' + graph.focus.name">
            <span style="max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ graph.focus.name }}</span>
            <span class="semg-seg" title="展开几跳邻居">
              <button v-for="dpt in [0,1,2,3]" :key="'gd'+dpt" :class="{'is-on': graph.depth===dpt}" @click="setDepth(dpt)">{{ dpt }}</button>
            </span>
            <button class="semg-focus-x" @click="clearFocus" title="取消聚焦，回到全量关系图">✕</button>
          </span>
          <label v-else class="semg-chk" title="默认只画有上级/互斥关系的术语；勾上后连没有关系的术语一起画">
            <input type="checkbox" v-model="graph.includeIsolated" @change="toggleIsolated"> 显示孤立术语
          </label>
          <span v-if="graph.note" class="semg-note">{{ graph.note }}</span>
          <span v-if="graph.data" class="semg-note" style="margin-left:auto;color:var(--text-muted)">{{ graph.data.counts.terms }} 条术语 · {{ graph.data.counts.parent_edges }} 条上级 · {{ graph.data.counts.exclusion_edges }} 条互斥</span>
          <button @click="loadGraph" :disabled="graph.loading" style="border:1px solid var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;padding:3px 10px;font-size:10px;display:inline-flex;align-items:center;gap:3px"><span class="icon-12" v-html="Icons.refresh"></span>刷新</button>
        </div>
        <div style="display:flex;align-items:center;gap:14px;flex-wrap:wrap;font-size:10px;color:var(--text-dim);flex-shrink:0">
          <span style="display:inline-flex;align-items:center;gap:5px"><span style="display:inline-block;width:16px;border-top:1.4px solid #94a3b8"></span>实线箭头 = 上级</span>
          <span style="display:inline-flex;align-items:center;gap:5px"><span style="display:inline-block;width:16px;border-top:1.6px dashed #ef4444"></span>红色虚线 = 互斥</span>
          <span style="display:inline-flex;align-items:center;gap:5px"><span style="display:inline-block;width:10px;height:10px;border-radius:50%;border:2px dashed var(--text-muted);box-sizing:border-box"></span>虚线描边 = 随包术语</span>
        </div>
        <div v-if="graph.loading" class="empty-state" style="flex:1"><span class="spinner"></span> 加载中…</div>
        <div v-else-if="graph.error" style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;font-size:12px;color:var(--danger)">
          <span>{{ graph.error }}</span>
          <button @click="loadGraph" style="border:1px solid var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;padding:3px 12px;font-size:11px">重试</button>
        </div>
        <div v-else-if="!graph.data || !graph.data.nodes.length" style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:6px;border:1px dashed var(--border);border-radius:10px;color:var(--text-muted);font-size:12px">
          <span class="big-ico" style="opacity:.35" v-html="Icons.nodes"></span>
          <div>{{ graph.focus ? '这个术语没有可展开的关系' : (graph.includeIsolated ? '还没有可画的术语' : '还没有术语关系') }}</div>
          <div style="font-size:10px;color:var(--text-dim)">{{ graph.focus ? '取消聚焦回到全量图；或给它设置上级 / 添加互斥' : (sdata.terms.length ? '共 ' + sdata.terms.length + ' 条术语，都还没有上级或互斥 —— 勾上「显示孤立术语」可看全部' : '先在「业务术语」里添加，或装一个行业语义包；互斥与上级会在这里连成线') }}</div>
        </div>
        <div v-else ref="graphEl" style="flex:1;min-height:300px;border:1px solid var(--border);border-radius:10px;background:var(--surface)"></div>
      </div>
      <corpus-panel v-if="tab==='corpus'"></corpus-panel>
    </div>
  </div></div>`,
});

/* Datasource Modal —— 空间级多数据源管理 */
app.component('datasource-modal', {
  props: ['open'], emits: ['close'],
  data() { return { list: [], loading:false, editing:null, showForm:false, testing:false, testResult:null, scopeDs:null, catalogDs:null,
    impacts: {},   // 删除影响面：ds_id → 'loading' | 接口原样 | {error}（null/缺键 = 还没查过）
    form:{ name:'', db_type:'mysql', host:'localhost', port:'3306', user:'', pass:'', db_name:'' } }; },
  methods: {
    openScope(d) { this.scopeDs = d; },
    openCatalog(d) { this.catalogDs = d; },
    async load() {
      this.loading = true;
      try {
        const r = await fetch('/api/v1/admin/datasources');
        const list = await r.json();
        this.list = Array.isArray(list) ? list : [];
        Q.datasources = this.list;
      } catch(e) { Q.toast('加载数据源失败', 'error'); }
      this.loading = false;
    },
    newItem() { this.editing=null; this.form={ name:'', db_type:'mysql', host:'localhost', port:'3306', user:'', pass:'', db_name:'' }; this.testResult=null; this.showForm=true; },
    editItem(d) { this.editing=d.id; this.form={ name:d.name||'', db_type:d.db_type||'mysql', host:d.host||'', port:d.port||'', user:d.user||'', pass:'', db_name:d.db_name||'' }; this.testResult=null; this.showForm=true; },
    cancelEdit() { this.editing=null; this.showForm=false; this.testResult=null; },
    async testConn(dsId) {
      const db = dsId ? { datasource_id: dsId } : { db_type:this.form.db_type, db_host:this.form.host, db_port:this.form.port, db_user:this.form.user, db_pass:this.form.pass, db_name:this.form.db_name };
      this.testing = true; this.testResult = null;
      try {
        const r = await fetch('/api/v1/admin/test-db', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ db }) });
        const d = await r.json();
        this.testResult = d;
        if (d.ok) {
          const names = d.list_mode === 'databases' ? (d.databases||[]) : (d.tables||[]);
          const label = d.list_mode === 'databases' ? '个数据库' : '张表';
          Q.toast('连接成功，发现 ' + names.length + ' ' + label + (names.length && d.list_mode === 'databases' ? '：' + names.join('、') : ''), 'success');
        } else { Q.toast(d.error || '连接失败', 'error'); }
      } catch(e) { this.testResult = { ok:false, error:e.message }; Q.toast('连接失败', 'error'); }
      this.testing = false;
    },
    async save() {
      if (!this.form.name.trim()) return Q.toast('请填写数据源名称', 'error');
      const body = JSON.stringify({ name:this.form.name, db_type:this.form.db_type, host:this.form.host, port:this.form.port, user:this.form.user, pass:this.form.pass, db_name:this.form.db_name });
      try {
        const r = this.editing
          ? await fetch('/api/v1/admin/datasources/' + this.editing, { method:'PUT', headers:{'Content-Type':'application/json'}, body })
          : await fetch('/api/v1/admin/datasources', { method:'POST', headers:{'Content-Type':'application/json'}, body });
        if (!r.ok) {
          let detail = 'HTTP ' + r.status;
          try { const j = await r.json(); if (j && j.detail) detail = j.detail; } catch(_) {}
          return Q.toast('保存失败: ' + detail, 'error');
        }
        Q.toast('已保存', 'success');
        await this.load();
        this.cancelEdit();
      } catch(e) { Q.toast('保存失败: '+e.message, 'error'); }
    },
    /* 两击删除（原为原生 confirm）。**用的是 app.mixin 那份单武装键**（键 'ds:'+id），不是逐条目
       自己一套武装状态：单一实现更不容易分叉，「点别的行=武装转移」也自动成立。
       「当前连接将断开」这句后果搬进了按钮的 :title。 */
    async del(d) {
      // 第一击：武装 + 立刻查血缘影响面 —— 「下游还有多少」必须在第二击**之前**看见
      if (!this.armDelete('ds:' + d.id)) { this.loadImpact(d.id); return; }
      try {
        await fetch('/api/v1/admin/datasources/' + d.id, { method:'DELETE' });
        Q.toast('已删除', 'success');
        if (Q.opts.datasourceId === d.id) await Q.switchDatasource('');
        await this.load();
      } catch(e) { Q.toast('删除失败', 'error'); }
    },
    /* 🔴 删除数据源前的影响面：血缘 v1 唯一的「决策点」。
       ⛔ 查询失败不能拦删除（图本来就是作业声明的，可能压根没有），但必须如实说"没查成"；
       🔴 空结果 ⛔ 不渲染成「无影响」—— 只能说明"没有已登记的血缘"。 */
    async loadImpact(dsId) {
      this.impacts = { ...this.impacts, [dsId]: 'loading' };
      try {
        const r = await fetch('/api/v1/admin/catalog/impact');
        let j = {};
        try { j = await r.json(); } catch(_) {}
        this.impacts = { ...this.impacts, [dsId]: r.ok ? j : { error: (j && j.detail) || ('HTTP ' + r.status) } };
      } catch(e) {
        this.impacts = { ...this.impacts, [dsId]: { error: e.message } };
      }
    },
    impactNote(d) {
      const im = this.impacts[d.id];
      if (!im || im === 'loading') return '正在查血缘影响…';
      if (im.error) return '影响面查询失败（不阻断删除）：' + im.error;
      const x = (im.by_datasource || {})[d.id];
      if (!x || (!x.out_edges && !x.in_edges)) return '没有已登记的血缘（≠ 无人使用）';
      const bits = [];
      if (x.out_edges) bits.push('下游 ' + x.out_edges + ' 条边');
      if (x.in_edges) bits.push('写入 ' + x.in_edges + ' 条边');
      let s = bits.join(' · ');
      if (x.tasks) s += '，涉及 ' + x.tasks + ' 个作业';
      if (x.stale) s += '（含失效 ' + x.stale + '）';
      return s;
    },
  },
  mounted() { this.load(); },
  watch: { open(v) { if (v) this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="max-width:880px;max-height:80vh">
    <h2><span class="h2-ico" v-html="Icons.database"></span> 数据源管理 <span style="font-weight:normal;font-size:12px;color:var(--text-dim)">（空间级：当前空间可接入多个数据库，查询控件可切换目标库）</span> <button class="modal-close" @click="$emit('close')">✕</button></h2>
    <div style="padding:6px 0 10px;border-bottom:1px solid var(--border)"><button class="btn btn-sm btn-primary" @click="newItem"><span v-html="Icons.plus"></span> 新增数据源</button></div>
    <div style="flex:1;overflow-y:auto;padding:10px 0">
      <div v-if="showForm" class="set-card" style="border-color:var(--primary);margin-top:10px">
        <div class="set-card-title"><span v-html="Icons.plus"></span> {{ editing ? '编辑数据源' : '新增数据源' }}</div>
        <div class="set-grid cols-3">
          <div class="set-field"><label>名称</label><input v-model="form.name" placeholder="如：PG 测试库"></div>
          <div class="set-field"><label>类型</label><select v-model="form.db_type"><option value="mysql">MySQL</option><option value="postgresql">PostgreSQL</option><option value="sqlite">SQLite</option><option value="oracle">Oracle</option><option value="mssql">MSSQL（需装 pyodbc）</option></select></div>
          <div class="set-field"><label>主机</label><input v-model="form.host" placeholder="SQLite 忽略"></div>
          <div class="set-field"><label>端口</label><input v-model="form.port" placeholder="3306"></div>
          <div class="set-field"><label>用户名</label><input v-model="form.user"></div>
          <div class="set-field"><label>密码</label><input v-model="form.pass" :type="form.db_type==='sqlite'?'text':'password'"></div>
          <div class="set-field" style="grid-column:span 3"><label>{{ form.db_type==='sqlite'?'文件路径':'数据库名' }}</label><input v-model="form.db_name" :placeholder="form.db_type==='sqlite'?'/path/to/db.sqlite':'留空 = 整台服务器，连接后选库'"></div>
        </div>
        <div class="set-toolbar" style="border-top:none;padding:0;margin-top:12px">
          <button class="btn btn-sm btn-primary" @click="save"><span v-html="Icons.save"></span> 保存</button>
          <button class="btn btn-sm" @click="testConn()" :disabled="testing"><span v-html="testing?Icons.radar:Icons.test"></span> {{ testing ? '测试中...' : '测试连接' }}</button>
          <button class="btn btn-sm btn-ghost" @click="cancelEdit">取消</button>
          <span v-if="testResult && testResult.ok" class="set-msg ok" style="margin:0">✅ 连接成功，发现 {{ (testResult.list_mode==='databases' ? (testResult.databases||[]).length : (testResult.tables||[]).length) }} {{ testResult.list_mode==='databases' ? '个数据库' : '张表' }}{{ testResult.list_mode==='databases' && (testResult.databases||[]).length ? '：' + (testResult.databases||[]).join('、') : '' }}</span>
          <span v-else-if="testResult && testResult.error" class="set-msg err" style="margin:0">❌ {{ testResult.error }}</span>
        </div>
      </div>
      <div v-if="!list.length && !loading" class="empty-state">暂无数据源，点击「新增数据源」接入</div>
      <div v-for="d in list" :key="d.id" style="display:flex;align-items:center;gap:10px;padding:8px 10px;border:1px solid var(--border);border-radius:8px;margin-bottom:6px;background:var(--surface)">
        <span v-html="Icons.database" style="color:var(--primary);flex-shrink:0"></span>
        <div style="flex:1;min-width:0">
          <div style="font-weight:600;font-size:13px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">{{ d.name }} <span style="font-size:10px;color:var(--text-dim);border:1px solid var(--border);border-radius:4px;padding:0 4px">{{ d.db_type }}</span><span v-if="Q.opts.datasourceId===d.id" style="font-size:10px;color:#059669;border:1px solid #059669;border-radius:4px;padding:0 4px">当前使用</span><span v-if="d.table_scope && Object.keys(d.table_scope).length" style="font-size:10px;color:var(--primary);border:1px solid var(--primary);border-radius:4px;padding:0 4px" title="已配置业务表白名单">业务表已配置</span><!-- P1-3 心跳：后端每 15 分钟探活一次；没有 health 键 = 还没跑过第一轮，⛔ 不显示成「正常」 --><span v-if="d.health" style="font-size:10px;border:1px solid;border-radius:4px;padding:0 4px;flex-shrink:0" :style="{color: d.health.ok ? '#059669' : '#dc2626', borderColor: d.health.ok ? '#059669' : '#dc2626'}" :title="d.health.ok ? ('最近检测 ' + d.health.checked_at + '（' + d.health.latency_ms + ' ms）') : ('最近检测 ' + d.health.checked_at + '：' + (d.health.error || '连接失败'))">{{ d.health.ok ? '连接正常' : '连接失败' }}</span></div>
          <div style="color:var(--text-dim);font-size:11px">{{ d.db_type==='sqlite' ? d.db_name : ((d.host||'') + (d.port?(':'+d.port):'') + '/' + (d.db_name ? d.db_name : '整台服务器·连接后选库')) }}</div>
        </div>
        <button class="btn btn-sm" @click="testConn(d.id)" :disabled="testing" title="用存储的凭据测试连接">{{ testing ? '…' : '测试' }}</button>
        <button class="btn btn-sm" @click="openScope(d)" title="勾选参与问答的业务表">表范围</button>
        <button class="btn btn-sm" @click="openCatalog(d)" title="查看表/列结构与仓内引用（只读）">目录</button>
        <button class="btn btn-sm" @click="editItem(d)">编辑</button>
        <button class="btn btn-sm" :class="{'arm-on':delArm==='ds:'+d.id}" style="color:#dc2626;border-color:#dc2626" @click="del(d)" :title="delArm==='ds:'+d.id ? '再点一次确认删除' : '删除数据源（当前连接将断开）'"><span v-if="delArm==='ds:'+d.id" class="arm-txt">确认删除</span><template v-else>删除</template></button>
        <!-- 武装态才显示血缘影响面：这是「这个库能不能删」当场该看的那个数 -->
        <span v-if="delArm==='ds:'+d.id" class="arm-impact" :title="'来源：已登记的任务级血缘（作业自己声明的），不含从 SQL 推断的链路'">{{ impactNote(d) }}</span>
      </div>
    </div>
    <ds-scope-modal v-if="scopeDs" :open="true" :ds="scopeDs" @close="scopeDs=null" @saved="scopeDs=null;load()"></ds-scope-modal>
    <ds-catalog-modal v-if="catalogDs" :open="true" :ds="catalogDs" @close="catalogDs=null"></ds-catalog-modal>
  </div></div>`,
});

/* 业务表白名单 Modal（数据源可勾选参与问答的表） */
app.component('ds-scope-modal', {
  props: ['open', 'ds'], emits: ['close', 'saved'],
  data() { return { dbName:'', dbList:[], tables:[], checked:{}, loading:false, saving:false, search:'', hasScope:false }; },
  computed: {
    filteredTables() { const q=this.search.toLowerCase(); if(!q)return this.tables; return this.tables.filter(t=>t.name.toLowerCase().includes(q)); },
    selectedCount() { return this.tables.filter(t=>this.checked[t.name]).length; },
  },
  methods: {
    async load() {
      if (!this.ds) return;
      this.loading = true; this.search='';
      try {
        // 实例级数据源（db_name 空）：先列出库，选中后加载表
        if (!this.ds.db_name) {
          const r = await fetch('/api/v1/admin/datasources/' + this.ds.id + '/databases');
          const d = await r.json();
          this.dbList = Array.isArray(d.databases) ? d.databases.filter(Boolean) : [];
          this.dbName = this.dbList.length ? this.dbList[0] : '';
        } else {
          this.dbList = [];
          this.dbName = this.ds.db_name;
        }
        if (this.dbName) await this.loadScope();
        else this.tables = [];
      } catch(e) { this.tables = []; }
      this.loading = false;
    },
    async loadScope() {
      if (!this.dbName) return;
      // 表清单：ignore_scope=1 拿全部表（已配置范围时也能看到被排除的表，便于重新勾选）
      const r = await fetch('/api/v1/schema?datasource_id=' + this.ds.id + '&db_name=' + encodeURIComponent(this.dbName) + '&ignore_scope=1');
      const d = await r.json();
      this.tables = (d.tables || []).map(t => ({ name: t.name, cols: (t.columns||[]).length }));
      // 已配置范围
      let scope = null;
      try {
        const s = await fetch('/api/v1/admin/datasources/' + this.ds.id + '/table-scope?db_name=' + encodeURIComponent(this.dbName));
        const sj = await s.json();
        if (sj && sj.limited) scope = sj.tables || [];
      } catch(_) {}
      this.hasScope = scope !== null;
      this.checked = {};
      this.tables.forEach(t => { this.checked[t.name] = scope === null ? true : scope.includes(t.name); });
    },
    toggleAll() {
      const all = this.tables.length > 0 && this.tables.every(t => this.checked[t.name]);
      this.tables.forEach(t => { this.checked[t.name] = !all; });
    },
    clearAll() { this.tables.forEach(t => { this.checked[t.name] = false; }); },
    async save() {
      if (!this.dbName) return Q.toast('请先选择库', 'error');
      this.saving = true;
      try {
        const all = this.tables.length > 0 && this.tables.every(t => this.checked[t.name]);
        const selected = this.tables.filter(t => this.checked[t.name]).map(t => t.name);
        const r = await fetch('/api/v1/admin/datasources/' + this.ds.id + '/table-scope', {
          method:'PUT', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ db_name: this.dbName, tables: all ? [] : selected }),
        });
        if (!r.ok) {
          let detail = 'HTTP ' + r.status;
          try { const j = await r.json(); if (j && j.detail) detail = j.detail; } catch(_) {}
          return Q.toast('保存失败: ' + detail, 'error');
        }
        Q.toast(all ? '已恢复全部表参与问答' : '业务表已保存', 'success');
        this.$emit('saved');
      } catch(e) { Q.toast('保存失败: '+e.message, 'error'); }
      this.saving = false;
    },
  },
  mounted() { this.load(); },
  watch: { open(v) { if (v) this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="max-width:720px;height:78vh">
    <h2><span class="h2-ico" v-html="Icons.filter"></span> 业务表白名单 <span style="font-weight:normal;font-size:12px;color:var(--text-dim)">{{ ds.name }}</span> <button class="modal-close" @click="$emit('close')">✕</button></h2>
    <div style="padding:6px 0 10px;border-bottom:1px solid var(--border);display:flex;gap:8px;align-items:center;flex-wrap:wrap;flex-shrink:0">
      <label v-if="!ds.db_name" style="font-size:12px;color:var(--text-muted);display:flex;align-items:center;gap:6px">库
        <select v-model="dbName" @change="loadScope" style="padding:6px 8px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
          <option v-for="db in dbList" :key="db" :value="db">{{ db }}</option>
        </select>
      </label>
      <span v-else style="font-size:12px;color:var(--text-muted)">库：<strong>{{ ds.db_name }}</strong></span>
      <input v-model="search" placeholder="搜索表名..." style="flex:1;min-width:140px;font-size:12px;padding:6px 10px;border:1px solid var(--border);border-radius:6px;outline:none;background:var(--bg);color:var(--text)">
      <button class="btn btn-sm" @click="toggleAll" :disabled="!tables.length">全选</button>
      <button class="btn btn-sm" @click="clearAll" :disabled="!tables.length">清空</button>
    </div>
    <div style="font-size:11px;color:var(--text-muted);padding:8px 2px;flex-shrink:0;line-height:1.5"><span v-html="Icons.info"></span> 不勾选 = 全部表参与问答；勾选后仅这些表参与 schema 检索与 SQL 生成。</div>
    <div v-if="loading" style="text-align:center;padding:40px"><span class="spinner"></span></div>
    <div v-else-if="!dbName" style="text-align:center;padding:40px;color:var(--text-dim)">未发现可用的库</div>
    <div v-else style="flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:4px">
      <div v-for="t in filteredTables" :key="t.name" style="display:flex;align-items:center;gap:8px;padding:7px 10px;border:1px solid var(--border);border-radius:8px;background:var(--surface);flex-shrink:0">
        <input type="checkbox" v-model="checked[t.name]" :id="'sc_'+t.name" style="accent-color:var(--primary);width:15px;height:15px;flex-shrink:0">
        <label :for="'sc_'+t.name" style="flex:1;font-size:12px;color:var(--text);cursor:pointer;display:flex;align-items:center;gap:6px;min-width:0;overflow:hidden">{{ t.name }} <span style="font-size:10px;color:var(--text-dim);flex-shrink:0">{{ t.cols }} 列</span></label>
      </div>
      <div v-if="!filteredTables.length" style="text-align:center;padding:30px;color:var(--text-dim)">该库无表 / 无匹配</div>
    </div>
    <div style="padding:10px 0 0;border-top:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;flex-shrink:0">
      <span style="font-size:11px" :style="{color:hasScope?'var(--primary)':'var(--text-dim)'}">{{ hasScope ? '已勾选 ' + selectedCount + '/' + tables.length + ' 张业务表' : '全部 ' + tables.length + ' 张表参与问答' }}</span>
      <div style="display:flex;gap:8px">
        <button class="btn btn-sm" @click="$emit('close')">取消</button>
        <button class="btn btn-sm btn-primary" @click="save" :disabled="saving || loading">{{ saving ? '保存中...' : '保存' }}</button>
      </div>
    </div>
  </div></div>`,
});

/* 数据地图 Modal（P1b）—— 表/列结构 + 仓内引用，只读。
   口径见 docs/archive/data-governance-product-design.md §7：
   - 引用失败显示「—」（后端给 null），⛔ 不显示 0；
   - 表范围白名单之外的表后端就不返回，这里⛔ 不做「显示全部」开关。 */
app.component('ds-catalog-modal', {
  props: ['open', 'ds'], emits: ['close'],
  data() { return { dbName:'', dbList:[], tables:[], refs:{}, selected:'', search:'',
    loading:false, error:'', cachedAt:'', elapsedMs:0, truncated:false, totalTables:0,
    /* 刷新时的表/列增删（O-10#5）。null = 没刷新 / 没有基线 / 没有变化 ——
       三种情况界面上都是「不显示这一块」，但只有第二种是「没法比」，别在文案里混。 */
    schemaChanges:null,
    scopeLimited:false, scopeSize:null,
    // 字段标注（P0-4）：editing = 正在编辑的**列名**（所属表取 cur）；空串 = 收起
    editing:'', annSaving:false, annError:'',
    annForm:{ description:'', enumText:'', min:'', max:'', role:'' },
    /* 角色（O-9）。⛔ 用按钮不用 <select>：原生下拉弹层在带 overflow 的弹层里会被裁掉
       （本仓已知问题），且这五个值一眼可见比展开再选少一次点击。⛔ 顺序别按字母排 ——
       「自动」必须第一个，它才是默认态。
       `desc` 是**选中后显示在下面那句**（「度量」「标识」这种词普通人看不懂）；
       `title` 是悬停提示（按钮上的字太短，鼠标停一下也该能读到）。 */
    annRoleOptions:[
      {v:'', label:'自动',
       desc:'按列的实际情况自动判断：主键 / 外键算「标识」，数字算「度量」，日期时间算「时间」，其余算「维度」。只有你亲手标过的列才会写进提示词。',
       title:'自动判断，不额外写进提示词'},
      {v:'measure', label:'度量',
       desc:'可以求和、求平均的数字列（金额、数量、次数）。模型被允许对它做 SUM / AVG。',
       title:'可求和的数字列'},
      {v:'dimension', label:'维度',
       desc:'用来分类、分组的列（状态、类型、名称）。它对一组数据求和没有意义，模型会被拦住。',
       title:'用来分组的列，不可求和'},
      {v:'time', label:'时间',
       desc:'日期或时间列（下单时间、统计日期）。比大小、取最新有意义，求和没有意义，模型会被拦住。',
       title:'日期时间列，不可求和'},
      {v:'key', label:'标识',
       desc:'主键、外键、各类编号（订单号、客户号）。它唯一标识一行，求和的结果没有业务含义，模型会被拦住。',
       title:'编号 / 主外键，不可求和'},
    ],
    annImportMsg:'', annLint:null,
    // 列级权限（批 1-6 批 B）：acl = 整份策略；aclRoles = 当前编辑列的勾选（未配置 = 全角色）
    acl:null, aclLoaded:false, aclError:'', aclMsg:'', aclEditError:'', aclSaving:false,
    aclOverview:false, aclRoles:[], aclImportMsg:'', aclDeleteArm:'', aclArmTimer:null,
    // 资产台账（批 1）：assetEditing = 正在编辑当前表的登记信息
    assetEditing:false, assetSaving:false, assetError:'', assetMsg:'',
    assetForm:{ owner:'', description:'', tags:'', status:'active' },
    // 任务级血缘（批 1-2）：linDir 空串 = 收起
    linDir:'', linLoading:false, linError:'', linGraph:null }; },
  computed: {
    filtered() {
      const q = (this.search || '').toLowerCase();
      if (!q) return this.tables;
      return this.tables.filter(t => (t.name||'').toLowerCase().includes(q) || (t.comment||'').toLowerCase().includes(q));
    },
    cur() { return this.tables.find(t => t.name === this.selected) || null; },
    /* 🔴 `null` = 台账里没有这一行（本次未写入/未登记）；⛔ 别把它说成「读取失败」，
       那是整批都失败的情形（此时每张表都是 null，界面会由「同步资产」给出重试入口）。 */
    curAsset() { return (this.cur && this.cur.asset) || null; },
    /* 🔴 必须是 computed（methods 在模板里是函数 ⇒ 恒真）。失效链路要如实标出来 */
    linHasStale() {
      const g = this.linGraph;
      return !!(g && (g.edges || []).some(e => e.status === 'stale'));
    },
    curRefs() { return (this.cur && this.refs[this.cur.name]) || {}; },
    annEnumCount() { return this.parseEnumText().length; },
    /* 当前选中角色的那句白话说明（O-9）。⛔ 别写死一句静态提示：五个词里「度量 / 标识」
       外行看不懂，点了哪个就必须解释哪个。 */
    annRoleDesc() {
      const r = this.annRoleOptions.find(o => o.v === this.annForm.role);
      return (r && r.desc) || this.annRoleOptions[0].desc;
    },
    /* 正在编辑的那一列（清除按钮要判它，⛔ 不是判 `cur` 这张表 —— 表上没有 annotation 键） */
    editCol() {
      return ((this.cur && this.cur.columns) || []).find(c => c.name === this.editing) || null;
    },
    /* ---- 列级权限（批 1-6 批 B）---- */
    aclAllRoles() { return (this.acl && this.acl.available_roles) || []; },
    aclBypassRoles() { return (this.acl && this.acl.admin_bypass_roles) || []; },
    /* 旁路被关掉 = 管理员也被裁剪。⛔ 别把「没有旁路」读成「读不到配置」（后者 acl 为 null） */
    aclAdminRestricted() {
      return !!(this.acl && Array.isArray(this.acl.admin_bypass_roles)
        && this.acl.admin_bypass_roles.length === 0);
    },
    /* 当前库：`load()` 之前 `dbName` 还是空的，单库数据源要回落到 `ds.db_name` */
    aclDb() { return this.dbName || (this.ds && this.ds.db_name) || ''; },
    aclBrokenReason() {
      return (this.acl && this.acl.broken) ? (this.acl.broken_reason || '配置不可用') : '';
    },
    aclStatus() {
      if (!this.acl) return this.aclLoaded ? '未知' : '读取中…';
      if (this.acl.broken) return '配置损坏';
      return this.acl.enabled
        ? ('已启用 · ' + ((this.acl.rules || []).length) + ' 条规则')
        : '已停用 · 全部角色可见';
    },
    /* 状态药丸：颜色承担「正常 / 停用 / 坏了」三态，文字仍由 aclStatus 给（⛔ 别只靠颜色） */
    aclStatusStyle() {
      if (!this.acl || this.acl.broken) return { color: '#dc2626', borderColor: '#dc2626', background: 'rgba(220,38,38,.08)' };
      if (this.acl.enabled) return { color: '#059669', borderColor: '#059669', background: 'rgba(5,150,105,.08)' };
      return { color: 'var(--text-dim)', borderColor: 'var(--border)', background: 'transparent' };
    },
    /* 工具栏入口：把「有 N 条规则」写在按钮上 —— 否则这条功能点过一次就再也想不起来 */
    aclEntryLabel() {
      if (!this.aclLoaded) return '列权限';
      const n = (this.acl && this.acl.rules || []).length;
      return '列权限' + (n ? (' · ' + n) : '') + (this.acl && this.acl.broken ? ' ⚠' : '');
    },
    /* 角色按钮：标出旁路角色（它们始终可见，勾不勾都不影响） */
    aclRoleChips() {
      const bypass = new Set(this.aclBypassRoles);
      return this.aclAllRoles.map(r => ({ ...r, bypass: bypass.has(r.id) }));
    },
    /* 编辑面板的实时结论（勾选之后立刻能看到「谁看不见这一列」） */
    aclEditSummary() {
      const all = this.aclAllRoles.map(r => r.id);
      const chosen = all.filter(id => this.aclRoles.includes(id));
      if (!all.length) return '角色清单未加载';
      if (chosen.length === all.length) return '全部角色可见（未限制）';
      if (!chosen.length) return '没有任何角色可见（谁会看不到？所有人）—— 这种状态无法保存';
      const names = this.aclAllRoles.filter(r => chosen.includes(r.id)).map(r => r.name);
      return '仅 ' + names.join('、') + ' 可见；其余角色看不到这一列';
    },
    /* 总览按「数据源 → 库 → 表 → 列」稳定排序（⛔ 不依赖 JSON 里的顺序） */
    aclRulesView() {
      const key = r => [r.datasource || '', r.db || '', r.table || '', r.column || ''].join('\u0000');
      return ((this.acl && this.acl.rules) || []).slice().sort((a, b) => key(a).localeCompare(key(b)));
    },
    /* 规则是否作用于「当前数据源 + 当前库」：空 = 平台级/全库（与后端 apply 同口径） */
    aclScopedRules() {
      if (!this.cur || !this.editing) return [];
      const ds = (this.ds && this.ds.id) || '', db = this.aclDb;
      return ((this.acl && this.acl.rules) || []).filter(r =>
        r.table === this.cur.name && r.column === this.editing &&
        (r.datasource || '') === ds && (r.db || '') === db);
    },
    /* 更宽的规则（平台级 / 全库）也管这一列，但⛔ 不归这个编辑器管 —— 只提示，不吞改 */
    aclBroaderCount() {
      if (!this.cur || !this.editing || !this.acl) return 0;
      return ((this.acl.rules) || []).filter(r =>
        r.table === this.cur.name && r.column === this.editing &&
        this.aclRuleApplies(r) && !this.aclRuleIsScoped(r)).length;
    },
    refRows() {
      const r = this.curRefs;
      return [['metrics','指标'], ['terms','术语'], ['relations','关联'], ['favorites','收藏'], ['fewshot','语料']]
        .map(([key, label]) => {
          const total = r[key + '_total'];
          return { key, label, total: (total === null || total === undefined) ? '—' : total, names: r[key] || [] };
        });
    },
  },
  methods: {
    async load(refresh) {
      if (!this.ds) return;
      this.loading = true; this.error = '';
      try {
        if (!this.ds.db_name) {
          // 实例级数据源：先出库下拉（与「表范围」同一份接口）
          if (!this.dbList.length) {
            const r0 = await fetch('/api/v1/admin/datasources/' + this.ds.id + '/databases');
            const d0 = await r0.json();
            this.dbList = Array.isArray(d0.databases) ? d0.databases.filter(Boolean) : [];
          }
          if (!this.dbName) this.dbName = this.dbList.length ? this.dbList[0] : '';
        } else {
          this.dbList = []; this.dbName = this.ds.db_name;
        }
        if (!this.dbName) { this.error = '该数据源没有可用的库'; this.tables = []; this.loading = false; return; }
        const url = '/api/v1/admin/datasources/' + this.ds.id + '/catalog?db_name=' +
          encodeURIComponent(this.dbName) + (refresh ? '&refresh=1' : '');
        const r = await fetch(url);
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) {
          // 🔴 连不上/超时要显示失败，⛔ 不是一张空表（空表会被读成「这个库没有表」）
          this.error = (d && d.detail) || ('HTTP ' + r.status);
          this.tables = []; this.refs = {};
        } else {
          this.tables = d.tables || [];
          this.refs = d.refs || {};
          this.cachedAt = d.cached_at || '';
          this.elapsedMs = d.elapsed_ms || 0;
          // 只有「刷新」这一趟才有基线可比；普通打开不带这个字段
          this.schemaChanges = refresh ? (d.schema_changes || null) : null;
          this.truncated = !!d.truncated;
          this.totalTables = d.total_tables || 0;
          this.scopeLimited = !!d.scope_limited;
          this.scopeSize = d.scope_size;
          if (!this.selected || !this.tables.some(t => t.name === this.selected)) {
            this.selected = this.tables.length ? this.tables[0].name : '';
          }
        }
      } catch(e) {
        this.error = '请求失败：' + e.message;
        this.tables = []; this.refs = {};
      }
      this.loading = false;
    },
    fmtNum(n) { return (n === null || n === undefined) ? '—' : n; },
    levelLabel(lv) {
      if (lv === null || lv === undefined) return '—';
      return ({ public:'公开', internal:'内部', sensitive:'敏感', core:'核心' })[lv] || '未分级';
    },

    /* ---- 字段标注（P0-4）--------------------------------------------- */

    /* ⚠️ 三态：`undefined` = 老接口没这个字段；`null` = 后端**读取失败**（未知）；
       `{}` = 没标注。前两者都显示「—（读取失败）」，⛔ 别把读取失败说成「没标注」。 */
    annOf(c) { return (c && c.annotation) || {}; },
    hasAnn(c) {
      const a = this.annOf(c);
      // ⚠️ role 也算「有标注」—— 否则只标了角色的列在列表里显示成「没标注」，
      // 而且「清除标注」按钮会消失（那列就再也清不掉了）。
      return !!(a.description || (a.enum_values || []).length
                || (a.range && (a.range.min || a.range.max)) || a.role);
    },
    annSummary(c) {
      if (!c) return '—';
      if (c.annotation === null || c.annotation === undefined) return '—（读取失败）';
      const a = c.annotation, bits = [];
      if (a.role) bits.push('角色 ' + (({ measure:'度量', dimension:'维度', time:'时间', key:'标识' })[a.role] || a.role));
      if (a.description) bits.push(a.description);
      if ((a.enum_values || []).length) bits.push('取值 ' + a.enum_values.length + ' 个');
      if (a.range && (a.range.min || a.range.max)) {
        bits.push('范围 ' + (a.range.min || '—') + ' ~ ' + (a.range.max || '—'));
      }
      return bits.length ? bits.join('；') : '—';
    },
    /* 换表必须收起编辑器：`editing` 只存列名，跟着换表会指到另一张表的同名列上 */
    pickTable(name) {
      this.selected = name; this.editing = ''; this.annError = '';
      this.assetEditing = false; this.assetError = '';
      // 血缘图属于「上一张表」⇒ 换表必须收起，⛔ 别让新表显示旧图
      this.linDir = ''; this.linGraph = null; this.linError = '';
    },

    /* ---- 资产台账（批 1）--------------------------------------------- */

    assetStatusLabel(s) {
      return ({ active:'在用', deprecated:'停用', missing:'未发现' })[s] || (s || '—');
    },
    openAsset() {
      const a = this.curAsset;
      if (!a) return;
      this.assetEditing = true; this.assetError = '';
      this.assetForm = { owner: a.owner || '', description: a.description || '',
                         tags: a.tags || '', status: a.status || 'active' };
    },
    cancelAsset() { this.assetEditing = false; this.assetError = ''; },
    async saveAsset() {
      const a = this.curAsset;
      if (!a || this.assetSaving) return;
      this.assetSaving = true; this.assetError = '';
      try {
        const r = await fetch('/api/v1/admin/catalog/assets/' + a.id, {
          method: 'PUT', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify(this.assetForm),
        });
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) { this.assetError = (d && d.detail) || ('HTTP ' + r.status); return; }
        // 就地刷新当前行：重拉整个目录要去连数据库内省，改一行不该有那个代价
        if (this.cur) this.cur.asset = d;
        this.assetEditing = false;
        this.assetMsg = '已保存登记信息：' + (this.cur ? this.cur.name : '');
      } catch(e) {
        this.assetError = '请求失败：' + e.message;
      } finally {
        this.assetSaving = false;
      }
    },
    /* ---- 任务级血缘（批 1-2）----------------------------------------- */

    /* 引用短名：`asset:` 去掉前缀保留「数据源:库.表」；crawl/file 直说是什么 */
    linShort(ref) {
      if (!ref) return '';
      if (ref.startsWith('crawl:')) return '采集源 ' + ref.slice(6);
      if (ref.startsWith('file:')) return '文件 ' + ref.slice(5);
      if (ref.startsWith('asset:')) return ref.slice(6) || ref;
      return ref;
    },
    async toggleLineage(dir) {
      if (this.linDir === dir) { this.linDir = ''; this.linGraph = null; this.linError = ''; return; }
      const a = this.curAsset;
      if (!a) return;
      this.linDir = dir; this.linLoading = true; this.linError = ''; this.linGraph = null;
      try {
        const r = await fetch('/api/v1/admin/catalog/assets/' + a.id +
          '/lineage?direction=' + dir + '&depth=3');
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) { this.linError = (d && d.detail) || ('HTTP ' + r.status); return; }
        this.linGraph = d;
      } catch(e) {
        this.linError = '请求失败：' + e.message;
      } finally {
        this.linLoading = false;
      }
    },
    /* 把状态改「停用」时自动展开下游：复用同一块血缘面板，⛔ 不另建一套（面板在编辑区上方） */
    onAssetStatusChange() {
      if (this.assetForm.status === 'deprecated' && this.linDir !== 'down') this.toggleLineage('down');
    },
    /* 🔴 图的 `truncated` 必须如实说出来 —— 截断过的图看起来和完整的图一模一样 */
    linNodes() {
      const g = this.linGraph;
      if (!g) return [];
      return (g.nodes || []).filter(n => n.ref !== g.root);
    },

    /* 全量同步：会按真实表清单标 missing（🔴 只在这个入口做，目录页永远不标） */
    async syncAssets() {
      if (this.assetSaving) return;
      this.assetSaving = true; this.assetMsg = ''; this.assetError = '';
      try {
        const r = await fetch('/api/v1/admin/catalog/sync', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ datasource_id: this.ds.id }),
        });
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) { this.assetError = (d && d.detail) || ('HTTP ' + r.status); return; }
        const rows = d.results || [];
        const failed = rows.filter(x => !x.ok);
        const missing = rows.reduce((n, x) => n + (x.missing || 0), 0);
        const created = rows.reduce((n, x) => n + (x.created || 0), 0);
        if (failed.length) {
          // 失败要如实说是哪个库、什么错，⛔ 别汇总成「部分失败」
          this.assetError = '同步失败：' + failed.map(x => (x.db_name || '—') + ' — ' + x.error).join('；');
        }
        const skipped = d.skipped || [];
        this.assetMsg = '同步完成：新增 ' + created + '，标为未发现 ' + missing
          + (skipped.length ? '，跳过 ' + skipped.length + ' 个需先选库的数据源' : '');
        await this.load(false);      // 台账行变了 ⇒ 重取（走缓存，不重新内省）
      } catch(e) {
        this.assetError = '请求失败：' + e.message;
      } finally {
        this.assetSaving = false;
      }
    },
    openAnn(c) {
      const a = this.annOf(c);
      this.editing = c.name;
      this.annError = '';
      this.aclEditError = ''; this.aclMsg = '';
      this.aclRoles = [];
      // 没读到就再读一次：失败后用户点「编辑」是最自然的**重试入口**（⛔ 别让他只能关弹层重开）
      if (!this.aclLoaded) this.loadAcl();
      this.initAclRoles();
      this.annForm = {
        description: a.description || '',
        enumText: (a.enum_values || []).join('\n'),
        min: (a.range && a.range.min) || '',
        max: (a.range && a.range.max) || '',
        role: a.role || '',
      };
    },
    cancelAnn() {
      this.editing = ''; this.annError = '';
      this.aclEditError = ''; this.aclMsg = '';
    },
    /* FastAPI 的 422 `detail` 是**数组**，直接插值到模板里会渲染成一坨 JSON（用户看不懂）。
       这里把每项压成「字段：原因」。⛔ 别为了好看把 detail 整个丢掉 —— 它是唯一线索。 */
    annDetailText(d) {
      const det = d && d.detail;
      if (Array.isArray(det)) {
        const bits = det.map(x => {
          const loc = (x && Array.isArray(x.loc)) ? x.loc.filter(s => s !== 'body').join('.') : '';
          return (loc ? loc + '：' : '') + ((x && x.msg) || '请求无效');
        });
        return '参数校验失败（' + (bits.join('；') || '未知字段') + '）';
      }
      return det || '';
    },
    /* 输入格式：换行 / 逗号 / 中文逗号 / 顿号都算分隔（用户粘表格列是常态） */
    parseEnumText() {
      return String(this.annForm.enumText || '')
        .split(/[\n\r,，、]/).map(s => s.trim()).filter(Boolean);
    },
    /* 导出 CSV（Excel 可编辑，再导入即往返）。文件名 ASCII —— 中文名在部分浏览器/代理下乱码 */
    async exportAnnotations() {
      try {
        const r = await fetch('/api/v1/column-annotations/export');
        if (!r.ok) { this.annImportMsg = '导出失败：HTTP ' + r.status; return; }
        const blob = await r.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = 'column_annotations.csv'; a.click();
        setTimeout(() => URL.revokeObjectURL(url), 0);
      } catch(e) { this.annImportMsg = '导出失败：' + e.message; }
    },
    pickImportFile() { if (this.$refs.annFile) this.$refs.annFile.click(); },
    async onImportFile(ev) {
      const f = ev.target.files && ev.target.files[0];
      ev.target.value = '';   // 清空：同一个文件选第二次也要触发 change
      if (!f) return;
      this.annSaving = true; this.annImportMsg = '';
      try {
        const text = await f.text();
        const r = await fetch('/api/v1/column-annotations/import', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ csv: text }),
        });
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) {
          this.annImportMsg = '导入失败：' + ((d && d.detail) || ('HTTP ' + r.status));
        } else {
          const errs = (d.parse_errors || []).length + (d.errors || []).length;
          this.annImportMsg = '导入完成：新增 ' + d.added + ' · 更新 ' + d.updated +
            ' · 清除 ' + d.cleared + ' · 跳过 ' + d.skipped + (errs ? (' · 有 ' + errs + ' 行出错') : '');
          await this.load(false);   // 走连接器缓存，不会重新内省
        }
      } catch(e) { this.annImportMsg = '导入失败：' + e.message; }
      this.annSaving = false;
    },
    /* 标注体检：只报告，⛔ 不阻断保存（与指标体检同一纪律） */
    async runAnnLint() {
      try {
        const r = await fetch('/api/v1/column-annotations/lint');
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) {
          this.annLint = { total: 0, items: [], error: (d && d.detail) || ('HTTP ' + r.status) };
          return;
        }
        // `scan` = 这次扫了哪些库、哪些没扫到。🔴 `tables === 0` 时「没有发现问题」是假话
        this.annLint = { total: d.total || 0, items: (d.items || []).slice(0, 20), error: '',
                         scan: d.scan || null };
      } catch(e) { this.annLint = { total: 0, items: [], error: e.message, scan: null }; }
    },
    /* `clear=true` ⇒ 三个字段全空 ⇒ 后端**删除**该列标注（⛔ 留一条空记录） */
    async saveAnn(clear) {
      if (!this.cur || !this.editing) return;
      const body = { table: this.cur.name, column: this.editing };
      if (clear) {
        body.description = ''; body.enum_values = []; body.range = {}; body.role = '';
      } else {
        const enums = this.parseEnumText();
        if (enums.length > 500) {
          this.annError = '枚举值最多 500 个（现在是 ' + enums.length + ' 个）';
          return;
        }
        body.description = this.annForm.description;
        body.enum_values = enums;
        // ⚠️ 值域只作提示：字符串原样发，前端**不做**数值校验（后端也不做）
        body.range = { min: this.annForm.min, max: this.annForm.max };
        // 角色（O-9）：空串 = 「自动」——由表结构推断，⛔ 别发 null
        body.role = this.annForm.role;
      }
      this.annSaving = true; this.annError = '';
      try {
        const r = await fetch('/api/v1/column-annotations', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) {
          // 失败提示归**这里**（fetch 自己一字不弹），⛔ 静默关掉编辑器会被读成「保存成功」
          this.annError = this.annDetailText(d) || ('HTTP ' + r.status);
          this.annSaving = false;
          return;
        }
        // 就地更新那一列：reload(false) 会再打一次目录接口，且这段摘要是从响应用的
        const col = (this.cur.columns || []).find(x => x.name === this.editing);
        if (col) col.annotation = d.annotation || {};
        this.editing = '';
      } catch(e) {
        this.annError = '保存失败：' + e.message;
      }
      this.annSaving = false;
    },

    /* ---- 列级权限（批 1-6 批 B）--------------------------------------- */

    aclRoleName(id) {
      const r = this.aclAllRoles.find(x => x.id === id);
      return r ? r.name : id;
    },
    aclRuleRolesText(rule) {
      const names = (rule.allow_roles || []).map(x => this.aclRoleName(x));
      return names.length ? names.join('、') : '（谁都不给）';
    },
    /* 角色按钮的选中态：⛔ 不用背景色混色（深色主题下会糊），选中 = 主色边框 + 主色字 + 加粗 + ✓ 前缀 */
    aclChipStyle(r) {
      if (!this.aclRoles.includes(r.id)) {
        return { borderColor: 'var(--border)', color: 'var(--text-dim)', fontWeight: '400', opacity: r.bypass ? '.75' : '1' };
      }
      return { borderColor: 'var(--primary)', color: 'var(--primary)', fontWeight: '600' };
    },
    /* 规则是否**精确**落在「当前数据源 + 当前库」这一层（只有这一层归编辑器管） */
    aclRuleIsScoped(r) {
      return (r.datasource || '') === ((this.ds && this.ds.id) || '')
          && (r.db || '') === this.aclDb;
    },
    /* 规则是否**作用于**当前上下文（空 = 平台级/全库；已知且不同 = 不作用） */
    aclRuleApplies(r) {
      const ds = (this.ds && this.ds.id) || '', db = this.aclDb;
      if (r.datasource && r.datasource !== ds) return false;
      if (r.db && r.db !== db) return false;
      return true;
    },
    /* 列明细表里「可见角色」那一格：未配置/已停用 = 全部（灰），受限 = 角色名（琥珀） */
    aclColSummary(name) {
      if (!this.aclLoaded || !this.acl) return '—';
      if (this.acl.broken) return '—';
      if (!this.acl.enabled) return '全部';
      const all = this.aclAllRoles.map(r => r.id);
      const granted = new Set();
      // 按当前表 + 这一列收集所有**作用于当前上下文**的规则
      (this.acl.rules || []).forEach(r => {
        if (!this.cur || r.table !== this.cur.name || r.column !== name) return;
        if (!this.aclRuleApplies(r)) return;
        (r.allow_roles || []).forEach(x => granted.add(x));
      });
      if (!granted.size) return '全部';
      if (all.length && all.every(id => granted.has(id))) return '全部';
      return this.aclAllRoles.filter(r => granted.has(r.id)).map(r => r.name).join('、')
        || '（谁都不给）';
    },
    /* 列明细里那一格的颜色：受限 = 琥珀（与「采集落地表」同一档），其余走弱化色 */
    aclColStyle(name) {
      const s = this.aclColSummary(name);
      return (s === '—' || s === '全部') ? { color: 'var(--text-dim)' } : { color: '#d97706', fontWeight: '600' };
    },
    aclColTitle(name) {
      const summary = this.aclColSummary(name);
      if (summary === '—') return this.aclError ? ('列权限读取失败：' + this.aclError) : '列权限配置损坏';
      if (summary === '全部') return '全部角色可见（未配置列级限制）';
      return '可见：' + summary + ' · 管理员旁路角色不受限';
    },
    async loadAcl() {
      // 挂载与「编辑」两个入口都可能触发，⛔ 别让一次点击打两次请求（_ 前缀 = 非响应式，模板不用）
      if (this._aclLoading) return;
      this._aclLoading = true;
      try {
        const r = await fetch('/api/v1/column-acl');
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) {
          // 403（没有 masking_config）也走这里 —— 如实显示，⛔ 别静默当成「没有规则」
          this.acl = null; this.aclLoaded = false;
          this.aclError = (d && d.detail) || ('HTTP ' + r.status);
          return;
        }
        this.acl = d; this.aclLoaded = true; this.aclError = '';
        // 策略读得比「打开编辑器」晚 ⇒ 补一次勾选状态（否则勾选框会停在空数组上）
        if (this.editing) this.initAclRoles();
      } catch(e) {
        this.aclLoaded = false;
        this.aclError = e.message;
      } finally {
        this._aclLoading = false;
      }
    },
    openAclOverview() {
      this.aclOverview = !this.aclOverview;
      this.aclImportMsg = ''; this.aclEditError = '';
      if (this.aclOverview && !this.aclLoaded) this.loadAcl();
    },
    /* 未配置（本层没有规则）= 全角色可见；有规则 = 取并集 */
    initAclRoles() {
      const all = this.aclAllRoles.map(r => r.id);
      const scoped = this.aclScopedRules;
      if (!scoped.length) { this.aclRoles = all.slice(); return; }
      const granted = new Set();
      scoped.forEach(r => (r.allow_roles || []).forEach(x => granted.add(x)));
      this.aclRoles = all.filter(id => granted.has(id));
    },
    toggleAclRole(id) {
      const i = this.aclRoles.indexOf(id);
      if (i >= 0) this.aclRoles.splice(i, 1);
      else this.aclRoles.push(id);
    },
    newAclRuleId() {
      const slug = [this.ds && this.ds.id, this.aclDb, this.cur && this.cur.name, this.editing]
        .map(x => String(x == null ? '' : x).replace(/[^\w-]/g, '_')).join('_');
      return 'col_' + slug + '_' + Date.now().toString(36);
    },
    async _putAcl(rules, enabled, okMsg, bypassRoles) {
      this.aclSaving = true; this.aclEditError = ''; this.aclMsg = '';
      try {
        const body = { enabled: !!enabled, rules };
        // 🔴 旁路角色必须原样带回去：不传 = 后端回落默认值，自定义配置会被悄悄改掉。
        //    显式传 `[]`（「管理员也受约束」开关）优先于读当前值。
        if (bypassRoles !== undefined) body.admin_bypass_roles = bypassRoles;
        else if (this.acl && Array.isArray(this.acl.admin_bypass_roles)) {
          body.admin_bypass_roles = this.acl.admin_bypass_roles;
        }
        const r = await fetch('/api/v1/column-acl', {
          method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        let d = {};
        try { d = await r.json(); } catch(_) {}
        if (!r.ok) {
          // 失败提示归**调用点**（fetch 自己一字不弹）
          this.aclEditError = (d && d.detail) || ('HTTP ' + r.status);
          return false;
        }
        this.acl = d; this.aclLoaded = true;
        const warns = d.warnings || [];
        this.aclMsg = okMsg + (warns.length ? ' · ' + warns.length + ' 条提示：' + warns.join('；') : '');
        if (this.editing) this.initAclRoles();
        return true;
      } catch(e) {
        this.aclEditError = '保存失败：' + e.message;
        return false;
      } finally {
        this.aclSaving = false;
      }
    },
    async saveAclColumn() {
      if (!this.aclLoaded || !this.cur || !this.editing) return;
      const all = this.aclAllRoles.map(r => r.id);
      const chosen = all.filter(id => this.aclRoles.includes(id));
      if (!chosen.length) {
        this.aclEditError = '至少勾一个角色（全不勾 = 这一列对所有人都不可见，管理接口会拒绝）';
        return;
      }
      const scoped = new Set(this.aclScopedRules.map(r => r.id));
      const rest = (this.acl.rules || []).filter(r => !scoped.has(r.id));
      let rules = rest;
      if (chosen.length !== all.length) {
        // 全部勾选 = 「未配置」⇒ 删掉本层规则，⛔ 不留一条「全角色」的空转规则
        rules = rest.concat([{
          id: this.aclScopedRules.length ? this.aclScopedRules[0].id : this.newAclRuleId(),
          datasource: (this.ds && this.ds.id) || '',
          db: this.aclDb,
          table: this.cur.name, column: this.editing,
          allow_roles: chosen, note: '',
        }]);
      }
      // 被取消勾选、但属于旁路的角色：保存成功也**不会**对它生效 —— 必须点名说清，
      // 否则用户会以为「保存了却没用」（实况：管理员看不到任何变化）。
      const bypassExcluded = this.aclRoleChips
        .filter(r => r.bypass && !chosen.includes(r.id)).map(r => r.name);
      const tip = (chosen.length !== all.length && bypassExcluded.length)
        ? ('；但 ' + bypassExcluded.join('、') + ' 是旁路角色，仍能看到这一列 —— 需先关闭管理员旁路')
        : '';
      const ok = await this._putAcl(rules, !!(this.acl && this.acl.enabled),
        (chosen.length === all.length
          ? '已清除这一列的列权限（恢复全角色可见）'
          : '已保存：未勾选的角色将看不到这一列') + tip);
      if (ok) this.aclRoles = chosen;
    },
    /* 「恢复全角色可见」= 删掉本层规则（⛔ 不是留一条全角色的空转规则） */
    async restoreAclColumn() {
      if (!this.aclLoaded || !this.acl || !this.aclScopedRules.length) return;
      const scoped = new Set(this.aclScopedRules.map(r => r.id));
      const rules = (this.acl.rules || []).filter(r => !scoped.has(r.id));
      const ok = await this._putAcl(rules, !!this.acl.enabled,
        '已恢复：全部角色可见这一列');
      if (ok) this.aclRoles = this.aclAllRoles.map(r => r.id);
    },
    async toggleAclEnabled() {
      if (!this.aclLoaded || !this.acl) return;
      const next = !this.acl.enabled;
      await this._putAcl(this.acl.rules || [], next,
        next ? '已启用列级权限' : '已停用列级权限（所有角色恢复全列）');
    },
    /* 「管理员角色也受列权限约束」：勾上 = `admin_bypass_roles: []`（管理员也被裁剪）；
       取消 = 恢复出厂旁路名单。⚠️ 关掉旁路后配错会把管理员自己也挡住列，
       但管理接口本身不经过裁列 ⇒ 仍能改回来，不是死路。 */
    async toggleAclBypass() {
      if (!this.aclLoaded || !this.acl) return;
      const restrict = !this.aclAdminRestricted;
      const defaults = (this.acl && this.acl.default_bypass_roles) || null;
      if (!restrict && !defaults) {
        // 后端没下发默认名单 ⇒ 不知道恢复成谁，⛔ 别用写死名单糊过去（两处各写一份必然漂）
        this.aclEditError = '服务端没有返回默认旁路角色清单（后端可能未重启）';
        return;
      }
      await this._putAcl(this.acl.rules || [], !!this.acl.enabled,
        restrict ? '已关闭管理员旁路：管理员角色也会被裁剪'
                 : '已恢复管理员旁路：管理员角色始终可见全部列',
        restrict ? [] : defaults);
    },
    /* 🔴 删除会让那一列对更多角色可见（安全相关）⇒ 两击确认，3 秒后自动收枪。
       与对话删除同一条纪律；这里用内联样式，⛔ 不受任何 :hover 规则吃掉。 */
    /* 规则的稳定身份（两击确认的键）。⛔ 不用数组下标：排序一变就会误判成「已经点过一次」 */
    aclRuleKey(rule) {
      return rule.id || [rule.datasource || '', rule.db || '', rule.table || '', rule.column || ''].join('|');
    },
    async armAclDelete(rule) {
      const key = this.aclRuleKey(rule);
      if (this.aclDeleteArm === key) {
        this.aclDeleteArm = '';
        if (this.aclArmTimer) { clearTimeout(this.aclArmTimer); this.aclArmTimer = null; }
        if (!this.aclLoaded || !this.acl) return;
        const rules = (this.acl.rules || []).filter(r => r !== rule);
        await this._putAcl(rules, !!this.acl.enabled, '已删除规则');
        return;
      }
      this.aclDeleteArm = key;
      if (this.aclArmTimer) clearTimeout(this.aclArmTimer);
      this.aclArmTimer = setTimeout(() => {
        this.aclDeleteArm = ''; this.aclArmTimer = null;
      }, 3000);
    },
    /* 导出纯前端生成 —— 与字段标注不同，规则只有一份小 JSON，没必要服务端往返 */
    exportAcl() {
      const payload = {
        version: 1,
        enabled: !!(this.acl && this.acl.enabled),
        admin_bypass_roles: (this.acl && this.acl.admin_bypass_roles) || [],
        rules: (this.acl && this.acl.rules) || [],
      };
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = 'column_acl.json'; a.click();   // 文件名保持 ASCII
      setTimeout(() => URL.revokeObjectURL(url), 0);
    },
    pickAclFile() { if (this.$refs.aclFile) this.$refs.aclFile.click(); },
    async onAclImport(ev) {
      const f = ev.target.files && ev.target.files[0];
      ev.target.value = '';   // 同一个文件选第二次也要触发 change
      if (!f) return;
      this.aclImportMsg = ''; this.aclEditError = '';
      let data;
      try {
        data = JSON.parse(await f.text());
      } catch(e) {
        this.aclImportMsg = '导入失败：文件不是合法 JSON（' + e.message + '）';
        return;
      }
      if (!data || typeof data !== 'object' || !Array.isArray(data.rules)) {
        this.aclImportMsg = '导入失败：文件必须是 {enabled, rules} 形状，且 rules 是数组';
        return;
      }
      if (Array.isArray(data.admin_bypass_roles)) {
        this.acl = Object.assign({}, this.acl, { admin_bypass_roles: data.admin_bypass_roles });
      }
      const ok = await this._putAcl(data.rules, data.enabled !== false,
        '已导入 ' + data.rules.length + ' 条规则');
      // 失败只留一行：把 _putAcl 写进 aclEditError 的原因搬到「导入失败」里，⛔ 别同一句话渲染两遍
      if (!ok) { this.aclImportMsg = '导入失败：' + (this.aclEditError || '未知原因'); this.aclEditError = ''; }
    },
  },
  mounted() {
    this.load();
    // 🔴 本组件是 v-if 按需挂载 + 父级写死 :open="true" ⇒ open 的 watch **首次不触发**，
    //    不在这里补一次，列权限会永远停在「读取中」（aclLoaded 恒 false）。
    if (this.open) this.loadAcl();
  },
  unmounted() { if (this.aclArmTimer) clearTimeout(this.aclArmTimer); },
  watch: { open(v) { if (v) { this.search = ''; this.selected = ''; this.dbName = ''; this.dbList = [];
    this.editing = ''; this.annError = '';
    // 列权限策略是全局的（不随库变），每次打开都重读：别的管理员可能刚改过
    this.aclOverview = false; this.aclRoles = []; this.aclEditError = ''; this.aclMsg = '';
    this.aclImportMsg = ''; this.loadAcl();
    this.load(); } } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="width:96vw;max-width:1440px;height:90vh;max-height:90vh">
    <h2><span class="h2-ico" v-html="Icons.table"></span> 数据地图 <span style="font-weight:normal;font-size:12px;color:var(--text-dim)">{{ ds.name }}<template v-if="dbName"> · {{ dbName }}</template></span> <button class="modal-close" @click="$emit('close')">✕</button></h2>
    <div style="padding:6px 0 10px;border-bottom:1px solid var(--border);display:flex;gap:8px;align-items:center;flex-wrap:wrap;flex-shrink:0">
      <label v-if="!ds.db_name" style="font-size:12px;color:var(--text-muted);display:flex;align-items:center;gap:6px">库
        <select v-model="dbName" @change="load(false)" style="padding:6px 8px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
          <option v-for="db in dbList" :key="db" :value="db">{{ db }}</option>
        </select>
      </label>
      <input v-model="search" placeholder="搜索表名/注释…" style="flex:1;min-width:150px;font-size:12px;padding:6px 10px;border:1px solid var(--border);border-radius:6px;outline:none;background:var(--bg);color:var(--text)">
      <span v-if="cachedAt" style="font-size:11px;color:var(--text-dim)">最后内省：{{ cachedAt }}</span>
      <button class="btn btn-sm" @click="load(true)" :disabled="loading" title="绕过连接器缓存重新内省（表多时较慢）"><span v-html="Icons.refresh"></span> 刷新</button>
      <button class="btn btn-sm" @click="exportAnnotations()" title="导出全部字段标注为 CSV（可用 Excel 编辑后原样导回）"><span v-html="Icons.download"></span> 导出标注</button>
      <button class="btn btn-sm" :disabled="annSaving" @click="pickImportFile()" title="导入 CSV，表头：table,column,description,enum_values,range_min,range_max"><span v-html="Icons.upload"></span> 导入标注</button>
      <button class="btn btn-sm" @click="runAnnLint()" title="只报告，不阻断保存">标注体检</button>
      <!-- 入口本身带状态：有规则显示条数，配置损坏显示 ⚠ 并转成红色（⛔ 不是只在总览里才知道） -->
      <button class="btn btn-sm" @click="openAclOverview()"
        :style="aclOverview ? {borderColor:'var(--primary)',color:'var(--primary)'} : (acl && acl.broken ? {borderColor:'#dc2626',color:'#dc2626'} : {})"
        title="列级权限：按角色裁剪列（被裁的列会消失，不是值脱敏）">{{ aclEntryLabel }}</button>
      <button class="btn btn-sm" @click="syncAssets()" :disabled="assetSaving || loading" title="把该数据源的真实表清单并进资产台账（消失的表标为「未发现」，⛔ 不删行）"><span v-html="Icons.refresh"></span> 同步资产</button>
      <input ref="annFile" type="file" accept=".csv,text/csv" style="display:none" @change="onImportFile">
    </div>
    <div v-if="annImportMsg" style="margin:8px 0 0;padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text-muted);font-size:11px;flex-shrink:0">{{ annImportMsg }}</div>
    <!-- 刷新后的表/列增删（O-10#5）。只在「刷新且有变化」时出现；页内提示，⛔ 不用 toast -->
    <div v-if="schemaChanges" style="margin:8px 0 0;padding:8px 10px;border:1px solid #d97706;border-radius:6px;background:rgba(217,119,6,.08);font-size:11px;flex-shrink:0;display:flex;align-items:flex-start;gap:8px">
      <span style="flex:1;color:var(--text)">
        <strong>表结构有变化</strong>（本次刷新与上次内省相比）：
        <template v-if="schemaChanges.added_tables.length">新增表 {{ schemaChanges.added_tables.join('、') }}；</template>
        <template v-if="schemaChanges.removed_tables.length">消失的表 {{ schemaChanges.removed_tables.join('、') }}；</template>
        <template v-for="(cols, t) in schemaChanges.added_columns" :key="'a'+t"><span>{{ t }} 新增字段 {{ cols.join('、') }}；</span></template>
        <template v-for="(cols, t) in schemaChanges.removed_columns" :key="'r'+t"><span>{{ t }} 少了字段 {{ cols.join('、') }}；</span></template>
        <span style="color:var(--text-dim)">语义层与字段标注里引用这些表/字段的地方会显示在「体检」里。</span>
      </span>
      <button class="modal-close" @click="schemaChanges=null" title="收起">✕</button>
    </div>
    <!-- 资产台账：页内提示（⛔ 不用 toast）。失败与成功分开呈现，失败常驻到下次操作 -->
    <div v-if="(assetMsg || assetError) && !assetEditing" style="margin:8px 0 0;padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--surface);font-size:11px;flex-shrink:0;display:flex;align-items:center;gap:8px">
      <span style="flex:1" :style="assetError ? {color:'#dc2626'} : {color:'var(--text-muted)'}">{{ assetError || assetMsg }}</span>
      <button class="modal-close" @click="assetError=''; assetMsg=''" title="收起">✕</button>
    </div>
    <div v-if="annLint" style="margin:8px 0 0;padding:8px 10px;border:1px solid var(--border);border-radius:6px;background:var(--surface);font-size:11px;flex-shrink:0">
      <div style="display:flex;align-items:center;gap:8px">
        <span :style="annLint.error ? {color:'#dc2626'} : (annLint.total ? {color:'#d97706'} : {color:'var(--text-muted)'})">
          {{ annLint.error ? ('标注体检失败：' + annLint.error) : (annLint.total ? ('标注体检：' + annLint.total + ' 条提示') : '标注体检：没有发现问题') }}
        </span>
        <span style="color:var(--text-dim);flex:1">只报告，不影响保存</span>
        <button class="modal-close" @click="annLint=null" title="收起">✕</button>
      </div>
      <!-- 🔴 扫描范围必须露出来：0 张表和「扫过了没问题」长得一样 -->
      <div v-if="annLint.scan && (!annLint.scan.tables || annLint.scan.failures.length)" style="margin-top:4px;color:#b45309">
        扫描范围：共 {{ annLint.scan.tables }} 张表<template v-if="annLint.scan.failures.length">；{{ annLint.scan.failures.length }} 个数据源没扫到（{{ annLint.scan.failures.map(f => f.datasource + '：' + f.reason).join('；') }}）—— 那部分不算「没问题」</template><template v-else>；悬挂引用一条都没查成（扫描结果为空）</template>
      </div>
      <div v-for="(it,i) in annLint.items" :key="i" style="margin-top:4px;color:var(--text-muted)">{{ it.table }}{{ it.column ? '.' + it.column : '' }} — {{ it.message }}</div>
    </div>
    <!-- 列级权限（批 1-6）：规则总览。🔴 这里配的是**列可见性**（列消失），不是值脱敏 -->
    <div v-if="aclOverview" style="margin:8px 0 0;padding:12px 14px;border:1px solid var(--border);border-radius:8px;background:var(--surface);font-size:11px;flex-shrink:0;max-height:34vh;overflow-y:auto">
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
        <span style="font-weight:600;color:var(--text);font-size:12px">列级权限</span>
        <span style="border:1px solid;border-radius:10px;padding:1px 8px;font-size:10px" :style="aclStatusStyle">{{ aclStatus }}</span>
        <span style="color:var(--text-dim);flex:1;min-width:160px">裁剪发生在提示词之前：被裁的列不进 schema、也写不进 SQL，查询结果里同样没有它</span>
        <button class="btn btn-sm" :disabled="aclSaving || !aclLoaded"
          :title="acl && acl.enabled ? '停用后所有角色都能看到全部列（规则保留，可随时重新启用）' : '启用后按规则裁剪列；未配置规则的列仍然全角色可见'"
          @click="toggleAclEnabled()">{{ acl && acl.enabled ? '停用' : '启用' }}</button>
        <button class="btn btn-sm" :disabled="!aclLoaded" @click="exportAcl()">导出</button>
        <button class="btn btn-sm" :disabled="aclSaving || !aclLoaded" @click="pickAclFile()">导入</button>
        <button class="modal-close" @click="aclOverview=false" title="收起">✕</button>
        <input ref="aclFile" type="file" accept=".json,application/json" style="display:none" @change="onAclImport">
      </div>
      <!-- 三条口径说明单独一行：概念区分比操作按钮更容易被误解 -->
      <div style="margin-top:6px;display:flex;gap:14px;flex-wrap:wrap;align-items:center;color:var(--text-dim)">
        <span>列消失 ≠ 值脱敏：脱敏改的是值，这里改的是「这一列存不存在」</span>
        <span>未配置的列 = 全部角色可见</span>
        <span v-if="aclBypassRoles.length">旁路角色（{{ aclBypassRoles.map(aclRoleName).join('、') }}）始终可见</span>
        <!-- 默认是关的（出厂旁路 = 超级管理员/管理员）：勾上后管理员也会被裁，配错也不会锁死（管理接口不裁列） -->
        <label style="display:flex;align-items:center;gap:4px;cursor:pointer;color:var(--text-muted)" title="默认关闭：管理员角色始终可见全部列（它们本来就能改策略）。勾上后管理员也会被规则裁剪；管理接口本身不受裁剪，仍可改回来">
          <input type="checkbox" :checked="aclAdminRestricted" :disabled="aclSaving || !aclLoaded" @change="toggleAclBypass()"> 管理员角色也受列权限约束
        </label>
      </div>
      <div v-if="aclBrokenReason" style="margin-top:8px;padding:6px 10px;border:1px solid #dc2626;border-radius:6px;background:rgba(220,38,38,.06);color:#dc2626">
        ⚠️ 配置文件损坏：{{ aclBrokenReason }}。保存任意一次修改即可覆盖修复（修改会整份覆盖写）。
      </div>
      <div v-if="aclError" style="margin-top:8px;padding:6px 10px;border:1px solid #dc2626;border-radius:6px;background:rgba(220,38,38,.06);color:#dc2626">读取失败：{{ aclError }}</div>
      <div v-if="aclEditError" style="margin-top:8px;padding:6px 10px;border:1px solid #dc2626;border-radius:6px;background:rgba(220,38,38,.06);color:#dc2626">❌ {{ aclEditError }}</div>
      <div v-if="aclImportMsg" style="margin-top:8px;padding:6px 10px;border:1px solid #dc2626;border-radius:6px;background:rgba(220,38,38,.06);color:#dc2626">{{ aclImportMsg }}</div>
      <div v-if="aclMsg" style="margin-top:8px;padding:6px 10px;border:1px solid #059669;border-radius:6px;background:rgba(5,150,105,.08);color:#059669">{{ aclMsg }}</div>
      <div v-if="!aclLoaded && !aclError" style="margin-top:8px;color:var(--text-dim)">读取中…</div>
      <!-- ⚠️ 这里刻意不用 table 元素：整个弹层里第一个结束 table 标签必须是列明细表，
           否则「编辑器贴在列行下面」那条结构判据会被这张总览表带偏（静默判错）。
           🔴 注释里也绝不写反引号 —— 模板是 JS 模板串，一个反引号就直接截断整个文件 -->
      <div v-if="aclLoaded && aclRulesView.length" style="margin-top:10px;display:flex;flex-direction:column;gap:2px">
        <div style="display:flex;gap:8px;color:var(--text-muted);font-size:10px;padding:0 4px">
          <span style="width:120px;flex-shrink:0">数据源</span>
          <span style="width:80px;flex-shrink:0">库</span>
          <span style="width:120px;flex-shrink:0">表</span>
          <span style="width:110px;flex-shrink:0">列</span>
          <span style="flex:1;min-width:100px">可见角色</span>
          <span style="width:64px;flex-shrink:0;text-align:right">操作</span>
        </div>
        <div v-for="r in aclRulesView" :key="aclRuleKey(r)" style="display:flex;gap:8px;align-items:center;padding:4px;border-top:1px solid var(--border);color:var(--text-muted)">
          <span style="width:120px;flex-shrink:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="r.datasource || '全部数据源'">{{ r.datasource || '全部数据源' }}</span>
          <span style="width:80px;flex-shrink:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="r.db || '全部库'">{{ r.db || '全部库' }}</span>
          <span style="width:120px;flex-shrink:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text)" :title="r.table">{{ r.table }}</span>
          <span style="width:110px;flex-shrink:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text)" :title="r.column">{{ r.column }}</span>
          <span style="flex:1;min-width:100px;word-break:break-all" :style="(r.allow_roles || []).length ? {} : {color:'#d97706'}">{{ aclRuleRolesText(r) }}</span>
          <button v-if="aclDeleteArm === aclRuleKey(r)" class="btn btn-sm" style="width:64px;flex-shrink:0;border-color:#dc2626;background:rgba(220,38,38,.08);color:#dc2626" :disabled="aclSaving" @click.stop="armAclDelete(r)" title="再点一次即删除（3 秒后自动取消）">确认删除</button>
          <button v-else class="btn btn-sm" style="width:64px;flex-shrink:0" :disabled="aclSaving" @click.stop="armAclDelete(r)" title="删除后这一列会对更多角色可见；需要点两次确认">删除</button>
        </div>
      </div>
      <div v-else-if="aclLoaded" style="margin-top:10px;padding:10px 12px;border:1px dashed var(--border);border-radius:6px;color:var(--text-dim)">
        还没有规则 —— 在右侧列表明细里点某一列的「编辑」，为它设置可见角色。未配置的列对所有角色可见。
      </div>
      <div v-if="aclLoaded" style="margin-top:8px;color:var(--text-dim)">同一列被多条规则命中时，可见角色取并集（不是覆盖）：一条平台级 / 全库规则放开的角色，任何更窄的规则都收不回来。收紧要改那条宽规则本身。</div>
    </div>
    <div v-if="error" style="margin:10px 0;padding:10px 12px;border:1px solid #dc2626;border-radius:8px;background:rgba(220,38,38,.06);color:#dc2626;font-size:12px;display:flex;align-items:center;gap:10px;flex-shrink:0">
      <span style="flex:1">❌ {{ error }}</span>
      <button class="btn btn-sm" @click="load(true)">重试</button>
    </div>
    <div v-if="loading" style="text-align:center;padding:40px"><span class="spinner"></span></div>
    <div v-else-if="!error" style="flex:1;min-height:0;display:flex;gap:12px;padding-top:10px">
      <div style="width:270px;flex-shrink:0;overflow-y:auto;display:flex;flex-direction:column;gap:4px">
        <div v-for="t in filtered" :key="t.name" @click="pickTable(t.name)" style="cursor:pointer;padding:7px 10px;border:1px solid var(--border);border-radius:8px;background:var(--surface);flex-shrink:0" :style="selected===t.name ? {borderColor:'var(--primary)',background:'var(--bg)'} : {}">
          <div style="font-size:12px;color:var(--text);display:flex;align-items:center;gap:6px;flex-wrap:wrap">
            <span style="font-weight:600;word-break:break-all">{{ t.name }}</span>
            <span style="font-size:10px;color:var(--text-dim);border:1px solid var(--border);border-radius:4px;padding:0 4px">{{ t.column_count }} 列</span>
            <span v-if="t.is_view" style="font-size:10px;color:var(--primary);border:1px solid var(--primary);border-radius:4px;padding:0 4px">视图</span>
            <span v-if="t.is_crawl_landing" style="font-size:10px;color:#d97706;border:1px solid #d97706;border-radius:4px;padding:0 4px">采集落地表</span>
          </div>
          <div v-if="t.comment" style="font-size:11px;color:var(--text-dim);margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ t.comment }}</div>
        </div>
        <div v-if="!filtered.length" style="text-align:center;padding:24px 8px;color:var(--text-dim);font-size:12px">
          {{ search ? '无匹配的表' : (scopeLimited ? '表范围白名单内没有表' : '该库没有表') }}
        </div>
      </div>
      <div style="flex:1;min-width:0;overflow-y:auto;border:1px solid var(--border);border-radius:8px;padding:12px 14px;background:var(--surface)">
        <template v-if="cur">
          <div style="font-size:14px;font-weight:600;color:var(--text);word-break:break-all;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            {{ cur.qualified_name || cur.name }}
            <span v-if="cur.is_view" style="font-size:10px;color:var(--primary);border:1px solid var(--primary);border-radius:4px;padding:0 4px;font-weight:normal">视图</span>
            <span v-if="cur.is_crawl_landing" style="font-size:10px;color:#d97706;border:1px solid #d97706;border-radius:4px;padding:0 4px;font-weight:normal">采集落地表</span>
          </div>
          <div v-if="cur.comment" style="font-size:12px;color:var(--text-muted);margin-top:4px">{{ cur.comment }}</div>
          <div style="font-size:11px;color:var(--text-dim);margin-top:4px">{{ cur.column_count }} 列</div>

          <!-- 资产台账（批 1）：责任人/描述只在台账里维护，⛔ 内省不会覆盖它们 -->
          <div style="margin-top:10px;padding:8px 10px;border:1px solid var(--border);border-radius:8px;background:var(--bg);font-size:11px">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
              <span style="font-weight:600;color:var(--text-muted)">资产登记</span>
              <template v-if="curAsset">
                <span style="color:var(--text-dim)">状态 <strong style="color:var(--text)">{{ assetStatusLabel(curAsset.status) }}</strong></span>
                <span style="color:var(--text-dim)">责任人 <strong style="color:var(--text)">{{ curAsset.owner || '—' }}</strong></span>
                <span v-if="curAsset.last_seen_at" style="color:var(--text-dim)">最近发现 {{ curAsset.last_seen_at }}</span>
                <button v-if="!assetEditing" class="btn btn-sm" style="margin-left:auto" @click="openAsset()" title="维护责任人 / 描述 / 标签 / 生命周期状态">编辑登记</button>
              </template>
              <span v-else style="color:var(--text-dim)">未登记 —— 点上方「同步资产」把真实表清单并进台账</span>
            </div>
            <div v-if="curAsset && !assetEditing" style="margin-top:4px;color:var(--text-muted)">
              <template v-if="curAsset.description">{{ curAsset.description }}</template>
              <span v-else style="color:var(--text-dim)">没有描述</span>
              <span v-if="curAsset.tags" style="color:var(--text-dim)"> · 标签 {{ curAsset.tags }}</span>
            </div>
            <!-- 任务级血缘：只展示「作业自己声明的事实」，⛔ 不画从 SQL 猜出来的线 -->
            <div v-if="curAsset" style="margin-top:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              <span style="color:var(--text-dim)">血缘</span>
              <button class="btn btn-sm" :disabled="linLoading" @click="toggleLineage('up')">上游{{ linDir === 'up' ? ' ▲' : '' }}</button>
              <button class="btn btn-sm" :disabled="linLoading" @click="toggleLineage('down')">下游{{ linDir === 'down' ? ' ▼' : '' }}</button>
              <span v-if="linLoading" style="color:var(--text-dim)">读取中…</span>
              <span v-else-if="linDir && !linError && linNodes().length === 0" style="color:var(--text-dim)">没有已登记的血缘（只在落库成功时记录）</span>
            </div>
            <div v-if="linDir && (linError || linGraph)" style="margin-top:4px;padding-left:8px;border-left:2px solid var(--border)">
              <div v-if="linError" style="color:#dc2626">{{ linError }}</div>
              <template v-else>
                <div v-for="n in linNodes()" :key="n.ref" style="margin-top:2px;color:var(--text-muted)">
                  <span style="color:var(--text-dim)">第 {{ n.depth }} 层</span>
                  <span style="margin-left:6px;word-break:break-all">{{ linShort(n.ref) }}</span>
                  <span v-if="n.asset && n.asset.status === 'deprecated'" style="color:#d97706">（已停用）</span>
                </div>
                <div v-if="linHasStale" style="margin-top:2px;color:#d97706">其中有已失效的链路（相关表已不在）—— 历史保留</div>
                <div v-if="linGraph.truncated" style="margin-top:2px;color:#d97706">图被截断（边太多）—— 这里可能不全</div>
              </template>
            </div>
            <div v-if="assetEditing" style="margin-top:8px;padding:10px 12px;border:1px solid var(--primary);border-radius:8px">
              <div style="display:flex;gap:8px;flex-wrap:wrap">
                <label style="display:flex;align-items:center;gap:6px">责任人
                  <input v-model="assetForm.owner" maxlength="128" placeholder="数据责任人" style="font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);outline:none">
                </label>
                <label style="display:flex;align-items:center;gap:6px">状态
                  <select v-model="assetForm.status" @change="onAssetStatusChange" style="font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);outline:none">
                    <option value="active">在用</option>
                    <option value="deprecated">停用</option>
                    <option value="missing">未发现</option>
                  </select>
                </label>
                <label style="display:flex;align-items:center;gap:6px;flex:1;min-width:160px">标签
                  <input v-model="assetForm.tags" maxlength="255" placeholder="逗号分隔" style="flex:1;font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);outline:none">
                </label>
              </div>
              <!-- 停用表的决策点：把「这表还有人吃」摆到眼前。⛔ 不拦保存（血缘不是全图），只提示 -->
              <div v-if="assetForm.status === 'deprecated'" style="margin-top:8px;font-size:11px;color:#d97706;line-height:1.45">停用后下游消费方看到的是一张「已停用」的表 —— 请先确认上方「下游」清单。没有登记不代表没人用：血缘只记作业自己声明的链路。</div>
              <textarea v-model="assetForm.description" rows="2" maxlength="2000" placeholder="这张表是什么、有什么口径约定…" style="width:100%;box-sizing:border-box;margin-top:8px;font-size:12px;padding:6px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);outline:none;resize:vertical"></textarea>
              <div v-if="assetError" style="margin-top:6px;color:#dc2626">{{ assetError }}</div>
              <div style="display:flex;gap:8px;margin-top:8px">
                <button class="btn btn-sm btn-primary" :disabled="assetSaving" @click="saveAsset()">{{ assetSaving ? '保存中…' : '保存' }}</button>
                <button class="btn btn-sm" :disabled="assetSaving" @click="cancelAsset()">取消</button>
              </div>
            </div>
          </div>

          <div style="margin-top:12px;font-size:11px;color:var(--text-muted);display:flex;gap:14px;flex-wrap:wrap">
            <span v-for="row in refRows" :key="row.key" :title="row.names.join('、')">
              {{ row.label }} <strong style="color:var(--text)">{{ row.total }}</strong><template v-if="row.names.length"> · {{ row.names.join('、') }}</template>
            </span>
            <span v-if="!refRows.some(r => r.total !== '—' && Number(r.total) > 0)" style="color:var(--text-dim)">未被引用</span>
          </div>

          <table style="width:100%;border-collapse:collapse;margin-top:12px;font-size:12px">
            <thead>
              <tr style="text-align:left;color:var(--text-muted);font-size:11px">
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)">列</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)">类型</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)">可空</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)">主键</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)">注释</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)">脱敏</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)">分级</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)">标注</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border)" title="按角色裁剪列：被裁的列会从 schema / 提示词 / 结果里消失">可见角色</th>
              </tr>
            </thead>
            <tbody>
              <!-- ⚠️ 编辑器必须**贴在那一列下面**，⛔ 不是整张表末尾：用户点哪一行就想改哪一行 -->
              <template v-for="c in cur.columns" :key="c.name">
                <tr>
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border);color:var(--text);word-break:break-all">{{ c.name }}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border);color:var(--text-muted)">{{ c.type }}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border);color:var(--text-dim)">{{ c.nullable ? '是' : '否' }}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border);color:var(--text-dim)">{{ c.primary_key ? '是' : '' }}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border);color:var(--text-muted)">{{ c.comment }}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border)" :style="c.mask && c.mask !== 'none' ? {color:'#059669'} : {color:'var(--text-dim)'}">{{ c.mask === 'none' ? '不脱敏' : (c.mask || '—') }}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border)" :style="(c.level==='sensitive'||c.level==='core') ? {color:'#dc2626'} : {color: c.level ? 'var(--text-muted)' : 'var(--text-dim)'}">{{ levelLabel(c.level) }}</td>
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border)">
                    <div style="display:flex;align-items:center;gap:6px">
                      <span style="flex:1;min-width:0;word-break:break-all" :style="hasAnn(c) ? {color:'var(--text-muted)'} : {color:'var(--text-dim)'}">{{ annSummary(c) }}</span>
                      <button class="btn btn-sm" style="flex-shrink:0" @click="openAnn(c)" title="编辑字段标注（会随 schema 进提示词）">编辑</button>
                    </div>
                  </td>
                  <!-- 这一格本身就是入口：看到「仅财务可见」的人第一反应就是点它，⛔ 别逼他去找标注列的「编辑」 -->
                  <td style="padding:6px 8px;border-bottom:1px solid var(--border);word-break:break-all;cursor:pointer" :style="aclColStyle(c.name)" :title="aclColTitle(c.name) + '（点击编辑）'" @click="openAnn(c)">{{ aclColSummary(c.name) }}</td>
                </tr>
                <!-- 🔴 编辑器**贴在这一列的正下方**（⛔ 不是整张表末尾）：点哪一行的「编辑」就在哪一行下面展开 -->
                <tr v-if="editing === c.name">
                  <td colspan="9" style="padding:0 8px 10px;border-bottom:1px solid var(--border);background:var(--bg)">
                    <div style="margin-top:8px;padding:12px 14px;border:1px solid var(--primary);border-radius:8px">
                      <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;flex-wrap:wrap">
                        <span style="font-size:12px;font-weight:600;color:var(--text)">列详情 · {{ cur.name }}.{{ editing }}</span>
                        <span style="font-size:10px;color:var(--text-dim);flex:1;min-width:150px">字段标注与可见角色是两件事，各自保存</span>
                        <button class="modal-close" @click="cancelAnn()" title="关闭（未保存的改动丢弃）">✕</button>
                      </div>

                      <!-- ① 字段标注：描述 / 枚举 / 值域（进提示词） -->
                      <div style="display:flex;flex-direction:column;gap:8px">
                        <div style="display:flex;align-items:baseline;gap:8px;flex-wrap:wrap">
                          <span style="font-size:11px;font-weight:600;color:var(--text-muted)">字段标注</span>
                          <span style="font-size:10px;color:var(--text-dim);flex:1;min-width:140px">随 schema 进提示词，帮模型写对 WHERE</span>
                        </div>
                        <label style="font-size:11px;color:var(--text-muted);display:flex;flex-direction:column;gap:4px">描述
                          <input v-model="annForm.description" maxlength="500" placeholder="这一列的业务含义（优先于数据库注释）" style="padding:6px 8px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
                        </label>
                        <label style="font-size:11px;color:var(--text-muted);display:flex;flex-direction:column;gap:4px">枚举值
                          <textarea v-model="annForm.enumText" rows="3" placeholder="每行一个，也可用逗号分隔；进提示词时单字段最多列 50 个（超出会提示总数）" style="padding:6px 8px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none;resize:vertical"></textarea>
                          <span style="font-size:10px;color:var(--text-dim)">当前 {{ annEnumCount }} 个</span>
                        </label>
                        <div style="font-size:11px;color:var(--text-muted);display:flex;flex-direction:column;gap:4px">
                          <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                            <span>角色</span>
                            <button v-for="r in annRoleOptions" :key="r.v" type="button" class="btn btn-sm"
                              :aria-pressed="annForm.role === r.v ? 'true' : 'false'"
                              :title="r.title"
                              :style="annForm.role === r.v ? {borderColor:'var(--primary)',color:'var(--primary)',fontWeight:'600'} : {}"
                              @click="annForm.role = r.v">{{ r.label }}</button>
                          </div>
                          <span style="font-size:10px;color:var(--text-dim);line-height:1.5">当前：{{ annRoleDesc }}</span>
                        </div>
                        <div style="font-size:11px;color:var(--text-muted);display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                          <span>值域</span>
                          <input v-model="annForm.min" placeholder="min" style="width:110px;padding:6px 8px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
                          <span style="color:var(--text-dim)">~</span>
                          <input v-model="annForm.max" placeholder="max" style="width:110px;padding:6px 8px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
                          <span style="font-size:10px;color:var(--text-dim)">只作提示，不参与校验</span>
                        </div>
                        <div v-if="annError" style="padding:6px 10px;border:1px solid #dc2626;border-radius:6px;background:rgba(220,38,38,.06);color:#dc2626">❌ {{ annError }}</div>
                        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                          <span style="font-size:10px;color:var(--text-dim);flex:1;min-width:140px">全部留空并保存 = 清除这一列的标注</span>
                          <button v-if="hasAnn(editCol)" class="btn btn-sm" :disabled="annSaving" @click="saveAnn(true)">清除标注</button>
                          <button class="btn btn-sm btn-primary" :disabled="annSaving" @click="saveAnn(false)">{{ annSaving ? '保存中…' : '保存标注' }}</button>
                        </div>
                      </div>

                      <!-- ② 列级权限：按角色可见性。未配置 = 全角色可见；列会「消失」，不是值脱敏 -->
                      <div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--border);display:flex;flex-direction:column;gap:6px">
                        <div style="display:flex;align-items:baseline;gap:8px;flex-wrap:wrap">
                          <span style="font-size:11px;font-weight:600;color:var(--text-muted)">列级权限 · 可见角色</span>
                          <span style="font-size:10px;flex:1;min-width:160px" :style="aclRoles.length < aclAllRoles.length ? {color:'#d97706'} : {color:'var(--text-dim)'}">{{ aclEditSummary }}</span>
                        </div>
                        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center">
                          <button v-for="r in aclRoleChips" :key="r.id" type="button" class="btn btn-sm"
                            :disabled="!aclLoaded || aclSaving"
                            :aria-pressed="aclRoles.includes(r.id) ? 'true' : 'false'"
                            :style="aclChipStyle(r)"
                            :title="r.bypass ? (r.name + ' 是管理员旁路角色：始终可见，勾不勾都不影响') : ('允许「' + r.name + '」看到这一列')"
                            @click="toggleAclRole(r.id)">{{ aclRoles.includes(r.id) ? '✓ ' : '' }}{{ r.name }}<span v-if="r.bypass" style="opacity:.65"> · 旁路</span></button>
                          <span v-if="!aclLoaded" style="font-size:10px;color:var(--text-dim)">{{ aclError ? ('列权限读取失败：' + aclError) : '读取中…' }}</span>
                        </div>
                        <span v-if="acl && acl.enabled === false" style="font-size:10px;color:#d97706">列级权限当前<strong>停用</strong>：这里保存的规则不会生效，需在工具栏「列权限」总览里启用</span>
                        <!-- 旁路说明 + 就地开关：用户就是在这行看到「不受这里限制」的，⛔ 别让他再去别处找。
                             🔴 必须用 btn-ghost：.btn 只有 border:none / 无背景 ⇒ 单写 border-color 是**无效**的
                             （用户实测「看不出这是个按钮」）。配色只用主题变量，硬编码 hex 在深色下会消失。 -->
                        <div v-if="aclBypassRoles.length" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:10px;color:var(--text-dim)">
                          <span>旁路角色（{{ aclBypassRoles.map(aclRoleName).join('、') }}）始终可见全部列，不受这里限制</span>
                          <button type="button" class="btn btn-sm btn-ghost"
                            style="padding:3px 10px;font-size:10px;font-weight:600;border-color:var(--warning);color:var(--text);background:rgba(245,158,11,.12)"
                            :disabled="aclSaving || !aclLoaded" @click="toggleAclBypass()"
                            title="租户级设置：关闭后这些角色也会被列规则裁剪">让它们也受限制</button>
                        </div>
                        <div v-else-if="aclAdminRestricted" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:10px;color:var(--text-muted)">
                          <span>管理员旁路已关闭：超级管理员 / 管理员也会被列规则裁剪（租户级）</span>
                          <button type="button" class="btn btn-sm btn-ghost"
                            style="padding:3px 10px;font-size:10px;font-weight:600;border-color:var(--primary);color:var(--primary);background:var(--primary-light)"
                            :disabled="aclSaving || !aclLoaded" @click="toggleAclBypass()"
                            title="恢复出厂旁路：管理员角色重新始终可见全部列">恢复旁路</button>
                        </div>
                        <span v-if="aclBroaderCount" style="font-size:10px;color:#d97706">另有 {{ aclBroaderCount }} 条更宽范围（平台级 / 全库）的规则也作用于这一列，实际可见 = 并集；请到工具栏「列权限」总览里改</span>
                        <span v-if="acl && acl.broken" style="font-size:10px;color:#dc2626">⚠️ 配置文件当前损坏：保存会用这里的规则覆盖并修复它</span>
                        <div v-if="aclEditError" style="padding:6px 10px;border:1px solid #dc2626;border-radius:6px;background:rgba(220,38,38,.06);color:#dc2626">❌ {{ aclEditError }}</div>
                        <div v-if="aclMsg" style="padding:6px 10px;border:1px solid #059669;border-radius:6px;background:rgba(5,150,105,.08);color:#059669">{{ aclMsg }}</div>
                        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
                          <button class="btn btn-sm btn-primary" :disabled="aclSaving || !aclLoaded" @click="saveAclColumn()">{{ aclSaving ? '保存中…' : '保存可见角色' }}</button>
                          <button v-if="aclScopedRules.length" class="btn btn-sm btn-ghost" :disabled="aclSaving || !aclLoaded" @click="restoreAclColumn()" title="删掉这一列在本数据源/库上的规则">恢复全角色可见</button>
                          <span style="font-size:10px;color:var(--text-dim);flex:1;min-width:150px">裁剪在提示词之前生效：模型看不到的列，也写不出来；列会消失，不是值脱敏</span>
                        </div>
                      </div>
                    </div>
                  </td>
                </tr>
              </template>
              <tr v-if="!cur.columns.length"><td colspan="9" style="padding:16px;text-align:center;color:var(--text-dim)">无列信息</td></tr>
            </tbody>
          </table>
        </template>
        <div v-else class="empty-state">选择左侧的表查看详情</div>
      </div>
    </div>
    <div style="padding:10px 0 0;border-top:1px solid var(--border);font-size:11px;color:var(--text-dim);display:flex;gap:14px;flex-wrap:wrap;flex-shrink:0;margin-top:10px">
      <span>表 {{ tables.length }} / {{ totalTables }}</span>
      <span v-if="scopeLimited">表范围白名单：{{ scopeSize }} 张（名单外的表不在此显示）</span>
      <span v-else>未设表范围：全部表参与问答</span>
      <span v-if="elapsedMs">内省 {{ (elapsedMs / 1000).toFixed(1) }}s</span>
      <span v-if="truncated" style="color:#d97706">仅显示前 {{ tables.length }} 张（共 {{ totalTables }} 张）</span>
    </div>
  </div></div>`,
});

/* Mask Config Modal */
app.component('mask-config-modal', {
  props: ['open'], emits: ['close'],
  data() { return { schema:[], config:{}, levels:{}, loading:false, search:'', expanded:{}, preview:{}, levelFilter:'',
    /* 分级 → 展示脱敏阈值；空对象 = 未配置（出口行为与没有这个功能时逐字节相同）。 */
    policy:{}, policyOpts:[['public','公开'],['internal','内部'],['sensitive','敏感'],['core','核心']],
    roleOpts:[['','不启用'],['20','查看者+'],['40','编辑者+'],['60','分析师+'],['100','管理员+'],['200','超级管理员']],
    levelOpts:[['','未分级'],['public','公开'],['internal','内部'],['sensitive','敏感'],['core','核心']] }; },
  computed: {
    /* 展示闸门的**写**门槛比打标高一级（后端 `system_config`）：它会改变所有人（含管理员）
       看到的查询结果。这里只用来把下拉置灰，权限仍由服务端兜底。 */
    canEditPolicy() { return App.can('system_config'); },
    /* 分级是独立状态：缺失 = 未分级（空串），⛔ 不回落成 public。 */
    stats() {
      const all = [];
      this.schema.forEach(t => (t.columns||[]).forEach(c => all.push([t.name, c.name])));
      let rated = 0, sensitiveUnmasked = 0;
      all.forEach(([t, c]) => {
        const lv = this.levelOf(t, c);
        if (lv) rated++;
        /* 「无保护」= 既没有手动规则、该级别也没配展示闸门。只按规则算会在配了策略后误报。 */
        if ((lv === 'sensitive' || lv === 'core') && !this.ruleOf(t, c) && !this.policyOf(lv)) sensitiveUnmasked++;
      });
      return { total: all.length, rated, unrated: all.length - rated, sensitiveUnmasked };
    },
    filteredSchema() {
      const q = (this.search || '').toLowerCase();
      const mode = this.levelFilter;
      const out = [];
      this.schema.forEach(t => {
        const tmatch = !q || t.name.toLowerCase().includes(q);
        const cols = (t.columns || []).filter(c => {
          const lv = this.levelOf(t.name, c.name);
          if (!tmatch && !c.name.toLowerCase().includes(q)) return false;
          if (mode === 'unrated' && lv) return false;
          if (mode === 'sens_unmasked'
              && !((lv === 'sensitive' || lv === 'core') && !this.ruleOf(t.name, c.name)
                   && !this.policyOf(lv))) return false;
          return true;
        });
        if (cols.length) out.push({ name: t.name, columns: cols });
      });
      return out;
    },
  },
  methods: {
    levelOf(table, col) { return ((this.levels[table]||{})[col]) || ''; },
    ruleOf(table, col) { return ((this.config[table]||{})[col]) || ''; },
    policyOf(level) { const v = (this.policy||{})[level]; return v ? String(v) : ''; },
    async load() {
      this.loading = true;
      try{const r=await fetch('/api/v1/schema');this.schema=(await r.json()).tables||[];}catch(e){}
      try{this.config=await fetch('/api/v1/masking/config').then(r=>r.json());}catch(e){}
      try{this.levels=await fetch('/api/v1/masking/levels').then(r=>r.json());}catch(e){}
      try{this.policy=await fetch('/api/v1/masking/level-policy').then(r=>r.ok?r.json():{});}catch(e){}
      this.loading = false;
    },
    /* 分级展示闸门：低于阈值的角色看该级别的列时**只在结果里脱敏**。 */
    async setPolicy(level, raw) {
      try {
        const r = await fetch('/api/v1/masking/level-policy', { method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ level, min_role_level: raw === '' ? null : Number(raw) }) });
        if (!r.ok) {
          let detail = 'HTTP ' + r.status;
          try { const j = await r.json(); if (j && j.detail) detail = j.detail; } catch(_) {}
          return Q.toast('保存分级策略失败: ' + detail, 'error');
        }
        const d = await r.json();
        this.policy = (d && d.policy) || {};
      } catch(e) { Q.toast('保存分级策略失败: ' + e.message, 'error'); }
    },
    async setLevel(table, col, level) {
      try {
        const r = await fetch('/api/v1/masking/levels', { method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ table, column: col, level }) });
        if (!r.ok) {
          let detail = 'HTTP ' + r.status;
          try { const j = await r.json(); if (j && j.detail) detail = j.detail; } catch(_) {}
          return Q.toast('保存分级失败: ' + detail, 'error');
        }
        if (level) { if (!this.levels[table]) this.levels[table] = {}; this.levels[table][col] = level; }
        else if (this.levels[table]) {
          delete this.levels[table][col];
          if (!Object.keys(this.levels[table]).length) delete this.levels[table];
        }
      } catch(e) { Q.toast('保存分级失败: ' + e.message, 'error'); }
    },
    async setRule(table,col,rule) { await fetch('/api/v1/masking/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({table,column:col,rule})}); if(!this.config[table])this.config[table]={}; if(rule)this.config[table][col]=rule; else delete this.config[table][col]; },
    /* 原为原生 confirm；已删（非删除类确认直接执行）。那句「已有手动规则的列不会被覆盖」是确认框里
       唯一的独有信息 ⇒ 补进按钮左边那行常驻说明（见模板）。 */
    async batchApply() { for(const t of this.schema){for(const c of (t.columns||[])){if((this.config[t.name]||{})[c.name])continue; const r=this._guessRule(c.name,c.type); if(r){await this.setRule(t.name,c.name,r);}}} },
    _guessRule(name,type) { const n=(name||'').toLowerCase(); if(n.includes('phone')||n.includes('手机')||n.includes('电话'))return'手机号'; if(n.includes('id_card')||n.includes('身份证'))return'身份证'; if(n.includes('email')||n.includes('邮箱')||n.includes('mail'))return'邮箱'; if(n.includes('bank')||n.includes('银行卡'))return'银行卡'; if(n.includes('name')||n.includes('姓名')||n==='owner')return'姓名'; return''; },
    maskPreview(value, rule) { if(!value||!rule||rule==='none')return value; const sv=String(value); if(rule==='手机号')return sv.slice(0,3)+'****'+sv.slice(-4); if(rule==='身份证')return sv.slice(0,6)+'********'+sv.slice(-4); if(rule==='邮箱')return sv[0]+'****@'+sv.split('@')[1]; if(rule==='银行卡')return sv.slice(0,4)+'********'+sv.slice(-4); if(rule==='姓名')return sv.length>2?sv[0]+'*'.repeat(sv.length-2)+sv[sv.length-1]:sv[0]+'*'; return sv; },
  },
  mounted() { this.load(); },
  watch: { open(v) { if(v)this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:880px;height:80vh"><h2><span class="h2-ico" v-html="Icons.lock"></span> 脱敏与分级 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div v-if="loading" style="text-align:center;padding:40px"><span class="spinner"></span></div>
    <div v-else style="display:flex;flex-direction:column;gap:6px;flex:1;overflow:hidden">
      <input v-model="search" placeholder="搜索表名或列名..." style="font-size:12px;padding:8px 12px;border:1px solid var(--border);border-radius:6px;outline:none;background:var(--bg);color:var(--text);flex-shrink:0">
      <div style="display:flex;gap:6px;flex-shrink:0;align-items:center;flex-wrap:wrap">
        <button @click="levelFilter = levelFilter==='unrated' ? '' : 'unrated'" :style="levelFilter==='unrated' ? {borderColor:'var(--primary)',color:'var(--primary)'} : {}" style="font-size:10px;border:1px solid var(--border);border-radius:4px;background:none;color:var(--text-muted);cursor:pointer;padding:4px 10px">仅看未分级（{{ stats.unrated }}）</button>
        <button @click="levelFilter = levelFilter==='sens_unmasked' ? '' : 'sens_unmasked'" :style="levelFilter==='sens_unmasked' ? {borderColor:'#dc2626',color:'#dc2626'} : {}" style="font-size:10px;border:1px solid var(--border);border-radius:4px;background:none;color:var(--text-muted);cursor:pointer;padding:4px 10px">仅看敏感但无保护（{{ stats.sensitiveUnmasked }}）</button>
      </div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;flex-shrink:0;font-size:10px;color:var(--text-muted)">
        <span>分级展示闸门：角色等级低于阈值时，该级别的列<b>只在查询结果里脱敏</b>（不改 SQL、不影响行级权限和成本判定）；不启用＝与未配置时完全一致。</span>
        <label v-for="o in policyOpts" :key="o[0]" :title="canEditPolicy ? '' : '需要管理员权限'" style="display:inline-flex;align-items:center;gap:3px;color:var(--text-dim)">{{ o[1] }}
          <select @change="setPolicy(o[0], $event.target.value)" :value="policyOf(o[0])" :disabled="!canEditPolicy" style="font-size:10px;padding:2px 5px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none;cursor:pointer"><option v-for="r in roleOpts" :key="r[0]" :value="r[0]">{{ r[1] }}</option></select>
        </label>
      </div>
      <div style="display:flex;gap:6px;flex-shrink:0;align-items:center"><span style="font-size:10px;color:var(--text-muted);flex:1">手动规则优先（已有手动规则的列不会被「智能检测」覆盖）；留空自动检测；选「不脱敏」＝跳过自动检测（该列被定级且角色低于阈值时，分级闸门照样脱敏）。支持折叠/搜索。</span><button @click="batchApply()" style="font-size:10px;border:1px solid var(--primary);border-radius:4px;background:none;color:var(--primary);cursor:pointer;padding:4px 10px;white-space:nowrap;display:inline-flex;align-items:center;gap:4px"><span class="icon-12" v-html="Icons.search"></span> 智能检测</button></div>
      <div style="flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:6px">
        <div v-for="t in filteredSchema" :key="t.name" style="border:1px solid var(--border);border-radius:8px;overflow:hidden;flex-shrink:0">
          <div @click="expanded[t.name]=!expanded[t.name]" style="display:flex;align-items:center;padding:8px 12px;cursor:pointer;font-weight:600;font-size:12px;gap:6px;background:var(--bg)"><span class="icon-14" v-html="expanded[t.name]?Icons.folderOpen:Icons.folder"></span> {{ t.name }} <span style="font-size:10px;color:var(--text-dim);font-weight:400">{{ (t.columns||[]).length }} 列</span><span v-if="config[t.name]" style="font-size:10px;color:var(--primary);margin-left:auto">{{ Object.keys(config[t.name]).length }} 规则</span></div>
          <div v-if="expanded[t.name]" style="padding:4px 12px 8px">
            <div v-for="c in (t.columns||[])" :key="c.name" style="display:flex;align-items:center;gap:8px;padding:4px 0;font-size:11px;border-bottom:1px solid var(--border)">
              <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text)">{{ c.name }}</span>
              <span style="font-size:9px;color:var(--text-dim);width:60px;text-align:right;flex-shrink:0">{{ c.type }}</span>
              <select @change="setLevel(t.name,c.name,$event.target.value)" :value="levelOf(t.name,c.name)" title="分级（未分级 ≠ 公开）" style="font-size:10px;padding:3px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none;cursor:pointer"><option v-for="o in levelOpts" :key="o[0]" :value="o[0]">{{ o[1] }}</option></select>
              <span v-if="(levelOf(t.name,c.name)==='sensitive'||levelOf(t.name,c.name)==='core') && !ruleOf(t.name,c.name) && !policyOf(levelOf(t.name,c.name))" title="敏感级别，但既没有脱敏规则、该级别也没配展示闸门" style="font-size:10px;color:#dc2626;flex-shrink:0">无保护</span>
              <select @change="setRule(t.name,c.name,$event.target.value)" :value="(config[t.name]||{})[c.name]||\'\'" style="font-size:10px;padding:3px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none;cursor:pointer"><option value="">自动</option><option value="手机号">手机号</option><option value="身份证">身份证</option><option value="邮箱">邮箱</option><option value="银行卡">银行卡</option><option value="姓名">姓名</option><option value="none">不脱敏</option></select>
            </div>
          </div>
        </div>
      </div>
      <div style="flex-shrink:0;font-size:10px;color:var(--text-dim);border-top:1px solid var(--border);padding-top:6px">
        共 {{ stats.total }} 列 · 已分级 {{ stats.rated }} · 未分级 {{ stats.unrated }} · <span :style="stats.sensitiveUnmasked ? {color:'#dc2626'} : {}">敏感无保护 {{ stats.sensitiveUnmasked }}</span>
      </div>
    </div>
  </div></div>`,
});

/* 行级权限（RLS）配置弹层 —— 设计稿 docs/archive/rls-design.md §10.2。
   顺序与权限：读 60 / 写 100；预览是**只读 dry-run**（后端结构上没有执行器）。
   ⚠️ 本段是 JS 模板字符串：⛔ 不能出现反引号，⛔ 不能出现字面 `</script>`。 */
app.component('rls-modal', {
  props: ['open'], emits: ['close'],
  data() { return {
    cfg: { enabled:false, admin_bypass_roles:['super_admin'], user_attrs:{}, rules:[] },
    users: [], loading:false, saving:false, msg:'', broken:'', exists:false,
    dsOptions: [],
    pv: { username:'', sql:'', ds:'', result:null, running:false },
  }; },
  computed: {
    canEdit() { return App.can('system_config'); },
    previewUsers() { return this.users.map(u => u.name).filter(Boolean); },
  },
  methods: {
    async load() {
      this.loading = true; this.msg = ''; this.pv.result = null;
      try {
        const r = await fetch('/api/v1/rls/policies');
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const d = await r.json();
        this.cfg = { enabled: !!d.enabled, admin_bypass_roles: d.admin_bypass_roles || ['super_admin'],
                     user_attrs: d.user_attrs || {}, rules: d.rules || [] };
        this.broken = d.broken_reason || ''; this.exists = !!d.exists;
        this.users = Object.entries(this.cfg.user_attrs).map(([u, a]) => ({
          name: u,
          attrsText: Object.entries(a || {}).map(([k, v]) =>
            k + '=' + (Array.isArray(v) ? v.join(',') : v)).join('; '),
        }));
        this.cfg.rules = this.cfg.rules.map(x => ({ ...x, _valuesText: (x.values || []).join(',') }));
        this.pv.username = this.users.length ? this.users[0].name : '';
      } catch (e) { this.msg = '加载失败: ' + e.message; }
      this.loading = false;
      // 数据源候选尽力而为：403（非管理员）就留空，输入框仍可手打
      try {
        const ds = await fetch('/api/v1/admin/datasources').then(r => r.ok ? r.json() : null);
        const list = (ds && (ds.items || ds.datasources || ds)) || [];
        this.dsOptions = Array.isArray(list) ? list.map(x => x.id || x.datasource_id || x).filter(Boolean) : [];
      } catch (e) { this.dsOptions = []; }
    },
    addUser() { this.users.push({ name:'', attrsText:'' }); },
    removeUser(i) { this.users.splice(i, 1); },
    addRule() {
      this.cfg.rules.push({ id: 'r_' + Date.now().toString(36), enabled:true, datasource:'*', db:'',
        table:'', column:'', op:'=', source:'user', key:'', values:[], _valuesText:'',
        on_missing:'deny', note:'' });
    },
    delRule(i) {
      const r = this.cfg.rules[i];
      if (!r) return;
      // 🔴 删除=武装态：删规则会**立刻放大可见范围**，比删指标更该防误触
      if (!Q.armDelete('rls:rule:' + r.id)) return;
      this.cfg.rules.splice(i, 1);
    },
    _body() {
      const user_attrs = {};
      for (const u of this.users) {
        const n = (u.name || '').trim(); if (!n) continue;
        const o = {};
        for (const part of String(u.attrsText || '').split(/[;；]/)) {
          const i = part.indexOf('='); if (i < 0) continue;
          const k = part.slice(0, i).trim(); if (!k) continue;
          const raw = part.slice(i + 1).trim();
          o[k] = raw.includes(',') ? raw.split(',').map(s => s.trim()).filter(Boolean) : raw;
        }
        user_attrs[n] = o;
      }
      return {
        version: 1, enabled: !!this.cfg.enabled,
        admin_bypass_roles: this.cfg.admin_bypass_roles || ['super_admin'],
        user_attrs,
        rules: this.cfg.rules.map(r => ({
          id: r.id, enabled: r.enabled !== false, datasource: (r.datasource || '').trim(),
          db: (r.db || '').trim(), table: (r.table || '').trim(), column: (r.column || '').trim(),
          op: r.op || '=', source: r.source || 'user', key: (r.key || '').trim(),
          values: String(r._valuesText || '').split(/[,，]/).map(s => s.trim()).filter(Boolean),
          on_missing: r.on_missing || 'deny', note: r.note || '',
        })),
      };
    },
    async save() {
      if (!this.canEdit) { this.msg = '仅管理员可保存'; return; }
      this.saving = true; this.msg = '';
      try {
        const r = await fetch('/api/v1/rls/policies', { method:'PUT',
          headers:{ 'Content-Type':'application/json' }, body: JSON.stringify(this._body()) });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
        this.broken = ''; this.exists = !!d.exists;
        this.msg = '已保存（' + ((d.stats && d.stats.rules) || 0) + ' 条规则）';
        Q.toast('行级权限已保存', 'success');
        await this.load();
      } catch (e) { this.msg = '保存失败: ' + e.message; Q.toast(this.msg, 'error'); }
      this.saving = false;
    },
    async runPreview() {
      if (!this.pv.sql.trim()) { this.msg = '请先填一段 SQL'; return; }
      this.pv.running = true; this.pv.result = null;
      try {
        const r = await fetch('/api/v1/rls/preview', { method:'POST',
          headers:{ 'Content-Type':'application/json' },
          body: JSON.stringify({ sql: this.pv.sql, username: this.pv.username, datasource_id: this.pv.ds }) });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || ('HTTP ' + r.status));
        this.pv.result = d;
      } catch (e) { this.msg = '预览失败: ' + e.message; }
      this.pv.running = false;
    },
  },
  mounted() { this.load(); },
  watch: { open(v) { if (v) this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:960px;height:84vh">
    <h2><span class="h2-ico" v-html="Icons.shield"></span> 行级权限 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div v-if="loading" style="text-align:center;padding:40px"><span class="spinner"></span></div>
    <div v-else style="display:flex;flex-direction:column;gap:8px;flex:1;overflow:hidden">
      <div v-if="broken" style="flex-shrink:0;font-size:11px;color:#dc2626;border:1px solid #dc2626;border-radius:6px;padding:6px 10px">
        配置损坏，当前**所有查询都会被拒绝**：{{ broken }}。修好并保存即可恢复。
      </div>
      <div style="flex-shrink:0;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
        <label style="font-size:12px"><input type="checkbox" v-model="cfg.enabled" style="margin-right:6px">启用行级权限</label>
        <span style="font-size:10px;color:var(--text-dim);flex:1">未配置规则 = 不过滤；配了规则但用户缺属性 = 拒绝查询（不会退化成「查全部」）。</span>
      </div>
      <div style="flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:10px;padding-right:4px">
        <div style="border:1px solid var(--border);border-radius:8px;padding:8px 12px">
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px"><b style="font-size:12px">① 用户属性</b><span style="font-size:10px;color:var(--text-dim);flex:1">格式：键=值，多值用逗号，多个属性用分号。例：region=330100,330200; unit=交警支队</span><button @click="addUser()" style="font-size:10px;border:1px solid var(--primary);border-radius:4px;background:none;color:var(--primary);cursor:pointer;padding:3px 10px">+ 添加用户</button></div>
          <div v-if="!users.length" style="font-size:11px;color:var(--text-dim);padding:4px 0">还没有用户属性。规则取值为「用户属性」时必须先在这里配置，否则该用户查询会被拒绝。</div>
          <div v-for="(u,i) in users" :key="i" style="display:flex;gap:6px;align-items:center;margin-bottom:4px">
            <input v-model="u.name" placeholder="用户名" style="width:140px;font-size:11px;padding:4px 8px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <input v-model="u.attrsText" placeholder="region=330100,330200; unit=交警支队" style="flex:1;font-size:11px;padding:4px 8px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <button @click="removeUser(i)" title="删除该用户属性（不影响规则）" style="font-size:10px;border:1px solid var(--border);border-radius:4px;background:none;color:var(--text-muted);cursor:pointer;padding:3px 8px">×</button>
          </div>
        </div>
        <div style="border:1px solid var(--border);border-radius:8px;padding:8px 12px">
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px"><b style="font-size:12px">② 规则</b><span style="font-size:10px;color:var(--text-dim);flex:1">数据源填 * 表示对所有数据源生效；表名写 SQL 里出现的表（别名不影响）。</span><button @click="addRule()" style="font-size:10px;border:1px solid var(--primary);border-radius:4px;background:none;color:var(--primary);cursor:pointer;padding:3px 10px">+ 添加规则</button></div>
          <div v-if="!cfg.rules.length" style="font-size:11px;color:var(--text-dim);padding:4px 0">还没有规则 = 不过滤（只是占位，不保护任何表）。</div>
          <div v-for="(r,i) in cfg.rules" :key="r.id" style="display:flex;gap:5px;align-items:center;flex-wrap:wrap;padding:6px 0;border-bottom:1px solid var(--border)">
            <input type="checkbox" v-model="r.enabled" title="停用后该规则不参与匹配" style="flex-shrink:0">
            <input v-model="r.datasource" list="rls-ds-opts" placeholder="数据源 *" style="width:100px;font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <input v-model="r.table" placeholder="表" style="width:110px;font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <input v-model="r.column" placeholder="列" style="width:100px;font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <select v-model="r.op" style="font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none"><option value="in">属于 in</option><option value="=">等于 =</option><option value="like">前缀 like</option></select>
            <select v-model="r.source" style="font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none"><option value="user_attr">用户属性</option><option value="user">登录名</option><option value="role">角色</option><option value="tenant">空间</option><option value="literal">固定值</option></select>
            <input v-if="r.source==='user_attr'" v-model="r.key" placeholder="属性键" style="width:80px;font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <input v-if="r.source==='literal'" v-model="r._valuesText" placeholder="值,逗号分隔" style="width:130px;font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <select v-model="r.on_missing" title="取值为空时怎么办" style="font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none"><option value="deny">缺值：拒绝查询</option><option value="empty">缺值：查不到数据</option></select>
            <input v-model="r.note" placeholder="说明" style="flex:1;min-width:80px;font-size:10px;padding:4px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <button @click="delRule(i)" :style="Q.delArm===\'rls:rule:\'+r.id ? {borderColor:\'#dc2626\',color:\'#dc2626\'} : {}" style="font-size:10px;border:1px solid var(--border);border-radius:4px;background:none;color:var(--text-muted);cursor:pointer;padding:3px 8px;white-space:nowrap">{{ Q.delArm===\'rls:rule:\'+r.id ? \'确认删除?\' : \'删除\' }}</button>
          </div>
          <datalist id="rls-ds-opts"><option v-for="d in dsOptions" :key="d" :value="d"></option></datalist>
        </div>
        <div style="border:1px solid var(--border);border-radius:8px;padding:8px 12px">
          <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px"><b style="font-size:12px">③ 预览</b><span style="font-size:10px;color:var(--text-dim);flex:1">只用当前**已保存**的策略算，且**不执行** SQL。</span></div>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-bottom:6px">
            <input v-model="pv.username" list="rls-user-opts" placeholder="以谁的身份预览" style="width:160px;font-size:11px;padding:4px 8px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <input v-model="pv.ds" list="rls-ds-opts" placeholder="数据源（可空）" style="width:140px;font-size:11px;padding:4px 8px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
            <button @click="runPreview()" :disabled="pv.running" style="font-size:10px;border:1px solid var(--primary);border-radius:4px;background:none;color:var(--primary);cursor:pointer;padding:4px 10px">{{ pv.running ? \'预览中...\' : \'预览注入结果\' }}</button>
          </div>
          <datalist id="rls-user-opts"><option v-for="u in previewUsers" :key="u" :value="u"></option></datalist>
          <textarea v-model="pv.sql" rows="3" placeholder="SELECT * FROM case_info" style="width:100%;box-sizing:border-box;font-family:monospace;font-size:11px;padding:6px 8px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none;resize:vertical"></textarea>
          <div v-if="pv.result" style="margin-top:6px;font-size:11px">
            <div v-if="!pv.result.ok" style="color:#dc2626">会被拒绝：{{ pv.result.blocked }}</div>
            <div v-else>
              <div style="color:var(--text-dim);margin-bottom:2px">{{ pv.result.applied }} 条谓词 · {{ pv.result.bypassed ? \'该角色可绕过（管理员白名单）\' : (\'命中规则 \' + (pv.result.rule_ids||[]).join(\', \')) }}</div>
              <pre style="margin:0;padding:6px 8px;background:var(--bg);border:1px solid var(--border);border-radius:4px;font-size:10px;white-space:pre-wrap;word-break:break-all">{{ pv.result.sql }}</pre>
            </div>
          </div>
        </div>
      </div>
      <div style="flex-shrink:0;display:flex;align-items:center;gap:8px;border-top:1px solid var(--border);padding-top:6px">
        <span style="font-size:10px;color:var(--text-dim);flex:1">{{ msg || (exists ? \'保存后立即生效（无需重启）\' : \'尚未创建策略文件\') }}</span>
        <button @click="save()" :disabled="saving || !canEdit" style="font-size:11px;border:1px solid var(--primary);border-radius:4px;background:none;color:var(--primary);cursor:pointer;padding:5px 14px">{{ saving ? \'保存中...\' : \'保存\' }}</button>
      </div>
    </div>
  </div></div>`,
});

/* Email Schedule Modal */
app.component('email-schedule-modal', {
  props: ['open'], emits: ['close'],
  data() { return { cfg:{enabled:false,to:'',subject:'OctoEver 数据日报',smtp_host:'',smtp_port:587,smtp_user:'',smtp_pass:'',hour:9,minute:0,board_id:'',report_id:'',period:'daily',weekdays:[0,1,2,3,4],monthday:1}, msg:'', testing:false, boards:[], templates:[] }; },
  methods: {
    async load() { try{this.cfg=await fetch('/api/v1/email-schedule').then(r=>r.json());}catch(e){} this.loadChoices(); },
    /* 🔴 日报**内容**的两份来源都必须在这里能选：
       ① 看板（卡片从哪来）；② 报告模板（产物长什么样）。
       原先界面只有一个 SMTP 表单 ⇒ `board_id` 从来没人能填，而 BR-6 之后
       `report_id` 又是**必填**（不选 = 每天一封都不发，只在管理员收件箱里留一句话）。
       两个选择器都不做 ⇒ 这个功能在界面上等于不存在。 */
    async loadChoices() {
      try { this.boards = await fetch('/api/v1/boards').then(r=>r.json()); } catch(e) { this.boards = []; }
      try { var d = await fetch('/api/v1/reports/templates').then(r=>r.json()); this.templates = (d && d.templates) || []; } catch(e) { this.templates = []; }
    },
    /* 卡片只能填**结果槽位**（`SectionSpec.results`）。0 个 ⇒ 这份模板接不住看板卡片，
       选了也只会每天发不出去 ⇒ 界面上直接灰掉并把原因写在选项里（⛔ 别让用户点了才知道）。 */
    slotCount(t) { var n=0; (t.sections||[]).forEach(function(s){ n += (s.results||[]).length; }); return n; },
    tplBlocked(t) { return !t.modules_ready || this.slotCount(t) === 0; },
    /* 🔴 返回值必须能区分成败：原先不看响应就写「已保存」，而 `PUT /email-schedule`
       是 `_require_admin` —— 非管理员点保存会拿到 403，界面却报「已保存」。
       这条屏从 2026-10-28 起还是「报告 › SMTP 未配置」的跳转落点，报假成功就是
       把人送去一个"看着配好了、其实一个字节都没写进去"的死角。 */
    async save() {
      try {
        const r = await fetch('/api/v1/email-schedule',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(this.cfg)});
        if (!r.ok) {
          let d = '';
          try { d = (await r.json()).detail; } catch(e) {}
          this.msg = '保存失败：' + (d || ('HTTP ' + r.status));
          return false;
        }
        this.msg = '已保存';
        return true;
      } catch (e) { this.msg = '保存失败：' + e.message; return false; }
    },
    async test() {
      this.testing = true; this.msg = '';
      /* 存不下去就别发测试信 —— 否则测出来的是**上一次的配置**，
         而用户刚填的值没生效（同一类「假成功」）。 */
      if (!await this.save()) { this.testing = false; return; }
      try{const r=await fetch('/api/v1/email-schedule/test',{method:'POST'});const d=await r.json();this.msg=d.result||'';}catch(e){this.msg='测试失败: '+e.message;}
      this.testing=false;
    },
  },
  mounted() { this.load(); },
  watch: { open(v) { if(v)this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:520px"><h2><span class="h2-ico" v-html="Icons.mail"></span> 定时邮件推送 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div style="font-size:11px;color:var(--text-muted);margin:2px 0 8px;line-height:1.7">下面的 SMTP 发件配置<b>同时供「智能调度 › 报告」的邮件送达使用</b>。配好后点「保存」，回到报告屏再点一次发送即可。只有<b>空间管理员</b>能保存。<br>「看板」决定日报取哪些卡，「日报模板」决定这份附件的结构 —— 卡片按<b>看板策展人</b>的数据权限逐张重算，产物是 docx/pdf 附件。</div>
    <div style="display:flex;flex-direction:column;gap:8px">
      <label style="font-size:12px"><input type="checkbox" v-model="cfg.enabled" style="margin-right:6px">启用定时推送</label>
      <div style="display:grid;grid-template-columns:80px 1fr;gap:6px;align-items:center">
        <span style="font-size:11px;color:var(--text-muted)">收件人</span><input v-model="cfg.to" placeholder="admin@company.com" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">主题</span><input v-model="cfg.subject" placeholder="OctoEver 数据日报" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">看板</span><select v-model="cfg.board_id" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none"><option value="">（未选择）</option><option v-for="b in boards" :key="b.id" :value="b.id">{{ b.name || b.id }}（{{ (b.cards||[]).length }} 张卡）</option></select>
        <span style="font-size:11px;color:var(--text-muted)">日报模板</span><div style="display:flex;flex-direction:column;gap:3px"><select v-model="cfg.report_id" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none"><option value="">（未选择）</option><option v-for="t in templates" :key="t.id" :value="t.id" :disabled="tplBlocked(t)">{{ t.name }}{{ slotCount(t) ? '（' + slotCount(t) + ' 个结果槽位）' : '（没有结果槽位，接不住卡片）' }}{{ t.modules_ready ? '' : '（本空间未开通它依赖的模块）' }}</option></select><span v-if="cfg.enabled && !cfg.report_id" style="font-size:10px;color:var(--danger)">日报发的是<b>正式报告附件</b>：没选模板本期的日报<b>不会发送</b>（只在管理员收件箱里留一条原因）。</span></div>
        <span style="font-size:11px;color:var(--text-muted)">SMTP</span><input v-model="cfg.smtp_host" placeholder="smtp.company.com" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">端口</span><input v-model.number="cfg.smtp_port" type="number" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none;width:80px">
        <span style="font-size:11px;color:var(--text-muted)">账号</span><input v-model="cfg.smtp_user" placeholder="noreply@company.com" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">密码</span><input v-model="cfg.smtp_pass" type="password" placeholder="SMTP 密码" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">频率</span><div style="display:flex;gap:4px;align-items:center"><select v-model="cfg.period" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none"><option value="daily">每天</option><option value="weekly">每周</option><option value="monthly">每月</option></select><template v-if="cfg.period==='weekly'"><span style="font-size:10px">周</span><select v-model="cfg.weekdays" multiple style="padding:4px;border:1px solid var(--border);border-radius:4px;font-size:10px;background:var(--bg);color:var(--text);outline:none;width:120px;height:60px"><option value="0">周一</option><option value="1">周二</option><option value="2">周三</option><option value="3">周四</option><option value="4">周五</option><option value="5">周六</option><option value="6">周日</option></select></template><template v-if="cfg.period==='monthly'"><span style="font-size:10px">日</span><input v-model.number="cfg.monthday" type="number" min="1" max="28" style="width:45px;padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px;text-align:center;background:var(--bg);color:var(--text);outline:none"></template></div>
        <span style="font-size:11px;color:var(--text-muted)">时间</span><div style="display:flex;gap:4px;align-items:center"><input v-model.number="cfg.hour" type="number" min="0" max="23" style="width:45px;padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px;text-align:center;background:var(--bg);color:var(--text);outline:none"><span>:</span><input v-model.number="cfg.minute" type="number" min="0" max="59" style="width:45px;padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px;text-align:center;background:var(--bg);color:var(--text);outline:none"></div>
      </div>
      <div style="display:flex;gap:8px;justify-content:flex-end;align-items:center">
        <span v-if="msg" style="font-size:11px;flex:1" :style="{color:msg.includes('成功')?'var(--success)':msg.includes(\'失败\')?'var(--danger)':'var(--text-muted)'}">{{ msg }}</span>
        <button @click="test()" :disabled="testing" class="btn btn-sm btn-ghost">{{ testing?'发送中...':'' }}<template v-if="!testing"><span v-html="Icons.mail"></span> 测试</template></button>
        <button @click="save()" class="btn btn-sm btn-primary">${Icons.save} 保存</button>
      </div>
    </div>
  </div></div>`,
});

/* Share List Modal */
app.component('share-list-modal', {
  props: ['open'], emits: ['close'],
  data() { return { shares:[], loading:true, delArmId:null, copiedId:null }; },
  methods: {
    async load() { this.loading=true; try{this.shares=await fetch('/api/v1/shares/list').then(r=>r.json());}catch(e){this.shares=[];} this.loading=false; },
    nowStr() { var d=new Date(); function p(n){return n<10?'0'+n:''+n;} return d.getFullYear()+'-'+p(d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes())+':'+p(d.getSeconds()); },
    expiryText(s) { if(!s.expires_at) return '永久'; if(s.expires_at<this.nowStr()) return '已过期'; return s.expires_at.slice(0,10)+' 过期'; },
    expiryStyle(s) { if(!s.expires_at) return {color:'var(--success)',fontWeight:600}; if(s.expires_at<this.nowStr()) return {color:'var(--danger)',fontWeight:600}; return {color:'var(--text-dim)'}; },
    expiredCount() { var n=this.nowStr(); return this.shares.filter(s=>s.expires_at&&s.expires_at<n).length; },
    delClick(s) {
      if (this.delArmId===s.id) { this.delArmId=null; this.del(s); return; }
      this.delArmId=s.id; var self=this;
      setTimeout(function(){ if(self.delArmId===s.id) self.delArmId=null; }, 3000);
    },
    /* 🆕 2026-11-07 文件分享：删除端点与打开地址都按 `kind` 分 ——
       文件那条是 `/api/v1/file-shares/{sid}` + `/fs/{sid}`，卡片/整板是另一套。
       ⛔ 别再按 id 拼 `/shares/...`：文件分享会 404，而列表里看着一切正常。 */
    delUrl(s) { return s.kind==='file' ? '/api/v1/file-shares/'+s.id : '/api/v1/shares/'+s.id; },
    async del(s) { try{ await fetch(this.delUrl(s),{method:'DELETE'}); await this.load(); }catch(e){} },
    async clearExpired() {
      var n=this.nowStr();
      var expired=this.shares.filter(s=>s.expires_at&&s.expires_at<n);
      for (const s of expired) { try{ await fetch(this.delUrl(s),{method:'DELETE'}); }catch(e){} }
      await this.load();
    },
    kindText(k) { return k==='board'?'整板':k==='file'?'文件':'卡片'; },
    kindStyle(k) { return k==='board'?{color:'var(--primary)',background:'var(--primary-light)'}
      :k==='file'?{color:'#15803d',background:'#dcfce7'}
      :{color:'#b45309',background:'#fef3c7'}; },
    copy(s) { navigator.clipboard.writeText(location.origin+(s.url||'/share/'+s.id)); this.copiedId=s.id; var self=this; setTimeout(function(){ if(self.copiedId===s.id) self.copiedId=null; }, 2000); },
  },
  mounted() { this.load(); },
  watch: { open(v) { if(v)this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:620px;max-height:70vh"><h2><span class="h2-ico" v-html="Icons.share"></span> 分享管理 <span style="font-size:11px;font-weight:400;color:var(--text-dim)">{{ shares.length }} 条</span> <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div style="padding:0 18px 10px;display:flex;align-items:center;gap:8px;font-size:11px;color:var(--text-dim)">
      <span>链接无需登录即可访问，知道链接的人都能打开</span>
      <span style="flex:1"></span>
      <button v-if="expiredCount()" @click="clearExpired" style="font-size:10px;padding:3px 10px;border:1px solid var(--danger);color:var(--danger);background:none;border-radius:5px;cursor:pointer">清理 {{ expiredCount() }} 条已过期</button>
    </div>
    <div v-if="loading" style="text-align:center;padding:30px"><span class="spinner"></span></div>
    <div v-else style="overflow-y:auto;flex:1">
      <div v-if="!shares.length" style="text-align:center;padding:40px;color:var(--text-muted);font-size:13px">暂无分享记录，看板卡片、查询结果或「文件」屏里的文件点击「分享」即可创建</div>
      <div v-for="s in shares" :key="s.id" style="display:flex;align-items:center;padding:9px 10px;border-bottom:1px solid var(--border);gap:10px;font-size:11px">
        <span v-if="s.kind" style="flex-shrink:0;font-size:9px;padding:1px 7px;border-radius:8px;font-weight:600" :style="kindStyle(s.kind)">{{ kindText(s.kind) }}</span>
        <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="s.question">{{ s.question||(s.kind==='board'?'整板分享':'未命名卡片') }}</span>
        <span style="font-size:9px;color:var(--text-dim);flex-shrink:0">{{ s.created_at?.slice(0,10) }}</span>
        <span style="font-size:10px;flex-shrink:0" :style="expiryStyle(s)">{{ expiryText(s) }}</span>
        <button @click="copy(s)" title="复制链接" style="flex-shrink:0;font-size:10px;padding:3px 8px;border:1px solid;border-radius:5px;cursor:pointer" :style="{color:copiedId===s.id?'var(--success)':'var(--primary)',borderColor:copiedId===s.id?'var(--success)':'var(--primary)',background:'none'}">{{ copiedId===s.id?'已复制':'复制' }}</button>
        <button @click="delClick(s)" :title="delArmId===s.id?'确认删除':'删除'" style="flex-shrink:0;font-size:10px;padding:3px 8px;border:1px solid;border-radius:5px;cursor:pointer;font-weight:600" :style="delArmId===s.id?{color:'#fff',background:'var(--danger)',borderColor:'var(--danger)'}:{color:'var(--danger)',borderColor:'var(--danger)',background:'none'}">{{ delArmId===s.id?'确认删除':'删除' }}</button>
      </div>
    </div>
  </div></div>`,
});

/* Audit Log Modal */
app.component('audit-log-modal', {
  props: ['open'], emits: ['close'],
  data() { return { logs:[], loading:true, filter:'', actionTypes:[] }; },
  methods: {
    async loadActions() { try{this.actionTypes=await fetch('/api/v1/audit-log/actions').then(r=>r.json());}catch(e){this.actionTypes=[];} },
    async load() { this.loading=true; try{const url='/api/v1/audit-log?limit=200'+(this.filter?'&action='+this.filter:'');this.logs=await fetch(url).then(r=>r.json());}catch(e){} this.loading=false; },
    btnStyle(a) { return {padding:'2px 8px',fontSize:'10px',borderRadius:'12px',border:'1px solid var(--border)',cursor:'pointer',background:this.filter===a?'var(--primary)':'var(--bg)',color:this.filter===a?'#fff':'var(--text-muted)'}; },
    badgeStyle(action) { const t=this.actionTypes.find(a=>a.action===action); return t?{background:t.bg,color:t.fg}:{background:'#f5f5f4',color:'#78716c'}; },
    badgeText(action) { return action||'未知'; },
    /* P0-3：敏感命中的 detail 是结构化 JSON。原样吐出来在这一行里会被省略号截成
       `{"question":"…` —— 审计员看不到「命中了哪几列」。这里把它摊成一句话；
       其它 detail（含 RLS 那两类 JSON）**原样返回**，本批不改它们的呈现。 */
    detailText(d) {
      if (typeof d !== 'string' || d[0] !== '{') return d;
      try {
        const o = JSON.parse(d);
        if (!o) return d;
        // P0-2：被成本防护拦截。`estimated_rows` 可能是 null（拿不到估算就不拦，
        // 但审计里仍可能带上），未知就写「—」⛔ 别写成 0。
        if (o.blocked) {
          const rows = (o.estimated_rows == null) ? '—'
            : Number(o.estimated_rows).toLocaleString('en-US');
          const th = (o.threshold == null) ? '—'
            : Number(o.threshold).toLocaleString('en-US');
          return `成本防护已拦截：表 ${o.table || '—'} · 预计 ${rows} 行（阈值 ${th}）`;
        }
        if (!o.masked_columns) return d;
        const rules = o.rules ? [...new Set(Object.values(o.rules))].join('/') : '';
        const tables = (o.tables||[]).join('、') || '—';
        return `敏感命中：${o.masked_columns.join('、')}（${rules}）· ${o.row_count} 行 · 表 ${tables}`;
      } catch(e) { return d; }
    },
  },
  mounted() { this.loadActions(); this.load(); },
  watch: { open(v) { if(v){this.loadActions();this.load();} }, filter() { this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:680px;max-height:78vh"><h2><span class="h2-ico" v-html="Icons.history"></span> 操作日志 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:10px;flex-shrink:0">
      <button @click="filter=''" :style="btnStyle('')">全部</button>
      <button v-for="t in actionTypes" :key="t.action" @click="filter=t.action" :style="btnStyle(t.action)">{{ t.action }}<span style="font-size:8px;margin-left:2px;opacity:0.6">{{ t.count }}</span></button>
    </div>
    <div v-if="loading" style="text-align:center;padding:30px"><span class="spinner"></span></div>
    <div v-else style="overflow-y:auto;flex:1">
      <div v-if="!logs.length" style="text-align:center;padding:40px;color:var(--text-muted);font-size:13px">暂无日志</div>
      <div v-for="l in logs" :key="l.id" style="display:flex;align-items:center;padding:6px 10px;border-bottom:1px solid var(--border);gap:10px;font-size:11px">
        <span style="font-size:9px;color:var(--text-dim);flex-shrink:0;width:40px">{{ l.timestamp?.slice(11,19) }}</span>
        <span style="font-weight:500;flex-shrink:0;width:60px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ l.user }}</span>
        <span style="font-size:9px;padding:1px 6px;border-radius:8px;flex-shrink:0" :style="badgeStyle(l.action)">{{ badgeText(l.action) }}</span>
        <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text-muted)" :title="l.detail">{{ detailText(l.detail) }}</span>
      </div>
    </div>
  </div></div>`,
});

/* User Manage Modal */
app.component('user-manage-modal', {
  props: ['open'], emits: ['close'],
  data() { return { users:[], newUser:{username:'',password:'',tenant_id:'default',role:'viewer'}, loading:false, oldPw:'', newPw:'', pwMsg:'' }; },
  methods: {
    async loadUsers() { try{this.users=await fetch('/api/v1/admin/users').then(r=>r.json());}catch(e){} },
    async addUser() { const u=this.newUser; if(!u.username||!u.password)return; try{await fetch('/api/v1/admin/users',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(u)});this.newUser={username:'',password:'',tenant_id:'default',role:'viewer'};await this.loadUsers();Q.toast('用户已创建','success');}catch(e){Q.toast('创建失败','error');} },
    /* 两击删除（原为原生 confirm）：键 'user:'+uname，删的是账号这个「不可逆对象」⇒ 走两击。 */
    async delUser(uname) { if(!this.armDelete('user:'+uname))return; try{await fetch('/api/v1/admin/users/'+uname,{method:'DELETE'});await this.loadUsers();Q.toast('已删除','success');}catch(e){Q.toast('删除失败','error');} },
    async changeRole(uname, newRole) { try{await fetch('/api/v1/admin/users/'+uname,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({role:newRole})});await this.loadUsers();Q.toast('角色已更新','success');}catch(e){Q.toast('更新失败','error');} },
    async changePw() { if(!this.oldPw||!this.newPw){this.pwMsg='请填写新旧密码';return;} try{const r=await fetch('/api/v1/auth/password',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({old_password:this.oldPw,new_password:this.newPw})});const d=await r.json();this.pwMsg=r.ok?'✅ 密码已更新':'❌ '+(d.detail||'失败');if(r.ok){this.oldPw='';this.newPw='';}}catch(e){this.pwMsg='❌ 网络错误';} },
  },
  mounted() { this.loadUsers(); },
  watch: { open(v) { if(v)this.loadUsers(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:560px;max-height:80vh"><h2><span v-html="iuser"></span> 用户管理 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div style="display:flex;flex-direction:column;gap:12px;flex:1;overflow:hidden">
      <div style="background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:10px 14px">
        <div style="font-weight:600;font-size:12px;margin-bottom:6px;display:flex;justify-content:space-between;align-items:center"><span style="display:inline-flex;align-items:center;gap:4px"><span v-html="Icons.lock"></span> 修改密码</span><button @click="App.logout()" style="display:inline-flex;align-items:center;gap:4px;padding:4px 12px;border:1px solid var(--danger);border-radius:6px;background:none;color:var(--danger);cursor:pointer;font-size:11px">${Icons.close} 登出</button></div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          <input v-model="oldPw" type="password" placeholder="旧密码" autocomplete="off" style="padding:6px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none;width:140px">
          <input v-model="newPw" type="password" placeholder="新密码" autocomplete="new-password" style="padding:6px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none;width:140px">
          <button @click="changePw" style="padding:6px 14px;background:var(--primary);color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:12px">修改</button>
          <span v-if="pwMsg" style="font-size:11px" :style="{color:pwMsg.includes(\'✅\')?\'var(--success)\':\'var(--danger)\'}">{{ pwMsg }}</span>
        </div>
      </div>
      <div v-if="App.can(\'user_manage\')" style="background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:14px">
        <div style="font-weight:600;font-size:13px;margin-bottom:10px;display:flex;align-items:center;gap:4px"><span v-html="Icons.plus"></span> 新增用户</div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
          <div><label style="font-size:10px;color:var(--text-muted);display:block;margin-bottom:3px">用户名 *</label><input v-model="newUser.username" placeholder="登录账号" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--bg);color:var(--text);outline:none"></div>
          <div><label style="font-size:10px;color:var(--text-muted);display:block;margin-bottom:3px">密码 *</label><input v-model="newUser.password" type="password" placeholder="登录密码" autocomplete="new-password" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--bg);color:var(--text);outline:none"></div>
          <div><label style="font-size:10px;color:var(--text-muted);display:block;margin-bottom:3px">租户</label><input v-model="newUser.tenant_id" placeholder="default" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--bg);color:var(--text);outline:none"></div>
          <div><label style="font-size:10px;color:var(--text-muted);display:block;margin-bottom:3px">角色</label><select v-model="newUser.role" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--bg);color:var(--text);outline:none"><option value="admin">🔑 管理员 — 全部权限</option><option value="analyst">📊 分析师 — 语义层+看板+脱敏</option><option value="editor">✏️ 编辑者 — 查询+看板创建</option><option value="viewer">👁️ 查看者 — 仅查询+收藏（强制脱敏）</option></select></div>
        </div>
        <button @click="addUser" style="margin-top:10px;padding:7px 16px;background:var(--primary);color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:12px;font-weight:500">创建用户</button>
      </div>
      <div v-if="App.can(\'user_manage\')" style="flex:1;overflow-y:auto">
        <div style="font-weight:600;font-size:13px;margin-bottom:6px">用户列表 ({{ users.length }})</div>
        <div v-for="u in users" :key="u.username" style="display:flex;align-items:center;padding:8px 10px;border-bottom:1px solid var(--border);gap:10px;font-size:12px">
          <span style="font-size:16px">${Icons.user}</span>
          <span style="flex:1;font-weight:500">{{ u.username }}</span>
          <span style="font-size:10px;color:var(--text-dim)">@{{ u.tenant_id }}</span>
          <select @change="changeRole(u.username, $event.target.value)" :value="u.role" style="font-size:10px;padding:2px 6px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--text);outline:none;cursor:pointer"><option value="admin">🔑 管理员</option><option value="analyst">📊 分析师</option><option value="editor">✏️ 编辑者</option><option value="viewer">👁️ 查看者</option></select>
          <button v-if="u.username!=='admin'" class="user-del" :class="{'arm-on':delArm==='user:'+u.username}" @click="delUser(u.username)" :title="delArm==='user:'+u.username ? '再点一次确认删除' : '删除用户'"><span v-if="delArm==='user:'+u.username" class="arm-txt">确认删除</span><span v-else>${Icons.trash}</span></button>
        </div>
      </div>
    </div>
  </div></div>`,
});

/* Settings Modal */
app.component('settings-modal', {
  props: ['open'], emits: ['close'],
  /* `tab` 初值三选一：
     ① 交接字段（深链 `/?open=alert-channels` 写的）—— 组件是 `v-if` 建的 → 每次打开都新建；
     ② 只有 admin（非超管）能开且他唯一能用的是告警渠道那一屏，那就别让他先看一眼「无权限」提示
        （tab 条对他根本不渲染，他没有别处可点）；
     ③ 其余（超管 / 更低的角色）维持原行为 'llm'：超管落 LLM，低角色落那句 `set-notice` 提示。
     ⚠️ ①读走必须清掉（见 mounted），否则超管下一次从工具栏开设置也会停在告警渠道屏。 */
  data() { return { cfg:{}, loading:false, msg:'', testMsg:'', llmMsg:'', testing:false,
    tab: App.settingsTab || (App.can('system_config') && App.role !== 'super_admin' ? 'alerts' : 'llm'),
    poolDraft:[], poolTestBusy:false, poolSyncBusy:false, relOpen:false }; },
  computed: {
    isSA() { return App.role === 'super_admin'; },
    /* 前三个 tab 是**超管专属**的全局配置（读 `/api/v1/admin/config`），告警渠道是**租户级**的、
       admin 就能配（`PUT /channels/*` 要 admin+）。这个 computed 同时管两件事：
       ① 第 4 个 tab / 面板挂不挂载；② 非超管（= 只有 admin）要不要被送到那一屏（见 watch）。
       🔴 原先这个入口是工具栏按钮，门就是 `App.can('system_config')` —— 搬进 tab 条时**门必须跟着搬**，
       否则 admin 会连人带入口一起被 `v-if="isSA"` 挡在外面，相对按钮是功能倒退。 */
    canChannels() { return App.can('system_config'); },
    poolOkCount() { return this.poolDraft.filter(e => e._status === 'ok').length; },
    poolErrCount() { return this.poolDraft.filter(e => e._status === 'err').length; },
  },
  watch: {
    /* `App.can()` 读的 `roleLevel` 是异步的（根的 mounted 里 `loadRole()`；深链可能在它回来之前就把弹窗开了）。
       冷启动那一刻 `canChannels` 为假 → 落回 `tab='llm'` 的「无权限」提示。等角色到位后把他送到唯一能用的那屏。 */
    canChannels(v) { if (v && !this.isSA && this.tab !== 'alerts') this.tab = 'alerts'; },
  },
  async mounted() {
    App.settingsTab = '';                       // 交接完毕即清（见 data 注释）
    if (this.isSA) await this.load();
  },
  methods: {
    async load() { this.loading=true; try{const r=await fetch('/api/v1/admin/config');const d=await r.json();this.cfg=d.config||{};if(!this.cfg.db)this.cfg.db={db_type:'sqlite',db_host:'',db_port:'',db_user:'',db_pass:'',db_name:''};this.poolDraft=JSON.parse(JSON.stringify(this.cfg.llm_models||[]));this.poolDraft.forEach(e=>{e._expanded=false;if(e.last_test_ok===true){e._status='ok';e._msg='✅ 上次测试成功'+(e.last_test_msg?(': '+e.last_test_msg):'');}else if(e.last_test_ok===false){e._status='err';e._msg='❌ 上次测试失败'+(e.last_test_msg?(': '+e.last_test_msg):'');}else{e._status='idle';e._msg='';}});}catch(e){} this.loading=false; },
    async loadMasking() { this.maskLoading=true; try{const r=await fetch('/api/v1/masking/config'); this.maskConfig=await r.json(); const s=await fetch('/api/v1/schema').then(r=>r.json()); this.maskSchema=s.tables||[]; }catch(e){} this.maskLoading=false; },
    async setMaskRule(table, col, rule) {
      await fetch('/api/v1/masking/config', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({table,column:col,rule}) });
      if (!this.maskConfig[table]) this.maskConfig[table] = {};
      if (rule) this.maskConfig[table][col] = rule; else delete this.maskConfig[table][col];
    },
    async save() { this.loading=true;this.msg=''; try{var p=this.cfg;p.llm_models=this.poolDraft;const r=await fetch('/api/v1/admin/config',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)});const d=await r.json();this.msg=r.ok?('✅ '+(d.note||'已保存，模型/数据库配置立即生效')):'❌ '+(d.detail||'保存失败');}catch(e){this.msg='❌ 网络错误'} this.loading=false; },
    // 成功**刻意不弹提示**（2026-09-27 用户拍板去掉）：浏览器自己的下载条/气泡会出来，
    // 而「下载真的落地了」只有它知道 —— JS 能确认的只到 a.click() 被触发为止，
    // 说「已下载」是一句我们没资格下的断言。失败则**必须留**：非 2xx 时压根不触发下载，
    // 浏览器一个弹窗都不会有，那句 toast 是唯一信号（见 tests/test_admin_backup_ui_gate.py）。
    // ⚠️ revokeObjectURL 走 setTimeout(…,0) 而不是紧跟在 a.click() 后面 —— 立刻回收在某些
    // 浏览器里会把还没接手的下载掐掉；推到下一个任务就足够安全，而 blob 只有 ~100K。
    async backupAll() { try{const r=await fetch('/api/v1/admin/backup'); if(!r.ok){ const d=await r.json().catch(()=>({})); Q.toast('备份失败：'+(d.detail||r.status),'error'); return; } const blob=await r.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='nl2sql_backup_'+new Date().toISOString().slice(0,10)+'.zip';a.click();setTimeout(()=>URL.revokeObjectURL(url),0);}catch(e){Q.toast('备份失败','error');} },
    /* 原为原生 confirm（在 input.onchange 里，选完文件才弹）；已删 ⇒ 选完文件直接恢复。
       后果改由工具栏上的常驻警示承担（见模板 .set-restore-warn），不是就此静默。 */
    restoreAll() { const input=document.createElement('input');input.type='file';input.accept='.zip';input.onchange=async()=>{const f=input.files[0];if(!f)return;const form=new FormData();form.append('file',f);try{const r=await fetch('/api/v1/admin/restore',{method:'POST',body:form});const d=await r.json();if(r.ok){Q.toast('已恢复 '+d.restored.length+' 个文件，请重启服务','success');}else{Q.toast('恢复失败：'+(d.detail||'未知错误'),'error');}}catch(e){Q.toast('恢复失败','error');}};input.click();},
    async testLLM() { this.testing=true;this.llmMsg='测试中...'; try{const r=await fetch('/api/v1/admin/test-llm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(this.cfg)});const d=await r.json();if(!r.ok){this.llmMsg='❌ '+(d.detail||'失败');return;}this.llmMsg=d.ok?'✅ 成功! 响应: '+d.response:'❌ '+ (d.error||'失败');}catch(e){this.llmMsg='❌ 网络错误'} this.testing=false; },
    async testConnection() { this.testing=true;this.testMsg='测试中...'; try{const r=await fetch('/api/v1/admin/test-db',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({db:this.cfg.db})});const d=await r.json();if(!r.ok){this.testMsg='❌ '+(d.detail||'失败');return;}const cnt=d.list_mode==='databases'?(d.databases||[]).length:(d.tables||[]).length;this.testMsg=d.ok?('✅ 连接成功! '+cnt+(d.list_mode==='databases'?' 个库':' 表')):'❌ '+(d.error||'失败')+(d.url?' ['+d.url+']':'');}catch(e){this.testMsg='❌ 网络错误'} this.testing=false; },
    isSQLite() { return (this.cfg.db||{}).db_type==='sqlite'; },
    dbPreview() { const d=this.cfg.db||{}; if(!d.db_type)return ''; if(d.db_type==='sqlite')return d.db_name?'sqlite:///'+d.db_name:''; const dr={mysql:'pymysql',postgresql:'psycopg2',oracle:'oracledb',mssql:'pyodbc'}[d.db_type]||''; const p=dr?d.db_type+'+'+dr:d.db_type; var parts=[]; if(d.db_user)parts.push(d.db_user+(d.db_pass?':***':'')+'@'); if(d.db_host)parts.push(d.db_host); if(d.db_port)parts.push(':'+d.db_port); if(d.db_name)parts.push('/'+d.db_name); return parts.length>0?p+'://'+parts.join(''):p+'://'; },
    async loadUsers() { try{this.users=await fetch('/api/v1/admin/users').then(r=>r.json());}catch(e){} },
    async addUser() { const u=this.newUser; if(!u.username||!u.password)return; try{await fetch('/api/v1/admin/users',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(u)});this.newUser={username:'',password:'',tenant_id:'default',role:'user'};await this.loadUsers();Q.toast('用户已创建','success');}catch(e){Q.toast('创建失败','error');} },
    /* 🔴 当前**没有入口**：用户管理早已独立成 `user-manage-modal`（有自己的一份、已改两击），
       这个 settings-modal 里的同名方法是死代码。同上：不删、也不再留原生 confirm。 */
    async delUser(uname) { if(!this.armDelete('user:'+uname))return; try{await fetch('/api/v1/admin/users/'+uname,{method:'DELETE'});await this.loadUsers();Q.toast('已删除','success');}catch(e){Q.toast('删除失败','error');} },
    poolAdd() { this.poolDraft.push({ key:'', name:'', provider:'openai', model:'', base_url:'', api_key:'', enabled:true, as_main:true, priority:this.poolDraft.length, tags:[], agent_id:'', access_key:'', secret_key:'', sign_method:'HMAC-SHA256', callback_url:'', app_id:'', authorization:'', dify_inputs:'', last_test_ok:null, last_test_msg:'', last_test_at:'', _expanded:true, _status:'idle', _msg:'' }); },
    toggleLightTag(e) { const tags = Array.isArray(e.tags) ? e.tags : (e.tags = []); const idx = tags.indexOf('light'); if (idx >= 0) tags.splice(idx, 1); else tags.push('light'); },
    /* 原为池子为空时的原生 confirm；已删（非删除类确认直接执行）。那句「只追加不覆盖，同名手动条目保留」
       本来就在按钮的 :title 里（见模板的「从智能提取同步」）。 */
    async poolSync() {
      this.poolSyncBusy = true;
      try {
        const r = await fetch('/api/v1/admin/sync-extraction-models', { method:'POST' });
        const d = await r.json();
        if (!r.ok) { Q.toast('❌ '+(d.detail||'同步失败'), 'error'); return; }
        await this.load();
        Q.toast(`✅ 已同步 ${d.synced} 个模型（新增 ${d.added}）`, 'success');
      } catch(e) { Q.toast('❌ 网络错误', 'error'); }
      this.poolSyncBusy = false;
    },
    /* 两击删除：**统一到 app.mixin 的单武装键**。原来这里是逐条目一套 `_confirmDel` + 3s 定时器，
       与全站其余删除钮长得不一样（能同时亮两行、撤防时间也不同）⇒ 一并收编。
       键用下标 `'pool:'+i`：重排与删除都会让下标错位，所以那两处必须显式撤防（见下两处）。 */
    poolRemove(i) {
      if (!this.poolDraft[i]) return;
      if (!this.armDelete('pool:' + i)) return;
      this.poolDraft.splice(i, 1);
      this.poolRenumber();
    },
    /* 保留这个包一层的入口：`poolMove` / `_poolTestEntry` 只认条目对象，不该知道武装键长什么样。 */
    poolDisarmDel(e) {
      if (!e) return;
      const i = this.poolDraft.indexOf(e);
      if (this.delArm === 'pool:' + i) this.disarmDelete();
    },
    poolRenumber() { this.poolDraft.forEach(function(e,i){ e.priority=i; }); },
    poolMove(i, dir) {
      const j = i + dir;
      if (j<0 || j>=this.poolDraft.length) return;
      const arr = this.poolDraft;
      this.poolDisarmDel(arr[i]); this.poolDisarmDel(arr[j]);
      const t = arr[i]; arr[i] = arr[j]; arr[j] = t;
      this.poolRenumber();
    },
    async _poolTestEntry(e) {
      // 接收条目对象而非下标：并发测试全部时删除/移动行也不会错位。
      if (!e || !(e.model||'').trim()) return false;
      this.poolDisarmDel(e);
      e._status='testing'; e._msg='测试中...';
      let at = '';
      try {
        const r = await fetch('/api/v1/admin/test-llm', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ entry: e }) });
        const d = await r.json();
        if (!r.ok) { e._status='err'; e._msg='❌ '+(d.detail||'失败'); }
        else if (d.ok) { e._status='ok'; e._msg='✅ 成功! 响应: '+((d.response||'').trim().slice(0,40)||'(空)'); }
        else { e._status='err'; e._msg='❌ '+(d.error||'失败'); }
        if (d.at) at = d.at;
      } catch(err) { e._status='err'; e._msg='❌ 网络错误'; }
      // 后端已持久化 last_test_*，这里同步到草稿，保存时双路径兜底；
      // 时间戳优先取后端 ISO（与持久化一致），无则本地时间
      e.last_test_ok = e._status === 'ok';
      e.last_test_msg = (e._msg||'').replace(/^[✅❌]\s*/, '').slice(0,200);
      e.last_test_at = at || new Date().toLocaleString();
      return e._status === 'ok';
    },
    poolTest(i) { return this._poolTestEntry(this.poolDraft[i]); },
    async poolTestAll() {
      if (!this.poolDraft.length) return Q.toast('暂无池内模型', 'error');
      this.poolTestBusy = true;
      const list = this.poolDraft.filter(e => e && (e.model||'').trim());
      const CONCURRENCY = 3;  // 每批 3 个并行，批间串行；比全量并发稳，比逐个快
      let ok = 0, err = 0;
      for (let s = 0; s < list.length; s += CONCURRENCY) {
        const batch = list.slice(s, s + CONCURRENCY);
        const rs = await Promise.all(batch.map(e => this._poolTestEntry(e)));
        rs.forEach(v => { if (v) ok++; else err++; });
      }
      this.poolTestBusy = false;
      Q.toast(`✅ ${ok} 通过 · ${err} 失败`, err ? 'error' : 'success');
    },
    poolStatusCls(e) { return e._status === 'testing' ? 'testing' : (e._status === 'ok' ? 'ok' : (e._status === 'err' ? 'err' : 'idle')); },
    poolStatusTitle(e) { return e._status === 'testing' ? '测试中…' : (e._status === 'ok' ? ('最近测试成功'+(e.last_test_at?(' @ '+e.last_test_at):'')) : (e._status === 'err' ? ('最近测试失败'+(e.last_test_at?(' @ '+e.last_test_at):'')) : '未测试')); },
  },
  /* 尺寸与「数据地图」「语义层配置」同一组数（用户要求三处一致）：`width:96vw;max-width:1440px;height:90vh`。
     内联 style 覆盖 `.settings-box`（app.css:920 的 `max-width:960px;width:94%`）与 `.modal-box` 的
     `max-height:84vh` —— ⛔ 别去改 app.css（爬虫样式那条红线），要调就跟另外两处一起调。
     高度可以给死：`.set-body` 本身就是 `flex:1;overflow-y:auto`，内容在这层内部滚动。 */
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box settings-box" style="width:96vw;max-width:1440px;height:90vh;max-height:90vh">
    <div class="modal-head">
      <h2><span class="h2-ico" v-html="Icons.settings"></span> 系统设置</h2>
      <button class="modal-close" @click="$emit('close')">✕</button>
    </div>
    <!-- 整条 tab 只对超管露面（前三个是他专属的全局配置）。admin 只有「告警渠道」一屏可用，
        给他一条**只剩一个 tab 的 tab 条**会是一根通栏下划线，像坏了的标题栏 —— 索性不渲染，
        由下面 tab 的初值直接把他送到那一屏（见 data / watch）。 -->
    <div v-if="isSA" class="set-tabs">
      <button class="set-tab" :class="{active: tab==='llm'}" @click="tab='llm'"><span v-html="Icons.brain"></span> LLM</button>
      <button class="set-tab" :class="{active: tab==='db'}" @click="tab='db'"><span v-html="Icons.connection"></span> 默认连接</button>
      <button class="set-tab" :class="{active: tab==='other'}" @click="tab='other'"><span v-html="Icons.sliders"></span> 高级</button>
      <button v-if="canChannels" class="set-tab" :class="{active: tab==='alerts'}" @click="tab='alerts'"><span v-html="Icons.alert"></span> 告警渠道</button>
    </div>
    <div class="set-body">
      <!-- 告警渠道**刻意放在 loading 闸之前**：loading 是超管那份 /admin/config 的加载态，
           而这一屏读的是 /alerts/channels（自己管自己的 loading）。放闸后面的话，超管在告警渠道屏
           点一下底部「保存配置」就会把整屏换成 spinner —— 面板被卸载重建，编辑到一半的表单直接没了。
           ⚠️ 模板里是 JS 模板字符串，注释内**不能出现反引号**，会把字符串提前闭合。 -->
      <div v-if="tab==='alerts' && canChannels" style="display:flex;flex-direction:column;min-height:100%"><alert-channel-panel /></div>
      <div v-else-if="loading" class="set-loading"><span class="spinner"></span></div>
      <template v-else>
        <div v-if="!isSA" class="set-notice">
          <span v-html="Icons.lock"></span>
          <div class="set-notice-text">LLM / 默认连接 / 高级 等<strong>系统全局配置</strong>由超级管理员统一维护（改动会跨空间热生效），当前账号仅可在此使用底部空间工具（数据源 / 脱敏 / 推送 / 分享 / 快捷键）。</div>
        </div>
        <div v-else-if="tab==='llm'">
          <div class="set-card">
            <div class="set-card-title"><span v-html="Icons.key"></span> API 连接</div>
            <div class="set-grid cols-3">
              <div class="set-field"><label>Provider</label><select v-model="cfg.llm_provider"><option value="openai">OpenAI / 兼容</option><option value="anthropic">Anthropic</option></select></div>
              <div class="set-field"><label>Base URL</label><input v-model="cfg.openai_base_url" placeholder="https://api.openai.com/v1"></div>
              <!-- 🔴 密钥已迁到「平台配置」（加密落库、永不回显）。⛔ 别在这里留一个能点、
                   实际被旧端点忽略的输入框（V4b 起 _ALLOWED_FIELDS 已不含它）。
                   ⚠️ 模型池条目自带的 key **优先于**平台配置的 key —— 这句必须写出来，
                   否则"改了没生效"会被归因成平台配置坏了。 -->
              <div class="set-field"><label>API Key</label>
                <div style="font-size:12px;line-height:1.6;color:var(--text-dim)">已迁到 <a href="/user?tab=config">平台配置 → 模型与生成 → 模型接入</a>（加密落库、不回显）。⚠️ 模型池条目自带的 Key 优先于它。</div>
              </div>
            </div>
            <button class="btn btn-ghost set-test-btn" @click="testLLM" :disabled="testing"><span v-html="testing?Icons.radar:Icons.test"></span> 测试 LLM 连接</button>
            <div v-if="llmMsg" class="set-msg" :class="llmMsg.includes('✅')?'ok':llmMsg.includes('测试中')?'warn':'err'">{{ llmMsg }}</div>
          </div>
          <div class="set-card">
            <div class="set-card-title"><span v-html="Icons.model"></span> 模型选择</div>
            <div class="set-grid">
              <div class="set-field"><label>主模型（NL2SQL 生成）</label><input v-model="cfg.sql_gen_model" placeholder="如 gpt-4o / claude-sonnet-5"></div>
              <div class="set-field"><label>轻量模型 <span style="font-size:10px;color:var(--text-dim)">（池内无 tag=light 时兜底）</span></label><input v-model="cfg.light_model" placeholder="用于轻量任务"></div>
            </div>
          </div>
          <div class="set-card" v-if="isSA">
            <div class="set-card-title">
              <span v-html="Icons.model"></span> 模型池（按优先级故障切换）
              <span v-if="poolDraft.length" class="pool-summary">
                <span>{{ poolDraft.length }} 个模型</span>
                <span v-if="poolOkCount||poolErrCount"><span class="pool-num ok">{{ poolOkCount }} 通过</span><span style="opacity:.5"> · </span><span class="pool-num err">{{ poolErrCount }} 失败</span></span>
              </span>
              <span style="margin-left:auto;display:inline-flex;gap:6px">
                <button class="btn btn-sm" @click="poolSync" :disabled="poolSyncBusy" title="把智能提取-模型配置中的模型合并进池子（只追加不覆盖，同名手动条目保留）"><span v-html="poolSyncBusy?Icons.radar:Icons.sync"></span> {{ poolSyncBusy?'同步中…':'从智能提取同步' }}</button>
                <button class="btn btn-sm" @click="poolTestAll" :disabled="poolTestBusy||!poolDraft.length"><span v-html="poolTestBusy?Icons.radar:Icons.test"></span> {{ poolTestBusy?'测试中…':'测试全部' }}</button>
                <button class="btn btn-sm pool-add-btn" @click="poolAdd"><span v-html="Icons.plusBold"></span> 添加模型</button>
              </span>
            </div>
            <div style="font-size:11px;color:var(--text-dim);margin:-6px 0 10px">模型开关=整体启停，主/轻开关独立控制参与哪条链路；按优先级依次尝试，失败模型冷却后自动恢复；池空回退规则见下方「模型调用关系」</div>
            <div v-if="!poolDraft.length" class="empty-state" style="margin:0">暂无池内模型 —— 回退规则见下方「模型调用关系」</div>
            <div v-for="(e,i) in poolDraft" :key="e.key||i" class="pool-entry" :class="{open:e._expanded}">
              <div class="pool-row" @click="e._expanded=!e._expanded" :title="e._expanded?'收起编辑区':'展开编辑区'">
                <span class="pool-status" :class="poolStatusCls(e)" :title="poolStatusTitle(e)"></span>
                <span class="pool-name">{{ e.name||'(未命名)' }}</span>
                <span class="pool-model">{{ e.model }}</span>
                <span class="pool-badge">{{ e.provider }}</span>
                <span class="pool-toggles" @click.stop>
                  <label class="pool-tg" :class="e.enabled?'on':'off'" title="模型开关（总开关）：关=整体停用，主/轻链路都不参与；开=按下方主/轻开关参与对应链路">
                    <input type="checkbox" v-model="e.enabled"><span class="slider"></span>
                    <span class="pool-tg-label">{{ e.enabled?'启用':'停用' }}</span>
                  </label>
                  <span class="pool-badge on" v-if="e.as_main" title="主模型：参与 SQL/知识库主链路故障切换">主</span>
                  <span class="pool-badge lite" v-if="(e.tags||[]).includes('light')" title="轻量：参与轻量任务（洞察/追问/评分/自检）">轻</span>
                </span>
                <span class="pool-prio">#{{ i+1 }}</span>
                <span class="pool-actions" @click.stop>
                  <button class="btn btn-sm pool-arr" @click="poolMove(i,-1)" :disabled="i===0" title="提升优先级"><span v-html="Icons.chevUp"></span></button>
                  <button class="btn btn-sm pool-arr" @click="poolMove(i,1)" :disabled="i===poolDraft.length-1" title="降低优先级"><span v-html="Icons.chevDown"></span></button>
                  <button class="btn btn-sm pool-test" @click="poolTest(i)" :disabled="e._status==='testing'"><span v-html="e._status==='testing'?Icons.radar:Icons.test"></span> {{ e._status==='testing'?'测试中…':'测试' }}</button>
                  <button class="btn btn-sm pool-del" :class="{'arm-on':delArm==='pool:'+i}" @click="poolRemove(i)" :title="delArm==='pool:'+i?'再点一次确认删除':'删除模型'"><span v-if="delArm==='pool:'+i" class="arm-txt">确认删除</span><template v-else><span v-html="Icons.trash"></span> 删除</template></button>
                </span>
                <span class="pool-chev" v-html="e._expanded?Icons.chevronDown:Icons.chevronRight"></span>
              </div>
              <div v-if="e._expanded" class="pool-detail">
                <div class="set-grid cols-3">
                  <div class="set-field"><label>名称</label><input v-model="e.name" placeholder="如：DeepSeek 备机"></div>
                  <div class="set-field"><label>Provider</label><select v-model="e.provider"><option value="openai">OpenAI / 兼容</option><option value="anthropic">Anthropic</option><option value="ollama">Ollama</option><option value="poweragent">PowerAgent</option><option value="dify">Dify</option><option value="fastgpt">FastGPT</option></select></div>
                  <div class="set-field"><label>模型名</label><input v-model="e.model" placeholder="如 deepseek-v4-flash"></div>
                  <div class="set-field"><label>Base URL</label><input v-model="e.base_url" placeholder="留空 = 上方 API 连接"></div>
                  <div class="set-field"><label>API Key</label><input v-model="e.api_key" type="password" placeholder="存量显示 ***，留空保留原 Key"></div>
                  <div style="display:flex;gap:14px;flex-wrap:wrap">
                    <div class="set-field" style="flex:1;min-width:116px"><label>主模型开关</label>
                      <div style="display:flex;align-items:center;gap:5px;white-space:nowrap">
                        <label class="toggle" title="开=参与 SQL/知识库主链路故障切换；关=不参与主链路（若勾选轻量，仍服务轻量任务）"><input type="checkbox" v-model="e.as_main"><span class="slider"></span></label>
                        <span style="font-size:11px;color:var(--text-muted)">{{ e.as_main?'参与主链路':'不参与主链路' }}</span>
                      </div>
                    </div>
                    <div class="set-field" style="flex:1;min-width:116px"><label>轻量模型开关</label>
                      <div style="display:flex;align-items:center;gap:5px;white-space:nowrap">
                        <label class="toggle" title="开=参与轻量任务（洞察解读/追问/评分/自检）；关=不参与轻量任务"><input type="checkbox" :checked="(e.tags||[]).includes('light')" @change="toggleLightTag(e)"><span class="slider"></span></label>
                        <span style="font-size:11px;color:var(--text-muted)">{{ (e.tags||[]).includes('light')?'参与轻量':'不参与轻量' }}</span>
                      </div>
                    </div>
                  </div>
                </div>
                <div v-if="e.provider==='poweragent'" class="set-grid cols-3 pool-custom-fields">
                  <div class="set-field"><label>Agent ID</label><input v-model="e.agent_id" placeholder="PowerAgent agentId"></div>
                  <div class="set-field"><label>Access Key</label><input v-model="e.access_key" type="password" placeholder="存量显示 ***"></div>
                  <div class="set-field"><label>Secret Key</label><input v-model="e.secret_key" type="password" placeholder="存量显示 ***"></div>
                </div>
                <div v-else-if="e.provider==='fastgpt'" class="set-grid cols-3 pool-custom-fields">
                  <div class="set-field"><label>App ID</label><input v-model="e.app_id" placeholder="FastGPT appId"></div>
                  <div class="set-field"><label>Authorization</label><input v-model="e.authorization" type="password" placeholder="存量显示 ***"></div>
                </div>
                <div v-else-if="e.provider==='dify'" class="set-grid cols-3 pool-custom-fields">
                  <div class="set-field"><label>Authorization</label><input v-model="e.authorization" type="password" placeholder="存量显示 ***"></div>
                  <div class="set-field" style="grid-column:span 2"><label>Dify Inputs 模板（<code>&#123;&#123;content&#125;&#125;</code> 占位）</label><textarea v-model="e.dify_inputs" rows="3" placeholder="如 {&quot;question&quot;:&quot;&#123;&#123;content&#125;&#125;&quot;} 或 [{&quot;key&quot;:&quot;question&quot;,&quot;val&quot;:&quot;&#123;&#123;content&#125;&#125;&quot;}]"></textarea></div>
                </div>
                <div v-if="e._msg" class="set-msg" :class="e._msg.includes('✅')?'ok':e._msg.includes('测试中')?'warn':'err'" style="margin-top:8px">{{ e._msg }}</div>
              </div>
            </div>
          </div>
          <div class="set-card" style="margin-bottom:0">
            <div class="set-card-title" @click="relOpen=!relOpen" style="cursor:pointer;margin-bottom:0" :title="relOpen?'收起':'展开模型调用关系'">
              <span v-html="Icons.info"></span> 模型调用关系
              <span v-html="relOpen?Icons.chevronDown:Icons.chevronRight" style="margin-left:auto;color:var(--text-dim)"></span>
            </div>
            <div v-if="relOpen" class="rel-flow" style="margin-top:var(--sp-md)">
              <div class="rel-row">
                <span class="rel-label">SQL 问答</span>
                <span class="rel-arrow">生成/修复/解释 SQL →</span>
                <span class="rel-pill pool">模型池 · 优先级 1→2→…</span>
                <span class="rel-arrow">全部失败 / 池空 →</span>
                <span class="rel-pill main">主模型（API 连接）</span>
              </div>
              <div class="rel-row">
                <span class="rel-label">知识库问答</span>
                <span class="rel-arrow">回答生成 →</span>
                <span class="rel-pill pool">模型池 · 优先级 1→2→…</span>
                <span class="rel-arrow">全部失败 / 池空 →</span>
                <span class="rel-pill lite">轻量模型</span>
              </div>
              <div class="rel-row">
                <span class="rel-label">轻量任务</span>
                <span class="rel-arrow">洞察 / 追问 / 评分 / 自检… →</span>
                <span class="rel-pill pool">模型池 · 仅 tag=light</span>
                <span class="rel-arrow">全部失败 / 池空 →</span>
                <span class="rel-pill lite">轻量模型</span>
              </div>
            </div>
          </div>
        </div>
        <!-- min-height:100% = 至少铺满 set-body 的可见高度；内容超出时照常长高并滚动。
             三个「内容少」的 tab（默认连接 / 高级 / 告警渠道）都套这一条。
             🔴 注释里绝不能出现反引号（模板串会当场被截断）。 -->
        <div v-else-if="tab==='db'" style="display:flex;flex-direction:column;min-height:100%">
          <div class="set-notice">
            <span v-html="isSA ? Icons.connection : Icons.lock"></span>
            <div class="set-notice-text" v-if="isSA">默认连接是查询页「数据源」下拉选择<strong>默认数据库</strong>时的兜底。日常接入多个数据库，请使用<strong>数据源管理</strong>——可新建、切换、勾选参与问答的库。</div>
            <div class="set-notice-text" v-else>默认连接是全局<strong>兜底数据库</strong>，由超级管理员统一维护，当前账号<strong>仅可查看、不可修改</strong>。本空间自己的数据源请通过<strong>数据源管理</strong>接入。</div>
            <button v-if="App.can('system_config')" class="btn btn-sm btn-primary" @click="App.settingsOpen=false;App.datasourceOpen=true"><span v-html="Icons.database"></span> 打开数据源管理</button>
          </div>
          <!-- 铺满：弹窗 90vh 后内容少的那几屏只剩上半屏、下面一大片空 ⇒ 末张卡 flex:1 把剩余高度吃掉
               （边距置 0，否则 100% + 12px 会凭空多出一条滚动）。⛔ 不代表内容变多，字段仍顶部对齐。 -->
          <div class="set-card" style="flex:1;margin-bottom:0">
            <div class="set-card-title"><span v-html="Icons.key"></span> 默认连接信息 <span v-if="!isSA" class="set-badge-warn"><span v-html="Icons.lock"></span> 仅超级管理员可修改</span></div>
            <div class="set-grid cols-3">
              <div class="set-field"><label>类型</label><select v-model="cfg.db.db_type" :disabled="!isSA"><option value="sqlite">SQLite</option><option value="mysql">MySQL</option><option value="postgresql">PostgreSQL</option><option value="oracle">Oracle</option><option value="mssql">MSSQL（需装 pyodbc）</option></select></div>
              <div class="set-field" v-if="!isSQLite()"><label>主机</label><input v-model="cfg.db.db_host" placeholder="localhost" :disabled="!isSA"></div>
              <div class="set-field" v-if="!isSQLite()"><label>端口</label><input v-model="cfg.db.db_port" placeholder="3306" :disabled="!isSA"></div>
              <div class="set-field" v-if="!isSQLite()"><label>用户名</label><input v-model="cfg.db.db_user" :disabled="!isSA"></div>
              <div class="set-field" v-if="!isSQLite()"><label>密码</label><input v-model="cfg.db.db_pass" type="password" :disabled="!isSA"></div>
              <div class="set-field"><label>{{ isSQLite()?'文件路径':'数据库名' }}</label><input v-model="cfg.db.db_name" :placeholder="isSQLite()?'/path/to/db.sqlite':'留空 = 整台服务器'" :disabled="!isSA"></div>
            </div>
            <div class="set-field" style="margin-top:12px"><label>连接串预览</label><input :value="dbPreview()" disabled></div>
            <button class="btn btn-ghost set-test-btn" @click="testConnection" :disabled="testing || !isSA"><span v-html="testing?Icons.radar:Icons.test"></span> 测试连接</button>
            <div v-if="testMsg" class="set-msg" :class="testMsg.includes('✅')?'ok':testMsg.includes('测试中')?'warn':'err'">{{ testMsg }}</div>
          </div>
        </div>
        <div v-else-if="tab==='other'" style="display:flex;flex-direction:column;min-height:100%">
          <div class="set-card">
            <div class="set-card-title"><span v-html="Icons.vector"></span> Embedding</div>
            <div class="set-grid">
              <div class="set-field"><label>Provider</label><select v-model="cfg.embedding_provider"><option value="local">本地</option><option value="openai">OpenAI</option></select></div>
              <div class="set-field"><label>Model <span class="set-badge-warn"><span v-html="Icons.warning"></span> 改后重启</span></label><input v-model="cfg.embedding_model"></div>
            </div>
          </div>
          <div class="set-card" style="flex:1;margin-bottom:0">
            <div class="set-card-title"><span v-html="Icons.zap"></span> 缓存与性能</div>
            <div class="set-grid cols-4">
              <div class="set-field"><label>语义缓存</label><select v-model="cfg.cache_enabled"><option value="true">启用</option><option value="false">禁用</option></select></div>
              <div class="set-field"><label>相似度</label><input v-model="cfg.cache_similarity_threshold"></div>
              <div class="set-field"><label>超时 (s)</label><input v-model="cfg.sql_timeout"></div>
              <div class="set-field"><label>最大行数</label><input v-model="cfg.max_result_rows" type="number" min="1" max="500"></div>
            </div>
          </div>
        </div>
      </template>
    </div>
    <div class="set-toolbar">
      <button class="btn btn-sm btn-primary" @click="App.settingsOpen=false;App.datasourceOpen=true"><span v-html="Icons.database"></span> 数据源管理</button>
      <span class="set-toolbar-sep"></span>
      <button class="btn btn-sm btn-ghost" @click="App.maskConfigOpen=true"><span v-html="Icons.lock"></span> 脱敏与分级</button>
      <!-- 行级权限：与「脱敏与分级」同层同字号（同属数据安全簇）。
           ⚠️ 不按角色隐藏按钮 —— 读策略是 60 级；写是 100 级，弹层里用 can('system_config') 灰掉保存。
           🔴 本段在 JS 模板字符串里，绝不能出现反引号（会提前闭合模板串）—— 我刚犯过一次。 -->
      <button class="btn btn-sm btn-ghost" @click="App.rlsOpen=true"><span v-html="Icons.shield"></span> 行级权限</button>
      <button class="btn btn-sm btn-ghost" @click="App.emailScheduleOpen=true"><span v-html="Icons.mail"></span> 推送</button>
      <button class="btn btn-sm btn-ghost" @click="App.shareListOpen=true"><span v-html="Icons.share"></span> 分享</button>
      <!-- v0.93.2：这里原先是「告警渠道」按钮（已上移成第 4 个 tab），快捷键从 tab 挪下来补这个位。
           刻意**不套权限门** —— 纯静态的按键说明，全员可看；旁边三个空间工具也都没门。 -->
      <button class="btn btn-sm btn-ghost" @click="App.shortcutsOpen=true"><span v-html="Icons.keyboard"></span> 快捷键</button>
      <!-- 备份/恢复 = **超管专属**（后端两个端点 2026-09-26 收成 _require_super_admin）。
           它们整份读写的是**平台空间 data/default**（不是「当前租户」的目录），restore 收尾
           还会清掉**全部租户**的 LRU 缓存 ⇒ 门必须与后端同档，否则 admin 点一下是后端 403 +
           界面报「备份失败」，成了我们自己的假故障。
           ⚠️ 分隔符**一起门**，不然 admin 那里会留一根悬空竖线。
           🔴 本段是 JS 模板字符串里的 HTML 注释，**绝不能出现反引号**（会把模板串提前闭合）——
           我刚写这行时犯过一次，真编模板的用例当场打红。 -->
      <span v-if="isSA" class="set-toolbar-sep"></span>
      <button v-if="isSA" class="btn btn-sm btn-ghost" @click="backupAll()"><span v-html="Icons.backup"></span> 备份</button>
      <button v-if="isSA" class="btn btn-sm btn-ghost" @click="restoreAll()"><span v-html="Icons.restore"></span> 恢复</button>
      <!-- 原 confirm「恢复将覆盖当前全部配置数据」已删（非删除类确认直接执行）；后果改为常驻警示。
           🔴 位置是硬约束：必须排在「恢复」**之后**。tests/test_admin_backup_ui_gate.py 钉着
           「备份按钮的紧邻前一个元素兄弟必须是 set-toolbar-sep」⇒ 插在分隔符与备份之间会打红。 -->
      <span v-if="isSA" class="set-restore-warn">恢复会覆盖当前全部配置数据，请先点「备份」</span>
    </div>
    <div v-if="isSA" class="set-footer">
      <div class="set-msg" :class="msg&&msg.includes('✅')?'ok':msg&&msg.includes('❌')?'err':''">{{ msg }}</div>
      <button class="btn btn-primary" @click="save" :disabled="loading"><span v-html="Icons.save"></span> 保存配置</button>
    </div>
  </div></div>`,
});

/* Shortcuts Modal — v0.93.2：原先它是「系统配置」弹窗的第 4 个 tab，这次把那一格让给「告警渠道」，
   快捷键降到工具栏（`.set-toolbar` 里原「告警渠道」按钮那一位）另开一个弹窗。
   内容与原 tab 逐字一致，只是从 `.set-card` 换成普通弹窗壳。
   刻意不套权限门：纯静态按键说明，原来那个 tab 也不对非超管隐藏（只是他们进不来设置弹窗，
   而工具栏本来就人人可见）。 */
app.component('shortcuts-modal', {
  props: ['open'], emits: ['close'],
  data() { return { shortcuts: [
    {key:'Ctrl+Enter', desc:'发送查询'},{key:'Ctrl+K', desc:'切换暗色/亮色'},
    {key:'Ctrl+B', desc:'切换Schema面板'},{key:'Ctrl+H', desc:'切换历史面板'},
    {key:'/', desc:'聚焦输入框'},{key:'Escape', desc:'关闭弹窗'},
    {key:'Enter', desc:'发送查询（输入框聚焦时）'},{key:'Shift+Enter', desc:'输入框换行'},
  ] }; },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="max-width:520px">
    <h2><span class="h2-ico" v-html="Icons.keyboard"></span> 快捷键 <button class="modal-close" @click="$emit('close')">✕</button></h2>
    <div style="overflow-y:auto">
      <table style="width:100%;font-size:13px;border-collapse:collapse">
        <tr v-for="s in shortcuts" :key="s.key" style="border-bottom:1px solid var(--border)">
          <td style="padding:8px 12px;font-family:var(--mono);font-weight:600;color:var(--primary);white-space:nowrap">{{ s.key }}</td>
          <td style="padding:8px 12px">{{ s.desc }}</td>
        </tr>
      </table>
    </div>
  </div></div>`,
});

/* Alert Channel Panel — 租户级告警渠道（v0.93 由门户左栏图标移入「系统配置」；
   v0.93.2 再由该弹窗的**工具栏按钮**上移成**第 4 个 tab**，原「快捷键」的那一格）

   🔴 这是个**面板不是弹窗**：自身没有 `.modal-overlay`/`.modal-box` 外壳，直接渲染进
   `settings-modal` 的 `.set-body`（那个容器已经 `overflow-y:auto`）—— 所以内部**不许再套一层滚动容器**，
   否则两层滚动条打架、外层也量不出真实高度。因此也**没有 `open` prop**：`v-if` 由 tab 决定，
   挂载即 `load()`。
   ⚠️ 它原先叫 `alert-channel-modal`，深链 `/?open=alert-channels` 当时开的就是那个弹窗。
   现在深链改成「开系统配置并落在这一屏」（见文件末尾），入口只有一个，不再两处渲染同一份数据。

   🔴 职责边界：这里**只管租户级**（`owner_user_id=""`）。个人渠道与「订阅」强相关，v0.94 起
   整屏搬去 `/user?tab=channels`（订阅目标表也是那一页，v0.95）。两边各管一层，
   不存在两个地方配同一批数据。
   后端判据只有一处：`alerts/store.py` 的 `resolve_instances` —— ① 租户级是**兜底基线**，
   两种 audience 都发，与谁订阅无关；② 个人实例只在 `audience='user'` 时给订阅者加成。
   **爬虫告警走的就是租户级这一层**（与提取的 `alert_rules` 无关，那是另一套；
   那套的编辑面 v0.96 起在 `/extraction#/alerts` 的规则屏）。

   🔴 数据源刻意是**列表接口的 payload**，不额外去 `GET /channels/{type}` 拉详情：
   列表对所有角色都摘掉 `password`/`secret_key`/`secret`，写侧再由
   `_preserve_hidden_credentials` 从存量补回 —— 这是**故意**让密码不进浏览器的设计。
   去拉详情会把管理员的 SMTP 密码送进页面，是倒退。 */
const CHAN_TYPES = ['wecom', 'feishu', 'email', 'webhook', 'sms'];
const CHAN_ICONS = { wecom:'octoHappy', feishu:'octoFast', email:'mail', webhook:'link', sms:'message' };
/* 逐类型字段 —— 与个人渠道那张表（`/user?tab=channels`）逐字段对齐
   （配置键的唯一事实源是 `alerts/senders.py`）。
   🔴 **租户级渠道只有这里一处编辑面**，个人渠道只有 `/user` 那一处 —— 各一份、不重复。
   ⚠️ 但**告警规则**从 v0.96 起是**两份**编辑面：提取的在 `/extraction#/alerts` 规则屏
   （写 `alert_rules`），采集源的在爬虫「采集源 → 编辑 → ⑥ 告警」/`/crawl#/alerts` 总览
   （写 `source["alerts"]["rules"]`）。**那是有意为之、不是 bug**，别看着像就合并 ——
   两套规则的事件、判据、落点完全不同（见 `frontend-crawl/src/views/AlertsView.vue` 抬头）。
   `sms` 刻意留空：后端 `_send_sms` 齐全，但两个前端都没有短信表单，本次两边保持一致，
   要修就两边一起修，另开一单。 */
const CHAN_FIELDS = {
  wecom:  [{ k:'webhook_url', label:'Webhook 地址', t:'secret' }],
  feishu: [{ k:'webhook_url', label:'Webhook 地址', t:'secret' },
           { k:'sign_key', label:'签名密钥', t:'secret' }],
  email:  [{ k:'smtp_host', label:'SMTP 主机', t:'text' },
           { k:'smtp_port', label:'端口', t:'text' },
           { k:'username', label:'用户名', t:'text' },
           { k:'password', label:'密码', t:'secret', ph:'留空 = 保持原密码不变' },
           { k:'from_addr', label:'发件地址', t:'text' },
           { k:'to_addrs', label:'收件地址（多个用逗号分隔）', t:'text' }],
  webhook:[{ k:'method', label:'请求方法', t:'select', opts:['POST','GET','PUT'] },
           { k:'url', label:'地址', t:'secret' },
           { k:'headers_str', label:'请求头（每行一个 Key: Value）', t:'area' },
           { k:'body_template', label:'请求体模板', t:'area' }],
  sms:    [],
};

app.component('alert-channel-panel', {
  /* `cur` = **右栏正在编辑**的那个渠道（null = 右栏是空态提示）。
     布局是**主从**：左竖列列出全部渠道，点哪个右栏就编哪个。
     ⛔ 再点同一行**不收起** —— 原先是卡片墙+下方展开表单，收起是唯一退出口；现在左列表常驻，
     收起只会白白丢掉没保存的改动。这与 LLM 池条目的「点一次展开、再点收起」**刻意不同**。 */
  data() {
    return { Icons, channels:[], loading:false, cur:null,
             saving:false, testing:false, msg:'', msgCls:'', show:{} };
  },
  computed: {
    /* 按固定顺序排。类型缺失时**不补位** —— 后端 `_ensure_default_channels` 保证五个都在，
       真缺了说明渠道列表异常，那张卡不该凭空出现。 */
    cards() { const by = {}; this.channels.forEach(c => { by[c.type] = c; }); return CHAN_TYPES.filter(t => by[t]).map(t => by[t]); },
    fields() { return (this.cur && CHAN_FIELDS[this.cur.type]) || []; },
  },
  mounted() { this.load(); },
  methods: {
    ico(t) { return Icons[CHAN_ICONS[t]] || Icons.alert; },
    setMsg(cls, text) { this.msgCls = cls; this.msg = text; },
    /* `keep` = 保留当前 msg —— 保存/测试成功后要留住回执，不能在重拉列表时被自己的开头清掉 */
    async load(keep) {
      this.loading = true;
      if (!keep) this.msg = '';
      try {
        const r = await fetch('/api/v1/alerts/channels');
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const d = await r.json();
        this.channels = d.channels || [];
      } catch (e) { this.channels = []; this.setMsg('err', '渠道列表加载失败：' + e.message); }
      this.loading = false;
    },
    sel(c) { return !!(this.cur && this.cur.type === c.type); },
    /* 点左列某行 = 换到右栏编辑。切走 = 在副本上重建，没保存的改动丢掉
       （与旧版「返回 → 点另一张」同口径）。
       ⛔ 再点已选中的那行是**空操作**：别恢复「再点收起」——左列表常驻，收起只会丢改动。 */
    select(ch) {
      if (this.sel(ch)) return;
      this.cur = JSON.parse(JSON.stringify(ch));
      if (!this.cur.config || typeof this.cur.config !== 'object') this.cur.config = {};
      this.show = {}; this.setMsg('', '');
    },
    async save() {
      if (this.saving || !this.cur) return;
      this.saving = true; this.msg = '';
      try {
        /* 🔴 `_manual` 必带：`_sync_email_from_config` 在平台级 `smtp_host` 存在且本键为空时，
           会用平台配置覆盖这里的邮件渠道手工配置 —— 不带 = 管理员填完 SMTP，下次刷新就被冲掉。
           🔴 `config` 是**整体替换**不是合并（`update_channel` 整块赋值）→ 必须回传完整 config，
           漏字段 = 静默抹掉。凭据靠写侧 `_preserve_hidden_credentials` 从存量补回。 */
        const cfg = JSON.parse(JSON.stringify(this.cur.config));
        cfg._manual = true;
        const r = await fetch('/api/v1/alerts/channels/' + this.cur.type, {
          method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: this.cur.enabled, config: cfg }),
        });
        if (!r.ok) { const d = await r.json().catch(() => ({})); throw new Error(d.detail || ('HTTP ' + r.status)); }
        this.cur.config = cfg;
        this.setMsg('ok', '✅ 已保存');
        await this.load(true);
      } catch (e) { this.setMsg('err', '❌ 保存失败：' + e.message); }
      this.saving = false;
    },
    async test() {
      if (this.testing || !this.cur) return;
      this.testing = true; this.setMsg('', '测试中…');
      try {
        /* 🔴 HTTP 状态码不全是错误：渠道未启用时后端返回 **200 + {ok:false, msg:"渠道未启用"}**，
           不是 4xx。判定必须读 `ok`，只看 `r.ok` 会把「未启用」显示成测试通过。 */
        const r = await fetch('/api/v1/alerts/channels/' + this.cur.type + '/test', { method: 'POST' });
        const d = await r.json().catch(() => ({}));
        this.setMsg(d.ok ? 'ok' : 'err', (d.ok ? '✅ ' : '❌ ') + (d.msg || (d.ok ? '连接正常' : '连接失败')));
        if (d.ok) await this.load(true);   // 状态灯写回了 connected，重拉刷新
      } catch (e) { this.setMsg('err', '❌ 测试失败：' + e.message); }
      this.testing = false;
    },
  },
  template: `<div style="flex:1;display:flex;flex-direction:column">
    <div style="font-size:11px;color:var(--text-muted);line-height:1.6;padding:0 0 10px">
      <span class="icon-12" v-html="Icons.info"></span>
      这一层是<strong>全租户兜底</strong>：只要规则里写了该类型，任何告警都会发到这里，与谁订阅了无关（爬虫告警走的也是这一层）。
      个人渠道在 <a href="/user?tab=channels" style="color:var(--primary)">用户中心 → 通知渠道</a>。
    </div>
    <div v-if="loading" style="text-align:center;padding:40px"><span class="spinner"></span></div>
    <div v-else-if="!cards.length" style="text-align:center;padding:40px;color:var(--text-dim);font-size:12px">渠道列表不可用 —— 加载失败，或当前角色无权访问</div>
    <!-- 主从布局：**左竖列渠道 / 右编辑区**（用户拍板）。
         原先是一面 auto-fill 170px 的小卡片墙 + 点开在下方展开表单：弹窗放大到 1440 后
         卡片墙只占最上面一条，下面全是空 —— 而且每张卡小到只能塞下名字和一行状态。
         换主从后：列表行能放图标+名字+状态（可读），编辑区吃满右侧（cols-3 每格 ~360px），
         按钮用 margin-top:auto 贴到卡片底部 ⇒ 不再有「中间空一块」。
         窄屏（宽度不够 240+420）自动换行成上下两块，不会挤成三列 150px 的碎格子。 -->
    <div v-else style="flex:1 1 auto;display:flex;gap:var(--sp-md);align-items:stretch;flex-wrap:wrap;min-height:0">
      <div style="flex:0 0 240px;display:flex;flex-direction:column;gap:6px;overflow-y:auto;min-height:0">
        <div style="font-size:11px;color:var(--text-dim);padding:0 2px 2px">告警渠道 · {{ cards.length }}</div>
        <div v-for="c in cards" :key="c.type" @click="select(c)"
             :style="{borderColor: sel(c) ? 'var(--primary)' : 'var(--border)', background: sel(c) ? 'var(--primary-light)' : 'var(--surface)'}"
             style="border:1px solid var(--border);border-radius:var(--r-md);padding:10px 12px;cursor:pointer;display:flex;align-items:center;gap:10px;transition:all var(--transition)">
          <span style="width:28px;height:28px;border-radius:8px;background:var(--bg);color:var(--primary);display:flex;align-items:center;justify-content:center;flex-shrink:0" v-html="ico(c.type)"></span>
          <div style="min-width:0;flex:1">
            <div style="font-weight:600;font-size:13px;color:var(--text);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ c.name }}</div>
            <div style="font-size:11px;display:flex;align-items:center;gap:5px;color:var(--text-dim);min-width:0;margin-top:2px">
              <span :style="{width:'7px',height:'7px',borderRadius:'50%',flexShrink:0,background: !c.enabled ? 'var(--border)' : (c.connected ? 'var(--success)' : 'var(--danger)')}"></span>
              <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ !c.enabled ? '未启用' : (c.connected ? '连接正常' : (c.status_msg || '未验证')) }}</span>
            </div>
          </div>
        </div>
      </div>
      <div style="flex:1 1 420px;min-width:0;display:flex;flex-direction:column">
        <div v-if="!cur" style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;border:1px dashed var(--border);border-radius:var(--r-md);color:var(--text-dim);font-size:12px;min-height:160px;padding:16px;text-align:center">
          <span v-html="Icons.alert"></span>
          <span>← 选一个渠道进行配置</span>
          <span v-if="msg" class="set-msg" :class="msgCls" style="margin:0">{{ msg }}</span>
        </div>

    <div v-if="cur" class="set-card" style="flex:1;margin:0;display:flex;flex-direction:column;min-width:0">
      <div class="set-card-title">
        <span v-html="ico(cur.type)"></span> {{ cur.name }}
        <span style="margin-left:auto;font-weight:400;font-size:11px;color:var(--text-dim)">改动需点「保存」才生效</span>
      </div>
      <div class="set-grid cols-3">
        <div class="set-field">
          <label>启用</label>
          <select v-model="cur.enabled"><option :value="true">是</option><option :value="false">否</option></select>
        </div>
        <div v-for="f in fields" :key="f.k" class="set-field" :style="f.t==='area' ? 'grid-column:1/-1' : ''">
          <label>{{ f.label }}</label>
          <select v-if="f.t==='select'" v-model="cur.config[f.k]"><option v-for="o in f.opts" :key="o" :value="o">{{ o }}</option></select>
          <textarea v-else-if="f.t==='area'" v-model="cur.config[f.k]" rows="3"></textarea>
          <div v-else-if="f.t==='secret'" style="display:flex;gap:6px">
            <input :type="show[f.k] ? 'text' : 'password'" v-model="cur.config[f.k]" :placeholder="f.ph || ''" autocomplete="new-password">
            <button class="btn btn-sm btn-ghost" style="flex-shrink:0" @click="show[f.k]=!show[f.k]" :title="show[f.k] ? '隐藏' : '显示'"><span v-html="show[f.k] ? Icons.eyeOff : Icons.eye"></span></button>
          </div>
          <input v-else v-model="cur.config[f.k]" :placeholder="f.ph || ''">
        </div>
      </div>
      <div v-if="!fields.length" style="font-size:12px;color:var(--text-muted);line-height:1.7">
        <span class="icon-12" v-html="Icons.info"></span>
        短信渠道暂无配置表单（后端发送实现是完整的，但前端两处都没有提供输入项），当前只能切换启用状态。
      </div>
      <div v-if="msg" class="set-msg" :class="msgCls">{{ msg }}</div>
      <div style="font-size:11px;color:var(--text-muted);line-height:1.6;padding:8px 0 0">
        「测试连接」用的是<strong>已保存</strong>的配置 —— 改完先保存，再测试。
      </div>
      <!-- margin-top:auto = 操作条贴到卡片底部（右侧编辑区撑满整列 ⇒ 少了这行按钮会悬在中间）。
           ⛔ 注释里绝不能出现反引号（模板串会当场被截断）。 -->
      <div style="margin-top:auto;padding-top:var(--sp-md);border-top:1px solid var(--border);display:flex;gap:8px;justify-content:flex-end">
        <button class="btn btn-sm btn-ghost" @click="test()" :disabled="testing || saving">{{ testing ? '测试中…' : '测试连接' }}</button>
        <button class="btn btn-sm btn-primary" @click="save()" :disabled="saving || testing">{{ saving ? '保存中…' : '保存' }}</button>
      </div>
    </div>
      </div>
    </div>
  </div>`,
});

/* Profile Modal */
app.component('profile-modal', {
  props: ['open'], emits: ['close'],
  data() { return { oldPw:'', newPw:'', msg:'', loading:false }; },
  methods: {
    async changePw() {
      if(!this.oldPw||!this.newPw){this.msg='请填写新旧密码';return}
      this.loading=true;this.msg='';
      try{const r=await fetch('/api/v1/auth/password',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({old_password:this.oldPw,new_password:this.newPw})});const d=await r.json();this.msg=r.ok?'✅ 密码已更新':('❌ '+(d.detail||'失败'));if(r.ok){this.oldPw='';this.newPw=''}}catch(e){this.msg='❌ 网络错误'}
      this.loading=false;
    },
  },
  template: '<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:380px"><h2><span class="h2-ico" v-html="Icons.user"></span> {{ App.username }} <button class="modal-close" @click="$emit(\'close\')">${Icons.close}</button></h2><div style="font-size:12px;color:var(--text-muted);margin-bottom:12px">租户: {{ App.tenant_id }}</div><div style="display:flex;flex-direction:column;gap:8px"><input v-model="oldPw" type="password" placeholder="旧密码" autocomplete="off" style="padding:8px;border:1px solid var(--border);border-radius:6px;font-size:13px"><input v-model="newPw" type="password" placeholder="新密码" autocomplete="new-password" style="padding:8px;border:1px solid var(--border);border-radius:6px;font-size:13px"><button @click="changePw" :disabled="loading" class="btn btn-primary" style="width:100%"><span :class="loading?\'icon-spin\':\'\'" v-html="loading?Icons.loading:Icons.lock"></span> 修改密码</button><div v-if="msg" style="font-size:11px" :style="{color:msg.includes(\'✅\')?\'var(--success)\':\'var(--danger)\'}">{{ msg }}</div></div></div></div>',
});

app.mixin({ computed: { App() { return window.AppStore; }, Q() { return window.QueryStore; }, Icons() { return Icons; } },
  /* 两击武装（删除按钮的「首击点亮 → 二击才删」）：**门户侧的唯一实现**，全局 mixin ⇒ 每个组件
     都有 `delArm`（当前武装键）与这两个方法，与采集/提取/调度的 `arm.js` 同语义、同 `.arm-on` 外观。
     · `armDelete(key)` 第二击返回 true（并由调用方执行删除）；点别的键 = 武装自动转移；4s 自动撤防。
     · 键由调用方命名（`'conv:'+id` / `'group:'+name` / `'batch'` …）；**同一个屏幕上不同来源的 id
       必须带前缀**，否则两张表的同号 id 会互相当成「同一颗按钮的第二击」。
     · `QueryStore` 里另有一份同名实现（它不是组件，拿不到 mixin）—— 改一处要一起改。
     ⛔ 这里不做「点了别处就撤防」的全局监听：撤防只由 4s 超时/第二击/切走武装键触发，
       多一个全局监听反而会在弹窗内点击时误撤。
     🔴🔴 **名字里不许有下划线**（2026-09-27 踩过一次，用户报「✎ 点了打不开」）：门户模板是
       **运行时编译**的，生成 `with (_ctx) { … }`，而 vue 的 `has` 处理器是
       `"_" !== t[0] && !<全局白名单>`（实测仓库里 vue.global.prod.js v3.5.38）⇒ 叫 `_delArm`
       的话 `with` 说「我没这个键」、全局也没有 ⇒ **渲染时 ReferenceError**。首屏不报（v-if 关着
       那段渲染函数没走到），弹窗一挂载就抛 ⇒ 界面上就是「点了没反应」。模板里必须写裸
       `delArm`（`QueryStore` 那份因此也去掉了下划线；`Q.delArm` 只是碰巧安全，统一名字更要紧）。
       闸门：`tests/test_portal_templates_compile.py::test_no_bare_underscore_identifier_in_expressions`。 */
  data() { return { delArm: null, delArmTimer: null }; },
  methods: {
    md(text) { return window.renderMarkdown(text); },
    armDelete(key, ttl) {
      if (this.delArm === key) { this.disarmDelete(); return true; }
      this.disarmDelete();
      this.delArm = key;
      this.delArmTimer = setTimeout(() => this.disarmDelete(), ttl || 4000);
      return false;
    },
    disarmDelete() {
      if (this.delArmTimer) { clearTimeout(this.delArmTimer); this.delArmTimer = null; }
      this.delArm = null;
    },
  } });

/* ── 全局优雅确认框（替代浏览器 confirm） ── */
window.showConfirm = function(msg, okText, cancelText) {
  okText = okText || '确认'; cancelText = cancelText || '取消';
  return new Promise(function(resolve) {
    var overlay = document.createElement('div');
    overlay.className = 'confirm-overlay';
    var box = document.createElement('div');
    box.className = 'confirm-box';
    box.innerHTML = '<div class="confirm-msg">' + msg.replace(/\n/g, '<br>') + '</div>'
      + '<div class="confirm-btns">'
      + '<button class="btn-confirm-cancel">' + cancelText + '</button>'
      + '<button class="btn-confirm-ok">' + okText + '</button>'
      + '</div>';
    overlay.appendChild(box);
    var rm = function() { if(overlay.parentNode) overlay.parentNode.removeChild(overlay); };
    box.querySelector('.btn-confirm-ok').onclick = function() { rm(); resolve(true); };
    box.querySelector('.btn-confirm-cancel').onclick = function() { rm(); resolve(false); };
    overlay.onclick = function(e) { if(e.target===overlay) { rm(); resolve(false); } };
    document.body.appendChild(overlay);
  });
};

/* ── 三按钮确认框：resolve 返回 'primary'（最右高亮）/ 'secondary'（中间次按钮）/ 'cancel' ── */
window.showConfirm3 = function(msg, primaryText, secondaryText, cancelText) {
  primaryText = primaryText || '确认'; secondaryText = secondaryText || ''; cancelText = cancelText || '取消';
  return new Promise(function(resolve) {
    var overlay = document.createElement('div');
    overlay.className = 'confirm-overlay';
    var box = document.createElement('div');
    box.className = 'confirm-box';
    var btns = '<button class="btn-confirm-cancel">' + cancelText + '</button>';
    if (secondaryText) btns += '<button class="btn-confirm-cancel" data-role="secondary">' + secondaryText + '</button>';
    btns += '<button class="btn-confirm-ok">' + primaryText + '</button>';
    box.innerHTML = '<div class="confirm-msg">' + msg.replace(/\n/g, '<br>') + '</div>'
      + '<div class="confirm-btns">' + btns + '</div>';
    overlay.appendChild(box);
    var rm = function() { if(overlay.parentNode) overlay.parentNode.removeChild(overlay); };
    box.querySelector('.btn-confirm-ok').onclick = function() { rm(); resolve('primary'); };
    if (secondaryText) box.querySelector('[data-role="secondary"]').onclick = function() { rm(); resolve('secondary'); };
    box.querySelector('.btn-confirm-cancel').onclick = function() { rm(); resolve('cancel'); };
    overlay.onclick = function(e) { if(e.target===overlay) { rm(); resolve('cancel'); } };
    document.body.appendChild(overlay);
  });
};

/* 固定到看板：选板弹窗（列出当前用户可编辑的看板） */
app.component('pin-board-modal', {
  props: ['open'],
  emits: ['close'],
  data() { return { newBoardOpen:false, newBoardName:'' }; },
  watch: { open(v) { if (!v) this.cancelNew(); } },
  methods: {
    /* 原来是原生 prompt('新看板名称：') —— 已删。改成按钮首击换成一行内联输入（回车提交 / Esc 取消）。
       ⛔ 刻意**不再套一层应用内弹窗**：这本身就在弹窗里，套娃会让 Esc 与遮罩点击的层级语义打架。 */
    createNew() {
      this.newBoardName = '我的看板';
      this.newBoardOpen = true;
      this.$nextTick(() => { const el = this.$refs.newBoardInput; if (el) { el.focus(); el.select(); } });
    },
    cancelNew() { this.newBoardOpen = false; this.newBoardName = ''; },
    submitNew() {
      const n = (this.newBoardName || '').trim();
      if (!n) return;
      this.newBoardOpen = false;
      this.newBoardName = '';
      Q.createBoardAndPin(n);
    },
  },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="max-width:460px;max-height:75vh"><h2><span class="h2-ico" v-html="Icons.pin"></span> 固定到看板 <button class="modal-close" @click="$emit('close')">✕</button></h2>
    <div style="font-size:12px;color:var(--text-muted);padding:0 2px 10px">选择要把这张图表固定到哪块看板：</div>
    <div style="display:flex;flex-direction:column;gap:8px;overflow-y:auto;flex:1;padding:2px">
      <div v-for="b in Q.pinBoards" :key="b.id" style="display:flex;align-items:center;gap:10px;padding:10px 12px;border:1px solid var(--border);border-radius:8px;cursor:pointer;transition:border-color .15s,background .15s" :style="{borderColor:b.status==='draft'?'var(--text-dim)':''}" @click="Q.confirmPin(b.id)">
        <div style="flex:1;min-width:0">
          <div style="font-size:13px;font-weight:600;display:flex;align-items:center;gap:6px;color:var(--text)">{{ b.name || '未命名' }}<span v-if="b.status==='draft'" style="font-size:9px;color:var(--text-dim);border:1px solid var(--border);border-radius:8px;padding:0 6px;font-weight:400">草稿</span></div>
          <div v-if="b.description" style="font-size:11px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px">{{ b.description }}</div>
          <div style="font-size:10px;color:var(--text-dim);margin-top:2px">{{ (b.cards||[]).length }} 张卡片{{ b.updated_at ? ' · 更新于 ' + (b.updated_at||'').slice(0,10) : '' }}</div>
        </div>
        <span style="color:var(--primary);font-size:12px;flex-shrink:0">固定 →</span>
      </div>
      <div v-if="!Q.pinBoards.length" style="font-size:12px;color:var(--text-dim);text-align:center;padding:18px 0">没有可固定的看板</div>
      <div v-if="newBoardOpen" style="display:flex;gap:6px;align-items:center">
        <input ref="newBoardInput" v-model="newBoardName" placeholder="新看板名称" @keydown.enter="submitNew" @keydown.escape="cancelNew" style="flex:1;min-width:0;padding:5px 8px;font-size:12px;font-family:inherit;border:1px solid var(--primary);border-radius:7px;outline:none;background:var(--bg);color:var(--text)">
        <button class="btn btn-sm btn-primary" @click="submitNew" :disabled="!newBoardName.trim()">创建</button>
        <button class="btn btn-sm btn-ghost" @click="cancelNew">取消</button>
      </div>
      <button v-else class="btn btn-sm btn-ghost" style="border:1px dashed var(--border);color:var(--primary);justify-content:center" @click="createNew" :disabled="Q.pinning"><span v-html="Icons.plus"></span> 新建看板并固定</button>
    </div></div></div>`,
});

/* 深链：`/?open=<key>` 打开系统设置并落在指定屏 ——
   `alert-channels` → 「告警渠道」；`model-config` → 「LLM › 模型选择」
   （后者是平台配置页里 `sql_gen_model` / `light_model` 的指路链接）；
   `email-smtp` → 「推送」弹窗（智能调度 › 报告屏的「去配置邮件」用它）。

   给 `admin/readiness.py` 的「告警渠道未启用」就绪项一个能直达修复点的地址 ——
   它原先指向 `/alerts`；那条路早已不通（v0.93 租户级渠道搬进「系统配置」、
   v0.94 个人渠道搬去 `/user`、v0.96 起 `/alerts` 连告警都整个没有了，只剩成本管理；
   v0.97 连成本管理也改名成 `/cost` 了 —— 老地址保留 307 跳转，但别再往新代码里写 `/alerts`）。

   v0.93.2 起告警渠道是设置弹窗的一个 tab，不再有独立弹窗，所以这里改成**两件事**：
   `settingsTab`（落哪一屏）+ `settingsOpen`（开弹窗）。`settings-modal` 在 `data()` 里读走
   `settingsTab` 后立刻清空 —— 那个字段只是「这一次打开」的交接，不是持久偏好。

   必须在 mount 之前置位：`v-if` 决定组件是否创建，挂载后再写 `App.settingsOpen` 会白跑一次，
   而 `data()` 更是在那之前就执行完了。
   ⚠️ 这里**刻意不套 `App.can('system_config')`**：`roleLevel` 此刻只有 localStorage 里的存量值
   （`loadRole()` 在根的 mounted 里异步跑），陈旧为 0 时会把真管理员挡在门外。
   门在组件内部：`canChannels` 为假时那个 tab 条根本不渲染，`<alert-channel-panel>` 也不挂载，
   非管理员只会看到「无权限」那句提示（`GET /channels` 要 analyst+，本来也拿不到数据）。 */
try {
  const _open = new URLSearchParams(location.search).get('open');
  if (_open === 'alert-channels') {
    App.settingsTab = 'alerts';
    App.settingsOpen = true;
  } else if (_open === 'semantic') {
    /* 评估页失败条目的「无匹配术语 / 指标未命中」链接落这里（O-10#4）。
       门在组件内部与接口层（`GET /semantic` 要 analyst+）：非管理员会看到
       空列表/无权限提示，而不是打不开的页面。 */
    App.semanticOpen = true;
  } else if (_open === 'email-smtp') {
    /* 「智能调度 › 报告」屏的「去配置邮件」链接落这里（2026-10-28）。
       报告送达要用 SMTP，而 SMTP 唯一的写入口就是这一屏的「推送」弹窗
       （`PUT /email-schedule`，`_require_admin`）。原先用户看到「SMTP 未配置」
       却没有任何指向修复点的地址 ⇒ 只能自己在门户里翻。
       ⚠️ 与 `alert-channels` 同理，门在组件内部：非管理员能打开弹窗壳，
       但读取配置的接口本来就是 admin 门，会显示无权限而不是白屏。 */
    App.emailScheduleOpen = true;
  } else if (_open === 'model-config') {
    /* 平台配置页「sql_gen_model / light_model」的指路链接落这里。
       那两个字段在平台配置里是只读（`unverified`），真写入口只在这一屏的「模型选择」卡片。
       ⚠️ 带上 `settingsTab` 而不是只开弹窗：超管默认 tab 恰好也是 'llm'，但别把
       "落在哪一屏"耦合到默认值上（改默认值 ⇒ 这条链接静默指错屏）。 */
    App.settingsTab = 'llm';
    App.settingsOpen = true;
  }
} catch (e) { /* 取不到 location（非浏览器环境）→ 保持不打开 */ }

app.mount('#app');

