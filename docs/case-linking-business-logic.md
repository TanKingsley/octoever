# ni j d d串并案业务逻辑总览（当前 v6）

> 状态：**2026-11-30，按 HEAD 代码整理**。本文说明「今天实际怎么跑」，不是新设计稿。
> 上游设计：`docs/investigation-engine-backend-design.md`（S1~S8）·
> `docs/case-similarity-model-layers.md`（三层模型与差距）·
> `docs/entity-graph-roadmap.md`（E6 与演化线）。
> 🔴 演示库是**合成数据**；文中 P/R/簇数只用于相对比较，⛔ 不能当真实效果对外报。

---

## 0. 一句话

串并案是**两条并行的线**：

| 线 | 回答什么 | 确定性 | 产出 | 界面 |
|---|---|---|---|---|
| **E6 身份共用** | 这些案件是否共用同一个号码 / 账户 / 设备 / 银行卡 | 确定性 | 身份簇 | 研判图谱 |
| **S 线 特征相似** | 这些案件在时间 / 空间 / 手法 / 文本 / 金额 / 画像 / 动作上像不像 | 概率候选 | 相似候选簇 | 重复警情与串并 |

两条线**刻意不合并**：身份共用是硬事实；特征相似只是候选，必须人工确认。

---

## 1. 业务角色

| 角色 | 看什么 | 能做什么 |
|---|---|---|
| **研判员** | 重复警情与串并、研判图谱 | 确认并案 / 排除 / 转待核；看依据与成员明细 |
| **运营 / 管理员** | 研判总览、驾驶舱、自动研判、全库挖掘设置 | 开/关相似度、设置定时挖掘、看运行台账与失败归因 |

当前产品壳挂在 `agent` 模块门下（`require_module("agent")`），但端点已独立放在
`api/routes_investigation.py`，为将来单卖留了缝。

### 当前能否脱离 `agent` 模块？

**引擎层可以，模块层还不行。**

| 层 | 现状 | 能否直接脱离 |
|---|---|---|
| `entity_graph/` 引擎 | 不 import `agent`；纯函数 + FastAPI 路由 | ✅ 可以 |
| 前端壳 `/investigation` | 独立静态壳，无构建、无 Vue 依赖 | ✅ 可以 |
| `/api/v1/investigation/*` | 逐端点挂 `require_module("agent")` | ❌ 需换闸门 |
| `/api/v1/entity-graph/*` | 同样挂 `require_module("agent")`；智能调度与研判壳**共用** | ❌ 需「agent 或 investigation」复合闸门，或保持归 agent |
| `/api/v1/reports/*` | 报表屏与智能调度共用，归 agent | ❌ 同上 |
| 模块注册表 | `MODULE_TYPES` / `MODULE_LABELS` / `MODULE_ROUTES` 只有 4 个模块 | ❌ 需新增 `investigation` |
| 门户导航 | `app.js` 用 `featureOn('agent')` 显示 `/investigation` | ❌ 需换成新模块键 |
| 用户中心能力开关 | `user.html::spModules` 硬编码 4 项 | ❌ 需加第 5 项 |
| 成本口径 | 研判调用 `cost_label="investigation"`，但 `RECORD_TYPES` 无此项，默认可能落 `nl2sql` | ❌ 需确认并补第五个 record type / 成本卡 |

**结论**：

- **最小拆法**：只把 `/api/v1/investigation` 换成新模块；`entity-graph` 与 `reports` 仍归
  agent ⇒ 研判壳仍**依赖 agent 才能用**，不算真正单卖。
- **完整拆法**：新增 `investigation` 模块 + 复合闸门（`agent` 或 `investigation`）+
  前端导航/开关 + 成本口径 + 模块路由覆盖测试 + 文档。约 1~2 人日，改动面比看起来大。

⛔ 不要只把 `require_module("agent")` 全局替换成 `investigation`：智能调度里的
「研判图谱 / 报告」页会一起 403，`tests/test_module_routes_coverage.py` 也会红。

**完整拆法已登记为待办**：[`docs/pending-worklist.md`](pending-worklist.md) §3.10
（4 批：模块注册表 + 复合闸门 / 成本口径 / 前端入口 / 验收矩阵）。
本项**不急着做**，当前保持 agent 门下。

