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
  // 与 `_dsQuery` **同源同口径**，只是形态不同：POST 端点要的是 body 里的三个键。
  // ⚠️ 两处必须一起改 —— 只改一处 = 有个端点按默认数据源跑（不报错，但结果不是当前库的）。
  Q._dsBody = function() {
    const ds = (this.opts && this.opts.datasourceId) || '';
    const db = (this.opts && this.opts.dbName) || '';
    const names = (this.opts && this.opts.dbNames && this.opts.dbNames.length) ? this.opts.dbNames : [];
    return { datasource_id: ds || null, db_name: db || null, db_names: names.length ? names : null };
  },
  Q.loadSchema = async function(datasourceId, dbName, dbNames) {
    const ds = datasourceId !== undefined ? (datasourceId || '') : (this.opts && this.opts.datasourceId) || '';
    const db = dbName !== undefined ? (dbName || '') : (this.opts && this.opts.dbName) || '';
    const names = dbNames !== undefined ? (dbNames || []) : (this.opts && this.opts.dbNames && this.opts.dbNames.length ? this.opts.dbNames : []);
    console.log('[OctoEver] loadSchema called' + (ds ? ' ds=' + ds : '') + (db ? ' db=' + db : '') + (names.length ? ' dbs=' + names.join(',') : ''));
    this.schemaLoading = true;
    let ok = false;
    try {
      const parts = [];
      if (ds) parts.push('datasource_id=' + encodeURIComponent(ds));
      if (db) parts.push('db_name=' + encodeURIComponent(db));
      if (names.length) parts.push('db_names=' + encodeURIComponent(names.join(',')));
      const q = parts.length ? '?' + parts.join('&') : '';
      const r = await fetch('/api/v1/schema' + q);
      // 🔴 `fetch` 对 4xx/5xx 不抛 ⇒ 不判 `r.ok` 就把「500」当成一份空表清单渲染。
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const data = await r.json();
      this.schema = data.tables || [];
      this._schemaLoaded = true;
      ok = true;
    } catch(e) { console.error('[OctoEver] schema load error:', e); }
    this.schemaLoading = false;
    return ok;
  };

  // 页内反馈：驻足 3 秒自动消失（⛔ toast —— 角落浮层盖住表列表，而且「成没成」正是这屏最要紧
  // 的信息）。先 `clearTimeout` 防"上一条的定时器把这一条提前清掉"。
  Q._schemaNotice = function(text, ok) {
    clearTimeout(this._schemaNoticeTimer);
    this.schemaNotice = text;
    this.schemaNoticeOk = !!ok;
    this._schemaNoticeTimer = setTimeout(() => { this.schemaNotice = ''; }, 3000);
  };

  Q.reindexSchema = async function() {
    this.schemaLoading = true;
    try {
      const r = await fetch('/api/v1/schema/index' + this._dsQuery(), { method:'POST' });
      // 🔴 `fetch` 对 4xx/5xx **不抛**：不判 `r.ok` 的话 500 也会弹「已重建」。
      if (!r.ok) {
        let d = 'HTTP ' + r.status;
        try { const j = await r.json(); if (j && j.detail) d = j.detail; } catch(e) {}
        this._schemaNotice('重建失败：' + d, false);
        this.schemaLoading = false;
        return;
      }
      const j = await r.json().catch(() => ({}));
      await this.loadSchema();
      if (j && j.skipped === 'no-db-selected') {
        this._schemaNotice('没选库，无可重建的表结构', false);
      } else {
        const n = (j && typeof j.indexed_tables === 'number') ? j.indexed_tables : null;
        // 数字取自接口回吐的 `indexed_tables`，⛔ 不拿本地 schema 长度凑（两者可能不是同一份）。
        this._schemaNotice(n === null ? '索引已重建' : ('索引已重建 · ' + n + ' 张表'), true);
      }
    } catch(e) { this._schemaNotice('网络错误，重建失败', false); }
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
