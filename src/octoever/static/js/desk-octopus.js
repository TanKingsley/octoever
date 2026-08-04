/* 数据审校工作台 —— 审核文档选择 / 通过 / 驳回 / 转派 / 键盘快捷键 */

const DeskOctopus = {
  // 由 extraction.html setup() 调用注入依赖
  init: function (ctx) {
    this.ctx = ctx;
    // 注册全局事件（只执行一次）
    if (!this._inited) {
      document.addEventListener('click', function () {
        if (ctx.deskCtx.value.show) ctx.deskCtx.value = { show: false };
      });
      document.addEventListener('keydown', function (e) {
        DeskOctopus._onKey(e);
      });
      ctx._watchTab = ctx.VueWatch(ctx.tab, function (nv) {
        if (nv === 'review-desk') { ctx.VueNextTick(function () { DeskOctopus.initExpand(); }); }
        else {
          var cur = ctx.deskSelected.value;
          if (cur) { ctx.api('/api/v1/review/records/' + cur.id + '/unlock', { method: 'POST' }).catch(function () { }); }
          ctx.deskSelected.value = null;
          ctx.previewItem.value = null;
        }
      });
      ctx._watchReviewTab = ctx.VueWatch(ctx.reviewTab, function (nv) {
        if (nv === 'stats') setTimeout(ctx.renderReviewTrend, 300);
      });
      setInterval(function () {
        if (ctx.tab.value !== 'review-desk') DeskOctopus.loadRecords();
      }, 30000);
      this._inited = true;
    }
  },

  // ── 数据加载 ──

  loadRecords: async function () {
    var ctx = this.ctx;
    try {
      var r = await ctx.api('/api/v1/review/records?limit=9999');
      var recs = (await r.json()).records || [];
      recs.forEach(function (x) { x.locked_by = ''; });
      ctx.deskRecords.value = recs;
    } catch (e) { }
    if (!ctx.permUsers.value.length) ctx.loadPermData();
  },

  // ── 查询辅助 ──

  taskName: function (tid) {
    var t = this.ctx.tasks.value.find(function (x) { return x.id === tid; });
    return t ? t.name : tid.slice(0, 8);
  },
  configId: function (tid) {
    var t = this.ctx.tasks.value.find(function (x) { return x.id === tid; });
    return t ? t.config_id : '';
  },
  ruleName: function (rid) {
    var r = this.ctx.reviewRules.value.find(function (x) { return x.id === rid; });
    return r ? r.name : rid.slice(0, 8);
  },
  docName: function (c) {
    return c.source_ref || ('#' + (c.result_id || '').slice(0, 8));
  },

  // ── 状态判断 ──

  isLockedByOther: function (c) {
    if (!c.locked_by) return false;
    if (!this.ctx.deskSelected.value) return false;
    return this.ctx.deskSelected.value.id !== c.id;
  },
  statusLabel: function (c) {
    if (this.isLockedByOther(c)) return '占用中';
    var m = { pending: '待审核', approved: '已通过', rejected: '已驳回', corrected: '已修正', auto_passed: '自动通过' };
    return m[c.status] || c.status || '待审核';
  },
  statusStyle: function (c) {
    if (this.isLockedByOther(c)) return { bg: '#fef2f2', fg: '#dc2626' };
    var s = c.status || 'pending';
    if (s === 'pending') return { bg: '#f3f4f6', fg: '#374151' };
    if (s === 'approved' || s === 'corrected' || s === 'auto_passed') return { bg: '#ecfdf5', fg: '#059669' };
    if (s === 'rejected') return { bg: '#fef2f2', fg: '#dc2626' };
    return { bg: '#f3f4f6', fg: '#374151' };
  },

  // ── 展开/收起 ──

  toggleExpand: function (tid) {
    var ctx = this.ctx;
    var key = 'desk_exp_' + tid;
    var nv = !ctx.deskExpanded[tid];
    ctx.deskExpanded[tid] = nv;
    try { localStorage.setItem(key, nv ? '1' : '0'); } catch (e) { }
  },
  expandAll: function () {
    var ctx = this.ctx;
    ctx.deskFilteredTree.value.forEach(function (g) {
      ctx.deskExpanded[g.task.id] = true;
      try { localStorage.setItem('desk_exp_' + g.task.id, '1'); } catch (e) { }
    });
  },
  collapseAll: function () {
    var ctx = this.ctx;
    ctx.deskFilteredTree.value.forEach(function (g) {
      ctx.deskExpanded[g.task.id] = false;
      try { localStorage.setItem('desk_exp_' + g.task.id, '0'); } catch (e) { }
    });
  },
  initExpand: function () {
    var ctx = this.ctx;
    try {
      ctx.pagedDeskTree.value.forEach(function (g) {
        var v = localStorage.getItem('desk_exp_' + g.task.id);
        ctx.deskExpanded[g.task.id] = v === '1';
      });
    } catch (e) { }
  },

  // ── 右键菜单 ──

  ctxTask: function (e, g) {
    e.preventDefault();
    this.ctx.deskCtx.value = { show: true, x: e.clientX, y: e.clientY, item: g, isTask: true };
  },
  ctxDoc: function (e, c) {
    e.preventDefault();
    this.ctx.deskCtx.value = { show: true, x: e.clientX, y: e.clientY, item: c, isTask: false };
  },
  ctxRename: function () {
    var g = this.ctx.deskCtx.value.item; if (!g) return;
    var nn = prompt('重命名任务:', g.task.name);
    if (nn && nn.trim()) { g.task.name = nn.trim(); this.ctx.deskCtx.value = { show: false }; }
  },
  ctxExport: function () {
    var ctx = this.ctx;
    var g = ctx.deskCtx.value.item; if (!g) return;
    var self = this;
    var rows = [['文件名', '状态', '时间']];
    g.children.forEach(function (c) {
      rows.push([self.docName(c), self.statusLabel(c), c.created_at || '']);
    });
    var csv = rows.map(function (r) { return r.join(','); }).join('\n');
    ctx.downloadBlob(csv, g.task.name + '_export.csv', 'text/csv');
    ctx.deskCtx.value = { show: false };
  },
  ctxClose: function () { this.ctx.deskCtx.value = { show: false }; },

  // ── 复选框 ──

  taskChecked: function (g) {
    if (!g.children.length) return false;
    var ids = this.ctx.deskSelectedIds.value;
    return g.children.every(function (c) { return ids.indexOf(c.id) >= 0; });
  },
  taskPartial: function (g) {
    if (!g.children.length) return false;
    var ids = this.ctx.deskSelectedIds.value;
    var some = g.children.some(function (c) { return ids.indexOf(c.id) >= 0; });
    return some && !this.taskChecked(g);
  },
  toggleTask: function (g) {
    var ids = this.ctx.deskSelectedIds.value;
    if (this.taskChecked(g)) {
      g.children.forEach(function (c) { var i = ids.indexOf(c.id); if (i >= 0) ids.splice(i, 1); });
    } else {
      g.children.forEach(function (c) { if (ids.indexOf(c.id) < 0) ids.push(c.id); });
    }
  },
  toggleChild: function (rid) {
    var ids = this.ctx.deskSelectedIds.value;
    var i = ids.indexOf(rid);
    if (i >= 0) ids.splice(i, 1); else ids.push(rid);
  },

  // ── 批量操作 ──

  batchApprove: function () {
    var ctx = this.ctx;
    var ids = ctx.deskSelectedIds.value.slice(); if (!ids.length) return;
    var ok = 0;
    ids.forEach(function (id) {
      ctx.api('/api/v1/review/records/' + id, { method: 'PUT', body: { action: 'approve' } }).then(function () { ok++; });
    });
    ctx.deskSelectedIds.value = [];
    this.loadRecords();
    ctx.t('批量通过 ' + ok, 'success');
  },
  batchReject: function () {
    var ctx = this.ctx;
    var ids = ctx.deskSelectedIds.value.slice(); if (!ids.length) return;
    ctx.deskBatchIds = ids;
    this.rejectOpen();
  },

  // ── 文档选择 ──

  select: async function (r) {
    var ctx = this.ctx;
    this.unlock();
    ctx.deskSelected.value = r;
    ctx.previewItem.value = null;
    if (!r) return;
    try {
      var lr = await ctx.api('/api/v1/review/records/' + r.id + '/lock', { method: 'POST' });
      if (lr.ok) { var lj = await lr.json(); r.locked_by = lj.locked_by || ''; }
      else if (lr.status === 409) { var le = await lr.json(); ctx.t(le.detail || '该文档已被占用', 'warning'); return; }
    } catch (e) { if (e.status === 409) { ctx.t('该文档已被他人占用', 'warning'); return; } }
    try {
      var tResp = await ctx.api('/api/v1/extraction/tasks/' + r.task_id);
      var task = await tResp.json(); ctx.detailTask.value = task;
      var rr = await ctx.api('/api/v1/extraction/tasks/' + r.task_id + '/results?limit=9999');
      var j = await rr.json(); var results = j.results || [];
      var f = results.find(function (x) { return x.id === r.result_id; });
      if (f) { ctx.previewResult(f); } else { ctx.previewItem.value = null; }
    } catch (e) { console.log('deskSelect error:', e); }
  },

  // ── 审核操作 ──

  approve: async function () {
    var ctx = this.ctx;
    ctx.deskRejectShow.value = false;
    if (!ctx.deskSelected.value) return;
    var rid = ctx.deskSelected.value.id;
    await ctx.api('/api/v1/review/records/' + rid, { method: 'PUT', body: { action: 'approve' } });
    this.next();
  },

  rejectOpen: function () {
    var ctx = this.ctx;
    ctx.deskRejectReason.value = localStorage.getItem('desk_reject_reason') || '';
    ctx.deskRejectShow.value = true;
    ctx.VueNextTick(function () {
      var ta = document.getElementById('deskRejectTextarea'); if (ta) ta.focus();
    });
  },
  rejectClose: function () {
    var ctx = this.ctx;
    ctx.deskRejectShow.value = false;
    ctx.deskBatchIds = [];
  },
  reject: async function () {
    if (!this.ctx.deskSelected.value) return;
    this.rejectOpen();
  },
  rejectInput: function (e) {
    this.ctx.deskRejectReason.value = e.target.value;
    try { localStorage.setItem('desk_reject_reason', this.ctx.deskRejectReason.value); } catch (ex) { }
  },
  rejectOnKey: function (e) {
    if (e.key === 'Escape') this.rejectClose();
    else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) this.rejectConfirm();
  },
  rejectConfirm: async function () {
    var ctx = this.ctx;
    // 批量模式
    if (ctx.deskBatchIds.length) {
      var reason = ctx.deskRejectReason.value;
      var ids = ctx.deskBatchIds; ctx.deskBatchIds = [];
      var ok = 0;
      for (var i = 0; i < ids.length; i++) {
        try { await ctx.api('/api/v1/review/records/' + ids[i], { method: 'PUT', body: { action: 'reject', reject_reason: reason } }); ok++; } catch (e) { }
      }
      ctx.deskRejectShow.value = false;
      localStorage.removeItem('desk_reject_reason');
      ctx.deskSelectedIds.value = [];
      this.loadRecords();
      ctx.t('批量驳回 ' + ok + '/' + ids.length, ok === ids.length ? 'success' : 'warning');
      return;
    }
    // 单条模式
    if (!ctx.deskSelected.value) return;
    var reason2 = ctx.deskRejectReason.value;
    var rid = ctx.deskSelected.value.id;
    try {
      await ctx.api('/api/v1/review/records/' + rid, { method: 'PUT', body: { action: 'reject', reject_reason: reason2 } });
      ctx.deskRejectShow.value = false;
      localStorage.removeItem('desk_reject_reason');
      this.next();
    } catch (e) { ctx.t('驳回失败: ' + (e.message || '未知错误'), 'error'); }
  },

  // ── 转派 ──

  transferOpen: function () {
    var ctx = this.ctx;
    ctx.deskTransferShow.value = true;
    ctx.deskTransferSearch.value = '';
    ctx.deskTransferIds.value = [];
  },
  transferClose: function () { this.ctx.deskTransferShow.value = false; },
  transferToggle: function (uname) {
    var ids = this.ctx.deskTransferIds.value;
    var i = ids.indexOf(uname);
    if (i >= 0) ids.splice(i, 1); else ids.push(uname);
  },
  transferConfirm: async function () {
    var ctx = this.ctx;
    var users = ctx.deskTransferIds.value;
    if (!users.length || !ctx.deskSelected.value) return;
    var rid = ctx.deskSelected.value.id;
    for (var i = 0; i < users.length; i++) {
      await ctx.api('/api/v1/review/records/' + rid, { method: 'PUT', body: { action: 'transfer', to_auditor: users[i] } });
    }
    ctx.deskTransferShow.value = false;
    ctx.deskTransferIds.value = [];
    this.next();
  },
  transfer: async function () {
    var ctx = this.ctx;
    ctx.deskRejectShow.value = false;
    if (!ctx.deskSelected.value) return;
    this.transferOpen();
  },

  // ── 导航 ──

  unlock: function () {
    var cur = this.ctx.deskSelected.value;
    if (cur) {
      cur.locked_by = '';
      this.ctx.api('/api/v1/review/records/' + cur.id + '/unlock', { method: 'POST' }).catch(function () { });
    }
  },
  next: function () {
    var ctx = this.ctx;
    var cur = ctx.deskSelected.value;
    if (!cur) { ctx.previewItem.value = null; this.loadRecords(); return; }
    this.unlock();
    var docs = ctx.deskVisibleDocs.value;
    var idx = -1;
    for (var i = 0; i < docs.length; i++) { if (docs[i].id === cur.id) { idx = i; break; } }
    if (idx >= 0 && idx < docs.length - 1) { this.select(docs[idx + 1]); }
    else { ctx.deskSelected.value = null; ctx.previewItem.value = null; }
    this.loadRecords();
  },
  skip: function () {
    this.ctx.deskRejectShow.value = false;
    this.next();
  },
  undo: async function () {
    var ctx = this.ctx;
    if (!ctx.deskSelected.value) return;
    var r = ctx.deskSelected.value;
    if (r.status === 'pending') return;
    try {
      await ctx.api('/api/v1/review/records/' + r.id, { method: 'PUT', body: { action: 'undo' } });
      r.status = 'pending'; this.loadRecords(); ctx.t('已撤回', 'success');
    } catch (e) { ctx.t('撤回失败', 'error'); }
  },

  // ── 键盘快捷键 ──

  _onKey: function (e) {
    var ctx = DeskOctopus.ctx;
    if (!ctx) return;
    if (ctx.tab.value !== 'review-desk') return;
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return;
    if (!ctx.deskSelected.value) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        var docs = ctx.deskVisibleDocs.value;
        if (docs.length) DeskOctopus.select(docs[0]);
      }
      return;
    }
    switch (e.key) {
      case 'Enter': e.preventDefault(); DeskOctopus.approve(); break;
      case 'r': case 'R': e.preventDefault(); DeskOctopus.reject(); break;
      case 't': case 'T': e.preventDefault(); DeskOctopus.transfer(); break;
      case 'n': case 'N': e.preventDefault(); DeskOctopus.skip(); break;
      case 'ArrowDown':
        e.preventDefault(); DeskOctopus.next(); break;
      case 'ArrowUp':
        e.preventDefault();
        var docs2 = ctx.deskVisibleDocs.value;
        var idx = -1;
        for (var i = 0; i < docs2.length; i++) { if (docs2[i].id === ctx.deskSelected.value.id) { idx = i; break; } }
        if (idx > 0) DeskOctopus.select(docs2[idx - 1]);
        break;
    }
  },

  goConfig: function () {
    var ctx = this.ctx;
    ctx.tab.value = 'sys'; ctx.sysTab.value = 'review'; ctx.reviewTab.value = 'rules'; ctx.loadReviewData();
  },

  // ── 通用审核（结果详情页的审核按钮）──

  doReview: async function (action) {
    var ctx = this.ctx;
    if (!ctx.pendingReviewId.value) return;
    var body = { action: action };
    if (action === 'reject') body.reject_reason = prompt('驳回原因（可选）:') || '';
    try { await ctx.api('/api/v1/review/records/' + ctx.pendingReviewId.value, { method: 'PUT', body: body }); ctx.loadReviewData(); } catch (e) { }
  },

  loadReviewRecords: async function () {
    var ctx = this.ctx;
    try { var r = await ctx.api('/api/v1/review/records?limit=500'); ctx.reviewRecords.value = (await r.json()).records || []; } catch (e) { }
  }
};

if (typeof module !== 'undefined') module.exports = DeskOctopus;
