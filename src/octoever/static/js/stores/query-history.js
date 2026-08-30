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

  Q.publishFavorite = async function(id, published) {
    try {
      const r = await fetch('/api/v1/favorites/' + id + '/published', {
        method:'PUT', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ published: !!published })
      });
      if (r.ok) {
        this.toast(published ? '已发布到问题库 ⭐' : '已从问题库下架', 'success');
        await this.loadFavorites(this.favoriteGroupFilter);
      } else {
        this.toast('发布失败（需要编辑者及以上）', 'error');
      }
    } catch(e) { this.toast('发布失败', 'error'); }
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
    this.toast(I18n.t('toast.history_cleared_keep_favs', '已清空 {n} 条，收藏保留', {n:toDelete.length}), 'success');
  };

})(window.QueryStore);
