/* 报告模块 · mock 数据 */

const METRICS = [
  { id: "m_total", name: "发案总量", def: "统计期内全量刑事立案数，按立案时间归属", ver: "v3", owner: "王启明" },
  { id: "m_yoy", name: "发案同比", def: "本期与上年同期对比，剔除补录案件", ver: "v3", owner: "李静" },
  { id: "m_rate", name: "破案率", def: "破案数 ÷ 立案数，同一时间窗内计算", ver: "v2", owner: "张晨" },
  { id: "m_fraud", name: "电诈发案数", def: "电信网络诈骗立案数，含未破案件", ver: "v3", owner: "王启明" },
  { id: "m_warn", name: "预警劝阻数", def: "触发预警并完成劝阻的人次，按劝阻完成时间计", ver: "v1", owner: "陈磊" },
  { id: "m_fund", name: "资金拦截金额", def: "涉案账户止付冻结金额合计，含跨行协查", ver: "v2", owner: "陈磊" },
  { id: "m_struct", name: "案件类型结构", def: "按案件大类分组计数与占比，口径与部标一致", ver: "v3", owner: "李静" },
  { id: "m_public", name: "治安案件受理量", def: "治安案件受理登记数，含当场调解", ver: "v2", owner: "赵敏" },
  { id: "m_people", name: "重点人员管控数", def: "在册重点人员中本期完成见面核查的人数", ver: "v1", owner: "赵敏" },
  { id: "m_quality", name: "数据完整率", def: "必填字段完整条数 ÷ 应填总条数，按日汇总", ver: "v4", owner: "张晨" }
];

const TEMPLATES = [
  {
    id: "t_overview",
    code: "TPL-2026-014",
    name: "数据概览报告",
    doc: "docx",
    ver: "v1.1.0",
    style: "商务（深蓝）",
    used: "今天 09:00 生成",
    purpose:
      "通用数据概览：按一到两个指标口径出一份带表与缺口的文档。用户在「定期报告」会话里说「出一份报告」，把指标整理成报告时用。指标由调用时绑定，模板本身不带任何域专属内容。",
    slots: [
      { key: "core", label: "总览 · 核心指标", required: true },
      { key: "sub", label: "分项 · 分项指标", required: false }
    ],
    chapters: [
      { no: "01", title: "核心指标总览", need: ["core"] },
      { no: "02", title: "分项指标拆解", need: ["sub"] },
      { no: "03", title: "数据缺口与口径说明", need: [] }
    ]
  },
  {
    id: "t_trend",
    code: "TPL-2026-021",
    name: "案件趋势报告",
    doc: "docx",
    ver: "v1.1.0",
    style: "商务（深蓝）",
    used: "10月28日 使用",
    purpose:
      "面向周期复盘的案件趋势材料：拉出立案总量与同比环比曲线，定位高发类型与重点区域，末尾给结论与建议。适合每周一由支队汇总后向局领导报送。",
    slots: [
      { key: "core", label: "总览 · 发案趋势", required: true },
      { key: "sub", label: "分项 · 类型结构", required: true }
    ],
    chapters: [
      { no: "01", title: "立案趋势总览", need: ["core"] },
      { no: "02", title: "同比与环比", need: ["core"] },
      { no: "03", title: "高发案件类型", need: ["sub"] },
      { no: "04", title: "重点区域分布", need: ["sub"] },
      { no: "05", title: "结论与建议", need: [] }
    ]
  },
  {
    id: "t_area",
    code: "TPL-2026-009",
    name: "区域治安周报",
    doc: "docx",
    ver: "v1.1.0",
    style: "公文（素白）",
    used: "10月26日 使用",
    purpose:
      "按行政区划切分的治安周报，固定四章：概况、巡防、结构变化、下周提示。绑定区划口径后可直接推送到各派出所的会话卡片。",
    slots: [
      { key: "core", label: "总览 · 治安概况", required: true },
      { key: "sub", label: "分项 · 区域分布", required: false }
    ],
    chapters: [
      { no: "01", title: "本周治安概况", need: ["core"] },
      { no: "02", title: "重点区域巡防", need: ["sub"] },
      { no: "03", title: "案件结构变化", need: ["sub"] },
      { no: "04", title: "下周工作提示", need: [] }
    ]
  },
  {
    id: "t_type",
    code: "TPL-2026-031",
    name: "案件类型结构分析",
    doc: "docx",
    ver: "v1.1.0",
    style: "商务（深蓝）",
    used: "10月22日 使用",
    purpose:
      "案件大类与细分类型的结构分析，输出占比表、Top10 排行与类型迁移说明，用于月度案情分析会。",
    slots: [
      { key: "core", label: "总览 · 类型结构", required: true },
      { key: "sub", label: "分项 · 细分类型", required: false }
    ],
    chapters: [
      { no: "01", title: "案件大类结构", need: ["core"] },
      { no: "02", title: "细分类型 Top10", need: ["sub"] },
      { no: "03", title: "类型迁移与新增", need: ["sub"] },
      { no: "04", title: "结构异常说明", need: [] }
    ]
  },
  {
    id: "t_fund",
    code: "TPL-2026-045",
    name: "涉案资金分析",
    doc: "docx",
    ver: "v1.1.0",
    style: "商务（深蓝）",
    used: "10月20日 使用",
    purpose:
      "围绕涉案资金的分析报告：总览止付冻结进度、资金流向特征与风险提示，供反诈中心例会使用。",
    slots: [
      { key: "core", label: "总览 · 资金规模", required: true },
      { key: "sub", label: "分项 · 止付冻结", required: false }
    ],
    chapters: [
      { no: "01", title: "涉案资金总览", need: ["core"] },
      { no: "02", title: "止付冻结进展", need: ["sub"] },
      { no: "03", title: "资金流向特征", need: ["sub"] },
      { no: "04", title: "风险提示", need: [] }
    ]
  },
  {
    id: "t_quality",
    code: "TPL-2026-052",
    name: "数据质量巡检",
    doc: "docx",
    ver: "v1.1.0",
    style: "公文（素白）",
    used: "10月18日 使用",
    purpose:
      "数据质量巡检报告：按批次列出完整率、及时率与异常清单，并给出整改建议，作为数据治理月度留痕。",
    slots: [
      { key: "core", label: "总览 · 巡检批次", required: true },
      { key: "sub", label: "分项 · 质量指标", required: false }
    ],
    chapters: [
      { no: "01", title: "巡检范围与批次", need: ["core"] },
      { no: "02", title: "完整率与及时率", need: ["sub"] },
      { no: "03", title: "异常清单", need: ["sub"] },
      { no: "04", title: "整改建议", need: [] }
    ]
  }
];

