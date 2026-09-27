/* History + Favorites management — extends window.QueryStore */
(function(Q) {

  Q.loadHotQueries = async function() {
    try { this.hotQueries = await fetch('/api/v1/history/hot?limit=8').then(r=>r.json()); } catch(e) {}
  };

  Q.loadHistory = async function() {
    this.historyLoading = true;
    try {
      const r = await fetch('/api/v1/history?limit=100').then(r => r.json());
      this.history = r.entries || [];
    } catch(e) {}
    this.historyLoading = false;
  };

  Q.toggleFav = async function(h) {
    const wasFav = h.favorite;
    h.favorite = !wasFav;
    try {
      if (!wasFav) {
        await fetch('/api/v1/favorites', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ name: (h.question||'').slice(0,40), question: h.question, sql: h.sql, group: this.favoriteGroupFilter || '默认', insight: h.insight||'', followup_questions: h.followup_questions||[], analysis_type: h.analysis_type||'' })
        });
        await fetch('/api/v1/history/' + h.id + '/favorite', { method:'POST' });
      } else {
        const matches = (this.favorites||[]).filter(f => f.question === h.question);
        for (const fav of matches) {
          fetch('/api/v1/favorites/' + fav.id, { method:'DELETE' }).catch(()=>{});
        }
        this.favorites = (this.favorites||[]).filter(f => f.question !== h.question);
        fetch('/api/v1/history/' + h.id + '/favorite', { method:'POST' }).catch(()=>{});
      }
      // 同步刷新：确保历史 + 收藏列表一致
      await this.loadFavorites(this.favoriteGroupFilter);
      await this.loadHistory();
    } catch(e) {
      h.favorite = wasFav;
    }
  };

  Q.loadFavorites = async function(group) {
    try {
      const url = '/api/v1/favorites' + (group ? '?group=' + encodeURIComponent(group) : '');
      const r = await fetch(url).then(r => r.json());
      this.favorites = r.items || [];
      this.favoriteGroups = r.groups || [];
    } catch(e) {}
  };

  Q.saveFavorite = async function(name, question, sql, group) {
    try {
      const r = await fetch('/api/v1/favorites', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ name, question, sql, group: group||'默认' })
      });
      if (r.ok) {
        this.toast('已收藏 ⭐', 'success');
        await this.loadFavorites(this.favoriteGroupFilter);
      }
    } catch(e) { this.toast('收藏失败', 'error'); }
  };

  Q.deleteFavorite = async function(id) {
    /* 两击删除（原为单击即发 DELETE）：首击只武装（按钮变红 + 「确认删除」），二击才真删。
       键带 `fav:` 前缀 —— 武装键在同一屏上是共享的一个槽，不前缀化会和 conv:/group: 等撞号。
       ⚠️ 收藏没有回收站，删掉即不可恢复；原先这里连失败都是空 catch 静默吞掉。 */
    if (!this.armDelete('fav:' + id)) return;
    let ok = false;
    try { ok = (await fetch('/api/v1/favorites/' + id, { method:'DELETE' })).ok; } catch(e) { ok = false; }
    if (!ok) { this.toast('删除失败', 'error'); return; }
    await this.loadFavorites(this.favoriteGroupFilter);
  };

  Q.updateFavorite = async function(id, data) {
    /* 改收藏的名称 / 分组 / 问答内容。
       🔴 后端这条 `PUT /favorites/{id}` 现在要 **library(40)**（原先完全无门），
       而这里原先只有 `catch` 网络错、**不看 `r.ok`** ⇒ 403 是**完全静默**的：
       回车/选一下分组、列表不变、一句提示都没有 —— 用户看到的就是「改名没反应」。
       成功仍然不弹（列表自己会变，本屏既有口径），**失败必弹**。 */
    let r, d = {};
    try {
      r = await fetch('/api/v1/favorites/' + id, {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify(data)
      });
    } catch(e) {
      this.toast('修改失败：网络错误', 'error');
      return;
    }
    if (!r.ok) {
      try { d = await r.json(); } catch(e) {}
      this.toast('修改失败：' + (r.status === 403 ? '需要编辑及以上权限'
                                              : (d.detail || ('HTTP ' + r.status))), 'error');
      // 失败后重拉列表：界面上那行输入框里还留着用户刚敲的字（`_editFavName`），
      // 不拉一次就变成「看着像改成了、其实没有」。
      await this.loadFavorites(this.favoriteGroupFilter);
      return;
    }
    await this.loadFavorites(this.favoriteGroupFilter);
  };

  Q.publishFavorite = async function(id, published) {
    /* 发布/下架 —— 后端在 `PUT /favorites/{id}/published` 里**顺带**做「入语料 / 出语料」，
       并把结果放在响应的 `corpus` 字段里。🔴 这里必须按 action/reason **分档如实播报**：
       发布（40 级）与收录（60 级）是两档权限，editor 点发布时「已发布」是绿的、语料写入却被跳过
       —— 如果只播一句「已发布」，那次收录失败在界面上就是**静默 no-op**（本批要消灭的正是这个）。
       响应体形状（后端见 routes_crud_userdata.py）：
         ingested / skipped+empty_sql / skipped+syntax_error / skipped+insufficient_permission /
         ingested+indexed:false / ingested+warnings / （下架）removed|none
       ⚠️ 下架**不做**额外武装确认：它是可逆动作（再点一次即重新发布），且原先就是单击。 */
    let r, d = {};
    try {
      r = await fetch('/api/v1/favorites/' + id + '/published', {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ published: !!published })
      });
      try { d = await r.json(); } catch(e) { d = {}; }
    } catch(e) {
      this.toast('发布失败：网络错误', 'error');
      return;
    }
    if (!r.ok) {
      this.toast((d && d.detail) || '发布失败（需要编辑者及以上）', 'error');
      return;
    }
    const c = (d && d.corpus) || {};
    if (!published) {
      this.toast(c.action === 'removed'
        ? '已从问题库下架，并移出语料库'
        : '已从问题库下架', 'success');
    } else if (c.action === 'ingested') {
      if (c.indexed === false) {
        // 条目已进 DB、向量没写进去 ⇒ 能被语料屏看见但没被检索。这是可修复态，必须说出来。
        this.toast('已发布并收录，但向量索引写入失败 —— 请在语料库点「重建索引」', 'error', 8000);
      } else if ((c.warnings || []).length) {
        this.toast('已发布并收录为示例（表/字段未通过校验，已标记「待核」）', 'warn', 6000);
      } else {
        this.toast('已发布并收录为示例 ⭐', 'success');
      }
    } else if (c.reason === 'insufficient_permission') {
      this.toast('已发布到问题库；未收录为示例（收录需要分析师及以上）', 'warn', 6000);
    } else if (c.reason === 'empty_sql') {
      this.toast('已发布到问题库（知识库问答没有 SQL，不作为示例收录）', 'warn', 6000);
    } else if (c.reason === 'syntax_error') {
      this.toast('已发布到问题库；SQL 语法有误，未收录为示例', 'warn', 6000);
    } else {
      this.toast('已发布到问题库 ⭐', 'success');
    }
    await this.loadFavorites(this.favoriteGroupFilter);
  };

  /* ── 语料库（few-shot 示例）管理 ──
     🔴 与 `GET /examples` 同档：读面要 analyst+（60）。所以非 analyst 打开弹窗会 403 ——
     入口的 `App.can('template')` 只是不让人看见一个必然 403 的按钮，不为权限兜底。
     🔴 **成功不发右上角提示**（2026-09-27 用户拍板）：这一屏的三个动作**屏幕本身就是反馈** ——
     删除/补收都直接改列表（删掉那一行立刻消失、补收后多出几条），重建索引的条数就在弹窗标题上。
     多发一条 toast 只是噪音（与 `crawl-no-toast-policy` 同一条判据：**用户据此改变行为才弹**）。
     ⚠️ **失败仍然弹** —— 失败时列表不会变，不弹就是静默 no-op。 */

  Q.loadCorpus = async function() {
    try {
      const r = await fetch('/api/v1/examples');
      if (!r.ok) { this.corpus = []; this.toast('读取语料失败（需要分析师及以上）', 'error'); return; }
      const d = await r.json();
      // 🔴 形状护栏：后端一改形状（包成 `{items: [...]}`），`this.corpus` 就变成一个**对象**，
      //    `list` 的 `|| []` 挡不住它（对象是真值）⇒ v-for 遍历对象属性、界面显示一片**静默**
      //    的空/怪列表。宁可显式判空，也不要一个看起来"加载成功"的假屏。
      this.corpus = Array.isArray(d) ? d : ((d && d.items) || []);
    } catch(e) { this.toast('读取语料失败', 'error'); }
  };

  /* 语料行内编辑的暂存态。⚠️ 放 store 而不是 corpus-panel 的 data：
     那个组件的 `list` **必须**是 `Q.corpus` 的 computed（不能是拷贝，否则「删了行还在」），
     编辑态一旦进了 data，下一个人就会顺手把 `ex.question` 也拷一份 ⇒ 又是同一类
     静默不同步。⚠️ 键名带 `_` 前缀是跟 `Q._editingFav` 的既有先例；模板里只能**成员访问**
     （`Q._editCorpusId`），裸写 `_editCorpusId` 会在运行时编译的 `with(_ctx)` 里直接
     ReferenceError（见 tests/test_portal_templates_compile.py 的裸下划线闸门）。 */
  Q._editCorpusId = '';
  Q._editCorpusQuestion = '';
  Q._editCorpusSql = '';

  Q.startEditCorpus = function(ex) {
    this._editCorpusId = ex.id;
    this._editCorpusQuestion = ex.question || '';
    this._editCorpusSql = ex.sql || '';
  };

  Q.cancelEditCorpus = function() {
    this._editCorpusId = '';
    this._editCorpusQuestion = '';
    this._editCorpusSql = '';
  };

  Q.updateCorpusExample = async function(id, data) {
    /* 保存一条语料的问题/SQL（`PUT /examples/{id}`，analyst+）。
       🔴 **成败都在调用点报**，这里只把结果**返回**：
       - 成功**不能弹 toast** —— 这一屏的既有口径是「成功不弹，因为屏幕自己变了」，但编辑成功后
         屏幕**不会变**（展开区里还是刚敲的字），所以成功要的是**行内**一枚「已保存」（由调用点渲染），
         而不是右上角一句会飘走的话。
       - 失败**必须弹**，且 400 的语法错 detail 要如实透出（列表不变 ⇒ 不弹就是静默 no-op）。
       - `indexed === false` 是**必须重说**的一档：DB 已是新内容、向量还是旧的，而 `retrieve()`
         是从 Chroma 反解内容的、**不读 DB** ⇒ 模型仍在用旧 SQL（「屏幕对、模型错」）。
       返回 `{ok, resp, detail}`。 */
    let r, d = {};
    try {
      r = await fetch('/api/v1/examples/' + encodeURIComponent(id), {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
      });
      try { d = await r.json(); } catch(e) { d = {}; }
    } catch(e) {
      return { ok: false, detail: '网络错误' };
    }
    if (!r.ok) {
      return { ok: false, detail: r.status === 403 ? '需要分析师及以上权限'
                                                  : ((d && d.detail) || ('HTTP ' + r.status)) };
    }
    await this.loadCorpus();
    return { ok: true, resp: d || {} };
  };

  Q.deleteCorpusExample = async function(id) {
    /* 两击删除（键 `corpus:`+id，带前缀 —— 同屏还有 fav:/group: 等武装键，不前缀化会撞号）。
       ⚠️ 删掉即不可恢复：后端会连**向量**一起删（`DELETE /examples/{id}` 已补 remove_example），
       所以这条示例不再被检索 —— 后果比「列表里少一行」重。 */
    if (!this.armDelete('corpus:' + id)) return;
    let r;
    try { r = await fetch('/api/v1/examples/' + id, { method:'DELETE' }); } catch(e) { r = null; }
    if (!r || !r.ok) { this.toast('删除失败', 'error'); return; }
    // 成功不弹提示：那一行会立刻从列表消失，这本身就是反馈（见本段开头的口径）。
    await this.loadCorpus();
  };

  Q.rebuildCorpusIndex = async function() {
    /* 硬重建：删集合 → 全量重灌。这是清掉幽灵向量（绕过索引删掉的、换 embedding 模型后残留的）
       的唯一手段，也是「入库时向量写失败」那条提示指向的修复动作。 */
    if (!this.armDelete('corpus-rebuild')) return;
    let r, d = {};
    try {
      r = await fetch('/api/v1/examples/rebuild-index', { method:'POST' });
      try { d = await r.json(); } catch(e) { d = {}; }
    } catch(e) { this.toast('重建索引失败', 'error'); return; }
    if (!r.ok) { this.toast((d && d.detail) || '重建索引失败', 'error'); return; }
    // 成功不弹提示：重建后条数就在弹窗标题的「共 N 条」里（见本段开头的口径）。
    await this.loadCorpus();
  };

  Q.syncCorpus = async function() {
    /* 补收：把「已发布、但不在语料里」的收藏收进来。存在的唯一理由 —— 入语料只发生在发布那一刻，
       而发布只要 editor+ ⇒「editor 先发布、事后升为 analyst」这条路径没有别的修复手段。
       幂等（后端按 fav: 标签先清后插），重复点不会重复收。 */
    if (!this.armDelete('corpus-sync')) return;
    let r, d = {};
    try {
      r = await fetch('/api/v1/examples/sync', { method:'POST' });
      try { d = await r.json(); } catch(e) { d = {}; }
    } catch(e) { this.toast('补收失败', 'error'); return; }
    if (!r.ok) { this.toast((d && d.detail) || '补收失败', 'error'); return; }
    // 成功不弹提示：收进来的条目会直接出现在列表里（见本段开头的口径）。
    // ⚠️ 已知代价：一条都没得补时屏幕**完全没变化** —— 与「重建索引」同形（它成功时也什么都不变），
    //    用户拍板要的就是这个（宁可静默也不要右上角弹条）。
    await this.loadCorpus();
  };

  Q.deleteHistory = async function(id) {
    await fetch('/api/v1/history/' + id, { method:'DELETE' });
    await this.loadHistory();
  };

  Q.favLastQuery = async function() {
    await this.loadHistory();
    if (!this.history.length) return;
    await this.toggleFav(this.history[0]);
  };

  Q.clearHistory = async function() {
    /* 两击删除（原为原生 confirm）：「收藏的不受影响」这句后果改由按钮的 :title 常驻说明；
       首击只武装，二击才真删。键 'history' 与单条对话的 'conv:'+id 不会互串。 */
    if (!this.armDelete('history')) return;
    const toDelete = this.history.filter(h => !h.favorite);
    for (const h of toDelete) {
      await fetch('/api/v1/history/' + h.id, { method:'DELETE' });
    }
    this.history = this.history.filter(h => h.favorite);
    this.favorites = this.history.filter(h => h.favorite);
    this.toast(I18n.t('toast.history_cleared_keep_favs', '已清空 {n} 条，收藏保留', {n:toDelete.length}), 'success');
  };

})(window.QueryStore);
