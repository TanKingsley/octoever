/* 智能提取 — 公共工具函数（无状态依赖） */

const ExtractionUtils = {
  // ── API 请求 ──
  api: async function (url, opts) {
    opts = opts || {};
    var h = opts.headers || {};
    var tk = localStorage.getItem('nl2sql_token');
    if (tk) h['Authorization'] = 'Bearer ' + tk;
    if (opts.body && typeof opts.body === 'object' && !(opts.body instanceof FormData)) {
      h['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(opts.body);
    }
    var r = await fetch(url, Object.assign({}, opts, { headers: h }));
    if (r.status === 401) { localStorage.clear(); window.location.href = '/login'; throw new Error('Unauthorized'); }
    if (!r.ok) {
      var detail = '';
      try { var ej = await r.json(); detail = ej.detail || ej.error || ej.message || ''; } catch (ignore) { }
      var msg = detail || ('HTTP ' + r.status + (r.statusText ? ' ' + r.statusText : ''));
      if (!msg) msg = '请求失败 (状态码 ' + r.status + ')';
      var err = new Error(msg); err.status = r.status; throw err;
    }
    return r;
  },

  // ── Toast（需注入 toasts ref） ──
  mkToast: function (toastsRef) {
    return function (msg, ty) {
      ty = ty || 'success';
      toastsRef.value.push({ msg: msg, ty: ty });
      setTimeout(function () { toastsRef.value.shift(); }, 3000);
    };
  },

  // ── Busy 包装器（需注入 busy/busyMsg refs） ──
  mkWithBusy: function (busyRef, busyMsgRef) {
    return async function (fn, msg) {
      busyRef.value = true;
      busyMsgRef.value = msg || '';
      try { await fn(); } finally { busyRef.value = false; busyMsgRef.value = ''; }
    };
  },

  // ── 格式化（纯函数，无状态依赖） ──
  fmtMs: function (ms) {
    if (ms < 1000) return ms.toFixed(0) + ' ms';
    if (ms < 60000) return (ms / 1000).toFixed(1) + ' s';
    return Math.floor(ms / 60000) + 'm' + Math.round((ms % 60000) / 1000) + ' s';
  },

  fmtDateTime: function (ts) {
    if (!ts) return '';
    var d = ts.slice(0, 10), t = ts.slice(11, 19);
    return '<span style="font-size:12px;">' + d + '</span> <span style="font-size:10px;color:var(--c-text-muted);">' + t + '</span>';
  },

  fmtRelativeTime: function (ts) {
    if (!ts) return '';
    var d = new Date(ts);
    if (isNaN(d.getTime())) return ts.slice(0, 10);
    var now = new Date(), diff = now - d, min = Math.floor(diff / 60000);
    if (min < 60) return min <= 1 ? '刚刚' : min + '分钟前';
    var hr = Math.floor(min / 60);
    if (hr < 24) return hr + '小时前';
    var day = Math.floor(hr / 24);
    if (day === 1) return '昨天';
    if (day < 7) return day + '天前';
    return ts.slice(0, 10);
  },

  formatSize: function (b) {
    if (!b) return '0B';
    if (b < 1024) return b + 'B';
    if (b < 1048576) return (b / 1024).toFixed(1) + 'KB';
    return (b / 1048576).toFixed(1) + 'MB';
  },

  calcPageSize: function () {
    var vh = window.innerHeight;
    var available = vh - 370;
    var rows = Math.floor(available / 56);
    return Math.max(6, Math.min(12, rows));
  },

  // ── Label 映射（纯函数） ──
  sl: function (st) {
    var m = { pending: "待执行", running: "处理中", paused: "已暂停", partial: "部分完成", completed: "完成", failed: "失败", cancelled: "已取消" };
    return m[st] || st;
  },

  scheduleLabel: function (t) {
    var st = t.schedule_type || (t.exec_settings && t.exec_settings.schedule_type);
    if (!st || st === 'once') return '一次';
    var m = { hourly: '每小时整点', daily: '每天 08:00', weekly: '每周一 08:00',
      cron: (t.exec_settings && t.exec_settings.schedule_cron) ? 'Cron: ' + t.exec_settings.schedule_cron : 'Cron' };
    return m[st] || st;
  },

  sL: function (s) {
    if (!s || !s.type) return '-';
    if (s.type === 'db_field') return '库: ' + s.table_name + '.' + s.field_name;
    if (s.type === 'file_upload') return (s.file_ids || []).length + '个文件';
    if (s.type === 'server_dir') return '目录: ' + s.dir_path;
    return s.type;
  },

  avgConf: function (r) {
    var c = r.confidence || {}, v = Object.values(c).filter(function (x) { return typeof x === 'number' });
    return v.length ? Math.round(v.reduce(function (a, b) { return a + b; }, 0) / v.length * 100) / 100 : 0;
  },

  failTip: function (t) {
    if (!t || !t.failure_items || !t.failure_items.length) return t ? t.error || '' : '';
    return t.failure_items.slice(0, 5).map(function (f) { return f.source_ref + ': ' + f.error; }).join('\n');
  },

  downloadBlob: function (content, filename, mime) {
    var blob = content instanceof Blob ? content : new Blob([content], { type: mime || 'application/octet-stream' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  },

  toggleSidebar: function () {
    var el = document.querySelector('.sidebar');
    if (!el) return;
    var c = el.classList.contains('collapsed');
    if (c) { el.classList.remove('collapsed'); el.style.width = '200px'; }
    else { el.classList.add('collapsed'); el.style.width = '56px'; }
  }
};

if (typeof module !== 'undefined') module.exports = ExtractionUtils;
