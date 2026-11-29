# S8 · 案例知识 RAG（设计稿 v1）

> 状态：**S8a / S8b 已落地**，**S8c-1 评估装置 + S8c-2 live 采集器已落地**
> （2026-11-29，未提交）；S8c 的真实基线**仍无运行记录**（跑一次要花嵌入调用费用），
> 跨辖区 v1 不做。§10 的判据与变异按批落地。
> 上位文档：`docs/investigation-engine-backend-design.md` §8「S8 · 案例知识 RAG」。
> 本文只回答一件事：**把「已处置的串并案 / 已破案件 / 判决书」变成研判页上能查、能引用的知识**，
> 且**绝不回灌到打分**。

---

## 0. 先答不可替代性（否则不该做）

已有能力盘点（全部实测过、有现成端点）：

| 今天就有 | 锚点 | 缺的不是它 |
|---|---|---|
| 分组文件夹 + 知识库 + 上传 + 解析 + 切分 + 向量化 | `api/routes_kb.py`（`/kb/tree`、`/kb/{id}/upload`） | — |
| 检索（向量/混合 + 重排 + 阈值 + 来源 doc/chunk） | `utils/doc_store.py:1242` `test_retrieve`；正式端点 `POST /kb/{kb_id}/retrieve`（`routes_kb.py:548`） | — |
| 租户隔离（collection 以 tenant 前缀） | `doc_store.py:909` `_collection_name_for` | — |
| agent 内检索工具 `kb_search` / `kb_list` | `agent/tools.py:887` `_kb_search` | — |
| 串并处置留痕（簇 + 成员 + 确认/排除 + 备注） | `models/utilities.py:207` `EntityGraphClusterDecision`；`utils/entity_graph_cluster_store.py:114` `decide` | — |
| 运行台账（含最近一次候选簇瘦身 JSON） | `utils/entity_graph_run_store.py` `latest_similarity` | — |

⇒ **增量只有三件**，而且这三件都不在 KB 里：

1. **绑定**：一条知识要能回到「哪次处置、哪几起案件、谁审的」；
2. **审核态**：KB 文档只有「上传/就绪/失败」，没有 `draft → active → retired`；
   处置可能是错的（S4 live 闭世界 P 0.472），**未审的结论进检索库就是知识污染**；
3. **出口**：研判页右栏没有任何知识检索入口，分析师看不到「以前办过类似的」。

⛔ 若只做「让用户自己上传判决书到 KB」，今天已经能做，不构成本阶段。

---

## 1. 红线（不满足就不做）

| # | 红线 | 理由 |
|---|---|---|
| R1 | **不参与任何打分** | 检索结果只展示。一旦进 `similarity` / `weights` / `eps`，评估口径立刻分叉，且无法解释「为什么这两起并了」 |
| R2 | **不自动下结论** | 知识条目只给「参考情形 + 处置要点」，⛔ 生成「建议并案/建议立案」 |
| R3 | **输出必带来源** | 每条结果带 `doc_id` / 来源类型 / 来源案件 id（受权限裁剪）；⛔ 无来源的自由发挥 |
| R4 | **未审不入库** | 只有 `active` 条目可被检索；`draft` / `retired` 一律不召回 |
| R5 | **不在可检索文本里放 PII** | 条目正文是脱敏摘要；原始警情全文⛔ 进向量库 |
| R6 | **租户隔离是默认，不是选项** | v1 不发生跨租户检索；跨辖区另立（§7） |

---

## 2. 数据从哪来（三条来源，各自的口径）

| 来源 | 触发 | 谁来写 | 风险 |
|---|---|---|---|
| **A. 已确认串并簇** | 串并屏/图谱页点「确认并案」且带 `members` | 系统生成草稿（模板；LLM 另开关）→ 人审 | 处置本身可能错 ⇒ 必须人审；簇 id 不稳定（成员一变就变）⇒ 去重键用成员集合，见 §5.3 |
| **B. 已破案件 / 判决书** | 人工上传到专用 KB | 上传者 | 全文本才有价值，但 PII 风险最高 ⇒ 上传到专用 KB、条目正文只写摘要，原文仅作附件留在 KB（受 KB 既有权限） |
| **C. 人工撰写侦查要点** | 人工在条目编辑页写 | 分析师 | 质量取决于人；不需要模型 |

v1 **三源共用同一种条目形态**（§3），差别只在 `source_kind` 与草稿生成方式。

---

## 3. 知识条目长什么样

