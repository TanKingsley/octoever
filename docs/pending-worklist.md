# 待办清单（可勾选账本）

> 2026-10-23 建立。**本文件是「要改代码 / 要处置」事项的唯一账本**。
> 观感类验证债**不抄进来** —— 它们在 `~/.claude/.../memory/pending-browser-verification.md`（编号 1~248）。
> 判当前状态前先实测：`git status` + `git describe --tags`。

**基线**：`main` = `1667afa6`（未推；上一个已推点是 `e2154200` / tag `v0.184.0`）；
工作区仅未跟踪 `data/`。

## 0. 使用纪律

- 一次只推**一个批次**；一批活 ≤30 次工具调用，超了停下问。
- 「完成」= 代码 + 受影响文件的用例 + 文档状态行 + 本文件勾选并写 commit/tag。
- 有 `.py` 改动 ⇒ 请用户重启 :8000（无 `--reload`，⛔ 绝不自己杀）。
- 只跑 `grep` 扫出的受影响测试文件；⛔ 全量 pytest。
- 观感/端到端验收**不当场写「已验」**，登记到验证债清单。

---

## 1. P0 · 投标与验收会被直接问到

### [ ] P0-1 行级权限 RLS（9–13 人日）

**设计已定稿**：[`docs/rls-design.md`](rls-design.md)。⛔ 不要再按旧稿的「三路候选各注入 / 指纹进缓存键」做。

- [ ] **R1** `utils/rls_policy.py`（策略存储 + 身份解析，mtime 热重载）+ `validator/rls_injector.py`（纯函数 AST 注入）+ 单测（12 种 SQL 形状 / 5 种 source / 损坏文件）
- [ ] **R2** `api/pipeline.py` Step 6.9 接缝（选定后、执行前）+ `test_rls_sql_never_cached` + 历史/语料不落谓词断言
- [ ] **R3** 其余读入口收口：`routes_query.py` 的 `/execute`、`/execute-curated`、`/schema/profile`
- [ ] **R4** `GET/PUT /rls/policies` + `POST /rls/preview` + 设置面板「行级权限」弹层 + 审计（绕过/拒绝/改配置）
- [ ] **R5** 变异 7 条 + 文档 + 验证债登记

**前置三问**（2026-10-23 已自查，无需用户回答）：
1. `/execute-curated` **没有** `datasource_id`：`ExecuteCuratedRequest` 只有 `source_type/favorite_id/board_id/card_id`，
   执行走 `get_executor(tenant)`（默认数据源）⇒ **按默认数据源的策略注入即可**，**不需要**改收藏/看板的数据形状
   （它们今天本来也只能跑默认库）。实现时确认 `datasource_id=None` 的解析口径。
2. agent 工具**传了操作人**：`tools.py:167` 的 `username=ctx.username`，`ctx` 由 `loop.py:2170` 的 `auth.username` 构造 ⇒ ✅ 无障碍。
3. **单进程**：`main.py:805` 的 `uvicorn.run` 未传 `workers` ⇒ mtime 热重载够用，不必做跨进程失效通道。

**验收**：两用户同问结果不交叉 · 缓存命中仍过滤 · 策略损坏 403 · 子查询/UNION/CTE 全覆盖 · 回放固定身份 · 管理员绕过可审计。

**已拍板（10-23）**：无属性 ⇒ **403**（`on_missing` 默认 `deny`）· 绕过名单**只给 `super_admin`** · P0-4 与本项**并行两条线**。

---

### [ ] P0-2 查询成本防护（4–6 人日）

**落点**：`db/executor.py` 执行前 `EXPLAIN`（方言分支：MySQL/PG 直接、Oracle `EXPLAIN PLAN FOR`、SQLite 跳过）；阈值进 `settings` + 租户覆盖；拒绝事件进审计与大盘「拒绝量」。

