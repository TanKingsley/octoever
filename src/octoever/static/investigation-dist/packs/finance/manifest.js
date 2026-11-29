/* ============================================================
   金融行业包 —— manifest（品牌 / 导航 IA / 搜索文案）
   与公安版共用同一套 framework/，仅换本包即得金融版。
   差异点：品牌语、导航结构、业务对象名词
   ============================================================ */
window.PACK = {
  name: "金融智能研判",
  home: "overview",
  // 必须与后端领域包 id 一致（`entity_graph/domain_pack.py::pack_ids()`）。
  // `live.js` 开屏会拿它和 `/api/v1/entity-graph/pack` 的真值核对。
  pack: { id: "finance", version: "1.1.0" },

  brand: `
    <div class="brand-mark">金</div>
    <div class="brand-text">
      <strong>金融研判</strong>
      <span>FINANCE ANALYSIS</span>
    </div>`,

  nav: [
    { id: "overview", icon: "◧", label: "资金态势总览" },
    /* 2026-11-29 与公安包对齐：本包只有**一屏图谱**（按账号展开交易关系），
       与公安包合并后的「研判图谱」同名。⛔ 别再叫「研判工作台」——
       id 仍是 workbench（测试与 LOADERS 按它接线），只有显示名变了。 */
    { id: "workbench", icon: "⛁", label: "研判图谱" },
    { id: "chains", icon: "¥", label: "资金链路与团伙" },
    { id: "accounts", icon: "◎", label: "重点账户与管控" },
    { id: "reports", icon: "▤", label: "研判报告库" }
  ],

  searchPlaceholder: "统一搜索：账户 / 卡号 / 对公 / 交易特征…",

  /* ⚠️ 本段在模板字符串里：注释里⛔ 不许出现反引号（会提前闭合模板 ⇒
     整页只渲染到横幅、FW 未建、零样式，且 pytest 的文本断言全绿）。
     数据源健康由 live.js 的 loadSourceHealth 按
     /api/v1/investigation/datasources 的真实心跳填（与总览卡共用同一个 Promise）。
     这里只是占位：⛔ 别写死的「5/6 在线」。用户块由 /api/v1/auth/me 填。
     2026-11-29 与公安包对齐：**账号排最前**，下面只留一行数据源短标签；
     领域包名/版本号不再进侧栏（错配靠内容区顶端红条）。 */
  foot: `
    <div class="user" id="sideUser"><div class="avatar">?</div><div><strong>未登录</strong> <span class="muted">当前账号读取中…</span></div></div>
    <div class="src-status" id="srcHealth" title="数据源健康：读取中…"><span class="dot" style="background:var(--dot-idle)"></span> 数据源读取中…</div>`
};
