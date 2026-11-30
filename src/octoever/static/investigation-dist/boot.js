/* ============================================================
   研判壳启动器（2026-11-28）

   职责只有两件：
   1. **无 `?pack=` 的干净入口 `/investigation`** ⇒ 渲染「行业选择页」；
   2. **有包可开** ⇒ 按顺序注入 `packs/<dir>/{manifest,data,views,live}.js`，
      再 `FW.init(PACK)`。

   ## 三条硬约束

   🔴 **`live.js` 必须在 `FW.init` 之前加载**。`live.js` 包住 `FW.switch`，
      init 的首屏那次 `switch` 才会走真数据 loader；反了的话 init 会先把
      `views.js` 的静态演示页画出来（含编出来的数字），等 live 到了才替换。
   🔴 **`FW.init` 之后必须调 `window.__INV_AFTER_INIT__`**。开屏那几次取数
      （数据源、领域包核对、账号）都挂在它上面；init 会重写 `sidebarFoot.innerHTML
      = PACK.foot`，init 之前写进去的任何页脚节点都会被抹掉，**零报错**。
      （2026-11-29 三个 live 包的页脚统一为「账号块 + 一行数据源短标签
      `#srcHealth`」；领域包那行 `#packIdentity` 三个包都已删除，错配改由
      内容区顶端红条 `#packMismatch` 承担。init 覆盖页脚的时序约束不变。）
   🔴 **只有 `live: true` 的包能加载**。finance / port 的 `data.js` 还是原型示例
      数字 —— 加载出来就等于把编造数据端上屏（见 packs/registry.js）。

   ## 双入口

   · `/investigation`（门户左栏）⇒ 行业选择页；`?pack=<id>` ⇒ 壳。
   · `/static/investigation-dist/`（旧地址）⇒ 无参数时默认打开公安包。
     ⚠️ 这个判断只看 `location.pathname`，⛔ 别用相对路径/`<base>`（同 index.html 顶部注释）。
   ============================================================ */
