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
        '<button type="button" class="set-tab" role="tab" id="setTabGate" ' +
          'data-settab="gate" aria-controls="setPaneGate" aria-selected="false">串并硬门</button>' +
        '<button type="button" class="set-tab" role="tab" id="setTabPlans" ' +
          'data-settab="plans" aria-controls="setPanePlans" aria-selected="false">研判计划</button>' +
        '<button type="button" class="set-tab" role="tab" id="setTabMine" ' +
          'data-settab="mine" aria-controls="setPaneMine" aria-selected="false">全库挖掘</button>' +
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
          '<div class="plan-item-hd"><b>定期扫全库</b>' +
            '<span class="plan-badge">自动</span>' +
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
              '<button type="button" class="plan-act" data-mact="mine-run">立即挖掘一次</button>' +
              '<button type="button" class="plan-act primary" data-mact="mine-save">保存</button>' +
            "</div>" +
          "</div></div>" +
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
        '<div class="palette-note" id="tgMsg">打开窗口时读取。</div>' +
        '<div class="tg-acts">' +
          '<button type="button" class="plan-act" data-tgact="scan">扫描案由码</button>' +
          '<button type="button" class="plan-act" data-tgact="propose">让模型提议</button>' +
          '<button type="button" class="plan-act" data-tgact="bulk">批量批准高置信</button>' +
          '<button type="button" class="plan-act" data-tgact="export">导出 CSV</button>' +
          '<button type="button" class="plan-act" data-tgact="import">导入 CSV</button>' +
          '<button type="button" class="plan-act" data-tgact="rebuild">重建类型组</button>' +
        "</div>" +
        '<div class="tg-cov" id="tgCov"></div>' +
        '<div class="tg-cov" id="tgGroup"></div>' +
        '<div class="tg-list" id="tgList"></div>' +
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
        "</div>" +
        '<label class="plan-field"><span>半径（km，仅 radius 生效）</span>' +
          '<input class="plan-input" type="number" min="0.1" max="50" step="0.1" id="gateKm"></label>' +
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
      const mAct = e.target.closest("[data-mact]");
      if (mAct) {
        FW._mineAction(mAct.dataset.mact, mAct);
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
      const sel = e.target.closest ? e.target.closest("#tgDs") : null;
      if (!sel) return;
      FW.tgState.dsId = String(sel.value || "");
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
  mineState: { config: null, latest: null, loaded: false },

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
      FW.mineState.loaded = true;
      msg.textContent = "";
      FW.paintMine();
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
    const st = document.getElementById("mineStatus");
    if (st) {
      st.textContent = FW._mineStatusText(c, FW.mineState.latest);
      // 只有「最近一次没跑成 / 定时上次失败」才染红；⛔ 让「从没挖过」也像报错。
      const bad = (FW.mineState.latest && FW.mineState.latest.evaluated === false) ||
        c.last_status === "failed";
      st.className = "plan-status" + (bad ? " err" : "");
    }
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
      // 先重读（成功会清空提示条），再落「已保存」；重读失败别盖掉它的错因。
      const reread = await FW.loadMineSection();
      FW._mineNote(reread
        ? (kicked
            ? "已保存，并已开始第一次扫描：扫完到「串并案」屏看候选簇。"
            : (enabled ? "已保存：到点自动扫全库。" : "已保存：自动扫已暂停。"))
        : "已保存，但设置没能重读 —— 刷新页面再确认一遍。");
    } catch (e) {
      FW._mineNote("保存失败：" + ((e && e.message) || e));
    }
  },

  async _mineRunNow() {
    FW._mineNote("正在启动全库挖掘…");
    try {
      const r = await fetch("/api/v1/investigation/similarity/mine/run", {
        method: "POST", credentials: "same-origin",
        headers: { Accept: "application/json" },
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
        FW._mineNote("已开始挖掘：扫完到「串并案」屏看候选簇（本窗口不会自动刷新结果）。");
      } else {
        FW._mineNote("上一次挖掘还在跑 —— 本次没有重复启动。");
      }
      FW.loadMineSection();
    } catch (e) {
      FW._mineNote("启动失败：" + ((e && e.message) || e));
    }
  },

  /* ---- 案件类型治理（B0-2，2026-11-30）-------------------------------
     🔴 入口在账号弹窗：客户码表先扫描 → 模型只提议 → 人工批准。
     🔴 `pending` 不是「已生效」；只有 approved 参与语义类型组/覆盖率。
     🔴 写面只有管理员；读面 analyst。403 必须说清，⛔ 画成「没有数据」。 */
  tgState: { ds: [], dsId: "", items: [], total: 0, cov: null,
             group: null, dsLoaded: false, busy: false },

  _tgNote(text, err) {
    const note = document.getElementById("tgMsg");
    if (!note) return;
    note.textContent = text || "";
    note.className = "palette-note" + (err ? " err" : "");
  },

  _tgStatusText(status) {
    return ({
      pending: "待审", approved: "已批准", ignored: "已忽略",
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
    try {
      if (!FW.tgState.dsLoaded || force) {
        const ok = await FW._tgLoadDatasources();
        if (!ok) { list.innerHTML = ""; return false; }
      }
      const ds = FW.tgState.dsId;
      if (!ds) { FW._tgNote("本空间还没有可用数据源。", true); list.innerHTML = ""; return false; }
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

  _tgItemHTML(row) {
    const raw = String(row.raw_code == null ? "" : row.raw_code);
    const status = String(row.status || "pending");
    const label = String(row.canonical_label || "");
    const hint = String(row.group_hint || "");
    const reason = String(row.reason || "");
    const conf = Number(row.confidence);
    const confText = Number.isFinite(conf) ? " · 置信 " + conf.toFixed(2) : "";
    const proposal = (label || hint || reason)
      ? '<div class="tg-proposal">' +
          (label ? "提议：" + escHtml(label) : "提议：—") +
          (hint ? " / " + escHtml(hint) : "") + escHtml(confText) +
          (reason ? '<span class="tg-reason">' + escHtml(reason) + "</span>" : "") +
        "</div>"
      : "";
    return '<div class="tg-item" data-raw="' + escHtml(raw) + '">' +
      '<div class="tg-item-hd"><b>' + escHtml(raw) + "</b>" +
        '<span class="tg-name">' + escHtml(row.raw_name || "—") + "</span>" +
        '<span class="plan-badge tg-badge ' + escHtml(status) + '">' +
          escHtml(FW._tgStatusText(status)) + "</span>" +
        '<span class="tg-count">' + Number(row.case_count || 0) + " 案</span></div>" +
      proposal +
      '<div class="tg-fields">' +
        '<label class="plan-field"><span>规范类型名（必填）</span>' +
          '<input class="plan-input" data-tgf="label" maxlength="64" value="' +
          escHtml(label) + '"></label>' +
        '<label class="plan-field"><span>大类组名（可空）</span>' +
          '<input class="plan-input" data-tgf="hint" maxlength="64" value="' +
          escHtml(hint) + '"></label>' +
      "</div>" +
      '<div class="tg-acts">' +
        '<button type="button" class="plan-act primary" data-tgact="approve">批准</button>' +
        '<button type="button" class="plan-act" data-tgact="ignore">忽略</button>' +
        '<button type="button" class="plan-act" data-tgact="unknown">标未知</button>' +
      "</div></div>";
  },

  paintTypeGovernance() {
    const list = document.getElementById("tgList");
    const covEl = document.getElementById("tgCov");
    if (!list) return;
    const items = FW.tgState.items || [];
    if (!items.length) {
      list.innerHTML = "";
      FW._tgNote(FW.tgState.total
        ? "当前筛选下没有案由码。"
        : "这个数据源还没有扫描过案由码。点「扫描案由码」开始。", false);
    } else {
      list.innerHTML = items.map(row => FW._tgItemHTML(row)).join("");
    }
    if (covEl) {
      const c = FW.tgState.cov;
      if (!c || !Number(c.total_codes)) {
        covEl.textContent = "覆盖率：还没有扫描结果（⛔ 不等于 0%）。";
      } else {
        const pct = Math.round(Number(c.case_coverage || 0) * 1000) / 10;
        covEl.textContent = "已批准 " + Number(c.approved_codes || 0) + " / " +
          Number(c.total_codes || 0) + " 个码，覆盖 " +
          Number(c.approved_cases || 0) + " / " + Number(c.total_cases || 0) +
          " 起案件（" + pct + "%；开语义类型组建议 ≥80%）。";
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
  },

  async _tgAction(act, el) {
    if (act === "refresh") {
      FW.loadTypeGovernanceSection(true);
      return;
    }
    if (FW.tgState.busy) return;
    const ds = FW.tgState.dsId;
    if (!ds) { FW._tgNote("先选一个案件数据源。", true); return; }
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
      FW.tgState.busy = true;
      FW._tgNote("正在批量批准置信度 ≥0.85 的待审提议…", false);
      try {
        const r = await fetch("/api/v1/investigation/type-governance/bulk-approve", {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify({ datasource_id: ds, min_confidence: 0.85,
                                 limit: 200 }),
        });
        let j = null;
        try { j = await r.json(); } catch (e) { /* 非 JSON */ }
        if (!r.ok) {
          const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
          FW._tgNote((r.status === 403 ? "只有管理员能批量批准：" : "批量批准失败：") + detail, true);
          return;
        }
        const reread = await FW.loadTypeGovernanceSection(true);
        if (reread) {
          FW._tgNote("已批量批准 " + Number((j && j.approved) || 0) +
            " 个高置信提议。", false);
        }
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
    if (act === "scan" || act === "propose") {
      FW.tgState.busy = true;
      FW._tgNote(act === "scan" ? "正在扫描客户案由码…" : "模型提议中（会批量读已扫描的码）…", false);
      try {
        const r = await fetch("/api/v1/investigation/type-governance/" + act, {
          method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify(act === "scan"
            ? { datasource_id: ds, samples: 3 }
            : { datasource_id: ds, limit: 20 }),
        });
        let j = null;
        try { j = await r.json(); } catch (e) { /* 非 JSON */ }
        if (!r.ok) {
          const detail = (j && (j.detail || j.error)) || ("HTTP " + r.status);
          FW._tgNote((r.status === 403 ? "只有管理员能执行：" : "操作失败：") + detail, true);
          return;
        }
        const reread = await FW.loadTypeGovernanceSection(true);
        if (reread) {
          FW._tgNote(act === "scan"
            ? "扫描完成：" + Number((j && j.codes) || 0) + " 个码，" +
              Number((j && j.total_cases) || 0) + " 起案件。"
            : "模型已提议 " + Number((j && j.proposed) || 0) +
              " 个码；仍然只是待审，⛔ 没有自动批准。", false);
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
    const status = act === "approve" ? "approved"
      : act === "ignore" ? "ignored" : "unknown";
    if (status === "approved" && !label) {
      FW._tgNote("批准前必须填规范类型名。", true);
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
          : status === "ignored" ? "已忽略：这个码不参与语义合并。"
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
        body: JSON.stringify({ max_days: days, space_mode: mode, space_km: km }),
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
    nav.innerHTML = PACK.nav.map(n =>
      `<a href="#" class="nav-item" data-page="${n.id}" title="${escHtml(n.label)}">` +
      `<span class="nav-ico">${n.icon}</span><span class="nav-label">${n.label}</span></a>`
    ).join("");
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