---

## 2. 触发方式

| 方式 | 场景 | 数据范围 |
|---|---|---|
| **手动「立即挖掘」** | 串并屏主入口，不需要先有线索 | 全库 / 最近 N 天 |
| **定时全库挖掘** | 设置窗里的 cron | 计划配置的最近 N 天（0 = 不限） |
| **研判运行侧车** | 一次研判顺带算相似度 | 本次研判的时间范围 |
| **agent 工具** | 对话里触发研判 | 受 `agent_tool_entity_graph_timeout` 约束 |

全库挖掘的执行身份 = **第一次打开开关的人**；此人离开空间后自动停用，
⛔ 不会改用系统身份继续扫。

---

## 3. S 线完整数据流

```text
案件表（ACL / RLS / 列权限）
  └─ 取数（时间窗 / 上限 800 / 必需列 case_id + happen_time）
      └─ 结构化特征
          └─ LLM 增强
              ├─ 动作指纹（默认开，预算 800，并发 5，上限 20）
              └─ S3 隐性特征（默认关，并入手法词）
                  └─ 硬门 eligible()
                      └─ 逐维打分（absent 重归一）
                          └─ 场景子类型权重（v6：默认 .18 / copycat .20）
                              └─ eps 过滤 + 每案 top-k=5
                                  └─ 确定性受约束 DBSCAN
                                      └─ 候选簇 + 瘦身快照
                                          └─ 人工处置
                                              └─ 决策 + 案例知识草稿
```

### 3.1 取数

> 🔴 **2026-12-01 解耦**：图谱查询的 `done` **不再**挂 S5 相似度。图谱只回答
> 「这次线索连出了什么」；全库串并由 `similarity_mine` 的定时/「立即挖掘」独立触发。
> 平台开关 `entity_graph_similarity` 已删除；旧的租户 `entity_graph.similarity`
> 覆盖也不再读取。全库挖掘的开关在 `similarity_mine` 自己的配置里。

- 表：领域包声明的 `case_table`（公安包为 `case_info`）；
- 必需列：`case_id`、`happen_time`，缺任一 ⇒ 整块降级；
- 文本来源（COALESCE）：
  `case_report.report_content` → `case_victim.victim_desc` → `case_info.case_summary`；
- 画像：`case_victim.age/gender`、`case_info.victim_count/suspect_count`；
- 角色：`case_suspect.suspect_role`，按 `case_id IN (...)` 分批 500 二次查询；
- 场景：`case_info.scene_type`（v6）；
- 上限：`entity_graph_similarity_max_cases`（默认 800）；超出 ⇒ **整块降级，不采样**；
- 返回簇上限：`entity_graph_similarity_max_clusters`（默认 **100**；**0 = 不限**）；
  超过时按簇规模排序截断，`truncated` 如实下发，界面显示「另有 N 组未显示」；
- 读表经过现有 `run_step` 闸门（ACL / RLS / 列权限），⛔ 不绕过执行器。

### 3.2 特征

| 特征 | 用途 |
|---|---|
| `case_type` | 硬门：必须相同 |
| 区县 / 街道 / 经纬度 | 空间硬门 + 空间打分 |
| `happen_time` | 时间硬门 + 时间打分 |
| `amount` | 金额维 |
| 文本 | embedding 余弦，失败退 bigram |
| `method_tokens` | 手法词 Jaccard |
| 受害人年龄 / 性别 / 人数 | `target` 维 |
| 嫌疑人角色 / 人数 | `actor` 维 |
| `scene_type` | v6 子类型场景 |
| `action_codes` | v6 动作指纹 |

**文本模式**：优先 BGE embedding；失败 / 未配置 ⇒ bigram；载荷如实回报 `text_mode`。

### 3.3 LLM 增强

**动作指纹（v6，默认开）**

- 只抽「骗子要求受害人做的动作」（有序）+ 关键话术短语 + 原文逐字 evidence；
- 动作码封闭枚举：下载 APP / 填写资料 / 屏幕共享 / 验证账户 / 交解冻费 /
  交会员费 / 交保证金 / 刷流水 / 转账 / 借款 / 投资 / 提现失败 / 拉黑 / 威胁 /
  伪造文书 / 其他；
