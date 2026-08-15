/* ===== OctoEver Vue 3 Application — Core ===== */
console.log('[OctoEver] app.js loaded');
const { createApp } = Vue;
var App = window.AppStore, Q = window.QueryStore;


const app = createApp({
  setup() { return { App, Q }; },
  mounted() {
    const el = document.getElementById('app-loading'); if (el) { el.style.opacity = '0'; setTimeout(() => { if (el) el.style.display = 'none'; }, 300); }
    App.checkHealth(); App.loadRole(); Q.loadSchema(); Q.loadConversations(); Q.loadHistory(); Q.loadTemplates(); Q.loadInsightTemplates(); Q.initMaskDefault(); Q.loadHotQueries();
    setInterval(() => App.checkHealth(), 30000);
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
        if (App.tplModalOpen) { App.tplModalOpen = false; return; }
        if (App.insightTplOpen) { App.insightTplOpen = false; return; }
        if (App.paramModalOpen) { App.paramModalOpen = false; return; }
        if (App.maskConfigOpen) { App.maskConfigOpen = false; return; }
        if (App.emailScheduleOpen) { App.emailScheduleOpen = false; return; }
        if (App.shareListOpen) { App.shareListOpen = false; return; }
        if (App.userManageOpen) { App.userManageOpen = false; return; }
        if (App.auditLogOpen) { App.auditLogOpen = false; return; }
        if (App.layoutConfigOpen) { App.layoutConfigOpen = false; return; }
        if (App.profileOpen) { App.profileOpen = false; return; }
        if (App.shortcutsOpen) { App.shortcutsOpen = false; return; }
        if (ERModal.open) { ERModal.open = false; return; }
        // 关侧边面板
        if (App.rightbarOpen) { App.rightbarOpen = false; return; }
        if (App.sidebarOpen) { App.sidebarOpen = false; return; }
        // 交给输入框层接着处理 @菜单 和 上下文表
      }
    });
  },
});

/* LeftNavBar — 最左侧图标导航栏 */
app.component('left-nav-bar', {
  template: `<nav id="leftnav" style="height:100%">
    <button @click="App.toggleSidebar()" title="切换Schema面板 (Ctrl+B)" :class="{active:App.sidebarOpen}">☰</button>
    <span class="nav-divider"></span>
    <div style="flex:1"></div>
    <a href="/extraction" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" title="智能提取">${Icons.sparkle}</a>
    <button @click="App.layoutConfigOpen=true" title="布局配置">${Icons.table}</button>
    <button v-if="App.can('semantic')" @click="App.semanticOpen=true" title="语义层配置">${Icons.tag}</button>
    <button @click="App.docsOpen=!App.docsOpen" :class="{active:App.docsOpen}" title="业务文档">${Icons.doc}</button>
    <button @click="App.settingsOpen=true" title="系统配置">${Icons.settings}</button>
    <button @click="App.shortcutsOpen=true" title="快捷键">${Icons.keyboard}</button>
    <a href="/user" style="display:flex;align-items:center;justify-content:center;width:32px;height:32px;text-decoration:none;border-radius:6px;color:var(--primary);font-size:14px" :title="App.username+' @ '+App.tenant_id">${Icons.user}</a>
  </nav>`,
});

/* StatusBar */
app.component('status-bar', {
  data() { return { tooltip: null, tooltipTimer: null, Icons, tenants: [], tenantMenuOpen: false }; },
  mounted() {
    this._loadTenantsIfAdmin();
    document.addEventListener('click', this._onDocClick = () => { this.tenantMenuOpen = false; });
  },
  beforeUnmount() {
    if (this._onDocClick) document.removeEventListener('click', this._onDocClick);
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
          localStorage.setItem('nl2sql_token', d.token);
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
        ? `${h.database_dialect || '已连接'} · ${h.table_count ?? 0} 张表`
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
      if (ok === 'db') { Q.loadSchema(); App.checkHealth(); Q.toast('已刷新 Schema','success'); }
      else if (ok === 'llm') { App.settingsOpen = true; }
      else if (ok === 'cache') { Q.reindexSchema(); Q.toast('已提交重建索引','success'); }
      else if (ok === 'embed') { App.settingsOpen = true; }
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
    <button class="sb-btn" @click="App.toggleTheme()" :title="App.theme==='light'?'暗色模式':'亮色模式'"><span v-html="App.theme==='light'?Icons.moon:Icons.sun"></span></button>
    <template v-if="App.role==='super_admin' || (App.tenant_ids && App.tenant_ids.length > 1)">
      <span class="sb-sep"></span>
      <div class="sb-tenant-switcher" @click.stop="tenantMenuOpen=!tenantMenuOpen">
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
        const r=await fetch('/api/v1/schema/preview/'+encodeURIComponent(t.name));
        if (r.ok) { this.previewData=await r.json(); this.previewOpen=true; }
        else { Q.toast('加载失败','error'); }
      } catch(e) { Q.toast('网络错误','error'); }
      this.previewLoad=false;
    },
    expandAll() { Q.schema.forEach((_,i) => this.expanded[i] = true); },
    collapseAll() { this.expanded = {}; },
    async clearAllConvs() { if(!confirm('删除所有对话?'))return; await fetch('/api/v1/conversations',{method:'DELETE'}); Q.currentConvId=null; Q.messages=[]; Q.currentResult=null; await Q.loadConversations(); Q.toast('已清空','success'); },
    startRename(c) { this.renamingId=c.id; this.renameTitle=c.title||''; this.$nextTick(()=>{const inp=this.$el.querySelector('input');if(inp){inp.focus();inp.select();}}); },
    async finishRename(id) { if(!this.renameTitle.trim()||this.renamingId!==id){this.renamingId=null;return;} try{await fetch('/api/v1/conversations/'+id,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:this.renameTitle.trim()})});await Q.loadConversations();Q.toast('已重命名','success');}catch(e){} this.renamingId=null; },
  },
  computed: {
    filtered() { if (!this.search) return Q.schema; const q = this.search.toLowerCase(); return Q.schema.filter(t => t.name.toLowerCase().includes(q) || (t.columns||[]).some(c => c.name.toLowerCase().includes(q))); },
    filteredConvs() { const q = (this.convSearch || '').toLowerCase(); if (!q) return Q.conversations; return Q.conversations.filter(c => (c.title||'新对话').toLowerCase().includes(q)); },
  },
  template: `<aside id="sidebar" :class="{closed:!App.sidebarOpen}">
    <div class="side-section conv"><div class="side-header"><span style="display:inline-flex;align-items:center;gap:5px">${Icons.chat} 对话</span><span><button class="btn-icon" @click.stop="showExport=!showExport" title="导出对话">${Icons.export}</button><div v-if="showExport" class="export-popover"><div class="export-item" @click.stop="Q.exportConv('md');showExport=false"><span class="export-fmt">MD</span> Markdown</div><div class="export-item" @click.stop="Q.exportConv('json');showExport=false"><span class="export-fmt">{ }</span> JSON</div></div><button class="btn-icon" @click="Q.newConversation()" title="新建对话">${Icons.plus}</button></span></div>
      <input class="conv-search" v-model="convSearch" placeholder="搜索对话..." autocomplete="off" name="conv-search" data-lpignore="true" @keydown.escape="convSearch=''">
      <div class="conv-list"><div v-if="!filteredConvs.length" class="empty-state">{{ Q.conversations.length?'无匹配对话':'暂无对话' }}</div>
        <div v-for="c in filteredConvs" :key="c.id" class="conv-item" :class="{active:c.id===Q.currentConvId}" @click="Q.switchConversation(c.id)"><span class="title" v-if="renamingId!==c.id" @dblclick.stop="startRename(c)">{{ c.title||'新对话' }}</span><input v-else v-model="renameTitle" @keydown.enter.prevent="finishRename(c.id)" @keydown.escape="renamingId=null;renameTitle=''" style="flex:1;font-size:11px;padding:2px 4px;border:1px solid var(--primary);border-radius:3px;outline:none;background:var(--bg);color:var(--text)"><span class="count">{{ c.turn_count }}轮</span><span style="font-size:9px;color:var(--text-dim);margin-left:4px">{{ (c.updated_at||c.created_at||'').slice(0,10) }}</span><button class="del" @click.stop="Q.deleteConversation(c.id)">${Icons.trash}</button></div>
      </div>
    </div>
    <div class="side-divider" @mousedown="Q.startResizeY($event)"></div>
    <div class="side-section schema" style="flex:2;display:flex;flex-direction:column;overflow:hidden">
      <div class="side-header"><span style="display:inline-flex;align-items:center;gap:5px">${Icons.table} 表结构</span><button class="btn-icon" @click="Q.reindexSchema()" title="重建索引">${Icons.refresh}</button></div>
      <div class="schema-actions"><button @click="expandAll" title="展开全部">${Icons.folder}</button><button @click="collapseAll" title="折叠全部" class="flip-icon">${Icons.folder}</button><button @click="showER" title="表关系图谱">${Icons.link}</button></div>
      <input class="schema-search" v-model="search" placeholder="搜索表或字段...">
      <div class="schema-wrap"><div v-if="Q.schemaLoading" class="empty-state"><span class="spinner"></span></div>
        <div v-for="(t,i) in filtered" :key="t.name">
          <div class="table-node" @click="toggle(i)" @dblclick="previewTable(t)" :title="'单击展开列 / 双击预览数据'">{{ t.name }} <span class="col-count">({{ (t.columns||[]).length }})</span></div>
          <div class="col-list" :class="{open:expanded[i]}"><div v-for="c in (t.columns||[])" class="col-item" style="cursor:pointer" @click.stop="Q._fillInput('查询 '+t.name+' 的 '+c.name)" :title="'查询 '+t.name+' 的 '+c.name"><span class="pk" v-if="c.primary_key">🔑</span> {{ c.name }} <span style="color:var(--text-dim)">{{ c.type }}</span></div></div>
        </div>
      </div>
    </div>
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
            <thead><tr style="background:var(--bg)"><th style="padding:8px 12px;text-align:left;border-bottom:2px solid var(--border);font-weight:600">列名</th><th style="padding:8px 12px;text-align:left;border-bottom:2px solid var(--border);font-weight:600">类型</th><th style="padding:8px 12px;text-align:center;border-bottom:2px solid var(--border);font-weight:600;width:60px">必填</th><th style="padding:8px 12px;text-align:center;border-bottom:2px solid var(--border);font-weight:600;width:60px">主键</th></tr></thead>
            <tbody>
              <tr v-for="c in previewData.columns" :key="c.name" style="transition:background .1s" @mouseenter="$event.currentTarget.style.background='var(--bg)'" @mouseleave="$event.currentTarget.style.background=''">
                <td style="padding:6px 12px;border-bottom:1px solid var(--border)"><code style="font-size:12px">{{ c.name }}</code></td>
                <td style="padding:6px 12px;border-bottom:1px solid var(--border)"><span style="display:inline-block;padding:2px 8px;background:var(--bg);border-radius:4px;font-size:11px;color:var(--text-muted);font-family:var(--mono)">{{ c.type }}</span></td>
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
          <div v-else style="padding:24px;text-align:center;background:var(--bg);border-radius:8px;color:var(--text-muted);font-size:12px"><span v-html="Icons.alert" style="color:var(--text-muted);margin-right:4px"></span>表为空或暂无样例数据</div>
        </div>
      </div>
      <div v-if="previewLoad" style="text-align:center;padding:40px"><span class="spinner"></span></div>
    </div></div>
  </aside>`,
});

/* Welcome */
app.component('welcome-view', {
  data() { return { colors: this._shuffle(['#7c3aed','#2563eb','#059669','#d97706','#dc2626','#0891b2','#4f46e5','#b45309']) }; },
  methods: {
    _shuffle(a) { for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]];} return a; },
    focusInput() { const el = document.getElementById('question-input'); if (el) { el.focus(); el.scrollIntoView({behavior:'smooth',block:'center'}); } },
  },
  computed: {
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
      <span v-if="App.health.database_connected">{{ App.health.database_dialect||'数据库' }} · {{ App.health.table_count||0 }} 张表 · <em>在线</em></span>
      <span v-else>数据库未连接 <em>· 请检查配置</em></span>
    </div>
    <div class="welcome-section-title">试试这些</div>
    <div class="welcome-cards">
      <div class="welcome-card" v-for="(ex,i) in examples" :key="ex.q" @click="$emit('query',ex.q)" :style="{borderColor:colors[i]+'40'}">
        <span class="welcome-card-dot" :style="{background:colors[i]}"></span>
        <span class="welcome-card-text">{{ ex.q }}</span>
      </div>
    </div>
    <div v-if="Q.hotQueries.length" class="welcome-hot">
      <div class="welcome-section-title">🔥 大家都在问</div>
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
  mounted() { this._timer = setInterval(() => this._tick = Date.now(), 30000); },
  beforeUnmount() { clearInterval(this._timer); },
  computed: { favorited() { return (Q.favorites||[]).some(f => f.question === this.text); }, relTime() { void this._tick; const t=Q.messages[this.index]?.time; if(!t) return ''; const d=(Date.now()-new Date(t).getTime())/1000; if(d<60) return '刚刚'; if(d<3600) return Math.floor(d/60)+'分钟前'; if(d<86400) return Math.floor(d/3600)+'小时前'; return new Date(t).toLocaleDateString('zh-CN',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}); } },
  methods: {
    startEdit() { this.editText = this.text; this.editing = true; this.$nextTick(() => { const el = this.$el.querySelector('.edit-input'); if (el) { el.focus(); el.select(); } }); },
    confirmEdit() { if (!this.editText.trim()) return; this.editing = false; Q._replaceMode = true; Q._replaceIdx = (this.index != null) ? this.index + 1 : Q.messages.findIndex(m => m.type==='result'); Q._fillInput(this.editText.trim()); Q.doQuery(); },
    cancelEdit() { this.editing = false; },
    async saveFav() {
      const wasFav = this.favorited;
      const resultMsg = (this.index != null) ? Q.messages[this.index + 1] : null;
      const data = (resultMsg && resultMsg.type === 'result') ? resultMsg.data : null;
      if (!data && !wasFav) {
        Q._pendingFav = this.text;
        Q.toast('收藏已保存，查询完成后同步 ⭐', 'success');
        return;
      }
      if (!data && wasFav) return;
      let historyId = data?.history_id || '';
      // 对话回放时 result 无 history_id，从 Q.history 找
      if (!historyId) {
        const match = Q.history.find(e => e.question === this.text || e.question?.endsWith(this.text));
        historyId = match?.id || '';
      }
      const h = {
        question: this.text || '',
        sql: data?.sql || '',
        favorite: wasFav,
        id: historyId,
        insight: data?.insight || '',
        followup_questions: data?.followup_questions || [],
        analysis_type: data?.analysis_type || '',
      };
      await Q.toggleFav(h);
    },
  },
  template: `
  <div class="chat-q" @mouseenter="hover=true" @mouseleave="hover=false" style="display:flex;flex-direction:column;align-items:flex-end">
    <div v-if="!editing" class="bubble" style="text-align:left">{{ text }}</div>
    <div v-else style="display:flex;align-items:flex-end;gap:4px;max-width:90%">
      <textarea v-model="editText" @keydown.enter.prevent="confirmEdit" @keydown.escape="cancelEdit" rows="2" :cols="Math.max(30, (text||'').length)" style="padding:8px 14px;border:2px solid var(--primary);border-radius:16px 16px 4px 16px;font-size:13px;font-family:inherit;resize:none;outline:none;background:var(--bg);color:var(--text)"></textarea>
      <div style="display:flex;flex-direction:column;gap:2px">
        <button @click="confirmEdit" title="确认" class="edit-confirm-btn">${Icons.check}</button>
        <button @click="cancelEdit" title="取消" class="edit-cancel-btn">${Icons.close}</button>
      </div>
    </div>
        <div v-if="!editing && hover" style="display:flex;align-items:center;gap:8px;margin-top:2px">
      <span v-if="relTime" class="msg-time">{{ relTime }}</span>
      <button @click="startEdit" title="编辑重问" style="background:none;border:none;cursor:pointer;font-size:13px;color:var(--text-muted);padding:0">✎</button>
      <button @click="saveFav" :title="favorited?'取消收藏':'收藏'" :style="{background:'none',border:'none',cursor:'pointer',fontSize:'13px',color:favorited?'var(--warning)':'var(--text-muted)',padding:'0'}">{{ favorited?'★':'☆' }}</button>
    </div>
  </div>`,
});
app.component('msg-loading', { props:['stage','text'], template: `<div class="chat-a"><span class="spinner"></span> {{ text||'AI 正在生成 SQL...' }}</div>` });
app.component('msg-error', { props:['text'], template: `<div class="error-box"><strong>❌ 请求失败</strong><br>{{ text }}</div>` });
app.component('msg-chat', { props:['text'], template: `<div class="chat-a"><div style="font-size:13px;white-space:pre-wrap">{{ text }}</div></div>` });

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
      <span class="insight-badge" :class="analysisType">💡 数据洞察</span>
      <span class="insight-type-tag">{{ analysisType }}</span>
    </div>
    <div v-if="!useCard" class="insight-body" v-html="renderedInsight"></div>
    <div v-if="useCard && cards" class="card-grid">
      <div v-for="c in cards" :key="c.title" class="insight-card-item" :style="{background:c.bg}">
        <div class="card-title">{{ c.icon }} {{ c.title }}</div>
        <div class="card-body" v-html="renderCardBody(c.body, c.dot)"></div>
      </div>
    </div>
    <div v-if="useCard && !cards" class="hint-warn" style="padding:12px;border-radius:8px;font-size:12px">💡 提示：当前洞察内容无明确板块结构，已自动降级为文字模式。如需卡片展示，请在 Prompt 模板中优化 Prompt 模板以生成结构化内容。</div><div v-if="useCard && !cards" class="insight-body" v-html="renderedInsight"></div>
    <div style="display:flex;justify-content:flex-end;gap:2px;margin-top:6px">
      <button @click="sendFeedback('up')" :style="{background:'none',border:'none',cursor:'pointer',padding:'1px 3px',fontSize:'13px',opacity:myRating==='down'?'0.35':'1'}" title="有帮助">👍</button>
      <button @click="sendFeedback('down')" :style="{background:'none',border:'none',cursor:'pointer',padding:'1px 3px',fontSize:'13px',opacity:myRating==='up'?'0.35':'1'}" title="不够好">👎</button>
    </div>
    <div v-if="questions && questions.length" class="followup-section">
      <div class="followup-title">💭 继续探索:</div>
      <div class="followup-chips">
        <button v-for="(q, i) in questions" :key="i" class="followup-chip"
                @click="$emit('followup', q)">{{ q }}</button>
      </div>
    </div>
  </div>`,
});

app.component('result-card', {
  props: ['data'],
  data() { return { tab:(this.data&&this.data.insight)?'insight':'table', editing:false, editedSql:'', dmlPreview:null, dmlLoading:false }; },
  computed: {
    cmTheme() { return App.theme; },
    sqlWithExplain() { const e=this.data?.explanation; if(!e) return this.data?.sql||''; return e.split('\n').map(l=>l?'-- '+l:'--').join('\n')+'\n'+(this.data?.sql||''); },
    confidenceBadgeClass() { const l=this.data?.confidence?.level; return 'badge conf-'+l; },
    confidenceBadgeText() { const c=this.data?.confidence; if(!c)return''; const l=c.level; return (l==='high'?'🟢':l==='medium'?'🟡':'🔴')+' 置信度 '+(c.score||0); },
  },
  watch: { cmTheme() { if(this._editCM) this._editCM.setOption('theme', App.theme==='dark'?'dracula':'default'); } },
  methods: {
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
    async executeDmlAsAdmin(d) {
      var msg = '确认执行此数据修改操作？\n\nSQL: '+d.sql.slice(0,200);
      if (this.dmlPreview && this.dmlPreview.estimated_rows !== undefined) msg += '\n\n预估影响: '+this.dmlPreview.estimated_rows+' 行 ('+this.dmlPreview.type+')';
      if (!confirm(msg)) return;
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
    copyCurl(sql) { const s=sql.replace(/\\/g,'\\\\').replace(/"/g,'\\"').replace(/\n/g,' '); navigator.clipboard.writeText('curl -X POST '+location.origin+'/api/v1/execute -H "Content-Type: application/json" -d \'{"sql":"'+s+'"}\''); Q.toast('cURL 已复制','success'); },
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
  template: `<div class="chat-a">
    <div class="meta-row"><span :class="data.from_cache?'badge cache':'badge llm'">{{ data.from_cache?'⚡ 缓存命中':'🤖 LLM 生成' }}</span><span class="badge retry" v-if="data.retry_count>0">🔧 修复 {{ data.retry_count }} 次</span><span :class="confidenceBadgeClass" v-if="data.confidence">{{ confidenceBadgeText }}</span><span class="badge time" v-if="data.total_elapsed_ms">⏱️ {{ (data.total_elapsed_ms/1000).toFixed(2) }}s</span></div>
    <div v-if="!editing&&data.sql"><sql-block :sql="sqlWithExplain"></sql-block><div style="display:flex;gap:6px;margin-bottom:8px"><button class="btn btn-sm btn-ghost" @click="navigator.clipboard.writeText(data.sql);Q.toast('SQL 已复制','success')">${Icons.copy} 复制</button><button class="btn btn-sm btn-ghost" @click="copyCurl(data.sql)">📋 cURL</button><button class="btn btn-sm btn-ghost" @click="startEdit">${Icons.edit} 编辑</button><button class="btn btn-sm btn-ghost" @click="formatAndUpdate(data)">${Icons.zap} 格式化</button><button class="btn btn-sm btn-ghost" @click="Q.pinToBoard(data); $event.target.textContent='📌 ✓'" title="固定到看板">📌</button><button class="btn btn-sm btn-ghost" @click="Q.exportReport(data)" title="下载报告">📄</button><button class="btn btn-sm btn-ghost" @click="Q.shareResult(data)" title="分享链接">🔗</button></div></div>
    <div v-if="editing"><div class="sql-edit-cm" style="border:2px solid var(--primary);border-radius:6px;overflow:hidden;font-size:13px;margin-bottom:6px"></div><div style="display:flex;gap:6px"><button class="btn btn-sm btn-primary" @click="reRun">▶️ 重新执行</button><button class="btn btn-sm btn-ghost" @click="cancelEdit">取消</button></div></div>
    <div class="error-box" v-if="data.execution_error"><strong>❌ 执行错误</strong><br>{{ data.execution_error }}</div>
    <div class="hint-warn" v-if="!data.executed && data.validation_errors && data.validation_errors.length" style="padding:10px 14px;border-radius:8px;font-size:12px;line-height:1.5;margin-bottom:8px"><strong>⚠️ SQL 校验未通过</strong><div style="margin-top:4px" v-for="e in data.validation_errors">{{ e }}</div></div>
    <!-- DML 操作确认 -->
    <div v-if="data.is_dml && !data.executed" class="hint-warn" style="padding:10px 14px;border-radius:8px;font-size:12px;margin-bottom:8px">
      <div style="display:flex;align-items:center;justify-content:space-between">
        <span><strong>⚠️ 数据修改操作</strong>（{{ data.sql.slice(0,6).toUpperCase() }}），需确认后执行。</span>
        <div style="display:flex;gap:4px">
          <button v-if="App.role!=='admin'" class="btn btn-sm btn-primary" style="font-size:11px" @click="submitApproval(data)">📝 提交审批</button>
          <template v-else>
            <button class="btn btn-sm btn-ghost" style="font-size:11px" @click="previewDml(data)" :disabled="dmlLoading">{{ dmlLoading?'⏳':'🔍' }} 预估影响</button>
            <button class="btn btn-sm" style="font-size:11px;background:var(--success);color:#fff;border:none;border-radius:4px" @click="executeDmlAsAdmin(data)">⚡ 确认执行</button>
          </template>
        </div>
      </div>
      <div v-if="dmlPreview" style="margin-top:8px;padding:6px 10px;background:var(--bg);border-radius:4px;font-size:11px">
        <span v-if="dmlPreview.estimated_rows !== undefined">📊 预估影响: <strong>{{ dmlPreview.estimated_rows }}</strong> 行 ({{ dmlPreview.type }})</span>
        <span v-else>{{ dmlPreview.note }}</span>
      </div>
    </div>
    <!-- 对话回放 / 无数据行但有洞察 -->
    <insight-card v-if="data.insight && !(data.executed&&data.rows&&data.rows.length)" :insight="data.insight" :questions="data.followup_questions" :analysis-type="data.analysis_type" :question="data.question" :sql="data.sql" @followup="Q.followUp($event)"></insight-card>
    <!-- 正常查询：有数据时带 tab 切换 -->
    <div v-if="data.executed&&data.columns&&data.columns.length&&data.rows&&data.rows.length">
      <div class="result-tabs"><button v-if="data.insight" class="result-tab" :class="{active:tab==='insight'}" @click="tab='insight'">${Icons.bulb} 洞察</button><button class="result-tab" :class="{active:tab==='table'}" @click="tab='table'">📊 表格</button><button class="result-tab" :class="{active:tab==='chart'}" @click="tab='chart'">📈 图表</button></div>
      <insight-card v-if="tab==='insight' && data.insight" :insight="data.insight" :questions="data.followup_questions" :analysis-type="data.analysis_type" :question="data.question" :sql="data.sql" @followup="Q.followUp($event)"></insight-card>
      <result-table v-if="tab==='table'" :columns="data.columns" :rows="data.rows" :row-count="data.row_count" :truncated="data.truncated"></result-table>
      <chart-view v-if="tab==='chart'" :columns="data.columns" :rows="data.rows"></chart-view>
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
  template: `<div><div class="result-table-wrap"><table class="result-table"><thead><tr><th v-for="(c,i) in columns" @click="sort(i)">{{ c }}<span v-if="Q._maskedCols&&Q._maskedCols.includes(c)" style="font-size:10px;margin-left:2px" title="已脱敏">🔒</span><span class="sort-icon">{{ sortCol===i?(sortAsc?'▲':'▼'):'' }}</span></th></tr><tr><th v-for="(c,i) in columns"><input :value="filters[i]||''" @input="filters[i]=$event.target.value;page=1" placeholder="筛选..." style="width:100%;border:1px solid var(--border);border-radius:3px;padding:2px 4px;font-size:10px;background:var(--surface);color:var(--text)"></th></tr></thead><tbody><tr v-for="(r,ri) in paged"><td v-for="(v,ci) in r" @click.stop="filterBy(ci, v)" style="cursor:pointer" :title="'点击筛选: '+columns[ci]+' = '+v">{{ v??'' }}</td></tr></tbody></table></div><div class="result-info"><span>共 <strong>{{ rowCount }}</strong> 行{{ truncated?' (截断)':'' }} | 每页 <select v-model.number="pageSize" style="border:1px solid var(--border);border-radius:3px;padding:1px 4px;font-size:10px"><option :value="20">20</option><option :value="50">50</option><option :value="100">100</option><option :value="200">200</option></select> 行 <span v-if="filtered.length!==(rows||[]).length" style="color:var(--primary)">| 筛选 {{ filtered.length }} 行</span></span><div class="page-btns"><button :disabled="page<=1" @click="page--">◀</button><button v-for="p in Math.min(totalPages,10)" :key="p" :class="{active:p===page}" @click="page=p">{{ p }}</button><button :disabled="page>=totalPages" @click="page++">▶</button></div><span><button class="btn btn-sm btn-ghost" @click="Q.exportCSV()">${Icons.download} CSV</button> <button class="btn btn-sm btn-ghost" @click="Q.exportXLSX()">${Icons.chart} Excel</button></span></div></div>`,
});

