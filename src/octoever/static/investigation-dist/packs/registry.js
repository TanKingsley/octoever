/* ============================================================
   行业版本登记表 —— 研判入口的**唯一名单**

   ## 为什么行业不是页内下拉

   行业是**空间属性**：一个空间的 `Tenant.config["entity_graph"]["pack"]`、数据源、
   语义层是同一套口径。页内切行业必然出现「界面写着金融、查的却是公安库」——
   两边都不报错（见 docs/demo-space-per-industry.md）。
   ⇒ `/investigation` 是「行业选择页」；点进入 = 用**本空间**的行业包打开壳。
   别的行业要登录它自己的空间，不在这里硬切。

   ## 三个状态

   - `live`     前端包 + 后端领域包 + 真数据接线都在（`public-security` / `finance` / `port`）
   - `space`    后端已注册领域包，但前端包还没接真数据 → **不加载**，页面如实说明
   - `planned`  后端领域包与演示库都还没有 → 只展示，不提供入口

   🔴 `live: false` 的包**绝不允许**被 boot.js 加载：它的 `data.js` / `views.js`
   还带原型示例数字，加载出来就是编造数据进屏幕（横幅写着「壳内已无演示数字」）。
   三个 live 包的 `live.js` 都把 `views.js` 的五个容器**整块替换**成真数据；
   `data.js` / `views.js` 只作为脚本加载顺序里的占位。

   ⚠️ 这个文件与后端 `entity_graph/domain_pack.py::pack_ids()` 必须对得上：
   判据 `tests/test_investigation_industry_entry.py`（M1 变异）。
   ============================================================ */
window.INDUSTRY_PACKS = [
  {
    id: "public-security",          // 后端领域包 id（⛔ 不是目录名 police）
    dir: "police",                  // 前端包目录 packs/<dir>/
    name: "公安",
    en: "PUBLIC SECURITY",
    tagline: "警情态势 · 串并研判 · 重点人员",
    icon: "警",
    accent: "var(--accent)",
    status: "live",
    live: true,
    note: "警情/案件库、语义层与研判台账都已接入；总览与工作台取本空间真数据。"
  },
  {
    id: "finance",                  // 后端已注册（entity_graph/finance_pack.py）
    dir: "finance",
    name: "金融",
    en: "FINANCE",
    tagline: "资金链路 · 团伙识别 · 风险事件",
    icon: "金",
    accent: "var(--green)",
    status: "live",
    live: true,
    note: "已接本空间业务库（demo_finance）五页：总览 / 工作台 / 资金链路 / " +
          "重点账户 / 报告库。查询只读、不调用模型，⛔ 不产出定性结论；" +
          "冻结/限额等管控动作尚无后端接口。"
  },
  {
    id: "port",                     // 后端已注册（entity_graph/port_pack.py）
    dir: "port",
    name: "港口",
    en: "PORT",
    tagline: "货运态势 · 单证校验 · 风险布控",
    icon: "港",
    accent: "var(--blue)",
    status: "live",
    live: true,
    note: "已接本空间业务库（demo_port）五页：货运态势 / 研判工作台 / 货物分组 / " +
          "企业画像 / 报告库。查询只读、不调用模型，⛔ 不产出定性结论；" +
          "布控/查验等管控动作尚无后端接口。"
  }
];

/** 没有 `?pack=` 时（静态入口）默认打开的包。 */
window.INDUSTRY_DEFAULT = "public-security";
