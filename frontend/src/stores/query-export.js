/* Export / Share / Pin-to-board — depends on currentResult */
export const exportModule = {
  async formatSql(sql) {
    try {
      const r = await fetch('/api/v1/format-sql', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ sql: sql || this.currentResult?.sql || '' })
      });
      const d = await r.json();
      return d.formatted || sql;
    } catch (e) { return sql; }
  },

  async exportConv(format) {
    if (!this.currentConvId) return;
    try {
      const r = await fetch('/api/v1/conversations/' + this.currentConvId);
      const conv = await r.json();
      const lines = [];
      conv.turns?.forEach(t => {
        lines.push('## Q: ' + (t.question || ''));
        if (t.sql) lines.push('```sql\n' + t.sql + '\n```');
        if (t.insight) lines.push(t.insight);
        lines.push('');
      });
      const text = lines.join('\n');
      const blob = new Blob([text], { type: format === 'md' ? 'text/markdown' : 'text/plain' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'conversation.' + (format === 'md' ? 'md' : 'txt');
      a.click();
    } catch (e) { }
  },

  async shareResult(data) {
    try {
      const r = await fetch('/api/v1/shares', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: data.question || this.question || '',
          sql: data.sql || this.currentResult?.sql || '',
          insight: (data.insight || ''),
          columns: data.columns || this.currentResult?.columns || [],
          rows: data.rows || this.currentResult?.rows || [],
          chart_img: data.chart_img || '',
          expire_days: 7
        })
      });
      const d = await r.json();
      const url = window.location.origin + '/share/' + d.id;
      await navigator.clipboard.writeText(url);
      this.toast?.('分享链接已复制', 'success');
    } catch (e) { this.toast?.('分享失败', 'error'); }
  },

  async exportReport(data) {
    try {
      const r = await fetch('/api/v1/export-report', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
      });
      const html = await r.text();
      const w = window.open('', '_blank');
      w.document.write(html);
      w.document.close();
    } catch (e) { this.toast?.('导出失败', 'error'); }
  },

  async pinToBoard(data) {
    try {
      await fetch('/api/v1/boards/' + data.bid + '/cards', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: data.question || this.question || '',
          sql: data.sql || this.currentResult?.sql || '',
          chart_type: data.chart_type || 'bar',
          x_col: data.x_col || 0,
          y_col: data.y_col || 1,
        })
      });
      this.toast?.('已添加到看板', 'success');
    } catch (e) { this.toast?.('添加失败', 'error'); }
  },

  exportCSV() {
    const d = this.currentResult;
    if (!d || !d.columns || !d.rows) return;
    const bom = '﻿';
    const lines = [bom + d.columns.map(c => '"' + String(c).replace(/"/g, '""') + '"').join(',')];
    d.rows.forEach(r => {
      lines.push(r.map(v => {
        const s = v == null ? '' : String(v);
        return '"' + s.replace(/"/g, '""') + '"';
      }).join(','));
    });
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'query_result.csv';
    a.click();
  },
};
