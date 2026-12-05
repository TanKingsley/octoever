# 公安版接线映射表

> 状态：**清单，未改代码**。
> 对象：`frontend/智能研判平台前端源码 (1)/packs/police/data.js`（11 个数据键）
> 对照：本仓现有端点与指标执行器。
> 视觉已定：以该源码的 `framework/framework.css` 为底（深色侧栏 + 锈红），
> 只从《港口研判前端设计文档》取**排版规则**（口径脚注、四态含 `stale`、等宽数字、编号体系），不取配色。

## 0. 结论：11 个键 = 2 现成 + 1 只有一半 + 4 走指标 + 4 没有

> 2026-11-28 订正：`clusters` 从「现成」降为「只有一半」——候选簇不落库、没有读端点。

|  verdict | 键 | 一句话 |
|---|---|---|
| ✅ 现成 | `graph` `reports` | 端点就在，形状也基本对得上 |
| 🟡 只有一半 | `clusters` | 人工决策现成；**候选簇不落库、无读端点**（见 §1.10） |
| 🟡 走指标 | `kpi`（其中 2 项）`trend`（其中 2 条）`typeDist` `district` | 指标执行器现成，**但要先定义口径** |
| 🟡 部分 | `persons` `controlMeasures` `timeline` | **批 1~3 已落**人员主索引、风险信号、站内布控规则/命中；外部布控措施、卡口/基站触网事件仍缺；`timeline` 语义不同 |

⇒ 第一版：**8 项接真数据**（2026-11-28：`sources` 也接上了心跳读面）；`alerts` 退一步展示**运行台账**（标题已改实话）；其余空三态。
这正好是壳设计的验收形态（空包/半包仍有形、说得出原因），也不会出现"演示时一按就露馅"。

## 1. 逐键映射

### 1.1 `kpi`（4 张卡）

| 卡 | 今天 | 落点 | 缺什么 |
|---|---|---|---|
| 今日有效警情 | 🟡 | 语义指标（`routes_metrics.py:542 /query`）+ `time_column` | 需要一个"今日警情数"指标定义 |
| 重复警情 286（22.9%） | 🔴 口径 | 同左 | **"重复"没有定义**：同地点同手法 N 天内？还是相似簇覆盖？必须先拍口径 |
| 待串并簇 17 | 🔴 **没有读端点** | 人工态：`/investigation/clusters/decisions` | 🔴 **订正（2026-11-28 实测）**：候选簇**不落库、没有读端点**，它随 `/entity-graph/query` 的 SSE 结束帧 `done.clusters[]` 下发。⚠️ `/entity-graph/merges` **不是**候选簇，是**实体归一**候选（节点对 + rule）。⇒ 这个卡要么留空态，要么改成「已处置 N 个簇」 |
| 重点人员触网 23 | 🔴 | `/investigation/personnel`（人员主索引） | 有人员档案，**没有**卡口/基站触网事件 ⇒ “触网”仍不能算 |

⚠️ 别拿 `/investigation/overview` 当这屏的数据源：它是**运行台账**聚合
（`routes_investigation.py:65` 的 docstring 写得很清楚），回答"跑得好不好"，不是"今天有多少警情"。

### 1.2 `trend`（7 日三条线）

| 线 | 今天 | 落点 |
|---|---|---|
| 警情 | 🟡 | 指标按日聚合（`time_column` + `range_window`） |
| 重复警情 | 🔴 口径 | 同上，先定"重复" |
| 串并成案 | 🟡 | 人工决策的时间戳按日计数（`/investigation/clusters/decisions`）；**注意"确认并案"才是成案，"待核"不算** |

### 1.3 `typeDist`（警情类型构成）

🟡 **指标 `group_by`** —— 语义层已有 `case_type_dict`（十类），口径现成。
⚠️ 百分比必须**最大余数法**取整并断言合计 = 100（原型里 34+28+16+22 是 100，别让真数据出现 101%）。

