/* ============================================================
   金融行业包 —— 模拟数据（演示用，接入真实接口后替换）
   ============================================================ */
window.PACK.data = {
  kpi: [
    { label: "今日异常交易", value: "3,421", delta: "+12.4% 较昨日", dir: "up" },
    { label: "疑似洗钱链路", value: 37, delta: "4 条高置信", dir: "up" },
    { label: "待核团伙", value: 12, delta: "3 个新增", dir: "up" },
    { label: "涉案资金冻结", value: "¥1,864万", delta: "本月累计", dir: "flat" }
  ],

  trend: {
    labels: ["11-17", "11-18", "11-19", "11-20", "11-21", "11-22", "11-23"],
    series: [
      { name: "异常交易", data: [88, 102, 95, 121, 110, 118, 126] },
      { name: "命中链路", data: [4, 6, 5, 8, 6, 7, 9] },
      { name: "移送线索", data: [2, 3, 2, 4, 3, 3, 5] }
    ]
  },

  typeDist: [
    { name: "快进快出", v: 38, tag: "hot" },
    { name: "分散转入集中转出", v: 26, tag: "blue" },
    { name: "夜间集中小额", v: 19, tag: "green" },
    { name: "对公私户混用", v: 17, tag: "" }
  ],

  district: [
    { name: "对公账户", count: 312, repeat: 21 },
    { name: "个人账户", count: 268, repeat: 15 },
    { name: "第三方支付", count: 241, repeat: 12 },
    { name: "跨境通道", count: 127, repeat: 8 }
  ],

  alerts: [
    { t: "账户 6228***12 与 6228***77 资金汇聚", d: "资金链分析 · 疑似洗钱通道", time: "14:32", tag: "hot" },
    { t: "POS 交易 18 笔夜间集中小额", d: "团伙特征匹配度 0.82", time: "13:55", tag: "red" },
    { t: "对公账户 33**** 快进快出 23 笔", d: "单日转入转出 · 疑似过渡账户", time: "13:40", tag: "blue" },
    { t: "跨境通道 3 笔大额拆分", d: "拆分为 5 万以下 · 规避报送", time: "12:47", tag: "amber" }
  ],

  sources: [
    { name: "核心交易流水", vol: "3.2 亿条", ok: true },
    { name: "反洗钱监测系统", vol: "实时接入", ok: true },
    { name: "对公账户信息", vol: "486 万条", ok: true },
    { name: "第三方支付数据", vol: "实时接入", ok: true },
    { name: "跨境交易报送", vol: "实时接入", ok: true },
    { name: "外部互联网数据", vol: "—", ok: false }
  ],

  evidence: [
    { t: "账户 6228***12 快进快出", d: "单日 23 笔 · 金额 3-8 万", sel: false },
    { t: "账户 6228***77 汇聚收款", d: "关联 5 个上游账户", sel: false },
    { t: "对公账户 33**** 过渡", d: "转入即转出 · 留存 <1h", sel: false },
    { t: "POS 终端 M-8821 夜间交易", d: "18 笔集中小额", sel: false },
    { t: "跨境通道 3 笔拆分", d: "单笔 <5 万 · 规避报送", sel: false }
  ],

  graph: {
    nodes: [
      { id: "n1", label: "卡 A", color: "#2f5d8a", x: 100, y: 180 },
      { id: "n2", label: "卡 B", color: "#2f5d8a", x: 240, y: 100 },
      { id: "n3", label: "卡 C", color: "#2f5d8a", x: 380, y: 140 },
      { id: "n4", label: "对公 D", color: "#7a5d3d", r: 24, x: 520, y: 100 },
      { id: "n5", label: "卡 E", color: "#2f5d8a", x: 280, y: 260 },
      { id: "n6", label: "POS 终端", color: "#a97b2b", x: 420, y: 260 },
      { id: "n7", label: "跨境通道", color: "#b3541e", r: 26, x: 580, y: 220 }
    ],
    links: [
      { s: "n1", t: "n2", w: 3 },
      { s: "n2", t: "n3", w: 3 },
      { s: "n3", t: "n4", w: 2 },
      { s: "n5", t: "n2", w: 2 },
      { s: "n5", t: "n6", w: 1 },
      { s: "n4", t: "n7", w: 2 },
      { s: "n6", t: "n7", w: 1 }
    ]
  },

  timeline: [
    { when: "11-23 01:30", what: "卡 A → 卡 B 转入 ¥38,000" },
    { when: "11-23 01:44", what: "卡 B → 卡 C 转出 ¥35,000" },
    { when: "11-23 02:02", what: "卡 C → 对公 D 转入 ¥33,000" },
    { when: "11-23 02:18", what: "卡 E → 卡 B 转入 ¥12,000" },
    { when: "11-23 02:40", what: "对公 D → 跨境通道 ¥48,000" }
  ],

  chains: [
    { name: "链路 F-003 快进快出洗钱", sim: 0.85, count: 9, dims: [["特征","快进快出"],["时段","夜间"],["金额","3-8 万"],["层级","3 层"]], status: "待确认", conf: 0.85 },
    { name: "链路 F-001 团伙信用卡套现", sim: 0.78, count: 6, dims: [["特征","POS 集中"],["时段","夜间"],["金额","小额多次"],["层级","2 层"]], status: "已确认", conf: 0.78 }
  ],
  chainMembers: [
    { id: "T001", time: "11-23 01:30", from: "卡 A", to: "卡 B", amt: "¥38,000", sim: 0.93 },
    { id: "T002", time: "11-23 01:44", from: "卡 B", to: "卡 C", amt: "¥35,000", sim: 0.91 },
    { id: "T003", time: "11-23 02:02", from: "卡 C", to: "对公 D", amt: "¥33,000", sim: 0.88 },
    { id: "T004", time: "11-23 02:18", from: "卡 E", to: "卡 B", amt: "¥12,000", sim: 0.84 },
    { id: "T005", time: "11-23 02:40", from: "对公 D", to: "跨境通道", amt: "¥48,000", sim: 0.79 }
  ],
  chainWeights: [
    { name: "资金流速", pct: 35 },
    { name: "时段特征", pct: 25 },
    { name: "金额分档", pct: 20 },
    { name: "层级深度", pct: 20 }
  ],

  accounts: [
    { name: "6228***12", risk: 87, tag: "red", crimes: "快进快出×23", hits: "链路 F-003 命中", cases: "关联 9 节点" },
    { name: "6228***77", risk: 74, tag: "amber", crimes: "汇聚收款×5", hits: "链路 F-003 命中", cases: "关联 7 节点" },
    { name: "对公 33****", risk: 68, tag: "amber", crimes: "过渡账户特征", hits: "留存 <1h", cases: "关联 5 节点" },
    { name: "POS M-8821", risk: 52, tag: "green", crimes: "夜间集中小额", hits: "链路 F-001 命中", cases: "观察" }
  ],
  controlMeasures: ["账户冻结", "交易限额", "资金流向监测", "商户关停"],

  reports: [
    { title: "资金链路 F-003 洗钱风险研判", type: "洗钱", time: "11-23 10:20", stat: "结论：移送经侦 · 置信度 0.85" },
    { title: "POS 夜间集中交易团伙识别", type: "套现", time: "11-22 16:40", stat: "结论：涉及 6 账户 · 建议商户关停" },
    { title: "跨境通道拆分报送专项", type: "跨境", time: "11-21 17:30", stat: "结论：3 笔拆分规避报送 · 已移送" }
  ]
};
