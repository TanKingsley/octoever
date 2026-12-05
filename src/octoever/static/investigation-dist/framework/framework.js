/* ============================================================
   智能研判平台 —— 框架层（无行业词）
   职责：外壳布局 / UI 原子 / SVG 图表 / 导航与页面装载
   行业差异全部由 PACK（行业包）注入：
     PACK.brand / PACK.nav / PACK.searchPlaceholder / PACK.foot
     PACK.pages[id] -> (data) => html
     PACK.afterRender[id] -> (container) => void  （图表/事件绑定）
   ============================================================ */
"use strict";

/* 读设计 token 的**当场取值**（⛔ 不是把色值抄进 JS）：
   主题是 `[data-theme]` 切的一套 CSS 变量，SVG 的属性（`stroke="#..."`）不认
   `var()`，只能在这里解析成具体颜色。⇐ 所以换主题后图要重画一次才变色
   （切页就会重画；同页原地切主题不重画，见 docs/pending-browser-verification.md #520）。 */
function cvar(name, fallback) {
  try {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  } catch (e) {
    return fallback;
  }
}

/* 图表颜色可以是 token 名（`--accent`）或字面色值；token 名当场解析。 */
function paint(v, fallback) {
  if (!v) return fallback;
  return v.charAt(0) === "-" ? cvar(v, fallback) : v;
}

/* 拼 HTML 时的转义（计划名 / cron 都是**用户输入**，⛔ 直接插进 innerHTML）。
   与 `inv-ops.js::esc` 同一份语义；框架层原本没有，这里补上。 */