### 1.4 `district`（辖区警情与重复占比）

✅ **已落（2026-11-28，见 `pending-browser-verification.md` #522）**：
`GET /api/v1/stats/bigscreen/geo?source=case` 按 `case_info.crime_address`（**案发地**）归并，
区县名单来自地图包（默认杭州 3301），匹配不上一律单列 `unmatched`（并进百分比分母），
`unknown_districts` 只报不吞。
🔴 与大屏那张「受害人地域分布」**不是同一列**（那边 `case_victim.address` = 常住地），
两组数字不可互相解释 —— 两处都写了这句话。
⚠️「重复占比」仍然**没有定义**（口径未拍），屏上不画。

### 1.5 `alerts`（预警流）

🔴 **今天没有**。仓里的研判是"跑一次出一张会话级图"，**线索/预警不落库**
（`utils/entity_graph_cluster_store.py` 抬头：只落人的决策，⛔ 不落图）。
⇒ 这一块要真跑，必须先有 `investigation_clues` 表（见 `port-pack-wiring.md` §5）。
✅ **已落「退一步」形态（2026-11-28，#525）**：这一栏改成「最近研判运行」，
读 `GET /api/v1/investigation/overview`（问句 / 步数 / 节点·边 / 失败），标题已改实话，
脚注写明「线索/预警尚未落库，⛔ 不是实时预警」。线索表（`investigation_clues`）仍是产品缺口。

### 1.6 `sources`（数据源 5/6）

✅ **已落（2026-11-28，#525）**：P1-3 的**每台库心跳**早就存在
（`utils/datasource_heartbeat.py` 独立短连接跑 `SELECT 1`，`DatasourceStore.set_health`
落 `item["health"]`），缺的只是**读端点**。本次加
`GET /api/v1/investigation/datasources`（analyst；只回名字 / 类型 / 心跳，⛔ 主机 / 账号 / 库名）：
- 从没探测过 ⇒ `health = null`（⛔ `ok=false`：「没测过」≠「连不上」）；
- 心跳开关关着 ⇒ `enabled=false`，旧值靠 `checked_at` 自己说；
- 心跳回答**连接**，⛔ 不是「数据截至 HH:MM」（两种口径别混）。
⚠️ 侧栏页脚与卡片共用**同一个 Promise**（`live.js::loadSourceHealth`），⛔ 两处各算一遍。

### 1.7 `evidence`（工作台三栏中栏）

🟡 **半有**：一次运行的 `graph_delta` / `steps` 能给"本次运行的证据"；
`/entity-graph/export` 能导出证据包。但**没有"按对象读现成证据"的读端点** ——
工作台要的是后者（跨运行、按对象）。第一版可以用"本次运行"顶着，标题写清楚。

### 1.8 `graph`（关联图谱）

✅ `/entity-graph/query`（SSE：`query_started / step_* / graph_delta / done`）+ `/legend`。
⚠️ 三条：
- 图**不落库**，刷新即丢；节点坐标由运行产出，不是前端布局；
- 渲染走服务端 `build_option` 那条纪律（导出同源），⛔ 前端手画 SVG；
- 默认只画有边的节点。

### 1.9 `timeline`（案件时间轴）

🔴 没有"案件时间轴"端点。今天能拿到的是**本次运行的步骤时间轴**（steps），
语义不同（"模型查了什么" ≠ "案子发生了什么"）。第一版建议改标题为「本次研判过程」。

### 1.10 `clusters` / `clusterMembers` / `clusterWeights`

🟡 **只有人工决策面现成**（2026-11-28 订正，原表这里写错了）：
- ✅ `/investigation/clusters/decisions`（GET 最近处置 / 按 id 批量；POST 确认·排除；DELETE = 转待核=**删行**）。
- 🔴 **候选簇没有读端点**：`entity_graph/cluster.py::find()` 每次运行现算，随 SSE
  `done.clusters[]` 下发，`utils/entity_graph_cluster_store.py` 抬头明写"只落决策"。