**红线**：EXPLAIN 自身要有超时；阈值可配 + 白名单；默认只拦「明显全表扫描」，⛔ 不一刀切；EXPLAIN 失败 ⇒ 放行 + 记日志。

**验收**：大表无过滤被拒且原因可读 · 带时间范围正常通过 · EXPLAIN 失败不误杀。

---

### [ ] P0-3 审计补「敏感命中」（2–3 人日）

**落点**：`api/pipeline.py` 出口 `DataMasker.apply()` 处收集命中规则与列；`audit_action.detail` 升级为结构化 JSON `{tables, rules, masked_columns, row_count, sql_hash}`。

**已拍板（10-23）**：审计保留期**默认 30 天、可配**（不是 180）。⚠️ 保留期一落地就要有清理任务，
否则「可配」只是字段，盘照样涨。

**红线**：⛔ 不存完整 SQL（只存哈希）· ⛔ 不记脱敏前的值。

**建议**：与 P0-1 同批 —— 同一个出口、同一套审计字段。

---

### [ ] P0-4 字段标注可编辑 + 枚举值 / 值域（8–10 人日）

**落点**：新文件 `data/{tenant}/column_annotations.json`（⛔ 不塞 `data_levels.json` / `masking.json`）；数据地图弹层可编辑描述；枚举值只对配置过的字段限量进提示词；导入导出带上标注。

**红线**：单字段枚举 >50 截断并提示 · 值域先只提示不强校验 · 标注与分级分文件。

**验收**：改描述目录与提示词同步 · 非法枚举值能被 lint/评估发现 · 导入导出往返不丢。

---

## 2. P1 · 体验与运营

### [ ] P1-1 Prompt 版本 / 回滚（3–5 人日）
模板 CRUD 已有，缺版本号、历史与回滚。落点 `prompt/store.py` + 模板屏。⛔ 不改生成链路。

### [ ] P1-2 模型 / 提示词灰度（3–5 人日）
按用户/空间比例分流；需要先定「以什么为单位灰度」（用户 / 空间 / 请求）与回滚口径。

### [ ] P1-3 数据源心跳（2–3 人日）
后台定时探活 + 数据源行状态；失败进告警。⛔ 不要复用查询执行（会污染慢查询口径）。

### [ ] P1-4 慢查询 / 拒绝量口径（2 人日）
后端已有耗时数据；接进运维大盘。拒绝量依赖 P0-2 的拒绝事件。

---

## 3. 其他已登记缺口

### [x] S1 数据侧报告 + 图 + XMind（0 代码，2026-10-23 完成）

产出 `docs/data-side/`：主报告 `数据侧解决方案.md` · 6 张 Mermaid 设计图 · `数据图册` · XMind 大纲。
🔴 全部是**设计图**，⛔ 没有实测血缘图（需要外部 ETL 任务元数据）。ETL 被画成**外部集成边界**，
并明确写进「明确不做」。`抽取引擎` 已按事实描述为「结构化抽取」，⛔ 不是 ETL。

### [x] S10a 报告出图（批 A，2026-10-23 完成，已提交 `ff766e21`）

`doc_export._blocks()` 新增 `code` / `image` 两类块；`docx` / `pdf` / `pptx` 三种格式真嵌图
（实测 docx/pptx 的 `media/image1.png` + PDF `get_images()=1`）。
Mermaid 渲染走 **playwright**（⛔ 不是 mermaid-cli —— 它会再拉一份 chromium，和
`crawl/renderer.py` 那份重复）⇒ 与 `ENABLE_PLAYWRIGHT=1` **共用一份成本**。
`mermaid.min.js` 已 vendor 进 `static/js/lib/mermaid/`（2.5MB，与 `echarts/` 同做法，离线可用）。

- 新增 `utils/mermaid_render.py`：懒加载 + 单图 8s 预算 + 失败降级（⛔ 永不抛）
- `file_export` 渲染后传给 `export(images=...)`；**降级时如实告知模型**
  （"⛔ 不要说图已经画好了"）
