/* ═══════════════════════════════════════════════════════════════════════
   金融行业包 —— 接真数据（`demo_finance` / 空间 `huggingbe`）

   五页全部接本空间业务库，**不新增口径表、不调用模型、不产出定性结论**：

   · 总览 —— `POST /api/v1/execute` 直查 `fin_*`（分析师及以上）；
     数据源走 `GET /api/v1/investigation/datasources` 心跳；
   · 工作台 —— 按账号/客户号/姓名展开最近 40 笔交易对手图；
   · 资金链路 —— 「同时有转入和转出」的账户筛查（规则写死在屏上，⛔ 不是洗钱定性）；
   · 重点账户 —— 风险事件最多的账户 + 选中账户的风险事件/最近交易；
   · 报告库 —— `GET /api/v1/reports/runs` 运行台账（正文在「报告」屏）。

   ## 四条纪律

   1. **失败不回落 mock**：读取失败就显示失败原因（含 403 的角色提示），
      ⛔ 别把 `data.js` 的原型数字端上来 —— 那会让人拿编造的「5/6 在线」当本空间事实。
   2. **一律 `esc()`**：账户名/规则名来自业务库，拼 `innerHTML` 前必须转义。
   3. **三态**：`0` 是合法数字；`null/未取到` 显示「—」或错误原因，⛔ 不画成 0。
   4. **口径写在屏上**：每个派生指标（过渡指数、风险分）都要有一句话说明它**不是**什么。

   ## 与公安版的关系

   共用 `framework/`；本文件只包一层 `FW.switch` 接管已接线的页。
   ⛔ 不要在 `views.js` 里再写 `FW.init` —— 由 `boot.js` 统一 init（见文件头注释）。
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";

  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ESC[c]);

  const STATUS_TEXT = { ok: "全部取到", partial: "有缺口", failed: "一个都没取到" };
  const TRIGGER_TEXT = { chat: "即时", schedule: "定时" };
  const RISK_TEXT = { 1: "低", 2: "中", 3: "高" };
  const ACCOUNT_TYPE_TEXT = { 1: "借记", 2: "信用", 3: "对公" };

  /** 报告运行记录：左列点击按序号取。 */
  let runs = [];
  /** 每次进页重新拉；序号用来丢弃过期响应。 */
  let seq = 0;
  /** 数据源心跳只拉一次，总览卡与页脚共用。 */
  let srcHealthPromise = null;

  // ── 通用小工具 ──────────────────────────────────────────────────────

  async function getJSON(url) {
    const r = await fetch(url, {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }

  async function postJSON(url, body) {
    const r = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
    });
    let j = null;
    try { j = await r.json(); } catch (e) { /* 非 JSON 就只看状态码 */ }
    if (!r.ok) {
      throw new Error("HTTP " + r.status + (j && j.detail ? " · " + j.detail : ""));
    }
    return j || {};
  }

  async function fetchSafe(url) {
    try {
      return { ok: true, data: await getJSON(url) };
    } catch (e) {
      return { ok: false, error: e.message };
    }
  }

  function rowObjs(r) {
    const cols = Array.isArray(r && r.columns) ? r.columns : [];
    const rows = Array.isArray(r && r.rows) ? r.rows : [];
    return rows.map(function (row) {
      const o = {};
      cols.forEach(function (c, i) { o[c] = row[i]; });
      return o;
    });
  }

  /**
   * 只读 SQL。`/execute` 会做语法校验 + 只读 + 行数上限（见 routes_query.py）。
   * 🔴 `executed=true` **不代表执行成功**：数据库报错时服务端仍回 200 + `execution_error`
   *    + 空 rows（`only_full_group_by` 这类就长这样）。只看 `executed` 会把「SQL 写错」
   *    画成「本空间没有数据」—— 零报错、结论反了。
   */
  async function runSQL(sql) {
    const r = await postJSON("/api/v1/execute", { sql: sql, limit: 5000 });
    if (!r.executed || r.execution_error) {
      const why = r.execution_error ||
        (Array.isArray(r.validation_errors) && r.validation_errors.join("；")) ||
        "查询没有执行";
      throw new Error(why);
    }
    return rowObjs(r);
  }

  /** LIKE 字面量：业务库是 MySQL，单引号转义 + 反斜杠转义。⛔ 不拼多语句。 */
  function sqlLike(s) {
    return String(s == null ? "" : s)
      .replace(/\\/g, "\\\\").replace(/'/g, "''").replace(/;/g, "");
  }

  function fmtNum(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return "—";
    return n.toLocaleString("zh-CN");
  }

  function fmtMoney(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return "—";
    if (Math.abs(n) >= 1e8) return "¥" + (n / 1e8).toFixed(2) + " 亿";
    if (Math.abs(n) >= 1e4) return "¥" + (n / 1e4).toFixed(1) + " 万";
    return "¥" + n.toFixed(2);
  }

  function fmtTime(s) {
    const t = String(s || "");
    return t ? t.slice(5, 16).replace("T", " ") : "—";
  }

  function fmtDate(s) {
    const t = String(s || "");
    return t ? t.slice(0, 10) : "—";
  }

  function maskNo(no) {
    const s = String(no || "");
    return s.length <= 4 ? s : "****" + s.slice(-4);
  }

  function riskTag(level) {
    return Number(level) >= 3 ? "hot" : Number(level) === 2 ? "amber" : "green";
  }

  /** 最大余数法：百分比必须凑满 100（⛔ 各自四舍五入会出现 101%）。 */
  function pctInts(values) {
    const total = values.reduce(function (a, b) { return a + b; }, 0);
    if (!total) return values.map(function () { return 0; });
    const raw = values.map(function (v) { return (v * 100) / total; });
    const out = raw.map(Math.floor);
    let left = 100 - out.reduce(function (a, b) { return a + b; }, 0);
    const order = raw
      .map(function (v, i) { return { i: i, f: v - Math.floor(v) }; })
      .sort(function (a, b) { return b.f - a.f; });
    for (let k = 0; k < left && order.length; k++) out[order[k % order.length].i]++;
    return out;
  }

  /** 骨架占位：取数没回来时用它（⛔ 只写「读取中」会像坏了）。 */
  function skBody(rows) {
    let out = '<div class="sk-stack">';
    for (let i = 0; i < (rows || 4); i++) {
      out += '<span class="sk" style="width:' + (94 - i * 11) + '%"></span>';
    }
    return out + "</div>";
  }

  function kpiHTML(label, sub, res) {
    let valueHTML = '<span class="sk sk-num"></span>';
    let foot = sub;
    if (res && res.error) {
      valueHTML = "—";
      foot = "读取失败：" + res.error;
      return '<div class="card kpi"><div class="label">' + esc(label) + "</div>" +
        '<div class="value">' + valueHTML + "</div>" +
        '<div class="delta flat" title="' + esc(foot) + '">' + esc(foot) + "</div></div>";
    }
    if (res && res.ok) valueHTML = esc(res.value == null ? "—" : res.value);
    return '<div class="card kpi"><div class="label">' + esc(label) + "</div>" +
      '<div class="value">' + valueHTML + "</div>" +
      '<div class="delta flat">' + esc(foot) + "</div></div>";
  }

  /** 一次性注入：骨架 / 进度条 / 列表的少量补充样式，全部走 token。 */
  function injectStyle() {
    if (document.getElementById("fin-live-style")) return;
    const st = document.createElement("style");
    st.id = "fin-live-style";
    st.textContent =
      ".sk{display:inline-block;height:11px;border-radius:6px;" +
        "background:linear-gradient(90deg,var(--surface-2) 25%,var(--hover) 37%,var(--surface-2) 63%);" +
        "background-size:400% 100%;animation:sk-shine 1.4s ease-in-out infinite}" +
      ".sk-stack{display:flex;flex-direction:column;gap:10px;padding:4px 0}" +
      ".sk-stack .sk{height:12px}" +
      ".sk-num{width:64px;height:26px;border-radius:8px;vertical-align:middle}" +
      ".sk-chart{display:block;width:100%;height:180px;border-radius:10px}" +
      "@keyframes sk-shine{0%{background-position:100% 0}100%{background-position:0 0}}" +
      "@media (prefers-reduced-motion:reduce){.sk{animation:none}}" +
      ".fin-note{font-size:12px;color:var(--ink-3);line-height:1.75;margin-top:10px}" +
      // 总览左卡与右卡同高：折线拉高到 300px，避免右侧列表把左卡撑出一大块空白。
      ".ov-chart .trend-chart{height:300px}" +
      ".fin-bar{margin-bottom:10px}" +
      ".fin-bar .row{display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px}" +
      ".fin-kv{display:flex;justify-content:space-between;gap:10px;font-size:12.5px;" +
        "padding:6px 0;border-bottom:1px solid var(--rule-soft)}" +
      ".fin-kv b{font-weight:600}" +
      ".wb-bar{display:flex;gap:10px;align-items:center;margin-bottom:6px}" +
      ".wb-bar input{flex:1;border:1px solid var(--line);border-radius:8px;padding:9px 12px;" +
        "font-size:13.5px;background:var(--panel);color:var(--ink);font-family:var(--font)}" +
      ".wb-bar input:focus{outline:none;border-color:var(--accent);" +
        "box-shadow:0 0 0 3px var(--accent-soft)}" +
      ".wb-note{font-size:12px;color:var(--ink-3);margin-bottom:12px;line-height:1.7}" +
      /* 🔴 顶部明示条吃掉 30px ⇒ 这里同步减；顶栏只在「研判总览」出现（这一页没有）
         ⇒ ⛔ 别再减 56px，否则底部留一条空带。 */
      ".workbench{height:calc(100vh - 44px - 30px - 48px)}" +
      ".graph-stage{min-height:340px}" +
      /* 命中卡在窄列里：号码/姓名/等级一行，类型·余额另起一行。
         ⛔ 单行不换行会被挤成「中\n风\n险」竖排（姓名同理）。 */
      ".fin-pick{display:flex;flex-wrap:wrap;gap:2px 10px;align-items:baseline;padding:8px 2px;" +
        "border-bottom:1px solid var(--rule-soft);font-size:12.5px;cursor:pointer}" +
      ".fin-pick:hover{background:var(--hover)}" +
      ".fin-pick.is-on{background:var(--accent-soft)}" +
      ".fin-pick .no{font-family:ui-monospace,Menlo,monospace;font-size:12px;white-space:nowrap}" +
      ".fin-pick .nm{white-space:nowrap}" +
      ".fin-pick .tag{margin-left:auto;white-space:nowrap}" +
      ".fin-pick .m{color:var(--ink-3);white-space:nowrap;flex-basis:100%}";
    document.head.appendChild(st);
  }

  // ── 数据源心跳（页脚 + 总览共用一份 Promise）──────────────────────

  function srcHHMM(v) {
    if (!v) return "";
    const d = new Date(v);
    if (isNaN(d.getTime())) return "";
    const p = function (n) { return ("0" + n).slice(-2); };
    return p(d.getHours()) + ":" + p(d.getMinutes());
  }

  function srcSummary(d) {
    const items = (d && Array.isArray(d.items)) ? d.items : [];
    const probed = items.filter(function (s) { return s && s.health; });
    const online = probed.filter(function (s) { return s.health.ok; }).length;
    const times = probed.map(function (s) { return s.health.checked_at; })
      .filter(Boolean).sort();
    return {
      items: items,
      probed: probed.length,
      online: online,
      never: items.length - probed.length,
      lastAt: times.length ? times[times.length - 1] : "",
      intervalS: Math.max(300, Number(d && d.interval_s) || 900),
      enabled: !(d && d.enabled === false),
    };
  }

  function loadSourceHealth() {
    if (!srcHealthPromise) {
      srcHealthPromise = fetchSafe("/api/v1/investigation/datasources")
        .then(function (r) { paintSourceHealth(r); return r; });
    }
    return srcHealthPromise;
  }

  /** 侧栏那一行：**只放短标签**，完整口径进 `title`（2026-11-29 与公安包对齐：
      页脚只留「数据源 N/M」一行，⛔ 不再常驻整句）。 */
  function paintSourceHealth(r) {
    const line = document.getElementById("srcHealth");
    if (!line) return;
    if (!r.ok) {
      line.title = "数据源健康：读取失败（" + r.error + "）⛔ 不等于连不上";
      line.innerHTML = '<span class="src-left"><span class="dot" ' +
        'style="background:var(--dot-idle)"></span> 数据源读取失败</span>';
      return;
    }
    const s = srcSummary(r.data);
    let txt, short, dot;
    if (!s.enabled) {
      txt = "数据源心跳：已关闭";
      short = "数据源已关闭";
      dot = "var(--dot-idle)";
    } else if (!s.items.length) {
      txt = "数据源健康：本空间未配置数据源（≠ 连不上）";
      short = "数据源未配置";
      dot = "var(--dot-idle)";
    } else if (!s.probed) {
      txt = "数据源健康：尚未探测（每 " + Math.round(s.intervalS / 60) + " 分钟一轮）";
      short = "数据源待探测";
      dot = "var(--dot-idle)";
    } else {
      txt = "数据源健康：在线 " + s.online + " / 已探测 " + s.probed +
        (s.never ? " · " + s.never + " 未探测" : "");
      short = "数据源 " + s.online + "/" + s.probed + " 在线";
      dot = s.online === s.probed ? "var(--dot-ok)" : "var(--red)";
    }
    const at = srcHHMM(s.lastAt);
    line.title = txt + (at ? " · 上次检测 " + at : "");
    line.innerHTML = '<span class="src-left"><span class="dot" ' +
      'style="background:' + dot + '"></span> ' + esc(short) + "</span>" +
      (at ? '<span class="src-time">' + esc(at) + "</span>" : "");
  }

  async function renderSources() {
    const el = document.getElementById("ovSources");
    if (!el) return;
    const more = document.getElementById("ovSrcMore");
    const r = await loadSourceHealth();
    if (!r.ok) {
      el.innerHTML = '<div class="empty">读取失败：' + esc(r.error) +
        "（数据源心跳需要分析师及以上角色）</div>";
      if (more) more.textContent = "—";
      return;
    }
    const s = srcSummary(r.data);
    if (more) more.textContent = s.enabled ? s.online + " / " + s.items.length : "已关闭";
    if (!s.items.length) {
      el.innerHTML = '<div class="empty">本空间未配置数据源。</div>';
      return;
    }
    el.innerHTML = s.items.map(function (it) {
      let txt, cls = "";
      if (!s.enabled) { txt = "心跳关闭"; }
      else if (!it.health) { txt = "未探测"; }
      else if (it.health.ok) { txt = "在线"; cls = "dot-ok"; }
      else { txt = "不可达"; }
      const checked = it.health && it.health.checked_at
        ? " · " + fmtTime(it.health.checked_at) : "";
      return '<div class="src-row">' +
        '<span class="dot ' + cls + '"' +
          (cls ? "" : ' style="background:var(--dot-idle)"') + "></span>" +
        '<span class="name">' + esc(it.name || it.id || "—") + "</span>" +
        '<span class="vol">' + esc(txt + checked) + "</span>" +
      "</div>";
    }).join("") +
      '<p class="src-note" style="margin-top:10px">心跳只回答「连不连得上」，' +
      "不代表数据新鲜；凭据与主机不在本页展示。</p>";
  }

  // ── 总览 ────────────────────────────────────────────────────────────

  const OV_KPI_SQL =
    "SELECT " +
      "(SELECT COUNT(*) FROM fin_customer) AS customers, " +
      "(SELECT COUNT(*) FROM fin_customer WHERE risk_level = 3) AS high_customers, " +
      "(SELECT COUNT(*) FROM fin_account) AS accounts, " +
      "(SELECT COUNT(*) FROM fin_account WHERE account_type = 3) AS corp_accounts, " +
      "(SELECT COUNT(*) FROM fin_txn) AS txns, " +
      "(SELECT COALESCE(SUM(amount), 0) FROM fin_txn) AS txn_amount, " +
      "(SELECT MAX(txn_at) FROM fin_txn) AS txn_asof, " +
      "(SELECT COUNT(*) FROM fin_risk_event) AS events, " +
      "(SELECT COALESCE(MAX(score), 0) FROM fin_risk_event) AS max_score, " +
      "(SELECT MAX(happened_at) FROM fin_risk_event) AS event_asof";

  /**
   * 🔴 趋势按**数据自己的最后一天**往前推 7 天，⛔ 不是 `CURDATE()`。
   *    演示库是历史数据（2025~2026 年中），用「今天」会得到一条空线，
   *    而空线看起来像「这几天没有交易」，那是谎报。
   * 🔴 不用相关子查询取风险事件：`only_full_group_by` 下会报 1055，
   *    而服务端回 200 + `execution_error` + 空 rows（见 `runSQL`）。
   */
  const OV_TREND_SQL =
    "SELECT t.d, t.txns, COALESCE(e.events, 0) AS events FROM (" +
      "SELECT DATE(txn_at) AS d, COUNT(*) AS txns FROM fin_txn " +
      "WHERE txn_at >= DATE_SUB((SELECT MAX(txn_at) FROM fin_txn), INTERVAL 6 DAY) " +
      "GROUP BY DATE(txn_at)" +
    ") t LEFT JOIN (" +
      "SELECT DATE(happened_at) AS d, COUNT(*) AS events FROM fin_risk_event " +
      "GROUP BY DATE(happened_at)" +
    ") e ON e.d = t.d ORDER BY t.d";

  const OV_RULE_SQL =
    "SELECT rule_code, COUNT(*) AS cnt FROM fin_risk_event " +
    "GROUP BY rule_code ORDER BY cnt DESC LIMIT 8";

  const OV_CHANNEL_SQL =
    "SELECT COALESCE(c.channel_name, CONCAT('渠道 ', t.channel_code)) AS name, " +
      "COUNT(*) AS cnt, COALESCE(SUM(t.amount), 0) AS amt " +
    "FROM fin_txn t LEFT JOIN fin_channel_dict c ON c.channel_code = t.channel_code " +
    "GROUP BY c.channel_name, t.channel_code ORDER BY cnt DESC LIMIT 8";

  const OV_EVENT_SQL =
    "SELECT e.rule_code, e.score, e.happened_at, c.name AS customer, c.risk_level " +
    "FROM fin_risk_event e LEFT JOIN fin_customer c ON c.customer_id = e.customer_id " +
    "ORDER BY e.happened_at DESC LIMIT 5";

  async function loadOverview(container) {
    injectStyle();
    container.innerHTML =
      '<div class="grid cols-4" id="ovKpi">' +
        kpiHTML("客户总数", "fin_customer", null) +
        kpiHTML("账户总数", "fin_account", null) +
        kpiHTML("交易流水", "fin_txn · 累计金额", null) +
        kpiHTML("风险事件", "fin_risk_event", null) +
      "</div>" +
      '<div class="grid" style="grid-template-columns:2fr 1fr;margin-bottom:16px">' +
        '<div class="card ov-chart"><div class="card-hd"><h3>最近 7 日交易与风险事件</h3>' +
          '<span class="more" id="ovTrendMore">—</span></div>' +
          '<div class="card-bd"><div class="trend-chart" id="ovTrend">' +
            '<span class="sk sk-chart"></span></div></div></div>' +
        '<div class="card"><div class="card-hd"><h3>最近风险事件</h3>' +
          '<span class="more" id="ovEventsMore">—</span></div>' +
          '<div class="card-bd alert-list" id="ovEvents">' + skBody(5) + "</div></div>" +
      "</div>" +
      '<div class="grid" style="grid-template-columns:1fr 1fr 1fr">' +
        '<div class="card"><div class="card-hd"><h3>风险规则构成</h3>' +
          '<span class="more" id="ovRuleMore">—</span></div>' +
          '<div class="card-bd" id="ovRules">' + skBody(4) + "</div></div>" +
        '<div class="card"><div class="card-hd"><h3>交易渠道分布</h3>' +
          '<span class="more" id="ovChMore">—</span></div>' +
          '<div class="card-bd" style="padding:8px 10px" id="ovChannels">' +
            skBody(4) + "</div></div>" +
        '<div class="card"><div class="card-hd"><h3>数据源接入</h3>' +
          '<span class="more" id="ovSrcMore">—</span></div>' +
          '<div class="card-bd" id="ovSources">' + skBody(3) + "</div></div>" +
      "</div>" +
      '<div class="fin-note" id="ovNote">' +
        "数字来自本空间业务库（<code>fin_*</code>），经 <code>POST /api/v1/execute</code> 只读查询；" +
        "「最近 7 日」按数据中最后一次交易日期向前推，⛔ 不是按今天；" +
        "数据源卡是 <code>SELECT 1</code> 心跳（回答「连不连得上」，⛔ 不是「数据截至」）。" +
        "本页不产出任何风险定性结论。" +
      "</div>";

    // 四条查询各自失败互不影响：一张卡挂掉 ≠ 整屏空白。
    function settle(p) {
      return p.then(
        function (rows) { return { ok: true, rows: rows }; },
        function (e) { return { ok: false, error: e.message }; }
      );
    }

    renderSources();

    const kpiP = settle(runSQL(OV_KPI_SQL).then(function (rows) {
      const k = rows[0] || {};
      const box = container.querySelector("#ovKpi");
      if (!box) return rows;
      box.innerHTML =
        kpiHTML("客户总数", "高风险 " + fmtNum(k.high_customers) + " 人",
          { ok: true, value: fmtNum(k.customers) }) +
        kpiHTML("账户总数", "对公 " + fmtNum(k.corp_accounts) + " 户",
          { ok: true, value: fmtNum(k.accounts) }) +
        kpiHTML("交易流水", "累计 " + fmtMoney(k.txn_amount),
          { ok: true, value: fmtNum(k.txns) + " 笔" }) +
        kpiHTML("风险事件", "最高分 " + fmtNum(k.max_score),
          { ok: true, value: fmtNum(k.events) });
      const more = container.querySelector("#ovTrendMore");
      if (more && k.txn_asof) more.textContent = "数据截至 " + fmtDate(k.txn_asof);
      return rows;
    }));

    const trendP = settle(runSQL(OV_TREND_SQL).then(function (rows) {
      const el = container.querySelector("#ovTrend");
      if (!el) return rows;
      if (!rows.length) {
        el.innerHTML = '<div class="empty">这段日期没有交易流水。</div>';
        return rows;
      }
      // 只写 MM-DD：7 个完整日期在 720px 里会互相压住，最右那个还会被裁掉。
      const labels = rows.map(function (r) { return fmtDate(r.d).slice(5); });
      FW.lineChart(el, {
        labels: labels,
        series: [
          { name: "交易笔数", data: rows.map(function (r) { return Number(r.txns) || 0; }) },
          { name: "风险事件", data: rows.map(function (r) { return Number(r.events) || 0; }) },
        ],
        colors: ["--accent", "--red"],
      });
      return rows;
    }));

    const eventP = settle(runSQL(OV_EVENT_SQL).then(function (rows) {
      const el = container.querySelector("#ovEvents");
      const more = container.querySelector("#ovEventsMore");
      if (!el) return rows;
      if (more) more.textContent = rows.length ? "最近 " + rows.length + " 条" : "";
      if (!rows.length) {
        el.innerHTML = '<div class="empty">本空间还没有风险事件记录。</div>';
        return rows;
      }
      el.innerHTML = rows.map(function (r) {
        const score = Number(r.score) || 0;
        const tag = score >= 80 ? "hot" : score >= 60 ? "amber" : "blue";
        const tone = tag === "hot"
          ? ["var(--accent-soft)", "var(--accent)"]
          : tag === "amber"
            ? ["var(--tag-amber-bg)", "var(--amber)"]
            : ["var(--tag-blue-bg)", "var(--blue)"];
        return '<div class="alert-item">' +
          '<div class="src" style="background:' + tone[0] + ";color:" + tone[1] + '">!</div>' +
          '<div class="meta"><div class="t">' + esc(r.rule_code || "—") + "</div>" +
            '<div class="d">' + esc(r.customer || "未知客户") +
              " · 风险分 " + esc(score) + "</div></div>" +
          '<div class="time"><span class="tag ' + tag + '">' + esc(fmtTime(r.happened_at)) +
            "</span></div>" +
        "</div>";
      }).join("");
      return rows;
    }));

    const ruleP = settle(runSQL(OV_RULE_SQL).then(function (rows) {
      const el = container.querySelector("#ovRules");
      const more = container.querySelector("#ovRuleMore");
      if (!el) return rows;
      if (!rows.length) {
        el.innerHTML = '<div class="empty">没有风险事件，规则构成为空。</div>';
        return rows;
      }
      const counts = rows.map(function (r) { return Number(r.cnt) || 0; });
      const total = counts.reduce(function (a, b) { return a + b; }, 0) || 1;
      const pcts = pctInts(counts);
      if (more) more.textContent = "共 " + fmtNum(total) + " 条";
      el.innerHTML = rows.map(function (r, i) {
        return '<div class="fin-bar"><div class="row"><span>' + esc(r.rule_code || "—") +
          '</span><span class="muted">' + fmtNum(r.cnt) + " · " + pcts[i] + "%</span></div>" +
          '<div class="progress"><i style="width:' + pcts[i] + '%"></i></div></div>';
      }).join("");
      return rows;
    }));

    const chP = settle(runSQL(OV_CHANNEL_SQL).then(function (rows) {
      const el = container.querySelector("#ovChannels");
      const more = container.querySelector("#ovChMore");
      if (!el) return rows;
      if (more) more.textContent = rows.length ? "按笔数" : "";
      if (!rows.length) {
        el.innerHTML = '<div class="empty">本空间还没有交易流水。</div>';
        return rows;
      }
      el.innerHTML = '<table class="tbl"><thead><tr><th>渠道</th><th>笔数</th>' +
        "<th>金额</th></tr></thead><tbody>" + rows.map(function (r) {
          return "<tr><td>" + esc(r.name || "—") + "</td><td>" + fmtNum(r.cnt) +
            "</td><td>" + fmtMoney(r.amt) + "</td></tr>";
        }).join("") + "</tbody></table>";
      return rows;
    }));

    await Promise.all([kpiP, trendP, eventP, ruleP, chP]);

    // KPI 失败时把四张卡改成错误说明（骨架不能一直转）。
    if (kpiP && !(await kpiP).ok) {
      const box = container.querySelector("#ovKpi");
      if (box) {
        const msg = (await kpiP).error;
        box.innerHTML =
          kpiHTML("客户总数", "读取失败", { error: msg }) +
          kpiHTML("账户总数", "读取失败", { error: msg }) +
          kpiHTML("交易流水", "读取失败", { error: msg }) +
          kpiHTML("风险事件", "读取失败", { error: msg });
      }
    }
    for (const [p, id] of [[trendP, "#ovTrend"], [eventP, "#ovEvents"],
                           [ruleP, "#ovRules"], [chP, "#ovChannels"]]) {
      const r = await p;
      if (r.ok) continue;
      const el = container.querySelector(id);
      if (el) el.innerHTML = '<div class="empty">读取失败：' + esc(r.error) + "</div>";
    }
  }

  // ── 工作台：按种子展开资金关系 ─────────────────────────────────────

  function wbShell(container) {
    container.innerHTML =
      '<div class="wb-bar">' +
        '<input id="finQ" type="text" maxlength="64" ' +
          'placeholder="输入账号 / 客户号 / 姓名（如 6228 或 王）">' +
        '<button class="btn primary" id="finGo" type="button">展开图谱</button>' +
      "</div>" +
      '<div class="wb-note" id="finNote">只读本空间业务库，展开选中账户最近 40 笔交易的对手方；' +
        "不调用模型，不产出定性结论。</div>" +
      '<div class="workbench">' +
        '<div class="card wb-pane">' +
          '<div class="card-hd"><h3>命中的账户</h3><span class="tag" id="finHitTag">待输入</span></div>' +
          '<div class="wb-scroll" id="finHits"><div class="empty">输入后显示匹配的账户。</div></div>' +
        "</div>" +
        '<div class="card wb-pane">' +
          '<div class="card-hd"><h3>资金关系图</h3><span class="more" id="finGraphMore">—</span></div>' +
          '<div class="wb-scroll" style="padding:0"><div class="graph-stage" id="finGraph">' +
            '<div class="empty">选一个账户展开。</div></div></div>' +
        "</div>" +
        '<div class="card wb-pane wb-right">' +
          '<div class="card-hd"><h3>资金摘要</h3></div>' +
          '<div class="wb-scroll" id="finSummary">' +
            '<p class="src-note">数还没取。这里只写查询结果，不写推断。</p></div>' +
        "</div>" +
      "</div>";
  }

  const WB_HIT_SQL = function (kw) {
    const like = "'%" + sqlLike(kw) + "%'";
    return "SELECT a.account_id, a.account_no, a.account_type, a.balance, " +
      "c.customer_id, c.customer_no, c.name, c.risk_level " +
      "FROM fin_account a JOIN fin_customer c ON c.customer_id = a.customer_id " +
      "WHERE a.account_no LIKE " + like + " OR c.customer_no LIKE " + like +
        " OR c.name LIKE " + like + " " +
      "ORDER BY c.risk_level DESC, a.account_id LIMIT 12";
  };

  const WB_TXN_SQL = function (id) {
    return "SELECT t.txn_id, t.txn_at, t.amount, t.from_account_id, t.to_account_id, " +
      "fa.account_no AS from_no, fc.name AS from_name, " +
      "ta.account_no AS to_no, tc.name AS to_name " +
      "FROM fin_txn t " +
      "LEFT JOIN fin_account fa ON fa.account_id = t.from_account_id " +
      "LEFT JOIN fin_customer fc ON fc.customer_id = fa.customer_id " +
      "LEFT JOIN fin_account ta ON ta.account_id = t.to_account_id " +
      "LEFT JOIN fin_customer tc ON tc.customer_id = ta.customer_id " +
      "WHERE t.from_account_id = " + id + " OR t.to_account_id = " + id + " " +
      "ORDER BY t.txn_at DESC LIMIT 40";
  };

  const WB_EVENT_SQL = function (cid) {
    return "SELECT rule_code, score, happened_at FROM fin_risk_event " +
      "WHERE customer_id = " + cid + " ORDER BY happened_at DESC LIMIT 5";
  };

  async function loadWorkbench(container) {
    injectStyle();
    wbShell(container);
    const input = container.querySelector("#finQ");
    const go = container.querySelector("#finGo");
    if (go) go.addEventListener("click", function () { runSeed(container); });
    if (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") runSeed(container);
      });
      input.focus();
    }
  }

  async function runSeed(container) {
    const input = container.querySelector("#finQ");
    const hits = container.querySelector("#finHits");
    const tag = container.querySelector("#finHitTag");
    if (!input || !hits) return;
    const kw = String(input.value || "").trim();
    if (!kw) { input.focus(); return; }
    hits.innerHTML = skBody(4);
    if (tag) tag.textContent = "查询中…";
    container.querySelector("#finGraph").innerHTML = '<div class="empty">查询中…</div>';
    container.querySelector("#finSummary").innerHTML =
      '<p class="src-note">查询中…</p>';

    let rows;
    try {
      rows = await runSQL(WB_HIT_SQL(kw));
    } catch (e) {
      hits.innerHTML = '<div class="empty">读取失败：' + esc(e.message) + "</div>";
      if (tag) tag.textContent = "失败";
      return;
    }
    if (!rows.length) {
      hits.innerHTML = '<div class="empty">没有匹配的账户/客户。' +
        "（支持账号、客户号、姓名模糊匹配）</div>";
      if (tag) tag.textContent = "0 个";
      return;
    }
    if (tag) tag.textContent = rows.length + " 个";
    hits.innerHTML = rows.map(function (r, i) {
      return '<div class="fin-pick" data-i="' + i + '">' +
        '<span class="no">' + esc(maskNo(r.account_no)) + "</span>" +
        '<span class="nm">' + esc(r.name || "—") + "</span>" +
        '<span class="tag ' + riskTag(r.risk_level) + '">' +
          esc(RISK_TEXT[r.risk_level] || "—") + "风险</span>" +
        '<span class="m">' + esc(ACCOUNT_TYPE_TEXT[r.account_type] || "—") +
          " · " + fmtMoney(r.balance) + "</span>" +
      "</div>";
    }).join("");
    hits.querySelectorAll(".fin-pick").forEach(function (el) {
      el.addEventListener("click", function () {
        hits.querySelectorAll(".fin-pick").forEach(function (x) {
          x.classList.remove("is-on");
        });
        el.classList.add("is-on");
        showAccount(container, rows[+el.dataset.i]);
      });
    });
    const first = hits.querySelector(".fin-pick");
    if (first) { first.classList.add("is-on"); showAccount(container, rows[0]); }
  }

  async function showAccount(container, acc) {
    if (!acc) return;
    const graphEl = container.querySelector("#finGraph");
    const sumEl = container.querySelector("#finSummary");
    const moreEl = container.querySelector("#finGraphMore");
    if (!graphEl || !sumEl) return;
    graphEl.innerHTML = '<div class="empty">取数中…</div>';
    sumEl.innerHTML = '<p class="src-note">取数中…</p>';

    let txns, events;
    try {
      const out = await Promise.all([
        runSQL(WB_TXN_SQL(Number(acc.account_id) || 0)),
        runSQL(WB_EVENT_SQL(Number(acc.customer_id) || 0)),
      ]);
      txns = out[0];
      events = out[1];
    } catch (e) {
      graphEl.innerHTML = '<div class="empty">读取失败：' + esc(e.message) + "</div>";
      sumEl.innerHTML = '<p class="src-note">读取失败：' + esc(e.message) + "</p>";
      return;
    }

    const centerId = "a" + acc.account_id;
    const nodes = [{
      id: centerId, label: maskNo(acc.account_no), r: 28,
      // token 取不到就留空：`FW.graph` 自己有兜底色，⛔ 不在这里写裸色值。
      color: cvar("--accent"),
    }];
    const links = {};
    const seen = {};
    let inAmt = 0, outAmt = 0, inCnt = 0, outCnt = 0;

    txns.forEach(function (t) {
      const isIn = String(t.to_account_id) === String(acc.account_id);
      if (isIn) { inAmt += Number(t.amount) || 0; inCnt += 1; }
      else { outAmt += Number(t.amount) || 0; outCnt += 1; }
      const otherId = isIn ? t.from_account_id : t.to_account_id;
      const otherNo = isIn ? t.from_no : t.to_no;
      const otherName = isIn ? t.from_name : t.to_name;
      if (!otherId || String(otherId) === "0") return;   // 外部账户不画（没有可点对象）
      const key = "a" + otherId;
      if (!seen[key]) {
        seen[key] = true;
        nodes.push({
          id: key, label: maskNo(otherNo), r: 18,
          color: cvar("--blue"),
        });
      }
      const sk = isIn ? key + ">" + centerId : centerId + ">" + key;
      if (!links[sk]) links[sk] = { s: isIn ? key : centerId, t: isIn ? centerId : key, w: 0 };
      links[sk].w += 1;
    });

    const others = nodes.slice(1);
    const cx = 380, cy = 190, radius = 130;
    others.forEach(function (n, i) {
      const ang = (Math.PI * 2 * i) / Math.max(1, others.length) - Math.PI / 2;
      n.x = cx + radius * Math.cos(ang);
      n.y = cy + radius * Math.sin(ang);
    });
    nodes[0].x = cx;
    nodes[0].y = cy;

    if (!txns.length) {
      graphEl.innerHTML = '<div class="empty">这个账户没有交易流水。</div>';
    } else {
      FW.graph(graphEl, {
        nodes: nodes,
        links: Object.keys(links).map(function (k) {
          const l = links[k];
          return { s: l.s, t: l.t, w: Math.min(4, Math.max(1, l.w)) };
        }),
      });
    }
    if (moreEl) moreEl.textContent = txns.length ? "最近 " + txns.length + " 笔" : "无交易";

    sumEl.innerHTML =
      '<div class="fin-kv"><span>客户</span><b>' + esc(acc.name || "—") +
        "（" + esc(RISK_TEXT[acc.risk_level] || "—") + "风险）</b></div>" +
      '<div class="fin-kv"><span>账号</span><b>' + esc(acc.account_no || "—") + "</b></div>" +
      '<div class="fin-kv"><span>交易笔数（最近 ' + txns.length + " 笔）</span><b>" +
        fmtNum(txns.length) + "</b></div>" +
      '<div class="fin-kv"><span>流入 / 流出</span><b>' + fmtMoney(inAmt) + " / " +
        fmtMoney(outAmt) + "</b></div>" +
      '<div class="fin-kv"><span>转入 / 转出笔数</span><b>' + fmtNum(inCnt) + " / " +
        fmtNum(outCnt) + "</b></div>" +
      '<div class="fin-kv"><span>对手账户</span><b>' + fmtNum(Math.max(0, nodes.length - 1)) +
        "</b></div>" +
      '<div class="fin-kv"><span>余额</span><b>' + fmtMoney(acc.balance) + "</b></div>" +
      '<div style="font-size:12.5px;color:var(--ink-2);margin:14px 0 6px">该客户最近风险事件</div>' +
      (events.length
        ? '<ul class="timeline">' + events.map(function (e) {
            return "<li><div class=\"when\">" + esc(fmtTime(e.happened_at)) + "</div>" +
              '<div class="what">' + esc(e.rule_code || "—") + " · 分 " +
              esc(e.score) + "</div></li>";
          }).join("") + "</ul>"
        : '<p class="src-note">没有风险事件记录 —— 这只代表本库没有命中，⛔ 不等于没有风险。</p>') +
      '<p class="src-note" style="margin-top:12px">只展开最近 40 笔；外部账户（id=0）不画点。' +
        "图只表达转账关系，不代表资金违法。</p>";
  }

  // ── 资金链路：过渡账户筛查 ─────────────────────────────────────────

  const CHAIN_SQL =
    "SELECT a.account_id, a.account_no, c.name, a.account_type, " +
      "SUM(CASE WHEN t.to_account_id = a.account_id THEN 1 ELSE 0 END) AS in_cnt, " +
      "SUM(CASE WHEN t.from_account_id = a.account_id THEN 1 ELSE 0 END) AS out_cnt, " +
      "COALESCE(SUM(CASE WHEN t.to_account_id = a.account_id THEN t.amount ELSE 0 END), 0) AS in_amt, " +
      "COALESCE(SUM(CASE WHEN t.from_account_id = a.account_id THEN t.amount ELSE 0 END), 0) AS out_amt " +
    "FROM fin_account a " +
    "JOIN fin_customer c ON c.customer_id = a.customer_id " +
    "JOIN fin_txn t ON t.from_account_id = a.account_id OR t.to_account_id = a.account_id " +
    "GROUP BY a.account_id, a.account_no, c.name, a.account_type " +
    "HAVING in_cnt >= 3 AND out_cnt >= 3 " +
    "ORDER BY LEAST(in_amt, out_amt) DESC LIMIT 10";

  const CHAIN_TXN_SQL = function (id) {
    return "SELECT t.txn_id, t.txn_at, t.amount, t.from_account_id, t.to_account_id, " +
      "fa.account_no AS from_no, ta.account_no AS to_no " +
      "FROM fin_txn t " +
      "LEFT JOIN fin_account fa ON fa.account_id = t.from_account_id " +
      "LEFT JOIN fin_account ta ON ta.account_id = t.to_account_id " +
      "WHERE t.from_account_id = " + id + " OR t.to_account_id = " + id + " " +
      "ORDER BY t.txn_at DESC LIMIT 20";
  };

  async function loadChains(container) {
    injectStyle();
    container.innerHTML =
      '<div class="topic-grid">' +
        '<div class="card"><div class="card-hd"><h3>过渡账户筛查</h3>' +
          '<span class="more" id="chMore">—</span></div>' +
          '<div class="card-bd" id="chList">' + skBody(5) + "</div></div>" +
        '<div class="right-col">' +
          '<div class="card"><div class="card-hd"><h3 id="chTitle">选中账户的交易明细</h3>' +
            '<span class="tag" id="chTag">待选择</span></div>' +
            '<div class="card-bd" style="padding:8px 10px" id="chDetail">' +
              skBody(4) + "</div></div>" +
          '<div class="card"><div class="card-hd"><h3>筛查口径</h3></div>' +
            '<div class="card-bd"><p style="font-size:12.5px;line-height:1.8">' +
              "① 历史上转入 ≥ 3 笔且转出 ≥ 3 笔；② 按 <code>min(转入金额, 转出金额)</code> 排序。" +
              "</p><p style=\"font-size:12.5px;line-height:1.8\">" +
              "「过渡指数」= <code>min / max</code>，只表示转入转出金额接近；" +
              "<b>它是筛查排序，不是洗钱定性</b>，也不含时间窗/留存时长（本演示库没有跨账户配对所需的规则）。" +
              "</p><p class=\"src-note\">数据来自 <code>fin_txn</code> / <code>fin_account</code>，" +
              "只读查询。</p></div></div>" +
        "</div>" +
      "</div>";

    let rows;
    try {
      rows = await runSQL(CHAIN_SQL);
    } catch (e) {
      container.querySelector("#chList").innerHTML =
        '<div class="empty">读取失败：' + esc(e.message) + "</div>";
      container.querySelector("#chDetail").innerHTML = "";
      return;
    }
    const more = container.querySelector("#chMore");
    if (more) more.textContent = rows.length ? rows.length + " 个候选" : "";
    if (!rows.length) {
      container.querySelector("#chList").innerHTML =
        '<div class="empty">没有同时满足「转入 ≥3 笔、转出 ≥3 笔」的账户。</div>';
      container.querySelector("#chDetail").innerHTML =
        '<div class="empty">没有可展开的候选。</div>';
      return;
    }
    const list = container.querySelector("#chList");
    list.innerHTML = rows.map(function (r, i) {
      const inAmt = Number(r.in_amt) || 0, outAmt = Number(r.out_amt) || 0;
      const idx = Math.max(inAmt, outAmt) > 0
        ? Math.round(Math.min(inAmt, outAmt) / Math.max(inAmt, outAmt) * 100) : 0;
      return '<div class="cluster-item' + (i === 0 ? " selected" : "") + '" data-i="' + i + '">' +
        '<div class="top"><span class="name">' + esc(maskNo(r.account_no)) + " · " +
          esc(r.name || "—") + '</span><span class="tag ' + (idx >= 70 ? "hot" : "amber") +
          '">过渡指数 ' + idx + "%</span></div>" +
        '<div class="dims"><span>转入 <b>' + fmtNum(r.in_cnt) + " 笔</b></span>" +
          "<span>转出 <b>" + fmtNum(r.out_cnt) + " 笔</b></span>" +
          "<span>" + esc(ACCOUNT_TYPE_TEXT[r.account_type] || "—") + "</span></div>" +
        '<div style="font-size:12px;color:var(--ink-3)">' +
          "转入 " + fmtMoney(inAmt) + " · 转出 " + fmtMoney(outAmt) + "</div>" +
      "</div>";
    }).join("");
    list.querySelectorAll(".cluster-item").forEach(function (el) {
      el.addEventListener("click", function () {
        list.querySelectorAll(".cluster-item").forEach(function (x) {
          x.classList.remove("selected");
        });
        el.classList.add("selected");
        showChain(container, rows[+el.dataset.i]);
      });
    });
    showChain(container, rows[0]);
  }

  async function showChain(container, row) {
    if (!row) return;
    const id = Number(row.account_id) || 0;
    const title = container.querySelector("#chTitle");
    const tag = container.querySelector("#chTag");
    const body = container.querySelector("#chDetail");
    if (title) title.textContent = "账户 " + maskNo(row.account_no) + " 的交易明细";
    if (tag) tag.textContent = "最近 20 笔";
    if (body) body.innerHTML = skBody(4);
    let txns;
    try {
      txns = await runSQL(CHAIN_TXN_SQL(id));
    } catch (e) {
      if (body) body.innerHTML = '<div class="empty">读取失败：' + esc(e.message) + "</div>";
      return;
    }
    if (!body) return;
    if (!txns.length) {
      body.innerHTML = '<div class="empty">这个账户没有交易流水。</div>';
      return;
    }
    body.innerHTML = '<table class="tbl"><thead><tr><th>时间</th><th>方向</th>' +
      "<th>对手</th><th>金额</th></tr></thead><tbody>" + txns.map(function (t) {
        const isIn = String(t.to_account_id) === String(id);
        return "<tr><td>" + esc(fmtTime(t.txn_at)) + "</td><td>" +
          '<span class="tag ' + (isIn ? "green" : "amber") + '">' +
            (isIn ? "转入" : "转出") + "</span></td><td>" +
          esc(maskNo(isIn ? t.from_no : t.to_no) || "外部") + "</td><td>" +
          fmtMoney(t.amount) + "</td></tr>";
      }).join("") + "</tbody></table>";
  }

  // ── 重点账户 ────────────────────────────────────────────────────────

  const ACC_SQL =
    "SELECT a.account_id, a.account_no, c.customer_id, c.name, c.risk_level, c.city, " +
      "(SELECT COUNT(*) FROM fin_risk_event e WHERE e.customer_id = c.customer_id) AS events, " +
      "(SELECT COALESCE(MAX(e.score), 0) FROM fin_risk_event e WHERE e.customer_id = c.customer_id) AS max_score, " +
      "(SELECT COUNT(*) FROM fin_txn t WHERE t.from_account_id = a.account_id OR t.to_account_id = a.account_id) AS txns, " +
      "(SELECT COALESCE(SUM(t.amount), 0) FROM fin_txn t WHERE t.from_account_id = a.account_id OR t.to_account_id = a.account_id) AS amount " +
    "FROM fin_account a JOIN fin_customer c ON c.customer_id = a.customer_id " +
    "ORDER BY max_score DESC, events DESC, amount DESC LIMIT 12";

  const ACC_EVENT_SQL = function (cid) {
    return "SELECT rule_code, score, happened_at, channel_code FROM fin_risk_event " +
      "WHERE customer_id = " + cid + " ORDER BY happened_at DESC LIMIT 8";
  };

  const ACC_TXN_SQL = function (id) {
    return "SELECT t.txn_id, t.txn_at, t.amount, t.from_account_id, t.to_account_id, " +
      "fa.account_no AS from_no, ta.account_no AS to_no " +
      "FROM fin_txn t " +
      "LEFT JOIN fin_account fa ON fa.account_id = t.from_account_id " +
      "LEFT JOIN fin_account ta ON ta.account_id = t.to_account_id " +
      "WHERE t.from_account_id = " + id + " OR t.to_account_id = " + id + " " +
      "ORDER BY t.txn_at DESC LIMIT 8";
  };

  async function loadAccounts(container) {
    injectStyle();
    container.innerHTML =
      '<div class="grid" style="grid-template-columns:1.15fr 1fr;align-items:start">' +
        '<div class="card"><div class="card-hd"><h3>账户风险画像</h3>' +
          '<span class="more" id="accMore">—</span></div>' +
          '<div class="card-bd" style="padding:8px 10px" id="accList">' +
            skBody(5) + "</div></div>" +
        '<div class="grid" style="grid-template-columns:1fr 1fr;align-items:start">' +
          '<div class="card"><div class="card-hd"><h3 id="accEvTitle">风险事件</h3></div>' +
            '<div class="card-bd" id="accEvents">' +
              '<p class="src-note">选一个账户查看。</p></div></div>' +
          '<div class="card"><div class="card-hd"><h3 id="accTxnTitle">最近交易</h3></div>' +
            '<div class="card-bd" id="accTxns">' +
              '<p class="src-note">选一个账户查看。</p></div></div>' +
        "</div>" +
      "</div>" +
      '<div class="fin-note">「风险分」取该客户在 <code>fin_risk_event</code> 里的最高分，' +
        "⛔ 不是模型打分；金额是该账户历史交易合计。" +
        "<b>冻结/限额/关停这些管控动作没有后端接口</b>，本页不摆假按钮。" +
      "</div>";

    let rows;
    try {
      rows = await runSQL(ACC_SQL);
    } catch (e) {
      container.querySelector("#accList").innerHTML =
        '<div class="empty">读取失败：' + esc(e.message) + "</div>";
      return;
    }
    const more = container.querySelector("#accMore");
    if (more) more.textContent = rows.length ? "按最高风险分" : "";
    if (!rows.length) {
      container.querySelector("#accList").innerHTML =
        '<div class="empty">本空间没有账户。</div>';
      return;
    }
    const list = container.querySelector("#accList");
    list.innerHTML = '<table class="tbl"><thead><tr><th>账户</th><th>客户</th>' +
      "<th>等级</th><th>事件</th><th>最高分</th><th>交易</th><th>金额</th><th></th>" +
      "</tr></thead><tbody>" + rows.map(function (r, i) {
        return '<tr><td><strong>' + esc(maskNo(r.account_no)) + "</strong></td><td>" +
          esc(r.name || "—") + "</td><td>" +
          '<span class="tag ' + riskTag(r.risk_level) + '">' +
            esc(RISK_TEXT[r.risk_level] || "—") + "</span></td><td>" +
          fmtNum(r.events) + "</td><td>" + fmtNum(r.max_score) + "</td><td>" +
          fmtNum(r.txns) + "</td><td>" + fmtMoney(r.amount) + "</td><td>" +
          '<button class="btn sm" type="button" data-i="' + i + '">查看</button>' +
          "</td></tr>";
      }).join("") + "</tbody></table>";
    list.querySelectorAll("button[data-i]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        showAccountDetail(container, rows[+btn.dataset.i]);
      });
    });
    showAccountDetail(container, rows[0]);
  }

  async function showAccountDetail(container, row) {
    if (!row) return;
    const evBody = container.querySelector("#accEvents");
    const txBody = container.querySelector("#accTxns");
    const evTitle = container.querySelector("#accEvTitle");
    const txTitle = container.querySelector("#accTxnTitle");
    if (evTitle) evTitle.textContent = "风险事件 · " + (row.name || "—");
    if (txTitle) txTitle.textContent = "最近交易 · " + maskNo(row.account_no);
    if (evBody) evBody.innerHTML = skBody(4);
    if (txBody) txBody.innerHTML = skBody(4);
    let events = [], txns = [];
    try {
      const out = await Promise.all([
        runSQL(ACC_EVENT_SQL(Number(row.customer_id) || 0)),
        runSQL(ACC_TXN_SQL(Number(row.account_id) || 0)),
      ]);
      events = out[0];
      txns = out[1];
    } catch (e) {
      if (evBody) evBody.innerHTML = '<div class="empty">读取失败：' + esc(e.message) + "</div>";
      if (txBody) txBody.innerHTML = '<div class="empty">读取失败：' + esc(e.message) + "</div>";
      return;
    }
    if (evBody) {
      evBody.innerHTML = events.length
        ? events.map(function (e) {
            return '<div class="fin-kv"><span>' + esc(e.rule_code || "—") + "</span><b>" +
              esc(e.score) + " · " + esc(fmtTime(e.happened_at)) + "</b></div>";
          }).join("")
        : '<p class="src-note">该客户没有风险事件记录 —— ⛔ 不等于没有风险。</p>';
    }
    if (txBody) {
      txBody.innerHTML = txns.length
        ? txns.map(function (t) {
            const isIn = String(t.to_account_id) === String(row.account_id);
            return '<div class="fin-kv"><span>' + esc(fmtTime(t.txn_at)) + " · " +
              (isIn ? "转入" : "转出") + "</span><b>" + fmtMoney(t.amount) +
              " · " + esc(maskNo(isIn ? t.from_no : t.to_no)) + "</b></div>";
          }).join("")
        : '<p class="src-note">这个账户没有交易流水。</p>';
    }
  }

  // ── 报告库：运行台账（主从两栏）────────────────────────────────────
  /* 左列 = 本空间的运行记录；右列 = **选中的那一条**的运行档案。
     🔴 右列只放运行台账（谁跑的、什么时候、取了哪些槽位、缺口是什么），
        ⛔ 不在这里拼报告结论 —— 正文与下载在「报告」屏，这里没有正文可取。
     🔴 缺口是**三态**：`null` = 不知道（旧记录）· `0` = 无缺口 · `>0` = 几项。
        ⛔ 别把 `null` 画成 `0`（`report/store.py::_gap_count_of` 特意分开）。 */

  /** 缺口的三态文案。`null` 与 `0` 必须是两句话。 */
  function fmtGap(g) {
    if (g === null || g === undefined) return "缺口未知";
    if (g === 0) return "";
    return "缺口 " + g + " 项";
  }

  /** 状态 → 标签色档。未知状态**不下色**，原样显示（⛔ 猜成"成功"）。 */
  function statusTone(st) {
    return ({ ok: "green", partial: "amber", failed: "red" })[st] || "";
  }

  /** 报告库自己的样式。全部走 token —— 四种配色 × 明暗都跟着翻。
      🔴 槽位卡用 `--surface-2`（⛔ 与 `.card` 的 `--panel` 同色：同 token 的砖
         在卡里会静默消失，看着像没画）。 */
  function injectReportStyle() {
    if (document.getElementById("rp-live-style")) return;
    const st = document.createElement("style");
    st.id = "rp-live-style";
    st.textContent =
      ".rp-grid{grid-template-columns:minmax(290px,1fr) minmax(0,1.45fr);align-items:start}" +
      ".rp-listcard .card-bd.rp-list{padding:4px 10px 8px;max-height:calc(100vh - 176px);overflow:auto}" +
      ".rp-row{display:flex;gap:11px;align-items:flex-start;width:100%;text-align:left;" +
        "background:transparent;border:0;border-bottom:1px solid var(--rule-soft);" +
        "border-left:3px solid transparent;padding:11px 6px 11px 9px;cursor:pointer;" +
        "font-family:var(--font);color:var(--ink);transition:background .12s}" +
      ".rp-row:last-child{border-bottom:0}" +
      ".rp-row:hover{background:var(--surface-2)}" +
      ".rp-row:focus-visible{outline:2px solid var(--accent);outline-offset:-2px}" +
      ".rp-row.is-green{border-left-color:var(--green)}" +
      ".rp-row.is-amber{border-left-color:var(--amber)}" +
      ".rp-row.is-red{border-left-color:var(--red)}" +
      ".rp-row.is-on{background:var(--accent-soft)}" +
      ".rp-row.is-on:hover{background:var(--accent-soft)}" +
      ".rp-ico{width:32px;height:32px;flex:0 0 32px;border-radius:9px;" +
        "display:flex;align-items:center;justify-content:center;font-size:14px;" +
        "background:var(--surface-2);border:1px solid var(--rule-soft);color:var(--ink-3)}" +
      ".rp-row.is-on .rp-ico{background:var(--panel);border-color:var(--accent);color:var(--accent)}" +
      ".rp-main{display:flex;flex-direction:column;gap:3px;min-width:0;flex:1}" +
      ".rp-t{font-size:13px;font-weight:600;line-height:1.45;color:var(--ink);" +
        "display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}" +
      ".rp-m{font-size:11.5px;color:var(--ink-3);display:flex;flex-wrap:wrap;gap:2px 6px;line-height:1.5}" +
      ".rp-chips{display:flex;flex-wrap:wrap;gap:4px;margin-top:1px}" +
      ".rp-chips .tag{margin-right:0}" +
      ".rp-chev{align-self:center;color:var(--ink-3);font-size:16px;flex:0 0 auto}" +
      ".rp-row.is-on .rp-chev{color:var(--accent)}" +
      ".rp-kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:2px 0 14px}" +
      ".rp-kpi{background:var(--surface-2);border:1px solid var(--rule-soft);border-radius:9px;" +
        "padding:8px 10px;min-width:0}" +
      ".rp-kpi>span{display:block;font-size:11px;color:var(--ink-3);margin-bottom:3px}" +
      ".rp-kpi>b{display:block;font-size:13px;font-weight:600;color:var(--ink);" +
        "line-height:1.5;word-break:break-word}" +
      ".rp-ok{color:var(--green);font-weight:600}" +
      ".rp-warn{color:var(--amber);font-weight:600}" +
      ".rp-dim{color:var(--ink-3);font-weight:400}" +
      ".rp-alert{background:var(--tag-red-bg);border-left:3px solid var(--red);color:var(--red);" +
        "padding:9px 12px;border-radius:8px;font-size:12.5px;line-height:1.7;margin:0 0 12px}" +
      ".rp-block{margin-top:16px}" +
      ".rp-block-hd{display:flex;align-items:center;gap:8px;font-size:13px;font-weight:600;" +
        "color:var(--ink);padding-bottom:6px;border-bottom:1px solid var(--rule-soft);margin-bottom:10px}" +
      ".rp-list-ul{margin:0;padding-left:18px;font-size:12.5px;line-height:1.8;color:var(--ink-2)}" +
      ".rp-sec{margin-bottom:14px}" +
      ".rp-sec-hd{display:flex;justify-content:space-between;gap:10px;align-items:baseline;" +
        "font-size:13px;font-weight:600;color:var(--ink);margin-bottom:8px}" +
      ".rp-slots{display:flex;flex-direction:column;gap:8px}" +
      ".rp-slot{background:var(--surface-2);border:1px solid var(--rule-soft);border-radius:9px;" +
        "padding:9px 11px}" +
      ".rp-slot.is-miss{border-color:var(--amber)}" +
      ".rp-slot-hd{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:12.5px}" +
      ".rp-slot-hd b{font-weight:600;color:var(--ink)}" +
      ".rp-dot{width:7px;height:7px;border-radius:50%;background:var(--ink-3);flex:0 0 7px}" +
      ".rp-slot.is-ok .rp-dot{background:var(--green)}" +
      ".rp-slot.is-miss .rp-dot{background:var(--amber)}" +
      ".rp-rows{font-size:11.5px;color:var(--ink-3)}" +
      ".rp-metric{font-size:11.5px;color:var(--ink-3);margin-left:auto}" +
      ".rp-reason{font-size:12px;color:var(--amber);margin-top:4px;line-height:1.7}" +
      ".rp-vals{display:flex;flex-wrap:wrap;gap:6px;margin-top:7px}" +
      ".rp-val{display:inline-flex;align-items:baseline;gap:5px;max-width:100%;" +
        "background:var(--panel);border:1px solid var(--rule-soft);border-radius:6px;" +
        "padding:3px 7px;font-size:12px;color:var(--ink)}" +
      ".rp-val i{font-style:normal;color:var(--ink-3);font-size:11px;white-space:nowrap}" +
      ".rp-sql{margin-top:8px}" +
      ".rp-sql summary{cursor:pointer;font-size:11.5px;color:var(--ink-2)}" +
      ".rp-sql pre{margin:6px 0 0;padding:9px 11px;background:var(--panel);border-radius:7px;" +
        "font-size:11.5px;line-height:1.65;white-space:pre-wrap;word-break:break-all;" +
        "color:var(--ink-2);max-height:180px;overflow:auto}" +
      ".rp-foot{margin-top:16px;padding-top:10px;border-top:1px solid var(--rule-soft);" +
        "font-size:11.5px;color:var(--ink-3);line-height:1.8}" +
      ".rp-foot code{font-size:11px;background:var(--surface-2);padding:1px 5px;border-radius:4px}" +
      ".rp-empty{padding:22px 6px;color:var(--ink-3);font-size:12.5px;line-height:1.9}" +
      ".rp-empty b{color:var(--ink-2)}" +
      /* 骨架条自己带一份：三个包里只有 port/finance 有全局 injectStyle，
         police 没有 —— 依赖它会在公安包直接 ReferenceError。 */
      ".rp-grid .sk{display:inline-block;height:11px;border-radius:6px;" +
        "background:linear-gradient(90deg,var(--surface-2) 25%,var(--hover) 37%,var(--surface-2) 63%);" +
        "background-size:400% 100%;animation:rp-shine 1.4s ease-in-out infinite}" +
      ".rp-grid .sk-stack{display:flex;flex-direction:column;gap:10px;padding:4px 0}" +
      "@keyframes rp-shine{0%{background-position:100% 0}100%{background-position:0 0}}" +
      "@media (prefers-reduced-motion:reduce){.rp-grid .sk{animation:none}}" +
      "@media (max-width:1080px){.rp-grid{grid-template-columns:1fr}" +
        ".rp-listcard .card-bd.rp-list{max-height:none}}";
    document.head.appendChild(st);
  }

  function reportRowHTML(r, i) {
    const st = String(r.status || "");
    const chips = [];
    chips.push('<span class="tag ' + statusTone(st) + '">' +
      esc(STATUS_TEXT[st] || st || "状态未知") + "</span>");
    if (r.gap_count === null || r.gap_count === undefined) {
      chips.push('<span class="tag">缺口未知</span>');
    } else if (Number(r.gap_count) > 0) {
      chips.push('<span class="tag amber">缺口 ' + esc(r.gap_count) + " 项</span>");
    }
    if (r.has_file) chips.push('<span class="tag blue">有产物</span>');
    const meta = [TRIGGER_TEXT[r.trigger] || r.trigger || "", fmtTime(r.created_at)]
      .filter(Boolean).join(" · ");
    return '<button class="rp-row ' + (statusTone(st) ? "is-" + statusTone(st) : "") +
        '" type="button" data-rid="' + i + '" aria-pressed="false">' +
        '<span class="rp-ico">▤</span>' +
        '<span class="rp-main">' +
          '<span class="rp-t">' + esc(r.title || r.report_id || "（无标题）") + "</span>" +
          '<span class="rp-m">' + esc(meta || "—") +
            (r.period_text ? '<span class="rp-sep">·</span>' + esc(r.period_text) : "") +
          "</span>" +
          '<span class="rp-chips">' + chips.join("") + "</span>" +
        "</span>" +
        '<span class="rp-chev">›</span>' +
      "</button>";
  }

  /** 右列「还没选」的样子：⛔ 别留下 views.js 里那份演示报告的正文与标签。 */
  function resetPreview(container) {
    const title = container.querySelector("#previewTitle");
    const tag = container.querySelector("#previewTag");
    const body = container.querySelector("#previewBody");
    if (title) title.textContent = "选择左侧一条运行记录";
    if (tag) { tag.textContent = "运行台账"; tag.className = "tag"; }
    if (body) {
      body.innerHTML = '<div class="rp-empty">右栏显示<b>这一次运行</b>的档案：' +
        "跑了哪些槽位、每个槽位取到几行、缺口是什么。<br>" +
        "运行记录只证明「跑过」，不代表「结论成立」；报告正文与下载在「报告」屏。</div>";
    }
  }

  function rpKpiHTML(label, valueHTML) {
    return '<div class="rp-kpi"><span>' + esc(label) + "</span><b>" + valueHTML + "</b></div>";
  }

  function runHeadHTML(r) {
    const gap = (r.gap_count === null || r.gap_count === undefined)
      ? '<span class="rp-dim">未知</span>'
      : (Number(r.gap_count) > 0
          ? '<span class="rp-warn">' + esc(r.gap_count) + " 项</span>"
          : '<span class="rp-ok">0</span>');
    return '<div class="rp-kpis">' +
        rpKpiHTML("期次", esc(r.period_text || "—")) +
        rpKpiHTML("触发", esc(TRIGGER_TEXT[r.trigger] || r.trigger || "—")) +
        rpKpiHTML("账号", esc(r.username || "—")) +
        rpKpiHTML("模板版本", esc(r.report_version || "—")) +
        rpKpiHTML("可下载产物", r.has_file
          ? '<span class="tag blue">有</span>'
          : '<span class="rp-dim">无</span>') +
        rpKpiHTML("缺口", gap) +
      "</div>" +
      (r.error ? '<div class="rp-alert"><b>这次运行报错了：</b>' + esc(r.error) + "</div>" : "");
  }

  function valuesHTML(values) {
    const keys = (values && typeof values === "object") ? Object.keys(values) : [];
    if (!keys.length) return "";
    return '<div class="rp-vals">' + keys.map(function (k) {
      const raw = values[k];
      let text = (raw === null || raw === undefined) ? "—" : String(raw);
      if (text.length > 60) text = text.slice(0, 60) + "…";
      return '<span class="rp-val"><i>' + esc(k) + "</i>" + esc(text) + "</span>";
    }).join("") + "</div>";
  }

  function slotHTML(s, idx) {
    const parts = (s && s.parts && s.parts.length) ? s.parts : [s || {}];
    return parts.map(function (p, pi) {
      const ok = !!p.ok;
      const label = p.label || p.metric ||
        ("槽位 " + (idx + 1) + (parts.length > 1 ? "-" + (pi + 1) : ""));
      const rc = (p.row_count === null || p.row_count === undefined)
        ? "" : p.row_count + " 行";
      const masks = Array.isArray(p.masked_columns) ? p.masked_columns : [];
      return '<div class="rp-slot ' + (ok ? "is-ok" : "is-miss") + '">' +
          '<div class="rp-slot-hd">' +
            '<span class="rp-dot"></span><b>' + esc(label) + "</b>" +
            '<span class="tag ' + (ok ? "green" : "amber") + '">' +
              (ok ? "取到" : "缺数据") + "</span>" +
            (rc ? '<span class="rp-rows">' + esc(rc) + "</span>" : "") +
            (p.rls_applied ? '<span class="tag">行级权限</span>' : "") +
            (p.metric ? '<span class="rp-metric">' + esc(p.metric) + "</span>" : "") +
          "</div>" +
          (!ok && p.reason ? '<div class="rp-reason">' + esc(p.reason) + "</div>" : "") +
          valuesHTML(p.values) +
          (masks.length ? '<div class="rp-dim">已脱敏列：' + esc(masks.join("、")) + "</div>" : "") +
          (p.sql ? '<details class="rp-sql"><summary>口径 SQL</summary><pre>' +
            esc(p.sql) + "</pre></details>" : "") +
        "</div>";
    }).join("");
  }

  function runBodyHTML(d) {
    const out = [];
    if (d.sections_error) {
      out.push('<div class="rp-alert">逐槽位证据读不出来：' + esc(d.sections_error) + "</div>");
    } else if (d.sections_truncated) {
      out.push('<div class="rp-alert">证据超过保存上限，下面的逐槽位明细<b>可能不全</b>。</div>');
    }
    if (d.alerts_error) {
      out.push('<div class="rp-alert">缺口记录读不出来：' + esc(d.alerts_error) + "</div>");
    }
    const gaps = Array.isArray(d.gaps) ? d.gaps : [];
    if (gaps.length) {
      out.push('<div class="rp-block"><div class="rp-block-hd">缺口' +
        '<span class="tag amber">' + gaps.length + " 项</span></div>" +
        '<ul class="rp-list-ul">' + gaps.map(function (g) {
          return "<li>" + esc(g) + "</li>";
        }).join("") + "</ul></div>");
    }
    const warns = Array.isArray(d.warnings) ? d.warnings : [];
    if (warns.length) {
      out.push('<div class="rp-block"><div class="rp-block-hd">叙述自检提示' +
        '<span class="tag">' + warns.length + " 条</span></div>" +
        '<ul class="rp-list-ul">' + warns.map(function (w) {
          return "<li>" + esc(w) + "</li>";
        }).join("") + "</ul></div>");
    }
    const sections = Array.isArray(d.sections) ? d.sections : [];
    if (!sections.length) {
      out.push('<div class="rp-empty">这次运行没有保存逐槽位证据' +
        (d.sections_error ? "（原因见上）。" : "（历史记录可能没有这一块）。") + "</div>");
    } else {
      out.push('<div class="rp-block"><div class="rp-block-hd">逐槽位证据' +
        '<span class="rp-dim">' + sections.length + " 章</span></div>" +
        sections.map(function (sec) {
          const slots = Array.isArray(sec.slots) ? sec.slots : [];
          return '<div class="rp-sec"><div class="rp-sec-hd"><span>' +
            esc(sec.heading || "（未命名章节）") + "</span>" +
            '<span class="rp-dim">' + slots.length + " 个槽位</span></div>" +
            '<div class="rp-slots">' + slots.map(slotHTML).join("") + "</div></div>";
        }).join("") + "</div>");
    }
    out.push('<div class="rp-foot">生成于 ' + esc(d.created_at || "—") +
      " · 运行 id <code>" + esc(d.id || "—") + "</code>" +
      (d.plan_id ? " · 计划 <code>" + esc(d.plan_id) + "</code>" : "") +
      " · 报告正文与下载在「报告」屏</div>");
    return out.join("");
  }

  function showRun(container, i) {
    const r = runs[i];
    if (!r) return;
    const title = container.querySelector("#previewTitle");
    const tag = container.querySelector("#previewTag");
    const body = container.querySelector("#previewBody");
    if (title) title.textContent = r.title || r.report_id || "报告运行";
    if (tag) {
      const st = String(r.status || "");
      tag.textContent = STATUS_TEXT[st] || st || "状态未知";
      tag.className = "tag " + statusTone(st);
    }
    container.querySelectorAll(".rp-row").forEach(function (el) {
      const on = Number(el.dataset.rid) === i;
      el.classList.toggle("is-on", on);
      el.setAttribute("aria-pressed", on ? "true" : "false");
    });
    if (!body) return;
    body.innerHTML = runHeadHTML(r) +
      '<div id="rpDetail"><div class="sk-stack">' +
        '<span class="sk" style="width:64%"></span>' +
        '<span class="sk" style="width:88%"></span>' +
        '<span class="sk" style="width:73%"></span>' +
      "</div></div>";
    if (!r.id) {
      const box = container.querySelector("#rpDetail");
      if (box) box.innerHTML = '<div class="rp-empty">这条记录没有 id，取不到逐槽位明细。</div>';
      return;
    }
    const mySeq = ++seq;
    getJSON("/api/v1/reports/runs/" + encodeURIComponent(r.id)).then(function (d) {
      if (mySeq !== seq) return;
      const box = container.querySelector("#rpDetail");
      if (box) box.innerHTML = runBodyHTML(d || {});
    }).catch(function (e) {
      if (mySeq !== seq) return;
      const box = container.querySelector("#rpDetail");
      if (box) {
        box.innerHTML = '<div class="rp-alert">逐槽位证据读取失败（' + esc(e.message) +
          "）。⛔ 不会用演示证据补上。</div>";
      }
    });
  }

  async function loadReports(container) {
    injectReportStyle();
    // 🔴 无条件整块重画：`views.js` 的报告页里也有 `#previewBody` 和一份**写死的
    //    演示报告**；按它判「要不要重画」会留下编的标题与结论。
    container.innerHTML =
      '<div class="grid rp-grid">' +
        '<div class="card rp-listcard"><div class="card-hd"><h3>研判报告库</h3>' +
          '<span class="more" id="rpMore">—</span></div>' +
          '<div class="card-bd rp-list" id="rpList">' + skBody(6) + "</div></div>" +
        '<div class="card"><div class="card-hd"><h3 id="previewTitle">…</h3>' +
          '<span class="tag" id="previewTag">运行台账</span></div>' +
          '<div class="card-bd doc-preview" id="previewBody"></div></div>' +
      "</div>";
    resetPreview(container);

    const list = container.querySelector("#rpList");
    const mySeq = ++seq;
    let rows;
    try {
      const out = await getJSON("/api/v1/reports/runs?limit=30");
      rows = Array.isArray(out && out.runs) ? out.runs : [];
    } catch (e) {
      if (mySeq !== seq) return;
      if (list) {
        list.innerHTML = '<div class="empty">读取失败（' + esc(e.message) +
          "）。⛔ 这里不会显示演示数据 —— 请确认已登录、且本空间开通了报告模块。</div>";
      }
      return;
    }
    if (mySeq !== seq) return;
    runs = rows;
    const more = container.querySelector("#rpMore");
    if (more) more.textContent = rows.length ? "最近 " + rows.length + " 条" : "";
    if (!rows.length) {
      // ⚠️ `list_runs` **读失败也返回空列表** ⇒ 空态要把两种可能都写上，
      //    ⛔ 别断言「还没有记录」。
      if (list) {
        list.innerHTML = '<div class="empty">本空间没有读到报告运行记录。<br>' +
          "可能还没生成过，也可能服务端读取失败（该接口两种情况返回值一样）。<br>" +
          "去「报告」屏生成一份，回来这里就会有。</div>";
      }
      return;
    }
    if (!list) return;
    list.innerHTML = rows.map(reportRowHTML).join("");
    list.querySelectorAll(".rp-row").forEach(function (el) {
      el.addEventListener("click", function () {
        showRun(container, Number(el.dataset.rid));
      });
    });
    // 默认选中最新一条：右栏不空着，用户不用先猜"该点哪一条"。
    showRun(container, 0);
  }

  // ── 侧栏页脚：数据源心跳 + 当前账号；领域包核对只在错配时出红条 ──────

  function loadPackIdentity() {
    const expect = (window.PACK && window.PACK.pack) || {};

    /** 只在真对不上时挂红条；一致时零渲染（2026-11-29 与公安包对齐：
        领域包名/版本号不再写进侧栏 — 用户：「这个没必要的，删掉吧」）。 */
    function warnStrip(html) {
      const content = document.querySelector(".content");
      if (!content || !content.parentNode) return;
      if (document.getElementById("packMismatch")) return;
      const strip = document.createElement("div");
      strip.id = "packMismatch";
      strip.setAttribute("role", "alert");
      // 红条用**标签那一对 token**（与 `.tag.red` 同源）：换主题自动跟着走，
      // ⛔ 别写死 `#f8e6e3` —— 暗色下会变成一块刺眼的白。
      strip.style.cssText =
        "margin:0 0 14px;padding:10px 14px;border-radius:8px;background:var(--tag-red-bg);" +
        "border-left:3px solid var(--red);color:var(--red);font-size:12.5px;line-height:1.7";
      strip.innerHTML = "<b>领域包对不上，请以服务端为准。</b> " + html;
      content.parentNode.insertBefore(strip, content);
    }

    getJSON("/api/v1/entity-graph/pack").then(function (out) {
      const p = (out && out.pack) || {};
      if (!p.pack_id) {
        warnStrip("服务端没回 <code>pack_id</code>，无法核对本界面渲染的行业标签是否与本空间一致。");
        return;
      }
      const name = p.label || p.pack_id;
      const ver = p.version ? " · v" + p.version : "";
      if (out.requested_id && out.requested_id !== p.pack_id) {
        // 租户配了一个不存在的包 id ⇒ 解析回落到了默认包（服务端只 warning）
        warnStrip("本空间配置的领域包 id「" + esc(out.requested_id) + "」<b>不存在</b>，" +
          "已回落到「" + esc(name) + "」(" + esc(p.pack_id) + ")" + esc(ver) +
          "。界面的行业标签按回落后的包渲染，请在空间配置里改正那个 id。");
        return;
      }
      if (expect.id && expect.id !== p.pack_id) {
        warnStrip("本界面按「" + esc(expect.id) + "」的行业标签渲染，但本空间生效的领域包是「" +
          esc(name) + "」(" + esc(p.pack_id) + ")" + esc(ver) +
          " —— 标签、图例与实体归一规则可能对不上，请以下方的图与数为准。");
      }
    }).catch(function (e) {
      console.warn("[live:fin] 领域包身份读取失败", e);
    });
  }

  /** 角色码 → 中文名（只用于侧栏显示；原始码仍进 `title`，排查时看得到）。
      ⚠️ 服务端 `ROLES` 是权威；角色码对不上就回落原码。 */
  const ROLE_TEXT = {
    super_admin: "超级管理员", admin: "管理员", analyst: "分析师",
    editor: "编辑者", viewer: "查看者",
  };

  function loadIdentity() {
    const box = document.getElementById("sideUser");
    if (!box) return;
    getJSON("/api/v1/auth/me").then(function (u) {
      const name = String((u && u.username) || "").trim();
      if (!name) return;
      const display = String((u && u.nickname) || name).trim() || name;
      const avatar = String((u && u.avatar) || "").trim();
      const role = String((u && u.role) || "");
      const roleText = (u && u.role_label) || ROLE_TEXT[role] || role || "当前账号";
      const dept = String((u && u.department) || "").trim();
      const sub = roleText + (dept ? " · " + dept : "");
      box.title = "当前账号" + (role ? " · 角色码 " + role : "");
      const avHtml = avatar
        ? '<img src="' + esc(avatar) + '" alt="">'
        : esc(display.charAt(0).toUpperCase());
      box.innerHTML = '<div class="avatar">' + avHtml + "</div>" +
        '<div class="user-meta"><strong>' + esc(display) + "</strong>" +
        '<span class="muted">' + esc(sub) + "</span></div>";
    }).catch(function () { /* 读不到就保留「未登录」占位，⛔ 不编名字 */ });
  }

  // ── 页切换：只接管已接线页 ─────────────────────────────────────────

  const LOADERS = {
    overview: loadOverview,
    workbench: loadWorkbench,
    chains: loadChains,
    accounts: loadAccounts,
    reports: loadReports,
  };

  const originalSwitch = FW.switch.bind(FW);
  FW.switch = function (name) {
    originalSwitch(name);
    if (LOADERS[name] && FW.container) {
      // 兜住 loader 自身抛的错：静默失败会让人以为屏上的演示数字就是真的。
      Promise.resolve(LOADERS[name](FW.container)).catch(function (e) {
        console.error("[live:finance] " + name + " 接线失败", e);
      });
    }
  };

  let afterInitDone = false;
  window.__INV_AFTER_INIT__ = function () {
    if (afterInitDone) return;
    afterInitDone = true;
    loadSourceHealth();
    loadPackIdentity();
    loadIdentity();
  };

  // 兼容旧加载顺序（views 末尾先 init）：补跑首屏 loader。
  if (FW.current) {
    const startPage = FW.current || location.hash.replace("#", "");
    if (LOADERS[startPage] && FW.container) {
      Promise.resolve(LOADERS[startPage](FW.container)).catch(function (e) {
        console.error("[live:finance] " + startPage + " 接线失败", e);
      });
    }
    window.__INV_AFTER_INIT__();
  }
})();
