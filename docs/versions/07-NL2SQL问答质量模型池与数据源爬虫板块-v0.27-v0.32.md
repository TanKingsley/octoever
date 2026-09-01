# NL2SQL 问答质量、模型池与数据源/爬虫板块（v0.27→v0.32.3）

本阶段跨越六个版本：从 v0.27 反诈 NL2SQL 幻觉治理与知识库检索重构开始，历经多轮上下文分层（v0.28）、跨库 NL2SQL（v0.29）、多模型池故障切换与配置热生效（v0.30）、数据源管理模块与爬虫板块主体（v0.31）、抽取/成本/可观测性加固与爬虫 P0/P1/P2 生产加固（v0.31.1），到 v0.32 爬虫板块弊病清单全清 + 双受众策展路线收口。文档末尾附 v0.31.1 → v0.32.0 部署要点。

## v0.32.3 — 驾驶舱今日概览/快速创建改版 + 审批设置迁移（2026-09-01）

- **今日抓取概览**：面积图收窄为**近 7 日按天**（头部数字卡仍为当日成功/失败/增量产出），横轴每日时间点全显、纵轴按近 7 日峰值动态五档刻度（0/25/50/75/100%）；悬停吸附/引导线/tooltip 收敛到 7 点。
- **快速创建**：四入口并入**整体大卡容器**（面板头复用 `.wb-panel-title` 左竖条，与其他小标题一致）；内部卡高≈2×、说明 2 行钳制 + 底部行动提示行（立即创建/登记/开始导入，hover 箭头右移）；图标块四色区分（蓝/紫/青/琥珀，与流转节点同源）；**批量导入配置换专属「文件+向内箭头」图标**（此前误用下载/导出图标）。
- **审批设置迁移**：闭环联动 + 审批流开关从驾驶舱移至「审批管理」页顶部（仅超管），复用既有 store 方法。
- **任务运行状态**：进度条与状态图标统一**偏蓝冷色阶**（运行=亮蓝 / 成功=浅蓝 / 失败=靛紫蓝 / 已终止=雾蓝灰），状态仍靠图标形状区分。
- 无新迁移 / 无新增环境变量；升级 `git pull && docker compose restart octoever` 即可。

## v0.32.1 — 驾驶舱改版 + 大盘数据聚合后端化（2026-08-31，1689f92）

- **驾驶舱六区组件化**：数据流转动线（WorkflowNodeCard）、今日指标卡带 spark（MetricSparkCard）、实时任务动态时间线（TaskTimelineItem）、资源占用/风险监控（RingProgress + RiskAlertItem）、快速创建（QuickCreateCard）、任务详情抽屉（TaskDetailDrawer）拆分 + 新版式 CSS（随 v0.31 前端改版一并落地）。
- **大盘数据聚合后端化**：`/crawl/usage` daily 补 `success/error/cancelled` 按天聚合、totals 补 `distinct_tables`（全量去重落库表数）；前端成功/失败/产出/落库表/快照全部改读 usage totals，删除「近 7 天 500 条任务按天重算」逻辑，顺带修 >500 条聚合不全隐患。
- **轮询瘦身**：驾驶舱 60s 轮询去掉 `loadRuns`(200) 全量拉取，`recentTasks` 500→50（时间线 + 失败样本足够）；修轮询期间「快照数」陈旧不刷新的问题。
- **体验修复**：首帧空态引导闪烁（两 store `booted` 前不判定为空态）、无任何可建权限时快速创建空网格不渲染、时间线冗余前端排序移除。
- 无新迁移 / 无新增环境变量；升级 `git pull && docker compose restart octoever` 即可。

## v0.32.2 — 驾驶舱流转资产流动定稿 + 采集源管理页改版（2026-09-01）

