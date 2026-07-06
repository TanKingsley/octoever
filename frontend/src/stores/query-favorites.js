/* Favorites management — depends on fetch API, toast */
export const favoritesModule = {
  /* State */
  favorites: [],
  favoriteGroups: [],
  favoriteGroupFilter: '',
  favoriteSearch: '',
  _editingFav: null,
  _editFavName: '',
  _showNewGroup: false,
  _newGroup: '',
  _renamingGroup: null,
  _renameGroupName: '',

  /* Group CRUD */
  async doCreateGroup() {
    const g = (this._newGroup || '').trim();
    if (!g) return;
    try {
      await fetch('/api/v1/favorites/groups', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: g })
      });
    } catch (e) { }
    await this.loadFavorites();
    this.favoriteGroupFilter = g;
    this._showNewGroup = false;
    this._newGroup = '';
  },

  async deleteGroup(name) {
    if (name === '默认' || !confirm('删除分组「' + name + '」？收藏将移回默认。')) return;
    try {
      await fetch('/api/v1/favorites/groups/' + encodeURIComponent(name), { method: 'DELETE' });
    } catch (e) { }
    if (this.favoriteGroupFilter === name) this.favoriteGroupFilter = '';
    await this.loadFavorites();
  },

  startRenameGroup(g) {
    this._renamingGroup = g;
    this._renameGroupName = g;
    setTimeout(() => {
      const el = document.querySelector('.rename-group-input');
      if (el && document.activeElement !== el) { el.focus(); el.select(); }
    }, 50);
  },

  async finishRenameGroup(oldName) {
    const newName = (this._renameGroupName || '').trim();
    this._renamingGroup = null;
    if (!newName || newName === oldName) return;
    try {
      await fetch('/api/v1/favorites/groups/' + encodeURIComponent(oldName), {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: newName })
      });
      if (this.favoriteGroupFilter === oldName) this.favoriteGroupFilter = newName;
      await this.loadFavorites();
    } catch (e) { alert('重命名失败，名称可能已存在'); }
  },

  /* Favorites CRUD */
  async loadFavorites(group) {
    try {
      const url = '/api/v1/favorites' + (group && group !== '__all__' ? '?group=' + encodeURIComponent(group) : '?group=__all__');
      const data = await fetch(url).then(r => r.json());
      this.favorites = data.items || [];
      this.favoriteGroups = data.groups || [];
      if (this.favoriteGroupFilter && !this.favoriteGroups.includes(this.favoriteGroupFilter)) {
        this.favoriteGroupFilter = '';
      }
    } catch (e) { }
  },

  async saveFavorite(name, question, sql, group) {
    try {
      await fetch('/api/v1/favorites', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, question, sql, group: group || '默认' })
      });
      await this.loadFavorites();
      this.toast?.('已收藏', 'success');
    } catch (e) { this.toast?.('收藏失败', 'error'); }
  },

  async deleteFavorite(id) {
    try {
      await fetch('/api/v1/favorites/' + id, { method: 'DELETE' });
      await this.loadFavorites();
    } catch (e) { }
  },

  async updateFavorite(id, data) {
    try {
      await fetch('/api/v1/favorites/' + id, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
      });
      await this.loadFavorites();
    } catch (e) { }
  },

  async favLastQuery() {
    if (!this.currentResult) return;
    const q = this.question || this._getInputText?.() || '';
    const sql = this.currentResult.sql || '';
    const name = q.slice(0, 50) || '未命名';
    const group = this.favoriteGroupFilter || '默认';
    await this.saveFavorite(name, q, sql, group);
  },

  async _executeSavedFav(f) {
    this.question = f.question;
    this._fillInput?.(f.question);
    await this.doQuery?.(f.question);
  },
};
