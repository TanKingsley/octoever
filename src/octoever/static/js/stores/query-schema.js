/* Schema management — extends window.QueryStore */
(function(Q) {
  // Moved from query-store.js: schema loading + profile cache

  // 数据源维度：datasourceId / dbName 缺省时跟随当前选择（this.opts.xxx），
  // 显式传入时（切换数据源/库）加载对应库的 schema
  Q._dsQuery = function() {
    const ds = (this.opts && this.opts.datasourceId) || '';
    const db = (this.opts && this.opts.dbName) || '';
    const names = (this.opts && this.opts.dbNames && this.opts.dbNames.length) ? this.opts.dbNames : [];
    const parts = [];
    if (ds) parts.push('datasource_id=' + encodeURIComponent(ds));
    if (db) parts.push('db_name=' + encodeURIComponent(db));
    if (names.length) parts.push('db_names=' + encodeURIComponent(names.join(',')));
    return parts.length ? '?' + parts.join('&') : '';
  },
  Q.loadSchema = async function(datasourceId, dbName, dbNames) {
    const ds = datasourceId !== undefined ? (datasourceId || '') : (this.opts && this.opts.datasourceId) || '';
    const db = dbName !== undefined ? (dbName || '') : (this.opts && this.opts.dbName) || '';
    const names = dbNames !== undefined ? (dbNames || []) : (this.opts && this.opts.dbNames && this.opts.dbNames.length ? this.opts.dbNames : []);
    console.log('[OctoEver] loadSchema called' + (ds ? ' ds=' + ds : '') + (db ? ' db=' + db : '') + (names.length ? ' dbs=' + names.join(',') : ''));
    this.schemaLoading = true;
    try {
      const parts = [];
      if (ds) parts.push('datasource_id=' + encodeURIComponent(ds));
      if (db) parts.push('db_name=' + encodeURIComponent(db));
      if (names.length) parts.push('db_names=' + encodeURIComponent(names.join(',')));
      const q = parts.length ? '?' + parts.join('&') : '';
      const r = await fetch('/api/v1/schema' + q);
      const data = await r.json();
      this.schema = data.tables || [];
      this._schemaLoaded = true;
    } catch(e) { console.error('[OctoEver] schema load error:', e); }
    this.schemaLoading = false;
  };

  Q.reindexSchema = async function() {
    this.schemaLoading = true;
    try {
      await fetch('/api/v1/schema/index' + this._dsQuery(), { method:'POST' });
      await this.loadSchema();
      this.toast('Schema 索引已重建', 'success');
    } catch(e) { this.toast('重建失败', 'error'); }
    this.schemaLoading = false;
  };

  Q.loadProfiles = async function(tableName) {
    if (!tableName || this.schemaProfiles[tableName]) return;
    try {
      const r = await fetch('/api/v1/schema/profile?table=' + encodeURIComponent(tableName) + (this._dsQuery() ? '&' + this._dsQuery().slice(1) : ''));
      const data = await r.json();
      (data.tables||[]).forEach(t => { this.schemaProfiles[t.name] = t; });
    } catch(e) {}
  };

})(window.QueryStore);
