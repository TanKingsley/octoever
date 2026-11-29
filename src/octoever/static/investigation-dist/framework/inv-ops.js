/* ============================================================
   研判壳通用页（ES module）—— 从「智能调度 → 研判」搬进来的运营页
   ============================================================

   为什么是 ES module：和 `framework/entity-graph-option.js` 同一个范式 ——
   静态壳是经典脚本，需要时用 `import()` 拉一份带 export 的模块；
   ⛔ 别在三个包的 live.js 里各写一份实现（三份一定会漂，漂了不报错）。

   ⚠️ 本文件⛔ 不能被 `node --check` 直接检查（ESM 语法），语法闸门见
   `tests/test_investigation_shell_cockpit.py`（拷成 `.mjs` 再 `node --check`）。

   目前只放「研判驾驶舱」。自动研判按同一路数追加在本文件里。
   ============================================================ */

/* 与 `entity_graph/attribution.py::LABELS` 逐字对应（Vue 侧 CockpitView 同一张表）。
   🔴 总览的「失败特征」也 `import()` 本模块取这张表 —— 前端**只有这一份**，
      ⛔ 别在 live.js 里再抄一份（第三份一定会漂，漂了不报错）。 */
export const CAUSE_LABEL = {
  schema_mapping: "表/列映射错",
  exec_error: "SQL 执行失败",
  produce_shape: "produces 形状错",
  budget: "预算耗尽",
  drift: "模型偏航",
  unknown: "归不了因",
};

const RANGES = [7, 30, 90];
const DEFAULT_DAYS = 30;
/* 请求序号：连点 7/30 天时，晚发的先回也不能盖掉后发的（切视图竞态）。 */
let opsSeq = 0;

function esc(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
}

