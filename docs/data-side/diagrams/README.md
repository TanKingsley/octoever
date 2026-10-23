# 图册（渲染用）

> ⚠️ 本页是**渲染副本**，内容与同目录的 `.mmd` 源文件一致；有冲突以 `.mmd` 为准。
> 所有图均为**设计图（逻辑架构）**，不是实测血缘图。

## 01 总体架构

```mermaid
flowchart TB
  subgraph DATA["数据层 · 客户现有"]
    D1["业务库<br/>MySQL / PostgreSQL / Oracle"]
    D2["数仓 / 主题库"]
    D3["文档 / 表格"]
  end

  subgraph EXT["集成层 · 外部实施，非本平台范围"]
    E1["抽取 / 清洗 / 转换<br/>SeaTunnel · DataX"]
    E2["调度与依赖编排<br/>DolphinScheduler"]
  end

  subgraph ACCESS["接入层 · 本平台"]
    A1["连接器<br/>连接池 / 连通测试"]
    A2["元数据内省<br/>表 / 字段 / 主键 / 外键"]
    A3["表范围白名单"]
  end

  subgraph GOV["治理层 · 本平台"]
    G1["数据地图"]
    G2["分级标签"]
    G3["指标口径<br/>负责人 / 版本"]
    G4["术语 / 别名 / 表关联"]
    G5["数据体检"]
  end

  subgraph SVC["服务层 · 本平台"]
    S1["智能问数"]
    S2["看板 / 报表"]
    S3["问题库 / 收藏"]
    S4["REST API / MCP"]
    S5["多格式导出"]
  end

  subgraph SEC["安全与合规 · 横切"]
    C1["认证 / 五级角色"]
    C2["表级范围"]
    C3["行级权限（规划）"]
    C4["出口脱敏"]
    C5["审计日志"]
  end

  subgraph OBS["观测与运营 · 横切"]
    O1["效果评估闭环"]
    O2["标注队列"]
    O3["运维大盘 / 告警"]
    O4["成本核算"]
  end

  D1 --> E1
  D2 --> E1
  D3 --> E1
  E2 --> E1
  E1 --> A1
  D1 --> A1

  A1 --> A2
  A2 --> A3
  A2 --> G1
  A3 --> G1

  G1 --> G2
  G1 --> G3
  G1 --> G4
  G1 --> G5

  G2 --> S1
  G3 --> S1
  G4 --> S1
  S1 --> S2
  S1 --> S3
  S1 --> S4
  S2 --> S5

  C1 --> C2
  C2 --> C3
  C3 --> C4
  C4 --> C5
  C5 --> S1

  S1 --> O1
  O1 --> O2
  S2 --> O3
  S1 --> O4
  O2 --> G4

  style EXT fill:#fff8e1,stroke:#c9a227,stroke-width:2px,stroke-dasharray: 6 4
  style SEC fill:#f3f4f6,stroke:#9ca3af
  style OBS fill:#f3f4f6,stroke:#9ca3af
```

## 02 数据流转

```mermaid
flowchart LR
  subgraph SRC["源系统 · 客户现有"]
    S1["业务库"]
    S2["数仓 / 主题库"]
  end

  subgraph EXT["外部 ETL · 客户或第三方"]
    T1["抽取 · 清洗 · 转换"]
    T2["调度与依赖"]
  end

  subgraph PLAT["本平台"]
    P1["结果库 / 结果表<br/>只读账号接入"]
    P2["元数据内省<br/>表 / 字段 / 主键 / 外键"]
    P3["语义层<br/>术语 / 指标 / 关联"]
    P4["检索与生成<br/>召回表结构 + 相似问法"]
    P5["静态校验<br/>只读 / 方言 / 危险关键字"]
    P6["执行<br/>行数上限 + 超时"]
    P7["出口脱敏"]
    P8["审计与历史"]
  end

  U["业务用户"]

  S1 --> T1
  S2 --> T1
  T2 --> T1
  T1 --> P1
  P1 --> P2
  P2 --> P3
  U --> P3
  P3 --> P4
  P4 --> P5
  P5 --> P6
  P6 --> P7
  P7 --> U
  P6 --> P8

  style EXT fill:#fff8e1,stroke:#c9a227,stroke-width:2px,stroke-dasharray: 6 4
```

## 03 数据治理闭环