- ⚠️ `/entity-graph/merges` 是**实体归一**（E7：节点对 + rule + confirmed/rejected），
  与串并簇无关 —— 别再把两者混成一个键。
- 成员与相似度来自运行产出的图与 `stats`（**只在运行当场可读**）。
⚠️ 已知坑（写死在代码注释里）：**簇 id = `sha1(排序后的节点 id)[:8]`，成员一变就变**
⇒ 人工决策只对"同一次运行"有效。第一版必须在界面上说出来，否则用户会以为"我确认过的簇怎么没了"。
权重 35/25/20/20 是算法参数，是否可配 **待核**（读 `entity_graph/cluster.py` 的常量是否走配置）。

### 1.11 `persons` / `controlMeasures`

✅ **批 1 已落（2026-12-03）**：仓里新增了**派生人员主索引**，读客户库
`case_suspect / case_victim` 归并成 `person_master / person_case_links /
person_identifiers / person_relations`；端点 `/api/v1/investigation/personnel`
（列表 / 一人一档 / 数据体检 / 重建索引）。⛔ 仍不写客户业务库。
✅ **批 3 已落**：站内布控规则、命中、签收/处理/排除闭环。
🔴 **仍没有**：外部布控下发、卡口/基站触网事件。页面只写“站内研判提醒”，
⛔ 不画“已布控到警综/卡口”。
✅ 旧空态（#518）已由真数据骨架替换；`data.js` 的 `persons` /
`controlMeasures` 两键仍保持删除，⛔ 别加回编造人员。

### 1.12 `reports`（研判报告库）

✅ `/reports/runs`（列表）、`/reports/runs/{id}`、`/reports/runs/{id}/file`（下载）、
`/reports/templates`、`/reports/generate`。形状基本对得上（标题/类型/时间/结论）。

## 2. 第一版的 7 项真数据

| 屏 | 真数据 | 空态 |
|---|---|---|
| 总览 KPI | ✅ **已落**：案件总数 / 已破案 / 已结案 / 报案登记（全部时间累计） | 重复警情、重点人员 → 空态 + 原因（已上屏） |
| 趋势 | ✅ **已落**：近 7 日案件数（按案发时间；日历窗口空时改画「数据里最后 7 天」并写明） | 重复警情、串并成案 → 不画（口径未定 / 只在运行当场可算） |
| 构成 | ✅ **已落**：案件类型构成（`case_type` 原始码 + 最大余数法） | 类型码→名称要字典表，`/metrics/query` 不能 JOIN ⇒ 屏上只给码 |
| 辖区 | ✅ **已落**（#522）：按 `case_info.crime_address`（案发地）归并；未匹配单列且进分母 | 三态分开（模块/地图包未开通、无权、取数失败）；「重复占比」口径未定，不画 |
| 重点人员与布控 | ✅ **批 1~3**：人员主索引 + 一人一档 + 风险信号/关注态 + 站内布控规则/命中/处置 | 无数据源/未重建索引时明确空态；⛔ 不画假人员、不画外部“已布控” |
| 工作台 | 本次运行的证据 + 图谱 | 无运行 → "先跑一次研判" |
| 串并 | **只有人工决策**（处置台账） | 候选簇不落库 ⇒ 屏上如实说明来源；两种空态分开（没跑过 / 没处置过） |
| 报告库 | 运行列表 + 下载 | — |

## 3. 缺口按性质分（这决定谁来补）

| 性质 | 缺口 | 归属 |
|---|---|---|
| **产品缺口** | 线索表（`alerts`）、外部布控下发、触网事件 | 人员主索引/站内布控已落；外部系统仍未接 |
| **口径缺口** | "重复警情"定义、串并成案口径 | 产品 + 语义层（指标定义），半天可定 |
| **运维缺口** | 数据源健康端点 | 平台侧，首版不做 |
| **语义缺口** | "案件时间轴" vs "运行步骤" | 前端改标题即可，零成本 |

