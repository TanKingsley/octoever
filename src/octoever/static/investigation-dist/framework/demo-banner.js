/* ═══════════════════════════════════════════════════════════════════════
   数据口径说明（原「演示数据明示条」，2026-11-28 改成顶栏 ⓘ 浮层）

   ## 它为什么存在

   这份界面是从设计源码整包拷进产品静态目录的（`/static/investigation-dist/`）。
   演示时有人会把「今日有效警情 1,248」当成本空间的真实警情数 ⇒ 必须有一条
   随时可查的说明：哪几块接了真数据、哪几块是空态、哪几块根本没有口径。

   ## 为什么从常驻条改成浮层

   常驻 30px 深色条横在屏幕顶上，整页看起来就像个未完成品；而这段说明是
   **按需查阅**的，不是每一眼都要读。⇒ 顶栏一个「ⓘ 数据口径」按钮，点开浮层。
   内容一字未减（`data-live-text` 直接渲染），删掉的只是"常驻"。

   ## 用法

   ```html
   <script src="framework/demo-banner.js" data-live-pages="reports"></script>
   ```

   `data-live-pages` = 已经接了真数据的页 id（逗号分隔，取 `manifest.js` 的
   `nav[].id`）；`data-live-text` = 整句覆盖（只接了某页里一块时用）。

   ## 细节

   1. 样式从 JS 注入，⛔ 不改 `framework.css` —— 那个文件要能跟设计源码逐字对比。
   2. 行业入口页（`window.__INV_LAUNCHER__`）不挂这个按钮：那里没有数据可解释。
   3. 面板用 token 上色（`var(--panel)` 等）⇒ 明暗主题自动跟着走，⛔ 写死颜色。
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";

  // 行业入口页 / 不可用页：没有数据可解释，不挂按钮（boot.js 同步设的标记）。
  if (window.__INV_LAUNCHER__) return;

  var me = document.currentScript;
  var live = ((me && me.getAttribute("data-live-pages")) || "")
    .split(",")
    .map(function (s) { return s.trim(); })
    .filter(Boolean);

  var CSS =
    ".data-note-btn{display:inline-flex;align-items:center;gap:5px;cursor:pointer;" +
      "font:12.5px/1 system-ui,-apple-system,'PingFang SC',sans-serif;" +
      "color:var(--ink-2);background:var(--panel);border:1px solid var(--line);" +
      "border-radius:999px;padding:5px 10px;white-space:nowrap}" +
    ".data-note-btn:hover{color:var(--accent);border-color:var(--accent)}" +
    ".data-note-btn[aria-expanded='true']{color:var(--accent);border-color:var(--accent)}" +
    ".data-note-panel{position:fixed;top:64px;right:16px;z-index:70;" +
      "width:min(560px,calc(100vw - 32px));max-height:min(70vh,560px);overflow:auto;" +
      "padding:16px 18px;background:var(--panel);border:1px solid var(--line);" +
      "border-radius:var(--radius);box-shadow:var(--shadow);color:var(--ink-2);" +
      "font:12.5px/1.75 system-ui,-apple-system,'PingFang SC',sans-serif}" +
    ".data-note-panel .dn-hd{display:flex;align-items:center;gap:8px;margin-bottom:10px}" +
    ".data-note-panel .dn-flag{font-weight:700;color:var(--amber);letter-spacing:.08em;" +
      "background:var(--tag-amber-bg);border-radius:999px;padding:2px 8px;font-size:11.5px}" +
    ".data-note-panel .dn-title{font-weight:700;color:var(--ink);font-size:13.5px}" +
    ".data-note-panel .dn-x{margin-left:auto;cursor:pointer;border:0;background:transparent;" +
      "color:var(--ink-3);font-size:14px;line-height:1;padding:4px}" +
    ".data-note-panel .dn-x:hover{color:var(--ink)}" +
    ".data-note-panel .dn-text{margin:0;white-space:pre-wrap}" +
    ".data-note-panel .dn-foot{display:flex;align-items:center;gap:10px;margin-top:12px;" +
      "padding-top:10px;border-top:1px solid var(--rule-soft);font-size:11.5px;color:var(--ink-3)}" +
    ".data-note-panel .dn-foot a{color:var(--accent);font-weight:700;text-decoration:none}" +
    ".data-note-panel .dn-foot a:hover{text-decoration:underline}";

  var style = document.createElement("style");
  style.id = "data-note-style";
  style.textContent = CSS;
  document.head.appendChild(style);

  /** 页 id → 中文名。只用于文案，**点开时**再取（此时 PACK 一定已加载）。 */
  function pageName(id) {
    try {
      var nav = (window.PACK && window.PACK.nav) || [];
      for (var i = 0; i < nav.length; i++) {
        if (nav[i].id === id) return nav[i].label;
      }
    } catch (e) { /* 退回 id */ }
    return id;
  }

  var custom = (me && me.getAttribute("data-live-text")) || "";
  function text() {
    // 行业包可以在自己的 live.js 里写一句本包口径：静态属性里那句写的是公安版
    // （金融/港口会话里照搬就变成谎报「已接案件总数」）。点开时才算 ⇒ PACK 已加载。
    if (window.__INV_DATA_NOTE__) return window.__INV_DATA_NOTE__;
    if (custom) return custom;
    if (live.length) {
      return "本界面是静态壳。已接本空间真实数据的只有「" +
        live.map(pageName).join("」「") + "」，其余页面的数字均为空态或说明，不编造。";
    }
    return "本界面是静态壳，未接入本空间数据 —— 所有数字都是空态或说明，不编造。";
  }

  // ── 顶栏按钮 ────────────────────────────────────────────────────
  var btn = document.createElement("button");
  btn.type = "button";
  btn.className = "data-note-btn";
  btn.id = "dataNoteBtn";
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-controls", "dataNotePanel");
  btn.title = "这块界面上的数字从哪来";
  btn.innerHTML = "ⓘ 数据口径";
  var host = document.querySelector(".topbar-right");
  if (host) host.insertBefore(btn, host.firstChild);
  else { btn.style.position = "fixed"; btn.style.top = "12px"; btn.style.right = "12px"; btn.style.zIndex = "70"; document.body.appendChild(btn); }

  // ── 浮层 ────────────────────────────────────────────────────────
  var panel = document.createElement("div");
  panel.className = "data-note-panel";
  panel.id = "dataNotePanel";
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "数据口径说明");
  panel.hidden = true;
  panel.innerHTML =
    '<div class="dn-hd"><span class="dn-flag"></span>' +
      '<span class="dn-title">数据口径</span>' +
      '<button type="button" class="dn-x" aria-label="关闭">✕</button></div>' +
    '<p class="dn-text"></p>' +
    '<div class="dn-foot"><a href="/">← 返回工作台</a><span>/static/investigation-dist/</span></div>';
  panel.querySelector(".dn-flag").textContent = (me && me.getAttribute("data-flag")) || "静态壳";
  panel.querySelector(".dn-text").textContent = text();
  document.body.appendChild(panel);

  function setOpen(open) {
    panel.hidden = !open;
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) panel.querySelector(".dn-x").focus();
  }

  btn.addEventListener("click", function (e) {
    // 每次点开重算：`__INV_DATA_NOTE__` 由 live.js 在包加载后写入（本脚本先跑）。
    panel.querySelector(".dn-text").textContent = text();
    e.stopPropagation();
    setOpen(panel.hidden);
  });
  panel.querySelector(".dn-x").addEventListener("click", function () { setOpen(false); btn.focus(); });
  document.addEventListener("click", function (e) {
    if (!panel.hidden && !panel.contains(e.target) && e.target !== btn && !btn.contains(e.target)) setOpen(false);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && !panel.hidden) { setOpen(false); btn.focus(); }
  });
})();
