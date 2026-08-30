/* 极简 i18n —— 键值字典 + 回退兜底 + {var} 插值，零依赖、CDN 直接运行。
   设计原则：
   - 默认 zh：字典为空，`t(key, fallback)` 直接返回 fallback（=调用处的中文原文），
     迁移零风险——不改 zh 用户的任何文案。
   - 英文字典只收录「已迁移」的键；未迁移文案仍硬编码中文，属已知后续工作。
   - locale 持久化于 localStorage `nl2sql-locale`，切换后立即生效（无需刷新）。
   - 任何查找失败都回退到 fallback → 最后回退到 key，绝不返回空白/undefined。
   用法：I18n.t('toast.export_failed', '导出失败')                    // 无插值
        I18n.t('toast.param_tpl_saved', '参数模板已保存: {name}', {name}) // 插值
        I18n.setLocale('en')                                          // 切语言 */
var I18n = {
  _dict: { zh: {}, en: {} },

  /* 注册某键的多语言译文（zh 走 fallback 原文，可不注册） */
  add(key, map) {
    for (var l in map) {
      if (!I18n._dict[l]) I18n._dict[l] = {};
      I18n._dict[l][key] = map[l];
    }
  },

  /* 取当前 locale（每次读 localStorage，切语言即时生效） */
  getLocale() { return localStorage.getItem('nl2sql-locale') || 'zh'; },

  /* 切换语言并持久化 */
  setLocale(l) { localStorage.setItem('nl2sql-locale', l); },

  /* 翻译：dict[locale][key] → fallback → key；{name} 占位符用 vars 插值 */
  t(key, fallback, vars) {
    var loc = I18n.getLocale();
    var d = I18n._dict[loc] || {};
    var s = (key in d && d[key] != null) ? d[key] : (fallback != null ? fallback : key);
    if (vars) {
      for (var k in vars) {
        s = s.split('{' + k + '}').join(String(vars[k]));
      }
    }
    return s;
  },
};
window.I18n = I18n;

/* ── 已迁移文案（en 译文；zh 用调用处 fallback 原文，不入字典）── */
I18n.add('toast.exec_failed',                { en: 'Execution failed' });
I18n.add('toast.exec_failed_msg',            { en: 'Execution failed: {msg}' });
I18n.add('toast.save_db_sel_failed',         { en: 'Failed to save database selection' });
I18n.add('toast.db_sel_multi',               { en: 'Selected {n} databases' });
I18n.add('toast.db_sel_single',              { en: 'Selected database {name}' });
I18n.add('toast.db_sel_cleared',             { en: 'Database selection cleared' });
I18n.add('toast.save_failed_msg',            { en: 'Save failed: {msg}' });
I18n.add('toast.param_tpl_saved',            { en: 'Parameter template saved: {name}' });
I18n.add('toast.choose_conv_first',          { en: 'Please select a conversation first' });
I18n.add('toast.exported_md',                { en: 'Markdown exported' });
I18n.add('toast.exported_json',              { en: 'JSON exported' });
I18n.add('toast.export_failed',              { en: 'Export failed' });
I18n.add('toast.reset_done',                 { en: 'Workspace reset' });
I18n.add('toast.tpl_loaded',                 { en: 'Template loaded: {name}' });
I18n.add('toast.nothing_to_export',          { en: 'Nothing to export' });
I18n.add('toast.copied',                     { en: 'Copied {fmt}' });
I18n.add('toast.history_cleared_keep_favs',  { en: 'Cleared {n} items, favorites kept' });