/* Chart View */
app.component('chart-view', {
  props: ['columns','rows'],
  data() { return { type:'bar', xIdx:0, yIdx:1, y2Idx:2, chart:null, stackOn:false }; },
  mounted() { this.$nextTick(()=>this.render()); },
  methods: { render() { const el=document.getElementById('chart-container'); if(!el)return; if(this.chart)this.chart.dispose(); this.chart=echarts.init(el); const xD=this.rows.map(r=>r[this.xIdx]); const yD=this.rows.map(r=>parseFloat(r[this.yIdx])||0); if(this.type==='metric-gauge'){ this.chart.setOption({series:[{type:'gauge',detail:{formatter:'{value}',fontSize:32},data:[{value:yD[0]||0,name:xD[0]||'值'}]}]}); return; } const t=this.type; const noAxis=t==='pie'||t==='funnel'||t==='treemap'||t==='sunburst'||t==='wordcloud'; const opt={tooltip:{trigger:'axis'},grid:{left:60,right:24,top:10,bottom:40},xAxis:noAxis?null:{type:'category',data:xD,axisLabel:{rotate:30,fontSize:10}},yAxis:t==='hbar'?{type:'category',data:xD,axisLabel:{fontSize:10}}:noAxis?null:{type:'value',axisLabel:{fontSize:10}}}; if(t==='pie'){ opt.series=[{type:'pie',radius:['30%','65%'],data:xD.map((n,i)=>({name:String(n),value:yD[i]}))}]; }else if(t==='funnel'){ opt.series=[{type:'funnel',sort:'descending',data:xD.map((n,i)=>({name:String(n),value:yD[i]}))}]; }else if(t==='scatter'){ opt.series=[{type:'scatter',data:yD.map((v,i)=>[xD[i],v])}]; opt.xAxis={type:'value'};opt.yAxis={type:'value'}; }else if(t==='hbar'){ opt.xAxis={type:'value',axisLabel:{fontSize:10}};opt.yAxis={type:'category',data:xD,axisLabel:{fontSize:10}};opt.grid={left:70,right:24,top:10,bottom:30};opt.series=[{type:'bar',data:yD}]; }else if(t==='combo'){ const yD2=this.rows.map(r=>parseFloat(r[this.y2Idx])||0); opt.series=[{type:'bar',data:yD},{type:'line',data:yD2,smooth:true}]; if(yD2.length>0)opt.yAxis=[{type:'value'},{type:'value'}]; }else if(t==='radar'){ opt.radar={indicator:xD.map(n=>({name:String(n),max:Math.max(...yD)*1.2}))};opt.series=[{type:'radar',data:[{value:yD}]}];opt.xAxis=null;opt.yAxis=null; }else if(t==='heatmap'){ opt.xAxis={type:'category',data:[''],axisLabel:{show:false}};opt.yAxis={type:'category',data:xD,axisLabel:{fontSize:10}};opt.series=[{type:'heatmap',data:xD.map((n,i)=>[0,i,yD[i]]),label:{show:true,fontSize:10}}];opt.visualMap={min:0,max:Math.max(...yD),calculable:true,orient:'vertical',right:0,top:'center'}; }else if(t==='treemap'){ opt.series=[{type:'treemap',data:xD.map((n,i)=>({name:String(n),value:yD[i]}))}]; }else if(t==='sunburst'){ opt.series=[{type:'sunburst',data:xD.map((n,i)=>({name:String(n),value:yD[i]})),radius:[0,'90%']}]; }else if(t==='wordcloud'){ opt.series=[{type:'wordCloud',shape:'circle',sizeRange:[14,48],rotationRange:[-45,45],gridSize:6,drawOutOfBound:false,data:xD.map((n,i)=>({name:String(n),value:Math.max(yD[i],1)}))}]; }else if(t==='area'){ opt.series=[{type:'line',areaStyle:{},data:yD,smooth:true}]; }else if(t==='stackBar'){ opt.series=[{type:'bar',data:yD,stack:'total'}]; }else{ opt.series=[{type:t,data:yD,smooth:t==='line'}]; } this.chart.setOption(opt); } },
  watch: { type() { this.$nextTick(()=>this.render()); }, xIdx() { this.render(); }, yIdx() { this.render(); }, y2Idx() { this.render(); } },
  template: `<div><div class="chart-config"><label>图表: <select v-model="type" style="max-width:90px"><option value="bar">柱状图</option><option value="hbar">条形图</option><option value="stackBar">堆叠柱状</option><option value="line">折线图</option><option value="area">面积图</option><option value="combo">组合图</option><option value="pie">饼图</option><option value="funnel">漏斗图</option><option value="scatter">散点图</option><option value="radar">雷达图</option><option value="heatmap">热力图</option><option value="treemap">矩形树图</option><option value="sunburst">旭日图</option><option value="metric-gauge">仪表盘</option><option value="wordcloud">词云</option></select></label><label>X轴: <select v-model.number="xIdx"><option v-for="(c,i) in columns" :value="i">{{ c }}</option></select></label><label v-if="type!=='metric-gauge'&&type!=='wordcloud'">Y轴: <select v-model.number="yIdx"><option v-for="(c,i) in columns" :value="i">{{ c }}</option></select></label><label v-if="type==='combo'">Y2: <select v-model.number="y2Idx"><option v-for="(c,i) in columns" :value="i">{{ c }}</option></select></label><button class="btn btn-sm btn-ghost" @click="render">🔄</button></div><div id="chart-container"></div></div>`,
});

/* HistoryPanel */
app.component('history-panel', {
  data() { return { expandedId: null, expandedFavId: null, pendingList:[], historyList:[], pendingCount:0, _approvalSub:null, expandedApprovalId:null, knowledgeList:[] }; },
  methods: {
    toggleExpand(id) { if (window.getSelection()?.toString()) return; this.expandedId = this.expandedId === id ? null : id; },
    toggleFavExpand(id) { if (window.getSelection()?.toString()) return; this.expandedFavId = this.expandedFavId === id ? null : id; },
    toggleApprovalExpand(id) { this.expandedApprovalId = this.expandedApprovalId === id ? null : id; },
    toggleExpand(id) { if (window.getSelection()?.toString()) return; this.expandedId = this.expandedId === id ? null : id; },
    toggleFavExpand(id) { if (window.getSelection()?.toString()) return; this.expandedFavId = this.expandedFavId === id ? null : id; },
    toggleApprovalExpand(id) { this.expandedApprovalId = this.expandedApprovalId === id ? null : id; },
    async loadKnowledge() { try { this.knowledgeList = await fetch('/api/v1/examples').then(r=>r.json()); } catch(e) {} },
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
      var token = localStorage.getItem('nl2sql_token')||'';
      var es = new EventSource('/api/v1/dml/notifications/stream?token='+encodeURIComponent(token));
      es.onmessage = function(e) {
        try { var d = JSON.parse(e.data); if (d.type==='new_approval') self.pendingCount++; } catch(ex) {}
      };
      es.onerror = function() { es.close(); };
      this._approvalSub = es;
    }
  },
  beforeUnmount() { if (this._approvalSub) this._approvalSub.close(); },
  template: `<aside id="rightbar" :class="{closed:!App.rightbarOpen}">
    <div class="right-tabs"><button class="right-tab" :class="{active:App.rightTab==='history'}" @click="App.rightTab='history';Q.loadHistory()">📋 历史</button><button class="right-tab" :class="{active:App.rightTab==='favorites'}" @click="App.rightTab='favorites';Q.favoriteGroupFilter='';Q.loadFavorites()">⭐ 收藏</button><button class="right-tab" :class="{active:App.rightTab==='annotations'}" @click="App.rightTab='annotations'">✏️ 标注</button><button class="right-tab" :class="{active:App.rightTab==='approvals'}" @click="App.rightTab='approvals';loadApprovals()">📝 审批<span v-if="pendingCount>0" style="background:var(--danger);color:#fff;border-radius:10px;padding:0 5px;font-size:9px;margin-left:3px">{{ pendingCount }}</span></button><button class="right-tab" :class="{active:App.rightTab==='knowledge'}" @click="App.rightTab='knowledge';loadKnowledge()">📚 知识库</button></div>
    <div class="panel-content">
      <div v-if="App.rightTab==='history'"><div v-if="Q.history.length" style="display:flex;gap:4px;padding:4px 6px"><input v-model="Q._histSearch" placeholder="搜索历史..." style="flex:1;font-size:10px;padding:3px 6px;border:1px solid var(--border);border-radius:3px;outline:none;background:var(--bg);color:var(--text)"><button @click="Q.clearHistory()" style="font-size:10px;border:none;background:none;color:var(--danger);cursor:pointer;white-space:nowrap">${Icons.trash}</button></div><div v-if="!Q.history.length" class="empty-state">暂无查询历史</div>
        <div v-for="h in Q._histFiltered" :key="h.id" class="hist-item" :class="{expanded: expandedId===h.id}" @click="toggleExpand(h.id)">
          <button class="star" :class="{on:h.favorite}" @click.stop="Q.toggleFav(h)">{{ h.favorite?'★':'☆' }}</button>
          <div class="q" @dblclick.stop="fillInput(h.question)" :title="'双击直接填入'">{{ h.question }}</div>
          <div class="sql" :class="{expanded: expandedId===h.id}" @contextmenu.stop>{{ h.sql }}</div>
          <div v-if="expandedId===h.id && h.insight" class="hist-insight" @contextmenu.stop><span class="hist-insight-tag">{{ h.analysis_type||'洞察' }}</span>{{ h.insight }}</div>
          <div class="hist-expand" v-if="expandedId===h.id">
            <button class="hist-fill-btn" @click.stop="fillInput(h.question)" title="填入输入框"><span class="hist-fill-icon"></span> 填入</button>
          </div>
          <div class="meta">{{ h.created_at?.slice(0,16) }} {{ h.row_count?h.row_count+'行':'' }} {{ h.from_cache?'⚡':'' }}</div>
        </div>
      </div>
      <div v-if="App.rightTab==='favorites'" style="display:flex;flex-direction:column;height:100%">
        <!-- 搜索 + 分组管理 -->
        <div style="padding:6px 8px;display:flex;flex-direction:column;gap:6px;border-bottom:1px solid var(--border);margin-bottom:2px">
          <!-- 搜索行 -->
          <div style="display:flex;gap:6px">
            <div style="flex:1;position:relative">
              <input :value="Q.favoriteSearch" @input="Q.favoriteSearch=$event.target.value" placeholder="搜索收藏..." style="width:100%;font-size:11px;padding:5px 8px 5px 22px;border:1px solid var(--border);border-radius:6px;outline:none;background:var(--bg);color:var(--text)">
              <span style="position:absolute;left:7px;top:50%;transform:translateY(-50%);font-size:10px;color:var(--text-dim);pointer-events:none">🔍</span>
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
                <button @click="Q.favoriteGroupFilter=g;Q.loadFavorites(g)" @dblclick="g!=='默认'&&Q.startRenameGroup(g)" @contextmenu.prevent="g!=='默认'&&Q.deleteGroup(g)" :title="g==='默认'?'默认分组':g+' — 双击改名，右键删除'" style="padding:2px 8px;font-size:10px;border:none;cursor:pointer;background:transparent;color:var(--text-muted);outline:none">{{ g }}</button>
                <button v-if="g!=='默认'" @click="Q.deleteGroup(g)" style="padding:0 6px;font-size:8px;border:none;border-left:1px solid var(--border);background:transparent;color:var(--text-dim);cursor:pointer" title="删除">✕</button>
              </span>
              <input v-else v-model="Q._renameGroupName" class="rename-group-input" @keydown.enter="Q.finishRenameGroup(g)" @keydown.escape="Q._renamingGroup=null" @blur="Q.finishRenameGroup(g)" style="width:70px;font-size:10px;padding:2px 6px;border:1px solid var(--primary);border-radius:10px;outline:none;background:var(--bg);color:var(--text);flex-shrink:0">
            </template>
          </div>
        </div>
        <!-- 收藏列表 -->
        <div style="flex:1;overflow-y:auto;padding:0 8px">
          <div v-if="!Q.filteredFavorites.length" class="empty-state" style="padding:24px 8px;text-align:center">
            <div style="font-size:24px;margin-bottom:6px;opacity:.5">⭐</div>
            <div style="font-size:11px;color:var(--text-muted)">{{ Q.favorites.length ? '无匹配结果' : '还没有收藏' }}</div>
            <div v-if="!Q.favorites.length" style="font-size:10px;color:var(--text-dim);margin-top:2px">悬停问题气泡，点击 ☆ 即可收藏</div>
          </div>
          <div v-for="f in Q.filteredFavorites" :key="f.id" class="fav-card" :class="{expanded: expandedFavId===f.id}" @click="toggleFavExpand(f.id)" @dblclick="executeFav(f.question, f)">
            <!-- 标题行 -->
            <div style="display:flex;align-items:center;gap:6px;margin-bottom:4px">
              <div v-if="Q._editingFav!==f.id" @click.stop="Q._editingFav=f.id;Q._editFavName=f.name" style="flex:1;font-weight:600;font-size:12px;color:var(--text);cursor:text;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0" :title="'双击执行查询'">{{ f.name }}</div>
              <input v-else v-model="Q._editFavName" @keydown.enter="Q.updateFavorite(f.id,{name:Q._editFavName});Q._editingFav=null" @keydown.escape="Q._editingFav=null" @blur="Q.updateFavorite(f.id,{name:Q._editFavName});Q._editingFav=null" @click.stop style="flex:1;font-size:11px;padding:2px 4px;border:1px solid var(--primary);border-radius:4px;outline:none;background:var(--bg);color:var(--text)" autofocus>
              <span style="font-size:9px;padding:1px 6px;border-radius:8px;background:var(--primary-light);color:var(--primary);white-space:nowrap;flex-shrink:0">{{ f.group }}</span>
              <button @click.stop="Q.deleteFavorite(f.id)" class="fav-card-del" title="删除">${Icons.trash}</button>
            </div>
            <!-- 问题 -->
            <div class="fav-q" style="font-size:10px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-bottom:3px">💬 {{ f.question }}</div>
            <!-- SQL 预览 -->
            <div class="fav-sql" :class="{expanded: expandedFavId===f.id}" @contextmenu.stop style="font-size:9px;color:var(--text-dim);font-family:var(--mono);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;background:var(--bg);padding:3px 6px;border-radius:4px">{{ f.sql }}</div>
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
                    <span>👤 {{ a.submitter }}</span>
                    <span>🕐 {{ (a.created_at||'').slice(5,16) }}</span>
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
      <div v-if="App.rightTab==='knowledge'">
        <div v-if="knowledgeList.length===0" class="empty-state">知识库为空<br><small style="color:var(--text-dim)">优质查询（置信≥80）会自动积累</small></div>
        <div v-for="k in knowledgeList" :key="k.id" style="margin:0 6px 4px;padding:6px 8px;border-radius:6px;border:1px solid var(--border);font-size:10px">
          <div style="display:flex;align-items:center;gap:4px;margin-bottom:3px">
            <span style="font-size:9px;padding:1px 5px;border-radius:8px" :style="{background:(k.tags||[]).includes('auto')?'var(--primary-light)':'var(--bg)',color:(k.tags||[]).includes('auto')?'var(--primary)':'var(--text-muted)'}">{{ (k.tags||[]).includes('auto')?'自动':'手动' }}</span>
            <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500">{{ k.question }}</span>
          </div>
          <div class="sql-block" style="font-size:10px;padding:4px 6px;max-height:60px;overflow-y:auto">{{ k.sql }}</div>
        </div>
      </div>
    </div>
  </aside>`,
});