```
id            条目 id（租户内唯一）
tenant_id     租户（隔离键）
source_kind   cluster | case | doc | manual
source_refs   来源：cluster_id / case_ids / doc_id（**仅元数据，不进检索文本**）
title         一句话标题（如「冒充电商客服 + 屏幕共享，双倍理赔话术」）
tags          七维隐性特征键值（复用 `implicit_features.IMPLICIT_SCHEMA` 的封闭枚举）
summary       脱敏摘要（≤500 字）：作案手法、接触方式、关键话术
playbook      处置要点 / 侦查方向（≤1000 字）：查什么、怎么定性
doc_id        指向 KB 里的那份 Markdown 文档（**真值在文档里**，见 §4）
status        draft | active | retired
reviewed_by / reviewed_at
dedupe_key    sha256(排序后的 case_ids)（仅 cluster 来源有）
```

**形态判据**：

- `tags` 用**同一份七维枚举**，⛔ 另造词表（否则「知识标签」与「特征抽取」两套口径同时漂）；
- 摘要/要点都进**可检索文本**，`source_refs` ⛔ 进（检索不该能按身份证号召回）；
- 一条条目 = 一份 KB 文档 = 若干 chunk，检索命中的自然是条目内的段落。

---

## 4. 存哪：**KB 文档为真值，元数据表为索引**（拍板项 1）

| 方案 | 优点 | 致命点 |
|---|---|---|
| A. 新表存全文 + 自己算向量 | 单库单真值 | 复刻切分/嵌入/重排/集合前缀 ⇒ 第二套检索实现，必然漂 |
| B. **KB 文档为真值 + 元数据表** | 复用上传/切分/向量/检索/编辑/删除/权限；分析师能在 KB 里直接改 | 需要一条「条目 ↔ 文档」的同步纪律 |

**定 B**，纪律写死：

- 条目保存 = 渲染 Markdown（标题/标签/摘要/要点）→ `DocStore.add(filename="<title>.md", content)`；
- 编辑 = 改文档 → 重新切分向量（既有 `update_chunk` / 重新 process 路径）；
- `retired` = 从 KB 删文档（连带删向量，既有 `DocStore.remove`）；
- 🔴 **元数据表只存上面那些字段，不存正文副本**：⛔ 两处正文 = 迟早不一致。
- 🔴 条目文档写在**专用 KB**（`case_knowledge` 标记，租户内唯一），
  ⛔ 混进用户自己的知识库（删除知识库会把条目一起带走，且检索 scope 无法收窄）。

---

## 5. 摄取流程（A 来源为主，B/C 走同一入口）

### 5.1 确认簇 → 草稿

1. 用户确认并案（`POST /investigation/clusters/decision`，已存在）；
2. 服务端在**同一事务之外** fail-soft 生成草稿：按成员案件的特征（`extract_features` 已算过）
   + 本次相似组的 `evidence` 拼摘要模板；
3. 草稿进 `status=draft`，**不进 KB**；
4. 🔴 生成失败 ⛔ 影响处置（旁路增强，与 S3/S5 同一条纪律），只记告警。

### 5.2 审核 → active

- 审核页（v1 直接在条目编辑弹层里）：「确认入库」⇒ 写 KB 文档 ⇒ `status=active`；
- 「丢弃」⇒ 删草稿行；
- 🔴 审核动作必须留痕（`reviewed_by/at` + 审计），与语义层草稿同一做法。

### 5.3 去重（簇 id 不稳定的坑）

🔴 簇 id 只在**这组成员完全一样时**稳定（见 `entity_graph-cluster-decisions-landed`）。
⇒ 去重键 = `sha256(sorted(case_ids))`，⛔ 用 `cluster_id`：

- 同一组案件被再次确认（新的一次运行）⇒ 命中 `dedupe_key` ⇒ **不重复建**，提示已有条目；
- 组内成员变了 ⇒ 是新条目，旧条目保留（历史知识不该被覆盖）。

### 5.4 失效（改判 / 转待核）

- 簇 `confirmed → excluded` 或转待核（删行）⇒ 对应条目 `status=retired` 并删 KB 文档；
- 🔴 **必须幂等**：找不到条目 = 正常（老数据、被删过），⛔ 报错；
- ⛔ 不物理删元数据行（保留「曾经入过库、后来撤了」的痕迹）。

---

## 6. 检索面

### 6.1 端点（新增，走研判模块闸门）

```
POST /api/v1/entity-graph/knowledge/search
  body: {query?: str, tags?: {dim: value}, case_type?: int, top_k?: int}
  resp: {ok, items: [{entry_id, title, snippet, source_kind, tags,
                      doc_id, source_case_count, score}], degraded?: {reason, message}}
```