- 配置：
  - `entity_graph_similarity_action` 默认 **true**；
  - `entity_graph_similarity_action_max_cases` 默认 **800**；
  - `entity_graph_similarity_action_concurrency` 默认 **5**（1~20）；
- 失败 / 超预算 / 关闭 ⇒ 动作维 **absent**，⛔ 当 0 分；串并照常跑；
- 抽取结果：进程内 LRU + `data/{tenant}/entity_graph_action_cache.json` 磁盘缓存。
  - 键含租户 / 数据源 / 模型 / 提示词版本 / 案件文本哈希；正文或口径一变就换键。
  - 磁盘只存动作码与标签，⛔ 不存 evidence / 原文；批量结束一次原子写回。
  - ⚠️ **当前是单机文件缓存，适合单进程部署**。真实生产如果是多副本 / 多 worker，
    应迁到元库表（唯一键 = 租户 + 文本哈希 + 模型 + 提示词版本）或 Redis；
    ⛔ 文件版不作为生产最终形态，只作为当前单机的成本兜底。
- 动作短语只作证据，**不进分数**。

**S3 隐性特征（默认关）**

- 抽话术 / 渠道 / 工具 / 施压 / 脱身 / 目标 / 节奏；
- 结果**并入手法词**，不是独立维；
- `entity_graph_similarity_implicit` 默认 false，预算 200。

### 3.4 硬门 `eligible()`

一对案件必须同时满足：

1. 不是同一案件；
2. `case_type` 相同（或落到**同一 B1 语义类型组**）；
   - 🆕 B0 类型治理 + B1-1 类型组已接：有快照且 `governance_version` 一致时，
     `eligible()` 与预分组共用 `case_type_key`；没有快照/版本过期 ⇒ **原始码严格相等**。
     见 [`case-type-governance-design.md`](case-type-governance-design.md)。
3. 案发时间差 ≤ `max_days`（默认 180 天；**空间级可配，0 = 不限**）；
4. 空间（空间级 `space_mode` 可配）：
   - `radius`（默认）：两侧都有经纬度 ⇒ 球面距离 ≤ `space_km`（默认 3km）；
     缺坐标 ⇒ 降级同区县；区县也缺 ⇒ 排除；
   - `district`：只按区县，忽略坐标；
   - `off`：不做空间门。

缺字段一律 fail-closed。硬门在打分之前，**不占权重**。

### 3.5 逐维打分

| 维度 | 口径 | 缺失 |
|---|---|---|
| `time` | `0.6·exp(-天差/14) + 0.4·exp(-(时段差/6)²)` | 硬门排除 |
| `space` | 同区县 1 / 同市 0.5 / 否则 0；同街道只进解释 | 0 |
| `method` | 手法词 Jaccard；两边都空且同类型 0.5；单边空 0 | 0 |
| `text` | embedding 余弦；无向量时 bigram | 0 |
| `amount` | `exp(-|log10(a/b)|)` | **absent** |
| `target` | 年龄衰减 .5 + 性别 .3 + 受害人数档 .2；覆盖率 <50% | **absent** |
| `actor` | 角色 Jaccard .6 + 人数档 .4；角色取不到 | **absent** |
| `action` | 动作集合 Jaccard .65 + 序列编辑距离 .35 | **absent** |

> 🆕 **v7 人员槽**：v7 的 `actor` 改走 `actor_slot_score`（单案可算的嫌疑人
> 个体/结构特征：年龄、性别、人数档、前科、籍贯、职业、行业、工作状态、家庭状态），
> **角色构成移出输入侧**。每项子信号有数据才参与；总覆盖率 <50% ⇒ 整槽 `absent`。
> v6 的 `actor` 仍是角色 Jaccard .6 + 人数档 .4，**逐字节不变**。

**🔴 absent ≠ 0**

- 该维不参与分母，权重在剩余维重新归一；
- 载荷保留 `score: null`、`absent`、`weight_used`；
- 台账与前端⛔ 把未知洗成 0 分。

### 3.6 权重与 v6 场景包

公安包 v6：

| 维度 | 默认权重 | copycat 场景 |
|---|---|---|
| time | .1476 | .144 |
| space | .08856 | .0864 |
| method | .1476 | .144 |
| text | .20664 | .2016 |
| amount | .0656 | .064 |
| target | .0984 | .096 |
| actor | .0656 | .064 |
| **action** | **.18** | **.20** |

