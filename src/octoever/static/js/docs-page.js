/* ===== OctoEver 知识库管理 — 独立全屏页面 =====
   由原业务文档管理页重构而来（Phase 3）：
   - 页面级 Tab：【知识库管理】+【检索测试】两块同页切换
   - 知识库管理：根目录卡片网格（分组文件夹 + 知识库）/ 文件夹视图 / 知识库详情双 Tab
   - 右侧上传抽屉：绑定当前知识库，高级配置默认折叠（本次覆盖解析参数）
   - 检索测试：KB 下拉（/kb/list）+ Top-K 可改 + 按知识库召回（/kb/{id}/test-retrieve）
   - 删除知识库二次强确认（级联删文档+向量） */
console.log('[OctoEver] docs-page.js loaded');
const { createApp } = Vue;
// 注意：icons.js 已声明全局 const Icons（window.Icons），此处不得再声明同名 const

/* 上传支持的文件扩展名（文件/文件夹共用校验白名单） */
const UPLOAD_EXTS = ['pdf','docx','doc','txt','md','html','csv','xlsx','xls','jpg','jpeg','png','bmp','tiff','tif'];

/* ── 鉴权：/api 请求自动带 token，401 跳登录 ── */
(function() {
  const token = localStorage.getItem('nl2sql_token');
  if (!token) { window.location.href = '/login'; }
  const orig = window.fetch;
  window.fetch = function(url, opts={}) {
    // 每次读 localStorage：滑动续期后新 token 立即生效
    const t = localStorage.getItem('nl2sql_token');
    if (typeof url === 'string' && url.startsWith('/api/') && t) {
      opts.headers = { ...(opts.headers||{}), 'Authorization': 'Bearer ' + t };
    }
    return orig(url, opts).then(r => {
      const refreshed = r && r.headers && r.headers.get('X-Refresh-Token');
      if (refreshed) localStorage.setItem('nl2sql_token', refreshed);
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

/* ── 知识库管理页面组件 ── */
const DocsPage = {
  name: 'docs-page',
  data: function() {
    return {
      Icons: window.Icons || {},
      // 页面级 tab：kb=知识库管理 | retrieve=检索测试
      pageTab: 'kb',
      // 检索测试（tab 内嵌）
      kbs: [], kbId: '', topK: 3, question: '', loading: false, results: [], searched: false, searchErr: '', retrieveInfo: '', kbConfig: null,
      // 检索作用域：kb=按知识库 | folder=按文件夹（跨其下全部知识库）
      scope: 'kb', folders: [], folderId: '', searchMethod: 'vector',
      // 视图：root=根目录网格 | folder=文件夹 | kb=知识库详情 | preview=文档预览
      view: 'root',
      tree: { folders: [], root_kbs: [], default_kb_id: '' },
      currentFolder: null,   // {id,name,description}
      currentKb: null,       // {id,name,description,folder_id,config,doc_*}
      kbTab: 'docs',         // docs | config
      // 文档列表（当前知识库）
      docs: [],
      fileTypeFilter: 'all',
      docSearch: '',
      // 文档列表分页（15 条/页，仿任务中心彩虹页码控件）
      docPage: 1, docPageSize: 15, docJump: '',
      // 知识库配置
      config: { strategy:'auto', search_method:'vector', chunk_size:500, chunk_overlap:50, top_k:50, delimiter:'', parse_method:'auto', parse_model:'', rerank_enabled:false, rerank_model:'', rerank_threshold:0.7, rerank_min:10, min_score:0.5, hybrid_weight:0.5, embed_model:'' },
      rerankDeployed: [],   // reranker 服务已部署的重排模型名（用于下拉标注可用性）
      embedModelDefault: '',  // 系统默认向量模型（来自 /embed-models，标注「系统默认」选项）
      embedModelList: [],     // 可选的向量模型列表 [{value,label,badge}]
      delimiterPresets: [{n:'换行 \\n',v:'\\n'},{n:'空行 \\n\\n',v:'\\n\\n'},{n:'分号 ；',v:'；'},{n:'加号 +',v:'+'},{n:'制表 \\t',v:'\\t'}],
      // 文档预览
      previewId: null, previewSheetIdx: 0, previewContent: '', previewChunks: [], previewTable: null,
      selectedChunkIdx: -1, editingChunkIdx: -1, editingChunkText: '',
      // 工具提示
      docTooltipHtml: '', docTooltipX: 0, docTooltipY: 0, docTooltipShow: false,
      // 上传抽屉
      drawerOpen: false, drawerFiles: [], uploading: false, uploadMsg: '',
      // 上传单批上限（.env UPLOAD_MAX_BATCH → 后端注入 window.UPLOAD_MAX_BATCH，兜底 20）
      uploadMaxBatch: window.UPLOAD_MAX_BATCH || 20,
      uploadAdv: { strategy:'auto', chunk_size:500, chunk_overlap:50, delimiter:'', parse_method:'auto', parse_model:'' },
      uploadAdvOpen: false,
      // 弹窗
      modal: null, modalName: '', modalDesc: '', modalFolderId: '',
      confirming: false,
      // 操作列：删除按钮两击确认（第一击武装成红色「确认删除」，第二击执行）
      confirmDelId: null,
      // 批量按钮两击确认：'delete'=删除选中 | 'reprocess'=全部重处理 | null=未武装
      confirmBatch: null,
    };
  },
  computed: {
    filteredDocs: function() {
      var s = this.docSearch.trim().toLowerCase();
      var ft = this.fileTypeFilter;
      var list = this.docs.filter(function(d) {
        var nameOk = !s || d.filename.toLowerCase().indexOf(s) >= 0;
        var typeOk = ft === 'all' || d.file_type === ft || (ft === 'doc' && (d.file_type === 'doc' || d.file_type === 'docx'));
        return nameOk && typeOk;
      });
      // 按上传时间倒序（最新上传在最上）；无时间的排最后。created_at 为 YYYY-MM-DD HH:MM:SS 字符串可直接比较
      return list.sort(function(a, b) {
        var ta = a.created_at || '', tb = b.created_at || '';
        if (ta === tb) return 0;
        if (ta === '') return 1;
        if (tb === '') return -1;
        return ta < tb ? 1 : -1;
      });
    },
    hasProcessing: function() { return this.docs.some(function(d) { return d.status === 'processing' || d.status === 'pending'; }); },
    // 文档列表分页：对 filteredDocs 按页切片（彩虹页码控件配套）
    pagedDocs: function() {
      var start = (this.docPage - 1) * this.docPageSize;
      return this.filteredDocs.slice(start, start + this.docPageSize);
    },
    docTotalPages: function() {
      return Math.max(1, Math.ceil(this.filteredDocs.length / this.docPageSize));
    },
    allChecked: function() { return this.docs.length > 0 && this.docs.every(function(d) { return d._sel; }); },
    currentKb: function() { return this.kbs.find(function(k) { return k.id === this.kbId; }.bind(this)) || null; },
    canSearch: function() {
      var ok = this.scope === 'folder' ? !!this.folderId : !!this.kbId;
      return ok && this.question.trim().length > 0 && !this.loading;
    },
    scopeLabel: function() {
      if (this.scope === 'folder') {
        var f = this.folders.find(function(x) { return x.id === this.folderId; }.bind(this));
        return (f && f.name) || '文件夹';
      }
      return (this.currentKb && this.currentKb.name) || '知识库';
    },
    folderKbCount: function() {
      var f = this.folders.find(function(x) { return x.id === this.folderId; }.bind(this));
      return (f && f.kb_count) || 0;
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
  mounted: function() { this.loadTree(); },
  watch: {
    // 筛选/搜索/删除后 filteredDocs 变化，当前页超界时钳制到最后一页
    filteredDocs: function() { if (this.docPage > this.docTotalPages) this.docPage = this.docTotalPages; },
  },
  methods: {
    // 滑块填充比例 + 强调色（配合 .config-slider 的 --p / --accent 自定义属性）
    sliderStyle: function(v, min, max, color) {
      var pct = max === min ? 50 : ((v - min) / (max - min)) * 100;
      pct = Math.max(0, Math.min(100, pct));
      return { '--p': pct + '%', '--accent': color || 'var(--primary)' };
    },
    toast: function(msg, type, duration) {
      return; // 右上角 toast 已按用户要求整体关闭，方法保留为空以便未来恢复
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

    /* ── 导航 ── */
    loadTree: async function() {
      try {
        var r = await fetch('/api/v1/kb/tree');
        this.tree = (await r.json()) || { folders: [], root_kbs: [], default_kb_id: '' };
      } catch(e) {}
    },
    backToRoot: async function() {
      clearInterval(this._poll);
      this.view = 'root'; this.currentFolder = null; this.currentKb = null;
      await this.loadTree();
    },
    backToFolder: async function() {
      clearInterval(this._poll);
      var folder = this.currentFolder;
      this.view = 'folder'; this.currentKb = null;
      if (folder && folder.id) { this.currentFolder = folder; this.loadFolderKbs(folder.id); }
      else this.loadTree();
    },
    loadFolderKbs: async function(folderId) {
      try {
        var r = await fetch('/api/v1/kb/folder/' + folderId + '/kbs');
        var d = await r.json();
        this.currentFolder = d.folder || this.currentFolder;
        this.currentFolder._kbs = d.kbs || [];
      } catch(e) { this.loadTree(); }
    },
    enterFolder: async function(folder) {
      clearInterval(this._poll);
      this.currentFolder = folder;
      try {
        var r = await fetch('/api/v1/kb/folder/' + folder.id + '/kbs');
        var d = await r.json();
        this.tree.folders = this.tree.folders.map(function(f) { return f.id === folder.id ? (d.folder ? Object.assign({}, f, d.folder) : f) : f; });
        this.currentFolder = d.folder || folder;
        this.currentFolder._kbs = d.kbs || [];
        this.view = 'folder';
      } catch(e) { this.toast('加载文件夹失败', 'error'); }
    },
    enterKb: async function(kb) {
      this.currentKb = kb;
      this.kbTab = 'docs';
      this.docSearch = ''; this.fileTypeFilter = 'all';
      await this.loadKbDetail();
      await this.loadKbDocs();
      this.view = 'kb';
    },
    loadKbDetail: async function() {
      if (!this.currentKb) return;
      try {
        var r = await fetch('/api/v1/kb/' + this.currentKb.id);
        var d = await r.json();
        if (d && d.id) {
          this.currentKb = d;
          this.config = JSON.parse(JSON.stringify(d.config || this.config));
          if (this.config.parse_method === 'ocr' && !this.config.parse_model) this.config.parse_model = 'rapidocr';  // OCR 默认引擎
          if (typeof this.config.rerank_enabled === 'undefined') this.config.rerank_enabled = false;
          if (typeof this.config.rerank_model === 'undefined') this.config.rerank_model = '';
          if (typeof this.config.rerank_threshold === 'undefined') this.config.rerank_threshold = 0.7;
          if (typeof this.config.rerank_min === 'undefined') this.config.rerank_min = 10;
          if (typeof this.config.min_score === 'undefined') this.config.min_score = 0.5;
          if (typeof this.config.hybrid_weight === 'undefined') this.config.hybrid_weight = 0.5;
          if (typeof this.config.embed_model === 'undefined') this.config.embed_model = '';
        }
        this.loadRerankModels();  // 刷新重排模型可用性标注（不阻塞，失败仅默认项可用）
        this.loadEmbedModels();   // 刷新可选向量模型（标注「系统默认」选项）
      } catch(e) {}
    },
    loadKbDocs: async function() {
      if (!this.currentKb) return;
      try {
        var r = await fetch('/api/v1/kb/' + this.currentKb.id + '/docs');
        var all = (await r.json()) || [];
        var newDocs = all.filter(function(d) { return d.status !== 'pending'; });
        var sm = {}; this.docs.forEach(function(d) { if (d._sel) sm[d.id] = true; });
        newDocs.forEach(function(d) { if (sm[d.id]) d._sel = true; });
        this.docs = newDocs;
      } catch(e) {}
      var self = this; clearInterval(this._poll);
      if (this.hasProcessing) this._poll = setInterval(function() { self.loadKbDocs(); self.loadKbDetail(); }, 3000);
    },
    refreshStats: async function() {
      await this.loadTree();
      await this.loadKbDetail();
    },
    isDefaultKb: function(id) { return !!id && id === this.tree.default_kb_id; },
    strategyLabel: function(s) { return { auto:'自动', recursive:'段落', fixed:'固定分块', row:'按行', delimiter:'分隔符', sliding:'滑动' }[s] || s; },

    /* ── 检索测试（tab 内嵌） ── */
    loadKbs: async function() {
      try {
        this.cancelPendingSearch();  // 重新进入检索 tab，丢弃上一轮在途检索
        var r = await fetch('/api/v1/kb/list');
        var list = await r.json();
        this.kbs = list || [];
        if (this.kbs.length) {
          // 刷新时保留当前选中（若仍存在），否则回退第一个 —— 保证新建知识库立即可见
          var keep = this.kbs.some(function(k) { return k.id === this.kbId; }.bind(this));
          if (!keep) this.kbId = this.kbs[0].id;
          await this.loadConfig();
        }
      } catch(e) { console.error('加载知识库失败', e); }
    },
    loadFolders: async function() {
      // 每次进入检索 tab 都刷新，保证新增文件夹可见（保留已选 folderId）
      await this.loadTree();
      this.folders = (this.tree.folders || []).slice();
      if (this.folders.length && !this.folders.some(function(f) { return f.id === this.folderId; }.bind(this))) {
        this.folderId = this.folders[0].id;
      }
    },
    loadConfig: function() {
      var k = this.currentKb;
      if (!k) return;
      this.kbConfig = k.config || {};
      var t = parseInt(k.config && k.config.top_k, 10);
      this.topK = (t && t > 0 && t <= 50) ? t : 3;
      this.searchMethod = (k.config && k.config.search_method) || 'vector';
    },
    selectKb: function() { this.cancelPendingSearch(); this.results = []; this.searched = false; this.searchErr = ''; this.retrieveInfo = ''; this.loadConfig(); },
    selectFolder: function() { this.cancelPendingSearch(); this.results = []; this.searched = false; this.searchErr = ''; this.retrieveInfo = ''; },
    onScopeChange: async function() {
      this.cancelPendingSearch();
      this.results = []; this.searched = false; this.searchErr = ''; this.retrieveInfo = '';
      if (this.scope === 'folder') await this.loadFolders();
    },
    scopeBtnStyle: function(t) {
      var on = this.scope === t;
      return { background: on ? 'var(--primary)' : 'transparent',
               color: on ? '#fff' : 'var(--text-muted)' };
    },
    /* ── 解析方式 ── */
    parseMethodOptions: function() {
      var I = this.Icons || {};
      return [
        { v:'auto', label:'Auto', icon:I.automation || '', tip:'按文件类型自动选择（文本优先，扫描件自动 OCR）' },
        { v:'ocr',  label:'OCR',  icon:I.fileSearch || I.search || '', tip:'强制识别图片/扫描件（较慢）' },
        { v:'vl',   label:'vLLM', icon:I.model || '', tip:'视觉大模型解析（预留）' },
      ];
    },
    parseMethodLabel: function(v) { return { auto:'Auto', ocr:'OCR', vl:'vLLM', text:'文本' }[v] || ''; },
    parseMethodStyle: function(v) {
      var m = { auto:{ color:'#0e7490', background:'#cffafe' }, ocr:{ color:'var(--primary)', background:'var(--primary-light)' }, vl:{ color:'#6d28d9', background:'#ddd6fe' }, text:{ color:'#475569', background:'#e2e8f0' } }[v] || { color:'#0e7490', background:'#cffafe' };
      return { display:'inline-block', padding:'1px 6px', borderRadius:'8px', fontSize:'10px', fontWeight:'600', color:m.color, background:m.background };
    },
    // 徽标显示「实际解析路径」，与后端 _parse_content 路由一致：
    // OCR 只对 PDF/图片生效；txt/csv/xlsx/docx/md 等有文字层的文件永远走文档解析库（显示「文本」）。
    docParseMethod: function(d) {
      var ext = (d.filename || '').split('.').pop().toLowerCase();
      if (ext === 'pdf') {
        var m = (d.override && d.override.parse_method && d.override.parse_method !== 'auto') ? d.override.parse_method : (this.config.parse_method || 'auto');
        if (m === 'vl') m = 'auto';   // VL 未接入回退 auto（与后端一致）
        return m;
      }
      return ({ jpg:1, jpeg:1, png:1, bmp:1, tiff:1, tif:1 })[ext] ? 'ocr' : 'text';
    },
    docParseOverridden: function(d) { return !!(d.override && d.override.parse_method && d.override.parse_method !== 'auto'); },
    // 操作列图标按钮：样式走 CSS 类 .op-icon-btn（灰底+边框+圆角，hover 变色+缩放）
    opBtnHover: function(el, color) { el.style.color = color; el.style.transform = 'scale(1.1)'; },
    opBtnLeave: function(el) { el.style.color = ''; el.style.transform = ''; },
    // 删除确认态（第一击武装）：红底白字「确认删除」
    opBtnDelStyle: function() {
      return { display:'inline-flex', alignItems:'center', justifyContent:'center', height:'32px', borderRadius:'8px', background:'#ff8a8a', color:'#fff', border:'1px solid #ff8a8a', cursor:'pointer', transition:'all .15s', lineHeight:'1', padding:'0 12px', fontWeight:'600', fontSize:'12px', whiteSpace:'nowrap' };
    },
    // 批量按钮（删除选中/全部重处理）：无填充 + 边框，武装后红底白字
    batchBtnStyle: function(kind) {
      var armed = this.confirmBatch === kind;
      var base = { borderRadius:'7px', fontSize:'12px', padding:'6px 14px', cursor:'pointer', display:'inline-flex', alignItems:'center', gap:'6px', lineHeight:'1', whiteSpace:'nowrap', transition:'all .15s' };
      if (armed) return Object.assign({ background:'#ff8a8a', color:'#fff', border:'1px solid #ff8a8a' }, base);
      return Object.assign({ background:'transparent', color:'#60a5fa', border:'1px solid #60a5fa' }, base);
    },
    batchBtnHover: function(el, kind) {
      if (this.confirmBatch === kind) return;
      el.style.borderColor = kind === 'delete' ? 'var(--danger)' : 'var(--primary)';
      el.style.color = kind === 'delete' ? 'var(--danger)' : 'var(--primary)';
    },
    batchBtnLeave: function(el, kind) {
      // 武装态保持红底白字（Vue :style）；未武装态显式回填浅蓝文字+浅蓝边框。
      // 不能清空成 ''：hover 设置的是内联样式，清空后会回退到 .btn 类深色，且 :style 不会主动回填
      if (this.confirmBatch === kind) return;
      el.style.borderColor = '#60a5fa';
      el.style.color = '#60a5fa';
    },
    selCount: function() { return this.docs.filter(function(d) { return d._sel; }).length; },
    completedCount: function() { return this.docs.filter(function(d) { return d.status === 'completed'; }).length; },
    parseMethodBtnStyle: function(v, cur) {
      var on = this.uploadAdv.parse_method === v;
      return { background: on ? 'var(--primary)' : 'transparent',
               color: on ? '#fff' : 'var(--text-muted)' };
    },
    // 各解析方式释义（随选中动态显示，互相区别）
    parseMethodDesc: function(v) {
      return {
        auto: '按文件类型自动解析：文本文件提取内嵌文字，扫描件/图片自动 OCR，无需手动选择。',
        ocr:  '对 PDF/图片强制 OCR 识别（RapidOCR，CPU 本地）。txt/Word/Excel 等有文字层的文件仍走文档解析库。适合扫描件、截图、拍照件，比自动模式慢。',
        vl:   '使用视觉大模型解析图片（预留，尚未接入）。当前会回退自动解析，处理时记录警告。',
      }[v] || '';
    },
    // 各解析方式可选的模型（ocr→RapidOCR 现有；vl→暂无模型，预留下拉结构）
    parseModelOptions: function(method) {
      if (method === 'ocr') return [{ v:'rapidocr', label:'RapidOCR', badge:'现有' }];
      if (method === 'vl') return [];   // VL 模型尚未接入，下拉为空
      return [];
    },
    // 重排模型选项：就是当前实际部署的模型列表（来自 /rerank/models），部署啥显示啥
    rerankModelOptions: function() {
      var d = this.rerankDeployed || [];
      var labels = {
        'bge-reranker-base': 'BGE Reranker Base',
        'bge-reranker-large': 'BGE Reranker Large',
        'bge-reranker-v2-m3': 'BGE Reranker V2 M3',
      };
      var opts = [];
      for (var i = 0; i < d.length; i++) {
        opts.push({ v: d[i], label: labels[d[i]] || d[i], badge: d[i] === 'bge-reranker-base' ? '默认' : '' });
      }
      return opts;
    },
    // 拉取 reranker 服务已部署模型（下拉只显示这些）；失败留空数组
    loadRerankModels: async function() {
      try {
        var r = await fetch('/api/v1/kb/rerank/models');
        if (!r.ok) { this.rerankDeployed = []; return; }
        var j = await r.json();
        this.rerankDeployed = (j && j.deployed) || [];
        // 当前选中值为空/已不在部署列表 → 自动落到第一个已部署模型，保证下拉有选中态
        if (this.rerankDeployed.length) {
          var cur = this.config.rerank_model || '';
          if (this.rerankDeployed.indexOf(cur) < 0) this.config.rerank_model = this.rerankDeployed[0];
        }
      } catch(e) { this.rerankDeployed = []; }
    },
    // 拉取可选向量模型列表 + 系统默认模型（配置页「向量模型」下拉用）
    loadEmbedModels: async function() {
      try {
        var r = await fetch('/api/v1/kb/embed-models');
        if (!r.ok) return;
        var j = await r.json();
        this.embedModelList = (j && j.models) || [];
        this.embedModelDefault = (j && j.default) || '';
      } catch(e) {}
    },
    // 向量模型下拉选项：首位「系统默认（默认模型）」+ 各可选模型（带特征标注）
    embedModelOptions: function() {
      var d = this.embedModelDefault || '';
      var dLabel = '系统默认';
      (this.embedModelList || []).forEach(function(m) {
        if (m.value === d) dLabel += '（' + (m.label || m.value) + '）';
      });
      var opts = [{ v:'', label:dLabel, badge:'' }];
      (this.embedModelList || []).forEach(function(m) {
        opts.push({ v:m.value, label:m.label, badge:m.badge || '' });
      });
      return opts;
    },
    // 切换解析方式时重置模型为该方法默认（auto→''，ocr→rapidocr，vl→''）
    parseMethodDefault: function(v) { return v === 'ocr' ? 'rapidocr' : ''; },
    setParseMethod: function(v, target) { target.parse_method = v; target.parse_model = this.parseMethodDefault(v); },
    clearDrawerFiles: function() { this.drawerFiles = []; },
    onTopKChange: function() { this.cancelPendingSearch(); this.results = []; this.searchErr = ''; this.retrieveInfo = ''; },
    onSearchMethodChange: function() { this.cancelPendingSearch(); this.results = []; this.searchErr = ''; this.retrieveInfo = ''; },
    // 竞态守卫：切换范围/参数后，把在途检索标记为过期，其响应到达时丢弃，避免覆盖新结果
    cancelPendingSearch: function() { this._searchSeq = (this._searchSeq || 0) + 1; },
    doSearch: async function() {
      if (!this.canSearch) return;
      var seq = (this._searchSeq = (this._searchSeq || 0) + 1);
      this.loading = true; this.searched = false; this.results = []; this.searchErr = '';
      var url = this.scope === 'folder'
        ? '/api/v1/kb/folder/' + this.folderId + '/test-retrieve'
        : '/api/v1/kb/' + this.kbId + '/test-retrieve';
      try {
        var r = await fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question: this.question.trim(), top_k: this.topK, search_method: this.searchMethod }),
        });
        if (seq !== this._searchSeq) return; // 期间已切换范围/参数，丢弃过期响应
        if (!r.ok) { var j = await r.json().catch(function(){return {};}); throw new Error((j && j.detail) || ('HTTP ' + r.status)); }
        this.results = await r.json();
        // 后端异常返回一条 {error} 项：转入错误条，不渲染成结果卡片
        var _err = this.results.find(function(x){ return !!x.error; });
        if (_err) { this.searchErr = _err.error || '检索失败'; this.results = []; }
        // 后端可能返回一条 source=info 的说明项（重排模式提示），单独展示为顶部提示，不进结果卡片
        this.retrieveInfo = '';
        var _info = this.results.find(function(x){ return x.source === 'info'; });
        if (_info) { this.retrieveInfo = _info.text || ''; this.results = this.results.filter(function(x){ return x.source !== 'info'; }); }
      } catch(e) {
        if (seq !== this._searchSeq) return;
        this.searchErr = e.message || String(e);
      }
      this.searched = true;
      this.loading = false;
    },
    switchTab: function(tab) {
      this.pageTab = tab;
      this.drawerOpen = false; this.modal = null;
      if (tab === 'retrieve') this.loadKbs();   // 每次进入都刷新，新增知识库立即可见（文件夹已是此策略）
      if (tab === 'retrieve') this.loadFolders();
      if (tab === 'kb') clearInterval(this._poll);
    },
    tabStyle: function(tab) {
      var on = this.pageTab === tab;
      return { padding:'7px 18px', borderRadius:'9px 9px 0 0', fontSize:'13px', cursor:'pointer',
               fontWeight:on?'700':'400', background:on?'var(--surface)':'transparent',
               color:on?'var(--primary)':'var(--text-muted)', border:'none',
               borderBottom:on?'2px solid var(--primary)':'2px solid transparent',
               display:'inline-flex', alignItems:'center', gap:'7px', lineHeight:'1' };
    },
    sourceLabel: function(s) { return { exact:'精确匹配', vector:'向量检索', hybrid:'混合检索', bm25:'BM25 关键词', rerank:'Rerank 重排' }[s] || s || ''; },
    sourceColor: function(s) { return { exact:'#10b981', vector:'#3b82f6', hybrid:'#22c55e', bm25:'#8b5cf6', rerank:'#f59e0b' }[s] || '#94a3b8'; },
    fmtScore: function(s) { return (Math.round((s || 0) * 1000) / 10).toFixed(1) + '%'; },
    // 命中词高亮：按空格拆分问题逐词高亮，先转义 HTML 再包裹 <mark>，避免文档内容注入
    highlight: function(text) {
      var q = (this.question || '').trim();
      if (!q || !text) return text || '';
      var escHtml = function(s){ return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); };
      var terms = q.split(/\s+/).filter(Boolean);
      if (!terms.length) return escHtml(text);
      var escRe = function(s){ return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); };
      var re = new RegExp('(' + terms.map(escRe).join('|') + ')', 'gi');
      var out = '', last = 0, m;
      while ((m = re.exec(text)) !== null) {
        if (m.index > last) out += escHtml(text.slice(last, m.index));
        out += '<mark style="background:#fde047;color:#854d0e;border-radius:3px;padding:0 2px">' + escHtml(m[0]) + '</mark>';
        last = re.lastIndex;
        if (m[0].length === 0) re.lastIndex++; // 防空匹配死循环
      }
      if (last < text.length) out += escHtml(text.slice(last));
      return out;
    },

    /* ── 弹窗：新建分组 / 新建知识库 ── */
    openFolderModal: function() { this.modal = 'folder'; this.modalName = ''; this.modalDesc = ''; },
    openKbModal: function(folderId) {
      this.modal = 'kb'; this.modalName = ''; this.modalDesc = ''; this.modalFolderId = folderId || (this.view === 'folder' && this.currentFolder ? this.currentFolder.id : null);
    },
    closeModal: function() { this.modal = null; this.modalName = ''; this.modalDesc = ''; },
    createFolder: async function() {
      if (!this.modalName.trim()) { this.toast('请输入文件夹名称', 'warning'); return; }
      try {
        var r = await fetch('/api/v1/kb/folder', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ name: this.modalName.trim(), description: this.modalDesc }) });
        var j = await r.json();
        if (!r.ok) { this.toast(j.detail || '创建失败', 'error'); return; }
        this.toast('已创建分组「' + j.name + '」', 'success');
        this.closeModal(); await this.loadTree();
      } catch(e) { this.toast('创建失败', 'error'); }
    },
    createKb: async function() {
      if (!this.modalName.trim()) { this.toast('请输入知识库名称', 'warning'); return; }
      try {
        var r = await fetch('/api/v1/kb', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({ name: this.modalName.trim(), description: this.modalDesc, folder_id: this.modalFolderId || null }) });
        var j = await r.json();
        if (!r.ok) { this.toast(j.detail || '创建失败', 'error'); return; }
        this.toast('已创建知识库「' + j.name + '」', 'success');
        this.closeModal();
        if (this.view === 'folder' && this.currentFolder) await this.enterFolder(this.currentFolder);
        else await this.loadTree();
      } catch(e) { this.toast('创建失败', 'error'); }
    },

    /* ── 删除分组 / 知识库 ── */
    deleteFolder: async function(folder) {
      var ok = await window.showConfirm('删除分组「' + folder.name + '」？\n其下知识库将回归根目录，文档数据不会删除。', '删除分组');
      if (!ok) return;
      try {
        var r = await fetch('/api/v1/kb/folder/' + folder.id, { method: 'DELETE' });
        if (!r.ok) { this.toast('删除失败', 'error'); return; }
        this.toast('已删除分组', 'success');
        if (this.view === 'folder' && this.currentFolder && this.currentFolder.id === folder.id) { this.backToRoot(); }
        else await this.loadTree();
      } catch(e) { this.toast('删除失败', 'error'); }
    },
    deleteKb: async function(kb) {
      // 二次强确认：级联删文档 + 向量
      var name = kb.name || '该知识库';
      var ok1 = await window.showConfirm('删除知识库「' + name + '」？\n将级联删除其中全部文档（原始文件 + 向量），此操作不可撤销！', '继续');
      if (!ok1) return;
      var ok2 = await window.showConfirm('⚠️ 再次确认：确定删除「' + name + '」及其全部文档与向量？', '确认删除');
      if (!ok2) return;
      try {
        var r = await fetch('/api/v1/kb/' + kb.id, { method: 'DELETE' });
        var j = await r.json();
        if (!r.ok) { this.toast(j.detail || '删除失败', 'error'); return; }
        this.toast('已删除知识库，级联清理 ' + (j.docs_deleted || 0) + ' 个文档', 'success');
        if (this.view === 'kb' && this.currentKb && this.currentKb.id === kb.id) { this.backToRoot(); }
        else if (this.view === 'folder' && this.currentFolder) await this.enterFolder(this.currentFolder);
        else await this.loadTree();
      } catch(e) { this.toast('删除失败', 'error'); }
    },

    /* ── 上传抽屉 ── */
    openDrawer: function() {
      // 分块/解析参数初值 = 当前知识库的上传模板（this.config 由 loadKbDetail 填充）。
      // 切到 A 库预填 A 的模板（如 800/100），切 B 库预填 B 的模板（如 300/30）；
      // 用户可手动改滑块，仅影响本次上传（override），不修改知识库模板。
      var cfg = this.config || {};
      var kbPm = cfg.parse_method || 'auto';
      var kbModel = cfg.parse_model || '';
      if (kbPm === 'ocr' && !kbModel) kbModel = 'rapidocr';   // OCR 默认引擎
      this.drawerOpen = true; this.drawerFiles = []; this.uploadMsg = '';
      this.uploadAdv = { strategy: cfg.strategy || 'auto', chunk_size: cfg.chunk_size || 500, chunk_overlap: cfg.chunk_overlap || 50, delimiter: cfg.delimiter || '', parse_method: kbPm, parse_model: kbModel };
      this.uploadAdvOpen = false;
    },
    closeDrawer: function() { if (this.uploading) return; this.drawerOpen = false; this.drawerFiles = []; },
    pickFiles: function() {
      var i = document.createElement('input'); i.type = 'file'; i.multiple = true; i.accept = '.pdf,.docx,.doc,.txt,.md,.html,.csv,.xlsx,.xls,.jpg,.jpeg,.png,.bmp,.tiff,.tif';
      var self = this;
      i.onchange = function(e) { var files = Array.prototype.slice.call(e.target.files || []); if (files.length) self.addFiles(files); };
      i.click();
    },
    addFiles: function(files) { this._enqueueFiles(files, false); },
    addFolderFiles: function(files) { this._enqueueFiles(files, true); },
    _enqueueFiles: function(files, folderMode) {
      var maxSize = 20 * 1024 * 1024, maxBatch = this.uploadMaxBatch, rejected = [];
      var keep = [];
      for (var j = 0; j < files.length; j++) {
        var f = files[j];
        // 每个文件独立判断：带 webkitRelativePath（文件夹内文件，如 "子目录/a.pdf"）则保留
        // 相对路径（避免子目录同名冲突 + 文档列表/检索来源可看出目录结构），否则用原文件名。
        // folderMode 仅决定忽略提示文案（两种模式上限统一用 uploadMaxBatch）。
        var name = f.webkitRelativePath ? f.webkitRelativePath : f.name;
        var ext = name.split('.').pop().toLowerCase();
        if (f.size > maxSize || UPLOAD_EXTS.indexOf(ext) === -1) rejected.push(name);
        else keep.push({ name: name, file: f, size: f.size });
      }
      if (rejected.length) this.toast('以下文件不符合要求：' + rejected.join('、'), 'warning', 5000);
      // 去重（同名已在列表）
      var names = {}; this.drawerFiles.forEach(function(x) { names[x.name] = true; });
      keep = keep.filter(function(x) { if (names[x.name]) { rejected.push(x.name); return false; } names[x.name] = true; return true; });
      this.drawerFiles = this.drawerFiles.concat(keep.slice(0, maxBatch - this.drawerFiles.length));
      if (rejected.length) this.toast('已忽略 ' + rejected.length + ' 个文件（格式/大小/重名' + (folderMode ? '/超上限' : '') + '）', 'warning', 4000);
      this.uploadMsg = '';
    },
    removeDrawerFile: function(idx) { this.drawerFiles.splice(idx, 1); },
    // 统一拖拽：拖文件或文件夹到任意格子都能识别（webkitRelativePath 判定文件夹）
    onDrop: function(e) {
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      var files = Array.prototype.slice.call(e.dataTransfer.files);
      var hasFolder = files.some(function(f) { return !!f.webkitRelativePath; });
      this._enqueueFiles(files, hasFolder);
    },
    pickFolder: function() {
      var i = document.createElement('input'); i.type = 'file'; i.multiple = true; i.webkitdirectory = true;
      var self = this;
      i.onchange = function(e) { var files = Array.prototype.slice.call(e.target.files || []); if (files.length) self.addFolderFiles(files); };
      i.click();
    },
    doUpload: async function() {
      if (!this.drawerFiles.length || this.uploading) return;
      this.uploading = true; this.uploadMsg = '';
      try {
        var fd = new FormData();
        // 第 3 参设置 multipart 文件名 → 后端 file.filename = name（文件夹模式为相对路径）
        for (var i = 0; i < this.drawerFiles.length; i++) fd.append('files', this.drawerFiles[i].file, this.drawerFiles[i].name);
        // override 整包 JSON：仅当本次上传值与知识库模板不同才写（用户手动改才固化到本文件）。
        // 未修改时跟随模板 → 日后模板变更 + 存量重处理可联动，不残留旧模板值到 override。
        var cfg = this.config || {};
        var tpl = {
          strategy: cfg.strategy || 'auto',
          chunk_size: cfg.chunk_size || 500,
          chunk_overlap: cfg.chunk_overlap || 50,
          delimiter: cfg.delimiter || '',
          parse_method: cfg.parse_method || 'auto',
          parse_model: cfg.parse_model || ''
        };
        var override = {};
        if (this.uploadAdv.strategy && this.uploadAdv.strategy !== tpl.strategy) override.strategy = this.uploadAdv.strategy;
        if (this.uploadAdv.chunk_size !== tpl.chunk_size) override.chunk_size = this.uploadAdv.chunk_size;
        if (this.uploadAdv.chunk_overlap !== tpl.chunk_overlap) override.chunk_overlap = this.uploadAdv.chunk_overlap;
        if ((this.uploadAdv.delimiter || '') !== tpl.delimiter) override.delimiter = this.uploadAdv.delimiter || '';
        if (this.uploadAdv.parse_method && this.uploadAdv.parse_method !== tpl.parse_method) {
          override.parse_method = this.uploadAdv.parse_method;
          if (this.uploadAdv.parse_model) override.parse_model = this.uploadAdv.parse_model;
        } else if (this.uploadAdv.parse_model && this.uploadAdv.parse_model !== tpl.parse_model) {
          override.parse_model = this.uploadAdv.parse_model;
        }
        if (Object.keys(override).length) fd.append('override', JSON.stringify(override));
        var r = await fetch('/api/v1/kb/' + this.currentKb.id + '/upload', { method: 'POST', body: fd });
        var j = await r.json();
        var okN = 0, errList = [];
        for (var k = 0; k < (j.results || []).length; k++) {
          var res = j.results[k];
          if (res.id && res.status === 'pending') {
            try { await fetch('/api/v1/docs/' + res.id + '/process', { method: 'POST' }); okN++; }
            catch(e2) { errList.push(res.filename); }
          } else { errList.push((res.filename || '') + (res.error ? '：' + res.error : '')); }
        }
        this.drawerOpen = false; this.drawerFiles = [];
        this.loadKbDocs(); this.refreshStats();
        if (errList.length) this.toast('部分失败：' + errList.join('、'), 'warning', 5000);
        else this.toast('已上传并入库 ' + okN + ' 个文档', 'success');
      } catch(e) { this.uploadMsg = '上传失败：' + (e.message || e); }
      this.uploading = false;
    },

    /* ── 知识库配置 ── */
    saveConfig: async function() {
      if (!this.currentKb) return;
      var d = this.docs.filter(function(x) { return x.status === 'completed'; });
      // 保存前确认：取消=不写库；保存=写库；保存并全部重处理=写库+重处理存量文档
      var choice = await window.showConfirm3(
        '确认保存当前配置？分块模板仅对后续上传文档生效，存量文档不会自动重新分块。\n是否顺带对全部已完成文档重新分块？',
        '保存', d.length ? '保存并全部重处理' : null);
      if (choice === 'cancel') return;
      try {
        var r = await fetch('/api/v1/kb/' + this.currentKb.id + '/config', { method:'PUT', headers:{'Content-Type':'application/json'}, body: JSON.stringify(this.config) });
        if (!r.ok) { this.toast('保存失败', 'error'); return; }
        await this.loadKbDetail();
        if (choice === 'secondary' && d.length) this._doReprocessAll(d);
      } catch(e) { this.toast('保存失败', 'error'); }
    },
    reprocessAll: async function() {
      var d = this.docs.filter(function(x) { return x.status === 'completed'; });
      if (!d.length) { this.toast('当前没有已完成文档', 'warning'); return; }
      if (!this._armBatch('reprocess')) return;
      this._doReprocessAll(d);
    },
    _doReprocessAll: async function(d) {
      for (var i = 0; i < d.length; i++) { try { await fetch('/api/v1/docs/' + d[i].id + '/reprocess', { method: 'POST' }); } catch(e) {} }
      this.loadKbDocs(); this.toast('已开始', 'success');
    },
    reprocessFailed: async function() {
      var d = this.docs.filter(function(x) { return x.status === 'failed'; });
      if (!d.length) { this.toast('当前没有失败文档', 'warning'); return; }
      var ok = await window.showConfirm('将重试全部 ' + d.length + ' 个失败文档，继续？', '重试失败');
      if (!ok) return;
      for (var i = 0; i < d.length; i++) { try { await fetch('/api/v1/docs/' + d[i].id + '/reprocess', { method: 'POST' }); } catch(e) {} }
      var self = this;
      setTimeout(function() { self.loadKbDocs(); }, 1500);
      this.toast('已提交 ' + d.length + ' 个重试', 'success');
    },
    reprocess: async function(id) {
      var ok = await window.showConfirm('重新处理该文档？', '重新处理');
      if (!ok) return;
      try { await fetch('/api/v1/docs/' + id + '/reprocess', { method: 'POST' }); this.loadKbDocs(); this.toast('已开始重新处理', 'success'); } catch(e) {}
    },
    deleteDoc: async function(id) {
      // 两击确认：第一击武装成红色「确认删除」，第二击才真正删除
      if (this.confirmDelId !== id) {
        var self = this;
        this.confirmDelId = id;
        // 5 秒内未二次点击则自动解除武装
        if (this._delTimer) clearTimeout(this._delTimer);
        this._delTimer = setTimeout(function() { self.confirmDelId = null; }, 5000);
        return;
      }
      this.confirmDelId = null;
      if (this._delTimer) { clearTimeout(this._delTimer); this._delTimer = null; }
      try {
        await fetch('/api/v1/docs/' + id, { method: 'DELETE' });
        if (this.previewId === id) { this.previewId = null; this.view = 'kb'; }
        this.loadKbDocs(); this.refreshStats();
      } catch(e) {}
    },
    // 批量按钮统一的两击确认：返回 true 表示本次应执行，false 表示已武装待二次点击
    _armBatch: function(kind) {
      if (this.confirmBatch === kind) { this.confirmBatch = null; if (this._batchTimer) { clearTimeout(this._batchTimer); this._batchTimer = null; } return true; }
      var self = this;
      this.confirmBatch = kind;
      if (this._batchTimer) clearTimeout(this._batchTimer);
      this._batchTimer = setTimeout(function() { self.confirmBatch = null; self._batchTimer = null; }, 5000);
      return false;
    },
    deleteSelected: async function() {
      var sel = this.docs.filter(function(d) { return d._sel; });
      if (!sel.length) return;
      if (!this._armBatch('delete')) return;
      try {
        await fetch('/api/v1/docs/batch-delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: sel.map(function(d) { return d.id; }) }) });
        this.loadKbDocs(); this.refreshStats();
      } catch(e) {}
    },

    // 跳转到指定页（钳制到 [1, totalPages]），仿任务中心「跳至」输入框
    goDocPage: function() {
      var p = parseInt(this.docJump, 10);
      if (isNaN(p)) return;
      this.docPage = Math.min(this.docTotalPages, Math.max(1, p));
      this.docJump = '';
    },

    /* ── 文档预览 ── */
    preview: async function(id) {
      this.previewId = id; this.view = 'preview'; this.previewSheetIdx = 0; this.previewTable = null;
      var self = this;
      var doc = this.docs.find(function(x) { return x.id === id; });
      var isTable = doc && ['xlsx','xls','csv'].indexOf(doc.file_type) >= 0;
      // 三个请求并行，避免 content/chunks/table 串行等待
      try { await Promise.all([
        fetch('/api/v1/docs/' + id + '/content').then(function(r) { return r.json(); }).then(function(j) { self.previewContent = j.content || ''; }),
        fetch('/api/v1/docs/' + id + '/chunks').then(function(r) { return r.json(); }).then(function(j) { self.previewChunks = j; }),
        isTable ? fetch('/api/v1/docs/' + id + '/table').then(function(r) { if (r.ok) return r.json(); return null; }).then(function(j) { if (j) self.previewTable = j; }) : Promise.resolve(),
      ]); } catch(e) {}
    },
    backFromPreview: function() { this.view = 'kb'; this.previewId = null; },
    selectChunk: function(idx) {
      this.selectedChunkIdx = idx;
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
      if (!this.editingChunkText.trim()) return;
      try {
        var r = await fetch('/api/v1/docs/' + this.previewId + '/chunks/' + idx, {
          method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: this.editingChunkText })
        });
        if (r.ok) {
          this.toast('分块已更新', 'success');
          var chunks = JSON.parse(JSON.stringify(this.previewChunks));
          chunks[idx].full = this.editingChunkText;
          chunks[idx].text = this.editingChunkText.length > 200 ? this.editingChunkText.substring(0, 200) + '...' : this.editingChunkText;
          chunks[idx].char_count = this.editingChunkText.length;
          this.previewChunks = chunks;
        } else { this.toast('保存失败', 'error'); }
      } catch(e) { this.toast('保存失败', 'error'); }
      this.editingChunkIdx = -1; this.editingChunkText = '';
    },

    /* ── 展示辅助 ── */
    fmtSize: function(b) { return b < 1024 ? b + 'B' : b < 1048576 ? (b / 1024).toFixed(1) + 'KB' : (b / 1048576).toFixed(1) + 'MB'; },
    fmtMs: function(ms) { if (ms < 1) return '<1ms'; if (ms < 1000) return ms.toFixed(1) + 'ms'; if (ms < 60000) return (ms / 1000).toFixed(1) + 's'; return (ms / 60000).toFixed(1) + 'm'; },
    docTime: function(stages) { var done = (stages || []).find(function(s) { return s.stage === 'done'; }); return done && done.elapsed_ms !== undefined ? this.fmtMs(done.elapsed_ms) : '—'; },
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
    typeColor: function(t) { return ({ pdf: '#fecaca', docx: '#bfdbfe', doc: '#bfdbfe', txt: '#e5e7eb', md: '#ddd6fe', html: '#fde68a', csv: '#a7f3d0', xlsx: '#bbf7d0', jpg: '#f5d0fe', jpeg: '#f5d0fe', png: '#f5d0fe', bmp: '#f5d0fe', tiff: '#f5d0fe', tif: '#f5d0fe' })[t] || '#e2e8f0'; },
    typeColorText: function(t) { return ({ pdf: '#b91c1c', docx: '#1d4ed8', doc: '#1d4ed8', txt: '#4b5563', md: '#6d28d9', html: '#b45309', csv: '#047857', xlsx: '#15803d', jpg: '#a21caf', jpeg: '#a21caf', png: '#a21caf', bmp: '#a21caf', tiff: '#a21caf', tif: '#a21caf' })[t] || '#475569'; },
    toggleAll: function(e) { var v = e.target.checked; this.docs.forEach(function(d) { d._sel = v; }); },
    showDocTooltip: function(e, stages, status, err) { var h = this.stageTooltip(stages, status, err); if (!h) { this.docTooltipShow = false; return; } this.docTooltipHtml = h; this.docTooltipX = e.clientX; this.docTooltipY = e.clientY; this.docTooltipShow = true; },
    hideDocTooltip: function() { this.docTooltipShow = false; },
  },
  template: `<div style="flex:1;display:flex;flex-direction:column;min-height:0;overflow:hidden;background:var(--bg)">
    <!-- 页面级 Tab：知识库管理 | 检索测试 -->
    <div style="display:flex;align-items:flex-end;gap:4px;padding:6px 24px 0;background:linear-gradient(135deg,#f0f4ff,var(--surface));border-bottom:1px solid var(--border);flex-shrink:0">
      <button class="kb-tab-btn" @click="switchTab('kb')" :style="tabStyle('kb')">
        <span v-html="Icons.rag"></span><span class="kb-tab-label">知识库管理</span>
      </button>
      <button class="kb-tab-btn" @click="switchTab('retrieve')" :style="tabStyle('retrieve')">
        <span v-html="Icons.crosshair"></span><span class="kb-tab-label">检索测试</span>
      </button>
    </div>
    <!-- 顶部条（知识库管理 tab） -->
    <div v-if="pageTab==='kb'" style="display:flex;align-items:center;justify-content:space-between;padding:10px 24px;border-bottom:1px solid var(--border);background:linear-gradient(135deg,#f0f4ff,var(--surface));flex-shrink:0">
      <div class="kb-breadcrumb" style="display:flex;align-items:center;gap:8px;font-size:13px;min-width:0;flex:1">
        <span v-if="view!=='root'" @click="backToRoot" style="cursor:pointer;color:var(--text-muted);display:inline-flex;align-items:center;gap:4px;transition:color .12s;white-space:nowrap" @mouseenter="e=>e.target.style.color='var(--primary)'" @mouseleave="e=>e.target.style.color=''">
          <span class="kb-crumb-ic" v-html="Icons.doc" style="color:var(--primary)"></span><span>知识库</span>
        </span>
        <span v-if="view!=='root'" style="color:var(--text-muted);opacity:.5">/</span>
        <span v-if="view==='folder'" style="display:inline-flex;align-items:center;gap:6px;font-weight:600;color:var(--text);white-space:nowrap">
          <span class="kb-crumb-ic" v-html="Icons.folder" style="color:#f59e0b"></span><span>{{ currentFolder?.name }}</span>
        </span>
        <span v-if="view==='kb'" style="display:inline-flex;align-items:center;gap:6px;min-width:0">
          <span v-if="currentKb?.folder_id" @click="backToFolder" style="cursor:pointer;color:var(--text-muted);display:inline-flex;align-items:center;gap:4px;white-space:nowrap;transition:color .12s" @mouseenter="e=>e.target.style.color='var(--primary)'" @mouseleave="e=>e.target.style.color=''">
            <span class="kb-crumb-ic" v-html="Icons.folder" style="color:#f59e0b"></span><span>{{ currentFolder?.name }}</span>
          </span>
          <span v-if="currentKb?.folder_id" style="color:var(--text-muted);opacity:.5">/</span>
          <span style="display:inline-flex;align-items:center;gap:6px;min-width:0;overflow:hidden">
            <span class="kb-crumb-ic" v-html="Icons.doc" style="color:var(--primary)"></span><span style="font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0">{{ currentKb?.name }}</span>
          </span>
          <span v-if="isDefaultKb(currentKb?.id)" class="kb-badge">默认</span>
        </span>
        <span v-if="view==='root'" style="font-weight:600;color:var(--text);display:inline-flex;align-items:center;gap:6px">
          <span class="kb-crumb-ic" v-html="Icons.doc" style="color:var(--primary)"></span><span>知识库</span>
          <span style="font-weight:400;font-size:11px;color:var(--text-muted)">（文件夹 {{ tree.folders.length }} · 知识库 {{ tree.root_kbs.length }}）</span>
        </span>
      </div>
      <!-- 根/文件夹视图工具栏 -->
      <div v-if="view==='root'||view==='folder'" style="display:flex;gap:8px;flex-shrink:0">
        <button @click="openFolderModal" style="display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:8px;font-size:12.5px;font-weight:500;cursor:pointer;background:var(--surface);color:var(--text);border:1px solid var(--border);transition:all .15s" @mouseenter="e=>e.currentTarget.style.borderColor='var(--primary)'" @mouseleave="e=>e.currentTarget.style.borderColor='var(--border)'"><span v-html="Icons.folderPlus" style="width:14px;height:14px;color:#f59e0b"></span> 新建分组文件夹</button>
        <button @click="openKbModal(null)" style="display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:8px;font-size:12.5px;font-weight:600;cursor:pointer;background:var(--primary);color:#fff;border:none;transition:all .15s"><span v-html="Icons.plus" style="width:14px;height:14px"></span> 新建知识库</button>
      </div>
      <!-- KB 详情工具栏 -->
      <div v-if="view==='kb'" style="display:flex;gap:8px;flex-shrink:0">
        <div style="display:flex;gap:0;background:var(--surface);border:1px solid var(--border);border-radius:9px;padding:3px">
          <button @click="kbTab='docs'" :style="{padding:'5px 16px',borderRadius:'7px',fontSize:'12.5px',cursor:'pointer',fontWeight:kbTab==='docs'?'600':'400',background:kbTab==='docs'?'#ec4899':'transparent',color:kbTab==='docs'?'#fff':'var(--text-secondary)',border:'none',transition:'all .15s'}">文档列表</button>
          <button @click="kbTab='config'" :style="{padding:'5px 16px',borderRadius:'7px',fontSize:'12.5px',cursor:'pointer',fontWeight:kbTab==='config'?'600':'400',background:kbTab==='config'?'#ec4899':'transparent',color:kbTab==='config'?'#fff':'var(--text-secondary)',border:'none',transition:'all .15s'}">参数配置</button>
        </div>
        <button @click="openDrawer" style="display:inline-flex;align-items:center;gap:6px;padding:7px 14px;border-radius:8px;font-size:12.5px;font-weight:600;cursor:pointer;background:var(--primary);color:#fff;border:none;transition:all .15s"><span v-html="Icons.upload" style="width:14px;height:14px"></span> 上传文档</button>
      </div>
    </div>

    <!-- 主体：知识库管理（仿任务中心：锁定视口高度不滚动，各视图内部滚动） -->
    <div v-if="pageTab==='kb'" style="flex:1;min-height:0;overflow:hidden;padding:24px 28px;background:var(--surface);display:flex;flex-direction:column">

      <!-- ═══ 根目录：卡片网格 ═══ -->
      <div v-if="view==='root'" style="flex:1;min-height:0;overflow-y:auto">
        <div v-if="!tree.folders.length && !tree.root_kbs.length" style="text-align:center;padding:80px 20px">
          <span v-html="Icons.doc" style="color:var(--text-muted);opacity:.2;display:block;margin:0 auto 16px;width:48px;height:48px"></span>
          <div style="font-size:14px;color:var(--text-muted);font-weight:500">暂无知识库</div>
          <div style="font-size:12px;color:var(--text-dim);margin-top:4px">点击右上角「新建分组文件夹」或「新建知识库」开始</div>
        </div>
        <div v-else class="kb-grid">
          <!-- 分组文件夹卡片 -->
          <div v-for="f in tree.folders" :key="'f'+f.id" class="kb-card" style="cursor:pointer;border-top:3px solid #f59e0b" @click="enterFolder(f)" @mouseenter="e=>e.currentTarget.style.transform='translateY(-3px)'" @mouseleave="e=>e.currentTarget.style.transform=''">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px">
              <span v-html="Icons.folderOpen" style="color:#f59e0b;width:30px;height:30px"></span>
              <span class="kb-del" style="display:flex;gap:2px">
                <button @click.stop="deleteFolder(f)" title="删除分组" style="border:none;background:transparent;cursor:pointer;color:var(--text-muted);padding:4px;border-radius:6px;display:inline-flex" @mouseenter="e=>e.currentTarget.style.color='#ef4444'" @mouseleave="e=>e.currentTarget.style.color=''"><span v-html="Icons.trash" style="width:15px;height:15px"></span></button>
              </span>
            </div>
            <div style="font-size:14px;font-weight:600;color:var(--text);margin-bottom:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ f.name }}</div>
            <div style="font-size:11.5px;color:var(--text-muted);line-height:1.5;height:34px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;margin-bottom:10px">{{ f.description || '未填写描述' }}</div>
            <div style="display:flex;align-items:center;gap:6px;font-size:11px;color:var(--text-muted)"><span v-html="Icons.doc" style="width:13px;height:13px"></span> {{ f.kb_count }} 个知识库</div>
          </div>
          <!-- 根级知识库卡片 -->
          <div v-for="k in tree.root_kbs" :key="'k'+k.id" class="kb-card" style="cursor:pointer;border-top:3px solid var(--primary)" @click="enterKb(k)" @mouseenter="e=>e.currentTarget.style.transform='translateY(-3px)'" @mouseleave="e=>e.currentTarget.style.transform=''">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px">
              <span style="display:inline-flex;align-items:center;gap:8px"><span v-html="Icons.doc" style="color:var(--primary);width:30px;height:30px"></span>
                <span v-if="isDefaultKb(k.id)" class="kb-badge" style="background:#e0e7ff;color:#3730a3;border:1px solid #c7d2fe">默认</span>
              </span>
              <span class="kb-del" style="display:flex;gap:2px">
                <button @click.stop="deleteKb(k)" title="删除知识库（级联）" style="border:none;background:transparent;cursor:pointer;color:var(--text-muted);padding:4px;border-radius:6px;display:inline-flex" @mouseenter="e=>e.currentTarget.style.color='#ef4444'" @mouseleave="e=>e.currentTarget.style.color=''"><span v-html="Icons.trash" style="width:15px;height:15px"></span></button>
              </span>
            </div>
            <div style="font-size:14px;font-weight:600;color:var(--text);margin-bottom:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ k.name }}</div>
            <div style="font-size:11.5px;color:var(--text-muted);line-height:1.5;height:34px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;margin-bottom:10px">{{ k.description || '未填写描述' }}</div>
            <div style="display:flex;align-items:center;gap:8px;font-size:11px;flex-wrap:wrap">
              <span style="color:var(--text-muted);display:inline-flex;align-items:center;gap:3px"><span class="doc-ico" v-html="Icons.file"></span> {{ k.doc_total }} 篇</span>
              <span style="color:#10b981">● {{ k.doc_ready }} 就绪</span>
              <span v-if="k.doc_failed>0" style="color:#ef4444">● {{ k.doc_failed }} 失败</span>
              <span v-if="k.doc_total===0" style="color:var(--text-dim)">空知识库</span>
            </div>
          </div>
        </div>
      </div>

      <!-- ═══ 文件夹视图：KB 卡片网格 ═══ -->
      <div v-if="view==='folder'" style="flex:1;min-height:0;overflow-y:auto">
        <div v-if="currentFolder && !currentFolder._kbs?.length" style="text-align:center;padding:80px 20px">
          <span v-html="Icons.folderOpen" style="color:#f59e0b;opacity:.3;display:block;margin:0 auto 16px;width:48px;height:48px"></span>
          <div style="font-size:14px;color:var(--text-muted);font-weight:500">该分组下还没有知识库</div>
          <div style="font-size:12px;color:var(--text-dim);margin-top:4px">点击右上角「新建知识库」创建</div>
        </div>
        <div v-else class="kb-grid">
          <div v-for="k in currentFolder?currentFolder._kbs:[]" :key="'fk'+k.id" class="kb-card" style="cursor:pointer;border-top:3px solid var(--primary)" @click="enterKb(k)" @mouseenter="e=>e.currentTarget.style.transform='translateY(-3px)'" @mouseleave="e=>e.currentTarget.style.transform=''">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:12px">
              <span style="display:inline-flex;align-items:center;gap:8px"><span v-html="Icons.doc" style="color:var(--primary);width:30px;height:30px"></span>
                <span v-if="isDefaultKb(k.id)" class="kb-badge" style="background:#e0e7ff;color:#3730a3;border:1px solid #c7d2fe">默认</span>
              </span>
              <span class="kb-del" style="display:flex;gap:2px">
                <button @click.stop="deleteKb(k)" title="删除知识库（级联）" style="border:none;background:transparent;cursor:pointer;color:var(--text-muted);padding:4px;border-radius:6px;display:inline-flex" @mouseenter="e=>e.currentTarget.style.color='#ef4444'" @mouseleave="e=>e.currentTarget.style.color=''"><span v-html="Icons.trash" style="width:15px;height:15px"></span></button>
              </span>
            </div>
            <div style="font-size:14px;font-weight:600;color:var(--text);margin-bottom:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">{{ k.name }}</div>
            <div style="font-size:11.5px;color:var(--text-muted);line-height:1.5;height:34px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;margin-bottom:10px">{{ k.description || '未填写描述' }}</div>
            <div style="display:flex;align-items:center;gap:8px;font-size:11px;flex-wrap:wrap">
              <span style="color:var(--text-muted);display:inline-flex;align-items:center;gap:3px"><span class="doc-ico" v-html="Icons.file"></span> {{ k.doc_total }} 篇</span>
              <span style="color:#10b981">● {{ k.doc_ready }} 就绪</span>
              <span v-if="k.doc_failed>0" style="color:#ef4444">● {{ k.doc_failed }} 失败</span>
              <span v-if="k.doc_total===0" style="color:var(--text-dim)">空知识库</span>
            </div>
          </div>
        </div>
      </div>

      <!-- ═══ 知识库详情 ═══ -->
      <div v-if="view==='kb'" style="flex:1;min-height:0;display:flex;flex-direction:column">
        <!-- 文档列表 Tab -->
        <div v-if="kbTab==='docs'" style="flex:1;min-height:0;display:flex;flex-direction:column">
          <div v-if="!docs.length && !docSearch" style="text-align:center;padding:60px 20px">
            <span v-html="Icons.file" style="color:var(--text-muted);opacity:.2;display:block;margin:0 auto 16px;width:48px;height:48px"></span>
            <div style="font-size:14px;color:var(--text-muted);font-weight:500">该知识库还没有文档</div>
            <div style="font-size:12px;color:var(--text-dim);margin-top:4px">点击右上角「上传文档」开始</div>
          </div>
          <div v-else style="flex:1;min-height:0;display:flex;flex-direction:column">
            <div style="display:flex;align-items:center;gap:8px;margin-bottom:14px;flex-wrap:wrap;flex-shrink:0">
              <div style="flex:1;position:relative;min-width:180px">
                <span v-html="Icons.search" style="position:absolute;left:10px;top:50%;transform:translateY(-50%);color:var(--text-muted);opacity:.5;width:15px;height:15px"></span>
                <input v-model="docSearch" placeholder="搜索文档..." style="width:100%;padding:8px 12px 8px 32px;border:1.5px solid var(--border);border-radius:8px;font-size:13px;outline:none;background:var(--bg);color:var(--text);transition:border-color .15s" @focus="e=>e.target.style.borderColor='var(--primary)'" @blur="e=>e.target.style.borderColor='var(--border)'">
              </div>
              <button v-for="ft in [{k:'all',n:'全部'},{k:'pdf',n:'PDF'},{k:'doc',n:'DOC'},{k:'txt',n:'TXT'},{k:'md',n:'MD'},{k:'csv',n:'CSV'},{k:'xlsx',n:'Excel'}]" :key="ft.k" @click="fileTypeFilter=ft.k" :style="{flexShrink:'0',padding:'4px 10px',borderRadius:'16px',fontSize:'11px',cursor:'pointer',border:'1.5px solid '+(fileTypeFilter===ft.k?'var(--primary)':'var(--border)'),background:fileTypeFilter===ft.k?'var(--primary-light)':'transparent',color:fileTypeFilter===ft.k?'var(--primary)':'var(--text-muted)',fontWeight:fileTypeFilter===ft.k?'600':'400',transition:'all .12s'}">{{ ft.n }}</button>
              <span style="font-size:11px;color:var(--text-muted);white-space:nowrap;font-weight:500">{{ filteredDocs.length }}/{{ docs.length }}</span>
              <button v-if="selCount() > 0" class="btn btn-sm" :style="batchBtnStyle('delete')" @click="deleteSelected" @mouseenter="batchBtnHover($event.currentTarget,'delete')" @mouseleave="batchBtnLeave($event.currentTarget,'delete')"><span v-html="Icons.trash" style="display:inline-flex;width:14px;height:14px;flex-shrink:0;align-items:center"></span>{{ confirmBatch==='delete' ? '确认删除 ' + selCount() + ' 个' : '删除选中' }}</button>
              <button v-if="docs.some(d=>d.status==='failed')" class="btn btn-sm" style="background:#f59e0b;color:#fff;border:none;border-radius:7px;font-size:12px;padding:6px 14px;cursor:pointer;display:inline-flex;align-items:center;gap:6px;line-height:1;white-space:nowrap" @click="reprocessFailed"><span v-html="Icons.refresh" style="display:inline-flex;width:14px;height:14px;flex-shrink:0;align-items:center"></span>重试失败</button>
              <button v-if="selCount() > 0 && docs.some(d=>d.status==='completed')" class="btn btn-sm" :style="batchBtnStyle('reprocess')" @click="reprocessAll" @mouseenter="batchBtnHover($event.currentTarget,'reprocess')" @mouseleave="batchBtnLeave($event.currentTarget,'reprocess')"><span v-html="Icons.sync" style="display:inline-flex;width:14px;height:14px;flex-shrink:0;align-items:center"></span>{{ confirmBatch==='reprocess' ? '确认重处理 ' + completedCount() + ' 个' : '全部重处理' }}</button>
            </div>
            <div style="border:1px solid var(--border);border-radius:10px;overflow:hidden;flex:1;min-height:0;display:flex;flex-direction:column">
              <div style="flex:1;min-height:0;overflow-y:auto">
              <table style="width:100%;border-collapse:collapse;font-size:12.5px">
                <thead><tr style="text-align:left"><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:30px;text-align:center"><input type="checkbox" :checked="allChecked" @change="toggleAll" title="全选" style="cursor:pointer"></th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px">文件名</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:70px;text-align:center">类型</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:90px;text-align:center">大小</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:90px;text-align:center">状态</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:90px;text-align:center">解析方式</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:90px;text-align:center">分块</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:90px;text-align:center">字符数</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:90px;text-align:center">耗时</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:150px;text-align:center">上传时间</th><th style="position:sticky;top:0;z-index:5;background:var(--surface-alt,#fafbfc);padding:10px 12px;width:150px;text-align:center">操作</th></tr></thead>
                <tbody>
                  <tr v-for="(d,i) in pagedDocs" :key="d.id" :style="{background:i%2===0?'var(--surface)':'var(--surface-alt,#fafbfc)'}">
                    <td style="padding:8px 12px;text-align:center"><input type="checkbox" v-model="d._sel"></td>
                    <td class="clickable" @click="preview(d.id)" style="padding:8px 12px;font-weight:500;cursor:pointer;transition:color .12s;text-align:left" @mouseenter="e=>e.target.style.color='var(--primary)'" @mouseleave="e=>e.target.style.color=''">{{ iconForType(d.file_type) }} {{ d.filename }}<span v-if="d.override" title="该文档有独立解析参数覆盖" style="margin-left:6px;font-size:10px;color:var(--primary);background:var(--primary-light);padding:1px 6px;border-radius:8px;display:inline-flex;align-items:center;gap:2px"><span class="doc-ico" v-html="Icons.settings"></span>覆盖</span></td>
                    <td style="padding:8px 12px;font-size:11px;text-align:center"><span :style="{display:'inline-block',padding:'2px 8px',borderRadius:'10px',fontSize:'10px',fontWeight:'600',textTransform:'uppercase',color:typeColorText(d.file_type),background:typeColor(d.file_type)}">{{ d.file_type }}</span></td>
                    <td style="padding:8px 12px;color:var(--text-muted);font-size:11px;text-align:center">{{ fmtSize(d.file_size) }}</td>
                    <td style="padding:8px 12px;font-size:11px;cursor:default;text-align:center" @mouseenter="showDocTooltip($event,d.stages||[],d.status,d.error)" @mouseleave="hideDocTooltip">
                      <span :style="{display:'inline-flex',alignItems:'center',gap:'5px',pointerEvents:'none'}">
                        <span v-if="d.status==='processing'" class="doc-processing-dot"></span>
                        <span v-else-if="d.status==='pending'" v-html="Icons.dotOutline" style="color:#f59e0b"></span>
                        <span v-else-if="d.status==='completed'" v-html="Icons.dot" style="color:#10b981"></span>
                        <span v-else-if="d.status==='failed'" v-html="Icons.dot" style="color:#ef4444"></span>
                        <span style="color:var(--text-muted)">{{ d.status==='processing'?'处理中':d.status==='pending'?'待确认':d.status==='completed'?'就绪':d.status==='failed'?'失败':'' }}</span>
                        <span v-if="d.stages&&d.stages.some(function(s){return s.stage==='warn'})" style="color:#f59e0b;font-size:10px;cursor:default;display:inline-flex;align-items:center" title="处理中有警告"><span class="doc-ico" v-html="Icons.warning"></span></span>
                      </span>
                    </td>
                    <td style="padding:8px 12px;font-size:11px;text-align:center">
                      <span :style="parseMethodStyle(docParseMethod(d))" :title="'解析方式：'+parseMethodLabel(docParseMethod(d))+(docParseOverridden(d)?'（本次上传覆盖）':'（知识库默认）')+(docParseMethod(d)==='ocr'&&d.override&&d.override.parse_model?' · 模型：'+d.override.parse_model:'')">{{ parseMethodLabel(docParseMethod(d)) }}</span>
                    </td>
                    <td style="padding:8px 12px;font-size:11px;color:var(--text-muted);text-align:center">{{ d.chunk_count }} 块</td>
                    <td style="padding:8px 12px;font-size:11px;color:var(--text-muted);text-align:center">{{ d.text_chars > 0 ? d.text_chars.toLocaleString() : '—' }}</td>
                    <td style="padding:8px 12px;font-size:11px;color:var(--text-muted);text-align:center">{{ docTime(d.stages) }}</td>
                    <td style="padding:8px 12px;color:var(--text-muted);font-size:11px;text-align:center">{{ d.created_at }}</td>
                    <td style="padding:8px 12px;white-space:nowrap;text-align:center">
                      <span style="display:inline-flex;align-items:center;gap:8px">
                        <button class="op-icon-btn" @click="preview(d.id)" title="预览" v-html="Icons.search" @mouseenter="opBtnHover($event.currentTarget,'#3b82f6')" @mouseleave="opBtnLeave($event.currentTarget)"></button>
                        <button v-if="d.status==='failed'" class="op-icon-btn" @click="reprocess(d.id)" title="重试" v-html="Icons.sync" @mouseenter="opBtnHover($event.currentTarget,'#f59e0b')" @mouseleave="opBtnLeave($event.currentTarget)"></button>
                        <button v-if="d.status!=='failed'" class="op-icon-btn" @click="reprocess(d.id)" title="重新处理" v-html="Icons.sync" @mouseenter="opBtnHover($event.currentTarget,'#3b82f6')" @mouseleave="opBtnLeave($event.currentTarget)"></button>
                        <button v-if="confirmDelId===d.id" :style="opBtnDelStyle()" @click="deleteDoc(d.id)" title="再次点击确认删除">确认删除</button>
                        <button v-else class="op-icon-btn" @click="deleteDoc(d.id)" title="删除" v-html="Icons.trash" @mouseenter="opBtnHover($event.currentTarget,'#ef4444')" @mouseleave="opBtnLeave($event.currentTarget)"></button>
                      </span>
                    </td>
                  </tr>
                </tbody>
              </table>
              </div>
              <!-- 分页：仿任务中心，固定在表格容器底部（flex-shrink:0），表格滚动时始终可见 -->
              <div v-if="filteredDocs.length > 0" style="display:flex;align-items:center;gap:6px;justify-content:center;padding:10px 12px;flex-wrap:wrap;font-size:12.5px;flex-shrink:0">
                <span style="font-size:12px;color:var(--text-muted)">共 {{ filteredDocs.length }} 条</span>
                <button :disabled="docPage<=1" @click="docPage--" :style="{borderRadius:'6px',padding:'5px 12px',fontSize:'12px',cursor:docPage<=1?'not-allowed':'pointer',border:'1px solid var(--border)',background:'var(--bg)',color:'var(--text)',opacity:docPage<=1?0.4:1,transition:'all .15s'}">◀ 上一页</button>
                <span :style="{padding:'4px 12px',borderRadius:'6px',fontWeight:'600',fontSize:'12px',background:'linear-gradient(135deg,#4ade80,#facc15,#fb923c,#f87171,#a78bfa)',color:'#fff'}">第 {{ docPage }} 页</span>
                <span style="font-size:12px;color:var(--text-muted)">/ 共 {{ docTotalPages }} 页</span>
                <button :disabled="docPage>=docTotalPages" @click="docPage++" :style="{borderRadius:'6px',padding:'5px 12px',fontSize:'12px',cursor:docPage>=docTotalPages?'not-allowed':'pointer',border:'1px solid var(--border)',background:'var(--bg)',color:'var(--text)',opacity:docPage>=docTotalPages?0.4:1,transition:'all .15s'}">下一页 ▶</button>
                <span style="margin-left:12px;font-size:11px;color:var(--text-muted)">跳至</span>
                <input v-model.number="docJump" @keyup.enter="goDocPage" placeholder="页码" style="width:52px;padding:4px 8px;border:1px solid var(--border);border-radius:6px;font-size:12px;outline:none;background:var(--bg);color:var(--text)">
              </div>
            </div>
          </div>
        </div>

        <!-- 配置 Tab：分块与检索配置（分块为知识库上传模板，检索实时生效） -->
        <div v-if="kbTab==='config'" style="flex:1;min-height:0;overflow-y:auto">
          <div style="margin-bottom:14px">
            <div style="font-size:16px;font-weight:700">知识库配置</div>
            <div style="font-size:12px;color:var(--text-muted);margin-top:3px">分四板块管理：解析方式与分块策略是「上传模板」，切换知识库时上传抽屉自动预填；检索策略与重排实时生效。</div>
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:20px;width:100%;padding-bottom:28px">

            <!-- ① 解析方式（上传模板） -->
            <div class="config-section" style="grid-column:1;grid-row:1;align-self:start;border:1.5px solid var(--primary)">
              <div class="config-section-title"><span style="width:8px;height:8px;border-radius:2px;background:var(--primary);display:inline-block;flex-shrink:0"></span> 解析方式 <span class="config-tag">上传模板 · 上传时可单独覆盖</span></div>
              <div class="config-section-desc">决定文档文字如何被提取：Auto 按文件类型自动选择；OCR 对 PDF/图片强制识别，文本类文件（Word/Excel/txt）始终走文档解析库。</div>
              <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px;max-width:420px">
                <button v-for="op in parseMethodOptions()" :key="op.v" @click="setParseMethod(op.v, config)" :title="op.tip" :style="Object.assign({border:'1.5px solid var(--border)',borderRadius:'9px',padding:'10px 4px',fontSize:'12.5px',fontWeight:'600',cursor:'pointer',display:'inline-flex',alignItems:'center',justifyContent:'center',gap:'6px',lineHeight:'1',transition:'all .15s',background:config.parse_method===op.v?'var(--primary)':'var(--surface)',color:config.parse_method===op.v?'#fff':'var(--text)'})">
                  <span v-if="op.icon" v-html="op.icon" style="display:inline-flex;align-items:center;justify-content:center;flex-shrink:0"></span>
                  <span>{{ op.label }}</span>
                </button>
              </div>
              <div class="config-hint" style="margin-top:10px;font-size:11px">{{ parseMethodDesc(config.parse_method) }}</div>
              <div v-if="config.parse_method==='ocr'||config.parse_method==='vl'" style="margin-top:12px;max-width:420px">
                <div style="font-size:11px;color:var(--text-muted);margin-bottom:6px">{{ config.parse_method==='ocr' ? 'OCR 模型' : 'VL 模型' }}</div>
                <select v-model="config.parse_model" class="config-select" style="font-size:12.5px">
                  <option v-for="m in parseModelOptions(config.parse_method)" :key="m.v" :value="m.v">{{ m.label }}{{ m.badge ? '（'+m.badge+'）' : '' }}</option>
                  <option v-if="config.parse_method==='vl'" value="" disabled>暂无可用模型</option>
                </select>
              </div>
            </div>

            <!-- ② 分块策略（上传模板） -->
            <div class="config-section" style="grid-column:1;grid-row:2;align-self:start;border:1.5px solid #f59e0b">
              <div class="config-section-title"><span style="width:8px;height:8px;border-radius:2px;background:#f59e0b;display:inline-block;flex-shrink:0"></span> 分块策略 <span class="config-tag">上传模板 · 仅影响新上传文件</span></div>
              <div class="config-section-desc">决定文档如何切成片段。切换至本知识库，上传文档抽屉将自动预填下面参数；上传时手动修改仅作用本次文件，不会变更知识库模板。</div>
              <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px">
                <div class="config-card">
                  <div class="config-card-title">分块策略</div>
                  <select v-model="config.strategy" class="config-select" style="font-size:13px">
                    <option value="auto">自动选择（推荐）— 表格按行、文档按块</option>
                    <option value="recursive">递归拆分 — 按段落语义分块，内容更连贯</option>
                    <option value="fixed">固定分块 — 按目标大小切块，保证语句完整</option>
                    <option value="row">按行拆分 — 表格专用，每行一个分块</option>
                    <option value="delimiter">自定义分隔符 — 按指定符号切分</option>
                  </select>
                </div>
                <div class="config-card">
                  <div class="config-card-title">块大小 <span class="config-value">{{ config.chunk_size }}</span></div>
                  <input type="range" min="100" max="2000" step="50" v-model.number="config.chunk_size" class="config-slider" :style="sliderStyle(config.chunk_size, 100, 2000, '#f59e0b')">
                  <div class="config-hint">Chunk 最大字符数，越小越精细</div>
                </div>
                <div class="config-card">
                  <div class="config-card-title">重叠大小 <span class="config-value">{{ config.chunk_overlap }}</span></div>
                  <input type="range" min="0" max="500" step="10" v-model.number="config.chunk_overlap" class="config-slider" :style="sliderStyle(config.chunk_overlap, 0, 500, '#f59e0b')">
                  <div class="config-hint">相邻 Chunk 重叠字符，保证连贯</div>
                </div>
                <div v-if="config.strategy=='delimiter'" class="config-card" style="grid-column:1/-1">
                  <div class="config-card-title">分隔符</div>
                  <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px">
                    <button v-for="p in delimiterPresets" :key="p.v" @click="config.delimiter=p.v" class="delim-preset-btn" :style="{background:config.delimiter===p.v?'var(--primary)':'var(--bg)',color:config.delimiter===p.v?'#fff':'var(--text)',border:'1px solid '+(config.delimiter===p.v?'var(--primary)':'var(--border)')}">{{ p.n }}</button>
                    <input v-model="config.delimiter" placeholder="或手动输入符号/正则..." style="flex:1;min-width:120px;padding:6px 10px;border:1.5px solid var(--border);border-radius:6px;font-size:12px;outline:none;background:var(--bg);color:var(--text)">
                  </div>
                  <div class="config-hint">支持正则，如 <code>第[一二三四五六七八九十]+条</code> 按法条拆分</div>
                </div>
              </div>
            </div>

            <!-- ③ 检索策略（实时生效） -->
            <div class="config-section" style="grid-column:1;grid-row:3;align-self:start;border:1.5px solid #22c55e">
              <div class="config-section-title"><span style="width:8px;height:8px;border-radius:2px;background:#22c55e;display:inline-block;flex-shrink:0"></span> 检索策略 <span class="config-tag">实时生效 · 改完即用</span></div>
              <div class="config-section-desc">决定检索时如何召回和返回结果。修改后立即影响检索测试与实际问答（向量模型切换除外，需重处理该库文档）。</div>
              <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px">
                <div class="config-card">
                  <div class="config-card-title">检索方式</div>
                  <select v-model="config.search_method" class="config-select"><option value="vector">向量检索</option><option value="hybrid">混合检索（向量 + 关键词）</option></select>
                </div>
                <div class="config-card">
                  <div class="config-card-title">向量模型</div>
                  <select v-model="config.embed_model" class="config-select" style="font-size:13px">
                    <option v-for="m in embedModelOptions()" :key="m.v" :value="m.v">{{ m.label }}{{ m.badge ? '（'+m.badge+'）' : '' }}</option>
                  </select>
                  <div class="config-hint">切换模型后需点「保存并全部重处理」重建该库向量（保存后、重处理前该库检索为空）。</div>
                </div>
                <div class="config-card">
                  <div class="config-card-title">检索相似度阈值 <span class="config-value">{{ config.min_score }}</span></div>
                  <input type="range" min="0" max="1" step="0.05" v-model.number="config.min_score" class="config-slider" :style="sliderStyle(config.min_score, 0, 1, '#22c55e')">
                  <div class="config-hint">仅保留相似度 ≥ 阈值的片段（混合检索按融合分）；0 = 不过滤</div>
                </div>
                <div class="config-card">
                  <div class="config-card-title">检索 Top-K <span class="config-value">{{ config.top_k }}</span></div>
                  <input type="range" min="5" max="200" step="5" v-model.number="config.top_k" class="config-slider" :style="sliderStyle(config.top_k, 5, 200, '#22c55e')">
                  <div class="config-hint">向量召回的最大分片数（默认 50）；开启重排后精排从中返回「精排 Top-K」条</div>
                </div>
                <div v-if="config.search_method=='hybrid'" class="config-card">
                  <div class="config-card-title">混合权重 <span class="config-value">向量 {{ Math.round(config.hybrid_weight*100) }}% / 关键词 {{ Math.round((1-config.hybrid_weight)*100) }}%</span></div>
                  <input type="range" min="0" max="1" step="0.05" v-model.number="config.hybrid_weight" class="config-slider" :style="sliderStyle(config.hybrid_weight, 0, 1, '#22c55e')">
                  <div class="config-hint">混合检索下向量分与 BM25 关键词分的占比</div>
                </div>
              </div>
            </div>

            <!-- ④ 重排（实时生效） -->
            <div class="config-section" style="grid-column:2;grid-row:1/span 3;align-self:start;border:1.5px solid #06b6d4">
              <div class="config-section-title"><span style="width:8px;height:8px;border-radius:2px;background:#06b6d4;display:inline-block;flex-shrink:0"></span> 重排 <span class="config-tag">实时生效 · 改完即用</span></div>
              <div class="config-section-desc">对召回的片段做 Cross-Encoder 精排：从检索 Top-K 中按重排分从高到低返回「精排 Top-K」条（默认 10）；低于阈值的片段被过滤，但无论阈值多高，至少返回精排 Top-K 条，防止召回为空。需 reranker 服务可用。</div>
              <div style="display:grid;grid-template-columns:1fr;gap:14px">
                <div class="config-card">
                  <div class="config-card-title" style="display:flex;align-items:center;justify-content:space-between;width:100%">
                    <span>启用重排</span>
                    <label class="toggle"><input type="checkbox" v-model="config.rerank_enabled"><span class="slider"></span></label>
                  </div>
                  <div class="config-hint">开启后检索结果经精排模型重新打分排序</div>
                </div>
                <div class="config-card">
                  <div class="config-card-title">重排模型</div>
                  <select v-model="config.rerank_model" class="config-select" style="font-size:13px">
                    <option v-for="m in rerankModelOptions()" :key="m.v" :value="m.v">{{ m.label }}{{ m.badge ? '（'+m.badge+'）' : '' }}</option>
                  </select>
                </div>
                <div class="config-card">
                  <div class="config-card-title">重排阈值 <span class="config-value">{{ config.rerank_threshold }}</span></div>
                  <input type="range" min="0" max="1" step="0.05" v-model.number="config.rerank_threshold" class="config-slider" :style="sliderStyle(config.rerank_threshold, 0, 1, '#06b6d4')">
                  <div class="config-hint">保留重排分 ≥ 阈值的片段；阈值再高也至少返回「精排 Top-K」条</div>
                </div>
                <div class="config-card">
                  <div class="config-card-title">精排 Top-K <span class="config-value">{{ config.rerank_min }}</span></div>
                  <input type="range" min="1" :max="config.top_k" step="1" v-model.number="config.rerank_min" class="config-slider" :style="sliderStyle(config.rerank_min, 1, config.top_k, '#06b6d4')">
                  <div class="config-hint">重排后最终返回的分片数（默认 10）；阈值过滤后再严，也至少返回这么多条，防止召回为空</div>
                </div>
              </div>
            </div>

            <div style="display:flex;justify-content:flex-end;grid-column:1/-1">
              <button class="btn btn-primary" @click="saveConfig" style="padding:10px 30px;font-size:13px;border-radius:8px;display:flex;align-items:center;gap:6px"><span v-html="Icons.save" style="display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;width:16px;height:16px"></span> 保存配置</button>
            </div>
          </div>
        </div>
      </div>

      <!-- ═══ 文档预览（全屏覆盖） ═══ -->
      <div v-if="view==='preview'&&previewId" style="flex:1;min-height:0;overflow:hidden;display:flex;flex-direction:column">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;flex-shrink:0">
          <div style="display:flex;align-items:center;gap:8px;font-size:13px;font-weight:600">
            <button @click="backFromPreview" style="display:inline-flex;align-items:center;gap:4px;border:1px solid var(--border);background:var(--surface);color:var(--text);border-radius:8px;padding:6px 12px;font-size:12px;cursor:pointer"><span v-html="'<svg viewBox=&quot;0 0 24 24&quot; fill=&quot;none&quot; stroke=&quot;currentColor&quot; stroke-width=&quot;2&quot; stroke-linecap=&quot;round&quot; stroke-linejoin=&quot;round&quot; style=&quot;width:12px;height:12px&quot;><polyline points=&quot;15 18 9 12 15 6&quot;/></svg>'" style="width:12px;height:12px;display:inline-flex"></span> 返回</button>
            <span style="color:var(--text-muted)">文档预览</span>
          </div>
        </div>
        <div v-if="previewTable&&previewTable.sheets" style="margin-bottom:20px;flex-shrink:0">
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
        <div style="display:flex;gap:16px;flex:1;min-height:0">
          <div style="flex:1;min-width:0;min-height:0;display:flex;flex-direction:column">
            <div style="font-weight:600;font-size:12px;margin-bottom:8px;display:flex;align-items:center;gap:6px;flex-shrink:0"><span v-html="Icons.file" style="color:var(--text-muted);width:14px;height:14px"></span> 原始文本 <span v-if="selectedChunkIdx>=0" style="font-weight:400;color:var(--primary);font-size:11px">— 关联分块 #{{ selectedChunkIdx+1 }}</span></div>
            <div id="doc-preview-raw" style="background:var(--surface-alt,#fafbfc);border:1px solid var(--border);border-radius:10px;padding:14px;font-size:12px;line-height:1.7;white-space:pre-wrap;flex:1;min-height:0;overflow:auto;font-family:var(--mono)" v-html="highlightedContent"></div>
          </div>
          <div style="flex:1;min-width:0;min-height:0;display:flex;flex-direction:column">
            <div style="font-weight:600;font-size:12px;margin-bottom:8px;display:flex;align-items:center;gap:6px;flex-shrink:0"><span v-html="Icons.cube" style="color:var(--primary);width:14px;height:14px"></span> 分块列表 · {{ previewChunks.length }}</div>
            <div style="flex:1;min-height:0;overflow-y:auto">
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

    <!-- 主体：检索测试 -->
    <div v-if="pageTab==='retrieve'" style="flex:1;min-height:0;overflow-y:auto;background:var(--bg)">
      <div style="padding:20px 28px 0">
        <div style="display:flex;gap:14px;align-items:flex-end;flex-wrap:wrap">
          <!-- 作用域切换 -->
          <div style="flex:0 0 auto">
            <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px;font-weight:500">检索范围</div>
            <div style="display:flex;background:var(--bg);border:1px solid var(--border);border-radius:10px;padding:3px;gap:2px">
              <button @click="scope='kb'; onScopeChange()" :style="scopeBtnStyle('kb')" style="border:none;cursor:pointer;padding:6px 16px;border-radius:8px;font-size:12.5px;font-weight:600;transition:all .15s">按知识库</button>
              <button @click="scope='folder'; onScopeChange()" :style="scopeBtnStyle('folder')" style="border:none;cursor:pointer;padding:6px 16px;border-radius:8px;font-size:12.5px;font-weight:600;transition:all .15s">按文件夹</button>
            </div>
          </div>
          <!-- 知识库 / 文件夹选择 -->
          <div style="flex:0 0 260px">
            <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px;font-weight:500;display:flex;align-items:center;gap:4px"><span v-if="scope==='folder'" class="doc-ico" v-html="Icons.folderOpen"></span><span v-else class="doc-ico" v-html="Icons.database"></span><span>{{ scope==='folder' ? '检索文件夹（跨其下全部知识库）' : '检索知识库' }}</span></div>
            <select v-if="scope==='folder'" v-model="folderId" @change="selectFolder" class="config-select" style="width:100%;font-size:13px">
              <option v-for="f in folders" :key="f.id" :value="f.id">{{ f.name }}（{{ f.kb_count || 0 }} 个知识库）</option>
            </select>
            <select v-else v-model="kbId" @change="selectKb" class="config-select" style="width:100%;font-size:13px">
              <option v-for="k in kbs" :key="k.id" :value="k.id">{{ (k.folder_name ? k.folder_name + ' / ' : '') + k.name }}</option>
            </select>
          </div>
          <!-- Top-K -->
          <div style="flex:0 0 120px">
            <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px;font-weight:500">Top-K（可临时改）</div>
            <select v-model.number="topK" @change="onTopKChange" class="config-select" style="width:100%;font-size:13px">
              <option :value="1">1</option><option :value="2">2</option><option :value="3">3</option>
              <option :value="4">4</option><option :value="5">5</option><option :value="8">8</option>
              <option :value="10">10</option><option :value="15">15</option><option :value="20">20</option>
              <option :value="30">30</option><option :value="50">50</option>
            </select>
          </div>
          <!-- 检索方式 -->
          <div style="flex:0 0 120px">
            <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px;font-weight:500">检索方式</div>
            <select v-model="searchMethod" @change="onSearchMethodChange" class="config-select" style="width:100%;font-size:13px">
              <option value="vector">向量检索</option>
              <option value="hybrid">混合检索</option>
            </select>
          </div>
          <!-- 检索参数回显 -->
          <div style="flex:1;min-width:260px">
            <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px;font-weight:500;display:flex;align-items:center;gap:4px"><span class="doc-ico" v-html="Icons.search"></span><span>检索参数</span></div>
            <div v-if="scope==='folder'" style="display:flex;gap:8px;flex-wrap:wrap">
              <span style="font-size:11px;background:var(--primary-light);color:var(--primary);padding:4px 10px;border-radius:12px">跨 {{ folderKbCount }} 个知识库检索</span>
              <span style="font-size:11px;background:var(--bg);color:var(--text-muted);padding:4px 10px;border-radius:12px;border:1px solid var(--border)">{{ searchMethod==='hybrid' ? '混合检索' : '向量检索' }}</span>
              <span style="font-size:11px;background:var(--bg);color:var(--text-muted);padding:4px 10px;border-radius:12px;border:1px solid var(--border)">Top-K {{ topK }}</span>
            </div>
            <div v-else style="display:flex;gap:8px;flex-wrap:wrap">
              <span style="font-size:11px;background:var(--primary-light);color:var(--primary);padding:4px 10px;border-radius:12px">分块策略 · {{ strategyLabel(kbConfig?.strategy) }}</span>
              <span style="font-size:11px;background:var(--bg);color:var(--text-muted);padding:4px 10px;border-radius:12px;border:1px solid var(--border)">{{ kbConfig?.search_method==='hybrid' ? '混合检索' : '向量检索' }}</span>
              <span style="font-size:11px;background:var(--bg);color:var(--text-muted);padding:4px 10px;border-radius:12px;border:1px solid var(--border)">块大小 {{ kbConfig?.chunk_size }}</span>
              <span v-if="kbConfig?.delimiter" style="font-size:11px;background:var(--bg);color:var(--text-muted);padding:4px 10px;border-radius:12px;border:1px solid var(--border)">分隔符 {{ kbConfig.delimiter }}</span>
            </div>
          </div>
        </div>
        <!-- 问题输入 -->
        <div style="display:flex;gap:10px;margin:16px 0 18px;align-items:stretch">
          <div style="flex:1;position:relative">
            <span v-html="Icons.search" style="position:absolute;left:14px;top:50%;transform:translateY(-50%);color:var(--text-muted);opacity:.5;width:17px;height:17px"></span>
            <input v-model="question" @keyup.enter="doSearch" placeholder="输入测试问题，例如：退货流程是什么？售后政策怎么规定的？" style="width:100%;box-sizing:border-box;padding:12px 14px 12px 40px;border:1.5px solid var(--border);border-radius:12px;font-size:14px;outline:none;background:var(--surface);color:var(--text);transition:border-color .15s, box-shadow .15s" @focus="e=>{e.target.style.borderColor='var(--primary)';e.target.style.boxShadow='0 0 0 3px var(--primary-light)'}" @blur="e=>{e.target.style.borderColor='var(--border)';e.target.style.boxShadow='none'}">
          </div>
          <button @click="doSearch" :disabled="!canSearch" :style="{display:'inline-flex',alignItems:'center',gap:'7px',padding:'12px 26px',borderRadius:'12px',fontSize:'13.5px',fontWeight:'600',cursor:'pointer',background:'var(--primary)',color:'#fff',border:'none',transition:'all .15s',opacity:canSearch?1:.45}">
            <span v-if="loading" class="spinner" style="width:14px;height:14px;border-width:2px;border-color:#fff;border-top-color:transparent"></span>
            <span v-html="Icons.crosshair" style="width:15px;height:15px"></span>
            {{ loading ? '检索中...' : '检索' }}
          </button>
        </div>
      </div>
      <div style="padding:4px 28px 24px;border-top:1px solid var(--border)">
        <div v-if="!searched && !loading" class="r-empty" style="padding-top:90px">
          <span v-html="Icons.crosshair"></span>
          <div style="font-size:14px;font-weight:600;color:var(--text-muted)">选择知识库并输入问题，测试该知识库的召回效果</div>
          <div style="font-size:12px;color:var(--text-dim);margin-top:4px">支持精确匹配 / 向量检索 / BM25 混合，结果按相关度排序</div>
        </div>
        <div v-if="loading" class="r-loading">
          <span class="spinner"></span>
          <div style="font-size:12.5px;color:var(--text-muted)">正在向量化问题并检索「{{ scopeLabel }}」...</div>
        </div>
        <div v-if="searched && !loading" style="padding-top:18px">
          <div v-if="retrieveInfo" style="font-size:12px;color:var(--text-secondary);background:var(--bg);border:1px solid var(--border);border-left:3px solid var(--primary);padding:8px 12px;border-radius:8px;margin-bottom:12px;line-height:1.5">{{ retrieveInfo }}</div>
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:12px;display:flex;align-items:center;gap:8px">
            共 <b style="color:var(--primary)">{{ results.length }}</b> 条结果
            <span v-if="searchErr" style="color:#ef4444">— {{ searchErr }}</span>
            <span v-else-if="!results.length" style="color:#d97706">未召回相关内容，可尝试更换知识库或调整 Top-K</span>
          </div>
          <div v-for="(r,i) in results" :key="i" class="r-card">
            <div class="r-card-head">
              <span class="r-badge">#{{ i+1 }} · {{ sourceLabel(r.source) }}</span>
              <span style="font-size:12px;font-weight:600" :style="{color:r.score>=0.6?'#10b981':r.score>=0.4?'#f59e0b':'#ef4444'}">{{ fmtScore(r.score) }}</span>
            </div>
            <div class="r-meta" style="margin-bottom:8px">
              <span><b>来源</b> {{ sourceLabel(r.source) }}</span>
              <span v-if="r.doc_name"><b>文档</b> {{ r.doc_name }}</span>
              <span v-if="r.chunk_index!==undefined"><b>分块</b> #{{ r.chunk_index+1 }}</span>
              <span><b>匹配度</b> {{ fmtScore(r.score) }}</span>
            </div>
            <div class="r-text" v-html="highlight(r.text)"></div>
          </div>
        </div>
      </div>
    </div>

    <!-- 上传抽屉 -->
    <transition name="drawer-fade">
      <div v-if="drawerOpen" class="drawer-overlay" @click.self="closeDrawer">
        <div class="drawer-panel">
          <div style="display:flex;align-items:center;justify-content:space-between;padding:14px 20px;border-bottom:1px solid var(--border)">
            <div style="display:flex;align-items:center;gap:5px;font-size:14px;font-weight:700">
              <span v-html="Icons.upload" style="color:#9ec9ff;display:inline-flex;align-items:center;justify-content:center"></span>
              <span>上传文档</span>
              <span style="font-size:11px;font-weight:400;color:var(--text-muted);background:var(--primary-light);padding:2px 8px;border-radius:10px">{{ currentKb?.name }}</span>
            </div>
            <button @click="closeDrawer" style="border:none;background:transparent;cursor:pointer;color:var(--text-muted);padding:4px;border-radius:6px;display:inline-flex" v-html="Icons.close"></button>
          </div>
          <div style="flex:1;overflow-y:auto;padding:18px 20px">
            <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px">
              <div class="upload-zone" @click="pickFiles" @dragover.prevent @drop.prevent="onDrop" style="border:2px dashed var(--border);border-radius:14px;padding:24px 14px;text-align:center;cursor:pointer;transition:all .25s;background:var(--surface-alt,#fafbfc)" @mouseenter="e=>{e.currentTarget.style.borderColor='var(--primary)';e.currentTarget.style.background='var(--primary-light)'}" @mouseleave="e=>{e.currentTarget.style.borderColor='var(--border)';e.currentTarget.style.background='var(--surface-alt,#fafbfc)'}">
                <span v-html="Icons.upload" style="color:var(--primary);opacity:.4;display:block;margin-bottom:8px;width:30px;height:30px;margin-left:auto;margin-right:auto"></span>
                <div style="font-size:13px;font-weight:600;color:var(--primary);margin-bottom:4px">上传文件</div>
                <div style="font-size:11px;color:var(--text-muted);line-height:1.6">文件 / 文件夹均可拖入<br>或点击选择文件 · 单文件 20MB<br>最多 {{ uploadMaxBatch }} 个</div>
              </div>
              <div class="upload-zone" @click="pickFolder" @dragover.prevent @drop.prevent="onDrop" style="border:2px dashed var(--border);border-radius:14px;padding:24px 14px;text-align:center;cursor:pointer;transition:all .25s;background:var(--surface-alt,#fafbfc)" @mouseenter="e=>{e.currentTarget.style.borderColor='var(--primary)';e.currentTarget.style.background='var(--primary-light)'}" @mouseleave="e=>{e.currentTarget.style.borderColor='var(--border)';e.currentTarget.style.background='var(--surface-alt,#fafbfc)'}">
                <span v-html="Icons.folder" style="color:var(--primary);opacity:.4;display:block;margin-bottom:8px;width:30px;height:30px;margin-left:auto;margin-right:auto"></span>
                <div style="font-size:13px;font-weight:600;color:var(--primary);margin-bottom:4px">上传文件夹</div>
                <div style="font-size:11px;color:var(--text-muted);line-height:1.6">文件 / 文件夹均可拖入<br>或点击选择文件夹 · 保留子目录结构<br>最多 {{ uploadMaxBatch }} 个</div>
              </div>
            </div>
            <!-- 解析方式（作用于本次上传，默认可见，始终生效） -->
            <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;margin-bottom:14px">
              <div style="display:flex;align-items:center;gap:5px;margin-bottom:8px">
                <span v-html="Icons.zap" style="color:#9ec9ff;display:inline-flex;align-items:center;justify-content:center"></span>
                <span style="font-size:12.5px;font-weight:600">解析方式</span>
                <span style="font-size:10.5px;color:var(--text-muted)">作用于本次上传 · 图片/扫描件适用</span>
              </div>
              <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px">
                <button v-for="op in parseMethodOptions()" :key="op.v" @click="setParseMethod(op.v, uploadAdv)" :title="op.tip" :style="Object.assign({border:'1px solid var(--border)',borderRadius:'8px',padding:'8px 4px',fontSize:'12px',fontWeight:'600',cursor:'pointer',display:'inline-flex',alignItems:'center',justifyContent:'center',gap:'6px',lineHeight:'1',transition:'all .15s'}, parseMethodBtnStyle(op.v, uploadAdv.parse_method))">
                  <span v-if="op.icon" v-html="op.icon" style="display:inline-flex;align-items:center;justify-content:center;flex-shrink:0"></span>
                  <span>{{ op.label }}</span>
                </button>
              </div>
              <div style="font-size:10.5px;color:var(--text-secondary);margin-top:8px;line-height:1.5">{{ parseMethodDesc(uploadAdv.parse_method) }}</div>
              <!-- 模型选择：OCR 选引擎；VL 预留（暂无模型） -->
              <div v-if="uploadAdv.parse_method==='ocr'||uploadAdv.parse_method==='vl'" style="margin-top:10px">
                <div style="font-size:11px;color:var(--text-muted);margin-bottom:6px">{{ uploadAdv.parse_method==='ocr' ? 'OCR 模型' : 'VL 模型' }}</div>
                <select v-model="uploadAdv.parse_model" class="config-select" style="font-size:12.5px;width:100%">
                  <option v-for="m in parseModelOptions(uploadAdv.parse_method)" :key="m.v" :value="m.v">{{ m.label }}{{ m.badge ? '（'+m.badge+'）' : '' }}</option>
                  <option v-if="uploadAdv.parse_method==='vl'" value="" disabled>暂无可用模型</option>
                </select>
              </div>
            </div>
            <!-- 文件列表 -->
            <div v-if="drawerFiles.length" style="margin-bottom:14px">
              <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px">
                <span style="font-size:12px;font-weight:600">已选 {{ drawerFiles.length }} 个文件</span>
                <button @click="clearDrawerFiles" style="border:none;background:transparent;cursor:pointer;color:var(--text-muted);font-size:11px;padding:2px 6px;border-radius:6px">清空</button>
              </div>
              <div v-for="(f,idx) in drawerFiles" :key="f.name" style="display:flex;align-items:center;gap:8px;padding:8px 10px;border:1px solid var(--border);border-radius:8px;margin-bottom:6px;background:var(--bg)">
                <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12.5px">{{ iconForType(f.name.split('.').pop().toLowerCase()) }} {{ f.name }}</span>
                <span style="font-size:10.5px;color:var(--text-muted);flex-shrink:0">{{ fmtSize(f.size) }}</span>
                <button @click="removeDrawerFile(idx)" style="border:none;background:transparent;cursor:pointer;color:var(--text-muted);padding:2px;display:inline-flex;flex-shrink:0" v-html="Icons.close"></button>
              </div>
            </div>
            <!-- 高级配置（本次覆盖分块策略与参数，默认折叠；解析方式在上方独立设置） -->
            <div style="border:1px solid var(--border);border-radius:10px;overflow:hidden;margin-bottom:14px">
              <div @click="uploadAdvOpen=!uploadAdvOpen" style="display:flex;align-items:center;justify-content:space-between;padding:10px 14px;cursor:pointer;background:var(--surface-alt,#fafbfc);font-size:12.5px;font-weight:600">
                <span style="display:flex;align-items:center;gap:5px"><span v-html="Icons.sliders" style="color:#9ec9ff;display:inline-flex;align-items:center;justify-content:center"></span><span>高级配置（分块策略与参数）</span></span>
                <span v-html="uploadAdvOpen?Icons.chevronDown:Icons.chevronRight" style="color:var(--text-muted);width:13px;height:13px"></span>
              </div>
              <div v-if="uploadAdvOpen" style="padding:14px">
                <div style="margin-bottom:12px">
                  <div style="font-size:11px;color:var(--text-muted);margin-bottom:6px">分块策略</div>
                  <select v-model="uploadAdv.strategy" class="config-select" style="font-size:12.5px;width:100%">
                    <option value="auto">自动选择（推荐）— 表格按行、文档按块</option>
                    <option value="recursive">递归拆分 — 按段落语义分块，内容更连贯</option>
                    <option value="fixed">固定分块 — 按目标大小切块，保证语句完整</option>
                    <option value="row">按行拆分 — 表格专用，每行一个分块</option>
                    <option value="delimiter">自定义分隔符 — 按指定符号切分</option>
                  </select>
                </div>
                <div v-if="uploadAdv.strategy=='delimiter'" style="margin-bottom:12px">
                  <div style="font-size:11px;color:var(--text-muted);margin-bottom:6px">分隔符</div>
                  <input v-model="uploadAdv.delimiter" placeholder="符号或正则..." style="width:100%;padding:6px 10px;border:1.5px solid var(--border);border-radius:6px;font-size:12px;outline:none;background:var(--bg);color:var(--text)">
                </div>
                <div style="margin-bottom:12px">
                  <div style="font-size:11px;color:var(--text-muted);margin-bottom:6px">块大小 <span style="color:var(--primary);font-weight:600">{{ uploadAdv.chunk_size }}</span></div>
                  <input type="range" min="100" max="2000" step="50" v-model.number="uploadAdv.chunk_size" class="config-slider" :style="Object.assign({width:'100%'}, sliderStyle(uploadAdv.chunk_size, 100, 2000, '#f59e0b'))">
                </div>
                <div style="margin-bottom:8px">
                  <div style="font-size:11px;color:var(--text-muted);margin-bottom:6px">重叠大小 <span style="color:var(--primary);font-weight:600">{{ uploadAdv.chunk_overlap }}</span></div>
                  <input type="range" min="0" max="500" step="10" v-model.number="uploadAdv.chunk_overlap" class="config-slider" :style="Object.assign({width:'100%'}, sliderStyle(uploadAdv.chunk_overlap, 0, 500, '#f59e0b'))">
                </div>
                <div style="font-size:11px;color:var(--text-muted);background:#fffbeb;border:1px solid #fde68a;color:#92400e;border-radius:8px;padding:8px 10px;line-height:1.5">分块未展开则用知识库默认；解析方式在上方独立设置、始终生效。</div>
              </div>
            </div>
            <div v-if="uploadMsg" style="font-size:12px;color:#991b1b;background:#fef2f2;border-radius:8px;padding:8px 12px;margin-bottom:10px">{{ uploadMsg }}</div>
          </div>
          <div style="padding:14px 20px;border-top:1px solid var(--border);display:flex;justify-content:flex-end;gap:8px">
            <button @click="closeDrawer" style="padding:8px 16px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:8px;font-size:12.5px;cursor:pointer">取消</button>
            <button @click="doUpload" :disabled="uploading||!drawerFiles.length" :style="{padding:'8px 20px',background:'var(--primary)',color:'#fff',border:'none',borderRadius:'8px',fontSize:'12.5px',fontWeight:'600',cursor:'pointer',display:'inline-flex',alignItems:'center',gap:'6px',opacity:(uploading||!drawerFiles.length)?0.65:1}">
              <span v-if="uploading" class="spinner" style="width:13px;height:13px;border-width:2px;border-color:#fff;border-top-color:transparent"></span>
              {{ uploading ? '上传入库中...' : '开始上传' }}
            </button>
          </div>
        </div>
      </div>
    </transition>

    <!-- 新建分组 / 新建知识库 弹窗 -->
    <div v-if="modal" class="modal-overlay open" @click.self="closeModal" style="z-index:9999">
      <div style="width:420px;max-width:92%;background:var(--surface);border-radius:14px;box-shadow:0 20px 60px rgba(0,0,0,.2);padding:22px 24px">
        <div style="font-size:15px;font-weight:700;margin-bottom:16px;display:flex;align-items:center;gap:8px">
          <span v-html="modal==='folder'?Icons.folderPlus:Icons.plus" :style="{color:modal==='folder'?'#f59e0b':'var(--primary)',width:'16px',height:'16px'}"></span>
          {{ modal==='folder' ? '新建分组文件夹' : '新建知识库' }}
          <span v-if="modal==='kb'&&modalFolderId" style="font-weight:400;font-size:11px;color:var(--text-muted);background:var(--primary-light);padding:2px 8px;border-radius:10px">归入当前分组</span>
        </div>
        <div style="margin-bottom:14px">
          <div style="font-size:12px;color:var(--text-secondary);margin-bottom:6px">名称 <span style="color:#ef4444">*</span></div>
          <input v-model="modalName" placeholder="请输入名称" maxlength="128" style="width:100%;padding:9px 12px;border:1.5px solid var(--border);border-radius:8px;font-size:13px;outline:none;background:var(--bg);color:var(--text);box-sizing:border-box" @keyup.enter="modal==='folder'?createFolder():createKb()">
        </div>
        <div style="margin-bottom:18px">
          <div style="font-size:12px;color:var(--text-secondary);margin-bottom:6px">描述（选填）</div>
          <textarea v-model="modalDesc" placeholder="用途说明..." rows="3" maxlength="2000" style="width:100%;padding:9px 12px;border:1.5px solid var(--border);border-radius:8px;font-size:13px;outline:none;background:var(--bg);color:var(--text);resize:vertical;box-sizing:border-box"></textarea>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px">
          <button @click="closeModal" style="padding:8px 16px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:8px;font-size:12.5px;cursor:pointer">取消</button>
          <button @click="modal==='folder'?createFolder():createKb()" :style="{padding:'8px 20px',borderRadius:'8px',fontSize:'12.5px',fontWeight:'600',cursor:'pointer',border:'none',background:modal==='folder'?'#f59e0b':'var(--primary)',color:'#fff'}">创建</button>
        </div>
      </div>
    </div>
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
