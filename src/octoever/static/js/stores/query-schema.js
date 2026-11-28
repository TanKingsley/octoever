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

  // ── 字段注释（表结构面板那一列）──────────────────────────────────────
  // 读的是**字段标注**（P0-4）：`{table: {column: {description, enum_values, range, role}}}`。
  // 🔴 403（角色没有 `masking_config`）⇒ 当成「没有标注」，⛔ 不弹错：这一列对只读用户
  //    应该照常显示库里原生的 COLUMN_COMMENT，而不是变成一片红。
  Q.loadAnnotations = async function() {
    try {
      const r = await fetch('/api/v1/column-annotations');
      if (!r.ok) { this.annotations = {}; return; }
      const j = await r.json();
      this.annotations = (j && typeof j === 'object' && !Array.isArray(j)) ? j : {};
    } catch (e) { this.annotations = {}; }
  };

  Q._annOf = function(table, column) {
    const t = this.annotations[table] || {};
    return t[column] || null;
  };

  // 注释的展示值：**自定义标注优先**，回落库里原生注释；两样都没有 ⇒ 空串（模板画「—」）。
  // ⚠️ 「有没有自定义」要单独给（`own`），界面靠它分色 —— 把两者混成一个字符串，
  //    用户就分不出「这句是我写的」还是「这句是数据库里本来就有的」。
  Q.colNoteOf = function(t, c) {
    const a = this._annOf(t && t.name, c && c.name);
    const own = (a && a.description) ? String(a.description) : '';
    const db = (c && c.comment) ? String(c.comment) : '';
    return { own, db, text: own || db };
  };

  Q.colNoteTitle = function(t, c) {
    const n = this.colNoteOf(t, c);
    if (n.own) return '自定义注释：' + n.own + (n.db ? '（库里：' + n.db + '）' : '');
    if (n.db) return '点击编辑（当前是库里的注释：' + n.db + '）';
    return '点击添加注释';
  };

  Q.openColNote = function(t, c) {
    const n = this.colNoteOf(t, c);
    // 草稿从**自定义**那句起（没有就用库里的），用户可以照着改
    this.colNoteEdit = { table: t.name, column: c.name, draft: n.own || n.db || '', db: n.db, saving: false, error: '' };
  };

  Q.closeColNote = function() { this.colNoteEdit = null; };

  Q.saveColNote = async function() {
    const e = this.colNoteEdit;
    if (!e || e.saving) return;
    e.saving = true; e.error = '';
    const cur = this._annOf(e.table, e.column) || {};
    // 🔴 只改 description，**其余三项原样回传**：接口是「整条标注覆盖」语义，
    //    不回传等于把枚举/值域/角色一起清掉（用户不会想到「改个注释把枚举删了」）。
    //    三项全空时接口按「清除」处理 ⇒ 清空描述=回到库里注释，这正是期望行为。
    try {
      const r = await fetch('/api/v1/column-annotations', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          table: e.table, column: e.column,
          description: (e.draft || '').trim() || null,
          enum_values: cur.enum_values || null,
          range: cur.range || null,
          role: cur.role || null,
        }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) {
        // 保存失败**留在弹层里**（写清楚原因）——静默关闭 = 看起来保存成功了
        e.error = (j && j.detail) ? String(j.detail) : ('HTTP ' + r.status);
        e.saving = false;
        return;
      }
      if (!this.annotations[e.table]) this.annotations[e.table] = {};
      if (j && j.annotation) this.annotations[e.table][e.column] = j.annotation;
      else delete this.annotations[e.table][e.column];
      this.colNoteEdit = null;
    } catch (err) {
      e.error = '网络错误：' + ((err && err.message) ? err.message : err);
      e.saving = false;
    }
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
