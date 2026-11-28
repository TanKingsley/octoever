/* ═══════════════════════════════════════════════════════════════════════
   接真数据：**已接「研判总览」+「研判报告库」+「重复警情与串并」+「研判工作台」**。
   第五页「重点人员与布控」不归本文件管 —— 它没有数据来源（没有人员对象库，
   见 `docs/police-wiring-map.md` §1.11），整页空态直接写在 `views.js::persons()` 里，
   **不是演示数据**。页面顶栏有明示条（`framework/demo-banner.js`），别把这个区别藏起来。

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
   - 工作台 —— `POST /api/v1/entity-graph/query` 真跑一次（要花模型 token）。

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
  const TRIGGER_TEXT = { chat: "即时", schedule: "定时" };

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
      ".rp-grid{grid-template-columns:minmax(290px,1fr) minmax(0,1.45fr);align-items:start}" +
      ".rp-listcard .card-bd.rp-list{padding:4px 10px 8px;max-height:calc(100vh - 232px);overflow:auto}" +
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

  /* ═════════════════════════════════════════════════════════════════════
     串并屏：**只接「人处置了什么」，候选簇接不了 —— 它本来就不落库。**

     `entity_graph/cluster.py::find()` 每次运行现算簇，随 SSE `done.clusters[]`
     下发；`utils/entity_graph_cluster_store.py` 抬头写得很清楚：只落决策、
     不落成员载荷。所以这个屏**没有**候选簇的读端点，硬凑只能造假。
     ⇒ 本页如实显示：① 已处置台账（真数据）② 候选簇从哪来（运行台账的真数字）
        ③ 处置口径（包括"簇 id 会变"这条会让用户以为确认丢了的事）。

     ⚠️ 顺带撤掉两块虚构内容（`views.js` 的 clusters 页）：簇 C-021 的成员明细、
       「串并依据 · 四维权重」。`cluster.py` 里**没有**四维权重这回事（它按
       「共用身份实体 ⇒ 案件集合 ≥ 2」连通分组），画出来的 35/25/20/20 是编的。
     ═════════════════════════════════════════════════════════════════════ */

  const DECISION_TEXT = { confirmed: "已确认并案", excluded: "已排除" };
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

  function decisionHTML(d) {
    const dec = d.decision || "";
    const tagCls = DECISION_TAG[dec] || "";
    const meta = [
      d.username ? "处置人 " + d.username : "",
      d.updated_at || d.created_at ? "时间 " + fmtISO(d.updated_at || d.created_at) : "",
    ].filter(Boolean).join(" · ");
    return (
      '<div class="cluster-item">' +
        '<div class="top"><span class="name">簇 ' + esc(d.cluster_id || "—") + "</span>" +
          '<span class="tag ' + tagCls + '">' + esc(DECISION_TEXT[dec] || dec || "—") + "</span></div>" +
        (meta ? '<div class="dims"><span>' + esc(meta) + "</span></div>" : "") +
        '<div style="font-size:12px;color:var(--ink-3)">' +
          esc(d.note || "（未填备注）") + "</div>" +
      "</div>"
    );
  }

  async function loadClusters(container) {
    const left = cardByTitle(container, "重复警情聚类 · 串并研判");
    if (!left) {
      // 标题被改过 ⇒ 这里什么都不会发生、演示数据继续留在屏上。
      // 只有真机看得出来，所以至少留一声响。
      console.error("[live] 串并屏：没找到「重复警情聚类 · 串并研判」这张卡，接线未生效");
      return;
    }
    const bd = left.querySelector(".card-bd");
    const more = left.querySelector(".card-hd .more");
    const h3 = left.querySelector(".card-hd h3");
    if (!bd) return;
    // 卡片名改实话：这屏不再展示"聚类"，展示的是已经处置过的簇。
    if (h3) h3.textContent = "串并处置台账";

    const rightCol = container.querySelector(".right-col");
    const rightCards = rightCol ? rightCol.querySelectorAll(".card") : [];

    bd.innerHTML = '<div class="empty">正在读取本空间的串并处置记录…</div>';

    const [dec, runs] = await Promise.all([
      fetchSafe("/api/v1/investigation/clusters/decisions?limit=50"),
      fetchSafe("/api/v1/entity-graph/runs?limit=1"),
    ]);

    // ── 左：已处置台账 ────────────────────────────────────────────────
    const rows = dec.ok && dec.data && Array.isArray(dec.data.recent)
      ? dec.data.recent : [];
    if (!dec.ok) {
      if (more) more.textContent = "读取失败";
      bd.innerHTML =
        '<div class="empty">读取失败（' + esc(dec.error) +
        "）。⛔ 这里不会显示演示数据。</div>";
    } else if (!rows.length) {
      // 缺席 ≠ 0 的反面：一条处置行都没有，就是"没人处置过"。
      if (more) more.textContent = "已处置 · 0 条";
      bd.innerHTML =
        '<div class="empty">本空间还没有处置过任何串并簇。<br>' +
        "候选簇不落库：先在「研判工作台」跑一次，候选簇会列在右栏「候选簇处置」里，" +
        "就地确认/排除。" +
        "（图上不画簇、也不能点选；判断按簇 id 记住。）</div>";
    } else {
      if (more) more.textContent = "已处置 · 最近 " + rows.length + " 条";
      bd.innerHTML = rows.map(decisionHTML).join("");
    }

    // ── 右上：候选簇从哪来（用运行台账的真数字说话）──────────────────
    if (rightCards[0]) {
      const c = rightCards[0];
      const t = c.querySelector(".card-hd h3");
      const m = c.querySelector(".card-hd .more");
      const b = c.querySelector(".card-bd");
      if (t) t.textContent = "候选簇从哪来";
      if (m) m.textContent = "运行台账";
      if (b) {
        if (!runs.ok) {
          b.innerHTML =
            '<div class="empty">运行台账读取失败（' + esc(runs.error) +
            "）。⛔ 不猜「还没跑过」还是「跑了没候选」。</div>";
        } else {
          const total = Number((runs.data && runs.data.total) || 0);
          const last = (runs.data && runs.data.items && runs.data.items[0]) || null;
          if (!total || !last) {
            b.innerHTML =
              '<p>本空间还没跑过研判 ⇒ 也就没有候选簇。</p>' +
              '<p class="src-note">候选簇由每次运行现算（研判引擎的 cluster 模块），' +
              "结果图不落库。要处置请到「研判工作台」跑一次 —— " +
              "候选簇会列在右栏「候选簇处置」里（图上不画簇，判断按簇 id 记住）。</p>";
          } else {
            b.innerHTML =
              "<p>本空间共 <b>" + total + "</b> 次研判运行；最近一次 " +
                esc(fmtISO(last.created_at) || "—") +
                "，产出 " + Number(last.nodes || 0) + " 个节点 / " +
                Number(last.edges || 0) + " 条边。</p>" +
              (last.question
                ? '<p class="src-note">问句：' + esc(String(last.question).slice(0, 120)) + "</p>"
                : "") +
              '<p class="src-note">🔴 候选簇随那次运行的结束帧下发，' +
              "结果图不落库 ⇒ 这个屏读不到候选，只能读处置。" +
              "要处置请到「研判工作台」跑一次，候选簇会列在右栏「候选簇处置」里。</p>";
          }
        }
      }
    }

    // ── 右下：处置口径（把"确认为什么会不见"事先说清）────────────────
    if (rightCards[1]) {
      const c = rightCards[1];
      const t = c.querySelector(".card-hd h3");
      const m = c.querySelector(".card-hd .more");
      const b = c.querySelector(".card-bd");
      if (t) t.textContent = "处置口径";
      if (m) m.textContent = "三态";
      if (b) {
        b.innerHTML =
          "<p>已确认并案 / 已排除 —— 一个簇只留<b>最新一次</b>判断（再判即覆盖，不追加历史）。</p>" +
          "<p>转待核 = <b>删行</b> ⇒ 界面回到「待确认」。库里没有「待确认」这个状态，" +
          "「没行」就是没判。</p>" +
          '<p class="src-note">🔴 簇 id = sha1(排序后的节点 id) 前 8 位 ⇒ <b>成员一变，id 就变</b>。' +
          "所以上一轮的处置只对成员完全一样的新簇有效 —— 「我确认过的簇怎么没了」" +
          "通常是这一轮的簇成员变了，不是记录丢了。</p>";
      }
    }
  }

  /* ═════════════════════════════════════════════════════════════════════
     工作台：真发起一次研判（`POST /api/v1/entity-graph/query`，SSE）。

     ## 为什么整页重画

     `views.js` 的三栏是写死的：线索入池 5 条、手画 SVG 图谱、结论「置信度 0.87」。
     任何一块留着，都会让人以为"这是这次运行的结果" ⇒ 整块换成自己的骨架
     （沿用 `.workbench / .wb-pane / .card` 这些类，外观与其余页一致）。

     ## 两个刻意的取舍

     1. **图谱只在 `done` 时画一次**，不按 `graph_delta` 逐步重画。增量合并的语义
        （added / merged / pending / dropped）在服务端 `graph.py::merge_step`，
        前端再实现一遍就是第二份真值。**最终图**就在 `done.graph` 里，逐字节等于
        服务端那份 ⇒ 运行过程中看不到图在长，`graph_delta` 只用来数增量。
     2. **option 走 `entity-graph-option.js`**（研判图谱页与对话内嵌卡共用的那份，
        此处是逐字节拷贝）⇒ 视觉口径不与产品内那两张图漂移。
        ⚠️ 指标类**图表**仍必须走服务端 `build_option`；这是图谱，不是图表。

     ⚠️ 真跑会调模型、花额度 —— 按钮与提示都写明，⛔ 不写"演示"。
     ═════════════════════════════════════════════════════════════════════ */

  const STEP_STATE_TEXT = {
    ok: "完成", empty: "0 行", denied: "被拒", failed: "失败", truncated: "截断",
  };
  /** 图谱实例。换页 / 重跑都要 dispose，否则 ECharts 会在旧容器上继续画。 */
  let wbChart = null;
  let wbOptionMod = null;
  /** 最近一次 `done` 载荷 —— 导出证据包 / 下载摘要 / 簇处置都以它为准。
   *  ⛔ 不要从屏上文字反推：屏上只有计数与摘要，包里要的是原样载荷。 */
  let wbDone = null;
  /** 本图候选簇的处置记录（cluster_id → item）；读失败时 `wbDecOk=false`。 */
  let wbDecisions = {};
  let wbDecOk = true;
  let wbClusterBusy = "";
  let wbClusterErr = "";
  /** 本图候选簇（最多列 20 组；其余只说数量，⛔ 不静默丢）。 */
  let wbClusterList = [];
  let wbClusterTruncated = 0;

  function loadOptionLib() {
    if (!wbOptionMod) {
      // 图谱 option 的唯一真值在 `frontend-agent/src/lib/entity-graph-option.js`，
      // 这份是拷贝（见该文件抬头）。⛔ 别在这里另写一套 option。
      wbOptionMod = import("/static/investigation-dist/framework/entity-graph-option.js");
    }
    return wbOptionMod;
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

  /** 极简 Markdown（`done.brief` 是服务端确定性生成的，只有标题/列表/粗体/代码）。 */
  function mdLite(src) {
    const lines = String(src || "").split(/\r?\n/);
    let out = "";
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line || /^```/.test(line)) continue;
      if (/^#{1,6}\s+/.test(line)) {
        out += "<h4>" + inlineMd(line.replace(/^#{1,6}\s+/, "")) + "</h4>";
      } else if (/^[-*]\s+/.test(line)) {
        out += "<p>· " + inlineMd(line.replace(/^[-*]\s+/, "")) + "</p>";
      } else if (/^\|/.test(line)) {
        // 表格行：不解析列宽，整行给出来也比丢掉强（brief 里有统计表）。
        out += '<p class="src-note">' + inlineMd(line.replace(/\|/g, " ")) + "</p>";
      } else {
        out += "<p>" + inlineMd(line) + "</p>";
      }
    }
    return out;
  }

  function inlineMd(s) {
    return esc(s)
      .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
      .replace(/`([^`]+)`/g, "$1");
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

  function disposeChart() {
    if (wbChart) {
      try { wbChart.dispose(); } catch (e) { /* 容器已换过就算了 */ }
      wbChart = null;
    }
  }

  async function drawGraph(container, graph, legend) {
    const el = container.querySelector("#wbGraph");
    if (!el) return;
    const nodes = (graph && graph.nodes) || [];
    if (!nodes.length) {
      el.innerHTML =
        '<div class="empty">这次运行没有产出节点。<br>' +
        "换个问法，或先确认数据源里有可关联的实体（本空间也可先跑一次绑定体检）。</div>";
      return;
    }
    if (typeof window.echarts === "undefined") {
      el.innerHTML =
        '<div class="empty">画布库没加载（/static/js/lib/echarts/echarts.min.js）' +
        "—— 是图没画出来，不是没有数据。</div>";
      return;
    }
    let mod;
    try {
      mod = await loadOptionLib();
    } catch (e) {
      el.innerHTML =
        '<div class="empty">图谱规格模块加载失败（' + esc(e.message) +
        "）。图的形状由它决定，⛔ 这里不另画一套。</div>";
      return;
    }
    // ⚠️ 返回的是 `{option, drawnCount, hiddenCount, ...}` 而**不是** option 本身。
    //    直接把整个返回值喂给 `setOption` ⇒ 画布全空、零报错（ECharts 忽略不认识的键）。
    const built = mod.buildGraphOption({ graph: graph, legend: legend });
    if (!built || !built.option) {
      el.innerHTML =
        '<div class="empty">图谱规格没给出 option（该模块的接口变了？）—— 图没画，不是没数据。</div>';
      return;
    }
    disposeChart();
    el.innerHTML = "";
    wbChart = window.echarts.init(el, null, { renderer: "canvas" });
    wbChart.setOption(built.option, true);
    if (unmanageEdgeLabels(wbChart)) {
      const z = Number(wbChart.getOption().series[0].zoom) || 1;
      wbChart.setOption({ series: [{ zoom: z }] });
    }
    const more = container.querySelector("#wbGraphMore");
    if (more && Number(built.hiddenCount || 0) > 0) {
      // 图上上限是 120 点（`MAX_DRAWN`）—— 少画了多少必须说出来。
      more.textContent += "（另有 " + Number(built.hiddenCount) + " 点未画）";
    }
    // 容器刚被塞进 DOM，首帧宽度可能是 0 ⇒ 下一帧再量一次。
    requestAnimationFrame(function () { if (wbChart) wbChart.resize(); });
  }

  function stepRowHTML(step) {
    const st = step.state || "";
    return (
      '<div class="wb-step" data-step="' + Number(step.step_id || 0) + '">' +
        '<span class="n">第 ' + Number(step.step_id || 0) + " 步</span>" +
        '<span class="s">' + esc(STEP_STATE_TEXT[st] || st || "—") + "</span>" +
        '<span class="m">' +
          (Number(step.row_count || 0) ? Number(step.row_count) + " 行 · " : "") +
          Number(step.elapsed_ms || 0) + " ms</span>" +
      "</div>"
    );
  }

  function conclusionHTML(done) {
    const term = (done && done.termination) || {};
    const stats = (done && done.stats) || {};
    const clusters = ((done && done.clusters) || {}).clusters || [];
    const negatives = (done && done.negatives) || [];
    const parts = [];
    parts.push(
      "<h4>这次运行</h4>" +
      "<p>终止：" + esc(term.message || term.reason || "—") + "</p>" +
      "<p>节点 " + Number(stats.nodes || 0) + " · 边 " + Number(stats.edges || 0) +
        " · 自选边 " + Number(stats.custom_edges || 0) +
        " · 用掉 " + Number(stats.steps_used || 0) + " 步 · " +
        Number(stats.elapsed_ms || 0) + " ms</p>"
    );
    if (Number(stats.unresolved || 0)) {
      parts.push(
        '<p class="src-note">还有 ' + Number(stats.unresolved) +
        " 条边两端没同时出现（悬挂），⛔ 它们不在图上。</p>"
      );
    }
    if (clusters.length) {
      parts.push("<h4>本次现算的串并簇</h4>");
      for (let i = 0; i < Math.min(clusters.length, 5); i++) {
        const c = clusters[i];
        parts.push(
          "<p>· " + esc(c.label || c.id) + "（" +
          Number((c.cases || []).length) + " 起 · " +
          Number(c.size || 0) + " 个实体）</p>"
        );
      }
      parts.push(
        '<p class="src-note">簇<b>不落库</b>：这一轮的簇只活在这次运行里。' +
        "处置留痕在「重复警情与串并」页，读的是人做过的判断，不是候选簇本身。</p>"
      );
    }
    if (negatives.length) {
      parts.push(
        '<p class="src-note">负证据 ' + negatives.length +
        " 项：查过了、没有 ⇒ 与「没查」不是一回事（明细见左侧步骤）。</p>"
      );
    }
    if (done && done.brief) {
      parts.push("<h4>取证摘要</h4>" + mdLite(done.brief));
    }
    // 处置区放在结论之后：候选簇只在这次运行的 done 里，判断却要落库 ⇒
    // 「看这一次」和「记住上一次」在同一栏，用户不必来回换屏。
    return parts.join("") + '<div class="wb-cluster-acts" id="wbClusterActs"></div>';
  }

  /** 导出条：拿到 `done` 之后才出现 —— 过程没跑完就导出，包里会缺最后几步。 */
  function showWbOut(done) {
    const bar = document.getElementById("wbOut");
    if (!bar) return;
    bar.hidden = false;
    const briefBtn = document.getElementById("wbBrief");
    if (briefBtn) {
      const has = !!(done && typeof done.brief === "string" && done.brief.trim());
      briefBtn.disabled = !has;
      briefBtn.title = has ? "后端 done.brief 原文"
                           : "这次运行没有取证摘要（brief 为空）";
    }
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

  /** 取证摘要 = 后端 `done.brief` 原文；文件名带 request_id，便于与审计对账。 */
  function downloadWbBrief() {
    if (!wbDone || typeof wbDone.brief !== "string" || !wbDone.brief.trim()) return;
    const stamp = String(wbDone.request_id ||
      new Date().toISOString().slice(0, 19).replace(/[:T]/g, ""));
    downloadBlob(new Blob([wbDone.brief], { type: "text/markdown;charset=utf-8" }),
                 "研判摘要-" + stamp + ".md");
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

  async function exportWbPack() {
    if (!wbDone) return;
    const btn = document.getElementById("wbZip");
    const note = document.getElementById("wbOutNote");
    if (btn) { btn.disabled = true; btn.textContent = "打包中…"; }
    if (note) note.textContent = "";
    try {
      const resp = await fetch("/api/v1/entity-graph/export", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(evidencePayload(wbDone)),
      });
      if (!resp.ok) {
        let detail = "";
        try { const j = await resp.json(); detail = j.detail || j.error || ""; }
        catch (e) { /* 非 JSON（网关页之类）就用状态码 */ }
        if (note) note.textContent = "导出失败：" + (detail || ("HTTP " + resp.status));
        return;
      }
      const blob = await resp.blob();
      const cd = resp.headers.get("Content-Disposition") || "";
      const m = /filename="?([^";]+)"?/.exec(cd);
      downloadBlob(blob, (m && m[1]) || "entity-graph-evidence.zip");
    } catch (e) {
      if (note) note.textContent = "导出失败：" + ((e && e.message) || e);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "导出证据包（zip）"; }
    }
  }

  // ── 候选簇处置（在图上直接判，不必再回调度）─────────────────────────
  const WB_DECISION_TEXT = { confirmed: "已确认并案", excluded: "已排除" };

  function paintWbClusters() {
    const box = document.getElementById("wbClusterActs");
    if (!box || !wbClusterList.length) {
      if (box) box.innerHTML = "";
      return;
    }
    const rows = wbClusterList.map(function (c) {
      const it = wbDecisions[c.id];
      const dec = it ? it.decision : "";
      const dis = wbClusterBusy ? " disabled" : "";
      const tone = !wbDecOk ? "" :
        (dec === "confirmed" ? "green" : dec === "excluded" ? "red" : "");
      return '<div class="wb-cluster" data-cid="' + esc(c.id || "") + '">' +
        '<div class="wb-cluster-hd">' +
          '<span class="name">' + esc(c.label || c.id || "—") + "</span>" +
          '<span class="meta">' + Number(c.size || 0) + " 个实体 · " +
            Number((c.cases || []).length) + " 起</span>" +
          '<span class="tag ' + tone + '">' +
            (wbDecOk ? esc(WB_DECISION_TEXT[dec] || "待确认") : "处置读取失败") +
          "</span>" +
        "</div>" +
        '<div class="acts">' +
          '<button class="btn sm" type="button" data-wb-act="confirmed"' + dis + ">确认并案</button>" +
          '<button class="btn sm" type="button" data-wb-act="excluded"' + dis + ">排除</button>" +
          (dec ? '<button class="btn sm" type="button" data-wb-act="clear"' + dis + ">转待核</button>" : "") +
        "</div></div>";
    });
    box.innerHTML = '<h4>候选簇处置</h4>' +
      '<p class="src-note">候选簇不落库；判断按簇 id 记住（成员一变 id 就变）。' +
      (wbClusterTruncated ? " 另有 " + wbClusterTruncated + " 组未列出。" : "") + "</p>" +
      (wbClusterErr ? '<p class="wb-cluster-err">' + esc(wbClusterErr) + "</p>" : "") +
      rows.join("");
    box.onclick = function (e) {
      const btn = e.target.closest("[data-wb-act]");
      if (!btn || !box.contains(btn)) return;
      const row = btn.closest(".wb-cluster");
      if (!row) return;
      const cid = row.dataset.cid || "";
      const act = btn.dataset.wbAct;
      if (act === "clear") clearWbDecision(cid);
      else setWbDecision(cid, act);
    };
  }

  async function loadWbDecisions(ids) {
    const box = document.getElementById("wbClusterActs");
    const list = (ids || []).filter(Boolean);
    if (!box) return;
    if (!list.length) { wbDecisions = {}; wbDecOk = true; paintWbClusters(); return; }
    box.innerHTML = '<h4>候选簇处置</h4><p class="src-note">正在读取处置记录…</p>';
    try {
      const r = await fetch("/api/v1/investigation/clusters/decisions?cluster_ids=" +
                            encodeURIComponent(list.join(",")),
                            { credentials: "same-origin" });
      if (!r.ok) throw new Error("HTTP " + r.status);
      const j = await r.json();
      const m = {};
      for (const it of (j.items || [])) m[it.cluster_id] = it;
      wbDecisions = m;
      wbDecOk = true;
    } catch (e) {
      // 🔴 读不到不许把每个簇画成「待确认」——那是把未知说成未判。
      wbDecisions = {};
      wbDecOk = false;
      wbClusterErr = "读取处置记录失败（" + ((e && e.message) || e) +
        "）—— ⛔ 不把未知画成「待确认」。";
    }
    paintWbClusters();
  }

  async function setWbDecision(cid, decision) {
    if (!cid || wbClusterBusy) return;
    wbClusterBusy = cid;
    wbClusterErr = "";
    paintWbClusters();
    try {
      const r = await fetch("/api/v1/investigation/clusters/decision", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cluster_id: cid, decision: decision, note: "" }),
      });
      let j = null;
      try { j = await r.json(); } catch (e) { /* 非 JSON */ }
      if (!r.ok) throw new Error((j && (j.detail || j.error)) || ("HTTP " + r.status));
      const next = Object.assign({}, wbDecisions);
      next[cid] = (j && j.item) || { cluster_id: cid, decision: decision };
      wbDecisions = next;
      wbDecOk = true;
    } catch (e) {
      wbClusterErr = "保存失败：" + ((e && e.message) || e);
    } finally {
      wbClusterBusy = "";
      paintWbClusters();
    }
  }

  async function clearWbDecision(cid) {
    if (!cid || wbClusterBusy) return;
    wbClusterBusy = cid;
    wbClusterErr = "";
    paintWbClusters();
    try {
      const r = await fetch("/api/v1/investigation/clusters/decisions/" +
                            encodeURIComponent(cid),
                            { method: "DELETE", credentials: "same-origin" });
      if (!r.ok) {
        let detail = "";
        try { const j = await r.json(); detail = j.detail || ""; } catch (e) { /* 非 JSON */ }
        throw new Error(detail || ("HTTP " + r.status));
      }
      const next = Object.assign({}, wbDecisions);
      delete next[cid];
      wbDecisions = next;
      wbDecOk = true;
    } catch (e) {
      wbClusterErr = "转待核失败：" + ((e && e.message) || e);
    } finally {
      wbClusterBusy = "";
      paintWbClusters();
    }
  }

  function renderClusterActs(done) {
    const box = document.getElementById("wbClusterActs");
    if (!box) return;
    const cs = (((done && done.clusters) || {}).clusters) || [];
    wbClusterList = cs.filter(function (c) { return c && c.id; }).slice(0, 20);
    wbClusterTruncated = Math.max(0, cs.length - wbClusterList.length);
    if (!wbClusterList.length) { box.innerHTML = ""; return; }
    loadWbDecisions(wbClusterList.map(function (c) { return c.id; }));
  }

  async function startRun(container) {
    const input = container.querySelector("#wbQ");
    const go = container.querySelector("#wbGo");
    const note = container.querySelector("#wbNote");
    const stepList = container.querySelector("#wbStepList");
    const stepTag = container.querySelector("#wbStepTag");
    const graphMore = container.querySelector("#wbGraphMore");
    const concl = container.querySelector("#wbConcl");
    if (!input || !go) return;

    const question = String(input.value || "").trim();
    if (!question) {
      if (note) note.textContent = "先写一句要研判什么（例：找出与 138**** 相关的案件）";
      input.focus();
      return;
    }

    go.disabled = true;
    go.textContent = "研判中…";
    // 上一轮的导出与处置都属于上一张图 ⇒ 新一次开跑先清掉，别让旧按钮导出旧包。
    wbDone = null;
    wbDecisions = {};
    wbDecOk = true;
    wbClusterBusy = "";
    wbClusterErr = "";
    const outBar = container.querySelector("#wbOut");
    if (outBar) outBar.hidden = true;
    const outNote = container.querySelector("#wbOutNote");
    if (outNote) outNote.textContent = "";
    const oldActs = container.querySelector("#wbClusterActs");
    if (oldActs) oldActs.innerHTML = "";
    if (note) note.textContent = "正在调用模型并生成查询，可能要几十秒…";
    if (stepList) stepList.innerHTML = "";
    if (concl) concl.innerHTML = '<p class="src-note">运行中 —— 结论在结束时给。</p>';
    if (graphMore) graphMore.textContent = "运行中";
    disposeChart();
    const graphEl = container.querySelector("#wbGraph");
    if (graphEl) graphEl.innerHTML = '<div class="empty">图在运行结束时画。</div>';

    let legend = null;
    let doneEvent = null;
    let deltaCount = { nodes: 0, edges: 0 };

    try {
      const res = await fetch("/api/v1/entity-graph/query", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ question: question }),
      });
      if (!res.ok) {
        let detail = "HTTP " + res.status;
        try {
          const j = await res.json();
          detail += j && j.detail ? " · " + j.detail : "";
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
          const line = frame.split("\n").find(function (l) { return l.indexOf("data:") === 0; });
          if (!line) continue;
          let ev;
          try {
            ev = JSON.parse(line.slice(5).trim());
          } catch (e) {
            continue;
          }
          const name = ev && ev.event;
          const data = (ev && ev.data) || {};
          if (name === "query_started") {
            legend = data.legend || null;
            if (stepTag) {
              stepTag.textContent = "预算 " + Number(data.steps || 0) + " 步 / 深度 " +
                Number(data.depth || 0) + (data.clamped ? "（已夹到上限）" : "");
            }
          } else if (name === "step_started") {
            if (stepList) {
              stepList.insertAdjacentHTML("beforeend",
                '<div class="wb-step" data-step="' + Number(data.step_id || 0) +
                '"><span class="n">第 ' + Number(data.step_id || 0) + " 步</span>" +
                '<span class="s">进行中</span><span class="m">…</span></div>');
            }
          } else if (name === "step_result") {
            if (stepList) {
              const old = stepList.querySelector('[data-step="' + Number(data.step_id || 0) + '"]');
              if (old) old.outerHTML = stepRowHTML(data);
              else stepList.insertAdjacentHTML("beforeend", stepRowHTML(data));
            }
          } else if (name === "graph_delta") {
            deltaCount.nodes += (data.added_nodes || []).length;
            deltaCount.edges += (data.added_edges || []).length;
            if (graphMore) {
              graphMore.textContent = "新增 " + deltaCount.nodes + " 点 / " +
                deltaCount.edges + " 边（图在结束时画）";
            }
          } else if (name === "done") {
            doneEvent = data;
          }
        }
      }
    } catch (e) {
      if (concl) {
        concl.innerHTML =
          "<h4>没跑起来</h4><p>" + esc(e.message) + "</p>" +
          '<p class="src-note">⛔ 这里不会显示演示结论。确认已登录、本空间开通了智能调度，' +
          "且数据源可用。</p>";
      }
      if (note) note.textContent = "读取失败：" + e.message;
      go.disabled = false;
      go.textContent = "开始研判";
      return;
    }

    if (note) note.textContent = "已完成 —— 图与结论都来自这一次运行。";

    if (doneEvent) {
      if (concl) concl.innerHTML = conclusionHTML(doneEvent);
      // 导出与簇处置都只认这一份原样载荷（⛔ 不从屏上文字反推）。
      wbDone = doneEvent;
      showWbOut(doneEvent);
      renderClusterActs(doneEvent);
      const g = doneEvent.graph || {};
      // ⚠️ 先写计数再画图：`drawGraph` 会在后面追加「另有 N 点未画」，
      //    反过来写会把那句覆盖掉（少画了多少就没人知道了）。
      if (graphMore) {
        graphMore.textContent = Number((g.nodes || []).length) + " 点 / " +
          Number(((g.edges || []).length + ((g.custom_edges || []).length))) + " 边";
      }
      await drawGraph(container, g, legend);
    } else {
      if (concl) concl.innerHTML =
        '<p class="src-note">流结束了但没收到结束帧 —— 这次结果不完整，⛔ 别当成功。</p>';
      if (graphMore) graphMore.textContent = "不完整";
    }

    go.disabled = false;
    go.textContent = "开始研判";
  }

  /** 整页换骨：三栏都换成真实容器，然后把按钮接上。 */
  async function loadWorkbench(container) {
    if (!container.querySelector(".workbench")) {
      console.error("[live] 工作台：没找到 .workbench 骨架，接线未生效");
      return;
    }
    injectWorkbenchStyle();
    // ⚠️ 换掉整页 = 把写死的线索/图谱/结论一起撤掉。⛔ 别只换其中一栏：
    //    留下的那一栏会和真实结果并排放，读者分不清哪块是真的。
    container.innerHTML =
      '<div class="wb-bar">' +
        '<input id="wbQ" type="text" maxlength="2000" ' +
          'placeholder="用一句话说要研判什么（如：找出与 138****2211 相关的案件）">' +
        '<button class="btn primary" id="wbGo" type="button">开始研判</button>' +
      "</div>" +
      '<div class="wb-note" id="wbNote">真跑一次会调用模型并消耗额度；结果图不落库，刷新即丢。</div>' +
      '<div class="wb-out" id="wbOut" hidden>' +
        '<button class="btn sm" id="wbBrief" type="button">下载取证摘要</button>' +
        '<button class="btn sm" id="wbZip" type="button">导出证据包（zip）</button>' +
        '<span class="wb-out-note" id="wbOutNote"></span>' +
      "</div>" +
      '<div class="workbench">' +
        '<div class="card wb-pane">' +
          '<div class="card-hd"><h3>研判步骤</h3><span class="tag" id="wbStepTag">待开始</span></div>' +
          '<div class="wb-scroll" id="wbStepList">' +
            '<div class="empty">还没跑。</div>' +
          "</div>" +
        "</div>" +
        '<div class="card wb-pane">' +
          '<div class="card-hd"><h3>关联图谱</h3><span class="more" id="wbGraphMore">—</span></div>' +
          '<div class="wb-scroll" style="padding:0">' +
            '<div class="graph-stage" id="wbGraph">' +
              '<div class="empty">跑一次就会出图。</div>' +
            "</div>" +
          "</div>" +
        "</div>" +
        '<div class="card wb-pane wb-right">' +
          '<div class="card-hd"><h3>研判结论</h3></div>' +
          '<div class="wb-scroll wb-concl" id="wbConcl">' +
            '<p class="src-note">结论由这次运行产出；没跑之前这里不写任何话。</p>' +
          "</div>" +
        "</div>" +
      "</div>";

    if (wbChart) disposeChart();
    const go = container.querySelector("#wbGo");
    const input = container.querySelector("#wbQ");
    if (go) go.addEventListener("click", function () { startRun(container); });
    if (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") startRun(container);
      });
      input.focus();
    }
    const briefBtn = container.querySelector("#wbBrief");
    const zipBtn = container.querySelector("#wbZip");
    if (briefBtn) briefBtn.addEventListener("click", downloadWbBrief);
    if (zipBtn) zipBtn.addEventListener("click", exportWbPack);
  }

  /** 样式从 JS 注入 —— `framework.css` 要继续能与设计源码逐字比对。 */
  function injectWorkbenchStyle() {
    if (document.getElementById("live-wb-style")) return;
    const st = document.createElement("style");
    st.id = "live-wb-style";
    st.textContent =
      ".wb-bar{display:flex;gap:10px;align-items:center;margin-bottom:6px}" +
      ".wb-bar input{flex:1;border:1px solid var(--line);border-radius:8px;padding:9px 12px;" +
        "font-size:13.5px;background:var(--panel);color:var(--ink);font-family:var(--font)}" +
      ".wb-bar input:focus{outline:none;border-color:var(--accent);" +
        "box-shadow:0 0 0 3px var(--accent-soft)}" +
      ".wb-note{font-size:12px;color:var(--ink-3);margin-bottom:12px}" +
      // 🔴 顶部常驻明示条吃掉 30px（`framework.css:125` 写死 100vh 算式）⇒ 这里同步减。
      ".workbench{height:calc(100vh - 56px - 44px - 30px - 48px)}" +
      ".graph-stage{min-height:340px}" +
      ".wb-step{display:flex;gap:8px;align-items:baseline;padding:7px 2px;" +
        "border-bottom:1px solid var(--rule-soft);font-size:12.5px}" +
      ".wb-step .n{color:var(--ink-3);min-width:56px}" +
      ".wb-step .s{font-weight:600}" +
      ".wb-step .m{color:var(--ink-3);margin-left:auto;white-space:nowrap}" +
      ".wb-out{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:10px}" +
      ".wb-out[hidden]{display:none}" +
      ".wb-out-note{font-size:12px;color:var(--ink-3)}" +
      ".wb-cluster-acts{margin-top:12px;border-top:1px solid var(--rule-soft);padding-top:8px}" +
      ".wb-cluster{padding:7px 0;border-bottom:1px solid var(--rule-soft)}" +
      ".wb-cluster-hd{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline}" +
      ".wb-cluster-hd .name{font-weight:600;font-size:12.5px;color:var(--ink)}" +
      ".wb-cluster-hd .meta{font-size:12px;color:var(--ink-3)}" +
      ".wb-cluster-hd .tag{margin-left:auto}" +
      ".wb-cluster .acts{display:flex;gap:5px;justify-content:flex-end;margin-top:5px}" +
      ".wb-cluster-err{font-size:12px;color:var(--red);margin:6px 0}" +
      ".wb-concl h4{font-size:13px;margin:12px 0 4px}" +
      ".wb-concl p{font-size:12.5px;color:var(--ink-2);margin-bottom:5px}" +
      ".wb-concl .src-note{color:var(--ink-3);font-size:12px}";
    document.head.appendChild(st);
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
        .then(function (r) { paintSourceHealth(r); return r; });
    }
    return srcHealthPromise;
  }

  /** 一份口径，给总览「数据源接入」卡。`probed` 是**已探测**数（⛔ 不是配置总数）。 */
  function srcSummary(d) {
    const items = (d && Array.isArray(d.items)) ? d.items : [];
    const probed = items.filter(function (s) { return s && s.health; });
    const online = probed.filter(function (s) { return s.health.ok; }).length;
    return {
      items: items,
      probed: probed.length,
      online: online,
      never: items.length - probed.length,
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
      line.title = "数据源健康：读取失败（⛔ 不等于连不上）";
      line.innerHTML = '<span class="dot" style="background:var(--dot-idle)"></span>' +
        " 数据源读取失败";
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
      short = "数据源 " + s.online + "/" + s.probed;
      dot = s.online === s.probed ? "var(--dot-ok)" : "var(--red)";
    }
    line.title = txt;
    line.innerHTML = '<span class="dot" style="background:' + dot + '"></span> ' + esc(short);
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
          '去 <a href="#graph">研判图谱</a> 或 <a href="#workbench">研判工作台</a> 跑一次。';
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
        "font:12.5px/1 system-ui,-apple-system,'PingFang SC',sans-serif;" +
        "color:var(--ink-2);background:var(--panel);border:1px solid var(--line);" +
        "border-radius:999px;padding:5px 10px;white-space:nowrap}" +
      ".ov-top-lay:hover{color:var(--accent);border-color:var(--accent)}" +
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
      const role = String((u && u.role) || "");
      box.title = "当前账号" + (role ? " · 角色码 " + role : "");
      box.innerHTML = '<div class="avatar">' + esc(name.charAt(0).toUpperCase()) + "</div>" +
        "<div><strong>" + esc(name) + '</strong> <span class="muted">' +
        esc(ROLE_TEXT[role] || role || "当前账号") + "</span></div>";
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

  function disposeGp() {
    if (gpAbort) {
      try { gpAbort.abort(); } catch (e) { /* 已经结束 */ }
      gpAbort = null;
    }
    if (gpChart) {
      try { gpChart.dispose(); } catch (e) { /* 容器已经换掉 */ }
      gpChart = null;
    }
    gpData = [];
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
      ".gp-seeds{display:flex;flex-direction:column;gap:6px;margin:8px 0}",
      ".gp-seedrow{display:flex;gap:6px;align-items:center}",
      ".gp-input{flex:1;min-width:0;padding:6px 9px;border:1px solid var(--line);" +
        "border-radius:7px;background:var(--surface-2);color:var(--ink);font-size:12.5px}",
      ".gp-input.gp-type{flex:0 0 140px}",
      ".gp-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}",
      ".gp-numwrap{font-size:12px;color:var(--ink-3);display:flex;align-items:center;gap:5px}",
      ".gp-num{width:66px;padding:5px 7px;border:1px solid var(--line);border-radius:6px;" +
        "background:var(--surface-2);color:var(--ink);font-size:12.5px}",
      ".gp-note{font-size:12.5px;color:var(--ink-3);line-height:1.6;margin-top:6px}",
      ".gp-note.bad{color:var(--red)}",
      ".gp-tools{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-bottom:8px}",
      ".gp-find{width:150px;padding:5px 8px;border:1px solid var(--line);border-radius:6px;" +
        "background:var(--surface-2);color:var(--ink);font-size:12.5px}",
      ".gp-chip.on{border-color:var(--accent);color:var(--accent);background:var(--accent-soft)}",
      ".gp-canvas{height:520px;border:1px solid var(--rule-soft);border-radius:10px;" +
        "background:var(--surface-2);overflow:hidden;position:relative}",
      ".gp-side{display:flex;flex-direction:column;gap:12px;min-width:0}",
      ".gp-step-row{cursor:pointer;display:flex;gap:8px;align-items:baseline;padding:5px 7px;" +
        "border-radius:6px;font-size:12.5px}",
      ".gp-step-row:hover{background:var(--accent-soft)}",
      ".gp-step-row.on{background:var(--accent-soft);outline:1px solid var(--accent)}",
      ".gp-step-row .n{color:var(--ink-3);flex:0 0 52px}",
      ".gp-step-row .m{margin-left:auto;color:var(--ink-3)}",
      ".gp-chips{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}",
      ".gp-legend{font-size:12px;color:var(--ink-3);line-height:1.75;margin-top:8px}",
      ".gp-merge{border:1px solid var(--rule-soft);border-radius:8px;padding:8px 10px;" +
        "margin-bottom:8px;font-size:12.5px;line-height:1.6}",
      ".gp-merge .acts{display:flex;gap:6px;margin-top:6px;flex-wrap:wrap}",
      ".gp-run{cursor:pointer;padding:6px 4px;border-bottom:1px solid var(--rule-soft);" +
        "font-size:12.5px;line-height:1.6}",
      ".gp-run:hover{background:var(--accent-soft)}",
      ".gp-run .top{display:flex;gap:8px;align-items:baseline}",
      ".gp-run .q{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
      ".gp-run .meta{color:var(--ink-3);font-size:12px;margin-top:3px;display:flex;gap:10px;flex-wrap:wrap}",
      ".gp-pre{margin:6px 0 0;padding:8px;border-radius:6px;background:var(--surface-2);" +
        "border:1px solid var(--rule-soft);font-size:11.5px;line-height:1.55;overflow:auto;max-height:160px}",
      ".gp-pathbar{font-size:12.5px;color:var(--ink-3);margin-bottom:8px}",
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
      rows: {},
      order: [],
      selected: 0,
      hitSteps: [],
      focus: null,
      pathMode: false,
      pathPicks: [],
      timeMode: false,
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
      runsOpen: {},
      sig: "",
      seq: 0,
    };

    container.innerHTML =
      '<section class="card" style="margin-bottom:14px"><div class="card-hd">' +
        "<h3>研判图谱</h3><span class=\"tag\" id=\"gpStateTag\">尚未运行</span></div>" +
        '<div class="card-bd">' +
          '<textarea id="gpQ" class="gp-q" rows="2" placeholder="写一句要研判什么。例：找出与这批号码相关的案件和嫌疑人；' +
            "某账户近三个月的资金去向\"></textarea>" +
          '<div id="gpSeeds" class="gp-seeds"></div>' +
          '<div class="gp-row">' +
            '<button type="button" class="btn sm" id="gpAddSeed">+ 起始实体</button>' +
            '<label class="gp-numwrap">跳数 <input id="gpDepth" class="gp-num" type="number" min="1" placeholder="默认"></label>' +
            '<label class="gp-numwrap">步数 <input id="gpSteps" class="gp-num" type="number" min="1" placeholder="默认"></label>' +
            '<span class="src-note">留空 = 平台默认上限；起始实体可空（纯条件题）</span>' +
            '<span style="margin-left:auto"></span>' +
            '<button type="button" class="btn primary sm" id="gpGo">开始研判</button>' +
            '<button type="button" class="btn sm" id="gpStop" hidden>停止</button>' +
          "</div>" +
          '<div class="gp-note" id="gpNote"></div>' +
        "</div></section>" +
      '<div class="grid" style="grid-template-columns:minmax(0,1fr) 380px;align-items:start">' +
        '<section class="card"><div class="card-hd"><h3>实体关系图</h3>' +
          '<span class="more" id="gpMore">—</span></div>' +
          '<div class="card-bd" style="padding:8px 10px">' +
            '<div class="gp-tools">' +
              '<button type="button" class="btn sm" data-gp="zoomIn">放大</button>' +
              '<button type="button" class="btn sm" data-gp="zoomOut">缩小</button>' +
              '<button type="button" class="btn sm" data-gp="reset">复位</button>' +
              '<button type="button" class="btn sm" data-gp="png">存图</button>' +
              '<span style="width:8px"></span>' +
              '<input id="gpFind" class="gp-find" placeholder="图内查找：名字 / 号码">' +
              '<button type="button" class="btn sm" id="gpFindGo">查找</button>' +
              '<button type="button" class="btn sm" id="gpFindClear">清除亮</button>' +
              '<span style="width:8px"></span>' +
              '<button type="button" class="btn sm gp-chip" id="gpAll">画全量</button>' +
              '<button type="button" class="btn sm gp-chip" id="gpIsolated">连孤立点</button>' +
              '<button type="button" class="btn sm gp-chip" id="gpPath">路径模式</button>' +
              '<button type="button" class="btn sm gp-chip" id="gpTime">时间窗</button>' +
            "</div>" +
            '<div class="gp-tools" id="gpTimeBar" hidden>' +
              '<input type="date" id="gpLo" class="gp-find" style="width:142px"> ~ ' +
              '<input type="date" id="gpHi" class="gp-find" style="width:142px">' +
              '<button type="button" class="btn sm" id="gpTimeClear">清除时间窗</button>' +
              '<span class="gp-note" id="gpTimeNote" style="margin:0"></span>' +
            "</div>" +
            '<div class="gp-pathbar" id="gpPathBar" hidden></div>' +
            '<div id="gpGraph" class="gp-canvas"><div class="empty">图在运行结束时画。</div></div>' +
            '<div class="gp-chips" id="gpChips"></div>' +
            '<div class="gp-legend" id="gpLegend"></div>' +
          "</div></section>" +
        '<div class="gp-side">' +
          '<section class="card"><div class="card-hd"><h3>推理步骤</h3>' +
            '<span class="more" id="gpStepTag">—</span></div>' +
            '<div class="card-bd" id="gpStepList" style="max-height:280px;overflow:auto">' +
              '<p class="src-note">运行后逐帧出现。</p></div>' +
            '<div class="card-bd" id="gpStepDetail" style="border-top:1px solid var(--rule-soft)">' +
              '<p class="src-note">点一步看它的 SQL 与计数。</p></div></section>' +
          '<section class="card"><div class="card-hd"><h3>这次运行</h3></div>' +
            '<div class="card-bd" id="gpConcl" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">结论在运行结束时给。</p></div></section>' +
          '<section class="card"><div class="card-hd"><h3>已查无（负证据）</h3>' +
            '<span class="more" id="gpNegTag">—</span></div>' +
            '<div class="card-bd" id="gpNeg" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">带意图但 0 行的步会列在这里 —— 「查过没有」与「没查」不是一回事。</p>' +
              "</div></section>" +
          '<section class="card"><div class="card-hd"><h3>本次串并候选</h3>' +
            '<span class="more" id="gpCluTag">—</span></div>' +
            '<div class="card-bd" id="gpClusters" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">串并簇随每次运行现算（不落库）；判断按簇 id 记住。</p>' +
              "</div></section>" +
          '<section class="card"><div class="card-hd"><h3>资金链</h3>' +
            '<span class="more" id="gpFinTag">—</span></div>' +
            '<div class="card-bd" id="gpFinance" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">资金关系来自本次运行的边。</p></div></section>' +
          '<section class="card"><div class="card-hd"><h3>实体归一候选</h3>' +
            '<span class="more" id="gpMergeTag">—</span></div>' +
            '<div class="card-bd" id="gpMerges" style="font-size:12.5px;line-height:1.7">' +
              '<p class="src-note">运行后列出疑似同一实体。</p></div></section>' +
          '<section class="card"><div class="card-hd"><h3>历史运行</h3>' +
            '<span class="more" id="gpRunTag">读取中…</span></div>' +
            '<div class="card-bd" id="gpRuns" style="max-height:320px;overflow:auto">' +
              '<p class="src-note">读取中…</p></div></section>' +
        "</div>" +
      "</div>";

    const q = (s) => container.querySelector(s);
    const note = (msg, bad) => {
      const el = q("#gpNote");
      if (!el) return;
      el.className = "gp-note" + (bad ? " bad" : "");
      el.textContent = msg || "";
    };

    /* ── 起始实体 ────────────────────────────────────────────── */
    function seedRowHTML(s) {
      return '<div class="gp-seedrow">' +
        '<input class="gp-input gp-type" data-seed="type" list="gpSeedTypes" maxlength="32" ' +
          'placeholder="类型键（如 phone）" value="' + esc((s && s.type) || "") + '">' +
        '<input class="gp-input" data-seed="id" maxlength="200" ' +
          'placeholder="号码 / 账号 / 姓名" value="' + esc((s && s.id) || "") + '">' +
        '<button type="button" class="btn sm" data-seed-act="rm">×</button></div>';
    }
    function paintSeeds(first) {
      const box = q("#gpSeeds");
      if (!box) return;
      box.innerHTML = '<datalist id="gpSeedTypes"></datalist>' +
        (first ? seedRowHTML(first) : "");
      paintSeedTypes();
    }
    function paintSeedTypes() {
      const dl = q("#gpSeedTypes");
      if (!dl || !gs.legend) return;
      dl.innerHTML = (gs.legend.nodes || []).map((n) =>
        '<option value="' + esc(n.key) + '">' + esc(n.label || n.key) + "</option>").join("");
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
    function timeWindow() {
      if (!gs.timeMode) return null;
      const lo = String((q("#gpLo") || {}).value || "");
      const hi = String((q("#gpHi") || {}).value || "");
      if (!lo || !hi) return null;
      const a = Date.parse(lo + "T00:00:00");
      const b = Date.parse(hi + "T23:59:59");
      if (!Number.isFinite(a) || !Number.isFinite(b) || a > b) return null;
      return { lo: a, hi: b };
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
        more.textContent = Number(built.drawnCount || 0) + " 点画在图上" +
          (Number(built.hiddenCount || 0) > 0
            ? "（另有 " + Number(built.hiddenCount) + " 点未画）" : "");
      }
      const tn = q("#gpTimeNote");
      if (tn) tn.textContent = timeWindow() && built.timeStats
        ? "窗内 " + built.timeStats.inside + " · 跨窗 " + built.timeStats.crossing +
          " · 窗外 " + built.timeStats.outside + "（变暗）· 无时间 " +
          built.timeStats.untimed + "（始终显示）— 只统计已画出的边"
        : (gs.timeMode ? "起止日期不完整 ⇒ 暂不筛" : "");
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
    function paintSteps() {
      const box = q("#gpStepList");
      if (!box) return;
      if (!gs.order.length) {
        box.innerHTML = '<p class="src-note">运行后逐帧出现。</p>';
        return;
      }
      box.innerHTML = gs.order.map((sid) => {
        const r = gs.rows[sid] || {};
        const on = gs.hitSteps.indexOf(Number(sid)) >= 0 || Number(gs.selected) === Number(sid);
        const st = GP_STATE_TEXT[r.state] || r.state || "—";
        return '<div class="gp-step-row' + (on ? " on" : "") + '" data-step="' + Number(sid) + '">' +
          '<span class="n">第 ' + Number(sid) + " 步</span>" +
          "<span>" + esc(st) + "</span>" +
          '<span class="m">' +
            (Number(r.row_count || 0) ? Number(r.row_count) + " 行 · " : "") +
            Number(r.elapsed_ms || 0) + " ms</span></div>";
      }).join("");
      const tag = q("#gpStepTag");
      if (tag) {
        const used = gs.order.length;
        const dropped = Number(((gs.done || {}).stats || {}).steps_dropped || 0);
        tag.textContent = used + " 步" + (dropped ? " +" + dropped + " 步未跑" : "");
      }
    }
    function paintDetail() {
      const box = q("#gpStepDetail");
      if (!box) return;
      const r = gs.rows[gs.selected];
      if (!r) {
        box.innerHTML = '<p class="src-note">点一步看它的 SQL 与计数。</p>';
        return;
      }
      const st = GP_STATE_TEXT[r.state] || r.state || "—";
      const parts = [];
      parts.push("<p><b>第 " + Number(r.step_id) + " 步</b> · " + esc(st) +
        " · " + Number(r.row_count || 0) + " 行 · " + Number(r.elapsed_ms || 0) + " ms" +
        (r.llm_ms ? " · 模型 " + Number(r.llm_ms) + " ms" : "") + "</p>");
      if (r.purpose) parts.push("<p>" + esc(r.purpose) + "</p>");
      if (r.verdict && (r.verdict.message || r.verdict.code)) {
        parts.push('<p class="gp-note bad">被拦：' + esc(r.verdict.message || r.verdict.code) + "</p>");
      }
      if (r.cause) {
        parts.push('<p class="gp-note bad">失败归因：' +
          esc(GP_CAUSE_TEXT[r.cause] || r.cause) + "</p>");
      }
      if (r.truncated) parts.push('<p class="gp-note">结果被截断，只返回了前一部分行。</p>');
      if (r.sql) parts.push('<pre class="gp-pre">' + esc(r.sql) + "</pre>");
      box.innerHTML = parts.join("");
    }

    /* ── 结论 / 负证据 ───────────────────────────────────────── */
    function paintConcl() {
      const box = q("#gpConcl");
      if (!box) return;
      const d = gs.done;
      if (!d) { box.innerHTML = '<p class="src-note">结论在运行结束时给。</p>'; return; }
      const term = d.termination || {};
      const stats = d.stats || {};
      const parts = [];
      parts.push("<p><b>终止：</b>" + esc(term.message || term.reason || "—") + "</p>");
      parts.push("<p>节点 " + Number(stats.nodes || 0) + " · 边 " + Number(stats.edges || 0) +
        " · 自选边 " + Number(stats.custom_edges || 0) + "<br>用掉 " +
        Number(stats.steps_used || 0) + " 步 · " + Number(stats.elapsed_ms || 0) + " ms" +
        (stats.prompt_version ? " · 提示词 " + esc(stats.prompt_version) : "") + "</p>");
      if (Number(stats.unresolved || 0)) {
        parts.push('<p class="gp-note">还有 ' + Number(stats.unresolved) +
          " 条边两端没同时出现（悬挂），⛔ 它们不在图上。</p>");
      }
      if (d.summary) parts.push("<p>" + esc(d.summary) + "</p>");
      if (d.brief && String(d.brief).trim()) {
        parts.push('<button type="button" class="btn sm" data-gp="brief">下载取证摘要（.md）</button>');
      } else {
        parts.push('<p class="gp-note">这次没有取证摘要（brief 为空）。</p>');
      }
      box.innerHTML = parts.join("");
    }
    function paintNegatives() {
      const box = q("#gpNeg");
      if (!box) return;
      const tag = q("#gpNegTag");
      const items = gs.negatives || [];
      if (tag) tag.textContent = items.length ? items.length + " 项" : "0 项";
      if (!items.length) {
        box.innerHTML = '<p class="src-note">这次没有被查过且确认为空的步。</p>';
        return;
      }
      box.innerHTML = items.map((n) => {
        const sid = Number(n.step_id || 0);
        return '<p>· ' + (sid ? "#" + sid + " " : "") +
          esc(n.intent || n.purpose || n.question || "（没写意图）") +
          (n.row_count !== undefined ? ' <span class="gp-note" style="margin:0">（' +
            Number(n.row_count) + " 行）</span>" : "") + "</p>";
      }).join("");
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
    function paintLegendText() {
      const box = q("#gpLegend");
      if (!box) return;
      const lg = gs.legend;
      if (!lg) { box.textContent = ""; return; }
      const nodes = (lg.nodes || []).map((n) => esc(n.label || n.key));
      const edges = (lg.edges || []).map((e) => esc(e.label || e.key));
      const strong = (lg.edges || []).some((e) => !!e.strength);
      box.innerHTML = (nodes.length ? "实体：" + nodes.join(" / ") : "") +
        (edges.length ? "<br>关系：" + edges.join(" / ") : "") +
        (strong ? "<br>边宽只在同种关系内可比（跨关系不可比）。" : "");
    }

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
    const CLU_TEXT = { confirmed: "已确认并案", excluded: "已排除" };
    async function loadClusterDecisions() {
      const ids = (gs.clusters || []).map((c) => c.id).filter(Boolean);
      gs.clusterDecOk = true;
      gs.clusterErr = "";
      if (!ids.length) {
        gs.clusterDecisions = {};
        paintClusters();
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
      paintClusters();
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
              esc(c.id) + '"' + dis + ">确认并案</button>" +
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
    async function setClusterDecision(cid, decision) {
      if (!cid || gs.clusterBusy) return;
      gs.clusterBusy = cid;
      gs.clusterErr = "";
      paintClusters();
      try {
        const r = await fetch("/api/v1/investigation/clusters/decision", {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ cluster_id: cid, decision: decision, note: "" }),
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
        paintClusters();
      }
    }
    async function clearClusterDecision(cid) {
      if (!cid || gs.clusterBusy) return;
      gs.clusterBusy = cid;
      gs.clusterErr = "";
      paintClusters();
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
        paintClusters();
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

    /* ── 历史运行 ────────────────────────────────────────────── */
    function fmtRunMs(ms) {
      const v = Number(ms) || 0;
      return v >= 10000 ? (v / 1000).toFixed(1) + " s" : v + " ms";
    }
    function fmtRunTime(iso) {
      if (!iso) return "—";
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16).replace("T", " ");
      const p = (n) => String(n).padStart(2, "0");
      return p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " +
        p(d.getHours()) + ":" + p(d.getMinutes());
    }
    function runStateText(r) {
      if (r.primary_cause) return GP_CAUSE_TEXT[r.primary_cause] || r.primary_cause;
      if (r.termination === "complete") return "完成";
      return GP_STATE_TEXT[r.termination] || r.termination || "—";
    }
    async function loadRuns() {
      const box = q("#gpRuns");
      if (!box) return;
      const tag = q("#gpRunTag");
      try {
        const r = await fetch("/api/v1/entity-graph/runs?limit=50", { credentials: "same-origin" });
        if (!r.ok) {
          box.innerHTML = '<p class="src-note">读取失败（HTTP ' + r.status + "）</p>";
          if (tag) tag.textContent = "读取失败";
          return;
        }
        const j = await r.json();
        const items = Array.isArray(j.items) ? j.items : [];
        if (tag) {
          tag.textContent = (j.retention_days > 0 ? "保留 " + j.retention_days + " 天 · " : "") +
            "共 " + (Number(j.total) || items.length) + " 条";
        }
        if (!items.length) {
          box.innerHTML = '<p class="src-note">' +
            (j.enabled === false ? "运行台账已关闭（平台配置）" : "还没有运行记录") + "</p>";
          return;
        }
        box.innerHTML = items.map((r) => {
          const open = !!gs.runsOpen[r.id];
          const counts = [];
          if (r.denied_steps) counts.push("策略拦截 " + r.denied_steps);
          if (r.failed_steps) counts.push("失败 " + r.failed_steps);
          if (r.empty_steps) counts.push("空结果 " + r.empty_steps);
          return '<div class="gp-run" data-run="' + esc(String(r.id)) + '">' +
            '<div class="top"><span class="gp-note" style="margin:0">' +
              fmtRunTime(r.created_at) + "</span>" +
              '<span class="q" title="' + esc(r.question || "") + '">' +
              esc(r.question || "（无问题）") + "</span>" +
              "<span>" + esc(runStateText(r)) + "</span></div>" +
            '<div class="meta"><span>' + Number(r.steps_used || 0) + " 步" +
              (r.steps_dropped ? "+" + r.steps_dropped : "") + "</span><span>" +
              fmtRunMs(r.elapsed_ms) + "</span>" +
              (counts.length ? "<span>" + esc(counts.join(" · ")) + "</span>" : "") +
              "</div>" +
            (open
              ? '<div class="meta"><span>终止：' + esc(r.termination || "—") + "</span>" +
                (r.username ? "<span>发起：" + esc(r.username) + "</span>" : "") +
                "<span>节点 " + Number(r.nodes || 0) + " · 边 " + Number(r.edges || 0) + "</span>" +
                "<span>模型 " + fmtRunMs(r.llm_ms) + "</span>" +
                "<span>提示词 " + esc(r.prompt_version || "—") + "</span></div>"
              : "") +
            "</div>";
        }).join("");
      } catch (e) {
        box.innerHTML = '<p class="src-note">读取失败：' + esc((e && e.message) || e) + "</p>";
        if (tag) tag.textContent = "读取失败";
      }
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
    container.addEventListener("click", (e) => {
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
        const sid = Number(st.getAttribute("data-step"));
        gs.selected = sid;
        gs.hitSteps = [sid];
        paintSteps();
        paintDetail();
        redraw();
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
          paintClusters();
        }
        return;
      }
      const run = e.target.closest ? e.target.closest("[data-run]") : null;
      if (run) {
        const id = run.getAttribute("data-run");
        gs.runsOpen[id] = !gs.runsOpen[id];
        loadRuns();
      }
    });

    q("#gpAll").addEventListener("click", () => { toggleChip("#gpAll"); redraw(); });
    q("#gpIsolated").addEventListener("click", () => { toggleChip("#gpIsolated"); redraw(); });
    q("#gpPath").addEventListener("click", () => {
      gs.pathMode = !gs.pathMode;
      q("#gpPath").classList.toggle("on", gs.pathMode);
      gs.pathPicks = [];
      if (gpChart) gpChart.dispatchAction({ type: "downplay", seriesIndex: 0 });
      paintFocus();
    });
    q("#gpTime").addEventListener("click", () => {
      gs.timeMode = !gs.timeMode;
      q("#gpTime").classList.toggle("on", gs.timeMode);
      q("#gpTimeBar").hidden = !gs.timeMode;
      if (gs.timeMode && gpOptMod && gs.graph) {
        const b = gpOptMod.graphTimeBounds(gs.graph);
        if (b) {
          const ymd = (ms) => {
            const d = new Date(ms);
            const p = (n) => String(n).padStart(2, "0");
            return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
          };
          q("#gpLo").value = ymd(b.lo);
          q("#gpHi").value = ymd(b.hi);
        } else {
          note("这批关系不带时间信息（边上没有「首次 / 最近」）—— 时间窗不适用。");
        }
      }
      redraw();
    });
    q("#gpLo").addEventListener("change", redraw);
    q("#gpHi").addEventListener("change", redraw);
    q("#gpTimeClear").addEventListener("click", () => {
      gs.timeMode = false;
      q("#gpTime").classList.remove("on");
      q("#gpTimeBar").hidden = true;
      q("#gpLo").value = "";
      q("#gpHi").value = "";
      redraw();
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
    q("#gpFindGo").addEventListener("click", doFind);
    q("#gpFind").addEventListener("keydown", (e) => { if (e.key === "Enter") doFind(); });
    q("#gpFindClear").addEventListener("click", () => {
      if (gpChart) gpChart.dispatchAction({ type: "downplay", seriesIndex: 0 });
      note("");
    });

    /* ── 运行 ────────────────────────────────────────────────── */
    function resetRunState() {
      gs.done = null;
      gs.graph = null;
      gs.rows = {};
      gs.order = [];
      gs.selected = 0;
      gs.hitSteps = [];
      gs.focus = null;
      gs.pathMode = false;
      gs.pathPicks = [];
      gs.timeMode = false;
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
      const tb = q("#gpTime"); if (tb) tb.classList.remove("on");
      const tbar = q("#gpTimeBar"); if (tbar) tbar.hidden = true;
      const pbar = q("#gpPathBar"); if (pbar) { pbar.hidden = true; pbar.textContent = ""; }
    }

    function handleEvent(evt) {
      const name = evt && evt.event;
      const d = (evt && evt.data) || {};
      if (name === "query_started") {
        if (d.legend) { gs.legend = d.legend; paintLegendText(); paintSeedTypes(); }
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
        if (!gs.rows[sid]) { gs.rows[sid] = { step_id: sid, state: "queued" }; gs.order.push(sid); }
        paintSteps();
        return;
      }
      if (name === "step_sql") {
        const sid = Number(d.step_id || 0);
        const r = gs.rows[sid] || (gs.rows[sid] = { step_id: sid, state: "running" });
        if (d.purpose) r.purpose = d.purpose;
        if (d.sql) r.sql = d.sql;
        if (r.state === "queued") r.state = "running";
        paintSteps();
        return;
      }
      if (name === "step_verdict") {
        const sid = Number(d.step_id || 0);
        const r = gs.rows[sid] || (gs.rows[sid] = { step_id: sid, state: "queued" });
        r.verdict = { gate: d.gate, code: d.code, message: d.message };
        if (r.state === "queued" || r.state === "running") r.state = "denied";
        paintSteps();
        return;
      }
      if (name === "step_result") {
        const sid = Number(d.step_id || 0);
        const r = gs.rows[sid] || (gs.rows[sid] = { step_id: sid });
        Object.assign(r, {
          state: d.state, row_count: d.row_count, elapsed_ms: d.elapsed_ms,
          llm_ms: d.llm_ms, truncated: d.truncated, sql: r.sql || d.sql || "",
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
        });
        if (!r.verdict && s.state === "denied" && s.gate) {
          r.verdict = { gate: s.gate, code: s.code, message: s.message || "" };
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
      paintNegatives();
      paintChips();
      paintClusters();
      paintFinance();
      paintMerges();
      paintLegendText();
      paintFocus();
      redraw();
      if (gs.mergeCandidates.length) loadMergeDecisions();
      if (gs.clusters.length) loadClusterDecisions();
      loadRuns();                 // 台账是跑完才写的 ⇒ 完成时顺手刷新
    }

    q("#gpGo").addEventListener("click", async () => {
      const question = String((q("#gpQ") || {}).value || "").trim();
      if (!question) { note("先写一句要研判什么。", true); return; }
      if (gs.mode === "running") return;
      gs.mode = "running";
      note("");
      resetRunState();
      paintSteps();
      paintDetail();
      paintConcl();
      paintNegatives();
      paintChips();
      paintClusters();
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

      const depthV = String((q("#gpDepth") || {}).value || "").trim();
      const stepsV = String((q("#gpSteps") || {}).value || "").trim();
      const body = {
        question: question,
        seeds: readSeeds(),
        depth: depthV === "" ? null : Number(depthV),
        steps: stepsV === "" ? null : Number(stepsV),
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
    loadRuns();
  }

  // ── 页切换：只接管已接真数据的页，其余页完全不动 ──────────────────
  const LOADERS = {
    overview: loadOverview,
    cockpit: loadCockpit,
    reports: loadReports,
    clusters: loadClusters,
    workbench: loadWorkbench,
    graph: loadGraphPage,
    plans: loadPlans,
  };
  const originalSwitch = FW.switch.bind(FW);
  FW.switch = function (name) {
    // 换页 = 整个 `#pageContainer` 被重写 ⇒ 旧画布必须销毁，否则 ECharts 抱着
    // 一棵已经脱离文档的 DOM 继续画。
    disposeChart();
    disposeGp();   // 图谱页的画布与在途请求也是「这次页面」的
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