## 4. 与后端 pack 契约的对齐

前端的 `manifest.js`（brand / nav / searchPlaceholder / foot）是**展示层**，
后端的领域包是**口径层**。两边必须同 `pack_id` + `pack_version`，
否则会出现"界面写着公安、取数按金融"而**两边都不报错**。
⚠️ 这是 `industry-hardcoding-inventory.md` §五 的第 3 条验收，今天没有。
✅ **已落（2026-11-28，见 `pending-browser-verification.md` #519）**：新增
`GET /api/v1/entity-graph/pack`（回生效包 + `requested_id`），前端 `manifest.js` 声明
`pack:{id:"public-security", version:"1.0.0"}`，壳开屏核对：一致才写页脚，
不一致/配错 id 就在内容区顶上挂红条。判据 `tests/test_entity_graph_pack_identity.py`
（前端 id 必须存在于后端 `DOMAIN_PACKS`、版本逐字一致），3 条变异全红过。

## 5. 落地顺序

1. **接 3 个现成**（graph / clusters / reports）——验证壳能承载真数据；
2. **接 4 个指标**（kpi×2 / trend×2 / typeDist / district）——先定"重复"口径；
3. **补产品缺口**（线索表 / 外部布控与触网）——人员对象库已由批 1~3 先落；
4. **前端改造四处**（接真数据前必须做）：
   - `innerHTML` → 转义或 Vue（真姓名/企业名是注入面）
   - 手画 SVG → 服务端 `build_option`（导出同源）
   - ✅ 补暗色 token 块（**已落** 2026-11-28，见 `pending-browser-verification.md` #520：
     跟随产品 `nl2sql-theme`、规则体零裸色值、图表颜色画时才取 token）
   - 三个包各拷一份 `views.js`（176/184 行重复）→ 模板进框架，包只给数据与文案

## 6. 待核 / 已核（5 条，都是一行可查）

1. `clusterWeights` 的四维权重是否可配（读 `entity_graph/cluster.py` 常量）。
2. ~~`/entity-graph/merges` 与 `/investigation/clusters/decisions` 的响应字段~~
   ✅ **已核（2026-11-28）**：`merges` = 实体归一（`{evaluated, items|recent}`）；
   `clusters/decisions` = `{items|recent}`，行字段 `cluster_id / decision(confirmed|excluded) /
   username / note / created_at / updated_at`；无 ids 时 `items` 是**空列表**、
   带 ids 时是 **dict** —— 两种形状，别用同一个断言。
3. ~~"重复警情"是否有现成指标~~ ✅ **已核（2026-11-28）**：公安包 25 个指标里**没有**"重复"类；
   要做得先拍口径（同地点同手法？N 天内？相似簇覆盖？），本仓现有算法只有 `cluster.py` 的串并候选。
4. 👉 **`/metrics/query` 的返回形状**（2026-11-28 实测）：`rows` 是**位置数组**，
   `columns` 给列名顺序（`{columns:["日期","metric_value"], rows:[["2026-11-10",3]]}`）。
   按对象写 `r["日期"]` 拿到的是 `undefined` ⇒ 静默全 0。值列别名恒为 `metric_value`；
   时间维度别名：日=`日期`、周=`周`、月=`月份`、时段=`时段`。
5. ~~两个出厂指标在存量里是坏的~~ ✅ **已修（2026-11-28）**：「破案数」`expr` 只数 `case_status=3`
   叠加过滤 `IN (2,3)` ⇒ 结果等于已结案；「已结案数」`default_table="case_info i"` ⇒ 取数 400。
   已给 `semantic/repairs.py::KNOWN_FIXES` 补两条规则（`match` 逐字命中才动）并在本机真库跑过：
   各 1 行、二次 0 行；修后 API 破案数 **305** / 已结案数 **147**，与状态分布相加一致。