function escHtml(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

const FW = {
  /* ---- SVG 折线图 ---- */
  lineChart(el, cfg) {
    const W = 720, H = 230, P = { l: 40, r: 14, t: 18, b: 28 };
    const iw = W - P.l - P.r, ih = H - P.t - P.b;
    // 峰值 0 也要给分母：新库里七天全是 0 时 max=0 ⇒ 下面所有 `v/max` 变 NaN、
    // 整条线画成空（不报错）。⚠️ 这不是"假数据"，是坐标轴保底。
    const peak = Math.max(...cfg.series.flatMap(s => s.data));
    const max = (Number.isFinite(peak) && peak > 0 ? peak : 1) * 1.15;
    const x = i => P.l + (iw * i) / (cfg.labels.length - 1);
    const y = v => P.t + ih - (ih * v) / max;
    const GRID = cvar("--chart-grid", "#eee7db");
    const AXIS = cvar("--chart-axis", "#9b9488");
    const DOT = cvar("--chart-dot", "#fff");
    const LEGEND = cvar("--chart-legend", "#6b655c");
    let s = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:100%">`;
    for (let g = 0; g <= 4; g++) {
      const gy = P.t + (ih * g) / 4, val = Math.round(max - (max * g) / 4);
      s += `<line x1="${P.l}" y1="${gy}" x2="${W - P.r}" y2="${gy}" stroke="${GRID}" stroke-dasharray="3 4"/>`;
      s += `<text x="${P.l - 8}" y="${gy + 4}" text-anchor="end" font-size="10" fill="${AXIS}">${val}</text>`;
    }
    cfg.labels.forEach((lb, i) => {
      s += `<text x="${x(i)}" y="${H - 8}" text-anchor="middle" font-size="10" fill="${AXIS}">${lb}</text>`;
    });
    // 🔴 图例整组从右往左排：原来固定 `W - P.r - 120 + si*100`，
    //    2 条系列时第二块已经压到右边框、3 条时直接画出画布（文字被裁）。
    const legendW = Math.max(1, cfg.series.length) * 100;
    const legendX = W - P.r - legendW + 8;
    cfg.series.forEach((sr, si) => {
      const col = paint((cfg.colors || [])[si] || ["--accent", "--blue", "--green"][si], "#b3541e");
      let path = sr.data.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
      s += `<path d="${path}" fill="none" stroke="${col}" stroke-width="2.4" stroke-linejoin="round"/>`;
      sr.data.forEach((v, i) => {
        s += `<circle cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="3.2" fill="${DOT}" stroke="${col}" stroke-width="2"/>`;
      });
      s += `<rect x="${legendX + si * 100}" y="6" width="10" height="10" rx="2" fill="${col}"/>`;
      s += `<text x="${legendX + si * 100 + 14}" y="15" font-size="11" fill="${LEGEND}">${sr.name}</text>`;
    });
    s += `</svg>`;
    el.innerHTML = s;
  },

  /* ---- 关系图谱（实体-关系） ---- */
  graph(el, g) {
    const W = 760, H = 380;
    let s = `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:100%">`;
    g.links.forEach(lk => {
      const a = g.nodes.find(n => n.id === lk.s), b = g.nodes.find(n => n.id === lk.t);
      if (a && b) s += `<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="${cvar("--graph-edge", "#d8cfc0")}" stroke-width="${lk.w || 1}"/>`;
    });
    g.nodes.forEach(n => {
      const c = n.color || "#888";
      const r = n.r || 22;
      s += `<g class="graph-node" data-id="${n.id}">
        <circle cx="${n.x}" cy="${n.y}" r="${r}" fill="${c}" fill-opacity="0.14" stroke="${c}" stroke-width="2.4"/>
        <text x="${n.x}" y="${n.y + 4}" text-anchor="middle" font-size="11.5" font-weight="600" fill="${c}">${n.label}</text>
        <title>${n.label}</title></g>`;
    });
    s += `</svg>`;
    el.innerHTML = s;
    el.querySelectorAll(".graph-node").forEach(node => {
      node.addEventListener("click", () => {
        const c = node.querySelector("circle");
        c.setAttribute("stroke-width", c.getAttribute("stroke-width") === "4" ? "2.4" : "4");
      });
    });
  },

  /* ---- 配色（palette）：与「明/暗」正交的第二维 ---- */
  /* 每套配色是一份**完整**的 token（framework.css 里一行不缺），这里只放展示信息。
     🔴 `id` 必须与 CSS 的 `[data-palette="…"]` 选择器、以及 index.html 引导脚本里的
     白名单 `P` **逐字一致**（三处漂移 ⇒ 选了无效、静默退回档案台）。 */
  paletteKey: "investigation-palette",
  palettes: [
    { id: "archive", name: "档案台", hint: "暖褐 · 用户日常", swatch: ["#2b2620", "#b3541e", "#f4f1ec"] },
    { id: "command", name: "指挥中心", hint: "深蓝钢灰 · 对外/演示", swatch: ["#0b1219", "#4fb3c9", "#101821"] },
    { id: "gov", name: "政务蓝白", hint: "高对比 · 汇报/打印", swatch: ["#13263a", "#1b4f8a", "#f2f5f9"] },
    { id: "plain", name: "素白", hint: "白底蓝点 · 贴近问答", swatch: ["#f2f6fa", "#1E90FF", "#ffffff"] }
  ],

  /** 当前生效的配色（未知值一律当 `archive` —— ⛔ 别把任意串写回 attribute）。 */
  palette() {
    const cur = document.documentElement.getAttribute("data-palette");
    return FW.palettes.some(p => p.id === cur) ? cur : "archive";
  },

  /* 这套配色是**从哪来的**：`url`（演示链接）/ `user`（自己选的）/ `space`（空间默认）/ ""（档案台兜底）。
     ⚠️ 判据必须与 index.html 引导脚本**同一套优先级**（URL > localStorage > 兜底），
     否则会出现「属性是链接给的、界面说是自己选的」。 */
  paletteOrigin: "",
  /** 空间默认（`GET /api/v1/investigation/ui`）：`{id, source, canSet} | null`。 */
  spacePalette: null,
  // 重点人员标识默认是否明文（空间开关，缺键=true；用户 2026-12-05 拍板）。
  personnelRawDefault: true,
  personnelVictimRawDefault: true,

  _bootOrigin() {
    let q = null, s = null;
    try { q = new URLSearchParams(location.search).get("palette"); } catch (e) { /* 老浏览器 */ }
    if (q && FW.palettes.some(p => p.id === q)) return "url";
    try { s = localStorage.getItem(FW.paletteKey); } catch (e) { /* 隐私模式 */ }
    if (s && FW.palettes.some(p => p.id === s)) return "user";
    return "";
  },

  /** 开屏之后补一刀：用户没自己选、URL 也没指 ⇒ 套用空间默认（第二次画）。
     🔴 **只在开屏读一次，⛔ 不轮询**：管理员改空间默认不该让全空间的屏当场集体重画。
     读不到（未登录/模块关/网络）⇒ 保持 `archive`，与"没配过"同一结果，⛔ 不弹错。 */
  loadSpacePalette() {
    if (typeof fetch !== "function") return;
    fetch("/api/v1/investigation/ui", {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    }).then(r => (r.ok ? r.json() : null)).then(d => {
      if (!d || !FW.palettes.some(p => p.id === d.palette)) return;
      FW.spacePalette = { id: d.palette, source: d.source || "default", canSet: !!d.can_set };
      // 缺键/旧后端 = true（与后端 `personnel_raw_of_cfg` 同口径）。
      FW.personnelRawDefault = d.personnel_identifiers_default_raw !== false;
      FW.personnelVictimRawDefault =
        d.personnel_victim_identifiers_default_raw !== false;
      if (!FW.paletteOrigin && d.source !== "invalid") {
        if (FW.palette() !== d.palette) {
          // ⚠️ ⛔ 不落 localStorage：空间默认不是"我的选择"，否则换空间/改默认都不跟了
          FW.setPalette(d.palette, { origin: "space", persist: false });
        } else {
          FW.paletteOrigin = "space";
        }
      }
      FW.paintPaletteSwitch();
    }).catch(() => { /* 读不到就按 archive —— 静默是对的，这里没有可操作的信息 */ });
  },

  setPalette(id, opts) {
    opts = opts || {};
    if (!FW.palettes.some(p => p.id === id)) id = "archive";
    if (opts.origin) FW.paletteOrigin = opts.origin;
    if (opts.clearUserPref) {
      // 「跟随空间默认」：把自己那份删掉，否则下次开屏又覆盖回空间默认
      try { localStorage.removeItem(FW.paletteKey); } catch (e) { /* 隐私模式 */ }
    }
    if (document.documentElement.getAttribute("data-palette") === id) {
      // 同值：只把标记刷对，⛔ 不重画（否则连点同一项会反复重跑 loader）
      FW.paintPaletteSwitch();
      return;
    }
    document.documentElement.setAttribute("data-palette", id);
    if (opts.persist !== false) {
      try { localStorage.setItem(FW.paletteKey, id); } catch (e) { /* 隐私模式写不进：当场生效即可 */ }
    }
    FW.paintPaletteSwitch();
    // 图是**画的时候**取 token ⇒ 换配色必须重画当前页（CSS 自己会变，SVG 不会）
    try {
      if (FW.current && window.PACK && window.PACK.pages[FW.current]) FW.switch(FW.current);
    } catch (e) { /* 重画失败不影响配色本身 */ }
  },

  paintPaletteSwitch() {
    const cur = FW.palette();
    const p = FW.palettes.find(x => x.id === cur) || FW.palettes[0];
    const dots = document.getElementById("paletteDots");
    const name = document.getElementById("paletteName");
    const btn = document.getElementById("paletteBtn");
    if (dots) dots.innerHTML = p.swatch.map(c => `<i style="background:${c}"></i>`).join("");
    // 🔴 必须看得出「这套是空间给的还是我自己选的」—— 否则用户会以为
    // 「我换的配色为什么别人也在用 / 为什么刷新就没了」。
    if (name) {
      name.textContent =
        FW.paletteOrigin === "space" ? "空间默认：" + p.name :
        FW.paletteOrigin === "url" ? p.name + "（链接指定）" : p.name;
    }
    if (btn) {
      btn.title = FW.paletteOrigin === "space"
        ? "这是本空间的默认配色，只对没自己选过的人生效"
        : "配色：只影响本界面的观感，不改变任何数据口径";
    }
    document.querySelectorAll(".palette-opt").forEach(o => {
      const on = o.dataset.palette === cur;
      o.classList.toggle("on", on);
      // 🆕 `aria-pressed`（不是 `aria-selected`）：同一张面板里现在还有表单，
      //    容器是 dialog、选项是可切换按钮 —— 留着 listbox/option 语义会读错。
      o.setAttribute("aria-pressed", String(on));
    });
    // 菜单底部：空间默认是谁 + 一颗「跟随」。
    // 🔴 壳里**只读**空间默认：改空间默认是「空间管理」的事（空间列表的「默认配色」列）。
    //    壳里再放一颗管理员按钮，非管理员看得莫名其妙，管理员也会问「我点这个会不会影响别人」。
    const foot = document.getElementById("paletteFoot");
    if (!foot) return;
    let html = "";
    const sp = FW.spacePalette
      ? FW.palettes.find(x => x.id === FW.spacePalette.id) : null;
    if (FW.spacePalette && FW.spacePalette.source === "invalid") {
      html += '<span class="palette-note err">空间默认配了无效值，已回落档案台</span>';
    } else if (sp) {
      html += '<span class="palette-note">空间默认：' + sp.name +
        (FW.spacePalette.canSet ? " · 可在「空间管理」里改" : "") + "</span>";
    }
    if (FW.spacePalette && FW.spacePalette.source === "space"
        && FW.paletteOrigin !== "space") {
      html += '<button type="button" class="palette-act" id="paletteFollow">跟随空间默认</button>';
    }
    foot.innerHTML = html;
  },

  mountPaletteSwitch() {
    // 🔴 挂在**侧栏底部**、与账号同一块：配色是「我的显示」，不是导航。
    //    顶栏右上角只放「返回工作台 / 预警」，混一个配色按钮进去读起来像全局开关。
    // ⚠️ 必须排在 `sidebarFoot.innerHTML = PACK.foot` **之后**（init 里已按此排序）：
    //    早挂的节点会被那行 innerHTML 静默抹掉（boot.js 开头写着同类教训）。
    const host = document.querySelector(".sidebar");
    if (!host || document.getElementById("paletteSwitch")) return;
    const wrap = document.createElement("div");
    wrap.className = "palette-switch palette-side";
    wrap.id = "paletteSwitch";
    // 2026-11-30 用户：「返回工作台放在研判总览右上角，其他页面不需要展示。」
    // ⇒ 侧栏不再挂返回链接；这里只剩配色菜单本体。
    wrap.innerHTML =
      '<div class="palette-backdrop" id="paletteBackdrop" hidden>' +
      '<div class="palette-menu" id="paletteMenu" role="dialog" aria-modal="true" ' +
        'aria-label="显示与研判设置">' +
      '<div class="palette-hd"><div class="palette-hd-text"><b>显示与研判设置</b>' +
        '<span class="palette-hd-sub">按分区逐项设置；配色只影响你自己的屏，其余按空间保存。</span></div>' +
        '<button type="button" class="palette-x" data-act="close" aria-label="关闭">×</button></div>' +
      '<div class="set-tabs" role="tablist" aria-label="设置分区">' +
        '<button type="button" class="set-tab on" role="tab" id="setTabType" ' +
          'data-settab="type" aria-controls="setPaneType" aria-selected="true">类型治理</button>' +
        '<button type="button" class="set-tab" role="tab" id="setTabImplicit" ' +
          'data-settab="implicit" aria-controls="setPaneImplicit" aria-selected="false">◈ 隐性特征</button>' +
        '<button type="button" class="set-tab" role="tab" id="setTabGate" ' +
          'data-settab="gate" aria-controls="setPaneGate" aria-selected="false">串并硬门</button>' +
        '<button type="button" class="set-tab" role="tab" id="setTabPlans" ' +
          'data-settab="plans" aria-controls="setPanePlans" aria-selected="false">研判计划</button>' +
        '<button type="button" class="set-tab" role="tab" id="setTabMine" ' +
          'data-settab="mine" aria-controls="setPaneMine" aria-selected="false">全库挖掘</button>' +
        '<button type="button" class="set-tab" role="tab" id="setTabPersonnel" ' +
          'data-settab="personnel" aria-controls="setPanePersonnel" aria-selected="false">人员布控</button>' +
        '<button type="button" class="set-tab" role="tab" id="setTabAppearance" ' +
          'data-settab="appearance" aria-controls="setPaneAppearance" aria-selected="false">外观</button>' +
      "</div>" +
      '<div class="set-panes" id="setPanes">' +
      '<section class="set-pane" id="setPaneAppearance" data-setpane="appearance" ' +
        'role="tabpanel" aria-labelledby="setTabAppearance" hidden>' +
      '<div class="palette-sec-hd">显示（配色）</div>' +
      FW.palettes.map(p =>
        `<button type="button" class="palette-opt" data-palette="${p.id}" aria-pressed="false">` +
        `<span class="palette-dots">${p.swatch.map(c => `<i style="background:${c}"></i>`).join("")}</span>` +
        `<span class="palette-opt-text"><b>${p.name}</b><span>${p.hint}</span></span>` +
        '<span class="palette-check">✓</span></button>').join("") +
      '<div class="palette-foot" id="paletteFoot"></div>' +
      "</section>" +
      '<section class="set-pane" id="setPanePlans" data-setpane="plans" ' +
        'role="tabpanel" aria-labelledby="setTabPlans" hidden>' +
      '<div class="palette-sec-hd">定时研判</div>' +
      '<div class="plan-sec" id="planSec">' +
        '<div class="palette-note" id="planSecMsg">打开窗口时读取本空间的研判计划。</div>' +
        '<div id="planSecList"></div>' +
      "</div>" +
      "</section>" +
      '<section class="set-pane" id="setPaneMine" data-setpane="mine" ' +
        'role="tabpanel" aria-labelledby="setTabMine" hidden>' +
      '<div class="palette-sec-hd">全库串并挖掘</div>' +
      '<div class="plan-sec" id="mineSec">' +
        '<div class="palette-note" id="mineMsg">打开窗口时读取。</div>' +
        '<div class="plan-item" id="mineCard" hidden>' +
          '<div class="mine-step" id="mineStepCheck">' +
            '<div class="mine-step-hd"><b>① 文本来源检测</b>' +
              '<span class="mine-step-sub" id="mineCheckScope"></span>' +
              '<button type="button" class="plan-act" data-mact="mine-check">检测</button></div>' +
            '<div class="palette-note">先看这次会用什么文本、覆盖多少起、要调多少次模型；' +
              "有风险会要求二次确认。</div>" +
            '<div class="mine-preview" id="minePreview" hidden></div>' +
          "</div>" +
          '<div class="mine-step" id="mineStepRun">' +
            '<div class="mine-step-hd"><b>② 立即挖掘</b>' +
              '<span class="mine-step-sub" id="mineRunScope"></span></div>' +
            '<div class="plan-status" id="mineRunHint">先完成①检测，再点「立即挖掘一次」。</div>' +
            '<div class="mine-progress" id="mineProgress" hidden>' +
              '<div class="mine-bar" id="mineBar"></div>' +
              '<span class="mine-pct" id="minePct"></span>' +
            "</div>" +
            '<div class="plan-edit-acts">' +
              '<button type="button" class="plan-act primary" data-mact="mine-run">立即挖掘一次</button>' +
            "</div>" +
          "</div>" +
          '<div class="mine-step" id="mineStepSchedule">' +
            '<div class="mine-step-hd"><b>③ 定时设置</b>' +
              '<button type="button" class="plan-act" data-mact="mine-edit">设置</button></div>' +
            '<div class="plan-status" id="mineStatus"></div>' +
            '<div class="plan-edit" id="mineEdit" hidden>' +
              '<div class="palette-note">无需线索：不建图、不调模型，定期把全库案件两两比对并聚簇。' +
                "与「研判运行顺带算相似度」是两个开关。</div>" +
              '<label class="plan-check"><input type="checkbox" id="mineEnabled">' +
                " 启用（到点自动扫）</label>" +
              '<div class="palette-note">第一次打开并保存会立刻先扫一遍；之后才按上面的时间触发。</div>' +
              '<label class="plan-field"><span>触发时间（5 段 cron）</span>' +
                '<input class="plan-input" id="mineCron" maxlength="64"></label>' +
              '<div class="plan-presets" id="minePresets">' +
                [["每天 02:00", "0 2 * * *"], ["每天 08:00", "0 8 * * *"],
                 ["每 6 小时", "0 */6 * * *"], ["每周一 02:00", "0 2 * * 1"]]
                  .map(([label, cron]) =>
                    '<button type="button" class="plan-preset" data-mact="mine-preset" ' +
                    'data-cron="' + escHtml(cron) + '">' + escHtml(label) + "</button>").join("") +
              "</div>" +
              '<label class="plan-field"><span>数据范围（最近 N 天，0 = 不限 = 全库）</span>' +
                '<input class="plan-input" type="number" min="0" max="3650" id="mineRecent"></label>' +
              '<div class="plan-edit-acts">' +
                '<button type="button" class="plan-act primary" data-mact="mine-save">保存</button>' +
              "</div>" +
            "</div>" +
          "</div>" +
        "</div>" +
      "</div>" +
      "</section>" +
      '<section class="set-pane" id="setPanePersonnel" data-setpane="personnel" ' +
        'role="tabpanel" aria-labelledby="setTabPersonnel" hidden>' +
      '<div class="palette-sec-hd">人员与布控</div>' +
      '<div class="palette-note">人员列表与一人一档在「重点人员与布控」页；' +
        "身份归并、布控规则和命中处置收在这里。</div>" +
      '<div class="palette-acts">' +
        '<button type="button" class="plan-act" data-personnel-mode="merge">' +
          "待核归并与人工覆盖</button>" +
        '<button type="button" class="plan-act" data-personnel-mode="rules">' +
          "布控规则</button>" +
        '<button type="button" class="plan-act" data-personnel-mode="hits">' +
          "命中预警</button>" +
      "</div>" +
      "</section>" +
      '<section class="set-pane" id="setPaneType" data-setpane="type" ' +
        'role="tabpanel" aria-labelledby="setTabType">' +
      '<div class="palette-sec-hd">案件类型治理</div>' +
      '<div class="tg-sec" id="tgSec">' +
        '<div class="tg-bar">' +
          '<select class="plan-input tg-ds" id="tgDs" aria-label="案件数据源"></select>' +
          '<button type="button" class="plan-act" data-tgact="refresh">刷新</button>' +
        "</div>" +
        '<div class="tg-steps" role="tablist" aria-label="类型治理步骤">' +
          '<button type="button" class="tg-step-btn on" role="tab" ' +
            'data-tgstep="scan" aria-selected="true" aria-controls="tgStepScan">' +
            "① 原始类型</button>" +
          '<button type="button" class="tg-step-btn" role="tab" ' +
            'data-tgstep="approve" aria-selected="false" aria-controls="tgStepApprove">' +
            "② 确认批准</button>" +
          '<button type="button" class="tg-step-btn" role="tab" ' +
            'data-tgstep="advanced" aria-selected="false" aria-controls="tgStepAdvanced">' +
            "③ 类型组 / 高级</button>" +
        "</div>" +
        '<div class="palette-note" id="tgMsg">打开窗口时读取。</div>' +
        '<div class="tg-step" id="tgStepScan" data-tgstep-pane="scan" role="tabpanel">' +
          '<div class="palette-note tg-guide"><b>① 先检测再扫描：</b>' +
            "确认原始类型在哪张表、哪个字段（可能有多个），选好字段后点" +
            "「确认并开始扫描」。扫描后系统会自动做规则映射、模型补未命中，" +
            "不需要你选映射方式。</div>" +
          '<div class="tg-source" id="tgSource">正在检测扫描来源…</div>' +
          '<div class="tg-acts">' +
            '<button type="button" class="plan-act" data-tgact="detect">重新检测</button>' +
            '<button type="button" class="plan-act primary" data-tgact="scan" disabled>' +
              "确认并开始扫描</button>" +
          "</div>" +
          '<div class="tg-scan-result" id="tgScanResult"></div>' +
        "</div>" +
        '<div class="tg-step" id="tgStepApprove" data-tgstep-pane="approve" ' +
          'role="tabpanel" hidden>' +
          '<div class="palette-note tg-guide"><b>② 逐行确认并批准：</b>' +
            "核对规范名/大类组名，再点「批准」或「驳回」。只有已批准才参与" +
            "硬门/语义类型组。批量批准只处理**待审**行，已批准的不在范围内。</div>" +
          '<div class="tg-cov" id="tgCov"></div>' +
          '<div class="tg-acts">' +
            '<label class="tg-bulk-th">最低置信度 %' +
              '<input class="plan-input" type="number" id="tgBulkMin" ' +
                'min="0" max="100" step="1" value="85"></label>' +
            '<button type="button" class="plan-act" data-tgact="bulk">' +
              "批量批准待审（≥阈值）</button>" +
          "</div>" +
          '<div class="tg-list" id="tgList"></div>' +
        "</div>" +
        '<div class="tg-step" id="tgStepAdvanced" data-tgstep-pane="advanced" ' +
          'role="tabpanel" hidden>' +
          '<div class="palette-note tg-guide"><b>③ 类型组与高级操作：</b>' +
            "重建类型组、CSV 导入导出、单案纠正和只读类型树都收在这里；" +
            "日常治理不必打开。</div>" +
          '<div class="tg-cov" id="tgGroup"></div>' +
          '<details class="tg-advanced"><summary>重新映射 / CSV / 重建类型组</summary>' +
            '<div class="tg-acts">' +
              '<button type="button" class="plan-act" data-tgact="automap">' +
                "重新自动映射</button>" +
              '<button type="button" class="plan-act" data-tgact="reset">' +
                "全部恢复为待审</button>" +
              '<button type="button" class="plan-act" data-tgact="export">导出 CSV</button>' +
              '<button type="button" class="plan-act" data-tgact="import">导入 CSV</button>' +
              '<button type="button" class="plan-act" data-tgact="rebuild">重建类型组</button>' +
            "</div>" +
          "</details>" +
          '<div class="tg-bar" style="margin-top:8px">' +
            '<input class="plan-input" id="tgCaseId" placeholder="要纠正的 case_id">' +
            '<input class="plan-input" id="tgOverridePath" list="tgTaxList" ' +
              'placeholder="单案类型路径（从类型树选）">' +
            '<button type="button" class="plan-act" data-tgact="override">' +
              "纠正单案类型</button>" +
            '<button type="button" class="plan-act" data-tgact="clearOverride">' +
              "恢复按码</button>" +
          "</div>" +
          '<details class="tg-tree-wrap" id="tgTreeWrap">' +
            '<summary>类型树（只读参考，点节点只显示路径）</summary>' +
            '<div class="tg-tree" id="tgTree"></div>' +
          "</details>" +
        "</div>" +
        '<datalist id="tgTaxList"></datalist>' +
      "</div>" +
      "</section>" +
      '<section class="set-pane" id="setPaneImplicit" data-setpane="implicit" ' +
        'role="tabpanel" aria-labelledby="setTabImplicit" hidden>' +
      '<div class="palette-sec-hd">◈ 隐性特征 Schema</div>' +
      '<div class="tg-sec" id="impSec">' +
        '<details class="imp-intro">' +
          '<summary>说明：什么是隐性特征、为什么要维护（点开查看）</summary>' +
          '<div class="imp-intro-body">' +
            "<b>这是什么：</b>模型从报警正文里抽取的枚举特征（话术/渠道/工具/施压/脱身/目标/金额节奏），" +
            "用来补充规则手法词。它不是分类结果，也不直接改案件类型。<br>" +
            "<b>为什么要维护：</b>不同诈骗类型的枚举不同；不维护会大量落到「其他」，" +
            "隐性分就失去区分度。按诈骗类型分别维护，未配置的类型自动用「通用」。" +
            "<br>只改枚举值和标签；保存生成新版本，旧缓存不会混用。" +
          "</div>" +
        "</details>" +
        '<div class="imp-step">' +
          '<div class="imp-step-hd"><b>① 选择类型</b></div>' +
          '<div class="tg-bar">' +
            '<select class="plan-input tg-ds" id="tgImpType">' +
              '<option value="generic">通用（兜底）</option>' +
            "</select>" +
            '<button type="button" class="plan-act" data-tgact="imp-load">读取</button>' +
            '<button type="button" class="plan-act primary" data-tgact="imp-save">保存并发布</button>' +
          "</div>" +
          '<div class="palette-note" id="tgImpMsg">选择类型后读取；保存会生成新版本。</div>' +
        "</div>" +
        '<div class="imp-step">' +
          '<div class="imp-step-hd"><b>② 最近一次运行统计</b>' +
            '<span class="imp-step-sub">点统计里的值可直接加入当前 L2 的对应 key</span>' +
          "</div>" +
          '<div class="palette-note tg-imp-stats" id="tgImpStats"></div>' +
        "</div>" +
        '<div class="imp-step">' +
          '<div class="imp-step-hd"><b>③ 编辑枚举</b>' +
            '<span class="imp-step-sub">key 一行；值做成标签，可增删</span>' +
            '<button type="button" class="plan-act" data-tgact="imp-import">导入 JSON</button>' +
            '<button type="button" class="plan-act" data-tgact="imp-export">导出 JSON</button></div>' +
          '<div class="imp-editor" id="tgImpEditor"></div>' +
          '<div class="tg-bar imp-add-key">' +
            '<input class="plan-input" id="tgImpNewKey" maxlength="32" ' +
              'placeholder="新增 key（英文，如 script）">' +
            '<button type="button" class="plan-act" data-tgact="imp-add-key">+ 新增 key</button>' +
          "</div>" +
        "</div>" +
        '<div class="imp-step">' +
          '<div class="imp-step-hd"><b>④ 「其他」建议新值</b></div>' +
          '<div class="tg-bar">' +
            '<input class="plan-input" id="tgImpKey" maxlength="32" ' +
              'placeholder="要建议的 key（如 script）">' +
            '<button type="button" class="plan-act" data-tgact="imp-suggest">生成建议</button>' +
          "</div>" +
          '<div class="palette-note" id="tgImpSuggestMsg"></div>' +
          '<div class="palette-note">建议只展示，⛔ 不自动写入；确认后点候选值加入编辑区再保存。' +
            "案由（case_l3）新增值还必须同步 taxonomy 主数据，硬门才会认。</div>" +
          '<div class="imp-suggest-list" id="tgImpSuggestions"></div>' +
        "</div>" +
      "</div>" +
      "</section>" +
      '<section class="set-pane" id="setPaneGate" data-setpane="gate" ' +
        'role="tabpanel" aria-labelledby="setTabGate" hidden>' +
      '<div class="palette-sec-hd">串并硬门</div>' +
      '<div class="plan-sec" id="gateSec">' +
        '<div class="palette-note" id="gateMsg">打开窗口时读取。</div>' +
        '<div class="tg-fields">' +
          '<label class="plan-field"><span>时间窗（天，0 = 不限）</span>' +
            '<input class="plan-input" type="number" min="0" max="3650" id="gateDays"></label>' +
          '<label class="plan-field"><span>空间模式</span>' +
            '<select class="plan-input" id="gateMode">' +
              '<option value="radius">半径（缺坐标回落同区县）</option>' +
              '<option value="district">只按区县</option>' +
              '<option value="off">不做空间门</option>' +
            "</select></label>" +
          '<label class="plan-field"><span>类型门（分层）</span>' +
            '<select class="plan-input" id="gateTaxMode">' +
              '<option value="">按领域包（默认原始类型）</option>' +
              '<option value="same_raw">原始类型精确匹配</option>' +
              '<option value="same_leaf">同叶子行为（跨警种可连）</option>' +
              '<option value="same_subcategory">同子类</option>' +
              '<option value="same_category">同大类</option>' +
              '<option value="same_domain">同领域（刑事/行政）</option>' +
              '<option value="any">不限类型（仅时间和空间）</option>' +
              '<option value="transition">有向转换（按下方配置）</option>' +
            "</select></label>" +
        "</div>" +
        '<label class="plan-field"><span>半径（km，仅 radius 生效）</span>' +
          '<input class="plan-input" type="number" min="0.1" max="50" step="0.1" id="gateKm"></label>' +
        '<label class="plan-field"><span>类型转换（behavior_key：from=to1,to2；仅 transition 生效）</span>' +
          '<textarea class="plan-input gate-trans" id="gateTransitions" rows="4" ' +
            'placeholder="bk_盗窃=bk_抢劫&#10;bk_刷单=bk_客服,bk_投资"></textarea></label>' +
        '<div class="tg-acts">' +
          '<button type="button" class="plan-act primary" data-gateact="save">保存硬门</button>' +
        "</div>" +
      "</div>" +
      "</section>" +
      "</div>" +
      "</div></div>";
    host.appendChild(wrap);

    // 🔴 隐藏挂在**遮罩**上（不是卡片）：开关一处，卡片和背景一起进出。
    const modal = wrap.querySelector("#paletteBackdrop");
    const menu = wrap.querySelector("#paletteMenu");
    const user = document.getElementById("sideUser");
    const close = () => {
      modal.hidden = true;
      if (user) user.setAttribute("aria-expanded", "false");
    };
    const toggle = () => {
      const open = modal.hidden;
      modal.hidden = !open;
      if (user) user.setAttribute("aria-expanded", String(open));
      // 计划列表**展开时才读**（开屏不替每个人多打一次接口）；`force` 每次展开重读，
      // 免得看到别的标签页刚改过的旧值。
      if (open) { FW.loadPlanSection(true); FW.loadMineSection(true); }
      if (open) { FW.loadTypeGovernanceSection(true); FW.loadGateSection(true); }
      if (open) FW._restoreSettingsTab();
    };
    // 左下角的账号行是这张设置面板**唯一**的可见入口（原「档案台」按钮已让位给返回工作台）。
    // 🔴 三个包的 `#sideUser` 都会被 live.js 的 `loadIdentity()` **重写 innerHTML**
    //    ⇒ ⛔ 不往它里面塞节点（会被抹掉），只在侧栏上做委托；
    //    无障碍属性挂在节点上，`innerHTML` 重写不会动它们。
    if (user) {
      user.title = "点击打开设置（配色 / 定时研判 / 全库挖掘 / 类型治理 / 串并硬门）";
      user.setAttribute("role", "button");
      user.setAttribute("tabindex", "0");
      user.setAttribute("aria-haspopup", "dialog");
      user.setAttribute("aria-expanded", "false");
      user.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); }
      });
    }
    host.addEventListener("click", e => {
      const t = e.target.closest ? e.target.closest("#sideUser, .user") : null;
      if (!t || !host.contains(t)) return;
      e.stopPropagation();
      toggle();
    });
    menu.addEventListener("click", e => {
      const tab = e.target.closest("[data-settab]");
      if (tab) {
        FW._setSettingsTab(tab.dataset.settab, false);
        return;
      }
      const x = e.target.closest("[data-act]");
      if (x) {
        if (x.dataset.act === "close") close();
        return;
      }
      // 计划区（编辑 / 预设 / 保存 / 管理全部）先接 —— 它们也用 `.palette-act` 之外的名字
      const pAct = e.target.closest("[data-pact]");
      if (pAct) {
        FW._planAction(pAct.dataset.pact, pAct, close);
        return;
      }
      const pMode = e.target.closest("[data-personnel-mode]");
      if (pMode) {
        close();
        if (FW.openPersonnelMode) FW.openPersonnelMode(pMode.dataset.personnelMode);
        return;
      }
      const mAct = e.target.closest("[data-mact]");
      if (mAct) {
        FW._mineAction(mAct.dataset.mact, mAct);
        return;
      }
      const tStep = e.target.closest("[data-tgstep]");
      if (tStep) {
        FW._tgSetStep(tStep.dataset.tgstep, true);
        return;
      }
      const tAct = e.target.closest("[data-tgact]");
      if (tAct) {
        FW._tgAction(tAct.dataset.tgact, tAct);
        return;
      }
      const gAct = e.target.closest("[data-gateact]");
      if (gAct) {
        FW._gateAction(gAct.dataset.gateact, gAct);
        return;
      }
      const act = e.target.closest(".palette-act");
      if (act) {
        if (act.id === "paletteFollow" && FW.spacePalette) {
          FW.setPalette(FW.spacePalette.id, { origin: "space", clearUserPref: true });
          close();
        }
        return;
      }
      const opt = e.target.closest(".palette-opt");
      if (!opt) return;
      FW.setPalette(opt.dataset.palette, { origin: "user" });
      close();
    });
    menu.addEventListener("keydown", e => {
      if (e.target.closest && e.target.closest(".set-tabs")) {
        FW._settingsTabKey(e);
      }
    });
    menu.addEventListener("change", e => {
      const pick = e.target.closest ? e.target.closest('input[name="tgSourceField"]') : null;
      if (pick) {
        document.querySelectorAll(".tg-src-pick").forEach(row => {
          const input = row.querySelector('input[name="tgSourceField"]');
          row.classList.toggle("on", !!(input && input.checked));
        });
        return;
      }
      const sel = e.target.closest ? e.target.closest("#tgDs") : null;
      if (!sel) return;
      FW.tgState.dsId = String(sel.value || "");
      // 换数据源 = 重新开始：回到第 1 步看新的表/字段，不沿用上一个源的扫描结果。
      FW.tgState.step = "scan";
      const result = document.getElementById("tgScanResult");
      if (result) result.innerHTML = "";
      FW.loadTypeGovernanceSection(true);
    });
    // 菜单里的点击不能冒到 document 上（那会立刻把自己关掉）
    menu.addEventListener("click", e => e.stopPropagation());
    document.addEventListener("click", close);
    document.addEventListener("keydown", e => { if (e.key === "Escape") close(); });
    FW.paintPaletteSwitch();
  },

  /* ---- 设置弹窗分区（2026-11-30）------------------------------------
     🔴 分区只是**显示层**：切 tab 不销毁 DOM，未保存的输入还在原处。
     🔴 `[hidden]` 必须配 `.set-pane[hidden]{display:none}` —— 只写 `display:flex`
        会把 hidden 盖掉，五个分区同时摊开。 */
  settingsTab: "type",

  _setSettingsTab(name, focus) {
    const tabs = Array.prototype.slice.call(
      document.querySelectorAll("[data-settab]"));
    if (!tabs.length) return;
    // 兜底 = **第一个 tab**（当前是类型治理），⛔ 再写死 `appearance` ——
    // 外观已经排到最后，写死会让人一开窗看到最不重要的那一页。
    const valid = tabs.some(function (t) { return t.dataset.settab === name; })
      ? name : tabs[0].dataset.settab;
    FW.settingsTab = valid;
    tabs.forEach(function (t) {
      const on = t.dataset.settab === valid;
      t.classList.toggle("on", on);
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      if (on && focus) t.focus();
    });
    document.querySelectorAll("[data-setpane]").forEach(function (p) {
      p.hidden = p.dataset.setpane !== valid;
    });
    if (valid === "implicit") {
      const sel = document.getElementById("tgImpType");
      if (sel && !sel.dataset.impBound) {
        sel.dataset.impBound = "1";
        sel.addEventListener("change", () => FW._tgImpLoad());
      }
      const editor = document.getElementById("tgImpEditor");
      if (editor && !editor.dataset.impBound) {
        editor.dataset.impBound = "1";
        editor.addEventListener("click", e => {
          const delVal = e.target.closest("[data-imp-del-val]");
          if (delVal) {
            const chip = delVal.closest(".imp-chip");
            if (chip) chip.remove();
            return;
          }
          const delKey = e.target.closest("[data-imp-del-key]");
          if (delKey) {
            const row = delKey.closest(".imp-key");
            if (row) row.remove();
            return;
          }
          const addBtn = e.target.closest("[data-imp-add-btn]");
          if (addBtn) {
            const row = addBtn.closest(".imp-key");
            const inp = row ? row.querySelector("[data-imp-add]") : null;
            if (row && inp) {
              FW._tgImpAddValue(row, inp.value);
              inp.value = "";
              inp.focus();
            }
          }
        });
        editor.addEventListener("keydown", e => {
          if (!e.target.matches("[data-imp-add]") || e.key !== "Enter") return;
          e.preventDefault();
          const row = e.target.closest(".imp-key");
          FW._tgImpAddValue(row, e.target.value);
          e.target.value = "";
        });
      }
      const stats = document.getElementById("tgImpStats");
      if (stats && !stats.dataset.impBound) {
        stats.dataset.impBound = "1";
        stats.addEventListener("click", e => {
          const addStat = e.target.closest("[data-imp-stat-add]");
          if (addStat) {
            const key = String(addStat.getAttribute("data-imp-stat-key") || "");
            const value = String(addStat.getAttribute("data-imp-stat-add") || "");
            const rows = editor ? Array.prototype.slice.call(
              editor.querySelectorAll(".imp-key")) : [];
            const row = rows.find(r => String(r.getAttribute("data-imp-key")) === key);
            if (!row) {
              FW._tgImpNote("当前编辑区没有 key「" + key + "」；先新增这个 key，" +
                "或切到对应 L2 再采纳。", true);
              return;
            }
            FW._tgImpAddValue(row, value);
            return;
          }
          const statBtn = e.target.closest("[data-imp-stat-suggest]");
          if (statBtn) {
            const keyEl = document.getElementById("tgImpKey");
            if (keyEl) keyEl.value = String(
              statBtn.getAttribute("data-imp-stat-suggest") || "");
            FW._tgImpSuggest();
            return;
          }
          const btn = e.target.closest("[data-imp-suggest-val]");
          if (!btn) return;
          const key = String(btn.getAttribute("data-imp-suggest-key") || "");
          const rows = editor ? Array.prototype.slice.call(
            editor.querySelectorAll(".imp-key")) : [];
          const row = rows.find(r => String(r.getAttribute("data-imp-key")) === key);
          if (row) {
            FW._tgImpAddValue(row, btn.getAttribute("data-imp-suggest-val"));
            btn.disabled = true;
          }
        });
      }
      // 🆕 建议按钮在 ④ 的独立容器里（不再覆盖 ② 统计）。
      const sugg = document.getElementById("tgImpSuggestions");
      if (sugg && !sugg.dataset.impBound) {
        sugg.dataset.impBound = "1";
        sugg.addEventListener("click", e => {
          const btn = e.target.closest("[data-imp-suggest-val]");
          if (!btn) return;
          const key = String(btn.getAttribute("data-imp-suggest-key") || "");
          const rows = editor ? Array.prototype.slice.call(
            editor.querySelectorAll(".imp-key")) : [];
          const row = rows.find(r => String(r.getAttribute("data-imp-key")) === key);
          if (row) {
            FW._tgImpAddValue(row, btn.getAttribute("data-imp-suggest-val"));
            btn.disabled = true;
          }
        });
      }
      FW._tgImpLoad();
    }
    try { localStorage.setItem("investigation-settings-tab", valid); }
    catch (e) { /* 隐私模式写不进：本窗口仍生效 */ }
  },

  _restoreSettingsTab() {
    let name = "";
    try { name = localStorage.getItem("investigation-settings-tab") || ""; }
    catch (e) { /* 隐私模式 */ }
    FW._setSettingsTab(name, false);  // 空/未知 ⇒ `_setSettingsTab` 落第一个 tab
  },

  _settingsTabKey(e) {
    const keys = ["ArrowLeft", "ArrowRight", "Home", "End"];
    if (keys.indexOf(e.key) < 0) return;
    const tabs = Array.prototype.slice.call(
      document.querySelectorAll("[data-settab]"));
    if (!tabs.length) return;
    e.preventDefault();
    const cur = tabs.findIndex(function (t) {
      return t.dataset.settab === FW.settingsTab;
    });
    const idx = e.key === "Home" ? 0
      : e.key === "End" ? tabs.length - 1
      : e.key === "ArrowLeft" ? (cur <= 0 ? tabs.length - 1 : cur - 1)
      : (cur >= tabs.length - 1 ? 0 : cur + 1);
    FW._setSettingsTab(tabs[idx].dataset.settab, true);
  },

  /* ---- 定时研判（账号弹窗第二节）----
     2026-11-29 用户：「这个设置，我建议是放在角色信息里面，角色信息点击后有个编辑窗口，
     而不是现在只显示背景色彩」⇒ 账号弹窗从「配色菜单」升级为「显示 + 定时研判」。

     🔴 这里**只做就地编辑**：频次 / 时间点（cron）、数据范围（最近 N 天）、启用。
        新建、试跑、删除仍在「自动研判」页（`inv-ops.js::renderPlans`）——
        两处共用同一组端点，⛔ 不复制编辑器逻辑（复制两份 ⇒ 行为漂移且看不出来）。
     🔴 保存是 **upsert（整条计划）**：只发改动字段会把 name/question/seeds 静默清空。
     🔴 读计划失败 ≠ 没有计划：403/404 必须说「模块没开 / 角色看不到」。
     🔴 `recent_days=0` 是**合法的「不限」**，⛔ 当成空值丢掉。 */
  planState: { items: [], loaded: false, msg: "" },

  async loadPlanSection() {
    const list = document.getElementById("planSecList");
    const note = document.getElementById("planSecMsg");
    if (!list || !note) return false;
    note.textContent = "正在读取本空间的研判计划…";
    try {
      const r = await fetch("/api/v1/investigation/plans", {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      if (!r.ok) {
        note.textContent = (r.status === 403 || r.status === 404)
          ? "本空间没有开通研判模块（或当前角色看不到计划）—— 这不等于「没有计划」。"
          : "读取计划失败：HTTP " + r.status;
        list.innerHTML = "";
        return false;
      }
      const j = await r.json();
      FW.planState.items = Array.isArray(j.items) ? j.items : [];
      note.textContent = "";  // ⚠️ 不在这里清掉，面板永远停在「正在读取…」
      FW.paintPlans();
      return true;
    } catch (e) {
      note.textContent = "读取计划失败：" + ((e && e.message) || e) +
        " —— 这不等于「没有计划」。";
      list.innerHTML = "";
      return false;
    }
  },

  _planNote(text) {
    const note = document.getElementById("planSecMsg");
    if (note) note.textContent = text || "";
  },

  _plansPageLink() {
    const P = window.PACK;
    return (P && P.pages && P.pages.plans)
      ? '<button type="button" class="plan-act plan-link" data-pact="all">' +
        "管理全部计划（新建 / 试跑 / 删除）→</button>"
      : "";
  },

  _cronText(cron) {
    // 显示用；认不出**原样显示**（⛔ 猜一个日出来）。与 `inv-ops.js::cronText` 同一纪律。
    const f = String(cron || "").trim().split(/\s+/);
    if (f.length !== 5) return cron || "—";
    const [mi, hr, dom, mon, dow] = f;
    if (!/^\d+$/.test(mi) || !/^\d+$/.test(hr)) return cron;
    const hm = ("0" + hr).slice(-2) + ":" + ("0" + mi).slice(-2);
    if (dom === "*" && mon === "*" && dow === "*") return "每天 " + hm;
    if (dom === "*" && mon === "*" && dow === "1-5") return "工作日 " + hm;
    return cron;
  },

  _planItemHTML(p) {
    const id = escHtml(p.id);
    const range = Number(p.recent_days) > 0
      ? "最近 " + Number(p.recent_days) + " 天" : "不限";
    const presets = [
      ["每天 07:30", "30 7 * * *"], ["每天 09:00", "0 9 * * *"],
      ["工作日 08:30", "30 8 * * 1-5"], ["每周一 08:00", "0 8 * * 1"],
    ].map(([label, cron]) =>
      `<button type="button" class="plan-preset" data-pact="preset" data-cron="${escHtml(cron)}">` +
      escHtml(label) + "</button>").join("");
    const meta = FW._cronText(p.cron) + " · 范围 " + range +
      (p.enabled === false ? " · 已暂停" : "");
    return '<div class="plan-item" data-pid="' + id + '">' +
      '<div class="plan-item-hd"><b>' + escHtml(p.name) + "</b>" +
        '<span class="palette-note" title="' + escHtml(meta) + '">' +
          escHtml(meta) + "</span>" +
        '<button type="button" class="plan-act" data-pact="edit">编辑</button></div>' +
      '<div class="plan-edit" hidden>' +
        '<label class="plan-field"><span>触发时间（5 段 cron）</span>' +
          '<input class="plan-input" data-f="cron" maxlength="64" value="' +
            escHtml(p.cron) + '"></label>' +
        '<div class="plan-presets">' + presets + "</div>" +
        '<label class="plan-field"><span>数据范围（最近 N 天，0 = 不限）</span>' +
          '<input class="plan-input" type="number" min="0" max="3650" data-f="recent" value="' +
            (Number(p.recent_days) || 0) + '"></label>' +
        '<label class="plan-check"><input type="checkbox" data-f="enabled"' +
          (p.enabled === false ? "" : " checked") + "> 启用（保存后到点自动跑）</label>" +
        '<div class="plan-edit-acts">' +
          '<button type="button" class="plan-act primary" data-pact="save">保存</button>' +
        "</div>" +
      "</div></div>";
  },

  paintPlans() {
    const list = document.getElementById("planSecList");
    if (!list) return;
    const items = FW.planState.items || [];
    if (!items.length) {
      list.innerHTML = '<div class="palette-note">本空间还没有自动研判计划。' +
        "到「自动研判」页建一条，或让管理员先配好。</div>" + FW._plansPageLink();
      return;
    }
    list.innerHTML = items.map(p => FW._planItemHTML(p)).join("") + FW._plansPageLink();
  },

  _planAction(act, el, close) {
    if (act === "all") {
      close();
      if (window.PACK && window.PACK.pages && window.PACK.pages.plans) {
        location.hash = "plans";
      }
      return;
    }
    const item = el.closest(".plan-item");
    if (!item) return;
    if (act === "edit") {
      const box = item.querySelector(".plan-edit");
      if (!box) return;
      const open = box.hidden;
      document.querySelectorAll("#planSecList .plan-edit").forEach(x => { x.hidden = true; });
      box.hidden = !open;
      FW._planNote("");
      return;
    }
    if (act === "preset") {
      const inp = item.querySelector('[data-f="cron"]');
      if (inp) inp.value = el.dataset.cron || "";
      return;
    }
    if (act === "save") {
      const plan = (FW.planState.items || []).find(p => p.id === item.dataset.pid);
      if (plan) FW._planSave(plan, item);
    }
  },

  async _planSave(plan, item) {
    const val = sel => {
      const n = item.querySelector(sel);
      return n ? String(n.value || "").trim() : "";
    };
    const cron = val('[data-f="cron"]');
    const recent = Number(val('[data-f="recent"]') || 0);
    const en = item.querySelector('[data-f="enabled"]');
    const enabled = !!(en && en.checked);
    if (cron.split(/\s+/).length !== 5) {
      FW._planNote("触发时间要 5 段 cron（例如每天 07:30 = 「30 7 * * *」；周日写 7）。");
      return;
    }
    if (!Number.isInteger(recent) || recent < 0 || recent > 3650) {
      FW._planNote("数据范围要填 0~3650 的整数（0 = 不限）。");
      return;
    }
    // 整条 upsert：name / question / seeds / 每日上限都带上（缺一个就被清空）
    const body = {
      id: plan.id,
      name: plan.name,
      question: plan.question,
      cron: cron,
      seeds: (plan.seeds || []).map(s => ({
        type: s.type, id: s.id, label: s.label || s.id,
      })),
      max_runs_per_day: Number(plan.max_runs_per_day) || 1,
      recent_days: recent,
      enabled: enabled,
    };
    try {
      const r = await fetch("/api/v1/investigation/plans", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body),
      });
      if (!r.ok) {
        let detail = "";
        try { const j = await r.json(); detail = j.detail || j.error || ""; }
        catch (e) { /* 非 JSON（网关页）就用状态码 */ }
        FW._planNote("保存失败：" + (detail || ("HTTP " + r.status)));
        return;
      }
      // 先重读（成功后会清空提示条），再落「已保存」—— 顺序反了那句提示会被抹掉。
      // 重读失败时**别**盖掉它的错因：保存成功 ≠ 列表已经刷新。
      const reread = await FW.loadPlanSection(true);
      FW._planNote(reread
        ? "已保存「" + plan.name + "」：下次触发按新设置。"
        : "已保存「" + plan.name + "」，但列表没能重读 —— 刷新页面再确认一遍。");
    } catch (e) {
      FW._planNote("保存失败：" + ((e && e.message) || e));
    }
  },

  /* ---- 全库串并挖掘（2026-11-29）------------------------------------
     🔴 与「研判运行顺带算相似度」是**两个开关**：那边控制一次研判收尾算不算，
     这边是独立任务（无需线索、定期扫全库）。两处文案都必须写清，否则用户
     打开一个以为另一个也开了。
     🔴 三态：`latest=null` = **从没挖过**，⛔ 画成「挖过、0 组」；失败要显示原因码。 */
  mineState: { config: null, latest: null, progress: null,
               preview: null, previewAt: 0, previewRange: null,
               confirm: false, confirmWarnings: [], loaded: false, poll: null },

  async loadMineSection() {
    const msg = document.getElementById("mineMsg");
    const card = document.getElementById("mineCard");
    if (!msg || !card) return false;
    msg.textContent = "正在读取全库挖掘设置…";
    try {
      const r = await fetch("/api/v1/investigation/similarity/mine", {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      if (!r.ok) {
        msg.textContent = (r.status === 403 || r.status === 404)
          ? "本空间没有开通研判模块（或当前角色看不到设置）—— 这不等于「没有配置」。"
          : "读取全库挖掘设置失败：HTTP " + r.status;
        card.hidden = true;
        return false;
      }
      const j = await r.json();
      FW.mineState.config = (j && j.config) || {};
      FW.mineState.latest = (j && j.latest) || null;
      FW.mineState.progress = (j && j.progress) || null;
      FW.mineState.loaded = true;
      msg.textContent = "";
      FW.paintMine();
      if (FW.mineState.progress && FW.mineState.progress.running) {
        FW._startMinePoll();
      } else {
        FW._stopMinePoll();
      }
      return true;
    } catch (e) {
      msg.textContent = "读取全库挖掘设置失败：" + ((e && e.message) || e) +
        " —— 这不等于「没有配置」。";
      card.hidden = true;
      return false;
    }
  },

  _mineNote(text) {
    const note = document.getElementById("mineMsg");
    if (note) note.textContent = text || "";
  },

  _paintMinePreview() {
    const el = document.getElementById("minePreview");
    if (!el) return;
    const p = FW.mineState.preview;
    if (!p) { el.hidden = true; return; }
    el.hidden = false;
    if (p.ok === false) {
      el.textContent = "文本来源检测失败：" + String(p.error || "未知原因");
      el.className = "mine-preview warn";
      el.title = "";
      return;
    }
    const b = p.by_source || {};
    const warnings = Array.isArray(p.warnings) ? p.warnings : [];
    const range = Number(p.recent_days || 0);
    const scope = range > 0 ? ("最近 " + range + " 天") : "全库";
    const cells = [
      ["报案正文", Number(b.report || 0)],
      ["受害人描述", Number(b.victim || 0)],
      ["类型模板", Number(b.case_summary || 0)],
    ];
    if (b.unknown) cells.push(["未知/空", Number(b.unknown || 0)]);
    const est = p.estimates || null;
    const ids = p.identifiers || null;
    const meta = [];
    if (est) {
      if (Number(est.combined_model_calls || 0) > 0) {
        meta.push("预计模型调用 " + Number(est.max_model_calls || 0) +
          "（动作+隐性合并 " + Number(est.combined_model_calls || 0) +
          " · 概要兜底 " + Number(est.summary_model_calls || 0) + "）");
      } else {
        meta.push("预计模型调用 " + Number(est.max_model_calls || 0) +
          "（动作 " + Number(est.action_model_calls || 0) +
          " · 隐性 " + Number(est.implicit_model_calls || 0) +
          " · 概要兜底 " + Number(est.summary_model_calls || 0) + "）");
      }
    }
    meta.push("文本策略：" + String(p.text_policy || "auto"));
    if (ids) {
      const cov = ids.coverage || {};
      meta.push("逃生标识挂载 " + Number(ids.attached || 0) + " 起（" +
        Object.keys(cov).map(k => k + " " + Number(cov[k] || 0)).join(" / ") + "）");
    }
    el.innerHTML =
      '<div class="mine-preflight-hd">文本来源预检 · ' + scope + " · " +
        Number(p.total_cases || 0) + " 起" +
        (warnings.length ? '<span class="mine-preflight-flag">需确认</span>' : "") +
      "</div>" +
      '<div class="mine-preflight-grid">' +
        cells.map(c => '<span class="mine-preflight-cell"><b>' + c[1] +
          "</b>" + escHtml(c[0]) + "</span>").join("") +
      "</div>" +
      '<div class="mine-preflight-meta">' + escHtml(meta.join(" · ")) + "</div>" +
      (warnings.length
        ? '<div class="mine-preflight-warn">⚠ ' +
          warnings.map(escHtml).join("<br>⚠ ") + "</div>"
        : "");
    el.className = "mine-preview" + (warnings.length ? " warn" : "");
    const samples = [];
    Object.keys(p.samples || {}).forEach(k => {
      (p.samples[k] || []).forEach(s => {
        if (s.summary) samples.push(k + " #" + s.case_id + "：" + s.summary);
      });
    });
    el.title = samples.join("\n");
  },

  async _minePreview(quiet) {
    if (!quiet) FW._mineNote("正在检测文本来源…");
    try {
      const r = await fetch("/api/v1/investigation/similarity/text-preview", {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      let j = null;
      try { j = await r.json(); } catch (e) { /* 非 JSON */ }
      if (!r.ok) {
        const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
        FW.mineState.preview = { ok: false, error: detail };
        FW._paintMinePreview();
        if (!quiet) FW._mineNote("文本来源检测失败：" + detail, true);
        return false;
      }
      FW.mineState.preview = j || { ok: false, error: "空响应" };
      FW.mineState.previewAt = Date.now();
      FW.mineState.previewRange = Number((FW.mineState.config || {}).recent_days || 0);
      FW.mineState.confirm = false;
      FW._paintMinePreview();
      if (!quiet) FW._mineNote("文本来源检测完成。");
      return FW.mineState.preview.ok !== false;
    } catch (e) {
      FW.mineState.preview = { ok: false, error: (e && e.message) || String(e) };
      FW._paintMinePreview();
      if (!quiet) FW._mineNote("文本来源检测失败：" + FW.mineState.preview.error, true);
      return false;
    }
  },

  _mineProgressText(p) {
    if (!p) return "";
    if (p.running) {
      let out = "挖掘中：" + String(p.message || p.phase || "运行中");
      const cur = Number(p.current), total = Number(p.total);
      if (Number.isFinite(cur) && Number.isFinite(total) && total > 0) {
        out += "（" + cur + "/" + total + "）";
      }
      if (Number.isFinite(Number(p.percent))) out += " " + Number(p.percent) + "%";
      return out;
    }
    if (p.status === "ok") return "上次挖掘已完成。";
    if (p.status) return "上次挖掘未跑成：" + String(p.error || p.status);
    return "";
  },

  _paintMineProgress() {
    const box = document.getElementById("mineProgress");
    const bar = document.getElementById("mineBar");
    const pct = document.getElementById("minePct");
    if (!box || !bar || !pct) return;
    const p = FW.mineState.progress;
    if (!p) { box.hidden = true; return; }
    box.hidden = false;
    const percent = Number(p.percent);
    if (p.running && !Number.isFinite(percent)) {
      box.classList.add("indeterminate");
      bar.style.width = "35%";
      pct.textContent = "运行中";
    } else {
      box.classList.remove("indeterminate");
      const width = Number.isFinite(percent) ? Math.max(0, Math.min(100, percent)) : 0;
      bar.style.width = width + "%";
      pct.textContent = width + "%";
    }
  },

  _stopMinePoll() {
    if (FW.mineState.poll) {
      clearInterval(FW.mineState.poll);
      FW.mineState.poll = null;
    }
  },

  _startMinePoll() {
    if (FW.mineState.poll) return;
    FW.mineState.poll = setInterval(() => FW.pollMineStatus(), 2000);
  },

  async pollMineStatus() {
    try {
      const r = await fetch("/api/v1/investigation/similarity/mine/status", {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      if (!r.ok) return;
      const j = await r.json();
      FW.mineState.progress = (j && j.progress) || null;
      FW.paintMine();
      if (!FW.mineState.progress || !FW.mineState.progress.running) {
        FW._stopMinePoll();
        FW.loadMineSection();
        // 🆕 挖掘完成 ⇒ 通知当前页（串并屏）重读候选簇，⛔ 让用户手动刷新。
        window.dispatchEvent(new CustomEvent("fw:mine-done", {
          detail: { status: String((FW.mineState.progress || {}).status || "") },
        }));
      }
    } catch (e) { /* 下一次轮询再试 */ }
  },

  _mineStatusText(cfg, latest) {
    const c = cfg || {};
    const parts = [];
    const st = String(c.last_status || "");
    if (!st) parts.push("定时：等待首次触发");
    else if (st === "ok") parts.push("定时：上次成功");
    else parts.push("定时：上次失败 —— " + String(c.last_error || "原因未知"));
    if (latest) {
      const at = String(latest.created_at || "").replace("T", " ").slice(0, 16);
      if (latest.evaluated === true) {
        parts.push("最近结果：" + (at || "时间未知") + " 读入 " +
          Number(latest.case_count || 0) + " 起，聚出 " +
          Number(latest.clusters || 0) + " 组");
      } else if (latest.evaluated === false) {
        parts.push("最近一次未跑成：" + String(latest.degraded || "未知原因"));
      } else {
        parts.push("最近一次：结果状态未知");
      }
    } else {
      parts.push("结果：从没挖过（还没有任何结果，不等于 0 组）");
    }
    return parts.join(" · ");
  },

  paintMine() {
    const card = document.getElementById("mineCard");
    if (!card) return;
    const c = FW.mineState.config || {};
    card.hidden = false;
    const en = document.getElementById("mineEnabled");
    if (en) en.checked = c.enabled === true;
    const cron = document.getElementById("mineCron");
    if (cron) cron.value = String(c.cron || "");
    const recent = document.getElementById("mineRecent");
    // 🔴 `0` 是合法的「不限（全库）」，⛔ 判成空值清掉。
    if (recent) recent.value = String(Number(c.recent_days) || 0);
    const range = Number(c.recent_days) || 0;
    const scope = range > 0 ? ("检测范围：最近 " + range + " 天") : "检测范围：全库";
    const checkScope = document.getElementById("mineCheckScope");
    if (checkScope) checkScope.textContent = scope;
    const runScope = document.getElementById("mineRunScope");
    if (runScope) runScope.textContent = range > 0
      ? ("挖掘范围：最近 " + range + " 天") : "挖掘范围：全库";
    const hint = document.getElementById("mineRunHint");
    if (hint) {
      const p = FW.mineState.progress;
      const pv = FW.mineState.preview;
      if (p && p.running) {
        hint.textContent = FW._mineProgressText(p);
        hint.className = "plan-status";
      } else if (p && p.status === "ok") {
        // 跑完只报结果；界面上没有「启动挖掘」这个按钮，⛔ 提示再点一次。
        hint.textContent = "上次挖掘已完成。";
        hint.className = "plan-status";
      } else if (p && p.status && p.status !== "ok") {
        hint.textContent = "上次挖掘未跑成：" + String(p.error || p.status);
        hint.className = "plan-status err";
      } else if (!p && FW.mineState.latest
                 && FW.mineState.latest.evaluated === true) {
        hint.textContent = "最近一次挖掘已有结果。";
        hint.className = "plan-status";
      } else if (!pv) {
        hint.textContent = "先完成①文本来源检测，再点「立即挖掘一次」。";
        hint.className = "plan-status";
      } else if (pv.ok === false) {
        hint.textContent = "①检测失败：" + String(pv.error || "未知原因");
        hint.className = "plan-status err";
      } else if ((pv.warnings || []).length) {
        hint.textContent = "①检测有风险；点击后会要求二次确认。";
        hint.className = "plan-status err";
      } else {
        hint.textContent = "①检测通过，可以点「立即挖掘一次」。";
        hint.className = "plan-status";
      }
    }
    const st = document.getElementById("mineStatus");
    if (st) {
      const p = FW.mineState.progress;
      st.textContent = FW._mineStatusText(c, FW.mineState.latest);
      // 只有「最近一次没跑成 / 定时上次失败」才染红；⛔ 让「从没挖过」也像报错。
      const bad = (FW.mineState.latest && FW.mineState.latest.evaluated === false) ||
        c.last_status === "failed" || (p && !p.running && p.status === "failed");
      st.className = "plan-status" + (bad ? " err" : "");
    }
    FW._paintMineProgress();
  },

  _mineAction(act, el) {
    if (act === "mine-edit") {
      const box = document.getElementById("mineEdit");
      if (box) { box.hidden = !box.hidden; FW._mineNote(""); }
      return;
    }
    if (act === "mine-preset") {
      const inp = document.getElementById("mineCron");
      if (inp) inp.value = el.dataset.cron || "";
      return;
    }
    if (act === "mine-save") { FW._mineSave(); return; }
    if (act === "mine-check") { FW._minePreview(); return; }
    if (act === "mine-run") { FW._mineRunNow(); }
  },

  async _mineSave() {
    const val = id => {
      const n = document.getElementById(id);
      return n ? String(n.value || "").trim() : "";
    };
    const cron = val("mineCron");
    const recent = Number(val("mineRecent") || 0);
    const en = document.getElementById("mineEnabled");
    const enabled = !!(en && en.checked);
    if (cron.split(/\s+/).length !== 5) {
      FW._mineNote("触发时间要 5 段 cron（例如每天 02:00 = 「0 2 * * *」；周日写 7）。");
      return;
    }
    if (!Number.isInteger(recent) || recent < 0 || recent > 3650) {
      FW._mineNote("数据范围要填 0~3650 的整数（0 = 不限 = 全库）。");
      return;
    }
    try {
      const r = await fetch("/api/v1/investigation/similarity/mine", {
        method: "PUT",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ enabled: enabled, cron: cron, recent_days: recent }),
      });
      if (!r.ok) {
        let detail = "";
        try { const j = await r.json(); detail = j.detail || j.error || ""; }
        catch (e) { /* 非 JSON（网关页）就用状态码 */ }
        FW._mineNote("保存失败：" + (detail || ("HTTP " + r.status)));
        return;
      }
      // 「关 → 开」那次服务端会立刻踢一轮（`started`），如实说出来；
      // 已启用时改时间/范围不会重跑。响应体读不到不影响保存本身。
      let kicked = false;
      try {
        const j = await r.json();
        kicked = !!(j && j.started);
      } catch (e) { /* 配置已经存好 */ }
      // 配置变了 ⇒ 上次文本来源预检作废。
      FW.mineState.preview = null;
      FW.mineState.previewAt = 0;
      FW._paintMinePreview();
      // 先重读（成功会清空提示条），再落「已保存」；重读失败别盖掉它的错因。
      const reread = await FW.loadMineSection();
      FW._mineNote(reread
        ? (kicked
            ? "已保存，并已开始第一次扫描：扫完到「串并」屏看候选簇。"
            : (enabled ? "已保存：到点自动扫全库。" : "已保存：自动扫已暂停。"))
        : "已保存，但设置没能重读 —— 刷新页面再确认一遍。");
    } catch (e) {
      FW._mineNote("保存失败：" + ((e && e.message) || e));
    }
  },

  async _mineRunNow() {
    const range = Number((FW.mineState.config || {}).recent_days || 0);
    const fresh = FW.mineState.preview && FW.mineState.previewAt
      && (Date.now() - FW.mineState.previewAt < 120000)
      && FW.mineState.previewRange === range;
    if (!fresh) {
      FW._mineNote("先检测本次会用的文本来源…");
      const ok = await FW._minePreview(true);
      if (!ok) {
        FW._mineNote("文本来源预检没通过（或检测失败），本次没有启动挖掘。", true);
        return;
      }
    }
    const warnings = (FW.mineState.preview && FW.mineState.preview.warnings) || [];
    if (warnings.length && !FW.mineState.confirm) {
      FW.mineState.confirm = true;
      FW.mineState.confirmWarnings = warnings.slice();
      FW._mineNote("预检发现风险，再点一次「立即挖掘」确认继续：" +
        warnings.join(" "), true);
      return;
    }
    const confirmed = (FW.mineState.confirmWarnings || []).slice();
    FW.mineState.confirm = false;
    FW.mineState.confirmWarnings = [];
    FW._mineNote("正在启动全库挖掘…");
    try {
      const r = await fetch("/api/v1/investigation/similarity/mine/run", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json",
                   Accept: "application/json" },
        body: JSON.stringify({ confirmed_warnings: confirmed }),
      });
      if (!r.ok) {
        let detail = "";
        try { const j = await r.json(); detail = j.detail || j.error || ""; }
        catch (e) { /* 非 JSON */ }
        FW._mineNote("启动失败：" + (detail || ("HTTP " + r.status)));
        return;
      }
      const j = await r.json();
      if (j && j.started) {
        FW._mineNote("已开始挖掘：进度会在这里刷新，扫完到「串并」屏看候选簇。");
        FW.mineState.progress = { running: true, message: "已启动，等待执行",
                                  current: 0, total: null, percent: null };
        FW.paintMine();
        FW._startMinePoll();
      } else {
        FW._mineNote("上一次挖掘还在跑 —— 本次没有重复启动。");
        FW.pollMineStatus();
      }
    } catch (e) {
      FW._mineNote("启动失败：" + ((e && e.message) || e));
    }
  },

  /* ---- 案件类型治理（B0-2，2026-11-30）-------------------------------
     🔴 入口在账号弹窗：客户码表先扫描 → 模型只提议 → 人工批准。
     🔴 `pending` 不是「已生效」；只有 approved 参与语义类型组/覆盖率。
     🔴 写面只有管理员；读面 analyst。403 必须说清，⛔ 画成「没有数据」。 */
  tgState: { ds: [], dsId: "", items: [], total: 0, cov: null,
             group: null, dsLoaded: false, busy: false,
             taxTree: [], taxByPath: {}, imp: null,
             step: "scan", sources: null, detectToken: 0 },

  _tgNote(text, err) {
    const note = document.getElementById("tgMsg");
    if (!note) return;
    note.textContent = text || "";
    note.className = "palette-note" + (err ? " err" : "");
  },

  /* 每一步只显示自己的内容：切换 pane，⛔ 把所有步骤摊在同一页。 */
  _tgSetStep(step, focus) {
    const valid = ["scan", "approve", "advanced"];
    const name = valid.indexOf(step) >= 0 ? step : "scan";
    FW.tgState.step = name;
    document.querySelectorAll("[data-tgstep-pane]").forEach(p => {
      p.hidden = p.getAttribute("data-tgstep-pane") !== name;
    });
    document.querySelectorAll("[data-tgstep]").forEach(b => {
      const on = b.getAttribute("data-tgstep") === name;
      b.classList.toggle("on", on);
      b.setAttribute("aria-selected", String(on));
      b.tabIndex = on ? 0 : -1;
      if (on && focus) b.focus();
    });
  },

  async _tgDetectSources() {
    const ds = FW.tgState.dsId;
    const box = document.getElementById("tgSource");
    const scanBtn = document.querySelector('[data-tgact="scan"]');
    if (!box || !ds) return;
    const token = ++FW.tgState.detectToken;
    box.innerHTML = '<div class="tg-src-loading">正在检测客户库的 case_info 字段…</div>';
    if (scanBtn) scanBtn.disabled = true;
    try {
      const r = await fetch("/api/v1/investigation/type-governance/sources?datasource_id=" +
        encodeURIComponent(ds), {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      let j = null;
      try { j = await r.json(); } catch (e) { /* 非 JSON */ }
      // 用户可能已经切了数据源：旧响应⛔ 覆盖新数据源的检测结果。
      if (token !== FW.tgState.detectToken || ds !== FW.tgState.dsId) return;
      if (!r.ok) {
        const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
        // 404 不是「没有字段」，而是这条新接口根本没注册 —— 多半是 :8000
        // 还跑着旧代码；⛔ 别让用户把它理解成数据问题。
        const hint = r.status === 404
          ? " —— 检测接口未注册，通常是 :8000 还没重启加载新代码；请重启后端后再试。"
          : " —— 这不等于「没有类型字段」。";
        box.innerHTML = '<div class="tg-src-err">检测失败：' +
          escHtml(String(detail)) + hint + "</div>";
        return;
      }
      FW.tgState.sources = j;
      box.innerHTML = FW._tgSourceHTML(j);
      const count = Array.isArray(j && j.candidates) ? j.candidates.length : 0;
      if (scanBtn) {
        scanBtn.disabled = count === 0;
        scanBtn.title = count === 0
          ? "没有可扫描的候选字段；先在业务库确认类型列" : "";
      }
    } catch (e) {
      if (token !== FW.tgState.detectToken) return;
      box.innerHTML = '<div class="tg-src-err">检测失败：' +
        escHtml(String((e && e.message) || e)) + "</div>";
    }
  },

  _tgSourceHTML(j) {
    const cands = Array.isArray(j && j.candidates) ? j.candidates : [];
    if (!cands.length) {
      const warns = (j && Array.isArray(j.warnings) ? j.warnings : [])
        .map(w => '<div class="tg-src-warn">' + escHtml(String(w)) + "</div>")
        .join("");
      return '<div class="tg-src-card"><div class="tg-src-hd">没有检测到可扫描的类型字段</div>' +
        warns + "</div>";
    }
    const primary = String((j && j.primary) || "");
    let html = '<div class="tg-src-card">' +
      '<div class="tg-src-hd">检测到 <b>' + cands.length +
      '</b> 个候选字段 · 表 <code>case_info</code></div>' +
      '<div class="tg-src-tip">请选择本次扫描用哪一列；多个候选时必须人工确认，' +
      "别把类型名称列当成类型码。</div>";
    html += cands.map((c, i) => {
      const field = String((c && c.field) || "");
      const checked = field === primary || (!primary && i === 0);
      const samples = Array.isArray(c && c.samples) ? c.samples : [];
      return '<label class="tg-src-pick' + (checked ? " on" : "") + '">' +
        '<input type="radio" name="tgSourceField" value="' + escHtml(field) + '"' +
          (checked ? " checked" : "") + ">" +
        '<span class="tg-src-main"><b>' + escHtml(String((c && c.table) || "case_info")) +
          "." + escHtml(field) + "</b>" +
          '<span class="tg-src-role">' + escHtml(String((c && c.label) || "")) +
          "</span></span>" +
        '<span class="tg-src-samples">' +
          (samples.length
            ? "样例：" + samples.map(v => escHtml(String(v))).join(" · ")
            : "暂无样例") +
        "</span></label>";
    }).join("");
    const ns = j && j.name_source;
    if (ns) {
      html += '<div class="tg-src-meta">名称补全：<code>' + escHtml(String(ns.table)) +
        "." + escHtml(String(ns.code_field)) + " → " + escHtml(String(ns.name_field)) +
        "</code>（只补显示名，不参与枚举）</div>";
    }
    const texts = Array.isArray(j && j.text_sources) ? j.text_sources : [];
    if (texts.length) {
      html += '<div class="tg-src-meta">提议样例文本：' +
        texts.map(t => "<code>" + escHtml(String(t.table)) + "." +
          escHtml(String(t.field)) + "</code>").join("、") +
        "（只读，不参与类型枚举）</div>";
    }
    const warns = (Array.isArray(j && j.warnings) ? j.warnings : [])
      .map(w => '<div class="tg-src-warn">' + escHtml(String(w)) + "</div>")
      .join("");
    return html + warns + "</div>";
  },

  _tgRenderScanResult(j, field) {
    const el = document.getElementById("tgScanResult");
    if (!el) return;
    const codes = Number((j && j.codes) || 0);
    const cases = Number((j && j.total_cases) || 0);
    el.innerHTML = '<div class="tg-src-ok">扫描完成：字段 <code>' +
      escHtml(String(field || "")) + "</code> · <b>" + codes + "</b> 个码 · <b>" +
      cases + "</b> 起案件。" +
      (codes ? "下一步：② 确认批准。" : "⚠️ 这个字段没有可用取值，换一个候选字段再试。") +
      "</div>";
  },

  async _tgAutoMapCall(ds) {
    const r = await fetch("/api/v1/investigation/type-governance/auto-map", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ datasource_id: ds, limit: 20 }),
    });
    let j = null;
    try { j = await r.json(); } catch (e) { /* 非 JSON */ }
    if (!r.ok) {
      const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
      const hint = r.status === 404
        ? "自动映射接口未注册，通常是 :8000 还没重启；" : "";
      const err = new Error(hint + detail);
      err.status = r.status;
      throw err;
    }
    return j;
  },

  _tgAutoMapText(j) {
    const rule = (j && j.rule) || {};
    const model = (j && j.model) || {};
    const ruleN = Number(rule.proposed || 0);
    const modelN = Number(model.proposed || 0);
    const err = model.status === "error"
      ? "；模型补漏失败：" + String(model.error || "") : "";
    return "自动映射完成：规则命中 " + ruleN + " 个，模型补 " + modelN + " 个" +
      err + "。仍是待审，请在第②步逐行批准。";
  },

  _tgStatusText(status) {
    return ({
      pending: "待审", approved: "已批准", ignored: "已驳回",
      merged: "已合并", unknown: "未识别",
    })[String(status || "")] || String(status || "待审");
  },

  async _tgLoadDatasources() {
    const r = await fetch("/api/v1/investigation/datasources", {
      credentials: "same-origin", headers: { Accept: "application/json" },
    });
    if (!r.ok) {
      FW._tgNote((r.status === 403 || r.status === 404)
        ? "本空间没有开通研判模块（或当前角色看不到数据源）—— 这不等于「没有数据源」。"
        : "读取数据源失败：HTTP " + r.status, true);
      return false;
    }
    const j = await r.json();
    const items = (Array.isArray(j.items) ? j.items : [])
      .filter(it => it && it.id);
    FW.tgState.ds = items;
    FW.tgState.dsLoaded = true;
    const sel = document.getElementById("tgDs");
    if (sel) {
      sel.innerHTML = items.map(it =>
        '<option value="' + escHtml(it.id) + '">' +
        escHtml(it.name || it.db_type || it.id) + "</option>").join("");
    }
    if (!items.some(it => String(it.id) === FW.tgState.dsId)) {
      FW.tgState.dsId = items.length ? String(items[0].id) : "";
    }
    if (sel && FW.tgState.dsId) sel.value = FW.tgState.dsId;
    return items.length > 0;
  },

  async loadTypeGovernanceSection(force) {
    const list = document.getElementById("tgList");
    const note = document.getElementById("tgMsg");
    if (!list || !note) return false;
    const tree = document.getElementById("tgTree");
    if (tree && !tree.dataset.treeBound) {
      tree.dataset.treeBound = "1";
      tree.addEventListener("click", e => {
        const a = e.target.closest("[data-tgpath]");
        if (!a) return;
        e.preventDefault();
        FW._tgNote("类型路径：" + String(a.getAttribute("data-tgpath") || ""), false);
      });
    }
    const impType = document.getElementById("tgImpType");
    if (impType && !impType.dataset.impBound) {
      impType.dataset.impBound = "1";
      impType.addEventListener("change", () => FW._tgImpLoad());
    }
    try {
      if (!FW.tgState.dsLoaded || force) {
        const ok = await FW._tgLoadDatasources();
        if (!ok) { list.innerHTML = ""; return false; }
      }
      const ds = FW.tgState.dsId;
      if (!ds) { FW._tgNote("本空间还没有可用数据源。", true); list.innerHTML = ""; return false; }
      // 第 1 步先给出来源提示；与治理清单并行，检测失败不阻断清单。
      FW._tgDetectSources();
      FW._tgNote("正在读取类型治理…", false);
      const q = "?datasource_id=" + encodeURIComponent(ds) + "&limit=100";
      const r = await fetch("/api/v1/investigation/type-governance" + q, {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      if (!r.ok) {
        let detail = "";
        try { const j = await r.json(); detail = j.detail || j.error || ""; }
        catch (e) { /* 非 JSON */ }
        FW._tgNote("读取类型治理失败：" + (detail || ("HTTP " + r.status)), true);
        list.innerHTML = "";
        return false;
      }
      const j = await r.json();
      FW.tgState.items = Array.isArray(j.items) ? j.items : [];
      FW.tgState.total = Number(j.total || 0);
      const cr = await fetch("/api/v1/investigation/type-governance/coverage?datasource_id=" +
        encodeURIComponent(ds), {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      FW.tgState.cov = cr.ok ? await cr.json() : null;
      const tr = await fetch("/api/v1/investigation/type-taxonomy", {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      if (tr.ok) {
        const tj = await tr.json();
        FW.tgState.taxTree = Array.isArray(tj.tree) ? tj.tree : [];
      } else {
        FW.tgState.taxTree = [];
      }
      const gr = await fetch("/api/v1/investigation/type-groups?datasource_id=" +
        encodeURIComponent(ds), {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      FW.tgState.group = gr.ok ? await gr.json() : null;
      FW._tgNote("", false);
      FW.paintTypeGovernance();
      return true;
    } catch (e) {
      FW._tgNote("读取类型治理失败：" + ((e && e.message) || e) +
        " —— 这不等于「没有数据」。", true);
      list.innerHTML = "";
      return false;
    }
  },

  _tgTaxFlat() {
    const out = [];
    const walk = (nodes, parent) => {
      (Array.isArray(nodes) ? nodes : []).forEach(node => {
        const path = String(node.path_label || node.name || "");
        out.push({ id: String(node.node_id || ""), path,
                   name: String(node.name || ""), parent,
                   level: Number(node.level || 0),
                   linkable: node.linkable === true,
                   behavior_key: String(node.behavior_key || "") });
        walk(node.children, String(node.name || ""));
      });
    };
    walk(FW.tgState.taxTree, "");
    return out;
  },

  _tgImpNote(text, err) {
    const el = document.getElementById("tgImpMsg");
    if (!el) return;
    el.textContent = text || "";
    el.className = "palette-note" + (err ? " err" : "");
  },

  _tgImpSuggestNote(text, err) {
    const el = document.getElementById("tgImpSuggestMsg");
    if (!el) return;
    el.textContent = text || "";
    el.className = "palette-note" + (err ? " err" : "");
  },

  _tgImpApplyL2(items) {
    const sel = document.getElementById("tgImpType");
    if (!sel) return;
    FW.tgState.impL2 = Array.isArray(items) ? items : [];
    const current = String(sel.value || "generic");
    sel.innerHTML = '<option value="generic">通用（兜底）</option>' +
      FW.tgState.impL2.map(it => {
        const name = String((it && it.name) || "").trim();
        return '<option value="' + escHtml(name) + '">' + escHtml(name) +
          "</option>";
      }).join("");
    if (Array.prototype.some.call(sel.options, o => o.value === current)) {
      sel.value = current;
    }
  },

  _tgImpL3For(l2) {
    const hit = (FW.tgState.impL2 || []).find(
      it => String(it.name || "") === String(l2 || ""));
    return hit ? (hit.l3 || []).map(String) : [];
  },

  _tgImpDefaultKeys(genericBlock, l2) {
    const hit = (FW.tgState.impL2 || []).find(
      it => String(it.name || "") === String(l2 || ""));
    const source = (hit && hit.keys && Object.keys(hit.keys).length)
      ? hit.keys : ((genericBlock && genericBlock.keys) || {});
    const keys = JSON.parse(JSON.stringify(source));
    const l3 = FW._tgImpL3For(l2);
    if (l3.length) {
      keys.case_l3 = { label: "案由", values: l3 };
    }
    return keys;
  },

  _tgImpChip(values) {
    return (values || []).map(value =>
      '<span class="imp-chip" data-val="' + escHtml(value) + '">' +
        escHtml(value) +
        '<button type="button" data-imp-del-val="1" title="删除">×</button>' +
      "</span>").join("");
  },

  _tgImpKeyOrder: ["case_l3", "channel", "tool", "pressure", "escape",
                   "target", "rhythm"],

  _tgImpRenderEditor(keys) {
    const box = document.getElementById("tgImpEditor");
    if (!box) return;
    const order = FW._tgImpKeyOrder;
    const entries = Object.keys(keys || {}).sort((a, b) => {
      const ia = order.indexOf(a), ib = order.indexOf(b);
      if (ia < 0 && ib < 0) return a.localeCompare(b);
      if (ia < 0) return 1;
      if (ib < 0) return -1;
      return ia - ib;
    });
    if (!entries.length) {
      box.innerHTML = '<div class="empty">还没有 key；先点下方「新增 key」。</div>';
      return;
    }
    box.innerHTML = entries.map((key, index) => {
      const block = keys[key] || {};
      const label = String(block.label || key);
      return '<div class="imp-key" data-imp-key="' + escHtml(key) +
        '" data-imp-label="' + escHtml(label) + '">' +
        '<div class="imp-key-hd">' +
          '<b class="imp-key-name">' + escHtml(key) + "</b>" +
          '<span class="imp-label-pill imp-pill-' + (index % 6) + '">' +
            escHtml(label) + "</span>" +
          '<button type="button" class="plan-act" data-imp-del-key="1">删除 key</button>' +
        "</div>" +
        '<div class="imp-values">' + FW._tgImpChip(block.values || []) + "</div>" +
        '<div class="imp-add-row">' +
          '<input class="plan-input" data-imp-add ' +
            'placeholder="输入枚举值，回车或点添加">' +
          '<button type="button" class="plan-act" data-imp-add-btn="1">+ 添加</button>' +
        "</div>" +
      "</div>";
    }).join("");
  },

  _tgImpAddValue(row, value) {
    const text = String(value || "").trim();
    if (!row) return;
    if (!text) {
      FW._tgImpNote("先输入枚举值，再点「+ 添加」。", true);
      return;
    }
    const values = row.querySelector(".imp-values");
    if (!values) return;
    if (Array.prototype.some.call(
            values.querySelectorAll(".imp-chip"),
            c => String(c.getAttribute("data-val")) === text)) {
      return;
    }
    // 🔴 输入框在 `.imp-add-row`，不在 `.imp-values` 里；原来查不到 `[data-imp-add]`
    //    就静默不插入 ⇒ 手动添加/采纳建议都没反应。
    values.insertAdjacentHTML("beforeend", FW._tgImpChip([text]));
    FW._tgImpNote("已添加枚举值「" + text + "」；记得点「保存并发布」。", false);
  },

  _tgImpCollect() {
    const box = document.getElementById("tgImpEditor");
    if (!box) return {};
    const keys = {};
    Array.prototype.forEach.call(box.querySelectorAll(".imp-key"), row => {
      const key = String(row.getAttribute("data-imp-key") || "").trim();
      if (!key) return;
      const label = String(row.getAttribute("data-imp-label") || key).trim() || key;
      const values = Array.prototype.map.call(
        row.querySelectorAll(".imp-chip"),
        chip => String(chip.getAttribute("data-val") || "").trim()
      ).filter(Boolean);
      // 🔴 空 key 也要收进来：否则「新增 key 但还没加值」会在保存时
      //    被静默丢掉，用户看到的就是「新增根本没生效」。
      keys[key] = { label: label, values: values };
    });
    return keys;
  },

  async _tgImpLoad() {
    const sel = document.getElementById("tgImpType");
    const editor = document.getElementById("tgImpEditor");
    if (!sel || !editor) return;
    FW._tgImpNote("正在读取隐性 Schema…", false);
    try {
      const r = await fetch("/api/v1/investigation/implicit-schemas", {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      let j = null;
      try { j = await r.json(); } catch (e) { /* 非 JSON */ }
      if (!r.ok) {
        FW._tgImpNote("读取失败：" + ((j && (j.detail || j.error)) ||
          ("HTTP " + r.status)), true);
        return;
      }
      FW.tgState.imp = j;
      FW._tgImpApplyL2(j.common_l2 || []);
      const key = String(sel.value || "generic");
      const block = (key !== "generic" && j.l2 && j.l2[key]) || null;
      const keys = block ? block.keys : FW._tgImpDefaultKeys(j.generic, key);
      FW._tgImpRenderEditor(keys);
      const suggestBox = document.getElementById("tgImpSuggestions");
      if (suggestBox) suggestBox.innerHTML = "";
      const saveBtn = document.querySelector('[data-tgact="imp-save"]');
      if (saveBtn) {
        saveBtn.disabled = key === "generic";
        // 「没有独立 schema」时按钮说“创建”，⛔ 让人以为还要另找一个新增入口。
        saveBtn.textContent = key === "generic"
          ? "保存并发布" : (block ? "保存并发布" : "创建并发布");
        saveBtn.title = key === "generic"
          ? "通用兜底只读；请选具体 L2 维护" : "";
      }
      if (key === "generic") {
        FW._tgImpNote("通用兜底只读 · 版本 " +
          String((j.generic && j.generic.version) || "") +
          "；要新增/修改枚举，请在上方选具体 L2。", false);
      } else {
        FW._tgImpNote(block
          ? key + " · 版本 " + String(block.version || "")
          : key + " · 还没有独立 schema。下面是按 taxonomy 预填的默认枚举；" +
            "改完点「创建并发布」就会生成该 L2 的独立 schema。" +
            "⚠️ 运行时还要有已批准的类型治理把案件映射到该 L2，否则仍回落通用。",
          false);
      }
      FW._tgImpLoadStats();
    } catch (e) {
      FW._tgImpNote("读取失败：" + ((e && e.message) || e), true);
    }
  },

  async _tgImpLoadStats() {
    const sel = document.getElementById("tgImpType");
    const el = document.getElementById("tgImpStats");
    if (!sel || !el) return;
    const l2 = String(sel.value || "generic");
    const schemaId = l2 === "generic" ? "public-security/generic"
      : ("public-security/l2:" + l2);
    try {
      const r = await fetch("/api/v1/investigation/implicit-schemas/stats", {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      if (!r.ok) return;
      const j = await r.json();
      const imp = (j && j.implicit) || {};
      const stats = ((imp.stats || {})[schemaId]) || null;
      if (!stats) {
        const generic = (l2 !== "generic")
          ? ((imp.stats || {})["public-security/generic"] || null) : null;
        if (generic) {
          // 当前 L2 最近一次没抽到；通用统计只作参考，⛔ 不冒充本 L2 的建议依据。
          let ref = '<div class="imp-stat-hd">当前 L2 最近一次没有统计；' +
            "下面是通用兜底统计（仅参考，不用于本 L2 建议）</div>";
          Object.keys(generic).forEach(key => {
            const counts = generic[key] || {};
            const parts = Object.keys(counts)
              .sort((a, b) => Number(counts[b] || 0) - Number(counts[a] || 0))
              .map(v => escHtml(v) + "=" + Number(counts[v] || 0));
            ref += '<div class="imp-stat-row"><b>' + escHtml(key) + "</b>" +
              '<span class="imp-stat-values">' + parts.join(" · ") +
              "</span></div>";
          });
          el.innerHTML = ref;
          return;
        }
        el.textContent = "最近一次挖掘没有这个类型的隐性统计。" +
          "需要：隐性特征已开启 + 案件已映射到该 L2 + 已保存该 L2 的 schema，" +
          "然后重新挖掘一次。";
        return;
      }
      const samples = ((imp.other_samples || {})[schemaId]) || {};
      let html = '<div class="imp-stat-hd">最近统计 · ' +
        escHtml(String((j && j.snapshot_at) || "")) + "</div>";
      Object.keys(stats).forEach(key => {
        const counts = stats[key] || {};
        // 🆕 统计里的值直接可采纳：点一下加到当前 L2 对应 key 的编辑区，
        //    不用先让模型再生成一遍。换 schema 先在上方切 L2。
        const parts = Object.keys(counts)
          .sort((a, b) => Number(counts[b] || 0) - Number(counts[a] || 0))
          .map(v => '<button type="button" class="imp-stat-val" ' +
            'data-imp-stat-add="' + escHtml(v) + '" data-imp-stat-key="' +
            escHtml(key) + '" title="加入编辑区">' + escHtml(v) + "=" +
            Number(counts[v] || 0) + "</button>");
        html += '<div class="imp-stat-row"><b>' + escHtml(key) + "</b>" +
          '<span class="imp-stat-values">' + parts.join(" ") + "</span>" +
          '<button type="button" class="plan-act" data-imp-stat-suggest="' +
            escHtml(key) + '">建议新值</button>';
        const list = samples[key] || [];
        if (list.length) {
          html += '<details class="imp-stat-samples"><summary>其他样例 ' +
            list.length + " 条</summary><ul>" +
            list.map(s => "<li>" + escHtml(s) + "</li>").join("") +
            "</ul></details>";
        }
        html += "</div>";
      });
      el.innerHTML = html;
    } catch (e) { /* 统计失败不影响编辑 */ }
  },

  _tgImpExport() {
    const sel = document.getElementById("tgImpType");
    if (!sel) return;
    const l2 = String(sel.value || "generic");
    const keys = FW._tgImpCollect();
    if (!Object.keys(keys).length) {
      FW._tgImpNote("当前没有可导出的枚举。", true);
      return;
    }
    const block = l2 !== "generic" && FW.tgState.imp
      && FW.tgState.imp.l2 ? FW.tgState.imp.l2[l2] : null;
    const label = sel.options[sel.selectedIndex]
      ? String(sel.options[sel.selectedIndex].textContent || l2) : l2;
    const payload = { l2: l2, label: label,
                      version: String((block && block.version) || ""),
                      keys: keys };
    const blob = new Blob([JSON.stringify(payload, null, 2)],
                          { type: "application/json;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "implicit-schema-" +
      l2.replace(/[^\w一-龥-]+/g, "_") + ".json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    FW._tgImpNote("已导出当前编辑区的 JSON（未保存的修改也会导出）。", false);
  },

  _tgImpImport() {
    const inp = document.createElement("input");
    inp.type = "file";
    inp.accept = ".json,application/json";
    inp.style.display = "none";
    document.body.appendChild(inp);
    inp.onchange = async function () {
      const file = inp.files && inp.files[0];
      if (!file) { inp.remove(); return; }
      try {
        const obj = JSON.parse(await file.text());
        const raw = (obj && obj.keys) || obj;
        if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
          FW._tgImpNote("导入失败：JSON 需要是 {keys:{...}} 或 key→值数组。", true);
          return;
        }
        const keys = {};
        Object.keys(raw).forEach(key => {
          const block = raw[key];
          if (Array.isArray(block)) {
            keys[key] = { label: key, values: block.map(String) };
          } else if (block && typeof block === "object"
                     && Array.isArray(block.values)) {
            keys[key] = { label: String(block.label || key),
                          values: block.values.map(String) };
          }
        });
        if (!Object.keys(keys).length) {
          FW._tgImpNote("导入失败：没有识别到任何 key。", true);
          return;
        }
        FW._tgImpRenderEditor(keys);
        FW._tgImpNote("已导入到编辑区；点击「保存并发布」后生效。", false);
      } catch (e) {
        FW._tgImpNote("导入失败：" + ((e && e.message) || e), true);
      } finally {
        inp.remove();
      }
    };
    inp.click();
  },

  async _tgImpSuggest() {
    const sel = document.getElementById("tgImpType");
    const keyEl = document.getElementById("tgImpKey");
    const el = document.getElementById("tgImpStats");
    if (!sel || !keyEl) return;
    const key = String(keyEl.value || "").trim();
    if (!key) {
      FW._tgImpSuggestNote("先填要建议的 key（必须是当前 L2 编辑区里的 key）。", true);
      return;
    }
    const keys = FW._tgImpCollect();
    if (!keys[key]) {
      FW._tgImpSuggestNote("当前编辑区没有 key「" + key +
        "」；先新增这个 key，或在下面选已有的 key。", true);
      return;
    }
    const values = (keys[key].values || []).map(String);
    const rows = Array.prototype.slice.call(
      document.querySelectorAll("#tgImpEditor .imp-key"));
    const row = rows.find(r => String(r.getAttribute("data-imp-key")) === key);
    const label = row ? String(row.getAttribute("data-imp-label") || key) : key;
    const suggestBtn = document.querySelector('[data-tgact="imp-suggest"]');
    if (suggestBtn) suggestBtn.disabled = true;
    FW._tgImpSuggestNote("正在读「其他」样例并生成建议…（最多几十秒）", false);
    try {
      const r = await fetch("/api/v1/investigation/implicit-schemas/suggest", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ l2: String(sel.value || "generic"),
                               key: key, label: label, values: values,
                               pack_id: "public-security" }),
      });
      let j = null;
      try { j = await r.json(); } catch (e) { /* 非 JSON */ }
      if (!r.ok) {
        const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
        FW._tgImpSuggestNote("建议失败：" + detail, true);
        FW._tgImpNote("建议失败：" + detail, true);
        return;
      }
      const vals = (j && j.values) || [];
      const emptyReason = (j && j.reason) ||
        "没有给出可直接使用的短枚举值；可手动在编辑区添加。";
      const buttons = vals.map(value =>
        '<button type="button" class="plan-act" data-imp-suggest-val="' +
        escHtml(value) + '" data-imp-suggest-key="' + escHtml(key) +
        '">+ ' + escHtml(value) + "</button>").join("");
      const box = document.getElementById("tgImpSuggestions") || el;
      if (box) {
        box.innerHTML = "模型建议的新值（点一下加入上面的 key，再保存）：" +
          (vals.length ? '<div class="imp-suggest-list">' + buttons + "</div>"
            : escHtml(emptyReason));
        if (box.scrollIntoView) box.scrollIntoView({ block: "nearest" });
      }
      // 🆕 从 ② 统计点「建议新值」时，结果就地显示在统计下方，
      //    ⛔ 只写到 ④ 让用户以为按钮没反应。
      if (el && el.id === "tgImpStats") {
        const old = document.getElementById("tgImpStatsSuggest");
        if (old) old.remove();
        el.insertAdjacentHTML("beforeend",
          '<div class="imp-stat-suggest" id="tgImpStatsSuggest">' +
          (vals.length
            ? "候选新值（点一下加入当前 key）：" + buttons
            : escHtml(emptyReason)) +
          "</div>");
      }
      FW._tgImpSuggestNote(vals.length
        ? "已生成 " + vals.length + " 个候选；点一下加入编辑区，再保存。"
        : escHtml(emptyReason), !vals.length);
      FW._tgImpNote("建议已生成；点选后才会加入编辑区。", false);
    } catch (e) {
      FW._tgImpSuggestNote("建议失败：" + ((e && e.message) || e), true);
      FW._tgImpNote("建议失败：" + ((e && e.message) || e), true);
    } finally {
      if (suggestBtn) suggestBtn.disabled = false;
    }
  },

  async _tgImpSave() {
    const sel = document.getElementById("tgImpType");
    if (!sel) return;
    const keys = FW._tgImpCollect();
    if (!Object.keys(keys).length) {
      FW._tgImpNote("至少保留一个 key，且每个 key 至少一个枚举值。", true);
      return;
    }
    const emptyKeys = Object.keys(keys).filter(k => !keys[k].values.length);
    if (emptyKeys.length) {
      FW._tgImpNote("这些 key 还没有枚举值：" + emptyKeys.join("、") +
        "。先在对应的「+ 添加」里加值，或删除该 key 再保存。", true);
      return;
    }
    const label = sel.options[sel.selectedIndex]
      ? String(sel.options[sel.selectedIndex].textContent || "").trim()
      : String(sel.value || "");
    FW._tgImpNote("正在保存…", false);
    try {
      const l2 = String(sel.value || "generic");
      if (l2 === "generic") {
        FW._tgImpNote("通用 schema 不在页面直接改；请选具体 L2 维护。", true);
        return;
      }
      const r = await fetch("/api/v1/investigation/implicit-schemas/l2/" +
        encodeURIComponent(l2), {
        method: "PUT", credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ label: label, keys: keys }),
      });
      let j = null;
      try { j = await r.json(); } catch (e) { /* 非 JSON */ }
      if (!r.ok) {
        FW._tgImpNote("保存失败：" + ((j && (j.detail || j.error)) ||
          ("HTTP " + r.status)), true);
        return;
      }
      FW._tgImpNote("已保存并发布 · 版本 " +
        String((j && j.schema && j.schema.version) || "") +
        "；下次挖掘生效，历史快照不重写。", false);
      await FW._tgImpLoad();
    } catch (e) {
      FW._tgImpNote("保存失败：" + ((e && e.message) || e), true);
    }
  },

  _tgTreeHTML(nodes) {
    const list = Array.isArray(nodes) ? nodes : [];
    if (!list.length) return "";
    return "<ul>" + list.map(node => {
      const name = escHtml(node.name || "");
      const path = escHtml(node.path_label || node.name || "");
      const link = '<a href="#" data-tgpath="' + path + '">' + name + "</a>" +
        (node.linkable === false
          ? '<span class="tg-tree-off" title="默认不进串并">不串并</span>' : "");
      const kids = Array.isArray(node.children) ? node.children : [];
      return "<li>" + (kids.length
        ? "<details><summary>" + link + "</summary>" +
          FW._tgTreeHTML(kids) + "</details>"
        : link) + "</li>";
    }).join("") + "</ul>";
  },

  _tgItemHTML(row) {
    const raw = String(row.raw_code == null ? "" : row.raw_code);
    const status = String(row.status || "pending");
    const label = String(row.canonical_label || "");
    const hint = String(row.group_hint || "");
    const conf = row.confidence == null ? null : Number(row.confidence);
    const confText = conf != null && Number.isFinite(conf)
      ? Math.round(conf * 100) + "%" : "—";
    const mapped = !!String(row.taxonomy_id || "").trim();
    // 规范名/组名预填规则/模型结果，允许人工改；taxonomy_id 保留在行上，
    // 改标签不会丢主数据路径（后端只在 label 为空时用节点名兜底）。
    return '<div class="tg-item" data-raw="' + escHtml(raw) +
        '" data-tax-id="' + escHtml(row.taxonomy_id || "") + '">' +
      '<div class="tg-item-hd"><b>' + escHtml(raw) + "</b>" +
        '<span class="tg-name">' + escHtml(row.raw_name || "—") + "</span>" +
        '<span class="plan-badge tg-badge ' + escHtml(status) + '">' +
          escHtml(FW._tgStatusText(status)) + "</span>" +
        '<span class="tg-count">' + Number(row.case_count || 0) + " 案</span></div>" +
      '<div class="tg-fields">' +
        '<label class="plan-field"><span>规范类型名（可改）</span>' +
          '<input class="plan-input" data-tgf="label" maxlength="64" value="' +
          escHtml(label) + '" title="' + escHtml(row.taxonomy_path || "") + '"></label>' +
        '<label class="plan-field"><span>大类组名（可改）</span>' +
          '<input class="plan-input" data-tgf="hint" maxlength="64" value="' +
          escHtml(hint) + '"></label>' +
      "</div>" +
      '<div class="tg-item-conf" title="' + escHtml(row.reason || "") + '">' +
        '<b>' + escHtml(confText) + "</b>" +
        '<span class="tg-conf-map' + (mapped ? "" : " off") + '">' +
          (mapped ? "已映射" : "未映射") + "</span></div>" +
      '<div class="tg-acts">' +
        '<button type="button" class="plan-act primary" data-tgact="approve">批准</button>' +
        '<button type="button" class="plan-act" data-tgact="ignore">驳回</button>' +
      "</div></div>";
  },

  paintTypeGovernance() {
    const list = document.getElementById("tgList");
    const covEl = document.getElementById("tgCov");
    if (!list) return;
    const flat = FW._tgTaxFlat();
    FW.tgState.taxByPath = {};
    flat.forEach(n => { if (n.path) FW.tgState.taxByPath[n.path] = n; });
    const dl = document.getElementById("tgTaxList");
    if (dl) {
      dl.innerHTML = flat.map(n =>
        '<option value="' + escHtml(n.path) + '" label="' +
        escHtml(n.name) + '"></option>').join("");
    }
    const tree = document.getElementById("tgTree");
    if (tree) tree.innerHTML = FW._tgTreeHTML(FW.tgState.taxTree);
    const items = FW.tgState.items || [];
    if (!items.length) {
      list.innerHTML = "";
      FW._tgNote(FW.tgState.total
        ? "当前筛选下没有案由码。"
        : "这个数据源还没有扫描过案由码。点「扫描案由码」开始。", false);
    } else {
      // 🆕 固定表头：列表自身滚动，表头 sticky 贴顶，⛔ 跟着行一起滚走。
      const head = '<div class="tg-head" aria-hidden="true">' +
        "<span>原始码 / 原始名称 / 状态 / 案数</span>" +
        "<span>规范类型名 / 大类组名</span>" +
        "<span>置信度 / 映射</span>" +
        "<span>操作</span></div>";
      list.innerHTML = head + items.map(row => FW._tgItemHTML(row)).join("");
    }
    if (covEl) {
      const c = FW.tgState.cov;
      if (!c || !Number(c.total_codes)) {
        covEl.textContent = "覆盖率：还没有扫描结果（⛔ 不等于 0%）。";
      } else {
        const pct = Math.round(Number(c.case_coverage || 0) * 1000) / 10;
        const taxPct = Math.round(Number(c.taxonomy_coverage || 0) * 1000) / 10;
        const ru = c.rollup || null;
        const lv = (ru && ru.level_cases) || c.levels || {};
        // 🔴 祖先和叶子案件数相同；按 (案件数↓, 层级↓) 取，⛔ 把根节点
        //    「刑事类警情」当成最大类——它对用户没有信息量。
        const buckets = (ru && Array.isArray(ru.buckets) ? ru.buckets : [])
          .slice().sort((a, b) =>
            (Number(b.cases || 0) - Number(a.cases || 0)) ||
            (Number(b.level || 0) - Number(a.level || 0)));
        const top = buckets[0] || null;
        const totalCases = Number(c.total_cases || 0);
        const approvedCases = Number(c.approved_cases || 0);
        const uncovered = Math.max(0, totalCases - approvedCases);
        covEl.textContent =
          "案件覆盖：已批准 " + Number(c.approved_codes || 0) + " / " +
          Number(c.total_codes || 0) + " 个码，覆盖 " + approvedCases + " / " +
          totalCases + " 起案件（" + pct + "%；按案件数加权）。\n" +
          "未覆盖：" + uncovered + " 起案件属于未批准的类型码" +
          "（开语义类型组建议 ≥80%）。\n" +
          "类型映射：" + Number((ru && ru.mapped_cases) || 0) + " / " +
          totalCases + " 起（" + taxPct + "%）；类型未映射 " +
          Number((ru && ru.unmapped_cases) || 0) + " 起。\n" +
          "类型 roll-up：L1 " + Number(lv[1] || 0) +
          " 起 · L2 " + Number(lv[2] || 0) + " · L3 " + Number(lv[3] || 0) +
          " · L4 " + Number(lv[4] || 0) +
          "（同一批案件按祖先层级累计，不是四批）" +
          (top ? "；最大类「" + String(top.path || "") + "」" +
            Number(top.cases || 0) + " 起" : "") + "。";
      }
    }
    const gEl = document.getElementById("tgGroup");
    if (gEl) {
      const g = FW.tgState.group;
      if (!g) {
        gEl.textContent = "类型组：状态读取失败（⛔ 不等于「没有快照」）。";
      } else if (!g.snapshot) {
        gEl.textContent = "类型组：还没有重建过 —— 研判仍按原始码精确匹配。";
      } else if (g.stale) {
        gEl.textContent = "类型组：快照已过期（治理表变过）—— 研判自动退回精确匹配，" +
          "点「重建类型组」后再用。";
      } else if (g.gate_ok === false) {
        const pct = Math.round(Number(g.case_coverage || 0) * 1000) / 10;
        gEl.textContent = "类型组：案件覆盖率 " + pct + "% < " +
          Math.round(Number(g.min_coverage || 0.8) * 100) +
          "% —— 当前仍按原始码精确匹配；继续治理/审批后再重建。";
      } else {
        const s = g.snapshot;
        const n = Array.isArray(s.groups) ? s.groups.length : 0;
        const gp = Number(s.grey_pairs || 0);
        const ga = Number(s.grey_adjudicated || 0);
        gEl.textContent = "类型组：" + String(s.mode || "exact") + " · " +
          n + " 组 · 阈值 " + Number(s.high || 0) + " / " + Number(s.low || 0) +
          (gp ? " · 灰区 " + gp + " 对" +
            (ga ? "（模型裁决 " + ga + "）" : "按不同") : "") +
          (s.degraded ? " · 降级：" + String(s.degraded) : "");
      }
    }
    FW._tgSetStep(FW.tgState.step);
  },

  async _tgAction(act, el) {
    if (act === "refresh") {
      FW.loadTypeGovernanceSection(true);
      return;
    }
    if (act === "detect") { FW._tgDetectSources(); return; }
    if (act === "imp-load") { FW._tgImpLoad(); return; }
    if (act === "imp-save") { FW._tgImpSave(); return; }
    if (act === "imp-suggest") { FW._tgImpSuggest(); return; }
    if (act === "imp-export") { FW._tgImpExport(); return; }
    if (act === "imp-import") { FW._tgImpImport(); return; }
    if (act === "imp-add-key") {
      const inp = document.getElementById("tgImpNewKey");
      const key = String((inp && inp.value) || "").trim();
      if (!/^[a-zA-Z][a-zA-Z0-9_]*$/.test(key)) {
        FW._tgImpNote("key 要用英文标识符（如 script / channel）。", true);
        return;
      }
      const keys = FW._tgImpCollect();
      if (keys[key]) { FW._tgImpNote("这个 key 已存在。", true); return; }
      keys[key] = { label: key, values: [] };
      FW._tgImpRenderEditor(keys);
      if (inp) inp.value = "";
      FW._tgImpNote("已新增 key「" + key + "」；先加至少一个枚举值再保存。", false);
      return;
    }
    if (FW.tgState.busy) return;
    const ds = FW.tgState.dsId;
    if (!ds) { FW._tgNote("先选一个案件数据源。", true); return; }
    if (act === "override" || act === "clearOverride") {
      const caseId = String((document.getElementById("tgCaseId") || {}).value || "").trim();
      const path = String((document.getElementById("tgOverridePath") || {}).value || "").trim();
      if (!caseId) { FW._tgNote("先填要纠正的 case_id。", true); return; }
      const url = "/api/v1/investigation/type-overrides/" + encodeURIComponent(caseId)
        + (act === "clearOverride" ? "?datasource_id=" + encodeURIComponent(ds) : "");
      let body = null;
      if (act === "override") {
        const node = FW.tgState.taxByPath[path];
        if (!node) { FW._tgNote("先选一个类型树节点（路径不对应任何节点）。", true); return; }
        body = JSON.stringify({
          datasource_id: ds, taxonomy_id: node.id, taxonomy_path: path,
          taxonomy_level: node.level, behavior_key: node.behavior_key,
          canonical_label: node.name, linkable: node.linkable,
        });
      }
      FW.tgState.busy = true;
      try {
        const r = await fetch(url, {
          method: act === "clearOverride" ? "DELETE" : "PUT",
          credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body,
        });
        let j = null;
        try { j = await r.json(); } catch (e) { /* 非 JSON */ }
        if (!r.ok) {
          const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
          FW._tgNote((r.status === 403 ? "只有管理员能纠正单案类型：" : "纠正失败：") + detail, true);
          return;
        }
        FW._tgNote(act === "clearOverride"
          ? "已撤销案件 " + caseId + " 的单案覆盖，恢复按码映射。"
          : "已纠正案件 " + caseId + " 的类型；下次研判优先读它。", false);
      } catch (e) {
        FW._tgNote("纠正失败：" + ((e && e.message) || e), true);
      } finally {
        FW.tgState.busy = false;
      }
      return;
    }
    if (act === "export") {
      const a = document.createElement("a");
      a.href = "/api/v1/investigation/type-governance/export?datasource_id=" +
        encodeURIComponent(ds);
      a.download = "case-type-governance.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      return;
    }
    if (act === "import") {
      const inp = document.createElement("input");
      inp.type = "file";
      inp.accept = ".csv,text/csv";
      inp.style.display = "none";
      document.body.appendChild(inp);
      inp.onchange = async function () {
        const f = inp.files && inp.files[0];
        if (!f) return;
        FW.tgState.busy = true;
        FW._tgNote("正在导入 " + f.name + "…", false);
        try {
          const text = await f.text();
          const r = await fetch("/api/v1/investigation/type-governance/import", {
            method: "POST", credentials: "same-origin",
            headers: { "Content-Type": "application/json", Accept: "application/json" },
            body: JSON.stringify({ datasource_id: ds, csv_text: text }),
          });
          let j = null;
          try { j = await r.json(); } catch (e) { /* 非 JSON */ }
          if (!r.ok) {
            const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
            FW._tgNote((r.status === 403 ? "只有管理员能导入：" : "导入失败：") + detail, true);
            return;
          }
          const reread = await FW.loadTypeGovernanceSection(true);
          if (reread) {
            const errs = (j && Array.isArray(j.errors) ? j.errors : []);
            FW._tgNote("导入完成：更新 " + Number((j && j.updated) || 0) +
              " 行，跳过 " + Number((j && j.skipped) || 0) + " 行。" +
              (errs.length ? " 首条错误：" + errs[0] : ""), errs.length > 0);
          }
        } catch (e) {
          FW._tgNote("导入失败：" + ((e && e.message) || e), true);
        } finally {
          FW.tgState.busy = false;
        }
      };
      inp.click();
      return;
    }
    if (act === "bulk") {
      const minEl = document.getElementById("tgBulkMin");
      let pct = Number(minEl && minEl.value);
      if (!Number.isFinite(pct)) pct = 85;
      pct = Math.max(0, Math.min(100, Math.round(pct)));
      const minConf = pct / 100;
      FW.tgState.busy = true;
      FW._tgNote("正在批量批准置信度 ≥" + pct + "% 的待审提议…", false);
      try {
        const r = await fetch("/api/v1/investigation/type-governance/bulk-approve", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ datasource_id: ds, min_confidence: minConf,
                                 limit: 200 }),
        });
        let j = null;
        try { j = await r.json(); } catch (e) { /* 非 JSON */ }
        if (!r.ok) {
          const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
          FW._tgNote((r.status === 403 ? "只有管理员能批量批准：" : "批量批准失败：") + detail, true);
          return;
        }
        const approved = Number((j && j.approved) || 0);
        const reread = await FW.loadTypeGovernanceSection(true);
        if (!reread) return;
        if (approved > 0) {
          FW._tgNote("已批量批准 " + approved + " 个（≥" + pct + "%）提议。", false);
          return;
        }
        // 🔴 0 个不是失败：必须说清是「阈值没到」还是「根本没有带置信度的待审」。
        const max = j && j.max_confidence;
        const labeled = Number((j && j.labeled_pending) || 0);
        let msg = "没有 ≥" + pct + "% 的待审提议";
        if (max == null) {
          msg += "；当前没有带置信度的待审提议" +
            "（确认自动映射已跑完；已批准的不在批量范围）";
        } else {
          msg += "；待审已填 " + labeled + " 个，最高 " +
            Math.round(Number(max) * 100) + "%" +
            "（批量只统计待审，已批准的不再重复）";
        }
        FW._tgNote(msg + "。可调低最低置信度，或逐行批准。", false);
      } catch (e) {
        FW._tgNote("批量批准失败：" + ((e && e.message) || e), true);
      } finally {
        FW.tgState.busy = false;
      }
      return;
    }
    if (act === "rebuild") {
      FW.tgState.busy = true;
      FW._tgNote("正在重建类型组（有 hint 的按 hint，没 hint 的做 embedding）…", false);
      try {
        const r = await fetch("/api/v1/investigation/type-governance/rebuild", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ datasource_id: ds }),
        });
        let j = null;
        try { j = await r.json(); } catch (e) { /* 非 JSON */ }
        if (!r.ok) {
          const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
          FW._tgNote((r.status === 403 ? "只有管理员能重建：" : "重建失败：") + detail, true);
          return;
        }
        const reread = await FW.loadTypeGovernanceSection(true);
        if (reread) {
          const s = (j && j.snapshot) || {};
          FW._tgNote("类型组已重建：" + String(s.mode || "exact") + " · " +
            Number(Number(s.mapped_codes) || 0) + " 个码。" +
            (s.degraded ? " 降级：" + String(s.degraded) : ""), false);
        }
      } catch (e) {
        FW._tgNote("重建失败：" + ((e && e.message) || e), true);
      } finally {
        FW.tgState.busy = false;
      }
      return;
    }
    if (act === "automap") {
      FW.tgState.busy = true;
      FW._tgNote("正在自动映射（规则优先，模型补未命中）…", false);
      try {
        const j = await FW._tgAutoMapCall(ds);
        const reread = await FW.loadTypeGovernanceSection(true);
        if (reread) {
          FW._tgSetStep("approve");
          FW._tgNote(FW._tgAutoMapText(j), false);
        }
      } catch (e) {
        FW._tgNote("自动映射失败：" + ((e && e.message) || e), true);
      } finally {
        FW.tgState.busy = false;
      }
      return;
    }
    if (act === "reset") {
      if (!window.confirm("将把所有类型码恢复为待审（已批准的也会变回待审，覆盖率会暂时下降），继续？")) {
        return;
      }
      FW.tgState.busy = true;
      FW._tgNote("正在恢复为待审…", false);
      try {
        const r = await fetch("/api/v1/investigation/type-governance/reset", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ datasource_id: ds }),
        });
        let j = null;
        try { j = await r.json(); } catch (e) { /* 非 JSON */ }
        if (!r.ok) {
          const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
          FW._tgNote((r.status === 403 ? "只有管理员能恢复：" : "恢复失败：") + detail, true);
          return;
        }
        const reread = await FW.loadTypeGovernanceSection(true);
        if (reread) {
          FW._tgSetStep("approve");
          FW._tgNote("已恢复 " + Number((j && j.reset) || 0) +
            " 个类型码为待审；现在可以重新批量批准。", false);
        }
      } catch (e) {
        FW._tgNote("恢复失败：" + ((e && e.message) || e), true);
      } finally {
        FW.tgState.busy = false;
      }
      return;
    }
    if (act === "scan") {
      // 🔴 扫描前必须有用户选中的来源字段：检测结果只是提示，⛔ 自动猜。
      const picked = document.querySelector('input[name="tgSourceField"]:checked');
      const sourceField = picked ? String(picked.value || "").trim() : "";
      if (!sourceField) {
        FW._tgNote("先在 ① 原始类型里检测，并选择一个要扫描的字段。", true);
        FW._tgSetStep("scan");
        return;
      }
      FW.tgState.busy = true;
      FW._tgNote("正在扫描客户案由码…", false);
      try {
        const r = await fetch("/api/v1/investigation/type-governance/scan", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ datasource_id: ds, samples: 3,
                                 source_field: sourceField }),
        });
        let j = null;
        try { j = await r.json(); } catch (e) { /* 非 JSON */ }
        if (!r.ok) {
          const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
          FW._tgNote((r.status === 403 ? "只有管理员能执行：" : "操作失败：") + detail, true);
          return;
        }
        // 扫描后固定走自动映射：规则优先，模型补未命中；⛔ 让用户二选一。
        FW._tgNote("扫描完成，正在自动映射（规则优先，模型补未命中）…", false);
        let auto = null, autoErr = "";
        try { auto = await FW._tgAutoMapCall(ds); }
        catch (e) { autoErr = String((e && e.message) || e); }
        const reread = await FW.loadTypeGovernanceSection(true);
        if (reread) {
          FW._tgRenderScanResult(j, sourceField);
          FW._tgSetStep("approve");
          const base = "扫描完成：" + Number((j && j.codes) || 0) + " 个码，" +
            Number((j && j.total_cases) || 0) + " 起案件。";
          FW._tgNote(base + " " + (auto
            ? FW._tgAutoMapText(auto)
            : "自动映射失败：" + autoErr), !!autoErr);
        }
      } catch (e) {
        FW._tgNote("操作失败：" + ((e && e.message) || e), true);
      } finally {
        FW.tgState.busy = false;
      }
      return;
    }
    if (act !== "approve" && act !== "ignore" && act !== "unknown") return;
    const item = el.closest(".tg-item");
    if (!item) return;
    const val = sel => {
      const n = item.querySelector(sel);
      return n ? String(n.value || "").trim() : "";
    };
    const label = val('[data-tgf="label"]');
    const hint = val('[data-tgf="hint"]');
    const taxId = String(item.dataset.taxId || "").trim();
    const status = act === "approve" ? "approved"
      : act === "ignore" ? "ignored" : "unknown";
    if (status === "approved" && !label && !taxId) {
      FW._tgNote("批准前必须填规范类型名（规则/模型已预填，可直接改）。", true);
      return;
    }
    FW.tgState.busy = true;
    FW._tgNote("正在保存审批…", false);
    try {
      const r = await fetch("/api/v1/investigation/type-governance/approve", {
        method: "PUT", credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          datasource_id: ds, raw_code: item.dataset.raw || "",
          canonical_label: label, group_hint: hint, status: status,
          taxonomy_id: taxId,
        }),
      });
      let j = null;
      try { j = await r.json(); } catch (e) { /* 非 JSON */ }
      if (!r.ok) {
        const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
        FW._tgNote((r.status === 403 ? "只有管理员能审批：" : "保存失败：") + detail, true);
        return;
      }
      const reread = await FW.loadTypeGovernanceSection(true);
      if (reread) {
        FW._tgNote(status === "approved" ? "已批准，进入语义类型组候选。"
          : status === "ignored" ? "已驳回：这个码不参与语义合并。"
          : "已标未知：这个码按精确匹配，不参与语义合并。", false);
      }
    } catch (e) {
      FW._tgNote("保存失败：" + ((e && e.message) || e), true);
    } finally {
      FW.tgState.busy = false;
    }
  },

  /* ---- 串并硬门（时间窗 / 空间模式）--------------------------------
     🔴 `0` = 不限时间，⛔ 用 `|| 180` 把它吞回默认；空间 `off` 必须真的跳过。
     🔴 写面管理员；读面 analyst。 */
  gateState: { gate: null, defaults: null, loaded: false },

  _gateNote(text, err) {
    const note = document.getElementById("gateMsg");
    if (!note) return;
    note.textContent = text || "";
    note.className = "palette-note" + (err ? " err" : "");
  },

  async loadGateSection() {
    const days = document.getElementById("gateDays");
    if (!days) return false;
    FW._gateNote("正在读取串并硬门…", false);
    try {
      const r = await fetch("/api/v1/investigation/gate", {
        credentials: "same-origin", headers: { Accept: "application/json" },
      });
      if (!r.ok) {
        FW._gateNote((r.status === 403 || r.status === 404)
          ? "本空间没有开通研判模块（或当前角色看不到硬门）—— 这不等于「没有配置」。"
          : "读取硬门失败：HTTP " + r.status, true);
        return false;
      }
      const j = await r.json();
      FW.gateState.gate = (j && j.gate) || null;
      FW.gateState.defaults = (j && j.defaults) || null;
      FW.gateState.loaded = true;
      FW._gateNote("", false);
      FW.paintGate();
      return true;
    } catch (e) {
      FW._gateNote("读取硬门失败：" + ((e && e.message) || e), true);
      return false;
    }
  },

  paintGate() {
    const g = FW.gateState.gate;
    if (!g) return;
    const days = document.getElementById("gateDays");
    // 🔴 0 是合法的「不限」；⛔ 判成空值写回 180。
    if (days) days.value = String(Number(g.max_days) || 0);
    const mode = document.getElementById("gateMode");
    if (mode) mode.value = String(g.space_mode || "radius");
    const km = document.getElementById("gateKm");
    if (km) km.value = String(Number(g.space_km) || 3);
    const typeGate = document.getElementById("gateTaxMode");
    if (typeGate) typeGate.value = String(g.type_gate_mode || "");
    const trans = document.getElementById("gateTransitions");
    if (trans) {
      const table = g.transitions || {};
      trans.value = Object.keys(table).map(k => {
        const v = Array.isArray(table[k]) ? table[k] : [];
        return k + "=" + v.join(",");
      }).join("\n");
    }
  },

  async _gateAction(act) {
    if (act !== "save") return;
    const val = id => {
      const n = document.getElementById(id);
      return n ? String(n.value || "").trim() : "";
    };
    const days = Number(val("gateDays") || 0);
    const mode = val("gateMode") || "radius";
    const km = Number(val("gateKm") || 0);
    const typeGate = val("gateTaxMode");
    const taxModes = ["", "same_raw", "same_leaf", "same_subcategory",
                      "same_category", "same_domain", "any", "transition"];
    if (taxModes.indexOf(typeGate) < 0) {
      FW._gateNote("类型门模式不认识。", true);
      return;
    }
    const transEl = document.getElementById("gateTransitions");
    const transitions = {};
    let transBad = "";
    String(transEl ? transEl.value : "").split("\n").forEach(line => {
      const s = line.trim();
      if (!s) return;
      const at = s.indexOf("=");
      const from = at > 0 ? s.slice(0, at).trim() : "";
      const tos = at > 0
        ? s.slice(at + 1).split(",").map(x => x.trim()).filter(Boolean) : [];
      if (!from || !tos.length) { transBad = s; return; }
      transitions[from] = tos;
    });
    if (transBad) {
      FW._gateNote("转换行格式应为 from=to1,to2：" + transBad, true);
      return;
    }
    if (!Number.isInteger(days) || days < 0 || days > 3650) {
      FW._gateNote("时间窗要填 0~3650 的整数（0 = 不限）。", true);
      return;
    }
    if (["radius", "district", "off"].indexOf(mode) < 0) {
      FW._gateNote("空间模式只能是半径 / 区县 / off。", true);
      return;
    }
    if (!(km >= 0.1 && km <= 50)) {
      FW._gateNote("半径要填 0.1~50 km。", true);
      return;
    }
    FW._gateNote("正在保存硬门…", false);
    try {
      const r = await fetch("/api/v1/investigation/gate", {
        method: "PUT", credentials: "same-origin",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ max_days: days, space_mode: mode, space_km: km,
                               type_gate_mode: typeGate,
                               transitions: transitions }),
      });
      let j = null;
      try { j = await r.json(); } catch (e) { /* 非 JSON */ }
      if (!r.ok) {
        const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
        FW._gateNote((r.status === 403 ? "只有管理员能改硬门：" : "保存失败：") + detail, true);
        return;
      }
      await FW.loadGateSection();
      FW._gateNote("已保存：下次研判生效（不改历史快照）。", false);
    } catch (e) {
      FW._gateNote("保存失败：" + ((e && e.message) || e), true);
    }
  },

  /* ---- 侧栏折叠（2026-11-30）-----------------------------------------
     🔴 状态只影响导航宽度，⛔ 不动页面内容；收起重载也只存 localStorage。
     🔴 折叠后账号行/返回工作台仍可点：只隐藏文字，不隐藏节点。 */
  sidebarCollapsed: false,

  _setSidebarCollapsed(collapsed, persist) {
    FW.sidebarCollapsed = !!collapsed;
    const host = document.querySelector(".sidebar");
    if (!host) return;
    host.classList.toggle("collapsed", FW.sidebarCollapsed);
    const btn = document.getElementById("sideToggle");
    if (btn) {
      btn.textContent = FW.sidebarCollapsed ? "›" : "‹";
      btn.title = FW.sidebarCollapsed ? "展开侧栏" : "收起侧栏";
      btn.setAttribute("aria-label", btn.title);
      btn.setAttribute("aria-expanded", String(!FW.sidebarCollapsed));
    }
    if (persist) {
      try {
        localStorage.setItem("investigation-sidebar-collapsed",
          FW.sidebarCollapsed ? "1" : "0");
      } catch (e) { /* 隐私模式：本次仍生效 */ }
    }
  },

  mountSidebarToggle() {
    const host = document.querySelector(".sidebar");
    if (!host || document.getElementById("sideToggle")) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "sideToggle";
    btn.className = "side-toggle";
    btn.setAttribute("aria-controls", "nav");
    btn.setAttribute("aria-expanded", "true");
    btn.title = "收起侧栏";
    btn.setAttribute("aria-label", "收起侧栏");
    btn.textContent = "‹";
    host.insertBefore(btn, host.firstChild);
    let collapsed = false;
    try { collapsed = localStorage.getItem("investigation-sidebar-collapsed") === "1"; }
    catch (e) { /* 隐私模式 */ }
    FW._setSidebarCollapsed(collapsed, false);
    btn.addEventListener("click", function () {
      FW._setSidebarCollapsed(!FW.sidebarCollapsed, true);
    });
  },

  /* ---- 页面装载 ---- */
  container: null,

  init(PACK) {
    FW.container = document.getElementById("pageContainer");
    // 品牌
    document.getElementById("brand").innerHTML = PACK.brand;
    // 侧栏折叠（2026-11-30）：按钮挂在侧栏左上；状态存 localStorage。
    FW.mountSidebarToggle();
    // 导航
    const nav = document.getElementById("nav");
    // 侧栏分组：`group` 是**展示层**元数据，页面 id / 路由仍按扁平 nav 走。
    // 分组标题只在该组第一项前插一次；收起的侧栏把它压成一条细分割线。
    nav.innerHTML = PACK.nav.map((n, i) => {
      const prev = PACK.nav[i - 1];
      const head = n.group && (!prev || prev.group !== n.group)
        ? `<div class="nav-group" role="presentation">${escHtml(n.group)}</div>`
        : "";
      return head +
        `<a href="#" class="nav-item" data-page="${n.id}" title="${escHtml(n.label)}">` +
        `<span class="nav-ico">${n.icon}</span><span class="nav-label">${n.label}</span>` +
        `<span class="nav-badge" data-nav-badge="${n.id}"></span></a>`;
    }).join("");
    nav.querySelectorAll(".nav-item").forEach(el => {
      el.addEventListener("click", e => {
        e.preventDefault();
        // 统一走 hash，保证 URL 可分享 / 刷新保持当前页
        if (location.hash.replace("#", "") !== el.dataset.page) location.hash = el.dataset.page;
        else FW.switch(el.dataset.page);
      });
    });
    // 顶栏搜索占位
    document.getElementById("globalSearch").placeholder = PACK.searchPlaceholder;
    // 侧栏底部
    document.getElementById("sidebarFoot").innerHTML = PACK.foot || "";
    // 侧栏底部的配色切换器（⚠️ 必须在这行**之后**：先挂会被上面的 innerHTML 抹掉）
    FW.paletteOrigin = FW._bootOrigin();
    FW.mountPaletteSwitch();
    // 空间默认（第二次画；⛔ 不阻塞首屏 —— 读不到就保持 archive）
    FW.loadSpacePalette();
    // 首屏
    const hash = location.hash.replace("#", "");
    FW.switch(hash && PACK.pages[hash] ? hash : PACK.home);
  },

  /** 侧栏角标：0/空 ⇒ 隐藏；只做展示，不参与路由。 */
  setNavBadge(id, count) {
    const el = document.querySelector('[data-nav-badge="' + id + '"]');
    if (!el) return;
    const n = Math.max(0, Number(count || 0));
    el.textContent = n > 99 ? "99+" : (n > 0 ? String(n) : "");
    el.title = n > 0 ? n + " 个待处置" : "";
  },

  switch(name) {
    const P = window.PACK;
    if (!P.pages[name]) name = P.home;
    FW.current = name;  // 主题变化时要知道"现在在哪一页"（见 init 里的 storage 监听）
    document.querySelectorAll(".nav-item").forEach(n => n.classList.toggle("active", n.dataset.page === name));
    // 顶栏（搜索 + 铃铛）是「研判总览」的：其它页看各自的内容，不需要顶部这些信息。
    // 🔴 用内联 display 而⛔ 不是 hidden 属性：`.topbar{display:flex}` 会盖掉隐藏属性。
    // 「返回工作台」已从顶栏搬到左下角（原「档案台」那一格），见 mountPaletteSwitch()。
    const topbar = document.querySelector(".topbar");
    if (topbar) topbar.style.display = name === "overview" ? "" : "none";
    FW.container.innerHTML = P.pages[name](P.data);
    if (P.afterRender && P.afterRender[name]) P.afterRender[name](FW.container, P.data);
  }
};

