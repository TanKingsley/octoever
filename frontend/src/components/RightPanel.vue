<template>
  <aside id="rightbar" :class="{ closed: !App.rightbarOpen }">
    <div class="rightbar-header">
      <div class="rightbar-tabs">
        <button :class="{ active: App.rightTab === 'history' }" @click="App.rightTab = 'history'">📋 历史</button>
        <button :class="{ active: App.rightTab === 'favorites' }" @click="App.rightTab = 'favorites'">⭐ 收藏</button>
      </div>
      <button @click="App.toggleRightbar()" class="close-btn">✕</button>
    </div>

    <!-- History Tab -->
    <div v-if="App.rightTab === 'history'" class="panel-content">
      <div v-if="Q.history.length" class="search-bar">
        <input v-model="Q._histSearch" placeholder="搜索历史..." class="search-input" />
      </div>
      <div v-if="!Q.history.length" class="empty-state">暂无查询历史</div>
      <div v-for="h in filteredHistory" :key="h.id" class="hist-item" @click="Q.question = h.question; Q.doQuery()">
        <button class="star" :class="{ on: h.favorite }" @click.stop="Q.toggleFav(h)">{{ h.favorite ? '★' : '☆' }}</button>
        <div class="q">{{ h.question }}</div>
        <div class="sql">{{ h.sql }}</div>
        <div class="meta">{{ formatTime(h.created_at) }} {{ h.row_count ? h.row_count + '行' : '' }} {{ h.from_cache ? '⚡' : '' }}</div>
      </div>
    </div>

    <!-- Favorites Tab -->
    <div v-if="App.rightTab === 'favorites'" class="panel-content">
      <div class="fav-toolbar">
        <select v-model="Q.favoriteGroupFilter" @change="Q.loadFavorites()" class="fav-select">
          <option value="">全部</option>
          <option v-for="g in Q.favoriteGroups" :key="g" :value="g">{{ g }}</option>
        </select>
      </div>
      <div v-if="!filteredFavs.length" class="empty-state">暂无收藏</div>
      <div v-for="f in filteredFavs" :key="f.id" class="fav-item" @click="Q.question = f.question; Q.doQuery()">
        <div class="q">{{ f.question }}</div>
        <div class="sql">{{ f.sql }}</div>
      </div>
    </div>
  </aside>
</template>

<script setup>
import { computed } from 'vue'
import { AppStore as App } from '../stores/app-store.js'
import { QueryStore as Q } from '../stores/query-store.js'

const filteredHistory = computed(() => {
  const s = (Q._histSearch || '').toLowerCase()
  return Q.history.filter(h => !s || h.question.toLowerCase().includes(s) || (h.sql || '').toLowerCase().includes(s))
})

const filteredFavs = computed(() => {
  const group = Q.favoriteGroupFilter
  return (Q.favorites || []).filter(f => !group || f.group === group)
})

function formatTime(ts) {
  return (ts || '').slice(0, 16)
}
</script>

<style scoped>
#rightbar { width: 280px; min-width: 280px; border-left: 1px solid var(--border); background: var(--surface); display: flex; flex-direction: column; overflow: hidden; transition: width 0.2s, min-width 0.2s; }
#rightbar.closed { width: 0; min-width: 0; border: none; }
.rightbar-header { padding: 8px 10px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
.rightbar-tabs { display: flex; gap: 2px; }
.rightbar-tabs button { padding: 4px 10px; border: none; background: transparent; cursor: pointer; font-size: 11px; color: var(--text-muted); border-radius: 4px; }
.rightbar-tabs button.active { background: var(--primary-light); color: var(--primary); }
.close-btn { border: none; background: none; cursor: pointer; font-size: 12px; color: var(--text-muted); }
.panel-content { flex: 1; overflow-y: auto; padding: 8px; }
.search-bar { margin-bottom: 6px; }
.search-input { width: 100%; padding: 4px 8px; border: 1px solid var(--border); border-radius: 4px; font-size: 11px; background: var(--bg); color: var(--text); outline: none; }
.empty-state { text-align: center; padding: 24px; font-size: 12px; color: var(--text-dim); }
.hist-item, .fav-item { padding: 6px 8px; border-bottom: 1px solid var(--border); cursor: pointer; }
.hist-item:hover, .fav-item:hover { background: var(--primary-light); }
.q { font-size: 12px; font-weight: 500; margin-bottom: 2px; }
.sql { font-size: 10px; font-family: var(--mono); color: var(--text-dim); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.meta { font-size: 9px; color: var(--text-dim); }
.star { border: none; background: none; cursor: pointer; font-size: 12px; float: right; }
.star.on { color: var(--warning); }
.fav-toolbar { margin-bottom: 6px; }
.fav-select { width: 100%; padding: 4px; border: 1px solid var(--border); border-radius: 4px; font-size: 11px; background: var(--bg); color: var(--text); }
</style>
