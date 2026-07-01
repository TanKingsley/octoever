/* Schema management — extends window.QueryStore */
(function(Q) {
  // Moved from query-store.js: schema loading + profile cache

  Q.loadSchema = async function() {
    console.log('[OctoEver] loadSchema called');
    this.schemaLoading = true;
    try {
      const r = await fetch('/api/v1/schema');
      const data = await r.json();
      this.schema = data.tables || [];
    } catch(e) { console.error('[OctoEver] schema load error:', e); }
    this.schemaLoading = false;
  };

  Q.reindexSchema = async function() {
    this.schemaLoading = true;
    try {
      await fetch('/api/v1/schema/index', { method:'POST' });
      await this.loadSchema();
      this.toast('Schema 索引已重建', 'success');
    } catch(e) { this.toast('重建失败', 'error'); }
    this.schemaLoading = false;
  };

  Q.loadProfiles = async function(tableName) {
    if (!tableName || this.schemaProfiles[tableName]) return;
    try {
      const r = await fetch('/api/v1/schema/profile?table=' + encodeURIComponent(tableName));
      const data = await r.json();
      (data.tables||[]).forEach(t => { this.schemaProfiles[t.name] = t; });
    } catch(e) {}
  };

})(window.QueryStore);