- 场景匹配：`scene_type` 优先，`case_type` 兜底；都不中 ⇒ 默认权重；
- 场景只覆盖 `action_weight`，其余维等比缩放；
- `similarity_run` 对有场景包的包**按场景分组聚簇、再合并**；
- 组间不偷偷连边；跨子类型桥接留给后续逃生通道 / 转换映射。

当前演示约定：硬集 `970100~970119` 的 `scene_type = 9`（同家族 copycat），
对应 `ScenarioSpec(id="copycat", action_weight=.20)`。

### 3.7 边过滤与聚簇

- 边：`score ≥ eps`；
  - bigram：`eps = .70`
  - embedding：`eps = .80`
- 每案最多保留 **top-5** 条边；
- 稀疏图上做**确定性受约束 DBSCAN**（`min_pts=2`）；
- 不是 ST-DBSCAN，没有时空联合密度；没有 BallTree / GIS；
- 输出连通分量；不把噪声强行并簇。

### 3.8 簇载荷

每个簇包含：

- `id = sha1(排序后成员 id)[:8]`；
- `title`：从簇心案件原文截出的手法短语（不是模型总结）；
- `size`、`case_type`、`scenario`；
- `confidence`：簇内边均分；`min_edge` / `max_edge`；
- `cohesion = 1 - std/mean`；
- `verdict_coverage`：当前固定 0.0（未接人工判定覆盖率）；
- `evidence[]`：每维 score / weight / contribution / absent / coverage；
- `member_briefs`：成员时间 / 地点 / 手法 / 概要 / 与簇心相似度；
- `top_edges`：最强的前几条边。

⚠️ `confidence` 不是概率、没有校准；界面只能说「相似度 / 置信」，
⛔ 不能说「同一团伙」。

---

## 4. 人工处置

| 动作 | 语义 | 落库 |
|---|---|---|
| **确认串并** | 人工确认 | `entity_graph_cluster_decisions` 写 `confirmed` |
| **转待核** | 撤销判断 | **DELETE** 该簇决策行 |
| **排除重复** | 人工否定 | 写 `excluded` |
| **生成串并报告** | 未接出件 | 禁用态，⛔ 假按钮 |

决策键 = **簇 id（成员集合哈希）**：

- 成员一变，簇 id 就变；旧决策会成为孤儿；
- 决策行同时保存 `members`（S6 回测用）；
- 同簇重判 = 覆盖，不追加历史。

确认后旁路 S8a 案例知识：

- 确认 ⇒ 生成案例知识**草稿**（待人工审核入库）；
- 排除 ⇒ 撤下已有条目；
- 知识同步失败**不影响处置**（永不抛）。

---

## 5. 全库挖掘与快照

- 配置：`enabled` / `cron` / `recent_days` / `created_by`；
- 与定时研判共用分布式锁；
- 跑完写 `entity_graph_similarity_snapshots`，每租户只保留最近 **20 份**；
- `latest_similarity` 合并两个来源：
  1. 研判运行顺带算的 `done.similarity`；
  2. 全库挖掘快照。
- 三态严格区分：
  - `evaluated = null`：没跑；
  - `true`：跑成（0 组也是合法结论）；
  - `false`：降级，带原因码。

台账瘦身只留串并屏要画的键：

- 簇 id / label / 规模 / 置信 / 内聚 / 方法 / 辖区 / 时间跨度；
- 成员纯 id 数组 + 成员明细；
- 各维依据；参数；`action` 三态；`scenario`。

---

## 6. 界面业务

### 6.1 重复警情与串并

左栏：串并处置台账

- 统计条 / 筛选页签（全部 / 待处置 / 已确认 / 已排除）；
- 每张卡：标题（手法短语）/ 右上角相似度大数字 / 时间 + 辖区 /
  重点标签 / 建议药丸；
- 点卡换右栏，**左栏不跳回顶部**（只有换页签才回顶）。

右栏上卡：簇详情与处置

- 左：研判摘要三段（规模 / 时间 / 空间 / 为什么串并）；
- 右：相似度构成四组条：
  - **手法（含动作）** / 时空 / 目标 / 人员；
  - 六档深浅：50 / 70 / 75 / 80 / 85；
  - 同一色相只调不透明度；
  - 缺数据画虚线，⛔ 0% 条；