- **模块闸门**用研判图谱的 `_GATE`（`routes_entity_graph.py`），⛔ 新开一套；
- 租户 = `get_tenant(request)`；检索 scope 固定为**本租户的 `case_knowledge` 专用 KB**，
  ⛔ 允许前端传 `kb_id`（传给别家/别的库就是越权）；
- 审计：写入 `audit_log`（查了什么、命中几条），与既有读面同口径；
- 失败三态：`ok:true, items:[]`（**合法空**）/ `ok:false, degraded.reason`
  （KB 未配、检索异常）—— ⛔ 都画成「没有参考案例」（沿用 S5 三态纪律）。

查询怎么拼：`tags` 命中七维枚举值优先，其次 `case_type` 文案；用户可自由输入 `query`。
🔴 默认查询词由**结构化标签**拼（不把案情原文整段塞进检索），避免 PII 进检索日志。

### 6.2 界面（研判页右栏第 5 块）

- 位置：`packs/police/live.js` 右栏 `gp-fold` 系列（现有：本次串并候选 / 本次案件相似组 / 资金链 / …），
  追加「参考案例」折叠块；
- 内容：搜索框（预填本次标签）+ 结果卡（标题 / 摘要片段 / 来源类型 / 命中标签 / 「查看」→ KB 文档）；
- 三态：未配置 KB（说明去哪配）/ 检索失败（原因原文）/ 0 条（合法结论）；
- ⛔ 不显示「建议并案」类文案；⛔ 结果不参与任何按钮的默认值。

---

## 7. 权限

| 面 | v1 口径 |
|---|---|
| 租户 | 一律本租户；collection 前缀已有（`doc_store.py:909`） |
| 角色 | 检索：研判模块可达角色；条目审核/启停：管理员（与处置同档） |
| 案件 id | 条目卡默认只显示「N 起案件」；点开走**既有案件详情权限**（列级/行级裁剪不变） |
| 跨辖区 | **v1 不做**。形态预留给 v2：平台级共享 KB + 租户**显式订阅**（白名单），⛔ 默认可见 |

---

## 8. 评估（与簇真值分开算账）

- **recall@k**：人工从 S1b/S2 真值桶里写「查询 → 期望条目」题集，看期望条目是否进前 k；
- **引用准确率**：展示的 `source_case_ids` 是否真是该条目的来源（从元数据回查，⛔ 让模型自述）；
- **污染检查**：`draft` / `retired` 条目**零召回**（变异钉死）；
- ⛔ 不把「检索命中率」折算进串并 P/R —— 两套账，混了就无法解释任何一次提升。

---

## 9. 开关与配置（平台配置注册表口径）

| 键 | 默认 | 说明 |
|---|---|---|
| `entity_graph_case_knowledge` | **关** | 总开关；关 ⇒ 端点 404/空（与 S5 同：关闭态不开新面） |
| `entity_graph_case_knowledge_draft_llm` | **关** | 草稿用模型生成（付费）；关 = 纯模板 |

- 每个键必须进 `settings_registry` 的 `_HOT` / `_WRITABLE` / `_DESC`（缺一个 `tests/test_settings_registry.py` 就红）；
- 专用 KB 的 id 存 `Tenant.config["entity_graph"]["case_knowledge_kb"]`，首次启用时惰性创建。

---

## 10. 分批（每批 ≤30 次工具调用，前后端同批）

| 批 | 内容 | 落点 | 判据 | 变异 |
|---|---|---|---|---|
| **S8a 摄取** | 条目表（三腿：模型 + `ensure_*` + alembic 迁移）+ 专用 KB 惰性创建 + 确认簇 → 草稿 + 审核/启停/retire + 失效幂等 | `models/utilities.py`、`entity_graph/case_knowledge.py`（新）、`routes_entity_graph.py` | 确认簇出草稿；审核入库后能在 KB 检索到；改判后召回为 0；重复确认不重复建；`draft` 零召回 | ①未审也能召回 ②去重键用 cluster_id ③retire 不删向量 ④失效报错 |
| **S8b 检索面** | 检索端点 + 右栏第 5 块 + 三态 + 审计 + 审核/列表入口 | 同上 + `packs/police/live.js` | 三态分开；scope 不可被前端指定；关闭态不出现块；retired 不上屏 | ①前端可传 kb_id ②degraded 画成 0 条 ③命中不带来源 ④失效也列出 ⑤丢弃 404 当成功 |
| **S8c 评估 + 跨辖区** | 题集与 recall@k 装置；平台共享库与租户订阅 | `scripts/eval_s8_knowledge.py`、`entity_graph/case_knowledge.py` | recall@k 有基线；跨辖区默认不可见 | — |

