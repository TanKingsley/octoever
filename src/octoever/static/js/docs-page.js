/* ===== OctoEver 业务文档管理 — 独立全屏页面 =====
   由原 index.html 中的 docs-panel 弹窗组件抽取而来：
   - 外层 modal-overlay/modal-box 改为全屏 flex 布局
   - Q.toast → 组件内自带的 toast()（独立页面不加载 query-store.js）
   - window.showConfirm 全局确认框复制自 app.js
   - 新增 confirmUpload（原模板引用了但从未定义，拖拽上传会报错，顺带修复） */
console.log('[OctoEver] docs-page.js loaded');
const { createApp } = Vue;
// 注意：icons.js 已声明全局 const Icons（window.Icons），此处不得再声明同名 const

/* ── 鉴权：/api 请求自动带 token，401 跳登录 ── */
(function() {
  const token = localStorage.getItem('nl2sql_token');
  if (!token) { window.location.href = '/login'; }
  const orig = window.fetch;
  window.fetch = function(url, opts={}) {
    if (typeof url === 'string' && url.startsWith('/api/')) {
      opts.headers = { ...(opts.headers||{}), 'Authorization': 'Bearer ' + token };
    }
    return orig(url, opts).then(r => {
      if (r.status === 401) { localStorage.clear(); window.location.href = '/login'; }
      return r;
    });
  };
})();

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