- **流转资产管线流动定稿**：
  - 波浪线由单段贝塞尔凸函数换 **Catmull-Rom→三次贝塞尔过站控点**（每线 8 站 x≈0/28/55/105/135/165/185/200，上方线 凹→凸→凹、下方线反向 凸→凹→凸，保留中间缓两侧陡外廓、破凸函数感）；控点法 `c1=p1+(p2-p0)/6, c2=p2-(p3-p1)/6`。
  - **三管波峰全按原 2/3 缩幅**（用户先要第二管矮一点、后定「都需要调整」）：crest 原 26/22/24 → 实测 42.9/40.9/42.0，绕各线端点基线缩放、节点端点 78/82 不动。
  - **虚线流动 → 渐变彗尾流动**：实线（line-core）上叠 `.pipe-line.line-flow` 用 `pfwN` source→next 滑动渐变描边（spreadMethod=repeat 周期=管宽 200、两端透明无缝），渐变元素挂 `.flow-anim` 由 **CSS transform translateX(0→200px)** 2.4s 平移满一周无缝循环 → 亮色彗尾沿管线左→右流动（无虚线）。**坑：新版 Chromium v135+ 默认停用 SMIL，`<animateTransform gradientTransform>` 不再驱动渐变，必须改 CSS transform 作用在 `<linearGradient>` 元素上平移其描边图案。**
  - 每管独立实/浅线（`PIPE_LINE_SOLID`）、星光点 `cx:0→200` 数据包动画（延迟 0/.8/1.6s）。
- **采集源管理页改版**（参照高保真原型）：主从布局=左卡片列表 + 右粘性详情面板（`SourceDetailPanel.vue`：基础信息/访问风控/解析配置/运行监控 spark + 近 12 次 produced/最近执行记录，全部真实数据）；新建弹窗**模式选择首屏**（快捷=站点预设栏目回填 / 自定义向导 / 简单 E3）；全局采集**健康热力图**（近 14 天，成功/部分失败/失败/未执行）；批量**导出清单 CSV**（BOM + 公式注入防护）；卡片/表格视图切换、跨视图勾选保留；删除 `MetricSparkCard/RingProgress/TaskTimelineItem` 死组件。
- 无新迁移 / 无新增环境变量；升级 `git pull && docker compose restart octoever` 即可。

## v0.32.0 — 爬虫生产加固收口 + 双受众策展（2026-08-31，50 commits）

### 爬虫板块弊病清单全清（module-description 第10节 A/B/C/D 层）

- **A 安全 / 数据完整性**
  - A1 采集源凭据脱敏（bfe0051）——`crawl/redact.py` 白名单剥 fetch 凭据，编辑留空不抹存量凭据，引擎仍读完整真值。
  - A2 告警 rule_id 加宽 VARCHAR(64)（17a6502）+ 巡检发送异常不写去重键、下一轮重试（此前渠道已发但历史不落、后续巡检被静默抑制）。
  - A3 Tenant.config 跨 store 并发写串行化（1282c42）——三 store 共享租户 RLock + SELECT FOR UPDATE + deepcopy 写回（TenantConfigStoreMixin）。
- **B 功能正确性（B1-B11 全修）**：落库数据库下拉断链（3134a90）、质量护栏全信号 low_text/dedup/ratio 接入闩锁与告警（5dc9bec）、robots 错误拒绝 + host 匹配归一 + XPath 审批放行三口径统一（07c36d5）、列表/sitemap/整站单页连接错误不再中断整轮（a6a38e0）、配额 check-then-act 原子占坑（7b02635）、update 子键同源钳制（6cc9e33）、抽取/直落两路径开关统一（2730115）、黑名单重定向 event_hook 事前拦（d7f4365）、调度重试配额耗尽退避到重置点（4d9b0ad）。
- **C 死配置 / 文档漂移**：to_rag 死键全链路移除（20eaad8）、模板 login_url/login_form 死键（1452147）、快照配置白名单补全 crawl/alerts（17d8430）、前端 SSRF 镜像消费开关（c26a825）、文档漂移修正（6cfb23c）。
- **D 结构 / 维护性**：采集源列表键单点事实源（5eac9b3）、大盘按源分页 + 目录扫描 TTL（820cf0b）、两套 get_tenant 收敛（9366080）、三份 DB URL 解析收拢 utils/db_url.py（12684b6）、schema 索引缓存 TTL/上限/并发锁（c2a5679）、GET_LOCK 失败改 fail-closed（37b75f9）、落库/版本恢复补列共用（3ae520c）、runner 告警共用（2e66ebc）、巡检去重账本独立 API（3aaa8ce）。

### 爬虫 UI 体验（E1-E7 + gaps 文档 A-F 全落地）