```mermaid
flowchart TB
  subgraph BUILD["建设"]
    B1["自动采集元数据<br/>表 / 字段 / 主键 / 外键"]
    B2["补业务语义<br/>术语 / 指标 / 表关联"]
    B3["打分级标签<br/>公开 / 内部 / 敏感 / 核心"]
    B4["配置脱敏规则<br/>与分级分文件维护"]
  end

  subgraph USE["使用"]
    U1["进入问数上下文"]
    U2["生成 SQL 并执行"]
    U3["产出问答与结果"]
  end

  subgraph LEARN["评估与改进"]
    L1["评估集回放<br/>固定身份 / 关闭学习效应"]
    L2["标注队列<br/>人工判定"]
    L3["发现问题<br/>口径错 / 值匹配错 / 表选错"]
  end

  subgraph FIX["回填"]
    F1["修正指标口径"]
    F2["补术语与别名"]
    F3["补枚举值与字段描述（规划）"]
    F4["调整表关联"]
  end

  B1 --> B2
  B2 --> B3
  B3 --> B4
  B2 --> U1
  U1 --> U2
  U2 --> U3
  U3 --> L1
  L1 --> L2
  L2 --> L3
  L3 --> F1
  L3 --> F2
  L3 --> F3
  L3 --> F4
  F1 --> U1
  F2 --> U1
  F3 --> U1
  F4 --> U1
```

## 04 权限与安全边界

```mermaid
flowchart LR
  U["用户请求"] --> G1{"认证通过"}
  G1 -- 否 --> R1["401 / 跳转登录"]
  G1 -- 是 --> G2{"角色级别够"}
  G2 -- 否 --> R2["403 权限不足"]
  G2 -- 是 --> G3{"表在可见范围"}
  G3 -- 否 --> R3["拒绝并说明表不可见"]
  G3 -- 是 --> G4{"行级策略命中<br/>（规划）"}
  G4 -- 否 --> R4["403 无数据范围<br/>（规划）"]
  G4 -- 是 --> SQL["生成 SQL 并注入行谓词<br/>（规划）"]
  SQL --> G5{"只读 / 行数上限 / 超时"}
  G5 -- 否 --> R5["拒绝并给出可读原因"]
  G5 -- 是 --> EXE["执行"]
  EXE --> MASK["出口脱敏<br/>按列规则遮罩"]
  MASK --> AUD["审计<br/>用户 / 动作 / 命中列"]
  AUD --> OUT["返回结果"]

  style G4 stroke-dasharray: 6 4,stroke:#c9a227,fill:#fff8e1
  style R4 stroke-dasharray: 6 4,stroke:#c9a227,fill:#fff8e1
  style SQL stroke-dasharray: 6 4,stroke:#c9a227,fill:#fff8e1
```

## 05 问数调用时序

```mermaid
sequenceDiagram
    autonumber
    participant U as 业务用户
    participant F as 前端
    participant P as 问数管线
    participant C as 语义缓存
    participant L as 大模型
    participant V as SQL 校验器
    participant X as 执行器
    participant M as 脱敏与审计

    U->>F: 输入问题
    F->>P: 提问请求
    P->>C: 查找相似问法
    alt 命中缓存
        C-->>P: 历史 SQL 与结果
    else 未命中
        P->>L: 召回的表结构 + 相似问法 + 问题
        L-->>P: 候选 SQL
        P->>V: 只读 / 方言 / 危险关键字
        V-->>P: 通过，或返回纠错建议
        P->>C: 写入缓存（存原始 SQL）
    end
    P->>P: 行级权限注入（规划）
    P->>X: 执行 SQL（行数上限 + 超时）
    X-->>P: 结果集
    P->>M: 出口脱敏 + 审计
    M-->>F: 表格 / 图表 / 解读
    F-->>U: 展示结果
```

## 06 实施路线

```mermaid
flowchart LR
  subgraph EXT["并行外部线 · 不阻塞本平台"]
    X1["客户 ETL 建设"]
    X2["网络与安全审批"]
  end

  P0["P0 接入<br/>数据源 / 元数据 / 表范围"] --> P1["P1 治理<br/>术语 / 指标 / 分级"]
  P1 --> P2["P2 服务<br/>问数 / 看板 / 问题库"]
  P2 --> P3["P3 安全<br/>行级权限 / 成本防护 / 审计"]
  P2 --> P4["P4 运营<br/>评估 / 标注 / 大盘"]

  X1 -.-> P0
  X2 -.-> P0

  style EXT fill:#fff8e1,stroke:#c9a227,stroke-width:2px,stroke-dasharray: 6 4
```