**每批固定六件**：端点/表 + `ensure_*` 腿 + 迁移 + 判据 + 变异 + `pending-browser-verification` 登记。

### 10.1 S8a 落地（2026-11-29，未提交）

- 表 `entity_graph_case_knowledge`：模型 + `ensure_*`（已接 `init_meta_db`）+ 迁移 `e8a1c3d5f7b9`（单 head、可回退）；
- `entity_graph/case_knowledge.py`：`draft_from_cluster`（纯模板、开关关零写入）、`ensure_kb`（按名字幂等）、
  `approve_entry`（异步写 KB）、`retire_entry` / `on_cluster_retired`（删文档、幂等）、`list/get/update/discard`；
- 端点（`_KGATE`，关闭态 404）：`GET/PUT /knowledge/entries[/{id}]`、`POST .../approve`、`POST .../retire`、`DELETE .../{id}`；
- 处置旁路：`save_cluster_decision`（确认 ⇒ 草稿；排除 ⇒ 失效）+ `undo_cluster_decision`（⇒ 失效），**永不抛**；
- 与设计的两处细化：文档名 `"<标题>-<条目 id8>.md"`（KB 同库同名会覆盖，加 id 防串）；
  `doc_missing` 只对 `active` 有值（草稿/失效 = `None`，三态）；
- 判据 10 条 + 迁移 2 条；变异 S8-1~4 全红、逐字节还原。⚠️ **本批无前端** ⇒ 无 `pending-browser-verification`；
  「审核后能在 KB 检索到」归 S8b 端到端。

### 10.2 S8b 落地（2026-11-29，未提交）

- 检索：`POST /entity-graph/knowledge/search`（`_KGATE`，关闭态 404）→ `case_knowledge.search`；
  请求体**只有** `query / tags / top_k`，**没有 `kb_id`**（传了也被忽略）；
- **scope 固定**：`find_kb` 只读（⛔ 为检索建库）；KB 未配 ⇒ `kb_not_configured` 且**零检索调用**；
- **只回 `active`**：向量库命中后按元数据表 `status=="active"` 二次过滤 —— 草稿/已撤下的残留
  doc_id 一律丢弃（R4 的第二道闸）；`source=="info"` 的重排说明行不算结果；
- **三态**：`ok:true, items:[]`（合法 0 条）/ `ok:false, degraded:{reason,message}`
  （`disabled` / `kb_not_configured` / `retrieve_failed`）；异常如实降级，⛔ 画成 0 条；
- 标签由**后端**拼进查询（`话术模板：冒充客服`），前端只回填关键词；`top_k` 夹到 1..20；
- 审计 `entity_graph.case_knowledge_search` 只记标签数 / 关键词长度 / 命中数，**原文不进审计**（PII）；
- 出口：`packs/police/live.js` 右栏第 5 折叠块（默认 `hidden`）—— 先探 `/knowledge/entries?limit=1`，
  404 ⇒ 整块不出现；`idle / loading / error / degraded / done` 五态分开；结果卡带来源、起数、分数与标签；
- 旁路：处置旁路失败只记日志 —— ⚠️ `routes_investigation.py` 原先**没有 `logger`**，
  fail-soft 的 except 里引用它会让 500 复活；本批补 `logger` 并加用例钉住（S8b-6）；
- **审核/列表前端入口**（同批补，此前只有端点）：同一折叠块下半 `GET /knowledge/entries?limit=100`
  ⇒ 列 `draft` + `active`（**retired 服务端留审计、屏上不列**）；draft 行 = 审核入库 / 编辑 / 丢弃，
  active 行 = 失效；编辑**只发** `title/summary/playbook`（tags 仍由后端生成）；`doc_missing` 必须点名
  「文档缺失」，⛔ 画成「已入库」；丢弃走**严格 `DELETE`**，⛔ 复用 `delSafe`（它把 404 当成功，
  条目不存在也会报「已丢弃」）；入库/失效/丢弃都要 `window.confirm`；
- 判据 9 条（含 1 条处置旁路、1 条端点开关、1 条审核入口静态断言）；变异 S8b-1~9 全红、逐字节还原。
  ⚠️ **前端未在浏览器验** ⇒ 已登记 `pending-browser-verification`（#553，含审核/列表五步）；
  命中质量（recall@k）归 S8c。

