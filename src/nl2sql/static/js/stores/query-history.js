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
      this.favorites = (r.entries || []).filter(e => e.favorite);
    } catch(e) {}
    this.historyLoading = false;
  };

  Q.toggleFav = async function(h) {
    try {
      const wasFav = h.favorite;
      if (!wasFav) {
        await fetch('/api/v1/favorites', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ name: (h.question||'').slice(0,40), question: h.question, sql: h.sql, group: this.favoriteGroupFilter || '默认' })
        });
        await fetch('/api/v1/history/' + h.id + '/favorite', { method:'POST' });
        h.favorite = true;
      } else {
        await fetch('/api/v1/favorites/by-question', {
          method:'DELETE', headers:{'Content-Type':'application/json'},
          body: JSON.stringify({ question: h.question })
        });
        await fetch('/api/v1/history/' + h.id + '/favorite', { method:'POST' });
        h.favorite = false;
      }
      await this.loadFavorites(this.favoriteGroupFilter);
      // 同步历史列表中的收藏状态
      const favQs = new Set((this.favorites||[]).map(f => f.question));
      this.history.forEach(hi => { hi.favorite = favQs.has(hi.question); });
    } catch(e) {}
  };

  Q.loadFavorites = async function(group) {
    try {
      const url = '/api/v1/favorites' + (group ? '?group=' + encodeURIComponent(group) : '');
      const r = await fetch(url).then(r => r.json());
      this.favorites = r.items || [];
      this.favoriteGroups = r.groups || [];
      // 同步：收藏列表 → 历史记录的 favorite 标记
      const favQs = new Set((this.favorites||[]).map(f => f.question));
      (this.history||[]).forEach(h => { h.favorite = favQs.has(h.question); });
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
    try {
      await fetch('/api/v1/favorites/' + id, { method:'DELETE' });
      await this.loadFavorites(this.favoriteGroupFilter);
    } catch(e) {}
  };

  Q.updateFavorite = async function(id, data) {
    try {
      await fetch('/api/v1/favorites/' + id, {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify(data)
      });
      await this.loadFavorites(this.favoriteGroupFilter);
    } catch(e) {}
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
    if (!confirm('确定删除未收藏的历史记录？收藏的不受影响。')) return;
    const toDelete = this.history.filter(h => !h.favorite);
    for (const h of toDelete) {
      await fetch('/api/v1/history/' + h.id, { method:'DELETE' });
    }
    this.history = this.history.filter(h => h.favorite);
    this.favorites = this.history.filter(h => h.favorite);
    this.toast('已清空 ' + toDelete.length + ' 条，收藏保留', 'success');
  };

})(window.QueryStore);
