/* ===== NL2SQL Vue 3 Application — Core ===== */
console.log('[NL2SQL] app.js loaded');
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
      if (e.key === 'Escape') { ERModal.open = false; }
    });
  },
});

/* LeftNavBar — 最左侧图标导航栏 */
app.component('left-nav-bar', {
  template: `<nav id="leftnav" style="height:100%">
    <button @click="App.layoutConfigOpen=true" title="前端布局">🎨</button>
    <div style="flex:1"></div>
    <button @click="App.settingsOpen=true" title="系统配置">${Icons.settings}</button>
    <button @click="App.shortcutsOpen=true" title="快捷键">?</button>
    <button @click="App.userManageOpen=true" :title="App.username+' @ '+App.tenant_id">${Icons.user}</button>
  </nav>`,
});

/* StatusBar */
app.component('status-bar', {
  template: `<div id="status-bar">
    <span class="brand">${Icons.brain} NL2SQL</span>
    <span style="font-size:9px;color:var(--text-dim)">v0.10.2</span>
    <span><span class="dot" :class="App.health.database_connected?'ok':'down'"></span>DB</span>
    <span><span class="dot" :class="App.health.llm_configured?'ok':'degraded'"></span>LLM</span>
    <span><span class="dot" :class="App.health.chroma_ok?'ok':'down'"></span>Cache</span>
    <span><span class="dot" :class="App.health.embedding_ok?'ok':'down'"></span>Embed</span>
    <a href="/dashboard" title="运维大盘" style="font-size:11px;color:var(--text-muted);text-decoration:none">📊</a>
    <a href="/board" title="业务看板" style="font-size:11px;color:var(--text-muted);text-decoration:none;margin-left:-6px">📈</a>
    <button @click="App.toggleTheme()" style="background:none;border:none;cursor:pointer;font-size:14px">{{ App.theme==='light'?'🌙':'☀️' }}</button>
    <button @click="App.logout()" style="background:none;border:none;cursor:pointer;font-size:11px;color:var(--text-muted)">🚪</button>
    <button @click="App.toggleSidebar()" style="background:none;border:none;cursor:pointer;color:var(--text-muted)">☰</button>
    <button @click="App.toggleRightbar()" style="background:none;border:none;cursor:pointer;color:var(--text-muted)">📋</button>
    <button v-if="App.can('semantic')" @click="App.semanticOpen=true" title="语义层" style="background:none;border:none;cursor:pointer;font-size:13px;color:var(--text-muted)">🏷️</button>
  </div>`,
});