- 🔴 三条红线：⛔ http 图片（SSRF）· `securityLevel:'strict'` · 源码走 `textContent` 不走 HTML 拼接
- `xlsx` / `csv` **不出图**（跳过且明说，因为表格软件里没有插图位置）；`md` 保留 Mermaid 源码

⚠️ 服务器要出图必须**重建镜像**：`ENABLE_PLAYWRIGHT=1 docker compose build octoever`。
默认 0 ⇒ 未开启时 Mermaid 按源码保留并提示"未渲染成图"。
📌 部署文档已同步：`docs/server-upgrade-runbook.md` **§2.9**（升级）+ `docs/deploy.md` **第 9 步**（首次部署）。

### [x] S10c 对话屏 / 文件预览内联渲染 Mermaid（2026-10-23 完成，已提交 `1667afa6`）

`v-mermaid` 指令把 ```mermaid 围栏**就地**画成图，每张图带 PNG / SVG 下载。
浏览器就是 Mermaid 的原生环境 ⇒ 这条链路**不需要 chromium**，与 S10a 是两条独立的路径。

- `frontend-agent/src/lib/mermaid.js`：懒加载 `/static/js/lib/mermaid/mermaid.min.js`
  —— 🔴 与服务端导出**共用同一份**，⛔ 别 npm 再装一份（两份会各自漂，
  症状是「界面正常、导出报语法错」；agent-dist 也会平白多 2.5MB）
- 🔴🔴 **只写 `flowchart:{htmlLabels:false}` 不够**：实测仍残留 4 个 `<foreignObject>`，
  SVG 进 `<img>` 后画布被污染、`toBlob()` 抛 `SecurityError`，症状是
  **PNG 按钮点了什么都不发生**。必须写**根级** `htmlLabels:false`
  （实测 foreignObject 0 个、119364 非底色像素 / 58KB PNG）
- 流式：`v-html` 每次重渲染都整个重设 `innerHTML`（复制按钮改状态也会）⇒
  已渲染的按「主题 + 源码」缓存并**同步**补回，只有未渲染过的才防抖 300ms
- 两处接线：对话屏 `.md` + 「文件」屏预览 `.pv-body`（CSS 用 `:is()` 一份规则）
- 新增 `checks/mermaid_struct_check.js`：**18 条断言 + 10 条变异**，守的全是
  「没有一处会报错」的失败 ⇒ 计数四处同步 **1404 → 1422**（24 份脚本）/ 变异 **783 → 793**
- 📌 「切主题后已有图不重画」**不是缺陷**：`data-theme` 只在页面加载时设一次
  （`frontend-agent/index.html:9`），本 SPA 没有运行时开关；从门户换主题 = 重新加载
- ⚠️ **真实页面观感未验**（指令接线 / 两个按钮的实际下载 / 深色下的图）⇒ 验证债

### [ ] S10b 数据图表导出（批 B，估 5–8 人日）

agent 把 SQL 结果画成折线/柱状图（生成 echarts 配置 → 渲染 PNG → 嵌进导出件）。
与 S10a **校验口径完全不同**（要定"模型给什么配置、平台怎么校验"）⇒ 单独立项，
⛔ 别混进 S10a 的改动里。

### [ ] O-1 外部工具屏「离开页二次确认」（0.5–1 人日）
FR-P0-03 后半：用户只拍了 A（保存按钮措辞），没拍 C（离开确认）。现状 = 改了字段不保存就切走，**静默丢失**，而按钮写着「全部更改」更容易误导。
落点：`ExtView.vue` 的字段脏判定 + 路由离开守卫。⚠️ 本仓没有全局路由守卫先例，需先定形态。

### [ ] O-2 平台化 #6「参数声明与默认值」复核（0.5 人日，**决策项**）
触发条件（批 15 落地）早已满足，2026-10-04 到期至今未判。判据在 `docs/agent-platformization-roadmap.md` §5.1 收尾项 S1~S4。
结论只有两种：做（排期插一件）/ 不做（写死理由并结案）。⛔ 别继续挂着。

### [ ] O-3 凭据轮换：3 个 webhook（准出阻断，非代码）
- 企微 webhook ×1（`default` 个人 admin）
- 飞书 webhook ×2（租户级 + 个人 admin）
webhook 地址**不能原位重设**，只能重建机器人。⛔ 只打印掩码/指纹，不打印值。
证据与行号见 memory `tracked-credentials-src-data`。

**2026-10-23 已清空 4 条**（meta 库 `octoever_meta`）：
`d9ac50185ef7` feishu 租户级 · `da4d72d58e41` feishu 个人 admin · `a7073675e7c2` wecom 个人 admin ·
`5cc0716eb223` wecom 租户级
→ `webhook_url` 置空 + `enabled=0` + `connected=0` + `status_msg` 写明原因。
✅ **用户已删除旧机器人群组 ⇒ 旧地址已真正失效**（吊销这一半完成）。

**仍未完成**：① 创建新机器人 → 门户回填新地址（飞书**连 `sign_key` 一起换**）→ 重新启用；
② 回填后**重启 :8000**（`AlertStore` 按租户常驻内存，`alerts/store.py:1328`）。
📌 当前仅剩邮件（租户级 + admin）可用；通用 Webhook `12171fe834aa`（`octoever.test.com`，不可解析）
也已在 10-23 清空停用。`default` 租户启用行 = **2**。

### [ ] O-4 爬虫：选择器「匹配级验一下」（1–2 人日）
方案 B 已出未实施：输入框旁加「验一下」，实时验证选择器能匹配到元素（现在只有语法级校验）。走 `crawl.css` / 采集模块，⛔ 别碰 extraction。

### [ ] O-5 爬虫：渲染按入口链接粒度配置（等真实站点）
方案已出；现状 render 上收站点级。⛔ 没有实站不提前做。

---

## 4. 明确不做（防止被误领）

| 事项 | 理由 |
|---|---|
| NL2MQL2SQL（语义 DSL 编译） | 20+ 人日，会推翻 3 候选链路，等真实交付 |
| Hive / Doris 元数据接入 | 等真实客户环境 |
| 上传技能带大资料 / PDF | 要的是「资料留在技能之外 + RAG」，后缀白名单是硬墙；抬 20MB 没解决 |
| 任务链批量导出 404 | 登记不修，等报障 |
| 任务链「调度」列 | 无调度器扫 `chain_tasks`，登记不修 |
| 页面新建评估集 / 回流 few-shot | 已拍板不做 |
| 平台化 #1 | 本期不做 |
| 三套版本号统一 | 未拍板，⛔ 别顺手改 |

---

## 5. 推荐顺序与依赖

```
P0-1 RLS ──┬── 与 P0-3 同批（同出口）
           └── P0-2 在 RLS 之后（共用 SQL 改写/拒绝通道，也可反过来，但别并行改执行链路）

P0-4 字段标注 ── 与上面**并行**（10-23 拍板）：不碰执行链路，第二个人可同时开

P1-4 慢查询口径 ── 依赖 P0-2 的拒绝事件
P1-1 / P1-2 / P1-3 ── 互不依赖
O-1 / O-2 / O-4 ── 随时可插（小件）
O-3 凭据 ── 与代码无关，越早越好（唯一准出阻断）
```

---

## 6. 不在这份清单里的东西

- **观感 / 端到端验证债（约 210 条）**：memory `pending-browser-verification`，按屏分批做，不按条清。
- **真实语音 ASR 零验证**：需要麦克风环境，登记在该 topic。
- **已作废 / 已验条目**：同样在上面的验证债文件里，⛔ 别重新捡起来。
