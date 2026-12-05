/* ============================================================
   公安行业包 —— manifest（品牌 / 导航 IA / 搜索文案）
   行业版差异的第一层：品牌语、导航结构、业务对象名词
   ============================================================ */
window.PACK = {
  name: "公安智能研判",
  home: "overview",

  /* 🔴 前端行业包的**身份**：必须与后端实体图谱的领域包对得上
     （`entity_graph/domain_pack.py::DEFAULT_PACK.pack_id = "public-security"`）。
     界面按这个包的标签渲染，后端按 `Tenant.config["entity_graph"]["pack"]` 解析 ——
     两边不一致时"界面写着公安、图例按金融"而**两边都不报错**。
     ⇒ 开屏拿 `/api/v1/entity-graph/pack` 的真值来核（`live.js::loadPackIdentity`），
     对不上就在页面上红条说明。⛔ 别把 id 改成 `"police"`：那是个不存在的包。 */
  pack: { id: "public-security", version: "1.0.0" },

  brand: `
    <div class="brand-mark">警</div>
    <div class="brand-text">
      <strong>公安研判</strong>
      <span>POLICE ANALYSIS</span>
    </div>`,

  nav: [
    /* 🔴 `group` 只做侧栏分组标题，不改变 `FW.switch` 的页面 id。
       分组标题由 framework.js 在 group 变化处插入；⛔ 不要改成嵌套数组 ——
       现有导航测试按扁平 `id/label` 扫描，嵌套会让 `graph` 等页静默扫不到。 */
    { id: "overview", icon: "◧", label: "研判总览", group: "警情态势" },
    /* 🔴 加导航项必须同时加 `views.js` 的 page 与 `live.js` 的 LOADERS：
       `FW.switch` 对没有 page 的 id **静默回首页**（framework.js:346）。 */
    { id: "cockpit", icon: "◔", label: "研判驾驶舱", group: "研判作业" },
    { id: "graph", icon: "◈", label: "研判图谱", group: "研判作业" },
    /* 2026-11-29 与「研判工作台」合并：两者调同一个 `/entity-graph/query`、
       产出同一份三件（步骤 / 图 / 结论），工作台只是少了参数与工具。
       现在只剩「研判图谱」一屏 —— 一句话 + 开始研判是默认形态，参数折进
       「高级选项」，证据包导出也搬到了这里。⛔ 别再加回「研判工作台」导航：
       两个入口会让用户以为它们是两种能力。 */
    { id: "clusters", icon: "⚖", label: "重复警情与串并", group: "研判作业" },
    { id: "plans", icon: "↻", label: "自动研判", group: "研判作业" },
    { id: "persons", icon: "◎", label: "重点人员与布控", group: "重点关注" },
    { id: "victim_analysis", icon: "▥", label: "受害人群分析", group: "重点关注" },
    { id: "reports", icon: "▤", label: "研判报告库", group: "研判产出" }
  ],

  searchPlaceholder: "统一搜索：警情编号 / 人员 / 车牌 / 手机号 / 案件特征…",

  foot: `
    <!-- 🔴 用户块必须是**占位**：账号来自 /api/v1/auth/me（live.js::loadIdentity）。
         这里曾写死「常青 · 研判员 · 刑侦大队」—— 那是一个编造的身份，
         与本空间真实登录账号无关，且与另外两个包的占位不一致。
         2026-11-29 用户的两次口径：先是「左下角个人信息乱七八糟」⇒ 收口；
         再是「『公安 · 涉诈研判 · v1.0.0』删掉吧」但「『数据源 2/2』还是加回来吧」
         ⇒ 页脚 = 账号块 + **一行**数据源短标签（完整口径进 title）。
         ⛔ 别再往页脚加领域包名/版本号：错配靠内容区顶端红条
         （live.js::loadPackIdentity）。⛔ 数据源那行也不许写整句。
         ⚠️ 本段在模板字符串里：注释里⛔ 不许出现反引号（会提前闭合模板 ⇒
         整页只渲染到横幅、FW 未建、零样式，且 pytest 的文本断言全绿）。 -->
    <div class="src-status" id="srcHealth" title="数据源健康：读取中…"><span class="dot" style="background:var(--dot-idle)"></span> 数据源读取中…</div>
    <div class="user" id="sideUser"><div class="avatar">?</div><div><strong>未登录</strong> <span class="muted">当前账号读取中…</span></div></div>`
};