(function () {
  "use strict";

  var BASE = "/static/investigation-dist/";
  var packs = window.INDUSTRY_PACKS || [];
  var DEFAULT_ID = window.INDUSTRY_DEFAULT || "public-security";

  var want = "";
  var forcePick = false;
  try {
    var qs = new URLSearchParams(location.search);
    want = String(qs.get("pack") || "").trim();
    // 🔴 `?pick=1` = **强制看行业选择页**。它只给「包不可用」页的
    // 「← 返回行业选择」用（`unavailable`）：不带的话干净入口会按空间配置
    // **直接回到原行业**，那个链接等于死链。
    // ⛔ 壳顶栏**不再**放「切换行业」（行业是空间属性，换行业=换空间账号），
    // 所以正常进壳后没有回到选择页的入口 —— 这是刻意的。
    forcePick = String(qs.get("pick") || "").trim() !== "";
  } catch (e) {
    want = "";
  }

  function byId(id) {
    for (var i = 0; i < packs.length; i++) {
      if (packs[i].id === id) return packs[i];
    }
    return null;
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /** 顺序注入一个经典脚本；失败必须冒泡（否则整页空白、零提示）。 */
  function load(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement("script");
      s.src = src;
      s.async = false;
      s.onload = function () { resolve(); };
      s.onerror = function () { reject(new Error("脚本加载失败：" + src)); };
      document.body.appendChild(s);
    });
  }

  function getJSON(url) {
    return fetch(url, {
      credentials: "same-origin",           // 会话是 httpOnly cookie，⛔ 不注入 Authorization
      headers: { Accept: "application/json" }
    }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  /** 脱壳模式：隐藏 `.app`，把内容挂到 `#invStandalone`（launcher.css 管样式）。 */
  function showStandalone(html, cls) {
    document.body.classList.add(cls || "inv-standalone");
    var box = document.getElementById("invStandalone");
    if (!box) {
      box = document.createElement("div");
      box.id = "invStandalone";
      document.body.appendChild(box);
    }
    box.innerHTML = html;
    return box;
  }

  /** 本空间是否开通研判模块。缺键 = 开（与后端 features_of 同一条 fail-open）。 */
  function ensureInvestigationEnabled() {
    return getJSON("/api/v1/auth/me").then(function (u) {
      var f = (u && u.features) || {};
      return f.investigation !== false;
    }).catch(function () {
      // 读不到身份/能力 ≠ 没开通；交给后面的接口按真实 403 说话。
      return true;
    });
  }

  function header(rightHref, rightText, en) {
    return '<header class="inv-hd">' +
      '<div class="inv-brand"><span class="inv-mark">研</span>' +
        '<div class="inv-brand-text"><strong>智能研判</strong>' +
          '<span>' + esc(en || "INVESTIGATION") + '</span></div></div>' +
      '<a class="inv-back" href="' + esc(rightHref) + '">' + esc(rightText) + '</a>' +
    '</header>';
  }

  // ── 行业选择页 ────────────────────────────────────────────────
  function cardHTML(p) {
    return '<article class="inv-card" data-pack="' + esc(p.id) + '">' +
      '<div class="inv-card-hd">' +
        '<span class="inv-ico" style="color:' + esc(p.accent) + '">' + esc(p.icon) + '</span>' +
        '<span class="inv-badge" data-badge>读取中…</span>' +
      '</div>' +
      '<h2>' + esc(p.name) + ' <small>' + esc(p.en) + '</small></h2>' +
      '<p class="inv-tagline">' + esc(p.tagline) + '</p>' +
      '<p class="inv-note">' + esc(p.note) + '</p>' +
      '<div class="inv-go" data-go>—</div>' +
    '</article>';
  }

  function mark(node, cls, badge, go) {
    var b = node.querySelector("[data-badge]");
    var g = node.querySelector("[data-go]");
    if (b) { b.textContent = badge; b.className = "inv-badge " + cls; }
    if (g) { if (go) g.innerHTML = go; else g.textContent = ""; }
  }

  function launcher() {
    window.__INV_LAUNCHER__ = true;
    var box = showStandalone(
      '<div class="inv-wrap">' +
        header("/", "← 返回工作台") +
        '<main class="inv-main">' +
          '<h1>选择行业版本</h1>' +
          '<p class="inv-sub">每个行业是一个独立空间：数据源、语义口径与领域包都按行业隔离，' +
            '不会出现「界面写着金融、查的却是公安库」。</p>' +
          '<div class="inv-grid">' + packs.map(cardHTML).join("") + '</div>' +
          '<p class="inv-space" id="invSpace">正在读取当前空间…</p>' +
        '</main>' +
      '</div>',
      "inv-launcher"
    );
    var space = box.querySelector("#invSpace");

    getJSON("/api/v1/entity-graph/pack").then(function (d) {
      var pk = (d && d.pack) || {};
      var pid = String(pk.pack_id || "");
      space.innerHTML = '当前空间生效领域包：<b>' + esc(pk.label || pid) + '</b>' +
        ' <span class="inv-dim">' + esc(pid) +
        (pk.version ? " · v" + esc(pk.version) : "") + '</span>';

      packs.forEach(function (p) {
        var node = box.querySelector('[data-pack="' + p.id + '"]');
        if (!node) return;
        if (p.id === pid && p.live) {
          node.classList.add("is-live");
          mark(node, "is-ok", "当前空间 · 可进入",
            '<a class="inv-enter" href="/investigation?pack=' + encodeURIComponent(p.id) + '">进入研判 →</a>');
        } else if (p.id === pid) {
          node.classList.add("is-wait");
          mark(node, "is-wait", "当前空间 · 前端接入中",
            "本空间是" + p.name + "行业；界面接线完成后从这里进入");
        } else if (p.status === "planned") {
          node.classList.add("is-muted");
          mark(node, "is-muted", "规划中", "暂未提供");
        } else {
          node.classList.add("is-muted");
          mark(node, "is-muted", "需切换空间账号",
            "行业按空间隔离，请登录该行业的空间");
        }
      });
    }).catch(function (e) {
      var msg = String((e && e.message) || e);
      if (/401/.test(msg)) {
        space.innerHTML = '<b>未登录</b> —— 登录后按你的空间显示可进入的行业。' +
          ' <a class="inv-login" href="/login">去登录 →</a>';
        packs.forEach(function (p) {
          var node = box.querySelector('[data-pack="' + p.id + '"]');
          if (!node) return;
          if (p.status === "planned") {
            node.classList.add("is-muted"); mark(node, "is-muted", "规划中", "暂未提供");
          } else if (p.live) {
            node.classList.add("is-live"); mark(node, "is-ok", "登录后进入",
              '<a class="inv-enter" href="/login">去登录 →</a>');
          } else {
            node.classList.add("is-muted"); mark(node, "is-muted", "前端接入中", "接入完成后开放");
          }
        });
      } else if (/403/.test(msg)) {
        // 403 一律是「没权限」；可能是角色不够（需研判员及以上），也可能是模块没开。
        space.innerHTML = '<b>当前账号进不了智能研判</b> —— ' +
          '可能是角色低于研判员，或本空间没有开通这个模块；' +
          '请找空间管理员确认。';
      } else {
        space.innerHTML = '当前空间读取失败（' + esc(msg) + '）—— ' +
          '无法判断可进入的行业，请刷新或重新登录。';
      }
    });
  }

  // ── 包不可用（未接真数据 / 规划中 / 未知 id / 加载失败）──────────
  function unavailable(title, body, en) {
    window.__INV_LAUNCHER__ = true;
    showStandalone(
      '<div class="inv-wrap inv-wrap--narrow">' +
        // 🔴 带 `?pick=1`：不带的话干净入口按空间配置直接回到原行业，这个链接是死链
        header("/investigation?pick=1", "← 返回行业选择", en) +
        '<main class="inv-main">' +
          '<h1>' + esc(title) + '</h1>' +
          '<p class="inv-sub">' + body + '</p>' +
          '<p class="inv-space">行业是空间属性：数据源与口径按空间隔离。' +
            '这个版本的界面没有接上本空间的数据时，我们不会先拿示例数字顶上。</p>' +
          '<div class="inv-actions"><a class="inv-enter" href="/investigation">返回行业选择</a></div>' +
        '</main>' +
      '</div>',
      "inv-standalone"
    );
  }

  // ── 壳：注入行业包 → init → after-init 钩子 ─────────────────────
  function bootShell(p) {
    var ORDER = ["manifest.js", "data.js", "views.js"];
    if (p.live) ORDER.push("live.js");   // 🔴 必须在 FW.init 之前（见文件头）

    var chain = Promise.resolve();
    ORDER.forEach(function (f) {
      chain = chain.then(function () { return load(BASE + "packs/" + p.dir + "/" + f); });
    });

    chain.then(function () {
      if (typeof FW === "undefined" || !window.PACK) {
        throw new Error("行业包脚本加载完仍没有 FW / PACK");
      }
      FW.init(window.PACK);
      // 心跳 / 领域包核对：init 把 PACK.foot 灌进侧栏之后才能写
      if (typeof window.__INV_AFTER_INIT__ === "function") window.__INV_AFTER_INIT__();
    }).catch(function (e) {
      unavailable("行业包加载失败", esc(String((e && e.message) || e)), p.en);
    });
  }

  // ── 干净入口：本空间选过行业 ⇒ 直接进壳，否则画选择页 ──────────
  // 🔴 判据是 `/pack` 的 `configured`（库里**显式**配的值），⛔ 不是生效包：
  // 生效包永远有值（平台默认公安），拿它判会让所有没选过行业的空间都直接进公安壳，
  // 人再也找不到「选择行业」这一页。
  // 🔴 服务端读不到（未登录 401 / 模块关 403 / 网络错）⇒ **选择页**，由它把原因写出来；
  // 这一层 ⛔ 不自作主张挑一个行业。
  var AUTO_TIMEOUT_MS = 4000;

  function autoEnterNow() {
    var box = showStandalone(
      '<div class="inv-wrap inv-wrap--narrow">' +
        header("/", "← 返回工作台") +
        '<main class="inv-main">' +
          '<h1>正在识别本空间行业…</h1>' +
          '<p class="inv-sub">读取空间配置；没配行业的账号会看到行业选择页。</p>' +
        '</main>' +
      '</div>',
      "inv-launcher"
    );
    var ctl = (typeof AbortController === "function") ? new AbortController() : null;
    var timer = ctl ? setTimeout(function () { ctl.abort(); }, AUTO_TIMEOUT_MS) : null;
    var opts = { credentials: "same-origin", headers: { Accept: "application/json" } };
    if (ctl) opts.signal = ctl.signal;
    fetch("/api/v1/entity-graph/pack", opts).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (d) {
      if (timer) clearTimeout(timer);
      var pid = String((d && d.configured) || "");
      var p = pid ? byId(pid) : null;
      // 配了行业但前端还没接线 ⇒ 交给选择页把「本空间是 X 行业、界面接入中」说清楚
      if (!p || p.live !== true) { launcher(); return; }
      // 地址栏补 ?pack=：刷新/转发仍回到同一行业（顶栏只回工作台，不再有「切换行业」）
      try {
        history.replaceState(null, "", "/investigation?pack=" + encodeURIComponent(pid));
      } catch (e) { /* file:// 之类不支持 replaceState 时继续进壳 */ }
      if (box && box.parentNode) box.parentNode.removeChild(box);
      document.body.classList.remove("inv-launcher", "inv-standalone");
      bootShell(p);
    }).catch(function () {
      if (timer) clearTimeout(timer);
      launcher();
    });
  }

  function autoEnter() {
    ensureInvestigationEnabled().then(function (ok) {
      if (!ok) {
        unavailable("模块未开通：智能研判",
          "本空间没有开通「智能研判」模块。请联系空间管理员在「空间管理」里开通。");
        return;
      }
      autoEnterNow();
    });
  }

  // ── 路由 ─────────────────────────────────────────────────────
  var clean = location.pathname.replace(/\/+$/, "") === "/investigation";

  if (clean && !want) {
    if (forcePick) { launcher(); return; }
    autoEnter();
    return;
  }

  var pick = byId(want || DEFAULT_ID);
  if (!pick) {
    unavailable("未知行业：" + want,
      "地址里的 <code>?pack=" + esc(want) + "</code> 不在登记表里。" +
      "目前支持：" + esc(packs.map(function (p) { return p.id; }).join("、")) +
      "。⛔ 不会静默回落到公安 —— 那会让人以为地址生效了。");
    return;
  }
  if (pick.live !== true) {
    unavailable(
      pick.name + "版本 · " + (pick.status === "planned" ? "规划中" : "前端接入中"),
      esc(pick.note), pick.en);
    return;
  }
  ensureInvestigationEnabled().then(function (ok) {
    if (!ok) {
      unavailable("模块未开通：智能研判",
        "本空间没有开通「智能研判」模块。请联系空间管理员在「空间管理」里开通。");
      return;
    }
    bootShell(pick);
  });
})();