- E1 术语收敛：台账改称「站点档案」（86380ee）；E2 状态列去重（00b7e9d）。
- E3 两级界面 + 模板优先（1d4da14）——新建默认「简单模式」粘 URL → 自动识别（`POST /crawl/detect` + `crawl/detect.py`：抓一次目标页判类型/取标题/推荐模板）→ 保存；顶栏新建默认弹模板市场；空态引导卡补模板入口；识别推荐模板一键应用回填。
- E4 审批流可关（1cb8382）——`crawl_auto_approve` 开关（platform_settings，超管驾驶舱运行时切换），合规通过即自动批准启用。
- E5 loading/error 态补齐（53789e0）：配额加载态、列表骨架屏、详情深链竞态、刷新 busy 错位。
- E6 无障碍（6854d40）：8 弹窗补 role/aria + 图标按钮 aria-label。
- E7 硬编码色归位主题 token + 死 CSS 清理（07592f0）。
- gaps D/E 状态按角色折叠 + 空态示例引导（384fe06）——非超管只见「运行中/已停止/异常」折叠态，审批/启用细节灰色小字后缀；采集源/台账空态「这样开始」三步示例。

### 双受众策展路线（viewer 业务侧）

- **指标字典**（bccba99）：语义层加 definition/published，viewer 只读已发布字典，board 新增字典浏览视图。
- **已发布问题库**（3d9d70b）：收藏加 published 开关，board 问题库浏览视图。
- **指标级 ACL**（def9a4a）：visible_roles 角色白名单 + 按角色过滤字典与 NL2SQL 语义注入。
- **SSO-OIDC 单点登录**（223476f）：飞书/Lark + 标准 OIDC 双模式 provider，ticket 中转（JWT 不进 URL）、sso_flows 表 claim/redeem 原子一次性、供给规则（sub 命中→email 关联→自动建号）；配置指南 fe137dd。
- **点选即查**（5b2f3b4）：`POST /execute-curated` 服务端解析已发布来源 SQL，viewer 在问题库/看板点选即出图+表格（/execute 仍 analyst+，安全边界不放松）。

### 平台加固

- SMTP 密码 Fernet 对称加密（cbe3a3b）——独立 `EMAIL_ENCRYPTION_KEY`，与 JWT 解耦，存量懒迁移。
- RAG 重排异步化（819a0a7）——aretank 走 AsyncClient（共享 httpx.Client 线程不安全），落库失败清理孤儿文件。
- text_chars 回填失败退避重试 + 死信台账跨重启续跑（bc17e35）。
- 爬虫 UI 基础修复 G1-G4（e1ef73d/4c64cc2/e334647/77bd6f7）：状态语义「已启用→已通过」、恢复采集按钮、确认框组件化 + 焦点陷阱、loading/in-flight guard、任务历史服务端分页。
- 爬虫采集模块完整描述文档（ba9bb08）+ 第10节状态表全量同步（11e4e84/6591193）。

## v0.31.1 — 抽取与成本加固 + 可观测性 + 爬虫 P0/P1/P2（2026-08-30）

- 抽取引擎 DB 级任务乐观锁（b2da5b1）：claim_task 原子 UPDATE 跨 worker 单飞 + _build_model_llm 实例级配置。
- 成本存储切 MySQL/DB 后端（f6e3d80/cbcfe96）：即时写零丢失、脏 JSON 按行跳过、刷盘窗口收窄、优雅关闭兜底。
- NL2SQL 业务指标（3d2cd31）：缓存命中率/修复率/假阳率 → /metrics。
- i18n 抽象层（3e83850）+ toast 轻提示恢复（96f9e33）。
- 爬虫 P0/P1/P2 生产加固全量落地（f9ef640）：失败告警（仅终局）、调度链式重试退避、分布式锁（GET_LOCK + NullPool）、备份脚本、可观测性 trace_id + 5 指标、反爬自适应四层闸、内容质量护栏、任务历史客户端分页（a53aef9）、零停机发布编排演练（3fafdf5）。
- RAG embed 模型标记 + 集合自愈（4d32092）、knowledge_bases/doc_folders 进 alembic（d6aaa25）、doc 处理状态机（9de769a）、CI lint 真实闸（8b3a07f）。

## v0.31.0 — 数据源管理模块 + 爬虫板块主体（2026-08-30）