const RUNS = [
  {
    time: "2026-10-29 09:00",
    tpl: "区域治安周报",
    snapshot: "治安案件受理量 v2 · 区域分布 v3",
    check: "pass",
    out: "治安周报_2026W44.docx"
  },
  {
    time: "2026-10-28 09:00",
    tpl: "案件趋势报告",
    snapshot: "发案总量 v3 · 案件类型结构 v3",
    check: "warn",
    out: "案件趋势_2026-10.docx"
  },
  {
    time: "2026-10-26 09:00",
    tpl: "区域治安周报",
    snapshot: "治安案件受理量 v2 · 区域分布 v3",
    check: "pass",
    out: "治安周报_2026W43.docx"
  },
  {
    time: "2026-10-25 09:00",
    tpl: "数据概览报告",
    snapshot: "发案总量 v3 · 缺分项指标",
    check: "pass",
    out: "数据概览_2026-10.docx"
  }
];

const PLANS = [
  {
    name: "支队周报 · 区域治安",
    tpl: "区域治安周报",
    cycle: "每周一 09:00",
    next: "11月2日（周一）09:00",
    to: "6 位收件人",
    state: "运行中"
  },
  {
    name: "月度案情分析",
    tpl: "案件类型结构分析",
    cycle: "每月 1 号 09:00",
    next: "11月1日（周日）09:00",
    to: "4 位收件人",
    state: "运行中"
  },
  {
    name: "数据治理月报",
    tpl: "数据质量巡检",
    cycle: "每月 1 号 10:00",
    next: "11月1日（周日）10:00",
    to: "2 位收件人",
    state: "已暂停"
  }
];

const PREVIEW_ROWS = [
  { area: "临江街道", v: 412, yoy: "+6.2%" },
  { area: "云和街道", v: 356, yoy: "+2.8%" },
  { area: "白石镇", v: 291, yoy: "−1.4%" }
];

Object.assign(window, { METRICS, TEMPLATES, RUNS, PLANS, PREVIEW_ROWS });