/* ── 业务文档页面组件 ── */
const DocsPage = {
  name: 'docs-page',
  data: function() {
    return {
      Icons: window.Icons || {},
      tab: 'list',
      docs: [],
      fileTypeFilter: 'all',
      config: { strategy:'auto', search_method:'vector', chunk_size:500, chunk_overlap:50, top_k:3, delimiter:'' },
      delimiterPresets: [{n:'换行 \\n',v:'\\n'},{n:'空行 \\n\\n',v:'\\n\\n'},{n:'分号 ；',v:'；'},{n:'加号 +',v:'+'},{n:'制表 \\t',v:'\\t'}],
      previewId: null, previewSheetIdx: 0, previewContent: '', previewChunks: [], previewTable: null,
      selectedChunkIdx: -1, editingChunkIdx: -1, editingChunkText: '',
      testQ: '', testResults: [], testRerank: false,
      uploading: false, uploadMsg: '',
      docSearch: '', docTooltipHtml: '', docTooltipX: 0, docTooltipY: 0, docTooltipShow: false,
      previewOpen: false, previewItems: [], previewExpanded: {}, confirming: false,
    };
  },
  computed: {
    filteredDocs: function() {
      var s = this.docSearch.trim().toLowerCase();
      var ft = this.fileTypeFilter;
      return this.docs.filter(function(d) {
        var nameOk = !s || d.filename.toLowerCase().indexOf(s) >= 0;
        var typeOk = ft === 'all' || d.file_type === ft || (ft === 'doc' && (d.file_type === 'doc' || d.file_type === 'docx'));
        return nameOk && typeOk;
      });
    },
    uploadMsgClass: function() {
      var m = this.uploadMsg; if (!m) return '';
      return m.indexOf('失败') >= 0 ? 'text-danger' : m.indexOf('完成') >= 0 ? 'text-success' : '';
    },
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
  mounted: function() { this.loadAll(); },
  methods: {
    toast: function(msg, type, duration) {
      var dur = duration || 2500;
      var container = document.querySelector('.docs-toast-container');
      if (!container) {
        container = document.createElement('div');
        container.className = 'docs-toast-container';
        container.style.cssText = 'position:fixed;top:16px;right:16px;z-index:99999;display:flex;flex-direction:column;gap:8px;align-items:flex-end';
        document.body.appendChild(container);
      }
      var el = document.createElement('div');
      el.style.cssText = 'background:' + (type === 'success' ? '#065f46' : type === 'error' ? '#991b1b' : type === 'warning' ? '#b45309' : 'var(--primary,#1E90FF)') + ';color:#fff;padding:10px 16px;border-radius:10px;font-size:13px;box-shadow:0 4px 20px rgba(0,0,0,.15);opacity:0;transform:translateY(-6px);transition:all .2s';
      el.textContent = msg;
      container.appendChild(el);
      requestAnimationFrame(function() { el.style.opacity = '1'; el.style.transform = 'translateY(0)'; });
      setTimeout(function() {
        el.style.opacity = '0'; el.style.transform = 'translateY(-6px)';
        setTimeout(function() { if (el.parentNode) el.parentNode.removeChild(el); }, 200);
      }, dur);
    },

    loadAll: async function() {
      try { var r = await fetch('/api/v1/docs'); var all = (await r.json()) || []; var newDocs = all.filter(function(d) { return d.status !== 'pending'; }); var sm = {}; this.docs.forEach(function(d) { if (d._sel) sm[d.id] = true; }); newDocs.forEach(function(d) { if (sm[d.id]) d._sel = true; }); this.docs = newDocs; } catch(e) {}
      try { var r2 = await fetch('/api/v1/docs/config'); var c = await r2.json(); if (c && c.chunk_size) this.config = c; } catch(e) {}
      var self = this; clearInterval(this._poll);
      if (this.docs.some(function(d) { return d.status === 'processing' || d.status === 'pending'; })) this._poll = setInterval(function() { self.loadAll(); }, 3000);
    },
    triggerUpload: function() {
      var i = document.createElement('input'); i.type = 'file'; i.multiple = true; i.accept = '.pdf,.docx,.doc,.txt,.md,.html,.csv,.xlsx,.xls,.jpg,.jpeg,.png,.bmp,.tiff,.tif';
      var self = this;
      i.onchange = function(e) {
        var files = e.target.files; if (!files.length) return;
        var maxSize = 20 * 1024 * 1024, maxBatch = 10, rejected = [];
        if (files.length > maxBatch) { self.toast('单次最多 ' + maxBatch + ' 个', 'warning', 4000); return; }
        for (var j = 0; j < files.length; j++) { var f = files[j], ext = f.name.split('.').pop().toLowerCase(); if (f.size > maxSize || ['pdf','docx','doc','txt','md','html','csv','xlsx','xls','jpg','jpeg','png','bmp','tiff','tif'].indexOf(ext) === -1) rejected.push(f.name); }
        if (rejected.length) {
          self.toast('以下文件不符合要求：' + rejected.join('、'), 'warning', 5000);
          if (files.length - rejected.length === 0) return;
          var dt = new DataTransfer();
          for (var k = 0; k < files.length; k++) { if (rejected.indexOf(files[k].name) === -1) dt.items.add(files[k]); }
          files = dt.files;
        }
        self.doUpload(files);
      };
      i.click();
    },
    confirmUpload: function(files) {
      // 拖拽上传入口：与 triggerUpload 相同的校验后直接上传
      if (!files || !files.length) return;
      var maxSize = 20 * 1024 * 1024, maxBatch = 10, rejected = [];
      if (files.length > maxBatch) { this.toast('单次最多 ' + maxBatch + ' 个', 'warning', 4000); return; }
      for (var j = 0; j < files.length; j++) { var f = files[j], ext = f.name.split('.').pop().toLowerCase(); if (f.size > maxSize || ['pdf','docx','doc','txt','md','html','csv','xlsx','xls','jpg','jpeg','png','bmp','tiff','tif'].indexOf(ext) === -1) rejected.push(f.name); }
      if (rejected.length) {
        this.toast('以下文件不符合要求：' + rejected.join('、'), 'warning', 5000);
        if (files.length - rejected.length === 0) return;
        var dt = new DataTransfer();
        for (var k = 0; k < files.length; k++) { if (rejected.indexOf(files[k].name) === -1) dt.items.add(files[k]); }
        files = dt.files;
      }
      this.doUpload(files);
    },
    doUpload: async function(files) {
      this.uploading = true; this.uploadMsg = '';
      try {
        var fd = new FormData();
        for (var i = 0; i < files.length; i++) fd.append('files', files[i]);
        var r = await fetch('/api/v1/docs/upload', { method: 'POST', body: fd });
        var j = await r.json();
        this.previewItems = j.results || []; this.previewExpanded = {};
        if (this.previewItems.length > 0) this.previewExpanded[this.previewItems[0].filename] = true;
        this.previewOpen = true; this.tab = "upload";
      } catch(e) { this.uploadMsg = '上传失败'; }
      this.uploading = false;
    },
    confirmPreview: async function(item) {
      if (!item || !item.id) return;
      this.confirming = true;
      try {
        await fetch('/api/v1/docs/' + item.id + '/process', { method: 'POST' });
        this.previewItems = this.previewItems.filter(function(x) { return x.id !== item.id; });
        if (!this.previewItems.length) { this.previewOpen = false; this.tab = "list"; }
        this.loadAll(); this.toast("已入库", "success");
      } catch(e) { this.toast('入库失败', 'error'); }
      this.confirming = false;
    },
    cancelPreview: async function(item) {
      if (!item || !item.id) return;
      try {
        await fetch('/api/v1/docs/' + item.id, { method: 'DELETE' });
        this.previewItems = this.previewItems.filter(function(x) { return x.id !== item.id; });
        if (!this.previewItems.length) { this.previewOpen = false; this.tab = 'list'; this.loadAll(); }
      } catch(e) {
        this.previewItems = this.previewItems.filter(function(x) { return x.id !== item.id; });
        if (!this.previewItems.length) this.previewOpen = false;
      }
    },
    confirmAllPreviews: async function() {
      var all = this.previewItems.filter(function(x) { return x.status === 'pending' || x.status === 'ok'; });
      this.confirming = true;
      for (var i = 0; i < all.length; i++) { try { await fetch('/api/v1/docs/' + all[i].id + '/process', { method: 'POST' }); } catch(e) {} }
      this.previewOpen = false; this.tab = 'list'; this.loadAll();
      this.toast('已入库 ' + all.length + ' 个文档', 'success');
      this.confirming = false;
    },
    cancelAllPreviews: async function() {
      var all = this.previewItems;
      for (var i = 0; i < all.length; i++) { try { await fetch('/api/v1/docs/' + all[i].id, { method: 'DELETE' }); } catch(e) {} }
      this.previewOpen = false; this.tab = 'list'; this.loadAll();
    },
    preview: async function(id) {
      this.previewId = id; this.tab = 'preview'; this.previewSheetIdx = 0; this.previewTable = null;
      try { this.previewContent = ((await (await fetch('/api/v1/docs/' + id + '/content')).json()).content || ''); } catch(e) {}
      try { var r = await fetch('/api/v1/docs/' + id + '/chunks'); this.previewChunks = await r.json(); } catch(e) {}
      var doc = this.docs.find(function(x) { return x.id === id; });
      if (doc && ['xlsx','xls','csv'].indexOf(doc.file_type) >= 0) { try { var r2 = await fetch('/api/v1/docs/' + id + '/table'); if (r2.ok) this.previewTable = await r2.json(); } catch(e) {} }
    },
    deleteDoc: async function(id) {
      var self = this;
      var ok = await window.showConfirm('确定删除该文档？此操作不可撤销。', '删除');
      if (!ok) return;
      try { await fetch('/api/v1/docs/' + id, { method: 'DELETE' }); this.previewId = null; this.loadAll(); self.toast('已删除', 'success'); } catch(e) {}
    },
    deleteSelected: async function() {
      var self = this, sel = this.docs.filter(function(d) { return d._sel; });
      if (!sel.length) return;
      var ok = await window.showConfirm('确定删除选中的 ' + sel.length + ' 个文档？此操作不可撤销。', '删除');
      if (!ok) return;
      try {
        await fetch('/api/v1/docs/batch-delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: sel.map(function(d) { return d.id; }) }) });
        this.loadAll(); self.toast('已删除 ' + sel.length + ' 个文档', 'success');
      } catch(e) {}
    },
    saveConfig: async function() {
      var self = this;
      try {
        await fetch('/api/v1/docs/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(this.config) });
        this.toast('配置已保存', 'success');
        var ok = await window.showConfirm('配置已更新，是否对已有文档重新分块？', '重新分块');
        if (ok) this.reprocessAll();
      } catch(e) {}
    },
    reprocessAll: async function() {
      var self = this, d = this.docs.filter(function(x) { return x.status === 'completed'; });
      if (!d.length) return;
      var ok = await window.showConfirm('将对全部 ' + d.length + ' 个已完成文档重新处理，继续？', '重新处理');
      if (!ok) return;
      this.tab = 'list';
      for (var i = 0; i < d.length; i++) { try { await fetch('/api/v1/docs/' + d[i].id + '/reprocess', { method: 'POST' }); } catch(e) {} }
      this.loadAll(); self.toast('已开始', 'success');
    },
    reprocessFailed: async function() {
      var self = this, d = this.docs.filter(function(x) { return x.status === 'failed'; });
      if (!d.length) return;
      var ok = await window.showConfirm('将重试全部 ' + d.length + ' 个失败文档，继续？', '重试失败');
      if (!ok) return;
      this.tab = 'list';
      for (var i = 0; i < d.length; i++) { try { await fetch('/api/v1/docs/' + d[i].id + '/reprocess', { method: 'POST' }); } catch(e) {} }
      setTimeout(function() { self.loadAll(); }, 1500);
      self.toast('已提交 ' + d.length + ' 个重试', 'success');
    },
    doTest: async function() {
      if (!this.testQ.trim()) return;
      try {
        this.testResults = await (await fetch('/api/v1/docs/test-retrieve', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ question: this.testQ, rerank: this.testRerank }) })).json();
        if (this.testQ) {
          var qq = this.testQ;
          this.testResults.forEach(function(r) {
            r._html = r.text;
            try { qq.split(/\s+/).filter(function(w) { return w.length > 1; }).forEach(function(w) { r._html = r._html.replace(new RegExp('(' + w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'gi'), '<mark style="background:#fde68a;color:#92400e;padding:0 2px;border-radius:2px">$1</mark>'); }); } catch(e) {}
          });
        }
      } catch(e) {}
    },
    highlight: function(text, q) {
      if (!q || !text) return text;
      var words = q.split(/\s+/).filter(function(w) { return w.length > 1; });
      var t = text;
      words.forEach(function(w) { try { t = t.replace(new RegExp('(' + w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'gi'), '<mark style="background:#fde68a;color:#92400e;padding:0 2px;border-radius:2px">$1</mark>'); } catch(e) {} });
      return t;
    },
    reprocess: async function(id) {
      var self = this;
      var ok = await window.showConfirm('重新处理该文档？', '重新处理');
      if (!ok) return;
      try { await fetch('/api/v1/docs/' + id + '/reprocess', { method: 'POST' }); this.loadAll(); self.toast('已开始重新处理', 'success'); } catch(e) {}
    },
    fmtSize: function(b) { return b < 1024 ? b + 'B' : b < 1048576 ? (b / 1024).toFixed(1) + 'KB' : (b / 1048576).toFixed(1) + 'MB'; },
    fmtMs: function(ms) { if (ms < 1) return '<1ms'; if (ms < 1000) return ms.toFixed(1) + 'ms'; if (ms < 60000) return (ms / 1000).toFixed(1) + 's'; return (ms / 60000).toFixed(1) + 'm'; },
    stageIconHtml: function(s) { var I = window.Icons || {}; return ({ parse: (I.file || '') + ' Parse', chunk: (I.cube || '') + ' Chunk', embed: (I.brain || '') + ' Embed', done: (I.check || '') + ' Done', error: (I.alert || '') + ' Failed', warn: (I.alert || '') + ' Warning' })[s] || s; },
    stageTooltip: function(stages, status, err) {
      var h = '<div class=doc-stages>';
      if (stages && stages.length) {
        stages.forEach(function(s) {
          if (s.stage === 'warn' && s.msg) {
            h += '<div class=doc-stage-row style=color:#f59e0b><span>' + this.stageIconHtml('warn') + '</span><span class=doc-stage-time>!</span></div>';
            h += '<div style=color:#92400e;font-size:10px;max-width:240px;white-space:normal;line-height:1.4;margin-bottom:2px>' + (s.msg || '') + '</div>';
          } else {
            h += '<div class=doc-stage-row><span>' + this.stageIconHtml(s.stage) + '</span><span class=doc-stage-time>' + this.fmtMs(s.elapsed_ms || 0) + '</span></div>';
          }
        }.bind(this));
      } else {
        var label = status === 'completed' ? 'done' : status === 'failed' ? 'error' : 'pending';
        h += '<div class=doc-stage-row><span>' + this.stageIconHtml(label) + '</span><span class=doc-stage-time>--</span></div>';
      }
      if (status === 'failed' && err) {
        h += '<div style=height:1px;background:var(--border);margin:2px 0></div>';
        h += '<div style=color:#ef4444;font-size:11px;max-width:240px;white-space:normal;line-height:1.4>' + (err || '') + '</div>';
      }
      return h + '</div>';
    },
    iconForType: function(t) { return ({ pdf: '📕', docx: '📘', doc: '📘', txt: '📄', md: '📝', html: '🌐', csv: '📊', xlsx: '📈', jpg: '🖼️', jpeg: '🖼️', png: '🖼️', bmp: '🖼️', tiff: '🖼️', tif: '🖼️' })[t] || '📄'; },
    typeColor: function(t) { return ({ pdf: '#ef4444', docx: '#3b82f6', doc: '#3b82f6', txt: '#6b7280', md: '#8b5cf6', html: '#f59e0b', csv: '#10b981', xlsx: '#22c55e', jpg: '#a855f7', jpeg: '#a855f7', png: '#a855f7', bmp: '#a855f7', tiff: '#a855f7', tif: '#a855f7' })[t] || '#94a3b8'; },
    toggleAll: function(e) { var v = e.target.checked; this.docs.forEach(function(d) { d._sel = v; }); },
    showDocTooltip: function(e, stages, status, err) { var h = this.stageTooltip(stages, status, err); if (!h) { this.docTooltipShow = false; return; } this.docTooltipHtml = h; this.docTooltipX = e.clientX; this.docTooltipY = e.clientY; this.docTooltipShow = true; },
    hideDocTooltip: function() { this.docTooltipShow = false; },
    selectChunk: function(idx) {
      this.selectedChunkIdx = idx;
      var self = this;
      setTimeout(function() {
        var el = document.getElementById('doc-preview-raw');
        if (!el) return;
        var mk = el.querySelector('mark.chunk-highlight');
        if (mk) mk.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }, 50);
    },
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
          self.toast('分块已更新', 'success');
          var chunks = JSON.parse(JSON.stringify(self.previewChunks));
          chunks[idx].full = self.editingChunkText;
          chunks[idx].text = self.editingChunkText.length > 200 ? self.editingChunkText.substring(0, 200) + '...' : self.editingChunkText;
          chunks[idx].char_count = self.editingChunkText.length;
          self.previewChunks = chunks;
        } else {
          self.toast('保存失败', 'error');
        }
      } catch(e) { self.toast('保存失败', 'error'); }
      this.editingChunkIdx = -1;
      this.editingChunkText = '';
    },
  },
  template: `<div style="flex:1;display:flex;flex-direction:column;min-height:0;overflow:hidden;background:var(--bg)">
    <!-- Header -->
    <div style="display:flex;align-items:center;justify-content:space-between;padding:10px 24px;border-bottom:1px solid var(--border);background:linear-gradient(135deg,#f0f4ff,var(--surface));flex-shrink:0">
      <div style="display:flex;align-items:center;gap:12px;font-size:11px;color:var(--text-muted)">
        <span v-html="Icons.doc" style="color:var(--primary);opacity:.85"></span>
        <span>{{ docs.length }} 个文档 · {{ config.strategy==='auto'?'自动':config.strategy==='recursive'?'段落':config.strategy==='fixed'?'固定大小':config.strategy==='row'?'按行':'分隔符' }} · {{ config.search_method==='hybrid'?'混合':'向量' }}检索</span>
      </div>
      <span v-if="docs.some(d=>d.status==='processing')" style="font-size:11px;color:#d97706;display:flex;align-items:center;gap:5px;background:#fffbeb;padding:4px 10px;border-radius:12px"><span class="spinner" style="width:11px;height:11px;border-width:2px"></span> {{ docs.filter(d=>d.status==='processing').length }} 个处理中</span>
    </div>
    <!-- Body -->
    <div style="display:flex;flex:1;min-height:0;overflow:hidden">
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
            <div style="font-size:12px;color:var(--text-muted)">支持 PDF · DOCX · DOC · TXT · MD · HTML · CSV · XLSX · 图片(OCR)，单文件 20MB，最多 10 个</div>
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
    </div></div>
  </div>
  <div v-if="docTooltipShow" class="doc-tooltip" :style="{left:docTooltipX+'px',top:docTooltipY+'px'}" v-html="docTooltipHtml"></div>`,
};

/* ── 根组件：顶部导航栏（返回/标题/主题切换） ── */
const rootApp = createApp({
  data() { return { Icons: window.Icons || {}, theme: (document.documentElement.getAttribute('data-theme') || 'light') }; },
  methods: {
    toggleTheme() {
      this.theme = this.theme === 'light' ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', this.theme);
      localStorage.setItem('nl2sql-theme', this.theme);
    },
  },
  mounted() {
    window.addEventListener('storage', e => {
      if (e.key === 'nl2sql-theme' && e.newValue) {
        this.theme = e.newValue;
        document.documentElement.setAttribute('data-theme', e.newValue);
      }
    });
  },
});
rootApp.component('docs-page', DocsPage);
rootApp.mount('#app');
