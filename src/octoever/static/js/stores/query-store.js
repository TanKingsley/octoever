/* Query & conversation state */
var reactive = Vue.reactive, ref = Vue.ref, computed = Vue.computed;

/* 元数据库名：存放用户/会话/审批等内部数据，不作为 NL2SQL 问答目标库（勾选列表里置灰打叉） */
var META_DB_NAME = 'octoever_meta';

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

/* RAG 问答独立 stage 标签（qa_mode=rag 时 think/llm_delta 事件的 step 为 rag_* 语义 id，
   与 SQL 管线数字编号解耦——不共用 1/2/3… 词表，RAG 各自连续编号 + 域内词） */
var _RAG_STAGE_LABELS = {
  'rag_ctx':      'Step 1 · 多轮上下文',
  'rag_retrieve': 'Step 2 · 检索文档',
  'rag_generate': 'Step 3 · 生成回答',
  'rag_check':    'Step 4 · 内容自检',
};

/* 🆕 语音输入（2026-10-25）—— 句柄**刻意放在模块作用域**，⛔ 别塞进下面的 `reactive({})`：
   `MediaRecorder` / `MediaStream` / `MutationObserver` 都是宿主对象，进了 reactive 会被
   包成 Proxy（`MediaRecorder.prototype.stop` 在 Proxy 上抛 Illegal invocation），
   而它们**没有一个**需要驱动渲染 —— 需要驱动的是 `recording` / `transcribing` 两个布尔。 */
var REC_MAX_MS = 60000;   // 忘了停的兜底：到点自动停，⛔ 不无限录
var _recMediaRec = null;
var _recChunks = [];
var _recStream = null;
var _recTimer = null;
var _inputObs = null;