/* QueryControls */
app.component('query-controls', {
  template: `<div class="controls">
    <div class="ctrl-group"><label class="ctrl-toggle"><input type="checkbox" v-model="Q.opts.execute"><span class="slider"></span>执行SQL</label><label class="ctrl-toggle"><input type="checkbox" :checked="Q.opts.masking" @change="Q.toggleMasking()"><span class="slider"></span>脱敏</label></div>
    <span class="ctrl-sep"></span>
    <div class="ctrl-group"><label>方言 <select v-model="Q.opts.dialect"><option>SQL</option><option>MySQL</option><option>PostgreSQL</option><option>SQLite</option><option>Oracle</option></select></label><label>行数 <input type="number" v-model.number="Q.opts.maxRows" min="1" max="500" @change="Q.opts.maxRows=Math.min($event.target.value,500)"></label></div>
    <span class="ctrl-sep"></span>
    <div class="ctrl-group"><label>Prompt <select v-model="Q.selectedTplId"><option value="">默认</option><option v-for="t in Q.templates" :value="t.id">{{ t.name }}{{ t.is_default?'⭐':'' }}</option></select></label><button class="btn btn-sm btn-ghost" @click="App.tplModalOpen=true" title="编辑模板">✎</button></div>
    <div class="ctrl-group"><label>洞察 <select v-model="Q.insightTemplateId"><option value="">默认通用</option><option v-for="t in Q.insightTemplates" :value="t.id">{{ t.name }}{{ t.is_default?'⭐':'' }}</option></select></label><button class="btn btn-sm btn-ghost" @click="App.insightTplOpen=true" title="编辑洞察模板">✎</button></div>
    <span class="ctrl-sep"></span>
    <button class="btn btn-sm btn-ghost" @click="Q.messages=[];Q.currentResult=null" title="清屏">清屏</button>
  </div>`,
});

/* ER Modal */
const ERModal = Vue.reactive({ open:false, schema:[], chart:null });
ERModal.render = () => {
  const el = document.getElementById('er-chart'); if(!el)return;
  if(ERModal.chart)ERModal.chart.dispose();
  ERModal.chart = echarts.init(el);
  const nodes=ERModal.schema.map(t=>({name:t.name,symbolSize:Math.max(40,Math.min(70,(t.columns?.length||0)*6+30)),label:{show:true,fontSize:12,fontWeight:'bold'}}));
  const nameSet=new Set(nodes.map(n=>n.name));
  const links=[];
  ERModal.schema.forEach(t=>{(t.foreign_keys||[]).forEach(fk=>{if(nameSet.has(fk.referred_table))links.push({source:t.name,target:fk.referred_table,label:{show:true,formatter:fk.column+'->'+fk.referred_column,fontSize:9}});})});
  ERModal.chart.setOption({tooltip:{},series:[{type:'graph',layout:'force',roam:true,force:{repulsion:300,edgeLength:[150,300]},data:nodes,links,lineStyle:{color:'#94a3b8'},itemStyle:{color:'#4f46e5',borderColor:'#312e81',borderWidth:2},label:{color:App.theme==='dark'?'#e2e8f0':'#1a202c'},emphasis:{focus:'adjacency',lineStyle:{width:3}}}]});
};
app.component('er-modal', {
  setup() { return { ER: ERModal }; },
  methods: { close() { ERModal.open=false; if(ERModal.chart){ERModal.chart.dispose();ERModal.chart=null;} } },
  template: `<div class="modal-overlay" :class="{open:ER.open}" id="er-modal"><div class="modal-box" style="max-width:850px;height:75vh"><h2>🔗 表关系图谱 <button class="modal-close" @click="close">✕</button></h2><div id="er-chart" style="flex:1"></div></div></div>`,
});

/* Toast */
app.component('toast-container', {
  template: `<div style="position:fixed;top:40px;right:16px;z-index:200;display:flex;flex-direction:column;gap:6px"><div v-for="t in Q.toasts" :key="t.id" :style="{background:t.type==='success'?'#065f46':t.type==='error'?'#991b1b':'var(--primary)',color:'#fff',padding:'8px 16px',borderRadius:'8px',fontSize:'13px',boxShadow:'0 4px 12px rgba(0,0,0,.15)',maxWidth:'360px'}">{{ t.text }}</div></div>`,
});

/* Param Templates Modal */
app.component('param-templates', {
  props: ['open'],
  emits: ['close'],
  data() { return { name:'', question:'', sql:'' }; },
  methods: {
    save() { if(!this.name||!this.question)return; Q.saveParamTemplate(this.name,this.question,this.sql); this.name='';this.question='';this.sql=''; },
  },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="max-width:700px;max-height:75vh"><h2>📋 查询参数模板 <button class="modal-close" @click="$emit('close')">✕</button></h2><div style="display:flex;gap:12px;flex:1;overflow:hidden"><div style="width:200px;border-right:1px solid var(--border);overflow-y:auto"><div v-if="!Q.paramTemplates.length" class="empty-state">暂无模板</div><div v-for="t in Q.paramTemplates" :key="t.id" style="padding:6px 8px;cursor:pointer;font-size:11px" @click="Q.applyParamTemplate(t)"><strong>{{ t.name }}</strong><div style="color:var(--text-muted);font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{{ t.question }}</div></div></div><div style="flex:1;display:flex;flex-direction:column;gap:6px"><input v-model="name" placeholder="模板名称" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><input v-model="question" placeholder="自然语言模板" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><textarea v-model="sql" placeholder="SQL 模板 (可选)" rows="6" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><button class="btn btn-sm btn-primary" @click="save">💾 保存模板</button></div></div></div></div>`,
});

