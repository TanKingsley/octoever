/* @mention autocomplete + input helpers — depends on schema */
export const editorModule = {
  atMenu: { show: false, x: 0, tables: [], filter: '' },
  _contextTable: '',
  _inputFocused: false,
  _savedAtPos: null,
  _chipCount: 0,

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
      if (prefix === '.') {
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
        const table = (this.schema || []).find(function (t) { return t.name.toLowerCase() === tableName.toLowerCase(); });
        if (!table) { this.atMenu.show = false; return; }
        this.atMenu.columns = true;
        this.atMenu.tables = (table.columns || []).filter(function (c) { return c.name.toLowerCase().includes(pos.filter); }).map(function (c) { return { name: c.name, type: c.type, columns: [] }; });
      } else {
        this.atMenu.columns = false;
        this.atMenu.tables = (this.schema || []).filter(function (t) { return t.name.toLowerCase().includes(pos.filter); });
      }
      this.atMenu.show = true;
      this.atMenu.x = Math.min(pos.atIdx * 8, 280);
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
        this.atMenu._selected = Math.min((this.atMenu._selected == null ? -1 : this.atMenu._selected) + 1, this.atMenu.tables.length - 1);
        this._scrollAtMenu();
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        this.atMenu._selected = Math.max((this.atMenu._selected == null ? 1 : this.atMenu._selected) - 1, 0);
        this._scrollAtMenu();
        return;
      }
    }
    if (e.key === '/' && document.activeElement?.tagName !== 'DIV') {
      e.preventDefault();
      const el = document.getElementById('question-input');
      if (el) { el.focus(); }
    }
    if (e.key === 'Escape' && this._contextTable) {
      this._contextTable = ''; e.preventDefault();
    }
  },

  _scrollAtMenu() {
    this.$nextTick && this.$nextTick(() => {
      const items = document.querySelectorAll('#app .modal-overlay > div > div > div');
      if (items.length && this.atMenu._selected >= 0) {
        items[this.atMenu._selected]?.scrollIntoView({ block: 'nearest' });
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
    pos.node.textContent = text.slice(0, pos.atIdx) + text.slice(pos.atIdx + filter.length + 1);
    const span = document.createElement('span');
    span.textContent = name;
    span.contentEditable = 'false';
    const colors = ['#4f46e5', '#0891b2', '#059669', '#d97706', '#dc2626', '#7c3aed', '#db2777', '#2563eb', '#65a30d', '#ea580c'];
    const ci = (this._chipCount = (this._chipCount || 0) + 1) % colors.length;
    span.style.cssText = 'background:' + colors[ci] + '18;color:' + colors[ci] + ';padding:1px 5px;border-radius:3px;font-weight:600;font-size:13px;margin:0 2px;vertical-align:middle;display:inline-block;border:1px solid ' + colors[ci] + '40;';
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
    if (!this.atMenu.columns) this._contextTable = name;
    el.focus();
  },

  _getInputText() {
    const el = document.getElementById('question-input');
    return el ? (el.textContent || '').trim() : '';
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
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    const range = document.createRange();
    range.selectNodeContents(el);
    range.collapse(false);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  },
};