### 10.3 S8c-1 评估装置（2026-11-29，未提交）

- `entity_graph/knowledge_eval.py`：`load_questions` / `load_rankings` / `recall_at_k` /
  `reciprocal_rank` / `evaluate` / `run_files` / `render_table`；
- `scripts/eval_s8_knowledge.py`：读题库 JSON + 排名 JSON（`{题 id: [条目 id…]}`），
  默认 `--k 1,3,5`，可 `--json-out`；**零模型、零数据库、零随机性**；
- 口径：recall@k = |相关 ∩ 前 k 条| / |相关|；RR@K 只看前 K；汇总对**评过的题**做宏平均；
  `k<1` / 无相关 ⇒ `None`；
- 🔴 **三态纪律**：题库缺 `relevant` ⇒ 拒绝加载（⛔ 当负样本）；排名文件**缺这道题**
  ⇒ `evaluated=False`，**⛔ 记 0 分**，另报 `n_missing_rankings` 与覆盖率；
- 🔴 **去重后再截断**：重复条目 id 不能把第 k 名挤掉（否则 recall/RR 双低）；
- 判据 7 条 + 变异 S8c-1~4 全红、逐字节还原。无前端、无表 ⇒ 无
  `pending-browser-verification`、无需重启；跨辖区仍按 §0 的 v1 不做。

### 10.4 S8c-2 live 采集器（2026-11-29，未提交）

- `knowledge_eval.collect_rankings(questions, search_fn)`：`search_fn` 由调用方绑定空间
  （装置⛔ 收 tenant / kb_id）；脚本 `--mode live` 用 `case_knowledge.search` 绑定 `--tenant`；
- 🔴 **没查成 ≠ 0 召回**：`ok is not True`（`disabled` / `kb_not_configured` /
  `retrieve_failed`）或抛异常 ⇒ 这题**不写排名键**（`evaluate` 视同没跑），原因计数进
  `report.reasons`；⛔ 写 `[]`（那会被读成「检索过且 0 命中」）。合法空结果照写 `[]`；
- 🔴 **live 两道闸**：`--tenant`（scope 只能服务端固定）+ `--authorized-cost`
  （显式承认嵌入调用费用），任缺退出 2；**零覆盖 ⇒ 退出 2、⛔ 写空基线**；
- 判据 10 条（新增 3 条：采集器三态 / live 两闸 / 零覆盖） + 变异 S8c-5~7 全红；
- ⚠️ **live 至今没有运行记录** ⇒ 真实 recall@k 基线仍未测量（须单独授权跑一次）。

---

## 11. 明确不做

| 项 | 理由 |
|---|---|
| 检索结果参与打分 / 自动改簇 | 无法解释、无法评估（R1） |
| 自动生成「建议并案」结论 | 越权且责任不清（R2） |
| 把原始警情全文向量化 | PII 与权限双重风险（R5） |
| 跨租户默认共享 | 辖区数据合规（R6 / §7） |
| 知识图谱/实体链接扩展 | 与研判图谱的图谱面重复，先别开第二张图 |

---

## 12. 风险

| # | 风险 | 触发 | 缓解 |
|---|---|---|---|
| K1 | **知识污染**：错误处置被入库后反复被检索 | 人审走过场 | 审核留痕 + 可撤回 + 评估抽查；默认关 |
| K2 | 条目与 KB 文档漂移 | 有人直接在 KB 里删/改文档 | 元数据表保存前校验文档存在；KB 删除 ⇒ 条目显示「文档缺失」而不是静默空 |
| K3 | 检索到别家数据 | 前端传 kb_id / scope 写错 | scope 服务端固定；变异钉死 |
| K4 | 草稿生成拖慢确认动作 | 同步调模型 | 默认模板（零模型）；LLM 草稿异步、fail-soft |
| K5 | 条目正文夹带 PII | 模板拼接了案件原文 | 摘要只取标签与模板；原文进 KB 需人工上传（B 来源） |
| K6 | 簇 id 不稳定导致重复条目 | 用 cluster_id 去重 | `dedupe_key` = 成员集合哈希 |

---

## 13. 要拍板的岔路口

1. **条目真值**：KB 文档为真值 + 元数据索引（推荐，§4）vs 新表存全文。
2. **草稿来源**：纯模板先行（推荐，默认零成本）vs LLM 生成（开关，付费）。
3. **失效策略**：`retired` + 删 KB 文档（推荐）vs 仅标记状态（留痕但检索仍可能命中，需额外过滤）。
4. **跨辖区**：v1 不做（推荐）vs 先做租户订阅。
