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
    { id: "gov", name: "政务蓝白", hint: "高对比 · 汇报/打印", swatch: ["#13263a", "#1b4f8a", "#f2f5f9"] }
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
      o.setAttribute("aria-selected", String(on));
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
    wrap.innerHTML =
      '<button type="button" class="palette-side-btn" id="paletteBtn" aria-haspopup="listbox" aria-expanded="false"' +
      ' title="配色：只影响本界面的观感，不改变任何数据口径">' +
      '<span class="palette-dots" id="paletteDots"></span><span id="paletteName"></span>' +
      '<span class="palette-caret">▾</span></button>' +
      '<div class="palette-menu" id="paletteMenu" role="listbox" hidden>' +
      FW.palettes.map(p =>
        `<button type="button" class="palette-opt" role="option" data-palette="${p.id}" aria-selected="false">` +
        `<span class="palette-dots">${p.swatch.map(c => `<i style="background:${c}"></i>`).join("")}</span>` +
        `<span class="palette-opt-text"><b>${p.name}</b><span>${p.hint}</span></span>` +
        '<span class="palette-check">✓</span></button>').join("") +
      '<div class="palette-foot" id="paletteFoot"></div>' +
      "</div>";
    host.appendChild(wrap);

    const btn = wrap.querySelector("#paletteBtn");
    const menu = wrap.querySelector("#paletteMenu");
    const close = () => { menu.hidden = true; btn.setAttribute("aria-expanded", "false"); };
    const toggle = () => {
      const open = menu.hidden;
      menu.hidden = !open;
      btn.setAttribute("aria-expanded", String(open));
    };
    btn.addEventListener("click", e => { e.stopPropagation(); toggle(); });
    // 左下角的账号行也可以点开同一张菜单。
    // 🔴 三个包的 `#sideUser` 都会被 live.js 的 `loadIdentity()` **重写 innerHTML**
    //    ⇒ ⛔ 不往它里面塞节点（会被抹掉），只在侧栏上做委托。
    const user = document.getElementById("sideUser");
    if (user) user.title = "点击打开显示设置（配色）";
    host.addEventListener("click", e => {
      const t = e.target.closest ? e.target.closest("#sideUser, .user") : null;
      if (!t || !host.contains(t)) return;
      e.stopPropagation();
      toggle();
    });
    menu.addEventListener("click", e => {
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
    // 菜单里的点击不能冒到 document 上（那会立刻把自己关掉）
    menu.addEventListener("click", e => e.stopPropagation());
    document.addEventListener("click", close);
    document.addEventListener("keydown", e => { if (e.key === "Escape") close(); });
    FW.paintPaletteSwitch();
  },

  /* ---- 页面装载 ---- */
  container: null,

  init(PACK) {
    FW.container = document.getElementById("pageContainer");
    // 品牌
    document.getElementById("brand").innerHTML = PACK.brand;
    // 导航
    const nav = document.getElementById("nav");
    nav.innerHTML = PACK.nav.map(n =>
      `<a href="#" class="nav-item" data-page="${n.id}"><span class="nav-ico">${n.icon}</span><span>${n.label}</span></a>`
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
