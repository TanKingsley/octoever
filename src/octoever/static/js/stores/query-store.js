/* Query & conversation state */
var reactive = Vue.reactive, ref = Vue.ref, computed = Vue.computed;

/* Pipeline 阶段标签（与后端 think/llm_delta 事件的 step 字段对应） */
var _STAGE_LABELS = {
  '0':   'Step 0 · 语义解析',
  '1':   'Step 1 · 检索 Schema',
  '1.5': 'Step 1.5 · 文档检索',
  '2':   'Step 2 · 相似示例',
  '3':   'Step 3 · 语义缓存',
  '4':   'Step 4 · 上下文/意图',
  '4.5': 'Step 4.5 · 时间解析',
  '5':   'Step 5 · 生成 SQL',
  '6':   'Step 6 · 校验/修复',
  '7':   'Step 7 · 执行查询',
  '7b':  'Step 7b · AI 解读',
  '8':   'Step 8 · 记录历史',
};

var QueryStore = reactive({
  /* Current query */
  question: '',
  executing: false,
  currentResult: null,

  /* Conversation */
  currentConvId: null,
  conversations: [],

  /* Schema */
  schema: [],
  schemaLoading: false,
  schemaProfiles: {},
  _hoveredTable: null,  // schema hover tooltip

  /* Hot queries */
  hotQueries: [],

  /* History */
  history: [],
  favorites: [],
  favoriteGroups: [],
  favoriteGroupFilter: '',
  favoriteSearch: '',
  _editingFav: null,
  _editFavName: '',
  _showNewGroup: false,
  _newGroup: '',
  _renamingGroup: null,
  _renameGroupName: '',

  async doCreateGroup() {
    const g = (this._newGroup||'').trim();
    if (!g) return;
    try {
      await fetch('/api/v1/favorites/groups', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ name: g })
      });
    } catch(e) {}
    await this.loadFavorites();
    this.favoriteGroupFilter = g;
    this._showNewGroup = false;
    this._newGroup = '';
  },

  async deleteGroup(name) {
    if (name === '默认' || !confirm('删除分组「' + name + '」？收藏将移回默认。')) return;
    try {
      await fetch('/api/v1/favorites/groups/' + encodeURIComponent(name), { method:'DELETE' });
    } catch(e) {}
    if (this.favoriteGroupFilter === name) this.favoriteGroupFilter = '';
    await this.loadFavorites();
  },

  startRenameGroup(g) {
    this._renamingGroup = g;
    this._renameGroupName = g;
    this.$nextTick && this.$nextTick(() => {
      const el = document.querySelector('.rename-group-input');
      if (el) { el.focus(); el.select(); }
    });
    // fallback if $nextTick not available
    setTimeout(() => { const el = document.querySelector('.rename-group-input'); if (el && document.activeElement !== el) { el.focus(); el.select(); } }, 50);
  },

  async finishRenameGroup(oldName) {
    const newName = (this._renameGroupName || '').trim();
    this._renamingGroup = null;
    if (!newName || newName === oldName) return;
    try {
      await fetch('/api/v1/favorites/groups/' + encodeURIComponent(oldName), {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ name: newName })
      });
      if (this.favoriteGroupFilter === oldName) this.favoriteGroupFilter = newName;
      await this.loadFavorites();
    } catch(e) { alert('重命名失败，名称可能已存在'); }
  },
  historyLoading: false,

  /* Templates */
  templates: [],
  selectedTplId: '',

  /* Insight Templates */
  insightTemplates: [],
  insightTemplateId: '',

  /* Options */
  opts: { execute:true, dialect:'SQL', maxRows:100, explain:false, masking: localStorage.getItem('nl2sql_mask')==='1' },

  /* Chat messages (for rendering) */
  messages: [],

  /* Masking */
  _originalRows: null,  // 原始数据，用于脱敏切换
  _maskedCols: [],      // 当前脱敏列名列表

  _setResult(data) {
    this.currentResult = data;
    this._originalRows = (data && data.rows) ? data.rows.map(r=>[...r]) : null;
    if (this.opts.masking) this._refreshMasking();
  },

  toggleMasking() {
    this.opts.masking = !this.opts.masking;
    localStorage.setItem('nl2sql_mask', this.opts.masking ? '1' : '0');
    this._refreshMasking();
  },

  initMaskDefault() {
    if (localStorage.getItem('nl2sql_mask') === null) {
      const role = localStorage.getItem('nl2sql_role') || '';
      this.opts.masking = role !== 'admin';
    }
  },

  async _refreshMasking() {
    if (!this.currentResult || !this.currentResult.columns || !this._originalRows) return;
    if (this.opts.masking) {
      // 加载手动配置
      let manualRules = {};
      try { manualRules = await fetch('/api/v1/masking/config').then(r=>r.json()); } catch(e) {}
      const flat = {};
      Object.values(manualRules||{}).forEach(tbl => Object.entries(tbl||{}).forEach(([col,rule]) => flat[col]=rule));
      // 手动规则强制脱敏，自动检测正则匹配
      const rules = [
        { name:'手机号', pattern:/^1[3-9]\d{9}$/, mask:v=>v.slice(0,3)+'****'+v.slice(-4) },
        { name:'身份证', pattern:/^\d{17}[\dXx]$/, mask:v=>v.slice(0,6)+'********'+v.slice(-4) },
        { name:'邮箱', pattern:/^[^@]+@[^@]+$/, mask:v=>v[0]+'****@'+v.split('@')[1] },
        { name:'银行卡', pattern:/^\d{16,19}$/, mask:v=>v.slice(0,4)+'********'+v.slice(-4) },
        { name:'姓名', pattern:/^[一-龥]{2,4}$/, mask:v=>v.length>2?v[0]+'*'.repeat(v.length-2)+v[v.length-1]:v[0]+'*' },
      ];
      const cols = this.currentResult.columns;
      this.currentResult.rows = this._originalRows.map(r => r.map((v, ci) => {
        if (v == null) return v;
        const sv = String(v); const col = cols[ci];
        // 手动规则 → 强制脱敏
        if (flat[col]) { const rl = rules.find(r=>r.name===flat[col]); if (rl) return rl.mask(sv); }
        // 自动检测 → 正则匹配
        const colL = (col||'').toLowerCase().replace(/_/g,'');
        const kwMap = { phone:0, mobile:0, '手机':0, tel:0, id_card:1, 身份证:1, email:2, 邮箱:2, mail:2, bank_card:3, 银行卡:3, name:4, 姓名:4 };
        for (const [kw,ri] of Object.entries(kwMap)) { if (colL.includes(kw) && rules[ri].pattern.test(sv)) return rules[ri].mask(sv); }
        for (const rl of rules) { if (rl.pattern.test(sv)) return rl.mask(sv); }
        return v;
      }));
    } else {
      this.currentResult.rows = [...this._originalRows.map(r=>[...r])];
    }
    const msg = this.messages.find(m => m.type==='result' && m.data === this.currentResult);
    if (msg) msg.data.rows = this.currentResult.rows;
    // 标记脱敏列
    this._maskedCols = this.opts.masking ? this._detectMaskedCols(this.currentResult.columns, this._originalRows, this.currentResult.rows) : [];
  },

  _detectMaskedCols(columns, originalRows, maskedRows) {
    if (!originalRows || !maskedRows || originalRows.length !== maskedRows.length) return [];
    const masked = [];
    for (let ci = 0; ci < columns.length; ci++) {
      for (let ri = 0; ri < Math.min(originalRows.length, 5); ri++) {
        if (originalRows[ri] && maskedRows[ri] && String(originalRows[ri][ci]||'') !== String(maskedRows[ri][ci]||'')) {
          masked.push(columns[ci]); break;
        }
      }
    }
    return masked;
  },

  /* Insight */
  insightExpanded: true,

  /* Result pagination */
  pageSize: 20,
  currentPage: 1,

  /* Chart */
  chartType: 'bar',
  xCol: 0,
  yCol: 1,
  _lastDurationMs: 0,  // last query duration
  _inputFocused: false,
  _contextTable: '',  // 当前选中的上下文表
  _histSearch: '',

  get _histFiltered() {
    const q = (this._histSearch||'').toLowerCase();
    if (!q) return this.history;
    return this.history.filter(h => h.question.toLowerCase().includes(q) || h.sql.toLowerCase().includes(q));
  },

  /* @mention for table names */
  atMenu: { show: false, x: 0, tables: [], filter: '' },

  _getAtPos() {
    const el = document.getElementById('question-input');
    if (!el) return null;
    const sel = window.getSelection();
    if (!sel.rangeCount) return null;
    const range = sel.getRangeAt(0);
    const node = range.startContainer;
    const offset = range.startOffset;
    if (node.nodeType !== 3) return null;
    const text = node.textContent;
    let atIdx = -1;
    for (let i = offset - 1; i >= 0; i--) {
      if (text[i] === '@' || text[i] === '.') { atIdx = i; break; }
      if (text[i] === ' ' || text[i] === '\n') break;
    }
    if (atIdx >= 0) {
      const prefix = text[atIdx];
      const filter = text.slice(atIdx + 1, offset).toLowerCase();
      // `.` 在 span 后的文本节点：查找前面的 span 取表名
      // `.` 只在前面紧邻表名标签（或有空白）时才补全列名
      if (prefix === '.') {
        // 检查点前面的字符是否都是空白（说明点紧跟在标签后）
        const before = text.slice(0, atIdx);
        if (before.trim() === '' && node.previousSibling && node.previousSibling.nodeName === 'SPAN') {
          return { node, atIdx, filter, offset, prefix, tableHint: node.previousSibling.textContent || '' };
        }
        return null;
      }
      return { node, atIdx, filter, offset, prefix };
    }
    return null;
  },

  onInput() {
    const pos = this._getAtPos();
    if (pos) {
      this._savedAtPos = pos;
      this.atMenu.filter = pos.filter;
      if (pos.prefix === '.') {
        // 优先用 tableHint，否则查文本节点或前一个 span
        var tableName = pos.tableHint || '';
        if (!tableName) {
          const text = pos.node.textContent;
          for (let i = pos.atIdx - 1; i >= 0; i--) {
            if (text[i] === ' ' || text[i] === '\n' || text[i] === '@') break;
            tableName = text[i] + tableName;
          }
        }
        if (!tableName && pos.node.previousSibling && pos.node.previousSibling.nodeName === 'SPAN') {
          tableName = pos.node.previousSibling.textContent || '';
        }
        const table = (this.schema||[]).find(function(t){return t.name.toLowerCase()===tableName.toLowerCase();});
        if (!table) { this.atMenu.show = false; return; }  // 前面不是表名，不弹窗
        this.atMenu.columns = true;
        this.atMenu.tables = (table.columns||[]).filter(function(c){return c.name.toLowerCase().includes(pos.filter);}).map(function(c){return {name:c.name, type:c.type, columns:[]};});
      } else {
        this.atMenu.columns = false;
        this.atMenu.tables = (this.schema||[]).filter(function(t){return t.name.toLowerCase().includes(pos.filter);});
      }
      this.atMenu.show = true;
      // 用 Range API 获取 @ 字符的实际像素位置
      const range = document.createRange();
      range.setStart(pos.node, pos.atIdx);
      range.collapse(true);
      const rect = range.getBoundingClientRect();
      const capsuleEl = document.querySelector('.input-capsule');
      const capsuleRect = capsuleEl ? capsuleEl.getBoundingClientRect() : {left:0};
      this.atMenu.x = Math.min(rect.left - capsuleRect.left, 320);
    } else {
      this.atMenu.show = false;
    }
  },

  onKey(e) {
    if (this.atMenu.show) {
      if (e.key === 'Escape') { this.atMenu.show = false; e.preventDefault(); return; }
      if (e.key === 'Enter') {
        e.preventDefault(); e.stopPropagation();
        const sel = this.atMenu._selected >= 0 ? this.atMenu._selected : 0;
        if (this.atMenu.tables[sel]) this.insertAt(this.atMenu.tables[sel].name);
        return;
      }
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        this.atMenu._selected = Math.min((this.atMenu._selected==null?-1:this.atMenu._selected) + 1, this.atMenu.tables.length - 1);
        this._scrollAtMenu();
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        this.atMenu._selected = Math.max((this.atMenu._selected==null?1:this.atMenu._selected) - 1, 0);
        this._scrollAtMenu();
        return;
      }
    }
    // ↑↓ 历史输入回溯（非 @ 菜单状态下）
    if (!this.atMenu.show && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
      const el = document.getElementById('question-input');
      if (!el || document.activeElement !== el) return;
      if (!this._inputHistory) this._inputHistory = [];
      if (this._inputHistory.length === 0) return;
      if (this._historyIdx == null) {
        this._historyIdx = this._inputHistory.length;
        this._savedInput = el.textContent;
      }
      if (e.key === 'ArrowUp') {
        this._historyIdx = Math.max(0, this._historyIdx - 1);
      } else {
        this._historyIdx = Math.min(this._inputHistory.length, this._historyIdx + 1);
      }
      if (this._historyIdx < this._inputHistory.length) {
        el.textContent = this._inputHistory[this._historyIdx];
        // cursor to end
        const r = document.createRange(); r.selectNodeContents(el); r.collapse(false);
        const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
      } else {
        el.textContent = this._savedInput || '';
        this._historyIdx = null;
      }
      e.preventDefault(); return;
    }
    // 用户手动输入时重置回溯位置
    if (e.key.length === 1 || e.key === 'Backspace' || e.key === 'Delete') {
      this._historyIdx = null;
    }
    // / 键聚焦输入框（非编辑状态下）
    if (e.key === '/' && document.activeElement?.tagName !== 'DIV') {
      e.preventDefault();
      const el = document.getElementById('question-input');
      if (el) { el.focus(); }
    }
    // Escape 清上下文表
    if (e.key === 'Escape' && this._contextTable) {
      this._contextTable = ''; e.preventDefault();
    }
  },

  startResizeY(e) {
    const handle = e.target;
    handle.classList.add('active');
    const startY = e.clientY;
    const convEl = handle.previousElementSibling;
    const schemaEl = handle.nextElementSibling;
    const convH = convEl.offsetHeight;
    const schemaH = schemaEl.offsetHeight;
    const total = convH + schemaH;

    const onMove = (ev) => {
      const delta = ev.clientY - startY;
      const newConvH = Math.max(60, Math.min(total - 60, convH + delta));
      convEl.style.flex = 'none';
      convEl.style.height = newConvH + 'px';
      schemaEl.style.flex = 'none';
      schemaEl.style.height = (total - newConvH) + 'px';
    };
    const onUp = () => {
      handle.classList.remove('active');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  },

  startResizeY0(e) {
    const handle = e.target;
    handle.classList.add('active');
    const startY = e.clientY;
    const chatEl = handle.previousElementSibling;
    const controlsEl = handle.nextElementSibling;
    const chatH = chatEl.offsetHeight;
    const controlsH = controlsEl.offsetHeight;
    const total = chatH + controlsH;

    const onMove = (ev) => {
      const delta = ev.clientY - startY;
      const newChatH = Math.max(80, Math.min(total - 30, chatH + delta));
      chatEl.style.height = newChatH + 'px';
      chatEl.style.flex = 'none';
      controlsEl.style.height = (total - newChatH) + 'px';
    };
    const onUp = () => {
      handle.classList.remove('active');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  },

  startResizeY2(e) {
    const handle = e.target;
    handle.classList.add('active');
    const startY = e.clientY;
    const controlsEl = handle.previousElementSibling;
    const inputEl = handle.nextElementSibling;
    const controlsH = controlsEl.offsetHeight;
    const inputH = inputEl.offsetHeight;
    const total = controlsH + inputH;

    const onMove = (ev) => {
      const delta = ev.clientY - startY;
      const newH = Math.max(30, Math.min(total - 40, controlsH + delta));
      controlsEl.style.height = newH + 'px';
      inputEl.style.height = (total - newH) + 'px';
    };
    const onUp = () => {
      handle.classList.remove('active');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  },

  startResize(e, side) {
    const handle = e.target;
    handle.classList.add('active');
    const startX = e.clientX;
    const prop = side === 'leftnav' ? '--leftnav-w' : side === 'sidebar' ? '--sidebar-w' : '--rightbar-w';
    const currentW = parseInt(getComputedStyle(document.documentElement).getPropertyValue(prop));
    const minW = side === 'leftnav' ? 32 : 180;
    const maxW = side === 'leftnav' ? 200 : 500;

    const onMove = (ev) => {
      const delta = side === 'rightbar' ? (startX - ev.clientX) : (ev.clientX - startX);
      const newW = Math.max(minW, Math.min(maxW, currentW + delta));
      document.documentElement.style.setProperty(prop, newW + 'px');
    };
    const onUp = () => {
      handle.classList.remove('active');
      document.removeEventListener('mousemove', onMove);
      document.removeEventListener('mouseup', onUp);
    };
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
  },

  _scrollAtMenu() {
    // 滚动到当前高亮项
    this.$nextTick && this.$nextTick(()=>{
      const items = document.querySelectorAll('#app .modal-overlay > div > div > div');
      if (items.length && this.atMenu._selected >= 0) {
        items[this.atMenu._selected]?.scrollIntoView({block:'nearest'});
      }
    });
  },

  insertAt(name) {
    const pos = this._savedAtPos;
    if (!pos || !pos.node.parentNode) { this.atMenu.show = false; return; }
    const el = document.getElementById('question-input');
    el.focus();
    const text = pos.node.textContent;
    const filter = pos.filter;
    // 删除 @xxx 或 .xxx
    pos.node.textContent = text.slice(0, pos.atIdx) + text.slice(pos.atIdx + filter.length + 1);
    // 插入高亮标签
    const span = document.createElement('span');
    span.textContent = name;
    span.contentEditable = 'false';
    const colors = ['#4f46e5','#0891b2','#059669','#d97706','#dc2626','#7c3aed','#db2777','#2563eb','#65a30d','#ea580c'];
    const ci = (this._chipCount = (this._chipCount||0) + 1) % colors.length;
    span.style.cssText = 'background:'+colors[ci]+'18;color:'+colors[ci]+';padding:1px 5px;border-radius:3px;font-weight:600;font-size:13px;margin:0 2px;vertical-align:middle;display:inline-block;border:1px solid '+colors[ci]+'40;';
    const range = document.createRange();
    range.setStart(pos.node, pos.atIdx);
    range.collapse(true);
    range.insertNode(span);
    const space = document.createTextNode(' ');
    range.setStartAfter(span);
    range.insertNode(space);
    range.setStartAfter(space);
    range.collapse(true);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    this.atMenu.show = false;
    // 只对表名设置上下文
    if (!this.atMenu.columns) this._contextTable = name;
    el.focus();
  },

  /* ---- Actions ---- */

  _getInputText() {
    const el = document.getElementById('question-input');
    return el ? (el.textContent || '').trim() : '';
  },

  async _executeSql(sql) {
    try {
      const resp = await fetch('/api/v1/execute', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ sql })
      });
      const data = await resp.json();
      if (resp.ok && data.columns) {
        this._setResult(data);
        (replaceMode?this.addOrReplace:this.addMessage).call(this, { type:'result', data:finalData||data }, replaceIdx);
      } else {
        this.toast(data.execution_error || data.detail || '执行失败', 'error');
      }
    } catch(e) { this.toast('执行失败: '+e.message, 'error'); }
  },

  _clearInput() {
    const el = document.getElementById('question-input');
    if (el) el.textContent = '';
  },

  _fillInput(text) {
    const el = document.getElementById('question-input');
    if (!el) return;
    el.textContent = text;
    el.focus();
    el.scrollIntoView({behavior:'smooth',block:'center'});
    const range = document.createRange();
    range.selectNodeContents(el);
    range.collapse(false);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  },

  async doQuery(presetQ) {
    const q = presetQ || this._getInputText();
    if (!q || this.executing) return;

    // 手机端自动收起右侧栏，让用户看到查询结果
    if (window.innerWidth < 768 && App.rightbarOpen) {
      App.rightbarOpen = false;
    }

    this.executing = true;
    // 记录输入历史（去重，最多 30 条）
    if (!this._inputHistory) this._inputHistory = [];
    this._inputHistory = this._inputHistory.filter(h => h !== q);
    this._inputHistory.push(q);
    if (this._inputHistory.length > 30) this._inputHistory.shift();
    this._historyIdx = null;
    // 覆盖模式：编辑重查时替换原有问答，不新增消息
    let replaceMode = this._replaceMode;
    const replaceIdx = this._replaceIdx;
    this._replaceMode = false;
    this._replaceIdx = -1;
    // 校验 replaceIdx：必须指向已存在的 result 类型消息
    if (replaceMode && (!this.messages[replaceIdx] || this.messages[replaceIdx].type !== 'result')) {
      replaceMode = false;
    }
    // 如果有上下文表，自动拼到问题前
    const fullQ = this._contextTable ? `[表:${this._contextTable}] ${q}` : q;
    if (replaceMode && replaceIdx > 0) {
      // 覆盖原问题消息
      const qIdx = replaceIdx - 1;
      if (this.messages[qIdx] && this.messages[qIdx].type === 'q') {
        this.messages[qIdx].text = q;
      } else {
        // 结果前没有对应的问题，降级为新增
        replaceMode = false;
        this.addMessage({ type:'q', text:q, context:this._contextTable });
      }
    } else if (!replaceMode) {
      this.addMessage({ type:'q', text:q, context:this._contextTable });
    }
    if (!presetQ) { this._clearInput(); this._contextTable = ''; }
    const stageLabels = { schema:'检索Schema', fewshot:'检索示例', cache:'查询缓存', llm:'AI 生成SQL', validation:'校验SQL', execution:'执行查询', insight:'AI 解读结果', confidence:'置信度评估' };
    const msgIdx = this.addMessage({ type:'loading', stage:'schema', text:'正在检索相关表...' });

    try {
      const body = {
        question: fullQ, dialect: this.opts.dialect, execute: this.opts.execute,
        include_explanation: this.opts.explain, enable_masking: false,
        top_k_schema: 8, top_k_fewshot: 5,
        conversation_id: replaceMode ? null : this.currentConvId,
        prompt_template_id: this.selectedTplId || undefined,
        insight_template_id: this.insightTemplateId || undefined,
      };

      // 使用 SSE 流式端点（60s 超时兜底）
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 60000);
      let resp;
      try {
        resp = await fetch('/api/v1/query/stream', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify(body), signal: ctrl.signal,
        });
      } catch(e) {
        clearTimeout(timer);
        // SSE 不可用时降级到普通查询
        this.messages[msgIdx].text = 'SSE 不可用，降级到普通查询...';
        const t0 = Date.now();
        const fallback = await fetch('/api/v1/query', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) });
        const data = await fallback.json();
        this._lastDurationMs = Date.now() - t0;
        this.messages.splice(msgIdx, 1);
        // 闲聊回复（无 SQL，有 explanation）→ 卡片输出
        if (!data.sql && data.explanation) {
          this.addMessage({ type:'chat', text: data.explanation });
          this.executing = false;
          return;
        }
        if (data.sql) {
          this._setResult(data); this.currentPage = 1;
          (replaceMode?this.addOrReplace:this.addMessage).call(this, { type:'result', data:finalData||data }, replaceIdx);
          await this.loadHistory();
          if (this._pendingFav && data.history_id) {
            const match = this.history.find(e => e.id === data.history_id);
            if (match) { match.favorite = false; await this.toggleFav(match); }
            this._pendingFav = null;
          }
        } else {
          this.addMessage({ type:'error', text: data.detail || '查询失败' });
        }
        this.executing = false; return;
      }
      clearTimeout(timer);

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '', finalData = null;

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue;
          try {
            const evt = JSON.parse(line.slice(6));
            if (evt.stage === 'done') {
              finalData = evt;
            } else if (evt.stage === 'error') {
              this.messages[msgIdx].text = '查询失败: ' + (evt.error || '未知错误');
              this.messages[msgIdx].stage = 'error';
            } else if (stageLabels[evt.stage]) {
              this.messages[msgIdx].stage = evt.stage;
              this.messages[msgIdx].text = stageLabels[evt.stage] + '...';
            } else if (evt.stage === 'think' || evt.stage === 'llm_delta') {
              // 单窗口按 pipeline 阶段聚合：每个阶段一个块（话术行 + 思考链 + 流式输出）
              const m = this.messages[msgIdx];
              if (!m.stages) m.stages = [];
              let blk = null;
              for (let i = 0; i < m.stages.length; i++) {
                if (m.stages[i].id === evt.step) { blk = m.stages[i]; break; }
              }
              if (!blk) {
                blk = { id: evt.step, label: _STAGE_LABELS[evt.step] || ('Step ' + evt.step),
                        lines: [], reasoning: '', text: '' };
                m.stages.push(blk);
              }
              if (evt.stage === 'think') {
                blk.lines.push(evt.text);
                if (blk.lines.length > 40) blk.lines.shift();
              } else {
                if (evt.reasoning) blk.reasoning = (blk.reasoning || '') + evt.reasoning;
                if (evt.text) blk.text = (blk.text || '') + evt.text;
                if (blk.text.length > 6000) blk.text = blk.text.slice(-6000);
                if (blk.reasoning.length > 12000) blk.reasoning = blk.reasoning.slice(-12000);
                m.phase = evt.phase;
                m.text = ({generate:'AI 生成 SQL', fix:'修复 SQL', insight:'AI 解读结果'})[evt.phase] + '...';
              }
              // 递增版本号，触发面板自动滚动到最新（仅当用户停在底部时）
              m.procVersion = (m.procVersion || 0) + 1;
            }
          } catch(e) {}
        }
      }

      // 保留本次思考过程（供结果卡片展开查看 + localStorage 当天存档）
      const thinkStages = this.messages[msgIdx] && this.messages[msgIdx].stages && this.messages[msgIdx].stages.length
        ? this.messages[msgIdx].stages : null;
      this.messages.splice(msgIdx, 1);
      // 兜底：SSE 未正常结束（如手机端连接中断）
      if (!finalData) {
        this.messages.push({ type:'error', text:'查询超时或连接中断，请重试' });
        this.executing = false; return;
      }

      // 替换模式：覆盖旧结果
      if (replaceMode && replaceIdx >= 0 && this.messages[replaceIdx]) {
        this.messages[replaceIdx].type = 'result';
        this.messages[replaceIdx].data = finalData;
        if (thinkStages) this.messages[replaceIdx].thinkStages = thinkStages;
      }

      // 闲聊回复（无 SQL，有 explanation）→ 卡片输出，不走 SQL 结果卡
      if (finalData && !finalData.sql && finalData.explanation) {
        this.addMessage({ type:'chat', text: finalData.explanation });
        if (this.currentConvId) this.loadConversations();
        await this.loadHistory();
        this.executing = false;
        return;
      }

      if (finalData && finalData.sql) {
        if (finalData.conversation_id && !this.currentConvId) {
          this.currentConvId = finalData.conversation_id;
        }
        // 替换模式：更新对话轮次而非新增
        if (replaceMode && this.currentConvId) {
          this._updateConvTurn(finalData.sql);
        }
        this._lastDurationMs = finalData.total_elapsed_ms || 0;
        this._setResult(finalData);
        this.currentPage = 1;
        // Smart chart Y axis: pick first numeric column
        if (finalData.columns && finalData.rows && finalData.rows.length) {
          this.yCol = finalData.columns.findIndex((c,i) => finalData.rows.some(r => typeof r[i] === 'number'));
          if (this.yCol < 0) this.yCol = 1;
          this.xCol = this.yCol === 0 ? 1 : 0;
        }
        if (!replaceMode) {
          const rm = { type:'result', data: finalData };
          if (thinkStages) {
            rm.thinkStages = thinkStages;
            this._saveThinkLog({ question: fullQ, sql: finalData.sql, ts: Date.now(), stages: thinkStages });
          }
          this.addMessage(rm);
        }
        if (this.currentConvId) this.loadConversations();
        await this.loadHistory();
        // 补标记：pipeline 中途点击收藏，现在历史已入库
        if (this._pendingFav && finalData.history_id) {
          const match = this.history.find(e => e.id === finalData.history_id);
          if (match) { match.favorite = false; await this.toggleFav(match); }
          this._pendingFav = null;
        }
      } else {
        this.addMessage({ type:'error', text: '查询未返回有效 SQL' });
      }
    } catch(e) {
      this.messages.splice(msgIdx, 1);
      this.addMessage({ type:'error', text: '网络错误: ' + e.message });
    }
    this.executing = false;
  },

  addOrReplace(msg, replaceIdx) {
    msg.id = Date.now() + Math.random();
    if (replaceIdx >= 0 && this.messages[replaceIdx]) {
      this.messages[replaceIdx] = msg;
    } else {
      this.messages.push(msg);
    }
    setTimeout(() => { const el = document.getElementById('chat'); if (el) el.scrollTop = el.scrollHeight; }, 50);
    return this.messages.length - 1;
  },

  addMessage(msg) {
    msg.id = Date.now() + Math.random();
    msg.time = msg.time || new Date().toISOString();
    this.messages.push(msg);
    setTimeout(() => {
      const el = document.getElementById('chat');
      if (el) el.scrollTop = el.scrollHeight;
    }, 50);
    return this.messages.length - 1;
  },

  /* ---------- 思考过程 localStorage 存档（只保留当天，跨天自动清空） ---------- */
  _thinkLogKey() { return 'octoever_think_log'; },
  _today() {
    const d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0') + '-' + String(d.getDate()).padStart(2,'0');
  },
  _readThinkLog() {
    try {
      const raw = localStorage.getItem(this._thinkLogKey());
      if (!raw) return { date: this._today(), entries: [] };
      const data = JSON.parse(raw);
      if (data.date !== this._today()) return { date: this._today(), entries: [] }; // 跨天自动清理
      return data;
    } catch(e) { return { date: this._today(), entries: [] }; }
  },
  _saveThinkLog(entry) {
    try {
      const data = this._readThinkLog();
      // 压缩超长内容（思考链/输出），防 localStorage 5MB 超限
      const compact = (entry.stages || []).map(b => ({
        id: b.id,
        lines: (b.lines || []).slice(-20),
        reasoning: (b.reasoning || '').slice(-4000),
        text: (b.text || '').slice(-2000),
      }));
      data.entries.unshift({ question: entry.question, sql: entry.sql, ts: entry.ts, stages: compact });
      if (data.entries.length > 30) data.entries = data.entries.slice(0, 30);
      localStorage.setItem(this._thinkLogKey(), JSON.stringify(data));
    } catch(e) {
      // 空间不足则只保留最新一条，避免整个功能失效
      try {
        localStorage.setItem(this._thinkLogKey(), JSON.stringify({ date: this._today(), entries: [entry] }));
      } catch(e2) {}
    }
  },

  /* Conversation */
  async loadConversations() {
    try {
      this.conversations = await fetch('/api/v1/conversations').then(r => r.json());
    } catch(e) {}
  },

  _convCache: {},  // conversation_id → messages[]，切换时保留内存

  async newConversation() {
    try {
      // 保存当前消息到缓存
      const prevId = this.currentConvId || '__welcome__';
      if (this.messages.length) this._convCache[prevId] = [...this.messages];
      const r = await fetch('/api/v1/conversations', { method:'POST' }).then(r => r.json());
      this.currentConvId = r.id;
      this.messages = [];
      this.currentResult = null;
      await this.loadConversations();
    } catch(e) {}
  },

  async switchConversation(id) {
    // 切走前保存当前消息
    const prevId = this.currentConvId || '__welcome__';
    if (this.messages.length) this._convCache[prevId] = [...this.messages];
    // 恢复目标对话
    this.currentConvId = id;
    this.currentResult = null;
    if (this._convCache[id]) {
      this.messages = [...this._convCache[id]];
    } else {
      this.messages = [];
      try {
        const r = await fetch(`/api/v1/conversations/${id}`).then(r => r.json());
        (r.turns || []).forEach(t => {
          this.messages.push({ type:'q', text:t.question, id:Date.now()+Math.random(), time:t.created_at });
          this.messages.push({ type:'result', data: {
            sql: t.sql,
            insight: t.insight || t.key_insight || '',
            followup_questions: t.followup_questions || [],
            analysis_type: t.analysis_type || '',
            executed: t.executed || false,
            columns: t.columns || [],
            rows: t.rows || [], row_count: t.row_count || 0,
            execution_error: t.execution_error || '',
          }, id:Date.now()+Math.random() });
        });
      } catch(e) {}
      // 首次从 API 加载后缓存
      if (this.messages.length) this._convCache[id] = [...this.messages];
    }
    setTimeout(() => { const el = document.getElementById('chat'); if (el) el.scrollTop = el.scrollHeight; }, 100);
  },

  async deleteConversation(id) {
    if (!confirm('确定删除此对话？')) return;
    await fetch(`/api/v1/conversations/${id}`, { method:'DELETE' });
    if (this.currentConvId === id) { this.currentConvId = null; this.messages = []; }
    await this.loadConversations();
  },

  /* Schema */
  // Schema methods moved to query-schema.js

  /* History */
  // History + Favorites methods moved to query-history.js
  // getter must stay here (Vue reactive requires getter at creation time)
  get filteredFavorites() {
    const q = (this.favoriteSearch||'').toLowerCase();
    if (!q) return this.favorites;
    return this.favorites.filter(f =>
      f.name.toLowerCase().includes(q) ||
      f.question.toLowerCase().includes(q) ||
      f.sql.toLowerCase().includes(q)
    );
  },

  // _updateConvTurn kept here (internal helper)

  async _updateConvTurn(newSql) {
    try {
      const r = await fetch('/api/v1/conversations/' + this.currentConvId).then(r=>r.json());
      const turns = r.turns || [];
    } catch(e) {}
  },

  /* Prompt Templates */
  async loadTemplates() {
    try {
      this.templates = await fetch('/api/v1/prompts').then(r => r.json());
    } catch(e) {}
  },

  /* Insight Templates */
  async loadInsightTemplates() {
    try {
      this.insightTemplates = await fetch('/api/v1/insight-templates').then(r => r.json());
    } catch(e) {}
  },

  /* Toast notifications */
  toasts: [],

  toast(text, type='info', duration=3000) {
    const id = Date.now() + Math.random();
    this.toasts.push({ id, text, type });
    setTimeout(() => {
      const idx = this.toasts.findIndex(t => t.id === id);
      if (idx >= 0) this.toasts.splice(idx, 1);
    }, duration);
  },

  /* Parameter templates */
  paramTemplates: JSON.parse(localStorage.getItem('nl2sql-params') || '[]'),

  saveParamTemplate(name, question, sql) {
    const tpl = { name, question, sql, id:Date.now(), createdAt:new Date().toISOString() };
    this.paramTemplates.unshift(tpl);
    if (this.paramTemplates.length > 50) this.paramTemplates.length = 50;
    localStorage.setItem('nl2sql-params', JSON.stringify(this.paramTemplates));
    this.toast('参数模板已保存: ' + name, 'success');
  },

  async formatSql(sql) {
    try {
      const r = await fetch('/api/v1/format-sql', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({sql}) });
      const d = await r.json();
      return d.formatted || sql;
    } catch(e) { return sql; }
  },

  async exportConv(format) {
    if (!this.currentConvId) { this.toast('请先选择对话', 'error'); return; }
    try {
      const r = await fetch(`/api/v1/conversations/${this.currentConvId}`).then(r=>r.json());
      const turns = r.turns || [];
      let content, filename, mime;

      if (format === 'md') {
        let md = `# ${r.title || '对话'}\n\n> 导出时间: ${new Date().toLocaleString()}\n\n`;
        turns.forEach((t,i) => {
          md += `### Q${i+1}: ${t.question}\n\n`;
          md += '```sql\n' + t.sql + '\n```\n\n';
        });
        content = md; filename = `conversation_${r.id}.md`; mime = 'text/markdown';
      } else {
        content = JSON.stringify(r, null, 2); filename = `conversation_${r.id}.json`; mime = 'application/json';
      }

      const blob = new Blob([content], {type: mime});
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a'); a.href = url; a.download = filename; a.click();
      URL.revokeObjectURL(url);
      this.toast(format==='md'?'Markdown 已导出':'JSON 已导出', 'success');
    } catch(e) { this.toast('导出失败', 'error'); }
  },

  resetAll() {
    this.messages = [];
    this.currentResult = null;
    this.currentConvId = null;
    this._contextTable = '';
    this._chipCount = 0;
    this._clearInput();
    this.toast('工作区已重置', 'success');
  },

  deleteParamTemplate(id) {
    this.paramTemplates = this.paramTemplates.filter(t => t.id !== id);
    localStorage.setItem('nl2sql-params', JSON.stringify(this.paramTemplates));
  },

  applyParamTemplate(tpl) {
    this.question = tpl.question;
    this.toast('已加载模板: ' + tpl.name);
  },

  followUp(query) {
    this._fillInput(query);
    this.doQuery();
  },

  async shareResult(data) {
    if (!data) data = this.currentResult;
    if (!data || !data.sql) { this.toast('无数据可分享', 'error'); return; }
    let chartImg = '';
    try { const cs = document.querySelectorAll('canvas'); for (const c of cs) { if (c.width>100&&c.height>100&&c.style.width!=='0px') { chartImg=c.toDataURL('image/png'); break; } } } catch(e) {}
    try {
      const r = await fetch('/api/v1/shares', { method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ question: data.question||'', sql: data.sql, insight: data.insight||'',
          columns: data.columns||[], rows: this._originalRows||data.rows||[], chart_img: chartImg, expire_days: 7 }) });
      if (!r.ok) { this.toast('分享失败: '+r.status, 'error'); return; }
      const d = await r.json();
      const url = location.origin + d.url;
      try { await navigator.clipboard.writeText(url); this.toast('🔗 链接已复制，7天后过期', 'success', 4000); }
      catch(e) { this.toast('链接: ' + url, 'success', 6000); }
    } catch(e) { this.toast('分享失败: ' + e.message, 'error'); }
  },

  async exportReport(data) {
    if (!data) data = this.currentResult;
    if (!data || !data.sql) { this.toast('无数据可导出', 'error'); return; }
    // 捕获当前图表截图（搜索所有 ECharts canvas）
    let chartImg = '';
    try {
      const canvases = document.querySelectorAll('canvas');
      for (const c of canvases) {
        if (c.width > 100 && c.height > 100 && c.style.width !== '0px') {
          chartImg = c.toDataURL('image/png'); break;
        }
      }
    } catch(e) {}
    try {
      const r = await fetch('/api/v1/export-report', { method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ question: data.question||'', sql: data.sql, insight: data.insight||'',
          columns: data.columns||[], rows: this._originalRows||data.rows||[], chart_img: chartImg }) });
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a'); a.href=url; a.download='report.html'; a.click();
      URL.revokeObjectURL(url);
    } catch(e) { this.toast('导出失败', 'error'); }
  },

  async pinToBoard(data) {
    if (!data || !data.sql) {
      this.toast('没有可固定的图表数据', 'error'); return;
    }
    try {
      const boards = await fetch('/api/v1/boards').then(r=>r.json());
      if (!boards || !boards.length) {
        // 自动创建默认看板
        try {
          const b = await fetch('/api/v1/boards', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({name:'我的看板'}) }).then(r=>r.json());
          boards.push(b);
        } catch(e) { this.toast('创建看板失败，请先访问 /board', 'error'); return; }
      }
      const bid = boards[0].id;
      const r = await fetch('/api/v1/boards/'+bid+'/cards', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ question: data.question || '', sql: data.sql,
          chart_type: this.chartType || 'bar', x_col: this.xCol||0, y_col: this.yCol||1, width: 2 })
      });
      if (r.ok) this.toast('📌 已固定到看板', 'success');
      else this.toast('固定失败', 'error');
    } catch(e) { this.toast('固定失败', 'error'); }
  },

  async _executeSavedFav(f) {
    if (this.executing) return;
    this.executing = true;
    this.addMessage({ type:'q', text: f.question });
    const msgIdx = this.addMessage({ type:'loading', stage:'execution', text:'正在执行收藏的 SQL...' });
    try {
      const r = await fetch('/api/v1/execute', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ sql: f.sql })
      });
      const d = await r.json();
      this.messages.splice(msgIdx, 1);
      if (d.columns && d.rows) {
        this._setResult(d);
        this.currentPage = 1;
        this.addMessage({ type:'result', data: Object.assign({}, d, { question: f.question, from_cache: false, insight: d.insight||'', followup_questions: d.followup_questions||[], analysis_type: d.analysis_type||'' }) });
      } else {
        this.addMessage({ type:'error', text: d.execution_error || d.detail || '执行失败' });
      }
    } catch(e) {
      this.messages.splice(msgIdx, 1);
      this.addMessage({ type:'error', text: '执行失败: ' + e.message });
    }
    this.executing = false;
  },

  toggleInsight() {
    this.insightExpanded = !this.insightExpanded;
  },

  copyFormat(fmt) {
    const d = this.currentResult;
    if (!d?.columns) return;
    let text = '';
    if (fmt === 'markdown') {
      text = '| ' + d.columns.join(' | ') + ' |\n| ' + d.columns.map(()=>'---').join(' | ') + ' |\n';
      (d.rows||[]).forEach(r => { text += '| ' + r.map(v => String(v??'').replace(/\|/g,'\\|')).join(' | ') + ' |\n'; });
    } else if (fmt === 'json') {
      text = JSON.stringify((d.rows||[]).map(r => { const obj={}; d.columns.forEach((c,i)=>{obj[c]=r[i];}); return obj; }), null, 2);
    }
    navigator.clipboard.writeText(text).then(() => this.toast('已复制 ' + fmt.toUpperCase(), 'success'));
  },

  /* Export */
  exportCSV() {
    const d = this.currentResult;
    if (!d?.columns) return;
    const BOM = '﻿';
    let csv = BOM + d.columns.join(',') + '\n';
    d.rows.forEach(r => { csv += r.map(v => '"'+String(v??'').replace(/"/g,'""')+'"').join(',') + '\n'; });
    const blob = new Blob([csv], { type:'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = 'query_result.csv'; a.click();
    URL.revokeObjectURL(url);
  },

  async exportXLSX() {
    const d = this.currentResult;
    if (!d?.columns) return;
    const resp = await fetch('/api/v1/export', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ columns:d.columns, rows:d.rows, format:'xlsx' })
    });
    if (!resp.ok) { alert('导出失败'); return; }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = 'query_result.xlsx'; a.click();
    URL.revokeObjectURL(url);
  },
});

console.log('[OctoEver] QueryStore loaded, messages:', QueryStore.messages.length);
window.QueryStore = QueryStore;