/** 毫秒分位：`null` = 没有计时样本 ⇒ 屏幕上必须是「—」，⛔ 写成 0ms。 */
function fmtMs(ms) {
  var n = Number(ms);
  if (ms === null || ms === undefined || !Number.isFinite(n)) return "—";
  if (n >= 1000) return (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "s";
  return n + "ms";
}

function fmtNum(v) {
  var n = Number(v);
  return Number.isFinite(n) ? String(n) : "—";
}

async function getJSON(url) {
  // 会话是 httpOnly cookie ⇒ 同源请求自带凭证，⛔ 不注入 Authorization。
  var r = await fetch(url, {
    credentials: "same-origin",
    headers: { Accept: "application/json" },
  });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}

/** 写请求：服务端的 400 是**给用户看的**原话（「计划名称不能为空」这类），必须转述。 */
async function requestJSON(url, opts) {
  var o = Object.assign({ credentials: "same-origin" }, opts || {});
  o.headers = Object.assign({ Accept: "application/json" }, o.headers || {});
  if (typeof o.body === "string") o.headers["Content-Type"] = "application/json";
  var r = await fetch(url, o);
  var j = {};
  try { j = await r.json(); } catch (e) { /* 不是 JSON 就用状态码 */ }
  if (!r.ok) throw new Error((j && j.detail) || ("HTTP " + r.status));
  return j;
}

/* ── 样式（一次注入；只认 token，明暗/配色自动跟） ────────────────── */
export function ensureOpsStyle() {
  if (document.getElementById("live-ops-style")) return;
  var st = document.createElement("style");
  st.id = "live-ops-style";
  st.textContent =
    ".ops-tools{display:flex;gap:8px;align-items:center}" +
    ".kpi .value .unit{font-size:13px;font-weight:500;color:var(--ink-3);margin-left:3px}" +
    ".ops-chip{border:1px solid var(--line);background:var(--surface-raised);" +
      "color:var(--ink-2);border-radius:20px;padding:3px 11px;font-size:12px;cursor:pointer;" +
      "font-family:var(--font)}" +
    ".ops-chip:hover{border-color:var(--accent);color:var(--accent)}" +
    ".ops-chip.on{background:var(--accent-soft);border-color:var(--accent);color:var(--accent)}" +
    ".ops-chip:disabled{opacity:.55;cursor:default}" +
    ".ops-grid{display:grid;gap:16px;grid-template-columns:2fr 1fr;margin-bottom:16px}" +
    ".ops-grid.half{grid-template-columns:1fr 1fr}" +
    ".ops-trend{display:flex;align-items:flex-end;gap:2px;height:150px;padding-top:8px}" +
    ".ops-col{flex:1;height:100%;display:flex;align-items:flex-end;justify-content:center}" +
    ".ops-bar{width:100%;max-width:9px;background:var(--accent);border-radius:2px 2px 0 0;" +
      "position:relative;overflow:hidden;min-height:3px}" +
    ".ops-bar i{position:absolute;left:0;right:0;top:0;background:var(--red);display:block}" +
    ".ops-zero{width:6px;height:2px;border-radius:1px;background:var(--rule-soft);display:block}" +
    ".ops-x{display:flex;justify-content:space-between;font-size:11px;color:var(--ink-3);" +
      "margin-top:6px;border-top:1px solid var(--rule-soft);padding-top:5px}" +
    ".ops-foot{margin-top:8px;font-size:11.5px;color:var(--ink-3);line-height:1.6}" +
    ".ops-cause{display:flex;align-items:center;gap:8px;margin-bottom:8px;font-size:12.5px}" +
    ".ops-cause-k{width:96px;flex:none;color:var(--ink-2);white-space:nowrap;" +
      "overflow:hidden;text-overflow:ellipsis}" +
    ".ops-cause-bar{flex:1;height:7px;background:var(--rule-soft);border-radius:4px;overflow:hidden}" +
    ".ops-cause-bar i{display:block;height:100%;background:var(--accent);border-radius:4px}" +
    ".ops-cause-n{width:30px;text-align:right;font-variant-numeric:tabular-nums;flex:none}" +
    ".ops-pack{display:flex;justify-content:space-between;gap:10px;padding:8px 0;" +
      "border-bottom:1px solid var(--rule-soft);font-size:12.5px}" +
    ".ops-pack:last-child{border-bottom:0}" +
    ".ops-pack-n{color:var(--ink);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}" +
    ".ops-pack-v{color:var(--ink-3);font-size:11.5px;margin-left:4px}" +
    ".ops-pack-m{color:var(--ink-3);flex:none;font-variant-numeric:tabular-nums}" +
    ".ops-rule{font-size:12px;color:var(--ink-3);line-height:1.75}" +
    /* 自动研判 */
    ".pl-note{font-size:12.5px;padding:8px 12px;border-radius:7px;margin-bottom:12px;line-height:1.6}" +
    ".pl-note.err{background:var(--tag-red-bg);color:var(--red)}" +
    ".pl-note.ok{background:var(--tag-green-bg);color:var(--green)}" +
    ".pl-card.off .pl-q{color:var(--ink-3)}" +
    ".pl-q{font-size:13px;line-height:1.7;margin:10px 0}" +
    ".pl-meta{display:flex;gap:12px;flex-wrap:wrap;font-size:12px;color:var(--ink-3);" +
      "line-height:1.6}" +
    ".pl-chip{background:var(--rule-soft);border-radius:5px;padding:1px 7px;" +
      "margin-right:4px;color:var(--ink-2)}" +
    ".pl-err{font-size:12px;color:var(--red);margin-top:10px;line-height:1.6}" +
    ".pl-acts{display:flex;gap:8px;margin-top:14px;flex-wrap:wrap}" +
    ".pl-field{display:block;margin-bottom:14px}" +
    ".pl-lab{display:block;font-size:12px;color:var(--ink-2);margin-bottom:5px}" +
    ".pl-input,.pl-textarea{border:1px solid var(--line);border-radius:7px;" +
      "padding:7px 10px;font-size:13px;background:var(--panel);color:var(--ink);" +
      "font-family:var(--font);width:100%;box-sizing:border-box}" +
    ".pl-textarea{resize:vertical;line-height:1.6}" +
    ".pl-input:focus,.pl-textarea:focus{outline:none;border-color:var(--accent);" +
      "box-shadow:0 0 0 3px var(--accent-soft)}" +
    ".pl-hint{display:block;font-size:11.5px;color:var(--ink-3);margin-top:5px;" +
      "line-height:1.6}" +
    ".pl-presets{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px}" +
    ".pl-preset{border:1px solid var(--line);background:var(--surface-raised);" +
      "color:var(--ink-2);border-radius:20px;padding:3px 10px;font-size:12px;" +
      "cursor:pointer;font-family:var(--font)}" +
    ".pl-preset:hover{border-color:var(--accent);color:var(--accent)}" +
    ".pl-preset.on{background:var(--accent-soft);border-color:var(--accent);color:var(--accent)}" +
    ".pl-seedrow{display:flex;gap:8px;margin-bottom:8px;align-items:center}" +
    ".pl-seedrow .pl-seed-type{flex:0 0 150px}" +
    ".pl-row2{display:flex;gap:18px;align-items:flex-end;flex-wrap:wrap}" +
    ".pl-check{font-size:12.5px;color:var(--ink-2);display:flex;gap:6px;" +
      "align-items:center;margin-bottom:14px}" +
    ".pl-empty{padding:34px 20px;text-align:center;color:var(--ink-3);font-size:13px}";
  document.head.appendChild(st);
}

/* ── 驾驶舱 ─────────────────────────────────────────────────────── */

function cockpitTopHTML() {
  var days = opsDays;
  return (
    '<section class="card" style="margin-bottom:16px">' +
      '<div class="card-hd">' +
        "<h3>研判驾驶舱</h3>" +
        '<span class="ops-tools" id="opsTools">' +
          RANGES.map(function (d) {
            return '<button type="button" class="ops-chip' + (d === days ? " on" : "") +
              '" data-days="' + d + '">' + d + " 天</button>";
          }).join("") +
          '<button type="button" class="btn sm" id="opsRefresh">刷新</button>' +
        "</span>" +
      "</div>" +
      '<div class="card-bd"><p class="src-note">本空间研判的运营面：运行趋势、失败归因、' +
        "耗时分位、领域包分布。数字只来自运行台账；结果图不落库。</p></div>" +
    "</section>" +
    '<div id="opsBody"><div class="card"><div class="card-bd">' +
      '<div class="empty">正在读取…</div></div></div></div>'
  );
}

var opsDays = DEFAULT_DAYS;

export async function renderCockpit(container) {
  ensureOpsStyle();
  opsDays = DEFAULT_DAYS;   // 每次进页面回到 30 天（与 Vue 组件重挂一致）
  container.innerHTML = cockpitTopHTML();

  var chips = container.querySelectorAll(".ops-chip");
  for (var i = 0; i < chips.length; i++) {
    chips[i].addEventListener("click", function () {
      var d = Number(this.getAttribute("data-days")) || DEFAULT_DAYS;
      if (d === opsDays) return;
      opsDays = d;
      for (var k = 0; k < chips.length; k++) {
        chips[k].classList.toggle("on",
          Number(chips[k].getAttribute("data-days")) === opsDays);
      }
      loadCockpit(container);
    });
  }
  var refresh = container.querySelector("#opsRefresh");
  if (refresh) refresh.addEventListener("click", function () { loadCockpit(container); });

  await loadCockpit(container);
}

async function loadCockpit(container) {
  var body = container.querySelector("#opsBody");
  var refresh = container.querySelector("#opsRefresh");
  if (!body) return;                       // 页面已经切走
  var token = ++opsSeq;
  if (refresh) refresh.disabled = true;
  body.innerHTML = '<div class="card"><div class="card-bd">' +
    '<div class="empty">正在读取…</div></div></div>';

  var data = null;
  var err = "";
  try {
    data = await getJSON("/api/v1/investigation/cockpit?days=" + opsDays);
  } catch (e) {
    err = String((e && e.message) || e);
  }
  if (token !== opsSeq) return;            // 晚回来的旧请求不许盖新结果
  if (!container.querySelector("#opsBody")) return;
  if (refresh) refresh.disabled = false;
  paintCockpit(container, data, err);
}

function paintCockpit(container, data, err) {
  var body = container.querySelector("#opsBody");
  if (!body) return;

  if (err) {
    body.innerHTML =
      '<div class="card"><div class="card-bd">' +
        '<div class="empty">驾驶舱读取失败：' + esc(err) +
          '<br><span class="muted">旧数字一律不作数 —— 这不是「没有运行」。</span></div>' +
      "</div></div>";
    return;
  }

  var win = data.window || {};
  var sample = Number(win.sample) || 0;
  var truncated = !!win.truncated;
  var days = Number(win.days) || opsDays;
  var notes = "";
  if (data.enabled === false) {
    notes += '<div class="card" style="margin-bottom:16px"><div class="card-bd">' +
      '<p class="src-note">运行台账已关闭（平台配置）—— 窗口内的数字不会再更新，' +
      "但历史行照常统计。</p></div></div>";
  }

  if (sample === 0) {
    body.innerHTML = notes +
      '<div class="card"><div class="card-bd">' +
        '<div class="empty">最近 ' + days + " 天没有运行记录。" +
          "<br><span class=\"muted\">这是「没有样本」，不是「失败 0 次」——" +
          "分位与归因都不画成 0。</span>" +
          '<div style="margin-top:14px;display:flex;gap:8px;justify-content:center">' +
            '<button type="button" class="btn primary sm" id="opsGoRun">去研判工作台跑一次</button>' +
            (days < 90
              ? '<button type="button" class="btn sm" id="opsWide">看最近 90 天</button>'
              : "") +
          "</div>" +
        "</div>" +
      "</div></div>";
    var go = body.querySelector("#opsGoRun");
    if (go) go.addEventListener("click", function () {
      // 🔴 裸 `FW`（经典脚本里的 `const` 是全局词法绑定，`window.FW` 恒 undefined）——
      //    写成 `window.FW` 时这个按钮**点了没反应且不报错**。
      if (typeof FW !== "undefined") FW.switch("workbench");
    });
    var wide = body.querySelector("#opsWide");
    if (wide) wide.addEventListener("click", function () {
      opsDays = 90;
      var chips = container.querySelectorAll(".ops-chip");
      for (var k = 0; k < chips.length; k++) {
        chips[k].classList.toggle("on",
          Number(chips[k].getAttribute("data-days")) === 90);
      }
      loadCockpit(container);
    });
    return;
  }

  var sum = data.summary || {};
  var failedRuns = Number(sum.failed_runs) || 0;
  var failShare = sample ? (failedRuns / sample * 100).toFixed(1) + "% 的运行带主因" : "—";
  var elapsedSample = Number(sum.elapsed_sample) || 0;

  var tiles =
    tileHTML("窗口内运行", fmtNum(sample) + '<span class="unit">次</span>',
      "最近 " + days + " 天" + (truncated ? " · 部分样本" : "")) +
    tileHTML("失败运行", fmtNum(failedRuns) + '<span class="unit">次</span>',
      failShare) +
    tileHTML("有拦截 / 有空结果",
      fmtNum(sum.denied_runs) + '<span class="unit">/ ' + fmtNum(sum.empty_runs) + "</span>",
      "政策拦截不是失败") +
    tileHTML("耗时 p50 / p90",
      fmtMs(sum.p50_elapsed_ms) + '<span class="unit">/ ' + fmtMs(sum.p90_elapsed_ms) + "</span>",
      elapsedSample > 0 ? "样本 " + elapsedSample + " 次（未计时的不算）" : "无耗时样本");

  body.innerHTML = notes +
    '<div class="grid cols-4" style="margin-bottom:16px">' + tiles + "</div>" +
    '<div class="ops-grid">' +
      trendCardHTML(data.trend || [], truncated, win) +
      causesCardHTML(data.causes || {}) +
    "</div>" +
    '<div class="ops-grid half">' +
      packsCardHTML(data.packs || []) +
      rulesCardHTML(data) +
    "</div>";
}

function tileHTML(label, valueHTML, sub) {
  return '<div class="card kpi">' +
    '<div class="label">' + esc(label) + "</div>" +
    '<div class="value">' + valueHTML + "</div>" +
    '<div class="delta flat">' + esc(sub) + "</div>" +
    "</div>";
}

function shortDate(t) { return t ? String(t.date || "").slice(5) : ""; }

function trendCardHTML(trend, truncated, win) {
  var max = 1;
  for (var i = 0; i < trend.length; i++) {
    max = Math.max(max, Number(trend[i].runs) || 0);
  }
  // 🔴 窗口内**每一天都画**：那天没跑就是真的 0 次（⛔ 过滤掉 0 会把空窗说成没有这一天）。
  var cols = trend.map(function (t) {
    var runs = Number(t.runs) || 0;
    var failed = Number(t.failed) || 0;
    var tip = (t.date || "") + " · " + runs + " 次" +
      (failed ? "（失败 " + failed + "）" : "");
    var inner = runs
      ? '<div class="ops-bar" style="height:' +
          Math.max(4, Math.round(runs / max * 100)) + '%">' +
          (failed
            ? '<i style="height:' + Math.max(2, Math.round(failed / runs * 100)) + '%"></i>'
            : "") +
        "</div>"
      : '<span class="ops-zero"></span>';
    return '<div class="ops-col" title="' + esc(tip) + '">' + inner + "</div>";
  }).join("");

  var mid = trend.length ? trend[Math.floor(trend.length / 2)] : null;
  var foot = "";
  if (truncated) {
    foot = '<div class="ops-foot">窗口内共 ' + fmtNum(win.total) + " 次，只统计了前 " +
      fmtNum(win.sample) + " 次 —— 这里的数字是部分样本。</div>";
  }

  return '<section class="card"><div class="card-hd"><h3>运行趋势</h3>' +
    '<span class="more">每天运行次数；红色段 = 失败</span></div>' +
    '<div class="card-bd">' +
      '<div class="ops-trend">' + cols + "</div>" +
      '<div class="ops-x"><span>' + esc(shortDate(trend[0])) + "</span>" +
        "<span>" + esc(shortDate(mid)) + "</span>" +
        "<span>" + esc(shortDate(trend[trend.length - 1])) + "</span></div>" +
      foot +
    "</div></section>";
}

function causesCardHTML(causes) {
  var byRun = causes.by_run || {};
  var rows = Object.keys(byRun).map(function (k) {
    return { key: k, n: Number(byRun[k]) || 0 };
  }).filter(function (r) { return r.n > 0; })
    .sort(function (a, b) { return b.n - a.n || a.key.localeCompare(b.key); });

  var max = rows.length ? rows[0].n : 1;
  var html = rows.map(function (r) {
    return '<div class="ops-cause" title="' + esc(r.key) + '">' +
      '<span class="ops-cause-k">' + esc(CAUSE_LABEL[r.key] || r.key) + "</span>" +
      '<span class="ops-cause-bar"><i style="width:' +
        Math.round(r.n / max * 100) + '%"></i></span>' +
      '<span class="ops-cause-n">' + r.n + "</span>" +
    "</div>";
  }).join("");

  if (!rows.length) {
    html = '<div class="src-note">窗口内没有可归因的失败 —— 空结果与政策拦截都不算失败。</div>';
  }

  var byStep = causes.by_step || {};
  var stepTotal = 0;
  Object.keys(byStep).forEach(function (k) { stepTotal += Number(byStep[k]) || 0; });
  var foot = stepTotal > 0
    ? '<div class="ops-foot">步口径另有 ' + stepTotal +
      " 个失败步（同一轮可跨多档，不能与上面的次数相加）。</div>"
    : "";

  return '<section class="card"><div class="card-hd"><h3>失败归因</h3>' +
    '<span class="more">按主因计（单主因，一次运行只算一档）</span></div>' +
    '<div class="card-bd">' + html + foot + "</div></section>";
}

function packsCardHTML(packs) {
  if (!packs.length) {
    return '<section class="card"><div class="card-hd"><h3>领域包</h3></div>' +
      '<div class="card-bd"><div class="src-note">窗口内没有运行，所以没有领域包分布。</div>' +
      "</div></section>";
  }
  var rows = packs.map(function (p) {
    return '<div class="ops-pack">' +
      '<span class="ops-pack-n">' + esc(p.pack_id || "（未知领域包）") +
        '<span class="ops-pack-v">v' + esc(p.version || "—") + "</span></span>" +
      '<span class="ops-pack-m">' + fmtNum(p.runs) + " 次 · 失败 " + fmtNum(p.failed) + "</span>" +
      '<span class="ops-pack-m">p50 ' + fmtMs(p.p50_elapsed_ms) + "</span>" +
    "</div>";
  }).join("");
  return '<section class="card"><div class="card-hd"><h3>领域包</h3>' +
    '<span class="more">按包与版本分组；老行版本为空显示「—」</span></div>' +
    '<div class="card-bd">' + rows + "</div></section>";
}

function rulesCardHTML(data) {
  var retention = Number(data.retention_days) || 0;
  return '<section class="card"><div class="card-hd"><h3>口径</h3></div>' +
    '<div class="card-bd ops-rule">' +
      "<div>· 分位只算有计时的运行（未计时的老行不进样本，不当 0ms）。</div>" +
      "<div>· 失败 = 本轮带主因；空结果、政策拦截另算。</div>" +
      "<div>· 只读本空间的运行台账，没有跨空间视图。</div>" +
      "<div>· 台账保留 " + (retention > 0 ? retention + " 天" : "不自动清理") + "。</div>" +
    "</div></section>";
}

/* ── 自动研判（计划） ───────────────────────────────────────────── */

const PLAN_PRESETS = [
  { label: "每天 07:30", cron: "30 7 * * *" },
  { label: "每天 09:00", cron: "0 9 * * *" },
  { label: "工作日 08:30", cron: "30 8 * * 1-5" },
  { label: "每周一 08:00", cron: "0 8 * * 1" },
];
const WEEK_TEXT = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

/** cron ⇒ 「每天 07:30」这种人话；认不出的**原样显示**（⛔ 猜一个日出来）。 */
function cronText(cron) {
  var f = String(cron || "").trim().split(/\s+/);
  if (f.length !== 5) return cron || "—";
  var mi = f[0], hr = f[1], dom = f[2], mon = f[3], dow = f[4];
  if (!/^\d+$/.test(mi) || !/^\d+$/.test(hr)) return cron;
  var hm = ("0" + hr).slice(-2) + ":" + ("0" + mi).slice(-2);
  if (dom === "*" && mon === "*" && dow === "*") return "每天 " + hm;
  if (dom === "*" && mon === "*" && dow === "1-5") return "工作日 " + hm;
  if (dom === "*" && mon === "*" && /^\d$/.test(dow) &&
      Number(dow) >= 1 && Number(dow) <= 7) {
    return "每" + WEEK_TEXT[Number(dow) % 7] + " " + hm;
  }
  return cron;
}

/** 🔴 `last_status = ""` = **还没触发过**，⛔ 画成「上次成功」。 */
function planStatus(plan) {
  if (plan.enabled === false) return { text: "已暂停", cls: "" };
  if (plan.last_status === "ok") return { text: "上次成功", cls: "green" };
  if (plan.last_status === "failed") return { text: "上次失败", cls: "red" };
  return { text: "等待首次触发", cls: "" };
}

/** 切换启用态也要发**整条**计划（服务端是 upsert）——只发 enabled 会把其它字段清空。 */
function planPayload(plan, extra) {
  var out = {
    id: plan.id,
    name: plan.name,
    question: plan.question,
    cron: plan.cron,
    seeds: (plan.seeds || []).map(function (s) {
      return { type: s.type, id: s.id, label: s.label || s.id };
    }),
    max_runs_per_day: plan.max_runs_per_day || 1,
    recent_days: Number(plan.recent_days) || 0,
    enabled: plan.enabled !== false,
  };
  if (extra) Object.keys(extra).forEach(function (k) { out[k] = extra[k]; });
  return out;
}

function plansTopHTML() {
  return (
    '<section class="card" style="margin-bottom:16px">' +
      '<div class="card-hd">' +
        "<h3>自动研判</h3>" +
        '<span class="ops-tools" id="plTools">' +
          '<button type="button" class="btn sm" id="plRefresh">刷新</button>' +
          '<button type="button" class="btn primary sm" id="plNew">新建计划</button>' +
        "</span>" +
      "</div>" +
      '<div class="card-bd"><p class="src-note">按计划在后台自动跑研判，结果落在「研判驾驶舱」' +
        "的运行记录里。v1 只跑不推送；执行身份是计划的创建者 —— 创建者离场后计划停用" +
        "（不会回落成系统身份）。</p></div>" +
    "</section>" +
    '<div id="plMsg"></div>' +
    '<div id="plList"><div class="card"><div class="card-bd">' +
      '<div class="pl-empty">正在读取计划…</div></div></div></div>' +
    '<div id="plForm"></div>'
  );
}

export async function renderPlans(container) {
  ensureOpsStyle();
  var st = {
    items: [], max: 20, loaded: false,
    err: "", ok: "", armed: "", running: "",
    form: null, formErr: "", saving: false, seq: 0,
  };
  container.innerHTML = plansTopHTML();

  var wrap = container.querySelector("#plList");

  function findPlan(id) {
    for (var i = 0; i < st.items.length; i++) {
      if (st.items[i].id === id) return st.items[i];
    }
    return null;
  }

  function paintMsg() {
    var box = container.querySelector("#plMsg");
    if (!box) return;
    var html = "";
    if (st.err) html += '<div class="pl-note err">' + esc(st.err) + "</div>";
    if (st.ok) html += '<div class="pl-note ok">' + esc(st.ok) + "</div>";
    box.innerHTML = html;
  }

  function planCardHTML(p) {
    var s = planStatus(p);
    var seeds = p.seeds || [];
    var seedHTML = seeds.length
      ? seeds.map(function (x) {
          return '<span class="pl-chip">' + esc(x.type) + " · " + esc(x.id) + "</span>";
        }).join("")
      : "<span>无（纯条件 / 统计题）</span>";
    var id = esc(p.id);
    return '<section class="card' + (p.enabled === false ? " pl-card off" : "") +
      '" style="margin-bottom:12px">' +
      '<div class="card-hd"><h3>' + esc(p.name) + "</h3>" +
        '<span class="ops-tools">' +
          '<span class="tag' + (s.cls ? " " + s.cls : "") + '">' + s.text + "</span>" +
          '<button type="button" class="btn sm" data-act="toggle" data-id="' + id + '">' +
            (p.enabled === false ? "启用" : "暂停") + "</button>" +
        "</span>" +
      "</div>" +
      '<div class="card-bd">' +
        '<p class="pl-q">' + esc(p.question) + "</p>" +
        '<div class="pl-meta">' +
          "<span>触发：" + esc(cronText(p.cron)) + "</span>" +
          "<span>起始：" + seedHTML + "</span>" +
          "<span>每天最多 " + (Number(p.max_runs_per_day) || 1) +
            " 次（按台账计，试跑也算）</span>" +
          "<span>范围：" + (Number(p.recent_days) > 0
            ? "最近 " + Number(p.recent_days) + " 天" : "不限") + "</span>" +
          (p.created_by ? "<span>创建者 " + esc(p.created_by) + "</span>" : "") +
        "</div>" +
        (p.last_status === "failed" && p.last_error
          ? '<div class="pl-err">上次没跑成：' + esc(p.last_error) + "</div>"
          : "") +
        '<div class="pl-acts">' +
          '<button type="button" class="btn sm" data-act="run" data-id="' + id + '"' +
            (st.running === p.id ? " disabled" : "") + ">" +
            (st.running === p.id ? "试跑已开始…" : "试跑一次") + "</button>" +
          '<button type="button" class="btn sm" data-act="edit" data-id="' + id + '">编辑</button>' +
          '<button type="button" class="btn sm" data-act="del" data-id="' + id + '">' +
            (st.armed === p.id ? "确认删除？" : "删除") + "</button>" +
        "</div>" +
      "</div></section>";
  }

  function paintList() {
    var box = container.querySelector("#plList");
    if (!box) return;
    if (!st.items.length) {
      // 🔴 读失败且一条都没有 ⇒ ⛔ 说「还没有计划」：那是在替服务端说谎。
      if (st.err) {
        box.innerHTML = '<div class="card"><div class="card-bd">' +
          '<div class="pl-empty">' + esc(st.err) + "<br>" +
            "计划列表没读到 —— 这不等于「没有计划」。</div>" +
          '<div style="display:flex;justify-content:center;margin-top:14px">' +
            '<button type="button" class="btn sm" data-act="retry">重试</button>' +
          "</div></div></div>";
        return;
      }
      if (!st.loaded) {
        box.innerHTML = '<div class="card"><div class="card-bd">' +
          '<div class="pl-empty">正在读取计划…</div></div></div>';
        return;
      }
    }
    if (!st.items.length) {
      box.innerHTML = '<div class="card"><div class="card-bd">' +
        '<div class="pl-empty">还没有自动研判计划。<br>' +
          "建一条计划，到点就会在后台跑；跑完的结果进「研判驾驶舱」的运行记录。</div>" +
        '<div style="display:flex;justify-content:center;margin-top:14px">' +
          '<button type="button" class="btn primary sm" data-act="new">新建第一条计划</button>' +
        "</div></div></div>";
      return;
    }
    box.innerHTML = st.items.map(planCardHTML).join("");
  }

  function seedRowHTML(s) {
    return '<div class="pl-seedrow">' +
      '<input class="pl-input pl-seed-type" data-seed="type" maxlength="32" ' +
        'placeholder="类型键，如 phone" value="' + esc((s && s.type) || "") + '">' +
      '<input class="pl-input" data-seed="id" maxlength="200" ' +
        'placeholder="号码 / 账号 / 姓名" value="' + esc((s && s.id) || "") + '">' +
      '<button type="button" class="btn sm" data-act="rmseed">×</button>' +
    "</div>";
  }

  function formHTML() {
    var f = st.form;
    if (!f) return "";
    var presets = PLAN_PRESETS.map(function (x) {
      return '<button type="button" class="pl-preset' + (f.cron === x.cron ? " on" : "") +
        '" data-cron="' + esc(x.cron) + '">' + esc(x.label) + "</button>";
    }).join("");
    var rows = (f.seeds || []).map(seedRowHTML).join("");
    return '<section class="card" style="margin-bottom:16px">' +
      '<div class="card-hd"><h3>' + (f.id ? "编辑计划" : "新建计划") + "</h3>" +
        '<button type="button" class="btn sm" data-act="cancel">收起</button></div>' +
      '<div class="card-bd">' +
        (st.formErr ? '<div class="pl-note err">' + esc(st.formErr) + "</div>" : "") +
        '<label class="pl-field"><span class="pl-lab">名称</span>' +
          '<input id="plName" class="pl-input" maxlength="40" ' +
            'placeholder="例如：每日新增涉案关联" value="' + esc(f.name) + '"></label>' +
        '<label class="pl-field"><span class="pl-lab">研判问题</span>' +
          '<textarea id="plQuestion" class="pl-textarea" rows="3" maxlength="2000" ' +
            'placeholder="例如：最近一天里，这批号码新牵出了哪些人和账户？">' +
            esc(f.question) + "</textarea></label>" +
        '<div class="pl-field"><span class="pl-lab">触发时间</span>' +
          '<div class="pl-presets">' + presets + "</div>" +
          '<input id="plCron" class="pl-input" maxlength="64" value="' + esc(f.cron) + '" ' +
            'placeholder="5 字段 cron，例如 30 7 * * *（每天 07:30）；周日写 7">' +
          '<span class="pl-hint">按服务器本地时间；错过的不会补跑。</span></div>' +
        '<div class="pl-field"><span class="pl-lab">数据范围（最近 N 天）</span>' +
          '<input id="plRecent" class="pl-input" type="number" min="0" max="3650" ' +
            'value="' + (Number(f.recent) || 0) + '" style="max-width:160px">' +
          '<span class="pl-hint">0 = 不限；起点 = 触发时刻往前推 N 天。研判的时间谓词与' +
            "串并取数共用这一个范围。</span></div>" +
        '<div class="pl-field"><span class="pl-lab">起始实体（可空）</span>' +
          '<div id="plSeeds">' + rows + "</div>" +
          '<button type="button" class="btn sm" data-act="addseed">+ 再加一个</button>' +
          '<span class="pl-hint">只填「条件 / 统计」题时可以留空；类型键取本空间领域包里的键' +
            "（如 phone / id_card / suspect）。</span></div>" +
        '<div class="pl-row2">' +
          '<label class="pl-field"><span class="pl-lab">每天最多跑几次</span>' +
            '<input id="plMax" class="pl-input" type="number" min="1" max="24" value="' +
              (Number(f.max) || 1) + '"></label>' +
          '<label class="pl-check"><input id="plEnabled" type="checkbox"' +
            (f.enabled ? " checked" : "") + "> 保存后立即启用</label>" +
        "</div>" +
        '<div class="pl-acts">' +
          '<button type="button" class="btn sm" data-act="cancel">取消</button>' +
          '<button type="button" class="btn primary sm" data-act="save"' +
            (st.saving ? " disabled" : "") + ">" +
            (st.saving ? "保存中…" : "保存计划") + "</button>" +
        "</div>" +
      "</div></section>";
  }

  function paintForm() {
    var box = container.querySelector("#plForm");
    if (!box) return;
    box.innerHTML = formHTML();
  }

  function formValue(sel) {
    var el = container.querySelector(sel);
    return el ? String(el.value || "") : "";
  }

  /** 🔴 报错/保存前必须先把 **DOM 里用户填的内容**写回 `st.form`：
   *  `paintForm()` 是整块重画，不从 DOM 同步的话，一次校验失败就把人填的
   *  名称/问题/起始实体全清掉（只剩最后改的那个空值）。 */
  function syncForm() {
    if (!st.form) return;
    st.form.name = formValue("#plName");
    st.form.question = formValue("#plQuestion");
    st.form.cron = formValue("#plCron");
    st.form.max = Number(formValue("#plMax")) || 1;
    st.form.recent = Number(formValue("#plRecent")) || 0;
    var en = container.querySelector("#plEnabled");
    if (en) st.form.enabled = !!en.checked;
    var rows = container.querySelectorAll("#plSeeds .pl-seedrow");
    var seeds = [];
    for (var i = 0; i < rows.length; i++) {
      var t = rows[i].querySelector('[data-seed="type"]');
      var v = rows[i].querySelector('[data-seed="id"]');
      // 半填的行也留着 —— 报错重画时不能把它吃掉（提交前才过滤）。
      seeds.push({
        type: t ? String(t.value || "") : "",
        id: v ? String(v.value || "") : "",
      });
    }
    st.form.seeds = seeds;
  }

  function blankForm() {
    return {
      id: "", name: "", question: "", cron: "30 7 * * *",
      seeds: [], max: 1, recent: 0, enabled: true,
    };
  }

  function formFromPlan(p) {
    return {
      id: p.id || "",
      name: p.name || "",
      question: p.question || "",
      cron: p.cron || "30 7 * * *",
      seeds: (p.seeds || []).map(function (s) {
        return { type: s.type || "", id: s.id || "" };
      }),
      max: p.max_runs_per_day || 1,
      recent: Number(p.recent_days) || 0,
      enabled: p.enabled !== false,
    };
  }

  async function load() {
    var seq = ++st.seq;
    try {
      var j = await requestJSON("/api/v1/investigation/plans");
      if (seq !== st.seq) return;
      st.items = j.items || [];
      st.max = Number(j.max_plans) || 20;
      st.loaded = true;
      st.err = "";        // 读取成功就撤红条；失败时旧列表留在屏上（⛔ 不清屏）
    } catch (e) {
      if (seq !== st.seq) return;
      // 🔴 旧列表留在屏上（不清屏）；一条都没有时 paintList 会明说「没读到」，
      //    ⛔ 不落进「还没有计划」那一支。
      st.err = "读取计划失败：" + ((e && e.message) || e);
    }
    paintMsg();
    paintList();
  }

  async function toggle(p) {
    st.ok = "";
    st.err = "";
    try {
      await requestJSON("/api/v1/investigation/plans", {
        method: "POST",
        body: JSON.stringify(planPayload(p, { enabled: !(p.enabled !== false) })),
      });
      await load();
    } catch (e) {
      st.err = "切换启用状态失败：" + ((e && e.message) || e);
      paintMsg();
    }
  }

  async function runNow(p) {
    st.ok = "";
    st.err = "";
    st.running = p.id;
    paintList();
    try {
      var j = await requestJSON(
        "/api/v1/investigation/plans/" + encodeURIComponent(p.id) + "/run",
        { method: "POST" });
      // 🔴 `started=false` 是「上一次还在跑」——⛔ 说成已开始。
      st.ok = j && j.started
        ? "「" + p.name + "」已开始试跑 —— 跑完去「研判驾驶舱」看这次的结果（可能要几分钟）。"
        : "这条计划上一次还在跑，等它跑完再试。";
    } catch (e) {
      st.err = "试跑没启动：" + ((e && e.message) || e);
    }
    st.running = "";
    paintMsg();
    paintList();
  }

  async function remove(p) {
    if (st.armed !== p.id) {          // 第一下：进入「确认删除？」状态
      st.armed = p.id;
      paintList();
      return;
    }
    st.armed = "";
    st.ok = "";
    st.err = "";
    try {
      await requestJSON(
        "/api/v1/investigation/plans/" + encodeURIComponent(p.id),
        { method: "DELETE" });
      st.ok = "已删除「" + p.name + "」。";
      await load();
    } catch (e) {
      st.err = "删除失败：" + ((e && e.message) || e);
    }
    paintMsg();
    paintList();
  }

  async function save() {
    if (!st.form) return;
    syncForm();
    var name = String(st.form.name || "").trim();
    var question = String(st.form.question || "").trim();
    var cron = String(st.form.cron || "").trim();
    var max = Number(st.form.max) || 1;
    var recent = Number(st.form.recent) || 0;
    var enabled = st.form.enabled !== false;
    // 半填的起始实体不提交（⛔ 也别把整条计划连坐拦下：类型或值缺一个就跳过这一行）。
    var seeds = (st.form.seeds || []).filter(function (s) {
      return String(s.type || "").trim() && String(s.id || "").trim();
    }).map(function (s) {
      return { type: String(s.type).trim(), id: String(s.id).trim() };
    });
    if (!name) { st.formErr = "计划名称不能为空"; paintForm(); return; }
    if (!question) { st.formErr = "研判问题不能为空"; paintForm(); return; }
    if (cron.split(/\s+/).length !== 5) {
      st.formErr = "触发时间要 5 段 cron（例如每天 07:30 = 30 7 * * *；周日写 7）";
      paintForm();
      return;
    }
    if (!Number.isInteger(recent) || recent < 0 || recent > 3650) {
      st.formErr = "数据范围要填 0~3650 的整数（0 = 不限）";
      paintForm();
      return;
    }
    var body = {
      name: name, question: question, cron: cron, seeds: seeds,
      max_runs_per_day: max, enabled: enabled,
      recent_days: recent,
    };
    var hadId = !!st.form.id;
    if (hadId) body.id = st.form.id;
    st.saving = true;
    st.formErr = "";
    paintForm();
    try {
      await requestJSON("/api/v1/investigation/plans", {
        method: "POST", body: JSON.stringify(body),
      });
      st.ok = hadId ? "计划已更新。" : "计划已创建，到点会自动跑。";
      st.err = "";
      st.form = null;
      st.saving = false;
      paintForm();
      paintMsg();
      await load();
    } catch (e) {
      // 🔴 保存失败**不收面板**：用户填的东西还在，改一处再点保存即可。
      st.saving = false;
      st.formErr = "保存失败：" + ((e && e.message) || e);
      paintForm();
    }
  }

  function openForm(plan) {
    st.form = plan ? formFromPlan(plan) : blankForm();
    st.formErr = "";
    st.armed = "";
    paintForm();
    paintList();
    var first = container.querySelector("#plName");
    if (first) first.focus();
  }

  container.querySelector("#plRefresh").addEventListener("click", function () {
    st.err = "";
    load();
  });
  container.querySelector("#plNew").addEventListener("click", function () {
    if (st.items.length >= st.max) {
      st.err = "本空间最多 " + st.max + " 条计划，先删一条再建。";
      paintMsg();
      return;
    }
    openForm(null);
  });

  // 事件委托：列表每画一次 innerHTML 都是新的 ⇒ 用冒泡而不是逐个绑定。
  wrap.addEventListener("click", function (e) {
    var t = e.target && e.target.closest ? e.target.closest("[data-act]") : null;
    if (!t) return;
    var act = t.getAttribute("data-act");
    if (act === "new") { openForm(null); return; }
    if (act === "retry") { st.err = ""; load(); return; }
    var id = t.getAttribute("data-id");
    var p = id ? findPlan(id) : null;
    if (act === "edit" && p) { openForm(p); return; }
    if (act === "toggle" && p) { toggle(p); return; }
    if (act === "run" && p) { runNow(p); return; }
    if (act === "del" && p) { remove(p); return; }
  });

  container.querySelector("#plForm").addEventListener("click", function (e) {
    var t = e.target && e.target.closest ? e.target.closest("[data-act]") : null;
    if (!t) {
      var preset = e.target && e.target.closest ? e.target.closest("[data-cron]") : null;
      if (preset) {
        var cron = preset.getAttribute("data-cron");
        var input = container.querySelector("#plCron");
        if (input) input.value = cron;
        var all = container.querySelectorAll("[data-cron]");
        for (var i = 0; i < all.length; i++) {
          all[i].classList.toggle("on", all[i] === preset);
        }
      }
      return;
    }
    var act = t.getAttribute("data-act");
    if (act === "cancel") { st.form = null; st.formErr = ""; paintForm(); return; }
    if (act === "save") { save(); return; }
    if (act === "addseed") {
      var holder = container.querySelector("#plSeeds");
      var count = holder.querySelectorAll(".pl-seedrow").length;
      if (count >= 20) {
        st.formErr = "起始实体最多 20 个";
        paintForm();
        return;
      }
      holder.insertAdjacentHTML("beforeend", seedRowHTML({ type: "", id: "" }));
      return;
    }
    if (act === "rmseed") {
      var row = t.closest(".pl-seedrow");
      if (row) row.remove();
      return;
    }
  });

  await load();
}
