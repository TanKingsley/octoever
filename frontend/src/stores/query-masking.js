/* Data masking — depends on currentResult, opts.masking */
export const maskingModule = {
  _originalRows: null,
  _maskedCols: [],

  _setResult(data) {
    this.currentResult = data;
    this._originalRows = (data && data.rows) ? data.rows.map(r => [...r]) : null;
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
      let manualRules = {};
      try { manualRules = await fetch('/api/v1/masking/config').then(r => r.json()); } catch (e) { }
      const flat = {};
      Object.values(manualRules || {}).forEach(tbl => Object.entries(tbl || {}).forEach(([col, rule]) => flat[col] = rule));
      const rules = [
        { name: '手机号', pattern: /^1[3-9]\d{9}$/, mask: v => v.slice(0, 3) + '****' + v.slice(-4) },
        { name: '身份证', pattern: /^\d{17}[\dXx]$/, mask: v => v.slice(0, 6) + '********' + v.slice(-4) },
        { name: '邮箱', pattern: /^[^@]+@[^@]+$/, mask: v => v[0] + '****@' + v.split('@')[1] },
        { name: '银行卡', pattern: /^\d{16,19}$/, mask: v => v.slice(0, 4) + '********' + v.slice(-4) },
        { name: '姓名', pattern: /^[一-龥]{2,4}$/, mask: v => v.length > 2 ? v[0] + '*'.repeat(v.length - 2) + v[v.length - 1] : v[0] + '*' },
      ];
      const cols = this.currentResult.columns;
      this.currentResult.rows = this._originalRows.map(r => r.map((v, ci) => {
        if (v == null) return v;
        const sv = String(v); const col = cols[ci];
        if (flat[col]) { const rl = rules.find(r => r.name === flat[col]); if (rl) return rl.mask(sv); }
        const colL = (col || '').toLowerCase().replace(/_/g, '');
        const kwMap = { phone: 0, mobile: 0, '手机': 0, tel: 0, id_card: 1, 身份证: 1, email: 2, 邮箱: 2, mail: 2, bank_card: 3, 银行卡: 3, name: 4, 姓名: 4 };
        for (const [kw, ri] of Object.entries(kwMap)) { if (colL.includes(kw) && rules[ri].pattern.test(sv)) return rules[ri].mask(sv); }
        for (const rl of rules) { if (rl.pattern.test(sv)) return rl.mask(sv); }
        return v;
      }));
    } else {
      this.currentResult.rows = [...this._originalRows.map(r => [...r])];
    }
    const msg = this.messages.find(m => m.type === 'result' && m.data === this.currentResult);
    if (msg) msg.data.rows = this.currentResult.rows;
    this._maskedCols = this.opts.masking ? this._detectMaskedCols(this.currentResult.columns, this._originalRows, this.currentResult.rows) : [];
  },

  _detectMaskedCols(columns, originalRows, maskedRows) {
    if (!originalRows || !maskedRows || originalRows.length !== maskedRows.length) return [];
    const masked = [];
    for (let ci = 0; ci < columns.length; ci++) {
      for (let ri = 0; ri < Math.min(originalRows.length, 5); ri++) {
        if (originalRows[ri] && maskedRows[ri] && String(originalRows[ri][ci] || '') !== String(maskedRows[ri][ci] || '')) {
          masked.push(columns[ci]); break;
        }
      }
    }
    return masked;
  },
};