/* 跟随产品主题：开屏那一次由 index.html 的引导脚本写（避免闪白），
   这里只负责「研判页开着的时候用户在门户里切了主题」——同一浏览器另一个标签页
   改 `localStorage` 会触发 storage 事件。图表颜色是画的时候取的，
   ⇒ 换主题后**重画当前页**才变色（⛔ 不靠 CSS 自动跟随，SVG 属性不认 var()）。 */
window.addEventListener("storage", e => {
  if (e.key === FW.paletteKey) {
    // 另一个标签页换了配色：跟上，但**别再写回** localStorage（会互相触发）
    FW.setPalette(e.newValue || "archive", { persist: false });
    return;
  }
  if (e.key !== "nl2sql-theme") return;
  const next = e.newValue || "light";
  if (document.documentElement.getAttribute("data-theme") === next) return;
  document.documentElement.setAttribute("data-theme", next);
  try {
    if (FW.current && window.PACK && window.PACK.pages[FW.current]) FW.switch(FW.current);
  } catch (err) { /* 重画失败不影响配色本身 */ }
});

// Ctrl+K 聚焦搜索
document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    // 顶栏只在总览页可见 ⇒ 别的页按 Ctrl+K 别把焦点吸到一个看不见的输入框
    const bar = document.querySelector(".topbar");
    if (bar && bar.style.display === "none") return;
    e.preventDefault();
    document.getElementById("globalSearch").focus();
  }
});
document.getElementById("globalSearch").addEventListener("keydown", e => {
  if (e.key === "Enter") {
    const q = e.target.value.trim();
    if (q) { FW.switch(PACK.home); e.target.value = ""; }
  }
});

// hash 深链：支持 #clusters 等直接定位页面
window.addEventListener("hashchange", () => {
  const hash = location.hash.replace("#", "");
  FW.switch(hash && window.PACK.pages[hash] ? hash : window.PACK.home);
});