/* SchemaPanel */
app.component('schema-panel', {
  data() { return { search:'', expanded:{}, renamingId:null, renameTitle:'' }; },
  methods: {
    toggle(id) { this.expanded[id] = !this.expanded[id]; if(this.expanded[id]){const t=this.filtered[id];if(t)Q.loadProfiles(t.name);} },
    showER() { ERModal.schema=Q.schema; ERModal.open=true; setTimeout(()=>ERModal.render(),300); },
    expandAll() { Q.schema.forEach((_,i) => this.expanded[i] = true); },
    collapseAll() { this.expanded = {}; },
    async clearAllConvs() { if(!confirm('删除所有对话?'))return; await fetch('/api/v1/conversations',{method:'DELETE'}); Q.currentConvId=null; Q.messages=[]; Q.currentResult=null; await Q.loadConversations(); Q.toast('已清空','success'); },
    startRename(c) { this.renamingId=c.id; this.renameTitle=c.title||''; this.$nextTick(()=>{const inp=this.$el.querySelector('input');if(inp){inp.focus();inp.select();}}); },
    async finishRename(id) { if(!this.renameTitle.trim()||this.renamingId!==id){this.renamingId=null;return;} try{await fetch('/api/v1/conversations/'+id,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({title:this.renameTitle.trim()})});await Q.loadConversations();Q.toast('已重命名','success');}catch(e){} this.renamingId=null; },
  },
  computed: {
    filtered() { if (!this.search) return Q.schema; const q = this.search.toLowerCase(); return Q.schema.filter(t => t.name.toLowerCase().includes(q) || (t.columns||[]).some(c => c.name.toLowerCase().includes(q))); },
  },
  template: `<aside id="sidebar" :class="{closed:!App.sidebarOpen}">
    <div class="side-section conv"><div class="side-header">💬 对话 <span><button class="btn-icon" @click="Q.exportConv('md')" style="font-size:10px" title="导出 Markdown">📝</button><button class="btn-icon" @click="Q.exportConv('json')" style="font-size:10px" title="导出 JSON">📥</button><button class="btn-icon" @click="clearAllConvs()" style="font-size:11px">${Icons.trash}</button><button class="btn-icon" @click="Q.newConversation()">+</button></span></div>
      <div class="conv-list"><div v-if="!Q.conversations.length" class="empty-state">暂无对话</div>
        <div v-for="c in Q.conversations" :key="c.id" class="conv-item" :class="{active:c.id===Q.currentConvId}" @click="Q.switchConversation(c.id)"><span class="title" v-if="renamingId!==c.id" @dblclick.stop="startRename(c)">{{ c.title||'新对话' }}</span><input v-else v-model="renameTitle" @keydown.enter.prevent="finishRename(c.id)" @keydown.escape="renamingId=null;renameTitle=''" style="flex:1;font-size:11px;padding:2px 4px;border:1px solid var(--primary);border-radius:3px;outline:none;background:var(--bg);color:var(--text)"><span class="count">{{ c.turn_count }}轮</span><span style="font-size:9px;color:var(--text-dim);margin-left:4px">{{ (c.updated_at||c.created_at||'').slice(0,10) }}</span><button class="del" @click.stop="Q.deleteConversation(c.id)">${Icons.trash}</button></div>
      </div>
    </div>
    <div class="side-divider" @mousedown="Q.startResizeY($event)"></div>
    <div class="side-section schema" style="flex:2;display:flex;flex-direction:column;overflow:hidden">
      <div class="side-header">📊 Schema <button class="btn-icon" @click="Q.reindexSchema()" title="重建索引" style="font-size:11px">🔄</button></div>
      <div class="schema-actions"><button @click="expandAll">📂</button><button @click="collapseAll">📁</button><button @click="showER">🔗</button></div>
      <input class="schema-search" v-model="search" placeholder="搜索表或字段...">
      <div class="schema-wrap"><div v-if="Q.schemaLoading" class="empty-state"><span class="spinner"></span></div>
        <div v-for="(t,i) in filtered" :key="t.name">
          <div class="table-node" @click="toggle(i)">📋 {{ t.name }} <span class="col-count">({{ (t.columns||[]).length }})</span></div>
          <div class="col-list" :class="{open:expanded[i]}"><div v-for="c in (t.columns||[])" class="col-item" style="cursor:pointer" @click.stop="Q._fillInput('查询 '+t.name+' 的 '+c.name)" :title="'查询 '+t.name+' 的 '+c.name"><span class="pk" v-if="c.primary_key">🔑</span> {{ c.name }} <span style="color:var(--text-dim)">{{ c.type }}</span></div></div>
        </div>
      </div>
    </div>
  </aside>`,
});

/* Welcome */
app.component('welcome-view', {
  computed: {
    examples() {
      const ex = ['统计本月数据', '查询最近30天的新增记录'];
      const tables = Q.schema || [];
      if (tables.length) {
        const t = tables[0];
        ex.unshift('查询所有' + t.name);
        if (tables.length > 1) ex.splice(1, 0, '关联' + tables[0].name + '和' + tables[1].name + '查询');
      }
      return ex;
    },
  },
  template: `<div class="welcome"><h2>🧠 NL2SQL 工作台</h2><p>输入自然语言，AI 自动生成 SQL 并执行查询</p><div class="examples"><span class="ex-chip" v-for="ex in examples" :key="ex" @click="$emit('query',ex)">{{ ex }}</span></div></div>`,
});

