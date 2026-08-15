/* ===== OctoEver 检索测试 — 独立页 =====
   顶部知识库下拉（默认第一个），自动回显该 KB 检索参数（Top-K 可临时改），
   输入问题 → 调用 /kb/{id}/test-retrieve 按知识库召回。 */
console.log('[OctoEver] retrieve-page.js loaded');
const { createApp } = Vue;

/* ── 鉴权：/api 请求自动带 token，401 跳登录 ── */
(function() {
  const token = localStorage.getItem('nl2sql_token');
  if (!token) { window.location.href = '/login'; }
  const orig = window.fetch;
  window.fetch = function(url, opts={}) {
    if (typeof url === 'string' && url.startsWith('/api/')) {
      opts.headers = { ...(opts.headers||{}), 'Authorization': 'Bearer ' + token };
    }
    return orig(url, opts).then(r => {
      if (r.status === 401) { localStorage.clear(); window.location.href = '/login'; }
      return r;
    });
  };
})();

const RetrievePage = {
  name: 'retrieve-page',
  data: function() {
    return {
      Icons: window.Icons || {},
      kbs: [],             // /kb/list 全量（含 folder_name）
      kbId: '',            // 当前选中
      topK: 3,
      question: '',
      loading: false,
      results: [],         // {text, score, source}
      searched: false,
      _err: '',            // 检索错误信息
      kbConfig: null,      // 当前 KB 配置（策略/检索方式等，只读回显）
    };
  },
  computed: {
    currentKb: function() { return this.kbs.find(function(k) { return k.id === this.kbId; }.bind(this)) || null; },
    canSearch: function() { return !!this.kbId && this.question.trim().length > 0 && !this.loading; },
  },
  mounted: async function() {
    await this.loadKbs();
  },
  methods: {
    loadKbs: async function() {
      try {
        var r = await fetch('/api/v1/kb/list');
        var list = await r.json();
        // 优先默认知识库，其次第一个；保留创建顺序
        this.kbs = list || [];
        if (this.kbs.length) {
          this.kbId = this.kbs[0].id;
          await this.loadConfig();
        }
      } catch(e) { console.error('加载知识库失败', e); }
    },
    loadConfig: async function() {
      var k = this.currentKb;
      if (!k) return;
      this.kbConfig = k.config || {};
      var t = parseInt(k.config && k.config.top_k, 10);
      this.topK = (t && t > 0 && t <= 20) ? t : 3;
    },
    selectKb: function() { this.results = []; this.searched = false; this._err = ''; this.loadConfig(); },
    onTopKChange: function() { this.results = []; this._err = ''; },
    doSearch: async function() {
      if (!this.canSearch) return;
      this.loading = true; this.searched = false; this.results = []; this._err = '';
      try {
        var r = await fetch('/api/v1/kb/' + this.kbId + '/test-retrieve', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question: this.question.trim(), top_k: this.topK }),
        });
        if (!r.ok) { var j = await r.json().catch(function(){return {};}); throw new Error((j && j.detail) || ('HTTP ' + r.status)); }
        this.results = await r.json();
      } catch(e) { this._err = e.message || String(e); }
      this.searched = true;
      this.loading = false;
    },
    strategyLabel: function(s) { return { auto:'自动', recursive:'段落', fixed:'固定大小', row:'按行', delimiter:'分隔符', sliding:'滑动' }[s] || s || '自动'; },
    sourceLabel: function(s) { return { exact:'精确匹配', vector:'向量检索', bm25:'BM25 关键词', rerank:'Rerank 重排' }[s] || s || ''; },
    sourceColor: function(s) { return { exact:'#10b981', vector:'#3b82f6', bm25:'#8b5cf6', rerank:'#f59e0b' }[s] || '#94a3b8'; },
    fmtScore: function(s) { return (Math.round((s || 0) * 1000) / 10).toFixed(1) + '%'; },
  },
  template: `<div style="flex:1;display:flex;flex-direction:column;min-height:0;overflow:hidden;background:var(--surface)">
    <!-- 顶部操作区 -->
    <div style="padding:20px 28px 0;flex-shrink:0">
      <div style="display:flex;gap:14px;align-items:flex-end;flex-wrap:wrap">
        <!-- 知识库选择 -->
        <div style="flex:0 0 240px">
          <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px;font-weight:500">📚 检索知识库</div>
          <select v-model="kbId" @change="selectKb" class="config-select" style="width:100%;font-size:13px">
            <option v-for="k in kbs" :key="k.id" :value="k.id">{{ (k.folder_name ? k.folder_name + ' / ' : '') + k.name }}</option>
          </select>
        </div>
        <!-- Top-K -->
        <div style="flex:0 0 130px">
          <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px;font-weight:500">Top-K（可临时改）</div>
          <select v-model.number="topK" @change="onTopKChange" class="config-select" style="width:100%;font-size:13px">
            <option :value="1">1</option><option :value="2">2</option><option :value="3">3</option>
            <option :value="4">4</option><option :value="5">5</option><option :value="8">8</option>
            <option :value="10">10</option>
          </select>
        </div>
        <!-- 检索参数回显 -->
        <div style="flex:1;min-width:280px">
          <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px;font-weight:500">🔎 检索参数</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <span style="font-size:11px;background:var(--primary-light);color:var(--primary);padding:4px 10px;border-radius:12px">分块策略 · {{ strategyLabel(kbConfig?.strategy) }}</span>
            <span style="font-size:11px;background:var(--bg);color:var(--text-muted);padding:4px 10px;border-radius:12px;border:1px solid var(--border)">{{ kbConfig?.search_method==='hybrid' ? '混合检索' : '向量检索' }}</span>
            <span style="font-size:11px;background:var(--bg);color:var(--text-muted);padding:4px 10px;border-radius:12px;border:1px solid var(--border)">块大小 {{ kbConfig?.chunk_size }}</span>
            <span v-if="kbConfig?.delimiter" style="font-size:11px;background:var(--bg);color:var(--text-muted);padding:4px 10px;border-radius:12px;border:1px solid var(--border)">分隔符 {{ kbConfig.delimiter }}</span>
          </div>
        </div>
      </div>
      <!-- 问题输入 -->
      <div style="display:flex;gap:10px;margin:16px 0 18px;align-items:stretch">
        <div style="flex:1;position:relative">
          <span v-html="Icons.search" style="position:absolute;left:14px;top:50%;transform:translateY(-50%);color:var(--text-muted);opacity:.5;width:17px;height:17px"></span>
          <input v-model="question" @keyup.enter="doSearch" placeholder="输入测试问题，例如：退货流程是什么？售后政策怎么规定的？" style="width:100%;box-sizing:border-box;padding:12px 14px 12px 40px;border:1.5px solid var(--border);border-radius:12px;font-size:14px;outline:none;background:var(--surface);color:var(--text);transition:border-color .15s, box-shadow .15s" @focus="e=>{e.target.style.borderColor='var(--primary)';e.target.style.boxShadow='0 0 0 3px var(--primary-light)'}" @blur="e=>{e.target.style.borderColor='var(--border)';e.target.style.boxShadow='none'}">
        </div>
        <button @click="doSearch" :disabled="!canSearch" style="display:inline-flex;align-items:center;gap:7px;padding:12px 26px;border-radius:12px;font-size:13.5px;font-weight:600;cursor:pointer;background:var(--primary);color:#fff;border:none;transition:all .15s;opacity:canSearch?1:.45">
          <span v-if="loading" class="spinner" style="width:14px;height:14px;border-width:2px;border-color:#fff;border-top-color:transparent"></span>
          <span v-html="Icons.crosshair" style="width:15px;height:15px"></span>
          {{ loading ? '检索中...' : '检索' }}
        </button>
      </div>
    </div>

    <!-- 结果区 -->
    <div style="flex:1;min-height:0;overflow-y:auto;padding:4px 28px 24px;border-top:1px solid var(--border);background:var(--bg)">
      <div v-if="!searched && !loading" class="r-empty" style="padding-top:90px">
        <span v-html="Icons.crosshair"></span>
        <div style="font-size:14px;font-weight:600;color:var(--text-muted)">选择知识库并输入问题，测试该知识库的召回效果</div>
        <div style="font-size:12px;color:var(--text-dim);margin-top:4px">支持精确匹配 / 向量检索 / BM25 混合，结果按相关度排序</div>
      </div>
      <div v-if="loading" class="r-loading">
        <span class="spinner"></span>
        <div style="font-size:12.5px;color:var(--text-muted)">正在向量化问题并检索「{{ currentKb?.name }}」...</div>
      </div>
      <div v-if="searched && !loading" style="padding-top:18px">
        <div style="font-size:12px;color:var(--text-muted);margin-bottom:12px;display:flex;align-items:center;gap:8px">
          共 <b style="color:var(--primary)">{{ results.length }}</b> 条结果
          <span v-if="_err" style="color:#ef4444">— {{ _err }}</span>
          <span v-else-if="!results.length" style="color:#d97706">未召回相关内容，可尝试更换知识库或调整 Top-K</span>
        </div>
        <div v-for="(r,i) in results" :key="i" class="r-card">
          <div class="r-card-head">
            <span class="r-badge">#{{ i+1 }} · {{ sourceLabel(r.source) }}</span>
            <span style="font-size:12px;font-weight:600" :style="{color:r.score>=0.6?'#10b981':r.score>=0.4?'#f59e0b':'#ef4444'}">{{ fmtScore(r.score) }}</span>
          </div>
          <div class="r-meta" style="margin-bottom:8px">
            <span><b>来源</b> {{ sourceLabel(r.source) }}</span>
            <span v-if="r.doc_name"><b>文档</b> {{ r.doc_name }}</span>
            <span v-if="r.chunk_index!==undefined"><b>分块</b> #{{ r.chunk_index+1 }}</span>
            <span><b>匹配度</b> {{ fmtScore(r.score) }}</span>
          </div>
          <div class="r-text">{{ r.text }}</div>
        </div>
      </div>
    </div>
  </div>`,
};

/* ── 根组件 ── */
const rootApp = createApp({
  data() { return { Icons: window.Icons || {}, theme: (document.documentElement.getAttribute('data-theme') || 'light') }; },
  methods: {
    toggleTheme() {
      this.theme = this.theme === 'light' ? 'dark' : 'light';
      document.documentElement.setAttribute('data-theme', this.theme);
      localStorage.setItem('nl2sql-theme', this.theme);
    },
  },
  mounted() {
    window.addEventListener('storage', e => {
      if (e.key === 'nl2sql-theme' && e.newValue) {
        this.theme = e.newValue;
        document.documentElement.setAttribute('data-theme', e.newValue);
      }
    });
  },
});
rootApp.component('retrieve-page', RetrievePage);
rootApp.mount('#app');
