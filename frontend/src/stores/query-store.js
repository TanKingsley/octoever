/* ============================================================
   QueryStore — 聚合入口，各模块已拆分到独立文件。
   模块间通过 this 访问共享状态（同一个 reactive 对象）。
   ============================================================ */

import { reactive } from 'vue'

/* ---- 独立模块 ---- */
import { maskingModule } from './query-masking.js'
import { resizeModule } from './query-resize.js'
import { favoritesModule } from './query-favorites.js'
import { templatesModule } from './query-templates.js'
import { editorModule } from './query-editor.js'
import { exportModule } from './query-export.js'

export const QueryStore = reactive({
  /* ========== Core state ========== */
  question: '',
  executing: false,
  currentResult: null,
  currentConvId: null,
  conversations: [],
  messages: [],
  history: [],
  historyLoading: false,
  hotQueries: [],
  _histSearch: '',

  /* ========== Schema ========== */
  schema: [],
  schemaLoading: false,
  schemaProfiles: {},
  _hoveredTable: null,

  /* ========== Options ========== */
  opts: { execute: true, dialect: 'SQL', maxRows: 100, explain: false, masking: localStorage.getItem('nl2sql_mask') === '1' },

  /* ========== Result display ========== */
  insightExpanded: true,
  pageSize: 20,
  currentPage: 1,
  chartType: 'bar',
  xCol: 0,
  yCol: 1,
  _lastDurationMs: 0,
  _replaceMode: false,
  _replaceIdx: -1,

  /* ========== Parameter templates (localStorage) ========== */
  paramTemplates: JSON.parse(localStorage.getItem('nl2sql-params') || '[]'),

  get _histFiltered() {
    const q = (this._histSearch || '').toLowerCase();
    if (!q) return this.history;
    return this.history.filter(h => h.question.toLowerCase().includes(q) || h.sql.toLowerCase().includes(q));
  },

  /* ========== Toast ========== */
  toasts: [],
  toast(text, type = 'info', duration = 3000) {
    const id = Date.now();
    this.toasts.push({ id, text, type });
    setTimeout(() => {
      const idx = this.toasts.findIndex(t => t.id === id);
      if (idx >= 0) this.toasts.splice(idx, 1);
    }, duration);
  },

  /* ========== Query pipeline ========== */
  async _executeSql(sql) {
    try {
      const resp = await fetch('/api/v1/execute', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sql })
      });
      const data = await resp.json();
      if (resp.ok && data.columns) {
        this._setResult(data);
      } else {
        this.toast(data.execution_error || data.detail || '执行失败', 'error');
      }
    } catch (e) { this.toast('执行失败: ' + e.message, 'error'); }
  },

  resetAll() {
    this.messages = [];
    this.currentResult = null;
    this.question = '';
    this._contextTable = '';
    this._replaceMode = false;
    this._replaceIdx = -1;
  },

  toggleInsight() { this.insightExpanded = !this.insightExpanded; },

  copyFormat(fmt) {
    const d = this.currentResult;
    if (!d) return;
    let text = '';
    if (fmt === 'markdown') {
      text = '| ' + (d.columns || []).join(' | ') + ' |\n| ' + d.columns.map(() => '---').join(' | ') + ' |\n';
      (d.rows || []).forEach(r => { text += '| ' + r.map(v => v == null ? '' : String(v)).join(' | ') + ' |\n'; });
    } else if (fmt === 'json') {
      text = JSON.stringify(d.rows || [], null, 2);
    } else {
      text = (d.rows || []).map(r => r.join('\t')).join('\n');
    }
    navigator.clipboard.writeText(text).then(() => this.toast('已复制', 'success'));
  },

  async doQuery(presetQ) {
    const q = presetQ || this._getInputText();
    if (!q || this.executing) return;

    this.executing = true;
    let replaceMode = this._replaceMode;
    const replaceIdx = this._replaceIdx;
    this._replaceMode = false;
    this._replaceIdx = -1;
    if (replaceMode && (!this.messages[replaceIdx] || this.messages[replaceIdx].type !== 'result')) {
      replaceMode = false;
    }
    const fullQ = this._contextTable ? `[表:${this._contextTable}] ${q}` : q;
    if (replaceMode && replaceIdx > 0) {
      const qIdx = replaceIdx - 1;
      if (this.messages[qIdx] && this.messages[qIdx].type === 'q') {
        this.messages[qIdx].text = q;
      } else {
        replaceMode = false;
        this.addMessage({ type: 'q', text: q, context: this._contextTable });
      }
    } else if (!replaceMode) {
      this.addMessage({ type: 'q', text: q, context: this._contextTable });
    }
    if (!presetQ) { this._clearInput(); this._contextTable = ''; }
    const stageLabels = { schema: '检索Schema', fewshot: '检索示例', cache: '查询缓存', llm: 'AI 生成SQL', validation: '校验SQL', execution: '执行查询', insight: 'AI 解读结果' };
    const msgIdx = this.addMessage({ type: 'loading', stage: 'schema', text: '正在检索相关表...' });

    try {
      const body = {
        question: fullQ, dialect: this.opts.dialect, execute: this.opts.execute,
        include_explanation: this.opts.explain, enable_masking: false,
        top_k_schema: 8, top_k_fewshot: 5,
        conversation_id: replaceMode ? null : this.currentConvId,
        prompt_template_id: this.selectedTplId || undefined,
        insight_template_id: this.insightTemplateId || undefined,
      };

      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 60000);
      let resp;
      try {
        resp = await fetch('/api/v1/query/stream', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body), signal: ctrl.signal,
        });
      } catch (e) {
        clearTimeout(timer);
        this.messages[msgIdx].text = 'SSE 不可用，降级到普通查询...';
        const t0 = Date.now();
        const fallback = await fetch('/api/v1/query', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        const data = await fallback.json();
        this._lastDurationMs = Date.now() - t0;
        this.messages.splice(msgIdx, 1);
        if (data.sql) {
          this._setResult(data); this.currentPage = 1;
          (replaceMode ? this.addOrReplace : this.addMessage).call(this, { type: 'result', data: data }, replaceIdx);
        } else {
          this.addMessage({ type: 'error', text: data.detail || '查询失败' });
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
            }
          } catch (e) { }
        }
      }

      this.messages.splice(msgIdx, 1);

      if (replaceMode && replaceIdx >= 0 && this.messages[replaceIdx]) {
        this.messages[replaceIdx].type = 'result';
        this.messages[replaceIdx].data = finalData;
      }

      if (finalData && finalData.sql) {
        if (finalData.conversation_id && !this.currentConvId) {
          this.currentConvId = finalData.conversation_id;
        }
        if (replaceMode && this.currentConvId) {
          this._updateConvTurn(finalData.sql);
        }
        this._lastDurationMs = finalData.total_elapsed_ms || 0;
        this._setResult(finalData);
        this.currentPage = 1;
        if (!finalData.sql && finalData.explanation) {
          this.addMessage({ type: 'chat', text: finalData.explanation });
          if (this.currentConvId) this.loadConversations();
          this.loadHistory();
          this.executing = false;
          return;
        }
        if (finalData.columns && finalData.rows && finalData.rows.length) {
          this.yCol = finalData.columns.findIndex((c, i) => finalData.rows.some(r => typeof r[i] === 'number'));
          if (this.yCol < 0) this.yCol = 1;
          this.xCol = this.yCol === 0 ? 1 : 0;
        }
        if (!replaceMode) this.addMessage({ type: 'result', data: finalData });
        if (this.currentConvId) this.loadConversations();
        this.loadHistory();
      } else {
        this.addMessage({ type: 'error', text: '查询未返回有效 SQL' });
      }
    } catch (e) {
      this.messages.splice(msgIdx, 1);
      this.addMessage({ type: 'error', text: '网络错误: ' + e.message });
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
    this.messages.push(msg);
    setTimeout(() => {
      const el = document.getElementById('chat');
      if (el) el.scrollTop = el.scrollHeight;
    }, 50);
    return this.messages.length - 1;
  },

  /* ========== Conversation ========== */
  _convCache: {},

  async loadConversations() {
    try { this.conversations = await fetch('/api/v1/conversations').then(r => r.json()); } catch (e) { }
  },

  async newConversation() {
    try {
      const prevId = this.currentConvId;
      if (this.messages.length && prevId) this._convCache[prevId] = [...this.messages];
      const r = await fetch('/api/v1/conversations', { method: 'POST' }).then(r => r.json());
      this.currentConvId = r.id;
      this.messages = [];
      this.currentResult = null;
      await this.loadConversations();
    } catch (e) { }
  },

  async switchConversation(id) {
    const prevId = this.currentConvId;
    if (this.messages.length && prevId) this._convCache[prevId] = [...this.messages];
    this.currentConvId = id;
    this.messages = [];
    this.currentResult = null;
    if (this._convCache[id]) {
      this.messages = [...this._convCache[id]];
      setTimeout(() => { const el = document.getElementById('chat'); if (el) el.scrollTop = el.scrollHeight; }, 100);
      return;
    }
    try {
      const r = await fetch(`/api/v1/conversations/${id}`).then(r => r.json());
      (r.turns || []).forEach(t => {
        this.messages.push({ type: 'q', text: t.question, id: Date.now() + Math.random() });
        this.messages.push({ type: 'hist-sql', sql: t.sql, date: t.created_at, id: Date.now() + Math.random() });
      });
      setTimeout(() => { const el = document.getElementById('chat'); if (el) el.scrollTop = el.scrollHeight; }, 100);
    } catch (e) { }
  },

  async deleteConversation(id) {
    if (!confirm('确定删除此对话？')) return;
    await fetch(`/api/v1/conversations/${id}`, { method: 'DELETE' });
    if (this.currentConvId === id) { this.currentConvId = null; this.messages = []; }
    await this.loadConversations();
  },

  async _updateConvTurn(newSql) {
    if (!this.currentConvId) return;
    try {
      await fetch(`/api/v1/conversations/${this.currentConvId}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sql: newSql })
      });
    } catch (e) { }
  },

  /* ========== Schema ========== */
  async loadSchema() {
    this.schemaLoading = true;
    try {
      const r = await fetch('/api/v1/schema');
      const data = await r.json();
      this.schema = data.tables || [];
    } catch (e) { }
    this.schemaLoading = false;
  },

  async reindexSchema() {
    this.schemaLoading = true;
    try {
      await fetch('/api/v1/schema/index', { method: 'POST' });
      await this.loadSchema();
      this.toast('Schema 索引已重建', 'success');
    } catch (e) { this.toast('重建失败', 'error'); }
    this.schemaLoading = false;
  },

  async loadProfiles(tableName) {
    try {
      const r = await fetch('/api/v1/schema/profile?table=' + encodeURIComponent(tableName));
      const data = await r.json();
      this.schemaProfiles[tableName] = data;
    } catch (e) { }
  },

  /* ========== History ========== */
  async loadHistory() {
    this.historyLoading = true;
    try {
      this.history = await fetch('/api/v1/history?limit=200').then(r => r.json());
    } catch (e) { }
    this.historyLoading = false;
  },

  async toggleFav(h) {
    try {
      const r = await fetch(`/api/v1/history/${h.id}/favorite`, { method: 'POST' });
      const d = await r.json();
      h.favorite = d.favorite;
    } catch (e) { }
  },

  async deleteHistory(id) {
    try {
      await fetch(`/api/v1/history/${id}`, { method: 'DELETE' });
      this.history = this.history.filter(h => h.id !== id);
    } catch (e) { }
  },

  async clearHistory() {
    if (!confirm('确定清空所有查询历史？此操作不可撤销。')) return;
    try {
      const r = await fetch('/api/v1/history', { method: 'DELETE' });
      const d = await r.json();
      this.history = [];
      this.toast(`已清空 ${d.cleared || 0} 条历史`, 'success');
    } catch (e) { this.toast('清空失败', 'error'); }
  },
});

/* ---- 合并独立模块到 QueryStore ---- */
Object.assign(QueryStore,
  maskingModule,
  resizeModule,
  favoritesModule,
  templatesModule,
  editorModule,
  exportModule
);
