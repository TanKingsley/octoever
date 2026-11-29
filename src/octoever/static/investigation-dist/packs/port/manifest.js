/* ============================================================
   港口行业包 —— manifest（品牌 / 导航 IA / 搜索文案）
   与公安版、金融版共用同一套 framework/，仅换本包即得港口版。
   差异点：品牌语、导航结构、业务对象名词
   ============================================================ */
window.PACK = {
  name: "港口智能研判",
  home: "overview",
  // 必须与后端领域包 id 一致（`entity_graph/domain_pack.py::pack_ids()`）。
  // `live.js` 开屏会拿它和 `/api/v1/entity-graph/pack` 的真值核对。
  pack: { id: "port", version: "0.1.0" },

  brand: `
    <div class="brand-mark">港</div>
    <div class="brand-text">
      <strong>港口研判</strong>
      <span>PORT ANALYSIS</span>
    </div>`,

  nav: [
    { id: "overview", icon: "◧", label: "货运态势总览" },
    /* 2026-11-29 与公安包对齐：本包只有**一屏图谱**（按单证/企业/船展开关联图），
       与公安包合并后的「研判图谱」同名。⛔ 别再叫「研判工作台」——
       id 仍是 workbench（测试与 LOADERS 按它接线），只有显示名变了。 */
    { id: "workbench", icon: "⛁", label: "研判图谱" },
    { id: "clusters", icon: "⇶", label: "异常货物与风险聚类" },
    { id: "entities", icon: "◎", label: "重点企业与航线画像" },
    { id: "reports", icon: "▤", label: "研判报告库" }
  ],

  searchPlaceholder: "统一搜索：货物 / 品名 / 船舶 / 单证号 / 申报企业…",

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