- **数据源管理模块**（9fa5fd2）：站点资产台账 sds_*（JSON config 零迁移），与 NL2SQL 落库连接 ds_* 严格区分；采集源归属联动强制主域名 + 域内种子。
- 爬虫前端重构：侧边栏 + 四视图（38aa2c3）；驾驶舱/采集源管理/任务历史三处体验修复（9738e47/630f02d/836200e）；编辑/新建改右侧抽屉（7cf6cc7）；必填校验 UX（e3357f5 系列）。
- 立即抓取落库 + crawl_runs 任务表 + 定时调度器（7e538c2）、试抓预览（da63edd）、详情页本源任务历史（b0f9966）、任务手动终止 + 失败 URL 样本（7a580f3）、结果导出 CSV（f83dcbc）、配置快照 + TTL（b98ecd7）。
- 配置补全：自定义请求头 + XPath 解析器 + cron 表达式可视化（94b1d8e）；全局域名黑名单（f11e501）；租户级每日抓取配额（e338c9e）；模板市场 + 资源大盘（27fcf94）；与抽取引擎默认解耦（50c4ffb）；闭环联动运行时开关 + meta 库持久化（e49bc66）；授权域名兼容完整 URL + 子域同判（007936b）；整站递归 whole_site（037f7f5）；授权域名可非必填（46679a8）。

## v0.30.0 — 多模型池 + 配置热生效 + P0 安全加固（2026-08-27~28）

- 多模型池按优先级故障切换（789d188）+ RAG/轻量模型接入池（ced7fbe）+ 日志标注实际输出模型（c4cc859）+ 模型调用关系图（a5e12af）+ 非 OpenAI 模型流式走原生 astream（e7cce89）。
- 配置热生效 + 脱敏密码兜底 + 测试 .env 隔离（8dd3ca4）——根治「保存后配置失效」。
- P0 五项安全加固 + 全模块评估落盘（108b75d）；max_rows 全链路接线（202bc46）。
- 查询 UX：输出格式 Segmented Control（d91186a 系列）、快捷键融入设置弹窗（6ac9d6d）、右侧栏宽度动态跟随（4e063e5）。
- 多租户自服务定位显性化：数据源管理一等入口 + 全局默认连接对非超管禁用（06fdffa）。

## v0.29.0 — 跨库 NL2SQL + RAG 过程展示（2026-08-25）

- 跨库 NL2SQL、RAG 过程展示、提取输出配置、多库内省缓存（5bd404e）。
- 数据库表概览（指纹缓存）+ meta/闲聊提示词迁移到模板存储（bdeaf50）、元数据问题自适应输出表结构卡片（2726a99）、闲聊专用 prompt + 按卡片渲染（c30bba6/b15873b/7435106）。

## v0.28.0 — 多轮上下文 + 检索/生成分层（2026-08-22）

- 多轮上下文改写 + 检索/生成分层（55e6ae7）；LLM 模板未注入 schema/few-shot 时兜底补齐（72c9deb）。

## v0.27.0 — 反诈 NL2SQL 幻觉治理 + 知识库检索重构（2026-08-20）

- 反诈语义预设 + 缓存自愈 + Schema 三层理解（35d0586），15 条脏缓存清理（维护脚本 seed_semantic_presets.py / clean_sql_cache.py）。
- 知识库检索质量：重排模块（0fbff73 系列，两段式检索 Top-K 50 / 精排 Top-K 10）、相似度阈值 + 混合检索权重（e18e76b）、Top-K 5~200 + 0 值修复（592f122）、embed 模型按库选择（6bc121c/576fad7）、切换 BGE-small-zh（9bc36ed）、检索结果跨文档分散防霸榜（0564fdf）、分块策略 UI 重构（04ef4ef 系列）。

---

## 部署要点（v0.31.1 → v0.32.0）

- **迁移**：新增表 sso_flows（SSO 票证）、semantic_metrics 增 definition/published/visible_roles、favorites 增 published、alert_history.rule_id 加宽 → 需 `alembic upgrade head`（meta 库 alembic 管理，create_all 是 no-op）。
- **新增环境变量**：`EMAIL_ENCRYPTION_KEY`（SMTP 密码 Fernet 加密密钥，独立于 JWT secret；未配置时懒迁移存量密文）；SSO 配置见 docs/sso-oidc-guide.md（`SSO_*` + 超管接口）。
- **爬虫开关**：`crawl_auto_approve`（默认 False）可在超管驾驶舱运行时切换；`CRAWL_ALLOW_INTERNAL_TARGETS` / `CRAWL_QUOTA_DAILY_PAGES` / `CRAWL_DOMAIN_BLACKLIST` 等沿用 v0.31。
- **升级方式**：代码改动走 `git pull && docker compose restart octoever`（源码 bind mount，无需重建镜像）；**`.env` 改动必须 `docker compose up -d` 重新创建容器**（restart 不刷新 env_file 注入的环境变量）。