- 加权模型：一句人话权重说明 + ⓘ 悬停口径；
- 动作指纹未开 / 超预算 / 失败 / 未识别到动作会单独一行如实说明。

右栏下卡：簇内警情明细

- 真表格，表头可三态排序；
- 相似度为「—」的行沉底。

### 6.2 研判图谱

- 画的是 **E6 身份簇**与实体关系图；
- 图是会话级，不落库；
- 与串并屏的**特征相似簇不是同一种东西**，⛔ 混用。

---

## 7. 评估与学习

### 7.1 真值集

| 数据集 | 内容 |
|---|---|
| `demo_similarity_truth.json` | 通用 58 起：6 正组 + 2 桥接组 + 负例 |
| `demo_similarity_hard_truth.json` | 硬集 20 起：同 script/channel/tool、只有动作不同 |
| 画像 / 团伙结构真值 | target / actor 维的专项集 |

### 7.2 工具

| 脚本 | 回答 |
|---|---|
| `eval_case_clusters.py` | 传统基线 P/R、簇纯度 |
| `eval_coverage.py` | 覆盖率、AUC、best eps、簇长链 |
| `eval_s3_implicit_ab.py` | S3 开关 A/B |
| `eval_action_fingerprint.py` | 动作指纹 / action 权重 |
| `eval_weight_sweep.py` | method 权重扫描 |
| `eval_s6.py` | 离线权重/阈值回测 |

### 7.3 当前学习闭环

- 只有 S6 **离线回测**（`feedback.py`，`applied=False`）；
- ⛔ 不会自动改权重；
- 确认 / 排除可导出做回测；
- 规则草稿未做。

---

## 8. 当前已验证的关键数字（合成数据）

| 场景 | 模式 | 结果 |
|---|---|---|
| 通用 58 起 | bigram | P/R 1.0 |
| 通用 58 起 | embedding @ .80 | P/R 1.0 |
| 硬集 copycat | 全文 embedding @ .80 | P .444、2 个混合簇 |
| 硬集 copycat | action 维 @ .20 | P/R 1.0、0 混合簇 |
| 通用 58 起 | action @ .18 | P/R 1.0、0 混合簇 |

⇒ v6 用场景包把 `.18 / .20` 分开，避免单一全局权重的冲突。

---

## 9. 已知缺口

1. **硬门同类型**：跨类型特征相似没有入口；只有 E6 身份簇可跨类型。
2. **逃生通道未做**：共享号码 / 卡 / 设备不会豁免特征相似硬门。
3. **`min_coverage` 未做**：缺数据靠 absent 重归一，没有“至少 N 维参与”的下限。
4. **输出侧簇校验未做**：没有平均分下限 / 最长链限制；目前靠 DBSCAN 连通分量。
5. **簇 id 不稳定**：成员变化导致决策孤儿。
6. **无自动学习**：S6 只离线回测，`applied=False`。
7. **动作码封闭**：真实客户剧本要扩表并升 `SCHEMA_VERSION`。
8. **S4 LLM 精判未接线**；S3 默认关。
9. **全量动作抽取成本**：558 起约 6 分钟；agent 工具 150s 超时路径仍可能被截断。
   当前磁盘缓存只省**重复运行**；首次全库仍按案件数逐案调用。
10. **演示库跨案共享标识符≈0**：E6 / 资金链类演示要另造数据，
    ⛔ 不能拿当前演示库宣布有效。
11. **「生成串并报告」未接**：仓里没有从簇出报告的端点。
12. **硬门可配置化（时间窗 `0=不限` / 空间 `off` / 类型组 / 逃生通道）**：
    已登记 [`pending-worklist.md`](pending-worklist.md) §3.11，当前未实现；
    今天仍是 180 天 / 3km / 严格同类型。
13. **动作缓存落库待优化**：当前 `entity_graph_action_cache.json` 是单机文件缓存；
    生产多副本 / 多 worker 时应迁到元库表或 Redis（见 §3.3 备注），⛔ 不要直接
    把 `data/{tenant}/` 当共享缓存目录挂给多个实例。