/* Shortcuts Modal */
app.component('shortcuts-modal', {
  props: ['open'],
  emits: ['close'],
  data() { return { shortcuts: [
    {key:'Ctrl+Enter', desc:'发送查询'},{key:'Ctrl+K', desc:'切换暗色/亮色'},
    {key:'Ctrl+B', desc:'切换Schema面板'},{key:'Ctrl+H', desc:'切换历史面板'},
    {key:'/', desc:'聚焦输入框'},{key:'Escape', desc:'关闭弹窗'},
    {key:'Enter', desc:'发送查询（输入框聚焦时）'},{key:'Shift+Enter', desc:'输入框换行'},
  ]}; },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="max-width:500px"><h2>⌨️ 快捷键 <button class="modal-close" @click="$emit('close')">✕</button></h2><table style="width:100%;font-size:13px;border-collapse:collapse"><tr v-for="s in shortcuts" :key="s.key" style="border-bottom:1px solid var(--border)"><td style="padding:8px 12px;font-family:monospace;font-weight:600;color:var(--primary)">{{ s.key }}</td><td style="padding:8px 12px">{{ s.desc }}</td></tr></table></div></div>`,
});

/* TPL Modal */
app.component('tpl-modal', {
  props: ['open'], emits: ['close'],
  data() { return { editingId:null, name:'', desc:'', sys:'', usr:'', vars:{}, tplList:[] }; },
  async mounted() { try{const r=await fetch('/api/v1/prompts/variables').then(r=>r.json());this.vars=r.variables||{};}catch(e){} },
  methods: {
    async _initModal() { await this.load(); if(this.tplList.length)this.select(this.tplList[0].id); else this.newTpl(); },
    async load() { try{this.tplList=await fetch('/api/v1/prompts').then(r=>r.json());}catch(e){} },
    select(id) { const t=this.tplList.find(x=>x.id===id); if(!t)return; this.editingId=id; this.name=t.name; this.desc=t.description; this.sys=t.system_prompt; this.usr=t.user_prompt; },
    newTpl() { this.editingId='__new__'; this.name=''; this.desc=''; this.sys=''; this.usr=''; },
    insertVar(v) { this.sys += '{'+v+'}'; },
    async save() { if(!this.name||!this.sys)return alert('名称和System Prompt不能为空'); const body=JSON.stringify({name:this.name,description:this.desc,system_prompt:this.sys,user_prompt:this.usr}); if(this.editingId==='__new__'){const r=await fetch('/api/v1/prompts',{method:'POST',headers:{'Content-Type':'application/json'},body});const t=await r.json();this.editingId=t.id;}else{await fetch('/api/v1/prompts/'+this.editingId,{method:'PUT',headers:{'Content-Type':'application/json'},body});} await this.load(); await Q.loadTemplates(); alert('✅ 已保存'); },
    async setDefault() { if(!this.editingId||this.editingId==='__new__')return; await fetch('/api/v1/prompts/'+this.editingId+'/default',{method:'POST'}); await this.load(); await Q.loadTemplates(); },
    async del() { if(!this.editingId||this.editingId==='__new__'||this.editingId.startsWith('builtin_'))return; if(!confirm('确定删除?'))return; await fetch('/api/v1/prompts/'+this.editingId,{method:'DELETE'}); this.editingId=null; await this.load(); await Q.loadTemplates(); },
  },
  computed: { isBuiltin() { return (this.editingId||'').startsWith('builtin_'); } },
  mounted() { this._initModal(); },
  template: '<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:960px;height:80vh"><h2>📝 Prompt 模板 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2><div style="display:flex;gap:14px;flex:1;overflow:hidden"><div style="width:200px;border-right:1px solid var(--border);overflow-y:auto"><button class="btn btn-sm btn-primary" @click="newTpl" style="width:100%;margin-bottom:6px">+ 新建</button><div v-for="t in tplList" :key="t.id" style="padding:6px 8px;cursor:pointer;border-radius:4px;font-size:11px;margin-bottom:1px" :style="{background:editingId===t.id?\'var(--primary-light)\':\'\',borderLeft:editingId===t.id?\'2px solid var(--primary)\':\'\'}" @click="select(t.id)">{{ t.name }} <span v-if="t.is_default" style="font-size:9px;color:var(--success)">默认</span><span v-if="(t.id||\'\').indexOf(\'builtin_\')===0" style="font-size:9px;color:var(--text-dim)"> 内置</span></div></div><div style="flex:1;display:flex;flex-direction:column;gap:6px;overflow-y:auto"><div style="display:flex;flex-wrap:wrap;gap:3px"><span v-for="(desc,k) in vars" :key="k" style="font-size:10px;background:var(--primary-light);color:var(--primary);padding:2px 6px;border-radius:3px;cursor:pointer;font-family:monospace" @click="insertVar(k)" :title="desc">{{ \'{\'+k+\'}\' }}</span></div><input v-model="name" placeholder="模板名称" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><input v-model="desc" placeholder="用途说明" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><label style="font-size:11px;color:var(--text-muted)">System Prompt</label><textarea v-model="sys" rows="10" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><label style="font-size:11px;color:var(--text-muted)">User Prompt</label><textarea v-model="usr" rows="3" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><div style="display:flex;gap:6px;justify-content:flex-end"><button class="btn btn-sm btn-ghost" @click="insertJSON" style="color:var(--primary)">📋 JSON示例</button><button class="btn btn-sm btn-ghost" @click="setDefault">⭐ 设为默认</button><button class="btn btn-sm btn-ghost" @click="del" style="color:var(--danger)" :disabled="isBuiltin">🗑 删除</button><button class="btn btn-sm btn-primary" @click="save" :disabled="isBuiltin">💾 保存</button></div></div></div></div></div>',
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
    async save() { if(this.isBuiltin) return; if(!this.name||!this.insightPrompt)return alert('名称和洞察 Prompt 不能为空'); this.jsonError=''; if(this.jsonFormat && this.jsonTemplate.trim()){ try{ JSON.parse(this.jsonTemplate.trim()); }catch(e){ this.jsonError='❌ JSON格式错误: '+e.message; return; } } const body=JSON.stringify({name:this.name,description:this.desc,insight_system_prompt:this.insightPrompt,followup_system_prompt:this.followupPrompt,json_format:this.jsonFormat, json_template:this.jsonTemplate}); if(this.editingId==='__new__'){const r=await fetch('/api/v1/insight-templates',{method:'POST',headers:{'Content-Type':'application/json'},body});const t=await r.json();this.editingId=t.id;}else{await fetch('/api/v1/insight-templates/'+this.editingId,{method:'PUT',headers:{'Content-Type':'application/json'},body});} await this.load(); await Q.loadInsightTemplates(); this.saved=true; setTimeout(()=>{ this.saved=false; }, 2000); },
    async setDefault() { if(!this.editingId||this.editingId==='__new__')return; await fetch('/api/v1/insight-templates/'+this.editingId+'/default',{method:'POST'}); await this.load(); await Q.loadInsightTemplates(); },
    async del() { if(!this.editingId||this.editingId==='__new__'||this.editingId.startsWith('builtin_'))return; if(!confirm('确定删除?'))return; await fetch('/api/v1/insight-templates/'+this.editingId,{method:'DELETE'}); this.editingId=null; await this.load(); await Q.loadInsightTemplates(); },
    insertJSON() { this.showJsonPreview=!this.showJsonPreview; },
  },
  computed: { isBuiltin() { return (this.editingId||'').startsWith('builtin_'); } },
  mounted() { this._initModal(); },
  template: '<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:800px;height:75vh"><h2>🧠 洞察 Prompt 模板 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2><div style="display:flex;gap:14px;flex:1;overflow:hidden"><div style="width:200px;border-right:1px solid var(--border);overflow-y:auto"><button class="btn btn-sm btn-primary" @click="newTpl" style="width:100%;margin-bottom:6px">+ 新建</button><div v-for="t in tplList" :key="t.id" style="padding:6px 8px;cursor:pointer;border-radius:4px;font-size:11px;margin-bottom:1px" :style="{background:editingId===t.id?\'var(--primary-light)\':\'\',borderLeft:editingId===t.id?\'2px solid var(--primary)\':\'\'}" @click="select(t.id)">{{ t.name }} <span v-if="t.is_default" style="font-size:9px;color:var(--success)">默认</span><span v-if="(t.id||\'\').indexOf(\'builtin_\')===0" style="font-size:9px;color:var(--text-dim)"> 内置</span></div></div><div style="flex:1;display:flex;flex-direction:column;gap:6px;overflow-y:auto"><div v-if="isBuiltin" class="hint-info" style="border-radius:6px;padding:8px 12px;font-size:11px;display:flex;align-items:center;gap:6px"<span>🔒</span> 内置模板不可修改，请点 <strong>+ 新建</strong> 创建副本后自定义编辑</div><div style="display:flex;align-items:center;gap:8px;margin-bottom:4px"><label class="toggle"><input type="checkbox" v-model="jsonFormat" :disabled="isBuiltin"><span class="slider"></span></label><span style="font-size:12px;color:var(--text)">JSON 格式输出</span><span style="font-size:10px;color:var(--text-muted)">（卡片模式需要 JSON 格式）</span></div><input v-model="name" placeholder="模板名称" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px" :disabled="isBuiltin"><input v-model="desc" placeholder="用途说明" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px"><label style="font-size:11px;color:var(--text-muted)">洞察 System Prompt</label><textarea v-model="insightPrompt" rows="10" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><label style="font-size:11px;color:var(--text-muted)">追问 System Prompt</label><textarea v-model="followupPrompt" rows="4" style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--border);border-radius:4px;resize:vertical"></textarea><div v-if="jsonFormat" style="margin-top:4px"><label style="font-size:11px;color:var(--text-muted)">🃏 JSON 卡片模板 (定义卡片标题和数量)</label><textarea v-model="jsonTemplate" rows="5" :disabled="isBuiltin"  style="font-family:var(--mono);font-size:11px;padding:8px;border:1px solid var(--primary);border-radius:4px;resize:vertical;width:100%;background:var(--primary-light)" ></textarea><div v-if="jsonError" style="font-size:11px;color:var(--danger);margin-top:2px">{{ jsonError }}</div></div><div v-if="showJsonPreview" class="json-preview-card"><div class="json-preview-header"><strong>📋 JSON 输出格式预览</strong><button @click="showJsonPreview=false">✕</button></div><pre>{\n  &quot;cards&quot;: [\n    { &quot;title&quot;: &quot;标题1&quot;, &quot;body&quot;: &quot;内容1&quot; },\n    { &quot;title&quot;: &quot;标题2&quot;, &quot;body&quot;: &quot;内容2&quot; }\n  ]\n}</pre></div><div style="display:flex;gap:6px;justify-content:flex-end;align-items:center"><span v-if="saved" style="font-size:11px;color:var(--success);font-weight:500">✅ 已保存</span><button class="btn btn-sm btn-ghost" @click="insertJSON" style="color:var(--primary)">📋 JSON格式预览</button><button class="btn btn-sm btn-ghost" @click="setDefault">⭐ 设为默认</button><button class="btn btn-sm btn-ghost" @click="del" style="color:var(--danger)" :disabled="isBuiltin">🗑 删除</button><button class="btn btn-sm btn-primary" @click="save" :disabled="isBuiltin">💾 保存</button></div></div></div></div></div>',
});

/* Semantic Modal */
app.component('semantic-modal', {
  props: ['open'], emits: ['close'],
  data() { return { tab:'terms', sdata:{terms:[],metrics:[],relations:[]}, loading:false, aiBusy:false,
    selectedFolder:'', showNewFolder:false, newFolderName:'', showForm:false, search:'',
    selectedItems:[], batchMode:false, showBatchMove:false, testQuery:'', testResult:null,
    suggestions:[], showSuggest:false, suggestLoading:false,
    editing:null, form:{name:'',aliases:'',definition:'',sql_fragment:'',tags:'',category:'',
      expr:'',default_table:'',default_filter:'',format:'',target:'',
      from_col:'',to_col:'',join_type:'LEFT JOIN',description:''} }; },
  computed: {
    folders() {
      // 保持存储顺序 + 追加数据中出现的未存储分组
      const stored = this.tab==='terms'?(this.sdata.term_folders||[]):(this.sdata.metric_folders||[]);
      const result = [...stored];
      const list = this.tab==='terms'?this.sdata.terms:this.tab==='metrics'?this.sdata.metrics:[];
      list.forEach(x => { if (x.category && !result.includes(x.category)) result.push(x.category); });
      return result;
    },
    folderItems() {
      const cat = this.selectedFolder || '';
      const list = this.tab==='terms'?this.sdata.terms:this.tab==='metrics'?this.sdata.metrics:[];
      if (!cat) return [];
      const q = this.search.toLowerCase();
      return list.filter(x => x.category === cat && (!q || x.name.toLowerCase().includes(q) || (x.aliases||'').toLowerCase().includes(q) || (x.definition||'').toLowerCase().includes(q)));
    },
  },
  methods: {
    async load() { this.loading=true; this.sdata={terms:[],metrics:[],relations:[],term_folders:[],metric_folders:[]}; try{this.sdata=await fetch('/api/v1/semantic').then(r=>r.json()); this.sdata.term_folders=this.sdata.term_folders||[]; this.sdata.metric_folders=this.sdata.metric_folders||[]; try{this.stats=await fetch('/api/v1/semantic/stats').then(r=>r.json());}catch(e){this.stats={};} }catch(e){} this.loading=false; },
    heat(id) { const n= (this.stats||{})[id]||0; if(n>=20)return'🔥🔥🔥'; if(n>=10)return'🔥🔥'; if(n>=5)return'🔥'; return''; },
    resetForm() { this.form={name:'',aliases:'',definition:'',sql_fragment:'',tags:'',category:this.selectedFolder,expr:'',default_table:'',default_filter:'',format:'',target:'',from_col:'',to_col:'',join_type:'LEFT JOIN',description:''}; this.editing=null; this.showForm=false; },
    selectFolder(f) { this.selectedFolder=f; this.resetForm(); this.showSuggest=false; this.suggestions=[]; this.selectedItems=[]; this.batchMode=false; },
    toggleSelect(item) { const idx=this.selectedItems.findIndex(x=>x.id===item.id); if(idx>=0) this.selectedItems.splice(idx,1); else this.selectedItems.push(item); this.batchMode=this.selectedItems.length>0; },
    toggleSelectAll() { if(this.selectedItems.length===this.folderItems.length) this.selectedItems=[]; else this.selectedItems=[...this.folderItems]; this.batchMode=this.selectedItems.length>0; },
    async batchDelete() { const t=this.tab==='terms'?'term':'metric'; for(const item of this.selectedItems){await fetch('/api/v1/semantic/'+t+'s/'+item.id,{method:'DELETE'});} this.selectedItems=[];this.batchMode=false; await this.load(); },
    toggleBatchMove() { this.showBatchMove=!this.showBatchMove; },
    async batchMoveTo(cat) { const t=this.tab==='terms'?'term':'metric'; for(const item of this.selectedItems){await fetch('/api/v1/semantic/'+t+'s/'+item.id,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({category:cat})});} this.selectedItems=[];this.batchMode=false;this.showBatchMove=false; await this.load(); },
    editTerm(t) { this.resetForm(); this.editing={type:'term',id:t.id}; Object.assign(this.form,t); this.showForm=true; },
    editMetric(m) { this.resetForm(); this.editing={type:'metric',id:m.id}; Object.assign(this.form,m); this.showForm=true; },
    editRelation(r) { this.resetForm(); this.editing={type:'relation',id:r.id}; Object.assign(this.form,r); this.showForm=true; },
    newItem() { this.resetForm(); this.form.category=this.selectedFolder; this.showForm=true; },
    async save() {
      if (!this.form.name && !this.form.from_col) return;
      if (this.selectedFolder && !this.form.category) this.form.category = this.selectedFolder;
      const t=this.tab==='terms'?'term':this.tab==='metrics'?'metric':'relation';
      const url='/api/v1/semantic/'+t+'s'+(this.editing?'/'+this.editing.id:'');
      const method=this.editing?'PUT':'POST';
      await fetch(url,{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(this.form)});
      const isNew = !this.editing;
      await this.load();
      if (isNew) {
        // 持续新增：清空表单但保留分组
        this.editing = null;
        this.form = {name:'',aliases:'',definition:'',sql_fragment:'',tags:'',category:this.selectedFolder,expr:'',default_table:'',default_filter:'',format:'',target:'',from_col:'',to_col:'',join_type:'LEFT JOIN',description:''};
      } else {
        this.resetForm();
      }
    },
    async del() { if(!this.editing)return; await fetch('/api/v1/semantic/'+this.tab+'/'+this.editing.id,{method:'DELETE'}); this.resetForm(); await this.load(); },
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
      this.aiBusy = true;
      try {
        const r = await fetch('/api/v1/polish-text', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ text }) });
        const d = await r.json();
        if (d.polished && d.polished.length > 3 && d.polished !== text) this.form[field] = d.polished.trim();
      } catch(e) {}
      this.aiBusy = false;
    },
    async importPreset(name) {
      try {
        if (!confirm('导入「'+name+'」预设？已有数据不会被覆盖。')) return;
        const r = await fetch('/api/v1/semantic/presets/'+encodeURIComponent(name), { method:'POST' });
        const d = await r.json();
        if (r.ok) { Q.toast('已导入 '+d.imported.terms+' 术语, '+d.imported.metrics+' 指标', 'success'); await this.load(); }
        else Q.toast('导入失败', 'error');
      } catch(e) { Q.toast('导入失败', 'error'); }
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
          body: JSON.stringify({ category: this.selectedFolder, existing: items }) });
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
    renderGraph() {
      const el = document.getElementById('semantic-graph'); if (!el) return;
      if (this._graph) this._graph.dispose();
      const hasData = (this.sdata.terms||[]).length + (this.sdata.metrics||[]).length + (this.sdata.relations||[]).length > 0;
      if (!hasData) {
        el.innerHTML = '<div style="display:flex;align-items:center;justify-content:center;height:100%;color:var(--text-muted);font-size:13px"><div style="text-align:center">🕸️<br><br>暂无术语/指标/关联数据<br><br><span style="font-size:11px">请在术语/指标 tab 配置数据后查看</span></div></div>'; return;
      }
      el.style.width = '100%'; el.style.height = '100%';
      const nodes = [], links = [], nameSet = new Set();
        const colors = { term: '#4f46e5', metric: '#059669', table: '#d97706' };
        // 术语节点
        this.sdata.terms.forEach(t => {
          if (nameSet.has(t.name)) return; nameSet.add(t.name);
          nodes.push({ name: t.name, category: 'term', symbolSize: 28, itemStyle: { color: colors.term } });
        });
        // 指标节点
        this.sdata.metrics.forEach(m => {
          if (nameSet.has(m.name)) return; nameSet.add(m.name);
          nodes.push({ name: m.name, category: 'metric', symbolSize: 28, itemStyle: { color: colors.metric } });
        });
        // 关系：术语↔指标 同分组
        this.sdata.terms.forEach(t => {
          this.sdata.metrics.forEach(m => {
            if (t.category === m.category && t.category) {
              links.push({ source: t.name, target: m.name, lineStyle: { color: '#94a3b8', width: 1, type: 'dashed' } });
            }
          });
        });
        // 关系：指标→表
        this.sdata.metrics.forEach(m => {
          if (m.default_table) {
            const tbl = m.default_table.split(' ')[0];
            if (!nameSet.has(tbl)) { nameSet.add(tbl); nodes.push({ name: tbl, category: 'table', symbolSize: 22, itemStyle: { color: colors.table } }); }
            links.push({ source: m.name, target: tbl, lineStyle: { color: colors.table, width: 2 } });
          }
        });
        // 关系：表↔表 (来自表关联)
        (this.sdata.relations||[]).forEach(r => {
          const fromTbl = (r.from_col||'').split('.')[0];
          const toTbl = (r.to_col||'').split('.')[0];
          if (fromTbl && toTbl) {
            if (!nameSet.has(fromTbl)) { nameSet.add(fromTbl); nodes.push({ name: fromTbl, category: 'table', symbolSize: 22, itemStyle: { color: colors.table } }); }
            if (!nameSet.has(toTbl)) { nameSet.add(toTbl); nodes.push({ name: toTbl, category: 'table', symbolSize: 22, itemStyle: { color: colors.table } }); }
            links.push({ source: fromTbl, target: toTbl, label: { show: true, formatter: r.join_type.replace(' JOIN',''), fontSize: 9 }, lineStyle: { color: '#f59e0b', width: 2, curveness: 0.2 } });
          }
        });
        this._graph = echarts.init(el);
        this._graph.setOption({
          tooltip: { formatter: p => p.dataType==='edge'?p.data.source+' → '+p.data.target:p.data.name },
          legend: { data: [{name:'术语',itemStyle:{color:colors.term}},{name:'指标',itemStyle:{color:colors.metric}},{name:'表',itemStyle:{color:colors.table}}], bottom: 0 },
          series: [{ type: 'graph', layout: 'force', roam: true, force: { repulsion: 200, edgeLength: [100, 250] }, data: nodes, links, label: { show: true, fontSize: 10, formatter: p => p.name.length>8?p.name.slice(0,8)+'...':p.name }, emphasis: { focus: 'adjacency' } }]
        });
    },
    async doTest() {
      const q = this.testQuery.trim(); if (!q) { this.testResult=null; return; }
      try { const r = await fetch('/api/v1/semantic/test',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q})}); this.testResult = await r.json(); } catch(e) { this.testResult = null; }
    },
    async addSuggestion(sug) {
      const t = this.tab==='terms'?'term':'metric';
      try {
        const body = t==='term'
          ? { name: sug.name, aliases: sug.alias, definition: sug.detail, category: this.selectedFolder }
          : { name: sug.name, aliases: sug.alias, expr: sug.detail, category: this.selectedFolder };
        const r = await fetch('/api/v1/semantic/'+t+'s', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body) });
        if (r.ok) { sug.added = true; await this.load(); }
      } catch(e) {}
    },
    async importSemanticFile() {
      const input = document.createElement('input'); input.type='file'; input.accept='.xlsx';
      input.onchange = async () => {
        const file = input.files[0]; if (!file) return;
        const form = new FormData(); form.append('file', file);
        try {
          const r = await fetch('/api/v1/semantic/import', { method:'POST', body: form });
          const d = await r.json();
          if (r.ok) { Q.toast('已导入 '+d.imported.terms+' 术语, '+d.imported.metrics+' 指标', 'success'); await this.load(); }
          else Q.toast('导入失败', 'error');
        } catch(e) { Q.toast('导入失败', 'error'); }
      };
      input.click();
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
  },
  mounted() { this.load(); },
  watch: { open(v) { if(v){this.load();this.resetForm();this.selectedFolder='';} }, tab() { this.selectedFolder=''; this.resetForm(); if (this.tab==='graph') setTimeout(()=>this.renderGraph(), 100); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:860px;height:80vh"><h2>🏷️ 语义层配置 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div style="display:flex;gap:0;border-bottom:2px solid var(--border);margin-bottom:0">
      <button @click="tab='terms'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='terms'?'var(--primary)':'transparent'),color:tab==='terms'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='terms'?'600':'400'}">📝 业务术语 <span style="font-size:10px;opacity:.6">({{ sdata.terms.length }})</span></button>
      <button @click="tab='metrics'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='metrics'?'var(--primary)':'transparent'),color:tab==='metrics'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='metrics'?'600':'400'}">📊 业务指标 <span style="font-size:10px;opacity:.6">({{ sdata.metrics.length }})</span></button>
      <button @click="tab='relations'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='relations'?'var(--primary)':'transparent'),color:tab==='relations'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='relations'?'600':'400'}">🔗 表关联 <span style="font-size:10px;opacity:.6">({{ sdata.relations.length }})</span></button>
      <button @click="tab='graph'" :style="{flex:1,border:'none',background:'none',padding:'10px 0',cursor:'pointer',fontSize:'13px',borderBottom:'2px solid '+(tab==='graph'?'var(--primary)':'transparent'),color:tab==='graph'?'var(--primary)':'var(--text-muted)',marginBottom:'-2px',fontWeight:tab==='graph'?'600':'400'}">🕸️ 图谱</button>
    </div>
    <div v-if="tab!=='relations'&&tab!=='graph'" style="display:flex;align-items:center;gap:6px;padding:4px 0;flex-wrap:wrap"><span style="font-size:10px;color:var(--text-dim)">📥 预设:</span><button v-for="p in ['公安','金融','电商','医疗','制造','法律']" :key="p" @click="importPreset(p)" style="font-size:10px;border:1px solid var(--border);border-radius:14px;background:var(--bg);color:var(--text-muted);cursor:pointer;padding:3px 10px;white-space:nowrap;transition:all .15s" @mouseenter="$event.currentTarget.style.borderColor='var(--primary)';$event.currentTarget.style.color='var(--primary)'" @mouseleave="$event.currentTarget.style.borderColor='var(--border)';$event.currentTarget.style.color='var(--text-muted)'">{{ p }}</button><span style="flex:1"></span><button @click="exportSemantic()" style="font-size:10px;border:1px solid var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;padding:3px 8px;white-space:nowrap">📤 导出</button><button @click="importSemanticFile()" style="font-size:10px;border:1px solid var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;padding:3px 8px;white-space:nowrap">📥 Excel</button></div>
    <div v-show="!loading" style="display:flex;gap:6px;padding:6px 0"><input v-model="search" placeholder="搜索术语/指标..." style="flex:1;font-size:11px;padding:6px 10px;border:1px solid var(--border);border-radius:6px;outline:none;background:var(--bg);color:var(--text)"><button v-if="search" @click="search=''" style="font-size:11px;border:none;background:none;color:var(--text-dim);cursor:pointer">✕ 清除</button></div>
    <div v-if="loading" style="text-align:center;padding:40px"><span class="spinner"></span> 加载中...</div>
    <div v-else style="flex:1;overflow-y:auto;margin-top:10px">
      <!-- 术语/指标：左右布局 -->
      <div v-if="tab!=='relations'&&tab!=='graph'" style="display:flex;gap:0;height:100%">
        <div style="width:175px;border-right:1px solid var(--border);overflow-y:auto;flex-shrink:0;padding-right:10px;display:flex;flex-direction:column">
          <div style="font-size:9px;color:var(--text-dim);padding:0 8px 6px;letter-spacing:.5px;text-transform:uppercase">分组目录</div>
          <div v-if="!showNewFolder" style="margin-bottom:8px">
            <button @click="showNewFolder=true;newFolderName=''" style="width:100%;padding:6px;border:1px dashed var(--primary);border-radius:6px;background:var(--primary-light);color:var(--primary);cursor:pointer;font-size:11px;text-align:center;transition:all .15s">+ 新建分组</button>
          </div>
          <div v-if="showNewFolder" style="display:flex;gap:4px;margin-bottom:8px">
            <input v-model="newFolderName" @keydown.enter="createFolder()" @keydown.escape="showNewFolder=false;newFolderName=''" placeholder="分组名称" autofocus style="flex:1;font-size:11px;padding:5px 8px;border:1px solid var(--primary);border-radius:4px;outline:none;background:var(--bg);color:var(--text)">
            <button @click="createFolder()" style="font-size:11px;border:none;border-radius:4px;background:var(--primary);color:#fff;cursor:pointer;padding:5px 10px;white-space:nowrap">创建</button>
            <button @click="showNewFolder=false" style="font-size:11px;border:none;background:none;color:var(--text-dim);cursor:pointer;padding:5px 4px">✕</button>
          </div>
          <div v-for="f in folders" :key="f" @click="selectFolder(f)" style="padding:7px 10px;cursor:pointer;border-radius:6px;font-size:12px;margin-bottom:2px;display:flex;align-items:center;gap:6px;transition:all .1s" :style="{background:selectedFolder===f?'var(--primary-light)':'transparent',color:selectedFolder===f?'var(--primary)':'var(--text)'}">
            <span style="font-size:14px">{{ selectedFolder===f?'📂':'📁' }}</span>
            <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" v-html="highlight(f)"></span>
            <span style="font-size:9px;color:var(--text-dim);flex-shrink:0">{{ (tab==='terms'?sdata.terms:sdata.metrics).filter(x=>x.category===f).length }}</span>
          </div>
        </div>
        <div style="flex:1;overflow-y:auto;padding-left:14px;display:flex;flex-direction:column;gap:10px">
          <div v-if="!selectedFolder" style="flex:1;display:flex;align-items:center;justify-content:center;color:var(--text-dim);font-size:13px">
            <div style="text-align:center"><div style="font-size:32px;margin-bottom:8px;opacity:.4">📁</div><div>选择左侧分组或新建一个</div></div>
          </div>
          <template v-if="selectedFolder">
          <div style="display:flex;align-items:center;gap:8px;padding-bottom:6px;border-bottom:1px solid var(--border)">
            <span style="font-size:14px;font-weight:600;color:var(--text)" v-html="highlight(selectedFolder)"></span>
            <span @click="toggleSelectAll()" style="font-size:10px;color:var(--text-dim);cursor:pointer;user-select:none" :title="'全选/取消'">{{ folderItems.length }} 项{{ selectedItems.length?' (已选'+selectedItems.length+')':'' }}</span>
            <button @click="aiSuggest()" style="padding:5px 10px;border:1px dashed var(--primary);border-radius:5px;background:none;color:var(--primary);cursor:pointer;font-size:10px;white-space:nowrap" title="AI 根据分组和已有数据生成建议">🤖 生成</button>
            <button @click="newItem()" style="margin-left:auto;padding:5px 12px;border:none;border-radius:5px;background:var(--primary);color:#fff;cursor:pointer;font-size:11px;font-weight:500">+ 新增</button>
          </div>
          <!-- 条目卡片 -->
          <div v-if="folderItems.length" style="display:flex;flex-direction:column;gap:4px">
            <div v-for="item in folderItems" :key="item.id" style="padding:10px 12px;cursor:pointer;border-radius:8px;border:1px solid var(--border);font-size:12px;display:flex;align-items:center;gap:8px;transition:all .15s;background:var(--surface)" :style="{borderColor:editing&&editing.id===item.id?'var(--primary)':selectedItems.some(x=>x.id===item.id)?'var(--primary)':'var(--border)'}">
              <input type="checkbox" :checked="selectedItems.some(x=>x.id===item.id)" @click.stop="toggleSelect(item)" style="flex-shrink:0;accent-color:var(--primary);cursor:pointer">
              <div @click="tab==='terms'?editTerm(item):editMetric(item)" style="display:flex;align-items:center;gap:8px;flex:1;min-width:0">
              <span style="font-size:16px;flex-shrink:0">{{ tab==='terms'?'📝':'📊' }}</span>
              <div style="flex:1;min-width:0">
                <div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" v-html="highlight(item.name)"></div><span v-if="heat(item.id)" style="font-size:10px;flex-shrink:0;margin-left:4px" :title="'命中 '+(stats[item.id]||0)+' 次'">{{ heat(item.id) }}</span>
                <div v-if="item.aliases" style="font-size:9px;color:var(--text-dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ item.aliases }}</div>
                <div v-if="item.definition" style="font-size:9px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:1px">{{ item.definition }}</div>
              </div>
              <button @click.stop="tab==='terms'?editTerm(item):editMetric(item);del()" style="background:none;border:none;color:var(--text-dim);cursor:pointer;font-size:13px;padding:2px 4px;flex-shrink:0;opacity:0;transition:opacity .15s" :style="{opacity:''}">${Icons.trash}</button>
            </div>
              </div>
            </div>
          </div>
          <!-- 批量工具栏 -->
          <div v-if="batchMode" style="display:flex;flex-direction:column;gap:6px;padding:8px 12px;background:var(--primary-light);border-radius:8px;font-size:11px">
            <div style="display:flex;align-items:center;gap:8px">
              <span style="color:var(--primary);font-weight:600">已选 {{ selectedItems.length }} 项</span>
              <button @click="toggleBatchMove()" style="font-size:10px;border:1px solid var(--primary);border-radius:4px;background:none;color:var(--primary);cursor:pointer;padding:3px 8px">📁 移动到</button>
              <button @click="batchDelete()" style="font-size:10px;border:1px solid var(--danger);border-radius:4px;background:none;color:var(--danger);cursor:pointer;padding:3px 8px">🗑 删除</button>
              <button @click="selectedItems=[];batchMode=false;showBatchMove=false" style="margin-left:auto;font-size:10px;border:none;background:none;color:var(--text-dim);cursor:pointer">取消选择</button>
            </div>
            <div v-if="showBatchMove" style="display:flex;gap:4px;flex-wrap:wrap">
              <button v-for="f in folders" :key="f" @click="batchMoveTo(f)" style="font-size:9px;border:1px solid var(--border);border-radius:12px;background:var(--bg);color:var(--text);cursor:pointer;padding:2px 10px;white-space:nowrap;transition:all .1s" @mouseenter="$event.currentTarget.style.borderColor='var(--primary)';$event.currentTarget.style.color='var(--primary)'" @mouseleave="$event.currentTarget.style.borderColor='var(--border)';$event.currentTarget.style.color='var(--text)'">{{ f }}</button>
            </div>
          </div>
          <!-- AI 建议面板 -->
          <div v-if="showSuggest" style="background:var(--surface);border:1px solid var(--primary);border-radius:10px;padding:12px;margin-top:4px">
            <div style="display:flex;align-items:center;margin-bottom:8px"><span style="font-size:12px;font-weight:600;color:var(--primary)">🤖 AI 建议</span><span style="font-size:9px;color:var(--text-dim);margin-left:6px">点击添加或编辑后添加</span><button @click="showSuggest=false;suggestions=[]" style="margin-left:auto;background:none;border:none;font-size:16px;cursor:pointer;color:var(--text-dim)">✕</button></div>
            <div v-if="suggestLoading" style="text-align:center;padding:16px"><span class="spinner"></span> 生成中...</div>
            <div v-else-if="!suggestions.length" style="font-size:11px;color:var(--text-muted);padding:8px">未能生成建议，请重试</div>
            <div v-else v-for="(sug,i) in suggestions" :key="i" style="display:flex;align-items:center;gap:6px;padding:6px 8px;border-bottom:1px solid var(--border);font-size:11px">
              <template v-if="!sug.editing">
                <span style="flex:1;font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ sug.name||'未命名' }}</span>
                <span v-if="sug.alias" style="font-size:9px;color:var(--text-dim);flex-shrink:0;max-width:80px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ sug.alias }}</span>
                <button @click="sug.editing=true" style="background:none;border:1px solid var(--border);border-radius:4px;cursor:pointer;font-size:10px;padding:2px 6px;color:var(--text-muted);flex-shrink:0">✏️</button>
                <button v-if="!sug.added" @click="addSuggestion(sug)" style="background:var(--primary);color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:10px;padding:3px 10px;flex-shrink:0;white-space:nowrap">+ 添加</button>
                <span v-else style="font-size:10px;color:var(--success);flex-shrink:0;white-space:nowrap">✅ 已添加</span>
              </template>
              <template v-else>
                <input v-model="sug.name" placeholder="名称" style="flex:1;font-size:10px;padding:3px 6px;border:1px solid var(--primary);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
                <input v-model="sug.alias" placeholder="别名" style="width:80px;font-size:10px;padding:3px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none">
                <button @click="sug.editing=false" style="background:none;border:none;cursor:pointer;font-size:14px;color:var(--primary);flex-shrink:0">✓</button>
              </template>
            </div>
          </div>
          <!-- 表单 -->
          <div v-if="showForm" style="background:var(--bg);border:1px solid var(--primary);border-radius:10px;padding:14px;margin-top:4px">
            <div style="font-size:11px;font-weight:600;color:var(--primary);margin-bottom:10px">
              {{ editing?'编辑'+(tab==='terms'?'术语':'指标'):'新增'+(tab==='terms'?'术语':'指标') }}
              <span v-if="editing" @click="editing=null;showForm=false" style="float:right;cursor:pointer;font-size:16px;color:var(--text-dim)">✕</span>
            </div>
            <template v-if="tab==='terms'">
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">名称 *</label><input v-model="form.name" placeholder="如: 高价值客户" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">别名</label><input v-model="form.aliases" placeholder="VIP, 大客户" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
              </div>
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">一句话定义</label>
              <div style="position:relative">
                <input v-model="form.definition" placeholder="累计消费金额超过 10,000 的用户" style="width:100%;padding:7px 30px 7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
                <button @click="aiPolish('definition')" style="position:absolute;right:8px;top:50%;transform:translateY(-50%);background:none;border:none;cursor:pointer;font-size:14px;padding:2px" title="AI 润色">🪄</button>
              </div>
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">SQL 片段</label>
              <div style="position:relative">
                <textarea v-model="form.sql_fragment" rows="3" placeholder="user_id IN (SELECT user_id FROM orders GROUP BY user_id HAVING SUM(amount) > 10000)" style="width:100%;padding:7px 30px 7px 10px;border:1px solid var(--border);border-radius:6px;font-size:11px;font-family:var(--mono);resize:vertical;background:var(--surface);color:var(--text);outline:none"></textarea>
                <button @click="aiPolish('sql_fragment')" style="position:absolute;right:8px;top:8px;background:none;border:none;cursor:pointer;font-size:14px;padding:2px" title="AI 润色">🪄</button>
              </div>
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">标签</label>
              <input v-model="form.tags" placeholder="用户, 分层" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
            </template>
            <template v-if="tab==='metrics'">
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px">
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">指标名 *</label><input v-model="form.name" placeholder="如: 毛利率" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">别名</label><input v-model="form.aliases" placeholder="margin, 毛利" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
              </div>
              <label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block;margin-top:8px">SQL 表达式 *</label>
              <div style="position:relative">
                <textarea v-model="form.expr" rows="3" placeholder="(SUM(amount)-SUM(cost))/SUM(amount)*100" style="width:100%;padding:7px 30px 7px 10px;border:1px solid var(--border);border-radius:6px;font-size:11px;font-family:var(--mono);resize:vertical;background:var(--surface);color:var(--text);outline:none"></textarea>
                <button @click="aiPolish('expr')" style="position:absolute;right:8px;top:8px;background:none;border:none;cursor:pointer;font-size:14px;padding:2px" title="AI 润色">🪄</button>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px">
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">默认表</label><input v-model="form.default_table" placeholder="orders o" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
                <div><label style="font-size:10px;color:var(--text-muted);margin-bottom:2px;display:block">默认过滤</label><input v-model="form.default_filter" placeholder="status='completed'" style="width:100%;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none"></div>
              </div>
            </template>
            <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px">
              <button v-if="editing" @click="del()" class="btn btn-sm btn-ghost" style="color:var(--danger)">🗑 删除</button>
              <button @click="save" class="btn btn-sm btn-primary">💾 {{ editing?'保存':'添加' }}</button>
            </div>
          </div>
        </template>
      </div>
      <!-- 关联关系 -->
      <div v-if="tab==='relations'" style="flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:8px">
        <!-- 说明卡片 -->
        <div style="background:var(--primary-light);border:1px solid var(--primary);border-radius:10px;padding:12px 16px;display:flex;align-items:center;gap:10px;flex-shrink:0">
          <span style="font-size:24px;flex-shrink:0">💡</span>
          <div style="flex:1;font-size:11px;line-height:1.6">
            <b style="color:var(--primary)">表关联</b> 告诉 LLM 两张表如何 JOIN。<br>
            问 <b>「每个用户的订单总额」</b> → LLM 自动写出 <code style="background:var(--bg);padding:1px 4px;border-radius:3px;font-size:10px">orders LEFT JOIN users ON orders.user_id = users.id</code>
          </div>
          <span style="font-size:9px;color:var(--text-dim);flex-shrink:0;writing-mode:vertical-rl;letter-spacing:2px">🕸️ 图谱可见</span>
        </div>
        <div style="display:flex;gap:6px;align-items:center;flex-shrink:0">
          <button @click="autoDiscover()" style="padding:6px 12px;border:none;border-radius:6px;background:var(--primary);color:#fff;cursor:pointer;font-size:11px;font-weight:500">🔍 发现外键</button>
          <button @click="resetForm();showForm=true" style="padding:6px 12px;border:1px dashed var(--border);border-radius:6px;background:none;color:var(--text-muted);cursor:pointer;font-size:11px">+ 手动添加</button>
        </div>
        <!-- 关联卡片列表 -->
        <div v-if="sdata.relations.length" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:6px">
          <div v-for="r in sdata.relations" :key="r.id" @click="editRelation(r)" style="padding:10px 14px;cursor:pointer;border-radius:8px;font-size:11px;border:1px solid var(--border);background:var(--surface);display:flex;align-items:center;gap:8px;transition:all .1s" :style="{borderColor:editing&&editing.id===r.id?'var(--primary)':'var(--border)'}">
            <span style="font-size:9px;padding:1px 6px;border-radius:6px;background:#eef2ff;color:#4f46e5;flex-shrink:0;font-weight:500" :title="r.from_col">{{ (r.from_col||'').split('.')[0] }}</span>
            <span style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;text-align:right">{{ (r.from_col||'').split('.').slice(1).join('.') }}</span>
            <span style="color:var(--primary);font-size:9px;flex-shrink:0;font-weight:600">{{ r.join_type.replace(' JOIN','') }}</span>
            <span style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1">{{ (r.to_col||'').split('.').slice(1).join('.') }}</span>
            <span style="font-size:9px;padding:1px 6px;border-radius:6px;flex-shrink:0;font-weight:500" class="er-tag" :title="r.to_col">{{ (r.to_col||'').split('.')[0] }}</span>
            <button @click.stop="editRelation(r);del()" style="background:none;border:none;color:var(--text-dim);cursor:pointer;font-size:12px;padding:2px;flex-shrink:0;opacity:0" :style="{opacity:''}">${Icons.trash}</button>
          </div>
        </div>
        <div v-else style="padding:30px;text-align:center;color:var(--text-muted);font-size:12px;border:1px dashed var(--border);border-radius:10px">
          <div style="font-size:24px;margin-bottom:8px;opacity:.4">🔗</div>
          <div>还没有表关联，点「🔍 发现外键」从数据库读取</div>
          <div style="font-size:10px;color:var(--text-dim);margin-top:4px">读取后，查询跨表问题时 LLM 自动知道怎么 JOIN</div>
        </div>
        <!-- 编辑表单 -->
        <div v-if="showForm" style="background:var(--bg);border:1px solid var(--primary);border-radius:10px;padding:12px;flex-shrink:0">
          <div style="font-size:12px;font-weight:600;color:var(--primary);margin-bottom:8px">{{ editing?'编辑':'添加' }}关联</div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
            <input v-model="form.from_col" placeholder="来源列: orders.user_id" style="flex:1;min-width:150px;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
            <select v-model="form.join_type" style="width:90px;padding:7px 8px;border:1px solid var(--border);border-radius:6px;font-size:11px;background:var(--surface);color:var(--text);outline:none;flex-shrink:0"><option>LEFT JOIN</option><option>INNER JOIN</option></select>
            <input v-model="form.to_col" placeholder="目标列: users.id" style="flex:1;min-width:150px;padding:7px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none">
            <button @click="save" class="btn btn-sm btn-primary" :disabled="!form.from_col" style="flex-shrink:0">💾 保存</button>
          </div>
        </div>
      </div>
    </div>
  </div></div>`,
});

