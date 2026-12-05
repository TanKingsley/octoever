/* ═══════════════════════════════════════════════════════════════════════
   接真数据：**「研判总览」+「研判报告库」+「重复警情与串并」+「研判图谱」+
   「重点人员与布控（批 1：人员主索引/一人一档）」**。
   重点人员页读 `/api/v1/investigation/personnel/*`；人员索引由客户库
   `case_suspect / case_victim` 归并成元库派生表，⛔ 不写客户库、⛔ 不画假人口。
   布控规则/命中是后续批次，未落地前页面上不出现“已布控”。

   ## 为什么是这四页

   四页都**不需要任何新口径**：
   - 总览 —— 「研判」首页该回答的是「跑得怎么样、哪几件要我处理」：
     运行台账（`/investigation/overview`）+ 自动研判计划 + 报告运行记录 +
     串并处置留痕，四块一屏。案件数/辖区分布/数据源心跳**不在这屏**
     （大屏与侧栏页脚各归各）；「预警流」没有线索表 —— 那一栏曾经是它，
     2026-11-29 起整屏不再出现；
   - 报告库 —— `GET /api/v1/reports/runs` 形状最稳（`report/store.py::list_runs`）；
   - 串并屏 —— 处置留痕现成（`/api/v1/investigation/clusters/decisions`），
     而「候选簇」本来就不落库（见下面「串并屏」那一节），屏上说的必须是这件事本身；
   - 研判图谱 —— `POST /api/v1/entity-graph/query` 真跑一次（要花模型 token）。
     2026-11-29 起它也是唯一的研判入口：原「研判工作台」与它同链路，已合并。

   还没接的（"重复警情"定义、重点人员库、线索落库）都还没定，
   先接等于把假数据换成假接口。

   ## 四条纪律

   1. **失败不回落 mock**：读取失败就显示失败原因，⛔ 别悄悄用演示数据冒充
      （用户会拿它当本空间的事实）。进页第一件事是把右侧假报告的正文清掉。
   2. **一律 `esc()`**：报告标题来自用户输入/模型生成，直接拼进 innerHTML 就是注入面
      —— 这份源码其余页还是 `innerHTML` 拼的，那是待还的债，不是可以照着抄的范式。
   3. **`gap_count` 按三态显示**：`null` = 不知道（旧记录）· `0` = 无缺口 · `>0` = 几项。
      ⛔ 别把 `null` 画成 `0`（`report/store.py::_gap_count_of` 特意分开，见
      [[cost-cache-token-display-b]] 的三态口径）。
   4. **不改 `views.js`**：只包一层 `FW.switch`，后续换真实渲染时删掉本文件即可。
      ⚠️ `FW.init` 在 `views.js` 末尾已经跑过一次，本文件在其后加载 —— 所以
      「直接以 `#reports` 打开」那条路径要单独补一次（见文件末尾）。
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";

  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ESC[c]);

  /** 服务端的取值域（`models/report.py:49-52`），照原义翻译，⛔ 不另起措辞。 */
  const STATUS_TEXT = { ok: "全部取到", partial: "有缺口", failed: "一个都没取到" };
  const TRIGGER_TEXT = { chat: "即时", schedule: "定时",
                         cluster: "串并报告" };

  /** 本会话缓存的运行记录（点击左列时按序号取）。 */
  let runs = [];
  /** 每次进页都重新拉；用序号标记丢弃过期响应（快速来回切页时）。 */
  let seq = 0;

  function cardByTitle(container, title) {
    return Array.prototype.find.call(container.querySelectorAll(".card"), (c) => {
      const h = c.querySelector(".card-hd h3");
      return h && h.textContent.trim() === title;
    });
  }

  async function getJSON(url) {
    // 会话是 httpOnly cookie（`stores/app.js:11`）⇒ 同源请求自带凭证，⛔ 不注入 Authorization。
    const r = await fetch(url, {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }

  function fmtTime(s) {
    // `created_at` 服务端已格式化（`%Y-%m-%d %H:%M:%S`），只削到月-日 时:分。
    return String(s || "").slice(5, 16).replace("T", " ");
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
      ".rp-grid{grid-template-columns:459px minmax(0,1fr);align-items:stretch;" +
        "height:calc(100vh - 30px);min-height:0}" +
      ".rp-listcard{display:flex;flex-direction:column;min-height:0}" +
      ".rp-listcard .card-bd.rp-list{padding:4px 10px 8px;flex:1;min-height:0;" +
        "max-height:none;overflow:auto}" +
      ".rp-grid>.card:not(.rp-listcard){display:flex;flex-direction:column;min-height:0}" +
      ".rp-grid>.card:not(.rp-listcard)>.card-bd{flex:1;min-height:0;overflow:auto}" +
      ".content:has(.rp-grid){overflow:hidden;padding-bottom:8px}" +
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
      ".rp-doc{padding:2px 2px 0}" +
      ".rp-doc-sec{margin:0 0 18px}" +
      ".rp-doc-sec h3{margin:0 0 8px;padding-bottom:5px;font-size:15px;font-weight:700;" +
        "font-family:\"Noto Serif SC\",\"Songti SC\",SimSun,serif;color:var(--ink);" +
        "border-bottom:1px solid var(--rule-soft)}" +
      ".rp-doc-sec p{margin:0 0 7px;font-size:12.5px;line-height:1.9;color:var(--ink-2);" +
        "text-indent:2em}" +
      ".rp-doc-tblwrap{margin-top:8px;border:1px solid var(--rule-soft);border-radius:6px;" +
        "overflow:auto}" +
      ".rp-doc-tbl{width:100%;border-collapse:collapse;font-size:11.5px;min-width:640px}" +
      ".rp-doc-tbl th,.rp-doc-tbl td{padding:6px 8px;border-bottom:1px solid var(--rule-soft);" +
        "text-align:left;vertical-align:top;line-height:1.6}" +
      ".rp-doc-tbl th{background:var(--surface-3);color:var(--ink-3);font-weight:600;" +
        "white-space:nowrap}" +
      ".rp-doc-tbl td{color:var(--ink-2)}" +
      ".rp-doc-tbl tr:last-child td{border-bottom:0}" +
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
      "@media (max-width:1080px){.rp-grid{grid-template-columns:1fr;height:auto}" +
        ".rp-listcard .card-bd.rp-list{max-height:none}" +
        ".content:has(.rp-grid){overflow:auto;padding-bottom:22px}}";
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

  function clusterReportBodyHTML(d) {
    const secs = Array.isArray(d.sections) ? d.sections : [];
    if (!secs.length) {
      return '<div class="rp-empty">这份串并报告没有保存章节正文。</div>';
    }
    const body = secs.map(function (sec) {
      const paras = (Array.isArray(sec.narrative) ? sec.narrative : [])
        .map(function (p) { return "<p>" + esc(p) + "</p>"; }).join("");
      const tbl = sec.table && Array.isArray(sec.table.columns)
        ? '<div class="rp-doc-tblwrap"><table class="rp-doc-tbl"><thead><tr>' +
          sec.table.columns.map(function (c) {
            return "<th>" + esc(c) + "</th>";
          }).join("") + "</tr></thead><tbody>" +
          (sec.table.rows || []).map(function (row) {
            return "<tr>" + (row || []).map(function (cell) {
              return "<td>" + esc(cell === null || cell === undefined
                ? "—" : cell) + "</td>";
            }).join("") + "</tr>";
          }).join("") + "</tbody></table></div>"
        : "";
      return '<section class="rp-doc-sec"><h3>' + esc(sec.heading || "") +
        "</h3>" + paras + tbl + "</section>";
    }).join("");
    return '<div class="rp-doc">' + body +
      '<div class="rp-foot">生成于 ' + esc(d.created_at || "—") +
      " · 运行 id <code>" + esc(d.id || "—") + "</code></div></div>";
  }

  function runBodyHTML(d) {
    if (String(d.report_id || "") === "cluster_similarity") {
      return clusterReportBodyHTML(d);
    }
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

  /* ═════════════════════════════════════════════════════════════════════
     串并屏：**特征相似簇**（`entity_graph/similarity_*`）的处置台。

     候选簇来自 `GET /entity-graph/similarity/candidates`：瘦身载荷随研判台账 /
     全库挖掘快照落库，带簇 id、成员编号、**成员一行明细**（时间·地点·原文概要·
     与簇心相似度）和各维依据 ⇒ 右栏可以照实画「重复警情明细 + 串并依据」。

     ⚠️ 别和「研判图谱」的簇混：那边是 `cluster.py` 按「≥2 起案件共用同一身份
       实体」连通分组，**没有**四维权重（这也是 2026-11-29 撤掉原型
       「串并依据 · 四维权重 35/25/20/20」的原因）。本屏的簇来自
       `build_candidates()`，weight/score 都是真算出来的。
     ═════════════════════════════════════════════════════════════════════ */

  // 🔴 平台只做「串案」线索，**不做并案**（并案是侦查机关的合并决定）。
  const DECISION_TEXT = { confirmed: "已确认串案", excluded: "已排除" };
  const DECISION_TAG = { confirmed: "green", excluded: "red" };

  /** 两个端点各读各的：一个失败不该把另一个也拖成空。 */
  async function fetchSafe(url) {
    try {
      return { ok: true, data: await getJSON(url) };
    } catch (e) {
      return { ok: false, error: e.message };
    }
  }

  /** POST + 读 JSON，**永不抛**：回 `{ok, data}` 或 `{ok:false, error, status}`。
   *  🔴 `status` 要带出来：`404` = 指标不存在/不可见（写「未配置」），
   *  与「取数报错」是两件事，⛔ 都画 0。`detail` 可能是对象（400 校验），
   *  只认字符串那一份，其余给 HTTP 码。 */
  /** PUT + 读 JSON，**永不抛**（同 `postSafe` 的形状；布局保存用）。 */
  async function putSafe(url, body) {
    try {
      const r = await fetch(url, {
        method: "PUT",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body || {}),
      });
      let data = null;
      try { data = await r.json(); } catch (e) { data = null; }
      if (!r.ok) {
        const raw = data && data.detail;
        return {
          ok: false,
          status: r.status,
          error: typeof raw === "string" && raw ? raw : ("HTTP " + r.status),
        };
      }
      return { ok: true, status: r.status, data: data };
    } catch (e) {
      return { ok: false, status: 0, error: e.message };
    }
  }

  async function postSafe(url, body) {
    try {
      const r = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body || {}),
      });
      let data = null;
      try { data = await r.json(); } catch (e) { data = null; }
      if (!r.ok) {
        const raw = data && data.detail;
        return {
          ok: false,
          status: r.status,
          error: typeof raw === "string" && raw ? raw : ("HTTP " + r.status),
        };
      }
      return { ok: true, status: r.status, data: data };
    } catch (e) {
      return { ok: false, status: 0, error: e.message };
    }
  }

  function fmtISO(s) {
    // 这两个端点给的是 `datetime.isoformat()`（T 分隔），转屏上是 `MM-DD HH:MM`。
    const t = String(s || "");
    return t ? t.slice(5, 16).replace("T", " ") : "";
  }

  /** 串并屏的一次渲染状态。换页会重建 container ⇒ 每次 loadClusters 覆写。
   *  `items` = 本次候选簇（合并处置行后）+ 没有对应候选的历史处置行，一份列表。 */
  const cluState = {
    rows: [], cands: [], items: [], sim: null, runs: null,
    filter: "all", busy: "", busyAct: "", confirmClear: "",
    err: "", bd: null, container: null,
    // 从人员档案/命中行点「串并」带过来的簇 id；loadClusters 选中后即清空。
    pendingCid: "",
    // 右栏画的是「选中的那一个簇」：摘要+按钮 / 相似度构成 / 簇内警情明细。
    sel: "", bdSummary: null, bdBasis: null, bdCases: null,
    // 明细表排序（跨簇保留：换个簇还按同一列看）。key 为空 = 服务端顺序。
    sort: { key: "", dir: -1 },
  };

  /** 案件 → 串并屏：在最近一次候选快照里找含该案的簇，带到串并屏选中。
   *  🔴 只读快照，不重新挖掘；找不到就如实说，⛔ 不把用户带到空屏还装作已定位。 */
  async function openClusterForCase(caseId, hintEl) {
    const cid = String(caseId || "").trim();
    if (!cid) return;
    if (hintEl) {
      hintEl.textContent = "正在查找这起案件的串并簇…";
      hintEl.className = "psn-note";
    }
    const r = await fetchSafe(
      "/api/v1/entity-graph/similarity/candidates");
    const payload = r.ok && r.data && r.data.evaluated === true
      ? r.data.payload : null;
    const clusters = payload && Array.isArray(payload.clusters)
      ? payload.clusters : [];
    const target = clusters.find(function (c) {
      return (c.members || []).some(function (m) {
        // 瘦身快照的 members 是案件 id 字符串；防御旧结果/对象成员。
        const mid = m && typeof m === "object" ? m.case_id : m;
        return String(mid) === cid;
      });
    });
    if (target && target.id) {
      cluState.pendingCid = String(target.id);
      FW.switch("clusters");
      return;
    }
    const msg = !r.ok
      ? "读取串并结果失败：" + (r.error || "未知错误")
      : (r.data && r.data.evaluated === true
        ? "最近一次串并结果里没有这起案件。"
        : "还没有可用的串并结果，先在「重复警情与串并」里挖掘一次。");
    if (hintEl) {
      hintEl.textContent = msg;
      hintEl.className = "psn-note err";
    } else {
      psnHitMsg(msg, true);
    }
  }

  /** 人员 → 研判图谱：只把问题**预填**进输入框，⛔ 不自动跑（会花模型 token）。 */
  async function openGraphForPerson(person) {
    const name = String(person
      && (person.name || person.person_name) || "").trim();
    const pid = String(person && (person.id || person.person_id) || "");
    const samePerson = !pid || pid === psnState.selected;
    let idCard = String((samePerson && psnState.plain
                         && psnState.plain.id_card || [])[0]
                        || person && person.id_card || "").trim();
    let phone = String((samePerson && psnState.plain
                        && psnState.plain.phone || [])[0] || "").trim();
    const ds = psnState.dsId;
    if ((!idCard || !phone) && pid && ds) {
      const r = await fetchSafe("/api/v1/investigation/personnel/" +
        encodeURIComponent(pid) + "/identifiers/reveal?datasource_id=" +
        encodeURIComponent(ds));
      if (r.ok) {
        const items = (r.data || {}).items || [];
        const hit = items.find(function (x) {
          return x.kind === "id_card" && x.value;
        });
        const tel = items.find(function (x) {
          return x.kind === "phone" && x.value;
        });
        if (!idCard && hit) idCard = String(hit.value);
        if (!phone && tel) phone = String(tel.value);
      }
    }
    const mask = String(person && person.id_card_mask || "").trim();
    const idText = idCard || phone || mask;
    if (!name && !idText) return;
    FW.pendingGraphQuery = "研判重点人员" + (name || "（未具名）") +
      (idText ? "（" + idText + "）" : "") +
      "涉及的案件、账户、设备、同案关系与活动轨迹，找出可疑关联。";
    FW.switch("graph");
  }

  /** 串并屏专用样式（一次注入；⛔ 别改 framework.css —— 那是三个包共用的）。 */
  function ensureCluStyle() {
    if (document.getElementById("live-clu-style")) return;
    const s = document.createElement("style");
    s.id = "live-clu-style";
    s.textContent = [
      ".clu-stats{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px}",
      ".clu-stat{flex:1;min-width:92px;background:var(--surface-2);" +
        "border:1px solid var(--rule-soft);border-radius:9px;padding:9px 11px}",
      ".clu-stat .n{font-size:21px;font-weight:700;line-height:1.15;" +
        "font-variant-numeric:tabular-nums}",
      ".clu-stat .l{font-size:11.5px;color:var(--ink-3);margin-top:2px}",
      ".clu-tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px}",
      ".clu-tab{font:inherit;line-height:1.5;font-size:12px;padding:4px 11px;" +
        "border-radius:999px;border:1px solid var(--line);background:transparent;" +
        "color:var(--ink-2);cursor:pointer}",
      ".clu-tab:hover{border-color:var(--accent);color:var(--accent)}",
      ".clu-tab.on{background:var(--accent-soft);border-color:var(--accent);" +
        "color:var(--accent);font-weight:600}",
      ".clu-tab .c{opacity:.7;margin-left:3px}",
      // 台账卡：标题=手法短语，右上角=相似度（大字）+ 下方一行小字说明，
      // 再下面一颗建议药丸。⛔ 成员编号 / 各维分值 / 卡内按钮都不再进卡。
      // 标题字体选**楷体**：中文标题用黑体像按钮、用等宽会把 15 个字摊成一排方格
      // （且各系统纯等宽中文字形不统一）；楷体像卷宗标题，贴合「警情原文截句」的来源。
      // ⚠️ 只改 `.clu-grid` 前缀下的卡 —— `.cluster-item` 还被金融/口岸包共用。
      // 卡片高度按现有垂直节奏压到约 7/8（用户 2026-12-01：「高度调到现有的 7/8」）：
      // 只收上下 padding / 块间距，⛔ 不动字号与横向宽度。
      ".clu-grid .cluster-item{padding:11px 16px 10px;border-radius:12px;" +
        "margin-bottom:7px;border-left:3px solid transparent}",
      ".clu-grid .cluster-item.cand{border-left-color:var(--accent)}",
      ".clu-grid .cluster-item .top{align-items:flex-start;gap:14px;margin-bottom:4px}",
      ".clu-grid .cluster-item .top .name{flex:1;min-width:0;" +
        'font-family:"Kaiti SC",KaiTi,STKaiti,"Kaiti TC",serif;' +
        "font-size:18px;font-weight:700;line-height:1.4;letter-spacing:.01em}",
      ".clu-grid .cluster-item .dims{margin:0;font-size:11.5px;" +
        "color:var(--ink-3);font-variant-numeric:tabular-nums}",
      // 右上角：数字（26px）+ 下面「相似度」小字（说明口径，单看一个裸百分比没意义）
      ".clu-scorebox{display:flex;flex-direction:column;align-items:flex-end;" +
        "flex:none;margin-left:10px}",
      ".clu-score{font-size:26px;font-weight:700;line-height:1;color:var(--accent);" +
        "font-variant-numeric:tabular-nums}",
      ".clu-score i{font-size:13px;font-style:normal;font-weight:600;margin-left:1px}",
      // 相似度数字与右栏条同一套六档（cluBarTier），同色相只调不透明度。
      ".clu-score.lv1{opacity:.42}",
      ".clu-score.lv2{opacity:.55}",
      ".clu-score.lv3{opacity:.68}",
      ".clu-score.lv4{opacity:.79}",
      ".clu-score.lv5{opacity:.90}",
      ".clu-score.lv6{opacity:1}",
      ".clu-score.na{font-size:20px;color:var(--ink-3)}",
      ".clu-score-cap{font-size:10.5px;color:var(--ink-3);letter-spacing:.14em;" +
        "margin-top:5px;padding-right:1px}",
      ".clu-pill-row{margin-top:5px}",
      ".clu-pill{display:inline-flex;align-items:center;font-size:11.5px;line-height:1.6;" +
        "padding:1px 10px;border-radius:999px;border:1px solid var(--rule-soft);" +
        "background:var(--surface-2);color:var(--ink-2)}",
      ".clu-pill .sep{margin:0 5px;opacity:.6}",
      ".clu-pill.ok{background:var(--accent-soft);border-color:var(--accent);" +
        "color:var(--accent);font-weight:600}",
      ".clu-pill.warn{border-color:var(--amber);color:var(--amber)}",
      ".clu-pill.bad{border-color:var(--red);color:var(--red)}",
      ".clu-pill.na{color:var(--ink-3)}",
      // 重点标签：一簇一样（贡献最大的一维 / 时段规律 / 地点集中度）
      ".clu-tags{display:flex;flex-wrap:wrap;gap:6px;margin-top:5px}",
      ".clu-tag{max-width:100%;overflow:hidden;text-overflow:ellipsis;" +
        "white-space:nowrap;font-size:11px;line-height:1.6;padding:1px 8px;" +
        "border-radius:6px;background:var(--surface-2);" +
        "border:1px solid var(--rule-soft);color:var(--ink-2)}",
      ".mem-chips{display:flex;flex-wrap:wrap;gap:5px;margin:7px 0 8px}",
      ".mem-chip{font-size:11px;padding:1px 7px;border-radius:5px;" +
        "background:var(--surface-2);border:1px solid var(--rule-soft);" +
        "color:var(--ink-2);font-variant-numeric:tabular-nums}",
      ".mem-none{font-size:11.5px;color:var(--ink-3)}",
      ".cluster-item.cand{border-left:3px solid var(--accent);cursor:pointer}",
      ".clu-note{font-size:12px;color:var(--ink-3);line-height:1.65}",
      ".clu-sim{background:var(--surface-2);border:1px solid var(--rule-soft);" +
        "border-radius:9px;padding:10px 12px;font-size:12.5px;line-height:1.72;" +
        "margin-top:9px}",
      ".clu-sim .h{font-weight:600;margin-bottom:3px;font-size:13px}",
      ".clu-sim .h .tag{margin-left:6px;vertical-align:1px}",
      // 右① 明细：表头 + 一案一条（编号 · 时间 · 地点 · 概要 · 相似度）
      ".clu-dh{margin-bottom:11px;padding-bottom:9px;border-bottom:1px solid var(--rule-soft)}",
      ".clu-dh .t{font-weight:700;font-size:13.5px;display:flex;align-items:center;" +
        "justify-content:space-between;gap:8px}",
      ".clu-dh .m{font-size:11.5px;color:var(--ink-3);margin-top:3px}",
      // 左 459px（= 原 510 的 9/10，用户 2026-12-01：「左侧串并处置台账再窄一点」）；
      // 整屏**不滚**，只有卡内 `.card-bd` 自己滚。
      // 🔴 高度 = 视口 - 上 padding 22 - 下 padding 8，**⛔ 不减顶栏 56**：
      //    `framework.js::switch` 把顶栏在非 overview 页 `display:none` 掉了，
      //    这里减 56 会白白在底部留一条 56px 的缝（用户实测「底部空隙太大」）。
      //    先例：图谱页 `.gp-page` 同样按 `100vh - 44px`（22+22）算。
      ".clu-grid{grid-template-columns:459px minmax(0,1fr);align-items:stretch;" +
        "height:calc(100vh - 30px)}",
      ".clu-grid>.clu-left{height:100%;min-height:0;display:flex;flex-direction:column}",
      ".clu-grid>.clu-left>.card{flex:1}",
      ".clu-grid .card{min-height:0;display:flex;flex-direction:column}",
      ".clu-grid .card-hd{flex-shrink:0}",
      ".clu-grid .card>.card-bd{flex:1;min-height:0;overflow-y:auto}",
      // 左栏：「统计条 / 来源提示 / 筛选页签」**钉住**，只有下面的候选项列表滚
      // （用户：「上方的卡片能不能固定不要滑动，滑动的只是下方的具体卡片」）。
      // 所以左卡的 `.card-bd` 自己不滚、内边距交给两段子块；右栏两张卡仍是整块滚。
      ".clu-grid>.clu-left>.card>.card-bd{display:flex;flex-direction:column;" +
        "padding:0;overflow:hidden}",
      ".clu-fixed{flex:none;padding:16px 18px 10px}",
      ".clu-scroll{flex:1;min-height:0;overflow-y:auto;padding:0 18px 16px}",
      // 空态/读取中直接挂在 `.card-bd` 上（没有 clu-fixed 包着）时补回缩进
      ".clu-grid>.clu-left>.card>.card-bd>.empty{padding:16px 18px}",
      // 整页不滚：`content` 自己也是滚动容器，高度算准后再挡一道（取整差 1px 就会出条）。
      ".content:has(.clu-grid){overflow:hidden;padding-bottom:8px}",
      // 右上 / 右下各占一半
      ".clu-grid .right-col{grid-template-columns:minmax(0,1fr);" +
        "grid-template-rows:1fr 1fr;height:100%;min-height:0;align-items:stretch}",
      ".clu-top{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,0.7fr);" +
        "gap:20px;align-items:start;height:100%}",
      "@media (max-width:1180px){.clu-grid{height:auto;grid-template-columns:minmax(0,1fr)}" +
        ".clu-grid>.clu-left{height:auto}" +
        ".clu-grid .right-col{grid-template-rows:none;height:auto}" +
        ".clu-top{grid-template-columns:minmax(0,1fr);height:auto}}",
      // 研判摘要 = 叙述（分段）：13px / 行高 1.8 / 段间 8px，读起来像一段人话，
      // ⛔ 退回「规模｜时间｜空间」那种结构化清单（用户：「而不是一些结构化的东西」）。
      // 🔴 行高与段距是**高度预算**：整卡不滚（用户：「不需要有下滑按钮」），
      //    改大就会撑出滚动条。
      ".clu-narr{margin:2px 0 10px}",
      // 中文段落：首行缩进两字；分段由 `cluNarrHTML` 生成，⛔ 一整坨。
      ".clu-narr p{margin:0 0 8px;font-size:13px;line-height:1.8;color:var(--ink-2);" +
        "text-indent:2em}",
      ".clu-narr p:last-child{margin-bottom:0}",
      ".clu-narr b{color:var(--ink);font-weight:600}",
      // 处置按钮：比全局 `.btn.sm` 大一号（用户：「里面的几个按钮弄大点吧」）。
      // 用 `.clu-acts .btn` 同权重但注入更晚 ⇒ 稳定盖过 `.btn.sm`；⛔ 改全局按钮。
      ".clu-acts{display:flex;flex-wrap:wrap;gap:9px;margin-top:2px}",
      ".clu-acts .btn{font-size:13.5px;padding:8px 18px;border-radius:8px;" +
        "line-height:1.25;min-height:34px}",
      ".clu-acts .btn[disabled]{opacity:.55;cursor:progress}",
      ".clu-acts .btn[aria-busy=\"true\"]{opacity:.75;cursor:progress;" +
        "box-shadow:inset 0 0 0 1px var(--accent)}",
      ".clu-src{font-size:11.5px;color:var(--ink-3);margin-top:8px;line-height:1.5}",
      // 簇内警情明细：**真表格**（thead 列名可点排序）。
      // ⛔ 不用 div 拼列：列名要能点排序、要能贴顶、读屏也要认得这是表。
      ".clu-tbl{width:100%;border-collapse:collapse;table-layout:fixed;font-size:12px}",
      // 表头贴顶：整卡滚动时列名不跟着滚走（`.card-bd` 是滚动容器）
      ".clu-tbl thead th{position:sticky;top:0;z-index:1;background:var(--surface-2);" +
        "font-size:11.5px;font-weight:600;color:var(--ink-3);text-align:left;" +
        "padding:6px 8px;border-bottom:1px solid var(--rule-soft);white-space:nowrap;" +
        "cursor:pointer;user-select:none}",
      ".clu-tbl thead th:hover{color:var(--accent)}",
      ".clu-tbl thead th.on{color:var(--accent);background:var(--accent-soft)}",
      ".clu-tbl thead th .arr{font-size:9.5px;opacity:.45;margin-left:4px}",
      ".clu-tbl thead th.on .arr{opacity:1}",
      ".clu-tbl th:nth-child(1),.clu-tbl td:nth-child(1){width:96px}",
      ".clu-tbl th:nth-child(2),.clu-tbl td:nth-child(2){width:132px}",
      ".clu-tbl th:nth-child(5),.clu-tbl td:nth-child(5){width:66px}",
      ".clu-tbl th.num,.clu-tbl td.num{text-align:right}",
      // 行高：12px × 1.55 + 14×2 + 1px 边框 ≈ 47.6px，约等于旧版（31.6px）的 1.5 倍
      // ——用户：「行高再加高现在的 1/2」。
      ".clu-tbl tbody td{padding:14px 8px;vertical-align:middle;" +
        "border-bottom:1px dashed var(--rule-soft);" +
        "overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
      // 概要列：数据保留 200 字（案件独有），表格只显示两行，悬浮看全文。
      // 🔴 截断放在**内层 span**：td 上写 display:-webkit-box 会丢掉 table-cell，
      //    vertical-align:middle 失效，概要就不会垂直居中了。
      ".clu-tbl tbody td:nth-child(4){white-space:normal}",
      ".clu-tbl tbody td:nth-child(4) .clu-sum{display:-webkit-box;" +
        "-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;" +
        "line-height:1.45;text-align:left}",
      ".clu-tbl tbody tr:hover td{background:var(--surface-2)}",
      ".clu-tbl tbody tr:last-child td{border-bottom:none}",
      ".clu-tbl td.cid{font-weight:600;color:var(--ink);" +
        "font-variant-numeric:tabular-nums}",
      ".clu-tbl td.sim{font-weight:700;color:var(--accent);" +
        "font-variant-numeric:tabular-nums}",
      // 右② 依据：一维一块 —— 名称 + 大数字 / 进度条 / 权重·贡献注释。
      // 条色按得分分六档（<50 / 50~70 / 70~75 / 75~80 / 80~85 / ≥85）：**同一色相调不透明度**，
      // 深色模式下同样是「越深越亮」，⛔ 换色相（会跟「重点」标签的强调色打架）。
      // 间距是高度预算的一部分 —— 整卡不滚，不要再放大。
      ".clu-bar{margin-bottom:11px}",
      ".clu-bar .lb{display:flex;align-items:baseline;justify-content:space-between;" +
        "gap:10px;margin-bottom:5px}",
      ".clu-bar .lb .nm{font-size:13px;font-weight:600;color:var(--ink)}",
      ".clu-bar .lb .v{font-size:17px;font-weight:700;line-height:1;" +
        "color:var(--ink-2);font-variant-numeric:tabular-nums}",
      ".clu-bar .lb .v i{font-size:11px;font-style:normal;font-weight:600;" +
        "margin-left:1px}",
      ".clu-bar.lv3 .lb .v, .clu-bar.lv4 .lb .v, .clu-bar.lv5 .lb .v{color:var(--ink)}",
      ".clu-bar.lv6 .lb .v{color:var(--accent)}",
      ".clu-bar .track{height:9px;border-radius:5px;background:var(--surface-2);" +
        "border:1px solid var(--rule-soft);overflow:hidden}",
      ".clu-bar .track i{display:block;height:100%;border-radius:4px;" +
        "background:var(--accent);opacity:.30}",
      ".clu-bar.lv2 .track i{opacity:.43}",
      ".clu-bar.lv3 .track i{opacity:.56}",
      ".clu-bar.lv4 .track i{opacity:.69}",
      ".clu-bar.lv5 .track i{opacity:.83}",
      ".clu-bar.lv6 .track i{opacity:1}",
      // 缺数据：**虚线空槽 + 灰字**，与「得分 0」在形状上就能分开（⛔ 只靠颜色，
      // 也⛔ 画成一根空实心条 —— 那读起来就是 0%）。小字写「缺数据」本身带语义。
      ".clu-bar.na .lb .nm{color:var(--ink-3)}",
      ".clu-bar.na .lb .v{font-size:12px;font-weight:600;color:var(--ink-3)}",
      ".clu-bar.na .track{background:transparent;border-style:dashed}",
      ".clu-bar .sub{font-size:11px;color:var(--ink-3);margin-top:4px;" +
        "font-variant-numeric:tabular-nums}",
      ".clu-basis-meta{font-size:11.5px;color:var(--ink-3);margin:2px 0 8px;" +
        "font-variant-numeric:tabular-nums}",
      // 加权模型：**常驻只显示各维权重**（用户：「直接显示的应该是各部分维度的权重」）；
      // 口径说明（权重相加 / eps / 覆盖范围）收进标题右侧的 ⓘ，悬停或键盘聚焦才出现
      // （用户：「要不在加权模型右侧加个 svg，悬停时显示这部分内容」）。
      // ⛔ 颜色图例 —— 高度预算有限，整卡不滚。
      ".clu-model{margin-top:9px;padding-top:8px;" +
        "border-top:1px dashed var(--rule-soft);font-size:11.5px;line-height:1.65;" +
        "color:var(--ink-3)}",
      ".clu-model .h{display:flex;align-items:center;gap:5px;" +
        "font-size:11.5px;font-weight:600;color:var(--ink-2);" +
        "margin-bottom:3px}",
      // ⓘ：悬停解释「怎么读公式」；不做下划线/按钮外观。
      ".clu-info{position:relative;display:inline-flex;align-items:center;" +
        "color:var(--ink-3);cursor:default}",
      ".clu-info:hover,.clu-info:focus-visible{color:var(--accent);outline:none}",
      ".clu-info svg{display:block}",
      ".clu-info::after{content:attr(data-tip);position:absolute;right:-4px;" +
        "bottom:calc(100% + 7px);z-index:40;width:max-content;max-width:250px;" +
        "white-space:pre-line;padding:7px 10px;border-radius:8px;background:var(--panel);" +
        "color:var(--ink-2);border:1px solid var(--line);box-shadow:var(--shadow);" +
        "font-size:11.5px;font-weight:400;line-height:1.55;letter-spacing:0;" +
        "opacity:0;visibility:hidden;transform:translateY(2px);pointer-events:none;" +
        "transition:opacity .12s ease,transform .12s ease}",
      ".clu-info:hover::after,.clu-info:focus-visible::after{opacity:1;" +
        "visibility:visible;transform:none}",
      // 权重公式：只占一行，超宽省略；完整公式在 title 里。
      ".clu-model .wts{font-variant-numeric:tabular-nums;" +
        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}",
      ".clu-model b{color:var(--ink-2)}",
      ".clu-more{margin-top:10px;border-top:1px dashed var(--rule-soft);padding-top:8px}",
      ".clu-more summary{font-size:11.5px;color:var(--ink-3);cursor:pointer}",
      ".clu-more .clu-note{margin-top:6px}",
      ".clu-err{margin-bottom:10px;padding:7px 10px;border-radius:7px;" +
        "background:var(--accent-soft);border:1px solid var(--red);color:var(--red);" +
        "font-size:12px}",
      ".clu-go{display:inline-block;margin-top:10px;text-decoration:none}",
    ].join("");
    document.head.appendChild(s);
  }

  /** DELETE + 读 JSON，永不抛。404（本来就没判过）按成功处理（幂等）。 */
  async function delSafe(url) {
    try {
      const r = await fetch(url, { method: "DELETE", credentials: "same-origin" });
      let data = null;
      try { data = await r.json(); } catch (e) { data = null; }
      if (!r.ok && r.status !== 404) {
        const raw = data && data.detail;
        return { ok: false, status: r.status,
          error: typeof raw === "string" && raw ? raw : ("HTTP " + r.status) };
      }
      return { ok: true, status: r.status, data: data };
    } catch (e) {
      return { ok: false, status: 0, error: e.message };
    }
  }

  function cluChips(members) {
    const list = Array.isArray(members) ? members.map(String).filter(Boolean) : [];
    if (!list.length) {
      return '<div class="mem-chips"><span class="mem-none">' +
        "这次处置没记成员（旧记录）</span></div>";
    }
    const show = list.slice(0, 12);
    const rest = list.length - show.length;
    return '<div class="mem-chips">' +
      show.map(function (m) { return '<span class="mem-chip">' + esc(m) + "</span>"; }).join("") +
      (rest > 0 ? '<span class="mem-chip">+' + rest + "</span>" : "") +
      "</div>";
  }

  /** 卡片标题：服务端从**簇心原文**截出的手法短语（如「破坏U型锁入室盗窃」），
   *  不是词表拼接、⛔ 前端也不再改口径。旧结果没有 `title` ⇒ 退回共同手法词，
   *  再没有才用 label —— 总比空泛的「手法相似」强。 */
  function cluTitle(c) {
    const title = String((c && c.title) || "").trim();
    if (title) return title;
    const methods = c && Array.isArray(c.methods) ? c.methods.filter(Boolean) : [];
    if (methods.length) return methods.slice(0, 3).join(" · ");
    return (c && c.label) || "手法相似簇";
  }

  /** 案发时间跨度：同年只写一次年份（`2026-03-01 ~ 03-09`）。缺一端 ⇒ 不给。 */
  function cluSpan(c) {
    const f = String((c && c.time_from) || "").slice(0, 10);
    const t = String((c && c.time_to) || "").slice(0, 10);
    if (!f || !t) return "";
    if (f === t) return f;
    return f.slice(0, 4) === t.slice(0, 4) ? f + " ~ " + t.slice(5) : f + " ~ " + t;
  }

  /** 右上角相似度：**未知 ⇒ 「—」**（⛔ 旧结果没有置信度时画成 0%）。
   *  数字下面固定一行小字「相似度」——裸百分比看不出口径（是大是小、是哪一个量）。 */
  function cluScore(conf, eps) {
    const v = Number(conf || 0);
    let num;
    if (!(v > 0)) {
      num = '<span class="clu-score na" title="这份结果没有置信度（旧结果或降级）">—</span>';
    } else {
      // 数字颜色与右栏进度条同一套六档（越像越深），⛔ 一律强调色。
      // 分档名放悬浮提示：卡片上只留数字，⛔ 再写一遍「高度相似 · 建议串案」。
      num = '<span class="clu-score lv' + cluBarTier(v) +
        '" title="簇内两两相似度的平均值 · ' + esc(cluAdvice(v, eps).band) + '">' +
        Math.round(v * 100) + "<i>%</i></span>";
    }
    return '<span class="clu-scorebox">' + num +
      '<span class="clu-score-cap">相似度</span></span>';
  }

  /** 相似度分档：按**该簇实际 eps 之上的余量**分档，⛔ 用绝对 95/90/85。
   *  低 eps 场景（如电诈 .75）的簇平均分天然到不了 95%，绝对档会系统性压低
   *  处置优先级；这里用 eps + 余量比例，让不同场景可比。
   *  `text`=卡片标签，`band`=右上角数字的悬浮程度名。
   */
  function cluAdvice(conf, eps) {
    const v = Number(conf || 0);
    const base = Number(eps);
    const e = (Number.isFinite(base) && base > 0 && base < 1) ? base : 0.75;
    const head = Math.max(0.000001, 1 - e);
    const at = function (frac) { return e + head * frac; };
    if (v < e) return { cls: "na", text: "证据不足", band: "证据不足" };
    if (v >= at(0.75)) return { cls: "bad", text: "优先处置", band: "极高相似" };
    if (v >= at(0.60)) return { cls: "ok", text: "建议串案", band: "高度相似" };
    if (v >= at(0.45)) return { cls: "ok", text: "建议串案", band: "较高相似" };
    if (v >= at(0.25)) return { cls: "warn", text: "建议复核", band: "中等相似" };
    return { cls: "warn", text: "人工研判", band: "较低相似" };
  }

  /** 该簇实际 eps：场景包可覆盖全局阈值。 */
  function clusterEpsOf(c) {
    const sim = (cluState.sim && cluState.sim.ok && cluState.sim.data) || {};
    const raw = Number(cluEpsFor(c, sim.payload || {}));
    return Number.isFinite(raw) && raw > 0 ? raw : 0.75;
  }

  /** 案件类型码 → 中文。码表唯一出处是 `OV_CASE_TYPE`（抄自演示业务库
   *  `case_type_dict`）；字典没登记的码**如实写码**，⛔ 猜一个名字。 */
  function cluTypeText(c) {
    const group = String((c && c.case_type_group) || "").trim();
    const codes = Array.isArray(c && c.case_types) ? c.case_types : [];
    const names = codes.map(function (x) {
      const n = Number(x || 0);
      return n ? (OV_CASE_TYPE[n] || ("类型 " + n + "（字典未登记）")) : "";
    }).filter(Boolean);
    if (group === "混合类型") {
      return "混合类型" + (names.length ? "（" + names.join(" / ") + "）" : "");
    }
    if (group) {
      // 🆕 B1：组名是人工/语义组的名字；把簇内实际类型附在后面，
      //     ⛔ 用组名覆盖掉「这簇到底有哪些子类」。
      return names.length && names[0] !== group
        && names.join(" / ") !== group
        ? group + "（" + names.join(" / ") + "）" : group;
    }
    const code = Number((c && c.case_type) || 0);
    if (!code) return "";
    return OV_CASE_TYPE[code] || ("类型 " + code + "（字典未登记）");
  }

  /** 卡片底部：**建议标签 + N 起警情**；程度名只在右上角数字的悬浮里。 */
  function cluPill(c, n) {
    const adv = cluAdvice(c && c.confidence, clusterEpsOf(c));
    return '<span class="clu-pill ' + adv.cls + '">' + adv.text +
      '<span class="sep">·</span>' + n + " 起警情</span>";
  }

  /** 卡片上的「重点」标签：共同短语 / 手法 / 类型组 + 时段 / 地点。
   *  全部来自服务端已经算好的字段，⛔ 前端再扫一遍。
   *  集中度不到半数时不硬说「都在某处」，改说「分布 N 个地点 / 跨 N 个时段」。
   *  ⛔ 不再展示「各维最大贡献」的「陈述吻合 1.00」标签 —— 那是原始维得分。
   */
  function cluTags(c) {
    const n = Number((c && c.size) || 0);
    const tags = [];
    const title = String(cluTitle(c) || "");
    const push = function (text, tip) {
      if (tags.length >= 3 || !text) return;
      tags.push('<span class="clu-tag" title="' + tip + '">' + esc(text) + "</span>");
    };
    // 🆕 只展示共同特征本身，⛔ 加「手法/共同手法」前缀，⛔ 展示 n/n 计数。
    // 顺序：内聚不足 > 共同短语 > 共同非泛词手法 > 统一类型组 > 时段 > 地点；最多 3 个。
    if (c && c.review_required) {
      push("内聚不足", "平均分 <0.60 或最长链 >3，建议人工复核后再串案");
    }
    const phrases = c && Array.isArray(c.shared_phrases) ? c.shared_phrases : [];
    const methods = c && Array.isArray(c.methods) ? c.methods : [];
    if (phrases.length && title.indexOf(phrases[0]) < 0) {
      push(phrases.slice(0, 2).join(" / "), "至少两起共有的短语级手法");
    } else if (methods.length && title.indexOf(methods[0]) < 0) {
      push(methods.slice(0, 2).join(" / "), "至少两起共有的非泛词手法");
    }
    const group = String((c && c.case_type_group) || "").trim();
    if (group && group !== "混合类型" && title.indexOf(group) < 0) {
      push(group, "簇内统一案件类型组");
    }
    const tb = c && Array.isArray(c.time_buckets) ? c.time_buckets : [];
    if (tb.length && n) {
      const top = tb[0];
      if (Number(top.count || 0) / n >= 0.6) {
        push(top.name, "案发时段集中（≥60% 成员）");
      }
    }
    const st = c && Array.isArray(c.streets) ? c.streets : [];
    if (st.length && n) {
      const top = st[0];
      if (Number(top.count || 0) / n >= 0.5) {
        push(top.name, "案发地点集中（≥50% 成员）");
      }
    }
    return tags.length ? '<div class="clu-tags">' + tags.join("") + "</div>" : "";
  }

  function decPill(dec, n) {
    const cls = dec === "confirmed" ? "ok" : dec === "excluded" ? "bad" : "na";
    const text = DECISION_TEXT[dec] || dec || "已处置";
    return '<span class="clu-pill ' + cls + '">' + esc(text) +
      (n ? '<span class="sep">·</span>' + n + " 起警情" : "") + "</span>";
  }

  /** 待处置的**真候选簇**（来自最近一次运行的瘦身 JSON）。
   *  卡片只回答「这是什么手法、几起、多像」——⛔ 成员编号、四维分值、处置按钮都不进卡：
   *  右栏「簇详情与处置」有完整摘要与四个操作。 */
  function candidateCard(c) {
    const cid = String(c.id || "");
    const n = Number(c.size || (c.members || []).length || 0);
    const meta = [cluSpan(c), (c.districts || []).filter(Boolean).join("、")]
      .filter(Boolean).join(" · ");
    return (
      '<div class="cluster-item cand' + (cluState.sel === cid ? " selected" : "") +
        '" data-cid="' + esc(cid) + '" data-clu-pick="' + esc(cid) + '">' +
        '<div class="top"><span class="name">' + esc(cluTitle(c)) + "</span>" +
          cluScore(c.confidence, clusterEpsOf(c)) + "</div>" +
        (meta ? '<div class="dims"><span>' + esc(meta) + "</span></div>" : "") +
        cluTags(c) +
        '<div class="clu-pill-row">' + cluPill(c, n) + "</div>" +
      "</div>"
    );
  }

  /** 已处置行：同样只留「手法标题 / 相似度 / 处置结论药丸」；
   *  成员编号与三颗按钮同理不进卡（右栏能改判）。 */
  function decisionCard(d, c) {
    const dec = d.decision || "";
    const memCount = Array.isArray(d.members) ? d.members.length : 0;
    const n = Number((c && c.size) || memCount || 0);
    const meta = [
      cluSpan(c),
      ((c && (c.districts || []).join("、")) || ""),
      d.username ? "处置人 " + d.username : "",
      d.updated_at || d.created_at ? "时间 " + fmtISO(d.updated_at || d.created_at) : "",
    ].filter(Boolean).join(" · ");
    const cid = esc(d.cluster_id || "—");
    // 当前结果里还有这个簇 ⇒ 用手法标题；只剩处置记录 ⇒ 如实写、⛔ 编一个手法名
    const title = c ? esc(cluTitle(c)) : "已处置簇（当前结果里没有它）";
    const selCls = cluState.sel === String(d.cluster_id || "") ? " selected" : "";
    return (
      '<div class="cluster-item' + (c ? " cand" : "") + selCls +
        '" data-cid="' + cid + '" data-clu-pick="' + cid + '">' +
        '<div class="top"><span class="name">' + title + "</span>" +
          (c ? cluScore(c.confidence, clusterEpsOf(c)) : cluScore(0)) +
        "</div>" +
        (meta ? '<div class="dims"><span>' + esc(meta) + "</span></div>" : "") +
        (c ? cluTags(c) : "") +
        '<div class="clu-pill-row">' + decPill(dec, n) + "</div>" +
        (d.note ? '<div class="clu-note">' + esc(d.note) + "</div>" : "") +
      "</div>"
    );
  }

  /** 候选簇的三态横幅（NULL / false / true-0 组分开写；⛔ 把「没跑」画成「0 组」）。 */
  function cluSimBanner() {
    const sim = cluState.sim;
    if (!sim || !sim.ok) {
      return '<div class="clu-note">⚠️ 候选簇读取失败（' +
        esc((sim && sim.error) || "未知") + "）—— 下面只显示已处置记录。</div>";
    }
    const d = sim.data || {};
    if (d.evaluated === false) {
      return '<div class="clu-sim"><div class="h">本次候选簇 ' +
        '<span class="tag red">未跑成</span></div>最近一次计算没算出相似度，原因码 <code>' +
        esc(d.degraded || "未知") + "</code>。" +
        '<div class="src-note">降级 ≠ 0 组：是这次没算出来，不代表没有相似案件。</div></div>';
    }
    if (d.evaluated !== true) {
      return '<div class="clu-sim"><div class="h">本次候选簇 ' +
        '<span class="tag">没有</span></div>还没有相似度结果' +
        "（没挖过、或最近一次没算成）⇒ 没有可处置的候选。" +
        '<div class="src-note">候选簇不必来自研判：「全库串并挖掘」会定期扫全库' +
        "（左下角账号 →「显示与研判设置」→ 打开它；想马上看就点「立即挖掘一次」）。</div></div>";
    }
    const p = d.payload || {};
    const list = Array.isArray(p.clusters) ? p.clusters : [];
    if (!list.length) {
      return '<div class="clu-sim"><div class="h">本次候选簇 ' +
        '<span class="tag green">已算</span></div>读入 <b>' +
        Number(p.case_count || 0) + "</b> 起案件，<b>0</b> 组达到相似阈值。" +
        '<div class="src-note">0 组是合法结论：算过了，确实没有相似到该串案的。</div></div>';
    }
    const eps = p.params && p.params.eps != null
      ? Number(p.params.eps).toFixed(2) : "—";
    const cut = Number(p.truncated || 0);
    const cap = Number((p.params && p.params.max_clusters) || 0);
    const cutNote = cut > 0
      ? "；另有 <b>" + cut + "</b> 组未显示" +
        (cap > 0 ? "（单次上限 " + cap + "）" : "") : "";
    return '<p class="clu-note">本次候选 <b>' + list.length + "</b> 组（读入 " +
      Number(p.case_count || 0) + " 起案件 · 阈值 eps " + eps + cutNote +
      "）。未处置的簇可直接在下面确认/排除。</p>";
  }

  /** 台账「上次更新时间」＝**这一屏数据里最新的一件事**：
   *  候选簇快照的时刻（挖掘 `mined_at` / 研判运行 `run.created_at`）
   *  与最近一条处置记录的 `updated_at` 取较新者。
   *  ⛔ 只读服务端给的原始时刻，⛔ 用「现在」冒充（刷新页面不等于数据更新）。 */
  function cluUpdatedAt() {
    const d = (cluState.sim && cluState.sim.ok && cluState.sim.data) || {};
    const raw = d.mined_at || (d.run && d.run.created_at) || "";
    let t = raw ? new Date(raw) : null;
    if (t && isNaN(t.getTime())) t = null;
    (cluState.rows || []).forEach(function (r) {
      const u = r && r.updated_at ? new Date(r.updated_at) : null;
      if (u && !isNaN(u.getTime()) && (!t || u > t)) t = u;
    });
    return t;
  }

  function cluUpdatedLabel() {
    const t = cluUpdatedAt();
    if (!t) return "";
    const p = function (x) { return (x < 10 ? "0" : "") + x; };
    return " · 更新于 " + p(t.getMonth() + 1) + "-" + p(t.getDate()) + " " +
      p(t.getHours()) + ":" + p(t.getMinutes());
  }

  function paintCluList(bd, resetScroll) {
    // 🔴 重画 = 整块 innerHTML 重建 ⇒ `.clu-scroll` 是新节点、scrollTop 归零。
    //   选中卡片只该换右栏，⛔ 让左栏跳回顶部（用户实测的 bug）。
    //   换页签才回到顶部（列表内容变了，位置没有意义）。
    const prevScroll = (!resetScroll && bd.querySelector)
      ? bd.querySelector(".clu-scroll") : null;
    const keepTop = prevScroll ? prevScroll.scrollTop : 0;
    const items = cluState.items || [];
    const pend = items.filter(function (i) { return i.decision === "pending"; }).length;
    const conf = items.filter(function (i) { return i.decision === "confirmed"; }).length;
    const excl = items.filter(function (i) { return i.decision === "excluded"; }).length;
    // 🆕 极高相似且尚未处置 ⇒ 优先处置数（与分档阈值 0.95 同一口径）。
    const urgent = items.filter(function (i) {
      return i.decision === "pending" && i.c
        && cluAdvice(i.c.confidence, clusterEpsOf(i.c)).cls === "bad";
    }).length;
    const tab = function (key, label, n) {
      return '<button type="button" class="clu-tab' +
        (cluState.filter === key ? " on" : "") + '" data-clu-filter="' + key + '">' +
        label + '<span class="c">' + n + "</span></button>";
    };
    const filtered = cluState.filter === "all" ? items
      : items.filter(function (i) { return i.decision === cluState.filter; });
    const err = cluState.err
      ? '<div class="clu-err">' + esc(cluState.err) + "</div>" : "";
    const body = filtered.length
      ? filtered.map(function (i) {
        return i.row ? decisionCard(i.row, i.c) : candidateCard(i.c);
      }).join("")
      : '<div class="empty">这一档没有记录。' +
        (cluState.filter === "all" ? "" : "切回「全部」看全部处置。") + "</div>";
    // 🔴 上半截（统计条 / 来源提示 / 页签）**不进滚动容器**：`clu-fixed` 固定，
    //    `clu-scroll` 只装候选项列表。⛔ 别把这两段并回一段 —— 并回去就是整卡滚，
    //    筛页签会跟着卡片滚出视野（用户明确要「上面固定，只有下面的卡片滚」）。
    bd.innerHTML =
      '<div class="clu-fixed">' +
        err +
        '<div class="clu-stats">' +
          '<div class="clu-stat"><div class="n" style="color:var(--accent)">' + pend +
            '</div><div class="l">待处置</div></div>' +
          '<div class="clu-stat"><div class="n" style="color:' +
            (urgent > 0 ? "var(--red)" : "var(--ink-3)") + '">' + urgent +
            '</div><div class="l">优先处置</div></div>' +
          '<div class="clu-stat"><div class="n" style="color:var(--green)">' + conf +
            '</div><div class="l">已确认串案</div></div>' +
          '<div class="clu-stat"><div class="n" style="color:var(--red)">' + excl +
            '</div><div class="l">已排除</div></div>' +
        "</div>" +
        cluSimBanner() +
        '<div class="clu-tabs">' +
          tab("all", "全部", items.length) +
          tab("pending", "待处置", pend) +
          tab("confirmed", "已确认", conf) +
          tab("excluded", "已排除", excl) +
        "</div>" +
      "</div>" +
      '<div class="clu-scroll">' + body + "</div>";
    if (keepTop) {
      const sc = bd.querySelector ? bd.querySelector(".clu-scroll") : null;
      if (sc) sc.scrollTop = keepTop;
    }
  }

  /** 右③ 最近一次扫描：相似度三态（NULL / false / true 分开写）+ 一行数字。
   *  只回答「这份候选簇是怎么来的、可不可信」；⛔ 不再展开运行台账统计与机制六步
   *  —— 右栏的主体是选中簇的重复警情明细。 */
  function renderCluRun(b, runs) {
    const sd = (cluState.sim && cluState.sim.ok && cluState.sim.data) || null;
    let st;
    if (!cluState.sim || !cluState.sim.ok) {
      st = '<span class="tag red">读取失败</span> ' +
        esc((cluState.sim && cluState.sim.error) || "未知") +
        "。⛔ 不猜「没挖过」还是「挖了没候选」。";
    } else if (!sd) {
      st = "还没有读到结果。";
    } else if (sd.evaluated === true) {
      const p = sd.payload || {};
      const n = Array.isArray(p.clusters) ? p.clusters.length : 0;
      const eps = p.params && p.params.eps != null
        ? Number(p.params.eps).toFixed(2) : "—";
      const src = sd.source === "mine" ? "全库自动挖掘" : "研判运行";
      const at = sd.source === "mine"
        ? sd.mined_at
        : (sd.run && sd.run.created_at ? fmtISO(sd.run.created_at) : "");
      st = '<span class="tag green">已算</span> ' + src + " · 读入 <b>" +
        Number(p.case_count || 0) + "</b> 起 · 候选 <b>" + n + "</b> 组 · eps " +
        eps +
        (at ? '<div class="src-note">算于 ' + esc(at) + "</div>" : "") +
        (p.degraded && p.degraded.reason === "text_fallback"
          ? '<div class="src-note">文本降级为二元组（嵌入不可用），结果仍可处置。</div>'
          : "");
    } else if (sd.evaluated === false) {
      st = '<span class="tag red">未跑成</span> 原因码 <code>' +
        esc(sd.degraded || "未知") + "</code>。" +
        '<div class="src-note">降级 ≠ 0 组：这次没算成，不代表没有相似案件。</div>';
    } else {
      st = '<span class="tag">没挖过</span> 还没有相似度结果（未知 ≠ 0 组）。' +
        '<div class="src-note">候选簇不必来自研判：左下角账号 →「显示与研判设置」→' +
        "「全库串并挖掘」→ 打开它或点「立即挖掘一次」。</div>";
    }
    let runLine;
    if (!runs) {
      runLine = "";
    } else if (!runs.ok) {
      runLine = '<div class="src-note">运行台账读取失败。⛔ 不猜「还没跑过」。</div>';
    } else {
      const total = Number((runs.data && runs.data.total) || 0);
      const last = (runs.data && runs.data.items && runs.data.items[0]) || null;
      runLine = '<div class="src-note">研判运行累计 ' + total + " 次" +
        (last && last.created_at
          ? "，最近 " + esc(fmtISO(last.created_at)) : "") +
        (sd && sd.source === "mine"
          ? "；当前候选来自全库自动挖掘，不混进运行数。" : "") + "</div>";
    }
    b.innerHTML = "<p>" + st + "</p>" + runLine +
      '<details class="clu-more"><summary>数据从哪来</summary>' +
      '<p class="clu-note">候选簇的瘦身清单（id / 成员 / 一行明细 / 各维依据）' +
      "落在研判台账或全库挖掘快照里，取较新的那份；结果图本身不落库。</p></details>";
  }

  /** 当前选中的那一条（候选簇或历史处置行）。 */
  function selectedClu() {
    const sel = String(cluState.sel || "");
    if (!sel) return null;
    return (cluState.items || []).find(function (i) { return i.cid === sel; }) || null;
  }

  function briefDate(s) {
    const t = String(s || "").trim();
    if (!t) return null;
    const d = new Date(t.replace(" ", "T"));
    return isNaN(d.getTime()) ? null : d;
  }

  function fmtDay(d) {
    const p = function (x) { return (x < 10 ? "0" : "") + x; };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
  }

  function topKey(counts) {
    return Object.keys(counts).sort(function (a, b) {
      return counts[b] - counts[a];
    })[0] || "";
  }

  /** 一行来源 / 三态：这份候选簇是哪一次、读了多少起算出来的。 */
  function simSourceLine() {
    const sim = cluState.sim;
    if (!sim || !sim.ok) {
      return '<div class="clu-src">⚠️ 候选簇读取失败（' +
        esc((sim && sim.error) || "未知") + "）</div>";
    }
    const sd = sim.data || {};
    if (sd.evaluated === true) {
      const p = sd.payload || {};
      const n = Array.isArray(p.clusters) ? p.clusters.length : 0;
      const eps = p.params && p.params.eps != null
        ? Number(p.params.eps).toFixed(2) : "—";
      const src = sd.source === "mine"
        ? "全库自动挖掘（候选簇不必来自研判）" : "研判运行";
      return '<div class="clu-src">来源：' + src + " · 读入 " +
        Number(p.case_count || 0) + " 起 · 候选 " + n + " 组 · eps " + eps +
        "</div>";
    }
    if (sd.evaluated === false) {
      return '<div class="clu-src">最近一次没算成（' +
        esc(sd.degraded || "未知") + "）—— 降级 ≠ 0 组</div>";
    }
    return '<div class="clu-src">还没有相似度结果：未知 ≠ 0 组</div>';
  }

  /** 把一段理由拆成 2~3 个 `<p>`：模型已分段就尊重换行，否则按句号和
   *  「其次/此外/综合…」转折词分组（每段最多 2 句）。纯文本先转义。 */
  function cluNarrHTML(text) {
    const body = String(text || "").trim();
    if (!body) return "";
    let paras = body.split(/\n+/).map(function (s) { return s.trim(); })
      .filter(Boolean);
    if (paras.length <= 1) {
      const sentences = body.match(/[^。！？!?]+[。！？!?]?/g) || [body];
      const out = [];
      let buf = [];
      sentences.forEach(function (raw) {
        const s = String(raw || "").trim();
        if (!s) return;
        if (buf.length && /^(其次|此外|同时|上述|综合|这些|因此|另外|最后)/.test(s)) {
          out.push(buf.join(""));
          buf = [];
        }
        buf.push(s);
        if (buf.length >= 2) {
          out.push(buf.join(""));
          buf = [];
        }
      });
      if (buf.length) out.push(buf.join(""));
      paras = out.length ? out : [body];
    }
    return paras.map(function (p) { return "<p>" + esc(p) + "</p>"; }).join("");
  }

  /** 右① 研判摘要 + 处置按钮（选中簇）。
   *  摘要只写**算得出来**的东西：规模 / 时间跨度 / 空间分布 / 共同手法 /
   *  最像的一维 / 相似强度。⛔ 不写「同一团伙」「系列案」这类结论 ——
   *  相似度只说明要素接近，是否串案由民警判断。 */
  function renderCluSummary(b) {
    const item = selectedClu();
    if (!item) {
      // 没有选中项时，这块退化成「这份候选簇是怎么来的」三态说明。
      renderCluRun(b, cluState.runs);
      return;
    }
    const c = item.c || null;
    const n = (c && Number(c.size || 0)) || item.members.length;
    // 判断按簇 id（成员编号哈希）记住：成员一变 id 就变，旧处置不再匹配 ⇒
    // 簇会重新回到「待确认」。以前这段是卡底一个折叠块（用户：「可以删掉了」），
    // 事实挪到标签悬停，⛔ 整块文字占版面。
    const tagTip = ' title="判断按簇 id（成员编号的哈希）记住：成员一变，id 就变，' +
      '上一轮的处置只对成员完全一样的新簇生效。"';
    const tag = item.row
      ? '<span class="tag ' + (DECISION_TAG[item.decision] || "") + '"' + tagTip + ">" +
        esc(DECISION_TEXT[item.decision] || item.decision || "—") + "</span>"
      : '<span class="tag"' + tagTip + ">待确认</span>";
    const meta = c
      ? "成员 " + n + " 起 · 置信 " +
        Math.round(Number(c.confidence || 0) * 100) + "% · 内聚 " +
        Number(c.cohesion || 0).toFixed(2)
      : "成员 " + n + " 起 · 历史处置（当前结果里没有这个簇）";
    const briefs = c && Array.isArray(c.member_briefs) ? c.member_briefs : [];

    // —— 摘要用**叙述**，⛔ 结构化清单：用户要的是「什么案、什么时候、为什么串并」——
    const dates = [];
    const placeCount = {};
    briefs.forEach(function (m) {
      const d = briefDate(m.time);
      if (d) dates.push(d);
      if (m.place) placeCount[m.place] = (placeCount[m.place] || 0) + 1;
    });
    dates.sort(function (a2, b2) { return a2 - b2; });
    const topPlace = topKey(placeCount);
    const ev = c && Array.isArray(c.evidence) ? c.evidence : [];
    const methods = c && Array.isArray(c.methods) ? c.methods.filter(Boolean) : [];

    // ① 这是什么案、什么时候
    const spanDays = dates.length
      ? Math.round((dates[dates.length - 1] - dates[0]) / 86400000) : 0;
    const typeName = cluTypeText(c);
    const tb = c && Array.isArray(c.time_buckets) ? c.time_buckets : [];
    const st = c && Array.isArray(c.streets) ? c.streets : [];
    const p1 = "本组 <b>" + n + " 起</b>案件" +
      (c && c.case_type_group === "混合类型"
        ? "涉及<b>多种案件类型</b>"
        : (typeName ? "均为「<b>" + esc(typeName) + "</b>」" : "")) + "。" +
      (dates.length
        ? "案发于 " + esc(fmtDay(dates[0])) + " 至 " +
          esc(fmtDay(dates[dates.length - 1])) +
          (spanDays > 0 ? "。" : "（同一天）。")
        : "");

    // ② 为什么判为串案线索 —— 按**该簇实际贡献最大的维度**展开，150~300 字。
    //    每个簇的维度排名、得分和具体事实不同 ⇒ 段落不会千篇一律。
    const DIM_NAME = {
      method: "手法", spacetime: "时空", target: "对象", actor: "人员",
      property: "财物", text: "陈述", time: "时间", space: "地点",
      amount: "金额", action: "动作"
    };
    const ranked = ev.filter(function (e) {
      return e && e.score != null && Number(e.weight || 0) > 0;
    }).map(function (e) {
      return {
        key: e.key, label: DIM_NAME[e.key] || e.label || e.key,
        score: Number(e.score), weight: Number(e.weight || 0),
      };
    }).sort(function (a, b) {
      return b.score * b.weight - a.score * a.weight;
    });
    const phrases = c && Array.isArray(c.shared_phrases) ? c.shared_phrases : [];
    const methodBody = function () {
      if (phrases.length) {
        return "至少两起都出现「" +
          phrases.slice(0, 2).map(function (p) { return esc(p); }).join(" / ") +
          "」这类动作/说法";
      }
      if (methods.length) {
        return "至少两起共同提到「" +
          methods.slice(0, 3).map(function (t) { return esc(t); }).join(" / ") +
          "」等作案手段";
      }
      return "没有形成两起以上的共同短语，手法词不足以单独支撑串案";
    };
    const spaceBits = [];
    if (st.length && n && Number(st[0].count || 0) / n >= 0.5) {
      spaceBits.push("案发地集中在「" + esc(st[0].name) + "」一带（" +
        Number(st[0].count) + "/" + n + "）");
    } else if (topPlace && n && (placeCount[topPlace] || 0) / n >= 0.5) {
      spaceBits.push("案发地集中在「" + esc(topPlace) + "」一带（" +
        placeCount[topPlace] + "/" + n + "）");
    }
    if (tb.length && n && Number(tb[0].count || 0) / n >= 0.6) {
      spaceBits.push("案发时段以「" + esc(tb[0].name) + "」为主（" +
        Number(tb[0].count) + "/" + n + "）");
    }
    const spanPart = spanDays > 0
      ? "前后跨度 " + spanDays + " 天" + (spanDays >= 30
        ? "，更像持续作案的系列案件，而不是偶然重合" : "") : "";
    const bodyOf = function (key) {
      if (key === "method" || key === "action") return methodBody();
      if (key === "spacetime" || key === "time" || key === "space") {
        return (spaceBits.length
          ? spaceBits.join("，")
          : "案发地与时段都比较分散") + (spanPart ? "；" + spanPart : "");
      }
      if (key === "target") return "受害人画像（年龄 / 性别 / 人数）接近";
      if (key === "actor") return "涉案人员特征（人数 / 前科 / 职业等）接近";
      if (key === "property" || key === "amount") {
        return "涉案金额与资金节奏接近";
      }
      if (key === "text") return "报案陈述的经过与话术高度相似";
      return "该维有可用证据";
    };
    const clauses = ranked.slice(0, 3).map(function (e, i) {
      return (i === 0 ? e.label + "是本簇的主要依据：" : e.label + "方面，") +
        bodyOf(e.key);
    });
    const absent = ev.filter(function (e) {
      return e && e.score == null;
    }).map(function (e) {
      return DIM_NAME[e.key] || e.label || e.key;
    }).slice(0, 2);
    let p2 = "为什么判为同一串案线索：" +
      (clauses.length ? clauses.join("；") : "当前没有足够可用的维度证据") + "。" +
      (absent.length ? "其中" + absent.join("、") + "缺数据，本次未参与。" : "") +
      "这些维度同时成立，系统才把 " + n +
      " 起案件归为同一串案线索；是否串案仍需人工核对联系人、收款账号和话术。";
    if (p2.length < 150) {
      p2 += "当前结果里能对上的就是这些维度，其余维度缺数据，未参与打分。";
    }
    if (p2.length > 300) {
      const cut = p2.lastIndexOf("。", 300);
      p2 = cut >= 150 ? p2.slice(0, cut + 1) : p2.slice(0, 299) + "。";
    }
    // 🆕 新快照优先用后端模型生成的理由；旧快照没有 ⇒ 用上面的规则文案。
    const modelNarr = c && c.narrative ? String(c.narrative).trim() : "";
    if (modelNarr) p2 = modelNarr;

    // ③ 有多像、下一步怎么做（历史处置行没有当前结果 ⇒ 强度**未知**，⛔ 写 0%）
    let p3;
    if (c) {
      const conf = Number(c.confidence || 0);
      const sim = (cluState.sim && cluState.sim.ok && cluState.sim.data) || {};
      const eps = cluEpsFor(c, sim.payload || {});
      const level = cluAdvice(conf, Number(eps)).text;
      p3 = "整体相似度 <b>" + Math.round(conf * 100) + "%</b>" +
        (eps !== "—" ? "（达到 " + eps + " 才连边）" : "") + "：" +
        (level === "优先处置"
          ? "建议优先核对成员身份与关键证据，再作串案处理。"
          : level === "建议串案"
            ? "核对成员身份与关键证据后，可作串案处理。"
            : level === "建议复核"
              ? "建议先核对这些案件是否同一作案人（联系人、收款账号、话术是否重合），" +
                "再决定串案或排除。"
              : "证据偏弱，建议逐起对照原文后再判断，别仅凭相似度串案。");
    } else {
      p3 = "这是一条<b>历史处置记录</b>：当前结果里没有这个簇，" +
        "只剩处置记录（无明细与依据），相似强度未知。";
    }

    const busyHere = cluState.busy === item.cid;
    const busy = busyHere ? " disabled" : "";
    const busyLabel = function (act, label) {
      return busyHere && cluState.busyAct === act ? "处理中…" : label;
    };
    const canClear = !!item.row;
    const clearLabel = cluState.confirmClear === item.cid
      ? "确认转待核？" : "转待核";
    const note = item.row && item.row.note
      ? '<div class="clu-note">处置备注：' + esc(item.row.note) + "</div>" : "";
    // 🆕 same_raw 下出现多个 case_type = 类型门/预分组漏了，必须让处置人看见。
    const purityNote = c && c.type_purity === false
      ? '<div class="clu-note" style="color:var(--red)">' +
        "类型纯度异常：同一簇出现多个案件类型，类型门或预分组可能漏了；" +
        "先逐条核对，不要直接串案。</div>" : "";
    const reviewNote = c && c.review_required
      ? '<div class="clu-note" style="color:var(--amber)">' +
        "内聚不足：簇内平均分低于 0.60 或最长链超过 3 跳；" +
        "建议逐起核对后再决定是否串案。</div>" : "";
    b.innerHTML =
      '<div class="clu-dh"><div class="t">' +
        esc(c ? cluTitle(c) : "簇 " + item.cid) + tag + "</div>" +
        '<div class="m">' + esc(meta) + "</div></div>" +
      '<div class="clu-narr">' +
        "<p>" + p1 + "</p>" +
        (p2 ? cluNarrHTML(p2) : "") +
        "<p>" + p3 + "</p>" +
      "</div>" +
      note + purityNote + reviewNote +
      '<div class="clu-acts">' +
        '<button type="button" class="btn sm primary" data-clu-act="confirmed"' +
          ' data-cid="' + esc(item.cid) + '"' + busy +
          ' aria-busy="' + (busyHere && cluState.busyAct === "confirmed") +
          '">' + busyLabel("confirmed", "确认串案") + "</button>" +
        '<button type="button" class="btn sm" data-clu-act="clear"' +
          ' data-cid="' + esc(item.cid) + '"' + (canClear ? busy : " disabled") +
          (canClear ? "" : ' title="还没有处置记录，无需转待核"') + ">" +
          busyLabel("clear", clearLabel) + "</button>" +
        '<button type="button" class="btn sm" data-clu-act="excluded"' +
          ' data-cid="' + esc(item.cid) + '"' + busy +
          ' aria-busy="' + (busyHere && cluState.busyAct === "excluded") +
          '">' + busyLabel("excluded", "排除重复") + "</button>" +
        '<button type="button" class="btn sm" data-clu-act="report"' +
          ' data-cid="' + esc(item.cid) + '"' + busy +
          ' aria-busy="' + (busyHere && cluState.busyAct === "report") +
          '">' + busyLabel("report", "生成串并报告") + "</button>" +
      "</div>" +
      simSourceLine();
  }

  /** 明细表列定义：列名 + 排序键。列名必须写出来（用户：「需要有列明」），
   *  点列名按该列排序、再点反向。 */
  const CLU_COLS = [
    // 案件编号是**标识**不是度量：左对齐，只有「与簇心」右对齐（表头与单元格同侧）
    { key: "case_id", label: "案件编号" },
    { key: "time", label: "时间" },
    { key: "place", label: "地点" },
    { key: "summary", label: "概要" },
    // 显示的是「与簇内任意成员的最高分」，不是「与簇心」；⛔ 再写回旧标签。
    { key: "score", label: "簇内相似度", num: true },
  ];

  /** 排序只排**屏上这些行**（服务端只带前 N 起）。
   *  ⚠️ 缺值（空串 / 0 分 = 没有直连边）**永远沉底**，⛔ 升序时把「—」顶到第一行。 */
  function cluSortBriefs(list) {
    const st = cluState.sort || { key: "", dir: -1 };
    if (!st.key) return list.slice();   // 没点过列名 ⇒ 服务端顺序，一字不动
    const key = st.key;
    const dir = st.dir > 0 ? 1 : -1;
    const val = function (m) {
      if (key === "score") return Number((m && m.score) || 0);
      if (key === "case_id") return Number((m && m.case_id) || 0);
      // 旧快照没有 summary（那一版存的是手法词）⇒ 退回 method，别让整列变「—」
      if (key === "summary") return String((m && (m.summary || m.method)) || "");
      return String((m && m[key]) || "");
    };
    return list.slice().sort(function (a, b) {
      const va = val(a);
      const vb = val(b);
      const ea = va === "" || (typeof va === "number" && !(va > 0));
      const eb = vb === "" || (typeof vb === "number" && !(vb > 0));
      if (ea !== eb) return ea ? 1 : -1;
      if (ea && eb) return 0;
      const r = typeof va === "number"
        ? va - vb
        : String(va).localeCompare(String(vb), "zh-Hans-CN");
      return r * dir;
    });
  }

  /** 明细卡右上角的规模（用户：「右边加下数字，比如 N 起」）。
   *  ⛔ 不写「列出 M 起」——盘上是全簇规模，明细只带前 N 起，差额由表格下方的
   *  提示如实交代（两处都写数字容易读成「全都在下面」）。 */
  function paintCluCasesCount(b, item) {
    const hd = b && b.parentElement
      ? b.parentElement.querySelector(".card-hd .more") : null;
    if (!hd) return;
    const c = item && item.c;
    const n = Number(
      (c && c.size) || (item && item.members ? item.members.length : 0) || 0);
    hd.textContent = n > 0 ? n + " 起" : "选中簇";
  }

  /** 右一下 簇内警情明细（真表格）。数据来自 `member_briefs`：
   *  旧结果没有明细时如实写，⛔ 不拿编号去猜时间地点。 */
  function renderCluCases(b) {
    const item = selectedClu();
    paintCluCasesCount(b, item);
    if (!item) {
      b.innerHTML = '<div class="empty">还没有候选簇。左栏出现候选后，' +
        "点任意一条，这里列出簇内每起案件。</div>";
      return;
    }
    const c = item.c || null;
    const briefs = c && Array.isArray(c.member_briefs) ? c.member_briefs : [];
    if (!briefs.length) {
      b.innerHTML = (item.members.length ? cluChips(item.members) : "") +
        '<div class="clu-note">' + (item.members.length
          ? "这份结果只存了成员编号、没有时间地点明细（旧结果）。"
            + "重新挖一次后，这里会列出每起案件。"
          : "这条处置没记成员，看不到案件明细。") + "</div>";
      return;
    }
    const st = cluState.sort || { key: "", dir: -1 };
    const head = CLU_COLS.map(function (col) {
      const on = st.key === col.key;
      const mark = on ? (st.dir > 0 ? "▲" : "▼") : "↕";
      const aria = on ? (st.dir > 0 ? "ascending" : "descending") : "none";
      return '<th class="' + (col.num ? "num" : "") + (on ? " on" : "") + '"' +
        ' data-clu-sort="' + col.key + '" aria-sort="' + aria + '"' +
        ' title="按「' + esc(col.label) + '」排序 → 再点反向 → 第三次恢复默认">' +
        esc(col.label) + '<span class="arr">' + mark + "</span></th>";
    }).join("");
    const body = cluSortBriefs(briefs).map(function (m) {
      const sc = Number(m.score || 0);
      return "<tr>" +
        '<td class="cid">#' + esc(m.case_id) + "</td>" +
        '<td title="' + esc(m.time || "") + '">' + esc(m.time || "—") + "</td>" +
        '<td title="' + esc(m.place || "") + '">' + esc(m.place || "—") + "</td>" +
        '<td title="' + esc(m.summary || m.method || "") + '">' +
          '<span class="clu-sum">' + esc(m.summary || m.method || "—") +
          "</span></td>" +
        '<td class="num sim" title="与簇内最相似成员的最高相似度">' +
          (sc > 0 ? sc.toFixed(2) : "—") + "</td>" +
        "</tr>";
    }).join("");
    const omitted = Number(c && c.member_briefs_omitted || 0);
    b.innerHTML = '<table class="clu-tbl"><thead><tr>' + head +
      "</tr></thead><tbody>" + body + "</tbody></table>" +
      (omitted > 0
        ? '<div class="clu-note">另有 ' + omitted +
          " 起未列出（明细只带前 " + briefs.length + " 起，排序只在这些行内进行）。</div>"
        : "");
  }

  /** 表头点击三态循环：**首点该列的主方向 → 再点反向 → 第三次恢复默认**
   *  （用户：「排序这个怎么恢复呢，目前就是升序降序啊」）。
   *  主方向：相似度/编号从大到小（最像/最新的先看）、时间与文本从小到大。 */
  function onCluCasesClick(e) {
    const th = e.target && e.target.closest
      ? e.target.closest("th[data-clu-sort]") : null;
    if (!th) return;
    const key = th.getAttribute("data-clu-sort") || "";
    if (!key) return;
    const st = cluState.sort;
    const first = key === "case_id" || key === "score" ? -1 : 1;
    if (st.key !== key) {
      st.key = key;
      st.dir = first;
    } else if (st.dir === first) {
      st.dir = -first;
    } else {
      st.key = "";      // 第三次：回到服务端顺序（箭头变回灰色 ↕）
      st.dir = -1;
    }
    if (cluState.bdCases) renderCluCases(cluState.bdCases);
  }

  /** 该簇**实际**用的 eps：子类型场景可以覆盖全局阈值（如电诈 embedding .75）。
   *  ⛔ 用 `params.eps`（全局）给所有簇标阈值，会出现「显示 0.80、成员分 0.77」。 */
  function cluEpsFor(c, payload) {
    const p = payload || {};
    const sc = String((c && c.scenario) || "");
    const sp = p.params && p.params.scenario_params;
    const raw = (sp && sc && sp[sc] && sp[sc].eps != null)
      ? sp[sc].eps : (p.params && p.params.eps);
    return raw != null ? Number(raw).toFixed(2) : "—";
  }

  /** 条色六档（用户口径：<50 最浅、50~70、70~75、75~80、80~85、≥85 最重），
   *  只用于选样式类；得分本身仍取服务端。 */
  function cluBarTier(s) {
    if (s >= 0.85) return 6;
    if (s >= 0.80) return 5;
    if (s >= 0.75) return 4;
    if (s >= 0.70) return 3;
    if (s >= 0.50) return 2;
    return 1;
  }

  /** 右② 串并依据：各维「权重 × 得分」—— 服务端算好的，⛔ 前端不重算口径。 */
  function renderCluBasis(b) {
    const item = selectedClu();
    const c = item && item.c;
    if (!c) {
      b.innerHTML = '<div class="empty">' + (item
        ? "这一簇来自历史处置记录，当前结果里没有它的依据明细。"
        : "选中一个候选簇后，这里画它的相似度依据。") + "</div>";
      return;
    }
    const ev = Array.isArray(c.evidence) ? c.evidence : [];
    if (!ev.length) {
      b.innerHTML = '<div class="empty">这份结果没有带依据明细（旧结果或降级）。</div>';
      return;
    }
    // 🔴 v7 的 evidence key 是五槽位（`spacetime` / `property`），不是 v6 的
    // `time/space/amount`。前端若固定按 v6 键分组，时空会误画「缺数据」、财物整条消失。
    const v7 = ev.some(function (e) {
      return e.key === "spacetime" || e.key === "property";
    });
    // 🔴 v6 右栏固定展示**四类主依据**（用户口径：手法 / 时空 / 目标 / 人员）。
    // v5 起 `action` 动作序列并入「手法」组（怎么作案），条数仍保持四根。
    // 陈述 / 金额计入综合分但不在条上（下方一句话讲清）。
    // v7 改为五槽位：手法 / 时空 / 对象 / 人员 / 财物。
    const GROUPS = v7 ? [
      {label: "手法", keys: ["method", "action"]},
      {label: "时空", keys: ["spacetime", "time", "space"]},
      {label: "对象", keys: ["target"]},
      {label: "人员", keys: ["actor"]},
      {label: "财物", keys: ["property", "amount"]}
    ] : [
      {label: "手法", keys: ["method", "action"]},
      {label: "时空", keys: ["time", "space"]},
      {label: "目标", keys: ["target"]},
      {label: "人员", keys: ["actor"]}
    ];
    const bars = GROUPS.map(function (g) {
      const parts = ev.filter(function (e) {
        return g.keys.indexOf(e.key) >= 0;
      });
      const present = parts.filter(function (e) { return e.score != null; });
      const weight = present.reduce(function (sum, e) {
        return sum + Number(e.weight || 0);
      }, 0);
      // 🔴 缺数据 ≠ 0 分：后端显式下发 `score: null`（该维没参与打分）
      // ⇒ 整组画「缺数据」，⛔ 一根 0% 的条（那会把「没录金额」说成「金额不相似」）。
      if (!present.length) {
        const w = parts.reduce(function (sum, e) {
          return sum + Number(e.weight || 0);
        }, 0);
        return '<div class="clu-bar na">' +
          '<div class="lb"><span class="nm">' + g.label +
            '</span><span class="v">缺数据</span></div>' +
          '<div class="track"><i style="width:0"></i></div>' +
          '<div class="sub">权重 ' + Math.round(w * 100) +
            "% · 本次未参与打分</div>" +
          "</div>";
      }
      // 组内按各维权重加权平均；只有部分维有分时，权重只算实际参与的。
      const s = Math.max(0, Math.min(1, present.reduce(function (sum, e) {
        return sum + Number(e.score) * Number(e.weight || 0);
      }, 0) / (weight || 1)));
      // 六档深浅由 cluBarTier 选类（CSS 只调不透明度）
      const cls = " lv" + cluBarTier(s);
      return '<div class="clu-bar' + cls + '">' +
        '<div class="lb"><span class="nm">' + g.label + "</span>" +
          '<span class="v">' + Math.round(s * 100) + "<i>%</i></span></div>" +
        '<div class="track"><i style="width:' + (s * 100).toFixed(1) + '%"></i></div>' +
        '<div class="sub">权重 ' + Math.round(weight * 100) + "% · 贡献 " +
          (weight * s).toFixed(2) + "</div>" +
        "</div>";
    }).join("");
    const p = (cluState.sim && cluState.sim.ok && cluState.sim.data
      && cluState.sim.data.payload) || {};
    const eps = cluEpsFor(c, p);
    // v5 动作指纹三态：没开 / 预算跳过 / 抽了但没识别到 —— 都如实说，⛔ 静默当 0。
    const act = p.action || {};
    let actNote = "";
    if (act.status === "off") {
      actNote = "动作指纹：未开启";
    } else if (act.status === "skipped_budget") {
      actNote = "动作指纹：本次未抽" + (act.reason ? " · " + act.reason : "");
    } else if (act.status === "failed") {
      actNote = "动作指纹：抽取失败（该维未参与打分）" +
        (act.reason ? " · " + act.reason : "");
    }
    // 抽取成功但识别到 0 个动作 ⇒ **不提示**（用户明确不要这条噪音）。
    const actHTML = actNote ? '<div class="clu-note">' + esc(actNote) + "</div>" : "";
    // 常驻 = 一条权重公式（用户：「给个公式就够了，尽量一行」）。
    // ⛔ 不再放 ⓘ 按钮/长句说明；悬浮 `title` 可看完整公式。
    // v7 按五槽位列权重，⛔ 再把 `time/space/amount` 当成独立维。
    const W_ROWS = v7 ? [
      {label: "手法", keys: ["method", "action"]},
      {label: "时空", keys: ["spacetime", "time", "space"]},
      {label: "对象", keys: ["target"]},
      {label: "人员", keys: ["actor"]},
      {label: "财物", keys: ["property", "amount"]}
    ] : [
      {label: "时空", keys: ["time", "space"]},
      {label: "陈述", keys: ["text"]},
      {label: "手法", keys: ["method", "action"]},
      {label: "目标", keys: ["target"]},
      {label: "人员", keys: ["actor"]},
      {label: "金额", keys: ["amount"]}
    ];
    const wrows = W_ROWS.map(function (g) {
      const w = ev.filter(function (e) {
        return g.keys.indexOf(e.key) >= 0;
      }).reduce(function (sum, e) {
        return sum + Number(e.weight || 0);
      }, 0);
      return w > 0 ? {label: g.label, w: w} : null;
    }).filter(Boolean).sort(function (a, b) { return b.w - a.w; });
    const formula = wrows.map(function (x) {
      return Math.round(x.w * 100) + "%" + x.label;
    }).join(" + ");
    const wts = formula ? "综合分 = " + formula : "";
    // ⓘ 保留；公式已经常驻，悬停只解释**怎么读**，⛔ 再复述权重。
    const tip = v7
      ? "综合分 = 各槽位权重 × 槽位得分，达到阈值 eps " + eps + " 才连边成簇。\n" +
        "槽位内按可用子信号加权；某槽位没抽到数据时标「缺数据」，\n" +
        "不参与分母，⛔ 不当 0 分。\n" +
        "权重是平台口径（领域包/场景包），不是租户可调滑块；\n" +
        "陈述只作为特征来源，不是独立维度。"
      : "综合分 = 各维权重 × 得分，达到阈值 eps " + eps + " 才连边成簇。\n" +
        "某维没数据时不参与分母，⛔ 不当 0 分。\n" +
        "权重是平台口径（领域包/场景包），不是租户可调滑块；\n" +
        "陈述、金额仍计分，但不在上方四条主依据里；\n" +
        "痕迹 / 关系 / 财物尚未接入（不参与打分）。";
    b.innerHTML =
      '<div class="clu-basis-meta">阈值 eps ' + eps +
        " · 簇内平均置信 " + Math.round(Number(c.confidence || 0) * 100) +
        "% · 内聚 " + Number(c.cohesion || 0).toFixed(2) + "</div>" +
      bars + actHTML +
      '<div class="clu-model">' +
        '<div class="h">加权模型' +
          '<span class="clu-info" tabindex="0" data-tip="' + esc(tip) + '"' +
            ' aria-label="' + esc(tip) + '">' +
            '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">' +
              '<circle cx="8" cy="8" r="6.3" fill="none" stroke="currentColor"' +
                ' stroke-width="1.4"/>' +
              '<path d="M8 7.1v3.9" stroke="currentColor" stroke-width="1.6"' +
                ' stroke-linecap="round"/>' +
              '<circle cx="8" cy="4.9" r="0.9" fill="currentColor"/>' +
            "</svg></span>" +
        "</div>" +
        '<div class="wts" title="' + esc(wts) + '">' + esc(wts) + "</div>" +
      "</div>";
  }

  /** 右栏按当前选中重画（选簇只动右栏，⛔ 把整屏重读一遍）。 */
  function paintCluRight() {
    if (cluState.bdSummary) renderCluSummary(cluState.bdSummary);
    if (cluState.bdBasis) renderCluBasis(cluState.bdBasis);
    if (cluState.bdCases) renderCluCases(cluState.bdCases);
  }

  /** 左卡上的页签 / 处置按钮（事件委托；container 换页即重建 ⇒ 绑一次）。
   *  🔴 改判**不带 `members`**：服务端缺省 = 保留库里那份；发 `[]` 会把旧成员抹掉。 */
  async function onCluClick(e) {
    if (!cluState.bd) return;
    const el = e.target.closest
      ? e.target.closest("[data-clu-act],[data-clu-filter]") : null;
    if (!el) {
      // 点卡片 = 选中，右栏跟着换；⛔ 顺带触发任何处置动作。
      const pick = e.target.closest ? e.target.closest("[data-clu-pick]") : null;
      if (!pick) return;
      const cid = pick.getAttribute("data-clu-pick") || "";
      if (!cid || cid === cluState.sel) return;
      cluState.sel = cid;
      cluState.confirmClear = "";
      paintCluList(cluState.bd);
      paintCluRight();
      return;
    }
    const filter = el.getAttribute("data-clu-filter");
    if (filter) {
      cluState.filter = filter;
      paintCluList(cluState.bd, true);   // 换页签 ⇒ 回到顶部
      return;
    }
    const act = el.getAttribute("data-clu-act");
    const cid = el.getAttribute("data-cid");
    if (!act || !cid || cluState.busy) return;
    // 转待核是破坏性动作：用按钮内的二次确认，⛔ 不弹全局 confirm。
    if (act === "clear") {
      if (cluState.confirmClear !== cid) {
        cluState.confirmClear = cid;
        paintCluList(cluState.bd);
        paintCluRight();
        const armedCid = cid;
        setTimeout(function () {
          if (cluState.confirmClear !== armedCid) return;
          cluState.confirmClear = "";
          paintCluList(cluState.bd);
          paintCluRight();
        }, 5000);
        return;
      }
      cluState.confirmClear = "";
    }
    if (act === "report") {
      cluState.busy = cid;
      cluState.busyAct = "report";
      cluState.err = "";
      paintCluList(cluState.bd);
      paintCluRight();
      const rep = await postSafe(
        "/api/v1/investigation/clusters/report", {cluster_id: cid});
      cluState.busy = "";
      cluState.busyAct = "";
      if (!rep.ok) {
        cluState.err = "生成串并报告失败：" + (rep.error || "未知错误");
        paintCluList(cluState.bd);
        paintCluRight();
        return;
      }
      FW.switch("reports");
      return;
    }
    cluState.busy = cid;
    cluState.busyAct = act;
    cluState.err = "";
    paintCluList(cluState.bd);
    paintCluRight();
    let res;
    if (act === "clear") {
      res = await delSafe("/api/v1/investigation/clusters/decisions/" +
        encodeURIComponent(cid));
    } else {
      const item = (cluState.items || []).find(function (i) { return i.cid === cid; });
      const row = item ? item.row : null;
      const body = {
        cluster_id: cid, decision: act, note: (row && row.note) || "",
      };
      // 🔴 新判（候选簇第一次处置）**必须**带成员：S6 回测靠它还原案件对；
      // 改判（行已在库）**不许**带 —— 缺省=保留库里那份，发 `[]` 会把成员抹掉。
      if (!row) {
        const mem = (item && item.members) || [];
        if (mem.length < 2) {
          cluState.busy = "";
          cluState.busyAct = "";
          cluState.err = "这个候选簇没有成员清单（不是本次运行算出的），不能落处置。";
          paintCluList(cluState.bd);
          paintCluRight();
          return;
        }
        body.members = mem;
      }
      res = await postSafe("/api/v1/investigation/clusters/decision", body);
    }
    cluState.busy = "";
    cluState.busyAct = "";
    if (!res.ok) {
      cluState.err = (act === "clear" ? "转待核失败：" : "保存失败：") +
        (res.error || "未知错误");
      paintCluList(cluState.bd);
      paintCluRight();
      return;
    }
    await loadClusters(cluState.container);
  }

  /** 侧栏「重复警情与串并」角标：当前候选簇里还没处置的数量。 */
  async function refreshClusterPendingBadge() {
    const r = await fetchSafe("/api/v1/investigation/clusters/pending");
    if (!r.ok) return;
    FW.setNavBadge("clusters", Number((r.data || {}).pending || 0));
  }

  async function loadClusters(container) {
    // 标题可能已被上一次渲染改成「串并处置台账」⇒ 两种都认（重载幂等）。
    const left = cardByTitle(container, "重复警情聚类 · 串并研判") ||
                 cardByTitle(container, "串并处置台账");
    if (!left) {
      // 标题被改过 ⇒ 这里什么都不会发生、演示数据继续留在屏上。
      // 只有真机看得出来，所以至少留一声响。
      console.error("[live] 串并屏：没找到左卡，接线未生效");
      return;
    }
    const bd = left.querySelector(".card-bd");
    const more = left.querySelector(".card-hd .more");
    const h3 = left.querySelector(".card-hd h3");
    if (!bd) return;
    // 卡片名改实话：这屏不再展示"聚类"，展示的是已经处置过的簇。
    if (h3) h3.textContent = "串并处置台账";
    ensureCluStyle();

    const rightCol = container.querySelector(".right-col");
    const rightCards = rightCol ? rightCol.querySelectorAll(".card") : [];

    cluState.container = container;
    cluState.bd = bd;
    cluState.busy = "";
    cluState.busyAct = "";
    cluState.confirmClear = "";
    cluState.err = "";
    // 事件委托只绑一次：重载走的是同一个 `bd`。
    if (!bd.dataset.cluBound) {
      bd.dataset.cluBound = "1";
      bd.addEventListener("click", onCluClick);
    }
    if (!cluState.items.length) {
      bd.innerHTML = '<div class="empty">正在读取本空间的候选簇与处置记录…</div>';
    }

    const [dec, runs, sim] = await Promise.all([
      fetchSafe("/api/v1/investigation/clusters/decisions?limit=50"),
      fetchSafe("/api/v1/entity-graph/runs?limit=1"),
      fetchSafe("/api/v1/entity-graph/similarity/candidates"),
    ]);
    cluState.sim = sim;
    cluState.runs = runs;

    // ── 合并：本次候选簇（优先）+ 没有对应候选的历史处置行 ──────────────
    const rows = dec.ok && Array.isArray(dec.data && dec.data.recent)
      ? dec.data.recent : [];
    const payload = sim.ok && sim.data && sim.data.evaluated === true
      ? sim.data.payload : null;
    const cands = payload && Array.isArray(payload.clusters) ? payload.clusters : [];
    cluState.rows = rows;
    cluState.cands = cands;
    const seen = {};
    const items = [];
    cands.forEach(function (c) {
      const cid = String(c.id || "");
      if (!cid || seen[cid]) return;
      seen[cid] = true;
      const row = rows.find(function (r) { return String(r.cluster_id) === cid; });
      items.push({
        cid: cid, c: c, row: row || null,
        decision: row ? (row.decision || "") : "pending",
        members: (c.members || []).map(String),
      });
    });
    rows.forEach(function (r) {
      const cid = String(r.cluster_id || "");
      if (!cid || seen[cid]) return;
      seen[cid] = true;
      items.push({
        cid: cid, c: null, row: r, decision: r.decision || "",
        members: (r.members || []).map(String),
      });
    });
    const rank = { pending: 0, confirmed: 1, excluded: 2 };
    // 卡片按**相似度降序**；同分时待处置优先，再按簇 id 稳定排序。
    // 历史处置行没有当前结果 ⇒ 相似度未知（-1），永远沉底。
    const simOf = function (it) {
      const v = Number(it && it.c && it.c.confidence);
      return Number.isFinite(v) && v > 0 ? v : -1;
    };
    items.sort(function (a, b) {
      const sa = simOf(a), sb = simOf(b);
      if (sa !== sb) return sb - sa;
      return ((rank[a.decision] == null ? 3 : rank[a.decision]) -
              (rank[b.decision] == null ? 3 : rank[b.decision])) ||
             String(a.cid).localeCompare(String(b.cid));
    });
    cluState.items = items;
    // 从人员档案/命中行带过来的目标簇：还在就选中；不在了如实提示并回落到默认。
    if (cluState.pendingCid) {
      const wanted = String(cluState.pendingCid);
      cluState.pendingCid = "";
      if (items.some(function (i) { return i.cid === wanted; })) {
        cluState.sel = wanted;
      } else {
        cluState.err = "目标簇已不在最近一次串并结果里，已显示最新候选。";
      }
    }
    // 默认选中：上次选的那簇还在就保留，否则选第一条（相似度最高的）。
    // 🔴 右栏不空着 —— 用户不用先猜「该点哪一条」。
    if (!items.some(function (i) { return i.cid === cluState.sel; })) {
      cluState.sel = items.length ? items[0].cid : "";
    }
    // 侧栏角标与这一屏同源：处置/转待核后重载会同步刷新。
    FW.setNavBadge("clusters", items.filter(function (i) {
      return i.decision === "pending";
    }).length);

    // ── 左：候选簇 + 处置台账 ─────────────────────────────────────────
    if (!dec.ok) {
      if (more) more.textContent = "读取失败";
      bd.innerHTML =
        '<div class="empty">读取失败（' + esc(dec.error) +
        "）。⛔ 这里不会显示演示数据。</div>";
    } else if (!items.length) {
      // 缺席 ≠ 0 的反面：没候选、也没处置行，就是都没有。
      if (more) more.textContent = "已处置 · 0 条" + cluUpdatedLabel();
      cluState.filter = "all";
      const banner = cluSimBanner();
      // 与 `paintCluList` 同一套骨架（fixed + scroll）：空态文案很长，
      // 塞进不滚的左卡 `.card-bd` 会被裁掉下半截。
      bd.innerHTML =
        '<div class="clu-fixed">' + (banner.indexOf("<div") === 0 ? banner : "") +
        "</div>" +
        '<div class="clu-scroll"><div class="empty">本空间还没有候选簇，也没有处置记录。<br>' +
        "候选簇由「全库串并挖掘」定期扫全库算出：左下角账号 →「显示与研判设置」→ 打开它，" +
        "或点「立即挖掘一次」（无需线索，也无需先跑研判图谱）。" +
        "算出的簇会列在本屏「待处置」档，就地确认/排除。" +
        "（判断按簇 id 记住；成员一变，旧处置就不再匹配。）</div></div>";
    } else {
      // 标题右侧除了数量，还要有**这份数据上次更新于何时**（用户：
      // 「标题右侧把上次更新时间显示出来吧」）—— 候选快照 / 最近处置取较新者。
      if (more) more.textContent = "候选 " + cands.length + " · 已处置 " +
        rows.length + " 条" + cluUpdatedLabel();
      paintCluList(bd);
    }

    // ── 右栏：上卡（摘要+按钮 ｜ 相似度构成）+ 下卡（簇内警情明细）────────
    const topBd = rightCards[0]
      ? rightCards[0].querySelector(".card-bd") : null;
    cluState.bdSummary = topBd ? topBd.querySelector("#cluSummary") : null;
    cluState.bdBasis = topBd ? topBd.querySelector("#cluBasis") : null;
    cluState.bdCases = rightCards[1]
      ? rightCards[1].querySelector(".card-bd") : null;
    // 表头排序：绑在**容器**上（重画只换 innerHTML，监听不丢）
    if (cluState.bdCases && !cluState.bdCases.dataset.cluSortBound) {
      cluState.bdCases.dataset.cluSortBound = "1";
      cluState.bdCases.addEventListener("click", onCluCasesClick);
    }
    // 🔴 处置按钮在**右栏**摘要卡里，之前只把 onCluClick 绑在左卡 ⇒
    //    点「确认串案 / 排除重复 / 转待核」没有任何后续。右栏也要绑。
    [cluState.bdSummary, cluState.bdBasis].forEach(function (el) {
      if (el && !el.dataset.cluBound) {
        el.dataset.cluBound = "1";
        el.addEventListener("click", onCluClick);
      }
    });
    paintCluRight();
  }

  /** 运营页（驾驶舱…）的唯一实现在 `framework/inv-ops.js`（ES module）。
   *  ⛔ 别在包里再写一份：三包各写一份一定会漂，而漂了不报错。 */
  let opsMod = null;
  function loadOpsLib() {
    if (!opsMod) {
      opsMod = import("/static/investigation-dist/framework/inv-ops.js");
    }
    return opsMod;
  }

  async function loadCockpit(container) {
    let mod;
    try {
      mod = await loadOpsLib();
    } catch (e) {
      container.innerHTML =
        '<div class="empty">驾驶舱模块加载失败（' + esc(e.message) +
        "）—— 是模块没加载，不是没有数据。</div>";
      return;
    }
    return mod.renderCockpit(container);
  }

  async function loadPlans(container) {
    let mod;
    try {
      mod = await loadOpsLib();
    } catch (e) {
      container.innerHTML =
        '<div class="empty">自动研判模块加载失败（' + esc(e.message) +
        "）—— 是模块没加载，不是没有计划。</div>";
      return;
    }
    return mod.renderPlans(container);
  }

  /** 🔴🔴 边标签必须从 ECharts 的 LabelManager 里摘出来（`disableLabelLayout`）。
      只要 series 上有 `labelLayout`（节点 `hideOverlap` 要它），管理器就把所有带字的
      元素按**全局坐标**摆；节点标签每帧由宿主按 `position` 重算，**边标签没有
      position** ⇒ 拖拽 / 缩放时只动线不动字（首帧也会摆偏）。
      摘出来之后边标签留在宿主坐标系里，自己跟着线走。
      ⚠️ 名单在 `series:beforeupdate` 才重建 ⇒ 打标当帧还没生效，**必须再渲染一帧**
      （merge，⛔ notMerge：力导向要沿用当前位置，图不能重排）。 */
  function unmanageEdgeLabels(inst) {
    if (!inst) return 0;
    const s = inst.getModel().getSeriesByIndex(0);
    const ed = s && s.getEdgeData && s.getEdgeData();
    if (!ed) return 0;
    let n = 0;
    for (let i = 0; i < ed.count(); i++) {
      const el = ed.getItemGraphicEl(i);
      const t = el && el.getTextContent();
      if (t && !t.disableLabelLayout) {
        t.disableLabelLayout = true;
        n++;
      }
    }
    return n;
  }

  function downloadBlob(blob, name) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  /** 证据包请求体 = 屏上这份 `done` **原样**（stats / counts 不重算）。 */
  function evidencePayload(done) {
    const g = (done && done.graph) || {};
    const steps = Array.isArray(done && done.steps) ? done.steps : [];
    return {
      termination: done.termination || {},
      stats: done.stats || {},
      truncated: done.truncated || g.truncated || {},
      graph: g,
      steps: steps.map(function (s) {
        return {
          step_id: s.step_id, state: s.state, purpose: s.purpose || "",
          intent: s.intent || "", sql: s.sql || "",
          row_count: s.row_count, elapsed_ms: s.elapsed_ms, llm_ms: s.llm_ms,
          advanced: s.advanced, advances_depth: s.advances_depth,
          gate: (s.verdict && s.verdict.gate) || s.gate || "",
          code: (s.verdict && s.verdict.code) || s.code || "",
        };
      }),
      negatives: done.negatives || [],
      brief: done.brief || "",
      summary: done.summary || "",
      scope: done.scope || null,
    };
  }

  /** 证据包导出（研判图谱页「研判结论」）。🔴 只认这一份原样 `done`：
      过程没跑完就没有 `done` ⇒ 按钮根本不存在；导出体不重算统计（见 evidencePayload）。 */
  async function exportEvidencePack(done, btn, noteEl) {
    if (!done) return;
    if (btn) { btn.disabled = true; btn.textContent = "打包中…"; }
    if (noteEl) noteEl.textContent = "";
    try {
      const resp = await fetch("/api/v1/entity-graph/export", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(evidencePayload(done)),
      });
      if (!resp.ok) {
        let detail = "";
        try { const j = await resp.json(); detail = j.detail || j.error || ""; }
        catch (e) { /* 非 JSON（网关页之类）就用状态码 */ }
        if (noteEl) noteEl.textContent = "导出失败：" + (detail || ("HTTP " + resp.status));
        return;
      }
      const blob = await resp.blob();
      const cd = resp.headers.get("Content-Disposition") || "";
      const m = /filename="?([^";]+)"?/.exec(cd);
      downloadBlob(blob, (m && m[1]) || "entity-graph-evidence.zip");
    } catch (e) {
      if (noteEl) noteEl.textContent = "导出失败：" + ((e && e.message) || e);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "导出证据包（zip）"; }
    }
  }

  /* 总览（2026-11-29 两次改版）：
     ① 原来这一屏是「案件数量 / 破案数 / 已结案数 / 报案数 + 近 7 日趋势 +
        类型构成 + 辖区分布」，走语义层指标并逐条展开口径 SQL。用户判定：
        「我们这个可是研判啊，你去呈现案件数有何意义呢」⇒ 案件口径整屏撤下。
     ② 用户接着要「有图，有特征」——只看清单太像文件列表。⇒ 补上**研判自己的**
        两张图：最近 14 天运行趋势（折线，红=失败）与失败主因分布（横条），
        以及跟图同窗口的四个 KPI。图与 KPI 都取 `GET /api/v1/investigation/cockpit`，
        ⛔ 不与 `/overview` 的「最近 50 行」混算（两个窗口混在一屏 = 静默串口径）。
     ⛔ 别把「案件总数 / 辖区分布」那套接回来 —— 警情口径属于 `/bigscreen`。
     判据：`tests/test_investigation_shell_overview.py`（OV1~OV10）。 */

  /** 千分位；⛔ 非有限值给「—」，不是 0。 */
  function fmtNum(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return "—";
    return n.toLocaleString("zh-CN");
  }

  /** 毫秒分位：`null` = 没有计时样本 ⇒ 「—」，⛔ 写成 0ms（与驾驶舱同一口径）。 */
  function fmtMs(v) {
    if (v === null || v === undefined) return "—";
    const n = Number(v);
    if (!Number.isFinite(n)) return "—";
    return n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + " s" : n + " ms";
  }

  /** 骨架占位：首屏取数没回来时用它，⛔ 别只写「正在读取…」—— 那看起来像坏了。 */
  function skBody(rows) {
    let out = '<div class="sk-stack">';
    for (let i = 0; i < (rows || 4); i++) {
      out += '<span class="sk" style="width:' + (94 - i * 11) + '%"></span>';
    }
    return out + "</div>";
  }

  /** 卡头「口径」图标：说明**只在悬停 / 键盘聚焦时**出现。
      用户 2026-11-29 原话：「这种提示要么删掉，要么就表名后面加个 svg，悬停时才显示」
      ⇒ 两张横条卡的常驻脚注已删，口径收进这颗 ⓘ。`tip` 走 `data-tip` + `::after`
      的 `content:attr()`，是**纯文本** ⇒ ⛔ 别往里塞 `<code>` 这种标签（会原样露出来）。 */
  function ovInfo(id, tip) {
    const safe = esc(tip);
    return '<span class="ov-info" id="' + esc(id) + '" tabindex="0" data-tip="' +
      safe + '" aria-label="' + safe + '">' +
      '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">' +
        '<circle cx="8" cy="8" r="6.3" fill="none" stroke="currentColor" ' +
          'stroke-width="1.4"/>' +
        '<path d="M8 7.1v3.9" stroke="currentColor" stroke-width="1.6" ' +
          'stroke-linecap="round"/>' +
        '<circle cx="8" cy="4.9" r="0.9" fill="currentColor"/>' +
      "</svg></span>";
  }

  /** 取到真数后回填口径（分母 / 合计 / 截至时间都是运行时才知道的）。
      🔴 这是**模块级**函数，⛔ 别用 `$`：`$` 是 `loadOverview` **函数内**的
      `const $ = id => container.querySelector(…)`。2026-11-29 第一版写成 `$(id)`
      ⇒ `ReferenceError: $ is not defined`，把 `loadOverview` 后半段（辖区 /
      数据源 / 预警流）整段带走，看着像「所有卡片都刷不出来」。 */
  function setOvTip(id, tip) {
    const el = document.getElementById(id);
    if (!el) return;
    el.setAttribute("data-tip", tip);
    el.setAttribute("aria-label", tip);
  }

  /* ═══ 数据源心跳（只喂侧栏页脚）══════════════════════════════════════
     🔴 2026-11-29 起总览**不再有数据源卡** —— 心跳全屏只此一处消费者。
     ⛔ 再往页面里加第二个出口：两处各算一遍，两次之间心跳可能刚好翻面，
     屏上就会出现「页脚 3/4 在线、卡片 2/4 在线」而没有任何报错。
     🔴 心跳回答的是「连不连得上」，⛔ 不是「数据截至几点」：别把 `checked_at`
     说成数据新鲜度。没有 `health` 键 = 心跳还没跑过，⛔ 不是「离线」。 */

  let srcHealthPromise = null;

  /* 2026-11-29 用户先嫌「左下角信息这么多」，随后只留下数据源这一条
     （「数据源 2/2 这个还是加回来吧」）⇒ 领域包那行仍不进侧栏，但数据源心跳
     保留**一行短标签**；完整口径进 `title`（⛔ 不再常驻整句）。
     这份 Promise 同时供侧栏与总览「数据源接入」卡（`loadOverview`），只拉一次。 */
  function loadSourceHealth() {
    if (!srcHealthPromise) {
      srcHealthPromise = fetchSafe("/api/v1/investigation/datasources")
        .then(function (r) {
          paintSourceHealth(r);
          // 🔴 只缓存成功结果：页面刚好在服务重启时打开 ⇒ 失败的 Promise
          //    会被永久复用，侧栏一直显示「数据源读取失败」，刷新前无法自愈。
          if (!r.ok) {
            srcHealthPromise = null;
            setTimeout(function () { loadSourceHealth(); }, 5000);
          }
          return r;
        });
    }
    return srcHealthPromise;
  }

  /** UTC ISO → 浏览器本地 HH:mm；解析不了返回空串（⛔ 不猜一个时间）。 */
  function srcHHMM(v) {
    if (!v) return "";
    const d = new Date(v);
    if (isNaN(d.getTime())) return "";
    const p = function (n) { return ("0" + n).slice(-2); };
    return p(d.getHours()) + ":" + p(d.getMinutes());
  }

  /** 一份口径，给总览「数据源接入」卡。`probed` 是**已探测**数（⛔ 不是配置总数）。 */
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

  /** 侧栏那一行：**只放短标签**，完整口径（在线/已探测/未探测、探测间隔）进
      `title`。⛔ 别再回退成整句 —— 用户 2026-11-29 就是嫌那一长串。 */
  function paintSourceHealth(r) {
    const line = document.getElementById("srcHealth");
    if (!line) return;
    if (!r.ok) {
      const why = String(r.error || "未知错误");
      line.title = "数据源健康：读取失败（" + why +
        "；⛔ 不等于连不上）";
      line.innerHTML = '<span class="src-left"><span class="dot" ' +
        'style="background:var(--dot-idle)"></span> 数据源读取失败（' +
        esc(why) + "）</span>";
      return;
    }
    const s = srcSummary(r.data);
    let txt, short, dot;
    if (!s.enabled) {
      txt = "数据源心跳：已关闭";
      short = "数据源已关闭";
      dot = "var(--dot-idle)";
    } else if (!s.items.length) {
      txt = "数据源健康：未配置数据源（≠ 连不上）";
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

  /* ═══ 研判总览：业务态势为主（2026-11-29 第三稿，用户定版） ═════════════
     第一稿是「平台运维面」（需要你处理 / 最近处置 / 自动研判 / 最近报告 /
     失败特征）：它们回答的是「这个工具自己跑得怎样」，演示空间里天然是空的，
     用户的原话是「和研判密切相关但是并不重要的信息」。定版换成**业务态势**：
     警情趋势、警情类型构成、辖区警情分布、公安数据源接入，各块都接真数据。

     🔴 五个来源的口径各不相同，⛔ 别混：
       1. 趋势 / 类型 / 破案数 = `POST /api/v1/metrics/query`（语义层指标
          「案件数量」「破案数」）。指标不存在或本角色不可见 ⇒ **404** ⇒ 写
          「指标未配置/不可见」，⛔ 不画 0；`executed=false` ⇒ 写服务端那句
          error，⛔ 不画 0。
       2. 窗口**锚在数据最后一天**，⛔ 不是今天：演示库的案件止于 2026-06 前后，
          按「今天」往回 14 天会整屏 0 —— 那看起来像「一条警情都没有」，其实只是
          业务库没更新。做法：先取近 365 天按日计数，取 max(happen_time) 作窗末，
          再回填窗口里每一天（那天没案件 = 真的 0 起，与「没取到」不同）。
       3. 辖区 = `GET /api/v1/stats/bigscreen/geo?source=case`（案发地、全部案件）；
          四态 ok / disabled / denied / error **分开画**，⛔ 不可用画成 0；
          地址匹配不上的行**单列**，⛔ 不分摊到区。
       4. 数据源 = `/api/v1/investigation/datasources`，**与侧栏共用同一个 Promise**
          （`loadSourceHealth`）⇒ 两处数字永远一致。`health=null` = 还没探测过，
          ⛔ 不是「离线」；心跳回答的是「连不连得上」，⛔ 不是数据新不新。
       5. 研判运行 = `/api/v1/investigation/overview`（运行台账），**降级为预警卡
          footer 的一行**（运维面信息，用户第一稿就说过不重要）。
       6. 实时预警流 = `/api/v1/investigation/alerts`（`inv_alerts`，2026-11-29 起
          落库）。🔴 「0 条」有**平安 / 未知**两态：`unknown_reason` 非空 ⇒ 横幅
          照写，⛔ 画成「无预警」；从没跑过 ⇒ 说「还没有来源」。30s 轮到一次，
          ⛔ 不是推送。

     🔴 案件类型码表抄自演示业务库 `case_type_dict`
        （`scripts/seed_demo_case_db.py::CASE_TYPE_NAMES`，10 类）。码表**没有第二种
        合法出处**；表里没有的码如实显示「类型 N（字典未登记）」，⛔ 猜一个名字。
     ═════════════════════════════════════════════════════════════════════ */

  const OV_CASE_TYPE = {
    1: "刷单返利诈骗", 2: "冒充客服退款诈骗", 3: "虚假投资理财诈骗",
    4: "冒充公检法诈骗", 5: "网络贷款诈骗", 6: "交友诱导投资诈骗",
    7: "虚假购物游戏交易诈骗", 8: "网络赌博跑分洗钱", 9: "裸聊敲诈勒索",
    10: "二手交易私下转账",
  };

  /** 本地日期 `YYYY-MM-DD`（⛔ 不用 `toISOString`：那是 UTC，晚上会差一天）。 */
  function ovDate(d) {
    const p = function (n) { return String(n).padStart(2, "0"); };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
  }

  /** `YYYY-MM-DD` ± n 天。只做日期运算，跨月/跨年交给 Date。 */
  function ovShift(iso, n) {
    const t = new Date(iso + "T00:00:00");
    t.setDate(t.getDate() + Number(n || 0));
    return ovDate(t);
  }

  function ovTile(label, value, sub, bad) {
    return '<div class="ov-kpi' + (bad ? " is-bad" : "") + '">' +
      '<div class="ov-kpi-l">' + esc(label) + "</div>" +
      '<div class="ov-kpi-v">' + esc(value) + "</div>" +
      '<div class="ov-kpi-s" title="' + esc(sub) + '">' + esc(sub) + "</div></div>";
  }

  /** 指标取数的三态：没取到（含 404）/ 没跑起来 / 跑出来。
      🔴 三者都**不能**落成 0 —— 「指标不存在」和「窗口内 0 起」是两件事。 */
  function ovMetric(res) {
    if (!res || !res.ok) {
      const why = (res && res.status === 404)
        ? "指标未配置，或对本角色不可见"
        : ("读取失败（" + esc((res && res.error) || "未知错误") + "）");
      return { why: why, rows: [] };
    }
    const d = res.data || {};
    if (d.executed === false) {
      return { why: "取数没跑起来：" + esc(String(d.error || "服务端没有给原因")), rows: [] };
    }
    return {
      why: "",
      rows: Array.isArray(d.rows) ? d.rows : [],
      truncated: !!d.truncated,
    };
  }

  /* ═══ 实时预警流：行渲染 / 首屏 / 30s 轮询 ═══════════════════════════
     🔴 三条口径（对应后端 `unknown_reason` 与三态）：
       1. `unknown_reason` 非空 ⇒ 顶部横幅照写，即使 0 条也⛔ 说「平安」；
       2. 从没跑过 ⇒ 说「还没有来源」（预警只由研判产出），⛔ 说「暂无预警」；
       3. 读失败 ⇒ 说读取失败，⛔ 当 0 条。
     轮询是 30s 拉一次（⛔ 不是推送）；页面切走（容器内容被换掉）就停表。 */

  let ovAlertsTimer = null;

  /** 一条预警：类别徽标 + 实体 + 命中次数/时间 + 确认。 */
  function ovAlertRow(it) {
    const isCluster = String(it.source || "") === "cluster";
    const cat = String(it.category_label || it.category || "预警");
    const who = isCluster
      ? (Number(it.member_count || 0) + " 个实体")
      : String(it.entity_value || it.entity_id || "—");
    const unit = String(it.unit || "");
    // 🔴 值/阈值可能是 NULL（簇没有值）⇒ 不显示，⛔ 写 0。
    const val = (it.value == null)
      ? ""
      : "值 " + fmtNum(it.value) + unit +
        (it.threshold == null ? "" : "（阈值 " + fmtNum(it.threshold) + unit + "）");
    const meta = [
      "命中 " + Number(it.hits || 0) + " 次",
      it.last_seen_at ? fmtTime(it.last_seen_at) : "",
      val,
    ].filter(Boolean).join(" · ");
    const tip = String(it.title || "");
    const members = (isCluster && Array.isArray(it.members) && it.members.length)
      ? '<div class="ov-row-m" title="' + esc(it.members.join("、")) + '">' +
        esc(it.members.join("、")) + "</div>"
      : "";
    return '<div class="ov-row ov-alert">' +
      '<div class="ov-row-h"><span class="tag ' + (isCluster ? "blue" : "hot") + '">' +
        esc(cat) + "</span>" +
        '<span class="ov-t" title="' + esc(tip) + '">' + esc(who) + "</span>" +
        '<button type="button" class="ov-ack" data-ack="' + esc(String(it.id || "")) +
        '" title="标为已确认：只从默认流里隐藏，不删除、不代表风险解除">确认</button>' +
      "</div>" +
      '<div class="ov-row-m" title="' + esc(tip) + '">' + esc(meta) + "</div>" +
      members +
      (it.cluster_excluded
        ? '<div class="ov-row-m">已被人工排除（后续运行不再为它产生预警）</div>' : "") +
      "</div>";
  }

  function paintAlerts(container, res) {
    const el = container.querySelector("#ovAlerts");
    if (!el) return false;                     // 用户已经切走这一页
    const more = container.querySelector("#ovAlertMore");
    if (!res || !res.ok) {
      el.innerHTML = '<div class="empty">预警流读取失败（' +
        esc((res && res.error) || "未知错误") +
        "）。⛔ 不写「暂无预警」—— 读不到不等于没有。</div>";
      if (more) more.textContent = "读取失败";
      return true;
    }
    const d = res.data || {};
    const items = Array.isArray(d.items) ? d.items : [];
    const unknown = String(d.unknown_reason || "");
    let html = "";
    if (unknown) {
      html += '<div class="ov-alert-warn">⚠️ ' + esc(unknown) + "</div>";
    }
    if (!items.length) {
      let txt;
      if (!d.last_run) {
        txt = "本空间还没有研判运行 —— 预警只由研判产出，⛔ 不是「暂无预警」。" +
          '去 <a href="#graph">研判图谱</a> 跑一次。';
      } else if (unknown) {
        txt = "最近一次没判成标签 ⇒ 这段区间的标签类预警是未知，⛔ 不是平安。";
      } else {
        txt = "最近一次运行没有命中任何预警规则（已判定 ⇒ 这个 0 是真的 0）。";
      }
      html += '<div class="empty">' + txt + "</div>";
      if (more) more.textContent = "0 条";
      el.innerHTML = html;
      return true;
    }
    html += items.map(ovAlertRow).join("");
    el.innerHTML = html;
    if (more) {
      const shown = items.length;
      const all = Number(d.total || 0);
      more.textContent = (all > shown ? shown + " / " + all : String(all)) + " 条";
    }
    // 确认：只藏不删（`status=all` 里仍在）；失败把按钮交回人手，⛔ 静默。
    Array.prototype.forEach.call(el.querySelectorAll("[data-ack]"), function (btn) {
      btn.addEventListener("click", function () {
        const id = btn.getAttribute("data-ack");
        btn.disabled = true;
        btn.textContent = "…";
        postSafe("/api/v1/investigation/alerts/" + encodeURIComponent(id) + "/ack", {})
          .then(function (r) {
            if (!r.ok) {
              btn.disabled = false;
              btn.textContent = "重试";
              btn.title = "确认失败：" + (r.error || "未知错误");
              return;
            }
            const row = btn.closest(".ov-alert");
            if (row) row.remove();
          });
      });
    });
    return true;
  }

  function startAlertsPolling(container) {
    if (ovAlertsTimer) { clearInterval(ovAlertsTimer); ovAlertsTimer = null; }
    ovAlertsTimer = setInterval(function () {
      // 切走 = `FW.container.innerHTML` 被换掉 ⇒ 这里找不到节点 ⇒ 停表。
      if (!container.querySelector("#ovAlerts")) {
        clearInterval(ovAlertsTimer); ovAlertsTimer = null; return;
      }
      if (document.hidden) return;             // 后台标签页不轮询（省请求）
      fetchSafe("/api/v1/investigation/alerts?limit=20").then(function (r) {
        if (!container.querySelector("#ovAlerts")) {
          clearInterval(ovAlertsTimer); ovAlertsTimer = null; return;
        }
        paintAlerts(container, r);
      });
    }, 30000);
  }

  // ── 总览布局（v1：块集合 + 顺序 + 窗口天数；⛔ 拖拽像素）──────────────
  /* 后端 `GET/PUT /investigation/overview/layout` 是唯一真值（目录也在响应里，
     ⛔ 前端另抄名单）。默认值与 `utils/investigation_layout_store.py` 一致：
     后端读失败 / 没配过时，这里也回落同一份，屏不会变白。 */
  const OV_DEFAULT_LAYOUT = {
    widgets: ["trend", "types", "districts", "sources", "alerts", "runs"],
    window_days: 14,
  };

  function loadOvLayout() {
    return fetchSafe("/api/v1/investigation/overview/layout").then(function (r) {
      const d = (r && r.ok) ? (r.data || {}) : {};
      if (!Array.isArray(d.widgets) || !d.widgets.length) {
        return {
          widgets: OV_DEFAULT_LAYOUT.widgets.slice(),
          window_days: OV_DEFAULT_LAYOUT.window_days,
          can_edit: false, catalog: [], window_days_options: [],
        };
      }
      return {
        widgets: d.widgets.filter(function (k) { return typeof k === "string"; }),
        window_days: Number(d.window_days) || OV_DEFAULT_LAYOUT.window_days,
        can_edit: !!d.can_edit,
        catalog: Array.isArray(d.catalog) ? d.catalog : [],
        window_days_options: Array.isArray(d.window_days_options)
          ? d.window_days_options : [],
      };
    });
  }

  /* 槽位：目录的 slot 是固定档，**不是任意像素**。
     🔴 2026-11-29 用户改版：「下方三张卡片」+「警情趋势占两列」：
     上排 = trend 跨 2 列（左）+ alerts 1 列（右）；下排 = 类型/辖区/数据源 三张。
     （旧版 types 占中间整列通高 ⇒ 下排只剩两张，用户明确否掉。）
     没有预警流 ⇒ 趋势独占上排整行（⛔ 右列留空槽）；只有主图 ⇒ 它铺满。 */
  function ovSlots(W) {
    const hasAlerts = W.indexOf("alerts") >= 0;
    const normals = ["types", "districts", "sources"].filter(function (k) {
      return W.indexOf(k) >= 0;
    });
    const cells = [["1", "2"], ["2", "2"], ["3", "2"]];
    const s = { trend: hasAlerts
      ? "grid-column:1 / 3;grid-row:1"
      : "grid-column:1 / -1;grid-row:1" };
    normals.forEach(function (k, i) {
      if (cells[i]) s[k] = "grid-column:" + cells[i][0] + ";grid-row:" + cells[i][1];
    });
    if (hasAlerts) s.alerts = "grid-column:3;grid-row:1";
    if (!normals.length && !hasAlerts) {
      s.trend = "grid-column:1 / -1;grid-row:1 / 3";   // 只剩主图 ⇒ 铺满
    }
    return s;
  }

  /* 布局抽屉：勾选块 + 上下移 + 窗口天数。保存成功后**重新 loadOverview**
     （⛔ 只改本地状态 —— 刷新后又回到旧布局，用户会以为没存上）。 */
  function openOvLayoutDrawer(container, layout) {
    const catalog = Array.isArray(layout.catalog) ? layout.catalog : [];
    const opts = (Array.isArray(layout.window_days_options) &&
                  layout.window_days_options.length)
      ? layout.window_days_options
      : [{ days: 7, label: "近 7 天" }, { days: 14, label: "近 14 天" },
         { days: 30, label: "近 30 天" }];
    const byKey = {};
    catalog.forEach(function (c) { byKey[c.key] = c; });
    let order = (layout.widgets || []).slice();
    let days = Number(layout.window_days) || OV_DEFAULT_LAYOUT.window_days;

    const mask = document.createElement("div");
    mask.className = "ov-drawer-mask";
    mask.innerHTML =
      '<div class="ov-drawer" role="dialog" aria-label="总览布局">' +
        '<div class="ov-drawer-hd"><b>总览布局</b>' +
          '<button type="button" class="ov-x" id="ovLayClose" title="关闭">✕</button></div>' +
        '<div class="ov-drawer-bd">' +
          '<div class="ov-drawer-tip">勾选要显示的块；↑↓ 调整排布顺序。' +
            '主图（警情趋势）不可隐藏。</div>' +
          '<div id="ovLayList"></div>' +
          '<div class="ov-drawer-sub">窗口天数</div>' +
          '<div class="ov-w-days" id="ovLayDays"></div>' +
          '<div class="ov-lay-err" id="ovLayErr"></div>' +
        "</div>" +
        '<div class="ov-drawer-ft">' +
          '<button type="button" class="ov-lay-cancel" id="ovLayCancel">取消</button>' +
          '<button type="button" class="ov-lay-save" id="ovLaySave">保存</button>' +
        "</div>" +
      "</div>";
    container.appendChild(mask);

    const listEl = mask.querySelector("#ovLayList");
    const daysEl = mask.querySelector("#ovLayDays");
    const errEl = mask.querySelector("#ovLayErr");
    const saveBtn = mask.querySelector("#ovLaySave");

    function close() { mask.remove(); }

    function paint() {
      const rest = catalog.map(function (c) { return c.key; })
        .filter(function (k) { return order.indexOf(k) < 0; });
      listEl.innerHTML = order.concat(rest).map(function (k) {
        const c = byKey[k] || { key: k, label: k, desc: "" };
        const on = order.indexOf(k) >= 0;
        const i = order.indexOf(k);
        const locked = !!c.required;
        return '<div class="ov-w-row' + (on ? "" : " is-off") + '">' +
          '<input type="checkbox" data-w="' + esc(k) + '"' +
            (on ? " checked" : "") + (locked ? " disabled" : "") + ">" +
          '<span class="ov-w-k">' + esc(c.label || k) +
            (c.desc ? '<span class="ov-w-d">' + esc(c.desc) + "</span>" : "") +
          "</span>" +
          (on && !locked
            ? '<button type="button" class="ov-w-mv" data-mv="up" data-k="' + esc(k) +
                '"' + (i <= 0 ? " disabled" : "") + ' title="上移">↑</button>' +
              '<button type="button" class="ov-w-mv" data-mv="down" data-k="' + esc(k) +
                '"' + (i >= order.length - 1 ? " disabled" : "") +
                ' title="下移">↓</button>'
            : "") +
          "</div>";
      }).join("");
      daysEl.innerHTML = opts.map(function (o) {
        const d = Number(o.days);
        return '<button type="button" class="ov-days-pill' + (d === days ? " is-on" : "") +
          '" data-days="' + d + '">' + esc(o.label || ("近 " + d + " 天")) + "</button>";
      }).join("");
    }

    listEl.addEventListener("change", function (e) {
      const k = e.target && e.target.getAttribute
        ? e.target.getAttribute("data-w") : null;
      if (!k) return;
      const i = order.indexOf(k);
      if (e.target.checked && i < 0) order.push(k);
      if (!e.target.checked && i >= 0) order.splice(i, 1);
      paint();
    });
    listEl.addEventListener("click", function (e) {
      const b = e.target && e.target.closest ? e.target.closest("[data-mv]") : null;
      if (!b) return;
      const k = b.getAttribute("data-k");
      const i = order.indexOf(k);
      if (i < 0) return;
      const j = b.getAttribute("data-mv") === "up" ? i - 1 : i + 1;
      if (j < 0 || j >= order.length) return;
      order.splice(i, 1);
      order.splice(j, 0, k);
      paint();
    });
    daysEl.addEventListener("click", function (e) {
      const b = e.target && e.target.closest ? e.target.closest("[data-days]") : null;
      if (!b) return;
      days = Number(b.getAttribute("data-days"));
      paint();
    });
    mask.querySelector("#ovLayClose").addEventListener("click", close);
    mask.querySelector("#ovLayCancel").addEventListener("click", close);
    mask.addEventListener("click", function (e) { if (e.target === mask) close(); });
    saveBtn.addEventListener("click", function () {
      if (!order.length) {
        errEl.textContent = "至少要保留主图（警情趋势）。";
        return;
      }
      saveBtn.disabled = true;
      errEl.textContent = "";
      putSafe("/api/v1/investigation/overview/layout",
              { widgets: order, window_days: days }).then(function (r) {
        if (!r.ok) {
          saveBtn.disabled = false;
          errEl.textContent = "保存失败：" + (r.error || "未知错误");
          return;
        }
        close();
        loadOverview(container);   // 保存后按新布局重画（⛔ 只改本地状态）
      });
    });
    paint();
  }

  /* ── 顶栏「◧ 布局」入口（2026-11-29 用户：「布局这个放在顶部吧，
     替换掉数据口径，我觉得数据口径不需要」）────────────────────────────
     🔴 它是**按页**的：只挂在总览页。换页必须摘掉 —— 否则在别的页点它
     会拿这次页面闭包里的 `container` 去开抽屉，而那个容器早已被
     `FW.switch` 换掉（点了没反应、零报错）。非管理员不挂，并把
     「ⓘ 数据口径」原样露出来（那个按钮归 `framework/demo-banner.js`，
     这里只临时藏，⛔ 不删别人的节点）。 */
  let topLayBtn = null;
  function clearTopLayoutBtn() {
    if (topLayBtn && topLayBtn.parentNode) {
      topLayBtn.parentNode.removeChild(topLayBtn);
    }
    topLayBtn = null;
    document.body.classList.remove("ov-layout-on");
  }
  function mountTopLayoutBtn(onClick) {
    clearTopLayoutBtn();
    const host = document.querySelector(".topbar-right");
    if (!host) return;
    const b = document.createElement("button");
    b.type = "button";
    b.id = "ovTopLayBtn";
    b.className = "ov-top-lay";
    b.title = "选择显示的块、顺序与窗口天数";
    b.textContent = "◧ 布局";
    b.addEventListener("click", onClick);
    host.insertBefore(b, host.firstChild);
    topLayBtn = b;
    // 同一位置原来站的是「ⓘ 数据口径」—— 总览页用布局入口替它。
    // 🔴 走 body 类 + CSS，⛔ 不直接藏节点：`demo-banner.js` 排在 boot 之后
    //    才执行，挂载这一刻它可能**还没创建**那个按钮（按 id 找不到 ⇒ 两个
    //    按钮并排）。类名先落到 body 上，无论谁后到，规则都生效。
    document.body.classList.add("ov-layout-on");
  }

  async function loadOverview(container) {
    injectOverviewStyle();
    const LIMIT = 50;
    const layout = await loadOvLayout();
    const WIN_DAYS = Number(layout.window_days) || OV_DEFAULT_LAYOUT.window_days;
    const W = layout.widgets.length ? layout.widgets : OV_DEFAULT_LAYOUT.widgets.slice();
    const has = function (k) { return W.indexOf(k) >= 0; };
    const slot = ovSlots(W);
    const PROBE_DAYS = 365;
    const todayISO = ovDate(new Date());
    const probeStart = ovShift(todayISO, -PROBE_DAYS);
    // 入口在**顶栏**（页面标题行不再放按钮）
    if (layout.can_edit) {
      mountTopLayoutBtn(function () { openOvLayoutDrawer(container, layout); });
    } else {
      clearTopLayoutBtn();
    }
    container.innerHTML =
      '<div class="ov-root">' +
        '<div class="ov-kpis" id="ovKpis">' +
          ovTile("近 " + WIN_DAYS + " 天警情", "…", "按案发时间，正在取数") +
          ovTile("其中已破案", "…", "同窗口，正在取数") +
          ovTile("近 " + WIN_DAYS + " 天研判运行", "…", "驾驶舱读取中") +
          ovTile("数据源在线", "…", "心跳读取中") +
        "</div>" +
        '<div class="ov-main">' +
          (has("trend")
            ? '<section class="card ov-card ov-chart" style="' + slot.trend + '">' +
                '<div class="card-hd"><h3>警情趋势</h3>' +
                  '<span class="more" id="ovTrendMore">按日 · 近 ' + WIN_DAYS + ' 天</span></div>' +
                '<div class="card-bd ov-chart-bd" id="ovChart">' + skBody(2) + "</div>" +
                '<div class="ov-chart-foot" id="ovTrendFoot"></div></section>'
            : "") +
          (has("types")
            ? '<section class="card ov-card ov-side" style="' + (slot.types || "") + '">' +
                '<div class="card-hd"><h3>警情类型构成' +
                  ovInfo("ovTypeInfo", "分母 = 窗口内案件数；码表来自业务库 case_type_dict，" +
                    "未登记的码如实显示，⛔ 不猜名字。") +
                '</h3><span class="more" id="ovTypeMore">同窗口</span></div>' +
                '<div class="card-bd ov-scroll" id="ovTypes">' + skBody(5) + "</div></section>"
            : "") +
          (has("districts")
            ? '<section class="card ov-card ov-district" style="' + (slot.districts || "") + '">' +
                '<div class="card-hd"><h3>辖区警情分布' +
                  ovInfo("ovDistInfo", "全部案件按案发地（crime_address）统计；" +
                    "匹配不上区县名单的地址单列，⛔ 不分摊到区。") +
                '</h3><span class="more" id="ovDistMore">案发地 · 全部案件</span></div>' +
                '<div class="card-bd ov-scroll" id="ovDistrict">' + skBody(6) + "</div></section>"
            : "") +
          (has("sources")
            ? '<section class="card ov-card ov-sources" style="' + (slot.sources || "") + '">' +
                '<div class="card-hd"><h3>公安数据源接入</h3>' +
                  '<span class="more" id="ovSrcMore">心跳</span></div>' +
                '<div class="card-bd ov-scroll" id="ovSources">' + skBody(4) + "</div>" +
                /* foot 的间隔取后端 `interval_s`（⛔ 前端写死「每 15 分钟」） */
                '<div class="ov-src-foot" id="ovSrcFoot">心跳间隔读取中</div></section>'
            : "") +
          (has("alerts")
            ? /* 🆕 实时预警流（占右整列）：`inv_alerts` 的业务预警，30s 轮询。
                 🔴 它**不是**运行台账：台账降级成这张卡 footer 的一行（口径仍取
                 `/overview`）。「0 条」有平安与未知两态 —— `unknown_reason` 非空时
                 必须把横幅画出来（没判标签 ≠ 没有预警）。 */
              '<section class="card ov-card ov-alerts" style="' + slot.alerts + '">' +
                '<div class="card-hd"><h3>实时预警流</h3>' +
                '<span class="more" id="ovAlertMore">读取中</span></div>' +
                '<div class="card-bd ov-scroll" id="ovAlerts">' + skBody(6) + "</div>" +
                (has("runs")
                  ? '<div class="ov-alerts-foot" id="ovRunsFoot">最近运行：读取中</div>'
                  : "") +
                "</section>"
            : "") +
        "</div>" +
        /* 预警流被隐藏但「最近运行」仍勾着：独立一条 footer（⛔ 静默不显示） */
        (!has("alerts") && has("runs")
          ? '<div class="ov-runbar" id="ovRunsFoot">最近运行：读取中</div>' : "") +
      "</div>";

    const $ = function (id) { return container.querySelector("#" + id); };

    // 第一轮：按日计数（锚窗口要用它的 max 日期）+ 驾驶舱 + 台账 + 数据源 + 辖区。
    // 五路各读各的：一个挂了不该把另外几块也拖成空白。
    // `loadSourceHealth` 与侧栏共用同一份 Promise ⇒ 两处数字不会各说各的。
    const [dailyRes, ckRes, ovRes, dsRes, geoRes, alRes] = await Promise.all([
      postSafe("/api/v1/metrics/query", {
        metric: "案件数量",
        dimensions: ["happen_time@day"],
        time_range: { field: "happen_time", start: probeStart, end: todayISO },
        limit: PROBE_DAYS + 10,
      }),
      fetchSafe("/api/v1/investigation/cockpit?days=" + WIN_DAYS),
      fetchSafe("/api/v1/investigation/overview?limit=" + LIMIT),
      loadSourceHealth(),
      fetchSafe("/api/v1/stats/bigscreen/geo?source=case&days=0"),
      fetchSafe("/api/v1/investigation/alerts?limit=20"),
    ]);
    if (!$("ovKpis")) return;   // 用户已经切走这一页

    /* 窗口 = 数据最后一天往回 WIN_DAYS 天。
       🔴 演示库的案件止于 2026-06 前后：按「今天」往回 14 天会整屏 0，那看起来像
       「一条警情都没有」，实际只是业务库没更新。窗口锚在数据上，并把「数据截至
       哪天」写进脚注 —— 数据是新的时两者相等，没有副作用。 */
    const daily = ovMetric(dailyRes);
    const byDay = {};
    if (!daily.why) {
      daily.rows.forEach(function (row) {
        const day = String((row && row[0]) || "").slice(0, 10);
        if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return;   // 日期为空/格式怪的行不猜
        byDay[day] = Number((row && row[1]) || 0) || 0;
      });
    }
    const dayKeys = Object.keys(byDay).sort();
    const dataEnd = dayKeys.length ? dayKeys[dayKeys.length - 1] : "";
    const winStart = dataEnd ? ovShift(dataEnd, -(WIN_DAYS - 1)) : "";
    const winDays = [];
    for (let i = 0; dataEnd && i < WIN_DAYS; i++) winDays.push(ovShift(winStart, i));
    const winCounts = winDays.map(function (d) {
      return Object.prototype.hasOwnProperty.call(byDay, d) ? byDay[d] : 0;
    });
    const winTotal = winCounts.reduce(function (a, b) { return a + b; }, 0);

    // 第二轮：破案数与类型构成 —— 必须和趋势**同一个窗口**，所以等第一轮锚出日期。
    let solvedRes = null;
    let typeRes = null;
    if (dataEnd) {
      const tr = { field: "happen_time", start: winStart, end: dataEnd };
      const pair = await Promise.all([
        postSafe("/api/v1/metrics/query", { metric: "破案数", time_range: tr, limit: 1 }),
        postSafe("/api/v1/metrics/query", {
          metric: "案件数量", dimensions: ["case_type"], time_range: tr, limit: 50,
        }),
      ]);
      solvedRes = pair[0];
      typeRes = pair[1];
    }
    if (!$("ovKpis")) return;   // 第二轮期间用户切走了

    /* 🔴 `ds` 必须在**函数作用域**里：KPI 砖和下方「公安数据源接入」卡
       两处都要用。曾经写在 `if (kpiBox)` 块里 ⇒ 卡那里 `ds` 未定义，
       抛 `ReferenceError` 后**整张卡停在骨架**（看起来像「没数据」，
       控制台才看得到错）。 */
    const ds = dsRes.ok ? srcSummary(dsRes.data) : null;

    // ── KPI 1/2：警情与破案（同一窗口；取不到 ⇒ 「—」并说原因）──────────
    const kpiBox = $("ovKpis");
    if (kpiBox) {
      let t1, s1, t2, s2;
      if (daily.why) {
        t1 = "—";
        s1 = daily.why + " ⇒ 数字未知，⛔ 不画成 0";
        t2 = "—";
        s2 = "同上（没取到警情口径）";
      } else if (!dataEnd) {
        t1 = "—";
        s1 = "近 " + PROBE_DAYS + " 天没有案件记录 ⇒ 窗口锚不出来（⛔ 不画 0）";
        t2 = "—";
        s2 = "同上";
      } else {
        t1 = fmtNum(winTotal);
        s1 = "数据截至 " + dataEnd + "（窗口锚在数据最后一天，⛔ 不是今天）";
        const solved = solvedRes ? ovMetric(solvedRes) : { why: "没取到", rows: [] };
        if (solved.why) {
          t2 = "—";
          s2 = "破案数：" + solved.why + " ⇒ 未知，⛔ 不写 0";
        } else {
          const n = Number((solved.rows[0] || [])[0] || 0) || 0;
          t2 = fmtNum(n);
          s2 = winTotal > 0
            ? "占窗口内警情 " + (n / winTotal * 100).toFixed(1) + "%（按案发时间归入窗口）"
            : "窗口内没有警情 ⇒ 占比无从谈起";
        }
      }

      // ── KPI 3：研判运行（台账；0 次是真的 0，但失败次数因此未知）────
      const ck = ckRes.ok ? (ckRes.data || {}) : null;
      const ckSum = (ck && ck.summary) || {};
      const ckWin = (ck && ck.window) || {};
      const ckRuns = ck ? Number(ckSum.runs || 0) : 0;
      let t3, s3;
      if (!ckRes.ok) {
        t3 = "—";
        s3 = "驾驶舱读取失败（" + ckRes.error + "）⇒ 未知，⛔ 不画成 0";
      } else if (!ckRuns) {
        t3 = "0";
        s3 = "窗口内没有运行记录（0 次是真的 0；失败次数因此未知，⛔ 不是「失败 0 次」）";
      } else {
        t3 = fmtNum(ckRuns);
        s3 = "失败 " + fmtNum(ckSum.failed_runs || 0) + " 次 · 政策拦截不算失败" +
          (ckWin.truncated ? " · 部分样本" : "");
      }

      // ── KPI 4：数据源心跳（与侧栏同一份 Promise；未探测 ≠ 离线）──────
      let t4, s4, bad4 = false;
      if (!dsRes.ok) {
        t4 = "—";
        s4 = "数据源心跳读取失败（" + dsRes.error + "）⇒ 未知";
      } else if (!ds.enabled) {
        t4 = "—";
        s4 = "心跳已关闭 ⇒ 不知道在线几台（⛔ 不是 0 台在线）";
      } else if (!ds.items.length) {
        t4 = "—";
        s4 = "本空间还没有配置数据源";
      } else if (!ds.probed) {
        t4 = "—";
        s4 = "尚未探测（每 " + Math.round(ds.intervalS / 60) + " 分钟一轮）";
      } else {
        t4 = fmtNum(ds.online) + " / " + fmtNum(ds.probed);
        s4 = "在线 / 已探测" + (ds.never ? " · " + ds.never + " 台未探测" : "") +
          " · 心跳回答「连得上」，⛔ 不是数据新不新";
        bad4 = ds.online < ds.probed;
      }

      kpiBox.innerHTML =
        ovTile("近 " + WIN_DAYS + " 天警情", t1, s1) +
        ovTile("其中已破案", t2, s2) +
        ovTile("近 " + WIN_DAYS + " 天研判运行", t3, s3) +
        ovTile("数据源在线", t4, s4, bad4);
    }

    // ── 警情趋势（折线；token 取色，明暗/配色自动跟）────────────────────
    /* ⚠️ SVG 不认 `var()`：`FW.lineChart` 画的时候当场取 token 值 ⇒ **换主题要重画**
       （切页会重画；同页原地切主题不重画，见 pending-browser-verification #520）。 */
    const chartEl = $("ovChart");
    if (chartEl) {
      if (daily.why) {
        chartEl.innerHTML = '<div class="empty">警情趋势没取到：' + daily.why +
          "。<br>⛔ 不画成 0 起 —— 取不到不等于没有警情。</div>";
      } else if (!dataEnd) {
        chartEl.innerHTML = '<div class="empty">近 ' + PROBE_DAYS +
          " 天没有案件记录（业务库可能还没接入 / 没更新）—— 不是图坏了。</div>";
      } else if (typeof FW === "undefined" || typeof FW.lineChart !== "function") {
        chartEl.innerHTML = '<div class="empty">图表模块没加载（<code>FW.lineChart</code>）' +
          "—— 是没画，不是没数据。</div>";
      } else {
        // 🔴 用**裸 `FW`**，不要挂到 window 上：framework.js 是经典脚本里的
        //    `const FW = {...}` ⇒ 全局词法绑定，**不是** window 属性。
        //    写成 window 那一份时恒为 undefined ⇒ 图永远画不出来且只显示「没加载」。
        FW.lineChart(chartEl, {
          labels: winDays.map(function (d) { return d.slice(5); }),
          series: [{ name: "警情", data: winCounts }],
          colors: ["--accent"],
        });
        const footEl = $("ovTrendFoot");
        if (footEl) {
          footEl.textContent = "窗口 " + winStart + " ~ " + dataEnd +
            "（锚在数据最后一天，⛔ 不是今天）· 按案发时间 happen_time@day · " +
            "那天 0 起就是真的 0 起";
        }
        const trendMore = $("ovTrendMore");
        if (trendMore) trendMore.textContent = "近 " + WIN_DAYS + " 天共 " + fmtNum(winTotal) + " 起";
      }
    }

    // ── 警情类型构成（横条 + 占比；未登记的码如实显示）──────────────────
    const typeEl = $("ovTypes");
    const typeMore = $("ovTypeMore");
    if (typeEl) {
      const typed = typeRes ? ovMetric(typeRes) : { why: "没取到", rows: [] };
      if (!dataEnd) {
        typeEl.innerHTML = '<div class="empty">窗口没锚定（近 ' + PROBE_DAYS +
          " 天没有案件记录），⛔ 不画空分布。</div>";
        if (typeMore) typeMore.textContent = "无窗口";
      } else if (typed.why) {
        typeEl.innerHTML = '<div class="empty">类型构成没取到：' + typed.why +
          "。<br>⛔ 不画成「没有分类」。</div>";
        if (typeMore) typeMore.textContent = "读取失败";
      } else {
        const items = typed.rows.map(function (row) {
          const code = String((row && row[0]) == null ? "" : row[0]).trim();
          return { code: code, n: Number((row && row[1]) || 0) || 0 };
        }).filter(function (x) { return x.n > 0; });
        const total = items.reduce(function (a, x) { return a + x.n; }, 0);
        items.sort(function (a, b) { return b.n - a.n || a.code.localeCompare(b.code); });
        setOvTip("ovTypeInfo", "分母 = 窗口内 " + fmtNum(total) +
          " 起；码表来自业务库 case_type_dict，未登记的码如实显示，⛔ 不猜名字。");
        if (!items.length) {
          typeEl.innerHTML = '<div class="empty">窗口内没有案件（' + winStart + " ~ " +
            dataEnd + "）—— 不是分类取不到。</div>";
          if (typeMore) typeMore.textContent = "窗口内 0 起";
        } else {
          /* 演示库 10 类全列（旧 TOP=6 把 4 类塞进「其余」，右列还写着 6/10
             ⇒ 看着像被砍了一半）。长尾口径保留：超过 12 类才收口。 */
          const TOP = 12;
          const top = items.slice(0, TOP);
          const rest = items.slice(TOP);
          const bar = function (label, n, cls) {
            const pct = total > 0 ? (n / total * 100).toFixed(1) + "%" : "—";
            return '<div class="ov-bar' + (cls ? " " + cls : "") + '" title="' +
              esc(label) + " · " + n + " 起 · " + pct + '">' +
              '<span class="ov-bar-k">' + esc(label) + "</span>" +
              '<span class="ov-bar-track"><i style="width:' +
                Math.max(3, Math.round(n / top[0].n * 100)) + '%"></i></span>' +
              '<span class="ov-bar-n">' + pct + "</span></div>";
          };
          let html = top.map(function (x) {
            const label = OV_CASE_TYPE[x.code] || ("类型 " + x.code + "（字典未登记）");
            return bar(label, x.n);
          }).join("");
          if (rest.length) {
            const restN = rest.reduce(function (a, x) { return a + x.n; }, 0);
            html += bar("其余 " + rest.length + " 类", restN);
          }
          typeEl.innerHTML = html;
          if (typeMore) {
            typeMore.textContent = rest.length
              ? top.length + " / " + items.length + " 类"
              : items.length + " 类";
          }
        }
      }
    }

    // ── 辖区警情分布（案发地；四态分开画，未匹配单列）──────────────────
    const distEl = $("ovDistrict");
    const distMore = $("ovDistMore");
    if (distEl) {
      const g = geoRes.ok ? (geoRes.data || {}) : null;
      const st = g ? String(g.status || "") : "";
      if (!geoRes.ok) {
        distEl.innerHTML = '<div class="empty">辖区分布读取失败（' + esc(geoRes.error) +
          "）。⛔ 不画成 0 起。</div>";
        if (distMore) distMore.textContent = "读取失败";
      } else if (st !== "ok") {
        const why = {
          disabled: "这套数据不可用（模块未开 / 地图包没装 / 业务库没有这张表）",
          denied: "权限拒绝（行级或列级）",
          error: "取数出错",
        }[st] || ("未知状态：" + (st || "（接口没回 status）"));
        distEl.innerHTML = '<div class="empty">' + esc(why) +
          (g && g.detail ? "：" + esc(g.detail) : "") +
          "。<br>⛔ 不可用不是「0 起」—— 这是两种完全不同的事。</div>";
        if (distMore) distMore.textContent = st || "未回状态";
      } else {
        const list = Array.isArray(g.districts) ? g.districts.slice() : [];
        list.sort(function (a, b) {
          return (Number(b.victims) || 0) - (Number(a.victims) || 0) ||
            String(a.name || "").localeCompare(String(b.name || ""));
        });
        const max = Math.max.apply(null, [1].concat(list.map(function (x) {
          return Number(x.victims) || 0;
        })));
        const total = (g.total && Number(g.total.victims)) || 0;
        const bar = function (label, n, cls, title) {
          const pct = total > 0 ? (n / total * 100).toFixed(1) + "%" : "—";
          return '<div class="ov-bar' + (cls ? " " + cls : "") + '" title="' +
            esc(title || (label + " · " + n + " 起 · " + pct)) + '">' +
            '<span class="ov-bar-k">' + esc(label) + "</span>" +
            '<span class="ov-bar-track"><i style="width:' +
              Math.max(n > 0 ? 3 : 0, Math.round(n / max * 100)) + '%"></i></span>' +
            '<span class="ov-bar-n">' + fmtNum(n) + "</span></div>";
        };
        let html = list.map(function (x) {
          return bar(x.name || "—", Number(x.victims) || 0);
        }).join("");
        const un = (g.unmatched && Number(g.unmatched.victims)) || 0;
        const unKnown = Array.isArray(g.unknown_districts) ? g.unknown_districts : [];
        let tip = "全部案件按案发地（crime_address）统计，合计 " + fmtNum(total) + " 起";
        if (un > 0) tip += "；地址未匹配 " + fmtNum(un) + " 起单列，⛔ 不分摊到区";
        if (unKnown.length) tip += "；⚠️ 有地址不在区县名单：" + unKnown.join("、");
        if (g.as_of) tip += "；截至 " + String(g.as_of).slice(0, 16);
        setOvTip("ovDistInfo", tip + "。");
        if (un > 0) {
          // 🔴 未匹配的地址**单列**：分摊到区会让地图显得「覆盖全市」，是假的。
          html += bar("地址未匹配", un, "is-warn",
            "地址匹配不上区县名单 · " + un + " 起（⛔ 不分摊到区）");
        }
        distEl.innerHTML = html;
        if (distMore) distMore.textContent = "合计 " + fmtNum(total) + " 起";
      }
    }

    // ── 公安数据源接入（心跳；未探测 ≠ 离线）────────────────────────────
    const srcEl = $("ovSources");
    const srcMore = $("ovSrcMore");
    const srcFoot = $("ovSrcFoot");
    if (srcEl) {
      if (!dsRes.ok) {
        srcEl.innerHTML = '<div class="empty">数据源心跳读取失败（' + esc(dsRes.error) +
          "）。⛔ 这里不写「没有数据源」—— 读不到不等于没配置。</div>";
        if (srcMore) srcMore.textContent = "读取失败";
        if (srcFoot) srcFoot.textContent = "心跳间隔未知（状态读失败）";
      } else if (!ds.items.length) {
        srcEl.innerHTML = '<div class="empty">本空间还没有配置数据源。<br>' +
          "接入业务库后，这里显示每台库的心跳（SELECT 1，回答「连得上」）。</div>";
        if (srcMore) srcMore.textContent = "0 台";
        if (srcFoot) srcFoot.textContent = "心跳每 " +
          Math.round(ds.intervalS / 60) + " 分钟一轮";
      } else {
        /* 每个库一行：状态灯 + 延迟 + **24h 可用率**（探测史）→ 点开才拉表清单。
           🔴 可用率三态：没有史（`probe=null`）或窗口内 0 条（`total_24h=null`）
           ⇒ `—`，⛔ 画 100% / 0%。表清单**惰性**（每个库要连一次，⛔ 开屏拉）。 */
        srcEl.innerHTML = ds.items.map(function (s) {
          const h = s.health;
          const p = s.probe;
          let tag, cls, tip;
          if (!ds.enabled) {
            tag = "心跳关闭"; cls = ""; tip = "心跳开关关着，上面最多是旧值";
          } else if (!h) {
            tag = "未探测"; cls = ""; tip = "还没探测过 —— ⛔ 不是离线";
          } else if (h.ok) {
            tag = "在线"; cls = "green";
            tip = h.checked_at ? "检测于 " + h.checked_at : "连接正常";
          } else {
            tag = "离线"; cls = "red"; tip = h.error || "连接失败";
          }
          const avail = (!p || p.total_24h == null)
            ? "—"
            : Math.round(Number(p.ok_24h) / Number(p.total_24h) * 100) + "%";
          const availTip = (!p || p.total_24h == null)
            ? "窗口内没有探测史 ⇒ 可用率未知（⛔ 不是 100%）"
            : ("24h 内 " + p.ok_24h + " / " + p.total_24h + " 次成功" +
               (p.since ? " · 史起于 " + String(p.since).slice(0, 16) : ""));
          const sid = String(s.id || "");
          return '<div class="ov-row ov-src">' +
            '<div class="ov-row-h"><span class="ov-t" title="' + esc(tip) + '">' +
              esc(s.name || sid || "（未命名）") + "</span>" +
              '<span class="tag' + (cls ? " " + cls : "") + '">' + esc(tag) + "</span>" +
              '<button type="button" class="ov-src-more" data-src="' + esc(sid) +
                '" aria-expanded="false">表清单</button></div>' +
            '<div class="ov-row-m"><span title="' + esc(availTip) + '">' +
              esc(s.db_type || "—") +
              (h && h.latency_ms ? " · " + h.latency_ms + " ms" : "") +
              " · 24h 可用率 " + avail + "</span>" +
              (p && p.last_error
                ? ' · <span title="' + esc(p.last_error) + '">最近错误</span>' : "") +
            "</div>" +
            '<div class="ov-src-tables" data-src-tables="' + esc(sid) + '" hidden></div>' +
            "</div>";
        }).join("");
        if (srcMore) {
          srcMore.textContent = ds.enabled
            ? "在线 " + ds.online + " / 已探测 " + ds.probed +
              (ds.never ? " · " + ds.never + " 未探测" : "")
            : "心跳已关闭";
        }
        if (srcFoot) {
          srcFoot.textContent = (ds.enabled ? "心跳每 " : "心跳已关闭 · 原间隔 ") +
            Math.round(ds.intervalS / 60) + " 分钟一轮";
        }
        // 表清单：点开才请求；失败/不可用给原因（⛔ 画成「0 张表」）。
        Array.prototype.forEach.call(srcEl.querySelectorAll("[data-src]"),
          function (btn) {
            btn.addEventListener("click", function () {
              const sid = btn.getAttribute("data-src");
              const box = srcEl.querySelector(
                '[data-src-tables="' + sid + '"]');
              if (!box) return;
              if (!box.hidden) {
                box.hidden = true;
                btn.setAttribute("aria-expanded", "false");
                btn.textContent = "表清单";
                return;
              }
              box.hidden = false;
              btn.setAttribute("aria-expanded", "true");
              btn.textContent = "收起";
              if (box.getAttribute("data-loaded") === "1") return;
              box.innerHTML = '<div class="ov-row-m">表清单读取中…</div>';
              fetchSafe("/api/v1/investigation/datasources/" +
                        encodeURIComponent(sid) + "/tables").then(function (r) {
                if (!r.ok) {
                  box.innerHTML = '<div class="ov-row-m">表清单读取失败（' +
                    esc(r.error) + "），⛔ 不是「0 张表」</div>";
                  return;                 // 不置 loaded ⇒ 再点会重试
                }
                const d = r.data || {};
                if (d.status !== "ok") {
                  box.innerHTML = '<div class="ov-row-m">' +
                    esc(d.reason || ("表清单不可用（" + (d.status || "未回状态") + "）")) +
                    "</div>";
                  return;
                }
                box.setAttribute("data-loaded", "1");
                const rows = Array.isArray(d.tables) ? d.tables : [];
                const outside = Number(d.outside || 0);
                const head = "表 " + Number(d.total || rows.length) + " / 列 " +
                  Number(d.columns || 0) +
                  (outside > 0 ? " · 范围外 " + outside + " 张（灰）" : "") +
                  (d.truncated ? " · 仅列前 200 张" : "");
                box.innerHTML = '<div class="ov-src-tables-hd">' + esc(head) + "</div>" +
                  rows.slice(0, 8).map(function (t) {
                    return '<div class="ov-src-t' + (t.in_scope ? "" : " is-out") +
                      '" title="' + esc(String(t.name) + " · " + Number(t.columns || 0) +
                        " 列" + (t.is_view ? " · 视图" : "")) + '">' +
                      esc(String(t.name)) + "</div>";
                  }).join("") +
                  (rows.length > 8
                    ? '<div class="ov-src-more-t">等共 ' + rows.length + " 张</div>" : "");
              });
            });
          });
      }
    }

    // ── 最近研判运行（降级为预警卡 footer 的一行；读失败 ≠ 还没跑过）──────
    const d = ovRes.ok ? (ovRes.data || {}) : null;
    const items = (d && Array.isArray(d.items)) ? d.items : [];
    const total = d ? Number(d.total || 0) : 0;
    const runsFoot = $("ovRunsFoot");
    if (runsFoot) {
      if (!ovRes.ok) {
        runsFoot.textContent = "最近运行：读取失败（" + ovRes.error +
          "）· ⛔ 不猜「还没跑过」还是「跑了没记录」";
      } else if (!items.length) {
        runsFoot.textContent = "最近运行：本空间还没跑过研判（预警只由研判产出）" +
          (d && d.enabled === false ? " · 平台关闭了台账写入，历史行仍可读" : "");
      } else {
        const x = items[0];
        const cause = String(x.primary_cause || "");
        const denied = Number(x.denied_steps || 0);
        const state = cause ? ("失败 · 主因 " + cause)
          : (denied > 0 ? "有拦截" : "完成");
        runsFoot.textContent = "最近运行：" + fmtTime(x.created_at) + " · " + state +
          " · 台账共 " + fmtNum(total) + " 次";
        runsFoot.title = String(x.question || "（未记录问句）");
      }
    }

    // ── 实时预警流（首屏一次 + 30s 轮询；轮询只在页面还在时继续）──────────
    if (has("alerts")) {
      paintAlerts(container, alRes);
      startAlertsPolling(container);
    }
  }

  function injectOverviewStyle() {
    if (document.getElementById("live-ov-style")) return;
    const st = document.createElement("style");
    st.id = "live-ov-style";
    /* 🔴 一屏：`.content` 自己是滚动容器（`flex:1;overflow-y:auto`），页面根
       `height:100%` + 两行 grid（KPI / 主区）⇒ 页面**不滚**，卡片体
       各自内部滚（`.ov-scroll`）。卡片必须 `min-height:0`，否则 grid 行按内容
       撑破父级，整页又回到上下滑。
       ⚠️ ≤1180px 主动退回整页滚动（列太窄会把字挤成竖排），⛔ 不硬撑。 */
    st.textContent =
      ".ov-root{height:100%;min-height:520px;display:grid;" +
        "grid-template-rows:auto minmax(0,1fr);gap:12px}" +
      /* 顶栏按钮：与「返回工作台 / ⓘ」同一排、同一副药丸形；token 上色 */
      ".ov-top-lay{display:inline-flex;align-items:center;gap:5px;cursor:pointer;" +
        "font:12.5px/1 var(--font);" +
        "color:var(--ink-2);background:var(--panel);border:1px solid var(--line);" +
        "border-radius:999px;padding:5px 12px;white-space:nowrap;" +
        "transition:background .12s,color .12s,border-color .12s}" +
      ".ov-top-lay:hover{color:var(--accent);border-color:var(--accent);" +
        "background:var(--accent-soft)}" +
      /* 总览页：布局入口顶掉「ⓘ 数据口径」（用户 2026-11-29：数据口径不需要）。
         用 body 类而不是直接藏节点 —— demo-banner.js 可能在挂载之后才建按钮。 */
      "body.ov-layout-on #dataNoteBtn{display:none}" +
      ".ov-kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}" +
      /* KPI 砖：左侧 accent 竖条给「一屏入口」一点结构，坏值换红条。
         🔴 砖底 `--panel` ≠ 屏面 `--bg`（同 token 会静默糊成一片）。 */
      ".ov-kpi{position:relative;background:var(--panel);border:1px solid var(--line);" +
        "border-radius:var(--radius);box-shadow:var(--shadow);" +
        "padding:10px 16px 11px 18px;min-width:0;overflow:hidden}" +
      ".ov-kpi::before{content:'';position:absolute;left:0;top:0;bottom:0;width:3px;" +
        "background:var(--accent);opacity:.7}" +
      ".ov-kpi-l{font-size:12px;color:var(--ink-3);letter-spacing:.01em;" +
        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      ".ov-kpi-v{font-size:26px;font-weight:750;line-height:1.22;margin:2px 0 1px;" +
        "color:var(--ink);font-variant-numeric:tabular-nums}" +
      ".ov-kpi-s{font-size:11px;color:var(--ink-3);line-height:1.4;white-space:nowrap;" +
        "overflow:hidden;text-overflow:ellipsis}" +
      ".ov-kpi.is-bad::before{background:var(--red);opacity:.9}" +
      ".ov-kpi.is-bad .ov-kpi-v{color:var(--red)}" +
      /* 版式：3 列 × 2 行（2026-11-29 用户改版）——
         上排：警情趋势跨 2 列（左）+ 实时预警流 1 列（右，与趋势同高）；
         下排：类型构成 / 辖区分布 / 数据源接入，**三张并排**。
         运行台账降级为预警卡 footer 的一行。 */
      /* 三列**等宽**（用户 2026-11-29 第二轮：「左边这两列要宽一些呢，试试等宽」）：
         趋势 = 2 格宽（2/3），预警流 = 1 格，下排三张各 1 格。 */
      ".ov-main{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));" +
        "grid-template-rows:minmax(0,1.15fr) minmax(0,1fr);gap:12px;min-height:0}" +
      /* 「最近运行」在预警流被隐藏时独立成一行 */
      ".ov-runbar{font-size:11px;color:var(--ink-3);line-height:1.5;padding:0 2px;" +
        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      ".ov-chart{grid-column:1 / 3;grid-row:1}" +
      ".ov-side{grid-column:1;grid-row:2}" +
      ".ov-district{grid-column:2;grid-row:2}" +
      ".ov-sources{grid-column:3;grid-row:2}" +
      ".ov-alerts{grid-column:3;grid-row:1}" +
      ".ov-card{display:flex;flex-direction:column;min-height:0;overflow:hidden}" +
      /* 卡头：淡一档底（`--surface-2`）与卡体分开 + 标题前 accent 短杠。
         四张卡同一套纹理 ⇒ 读起来是一屏、不是四块拼图。 */
      ".ov-card .card-hd{padding:9px 14px;background:var(--surface-2);" +
        "border-bottom:1px solid var(--line)}" +
      ".ov-card .card-hd h3{display:flex;align-items:center;gap:7px;" +
        "font-size:14px;font-weight:650;letter-spacing:.01em}" +
      ".ov-card .card-hd h3::before{content:'';width:3px;height:12px;flex:none;" +
        "border-radius:2px;background:var(--accent)}" +
      ".ov-card .card-hd .more{cursor:default;font-variant-numeric:tabular-nums;" +
        "font-size:11.5px}" +
      ".ov-card .card-bd{padding:0}" +
      /* 选择器要带 `.ov-card`：`.ov-card .card-bd{padding:0}` 是 (0,2,0)，
         只用 `.ov-scroll` 会被它压掉内边距 ⇒ 行与横条贴着卡片边框。 */
      ".ov-card .ov-scroll{flex:1;min-height:0;overflow:auto;padding:4px 14px 8px}" +
      /* 小卡里的空态别用 40px 大留白（那是整页空态的量级） */
      ".ov-card .ov-scroll .empty{padding:18px 6px}" +
      /* 图表体：flex 撑满卡片剩余高度 ⇒ svg 的 `height:100%` 才有确定高度 */
      ".ov-card .ov-chart-bd{flex:1;min-height:0;display:flex;flex-direction:column;" +
        "padding:6px 10px 0}" +
      ".ov-chart-bd>svg{flex:1;min-height:0}" +
      ".ov-chart-foot{font-size:11px;color:var(--ink-3);line-height:1.5;padding:2px 12px 8px;" +
        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      /* 构成/分布横条（同一图形语法；色走 token，暗色与三套配色自动跟） */
      /* 横条行（类型 / 辖区）：
         2026-11-29 用户第三轮：「行密度过密了，看着很吃力……行高宽点，
         至少视觉上要好看点」⇒ 行高 18px→**26px**、字号 12→12.5px、
         轨道 6→8px，斑马底 + 悬停底色。
         标签列要装下 10 字类型名（「虚假购物游戏交易诈骗」≈125px）⇒ 130px；
         区县名短（3~4 字）⇒ 单独 100px，让宽度给条形。 */
      ".ov-bar{display:flex;align-items:center;gap:10px;font-size:12.5px;" +
        "line-height:1.4;min-height:26px;padding:3px 7px;margin:0 -7px 2px;" +
        "border-radius:6px;transition:background .12s ease}" +
      ".ov-bar:nth-child(even){background:var(--surface-2)}" +
      ".ov-bar:hover{background:var(--hover)}" +
      ".ov-bar-k{width:130px;flex:none;color:var(--ink-2);white-space:nowrap;" +
        "overflow:hidden;text-overflow:ellipsis}" +
      /* 区县名短（3~4 字）⇒ 让出宽度给条形，别跟类型名用同一列宽 */
      ".ov-district .ov-bar-k{width:100px}" +
      ".ov-bar-track{flex:1;height:8px;background:var(--rule-soft);border-radius:999px;" +
        "overflow:hidden}" +
      ".ov-bar-track i{display:block;height:100%;background:var(--accent);border-radius:999px}" +
      ".ov-bar.is-warn .ov-bar-track i{background:var(--amber,var(--red))}" +
      ".ov-bar-n{width:54px;text-align:right;font-variant-numeric:tabular-nums;flex:none;" +
        "color:var(--ink);font-weight:650;font-size:12.5px}" +
      /* 卡头口径图标：默认只有一颗 ⓘ，说明**悬停 / 键盘聚焦才出现**。
         用户原话「这种提示要么删掉，要么就表名后面加个 svg，悬停时才显示」
         ⇒ 两张横条卡的常驻脚注已删，⛔ 别再长回来（OV25 钉着）。
         气泡宽度压在 214px：三列布局下卡内宽 ≈330px，再宽会被 `.ov-card`
         的 `overflow:hidden` 裁掉右半句。 */
      ".ov-info{position:relative;display:inline-flex;align-items:center;" +
        "color:var(--ink-3);cursor:default}" +
      ".ov-info:hover,.ov-info:focus-visible{color:var(--accent)}" +
      ".ov-info::after{content:attr(data-tip);position:absolute;left:-2px;" +
        "top:calc(100% + 7px);z-index:30;width:max-content;max-width:214px;" +
        "white-space:normal;padding:6px 9px;border-radius:8px;background:var(--panel);" +
        "color:var(--ink-2);border:1px solid var(--line);box-shadow:var(--shadow);" +
        "font-size:11.5px;font-weight:400;line-height:1.5;letter-spacing:0;" +
        "opacity:0;visibility:hidden;transform:translateY(-2px);pointer-events:none;" +
        "transition:opacity .12s ease,transform .12s ease}" +
      ".ov-info:hover::after,.ov-info:focus-visible::after{opacity:1;visibility:visible;" +
        "transform:none}" +
      /* 行：悬停底要**圆角铺满一行**，所以负边距吃掉滚动区的左右内边距 */
      ".ov-row{display:block;padding:8px 6px;margin:0 -6px;" +
        "border-bottom:1px solid var(--rule-soft);border-radius:6px;" +
        "text-decoration:none;color:inherit}" +
      ".ov-row:last-child{border-bottom:0}" +
      "a.ov-row:hover{background:var(--hover)}" +
      "a.ov-row:hover .ov-t{color:var(--accent)}" +
      ".ov-row-h{display:flex;align-items:baseline;gap:8px;font-size:12.5px;line-height:1.45}" +
      ".ov-t{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}" +
      ".ov-row-m{font-size:11.5px;color:var(--ink-3);line-height:1.5;margin-top:1px;" +
        "overflow:hidden;text-overflow:ellipsis;white-space:nowrap}" +
      /* 预警流：未判定横幅 / 确认钮 / 卡片 footer（最近运行一行） */
      ".ov-alert-warn{font-size:11.5px;line-height:1.5;color:var(--ink-2);" +
        "background:var(--amber-soft,var(--surface-2));border-radius:6px;" +
        "padding:6px 8px;margin:4px 0 6px;white-space:normal}" +
      ".ov-ack{flex:none;font-size:11px;line-height:1.5;padding:1px 8px;border-radius:6px;" +
        "border:1px solid var(--line);background:var(--panel);color:var(--ink-2);" +
        "cursor:pointer}" +
      ".ov-ack:hover:not(:disabled){border-color:var(--accent);color:var(--accent)}" +
      ".ov-ack:disabled{opacity:.55;cursor:default}" +
      ".ov-alerts-foot{flex:none;font-size:11px;color:var(--ink-3);line-height:1.5;" +
        "padding:6px 14px 8px;border-top:1px solid var(--rule-soft);" +
        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      /* 数据源卡：表清单钮 / 惰性表清单体 / 心跳间隔 foot。
         🔴 表清单容器**不能** `display:block`：`hidden` 靠默认 display 生效，
         覆盖成 block 会让收起态照样显示（还看不出来是 bug）。 */
      ".ov-src-more{flex:none;font-size:11px;line-height:1.5;padding:0 7px;" +
        "border-radius:6px;border:1px solid var(--line);background:var(--panel);" +
        "color:var(--ink-2);cursor:pointer;white-space:nowrap}" +
      ".ov-src-more:hover{border-color:var(--accent);color:var(--accent)}" +
      ".ov-src-more[aria-expanded='true']{border-color:var(--accent);color:var(--accent)}" +
      ".ov-src-tables{margin:3px 0 5px;padding:6px 8px;border-radius:6px;" +
        "background:var(--surface-2)}" +
      ".ov-src-tables-hd{font-size:11px;color:var(--ink-3);line-height:1.5;" +
        "margin-bottom:3px}" +
      ".ov-src-t{font-size:11.5px;color:var(--ink-2);line-height:1.65;" +
        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      ".ov-src-t.is-out{color:var(--ink-3);opacity:.72}" +
      ".ov-src-more-t{font-size:11px;color:var(--ink-3);line-height:1.5;margin-top:2px}" +
      ".ov-src-foot{flex:none;font-size:11px;color:var(--ink-3);line-height:1.5;" +
        "padding:6px 14px 8px;border-top:1px solid var(--rule-soft);" +
        "white-space:nowrap;overflow:hidden;text-overflow:ellipsis}" +
      /* 布局抽屉（右滑出）：勾选块 / 上下移 / 窗口天数。抽屉体自己滚，
         ⛔ 别在卡片上 `overflow:hidden`（这里不是卡片，是全屏浮层）。 */
      ".ov-drawer-mask{position:fixed;inset:0;z-index:60;background:rgba(15,23,42,.32)}" +
      ".ov-drawer{position:fixed;top:0;right:0;bottom:0;z-index:61;width:340px;" +
        "max-width:88vw;display:flex;flex-direction:column;background:var(--panel);" +
        "border-left:1px solid var(--line);box-shadow:var(--shadow)}" +
      ".ov-drawer-hd{display:flex;align-items:center;gap:8px;padding:12px 14px;" +
        "border-bottom:1px solid var(--rule-soft);font-size:13.5px;color:var(--ink)}" +
      ".ov-x{margin-left:auto;border:0;background:transparent;color:var(--ink-3);" +
        "cursor:pointer;font-size:14px;line-height:1;padding:2px 4px;border-radius:4px}" +
      ".ov-x:hover{color:var(--ink);background:var(--hover)}" +
      ".ov-drawer-bd{flex:1;min-height:0;overflow:auto;padding:10px 14px}" +
      ".ov-drawer-tip{font-size:11.5px;color:var(--ink-3);line-height:1.55;margin-bottom:6px}" +
      ".ov-w-row{display:flex;align-items:center;gap:8px;padding:7px 0;" +
        "border-bottom:1px solid var(--rule-soft);font-size:12.5px}" +
      ".ov-w-row.is-off{opacity:.62}" +
      ".ov-w-k{flex:1;min-width:0;color:var(--ink-2)}" +
      ".ov-w-d{display:block;font-size:11px;color:var(--ink-3);line-height:1.45}" +
      ".ov-w-mv{flex:none;width:24px;height:22px;border:1px solid var(--line);" +
        "border-radius:5px;background:var(--panel);color:var(--ink-2);cursor:pointer;" +
        "font-size:12px}" +
      ".ov-w-mv:hover:not(:disabled){border-color:var(--accent);color:var(--accent)}" +
      ".ov-w-mv:disabled{opacity:.4;cursor:default}" +
      ".ov-drawer-sub{font-size:12px;color:var(--ink-2);margin:12px 0 6px}" +
      ".ov-w-days{display:flex;gap:6px;flex-wrap:wrap}" +
      ".ov-days-pill{font-size:12px;padding:3px 10px;border-radius:999px;" +
        "border:1px solid var(--line);background:var(--panel);color:var(--ink-2);" +
        "cursor:pointer}" +
      ".ov-days-pill.is-on{border-color:var(--accent);color:var(--accent);" +
        "background:var(--hover)}" +
      ".ov-lay-err{font-size:11.5px;color:var(--red);line-height:1.5;padding:6px 0 0;" +
        "min-height:18px}" +
      ".ov-drawer-ft{display:flex;gap:8px;justify-content:flex-end;padding:10px 14px;" +
        "border-top:1px solid var(--rule-soft)}" +
      ".ov-lay-cancel,.ov-lay-save{font-size:12.5px;padding:5px 14px;border-radius:7px;" +
        "cursor:pointer}" +
      ".ov-lay-cancel{border:1px solid var(--line);background:var(--panel);" +
        "color:var(--ink-2)}" +
      ".ov-lay-save{border:1px solid var(--accent);background:var(--accent);" +
        "color:var(--on-accent)}" +
      ".ov-lay-save:hover:not(:disabled){background:var(--accent-deep)}" +
      ".ov-lay-save:disabled{opacity:.6;cursor:default}" +
      /* 首屏骨架：取数没回来时占位，回来即被真内容替换 */
      ".sk{display:inline-block;height:11px;border-radius:6px;" +
        "background:linear-gradient(90deg,var(--surface-2) 25%,var(--hover) 37%,var(--surface-2) 63%);" +
        "background-size:400% 100%;animation:sk-shine 1.4s ease-in-out infinite}" +
      ".sk-stack{display:flex;flex-direction:column;gap:10px;padding:4px 0}" +
      ".sk-stack .sk{height:12px}" +
      "@keyframes sk-shine{0%{background-position:100% 0}100%{background-position:0 0}}" +
      /* ⚠️ 布局槽位是**内联 style**（块随配置增删），媒体查询必须 `!important`
         才能改回窄屏的单/双列 —— 否则视口变窄后仍按 4 列排，字被挤成竖排。 */
      "@media (max-width:1180px){.ov-root{height:auto;min-height:0}" +
        ".ov-main{grid-template-columns:minmax(0,1fr) minmax(0,1fr);" +
          "grid-template-rows:auto auto auto}" +
        ".ov-chart{grid-column:1 / -1 !important;grid-row:auto !important;" +
          "min-height:320px}" +
        ".ov-side,.ov-district,.ov-sources,.ov-alerts{" +
          "grid-column:auto !important;grid-row:auto !important}" +
        ".ov-card{min-height:240px}}" +
      /* 更窄：4 个 KPI 挤一行会截断标签 ⇒ 2×2（⛔ 缩字号硬塞） */
      "@media (max-width:900px){.ov-kpis{grid-template-columns:repeat(2,minmax(0,1fr))}}" +
      "@media (prefers-reduced-motion:reduce){.sk{animation:none}}";
    document.head.appendChild(st);
  }

  // ── 领域包身份核对（开屏一次，与页无关） ──────────────────────────
  /* 🔴 这条防的是"界面写着公安、取数按金融"而**两边都不报错**：
     前端按 `PACK.pack` 的标签渲染，后端按 `Tenant.config["entity_graph"]["pack"]`
     解析领域包（图例/归一/标签规则全跟着它走）。壳不可能猜出服务端选了哪个包，
     ⇒ 每次开屏取一次真值；**不一致才在内容区顶上挂红条**，一致时什么也不渲染。
     ⚠️ 2026-11-29 用户：「数据源 2/2 · 公安 · 涉诈研判 · v1.0.0 这个没必要的，
     删掉吧」⇒ 侧栏那两行状态字**整行删除**，这里不再写页脚；读取失败只进控制台
     （⛔ 编一条「读取失败」常驻字）。红条**仍保留** —— 它是"图例按金融、界面写公安"
     这种静默错配的唯一可见信号。 */
  // ── 侧栏用户：/auth/me（⛔ 写死名字）──────────────────────────────

  /** 角色码 → 中文名（只用于侧栏显示；原始码仍进 `title`，排查时看得到）。
      ⚠️ 服务端 `ROLES` 是权威；这里是**显示文案**，角色码对不上就回落原码。 */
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
      FW.currentRole = role;
      if (typeof FW.applyPersonnelRole === "function") FW.applyPersonnelRole();
      const roleText = (u && u.role_label) || ROLE_TEXT[role] || role || "当前账号";
      const dept = String((u && u.department) || "").trim();
      // 个人信息只留角色 · 部门；空间名已在上下文/切换器里，不重复。
      const sub = roleText + (dept ? " · " + dept : "");
      box.title = "当前账号" + (role ? " · 角色码 " + role : "");
      // 头像左、姓名右上、角色 · 部门 · 空间右下（`.user-meta` 是纵向 flex）。
      // 🔴 有自定义头像就用 `<img>`；没有才用姓名首字 —— ⛔ 永远画首字会让
      // 用户中心上传的头像在研判壳里「看起来没保存」。
      const avHtml = avatar
        ? '<img src="' + esc(avatar) + '" alt="">'
        : esc(display.charAt(0).toUpperCase());
      box.innerHTML = '<div class="avatar">' + avHtml + "</div>" +
        '<div class="user-meta"><strong>' + esc(display) + "</strong>" +
        '<span class="muted">' + esc(sub) + "</span></div>";
    }).catch(function () { /* 读不到就保留「未登录」占位，⛔ 不编名字 */ });
  }

  function loadPackIdentity() {
    const expect = (window.PACK && window.PACK.pack) || {};

    /** 只在真对不上时挂红条；`html` 是长解释（进内容区，⛔ 进侧栏）。 */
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
      /* 表单里的默认值只认服务端（平台配置可改）⇒ 回填 placeholder / max / 说明。
         ⛔ 读不到就保留「默认」四个字，别猜一个数字写上去。 */
      const b = out && out.budgets;
      if (b) {
        const put = (fid, hintId, v, max, hint) => {
          const el = document.getElementById(fid);
          if (el) {
            if (v) el.placeholder = "默认 " + v;
            if (max) el.max = String(max);
            if (v && max) el.title = "不填就用平台默认 " + v + "（上限 " + max + "）";
          }
          const hh = document.getElementById(hintId);
          if (hh && v && max) {
            hh.textContent = hint + "（默认 " + v + "，上限 " + max + "）";
          }
        };
        put("gpDepth", "gpDepthHint", b.depth, b.max_depth, "关系往外扩展的层数");
        put("gpSteps", "gpStepsHint", b.steps, b.max_steps,
          "模型最多查几次（一次 = 生成 + 查库）");
      }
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
      console.warn("[live:police] 领域包身份读取失败", e);
    });
  }


  /* ════════════════════════════════════════════════════════════════════
     研判图谱页（2026-11-28，从「智能调度」的 GraphView 整页搬进静态壳）

     🔴 画法**只有一份**：`framework/entity-graph-option.js::buildGraphOption`。
        这里只做「把状态摊成参数 → 交给它 → 挂到 canvas」，⛔ 不另写一套画法。
     🔴 三态：没判 / 判了 0 个 / 判了 N 个 —— 标签与实体归一都必须分开说，
        `evaluated === false` ⛔ 渲染成「0 个」。
     🔴 换图必清：路径、时间窗、聚焦、已选步骤都是**上一张图**的东西，
        留到新图上会静默变暗/高亮错的点（Vue 版踩过，这里同一条纪律）。
     🔴 种子是「类型 + 值」两条：图上节点 id 是归一化过的（`suspect:1`），
        回填种子必须先剥掉一次类型前缀，否则服务端再归一一次 ⇒ `suspect:suspect:1`。
     ════════════════════════════════════════════════════════════════════ */
  let gpChart = null;
  let gpData = [];
  let gpAbort = null;
  let gpOptMod = null;
  // 简要概括的请求序号：重跑 / 换页后旧响应回来 ⛔ 不许覆盖新状态。
  let gpNarrSeq = 0;
  // `fullscreenchange` 在 document 上只绑一次（页面重进不重复堆监听）。
  let gpFullBound = false;

  function disposeGp() {
    if (gpAbort) {
      try { gpAbort.abort(); } catch (e) { /* 已经结束 */ }
      gpAbort = null;
    }
    if (gpChart) {
      try { gpChart.dispose(); } catch (e) { /* 容器已经换掉 */ }
      gpChart = null;
    }
    const fs = document.fullscreenElement;
    if (fs && fs.id === "gpCanvas" && document.exitFullscreen) {
      document.exitFullscreen().catch(() => { /* 页面已经离开 */ });
    }
    gpData = [];
  }

  /** 画布内全屏：只放大关系图，不动步骤/详情（Esc 退出，按钮再点也退出）。
   *
   *  🔴 本函数在 `loadGraphPage` **外面**：`q()` 是那个 loader 的局部函数，
   *     这里⛔ 不能直接用；否则 `bindGpFullscreen()` 一调就 `ReferenceError`，
   *     它后面的「高级选项 / 开始研判」监听全都没绑上（两个按钮都点不动）。
   *     ⇒ 容器由调用方显式传进来。
   */
  function bindGpFullscreen(container) {
    const btn = container.querySelector("#gpFull");
    const el = container.querySelector("#gpCanvas");
    if (!btn || !el) return;
    if (!gpFullBound) {
      document.addEventListener("fullscreenchange", () => {
        const on = document.fullscreenElement === container.querySelector("#gpCanvas");
        const b = container.querySelector("#gpFull");
        if (b) b.textContent = on ? "⛶ 退出" : "⛶ 全屏";
        // 全屏元素换了尺寸 ⇒ ECharts 必须跟着重排，否则图还停在半屏大小。
        requestAnimationFrame(() => { if (gpChart) gpChart.resize(); });
      });
      gpFullBound = true;
    }
    if (typeof el.requestFullscreen !== "function") { btn.hidden = true; return; }
    btn.addEventListener("click", () => {
      const target = container.querySelector("#gpCanvas");
      if (!target) return;
      if (document.fullscreenElement) {
        if (document.exitFullscreen) {
          document.exitFullscreen().catch(() => { /* 浏览器已经退出 */ });
        }
        return;
      }
      target.requestFullscreen().catch(() => {
        const n = container.querySelector("#gpNote");
        if (n) n.textContent = "浏览器没有允许进入全屏（可能被权限策略拦截）。";
      });
    });
  }

  function ensureGpStyle() {
    if (document.getElementById("live-graph-style")) return;
    const s = document.createElement("style");
    s.id = "live-graph-style";
    s.textContent = [
      ".gp-q{width:100%;box-sizing:border-box;min-height:54px;resize:vertical;padding:9px 11px;" +
        "border:1px solid var(--line);border-radius:8px;background:var(--surface-2);" +
        "color:var(--ink);font:inherit;font-size:13px;line-height:1.6}",
      ".gp-q:focus{outline:none;border-color:var(--accent)}",
      /* 一句话输入 + 右侧操作列，**再右边是高级选项面板**（用户 2026-11-29：「想在右侧展示，
         就输入框右侧」）。面板收起时 `hidden` 不占位；展开时输入框让出 400px，图不被顶走。 */
      /* 🔴 `align-items:stretch`（用户 2026-11-29：「增加起始实体…整体高度会变高，但是输入框
         高度不变我觉得视觉体验不好」）：面板加一行种子就长高，输入框与操作列必须**跟着拉高**，
         否则右侧一列高、左边一块矮，行列对不齐。`.gp-askline` 内部本来就是 stretch。 */
      ".gp-askrow{display:flex;gap:12px;align-items:stretch}",
      ".gp-askrow>.gp-askline{flex:1;min-width:0}",
      ".gp-askline{display:flex;gap:10px;align-items:stretch}",
      ".gp-askline>.gp-q{flex:1;min-width:0;min-height:64px}",
      ".gp-askacts{flex:0 0 116px;display:flex;flex-direction:column;gap:8px;justify-content:center}",
      ".gp-askacts .btn{width:100%}",
      ".gp-advbtn{justify-content:space-between}",
      ".gp-advbtn .gp-caret{font-size:10px;color:var(--ink-3)}",
      ".gp-advbtn.on{border-color:var(--accent);color:var(--accent)}",
      ".gp-advpanel{flex:0 0 400px;box-sizing:border-box;max-height:340px;overflow:auto;" +
        "border:1px solid var(--line);border-radius:10px;" +
        "background:var(--surface-2);padding:12px 14px 14px;display:flex;flex-direction:column;gap:12px}",
      ".gp-advpanel[hidden]{display:none}",
      /* 窄屏放不下「输入 | 操作 | 面板」三块：面板整块换到下一行（占满宽），仍不压输入框。 */
      "@media (max-width:1180px){.gp-askrow{flex-wrap:wrap}" +
        ".gp-askrow>.gp-askline{flex:1 1 100%}" +
        ".gp-askrow>.gp-advpanel{flex:1 1 100%;max-height:none}}",
      ".gp-advhead{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}",
      ".gp-advhead strong{font-size:13px;font-weight:600}",
      ".gp-advhead span{font-size:11.5px;color:var(--ink-3)}",
      ".gp-advsec{display:flex;flex-direction:column;gap:6px}",
      ".gp-advlabel{display:flex;align-items:baseline;gap:8px;font-size:12.5px;color:var(--ink-2)}",
      ".gp-advhint{font-size:11.5px;color:var(--ink-3)}",
      ".gp-seeds{display:flex;flex-direction:column;gap:6px;margin:0}",
      ".gp-seedrow{display:grid;grid-template-columns:140px minmax(0,1fr) 32px;gap:6px;align-items:center}",
      ".gp-input{width:100%;box-sizing:border-box;padding:6px 9px;border:1px solid var(--line);" +
        "border-radius:7px;background:var(--panel);color:var(--ink);font-size:12.5px}",
      ".gp-input:focus,.gp-num:focus{outline:none;border-color:var(--accent)}",
      ".gp-input.gp-type{cursor:pointer;text-overflow:ellipsis}",
      ".gp-seedrm{padding:4px 0;color:var(--ink-3)}",
      ".gp-seedrm:hover{color:var(--red);border-color:var(--red)}",
      ".gp-addseed{align-self:flex-start;margin-top:2px}",
      ".gp-advgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}",
      ".gp-field{display:flex;flex-direction:column;gap:4px;font-size:12.5px;color:var(--ink-2)}",
      ".gp-field em{font-style:normal;font-size:11.5px;color:var(--ink-3)}",
      /* 导出按钮搬进「实体关系图」卡头（用户：「运行完了…放在这边…这样更显目」）：
         跟右侧计数同一行；空的时候整块不占位（`:empty` 连 gap 一起收掉）。 */
      ".gp-hdright{display:flex;align-items:center;gap:10px;margin-left:auto}",
      ".gp-hdacts{display:flex;align-items:center;gap:8px}",
      ".gp-hdacts:empty{display:none}",
      ".gp-hdacts .btn{padding:4px 10px;font-size:12px}",
      ".gp-hdacts .gp-note{margin:0}",
      /* 失败原因可能长：允许在卡头里折行，⛔ 别把它挤成一条只剩省略号的横线。 */
      ".gp-hdacts .gp-out-note{font-size:11.5px;color:var(--ink-3);max-width:190px;line-height:1.35}",
      ".gp-out-note{font-size:12px;color:var(--ink-3)}",
      ".gp-num{width:100%;box-sizing:border-box;padding:6px 9px;border:1px solid var(--line);" +
        "border-radius:7px;background:var(--panel);color:var(--ink);font-size:12.5px}",
      ".gp-note{font-size:12.5px;color:var(--ink-3);line-height:1.6;margin-top:6px}",
      /* 简要概括：比卡底亮一档 + 左侧强调条（同一 token 会静默消失，⛔ 用 --surface）。 */
      ".gp-narr{margin:0;padding:9px 11px;border-radius:8px;background:var(--surface-2);" +
        "border-left:3px solid var(--accent);line-height:1.75;color:var(--ink);font-size:13px}",
      ".gp-narr-wait{color:var(--ink-3)}",
      ".gp-note.bad{color:var(--red)}",
      ".gp-tools{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-bottom:8px}",
      /* 「更多」菜单：低频开关收在这里，第一排只留复位/存图/查找。
         ⚠️ 浮层挂在 `.gp-menuwrap{position:relative}` 上贴右缘；祖先都不 `overflow:hidden`
         （`card` / `card-bd` / `.gp-tools` 都没有），所以不会被裁。 */
      ".gp-menuwrap{position:relative;margin-left:auto}",
      ".gp-menu{position:absolute;right:0;top:calc(100% + 6px);z-index:30;min-width:190px;" +
        "display:flex;flex-direction:column;gap:5px;padding:8px;border:1px solid var(--line);" +
        "border-radius:10px;background:var(--panel);box-shadow:var(--shadow)}",
      ".gp-menu[hidden]{display:none}",
      ".gp-menu-t{font-size:11.5px;color:var(--ink-3);padding:2px 3px 1px}",
      ".gp-menu .btn{width:100%;text-align:left;justify-content:flex-start}",
      ".gp-find{width:150px;padding:5px 8px;border:1px solid var(--line);border-radius:6px;" +
        "background:var(--surface-2);color:var(--ink);font-size:12.5px}",
      ".gp-chip.on{border-color:var(--accent);color:var(--accent);background:var(--accent-soft)}",
      /* 整页按视口定高：中栏/详情自己滚 ⇒ 图谱页**没有页面下滑条**（用户 2026-11-29）。
         🔴 只减 `.content` 的上下 padding 44px —— 顶栏只在「研判总览」出现，
         这一页没有 56px 顶栏；再减会在图下方留一条空带（用户：「距离底部空距太大」）。 */
      ".gp-page{height:calc(100vh - 44px);display:flex;flex-direction:column;gap:14px;min-height:560px}",
      ".gp-ask{margin-bottom:0}",
      ".gp-work{flex:1;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) 340px;" +
        "gap:14px;align-items:stretch}",
      ".gp-work.has-detail{grid-template-columns:minmax(0,1fr) 320px 380px}",
      ".gp-graphcard{display:flex;flex-direction:column;min-height:0}",
      ".gp-graphcard>.card-bd{flex:1;min-height:0;display:flex;flex-direction:column}",
      ".gp-stepscol{display:flex;flex-direction:column;gap:12px;min-height:0;min-width:0;" +
        "overflow-y:auto;padding-right:2px}",
      ".gp-detailcard{display:flex;flex-direction:column;min-height:0}",
      ".gp-detailcard[hidden]{display:none}",
      ".gp-detailcard>.card-bd{flex:1;min-height:0;overflow:auto}",
      ".gp-x{margin-left:auto;line-height:1;padding:2px 9px;font-size:14px}",
      ".gp-canvas{flex:1;height:auto;min-height:220px;border:1px solid var(--rule-soft);" +
        "border-radius:10px;background:var(--surface-2);overflow:hidden;position:relative}",
      /* 画布容器里再放一层：ECharts 只画在 `#gpGraph`，全屏按钮是它的兄弟，
         不会被 `init` 的 `innerHTML=""` 清掉。 */
      ".gp-canvas-inner{position:absolute;inset:0;min-height:0}",
      ".gp-full{position:absolute;top:8px;right:8px;z-index:3;display:inline-flex;" +
        "align-items:center;gap:4px;padding:4px 9px;font-size:12px;line-height:1.4;" +
        "border:1px solid var(--line);border-radius:7px;background:var(--surface-raised);" +
        "color:var(--ink-2);box-shadow:var(--shadow);cursor:pointer}",
      ".gp-full:hover{border-color:var(--accent);color:var(--accent)}",
      ".gp-full[hidden]{display:none}",
      /* 🔴 全屏元素必须自带不透明底：不是 `--surface`（本壳没有这个 token，透明后
         浏览器全屏默认黑底 ⇒ 深色字完全看不清）。取「信纸米黄」，比纯白柔和，
         也压得住图上的深色字。`::backdrop` 同色，避免边缘露出黑底。 */
      ".gp-canvas:fullscreen{width:100vw;height:100vh;border:none;border-radius:0;background:#f7f0dc}",
      ".gp-canvas:fullscreen::backdrop{background:#f7f0dc}",
      /* 每一步两行：第一行「第 N 步 · 状态 · 标记 · 行数/耗时」，第二行是这一步的**目的**。
         目的原来只在详情里，列表上只剩「第 3 步 · 完成 · 12 ms」⇒ 看下来不知道在干什么。 */
      ".gp-step-row{cursor:pointer;display:block;padding:6px 8px;border-radius:7px;" +
        "font-size:12.5px;border-bottom:1px solid var(--rule-soft-2)}",
      ".gp-step-row:last-child{border-bottom:none}",
      ".gp-step-row:hover{background:var(--accent-soft)}",
      ".gp-step-row.on{background:var(--accent-soft);outline:1px solid var(--accent)}",
      ".gp-step-top{display:flex;gap:7px;align-items:baseline;flex-wrap:wrap}",
      ".gp-step-row .n{color:var(--ink-3);flex:0 0 52px}",
      ".gp-step-row .m{margin-left:auto;color:var(--ink-3);font-size:12px}",
      ".gp-step-row .st{font-weight:600}",
      ".gp-step-row .st.ok{color:var(--green)}",
      ".gp-step-row .st.bad{color:var(--red)}",
      ".gp-step-p{color:var(--ink-2);margin-top:2px;padding-left:59px;" +
        "overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
      ".gp-flag{font-size:11px;line-height:1.6;padding:0 5px;border-radius:5px;" +
        "border:1px solid var(--line);color:var(--ink-3)}",
      ".gp-flag.bad{color:var(--red);border-color:var(--red)}",
      ".gp-flag.warn{color:var(--amber);border-color:var(--amber)}",
      ".gp-detail-h{font-size:13px;font-weight:600;margin-bottom:2px}",
      ".gp-kv{font-size:12px;color:var(--ink-3);margin-top:4px;line-height:1.65}",
      ".gp-intent{margin:6px 0 0;padding:6px 9px;border-left:2px solid var(--accent);" +
        "background:var(--accent-soft);border-radius:0 6px 6px 0;font-size:12px;line-height:1.65}",
      ".gp-hints{margin:4px 0 0;padding-left:18px;font-size:12px;color:var(--ink-3);line-height:1.7}",
      ".gp-tablewrap{margin-top:6px;overflow:auto;max-height:220px;border:1px solid var(--rule-soft);" +
        "border-radius:6px}",
      ".gp-table{border-collapse:collapse;font-size:11.5px;width:100%}",
      ".gp-table th,.gp-table td{padding:4px 8px;border-bottom:1px solid var(--rule-soft-2);" +
        "text-align:left;white-space:nowrap;max-width:220px;overflow:hidden;text-overflow:ellipsis}",
      ".gp-table th{position:sticky;top:0;background:var(--surface-2);color:var(--ink-3);font-weight:600}",
      /* 次要栏（串并/资金链/实体归一）默认折叠：屏面先给「步骤 + 研判结论」（负证据明细在后者里）。 */
      ".gp-fold>summary{list-style:none;cursor:pointer}",
      ".gp-fold>summary .more{margin-left:auto;margin-right:2px}",
      ".gp-fold>summary::-webkit-details-marker{display:none}",
      ".gp-fold>summary::after{content:'▸';color:var(--ink-3);margin-left:8px;font-size:11px}",
      ".gp-fold[open]>summary::after{content:'▾'}",
      ".gp-chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}",
      ".gp-merge{border:1px solid var(--rule-soft);border-radius:8px;padding:8px 10px;" +
        "margin-bottom:8px;font-size:12.5px;line-height:1.6}",
      ".gp-merge .acts{display:flex;gap:6px;margin-top:6px;flex-wrap:wrap}",
      /* 🆕 S5 案件相似组：砖的底**必须** ≠ 卡的底（同 token 会静默消失）⇒ surface-2。
         权重/证据用小胶囊，颜色只走 ink-3 + 描边，⛔ 不拿语义色冒充严重度。 */
      ".gp-sim{background:var(--surface-2);border:1px solid var(--rule-soft);" +
        "border-radius:8px;padding:8px 10px;margin-bottom:8px;font-size:12.5px;line-height:1.6}",
      ".gp-sim .h{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}",
      ".gp-sim .h .n{margin-left:auto;color:var(--ink-3);font-size:12px}",
      ".gp-sim .ev{display:flex;gap:6px;flex-wrap:wrap;margin-top:5px}",
      ".gp-sim .ev span{font-size:11px;padding:1px 6px;border-radius:5px;" +
        "border:1px solid var(--line);color:var(--ink-3)}",
      ".gp-sim .ev span b{color:var(--ink-2);font-weight:600}",
      ".gp-sim .mem{margin-top:4px;color:var(--ink-2)}",
      ".gp-sim .mem .c{display:block;padding-left:10px}",
      ".gp-sim .acts{display:flex;gap:6px;margin-top:6px;flex-wrap:wrap}",
      ".gp-sim-meta{color:var(--ink-3);font-size:12px;margin-bottom:6px;line-height:1.7}",
      ".gp-neg-item{cursor:pointer;padding:6px 4px;border-bottom:1px solid var(--rule-soft);" +
        "line-height:1.6}",
      ".gp-neg-item:hover{background:var(--accent-soft)}",
      ".gp-pre{margin:6px 0 0;padding:8px;border-radius:6px;background:var(--surface-2);" +
        "border:1px solid var(--rule-soft);font-size:11.5px;line-height:1.55;overflow:auto;max-height:160px}",
      ".gp-pathbar{font-size:12.5px;color:var(--ink-3);margin-bottom:8px}",
      /* 🆕 S8b 审核/入库：砖底同样走 surface-2（卡的底 = 屏面 ⇒ 不能用同一 token）。
         草稿用虚线描边区分「还没生效」，状态字色只标「已入库/文档缺失」两档。 */
      ".gp-knowrev{border-top:1px solid var(--rule-soft);margin-top:10px;padding-top:10px}",
      ".gp-krow{background:var(--surface-2);border:1px solid var(--rule-soft);" +
        "border-radius:8px;padding:8px 10px;margin-bottom:8px;font-size:12.5px;line-height:1.6}",
      ".gp-krow.draft{border-style:dashed}",
      ".gp-krow .h{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}",
      ".gp-krow .h .n{margin-left:auto;color:var(--ink-3);font-size:12px}",
      ".gp-krow .mem{margin-top:4px;color:var(--ink-2)}",
      ".gp-krow .acts{display:flex;gap:6px;margin-top:6px;flex-wrap:wrap}",
      ".gp-kstatus{font-size:11px;padding:0 5px;border-radius:5px;" +
        "border:1px solid var(--line);color:var(--ink-3)}",
      ".gp-kstatus.active{color:var(--green);border-color:var(--green)}",
      ".gp-kstatus.missing{color:var(--amber);border-color:var(--amber)}",
      ".gp-kfield{display:block;margin-bottom:6px;font-size:12px;color:var(--ink-3)}",
      ".gp-kfield input,.gp-kfield textarea{display:block;width:100%;margin-top:3px;" +
        "padding:5px 7px;border:1px solid var(--line);border-radius:6px;" +
        "background:var(--surface-raised);color:var(--ink);font:inherit;font-size:12.5px}",
    ].join("\n");
    document.head.appendChild(s);
  }

  const GP_STATE_TEXT = {
    queued: "排队", running: "进行中", ok: "完成", empty: "0 行",
    denied: "被拒", failed: "失败", truncated: "截断",
  };
  const GP_CAUSE_TEXT = {
    sql_error: "SQL 报错", empty: "空结果", denied: "策略拦截", timeout: "超时",
    llm_error: "模型调用失败", truncated: "结果被截断",
  };

  async function loadGraphPage(container) {
    ensureGpStyle();
    const gs = {
      mode: "idle",
      graph: null,
      legend: null,
      done: null,
      // 简要概括（模型写）：`runId` 为台账行 id，空 ⇒ 本次没写入台账、不请求。
      runId: "",
      narr: "",
      narrState: "",
      narrErr: "",
      /* 🆕 S8b 参考案例三态：idle / loading / done / degraded / error。
         关闭态整块隐藏（探到 404）⇒ 这里不会出现 disabled 分支。 */
      knowledge: {
        state: "idle", query: "", items: [], degraded: null, err: "",
        /* 🆕 审核/入库（S8a 端点的屏上出口）：列表状态与编辑态。
           `entries` 里**不含 retired**（服务端留着做审计，屏上只列能动的）。 */
        entries: [], listState: "idle", listErr: "", listMsg: "",
        editId: "", busy: false,
      },
      rows: {},
      order: [],
      selected: 0,
      hitSteps: [],
      focus: null,
      pathMode: false,
      pathPicks: [],
      // 提问时选的时间范围（`query_started` 回显的那份）；空 = 不限。
      // 🔴 读回显而⛔ 不回读输入框：框里改了没重跑时，旧图不该按新框变暗。
      timeFrom: "",
      timeTo: "",
      activeLabels: [],
      activeCluster: "",
      activeMerge: "",
      mergeCandidates: [],
      mergeEvaluated: true,
      mergeNote: "",
      mergeDecisions: {},
      mergeBusy: "",
      labelsDefs: [],
      labelsHits: {},
      labelsEvaluated: true,
      labelsNote: "",
      clusters: [],
      clustersTruncated: 0,
      clusterDecisions: {},
      clusterDecOk: true,
      clusterErr: "",
      clusterBusy: "",
      clusterOpen: "",
      negatives: [],
      sig: "",
      seq: 0,
    };

    container.innerHTML =
      '<div class="gp-page">' +
      '<section class="card gp-ask"><div class="card-hd">' +
        "<h3>研判图谱</h3><span class=\"tag\" id=\"gpStateTag\">尚未运行</span></div>" +
        '<div class="card-bd">' +
          '<div class="gp-askrow">' +
          '<div class="gp-askline">' +
            '<textarea id="gpQ" class="gp-q" rows="2" placeholder="用一句话说要研判什么。例：找出与这批号码相关的案件和嫌疑人；' +
              "某账户近三个月的资金去向\"></textarea>" +
            '<div class="gp-askacts">' +
              '<button type="button" class="btn primary sm" id="gpGo">开始研判</button>' +
              '<button type="button" class="btn sm gp-advbtn" id="gpAdvBtn" aria-expanded="false">' +
                '高级选项 <span class="gp-caret">▸</span></button>' +
              '<button type="button" class="btn sm" id="gpStop" hidden>停止</button>' +
            "</div>" +
          "</div>" +
          /* 🔴 参数默认收起（用户 2026-11-29：高级选项放到输入框右侧）：
             这一屏的主形态仍是「一句话 + 开始研判」；面板在**输入行右侧**展开
             （`.gp-askrow` 一行三块：输入框 | 操作列 | 面板），⛔ 不再顶到下方
             把图挤走。窄屏（≤1180）放不下时整块换行 —— 与收起时同一块地方。 */
          '<div class="gp-advpanel" id="gpAdv" hidden>' +
            '<div class="gp-advhead"><strong>高级选项</strong>' +
              "<span>起始实体 / 跳数 / 步数 / 时间范围 —— 留空即不限</span></div>" +
            '<div class="gp-advsec">' +
              '<div class="gp-advlabel">起始实体' +
                '<span class="gp-advhint">可空；每个实体要「类型 + 值」两条</span></div>' +
              '<div id="gpSeeds" class="gp-seeds"></div>' +
              '<button type="button" class="btn sm gp-addseed" id="gpAddSeed">+ 添加起始实体</button>' +
            "</div>" +
            '<div class="gp-advsec gp-advgrid">' +
              '<label class="gp-field"><span>关系层数</span>' +
                '<input id="gpDepth" class="gp-num" type="number" min="1" placeholder="默认">' +
                '<em id="gpDepthHint">关系往外扩展的层数</em></label>' +
              '<label class="gp-field"><span>最多查询次数</span>' +
                '<input id="gpSteps" class="gp-num" type="number" min="1" placeholder="默认">' +
                '<em id="gpStepsHint">模型最多查几次（一次 = 生成 + 查库）</em></label>' +
            "</div>" +
            /* 🔴 时间范围是**提问条件**（用户 2026-11-29：「不应该是询问的时候
               选上时间段嘛，而不是生成了之后去筛选」）：它进提示词约束 SQL，
               ⛔ 不是画完再在图上筛 —— 那种筛法只会变暗，查不出新东西。 */
            '<div class="gp-advsec gp-advgrid">' +
              '<label class="gp-field"><span>起始日期</span>' +
                '<input id="gpTimeFrom" class="gp-num" type="date">' +
                '<em>留空 = 不限；会写进取数条件</em></label>' +
              '<label class="gp-field"><span>截止日期</span>' +
                '<input id="gpTimeTo" class="gp-num" type="date">' +
                '<em>只对有时间的表生效</em></label>' +
            "</div>" +
          "</div>" +
          "</div>" +   /* ← .gp-askrow */
          '<div class="gp-note" id="gpNote"></div>' +
        "</div></section>" +
      '<div class="gp-work" id="gpWork">' +
        '<section class="card gp-graphcard"><div class="card-hd"><h3>实体关系图</h3>' +
          /* 右侧：先计数，后导出按钮（跑完才出现；⛔ 跑之前没有「导出半份包」的入口）。 */
          '<div class="gp-hdright">' +
            '<span class="more" id="gpMore">—</span>' +
            '<span class="gp-hdacts" id="gpHdActs"></span>' +
          "</div></div>" +
          '<div class="card-bd" style="padding:8px 10px">' +
            '<div class="gp-tools">' +
              '<button type="button" class="btn sm" data-gp="reset" title="回到全图视野">复位</button>' +
              '<button type="button" class="btn sm" data-gp="png" title="把当前这张图存成图片">存图</button>' +
              '<span style="width:8px"></span>' +
              '<input id="gpFind" class="gp-find" placeholder="图内查找：名字 / 号码">' +
              '<button type="button" class="btn sm" id="gpFindGo">查找</button>' +
              '<button type="button" class="btn sm" id="gpFindClear">清除亮</button>' +
              /* 低频操作收进「更多」：⛔ 删功能，只是不再一次铺满一排。 */
              '<div class="gp-menuwrap">' +
                '<button type="button" class="btn sm" id="gpMenuBtn" aria-expanded="false" aria-controls="gpMenu">更多 ▾</button>' +
                '<div class="gp-menu" id="gpMenu" hidden>' +
                  '<div class="gp-menu-t">显示</div>' +
                  '<button type="button" class="btn sm" data-gp="zoomIn">放大</button>' +
                  '<button type="button" class="btn sm" data-gp="zoomOut">缩小</button>' +
                  '<button type="button" class="btn sm gp-chip" id="gpAll">画全量</button>' +
                  '<button type="button" class="btn sm gp-chip on" id="gpEdgeNames" title="打开时每条关系线都写关系名；关掉后只在小图（≤12 条边）或选中某步时显示">关系名</button>' +
                  '<button type="button" class="btn sm gp-chip" id="gpIsolated">连孤立点</button>' +
                  '<div class="gp-menu-t">分析</div>' +
                  '<button type="button" class="btn sm gp-chip" id="gpPath">路径模式</button>' +
                "</div>" +
              "</div>" +
            "</div>" +
            '<div class="gp-pathbar" id="gpPathBar" hidden></div>' +
            '<div class="gp-canvas" id="gpCanvas">' +
              '<div id="gpGraph" class="gp-canvas-inner"><div class="empty">图在运行结束时画。</div></div>' +
              '<button type="button" class="gp-full" id="gpFull" hidden title="全屏查看关系图（Esc 退出）">⛶ 全屏</button>' +
            "</div>" +
            '<div class="gp-chips" id="gpChips"></div>' +
          "</div></section>" +
        '<div class="gp-stepscol">' +
          /* 中栏 = 步骤列表 + 运行摘要（含负证据明细）+ 三张折叠卡，**自己滚**（页面上不滚）。
             点一步 ⇒ 右栏弹出一张「步骤详情」卡片（与调度原来的三栏一致）。
             2026-11-29 用户：「查过但没有」单独一张卡没必要 —— 真没数据放进「研判结论」里一起看。 */
          '<section class="card"><div class="card-hd"><h3>推理步骤</h3>' +
            '<span class="more" id="gpStepTag">—</span></div>' +
            '<div class="card-bd" id="gpStepList" style="max-height:42vh;overflow:auto">' +
              '<p class="src-note">运行后逐帧出现；每一步带它的目的与结果。点一步看右侧详情。</p></div></section>' +
          '<section class="card"><div class="card-hd"><h3>研判结论</h3></div>' +
            '<div class="card-bd" id="gpConcl" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">结论在运行结束时给。</p></div></section>' +
          '<details class="card gp-fold"><summary class="card-hd"><h3>本次串并候选</h3>' +
            '<span class="more" id="gpCluTag">—</span></summary>' +
            '<div class="card-bd" id="gpClusters" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">串并簇随每次运行现算（不落库）；判断按簇 id 记住。</p>' +
              "</div></details>" +
          '<details class="card gp-fold"><summary class="card-hd"><h3>资金链</h3>' +
            '<span class="more" id="gpFinTag">—</span></summary>' +
            '<div class="card-bd" id="gpFinance" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">资金关系来自本次运行的边。</p></div></details>' +
          '<details class="card gp-fold"><summary class="card-hd"><h3>实体归一候选</h3>' +
            '<span class="more" id="gpMergeTag">—</span></summary>' +
            '<div class="card-bd" id="gpMerges" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">运行后列出疑似同一实体。</p></div></details>' +
          /* 🆕 S8b 参考案例：只查**已审核入库**的案例知识（草稿/已撤下零召回）。
             功能默认关 ⇒ 先探一次 404，关着就**整块不出现**（⛔ 显示一个空壳）。
             搜索词默认取用户输入；标签由后端拼（⛔ 前端拼查询、⛔ 传 kb_id）。 */
          '<details class="card gp-fold" id="gpKnowCard" hidden>' +
            '<summary class="card-hd"><h3>参考案例</h3>' +
            '<span class="more" id="gpKnowTag">—</span></summary>' +
            '<div class="card-bd" id="gpKnowledge" style="font-size:12.5px;line-height:1.7">' +
              '<div class="gp-tools" style="margin-bottom:6px">' +
                '<input id="gpKnowQ" class="gp-find" style="width:calc(100% - 74px)" ' +
                  'placeholder="手法关键词，如：冒充客服 屏幕共享">' +
                '<button type="button" class="btn sm" id="gpKnowGo">检索</button>' +
              "</div>" +
              '<div id="gpKnowOut"><p class="src-note">只查已审核入库的案例；草稿与已撤下的不出现。' +
                "检索结果只作参考，⛔ 不参与串案判断。</p></div>" +
              /* 🆕 审核/入库：把 S8a 的后端端点接到屏上。确认并案生成的草稿在这里
                 改文字、审核入库、丢弃；已入库的可失效（连带删 KB 文档）。
                 🔴 只有 active 能被检索 —— 草稿不出现不是 bug。 */
              '<div class="gp-knowrev">' +
                '<div class="gp-tools" style="margin-bottom:6px">' +
                  '<span class="src-note" id="gpKnowListTag">案例库：—</span>' +
                  '<button type="button" class="btn sm" id="gpKnowReload">刷新</button>' +
                "</div>" +
                '<div id="gpKnowListMsg"></div>' +
                '<div id="gpKnowList"><p class="src-note">确认串案后这里出现待审核草稿；' +
                  "⛔ 未审核的条目不会被检索到。</p></div>" +
                '<div id="gpKnowEdit" hidden>' +
                  '<label class="gp-kfield">标题<input id="gpKnowTitle" maxlength="200"></label>' +
                  '<label class="gp-kfield">摘要<textarea id="gpKnowSummary" rows="3"></textarea></label>' +
                  '<label class="gp-kfield">处置要点<textarea id="gpKnowPlaybook" rows="4"></textarea></label>' +
                  '<div class="gp-tools">' +
                    '<button type="button" class="btn sm" id="gpKnowSave">保存</button>' +
                    '<button type="button" class="btn sm" id="gpKnowCancel">取消</button>' +
                  "</div>" +
                "</div>" +
              "</div>" +
            "</div></details>" +
        "</div>" +
        /* 右栏详情卡：默认不占位（`hidden`），点步骤才出现 —— 页面高度不变、不出现下滑条。 */
        '<section class="card gp-detailcard" id="gpDetailCard" hidden>' +
          '<div class="card-hd"><h3>步骤详情</h3>' +
            '<button type="button" class="btn sm gp-x" id="gpDetailClose" title="收起详情">×</button></div>' +
          '<div class="card-bd" id="gpStepDetail">' +
            '<p class="src-note">点左边任意一步，这里显示它的详情：意图、拦截原因、SQL 与参数、结果行。</p>' +
            "</div></section>" +
      "</div>" +
      "</div>";

    const q = (s) => container.querySelector(s);
    // 人员档案/命中行点「研判」带过来的问题：只写进输入框，等人点「开始研判」。
    if (FW.pendingGraphQuery) {
      const ta = q("#gpQ");
      if (ta) {
        ta.value = String(FW.pendingGraphQuery);
        if (ta.focus) ta.focus();
      }
      FW.pendingGraphQuery = "";
    }
    const note = (msg, bad) => {
      const el = q("#gpNote");
      if (!el) return;
      el.className = "gp-note" + (bad ? " bad" : "");
      el.textContent = msg || "";
    };

    /* 🆕 S8b 参考案例：DOM 出来后**先探开关**（端点关闭态 404）⇒ 关着整块不出现。 */
    setupKnowledge();

    /* ── 两个预算：超限时把输入框改成上限 ─────────────────────
       2026-11-29 用户：「随意输入超过默认值的，还是按照默认值上限来对吗？
       能不能超过自动改为默认值呢」⇒ 选定「改成上限」。
       服务端本来就把超限值夹到上限（`session.clamp_budget`），但输入框仍留着
       99 ⇒ 框里写的和实际跑的不一样。失焦 / 提交前把值改写成**上限**（或下限 1），
       让框里的数就是这次真正执行的数。
       🔴 不在输入过程中夹：打「50」会先变成 5，用户没法把数打完。
       上限来自 `/pack` 的 `budgets`（`el.max`），⛔ 这里不写死数字。 */
    const BUDGET_LABELS = { gpDepth: "关系层数", gpSteps: "最多查询次数" };
    function clampBudgetField(el, silent) {
      if (!el) return "";
      const raw = String(el.value || "").trim();
      if (raw === "") return "";          // 空 = 用平台默认，⛔ 别替用户填数字
      const n = Number(raw);
      if (!isFinite(n)) { el.value = ""; return ""; }
      const max = Number(el.max || 0);
      const min = Number(el.min || 1) || 1;
      let v = Math.trunc(n);
      if (max && v > max) v = max;
      if (v < min) v = min;
      if (String(v) === raw) return "";
      el.value = String(v);
      if (silent) return v;
      const label = BUDGET_LABELS[el.id] || "这个值";
      note("「" + label + "」超出可填范围（" + min + (max ? "~" + max : " 起") +
        "），已自动改为 " + v + "。");
      return v;
    }
    ["gpDepth", "gpSteps"].forEach((id) => {
      const el = q("#" + id);
      if (!el) return;
      ["blur", "change"].forEach((ev) => {
        el.addEventListener(ev, () => clampBudgetField(el));
      });
    });

    /* ── 起始实体 ────────────────────────────────────────────── */
    /** 起始实体的类型下拉：词表来自本空间生效的领域包（`/entity-graph/legend`）。 */
    function seedTypeOptionsHTML(cur) {
      const want = String(cur || "");
      const nodes = ((gs.legend || {}).nodes) || [];
      const opts = ['<option value="">选择类型…</option>'];
      let seen = false;
      nodes.forEach((n) => {
        const key = String(n.key || "");
        if (!key) return;
        if (key === want) seen = true;
        opts.push('<option value="' + esc(key) + '"' + (key === want ? " selected" : "") +
          ">" + esc(n.label || key) + "（" + esc(key) + "）</option>");
      });
      // 词表里没有的类型（旧种子 / 自定义）也要显示出来 —— ⛔ 静默变成空值。
      // 词表还没到（异步首读）时只说值本身，⛔ 先断言「词表外」（那还不成立）。
      if (want && !seen) {
        const known = !!(gs.legend && (gs.legend.nodes || []).length);
        opts.push('<option value="' + esc(want) + '" selected>' + esc(want) +
          (known ? "（词表外）" : "") + "</option>");
      }
      return opts.join("");
    }
    function seedRowHTML(s) {
      return '<div class="gp-seedrow">' +
        '<select class="gp-input gp-type" data-seed="type" aria-label="起始实体类型">' +
          seedTypeOptionsHTML((s && s.type) || "") + "</select>" +
        '<input class="gp-input" data-seed="id" maxlength="200" ' +
          'placeholder="号码 / 账号 / 姓名" value="' + esc((s && s.id) || "") + '">' +
        '<button type="button" class="btn sm gp-seedrm" data-seed-act="rm" ' +
          'title="删掉这个起始实体">×</button></div>';
    }
    function paintSeeds(first) {
      const box = q("#gpSeeds");
      if (!box) return;
      box.innerHTML = first ? seedRowHTML(first) : "";
      paintSeedTypes();
    }
    function paintSeedTypes() {
      // 词表可能比种子行后到（开屏异步读 `/legend`）⇒ 重填每个下拉，保留当前选中值。
      container.querySelectorAll('#gpSeeds [data-seed="type"]').forEach((el) => {
        const cur = String(el.value || "");
        el.innerHTML = seedTypeOptionsHTML(cur);
      });
    }
    let seedLegendAsked = false;
    function loadSeedLegend() {
      if (gs.legend || seedLegendAsked) return;
      seedLegendAsked = true;
      getJSON("/api/v1/entity-graph/legend").then(function (out) {
        if (!gs.legend && out && Array.isArray(out.nodes)) {
          gs.legend = out;
          paintSeedTypes();
        }
      }).catch(function () { seedLegendAsked = false; });
    }
    function readSeeds() {
      const out = [];
      container.querySelectorAll("#gpSeeds .gp-seedrow").forEach((row) => {
        const t = row.querySelector('[data-seed="type"]');
        const v = row.querySelector('[data-seed="id"]');
        const type = t ? String(t.value || "").trim() : "";
        const id = v ? String(v.value || "").trim() : "";
        if (id) out.push({ type: type, id: id });
      });
      return out;
    }
    paintSeeds({ type: "phone", id: "" });
    loadSeedLegend();   // 类型下拉的可选项来自本空间领域包（⛔ 等第一次跑完才有）
    bindGpFullscreen(container);

    /* 高级选项的开关：按钮在输入框右侧，面板在下方展开（`hidden` 控制）。 */
    function setAdvOpen(open) {
      const panel = q("#gpAdv");
      const btn = q("#gpAdvBtn");
      if (!panel) return;
      panel.hidden = !open;
      if (btn) {
        btn.classList.toggle("on", !!open);
        btn.setAttribute("aria-expanded", open ? "true" : "false");
        const car = btn.querySelector(".gp-caret");
        if (car) car.textContent = open ? "▾" : "▸";
      }
      /* 🔴 面板一开/一关，`.gp-work` 的高度就变了；ECharts 的 canvas 不会自己跟
         容器重排 ⇒ 关闭后仍按「打开时那一截矮高度」画（图看起来还是窄的）。
         必须在布局落定后显式 resize 一次。 */
      requestAnimationFrame(() => { if (gpChart) gpChart.resize(); });
    }
    q("#gpAdvBtn").addEventListener("click", () => {
      const panel = q("#gpAdv");
      setAdvOpen(!!(panel && panel.hidden));
      loadSeedLegend();
    });

    q("#gpAddSeed").addEventListener("click", () => {
      const box = q("#gpSeeds");
      const n = box.querySelectorAll(".gp-seedrow").length;
      if (n >= 5) { note("起始实体最多 5 个 —— 再多会让第一步的 SQL 过宽。", true); return; }
      box.insertAdjacentHTML("beforeend", seedRowHTML({ type: "", id: "" }));
    });
    q("#gpSeeds").addEventListener("click", (e) => {
      const btn = e.target.closest('[data-seed-act="rm"]');
      if (!btn) return;
      const row = btn.closest(".gp-seedrow");
      if (row) row.remove();
    });

    /* ── 画图 ────────────────────────────────────────────────── */
    /** 存图底色：贴图用**页面底色**，⛔ 透明（深色主题下粘进白文档就是一片黑）。
        底色走 token（`--bg` 优先）—— ⛔ 写死色值：行业包里出现裸色值会在暗色下变成亮斑。 */
    function pageBg() {
      try {
        const cs = getComputedStyle(document.documentElement);
        const v = (cs.getPropertyValue("--bg") || "").trim() ||
          (cs.getPropertyValue("--panel") || "").trim();
        if (v) return v;
        const c = getComputedStyle(document.body).backgroundColor;
        if (c && c !== "rgba(0, 0, 0, 0)" && c !== "transparent") return c;
      } catch (e) { /* 取不到 token 就用兜底 */ }
      return "white";
    }
    /* 图上时间高亮 = **这次运行提问时选的范围**（`query_started` 回显）。
       只把区间完全落在窗外的边变暗（共享规格里 opacity 0.08），⛔ 不删点、⛔ 不重查。
       一端没选 ⇒ 用日期可表示的极值补齐，共享规格只认两个有限数。 */
    function timeWindow() {
      const lo = String(gs.timeFrom || "").trim();
      const hi = String(gs.timeTo || "").trim();
      if (!lo && !hi) return null;
      const a = lo ? Date.parse(lo + "T00:00:00") : NaN;
      const b = hi ? Date.parse(hi + "T23:59:59.999") : NaN;
      const minMs = -8640000000000000;
      const maxMs = 8640000000000000;
      const loMs = Number.isFinite(a) ? a : minMs;
      const hiMs = Number.isFinite(b) ? b : maxMs;
      if (loMs > hiMs) return null;
      return { lo: loMs, hi: hiMs };
    }
    function graphSig(g) {
      const nodes = (g && g.nodes) || [];
      const edges = (g && g.edges) || [];
      const custom = (g && g.custom_edges) || [];
      return nodes.length + "|" + edges.length + "|" + custom.length + "|" +
        nodes.map((n) => n.id).join(",") + "|" +
        edges.map((e) => e.source + ">" + e.target).join(",");
    }

    async function draw() {
      const fullBtn = q("#gpFull");
      const hasNodes = !!(gs.graph && (gs.graph.nodes || []).length);
      if (fullBtn && !hasNodes) fullBtn.hidden = true;   // 没画出图就不给全屏入口
      const el = q("#gpGraph");
      if (!el || !gs.graph) return;
      const nodes = gs.graph.nodes || [];
      if (!nodes.length) {
        el.innerHTML = '<div class="empty">这次运行没有产出节点。<br>' +
          "换个问法，或先确认数据源里有可关联的实体。</div>";
        return;
      }
      if (typeof window.echarts === "undefined") {
        el.innerHTML = '<div class="empty">画布库没加载（/static/js/lib/echarts/echarts.min.js）' +
          "—— 是图没画出来，不是没有数据。</div>";
        return;
      }
      if (!gpOptMod) {
        try {
          gpOptMod = await import("/static/investigation-dist/framework/entity-graph-option.js");
        } catch (e) {
          el.innerHTML = '<div class="empty">图谱规格模块加载失败（' + esc(e.message) +
            "）—— 图的形状由它决定，⛔ 这里不另画一套。</div>";
          return;
        }
      }
      const built = gpOptMod.buildGraphOption({
        graph: gs.graph,
        legend: gs.legend,
        selected: gs.selected,
        hitSteps: gs.hitSteps,
        showIsolated: q("#gpIsolated") ? q("#gpIsolated").classList.contains("on") : false,
        renderAll: q("#gpAll") ? q("#gpAll").classList.contains("on") : false,
        // 研判壳默认**每条边都写关系名**（用户看不到线名会以为图没连上）；
        // 关掉才回到共享模块的老口径（小图 / 选中某步才写）。
        showEdgeNames: q("#gpEdgeNames") ? q("#gpEdgeNames").classList.contains("on") : true,
        labelHits: gs.labelsHits,
        activeLabels: gs.activeLabels,
        clusters: gs.clusters,
        activeCluster: gs.activeCluster,
        merges: gs.mergeCandidates,
        activeMerge: gs.activeMerge,
        timeWindow: timeWindow(),
      });
      if (!built || !built.option) {
        el.innerHTML = '<div class="empty">图谱规格没给出 option —— 图没画，不是没数据。</div>';
        return;
      }
      gpData = (built.option.series && built.option.series[0] && built.option.series[0].data) || [];
      const more = q("#gpMore");
      if (more) {
        let text = Number(built.drawnCount || 0) + " 点画在图上" +
          (Number(built.hiddenCount || 0) > 0
            ? "（另有 " + Number(built.hiddenCount) + " 点未画）" : "");
        const titles = [];
        // 图例长文块删掉后，唯一还要说的一句口径落在悬浮提示里。
        const strong = ((gs.legend || {}).edges || []).some((e) => !!e.strength);
        if (strong) titles.push("边宽只在同种关系内可比（跨关系不可比）");
        // 时间范围在**提问时**选；这里只如实报「变暗了多少条」，
        // ⛔ 不重查、不删点，计数也只覆盖已画出的边。
        if (timeWindow() && built.timeStats) {
          text += " · 窗外 " + Number(built.timeStats.outside) + " 条变暗";
          titles.push("时间范围以提问时选的为准（" + (gs.timeFrom || "不限") + " ~ " +
            (gs.timeTo || "不限") + "）；窗外只是变暗、不删点，无时间的边始终显示。"
            + "只统计已画出的边。");
        }
        more.textContent = text;
        more.title = titles.join("；");
      }
      const sig = graphSig(gs.graph);
      const same = sig === gs.sig && !!gpChart;
      gs.sig = sig;
      if (!gpChart) {
        el.innerHTML = "";
        gpChart = window.echarts.init(el, null, { renderer: "canvas" });
        gpChart.on("click", onPick);
        window.addEventListener("resize", gpResize);
      }
      gpChart.setOption(built.option, { notMerge: !same });
      if (unmanageEdgeLabels(gpChart)) {
        const z = Number(gpChart.getOption().series[0].zoom) || 1;
        gpChart.setOption({ series: [{ zoom: z }] });
      }
      requestAnimationFrame(() => { if (gpChart) gpChart.resize(); });
      if (fullBtn) fullBtn.hidden = false;   // 图真画出来了才显示
    }
    function gpResize() { if (gpChart) gpChart.resize(); }

    function redraw() {
      return draw().catch((e) => {
        const el = q("#gpGraph");
        if (el) el.innerHTML = '<div class="empty">画图失败：' + esc(e.message) + "</div>";
      });
    }

    /* ── 图上点击：聚焦 / 选步 / 路径端点 ────────────────────────── */
    function onPick(p) {
      const data = (p && p.data) || {};
      if (data._virtual) return;          // 虚根是脚手架，不是实体
      const isNode = data.id != null && data.source === undefined && data.target === undefined;
      if (isNode) {
        gs.focus = {
          id: String(data.id),
          label: String(data.name || data.id),
          type: String(data._type || ""),
        };
        if (gs.pathMode) {
          const id = String(data.id);
          const picks = gs.pathPicks.filter((x) => x !== id);
          picks.push(id);
          gs.pathPicks = picks.slice(-2);
          applyPath();
          return;
        }
      }
      const prov = data._prov || [];
      const steps = prov.map((x) => Number(x.step_id) || 0).filter((x) => x > 0);
      gs.hitSteps = Array.from(new Set(steps));
      gs.selected = gs.hitSteps.length ? gs.hitSteps[0] : 0;
      paintSteps();
      paintDetail();
      paintFocus();
      redraw();
    }

    function paintFocus() {
      const bar = q("#gpPathBar");
      if (!bar) return;
      const f = gs.focus;
      if (gs.pathMode) {
        const picks = gs.pathPicks.map((id) => {
          const n = ((gs.graph || {}).nodes || []).find((x) => String(x.id) === String(id));
          return n ? (n.label || n.id) : id;
        });
        bar.hidden = false;
        bar.textContent = "路径模式：点图选两个端点（已选 " + picks.length + "/2）" +
          (picks.length ? " —— " + picks.join(" → ") : "") +
          "；再点「路径模式」退出。";
        return;
      }
      if (!f) { bar.hidden = true; bar.textContent = ""; return; }
      // 回填种子要剥一次类型前缀：图上 id 已经归一化过（见文件头 🔴）。
      const prefix = (f.type || "") + ":";
      const raw = f.id.startsWith(prefix) ? f.id.slice(prefix.length) : f.id;
      bar.hidden = false;
      bar.innerHTML = "已选：<b>" + esc(f.label) + "</b> ｜ " +
        '<button type="button" class="btn sm" data-gp="asSeed">以它为起点</button> ' +
        '<button type="button" class="btn sm" data-gp="clearFocus">取消聚焦</button>' +
        (f.type ? "" : ' <span class="gp-note" style="margin:0">（这个点没有实体类型，不能当起点）</span>') +
        '<span hidden id="gpRawId">' + esc(raw) + "</span>" +
        '<span hidden id="gpRawType">' + esc(f.type || "") + "</span>";
    }

    /* ── 步骤栏 ──────────────────────────────────────────────── */
    function negOf(sid) {
      return (gs.negatives || []).find((n) => n && Number(n.step_id) === Number(sid));
    }
    function stateClass(st) {
      if (st === "ok" || st === "truncated") return " ok";
      if (st === "denied" || st === "failed") return " bad";
      return "";
    }
    function paintSteps() {
      const box = q("#gpStepList");
      if (!box) return;
      if (!gs.order.length) {
        box.innerHTML = '<p class="src-note">运行后逐帧出现；每一步带它的目的与结果。</p>';
        return;
      }
      box.innerHTML = gs.order.map((sid) => {
        const r = gs.rows[sid] || {};
        const on = gs.hitSteps.indexOf(Number(sid)) >= 0 || Number(gs.selected) === Number(sid);
        const st = GP_STATE_TEXT[r.state] || r.state || "—";
        const flags = [];
        if (negOf(sid)) flags.push('<span class="gp-flag warn" title="带意图但查回 0 行">已查无</span>');
        if (r.state === "denied") flags.push('<span class="gp-flag bad">被拦</span>');
        if (r.state === "failed") flags.push('<span class="gp-flag bad">失败</span>');
        if (r.state === "truncated") flags.push('<span class="gp-flag warn">截断</span>');
        const meta = [];
        if (r.state !== "denied" && r.row_count !== undefined) {
          meta.push(Number(r.row_count || 0) + " 行");
        }
        if (r.elapsed_ms !== undefined) meta.push(Number(r.elapsed_ms || 0) + " ms");
        const purpose = String(r.purpose || "").trim();
        return '<div class="gp-step-row' + (on ? " on" : "") + '" data-step="' + Number(sid) + '">' +
          '<div class="gp-step-top"><span class="n">第 ' + Number(sid) + " 步</span>" +
            '<span class="st' + stateClass(r.state) + '">' + esc(st) + "</span>" +
            flags.join("") +
            (meta.length ? '<span class="m">' + esc(meta.join(" · ")) + "</span>" : "") +
          "</div>" +
          (purpose ? '<div class="gp-step-p" title="' + esc(purpose) + '">' +
            esc(purpose) + "</div>" : "") +
          "</div>";
      }).join("");
      const tag = q("#gpStepTag");
      if (tag) {
        const used = gs.order.length;
        const dropped = Number(((gs.done || {}).stats || {}).steps_dropped || 0);
        tag.textContent = used + " 步" + (dropped ? " +" + dropped + " 步未跑" : "");
      }
    }
    /* 结果行最多只带前 20 行（后端 `_MAX_DRAWER_ROWS`）—— 表头按 `columns`，
       没给 columns 时退回第一行的键；行数超出要**写明只显示了前几行**。 */
    function resultTable(r) {
      const rows = Array.isArray(r.rows) ? r.rows : [];
      if (!rows.length) return "";
      const cols = (Array.isArray(r.columns) && r.columns.length)
        ? r.columns.slice() : Object.keys(rows[0] || {});
      if (!cols.length) return "";
      const head = "<tr>" + cols.map((c) => "<th>" + esc(c) + "</th>").join("") + "</tr>";
      const body = rows.slice(0, 20).map((row) =>
        "<tr>" + cols.map((c) => {
          const v = row[c];
          return "<td>" + esc(v === undefined || v === null ? "" : v) + "</td>";
        }).join("") + "</tr>").join("");
      const total = Number(r.row_count || rows.length);
      const more = total > rows.length
        ? '<p class="gp-kv">只显示前 ' + rows.length + " 行（这一步共 " + total + " 行）。</p>" : "";
      return '<div class="gp-tablewrap"><table class="gp-table"><thead>' + head +
        "</thead><tbody>" + body + "</tbody></table></div>" + more;
    }
    function noRowsText(r) {
      if (r.state === "denied") return "被拒绝，没有执行，所以没有结果行。";
      if (r.state === "failed") return "执行失败，没有结果行。";
      if (r.state === "queued" || r.state === "running") return "这一步还没跑完。";
      if (r.state === "empty") return "查询成功但返回 0 行 —— 这是「没有数据」，不是失败。";
      if (r.state === "ok" || r.state === "truncated") return "（这一步没有结果行）";
      return "";
    }
    function paintDetail() {
      const box = q("#gpStepDetail");
      if (!box) return;
      const r = gs.rows[gs.selected];
      if (!r) {
        box.innerHTML = '<p class="src-note">点一步看详情：意图、拦截原因、SQL 与参数、结果行。</p>';
        return;
      }
      const st = GP_STATE_TEXT[r.state] || r.state || "—";
      const neg = negOf(r.step_id);
      const parts = [];
      parts.push('<div class="gp-detail-h">第 ' + Number(r.step_id) + " 步 · " + esc(st) + "</div>");
      const meta = [];
      if (r.state !== "denied" && r.row_count !== undefined) meta.push(Number(r.row_count || 0) + " 行");
      if (r.elapsed_ms !== undefined) meta.push("耗时 " + Number(r.elapsed_ms || 0) + " ms");
      if (r.llm_ms) meta.push("模型 " + Number(r.llm_ms) + " ms");
      if (r.advances_depth === true) meta.push("推进一跳");
      if (r.advances_depth === false) meta.push("回连（不推进）");
      if (meta.length) parts.push('<div class="gp-kv">' + esc(meta.join(" · ")) + "</div>");
      if (r.purpose) parts.push("<p>" + esc(r.purpose) + "</p>");
      if (neg && neg.intent) {
        parts.push('<p class="gp-intent"><b>意图：</b>' + esc(neg.intent) +
          " —— 这一步查回了 0 行（「查过没有」≠「没查」）。</p>");
      }
      if (r.verdict && (r.verdict.message || r.verdict.code)) {
        parts.push('<p class="gp-note bad">被拦' +
          (r.verdict.gate ? "（闸门：" + esc(r.verdict.gate) + "）" : "") + "：" +
          esc(r.verdict.message || r.verdict.code) + "</p>");
      }
      if (r.hints && r.hints.length) {
        parts.push('<ul class="gp-hints">' +
          r.hints.map((h) => "<li>" + esc(h) + "</li>").join("") + "</ul>");
      }
      if (r.cause) {
        parts.push('<p class="gp-note bad">失败归因：' + esc(GP_CAUSE_TEXT[r.cause] || r.cause) +
          (r.cause_detail ? " —— " + esc(r.cause_detail) : "") + "</p>");
      }
      if (r.truncated) parts.push('<p class="gp-note">结果被截断，只返回了前一部分行。</p>');
      if (Number(r.trimmed_count || 0)) {
        parts.push('<p class="gp-note">另有 ' + Number(r.trimmed_count) +
          " 列被列级权限裁掉（列名本身不下发）。</p>");
      }
      const nr = noRowsText(r);
      if (nr) parts.push('<p class="gp-kv">' + esc(nr) + "</p>");
      if (r.sql) parts.push('<pre class="gp-pre">' + esc(r.sql) + "</pre>");
      const params = r.params && Object.keys(r.params).length
        ? JSON.stringify(r.params, null, 2) : "";
      if (params) {
        parts.push('<p class="gp-kv">参数：</p><pre class="gp-pre">' + esc(params) + "</pre>");
      }
      parts.push(resultTable(r));
      box.innerHTML = parts.join("");
    }

    /* 详情卡：点步骤才出现（与调度原来的三栏一致）。卡是**右栏新增一列**，
       关掉就收回 ⇒ 图谱页按视口定高，不产生页面下滑条。 */
    function gpFit() { if (gpChart) gpChart.resize(); }
    function hideDetail() {
      const card = q("#gpDetailCard");
      if (card) card.hidden = true;
      const work = q("#gpWork");
      if (work) work.classList.remove("has-detail");
    }
    function openDetail(sid) {
      gs.selected = sid;
      gs.hitSteps = [sid];
      const card = q("#gpDetailCard");
      if (card) card.hidden = false;
      const work = q("#gpWork");
      if (work) work.classList.add("has-detail");
      paintSteps();
      paintDetail();
      redraw();
      requestAnimationFrame(gpFit);
    }
    function closeDetail() {
      hideDetail();
      gs.selected = 0;
      gs.hitSteps = [];
      paintSteps();
      paintDetail();
      redraw();
      requestAnimationFrame(gpFit);
    }

    /* ── 结论 / 负证据 ───────────────────────────────────────── */
    /* 导出按钮挂「实体关系图」卡头右侧（用户 2026-11-29：「运行完了之后…放在这边…
       研判结论里面就不要出现了」）。🔴 只有 `done` 才画 —— 跑之前没有半份包可导。
       `data-sig` 防重画：概括后到时 `paintConcl` 会再调一次，若此时正在导出，
       重画会把禁用态与「导出中」提示一起抹掉（静默回到可点状态）。 */
    function paintHdActs() {
      const box = q("#gpHdActs");
      if (!box) return;
      const d = gs.done;
      if (!d) {
        box.innerHTML = "";
        box.removeAttribute("data-sig");
        return;
      }
      const brief = d.brief && String(d.brief).trim();
      const sig = brief ? "b" : "n";
      if (box.getAttribute("data-sig") === sig && box.innerHTML) return;
      box.setAttribute("data-sig", sig);
      box.innerHTML = (brief
        ? '<button type="button" class="btn sm" data-gp="brief"' +
          ' title="下载这次运行的取证摘要（Markdown）">下载取证摘要（.md）</button>'
        : '<span class="gp-note" title="这次运行的 brief 为空">无取证摘要</span>') +
        '<button type="button" class="btn sm" data-gp="zip"' +
        ' title="把这次运行的证据打成一个 zip">导出证据包（zip）</button>' +
        '<span class="gp-out-note" id="gpOutNote"></span>';
    }
    function paintConcl() {
      paintHdActs();
      const box = q("#gpConcl");
      if (!box) return;
      const d = gs.done;
      if (!d) { box.innerHTML = '<p class="src-note">结论在运行结束时给。</p>'; return; }
      const term = d.termination || {};
      const stats = d.stats || {};
      const parts = [];

      /* 简要概括（模型写，100~150 字）：先读一段人话，再看下面逐条明细。
         三态分开说 —— 生成中 / 失败 / 不可用，⛔ 失败时静默退回「像没这个功能」。 */
      if (gs.narrState === "loading") {
        parts.push('<p class="gp-narr gp-narr-wait">正在生成简要概括…</p>');
      } else if (gs.narr) {
        parts.push('<p class="gp-narr">' + esc(gs.narr) + "</p>");
      } else if (gs.narrState === "failed") {
        parts.push('<p class="gp-note">简要概括没有生成（' +
          esc(gs.narrErr || "模型调用失败") + "），下面的数字与步骤不受影响。</p>");
      } else if (gs.narrState === "unavailable") {
        parts.push('<p class="gp-note">简要概括不可用（本次运行没有写入运行台账）。</p>');
      }

      /* 先给一句人话总结（用户要求「除了附件外先总结一下」）：
         跑了几步、图上拿到多少、用时多久，然后把「查过但没有 / 被拦 / 失败 / 截断」摊开。
         ⛔ 不要只堆 stats 字段 —— 那些数字不带解释，读的人不知道意味着什么。 */
      const counts = { empty: 0, denied: 0, failed: 0, truncated: 0 };
      gs.order.forEach((sid) => {
        const st = (gs.rows[sid] || {}).state;
        if (counts[st] !== undefined) counts[st] += 1;
      });
      const negs = (gs.negatives || []).length;
      const used = gs.order.length || Number(stats.steps_used || 0);
      const custom = Number(stats.custom_edges || 0);
      parts.push("<p><b>共 " + used + " 步</b>，图上得到 <b>" + Number(stats.nodes || 0) +
        "</b> 个实体、<b>" + Number(stats.edges || 0) + "</b> 条关系" +
        (custom ? "（其中 " + custom + " 条是模型自选的）" : "") +
        "，用时 " + esc(fmtRunMs(stats.elapsed_ms)) + "。</p>");
      const aside = [];
      if (negs) aside.push(negs + " 步查过但没有数据");
      if (counts.denied) aside.push(counts.denied + " 步被策略拦截");
      if (counts.failed) aside.push(counts.failed + " 步失败");
      if (counts.truncated) aside.push(counts.truncated + " 步结果被截断");
      if (aside.length) parts.push('<p class="gp-kv">其中：' + esc(aside.join(" · ")) + "。</p>");
      /* 负证据明细就放在这里（用户：「如果真没有，在『这次运行』不也可以展示吗」）：
         这不再是单独一张卡，但「查了、没有」这件事仍然逐条可见、可点开详情。 */
      if (negs) {
        parts.push('<p class="gp-kv">查过但没有数据的步骤（这些步骤<b>查了</b>、但确实<b>没有数据</b> ——' +
          "「查过没有」不等于「没查」。点一条打开那一步的详情）：</p>");
        parts.push((gs.negatives || []).map((n) => {
          const sid = Number(n.step_id || 0);
          const label = (sid ? "#" + sid + " " : "") +
            esc(n.intent || n.purpose || n.question || "（没写意图）") +
            (n.row_count !== undefined ? ' <span class="gp-note" style="margin:0">（' +
              Number(n.row_count) + " 行）</span>" : "");
          return sid
            ? '<div class="gp-neg-item" data-negstep="' + sid +
              '" title="打开第 ' + sid + ' 步的详情">· ' + label + "</div>"
            : "<p>· " + label + "</p>";
        }).join(""));
      }
      parts.push("<p><b>终止：</b>" + esc(term.message || term.reason || "—") + "</p>");
      if (Number(stats.unresolved || 0)) {
        parts.push('<p class="gp-note">还有 ' + Number(stats.unresolved) +
          " 条边两端没同时出现（悬挂），⛔ 它们不在图上。</p>");
      }
      if (d.summary) parts.push('<p class="gp-kv"><b>模型结论：</b>' + esc(d.summary) + "</p>");
      if (stats.prompt_version) {
        parts.push('<p class="gp-kv">提示词版本：' + esc(stats.prompt_version) + "</p>");
      }
      /* ⛔ 附件按钮不在这里 —— 已搬到图卡头 `#gpHdActs`（`paintHdActs`），
         结论栏只留文字：跑完一眼就能在图上找到导出入口，不用滚到下面找。 */
      box.innerHTML = parts.join("");
    }
    /* ── 图例 / 标签 / 串并 芯片 ─────────────────────────────── */
    function paintChips() {
      const box = q("#gpChips");
      if (!box) return;
      const chips = [];
      if (gs.labelsEvaluated === false) {
        chips.push('<span class="gp-note" style="margin:0">标签：' +
          esc(gs.labelsNote || "本次未判") + "</span>");
      } else {
        const counts = {};
        Object.keys(gs.labelsHits).forEach((nid) => {
          (gs.labelsHits[nid] || []).forEach((h) => {
            counts[h.key] = (counts[h.key] || 0) + 1;
          });
        });
        (gs.labelsDefs || []).forEach((d2) => {
          const on = gs.activeLabels.indexOf(d2.key) >= 0;
          chips.push('<button type="button" class="btn sm gp-chip' + (on ? " on" : "") +
            '" data-label="' + esc(d2.key) + '">' + esc(d2.label || d2.key) +
            " · " + (counts[d2.key] || 0) + "</button>");
        });
      }
      if (gs.clusters.length) {
        const tru = Number(gs.clustersTruncated || 0);
        gs.clusters.forEach((c) => {
          const on = gs.activeCluster === c.id;
          chips.push('<button type="button" class="btn sm gp-chip' + (on ? " on" : "") +
            '" data-cluster="' + esc(c.id) + '">簇 ' + esc(c.label || c.id) +
            " · " + Number((c.cases || []).length) + " 起</button>");
        });
        if (tru) {
          chips.push('<span class="gp-note" style="margin:0">另有 ' + tru +
            " 个簇没画（上限）</span>");
        }
      }
      box.innerHTML = chips.join("");
    }
    /* 图例长文块已删（2026-11-29 用户：「为啥下方又这么一大段乱七八糟的…是不是可以删掉」）：
       它列的是**领域包全量**实体/关系（多数没出现在本次图里），既占高度又不回答「这张图里有什么」。
       只留图宽口径那句，作为 `#gpMore` 的 `title`（见 draw）。 */

    /* ── 实体归一 ────────────────────────────────────────────── */
    function nodeLabel(id) {
      const n = ((gs.graph || {}).nodes || []).find((x) => String(x.id) === String(id));
      if (n) return n.label || n.id;
      const t = ((gs.legend || {}).nodes || []).find((x) => String(id).startsWith(x.key + ":"));
      return id;
    }
    async function loadMergeDecisions() {
      const ids = gs.mergeCandidates.map((m) => m.id).filter(Boolean);
      if (!ids.length) { gs.mergeDecisions = {}; return; }
      try {
        const r = await fetch("/api/v1/entity-graph/merges?candidate_ids=" +
          encodeURIComponent(ids.join(",")), { credentials: "same-origin" });
        if (!r.ok) return;
        const j = await r.json();
        const out = {};
        Object.keys(j.items || {}).forEach((cid) => { out[cid] = j.items[cid].decision; });
        gs.mergeDecisions = out;
      } catch (e) { /* 读失败：面板仍可操作，写的时候会报错 */ }
      paintMerges();
    }
    function paintMerges() {
      const box = q("#gpMerges");
      if (!box) return;
      const tag = q("#gpMergeTag");
      if (!gs.mergeEvaluated) {
        if (tag) tag.textContent = "未判";
        box.innerHTML = '<p class="src-note">本次没有判实体归一：' +
          esc(gs.mergeNote || "执行器未跑或被闸门拒") +
          " —— 这是「没判」，不是「没有疑似同一实体」。</p>";
        return;
      }
      if (!gs.mergeCandidates.length) {
        if (tag) tag.textContent = "0 个";
        box.innerHTML = '<p class="src-note">这次没有疑似同一实体的候选。</p>';
        return;
      }
      if (tag) tag.textContent = gs.mergeCandidates.length + " 个";
      box.innerHTML = gs.mergeCandidates.map((m) => {
        const decided = gs.mergeDecisions[m.id] || "";
        const pair = (m.node_ids || []).map((id) => esc(nodeLabel(id))).join(" ⇄ ");
        const on = gs.activeMerge === m.id;
        return '<div class="gp-merge">' +
          "<div>" + pair + "</div>" +
          '<div class="gp-note" style="margin:2px 0 0">规则 ' + esc(m.rule || "—") +
            (m.reason ? " · " + esc(m.reason) : "") +
            (m.score !== undefined ? " · 相似度 " + esc(String(m.score)) : "") +
            (decided === "confirmed" ? " · 已确认同一实体"
              : decided === "rejected" ? " · 已驳回" : "") + "</div>" +
          '<div class="acts">' +
            '<button type="button" class="btn sm" data-merge="confirm" data-mid="' + esc(m.id) +
              '"' + (gs.mergeBusy === m.id ? " disabled" : "") + ">确认同一实体</button>" +
            '<button type="button" class="btn sm" data-merge="reject" data-mid="' + esc(m.id) +
              '"' + (gs.mergeBusy === m.id ? " disabled" : "") + ">驳回</button>" +
            '<button type="button" class="btn sm" data-merge="focus" data-mid="' + esc(m.id) + '">' +
              (on ? "取消描边" : "在图上描边") + "</button>" +
            (decided ? '<button type="button" class="btn sm" data-merge="undo" data-mid="' +
              esc(m.id) + '">撤销判断</button>' : "") +
          "</div></div>";
      }).join("");
    }
    async function decideMerge(id, decision) {
      if (gs.mergeBusy) return;
      const m = gs.mergeCandidates.find((x) => x.id === id);
      if (!m) return;
      gs.mergeBusy = id;
      paintMerges();
      try {
        const r = await fetch("/api/v1/entity-graph/merges", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            candidate_id: m.id, rule: m.rule, node_ids: m.node_ids,
            decision: decision, note: "",
          }),
        });
        let detail = "";
        try {
          const j = await r.json();
          detail = j.detail || "";
        } catch (e) { /* 非 JSON */ }
        if (!r.ok) { note("保存判断失败：" + (detail || ("HTTP " + r.status)), true); return; }
        gs.mergeDecisions[m.id] = decision;
        note("已记录：" + (decision === "confirmed" ? "确认同一实体" : "驳回") + "。");
      } catch (e) {
        note("保存判断失败：" + ((e && e.message) || e), true);
      } finally {
        gs.mergeBusy = "";
        paintMerges();
      }
    }
    async function undoMerge(id) {
      if (gs.mergeBusy) return;
      gs.mergeBusy = id;
      paintMerges();
      try {
        const r = await fetch("/api/v1/entity-graph/merges/" + encodeURIComponent(id), {
          method: "DELETE", credentials: "same-origin",
        });
        if (!r.ok && r.status !== 404) {
          note("撤销判断失败（HTTP " + r.status + "）", true);
          return;
        }
        delete gs.mergeDecisions[id];
      } catch (e) {
        note("撤销判断失败：" + ((e && e.message) || e), true);
      } finally {
        gs.mergeBusy = "";
        paintMerges();
      }
    }

    /* ── 本次串并候选（簇随运行现算，判断落库） ───────────────── */
    const CLU_TEXT = { confirmed: "已确认串案", excluded: "已排除" };
    /** 按簇 id 找成员案件 id：实体簇取 `cases`（`case:100` ⇒ `"100"`）。
     *  找不到 ⇒ `undefined`（POST 时**不**带 members，服务端保留旧值）。 */
    function clusterMembers(cid) {
      const c = (gs.clusters || []).find((x) => x.id === cid);
      if (c) {
        return (c.cases || []).map((x) => String(x).replace(/^[A-Za-z_]+:/, ""))
          .filter(Boolean);
      }
      return undefined;
    }
    async function loadClusterDecisions() {
      const ids = Array.from(new Set(
        (gs.clusters || []).map((c) => c.id).filter(Boolean)));
      gs.clusterDecOk = true;
      gs.clusterErr = "";
      if (!ids.length) {
        gs.clusterDecisions = {};
        paintClusterBlocks();
        return;
      }
      try {
        const r = await fetch("/api/v1/investigation/clusters/decisions?cluster_ids=" +
          encodeURIComponent(ids.join(",")), { credentials: "same-origin" });
        if (!r.ok) throw new Error("HTTP " + r.status);
        const j = await r.json();
        const m = {};
        (j.items || []).forEach((it) => { m[it.cluster_id] = it; });
        gs.clusterDecisions = m;
      } catch (e) {
        // 🔴 读不到不许把每个簇画成「待确认」—— 那是把未知说成未判。
        gs.clusterDecisions = {};
        gs.clusterDecOk = false;
        gs.clusterErr = "读取处置记录失败（" + ((e && e.message) || e) +
          "）—— ⛔ 不把未知画成「待确认」。";
      }
      paintClusterBlocks();
    }
    function paintClusters() {
      const box = q("#gpClusters");
      if (!box) return;
      const tag = q("#gpCluTag");
      if (!gs.done) {
        if (tag) tag.textContent = "—";
        box.innerHTML = '<p class="src-note">跑一次之后，这里列出这次现算的簇。</p>';
        return;
      }
      if (tag) tag.textContent = gs.clusters.length ? gs.clusters.length + " 组" : "0 组";
      if (!gs.clusters.length) {
        box.innerHTML = '<p class="src-note">这次没有跨案共享的实体组 —— ' +
          "只报「≥2 起案件共用同一身份实体」的组。</p>";
        return;
      }
      const head = gs.clusterErr ? '<p class="gp-note bad">' + esc(gs.clusterErr) + "</p>" : "";
      const list = gs.clusters.map((c) => {
        const it = gs.clusterDecisions[c.id];
        const dec = it ? it.decision : "";
        const open = gs.clusterOpen === c.id;
        const dis = gs.clusterBusy === c.id ? " disabled" : "";
        const bridges = (c.bridges || []).map((b) =>
          esc(b.type || "实体") + " " + Number((b.cases || []).length) + " 起").join(" · ");
        const members = open
          ? (c.nodes || []).map((id) => "<div>· " + esc(nodeLabel(id)) + "</div>").join("") +
            ((c.cases || []).length
              ? '<div class="gp-note" style="margin:2px 0 0">案件：' +
                (c.cases || []).map((x) => esc(String(x).replace(/^[A-Za-z_]+:/, ""))).join(" / ") +
                "</div>"
              : '<div class="gp-note" style="margin:2px 0 0">成员只到「实体 + 所属案件」' +
                "—— 行样本不落库，这里不显示具体时间 / 地点。</div>")
          : "";
        return '<div class="gp-merge">' +
          "<div><b>" + esc(c.label || c.id) + "</b> · " + Number(c.size || 0) + " 个实体 · " +
            Number((c.cases || []).length) + " 起" +
            ((c.bridges || []).length ? " · " + (c.bridges || []).length + " 座桥" : "") + "</div>" +
          (bridges ? '<div class="gp-note" style="margin:2px 0 0">' + bridges + "</div>" : "") +
          (!gs.clusterDecOk
            ? '<div class="gp-note bad" style="margin:2px 0 0">处置读取失败</div>'
            : (dec ? '<div class="gp-note" style="margin:2px 0 0">' +
              esc(CLU_TEXT[dec] || dec) + "</div>" : "")) +
          '<div class="acts">' +
            '<button type="button" class="btn sm" data-cact="confirmed" data-cid="' +
              esc(c.id) + '"' + dis + ">确认串案</button>" +
            '<button type="button" class="btn sm" data-cact="excluded" data-cid="' +
              esc(c.id) + '"' + dis + ">排除</button>" +
            (dec ? '<button type="button" class="btn sm" data-cact="clear" data-cid="' +
              esc(c.id) + '"' + dis + ">转待核</button>" : "") +
            '<button type="button" class="btn sm" data-cact="more" data-cid="' +
              esc(c.id) + '">' + (open ? "收起成员" : "成员明细") + "</button>" +
          "</div>" + members + "</div>";
      }).join("");
      const trunc = gs.clustersTruncated
        ? '<p class="gp-note">另有 ' + gs.clustersTruncated + " 组未下发（单次上限）。</p>" : "";
      box.innerHTML = head + list + trunc;
    }

    /* ── 🆕 S8b 参考案例（案例知识检索）─────────────────────────
       三态分开画：`degraded`（没查成）≠ `done` 且 0 条（查了，没有）。
       ⛔ 关闭态不出现块（服务端 404 ⇒ `hidden`），不是「0 条」。
       🔴 请求体只有关键词：`kb_id` 由服务端固定（传了也不认）。 */
    const KB_SRC = {
      cluster: "已确认串案", case: "已破案件", doc: "判决书", manual: "人工撰写",
    };
    const KB_DIM = {
      script: "话术", channel: "渠道", tool: "工具", pressure: "施压",
      escape: "脱身", target: "目标", rhythm: "节奏",
    };
    async function setupKnowledge() {
      const card = q("#gpKnowCard");
      if (!card) return;
      const probe = await fetchSafe("/api/v1/entity-graph/knowledge/entries?limit=1");
      if (!probe.ok) {
        if (/HTTP\s*404/.test(String(probe.error || ""))) {
          card.hidden = true;   // 🔴 关闭态：整块不出现（⛔ 画成空壳 / 0 条）
          return;
        }
        card.hidden = false;
        gs.knowledge.state = "error";
        gs.knowledge.err = probe.error || "HTTP 错误";
        paintKnowledge();
        return;
      }
      card.hidden = false;
      const go = q("#gpKnowGo");
      const inp = q("#gpKnowQ");
      const run = () => searchKnowledge((inp && inp.value) || "");
      if (go) go.addEventListener("click", run);
      if (inp) inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { e.preventDefault(); run(); }
      });
      wireKnowledgeReview();
      loadKnowledgeEntries();
      paintKnowledge();
    }
    async function searchKnowledge(text) {
      const k = gs.knowledge;
      k.query = String(text || "").trim();
      if (!k.query) { k.state = "idle"; k.err = ""; paintKnowledge(); return; }
      k.state = "loading"; k.err = ""; k.degraded = null;
      paintKnowledge();
      /* 🔴 只发关键词；`kb_id` 不在请求体里 —— scope 由服务端固定。 */
      const r = await postSafe("/api/v1/entity-graph/knowledge/search",
        { query: k.query, top_k: 5 });
      if (gs.knowledge !== k) return;   // 页面已重建（离开/重进）
      if (!r.ok) {
        if (r.status === 404) {
          const card = q("#gpKnowCard");
          if (card) card.hidden = true;
          return;
        }
        k.state = "error";
        k.err = r.error || ("HTTP " + r.status);
        paintKnowledge();
        return;
      }
      const d = r.data || {};
      if (d.ok === false) {
        k.state = "degraded";
        k.degraded = d.degraded || {};
        k.items = [];
      } else {
        k.state = "done";
        k.degraded = null;
        k.items = Array.isArray(d.items) ? d.items : [];
      }
      paintKnowledge();
    }
    function paintKnowledge() {
      const out = q("#gpKnowOut");
      if (!out) return;
      const k = gs.knowledge || {};
      const tag = q("#gpKnowTag");
      const setTag = (t) => { if (tag) tag.textContent = t; };
      if (k.state === "loading") {
        setTag("检索中");
        out.innerHTML = '<p class="gp-note">检索中…</p>';
        return;
      }
      if (k.state === "error") {
        setTag("检索失败");
        out.innerHTML = '<p class="gp-note bad">' + esc(k.err || "检索失败") + "</p>" +
          '<p class="src-note">这是<b>没查成</b>，不是「没有参考案例」。</p>';
        return;
      }
      if (k.state === "degraded") {
        const dg = k.degraded || {};
        setTag("不可用");
        out.innerHTML = '<p class="gp-note warn">' +
          esc(dg.message || dg.reason || "检索不可用") + "</p>" +
          '<p class="src-note">原因码：' + esc(dg.reason || "—") + "</p>";
        return;
      }
      if (k.state !== "done") {
        setTag("—");
        out.innerHTML = '<p class="src-note">只查已审核入库的案例；草稿与已撤下的不出现。' +
          "检索结果只作参考，⛔ 不参与串案判断。</p>";
        return;
      }
      setTag(k.items.length ? k.items.length + " 条" : "0 条");
      if (!k.items.length) {
        out.innerHTML = '<p class="src-note">没有匹配的已入库案例 —— ' +
          "0 条是一个结果，不是失败。</p>";
        return;
      }
      out.innerHTML = k.items.map((it) => {
        const tags = Object.keys(it.tags || {}).map((x) =>
          "<span>" + esc(KB_DIM[x] || x) + " <b>" + esc(it.tags[x]) + "</b></span>").join("");
        return '<div class="gp-sim"><div class="h"><b>' +
          esc(it.title || "（无标题）") + "</b>" +
          '<span class="n">' + Number(it.score || 0).toFixed(2) + "</span></div>" +
          '<div class="mem">' + esc(KB_SRC[it.source_kind] || it.source_kind || "来源") +
            " · " + Number(it.source_case_count || 0) + " 起</div>" +
          '<div class="mem">' + esc(it.snippet || "") + "</div>" +
          (tags ? '<div class="ev">' + tags + "</div>" : "") +
          "</div>";
      }).join("");
    }

    /* ── 🆕 S8b 审核/入库（把 S8a 端点接到屏上）─────────────────────
       🔴 列表只列 draft / active：服务端保留 retired 做审计，但屏上**不该**再出现
       已失效条目（⛔ 当成还能操作的条目）。
       🔴 「丢弃草稿」**不能用 `delSafe`** —— 它把 404 当成功，条目不存在时也会
       显示「已丢弃」；这里必须走严格 DELETE。 */
    async function deleteKnowledgeEntry(url) {
      try {
        const r = await fetch(url, { method: "DELETE", credentials: "same-origin" });
        let d = null;
        try { d = await r.json(); } catch (_e) { d = null; }
        if (!r.ok) {
          const raw = d && d.detail;
          return { ok: false, status: r.status,
            error: typeof raw === "string" && raw ? raw : "HTTP " + r.status };
        }
        return { ok: true, status: r.status, data: d };
      } catch (e) {
        return { ok: false, status: 0, error: (e && e.message) || "网络错误" };
      }
    }
    async function loadKnowledgeEntries() {
      const k = gs.knowledge;
      if (!k) return;
      k.listState = "loading"; k.listErr = ""; k.listMsg = "";
      paintKnowledgeReviews();
      const r = await fetchSafe("/api/v1/entity-graph/knowledge/entries?limit=100");
      if (gs.knowledge !== k) return;   // 页面已重建
      if (!r.ok) {
        if (/HTTP\s*404/.test(String(r.error || ""))) {
          const card = q("#gpKnowCard");
          if (card) card.hidden = true;   // 关闭态：整块消失，⛔ 画成 0 条
          return;
        }
        k.listState = "error";
        k.listErr = r.error || "读取案例库失败";
        paintKnowledgeReviews();
        return;
      }
      const items = (r.data && Array.isArray(r.data.items)) ? r.data.items : [];
      /* 🔴 失效条目服务端还留着（审计），但屏上不列 —— 它们已经不能操作。 */
      k.entries = items.filter((x) => x && x.status !== "retired");
      k.listState = "done";
      paintKnowledgeReviews();
    }
    function paintKnowledgeReviews() {
      const box = q("#gpKnowList");
      if (!box) return;
      const k = gs.knowledge || {};
      const tag = q("#gpKnowListTag");
      const msg = q("#gpKnowListMsg");
      const list = Array.isArray(k.entries) ? k.entries : [];
      const drafts = list.filter((x) => x.status === "draft");
      const actives = list.filter((x) => x.status === "active");
      if (tag) tag.textContent = "案例库：待审核 " + drafts.length + " · 已入库 " + actives.length;
      if (msg) {
        msg.innerHTML = k.listErr
          ? '<p class="gp-note bad">' + esc(k.listErr) + "</p>"
          : (k.listMsg ? '<p class="gp-note">' + esc(k.listMsg) + "</p>" : "");
      }
      if (k.listState === "loading" && !list.length) {
        box.innerHTML = '<p class="gp-note">读取中…</p>';
        return;
      }
      if (k.listState === "error" && !list.length) {
        box.innerHTML = '<p class="src-note">列表没读成 —— ⛔ 不要当成「没有草稿」。</p>';
        return;
      }
      if (!list.length) {
        box.innerHTML = '<p class="src-note">还没有案例知识条目。确认串案后会自动生成' +
          "待审核草稿。</p>";
        return;
      }
      const dis = k.busy ? " disabled" : "";
      box.innerHTML = list.map((it) => {
        const src = KB_SRC[it.source_kind] || it.source_kind || "来源";
        const n = Number(it.case_count || 0) + " 起";
        const head = '<div class="h"><b>' + esc(it.title || "（无标题）") + "</b>" +
          '<span class="n">' + n + "</span></div>";
        const kid = esc(String(it.id || ""));
        if (it.status === "draft") {
          return '<div class="gp-krow draft">' + head +
            '<div class="mem">' + esc(src) + ' · <span class="gp-kstatus">待审核</span>' +
              " · 审核入库后才会被检索到</div>" +
            '<div class="acts">' +
              '<button type="button" class="btn sm" data-kact="approve" data-kid="' + kid + '"' + dis + ">审核入库</button>" +
              '<button type="button" class="btn sm" data-kact="edit" data-kid="' + kid + '"' + dis + ">编辑</button>" +
              '<button type="button" class="btn sm" data-kact="discard" data-kid="' + kid + '"' + dis + ">丢弃草稿</button>" +
            "</div></div>";
        }
        const missing = it.doc_missing === true;
        return '<div class="gp-krow">' + head +
          '<div class="mem">' + esc(src) + ' · <span class="gp-kstatus ' +
            (missing ? "missing" : "active") + '">' +
            (missing ? "文档缺失" : "已入库") + "</span>" +
            (missing
              ? " · ⚠️ 状态是已入库但 KB 文档不在，检索不到"
              : " · 可以被检索到") +
          "</div>" +
          '<div class="acts">' +
            '<button type="button" class="btn sm" data-kact="retire" data-kid="' + kid + '"' + dis + ">失效</button>" +
          "</div></div>";
      }).join("");
    }
    function openKnowEdit(id) {
      const k = gs.knowledge || {};
      const it = (k.entries || []).find((x) => x.id === id);
      if (!it) return;
      k.editId = id;
      const t = q("#gpKnowTitle");
      const s = q("#gpKnowSummary");
      const p = q("#gpKnowPlaybook");
      if (t) t.value = it.title || "";
      if (s) s.value = it.summary || "";
      if (p) p.value = it.playbook || "";
      const form = q("#gpKnowEdit");
      if (form) {
        form.hidden = false;
        if (form.scrollIntoView) form.scrollIntoView({ block: "nearest" });
      }
      if (t) t.focus();
    }
    function closeKnowEdit() {
      const k = gs.knowledge;
      if (k) k.editId = "";
      const form = q("#gpKnowEdit");
      if (form) form.hidden = true;
    }
    async function saveKnowEdit() {
      const k = gs.knowledge;
      if (!k || !k.editId || k.busy) return;
      const id = k.editId;
      const val = (sel) => { const el = q(sel); return el ? String(el.value || "") : ""; };
      const body = {
        title: val("#gpKnowTitle"), summary: val("#gpKnowSummary"),
        playbook: val("#gpKnowPlaybook"),
      };
      k.busy = true; k.listErr = ""; k.listMsg = "";
      paintKnowledgeReviews();
      const r = await putSafe(
        "/api/v1/entity-graph/knowledge/entries/" + encodeURIComponent(id), body);
      if (gs.knowledge !== k) return;
      k.busy = false;
      if (!r.ok) {
        k.listErr = r.status === 404
          ? "条目不存在（可能已被处理）——刷新后再看"
          : (r.error || "HTTP " + r.status);
        paintKnowledgeReviews();
        return;
      }
      closeKnowEdit();
      await loadKnowledgeEntries();
      k.listMsg = "已保存。";
      paintKnowledgeReviews();
    }
    async function knowReviewAction(act, id) {
      const k = gs.knowledge;
      if (!k || !id || k.busy) return;
      const base = "/api/v1/entity-graph/knowledge/entries/" + encodeURIComponent(id);
      k.busy = true; k.listErr = ""; k.listMsg = "";
      paintKnowledgeReviews();
      let r;
      if (act === "approve") r = await postSafe(base + "/approve", {});
      else if (act === "retire") r = await postSafe(base + "/retire", {});
      else if (act === "discard") r = await deleteKnowledgeEntry(base);
      else { k.busy = false; return; }
      if (gs.knowledge !== k) return;
      k.busy = false;
      if (!r.ok) {
        k.listErr = r.status === 404
          ? "条目不存在（可能已被处理）——刷新后再看"
          : (r.error || "HTTP " + r.status);
        paintKnowledgeReviews();
        return;
      }
      await loadKnowledgeEntries();
      k.listMsg = act === "approve"
        ? "已入库：文档处理完成后即可被检索。"
        : (act === "retire" ? "已失效：检索立刻查不到。" : "草稿已丢弃。");
      paintKnowledgeReviews();
    }
    function wireKnowledgeReview() {
      const reload = q("#gpKnowReload");
      if (reload) reload.addEventListener("click", () => loadKnowledgeEntries());
      const save = q("#gpKnowSave");
      if (save) save.addEventListener("click", () => saveKnowEdit());
      const cancel = q("#gpKnowCancel");
      if (cancel) cancel.addEventListener("click", () => closeKnowEdit());
      const wrap = q("#gpKnowledge");
      if (!wrap) return;
      wrap.addEventListener("click", async (e) => {
        const btn = e.target && e.target.closest ? e.target.closest("[data-kact]") : null;
        if (!btn || btn.disabled) return;
        const act = btn.getAttribute("data-kact");
        const id = btn.getAttribute("data-kid") || "";
        if (act === "edit") { openKnowEdit(id); return; }
        if (act === "cancel") { closeKnowEdit(); return; }
        if (act === "approve" && !window.confirm(
          "审核入库：摘要与处置要点会写进本空间的案例知识库，之后可被检索。继续？")) return;
        if (act === "discard" && !window.confirm("丢弃这份草稿？丢弃后不会进知识库。")) return;
        if (act === "retire" && !window.confirm(
          "失效会删掉知识库里的这份文档（连带向量），检索立刻查不到。继续？")) return;
        await knowReviewAction(act, id);
      });
    }

    function paintClusterBlocks() {
      paintClusters();
    }
    async function setClusterDecision(cid, decision) {
      if (!cid || gs.clusterBusy) return;
      gs.clusterBusy = cid;
      gs.clusterErr = "";
      paintClusterBlocks();
      try {
        // 带上簇成员（案件 id）—— S6 离线回测靠它把决策还原成标注对。
        // `clusterMembers` 找不到 ⇒ **不带**这个键（服务端保留旧值；⛔ 发 [] 会抹掉）。
        const body = { cluster_id: cid, decision: decision, note: "" };
        const mem = clusterMembers(cid);
        if (mem && mem.length) body.members = mem;
        const r = await fetch("/api/v1/investigation/clusters/decision", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        let j = null;
        try { j = await r.json(); } catch (e) { /* 非 JSON */ }
        if (!r.ok) throw new Error((j && (j.detail || j.error)) || ("HTTP " + r.status));
        gs.clusterDecisions[cid] = (j && j.item) || { cluster_id: cid, decision: decision };
        gs.clusterDecOk = true;
      } catch (e) {
        gs.clusterErr = "保存失败：" + ((e && e.message) || e);
      } finally {
        gs.clusterBusy = "";
        paintClusterBlocks();
      }
    }
    async function clearClusterDecision(cid) {
      if (!cid || gs.clusterBusy) return;
      gs.clusterBusy = cid;
      gs.clusterErr = "";
      paintClusterBlocks();
      try {
        const r = await fetch("/api/v1/investigation/clusters/decisions/" +
          encodeURIComponent(cid), { method: "DELETE", credentials: "same-origin" });
        if (!r.ok && r.status !== 404) {
          let detail = "";
          try {
            const j = await r.json();
            detail = j.detail || "";
          } catch (e) { /* 非 JSON */ }
          throw new Error(detail || ("HTTP " + r.status));
        }
        // 转待核 = **删行**（后端不写 pending 行）⇒ 本地也要删掉，别留一个假状态。
        delete gs.clusterDecisions[cid];
        gs.clusterDecOk = true;
      } catch (e) {
        gs.clusterErr = "转待核失败：" + ((e && e.message) || e);
      } finally {
        gs.clusterBusy = "";
        paintClusterBlocks();
      }
    }

    /* ── 资金链（来自本次运行的边） ───────────────────────────── */
    const FLOW_KINDS = { transfers: "转账", pays: "消费", refund: "退款" };
    function edgeAmount(e) {
      const st = e && e.strength;
      if (!st || st.unit !== "元") return null;
      const n = Number(st.value);
      return Number.isFinite(n) ? n : null;
    }
    function fmtMoney(n) {
      const v = Number(n) || 0;
      return v.toLocaleString("zh-CN") + " 元";
    }
    function paintFinance() {
      const box = q("#gpFinance");
      if (!box) return;
      const tag = q("#gpFinTag");
      if (!gs.done) {
        if (tag) tag.textContent = "—";
        box.innerHTML = '<p class="src-note">资金关系来自本次运行的边。</p>';
        return;
      }
      const edges = (gs.graph && gs.graph.edges) || [];
      const flow = edges.filter((e) => !!FLOW_KINDS[e.kind]);
      const money = flow.map((e) => ({ e: e, amt: edgeAmount(e) }))
        .filter((x) => x.amt !== null);
      if (tag) tag.textContent = flow.length
        ? money.length + " / " + flow.length + " 条带金额" : "无资金边";
      if (!flow.length) {
        box.innerHTML = '<p class="src-note">这次没有资金类关系 —— ' +
          "只认转账 / 消费 / 退款三类边；身份关系（共用设备、同案）不算。</p>";
        return;
      }
      if (!money.length) {
        box.innerHTML = '<p class="src-note">这次有 ' + flow.length +
          " 条资金关系，但一条金额都没有 —— ⛔ 不补 0：0 元与「不知道金额」" +
          "在证据链上是相反的意思。</p>";
        return;
      }
      const total = money.reduce((a, x) => a + x.amt, 0);
      const max = money.reduce((a, x) => Math.max(a, x.amt), 0);
      const ids = new Set();
      money.forEach((x) => { ids.add(x.e.source); ids.add(x.e.target); });
      const top = money.slice().sort((a, b) => b.amt - a.amt).slice(0, 8);
      box.innerHTML =
        '<div class="gp-note" style="margin:0 0 6px">总额 ' + fmtMoney(total) +
          " · 涉及 " + ids.size + " 个实体 · 最大一笔 " + fmtMoney(max) +
          " · 无金额 " + (flow.length - money.length) + " 条（不参与求和）</div>" +
        top.map((x) => "<div>" + esc(FLOW_KINDS[x.e.kind]) + "：" +
          esc(nodeLabel(x.e.source)) + " → " + esc(nodeLabel(x.e.target)) +
          " · " + fmtMoney(x.amt) + "</div>").join("") +
        '<p class="gp-note">金额 = 同一对「来源 → 去向」的累计（⛔ 不是单笔）。' +
          "结果图不落库：刷新后要重新跑一次才有数据。</p>";
    }

    /* ── 耗时格式 ────────────────────────────────────────────── */
    function fmtRunMs(ms) {
      const v = Number(ms) || 0;
      return v >= 10000 ? (v / 1000).toFixed(1) + " s" : v + " ms";
    }

    /* ── 路径 ────────────────────────────────────────────────── */
    function pathResult() {
      const picks = gs.pathPicks;
      if (picks.length !== 2) return { ok: false, why: "选两个端点" };
      const nodes = ((gs.graph || {}).nodes || []).map((n) => String(n.id));
      const known = new Set(nodes);
      const a = String(picks[0]);
      const b = String(picks[1]);
      if (!known.has(a) || !known.has(b)) return { ok: false, why: "端点不在图里" };
      const adj = new Map();
      const edges = [].concat((gs.graph && gs.graph.edges) || [],
        (gs.graph && gs.graph.custom_edges) || []);
      edges.forEach((e) => {
        const s = String(e.source);
        const t = String(e.target);
        if (!adj.has(s)) adj.set(s, []);
        if (!adj.has(t)) adj.set(t, []);
        adj.get(s).push(t);
        adj.get(t).push(s);            // 路径**无向**：关系方向不决定能不能连起来
      });
      const prev = new Map([[a, null]]);
      const queue = [a];
      for (let i = 0; i < queue.length; i++) {
        const cur = queue[i];
        if (cur === b) break;
        const nbrs = adj.get(cur) || [];
        for (let k = 0; k < nbrs.length; k++) {
          if (prev.has(nbrs[k])) continue;
          prev.set(nbrs[k], cur);
          queue.push(nbrs[k]);
        }
      }
      if (!prev.has(b)) return { ok: false, why: "两点在这张图上不连通" };
      const ids = [b];
      let cur = b;
      while (prev.get(cur) != null) {
        cur = prev.get(cur);
        ids.push(cur);
      }
      return { ok: true, nodes: ids.reverse() };
    }
    function applyPath() {
      const bar = q("#gpPathBar");
      const r = pathResult();
      if (!gpChart) { paintFocus(); return; }
      gpChart.dispatchAction({ type: "downplay", seriesIndex: 0 });
      if (!r.ok) {
        if (bar) {
          bar.hidden = false;
          bar.textContent = "路径模式：点图选两个端点（已选 " +
            gs.pathPicks.length + "/2）" + (gs.pathPicks.length === 2 ? " —— " + r.why : "");
        }
        return;
      }
      const want = new Set(r.nodes.map(String));
      const idx = [];
      gpData.forEach((d, i) => {
        if (!d || d._virtual) return;
        if (want.has(String(d.id))) idx.push(i);
      });
      if (idx.length) gpChart.dispatchAction({ type: "highlight", seriesIndex: 0, dataIndex: idx });
      if (bar) {
        bar.hidden = false;
        bar.textContent = "路径（" + (r.nodes.length - 1) + " 跳）：" +
          r.nodes.map((id) => nodeLabel(id)).join(" → ") +
          " —— 只在本图内、按无向关系找；找不到 ≠ 数据库里没有。";
      }
    }

    /* ── 工具条 ──────────────────────────────────────────────── */
    function toggleChip(sel, key) {
      const el = q(sel);
      if (!el) return false;
      el.classList.toggle("on");
      return el.classList.contains("on");
    }
    /* 「更多」面板（2026-11-29 用户：「信息量有点大，哪些是必须要的呢」）：
       第一排只留**每次看图都要用**的四样（复位 / 存图 / 图内查找 / 更多；
       缩放靠滚轮或菜单里的放大缩小）；其余是低频开关，收进这里。
       ⛔ 不是删功能：`#gpAll` / `#gpIsolated` / `#gpEdgeNames` / `#gpPath`
       的 id 与事件都没动，只是换了位置。
       🆕 时间范围**不再在这里**：它是提问条件（高级选项里的起止日期），
       画完只自动把窗外边变暗，没有「画完再筛」的面板。 */
    const gpMenuBtn = q("#gpMenuBtn");
    const gpMenu = q("#gpMenu");
    function setMenu(open) {
      if (!gpMenu || !gpMenuBtn) return;
      gpMenu.hidden = !open;
      gpMenuBtn.classList.toggle("on", !!open);
      gpMenuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    }
    if (gpMenuBtn) {
      gpMenuBtn.addEventListener("click", (e) => {
        e.stopPropagation();          // 别让下面的 container 处理器立刻把菜单关掉
        setMenu(gpMenu.hidden);
      });
    }
    if (gpMenu) {
      // 点菜单里的任何一项（开关 / 放大 / 时间窗）都收起 —— 状态仍留在 chip 的 `on` 上。
      gpMenu.addEventListener("click", () => setMenu(false));
    }
    container.addEventListener("click", (e) => {
      // 点菜单外面收起（菜单里那一项自己会收）。`closest` 兜住按钮里的文字节点。
      if (gpMenu && !gpMenu.hidden) {
        const inside = e.target.closest ? e.target.closest(".gp-menuwrap") : null;
        if (!inside) setMenu(false);
      }
      const g = e.target.closest ? e.target.closest("[data-gp]") : null;
      if (g) {
        const act = g.getAttribute("data-gp");
        if (act === "zoomIn" || act === "zoomOut") {
          if (!gpChart) { note("图还没画好，请稍候", true); return; }
          const cur = Number((gpChart.getOption() || {}).series[0].zoom) || 1;
          const next = Math.min(6, Math.max(0.25, cur * (act === "zoomIn" ? 1.3 : 1 / 1.3)));
          gpChart.setOption({ series: [{ zoom: next }] });
        } else if (act === "reset") {
          if (!gpChart) { note("图还没画好，请稍候", true); return; }
          gpChart.setOption({ series: [{ zoom: 1, center: ["50%", "50%"] }] });
        } else if (act === "png") {
          if (!gpChart) { note("图还没画好，请稍候", true); return; }
          const url = gpChart.getDataURL({
            type: "png", pixelRatio: 2, backgroundColor: pageBg(),
          });
          const a = document.createElement("a");
          a.href = url;
          a.download = "研判图谱-" +
            new Date().toISOString().slice(0, 19).replace(/[:T]/g, "") + ".png";
          document.body.appendChild(a);
          a.click();
          a.remove();
        } else if (act === "asSeed") {
          const type = (q("#gpRawType") || {}).textContent || "";
          const raw = (q("#gpRawId") || {}).textContent || "";
          if (!type) { note("这个点没有实体类型，不能当起点（种子要「类型 + 值」两条）", true); return; }
          paintSeeds({ type: type, id: raw });
          // 参数默认收起 ⇒ 填完必须展开，否则用户看不见刚填的起点。
          setAdvOpen(true);
          note("已把「" + raw + "」填成起点 —— 点「开始研判」才会开跑。");
        } else if (act === "clearFocus") {
          gs.focus = null;
          gs.selected = 0;
          gs.hitSteps = [];
          paintSteps();
          paintDetail();
          paintFocus();
          redraw();
        } else if (act === "brief") {
          const b = gs.done && gs.done.brief;
          if (!b) return;
          const blob = new Blob([b], { type: "text/markdown;charset=utf-8" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = "研判摘要-" +
            new Date().toISOString().slice(0, 19).replace(/[:T]/g, "") + ".md";
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        } else if (act === "zip") {
          // 导出体 = 这次运行的 `done` 原样（见 evidencePayload）。按钮在导出中禁用。
          exportEvidencePack(gs.done, g, q("#gpOutNote"));
        }
        return;
      }
      const lab = e.target.closest ? e.target.closest("[data-label]") : null;
      if (lab) {
        const key = lab.getAttribute("data-label");
        const i = gs.activeLabels.indexOf(key);
        if (i >= 0) gs.activeLabels.splice(i, 1);
        else gs.activeLabels.push(key);
        paintChips();
        redraw();
        return;
      }
      const cl = e.target.closest ? e.target.closest("[data-cluster]") : null;
      if (cl) {
        const id = cl.getAttribute("data-cluster");
        gs.activeCluster = gs.activeCluster === id ? "" : id;
        paintChips();
        redraw();
        return;
      }
      const mg = e.target.closest ? e.target.closest("[data-merge]") : null;
      if (mg) {
        const act = mg.getAttribute("data-merge");
        const mid = mg.getAttribute("data-mid");
        if (act === "focus") {
          gs.activeMerge = gs.activeMerge === mid ? "" : mid;
          paintMerges();
          redraw();
        } else if (act === "confirm") decideMerge(mid, "confirmed");
        else if (act === "reject") decideMerge(mid, "rejected");
        else if (act === "undo") undoMerge(mid);
        return;
      }
      const st = e.target.closest ? e.target.closest("[data-step]") : null;
      if (st && st.classList.contains("gp-step-row")) {
        openDetail(Number(st.getAttribute("data-step")));
        return;
      }
      const cact = e.target.closest ? e.target.closest("[data-cact]") : null;
      if (cact) {
        const act = cact.getAttribute("data-cact");
        const cid = cact.getAttribute("data-cid");
        if (act === "confirmed" || act === "excluded") setClusterDecision(cid, act);
        else if (act === "clear") clearClusterDecision(cid);
        else if (act === "more") {
          gs.clusterOpen = gs.clusterOpen === cid ? "" : cid;
          paintClusterBlocks();
        }
        return;
      }
      const neg = e.target.closest ? e.target.closest("[data-negstep]") : null;
      if (neg) {
        openDetail(Number(neg.getAttribute("data-negstep")));
      }
    });

    q("#gpAll").addEventListener("click", () => { toggleChip("#gpAll"); redraw(); });
    q("#gpIsolated").addEventListener("click", () => { toggleChip("#gpIsolated"); redraw(); });
    q("#gpEdgeNames").addEventListener("click", () => { toggleChip("#gpEdgeNames"); redraw(); });
    q("#gpPath").addEventListener("click", () => {
      gs.pathMode = !gs.pathMode;
      q("#gpPath").classList.toggle("on", gs.pathMode);
      gs.pathPicks = [];
      if (gpChart) gpChart.dispatchAction({ type: "downplay", seriesIndex: 0 });
      paintFocus();
    });
    function doFind() {
      if (!gpChart) { note("图还没画好，请稍候", true); return; }
      gpChart.dispatchAction({ type: "downplay", seriesIndex: 0 });
      const s = String((q("#gpFind") || {}).value || "").trim().toLowerCase();
      if (!s) return;
      const idx = [];
      gpData.forEach((d, i) => {
        if (!d || d._virtual) return;
        const name = String(d.name == null ? "" : d.name).toLowerCase();
        const id = String(d.id == null ? "" : d.id).toLowerCase();
        if (name.indexOf(s) >= 0 || id.indexOf(s) >= 0) idx.push(i);
      });
      if (idx.length) gpChart.dispatchAction({ type: "highlight", seriesIndex: 0, dataIndex: idx });
      note("找到 " + idx.length + " / " + gpData.length + " 个点" +
        (idx.length ? "（已高亮，图里一个点都没少）" : " —— 图里没有含这串字的点"));
    }
    q("#gpDetailClose").addEventListener("click", closeDetail);
    q("#gpFindGo").addEventListener("click", doFind);
    q("#gpFind").addEventListener("keydown", (e) => { if (e.key === "Enter") doFind(); });
    q("#gpFindClear").addEventListener("click", () => {
      if (gpChart) gpChart.dispatchAction({ type: "downplay", seriesIndex: 0 });
      note("");
    });

    /* ── 运行 ────────────────────────────────────────────────── */
    function resetRunState() {
      hideDetail();
      const fullBtn = q("#gpFull");
      if (fullBtn) fullBtn.hidden = true;
      gpNarrSeq += 1;   // 作废在途的概括请求（它回来时 gs.runId 也已清空）
      gs.done = null;
      gs.graph = null;
      gs.runId = "";
      gs.narr = "";
      gs.narrState = "";
      gs.narrErr = "";
      gs.rows = {};
      gs.order = [];
      gs.selected = 0;
      gs.hitSteps = [];
      gs.focus = null;
      gs.pathMode = false;
      gs.pathPicks = [];
      // 上一张图的时间范围也是上一张图的：清掉，等这次 `query_started` 回显。
      gs.timeFrom = "";
      gs.timeTo = "";
      gs.activeLabels = [];
      gs.activeCluster = "";
      gs.activeMerge = "";
      gs.mergeCandidates = [];
      gs.mergeDecisions = {};
      gs.clusterDecisions = {};
      gs.clusterDecOk = true;
      gs.clusterErr = "";
      gs.clusterBusy = "";
      gs.clusterOpen = "";
      gs.clusters = [];
      gs.clustersTruncated = 0;
      gs.labelsDefs = [];
      gs.labelsHits = {};
      gs.negatives = [];
      gs.sig = "";
      const pb = q("#gpPath"); if (pb) pb.classList.remove("on");
      const pbar = q("#gpPathBar"); if (pbar) { pbar.hidden = true; pbar.textContent = ""; }
    }

    function handleEvent(evt) {
      const name = evt && evt.event;
      const d = (evt && evt.data) || {};
      if (name === "query_started") {
        if (d.legend) { gs.legend = d.legend; paintSeedTypes(); }
        // 时间范围以服务端回显为准（空串 = 不限）：画图按它把窗外边变暗。
        gs.timeFrom = String(d.time_from || "");
        gs.timeTo = String(d.time_to || "");
        const tag = q("#gpStateTag");
        if (tag) tag.textContent = "进行中";
        const stepTag = q("#gpStepTag");
        if (stepTag) {
          stepTag.textContent = "预算 " + Number(d.steps || 0) + " 步 / 深度 " +
            Number(d.depth || 0) + (d.clamped ? "（已夹到上限）" : "");
        }
        if (d.clamped && (d.clamped.depth || d.clamped.steps)) {
          note("预算被夹到上限：" +
            [d.clamped.depth ? "跳数" : "", d.clamped.steps ? "步数" : ""]
              .filter(Boolean).join("、") + "。");
        }
        return;
      }
      if (name === "step_started") {
        const sid = Number(d.step_id || 0);
        if (!gs.rows[sid]) {
          gs.rows[sid] = { step_id: sid, state: "queued", purpose: d.purpose || "" };
          gs.order.push(sid);
        }
        paintSteps();
        if (Number(gs.selected) === sid) paintDetail();
        return;
      }
      if (name === "step_sql") {
        const sid = Number(d.step_id || 0);
        const r = gs.rows[sid] || (gs.rows[sid] = { step_id: sid, state: "running" });
        if (d.purpose) r.purpose = d.purpose;
        if (d.sql) r.sql = d.sql;
        r.params = d.params || {};
        if (r.state === "queued") r.state = "running";
        paintSteps();
        if (Number(gs.selected) === sid) paintDetail();
        return;
      }
      if (name === "step_verdict") {
        const sid = Number(d.step_id || 0);
        const r = gs.rows[sid] || (gs.rows[sid] = { step_id: sid, state: "queued" });
        r.verdict = { gate: d.gate, code: d.code, message: d.message };
        r.hints = Array.isArray(d.hints) ? d.hints : [];
        if (r.state === "queued" || r.state === "running") r.state = "denied";
        paintSteps();
        if (Number(gs.selected) === sid) paintDetail();
        return;
      }
      if (name === "step_result") {
        const sid = Number(d.step_id || 0);
        const r = gs.rows[sid] || (gs.rows[sid] = { step_id: sid });
        Object.assign(r, {
          state: d.state, row_count: d.row_count, elapsed_ms: d.elapsed_ms,
          llm_ms: d.llm_ms, truncated: d.truncated, sql: r.sql || d.sql || "",
          columns: Array.isArray(d.columns) ? d.columns : [],
          rows: Array.isArray(d.rows) ? d.rows : [],
          trimmed_count: d.trimmed_count,
        });
        if (d.state === "denied" && !r.verdict) {
          r.verdict = { gate: "shape", code: "denied", message: "被安全策略拒绝" };
        }
        paintSteps();
        if (Number(gs.selected) === sid) paintDetail();
        return;
      }
      if (name === "graph_delta") {
        // 增量只有 id，没有节点详情 ⇒ 图仍以 `done.graph` 为准，⛔ 不拿它拼图。
        return;
      }
      if (name === "done") applyDone(d);
    }

    function applyDone(d) {
      gs.done = d;
      gs.runId = String(d.run_id || "");
      gs.narr = "";
      gs.narrErr = "";
      // 台账行 id 在 done 里才有（服务端写完台账才发 done）⇒ 没有就如实说不可用。
      gs.narrState = gs.runId ? "loading" : "unavailable";
      gs.graph = d.graph || { nodes: [], edges: [], custom_edges: [] };
      gs.negatives = Array.isArray(d.negatives) ? d.negatives : [];
      const lb = d.labels || {};
      gs.labelsDefs = Array.isArray(lb.defs) ? lb.defs : [];
      gs.labelsEvaluated = lb.evaluated !== false;
      gs.labelsNote = gs.labelsEvaluated ? ""
        : ((lb.skipped || []).map((s) => s.reason).filter(Boolean).join("；") || "本次未判标签");
      const byNode = {};
      (lb.hits || []).forEach((h) => {
        if (!h || !h.node_id) return;
        (byNode[h.node_id] = byNode[h.node_id] || []).push(h);
      });
      gs.labelsHits = byNode;
      const keys = new Set(gs.labelsDefs.map((x) => x.key));
      gs.activeLabels = gs.activeLabels.filter((k) => keys.has(k));
      const mg = d.merges || {};
      gs.mergeCandidates = Array.isArray(mg.candidates) ? mg.candidates : [];
      gs.mergeEvaluated = mg.evaluated !== false;
      gs.mergeNote = gs.mergeEvaluated ? ""
        : ((mg.skipped || []).map((x) => x.reason).filter(Boolean).join("；") || "本次未判实体归一");
      const cl2 = d.clusters || {};
      gs.clusters = Array.isArray(cl2.clusters) ? cl2.clusters : [];
      gs.clustersTruncated = Number(cl2.truncated) || 0;
      (d.steps || []).forEach((s) => {
        const sid = Number(s.step_id || 0);
        const r = gs.rows[sid] || (gs.rows[sid] = { step_id: sid });
        if (gs.order.indexOf(sid) < 0) gs.order.push(sid);
        Object.assign(r, {
          state: s.state || r.state,
          purpose: s.purpose || r.purpose || "",
          sql: s.sql || r.sql || "",
          row_count: s.row_count !== undefined ? s.row_count : r.row_count,
          elapsed_ms: s.elapsed_ms !== undefined ? s.elapsed_ms : r.elapsed_ms,
          llm_ms: s.llm_ms !== undefined ? s.llm_ms : r.llm_ms,
          truncated: s.truncated, cause: s.cause || r.cause || "",
          cause_detail: s.cause_detail || r.cause_detail || "",
          // `done.steps` 也带前 20 行与列名（同 `step_result`）⇒ 详情面板在
          // 结束之后仍能看结果行，不依赖流里的那一帧是否赶上。
          columns: Array.isArray(s.columns) && s.columns.length ? s.columns : (r.columns || []),
          rows: Array.isArray(s.rows) && s.rows.length ? s.rows : (r.rows || []),
          trimmed_count: s.trimmed_count !== undefined ? s.trimmed_count : r.trimmed_count,
          hints: (Array.isArray(s.hints) && s.hints.length) ? s.hints : (r.hints || []),
          advances_depth: s.advances_depth !== undefined ? s.advances_depth : r.advances_depth,
        });
        if (!r.verdict && s.state === "denied" && s.gate) {
          r.verdict = { gate: s.gate, code: s.code, message: s.message || "", hints: s.hints || [] };
        }
      });
      gs.mode = "done";
      const tag = q("#gpStateTag");
      if (tag) {
        const term = d.termination || {};
        tag.textContent = term.message || term.reason || "完成";
      }
      paintSteps();
      paintDetail();
      paintConcl();
      paintChips();
      paintClusterBlocks();
      paintFinance();
      paintMerges();
      paintFocus();
      redraw();
      if (gs.mergeCandidates.length) loadMergeDecisions();
      if (gs.clusters.length) loadClusterDecisions();
      // 图与步骤已经画出来了，概括是**后到**的一段文字 ⇒ 不挡渲染、不挡导出。
      if (gs.runId) loadNarrative(gs.runId);
    }

    /* ── 简要概括（模型写） ─────────────────────────────────────
       事实来自服务端台账，前端**只传 run_id**（⛔ 不传统计/文本）。
       `gpNarrSeq` + `gs.runId` 双闸：换了一次运行后，旧响应回来直接丢弃。 */
    async function loadNarrative(runId) {
      const mine = ++gpNarrSeq;
      try {
        const r = await fetch(
          "/api/v1/entity-graph/runs/" + encodeURIComponent(runId) + "/summary",
          {
            method: "POST",
            credentials: "same-origin",
            headers: { Accept: "application/json" },
          });
        const body = await r.json().catch(() => ({}));
        if (mine !== gpNarrSeq || gs.runId !== runId) return;
        if (!r.ok) throw new Error(body.detail || ("HTTP " + r.status));
        gs.narr = String(body.summary || "").trim();
        gs.narrState = gs.narr ? "ok" : "failed";
        if (!gs.narr) gs.narrErr = "模型没有返回文字";
      } catch (e) {
        if (mine !== gpNarrSeq || gs.runId !== runId) return;
        gs.narr = "";
        gs.narrState = "failed";
        gs.narrErr = (e && e.message) ? String(e.message).slice(0, 120) : "请求失败";
      }
      paintConcl();
    }

    q("#gpGo").addEventListener("click", async () => {
      const question = String((q("#gpQ") || {}).value || "").trim();
      if (!question) { note("先写一句要研判什么。", true); return; }
      if (gs.mode === "running") return;
      // 时间范围是**提问条件**（进提示词）；起止颠倒一定查不出东西 ⇒ 早失败。
      const timeFrom = String((q("#gpTimeFrom") || {}).value || "").trim();
      const timeTo = String((q("#gpTimeTo") || {}).value || "").trim();
      if (timeFrom && timeTo && timeFrom > timeTo) {
        note("起始日期晚于截止日期 —— 改一下再开始。", true);
        return;
      }
      gs.mode = "running";
      note("");
      resetRunState();
      paintSteps();
      paintDetail();
      paintConcl();
      paintChips();
      paintClusterBlocks();
      paintFinance();
      paintMerges();
      const go = q("#gpGo");
      const stopBtn = q("#gpStop");
      if (go) { go.disabled = true; go.textContent = "研判中…"; }
      if (stopBtn) stopBtn.hidden = false;
      const graphEl = q("#gpGraph");
      if (graphEl) graphEl.innerHTML = '<div class="empty">图在运行结束时画。</div>';
      const more = q("#gpMore");
      if (more) more.textContent = "运行中";
      const tag = q("#gpStateTag");
      if (tag) tag.textContent = "进行中";

      // 提交前再夹一次（点「开始研判」时 blur 未必先跑）：框里发出去的
      // 就是服务端会用的数，⛔ 让「显示 99、实际跑 5」再出现。
      clampBudgetField(q("#gpDepth"), true);
      clampBudgetField(q("#gpSteps"), true);
      const depthV = String((q("#gpDepth") || {}).value || "").trim();
      const stepsV = String((q("#gpSteps") || {}).value || "").trim();
      const body = {
        question: question,
        seeds: readSeeds(),
        depth: depthV === "" ? null : Number(depthV),
        steps: stepsV === "" ? null : Number(stepsV),
        // 空 ⇒ null（不限）；服务端只收 `YYYY-MM-DD`，写错 400。
        time_from: timeFrom || null,
        time_to: timeTo || null,
      };
      gpAbort = new AbortController();
      let doneEvent = null;
      try {
        const res = await fetch("/api/v1/entity-graph/query", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
          body: JSON.stringify(body),
          signal: gpAbort.signal,
        });
        if (!res.ok) {
          let detail = "HTTP " + res.status;
          try {
            const j = await res.json();
            if (j && j.detail) detail += " · " + j.detail;
          } catch (e) { /* 不是 JSON 就用状态码 */ }
          throw new Error(detail);
        }
        if (!res.body) throw new Error("这个浏览器不支持流式读取");
        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buf = "";
        for (;;) {
          const chunk = await reader.read();
          if (chunk.done) break;
          buf += decoder.decode(chunk.value, { stream: true });
          let cut = buf.indexOf("\n\n");
          while (cut >= 0) {
            const frame = buf.slice(0, cut);
            buf = buf.slice(cut + 2);
            cut = buf.indexOf("\n\n");
            const line = frame.split("\n").find((l) => l.indexOf("data:") === 0);
            if (!line) continue;
            let ev;
            try { ev = JSON.parse(line.slice(5).trim()); } catch (e) { continue; }
            if (ev && ev.event === "done") doneEvent = ev.data || {};
            handleEvent(ev);
          }
        }
        if (!doneEvent && gs.mode === "running") {
          // 流断了但没收到 done —— ⛔ 把半张图当成"完成"。
          const c = q("#gpConcl");
          if (c) {
            c.innerHTML = '<p class="gp-note bad">连接断了，没有收到结束帧 —— ' +
              "这次结果不完整，⛔ 别当成功。</p>";
          }
          if (tag) tag.textContent = "不完整";
        }
      } catch (e) {
        const aborted = e && e.name === "AbortError";
        const c = q("#gpConcl");
        if (c) {
          c.innerHTML = aborted
            ? '<p class="gp-note">你点了停止 —— 图与结论都不完整。</p>'
            : "<p class=\"gp-note bad\">没跑起来：" + esc((e && e.message) || e) + "</p>" +
              '<p class="src-note">⛔ 这里不会显示演示结论。确认已登录、本空间开通了智能研判，' +
              "且数据源可用。</p>";
        }
        if (tag) tag.textContent = aborted ? "已停止" : "失败";
      } finally {
        gpAbort = null;
        gs.mode = gs.mode === "running" ? "done" : gs.mode;
        const go2 = q("#gpGo");
        const stop2 = q("#gpStop");
        if (go2) { go2.disabled = false; go2.textContent = "开始研判"; }
        if (stop2) stop2.hidden = true;
      }
    });
    q("#gpStop").addEventListener("click", () => {
      if (gpAbort) gpAbort.abort();
      note("正在停止…");
    });

    paintChips();
  }

  // 挖掘完成时，如果用户正停在串并屏，自动重读候选簇（⛔ 等手动刷新）。
  window.addEventListener("fw:mine-done", function () {
    if (String(FW.current || "") !== "clusters" || !FW.container) return;
    Promise.resolve(loadClusters(FW.container)).catch(function (e) {
      console.error("[live] 挖掘完成后刷新串并屏失败", e);
    });
  });

  // ── 重点人员（批 1）──────────────────────────────────────────────
  // 🔴 只读派生索引：人员主索引由 /personnel/rebuild 从客户库生成；
  //    页面不画“已布控/风险分”，布控规则与命中是后续批次。
  let psnState = { dsId: "", selected: "", items: [], pendingMode: "",
                   pendingPerson: "", plain: {} };
  // 跨页下钻：分析页点重复受害人 → 人员页直接打开该人（一次性）。
  let psnOpenPerson = "";

  function psnMsg(text, err) {
    const el = document.getElementById("psnMsg");
    if (!el) return;
    // 人员屏不再显示常驻说明文字；这个节点只承载失败原因，空着就隐藏。
    if (!err) {
      el.textContent = "";
      el.className = "psn-note";
      return;
    }
    el.textContent = text || "";
    el.className = "psn-note err";
  }

  function psnRoleText(role) {
    return ({ suspect: "嫌疑人", victim: "受害人" })[role] || role || "";
  }

  function psnStatusText(status) {
    return ({ resolved: "已解析", candidate: "身份待核",
              unresolved: "未解析" })[status] || status || "";
  }

  const PSN_TAG_TONES = ["tone-1", "tone-2", "tone-3", "tone-4", "tone-5"];

  function psnTag(text, tone) {
    return '<span class="psn-tag ' + esc(tone || "tone-1") + '">' +
      esc(text) + "</span>";
  }

  function psnTags(tags) {
    return (Array.isArray(tags) ? tags : []).map(function (t, i) {
      return psnTag(t, PSN_TAG_TONES[i % PSN_TAG_TONES.length]);
    }).join("");
  }

  function psnWatchText(status) {
    return ({ confirmed: "已列管", candidate: "待确认",
              suspended: "挂起", excluded: "已排除",
              none: "普通" })[status] || "普通";
  }

  function psnVictimText(status) {
    return ({ urgent: "待保护", watch: "重点关注", routine: "常态保护",
              unreachable: "暂不可触达", pending: "待保护",
              contacted: "已回访", educated: "已宣防",
              excluded: "保护排除", none: "" })[status] || status || "";
  }

  function psnVictimLogText(status) {
    return (!status || status === "none" || status === "clear")
      ? "无" : (psnVictimText(status) || status);
  }

  function psnVictimHistory(rows) {
    if (!Array.isArray(rows) || !rows.length) return "";
    return '<div class="psn-victim-history"><div class="psn-vh-hd">保护记录</div>' +
      rows.slice(0, 6).map(function (h) {
        return '<div class="psn-vh-row"><span>' +
          esc(fmtISO(h.created_at) || "—") + "</span><b>" +
          esc(psnVictimLogText(h.from_status)) + " → " +
          esc(psnVictimLogText(h.to_status)) + "</b><em>" +
          esc(h.changed_by || "—") +
          (h.note ? " · " + esc(h.note) : "") + "</em></div>";
      }).join("") + "</div>";
  }

  function psnVictimBlock(p, history) {
    const v = p.victim_listing;
    const manual = p.victim_watch_status || "";
    if (!v && !manual) {
      return '<div class="empty">重建人员索引后生成受害人保护建议。</div>';
    }
    const status = manual || (v && v.status) || "none";
    const label = psnVictimText(status);
    const reasons = ((v && v.reasons) || []).map(function (x) {
      return '<span class="psn-q-r">' + esc(x) + "</span>";
    }).join("");
    const buttons = [
      ["pending", "待保护"], ["contacted", "已回访"],
      ["educated", "已宣防"], ["excluded", "保护排除"],
    ].map(function (x) {
      return '<button type="button" class="btn sm" data-psn-victim="' +
        x[0] + '"' + (manual === x[0] ? " disabled" : "") + ">" +
        x[1] + "</button>";
    }).join("") + (manual
      ? '<button type="button" class="btn sm" data-psn-victim="clear">' +
        "恢复自动建议</button>" : "");
    const meta = (manual
      ? '<div class="psn-victim-meta">最近保护动作：' + esc(label || manual) +
        (p.victim_watch_updated_by
          ? " · " + esc(p.victim_watch_updated_by) : "") +
        (p.victim_watch_updated_at
          ? " · " + esc(fmtISO(p.victim_watch_updated_at)) : "") +
        (p.victim_watch_note
          ? " · " + esc(p.victim_watch_note) : "") + "</div>"
      : "") + (p.victim_follow_up_sla
        ? '<div class="psn-victim-meta">回访周期 ' +
          Number(p.victim_follow_up_sla) + " 天 · 距上次 " +
          Number(p.victim_follow_up_days || 0) + " 天" +
          (p.victim_follow_up_due
            ? ' · <b class="psn-victim-due">已超期</b>' : "") + "</div>"
        : "");
    return '<div class="psn-victim">' +
      '<div class="psn-victim-hd">' +
      psnBadge(label || "无", "victim-" + esc(status)) +
      '<span>重复受害 ' + Number((v && v.victim_case_count) || 0) +
      " 起 · 涉案金额 " + esc(psnMoney(v && v.victim_amount)) +
      (v && v.last_victim_time
        ? " · 最近受害 " + esc(fmtISO(v.last_victim_time)) : "") +
      "</span></div>" +
      (v ? '<div class="psn-victim-facts">' +
        '<span>' + (v.vulnerable ? "✓ 易感人群" : "· 常态人群") + "</span>" +
        '<span>' + (v.reachable ? "✓ 可触达" : "✗ 不可触达") + "</span>" +
        '<span>' + (v.can_intercept ? "✓ 可止付" : "· 无止付抓手") +
        "</span></div>" + reasons : "") + meta +
      '<div class="psn-victim-acts">' + buttons + "</div>" +
      psnVictimHistory(history) + "</div>";
  }

  function psnRiskText(level) {
    return ({ high: "高风险", medium: "中风险", low: "低风险",
              none: "无风险信号" })[level] || "无风险信号";
  }

  function psnBadge(text, cls) {
    return '<span class="psn-badge ' + esc(cls || "") + '">' +
      esc(text) + "</span>";
  }

  function psnMoney(value) {
    const n = Number(value || 0);
    if (!n) return "—";
    return n >= 10000 ? (n / 10000).toFixed(1) + " 万" : n.toFixed(0) + " 元";
  }

  function psnPaintList() {
    const list = document.getElementById("psnList");
    if (!list) return;
    const items = psnState.items || [];
    if (!items.length) {
      list.innerHTML = '<div class="empty">还没有人员索引，点「更多 → 全量重建」。</div>';
      return;
    }
    list.innerHTML = items.map(function (item, index) {
      const active = item.id === psnState.selected ? " on" : "";
      const roles = (item.role_flags || []).map(psnRoleText).join(" · ");
      const initial = String(item.name || "?").trim().slice(0, 1) || "?";
      const sev = ({ high: "高", medium: "中", low: "低" })
        [item.risk_level] || "无";
      // 行高固定：整行最多两个标签，按紧急度取前两个；⛔ 不再叠 +N。
      const tags = (item.risk_tags || []).filter(Boolean);
      const chips = [];
      if (item.watch_expired) {
        chips.push(psnBadge("列管到期", "watch-expired"));
      }
      if (item.victim_follow_up_due) {
        chips.push(psnBadge("回访超期", "victim-due"));
      }
      if (item.hit_open_count) {
        chips.push(psnBadge("命中待处置 " + Number(item.hit_open_count),
                            "hit-new"));
      }
      if (item.watch_status && item.watch_status !== "none"
          && item.watch_status !== "candidate") {
        chips.push(psnBadge(psnWatchText(item.watch_status),
                            "watch-" + esc(item.watch_status)));
      }
      if (item.listing_status === "conditional") {
        chips.push(psnBadge("暂不具备", "listing-conditional"));
      }
      if (item.victim_protection_status
          && item.victim_protection_status !== "routine"
          && item.victim_protection_status !== "none") {
        chips.push(psnBadge(psnVictimText(item.victim_protection_status),
                            "victim-" + esc(item.victim_protection_status)));
      }
      tags.forEach(function (t, i) {
        chips.push(psnTag(t, PSN_TAG_TONES[i % PSN_TAG_TONES.length]));
      });
      const chipBits = chips.slice(0, 2).join("");
      return '<button type="button" class="psn-row' + active +
        '" data-pid="' + esc(item.id) + '">' +
        '<span class="psn-row-idx">' + (index + 1) + "</span>" +
        '<span class="psn-row-avatar">' + esc(initial) + "</span>" +
        '<span class="psn-row-main"><span class="psn-row-name"><b>' +
        esc(item.name || "未具名") + "</b>" +
        '<span class="psn-row-sev risk-' + esc(item.risk_level || "none") +
        '">' + esc(sev) + "</span></span>" +
        '<span class="psn-row-sub"><span class="psn-row-roles">' +
        esc(roles || "角色未知") + " · " + Number(item.case_count || 0) +
        " 起</span>" +
        '<span class="psn-row-tags">' + chipBits + "</span>" +
        '<span class="psn-row-time">' +
        (fmtISO(item.last_case_time) || "—") + "</span></span></span></button>";
    }).join("");
  }

  /** 一人一档的时序视图：只排涉案与布控命中。
   *  🔴 关注态变更是操作日志，⛔ 不进人员动态（审计日志里留痕即可）。
   *  🔴 只排已有时间的事实；没有时间的旧数据沉底，⛔ 不拿「现在」补。 */
  function psnTimeline(data) {
    const events = [];
    (data.cases || []).forEach(function (c) {
      const amount = Number(c.amount || 0);
      events.push({
        at: c.case_time || "",
        kind: "case",
        title: "涉案 · " + (psnRoleText(c.role) || "角色未知"),
        meta: [c.case_name || c.case_id, c.case_type || "类型未知",
               c.district || "辖区未知"].filter(Boolean).join(" · "),
        amount: amount > 0 ? psnMoney(amount) : "",
      });
    });
    (data.control_hits || []).forEach(function (h) {
      events.push({
        at: h.last_seen_at || h.created_at || "",
        kind: "hit",
        title: "布控命中 · " + (h.rule_name || "布控规则"),
        meta: psnHitStatusText(h.status) + " · 命中 " +
          Number(h.hit_count || 0) + " 次" +
          (h.handled_by ? " · 处置人 " + h.handled_by : "") +
          (h.note ? " · " + h.note : ""),
        amount: "",
      });
    });
    events.sort(function (a, b) {
      return String(b.at || "").localeCompare(String(a.at || ""));
    });
    return events.slice(0, 12).map(function (e) {
      return '<div class="psn-tl ' + esc(e.kind) + '">' +
        '<div class="psn-tl-when">' + esc(fmtISO(e.at) || "时间未知") +
        "</div>" +
        '<div class="psn-tl-body"><div class="psn-tl-head">' +
        '<span class="psn-tl-title">' + esc(e.title) + "</span>" +
        (e.amount ? '<span class="psn-tl-amount">' + esc(e.amount) +
          "</span>" : "") + "</div>" +
        '<div class="psn-tl-detail">' + esc(e.meta) + "</div></div></div>";
    }).join("") || '<div class="empty">暂无动态</div>';
  }

  function psnListingStatus(p) {
    const L = p && p.listing || {};
    const autoStatus = { listed: "可列管", conditional: "暂不具备条件",
                         none: "不列管" };
    const manual = p && p.watch_status === "confirmed" ? "人工确认列管"
      : p && p.watch_status === "suspended" ? "人工挂起"
      : p && p.watch_status === "excluded" ? "人工排除" : "";
    return {
      text: manual || autoStatus[L.status] || L.status || "",
      cls: manual === "人工确认列管" ? "listed"
        : manual === "人工挂起" ? "conditional"
        : manual === "人工排除" ? "excluded" : (L.status || "none"),
    };
  }

  function psnListingBlock(p) {
    const L = p && p.listing;
    if (!L) {
      return '<div class="empty">重建人员索引后生成四问列管判定。</div>';
    }
    const q1 = { A: "A · 跨簇/组织者", B: "B · 串并可扩展", C: "C · 单案" };
    const q2 = { high: "高风险", medium: "中风险", low: "低风险",
                 none: "无本体风险信号" };
    const q3 = { regular: "可列管（常规）", tracking: "可列管（轨迹·手段单一）",
                 conditional: "暂不具备条件" };
    const q4 = { immediate: "立即列管", watch: "持续关注", defer: "暂缓" };
    const listingStatus = psnListingStatus(p);
    const statusCls = listingStatus.cls;
    const statusText = listingStatus.text;
    const reasons = function (q) {
      const list = (q && q.reasons) || [];
      return list.map(function (x) {
        return '<span class="psn-q-r">' + esc(x) + "</span>";
      }).join("");
    };
    const q1Score = { A: 3, B: 2, C: 1 }[L.q1.level] || 1;
    const q2Score = { high: 3, medium: 2, low: 1 }[L.q2.level] || 0.5;
    const q3Score = { regular: 3, tracking: 2, conditional: 1 }[
      L.q3.level] || 1;
    const q4Score = { immediate: 3, watch: 2, defer: 1 }[
      L.q4.level] || 1;
    const short = {
      q1: L.q1.level || "—",
      q2: ({ high: "高", medium: "中", low: "低", none: "无" })[
        L.q2.level] || "—",
      q3: ({ regular: "常规", tracking: "轨迹", conditional: "待补" })[
        L.q3.level] || "—",
      q4: ({ immediate: "立即", watch: "持续", defer: "暂缓" })[
        L.q4.level] || "—",
    };
    const axes = [
      { title: "Q1 串并价值", chart: "串并价值 " + short.q1,
        level: q1[L.q1.level] || L.q1.level, q: L.q1, v: q1Score, deg: -90 },
      { title: "Q2 危害性", chart: "危害性 " + short.q2,
        level: q2[L.q2.level] || L.q2.level, q: L.q2, v: q2Score, deg: 0 },
      { title: "Q3 可管控性", chart: "可管控 " + short.q3,
        level: q3[L.q3.level] || L.q3.level, q: L.q3, v: q3Score, deg: 90 },
      { title: "Q4 时效性", chart: "时效 " + short.q4,
        level: q4[L.q4.level] || L.q4.level, q: L.q4, v: q4Score, deg: 180 },
    ];
    const cx = 120, cy = 120, R = 74;
    const pt = function (v, deg) {
      const rad = deg * Math.PI / 180;
      const r = R * v / 3;
      return [cx + r * Math.cos(rad), cy + r * Math.sin(rad)];
    };
    const ring = function (n) {
      return [0, 90, 180, 270].map(function (d) {
        const p = pt(n, d - 90); return p[0] + "," + p[1];
      }).join(" ");
    };
    const shape = axes.map(function (a) {
      const p = pt(a.v, a.deg); return p[0] + "," + p[1];
    }).join(" ");
    const grid = [1, 2, 3].map(function (n) {
      return '<polygon class="psn-radar-grid" points="' + ring(n) + '"></polygon>';
    }).join("");
    const spokes = axes.map(function (a) {
      const p = pt(3, a.deg);
      return '<line class="psn-radar-spoke" x1="' + cx + '" y1="' + cy +
        '" x2="' + p[0] + '" y2="' + p[1] + '"></line>';
    }).join("");
    const labels = axes.map(function (a) {
      const p = pt(3, a.deg);
      let x = p[0], y = p[1], anchor = "middle";
      if (a.deg === 0) { x += 12; anchor = "start"; }
      if (a.deg === 90) { y += 14; }
      if (a.deg === 180) { x -= 12; anchor = "end"; }
      if (a.deg === -90) { y -= 8; }
      return '<text class="psn-radar-label" x="' + x + '" y="' + y +
        '" text-anchor="' + anchor + '">' + esc(a.chart) + "</text>";
    }).join("");
    const dots = axes.map(function (a) {
      const p = pt(a.v, a.deg);
      return '<circle class="psn-radar-dot" cx="' + p[0] + '" cy="' + p[1] +
        '" r="2.6"></circle>';
    }).join("");
    const legend = axes.map(function (a) {
      return '<div class="psn-q-row"><div class="psn-q-row-hd"><b>' +
        esc(a.title) + "</b><span>" + esc(a.level) + "</span></div>" +
        reasons(a.q) + "</div>";
    }).join("");
    const judged = L.judged_at
      ? "判定于 " + (fmtISO(L.judged_at) || "—") : "";
    const snap = L.snapshot_at
      ? "串并数据截至 " + (fmtISO(L.snapshot_at) || "—") : "";
    const chain = [statusText, L.q1.level, q2[L.q2.level] || L.q2.level,
                   q3[L.q3.level] || L.q3.level,
                   q4[L.q4.level] || L.q4.level];
    return '<div class="psn-verdict-chain">' + chain.map(function (x) {
        return "<span>" + esc(x) + "</span>";
      }).join("<i>/</i>") + "</div>" +
      '<div class="psn-listing-meta">' + esc(judged) +
      (judged && snap ? " · " : "") + esc(snap) + "</div>" +
      '<div class="psn-radar-wrap">' +
        '<svg class="psn-radar status-' + esc(statusCls) + '" viewBox="-24 -10 288 264" ' +
          'role="img" aria-label="四问列管判定坐标系">' + grid + spokes +
          '<polygon class="psn-radar-shape" points="' + shape + '"></polygon>' +
          dots + labels + "</svg>" +
        '<div class="psn-q-legend">' + legend + "</div>" +
      "</div>";
  }

  function psnPaintDetail(data) {
    const box = document.getElementById("psnDetail");
    if (!box) return;
    if (!data || !data.person) {
      psnState.person = null;
      box.innerHTML = '<div class="empty">选择左侧人员查看档案</div>';
      return;
    }
    const p = data.person;
    psnState.person = p;
    const listingStatus = psnListingStatus(p);
    const roles = (p.role_flags || []).map(psnRoleText).join(" · ");
    const kv = [
      ["性别", p.gender === 1 ? "男" : p.gender === 2 ? "女" : "—"],
      ["出生", p.birth || "—"],
      ["籍贯", p.native_place || "—"],
      ["当前地址", p.current_address || "—"],
      ["职业", p.occupation || "—"],
      ["行业", p.industry || "—"],
      ["工作状态", p.work_status || "—"],
      ["家庭状态", p.family_status || "—"],
      ["前科", p.prior_record === 1 ? "有" : p.prior_record === 0 ? "无" : "未知"],
      ["涉案起数", Number(p.case_count || 0) + " 起"],
      ["最近涉案", fmtISO(p.last_case_time) || "—"],
    ];
    const cases = (data.cases || []).map(function (c) {
      const cluBtn = c.case_id
        ? '<button type="button" class="btn sm" data-psn-case-open="' +
          esc(c.case_id) + '">串并</button>' : "";
      return '<div class="psn-case"><span class="psn-case-time">' +
        (fmtISO(c.case_time) || "—") + "</span>" +
        '<span class="psn-case-name">' + esc(c.case_name || c.case_id) + "</span>" +
        '<span class="psn-case-meta">' + esc(psnRoleText(c.role)) + " · " +
        esc(c.case_type || "类型未知") + " · " + esc(c.district || "辖区未知") +
        " · " + esc(psnMoney(c.amount)) + "</span>" + cluBtn +
        "</div>";
    }).join("") || '<div class="empty">没有关联案件</div>';
    const kindLabel = { id_card: "身份证", phone: "手机号", account: "账户",
                        card: "银行卡", device: "设备" };
    const identGroups = { id_card: [], phone: [], account: [], device: [],
                          card: [] };
    (data.identifiers || []).forEach(function (i) {
      const group = identGroups[i.kind];
      if (group) group.push(String(i.mask || "—"));
    });
    const maskId = p.id_card_mask || identGroups.id_card[0] || "—";
    const maskPhones = identGroups.phone.join("、") || "—";
    const maskOthers = ["account", "device", "card"].map(function (k) {
      return identGroups[k].length
        ? kindLabel[k] + " " + identGroups[k].join("、") : "";
    }).filter(Boolean).join(" · ") || "—";
    const relations = (data.relations || []).map(function (r) {
      return '<div class="psn-rel"><b>' + esc(r.name || "未具名") + "</b>" +
        '<span>' + esc(r.relation_type || "关系") + " · 置信 " +
        Math.round(Number(r.confidence || 0) * 100) + "%</span></div>";
    }).join("") || '<div class="empty">没有已解析的关系</div>';
    const signals = (p.risk_signals || []).map(function (s) {
      return '<div class="psn-signal ' + esc(s.severity || "info") + '">' +
        '<b>' + esc(s.label || s.key || "信号") + "</b>" +
        '<span>' + esc(s.reason || "规则命中") + "</span></div>";
    }).join("") || '<div class="empty">没有自动风险信号</div>';
    const hitRows = (data.control_hits || []).map(function (h) {
      const at = fmtISO(h.last_seen_at || h.created_at) || "—";
      const owner = h.handled_by
        ? " · 处置人 " + h.handled_by
        : (h.assigned_to ? " · 指派 " + h.assigned_to : "");
      return '<div class="psn-hit-row"><div class="psn-hit-main"><b>' +
        esc(h.rule_name || "布控规则") + "</b><span>命中 " +
        Number(h.hit_count || 0) + " 次 · " + esc(at) + esc(owner) +
        (h.note ? " · " + esc(h.note) : "") + "</span></div>" +
        psnBadge(psnHitStatusText(h.status), "hit-" + esc(h.status || "new")) +
        "</div>";
    }).join("") || '<div class="empty">暂无布控命中；命中数据接入后在此显示。</div>';
    // 关注态变更属于操作日志，已经合进「人员动态」时间线；⛔ 不再塞进布控记录。
    const watch = p.watch_status || "none";
    const banIcon = '<svg viewBox="0 0 12 12" width="13" height="13" ' +
      'aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6">' +
      '<circle cx="6" cy="6" r="4.6"></circle>' +
      '<line x1="2.8" y1="2.8" x2="9.2" y2="9.2"></line></svg>';
    const act = function (status, cls, label) {
      return '<button type="button" class="btn sm psn-act ' + cls +
        '" data-psn-watch="' + status + '">' +
        (cls === "psn-act-danger" ? banIcon : "") + label + "</button>";
    };
    const suspendBtn = watch === "suspended" ? "" :
      act("suspended", "psn-act-suspend", "挂起观察");
    const watchActions =
      (watch === "confirmed" && p.watch_expired
        ? act("confirmed", "psn-act-primary", "续控") +
          act("clear", "psn-act-clear", "撤控")
        : watch === "confirmed"
          ? act("clear", "psn-act-clear", "取消列管") + suspendBtn
          : watch === "excluded" || watch === "suspended"
            ? act("confirmed", "psn-act-primary", "确认列管") +
              act("clear", "psn-act-clear", "恢复四问判定")
            : act("confirmed", "psn-act-primary", "确认列管") + suspendBtn +
              act("excluded", "psn-act-danger", "排除"));
    const graphBtn = '<button type="button" class="btn sm psn-act psn-act-graph" ' +
      'data-psn-graph="1">带入研判图谱</button>';
    const termSelect = '<label class="psn-watch-term">期限 ' +
      '<select id="psnWatchTerm">' + [30, 90, 180, 365].map(function (d) {
        return '<option value="' + d + '"' +
          (d === 90 ? " selected" : "") + ">" + d + " 天</option>";
      }).join("") + "</select></label>";
    const listing0 = p.listing || {};
    const actionNote = watch === "confirmed"
      ? (p.watch_expired
        ? "列管已到期 · 请续控或撤控"
        : "列管中 · 处置记录已留痕")
      : watch === "suspended" ? "已挂起 · 待数据补全重判"
      : watch === "excluded" ? "已排除 · 可在已排除筛选恢复"
      : listing0.status === "listed" ? "建议确认列管"
      : listing0.status === "conditional" ? "值得关注 · 暂不具备身份锚点"
      : "四问未通过 · 暂不列管";
    const initial = String(p.name || "?").trim().slice(0, 1) || "?";

    box.innerHTML =
      '<div class="psn-person-card">' +
      '<div class="psn-profile-hd"><div class="psn-profile-id">' +
      '<span class="psn-avatar">' + esc(initial) + "</span>" +
      '<div class="psn-profile-main">' +
      '<div class="psn-name-line"><b>' + esc(p.name || "未具名") + "</b>" +
      '<span class="psn-name-role">' + esc(roles || "角色未知") +
      "</span></div>" +
      '<span class="psn-sub">涉案 ' + Number(p.case_count || 0) +
      " 起 · 风险信号 <span class=\"psn-risk-count\">" +
      (p.risk_signals || []).length + "</span> 项 · 最近涉案 " +
      (fmtISO(p.last_case_time) || "—") + "</span>" +
      '<div class="psn-person-tags">' +
      psnBadge(psnWatchText(watch), "watch-" + esc(watch)) +
      (p.watch_expired ? psnBadge("列管到期", "watch-expired") : "") +
      psnBadge(psnRiskText(p.risk_level), "risk-" + esc(p.risk_level || "none")) +
      psnTags(p.risk_tags) + "</div></div></div>" +
      (watch === "confirmed"
        ? '<span class="psn-seal listed">已列管<span>ENLISTED</span></span>'
        : watch === "suspended"
          ? '<span class="psn-seal suspended">已挂起<span>SUSPENDED</span></span>'
          : watch === "excluded"
            ? '<span class="psn-seal excluded">已排除<span>EXCLUDED</span></span>'
            : p.identity_status === "resolved"
              ? '<span class="psn-seal">已解析<span>PARSED</span></span>'
              : "") +
      "</div>" +
      '<div class="psn-watch-acts">' + watchActions + termSelect + graphBtn +
      '<span class="psn-actions-note">' + esc(actionNote) + "</span>" +
      (p.watch_valid_until
        ? '<span class="psn-watch-valid">期限至 ' +
          esc(fmtISO(p.watch_valid_until)) + "</span>" : "") +
      (p.watch_note ? '<span class="psn-watch-note">' + esc(p.watch_note) +
        "</span>" : "") + "</div>" +
      '<div class="psn-kv">' + (function () {
        const cells = kv.map(function (pair) {
          return '<span><em>' + esc(pair[0]) + "</em>" + esc(pair[1]) + "</span>";
        });
        cells.push(
          '<span><em>身份证</em><b id="psnPlainIdCard">' + esc(maskId) + "</b></span>",
          '<span class="psn-kv-span2"><em>手机号</em><b id="psnPlainPhones">' +
          esc(maskPhones) + "</b></span>",
          '<span class="psn-kv-span2 psn-kv-others"><em>其他标识</em>' +
          '<b id="psnPlainOthers">' + esc(maskOthers) + "</b></span>");
        const rows = [];
        for (let i = 0; i < cells.length; i += 4) {
          rows.push('<div class="psn-kv-row">' +
            cells.slice(i, i + 4).join("") + "</div>");
        }
        return rows.join("");
      })() + "</div></div>" +
      '<div class="psn-sec psn-sec-key"><h4>列管判定（四问）' +
      (listingStatus.text
        ? '<span class="psn-listing-chip ' + esc(listingStatus.cls) + '">' +
          esc(listingStatus.text) + "</span>" : "") +
      '<button type="button" class="btn sm psn-h4-act" ' +
      'data-psn-rejudge="1">重新判定</button>' +
      "</h4>" + psnListingBlock(p) + "</div>" +
      ((p.role_flags || []).indexOf("victim") >= 0
        ? '<div class="psn-sec"><h4>受害人保护</h4>' +
          psnVictimBlock(p, data.victim_watch_history) + "</div>" : "") +
      '<div class="psn-detail-duo">' +
      '<div class="psn-sec"><h4>风险信号（规则可解释）</h4>' + signals + "</div>" +
      '<div class="psn-sec"><h4>人员动态</h4>' + psnTimeline(data) + "</div>" +
      "</div>" +
      '<div class="psn-sec"><h4>布控命中记录' +
      '<button type="button" class="btn sm psn-h4-act" ' +
      'data-psn-control="1">布控规则</button></h4>' +
      '<div class="psn-sec-paper">' + hitRows + "</div></div>" +
      '<div class="psn-sec"><h4>涉案历史</h4>' + cases +
      '<div class="psn-note" id="psnCaseHint"></div></div>' +
      '<div class="psn-sec"><h4>关系</h4>' + relations + "</div>";
    // 内网研判客户要直接看明文：详情打开即现取，不再有「标识」折叠模块。
    loadPlainIdentifiers(p.id);
  }

  async function loadPersonDetail(pid) {
    const ds = psnState.dsId;
    if (!ds || !pid) return;
    psnState.selected = pid;
    psnState.plain = {};
    psnPaintList();
    const r = await fetchSafe("/api/v1/investigation/personnel/" +
      encodeURIComponent(pid) + "?datasource_id=" + encodeURIComponent(ds));
    if (!r.ok) {
      const box = document.getElementById("psnDetail");
      if (box) box.innerHTML = '<div class="empty">读取人员档案失败：' +
        esc(r.error || "未知错误") + "</div>";
      return;
    }
    psnPaintDetail(r.data);
  }

  async function loadPlainIdentifiers(pid) {
    const ds = psnState.dsId;
    if (!ds || !pid) return;
    const roles = (psnState.person && psnState.person.role_flags) || [];
    // 纯受害人：空间关掉受害人明文时不再请求 reveal；双角色按嫌疑人放行。
    if (FW.personnelVictimRawDefault === false
        && roles.indexOf("victim") >= 0
        && roles.indexOf("suspect") < 0) return;
    const r = await fetchSafe("/api/v1/investigation/personnel/" +
      encodeURIComponent(pid) + "/identifiers/reveal?datasource_id=" +
      encodeURIComponent(ds));
    if (!r.ok || psnState.selected !== pid) return;
    const items = (r.data || {}).items || [];
    const groups = { id_card: [], phone: [], account: [], device: [], card: [] };
    items.forEach(function (x) {
      if (groups[x.kind]) groups[x.kind].push(String(x.value || ""));
    });
    psnState.plain = groups;
    const put = function (id, text) {
      const el = document.getElementById(id);
      if (el && text) el.textContent = text;
    };
    put("psnPlainIdCard", groups.id_card.join("、"));
    put("psnPlainPhones", groups.phone.join("、"));
    put("psnPlainOthers", [
      groups.account.length ? "账户 " + groups.account.join("、") : "",
      groups.device.length ? "设备 " + groups.device.join("、") : "",
      groups.card.length ? "银行卡 " + groups.card.join("、") : "",
    ].filter(Boolean).join(" · "));
  }

  async function setVictimWatch(pid, status) {
    const ds = psnState.dsId;
    if (!ds || !pid || !status) return;
    const r = await putSafe("/api/v1/investigation/personnel/" +
      encodeURIComponent(pid) + "/victim-watch", {
      datasource_id: ds, status: status,
    });
    if (!r.ok) {
      psnMsg("更新受害人保护态失败：" + (r.error || "未知错误"), true);
      return;
    }
    await loadPersonList();
    await loadPersonDetail(pid);
  }

  async function setPersonWatch(pid, status) {
    const ds = psnState.dsId;
    if (!ds || !pid || !status) return;
    const termEl = document.getElementById("psnWatchTerm");
    const days = termEl ? Number(termEl.value || 90) : 90;
    const r = await putSafe("/api/v1/investigation/personnel/" +
      encodeURIComponent(pid) + "/watch", {
      datasource_id: ds, status: status, days: days,
    });
    if (!r.ok) {
      psnMsg("更新重点人员状态失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnMsg("已更新为「" + psnWatchText(r.data && r.data.watch_status) + "」。", false);
    await loadPersonList();
    await loadPersonDetail(pid);
  }

  async function rejudgePerson(pid) {
    const ds = psnState.dsId;
    if (!ds || !pid) return;
    psnMsg("正在重新判定…");
    const r = await postSafe("/api/v1/investigation/personnel/" +
      encodeURIComponent(pid) + "/rejudge", {datasource_id: ds});
    if (!r.ok) {
      psnMsg("重新判定失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnMsg("已重新判定：四问结果与保护建议已刷新。", false);
    await loadPersonList();
    await loadPersonDetail(pid);
  }

  async function rejudgeBatch() {
    const ds = psnState.dsId;
    if (!ds) return;
    psnMsg("正在重判挂起名单…");
    const r = await postSafe(
      "/api/v1/investigation/personnel/rejudge-batch", {datasource_id: ds});
    if (!r.ok) {
      psnMsg("批量重判失败：" + (r.error || "未知错误"), true);
      return;
    }
    const d = r.data || {};
    psnMsg("已重判 " + Number(d.rejudged || 0) + " 人：" +
      Number(d.listed || 0) + " 人转列管，仍暂不具备 " +
      Number(d.conditional || 0) + " 人。", false);
    await loadPersonList();
    if (psnState.selected) await loadPersonDetail(psnState.selected);
  }

  async function snapshotCenters() {
    const ds = psnState.dsId;
    if (!ds) return;
    psnMsg("正在回填串并快照簇心…");
    const r = await postSafe(
      "/api/v1/investigation/personnel/snapshot-centers", {datasource_id: ds});
    if (!r.ok) {
      psnMsg("回填快照簇心失败：" + (r.error || "未知错误"), true);
      return;
    }
    const d = r.data || {};
    psnMsg("已回填 " + Number(d.clusters || 0) + " 个簇心；重判 " +
      Number((d.rejudge || {}).rejudged || 0) + " 人。", false);
    await loadPersonList();
    if (psnState.selected) await loadPersonDetail(psnState.selected);
  }

  function personnelExport(mode) {
    const ds = psnState.dsId;
    if (!ds) return;
    window.location.href = "/api/v1/investigation/personnel/export?datasource_id=" +
      encodeURIComponent(ds) + "&mode=" + encodeURIComponent(mode || "masked");
  }

  async function loadPersonSyncState() {
    const ds = psnState.dsId;
    const el = document.getElementById("psnSync");
    if (!ds || !el) return;
    const r = await fetchSafe("/api/v1/investigation/personnel/sync-state?datasource_id=" +
      encodeURIComponent(ds));
    if (!r.ok) {
      const why = String(r.error || "未知错误");
      // 404 = 这条新接口没注册（服务还是旧进程），⛔ 不是索引状态坏了。
      el.textContent = /404/.test(why)
        ? "索引状态接口未注册：请重启 :8000 加载新代码后刷新。"
        : "索引状态读取失败：" + why;
      el.className = "psn-note err";
      return;
    }
    const d = r.data || {};
    const checked = d.checked_at ? fmtISO(d.checked_at) : "—";
    const rebuilt = d.rebuilt_at ? fmtISO(d.rebuilt_at) : "—";
    el.textContent = "索引状态：上次检测 " + checked + " · 上次重建 " +
      rebuilt + (d.error ? " · 错误：" + d.error : "");
    el.className = "psn-note" + (d.error ? " err" : "");
  }

  function psnFilterValue(id) {
    const box = document.getElementById(id);
    const on = box ? box.querySelector(".psn-pill.on") : null;
    return on ? String(on.getAttribute("data-value") || "") : "";
  }

  function psnMatchState(item, state) {
    if (!state) return true;
    if (state === "expired") return !!item.watch_expired;
    if (state === "conditional") {
      return item.watch_status === "none"
        && item.listing_status === "conditional";
    }
    if (state === "none") {
      return item.watch_status === "none"
        && item.listing_status !== "conditional";
    }
    if (state === "repeat_victim") {
      return Number(((item.victim_listing || {})
        .victim_case_count) || 0) >= 2;
    }
    if (state === "v_due") return !!item.victim_follow_up_due;
    if (state === "v_pending") {
      return item.victim_watch_status === "pending"
        || (!item.victim_watch_status
            && ["urgent", "watch"].indexOf(
              (item.victim_listing || {}).status) >= 0);
    }
    if (state.indexOf("v_") === 0) {
      return item.victim_watch_status === state.slice(2);
    }
    return item.watch_status === state;
  }

  function psnRecentMatch(item, days) {
    if (!days) return true;
    const t = Date.parse(item.last_case_time || "");
    if (!t) return false;
    return t >= Date.now() - Number(days) * 86400000;
  }

  async function loadPersonList() {
    const ds = psnState.dsId;
    if (!ds) return;
    psnMsg("正在读取人员索引…");
    const searchEl = document.getElementById("psnSearch");
    const params = new URLSearchParams({
      datasource_id: ds,
      query: String(searchEl && searchEl.value || "").trim(),
      role: psnFilterValue("psnRole"),
      state: psnFilterValue("psnState"),
      risk: psnFilterValue("psnRisk"),
      q1: psnFilterValue("psnQ1"),
      q2: psnFilterValue("psnQ2"),
      recent_days: psnFilterValue("psnRecent") || "0",
      hit: psnFilterValue("psnHit"),
      limit: "200",
    });
    const r = await fetchSafe("/api/v1/investigation/personnel?" + params.toString());
    if (!r.ok) {
      psnMsg("读取人员索引失败：" + (r.error || "未知错误"), true);
      const list = document.getElementById("psnList");
      if (list) list.innerHTML = '<div class="empty">读取失败，原因见上方。</div>';
      return;
    }
    const d = r.data || {};
    const stateFilter = psnFilterValue("psnState");
    const riskFilter = psnFilterValue("psnRisk");
    const q1Filter = psnFilterValue("psnQ1");
    const q2Filter = psnFilterValue("psnQ2");
    const recentFilter = Number(psnFilterValue("psnRecent") || 0);
    const hitFilter = psnFilterValue("psnHit");
    // 前端再兜一次：服务端若还是旧进程，会忽略新增的 state/risk/q1/recent/hit
    // 参数，但只要列表拿到了全量 200 条，这里仍能让筛选立刻生效。
    psnState.items = (Array.isArray(d.items) ? d.items : [])
      .filter(function (x) { return psnMatchState(x, stateFilter); })
      .filter(function (x) { return !riskFilter || x.risk_level === riskFilter; })
      .filter(function (x) {
        return !q1Filter
          || (((x.listing || {}).q1 || {}).level === q1Filter);
      })
      .filter(function (x) {
        return !q2Filter
          || (((x.listing || {}).q2 || {}).level === q2Filter);
      })
      .filter(function (x) { return psnRecentMatch(x, recentFilter); })
      .filter(function (x) {
        if (!hitFilter) return true;
        if (hitFilter === "any") return Number(x.hit_count || 0) > 0;
        if (hitFilter === "open") return Number(x.hit_open_count || 0) > 0;
        return (x.hit_statuses || []).indexOf(hitFilter) >= 0;
      });
    const s = d.summary || {};
    const meta = document.getElementById("psnMeta");
    if (meta) {
      meta.textContent = "共 " + Number(s.total || 0) + " 人（已解析 " +
        Number(s.resolved || 0) + " / 待核 " + Number(s.candidate || 0) +
        "）· 待确认 " + Number(s.watch_candidate || 0) + " · 已列管 " +
        Number(s.watch_confirmed || 0) + " · 挂起 " +
        Number(s.held || 0) + " · 到期 " + Number(s.watch_expired || 0) +
        " · 命中待处置 " + Number(s.hit_open_people || 0) +
        " · 已排除 " + Number(s.watch_excluded || 0) + " · 暂缓 " +
        Number(s.deferred || 0) + "。点选人员查看右侧一人一档。";
    }
    const count = document.getElementById("psnCount");
    if (count) count.textContent = "显示 " + psnState.items.length + " 人";
    const rowsMeta = document.getElementById("psnRowsMeta");
    if (rowsMeta) {
      rowsMeta.innerHTML = "按最近涉案时间排序 · 已解析 <b>" +
        Number(s.resolved || 0) + "</b> / 待核 " +
        Number(s.candidate || 0);
    }
    const kpiTotal = document.getElementById("psnKpiTotal");
    const kpiWatch = document.getElementById("psnKpiWatch");
    const kpiCand = document.getElementById("psnKpiCand");
    const kpiCond = document.getElementById("psnKpiCond");
    if (kpiTotal) kpiTotal.textContent = String(Number(s.total || 0));
    if (kpiCand) kpiCand.textContent = String(Number(s.watch_candidate || 0));
    if (kpiWatch) kpiWatch.textContent = String(Number(s.watch_confirmed || 0));
    if (kpiCond) kpiCond.textContent = String(Number(s.held || 0));
    psnMsg(psnState.items.length
      ? "已默认打开第一人；点左侧切换人员，证件/手机号默认脱敏。"
      : "还没有人员索引，点「更多 → 全量重建」。",
      false);
    psnPaintList();
    // 分析页下钻：目标人可能不在当前筛选/前 200 条里，仍直接开档；
    // ⛔ 不要在这里回落到第一人，否则点谁都是别人。
    const pendingPerson = psnState.pendingPerson || "";
    psnState.pendingPerson = "";
    if (pendingPerson) {
      psnState.selected = pendingPerson;
      psnPaintList();
      await loadPersonDetail(pendingPerson);
      return;
    }
    if (psnState.selected && !psnState.items.some(function (x) {
      return x.id === psnState.selected;
    })) {
      psnState.selected = "";
      psnPaintDetail(null);
    }
    // 默认直接打开第一个人，右上不空着；筛选后原选中不在结果里也回落到第一个。
    if (!psnState.selected && psnState.items.length) {
      await loadPersonDetail(psnState.items[0].id);
    }
  }

  function psnPaintProfile(d) {
    const box = document.getElementById("psnProfileBox");
    if (!box) return;
    const tables = Array.isArray(d && d.tables) ? d.tables : [];
    const interesting = ["id_card", "phone", "birth", "gender",
                         "prior_record", "occupation", "address",
                         "current_address", "account_no", "imei", "card_no"];
    const rows = tables.map(function (t) {
      if (!t.available) {
        return '<div class="psn-prof-row off"><b>' + esc(t.table) +
          '</b><span>表不存在/不可见</span></div>';
      }
      const fields = t.fields || {};
      const bits = interesting.filter(function (k) {
        return fields[k];
      }).slice(0, 6).map(function (k) {
        return k + " " + Math.round(Number(fields[k].rate || 0) * 100) + "%";
      });
      return '<div class="psn-prof-row"><b>' + esc(t.table) + "</b>" +
        "<span>" + Number(t.rows || 0) + " 行</span>" +
        "<span>" + esc(bits.join(" · ") || "没有关键列") + "</span>" +
        (t.missing && t.missing.length
          ? '<span class="psn-prof-missing">缺 ' + esc(t.missing.slice(0, 5).join("、")) +
            (t.missing.length > 5 ? "…" : "") + "</span>" : "") + "</div>";
    }).join("");
    const cross = d && d.cross_case_id_cards || {};
    box.innerHTML = '<div class="psn-profile"><div class="psn-prof-data-hd">' +
      "<b>数据体检（只读）</b>" +
      '<div class="psn-prof-hd-right"><span>跨案身份证：嫌疑人 ' +
      Number(cross.case_suspect || 0) + " · 受害人 " +
      Number(cross.case_victim || 0) + "</span>" +
      '<button type="button" class="psn-prof-close" data-psn-profile-close="1" ' +
      'aria-label="关闭数据体检" title="关闭">×</button></div></div>' + rows +
      ((d && d.warnings && d.warnings.length)
        ? '<div class="psn-prof-warn">' + d.warnings.map(function (w) {
            return "<div>" + esc(w) + "</div>";
          }).join("") + "</div>" : "") + "</div>";
  }

  async function loadPersonProfile() {
    const ds = psnState.dsId;
    if (!ds) return;
    psnMsg("正在做只读数据体检…");
    const r = await fetchSafe("/api/v1/investigation/personnel/data-profile?datasource_id=" +
      encodeURIComponent(ds));
    if (!r.ok) {
      psnMsg("数据体检失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnPaintProfile(r.data);
    psnMsg("数据体检完成；只读，不写客户库。", false);
  }

  async function refreshPersonIndex() {
    const ds = psnState.dsId;
    if (!ds) return;
    psnMsg("正在检测客户库是否有新案/改动…");
    const r = await postSafe("/api/v1/investigation/personnel/refresh",
                             { datasource_id: ds });
    if (!r.ok) {
      psnMsg("检测刷新失败：" + (r.error || "未知错误"), true);
      return;
    }
    const d = r.data || {};
    if (!d.changed) {
      psnMsg("客户库没有新变化，已跳过重建。", false);
      return;
    }
    const c = d.control || {};
    psnMsg("检测到变化，人员索引已重建；布控新命中 " +
      Number(c.new || 0) + " 条" +
      (d.control_error ? "；布控评估失败：" + d.control_error : "") + "。",
      !!d.control_error);
    await loadPersonList();
    await loadPersonSyncState();
    await loadHitKpi();
  }

  async function rebuildPersonIndex() {
    const ds = psnState.dsId;
    if (!ds) return;
    if (!window.confirm("将从客户库重建本数据源的人员主索引（派生表，不会修改客户库）。继续？")) {
      return;
    }
    psnMsg("正在重建人员索引（读案件/嫌疑人/受害人并归并，可能需要一会儿）…");
    const r = await postSafe("/api/v1/investigation/personnel/rebuild",
                             { datasource_id: ds });
    if (!r.ok) {
      psnMsg("重建失败：" + (r.error || "未知错误"), true);
      return;
    }
    const d = r.data || {};
    const c = d.control || {};
    psnMsg("重建完成：人员 " + Number(d.persons || 0) + " 个 · 关联 " +
      Number(d.links || 0) + " 条 · 标识 " + Number(d.identifiers || 0) +
      " 个 · 关系 " + Number(d.relations || 0) + " 条；布控新命中 " +
      Number(c.new || 0) + " 条" +
      (d.control_error ? "；布控评估失败：" + d.control_error : "") + "。",
      !!d.control_error);
    await loadPersonList();
    await loadPersonSyncState();
    await loadHitKpi();
  }

  function psnSetTab(name, focus) {
    const valid = ["people", "merge", "rules", "hits"].indexOf(name) >= 0
      ? name : "people";
    document.querySelectorAll("[data-psn-tab]").forEach(function (btn) {
      const on = btn.getAttribute("data-psn-tab") === valid;
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-selected", String(on));
      if (on && focus) btn.focus();
    });
    document.querySelectorAll("[data-psn-pane]").forEach(function (pane) {
      pane.hidden = pane.getAttribute("data-psn-pane") !== valid;
    });
    if (valid === "merge") loadPersonCandidates();
    if (valid === "rules") loadControlRules();
    if (valid === "hits") loadControlHits();
  }

  function psnCandMsg(text, err) {
    const el = document.getElementById("psnCandMsg");
    if (!el) return;
    el.textContent = text || "";
    el.className = "psn-note" + (err ? " err" : "");
  }

  function psnOverrideMsg(text, err) {
    const el = document.getElementById("psnOverrideMsg");
    if (!el) return;
    el.textContent = text || "";
    el.className = "psn-note" + (err ? " err" : "");
  }

  function psnPaintOverrides(d) {
    const list = document.getElementById("psnOverrideList");
    if (!list) return;
    const items = Array.isArray(d.items) ? d.items : [];
    if (!items.length) {
      list.innerHTML = "";
      psnOverrideMsg("", false);
      return;
    }
    psnOverrideMsg("已有人工合并/拆分；误操作可在这里撤销。", false);
    list.innerHTML = '<div class="psn-sec"><h4>人工覆盖</h4>' +
      items.map(function (o) {
        const what = o.kind === "merge"
          ? "合并：" + (o.source_name || o.source_person_id) + " → " +
            (o.target_name || o.target_person_id)
          : "拆分：" + (o.source_table || "") + ":" + (o.source_id || "") +
            " → " + (o.target_name || o.target_person_id);
        return '<div class="psn-override"><span>' + esc(what) + "</span>" +
          '<button type="button" class="btn sm" data-psn-override-del="' +
          esc(o.id) + '">撤销</button></div>';
      }).join("") + "</div>";
  }

  async function deletePersonOverride(overrideId) {
    const ds = psnState.dsId;
    if (!ds || !overrideId) return;
    if (!window.confirm("撤销这条人工合并/拆分并重建人员索引？")) return;
    const r = await delSafe("/api/v1/investigation/personnel/overrides/" +
      encodeURIComponent(overrideId) + "?datasource_id=" +
      encodeURIComponent(ds));
    if (!r.ok) {
      psnOverrideMsg("撤销失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnOverrideMsg("已撤销并重建人员索引。", false);
    await loadPersonCandidates();
    await loadPersonList();
  }

  function psnPaintCandidates(d) {
    const list = document.getElementById("psnCandList");
    if (!list) return;
    const items = Array.isArray(d.items) ? d.items : [];
    if (!items.length) {
      list.innerHTML = '<div class="empty">没有身份待核人员。</div>';
      return;
    }
    list.innerHTML = items.map(function (item) {
      const p = item.person || {};
      const suggestions = (item.suggestions || []).map(function (s) {
        const reasons = (s.reasons || []).map(function (r) {
          return psnTag(({ phone: "同手机号", account: "同账户",
                           device: "同设备", card: "同卡号",
                           nbg: "同姓名+出生+性别" })[r.kind] || r.kind);
        }).join("");
        return '<div class="psn-suggest"><div><b>' + esc(s.name || "未具名") +
          "</b> <span>" + esc(s.id_card_mask || "证件未登记") + " · " +
          Number(s.case_count || 0) + " 起</span>" +
          '<div class="psn-hit-signals">' + reasons + "</div></div>" +
          '<div class="psn-suggest-acts">' +
          '<button type="button" class="btn sm" data-psn-merge-source="' +
          esc(p.id) + '" data-psn-merge-target="' + esc(s.person_id) +
          '">合并到该人</button>' +
          '<button type="button" class="btn sm" data-psn-dismiss-source="' +
          esc(p.id) + '" data-psn-dismiss-target="' + esc(s.person_id) +
          '">不是同一人</button></div></div>';
      }).join("") || '<div class="empty">暂无自动建议；可在详情里拆分来源行。</div>';
      return '<div class="psn-cand"><div class="psn-cand-hd"><b>' +
        esc(p.name || "未具名") + "</b><span>" +
        esc(p.id_card_mask || "证件未登记") + " · " +
        Number(p.case_count || 0) + " 起 · " +
        esc(psnStatusText(p.identity_status)) + "</span></div>" +
        suggestions + "</div>";
    }).join("");
  }

  async function loadPersonCandidates() {
    const ds = psnState.dsId;
    if (!ds) return;
    psnCandMsg("正在读取身份待核人员…");
    const r = await fetchSafe("/api/v1/investigation/personnel/candidates?datasource_id=" +
      encodeURIComponent(ds));
    if (!r.ok) {
      psnCandMsg("读取待核人员失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnCandMsg("合并会移动来源行并重建索引；建议只作为人工判断依据。", false);
    psnPaintCandidates(r.data || {});
    const or = await fetchSafe("/api/v1/investigation/personnel/overrides?datasource_id=" +
      encodeURIComponent(ds));
    if (or.ok) psnPaintOverrides(or.data || {});
    else psnOverrideMsg("读取人工覆盖失败：" + (or.error || "未知错误"), true);
  }

  async function dismissCandidate(sourceId, targetId) {
    const ds = psnState.dsId;
    if (!ds || !sourceId || !targetId) return;
    const r = await postSafe(
      "/api/v1/investigation/personnel/candidates/dismiss", {
        datasource_id: ds, person_id: sourceId,
        candidate_person_id: targetId,
      });
    if (!r.ok) {
      psnCandMsg("标记失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnCandMsg("已标记不是同一人；这对组合不再推荐。", false);
    await loadPersonCandidates();
  }

  async function mergeCandidate(sourceId, targetId) {
    const ds = psnState.dsId;
    if (!ds || !sourceId || !targetId) return;
    if (!window.confirm("把「" + sourceId + "」合并到「" + targetId +
                        "」？合并后来源人员会消失。")) return;
    const r = await postSafe("/api/v1/investigation/personnel/" +
      encodeURIComponent(sourceId) + "/merge", {
      datasource_id: ds, target_person_id: targetId,
    });
    if (!r.ok) {
      psnCandMsg("合并失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnCandMsg("合并完成，人员索引已重建。", false);
    await loadPersonCandidates();
    await loadPersonList();
  }

  async function splitPersonRow(personId, sourceTable, sourceId) {
    const ds = psnState.dsId;
    if (!ds || !personId || !sourceTable || !sourceId) return;
    if (!window.confirm("把这条来源行从当前人员拆成新人员？")) return;
    const r = await postSafe("/api/v1/investigation/personnel/" +
      encodeURIComponent(personId) + "/split", {
      datasource_id: ds, source_table: sourceTable, source_id: sourceId,
    });
    if (!r.ok) {
      psnMsg("拆分失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnMsg("已拆分为新人员：" + String((r.data || {}).new_person_id || ""), false);
    await loadPersonList();
    await loadPersonDetail(personId);
  }

  let psnRuleState = { templates: [], items: [], signalOptions: [] };

  function psnIsAdmin() {
    return ["admin", "super_admin"].indexOf(String(FW.currentRole || "")) >= 0;
  }

  function psnApplyRole() {
    if (!FW.currentRole) return;   // 身份未读到：先保持可用，服务端仍会 403
    const admin = psnIsAdmin();
    const create = document.getElementById("psnRuleCreate");
    if (create) create.disabled = !admin;
    const rawExport = document.getElementById("psnExportRaw");
    if (rawExport) rawExport.disabled = !admin;
    document.querySelectorAll(
      "#psnRuleList [data-psn-rule-save], #psnRuleList [data-psn-rule-del], " +
      "#psnRuleList [data-psn-rule-toggle], " +
      "#psnRuleList [data-psn-rule-rollback]"
    ).forEach(function (el) { el.disabled = !admin; });
    if (!admin && document.getElementById("psnRuleMsg")) {
      psnRuleMsg("规则配置需管理员；当前为只读。", false);
    }
  }
  FW.applyPersonnelRole = psnApplyRole;

  function psnRuleMsg(text, err) {
    const el = document.getElementById("psnRuleMsg");
    if (!el) return;
    el.textContent = text || "";
    el.className = "psn-note" + (err ? " err" : "");
  }

  function psnHitMsg(text, err) {
    const el = document.getElementById("psnHitMsg");
    if (!el) return;
    el.textContent = text || "";
    el.className = "psn-note" + (err ? " err" : "");
  }

  function psnHitStatusText(status) {
    return ({ new: "新命中", acknowledged: "已签收",
              handled: "已处理", dismissed: "已排除" })[status] || status || "";
  }

  function psnPaintRules() {
    const list = document.getElementById("psnRuleList");
    if (!list) return;
    const items = psnRuleState.items || [];
    if (!items.length) {
      list.innerHTML = '<div class="empty">还没有布控规则；选一个模板后点「新建规则」。</div>';
      return;
    }
    list.innerHTML = items.map(function (r) {
      const cfg = r.config || {};
      const bits = [];
      if (cfg.signals) bits.push("信号：" + cfg.signals.join("、"));
      if (cfg.risk_levels) bits.push("风险：" + cfg.risk_levels.join("、"));
      if (cfg.min_case_count) bits.push("至少 " + cfg.min_case_count + " 起");
      if (cfg.watch_statuses) bits.push("关注态：" + cfg.watch_statuses.join("、"));
      const currentSignals = new Set(cfg.signals || []);
      const currentRisks = new Set(cfg.risk_levels || []);
      const signalChecks = (psnRuleState.signalOptions || []).map(function (s) {
        return '<label class="psn-check"><input type="checkbox" ' +
          'data-psn-rule-signal="' + esc(s.key) + '"' +
          (currentSignals.has(s.key) ? " checked" : "") + "> " +
          esc(s.label || s.key) + "</label>";
      }).join("");
      const riskChecks = ["high", "medium", "low"].map(function (level) {
        return '<label class="psn-check"><input type="checkbox" ' +
          'data-psn-rule-risk="' + level + '"' +
          (currentRisks.has(level) ? " checked" : "") + "> " +
          esc(psnRiskText(level)) + "</label>";
      }).join("");
      return '<div class="psn-rule-row' + (r.enabled ? "" : " off") +
        '" data-rule="' + esc(r.id) + '">' +
        '<div class="psn-rule-main"><b>' + esc(r.name) + "</b>" +
        '<span>' + esc(r.note || bits.join(" · ") || "规则条件") + "</span>" +
        '<span class="psn-rule-meta">冷却 ' + Number(r.cooldown_hours || 0) +
        " 小时 · 优先级 " + Number(r.priority || 0) +
        (cfg.exclusive ? " · 互斥" : "") + " · 累计命中 " +
        Number(r.hit_count || 0) + " 人 · 新 " +
        Number((r.hit_status_counts || {}).new || 0) + " / 处理 " +
        Number((r.hit_status_counts || {}).handled || 0) + " / 排除 " +
        Number((r.hit_status_counts || {}).dismissed || 0) + " · " +
        esc(bits.join(" · ") || "无额外条件") + "</span></div>" +
        '<div class="psn-rule-acts"><label class="psn-inline">' +
        '<input type="checkbox" data-psn-rule-toggle="1"' +
        (r.enabled ? " checked" : "") + "> 启用</label>" +
        '<button type="button" class="btn sm" data-psn-rule-del="1">删除</button>' +
        "</div>" +
        '<details class="psn-rule-edit"><summary>编辑条件</summary>' +
        '<div class="psn-rule-checks">' + signalChecks + "</div>" +
        '<div class="psn-rule-checks">' + riskChecks +
        '<label class="psn-inline">至少案件数 ' +
        '<input class="plan-input" type="number" min="0" max="9999" ' +
        'data-psn-rule-min value="' + Number(cfg.min_case_count || 0) +
        '"></label><label class="psn-inline">冷却小时 ' +
        '<input class="plan-input" type="number" min="0" max="720" ' +
        'data-psn-rule-cd value="' + Number(r.cooldown_hours || 0) +
        '"></label><label class="psn-inline">优先级 ' +
        '<input class="plan-input" type="number" min="0" max="9999" ' +
        'data-psn-rule-priority value="' + Number(r.priority || 0) +
        '"></label><label class="psn-check"><input type="checkbox" ' +
        'data-psn-rule-exclusive="1"' + (cfg.exclusive ? " checked" : "") +
        "> 互斥（只保留最高优先级的互斥命中）</label></div>" +
        '<div class="psn-rule-edit-acts">' +
        '<button type="button" class="btn sm" data-psn-rule-preview="1">' +
        "试跑</button>" +
        '<button type="button" class="btn sm" data-psn-rule-save="1">' +
        "保存条件</button></div></details>" +
        '<details class="psn-rule-history" data-rule-history="' + esc(r.id) +
        '"><summary>变更历史</summary><div class="psn-rule-history-body"></div>' +
        "</details></div>";
    }).join("");
  }

  async function loadControlRules() {
    const ds = psnState.dsId;
    if (!ds) return;
    psnRuleMsg("正在读取布控规则…");
    const r = await fetchSafe("/api/v1/investigation/control/rules?datasource_id=" +
      encodeURIComponent(ds));
    if (!r.ok) {
      psnRuleMsg("读取布控规则失败：" + (r.error || "未知错误"), true);
      return;
    }
    const d = r.data || {};
    psnRuleState.items = Array.isArray(d.items) ? d.items : [];
    psnRuleState.templates = Array.isArray(d.templates) ? d.templates : [];
    psnRuleState.signalOptions = Array.isArray(d.signal_options)
      ? d.signal_options : [];
    const sel = document.getElementById("psnRuleTemplate");
    if (sel) {
      const old = String(sel.value || "");
      sel.innerHTML = psnRuleState.templates.map(function (t) {
        return '<option value="' + esc(t.key) + '">' + esc(t.name) + "</option>";
      }).join("");
      if (Array.prototype.some.call(sel.options, function (o) {
        return o.value === old;
      })) sel.value = old;
    }
    psnRuleMsg(psnRuleState.items.length
      ? "规则只生成本页命中；⛔ 不会下发警综/卡口。"
      : "还没有规则；选模板后新建。", false);
    psnPaintRules();
    psnApplyRole();
  }

  async function createControlRule() {
    const ds = psnState.dsId;
    const tplEl = document.getElementById("psnRuleTemplate");
    const nameEl = document.getElementById("psnRuleName");
    const cdEl = document.getElementById("psnRuleCooldown");
    const prEl = document.getElementById("psnRulePriority");
    if (!ds || !tplEl || !tplEl.value) return;
    psnRuleMsg("正在新建规则…");
    const r = await postSafe("/api/v1/investigation/control/rules", {
      datasource_id: ds,
      template: String(tplEl.value || ""),
      name: String(nameEl && nameEl.value || "").trim(),
      cooldown_hours: Number(cdEl && cdEl.value || 24),
      priority: Number(prEl && prEl.value || 0),
    });
    if (!r.ok) {
      psnRuleMsg("新建规则失败：" + (r.error || "未知错误"), true);
      return;
    }
    if (nameEl) nameEl.value = "";
    psnRuleMsg("规则已创建；点「运行布控评估」生成命中。", false);
    await loadControlRules();
  }

  async function toggleControlRule(ruleId, enabled) {
    const ds = psnState.dsId;
    if (!ds || !ruleId) return;
    const r = await putSafe("/api/v1/investigation/control/rules/" +
      encodeURIComponent(ruleId), {
      datasource_id: ds, enabled: !!enabled,
    });
    if (!r.ok) {
      psnRuleMsg("更新规则失败：" + (r.error || "未知错误"), true);
      return;
    }
    await loadControlRules();
  }

  function psnRuleFormValues(row) {
    const values = function (attr) {
      return Array.prototype.map.call(
        row.querySelectorAll("[" + attr + "]:checked"),
        function (x) { return x.getAttribute(attr); });
    };
    const minEl = row.querySelector("[data-psn-rule-min]");
    const cdEl = row.querySelector("[data-psn-rule-cd]");
    const prEl = row.querySelector("[data-psn-rule-priority]");
    const exEl = row.querySelector("[data-psn-rule-exclusive]");
    return {
      signals: values("data-psn-rule-signal"),
      risk_levels: values("data-psn-rule-risk"),
      min_case_count: Number(minEl && minEl.value || 0),
      cooldown_hours: Number(cdEl && cdEl.value || 0),
      priority: Number(prEl && prEl.value || 0),
      exclusive: !!(exEl && exEl.checked),
    };
  }

  async function loadControlRuleHistory(details) {
    const ruleId = details ? details.getAttribute("data-rule-history") : "";
    const box = details ? details.querySelector(".psn-rule-history-body") : null;
    const ds = psnState.dsId;
    if (!ruleId || !box || !ds || details.dataset.loaded === "1") return;
    details.dataset.loaded = "1";
    box.innerHTML = '<div class="empty">正在读取变更历史…</div>';
    const r = await fetchSafe("/api/v1/investigation/control/rules/" +
      encodeURIComponent(ruleId) + "/history?datasource_id=" +
      encodeURIComponent(ds));
    if (!r.ok) {
      box.innerHTML = '<div class="empty">读取失败：' +
        esc(r.error || "未知错误") + "</div>";
      details.dataset.loaded = "";
      return;
    }
    const items = (r.data || {}).items || [];
    box.innerHTML = items.length ? items.map(function (x) {
      const label = ({ create: "创建", update: "修改", delete: "删除",
        rollback: "回滚" })[x.action] || x.action;
      return '<div class="psn-history-row"><b>' + esc(label) + "</b>" +
        '<span>' + fmtISO(x.created_at) + " · " +
        esc(x.changed_by || "") + "</span>" +
        '<button type="button" class="btn sm" data-psn-rule-rollback="' +
        esc(ruleId) + '" data-psn-rule-revision="' + esc(x.id) +
        '">回滚到此版本</button></div>';
    }).join("") : '<div class="empty">没有变更记录</div>';
    psnApplyRole();
  }

  async function rollbackControlRule(ruleId, revisionId) {
    const ds = psnState.dsId;
    if (!ds || !ruleId || !revisionId) return;
    if (!window.confirm("把规则回滚到这条历史版本？会新增一条回滚记录。")) return;
    const r = await postSafe("/api/v1/investigation/control/rules/" +
      encodeURIComponent(ruleId) + "/rollback", {
      datasource_id: ds, revision_id: revisionId,
    });
    if (!r.ok) {
      psnRuleMsg("回滚失败：" + (r.error || "未知错误"), true);
      return;
    }
    await loadControlRules();
    psnRuleMsg("规则已回滚；需要重新运行评估才会更新命中。", false);
  }

  async function previewControlRule(ruleId) {
    const ds = psnState.dsId;
    const row = document.querySelector('[data-rule="' + ruleId + '"]');
    if (!ds || !row) return;
    const form = psnRuleFormValues(row);
    psnRuleMsg("正在只读试跑…");
    const r = await postSafe("/api/v1/investigation/control/preview", {
      datasource_id: ds, signals: form.signals,
      risk_levels: form.risk_levels, min_case_count: form.min_case_count,
    });
    if (!r.ok) {
      psnRuleMsg("试跑失败：" + (r.error || "未知错误"), true);
      return;
    }
    const d = r.data || {};
    const names = (d.sample || []).map(function (x) {
      return x.name || x.id;
    }).slice(0, 5).join("、");
    psnRuleMsg("预计命中 " + Number(d.matched || 0) + " / " +
      Number(d.total || 0) + " 人" +
      (names ? "；样例：" + names : "") + "。", false);
  }

  async function saveControlRuleConditions(ruleId) {
    const ds = psnState.dsId;
    const row = document.querySelector('[data-rule="' + ruleId + '"]');
    if (!ds || !row) return;
    const values = function (attr) {
      return Array.prototype.map.call(
        row.querySelectorAll("[" + attr + "]:checked"),
        function (x) { return x.getAttribute(attr); });
    };
    const minEl = row.querySelector("[data-psn-rule-min]");
    const cdEl = row.querySelector("[data-psn-rule-cd]");
    const prEl = row.querySelector("[data-psn-rule-priority]");
    const r = await putSafe("/api/v1/investigation/control/rules/" +
      encodeURIComponent(ruleId), {
      datasource_id: ds,
      signals: values("data-psn-rule-signal"),
      risk_levels: values("data-psn-rule-risk"),
      min_case_count: Number(minEl && minEl.value || 0),
      cooldown_hours: Number(cdEl && cdEl.value || 0),
      priority: Number(prEl && prEl.value || 0),
      exclusive: !!row.querySelector("[data-psn-rule-exclusive]:checked"),
    });
    if (!r.ok) {
      psnRuleMsg("保存规则条件失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnRuleMsg("规则条件已保存；重新运行评估后生效。", false);
    await loadControlRules();
  }

  async function deleteControlRule(ruleId) {
    const ds = psnState.dsId;
    if (!ds || !ruleId) return;
    if (!window.confirm("删除这条布控规则？已产生的命中会保留为历史。")) return;
    const r = await delSafe("/api/v1/investigation/control/rules/" +
      encodeURIComponent(ruleId) + "?datasource_id=" + encodeURIComponent(ds));
    if (!r.ok) {
      psnRuleMsg("删除规则失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnRuleMsg("规则已删除。", false);
    await loadControlRules();
  }

  async function evaluateControlRules() {
    const ds = psnState.dsId;
    if (!ds) return;
    psnRuleMsg("正在按当前人员索引运行布控评估…");
    const r = await postSafe("/api/v1/investigation/control/evaluate",
                             { datasource_id: ds });
    if (!r.ok) {
      psnRuleMsg("布控评估失败：" + (r.error || "未知错误"), true);
      return;
    }
    const d = r.data || {};
    psnRuleMsg("评估完成：人员 " + Number(d.evaluated || 0) +
      " · 新命中 " + Number(d.new || 0) + " · 更新 " +
      Number(d.updated || 0) + " · 冷却跳过 " + Number(d.skipped || 0) + "。",
      false);
    await loadControlHits();
  }

  function psnPaintHits(d) {
    const list = document.getElementById("psnHitList");
    const meta = document.getElementById("psnHitMeta");
    if (!list) return;
    const items = Array.isArray(d.items) ? d.items : [];
    const s = d.summary || {};
    const ruleSel = document.getElementById("psnHitRule");
    if (ruleSel) {
      const old = String(ruleSel.value || "");
      const options = Array.isArray(d.rules) ? d.rules : [];
      ruleSel.innerHTML = '<option value="">全部规则</option>' +
        options.map(function (x) {
          return '<option value="' + esc(x.id) + '">' +
            esc(x.name || x.id) + "</option>";
        }).join("");
      ruleSel.value = options.some(function (x) {
        return String(x.id) === old;
      }) ? old : "";
    }
    const kpiHit = document.getElementById("psnKpiHit");
    if (kpiHit) {
      kpiHit.textContent = String(Number(s.new || 0) +
        Number(s.acknowledged || 0));
    }
    if (meta) {
      meta.textContent = "新 " + Number(s.new || 0) + " · 签收 " +
        Number(s.acknowledged || 0) + " · 已处理 " +
        Number(s.handled || 0) + " · 已排除 " + Number(s.dismissed || 0);
    }
    if (!items.length) {
      list.innerHTML = '<div class="empty">暂无布控命中；命中由列管人员规则评估生成。</div>';
      return;
    }
    list.innerHTML = items.map(function (h) {
      const signals = ((h.evidence || {}).signals || []).map(function (x) {
        return psnTag(x.label || x.key || "信号");
      }).join("");
      const cases = (h.cases || []).slice(0, 3).map(function (c) {
        return '<button type="button" class="psn-hit-case" ' +
          'data-psn-case-open="' + esc(c.case_id) + '">' +
          esc(c.case_name || c.case_id) + " · " +
          esc(c.case_type || "类型未知") + " · " +
          esc(c.district || "辖区未知") + "</button>";
      }).join("");
      return '<div class="psn-hit-row hit-' + esc(h.status || "new") +
        '" data-hit="' + esc(h.id) + '">' +
        '<label class="psn-hit-check"><input type="checkbox" ' +
        'data-psn-hit-select="1" value="' + esc(h.id) + '"></label>' +
        '<div class="psn-hit-main"><b>' + esc(h.person_name || "未具名") + "</b>" +
        '<span>' + esc(h.id_card_mask || "证件未登记") + " · " +
        esc(h.rule_name || h.rule_id) + "</span>" +
        '<span class="psn-rule-meta">' + esc(psnHitStatusText(h.status)) +
        " · " + esc(psnRiskText(h.risk_level)) +
        " · 命中 " + Number(h.hit_count || 0) + " 次</span>" +
        (cases ? '<span class="psn-hit-cases">' + cases + "</span>" : "") +
        "</div>" +
        '<div class="psn-hit-signals">' + signals + "</div>" +
        '<div class="psn-rule-acts">' +
        '<input class="plan-input psn-hit-note" data-psn-hit-assignee ' +
        'maxlength="64" placeholder="指派处理人（可选）" value="' +
        esc(h.assigned_to || "") + '">' +
        '<input class="plan-input psn-hit-note" data-psn-hit-note ' +
        'maxlength="255" placeholder="处理备注（可选）">' +
        '<button type="button" class="btn sm" data-psn-hit-person="' +
        esc(h.person_id) + '">查看人员</button>' +
        '<button type="button" class="btn sm" data-psn-hit-graph="1" ' +
        'data-psn-pid="' + esc(h.person_id || "") + '" ' +
        'data-psn-pname="' + esc(h.person_name || "") + '" ' +
        'data-psn-pmask="' + esc(h.id_card_mask || "") + '">研判</button>' +
        '<button type="button" class="btn sm" data-psn-hit-act="acknowledged">签收</button>' +
        '<button type="button" class="btn sm" data-psn-hit-act="handled">已处理</button>' +
        '<button type="button" class="btn sm" data-psn-hit-act="dismissed">排除</button>' +
        "</div></div>";
    }).join("");
  }

  async function bulkUpdateControlHits(status) {
    const ds = psnState.dsId;
    if (!ds) return;
    const ids = Array.prototype.map.call(
      document.querySelectorAll("#psnHitList [data-psn-hit-select]:checked"),
      function (x) { return x.value; });
    if (!ids.length) {
      psnHitMsg("先勾选要批量处置的命中。", true);
      return;
    }
    const r = await putSafe("/api/v1/investigation/control/hits/bulk", {
      datasource_id: ds, ids: ids, status: status,
    });
    if (!r.ok) {
      psnHitMsg("批量处置失败：" + (r.error || "未知错误"), true);
      return;
    }
    psnHitMsg("已批量更新 " + Number((r.data || {}).updated || 0) +
      " 条命中。", false);
    await loadControlHits();
  }

  async function loadHitKpi() {
    const ds = psnState.dsId;
    const kpi = document.getElementById("psnKpiHit");
    if (!ds || !kpi) return;
    const r = await fetchSafe("/api/v1/investigation/control/hits?datasource_id=" +
      encodeURIComponent(ds) + "&limit=1");
    if (!r.ok) return;
    const s = (r.data || {}).summary || {};
    kpi.textContent = String(Number(s.new || 0) + Number(s.acknowledged || 0));
  }

  function controlHitFilters() {
    const val = function (id) {
      const el = document.getElementById(id);
      return String(el && el.value || "").trim();
    };
    return {
      status: val("psnHitStatus"),
      rule_id: val("psnHitRule"),
      query: val("psnHitQuery"),
    };
  }

  function paintControlStats(d) {
    const box = document.getElementById("psnHitStats");
    if (!box) return;
    const s = d.summary || {};
    const trend = Array.isArray(d.trend) ? d.trend : [];
    const open = Number(s.new || 0) + Number(s.acknowledged || 0);
    const recent = trend.reduce(function (n, x) {
      return n + Number(x.count || 0);
    }, 0);
    const max = Math.max(1, trend.reduce(function (n, x) {
      return Math.max(n, Number(x.count || 0));
    }, 0));
    const oldest = open ? Number(d.pending_oldest_hours || 0) : 0;
    const oldestText = open ? oldest + " 小时" : "—";
    const bars = trend.map(function (x) {
      const n = Number(x.count || 0);
      const label = String(x.date || "").slice(5);
      return '<div class="psn-trend-bar" title="' + esc(x.date || "") +
        " · " + n + ' 条"><i style="height:' +
        Math.max(2, Math.round(n / max * 100)) + '%"></i><span>' +
        esc(label) + "</span></div>";
    }).join("");
    const rules = (d.rules || []).slice(0, 5).map(function (r) {
      return '<div class="psn-rank-row"><b>' + esc(r.name || r.id) + "</b>" +
        '<span>命中 ' + Number(r.hit_count || 0) + " · 待处置 " +
        Number(r.open_count || 0) + "</span></div>";
    }).join("") || '<div class="empty">还没有布控规则</div>';
    box.innerHTML =
      '<div class="psn-stat-tiles">' +
        '<div class="psn-stat-tile"><span>待处置</span><b>' + open + "</b></div>" +
        '<div class="psn-stat-tile"><span>近 ' + Number(d.window_days || 14) +
          ' 天新增</span><b>' + recent + "</b></div>" +
        '<div class="psn-stat-tile"><span>已处理</span><b>' +
          Number(s.handled || 0) + "</b></div>" +
        '<div class="psn-stat-tile' + (oldest >= 24 ? " warn" : "") +
          '"><span>最久待处置</span><b>' + esc(oldestText) + "</b></div>" +
      "</div>" +
      '<div class="psn-stat-grid">' +
        '<div class="psn-trend"><div class="psn-stat-hd">命中趋势</div>' +
          '<div class="psn-trend-bars">' +
          (bars || '<div class="empty">还没有命中</div>') +
          "</div></div>" +
        '<div class="psn-rank"><div class="psn-stat-hd">规则命中排行</div>' +
          rules + "</div>" +
      "</div>";
  }

  async function loadControlStats() {
    const ds = psnState.dsId;
    if (!ds) return;
    const r = await fetchSafe("/api/v1/investigation/control/stats?datasource_id=" +
      encodeURIComponent(ds) + "&days=14");
    if (!r.ok) {
      const box = document.getElementById("psnHitStats");
      if (box) {
        box.innerHTML = '<div class="empty">概览读取失败：' +
          esc(r.error || "未知错误") + "</div>";
      }
      return;
    }
    paintControlStats(r.data || {});
  }

  async function loadControlHits() {
    const ds = psnState.dsId;
    if (!ds) return;
    const f = controlHitFilters();
    loadControlStats();
    psnHitMsg("正在读取命中…");
    const qs = "?datasource_id=" + encodeURIComponent(ds) +
      "&status=" + encodeURIComponent(f.status) +
      "&rule_id=" + encodeURIComponent(f.rule_id) +
      "&query=" + encodeURIComponent(f.query) +
      "&limit=200";
    const r = await fetchSafe("/api/v1/investigation/control/hits" + qs);
    if (!r.ok) {
      psnHitMsg("读取命中失败：" + (r.error || "未知错误"), true);
      return;
    }
    const d = r.data || {};
    psnPaintHits(d);
    const filtered = f.status || f.rule_id || f.query;
    psnHitMsg("命中只是站内提醒；签收/处理/排除都会留痕。" +
      (filtered ? " 当前筛选 " + Number(d.total || 0) + " 条。" : ""),
      false);
  }

  function controlHitsExport() {
    const ds = psnState.dsId;
    if (!ds) return;
    const f = controlHitFilters();
    const qs = "?datasource_id=" + encodeURIComponent(ds) +
      "&status=" + encodeURIComponent(f.status) +
      "&rule_id=" + encodeURIComponent(f.rule_id) +
      "&query=" + encodeURIComponent(f.query);
    const a = document.createElement("a");
    a.href = "/api/v1/investigation/control/hits/export" + qs;
    a.download = "control-hits.csv";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  async function updateControlHit(hitId, status) {
    const ds = psnState.dsId;
    if (!ds || !hitId) return;
    const row = document.querySelector('[data-hit="' + hitId + '"]');
    const noteEl = row ? row.querySelector("[data-psn-hit-note]") : null;
    const assignEl = row ? row.querySelector("[data-psn-hit-assignee]") : null;
    const note = String(noteEl && noteEl.value || "").trim();
    const assignedTo = String(assignEl && assignEl.value || "").trim();
    const r = await putSafe("/api/v1/investigation/control/hits/" +
      encodeURIComponent(hitId), {
      datasource_id: ds, status: status, note: note,
      assigned_to: assignedTo,
    });
    if (!r.ok) {
      psnHitMsg("处置命中失败：" + (r.error || "未知错误"), true);
      return;
    }
    await loadControlHits();
  }

  async function loadPersons(container) {
    const root = container.querySelector(".psn-page");
    if (!root) return;
    const pendingMode = psnState.pendingMode || "";
    const pendingPerson = psnOpenPerson;
    psnOpenPerson = "";
    // 分析页偏好不随人员页重置丢掉（否则每次切回都回到第一个数据源/90 天）。
    const vaDs = psnState.vaDs || "";
    const vaDays = psnState.vaDays || 90;
    const vaScope = psnState.vaScope || "all";
    psnState = { dsId: "", selected: "", items: [], person: null,
                 pendingMode: pendingMode, pendingPerson: pendingPerson,
                 vaDs: vaDs, vaDays: vaDays, vaScope: vaScope,
                 plain: {} };
    const dr = await fetchSafe("/api/v1/investigation/datasources");
    if (!dr.ok) {
      psnMsg("读取数据源失败：" + (dr.error || "未知错误") +
        "；这不等于「没有人员」。", true);
      return;
    }
    const items = (dr.data && Array.isArray(dr.data.items))
      ? dr.data.items.filter(function (x) { return x && x.id; }) : [];
    if (!items.length) {
      psnMsg("本空间没有可用数据源；这不等于「没有人员」。", true);
      return;
    }
    // 数据源不在人员屏选择：取本空间默认的第一个数据源，避免把「选库」
    // 变成每次看人都要做的动作；多库细分后续放设置-全库挖掘。
    psnState.dsId = String(items[0].id);

    const bind = function (id, ev, fn) {
      const el = document.getElementById(id);
      if (el) el.addEventListener(ev, fn);
    };
    bind("psnProfile", "click", function () { loadPersonProfile(); });
    bind("psnRefreshIndex", "click", function () { refreshPersonIndex(); });
    bind("psnRejudgeBatch", "click", function () { rejudgeBatch(); });
    bind("psnSnapshotCenters", "click", function () { snapshotCenters(); });
    bind("psnRebuild", "click", function () { rebuildPersonIndex(); });
    bind("psnExportMasked", "click", function () { personnelExport("masked"); });
    bind("psnExportRaw", "click", function () { personnelExport("raw"); });
    bind("psnDossierPrint", "click", function () {
      if (window.print) window.print();
    });
    ["psnRole", "psnState", "psnRisk", "psnRecent", "psnQ1", "psnQ2",
     "psnHit"].forEach(function (id) {
      const box = document.getElementById(id);
      if (!box) return;
      box.addEventListener("click", function (e) {
        const btn = e.target.closest("[data-value]");
        if (!btn) return;
        box.querySelectorAll("[data-value]").forEach(function (x) {
          x.classList.toggle("on", x === btn);
        });
        loadPersonList();
      });
    });
    const moreRisk = document.getElementById("psnMoreRisk");
    const moreBoxes = ["psnRisk", "psnRecent", "psnQ1", "psnQ2", "psnHit"]
      .map(function (id) {
      return document.getElementById(id);
    }).filter(Boolean);
    if (moreRisk && moreBoxes.length) {
      moreRisk.addEventListener("click", function () {
        const show = moreBoxes[0].hidden;
        moreBoxes.forEach(function (box) { box.hidden = !show; });
        moreRisk.setAttribute("aria-expanded", String(show));
        moreRisk.textContent = show ? "收起" : "更多";
      });
    }
    const searchInput = document.getElementById("psnSearch");
    if (searchInput) {
      let timer = null;
      searchInput.addEventListener("input", function () {
        if (timer) clearTimeout(timer);
        timer = setTimeout(function () { loadPersonList(); }, 260);
      });
    }
    document.querySelectorAll("[data-psn-back]").forEach(function (btn) {
      btn.addEventListener("click", function () { psnSetTab("people"); });
    });
    // 「更多」是原生 details：点页面其它地方 / 点菜单项 / Esc 都要收起。
    if (!document.body.dataset.psnMaintBound) {
      document.body.dataset.psnMaintBound = "1";
      document.addEventListener("click", function (e) {
        document.querySelectorAll("details.psn-maint[open]").forEach(function (d) {
          const inMenu = d.contains(e.target);
          const onItem = e.target.closest
            && e.target.closest(".psn-maint-body .btn");
          if (!inMenu || onItem) d.removeAttribute("open");
        });
      });
      document.addEventListener("keydown", function (e) {
        if (e.key !== "Escape") return;
        document.querySelectorAll("details.psn-maint[open]").forEach(function (d) {
          d.removeAttribute("open");
        });
      });
    }
    bind("psnRuleCreate", "click", function () { createControlRule(); });
    bind("psnEvaluate", "click", function () { evaluateControlRules(); });
    bind("psnHitRefresh", "click", function () { loadControlHits(); });
    bind("psnHitStatus", "change", function () { loadControlHits(); });
    bind("psnHitRule", "change", function () { loadControlHits(); });
    bind("psnHitQuery", "keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); loadControlHits(); }
    });
    bind("psnHitExport", "click", function () { controlHitsExport(); });
    const bulkHits = document.querySelectorAll("[data-psn-hit-bulk]");
    Array.prototype.forEach.call(bulkHits, function (btn) {
      btn.addEventListener("click", function () {
        bulkUpdateControlHits(btn.getAttribute("data-psn-hit-bulk"));
      });
    });
    const ruleList = document.getElementById("psnRuleList");
    if (ruleList) {
      ruleList.addEventListener("change", function (e) {
        const chk = e.target.closest("[data-psn-rule-toggle]");
        if (!chk) return;
        const row = chk.closest("[data-rule]");
        if (row) toggleControlRule(row.getAttribute("data-rule"), chk.checked);
      });
      ruleList.addEventListener("click", function (e) {
        const rollback = e.target.closest("[data-psn-rule-rollback]");
        if (rollback) {
          rollbackControlRule(
            rollback.getAttribute("data-psn-rule-rollback"),
            rollback.getAttribute("data-psn-rule-revision"));
          return;
        }
        const history = e.target.closest("[data-rule-history]");
        if (history && e.target.tagName === "SUMMARY") {
          loadControlRuleHistory(history);
          return;
        }
        const previewBtn = e.target.closest("[data-psn-rule-preview]");
        const row = e.target.closest("[data-rule]");
        if (previewBtn && row) {
          previewControlRule(row.getAttribute("data-rule"));
          return;
        }
        const saveBtn = e.target.closest("[data-psn-rule-save]");
        if (saveBtn && row) {
          saveControlRuleConditions(row.getAttribute("data-rule"));
          return;
        }
        if (!e.target.closest("[data-psn-rule-del]")) return;
        if (row) deleteControlRule(row.getAttribute("data-rule"));
      });
    }
    const candList = document.getElementById("psnCandList");
    if (candList) {
      candList.addEventListener("click", function (e) {
        const dismiss = e.target.closest("[data-psn-dismiss-source]");
        if (dismiss) {
          dismissCandidate(dismiss.getAttribute("data-psn-dismiss-source"),
                           dismiss.getAttribute("data-psn-dismiss-target"));
          return;
        }
        const btn = e.target.closest("[data-psn-merge-source]");
        if (!btn) return;
        mergeCandidate(btn.getAttribute("data-psn-merge-source"),
                       btn.getAttribute("data-psn-merge-target"));
      });
    }
    const overrideList = document.getElementById("psnOverrideList");
    if (overrideList) {
      overrideList.addEventListener("click", function (e) {
        const btn = e.target.closest("[data-psn-override-del]");
        if (btn) deletePersonOverride(btn.getAttribute("data-psn-override-del"));
      });
    }
    const hitList = document.getElementById("psnHitList");
    if (hitList) {
      hitList.addEventListener("click", function (e) {
        const caseBtn = e.target.closest("[data-psn-case-open]");
        if (caseBtn) {
          openClusterForCase(caseBtn.getAttribute("data-psn-case-open"), null);
          return;
        }
        const graphBtn = e.target.closest("[data-psn-hit-graph]");
        if (graphBtn) {
          openGraphForPerson({
            person_id: graphBtn.getAttribute("data-psn-pid"),
            person_name: graphBtn.getAttribute("data-psn-pname"),
            id_card_mask: graphBtn.getAttribute("data-psn-pmask"),
          });
          return;
        }
        const personBtn = e.target.closest("[data-psn-hit-person]");
        if (personBtn) {
          const pid = personBtn.getAttribute("data-psn-hit-person");
          psnSetTab("people");
          if (pid) loadPersonDetail(pid);
          return;
        }
        const btn = e.target.closest("[data-psn-hit-act]");
        if (!btn) return;
        const row = btn.closest("[data-hit]");
        if (row) updateControlHit(row.getAttribute("data-hit"),
                                  btn.getAttribute("data-psn-hit-act"));
      });
    }
    const detail = document.getElementById("psnDetail");
    if (detail) {
      detail.addEventListener("click", function (e) {
        const clu = e.target.closest("[data-psn-case-open]");
        if (clu) {
          openClusterForCase(clu.getAttribute("data-psn-case-open"),
                             document.getElementById("psnCaseHint"));
          return;
        }
        const split = e.target.closest("[data-psn-split-person]");
        if (split) {
          splitPersonRow(split.getAttribute("data-psn-split-person"),
                         split.getAttribute("data-psn-split-table"),
                         split.getAttribute("data-psn-split-source"));
          return;
        }
        const graph = e.target.closest("[data-psn-graph]");
        if (graph && psnState.person) {
          openGraphForPerson(psnState.person);
          return;
        }
        const control = e.target.closest("[data-psn-control]");
        if (control) {
          if (FW.openPersonnelMode) FW.openPersonnelMode("rules");
          return;
        }
        const vbtn = e.target.closest("[data-psn-victim]");
        if (vbtn && psnState.selected) {
          setVictimWatch(psnState.selected,
                         vbtn.getAttribute("data-psn-victim"));
          return;
        }
        const rejudge = e.target.closest("[data-psn-rejudge]");
        if (rejudge && psnState.selected) {
          rejudgePerson(psnState.selected);
          return;
        }
        const btn = e.target.closest("[data-psn-watch]");
        if (btn && psnState.selected) {
          setPersonWatch(psnState.selected, btn.getAttribute("data-psn-watch"));
        }
      });
    }
    const list = document.getElementById("psnList");
    if (list) {
      list.addEventListener("click", function (e) {
        const row = e.target.closest("[data-pid]");
        if (row) loadPersonDetail(row.getAttribute("data-pid"));
      });
    }
    const profileBox = document.getElementById("psnProfileBox");
    if (profileBox) {
      profileBox.addEventListener("click", function (e) {
        const close = e.target.closest("[data-psn-profile-close]");
        if (close) profileBox.innerHTML = "";
      });
    }
    await loadPersonList();
    await loadPersonSyncState();
    await loadHitKpi();
    // 从设置「人员布控」进来：人员页先建好数据源与列表，再切到目标子视图。
    if (psnState.pendingMode) {
      const mode = psnState.pendingMode;
      psnState.pendingMode = "";
      psnSetTab(mode);
    }
  }

  /** 设置窗「人员布控」入口：先回人员页，再由 loadPersons 切到目标子视图。 */
  FW.openPersonnelMode = function (mode) {
    const valid = ["people", "merge", "rules", "hits"].indexOf(mode) >= 0
      ? mode : "people";
    psnState.pendingMode = valid;
    FW.switch("persons");
  };

  function vaBarRow(label, value, max, extra) {
    const pct = max > 0 ? Math.max(2, Math.round(Number(value) / max * 100)) : 0;
    return '<div class="va-bar-row"><span class="va-bar-lab">' +
      esc(label) + '</span><span class="va-bar"><i style="width:' +
      pct + '%"></i></span><span class="va-bar-val">' +
      Number(value || 0) + (extra ? " · " + esc(extra) : "") + "</span></div>";
  }

  function vaBars(rows, valueKey, extraKey) {
    const list = Array.isArray(rows) ? rows : [];
    const max = list.reduce(function (n, x) {
      return Math.max(n, Number(x[valueKey] || 0));
    }, 0);
    return list.map(function (x) {
      return vaBarRow(x.label || "未登记", x[valueKey],
                      max, extraKey ? x[extraKey] : "");
    }).join("") || '<div class="empty">暂无数据</div>';
  }

  let vaToken = 0;
  let vaCharts = [];

  function vaDisposeCharts() {
    vaCharts.forEach(function (c) {
      try { c.dispose(); } catch (e) { /* 画布已随 DOM 销毁 */ }
    });
    vaCharts = [];
  }

  function vaCss(name) {
    return getComputedStyle(document.documentElement)
      .getPropertyValue(name).trim();
  }

  function vaChart(id, option) {
    const el = document.getElementById(id);
    if (!el || !window.echarts) return null;
    const chart = window.echarts.init(el, null, {renderer: "canvas"});
    chart.setOption(option, true);
    vaCharts.push(chart);
    return chart;
  }

  function vaRenderCharts(d) {
    if (!window.echarts) {
      // 画布库没加载：退回原柱状条，⛔ 别让整页变成空白格。
      const put = function (id, html) {
        const el = document.getElementById(id);
        if (!el) return;
        el.style.height = "auto";
        el.innerHTML = html;
      };
      put("vaMethodChart", vaBars(
        (d.methods || []).map(function (x) {
          return {label: x.label, count: x.cases,
                  extra: x.victims + " 人 · " + psnMoney(x.amount)};
        }), "count", "extra"));
      put("vaAgeChart", vaBars(d.bands || [], "count"));
      put("vaDistrictChart", vaBars(d.districts || [], "count"));
      put("vaOccChart", vaBars(d.occupations || [], "count"));
      const detail = document.querySelector(".va-table-detail");
      if (detail) detail.open = true;
      return;
    }
    const accent = vaCss("--accent") || "#b3541e";
    const blue = vaCss("--blue") || "#1f6f86";
    const green = vaCss("--green") || "#2f7d4f";
    const amber = vaCss("--amber") || "#a9771f";
    const red = vaCss("--red") || "#b23b32";
    const ink = vaCss("--ink") || "#2b2620";
    const ink3 = vaCss("--ink-3") || "#7d7569";
    const line = vaCss("--line") || "#e5ddd0";
    const surface = vaCss("--surface-2") || "#fff";
    const colors = [accent, blue, green, amber, red, ink3];
    const textStyle = {color: ink3, fontFamily: "Noto Sans SC, sans-serif",
                       fontSize: 11};
    const tooltip = {
      backgroundColor: surface, borderColor: line,
      textStyle: {color: ink, fontSize: 11},
    };

    const methods = (d.methods || []).slice(0, 8);
    if (methods.length) {
      const total = methods.reduce(function (n, x) {
        return n + Number(x.cases || 0);
      }, 0);
      vaChart("vaMethodChart", {
        color: colors, tooltip: Object.assign({trigger: "item"}, tooltip),
        graphic: [
          {type: "text", left: "center", top: "41%",
           style: {text: String(total), fill: ink, fontSize: 23,
                   fontWeight: 700, textAlign: "center"}},
          {type: "text", left: "center", top: "53%",
           style: {text: "受害案件", fill: ink3, fontSize: 10,
                   textAlign: "center"}},
        ],
        series: [{
          type: "pie", radius: ["48%", "72%"], center: ["50%", "50%"],
          label: {show: false}, labelLine: {show: false},
          itemStyle: {borderColor: surface, borderWidth: 2},
          data: methods.map(function (x) {
            return {name: x.label, value: Number(x.cases || 0)};
          }),
        }],
      });
      const legend = document.getElementById("vaMethodLegend");
      if (legend) {
        legend.innerHTML = methods.slice(0, 6).map(function (x, i) {
          return '<div class="va-legend-row"><i style="background:' +
            colors[i % colors.length] + '"></i><span>' +
            esc(x.label) + "</span><b>" + Number(x.cases || 0) +
            " 起</b><em>" + Number(x.victims || 0) + " 人 · " +
            esc(psnMoney(x.amount)) + "</em></div>";
        }).join("");
      }
    }

    // ⛔ 不按 count>0 过滤：六个年龄段必须都出现在轴上，0 也要画出来，
    // 否则「只看到一个年龄段」会被误读成数据源只有这一段。
    const ages = d.bands || [];
    if (ages.length) {
      // 年龄必须按段看：用离散柱，不用玫瑰图（玫瑰图读不出分段边界）。
      vaChart("vaAgeChart", {
        tooltip: Object.assign({trigger: "axis",
          axisPointer: {type: "shadow"},
          formatter: function (ps) {
            return ps[0].name + " 岁<br/>" + ps[0].value + " 人";
          }}, tooltip),
        grid: {left: 34, right: 16, top: 24, bottom: 28},
        xAxis: {type: "category", data: ages.map(function (x) {
          return x.label;
        }), axisLabel: textStyle, axisLine: {lineStyle: {color: line}},
          axisTick: {show: false}},
        yAxis: {type: "value", minInterval: 1, axisLabel: textStyle,
          splitLine: {lineStyle: {color: line}}},
        series: [{
          type: "bar", barWidth: "42%",
          itemStyle: {borderRadius: [6, 6, 0, 0],
            color: {
              type: "linear", x: 0, y: 0, x2: 0, y2: 1,
              colorStops: [
                {offset: 0, color: accent},
                {offset: 1, color: blue},
              ],
            }},
          label: {show: true, position: "top", color: ink, fontSize: 10,
                  formatter: function (p) {
                    return Number(p.value) > 0 ? p.value : "";
                  }},
          data: ages.map(function (x) { return Number(x.count || 0); }),
        }],
      });
    }

    const matrix = d.matrix || [];
    const bands = ["<18", "18-30", "31-45", "46-60", "60+", "未知"];
    if (matrix.length) {
      const el = document.getElementById("vaMatrixChart");
      if (el) el.style.height = Math.max(230, matrix.length * 34 + 70) + "px";
      let max = 1;
      const data = [];
      matrix.forEach(function (m, yi) {
        bands.forEach(function (b, xi) {
          const raw = (m.bands || {})[b];
          if (raw === null || raw === undefined) return;
          const v = Number(raw || 0);
          max = Math.max(max, v);
          data.push([xi, yi, v]);
        });
      });
      vaChart("vaMatrixChart", {
        tooltip: Object.assign({
          position: "top",
          formatter: function (p) {
            return esc(matrix[p.value[1]].label) + "<br/>" +
              bands[p.value[0]] + "：" + p.value[2] + " 起";
          },
        }, tooltip),
        grid: {left: 92, right: 16, top: 10, bottom: 54},
        xAxis: {type: "category", data: bands, splitArea: {show: true},
                axisLabel: textStyle, axisLine: {lineStyle: {color: line}},
                axisTick: {show: false}},
        yAxis: {type: "category", data: matrix.map(function (m) {
          return m.label;
        }), splitArea: {show: true}, axisLabel: textStyle,
          axisLine: {lineStyle: {color: line}}, axisTick: {show: false}},
        visualMap: {min: 0, max: max, calculable: false, orient: "horizontal",
          left: "center", bottom: 0, itemWidth: 10, itemHeight: 70,
          textStyle: textStyle,
          inRange: {color: [vaCss("--surface-3") || "#f3ede3", accent]}},
        series: [{type: "heatmap", data: data,
          label: {show: true, color: ink, fontSize: 10},
          emphasis: {itemStyle: {shadowBlur: 6, shadowColor: "rgba(0,0,0,.18)"}}}],
      });
    }

    const districts = d.districts || [];
    if (districts.length) {
      vaChart("vaDistrictChart", {
        color: colors,
        tooltip: Object.assign({trigger: "item",
          formatter: "{b}<br/>{c} 条受害记录"}, tooltip),
        series: [{
          type: "treemap", roam: false, nodeClick: false, breadcrumb: {show: false},
          left: 0, right: 0, top: 0, bottom: 0,
          label: {show: true, color: "#fff", fontSize: 11,
                  formatter: "{b}\n{c}"},
          itemStyle: {borderColor: surface, borderWidth: 2, gapWidth: 2},
          data: districts.map(function (x) {
            return {name: x.label, value: Number(x.count || 0)};
          }),
        }],
      });
    }

    const occs = (d.occupations || []).slice(0, 10);
    if (occs.length) {
      const rev = occs.slice().reverse();
      vaChart("vaOccChart", {
        tooltip: Object.assign({trigger: "axis",
          axisPointer: {type: "shadow"},
          formatter: function (ps) {
            return ps[0].name + "<br/>" + ps[0].value + " 条受害记录";
          }}, tooltip),
        grid: {left: 88, right: 24, top: 8, bottom: 8},
        xAxis: {type: "value", axisLabel: textStyle,
                splitLine: {lineStyle: {color: line}}},
        yAxis: {type: "category", data: rev.map(function (x) {
          return x.label;
        }), axisLabel: textStyle, axisLine: {lineStyle: {color: line}},
          axisTick: {show: false}},
        series: [{
          type: "bar", barWidth: 12,
          itemStyle: {borderRadius: [0, 6, 6, 0], color: accent},
          label: {show: true, position: "right", color: ink3, fontSize: 10},
          data: rev.map(function (x) { return Number(x.count || 0); }),
        }],
      });
    }

    const trend = d.trend || [];
    if (trend.length) {
      vaChart("vaTrendChart", {
        tooltip: Object.assign({trigger: "axis",
          formatter: function (ps) {
            return ps[0].axisValue + "<br/>" + ps[0].value + " 起受害案件";
          }}, tooltip),
        grid: {left: 34, right: 18, top: 16, bottom: 28},
        xAxis: {type: "category", boundaryGap: false,
          data: trend.map(function (x) {
            return String(x.date || "").slice(5);
          }), axisLabel: textStyle, axisLine: {lineStyle: {color: line}},
          axisTick: {show: false}},
        yAxis: {type: "value", minInterval: 1, axisLabel: textStyle,
          splitLine: {lineStyle: {color: line}}},
        series: [{
          type: "line", smooth: true, symbol: "circle", symbolSize: 5,
          lineStyle: {color: accent, width: 2},
          itemStyle: {color: accent},
          areaStyle: {color: accent, opacity: 0.13},
          data: trend.map(function (x) { return Number(x.count || 0); }),
        }],
      });
    }
    if (!window.__vaChartResize) {
      window.__vaChartResize = true;
      window.addEventListener("resize", function () {
        vaCharts.forEach(function (c) {
          try { c.resize(); } catch (e) { /* 已销毁 */ }
        });
      });
    }
  }

  async function loadVictimAnalysis(container) {
    const root = container.querySelector(".va-page");
    if (!root) return;
    vaDisposeCharts();
    const token = ++vaToken;
    root.innerHTML = '<div class="empty">正在读取受害人群分析…</div>';
    const dr = await fetchSafe("/api/v1/investigation/datasources");
    if (token !== vaToken) return;
    const dsList = dr.ok && dr.data && Array.isArray(dr.data.items)
      ? dr.data.items.filter(function (x) { return x && x.id; }) : [];
    if (!dsList.length) {
      root.innerHTML = '<div class="empty">本空间没有可用数据源。</div>';
      return;
    }
    const savedDs = String(psnState.vaDs || "");
    const picked = dsList.filter(function (x) {
      return String(x.id) === savedDs;
    })[0] || dsList[0];
    const ds = String(picked.id);
    psnState.vaDs = ds;
    const days = Math.max(7, Math.min(365, Number(psnState.vaDays || 90)));
    const scope = ["all", "repeat", "pending", "due"].indexOf(
      psnState.vaScope) >= 0 ? psnState.vaScope : "all";
    const vaHead = function (data) {
      const win = Number((data && data.window_days) || days);
      const anchor = data && data.anchor
        ? "数据截至 " + esc(fmtISO(data.anchor))
        : "按最近受害案件日期取窗口";
      return '<div class="va-head"><div class="va-title">' +
        '<span class="va-eyebrow">重点关注 · 受害人群</span>' +
        '<h2>受害人群分析</h2>' +
        '<p>诈骗手法、受害人群、辖区与重复受害；窗口 ' + win +
        " 天，" + anchor + "。</p></div>" +
        '<div class="va-controls">' +
          '<div class="va-window va-scope" role="group" aria-label="分析范围">' +
            [["all", "全部"], ["repeat", "重复受害"],
             ["pending", "待保护"], ["due", "回访超期"]].map(function (x) {
              return '<button type="button" class="va-win' +
                (x[0] === scope ? " on" : "") + '" data-va-scope="' +
                x[0] + '">' + x[1] + "</button>";
            }).join("") + "</div>" +
          '<div class="va-window" role="group" aria-label="分析窗口">' +
            [30, 90, 180].map(function (d) {
              return '<button type="button" class="va-win' +
                (d === days ? " on" : "") + '" data-va-days="' + d +
                '">' + d + " 天</button>";
            }).join("") + "</div>" +
          '<label class="va-ds-pick">数据源 ' +
          '<select id="vaDs">' + dsList.map(function (x) {
            return '<option value="' + esc(String(x.id)) + '"' +
              (String(x.id) === ds ? " selected" : "") + ">" +
              esc(x.name || x.id) + "</option>";
          }).join("") + "</select></label>" +
          '<button type="button" class="btn sm va-export" id="vaExport">' +
          "导出 CSV</button>" +
        "</div></div>";
    };
    const bindDs = function () {
      const sel = root.querySelector("#vaDs");
      if (sel) {
        sel.addEventListener("change", function () {
          psnState.vaDs = sel.value;
          loadVictimAnalysis(container);
        });
      }
      root.querySelectorAll("[data-va-days]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          psnState.vaDays = Number(btn.getAttribute("data-va-days") || 90);
          loadVictimAnalysis(container);
        });
      });
      root.querySelectorAll("[data-va-scope]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          psnState.vaScope = btn.getAttribute("data-va-scope") || "all";
          loadVictimAnalysis(container);
        });
      });
      const exp = root.querySelector("#vaExport");
      if (exp) {
        exp.addEventListener("click", function () {
          window.location.href =
            "/api/v1/investigation/personnel/victim-analysis/export" +
            "?datasource_id=" + encodeURIComponent(ds) +
            "&days=" + days + "&scope=" + encodeURIComponent(scope);
        });
      }
      root.querySelectorAll("[data-va-person]").forEach(function (row) {
        const go = function () {
          const pid = row.getAttribute("data-va-person");
          if (!pid) return;
          psnOpenPerson = pid;
          FW.switch("persons");
        };
        row.addEventListener("click", go);
        row.addEventListener("keydown", function (e) {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            go();
          }
        });
      });
    };
    const r = await fetchSafe("/api/v1/investigation/personnel/victim-analysis?datasource_id=" +
      encodeURIComponent(ds) + "&days=" + days +
      "&scope=" + encodeURIComponent(scope));
    if (token !== vaToken) return;
    if (!r.ok) {
      root.innerHTML = vaHead(null) + '<div class="empty">读取失败：' +
        esc(r.error || "未知错误") + "</div>";
      bindDs();
      return;
    }
    const d = r.data || {};
    if (!Number(d.victims || 0)) {
      const scopeText = {all: "", repeat: "重复受害",
                         pending: "待保护", due: "回访超期"}[scope] || "";
      root.innerHTML = vaHead(d) +
        '<div class="empty">' + (scopeText
          ? "当前范围（" + scopeText + "）没有匹配的受害人；可切回「全部」。"
          : "该数据源还没有受害人派生记录；先在「重点人员与布控」里重建人员索引。") +
        "</div>";
      bindDs();
      return;
    }
    const bands = ["<18", "18-30", "31-45", "46-60", "60+", "未知"];
    const matrix = (d.matrix || []).map(function (m) {
      return '<tr><td>' + esc(m.label) + "</td><td>" +
        Number(m.total || 0) + "</td>" + bands.map(function (b) {
          const raw = (m.bands || {})[b];
          const cell = (raw === null || raw === undefined)
            ? '<span class="va-cell-suppressed" title="小于 5 人，已抑制">—</span>'
            : Number(raw);
          return "<td>" + cell + "</td>";
        }).join("") + "</tr>";
    }).join("");
    const trendMax = (d.trend || []).reduce(function (n, x) {
      return Math.max(n, Number(x.count || 0));
    }, 0);
    const trend = (d.trend || []).map(function (x) {
      const pct = trendMax > 0 ? Math.max(2,
        Math.round(Number(x.count || 0) / trendMax * 100)) : 0;
      return '<div class="va-trend-bar" title="' + esc(x.date) + " · " +
        Number(x.count || 0) + ' 起"><i style="height:' + pct +
        '%"></i><span>' + esc(String(x.date || "").slice(5)) + "</span></div>";
    }).join("");
    const canDetail = d.can_detail !== false;
    const repeat = (d.repeat_list || []).map(function (x, i) {
      return '<div class="va-repeat-row' +
        (canDetail ? "" : " va-repeat-readonly") + '"' +
        (canDetail
          ? ' role="button" tabindex="0" data-va-person="' +
            esc(x.person_id || "") + '" title="打开一人一档"'
          : "") + ">" +
        '<span class="va-repeat-rank">' + (i + 1) + "</span>" +
        '<div class="va-repeat-main"><b>' + esc(x.name || "未具名") +
        "</b><em>" + esc(x.id_card_mask || "证件未登记") + "</em></div>" +
        '<span class="va-repeat-count">' + Number(x.case_count || 0) +
        " 起</span>" +
        '<span class="va-repeat-amt">' + esc(psnMoney(x.amount)) + "</span>" +
        '<span class="va-repeat-time">' +
        (x.last ? "最近 " + esc(fmtISO(x.last)) : "—") + "</span></div>";
    }).join("") || '<div class="empty">没有重复受害人</div>';
    const methods = d.methods || [];
    const bandsSorted = (d.bands || []).slice().sort(function (a, b) {
      return Number(b.count || 0) - Number(a.count || 0);
    });
    const topMethod = methods[0] || null;
    const topBand = bandsSorted[0] || null;
    const topDistrict = (d.districts || [])[0] || null;
    const avgCases = Number(d.victims || 0)
      ? (Number(d.cases || 0) / Number(d.victims)).toFixed(1) : "—";
    const avgAmount = Number(d.victims || 0)
      ? psnMoney(Number(d.amount || 0) / Number(d.victims)) : "—";
    const repeatShare = Number(d.victims || 0)
      ? Math.round(Number(d.repeat_victims || 0) / Number(d.victims) * 100)
      : 0;
    const briefParts = [];
    if (topMethod) {
      briefParts.push("「" + topMethod.label + "」最多，共 " +
        Number(topMethod.cases || 0) + " 起");
    }
    if (topBand) {
      briefParts.push("受害人以 " + topBand.label + " 岁段为主");
    }
    if (topDistrict) {
      briefParts.push(topDistrict.label + " 片区最集中");
    }
    briefParts.push(d.repeat_victims
      ? "重复受害人 " + Number(d.repeat_victims) + " 人，建议优先回访"
      : "暂未发现重复受害人");
    const profilesHtml = (d.method_profiles || []).slice(0, 4)
      .map(function (x) {
        return '<div class="va-profile"><div class="va-profile-hd"><b>' +
          esc(x.label) + "</b><span>" + Number(x.cases || 0) + " 起 · " +
          Number(x.victims || 0) + " 人 · 人均 " +
          esc(psnMoney(x.avg_amount)) + "</span></div>" +
          '<div class="va-profile-tags">' +
            '<span>年龄 ' + esc(x.top_age || "—") + "</span>" +
            '<span>职业 ' + esc(x.top_occupation || "—") + "</span>" +
            '<span>辖区 ' + esc(x.top_district || "—") + "</span>" +
            (Number(x.repeat_victims || 0)
              ? '<span class="warn">重复 ' + Number(x.repeat_victims) +
                " 人 / " + Number(x.repeat_share || 0) + "%</span>" : "") +
          "</div><p>" + esc(x.profile || "") + "</p></div>";
      }).join("");
    root.innerHTML = vaHead(d) +
      '<div class="va-kpis">' +
        '<div class="va-kpi accent"><span>受害人</span><b>' +
          Number(d.victims || 0) + '</b><em class="va-kpi-sub">覆盖 ' +
          methods.length + " 类手法</em></div>" +
        '<div class="va-kpi"><span>受害案件</span><b>' +
          Number(d.cases || 0) + '</b><em class="va-kpi-sub">人均 ' +
          avgCases + " 起</em></div>" +
        '<div class="va-kpi warn"><span>重复受害人</span><b>' +
          Number(d.repeat_victims || 0) + '</b><em class="va-kpi-sub">占比 ' +
          repeatShare + "%</em></div>" +
        '<div class="va-kpi"><span>涉案金额</span><b>' +
          esc(psnMoney(d.amount)) + '</b><em class="va-kpi-sub">人均 ' +
          esc(avgAmount) + "</em></div>" +
      "</div>" +
      '<div class="va-brief"><div class="va-brief-main">' +
        '<span class="va-eyebrow">研判摘要</span><p>' +
        esc(briefParts.join("；")) + "。</p></div>" +
        '<div class="va-brief-facts">' +
          '<div><em>手法数</em><b>' + methods.length + "</b></div>" +
          '<div><em>重复占比</em><b>' + repeatShare + "%</b></div>" +
          '<div><em>人均损失</em><b>' + esc(avgAmount) + "</b></div>" +
        "</div></div>" +
      (profilesHtml
        ? '<section class="card va-profiles"><div class="card-hd">' +
          '<h3>手法 × 人群画像</h3><span class="more">按案件量 · 画像取最高频</span>' +
          '</div><div class="card-bd va-profile-list">' + profilesHtml +
          "</div></section>"
        : "") +
      '<div class="va-grid">' +
        '<section class="card"><div class="card-hd"><h3>高频手法</h3>' +
          '<span class="more">案件占比</span></div>' +
          '<div class="card-bd"><div class="va-chart" id="vaMethodChart"></div>' +
          '<div class="va-legend" id="vaMethodLegend"></div></div></section>' +
        '<section class="card"><div class="card-hd"><h3>受害人群年龄</h3>' +
          '<span class="more">人数' +
          (Number(d.age_missing || 0)
            ? " · 出生缺失 " + Number(d.age_missing) + " 人归入未知" : "") +
          '</span></div><div class="card-bd">' +
          '<div class="va-chart va-age-chart" id="vaAgeChart"></div>' +
          "</div></section>" +
        '<section class="card va-wide"><div class="card-hd"><h3>手法 × 年龄段</h3>' +
          '<span class="more">案件数' +
          (d.suppression && d.suppression.applied
            ? " · 小于 " + Number(d.suppression.threshold || 5) + " 人已抑制"
            : "") +
          '</span></div><div class="card-bd">' +
          '<div class="va-chart va-heat" id="vaMatrixChart"></div>' +
          '<details class="va-table-detail"><summary>查看明细表</summary>' +
          '<div class="va-matrix-wrap"><table class="va-matrix"><thead><tr>' +
          "<th>手法</th><th>合计</th>" + bands.map(function (b) {
            return "<th>" + esc(b) + "</th>";
          }).join("") + "</tr></thead><tbody>" +
          (matrix || '<tr><td colspan="8" class="empty">暂无数据</td></tr>') +
          "</tbody></table></div></details></div></section>" +
        '<section class="card"><div class="card-hd"><h3>辖区分布</h3>' +
          '<span class="more">受害记录' +
          (d.suppression && d.suppression.applied
            ? " · 小于 5 人合并" : "") + "</span></div>" +
          '<div class="card-bd">' +
          '<div class="va-chart va-chart-treemap" id="vaDistrictChart"></div>' +
          "</div></section>" +
        '<section class="card"><div class="card-hd"><h3>职业分布</h3>' +
          '<span class="more">受害记录' +
          (d.suppression && d.suppression.applied
            ? " · 小于 5 人合并" : "") + "</span></div>" +
          '<div class="card-bd">' +
          '<div class="va-chart" id="vaOccChart"></div></div></section>' +
        '<section class="card va-wide"><div class="card-hd"><h3>近 12 周趋势</h3>' +
          '<span class="more">受害案件数</span></div><div class="card-bd">' +
          '<div class="va-chart va-trend-chart" id="vaTrendChart"></div>' +
          "</div></section>" +
        '<section class="card va-wide"><div class="card-hd"><h3>重复受害人</h3>' +
          '<span class="more">Top 20' +
          (d.can_detail === false ? " · 只读角色仅聚合" : "") +
          '</span></div><div class="card-bd">' +
          repeat + "</div></section>" +
      "</div>";
    bindDs();
    vaRenderCharts(d);
  }

  // ── 页切换：只接管已接真数据的页，其余页完全不动 ──────────────────
  const LOADERS = {
    overview: loadOverview,
    cockpit: loadCockpit,
    reports: loadReports,
    clusters: loadClusters,
    graph: loadGraphPage,
    plans: loadPlans,
    persons: loadPersons,
    victim_analysis: loadVictimAnalysis,
  };
  const originalSwitch = FW.switch.bind(FW);
  FW.switch = function (name) {
    // 换页 = 整个 `#pageContainer` 被重写 ⇒ 旧画布必须销毁，否则 ECharts 抱着
    // 一棵已经脱离文档的 DOM 继续画。（2026-11-29 工作台并入图谱页后只剩这一个画布）
    disposeGp();   // 图谱页的画布与在途请求也是「这次页面」的
    vaDisposeCharts();   // 分析页的 ECharts 实例不能跨页残留
    clearTopLayoutBtn();   // 顶栏「布局」只属于总览页，换页必须摘
    originalSwitch(name);
    if (LOADERS[name] && FW.container) {
      // 兜住 loader 自身抛的错：静默失败会让人以为"演示数据就是真的"。
      Promise.resolve(LOADERS[name](FW.container)).catch(function (e) {
        console.error("[live] " + name + " 接线失败", e);
      });
    }
  };

  // ── 开屏引导：由 boot.js 在 `FW.init` **之后**调用 ─────────────────
  // 🔴 为什么不能在本文件末尾直接跑：init 会把 `PACK.foot` 灌进 `#sidebarFoot`，
  //    把此前写进去的心跳 / 领域包核对**整段抹掉，零报错**。所以这两件事必须
  //    挂在 init 之后（boot.js 调 `window.__INV_AFTER_INIT__`）。
  // 首屏页不用在这里补跑：boot 保证本文件在 init **之前**加载 ⇒ init 里那次
  // `FW.switch` 已经走上面的包装、直接进了真数据 loader（幂等就这么来的）。
  let afterInitDone = false;
  window.__INV_AFTER_INIT__ = function () {
    if (afterInitDone) return;
    afterInitDone = true;
    // 数据源心跳与页无关：开屏一次填侧栏；总览卡片复用同一个 Promise。
    loadSourceHealth();
    // 串并待处置角标与页无关：开屏一次，进串并屏/处置后再由 loadClusters 刷新。
    refreshClusterPendingBadge();
    // 领域包核对与页无关：开屏一次（⛔ 别放进 LOADERS，那是按页重跑的）。
    loadPackIdentity();
    // 侧栏账号：真实登录名，⛔ 不写死身份。
    loadIdentity();
  };

  // 兼容旧加载顺序（views.js 末尾 init、live.js 后到）：init 先跑过 ⇒ 首屏
  // 那次 switch 没经过包装，补跑一次 loader。新顺序（boot.js）不会进这里。
  if (FW.current) {
    const startPage = FW.current || location.hash.replace("#", "");
    if (LOADERS[startPage] && FW.container) {
      Promise.resolve(LOADERS[startPage](FW.container)).catch(function (e) {
        console.error("[live] " + startPage + " 接线失败", e);
      });
    }
    window.__INV_AFTER_INIT__();
  }
})();