var QueryStore = reactive({
  /* Current query */
  question: '',
  executing: false,
  currentResult: null,

  /* 🆕 语音输入（2026-10-25）：数据问答 / RAG 与「智能调度」共用同一个 ASR 侧车，
     同一条"录音 → 16k 单声道 WAV"管线（见 `frontend-agent/src/views/ChatView.vue`
     那段注释，理由逐条相同：侧车只认 16kHz/单声道/PCM16，⛔ 服务端不重采样）。
     🔴 `inputEmpty` = **输入框有没有字**这一件事的镜像：输入框是 contenteditable、
        写入点散在 6 处（打字/清空/回填/历史回溯/@插入/语音追加）⇒ 三态按钮
        （执行中→发送→麦克风）靠它，别改成"每次点之前临时读一下 DOM"：
        那样按钮的**显示**与**行为**会各读一次，中间隔着一次渲染，容易对不上。 */
  recording: false,
  transcribing: false,
  recError: '',
  inputEmpty: true,

  /* 固定到看板（选板弹窗） */
  pinBoardOpen: false, pinBoards: [], pinData: null, pinning: false,

  /* Conversation */
  currentConvId: null,
  conversations: [],

  /* Schema */
  schema: [],
  schemaLoading: false,
  // 表结构面板的页内反馈（⛔ 不走 toast：角落浮层会盖住表列表，且 2.5s 就没影了）
  schemaNotice: '',
  schemaNoticeOk: true,
  schemaProfiles: {},
  // 🆕 字段标注（= 表结构面板「注释」列的自定义来源）：`{table: {column: {description, enum_values, range, role}}}`
  // 🔴 与 `/api/v1/schema` 下发的 `c.comment`（**库里原生** COLUMN_COMMENT）是两回事：
  //    自定义优先，没有才回落原生。没权限读标注（403）⇒ 空表 ⇒ 面板照常显示原生注释。
  annotations: {},
  // 注释编辑弹层（就地改一句话；有它 ⛔ 不去跳「数据源管理 → 目录」那条长路）
  colNoteEdit: null,
  _hoveredTable: null,  // schema hover tooltip
  _schemaLoaded: false,  // schema 是否已成功加载过（区分"真实 0 表"与"尚未加载"）

  /* Hot queries */
  hotQueries: [],

  /* History */
  history: [],
  favorites: [],
  favoriteGroups: [],
  /* 语料库（few-shot 示例）列表 —— 语料弹窗读它。读面要 analyst+（60），
     非 analyst 打开弹窗时后端返回 403、这里保持空数组并弹一条提示。 */
  corpus: [],
  favoriteGroupFilter: '',
  favoriteSearch: '',
  _editingFav: null,
  _editFavName: '',
  _showNewGroup: false,
  _newGroup: '',
  _renamingGroup: null,
  _renameGroupName: '',
  /* 两击武装（删除按钮的「首击点亮 → 二击才删」）—— 门户侧的按钮多数不在组件里，
     而是在 `app.js` 的各组件模板上直接调 `Q.xxx()`，所以**激活状态只能挂在 store 上**，
     否则「首击点亮」没有地方存。语义与 `frontend-crawl/src/utils/arm.js` 的 `useArmConfirm`
     逐条对应（同组件单武装键 / 点别的键自动转移 / 4s 自动撤防 / 第二击返回 true）。
     · 键由调用方命名（`'conv:'+id` / `'group:'+name` / `'history'` …）；**不同来源的 id 必须带前缀**。
     · `app.mixin` 里另有一份同名实现（给组件内的逐行按钮用）—— 改一处要一起改。
     · 4s 计时器放在 `delArmTimer`：撤防必须 `clearTimeout`，否则旧的定时器会把**后来的**武装
       提前掐掉（先点 A 再点 B，A 的 4s 到点时会顺手把 B 撤掉）。
     🔴 名字**故意不带下划线**（本文件上面那批 UI 状态都带）—— 模板里裸写 `_` 开头的标识符会
     运行时 ReferenceError（`with(_ctx)` 的 `has` 挡掉 `_`/'$'… 详见 `app.js` mixin 那条注释）。 */
  delArm: null,
  delArmTimer: null,

  /* 「⇪ 存为业务指标」弹窗的草稿（`null` = 关着）。🔴 **必须在 reactive 字面量里声明**：
     模板读 `Q.metricDraft`，只靠 app.js 里 `Q.metricDraft = null` 赋值不算「声明过」
     —— `tests/test_portal_templates_compile.py` 的 store 键闸门只看 `js/stores/*.js`，
     漏了它首帧就是 `undefined`（弹窗静默不开，而一切测试全绿）。 */
  metricDraft: null,
  /* 「分组」输入框的候选（本空间已有分组，`Q.loadMetricFolders()` 拉一次）。
     只是**建议列表** ⇒ 手填新分组照旧可用；拉取失败就留空，⛔ 不许因此挡保存。 */
  metricFolders: [],

  /** 返回 true = 本次是第二击（确认），调用方应执行删除；false = 第一击仅武装 */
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
    /* 两击删除（原为原生 confirm）：首击武装（按钮变红 + 文字「确认删除」），二击才真删。
       「收藏将移回默认」这句后果改由按钮的 `:title` 常驻说明（见 app.js 的分组 chip）。 */
    if (name === '默认') return;
    if (!this.armDelete('group:' + name)) return;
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
    } catch(e) { this.toast('重命名失败，名称可能已存在', 'error'); }
  },
  historyLoading: false,

  /* Templates */
  templates: [],
  selectedTplId: '',

  /* Insight Templates */
  insightTemplates: [],
  insightTemplateId: '',

  /* Knowledge Bases（RAG 问答选择用） */
  kbs: [],
  kbSelOpen: false,     // 知识库树形下拉展开态
  kbExpanded: {},       // 文件夹展开态 { folder_id: true }

  /* Datasources（空间级多库，切换 SQL 查询目标库） */
  datasources: [],
  datasourceLoading: false,
  databases: [],   // 实例级数据源选中的库列表（「库」下拉）
  dbLoading: false,
  dbSelOpen: false,   // 库多选下拉展开态
  dbSelUp: false,     // 空间不足时向上展开（工具栏在页面中部，靠近底部需翻转）
  _dbSelDraft: [],    // 库多选未应用时的勾选草稿
  _dbSelMenuMaxH: 320, // 下拉动态 max-height（按按钮到视口边缘的可用空间收紧）
  dsSelOpen: false,   // 数据源自定义下拉展开态
  dsSelUp: false,     // 同上：空间不足向上翻转
  _dsSelMenuMaxH: 320,

  /* Options */
  opts: { execute:true, dialect:'SQL', maxRows:100, explain:false, masking: localStorage.getItem('nl2sql_mask')==='1', ontology: localStorage.getItem('nl2sql_ontology')==='1', qaMode: localStorage.getItem('nl2sql_qamode')==='rag' ? 'rag' : 'sql', kbId: '', kbTarget: '' /* ''默认 | kb单库 | folder文件夹 */, datasourceId: '', dbName: '', dbNames: [], asOf: '' },

  /* as-of 时间回溯（crawl 版本快照） */
  versions: [],          // 回溯候选版本列表 [{id, label}]
  asofOpen: false,       // 回溯下拉展开态
  _versionsLoaded: false,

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

  // 本体增强（实验）：逐次查询生效；开关只改提示词与缓存集合，不影响问题本身。
  setOntology(v) {
    this.opts.ontology = !!v;
    localStorage.setItem('nl2sql_ontology', this.opts.ontology ? '1' : '0');
  },

  setQAMode(mode) {
    if (mode !== 'sql' && mode !== 'rag') return;
    this.opts.qaMode = mode;
    localStorage.setItem('nl2sql_qamode', mode);
    this.loadKbs();  // 切换模式都刷新，新增知识库立即可见
  },

  async loadKbs() {
    try {
      const r = await fetch('/api/v1/kb/list');
      const list = await r.json();
      this.kbs = Array.isArray(list) ? list : [];
      const { groups } = this.kbGroups();
      // 保留当前选中（若仍存在），否则回退空（= 默认知识库）；文件夹目标需目录仍存在
      if (this.opts.kbTarget === 'folder' && this.opts.kbId && !groups.some(g => g.id === this.opts.kbId)) {
        this.opts.kbTarget = ''; this.opts.kbId = '';
      } else if (this.opts.kbTarget === 'kb' && this.opts.kbId && !this.kbs.some(k => k.id === this.opts.kbId)) {
        this.opts.kbTarget = ''; this.opts.kbId = '';
      }
      // 展开态清理：仅保留仍存在的文件夹；首次加载默认展开第一个文件夹
      const folderIds = new Set(groups.map(g => g.id));
      Object.keys(this.kbExpanded).forEach(id => { if (!folderIds.has(id)) delete this.kbExpanded[id]; });
      if (groups.length && Object.keys(this.kbExpanded).length === 0) this.kbExpanded[groups[0].id] = true;
    } catch(e) { console.error('加载知识库失败', e); }
  },

  /* ── 知识库树形下拉（文件夹 / 单库 双目标可选） ── */
  kbGroups() {
    // kbs（/kb/list 含 folder_id/folder_name）按 folder_id 聚合成目录组
    const folders = new Map();
    const root = [];
    (this.kbs || []).forEach(k => {
      if (k.folder_id) {
        if (!folders.has(k.folder_id)) folders.set(k.folder_id, { id: k.folder_id, name: k.folder_name || k.folder_id, kbs: [] });
        folders.get(k.folder_id).kbs.push(k);
      } else {
        root.push(k);
      }
    });
    const groups = [...folders.values()];
    const zhSort = (a, b) => (a.name || '').localeCompare(b.name || '', 'zh');
    groups.forEach(g => g.kbs.sort(zhSort));
    root.sort(zhSort);
    return { groups, root };
  },
  kbFolderName(id) {
    const f = this.kbGroups().groups.find(g => g.id === id);
    return f ? f.name : (id || '');
  },
  kbName(id) {
    const k = (this.kbs || []).find(k => k.id === id);
    return k ? k.name : (id || '');
  },
  kbSelLabel() {
    if (this.opts.kbTarget === 'folder') return this.kbFolderName(this.opts.kbId);
    if (this.opts.kbTarget === 'kb') return this.kbName(this.opts.kbId);
    // 空选：RAG = 租户默认库；SQL = 不注入文档上下文
    return this.opts.qaMode === 'rag' ? '默认' : '不使用';
  },
  kbPick(target, id) {
    this.opts.kbTarget = target;
    this.opts.kbId = id;
    this.kbSelOpen = false;
  },
  kbToggleFolder(id) {
    this.kbExpanded[id] = !this.kbExpanded[id];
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
    // 语音那条三态按钮要跟着输入框的"有字/没字"走（见 state 里 `inputEmpty` 注释）
    this.initInputWatch();
    this._syncInputEmpty();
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
    // IME 组词中：键位属于输入法（拼音选字/翻页/回车确认），不触发 @ 菜单、历史回溯等快捷行为
    if (e.isComposing || e.keyCode === 229) return;
    // 历史回溯（↑↓）是**直接写 textContent**、不发 input 事件 ⇒ 挂上兜底观察者
    this.initInputWatch();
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

  onEnter(e) {
    // IME 组词中按回车 = 确认候选，不发送（isComposing，keyCode 229 兜底 Safari/旧浏览器）
    if (e.isComposing || e.keyCode === 229) return;
    if (this.atMenu.show) return;  // @ 菜单回车已由 onKey 处理（插入表名，不发送）
    e.preventDefault();
    this.doQuery();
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
        body: JSON.stringify({ sql, datasource_id: this.opts.datasourceId || undefined, ...this._dbBody() })
      });
      const data = await resp.json();
      if (resp.ok && data.columns) {
        this._setResult(data);
        this.addMessage({ type:'result', data });
      } else {
        this.toast(data.execution_error || data.detail || I18n.t('toast.exec_failed', '执行失败'), 'error');
      }
    } catch(e) { this.toast(I18n.t('toast.exec_failed_msg', '执行失败: {msg}', {msg:e.message}), 'error'); }
  },

  _clearInput() {
    const el = document.getElementById('question-input');
    if (el) el.textContent = '';
    this._syncInputEmpty();
  },

  _fillInput(text) {
    const el = document.getElementById('question-input');
    if (!el) return;
    el.textContent = text;
    this.initInputWatch();
    this._syncInputEmpty();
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
    // 编辑重问：作为新消息发送，追加到对话末尾（替换模式已移除）
    // 如果有上下文表，自动拼到问题前
    const fullQ = this._contextTable ? `[表:${this._contextTable}] ${q}` : q;
    this.addMessage({ type:'q', text:q, context:this._contextTable });
    if (!presetQ) { this._clearInput(); this._contextTable = ''; }
    const stageLabels = { schema:'检索Schema', fewshot:'检索示例', cache:'查询缓存', llm:'AI 生成SQL', validation:'校验SQL', execution:'执行查询', insight:'AI 解读结果', confidence:'置信度评估', rag:'检索业务文档' };
    const isRag = this.opts.qaMode === 'rag';
    const msgIdx = this.addMessage({ type:'loading', rag: isRag, stage: isRag ? 'rag' : 'schema', text: isRag ? '正在检索业务文档...' : '正在检索相关表...' });

    try {
      const body = {
        question: fullQ, dialect: this.opts.dialect, execute: this.opts.execute,
        include_explanation: this.opts.explain, enable_masking: false,
        max_rows: this.opts.maxRows,
        qa_mode: this.opts.qaMode || 'sql',
        ...(this.opts.kbTarget === 'folder' && this.opts.kbId ? { folder_id: this.opts.kbId } : {}),
        ...(this.opts.kbTarget === 'kb' && this.opts.kbId ? { kb_id: this.opts.kbId } : {}),
        ...(this.opts.datasourceId ? { datasource_id: this.opts.datasourceId } : {}),
        ...this._dbBody(),
        ...(this.opts.asOf ? { as_of: this.opts.asOf } : {}),
        ...(this.opts.ontology ? { use_ontology: true } : {}),
        top_k_schema: 8, top_k_fewshot: 5,
        conversation_id: this.currentConvId,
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
        // RAG 问答（无 SQL，有 explanation + sources）→ 知识库问答卡片，来源不落进闲聊卡
        if (!data.sql && data.explanation && this.opts.qaMode === 'rag') {
          this.addMessage({ type:'rag', text: data.explanation, sources: data.sources || [], snippets: data.snippets || [], reliability: data.reliability || null, selfCheck: data.self_check || null, totalElapsedMs: data.total_elapsed_ms || 0 });
          // RAG 也纳入多轮对话：续用后端返回的会话 ID，下一轮携带以启用上下文改写
          if (data.conversation_id && !this.currentConvId) this.currentConvId = data.conversation_id;
          if (this.currentConvId) this.loadConversations();
          await this.loadHistory();
          this.executing = false;
          return;
        }
        // 闲聊回复（无 SQL，有 explanation）→ 卡片输出
        if (!data.sql && data.explanation) {
          this.addMessage({ type:'chat', text: data.explanation });
          this.executing = false;
          return;
        }
        if (data.sql) {
          this._setResult(data); this.currentPage = 1;
          this.addMessage({ type:'result', data: finalData || data });
          await this.loadHistory();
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
            } else if (evt.stage === 'schema' && evt.tables) {
              // O-11：召回内容**当场可见**（只列表名与列数，⛔ 一个字都不展示列名）
              const m = this.messages[msgIdx];
              if (!m.stages) m.stages = [];
              let sblk = null;
              for (let i = 0; i < m.stages.length; i++) if (m.stages[i].id === '1') { sblk = m.stages[i]; break; }
              if (!sblk) {
                sblk = { id: '1', label: _STAGE_LABELS['1'] || 'Step 1', lines: [], reasoning: '', text: '' };
                m.stages.push(sblk);
              }
              const names = evt.tables.map(t => t.table);
              // 顶部摘要要的是**数**，⛔ 不是从话术行里正则抠（话术会改措辞）
              // names 全量带上：面板要做「召回 vs SQL 实际使用」对照（日志话术只列前 6 张，⛔ 不能拿它当数据源）
              m.recall = { n: names.length, degraded: evt.status === 'degraded', names: names };
              const shown = names.slice(0, 8).join('、') + (names.length > 8 ? ' …' : '');
              const tr = evt.trimmed || {};
              // 缺键 = 不知道，⛔ 不画成 0
              const cut = (tr.before || tr.after) ? ('，列 ' + tr.before + '→' + tr.after) : '';
              sblk.lines.push(evt.status === 'degraded'
                ? ('向量检索降级：按全量结构取 ' + names.length + ' 张表' + cut)
                : ('召回 ' + names.length + ' 张表：' + shown + cut));
              m.procVersion = (m.procVersion || 0) + 1;
            } else if (evt.stage === 'validation') {
              // 校验结论**一律记下**（面板第 3 组的状态徽章、「修复前/后 SQL」都靠它）；
              // 下面那段只负责把「降级」这件事说出来。
              const m = this.messages[msgIdx];
              m.valInfo = { status: evt.status || '', errors: evt.errors || [],
                            retries: evt.retries || 0,
                            sql_before: evt.sql_before || '', sql_after: evt.sql_after || '' };
              if (evt.degraded) {
                // O-6：schema 不完整 ⇒ 校验被放宽。⛔ 别只留在后端日志里：
                // 用户看到的「校验通过」必须带上「这次没校验全」。
                const d = evt.degraded;
                m.stage = 'validation';
                m.text = d.reason === 'schema_unavailable'
                  ? '校验SQL...（表结构读取失败，本次只做了语法校验）'
                  : ('校验SQL...（' + ((d.tables || []).length) + ' 张表结构未读到，已放宽校验）');
              }
            } else if (evt.stage === 'prompt') {
              // 🆕 第 5 组「原始完整 Prompt」：后端在**真正调模型之前**发一次两段原文。
              // 只发第一次（多候选共用同一份 prompt）。没走到生成（metric_first/缓存）⇒ 没有此事件。
              this.messages[msgIdx].promptRaw = { system: evt.system || '', user: evt.user || '' };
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
                blk = { id: evt.step, label: _STAGE_LABELS[evt.step] || _RAG_STAGE_LABELS[evt.step] || ('Step ' + evt.step),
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
                m.text = ({generate:'AI 生成 SQL', fix:'修复 SQL', insight:'AI 解读结果', rag_gen:'AI 生成回答'})[evt.phase] + '...';
              }
              // 递增版本号，触发面板自动滚动到最新（仅当用户停在底部时）
              m.procVersion = (m.procVersion || 0) + 1;
            }
          } catch(e) {}
        }
      }

      // 保留本次思考过程（供结果卡片展开查看 + localStorage 当天存档）
      // ⚠️ 这三个 meta 必须在下面 `splice` **之前**取走：消息对象被删掉之后就取不到了。
      const _mm = this.messages[msgIdx] || {};
      const thinkMeta = {
        recall: _mm.recall || null,
        val: _mm.valInfo || null,
        promptRaw: _mm.promptRaw || null,
      };
      const thinkStages = this.messages[msgIdx] && this.messages[msgIdx].stages && this.messages[msgIdx].stages.length
        ? this.messages[msgIdx].stages : null;
      this.messages.splice(msgIdx, 1);
      // 兜底：SSE 未正常结束（如手机端连接中断）
      if (!finalData) {
        this.messages.push({ type:'error', text:'查询超时或连接中断，请重试' });
        this.executing = false; return;
      }

      // RAG 问答：直接渲染知识库问答卡片（含来源），不产生 SQL 轮次/历史。
      if (finalData && this.opts.qaMode === 'rag') {
        const ragMsg = { type:'rag', text: finalData.explanation || '', sources: finalData.sources || [], snippets: finalData.snippets || [], reliability: finalData.reliability || null, selfCheck: finalData.self_check || null, totalElapsedMs: finalData.total_elapsed_ms || 0 };
        this.addMessage(ragMsg);
        // RAG 也纳入多轮对话：续用后端返回的会话 ID，下一轮携带以启用上下文改写
        if (finalData.conversation_id && !this.currentConvId) this.currentConvId = finalData.conversation_id;
        if (this.currentConvId) this.loadConversations();
        this._lastDurationMs = finalData.total_elapsed_ms || 0;
        await this.loadHistory();
        this.executing = false;
        return;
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
        this._lastDurationMs = finalData.total_elapsed_ms || 0;
        this._setResult(finalData);
        this.currentPage = 1;
        // Smart chart Y axis: pick first numeric column
        if (finalData.columns && finalData.rows && finalData.rows.length) {
          this.yCol = finalData.columns.findIndex((c,i) => finalData.rows.some(r => typeof r[i] === 'number'));
          if (this.yCol < 0) this.yCol = 1;
          this.xCol = this.yCol === 0 ? 1 : 0;
        }
        const rm = { type:'result', data: finalData };
        if (thinkStages) {
          rm.thinkStages = thinkStages;
          this._saveThinkLog({ question: fullQ, sql: finalData.sql, ts: Date.now(), stages: thinkStages });
        }
        // meta 与 stages 分开传：召回数/校验结论/原始 Prompt 在**没有 stages** 时也可能有值
        if (thinkMeta.recall || thinkMeta.val || thinkMeta.promptRaw) rm.thinkMeta = thinkMeta;
        this.addMessage(rm);
        if (this.currentConvId) this.loadConversations();
        await this.loadHistory();
      } else {
        this.addMessage({ type:'error', text: '查询未返回有效 SQL' });
      }
    } catch(e) {
      this.messages.splice(msgIdx, 1);
      this.addMessage({ type:'error', text: '网络错误: ' + e.message });
    }
    this.executing = false;
  },

  addMessage(msg) {
    msg.id = Date.now() + Math.random();
    msg.time = msg.time || new Date().toISOString();
    this.messages.push(msg);
    // 50ms 等新卡片进 DOM。发送/追加是**用户此刻的视线焦点**，平滑更顺 —— 而 `#chat` 已经
    // 不带 `scroll-behavior:smooth`（见 app.css 那条注释），所以这里必须**显式**给 smooth。
    setTimeout(() => {
      const el = document.getElementById('chat');
      if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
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
    this._persistConvId();
  },

  _convCache: {},  // conversation_id → messages[]，切换时保留内存

  /* 记住当前会话，刷新后自动恢复；按租户隔离，避免换租户串台 */
  _lastConvKey() { return 'nl2sql_last_conv_' + ((App && App.tenant_id) || 'default'); },
  _lastConvId() { try { return localStorage.getItem(this._lastConvKey()) || ''; } catch(e) { return ''; } },
  _persistConvId() {
    try {
      if (this.currentConvId) localStorage.setItem(this._lastConvKey(), this.currentConvId);
    } catch(e) {}
  },

  /* 数据源：空间级多库，按租户记忆上次选择；切换 = 换库（清会话、schema 跟随）
     库选择器：实例级数据源（db_name 留空）额外列库，选库后 schema/查询跟随该库 */
  _datasourceKey() { return 'nl2sql_datasource_' + ((App && App.tenant_id) || 'default'); },
  _dbKey() { return 'nl2sql_db_' + ((App && App.tenant_id) || 'default') + '_' + (this.opts.datasourceId || ''); },
  _effectiveDatasource() { return this.datasources.find(d => d.id === this.opts.datasourceId) || null; },
  // 时间回溯候选：爬虫版本快照列表（懒加载，首次展开才 fetch）
  async loadVersions() {
    if (this._versionsLoaded) return;
    try {
      const r = await fetch('/api/v1/crawl/versions?limit=50');
      const list = await r.json();
      const arr = Array.isArray(list) ? list : [];
      this.versions = arr.map(v => ({
        id: String(v.id),
        label: `${v.target_table || '?'} · ${v.snapshot_at || ''} · ${v.row_count != null ? v.row_count + '行' : ''}`
      }));
      this._versionsLoaded = true;
    } catch(e) { console.error('加载回溯版本失败', e); this.versions = []; }
  },
  toggleAsof() {
    this.asofOpen = !this.asofOpen;
    if (this.asofOpen) this.loadVersions();
  },
  clearAsof() { this.opts.asOf = ''; },

  async loadDatasources() {
    this.datasourceLoading = true;
    try {
      const r = await fetch('/api/v1/admin/datasources');
      const list = await r.json();
      this.datasources = Array.isArray(list) ? list : [];
      // 恢复上次选择：仍存在则沿用，否则回退默认库
      const saved = localStorage.getItem(this._datasourceKey()) || '';
      if (saved && this.datasources.some(d => d.id === saved)) {
        this.opts.datasourceId = saved;
      } else {
        this.opts.datasourceId = '';
        try { localStorage.removeItem(this._datasourceKey()); } catch(e) {}
      }
    } catch(e) { console.error('加载数据源失败', e); }
    this.datasourceLoading = false;
  },
  async loadDatabases(dsId) {
    const id = dsId || this.opts.datasourceId || '';
    const ds = this.datasources.find(d => d.id === id) || null;
    // 非实例级（带库名）或无数据源 → 无「库」下拉
    if (!ds || (ds.db_name && ds.db_name.trim())) { this.databases = []; this.opts.dbName = ''; this.opts.dbNames = []; return; }
    this.dbLoading = true;
    try {
      const r = await fetch('/api/v1/admin/datasources/' + encodeURIComponent(id) + '/databases');
      const data = await r.json();
      this.databases = Array.isArray(data.databases) ? data.databases : [];
      // 数据源持久化的多库选择优先（过滤掉已删除的库）；1 个并入单库路径，
      // ≥2 个进入多库路径；否则回退 localStorage 上次选的单库
      const persisted = (Array.isArray(ds.db_selection) ? ds.db_selection : []).filter(n => this.databases.includes(n) && !this.dbSelDisabled(n));
      if (persisted.length >= 2) {
        this.opts.dbNames = [...persisted];
        this.opts.dbName = '';
        try { localStorage.removeItem(this._dbKey()); } catch(e) {}
      } else if (persisted.length === 1) {
        this.opts.dbName = persisted[0];
        this.opts.dbNames = [];
        try { localStorage.setItem(this._dbKey(), persisted[0]); } catch(e) {}
      } else {
        this.opts.dbNames = [];
        const saved = localStorage.getItem(this._dbKey()) || '';
        if (saved && this.databases.includes(saved)) {
          this.opts.dbName = saved;
        } else {
          this.opts.dbName = '';
          try { localStorage.removeItem(this._dbKey()); } catch(e) {}
        }
      }
    } catch(e) { console.error('加载数据库列表失败', e); this.databases = []; this.opts.dbName = ''; this.opts.dbNames = []; }
    this.dbLoading = false;
  },
  async switchDatasource(id) {
    this.opts.datasourceId = id || '';
    try { localStorage.setItem(this._datasourceKey(), this.opts.datasourceId); } catch(e) {}
    // 切换数据源 = 换库：清空当前对话与结果，schema 跟随新库
    this.messages = [];
    this.currentResult = null;
    this.currentConvId = null;
    this._convCache = {};
    this.schema = [];
    this.opts.dbName = '';
    this.opts.dbNames = [];
    await this.loadDatabases(id);
    await this.loadSchema(this.opts.datasourceId || undefined, this._activeDbName(), this._activeDbNames());
    this.loadConversations();
  },
  async switchDb(dbName) {
    this.opts.dbName = dbName || '';
    this.opts.dbNames = [];
    try { localStorage.setItem(this._dbKey(), this.opts.dbName); } catch(e) {}
    // 换库 = 换库：清会话与 schema，重新加载该库 schema
    this.messages = [];
    this.currentResult = null;
    this.currentConvId = null;
    this._convCache = {};
    this.schema = [];
    await this.loadSchema(this.opts.datasourceId || undefined, this.opts.dbName || undefined);
    this.loadConversations();
  },

  /* 库多选：活跃选择 / 请求体 / 勾选草稿 / 应用保存 */
  _activeDbName() { return this.opts.dbName || undefined; },
  _activeDbNames() { return (this.opts.dbNames && this.opts.dbNames.length >= 2) ? [...this.opts.dbNames] : undefined; },
  /* 当前查询上下文关联的表数量：已加载过用 Q.schema（实例级多库=全部勾选库合计）；
     加载中/未加载回退健康检查计数，避免首屏闪现 0 或误读真实 0 表 */
  activeTableCount() {
    if (this.schemaLoading || !this._schemaLoaded) return App.health.table_count || 0;
    return (this.schema || []).length;
  },
  /* 当前数据源的方言标签：优先取选中数据源的 db_type，未选则回退健康检查 */
  activeDbDialect() {
    const ds = this._effectiveDatasource();
    return (ds && ds.db_type) ? ds.db_type : (App.health.database_dialect || '数据库');
  },
  _dbBody() {
    const names = this._activeDbNames();
    if (names) return { db_names: names };
    if (this.opts.dbName) return { db_name: this.opts.dbName };
    return {};
  },
  toggleDbSel() {
    if (this.dbSelOpen) { this.closeDbSel(); return; }
    this.openDbSel();
  },
  openDbSel() {
    // 草稿反映当前活跃选择：多库路径（dbNames）或单库路径（dbName）都计入勾选态
    const active = this._activeDbNames() || (this.opts.dbName ? [this.opts.dbName] : []);
    this._dbSelDraft = [...active];
    this.dsSelOpen = false;   // 一次只展开一个下拉
    document.dispatchEvent(new CustomEvent('app-select:open', {detail: null}));  // 收起 app-select 系列
    this._positionDbSel();
    this.dbSelOpen = true;
  },
  closeDbSel() { this.dbSelOpen = false; },
  toggleDsSel() {
    if (this.dsSelOpen) { this.closeDsSel(); return; }
    this.dbSelOpen = false;   // 一次只展开一个下拉
    document.dispatchEvent(new CustomEvent('app-select:open', {detail: null}));  // 收起 app-select 系列
    this._positionDsSel();
    this.dsSelOpen = true;
  },
  closeDsSel() { this.dsSelOpen = false; },
  selectDs(id) { this.closeDsSel(); this.switchDatasource(id); },
  dsSelLabel() {
    const d = this._effectiveDatasource();
    return this.datasourceLoading && !this.datasources.length ? '加载中…' : (d ? d.name : '默认数据库');
  },
  _positionMenu(btnSel) {
    // 工具栏在页面中部：下拉默认向下开，但按钮靠近视口底部时向下会溢出视口，
    // 此时翻转向上开，并把 max-height 收紧到按钮到视口边缘的实际可用空间。
    const btn = document.querySelector(btnSel);
    const vh = window.innerHeight || 600;
    const natural = Math.min(320, vh * 0.55);
    if (!btn) return { up:false, maxH:natural };
    const r = btn.getBoundingClientRect();
    const below = vh - r.bottom;   // 按钮下方剩余空间
    const above = r.top;           // 按钮上方空间
    if (below < natural + 8 && above >= below) {
      return { up:true, maxH:Math.min(320, Math.max(60, above - 8)) };
    }
    return { up:false, maxH:Math.min(320, Math.max(60, below - 8)) };
  },
  _positionDbSel() { const p = this._positionMenu('.db-multi-btn:not(.ds-multi-btn)'); this.dbSelUp = p.up; this._dbSelMenuMaxH = p.maxH; },
  _positionDsSel() { const p = this._positionMenu('.ds-multi-btn'); this.dsSelUp = p.up; this._dsSelMenuMaxH = p.maxH; },
  dbSelDisabled(name) { return name === META_DB_NAME; },   // 元数据库不可作为问答目标库
  toggleDb(name) {
    if (this.dbSelDisabled(name)) return;   // 不可选项不响应点击
    const i = this._dbSelDraft.indexOf(name);
    if (i >= 0) this._dbSelDraft.splice(i, 1);
    else this._dbSelDraft.push(name);
  },
  setDbSelAll() { this._dbSelDraft = [...this.databases].filter(n => !this.dbSelDisabled(n)); },
  setDbSelNone() { this._dbSelDraft = []; },
  dbSelLabel() {
    if (this.opts.dbNames && this.opts.dbNames.length >= 2) return '已选 ' + this.opts.dbNames.length + ' 库';
    if (this.opts.dbName) return this.opts.dbName;
    return '选择数据库';
  },
  async saveDbSelection() {
    const id = this.opts.datasourceId || '';
    if (!id) { this.dbSelOpen = false; return; }
    const sel = [...new Set(this._dbSelDraft)].filter(n => this.databases.includes(n) && !this.dbSelDisabled(n));
    try {
      const r = await fetch('/api/v1/admin/datasources/' + encodeURIComponent(id) + '/database-selection', {
        method: 'PUT', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ db_selection: sel })
      });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        this.toast((d.detail && d.detail[0] && d.detail[0].msg) || (typeof d.detail === 'string' ? d.detail : null) || I18n.t('toast.save_db_sel_failed', '保存库选择失败'), 'error');
        this.dbSelOpen = false;
        return;
      }
      // 应用选中集：1 个并入单库路径，≥2 进入多库路径，空 = 清空选择
      if (sel.length >= 2) { this.opts.dbNames = [...sel]; this.opts.dbName = ''; try { localStorage.removeItem(this._dbKey()); } catch(e) {} }
      else if (sel.length === 1) { this.opts.dbName = sel[0]; this.opts.dbNames = []; try { localStorage.setItem(this._dbKey(), sel[0]); } catch(e) {} }
      else { this.opts.dbName = ''; this.opts.dbNames = []; try { localStorage.removeItem(this._dbKey()); } catch(e) {} }
      this.dbSelOpen = false;
      // 换库组合 = 清会话与 schema，重新加载
      this.messages = [];
      this.currentResult = null;
      this.currentConvId = null;
      this._convCache = {};
      this.schema = [];
      await this.loadSchema(this.opts.datasourceId || undefined, this._activeDbName(), this._activeDbNames());
      this.loadConversations();
      this.toast(sel.length >= 2 ? I18n.t('toast.db_sel_multi', '已选择 {n} 个数据库', {n:sel.length}) : (sel.length === 1 ? I18n.t('toast.db_sel_single', '已选择数据库 {name}', {name:sel[0]}) : I18n.t('toast.db_sel_cleared', '库选择已清空')), 'success');
    } catch(e) { this.toast(I18n.t('toast.save_failed_msg', '保存失败: {msg}', {msg:e.message}), 'error'); this.dbSelOpen = false; }
  },

  /* 页面加载时恢复上次会话：优先 localStorage 记着的，失效则回退最新有内容对话 */
  async resumeLastConversation() {
    try {
      if (!this.conversations.length) await this.loadConversations();
      const list = this.conversations || [];
      const lastId = this._lastConvId();
      if (lastId && list.find(c => c.id === lastId)) {
        await this.switchConversation(lastId);
        return;
      }
      const candidates = list
        .filter(c => (c.turn_count || 0) > 0)
        .sort((a, b) => new Date(b.updated_at || 0) - new Date(a.updated_at || 0));
      if (candidates.length) await this.switchConversation(candidates[0].id);
    } catch(e) {}
  },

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
    this._persistConvId();
    this.currentResult = null;
    if (this._convCache[id]) {
      this.messages = [...this._convCache[id]];
    } else {
      this.messages = [];
      try {
        const r = await fetch(`/api/v1/conversations/${id}`).then(r => r.json());
        (r.turns || []).forEach(t => {
          this.messages.push({ type:'q', text:t.question, id:Date.now()+Math.random(), time:t.created_at });
          if (t.analysis_type === 'meta') {
            // 元数据轮（2026-10-27 起 meta 轮会落库）：卡片正文是**字段表**，说明文字是
            // 一句「「X」表结构（N 个字段）：」，在**在线**渲染里走 `explanation`
            // （拼成 SQL 注释显示，见 `sqlWithExplain`）。
            // 🔴 恢复时⛔ 别把它塞进 `insight`：洞察卡会去解析板块结构，解析不出就弹
            // 「已自动降级为文字模式，请在 Prompt 模板中优化」——把一句表结构说明渲染成
            // 「洞察降级」的样子，看起来像出错了，还默认停在「洞察」tab 而不是表格。
            // 🔴 `sql` 存的是空串（后端刻意不存伪 SQL，否则会被当成上一轮 SQL），别在这里补。
            this.messages.push({ type:'result', data: {
              sql: '',
              explanation: t.insight || t.key_insight || '',
              analysis_type: 'meta',
              executed: true,
              columns: t.columns || [],
              rows: t.rows || [], row_count: t.row_count || 0,
              execution_error: '',
            }, id:Date.now()+Math.random() });
          } else if (t.analysis_type === 'rag') {
            // RAG 轮：重建知识库问答卡（rag_meta 持久化召回证据/片段；旧数据无则仅正文）
            const rm = t.rag_meta || {};
            this.messages.push({ type:'rag', text:t.insight || t.key_insight || '', sources: rm.sources || [], snippets: rm.snippets || [], reliability: rm.reliability || null, selfCheck: rm.self_check || null, totalElapsedMs: 0, id:Date.now()+Math.random() });
          } else {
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
          }
        });
      } catch(e) {}
      // 首次从 API 加载后缓存
      if (this.messages.length) this._convCache[id] = [...this.messages];
    }
    // 定位**瞬时**且**赶在绘制前**（2026-10-27，用户：「每次刷新主页都从上至下把页面下拉，
    // 像在加载，浪费时间」）：
    //   - 原实现 `setTimeout(…, 100)` ⇒ 顶部先被画出来，100ms 后才滚下去；
    //   - 当时 `#chat` 还带 `scroll-behavior:smooth` ⇒ 这次 `scrollTop =` 被 CSS 变成一段动画
    //     ⇒ 就是那条「自上而下被拉一遍」。
    // 现在：nextTick 在消息 patch 完、**同一次绘制之前**把位置钉到底部，用户不会先看到顶部。
    // ⛔ 别改回 setTimeout（会先绘制顶部）；⛔ 也别在这里加 behavior:'smooth'（要的就是瞬跳）。
    Vue.nextTick(() => {
      const el = document.getElementById('chat');
      if (el) el.scrollTop = el.scrollHeight;
    });
  },

  async deleteConversation(id) {
    /* 两击删除（原为原生 confirm）：首击只武装（按钮变红 + 「确认删除」），二击才发 DELETE。
       键带 `conv:` 前缀，避免与分组/历史等其它删除键撞号。 */
    if (!this.armDelete('conv:' + id)) return;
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

  /* Prompt Templates */
  async loadTemplates() {
    try {
      const list = await fetch('/api/v1/prompts').then(r => r.json());
      // 过滤系统辅助模板（chat/meta/rag_default_* 惰性种子化），避免出现在工具栏下拉；
      // 管理后台模板弹窗独立加载 /api/v1/prompts，仍显示并允许编辑
      this.templates = (Array.isArray(list) ? list : []).filter(
        t => !/^(chat|meta|rag)_default_/.test(t.id || ''),
      );
      // 若当前选中项是被过滤掉的系统模板，回退空（= 默认模板）
      if (this.selectedTplId && !this.templates.some(t => t.id === this.selectedTplId)) {
        this.selectedTplId = '';
      }
    } catch(e) {}
  },

  /* Insight Templates */
  async loadInsightTemplates() {
    try {
      this.insightTemplates = await fetch('/api/v1/insight-templates').then(r => r.json());
    } catch(e) {}
  },

  /* Toast notifications —— 右上角轻提示：push 进 toasts 由 <toast-container> 渲染，到点自动消失。
     曾按用户要求整体关闭（toast() 空操作，右上角完全无提示）；P2 打磨恢复为真实实现，
     空文本/纯空白不弹，避免空盒。type 决定配色（success/error/其余 info 用主题色）。 */
  toasts: [],

  toast(text, type='info', duration=3000) {
    if (!text || !String(text).trim()) return;
    const id = Date.now() + '_' + Math.random().toString(36).slice(2, 8);
    this.toasts.push({ id, text, type });
    if (duration > 0) {
      setTimeout(() => {
        const i = this.toasts.findIndex(t => t.id === id);
        if (i >= 0) this.toasts.splice(i, 1);
      }, duration);
    }
  },

  /* Parameter templates */
  paramTemplates: JSON.parse(localStorage.getItem('nl2sql-params') || '[]'),

  saveParamTemplate(name, question, sql) {
    const tpl = { name, question, sql, id:Date.now(), createdAt:new Date().toISOString() };
    this.paramTemplates.unshift(tpl);
    if (this.paramTemplates.length > 50) this.paramTemplates.length = 50;
    localStorage.setItem('nl2sql-params', JSON.stringify(this.paramTemplates));
    this.toast(I18n.t('toast.param_tpl_saved', '参数模板已保存: {name}', {name}), 'success');
  },

  async formatSql(sql) {
    try {
      const r = await fetch('/api/v1/format-sql', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({sql}) });
      const d = await r.json();
      return d.formatted || sql;
    } catch(e) { return sql; }
  },

  async exportConv(format) {
    if (!this.currentConvId) { this.toast(I18n.t('toast.choose_conv_first', '请先选择对话'), 'error'); return; }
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
      this.toast(format==='md' ? I18n.t('toast.exported_md', 'Markdown 已导出') : I18n.t('toast.exported_json', 'JSON 已导出'), 'success');
    } catch(e) { this.toast(I18n.t('toast.export_failed', '导出失败'), 'error'); }
  },

  resetAll() {
    this.messages = [];
    this.currentResult = null;
    this.currentConvId = null;
    this._contextTable = '';
    this._chipCount = 0;
    this._clearInput();
    this.toast(I18n.t('toast.reset_done', '工作区已重置'), 'success');
  },

  deleteParamTemplate(id) {
    this.paramTemplates = this.paramTemplates.filter(t => t.id !== id);
    localStorage.setItem('nl2sql-params', JSON.stringify(this.paramTemplates));
  },

  applyParamTemplate(tpl) {
    this.question = tpl.question;
    this.toast(I18n.t('toast.tpl_loaded', '已加载模板: {name}', {name:tpl.name}));
  },

  followUp(query) {
    this._fillInput(query);
    this.doQuery();
  },

  /* 深链：外部页面（如爬虫任务历史 / 版本快照）以指定表为目标跳入工作台。
     「[表:xxx]」上下文表 + 预设问题，与输入框手选表 + 提问语义一致。 */
  deeplinkTable(table) {
    const q = '查询 ' + table + ' 表的数据';
    this._contextTable = table;
    this._fillInput(q);
    this.doQuery(q);
  },

  async shareResult(data) {
    if (!data) data = this.currentResult;
    if (!data || !data.sql) return;
    let chartImg = '';
    try { const cs = document.querySelectorAll('canvas'); for (const c of cs) { if (c.width>100&&c.height>100&&c.style.width!=='0px') { chartImg=c.toDataURL('image/png'); break; } } } catch(e) {}
    try {
      const r = await fetch('/api/v1/shares', { method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ question: data.question||'', sql: data.sql, insight: data.insight||'',
          columns: data.columns||[], rows: this._originalRows||data.rows||[], chart_img: chartImg, expire_days: 7 }) });
      if (!r.ok) return;
      const d = await r.json();
      const url = location.origin + d.url;
      try { await navigator.clipboard.writeText(url); } catch(e) {}
      // 安静反馈：分享按钮短暂变「已复制」（非 toast）
      try { data._sharedAt = Date.now(); } catch(e) {}
      setTimeout(function(){ try { data._sharedAt = null; } catch(e){} }, 2500);
    } catch(e) { /* 静默 */ }
  },

  async exportReport(data) {
    if (!data) data = this.currentResult;
    if (!data || !data.sql) { this.toast(I18n.t('toast.nothing_to_export', '无数据可导出'), 'error'); return; }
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
    } catch(e) { this.toast(I18n.t('toast.export_failed', '导出失败'), 'error'); }
  },

  _boardLevel(r) { return {super_admin:200,admin:100,analyst:60,editor:40,viewer:20}[r]||0; },
  get canCurate() { return this._boardLevel(localStorage.getItem('nl2sql_role') || 'viewer') >= 40; },  // editor+ 可策展问题库
  _editableBoards(boards) {
    // 看板已有 owner/可见性：只固定到「当前用户可编辑」的看板，避免对他人看板 403
    const _me = localStorage.getItem('nl2sql_user') || '';
    const _role = localStorage.getItem('nl2sql_role') || 'viewer';
    const _level = this._boardLevel;
    return (boards||[]).filter(function(b){
      if (_role==='admin'||_role==='super_admin') return true;
      if (b.owner && b.owner===_me) return true;
      if (!b.owner) return _level(_role) >= 40;   // 历史无主看板：editor+ 可编辑
      return false;
    });
  },
  async openPinPicker(data) {
    if (!data || !data.sql) return;
    let boards = [];
    try { boards = await fetch('/api/v1/boards').then(r=>r.json()); }
    catch(e) { return; }
    const mine = this._editableBoards(boards);
    if (!mine.length) {
      if (this._boardLevel(localStorage.getItem('nl2sql_role') || 'viewer') < 40) return;
      // 无可编辑看板时自动创建默认看板（服务端写入 owner=当前用户）
      try {
        const b = await fetch('/api/v1/boards', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({name:'我的看板'}) }).then(r=>r.json());
        mine.push(b);
      } catch(e) { return; }
    }
    // 只有一块可编辑看板 → 直接固定，不弹选择
    if (mine.length === 1) { await this.confirmPin(mine[0].id, data); return; }
    this.pinData = data;
    this.pinBoards = mine;
    this.pinBoardOpen = true;
  },
  async confirmPin(bid, data) {
    const d = data || this.pinData;
    if (!d || !d.sql || !bid) return;
    this.pinning = true;
    try {
      const r = await fetch('/api/v1/boards/'+bid+'/cards', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ question: d.question || '', sql: d.sql,
          chart_type: this.chartType || 'bar', x_col: this.xCol||0, y_col: this.yCol||1, width: 2 })
      });
      if (r.ok) {
        // 安静反馈：结果卡「固定」按钮短暂变 ✓已固定（非 toast）
        try { d._pinnedAt = Date.now(); } catch(e) {}
        setTimeout(function(){ try { d._pinnedAt = null; } catch(e){} }, 2500);
        this.closePinPicker();
      }
    } catch(e) { /* 失败保持弹窗打开，静默不打扰 */ }
    finally { this.pinning = false; }
  },
  closePinPicker() { this.pinBoardOpen = false; this.pinData = null; this.pinBoards = []; },
  async createBoardAndPin(name) {
    const n = (name || '').trim() || '我的看板';
    this.pinning = true;
    try {
      const b = await fetch('/api/v1/boards', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({name:n}) }).then(r=>r.json());
      const d = this.pinData;
      if (d && d.sql) { await this.confirmPin(b.id, d); }
    } catch(e) { /* 静默 */ }
    finally { this.pinning = false; }
  },

  async _executeSavedFav(f) {
    if (this.executing) return;
    this.executing = true;
    this.addMessage({ type:'q', text: f.question });
    const msgIdx = this.addMessage({ type:'loading', stage:'execution', text:'正在执行收藏的 SQL...' });
    try {
      const r = await fetch('/api/v1/execute', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ sql: f.sql, datasource_id: this.opts.datasourceId || undefined, ...this._dbBody() })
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
    navigator.clipboard.writeText(text).then(() => this.toast(I18n.t('toast.copied', '已复制 {fmt}', {fmt:fmt.toUpperCase()}), 'success'));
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
    if (!resp.ok) { this.toast('导出失败', 'error'); return; }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a'); a.href = url; a.download = 'query_result.xlsx'; a.click();
    URL.revokeObjectURL(url);
  },

  /* ── 🆕 语音输入（2026-10-25）──────────────────────────────────────────────
     与「智能调度」同一条管线：`MediaRecorder` → `decodeAudioData` →
     `OfflineAudioContext(1, …, 16000)`（重采样 + 下混一次做完）→ 手写 44 字节 WAV 头
     → `POST /api/v1/asr`。⛔ 三步都不能省：`MediaRecorder` 只会吐 webm-opus / mp4-aac，
     且设备原生采样率 44.1k/48k 都有，而侧车**只认** 16kHz/单声道/PCM16
     （它刻意"格式不对就 400、绝不重采样"——见 `asr_service.py` §音频格式）。
     ⛔ 也别自己写线性插值重采样：那正是"听起来差不多、识别率悄悄变差"的一类改动。

     🔴 端点用**平台级** `/api/v1/asr`，⛔ 不是 `/api/v1/agent/asr`：
        后者挂着 `require_module("agent")`，只开通数据问答的空间会吃 403
        「模块未开通：智能调度」—— 而麦克风与那个模块毫无关系。 */

  recTitle() {
    if (this.transcribing) return '正在识别…';
    return this.recording ? '点击停止并识别' : '语音输入（点击开始录音）';
  },

  toggleRec() {
    if (this.transcribing) return;
    if (this.recording) { if (_recMediaRec) _recMediaRec.stop(); return; }
    this.startRec();
  },

  async startRec() {
    this.recError = '';
    /* ⚠️ 没有 `getUserMedia` 基本只有一种情况：**非安全上下文** —— 它在
       `http://` 的非 localhost 地址上不存在，而本平台完全可以被局域网 IP 访问
       ⇒ 这句话必须说出来，否则表现是"点了没反应"，用户只会以为按钮坏了。 */
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      this.recError = '这个页面打不开麦克风 —— 浏览器只在 https 或 localhost 下允许录音';
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      this.recError = e && e.name === 'NotAllowedError'
        ? '麦克风权限被拒 —— 在浏览器地址栏放开权限后再试'
        : ('打不开麦克风：' + ((e && e.message) || e));
      return;
    }
    _recStream = stream;
    _recChunks = [];
    _recMediaRec = new MediaRecorder(stream);
    _recMediaRec.ondataavailable = e => { if (e.data && e.data.size) _recChunks.push(e.data); };
    _recMediaRec.onstop = () => this._onRecStopped();
    _recMediaRec.start();
    this.recording = true;
    _recTimer = setTimeout(() => { if (_recMediaRec) _recMediaRec.stop(); }, REC_MAX_MS);
  },

  _stopRecTracks() {
    if (_recStream) {
      for (const t of _recStream.getTracks()) t.stop();
      _recStream = null;
    }
  },

  _onRecStopped() {
    clearTimeout(_recTimer);
    _recTimer = null;
    this.recording = false;
    this._stopRecTracks();
    const rec = _recMediaRec;
    _recMediaRec = null;
    const blob = new Blob(_recChunks, { type: (rec && rec.mimeType) || 'audio/webm' });
    _recChunks = [];
    if (!blob.size) { this.recError = '没录到声音'; return; }
    this._finishRec(blob);
  },

  async _finishRec(blob) {
    this.transcribing = true;
    try {
      const wav = await this.toWav16kMono(blob);
      const d = await this._transcribe(wav);
      const text = ((d && d.text) || '').trim();
      /* 🔴 识别为空是**合法**结果（用户没说话 / 只有环境音），但必须说出来：
         静默什么都不做，用户看到的是"按了没反应"。 */
      if (!text) { this.recError = '这段录音里没识别到内容'; return; }
      // 🔴 **追加**而不是覆盖：用户完全可能先打了一半字、再补一句语音。
      this._appendInput(text);
    } catch (e) {
      // 🔴 显示服务端/侧车那句人话（"录音格式不对"与"语音服务没在运行"处置方向相反）。
      this.recError = '语音识别失败：' + ((e && e.message) || e);
    } finally {
      this.transcribing = false;
    }
  },

  /** POST 一段 WAV。非 2xx 时把后端 `detail` 提炼成 `Error.message`。 */
  async _transcribe(blob) {
    const fd = new FormData();
    fd.append('audio', blob, 'voice.wav');
    const r = await fetch('/api/v1/asr', { method: 'POST', body: fd });
    let d = null;
    try { d = await r.json(); } catch (e) { /* 非 JSON（网关页等）*/ }
    if (!r.ok) {
      throw new Error((d && (d.detail || d.message)) || ('HTTP ' + r.status));
    }
    return d || {};
  },

  /** 任意容器（webm/mp4）→ 16kHz 单声道 PCM16 WAV 的 Blob。 */
  async toWav16kMono(blob) {
    const decoded = await blob.arrayBuffer();
    const ac = new AudioContext();
    let buf;
    try {
      buf = await ac.decodeAudioData(decoded);
    } finally {
      await ac.close();
    }
    const frames = Math.max(1, Math.ceil(buf.duration * 16000));
    // ⚠️ 目标是**单声道**：源若是 2 声道，由 `OfflineAudioContext` 自动下混，
    //    ⛔ 别手写"左右取平均"—— 那是同一个坑的另一个入口。
    const off = new OfflineAudioContext(1, frames, 16000);
    const src = off.createBufferSource();
    src.buffer = buf;
    src.connect(off.destination);
    src.start();
    const rendered = await off.startRendering();
    return new Blob([this._encodeWav(rendered.getChannelData(0))], { type: 'audio/wav' });
  },

  /** float32 [-1,1] → 44 字节头的 PCM16 WAV。 */
  _encodeWav(samples) {
    const n = samples.length;
    const ab = new ArrayBuffer(44 + n * 2);
    const dv = new DataView(ab);
    const tag = (o, str) => { for (let i = 0; i < str.length; i++) dv.setUint8(o + i, str.charCodeAt(i)); };
    tag(0, 'RIFF'); dv.setUint32(4, 36 + n * 2, true); tag(8, 'WAVE');
    tag(12, 'fmt '); dv.setUint32(16, 16, true);
    dv.setUint16(20, 1, true);              // PCM
    dv.setUint16(22, 1, true);              // 单声道
    dv.setUint32(24, 16000, true);          // 采样率
    dv.setUint32(28, 32000, true);          // 字节率 = 16000 × 1 × 2
    dv.setUint16(32, 2, true);              // 块对齐
    dv.setUint16(34, 16, true);             // 位宽
    tag(36, 'data'); dv.setUint32(40, n * 2, true);
    for (let i = 0; i < n; i++) {
      /* 🔴 先钳到 [-1,1] 再乘：解码出来的样本**可以**略微越界，直接 `× 32767`
         会绕回一个反向的大尖峰 —— 那听起来是一声爆音，而不是"稍微过载"。 */
      const v = Math.max(-1, Math.min(1, samples[i]));
      dv.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7fff, true);
    }
    return ab;
  },

  /** 把识别结果**追加**到 contenteditable 输入框尾部（光标移到末尾）。 */
  _appendInput(text) {
    const el = document.getElementById('question-input');
    if (!el) return;
    el.textContent = (el.textContent || '') + text;
    el.focus();
    const range = document.createRange();
    range.selectNodeContents(el);
    range.collapse(false);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    this._syncInputEmpty();
  },

  /** 输入框"有没有字"的镜像 —— 6 个写入点都调它（见 state 里那条注释）。 */
  _syncInputEmpty() {
    const el = document.getElementById('question-input');
    this.inputEmpty = !(el && (el.textContent || '').trim());
  },

  /** 兜底监听：以后新增的写入点（任何 `textContent` 赋值、粘贴、组件插入）
      都会触发 mutation，⛔ 不需要每加一处就记得来改这里。第一次交互时挂上即可。 */
  initInputWatch() {
    const el = document.getElementById('question-input');
    if (!el || _inputObs) return;
    _inputObs = new MutationObserver(() => this._syncInputEmpty());
    _inputObs.observe(el, { childList: true, characterData: true, subtree: true });
    this._syncInputEmpty();
  },
});

/* 全局 Esc：收起库/数据源自定义下拉 */
document.addEventListener('keydown', function (e) {
  if (e.key === 'Escape') { QueryStore.dbSelOpen = false; QueryStore.dsSelOpen = false; }
});

console.log('[OctoEver] QueryStore loaded, messages:', QueryStore.messages.length);
window.QueryStore = QueryStore;