13. **研判并发**：`entity_graph_max_parallel_steps` 已改默认 **5** / 上限 **20**；
    动作抽取并发也改成默认 **5** / 上限 **20**（2026-11-30 代码已改，待测试）。
    仍是“一次模型输出一批独立 step，批内 SQL 并发”，不是多路模型调用。

---

## 10. 代码地图

| 业务段 | 文件 |
|---|---|
| 取数 / 特征 / 编排 / 开关 | [`similarity_run.py`](../src/octoever/entity_graph/similarity_run.py) |
| 维度和打分 | [`similarity.py`](../src/octoever/entity_graph/similarity.py) |
| 特征提取 | [`similarity_features.py`](../src/octoever/entity_graph/similarity_features.py) |
| 硬门 / 候选边 / 簇载荷 | [`similarity_candidates.py`](../src/octoever/entity_graph/similarity_candidates.py) |
| 聚簇算法 | [`dbscan.py`](../src/octoever/entity_graph/dbscan.py) |
| 领域包 / 权重 / 场景包 | [`domain_pack.py`](../src/octoever/entity_graph/domain_pack.py) |
| 动作指纹 | [`action_features.py`](../src/octoever/entity_graph/action_features.py) |
| S3 隐性特征 | [`implicit_features.py`](../src/octoever/entity_graph/implicit_features.py) |
| E6 身份簇 | [`cluster.py`](../src/octoever/entity_graph/cluster.py) |
| 全库挖掘 | [`similarity_mine.py`](../src/octoever/entity_graph/similarity_mine.py) |
| 台账 / 快照 / 瘦身 | [`entity_graph_run_store.py`](../src/octoever/utils/entity_graph_run_store.py) |
| 处置端点 | [`routes_investigation.py`](../src/octoever/api/routes_investigation.py) |
| 类型治理（B0-1） | [`case_type_governance_store.py`](../src/octoever/utils/case_type_governance_store.py) |
| 语义类型组（B1-1） | [`type_groups.py`](../src/octoever/entity_graph/type_groups.py) · [`case_type_group_store.py`](../src/octoever/utils/case_type_group_store.py) |
| 硬门配置（时间/空间） | [`investigation_gate_store.py`](../src/octoever/utils/investigation_gate_store.py) |
| 串并屏 | [`live.js`](../src/octoever/static/investigation-dist/packs/police/live.js) |

---

## 11. 端到端例子（copycat）

1. `970100~970103`（贷款 A：解冻费 → 保证金）与
   `970104~970107`（贷款 B：会员费 → 解冻）进入 S 线；
2. 均满足硬门：同 `case_type=5`、同区县、时间差 <180 天；
3. 文本 embedding 分高，单看全文会把 A/B 并在一起；
4. 动作指纹抽出不同动作码：
   - A：`download_app → register → pay_unfreeze → pay_deposit`
   - B：`download_app → register → pay_member → pay_unfreeze`
5. 这批案件 `scene_type=9` ⇒ copycat 场景，`action=.20`；
6. A 组内、B 组内各自成簇，A–B 硬负例被压到 eps 以下；
7. 研判员在串并屏确认 / 排除；确认写决策 + 案例知识草稿；
8. 快照保留最近 20 份，台账可按簇 id 回看。

---

## 12. 术语

| 术语 | 含义 |
|---|---|
| **硬门** | 打分前的候选过滤：同类型 / 时间窗 / 空间邻域 |
| **eps** | 边阈值；bigram .70 / embedding .80 |
| **absent** | 该维缺数据，不参与分母；≠ 0 分 |
| **场景 / 子类型包** | 按 `scene_type` / `case_type` 覆盖权重；当前只覆盖 action |
| **copycat** | 同 script/channel/tool、只有指令动作不同的复制型案件 |
| **E6** | 身份共用串并（号码/账户/设备/卡） |
| **S 线** | 特征相似串并（时间/空间/手法/文本/金额/画像/动作） |
| **快照** | 全库挖掘或研判运行落下的瘦身结果，每租户 20 份 |
| **转待核** | 删除该簇决策行，回到待确认 |

---

> 本文只描述当前实现；`min_coverage` / 逃生通道 / 簇凝聚校验 / 自动学习等仍在设计稿里，
> 不要按本文误以为已生效。