/* Mask Config Modal */
app.component('mask-config-modal', {
  props: ['open'], emits: ['close'],
  data() { return { schema:[], config:{}, loading:false, search:'', expanded:{}, preview:{} }; },
  computed: {
    filteredSchema() { const q=this.search.toLowerCase(); if(!q)return this.schema; return this.schema.filter(t=>t.name.toLowerCase().includes(q)||(t.columns||[]).some(c=>c.name.toLowerCase().includes(q))); },
  },
  methods: {
    async load() { this.loading=true; try{const r=await fetch('/api/v1/schema');this.schema=(await r.json()).tables||[];}catch(e){} try{this.config=await fetch('/api/v1/masking/config').then(r=>r.json());}catch(e){} this.loading=false; },
    async setRule(table,col,rule) { await fetch('/api/v1/masking/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({table,column:col,rule})}); if(!this.config[table])this.config[table]={}; if(rule)this.config[table][col]=rule; else delete this.config[table][col]; },
    async batchApply() { if(!confirm('智能检测所有列并应用规则？已有手动规则的列不会被覆盖。'))return; for(const t of this.schema){for(const c of (t.columns||[])){if((this.config[t.name]||{})[c.name])continue; const r=this._guessRule(c.name,c.type); if(r){await this.setRule(t.name,c.name,r);}}} },
    _guessRule(name,type) { const n=(name||'').toLowerCase(); if(n.includes('phone')||n.includes('手机')||n.includes('电话'))return'手机号'; if(n.includes('id_card')||n.includes('身份证'))return'身份证'; if(n.includes('email')||n.includes('邮箱')||n.includes('mail'))return'邮箱'; if(n.includes('bank')||n.includes('银行卡'))return'银行卡'; if(n.includes('name')||n.includes('姓名')||n==='owner')return'姓名'; return''; },
    maskPreview(value, rule) { if(!value||!rule)return value; const sv=String(value); if(rule==='手机号')return sv.slice(0,3)+'****'+sv.slice(-4); if(rule==='身份证')return sv.slice(0,6)+'********'+sv.slice(-4); if(rule==='邮箱')return sv[0]+'****@'+sv.split('@')[1]; if(rule==='银行卡')return sv.slice(0,4)+'********'+sv.slice(-4); if(rule==='姓名')return sv.length>2?sv[0]+'*'.repeat(sv.length-2)+sv[sv.length-1]:sv[0]+'*'; return sv; },
  },
  mounted() { this.load(); },
  watch: { open(v) { if(v)this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:700px;height:80vh"><h2>🔒 脱敏配置 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div v-if="loading" style="text-align:center;padding:40px"><span class="spinner"></span></div>
    <div v-else style="display:flex;flex-direction:column;gap:6px;flex:1;overflow:hidden">
      <input v-model="search" placeholder="搜索表名或列名..." style="font-size:12px;padding:8px 12px;border:1px solid var(--border);border-radius:6px;outline:none;background:var(--bg);color:var(--text);flex-shrink:0">
      <div style="display:flex;gap:6px;flex-shrink:0;align-items:center"><span style="font-size:10px;color:var(--text-muted);flex:1">手动规则优先；留空自动检测。支持折叠/搜索。</span><button @click="batchApply()" style="font-size:10px;border:1px solid var(--primary);border-radius:4px;background:none;color:var(--primary);cursor:pointer;padding:4px 10px;white-space:nowrap">🔍 智能检测</button></div>
      <div style="flex:1;overflow-y:auto;display:flex;flex-direction:column;gap:6px">
        <div v-for="t in filteredSchema" :key="t.name" style="border:1px solid var(--border);border-radius:8px;overflow:hidden;flex-shrink:0">
          <div @click="expanded[t.name]=!expanded[t.name]" style="display:flex;align-items:center;padding:8px 12px;cursor:pointer;font-weight:600;font-size:12px;gap:6px;background:var(--bg)">{{ expanded[t.name]?\'📂\':\'📁\' }} {{ t.name }} <span style="font-size:10px;color:var(--text-dim);font-weight:400">{{ (t.columns||[]).length }} 列</span><span v-if="config[t.name]" style="font-size:10px;color:var(--primary);margin-left:auto">{{ Object.keys(config[t.name]).length }} 规则</span></div>
          <div v-if="expanded[t.name]" style="padding:4px 12px 8px">
            <div v-for="c in (t.columns||[])" :key="c.name" style="display:flex;align-items:center;gap:8px;padding:4px 0;font-size:11px;border-bottom:1px solid var(--border)">
              <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text)">{{ c.name }}</span>
              <span style="font-size:9px;color:var(--text-dim);width:60px;text-align:right;flex-shrink:0">{{ c.type }}</span>
              <select @change="setRule(t.name,c.name,$event.target.value)" :value="(config[t.name]||{})[c.name]||\'\'" style="font-size:10px;padding:3px 6px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text);outline:none;cursor:pointer"><option value="">自动</option><option value="手机号">手机号</option><option value="身份证">身份证</option><option value="邮箱">邮箱</option><option value="银行卡">银行卡</option><option value="姓名">姓名</option></select>
            </div>
          </div>
        </div>
      </div>
    </div>
  </div></div>`,
});

/* Email Schedule Modal */
app.component('email-schedule-modal', {
  props: ['open'], emits: ['close'],
  data() { return { cfg:{enabled:false,to:'',subject:'OctoEver 数据日报',smtp_host:'',smtp_port:587,smtp_user:'',smtp_pass:'',hour:9,minute:0,board_id:'',period:'daily',weekdays:[0,1,2,3,4],monthday:1}, msg:'', testing:false }; },
  methods: {
    async load() { try{this.cfg=await fetch('/api/v1/email-schedule').then(r=>r.json());}catch(e){} },
    async save() { await fetch('/api/v1/email-schedule',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(this.cfg)}); this.msg='已保存'; },
    async test() { this.testing=true; this.msg=''; await this.save(); try{const r=await fetch('/api/v1/email-schedule/test',{method:'POST'});const d=await r.json();this.msg=d.result||'';}catch(e){this.msg='测试失败: '+e.message;} this.testing=false; },
  },
  mounted() { this.load(); },
  watch: { open(v) { if(v)this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:520px"><h2>📧 定时邮件推送 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div style="display:flex;flex-direction:column;gap:8px">
      <label style="font-size:12px"><input type="checkbox" v-model="cfg.enabled" style="margin-right:6px">启用定时推送</label>
      <div style="display:grid;grid-template-columns:80px 1fr;gap:6px;align-items:center">
        <span style="font-size:11px;color:var(--text-muted)">收件人</span><input v-model="cfg.to" placeholder="admin@company.com" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">主题</span><input v-model="cfg.subject" placeholder="OctoEver 数据日报" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">SMTP</span><input v-model="cfg.smtp_host" placeholder="smtp.company.com" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">端口</span><input v-model.number="cfg.smtp_port" type="number" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none;width:80px">
        <span style="font-size:11px;color:var(--text-muted)">账号</span><input v-model="cfg.smtp_user" placeholder="noreply@company.com" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">密码</span><input v-model="cfg.smtp_pass" type="password" placeholder="SMTP 密码" style="padding:6px 8px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none">
        <span style="font-size:11px;color:var(--text-muted)">频率</span><div style="display:flex;gap:4px;align-items:center"><select v-model="cfg.period" style="padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px;background:var(--bg);color:var(--text);outline:none"><option value="daily">每天</option><option value="weekly">每周</option><option value="monthly">每月</option></select><template v-if="cfg.period==='weekly'"><span style="font-size:10px">周</span><select v-model="cfg.weekdays" multiple style="padding:4px;border:1px solid var(--border);border-radius:4px;font-size:10px;background:var(--bg);color:var(--text);outline:none;width:120px;height:60px"><option value="0">周一</option><option value="1">周二</option><option value="2">周三</option><option value="3">周四</option><option value="4">周五</option><option value="5">周六</option><option value="6">周日</option></select></template><template v-if="cfg.period==='monthly'"><span style="font-size:10px">日</span><input v-model.number="cfg.monthday" type="number" min="1" max="28" style="width:45px;padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px;text-align:center;background:var(--bg);color:var(--text);outline:none"></template></div>
        <span style="font-size:11px;color:var(--text-muted)">时间</span><div style="display:flex;gap:4px;align-items:center"><input v-model.number="cfg.hour" type="number" min="0" max="23" style="width:45px;padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px;text-align:center;background:var(--bg);color:var(--text);outline:none"><span>:</span><input v-model.number="cfg.minute" type="number" min="0" max="59" style="width:45px;padding:6px;border:1px solid var(--border);border-radius:4px;font-size:12px;text-align:center;background:var(--bg);color:var(--text);outline:none"></div>
      </div>
      <div style="display:flex;gap:8px;justify-content:flex-end;align-items:center">
        <span v-if="msg" style="font-size:11px;flex:1" :style="{color:msg.includes('成功')?'var(--success)':msg.includes(\'失败\')?'var(--danger)':'var(--text-muted)'}">{{ msg }}</span>
        <button @click="test()" :disabled="testing" class="btn btn-sm btn-ghost">{{ testing?'发送中...':'📧 测试' }}</button>
        <button @click="save()" class="btn btn-sm btn-primary">💾 保存</button>
      </div>
    </div>
  </div></div>`,
});

/* Share List Modal */
app.component('share-list-modal', {
  props: ['open'], emits: ['close'],
  data() { return { shares:[], loading:true }; },
  methods: {
    async load() { this.loading=true; try{this.shares=await fetch('/api/v1/shares/list').then(r=>r.json());}catch(e){} this.loading=false; },
    async del(sid) { if(!confirm('删除此分享？链接将立即失效。'))return; await fetch('/api/v1/shares/'+sid,{method:'DELETE'}); await this.load(); },
    copy(sid) { navigator.clipboard.writeText(location.origin+'/share/'+sid); Q.toast('已复制链接','success'); },
  },
  mounted() { this.load(); },
  watch: { open(v) { if(v)this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:560px;max-height:70vh"><h2>🔗 分享管理 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div v-if="loading" style="text-align:center;padding:30px"><span class="spinner"></span></div>
    <div v-else style="overflow-y:auto;flex:1">
      <div v-if="!shares.length" style="text-align:center;padding:40px;color:var(--text-muted);font-size:13px">暂无分享记录，查询结果后点 🔗 创建</div>
      <div v-for="s in shares" :key="s.id" style="display:flex;align-items:center;padding:8px 10px;border-bottom:1px solid var(--border);gap:8px;font-size:11px">
        <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ s.question||'未命名' }}</span>
        <span style="font-size:9px;color:var(--text-dim);flex-shrink:0">{{ s.created_at?.slice(0,10) }}</span>
        <button @click="copy(s.id)" style="background:none;border:none;cursor:pointer;font-size:12px;padding:2px 4px;color:var(--primary)">📋</button>
        <button @click="del(s.id)" style="background:none;border:none;cursor:pointer;font-size:12px;padding:2px 4px;color:var(--danger)">${Icons.trash}</button>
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
  },
  mounted() { this.loadActions(); this.load(); },
  watch: { open(v) { if(v){this.loadActions();this.load();} }, filter() { this.load(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:680px;max-height:78vh"><h2>📜 操作日志 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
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
        <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text-muted)">{{ l.detail }}</span>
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
    async delUser(uname) { if(!confirm('删除 '+uname+'?'))return; try{await fetch('/api/v1/admin/users/'+uname,{method:'DELETE'});await this.loadUsers();Q.toast('已删除','success');}catch(e){Q.toast('删除失败','error');} },
    async changeRole(uname, newRole) { try{await fetch('/api/v1/admin/users/'+uname,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({role:newRole})});await this.loadUsers();Q.toast('角色已更新','success');}catch(e){Q.toast('更新失败','error');} },
    async changePw() { if(!this.oldPw||!this.newPw){this.pwMsg='请填写新旧密码';return;} try{const r=await fetch('/api/v1/auth/password',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({old_password:this.oldPw,new_password:this.newPw})});const d=await r.json();this.pwMsg=r.ok?'✅ 密码已更新':'❌ '+(d.detail||'失败');if(r.ok){this.oldPw='';this.newPw='';}}catch(e){this.pwMsg='❌ 网络错误';} },
  },
  mounted() { this.loadUsers(); },
  watch: { open(v) { if(v)this.loadUsers(); } },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:560px;max-height:80vh"><h2><span v-html="iuser"></span> 用户管理 <button class="modal-close" @click="$emit(\'close\')">✕</button></h2>
    <div style="display:flex;flex-direction:column;gap:12px;flex:1;overflow:hidden">
      <div style="background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:10px 14px">
        <div style="font-weight:600;font-size:12px;margin-bottom:6px;display:flex;justify-content:space-between;align-items:center"><span>🔒 修改密码</span><button @click="App.logout()" style="display:inline-flex;align-items:center;gap:4px;padding:4px 12px;border:1px solid var(--danger);border-radius:6px;background:none;color:var(--danger);cursor:pointer;font-size:11px">${Icons.close} 登出</button></div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          <input v-model="oldPw" type="password" placeholder="旧密码" autocomplete="off" style="padding:6px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none;width:140px">
          <input v-model="newPw" type="password" placeholder="新密码" autocomplete="new-password" style="padding:6px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);color:var(--text);outline:none;width:140px">
          <button @click="changePw" style="padding:6px 14px;background:var(--primary);color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:12px">修改</button>
          <span v-if="pwMsg" style="font-size:11px" :style="{color:pwMsg.includes(\'✅\')?\'var(--success)\':\'var(--danger)\'}">{{ pwMsg }}</span>
        </div>
      </div>
      <div v-if="App.can(\'user_manage\')" style="background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:14px">
        <div style="font-weight:600;font-size:13px;margin-bottom:10px">➕ 新增用户</div>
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
          <button v-if="u.username!=='admin'" @click="delUser(u.username)" style="background:none;border:none;cursor:pointer;font-size:14px;color:var(--text-dim);padding:2px 4px" title="删除">${Icons.trash}</button>
        </div>
      </div>
    </div>
  </div></div>`,
});

/* Settings Modal */
app.component('settings-modal', {
  props: ['open'], emits: ['close'],
  data() { return { cfg:{}, loading:false, msg:'', tab:'llm', testMsg:'', llmMsg:'', testing:false }; },
  async mounted() { await this.load(); },
  methods: {
    async load() { this.loading=true; try{const r=await fetch('/api/v1/admin/config');const d=await r.json();this.cfg=d.config||{};if(!this.cfg.db)this.cfg.db={db_type:'sqlite',db_host:'',db_port:'',db_user:'',db_pass:'',db_name:''};}catch(e){} this.loading=false; },
    async loadMasking() { this.maskLoading=true; try{const r=await fetch('/api/v1/masking/config'); this.maskConfig=await r.json(); const s=await fetch('/api/v1/schema').then(r=>r.json()); this.maskSchema=s.tables||[]; }catch(e){} this.maskLoading=false; },
    async setMaskRule(table, col, rule) {
      await fetch('/api/v1/masking/config', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({table,column:col,rule}) });
      if (!this.maskConfig[table]) this.maskConfig[table] = {};
      if (rule) this.maskConfig[table][col] = rule; else delete this.maskConfig[table][col];
    },
    async save() { this.loading=true;this.msg=''; try{const r=await fetch('/api/v1/admin/config',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(this.cfg)});const d=await r.json();this.msg=d.status==='ok'?'✅ 已保存，部分配置需重启生效':'❌ 保存失败';}catch(e){this.msg='❌ 网络错误'} this.loading=false; },
    async backupAll() { try{const r=await fetch('/api/v1/admin/backup');const blob=await r.blob();const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='nl2sql_backup_'+new Date().toISOString().slice(0,10)+'.zip';a.click();Q.toast('备份已下载','success');}catch(e){Q.toast('备份失败','error');} },
    restoreAll() { const input=document.createElement('input');input.type='file';input.accept='.zip';input.onchange=async()=>{const f=input.files[0];if(!f)return;if(!confirm('恢复将覆盖当前全部配置数据，确定？'))return;const form=new FormData();form.append('file',f);try{const r=await fetch('/api/v1/admin/restore',{method:'POST',body:form});const d=await r.json();if(r.ok){Q.toast('已恢复 '+d.restored.length+' 个文件，请重启服务','success');}else{Q.toast('恢复失败','error');}}catch(e){Q.toast('恢复失败','error');}};input.click();},
    async testLLM() { this.testing=true;this.llmMsg='⏳ 测试中...'; try{const r=await fetch('/api/v1/admin/test-llm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(this.cfg)});const d=await r.json();this.llmMsg=d.ok?'✅ 成功! 响应: '+d.response:'❌ '+ (d.error||'失败');}catch(e){this.llmMsg='❌ 网络错误'} this.testing=false; },
    async testConnection() { this.testing=true;this.testMsg='⏳'; try{const r=await fetch('/api/v1/admin/test-db',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({db:this.cfg.db})});const d=await r.json();this.testMsg=d.ok?'✅ 连接成功! '+(d.tables||[]).length+' 表':'❌ '+(d.error||'失败')+' ['+(d.url||'')+']';}catch(e){this.testMsg='❌ 网络错误'} this.testing=false; },
    isSQLite() { return (this.cfg.db||{}).db_type==='sqlite'; },
    dbPreview() { const d=this.cfg.db||{}; if(!d.db_type)return ''; if(d.db_type==='sqlite')return d.db_name?'sqlite:///'+d.db_name:''; const dr={mysql:'pymysql',postgresql:'psycopg2',oracle:'oracledb',mssql:'pyodbc'}[d.db_type]||''; const p=dr?d.db_type+'+'+dr:d.db_type; var parts=[]; if(d.db_user)parts.push(d.db_user+(d.db_pass?':***':'')+'@'); if(d.db_host)parts.push(d.db_host); if(d.db_port)parts.push(':'+d.db_port); if(d.db_name)parts.push('/'+d.db_name); return parts.length>0?p+'://'+parts.join(''):p+'://'; },
    async loadUsers() { try{this.users=await fetch('/api/v1/admin/users').then(r=>r.json());}catch(e){} },
    async addUser() { const u=this.newUser; if(!u.username||!u.password)return; try{await fetch('/api/v1/admin/users',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(u)});this.newUser={username:'',password:'',tenant_id:'default',role:'user'};await this.loadUsers();Q.toast('用户已创建','success');}catch(e){Q.toast('创建失败','error');} },
    async delUser(uname) { if(!confirm('删除 '+uname+'?'))return; try{await fetch('/api/v1/admin/users/'+uname,{method:'DELETE'});await this.loadUsers();Q.toast('已删除','success');}catch(e){Q.toast('删除失败','error');} },
  },
  template: `<div class="modal-overlay" :class="{open}" @click.self="$emit('close')"><div class="modal-box" style="max-width:640px;max-height:85vh;overflow-y:auto;padding:0"><div style="padding:16px 20px 0"><h2>⚙️ 系统配置 <button class="modal-close" @click="$emit('close')">✕</button></h2><div style="display:flex;border-bottom:2px solid var(--border);margin-bottom:0">
  <button @click="tab='llm'" :style="{flex:1,padding:'10px 0',border:'none',background:'transparent',borderBottom:tab==='llm'?'2px solid var(--primary)':'2px solid transparent',color:tab==='llm'?'var(--primary)':'var(--text-muted)',fontWeight:tab==='llm'?600:400,fontSize:'13px',cursor:'pointer'}">${Icons.brain} LLM</button>
  <button @click="tab='db'" :style="{flex:1,padding:'10px 0',border:'none',background:'transparent',borderBottom:tab==='db'?'2px solid var(--primary)':'2px solid transparent',color:tab==='db'?'var(--primary)':'var(--text-muted)',fontWeight:tab==='db'?600:400,fontSize:'13px',cursor:'pointer'}">${Icons.database} 数据库</button>
  <button @click="tab='other'" :style="{flex:1,padding:'10px 0',border:'none',background:'transparent',borderBottom:tab==='other'?'2px solid var(--primary)':'2px solid transparent',color:tab==='other'?'var(--primary)':'var(--text-muted)',fontWeight:tab==='other'?600:400,fontSize:'13px',cursor:'pointer'}">${Icons.settings} 高级</button>
</div>
<div style="display:flex;flex-wrap:wrap;gap:6px;padding:10px 16px;background:var(--bg);border-bottom:1px solid var(--border)">
  <button @click="App.maskConfigOpen=true" style="padding:5px 12px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);cursor:pointer;font-size:11px;display:inline-flex;align-items:center;gap:4px">${Icons.lock} 脱敏</button>
  <button @click="App.emailScheduleOpen=true" style="padding:5px 12px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);cursor:pointer;font-size:11px;display:inline-flex;align-items:center;gap:4px">${Icons.mail} 推送</button>
  <button @click="App.shareListOpen=true" style="padding:5px 12px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);cursor:pointer;font-size:11px;display:inline-flex;align-items:center;gap:4px">${Icons.share} 分享</button>
  
  <button @click="backupAll()" style="padding:5px 12px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);cursor:pointer;font-size:11px;display:inline-flex;align-items:center;gap:4px">${Icons.save} 备份</button>
  <button @click="restoreAll()" style="padding:5px 12px;border:1px solid var(--border);border-radius:6px;background:var(--surface);color:var(--text);cursor:pointer;font-size:11px;display:inline-flex;align-items:center;gap:4px">${Icons.download} 恢复</button>
</div></div><div v-if="loading" style="padding:40px;text-align:center"><span class="spinner"></span></div><div v-else style="padding:16px 20px;background:var(--bg);min-height:200px"><div v-if="tab==='llm'"><div style="background:var(--surface);padding:12px;border-radius:8px;margin-bottom:8px"><div style="font-weight:600;margin-bottom:6px">${Icons.key} API 连接</div><div style="display:grid;grid-template-columns:1fr 1fr;gap:6px"><div><label style="font-size:10px;color:var(--text-muted)">Provider</label><select v-model="cfg.llm_provider" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"><option value="openai">OpenAI / 兼容</option><option value="anthropic">Anthropic</option></select></div><div><label style="font-size:10px;color:var(--text-muted)">Base URL</label><input v-model="cfg.openai_base_url" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div><div style="grid-column:1/-1"><label style="font-size:10px;color:var(--text-muted)">API Key</label><input v-model="cfg.openai_api_key" type="password" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div></div><button @click="testLLM" :disabled="testing" style="margin-top:6px;width:100%;padding:6px;border:1px solid var(--primary);border-radius:4px;background:var(--surface);color:var(--primary);cursor:pointer">{{ testing?'⏳':'🔌' }} 测试 LLM 连接</button><div v-if="llmMsg" style="font-size:11px;margin-top:4px" :style="{color:llmMsg.includes('✅')?'var(--success)':llmMsg.includes('⏳')?'var(--text-muted)':'var(--danger)'}">{{ llmMsg }}</div></div><div style="background:var(--surface);padding:12px;border-radius:8px"><div style="font-weight:600;margin-bottom:6px">${Icons.brain} 模型选择</div><div style="display:grid;grid-template-columns:1fr 1fr;gap:6px"><div><label style="font-size:10px;color:var(--text-muted)">主模型</label><input v-model="cfg.sql_gen_model" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div><div><label style="font-size:10px;color:var(--text-muted)">轻量模型</label><input v-model="cfg.light_model" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div></div></div></div><div v-if="tab==='db'"><div style="background:var(--surface);padding:12px;border-radius:8px;margin-bottom:8px"><div style="font-weight:600;margin-bottom:6px">${Icons.database} 连接信息</div><div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px"><div><label style="font-size:10px;color:var(--text-muted)">类型</label><select v-model="cfg.db.db_type" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"><option value="sqlite">SQLite</option><option value="mysql">MySQL</option><option value="postgresql">PostgreSQL</option><option value="oracle">Oracle</option><option value="mssql">MSSQL</option></select></div><div v-if="!isSQLite()"><label style="font-size:10px;color:var(--text-muted)">主机</label><input v-model="cfg.db.db_host" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div><div v-if="!isSQLite()"><label style="font-size:10px;color:var(--text-muted)">端口</label><input v-model="cfg.db.db_port" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div><div v-if="!isSQLite()"><label style="font-size:10px;color:var(--text-muted)">用户名</label><input v-model="cfg.db.db_user" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div><div v-if="!isSQLite()"><label style="font-size:10px;color:var(--text-muted)">密码</label><input v-model="cfg.db.db_pass" type="password" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div><div><label style="font-size:10px;color:var(--text-muted)">{{ isSQLite()?'文件路径':'数据库名' }}</label><input v-model="cfg.db.db_name" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div></div></div><div><label style="font-size:10px;color:var(--text-muted)">连接串</label><input :value="dbPreview()" disabled style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--text-dim);font-size:11px"></div><button @click="testConnection" :disabled="testing" style="margin-top:6px;width:100%;padding:6px;border:1px solid var(--primary);border-radius:4px;background:var(--surface);color:var(--primary);cursor:pointer">{{ testing?'⏳':'🔌' }} 测试连接</button><div v-if="testMsg" style="font-size:11px;margin-top:4px" :style="{color:testMsg.includes('✅')?'var(--success)':testMsg.includes('⏳')?'var(--text-muted)':'var(--danger)'}">{{ testMsg }}</div></div><div v-if="tab==='other'"><div style="background:var(--surface);padding:12px;border-radius:8px"><div style="font-weight:600;margin-bottom:6px">Embedding</div><div style="display:grid;grid-template-columns:1fr 1fr;gap:6px"><div><label style="font-size:10px;color:var(--text-muted)">Provider</label><select v-model="cfg.embedding_provider" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"><option value="local">本地</option><option value="openai">OpenAI</option></select></div><div><label style="font-size:10px;color:var(--text-muted)">Model <span style="color:var(--warning);font-size:9px;font-weight:600">⚠ 改后重启</span></label><input v-model="cfg.embedding_model" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div></div></div><div style="background:var(--surface);padding:12px;border-radius:8px;margin-top:8px"><div style="font-weight:600;margin-bottom:6px">${Icons.zap} 缓存与性能</div><div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px"><div><label style="font-size:10px;color:var(--text-muted)">语义缓存</label><select v-model="cfg.cache_enabled" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"><option value="true">启用</option><option value="false">禁用</option></select></div><div><label style="font-size:10px;color:var(--text-muted)">相似度</label><input v-model="cfg.cache_similarity_threshold" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div><div><label style="font-size:10px;color:var(--text-muted)">超时(s)</label><input v-model="cfg.sql_timeout" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div><div><label style="font-size:10px;color:var(--text-muted)">最大行数</label><input v-model="cfg.max_result_rows" type="number" min="1" max="500" style="width:100%;padding:5px;border:1px solid var(--border);border-radius:4px"></div></div></div></div><div style="padding:12px 20px;background:var(--surface);border-top:1px solid var(--border);display:flex;justify-content:space-between;align-items:center"><span style="font-size:11px" :style="{color:msg&&msg.includes('✅')?'var(--success)':msg&&msg.includes('❌')?'var(--danger)':''}">{{ msg }}</span><button class="btn btn-primary" @click="save" :disabled="loading">${Icons.save} 保存配置</button></div></div></div>`,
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
  template: '<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:380px"><h2>👤 {{ App.username }} <button class="modal-close" @click="$emit(\'close\')">${Icons.close}</button></h2><div style="font-size:12px;color:var(--text-muted);margin-bottom:12px">租户: {{ App.tenant_id }}</div><div style="display:flex;flex-direction:column;gap:8px"><input v-model="oldPw" type="password" placeholder="旧密码" autocomplete="off" style="padding:8px;border:1px solid var(--border);border-radius:6px;font-size:13px"><input v-model="newPw" type="password" placeholder="新密码" autocomplete="new-password" style="padding:8px;border:1px solid var(--border);border-radius:6px;font-size:13px"><button @click="changePw" :disabled="loading" class="btn btn-primary" style="width:100%">{{ loading?"⏳":"🔒" }} 修改密码</button><div v-if="msg" style="font-size:11px" :style="{color:msg.includes(\'✅\')?\'var(--success)\':\'var(--danger)\'}">{{ msg }}</div></div></div></div>',
});

/* Layout Config Modal */
app.component('layout-config-modal', {
  props: ['open'], emits: ['close'],
  setup() { const App = window.AppStore; const Q = window.QueryStore; return { App, Q, Icons }; },
  computed: { fmt() { return this.App.insightFormat; } },
  template: '<div class="modal-overlay" :class="{open}" @click.self="$emit(\'close\')"><div class="modal-box" style="max-width:440px"><h2><span v-html="Icons.bulb" style="margin-right:6px"></span>布局配置 <button class="modal-close" @click="$emit(\'close\')"><span v-html="Icons.close"></span></button></h2><div style="display:flex;flex-direction:column;gap:20px"><div><div style="font-weight:600;font-size:13px;margin-bottom:10px;display:flex;align-items:center;gap:6px"><span v-html="Icons.edit" style="color:var(--primary)"></span> 洞察输出风格</div><div style="display:flex;gap:10px"><button @click="App.setInsightFormat(\'text\')" :style="{flex:1,padding:\'16px 12px\',border:fmt===\'text\'?\'2px solid var(--primary)\':\'1px solid var(--border)\',borderRadius:\'10px\',background:fmt===\'text\'?\'var(--primary-light)\':\'var(--surface)\',cursor:\'pointer\',transition:\'all .2s\',boxShadow:fmt===\'text\'?\'0 0 0 3px rgba(99,102,241,.15)\':\'none\'}"><div style="margin-bottom:6px;color:var(--text)"><span v-html="Icons.doc" style="width:22px;height:22px"></span></div><div style="font-weight:600;font-size:13px">文字段落</div><div style="font-size:10px;color:var(--text-muted);margin-top:4px;line-height:1.4">自然语言连续段落<br>适合阅读型报告</div></button><button @click="App.setInsightFormat(\'card\')" :style="{flex:1,padding:\'16px 12px\',border:fmt===\'card\'?\'2px solid var(--primary)\':\'1px solid var(--border)\',borderRadius:\'10px\',background:fmt===\'card\'?\'var(--primary-light)\':\'var(--surface)\',cursor:\'pointer\',transition:\'all .2s\',boxShadow:fmt===\'card\'?\'0 0 0 3px rgba(99,102,241,.15)\':\'none\'}"><div style="margin-bottom:6px;color:var(--text)"><span v-html="Icons.table" style="width:22px;height:22px"></span></div><div style="font-weight:600;font-size:13px">结构化卡片</div><div style="font-size:10px;color:var(--text-muted);margin-top:4px;line-height:1.4">按模板分块展示<br>适合仪表盘视图</div></button></div><div v-if="fmt===\'card\'" style="margin-top:10px;padding:10px 12px;background:var(--warning-light,#fefce8);border:1px solid var(--warning-border,#fde68a);border-radius:8px;font-size:11px;color:var(--warning-text,#92400e);line-height:1.5"><span v-html="Icons.bulb" style="width:14px;height:14px;margin-right:4px"></span> 卡片模式需配合 JSON 格式洞察模板使用，请在洞察模板编辑器中启用 JSON 输出格式</div></div><div style="border-top:1px solid var(--border)"></div><div><div style="font-weight:600;font-size:13px;margin-bottom:10px;display:flex;align-items:center;gap:6px"><span v-html="Icons.eye" style="color:var(--primary)"></span> SQL 解释</div><div style="display:flex;align-items:flex-start;justify-content:space-between;gap:12px"><div style="flex:1"><div style="font-size:12px;color:var(--text);font-weight:500;margin-bottom:4px">LLM 自然语言解释</div><div style="font-size:10px;color:var(--text-muted);line-height:1.4">在生成的 SQL 代码块上方显示中文解释，帮助理解查询逻辑</div></div><label class="toggle"><input type="checkbox" v-model="Q.opts.explain"><span class="slider"></span></label></div><div v-if="Q.opts.explain" style="margin-top:8px;padding:6px 8px;background:var(--bg);border-radius:6px;font-size:10px;color:var(--text-dim)"><span v-html="Icons.alert" style="width:12px;height:12px;margin-right:2px"></span> 会增加一次 LLM 调用，查询响应可能变慢</div></div></div></div></div>',
});

/* Docs Panel */
app.component('docs-panel', {
  props: ['open'], emits: ['close'],
  setup: function() { var Q = window.QueryStore; return { Q: Q, Icons: window.Icons||{} }; },
  data: function() { return { tab:'list', tabs:[{k:'upload',n:'上传文档'},{k:'list',n:'我的文档'},{k:'config',n:'分块配置'},{k:'test',n:'检索测试'}], docs:[], fileTypeFilter:'all', config:{strategy:'auto',search_method:'vector',chunk_size:500,chunk_overlap:50,top_k:3,delimiter:''}, delimiterPresets:[{n:'换行 \\\\n',v:'\\\\n'},{n:'空行 \\\\n\\\\n',v:'\\\\n\\\\n'},{n:'分号 ；',v:'；'},{n:'加号 +',v:'+'},{n:'制表 \\\\t',v:'\\\\t'}], previewId:null, previewSheetIdx:0, previewContent:'', previewChunks:[], previewTable:null, selectedChunkIdx:-1, editingChunkIdx:-1, editingChunkText:'', testQ:'', testResults:[], testRerank:false, uploading:false, uploadMsg:'', docSearch:'', docTooltipHtml:'', docTooltipX:0, docTooltipY:0, docTooltipShow:false, previewOpen:false, previewItems:[], previewExpanded:{}, confirming:false }; },
  computed: {
    filteredDocs: function() { var s=this.docSearch.trim().toLowerCase(); var ft=this.fileTypeFilter; return this.docs.filter(function(d){ var nameOk=!s||d.filename.toLowerCase().indexOf(s)>=0; var typeOk=ft==='all'||d.file_type===ft||(ft==='doc'&&(d.file_type==='doc'||d.file_type==='docx')); return nameOk&&typeOk; }); },
    uploadMsgClass: function() { var m=this.uploadMsg; if(!m)return''; return m.indexOf('失败')>=0?'text-danger':m.indexOf('完成')>=0?'text-success':''; },
    highlightedContent: function() {
      var pc = this.previewContent || '';
      if (this.selectedChunkIdx < 0 || !this.previewChunks[this.selectedChunkIdx]) return pc;
      var t = (this.previewChunks[this.selectedChunkIdx].full || this.previewChunks[this.selectedChunkIdx].text || '').trim();
      if (!t) return pc;
      var idx = pc.indexOf(t);
      if (idx < 0) { var t2 = t.substring(0, 30); idx = pc.indexOf(t2); }
      if (idx < 0) return pc;
      return pc.substring(0, idx) + '<mark class="chunk-highlight">' + pc.substring(idx, idx + t.length) + '</mark>' + pc.substring(idx + t.length);
    },
  },
  watch: { open: function(v) { if(v) { this.loadAll(); } } },
  mounted: function() { if(this.open) { this.loadAll(); } },
  methods: {
    
    loadAll: async function() {
      try { var r=await fetch('/api/v1/docs'); var all=(await r.json())||[]; var newDocs=all.filter(function(d){return d.status!=='pending'}); var sm={}; this.docs.forEach(function(d){if(d._sel)sm[d.id]=true;}); newDocs.forEach(function(d){if(sm[d.id])d._sel=true;}); this.docs=newDocs; } catch(e) {}
      try { var r2=await fetch('/api/v1/docs/config'); var c=await r2.json(); if(c && c.chunk_size) this.config=c; } catch(e) {}
      var self=this; clearInterval(this._poll);
      if (this.docs.some(function(d){return d.status==='processing'||d.status==='pending'})) this._poll=setInterval(function(){self.loadAll();},3000);
    },
    triggerUpload: function() { var i=document.createElement('input'); i.type='file'; i.multiple=true; i.accept='.pdf,.docx,.doc,.txt,.md,.html,.csv,.xlsx,.xls'; var self=this; i.onchange=function(e){ var files=e.target.files; if(!files.length)return; var maxSize=50*1024*1024, maxBatch=10, rejected=[]; if(files.length>maxBatch){self.Q.toast('单次最多 '+maxBatch+' 个','warning',4000);return;} for(var j=0;j<files.length;j++){var f=files[j],ext=f.name.split('.').pop().toLowerCase();if(f.size>maxSize||['pdf','docx','doc','txt','md','html','csv','xlsx','xls'].indexOf(ext)===-1)rejected.push(f.name);} if(rejected.length){self.Q.toast('以下文件不符合要求：'+rejected.join('、'),'warning',5000);if(files.length-rejected.length===0)return; var dt=new DataTransfer(); for(var k=0;k<files.length;k++){if(rejected.indexOf(files[k].name)===-1)dt.items.add(files[k]);} files=dt.files;} self.doUpload(files); }; i.click(); },
    doUpload: async function(files) { this.uploading=true; this.uploadMsg=''; try { var fd=new FormData(); for(var i=0;i<files.length;i++) fd.append('files',files[i]); var r=await fetch('/api/v1/docs/upload',{method:'POST',body:fd}); var j=await r.json(); this.previewItems=j.results||[]; this.previewExpanded={}; if(this.previewItems.length>0) this.previewExpanded[this.previewItems[0].filename]=true; this.previewOpen=true; this.tab="upload"; } catch(e) { this.uploadMsg='上传失败'; } this.uploading=false; },
    confirmPreview: async function(item) { if(!item||!item.id)return; this.confirming=true; try { await fetch('/api/v1/docs/'+item.id+'/process',{method:'POST'}); this.previewItems=this.previewItems.filter(function(x){return x.id!==item.id}); if(!this.previewItems.length){this.previewOpen=false;this.tab="list";} this.loadAll(); this.Q.toast("已入库","success"); } catch(e) { this.Q.toast('入库失败','error'); } this.confirming=false; },
    cancelPreview: async function(item) { if(!item||!item.id)return; try { await fetch('/api/v1/docs/'+item.id,{method:'DELETE'}); this.previewItems=this.previewItems.filter(function(x){return x.id!==item.id}); if(!this.previewItems.length){this.previewOpen=false;this.tab='list';this.loadAll();} } catch(e) { this.previewItems=this.previewItems.filter(function(x){return x.id!==item.id}); if(!this.previewItems.length)this.previewOpen=false; } },
    confirmAllPreviews: async function() { var all=this.previewItems.filter(function(x){return x.status==='pending'||x.status==='ok'}); this.confirming=true; for(var i=0;i<all.length;i++){try{await fetch('/api/v1/docs/'+all[i].id+'/process',{method:'POST'});}catch(e){}} this.previewOpen=false; this.tab='list'; this.loadAll(); this.Q.toast('已入库 '+all.length+' 个文档','success'); this.confirming=false; },
    cancelAllPreviews: async function() { var all=this.previewItems; for(var i=0;i<all.length;i++){try{await fetch('/api/v1/docs/'+all[i].id,{method:'DELETE'});}catch(e){}} this.previewOpen=false; this.tab='list'; this.loadAll(); },
    preview: async function(id) { this.previewId=id; this.tab='preview'; this.previewSheetIdx=0; this.previewTable=null; try { this.previewContent=((await(await fetch('/api/v1/docs/'+id+'/content')).json()).content||''); } catch(e){} try { var r=await fetch('/api/v1/docs/'+id+'/chunks'); this.previewChunks=await r.json(); } catch(e){} var doc=this.docs.find(function(x){return x.id===id}); if(doc&&['xlsx','xls','csv'].indexOf(doc.file_type)>=0){try{var r2=await fetch('/api/v1/docs/'+id+'/table');if(r2.ok)this.previewTable=await r2.json();}catch(e){}} },
    deleteDoc: async function(id) { var self=this; var ok=await window.showConfirm('确定删除该文档？此操作不可撤销。','删除'); if(!ok)return; try{await fetch('/api/v1/docs/'+id,{method:'DELETE'});this.previewId=null;this.loadAll();self.Q.toast('已删除','success');}catch(e){} },
    deleteSelected: async function() { var self=this,sel=this.docs.filter(function(d){return d._sel}); if(!sel.length)return; var ok=await window.showConfirm('确定删除选中的 '+sel.length+' 个文档？此操作不可撤销。','删除'); if(!ok)return; try{await fetch('/api/v1/docs/batch-delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({ids:sel.map(function(d){return d.id})})});this.loadAll();self.Q.toast('已删除 '+sel.length+' 个文档','success');}catch(e){} },
    saveConfig: async function() { var self=this; try{await fetch('/api/v1/docs/config',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(this.config)});this.Q.toast('配置已保存','success'); var ok=await window.showConfirm('配置已更新，是否对已有文档重新分块？','重新分块'); if(ok)this.reprocessAll(); }catch(e){} },
    reprocessAll: async function() { var self=this,d=this.docs.filter(function(x){return x.status==='completed'}); if(!d.length)return; var ok=await window.showConfirm('将对全部 '+d.length+' 个已完成文档重新处理，继续？','重新处理'); if(!ok)return; this.tab='list'; for(var i=0;i<d.length;i++){try{await fetch('/api/v1/docs/'+d[i].id+'/reprocess',{method:'POST'});}catch(e){}} this.loadAll(); self.Q.toast('已开始','success'); },
    reprocessFailed: async function() { var self=this,d=this.docs.filter(function(x){return x.status==='failed'}); if(!d.length)return; var ok=await window.showConfirm('将重试全部 '+d.length+' 个失败文档，继续？','重试失败'); if(!ok)return; this.tab='list'; for(var i=0;i<d.length;i++){try{await fetch('/api/v1/docs/'+d[i].id+'/reprocess',{method:'POST'});}catch(e){}} setTimeout(function(){self.loadAll();},1500); self.Q.toast('已提交 '+d.length+' 个重试','success'); },
    doTest: async function() { if(!this.testQ.trim())return; try{this.testResults=await(await fetch('/api/v1/docs/test-retrieve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:this.testQ,rerank:this.testRerank})})).json(); if(this.testQ){var qq=this.testQ; this.testResults.forEach(function(r){r._html=r.text;try{qq.split(/\s+/).filter(function(w){return w.length>1}).forEach(function(w){r._html=r._html.replace(new RegExp('('+w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+')','gi'),'<mark style="background:#fde68a;color:#92400e;padding:0 2px;border-radius:2px">$1</mark>')});}catch(e){}}); }}catch(e){} },
    highlight: function(text,q) { if(!q||!text)return text; var words=q.split(/\s+/).filter(function(w){return w.length>1}); var t=text; words.forEach(function(w){try{t=t.replace(new RegExp('('+w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+')','gi'),'<mark style="background:#fde68a;color:#92400e;padding:0 2px;border-radius:2px">$1</mark>');}catch(e){}}); return t; },
    reprocess: async function(id) { var self=this; var ok=await window.showConfirm('重新处理该文档？','重新处理'); if(!ok)return; try{await fetch('/api/v1/docs/'+id+'/reprocess',{method:'POST'});this.loadAll();self.Q.toast('已开始重新处理','success');}catch(e){} },
    fmtSize: function(b) { return b<1024?b+'B':b<1048576?(b/1024).toFixed(1)+'KB':(b/1048576).toFixed(1)+'MB'; },
    fmtMs: function(ms) { if(ms<1)return'<1ms'; if(ms<1000)return ms.toFixed(1)+'ms'; if(ms<60000)return (ms/1000).toFixed(1)+'s'; return (ms/60000).toFixed(1)+'m'; },
    stageIconHtml: function(s) { var I=window.Icons||{}; return ({parse:(I.file||'')+' Parse',chunk:(I.cube||'')+' Chunk',embed:(I.brain||'')+' Embed',done:(I.check||'')+' Done',error:(I.alert||'')+' Failed',warn:(I.alert||'')+' Warning'})[s]||s; },
    stageTooltip: function(stages, status, err) { var h='<div class=doc-stages>'; if(stages&&stages.length){ stages.forEach(function(s){ if(s.stage==='warn'&&s.msg){ h+='<div class=doc-stage-row style=color:#f59e0b><span>'+this.stageIconHtml('warn')+'</span><span class=doc-stage-time>!</span></div>'; h+='<div style=color:#92400e;font-size:10px;max-width:240px;white-space:normal;line-height:1.4;margin-bottom:2px>'+(s.msg||'')+'</div>'; } else { h+='<div class=doc-stage-row><span>'+this.stageIconHtml(s.stage)+'</span><span class=doc-stage-time>'+this.fmtMs(s.elapsed_ms||0)+'</span></div>'; } }.bind(this)); } else { var label=status==='completed'?'done':status==='failed'?'error':'pending'; h+='<div class=doc-stage-row><span>'+this.stageIconHtml(label)+'</span><span class=doc-stage-time>--</span></div>'; } if(status==='failed'&&err){ h+='<div style=height:1px;background:var(--border);margin:2px 0></div>'; h+='<div style=color:#ef4444;font-size:11px;max-width:240px;white-space:normal;line-height:1.4>'+(err||'')+'</div>'; } return h+'</div>'; },
    iconForType: function(t) { return ({pdf:'📕',docx:'📘',doc:'📘',txt:'📄',md:'📝',html:'🌐',csv:'📊',xlsx:'📈'})[t]||'📄'; },
    typeColor: function(t) { return ({pdf:'#ef4444',docx:'#3b82f6',doc:'#3b82f6',txt:'#6b7280',md:'#8b5cf6',html:'#f59e0b',csv:'#10b981',xlsx:'#22c55e'})[t]||'#94a3b8'; },
    toggleAll: function(e) { var v=e.target.checked; this.docs.forEach(function(d){d._sel=v;}); },
    showDocTooltip: function(e, stages, status, err) { var h=this.stageTooltip(stages,status,err); if(!h){this.docTooltipShow=false;return;} this.docTooltipHtml=h; this.docTooltipX=e.clientX; this.docTooltipY=e.clientY; this.docTooltipShow=true; },
    hideDocTooltip: function() { this.docTooltipShow=false; },
    selectChunk: function(idx) { this.selectedChunkIdx = idx; var self = this; setTimeout(function() { var el = document.getElementById('doc-preview-raw'); if (!el) return; var mk = el.querySelector('mark.chunk-highlight'); if (mk) mk.scrollIntoView({ behavior: 'smooth', block: 'center' }); }, 50); },
    startEditChunk: function(idx) { this.editingChunkIdx = idx; var c = this.previewChunks[idx]; this.editingChunkText = (c ? (c.full || c.text || '') : ''); },
    cancelEditChunk: function() { this.editingChunkIdx = -1; this.editingChunkText = ''; },
    saveChunk: async function(idx) {
      var self = this;
      if (!this.editingChunkText.trim()) return;
      try {
        var r = await fetch('/api/v1/docs/' + this.previewId + '/chunks/' + idx, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: this.editingChunkText })
        });
        if (r.ok) {
          self.Q.toast('分块已更新', 'success');
          var chunks = JSON.parse(JSON.stringify(self.previewChunks));
          chunks[idx].full = self.editingChunkText;
          chunks[idx].text = self.editingChunkText.length > 200 ? self.editingChunkText.substring(0, 200) + '...' : self.editingChunkText;
          chunks[idx].char_count = self.editingChunkText.length;
          self.previewChunks = chunks;
        } else {
          self.Q.toast('保存失败', 'error');
        }
      } catch(e) { self.Q.toast('保存失败', 'error'); }
      this.editingChunkIdx = -1;
      this.editingChunkText = '';
    },
  },
  template: `<div class="modal-overlay open" @click.self="$emit('close')">
  <div class="modal-box" style="max-width:960px;height:88vh;padding:0;display:flex;flex-direction:column;border-radius:14px;overflow:hidden;box-shadow:0 25px 80px rgba(0,0,0,.12)">
    <!-- Header -->
    <div style="display:flex;align-items:center;justify-content:space-between;padding:18px 24px;border-bottom:1px solid var(--border);background:linear-gradient(135deg,#f0f4ff,var(--surface))">
      <div style="display:flex;align-items:center;gap:12px">
        <span v-html="Icons.doc" style="color:var(--primary);opacity:.85"></span>
        <div>
          <h2 style="margin:0;font-size:16px;font-weight:700;letter-spacing:-0.3px">业务文档管理</h2>
          <div style="font-size:11px;color:var(--text-muted);margin-top:2px">{{ docs.length }} 个文档 · {{ config.strategy==='auto'?'自动':config.strategy==='recursive'?'段落':config.strategy==='fixed'?'固定大小':config.strategy==='row'?'按行':'分隔符' }} · {{ config.search_method==='hybrid'?'混合':'向量' }}检索</div>
        </div>
      </div>
      <div style="display:flex;align-items:center;gap:10px">
        <span v-if="docs.some(d=>d.status==='processing')" style="font-size:11px;color:#d97706;display:flex;align-items:center;gap:5px;background:#fffbeb;padding:4px 10px;border-radius:12px"><span class="spinner" style="width:11px;height:11px;border-width:2px"></span> {{ docs.filter(d=>d.status==='processing').length }} 个处理中</span>
        <button style="border:none;background:transparent;cursor:pointer;color:var(--text-muted);padding:4px;border-radius:6px" @click="$emit('close')" v-html="Icons.close" @mouseenter="e=>e.target.style.background='var(--bg)'" @mouseleave="e=>e.target.style.background='transparent'"></button>
      </div>
    </div>
    <!-- Body -->
    <div style="display:flex;flex:1;overflow:hidden">
      <!-- Left Nav -->
      <div style="width:155px;border-right:1px solid var(--border);padding:8px 0;flex-shrink:0;background:var(--surface-alt,#fafbfc)">
        <div v-for="t in [{k:'upload',n:'上传文档',i:'upload'},{k:'list',n:'我的文档',i:'file'},{k:'config',n:'分块配置',i:'sliders'},{k:'test',n:'检索测试',i:'crosshair'}]" :key="t.k" @click="tab=t.k" style="display:flex;align-items:center;gap:8px;padding:9px 14px;margin:2px 8px;cursor:pointer;font-size:12.5px;border-radius:8px;transition:all .15s" :style="{background:tab===t.k?'var(--primary-light)':'transparent',color:tab===t.k?'var(--primary)':'var(--text-secondary)',fontWeight:tab===t.k?'600':'400'}">
          <span v-html="Icons[t.i]" style="width:15px;height:15px;opacity:tab===t.k?1:.55;transition:opacity .15s"></span>{{ t.n }}
        </div>
      </div>
      <!-- Content -->
      <div style="flex:1;overflow-y:auto;padding:24px 28px;background:var(--surface)">
        <!-- Upload Tab -->
        <div v-if="tab=='upload'">
          <div style="text-align:center;margin-bottom:18px">
            <div style="font-size:15px;font-weight:600;margin-bottom:5px">上传业务文档</div>
            <div style="font-size:12px;color:var(--text-muted)">支持 PDF · DOCX · TXT · MD · HTML · CSV · XLSX，单文件 50MB，最多 10 个</div>
          </div>
          <div class="upload-zone" @click="triggerUpload" @dragover.prevent @drop.prevent="e=>{if(e.dataTransfer.files.length)confirmUpload(e.dataTransfer.files)}" style="border:2.5px dashed var(--border);border-radius:14px;padding:56px 40px;text-align:center;cursor:pointer;transition:all .25s;background:var(--surface-alt,#fafbfc);margin-bottom:12px" @mouseenter="e=>{e.currentTarget.style.borderColor='var(--primary)';e.currentTarget.style.background='var(--primary-light)'}" @mouseleave="e=>{e.currentTarget.style.borderColor='var(--border)';e.currentTarget.style.background='var(--surface-alt,#fafbfc)'}">
            <span v-html="Icons.upload" style="color:var(--primary);opacity:.4;display:block;margin-bottom:12px;width:44px;height:44px;margin-left:auto;margin-right:auto"></span>
            <div style="font-size:14px;font-weight:600;color:var(--primary);margin-bottom:4px">拖拽文件到此处</div>
            <div style="font-size:12px;color:var(--text-muted)">或点击选择文件</div>
          </div>
          <div v-if="uploading" style="margin-top:16px;text-align:center">
            <span class="spinner" style="width:20px;height:20px;border-width:3px;border-color:var(--primary);border-top-color:transparent;display:inline-block"></span>
            <div style="font-size:12px;color:var(--text-muted);margin-top:8px">上传中...</div>
          </div>
          <div v-if="uploadMsg&&!previewOpen" style="margin-top:12px;text-align:center;padding:10px 16px;border-radius:10px;font-size:13px;background:#fef2f2;color:#991b1b">{{ uploadMsg }}</div>
        </div>
        <!-- List Tab -->
        <div v-if="tab=='list'">
          <div v-if="!docs.length&&!docSearch" style="text-align:center;padding:80px 20px">
            <span v-html="Icons.file" style="color:var(--text-muted);opacity:.2;display:block;margin:0 auto 16px;width:48px;height:48px"></span>
            <div style="font-size:14px;color:var(--text-muted);font-weight:500">暂无文档</div>
            <div style="font-size:12px;color:var(--text-dim);margin-top:4px">点击左侧「上传文档」开始</div>
          </div>
          <div v-else>
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;flex-wrap:wrap">
              <button v-for="ft in [{k:'all',n:'全部'},{k:'pdf',n:'PDF'},{k:'doc',n:'DOC'},{k:'txt',n:'TXT'},{k:'md',n:'MD'},{k:'csv',n:'CSV'},{k:'xlsx',n:'Excel'}]" :key="ft.k" @click="fileTypeFilter=ft.k" :style="{padding:'4px 10px',borderRadius:'16px',fontSize:'11px',cursor:'pointer',border:'1.5px solid '+(fileTypeFilter===ft.k?'var(--primary)':'var(--border)'),background:fileTypeFilter===ft.k?'var(--primary-light)':'transparent',color:fileTypeFilter===ft.k?'var(--primary)':'var(--text-muted)',fontWeight:fileTypeFilter===ft.k?'600':'400',transition:'all .12s'}">{{ ft.n }}</button>
            </div>
            <div style="display:flex;align-items:center;gap:10px;margin-bottom:14px">
              <div style="flex:1;position:relative">
                <span v-html="Icons.search" style="position:absolute;left:10px;top:50%;transform:translateY(-50%);color:var(--text-muted);opacity:.5;width:15px;height:15px"></span>
                <input v-model="docSearch" placeholder="搜索文档..." style="width:100%;padding:8px 12px 8px 32px;border:1.5px solid var(--border);border-radius:8px;font-size:13px;outline:none;background:var(--bg);color:var(--text);transition:border-color .15s" @focus="e=>e.target.style.borderColor='var(--primary)'" @blur="e=>e.target.style.borderColor='var(--border)'">
              </div>
              <span style="font-size:11px;color:var(--text-muted);white-space:nowrap;font-weight:500">{{ filteredDocs.length }}/{{ docs.length }}</span>
              <label style="font-size:12px;display:flex;align-items:center;gap:4px;white-space:nowrap;cursor:pointer;color:var(--text-secondary)"><input type="checkbox" @change="toggleAll"> 全选</label>
              <button class="btn btn-sm" style="background:var(--danger);color:#fff;border:none;border-radius:7px;font-size:12px;padding:6px 14px;cursor:pointer;display:inline-flex;align-items:center;gap:6px;line-height:1;white-space:nowrap" @click="deleteSelected"><span v-html="Icons.trash" style="display:inline-flex;width:14px;height:14px;flex-shrink:0;align-items:center"></span>删除选中</button>
              <button v-if="docs.some(d=>d.status==='failed')" class="btn btn-sm" style="background:#f59e0b;color:#fff;border:none;border-radius:7px;font-size:12px;padding:6px 14px;cursor:pointer;display:inline-flex;align-items:center;gap:6px;line-height:1;white-space:nowrap" @click="reprocessFailed"><span v-html="Icons.refresh" style="display:inline-flex;width:14px;height:14px;flex-shrink:0;align-items:center"></span>重试失败</button>
              <button v-if="docs.some(d=>d.status==='completed')" class="btn btn-sm" style="background:var(--primary);color:#fff;border:none;border-radius:7px;font-size:12px;padding:6px 14px;cursor:pointer;display:inline-flex;align-items:center;gap:6px;line-height:1;white-space:nowrap" @click="reprocessAll"><span v-html="Icons.refresh" style="display:inline-flex;width:14px;height:14px;flex-shrink:0;align-items:center"></span>全部重处理</button>
            </div>
            <div style="border:1px solid var(--border);border-radius:10px;overflow:hidden">
              <table style="width:100%;border-collapse:collapse;font-size:12.5px">
                <thead><tr style="background:var(--surface-alt,#fafbfc);text-align:left"><th style="padding:10px 12px;width:30px"></th><th style="padding:10px 12px">文件名</th><th style="padding:10px 12px;width:60px">类型</th><th style="padding:10px 12px;width:70px">大小</th><th style="padding:10px 12px;width:80px">状态</th><th style="padding:10px 12px;width:60px">分块</th><th style="padding:10px 12px;width:100px">时间</th><th style="padding:10px 12px;width:90px">操作</th></tr></thead>
                <tbody>
                  <tr v-for="(d,i) in filteredDocs" :key="d.id" :style="{background:i%2===0?'var(--surface)':'var(--surface-alt,#fafbfc)'}">
                    <td style="padding:8px 12px"><input type="checkbox" v-model="d._sel"></td>
                    <td class="clickable" @click="preview(d.id)" style="padding:8px 12px;font-weight:500;cursor:pointer;transition:color .12s" @mouseenter="e=>e.target.style.color='var(--primary)'" @mouseleave="e=>e.target.style.color=''">{{ iconForType(d.file_type) }} {{ d.filename }}</td>
                    <td style="padding:8px 12px;font-size:11px"><span :style="{display:'inline-block',padding:'2px 8px',borderRadius:'10px',fontSize:'10px',fontWeight:'600',textTransform:'uppercase',color:'#fff',background:typeColor(d.file_type)}">{{ d.file_type }}</span></td>
                    <td style="padding:8px 12px;color:var(--text-muted);font-size:11px">{{ fmtSize(d.file_size) }}</td>
                    <td style="padding:8px 12px;font-size:11px;cursor:default" @mouseenter="showDocTooltip($event,d.stages||[],d.status,d.error)" @mouseleave="hideDocTooltip">
                      <span :style="{display:'inline-flex',alignItems:'center',gap:'5px',pointerEvents:'none'}">
                        <span v-if="d.status==='processing'" class="doc-processing-dot"></span>
                        <span v-else-if="d.status==='pending'" v-html="Icons.dotOutline" style="color:#f59e0b"></span>
                        <span v-else-if="d.status==='completed'" v-html="Icons.dot" style="color:#10b981"></span>
                        <span v-else-if="d.status==='failed'" v-html="Icons.dot" style="color:#ef4444"></span>
                        <span style="color:var(--text-muted)">{{ d.status==='processing'?'处理中':d.status==='pending'?'待确认':d.status==='completed'?'就绪':d.status==='failed'?'失败':'' }}</span>
                        <span v-if="d.stages&&d.stages.some(function(s){return s.stage==='warn'})" style="color:#f59e0b;font-size:10px;cursor:default" title="处理中有警告">⚠️</span>
                      </span>
                    </td>
                    <td style="padding:8px 12px;font-size:11px;color:var(--text-muted)">{{ d.chunk_count }} 块</td>
                    <td style="padding:8px 12px;color:var(--text-muted);font-size:11px">{{ d.created_at }}</td>
                    <td style="padding:8px 12px;white-space:nowrap">
                      <span style="display:inline-flex;align-items:center;gap:2px">
                        <button style="border:none;background:transparent;cursor:pointer;padding:4px 5px;border-radius:5px;color:var(--text-muted);display:inline-flex;align-items:center;line-height:1" @click="preview(d.id)" title="预览" v-html="Icons.eye" @mouseenter="e=>e.target.style.background='var(--primary-light)'" @mouseleave="e=>e.target.style.background='transparent'"></button>
                        <button v-if="d.status==='failed'" style="border:none;background:transparent;cursor:pointer;padding:4px 5px;border-radius:5px;color:#f59e0b;display:inline-flex;align-items:center;line-height:1" @click="reprocess(d.id)" title="重试" v-html="Icons.refresh" @mouseenter="e=>e.target.style.background='#fef9c3'" @mouseleave="e=>e.target.style.background='transparent'"></button>
                        <button v-if="d.status!=='failed'" style="border:none;background:transparent;cursor:pointer;padding:4px 5px;border-radius:5px;color:var(--text-muted);display:inline-flex;align-items:center;line-height:1" @click="reprocess(d.id)" title="重新处理" v-html="Icons.refresh" @mouseenter="e=>e.target.style.background='var(--primary-light)'" @mouseleave="e=>e.target.style.background='transparent'"></button>
                        <button style="border:none;background:transparent;cursor:pointer;padding:4px 5px;border-radius:5px;color:var(--text-muted);display:inline-flex;align-items:center;line-height:1" @click="deleteDoc(d.id)" title="删除" v-html="Icons.trash" @mouseenter="e=>e.target.style.background='#fef2f2'" @mouseleave="e=>e.target.style.background='transparent'"></button>
                      </span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>
        <!-- Config Tab -->
        <div v-if="tab=='config'">
          <div style="font-size:15px;font-weight:600;margin-bottom:18px">分块与检索配置</div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;max-width:700px">
            <div class="config-card" style="grid-column:1/-1">
              <div class="config-card-title">分块策略 <span style="font-weight:400;font-size:11px;color:var(--text-muted)">— CSV/Excel 自动按行，PDF/Word 按段落</span></div>
              <select v-model="config.strategy" class="config-select" style="font-size:13px">
                <option value="auto">🤖 自动选择（推荐）</option>
                <option value="recursive">📝 递归拆分 — 按段落</option>
                <option value="fixed">📏 固定大小 — 按字符数</option>
                <option value="row">📊 按行拆分 — 表格专用</option>
                <option value="delimiter">✂️ 自定义分隔符</option>
              </select>
            </div>
            <div v-if="config.strategy=='delimiter'" class="config-card" style="grid-column:1/-1">
              <div class="config-card-title">分隔符</div>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px">
                <button v-for="p in delimiterPresets" :key="p.v" @click="config.delimiter=p.v" class="delim-preset-btn" :style="{background:config.delimiter===p.v?'var(--primary)':'var(--bg)',color:config.delimiter===p.v?'#fff':'var(--text)',border:'1px solid '+(config.delimiter===p.v?'var(--primary)':'var(--border)')}">{{ p.n }}</button>
                <input v-model="config.delimiter" placeholder="或手动输入符号/正则..." style="flex:1;min-width:120px;padding:6px 10px;border:1.5px solid var(--border);border-radius:6px;font-size:12px;outline:none;background:var(--bg);color:var(--text)">
              </div>
              <div class="config-hint">支持正则，如 <code>第[一二三四五六七八九十]+条</code> 按法条拆分</div>
            </div>
            <div class="config-card">
              <div class="config-card-title">检索方式</div>
              <select v-model="config.search_method" class="config-select"><option value="vector">🔍 向量检索</option><option value="hybrid">🔍+📝 混合检索 (向量+BM25)</option></select>
            </div>
            <div class="config-card">
              <div class="config-card-title">块大小 <span class="config-value">{{ config.chunk_size }}</span></div>
              <input type="range" min="100" max="2000" step="50" v-model.number="config.chunk_size" class="config-slider">
              <div class="config-hint">Chunk 最大字符数，越小越精细</div>
            </div>
            <div class="config-card">
              <div class="config-card-title">重叠大小 <span class="config-value">{{ config.chunk_overlap }}</span></div>
              <input type="range" min="0" max="500" step="10" v-model.number="config.chunk_overlap" class="config-slider">
              <div class="config-hint">相邻 Chunk 重叠字符，保证连贯</div>
            </div>
            <div class="config-card">
              <div class="config-card-title">检索 Top-K <span class="config-value">{{ config.top_k }}</span></div>
              <input type="range" min="1" max="10" v-model.number="config.top_k" class="config-slider">
              <div class="config-hint">每次查询返回的文档片段数</div>
            </div>
          </div>
          <button class="btn btn-primary" @click="saveConfig" style="margin-top:18px;padding:9px 26px;font-size:13px;border-radius:8px;display:flex;align-items:center;gap:6px"><span v-html="Icons.save" style="width:14px;height:14px"></span> 保存配置</button>
        </div>
        <!-- Test Tab -->
        <div v-if="tab=='test'">
          <div style="font-size:15px;font-weight:600;margin-bottom:18px">检索测试</div>
          <div style="display:flex;gap:10px;margin-bottom:18px">
            <div style="flex:1;position:relative">
              <span v-html="Icons.search" style="position:absolute;left:12px;top:50%;transform:translateY(-50%);color:var(--text-muted);opacity:.5;width:15px;height:15px"></span>
              <input v-model="testQ" placeholder="输入测试问题..." class="test-input" @keyup.enter="doTest" style="width:100%;padding:10px 14px 10px 36px;border:1.5px solid var(--border);border-radius:10px;font-size:13.5px;outline:none;background:var(--bg);color:var(--text);transition:border-color .15s" @focus="e=>e.target.style.borderColor='var(--primary)'" @blur="e=>e.target.style.borderColor='var(--border)'">
            </div>
            <button class="btn btn-primary" @click="doTest" style="padding:10px 20px;font-size:13px;border-radius:10px;display:flex;align-items:center;gap:6px"><span v-html="Icons.crosshair" style="width:14px;height:14px"></span> 检索</button>
            <label style="font-size:12px;display:flex;align-items:center;gap:6px;white-space:nowrap;cursor:pointer;padding:8px 14px;border:1px solid var(--border);border-radius:10px;background:var(--bg);color:var(--text-secondary)"><input type="checkbox" v-model="testRerank" @change="doTest"> Rerank</label>
          </div>
          <div v-if="testResults.length">
            <div v-for="(r,i) in testResults" :key="i" class="test-card" style="margin-bottom:10px;padding:14px 16px;background:var(--surface);border:1px solid var(--border);border-radius:10px;transition:all .15s" @mouseenter="e=>e.currentTarget.style.borderColor='var(--primary-light)'" @mouseleave="e=>e.currentTarget.style.borderColor='var(--border)'">
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
                <div style="display:flex;align-items:center;gap:8px">
                  <span style="font-weight:700;font-size:12px;color:var(--primary);background:var(--primary-light);padding:2px 8px;border-radius:8px">#{{ i+1 }}</span>
                  <span class="tag" style="font-size:10px;padding:2px 8px;border-radius:8px" :style="{background:r.source==='bm25'?'#fef3c7':'#e0e7ff',color:r.source==='bm25'?'#92400e':'#3730a3'}">{{ r.source==='bm25'?'BM25':'向量' }}</span>
                </div>
                <span style="font-weight:600;font-size:12px" :style="{color:r.score>.7?'#059669':r.score>.4?'#d97706':'#94a3b8'}">{{ (r.score*100).toFixed(0) }}%</span>
              </div>
              <div style="line-height:1.7;font-size:12px;color:var(--text);white-space:pre-wrap" v-html="r._html||r.text"></div>
            </div>
          </div>
          <div v-else style="text-align:center;padding:80px 20px">
            <span v-html="Icons.crosshair" style="color:var(--text-muted);opacity:.15;display:block;margin:0 auto 14px;width:44px;height:44px"></span>
            <div style="font-size:14px;color:var(--text-muted);font-weight:500">输入测试问题查看检索效果</div>
            <div style="font-size:12px;color:var(--text-dim);margin-top:4px">系统会检索最相关的文档片段并显示相似度</div>
          </div>
        </div>
        <!-- Preview Tab -->
        <div v-if="tab=='preview'&&previewId">
          <div v-if="previewTable&&previewTable.sheets" style="margin-bottom:20px">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px">
              <div style="font-weight:600;font-size:13px;display:flex;align-items:center;gap:6px"><span v-html="Icons.table" style="color:var(--primary);width:16px;height:16px"></span> 表格预览 · {{ previewTable.sheets.length }} 个 Sheet</div>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:14px">
              <button v-for="(sh,si) in previewTable.sheets" :key="si" @click="previewSheetIdx=si"
                :style="{padding:'5px 14px',borderRadius:'18px',fontSize:'12px',cursor:'pointer',border:'1.5px solid '+(previewSheetIdx===si?'var(--primary)':'var(--border)'),background:previewSheetIdx===si?'var(--primary-light)':'var(--bg)',color:previewSheetIdx===si?'var(--primary)':'var(--text)',fontWeight:previewSheetIdx===si?'600':'400',transition:'all .15s'}">
                {{ sh.name }} · {{ sh.row_count }} 行
              </button>
            </div>
            <div v-if="previewTable.sheets[previewSheetIdx]" style="border:1px solid var(--border);border-radius:10px;overflow:hidden">
              <div style="overflow-x:auto;max-height:320px">
                <table style="width:100%;border-collapse:collapse;font-size:12px">
                  <thead><tr style="background:var(--surface-alt,#fafbfc);position:sticky;top:0"><th v-for="(h,i) in previewTable.sheets[previewSheetIdx].headers" :key="i" style="padding:8px 14px;text-align:left;border-bottom:2px solid var(--border);font-weight:600;white-space:nowrap;color:var(--text)">{{ h }}</th></tr></thead>
                  <tbody><tr v-for="(r,ri) in previewTable.sheets[previewSheetIdx].rows.slice(0,100)" :key="ri" :style="{background:ri%2===0?'var(--surface)':'var(--surface-alt,#fafbfc)'}"><td v-for="(c,ci) in r" :key="ci" style="padding:6px 14px;border-bottom:1px solid var(--border);max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ c }}</td></tr></tbody>
                </table>
              </div>
            </div>
          </div>
          <div style="display:flex;gap:16px">
            <div style="flex:1;min-width:0">
              <div style="font-weight:600;font-size:12px;margin-bottom:8px;display:flex;align-items:center;gap:6px"><span v-html="Icons.file" style="color:var(--text-muted);width:14px;height:14px"></span> 原始文本 <span v-if="selectedChunkIdx>=0" style="font-weight:400;color:var(--primary);font-size:11px">— 关联分块 #{{ selectedChunkIdx+1 }}</span></div>
              <div id="doc-preview-raw" style="background:var(--surface-alt,#fafbfc);border:1px solid var(--border);border-radius:10px;padding:14px;font-size:12px;line-height:1.7;white-space:pre-wrap;max-height:420px;overflow:auto;font-family:var(--mono)" v-html="highlightedContent"></div>
            </div>
            <div style="flex:1;min-width:0">
              <div style="font-weight:600;font-size:12px;margin-bottom:8px;display:flex;align-items:center;gap:6px"><span v-html="Icons.cube" style="color:var(--primary);width:14px;height:14px"></span> 分块列表 · {{ previewChunks.length }}</div>
              <div style="max-height:420px;overflow-y:auto">
                <div v-if="!previewChunks.length" style="color:var(--text-muted);text-align:center;padding:40px 20px">
                  <span v-html="Icons.alert" style="opacity:.2;display:block;margin:0 auto 10px;width:32px;height:32px"></span>
                  <div style="font-size:12px">暂无分块</div>
                </div>
                <div v-for="c in previewChunks" :key="c.index" @click="selectChunk(c.index)" :style="{marginBottom:'10px',padding:'12px 14px',borderRadius:'10px',fontSize:'12px',transition:'all .15s',cursor:'pointer',background:selectedChunkIdx===c.index?'#eef2ff':'var(--surface-alt,#fafbfc)',border:(selectedChunkIdx===c.index?'2px solid var(--primary)':'1px solid var(--border)')}">
                  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
                    <div style="display:flex;align-items:center;gap:6px">
                      <span :style="{fontWeight:'700',fontSize:'11px',color:selectedChunkIdx===c.index?'var(--primary)':'var(--text-muted)'}">#{{ c.index+1 }}</span>
                      <span class="tag" v-if="c.meta?.source" style="font-size:10px;padding:1px 6px;border-radius:6px;background:var(--bg)">{{ c.meta.source }}</span>
                      <span class="tag" v-if="c.meta?.format" style="font-size:10px;padding:1px 6px;border-radius:6px;background:var(--bg)">{{ c.meta.format }}</span>
                    </div>
                    <div style="display:flex;align-items:center;gap:6px">
                      <span style="font-size:10px;color:var(--text-muted)">{{ c.char_count }} 字</span>
                      <button @click.stop="startEditChunk(c.index)" title="编辑" style="border:none;background:transparent;cursor:pointer;opacity:.4;padding:2px;transition:opacity .12s" v-html="Icons.edit" @mouseenter="e=>e.target.style.opacity='.8'" @mouseleave="e=>e.target.style.opacity='.4'"></button>
                    </div>
                  </div>
                  <div v-if="editingChunkIdx===c.index">
                    <textarea v-model="editingChunkText" rows="4" style="width:100%;padding:8px;border:1.5px solid var(--primary);border-radius:6px;font-size:12px;font-family:var(--mono,monospace);resize:vertical;outline:none;background:var(--surface);color:var(--text);line-height:1.6"></textarea>
                    <div style="display:flex;gap:6px;margin-top:6px">
                      <button @click.stop="saveChunk(c.index)" style="padding:5px 14px;background:var(--primary);color:#fff;border:none;border-radius:6px;font-size:11px;cursor:pointer;display:flex;align-items:center;gap:4px"><span v-html="Icons.check" style="width:12px;height:12px"></span> 保存</button>
                      <button @click.stop="cancelEditChunk()" style="padding:5px 14px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:6px;font-size:11px;cursor:pointer">取消</button>
                    </div>
                  </div>
                  <div v-else style="line-height:1.6;color:var(--text)">{{ c.full?c.full.slice(0,200):c.text.slice(0,200) }}{{ (c.full||c.text||'').length>200?'...':'' }}</div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>

        <!-- Preview Modal (上传后预览确认) -->
        <div v-if="previewOpen" class="modal-overlay open" @click.self="cancelAllPreviews" style="z-index:9999"><div style="max-width:720px;width:90%;max-height:80vh;margin:5vh auto;background:var(--surface);border-radius:14px;overflow:hidden;box-shadow:0 20px 60px rgba(0,0,0,.2);display:flex;flex-direction:column">
          <div style="background:var(--primary-light);padding:14px 20px;display:flex;align-items:center;justify-content:space-between">
            <div style="display:flex;align-items:center;gap:8px">
              <span v-html="Icons.eye" style="color:var(--primary);width:16px;height:16px"></span>
              <span style="font-weight:700;font-size:14px">解析预览 · {{ previewItems.length }} 个文件</span>
            </div>
            <div style="display:flex;gap:8px">
              <button @click="cancelAllPreviews" style="padding:6px 14px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:7px;font-size:12px;cursor:pointer">全部放弃</button>
              <button @click="confirmAllPreviews" :disabled="confirming" style="padding:6px 14px;background:var(--primary);color:#fff;border:none;border-radius:7px;font-size:12px;cursor:pointer">{{ confirming?'处理中...':'全部确认入库' }}</button>
            </div>
          </div>
          <div v-for="item in previewItems" :key="item.filename" style="border-bottom:1px solid var(--border)">
            <!-- Compact row -->
            <div @click="previewExpanded[item.filename]=!previewExpanded[item.filename]" style="display:flex;align-items:center;justify-content:space-between;padding:12px 20px;cursor:pointer;transition:background .12s" @mouseenter="e=>e.currentTarget.style.background='var(--surface-alt,#fafbfc)'" @mouseleave="e=>e.currentTarget.style.background=''">
              <div style="display:flex;align-items:center;gap:8px;flex:1;min-width:0">
                <span style="color:var(--text-muted);flex-shrink:0;width:14px;text-align:center" v-html="previewExpanded[item.filename]?Icons.chevronDown:Icons.chevronRight"></span>
                <span style="font-weight:600;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ item.filename }}</span>
                <span style="font-size:11px;color:var(--text-muted);white-space:nowrap">{{ fmtSize(item.preview?.file_size||0) }} · {{ item.preview?.char_count||0 }} 字 · {{ item.preview?.parse_ms||0 }}ms</span>
                <span v-if="item.preview?.warnings?.length" style="font-size:11px;color:#f59e0b" title="有警告">⚠️</span>
                <span v-if="item.preview?.error" style="font-size:11px;color:#ef4444" title="无法入库">❌</span>
              </div>
              <div style="display:flex;gap:6px;flex-shrink:0">
                <button @click.stop="cancelPreview(item)" style="padding:4px 12px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:6px;font-size:11px;cursor:pointer">放弃</button>
                <button v-if="!item.preview?.error" @click.stop="confirmPreview(item)" :disabled="confirming" style="padding:4px 12px;background:var(--primary);color:#fff;border:none;border-radius:6px;font-size:11px;cursor:pointer">确认入库</button>
                <span v-else style="font-size:11px;color:var(--text-muted)">无法入库</span>
              </div>
            </div>
            <!-- Expanded -->
            <div v-if="previewExpanded[item.filename]" style="padding:0 20px 16px 42px">
              <div v-if="item.preview?.warnings?.length" style="margin-bottom:8px;padding:8px 12px;background:#fffbeb;border:1px solid #fde68a;border-radius:8px;font-size:11px;color:#92400e;line-height:1.5"><div v-for="w in item.preview.warnings" :key="w">⚠️ {{ w }}</div></div>
              <div v-if="docs.some(function(d){return d.filename===item.filename})" style="margin-bottom:8px;padding:8px 12px;background:#eff6ff;border:1px solid #bfdbfe;border-radius:8px;font-size:11px;color:#1e40af;line-height:1.5">ℹ️ 同名文件已存在，确认入库将覆盖并重新处理</div>
              <div v-if="item.preview?.error" style="margin-bottom:8px;padding:8px 12px;background:#fef2f2;border:1px solid #fecaca;border-radius:8px;font-size:11px;color:#991b1b;line-height:1.5">❌ {{ item.preview.error }}</div>
              <div v-if="item.preview?.is_table&&item.preview?.table_preview" style="background:var(--surface-alt,#fafbfc);border:1px solid var(--border);border-radius:8px;overflow:hidden;max-height:320px;overflow:auto"><table style="width:100%;border-collapse:collapse;font-size:11px"><thead><tr style="background:var(--bg)"><th v-for="(c,ci) in item.preview.table_preview.rows[0]?.cells||[]" :key="ci" style="padding:6px 10px;text-align:left;border-bottom:2px solid var(--border);font-weight:600;white-space:nowrap;position:sticky;top:0;background:var(--bg)">{{ c }}</th></tr></thead><tbody><tr v-for="(r,ri) in item.preview.table_preview.rows.slice(1)" :key="ri" :style="{background:ri%2===0?'var(--surface)':'transparent'}"><td v-for="(c,ci) in r.cells" :key="ci" style="padding:5px 10px;border-bottom:1px solid var(--border);max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ c }}</td></tr></tbody></table></div>
              <div v-else-if="item.preview" style="background:var(--surface-alt,#fafbfc);border:1px solid var(--border);border-radius:8px;padding:12px;font-size:11.5px;line-height:1.6;white-space:pre-wrap;max-height:240px;overflow:auto;font-family:var(--mono)">{{ item.preview.preview_text }}</div>
            </div>
          </div>
        </div>

  </div>
</div>
<div v-if="docTooltipShow" class="doc-tooltip" :style="{left:docTooltipX+'px',top:docTooltipY+'px'}" v-html="docTooltipHtml"></div>`,
});

app.mixin({ computed: { App() { return window.AppStore; }, Q() { return window.QueryStore; } } });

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

app.mount('#app');

/* Docs Panel
   ── 直接使用下方 inline template，无需加载外部文件。
       模板由 Vue 编译，所有 v-if/v-for/@click 正常运作。 */