/* Messages */
app.component('msg-question', {
  props: ['text', 'index', 'sql'],
  data() { return { editing: false, editText: '', hover: false, favorited: false }; },
  methods: {
    startEdit() { this.editText = this.text; this.editing = true; this.$nextTick(() => { const el = this.$el.querySelector('.edit-input'); if (el) { el.focus(); el.select(); } }); },
    confirmEdit() { if (!this.editText.trim()) return; this.editing = false; Q._replaceMode = true; Q._replaceIdx = (this.index != null) ? this.index + 1 : Q.messages.findIndex(m => m.type==='result'); Q._fillInput(this.editText.trim()); Q.doQuery(); },
    cancelEdit() { this.editing = false; },
    async saveFav() {
      const wasFav = this.favorited;
      this.favorited = !wasFav;
      const sql = (this.index!=null && Q.messages[this.index+1] && Q.messages[this.index+1].data)
        ? Q.messages[this.index+1].data.sql : '';
      try {
        if (!wasFav) {
          // 收藏
          await fetch('/api/v1/favorites', {
            method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({ name: (this.text||'').slice(0,40), question: this.text||'', sql: sql||'', group: Q.favoriteGroupFilter || '默认' })
          });
        } else {
          // 取消
          await fetch('/api/v1/favorites/by-question', {
            method:'DELETE', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({ question: this.text||'' })
          });
        }
        // 同步历史标记
        await Q.loadHistory();
        const h = Q.history.find(x => x.question === this.text || (this.text && x.question && x.question.includes(this.text.slice(0,20))));
        if (h) await fetch('/api/v1/history/'+h.id+'/favorite', { method:'POST' });
        await Q.loadFavorites(Q.favoriteGroupFilter);
        await Q.loadHistory();
      } catch(e) { this.favorited = wasFav; }
    },
  },
  template: `
  <div class="chat-q" @mouseenter="hover=true" @mouseleave="hover=false" style="display:flex;flex-direction:column;align-items:flex-end">
    <div v-if="!editing" class="bubble" style="text-align:left">{{ text }}</div>
    <div v-else style="display:flex;align-items:flex-end;gap:4px;max-width:90%">
      <textarea v-model="editText" @keydown.enter.prevent="confirmEdit" @keydown.escape="cancelEdit" rows="2" :cols="Math.max(30, (text||'').length)" style="padding:8px 14px;border:2px solid var(--primary);border-radius:16px 16px 4px 16px;font-size:13px;font-family:inherit;resize:none;outline:none;background:var(--bg);color:var(--text)"></textarea>
      <div style="display:flex;flex-direction:column;gap:2px">
        <button @click="confirmEdit" style="background:var(--primary);color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:12px;padding:4px 8px">✅</button>
        <button @click="cancelEdit" style="background:none;border:none;cursor:pointer;font-size:12px;color:var(--text-muted)">✕</button>
      </div>
    </div>
    <div v-if="!editing && hover" style="display:flex;gap:8px;margin-top:2px">
      <button @click="startEdit" title="编辑重问" style="background:none;border:none;cursor:pointer;font-size:12px;color:var(--text-muted);padding:0">✏️</button>
      <button @click="saveFav" :title="favorited?'取消收藏':'收藏'" :style="{background:'none',border:'none',cursor:'pointer',fontSize:'12px',color:favorited?'var(--warning)':'var(--text-muted)',padding:'0'}">{{ favorited?'★':'☆' }}</button>
    </div>
  </div>`,
});
app.component('msg-loading', { props:['stage','text'], template: `<div class="chat-a"><span class="spinner"></span> {{ text||'AI 正在生成 SQL...' }}</div>` });
app.component('msg-error', { props:['text'], template: `<div class="error-box"><strong>❌ 请求失败</strong><br>{{ text }}</div>` });
app.component('msg-chat', { props:['text'], template: `<div class="chat-a"><div style="font-size:13px;white-space:pre-wrap">{{ text }}</div></div>` });

/* SQL Block with CodeMirror */
app.component('sql-block', {
  props: ['sql'], mounted() { this.$nextTick(() => { const el=this.$el.querySelector('.cm-wrapper'); if(el&&!this._cm){this._cm=CodeMirror(el,{value:this.sql||'',mode:'text/x-sql',theme:App.theme==='dark'?'dracula':'default',lineNumbers:true,readOnly:true,viewportMargin:10,tabSize:2});this._cm.setSize(null,'auto');} }); },
  watch: { sql(v) { if(this._cm&&v!==this._cm.getValue())this._cm.setValue(v||''); } },
  template: `<div v-if="sql" style="margin-bottom:10px"><div class="cm-wrapper" style="border-radius:6px;overflow:hidden;font-size:13px"></div></div>`,
});

/* Insight Card */
