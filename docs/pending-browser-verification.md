559. 🆕 **「相似度构成」改成四组聚合条（手法 / 时空 / 目标 / 人员）+ 一行备注**（2026-11-30；用户：「右侧的进度条，主要展示：手法 / 时空 / 目标 / 人员这四维即可，下方备注依旧还是精简点」；只改 `packs/police/live.js` 的 `renderCluBasis`（新 `GROUPS` 常量 + 组内按各维权重加权平均 + 缺数据整组画虚线态），判据 `tests/test_investigation_shell_mine.py::test_right_column_is_summary_actions_and_cluster_cases` 改断言，变异 N28/N29/N33 重锚、新增 N34（时空只剩时间）、N35（最高档没变深）、N36（点卡跳顶）、N37/N38（左卡数字不分档）、N39（权重行被删）、N40（说明又变成常驻长文）；**纯静态壳，无 `.py` 改动、无需重启**）——⚠️ 浏览器未验，要看这几点（**覆盖第 558 条的第 4 / 6 / 13 小条**）：
   1. **恰好四根条**：顺序固定为「手法 / 时空 / 目标 / 人员」——手法取 `method`；**时空 = 案发时间与辖区地点的加权平均**；目标取 `target`；人员取 `actor`。⛔ 不再逐维各画一根（旧版会出现时间、地点、手法、陈述四根，且五维/七维时根数跟着变）。
   2. **每根条的注释**：得分 = 组内按各维权重加权平均（只算**实际有分**的维）；「权重 XX% · 贡献 Y.YY」里的权重是该组**实发**权重之和（v3 下 手法 18% / 时空 29% / 目标 12% / 人员 8%；某维缺数据时该项权重只算有分的部分）。
   3. **缺数据 ≠ 0 分**：后端下发 `score: null` 的组（当前快照是 v2 口径 ⇒ 「目标」「人员」两根）显示「**缺数据**」+「权重 XX% · 本次未参与打分」、进度条留空（虚线态），⛔ 一根 0% 的条。**重启 :8000 后点「立即挖掘」重跑一次**（快照带 `spec_version: "v3"`）这两根才会填上数字并参与深浅分档。
   4. **深浅六档**（用户：「10～50算低分，颜色最浅，然后50～70、70～75、75～80、80～85、85以上几个不同的颜色，由浅入深」）：<50% 最浅、50%–70%、70%–75%、75%–80%、80%–85%、≥85% 最重；**同一色相只调不透明度**（.30 / .43 / .56 / .69 / .83 / 1），深色模式下同样由浅入深，相邻两档要能一眼分开；判据是聚合后的组得分，不是单维。70% 起大号数字转深色，≥85% 数字走强调色。
   5. **加权模型块：常驻权重，说明收进 ⓘ**（同日，用户：「这个要不在加权模型右侧加个svg，悬停时显示这部分内容」「直接显示的应该是各部分维度的权重」）：标题「加权模型」右侧一颗 12px 描边 ⓘ，**鼠标悬停或键盘聚焦**才弹出气泡（向上开、宽度 ≤250px、不撑高卡片）；气泡里两行说明——①「综合分按各维权重相加，达到阈值 eps 0.70 才连边成簇。」②「仅展示手法 / 时空 / 目标 / 人员；陈述、金额计入综合分；过程序列、痕迹 / 关系 / 财物尚未接入（不参与打分）。」**常驻可见的是一句话说明**（同日，用户：「这句话请用自然语言描述下，不能只是放数字吧」）：「综合分主要看案发时间与地点（29%）、报案陈述原文（25%）、手法关键词（18%）；受害人群体（12%）、团伙角色构成（8%）、涉案金额（8%）作次要参考。」——权重前三进「主要看」、其余进「作次要参考」，按本次载荷实算并降序排，某维缺数据就整段不出现该项（六项全在时合计 100%）。⛔ 说明长文常驻、⛔ 颜色图例、⛔ 把「陈述/金额」说成没算（它们仍进综合分，只是不上条）。
   6. **别误伤**：左侧候选卡、研判摘要三段、簇内明细表、处置按钮均不变；四根条 + 备注在默认窗口下**仍不出竖向滚动条**（若出，按第 558 条第 9 款处理：先反馈截图，别缩字）。
   7. **点卡不跳顶**（同日，用户：「点击随便一张，然后可以看到详情，但是卡片侧怎么跳转到最上面去了」）：把左栏列表往下滚、点任意一张卡 ⇒ 右栏换成该簇详情，**左栏停在原来的滚动位置**；只有切页签（全部 / 待处置 / 已确认 / 已排除）才回到列表顶部。确认/排除后列表重载也应停在原位置附近（除非该簇被移到另一档、筛掉了）。
   8. **左卡数字也分六档**（同日，用户：「左侧卡片的相似度的数字的颜色，也和刚才进度条一样，分为几个色块」）：右上角相似度大数字与右栏条**同一套边界**（<50 / 50–70 / 70–75 / 75–80 / 80–85 / ≥85），同一色相只在明度上由浅入深（不透明度 .42 / .55 / .68 / .79 / .90 / 1）；相邻档要能一眼分开，深色模式下同样成立。「—」（未知/旧结果）仍是灰字，⛔ 参与分档、⛔ 画成 0%。

558. 🆕 **「簇详情与处置」两张卡：研判摘要改叙述 + 相似度构成重排**（2026-11-30；用户：「研判摘要，我觉得需要文本描述啊，大概200字左右吧。比如什么类型的案件，作案时段啥的，主要关注的是，为啥串并。而不是一些结构化的东西。最好分段展示」+「相似度构成，几块信息需要行高间距大点……上方就是进度条，不同值范围显示颜色尽可能有所差异，比如70以下浅一点，90就更深……下方就是加权模型的注释信息」；改 `packs/police/live.js`（`renderCluSummary` / `renderCluBasis` / `cluAdvice` / `cluTypeText` + `.clu-narr` / `.clu-bar` / `.clu-model` 样式）、`entity_graph/similarity_candidates.py`（簇带 `case_type`）、`utils/entity_graph_run_store.py`（trim 白名单加 `case_type/min_edge/max_edge`）；判据 `test_right_column_is_summary_actions_and_cluster_cases` 扩写 + 变异 N15 重锚、新增 N28；**演示库已重挖**（2026-11-30，558 起 / 20 组，载荷已带新键）；查看只需硬刷新，**之后从界面点挖掘前必须先重启 :8000**）——⚠️ 浏览器未验，要看这几点：
   1. **摘要三段、无清单**：上卡左栏是**成段文字**，不再是「规模/时间/空间/手法」的键值行。第一段说清「N 起、什么类型、案发于 X 至 Y（同一天会注明）」；第二段以「**为什么串并**」开头，讲**案子本身**——共同说法/手法词、报案陈述是否高度相似、案发地是否集中、报案时段是否有规律、时间跨度是否像持续作案；第三段只留整体相似度、连边阈值与处置建议（内聚/最弱边/簇内平均这些细节在右半「相似度构成」顶部一行，⛔ 在叙述里重复）。
   2. **类型名**：第一段「均为「刷单返利诈骗」」之类来自码表；码表未登记的码显示「类型 N（字典未登记）」，⛔ 猜名字。
   3. **历史处置行**：没有当前簇时第三段如实写「只剩处置记录（无明细与依据），相似强度未知」，⛔ 出现 0% 或虚构依据。
   4. **依据条分档**：四维各一块（间距明显加大）：名称 + 右侧大号百分比；进度条按得分分深浅——**<70% 最浅、70%–90% 中、≥90% 最深**；深色模式下同样能分出三档（只调强调色不透明度，不换色相）。
   5. **每维注释**：「权重 XX% · 贡献 Y.YY」一行灰字。
   6. **加权模型块 = 一句话**：条下方一行灰字「两起警情的相似度 = 案发时间 25% + 辖区地点 15% + 作案手段 25% + 报案陈述 35%（按本结果实发），按权重相加，达到阈值 eps 0.70 才连边成簇」；**没有颜色图例、没有得分口径长文**（用户：「简短一点，什么颜色就不需要了吧，一句话说明加权模型的权重不就行了吗」）。
   7. **别误伤**：左栏候选卡、明细表不变；旧快照（无 `case_type`）第一段只是少了类型名，⛔ 文案崩掉或显示 `undefined`。
   8. **卡底折叠块已撤**（同日，用户：「确认过的簇为什么会消失……这个是不是可以删掉了啊」）：上卡按钮与来源行下面**不再有**「确认过的簇为什么会消失」折叠块；同一事实挪到标题右侧状态标签（待确认/已确认/已排除）的**悬停提示**——鼠标停上去才出现「判断按簇 id（成员编号的哈希）记住：成员一变，id 就变……」。⛔ 「转待核」的后果仍由点击后的确认框说明（「转待核会删掉这个簇的处置记录」）。
   9. **「簇详情与处置」不滚**（同日，用户：「簇详情与处置不需要有下滑按钮吧」）：默认窗口（≥1180px 两栏布局）下，上卡内**不应出现竖向滚动条**，摘要三段 + 四个按钮 + 来源行与右侧四维条 + 一句话注释都在一屏内；为此行高 1.95→1.8、段距 10→8px、条间距 18→13px、加权注释收成一句。⚠️ 第 13 条又在这块加了一行「当前覆盖」，若因此出滚动条，同样按这条处理（反馈截图，别缩字）。⚠️ 若某分辨率下仍出滚动条，是高度预算不足，**别把文字再缩到看不清**，先反馈截图。
   10. **台账标题右侧的「上次更新时间」**（同日，用户：「串并处置台账 标题右侧把上次更新时间显示出来吧」）：左卡标题行右侧显示「候选 N · 已处置 M 条 · **更新于 MM-DD HH:mm**」；时刻取候选快照 `mined_at` / 研判运行 `created_at` / 最近一条处置 `updated_at` 三者较新者，⛔ 用「现在」冒充。确认/排除一簇后应**立刻变成本次操作时间**；从没挖过也没处置过时不显示时刻（只有数量）。
   11. **处置按钮加大**（同日，用户：「簇详情与处置 里面的几个按钮弄大点吧」）：四个按钮（确认串并 / 转待核 / 排除重复 / 生成串并报告）字号 12→13.5px、内边距 3×9→8×18px、高约 34px，默认 65% 栏宽下**排成一行不折行**；「生成串并报告」仍是禁用态（灰），「转待核」无处置记录时仍禁用。⛔ 全局 `.btn.sm` 不变（其它屏不受影响）。
   12. **第二段改讲「为什么串并」**（同日，用户：「这个更多是对指标的解读，我需要的是为什么要串并的解释啊」）：摘要第二段**不再出现**「四维中贡献最大的是「报案陈述」（得分 0.91 × 权重 35%），其次…」这类指标解读；改成案子层面的话——「原文里反复出现同一套说法——「私下转账」「保证金」「不发货」；报案陈述的经过高度相似，话术和步骤基本一致；案发地集中在「延安路」一带（10/18）；前后拉开 160 天，更像持续作案的系列案件，而不是偶然重合」。只有一条理由时结尾如实说「单看这一点还不足以定案，建议人工核对」，⛔ 硬说「这几方面同时吻合」。⚠️ 陈述/地点/时段三句都是**按门槛出现**的（陈述维度 ≥0.85/≥0.7、地点集中 ≥50%、时段集中 ≥60%、跨度 ≥30 天），不满足就不写。
   13. **加权模型如实写覆盖范围**（同日，用户指出四维（时间/地点/手法/陈述）对串并案意义有限，提出「核心四维 / LLM 增强维 / 证据关联维」三层设想；用户选定：**先如实标注 + 另出设计稿，不动相似度引擎**）：加权模型块在公式那一句下面**多一行灰字**——「当前覆盖：手法 / 时空 / 陈述语义；目标·人员、过程序列、对象画像、痕迹 / 关系 / 财物尚未接入 —— 未算的维度不参与打分。」⛔ 把计划中的维度说成已算；⛔ 写「支持」而不写「尚未接入」。判据 `test_right_column_is_summary_actions_and_cluster_cases` 加了 `"尚未接入"` / `"未算的维度不参与打分"` 两条断言，变异 N33（改成「已接入」）验证会红。分层设计稿见 `docs/case-similarity-model-layers.md`。

557. 🆕 **簇内警情明细改成真表格 + 表头排序**（2026-11-29；用户：「簇内警情明细，里面使用表格类型，需要有列明，并且列名可以支持排序的」；只改 `packs/police/live.js`：`CLU_COLS` / `cluSortBriefs` / `renderCluCases` 重写 + `onCluCasesClick` 监听绑在 `.card-bd` 容器上 + `cluState.sort`；判据 `test_cluster_case_table_is_a_real_table_with_sortable_headers` + 变异 N26/N27，N13 同步到新 `<td>` 标记；**同日追加：行高按用户要求加高到 1.5 倍（`td` 上下内边距 6→14px，行高 31.6→47.6px）**；**同日第二批：列名改「概要 / 相似度」、明细卡右上角加「N 起」、排序加第三档恢复默认**，为此后端 `similarity_candidates._case_summary`（原文截句，剥「报案人X称：」与开头时间套话）+ `entity_graph_run_store` trim 带 `summary` 键，演示库**已重挖**（2026-11-29 23:5x，558 起 / 20 组）；**纯静态壳 + 快照只读 ⇒ 看新数据不用重启，但之后从界面点挖掘前必须重启 :8000**）——⚠️ 浏览器未验，要看这几点：
   1. **真表格**：右下卡是 `<table>`，表头「案件编号 / 时间 / 地点 / **概要** / **相似度**」一直可见；表格区域滚动时**表头贴顶不滚走**（sticky，底色 `--surface-2` 与卡底可辨）。
   2. **点列名排序（三态）**：点「相似度」⇒ 高分在前 → 再点反向 → **第三次恢复默认**（箭头回到灰色 `↕`、行回到服务端顺序）；「时间/地点/概要」先升序；「案件编号」先降序。当前排序列字与箭头变强调色。
   3. **概要列**：显示的是**警情原文**（如「其通过闲鱼购买相机，对方发来商品链接并称…」），不是一串手法词；旧快照没有 `summary` 时回落手法词、⛔ 整列变「—」。
   4. **右上角规模**：明细卡标题行右边显示「**N 起**」（全簇规模）；空态显示「选中簇」。
   5. **缺值沉底**：相似度为「—」（0 分，无直连边）的行**无论升降序都在最后**，⛔ 升序时顶到第一行。
   6. **默认不动**：进屏时是服务端顺序；换一个簇**保留**同一排序；「另有 N 起未列出」的提示要写明「排序只在这些行内进行」。
   7. **别误伤**：左栏候选卡、右栏摘要/依据两张卡不受影响；表格窄屏（<1180px 单列布局）不横向溢出。

556. 🆕 **串并候选卡视觉重排（标题楷体 / 相似度加口径小字 / 卡片留白）**（2026-11-29；用户：「卡片内部标题字体稍大一点，然后相似度下方加中文相似度，字体小点显示即可。然后卡片渲染弄好看点。标题我希望用楷体或者等宽字体」；只改 `packs/police/live.js` 的 `ensureCluStyle` + `cluScore`，判据 `tests/test_investigation_shell_mine.py` 收 3 条 + 变异 N24/N25；**纯静态壳，无 `.py` 改动、无需重启**；**同日追加：标题字号 16.5→18px（用户：「左边卡片的标题名称字体再大点」）**）——⚠️ 浏览器未验，要看这几点：
   1. **标题**：左栏候选卡标题是**楷体**（macOS `Kaiti SC` / Windows `KaiTi`，Linux 回落 serif），字号 **18px**、单行不挤；真机确认「缴纳保证金·私下转账」这类 9~11 字标题不换行、不被右上角分数压到。
   2. **相似度**：右上角 26px 大数字 + `%`，**正下方**一行 10.5px 灰字「相似度」；未知仍是「—」+ 同一行小字（⛔ 画成 0%）。历史处置行同样有这行小字。
   3. **卡片观感**：内边距加大（15/16/14）、圆角 12px、候选卡左侧 3px 强调色竖条（非候选卡留同宽透明边 ⇒ 两列左边缘对齐）、标签与药丸上下留白不粘连；深色模式下灰字「相似度」可读（对比度分母是 `--c-bg` 非 `--c-surface`）。
   4. **别误伤**：金融 / 口岸包的 `.cluster-item` 卡片**不受影响**（新规则全部带 `.clu-grid` 前缀）。

555. 🆕 **全库串并挖掘（无线索、定期扫全库）· 角色信息设置窗新增「全库串并挖掘」分组**（2026-11-29；用户：「我是希望它自动去挖掘，手动研判是针对已有线索…基于全库的数据去发现挖掘」；后端 `entity_graph/similarity_mine.py`（配置 store + `run_once`）/ `entity_graph/scheduler.py`（`_tick_mine` / `run_mine_now`，与计划共用分布式锁）/ `utils/similarity_snapshot_store.py` + `models/utilities.py`（新表 `entity_graph_similarity_snapshots` + 启动建表腿）/ `utils/entity_graph_run_store.py`（`latest_similarity` 合并两源）/ `api/routes_investigation.py`（`GET/PUT /similarity/mine`、`POST /similarity/mine/run`）/ `alembic/versions/f9b2d4e6a8c1_*.py`；前端 `framework/framework.js`（`loadMineSection` / `paintMine` / `_mineAction` / `_mineSave` / `_mineRunNow`；`PUT` 返回 `started` 时提示「已保存并开始第一次扫描」）/ `framework/framework.css`（`.plan-edit[hidden]` + 设置窗视觉重排：520px 宽、分节细线 + 强调色竖条、主按钮「浅底强调色字」、输入框聚焦描边、状态行独立成块可换行）/ `packs/police/live.js`（串并屏空态与横幅主入口改为自动挖掘；「没跑过研判」但有挖掘结果时右卡改口，不再说「没有候选簇」）；**「关 → 开」保存时后端立刻踢一轮首扫**（`PUT` 改 async，`before.enabled` 判转换）；判据 `tests/test_investigation_similarity_mine.py` 12 条 + 变异 M1~M10、`tests/test_investigation_shell_mine.py` 13 条 + 变异 N1~N11、`tests/test_investigation_shell_palette.py` 收紧 1 条 + 变异 PD6/PD8、`tests/test_alembic_entity_graph_similarity_snapshots_migration.py` 4 条 + 变异 F1~F3；**有 `.py` 改动 ⇒ 请重启 :8000；静态壳无构建**）—— ⚠️ 浏览器未验，六件事要实际点一遍：
   1. **入口与形态**：左下角账号 → 页面正中窗口（520px 宽、圆角 + 轻阴影 + 背景微模糊；标题下有一行说明「配色只影响你自己的屏；定时研判与全库挖掘按空间保存」），配色 / 定时研判下面出现「**全库串并挖掘**」分组（分组标题前有一小截强调色竖条、上方一条分隔细线）；点「设置」展开后能看到：说明句（无需线索、不建图、不调模型）、启用勾选、cron 输入 + 4 个预设（每天 02:00 / 每天 08:00 / 每 6 小时 / 每周一 02:00）、数据范围（0 = 不限 = 全库）、「立即挖掘一次」「保存」（保存是浅底强调色描边的主按钮）。**再点一次「设置」表单必须收起**（此前 `.plan-edit` 的 `display:flex` 盖掉 `hidden`，表单一直摊着）。
   2. **开屏不读、展开才读**：刷新页面 Network 里**没有** `GET /api/v1/investigation/similarity/mine`；第一次展开窗口才出现，之后每次展开重读。
   3. **从没挖过**：状态行是标题下方**独立一行**（可换行、不被省略号截断），显示「结果：从没挖过（还没有任何结果，不等于 0 组）」+「定时：等待首次触发」；⛔ 不能显示「聚出 0 组」。失败时这一行变红。
   4. **立即挖一次**：点它 ⇒ `POST /api/v1/investigation/similarity/mine/run` 返回 `started=true`，提示「已开始挖掘…」；再连点 ⇒ 若上一次未完，提示「上一次挖掘还在跑 —— 本次没有重复启动」（⛔ 说成已开始）。跑完到「重复警情与串并」刷新：左栏出现候选簇，横幅显示「读入 N 起，聚出 M 组」；研判图谱那一次运行**没有**发生时也必须能看到（这是本批的核心）。
   5. **保存与三态**：打开启用 + 范围 0 → 保存 ⇒ `PUT /api/v1/investigation/similarity/mine` body 带 `{enabled, cron, recent_days}`；**若是「关 → 开」，响应 `started=true`、提示「已保存，并已开始第一次扫描」，不用等凌晨**（已启用时改时间/范围不重跑）；保存后状态行立刻更新；保存失败时服务端 `detail` 要显示出来、表单不收起。若全库案件超过 800 ⇒ 状态行显示「最近一次未跑成：too_many_cases」，串并屏横幅显示原因码，⛔ 不是「0 组」。
   6. **执行身份**：用 A 账号打开开关，换 B 账号看设置 ⇒ 「保存」不会把执行身份改成 B（只有第一次**启用**时记下的人生效）；A 离开空间后下一次触发应自动停用并在状态行说明原因（不会用系统身份继续扫）。
   ⚠️ 默认关闭（成本面）；「研判运行顺带算相似度」仍是另一个开关，两个都开才会在研判右栏与串并屏同时出现结果。清理：快照表每租户只留最近 20 份。
   📌 **本机已为 `default` 空间以 `admin` 身份打开**（`entity_graph_mine = {enabled: true, cron: "0 2 * * *", recent_days: 0}`），并已手工跑过首扫：**读入 558 起、聚出 20 组**（`bigram`/本地嵌入，无模型费用）。串并屏刷新即可看到，⛔ 不需要再跑研判图谱。
   ⚠️「关 → 开 即刻首扫」是本轮新增的 `.py`（`PUT` 改 async）⇒ **重启 :8000 后才生效**；已挖出的结果不依赖它。
   🆕 **左右栏重排（同日，用户：「左侧宽度再加一半……右侧上下两部分：上部分详情+研判摘要+操作按钮，右边相似度构成，这两块一张卡；下方簇内警情明细」；再补「上下各一半区域，页面整体不要滚，左侧台账内部卡片可以滚」）**：整屏高度锁 `calc(100vh - 30px)`（**只减 content 自己的上 padding 22 + 下 padding 8**；⚠️ 2026-11-29 初版写成 `calc(100vh - 86px)`，多减了顶栏 56 —— 本页顶栏被 `framework.js::switch` 隐藏，结果底部空出 56px，用户实测「底部空隙太大」⇒ 已改，判据 N17），`.content:has(.clu-grid){overflow:hidden;padding-bottom:8px}` ⇒ **页面本身不出滚动条、底部留白收紧**；右栏上下两张卡各占 **50%（`grid-template-rows:1fr 1fr`）**，右侧两张卡的 `.card-bd` 内部 `overflow-y:auto`；**左栏台账改成「上半截固定 + 只有列表滚」**（用户：「上方的卡片能不能固定不要滑动，滑动的只是下方的具体卡片」）：统计条 / 来源提示 / 筛选页签进 `.clu-fixed`（`flex:none`），候选项列表进 `.clu-scroll`（`flex:1;min-height:0;overflow-y:auto`），左卡 `.card-bd` 自身 `overflow:hidden`、内边距交给两段；空态长文案同骨架（否则被裁）。判据 N18。左栏 `340px → 510px`（`.clu-grid`），右栏单列两张卡——
   · 🆕 **台账卡重做（同日，用户：「标题需要有实质信息啊，你比如手法相似，那么究竟是什么手法呢」「内部的案件编号……不需要展示吧」「右上角应该是对应的相似度，需要字体大点」「操作按钮不需要，只需要建议，用提示药丸，显示建议与几起警情」）**：卡片 = ① 标题（服务端 `build_candidates` 从**簇心案件原文**截的一段手法短语，目标 8~15 字，如「破坏U型锁入室盗窃」——⛔ 模型总结、⛔ 词表拼接；剥句首主语（嫌疑人/被害人/经查…）、遇标点停；截不出则回落 `methods` 词、再回落 label）② 右上角大字相似度 `.clu-score`（24px，未知画 `—`）③ 一行概况（`time_from ~ time_to` + 辖区）④ **重点标签**（`.clu-tags`：贡献最大的一维「手法吻合 0.92」/「深夜 6/10」或「跨 4 个时段」/「文一西路 5/10」或「分布 3 个地点」，按服务端 `evidence`+`time_buckets`+`streets` 现拼，不同簇自然不同）⑤ 一颗建议药丸（≥85% 建议并案 / ≥75% 建议复核 / 其余建议人工研判 / 无置信度=证据不足，后接「N 起警情」）。**卡片里不再有**成员编号 chips、四维 `0.25×0.51` 分值、确认/排除按钮（处置只在右栏）。旧快照没有 `methods/districts/time_*` ⇒ 标题回落 label、概况只有件数 ⇒ **需重启后重新挖掘一次**。判据 `test_ledger_card_is_title_score_and_suggestion_only`（含 N22/N23）/ `test_cluster_title_is_a_phrase_from_the_case_text` + N19/N20/N21/P4~P7。
   · **上卡「簇详情与处置」**：左半是**研判摘要**（规模 / 时间跨度 / 空间分布 / 共同手法 top3 / 最像的一维 / 置信·内聚，全部由 `member_briefs` + `evidence` 现算，⛔ 不写「同一团伙」这类结论）+ 四个按钮（确认串并 / 转待核[无记录时禁用] / 排除重复 / 生成串并报告[禁用并注明未接出件]）+ 一行来源三态；右半是**相似度构成**（四维 `权重 × 得分` 条）；上卡内左右两栏按 **65% / 35%**（`minmax(0,1.3fr) minmax(0,0.7fr)`）。
   · **下卡「簇内警情明细」**：宽表 `编号 / 时间 / 地点 / 手法 / 与簇心`（数据来自瘦身载荷新增的 `member_briefs`，`build_candidates()` 从已算特征里带出，**零模型调用**）。
   点左栏卡片即换选中（默认第一条「待处置」）；机制六步卡、独立扫描卡与「处置口径」卡撤掉（"簇 id 会变"移进上卡 `<details>`）。历史处置行没有校验数 ⇒ 摘要写「只剩处置记录（无明细与依据）」，⛔ 不画 0%。
   判据：`tests/test_investigation_shell_mine.py` 15 条 / 变异 N12~N15、`tests/test_entity_graph_similarity_ledger.py` +2 条 / 变异 P1~P2、`tests/test_entity_graph_similarity.py` +2 条 / 变异 P3。**有 `.py` 改动 ⇒ 重启 :8000；重启后要再点一次「立即挖掘一次」**——旧快照只有成员编号，明细表会如实写「只存了成员编号（旧结果）」。
   ⚠️ 明细只列前 60 起/簇，超出时屏上写「另有 N 起未列出」（不静默截断）；`members` 仍是**纯 id 数组**，首判提交形状不变。「生成串并报告」**未接**：仓里没有从簇出报告的端点（报告出件走「报告」屏的自由生成，需目标卡+规划两步），已按禁用+说明呈现，⛔ 别做成点了没反应的假按钮。
   · 🆕 **演示库警情叙述（同日，用户：「报警内容、警情信息，都是一大段文本的，文字大概在100～300字符左右」）**：原来 `case_report.report_content` 2078 条里 2075 条是同一句 24 字样板，而它正是**相似度文本的第一来源**（`case_text_sql` COALESCE 顺序：报案正文 → 受害人描述 → 摘要）⇒ 先前所有案件「文本相似」恒等、卡片标题只能退回手法词。`scripts/seed_demo_case_db.py` 新增 `case_narrative()`（按案件类型 10 套三段式模板，随机数由 `case_id` 派生）+ `_backfill_narratives()`（只补 `<100` 字的行 ⇒ 幂等），已跑：报案正文 2075 条 / 受害人描述 2123 条，现为 **100~204 字、平均 170、逐案不同**（3 条原有长文本保留）。判据 `tests/test_demo_seed_narratives.py` 4 条。**看效果仍需重启 :8000 后「立即挖掘一次」**；⚠️ 文本维度有了真实内容后，同类型同辖区案件更容易过 `eps=0.70`（演示阈值不是真实标定）。`case_info.case_summary` 未改（它是摘要，且被 `_normalize_case_types` 每次重写）。

554. 🆕 **账号弹窗升级为「显示 + 定时研判」设置面板 · 计划「数据范围（最近 N 天）」（2026-11-29；用户：「这个设置，我建议是放在角色信息里面，角色信息点击后有个编辑窗口，而不是现在只显示背景色彩」；`framework/framework.js`（`mountPaletteSwitch` 改 `role="dialog"`、`loadPlanSection` / `paintPlans` / `_planItemHTML` / `_planAction` / `_planSave` / `escHtml`）、`framework/framework.css`（`.palette-sec-hd` / `.plan-*`，菜单 `max-height` + `overflow:auto`）、`framework/inv-ops.js`（计划表单 `#plRecent` + 卡片「范围：」）、后端 `utils/investigation_plan_store.py`（`recent_days` 0~3650）、`entity_graph/scheduler.py`（`plan_time_range` → `RunnerContext.time_from/time_to`）、`entity_graph/similarity_run.py`（按请求时间范围取数）、`api/routes_investigation.py`（`PlanRequest.recent_days`）；判据 `tests/test_investigation_shell_palette.py` 新 5 条 + `tests/test_investigation_shell_plans.py` 新 1 条 + `tests/test_investigation_plans.py` 新 4 条 + `tests/test_entity_graph_similarity_run.py` 新 2 条；变异 PD1~PD7 / P9 / P10（plans）/ S5-T1~T2；**有 `.py` 改动 ⇒ 请重启 :8000；静态壳无构建**）—— ⚠️ 浏览器未验，六件事要实际点一遍：
   1. **账号行 + 窗口形态**：侧栏底部账号行是**头像在左、名字/角色在右**（左对齐、长名字省略号；⛔ 竖排居中）。点它 ⇒ **页面正中**弹出带遮罩的编辑窗口（标题「显示与研判设置」+ 右上角 ×），里面有「显示（配色）」与「定时研判」两个分组（⛔ 只有配色菜单、⛔ 贴侧栏底边弹）；内容多于视口时**窗口自己滚**；点 × / 点遮罩空白处 / Esc 都能关，关掉后**页面能正常点**（⚠️ 遮罩漏 `[hidden]{display:none}` 时会变成一层点不透的透明层，零报错）。
   2. **开屏不打计划接口**：刷新页面，Network 里**没有** `GET /api/v1/investigation/plans`；第一次展开面板才出现（之后每次展开都重读）。
   3. **有一～两条计划**：每条显示 名称 · `每天 07:30` 这类触发时间（认不出就原样显示 cron）· `范围 最近 N 天 / 不限` · `已暂停`；点「编辑」就地展开：cron 输入框 + 4 个预设（每天 07:30 / 每天 09:00 / 工作日 08:30 / 每周一 08:00）+ 数据范围 + 启用勾选 + 保存。
   4. **保存**：改范围 7 天 → 保存 ⇒ `POST /api/v1/investigation/plans` body **带 `name/question/cron/seeds/max_runs_per_day/recent_days/enabled` 全部字段**（漏一个就被整条替换清空），列表重读后显示「范围 最近 7 天」；计划名里打 `"<b>x</b>"` 保存后 ⇒ 卡片**原样显示文字**、不变成粗体/不拆版（转义）。
   5. **读失败 ≠ 没有计划**：用无权限角色（或停掉后端）展开 ⇒ 写「本空间没有开通研判模块（或当前角色看不到计划）—— 这不等于「没有计划」。」或「读取计划失败：HTTP xxx」，⛔ 显示「本空间还没有自动研判计划」；后端真没计划时才显示那句空态。
   6. **数据范围真的生效**：同时把范围设 7 天与 0（不限）各跑一次定时/试跑 ⇒ 研判请求里的时间范围应分别是「近 7 天」与包默认（公安 180 天），且串并取数的 SQL 上界跟着变（运行台账 `source.since` / 右栏「本次案件相似组」）。
   ⚠️ 面板里**只改频次/时间点/范围/启用**；新建、试跑、删除仍在「自动研判」页（「管理全部计划 →」只在有该页的行业包里出现）。

553. 🆕 **研判图谱右栏第 5 块「案例知识检索 + 审核/入库」（S8b，2026-11-29；`entity_graph/case_knowledge.py`（`search`）/ `api/routes_entity_graph.py`（`POST /knowledge/search`、`/knowledge/entries…`）/ `models/utilities.py` + 迁移 `e8a1c3d5f7b9`（S8a 表）/ `packs/police/live.js`（`setupKnowledge` / `searchKnowledge` / `paintKnowledge` / `loadKnowledgeEntries` / `paintKnowledgeReviews` / `knowReviewAction`）；判据 `tests/test_entity_graph_case_knowledge_search.py` 9 条 + 变异 S8b-1~9；**有 `.py` 改动 ⇒ 请重启 :8000；静态壳无构建**）—— ⚠️ 浏览器未验，五件事要实际点一遍：
   1. **开关关（默认）**：研判页右栏**不该**出现「案例知识检索」卡 —— 前端先探 `GET /knowledge/entries?limit=1`，404 就整块 `hidden`（⛔ 出现空壳或「0 条」）；
   2. **开关开、还没有入库条目**：卡**在**，下半「案例库：待审核 0 · 已入库 0」+ 空态一句；输入关键词点「检索」⇒ 应出琥珀提示「本空间还没有已入库的案例知识…」+ 原因码 `kb_not_configured`（⛔ 写成「0 条」）；
   3. **审核入库**：在「重复警情与串并」确认一簇 → 回研判页「刷新」⇒ 出现**待审核**行（虚线边）→ 点「编辑」改标题/摘要/处置要点 → 保存 → 点「审核入库」并确认 ⇒ 行变「已入库」；检索该关键词应出结果卡：标题 / 来源（`确认并案`）/ `N 起` / 分数 / 摘要，**且草稿与已撤下的条目绝不出现**；
   4. **丢弃与失效**：另造一份草稿点「丢弃草稿」⇒ 行消失（⛔ 残留）；对已入库行点「失效」⇒ 行消失、检索立刻查不到；对照接口直调一个不存在的 id 丢弃 ⇒ 界面**必须报错**，⛔ 显示「已丢弃」；
   5. **查不到**：合法空 ⇒ 写「没有匹配的已入库案例 —— 0 条是一个结果，不是失败。」；检索异常 ⇒ 写「这次没查成」+ 原因，⛔ 两者不能长得一样。
   ⚠️ 编辑 v1 **只改 title/summary/playbook**，tags 仍由后端生成（屏上不给改）。S8b 未跑真实检索质量（recall@k 归 S8c）。

552. 🆕 **研判图谱右栏「本次案件相似组」· 隐性特征状态行**（2026-11-29；`packs/police/live.js`（`implicitNote`）/ `entity_graph/implicit_features.py` / `similarity_run.py`；判据 `tests/test_entity_graph_implicit_features.py` 10 条 + `tests/test_entity_graph_similarity_run.py` 新 3 条 + `tests/test_police_sources_runs_wiring.py` 新 1 条 + 变异 S3-1~4 / SW14；**有 `.py` 改动 ⇒ 请重启 :8000；静态壳无构建**）—— ⚠️ 浏览器未验，三件事要实际点一遍：
   1. **开关关（默认）**：相似组卡里**不该**多出任何「隐性特征」行（后端不下发那两个键）——加了一行字就是错的；
   2. **开关开、抽成**：应出现一行灰字 `隐性特征：已并入手法维度（N 起 · 缓存命中 H · 模型调用 C）`；
   3. **开关开、超预算 / 抽失败**：应出现琥珀字 `隐性特征本次没有抽：<原因>` 或 `隐性特征未并入（只用手法词表）：有 M 起没抽成 · 抽成 N 起 · 原因码 …`，且**簇照样画出来**（隐性特征是增强面，⛔ 不许阻断）。
   ⚠️ 本批**没有跑真实模型**（付费调用另行授权）⇒ 上面第 2/3 种状态只能靠改开关 + 阈值观察，真效果未证。

551. 🆕 **串并屏 · 列出最近一次运行的**真候选簇**（2026-11-29；`models/utilities.py`（`similarity_payload` 列 + `ensure_*` 补列腿） / `utils/entity_graph_run_store.py`（`trim_similarity_payload` / `latest_similarity` / `record` 落 JSON） / `api/routes_entity_graph.py`（`GET /entity-graph/similarity/candidates`） / `alembic/versions/d3e5f7a9c1b2_*.py` / `packs/police/live.js`；判据 `tests/test_entity_graph_similarity_ledger.py` 新 3 条 + `tests/test_entity_graph_runs.py` 新 1 条 + `tests/test_alembic_entity_graph_similarity_migration.py` 新 1 条 + `tests/test_police_sources_runs_wiring.py` 新 1 条 + 变异 SW9/SW12/SW13；**有 `.py` 改动 ⇒ 请重启 :8000；静态壳无构建**）—— ⚠️ 浏览器未验**：
     · **改了什么**：候选簇以前只随 `done` 帧现算、脚本一刷新就没，串并屏只能读处置留痕。现在每次运行把**瘦身候选簇**（簇 id / 名称 / 规模 / 置信 / 内聚 / 成员案件 id / 四维依据 + `params` / `case_count`）落进台账新列 `similarity_payload`（⛔ 不存节点、边、行样本；MySQL 用 `LONGTEXT`），串并屏左栏把它们列成「待处置」真对象，可就地确认/排除。
     · **要验**：① 开相似度开关 → 在「研判图谱」跑一次 → 回到「重复警情与串并」：左栏顶部「本次候选簇 N / 待处置 M / 已确认 / 已排除」，候选卡有名称、`成员 N 起 · 置信 xx% · 内聚 x.xx`、成员 chips、`权重×得分` 药丸；② 点「确认并案」⇒ Network `POST /api/v1/investigation/clusters/decision`，body **带 `members`**（字符串案件 id 数组，≥2）；再点「排除」/「转待核」⇒ body **不带 `members`**（改判保留库里那份）、转待核走 `DELETE`；③ 三态横幅：开关关/没跑 ⇒「最近一次运行没有相似度结果」（⛔ 不是「0 组」），降级 ⇒ 原因码，算过但无相似 ⇒「0 组是合法结论」；④ 刷新页面后候选仍在（读的是台账，不是内存）；⑤ 历史处置行（这次候选里没有的旧簇）仍列在「全部」里，标题仍是 `簇 <code>id</code>`。
     · **口径**：`latest_similarity` 取**最近一条带 JSON 的行**（开关关几天再打开，上次候选仍有效），⛔ 不是「最近一行」；`/runs` 列表**不下发** `similarity_payload`（列表形状不变）；迁移 `d3e5f7a9c1b2` 接在 `c1e3f5a7b9d2` 后，老行 `NULL` = 没有候选簇，⛔ 回填。

550. 🆕 **研判壳 · 「重复警情与串并」整页重设计（2026-11-29；`packs/police/views.js` 的 `clusters()` 骨架 + `live.js` 的 `ensureCluStyle` / `cluChips` / `decisionCard` / `paintCluList` / `renderCluRun` / `renderCluFlow` / `onCluClick` / `delSafe` / `loadClusters`；判据 `tests/test_police_sources_runs_wiring.py` 新 1 条 + 变异 SW12；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）—— ⚠️ 浏览器未验**：
     · **左卡「串并处置台账」= 真数据**：顶部 4 格统计（处置过的簇 / 已确认 / 已排除 / 涉及案件去重，旧记录没成员时写「涉及案件（未记）」）；下面三个页签（全部/已确认/已排除）只做前端筛选；每张卡显示簇 id、状态标签、`成员 N 起 · 处置人 · 时间`、成员 chips（**前 12 个 + 剩余数**；旧行写「这次处置没记成员」）、备注，以及**就地按钮**：确认并案 / 排除 / 转待核。
     · **要验**：① 统计条四个数字与后端 `/clusters/decisions` 一致（尤其「涉及案件去重」；老行没有 `members` ⇒ 显示「未记」）；② 点页签能筛选且计数正确；③ 点「确认并案/排除」⇒ Network `POST /api/v1/investigation/clusters/decision`，body 只有 `cluster_id/decision/note`、**⛔ 不带 `members`**（带了空数组会抹掉库里旧成员）；④ 点「转待核」⇒ 先弹确认框，再 `DELETE /clusters/decisions/<id>`，卡从列表消失，统计条跟着减；⑤ 失败时卡顶出现红色提示、按钮恢复可点。
     · **右栏三卡**：①「最近一次研判」= 运行台账统计 + 相似度**三态**（已算 N 起 M 组 / 未跑成+原因码 / 未跑），⛔ 未跑不能画成 0 组；②「串并是怎么算出来的」= 六步机制说明（取数/抽特征/算相似/分组/处置/回测）；③「处置口径」= 覆盖、转待核=删行、簇 id 成员一变就变。
     · **幂等**：处置后前端会重跑 `loadClusters`，此时左卡标题已是「串并处置台账」⇒ 标题查找**两种都认**，⛔ 旧版只认原题会导致处置后整屏空白。
     · **口径**：这一屏**读不到候选簇明细**（候选随每次运行的 `done` 下发、不落库）⇒ 空态与右上都要把人指去「研判图谱」右栏「本次串并候选」，⛔ 编一份候选簇。

549. 🆕 **研判 S5 · 案件相似度上屏（`done.similarity`，2026-11-29；`entity_graph/similarity_run.py` / `domain_pack.py` / `session.py` / `config.py` / `settings_registry.py` / `utils/entity_graph_run_store.py` / `utils/entity_graph_cluster_store.py` / `models/utilities.py` / `models/base.py` / `alembic/versions/c1e3f5a7b9d2_*.py` / `api/routes_investigation.py` / `packs/police/live.js` / `views.js` / `data.js`；判据 `tests/test_entity_graph_similarity_run.py` 8 + `tests/test_entity_graph_similarity_ledger.py` 7 + `tests/test_alembic_entity_graph_similarity_migration.py` 4 + `tests/test_investigation_shell_graph.py` 新 1 条与变异 S5-1；**有 `.py` 改动 ⇒ 需重启 :8000；静态壳无构建**）—— ⚠️ 浏览器未验**：
     · **要验的四件事**：① 平台配置打开「研判图谱：案件串并相似度开关」后跑一次 ⇒ 右栏「本次案件相似组」展开能看到组卡（标题旁「N 组」），组卡里的 `权重×得分` 与后端 `params` 一致；② 开关关 ⇒ 该卡写「本次运行**没有**案件相似度结果…是没算」（⛔ 不能是「0 组」）；③ 案件数超上限/案件表不可见 ⇒ 写「未跑成」+ 原因码（`too_many_cases` / `table_not_visible`…）；④ 点「确认并案」⇒ Network 里 POST body **带 `members`**（案件 id 数组），串并屏「最近一次」行出现「读入 N 起，聚出 M 组」。
     · **三态纪律**：`done` 里没有 `similarity` 键 = 没跑（台账 `similarity_evaluated=NULL`）；`evaluated:false` = 跑了没成（原因码）；`evaluated:true` + `clusters:[]` = 合法 0 组。⛔ 三者画成同一种空态就是把未知说成已知。
     · **串并屏换壳**：`views.js::clusters` 的「簇 C-021 成员明细」与「串并依据 · 四维权重 35/25/20/20」已撤（那是编的）；`data.js` 的 `clusters/clusterMembers/clusterWeights` 三键一并删除。卡片外壳与 `重复警情聚类 · 串并研判` 标题保留（`loadClusters` 靠它找卡）。
     · **口径**：取数窗口 = 领域包 `max_days`（公安 180 天），超过 `entity_graph_similarity_max_cases`（默认 800）**整块降级、不采样**；嵌入失败 ⇒ `text_mode=bigram` 并如实回报。

548. 🆕 **研判壳 · 研判图谱三栏化：点步骤 → 右侧详情卡；整页按视口定高、不出下滑条**（2026-11-29 用户两轮：「运行之后能看到每一步的具体信息、可看到详情，目前信息有点冗余而且杂乱」→「点击具体步骤应该在右侧出来一张卡片，展示详情。然后整体图谱这个页面不要下划按钮」；`packs/police/live.js` 的 `ensureGpStyle` / 页面骨架 / `paintSteps` / `paintDetail` / `openDetail` / `handleEvent` / `applyDone`；判据 `tests/test_investigation_shell_graph.py` 新增 3 条 + M4~M8；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **步骤行两行化**：第一行「第 N 步 · 状态（成功绿 / 失败红）· 标记 · 行数/耗时」，第二行是这一步的 **purpose**（原来 purpose 只在详情里，列表上全是「第 3 步 · 完成 · 12 ms」，看下来不知道在查什么）。标记：`已查无`（负证据，琥珀）/ `被拦` / `失败`（红）/ `截断`（琥珀）。
     · **详情 = 右栏独立一列卡片（与调度原来的三栏一致）**：`.gp-work` 默认两栏（图 | 步骤 340px）；点任意一步 ⇒ `has-detail` 切三栏（图 | 步骤 320px | 详情 380px），详情卡默认 `hidden`、`#gpDetailClose` 关掉后图重新变宽；重跑时 `resetRunState()` 自动收起。**⛔ 不再自动选中步骤**（只有点才开卡，跑的时候图保持宽）。
     · **详情内容**：步号+状态 → 行数 / 耗时 / 模型耗时 / 推进或回连 → purpose → 意图（负证据的 `intent`，并写明「查回 0 行 ≠ 没查」）→ 闸门 + `hints` 列表 → 失败归因（`cause` + `cause_detail`）→ 截断 / 被列级权限裁掉的列数 → **SQL + 绑定参数** → **结果行表格**（后端 `_MAX_DRAWER_ROWS=20`，超出写明「只显示前 N 行」）。「没有结果行」三态分开说：被拒 ≠ 失败 ≠ 0 行。
     · **数据原本就在流里，是壳没接**：`step_sql` 带 `params`、`step_result` 带 `columns/rows/trimmed_count`、`done.steps` 也带前 20 行与 `hints/cause_detail`；壳原先只存 purpose/sql/state/row_count/elapsed_ms/llm_ms ⇒ 这次只补前端存储与渲染，⛔ 没改后端。
     · **页面不滚**：`.gp-page{height:calc(100vh - 100px)}`（56px 顶栏 + `.content` 上下 22px），中栏 `.gp-stepscol` 自己 `overflow-y:auto`，画布由固定 520px 改 `flex:1`（`min-height:220px`）。详情卡开合后 `requestAnimationFrame(gpFit)` ⇒ `echarts.resize()`。
     · **中栏瘦身**：步骤列表 / 研判结论（原「这次运行」，2026-11-29 用户：「这个可以改个名称嘛」⇒ 改名）常开，串并 / 资金链 / 实体归一 **3 张** `<details class="card gp-fold">` 默认折叠（计数照填）。原「已查无（负证据）」独立卡也已取消 —— 明细并进「这次运行」的总结面（见第三轮）。
     · **画布下方图例长文整块删除**（用户第三轮：「为啥下方又这么一大段乱七八糟的：实体：… 关系：… 是不是可以删掉」）：原 `paintLegendText` 列的是领域包**全量**实体与关系（多数并不在本次图里），占高度又不回答「这张图里有什么」。现在只剩 `#gpMore` 的 `title`「边宽只在同种关系内可比（跨关系不可比）」（仅当边带强度），`#gpLegend` / `.gp-legend` / `paintLegendText` 全删；`gs.legend` 仍供「起始实体」数据列表。M9 钉住。
     · **已做的验证**（含第三轮后终值）：`test_investigation_shell_graph.py` **25 passed**；`test_investigation_shell_workbench_actions.py` + `test_police_sources_runs_wiring.py` **18 passed**；M4（步骤行不显示目的）/ M5（折叠卡摊回常开）/ M5b（历史运行卡回来）/ M6（丢掉 `step_sql` 参数）/ M7（点步骤不切三栏）/ M8（详情卡默认占一列）/ M9（图例长文挂回）/ M10（这次运行只堆 stats）/ M11（失败步不进总结）/ M12（负证据点不开）/ M13（负证据明细从总结消失）逐条如期红、逐字节还原、还原后复跑绿；`node --check live.js` 绿。
     · **2026-11-29 第三轮（用户：「右侧的历史运行有必要展示嘛？都打不开，我觉得就没有必要了啊。另外就是下面这两个：这次运行：除了附件外能不能先总结一下呢 已查无（负证据）：不清楚是啥意义」）**：
       - **删「历史运行」卡**：它只把 `/api/v1/entity-graph/runs` 的元数据就地摊开（`gs.runsOpen`），点开也**进不去那一次运行**；运行台账在总览/驾驶舱另有独立入口。⇒ 整车删掉：`<details>` 块（`#gpRuns`/`#gpRunTag`）、`loadRuns()` 及三处调用、`[data-run]` 点击分支、`gs.runsOpen`、`.gp-run*` 样式、`fmtRunTime`/`runStateText`。`fmtRunMs` 保留（结论卡要用）。
       - **「研判结论」（原「这次运行」）先给总结再给附件**：`paintConcl()` 先写一句人话 —— 「共 N 步，图上得到 X 个实体、Y 条关系（含 Z 条模型自选），用时 T」；再补「其中：n 步查过但没有数据 · n 步被策略拦截 · n 步失败 · n 步结果被截断」（**只列非零项**，计数从 `gs.order`/`gs.rows` 的 state 与 `gs.negatives` 现算，⛔ 不从 `stats` 猜）；然后终止原因、悬挂边、模型结论、提示词版本；**最后**才是「取证摘要 .md / 证据包 zip」。M10（又只堆 stats）/ M11（失败步不进总结）钉住。
       - **负证据不再单开一张卡**（用户紧接着追问：「查过但没有…我在想是不是可以不要，如果真没有，在『这次运行』不是也可以展示的吗」）：删掉「查过但没有」整张卡（`#gpNeg`/`#gpNegTag`/`paintNegatives()` 及其调用），明细改为 `paintConcl()` 的 `negs` 分支 —— 计数行下方写明「查过但没有数据的步骤（这些步骤**查了**、但确实**没有数据** ——『查过没有』不等于『没查』。点一条打开那一步的详情）」，逐条仍带 `data-negstep`，点一条 ⇒ 右栏详情卡打开那一步（与点步骤同一路径）。M12（条目点不开）/ M13（明细从总结里消失）钉住。
     · **2026-11-29 第四轮（用户：「高级选项还是放在输入框右侧吧，这个选项的表单也要好好优化美化下」）**：
       - **位置**：输入行改为 `.gp-askline` = 左 `textarea` + 右 `.gp-askacts` 操作列（**主操作在上**：`开始研判` → `高级选项` → `停止`）；原提示「真跑一次会调用模型并消耗额度；结果图不落库，刷新即丢」按用户要求删除。`<details class="gp-adv">` 整个撤掉，换成 `<div class="gp-advpanel" id="gpAdv" hidden>`，由 `setAdvOpen(open)` 统一切 `hidden`/`aria-expanded`/`▸▾`；图上「当起点」回填后仍 `setAdvOpen(true)`。
       - **表单重排**：面板内分两段 —— ①「起始实体」（标签 + 说明「每个实体要『类型 + 值』两条」+ 三列网格 `140px / 1fr / 32px` 的种子行 + 左对齐的「+ 添加起始实体」）；②「跳数 / 步数」两列 `.gp-field`（标签 + 数字框 + 一句解释「关系往外扩展的层数 / 模型最多查几步」）。输入框底色用 `--panel` 压在 `--surface-2` 面板上，聚焦描边走 `--accent`；删除按钮悬停变红。面板 `[hidden]{display:none}`（`display:flex` 会盖掉 UA 的 hidden）。
       - **判据/变异同步**：`test_advanced_params_are_collapsed_and_reopen_on_seed_fill` 改为断言 `.gp-askline`、`gpAdvBtn` 在 `gpQ` 之后、面板默认 `hidden`、`setAdvOpen(true)`、五处表单分组片段；M2 改成「面板常开」、M3 改成「当起点后不展开」。
     · **2026-11-29 第五轮（用户：「跳数、步数。能不能改下名称啊。然后默认值显示出来，不然不知道多少」）**：
       - **改名**：`跳数` → **`关系层数`**，`步数` → **`最多查询次数`**（后者提示「一次 = 生成 + 查库」）。后端台账/终止消息里的「跳数预算」「步数」不变（那是运行口径，不是表单标签）。
       - **默认值与上限显示**：`GET /api/v1/entity-graph/pack` 新增 `budgets`（`depth / steps / max_depth / max_steps`，由新函数 `entity_graph/session.py::budget_limits()` 每次现读平台配置；`budgets()` 改为复用它，避免两份口径）。壳在 `loadPackIdentity` 里回填：输入框 `placeholder="默认 N"`、`max="上限"`、`title="不填就用平台默认 N（上限 M）"`，字段说明追加「（默认 N，上限 M）」。🔴 **壳里 ⛔ 写死 2 / 8** —— 平台配置可改，写死会与真正执行值静默分叉。读不到 `/pack` 时保留「默认」两个字，不猜数字。
       - **判据/变异**：`test_advanced_params_are_collapsed_and_reopen_on_seed_fill` 增补改名与回填断言；`test_entity_graph_pack_identity.py` 新增 `test_pack_endpoint_exposes_budget_defaults`（形状 + 与 `budget_limits()` 逐值相等）；M14（默认值不回填）/ PK4（端点不下发 budgets）钉住。
       - 🔴 **本批改了 `.py`（`session.py` / `routes_entity_graph.py`）⇒ 请重启 :8000**；未重启时 `/pack` 没有 `budgets`，表单只显示「默认」。
     · **第六轮（2026-11-29 用户：「起始实体这个类型能不能也变成可选的呢」）**：类型从自由输入 + `<datalist>` 改为 `<select>`。
       - 可选项 = 本空间**生效**领域包的节点类型，标签形如 `手机号（phone）`；首项「选择类型…」（值 `""`）。
       - 🔴 **开屏就异步读 `GET /api/v1/entity-graph/legend`**（`loadSeedLegend()`，开屏一次 + 展开「高级选项」时补读）——⛔ 只靠 `query_started` 带图例的话，**第一次研判之前下拉没有任何选项**（端点 docstring 里记的就是这个失败模式）。
       - 词表外的当前值（旧种子 / 自定义）显示为 `xxx（词表外）` 并保持选中 ⇒ ⛔ 静默变成空值。词表后到（异步）时重填每个下拉并保留选中值。
       - 判据：`test_advanced_params_are_collapsed_and_reopen_on_seed_fill` 增补 select/词表外/legend 读取断言；M15（select 退回 input）。
       - ⚠️ 未验（浏览器）：140px 列宽下 `手机号（phone）` 是否被截断到看不清、深色模式原生下拉箭头与 `background:var(--panel)` 的观感、macOS 原生 select 弹层配色。
     · **第七轮（2026-11-29 用户：「研判结论会不会过于简单，只是描述了一下而已，我觉得需要调用模型，简要概括下吧」/「大概 100～150 个字，不能太多」）**：
       - 「研判结论」顶部先放一段**模型写的中文概括**（100~150 字，覆盖步数/实体/关系/耗时与本次基本情况），后面才是原有统计、异常、负证据、附件。
       - 后端 `POST /api/v1/entity-graph/runs/{run_id}/summary`：事实**只读本空间台账行**（问题/规模/终止/步骤目的），🔴 前端只传 `run_id`，⛔ 不传统计或文本（否则任意文本可进计费模型）；即便开了 `keep_sql`，概括也**不取 SQL**。
       - `done.run_id` = 台账行 id（`session._record_run` 写入后带进 `done`）；台账未启用/写失败 ⇒ 前端如实显示「简要概括不可用」。模型失败 ⇒ 503，前端显示「没有生成」+ 原因，⛔ 不编一句总结。
       - 图与步骤先画出来，概括后到（生成中/失败/不可用三态）；重跑后旧响应由 `gpNarrSeq` + `gs.runId` 双闸丢弃。
       - 判据：`tests/test_entity_graph_runs.py` 新增 6 条（提示词不含 SQL/行样本、清理截断、跨空间 404、成功/503、台账 id 带回、`iter_events` 把 id 放进 done）；壳判据 + M16/M17。
       - 🔴 **本批改了 `.py`（`session.py` / `routes_entity_graph.py` / `entity_graph_run_store.py` / 新 `entity_graph/narrate.py`）⇒ 请重启 :8000**；未重启时 `/runs/{id}/summary` 404。每次生成概括都会调用模型（计费标签 `entity_graph`）。
       - ⚠️ 未验（浏览器）：概括后到时结论卡是否跳动/遮挡附件按钮；长概括（截到 200 字）在窄栏（340px）的换行；模型失败时 503 文案的表现；台账关闭时「不可用」文案。
     · **第八轮（2026-11-29 用户：「为啥现在图上边关系没有显示出来呢」→ 澄清「有连线，但没写关系名称」）**：研判图默认在每条关系线上写关系名。
       - 根因：共享图谱规格 `framework/entity-graph-option.js` 只在**小图（边 ≤12）**或**选中某步**时显示边标签 ⇒ 图上几十条边就是一片没名字的线（画布下方那份关系图例早先也已删掉）。
       - 共享模块加参数 `showEdgeNames`（🔴 **默认 `false`** ⇒ 对话内嵌卡口径逐字节不变），研判壳工具条新增「关系名」开关并**默认打开**、显式传 `true`；关掉即回到老口径。
       - 判据：`test_edge_names_are_written_on_the_line_by_default`（默认开 / 参数接线 / 点击重画 / 共享模块默认 false / 壳内副本与上游逐字节一致）+ M18（模块不认参数）/ M19（壳没接线）。
       - **零 `.py` 改动 ⇒ 不用重启**（静态壳无构建，浏览器强刷即可）。
       - ⚠️ 未验（浏览器）：大图（几十~120 条边）全写关系名时的糊成一片程度与是否要自动降级、边标签与节点标签互相压住的观感、深色模式下 `textBorderWidth:2` 光晕在密集线上的噪点感、「关系名」按钮在 1280 宽工具条上是否换行。
     · **第九轮（2026-11-29 用户：「点击高级选项，表单是在输入框下方展示的…能不能在右侧展示，就输入框右侧」）**：高级选项面板从输入行下方改为**输入行右侧**。
       - 结构：新增 `.gp-askrow{display:flex;align-items:stretch}`，一行三块 = 输入框（flex:1）| 操作列（116px）| 面板（`flex:0 0 400px`，`max-height:340px` 内滚）；面板仍默认 `hidden`，收起时不占位。
       - 🆕 **同批第二修**（用户：「增加起始实体，整体高度会变高，但是输入框高度不变我觉得视觉体验不好」）：`align-items` 从 `flex-start` 改 **`stretch`**，面板加种子长高时输入框与操作列跟着拉高（`.gp-askline` 内部本来就是 stretch）；M22 钉住。
       - 窄屏 ≤1180：`.gp-askrow` 换行，面板整块下一行占满宽（退回旧观感，⛔ 不把输入框压没）。
       - 判据：`test_advanced_params_are_collapsed_and_reopen_on_seed_fill` 增补 askrow/CSS/面板位于行内且在闭合之前 + M20（`.gp-askrow` 退回 `display:block`）。
       - **零 `.py` 改动 ⇒ 不用重启**（静态壳无构建）。
       - ⚠️ 未验（浏览器）：面板 400px 在 1280/1440 宽下与 116px 操作列并排后输入框的实际宽度（长 placeholder 是否被压成两行）；`max-height:340px` + 5 个种子行时的内滚条观感；1180 临界宽度处换行时的跳变；面板与输入框顶部对齐（`align-items:flex-start`）后操作列三颗按钮的垂直位置；深色模式下面板 `--surface-2` 与卡底的层次。
     · **第十轮（2026-11-29 用户：「关系层数、最多查询次数…随意输入超过默认值的，还是按照默认值上限来对吗？能不能超过自动改为默认值呢」→ 选定「改成上限」）**：两个预算框超限自动改写。
       - 原行为：服务端 `session.clamp_budget` 把超上限的值**静默夹到上限**（当时的默认 2/8、上限 5/20），运行开始提示「预算被夹到上限」；但输入框仍显示原值 ⇒ 框里 99、实际跑 5。超过默认但在上限内照常按填的数跑。
       - 🆕 **同批改了出厂默认值**（用户：「关系层数默认为 5，最大调整为 8；查询次数默认 10，最大 30」）：`config.py` 四个键 + `session.budget_limits` 回落值；对话里 `agent_tool_entity_graph_timeout` 120→150 同步（步数变多，外层预算不跟着抬 ⇒ 最后一步常跑不完）。🔴 **本批改了 `.py` ⇒ 请重启 :8000**；若「平台配置 › 研判图谱」里存过覆盖值，覆盖值仍优先（要新默认就点「恢复默认」或把四个数改成 5/8/10/30）。
       - 现行为：失焦 / 变更 / 点「开始研判」时，`clampBudgetField()` 把框内值改写为**上限**（低于下限改 1；非数字清空），并在 `#gpNote` 说明一句；🔴 不在输入过程中夹（打「50」会先变成 5），上限仍只认 `/pack` 的 `el.max`。
       - 判据：`test_advanced_params_are_collapsed_and_reopen_on_seed_fill` 增补夹值函数/两个框接线/提交前夹值早于读值 + M21（删掉 `v = max`）。
       - **零 `.py` 改动 ⇒ 不用重启**。
       - ⚠️ 未验（浏览器）：改写的提示是否在点开始时被 `note("")` 抢掉；`type=number` 下粘贴小数/负数的改写；浏览器原生 `max` 校验气泡与自动改写是否打架。
     · **第十一轮（2026-11-29 用户：「信息量有点大，哪些是必须要的呢」）**：图工具条去拥挤。
       - 第一排只留**每次看图都用**的四样：复位 / 存图 / 图内查找 / 更多 ▾（缩放走滚轮或菜单）。
       - 低频开关收进「更多 ▾」浮层：放大 / 缩小 / 画全量 / 关系名 / 连孤立点 / 路径模式 / 时间窗；点菜单项或点外面收起，chip 的 `on` 状态保留。🔴 **没有删任何功能**，所有 id 与事件原样。
       - 判据：`test_toolbar_keeps_only_daily_controls_and_menu_holds_the_rest` + M23（菜单默认展开）/ M24（点外面不收起）。
       - **零 `.py` 改动 ⇒ 不用重启**。
       - ⚠️ 未验（浏览器）：菜单浮层在画布上方（`z-index:30`）与卡片阴影的层次、1280 宽第一排（复位+存图+150px 查找框+查找+清除亮+更多）是否挤成两行、深色模式菜单底与卡底的对比、菜单盖住画布时点「放大」后 z 序是否仍正确、菜单展开时点画布节点是否只收菜单不误触详情。
     · **第十二轮（2026-11-29 用户：「我觉得除了研判总览顶部有一个搜索框，以及铃铛外，其他 tab 页面不需要吧」→ 澄清「应该只有研判总览里面有，其他页面不需要顶部这些信息。然后返回工作台，我建议替换掉目前左下角那个所谓的档案台，毕竟现在点击个人信息就是更换档案台风格啊」）**：顶栏只在「研判总览」出现；「返回工作台」从顶栏搬到左下角，占用原「档案台」配色按钮那一格。
       - `framework.js::switch()` 按当前页切**整条顶栏**（搜索 + 铃铛）显隐：`overview` 显示、其余页藏；🔴 用**内联 `display`**，⛔ `hidden` 属性 —— `.topbar{display:flex}` 会盖掉隐藏属性（写了等于没写、顶栏照样在）。
       - 左下角：`mountPaletteSwitch()` 在侧栏底部（`sidebarFoot` 之后）挂 `<a class="side-back" href="/">← 返回工作台</a>`，样式进 `framework.css`（`.side-back`，只用 token）。**配色菜单保留**，可见入口只剩账号行（`#sideUser` 的点击委托照旧；另补 `role=button` / `tabindex` / `aria-haspopup` / `aria-expanded` 与 Enter/Space）。原「档案台」按钮 `#paletteBtn` 不再渲染（`paintPaletteSwitch` 对它是空判）。
       - 🆕 **同日第二刀（用户：「返回工作台按钮设计一下，现在不太搭」→「居中更好吧」）**：第一版是带边框的小方块，贴在账号块下面像临时的；改成**侧栏整行**——`.palette-side` 去左右内边距，`.side-back` 用 `border-top` 分隔线 + 整行 `padding:9px 16px` + hover `background:var(--side-hover)`（与 `.nav-item` 同一套 token），箭头 hover 左移 2px；**内容居中**（`justify-content:center`，左对齐在 216px 侧栏里像导航残项）；配色菜单加 `margin:0 8px` 内收（`left/right:0` 不变，向上开）。判据 `test_side_back_looks_like_a_sidebar_row` + TB6（去 hover 底色）/ TB7（退回左对齐）。
       - 🆕 **同日第三刀（用户：「个人信息以及数据源都居中试试」→「有点难看，你想想怎么美观点」）**：最终形态 = **竖排账号卡** `.user{flex-direction:column;align-items:center;gap:7px}`（头像在上、名字/角色在下，角色小一号）+ hover 一层 `.user:hover{background:var(--side-hover)}`（账号行是配色菜单入口，要有可点感）；`.sidebar-foot{text-align:center;padding:16px 14px}`；数据源短标签改成 `display:flex;justify-content:center;gap:5px`、**不再自带上分隔线**（只留「返回工作台」那条，否则 216px 页脚被两条线切碎）。判据 `test_sidebar_foot_is_centered`（竖排+居中+数据源行无 border-top）+ TB8（退回横排）/ TB9（页脚左对齐）/ TB10（数据源行加回分隔线）。
       - 🆕 **同日第四刀（用户：「研判图谱等其他 tab 页把顶部的信息删掉之后，下方的表格、卡片等内容是不是需要重新布局下呢。你比如图谱里面实体关系图下方突然距离底部空距太大了」）**：顶栏消失后，**整屏页的高度算式**要同步去掉 56px 顶栏项 —— 框架 `.workbench` `calc(100vh - 56px - 44px)` → `calc(100vh - 44px)`；金融/港口 `.workbench` `…- 56px - 44px - 30px - 48px` → `…- 44px - 30px - 48px`；公安 `.gp-page` `calc(100vh - 100px)` → `calc(100vh - 44px)`；三包报告库列表 `max-height:calc(100vh - 232px)` → `calc(100vh - 176px)`。其余 tab 是流式卡片（`.content` 自己滚），顶栏消失后自然多出 56px，不需要单独改布局。判据 `test_full_height_pages_do_not_reserve_the_hidden_topbar` + TB11（工作台）/ TB12（报告库列表）；`test_investigation_shell_graph.py` 的 gp-page 断言更新 + M25。相关四份 **58 passed**。
       - Ctrl+K 先判顶栏可见性：藏了就直接返回（不拦快捷键、不把焦点吸进看不见的输入框）。
       - 判据：`tests/test_investigation_shell_topbar.py`（顶栏只在 overview / 内联 display 非 hidden / 守卫在 `focus()` 之前 / 三入口顶栏都还有铃铛 / `side-back` 挂在侧栏且三入口顶栏不含返回链接 / 三包 `home` 与导航首项都是 `overview`）+ TB1~TB5（hidden / 恒真 / 去守卫 / 链接没挂回 / 链接又回顶栏）；`tests/test_investigation_industry_entry.py` 改名 `test_shell_returns_to_workbench_from_sidebar` + M6 重写；`tests/test_industry_entry_admin.py` 的 I5 改指 `side-back`；`tests/test_investigation_shell_palette.py` 的无障碍断言改为 `setAttribute` 形式。全部逐条如期红、逐字节还原、还原后复跑绿。
       - **零 `.py` 改动 ⇒ 不用重启**（静态壳无构建）。
       - ⚠️ 未验（浏览器）：非总览页顶栏消失后内容区是否上移 56px 且不闪；左下角「返回工作台」整行的上分隔线与账号/数据源块的距离、hover 底色与导航行是否同感、箭头位移幅度；配色菜单内收 8px 后与账号块的左右对齐；点账号行弹菜单时向上覆盖账号块是否挡视线、账号行有无「可点」感；`#sideUser` 重写后键盘焦点/Enter 是否仍可用；三入口（公安/金融/港口）表现是否一致；**顶栏消失后**图谱页画布在 1080/1440 高度下是否真的铺到底、工作台（金融/港口）与报告库列表底部是否还留空带、`warnStrip` 红条出现时的高度是否刚好不滚。
     · ⚠️ **未验（浏览器）**：① `calc(100vh - 100px)` 在浏览器地址栏/缩放/`warnStrip` 红条出现时是否仍刚好不滚（红条是额外高度，极端下会多出一点滚动）；② 三栏（图 ~470px + 320 + 380）在 1280/1440 宽下的挤压，窄屏（≤1080px）是否该退两栏；③ 中栏内滚与步骤列表 42vh 的组合；④ 详情卡开合时图 `resize()` 的时序（会不会留一块空白）；⑤ 结果行表格 sticky 表头、列宽截断与横向滚动（明/暗 × 三套配色）；⑥ 关卡的 × 与 `.card-hd` 右缘对齐；⑦ 真跑一次时「被拒」步的 SQL 与 hints 显示；⑧ 总结句在 0 步/全部失败/只有悬挂边等极端数据下的排版；⑨ 负证据明细（可能十几条）把「研判结论」卡片顶长后，中栏滚动与附件按钮的可达性；⑩ 输入行右侧 116px 操作列在 1280 宽 / 长 placeholder 下的高度匹配，以及高级选项面板展开后（尤其 5 个种子行）图谱区被压到 `min-height` 时的观感；⑪ 面板内数字框在明/暗 × 三套配色下的边框与底色层次；⑫ 预算默认值回填后的 placeholder「默认 2」/「默认 8」在两列窄框里是否被截断，以及 `max` 属性触发浏览器校验时的提示位置。⛔ 别写成已验。
     · **第十三轮（2026-11-29 用户：「这个实体关系图里面的时间筛选，我不清楚他的意义是啥啊。一般来说，不应该是询问的时候选上时间段嘛，而不是生成了之后去筛选，这也不会有结果啊」）**：时间范围从「画完再筛」改成**提问条件**。
       - 原行为（A2 时间窗）：图工具条「更多 › 时间窗」+ 起止日期条，只把区间完全落在窗外的边**变暗**（opacity 0.08），⛔ 不删点、⛔ 不重查 —— 用户说「这也不会有结果」是对的：它只是读图辅助，不是筛选。
       - 现行为：高级选项加「起始日期 / 截止日期」（`#gpTimeFrom/#gpTimeTo`），随请求发 `time_from/time_to`；后端 `session.time_range` 归一成 `YYYY-MM-DD`（写错 / 起止颠倒 ⇒ 400，⛔ 静默丢），进 `RunnerContext` → `prompt.system_prompt` 的「本次时间范围」块（教模型把 `:t_from/:t_to` 写进 SQL 的 `params`；表没有时间列要如实说明；整段落在窗外要换条件）。**两端都空 ⇒ 提示词逐字节不变**（前缀缓存不动）。
       - 画完的变暗保留但**不可手动调**：范围只认 `query_started` 回显（`gs.timeFrom/timeTo`），图工具条不再有「时间窗」开关；`#gpMore` 只报「窗外 N 条变暗」（悬浮提示写清「以提问时选的为准、只变暗不删点、只统计已画出的边」）。
       - 判据：`tests/test_investigation_shell_graph.py::test_time_range_is_chosen_when_asking_not_after_the_run`（框在工作区之前 / 提交真的发 / 只认回显 / 无「画完再筛」开关 / 颠倒早失败 / 只统计已画出的边）+ M26/M27/M28；`tests/test_entity_graph_runner.py` 三条（提示词块与逐字节不变 / `session.time_range` 非法值 / `query_started` 回显）+ EGT1~EGT4。两文件 **63 passed**；四条前端变异与四条后端变异逐条如期红、逐字节还原、还原后复跑绿。
       - 🔴 **本批改了 `.py`（`prompt.py` / `session.py` / `runner.py` / `routes_entity_graph.py`）⇒ 请重启 :8000**。
       - ⚠️ 未验（浏览器）：日期框在高级选项两列里的宽度与原生日历图标（明/暗 × 三套配色）；只填一端时图上的变暗边界（用日期极值补齐）；起止颠倒的提示是否被 `note("")` 抢掉；真跑一次时模型是否真的把 `:t_from/:t_to` 写进 SQL（提示词有效性与演示库时间列覆盖面）；`#gpMore` 的「窗外 N 条变暗」在 0 条时是否仍占位。
     · **第十四轮（2026-11-29 用户：「实体关系图右侧有个—…运行完了之后，是不是应该把 下载取证摘要.md、导出证据包.zip 放在这边呢。然后研判结论里面就不要出现了…这样更显目」）**：两个导出按钮从「研判结论」搬到**图卡头右侧**。
       - 现行为：卡头改 `<h3>实体关系图</h3><div class="gp-hdright"><span class="more" id="gpMore">—</span><span class="gp-hdacts" id="gpHdActs"></span></div>`；`paintHdActs()` 只在 `gs.done` 存在之后画按钮（⛔ 跑之前没有「导出半份包」的入口），brief 为空时用「无取证摘要」（带 title）替代按钮而不是静默消失；`#gpOutNote`（zip 成败提示）随之搬进卡头。`data-sig` 防重画：概括后到时 `paintConcl` 会再调 `paintHdActs`，若正在导出，重画会把禁用态与提示抹掉。`#gpConcl` 里两个按钮全删。
       - 判据：`tests/test_investigation_shell_graph.py::test_export_buttons_live_in_the_graph_card_header_after_a_run` + M29（不画卡头）/ M30（无 done 也画）/ M31（去掉 data-sig 防重画）；结论那条用例不再断言按钮顺序。**29 passed**；三条变异逐条如期红、逐字节还原、还原后复跑绿。
       - **零 `.py` 改动 ⇒ 不用重启**（静态壳无构建）。
       - ⚠️ 未验（浏览器）：`gpMore` 计数 + 两个按钮在 1280 宽卡头里是否挤成两行（`.gp-hdacts` 空时是否真的不占 gap）；深色/三套配色下卡头 `.btn sm` 的对比度；导出失败的长原因在 `max-width:190px` 里折行后是否把卡头撑高；「无取证摘要」与按钮并存时的视觉权重（是否该给灰字一个弱化的图标位）；概括后到是否真的没有再抹掉「打包中…」。

547. 🆕 **研判壳 · 「研判工作台」并入「研判图谱」（2026-11-29 用户：「目前研判图谱这个和研判工作台有啥区别嘛，在我看来，没啥区别啊」→ 选定「合并成一屏」；`packs/police/{manifest,views,live}.js`；判据 `tests/test_investigation_shell_graph.py` 改写 1 条 + 新增 2 条 + M1/M2/M3、G2 字面量更新；`tests/test_investigation_shell_workbench_actions.py` 整份改写（W1~W4）；`tests/test_police_sources_runs_wiring.py` 改写 1 条 + SW9；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **为什么合并**：两页调**同一个** `POST /api/v1/entity-graph/query`、产出同一份「步骤 / 图 / 结论」；工作台只是少了参数与图上工具，另外多一个证据包 zip。两个导航入口会让人以为它们是两种能力。
     · **导航**：`manifest.js` 删除 `{id:"workbench", label:"研判工作台"}`；`views.js` 删除 `workbench()` 页与 `afterRender.workbench`（原模板里的线索/结论/置信度 0.87 全是原型编的），交叉链接 `#workbench` 全部改为 `#graph`；`LOADERS` 去掉 `workbench`。
     · **图谱页默认形态**：保留一句话输入 + 「开始研判」；起始实体 / 跳数 / 步数 / 加种子折进「高级选项」，默认收起（当时是 `<details>`；2026-11-29 第四轮改为输入框右侧按钮 + 下方面板，见 #548）。图内「当起点」回填后 `adv.open = true`（否则用户看不见刚填的起点）。
     · **证据包 zip 搬入**：「这次运行」卡新增 `data-gp="zip"`，导出体仍是 `evidencePayload(gs.done)` 原样；失败写到 `#gpOutNote`，按钮从「打包中…」恢复。按钮只在 `paintConcl` 的 done 分支渲染 ⇒ 跑之前不存在导出半份包的入口。
     · **删掉的工作台专属代码**（约 650 行）：`wbChart` / `wbDone` / `wbDecisions` / `startRun` / `loadWorkbench` / `injectWorkbenchStyle` / `drawGraph` / `conclusionHTML` / `mdLite` / 候选簇处置块；`disposeChart()` 从 `FW.switch` 摘除（只剩 `disposeGp()`）。共享的 `unmanageEdgeLabels` / `downloadBlob` / `evidencePayload` 保留。
     · **文案同步**：串并屏三处「先在『研判工作台』跑一次、右栏『候选簇处置』」改为「『研判图谱』跑一次、右栏『本次串并候选』」；总览预警空态不再给 `#workbench` 链接。
     · **已做的验证**：`test_investigation_shell_graph.py` / `test_investigation_shell_workbench_actions.py` / `test_police_sources_runs_wiring.py` **38 passed**；`test_investigation_shell_overview.py` / `test_port_pack_live.py` **31 passed**；M1（导航加回工作台）/ M2（参数不折叠）/ M3（当起点后不展开）/ G2（换页不释放画布）/ W1（导出不挡空 done）/ W2（重跑不清 done）/ W3（导出丢摘要）/ W4（zip 写进静态骨架）/ SW9（串并屏指回看图处置）逐条如期红、逐字节还原、还原后复跑绿；`node --check` 三个 JS 文件绿。
     · ⚠️ **未验（浏览器）**：① 「高级选项」展开/收起后种子行、数字框的间距与分隔线观感（明/暗 × 三套配色）；② 折叠态下 `summary` 的 `▸/▾` 字形是否清晰、点击热区是否够大；③ 图上「当起点」⇒ 自动展开后是否滚动到可见位置；④ 导出 zip 真下载、失败提示（断网/403）是否出现在按钮右侧；⑤ 顶栏导航少一项后其余七项的排布是否仍均匀；⑥ 窄屏（≤1080px）下 `gp-side` 380px 与主图是否仍不挤。⛔ 别写成已验。
     · **金融 / 港口同步（同日第二刀）**：两包各只有**一屏图谱**（金融按账号展开交易关系、港口按单证/企业/船展开关联图），不存在可合并的重复页 ⇒ 只做 IA 同名：`manifest.js` 的显示名 `研判工作台` → **`研判图谱`**（`id` 仍是 `workbench`，`LOADERS` 与测试都按它接线）。`views.js` 段落注释、港口 `__INV_DATA_NOTE__` 文案同步。判据：两包各加 1 条（`label: "研判图谱"` 且代码里无 `label: "研判工作台"`）+ F9 / L11（改回工作台）如期红。⚠️ 两页**仍是确定性 `/execute` 展开**（⛔ 不是模型研判），名字对齐不等于能力对齐。

546. 🆕 **研判壳 · 金融/港口包页脚按公安包口径对齐（2026-11-29 用户：「然后其他两个场景也开始吧」；`packs/finance/{manifest,live}.js`、`packs/port/{manifest,live}.js`、`boot.js` 注释；判据 `tests/{test_finance_pack_live,test_port_pack_live}.py` 各加 4 条断言 + F7/F8、L9/L10；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **页脚同构**：`finance` / `port` 的 `foot` 由「数据源状态行在前 + 账号两行」改为「**账号块**（中文角色同一行）→ 细分隔线 → **一行**数据源短标签」；领域包名/版本号两包都**不再进侧栏**。
     · **心跳短标签**：两包的 `paintSourceHealth` 与公安包同款 —— 短标签 `数据源 N/M` / `未配置` / `待探测` / `已关闭` / `读取失败`，完整口径（在线/已探测/未探测、探测间隔、`r.error`）进 `title`。
     · **领域包核对改红条**：两包原先**只有**页脚那一行彩色状态（没有 `#packMismatch`）；删页脚行前先把红条补上（与公安包同一套 `warnStrip`：中文解释、`--tag-red-bg` / `--red` token），否则错配会变成静默。一致时零渲染，读取失败只进控制台（`[live:fin]` / `[live:port]` 前缀）。
     · **角色文案**：两包补 `ROLE_TEXT`（超级管理员/管理员/分析师/编辑者/查看者），原始码进 `box.title`。
     · **判据**：两包各加「账号先于 `#srcHealth`」「manifest/live 都不得有 `#packIdentity`」「短标签 `short = "数据源 N/M"`」「全句落 `line.title`」四条；F2/L2 的变异字面量随新 foot 更新；新增 F7/F8、L9/L10（页脚糊回整句 / 领域包名又回侧栏）逐条如期红、逐字节还原、还原后复跑绿。
     · **已做的验证**：金融/港口/公安页脚 + 总览 + 行业入口 + 领域包身份六份 **65 passed**；`node --check` 四个 JS 文件绿。
     · ⚠️ **未验（浏览器）**：① 三个包切换后页脚结构与间距是否一致（同一份 `framework.css` 规则 `.user + .src-status`）；② 金融/港口各自配色下分隔线与小字对比度；③ 两包领域包**真错配**时红条出现、侧栏不多行；④ 两包总览「数据源」卡与页脚短标签是否同时翻面。⛔ 别写成已验。

545. 🆕 **研判壳侧栏页脚 · 账号优先 + 只留一行数据源短标签（领域包名/版本号删除）（2026-11-29 用户三轮：「左下角个人信息怎么乱七八糟的信息这么多的？」→「『公安 · 涉诈研判 · v1.0.0』这个没必要的，删掉吧」→「数据源 2/2 这个还是加回来吧」；`packs/police/manifest.js` 的 `foot`、`packs/police/live.js` 的 `loadSourceHealth` / `paintSourceHealth` / `loadIdentity` / `loadPackIdentity`、`framework/framework.css`、`boot.js` 注释；判据 `tests/test_police_sources_runs_wiring.py` 改写 2 条 + SW1/SW10/SW11；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **乱在哪（改前）**：账号块底下紧跟着「数据源健康：在线 2 / 已探测 2」整句、「领域包：公安智能研判 · v0.3」整句、配色切换按钮 —— 三行同权重小字叠着，账号反而在中间，角色显示的还是原始码（`admin`/`viewer`）。
     · **最终定稿**：页脚 = **账号块**（头像 + 用户名 + **中文角色**一行）→ 一条 `--side-rule` 细分隔线 → **一行**数据源短标签（`● 数据源 2/2`，完整口径「在线 N / 已探测 M · K 未探测」进 `title`）→ 配色按钮。中间试过的 `.src-meta` 分组行已撤（一行不需要容器）。
     · **领域包那行整条删除**：`#packIdentity` 不再存在、`loadPackIdentity` 不再往侧栏写任何东西，只在**真不符 / 回落 / 缺 `pack_id`** 时往内容区顶端挂红条 `#packMismatch`；一致时零渲染，读取失败只进控制台。⇐ 用户口径的区别在这里：数据源回答「业务数据能不能取到」，版本号是运维信息。
     · **角色文案**：`ROLE_TEXT` 把 `super_admin/admin/analyst/editor/viewer` 译成 超级管理员/管理员/分析师/编辑者/查看者；对不上就回落原码。原始码仍进 `box.title`（排查看得到）。
     · **判据**：manifest 必须有 `#srcHealth`、不得有 `#packIdentity` / `.src-meta`；live.js 不得有 `packIdentity`；数据源只拉一次、`srcSummary` 恰好三处（定义 + 页脚 + 总览卡）；页脚必须是短标签 `short = "数据源 N/M"` 且全句落 `line.title`。SW1（总览卡把未探测画成离线）/ SW10（页脚糊回整句）/ SW11（领域包名又回侧栏）逐条如期红、逐字节还原、还原后复跑绿。
     · **已做的验证**：页脚/总览/行业入口三份 **43 passed**；`node --check live.js` / `manifest.js` / `boot.js` 绿。
     · ⚠️ **未验（浏览器）**：① 分隔线 + 一行小字与账号块、配色按钮的纵向间距（是否「上重下空」）；② 长用户名 + 长角色在 216px 下的截断/换行；③ 中文角色与 `--side-muted` 状态行在明/暗 × 三套配色下的对比度；④ 领域包**真错配**时（临时把 `Tenant.config["entity_graph"]["pack"]` 配成不存在的 id）红条是否出现、且侧栏此刻不多任何行；⑤ 页脚短标签与总览「数据源接入」卡的数字是否同时翻面（共用一份 Promise）。⛔ 别写成已验。
     · ⚠️ **遗留（已收口）**：`finance` / `port` 两个包已按同一口径对齐，见 #546。

544. 🆕 **研判壳顶栏 · 铃铛与「返回工作台」换位 + 按钮美化（2026-11-29 用户：「右上角铃铛和返回工作台换个位置吧，另外返回工作台这个按钮能不能美化下」；`index.html` 顶栏、`launcher.css` 的 `.industry-switch` / `.inv-back`；判据 `tests/test_investigation_industry_entry.py` 新增顺序断言 + M6、改写 M5；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **换位**：`topbar-right` 里由「返回工作台 → 铃铛」改为「**铃铛 → 返回工作台**」（回工作台现在最右）；总览页动态插入的「◧ 布局」「ⓘ 数据口径」仍是 `firstChild`，排在铃铛左侧。
     · **美化**：「返回工作台」由纯文字药丸改为**左箭头 SVG + 文字**：`inline-flex`、gap 6px、`padding:6px 13px 6px 11px`、底 `--panel`；悬停换 `--accent` 描边 + `--accent-soft` 底，箭头 `opacity .7→1` 并向左顶 2px，`transition .15s`。行业选择页的 `.inv-back` 同步加悬停底色与过渡（仍然用 `←` 字符，不改 boot 生成逻辑）。
     · **顺手改掉一句假话**：铃铛 `title` 原写「预警流未接入（线索不落库）」—— 预警自 #538 已落库并上了总览「实时预警流」；改为「预警在『研判总览 · 实时预警流』里；顶栏铃铛未接计数」，⛔ 不写死红点数字。
     · **已做的验证**：`test_investigation_industry_entry.py` / `test_industry_entry_admin.py` / `test_investigation_shell_overview.py` 三份 **42 passed**；M6（铃铛又排到回工作台右边）/ M5（launcher.css 写裸色值，按新规则改写）逐条如期红、逐字节还原、还原后复跑绿。
     · ⚠️ **未验（浏览器）**：① 换位后顶栏整体观感（尤其总览页布局按钮插到铃铛左边是否顺眼）；② 新按钮在明/暗 × 三套配色下的描边、`--accent-soft` 悬停底对比度；③ 窄屏（≤980px）顶栏右组是否挤压或换行；④ SVG 箭头与文字基线是否对齐；⑤ `.inv-back` 悬停底色在选择页是否与卡片底混同。⛔ 别写成已验。

543. 🆕 **研判总览 · 两张横条卡行高放宽（2026-11-29 用户：「行密度过密了，看着很吃力……行高宽点，至少视觉上要好看点」；`packs/police/live.js::injectOverviewStyle`；判据 `tests/test_investigation_shell_overview.py` 改 1 条 + 新增 OV28；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **改的**：`.ov-bar` 行高 `min-height:18px` → **26px**、`padding:3px 7px`、字号 12 → 12.5px、行内 gap 8 → 10px；轨道 6 → **8px**；标签列 122 → **130px**（区县单独 96 → 100px，10 字类型名 ≈125px 必须留足）；数值列 50 → 54px；斑马底保留，新增行 `:hover` 底色与 `.12s` 过渡。
     · **为什么**：上一轮按「行密度过小」把行压到 18px/22px，这次用户明确说「过密」⇒ 改回宽松档；标签列同时加宽，避免为省行高牺牲类型名。
     · **已做的验证**：研判总览 **20 passed**；OV23（标签列缩回 96px）/ OV28（行高挤回 18px）逐条如期红、逐字节还原、还原后复跑绿；`node --check live.js` 绿。
     · ⚠️ **未验（浏览器）**：① 13 个区县 × 26px 行高在 1440×900 / 1920×1080 下是否仍需卡内滚动、滚动条是否挡数值列；② 10 字类型名在 130px + 12.5px 下是否**恰好**不截断（字体回退时可能差 1~2px）；③ 斑马底与 `--hover` 在暗色 × 三套配色下是否分得清、hover 是否与斑马同色糊平；④ 类型卡 10 行是否刚好不滚。⛔ 别写成已验。

542. 🆕 **研判总览 · 两张横条卡的常驻脚注改卡头 ⓘ（悬停才显）（2026-11-29 用户：「这种提示要么删掉，要么就表名后面加个 svg，悬停时才显示」；`packs/police/live.js` 的 `ovInfo` / `setOvTip` / `loadOverview` / `injectOverviewStyle`；判据 `tests/test_investigation_shell_overview.py` 新增 2 条 + OV25/OV26/OV27；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **删掉的**：「警情类型构成」卡下方的「分母 = 窗口内 N 起 · 码表来自业务库 case_type_dict（未登记的码如实显示，⛔ 不猜名字）」与「辖区警情分布」卡下方的「全部案件按案发地（crime_address）· 合计 N 起…· 截至 …」两条 `.ov-bar-foot` 整行（JS 拼接与 CSS 规则一并删除，判据钉住 `ov-bar-foot` 在两边都不存在 —— ⛔ 别再长回来）。
     · **换成的**：两卡标题后各一颗 12px 线框 ⓘ（内联 SVG，`id=ovTypeInfo` / `ovDistInfo`）；说明放 `data-tip`，气泡靠 `.ov-info::after{content:attr(data-tip)}` 渲染，**默认 `opacity:0;visibility:hidden`，`:hover` / `:focus-visible` 才显**（键盘 Tab 也能读）。色彩全走 token（`--ink-3` → `--accent`、`--panel` / `--line` / `--shadow`），暗色与三套配色自动跟。
     · **数字不丢**：图标只挂**静态基线口径**；取到真数后 `setOvTip()` 把「分母 = 窗口内 N 起」「合计 N 起 / 地址未匹配 M 起单列 / ⚠️ 不在区县名单的地址 / 截至 …」回填进 `data-tip` + `aria-label`，所以分母、单列口径、异常地址与数据截止时间仍可查，只是不再常驻占屏。卡头右侧 `.more`（「10 类」/「合计 1,008 起」）保持原样。
     · **气泡宽度 214px**：三列布局下卡内宽 ≈330px、图标在 ≈100px 处；再宽会被 `.ov-card{overflow:hidden}` 裁掉右半句（下次改宽度先算这个）。
     · 🔴 **本批自带一次真实事故（已修）**：`setOvTip` 第一版写的是 `const el = $(id);` —— 但 `$` 是 `loadOverview` **函数内**的 `const $ = id => container.querySelector(…)`，模块级函数拿不到 ⇒ 首次回填抛 `ReferenceError: $ is not defined`，`loadOverview` 后半段（辖区 / 数据源 / 预警流）全被带走，用户看到的是「卡片数据刷不出来」。已改为 `document.getElementById(id)`；新增判据 `test_set_ov_tip_resolves_globally` + OV27（用回 `$` 如期红）**钉住这一类「模块级函数碰容器局部量」**。⚠️ 字符串判据仍拦不住所有作用域错，下次改这里优先起真浏览器。
     · **已做的验证**：研判总览 **20 passed**；OV25（悬停也不显）/ OV26（图标 id 改名 ⇒ 回填静默失效）/ OV27（`setOvTip` 用回 `$`）逐条如期红、逐字节还原、还原后复跑绿；`node --check live.js` 绿；`test_business_blocks_from_the_design_source` 的标题断言改为钉前缀（标题后现在跟图标）。
     · ⚠️ **未验（浏览器）**：① 真实悬停下气泡是否出现在图标正下方、不被卡头或下一行横条遮挡；② 气泡 214px 在 1366 / 1440 / 1920 三档宽度下是否仍完整落在卡内（右边缘不裁）；③ 暗色 × 三套配色下图标（`--ink-3`）与气泡（`--panel` + `--line`）的对比度；④ 键盘 Tab 到图标时 `:focus-visible` 气泡是否出现、移开后消失；⑤ 触摸屏（无 hover）上口径是否完全够不着 —— 若是，需要改成点击展开（本批按用户「悬停」口径没做点击）。⛔ 别写成已验。

541. 🆕 **研判总览 · 数据源接入卡 / 预警流卡停在骨架（`ds` 作用域 ReferenceError）（2026-11-29 用户：「公安数据源接入 为啥没数据？」；`packs/police/live.js::loadOverview`；判据 `tests/test_investigation_shell_overview.py` 新增 1 条 + OV22；**零 `.py` 改动 ⇒ 不用重启**）**：
     · **根因**：`const ds = dsRes.ok ? srcSummary(dsRes.data) : null;` 写在 `if (kpiBox) { … }` **块内**，而下方「公安数据源接入」卡在**函数作用域**用 `ds.items` ⇒ 抛 `ReferenceError: ds is not defined`；`paintAlerts` 又排在这一段之后（`live.js` 约 :2393）⇒ **预警流也一起停在骨架**。KPI / 趋势 / 类型 / 辖区在报错点之前，所以只有下面两张卡「没数据」。
     · **为什么以前没发现**：旧判据全是**字符串断言**（`node --check` 也不查作用域），后端 `/datasources` 实测对 `default` 空间返回 2 条（含心跳与 24h 探测史）⇒ 前后端各自都「绿」，只有真实浏览器里会炸。已补判据：`ds` 必须是**唯一的函数级声明**且排在 `const kpiBox` 之前；OV22（缩回 KPI 块）如期红。
     · **修法**：把声明提到 `const kpiBox` 之前（函数作用域），KPI 块里删掉重复声明。
     · **验证**：研判总览 **17 passed**（新增 1 条）；壳相关 16 份 **154 passed**；OV22 逐字节还原、还原后复跑绿；`node --check` 绿。
     · ⚠️ **另有一条合法空态**：若浏览器当前空间是 `dbg`（`Tenant.config["datasources"] = []`），卡片会如实写「本空间还没有配置数据源」——那不是 bug；`default` 有 2 条、`huggingbe` / `port-demo` 各 1 条。⚠️ **未验（浏览器）**：刷新研判总览，数据源卡出现 2 行（在线 / 延迟 / 24h 可用率）、预警流不再停在骨架、控制台无 `ds is not defined`。⛔ 别写成已验。

541. 🆕 **串并画像两子维 `target` / `actor`（B1b）+ 团伙结构组造数（2026-11-30；后端 `entity_graph/{similarity,similarity_features,similarity_run,domain_pack,similarity_candidates}.py`、`scripts/seed_demo_case_db.py::_augment_actor_groups`、`scripts/eval_case_clusters.py` 的 `load_actor_truth` / `actor_pair_probe` / `--dataset actor`；前端 `packs/police/live.js` 的 `DIM_SHORT` / `SIM_DIM` / 覆盖范围文案；判据 `tests/test_similarity_profile_dimension.py`（11 条 + Z1~Z4）、`tests/test_similarity_amount_dimension.py` 的 v3 包断言、`tests/test_case_cluster_baseline.py` 新增 loader + probe；⚠️ **改了 `.py` ⇒ 请重启 :8000**）**：
     · **两子维**：`target` = 受害年龄衰减 + 性别 + 受害人数档（权重 .5/.3/.2）；`actor` = 角色集合 Jaccard + 涉案人数档（.6/.4）。每特征带可用性掩码，覆盖率 < 50% ⇒ 子维 `absent`（⛔ 0 分）；`actor` 取不到角色 ⇒ 整维 absent（⛔ 只拿人数档冒充团伙结构）。
     · **权重硬护栏**：v3 七维，`target .12 + actor .08 = 0.20 < eps 0.70`；画像满分 + 其它维全 0（金额未知重新归一后）最高 0.217。判据 `test_profile_alone_cannot_cross_eps`。
     · **取数**：`case_profile_sql` 只在 `case_victim` 可见时拼；角色按 `case_id IN (...)` 分批（500）查 `case_suspect`；降级写进 payload `profile_mode.victim/roles`（ok / unavailable / failed）。
     · **造数**：幂等键 `seed_meta.augment_actor_v1`，新增 12 起（960254~960265，32 嫌疑人）：`crew_full` 4 人（组织者/引流/客服/卡农）、`crew_small` 2 人（引流/客服）、`crew_driver` 2 人（车手/其他，与 small 同人数档、角色不相交）。类型/叙事/辖区/时间/金额/受害人画像全不同 ⇒ 只有 actor 有信号。真值写进 `demo_case_profile_truth.json` 的 `actor_groups`。
     · **已做的验证**：画像维 11 passed；Z4（删掉角色 Jaccard）如期红并逐字节还原；44 起画像组 v3-vs-v2（bigram 闭世界 P .9296 vs .9167、labeled 不变；embedding P .8919 vs .8684、两版都 1 硬负例误判）；actor probe 组内 18 对 actor=1.0、跨组 48 对均值 .233（最大 .4）、所有桶完整分 ≥ eps 为 **0**；两遍结果一致。基线 + 画像 + 金额三份 **42 passed**。
     · ⚠️ **未验（浏览器）**：① 串并屏「相似度构成」出现「对象 / 团伙」两条，覆盖范围写「过程序列、痕迹 / 关系 / 财物尚未接入」；② 证据行出现具体命中（「受害人均为…」「团伙均含…」），⛔ 只报百分比；③ 重启 :8000 后点「立即挖掘」，快照 `spec_version` 为 `v3`；④ 明/暗两套主题下两条新条与分母（`--c-bg`）的对比度；⑤ 角色表被裁时 `actor` 条如实显示缺数据、⛔ 画成 0。⛔ 别写成已验。

540. 🆕 **研判总览 · 删标题行 + 卡片外观过一遍（2026-11-29 用户：「统计卡片上方的研判总览删掉」「几张卡片可以再优化优化」；`packs/police/live.js` 的 `loadOverview` 外壳 / `injectOverviewStyle`；判据 `tests/test_investigation_shell_overview.py` 改根 grid + 新增标题行断言 + OV21；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **删标题行**：`.ov-root` 从三行（标题 / KPI / 主区）改为两行 —— `grid-template-rows:auto minmax(0,1fr)`；`.ov-hd` / `.ov-hd-t` 的标记与样式一并删除（页面标题由导航与顶栏承担，⛔ 再长回来）。
     · **KPI 砖**：左侧 3px accent 竖条（坏值转红条 + 数字转红）、数字 26px/750、内边距与行高收紧；砖底仍是 `--panel`（⛔ 与屏面 `--bg` 同 token）。
     · **卡头**：淡一档底 `--surface-2` + 标题前 3px accent 短杠 + 11.5px 上下文；四张卡同一套纹理。
     · **横条（类型构成 / 辖区分布，用户第二轮：「行密度过小，看着很吃力」）**：标签列 **122px**（区县卡单独 96px）、字号 12px，能装下 10 字类型名（「虚假购物游戏交易诈骗」≈120px，⛔ 旧 96px 截成省略号只能悬停读）；行高收到 ~22px（`min-height:18px` + 1/3px 边距）并加斑马底 `--surface-2`；轨道 6px 两端 pill；数值列 12px/650 `--ink`；分母脚注虚线上边。类型构成 **TOP 12**（演示库 10 类全列，⛔ 旧 TOP=6 把 4 类塞进「其余」、右列写 6/10）；长尾超过 12 类才收口。
     · **行**：`padding:8px 6px;margin:0 -6px` ⇒ 悬停底色圆角铺满一行，不再只在文字底下。
     · **小卡空态**：`.ov-card .ov-scroll .empty` 收到 `18px 6px`（40px 是整页空态的量级）。
     · **窄屏**：`@media (max-width:900px)` KPI 改 2×2（⛔ 缩字号硬塞）。
     · **已做的验证**：研判总览 + 布局 + 数据源/辖区接线 **41 passed**；壳相关 16 份 **155 passed**；OV21（标题行加回来）/ OV23（标签列缩回 96px）/ OV24（TOP 回 6）逐条如期红、逐字节还原、还原后绿；`node --check`（`test_shell_scripts_parse`）绿。
     · ⚠️ **未验（浏览器）**：① 明亮 × 四套配色下 KPI 竖条、卡头淡底、斑马行的对比度（尤其「政务蓝白」与深色）；② 卡头 `--surface-2` 与卡体 `--panel` 在暗色下是否仍分得开（同 token 会静默糊平）；③ 13 个区县在 ~22px 行高下是否一屏不滚、最后一行是否被脚注压住；④ 10 字类型名在 122px 列里是否**恰好**不截断（字体回退时可能仍缺 1~2px）；⑤ 行 hover 负边距在滚动区内是否出现横向滚动条；⑥ 900px 附近 KPI 2×2 与 ≤1180px 主区两列的叠合；⑦ 删标题后首屏纵向空间与趋势图高度是否更协调。⛔ 别写成已验。

539. 🆕 **研判总览 · 布局自定义 v1（块集合 + 顺序 + 窗口天数）（2026-11-29；后端新模块 `utils/investigation_layout_store.py`、`api/routes_investigation.py` 的 `GET/PUT /overview/layout`；前端 `packs/police/live.js` 的 `loadOvLayout` / `ovSlots` / `openOvLayoutDrawer` / `loadOverview` 重构、`putSafe`、`injectOverviewStyle`；新判据 `tests/test_investigation_overview_layout.py`（7 条 + L1~L4）、`test_investigation_shell_overview.py` 新增布局用例 + OV15/OV16、根 grid 断言改 `auto auto minmax`；⚠️ **新增 `.py`（含新模块）⇒ 请重启 :8000**）**：
     · **配置形状**：`Tenant.config["investigation_overview"] = {widgets: [...], window_days: 7|14|30}`。`widgets` 存在即可见、顺序 = 排布顺序；**没有尺寸**（槽位由目录的 `slot` 定：wide/tall/normal/footer，⛔ 拖拽像素）。目录 `WIDGETS` 六块：trend（必选）/ types / districts / sources / alerts / runs（= 预警卡 footer 一行）。
     · 🔴 **读面 fail-open**：缺键 / 畸形 / 未知块 / 重复块 / 非法窗口 ⇒ 回落；`trend` 缺 ⇒ 补回首位（读面永不空屏）；库读失败也回落默认。**写面严格**：任何不合规 400（⛔ 尽量修好再存），隐藏主图、未知块、重复块、非法窗口天数都拒。
     · 🔴 **角色门**：`GET` 对空间内登录用户（`can_edit` 只决定按钮显示）；`PUT` 服务端 `_require_role(..., "admin")` + 审计「更新总览布局：…（窗口 N 天）」。租户不存在 ⇒ 404。
     · **前端**：**顶栏**「◧ 布局」（`#ovTopLayBtn`，仅 `can_edit`；插在 `.topbar-right` 最前 = 「返回工作台 / ⓘ 数据口径」原来的位置；用户 2026-11-29 第三轮：「布局这个放在顶部吧，替换掉数据口径」）。总览页 body 加 `ov-layout-on` 把「ⓘ 数据口径」顶掉（CSS `display:none`，⛔ 直接藏节点 —— `demo-banner.js` 可能后于挂载才建按钮）；换页 `FW.switch` 先 `clearTopLayoutBtn()` 摘按钮并去类名，数据口径在别的页恢复显示。开右抽屉：勾选块 + ↑↓ 排序 + 窗口天数药丸 + 保存；保存成功**重新 `loadOverview`**（⛔ 只改本地状态），失败留在抽屉里显示原因。块按 `widgets` 条件渲染；槽位由 `ovSlots` 内联下发。⚠️ **布局当天按用户口径改版**（2026-11-29 第二轮：「我需要下方三张卡片，然后这个警情趋势图需要占两列的」）：**3 列 × 2 行、三列等宽**（`repeat(3,minmax(0,1fr))`；用户第二轮：「左边这两列要宽一些呢，你试试等宽的三列」⇒ 旧 `1.5fr 1fr 1fr` 已否）—— 上排 trend 跨 1~2 列、alerts 占第 3 列（与趋势同高）；下排 types / districts / sources **三张并排**（旧版 types 占中间整列通高、下排只剩两张，已否）。缺预警流 ⇒ trend 独占上排整行，runs 改独立 `.ov-runbar`（⛔ 静默消失）；只剩主图 ⇒ 铺满。窄屏媒体查询用 `!important` 覆盖内联槽位（两列 + 趋势通栏）。
     · **已做的验证**：布局判据 **7 passed**，L1（不补主图）/L2（允许隐藏主图）/L3（PUT 去管理员门）/L4（放过非法窗口）逐条如期红、逐字节还原、还原后复跑绿；研判壳总览 **16 passed**（含 OV15 窗口写死 / OV16 保存后不重画 / OV17 三列退回不等宽 / OV18 换页不摘顶栏按钮 / OV19 不藏数据口径 / OV20 类名没配套 CSS）；壳相关四份 **35 passed**；`node --check`（`test_shell_scripts_parse`）绿。
     · ⚠️ **未验（浏览器）**：① 抽屉在真实数据下的勾选/上下移/保存往返，以及保存成功后整屏重画是否闪；② 隐藏 types/districts/sources 后的空槽观感（v1 槽位固定：只保留部分 normal 块时底行可能留白，这是预期还是该再排，需肉眼定）；③ 隐藏预警流后的 3 列版式与独立「最近运行」行；④ 窗口切 7/30 后 KPI、趋势、类型、辖区、驾驶舱是否**同一窗口**（判据只钉了变量来源）；⑤ 明/暗 × 三套配色下抽屉的对比度与遮罩层级（z-index 60/61）；⑥ ≤1180px 时内联槽位被 `!important` 覆盖后不再出现四列挤压；⑦ 顶栏「◧ 布局」在真实管理员会话里出现在「返回工作台」左侧、与 ⓘ 同一副药丸形，「ⓘ 数据口径」在总览页确实消失、切到别的页恢复（含首屏不是总览再切过来）；⑧ 非管理员会话总览页**没有**布局按钮且 ⓘ 仍在。⛔ 别写成已验。

538. 🆕 **研判预警流落库 + 总览改 4 列（预警流占右整列、运行台账降级为卡 footer）（2026-11-29；后端 `models/utilities.py` 三表 + 台账两列、`utils/inv_alert_store.py`、`utils/inv_probe_store.py`、`entity_graph/session.py::_record_run` 接线、`api/routes_investigation.py` 的 `/alerts` + `/alerts/{id}/ack`、`alembic/versions/c2d4e6f8a0b1_*`；前端 `packs/police/live.js::loadOverview` / `paintAlerts` / `startAlertsPolling` / `injectOverviewStyle`、`index.html` 的 `data-live-text`；判据 `tests/{test_inv_alert_store,test_inv_ds_probe_store,test_alembic_inv_alerts_migration,test_investigation_alerts}.py` 新增 + `test_investigation_shell_overview.py` / `test_police_sources_runs_wiring.py` 改写；⚠️ **改了 `.py` ⇒ 请重启 :8000**）**：
     · **为什么**：用户点名「中间右侧换成实时预警流」「数据源接入就是已经接入的数据库」。旧屏没有预警落库面，`/overview` 只是运行台账，卡片上还写着「线索/预警尚未落库」——那句话现在是假的，已随本批删除。
     · **生成口径**：预警只从 `entity_graph/session.py::_record_run`（`iter_events` 唯一漏斗）在 `done` 上 fail-soft 生成 → `inv_alerts`（实体级去重键 `sha1(tenant|source|category|entity_id)`，重跑只 `hits+1`，⛔ 不重置 ack）+ `inv_alert_hits`（每次触发一行，每预警最多留 50 条）。v1 两个生成器：标签命中（`done.labels.hits`，单档、不造等级）与串并簇（`done.clusters`，人工排除的簇跳过）。失败归因**不进**预警流。
     · 🔴 **三态**：「没判标签」≠「没有预警」——台账补 `labels_evaluated`/`labels_reason`（`NULL`=升级前老行，未知），读面回 `unknown_reason`，前端画横幅；从没跑过 ⇒「还没有来源」；读失败 ⇒ 说读取失败，⛔ 三种都画成 0 条。
     · **前端**：`.ov-main` 4 列（`1.5fr 1fr 1fr 1.2fr`），大图跨 1~2 列、类型构成中间整列跨两行、预警流右整列跨两行、下排辖区/数据源；运行台账降级为预警卡 footer 一行（仍取 `/overview`）。确认按钮只藏不删（`status=all` 仍在）。30s 轮询（⛔ 推送），页面切走（容器内容被换掉）停表，后台标签页不发请求。
     · **数据源卡（本批前端收尾）**：每个库一行 = 名称 + 状态灯（在线 / 离线 / **未探测** / 心跳关闭）+ `db_type · 延迟 · 24h 可用率`（探测史；`probe=null` 或窗口内 0 条 ⇒ `—`，⛔ 100%/0%）+「表清单」钮。表清单**惰性**（点开才打 `GET /datasources/{id}/tables`，开屏不拉）：`表 N / 列 M · 范围外 K 张 · 前 8 张名`；`status=unavailable/error` 写原因，⛔ 画成「0 张表」；读取失败不置 loaded，再点会重试。卡片 foot 的间隔取后端 `interval_s`（⛔ 前端写死 15 分钟）。判据新增 `test_sources_card_probe_is_tristate_and_tables_are_lazy` + OV13/OV14，`test_heartbeat_readable_and_never_probed_is_null` 的键集补 `probe`（仍逐个禁 `host/port/user/pass/db_name`）。
     · **已做的验证**：本批相关 pytest（三表 store + 迁移 + 端点 + 台账 + 设置注册表 + 研判壳两份）全绿；`node --check live.js`（`test_shell_scripts_parse` 覆盖）。OV7/OV10/SW3 已改成新判据对应的变异。
     · ⚠️ **未验（浏览器）**：① 4 列 × 2 行在 1440×900 / 1920×1080 下是否仍一屏不滚、类型构成与预警流「跨两行」是否真等高；② 预警卡在 0 条 / 有未判定横幅 / 有 10+ 条 / 长簇成员名单四种形态下的排版与内部滚动；③ 确认按钮点亮后行消失、「全部」里仍在（`status=all` 无入口，⛔ 本批没做筛选器）；④ 30s 轮询在切页后确实停表（Network 面板）、后台标签页不发请求；⑤ 未判定横幅的 `--amber-soft` 回落到 `--surface-2` 后在三套配色 × 明暗下的对比度；⑥ 「最近运行」footer 一行在长问句/长主因下的截断；⑦ 数据源卡展开「表清单」后的排版（前 8 张 + 「等共 N 张」）与长表名截断、`unavailable/error` 的灰字原因、收起/再展开不重复请求；⑧ 24h 可用率 `—` 与百分比在三套配色 × 明暗下的可读性；⑨ 数据源卡与辖区卡在下排的等高与内部滚动。⛔ 别写成已验。

537. 🆕 **研判壳 · 「研判总览」整页重写 + 一屏不滚 + 当日二次改版补「图与特征」（2026-11-29 用户原话「我们这个可是研判啊，你去呈现案件数有何意义呢」「最好是可以一屏展示，而不是整体页面还上下滑动」「我要的是要有图，有特征，我觉得他要展示的几块才是我真正想要的啊」；`packs/police/live.js::loadOverview` / `injectOverviewStyle`（两轮重写）、`framework/inv-ops.js`（`CAUSE_LABEL` 改为导出）、`packs/police/{manifest,views,data}.js`、`index.html` 的 `data-live-text`；新判据 `tests/test_investigation_shell_overview.py`（12 条 + OV1~OV11）；`test_police_sources_runs_wiring.py` / `test_police_district_wiring.py` / `test_investigation_shell_theme.py` 改写；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **为什么**：旧总览是警情大屏的缩水版（案件总数/破案/结案/近 7 日趋势/类型构成/辖区分布），研判自己的「跑得怎么样、哪几件要处理」排在第三屏还要往下滑。研判员打开研判首页，第一眼需要的不是全市警情数。
     · **首版结构（当日一轮）**：KPI 四个（近 N 次研判 / 失败运行 / 被权限挡下 / 平均耗时，取 `overview`）＋ 左栏「需要你处理的」与「最近处置」＋ 中栏「最近研判运行」＋ 右栏「自动研判」与「最近报告」。
     · **二版结构（用户要「有图，有特征」）**：KPI 四个改为 **最近 14 天运行 / 失败运行 / 有拦截·有空结果 / 耗时 p50·p90**，与两张图**同取 `GET /api/v1/investigation/cockpit?days=14`**（⛔ 不与 `overview` 的「最近 50 行」混算）。上排：跨两列的「**研判趋势**」折线（`FW.lineChart`，运行/失败两条线，红=失败）＋ 右侧「**失败特征**」主因分布横条（`causes.by_run`，步口径另列）。下排三块照设计源码：处理队列（需要你处理 + 最近处置，上下两卡）/ 最近研判运行 / 自动研判 + 报告（上下两卡）。
     · 🔴 **一屏做法**：根 `.ov-root{height:100%;display:grid;grid-template-rows:auto minmax(0,1fr) auto}`；`.ov-main` 三列两行（`1.6fr 1fr 1fr`，大图 `grid-column:1/3`）；卡片 `.ov-card{display:flex;min-height:0}`、卡体 `.ov-scroll{flex:1;min-height:0;overflow:auto}`、图表体 `.ov-card .ov-chart-bd{flex:1;min-height:0;display:flex}` ⇒ **页面不滚、卡片各自内部滚**。`min-height:0` 缺一处就按内容撑破父级、整页又回到上下滑（OV1/OV2）。≤1180px 主动退回整页滚动（列太窄字会竖排），⛔ 硬撑。
     · 🔴 **顺手修掉一个静默死守卫**：`window.FW` 恒为 `undefined`（`framework.js` 是经典脚本里的 `const FW`，是全局词法绑定，不是 window 属性）⇒ 原先 `inv-ops.js` 驾驶舱空态里的「去研判工作台跑一次」**点了没反应且不报错**；改为裸 `FW`（OV11 钉住图表这条同一坑）。
     · **底部长脚注已撤**（2026-11-29 用户：「这个底部的提示可以删掉吧」）：领域包名/台账保留 30 天/「不是实时预警」/口径端点那一长行整块删除，根 grid 从三行改两行。领域包本来就在**侧栏页脚**；实时预警那条说明改挂「最近研判运行」卡的 `title`（悬停可见，判据仍钉住）；台账写入关闭在趋势卡脚注与运行空态仍会说。
     · **撤掉的东西（仍不上这一屏）**：案件总数/破案/结案/报案登记、类型构成、辖区分布（含 `renderDistricts`/`pctAll`/`geoWhy`）、总览里的数据源卡（心跳只剩侧栏页脚一处）—— 案件口径回 `/bigscreen`，脚注写明。二版补回的**只是研判口径的图**（14 天运行趋势、失败主因），⛔ 不是警情趋势/类型构成。`data.js` 六个演示键（今日警情 1,248 / 重复警情 286 / 待串并簇 17 / 重点人员触网 23 等）与 `views.js::overview` 的演示骨架、`afterRender.overview` 的演示趋势图同时删除（否则首屏先闪一帧假数字）。导航改名「警情态势总览」→「研判总览」。
     · **诚实口径**：窗口内 `runs=0` ⇒ 失败/拦截/空结果画「—」并写「还没跑过 ⇒ 不是「失败 0 次」」；分位 `null` ⇒「—」；趋势仍画满窗口每一天（没跑=真的 0 次）；趋势读失败 ⇒ 卡内写「读取失败，⛔ 不画成 0」；主因分布只认 `by_run` 的非空主因，步口径另列且「不与次数相加」；处置清单必须判 `recent` 键在不在、读失败写「读不到不等于没处置」；报告空列表写明「`list_runs` 读失败也回空列表」；待处理三个来源有读失败 ⇒ 空态点名「不能据此说『没有待处理』」。
     · **已做的验证**：总览 **13 passed**；研判壳 / 相关十份判据 **94 passed**；OV1~OV11 / SW1~SW9 / DW5 / D7 逐条如期红、逐字节还原、还原后复跑全绿（SW3 曾因注释里带同一句话假绿，已把注释改掉后复验变红）；`node --check live.js / views.js / data.js`、`inv-ops.js`（拷 `.mjs`）通过。
     · ⚠️ **未验（浏览器）**：① 1440×900 与 1920×1080 下**是否真的一屏不滚**（CSS 判据钉的是形状，不是实测量）；② **趋势折线在真实 14 天台账下的样子**（14 个 x 标签是否挤、两条线重叠时是否看得清、`FW.lineChart` 的 720×230 viewBox 在宽卡里留白多少）；③ **失败特征横条**：主因中文标签按 `--ink-2` 的实际截断、长代码回落原名；④ 真有失败运行 / 计划失败 / 报告缺口时，下排三块与内部滚动与截断；⑤ 待处理行点击后 `hashchange` 跳页；⑥ 明/暗 × 三套配色（`--panel/--line/--rule-soft/--ink-3` 的对比度；SVG 不认 `var()` ⇒ **同页原地切主题图不重画**，切页才重画）；⑦ ≤1180px 退回整页滚动后的排版；⑧ KPI 标题四颗在窄列是否折行；⑨ 删掉脚注后根 grid 两行时，主区是否把腾出的高度真正吃掉（不再留一条空白）。⛔ 别写成已验。

537. 🆕 **串并屏依据条「缺数据」态 + 覆盖范围按实际有分的维生成（B1a 金额维，2026-11-30；`packs/police/live.js` 的 `renderCluBasis` / `cluTags` / `renderCluSummary` / 图谱页候选块、`investigation-dist` 无构建；后端 `entity_graph/similarity.py` / `similarity_candidates.py` / `domain_pack.py` / `utils/entity_graph_run_store.py`；判据 `tests/test_similarity_amount_dimension.py`（10 条 + Y1~Y5）+ 既有 `test_investigation_shell_mine.py`；**改了 `.py` ⇒ 需要重启 :8000**）**：
     · **后端**：金额进分为 spec v2 第五维（对数差衰减），缺任一金额 ⇒ 该维 `absent`、分在剩余维上归一（⛔ 0 分）；`evidence[].score` 为 `null` 且带 `absent` / `coverage`，`params.absent_dims` 列出整批都缺的维；台账瘦身把 `null` 原样留下。
     · **前端**：`score == null` 画「缺数据」= 虚线空槽 + 灰字（⛔ 一根 0% 的条、⛔ 参与「贡献最大」比较）；加权模型块的「当前覆盖」改为按**本簇实际有分的维**生成 + 点名缺数据的维；标题提示不再写死「四维」。
     · **已做的验证**：相似度/串并/壳相关 **12 文件 153 passed**（`--no-cov`）；Y1~Y5 突变逐条如期红、逐字节还原、还原后复跑 14 passed；`node --check live.js` 通过；离线评测 v1/v2 对照（S1 · 演化 · 画像库 × bigram/embedding）已跑，结论见 `docs/case-similarity-model-layers.md` §3.1 / B1a。
     · ⚠️ **未验（浏览器）**：① 「缺数据」条在三套配色 × 明暗下的虚线/灰字对比度（`--rule-soft` / `--ink-3`）；② 同一屏里既有正常条又有缺数据条时的排版高度；③ 覆盖范围那行长句在窄右栏的折行；④ 真实一次「立即挖掘」后 `spec_version=v2` 的快照在屏上的呈现。⛔ 别写成已验。

536. 🆕 **研判壳配色切换器：顶栏右上 → **侧栏底部**（与账号同一块），菜单改向上开，壳内撤掉「设为空间默认」（2026-11-28 用户拍板；`framework/framework.js` 的 `mountPaletteSwitch` / `paintPaletteSwitch` / `init` 挂载顺序、`framework/framework.css` 的 `.palette-side*` / `.palette-menu` / `.user{cursor:pointer}`；判据 `tests/test_investigation_shell_palette.py` 改 1 条 + 加 1 条 + PS5~PS8；**零 `.py` 改动 ⇒ 不用重启，静态壳无刷新构建**）**：
     · **为什么**：顶栏右上是「返回工作台 / 预警」这类导航，塞一个配色按钮进去读起来像全局开关。配色是**我的显示**，该跟账号在一起。
     · **保留**：三套配色 + 来源说明（`空间默认：X` / `（链接指定）` / 自己选的）+ **「跟随空间默认」** —— 用户自己选过之后 localStorage 写死，没这颗按钮就**永远回不到**空间默认（且零报错）。
     · 🔴 **撤掉「把当前配色设为空间默认」**（连同 `saveSpacePalette` / `paletteError`）：空间政策的写面只有「空间管理」一处（空间列表的「默认配色」列）。壳里再放一颗管理员按钮，非管理员看不明白、管理员也会问「我点这个会不会影响别人」。菜单里改为一行「· 可在「空间管理」里改」（仅 `can_set` 时显示）。
     · 🔴 **两个静默坑**：① 挂载必须排在 `sidebarFoot.innerHTML = PACK.foot` **之后**（先挂会被那行抹掉，零报错）—— 测试用 `index()` 比对顺序钉住；② 菜单必须**向上**开（`bottom:calc(100% + 6px)`）：这块贴视口最底边，向下开会被 `.app{overflow:hidden}` 裁掉，裁剪不报错、点了像没反应。
     · 账号行也能点开同一张菜单：三个包的 `#sideUser` 都会被 `live.js::loadIdentity()` **重写 innerHTML** ⇒ 只做侧栏上的事件委托 + `cursor`/`title`，⛔ 不往里塞节点。
     · **已做的验证**：palette 判据 **10 passed**（新 `test_palette_menu_opens_upward` + 改写挂载/动作两条）；关联五文件 **36 passed**；PS5（挂回顶栏）/ PS6（菜单向下）/ PS7（管理员按钮复活）/ PS8（挂载早于 foot 注入）逐条如期红、逐字节还原、还原后复跑全绿；`node --check framework.js`。
     · ⚠️ **未验（浏览器）**：① 侧栏底部那颗小按钮在三套配色 × 明暗下的对比度（它用的是 `--side-rule` / `--side-muted`，不是卡片 token）；② 菜单向上展开后是否盖住「数据源健康 / 账号行」且不被裁；③ 点账号行开菜单、点空白处关闭、Esc 关闭；④ 216px 宽侧栏里「空间默认：指挥中心」是否折行；⑤ 换配色后当前页重画（含图谱 SVG）。⛔ 别写成已验。

535. 🆕 **研判壳 · 研判图谱（智能调度 → 静态壳的第 3 页）+ 本次串并候选 / 资金链两张卡 + 边标签跟随拖拽（2026-11-28；`packs/police/live.js::loadGraphPage`（约 1300 行）；`packs/police/{manifest,views}.js`；`index.html` 的 `data-live-pages` / `data-live-text`；新判据 `tests/test_investigation_shell_graph.py`（18 条 + G1~G12）；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **为什么**：把 Vue「研判图谱」整页搬进壳 —— 起始实体（最多 5 条，`{type,id}`）/ 跳数步数、逐帧步骤与 SQL、图内查找（只高亮⛔过滤）、路径（**无向**、只在本图内）、时间窗（只变暗⛔删点、只统计已画出的边）、实体归一、历史运行。
     · **两张新卡（不另开屏）**：① **本次串并候选** —— 确认并案 / 排除 / 转待核（=删行）+ 成员明细（实体 + 所属案件；行样本不落库，⛔ 不显时间/地点）；② **资金链** —— 只认 `transfers/pays/refund`、金额只认 `strength.unit==="元"`、缺金额单列计数⛔不补 0、总额是「同一对来源→去向」的**累计**（⛔ 单笔）。
     · 🔴 **边标签拖拽跟随**：series 带 `labelLayout` 时 ECharts LabelManager 按全局坐标摆所有文字，节点标签每帧按 `position` 重算、**边标签没有 position** ⇒ 线动字不动。修法 = 逐个 `disableLabelLayout = true` 再 **merge** 渲染一帧（⛔ notMerge，力导向会重排）。**两条画图路径（工作台 `wbChart` / 图谱页 `gpChart`）都做**（G9 钉住）。
     · **诚实口径**：`evaluated===false` = 没判（⛔ 0 个）；流断未收 `done` ⇒ 不完整（⛔ 成功）；换图/重跑清路径·时间窗·聚焦·簇处置；处置读取失败 ⇒「处置读取失败」（⛔ 画成「待确认」）；存图用页面底色 token（⛔ 透明）。
     · **已做的验证**：图谱 **18 passed**；三份研判壳判据（驾驶舱 / 自动研判 / 图谱）**39 passed**；G1~G12 逐条如期红、逐字节还原、还原后复跑全绿；`node --check live.js`；主题闸门（pack JS 无裸 hex）绿。
     · ⚠️ **未验（浏览器）**：① 真实一次研判从起始实体到出图的整条链（本批未登录有数据的会话）；② **拖拽/缩放时边文字确实跟线**（修法已进代码，肉眼没看过）；③ 资金链卡在「有资金边且带金额 / 有资金边全缺金额 / 无资金边」三态下的实际排版；④ 串并候选卡的处置按钮在真实簇上往返（确认 → 转待核 → 再确认）；⑤ 簇 id 随成员变化后旧判断消失的观感；⑥ 明/暗 × 三套配色 + ≤1080px 断点。⛔ 别写成已验。
     · ⚠️ 已知重复：簇处置逻辑与工作台 `wb*` 那份是同语义两份实现（`#wbClusterActs` / `#gpClusters`），改口径要改两处。

534. 🆕 **研判壳 · 自动研判计划（智能调度 → 静态壳的第 2 页；2026-11-28；`framework/inv-ops.js` 追加 `renderPlans` / `PLAN_PRESETS` / `syncForm` / `requestJSON`；`packs/police/{manifest,views,live}.js`；`index.html`；新判据 `tests/test_investigation_shell_plans.py`（11 条 + P1~P8）；**零 `.py` 改动 ⇒ 不用重启**）**：
     · **语义**：`last_status === ""` = 等待首次触发（⛔ 上次成功）；`started:false` = 上一次还在跑（⛔ 已开始）；启停 POST **整条**计划（服务端整条 upsert）；删除两击武装；每天上限按台账计（试跑也算）；执行身份 = 创建者（离场即停用）；v1 只跑不推送。
     · 🔴 **两个修过的真缺陷**：① 列表**读失败且 0 条**时原写「还没有自动研判计划」⇒ 改成「计划列表没读到 —— 这不等于『没有计划』」+ 重试（P8）；② 保存/校验失败整块重画表单，会把用户填的名称/问题/实体清空 ⇒ 加 `syncForm()` 先把 DOM 写回 `st.form`（半填的种子行也留着，提交前才过滤）（P7）。
     · **已做的验证**：**11 passed**；P1~P8 逐条如期红、逐字节还原、还原后复跑全绿；`node --check`；假 DOM 烟测跑过「读失败空列表 / 保存失败保留输入」两条路径。
     · ⚠️ **未验（浏览器）**：① 真实建/改/停用/试跑/删除一整轮（含两击武装的样式）；② cron 预设四颗药丸与自定义表达式的回显；③ `last_status` 空 / 成功 / 失败 / 未启用四档文案；④ 明/暗 × 三套配色 + ≤1080px 断点。⛔ 别写成已验。

533. 🆕 **研判壳 · 研判驾驶舱（智能调度 → 静态壳的第 1 页；2026-11-28；`framework/inv-ops.js::renderCockpit`（ES module，由 `packs/police/live.js::loadCockpit` 动态 import）；`packs/police/{manifest,views}.js`；`index.html`；新判据 `tests/test_investigation_shell_cockpit.py`（10 条 + C1~C5）；**零 `.py` 改动 ⇒ 不用重启**）**：
     · **口径**：只读运行台账；窗口内趋势 / 失败归因 / 耗时分位 / 领域包四块；🔴 三个分母别混（run / 失败 run / 步）；分位剔 0；空主因不进归因；`null` 三态 ⛔ 画成 0。
     · **已做的验证**：**10 passed**；C1~C5 逐条如期红、逐字节还原、还原后复跑全绿。
     · ⚠️ **未验（浏览器）**：① 有台账数据时的四块排版（本批看的是空态）；② 失败归因与耗时分位在「有失败 run」时的实际数字；③ 明/暗 × 三套配色 + ≤1080px 断点。⛔ 别写成已验。

532. 🆕 **研判壳串并屏：撤掉指向「调度内才有的能力」的文案（2026-11-28；`packs/police/live.js` 三处串并屏空态/说明；`tests/test_police_sources_runs_wiring.py` 加 1 条 + SW9；**零 `.py` 改动 ⇒ 不用重启**）**：
     · **为什么**：串并屏三处文案写着「去『研判工作台』跑一次，在图上看簇再处置」——但壳的工作台**既不画簇**（`buildGraphOption` 只收 `graph + legend`）、**也没有处置按钮**（壳从不调 `/clusters/decision`）。这句话是从 Vue 研判图谱搬过来的，用户照着做只会找不到入口。
     · **改法**：三处统一指向真正能处置的入口「智能调度 → 研判图谱」，并写明本壳只读处置台账、工作台只列簇名。判据同时禁止「在图上看簇再处置」「图上就能看到簇」两句话复活。
     · **已做的验证**：文件 **12 passed**；SW9 如期红、逐字节还原、还原后复跑 12 passed；`node --check` 通过。
     · ⚠️ **未验（浏览器）**：三处空态在真实空数据下的排版长度（最长一句现在多了一行）。⛔ 别写成已验。

531. 🆕 **公安包侧栏撤掉写死的编造身份「常青」，改接真实登录账号（2026-11-28；`packs/police/manifest.js` 用户块换 `id="sideUser"` 占位；`packs/police/live.js` 新 `loadIdentity()` 并挂 `__INV_AFTER_INIT__`；`tests/test_police_sources_runs_wiring.py` 加 1 条 + SW8；**零 `.py` 改动 ⇒ 不用重启，静态壳无构建**）**：
     · **为什么**：核对「数据该接的都接完了吗」时发现的漏项 —— 金融/港口包侧栏账号早已读 `/api/v1/auth/me`，公安包的用户块却写死「常青 · 研判员 · 刑侦大队」，与真实登录账号无关，属于**编造身份**（和壳里「已无演示数字」的纪律冲突）。
     · **口径**：`/auth/me` 读到的 `username` 转义后写入，`role` 空则显示「当前账号」；读失败（401/超时）保留「未登录 · 当前账号读取中…」占位，⛔ 编一个名字。必须挂在 `__INV_AFTER_INIT__`（`FW.init` 会用 `PACK.foot` 重写侧栏，提前写被静默抹掉）。
     · **已做的验证**：`test_police_sources_runs_wiring.py` **11 passed**；SW1~SW8 逐条如期红、逐字节还原、还原后复跑全绿；`node --check` 两个文件通过。
     · ⚠️ **未验（浏览器）**：① 登录态侧栏显示真实用户名与角色；② 未登录态保留占位。⛔ 别写成已验。

530. 🆕 **研判壳 · 报告库改成「主从两栏运行档案」（公安/金融/港口三包同一份实现）（2026-11-28；`packs/{police,finance,port}/live.js` 的报告块；新判据 `tests/test_investigation_report_archive.py`（10 条 + R1~R7）；**零 `.py` 改动 ⇒ 本批不用重启，静态壳无构建**）**：
     · **为什么**：右栏原来只有三行 `<p>`（状态 / 期次 / 缺口），信息量与设计稿差得远；用户 2026-11-28「先把每一个研报的前端再次好好设计下，我觉得有点丑」（设计源码 `frontend/智能研判平台前端源码 (1)` 的报告页 = 左列表 + 右文档卡）。
     · **左列**：每条运行一张卡片行 —— 状态色左边条 + 标题 + 触发·时间·期次 + 状态/缺口/产物三颗 chip；最新一条**默认选中**。
     · **右列 = 这一条的运行档案**：6 格 KPI（期次/触发/账号/模板版本/产物/缺口）→ 缺口清单 → 叙述自检提示 → 逐章节逐槽位证据（取到/缺数据、行数、首行快照 chip、脱敏列、行级权限、口径 SQL 可折叠）→ 脚注（生成时间 / 运行 id / 计划 id）。列表来自 `GET /api/v1/reports/runs?limit=30`，明细来自 `GET /api/v1/reports/runs/{id}`。
     · 🔴 **右栏只放台账，不编正文**：无条件整块重画，连 `views.js` 那份写死的演示报告（含「结论可溯源」标签）一起换掉；明细读取失败写原因，⛔ 不补演示证据。
     · 🔴 **缺口三态**：`null` ⇒「缺口未知」· `0` ⇒ 不显示 · `>0` ⇒「缺口 n 项」；状态三档文案 + 三色档；未知状态原样显示（⛔ 猜成成功）。
     · 🔴 **证据坏 ≠ 没有证据**：`sections_error` / `sections_truncated` / `alerts_error` 各自如实转述。
     · **已做的验证**：① 新判据 **10 条**全绿；② 关联五文件（报告档案 + 港口/金融/公安接线 + 入口）**48 passed**（`--no-cov`），全部静态壳相关 **11 文件 89 passed**；③ R1~R7 逐条如期红、逐字节还原、还原后复跑全绿；④ `node --check` 三个 `live.js` 通过；⑤ 渲染函数直跑烟测（真 JS 切片 + 假明细载荷）：状态行/KPI/缺口/证据/脱敏/行级权限/三态均按预期出字，无 `undefined`。
     · 🔴 **踩过的一个坑**：报告块三包共用一份实现，第一版在 `loadReports` 里调了 `injectStyle()` —— 公安包**没有**这个函数（只有 `injectWorkbenchStyle`/`injectOverviewStyle`），`node --check` 全绿、报告页一开就 `ReferenceError`。现在报告 loader 只调三包都有的 `injectReportStyle()`，骨架样式自带（R7 钉住）。
     · ⚠️ **未验（浏览器）**：① **有运行记录**时右栏的真实明细（本批没有登录任何有记录的会话）；② 明/暗 × 三套配色下的观感（KPI 卡底 `--surface-2` 与卡底 `--panel` 的对比、状态左边条）；③ ≤1080px 单列断点；④ `<details>` 折叠 SQL 的交互；⑤ 三个包切换后同一实现的观感。⛔ 别写成已验。

529. 🆕 **空间「行业类型」下拉 + 干净入口按空间行业自动进壳（2026-11-28；`entity_graph/domain_pack.py` 加 `tenant_pack_override` / `set_tenant_pack`；`api/schemas.py` 三个模型加 `industry`；`admin/tenant_routes.py` 加 `GET /tenants/industries` + 创建/更新校验落库审计；`api/routes_entity_graph.py` 的 `/pack` 加 `configured`；`static/user.html` 加创建下拉 / 列表列 / 行内编辑；`boot.js` 加 `autoEnter()` + `?pick=1`；`index.html` 顶栏改「← 返回工作台」；新判据 `tests/test_industry_entry_admin.py`（11 条 + I1~I5），`tests/test_investigation_industry_entry.py` 加 3 条；**改了 `.py` ⇒ 需要重启 :8000**）**：
     · **只写一个键**：行业只落 `Tenant.config["entity_graph"]["pack"]`（读-改-写，⛔ 不碰数据源 / 爬虫配置）；`""` = **删除**这个键；未知行业创建/更新都 400，且创建时**校验在落库之前**（不留半成品空间）。
     · **一个字段三档**：`industry = {pack, effective, label, source: space|default|invalid}` —— 只给生效值的话，「没选过」与「显式选了公安」长得一样，`invalid` 也看不见。
     · 🔴 **自动进壳的判据是 `configured`（库里显式配的值），⛔ 不是生效包**：生效包永远有值（平台默认公安），拿它判会让所有没选过行业的空间直接进公安壳、行业选择页从此不可达；读失败（401/403/超时）一律回选择页，⛔ 替用户猜一个行业。
     · **顶栏**：只留「← 返回工作台」（行业是空间属性，换行业 = 换空间账号）；`?pick=1` 只给「包不可用」页的「← 返回行业选择」用。
     · **已做的验证**：两文件 **22 passed**；I1~I5 逐条如期红、逐字节还原；`node --check boot.js`。
     · ⚠️ **未验（浏览器）**：① 门户「新建空间」行业下拉与行内编辑（含库里存了已下线包时显示 `⚠️ 未知`）；② 选过行业的空间直接进壳 / 没选过的看到选择页 / 未登录回选择页；③ 重启 :8000 后以上两条。⛔ 别写成已验。
     · ⚠️ 演示空间 `port-demo` 仍无登录账号（别替它造凭据）。

528. 🆕 **品牌语去掉「昆吾」：只留行业名（2026-11-28；`packs/{finance,police,port}/manifest.js`、`boot.js`、`index{-finance,-port,}.html`、`packs/README.md`、`framework/framework.{js,css}` 抬头注释；**零 `.py` 改动，静态壳无构建**）**：
     · **改了什么**：`昆吾 · 金融研判` → `金融研判`、`昆吾 · 公安研判` → `公安研判`、`昆吾 · 港口研判` → `港口研判`；入口页 `昆吾 · 智能研判` → `智能研判`。品牌方块统一为**单个汉字**（公安 `警`、金融 `金`、港口 `港`、入口页 `研`）——第一版金融用了 `¥`，同一排里混了符号与汉字，入口卡也改成 `金`；`registry.js` 三张卡的 `icon` 同步。
     · **门户左栏「智能研判」图标**：`Icons.share`（三点连线，看着像「分享」）→ 新增 `Icons.analysis`（放大镜 + 镜内三根柱，`static/js/icons.js`；`app.js` 那颗链接改用它）。`share` 仍给真正的分享入口用。
     · **已验**：38 passed（入口/金融真数据/门户入口/心跳接线/主题五文件）；headless 复核 —— 入口页「研 · 智能研判」+ 三卡「警/金/港」、金融壳「金 · 金融研判」、公安壳「警 · 公安研判」、门户左栏新图标可见，无 pageerror；900px 无横向滚动。
     · ⚠️ **浏览器需强刷**（`icons.js`/`app.js` 是静态文件，普通刷新可能吃旧缓存）。
     · ⚠️ **未验**：港口壳（`planned`，入口点不进去）的「港 · 港口研判」只做了字符串/单测级确认，没截图。

527. 🆕 **金融行业包五页接真数据（`demo_finance`）（2026-11-28；新 `packs/finance/live.js`；`packs/finance/manifest.js` 加 `PACK.pack` + 页脚占位；`packs/finance/views.js` 三处裸色值换 token；`packs/registry.js` 金融 `status:"live"`；`framework/framework.js` 图例起点改为按组宽右对齐；新判据 `tests/test_finance_pack_live.py` 8 条 + F1~F6；`tests/test_investigation_industry_entry.py` M1 锚点改成金融包唯一串、期望名单加 `finance`；**零后端改动 ⇒ 不用重启，静态壳无构建）**：
     · **为什么**：金融包此前只有原型数字（`data.js`）与编造的「数据源 5/6 在线」，后端领域包与 `demo_finance` 却已就绪 ⇒ 状态栏只能写「前端接入中」。本批把五个页全部换成对本空间业务库的**只读**查询，⛔ 没造新数据、⛔ 没调模型。
     · **五个页各自取什么**：总览 ← 一张多子查询 KPI（客户/账户/流水/风险事件）+ 最近 7 日双线（交易笔数/风险事件）+ 规则构成 + 渠道分布 + 数据源心跳（与页脚**共用同一个 Promise**）；工作台 ← 按账号/客户号/姓名展开「命中账户 → 最近 40 笔对手方」关系图（`FW.graph`，⛔ 模型）；资金链路 ← 规则筛「进/出各 ≥3 笔」的账户（过渡指数=min/max，定义卡明说**不是定性结论**）；重点账户 ← 按最高风险分排序 + 最近事件/流水；报告库 ← `GET /api/v1/reports/runs` 台账（本空间 0 条 ⇒ 诚实空态）。页脚用户 ← `/auth/me`，领域包 ← `PACK.pack.id` 与 `/api/v1/entity-graph/pack` 核对。
     · 🔴 **`/execute` 的陷阱（本批最贵的一处）**：数据库报错时仍回 **HTTP 200 + `executed=true` + 空 rows**（实测 `only_full_group_by` 1055：趋势卡的关联子查询 `GROUP BY` 报错 ⇒ 卡片空白但零报错）。`runSQL` 现在**同时**判 `executed` 与 `execution_error`（F6 变异），趋势 SQL 改成派生表 `LEFT JOIN`。
     · **演示库的日期口径**：`fin_txn` 数据由 2025-01-01 + 0..540 天生成，**最新一笔 2026-06-25** ⇒ 「最近 7 日」必须锚 `MAX(txn_at)`，用 `CURDATE()` 会得到全零。
     · **观感三处**：①「最近风险事件」容器必须带 `alert-list` —— 否则 `.alert-item` 退化成 block（106px/条），右卡被撑高、条目被裁；②命中卡窄列原单行 flex 会把等级挤成「中\n风\n险」竖排 ⇒ 改 `flex-wrap` + 类型·余额另起一行（暗色截图复核）；③`framework.js` 图例原按固定 120px 步进，第 2/3 条跑出画布 ⇒ 改按组宽右对齐（公安包同源，一并受益）。
     · **已做的验证**：① `test_finance_pack_live.py`(8) + `test_investigation_industry_entry.py` + `test_police_sources_runs_wiring.py` + `test_investigation_shell_theme.py` 四文件合计 ⇒ **32 passed**；② F1~F6、M1 逐条如期红（F5 首版「finance→public-security」两边都是合法包号 ⇒ **不红**，改成后端不存在的 `finance-v2` 才红），还原逐字节一致；③ headless Chrome **真数据**：KPI 240/494/6,077/320、趋势 14 个点（06-19~06-25）、规则合计 320、渠道 6 行、心跳「在线 1/1」、领域包「金融 · 客户资金研判 · v1.1.0」、工作台「6228」命中 3 账户 + 15 节点、资金链路 10 个候选、重点账户真风险表、报告库诚实空态；④ 未登录态五页均可打开、接口全 401 且页面写明原因；⑤ 1440/900px 均无横向滚动，`PAGEERRORS=[]`。
     · ⚠️ **验证方式的边界（⛔ 别当作已验登录）**：`huggingbe` 空间的 `cq` 密码未知 ⇒ 真数据截图用的是**本机临时铸的 JWT** 注入 cookie（`create_token("cq","huggingbe","admin")`，未改任何数据）。**真实密码登录路径、`analyst` 角色视角、手机真机均未走**。
     · ⚠️ **仍未验**：① 报告库**有运行记录**时的分组/预览（本空间 0 条，只在测试夹具里见过形状）；② 总览事件卡固定只取 5 条，多于 5 条时的分页/滚动未做；③ 暗色只截了工作台与总览，资金链路/重点账户/报告库**深色未逐页看**；④ 公安包受 `framework.js` 图例修复影响的图表未回归。
     · **明确不做**：冻结/限额等管控动作**没有后端接口**，页面如实写「无接口，不提供按钮」；⛔ 造了假按钮。港口包仍未接（`planned`）。

526. 🆕 **研判入口 = 行业选择页 + 产品化外壳（2026-11-28；`packs/registry.js` 新 / `boot.js` 新 / `launcher.css` 新；`index.html` 去掉写死公安包、改 registry+boot、顶栏「← 返回工作台」（2026-11-28 改：原「⇄ 切换行业」在已选行业的空间里是死链，已撤）；`packs/{police,finance,port}/views.js` 去掉 `FW.init(PACK)`；`packs/police/live.js` 心跳/领域包核对改挂 `__INV_AFTER_INIT__` + 骨架占位；`framework/demo-banner.js` 从 30px 常驻条改成顶栏「ⓘ 数据口径」浮层；新判据 `tests/test_investigation_industry_entry.py`（8 条 + M1~M5）；**零 `.py` 改动 ⇒ 不用重启**）**：
     · **为什么**：用户要的是「进研判先选行业，不同行业不同界面」。但行业在本仓是**空间属性**
       （`Tenant.config["entity_graph"]["pack"]` + 数据源 + 语义层同一套口径）—— 页内硬切会
       出现「界面写着金融、查的却是公安库」而两边都不报错。⇒ 本批按「一空间一行业」做
       **入口 + 诚实状态**，不做页内切换。
     · **三个状态（registry.js 是唯一名单）**：`live`（公安，前端包+后端包+真数据都在）、
       `space`（金融，后端 `finance` 已注册、前端包还是原型示例数字）、`planned`（港口，
       后端包与演示库都没有）。🔴 `live:false` 的包 **boot.js 一律拒绝加载**（加载 =
       把编造数字端上屏，而横幅写着「壳内已无演示数字」）。未知 `?pack=` **报错，⛔ 不回落公安**。
     · **动态注入顺序（本批的核心不变量）**：`manifest → data → views → live`，**然后**才
       `FW.init(window.PACK)`；`__INV_AFTER_INIT__` 再补心跳与领域包核对（init 会把 `PACK.foot`
       灌进侧栏，提前写会被**静默抹掉**）。判据同时钉住「任何 views.js 不得自己 init」（SW7）。
     · **产品化**：入口页三张卡（当前空间可进入 / 前端接入中 / 规划中 / 需切换空间账号，未登录
       诚实提示去登录）；壳顶栏「← 返回工作台」（2026-11-28 改：原「⇄ 切换行业」在已选行业的空间里是死链，已撤）；首屏取数用骨架条，不再是一句「正在读取…」；
       顶上那条 30px 深色「演示条」改成「ⓘ 数据口径」按钮 + 浮层（文案一字未减，删掉的是常驻）。
       `demo-banner.js` 文件名保留（`data-live-pages`/`data-live-text` 是 pytest 的抠文案入口）。
     · **已做的验证**：① `test_investigation_industry_entry.py` 8 + `test_police_sources_runs_wiring.py`
       10 + 其余壳 5 文件 29 passed（`--no-cov`）；② M1~M5、SW6、SW7 **逐条如期红**，还原逐字节一致；
       ③ `node --check` 覆盖 index.html 引的脚本 + `packs/*/*.js` + boot/registry；④ headless Chrome
       （未登录）：`/investigation` 入口页三卡与「未登录」提示、`?pack=public-security` 五导航页、
       `/static/investigation-dist/index.html` 默认公安、`?pack=finance` 与 `?pack=nope` 的拒绝页、
       「ⓘ 数据口径」浮层可开 —— **全程无 pageerror**，接口全 401 的诚实空态。
     · ⚠️ **未验**：① **登录态**的入口页（应显示「当前空间生效领域包：公安」+「进入研判 →」；
       金融空间 `huggingbe` 应显示「当前空间 · 前端接入中」）；② 真机（headless 已截图：深色入口页与
       数据口径浮层可读、900px 单列无横向滚动，但 retina/手机浏览器未看）。
     · ⚠️ **顺手发现（未改）**：`/static/investigation-dist/`（目录本身）一直是 **404** ——
       FastAPI `StaticFiles` 没开 `html=True`，旧入口只有 `/static/investigation-dist/index.html` 可用。
       本批未动它（是否要开目录索引是另一个决定）；boot.js 对两种 pathname 都能落到默认公安包。

525. 🆕 **研判总览另外两栏接真数据：「数据源接入」← 心跳读端点（新 `GET /api/v1/investigation/datasources`）、「预警流」→ 改成「最近研判运行」（2026-11-28；`api/routes_investigation.py` 加端点；`packs/police/live.js` 加 `loadSourceHealth`/`srcSummary`/`paintSourceHealth`/`renderSources`/`renderRuns`；`manifest.js` 页脚加 `id="srcHealth"`；`index.html` 横幅改写；新判据 `tests/test_police_sources_runs_wiring.py` 8 条 + SW1~SW5；**改了 `.py` ⇒ 需要重启 :8000**）**：
     · **为什么**：`police-wiring-map.md` §1.6 原写「没有逐数据源健康端点」，**过期了** ——
       P1-3 的心跳（2026-10-24）一直在跑：每台库独立短连接 `SELECT 1`，`DatasourceStore.set_health`
       把结果落进 `item["health"]`。缺的只是**给研判壳的读面**（超管面 `/admin/datasources`
       带凭据、且 analyst 进不去）。
     · **端点形状**：`{enabled, interval_s, items:[{id,name,db_type,health|null}]}`。
       `analyst` 档（与提取的落库目标下拉同档）；⛔ 不回主机 / 账号 / 库名 / 密码；
       `__generated__` 伪数据源跳过。`interval_s` 与后台循环同样 `max(300, …)`。
     · **三态（这批的重点）**：① `health` 缺失 ⇒ `null`（**没探测过 ≠ 连不上**，
       ⛔ `ok=false`）；② 心跳开关关着 ⇒ `enabled=false`（屏上写「心跳已关闭」，旧值由
       `checked_at` 自己说）；③ 心跳 `checked_at` 是「探测于」，⛔ 不是「数据截至」——
       它回答连接，不回答数据新鲜度（页脚/卡脚注都写了这句）。
     · 🔴 **同一个数不能两处各算**：侧栏页脚与总览卡共用 `loadSourceHealth()` 的**同一个
       Promise** + 同一个 `srcSummary()`。各 fetch 一遍的后果是两次之间心跳翻面 ⇒
       「页脚 3/4 在线、卡片 2/4 在线」而零报错（SW2 钉住）。
     · **「预警流」改名**：线索表仍不存在，这一栏改成「最近研判运行」（`/investigation/overview`，
       问句 / 步数 / 节点·边 / 失败），卡片脚注写明「线索/预警尚未落库，⛔ 不是实时预警」；
       总览脚注也同步说了。⚠️ 断言必须抠出 `renderRuns` 再判 —— 全文件判文本会被总览脚注里
       同一句话喂饱（SW3 第一版就是这么假绿的）。
     · **已做的验证**：① 新 8 条 + 辖区 5 条 + 总览端点 6 条 = 19 passed（`--no-cov`）；
       ② SW1~SW5 **逐条如期红**，改完 SW3 的抠函数判据后只剩它复跑；③ `node --check` 过；
       ④ `mutate.py` 还原逐字节一致。
     · ⚠️ **未验（没开浏览器）**：① 三栏布局里数据源表的宽度（4 列，错误文案可能换行很高）；
       ② 心跳刚启用时全部「尚未探测」的观感（灰点 + 每 15 分钟一轮的说明）；
       ③ 侧栏页脚文案变长后在窄屏是否换行；④ 运行卡「有拦截」琥珀标签的对比度。
     · 🔴 **重启**：改了 `api/routes_investigation.py` ⇒ **需要用户自己重启 :8000**；
       未重启时 `GET /investigation/datasources` 404 ⇒ 两处都会显示「读取失败」
       （⛔ 不会回落 mock）。**更新（11-28 晚）**：:8000 已在 19:35 重启过新代码
       （`GET …/datasources` 回 **401** 而非 404）⇒ 路由已生效。
     · 🆕🔴 **先修「整页全空」（用户实测）**：本批往 `manifest.js` 的 `foot:` **模板字符串**注释里
       写了反引号 ⇒ **模板提前闭合** ⇒ `Unexpected identifier 'live'` ⇒ `FW` 未建 ⇒
       data/views 连锁失败 ⇒ 页面只剩横幅。**本文件 8 条文本断言当时全绿**（文本在文件里 ≠
       页面跑得起来）。修法：注释里不写反引号；新增 `test_shell_scripts_parse`
       （对 `index.html` 引的每个经典脚本跑 `node --check`）+ SW6（塞回反引号 ⇒ 红）。
     · 🆕🔴 **同批第二个真缺陷：首屏没走 live loader**：`views.js` 末尾就 `FW.init(PACK)`，
       首屏那次 `FW.switch` 早于 live.js 的包装 ⇒ 只认 hash 时，**裸 `/investigation`**（主入口、
       无 hash）停在 `views.js` 的演示卡（含「数据源接入 5/6」这种编出来的数），与横幅
       「壳内已无演示数字」相矛盾且零报错。修法：`const startPage = FW.current || location.hash…`；
       新增 `test_first_paint_runs_live_loader` + SW7。
     · **headless Chrome 复验（未登录，故接口全 401）**：`/investigation` 五个导航页均无
       `pageerror`；总览首屏已是 live 版（`ovSources`/`ovRuns` 存在、标题为「最近研判运行」）；
       侧栏页脚显示「数据源健康：读取失败」（401，符合未登录预期）。
       ⚠️ **登录态下的真实数字仍未验**（401 下全部是「读取失败」的诚实空态）。

524. 🆕 **超管门户「空间列表」加「默认配色」列 + `PUT /admin/tenants/{id}` 收 `investigation`（2026-11-28；`api/schemas.py` 加 `TenantUpdateRequest.investigation` / `TenantOut.investigation`；`admin/tenant_routes.py` 校验 + 落库 + 审计 + 三处回显；`static/user.html` 加列 / 下拉 / `spPalettes` / `spPaletteLabel`；判据 `tests/test_investigation_ui_palette.py` +5 条 + IV1~IV3、新 `tests/test_user_html_space_palette.py` 3 条 + UT1~UT2；**改了 `.py` ⇒ 需要重启 :8000**）**：
     · **为什么**：#523 把空间默认配色的写入面放在了壳的配色菜单里（= 只能设**自己所在空间**）。
       本批把它搬到超管门户的空间配置面 —— 跨空间能设，且与 `mcp_ext` 的两个写面同形
       （`PUT /agent/config` 自空间 / `PUT /admin/tenants/{id}` 跨空间，改同一列、互为镜像）。
     · **形状**：`{"investigation": {"palette": "archive|command|gov"}}`。
       ⚠️ 缺键 = **这一次不动它**（⛔ 不是恢复档案台——只改名字的脚本不该顺手抹掉配色，IV2）；
       未知键 / 未知值 ⇒ **400**，库里不动（IV1）。
       `TenantOut.investigation` 恒下发 `{"palette": 生效值, "source": space|invalid|default}`，
       `invalid` 在门户里显示成「档案台（原值无效）」+ 红框（⛔ 只画档案台会与"没配过"同形）。
     · 🔴 **第五处 id 名单**：门户下拉的 `spPalettes`（CSS / `FW.palettes` / 引导脚本 / 后端
       `PALETTES` 之外的第五处）。漂移症状 =「超管选了保存成功、壳里静默回落档案台」；
       判据直接 import 后端 `PALETTES` 逐字比对（UT1）。
     · **已做的验证**：① 后端 11 passed（门户写→壳读回 / 未知值 400 且不动 / 未知键 400 /
       缺键保持 / 列表回 `invalid`），IV1~IV3 全红；② 门户 3 passed（名单比对 / 下拉绑定与
       草稿初始化 / invalid 可见），UT1~UT2 全红；③ `test_portal_templates_compile.py`
       （`@vue/compiler-dom` 真编译 `user.html`）+ `test_tenant_features_api.py` +
       `test_write_conflict_cas.py` 合计 94 passed；④ `mutate.py` 还原逐字节一致。
     · ⚠️ **未验（没开浏览器）**：① 新列加上后表格在 1440/1280 宽度下是否显得挤
       （表头总宽约 +104px）；② `<select>` 在本页原生样式下的观感（本仓没有 `type=number`
       先例，同样也没有 select 先例——可能被 `.data-table` 样式接管）；③ 保存后列表徽章即时刷新
       （走 `loadSpaces()`，逻辑上会）；④「原值无效」红框在深色门户主题下的对比度。
     · 🔴 **重启**：改了 `api/schemas.py` 与 `admin/tenant_routes.py`
       ⇒ **需要用户自己重启 :8000**；未重启时门户保存会 422/字段被忽略（Pydantic 丢未知字段），
       而壳侧 `GET /ui` 仍是 404（#523 那条同样待重启）。

523. 🆕 **研判壳 · 空间默认配色（B 批）+ 写面 `PUT /api/v1/investigation/ui`（2026-11-28；新 `utils/investigation_config.py`；`api/routes_investigation.py` 加 `/ui` 读写；`framework.js` 加 `loadSpacePalette`/`saveSpacePalette`/来源标签/两个动作；`framework.css` 加菜单底部样式；判据 `tests/test_investigation_ui_palette.py`（6 条 + UV1~UV3）+ `test_investigation_shell_palette.py` +3 条 + PS1~PS4；**改了 `.py` ⇒ 需要重启 :8000**）**：
     · **为什么**：用户 2026-11-28 拍板的配色分两层 —— 用户侧（localStorage）已在 #521 落地，
       本批补**空间默认**：一个空间默认「指挥中心」，没自己选过的人一开就是那套。
     · **落点**：`Tenant.config["investigation"]["palette"]`（缺键 = `archive`）。
       读 `GET /api/v1/investigation/ui`（轻、模块门 `agent`，与 `/entity-graph/pack` 同一类）；
       写 `PUT` 同端点（**空间管理员**，角色门**引用** `routes_crud_stats._require_admin`）。
       写内层块**读-改-写**（`{**block, **patch}`），⛔ 整块替换（UV2 判的就是这条）。
     · 🔴 **开屏优先级**：URL `?palette=` > 用户 localStorage > 空间默认 > `archive`。
       空间默认是**第二次画**（前端在 `FW.init` 后异步读，读不到就保持 archive），
       ⛔ 不写 localStorage（写进去就变成"我的选择"，以后改默认/换空间都不跟）。
       ⛔ **不轮询**：管理员改默认不推给已打开的页面（跟随会让全空间的屏当场集体重画）。
     · **切换器**：按钮显示来源（「空间默认：X」/「X（链接指定）」），菜单底部列
       「空间默认：X · 你是管理员，可改」+「跟随空间默认」（清掉自己的份）+「把当前配色设为空间默认」
       （`can_set` 由服务端按角色算）。保存失败**写在菜单底部且菜单不关**（⛔ 静默失败）。
     · **无效值**：库里存了白名单外的 id ⇒ 生效 `archive`，但 `source="invalid"`，界面明说
       「空间默认配了无效值，已回落档案台」（⛔ 当成没配过，管理员会以为配上了）。
     · 🔴 **偏离 worklist 原话**（据实记录）：原计划「写面走现有平台配置注册表」，
       但那张注册表登记的是**全局 `.env` 字段**（超管、进程级），而本项是**按空间**的配置
       ⇒ 走它会错层级。改为本壳端点族（`routes_investigation.py` 的 `/ui`）+ 管理员门，
       与 `PUT /agent/config` 同一类空间写面。**没有新开界面**：入口就是壳的配色菜单。
     · **已做的验证**：① 后端 6 passed（缺键 archive / 写读回 / 无效值 invalid / analyst 403 /
       未知 400 且库不动 / 读-改-写保留 `future_key` 与 `agent_config`），变异 UV1~UV3 全红；
       ② 前端 15 passed（新增：只对没选过的人生效 + 不落盘 + 不轮询 / 来源与两个动作 /
       后端白名单与壳三处逐字一致），PS1~PS4 全红（含「后端白名单多一个 id ⇒ 空间默认永不生效、保存却 200」）；
       ③ `mutate.py` 还原逐字节一致；④ `node --check` 过。
     · ⚠️ **未验（没开浏览器）**：① 空间默认与新配色在**第二次画**之间的闪动
       （用户没选过且空间默认 ≠ archive 时，会先画档案台再换 —— 预期 <300ms，没量过）；
       ② 菜单底部两项在窄屏/深色三套配色下的观感；③ 「设为空间默认」的失败路径真实 UI；
       ④ 管理员在壳里改默认后，**同一个人的其它标签页**不受影响（刻意，不算未验）；
       ⑤ `can_set` 对 `super_admin` 跨空间的口径（当前：只能设**自己所在空间**的默认）。
     · 🔴 **重启**：改了 `utils/investigation_config.py` 与 `api/routes_investigation.py`
       ⇒ **需要用户自己重启 :8000**；未重启时 `GET /ui` 是 404，壳静默保持 archive（不报错）。

522. 🆕 **研判总览 · 「辖区分布」接真数据（按案发地址 `case_info.crime_address`，未匹配单列）+ geo 端点加白名单 `source`（2026-11-28；`utils/victim_geo.py` 加 `SOURCES` 表；`api/routes_crud_stats.py` 的 `/stats/bigscreen/geo` 加 `source` 形参 + 400 白名单 + 缓存键；`packs/police/live.js` 换掉空态卡 + `renderDistricts()`/`fmtMoney`/`pctAll`/`geoWhy`；`index.html` 横幅改写；判据 `tests/test_victim_geo.py`（+5 条 + VG1~VG3）、新文件 `tests/test_police_district_wiring.py`（5 条 + DW1~DW4）；**改了 `.py` ⇒ 需要重启 :8000**）**：
     · **为什么**：用户 2026-11-28 选了「辖区分布（案发地址）」这一项。此前这张卡是空态，
       理由是 `crime_address` 是完整地址、直接 `GROUP BY` ≈ 一条一组。现成可复用的正是
       大屏那条 `victim_geo` 归并口径（区县名单来自地图包、匹配不上单列）。
     · 🔴 **口径**：`source=case` ⇒ `case_info.crime_address`（**案发地**，`total_loss_money`、`file_time`）；
       `source=victim`（默认）⇒ `case_victim.address`（**常住地**）。**两列不同、问题不同**，
       两组数字不可互相解释 —— 卡片下方 `.ov-hint`、`#ovNote`、横幅三处都写了这句话。
     · **偏离原选项的地方**（据实记录）：选项原话是「用一个新端点按 `case_info.crime_address` 聚合」，
       实际改成**复用 `/stats/bigscreen/geo` 加白名单 `source`** —— 因为那个端点已经有
       模块闸门 / 列级 ACL / `guard_sql`+RLS / 四态（ok·disabled·denied·error）/ 60s 缓存整套机器，
       新端点会把它们抄一份。代价是**缓存键必须加 `source`**（否则两种口径互相串数，`VG3` 判的就是这条）。
       未知 `source` ⇒ **400**（表列名会被拼进 SQL，⛔ 不接受自由传参，`VG2`）。
     · **前端口径细节**：未匹配**单列**且**进百分比分母**（并进某个区会让屏上看起来"覆盖全市"）；
       百分比走**最大余数法**（各行各自取整会加起来 99/101）；三态文案分开
       （`disabled`=模块/地图包未开通、`denied`=无权、`error`=取数失败）。
     · **已做的验证**：① `tests/test_victim_geo.py` 20 passed（新增 5 条：case SQL 落对表列 /
       默认 source 逐字不变 / 未知 source 400 / 端点用 case spec / 缓存键含 source），
       变异 VG1（case 读成 victim 那列）/ VG2（去掉 400 白名单）/ VG3（缓存键漏 source）**逐条如期红**；
       ② `tests/test_police_district_wiring.py` 5 passed，变异 DW1（请求漏 `source=case`）/
       DW2（未匹配不进分母）/ DW3（不用最大余数法）/ DW4（横幅仍说未接）**逐条如期红**；
       其中 DW3 是在 node 里**真跑**抠出来的 `pctAll`（1/1/1→34+33+33，2/1→67+33）；
       ③ 四个判据文件合计 37 passed，`mutate.py` 还原后逐字节一致。
     · ⚠️ **未验（没开浏览器、也没连真库）**：① 真数据下这张表的观感（区县多时是否要滚动）；
       ② `crime_address` 的真实写法与地图包区名 `LIKE` 能不能对上（若大面积未匹配，屏上会看到很高的「未匹配」行 ——
       那是**如实呈现**，不是 bug；要改的是地图包名单或地址归一，不是把未匹配并进某个区）；
       ③ `total_loss_money` 单位（若不是元，`fmtMoney` 的 亿/万 档会显得离谱）；
       ④ 三套配色 × 明暗下这张表的对比度；⑤ 卡片的 60s 缓存会不会让"刚录的案子"不出现（预期会，最多 60s）。
     · 🔴 **重启**：本批改了 `src/octoever/utils/victim_geo.py` 与 `src/octoever/api/routes_crud_stats.py`
       ⇒ **需要用户自己重启 :8000**（未重启时 `?source=case` 会按老代码忽略该参数，
       即屏上仍是「受害人常住地」的数字，**不报错** —— 这正是本批新增判据 VG3/DW1 要防的那类静默错）。

521. 🆕 **研判静态壳 · 多套配色（档案台 / 指挥中心 / 政务蓝白）+ 顶栏切换器 + 演示链接参数（2026-11-28；`framework/framework.css` 加 4 个配色块 + 切换器样式；`framework/framework.js` 加 `FW.palettes`/`setPalette`/`mountPaletteSwitch`；`index.html` 加配色引导脚本；新判据 `tests/test_investigation_shell_palette.py`；**零 `.py` 改动**）**：
     · **为什么**：用户 2026-11-28 拍板「色彩至少多种可选，一个是为了平台主题，一种是用户侧主题」，
       并确认**三套都要**。这三套是「配色」，与「明/暗」是**两个维度**（`data-palette` × `data-theme`），
       ⛔ 不是三套各自维护一份明暗。
     · **机制**：每套 × 每个明暗都写**完整一份 49 个 token**（⛔ 不靠继承 `:root`）。
       漏一个 ⇒ 那一处保持档案台的暖褐/亮色，在另一套配色里是一块不搭的斑，**不报错**。
       判据逐块比对 key 集合，另查「亮色底 > 0.6、暗色底 < 0.12、字色反向、面板 ≠ 页底」。
     · 🔴 **三处 id 名单**：`index.html` 引导白名单 `P` / `FW.palettes` / CSS `[data-palette="…"]`，
       逐字同一组同一序。选了 CSS 里没有的 id ⇒ 整页静默退回档案台，**看不出"配色没做"**。
     · **开屏取值**：URL `?palette=` > localStorage `investigation-palette` > `archive`；
       ⚠️ 从 URL 进来**不写** localStorage（看一次演示不该改掉用户偏好）。
     · **切换器**：顶栏右侧，`aria-haspopup="listbox"`、ESC / 点外部关闭、选中项打勾；
       `setPalette` 同值直接返回（⛔ 连点同一项会反复重跑 loader）；
       跨标签用 `storage` 事件同步（`persist:false`，否则两页互相触发）。
       图的颜色是**画的时候**取的 ⇒ 换配色必须重画当前页（CSS 自己会变，SVG 不会）。
     · **已做的验证**：① 6 条判据 + 6 条变异（PL1 CSS 选择器错名 / PL2 少一个 token /
       PL3 URL 那一支短路 / PL4 不重画 / PL5 切换器 id 漂移 / PL6 政务暗色底用亮色值）
       **逐条如期红**，还原后逐字节一致；② 上一批的 6 条暗色变异也重跑过，
       其中 D2 原先靠子串定位档案台暗色块 —— 加了配色块后 `[data-theme="dark"] {`
       在 `[data-palette=…][data-theme="dark"] {` 里**也出现**，D2 一度变绿（假绿），
       已把定位改成行首锚定后复红；③ Node 桩实测：`setPalette("command")` 生效并写盘、
       `setPalette("nope")` 回落 `archive`；④ 三个 JS `node --check` 过；
       ⑤ 三个判据文件合计 18 passed。
     · ⚠️ **未验（没开浏览器）**：① 三套配色的整屏观感与对比度（数值算过，没看图）；
       ② 切换器在 1080px 窄屏是否溢出顶栏；③ 菜单悬浮层在滚动容器里的定位；
       ④ 切配色会**重跑 loader**（总览会再发一次指标查询）；⑤ URL 参数"不落盘"的实际手感。
     · 本批**没有改 `.py`** ⇒ 不需要重启 :8000。

520. 🆕 **研判静态壳 · 暗色主题（跟随产品的 `nl2sql-theme`）+ 规则体去裸色值 + 图表画时才取 token（2026-11-28；`investigation-dist/index.html` 加引导行；`framework/framework.css` 全面 token 化 + `[data-theme="dark"]` 块；`framework/framework.js` 加 `cvar()/paint()` + `lineChart`/`graph` 改取值 + `storage` 监听；`packs/police/live.js`、`views.js`、`manifest.js` 的裸色值换 token；新判据 `tests/test_investigation_shell_theme.py`；**零 `.py` 改动**）**：
     · **为什么**：`dark-mode-adaptation-gaps` 那三类缺口这个壳**三条全中** ——
       ① 不读 `nl2sql-theme`（门户翻黑、研判页仍亮）；② 没有暗色 token 块；
       ③ **混白**：`framework.css` 规则体里有 **49 处**裸色值（表头 `#f8f5ef`、按钮/证据卡 `#fff`、
       输入框 `#f6f3ee`、画布渐变、标签四色底…）。第 ③ 类最险：切暗色后是一块块白底 + 走 token 的字，
       **不报错**，且"只看一处"永远发现不了。
     · **引导行**：`index.html` 里一行 `<script>` 把 `localStorage['nl2sql-theme']` 写到 `<html data-theme>`，
       **必须在样式表之前**（放到 `</body>` 前会先按亮色画一帧再翻黑＝闪白）。
       与产品同一个钥匙（`src/octoever/static/index.html:4`），不另立一套。
     · **token 化**：新增面/线/字三层 token（`--surface-2/3`、`--surface-raised`、`--hover`、`--rule-soft*`、
       `--track`、`--canvas-a/b`、`--concl-bg`、`--timeline-line`、`--doc-ink`、`--on-accent`、`--accent-deep`、
       标签四色底、`--chart-*`、`--graph-edge`）与侧栏/状态点 token（`--side-*`/`--dot-*`）。
       暗色块是**另一套取值**（暖褐系，不是亮度反转）；`--on-accent` 在暗色里改成深色字
       （亮锈底 + 白字对比度只有 2.4:1）。
     · 🔴 **判据的核心是"规则体里零裸色值"**：以后往 `framework.css` 里写 `background:#fff` 直接红。
       唯一白名单是 `--side-*`（侧栏亮暗本来就同色）与 `--dot-*`、`--radius`、`--font`。
     · 🔴 **图表颜色不能写死**：SVG 的 `stroke="#eee7db"` 是**属性**，不认 `var()` ⇒
       网格线/坐标轴/折线点在暗色下仍是浅色，而且浏览器里看不出"写死了"。
       `lineChart` 改成画的时候 `getComputedStyle` 取 `--chart-grid/axis/dot/legend`；
       线色允许传 token 名（`colors:["--accent"]`，`paint()` 当场解析）。
     · **主题切换**：`storage` 监听（门户在另一个标签页切主题时跟上）+ `FW.current` ⇒
       换主题后**重画当前页**（图才会变色；CSS 本来就会自动跟随）。
     · **已做的验证**：① 6 条判据 + 6 条变异（D1 删引导行 / D2 暗色块失效 / D3 表头底色写死 /
       D4 新 token 只加亮色值 / D5 折线图网格色写死 / D6 红条底色写死）**逐条实测如期红**，
       还原后逐字节一致、复跑 6 passed；② 判据另含"每个 token 暗色块必须有值"与
       "暗色底亮度 < 0.1 而亮色底 > 0.6、面板 ≠ 页底"（可算的不靠眼看）；
       ③ Node 里用桩 `getComputedStyle` 回暗色值跑 `FW.lineChart`，实测输出 SVG 里
       grid/axis/dot/line 四个颜色都是暗色 token 值；④ `node --check` 三个 JS 全过；
       ⑤ `cvar`/`paint` 两个新全局名 grep 无重名（同名函数在后加载的脚本里会**静默遮蔽**）。
     · ⚠️ **未验（没开浏览器）**：① 暗色下整屏观感（侧栏本来就深，暗色里几乎不变；卡片/表格/
       标签/红条的对比度是"算过"不是"看过"）；② 门户里切主题后研判页的联动（`storage` 事件
       只在**另一个标签页**改 `localStorage` 时触发，同页切换要刷新）；
       ③ 换主题后重画那一跳会**重跑 loader**（总览会再发一次指标查询）—— 这是有意的，
       否则图仍是旧色；④ `demo-banner` 的深色条两套主题下都不变（它是自带深底的提示条）。
     · 本批**没有改 `.py`** ⇒ 不需要重启 :8000。

519. 🆕 **领域包身份核对（前端行业标签 vs 后端领域包）：新增 `GET /api/v1/entity-graph/pack` + 侧栏页脚显示 + 不一致挂红条（2026-11-28；`api/routes_entity_graph.py` 加端点；`packs/police/manifest.js` 加 `pack:{id,version}`；`packs/police/live.js` 加 `loadPackIdentity()`；新判据 `tests/test_entity_graph_pack_identity.py`）**：
     · **为什么**：`police-wiring-map.md` §4 验收项 3 —— 前端按**写死**的行业标签渲染，
       后端按 `Tenant.config["entity_graph"]["pack"]` 解析领域包（图例/实体归一/标签规则全跟着它走）。
       两边对不上时"界面写着公安、取数按金融"，**两边都不报错**。
     · **端点**：只读包配置（轻），回 `{pack:{pack_id,label,version,nodes,edges}, requested_id}`。
       ⚠️ 与 `/bindings`（要连数据源读 schema、可能 unknown）分工不同，页脚每次开屏都能拿。
     · 🔴 **`requested_id` 是这一批的重点**：租户配了一个**不存在的包 id** 时，
       `resolve_pack_id` 只 warning 就回落默认包（回落本身是对的，不该因配置抖动换口径）。
       若端点把两个值都写成回落后的包，界面就只能显示"一致" —— 用户配错的 id **永远没人告诉他**。
       ⇒ 两个值不相等 ⇒ 页脚红点 + 内容区顶上红条「本空间配置的领域包 id「x」不存在，已回落」。
     · **前端**：`manifest.js` 声明 `pack:{id:"public-security", version:"1.0.0"}`；
       `live.js` 开屏取一次真值（⛔ 不放 `LOADERS`，那是按页重跑的）：
       一致 ⇒ 页脚「领域包：公安 · 涉诈研判 · v1.0.0」；不一致 ⇒ 红条说明"以服务端为准"；
       读取失败 ⇒ 页脚写「读取失败（原因）」，⛔ 不静默当一致。
     · **已做的验证**：① 3 条判据 + 3 条变异（PK1 前端换成不存在的包 id / PK2 版本号忘了跟 /
       PK3 端点吞掉配置值）**逐条实测如期红**，还原后逐字节一致、复跑 3 passed；
       ② 端点用 TestClient 实测：无覆盖时 `requested_id == pack_id`；给临时空间配
       `entity_graph.pack="no-such-pack"` ⇒ 生效包回落 `public-security` 且
       `requested_id` 原样保留；③ 临时空间用 `get_tenant_store().create/delete` 建删，
       ⛔ 没往 `default` 空间写（写共用空间漏还原是别的用例莫名变红的源头）。
     · ⚠️ **本次又改了一个 `.py` ⇒ 仍需重启 :8000**；重启后 `GET /api/v1/entity-graph/pack`
       才存在，壳开屏也才拿得到领域包。
     · ⚠️ **未验（没开浏览器）**：① 左栏页脚下多出一行「● 领域包：公安 · 涉诈研判 · v1.0.0」（绿点）；
       ② 把某空间配置改成不存在的包 id ⇒ 内容区顶上出现红条、页脚红点（**这条最容易退化**：
         红条只在 `.content` 前插一次，`id="packMismatch"` 已存在就跳过）；
       ③ 服务端把 `version` 升到 1.1.0 而前端忘了跟 ⇒ 判据红（PK2），但**界面**只会显示
          服务端版本，不会报错 —— 这是有意的：前端版本号只用于"两边同源比对"。

518. 🆕 **研判静态壳 · 最后一页「重点人员与布控」改整页空态 + 明示条去掉「演示」（2026-11-28；`packs/police/views.js::persons()` 重写；`packs/police/data.js` 删 `persons`/`controlMeasures`；`index.html` 明示条 `data-flag="静态壳"`；`framework/demo-banner.js` 支持 `data-flag`；**零 `.py` 改动**）**：
     · **为什么整页空态**：仓里**没有人员对象库**（没有人员表、没有布控措施表、没有卡口/基站
       事件表，也没有 `/persons` 读端点）⇒ 这是**产品缺口**，不是接口欠账（`police-wiring-map.md` §1.11）。
       原来那屏是"王某 风险分 87 · 车牌浙A·8K22 · 卡口 K2 命中 · 四条勾选的布控措施" ——
       **名字和车牌都像真的**，是这个壳里最容易被当真的一类假数据。
     · **空态写了三件事**（⛔ 不写"暂无数据"这种含糊话）：① 这一页没有数据来源，
       刷新/换账号/重启都不会有；② 原型里那些人名车牌是编的、已撤下；③ 为什么不能替代 ——
       风险分/前科/触网次数都**没有可算的列**。
       ⇒ 空态里放了两条**真能走的路**：「先跑一次研判 →」`#workbench`、「看待处置的串并簇 →」`#clusters`。
     · **连带删数据键**：`data.js` 的 `persons` / `controlMeasures` 两键已删 ——
       留着就是下一次"顺手接回来"的入口（页面缺东西 → 有人接回去 → 界面上看不出是编的）。
     · **明示条**：五页接完 ⇒ 壳里**一个编造数字都不剩**，还挂「演示」两个字就与事实相反。
       `demo-banner.js` 加 `data-flag` 覆盖（默认仍是「演示」），本页传 `静态壳`；
       正文改成"已接真实接口的四页 + 没有来源的一律空态并写明原因 · 壳内已无演示数字"。
     · **已做的验证**：① 在 Node 里**真渲染** `PACK.pages.persons()`（stub `window`/`FW`）：
       输出 1904 字符、4 张卡 4 个 `.empty`、**无** `<table>`／`type="checkbox"`／`timeline`
       ⇒ 假交互确实没了；② `data.js` 顶层键里 `persons`/`controlMeasures` 已不在；
       ③ 四份脚本 `node --check` 全过；④ 新增判据 2 条 + 变异 H1/H2 **实测如期红**，
       还原后逐字节一致、复跑 6 passed（连同 517 的 4 条）。
     · ⚠️ **未验（没开浏览器）**：① 左栏点「重点人员与布控」是一屏空态 + 两张卡 + 底部说明条，
       ⛔ 没有表格/复选框/「提交布控」按钮；② 空态里两个按钮能跳到工作台/串并；
       ③ 明示条左侧标签是「静态壳」（不是「演示」），正文是新句子；
       ④ 深色模式下空态与说明条（用 `--accent`/`--accent-soft`/`--ink-2`）是否可读 ——
          这页与整个壳一样**没有暗色块**，属已知缺口。

517. 🆕 **研判静态壳进导航：门户左栏「智能研判」=「智能调度」下方那颗（2026-11-28；`static/js/app.js` 左栏加一 `<a>`；`main.py::_PAGES` 注册 `/investigation`；`investigation-dist/index.html` 资源改**绝对路径**；`framework/demo-banner.js` 右侧「不进导航」换成「← 返回工作台」）**：
     · **为什么**：用户原话「不是说要平级嘛，我在对话页面，运行大屏、智能调度下方不就好了吗」
       ⇒ 它不再是"要记住的 `/static/investigation-dist/`"，而是门户左栏里一颗与
       「全局大屏」「智能调度」同排的图标（顺序：大屏 → **智能调度 → 智能研判** → 爬虫 → 提取 …）。
     · **能力门**：与调度**同一道** `App.featureOn('agent')` —— 研判的图/报告都跑在调度那条链路上，
       它是 agent 模块里的**产品面**，⛔ 不是第五个模块。空间没开调度 ⇒ 两颗一起不显示，这是对的。
       ⛔ 别改成 `App.can(...)`：那会把 analyst/editor 一起误挡（`crawl` 键在 `can()` 里不存在，
       未知键默认阈值 100）。
     · 🔴 **本批的真坑：干净 URL 下相对资源路径会 404，且整页"只是没样式"不报错。**
       壳里原来写的是 `framework/framework.css` / `packs/police/*.js`（相对当前目录）。
       在 `/static/investigation-dist/` 下能解析对；改成 `/investigation` 后浏览器会去找
       `/framework/framework.css` ⇒ **404、无样式、无脚本，控制台只有一串 404**。
       ⇒ 七处 `<link>/<script>` 全部改成 `/static/investigation-dist/...` 绝对路径。
       ⛔ **别改用 `<base href="/static/investigation-dist/">`**：框架的导航是
       `<a href="#" data-page=…>`（`framework.js:81`），`<base>` 会把 `href="#"` 的解析目标
       换成别的文档；虽然点击处有 `preventDefault()`，但中键/右键开新窗就会跳到
       `/static/investigation-dist/#`。绝对路径没有这一类语义副作用。
     · **旧地址仍然活着**：`/static/investigation-dist/` 没摘（书签/外部链接），两个入口同一份文件。
     · 🔴 **还必须登记到公开路径**：`middleware/tenant.py::_PUBLIC_EXACT` 加了 `"/investigation"`。
       页面壳一律匿名可达（同 `/agent`、`/bigscreen`）；漏加的表现不是白屏也不是跳登录，
       而是一屏 **401 JSON**（`{"detail":"Missing authentication token"}`）——
       所以**不能**靠"我本机有 cookie 能打开"来判这条接对了。
     · **明示条**：右端原写「静态页 · **不进导航** · /static/investigation-dist/」—— 今天当场说反了，
       改成 `← 返回工作台`（→ `/`）。本壳是**整页加载**，从门户点进来没有可退的 history 栈，
       没这个出口用户会以为进了死胡同。
     · **新增判据 `tests/test_investigation_shell_entry.py`（4 条 + 4 条变异，全红过）**：
       ① `"/investigation" in _PUBLIC_EXACT`；② `TestClient(app).get("/investigation")` = **200**
       且是这份壳（判 200 不判"非 401"：文件名写错时是 **500**）；③ 壳里所有 `src`/`href`
       必须以 `/` 开头（⛔ 相对路径）；④ 左栏 `/investigation` 排在 `/agent` 之后、中间不夹别的模块。
       变异 S1~S4 逐条实测**如期红**，还原后逐字节一致、复跑 4 passed。
     · **已做的验证（不是浏览器，是编译/静态/HTTP 级）**：① 左栏模板用
       `@vue/compiler-dom` **真编译**（门户无构建，`node --check` 拦不住模板错误）：0 error，
       `href="/investigation"` 在、且排在 `href="/agent"` **之后**、模板内无多余反引号；
       ② `node --check` 过 `app.js` 与 `demo-banner.js`；③ 七个资源路径逐个 `test -f` 存在；
       ④ :8000 实测 `/static/investigation-dist/index.html` 与五份 js/css、`echarts.min.js`
       全 **200**；⑤ `/investigation` 在**重启前**带 Bearer 打是 **404**（路由还没注册）、
       `/agent` 同 token 是 **200** —— 说明 401/404 的差别确实来自这条 `_PAGES` 路由，
       ⚠️ 不带 token 时全站未知路径都是 **401**（中间件先拦），⛔ 别拿 401 当"路由在"的证据。
       ⇒ 真正证明"接线对了"的是上面那条 **TestClient 200**（它走的是新代码），:8000 的 404
       只是"旧进程还没重启"。
     · ⚠️ **本次改了两个 `.py`（`main.py::_PAGES` + `middleware/tenant.py::_PUBLIC_EXACT`）
       ⇒ 要重启 :8000 才能访问 `/investigation`**（重启前那个地址是 404；带 token 也一样）。
     · ⚠️ **未验（没开浏览器）**：
       ① 左栏「智能调度」下方多出一颗（网络图标的 share glyph），悬停提示「智能研判」；
       ② 点它整页进入 `/investigation`：左侧深色侧栏 + 锈红主色、总览是真数字（1,008/305/147/2,000）、
          ⛔ 无样式丢失、无 404；③ 明示条右端是「← 返回工作台」，点回门户 `/`；
       ④ 直接开 `/static/investigation-dist/` 与开 `/investigation` 两种入口**外观逐字一致**；
       ⑤ 空间关掉 agent 能力后，两颗入口一起消失（不是只藏调度）。
       ⑥ 未做：研判屏与 `/agent` 里那组「研判」tab 的关系（两套面并存，见 `docs/police-wiring-map.md` §4）。

516. 🆕 **研判静态壳 · 接真数据第四批：「警情态势总览」只接已有指标 + 五块如实空态（2026-11-28；`packs/police/live.js` 加 `loadOverview/metricValue/pctInts`；`framework/framework.js::lineChart` 补零峰保底；`manifest.js` 页脚与 `index.html` 铃铛去编造数字；**零 `.py` 改动**）**：
     · **接的四张卡**（只用 `semantic/presets.py` 公安包已有的口径，⛔ 没新造）：
       案件总数=指标「案件数量」· 报案登记=指标「报案数」· 已破案/已结案=指标「案件数量」
       加 `dimensions:["case_status"]` 后**相加**（2+3 / 3，与原定义逐字一致）。
       ⚠️ 四张卡都**显式加** `filters:{delete_mark:[0]}` —— 指标定义本身**没带**软删过滤，
       不加会把已删案件算进来；脚注里写明了这是本屏加的。
     · 🔴🔴 **本批最重要的发现：语义层里「破案数」「已结案数」两个指标在库里是坏的**
       （不是本页的 bug，是**存量数据**的问题，任何屏/模型取数都会中）：
       「破案数」`expr = SUM(CASE WHEN case_status = 3 THEN 1 ELSE 0 END)` 而过滤写的是
       `case_status IN (2,3)` ⇒ 两条件取交集，**结果等于「已结案」**（实测 147，
       真破案应为 158+147=305）；「已结案数」`default_table = "case_info i"`（别名混进表名）
       ⇒ `build_metric_sql` 直接 400「默认表名不合法」。
       代码里的出厂定义（`presets.py`）这两条都是 `COUNT(*)` + 过滤，是对的；
       ⇒ 这是**存量被改过、出厂修复没生效**（`semantic/repairs.py` 原来一条规则都没有）。
       ✅ **已修（本批同做）**：`KNOWN_FIXES` 从"只改过滤串"泛化成 `match`/`set`
       （`match` 每列逐字命中才动，安全性质不变），补了两条规则；已在本机真库执行一次：
       `破案数 1 行 / 已结案数 1 行`，**第二次 0 行**（幂等）。
       修后实测 `/metrics/query`：破案数 **305**、已结案数 **147**（均为 200），
       与状态分布相加的结果逐字一致 ⇒ 两条路互证。
       ⚠️ 实测 :8000 **不重启就读到了新值**（改完库后直接再查，305/147 都对）；
       但 `repairs.py` 这段代码本身只在**启动**时跑 ⇒ 这次改的文件要下次重启才生效，
       届时第二次执行本就是 0 行（幂等），无副作用。
     · **空态五块（⛔ 一个演示数字都没留）**：重复警情（**"重复"没有定义**：同地点同手法
       N 天？相似簇覆盖？）、辖区分布（未做地址归并，`crime_address` 直接分组≈每条一组）、
       预警流（线索不落库）、数据源接入（无逐源健康端点）、重点人员/布控（无对象库，在另一页）。
       页脚原来写死的「数据源 5/6 在线」与顶栏铃铛的「6」也一并撤掉 —— 编不出分子就别给分母。
     · 🔴 **本批抓到的真坑：`time_range` 的上界对 datetime 列是「当天零点」。**
       服务端 `_date_literal()` 把任何入参（含 ISO 时间）都截成日期，再拼
       `BETWEEN 'D-6' AND 'D'`；`happen_time` 是 datetime ⇒ 上界实为 `D 00:00:00`，
       **当天白天的案件全被排除，今天那根柱子恒 0 且零报错**。
       ⇒ 前端 `end` 只能给**明天**，再在本地建轴时丢掉多出来的桶（已写进注释，⛔ 别"简化"回去）。
       实测 SQL：`... AND happen_time BETWEEN '2026-11-22' AND '2026-11-29' GROUP BY DATE_FORMAT(...)`。
     · **七天全 0 时换窗口并说明**：演示库 `happen_time` 最大到 **2026-11-16**（今天 11-28），
       近 7 个日历日确实没有行。此时再查一次**不带时间范围**的日粒度（≤340 个桶，远小于
       `MAX_LIMIT`），把图换成「数据里最后 7 天」，卡片标题改成「最近 7 天案件数（截至 11-16）」，
       脚注同时写出日历窗口与「没有偷换」。⛔ 不是静默改窗口。
     · **类型构成**：`dimensions:["case_type"]`，百分比用**最大余数法**凑满 100；
       ⚠️ 只给**类型码**（10 类里第 7 类最多）—— `/metrics/query` 不能 JOIN `case_type_dict`，
       界面上直接写「类型码→名称要走字典表，这个端点不能 JOIN」，⛔ 不去猜映射。
     · 🔴 **第二个真坑：`/metrics/query` 的 `rows` 是位置数组，不是对象。**
       实测 `{columns:["日期","metric_value"], rows:[["2026-11-10",3]]}`；
       按对象写 `r["日期"]` / `r.metric_value` ⇒ 全 `undefined` ⇒ 图全 0、卡片全「无数据」，
       **零报错**。已加 `rowObjs(out)`（按 `columns` 还原成对象）并在所有消费点统一走它；
       Node 里用真实载荷形状验过：`case_status` 分布还原后破案 = 158+147 = **305**。
       ⚠️ 前三个屏（报告库/串并/工作台）不走 `/metrics/query`，没受影响。
     · **口径可核**：每个数字都能 `<details>` 展开看服务端返回的那条 `sql`（`/metrics/query` 的
       `sql` 字段）；`executed=false`（成本防护/执行报错）**不是 0**，按失败显示原因。
     · **已做的验证（这次真的端到端跑通了 API）**：① `node --check` 三份脚本通过；
       ② 用 `create_token("changqing","default","admin")` 签了 JWT、**直打 :8000 的
       `/api/v1/metrics/query`**（Bearer，本机临时 token，未落盘）：
       案件数量 `[[1008]]`、报案数 `[[2000]]`、`case_status` 分布
       `0:142 1:438 2:158 3:147 4:123`（合计 1008 = 案件总数，交叉校验对得上 ⇒ 不会触发那条警告）、
       日粒度不带时间范围 309 个桶（< 10000，不会被 LIMIT 截断）；
       ③ 「近 7 日」窗口 `2026-11-22~11-29` 实测 **0 行**（库中 `happen_time` 最大 2026-11-16）
       ⇒ 会走「最后 7 天」回退：实测 11-10~11-16 = 3,1,0,1,0,0,1 合计 6；
       ④ `case_report` **确实有** `delete_mark`（否则报案卡 400）；`case_type` 10 类；
       ⑤ 用真正的 `build_metric_sql` 生成 SQL：日粒度别名 **`日期`**、月粒度 `月份`、
       值别名 `metric_value`，`delete_mark`/`happen_time`/`case_type` 全过列白名单；
       ⑥ 六个静态资源与 `echarts.min.js` 均 **200 application/javascript**。
       🔴 顺带修了 `FW.lineChart` 的**零峰除零**：`max=0` 时所有 `v/max` 变 NaN ⇒ 整条线画成空、
       **零报错**（新库/空数据必现）；已改成峰值 ≤0 时按 1 取分母。
     · ⚠️ **未验（没开浏览器）**：
       ① `#overview` 打开后是 4 张真数字卡（今天应显示 **1,008 / 305 / 147 / 2,000**）
          + 有折线的趋势卡（应为 11-10~11-16，值 3,1,0,1,0,0,1，卡片标题会被改成
          「最近 7 天案件数（截至 11-16）」）+ 类型构成 10 条，
          ⛔ 没有「重复警情 286 / 22.9%」「重点人员 23」「5/6 在线」这类残留；
       ② 切页往返不重复堆叠 `#ovKpi`（loader 每次整块重写 `innerHTML`）；
       ③ `<details>` 展开的 SQL 与上面实测一致；④ 侧栏页脚与铃铛新文案；
       ⑤ 深色模式下 SVG 折线仍是硬编码浅色（`#eee7db` 网格、`#9b9488` 轴字、白心点）—— 这页和
          `framework.css` 一样**没有暗色块**，属已知缺口（`docs/police-wiring-map.md` §5 第 3 条）。

515. 🆕 **研判静态壳 · 接真数据第三批：「研判工作台」改成真跑一次（SSE + 真图）（2026-11-28；`packs/police/live.js` 加 `loadWorkbench/startRun/drawGraph`；`framework/entity-graph-option.js` = 上游逐字节拷贝 + 抬头；`index.html` 加 echarts；**零 `.py` 改动**）**：
     · **整页换骨**：`views.js` 的三栏（线索入池 5 条 / 手画 SVG / 「置信度 0.87」）全部撤掉，
       换成同一套类名的新骨架：提问输入 + 步骤流 + echarts 图 + 结论。⛔ 不只换其中一栏 ——
       留一栏假的会和真结果并排，读者分不清。
     · **链路**：`POST /api/v1/entity-graph/query`（真调模型、真花额度；按钮与提示都写明）
       → `fetch` + `ReadableStream` 手解 SSE（EventSource 不能 POST）→
       `query_started`（图例/预算/`clamped`）· `step_started` / `step_result`（步骤行：
       状态/行数/耗时）· `graph_delta`（**只数增量**）· `done`。
     · 🔴 **图只在 `done` 时画一次**：增量合并语义在 `graph.py::merge_step`，前端再实现
       一遍就是第二份真值；`done.graph` 与服务端那份逐字节相同。
       ⚠️ 代价：运行中看不到图在长（画布写「图在运行结束时画」），不是 bug。
     · 🔴 **option 来自 `entity-graph-option.js` 的逐字节拷贝**（上游
       `frontend-agent/src/lib/entity-graph-option.js`，研判图谱页与对话内嵌卡共用）。
       拷贝文件抬头写明「改口径要改上游再拷过来 · 静态壳退役就删掉」，防第二真值。
       `:8000` 已实测该文件与 `echarts.min.js` 均 **200 + application/javascript**
       ⇒ `import()` 不会被 MIME 拦。
     · **诚实细节**：① `done.termination.message` 原话上屏；② `stats.unresolved > 0` 时
       明写「这些悬挂边不在图上」；③ 本次现算的串并簇列出前 5 组并写明**不落库**；
       ④ 负证据只给条数（「查过了没有」≠「没查」）；⑤ 流结束但没收到 `done` ⇒
       明写「不完整，⛔ 别当成功」；⑥ 没画出来时区分「没数据」与「画布库没加载」。
     · ⚠️ **未验（没开浏览器，也没真跑过一次）**：
       ① `#workbench` 打开后是输入框 + 三栏，⛔ 没有「线索入池 / 0.87」残留；
       ② 输入一句 → 点「开始研判」→ 步骤行逐条出现、`done` 后左栏有图、右栏有终止原因与
          `brief` 摘要（`brief` 走极简 Markdown：`#` 标题 / `-` 列表 / `**粗体**`）；
       ③ 未登录或数据源不可用 ⇒ 右栏「没跑起来」+ HTTP 原因，⛔ 不出现演示结论；
       ④ 切走再切回工作台，旧画布被销毁（不叠加两张图）；⑤ 顶部明示条新文案；
       ⑥ **真跑一次会消耗模型额度** —— 这一步只能用户自己点。
     · **已做的离线验证**：`node --check` 通过；用一个 3 点 2 边的假图真跑了一遍
       `buildGraphOption`（Node 里把 `document` 打桩）⇒ 返回 `{option, drawnCount:2…}`、
       `series[0].data` 2 点 / `links` 1 条、option 里**没有** `var(--…)` 字面量。
       🔴 这一步当场抓到一个真 bug：该函数返回的是 `{option, drawnCount, …}` **包装对象**，
       直接把返回值喂 `setOption` ⇒ **画布全空、零报错**（已改成 `built.option`）。
       ⚠️ echarts 真渲染这一步**没验**：Node 没有 canvas，SSR 在文字测量里就抛了
       —— 所以「图在浏览器里长什么样」仍然只能真机看。

514. 🆕 **研判静态壳 · 接真数据第二批：「重复警情与串并」页 → 只接「串并处置台账」（2026-11-28；`packs/police/live.js` 扩成 loader 表 + `loadClusters()`；`framework/demo-banner.js` 加 `data-live-text` 整句覆盖；`index.html` 两个 `<script>` 属性变更；**零 `.py` 改动**）**：
     · 🔴 **本批最重要的发现：候选簇没有读端点，因为它不落库。**
       `entity_graph/cluster.py::find()` 每次运行现算，随 SSE 结束帧 `done.clusters[]`
       下发；`utils/entity_graph_cluster_store.py` 抬头写明"只落决策、⛔ 不存成员载荷"。
       ⇒ **`/entity-graph/merges` 不是候选簇**，是**实体归一**候选（节点对 + rule +
       confirmed/rejected，`routes_entity_graph.py:246-336`）。`docs/police-wiring-map.md`
       §1.10 原来把两者当一回事，已就地订正。
     · **所以这屏接真数据后长这样**（都是真数据，没有一块是编的）：
       ① 左卡改成「**串并处置台账**」（`/investigation/clusters/decisions?limit=50`
       的 `recent[]`：cluster_id / 已确认并案 | 已排除 / 处置人 / 时间 / 备注，无备注写
       「（未填备注）」）；② 右上「候选簇从哪来」用 `/entity-graph/runs?limit=1` 的
       `total` + 最近一次的 `created_at / question / nodes / edges` 说清候选来自运行；
       ③ 右下「处置口径」写三态：确认/排除覆盖、**转待核=删行**、`sha1(节点id)前8位`
       ⇒ 成员一变 id 就变。
     · **撤掉两块虚构内容**（`views.js` clusters 页原样保留，只在运行时替换）：
       「簇 C-021 成员明细」（5 行假案件）与「串并依据 · 四维权重」（35/25/20/20）。
       `cluster.py` 里**没有四维权重**——它按"共用身份实体 ⇒ 案件集合 ≥ 2"连通分组。
     · **两种空态分开**：一条处置行都没有 ⇒「本空间还没有处置过任何串并簇」；
       运行台账 `total === 0` ⇒「还没跑过研判」。台账读取失败时**不猜**是哪种，
       直接写「运行台账读取失败（HTTP xxx）」。
     · **明示条**：这页只接了处置那一块，用页名说"已接真实数据"是过度声称 ⇒
       `data-live-text` 整句覆盖：「已接本空间真实数据的只有「研判报告库」与
       「重复警情与串并」页里的串并处置台账；警情数、重复警情、类型构成、辖区、
       重点人员等数字均为虚构示例。」
     · ⚠️ **本批只读不写**：确认并案 / 排除 / 转待核三个按钮**没接**——
       它们要候选簇在手（即一次运行），属于「工作台接真数据」那一批。
     · **已验证**：`node --check` 通过；`:8000` 上 `/api/v1/investigation/clusters/decisions`
       与 `/api/v1/entity-graph/runs` 无 cookie 均 **401**（路由在、门生效），静态入口 200。
     · ⚠️ **未验（没开浏览器）**：① `#clusters` 打开后左卡标题是「串并处置台账」、
       右栏两块不再出现「C-021」和「四维权重」；② 有处置记录时左卡出真行（含处置人与
       时间），没有时出上面那句；③ 台账无记录时右上说「还没跑过研判」而不是「0 次」；
       ④ 顶部明示条是那句长文案（不是按页名拼的短句）。

513. 🆕 **研判静态壳 · 接真数据第一批：只接「研判报告库」一页（2026-11-28；`src/octoever/static/investigation-dist/` 新增 `packs/police/live.js` + `framework/demo-banner.js`，三个入口 HTML 各加一行 `<script>`；**零 `.py` 改动**）**：
     用户提供的前端源码（三行业包 + 一套框架）已整包拷进产品静态目录，**只有报告库一页
     换成了真数据**，其余四页仍是写死的示例。
     · **接法**：`live.js` 只包一层 `FW.switch`（`framework.js:97`），进 `reports` 页时
       `GET /api/v1/reports/runs?limit=20`（同源 + httpOnly cookie，⛔ 不注入 Authorization），
       用返回的 `runs[]` 重绘左栏；右栏改成「运行信息」（状态 / 触发 / 账号 / 期次 / 缺口 /
       有无产物 / 运行 id）。`views.js` **一个字节没动**，删掉 `live.js` 即回到纯演示。
     · **三条口径**：① `gap_count` 三态 —— `null` 显示「缺口未知」、`0` 不显示、`>0` 显示
       「缺口 N 项」（`report/store.py::_gap_count_of` 特意分开，⛔ 别合成 0）；
       ② 该接口**读失败也返回空列表**（`list_runs` 的 `except` 不抛）⇒ 空态写成
       「可能是还没生成过，也可能是服务端读取失败」；③ 进页先把右栏那份**虚构报告正文**与
       「结论可溯源」标签清掉 —— 不清就是"演示数据替我回答真实问题"。
     · **明示条**：`framework/demo-banner.js` 在顶部插一条 30px 常驻条，`data-live-pages`
       声明哪几页是真的（公安入口 = `reports`；金融/港口两个入口整包演示），并把 `.app`
       的高度改成 `calc(100vh - 30px)`（`framework.css:29` 写死 `100vh`，否则整页多一条滚动）。
       样式从 JS 注入、⛔ 不改 `framework.css` —— 那个文件要能跟设计源码逐字对比。
     · **已验证**：`node --check` 两份 JS 通过；`:8000` 上 `/static/investigation-dist/index.html`、
       `packs/police/live.js`、`framework/demo-banner.js` 均 200，`/api/v1/reports/runs`
       无 cookie 时 401（⇒ 登录后同源带 cookie 才会通）。
     · ⚠️ **未验（本轮没开浏览器）**：
       ① 登录后打开 `http://127.0.0.1:8000/static/investigation-dist/index.html#reports`，
         左栏应是**本空间真实的运行记录**（本空间若从没生成过报告 ⇒ 那句两可的空态）；
       ② 点一条，右栏标题与正文换成该运行的台账，**不再出现**「关于滨江区入室盗窃串并案…」；
       ③ 顶部明示条写着「已接本空间真实数据的只有「研判报告库」」，且页面**没有**竖向多余滚动条
          （`.app` 高度减 30px 那条生效）；
       ④ 未登录 / 会话过期时，左栏是「读取失败（HTTP 401）」而不是演示数据。
     · 页面**未进导航**（`/static/...` 直链），四页里只有报告库是真数据这件事，别在演示时忘了说。

512. 🆕 **报告屏：非管理员也有「本次试跑区间」（补上 511 那条「他没有任何地方能给」）（2026-11-28；`api/routes_reports.py` / `tests/test_reports_api.py` / `ReportsView.vue` / `agent.css` / `reports_struct_check.js`；`agent-dist` 已重出）**：
     用户拍板形态 = **常驻一对日期 + 快捷 chip**（近 7 天 / 近 30 天 / 本月 / 清空），
     放在右栏「绑定指标槽位」组**上方**、所有用户可见（以前这对日期只活在管理员的计划向导里）。
     · **不新开机制**：`form.range_start/end` 本来就是唯一真值（向导 ④ 的「统计区间」、
       `runNow()` / `previewNow()` 的批 3d 载荷都用它），这里只是给它一个**所有人看得见**的入口。
     · **后端预检学会这对日期**：`POST /reports/bindings/check` 的 item 新增可选
       `time_range: {start,end}` ⇒ **只对 SQL 型指标**转成 `TimeRange(field="window",…)` 传进
       `build_metric_sql`（表型指标的窗口由报告链路按**每个指标自己的** `time_column` 下发，
       这里塞会判成另一件事）。仍然只有「要时间窗口但没给」这一种形状回
       `ok:false` + **`needs_window:true`** + 一句指向「本次试跑区间」的人话理由。
     · **前端**：预检载荷（槽位 + 候选）都带同一对日期；`pickBad` 放过 `needs_window`
       （⛔ 禁点 ⇒ 用户永远选不上、也看不到该先填什么）；候选预检缓存签名加区间、区间一变
       `pickCache.clear()` + 重检；快捷档用**本地日历日**拼 `YYYY-MM-DD`（⛔ `toISOString()`，
       东八区早 8 点前会少一天）。
     · **装置**：`tests/test_reports_api.py::test_bindings_check_learns_the_trial_window`
       （没给 ⇒ `ok=false` + `needs_window=true` 且理由含「本次试跑区间」；给了 ⇒ `ok=true`；
       `-k bindings_check` 2 passed）。结构检查五条新判据 + 五条新变异
       （TR1 区间不自洽也发 / TR2 不清缓存 / TR3 用 UTC 拼 / TR4 丢 `!important` /
       TR5 两框同一字段），另有 BC2b（不放过 `needs_window`）；六条逐条 `--only` 如期红、
       还原后复跑全绿。同批**放宽两条旧判据**（不是删）：`time_range` 合法携带点从
       「只有 `previewOverride`」扩到 +两条预检路（保存路逐字不许有那条原样保留）；
       `pickBad` 从「只认 `ok === false`」改成「且放过 `needs_window`」。
       断言 **2234→2239**（四处已同步：`run_all.js:8` / `EXPECTED` / `README.md:8` / `ci.yml:103`；
       `npm test` 29 份全绿）。
     · ⚠️ **未验**：这轮**没开浏览器**。控件位置 / 三个快捷档的取值 / 填上区间后那 20 条
       候选真的解禁——都还只是结构断言与源码判断。**必须**用户重启 :8000（本批 + 511 两处
       `.py` 都改了：`report/runner.py`、`api/routes_reports.py`）后在真机上走一遍：
       ①「先试一次」的回执里 `叙述生成出错` 应消失；② 不填区间时候选面板第一条仍是
       「要一对起止日期」，填上「近 30 天」后它变成可选。
     · **文案按「每句只说它所在的那个控件」收口**（用户拍板"删括号 + ④ 补来源"）：
       ① 试跑区填好态删掉「（管理员保存计划时，这对日期会一起存下来）」—— 非管理员看到的
       是一句**他做不到**的事，而计划侧那句本来就有 ④ 的卡在说；② ④（仅管理员可见）的
       统计区间提示末尾补「与右栏「本次试跑区间」是同一对日期 —— 在那里填了又保存，这里就
       变成每期都取这一段」。②是**必要的**：两处是同一份 `form.range_*`，④ 的右上角只显示
       `2026-11-01 ~ 2026-11-28` 不说来源，管理员在试跑区填了日期又保存 ⇒ 计划从此每期取
       这一段，而屏上完全正常（正是那张卡注释里点名要防的形状）。
       ⚠️ 这两句文案同样**未在真机上看过**（结构检查绿、build 已重出）。

511. 🆕 **报告屏第三轮（自己从零配一份）：找到并修掉「叙述全挂」的根因（2026-11-28；`report/runner.py` / `tests/test_report_schedule.py`）**：
     按客户路径真走了一遍：新建空白模板 → 编辑模板结构 → 保存结构 → 当选指标 → 先试一次。
     · **流程本身是通的**：建完自动选中、左栏落到「我的模板」、卡片底部出现「编辑模板结构」、
       建模板那一刻的提示写着"建好去右侧改章节"；结构编辑器保存回执正常。
     · 🔴🔴 **根因找到**：511 前那条「叙述生成出错（TypeError）」不是 0 绑定专属，
       **带绑定也一样挂**，而且 `ok=true`（报告照出、叙述全空）。按 `report_runs.llm_calls_json`
       拿到原文：`TypeError: float() argument must be a string or a real number, not 'function'`
       （`elapsed_ms=0`、`prompt_chars` 很小 ⇒ 还没到模型那一步就抛了）。
       形状：`generate_report(narrative_timeout: float | None = None)` 的**形参**被同名的
       `from .narrative import narrative_timeout` **在函数作用域里遮蔽** ⇒ `is None` 恒 False ⇒
       `float(<函数对象>)`。两遍式与单遍式都在 `narrative(...)` 这一层挂，所以两条路一致。
       **已修**：import 改名 `_default_narrative_timeout`（形参语义不变：None=默认档）。
       ⚠️ 这是**静默**的：`ok=true` 只靠回执里一行字暴露，而原有的三条真跑 `generate_report`
       的用例从不看 `narrative_error` ⇒ 一直是绿的。
     · **装置**：`tests/test_report_schedule.py` 新增 `test_narrative_gets_a_numeric_timeout`
       （断言 `narrative_error == ""` + 时限落到 `write_narrative` 上是正数；显式 `20.0` 与
       默认 `None` 两条路都钉）。`_wire_runner` 同批给 `write_narrative` 换替身（原本叙述是
       链路上唯一出网的一步，替身化后这批用例离线且能留痕）。**变异**：把 import 改回同名 ⇒
       该用例红，报错正是 `叙述生成出错（TypeError）`；还原后 31 passed。
       邻接文件 `test_report_two_pass/enrich/layout/memo_snapshot/reports_api/preview` 159 passed。
     · 🔴 **待产品决定（新发现，未修）**：非管理员**没有「统计区间」入口**（计划表单里那对
       起止时间只有管理员能存；普通用户只有"向导"能临时带区间）。后果：指标候选面板 36 条里
       **20 条直接禁用**，第一屏第一条就是「按照区域看下受害人的分布情况」，理由
       「这个口径要求时间窗口（含 {{start}} / {{end}}），调用方没有给」—— **他没有任何地方能给**。
     · ⚠️ 「我的模板」组**默认收起**（2026-10-31 的既有决定）：下次进来，刚建的那份模板藏在
       折叠组里，得先点组头（搜索框也会全展开）。观感债，未动。
     · ⚠️ **live 回归未做**：`runner.py` 是 `.py` 改动 ⇒ 需用户重启 :8000 后**重走一次**
       「先试一次」，确认回执里那句 `叙述生成出错` 消失。截图：`/tmp/rpt_w1_new.png`、
       `/tmp/rpt_w3_struct.png`、`/tmp/rpt_w4_picker.png`、`/tmp/rpt_w4_bad.png`、
       `/tmp/rpt_w5_receipt.png`。走完已把临时模板 `TPL_DCD9530140AC` 删掉（DELETE 200）。

510. 🆕 **报告屏第二轮（客户第一次配报告会卡在哪）：计划页空态补成可用空态（2026-11-27；`ReportPlansTable.vue` / `ReportsView.vue` / `agent-dist` 已重出）**：
     用 Playwright 按客户路径走了一遍：模板库 → 选指标 → 先试一次（连点两次）→ 计划 / 运行记录。
     · **已修**：「计划」页原来只有一行灰字「还没有定期计划。」—— 本空间 `canPlan=false`（「＋ 新建计划」
       不渲染），这一页就是个**死胡同**：没有说明、没有回去的路。改成共用空态壳（日历图标 + 结论 +
       两句分档解释 + 主按钮「去模板库」）。子件新增 `go-lib` 事件（薄壳 `goLibrary()` 转发，
       `tab` 仍归父件）⇒ 非管理员读「定期计划由空间管理员创建…先在模板库里填好绑定点『先试一次』」，
       管理员读「…点『保存为定期计划』，到点就会自动出一份」。
     · **判据未动**：`npm test` 29 检查 / 2234 断言全绿（没加断言）。
     · ⚠️ **发现两个问题，尚未修**（见下一条 511 待办，不是本批改的）：
       ① 🔴 **真缺陷**：0 绑定直接「先试一次」，服务端回 `narrative_error: "叙述生成出错（TypeError）"`；
          同一份 payload 在本机进程内（`write_narrative`，`tenant_id=""`，`enrich` 开/关各一次）**都正常返回**，
          ⇒ 是这个空间/这条链路的运行时才有的事，**没拿到 traceback**（`builder.py:598/940` 只记
          `type(e).__name__`）。要定位得在被吞的那两处加 `logger.exception`（**`.py` 改动 ⇒ 需重启 :8000**）。
       ② 「先试一次」**第二次点击后的回执在首屏之外**（页面不滚动），客户看不到"生了没有" ⇒ 可能连点第三下。
     本批**已在 Playwright 里跑过**（1440×900）：计划页空态渲染正常、点「去模板库」确实切回模板库 tab
     （`.rpt-tab.on` = 模板库，`/tmp/rpt_plans_new.png`）。
     ⚠️ **未验**：管理员身份下（`canPlan=true`）那一档文案与「＋ 新建计划」并存的观感。

509. 🆕 **对话空态「接下来会发生什么」三步 + 可用能力右栏换人话名（2026-11-27；`ChatView.vue` / `ToolsView.vue` / `static/css/agent.css` / `agent-dist` 已重出）**：
     接着 508 那条客户侧可用性批，补两处"第一次进来不知道怎么用"：
     · **对话空态加 `.hero-steps` 三步**（问一句 → 边做边看 → 结果落地（导出后在「文件」屏下载）），
       长在 `.samples` 下面、同宽 520；`flex-wrap` 折行，没写媒体查询。文案里⛔ 不出现 trace / 工具 / SQL 这类词。
       🔴 第 2 步**刻意不写「右栏」**：≤1080px 右栏默认收起（整屏浮层），1024×768 实测那句话指的东西
       根本不在屏上 ⇒ 写成「它查了什么、结论从哪来，都留了痕迹，点开就能看」，两种版式都成立。
     · **「可用能力」右栏标题换成人话**：`ToolsView.vue` 新增 `TOOL_CN`（30 个内置工具）+ `cnOf()`，
       `.tv-d-head` 的主标题渲染 `cnOf(cur.name) || cur.name`，工具 id 退到下面一行 `.tv-d-id`（等宽 11px 灰）。
       ⚠️ **没收录的工具（含全部外部工具）回落显示 id**，⛔ 不会变空、不报错 —— 与 CockpitView 的 `CAUSE_LABEL` 同一种取舍。
     · **列表那一列也换成人话**（同批续做）：`rows` 里 `nm` 只算一次，新增 `dn: cnOf(t.name) || nm.rest`，
       格子正文由 `{{ t.nm.rest }}` → `{{ t.dn }}`。⇒ 内置行显示「查业务数据库」，**外部行原样显示
       `mcp__…`**（没有中文名，`dn` 回落 `rest`，前缀那截 `.tv-name-p` 的弱化样式不变）；id 仍在
       `:title="t.name"` 上（悬停看全）+ 右栏标题下面一整行。
       ⚠️ **判据改了，不是删了**：`⑳` 那条从「可视文本 = `pre` + `t.nm.rest`」改成「= `pre` + `t.dn`」，
       并**加严**成「`rows` 里 `nameOf(t)` 恰好一次、`dn` 由 `nm.rest` 派生」（拼接两处的漂移形态是
       「列里中文、右栏 id，两边都像对的」）。配套变异 **T53b**（`dn` 改成就地 `nameOf(t).rest`）实测如期红。
       · 顺带：`matchRow` 也搜 `r.dn`（`|| ''` 兜底给 `new Function` 那批只带 `name`/`description`
         的夹具）—— 格子上写「查知识库」而照屏幕敲搜不到，是最费解的一种"没反应"。
     🔴 无 `.py` 改动 ⇒ 不用重启；`agent.css` 直链，硬刷新即可。
     本批**已在 Playwright 里跑过**（chrome headless，1440×900，明/暗各一张）：
     · 对话空态：三步横排，三张卡等高、文字不溢出；暗色下卡底比屏面亮一档、编号圆点可辨（`/tmp/ui_hero_steps*.png`）。
     · 可用能力：点第一行 → 右栏标题「查业务数据库」+ 内置 / 只读两颗 chip，下面一行 `sql_query`；控制台 0 error（`/tmp/ui_tools_cn*.png`）。
     · 可用能力**列表**：首页整列已是中文（查业务数据库 / 查知识库 / 列知识库目录 …），行高没变、分页 3 页照旧；
       搜索框敲「知识库」出 3 行（`/tmp/ui_tools_search_cn.png`）；翻到第 3 页，外部行原样显示
       `mcp__yfinance_mcp__get_price_history__ge`（`/tmp/ui_tools_p3.png`）。
     `npm test` 29 检查 / 2234 断言全绿（**断言数没变**：`⑳` 一条换一条 ⇒ 四处计数不用动）；
     变异 `--only T53b` 如期红、逐字节还原后复跑全绿；`npm run build` 已重出 `agent-dist`。
     ⚠️ **未验**：外部工具在**右栏**回落成 id 时的观感（列表已确认）；窄屏（<1080）三步折成竖排的实际间距。

508. 🆕 **智能调度侧栏：默认展开 + 分组小标题 + 记住开合（2026-11-26；`frontend-agent/src/App.vue` / `static/css/agent.css` / `checks/reports_struct_check.js` / `agent-dist` 已重出）**：
     用户：「这个智能调度页面的前端能不能好好优化下，我觉得作为客户侧，如果这么去使用，体验很差」。
     本批只动**壳**（侧栏），不动任何一屏的业务布局：
     · 初值 `sidebarCollapsed` 由 `true` → **`false`**（原来 11 屏只有 11 枚图标 + `title` 提示，
       客户第一次进来认不出任何一屏）；窄窗（≤1020px）仍自动收起，手机底部标签栏逻辑未动。
     · 侧栏加**分组小标题**：问答（对话 / 任务 / 可用能力）· 研判（六屏）· 产出（报告 / 文件）·
       平台（外部工具起的超管四项，沿用原来那条 `nav-sep` 分界）。`tabs` 仍是**扁平数组**，
       只是每组首项多一个 `group` 字段 —— 主区 / 离开守卫 / 结构检查都不受影响。
     · 开合**持久化**到 `localStorage['octoever.agent.sidebarCollapsed']`；窄窗触发的自动收起
       带 `remember=false`，不写偏好（否则把窗口拖窄一次就永久收起）。
     🔴 无 `.py` 改动 ⇒ 不用重启；`agent.css` 是 `/css/agent.css` 直链，硬刷新即可。
     本批**已在 Playwright（chrome headless，1440×900）里跑过**：
       登录后进 `/agent` ⇒ 侧栏 188px、`collapsed=false`、分组标题实测 `['问答','研判','产出']`
       （`test` 账号非超管，无「平台」组）；点底部折叠纽 ⇒ `collapsed=true` 且
       `localStorage=1`；刷新后仍收起；切深色（`nl2sql-theme=dark`）后标题与文字可辨。
     ⚠️ **仍未验的**（留给真机）：① 客户视角「11 项是不是还是一屏塞太满」——
       分组标题够不够，属观感；② 超管账号下「平台」组与它上面那条 `nav-sep` 叠在一起的样子；
       ③ ≤720px 手机底部标签栏（本批没碰，回归一眼即可）。
     **同批第二批（术语白话 + 顶部长段压缩）**：
       · 研判总览第三块砖「空结果步 / 拦截步」→「查空的步 / 被拦下的步」，`title` 各解释一句
         （字段名 `empty_steps` / `denied_steps` 不变，台账口径不动）。
       · `TracePanel` 收起态那行「5 条边界：args 从不脱敏 · 严禁外发」正文**一字未改**
         （文档与检查都钉着），只在 `<summary>` 上补了一句白话 `title`。
       · 四屏 `page-intro` 压短：研判图谱 133→60 字（去掉「过闸」「可核实，不承诺可复现」这类
         内部口号）、任务 100→55、技能管理、文件各压到两句。**说明性内容没有丢**，
         仍在那句 12px 的 dim 里；改的是"第一句话说不说得清这屏是什么"。
     本批**已跑过**：`npm test` 29 检查 / 2234 断言全绿；`vite build` 重出；
     Playwright 截图核对过「研判总览」（砖名新文案）与「文件」（一行 intro + 空态）。

     **同批第三批（空态）**：
       · `.empty-fill .eh` 15px 灰 → **17px 主文字色**；`.es` 12px/460 → **13px/520**
         （行宽与下方 `.samples` 示例卡对齐）。字号都在 `test_agent_css_scale.py` 白名单内。
       · `.empty-ico` 套一枚 **64px 浅色圆盘**（`--c-accent-light` 底 + `--c-accent` 字），
         裸线条图形浮在大片空白里像"加载失败"，圆盘给它一个落点。深色下自动变深底浅蓝。
       · `.tasks-view` 补 `display:flex;flex-direction:column`（与 `.files-view` / `.ev-view` 同形）：
         原来空态 `.empty-fill{flex:1}` 在块布局里**完全不生效**，空态一直贴顶、下半屏全空。
         同批给 `.tk-card` 加 `flex:none` 与卡间 `margin-top` —— 块布局下两张任务卡**原本贴边**，
         且列向 flex 若不锁 `flex:none`，任务一多会先压卡高（同 `.fl-row` 2026-11-11 那条教训）。
         ⚠️ 有任务时的卡间距**没在真数据下看过**（当前空间 0 条任务），只验了空态居中。
     本批**已跑过**：`npm test` 29 检查 / 2234 断言全绿；`vite build` 重出；
     Playwright 截图核对：任务（空态已垂直居中）、对话（hero 圆盘）、文件（浅色 + 深色）。

     **同批第四批（研判五屏空态统一）**：
       · 资金链 / 串并案 / 自动研判 / 研判总览（记录区，用 `.empty-fill.mid`）/ 研判驾驶舱
         的五类自绘空态，全部改走**共用空态壳**（圆盘图标 + 17px 结论 + 13px 解释 + 主按钮）。
         原来这五屏各写各的：`fin-empty` 两行左对齐小灰字、`cv-empty` 22px 裸图标、
         `pl-empty` 连图标都没有 —— 同一件事五种长相，客户分不清"没数据"和"坏了"。
       · 删掉随之失效的 `.cv-empty*` / `.fin-empty*` / `.ck-empty-t` 规则（`.fin-mute` 仍在用）。
       · 已核：资金链（截图）、串并案（截图）、研判总览；**未核**：自动研判的空态
         （这个空间已有一条计划，看不到空态）与研判驾驶舱的两档空态。
       两处都只可能在「新空间 / 无样本」时出现，回归时留意即可。

     ⚠️ 同批改了一条结构断言：`reports_struct_check.js` 的 NAV1 从「整行逐字相等」放宽成
       `out.push({ key: 'reports', … icon: Icons.report[^}]*})`（多了 `group` 键）；
       `[^}]*` 不跨 `}`，换成 `Icons.doc` 照样红 —— 改的是**抄数**，不是判据。

507. 🆕 **侧栏底部「收起 / 展开」换了字形（智能调度 + 提取 + 采集三页，2026-11-26；`frontend-agent/src/App.vue` / `static/css/agent.css` / `frontend-extraction/src/App.vue` / `frontend-crawl/src/App.vue` / `static/css/extraction.css` / `checks/page_shell_check.js`）—— ⚠️ 未在真应用里看过**：
     用户：「左下角那个展开折叠的 icon 能不能换个更为精致点的，现在有点突兀」，
     随后：「把其他页面里面的按钮也同步换下吧」。
     🔴 **一处改三页**：提取与采集共用 `static/css/extraction.css`（采集的 `crawl.css` 明写复用
        那个壳），所以样式只改了那一个文件；两页的图标模板各自换形。
     旧形状：35px 通栏横杠 + `border-top`，里面一枚 24px **方框**图标 —— 一条 1px 线横穿整个
     侧栏、再叠一圈同样粗细的方框线，读起来像分节符。新形状：通栏仍整条可点，但视觉上只剩
     一枚 28px 幽灵钮（`|‹` 细字形 18px，与导航图标同档）；分隔线收成左右各内缩 18px 的发丝线；
     收起态整枚镜像成 `›|` 并居中；悬停 / 键盘 `:focus-visible` 同一枚浅蓝底 + 外环。
     🔴 纯外观层，**没改 `.py`** ⇒ 硬刷新即可（`vite build` 产物已重出）。
     判据：
     ① 展开态：底部右侧一枚淡灰 `|‹`，悬停变主色、底出现浅蓝圆角块；点击整个 44px 高的条都行。
     ② 收起态：图标居中、方向变 `›|`；再点回到展开。
     ③ Tab 键能聚焦（焦点环与悬停同形），Enter / 空格都能切换。
     ④ 深色：字形在深色侧栏上可辨，悬停浅底不是近白块。
     ⑤ 智能调度页在 ≤720px 手机布局下仍**没有**这个钮（底部标签栏形态）；
        提取 / 采集两页本来就不做手机布局，钮照旧在（本批未改该行为）。
     ⑥ 三个页面底部那一枚**看起来是同一个控件**（同形状、同悬停、同深色表现）。
     ⚠️ 本批同改了一条结构断言：`page_shell_check.js` 的 Ⓟ34 门槛 `explicitTrans >= 8 → 7`
        （`.sidebar-fold-btn` 不再用那条六属性过渡串，它的悬停底色挪到了子元素上）；
        `transition:all` 仍是零容忍，`.tk-btn` 的变异 P25 原样钉着。

506. 🆕 **字段注释列（表结构左栏 + 表数据预览的「列定义」，2026-11-26；纯前端 `static/js/app.js` / `static/js/stores/query-schema.js` / `static/js/stores/query-store.js` / `static/css/app.css`）—— ⚠️ 浏览器未验**：
     🔴 没改 `.py` ⇒ **不用重启**，**硬刷新**即可。后端是既有的字段标注（P0-4），
        接口 `GET/POST /api/v1/column-annotations`（门 `masking_config`），本批只加了读它的一列。
     🔴 口径先说死：注释列显示的是**自定义标注优先、回落库里 COLUMN_COMMENT**；两样都没有
        画「—」。自定义与库里那条**分色**（否则用户分不出哪句是自己写的）。
     判据：
     ① 左栏「表结构」展开任意表 ⇒ 每行列名右边多一格灰字注释；库里写过注释的列显示那条，
        没写的显示「—」。
     ② 点那一格 ⇒ 弹「字段注释」小窗：标题带 `表.列`，输入框预填当前值（有自定义填自定义，
        否则填库里那条），下面一行写「库里原生注释：…」或「库里没有原生注释」。
     ③ 改一句话保存 ⇒ 小窗关闭、那格**立刻**变深色（= 自定义）且不用整份重拉；刷新后仍在；
        Ctrl+Enter 也能保存。
     ④ 「表数据预览」弹层的「列定义」表现在是**五列**（列名 / 类型 / **注释** / 必填 / 主键），
        点注释那格能打开同一个编辑器，且编辑器**盖在预览层之上**（两个弹层都是 z-index:100，
        本批把它抬到 110 —— 不抬就表现为「点了没反应」）；保存后预览里那格立即变。
     ⑤ 留空保存 ⇒ 清掉自定义，回到库里那条（有则显示，无则「—」）。
     ⑥ 无 `masking_config` 的角色：注释**照样显示**，但鼠标不是文本光标、点了不弹窗。
     ⑦ 保存失败 ⇒ **留在小窗里**并把原因写出来（⛔ 静默关闭 = 看起来存上了）。
     ⑧ 深色/浅色：自定义（深色字）与库里注释（灰字）**可辨**，悬停浅琥珀底 + 虚线下划线可读。
     ⚠️ 已知未做（不是漏）：注释只写 `description`，同一条标注里的**枚举/值域/角色原样回传**
        （接口是整条覆盖语义）；预填草稿里**看不出来**当前那句是自定义还是库里的。

505. 🆕 **研判 A9 · 定时主动研判（自动研判屏，2026-11-22；`utils/investigation_plan_store.py` / `entity_graph/scheduler.py` / `routes_investigation.py` / `entity_graph/runner.py` / `entity_graph/session.py` / `utils/entity_graph_run_store.py` / `models/utilities.py` / `models/base.py` / `alembic/versions/b7d9e1c3a5f2_*.py` / `tenant.py` / `utils/cron.py` / `views/investigation/PlansView.vue` / `App.vue` / `agent.css` / `checks/entitygraph_struct_check.js`）—— ⚠️ 浏览器未验**：
     🔴 本批**改了 `.py`** ⇒ 先重启 :8000（**自己别杀进程**），再**硬刷新**（新 `index.*.js`）；
        另：旧元库启动时由 `ensure_entity_graph_run_trigger_columns` 补两列（迁移同批）。
     🔴 口径先说死：计划存 `Tenant.config["investigation_plans"]`（⛔ 新表）；
        **执行身份 = 计划的创建者**（列级权限 / 行级规则按 TA 裁）；创建者离场 ⇒ 计划被
        停用并在行上写明原因（⛔ 回落系统身份）；**v1 只跑不推送**，**不补跑**错过的时刻。
     判据：
     ① 智能调度模块开启时，左栏出现「自动研判」tab（📅 图标，排在「资金链」之后）；
        模块关闭 ⇒ tab 消失。
     ② 空态：一句「还没有自动研判计划」+ 说明 + 「新建第一条计划」按钮。
     ③ 新建：cron 预设（每天 07:30 / 09:00、工作日 08:30、每周一 08:00、自定义），
        默认「每天 07:30」；保存后卡片上显示「每天 07:30」与「等待首次触发」。
     ④ 表单里把 cron 改成 `0 9 * * 0`（周日写 0）⇒ 保存**当场红条**「触发时间…」，
        面板**不收起**（填的其它内容还在）；改成 `0 9 * * 7` 可保存。
     ⑤ 暂停开关：取消勾选 ⇒ 卡变暗、状态写「已暂停」；重新勾选恢复；刷新后状态保持。
     ⑥ 试跑：点「试跑一次」⇒ 几秒内回「已开始试跑…」，**不等**研判跑完；稍后去
        「研判驾驶舱」看这次运行（`trigger=manual`，`plan_id` 指回本计划）。
        连续点两次 ⇒ 第二次回「上一次还在跑，等它跑完再试」。
     ⑦ 删除要点两次：第一次变「确认删除？」，第二次才删；点别处 / 再点编辑不清除
        武装态以外的状态；删除后列表立即少一条。
     ⑧ 每日上限：设 `max_runs_per_day=1`，今天已有一次本计划运行（含试跑）⇒ 到点不再
        触发（按**台账计数**，⛔ 按 tick 数）；把上限改 2 后可再跑一次。
     ⑨ 创建者被删 / 移出本空间 ⇒ 下次 tick 计划自动停用，行上写「创建者已离开」
        （或对应原因），⛔ 不报 500、不拿系统身份顶替。
     ⑩ **深色 / 浅色**：卡片底与屏面底可辨、四档状态文字可辨（已暂停/等待首次/
        上次成功/上次失败）、错误条红底红字可读；≤900px 表单不横向溢出。
     ⚠️ 本批**不含**：主动推送 / 通知（v1.1 再说）、补跑、数据水位触发
        （需领域包声明时间列 + 成本/RLS 口径，已显式推迟到 v1.1）、告警驱动触发。
        设计见 `docs/entity-graph-roadmap.md` §11.12。
     🆕 **2026-11-23 机器验证（Playwright + 系统 Chrome 157 · headless · 1440×900 · `test` 账号 ·
        真实 `/agent` 页面）**：①③④⑤⑦⑩ 已走通 —— 左栏 tab 存在且紧跟在「资金链」后；
        预设与「自定义」cron 渲染正常；cron 写 `0 9 * * 0` ⇒ 当场红条「触发时间格式不对…」、
        **面板不收起且名称保留**；暂停 ⇒「已暂停」、恢复 ⇒「等待首次触发」；删除两击
        （第一次「确认删除？」、第二次消失）；浅色 / 深色均截图核对，卡底与屏面底可辨。
        🔴 顺带修掉一处：成功提示条原先只改了边框色 ⇒ 深色下仍是**琥珀底**（成功被画成警告）。
        现在 `.pl-note-ok` 走 `--c-success-text` / `--c-success-light`（深色实测可读）。
        **仍未验**：② 空态（本空间已有既有计划）、⑥ 试跑（要真模型，**未点**）、
        ⑧ 每日上限与到点触发（要过分钟 + 真跑）、⑨ 创建者离场停用。
     🆕 **2026-11-23 试跑已点（真模型）**：第一次点「试跑一次」**0.54s 就返回**并被写成
        「…已开始试跑 —— 跑完去「研判驾驶舱」看这次的结果」；半秒后连点第二下 ⇒
        「这条计划上一次还在跑，等它跑完再试」。台账多一行 `trigger=manual` /
        `plan_id=pe2294c6aa2`（44 节点 / `termination=depth`）⇒「试跑算进台账、⛔ 不写
        `last_status`」与设计一致（卡上仍是「等待首次触发」）。
        **仍未验**：② 空态、⑧ 到点触发与每日上限的拦截侧（手工试跑那一行不计入
        `last_fired_key`，这次只看到它落台账）、⑨ 创建者离场停用。

504. 🆕 **研判 A2 · 时间维度（时间窗，2026-11-22；`lib/entity-graph-option.js` / `views/GraphView.vue` / `agent.css` / `checks/entitygraph_struct_check.js`）—— ⚠️ 浏览器未验**：
     ⚠️ 本批**没有改 `.py`**；前端产物已重建 ⇒ **硬刷新**即可（新 `index.*.js`）。
     🔴 口径先说死：时间**只在边上**（`attrs.first_t / last_t`，后端对同一对关系取 min/max）；
     窗口按**区间重叠**粗筛 —— 完全在窗外的变暗，**跨窗的保留**（边上没有逐笔明细，
     ⛔ 不能说"窗口内一定发生过"）；⛔ 没时间的边永不变暗（未知 ≠ 没有）。
     判据：
     ① 跑一次「转账」或「通话」类研判 ⇒ 画布右上（工具条下方）出现「时间窗」按钮。
     ② 点「时间窗」⇒ 起止两个日期框，默认覆盖本图时间范围；出现一行统计
        「窗内 X 条 · 跨窗 Y 条 · 窗外 Z 条（变暗）· 无时间 W 条（始终显示）」，
        并有一句「只是区间重叠，不代表窗口内确有事件。」。
     ③ 把起点调到最晚 ⇒ 大部分边与点变暗，但**一个都不消失**；统计里 X 变小 / Z 变大。
     ④ **跨窗**的边（首次早于窗口、最近晚于窗口）**不变暗**（只变暗两端都在窗外的）。
     ⑤ **无时间**的边（如「持有号码」「同案关系」）始终正常显示，⛔ 不因时间窗变暗。
     ⑥ 一个点的**部分**边在窗内 ⇒ 点正常；**全部**带时间边都在窗外 ⇒ 点才变暗。
     ⑦ 点「清除」⇒ 时间窗关闭、全部恢复；「显示全部」只清步骤高亮，不影响时间窗。
     ⑧ **换一次运行** ⇒ 时间窗自动关闭并清空（⛔ 上一张图的窗口套在新图上）。
     ⑨ 无任何时间边的图（如纯「案件类型」题）开时间窗 ⇒ 写「这批关系不带时间信息
        （边上没有「首次 / 最近」）—— 时间窗不适用。」，⛔ 不报错、不画空图。
     ⑩ 边悬浮提示里 `first_t / last_t` 显示为「首次：YYYY-MM-DD HH:mm；最近：…」。
     ⑪ **深色 / 浅色**：时间条与统计条的底与画布可辨、字可读；原生日期控件的箭头
        在深色下可见（`color-scheme:dark`）；≤900px 不横向溢出、不盖住下方操作条。
     ⚠️ 本批**不含**：时间轴播放 / 框选、按事件逐笔重放、数据库级时间过滤
        （边只有首末时间）、跨运行时间合并。体检结论见 `docs/entity-graph-roadmap.md` §11.10。
     🆕 **2026-11-23 机器验证（仅空态）**：深色下研判图谱空态正常、无 console 错误；**有图时的时间窗判据（①~⑪）未验**（要一次带时间的关系）。
     🆕 **2026-11-23 机器验证（有图，真模型跑完一次）**：开「时间窗」⇒ 统计条
        「已画出的边：窗内 8 条 · 跨窗 0 条 · 窗外 0 条（变暗） · 无时间 20 条（始终显示）」
        +「只是区间重叠，不代表窗口内确有事件」；把窗口压到最早一天 ⇒ 窗内 1 / 窗外 7，
        而**画布点数 14 ⇒ 14 不变**（只变暗 ⛔ 不删点）；另一次跑（边全无时间）⇒
        「这批关系不带时间信息…时间窗不适用」。**换图清旧窗**只做到代码复核
        （`run()` 先 `timeMode=false` 并清起止；DOM 侧判不了 —— 新一次开跑已把图清空，
        时间条随之卸载）。**未验**：深色下时间条观感、≤900px 排布、跨窗非 0 的样本、
        「无时间边始终不变暗」的逐条比对（统计条有数，未逐条核）。

503. 🆕 **研判 A8 · 交互增强（从节点继续 + 当前图内路径，2026-11-22；`views/GraphView.vue` / `lib/chart.js` / `agent.css` / `checks/entitygraph_struct_check.js`）—— ⚠️ 浏览器未验**：
     ⚠️ 本批**没有改 `.py`**；前端产物已重建（`index.*.js` 变更）⇒ **硬刷新**即可。
     🔴 口径先说死：**路径只在这一张结果图上找**（无向 BFS），⛔ 不发新请求、不查数据库；
     找不到 ≠ 数据库里没有这条路。
     判据：
     ① 跑一次研判后点一个**实体点**（不是边）⇒ 画布左下出现「已选：<名字>」+「以它为起点」。
     ② 点「以它为起点」⇒ 种子输入变成该实体的「类型 + 值」，问题框为空时自动填
        「以「<名字>」为中心，展开它直接相关的人和物」，并出现提示
        「已把起点设为…；问题可直接改，再点「开始研判」」。
        🔴 **⛔ 不自动开跑**：不出现 running、不产生新运行记录（点一下图就花钱是不可接受的）。
     ③ 点**虚根**（多组时那根虚线中心）⇒ 不出「已选」、不清已选步骤（它没有 provenance）。
     ④ 点「路径」⇒ 进入路径模式，左下条出现「0 / 2 个端点」；点两个实体 ⇒ 两条端点记下，
        左侧写出「A —转账— B」形式的链，图上的路径点被点亮、其余点变暗。
        🔴 箭头/方向：链上写的是 `—关系—`（无方向），⛔ 不许写成 `→`（BFS 是无向的）。
     ⑤ **不连通**：选两个确实没有关系的点 ⇒ 写
        「这两个点在当前结果图里不连通 —— ⛔ 不代表数据库里没有路径」，⛔ 不画假路径。
     ⑥ 路径模式再点第三个点 ⇒ 端点列表只保留最近两个（⛔ 越点越长）。
     ⑦ **换一次运行**：重新跑 ⇒ 旧路径与「已选实体」一起清空，⛔ 上一张图的路径不许画在新图上。
     ⑧ 路径模式点图**不打开步骤详情**（只选端点）；退出路径模式后点图恢复正常
        （⟶ 详情开到来源步、来源行高亮）。
     ⑨ 「显示全部」也清掉路径高亮；路径清掉后所有点恢复同样亮。
     ⑩ **深色 / 浅色**：左下两条浮条（选点条 / 路径条）的底与画布可辨、字可读；
        ≤900px 时两条不互相盖住、不横向溢出画布。
     ⚠️ 本批**不含**：真正的数据库路径查询（需新后端能力）、有向路径、带权重的最短路、
        跨运行/跨案件路径。图↔表联动是既有能力（点图 → 详情 → 结果行高亮），本批未改。
     🆕 **2026-11-23 机器验证（仅空态）**：深色下研判图谱空态正常、无 console 错误；**有图时的「从节点继续」与路径判据未验**（要一次完成的研判）。
     🆕 **2026-11-23 机器验证（有图，真模型跑完一次）**：点实体 ⇒「已选：王强」+
        「以它为起点 / 路径」；点「以它为起点」⇒ 种子变 `suspect` + `suspect:1`、问题原样保留、
        提示「已把起点设为「王强」…」、**`/entity-graph/query` 零增量**（没自动开跑）⇒
        「只预填」成立。🔴 **同时发现一处真缺陷**：种子值取的是**归一化节点 id**
        （`suspect:1` / `phone:13600010001`），后端再归一一次 ⇒ `suspect:suspect:1`
        （本地 `normalize_seeds` 已复现），起点变成不存在的实体且**零报错**。
        路径：进「路径」后点一个点 ⇒ 计数 **1 / 2** 并出现「清除」；
        **两点成链 / 「不连通」文案未验**（自动化点第二个点时反复落到浮层按钮，端点被清掉）。
        另：首次开屏时「起始实体」类型下拉**是空的**（`legend` 只随 `done` 帧下发）⇒
        第一次用根本选不了种子类型。
     🛠 **同日已修（未提交；⚠️ `.py` 动过 ⇒ 需重启 :8000）**：
        ① `vocab.normalize_id` 先剥**本类型**前缀 ⇒ 归一幂等（`tests/test_agent_entity_graph.py::
        test_种子值已经是节点_id_时归一幂等` · 9 个节点类型往返本地实测）；前端
        `continueFromNode` 同时只喂**原始值**；② 新增 `GET /api/v1/entity-graph/legend`
        （按本空间领域包取 `vocab.legend()`），`GraphView` 开屏 `loadLegend()` 取一次、
        取不到就保持空；③ 「路径」钮挪到右上操作条（有图就能点），选点浮条只留「已选 / 计数 / 清除」。
        变异 M135~M138 逐条 `--only` 如期红。**界面效果已于同日重启后逐条点过，见下条。**
     🆕 **2026-11-23 机器验证（重启后复验 ①~③；真模型共 4 次运行）**：
        ① **开屏就有图例**（一次研判都没跑）：「起始实体」类型下拉 **9 类齐全**
        （suspect/victim/phone/account/card/case/case_type/device/police），
        `GET /api/v1/entity-graph/legend` 返回 **200**。
        ③ 「路径」钮在右上操作条、有图即 **enabled**；**不先点点**直接点它就能进路径模式
        （提示「路径模式：点两个实体，在当前结果图里找最短关系链（⛔ 不查数据库）。」+「0 / 2 个端点」）。
        ② 点实体 ⇒「以它为起点」⇒ 种子变成 `account` + `6215911902680097`（**原始值，无双前缀**），
        提示「已把起点设为「6215911902680097」…」；随后点「开始研判」实测请求体
        `"seeds": [{"type": "account", "id": "6215911902680097"}]` —— 上面缺陷的失效形态
        `suspect:suspect:1` **已不复现**。
        路径两条分支都验到：**连通** ⇒ 「当前图内路径 | 雷平霞 —涉案— 冒充公检法诈骗案」
        （无向、`—` 不是 `→`）；**不连通** ⇒ 「这两个点在当前结果图里不连通 ——
        ⛔ 不代表数据库里没有路径」。四次运行 `page_errors` 全空。
        ⚠️ 仍未点过的细项：④ 的「路径点被点亮 / 其余变暗」（只核了文案与链，未逐点对色）、
        ⑥ 路径模式点第三点只留最近两个、⑦ 换一次运行清旧路径、⑧ 路径模式不打开步骤详情、
        ⑨「显示全部」清高亮、⑩ 深色与 ≤900px 两条浮条。

502. 🆕 **资金链专题屏（研判产品壳批 3，2026-11-22；`views/investigation/FinanceView.vue` / `stores/app.js` / `GraphView.vue` / `App.vue` / `agent.css` / `checks/entitygraph_struct_check.js`）—— ⚠️ 浏览器未验**：
     ⚠️ 本批**没有改 `.py`**（只在 `app.js` 新增 `graphEdges`，`GraphView` 写入/清空它），
     但**前端产物已重建** ⇒ **硬刷新**即可（新 chunk `FinanceView.*.js`）。
     判据：
     ① 左栏出现**「资金链」**（在「研判驾驶舱」下方，`Icons.sync`）⇒ 点开**不是空白页**。
     ② **没跑过**：从没在「研判图谱」跑过（或刷新过页面）⇒ 写「还没有可看的资金关系」+
        「去研判图谱」按钮；点那颗按钮必须真的切过去（tab 键 `graph`）。
     ③ **跑过但没有资金类边**：跑一次只出身份关系的研判（共用设备/同案）⇒ 写
        「这次没有资金类关系」。🔴 与 ② **必须是两句不同的话**（「没查」≠「查了没有」）。
     ④ **有资金边但没有金额**：用一条不产 `amt`/`strength` 的关系跑 ⇒ 写
        「这次有 N 条资金关系，但没有带金额」，🔴 **⛔ 画成 0 元**、⛔ 总额写 `0 元`
        （0 元与「不知道金额」在证据链上相反）。
     ⑤ **金额口径如实**：卡片上写着「同一对来源→去向的累计」/「按来源→去向累计计」/
        「⛔ 不是单笔」—— 因为 `graph.py` 对 `(source,target)` 的 `attrs` 按 `sum` 合并。
        🔴 界面上任何一处 ⛔ 说成「单笔金额」或「一笔」。
     ⑥ **四块砖**：资金类关系总额 / 涉及实体 / 最大一笔关系 / 无金额边；`无金额边` > 0 时
        副标题写「不参与任何求和」，= 0 时写「没有缺失」（两档文案可辨，⛔ 都是 0 条就混）。
     ⑦ **过账账户**：必须**既收又付**（`transfers` 且 in>0 且 out>0）；单边流向 ⛔ 进这张卡；
        净额两档可辨（净流入 / 净流出），金额为 0 时不算过账。没有时写
        「没有既收又付的账户 —— 单边流向不构成过账」。
     ⑧ **两跳链条**：A → B → C，B 必须是过账账户；🔴 A → B → A 是回环，⛔ 不许出现；
        卡底写「min(进,出) 只是过账规模的上限估计，⛔ 不表示同一笔钱」。
     ⑨ **其他带金额的关系**：跑一条带 `frozen`（冻结，也带「元」）的研判 ⇒ 口径卡出现
        「另有 N 条带金额的其他关系（如冻结），未计入上述流向」；🔴 冻结 ⛔ 混进总额。
     ⑩ **换一次运行要换屏**：在「研判图谱」重新跑 ⇒ 回「资金链」看到的是**新的**边；
        🔴 不许残留上一轮的资金链（`run()` 里清 `app.graphEdges`）。清空期间（运行中）
        应回到「还没有可看的资金关系」而不是旧数字。
     ⑪ **会话级**：刷新页面 ⇒ 回到 ② 的空态（结果图不落库）；「去研判图谱」再跑一次即恢复。
     ⑫ **深色 / 浅色**：砖底（`--c-surface`）与屏面底（`--c-bg`）可辨，净流入/净流出两档可辨；
        ≤900px 砖 2 列、三卡单列，不横向溢出。
     ⚠️ 本批**不含**：跨运行汇总、按实体/案件筛选、资金链导出、按时间轴拆笔
        （边上的金额是累计，逐笔要另存明细）。
     🆕 **2026-11-23 机器验证（仅空态）**：深色下「还没有可看的资金关系」+「去研判图谱」正常、无 console 错误；**有数据时的流向 / 过账 / 链条未验**（要一次带金额的研判）。
     🆕 **2026-11-23 机器验证（有数据，真模型跑完一次）**：8 条带金额 / 共 8 条资金关系、
        总额 102.7 万、涉及实体 5、最大一笔 27.3 万；流向表 8 行「A → B / 27.3 万 / 2 笔」；
        过账账户**进 / 出成对**（「进 62.7 万 | 出 23.5 万 | 净流入 39.2 万」）；
        两跳链条「A → B → C：B 既收又付」按 `min(进,出)` 排序。**未验**：
        「无金额边」那条提示（本次 0 条）、深色观感、≤900px 排布。

501. 🆕 **研判驾驶舱（研判产品壳批 2，2026-11-22；`routes_investigation.py` / `utils/entity_graph_run_store.py` / `models/utilities.py` / `models/base.py` / `alembic/versions/a4c8e2f6b9d1_*.py` / `entity_graph/session.py` / `views/investigation/CockpitView.vue` / `App.vue` / `agent.css` / `checks/entitygraph_struct_check.js`）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`.py` 改了：新端点 / 台账补 `pack_version` 列 / 新 store 函数）。
     重启时 `init_meta_db` 的兜底腿会给已有的 `entity_graph_runs` 补列；若想让 alembic
     版本号也对齐，本地再跑一次 `alembic upgrade a4c8e2f6b9d1`（迁移带列存在守卫，幂等）。
     前端产物已重建（新 chunk `CockpitView.*.js`），硬刷新。
     判据：
     ① 左栏出现**「研判驾驶舱」**（在「研判总览」与「研判图谱」之间，`Icons.statistics`；
       批 3 已从 `Icons.activity` 换走以免与「统计」撞图标）⇒
        点开不是空白页；首行写「本空间最近 30 天的研判运营面」。
     ② **窗口切换**：点「7 天 / 90 天」⇒ 请求参数与卡片副标题跟着变；同一窗口连点不重复发。
     ③ **空窗口 ≠ 失败 0 次**：换一个没跑过研判的空间（或窗口内确实无运行）⇒ 写
        「这个窗口内没有运行记录」+「去研判图谱」/「看最近 90 天」两颗按钮，
        🔴 **⛔ 不画一排 0 的砖**；点「去研判图谱」必须真的切过去（tab 键 `graph`）。
     ④ **四块砖**：窗口内运行 / 失败运行（带百分比）/ 有拦截·有空结果 / 耗时 p50·p90，
        🔴 与「研判总览」同源数字应一致（总览按最近 50 次，驾驶舱按窗口；窗口内不足 50 次时应相等）。
     ⑤ **趋势**：每个窗口日一根柱（空白日也有位置但没有柱），深色段 = 该日失败；
        悬浮显示「日期 · N 次（失败 M）」；x 轴只有首/中/末三个日期。
     ⑥ **失败归因**：只列有 `primary_cause` 的运行；成功运行 ⛔ 不许出现「归不了因」；
        没有失败时写「窗口内没有可归因的失败」；步口径那行只是说明，⛔ 与次数相加。
     ⑦ **分位三态**：窗口内全是未计时老行（`elapsed_ms=0`）⇒ p50/p90 写「—」+
        「无耗时样本」，⛔ 不能写 0ms；混有计时行时只有计时行进样本（副标题写「样本 N 次」）。
     ⑧ **台账关闭 ≠ 没跑过**：平台配置关掉 `entity_graph_runs_enabled` ⇒ 顶部出现
        「运行台账已关闭（平台配置）—— 右侧窗口内的数字不会再更新」，历史行照常统计。
     ⑨ **刷新失败不清屏**：把 `/cockpit` 改成 500 再点刷新 ⇒ 红条「读取失败：…」，
        🔴 旧数字仍在（⛔ 清成一片空白或「没有运行记录」）。
     ⑩ **领域包按版本分组**：跑过 1.2.0 与升级后的 1.3.0 ⇒ 两行分开；升级前的存量行
        版本为空 ⇒ 显示 `v—`，⛔ 不能补成当前版本。
     ⑪ **截断如实**：窗口内超过 5000 行 ⇒ 趋势卡底部写「只统计了前 5000 次 —— 数字是部分样本」。
     ⑫ **只读本空间**：换一个空间账号 ⇒ 看不到别的空间的运行（⛔ 无超管全平台视图）。
     ⑬ **深色 / 浅色**：砖底（`--c-surface`）与屏面底（`--c-bg`）可辨，柱的成功段/失败段两色可辨；
        ≤900px 砖变 2 列、四卡变单列，不横向溢出。
     ⚠️ 本批**不含**：跨空间/全平台视图、按数据源或用户筛选、耗时直方图、导出。
     🆕 **2026-11-23 机器验证**：深色下用真实台账渲染（窗口 7 次 / 失败 6 / 归因「预算耗尽 5、表/列映射 1」/ 领域包两行），趋势柱与归因条可辨、无 console 错误；**数值逐条一致性未核对**，浅色未看。

500. 🆕 **串并案专题屏（研判产品壳批 1，2026-11-22；`routes_investigation.py` / `utils/entity_graph_cluster_store.py` / `models/utilities.py` / `models/base.py` / `alembic/versions/e6a1c3d5f7b9_*.py` / `views/investigation/ClustersView.vue` / `App.vue` / `stores/app.js` / `GraphView.vue` / `agent.css` / `checks/entitygraph_struct_check.js`）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`.py` 改了：新端点 / 新 store / 新模型 + `ensure_*` 腿）。重启时
     `init_meta_db` 的兜底腿会建 `entity_graph_cluster_decisions`；若想让 alembic 版本号也对齐，
     本地再跑一次 `alembic upgrade e6a1c3d5f7b9`（迁移带 `_has_table` 幂等守卫，表已在就不重跑）。
     前端产物已重建（`npm run build`，新 chunk `ClustersView.*.js`），硬刷新。
     🔴 **本屏只落决策、不落图**：结果图不落库，所以它读的是**本会话最近一次运行**的簇；
     刷新页面 / 重开会话后若没再跑过，会回到空态，但**处置记录仍在**（按稳定簇 id 重新挂上）。
     判据：
     ① 左栏出现**「串并案」**（在「研判图谱」下方，`Icons.link`）⇒ 点开**不是空白页**。
     ② **没跑过**：从没在「研判图谱」跑过（或刷新过页面）⇒ 写「还没有可看的簇」+
        「去研判图谱」按钮；🔴 点那颗按钮必须真的切过去（tab 键 `graph`）。
     ③ **跑过但没有簇**：跑一次只涉及 1 起案件的研判 ⇒ 写「这次没有跨案共享的实体组」。
        🔴 这两句话**必须不同**（「没查」≠「查了没有」）。
     ④ **有簇**：用演示案件库跑一次跨案研判 ⇒ 出现卡片；每张卡有组名 + `cluster:xxxxxxxx` +
        状态胶囊（待确认）+ N 个实体 / N 起案件 / N 座桥；「成员明细」展开只显示
        「实体 + 所属案件」，并写明「行样本不落库」。桥的胶囊按号码/账户/设备/银行卡分档。
     ⑤ **处置**：点「确认并案」⇒ 胶囊变绿「已确认并案」；「排除」⇒ 红「已排除」；
        已处置的卡出现「转待核」⇒ 点了删掉记录、胶囊回「待确认」。
        🔴 刷新页面 + 重新跑同一次研判 ⇒ 处置**仍在**（簇 id 稳定）；换一个空间账号 ⇒ 一律待确认
        （按租户隔离）。写失败（把后端停掉再点）⇒ 顶部红条「保存失败：…」，⛔ 不静默吞。
     ⑥ **处置读取失败 ≠ 待确认**：把 `GET /clusters/decisions` 改成 500 ⇒ 胶囊写
        「处置读取失败」（琥珀档），⛔ 不能把每张卡画成「待确认」。
     ⑦ **截断**：簇数超单次上限时摘要行写「另有 N 组未显示（超出单次上限）」，⛔ 静默少画。
     ⑧ **模块门**：把「智能调度」模块关掉 ⇒ 入口与端点一起消失/403（挂在 `agent` 模块门下）。
     ⑨ **深色 / 浅色**：卡底（`--c-surface`）与屏面底（`--c-bg`）可辨；四种状态胶囊的
        字色与底色都不同（⛔ 只靠颜色，文案必须同时变）；≤900px 摘要行改竖排，不横向溢出。
     ⚠️ 本批**不含**：跨运行/跨会话的簇汇总（结果图不落库，做不到）、按簇筛选/导出、
       资金链专题（那要边级聚合，另批）。
     🆕 **2026-11-23 机器验证（仅空态）**：深色下「还没有可看的簇」+「去研判图谱」正常、无 console 错误；**有数据时的簇卡与处置按钮未验**（要一次完成的研判）。
     🆕 **2026-11-23 机器验证（有数据）**：一次跑完（66 节点）后出 1 张簇卡
        「共用号码 · 2 起案件 / `cluster:4988590a` / 待确认 / 3 个实体 / 2 起案件 / 1 座桥」；
        点「确认并案」⇒ 卡头变「已确认并案」并多出「转待核」；点「刷新」后**仍是「已确认并案」**
        ⇒ 处置确实落库。另一次 200 节点的大图（撞「结果图节点数已达上限」）也出过簇卡。
        **未验**：多组簇的排序、排除 / 转待核两条反向路径、深色观感。

499. 🆕 **研判总览（平台化三条缝，2026-11-22；`routes_investigation.py` / `routes.py` / `cost/store.py` / `entity_graph/session.py` / `views/investigation/OverviewView.vue` / `App.vue` / `agent.css` / `checks/entitygraph_struct_check.js`）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`.py` 改了：新路由文件 / 新前缀 `/api/v1/investigation` / `MODULE_ROUTES`
     扩了一行 / `session._record_run` 的 `pack_id` 修了字段名），再硬刷新（产物已重建：`npm run build`，
     新 chunk `OverviewView.*.js`）。**不需要 seed、不需要迁移**。
     判据：
     ① 左栏出现**「研判总览」**（在「研判图谱」上方，`Icons.database`）⇒ 点开**不是空白页**；
        首行写「本空间的研判运行概览」，右侧「刷新」按钮可用。
     ② **三态**：刚进来先看到「正在读取…」；读到后进就绪态；把后端停掉（或把 `GET
        /api/v1/investigation/overview` 改成 500）再点「刷新」⇒ 出现红条「读取失败：…」，
        🔴 **旧数字仍在**（刷新失败不清屏，⛔ 不能变成一片空白）。
     ③ **空台账**：换一个从没跑过研判的空间账号 ⇒ 写「还没有运行记录」+
        「去「研判图谱」跑一次，回来这里就有统计了。」+ 一颗「去研判图谱」按钮，
        ⛔ **不画四个 0 的砖**（没数据≠0）。🔴 **点那颗按钮必须真的切到研判图谱页**
        （键是 `graph`；写错键 ⇒ 点了什么都不发生、也不报错）。
     ④ **有台账**：在「研判图谱」跑一次后回来刷新 ⇒ 生效领域包卡片显示包名 + `pack_id` + 版本；
        四块砖出现（本空间运行 / 最近 N 次里失败 / 空结果步/拦截步 / 平均耗时）；
        列表出现一行，状态「完成」。🔴 旧数据里 `pack_id` 为空的（本修复之前写入的）应显示「—」，
        ⛔ 不能把空串画成「生效包是空的」。
     ⑤ **平均耗时三态**：台账里有行但全是 `elapsed_ms=0`（未计时的历史行）⇒ 平均耗时写
        「—」+「无耗时样本」，⛔ **不能写 0 ms**。
     ⑥ **台账关闭 ≠ 没跑过**：平台配置把 `entity_graph_runs_enabled` 关掉 ⇒ 顶部出现
        「运行台账已关闭（平台配置）—— 下面的数字不会更新。」，历史行照常显示。
     ⑦ **状态两档可辨**：一条带 `primary_cause` 的行写「失败」（红），一条 `denied_steps>0`
        的行写「有拦截」（黄），正常行「完成」（绿）；🔴 颜色**和文字**都不同（⛔ 只靠颜色）。
     ⑧ **模块门**：把「智能调度」模块关掉（租户能力）⇒ 这个入口应随之消失/403（它挂在 `agent`
        模块门下，本批刻意不独立成模块）。超管与非超管都看一遍：内容一致（端点不带超管门）。
     ⑨ **深色 / 浅色**：砖底（`--c-surface`）与屏面底（`--c-bg`）可辨，行底又与砖底不同；
        窄屏 ≤900px 砖从 4 列变 2 列，≤1080px 整屏不横向溢出。
     ⚠️ 本批是「壳的第一步」：只读统计，**没有**筛选/导出/钻取；⛔ 别把缺失读成 bug。
     🆕 **2026-11-23 机器验证**：深色下用本空间真实台账渲染（7 次运行 / 6 次失败 / 33 步 / p50 21s），版式与数字位正常、无 console 错误；**数值与台账逐条一致性未核对**，浅色未看。

498. 🆕 **研判图谱 · 运行台账（E8，2026-11-20；`models/utilities.py` / `models/base.py` / `alembic/versions/d4f6a8b0c2e3_add_entity_graph_runs.py` / `utils/entity_graph_run_store.py` / `entity_graph/session.py` / `routes_entity_graph.py` / `config.py` / `settings_registry.py` / `GraphView.vue` / `agent.css`）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`.py` 改了：新模型 / 写入接缝 / 新端点 / 三个配置键），再硬刷新
     （产物已重建：`npm run build`）。元库新表 `entity_graph_runs`：本地由启动时的
     `ensure_entity_graph_runs_table` 兜底建表（迁移 `d4f6a8b0c2e3` 同构）；
     🔴 用户服务器**⛔ 跑 `alembic upgrade head`**，靠 `ensure_*` 腿。**不需要 seed**。
     判据：
     ① 研判页顶栏出现**「运行记录」**按钮；先**不跑**任何研判，点开 ⇒ 写「还没有运行记录」
        （若平台把 `entity_graph_runs_enabled` 关了 ⇒ 写「运行台账已关闭（平台配置）」，⛔ 不是
        「还没有运行记录」）—— 这两句话**必须不同**（关了≠没跑过）。
     ② 跑一次研判（任意问题）⇒ 台账出现**一行**：时间、问题、状态「完成」、步数、耗时；
        点该行 ⇒ 展开逐步骤摘要（`#步号` / 目的 / 状态 / 行数 / 单步耗时），
        🔴 **摘要里没有 SQL 原文**（默认 `entity_graph_run_keep_sql=false`）。
     ③ 再跑一次不同问题 ⇒ 列表变两行，**最新在上**；头部总数 = 本空间总条数（不是本页条数）。
     ④ 造一次失败（例如让模型写一个不存在的表，或直接改 SQL 走空结果）⇒ 该行状态显示
        E4 主因文案（如「表/列映射错」），展开后有「失败 1」/「空结果 1」等计数；
        🔴 「策略拦截」与「失败」**分开展示**（两档不能合并）。
     ⑤ 🔴 **不泄数据**：把某一步的行样本/列名/`brief` 全文复制不到台账里（界面本来就不显示）；
        网络面板看 `GET /runs` 响应，`steps` 里**没有** `rows` / `columns`，默认也**没有** `sql`。
     ⑥ 跨空间隔离：换一个空间账号打开 ⇒ 看不到甲空间的记录；跑一次后只看得到自己空间的。
     ⑦ 保留口径：面板头部写明「保留 30 天」；把 `entity_graph_run_retention_days` 改成 0 ⇒
        头部写「长期保留」。
     ⑧ 写台账失败不打断研判：临时把元库的 `entity_graph_runs` 改名（或断开元库）再跑一次
        ⇒ SSE 仍然正常出图、`done` 正常收尾，后端日志只有一条 warning（⛔ 不是 500）。
     ⑨ 深色 / 浅色都看：行底与卡底**可辨**，状态三档（完成/拦截/失败）颜色**和文字**都不同
        （⛔ 只靠颜色）；窄屏 ≤1080px 不横向溢出。
     ⚠️ 该表**只记统计**：⚠️ 回放/复现一次历史研判不在本批范围内（结果图仍不落库）。

497. 🆕 **研判图谱 · 实体归一（E7，2026-11-20；`entity_graph/resolve.py` / `session.py` / `runner.py` / `routes_entity_graph.py` / `utils/entity_graph_merge_store.py` / `GraphView.vue` / `entity-graph-option.js` / `agent.css`）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`.py` 改了：新增 `resolve.py` 与 `entity_graph_merge_store.py`；
     `runner._done` 增 `merges` 块；`config.py` / `settings_registry.py` 增 `entity_graph_merge_rules`；
     `routes_entity_graph.py` 增 `POST/GET/DELETE /merges`），再硬刷新（产物已重建：`npm run build`）。
     元库新表 `entity_graph_merges`：本地由启动时的 `ensure_entity_graph_merges_table` 兜底建表
     （迁移 `c3e5a7b9d1f2` 同构）；🔴 用户服务器**⛔ 跑 `alembic upgrade head`**，靠 `ensure_*` 腿。
     数据：`python scripts/seed_demo_case_merges.py`（幂等标记 `merges_v1`，本机已跑过；真值
     `scripts/demo_case_merge_truth.json`）。判据：
     ① 问一个能把 `王归一`（940001/940002，跨案件 900100/900101）与 `李同名`（940005/940006）
        同时查进来的问题（或直接拿这两组做种子）⇒ 左栏出现**「实体归一」**卡片，**恰好 2 行**：
        王归一那行理由「证件号相同」、李同名那行「姓名 + 出生日期相同」；⛔ 不出现
        940003/940004（同号码但证件号冲突）与 940009/940010（同姓名但生日不同）的候选行。
     ② 点一行 ⇒ 这两个节点被**高亮**（其余节点**变暗但仍可点**，⛔ 不是消失），两点描边是
        **紫色虚线**；再点一次 ⇒ 全部恢复。悬浮这两个点 ⇒ 提示里有「归一候选：…（与 X 疑似同一人）」。
     ③ 🔴 **不改图**：点「确认」前后，图的节点数、边数、图例计数、`done` 里的计数**一个都不变**
        （候选只是留痕，⛔ 不合并节点、⛔ 不改节点 id）。
     ④ 「确认」⇒ 该行出现「已确认：同一人」，确认按钮消失、出现「撤消」；**刷新页面并重跑同一问题**
        ⇒ 该行仍是**已确认**（判断从 `GET /merges` 读回）；点「驳回」⇒ 覆盖成「已驳回：不是同一人」
        （同一候选只留一行，⛔ 不许两行）；点「撤消」⇒ 回到未判（刷新后判断**消失**，因为撤消=删行）。
     ⑤ 证件号冲突那一对（940003/940004）不进候选，但卡片底部要**如实写**
        「号码相同命中但证件号冲突 1 次」（guards）；⛔ 静默吞掉。
     ⑥ **未判 ≠ 0 候选**：把平台配置 `entity_graph_merge_rules` 清成空串再跑 ⇒ 卡片写
        「本次未判实体归一」+ 原因；⛔ 不许显示「0 对疑似同一人」。
     ⑦ 候选超过 50 对时卡片右上写「另有 N 对未显示（超出单次上限）」；⛔ 静默截断
        （演示库不会触发，构造大图才验）。
     ⑧ 点行内「确认/驳回/撤消」按钮时**不会**同时切换高亮（按钮区 `@click.stop`）。
     ⑨ 写失败要留在原地：断开后端或让端点 500 ⇒ 卡片里出现**红字**错误，行状态**不变**；
        ⛔ 不能"看起来成功了"再下次刷新变回去。
     ⑩ 深色/浅色两套：紫色虚线描边、`.eg-mg-row.on` 选中底、三颗按钮 hover 色（绿/红/橙）都可辨；
        卡片底色与屏面底不同（⛔ 同 token 静默消失）。
     ⑪ 跨空间隔离：换一个空间跑同一问题 ⇒ 另一空间做的判断**不出现**（按 `tenant_id` 过滤）。

496. 🆕 **研判图谱 · 串并案（E6，2026-11-20；`entity_graph/cluster.py` / `runner.py` / `entity-graph-option.js` / `GraphView.vue` / `agent.css`）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（E6a 改了 `.py`：新增 `cluster.py`、`runner._done` 增 `clusters`），
     再硬刷新（产物已重建：`npm run build`）。数据：`python scripts/seed_demo_case_links.py`
     （幂等标记 `links_v1`；本次未对用户库跑过 ⇒ 若未跑，本项**无东西可串**）。
     判据：
     ① 问一个能同时把案件 900100/900101/900102 与其嫌疑人/号码/账户查进来的问题（或直接拿
        共用账户 `6222000000000001` 做种子、深度 1~2 并让模型查这两起案件）⇒ 图例出现
        **「串并案」** 一组，标题形如「共用账户 · 3 起案件」，组内节点（含共用账户与成员）
        描边是**同一种组色**；**非组内节点描边仍是卡底色**、填充色不变（⛔ 实体没有被改成组色）。
     ② 点该组 ⇒ 组外节点**变暗但仍在图上**、仍可点开（⛔ 不是消失）；再点一次 ⇒ 全部恢复。
        悬浮组内任一节点 ⇒ 提示里有「串并案：<组名>（与 N 个实体同组）」。
     ③ 反例：「同一起案件内部」两个人共用一个号码 ⇒ **不出现**组（1 起案件不算串并）。
     ④ 反例：两个账户之间只有转账关系（`transfers`）⇒ **不出现**组
        （行为边不算身份关系；若出现说明 `ATTACH_KINDS` 被改坏了）。
     ⑤ 浅色/深色两套：组色描边在两种主题下都看得出（组色沿用实体令牌色的亮/深两档）。
     ⑥ 组数超过 20 时图例写「另有 N 组未显示」，⛔ 静默吞掉（演示库不会触发，构造大图才验）。

495. 🆕 **研判图谱 · 金融口径标签（E5b，2026-11-20；`finance_pack.py` / `labels.py` / `scripts/seed_demo_finance_rings.py`）—— ⚠️ 浏览器未验**：
     前置：**重启 :8000**（`.py` 改了）+ 已灌数据（`python scripts/seed_demo_finance_rings.py`，
     本机已跑过；换机器要重新跑，库名 `demo_finance`）。
     判据：
     ① 研判请求里 `db_name=demo_finance`、种子取 `account:100000`、深度 1~2：结果图里
        「大额转账」与「资金归集」徽标同时出现在 **100000** 上；下游 100009/100010/100011
        各收 30 万 ⇒ **不出现**「大额转账」（阈值 50 万，对照组）。
     ② 加种子 `account:100012` ⇒ 只出现「夜间高频交易」；`account:100013` ⇒ 只出现「高频转出」；
        三者**不串标**。
     ③ 图例计数与真值一致：大额转账 **3**（100000/100001/100002）、夜间高频 **1**、
        资金归集 **1**、高频转出 **1** —— 基线命中应为 0（演示库没有其他账户越线）。
     ④ 切回公安库（`anti_fraud_case`）⇒ 图例回到公安四条（高频通话/大额资金流入/夜间活跃/
        资金归集），**金融规则不出现**（两包各一份，⛔ 串味）。
     ⑤ 关掉 `entity_graph_labels` ⇒ 图例出现「本次未判标签」说明条，⛔ 不是四颗全 0。

494. 🆕 **研判图谱 · 涉诈/风险标签（E5，2026-11-20；`entity_graph/labels.py` / `domain_pack.py` / `runner.py` / `session.py` / `GraphView` / `entity-graph-option.js` / `agent.css`）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`.py` 改了：新增 `labels.py`，`DomainPack.label_rules`，`runner._done`
     增 `labels` 块与节点 `labels[]`，`config.py` + `settings_registry.py` 增开关），再硬刷新
     （产物已重建）。数据已补：`python scripts/seed_demo_case_rings.py`（幂等，已对本机库跑过）。
     判据：
     ① 拿演示库的一个团伙成员手机号做种子跑研判：命中的**手机节点名下方**出现琥珀徽标
        （「高频通话」这类短名），没命中的节点**没有**徽标 —— ⛔ 不许所有节点都挂；
        悬浮提示里能读到**值 / 阈值 / 单位 / 口径**四段（如 `80 次（阈值 ≥50）`、`口径：…`）。
     ② 图例「风险标签」四颗可勾选：勾一颗 ⇒ **只保留**该标签的节点为原色、其余**变暗但仍可点**
        （⛔ 不是消失、⛔ 不是变成孤立点开关那种过滤）；再勾一颗 ⇒ 并集；全不勾 ⇒ 全部原色。
     ③ 图例每颗标签后面有命中数（如「资金归集 1」），与图上徽标个数一致。
     ④ **未判 ≠ 0 命中**：把 `entity_graph_labels` 关掉（或换一个没有标签规则的领域包）再跑一次
        ⇒ 图例出现「本次未判标签」的说明条、**不出现**四颗全 0 的假计数，节点一个徽标都没有。
     ⑤ 深色/浅色两套可辨：浅色徽标字 `#b45309`、深色 `#fbbf24`，两种主题下都能读清（⛔ 不糊成底色）。
     ⑥ 悬浮里 ⛔ 不出现 SQL 原文（只给口径文字）；关掉标签开关后研判本身照跑（不报错、不中断）。

493. 🆕 **研判图谱 · 失败归因 + 提示词灰度（E4，2026-11-19；`entity_graph/attribution.py` / `prompt.py` / `runner.py` / `session.py` / `GraphView`）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`.py` 改了：新增 `attribution.py`，`runner._done` 增
     `failure_buckets` / `prompt_version` / 逐步 `cause`，`prompt.py` 拆版本），再硬刷新
     （产物已重建）。
     判据：
     ① 跑一次**会失败**的研判（故意问库里没有的表/实体，或把 `entity_graph_prompt_version`
        配成 `v9`）：过程栏失败步的「执行失败/被拒绝」旁出现归因徽标（如「表/列映射错」），
        悬浮显示 `cause_detail`；成功步与「没有数据」步**不出现**徽标。
     ② 点开该步详情：出现「失败归因：<档>」块 + 一句"确定性判定"说明；闸门记录仍在下方。
     ③ 同一次 SSE 的 `done` 帧里：`failure_buckets.primary` 是六档之一或空串（全成功 ⇒
        空串 + `total: 0`），`total` 等于失败步数；`prompt_version` 为 `"v1"`。
     ④ 平台配置把 `entity_graph_prompt_version` 写成 `foo` ⇒ 研判照跑、`done.prompt_version`
        仍是 `"v1"`（配置写错不报错，但**回报生效值**）。
     ⑤ 深色模式：归因徽标在 `denied`（警告色）与 `failed`（危险色）两档都可辨，
        与「已查无」（强调色）**不同色**。

492. 🆕 **研判图谱 · 回放卡也导出证据包（2026-11-19；`entity_graph/evidence.py` + 内嵌卡/ChatView）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`evidence.py` 改了：manifest 升到 v3，增 `steps_complete` /
     `steps_missing_reason`），再硬刷新（产物已重建）。
     背景：用户报「刷新后图谱卡右上角导出钮灰掉」。真因＝回放卡没有 `payload`
     （`agent_turns.graphs` 只落步数），原设计索性不给导。现在改为导**部分证据包**：
     图 / 统计 / 摘要 / 收口原因都在，`steps` 为空但**显式**声明 `steps_missing`。
     判据：
     ① 实时跑出的卡：按钮「导出」，悬浮「导出证据包（zip：摘要 + 图 + 步骤 + manifest）」，
        导出的 manifest `steps_complete: true`、`steps_missing_reason: ""`。
     ② 刷新页面 / 切线程后（回放卡）：按钮**可点**、文案「导出（缺步骤）」，
        悬浮说明「manifest 会如实标记」——⛔ 不再灰掉。
     ③ 回放卡导出的 zip：`manifest.json` 里 `format_version: 3`、`steps_complete: false`、
        `steps_missing_reason` 写明"只落了步数"并带上 `stats.steps_used` 的真实步数；
        `step_count: 0` 与 `stats.steps_used: N` **并存**（⛔ 不能把后者抹成 0）。
     ④ `brief.md` 有摘要（与卡上 / 图谱页同一份文本，⛔ 写"未携带"）；
        `steps.csv` 只有表头、⛔ 不编占位行。
     ⑤ 图谱页（`GraphView`）导出不受影响，仍是完整包。

491. 🆕 **研判图谱 · 对话路由句（2026-11-19；`agent/tools.py::ENTITY_GRAPH.description`）—— ⚠️ 真模型未验**：
     ⚠️ **先重启 :8000**（`tools.py` 改了；工具 schema 变化 ⇒ 全体租户前缀缓存**一次性失效**）。
     背景（实测）：22:00 问「研判下 13600010001 这个号码」那轮 trace 17 步全是
     `sql_query`/`schema_describe`，**`entity_graph` 0 次** —— 工具装配着、schema 也发了、
     运行时目录里也有，只是模型没选它；19:23 同一问题的上一轮调了，落库 15 点 / 15 边。
     上一轮答案里那句「图谱因跳数预算用尽而终止……更深的关系是我用 SQL 查出来的」
     会作为历史喂给下一轮，把模型推向手工 SQL。
     判据：
     ① 重问同一问题 ⇒ 模型**第一动作**是 `entity_graph`（出现工具卡 + 对话里出现关系图），
        之后才用 `sql_query` 补数字。
     ② 普通问数（「这个月立案多少」）仍然走 `sql_query` / `metric_query`，⛔ 不被路由句带偏。
     ③ 模型若传 `depth`，3~5 都能被接受（平台上限 5）；不传仍按平台默认（当前 2，
        建议在「平台配置 › 研判图谱」把 `entity_graph_default_depth` 调到 3）。
     ④ ⚠️ **记账**：路由句是**软约束**。若仍不调，下一步是在运行时目录加同类规则，
        或做一个确定性入口（「本次未画关系图 · 生成关系图」按钮），⛔ 不是继续加长描述。

490. 🆕 **研判图谱 · 证据强度 + 负证据（E3，2026-11-19；`GraphView` / `entity-graph-option.js` / 内嵌卡）—— ⚠️ 浏览器未验**：
     ⚠️ **先重启 :8000**（`entity_graph/{domain_pack,finance_pack,vocab,graph,step,prompt,runner,brief,evidence}.py`
     与 `agent/tools.py` 都改过），再硬刷新（产物已重建）。真实模型会不会写 `intent` 也未验。
     判据：
     ① **同一种关系内**边宽可分辨：同 kind 两条边，`strength.value` 大的那条明显更粗；
        悬浮提示出现「强度：<值> <单位>（<属性名>）」（如「1200 元（amt）」）。
     ② **跨关系不比较是正确行为**：不同 kind 的粗细互不相关（cnt=5 的 `calls` 可能比
        amt=5000 的 `transfers` 粗）—— ⛔ 不要当成 bug 报。
     ③ 图例出现「边宽」口径说明（"同一种关系内 / 不同关系不可比 / 没带强度的边画细线
        ≠ 量小"），且**只在**本次图里出现带 `strength` 的关系时出现。
     ④ 没有强度属性的关系（如 `shares_device`）始终基础粗细，⛔ 不随其它关系的数值变化。
     ⑤ 负证据：某步带 `intent` 且 0 行 ⇒ 过程栏该行出现「已查无」chip；过程栏底部出现
        「已查无 · N 条（查过了、0 行）」汇总，点一行 ⇒ 选中该步、右侧详情打开。
     ⑥ 详情栏出现「已查无」块（意图原文 + "查过了、没有 ≠ 没查"说明）；有意图但**有行**
        的步显示「本步意图」而不是「已查无」。
     ⑦ 负证据用 **accent 色**（蓝/主色），⛔ 不是红/黄 —— 它不是失败、也不是数据缺失；
        深色模式下 chip/汇总/详情块都可读。
     ⑧ 对话内嵌卡 footer 出现「已查无 N 条（查过、0 行）—— 明细在「研判图谱」页」；
        刷新恢复的卡没有载荷 ⇒ 不显示这条（⛔ 不猜）。
     ⑨ 导出包：`steps.csv` 有 `intent` 列且与过程栏一致；`manifest.json` 的
        `format_version == 2`；`brief.md` 出现「已查无（负证据）」节。
     ⑩ ⚠️ 记账项（不是界面判据）：真模型若从不写 `intent` ⇒ ⑤~⑨ 永远空 ——
        那是**提示词效果**问题（规则 9 是软约束），不是界面 bug。

489. 🆕 **研判图谱 · 证据包导出（E2，2026-11-19；`GraphView` 卡头 + 对话内嵌卡头）—— ⚠️ 浏览器未验**：
     后端 `POST /api/v1/entity-graph/export` 已落并有 18 条用例（含 400/审计），这里只列界面判据。
     ⚠️ **先重启 :8000**（`evidence.py` / `serde.py` / `routes_entity_graph.py` 是新改的）。
     判据：
     ① 研判跑完（`state === 'done'`）后卡头出现「导出证据包」；跑到一半**没有**这个按钮。
     ② 点它 ⇒ 浏览器下载一个 `entity-graph-evidence-YYYYmmdd_HHMM.zip`；zip 里四个文件：
        `brief.md` / `graph.json` / `steps.csv` / `manifest.json`；
        `steps.csv` 的行数与右侧过程栏的步数一致（Excel 直接打开中文不乱码）。
     ③ `manifest.json` 的 `stats` 与屏上「N 点 · M 关系」**逐数相同**（导出不重算）。
     ④ 对话里的内嵌卡：**实时**跑出来的卡有「导出」且可点；**刷新页面后**恢复的卡按钮灰掉，
        悬停提示「刷新恢复的卡片没有步骤明细」—— ⛔ 不能灰着还不说原因。
     ⑤ 失败面：把接口临时弄坏（或断网）点导出 ⇒ 按钮旁一行红字「导出失败：…」停在原地，
        ⛔ 不弹 toast、⛔ 不把按钮卡在「打包中…」。
     ⑥ 深色模式下按钮与红字都可读（用的是 `--c-accent` / `--c-danger` 令牌）。
     ⑦ 超管后台审计里能看到一条 `entity_graph.export`（含文件名与字节数）。

488. 🆕 **研判图谱 · 金融领域试点（E1b，2026-11-19）—— ✅ 真库+真 SQL 已验；⚠️ 浏览器与真模型出图未验**：
     代码侧已落：`entity_graph/finance_pack.py`（`pack_id="finance"`，8 实体 / 10 关系）、
     `scripts/seed_demo_finance_db.py`（`demo_finance` 库，12 张表）、
     `tests/eval/finance_cases.py`（8 道金融题，CI 里跑的是假执行器）、
     `semantic/presets.py` 金融包补了 8 条 `fin_*` 表关联（语义包版本 1.0.0 → **1.1.0**）。
     ✅ **本机已验（2026-11-19，非浏览器）**：
     - `seed_demo_finance_db.py` 真跑过：12 张表全部建出并填充，`fin_txn` 6000 行；
       渠道码表 JOIN 能出中文名（柜面 1063 / ATM 1049 / 手机银行 995 …），
       证明 12 张表的 `utf8mb4_unicode_ci` 一致（否则 JOIN 会 1267）。
     - `doctor.check(真库快照, finance_pack)` ⇒ `status=ok`、`missing=[]`、
       `checked={"tables": 12, "columns": 1}`。
     - 假 LLM + **真执行器**跑完整链路（`session.iter_events` + 真库）⇒
       `shares_device` 题出 6 节点 / 5 边，边属性 `cnt` 落位（10/8/7/7/7）。
     ⚠️ **仍未验**：① 真模型在金融包下自己写 SQL 的出图质量（只验了假 LLM）；
     ② 下面这些**浏览器**步骤。浏览器验收：
     ① 空间配置里把研判领域包设为 `finance`（`Tenant.config["entity_graph"]["pack"]`
        或平台配置 `entity_graph_pack`），并**重启 :8000**。
     ② 平台配置 ›「研判图谱 · 数据绑定」卡 ⇒ 包头显示「金融 · 客户资金研判 / 1.0.0 /
        8 类型 / 10 关系」（**研判包**版本是 1.0.0；语义包是 1.1.0，两个版本号不是一回事），
        状态 `ok`。
     ③ 研判请求带 `db_name=demo_finance`，种子给一个 `customer:` 或 `account:` 实体
        （账号从 `fin_account.account_no` 取）⇒ 图里要出现**带边的结果**（转账 /
        消费 / 登录设备至少一种），⛔ 不能只有孤立种子点。
     ④ 同一个空间切回公安包 ⇒ 提示词/图例里 `phone`/`case` 等类型回来，
        `customer`/`merchant` 消失（证明包是按请求切换，不是全局改死）。
     ⑤ 已装过旧版金融语义包的空间点「可更新」⇒ 重装后语义层表关联补齐（8 条），
        不升版本的话这一批永远补不到。
     🔴 **种子 id 传裸值**（`C000001`，不是 `customer:C000001`）：`normalize_seeds`
     会按类型加前缀，重复前缀会变成 `customer:customer:C000001`，边源对不上 ⇒
     每步都被 `unknown_node` 拒掉、图里只剩孤立种子点（本次实测踩到过）。

487. 🆕 **研判图谱 · 数据绑定（体检）卡（2026-11-19；E1a，`user.html` + 新端点 `GET /api/v1/entity-graph/bindings`）—— ⚠️ 浏览器未验**：
     入口：用户中心 › 平台配置 › 「查询与执行」板块（超管），紧跟在上面那条「自定义关系」卡之后。
     ⚠️ **先重启 :8000**（后端 `.py` 有改动；不重启该端点 404，卡会一直显示「未能读取」）。
     判据：
     ① 卡头写「本空间生效的领域包」：包名 + 版本 + `N 类型 / M 关系`（默认公安包 = 9 / 15）。
     ② 三态**文案互不相同**，⛔ 不能都落成同一句：
        `ok` ⇒ 「✅ 绑定齐全」；`partial` ⇒ 「⚠️ 部分表/列未对上」；
        `unknown` ⇒ 「❔ 未能读取表结构（未知 ≠ 缺失）」。
     ③ 缺项列表每行给出**下一步动作**（不是只报「缺」）；若缺的是列且该列被列级权限裁掉，
        动作里要提「列级权限」。
     ④ 🔴 把数据源停掉（或填一个错的连接）再点「重新检测」⇒ 仍是 `unknown` 态、
        ⛔ 不显示成「缺表」、⛔ 不弹 503 红错；卡头包信息仍在。
     ⑤ 换一个租户覆盖的领域包（`Tenant.config["entity_graph"]["pack"]`）⇒ 卡头包名跟着变，
        体检表清单也随之变（⛔ 永远查默认包）。

486. 🆕 **研判图谱 · 自定义关系卡（2026-11-15；P1，`user.html` 平台配置 › 查询与执行）—— ⚠️ 浏览器未验**：
     入口：用户中心 › 平台配置 › 「查询与执行」板块（超管）。判据：
     ① 卡片标题右侧显示 `N/50`；标准 15 种**不出现在列表里**（只列平台追加的 custom）。
     ② 新增一行：key / 中文名 / 起点类型 / 终点类型 / 方向 / 颜色 / 属性（`名=聚合`）
        七列 + 删除键；窄屏（≤1080px）横向滚动而不是把列挤没。
     ③ 保存合法配置 ⇒ 绿条「已保存，下一次研判请求即生效」，列表按服务端归一结果回填
        （大写 key 变小写、空颜色变 `slate`、属性 `cnt=sum` 原样）。
     ④ 🔴 保存 key 与标准关系重名（如 `calls`）⇒ **红条逐字**显示服务端话术（含哪一条、
        哪个字段），⛔ 不吞成「保存失败」；刷新页面后那条坏配置**没有**落库。
     ⑤ 删除一行并保存 ⇒ 该 kind 从词表消失；下一次研判请求的提示词/图例里不再出现。

485. 🆕 **研判图谱界面（2026-11-15；P0-4，`GraphView.vue` + 导航 + `agent.css`）—— ⚠️ 浏览器未验**：
     后端 `POST /api/v1/entity-graph/query`（SSE）已落（P0-1~P0-3），这一条只记**界面**。
     ① 侧栏「研判图谱」在「可用能力」下方；模块关掉后**整项消失**（它挂 `moduleOn`，⛔ 不是超管门）。
     ② 填问题 + 起始实体 ⇒ 右栏逐步出现时间线；每行有七档灯之一（排队/执行中/成功/没有数据/
        失败/被拒绝/已截断）。状态**两两可辨**：成功实心绿、没有数据虚线圈、已截断主色环、
        被拒琥珀、失败红；深色模式下都不出现白底/浅色块。
     ③ 🆕 **三栏工作台**：左=结果图谱（主视图）、中右=执行过程、最右=步骤详情（选中才出现）。
        点一行 ⇒ 最右侧**独立详情栏**（⛔ 不再是从底部盖住时间线的抽屉）：SQL 原文、参数、
        闸门记录（gate/code/message/hints）、前 20 行表格；`×` 只关详情、不清图上高亮。
        🔴 屏上**不出现被裁列名**（只有「被裁 N 列」）、不出现 RLS 注入后的执行 SQL。
        🆕 详情里「**本步产出**」：新增/合并 × 点/边**四档计数** + 节点/边名单（超 24 点/16 边
        写「等 N 个」）；图还没到时显示 `graph_delta` 的 id（⛔ 不显示编造的名字）。
     ④ 左栏结果图：点一条步 ⇒ 该步产出的点/边高亮（其余变淡）；点图上的点 ⇒ 右栏对应
        **来源步骤**描圈高亮（合并过的节点可能同时高亮多步）。种子节点（step 0）反查不高亮任何步。
        🆕 悬浮提示「来源」写**具体行**（`#3（行 13600010001）`）；点节点/边 ⇒ 详情**直接开到来源步**，
        顶部出现「图上点选带来的来源行」，结果表里**那一行高亮**（`#行号` 按行下标、映射列值按单元格相等）。
     ⑤ `custom` 边是虚线 + 图例单列「本次 N 条自定义关系」；标准边数与自定义边数**分开显示**。
        悬挂边（指向没出现的实体）不画，图例下方如实写「N 条边未画出」。
     ⑥ 空图三档标题不同：「查询被安全策略拒绝」/「查询执行失败」/「没有查回任何实体」；
        ⛔ 不能把被拒写成"没有数据"。
     ⑦ 流断而没收到终止帧 ⇒ 底部如实写「连接已断开，没有收到终止帧」，⛔ 把半张图当完成；
        点「停止」后同样收口。
     ⑧ 预算填超上限 ⇒ 顶部出现「预算被夹到上限：跳数/步数」，数字按上限跑。
     ⑨ 窄屏：≤1200px 详情栏改为**右滑浮层**（盖住时间线、不压窄图谱）；≤900px 三栏竖排、
        整屏一滚，详情回到文档流。宽屏三栏宽度：图谱 `flex:1`、过程 320px、详情 400px。
     ⑩ 图例底部「显示未连接实体（N 个）」：默认**不画** 0 度节点（种子除外），勾上才出现；
        没有孤立点时这一行不显示；若全图都是 0 度（例如没给种子）⇒ 回落显示全量，⛔ 不出空图。
     ⑪ 🆕 **大图渐进**：节点 >120 时只画前 120（选中的步/种子优先、再按关系数降序），图例下方
        如实写「图较大：先画 120 / N 个节点，还有 X 个未画」+「画出全部」；点它才画全量并改为
        「已画出全部 N 个节点」；重新查询后复位成渐进态。⛔ 不许静默少画一块。
     ⑫ 🆕 **取证摘要**（需重启 :8000 后 `done` 才带 `brief`）：`done` 到了图谱卡头出现
        「取证摘要」按钮，点它下载 `研判摘要-<request_id>.md`；内容含问题、起始实体、
        终止原因、规模、执行过程（含 SQL 原文与失败原因）、关键实体；模型没给结论时
        写「（模型没有给出结论）」，⛔ 不许程序补一句。未跑完/未收到 `done` 时按钮不出现。
     ⑬ 🆕 **深色 ECharts 配色**：切到深色后，九类节点（含新增「案件类型」）/边与图例色块在卡底
        （`#132238`）上**都看得清**（blue/slate/violet/teal/indigo 不再发暗），节点间仍能靠色相
        区分；切回浅色**逐像素不变**（浅色 palette 与旧值逐字节一致）。⚠️ `dark` 主题只管字/轴，
        series 颜色靠 `TOKEN_COLOR_DARK`。
     ⑭ 🆕 **案件类型/枢纽**（需重启 :8000 后新提示词才生效）：问「近期案发率如何，都是什么类型的
        案件」⇒ 结果图应出现 `case_type`（案件类型）节点，且类型是**枢纽**：类型 ← 案件 ← 受害人；
        ⛔ 不再出现「类型名长在案件节点上」的假案件（图例里类型节点写「案件类型」、案件节点写「案件」）。
        如果模型仍只画两列（类型—受害人），图应至少**如实**呈现（不自造案件），并在 summary 说明。
     ⑮ 🆕 **共同起点「本次研判」**（纯前端，强刷即可）：结果图出现**多于一组**互不相连时，
        左上应多一个**虚线圆角框**「本次研判」，每组只有**一根**虚线连过去（组内关系数最多的点）；
        只有一个连通组时**不出现**。① 悬浮它写「不是实体 / 不是证据」；② 点它**不清空**已选步骤、
        不打开详情；③ 图例底部多一行脚注「虚线根只是把互不相连的几组结果挂在同一个起点上…」；
        ④ 「先画 N / 共 M」与「画出全部」的计数**不含**这个框（少一个数才是对的）。
        ⚠️ 这是画图脚手架，不是模型产出的实体/边；组间仍按 summary 如实说明「没有查到关系」。
     ⑯ 🆕 **图谱观感重做**（纯前端，强刷即可）：节点有卡底色描边 + 轻投影（不再是一圈平涂圆），
        标签带字底光晕且最多 14 字（全文在悬浮/右栏），种子节点带金边；边略加粗、箭头放大；
        **边 ≤12 的小图**把中文关系名横排写在线上（大图仍只在选中某步时亮），⛔ 标签不随边旋转；
        节点标签挤在一起时**自动藏**（`labelLayout.hideOverlap`，点不藏）；画布底有点阵 + 极淡中心晕；
        共同起点「本次研判」改为深灰实心牌 + 内部白字。⚠️ 深浅两套都要看：节点色/字/光晕是否都读得清。
     ⑰ 🆕 **浅色调亮 + 高亮复位**（纯前端，强刷）：① 浅色令牌整体换亮档（rose `#f43f5e` /
        amber `#f59e0b` / blue `#3b82f6` / violet `#8b5cf6` / cyan `#06b6d4` / green `#22c55e` /
        slate `#94a3b8` / teal `#14b8a6` / indigo `#6366f1`），深色那组**不动**；画布底只留点阵，
        去掉彩色中心晕（彩晕压节点下面会显脏）。② 🔴 点执行过程任一步后，图谱标题栏右侧出现
        **「显示全部」**：点它 ⇒ 所有点/边恢复同等亮度、已选步与详情栏一起收起。未点步时不出现；
        详情栏的 × **只关详情、不复位高亮**（两个动作，别合并）。⚠️ 深色模式仍要复核一遍。
     ⑱ 🆕 **圆大小按层递减**（纯前端，强刷）：从种子（`step_id=0`，金边那个）出发按**图上边**做
        BFS，圆大小 = 36 / 28 / 22 / 17（0/1/2/3+ 跳），层内按关系数微调 ≤3.2 但**顶不到上一层**；
        与种子连不上的点画 15（最小）。图例多一行「先后」，悬浮显示「层级：起点（种子）/ 第 N 层 /
        与起点不连通」。⚠️ 要验：① 一眼能看出从哪开始；② 纯条件题（没有种子）仍是按关系数大小，
        图例那行不出现；③ 120 点大图里层级读得出来（力导向可能把同层挤散）。
     ⑲ 🆕 **边关系名不再被 `hideOverlap` 藏掉**（纯前端，强刷）：起因是用户报「拖动节点时
        边关系的描述文字没有跟着移动」。本地实测（无头 Chrome + Playwright 真鼠标拖）**没能复现**
        「字不跟线走」——ECharts 5.6.0 里边标签是挂在 Line 组上的，拖动时随线中点移动，截图为证。
        但查出另一件事：`labelLayout: {hideOverlap:true}` **对边标签同样生效**，而边标签本来就按
        「边 ≤12 / 选中某步 / custom 边」限了量，再叠一层 ⇒ **关系名被静默藏掉**（实测 3 点 2 边只画出
        1 个关系名、9 条边的星形也只画出 1 个）。改成只作用于节点标签
        （`labelLayout: p => p.dataType === 'edge' ? null : {hideOverlap:true}`）。
        ⚠️ 要验：① 3~12 条边的小图关系名**全部**出现；② 120 点大图节点标签仍会自动让位；
        ③ 若拖动时「字仍不动」（真复现），请给出**屏/步骤或录屏**并说明是浅色还是深色、点数多少——
        本地复现不了就只能照现场缩小范围。
     ⚠️ 待真跑：演示库 15 表 + `13600010001` 四来源是否能画出跨案链路；模型实际生成的
        `produces` 是否稳定；ECharts 力导向在大图（>120 点）下的可读性。
484. 🆕 **互斥页两端选择框改自绘菜单（2026-11-15；纯 `app.js`+`app.css`，强刷即可）**：
     起因：用户「两个筛选术语的选择框，需要让里面的术语通过下滑的方式选择，而不是数据列越来越多，
     最多展示十条即可。另外底部不要灰色」。
     ① 两个框从**原生 `<select>`** 换成自绘 `.sem-pick` 触发器 + `<teleport>` 到 body 的 `.sem-menu`
        （与「上级术语」同一套）。原生控件在 macOS 上的**系统灰底（尤其底部渐变）**消失，
        像素与旁边 input 一致（`--surface` 底 + 1px `--border` + 6px 圆角）。
     ② 菜单**最多铺 10 行**（`.sem-menu-10`：`calc(10 * 26px + 8px)`），其余在**菜单内部下滑**；
        ⚠️ `.sem-menu-item` 的行高钉死 `14px`（6+6+14=26），否则不同字体回退会让十行变八行。
     ③ 另一端已选的术语**可见但灰化不可点**（`.is-disabled`），⛔ 不过滤掉 —— 过滤会让人以为术语丢了；
        选中即 `exc.a/exc.b`，与服务端「两端不能相同」同一口径。
     ④ 收起：点外面 / Esc / 页面滚动；下方空间不够时菜单**往上翻**（同上级选择器）。
     ⑤ 按分组排序、显示「分组 · 术语名」两段（`termOptions` 原样复用）。
     ⚠️ 回归：挑一个术语多的空间（`default` 有 61 条）⇒ 菜单不超过 10 行、能滚；两端不能选成同一条；
        深色模式下按钮/菜单都不出现白底灰底。
     🔴 实施时又踩了一次「模板注释里不能有反引号」：写成 `` `<select>` `` ⇒ 前后两个反引号把模板字面量
        撕成 `` `…` < select > `…` ``（**语法合法**，`node --check` 全绿），只有
        `test_portal_templates_compile` 报 `Unexpected EOF in comment` 才抓出来。

483. 🆕 **语义层「改版历史」入口与面板改版（2026-11-15；纯 `app.js`+`app.css`，强刷即可）**：
     起因：用户「点开之后那块区域不够显目，很难发现」。
     ① 编辑术语 / 指标 / 关联 ⇒ 标题行右上角是**普通工具按钮**「🕘 rN」：中性描边 + 白/深底 +
        **蓝色小图标**，版本徽标浅蓝底深蓝字。🔴 **按钮本身⛔ 不上粉色**
        （用户 2026-11-15 第三次反馈「不需要粉红色，要么 icon 蓝色，要么别加颜色」）。
        🔴 **不写「改版历史」四个字**（同日第二次要求：标题行已被挤窄，只留图标 + 版本号，
        含义靠 hover 提示）；⛔ 也不再是 10px 小药丸；**没有任何历史的条目按钮也在**（只是不带 rN 徽标）——
        藏起来就等于没人发现。粉色只属于**面板**（②）。
     ② 点开 ⇒ 面板整块是**浅粉底**（`--hist-bg`）+ 3px 玫红左竖条，标题行更深一档（`--hist-bg-strong`），
        标题旁徽标写「N 版」；标题行右侧灰字「回滚 = 追加一版，历史不删」。
        ⛔ 不许退回原来的细边框白盒子，也⛔ 不许把粉色染到别的组件上（这套色板里暖色只此一处，
        染开就没"跳出来"的效果了）。
     ③ 行：版本徽标（rN 蓝底）、动作、状态、来源/提交人/时间、右侧「回滚到此版本」；
        悬停整行浅底、回滚按钮悬停变主色。
     ④ 空态文案「这条还没有历史：第一次保存 / 导入 / 回滚之后，这里会逐版列出来，可随时回滚」。
     ⑤ 深色模式：按钮、面板、徽标、行悬停都看得清（字压实心粉上走 `--hist-on`，深色下是深字；
        实测对比度：浅色 5.1~6.0、深色 6.3~8.8）；窄屏（≤900px）隐藏标题行右侧那句提示。
     ⑥ 回归：点「改版历史」⛔ 不能顺带展开/收起卡片或表单（`@click.stop` 仍在）；
        点开后面板自动滚进视野（`revealPanel`）。
     ⑦ 🆕 **每行多一行「这一版改了什么」**（2026-11-15，用户「只能看到改版历史，并不知道之前的改动是啥」）：
        上行仍是元信息，下行灰字摘要，如「改动 2 项：定义、SQL 片段」/「新增：名称、别名、定义」
        /「删除整条（仍可回滚恢复）」/「无字段变化（提交内容与当时生效的一致）」/ 待审行前缀「拟」。
        悬停这行 ⇒ `title` 里逐字段「旧 → 新」（最多 5 条，各截 60 字）。
        字段中文与后端 `revisions._FIELD_LABELS` 同一套（后端新补 `parent_id`/`source_kind`/`sql_text`）。
     ⑧ 🆕 **默认只铺最近 3 版**（用户 2026-11-15 定）：超过 3 条时列表底部出现
        「显示更早的 N 版（共 M 版）」，点开显示全部；换条目时自动折回 3 版。
     ⑨ 🆕 **后端只保留最近 8 版**（`revisions.MAX_KEPT=8`，用户同日拍板「更久远的不需要保存」）：
        每次提交 / 审核通过后剪枝，超出窗口的旧行**真删**。🔴 **`pending` 永不剪**（它是那条
        待审改动唯一一份存档）⇒ 条数可能是 8 + 未审数。⚠️ `rN` 是**保留窗口内的名次**
        （`version_of()` 数现存 approved 行），剪枝后会回落到 1..8，**不是累计编辑次数**。
        ⚠️ **这条是 `.py` 改动 ⇒ 要重启 :8000**；判据：`tests/test_semantic_revisions.py::
        test_history_keeps_only_latest_eight_and_never_prunes_pending`（变异 A10/A11 已红）。
     ⑩ 🆕 **来源标签不再把未知来源说成「界面」**：`ai-bulk`→「AI 批量」、`seed`→「预置数据」；
        提交人与来源同名（如 AI 批量）时不重复显示。
     ⑪ 🆕 **关掉编辑卡 ⇒ 改版历史面板一起收起**（用户 2026-11-15 报「不想改了关掉编辑区，
        上方的改版历史还显示」，同日补充「卡片折叠后就立即不再展示改版历史卡片」）：
        面板在列表**上方**、卡片在下面，编辑区都收了还留一块粉色历史像「关不掉」。
        🔴 **折叠有两条路**：卡片上的 ✕（`closeForm()`）和**点同一条目再点一次**（`toggleEdit()`）。
        第一版只修了 `closeForm()`，`toggleEdit()` 手写 `showForm=false; editing=null` 漏了 `rev.open`
        ⇒ 点条目收起卡片时面板仍在（用户第二次报的就是这条）。现在 `toggleEdit()` 收起分支直接调
        `closeForm()`，折叠**只有一条路**。
        🔴 **模板硬闸**：面板 `v-if="rev.open && showForm"` —— 历史只属于当前展开的编辑卡，
        将来任何新增折叠路径漏调 `closeForm()` 也不会把粉色面板留在屏上。
     ⑫ 🆕 **拉取失败不再伪装成「没有历史」**：`loadRevisions` 的 `catch` 原先把 401/500/断网
        静默清成空列表 ⇒ 面板照原样显示「这条还没有历史」（与真没有历史**一字不差**）。
        现在面板里如实写「加载改版历史失败（HTTP 500）——这不代表没有历史，请刷新重试」，
        并且有错误时**不再显示空态**、也不渲染空列表容器（`v-else-if` 改判 `rev.items.length`）。
        ⚠️ 标题行的 `rN`/待审标记仍按「读不到就不显示」处理（辅助信息不拖垮编辑卡）。
        回归：断网/改错 URL 点开历史 ⇒ 必须看到红色错误行，⛔ 不是空态。
     ⚠️ **判据缺口（实测数据）**：`payload` **不一定是全量**（导入 / AI 批量只写它动过的列），
        所以摘要只比 `payload` 里**有**的键；若拿缺键当空串比，AI 批量那几行会被显示成
        「名称、别名、格式、分组…删掉了 7 列」——假警报。回归时挑一条 `source=ai-bulk` 的历史看。
     🔴 **已修 bug（用户 2026-11-15 报「看不到历史记录了」）**：模板写成 `v-for="x in revShown"`，
        而 `revShown` 是 **method**。Vue 模板**不会自动调用方法**，`renderList()` 收到函数对象
        返回 `undefined` ⇒ **0 行，面板一片空白且无任何报错**；空态 `!rev.items.length` 又是 false
        （数据在），所以看起来像「历史丢了」。改成 `revShown()` 即恢复。
        ⚠️ 本条**编译测试与 `node --check` 都拦不住**（语法完全合法）——同组件其它 `v-for` 数据源
        全是 computed，这个是唯一 method。后端已核实没问题：`list_revisions` 对存量术语直接返回 5 版。

482. 🆕 **术语关系：线一条都画不出来的根因修复 + 第二批层级（3 个容器术语 / 23 条父链）
     （2026-11-15；`app.js` + 数据层 ⇒ **必须重启 :8000**，前端强刷）**：
     起因：用户连报「一个线条都没看到，只能看到圆圈的描边和颜色，根本不像关系图」。
     根因：ECharts 5.5.1 在节点同时带 `id` 和 `name` 时，`links` 里用**名字**写 `source/target`
     ⇒ 整条边被**静默丢掉**（不报错、计数照旧）。已改成用**节点 id** 连边（名字只给 tooltip）。
     ① 打开「术语关系」⇒ 线上全屏：**62 个节点 / 59 条线 = 42 条灰色实线箭头（上级）+ 17 条红色虚线（互斥）**，
        顶部计数写的 42 / 17 与画面一致。⚠️ 计数是**当场实测的真实库**，换库/再改数据后必然过期；
        判据是「与顶部计数一致」，⛔ 别把 62/59 当长期断言。本条**取代 #481 ② 的 36/36**。
     ② 悬停任意一条线 ⇒ tooltip 显示「甲方 → 乙方」的**术语名**（⛔ 不许出现 8 位 id 串）。
     ③ 点「案件」⇒ 连着立案、办案民警、行政区划、案件类型、破案率、涉案设备 六个箭头；
        点「列管人员类别」⇒ 连着 9 个人员类术语；点「轨迹数据」⇒ 连着 5 个数据源术语。
     ④ **新层级（第二批，用户 2026-11-15 拍板）**：新增 3 个容器/分类术语
        「轨迹数据」（数据源）· 「研判分析」（分析研判）· 「列管人员类别」（人员管控），
        术语总数 62 → **65**；另加 开户银行 / 风险等级 → 涉案银行卡、破案率 / 涉案设备 → 案件。
        父链 19 → **42 条**，全部一层深、无环、无悬挂父。
     ⑤ 问「同行分析的结论」⇒ 提示词多一行「上级：**研判分析**：…」；问「卡口过车的数据」⇒
        「上级：**轨迹数据**：…」；问「重点人员有多少」⇒「上级：**列管人员类别**：…」。
     ⑥ **没有**把「嫌疑人关系」挂到「案件」下：案件定义里明写「不含嫌疑人、受害人等关联明细」，
        挂上去每次命中都会拖一句自相矛盾的话（见记忆里那条「父的定义不能和子打架」）——
        要不要换个挂点待用户定。

481. 🆕 **术语关系：配色按簇 + 上级层级首次落地 + 新增「案件类型」术语（2026-11-15；
     ⚠️ 计数类断言已被 **#482** 取代（65 术语 / 42 父链 / 62 节点 59 线），其余观感与交互条目仍有效**
     数据层改动 ⇒ **必须重启 :8000**（store 进程级缓存），前端强刷）**：
     ① **配色**：同一分组（数据源 / 案件管理 / 资金流向 …）一个颜色，整体是浅色系；底部有分组图例，
        图例颜色与节点一致。随包术语是**虚线描边**（不单独占颜色）。
     ② **线**：默认视图应是 **36 个节点 / 36 条线 = 19 条灰色实线箭头（上级）+ 17 条红色虚线（互斥）**，
        顶部计数写的 19 / 17 与画面一致。⚠️ 本条的 36/36 是**当场实测**，换库/改数据后必然过期，
        判据是「与顶部计数一致」，⛔ 别当成长期断言；同时它**取代 #480 ⑦ 的 25/17**。
     ③ 灰线看不清 ⇒ 先确认 :8000 已重启（旧进程返回旧图，表现就是「一屏散点、没有线」）。
     ④ **上级注入**：问「立案数有多少」⇒ 提示词里这条术语下面多一行
        「上级：**案件**：…」；问「案件类型的分布」⇒ 案件类型与案件**同时命中**，
        此时**不出现上级行**（父已单列，重复无意义）。
     ⑤ 「案件类型」是新术语（62 条术语里的第 62 条，类别「案件管理」）：列表里能看到，
        SQL 片段是 `case_info.case_type`；问「案件类型分布」应能用它而不是 `case_name`。
     ⑥ 图里点「案件」应同时连着：立案、办案民警、行政区划、案件类型 四个箭头。
     ⑦ 互斥与上级**不会同时出现**：互斥要两端都命中才注入，而两端都命中时父链正好在「父已被命中」处停。

480. 🆕 **术语关系图占满屏幕 + 配色收敛到两色（2026-11-15；纯 `app.js`，强刷即可；⚠️ 本批改的
     数据层要**重启 :8000** 才生效，store 是进程级缓存）**：
     ① **高度**：打开「术语关系」⇒ 画布底边贴着弹窗下内边距（⛔ 不再是 380px 半屏 + 下方大片空白）。
        原因：面板父层是块级容器不是 flex，旧写法 `flex:1` 无效 ⇒ 改 `height:100%`。
     ② 拉窗口大小 / 折叠左导航 / 切分辨率 ⇒ 画布跟着重排（挂了 ResizeObserver；⛔ 不许内容
        停在旧尺寸、右下空白）。弹窗内**只有一条**滚动条（图内部 roam，外层不再滚）。
     ③ **配色**：所有节点同一主色（明 `#4f46e5` / 暗 `#818cf8`）；
        ⛔ 底部不再有六色分组图例；分组只在悬停 tooltip 里出现。
        边只有两种：灰色实线箭头 = 上级、红色虚线 = 互斥。
     ④ 随包术语 = **同色相虚线描边**（不再是橙色实线描边）；图例那行三项与画面逐字一致
        （「虚线描边 = 随包术语」）。
     ⑤ 深色模式：节点、标签、边、图例都看得清；切换主题后重开 tab 颜色跟着变。
     ⑥ 回归（本批不该弄坏 #479 的交互）：点节点/搜索回车仍能聚焦，chip 档位与 ✕ 正常，
        搜不到只出灰字 note。
     ⑦ **数据面**（⚠️ 已被 **#481** 取代，数字以 #481 为准）：`default` 空间当时有
        **61 条术语 / 17 对互斥**（同批手工补 13 对 + 合并重复术语「通话记录」进「涉案通话」）⇒
        默认视图应为 **25 个节点 / 17 条红虚线**，顶部计数 25 / 0 / 17 与画面一致；
        `通话详单`、`话单` 这类旧说法仍能搜到「涉案通话」（别名已继承）。
        ⚠️ 本条 ⑦ 的计数是**当场实测的真实库**，换库/再改数据后必然过期 —— 判据是「与顶部计数一致」，
        ⛔ 别把 25/17 当成长期断言。

479. 🆕 **语义层「图谱」改名「术语关系」+ 默认只画有关系的术语 + 搜索/聚焦（2026-11-15；
     后端 `semantic/graph.py`、`api/routes_semantic.py` + `app.js`/`app.css`，
     🔴 改了 `.py` ⇒ **必须重启 :8000**；前端强刷一次）**：
     起因：用户看到「图谱」以为这是图索引页（搜手机号/身份证 ⇒ 展开受害人、涉诈高亮），
     实际这屏只画术语之间的**上级/互斥** ⇒ 改名并把默认视图收窄，避免再被误读成实体图。
     ① tab 文字为「术语关系 (62)」，悬停提示「术语之间的上级 / 互斥关系；不是案件实体关系图」。
     ② 打开 tab（当前演示库）：默认**只画有边**的术语 —— 8 个节点、4 条红色虚线；
        顶部计数写着 8 条术语 / 0 条上级 / 4 条互斥，与画面一致。
        62 条里那 54 个孤立术语**不出现**（⛔ 不许再铺一屏没线的点）。
     ③ 勾上「显示孤立术语」⇒ 62 个节点全部出现（走 `?include_isolated=1`）。
     ④ 搜索框输入术语名/别名回车（或点图上的节点）⇒ 图收窄到该术语 + 1 跳邻居，
        工具条出现主色 chip（术语名 + 0/1/2/3 档位 + ✕）；切档位邻居跟着变，✕ 回全量。
     ⑤ 聚焦一个**没有任何关系**的术语 ⇒ 只显示它自己（⛔ 不是空画布 / 不是空白）。
     ⑥ 搜一个不存在的词 ⇒ 工具条上一行灰字「没找到包含…的术语」，**图保持原样**
        （⛔ 不能整屏切成错误面板）。
     ⑦ 没有任何关系时（先把 4 条互斥删掉再看）⇒ 空态写「还没有术语关系」+
        「共 N 条术语，都还没有上级或互斥 —— 勾上「显示孤立术语」可看全部」。
     ⑧ 观感（明暗两套都要看）：搜索框聚焦主色描边 + 淡光晕、chip 主色、档位选中主色、
        复选框 accent 主色；控件高度与同一行按钮齐平，窄屏换行不撑破。

478. 🆕 **术语「上级术语」改成两级选择器（先分组、再术语，2026-11-14；纯 `app.js`+`app.css`，强刷即可）**：
     起因：扁平下拉（62 条术语）越往下滚整个表单越往上跑。现在左格选分组（「全部分组」/
     各分组 /「未分组」），右格只列该分组里的术语。
     🔴 **控件不是原生 `<select>`**：原生下拉是系统控件（灰底、底部更深的渐变、系统箭头、
     系统弹层），改 padding/border/`appearance` 都试过，用户仍报「底部是灰的」⇒ 改成
     **自绘按钮 `.sem-pick` + teleport 到 body 的 fixed 菜单 `.sem-menu`**（像素级照抄 input）。
     ① 新增术语、当前左栏分组是「资金」⇒ 左格自动停在「资金」，右格只有该组术语（⛔ 不是全量）；
        点左格换组 ⇒ 右格跟着换，**已选的上级不会被静默清空**（不在新组里的那条会排在最上面）。
     ② 编辑一条已有上级的术语 ⇒ 左格自动跳到**上级所在的分组**（不是本条目自己的分组）。
     ③ 分组里一条候选都没有 ⇒ 左格回落到「全部分组」，⛔ 不许出现只剩「（无 · 顶层）」的空菜单。
     ④ 编辑 A ⇒ 右格里**不应出现 A 自己和它的后代**（后端仍会 409，但菜单里根本不该有）。
     ⑤ 「未分组」是 `category === ''` 的真实分组，与「全部分组」必须能区分开。
     ⑥ 换一条记录（或保存后表单重置）⇒ 分组筛选回到自动档，⛔ 不把上一条选的分组带过来。
     ⑦ 观感：两格同一行、左 38% 右自适应，小屏不换行不撑破。**外观必须和旁边的手写 input
        逐像素一致**（同 30px 高、同 `--surface` 底、同 1px `--border`、同 6px 圆角、同字号）——
        自绘 SVG 箭头、悬停边框变深、聚焦主色 + 淡光晕；深色模式箭头/字/menu 底都看得见。
        选中的那一项左侧打勾变主色。⛔ 不许回到原生下拉（系统灰底无解）。
     ⑧ 菜单交互：再点触发器收起；点页面别处 / 按 Esc / 滚动页面都收起（滚动菜单自身不收）；
        视口下方空间不够时**往上开**（⛔ 不许被视口切掉）；右侧溢出时左移贴边；
        选完分组**自动摊开术语菜单**，不用再点第二次。

477. 🆕 **本体关联提醒（warn-only）+ agent 侧本体增强（平台配置参数，2026-11-14；
     后端 `validator/sql_validator.py`、`api/pipeline.py`、`agent/tools.py`、
     `config.py`、`settings_registry.py`；🔴 **必须重启 :8000**；
     平台配置页刷新即可，⛔ 无前端文件改动）**：
     ① 用**超管**登录 → 「平台配置」→ 板块「智能调度」› 分组「工具与超时」，
        应有一行 **`agent_use_ontology`**（说明文案：「智能调度查数时启用本体增强……默认开」），
        默认**开**、可编辑（hot + 可写，改完**不重启**即生效）。⛔ 用户中心「账户信息」
        里**没有**这个勾选框了（早期草稿的个人偏好方案已撤，改动不落 `users.preferences`）。
     ② 关掉该参数保存后，让 agent 用 `sql_query` 查数：后端日志 `Step 0` 行末应为
        `ontology=off`，且 Step 1 不再出现 `本体优先/补齐`；再打开保存则恢复 `ontology=on`
        —— **同一次进程内**即可验证，无需重启。
     ③ 「恢复默认」后应回到**开**（出厂默认 `True`，不是"跟随上次"）。
     ④ SQL 校验的「关联提醒」当前**只进后端日志与 `validation` 事件载荷**
        （`warnings` 字段），思考过程面板与结果卡**尚未渲染** —— 别把"界面上没看到"
        当成没触发；判据看日志 `Step 6/8 — 关联提醒: ...`，且 `is_valid` 仍为真、
        SQL 照常执行（⛔ 提醒不是拒答）。
     ⑤ 手动问答（非 agent）不受该参数影响：仍由查询设置里的「本体增强」按次勾选，
        关闭时不发提醒、响应与事件载荷**逐字节不变**。
     ⚠️ 该参数是**平台级**（`platform_settings` 持久化），不是按人/按空间；
       超管以外的人看不到这一块。

476. 🆕 **本体增强参与选表（实验，2026-11-14；后端 `schema/retriever.py` +
     `api/pipeline.py`，🔴 **必须重启 :8000**）**：
     承接 #475，本批把语义命中的表真正送进 Step 1「Schema 检索」。
     ① 勾选「本体增强」，问一个能命中指标的问题（指标配了 `default_table`）：
        后端日志 Step 1 若出现 `Retrieve: 本体补齐 +N 表` ⇒ 说明该表没被向量召回，
        已按名字补齐；`stage:"schema"` 的 `tables` 里这张表的 `via` 应为 `ontology`。
     ② 若命中表本来就在召回结果里 ⇒ 日志会有 `Retrieve: 本体优先 N 表（未召回 0 张）`，
        且它们排在 `Retrieve: 最终召回表` 的**更前面**（DDL 顺序随之变，但表集合只增不减）。
        ⛔ 不应出现「打开后反而少了某张表」。
     ③ 🔴 列级权限：用一个列被裁过的角色重复 ①，补齐进来的表**只能看到可见列**
        （隐藏列名不得出现在提示词）；业务表白名单外的表**不得**被补进来。
     ④ 跨库数据源里同名表出现在两个库 ⇒ **不补**（日志无「补齐」，提示词不多表）；
        这是刻意的「无法确定就不猜」，不是缺陷。
     ⑤ 关闭开关重复同一问题：日志无 `本体补齐`，召回表与顺序与此前**完全一致**。
     ⑥ 提示词过长时可留意补齐上限：一次最多补 5 张（防一条多 JOIN 术语拖进整库）。

475. 🆕 **查询设置「本体增强」开关（实验，2026-11-14；后端 4 个 `.py` + `app.js` +
     `query-store.js`，🔴 **必须重启 :8000**；静态资源强刷）**：
     入口：数据问答 › 输入框上方齿轮「查询设置」›「本体增强」复选框（在「回溯」与
     「输出格式」之间）。默认**关**；勾选状态存 localStorage（`nl2sql_ontology`）。
     ① 默认关时：随便问一个能命中指标/术语的问题，后端日志 Step 0 行末是 `ontology=off`，
        提示词与本批之前一致（关联列表标题仍是「已知表关联关系」、列全量关系）。
     ② 勾选后请求体带 `use_ontology: true`；日志 Step 0 行末 `ontology=on`，
        提示词（「思考过程」第 5 组）里的关联列表**只列本次命中表相关的一跳关系**，
        标题是「本次相关的表关联关系」；没命中表时该段**整段不出现**（不是全量）。
     ③ 🔴 缓存隔离：先在关模式下问一遍「把某指标按天汇总」让它写缓存；再勾选问同一问题
        ⇒ 应**重新生成**（cache 阶段不是直接 hit）。反过来关掉再问，也不该吃到开启模式的结果。
        条件允许时看 Chroma 集合名应多出 `_onto` 后缀；关模式集合名不变（旧缓存不失效）。
     ④ 问题没有命中任何术语/指标 ⇒ 开关对提示词**零影响**（无「语义上下文」段），不报错。
     ⑤ 深色模式下复选框与标签可辨（沿用 `.ctrl-toggle`，无新 CSS）。
     ✅ 选表/召回加权已由 **#476** 接上（本批只改提示词与缓存）。

474. 🆕 **语义层「图谱」tab（术语图谱 ③，2026-11-13；后端 `routes_semantic.py` + `app.js`，
     🔴 改了 1 个 `.py` ⇒ **必须重启 :8000**；`app.js` 强刷一次即可）**：
     入口：语义层配置 › 第 5 个 tab「图谱（N）」（在「互斥」与「语料」之间）。
     ⚠️ 2026-09-27 这个 tab 曾因「只有按钮、没有内容块」被整块删掉 —— 本次是**真接线**：
     数据来自 `GET /semantic/graph`，内容块 `v-if="tab==='graph'"`，实例挂在 `_graphChart`。
     ① 空态：没有任何术语时显示虚线空盒 +「还没有可画的术语」（⛔ 不是空白画布）。
     ② 有术语：力导向图出来，节点按分组配色、悬停显示「分组/别名/随包」；图例在画布底部。
     ③ 连一条上级（B 的上级 = A）⇒ A→B 出现**实线箭头**；加一条互斥 ⇒ 出现**红色虚线**。
        画布上方计数与实际线条一致（术语/上级/互斥三个数）。
     ④ 装过行业包 ⇒ 包术语节点有**橙色描边**；手工行没有。
     ⑤ 悬挂数据：手工改库造出「父已删」或「自反互斥」⇒ **图上不画那条线**（节点当顶层），
        但「体检」里仍报 `term_parent_dangling` / `exclusion_*` 的 error —— 这是两套判据，
        不是不一致。
     ⑥ 提示词里不会出现的口径文本（`definition` / `sql_fragment`）**也不应出现在图谱接口**：
        浏览器 DevTools 看 `GET /api/v1/semantic/graph` 的响应，节点只有
        `id/name/aliases/category/pack_id/parent_id` 六个键。
     ⑦ 切走 tab ⇒ 图表实例被 dispose（再切回来重新拉数据，改完术语立刻反映）；切到深色模式后
        图例/标签颜色跟主题走（刷新一次 tab 重画）。
     ⑧ 悬停互斥边应显示「互斥：A × B + 原因」；名字里若含 `<` 之类字符，tooltip **按文字显示**
        （⛔ 不执行 HTML）。

473. 🆕 **语义层「术语层级」（`parent_id` + 环检测 + 父链注入，2026-11-13；后端 + `app.js`，
     🔴 改了 7 个 `.py` ⇒ **必须重启 :8000**；`app.js` 强刷一次即可）**：
     入口：语义层配置 › 术语 tab › 新增/编辑表单最下方「上级术语」下拉。
     ⚠️ 新列 `semantic_terms.parent_id`，迁移 `f5d8a2c4e6b9`；服务器与本地 create_all 模式
     都由 `ensure_semantic_term_parent_column` 那条腿自动补列（重启即生效），**不用手跑 alembic**。
     ① 新增两条术语，把 B 的上级设成 A ⇒ 保存后 B 的卡片上多一行「↑ 上级：A」。
     ② 编辑 A，上级下拉里**不应出现 A 自己和 B**（后代被前端先排除）；若绕过界面用 PUT 挂成环，
        服务端回 **409**「不能把术语挂到它自己或它的下级下面」（⛔ 不是 500）。
     ③ 把 B 的上级改回「（无 · 顶层）」⇒ 保存成功，卡片上那行「↑ 上级」消失（`""` 是有效值）。
     ④ 删除 A ⇒ B **不被删**，但「↑ 上级」那行消失（子自动退回顶层，不是 404/悬挂）。
     ⑤ 装「金融」包后把自己的术语挂到「活期存款」下 ⇒ 卸载金融包：自己的术语**还在**、
        上级变空（⛔ 不连带删，也不留死 id）。
     ⑥ 运行期：问一句只命中子术语（如「黄金会员有多少」）⇒ 语义上下文里子术语那一行下面应出现
        「上级：**父**：父定义」；**没设上级**的术语提问 ⇒ 提示词里连「上级」两个字都没有。
     ⑦ `体检` 若报 `term_parent_dangling` / `term_parent_cycle` 的 **error**，说明库被手工改出
        悬挂/环（正常写入路径两头都拦），父链不会崩进程（解析器带 visited），但该修。
     ⑧ 观感：上级那一行用小号 `--text-dim`，「↑ 上级：」不是链接（纯展示）；深色模式看一眼对比度。

472. 🆕 **语义层「互斥」tab（术语互斥约束 ②，2026-11-12；后端 + `app.js`，🔴 改了 5 个 `.py`
     ⇒ **必须重启 :8000**；`app.js` 是 `?v=` 静态资源，强刷一次即可）**：
     入口：语义层配置 › 第 4 个 tab「互斥（N）」。⚠️ 新表 `semantic_exclusions`，本地元库由
     Alembic 托管 ⇒ 仓库里已有迁移 `e7a1c3d5f9b2`，但**没跑过升级的本地库**要先跑迁移
     （服务器 create_all 模式靠 `ensure_semantic_exclusions_table` 那条腿，不用动）。
     ① 空态：没装包时显示虚线空盒 + 「装行业语义包会带一批出厂互斥」。
     ② 装「公安」包 ⇒ 互斥 tab 变成 **2**，两张卡分别是「流入 × 流出」「嫌疑人 × 受害人」，
        右上角有「随包 v1.1.0」小标；卸载该包后两张卡**一起消失**（连手工加在包术语上的也走）。
     ③ 手工加：两端下拉**不能选同一条**（另一端那一项是灰的）；同一对**顺序反着**再加一次
        ⇒ 页内红字「这两条术语已经互斥」（409），⛔ 不是静默成功。
     ④ 删除是**两击武装**：首击变红「确认删除」，3 秒不点自动解除；删完计数与卡片同步少一。
     ⑤ 观感（深色模式各看一遍）：说明卡用 `--primary-light`，卡底 `--surface`，
        两端名字一主色一警示色 —— 两色**可辨**，且卡片底 ≠ 页面底。
     ⑥ 运行期：问「流入和流出各是多少」⇒ 语义上下文里应出现「⚠️ 互斥约束」块（模型回答
        会分开说两者）；只问「流入是多少」⇒ **不应**出现该块（只在两端都命中时注入）。
        ⛔ 它**不拒答** —— 拒绝回答是 bug。
     ⑦ `体检`（指标 tab）里若出现 `exclusion_dangling` / `exclusion_self` 的 **error**，
        说明库里有悬挂/自反行（正常写入路径挡着，只有手工改库才造得出来）。


471. 🆕 **docx / pptx 里的 Mermaid 图提到 4 倍位图（2026-11-11 用户：「只做 docx /
     pptx 提到 4× 位图」）—— 已改，未用真 Word / PowerPoint 打开看过**：
     根因是**倍率就是 dpi 的分母**：docx 把图按 **6 英寸**宽摆、pptx 按 **11.89 英寸**
     （版心宽）摆，像素不跟着变 ⇒ 2 倍图（实测一张 1200 字体的流程图 = 600×60 px）
     只有 **docx 100 dpi / pptx 50 dpi**。改后实测 **200 / 101 dpi**，文件 6.6KB→13.1KB。
     落点：`mermaid_render.OFFICE_SCALE=4` + `scale_for(fmt)`（**唯一一处**判"谁用 4 倍"，
     ⛔ 别在调用点写字面量）；`render_all(..., scale=)` 透传到 `device_scale_factor`；
     三个调用点（`_file_export` / `_report_generate` / `runner._deliver`）都改成
     `scale=scale_for(fmt)`。pdf / html 走 SVG，倍率只影响 `<img>` 内联尺寸 ⇒ 保持 2。
     png 长图也保持 2（它是**屏上看**的，翻倍只让文件变大）。
     ⚠️ **数据图表（`chart_render`）不用改**：它按 900 CSS px 出 2 倍图 = 1800 px，
       放到 6 英寸上是 **300 dpi**，本来就够。
     装置：`test_office_formats_ask_for_four_times_the_raster`（钉**调用参数**：
     docx/pptx = 4 且 vector=False，pdf/html = 2 且 vector=True）+
     `test_a_higher_scale_really_means_more_pixels`（真 chromium，4 倍宽度必须是 2 倍）；
     `test_doc_export.py`+`test_agent_file_export.py` **70 passed**、
     `test_report_schedule.py`+`test_report_preview.py`+`test_chart_render.py` **56 passed**。
     🔴 **改了 3 个 `.py`**（`utils/mermaid_render.py`、`agent/tools.py`、
        `report/runner.py`）⇒ **必须重启 :8000**。
     ⇒ 真机要看（导出一份带流程图的 docx 与 pptx）：
       ① Word 里放大到 200%、打印预览里图里的字不发虚（旧版这里会糊）；
       ② PowerPoint 放映/编辑时图清晰，且**版式没变**（仍是铺满版心、居中）；
       ③ 文件大小从 6.6KB 涨到 ~13KB 属正常（每张图翻 4 倍像素）。

470. 🆕 **导出的 Mermaid 图：PDF 糊、HTML 报「渲染引擎加载失败」（2026-11-11 用户报
     「pdf 里面 1 张 Mermaid 图已渲染成图片并嵌入文件，但是发现特别模糊；也试过生成
     html，但是显示：未能渲染流程图（渲染引擎加载失败，可能无网络或 CDN 不可达）」）
     —— 已修，未在真浏览器复看导出件**：
     ① **Mermaid 没有专属二进制格式**，它的原生格式是 `.mmd` = 一段纯文本（`graph LR` /
        `flowchart TD` 那种）；"图片"只是渲染产物（SVG / PNG）。本仓导出件里那张是
        **服务端用 headless chromium 现渲**的，不依赖读者的网络。
     ② **PDF 模糊的根因不是倍率小，是栅格进了 PDF**：`_render_one` 出的是 CSS 盒子
        2 倍 PNG，而 `doc_export.PDF_IMG_WIDTH=480`（≈127mm）把它**放大**摆 ⇒ 实际
        ~120 dpi，一放大就糊。改法：`render_all(content, vector=True)` 出 **SVG**，
        `<img src="data:image/svg+xml;…">` 交给 chromium 打印 ⇒ 矢量化。
        实测同一页 `get_images()==0` / `get_drawings()==16`，标签是**可选中真文字**。
        ⚠️ docx / pptx / xlsx 只收位图 ⇒ 那三档仍走 PNG（`vector` 由调用方按格式选）。
     ③ HTML 那句「未能渲染流程图（渲染引擎加载失败…）」**不是本仓产的**：全仓 grep 零命中；
        本仓的 HTML 演示稿（`_write_html_deck`）不含 mermaid JS、不引 CDN，图是 data URI
        内嵌的。那段 HTML 是**模型自己写的页面**（里面引了 CDN `<script>`，离线/被拦就
        报这句）⇒ 要图就用平台的「导出 HTML」，别让模型手写页面。
     ④ 两个必须写死的形状：`_img_mime` 按**魔数**认 SVG（写错 mime ⇒ 浏览器一个像素都
        不画且不报错）；SVG 序列化时把 CSS 盒子尺寸 ×2 写进 `width`/`height`
        （否则 `width="100%"` 当 `<img>` 时退回 300×150，与 PNG 相比突然缩一半）；
        `htmlLabels:false` 必须在 mermaid config **根级**（否则节点字在 `<foreignObject>`
        里，SVG 当 `<img>` 进 PDF 时**整块消失**）。
     装置：`tests/test_doc_export.py` 新增 4 条（mime 魔数 / 演示稿 data URI + PDF `width` /
     矢量渲染无 `foreignObject` / PDF 无位图且标签可选中），
     `test_doc_export.py`+`test_agent_file_export.py` **68 passed**、
     `test_report_schedule.py`+`test_report_preview.py` **49 passed**、
     `test_chart_render.py` **7 passed**。
     ⚠️ 已知小瑕疵：本机 chromium 的 ToUnicode 把 `入` 映射成 `⼊`（U+2F0A 康熙部首），
        向量正确、复制出来是兼容字符 —— 字体子集老毛病，用例已避开该字。
     🔴 **改了 4 个 `.py`**（`utils/mermaid_render.py`、`utils/doc_export.py`、
        `agent/tools.py`、`report/runner.py`）⇒ **必须重启 :8000**。
     ⇒ 真浏览器要看（导出「文件」屏里那份 PDF / HTML 演示稿）：
       ① PDF 放大到 400% 图仍清晰、边线不发虚（旧版这里会糊成一片）；
       ② 演示稿里那张图的**大小与改动前一致**（不是突然缩一半或撑破版心）；
       ③ 图里中文标签能选中复制；深色主题下导出件仍是白底（导出件不跟主题）；
       ④ docx / pptx 仍能出图（那两条还是 PNG，别被这次改动带坏）。

469. 🆕 **「文件」屏预览里的 markdown 排版（2026-11-11 用户问：「markdown 无法正常渲染
     出来是吗，因为我预览了下，样式不是特别好」）—— 已修，未在真浏览器复看**：
     先答问题：**渲染没坏**——`.pv-md` 那份 HTML 是 `lib/md.js`（marked + DOMPurify）出的，
     标题 / 列表 / 表格 / 代码块 / 引用一个不少。坏的是 CSS：正文排版那组规则原先**只挂**
     `.answer .md`（对话屏），预览这一屏一条都没有 ⇒ 退回浏览器默认：h1~h3 是 2em/1.5em
     （比 12px 正文大三倍）、全局 `*{margin:0;padding:0}` 把 `ul` 的行首符号和缩进一起清掉
     （列表变成几行裸字）、表格没有框线和表头底、代码块与引用没有底色、块与块之间零间距。
     修法：`agent.css` 里那组规则改成**选择器列表**，`.answer .md` 与 `.pv-md` 同时在场
     （补了一条 `hr`）—— 两屏共用一份，⛔ 不是给预览再抄一份。
     结构检查新增 Ⓕ89（`filesview_struct_check.js` 144→**145**，四处计数同步 **2040**）；
     变异 **F88**（表格那条摘掉 `.pv-md`）**如期红**、逐字节还原后复跑全绿；
     `test_agent_css_scale.py` **22 passed**；`run_all.js` 28 份 / 2040 全绿；
     纯 CSS ⇒ 无需 build / 无需重启。
     ⇒ 真浏览器要看（1440×900，深浅两主题；文件屏点开一份 `.md`）：
       ① 标题 15px、块间 10px 间距，列表有行首符号、表格有框线与表头底；
       ② 代码块有浅底 + 边框、引用有左侧竖线；
       ③ 深色下表格表头底与代码块底**与卡片底可辨**（⛔ 不是同色静默消失）；
       ④ 对话屏的回答正文**观感不变**（这组规则与它共用，改的是选择器不是值）。

468. 🆕 **「文件」屏左栏行被压扁（2026-11-11 用户报：「所有文件都挤在当前页，每块不断
     压缩高度，没有下滑」）—— 已修，未在真浏览器复看**：
     `src/octoever/static/css/agent.css` 的 `.fl-row` 增加 `flex:none`。
     根因：`.fl-rows` 是**列向 flex**，子项默认 `flex-shrink:1` ⇒ 放不下时浏览器先压行高、
     永不溢出 ⇒ `overflow-y:auto` 没有东西可滚，写死的 `height:60px` 只在"装得下"时成立。
     结构检查新增 Ⓕ88（`filesview_struct_check.js` 143→**144**，四处计数同步 **2039**）；
     变异 **F87**（删掉 `flex:none`）**如期红**、逐字节还原后复跑全绿；
     `test_agent_css_scale.py` **22 passed**；纯 CSS ⇒ 无需 build / 无需重启。
     ⇒ 真浏览器要看（1440×900，深浅两主题，文件数 > 一屏）：
       ① 左栏每块保持 60px 等高、列表内部出现纵向滚动条，页面本身不被顶长；
       ② 滚到底能看到最后一份，右栏预览不跟着动；
       ③ 窄屏（≤1080px）折成一栏后仍按内容排、整页滚，行不被压扁。

467. 🆕 **「知识库管理」页头与大盘/标注队列对齐（2026-11-09；未在真浏览器看过）**：
     `src/octoever/static/docs.html` + `src/octoever/static/js/docs-page.js`。
     · 页头从"56px + 居中标题 + 带描边胶囊『返回工作台』"改成与「监控大盘」「NL2SQL
       标注队列」同一套：`padding:10px 24px`、标题 18px 主色、左侧「返回 + 标题」一组；
     · 返回入口按用户要求改成**左上角纯图标**（内联 18px 左箭头 SVG，`title` /
       `aria-label` = 返回工作台），但保留按钮感：主色描边 + 淡主色圆底 + 主色箭头，
       悬停翻实心主色、箭头反白（用户：「这个返回按钮不是有个边框吗，还有颜色填充啊」）；
     · 页面级 Tab 条与工具栏两条 `linear-gradient(135deg,#f0f4ff,var(--surface))`
       改成 `var(--surface)` —— 那截浅蓝写死色在深色主题下整条发白，而其余主页面的
       页头/工具条都是平底；
     · 右上角主题开关**撤掉**（用户：「知识库里面就不需要了，现在统一在主页里面」）：
       `rootApp` 不再有 `theme` / `toggleTheme`，只保留读主页 `nl2sql-theme` 的跨标签页
       同步监听；页面初色仍由 `<head>` 那句读取。
     机器已验：`tests/test_portal_templates_compile.py` **68 passed**（docs.html 的
     in-DOM 模板与 docs-page.js 模板都真编过）。纯静态改动 ⇒ **无需 build、无需重启**。
     ⇒ 真浏览器要看（1440×900 与 390×844，深浅两主题）：
       ① 左上角圆形返回钮：主色描边 + 淡蓝底常驻、悬停变实心蓝、箭头可点回工作台，且与标题垂直居中；
       ② 标题不再居中，页头高度与 `/dashboard` `/nl2sql-eval` 目测一致；
       ③ Tab 条 / 工具栏在深色下与页头同色、无浅蓝渐变残留；
       ④ 右上角不再有主题按钮；在主页切主题后刷新本页，底色跟着变。

466. 🆕 **「可用能力」页观感批（2026-11-09，纯前端；未在真浏览器看过）**：
     `frontend-agent/src/views/ToolsView.vue` + `src/octoever/static/css/agent.css`。
     · 标题右侧两颗计数（`共 N 项` / `可写 M`），带 `countsOn` 门（读取中/读失败不显示 0）；
     · intro 从 4 行压成 1 句（与 2026-09-30「这一段话是否可以再精简下」同向）；
     · 选中行从"只有浅底"升级成"浅底 + 主色左条"，**可写行被选中时红条优先**
       （`.tv-row.w.on`）—— 红条说的是"会改数据"，⛔ 不能被选中态盖掉；
     · 右栏两句副作用披露从"一行红字"升成**浅红警示条**；
     · 入参从"左边一道竖线"升成**小卡**（底色 `--c-surface` ≠ 右栏 `--c-surface-alt`），
       并渲染 schema 里**真写了**的 `examples` / `enum`（`示例 …` / `可选 …`）——
       内置工具当前都没写，外部工具的 JSON Schema 写了才会出现；
     · 第二遍（同日「再美化」）：两颗计数改 `margin-left:auto` **贴到标题行最右**
       （原来紧挨标题，像两个浮在空中的标签）；右栏名称占满左侧、两枚徽章推到行尾；
       「入参」段标题前加一枚 3×10 主色小竖条；intro 行高 1.7→**1.6**（1.7 是报告屏
       专属档，`test_agent_css_scale.py` 两条闸门当时因此变红，已改回共享壳闭集）。
     ⚠️ **刻意没做**（与本仓既有决定冲突，见下一条）：分段筛选、固定 20 条/页、
     URL 状态、把读写筛选压成三档（未声明那一档必须保留）。
     机器已验：`toolsview_list_detail_check.js` 221→**228**（⑧c 三条 / ⑭b 两条 /
     ⑧ 选中优先级一条 / ④ 产物指纹一条），四处计数同步 **2038**；
     变异 T115（删 `.tv-row.w.on`）/ T116（计数门恒真）/ T117（不读 `examples`）
     **均如期红**、逐字节还原后复跑全绿；T73 锚点随 h2 改动**重锚**并复验红。
     `node checks/run_all.js` 28/28 全绿 · 2038 条；`test_agent_css_scale.py` **22 passed**；
     `npm run build` 通过且产物已重建。
     ⇒ 真浏览器要看（1440×900 与 375×812 各一遍，深浅两主题）：
       ① 标题右侧计数**贴行尾**（不是紧挨标题）、窄屏不换行；读取中/失败态确实不出现「共 0 项」；
       ② 点中**可写行**：左条保持红色（选中感只由浅底承担）；点中只读行：左条变主色；
       ③ 入参卡与前后的底**看得见边界**（深色主题下别和右栏底糊成一片）；
       ④ 警示条的红底红字可读、不刺眼；⑤ 示例/可选值那行在有 `examples` 的工具上出现。

465. 🆕 **手机端适配（智能调度壳 + 对话屏 + 全局大屏）—— 真机零验证**：
     用户 2026-11-08：「大屏和智能调度还没有适配手机端」。
     · 智能调度壳：≤720px 侧栏改为**底部标签栏**（label 由 `App.vue` 的 `isPhone` 放行；
       `width:100%!important` 压住 `setCollapsed()` 的内联宽），激活竖条翻成**上边横线**，
       隐藏品牌/折叠键/拖拽条，底部吃 `safe-area-inset-bottom`；`#app` 用 `100dvh`。
     · 对话屏：≤720px 时 Trace 右栏变成**全宽浮层**（`width:100%!important`），
       收起按钮钉回右上角，拖拽把手隐藏；`.chat-col` 放开 300px 下限、消息/输入区收窄内边距。
     · 全局大屏：新增 `@media (max-width:560px)`（写在 1180/760 之后）：页头改纵向、
       动作排折行、触摸目标 ≥32px、KPI 2 列、`.wall`/`.panels` 单列且行高交给内容、
       卡片 min-height 240/320。
     机器已验：结构检查新增 Ⓟ38~Ⓟ41（`page_shell_check.js`），四处计数同步（2031）；
     变异 P29（拿掉 `!important`）/ P30（删 `isPhone` 放行）**均如期红**、逐字节还原后复跑全绿；
     `test_agent_css_scale.py` + `test_portal_templates_compile.py` **90 passed**；`npm run build` 通过。
     ⇒ 真机要看（375×812 与 390×844 各一遍）：
       ① 底部标签栏：7 个标签都有**文字**、可横滑、当前项上边有 2px 高亮线，
          手势条不压住最后一行；
       ② 对话屏：消息区/输入框不横向溢出；输入框在键盘弹起时仍可见；
       ③ 点右侧按钮展开 Trace ⇒ 占满整屏、可上下滚、右上角能收起；
       ④ 大屏（`/bigscreen`）：无横向滚动；页头纵向排开、KPI 两列、两块图各占满宽；
       ⑤ 深色主题下以上各处颜色仍可辨（agent.css 全走 token；大屏本就是深色固定值）。
     ⚠️ 其余六屏（任务/文件/报告/评估/工具/外部工具）只依赖既有的 **1080px 堆叠**，
     本轮**未**为 ≤720px 单独重排 —— 真机上若表格仍挤，另开一批。

464. 🆕 **执行时序堆叠条改成「连续」观感（2026-11-08 用户报「看上去断断续续」）**：
     `TracePanel.vue::makeTl` + `agent.css .tp-tl-seg`。病根 = 每个段各给一个圆角，
     相邻两段在接缝处上下各留一个底色缺口 ⇒ 整条读成虚线。改法：段改无圆角矩形
     （圆角只由轨道 `overflow:hidden` 裁两端），且相邻段起点/终点改由**同一对边界值**
     算出（`l` / `rt - l`，末尾再叠 0.05% 盖亚像素缝）。
     机器已验：`trace_struct_check.js` 新增 ④⑤⑥ 三条，计数四处同步（2027）；
     变异 U16（段加回圆角）/ U17（段宽改回各自除法）**均如期红**、逐字节还原后复跑全绿。
     ⇒ 真浏览器要看：① 条内模型段→工具段→模型段颜色切换**没有**上下缺口的虚线段；
     ② 条两端仍是圆头（由轨道裁出）；③ 深色主题下三种段色仍可分辨（模型段是浅一档的同色）。

463. 🆕 **对话推送 `send_notification`（2026-11-08，P1 + P3 落地；后端零界面）—— 界面零验证**：
     `agent/registry.py` + `agent/loop.py` + `agent/tools.py` + `config.py` +
     `utils/agent_config_store.py`（设计稿 `docs/agent-notify-tool-design.md` §十三）。
     机器已验：`tests/test_agent_notify.py` **23 passed**；变异 `NT1~NT6` **6/6 如期红**、
     被改文件逐字节还原；7 份相关判据 **234 passed**。
     🔴 **改了 `.py` ⇒ 重启 :8000**（`registry.py` / `loop.py` / `tools.py` / `auth/user_store.py`）；
     `settings_registry.py` 是配置注册表，改完随重启一起生效（配置键本身 hot，之后改值不用重启）。
     ⇒ 要看：
       ① 对话里说「把结果发给我」⇒ 不弹审批卡，直接发；站内铃铛出现一条
          `{{我}} 发来的消息：…`（`dedupe_key=push:<call_id>:<name>`）；
       ② 说「发给 bob」⇒ **先弹审批卡**（发给别人）；批准后 bob 收到；拒绝则一条不发；
       ③ 该用户**没填邮箱** ⇒ 逐人结果必须写「站内通知」而**不是**「邮件」，
          且句尾带「该用户没填邮箱，邮件没发」（⛔ 模型若说"已发邮件"就是文案漏了）；
       ④ 带附件（先 `file_export` 拿 `attachment_id`）⇒ 只有邮件腿带附件；
          对方没邮箱时结果里出现「附件只能走邮件」；
       ⑤ 超过今日名额 ⇒ 整次不发、逐字写「一条都没有发」；名额翻倍后应能再发；
       ⑥ 收件人写**本平台注册邮箱**（该账号在本空间）⇒ 按邮箱反查到账号并发送；
          写一个**没注册过**的地址 ⇒ 整次拒绝并说明「查无此邮箱」；
          写**别的空间**成员的注册邮箱 ⇒ 拒绝并说明「不属于本空间」；
          同时写用户名和邮箱 ⇒ 只发一遍。
       ⑦ **审批卡「将发给」那一行**（`TaskCard.vue::notifyTarget`）：发给别人时暂停，
          卡片里必须出现「将发给：bob」；写邮箱则显示**原样邮箱串**（反查在服务端，
          前端不猜）；`@self` 或不填 ⇒ 「你自己」；`attachment_id` 非空 ⇒ 尾巴带「（含附件）」；
          ⛔ 别的工具（如 `file_export`）的卡片上**不能**出现这一行。
       ⑧ 设置页（`/admin/settings` 的 agent 组「工具与超时」）：「每日推送配额」
          **可编辑**并保存生效；「推送外层超时」**只读**（没有输入框/保存不了）。
     ⚠️ 前提：`cq` 账号在库里**没有邮箱** ⇒ ③ 是当前默认形态；`default` 空间只有 email
     渠道是启用的，企微/飞书那几条 `enabled=false`（工具做完也发不出去）。

462. 🔴 **预览一份 `.html` 时写着「先点一下稿子，再用方向键 / PageDown 翻页」，实际按了没反应**
     （2026-11-08 用户报障；`doc_export._write_html_deck` + `FilesView.vue` + `static/fileshare.html`）。
     根因：`.html` 有**两条**路 —— 我们排的演示稿（带翻页脚本），与**模型把一整份 HTML 文档
     写进正文**时走的那条"逐字节原样保存"（没有翻页脚本）。两个预览面此前只看后缀、
     对**所有** `.html` 都写那句提示 ⇒ 第 ② 类文件上是一句做不到的承诺，且零报错。
     修法：演示稿 head 里加 `<meta name="octoever-deck" content="1">`；两个预览面各加
     `isDeckHtml()`（以标记为准，标记之前生成的旧稿子退回认 `class="deck"` + `class="slide"`），
     非演示稿改说「网页文件：按原样显示（这份文件没有自带翻页脚本，直接滚动看）」。
     · 机器已验：`test_html_deck_carries_the_marker_the_previews_key_on` +
       `test_html_原样保存的整份文档不盖演示稿标记`；结构判据 Ⓕ80b，变异 `F80b`/`F80c`
       **2/2 如期红**；`run_all` 28 份 / **2017** 条全绿。
     · 真浏览器核对过一半（Playwright + 真实 CSP 头 + `srcdoc`/`sandbox="allow-scripts"`）：
       **生成出来的演示稿**点一下之后 ArrowDown / PageDown 都能翻（scrollY 0→526→1032）
       ⇒ 机制本身没坏，坏的是"对所有 `.html` 都承诺"。
     🔴 **改了 `.py` ⇒ 重启 :8000**；`fileshare.html` 是静态页，⌘⇧R 即可。
     ⇒ 要看：
       ① 打开一份**真演示稿**（报告导出的 .html）⇒ 提示仍是「网页演示稿…翻页」，
          点一下稿子后 ←/→/PageDown 都能翻；
       ② 打开一份**模型写的整份 HTML**（例如那份「杭州市涉诈案件…html」）⇒ 提示变成
          「网页文件：按原样显示…」，⛔ 不再承诺翻页；
       ③ 匿名分享页（`/fs/{sid}`）两档文案同源，且演示稿仍能翻；
       ④ 旧文件（标记之前生成的那批演示稿）⇒ 仍判为演示稿（`deck`+`slide` 那条）。

461. 🔴 **点「分享」500：`(1146) Table 'octoever_meta.file_shares' doesn't exist`**
     （2026-11-08 用户报障；`models/utilities.py` + `models/base.py`）。
     根因：服务器元库有 `alembic_version` ⇒ `init_meta_db()` 跳过 `create_all`；
     `file_shares` 是 2026-11-07 的新表，**迁移有、运行期兜底腿没有** ⇒ 表永远建不出来。
     修法：新增 `ensure_file_shares_table()` 并在 `init_meta_db()` 里**接线**（与 `api_keys` 同模式）。
     · 机器已验：`test_file_shares_table_created_and_idempotent` +
       `test_init_meta_db_calls_the_file_shares_leg`；变异 `FS-1`（摘掉接线）/`FS-2`
       （建表腿直接 `return False`）**2/2 如期红**。
     🔴 **改了 `.py` ⇒ 重启 :8000**（这次是主服务；⛔ 不是沙箱）。
     ⇒ 要看（`git pull` + 重启之后）：
       ① 首次部署那一次，启动日志里出现「🔗 file_shares 表已创建」；
          第二次重启**没有**这句（no-op 正确）；
       ② 「文件」屏分享 → 1 天 / 7 天 / 30 天 / 永久 ⇒ 拿到链接，⛔ 不再是 500；
       ③ 未登录打开链接 ⇒ 能下载/预览；撤销后 404；
       ④ 再分享一次仍正常（幂等腿不该有副作用）。

460. 🔴 **`run_python` 在服务器上每次都 500：「沙箱内部错误: [Errno 1] Operation not
     permitted: '/work/out'」**（2026-11-08 用户报障；`agent/sandbox_server.py`）。
     根因：容器 `cap_drop: ALL`，只留 SETUID/SETGID/CHOWN/DAC_OVERRIDE（**没有 CAP_FOWNER**）；
     `_execute` 先把 `/work/out` `_chown` 给 10001、**再** `chmod(0o777)` —— root 此时已非属主，
     没有 CAP_FOWNER 就是 EPERM。这一步在**执行体启动之前**，所以 `print("123")` 一行都跑不到，
     而且每次一模一样（⛔ 不是偶发、不是配额）。
     修法：**chmod 一律排在 chown 之前**（`data` / `out` 合成一个循环）。
     · 机器已验：`test_work_subdirs_chmod_before_chown` 通过；变异 `SB-6`（换回 chown→chmod）
       **如期红**；`test_agent_sandbox.py` 全量 18 passed / 1 skipped。
     🔴 **改了 `.py` ⇒ 服务器上要 `docker compose restart sandbox`**（⛔ 不是重启 :8000：
       这个文件是只读挂进沙箱容器的）。
     ⇒ 要看：
       ① 跑 `print("123")` ⇒ 输出 `123`，⛔ 不再出现「沙箱内部错误」；
       ② **连跑两次**都成功（旧代码在**同一次**里就炸：chown 之后紧接着 chmod；
          两轮是用来确认 `/work` 里没留下会再次触发的状态）；
       ③ `docker compose logs --tail=100 sandbox` 里不再有 `[sandbox] 执行失败` 的 traceback；
       ④ 写 `/work/out/x.csv` 再读回 ⇒ 文件能在回执的 `files` 里带回（属主/权限没被改坏）。

459. 🆕 **「产品文档」抽屉新增第四个 tab「技术架构」**（2026-11-08，纯静态；用户点名）：
     新增 `static/help/architecture.md`，`static/js/app.js` 的 `TABS` 与 `docs` **各加一条**
     （只加 `TABS` 不补 `docs` ⇒ 标签在、点开永远空白且零报错）。
     🔴 **零 .py 改动 ⇒ 不需要重启 :8000**；`app.js` 的 `?v=` 按 mtime 变，⌘⇧R 即可。
     · 样式一行没加：卡片/目录/暗色全复用既有 `.help-*` 与 `.md-body`。
     · 代码块按抽屉正文宽（12.5px Menlo，≈72 显示列）手工折过 —— 见 ⑤。
     ⇒ 要看：
       ① 右下角「产品文档」FAB → 抽屉顶部**四个** tab（产品逻辑 / 使用手册 / 接口文档 / 技术架构），
          四等分、当前项下划线不越界；窄屏（≤720px）四个标签都完整、不折行；
       ② 点「技术架构」⇒ 从「一、总体形态」起头，左栏目录**整份换掉**（⛔ 不残留上一份的条目）；
       ③ 切走再切回 ⇒ 不重新闪 loading（已 loaded）；改坏文件名再进来 ⇒ 只坏这一栏，有「重试」；
       ④ 暗色主题下表格边框、代码块底色正常（应全部来自 `.md-body` 既有暗色覆盖）；
       ⑤ 代码块里的树（`├ └ ─►`）在 840px 抽屉内**不出横向滚动条**；窄屏允许出。

458. 🆕 **空间级两个开通开关搬进 `/user?tab=spaces` + 删除孤儿页 `spaces.html`**（2026-11-08）：
     `user.html` 空间列表新增「代码执行」「并行子智能体」两列（编辑态勾选框、只读态
     「已开通/未开通」徽章）；`spaces.html` **已删除**，`/spaces` 改成 **307** 跳
     `/user?tab=spaces`（同 `/alerts` `/cost` 口径）。🔴 **改了 `main.py` ⇒ 需要重启 :8000**。
     · 机器已验：`tests/test_write_conflict_cas.py` **17 passed**（+1 条接线判据）、
       变异 `W1/W2` **2/2 红**；`test_portal_templates_compile` + `test_portal_toast_css`
       共 **74 passed**；`main-ui-smoke` vitest **51 passed**。
     ⇒ 要看（先重启 :8000；纯静态文件则 ⌘⇧R）：
       ① 超管进 `/user` → 「空间管理」tab ⇒ 空间列表里有这两列，且在「用户数」右边；
          非超管看不见整张空间列表（原有行为，别当回归）；
       ② 点某空间「编辑」⇒ 两个勾选框可勾、取消编辑后回到徽章；
       ③ 勾「代码执行」保存 ⇒ 徽章变「已开通」，**刷新后仍是已开通**（落库了）；
       ④ 已开通的空间只改名字再保存 ⇒ 开关**不被顺手关掉**（`None` = 不动它）；
       ⑤ 浏览器直接开旧地址 `/spaces` ⇒ 落到 `/user?tab=spaces`（地址栏变了），⛔ 不是 404；
       ⑥ 深色主题下徽章两态都看得清（底色没有和卡片底融在一起）。

453. 🆕 **导出的 `.html` 里代码被转义成文字**（2026-11-08 用户报障；后端
     `utils/doc_export.py` + `agent/tools.py` 工具说明）。🔴 **改了 `.py` ⇒ 需要重启 :8000**。
     根因：模型把**一整份 HTML 文档**写进 `file_export` 的 `content`（它以为 `html`
     就是"HTML 文件"），而 `html` 那一档原本只做"Markdown → 幻灯片"，`<div>` 被
     转义成 `&lt;div&gt;` ⇒ 文件页里是一屏源码、不是页面。
     · 修法：`export(..., "html")` 先判**完整文档**（忽略 BOM/空白后以 `<!doctype html>`
       或 `<html` 开头，且含 `</html>`）⇒ **逐字节原样**；不是完整文档（片段 / 被截断）
       仍走幻灯片排版。⛔ 判据不放宽成"文中出现 `<div>`"——那会把整份报告换成标签。
     · 工具说明补上 `html` 的两种写法（Markdown ⇒ 幻灯片；完整文档 ⇒ 原样保存）。
     · 机器已验：`test_doc_export.py` **46 passed**（+3 条：原样 / 片段仍排版 / 截断退回）、
       `test_agent_file_export.py` + `test_report_theme.py` **32 passed**。
     ⇒ 要看：重新导出一次 `.html`（旧文件不会自动变）⇒ 「文件」屏右栏直接显示页面
       本身（不是源码）；下载下来双击也是同一份。⚠️ 页面里引**外链**脚本/样式仍会被
       预览沙箱的 CSP 拦（`script-src 'self'`）——那是安全的预期行为，⛔ 不是这次的 bug。

452. 🆕 **右栏「Trace 观测」六项改造**（2026-11-08，纯前端；用户点名）
     —— `components/TracePanel.vue` + `views/ChatView.vue`（悬停联动）+ `css/agent.css`，
     dist 已重建。**零 .py 改动 ⇒ 不需要重启 :8000**。
     · 参数不再是 `k=v | k=v` 裸文本：拆成两列（键灰、值次色），`title / format /
       filename / path / size / query / sql / url / content / text` 按此序优先；
       长值（> 60 字）默认折成一行 + `展开/收起`；**拆不出形状的仍原样回落**（⛔ 不猜格式）。
     · 每次调用右下角一个「复制」，复制的是**格式化后**的整次调用
       （工具 · 耗时 · 状态 · 参数逐行 · 结果），走 `lib/clipboard.js`（http 内网可复制）。
     · 新增**「执行时序 · 总耗时 N」堆叠条**（用户当天三次订正口径）：标题带本轮总耗时
       （`hasMeta` 前显示 `—`）；**一行 = 一轮迭代**，条内堆叠 **模型段（淡蓝）
       + 工具段（主色，失败染红）**，条长 = 该轮耗时。
       🔴 **每轮的具体耗时不上屏**（用户第三次订正）：行尾那一列毫秒已删、悬浮提示
       也只报段名 ⇒ 时间只体现在条长上，唯一露出来的数字是标题里的「总耗时」。
       🔴🔴 **每轮都从最左边起算**（用户第四次订正）：分母恒为「本线程最慢的一轮」，
       直接比长短；⛔ 不做首尾相接的累计轴（那是"什么时候发生"，用户要的是
       "每轮各花多少"）。「排序」只决定行序：按时间 = 执行先后，按耗时 = 从长到短。
       下方「调用明细」才是逐次调用的展开列表（原来的「执行时序」标题让位给这张图）。
     · 新增调用级筛选：状态（全部/仅失败/仅重试）· 工具（下拉取本线程出现过的全部工具，
       ⛔ 不随筛选缩）· 排序（按时间/按耗时）。筛选只改渲染，**四个统计数仍是全量**；
       组内显示 `命中 M / 共 N 条`，空组不会被误读成"没调工具"。
       🆕 2026-11-08 用户第四、五轮订正：筛选挪到**卡片下方**，是**四个原生下拉并排一行**
       （`轮次 / 调用 / 工具 / 排序`，`.tp-sel`）。🔴 形状按用户原话：**⛔ 不要药丸** ——
       方块、只四角带弧（`--radius-xs`），**不填底色**（`background:transparent`），
       只有 1px 描边（`--c-border-light`）；悬停只换描边/字色为主色，**仍不上底色**。
       🔴 **`nowrap` 硬保证一行**（四格 `flex:1 1 0` 平分；工具名再长也不换行，
       由原生下拉自己截断）—— 「换行兜底」会直接破坏用户点名的那个形状。
       「命中 N / 共 M」「清除」**另起一行**（`.tp-hits`）：留在同一行会挤掉下拉宽度。
       工具那格同为下拉（选项是动态的，⛔ 不铺成按钮）。
       ⛔ 卡片里不再有任何控件 —— 那四个数字与筛选是两件事（判据：数字不随筛选变）。
     · 「工具聚合」收进同一轮里一个默认收起的折叠块（不再与时间线并列成两个大标题）。
     · 统计第 4 格：**「未得出结论」只在非 0 时渲染**（0 是常态，常驻的 0 在喊狼来了）。
       ⚠️ **没改成「被拦截」**：这一档是触顶/超时/模型故障/空答案，不含权限拦截。
     · 「定位」→「跳到消息」（文案说清动作，绑定没变）；新增**双向悬停联动**：
       悬停左栏消息 ⇒ 右栏对应轮次底色亮起；悬停右栏轮次 ⇒ 左栏那条消息亮起（共用 ChatView 的
       `hoverMi` 单一份状态）。
     ⇒ 要看：① 一条 `file_export` 的 args 是否两列、content 默认折起、展开能读全文；
       ② 复制后黏贴出来是 `工具: … / 参数: k: v` 多行，**http 内网下也能复制**；
       ③ 多轮时每行是否一眼看出「模型 vs 工具」谁占得多、哪一轮最慢（按耗时排序），
          且失败工具段是红的；**两种排序下每行都从左缘起算**（⛔ 不是首尾相接）；
       ④ 筛「仅失败」后统计卡数字**不变**、组头和空组提示正确；
       ⑤ 卡片下方四个下拉是否**并排一行**、方块圆角、**无填充底色**（浅/深两套都看）；
       ⑥ 悬停两侧高亮是同一条（不是错位一条，尤其页面上有用户消息交错时）；
       ⑦ 深色下时间线条/失败红/`.xref` 底色都看得见。
     闸门：`trace_struct_check.js` 全绿（失败红仍走 `--c-danger` 底、危险数字仍
     `--c-danger-text`）；`test_agent_css_scale.py` 22 passed；`run_all` 2015 / 28。
     ⚠️ **新增行为没有专属断言与变异**（堆叠条、KV 折叠、筛选、悬停联动）；
     已知取舍：① 堆叠条在轮数很多时会很长——按轮的折叠仍能把历史收走；
     ② **模型段只在有 `ms` 时才有**（老数据没有；**进行中现在有了**，见 #454）
     ⇒ 缺的时候一行里只有工具段，是「没测到」不是「模型耗时为 0」。

454. 🆕 **「五轮跑完才一次性输出」+「总耗时算错」**（2026-11-08 用户报障；
     前后端都改了）。🔴 **改了 `.py` ⇒ 需要重启 :8000**；dist 已重建。
     · ① 一次性输出：`meta.rounds`（每轮正文 / 模型耗时 / 用量）**只在 `done` 帧**里
       ⇒ 面板的轮分组跑着的时候没有正文、没有模型段，流一结束五轮一起冒出来。
       修法：`ChatView` 从 `llm_delta`（按 `evt.step`）与 `round_end`（`elapsed_ms`）
       攒一份**实时副本** `roundLive`，`TracePanel.build()` **先并它、再并权威
       `meta.rounds`**（后者到达即整份覆盖）。⚠️ 实时正文截到 200 字（与
       `loop._ROUND_TEXT_MAX` 同长，避免 `done` 一到文字"缩短"）。
     · ② 总耗时算错：`runner._execute` 的 `t0` 是**每次尝试**各起一个，而
       `file_export` 这类 `needs_approval` 工具**每次都先暂停**（K1′）⇒ 恢复后的
       `elapsed_ms` / `done.total_elapsed_ms` 只量最后一段。实测：一次 5 轮任务
       `rounds[].ms` 求和 **64156ms**、落库 `elapsed_ms` **5894**。
       修法：`_snapshot_payload` 存 `elapsed_ms`（到暂停为止的累计）→ 恢复时
       `run_agent` 接回来继续加 → `runner._out_elapsed_ms(out, t0)` 优先用
       `out["elapsed_ms"]`（手搓 `out` 的用例回落墙钟）。⛔ **两预算不受影响**：
       `agent_total_timeout` 仍只量这一次尝试（用户主动暂停的几十分钟不该吃预算）。
     · 机器已验：`test_agent_pause` / `test_agent_resume`（+2 条新用例）/
       `test_agent_api`（新增 `total_elapsed_ms == 12` 判据）/ `test_agent_runner` **112 passed**；
       `run_all` 2015 / 28；`test_agent_css_scale.py` 22 passed；
       `agentevent` 变异 16/16（T15 锚点随多行处理体改形）。
     · 顺带修：暂停返回缺 `charts` 键（与正常返回键集不等，`test_agent_pause` 一直红）
       ⇒ `_paused_result` 补上 `charts=_inline_charts(answer, ctx)`。
     ⇒ 要看：① 跑一个会 `file_export` 的任务，**跑的过程中**每轮刚说完话那一轮
       「模型说」就出现在右侧、时间条的模型段当场长出来；② 批准前后总耗时**接着涨**
       （不是从 0 重新计），且与「从点发送到出结果」的墙钟大体一致；
       ③ 执行时序每行**只有条**，没有毫秒数字。

451. 🆕 **左栏「Agent 配置」七项可用性改造**（2026-11-08，纯前端；用户点名）
     —— `lib/tool-labels.js`（补 8 个中文名 + 新增 `TOOL_GROUPS` / `groupOf`）、
     `components/AgentConfigPanel.vue`、`static/css/agent.css`（只加不改旧 token），
     `agent-dist` 已重建。**零 .py 改动 ⇒ 不需要重启 :8000**。
     · 内部能力包：搜索框（中文名或 id）+ 四个业务组（数据查询 / 采集 / 报告 / 系统，
       未知工具落「其他」）+ 组头三态勾选（整组一次 PUT）+ 每组 `N/M`；
       子项**往里缩进一格并带一条极淡竖线**（组名与子行不再读成平级）；
       **默认全部收起**（22 条当前全勾 ⇒ 「默认展开已勾选组」等于全展开，故改此）。
       ⚠️ 搜索或「只看高危」时强制展开所有组。
     · 「普通」药丸删除；只留少数派标记：**`高危` 走亮红**（新 token `--c-danger-bright`：
       浅 `#dc1c1c` / 深 `#ff6b6b`，压在 `--c-danger-light` 上分别 4.54 / 5.02:1；
       与知识库行那颗琥珀色「⚠ 此处检不到」**刻意不同类**），停用行灰化。
     · 名称重复：id 只在**与中文名不同**时才画（修掉 `metrics_dictionary metrics_dictionary`）。
     · 高危汇总条：折起时组头有红色 `⚠ N 高危`；展开后组内顶部一条「已启用 **N** 项高危能力」
       （N 红色），**不列名字**，右侧只有一个「查看」/「显示全部」切换。
     · 知识库 id：截前 8 位 + 灰色等宽 + 悬停看全文 + 「复制」（走 `lib/clipboard.js`，
       内有 http 内网回落，⛔ 不是 `navigator.clipboard` 直调）。
     · 预算：两枚细进度条，分母是**平台允许上限**（不是"已用"，本屏没有用量数据源），
       ≥80% 转警告色。
     · 组标题 `summary` 加了 hover / active / focus-visible 三态，看起来可点。
     ⇒ 要看：① 输入「采集」只剩采集组且各行中文名不再出现 `crawl_run` 这种裸 id；
       ② 组头勾掉 → 该组全部停用，且**再勾回来整行仍在**（不是从列表消失）；
       ③ 复制 id 后黏贴出来是完整 id（**http 内网下也要能复制**）；
       ④ 预算条在浅/深两套主题下都看得见，两条底不与卡片底同色；
       ⑤ 收起状态下 `⚠ N 高危` 可见且数字随勾选变化；
       ⑥ 窄屏 ≤1080px 搜索框不溢出、组头 `N/M` 不被挤掉。
     结构闸门：`step2b_struct_check.js` ③ 已改成钉分组形状（158 条不变），
     `run_all` 2015 / 28 全绿 —— ⚠️ 但**新增行为本身没有专属断言与变异**，只有 build + SSR 烟测。

450. 🆕 **报告导出两项：xlsx 换肤 + pdf 装帧**（2026-11-08；后端
     `utils/doc_export.py` / `utils/doc_theme.py`，报告计划/模板闸门同步放开 pdf）。
     · **xlsx 换肤**：`_write_xlsx` 新增 `theme` 形参 —— 表头底/字、斑马纹（从**第二个**
       数据行起）、细边框、正文字体与字色全改读 `Theme.table` / `cjk_font` / `text`。
       🔴 `theme=None` ⇒ 仍是历史那份**靛蓝表头 `#4F46E5` + 白字、无斑马纹、无边框**，
       逐字节不变。⚠️ 单元格内容仍是**文本**（⛔ 不自动转数值：`007`、`1,204` 会变形）。
       ⇒ 要看：在 Excel / WPS / Numbers 里打开，商务（深蓝）与政务（深红）两档表头
       与报告屏上的配色**同一套**；斑马纹不盖住表头；长列宽未被压。
     · **pdf 装帧**：封面 + 页眉（标题 + 细线）+ 页脚「第 X 页 / 共 N 页」。
       实现是**出完之后**由 `_stamp_pdf` 用 PyMuPDF 盖一层，两条 pdf 渲染路径共用；
       `cover=None` 时两条路都**逐字节不变**（chromium 页脚仍是它自己的 `pageNumber` 域）。
       页码把封面算第 1 页、封面自己**不**盖页眉页脚（同 docx 的 `TitlePg`）。
       ⇒ 要看：封面文字居中、28pt 标题长名换行不出现"单字成行"；细线颜色跟主题；
       正文每页页眉不被正文顶掉、页脚压在版心外；**页数与 Word 那份差不超过 ±1**
       （字体度量不同，允许差异 —— 但不许出现「共 0 页」或页码从 1 重数）。
     · ⚠️ **chromium 打印那条路的装帧一次都没跑过**（判据用的是 PyMuPDF Story 路径，
       本机 `_browser_ok()` 不成立时也走它）⇒ 有 chromium 的部署要单独验：
       页脚**只有一份**（`display_header_footer=False` 时 chromium 不再画）、
       页眉细线不被 chromium 的 20mm 上边距裁掉。
     · 机器已验：`tests/test_report_cover.py` + `test_report_theme.py` 共 34 条全绿
       （新增 pdf 封面/页码/不编字段、xlsx 默认色不变/主题生效）；
       `test_doc_export` / `test_report_spec` / `test_report_layout` /
       `test_board_report_export` / `test_agent_file_export` / `test_report_schedule` /
       `test_reports_api` 共 301 条全绿；`reports_struct_check.js` RFT2 变异如期红并逐字节还原；
       `run_all` 28 份 / 2015 条全绿；`npm run build` 已重出产物。
     · ⚠️ **界面上一次都没点过**（导出弹窗里选 PDF + 开封面这条组合）。

449. 🆕 **视觉批 D：整屏空态 = 图标 + 结论 + 解释 +（有动作时）一颗按钮**（2026-11-08；
     前端 `css/agent.css` + 6 个视图，检查 `page_shell_check.js` 新增 Ⓟ35~Ⓟ37）。
     起因：七个屏的空态此前都是**两行灰字、长得一模一样**，也不告诉人下一步点哪。
     · 图标按屏区分：对话 `sparkle` / 任务 `list` / 文件 `folder` / 统计 `statistics` /
       技能 `upload` / 评估 `select`（36px、`--c-text-muted`；⚠️ `!important` 是因为
       `I()` 把 width/height 写成内联 style，去掉就仍是 18px）。
     · 按钮只在**真有动作**时给：任务、文件 →「去对话」（`app.activeTab = 'chat'`）；
       评估屏两处 →「新建评估集」（`showNewSet = true`）。
       **没有**按钮的：对话（下方就是三条示例卡）、统计（动作是调窗口）、技能（上传控件就在
       正上方）、外部工具（标题行那颗「添加外部服务」始终可见；⚠️ 它的「0 个服务」依赖那个
       虚线框里的一行摘要，代码里明写"⛔ 别把 `v-if` 加回去" ⇒ 本批**没动**它）。
     · ⇒ 逐屏清空看：图标是否居中、与结论间距是否舒服（36px 图标 + 12px 下边距）；
       按钮与解释之间 18px；按钮**点下去真的到达目标**（任务/文件回到对话、评估展开表单）。
       窄屏（<1080px）下图标 + 两行字 + 按钮仍在一屏内，没有横向溢出。
       ⚠️ `.tight` / `.mid` 面板内空态**故意不加图标**——上面挨着标题与控件，
       再加一枚 36px 图标会把版面撑空。
     · 机器已验：`page_shell_check.js` 37 条全绿；新变异 P26~P28 如期红、逐字节还原、
       复跑全绿；`run_all` 28 份 / 2015 条全绿；`test_agent_css_scale.py` 22 条 passed；
       `npm run build` 已重出产物。
     · ⚠️ **App 内一次都没看过**（所以在本清单里）。

448. 🆕 **视觉批 B：警告胶囊同配方 / 过渡显式化**（2026-11-08；前端 `css/agent.css`，
     检查 `page_shell_check.js` 新增 Ⓟ33~Ⓟ34）。
     · **B1** 三处「警告胶囊」统一成 `--c-warning-light` 底 + `--c-warning-text` 字；
       改之前「外部工具」那枚是 `color-mix 14%`，同一语义在屏与屏之间差一档重量。
       ⇒ 要看：外部工具屏的警告徽标与报告屏的警示标签**看起来同一重量**。
     · **C2** 全文件 8 条 `transition:all .15s` 改成显式列
       `color / background / border-color / box-shadow / opacity / transform`
       （侧栏项、折叠键、示例卡、外部工具按钮、追踪面板三颗小键、`.tk-btn`）。
       ⇒ 要看：hover / 选中 / 禁用切换的**过渡观感没变**，且不再出现"文字在跳"
       （`all` 会连宽高、边距一起动画）。
     · 机器已验：`page_shell_check.js` 34 条全绿；新变异 P24/P25 如期红、逐字节还原、
       复跑全绿；`run_all` 28 份 / 2012 条全绿；`test_agent_css_scale.py` 22 条 passed。
     · ⚠️ **App 内一次都没看过**（所以在本清单里）。

447. 🆕 **视觉批 A：空态三档 / `tk-btn.sm` / 焦点环 / 标题同档**（2026-11-08；前端
     `css/agent.css` + 8 个视图/组件的空态类名，检查 `page_shell_check.js` 新增 Ⓟ28~Ⓟ32）。
     起因：上一批 UI 审计里「同一件事在不同屏上长成好几个样」的四条。
     · **A1** `.tk-btn.sm` 此前全仓没有规则（25 处按钮按默认尺寸渲染）；现补
       `padding:3px 8px / 11px`。⇒ 要看：效果评估屏（20 处）与技能管理屏（5 处）里带 `sm`
       的按钮**确实变小了**，且与同一行默认尺寸的按钮并排时不显得高低不齐。
     · **A2** 空态垂直留白从六种内联值收成三档（默认 40 / `.tight` 18 / `.mid` 24），
       源码里已无 `class="empty-fill" … style="padding"`。⇒ 逐屏看「加载中 / 一条都没有」
       两种空态，**整屏空态**（任务 / 文件 / 统计 / 外部工具 / 加载中）与**面板内空态**
       （效果评估、报告向导）的上下留白应各自一致，不再有 14/20/30 那几档。
     · **A3** 按钮与 `<summary>` 补焦点环（`--c-accent`、2px）。⇒ 纯键盘 Tab 一遍：
       每一颗 `.tk-btn` 与每一张 `<details>` 的摘要行，聚焦时**看得见**环；浅色、深色
       两套主题各看一次（深色下环不能与底色糊在一起）。
     · **B4** 对话屏 `.chat-head h2` 下边距 2→4px，与共用壳 / 可用能力 / 外部工具同档。
       ⇒ 切换标签时标题到内容的距离应一致；报告屏仍是衬线（**没动**）。
     · 机器已验：`page_shell_check.js` 32 条全绿；新变异 P18~P23 六条全部如期红、文件
       逐字节还原、复跑全绿；`run_all` 28 份 / 2010 条全绿；
       `test_agent_css_scale.py` 22 条 passed（单跑该文件时的全局覆盖率门是配置噪声）。
       ⚠️ **App 内一次都没看过**（所以在本清单里）——尤其 A1 的小号按钮与 A3 的深色焦点环。

446. 🆕 **文件后缀药丸补三族颜色：pptx / html / md（txt）**（2026-11-07；前端
     `lib/filetype.js` + `components/icons.js` + `css/agent.css`，检查
     `filesview_struct_check.js`）。起因：用户「文件里面，几个格式的标签没有颜色 —— 比如
     html、pptx、md」。此前 `attIcon` 只认 pdf / word / excel / 图四族，其余落 `Icons.file`
     ⇒ `attKind` 回空串 ⇒ 药丸走中性灰（**有意为之，不是 bug**：认不出 ≠ 挑一族的颜色）。
     本批给三族各补字形与色族（`ppt` 琥珀 / `web` 信息底+主色字 / `text` 主色浅底+主色字），
     仍**从字形现推色族**（一张表，⛔ 没另抄后缀→色表）。
     · 验：文件屏里 `.pptx` 药丸为琥珀底深琥珀字、`.html` 为浅靛底主色字、`.md`/`.txt`
       为浅蓝底主色字；左侧字形分别是"演示稿 / 网页 / 纯文本"，不再是一页空白纸。
       深色主题下三对仍可读（实测对比度 7.58 / 5.74 / 6.53）。
     · 机器已验：`filesview_struct_check.js` 142 条全绿（Ⓥ14 / Ⓥ18 / Ⓕ24 已扩到七族）；
       `run_all` 28 份 / 2005 条全绿；`test_agent_css_scale.py` 的颜色 token 与对比度两条
       passed。
     · ⚠️ **App 内一次都没看过**（所以在本清单里）——尤其要确认七种药丸在浅/深两套主题下
       彼此可辨、且 `ppt` 的琥珀与行底不撞色。

445. 🆕 **文件分享（匿名只读链接 · 可设时长）**（2026-11-07；后端 `utils/file_share_store.py`
     + `models/utilities.py` + `alembic/versions/b8f2d4e6c1a3_add_file_shares.py`
     + `api/routes_agent.py` + `api/routes_crud_userdata.py` + `middleware/tenant.py` +
     `cost/store.py` + `main.py`，前端 `FilesView.vue` + `stores/app.js` + `agent.css`
     + 公开页 `static/fileshare.html`）。🔴 **后端改了 `.py` ⇒ 需要先重启 :8000**（本会话
     不自己杀进程）；🔴 **新表 `file_shares`** —— alembic 托管的库（本地元库）要先跑
     `alembic upgrade head`，否则建链接 500；全新 `create_all` 部署会自动建。
     前端产物已重建。
     起因：用户「我想在所有的文件，都加上一个分享的按钮，可以设定分享的时间」；口径由用户
     拍板：**任何拿到链接的人（无需登录）** · **预设几档**（1 小时 / 1 天 / 7 天 / 30 天 /
     永久）· 分享页 **在线预览 + 下载**。
     · 🔴🔴 **① 主路径**：「文件」屏每一行都有「分享」⇒ 浮层先显示「链接有效期」五档 ⇒
       选一档点「生成链接」⇒ 出现链接输入框 + 「复制」。**复制出来的必须是完整地址**
       （`http://…/fs/{32位 hex}`，不是 `/fs/…`）。新开无痕窗口粘这条链接 ⇒ 无需登录即能
       打开分享页，看到文件名 / 大小 / 有效期 + 「下载」。
     · 🔴 **② 点开只读、不生成**：第一次点「分享」浮层直接是"选时长"那一面；关掉再开
       **仍是**那一面（⛔ 不该凭空多出一条链接）。生成一次后再点开 ⇒ 直接显示已有链接。
     · 🔴🔴 **③ 「永久」真的是永久**：选「永久」生成后，浮层写「长期有效（不会自动失效）」；
       数据库 `file_shares.expires_at` 是 **NULL**（⛔ 不是某个 1 天后的时间）。
       其余四档的 `expires_at` = 建链接时刻 + 对应小时。
     · 🔴 **④ 到期真的失效**：把 `expires_at` 手工改成过去（或选「1 小时」等一小时）⇒
       链接页显示「链接已失效或已过期」，**下载/预览也 404**；⛔ 不能因为浏览器缓存还打得开
       （响应带 `Cache-Control: no-store`，硬刷新前后应当一致）。
     · 🔴 **⑤ 撤销两击**：浮层里「撤销分享」点第一下变「确认撤销」，第二下才真撤；撤完链接
       立刻 404。⛔ 不该弹浏览器原生 `confirm`。
     · 🔴🔴 **⑥ 预览与下载按类型分**：`.pdf` ⇒ 页内阅读器；图片 ⇒ 直接显示；`.md/.txt/.csv/
       .json` 等文本 ⇒ 等宽文本块（超长会截到 40 万字）；`.html`（网页演示稿）⇒ 沙箱 iframe
       里按幻灯片显示（同 444 ③ 的安全判据：读不到父页 cookie）。
       🆕 2026-11-07 用户「分享出去的文件都支持预览」——`.docx/.xlsx/.doc` ⇒ 显示**文字**
       （上方必须有一句「版式、表格线、图片位置都没有保留」）；`.pptx` ⇒ 先转 PDF
       （转好前显示「正在准备 PDF 预览」），**转不出来或没装引擎时回落文字**；只有
       解析失败 / 图片这类真的没有可显示内容的才给「只能下载」。
     · 🆕🔴 **⑥b 预览页铺满屏幕**：打开任何分享链接，顶栏下方**整块视口**都是预览区
       （PDF iframe 撑满高度并自己滚；文本块同样撑满）。不再是屏幕中间一条 980px 的窄卡片。
       顶栏「全屏」按钮能进出全屏。
     · 🆕🔴 **⑥c markdown 渲染**：分享一份 `.md` ⇒ 默认看到**渲染后**的标题 / 列表 /
       表格 / 代码块（不是 `#` 原文）；顶栏有「源码 / 渲染」可切换，切回渲染不重新请求。
       ⛔ 不能出现白屏：库加载失败时应退成纯文本。文档里的外链点开是新窗口。
     · 🆕🔴 **⑥d Word 真排版**：分享一份 `.docx`（例如「…区域分布报告（地图着色版）.docx」）
       ⇒ 先显示「正在排版这份 Word…」，随后是**一篇排好版的纸**（标题层级、表格、图片
       都在，带页与页之间的间距），⛔ 不再是「版式没有保留」的纯文字。
       窗口拉宽/收窄后纸张跟着缩放（「适应宽度」）；窄屏不出现横向白边。
       文件坏了 / 库没加载上时**才**回落文字预览（并写明版式不保留）。
     · 🔴 **⑦ 安全面**：`.html` / `.svg` **永远只能下载**，即使手工访问
       `/api/v1/file-shares/{sid}/raw?inline=1` 也必须是 `attachment`；分享页的 JSON
       **不含** tenant / owner / 会话号 / 附件 id。
     · 🔴 **⑧ 级联**：分享之后把那份文件删掉（或清空该会话）⇒ 链接立刻 404；
       ⛔ 不能还挂着"文件名 + 大小"那张名片。
     · 🔴 **⑨ 分享管理同步**：系统设置 →「分享管理」里应当**看得见**刚建的文件分享
       （徽标「文件」、名字是文件名、有效期同浮层）；点「复制」拿到的是 `/fs/{sid}`
       完整地址；删除两击后列表消失且链接立刻 404。⛔ 表现若为"删了但链接还能开"，
       说明前端又把它当卡片拼了 `/shares/{sid}`（`del` 吞异常，列表刷新后那条也会消失）。
     · 🔴 **⑩ 时长档有选中态**：点「1 小时 / 7 天 / 永久」时被选的那颗**当场变色**
       （accent 边框 + 淡底）。点了毫无变化的那个幻觉 2026-11-07 已修（`.tk-btn`
       没有通用 `on` 规则）—— 再出现就是规则又被删了。
     · 🔴 **⑪ 模块关掉仍可打开**：把「智能调度」模块关掉后，已发出的链接**照样**能打开
       （公开读面在 `NON_MODULE_ROUTES`）；但文件屏本身随模块消失（这是对的）。
     · ⑫ 深色主题：浮层底与输入框底可辨（输入框 `--c-surface-alt`）、遮罩下页面仍可读；
       公开分享页跟系统/`nl2sql-theme` 切深浅两套，⛔ 白底黑字在深色下刺眼。
     · ⑬ 布局：浮层在**窄窗口 + 页面已滚动**时仍完整可见（`Teleport` 到 body，不被裁）；
       五档按钮一行放不下时折行、不溢出。
     · ⑭ **窄屏分享页**：手机宽度下顶栏不换行崩掉（文件名省略号、尺寸行隐藏）、预览区
       仍占满剩余高度；「全屏」按钮在 iOS Safari 上可能不可用（`fullscreenEnabled` 为假时
       按钮不显示，这是对的）。
     · 机器已验：`tests/test_file_share.py` **31 条**（三态有效期 / 公开面不泄漏归属 /
       穿越拒绝 / 内联白名单 / 四条级联 / 匿名读 / 过期 404 / 建读撤往返 / 坏时长 400 /
       未登录不能建 / `?as=text` / `?as=pdf` / `/prepare` / 文本截断如实报 / 分享页铺满视口 /
       markdown 两道 XSS 防线与库路径 / docx 本地排版与库加载顺序）；
       `test_agent_attachments.py` + `test_module_routes_coverage.py` +
       `test_agent_css_scale.py` 全绿；`filesview_struct_check.js` **135 → 142 条**
       （Ⓕ81~Ⓕ87），变异 **F81~F86 六条如期红**且逐字节还原；`run_all` **28 份 / 2005 条**全绿。
       ⚠️ **App 内这条链路一次都没点过**（所以在本清单里）。

444. 🆕 **网页演示稿 `.html` 导出 + 文件屏内预览**（2026-11-07；后端 `utils/doc_export.py`
     + `report/spec.py` + `report/runner.py` + `api/routes_reports.py`，前端 `FilesView.vue`
     + `ReportsView.vue`）。🔴 **后端改了 `.py` ⇒ 需要先重启 :8000**（本会话不自己杀进程）；
     前端产物已重建。起因：用户「用 HTML 当演示/预览的载体」—— 这条**不依赖 LibreOffice**
     （与 443 的 pptx 预览相反），任何机器上都能看真版式。
     · 🔴🔴 **① 主路径**：报告屏导出下拉选「网页演示（.html）」⇒ 下载一份自包含 html；
       或在「文件」屏点这份 `.html` ⇒ 右栏直接**按幻灯片排版显示**（16:9，一页一张）。
       顶上那句说明写的是「先点一下稿子，再用方向键 / PageDown 翻页」；
     · 🔴 **② 翻页真的要能用**：点过 iframe 之后 `→ ↓ PageDown 空格` 前进、
       `← ↑ PageUp` 后退、`Home/End` 首末页。⚠️ 不点进 iframe 直接按方向键**不该**动
       （焦点还在 App 里）—— 这不算缺陷，但文案已经这么写了，别当成 bug 去"修"；
     · 🔴 **③ 沙箱那条必须是安全的**：稿内脚本能在不透明源里跑（翻页就是脚本），
       但**读不到** App 的 cookie / DOM / localStorage。手工判据：在导出的 html 里塞一段
       `document.cookie` 打印，应当**为空**（而不是报错白屏）；⛔ 若改成
       `sandbox="allow-scripts allow-same-origin"` 或 `v-html`，这条立刻失效；
     · ④ 视觉：封面左侧深蓝竖条 + 大标题 + accent 细线；内容页 accent 短条 + 标题 +
       发丝线；指标条是浅底卡片；表格表头深底白字 + 斑马纹 + 数字列右对齐；页脚「标题 / 页码」。
       首页下方 `> 报告模板：…` 的引用符**不该**出现在封面上；
     · ⑤ 打印：浏览器打印 → 应当**每页一张横向 A4**、不裁边（`@page{size:A4 landscape}`）；
     · ⑥ 深色主题：稿子自己是白底（它是"文档"，不跟 App 主题），但右栏外框与顶上说明要可读；
     · ⑦ 一份没有图片 / 没有表格的 `.html`（纯文字）也要能翻完，⛔ 不该出现空白页。
     · 机器已验：`tests/test_doc_export.py` **+5 条**（自包含 3 页含封面 + 无外链 / 指标条 +
       数字右对齐 / 模型文本转义 / 无主题兜底 / 图片 data-URI）、`tests/test_report_theme.py` 15、
       report spec/wizard/schedule **160**、reports API + 审计 **71**、看板导出 **16** 全过；
       pytest 变异 **D10~D13 四条如期红**且逐字节还原；`filesview_struct_check.js`
       **134 → 135 条**（Ⓕ80），变异 **F80 如期红**且逐字节还原；
       `run_all` **28 份 / 1998 条**全绿。⚠️ 我用 playwright 截了封面/指标条/表格三页看过，
       **App 内这条链路一次都没点过**（所以在本清单里）。

443. 🆕 **文件屏右栏 · PPT 渲染后预览（.pptx → 服务端转 PDF）**（2026-11-07；
     后端 `utils/office_render.py` + `api/routes_agent.py` + `agent/attachments.py`，
     前端 `FilesView.vue` + `stores/app.js`）。🔴 **后端改了 `.py` ⇒ 需要先重启 :8000**
     （本会话不自己杀进程）；前端产物已重建。
     起因：用户「目前生成的 ppt 可以渲染之后预览吗」—— 之前 `.pptx` 落在文本重排那一档，
     看到的是 `_parse_pptx` 逐页抠出来的文字（版式 / 位置 / 图片全丢，像一份大纲）。
     · 🔴🔴 **① 主路径**：在「文件」屏点一份 `.pptx` ⇒ 右栏显示**按版式排出来的幻灯片**
       （浏览器 PDF 阅读器；服务端先把演示文稿转成 PDF）。第一次要等 1~3 秒
       （顶上「正在读取…」），**再点一次同一份应当立刻出来**（转换件缓存在
       `{id}.render.pdf`）。缩放条与 PDF 那条**完全一样**（`#zoom=page-width` 默认）。
       ⚠️ 动画 / 切换 / 视频**不会**保留（PDF 里没有这些东西），顶上那句说明写的就是它；
     · 🔴 **② 没装引擎那一档**（部署到别的机器时最常见）：服务器没有
       LibreOffice / `soffice` ⇒ 右栏**退回文字预览**并在顶上写明
       「服务器没有安装文档转换引擎…下面按文件里的文字显示」。⛔ 不该是一块空白，
       ⛔ 也不该说「文件已损坏」（那是另一档）。本机 macOS 有 `/opt/homebrew/bin/soffice`，
       所以本地看到的是 ①；**Docker 镜像里没有装 LibreOffice ⇒ 生产上默认会是 ②**，
       要上 ① 得在 `Dockerfile` 里加安装（本次未改镜像）；
     · ③ **转不出来那一档**：一份损坏的 pptx（或者超 60 秒）⇒ 同一句兜底 + 原因，
       并且**不留下**半截 `.render.pdf`（魔数 + 原子替换两道闸，机器侧已验）；
     · ④ 会话归属：别人的会话 / 不存在的附件 ⇒ 404（与下载同一句话，⛔ 不是 403）；
     · ⑤ 删掉一份已经预览过的 `.pptx` ⇒ `data/{tenant}/agent_attach/{conv}/` 下
       原文件、`.parsed.txt`、**`.render.pdf` 三份都要没了**（派生件与原件同生共死）；
     · ⑥ 深色主题下：阅读器是浏览器自己的（不跟主题，与 PDF 那条同一个已知形状），
       顶上那句说明与缩放条要可读；
     · 机器已验：`tests/test_office_render.py` **6 条**（缓存命中 / `no_engine` /
       失败不留半截 / 非 PDF 产物 / 超时杀进程 / 白名单封闭集）、
       `tests/test_agent_attachments.py` 新增 **6 条**（prepare+字节内联 PDF / unsupported /
       no_engine / failed / 跨会话 404 / 删除带走转换件），整份 **108 条全过**；
       🔴 模块闸那条点名补了 `/render` 与 `/render.pdf`（原来只挡四条）；
       pytest 变异 **R1~R4 四条如期红**且逐字节还原（漏删转换件 / 摘掉魔数闸 /
       缓存只判"文件在"不判 mtime / `…/render.pdf` 不判白名单）；
       `filesview_struct_check.js` **129 → 134 条**（Ⓕ63~Ⓕ67，含**前端白名单与
       `office_render.RENDERABLE_EXTS` 逐项相等**这条跨文件判据）、
       变异 **F75~F79 五条如期红**且逐字节还原（顺手修了 5 条早就失效的旧锚点：
       F15/F16/F23/F38/F42 —— `--preflight` 原来 5 处报"原文一次都没出现"）；
       `run_all` **28 份 / 1997 条**全绿。

442. 🆕 **文件屏右栏 · PDF / Word 的缩放条**（2026-11-07；纯前端 —— `FilesView.vue` +
     `DocxPreview.vue` + `agent.css`；`npm run build` 已跑、产物未提交，**硬刷新即可**）：
     · 🔴🔴 **① 先验这条（用户第二次问的就是它：「文件左右两边有这么多的黑边区域，
       不能全屏一样展示吗」）**：选中一份 PDF ⇒ 纸必须**按宽度撑满**右栏
       （走 `#zoom=page-width`），**左右两条深灰边必须没有**（那是阅读器自己的底，
       深浅主题都不跟 —— 阅读器默认按「整页」排，A4 在宽而矮的框里居中就是那两条）；
       选中一份 `.docx` ⇒ 纸张同样**撑满栏宽**（默认「适应宽度」），⛔ 不该有横向滚动条，
       也**不该再有灰底 + 白色小纸居中**（docx-preview 自带的样式）。
       🔴 事故现场（2026-11-07，用户：「doc 呢，没能全屏啊」）：组件传的
       `className: 'pv-docx-page'` 让包装层叫 `.pv-docx-page-wrapper`，而 `agent.css` 里
       从 2026-10-25 起写的是它的**默认**类名 `.docx-wrapper` ⇒ 那两条覆盖与
       `zoom:var(--docx-zoom,1)` **一条都没匹配上**（灰底、投影、30px 内边距、原尺寸全在），
       而结构检查 Ⓩ9 只看"CSS 里有没有 zoom"⇒ 照样绿。判据已改成把
       `className:` 与 CSS 选择器**逐字钉在一起**（变异 F72）；
     · ② **Word 的缩放**：`−` / `＋` 每档 25%；「适应宽度」亮着时比例那一格显示的是
       **「适应宽度」**而不是数字；点 `100%` ⇒ 回到原尺寸；把窗口拖窄再拖宽，
       「适应宽度」要**跟着重算**（数会变）；
     · 🔴 **③ PDF 这条要单独确认**（唯一可能"点了没反应"的地方）：`−` / `＋` / `100%`
       之后页面大小要**真的变**。它靠的是浏览器自带阅读器认 `#zoom=` 这个 PDF Open Parameter
       （Chrome / Edge 认；别的内核**可能不认**）。不认的表现是：按钮点了，页面纹丝不动，
       且**没有任何报错**。⚠️ 这一条**机器验不了**（没有能跑真 PDF 阅读器的无头环境）；
     · ④ 换一份文件 ⇒ 缩放**复位**（上一份放到 250%，下一份还是默认大小）；
     · ⑤ 只对 PDF / Word 出现这条缩放条：图片、Excel 网格、md/txt **都不该有**；
     · ⑥ 深色主题下：比例那一格的读数、`−／＋` 的边框都要可读；比例从 `100%` 变成 `75%`
       时按钮**不许左右跳**（那一格写死了最小宽度）。
     · 🆕🔴 **⑦ 纸的那道边**（用户：「稍微加一点点边框即可」）：Word 的纸四周要有
       **一道 1px 浅边**（`--c-border-light`，深浅主题各跟各的），滚到第二页时两页之间
       分得清；⛔ 不是粗框、⛔ 不要阴影像素；
     · 🆕🔴 **⑧ Ctrl+滚轮缩放**（Word）：鼠标停在预览区里、按住 **Ctrl** 滚滚轮 ⇒
       上滚放大 / 下滚缩小，**每档 10%**，头顶那一格的比例跟着变（「适应宽度」随之熄灭）；
       macOS 触控板**捏合**应当同样生效（浏览器把它报成带 `ctrlKey` 的 wheel）；
       🔴 **不按 Ctrl 时滚轮必须照常滚动文档**（`.ctrl` 丢了的话普通滚轮会被
       `.prevent` 吃掉 ⇒ 长文档一笔都滚不动，且零报错 —— 变异 F74 盯的就是它）；
       ⚠️ PDF 那半**接不了**（阅读器 iframe 里的滚轮不冒泡），但 Chrome/Edge 阅读器
       **自己**就认 Ctrl+滚轮缩放 —— 请顺手确认一下它是不是真的会变；
     · 机器已验：`filesview_struct_check.js` **123 → 130 条**（Ⓕ58~Ⓕ62 + Ⓩ9/Ⓩ13）、
       变异 **F65~F74 十条逐条如期红**且逐字节还原（F67 的锚点已跟到新类名；
       F72 = 只改组件 `className`，CSS 不跟 ⇒ Ⓩ9 红；F73 = 摘掉那道 1px 边；
       F74 = 丢掉 `.ctrl`）；`run_all` **28 份 / 1993 条**全绿；
       `test_agent_css_scale.py` 22 条全过（`--docx-zoom` 已在 CSS 里声明，否则那条 token 闸当场红）。

441. 🆕 **右栏预览整块修好 + xlsx 改一格**（2026-11-07；后端 `attachments.py` /
     `routes_agent.py` / 新增 `utils/xlsx_patch.py`，前端 `FilesView.vue` +
     `SheetPreview.vue` + `lib/sheet.js` + store + `agent.css`；`npm run build` 已跑、
     产物未提交。**后端是 `.py` ⇒ 必须重启 :8000 才有 `PUT …/cell`**，否则改格子只会 404）：
     · 🔴 **① 先验这一条（上一批的回归，已修）**：选中**图片 / PDF / xlsx / docx** 任意一份，
       右栏必须**真的把内容画出来**（图 / 阅读器 / 网格 / 版式），⛔ 不是只有一行说明。
       事故现场：编辑态那批把「一句话说明」接进了预览的 `v-if` 链 ⇒ 四档全被挡住、
       只剩那句说明，而 Vue 一条警告都没有（见 Ⓕ48 那条新判据）；
     · ② **xlsx 预览**：网格照常（列标 A/B/C、行号、日期按格式显示）；说明行末尾应多一句
       「单击任意一格可以直接改……」；
     · ③ **改一格**：点任意格子 ⇒ 变成输入框并聚焦；回车或点开别处 ⇒ 保存成功，
       顶部条出现「已保存：<文件名> · <表名>!<坐标>」；**下载回来的文件**用 Excel 打开，
       **只有那一格变了**，图表 / 图片 / 条件格式 / 其它工作表原样；
     · 🔴 **③b 保存后点回来（实测踩过的真 bug，已修）**：改一格存好 → 点**另一份**文件
       → 再点回刚改的那一份，右栏必须**照常画出网格**，⛔ 不许出现「读不到这份文件的内容 /
       会话不存在」。事故现场：写回的行少了 `conversation_id`，前端拿它顶替列表行后
       右栏拼出 `/attachments/undefined/<id>` ⇒ 404，而文件本身完好。同一条坑
       `.md` / `.txt` 页内编辑也有（一起修了）；判据 = pytest 两条端点用例各加一行
       `assert new["conversation_id"] == conv`；
     · ④ **数字格**：在千分位格的输入框里，回填的是**数字本身**（如 `1234.5`），⛔ 不是
       `"1,234.50"`；存完仍是数字（下载后看是否右对齐 / 能否参与求和）；
       ⚠️ 日期格回填的是**序列号**（如 `45678`）—— 这是 Excel 的存储形态，如实记着；
     · ⑤ **清空一格**：把内容删空再回车 ⇒ 保存成功、该格变空（⛔ 变成 0、⛔ 报错）；
     · ⑥ **保存失败时字还在**：断网或让服务端 500 再改 ⇒ 输入框**不关**、里面是刚打的字，
       上面出现危险色的失败说明；恢复后回车能存上；
     · ⑦ **连续改两格**：第一格保存成功后立刻改第二格 ⇒ 必须成功（若第二次 409，
       说明 `sel` 没换、乐观锁的旧戳被送回去了，见 Ⓕ57）；
     · ⑧ **两张标签页同时开同一份**：A 保存后 B 再改 ⇒ B 看到「这份在别处被改过了…」，
       且 B 输入框里的字还在；
     · ⑨ `.xls`（97-2003）能预览但**没有**可改的样子（点格子不变输入框）——
       它走的是 OLE2，服务端 `CELL_EXTS` 只有 xlsx（Ⓕ56）；
     · ⑩ 深色主题下：可改格子的悬停底色、输入框的 `--c-accent` 边框、失败说明的
       危险底色都要可读（不许"字与底同色"）。
     · 机器已验：`run_all` **28 份 / 1986 条**全绿；新增 Ⓕ53~Ⓕ57 **5 条** +
       烟雾 ⑪/⑪b/⑪c **3 条**；变异 **F54（重写）/F60~F64、S6（锚点已跟改）/S7/S8 逐条如期红**；
       后端 `tests/test_xlsx_patch.py` 25 条 + `tests/test_agent_attachments.py` §10 9 条全绿。
       🔴 **"点一格 → 输入框 → 保存"这条交互没有任何自动化覆盖**（无 test runner、无 jsdom）
       ⇒ ③~⑩ 只能靠这一轮目验。

440. 🆕 **文件屏左栏 · 卡片等高（60px）**（2026-11-07，只改 `FilesView.vue` 模板 + `agent.css`
     ⇒ `npm run build` 已跑、产物未提交；**纯外观，无后端改动**，硬刷新即可）：
     · ① **一眼就看这条**：左栏一列扫下去，每一行**顶沿到底沿的间距完全一致** ——
       无论文件名长短、有没有「解析出 N 字」、有没有状态徽标。拖几份长短不一的进去再看；
     · ② **窄栏**（把窗口拖窄，左栏接近 220px）：每行仍是 60px，**「下载 / 删除」两颗
       不换行、不被裁掉**（这是这次最容易出事的形状 —— 它们原来是允许折行的）；
     · ③ **状态徽标**：解析失败的那份在头部一行里出现一瓶红「解析失败」，鼠标停上去弹出
       服务端那句 `error` **原话**。
       🆕 2026-11-07（用户：「我觉得不需要这个标识」）：原先的灰「已卸下」**已撤下** ——
       这一屏**任何一行都不该再出现「已卸下」四个字**（卸下与否只在对话屏的附件条上看）；
       ⚠️ 服务端仍返回 `detached_at`，它管的是"模型还读不读这份"，不再影响这一屏；
     · ④ **失败原因没丢**：徽标是短词，但悬停能看到原文 —— 如果弹不出来，这条就退化成
       "只画了个标记"，那是不合格的（要当场报）；
     · ⑤ **长文件名**：名字截断成省略号，后缀药丸固定在**最右**、不被推出可视区；
     · ⑥ **深色主题**：红徽标的底/字可读（`--c-danger-light` + `--c-danger-text`）；
       行底与徽标底**不能同色**（同色 = 徽标静默消失）；
     · ⑦ **键盘**：Tab 到某一行时焦点环完整可见（`outline-offset:-2px` 在 60px 行内，
       不应被 `overflow:hidden` 裁成断线）；
     · ⑧ 文件很多时左栏自己滚，行不回弹、不抖（`height` 写死后内容不再撑高）。
     · 机器已验：`run_all` **28 份 / 1978 条**全绿（build 前后各一次）；
       新增 Ⓕ49~Ⓕ52 **4 条**（行高写死 / 不折行 / 元数据单行截断 / 状态是行内 `<span>` 且带 error 原文），
       变异 **F55~F59 逐条如期红**；`filesview_render_smoke_check.js` 的 R6/R7 锚点已跟着
       改成新形状（`--only R6,R7` 如期红）。
       🔴 **60px 到底装不装得下两行**只有真浏览器能答（判据只证明"写死了 60px"，
       证明不了"内容没被裁"）。

439. 🆕 **文件屏 · 页内编辑（只有 .md / .txt）**（2026-11-07，后端 `attachments.py` +
     `routes_agent.py`、前端 `FilesView.vue` + store + `agent.css`，`npm run build` 已跑、
     产物未提交；**后端是 `.py` ⇒ 必须重启 :8000 才有新端点**，否则点「保存」只会 404）：
     · ① 选中一份 `.md` / `.txt` 且预览是文本 ⇒ 右栏头部多一颗**「编辑」**；
       `.docx` / `.xlsx` / `.pdf` / `.csv` / 解析失败的**不应出现**这颗（这是 Ⓕ39/Ⓕ40 的目视面）；
     · ② 点进去：正文换成源码编辑框，底下是「N 字符 · 未保存」；头部那颗变成
       **「取消」+「保存」**两颗（不另开一行、标题不被挤没 —— 长文件名时看一眼）；
     · ③ 改一个字再点「取消」⇒ 文字变**「放弃修改」**、变红；再点一下才真的退出去。
       没改动时点「取消」**一下就走**（这是两档，⛔ 不是都需要两击）；
     · ④ 「保存」后：顶部条出现「已保存：<文件名>」，正文换成保存后的内容，
       「未保存」消失；左栏那一行的**大小 / 时间变了**（⛔ 不应整表重拉、"新"标记不应集体消失）；
     · ⑤ **下一次提问时模型读到的是改后的内容** —— 这是整件事的目的，只有真跑一次对话能验
       （机制：保存会同时重写 `.parsed.txt`，见 Ⓕ44）；
     · ⑥ **两个标签页同时开同一份**：A 先保存成功，B 再保存 ⇒ B 应看到
       「这份在别处被改过…」并且**编辑框里的字还在**（失败不退出编辑态，见 Ⓕ43）；
     · ⑦ **截断闸门**：找一份 > 20 万字的 `.txt`，预览时右栏说"只显示前 20 万字"，
       这种情况下**不应出现「编辑」**（见 Ⓕ40）；
     · ⑧ 深色主题下编辑框底/字/边框、`正在改这份文件的原文` 那块提示、字符计数可读；
       窄屏（≤1080px）下编辑框不被右下角挤扁、不出现两个滚动条；
     · ⑨ 编辑态下点左栏另一份文件 ⇒ **不切换**，顶部条说「正在编辑这一份 —— 先…」
       （这是刻意的：切走会把没保存的字丢掉）。
     · 机器已验：`run_all` **28 份 / 1974 条**全绿（build 前后各一次）；
       `filesview_struct_check.js` 新增 Ⓕ39~Ⓕ48 **10 条判据 + 变异 F45~F54 逐条如期红**；
       pytest `tests/test_agent_attachments.py` 第 9 节 **8 条**（含磁盘回滚、向量注销、
       逐字节往返、409 乐观锁）。
       🔴 **零目视**：上面 ①~⑨ 一条都没在浏览器里跑过 —— 尤其 ⑤/⑥/⑧ 是机器证明不了的。

438. 🆕 **全局 UI 批 4 · 键盘可达 + 逐屏深色 + 新装置**（2026-11-07，`.vue` × 2 + `agent.css`
     改了 ⇒ `npm run build` 已跑、产物随本批提交；硬刷新即可）：
     · ① **文件屏（主从两栏）**：Tab 进左列后，每一行**都能停住并出现焦点环**
       （主色、2px、内缩 —— 与报告屏运行记录行同款）；`Enter` = 点一下 ⇒ 右栏预览换成这一份。
       在途/选中态下焦点环不应被选中底色吃掉（深色主题尤其看一眼）；
     · ② **可用能力屏**：同样 Tab 到每一行有焦点环、`Enter` 换右栏详情；
       筛选后 Tab 顺序跟着**筛过的清单**走（不应停在已隐藏的行上）；
     · ③ 焦点环只在键盘操作时出现（鼠标点击**不该**留下那圈描边）；
     · ④ **逐屏深色比对**（本批的唯一目视项）：任务 / 文件 / 统计 / 技能管理 / 效果评估
       五屏切深色主题，看标题、说明、卡面描边、整句灰字、焦点环 —— 机器只能证明
       "九条共用规则里 0 个写死颜色"（Ⓟ27），看不见"切过去之后对比度还够不够"；
     · ⑤ 窄屏（≤1080px）下焦点环不被 `.fl-split` / 列表容器裁掉。
     · 机器已验：`run_all` **28 份 / 1964 条**全绿（build 前后各一次）；
       `page_shell_check.js` 17 条变异 preflight 全唯一、P1~P17 逐条如期红；
       `test_agent_css_scale.py` 22 passed。
       🔴 键盘这条**只有结构判据**（属性在不在），没有真的按过 Tab —— 目标形态本身要人看。

437. 🆕 **全局 UI 批 3 · 「点下去到有结果之间」必须有变化**（2026-11-07，`.vue` 改了 ⇒
     `npm run build` 已跑、产物随本批提交；硬刷新即可）—— 两处异步写补了在途反馈：
     · ① **任务屏「刷新」**：点下去按钮立刻**转圈 + 文字变「刷新中…」+ 置灰**，
       请求回来（成功或失败）后复原；在途期间再点不会发第二发。
       ⚠️ 自动轮询仍走静默那条（不高亮、不闪屏）—— 两者是两件事，别把轮询也点亮；
     · ② **效果评估「停止」**：点下去变成「停止中…」并置灰；成功/失败后复原，
       成功仍是页内提示「已请求停止 / 已记录停止请求（可能在别的实例上跑…）」；
     · ③ **明确没加的两处**：文件屏删除、技能管理卸载 —— 它们本来就是两击武装
       （首击文字已经变成「确认删除 / 确认卸载」），点下去界面已经变了，再加一层"删除中…"
       会让三次点击才删；
     · ④ 深色主题下两处的新文案与置灰态可读（沿用 `.tk-btn:disabled`，没新 color）。
     · 机器已验：`run_all` 27 份 / 1937 条全绿（build 前后各一次）。
       ✅ **装置债已在批 4 补上** —— `page_shell_check.js` Ⓟ14~Ⓟ21（变异 P9~P13）
       钉住 `refreshing` / `refreshNow()` / `stopping` 与两个按钮的在途表现。

436. 🆕 **全局 UI 批 2 · 卡面与列表容器归一**（2026-11-07，只改 `agent.css` ⇒ 产物无变化，
     硬刷新即可）—— 四张卡现在同一张脸，逐屏比对：
     · ① **技能管理 / 效果评估的卡**：圆角 8 → 12px、内边距 16 → 18px，与外部工具 / 统计齐；
       卡里的表头行、按钮、输入框**不应被挤**（左右各宽 2px）；
     · ② **描边**：四种卡都换成外部工具那一档（比原来的 `--c-border` 深一档）——
       浅色下是更清楚的轮廓，深色下不应变成黑线（全走 token，没写死 hex）；
     · ③ **统计屏的卡**：圆角 / 内边距 / 描边同上；**半透明玻璃底与阴影保持原样**
       （背后是页面氛围光晕，不应被切成硬边）；
     · ④ **效果评估的列表**：评估集列表（`.ev-pick`）与回放行（`.ev-run`）圆角
       `xs → sm`，与统计屏那个带描边的表格框同档；
     · ⑤ 窄屏下卡内边距变宽后横向内容不溢出；深色主题下四种卡的描边与底色仍分得开。
     · 机器已验：`run_all` 27 份 / 1937 条全绿；`test_agent_css_scale.py` 22 passed。
       ⚠️ 本批**纯 CSS**，机器只能证明"值对了"，看不见"四张卡摆在一起像不像一套"。

435. 🆕 **全局 UI 批 1 · 七屏页面壳归一**（2026-11-07，`.vue` × 5 + `agent.css` 改了 ⇒
     `npm run build` 已跑、产物随本批提交；硬刷新即可）—— 值全部对过，但"看起来齐不齐"
     只有真机判；逐屏扫一眼：
     · ① **标题 / 说明**：任务 / 文件 / 统计 / 技能管理 / 效果评估 五屏的标题（22px）与
       一句话说明（13px）现在与「外部工具」「可用能力」**同一份规则**（`.page-title` /
       `.page-intro`）；统计三屏的说明段下边距由 14 → 16px（与任务 / 文件齐）；
     · ② **整句解释灰字 = 12px**：统计 / 技能管理 / 效果评估 三屏原先是**继承 13px**，
       现在与外部工具同档 12px —— 含说明段末尾那一句（它比正文小一号是**刻意的**，
       任务 / 文件两屏的说明段末尾一直是小一号）、口径横幅下的注释、评估集/回放列表里的小字；
     · ③ **元数据仍是 11px**：任务卡上的时刻 / 轮次 / 计数**不应变大**；
       ⚠️ 报告屏的小字（`.rpt-*` 那些 `.tk-dim` 覆盖）**一个像素都不该变** —— 顺手扫一眼最稳；
     · ④ **技能管理**上传卡里「或把 zip 直接拖到这张卡上」由 11 → 12px（去掉了行内 style）；
     · ⑤ 五屏在窄屏（≤1080px）下标题与说明不溢出、说明段末尾那句不换行得很怪；
       深色主题下标题 / 说明 / 灰字的对比度不变（只改字号，没动任何 token）。
     · 机器已验：`run_all` **27 份 / 1937 条**全绿（build 前后各一次）；
       `agentstats_struct_check` 42 条变异 preflight 全唯一、S14 如期红；
       `skillsupload_struct_check` 43 条全唯一、N22 如期红；`test_agent_css_scale.py` 22 passed。
       ⚠️ ①~⑤ 全是**观感**：机器只能证明"值对了"，证明不了"看起来齐"。

434. 🆕 **F-1 第 4 刀 · 第十四块（末块）：① 绑定指标槽位整组搬了家**（2026-11-07，`.vue` 改了 ⇒
     `npm run build` 已跑、产物随本批提交；硬刷新即可）—— 拆壳到此收口，四组全在子件里：
     · ① **组头**：① 在、能收起展开；摘要「N/M 已绑定」与图标同色（绑满 = 绿、没绑满 = 灰）；
       从右栏点「绑定指标」整组闪一下；
     · ② **草稿框与候选面板**（键盘必须全套走一遍，这是本块最容易挂的地方——
       面板还留在父屏，只有回调换了条路）：
       · 点输入框 ⇒ 候选面板出现在**输入框下方**（不是屏幕角落）、候选全量；
       · 打字过滤、↑↓ 选、回车落一颗药丸、Esc 关闭；关闭后再点一下输入框 ⇒ **面板要重开**；
       · 逗号 / 分号 / 回车 / 失焦都能落一颗；药丸上的 × 能移除；
       · 药丸带「版本 · 责任人」小字；字典里查不到的名字药丸变红（字典没读到时**不**标红）；
     · ③ **每槽位四个下拉 + 两个补列控件**：
       · 「输出」与「图型」都能选、选完不弹回「跟随模板」；图型选「地图」出现地图包下拉；
       · 「选择指标」那颗把光标放进草稿框；
       · 「取一次数据，看看能按哪一列画」点下去能取到数（失败时出现「再试一次」，能重来）；
       · 分组列下拉选完立刻复验（该槽位下方红字/绿字跟着变）；
     · ④ **必选槽位的两击闸门**：必选槽位空着时点「先试一次 / 预览 / 保存」→ ① 自动展开、
       缺口那行呼吸红、页内一句话；**同一组缺口再点一次才放行**；
     · ⑤ **状态点与口径**：三档三色（认得出绿 / 半认或没核对黄 / 认不出红）；
       口径那行只在字典查到 ≥1 条时出现（⛔ 不写「口径：—」）；
       「这格取不到数：…」出现时原因与原话一致；
     · ⑥ **结果槽位**那一句在（「还有 N 个结果槽位…只能在对话里用」）；
     · ⑦ 普通用户（非管理员）**也看得到整组**（本组没有 `v-if`）；深色主题下药丸 / 下拉 / 红字都可读。
     · 机器已验：`run_all` 27 份 / 1937 条全绿；`reports_struct_check` 440 条全通过、
     384 条变异 preflight 全唯一；21 条重定向变异 + RA1/RA2 重名两条，`--only` 23 条逐条
     如期红、逐字节还原后复跑全绿。
       ⚠️ `v-model="drafts[r.key]"` 改的是父屏 `reactive` 对象、回调走 emit ——
       **只有真机点得出来**（build 与结构断言都看不见这条）。

433. 🆕 **F-1 第 4 刀 · 第十三块：② 模板结构整组搬了家**（2026-11-07，`.vue` 改了 ⇒
     `npm run build` 已跑、产物在工作区（随本批提交）；硬刷新即可）——
     这一块有两条分支（出厂只读 / 可编辑）和一个跨支的示意图勾选区，要分开看：
     · ① **出厂模板（`cur.editable=false`）**：只读大纲列出章节与槽位、每章写作要求；
       ⛔ 这一支**不许出现**「改成自定义结构」或任何输入框；「另存一份可改的副本」在、
       点了能走通；
     · ② **自建模板（可编辑）**：
       · 「改成自定义结构」在 ⇒ 点开出现章节编辑器；
       · 改章标题 / 槽位名 ⇒ 打字正常，**改完绑定跟着搬到新名字下**（右栏芯片跟着变）；
       · 勾「让模型写一段」出现写作要求输入框（`0/200` 计数跟着走）；再勾「可画一张示意图」；
       · 每槽位的**图型**下拉（跟随模板 / 自动 / 十三档）与**输出形式**下拉都能选；
         选「地图」时出现**地图包**下拉（没装包时显示提示，⛔ 不是空白）；
       · 增删章节 / 槽位、「恢复出厂结构」都能生效；最后剩一章时「删掉这章」是灰的；
       · 结构不合法时底下红字「结构还有问题：…」出现；
     · ③ **跟随模板时的示意图勾选区**：出厂模板也**看得见**（这是 2026-11-04 的真实返工，
       最容易再犯）；没勾「让模型写一段」的章是**灰的**（勾了不生效）；
     · ④ **组头**：② 的图标与标题在、能收起展开；从右栏点「模板结构」整组闪一下；
       **四组的序号点颜色各自不同**（拆壳后判据改成按 `gi-*` 配对，真机要确认没串色）；
     · ⑤ 非管理员看不到这一组；深色主题下大纲、只读写作要求块、编辑行都可读。
     · 机器已验：`run_all` 27 份 / 1937 条全绿；`reports_struct_check` 440 条全通过、
     384 条变异 preflight 全唯一；RM9 / DGF8 / TM3b / TM3d / CK11 与 SG4 / SG2 / GI2
     逐条如期红、逐字节还原后复跑全绿。
       ⚠️ 只管结构与文案；`v-model` 改的是 `struct` 里的元素，**绑定搬迁只有真机点得出来**。

432. 🆕 **F-1 第 4 刀 · 第十二块：④ 运行设置整组搬了家**（2026-11-07，`.vue` 改了 ⇒
     `npm run build` 已跑、产物在工作区（随本批提交）；硬刷新即可）——
     这一块是**有写路径**的（`form` 整个对象进子件，`v-model` 直接写字段），要逐项真点：
     · ① **计划名称 / 执行周期**：打字能落进输入框、光标不跳；点「每周一」芯片 ⇒ cron 框立刻
       变成 `0 8 * * 1`（时刻沿用当前档）、组头摘要跟着变；
     · ② **「自定义」芯片**：点它 ⇒**光标进入 cron 输入框**、cron **一个字都不许变**
       （变空/被改写就是回归）；手写一个 `19:30` 的 cron ⇒ 时刻下拉里出现 `19:30` 且选中；
       此时时刻下拉**必须是灰的**（`custom` 时它改不动 cron）；
     · ③ **统计区间**：两个日期框能选；只填一头 ⇒ 卡右上角写「区间不完整」+ 红字原因；
       两头都填 ⇒ 写 `起 ~ 止`；点「清空」两个都空、回到「按运行周期自动推」；
     · ④ **收件人 chips**：敲用户名回车 ⇒ 变一颗 chip；点 × 摘掉；
       逗号 / 分号也收；**失焦**也收（敲完直接点别处不能丢字）；
     · ⑤ **呈现与提醒四行**：视觉风格 / 封面与页码 / 导出格式三个下拉能选并回写；
       「失败时通知」勾选可拨，卡右上角摘要跟着变（「· 失败通知 / · 失败不通知」）；
     · ⑥ **折叠与定位**：组头能收起 / 展开；从右栏点「运行周期」「收件人」⇒ 对应那张卡亮一下；
       从右栏点「运行设置」⇒ 整组闪一下并展开；
     · ⑦ **非管理员**（`canPlan=false`）看不到这一组（整组不渲染，⛔ 不是灰着）；
     · ⑧ 深色主题下四张卡、芯片选中态、chips、红字原因都还能分辨。
     · 机器已验：`run_all` 27 份 / 1937 条全绿；`reports_struct_check` 440 条全通过、
     384 条变异 preflight 全唯一；OUT14 / RK2 / RL2 / RL3 逐条如期红、逐字节还原后复跑全绿。
       ⚠️ 只管结构与文案；Vue 对"改 prop 对象字段"不会报错，上面 ①~⑤ **只有真点能判**。

431. 🆕 **F-1 第 4 刀 · 第十一块：预览面板搬了家**（2026-11-07，`.vue` 改了 ⇒
     `npm run build` 已跑、产物在工作区（随本批提交）；硬刷新即可）——
     搬的是**画**：三态数值校验、缺数据/图表/区间三类说明、逐章叙述与示意图、
     逐槽位表格与图、列映射编辑器、底部两个出口。逻辑一行没改，要逐项确认"没断"：
     · ① 点「预览」（**不是**「连叙述一起预览」）⇒ 只取数：标题、三类说明条、逐章表格与图都在；
       叙述那一块显示「这一跑没有写叙述 ⇒ 数值核对没有执行」的那态、且那颗「连叙述一起预览」键在；
     · ② 点「连叙述一起预览」⇒ 会调一次模型（约 20~45s）：逐章正文里出现文字、
       有示意图的章要**就地画成图**（⛔ 不是一段 mermaid 源码）；
     · ③ **列映射**（拆壳后最可能断的一根）：某个单指标槽位点「指定画图用哪几列」⇒
       展开图型 / 横轴 / 数值列（地图档还有地图包下拉）；选完点「用这些列重画」⇒
       **屏上立刻换图并重查一次**；「收起列映射」能收起；旁边那行「当前：…」跟着变；
       多指标槽位**没有**这颗键；
     · ④ 上期对比那一行（后端给了 `compare` 才有）：说清「比的哪一列」「上期是哪期」；
       上期为 0 时写「上期为 0，不计算变化率」（⛔ 不能是 `NaN%` / `+Infinity%`）；
     · ⑤ 底部两颗：「导出配置」弹窗能开；「审计详情」在有运行记录时可点、没有时**灰着**并写原因；
     · ⑥ 深色主题下三类说明条、章内告警、对比行、表格与按钮底色都还能分辨。
     · 机器已验：`run_all` 27 份 / 1937 条全绿；`reports_struct_check` 440 条全通过、
     384 条变异 preflight 全唯一；DGF5 / OUT15 / RY2 / RY3 / RV14 / RC2 / RC3 / CK13
     逐条如期红、逐字节还原后复跑全绿。
       ⚠️ 只管结构与文案；ECharts 图**真的画出来了吗**只有真会话能判。

430. 🆕 **F-1 第 4 刀 · 第十块：生成回执搬了家**（2026-11-07，`.vue` 改了 ⇒
     `npm run build` 已跑、产物在工作区（随本批提交）；硬刷新即可）——
     「先试一次」跑完之后那一整段要**逐项**对一遍（搬的是画，逻辑一行没改）：
     · ① 成功回执：标题 + 文件名 + 「已归档到…」+ 运行记录 #id 可点（弹出审计详情）；
     · ② 有产物时两颗键：**「下载这份」真的下到文件**、「去「文件」屏预览」跳到文件屏；
     · ③ 缺数据 / 图表没画出来 / 统计区间不生效 / 叙述没生成 / 示意图 —— 有几类就显示几段；
     · ④ 填了收件人时：「这份还没有发给收件人」+ 发送键（管理员）或那句"要管理员"；
        SMTP 未配时那行指路要在；发完之后**三腿回执**（邮件已交寄 / 仅站内通知 / 没发出去）
       必须仍按渠道分开列；
     · ⑤ 失败回执（`ok=false`）仍是「没有生成成功：原因」，⛔ 不能画成绿色。
     · 机器已验：`run_all` 27 份 / 1937 条全绿；`reports_struct_check` 440 条全通过、
     384 条变异 preflight 全唯一，OUT16 / RT9 / RT10 逐条如期红。
       ⚠️ 回执里每一段的**真实观感**（长列表换行、按钮间距）只有真机能判。

429. 🆕 **F-9 前端体检 · 性能第一批**（2026-11-07，`.vue` / `lib/md.js` 改了 ⇒ `npm run build`
     已跑、产物在工作区（随本批提交）；**硬刷新**即可）—— 两条，都要看"有没有副作用"：
     · ① **流式回复**：发一个会写长答案的问题，回答应当**继续逐字出现**（缓存只对
       "没变的旧消息"生效）。🔴 重点看**旧消息不串味**：先在「文件」屏预览一段带软换行的纯文本
       （那边传 `{breaks:true}`），再回对话屏看同源内容 —— 两边的换行必须各自正确。
     · ② **切屏**：侧栏八个屏（对话以外的）**第一次**点开时会有一帧空白再出现内容（按需加载，
       正常的），第二次起瞬间打开。判据：**八个屏都能打开、不白屏**（漏一个的症状是"点了没反应"，
       不是报错）；刷新页面后直接落在对话屏，不因为异步化多等一次。
     · ③ **同日第二批（行为不变、但请顺带看一眼）**：
       外部工具屏每张卡的「保存」键仍是"这张卡脏了才出现"（拖排序不串卡）；
       统计屏每个空间展开后的原因是同一批桶（数值与顺序不变）；
       打开对话屏与展开左栏不再各读一次配置（界面上看不出差别，看的是**没有回归**）。
     · 机器已验：`run_all` 27 份 / 1937 条全绿；受影响变异全量逐条如期红。
       ⚠️ 缓存命中率与首屏耗时**没有实测数字**，只有入口块体积（614 → 282 kB）。

428. 🆕 **F-7 全前端体检 · 第一批 6 条红项**（2026-11-07，`.vue` 改了 ⇒ `npm run build` 已跑、
     产物在工作区（随本批提交）；**硬刷新**即可）—— 这批**改的是行为与文案**，六条都要真看：
     · ① **外部工具 › 服务 Tab › 勾选若干 › 导出**：点完**必须真的下载到文件**。
       原来是 `click()` 后同步 `revokeObjectURL`（blob 还没被读走），慢机器/大配置上会
       一句话都没有地什么都不发生。⚠️ 撤销推迟到 60s —— 看不出来，看的是"文件有没有下来"。
     · ② **报告屏 › 运行记录**：造一条 `status` 不是 ok/failed/partial 的记录（老服务端 /
       截断载荷最像），状态色必须是**黄**、文案必须说"未知"。⛔ 变绿就是把"不知道"画成"正常"。
     · ③ **模板库 › 指标向导 › 走完四步点「确认」时断网**：横幅标题必须是**「确认失败」**，
       ⛔ 不是「生成候选失败」（候选列表此时还好端端在下面，说生成失败会让人去重生一轮）。
     · ④ **效果评估 › 回放列表**：① 切集合那一瞬显示「正在读取回放记录…」（不是"还没跑过"）；
       ② 断网刷新 → 只剩那条红色「回放列表读取失败」，⛔ 不能同时说"这个集合还没跑过"；
       ③ 刷新键读取期间变灰 + 显示「读取中…」。
     · ⑤ **toast 配色**（保存成功/失败各弹一次）：**浅底 + 深字**，深浅两套主题都要看；
       原来白字压在实色底上约 2.5:1，浅色主题下尤其糊。⚠️ 只影响这两颗 toast，
       页内提示（`.ev-msg` / `.ext-msg`）一字未动。
     · ⑥ **外部工具 / 能力包 / 评估 / 配置左栏**：屏上**不再出现** `⛔` / `🔴` / `ℹ️` 三枚记号，
       轨迹面板导出键的 `title` 和那段「没有模型思考栏」的说明里**不再有 `**`**。
       🔴 **`●` 与 `❌` 应当照旧**：那是用户点名的印刷体圆点（圆点替换 ✅）与既定的失败档，
       本批**一个都没动** —— 如果看到它们变了，那是回归，不是清理。
     · 机器已验：`node checks/run_all.js` **27 份 / 1937 条全绿**；`npm run build` 通过。
       ⚠️ 只管"文字/开关在不在";六条的**真实观感**（尤其 toast 与状态色）只有真机能判。

427. 🆕 **F-1 第 4 刀 · 第九块：右栏只读摘要搬了家**（2026-11-07，`.vue` 改了 ⇒
     `npm run build` 已跑、产物在工作区（随本批提交）；硬刷新即可）——
     · `.rpt-aside`（模板结构卡 + 配置摘要卡）从 `ReportsView.vue` 搬进
       `components/ReportAside.vue`（**纯搬家**，模板只有缩进变化），任何差异都算回归。
     · ① **两张卡都在**：右栏自上而下是「模板结构」（逐章 + 槽位芯片）与「配置摘要」
       （模板 / 指标 / 周期 / 产物 / 文风 五行 + 下次运行）；⛔ 不能粘成一张、⛔ 不能
       多出第三张空卡。
     · ② **芯片变色**：在 ① 绑上指标后，对应槽位芯片转绿；没绑的保持默认。
     · ③ **点行跳组**（拆壳后最可能断的一根）：指标没绑全时点「指标」那一行 →
       中栏 ① 展开、滚过去、亮 1.6s；周期没设时点「周期」→ ④ 展开同样亮一下。
       **配好的行点了必须什么都不发生**（⛔ 别变成"能点但没反应"的那种可点态）。
     · ④ **只读**：这两张卡里没有任何输入框 / 下拉（要改去 ②/③）。
     · ⑤ 窄屏（≤1280）两张卡落到表单**下面**，不是消失。
     · 机器已验：`node checks/run_all.js` **27 份 / 440 条全绿**；`--preflight` 384 条锚点
       各命中 1 次；受影响 9 条变异逐条如期红、逐字节还原后复跑全绿。
       ⚠️ 只管结构与文案；"点下去真的滚过去了吗"只有真会话能判。

426. 🆕 **F-1 第 4 刀 · 第八块：指标向导搬了家**（2026-11-07，`.vue` 改了 ⇒
     `npm run build` 已跑、产物已入库 `16c9e380`；硬刷新即可）——
     · 向导正文从 `ReportsView.vue` 搬进 `components/ReportWizard.vue`（**纯搬家**，
       模板逐字未改），所以下面每一条都是"搬家没搬坏"，任何差异都算回归。
     · ① **能开能关**：左栏「向导」→ 右栏出现「用指标向导配计划」；点「关闭」→
       右栏回到编辑器或空态（⛔ 别出现"两块同时在场"或"关掉后右栏空白且编辑器也回不来"）。
       窄屏（<1080）打开后应**自动滚到右栏**。
     · ② **四步都走得动**：①②→③④⑤→挑候选→确认。第 3 步没点「生成候选」时「下一步」**灰着**，
       旁边那行字要说清缺什么；第 3 步一条都没勾，同样灰 + 给理由。
     · ③ **候选与勾选**：生成候选 → 勾几条 → 第 4 步摘要要写「已选 N 条：某某、某某」；
       再回到第 3 步，勾选**还在**（`v-show` 没有卸载面板）。
     · ④ **跨组件的勾选仍生效**（拆壳后最容易断的一根）：第 3 步点「预览」→ 弹窗底部
       「确认选用 / 取消选用」→ 关掉弹窗，候选行的勾选框与「已加入」应**跟着变**；
       弹窗里那颗按钮的两种形态也要与勾选状态一致。
     · ⑤ **确认铺表单**：第 4 步点「确认 N 条 → 生成结构与绑定」→ 右栏变成计划编辑器，
       结构/绑定/口径都铺上了，上方提示写「已按向导生成结构：确认 N 条口径…」；
       **「叙述方式」下拉要等于第 4 步选的那一档**（选「兼容单遍」就必须是单遍 —— 这一条
       拆壳后改成子件 emit 回父屏，是最可能静默错的一处）。
     · ⑥ **起止时间只作用于这一次**：选了时间列 + 填起止 → 屏上预览按这段取数；
       若第 4 步摘要里出现「只作用于现在这一次」那段，文字要读得通。
       没选时间列时日期框应**灰着**。
     · ⑦ **一处有意的行为变化**：关掉向导再打开，问卷答案是**空的**（原来会留着上一次的）。
       这符合旧代码里「刻意不留草稿」那条注释；如果觉得不该清，再说。
     · 机器已验：`node checks/run_all.js` **27 份 / 440 条全绿**；`--preflight` 384 条锚点
       各命中 1 次；受影响 24 条变异（含新增 RX2b）逐条如期红、逐字节还原后复跑全绿。
       ⚠️ 这些只管**结构与文案**，点下去会不会真跑通，只有真会话能判。

425. 🆕 **全局大屏可配置（F-6：自选组件 / 拖拽排序 / 数字卡放大）**（2026-11-07，
     `static/bigscreen.html` 手写页无构建 + **后端 `.py` 动了**（新 store + 两个端点）
     ⇒ **必须先请用户重启 :8000**，再硬刷新）——
     · 🔴 **真机一次都没用登录态看过**。下面每一条都只能在真会话里判。
     · ⓪ **初始页是左右分**（用户 2026-11-07 追加要求）：地图卡占**左半边整列通高**，
       运行数字 / 问答趋势 / 采集趋势三块在**右半边自上而下**，三块等高、与地图等高。
       ⛔ 不应该再出现「地图横跨整屏压在其它图表上面」那种上下分布。
       另：**地图上每个区县名与数值都直接画在地块上**（不靠悬停）——这条是这一轮修的：
       之前绑了 `geoIndex`，ECharts 会整层忽略系列的 `label`，屏上一个区县名都没有。
       要顺手看一眼 13 个区县在**半宽**下会不会互相压（挤在一起看不清就要再调）。
     · ① **管理员才看得到「自定义」**：admin / super_admin 页头有「自定义」；
       普通用户**没有**这颗键，且手发 `PUT /api/v1/stats/bigscreen/layout` 应 403。
     · ② **加/删/改尺寸**：点「自定义」→ 配置条出现（右侧 6 个 `+ 组件` / 恢复默认 / 状态字）。
       给地图点「中」→ 地图应**立刻缩成 4 栏**，下面的卡片自动补位（⛔ 不留空洞）；
       点「移除」→ 卡片消失、该组件回到 `+ 组件` 里；把组件删到只剩一个时再点「移除」
       应提示「至少保留一个组件」且**不消失**。状态字只有在**真的保存成功**后才变绿色
       「已保存」，失败应显示红字原因并**回滚成上次保存的布局**（不要停在半截状态）。
     · ③ **拖拽排序**：编辑态把「采集趋势」拖到「问答趋势」前面 —— 拖的过程中卡片
       **就地换位**（不是拖影），松手后写库；刷新页面顺序应记住。⛔ 非编辑态拖不动。
     · ④ **刷新/换屏一致**：同一空间换台机器打开，顺序与尺寸**一样**（这是空间级配置，
       ⛔ 不是本机 localStorage）。没配过的空间 = 默认四块（地图通栏 + 运行数字 +
       问答趋势 + 采集趋势）。
     · ⑤ **数字卡放大/返回**：点「今日问答」卡 → 整屏变成问答趋势大图、卡片右上变
       「← 返回布局」；返回后布局与之前**一字不差**（放大是临时的，⛔ 不写库）。
       采集 / 提取 / 智能体三张同样要能放大到对应图（智能体 = 未完成原因）。
       编辑态下点数字卡**不应**放大（避免与拖拽打架）。
     · ⑥ **四态不撒谎**：换个没开提取的空间加「提取状态」组件 ⇒ 卡里应写原因
       （未开通 / 无权查看 / 取数失败）而不是一排 0。
     · ② 里的尺寸档现在是**五档**：小 / 中 / 大 / **主图**（半宽三行高）/ 通栏。
     · 机器已验：`pytest tests/test_portal_templates_compile.py tests/test_bigscreen_stats.py`
       **83 passed**；变异 M15~M17（后端三条）、M27~M31（前端五条）与 M32~M34
       （geoIndex 绑回、主图退回通栏、默认尺寸与前端兜底漂移）逐条如期红并逐字节还原。
     · ⚠️ 未验：地图真实色块在网格里被缩小后 label 是否还读得清；TV/触屏上的拖拽手感。

421. 🆕 **F-1 第 3/4 刀的两处**（2026-11-07，`.vue` 改了 ⇒ 已 `npm run build`，
     产物已入库；硬刷新即可）——
     · ① **定时计划删除多了「删除中…」**：报告屏 → 调度 tab → 任取一条计划，
       第一下变「再点一次确认删除」，**第二下**之后按钮应立刻变「删除中…」并**灰掉**，
       成功后才整行消失。看三件事：字有没有换、按钮有没有灰、慢网时连点两下会不会
       冒出第二条 DELETE 的失败提示（⛔ 这条**必须**在网络慢的环境看，本机可能快到看不见）。
     · ② **运行记录表整节搬了家**（`components/ReportRunsTable.vue`）：屏上应当
       **一个像素都不变** —— 时间/触发/模板/状态/缺口/谁/明细七列、点行展开审计、
       下载链接、三态文案（读取中 / 读取失败+重试 / 还没有运行记录）。这条是
       纯核对"搬家没搬坏"，任何差异都算回归。
     · ③ **定期计划表搬了家**（`components/ReportPlansTable.vue`）：同样是像素级核对 ——
       四张统计卡（总数 / 运行中 / 已停用 / 上次失败）、七列表头、点行展开（收件人 /
       创建者 / 上次跑 / 失败原因 / 槽位绑定 / 视觉 / 封面 / 格式 / 结构 / 文风）、
       操作列五颗键（跑一次 / 停用启用 / 编辑 / 复制 / 删除）都要和改之前**完全一样**；
       点按钮时**不应该**顺手展开行（`@click.stop`）。
     · ⑤ **指标预览弹窗搬了家**（`components/ReportPreviewDialog.vue`，**唯一带运行时风险的一块**）：
       向导里点开任一指标预览 → 切到「图表预览」应能正常出图（不是一条缝、不报错）；
       **连换三次图型**（柱/折/饼）每张都完整、控制台没有 "init on disposed instance" 一类警告；
       关掉弹窗再打开另一条 → 旧图不残留、新图尺寸正常；再切「表格视图」→ 图消失但表出来；
       四个 Tab 的文案与三态（跑通 / 跑不通横幅 / 未脱敏那句话）与搬家前完全一致。
       ⛔ 这块的图表生命周期**没有任何自动判据**，只能目验。
     · ④ **右栏操作条搬了家**（`components/ReportActionsBar.vue`）：四项核对 ——
       ① 底部那条横跨整个右栏、浅深两套下都**不透明**（下面的输入框不许透上来）；
       ② 滚动右栏内容时它**不动**，且与内容之间始终留一段空白（⛔ 不压在卡片上）；
       ③ 左侧药丸三档颜色（绿勾 / 黄警示 / 红警示）与字仍由校验结果驱动；
       ④ 「先试一次 / 预览（不发信）/ 取消编辑 / 保存为定期计划」四颗的分工与置灰时机没变。

420. 🆕 **样式基准收口那一刀（F-1 第 1 刀）的 4 处像素变化**（2026-11-07，
     纯 `static/css/agent.css` ⇒ **不用 build、不用重建镜像**，硬刷新即可）——
     · 起因：`test_agent_css_scale.py` 在 HEAD 上是 6 条红（闸门已停止工作），收口时
       顺手改了共享壳里 11 条越界声明。**下面四处视觉会变**，其余全是等价替换：
       ① 侧栏徽标 `.nav-badge`（导航项右上角那颗红底数字）：10px → **11px**，
          垂直居中从 `line-height:16px` 改成 `inline-flex` ⇒ 数字会**略微变大**，
          位置应在 16px 方框正中（看有没有偏上/偏下、有没有被裁）；
       ② 「新」标 `.fl-new`：10px → **11px**、圆角 3px → 4px ⇒ 略大一点；
       ③ **三个弹窗的圆角**（审核 `.rpt-aud` / 指标预览 `.rpt-pv` / 导出配置 `.rpt-exp`）：
          前两个 10px → 12px，第三个**原本是直角**（`var(--radius-md)` 这个 token
          全仓从未定义过 ⇒ 整条声明失效）⇒ 现在三个一致；
       ④ 附件 chip / 附件行 / 采集错误的 `gap` 5px→4px、6px→6px（后者无变化）。
     · 🔴 另外三处**应该看得见但不该变样**（是修 bug，不是改视觉）：
       `.rpt-aud-warn` 与 `.rpt-pv-warn` 的**警告文案颜色**以前根本没生效（继承正文色），
       现在应为琥珀深字 —— 深色主题下也要能读（走 `--c-warning-text`）。
     · 机器已验：`tests/test_agent_css_scale.py` **21 passed**（原 6 failed/12 passed），
       新增变异 B20~B26 逐条如期红。

419. 🆕 **导出报告的 docx 文字层级（F-3）**（2026-11-07，纯后端 `utils/doc_export.py`
     ⇒ **不用重建镜像**，但**要重启 :8000** 才会用新代码出下一份）——
     · 改的是 `brief`/`official` 两档的**标题层级与段距**：之前 H1/H2/H3 全是 16pt、
       段前段后全 0（标题贴着正文）；现在 official 保持公文三号但加粗 + 段前 24/12/12，
       brief 给 20/16/14；标题与表题 `keep_with_next`，长表跨页重复表头。
     · 机器已验：`tests/test_report_layout.py` 5 条新判据 + 变异 L2~L6 逐条如期红。
     · ⚠️ 未验（**Word / WPS 里看**，不是浏览器）：
       ① 随便选一份 `layout=official` 的模板导出一份 docx —— 每章标题前应有明显留白，
          且「一、」比「（一）」重；
       ② `layout=brief` 的模板（经营周报）三级标题应肉眼可分（20 / 16 / 14）；
       ③ 表格跨页后**第二页第一行仍是表头**（拿一份长表试）；
       ④ 一页末尾的标题不会孤零零留在页底（`keep_with_next`）；
       ⑤ `plain` 档（数据质量巡检）与改之前**一模一样**（这是刻意的）。
     · 🔴 未做（如实）：PDF 侧一点没变（见 `docs/report-presentation-layer.md`）。
       目录 / 章节分页 / KPI 色块**已落**，见下面 #422。

424. 🆕 **全局大屏：一屏（地图主角 + 4 个数字 + 页脚）**（2026-11-07，`static/bigscreen.html`
     手写页，无构建；**后端没动** ⇒ 不用重启 :8000，硬刷新即可）——
     · 三条要对着真屏看：
       ① **一屏放得下，没有轮播**：页头右边**没有**「轮播 / 每页秒数」控件。
          页头状态药丸：全正常 = 绿点「运行正常」；有异常 = 黄点「N 项待处理：…」；
          取数失败 = 「状态未知」。地图卡占满主区，右栏 4 个数字 + 最近通知，底部一行页脚。
       ② **受害人分布就在主屏里**：标题「杭州市 · 受害人地域分布」右侧两组药丸
          （按人数 / 按金额 / 按人均 × 7/30/90 天/全部）。点「按金额」⇒ **地图色阶与每个
          区县标签上的数值同时变**，合计行「涉案金额」那格变蓝；点「30 天」⇒ 合计与地图
          一起按近 30 天重算（真取数，不是前端藏数）。地图上每个区县名下面应直接有数字。
       ③ **四态不撒谎**：换个没开采集的空间，或让接口 401 ⇒ 地图区与 4 个数字都显示
          「—」+ 原因（未开通 / 无权查看 / 取数失败），⛔ 绝不出现 0；合计行三格同样「—」。
     · 机器已验：`pytest tests/test_portal_templates_compile.py` 68 passed；
       变异 M18~M26（含「合计行画成 0」「地图绑到已不存在的 geo 视图」）逐条如期红。
       **真机一次都没用登录态看过** —— 匿名只能验结构：1600×900 与 1000×900 无横向溢出、
       无 pageerror；页头两态灯、地图卡（原因文案）、右栏 4 数字（加载中…）、页脚三项都在。
     · ⚠️ 四个已知观感点（看了再决定要不要调）：
       · 金额/人均用**开方**压色阶；tooltip 显示原值 ——「颜色差不多但数字差很多」是预期内。
       · 「按人均」且区县人数为 0 ⇒ 标签只写区县名（人均未知 ≠ 0 元）。
       · 地图标签是 `区县名\n数值`，小区县可能挤 —— 投屏真机上看一眼再决定缩字号/只显名。
       · 窄屏 ≤1180px：地图卡固定 420px 高，右栏落到下方（4 数字 2×2 + 通知）。

422. 🆕 **导出报告的目录 / 章节分页 / KPI 色块（F-3 第二批）**（2026-11-07，纯后端
     `utils/doc_export.py` + `utils/doc_theme.py` ⇒ **不用重建镜像**，**要重启 :8000**）——
     · 改的是 `brief` / `official` 两档（`plain` 一个字节没动）：
       ① **目录**：标题 ≥ 3 条时，封面之后多一页「目　录」；正文标题前 ✓
          🔴 **必须在 Word/WPS 里看这一条**：打开文档时会自动更新域，目录应列出
          各项与**真实页码**。若只看到「（目录尚未生成：在 Word 里右键此处…）」
          这行占位字，说明打开的软件没有执行 `w:updateFields` —— 手动右键 →「更新域」
          应立刻出条目；出了条目仍对不上页码，才算缺陷。
       ② **章节分页**：每个「一、」「二、」另起一页；**第一章之前不多一张空白页**
          （封面/目录已经分过页）。
       ③ **KPI 色块**：章节里有 2 个以上单值指标（如「案件总数：128 起」）时，
          它们应排成一排**浅色块**（小字标签 + 大字值），而不是三行缩进段落；
          底色是主题色向白混 12%，深蓝主题下应是很浅的蓝。
     · 机器已验：`tests/test_report_layout.py` +7 条判据、变异 **L7~L12** 逐条如期红；
       相邻五份导出用例 274 passed。
     · ⚠️ 看一眼就够的三件事：目录页只占一页且不吞掉第一章标题；色块里**没有**
       「（该口径下没有数据）」这种话（有 ⇒ 是缺口被错装成了指标）；`plain` 档
       （数据质量巡检模板）导出后与改之前**逐字一致**。

423. 🆕 **PDF 出口 / 长图出口 / 邮件带 PDF（F-4 三条）**（2026-11-07，
     `utils/doc_export.py` + `report/{runner,delivery}.py` + `utils/email_scheduler.py`
     ⇒ **要重启 :8000**；PDF/长图那条**还要部署里有 chromium**，否则 PDF 静默回落
     PyMuPDF Story、长图直接报「缺 playwright」）——
     · 三条各验一句：
       ① **长图**：报告屏导出选「长图（.png，群转发）」⇒ 下载到**一张很高**的 PNG，
          标题/正文/表格/图表全在里面；手机相册里放大不糊。⛔ 不是一叠小图、
          ⛔ 不是后缀 .png 的表格。
       ② **PDF**：同一份导出选 PDF ⇒ 标题、二级标题左侧竖线、表头浅底、
          **页脚「第 X 页 / 共 Y 页」**都对（页脚那行是浏览器打的；**没有页号**
          ⇒ 这台部署回落到了 Story 那条老路）。
       ③ **邮件带 PDF**：定时计划**配了收件人**跑一次 ⇒ 邮件里**两份附件**
          （原件 + 同名 .pdf），正文有一句「另附 PDF 版」。没生成成功时正文写
          「PDF 版没生成：…」而不是照样写「另附」。
     · 机器已验：`tests/test_doc_export.py` +2 用例 / 变异 **D3、D4**；
       `tests/test_report_schedule.py` +3 用例 / 变异 **F4-1、F4-2**（逐条如期红）。
     · ⚠️ **镜像侧没验**：`ENABLE_PLAYWRIGHT=1` 重建后要确认 ①`fc-list :lang=zh`
       非空 ②导出的中文 PDF **不是豆腐块**（缺字体时浏览器不报错，只是画不出来）。
     · ⚠️ `pdf_copy` 在 runner 里那段只有**接线**被判据钉住，没有端到端用例。

418. 🆕 **全局运行大屏第三屏「受害人地域分布」（`?view=geo`）**（2026-11-07，
     `static/bigscreen.html` 手写页 + 新后端端点 ⇒ **必须先重启 :8000**，再硬刷新）——
     · 形态：页头第三个切换键；左「杭州市 13 个区县」ECharts `map`（`visualMap` 色阶）
       + 「有人」区县上的 `effectScatter` 涟漪点；右三颗 KPI（人数 / 金额 / 有数据区县数）
       + 区县 Top8 条形榜 + 底部「未归入任何区县：N 人」那条提示。
     · 🔴 这块的**口径**要在真屏上看一眼：地图只画地址匹配到区县的人，匹配不上的
       单列在右下那条 —— ⛔ 别把它当成装饰删掉，删了地图就"看起来覆盖全市"。
     · 端点：`GET /api/v1/stats/bigscreen/geo`（`api/routes_crud_stats.py`），
       纯函数 `utils/victim_geo.py`；机器已验 = `tests/test_victim_geo.py` 15 条 +
       模板编译闸门 4 条新接线（变异 M20~M23 逐条如期红）。
     · ⚠️ 未验（真浏览器）：
       ① `?view=geo` 直投能进第三屏，页头标题/副标题跟着变（不该还写「全局运行大屏」）；
       ② 地图真的画出来（业务库有 `case_victim` 时）—— 这片**没装包 / 业务库没表**
          时应显示 `地图包 3301 没有安装` / `业务库没有 case_victim.address…` 的文案，
          ⛔ **不是空地图、也不是 0 人**；
       ③ 涟漪点在区县里、颜色与色阶对得上（`visualMap` 只染色块：点不该被染）；
       ④ 金额列（`loss_money`）与地址列（`address`）被列级权限裁掉的角色 ⇒ 整屏 `denied`；
       ⑤ 15s 轮询 / 30s 自动刷新 / 手动刷新时数字变化是**过渡**不是整图闪；
       ⑥ 深色下地图底（`#0f1b2d`）与卡底（`#111c2e`）可辨、区名标签不糊在大色块上；
       ⑦ 窄屏 ≤1180px 时地图在上、榜单在下（不挤成一条缝）。

417. 🆕 **「产出文件的工具」收成一张表：`file_export` + `report_generate`**（2026-11-06，
     纯前端 `ChatView.vue` + build 产物已入库 ⇒ 无需重启 :8000，硬刷新即可）——
     · 起因：补 416 时我说「对话里只调 `report_generate` 也不刷角标」，用户回「可是我在
       对话里让模型调 `report_generate` 出报告，文件页会有角标出现啊」。复核后**两边都对**：
       `filesUnread` 只有一个写点 `syncFilesUnread()`（`stores/app.js`），对话屏的入口
       只有 `trackExportGate` 与 `HANDLERS.tool_result` 两处，判据都是字面量
       `tool === 'file_export'` ⇒ 纯 `report_generate` 那一轮确实不刷；而用户看到的角标
       来自**同一轮里的 `file_export`**（本地库实测 24 轮：`file_export` 16 次、
       `report_generate` 0 次 —— 「让它出报告」实际走的就是导出工具），或来自**刷新页面**
       （冷启动 `seed:true` 会把服务端列表里比水位新的全数一遍）。
     · 改法：`ChatView.vue` 新增 `FILE_TOOLS = ['file_export', 'report_generate']` +
       `isFileTool()`，`trackExportGate`（待决行）与 `HANDLERS.tool_result`（兜底帧）
       两处共用它 —— 🔴 判据**必须同一个函数**：各写一份的结果是改一处、另一处静默不跟。
       `report_generate` 落的是**同一个**附件存储（`agent/tools.py::_report_generate`
       最后就交给 `_file_export`），对「文件」屏它与导出是同一件事。
     · 机器已验：`node checks/run_all.js` **27 份全绿 · 1935 条**（`filesview_struct_check`
       103→104，新增 Ⓥ27；四处计数已同步）；变异 **V16**（不判工具名）/ **V28**（丢了
       「刚生成」标记）/ **V31**（表里漏掉 `report_generate`）/ **V32**（待决行退回字面量）
       逐条如期红，还原后复跑全绿；`npm run build` 通过。
     · ⚠️ 未验（真浏览器）：① 在对话里让它**只**调 `report_generate`（不导出）出一份报告，
       完成后左侧「文件」上应出现角标，且**不用刷新**；② 同样的形状走「批准」那条路
       （`trackExportGate`）也要出现；③ 生成失败时角标不动（`evt.ok` 那半句）。

416. 🆕 **报告屏生成的文件现在会让「文件」角标 +N**（2026-11-06，纯前端 `app.js` +
     build 产物已入库 ⇒ 无需重启 :8000，硬刷新即可）——
     · 用户问：「我在调度主页生成的文件，在文件窗口会显示数量的角标；但在报告页面生成的
       没有角标」。查因：报告产物**就是附件**（`report/runner.py:463` 用
       `AgentAttachmentStore(tenant, username, "定期报告"会话)` 落盘，与 `file_export`
       同一个存储、同一个「文件」列表），差的只是**前端那一跳**：
       `filesUnread` 只在三条路上重算 —— 冷启动 seed、`ChatView` 的 `file_export`
       结果帧、`trackExportGate`（批准后轮询到终态）；报告屏三条生成入口
       （立即生成 / 自由生成真出件 / 计划立即运行）一条都没碰它。
     · 改法：`stores/app.js` 新增收口 `noteReportSaved(out)` —— **只在 `out.ok` 时**
       调 `syncFilesUnread()`（服务端 `ok=false` = 导出失败 / 没能归档 ⇒ 本来没有新行；
       重算自然回到旧数，⛔ 不本地 `+1`）。三个入口统一调它。
     · 机器已验：`node checks/run_all.js` **27 份全绿 · 1934 条**（`filesview_struct_check`
       101→103，四处计数已同步）；变异 **S12**（自由生成漏调）/ **S13**（就地
       `filesUnread.value++`）逐条如期红；`npm run build` 通过。
     · ⚠️ 未验（真浏览器）：① 在报告屏点「先试一次」，成功后在左侧「文件」上出现角标
       （数字 = 本轮新文件数）；② 进「文件」屏后角标清零，且刚生成那份带「新」标记；
       ③ 自由生成真出件、计划「立即运行」两条路各验一次；④ 生成失败（如格式不支持）
       时角标**不动**（S13 守的就是这条）。

415. 🆕 **审批卡说清「这一次会生成什么」（治「问一次出两份」）**（2026-11-06，
     `.py` + `.vue` ⇒ **需要重启 :8000** + `npm run build` 产物已入库，浏览器要硬刷新）——
     · 用户报障：「我现在问问题，让她输出报告，然后每次都输出两份」。
       查 `agent_turns.trace`（会话 `42dd1d344373` 两条任务）：模型先导一版，随后又
       `sql_query` 一次、再导一版；两次 `file_export` 的 `attempts` 都是 1（不是重复执行），
       是**两次真的调用**，而 `file_export` 按设计**从不覆盖** ⇒ 对话里两份文件。
     · 改法两件：
       ① **审批卡说清后果**（`components/TaskCard.vue`）：标题下多一行「将生成：
          `<标题>.<格式>`」；本轮已批过时接着说「本轮已生成 N 份，这将是第 N+1 份，
          之前的不覆盖」，首次则说「这是本轮第 1 份……不覆盖已有的」。
          份数来自服务端新派生位 `pending_decisions[].prior_approved`
          （`task_store.approved_tool_counts`：按任务 + 工具计**已批准**次数，
          `rejected` 不算；读失败回落 `{}` ⇒ 退回"第 1 份"那档）。
       ② **工具说明加纪律**（`agent/tools.py` 的 `FILE_EXPORT` / `REPORT_GENERATE`）：
          同一轮只在定稿时导一次；导前核对正文数字与图表 `series`（≤4 且逐字等于最近
          一次查询的列名）；缺数是正常结果、不必为此重生成。
     · 机器已验：`pytest tests/test_agent_approval.py` 新增 `test_get_task_sends_prior_approved_counts`
       （批准 1 + 拒绝 1 ⇒ 待决行 `prior_approved == 1`）；变异 **A2**（不送该键）/
       **A3**（被拒的也算进已生成）逐条如期红；`node checks/run_all.js` **27 份全绿 ·
       1932 条**（`taskcard_replayable_check` 27→40、`taskcard_render_smoke_check` 6→9，
       四处合计已同步；变异 8→11 / 4→6，`M9~M11` / `M5~M6` 逐条如期红）。
     · ⚠️ 未验（真浏览器）：① 真发起一次「导出一份 Word」，确认审批卡上「将生成：
       <标题>.docx」与文件名一致；② 批准后再让它改一版并要求重导，确认第二张卡写
       「本轮已生成 1 份，这将是第 2 份」；③ 非导出类工具（如 `sql_query` 不会弹卡，
       以 `crawl_run` 为例）的审批卡上**没有**这一行（阴性对照）；
       ④ 深色主题下 `.tk-meta` 那行的对比度（与 `.tk-dim` 同一对色）。

414. 🆕 **平台配置 › 智能调度 › 新增「报告链」子弹（6 档预算 + 升级 report_generate 超时可写）**
     （2026-11-06，`.py` ⇒ **需要重启 :8000**；前端无改动、无需 build）——
     · 用户中心 › 平台配置 › 智能调度 下新增子分组 **报告链**（共 7 行，含既有的
       `agent_report_narrative_tools`）：`agent_chart_render_timeout` / `_total_budget` /
       `agent_report_narrative_timeout` / `_enrich_seconds` / `_enrich_rounds` /
       `agent_report_planner_timeout`。全部 `hot` + 可写（读点在调用时逐次现读）。
       顺带把 `agent_tool_report_timeout` 从 unverified 升成 hot + 可写（读点在
       `agent/tools.py` 每次生成时）。
     · 机器已验：注册表 + 四个读点用例 **221 passed**；变异 SR1/SR2/CR6/CR7/E10/E11/N1/FP1
       逐条如期红；`config.py` 字段计数注释 233→239；子分组计数 运行预算 10 /
       工具与超时 12 / 保留 3 / 任务与心跳 8 / **报告链 7**。
     · ⚠️ 未验（真浏览器）：① 重启后「报告链」这张卡是否正常渲染（7 行、desc 不被截半）；
       ② 改一个值后 PATCH 是否 200、回显是否变成新值、且**不提示重启**；
       ③ 把 `agent_chart_render_timeout` 调到 2 秒，导一份带图的报告，确认图降级为源码块
       且原因写作「图表渲染超时」—— 证明平台档真的被读到了（否则就是假 hot）。

413. 🆕 **报告屏底栏三档状态 + 保存回执带「下次运行」**（2026-11-06，`.vue` + `agent.css` + build 产物已入库，
     无需重启 :8000，但要硬刷新）——
     · 借自原型 `docs/报告模块配置页优化原型`（`.actionbar` 的 `.warntext` / `.warntext.ok`）：
       底栏药丸从「灰 / 红」两档补成**红 / 黄 / 绿**三档 ——
       红 = 结构不合法或没设周期（会打回保存）；黄 = 必选槽位空着（**合法**，但保存要连点两次、
       报告里那几节标「缺数据」）；绿 = 现在就能存，并带一句「保存后按周期自动运行」。
       🔴 黄档刻意不并进红档 —— `checkItems` 的设计注释写明"留空是合法状态，⛔ 跟阻断项一样亮红"。
     · 保存成功后的页内回执追加「，下次运行 <服务端 next_fire_at>」（原型 toast 的句式；
       ⛔ 前端不推 cron —— 推错一次就是"写着周一 9:00、实际跑的是别的点"，而这种错不报错）。
     · 机器已验：`node checks/run_all.js` **27 份全绿 · 1916 条**（`reports_struct_check` 436→438，
       `EXPECTED` 已同步；`README.md:8` / `ci.yml:97` / `run_all.js:8` 三处合计也改成 1916）；
       变异 **AB4**（三档并回两档）/ **AB5**（绿档丢底）/ **AB6**（回执丢下次运行）逐条如期红；
       `AB1` 随图标表达式更新后仍红；顺手修了三条**本来就过期**的锚点（RA4 / RU3 / BC5，原文已变），
       全量预检 380/380 恰好命中 1 次。`npm run build` 通过（产物写回 `src/octoever/static/agent-dist/`）。
     · ⚠️ 未验（真浏览器）：① 三档在浅/深两套主题下底、字、图标是否成套（尤其绿档
       `--c-success-text` 深色是 `#6ee7b7`，落在深色 `success-light` 底上的对比度）；
       ② 必选槽空着时是否真出现黄档、绑上后是否转绿；③ 回执里的 `next_fire_at` 按服务端
       `_next_fire_at` 契约是 `YYYY-MM-DD HH:MM`（本地时区），浏览器里确认一次就行。

412. 🆕 **脱敏误判：中文分类列被整列掩码（`region` → `杭州市****`）+ 列级「不脱敏」豁免**
     （2026-11-06，`.py` ⇒ **需要重启 :8000**；门户 `app.js` 改了 ⇒ 硬刷新）——
     · 用户问：「为啥我去跑数据，对应区域列是掩码状态，如何控制的」。
       实测那条指标（`SUBSTRING(address,1,9) AS region`）：`auto_detect`
       把 `region` 判成 **地址**，整列变成 `杭州市****` —— 20 个不同区县全塌成同一个字符串。
       更宽的同族误伤：`["西湖区","盗窃","案件编号A1"]` ⇒ `["西*区","盗*","案件编****"]`。
     · 🔴 根因（`utils/data_masking.py::auto_detect`）：自动检测有「列名关键词」和
       「**取值正则**」两条判据，后者对「姓名」「地址」太宽 ——
       `^[一-龥]{2,4}$`（任何 2~4 个汉字算人名）、`^[一-龥].{4,}`（任何 ≥5 字汉字串算地址）。
       中文业务库里只要出现文本分类列，几乎必然命中。
     · 改法三件：
       ① **纯值判定只留给强格式规则**（`VALUE_ONLY_RULES` = 手机号/身份证/邮箱/银行卡）；
          「姓名」「地址」只认**列名**（`name/姓名/owner`、`address/addr/地址/住址`）；
       ② 🆕 **列级豁免**：`masking.json` 支持 `rule:"none"` ⇒ 该列**跳过自动检测**；
          🔴 只跳自动检测，**不跳过分级闸门**（该列若被定级且角色低于阈值，照样脱敏）；
          豁免列不进审计的 `rules`（它不是一条脱敏规则）；
       ③ 规则名**校验**：`POST /masking/config` 只接受已知规则名 / `none` / 空串，
          其余 400 —— 以前拼错会静默存下，审计写着「配了」而一个字节都没改。
     · 入口：门户「脱敏与分级」弹层（`static/js/app.js` 的 `masking-modal`）规则下拉
       新增「不脱敏」，帮助行同步写明「只跳过自动检测 / 分级闸门照样生效」。
     · **副作用（正是用户要的）**：`region` 不再被自动脱敏 ⇒ 报告取数（`/metrics/query`
       强制脱敏）把真实区县名交给渲染器。实测：真数据 20 行经 `apply_with_report(role_level=1)`
       后 `masked=[]`，再 `render_chart_png` ⇒ **乡镇级地图画出 240104 字节**。
     · 机器已验：`tests/test_data_masking.py` **24 通过**（新增 7 条：收紧 3 + 豁免 3 + API 2）；
       变异 **MD1~MD4** 逐条如期红（还原后复跑全绿）；门户模板
       `tests/test_portal_templates_compile.py` **68 通过**；`node --check app.js` 通过；
       连带 `test_data_levels` / `test_level_policy` / `test_audit_sensitive_hits` /
       `test_sample_governance` / `test_alerts_data` / `test_datasource_catalog` **121 通过**。
     · ⚠️ 未验（真浏览器）：① 规则下拉选「不脱敏」→ 保存 → 重开弹层是否回填「不脱敏」；
       ② 选完后查询屏/报告取数里该列是否真的恢复原值；③ 深色主题下新增那个选项的可读性。

411. 🆕 **画不出图时，按「指标真实返回的列」补图**（2026-11-05，前端 `.vue` + build，
     **需要硬刷新**；🆕 同日第二轮改了一处 `.py`（`chart_spec.build_option`）⇒ **需要重启 :8000**）——
     · 用户贴出两条红色诉求：「我觉得这两段提示文字是不是可以用红色显示，然后我需要的不只是
       提示，最好是能基于拿到的数据、或者取出的列，让用户进行选择对应可分组的列呢？？
       是不是更为合理，在不改变业务sql的前提下」。
     · 两处改动：
       ① 「这个槽位画不出图：…」改 `class="rpt-hint rpt-hint-bad"` ⇒
          `color: var(--c-danger-text)`（⛔ 不再用 muted 灰字；⛔ 也没加 `--c-danger-light`
          底色：同一行里已经有 `.warn` / `.rpt-bind-miss` 两种底色，三块彩色挨在一起会抢走
          真正"取不到数"的那条）；
       ② 槽位行下加 `.rpt-colpick`：一颗「取一次数据，看看能按哪一列画」+ 两个下拉
          （分类列 → `x`、数值列 → `series[0]`）。
     · 🔴🔴 **红线：不改业务 SQL**。做法是把已取回的列**映射成图的轴** ——
       写计划级 `slot_charts` 的对象值 `{type, x, series:[y], auto:false}`（`type` 取生效
       图型，没声明时给 `bar`；地图还要 `map` 包键）。运行时 `runner.render_chart_png` →
       `build_option` 直接用这几列，SQL 一个字节都不动。
     · 🔴 列从哪来：**真跑一次** `POST /api/v1/metrics/query`（与报告取数同一条实现，
       RLS / 脱敏 / 成本闸 / 缓存都在），`columns` 就是答案 —— ⛔ 前端不自己猜"按名字像不像
       区域列"。**只有用户点了按钮才跑**（不点不花钱）；结果按槽位缓存在 `slotSample`。
     · 🔴 判定三处都不许省：`executed === false` 必须显示为错误（「没跑起来」≠「跑出 0 行」）；
       `x === y` 直接不落（同一列既当分类又当数值 ⇒ 不是一张图）；落库时
       `Object.assign({}, planCharts.value, …)` 合并旧键（整块替换会静默抹掉别的槽位已配的图）。
     · 控件只在「会画图 + 恰好 1 个指标 + 还没有生效分组列」的槽位出现；「只出表」的槽位
       一个字都不显示。选好列后红字自动消失；`setPlanSlotKindOf` / `setPlanSlotMapOf`
       换图型/地图包时**保留**已选的列。
     · 机器已验：`node checks/reports_struct_check.js` 429 → **436** 条全绿；
       新增 8 条变异 `COL1`~`COL8` **逐条如期红**（`--only COL`，还原后复跑全绿）；
       27 份检查合计 1914 条全绿；`npm run build` 通过（产物已重建）。
     · 🆕 **同日第二轮（用户报障，`.py` ⇒ 需要重启 :8000）**：「为啥在图表这边选中了地图，
       但是报错：图表没画出来的槽位：核心指标 — 图表渲染出错（KeyError）；分项指标 —
       结果集里没有可作横轴的分类列（实际列名：`metric_value`）」。
       ① 🔴 **KeyError 根因**：计划级显式列映射（`slot_charts` 的对象值）只过
          `report/spec.py::_clean_slot_chart`，它校验 `x`/`series`/`type` 但**不补**
          `title` / `unit`（补这两个空串的只有 `parse_spec` / `derive_spec`）⇒
          `utils/chart_spec.py::build_option` 里那句 `if spec["title"]:` 直接抛。
          偏偏 `auto:false`（有显式列）**跳过** `derive_spec` —— 那是唯一会补键的路。
          改法：`build_option` 开头归一这两个可选键（`str(spec.get(...) or "")`），
          ⛔ 不要求调用方必须造出完整 spec。复现：`apply_override` 一份 data_overview +
          `slot_charts={"总览.核心指标": {type:map, map:3301, x:区域, series:[人数],
          auto:false}}` ⇒ 改前 `KeyError: 'title'`，改后真渲出一张地图（110262 字节）。
          判据：新增 `tests/test_chart_spec.py::test_explicit_column_spec_without_title_
          or_unit_still_renders`（本文件 86 通过）；变异 **CT1** 如期红。
       ② 「结果集里没有可作横轴的分类列（实际列名：`metric_value`）」**不是 bug**：
          那条指标取数只回了 1 列（一个总数），没有可当轴的分组列。要出图只有两条路：
          用「分组列」下拉（前提是指标登记了 `group_columns`，会进 GROUP BY），或改指标
          口径让它返回一列分类。屏上现在会说清（红字 + 取数后的「这次取数没有返回可分组的
          列（只有数值列）」）。
       ③ 文案收紧：SQL 型指标那句从「选一列当轴就能画」改成「有一列分类就能选它当轴画
          出来」—— ⛔ 不承诺"一定画得出"（用户报的正是提示没兑现）。
     · ⚠️ 未验（真浏览器）：
       ① SQL 型指标点「取一次数据」后，下拉里的列名与「（数值）/（分类）」标注是否对得上
          （聚合列在返回里是数值、区域列是文本 —— 判据是"样例里有没有非数字值"，全是空值
          的列会被判成分类列）；
       ② 选好两列后**真生成一份报告**，槽位里是否真按所选画出来（后端显式列路径
          `_clean_slot_chart` → `build_option` 此前只有单测覆盖；第二轮已用真地图包
          直接调 `render_chart_png` 渲出 110262 字节，⛔ 但没走完整 `build_report`）；
       ③ 地图槽位选「区域名列」后，列值（如「西湖区」）与地图包里的名字对不上时后端
          怎么降级 —— 是画不出来还是空白图，需实测；
       ④ 保存计划 → 重开 → 两个下拉是否回填到刚才的选择（`_normCharts` 带回 `x`/`series`/
          `auto:false` 已有结构断言，但这一条走的是新加的入口）；
       ⑤ `.rpt-hint-bad` 的红色在**深色主题**下的可读性（11px 小字 + `--c-danger-text`）；
       ⑥ 取数**失败**后「再试一次」真的能重来（`fetchSlotSample` 只在 `loading` 时早退）。
          造失败别靠断网：给一个 SQL 型指标配一条会 400 的口径更省事。

     · 🆕 **同日第三轮（用户报障「图表未能生成：图表渲染出错（TypeError）」，`.py` ⇒ 需要重启 :8000）**：
       ① 🔴 **根因**：`utils/chart_spec.py` 地图分支里「没有任何区域名能对上」那一句
          `dict.fromkeys(cats)[:10]` 对 **dict 切片** ⇒ 抛
          `TypeError: unhashable type: 'slice'`。这行恰恰是**报原因的那一行**，
          于是真实原因（一个区域名都对不上）被异常吞掉，用户只看到 TypeError。
          改法：`list(dict.fromkeys(cats))[:10]`。
       ② 🔴 **用户的列根本对不上包**：指标 SQL 是 `SUBSTRING(address,1,9) AS region`，
          实查 20 行值是 `杭州市滨江区长河街` / `杭州市临平区塘栖街` 这种
          「**区县全名 + 乡镇名前 3 字**」。地图包官方名只有「滨江区」「长河街道」⇒
          原实现全判「对不上」。
          改法（仍⛔ 不改业务 SQL、⛔ 不替用户聚合）：
          · 先剥**包自己声明的**省/市前缀（「浙江省杭州市」「杭州市」），剥完仍走唯一命中；
          · 末尾单字「街」并入后缀归一（截断的「…长河街」）；
          · 最后一步拆解：值以某区县**全名**开头 ⇒ 剥掉它，剩下按乡镇再归位
            （`长河街` → 长河 → 长河街道；唯一命中才归位，撞两个候选 ⇒ ambiguous 不画）。
          拆不出来（真·街道地址）时，红字原因里会补一句「其中 N 个值还带着街道…先把列
          聚合到区县再画」—— 说清是**粒度**问题，⛔ 不说成「选错了地图包」。
       ③ 用**真数据**（`get_executor` 跑用户那条 SQL，20 行）实渲：
          改前 `TypeError`，改后**乡镇级地图真画出来**（20 个乡镇/街道，
          `unmatched`/`ambiguous` 均为空，PNG **240104 字节**，肉眼确认区县名与乡镇名都标了）。
          同一份数据若走「对不上」分支，现在给出的是可读原因而不是异常。
       ④ 机器已验：`tests/test_chart_spec.py` **89 通过**；新增
          `test_map_build_strips_province_and_city_prefix` /
          `test_map_build_unmatched_reports_reason_instead_of_raising` /
          `test_map_build_decodes_truncated_address_into_town`；
          变异 **MA7~MA10** 逐条如期红（`--only MA7,MA8,MA9,MA10`，还原后复跑全绿）；
          连带 `test_report_theme.py` / `test_report_spec.py` /
          `test_report_preview_modal_b.py` **122 通过**。
       · ⚠️ 仍未验：整条 `build_report` 里这张地图槽位（本轮是**直接调
         `render_chart_png`**，没走完整出件）；以及前端「取一次数据 → 选 region → 地图」
         一次点完的端到端。

410. 🆕 **地图导出不再「五次成功一次」**（2026-11-05，`.py`，**需要重启 :8000**，
     无需硬刷新 —— 纯后端）——
     · 用户贴日志「`chart 渲染超时（6.0s），该图降级为代码块`」并问：「为啥一直超时啊，
       五次就成功了一次」。
     · 根因（实测，⛔ 不是猜的）：地图边界是 3.2MB（乡镇）+ 1.35MB（区县）的 GeoJSON，
       之前**当对象**交给 `page.evaluate` ⇒ Playwright 走 CDP 逐层序列化几万个嵌套数组，
       `registerMap` 单这一步 **2.72s + 1.46s**（M 系列 Mac 上），整张地图 **4.5~5.4s**，
       而单图预算是 6s ⇒ 2 核服务器上几乎每张都撞线。改传 `JSON.stringify` 后的
       **字符串**：**0.23s + 0.09s**，整图 **0.9~1.5s**；ECharts 内部自己 `JSON.parse`，
       画出来的 PNG 与改前**逐字节相同**（md5 `32dbe7817ff1a7cc18c4b260681081a9`，
       280477 字节，两版一致）。
     · 改法：
       ① `chart_render` 改调 `map_registry.get_pack_json()`（新增）—— 只取已序列化的两段；
       ② 序列化本身按**包键**缓存（两包 4.6MB，M 系列 127ms，服务器更慢；一次导出常有
          五六张地图片，⛔ 不能每张重算一遍）；
       ③ 🔴 `clear_cache()` **两份缓存一起清**（`_CACHE` + `_JSON_CACHE`）—— 只清一半
          就是「换了包还画旧边界」，且不报错。
       ⛔ 没有抬 `RENDER_TIMEOUT`（6s/10s 与 mermaid 的 8s/20s 共同压在 30s 工具超时上，
       改预算是掩盖问题、还会让整次导出更晚失败）。
     · 机器已验：真渲图（playwright + vendored echarts + `data/maps/hangzhou`）
       改前/改后逐张计时 + md5 比对；同一进程连画两张，md5 相同
       （`a7d47e59…`，201533 字节），第一张 1.87s（含冷启动）、第二张 0.70s；
       新增 `tests/test_chart_render.py`（用假 page 钉住"过 CDP 的是字符串"，
       CI 无 chromium 也能跑）；**CR1**（改回对象过 CDP）、**CR2**（缓存不跟
       `clear_cache()` 失效）两条变异**逐条如期红**；`test_chart_render.py` +
       `test_map_registry.py` 7 通过、`test_agent_file_export.py` 16 通过。
     · ⚠️ 未验（真机）：
       ① 用户服务器（2 核）上导出一份**含多张地图**的报告/文档，日志里是否不再出现那条
          6.0s 超时告警、图是否都是图而不是代码块；
       ② `data/maps/` 里换一个包（或改内容）后，下一次导出画的是**新**边界。
     · 🆕 **第二轮（同日 23:21 仍报超时）**：本机重启后（23:18 起进程）仍在 6.0s 超时，
       而同一台机器上实测同一张图只要 **0.8~2.2s**（新图/老图、多图/单图都量过）
       ⇒ 不是"图太重"，是**渲染后端自己坏了**。三处加固：
       ① 🔴🔴 `ensure_browser` 原来只判 `_browser is not None` —— chromium 崩了/被 OOM
          杀掉后，这个**死句柄**会一直返回来，之后每次 `new_page()` 都卡到超时，
          日志里只有一句「渲染超时」，看着像"图太重"。现在先 `is_connected()` 探活，
          断了就重建（`_launch()` 抽出来便于替换）；
       ② 🔴 超时被 `wait_for` 取消时，页面**还开着**（1800×960 canvas + 已注册的 4.6MB
          地图）。取消打断的是"等待"不是"关闭" ⇒ 每超时一次漏一页，漏几张后整个
          chromium 越来越慢（「五次就成功了一次」的另一种解释）。现在关闭放进独立 task +
          `shield`，取消不会连带打断它；关闭本身限 1.0s，⛔ 不会因为关得慢把已画好的图丢掉；
       ③ 🆕 逐阶段计时日志：成功时 `chart 渲染完成 map(193 点) 用时 0.83s（new_page=0.04s
          set_content=0.04s echarts_js=0.18s map_json=0.00s registerMap=0.33s setOption=0.14s
          raf=0.05s screenshot=0.13s）`；被取消时打「已完成 …」那一串 —— 下次再超时，
          一眼就能看出卡在哪一步（此前只有一句「超时（6.0s）」）。
       · 机器已验：`test_chart_render.py` 5 条通过（新增"超时取消后页面必须在后台关掉"
         "死句柄必须重建"两条）；**CR3/CR4** 两条变异逐条如期红；改完重跑端到端
         `render_all` 地图图，PNG md5 与改前一致（`9abfb105…`）。
       · ⚠️ 仍待真机：下一次超时后把那条「chart 渲染被取消…已完成 …」整行发出来 ——
         它决定下一步是抬预算还是继续治后端。
     · 🆕 **第三轮（用户：「RENDER_TIMEOUT 要不调大点」）**：
       ① 单图预算 **6.0 → 10.0s**（地图要 parse 4.6MB 边界 + 建 193 个多边形 + 每块标名，
          实测 0.8~2.2s，机器忙时翻倍 ⇒ 6s 离现实太近）；
       ② 🔴 但单图预算现在**受「剩下的总预算」封顶**（`budget = min(RENDER_TIMEOUT, left)`）：
          原来最后一张图可以从第 9.9s 开始再跑满 6s，这次抬到 10 之后不封顶就会把整次
          导出拖过 `file_export` 的 30s 工具超时 —— 那是「整个文件都没导出来」，
          比这张图降级糟得多；
       ③ ⛔ **没有**继续抬到 15~20：图 10s + Mermaid 20s = 30s 就是那条工具超时，
          再抬就是拿「图少一张」换「文件没了」；
       ④ 超时日志带上图型与点数（`chart 渲染超时（10.0s）… ：map(193 点)`）。
       · 机器已验：`test_chart_render.py` **6 条通过**（新增「单图不许越过总预算」），
         **CR5** 变异如期红（5/5）；重跑端到端 `render_all` 地图图仍 1.79s、PNG md5 不变。

409. 🆕 **「画不出图」说清缺哪一列，并当场让人选上**（2026-11-05，`.py` + `.vue`，
     **需要重启 :8000**（后端新增覆盖键）+ 硬刷新）——
     · 用户原话：「我是觉得这个前端的提示文字显示有问题啊…我之前的需求是说如果无法出图的话，
       需要说明原因啊。比如现在这个 sql 没有选择着色的列，那么就应该提示前端，并且前端
       是不是应该让其选择好呢」。旧提示只有一句「这个槽位只有一个指标、没有分组维度」，
       既说不清缺的是哪一列，也没有任何地方能补。
     · 改法：
       ① 提示按**生效图型**说（`KIND_DIM_NEEDS` + `effSlotKind`：地图=区域名列、
          热力图=两个分类列、折线=时间或分类列……）—— 🔴 必须走 `effSlotKind`，
          跟随模板时 `planSlotKindOf` 只答 `__inherit`，用它就还是那句万金油；
       ② 槽位行下多一颗「分组列」下拉（`.rpt-dimpick`，独占一行），选项 =
          **指标自己声明的 `group_columns`**（维度会进 GROUP BY，⛔ 不能拿整张表的列）；
          选完立刻走 `/reports/bindings/check` 复验；
       ③ 三种情形**不给**下拉、只如实说明：SQL 型指标（分组写在 SQL 里，带维度会 400）、
          散点（要两个数值列）、指标没登记可分组列；
       ④ 选中的列走**计划级** `slot_dims`（顶层键，**不带 `sections`**）⇒ 计划仍跟随
          出厂模板；后端 `_apply_slot_dims` 与结构里的槽位对象共用 `_clean_dimensions`
          那一份校验，未知槽位 / 坏粒度**保存即 400**；
       ⑤ 字典下发新增 `source_kind`（只为判"能不能加分组"，⛔ 仍不下发 `sql_text`）。
     · 机器已验：`test_report_spec.py` **102 通过**（新增 3 条 slot_dims 用例），
       新增 **SD1~SD3** 变异逐条如期红；顺手修好两条**早已失效的锚**
       （B3b-1 / B3b-2 的原文在 `slot_charts` 那批就变了 ⇒ 一直静默空跑），现在 5/5 红；
       `test_semantic_dictionary.py` **8 通过**（白名单加 `source_kind`）；
       结构检查 420 → **429**、变异 361 → **369**（DIM1~DIM7 逐条如期红）；
       27 份合计 **1907 全绿**；`npm run build` 产物 `index.zJJeJ1v1.js`。
     · ⚠️ 未验（真机）：
       ① 地图槽位选中一条**没有分组列声明**的指标时，提示那句「没有登记可分组列」是否
          足够让人知道去哪儿补（指标口径页）；② 选中一列后 `slotIssue` 的红字是否
          立刻更新、且不再与那行提示同时出现；③ 深色下 `.rpt-dimsel` 的轮廓是否看得清；
       ④ 换模板 / 删槽位 / 改槽位名之后，选过的分组列是否跟着走（不该留下 400 的旧键）。

408. 🆕 **地图把区域名带上**（2026-11-05，`.py`，**需要重启 :8000**，无需硬刷新 —— 纯后端）——
     · 用户问：「目前生成地图，可以把区县名带上吗？」（此前地图只在悬停时才显示区域名，
       导出的静态图上一个名字都没有）。
     · 改法（`utils/chart_spec.py` 的 map 分支，对话屏 / 报告 / 导出三条路共用这一份）：
       ① **区县级数据**：全部区县都标名字（没数据的也标 —— 否则那块灰是什么地方只能靠猜）；
       ② **乡镇级数据**：只标**有数据**的乡镇（一个市两三百个，全标会糊成一片），
          区县名挂到**区县叠层**上，说明这一片属于哪个区；
       ③ 叠层在乡镇级必须 `z=3` 抬到着色层之上 —— 否则乡镇图层把整城铺灰，
          区县名与区县边界全被盖住（只开 label 一个都看不见，真渲图确认过）；
       ④ 字色不靠描边救：底色从 `#e8f1fa` 跨到 `#1b4f7a`，深字在深底上糊、白字在浅底上糊
          ⇒ 数据区名字挂在**半透明白底**上；叠层的区县名**不挂白底**（会盖住下面的乡镇名，
          数据标签优先），细字 + 白描边。
     · 机器已验：真渲图（playwright + vendored echarts + `data/maps/hangzhou`）逐版对比过
       三种字色方案；`test_chart_spec.py` 新增判据（区县级全标 / 乡镇级只标有数据的 /
       叠层区县名 + `z=3` / 区县级叠层仍在底层），新增 **MA1~MA6** 六条变异**逐条如期红**，
       `test_chart_spec.py` **85 通过**。
     · ⚠️ 未验（真机）：
       ① 对话屏深色下白底标签是否仍读得出、且不如同屏其它卡片抢眼；
       ② 报告屏（浅色）与导出的 docx 里地图标签与图例/色标条不重叠；
       ③ 杭州这类城市核心区（上城/拱墅/西湖/滨江几个小区挤在一起）标签互相压字的程度
          是否可接受 —— 静态图没法靠悬停补救，若太挤要考虑只标有数据的区县。

407. 🆕 **槽位行下那条「画不出图」提示只陈述事实、不再推销对比图**（2026-11-05，`.vue`，
     **需要重启 :8000**（产物已重建）+ 硬刷新）——
     · 用户原话：「这个槽位没有分组维度：只有一个数，画不出图；再绑一个指标会按指标名做对比图。
       我也没有让他输出对比图啊，一直显示这段提示文本不合适吧」。
     · 改法：① 文案改成「这个槽位只有一个指标、没有分组维度：画不出图，报告里会按表格显示。」
       —— 只讲事实与降级结果，⛔ 不推销备选方案；② **输出是「只出表」的槽位一个字都不提示**
       （`slotWillChart()`：计划覆盖 → 模板槽位声明 → 缺省「表 + 图」，与 `builder.py` 的
       `want_chart = output != "table"` 同一条链）。
     · 机器已验：结构检查 419 → **420**（新增「只出表 ⇒ 不提示」一条）、变异 361 → **362**
       （OUT10 改成"文案又回去推销对比图"、OUT17「只出表照样提示」），两条**如期红**；
       27 份合计 **1898 全绿**；`npm run build` 产物 `index.BfQUsdTm.js` 已入库。
     · ⚠️ 未验（真机）：① 一个 1 指标、无分组维度的槽位，把「输出」拨到「只出表」后那行提示
       应立即消失、拨回「表 + 图」又出现；② 深色下这条灰提示与它相邻的「口径：…」两行分得清；
       ③ 窄屏（<1080px）下这条提示不把槽位行挤成两截。

406. 🆕 **智能调度主页面导出时，图表终于能画出图**（2026-11-05，`.py`，**需要重启 :8000**，
     **无需硬刷新** —— 纯后端）——
     · 用户报障：「两次导出都没能真正画出图来…… 第二次导出时我特意先执行了查询、立即再导出，
       结果依然如此 —— 这不是我漏做一步，而是当前部署下图表的取数/渲染环节没有生效」
       （导出的两份 docx 里 `chart` 围栏都按源码保留，提示「先查询再画图」）。
     · 根因不是 chromium、也不是"没先查询"：`file_export` 是 `needs_approval=True` ⇒
       **每一次导出都先暂停**，恢复时 ctx 由 `loop.ctx_from_snapshot` 重建，
       而 `_snapshot_payload` 把 `ctx.last_query` **整块剔掉了** ⇒ 导出侧永远拿到空 dict。
       主路径每次必挂，与"查没查"无关。
     · 修法：快照保留 `last_query`（写入侧已按 `MAX_POINTS`=200 行截过）；
       `query_results`（登记簿，10 条 × 200 行）**仍然剔除** —— 那是设计上接受的降级（J7/R8）。
     · 机器已验：`test_report_spec.py::test_snapshot_carries_last_query_but_never_the_result_registry`
       （反向断言，B1b-4 变异如期红）；`test_agent_file_export.py::test_export_draws_charts_after_the_approval_snapshot_round_trip`
       走「查一次 → 落快照 → 重建 ctx → 调工具」真实路径（F7 变异：把数据集换成 `{}` ⇒ 红）；
       `test_agent_file_export.py` + `test_report_spec.py` **110 通过**，
       `test_agent_resume.py` + `test_agent_approval.py` **54 通过**。
     · ⚠️ 未验（真机）：
       ① 重启后在**智能调度主页面**先查一次数、再让模型导出带 ```chart 围栏的文件，
          审批通过后 docx 里应真的有一张图（此前只有源码块）；
       ② 同一份文件里**同时**有 mermaid 与 chart 时两张图都在（各走各的渲染器）；
       ③ 不查数直接导出仍应如实说「没画出来 / 先查询再画图」（⛔ 别把降级也一起"修"成静默）；
       ④ 暂停 → 恢复**跨进程**（重启服务再点「继续」）后导出仍能画图 —— 本次只验了同进程重建。
     ⚠️ 无关的红：`tests/test_agent_pause.py::test_a_pause_keeps_the_partial_answer_and_the_same_return_shape`
     在 HEAD 就红（正常返回比暂停返回多一个 `charts` 键，属图表内联那批的债，本批未动）。

405. 🆕 **报告预览里「先查数、再指定画图用哪几列」**（2026-11-05，`.py` + `.vue` + `.css`，
     **需要重启 :8000**（`report/spec.py` 的 `_clean_slot_chart` 与 `_apply_slot_charts`、
     `runner.py` 的 `auto:false` 分支都动了），并硬刷新）——
     · 用户报障：「（图表未能生成：地图只能有 1 根数值列……而结果集里有 4 个）……
       能不能先去查询，然后让用户先去指定好对应的列；不能说是生成报告之后再去暴露问题吧」。
     · 做法：预览每个**单指标槽位**下面多一颗「指定画图用哪几列」；展开后有图型 / 横轴列 /
       数值列（复选框，按图型限 1~4 根）/ 热力图的第二分类列 / 地图包；
       点「用这些列重画」＝ 写进槽位图配置（`{type,x,series,auto:false,group?,map?}`）
       并**立刻重新预览一次**。多指标槽位不开放（数据集固定是「指标 / 值」）。
     · 口径：有显式列 ⇒ `auto:false` ⇒ 运行时**不再**调 `derive_spec` 猜轴；
       列映射在**保存时**用 `parse_spec` 校验（饼图/漏斗/瀑布/热力图/地图 1 根、
       散点恰好 2 根、热力图要 group、地图要包键）；换图型会丢掉旧列映射。
     · 机器已验：`test_report_spec.py` 新增 4 条（显式列通过 / 九种坏形状全部 400 /
       换图型丢列 / 运行时不再推导），报告+图表+向导+自由生成+地图 **237 通过**；
       `reports_struct_check.js` 414 → **419**、变异新增 **CK13~CK17** 逐条如期红；
       27 份合计 **1897 全绿**；`npm run build` 产物已重建（`index.Dc95l-dN.js`）。
     · ⚠️ 未验（真机）：
       ① 点「指定画图用哪几列」后，横轴默认是否落在**分类列**、数值列默认是否勾第一根；
       ② 复选框到上限后其余项是否变灰且点不动（饼图/地图只能 1 根）；
       ③ 点「用这些列重画」后是否真的**重取一次数**、图是否按新列变（含失败时屏上给原因）；
       ④ 深色主题下列映射面板的边框 / 勾选框是否可辨、宽屏是否不挤成两行；
       ⑤ 关掉预览再打开计划，之前指定的列是否还在（草稿恢复 `_normCharts`）；
       ⑥ 地图槽位在这里选完列后，报告试跑是否不再报「地图只能有 1 根数值列」。

404. 🆕 **报告屏选「地图」+ 地图包下拉**（2026-11-05，`.py` + `.vue` + `.css`，
     **需要重启 :8000**（`chart_spec.derive_spec` / `report/spec.py` / `runner.py` 均有改动），
     并硬刷新拿新包）——
     · 用户问：「前端我没看到可以选择地图啊」⇒ 三处图型下拉（模板槽位 / 计划「① 每行」/
       计划结构）都多了「地图」；选到地图时同一行多一颗**地图包**下拉（`mapOptions`，
       取自 `GET /api/v1/maps`，显示「杭州市（3301）」）。切离地图会**丢掉**包键
       （否则下次切回会静默复活上一座城市）；一个包都没装 / 清单读不到时屏上分别说原因。
     · 口径：地图包键只能放在 `{type:"map", map:"3301"}` 对象里；
       模板结构与计划结构保存时**没有合法包键就 400**（空地图比报错更误导）。
     · 机器已验：`tests/test_chart_spec.py` + `tests/test_report_spec.py` 合计 **175 通过**
       （含无包键 / 多数值列 / 非法包键 / 切离地图丢包键）；
       `reports_struct_check.js` 412 → **414**、变异新增 **CK11/CK12** 逐条如期红；
       27 份合计 **1892 全绿**；`npm run build` 产物已重建（`index.CyYfKWRn.js`）。
     · ⚠️ 未验（真机）：
       ① 三处下拉选「地图」后地图包下拉是否**立刻出现**、默认是否选中第一个已装包；
       ② 计划「① 每行」那颗包下拉是否在 `.rpt-bind-row` 里不被挤换行、深色下边框可辨；
       ③ 切到地图再切回柱状、再切回地图，包键是否按预期保留/清空（机器只验证了后端形状）；
       ④ 报告试跑 / 导出 docx 里的地图槽位是否真出图（需要本机 `data/maps/hangzhou/`
           已装包 + Chromium 渲染；⛔ 空槽位仍应写「⚠️ 缺数据」而不是一张空地图）；
       ⑤ 区域名对不上时的说明条（未匹配 / 缺边界 / 重名 / ODbL 署名）在报告屏与导出件里是否都在。

403. 🆕 **预览弹窗的「推荐图型」标记**（2026-11-05，`.py` + `.vue` + `agent.css`，
     **需要重启 :8000**（`wizard.py` 多返 `default_from` / `default_reason`），并硬刷新）——
     · 用户问：「基于数据特征来推荐图表……可以在可选图表前方加个小号的 svg 呢」。
       数据只在预览里存在 ⇒ 推荐标记放在预览弹窗第 4 页：下拉里推荐那一档带「· 推荐」文字，
       下拉旁边一颗 12px 内联 SVG + 「推荐：折线图」+ 一句理由（「横轴是时间且有 3 个点，趋势用折线」）。
       ⚠️ 原生 `<option>` 只画文本（塞不进 SVG）⇒ 逐项 SVG 必须换自绘下拉，本批**没换**。
     · 口径：推荐 = 服务端 `default_kind`（与运行时/出件同一个 `pick_kind`）；
       `default_from=type`（模板/用户钉的）时说「已指定」，⛔ 不说「推荐」；
       默认那档画不出来（`options` 里没有）时标记**不显示**。推荐只是标记，⛔ 不自动改用户选的档。
     · 机器已验：`test_chart_spec.py` + `test_report_wizard.py` 合计 **106 通过**
       （含 `pick_kind_with_reason` 与 `pick_kind` 的**同支**参数化断言、两支理由、模板钉住那一支）；
       `reports_struct_check.js` 断言 409 → **412**、变异 **CK8~CK10** 逐条如期红
       （该文件 354 条）；27 份合计 **1889 全绿**；`npm run build` 产物已重建。
     · ⚠️ 未验（真机）：
       ① 展开图型下拉时「· 推荐」是否显示在正确那一档（原生 option 文本追加，个别主题可能截断）；
       ② 小 SVG 在深色主题下是否跟着 `currentColor` 变亮（写了 `fill="currentColor"`，未真机确认）；
       ③ 换档后「推荐：X」是否**保持不变**（它跟默认档走，⛔ 不跟当前选择）；
       ④ 模板已钉图型时是否显示「已指定」而不是「推荐」；
       ⑤ 三档（柱/折/饼）画不出来时标记是否整颗消失、理由句是否折行正常。
402. 🆕 **图型下拉下方的「数据前提」提示**（2026-11-05，`.vue` + `agent.css`，**无需重启 :8000**，
     但要硬刷新拿新包）——
     · 用户问：「其实对于不同的图表有不同的字段要求，这一块前端会有提示吗」⇒ 三处图型下拉
       （模板槽位 / 计划级「① 每行」/ 计划结构）下方各加一行 `SLOT_KIND_HINTS`：十二档各一句话
       （例：热力图「需要 2 个分类列（横轴 + 纵轴）+ 1 个数值列，同一格只能有一个数」；
       瀑布图「1 个分类列 + 1 个带正负号的数值列」）；「自动」显示自动识别规则；
       「跟随模板」不显示（继承了哪一档要回去看模板，提示的是**本槽位的选择**）。
     · 口径：提示文案必须与后端拒绝语义**同一份事实**（不是第二套定义）—— 后端拒绝什么，
       这里就说什么；热力图 / 瀑布图 / 散点的「恰好两个数值列」「同格只能一个数」「带符号」
       都是后端真会拒的形状，⛔ 不是善意建议。
     · 装置：`reports_struct_check.js` 断言 406 → **409**（提示表键集 = 下拉键集 · 三处
       `v-if` 真接上 · `.rpt-kindhint` 必须 `flex:1 1 100%`）、变异 `CK5`~`CK7` 逐条如期红；
       27 份合计 **1886 全绿**（该文件 351 条变异）；`npm run build` 产物已重建。
     · ⚠️ 未验（真机）：
       ① 三处提示是否都显示、且换档时**立刻跟着换**（不是只有首次渲染对）；
       ② 窄屏（≤1080px）下那行长文案是否**独占下一行**（`flex:1 1 100%` 生效后不应被挤在
          三颗下拉/按钮中间）；换行后槽位行会不会突然变高、把相邻槽位挤得跳一下；
       ③ 深色主题下 `--c-text-muted` 是否仍读得清（11px 小字最容易糊）；
       ④ 「跟随模板」那一档是否真的**一个字都不显示**（有字 = 用户会以为它自己也要满足什么）；
       ⑤ 计划结构里每个章节有多条槽位时，提示行是否都跟着**各自**的档位走（而不是全屏一份）。
401. 🆕 **图表类型 4 → 12（横条 / 堆叠 / 百分比堆叠 / 环形 / 散点 / 漏斗 / 热力图 / 瀑布）**
     （2026-11-05，`.py` + `.vue`，**需要重启 :8000**，并硬刷新拿新包）——
     · 白名单扩到 `bar / hbar / line / area / stack / stack_pct / pie / donut / scatter /
       funnel / heatmap / waterfall`（`utils/chart_spec.py::KINDS`）；
       散点的 `series` 前两根依次作 x / y，`x` 列只作点标签；
       热力图新增契约键 `group`（第二个分类列，作纵轴），其余类型读到也丢弃；
       瀑布图的 `series` 是逐行**增减量**，末位「合计」由平台按累计算出来。
     · 六条口径：`pick_kind` **永不**自动产出任何新类型（同一张表另一种读法，自动挑=静默改语义）；
       散点只吃**单槽位、单结果集**（跨指标对齐尚未做）；`stack_pct` 遇负数整张图拒绝；
       漏斗必须 `sort: "none"`（ECharts 默认按数值重排，会换掉阶段顺序）；
       热力图同一格两值**整张图拒绝**（⛔ 不取平均/最后一个）；瀑布图有一行为空即拒绝。
     · 机器已验：`tests/test_chart_spec.py` 53 → **70 通过**（新增 17 条）；受影响的 6 份
       pytest（chart / report_spec / report_theme / preview_modal_b / preview / wizard）
       合计 **225 通过**；
       `reports_struct_check.js` 断言 404 → **406**（十二档下拉 + `_normCharts`
       字面量两处必须同步），变异 **CK1~CK4** 逐条如期红（该文件 348 条变异）；
       27 份合计 **1886 全绿**（该批时为 1883，本批后新增 3 条，见 #402）；`npm run build` 通过（产物已重建）。
     · ⚠️ 未验（真机 / 真导出）：
       ① 报告屏三处图型下拉（模板槽位 / 计划结构 / ① 每行）是否都显示**十二档**且能选中保存；
       ② 计划级图型选 `waterfall` 后**关掉再打开**是否仍是 `waterfall`（`_normCharts` 白名单是这条的闸门）；
       ③ 导出的 docx/PDF 里：横条图的**长类别名**是否被 `grid.left=110` 截断；
       ④ 百分比堆叠的纵轴是否稳定显示 0~100%（某行合计为 0 时那一行画 0%）；
       ⑤ 散点在 4 个点以上时的**均值十字线**是否清楚、6~10 个点时是否比柱状图更好读；
       ⑥ 环形图的环宽（`45%~62%`）在导出件里是否合适 —— 太宽与饼图没差别、太窄标签放不下；
       ⑦ 对话屏 ` ```chart ` 围栏里模型写 `hbar` / `donut` / `scatter` / `heatmap` 时
          是否按新说明产出（工具描述已改，`heatmap` 的 `group` 是模型最容易漏的键）；
       ⑧ 漏斗图在导出件里是否**保持行序**（应自上而下 访问 → 加购 → 下单，⛔ 不是按人数排）；
          阶段很少时 `minSize: 18%` 会不会把小阶段画得过宽、反而看不出收窄；
       ⑨ 热力图：色标（`#eef2f7` → 品牌色）在**深色文档主题**下是否仍能分出高低；
          格子 >40 时不标值、≤40 时标值字号是否挤；导出的横轴长类别名是否重叠（未设 `interval`）；
       ⑩ 瀑布图：末位「合计」条（透明度 0.65）是否一眼能与过程条区分；负增长段是否
          **从上方往下**落（而不是从 0 往上长）；占位序列是否确实没有出现在图例里；
          **tooltip 已整张关掉**（绝对值会把 −4 说成 4），数值只在柱顶标签里、且带符号
          （`+10` / `-4`）—— 导出件里这些标签是否放得下、是否互相压；
       ⑪ 槽位里选 `heatmap` 但该指标的查询结果只有**一个维度**时，界面上是否给出
          「需要恰好 2 个分类列」而不是空图。
400. 🆕 **必选槽位没绑就点动作按钮 ⇒ 呼吸红 + 定位**（2026-11-05，`.vue` + `agent.css`，
     **无需重启 :8000**，但要硬刷新拿新包）——
     · 用户原话：「为啥我没有绑定指标，让她生成也可以，没有报错。然后生成的文档才提示没有绑定。
       你现在页面上作为必选，为啥没有提示呢？可以选择框呼吸红色提醒的吧」。
     · 根因（**不是 bug 是从来没有闸门**）：屏上的「必选」只是 `sections[].required` 的显示；
       后端 `MetricSlot.required` 只决定**缺口怎么渲染**（必选 ⇒ 写「⚠️ 缺数据」，
       可选 ⇒ 整块略过），**两条路都不拦保存/生成** ⇒ 于是"生成成功、文档里才说没绑"。
     · 落地：`requiredGaps`（只认 `required === true` 且一个指标都没绑）+ `bindGuard()`
       —— 三颗按钮（先试一次 / 预览 / 保存为定期计划）**统一**过闸门：
       第一下 **不执行** ⇒ 展开 ①、滚到第一处缺口、那一行呼吸红 3 次、组内一行红字说明；
       **同一组缺口再点一次就放行**（留空是合法结果，⛔ 永远拦住 = 把「选择」说成「故障」）。
       8s 后红框与"已提示"一起失效（绑定一改也会失效，靠缺口指纹）。
     · 机器已验：`reports_struct_check.js` 断言 399 → **404**（新增 5 条）、变异 **BG1~BG5** 逐条如期红；
       27 份合计 **1881** 全绿；`npm run build` 通过（产物已重建）。
     · ⚠️ 未验（真机手感）：
       ① 点「先试一次」时滚动是否**停在那一行**（不是停在组标题）；
       ② 呼吸红在深色主题下是否仍看得清（`--c-danger` 描边 + 35% 透明阴影）；
       ③ 8s 窗口是否够用 —— 用户看到红框后去绑一个指标，再点第二下是否能直接放行；
       ④ 绑完一个之后红框**立刻消失**（不是等 8s）；
       ⑤ 触屏 / 窄屏（≤1080）下组内说明是否被横滚吃掉。
399. 🆕 **报告叙述阶段的动态知识库检索**（2026-11-05，后端 `.py`，**无前端改动**）——
     🔴 改了 `report/narrative.py` / 新增 `report/enrich.py` / `config.py` /
     `settings_registry.py` ⇒ **要重启 :8000**。
     · 用户原话：「不是说每次都在 narrative.py 组装 payload 做一次 knowledge_search，
       而是在生成过程中去发现，是否有必要去调用，有必要的话，再去动态调用」；
       拍板 **第一档：只接知识库**。
     · 落地：`report/enrich.py::gather` —— 模型看章节清单 + 写作要求自行判断，
       不必查输出 `NONE`；要查只给 `kb_search` / `kb_list`（白名单写死）。
       有界：≤2 轮工具往返 + 1 次收口、≤3 次工具执行、单次 8s、整体 ≤12s。
       补充背景经 `compose_system(context=…)` 注入，**排在合规红线之前**；
       检索从叙述自己的 `timeout` 里切一块，⛔ 不额外加预算；失败 ⇒ 空背景、照出报告。
     · 开关（**默认关**）：平台 `agent_report_narrative_tools`（平台配置 → 智能调度，
       热改即生效）+ 本空间 `Tenant.config["report_narrative_tools"]` 布尔覆盖；
       缺键 ⇒ 跟随平台档；只认真布尔（字符串 `"true"` 不开）。
     · 机器已验：`tests/test_report_enrich.py` 11 条 · 变异 **E1–E9** 逐条实测红；
       `test_report_two_pass.py` 的 T8 按新契约改写后仍如期红；
       受影响 5 份用例合计 **304 passed**（enrich / two_pass / preview / settings_registry /
       report_spec + reports_api + free_plan + agent_tools）。
     · ⚠️ **一次都没用真模型 + 真知识库跑过**（全部是假 LLM / 假工具）。重启后验：
       ① 平台配置里打开开关 ⇒ 生成一份含「处置流程 / 制度依据」类章节的报告 ⇒
          `report_runs.llm_calls_json` 之外，日志出现「叙述补充背景：{calls:[kb_search], chars:N}」；
       ② 正文里出现的制度/流程说法**能在知识库里找到出处**，且**没有任何数字**来自知识库；
       ③ 关掉开关再生成 ⇒ 日志不再出现那行、正文与旧行为一致；
       ④ 知识库为空的空间里打开开关 ⇒ 仍能出件（模型应回 `NONE` 或 `kb_list` 说没有资料）；
       ⑤ 给一个「明显不需要查资料」的数据章（纯数字汇总）⇒ 不该产生检索调用（成本判据）。
398. 🆕 **自由生成 · 参考报告 + 一键存成计划**（2026-11-04/05，
     后端 `.py` + 前端 + CSS）—— 🔴 改了 `report/free_plan.py` / `api/routes_reports.py`
     ⇒ **要重启 :8000**；前端产物 **`index.DgKcMoY0.js`**（以本条为准，取代 397 的
     `index.B-sR7Xs2.js`）。
     · 用户原话：「加个导入文件功能，然后解析上传的客户报告，基于报告内容来分析。然后按照
       内容进行总结规划，让模型根据最新的数据去生成类似的报告」。落点按拍板：
       **先一次性，再一键存起来**（2026-11-05 拍板改成**存成计划**）；缺口 **列出来 + 允许改绑**。
     · 后端：`POST /api/v1/reports/free/reference`（`multipart`，字段名 `file`）⇒
       复用 `utils/doc_parser._parse_content` 解析 PDF/DOCX/XLSX/PPTX/纯文本，再用
       `free_plan.extract_outline` 启发式抽「章节标题 + 每节开头一句」（每节 ≤120 字、
       最多 40 个标题、整份 ≤**6000** 字），回 `{filename, outline, info{chars_in,
       chars_out, headings, truncated}}`。🔴 **原文不落库、也不回前端全文**（存了就要
       回答「谁能删、谁能看」，而数字本来就不采信）。`/free` 新增 `reference` /
       `reference_name` 两个可选字段，服务端**再截一次**（与模型输出同等不可信）。
     · 规划提示词只在带了提纲时追加三条禁令：⛔ 不采信其中任何数字、⛔ 不照抄取数口径、
       落地槽位只能用清单里的 id；参考件里有而清单里没有的指标，让模型把**原名**写进
       `metric` ⇒ 走既有的 `unresolved` 通道，**不猜、不顶替**。
     · 前端：抽屉加第 5 张卡「参考报告（可选）」——隐藏 `<input>` 包在 `<label>` 里，
       选完立刻上传解析，屏上写「N 字 · 认出 M 个章节 · 是否截断」，一章都没认出来要
       **说出来**（按原文开头作参考）；`unresolved` 那一块从「念名字」升级成
       **每项一个改绑下拉（`metric_options` 由服务端在 preview 时下发）＋ 删除**。
     · 机器已验：`tests/test_report_free_plan.py` **30 passed** ·
       `tests/test_reports_api.py` + `test_report_free_plan.py` **84 passed**；
       新增变异 `REF1`~`REF4` 全红（截断上限 / 禁令被删 / 无标题回落成空 / 未知指标被
       自动顶替）· `reports_struct_check.js` **397** 条全绿（新增 `FR1`~`FR6` 六条变异，
       逐条实测如期红）；27 份合计 **1876 条 / 变异 1163** · `npm run build` 成功。
     · ⚠️ **未在浏览器里点过**，重启后验：① 上传一份 Word/PDF ⇒ 卡上出现文件名与
       「N 字 · 认出 M 章」，点 × 能清掉，再选**同一份**文件仍会重新解析；
       ② 带着参考件「先看规划」⇒ 章节结构明显贴近参考件，但数字全来自本空间；
       ③ 参考件里写一个库里没有的指标 ⇒ 出现该行，选一条已有指标 ⇒ **落进对应章节**、
       该行消失，「恢复规划」能撤回；④ 直接删掉该行 ⇒ 生成时它不进报告、也不报错；
       ⑤ 抽屉关掉再开 ⇒ 参考件已清空（⛔ 上一次那份被静默拿去用）。
       ⑥ 扫描版 PDF（无文字层）⇒ 400 且屏上给的是人话原因。
     · 🆕 2026-11-05 补「一键存起来」（用户拍板：**存成计划**）——
       🔴 模板里没有绑定列（`report_template` 只有结构），只存模板 ⇒ 下次一开满屏
       「缺数据」且不报错；所以**存计划**才带得走绑定。计划增删改是 `admin`+
       （它会在后台以创建者身份长期取数）⇒ 非管理员只能存模板，屏上写明"绑定下次再配"。
       落地：出件回执里一颗按钮 —— 先 `POST /templates`（`base_id=""` + 结构），
       再用它的 id `POST /plans`（`bindings` 键 = `章节.槽位`、值 = `Metric.id`、
       **`enabled: false`**、cron 按目标卡的时间范围给默认：周 `0 8 * * 1` /
       月 `0 8 1 * *` / 季度 `0 8 1 1,4,7,10 *`）。存完提示去左栏「计划」里确认绑定再开启。
       判据 `FR7`（绑定键只剩槽位名 ⇒ 同名槽位互顶）与 `FR8`（默认启用 ⇒ 没人看过的新
       结构立刻开始无人值守取数）两条变异，实测如期红；断言 397→**398**、变异 336→**338**，
       27 份合计 **1876 条 / 变异 1163**。
     · 🆕 2026-11-05 追问（用户：「上传了，也识别到了文字信息，可是上面的一些表单数据
       还是需要填写是吗」）：**是** —— 「支撑什么决策」仍必填（其余都有默认值/可选）。
       为不让上传后断在半路：参考件解析成功且这一格**还空着**时，预填一句草稿
       「按「甲」「乙」「丙」这几块重出一版，判断本期有没有需要处理的变化」，
       下面标一行「这句是从参考报告预填的草稿，可以改」；⛔ 不覆盖已写内容，
       用户一改那行说明就消失（判据 `FR9`，变异实测如期红）。
     · ⚠️ 保存这条路**也未在浏览器里点过**，重启后验：① 出件后点「存成计划」⇒ 左栏
       「计划」多一条**停用**的计划，打开它绑定是满的、结构与刚才那份一致；
       ② 用普通用户（非管理员）⇒ 按钮写「存成模板」，存完在「我的模板」里能看到；
       ③ 计划名重复 → 服务端 400 的原话出现在按钮下方，⛔ 不是静默无反应。
397. 🆕 **章节级示意图（Mermaid，模型在叙述里画一张）**（2026-11-04，后端 `.py` +
     前端 + CSS）—— 🔴 改了 `report/spec.py` / `narrative.py` ⇒ **要重启 :8000**；
     前端产物 **`index.B-sR7Xs2.js`**（以本条为准，取代 396 的 `index.8EeGnfhe.js`）。
     · 🔴 **2026-11-04 返工**（用户：「默认模版里面都没有吗」）：第一版勾选区放进了
       「可编辑结构」那一支，**出厂模板屏上一个勾都没有**。现挪到出厂/自建**两支之外**
       （夹在两支之间 Vue 会判 `v-else` 无相邻 `v-if`），两支出厂与自建模板都能勾；
       判据 `DGF8` 钉住「加回 `cur.editable` 门就红」。
     · 用户原话：「已经支持思维导图一样的了嘛，这种作为部分流程、或者总结性的段落去使用
       不行吗？不一定说是数据报告」。以前 Mermaid 只接在对话正文与文件导出，**报告链路零引用**。
     · 现在：模板结构 / 计划结构里每章多一个「可画一张示意图」勾选（只在勾了
       「让模型写一段」时出现）；跟随模板时在 ③ 里按章节勾（覆盖顶层 `diagram_sections`，
       **不带 `sections`** ⇒ 计划仍跟随模板）。叙述提示词只在有章开了这个开关时才追加
       红线例外：**一章最多一张**、整份最多三张、只许 flowchart / graph / mindmap、
       图里不许出现任何数字；源码行数/字数超限或类型不对 ⇒ **整张丢**、正文照留。
       导出（定期 + 对话两条路）统一走 `utils/mermaid_render` 画成 PNG；
       渲染不出来 ⇒ 文档里按**源码块**保留，并在生成回执里如实说。
     · 机器已验：`tests/test_report_spec.py` **88 passed**、`test_reports_api.py` +
       `test_report_prompts.py` **61 passed**；新增变异 `DG1`~`DG6` 全红 ·
       `reports_struct_check.js` **392** 条全绿（新增 7 条 / `DGF1`~`DGF7` 红，
       另 `CHR3` 换锚后仍红）；27 份合计 **1869 条 / 变异 1153** · `npm run build` 成功。
     · ⚠️ **未在浏览器里点过**，重启后验：① 模板结构里勾一章 → 存进模板 → 生成一次，
       叙述章末尾出现一张流程图（不是 ```mermaid 源码），且图里没有数字；
       ② 出厂模板上走 ③ 的章节勾选 → 保存计划 → `follows_template` 仍为真；
       ③ 关掉全部勾选 → 再生成，正文里一张图都没有（⛔ 模板上残留）；
       ④ 预览屏的示意图**就地渲染**（深浅两套主题各看一次），画不出来时留在代码块；
       ⑤ 把一章的「写作要求」写成「画一张时序图」→ 模型若给了 `sequenceDiagram`，
       应被**整张丢掉**，正文与表格不受影响。
396. 🆕 **计划级图型覆盖（① 行新增「图型」下拉，不固化结构）**（2026-11-04，
     后端 `.py` + 前端 + CSS）—— ⚠️ 改了 `report/spec.py` ⇒ **要重启 :8000**；
     前端产物 **`index.8EeGnfhe.js`**（🔴 以本条为准，取代 395/394 的 `index.BjpPR3t5.js`）。
     · 用户原话：「我看前端也没有办法绑定生成的图表类型啊」。原来只有「改成自定义结构」
       才能换图型，而那一步**固化结构** ⇒ 计划从此不跟出厂模板。
     · 现在：① 每一行多一个「图型」下拉（跟随模板 / 自动 / 柱状 / 折线 / 面积 / 饼图），
       只进覆盖的**顶层** `slot_charts`（键 = `章节.槽位`），**不带 `sections`**
       ⇒ `follows_template` 仍为真。后端 `apply_override` 的 `slot_charts` 与
       `slot_outputs` 同形：未知槽位 / 非法值当场 400；`auto` = **删掉** `type`
       （由数据形状定），具体图型 = `type=<kind>` 且 `auto=true`。
     · 顺带：`if not slot.chart` 那条旧守卫不再挡多指标（见 395）。
     · 机器已验：`tests/test_report_spec.py` + `test_reports_api.py` **131 passed**；
       新增变异 `CH1`~`CH4` 全红 · `reports_struct_check.js` **385** 条全绿（新增 5 条 /
       `CHR1`~`CHR4` 红）；27 份合计 **1862 条 / 变异 1146** · `npm run build` 成功。
     · ⚠️ **未在浏览器里点过**，重启后验：① ① 行选「饼图」→ 保存计划 → 重开计划，
       下拉仍是饼图（读回）；② 该计划「跟随模板」状态仍显示**跟随**（⛔ 被当成自定义结构）；
       ③ 生成一次，图按所选形状出；④ 选「自动」→ 出图按数据形状（不是模板写死的形状）；
       ⑤ 窄屏下两颗下拉换行，槽位名仍在第一行且看得见。

395. 🆕 **多指标槽位不声明图型也能画对比图**（2026-11-04，后端 `.py`）——
     ⚠️ 改了 `src/octoever/report/builder.py::_chart_lines` ⇒ **要重启 :8000**（前端无改动，产物不变）。
     · 用户原话：「（图表未能生成：槽位没有声明图型或分组维度，已改用表格）我绑定了多个指标，
       像是这种无法生成图吗？我看前端也没有办法绑定生成的图表类型啊」。
     · 根因：`if not slot.chart: return …` 挡在 `if res.parts:` **之前** ⇒
       屏上承诺的「再绑一个指标会按指标名做对比图」（`chartHint`）**一次也没兑现过**。
     · 现在：多指标走 `_parts_chart_dataset` 后，没声明图型就默认 `{"auto": True}`
       （`指标 / 值` 两列 ⇒ 自动推导成柱状对比图）；模板声明了 `chart` 的**一个字节不改**。
       单指标仍要求声明图型或分组维度（那句话对单指标仍然成立）。
     · 机器已验：`tests/test_report_spec.py` **73 passed**（新增
       `test_multi_metric_slot_needs_no_declared_chart_to_draw_the_comparison`）；
       新增变异 `B3b-5` **如期红**（把旧守卫搬回 parts 分支之前 ⇒ 新用例失败），还原后复跑全绿。
     · ⚠️ **未在浏览器里点过**，重启后验：① 某槽位绑 2 个指标 + 输出「只出图」→ 生成后出现
       **按指标名的柱状对比图**，⛔ 不再出现「图表未能生成」；② 绑 1 个指标且无分组维度 →
       仍回落表格并如实说明；③ 模板里已声明图型（如折线）的多指标槽位 → 仍按声明画。

394. 🆕 **区间不生效要当场点名 + 上期对比印槽位名 + 报告失败改右下角浮卡**（2026-11-04，
     后端 `.py` + 前端 + CSS）—— ⚠️ 改了 `.py`（`report/builder.py` · `api/routes_reports.py`）
     ⇒ **要重启 :8000**；前端产物 **`index.BjpPR3t5.js`**（🔴 以本条为准，取代 393 的 `index.SU87r2tr.js`）。
     · 起因：用户贴出一份报告 —— 「数据区间：2026-01-04 ~ 2026-10-04」、核心 100 / 分项 1、
       图报错「结果集里没有可作横轴的分类列（实际列名：`avg_accounts_per_case`）」、
       上期对比「上一次 1 → 本次 1，变化 +0.0%」。
     · ① 区间对**没声明时间列**的指标不生效，此前只在**保存计划**时提示 ⇒ 现在 `/preview` 与
       `/generate` 都回 `range_unapplied`（含模板槽位自己写死的指标），屏上预览与生成回执
       **两处**点名；正文每章「数据区间」那行也点名（全章都不生效时写「本章指标」）。
     · ② 上期对比行改印**槽位名**（「核心指标」/「分项指标」），⛔ 结果列名
       （表型恒 `metric_value`、SQL 型是用户别名）；一槽多列才在括号里补列名。
     · ③ 用户第二条消息：「格式 pdf 没有装帧层；先关掉封面再导出 这个提示怎么在左下角啊，
       一点都不醒目」⇒ 报告屏**失败**改成右下角浮卡 `.rpt-errcard`（`Teleport` 到 body、
       滑入 → **3s 自动淡出**）。🔴 「SMTP 未配置」那类**不参与 3s**（否则连「去配置邮件」
       入口一起没了）；到点是**清空 `err`**（只藏卡片 ⇒ 同样的错再来一次永远不再显示）。
     · 机器已验：`tests/test_report_compare.py` / `test_report_spec.py` / `test_reports_api.py` /
       `test_report_preview.py` 等定向 **154 passed**；新增变异 `C10`/`C13`/`B3d-6`/`B3d-7`/`P4-3`
       全红 · `reports_struct_check.js` **380** 条全绿（新增 3 条 / `ERR1`~`ERR3` 红）；
       27 份合计 **1857 条 / 变异 1142** · `npm run build` 成功。
     · ⚠️ **未在浏览器里点过**，重启后按下面五步验：
       ① 计划填 2026-10-01~2026-10-31，绑一个**没声明时间列**的指标 → 屏上预览与「先试一次」
          都要出现「统计区间对这些指标不生效」并点名；正文该章「数据区间」行同样点名；
       ② 换个**声明了时间列**的指标 → 两处都不出现这行（⛔ 不能恒显示）；
       ③ 上期对比那行显示「（上期对比 · 「核心指标」：2026年第42周 1000 → 本次 1500，变化 +50.0%）」，
          ⛔ 屏上不许出现 `metric_value` / `avg_accounts_per_case`；
       ④ 模板开封面 + 选 PDF 导出 → 右下角红卡**从右侧滑入**，3 秒后**淡出**；连点两次都能出现
          （第二次的同一句话也要显示）；
       ⑤ 「发送给收件人」在 SMTP 未配置时 → 卡片**不自动消失**，且卡里带「去配置邮件 ↗」能跳。

393. 🆕 **统计区间写进计划（每期都用）**（2026-11-04，后端 `.py` + 前端 + CSS + 迁移）——
     ⇒ ⚠️ 改了 `.py`（`models/report_plan.py` · `report/plan_store.py` · `report/bindings.py` ·
     `report/builder.py` · `report/runner.py` · `report/scheduler.py` · `api/routes_reports.py`）
     ⇒ **要重启 :8000**；新迁移 `alembic/versions/a4d1b7c2e9f3_add_report_plan_range.py`
     ⇒ 🔴 本地元库是 alembic 托管，**不跑迁移就 500**；服务器 `create_all` 走
     `ensure_report_plans_table()` 的补列腿。前端产物 `index.SU87r2tr.js`
     🔴 **以本条哈希为准**，上面各条的 `index.DYrvYCOt.js` 已被它取代。
     用户原话：「（未识别时间区间）目前也没有指定时间区间的地方啊」。
     · 拍板：区间**写进计划、每期都用**；取数按**每个指标自己的 `time_column`**。
     · 现在：「运行设置」里**另起一张「统计区间」卡**（用户第二轮：「一个是运行的时间周期，
       一个是统计数据的周期，还是需要区分开吧」）—— 右上角一句话说明当前是钉死还是跟周期走；
       卡内两个日期框（`#rpt-rstart` / `#rpt-rend`）+「清空」。
       留空 = 按 cron 推上一完整周期（历史行为）；填了就每期都取这一段，
       文档期次也写这一段（`Period(source="manual")`）。保存 / 先试一次 / 屏上预览三处带同一对值。
       区间对**没有声明时间列**的指标不生效 —— 保存后在提示里点名，⛔ 静默只生效一半。
     · 验（重启后、硬刷新）：
       ① 运行设置里「周期」与「统计区间」是**两张卡**（不是同一张的两个字段）；
          填 2026-10-01 ~ 2026-10-31 保存 → 再打开计划，两个日期框原样回显、卡片右上角显示这一段；
       ② 该计划「先试一次」→ 预览标题 / 数据区间都是 10-01~10-31（⛔ 不是上周），
          「立即生成」结果同一段；
       ③ 不填保存 → 与改版前一致（周计划写上一整周）；
       ④ 只填一头 / 起点晚于终点 → 点保存与点试跑都**当场**写原因，⛔ 发请求；
       ⑤ 区间对某个没声明时间列的指标不生效时，保存后提示里点名那几个指标；
       ⑥ 清空 → 恢复按周期推；⑦ 深色下两个日期框与提示可读。
     · ✅ **机器已验**：`tests/test_report_spec.py` · `test_report_schedule.py` ·
       `test_reports_api.py` 等 8 份 + 新迁移测试 **240 passed**；新增变异 `B3d-1~5`
       均如期红 · `reports_struct_check.js` **375** 条全绿（新增 4 条 + `OUT12`/`OUT13`/`OUT14` 红）；
       27 份合计 **1852** 条 / 变异 **1137** · `npm run build` 成功。
     · ⚠️ **未在浏览器里点过**：上面 ①~⑦ 全部。

392. 🆕 **没填期次时按计划周期自动推上一完整周期**（2026-11-04，后端 `.py` + 前端）——
     ⇒ ⚠️ 改了 `.py`（`api/routes_reports.py` / `agent/tools.py`）⇒ **要重启 :8000**；
     前端产物 `index.DYrvYCOt.js` 🔴 **以本条哈希为准**，上面各条的 `index.DaCrdvAY.js` 已被它取代。
     用户报障原话（贴出的生成结果）：`报告期尚未识别` / `数据区间：未识别时间区间`。
     · 根因：生成/预览/agent 工具三条路都**不带期次**，`report/period.py` 拿不到就不推 ——
       而定时链路早就在用 `derive_from_cron` 推了，只有"人点生成"这条路恒为「本期」。
     · 现在：① `/reports/generate`、`/reports/preview` 收计划 `cron`（`period` 为空时服务端推）；
       ② agent `report_generate` 用模板 `periodic_default` 推；③ 前端只传 `cron`，
       ⛔ **不自己算期次**（两套算法会漂）。`period` 显式填了就照填，不覆盖。
       推不出来（如 `*/5 * * * *` 无法唯一判定）⇒ 仍是空期次，**不硬编「本期」**。
     · 验（重启后、硬刷新）：
       ① 计划选「每周」→「先试一次」→ 预览标题是**上一完整周**（如「2026年第43周」），
          ⛔ 不再「报告期尚未识别」；「数据区间」是具体起止日，⛔ 不再「未识别时间区间」；
       ② 同一份计划点「立即生成」→ 结果同样带周次（两处一致）；
       ③ 计划选「每天 / 每月」→ 分别是上一整天 / 上一整月；
       ④ 周期选「自定义」且 cron 推不出周期 → 仍是空期次（⛔ 硬编「本期」）；
       ⑤ 期次那格手动填了「2026年第43周」→ 切周计划后仍照填值，不被 cron 覆盖。
     · ✅ **机器已验**：`tests/test_report_spec.py` + `tests/test_reports_api.py` **121 passed**
       （新增 2 条 + 变异 `B3c-1`/`B3c-2` 均如期红）；`reports_struct_check.js` **371** 条全绿
       （新增 1 条判据 + 变异 `OUT11` 红）；27 份合计 **1848** 条 / 变异 **1134** · `npm run build` 成功。
     · ⚠️ **未在浏览器里点过**：上面 ①~⑤ 全部。

391. 🆕 **计划级「只出图 / 只出表」+ 多指标对比图**（2026-11-03，后端 `.py` + 前端 + CSS）——
     ⇒ ⚠️ 改了 `.py`（`report/spec.py` / `report/builder.py` / `api/routes_reports.py`）⇒ **要重启 :8000**；
     前端产物 `index.DaCrdvAY.js` 🔴 **以本条哈希为准**，上面各条的 `index.QXTnbz1t.js` 已被它取代。
     用户原话：「我只需要输出图，不需要表」+ 报障「图表没画出来：分项指标 — 结果集里没有可作横轴的分类列」。
     · 根因不是渲染：槽位没有**分组维度** ⇒ 执行器回 1 行 1 列 ⇒ `derive_spec` 找不到分类横轴。
       出厂通用模板的「分项指标」声明了 `chart auto` 却没有 `dimensions` ⇒ 那张图**结构上画不出来**。
     · 现在：① 每个槽位行多一颗「输出」下拉（**表 + 图 / 只出图 / 只出表**，缺省「跟随模板」）——
       存成计划级 `spec_override.slot_outputs`（键 = `章节标题.槽位名`），**不固化结构**；
       出厂模板上可直接配。多指标槽位改为按**指标名**画一张对比图（每个指标须 1 列 1 行且为数值）。
     · 验（重启后、硬刷新）：
       ① 出厂模板选一份计划 → ① 行看到「输出」下拉；选「只出图」保存 → 计划行仍显示「跟随」；
       ② 打开该计划 → 下拉回显「只出图」（⛔ 不是「跟随模板」）；再保存一次不丢；
       ③ 分项指标槽位（无维度、绑定 ≥2 个指标）→ 生成后该章**只有图**（横轴为指标名），无表；
       ④ 只绑 1 个指标时槽位行下当场出现「再绑一个指标会按指标名做对比图」，⛔ 等生成后才报错；
       ⑤ 选「只出表」→ 正文有表无图；「表 + 图」→ 与改版前一致；
       ⑥ 深色下这颗下拉与外框、下面那行提示文案可读；窄屏 1080px 下①行不被挤到换行错位。
     · ✅ **机器已验**：`tests/test_report_spec.py` + `tests/test_reports_api.py` **119 passed**；
       新增变异 `B3b-1~4` 全红 · `reports_struct_check.js` **370** 条全绿 · 新增变异
       `OUT1`/`OUT5~OUT10` 七条全红 · 27 份合计 **1847** 条 / 变异 **1133** · `npm run build` 成功。
     · ⚠️ **未在浏览器里点过**：下拉、出厂模板保存路径、只出图时的预览与正文、对比图的实际渲染。

387. 🆕 **自由生成报告自动出图（图型按数据维度挑，⛔ 不写死柱状）**（2026-11-02，后端 `.py` + 前端 + CSS）——
     ⇒ ⚠️ 改了 `.py`（`report/free_plan.py` / `report/runner.py` / `utils/chart_spec.py` /
     `api/routes_reports.py`）⇒ **要重启 :8000**；前端产物 `index.QXTnbz1t.js`
     🔴 **以本条的哈希为准**，下面各条里的 `index.E-gnZMoA.js` 已被它取代。
     用户原话：「可以，但是能不能尽可能输出符合当前数据维度的图表呢？不能只是bar把」。
     · 之前为什么从来没图：自由生成的槽位没有 `dimensions` ⇒ 执行器回 1 行 1 列 ⇒
       `derive_spec` 找不到分类横轴 ⇒ 一张图都画不出来。
     · 现在：指标清单额外下发「时间列 / 可分组」（`free_plan.metric_dims`）；规划器可给槽位写
       `group_by`（`列` 或 `时间列@粒度`，粒度 day/week/month/hour4）。服务端按**该指标自己**的
       维度白名单逐个校验（`build_plan(..., dims_by_id=…)`，白名单由服务端算，⛔ 不信客户端那份）：
       写错/编造 ⇒ **丢掉维度、保留槽位**（缺图 ≠ 缺数），并在 `plan.notes` 里写「这一项不出图；
       分组维度 X 不在该指标的可用维度里」。SQL 型指标一个维度都不给，原因写「是 SQL 口径，
       分组要写在 SQL 里」。
     · 图型**不写死**：有 `group_by` 的槽位 ⇒ `chart={"auto": True,"time_axis":…,"additive":…}`，
       `chart_spec.pick_kind` 按数据挑 —— 时间轴且 ≥3 个点 → **折线**；可加总（`COUNT`/`SUM` 开头）
       且只有 1 根序列、3~6 项、全非负且不全为 0 → **饼图**；其余 → **柱状**。
       少于 3 个点不画折线（两点连线会被读成一段趋势）；均值/比率不画饼（那是换口径讲数）。
       🔴 模板显式写了 `type` 的路径**一个字节不变**（`pick_kind` 只在类型空/`"auto"` 时进）。
     · 抽屉规划预览：带分组的槽位多一枚「按 月 / 按 police_unit」小标签 —— 有它才会多一张图，
       ⛔ 别让用户以为那张图是意外。
     · 验：① 规划里出现「按 月」标签的指标 ⇒ 出件后该章有折线图，横轴是月份、标题=槽位名；
       ② 分类维度（如按单位）⇒ 柱状，>6 项或含负数 ⇒ 仍是柱状；③ 把 `group_by` 写成指标没有的列
       ⇒ 该槽位照常出数、没有图，抽屉备注里有一条「不出图」原因；④ SQL 型指标挂维度 ⇒ 同上且原因
       提到 SQL 口径；⑤ 深色下「按 月」标签可辨（底 `--c-surface`、字 muted）。
     · ✅ **机器已验**：`tests/test_report_free_plan.py` + `tests/test_chart_spec.py` 共 **64 passed**；
       `reports_struct_check.js` **351** 条全绿 · 新增变异 `FD6` 如期红 · 27 份合计 **1828** 条 ·
       变异合计 **1117** · `npm run build` 成功 → `index.QXTnbz1t.js`。
     · ⚠️ **未在浏览器里点过**；⚠️ **未对真实指标跑到出图那一步**（跑着的 :8000 还是旧进程，
       `POST /reports/free` 的 `group_by` → 图 这段没有任何端到端证据）。

386. 🆕 **自由生成抽屉改版**（收件对象两级下拉 / 决策润色魔法棒 / 自定义区间一键填，2026-11-01，前端 + CSS + `.py`）——
     ⇒ ⚠️ 改了 `.py`（`api/routes_query.py::polish_text` 多了可选 `mode`）⇒ **要重启 :8000**；
     前端产物 `index.E-gnZMoA.js`。用户原话：「这个抽屉编辑页面的ui还需要优化下 / 这个给谁看，我觉得需要
     支持自行编辑，默认加一些角色，通过两级下拉… / 支撑什么决策，提示词是不是可以让ai再润色一下，
     加个润色的魔法棒svg / 时间范围…自定义最好更方便用户选择」。
     · 收件对象：**所属行业 + 对应角色** 两级原生下拉（公安交管/交通运输/应急管理/城市治理/保险理赔/金融风控），
       角色末项「自定义…」⇒ 出现输入框自行填写；换行业自动换角色组；下方回显「报告写给：行业 · 角色」。
       提交仍是**一句拼好的 `audience`**（后端 `[:40]` 截断，前端 `MAX_AUDIENCE=40` 同口径）。
     · 决策/提示词各一根**魔法棒**（新图标 `Icons.wand`）：润色期间禁用，成功后写回**那一格**；
       服务端空回或请求失败 ⇒ 原文不动并写明原因。`/polish-text` 新增可选 `mode`（`decision`/`prompt`），
       ⚠️ 不传 = 旧行为（主仓指标定义那几处不受影响）。
     · 自定义区间：先给「近 7 / 30 / 90 天、本月、上月」五颗一键值，再两个日期框互相限位（`min`/`max`），
       旁注实时写「共 N 天（含首尾）/ 还差哪个日期 / 开始晚于结束」。
     · 版式（同日第二轮，用户：「可以分板块的呀。各方面一块」）：目标卡改成**一件事一张卡**——
       给谁看 / 支撑什么决策 / 时间范围 / 写作偏好 四张，各带图标方块 + 标题 + 一句旁注；
       卡底 `--c-surface-alt` ≠ 抽屉底 `--c-surface`（同 token 的卡会静默消失），卡里的输入框/下拉
       反而用抽屉底那一档（否则与卡底同色、看不出是个框）。
     · 🆕 同日第三轮（用户：「现在给谁看，行业也可以自定义呀」）：**行业下拉也加「自定义…」**——
       自填行业时角色切到一组通用角色（局领导/分管领导/科室负责人/业务岗/跨部门专班），仍可再自定义；
       两级拼成 `行业 · 角色`，超过后端 40 字上限时先截并写「（已按 40 字上限截断）」。
     · 验：① 换行业 ⇒ 角色下拉整组跟着换，且「报告写给」那行同步变；选「自定义…」⇒ 出现输入框并能把
       自由文字带进规划（规划里能看出读者变了）；② 只写半句决策点魔法棒 ⇒ 写回变完整，失败时红字说明且
       原文不动；③ 自定义区间点「近 30 天」⇒ 两个日期都填好、旁注写「共 30 天」；把开始日改到结束日之后
       ⇒ 旁注变红、点「先看规划」被拦下；④ 抽屉拉窄到 500px 左右 ⇒ 两块自动上下排、日期框不溢出；
       ⑤ 深色下两级下拉、魔法棒、旁注红字都可辨。
     · ✅ **机器已验**：`tests/test_polish_mode.py` 3 条（默认口径逐字节不变 / 未知 mode 回落 / 走同一张表）·
       `reports_struct_check.js` **350** 条全绿 · 新增 5 条变异 `FD1~FD5` 如期红 ·
       27 份合计 **1827** 条全绿 · 变异合计 **1116** · `npm run build` 成功 → `index.E-gnZMoA.js`。
     · ⚠️ **未在浏览器里点过**（含原生 `<select>` 浮层是否被抽屉裁切，本屏有过先例）。

390. 🆕 **报告文件格式（批 4 / 轴 C）**（计划级格式 + 导出补 pptx/md，2026-11-03）——
     ⇒ ⚠️ 改了 `.py`（`models/report_plan.py`・`report/plan_store.py`・`report/scheduler.py`・
     `api/routes_reports.py`）⇒ **要重启 :8000**；新增 alembic
     `e1b2c3d4f5a6_add_report_plan_format.py`。前端产物 `index.Qw2TI47W.js` 已重生成。
     · `report_plans.format` 三态：`""` = **跟随模板**（⛔ 不是"默认 docx"）；显式值才覆盖
       `spec.format`。计划列表 / 卡片写明格式，否则「跟随」与显式 PDF 在屏上看不出区别。
     · 保存时（新建与 PATCH 都按**改完之后的组合**）就拦冲突：模板版式非 `plain` 或开了封面，
       而计划格式不是 docx ⇒ 400；`resolve_plan_spec` 同一套规则再拦一次（人话原因进
       `last_error`，⛔ 不让它每期跑到导出层才炸）。
     · 导出弹窗补上 `pptx` / `md`（后端 `REPORT_FORMATS` 一直支持）；非 docx 仍只在
       通用版式 + 无封面时可选。「先试一次」在弹窗没动过时跟随**计划表单**的格式。
     · ✅ **机器已验**：pytest `test_reports_api` / `test_report_schedule` / `test_report_spec`
       = 137 passed · 新增变异 `C1~C3`（调度）与 `C4~C7`（接口）如期红 ·
       `reports_struct_check.js` **366** 条全绿 · 新增变异 `RFT1~RFT6` 如期红 ·
       27 份合计 **1843** 条全绿 · 变异合计 **1127** · `npm run build` 成功 →
       `index.Qw2TI47W.js`。
     · ⚠️ **未在浏览器里点过**：① 计划表单「导出格式」下拉的窄栏对齐与深色可读性；
       ② 选 PDF 保存后重开，下拉是否仍是 PDF；选「跟随模板」后是否回到空值；
       ③ 模板版式是公文 / 开了封面时选 PDF，确认保存当场 400 且提示可读；
       ④ 计划卡片「格式」一行在窄屏是否换行挤压；⑤ 导出弹窗里 pptx / md 在公文版式下
       确实灰掉、切回通用版式后可选；⑥ 实际按 PDF 计划跑一次，确认附件后缀是 .pdf。

389. 🆕 **报告输出形式三态（批 3）**（表 + 图 / 只出图 / 只出表，2026-11-03）——
     ⇒ ⚠️ 改了 `.py`（`report/spec.py`・`report/builder.py`・`api/routes_reports.py`）⇒ **要重启 :8000**；
     前端产物 `index.DczpXhbk.js` 已重生成。
     · `MetricSlot.output` 三态：`""`/`both` = 表 + 图（与历史逐字一致）· `chart` = 只出图 ·
       `table` = 只出表（声明了 `chart` 也不画）。`output` 与 `chart` 正交。
     · **只出图但画不出来 ⇒ 回落表格**，正文写「（图表未能生成：<原因>，已改用表格）」——
       ⛔ 不留一个只有标题的空章，也⛔ 不悄悄少一张表。
     · 两个结构编辑器各加「输出形式」下拉（跟随模板 / 表 + 图 / 只出图 / 只出表）；
       「跟随模板（…）」显示继承下来的实际档位（`/templates` 新增平行数组 `sections[].outputs`）。
       服务端 `_slot_extra` 对 `output` 做封闭集合校验（未知值保存即 400）。
     · 预览同口径：`preview` 槽位新增 `output`，前端在「只出图且图已生成」时不再画预览表。
     · ✅ **机器已验**：`tests/test_report_spec.py` 新增 2 条（只出图不出表 + 失败回落；
       只出表时渲染器**一次都不调**）· `reports_struct_check.js` **359** 条全绿 ·
       新增变异 `RV13`/`RV14` 如期红 · 27 份合计 **1836** 条全绿 · 变异合计 **1121** ·
       pytest `test_report_spec` / `test_reports_api` / `test_report_wizard` = 135 passed。
     · ⚠️ **未在浏览器里点过**：① 「输出形式」下拉在窄栏是否被裁；
       ② 选「只出图」后保存、重开编辑器值是否还在（「跟随」须是删键）；
       ③ 实际生成一份「只出图」报告，确认正文**没有**表格、且图表正常；
       ④ 故意让图画不出来（例如槽位无分组维度），确认回落表格 + 那句原因出现在正文；
       ⑤ 预览里「只出图」确实不再画表；⑥ 深色模式下两个下拉的可读性与对齐。

388. 🆕 **报告图表可控（批 1~2）**（向导预览选图型会落库 + 模板/计划结构编辑器逐槽位图型，2026-11-03）——
     ⇒ ⚠️ 改了 `.py`（`report/wizard.py`・`report/spec.py`・`api/routes_reports.py`）⇒ **要重启 :8000**；
     前端产物 `index.Cieze_h-.js` 已重生成。
     · 批 1：向导预览的图型下拉现在**写回候选**（`_rememberPvKind()`），确认后随 `items` 落库；
       打开预览时默认档取服务端 `preview.chart.default_kind`（⛔ 不再写死 bar）。
       服务端 `_clean_chart` 对 `type` 做封闭集合校验（auto/bar/line/area/pie，未知 ⇒ 400）。
     · 批 2：模板结构编辑器与计划结构编辑器各加一个**逐槽位图型**下拉
       （柱状 / 折线 / 面积 / 饼图 / 自动 / 跟随模板）；「跟随模板（…）」那一档会显示
       继承下来**实际是哪一档**（取自 `/templates` 新增的平行数组 `sections[].charts`）。
       结构/计划保存时服务端 `_slot_extra` 同样做图型封闭集合校验（写错字母 ⇒ 保存即 400）。
     · ✅ **机器已验**：`tests/test_report_spec.py`（未知图型抛 `SpecOverrideError`、`Pie`/`auto` 放行）·
       `tests/test_report_wizard.py`（显式饼图保留 / 裸折线补 auto / radar 400 / 无维度丢图 /
       形状提示 `time_axis`+`additive`）· `reports_struct_check.js` **355** 条全绿 ·
       新增变异 `RV11`/`RV12` 如期红 · 27 份合计 **1832** 条全绿 · 变异合计 **1119** ·
       pytest `test_report_spec` / `test_reports_api` / `test_report_wizard` = 133 passed。
     · ⚠️ **未在浏览器里点过**：① 两个新下拉在窄栏（左栏 302px、右栏配置区）是否被裁；
       ② 选完保存、重开编辑器后值是否还在（尤其「跟随模板」写回的是删键而非空对象）；
       ③ `跟随模板（柱状图）` 那行动态文字在改槽位名之后是否还指对槽位；
       ④ 深色模式下下拉底/字是否可读；⑤ 原生 `<select>` 浮层是否被容器裁切（本屏有过先例）。

385. 🆕 **报告槽位绑定预检**（「这条指标挂不上这个槽位」在选择面板里当场说，2026-11-01）——
     ⇒ ⚠️ 改了 `.py`（`api/routes_reports.py`）⇒ **要重启 :8000**；前端产物 `index.E-gnZMoA.js` 已重生成。
     用户报障：「为啥很多都拿不到数据的」—— 正文里是
     `⚠️ 缺数据：调用失败：请求被拒绝（400）。维度 不在表 case_account 的列里: 'case_type'`。
     · 根因：槽位有**两个互不相识的来源** —— 维度来自模板、指标来自选择面板，直到取数才相撞
       （另两种：SQL 型指标不能外挂维度；语义占位指标没有默认表）。
     · 现在：`POST /api/v1/reports/bindings/check`（与取数**共用** `build_metric_sql`，不另写判定）；
       打开选择面板 ⇒ 挂不上的候选**标红 + 禁点 + 原样写原因**；已绑定的跑不通 ⇒ 该槽位行下
       出现「这格取不到数：<原因>」；绑定一改、换模板、打开计划、向导落结果都会重判。
     · 验：① 选一个「涉案账户」类指标挂到带 `case_type` 维度的槽位 ⇒ 候选行变红、不可点、原因含表名；
       ② 手打进输入框（不经面板）同一个指标 ⇒ 槽位行下出现红字原因；③ 把有问题的绑定改掉 ⇒ 红字消失；
       ④ 断网/接口 500 时**不该**把候选全标红（预检没读到 ≠ 不可用）；
       ⑤ 深色下红字可读、禁用行与可用行**两档可辨**。
     · ✅ **机器已验**：`tests/test_reports_api.py` 两条新用例（三种崩法 + 模板下发 `dims`）通过 ·
       `reports_struct_check.js` **344** 条全绿 · 新增 5 条变异 `BC1~BC5` 如期红 ·
       27 份合计 **1821** 条全绿 · 变异合计 **1110** · build 成功 → `index.E-gnZMoA.js`。
     · ⚠️ **未在浏览器里点过**（本项即为该笔债）。

384. 🆕 **报告屏底部操作条按原型改版**（状态条两态 + 三颗同款按钮，2026-10-31，纯前端 + CSS）——
     ⇒ 只需**强刷页面**（产物 `index.E-gnZMoA.js`；未改 `.py`，不用重启 :8000）。
     用户原话：「后下角三个操作按钮是不是也需要参考下我发的代码，改一下」（`config.jsx` 的 `.actionbar`）。
     · 原来：左边一句灰字、三颗按钮里「预览（不发信）」是**纯文字**（无边框无图标）、
       「取消编辑」也是文字 —— 三个层级并存时纯文字那颗看着不可点，而它确实能点。
     · 现在：状态条按 `precheck.bad` **两态**（中性底 + `Icons.info` / 危险底 + `Icons.alert`，
       警示那截 `--c-warning-text` + 左分隔线）；三颗动作按钮统一 `tk-btn` 34px 描边 + 各带 14px 图标，
       实心只留给「保存」。
     · 验：勾掉必填项使校验不过 ⇒ 状态条变危险色且图标换成警示三角；框内三项齐全 ⇒ 中性色 + info 图标；
       三颗按钮在浅/深色下边框、图标、文字都可辨（深色下 `--c-surface-alt` 与 `--c-bg` 要分得开）；
       「取消编辑」仅编辑态出现、仍是描边无图标；保存中/生成中三颗的禁用态仍可辨认。
     · ✅ **机器已验**：`reports_struct_check.js` **339** 条全绿 · 新增 3 条变异 `AB1~AB3` 如期红 ·
       27 份合计 **1816** 条全绿 · `reports_struct_check.js` 变异 **281** · build 成功 →
       `index.E-gnZMoA.js`。⚠️ **未在浏览器里点过**（本项即为该笔债）。

383. 🆕 **报告屏 ④「运行设置」按原型改版**（周期芯片 / 时刻 / 下次运行 / 收件人渠道，2026-10-31，纯前端 + CSS）——
     ⇒ 只需**强刷页面**（`npm run build` 产物已重生成：`index.E-gnZMoA.js`；未改 `.py`，不用重启 :8000）。
     用户原话：「运行设置这个你可以参考我给你的代码，ui 设计下」（指 `docs/报告模块配置页优化原型/config.jsx`）。
     · 结构从「四行汇总卡、点开才看到控件」改成**名称一行 + 三张平铺小卡**：
       ① 周期（四颗芯片 每日 / 每周一 / 每月 1 号 / 自定义 + 时刻下拉 + 「下次运行」提示带 +
       5 段 cron 输入框）；② 收件人（chip + 添加框 + 「渠道：会话卡片 / 文件屏」）；
       ③ 呈现与提醒（视觉风格 / 封面页码 / 失败时通知，原样）。
     · 验：点「每周一」⇒ 下面的 cron 变成 `0 8 * * 1` 且「下次运行」写「保存后按…由服务端计算」；
       点「自定义」⇒ 光标进 cron 输入框、时刻下拉变灰；编辑一条 19:30 的计划打开，时刻下拉里
       仍有 19:30；右栏点「周期 / 收件人」⇒ 对应那张卡描边亮 1.6s；深色模式下三张卡底与屏面底可分。
     · ✅ **机器已验**：`reports_struct_check.js` **337** 条全绿 · 新增 6 条变异 `RL1~RL6` 如期红 ·
       27 份合计 **1814** 条全绿 · 变异合计 **1102** · build 成功。
     · ⚠️ **未在浏览器里点过**（芯片/下拉/点亮都是结构与脚本文本断言，没有真点一遍）。
382. 🆕 **报告屏编辑区四块**（顺序 + 组头色块 + 图标，2026-10-31，纯前端 + CSS）——
     ⇒ 只需**强刷页面**（`npm run build` 产物已重生成：`index.Bns6Zurm.js`；未改 `.py`，不用重启 :8000）。
     用户原话：「我觉得运行设置是不是放在这四块的最下方比较好」。
     · 顺序现在是：① 绑定指标槽位 → ② 模板结构 → ③ 叙述文风 → **④ 运行设置**（原来运行设置在
       第二位）。判据是「组头图标 / 摘要药丸的绑定顺序」那条 join 断言（实测
       `bindsState,structState,promptState,schedState`）。
     · 组头方块：**只有底有颜色**（① 蓝 / ② 琥珀 / ③ 红 / ④ 绿，饱和档 token 混 28%），
       图标线条四组**共用**中性灰 `--c-text-secondary`（用户：「svg 线条不需要颜色的」）；
       「完成」态不动方块，「待修」态只把底换成更深的琥珀。
     · 验：四块的标题次序 / 默认只展开第一块 / 从右栏点「运行周期」仍能滚到最下面那块并展开。
371. 🆕🔴 **报告屏「完全参照原型」整屏改版（2026-10-31，纯前端 + CSS）** ——
     ⇒ 只需**强刷页面**（`npm run build` 产物已重生成：`index.B4IbGZQ3.js`；未改 `.py`，不用重启 :8000）。
     用户原话：「你再次看下我提供给你的代码，就是报告模版配置页那个文件夹。你现在整个前端太丑了，
     你就不能完全参照我的来设计吗？」⇒ 以 `docs/报告模块配置页优化原型/` 为准，
     **推翻**更早几轮的口径（模板名 18px、搜索框 45px、去掉筛选药丸、文件夹条 38px）：
     ① 页头按原型 `pagebar`：衬线「报告」22px + 标签「模板由平台提供」+ 一句 lede，
        右上「自由生成」+ 刷新图标（刷新只在 loading 时禁用，`title` 说明它重读什么）；
     ② 左栏 **302px**：搜索框 / 向导按钮同高 34px；筛选行只剩「全部 N」计数，
        右端是 **26px 新建图标键**（`Icons.plus`，点击展开命名输入），
        「可用 / 缺模块」两档已按用户要求删除；列表脚「共 N 个模板 / 全部可用 | N 个缺模块」；
     ③ 左栏行回到原型 `tpl` 密度：透明描边 + 6px 行距 + `9/11/9/13` 内边距、
        标题 13.5px/600、元信息 11px、悬停/选中才出边与底和 `›`；
     ④ 右栏配置头：`id · V版本 · 平台/自定义模板` 的 crumb + 衬线 21px 标题卡
        （左上冷光，`--rp-*` token，深色有覆盖）+ 说明写满整卡；
     ⑤ 页内三 tab 只做切换（动作移到页头），计数徽标恢复（「运行记录」不显示计数）。
     ✅ **机器已验**：`reports_struct_check.js` **327** 条全绿 · 变异 **267/267 如期红**
        （14 条旧锚点/旧口径已重写：RM9、RS4-5、RE6、WI14、GRP11、RU14、RF5、RF6、
        RI1、SR13、SR10、SR7、SR8、FG2）· 27 份合计 **1804** 条全绿 ·
        变异合计 **1091** · build 成功（`index.-tZ-Wqzx.js`）。
     🆕 **同日追加（用户：「新建空白模板只是一个 svg 放在这行右侧；可用与缺模块可以删掉」）**：
        新建入口从整行文字链改成筛选行右端 **26px 图标键**；「可用 / 缺模块」两档连同
        `tplFilter` / `RAIL_FILTERS` / `railFilterCount` 整块删除，`visibleTemplates` 只剩搜索。
        判据改成**行内关系**（同一行：1 个「全部」计数 + 1 个 `.rpt-newtpl` 图标键），
        RI1 / NB1 随新形状重写并各自如期红（`--only` 实跑）。
     🆕 **同日再追加（用户：「自建模板改名与删除放在模板列表这一侧，删除按键武装删除，
        改名双击即可」）**：左栏行外包 `.rpt-item-wrap`（行仍是 `<button>`，⛔ 内嵌
        `<input>` / `<button>` 会被浏览器丢掉）；行右侧 22px `.rpt-item-del`，
        第一次点击只把 `delArmedId` 记成该模板 id（键变红 + 写「确认删」），第二下才真删；
        双击行名展开 `.rpt-item-rename`（Enter 确定 / Esc 取消）——
        ⚠️ **第六轮已改成就地编辑**，这条只留作沿革。
        右栏原来的「改名 / 删除」两颗键已删。`TM4`/`TM5` 锚点改到新入口、新增 `TM6`
        （武装闸门），`RM2` 跟到新行标签、`RM4` 改成只在计划表子树里数武装按钮。
        判据 **320 → 321**、变异 **250 → 251**。
     🆕 **同日第五轮（用户：「这个自定义的标志能不能弄的好看点啊，就是自建模版这个」）**：
        左栏「自定义」角标从 10.5px 描边小字改成**实底药丸**（999 圆角、`--rp-primary-100`
        底 + `--rp-primary-200` 描边 + `--rp-primary` 字）；「个人」角标同步改成 accent
        浅底实底，两者靠色相分开。底色只用 `--rp-*` / `--c-*` token（深色有整套覆盖）。
        判据 **321 → 322**（新增实底药丸一条）、变异 **251 → 252**（`GRP5` 锚点跟到新规则、
        新增 `GRP12`）。本轮只改 CSS ⇒ 不需要 `npm run build`，强刷即可。
     🆕 **同日第六轮（用户：「这个改名称，双击之后能不能直接在原名称处修改呢，
        不需要在下方重新加个编辑输入框」）**：编辑态整条行换成 `div.rpt-item-edit`
        （`<input>` 是交互内容，HTML 不允许出现在 `<button>` 里），输入框就落在名字
        原来的位置，`nextTick` 后自动聚焦并全选；行下方那个 `.rpt-item-rename` 盒子删除，
        编辑时隐藏删除键。判据仍 **322** 条（改名那条重写）、变异 **252 → 253**
        （新增 `TM7` 自动聚焦）。build `index.Cqw9DXxu.js`。
     🆕 **同日第七轮（用户：「为啥自定义的模板要单独弄一块文字，显示 把「模板结构」的
        结构存进这份模板 / 一句说明「还没改过结构」/ 编辑模板结构 / …」）**：
        「把「模板结构」的结构存进这份模板」改成**只在计划级「模板结构」被改过
        （`struct` 非空）时出现**；常驻的灰按钮与「还没改过结构」那句提示删掉。
        判据 **322 → 323**、变异 **253 → 254**（新增 `TM8` 常驻键）。build `index.CmZcIGlL.js`。
     🆕 **同日第八轮（用户追问：「为啥还是有：编辑模板结构 / 保存后，跟随它的计划下一期
        生效」）**：「编辑模板结构」从卡片下面单独一行收进**模板卡底部**（与出厂模板
        「另存一份可改的副本」同一位置），那句说明删除、后果改放按钮 `title`；
        `.rpt-tplstruct` 只在展开时渲染（收起后不留分隔线与空白）。判据数不变、
        变异 **254 → 255**（新增 `TM9` 收起后留容器）。build `index.DZlUOrHC.js`。
     🆕 **同日第九轮（用户：「那么这个『编辑模板结构』是否可以去掉呢」）**：
        管理员（`canPlan` 即 level>=100）能看见 ③「模板结构」，改完点「存进这份模板」
        就能写回模板本体 ⇒ 卡片底部那颗「编辑模板结构」只留给**看不见 ③ 的普通用户**
        （条件 `!canPlan && canEditTpl`，顺带修掉"别人的空间模板上点了没反应"）；
        左栏新建提示与建完回执按角色分文案。③ 的起手值改成与模板自身编辑器**同源**
        （原始 `structure`），槽位对象上的维度/图灌进 `wizSlotMeta`、槽位改名跟着搬 ——
        否则管理员走 ③ 存回模板会把槽位配置**静默清空**；「存进这份模板」同时补上非章节键
        的合并（PUT 整体替换，只发 `{sections}` 会把 `title_template`/`format`/`layout`
        静默重置）；③ 组头在自定义模板且未改结构时写「模板自带结构」（⛔ 再叫「出厂结构」）。
        判据 **323 → 325**、变异 **255 → 259**（新增 `NB10` 管理员也显示、`NB11` 不取原始
        `structure`、`NB12` 改名不搬元数据、`NB13` 只发 `{sections}`；`NB3` / `RS4-5` 锚点
        跟到角色分流的回执）。build `index.CaP8aCeu.js`。
     🆕 **同日第十轮（用户：「结构 … 是不是都有必要留着」+「和上方文字描述空一行」）**：
        卡片信息排删掉「结构」项（上方两枚来源标签已经说过可编辑与否，屏上两处并排
        等于塞了两份状态）；空值项不再占位 —— 没有建议周期就不出现「默认周期」，
        一条计划都没有就不出现「最近使用」（`计划 0 条` 已经答了）；
        信息排与说明之间留 `--space-5`（16px，8~10px 时两段仍糊成一块）。
        判据数不变（信息排那条重写）、变异 **259 → 262**（`SR19` 改成"结构项塞回"，
        新增 `SR34` 空周期占位、`SR35` 空计划占最近使用、`SR36` 间距退回 10px）。
        build `index.CaP8aCeu.js`。
     🆕 **同日第十一轮（用户：「这是啥意思」⇒「嗯嗯」）**：「绑定指标槽位」组头原来由
        三句话讲同一件事（说明句「…没绑上的槽位在报告里标「缺数据」，不会写 0」+ 段选
        「没绑上的槽位，报告里 / 标「缺数据」 / 写 0」+ 行尾「「写 0」不提供 —— …」）。
        压成一句：说明句改为「没绑上的槽位会标「缺数据」，不会当成 0」，行尾那句连同
        `.rpt-policy-why` 的 CSS 一并删除 —— 禁用档的原因只留在按钮 `title` 上（悬停给）。
        判据数不变（说明句与段选两条改写）、变异 **262 → 263**（新增 `RQ3b` 把行尾句加回来）。
        build `index.BNuAe9MV.js`。
     🆕 **同日第十二轮（用户：「上面一句话已经描述了，这是不是可以删掉了」）**：
        段选整组删掉 —— 它只有一档真能选（另一档永久禁用），摆在组头不是控件，
        而是把说明句再说一遍；`.rpt-policy` / `.rpt-seg*` 五条 CSS 规则一并移除。
        那组标记 + 行为（槽位空 ⇒ 标「缺数据」，**绝不写 0**）仍由说明句与判据把守。
        判据数不变（段选那条改判「源码与 CSS 里都不许再出现那组段选」）、变异仍是 **263**
        （`RQ3` 改成"把整组做回组头"、`RQ3b` 改成"说明句丢掉「不会当成 0」"；
        `RI2` 表情锚点跟到说明句）。build `index.CtbAfdry.js`。
     🆕 **同日第十三轮（用户：「这个默认的模板，里面的模板结构应该不允许修改吧；
        只有自己复制一份出来，才能看到模板结构，是不是更加合理呢」）**：
        出厂模板（`cur.editable === false`）的 ③ **锁成只读** —— 只列章节与槽位芯片，
        唯一动作是「另存一份可改的副本」（⛔ 不再出现「改成自定义结构」与章节输入框）；
        组头摘要写「出厂结构（只读）」。④ 的两遍式下拉在出厂模板上同时禁用
        （拨它必须把结构固化到计划上；`editStructure` / `onTwoPass` 各加一道守卫）。
        卡片底部那句提示改成「出厂模板的章节只读；另存后在副本上改，改完给新计划用」——
        旧的「只改一份计划不用另存」已经变成假话。判据 **325 → 326**（新增出厂只读那条；
        右栏结构卡的三条改判**只扫 `<aside>`**，否则 ③ 的同一套标记会让 SR31/SR33 假绿）；
        变异 **263 → 265**（新增 `TM3b` 出厂只设闸、`TM3c` 两遍式不锁；`TM3` 锚点跟到新提示；
        `SR33` 锚点加行首换行 —— 否则 20 空格锚点会切到 ③ 那行）。
        build `index.B4IbGZQ3.js`。
     🆕 **同日第十四轮（用户：「相关的提示词需要显示出来啊，只读没问题，但是可以学习看看」）**：
        只读分支在章节名与槽位芯片下面**列出每章的写作要求**（`narrative_hint`）：
        有叙述的章写「写作要求 + 正文」，没填的明说「（没写 —— 模型只按文风与本报告的数据
        自己组织）」；不写叙述的章写「不写叙述 / 这章只出指标，没有模型写的文字」。
        ⛔ 这一支仍然零输入控件 —— 只读 ≠ 藏起来，但也不是能改。判据 **326 → 327**
        （新增「只读也要显示写作要求」一条）、变异 **265 → 267**（新增 `TM3d` 把写作要求删掉、
        `TM3e` 把底写死成浅色 hex ⇒ 深色下整块消失）。build `index.-tZ-Wqzx.js`。
     🆕 **同日第十五轮（用户：「默认的提示词是不是也该优化一下，要符合报告的要求吧，
        各个行业都需要严谨切实」）** —— ⚠️ 改了 `.py`（`report/narrative.py` 的 ① 合规红线 +
        `report/spec.py` 的 41 条出厂 `narrative_hint`）⇒ **请自己重启 :8000**，再强刷页面。
        红线重写成一份可自查的口径：数字与表里逐字一致（不换算、不改小数位、不四舍五入）、
        先结论后依据、不猜原因动机责任人、不预测下一期、无据程度词禁用、每段最多引 5 个数、
        口径没给不许自己补；同时去掉 `⛔` / `**`（④ 折叠里会原样显示这段文字）。
        10 份出厂模板的每章写作要求全部重写（每章写清「回答什么」+「边界在哪」）。
        判据 `tests/test_report_prompts.py::test_the_redline_keeps_the_rigor_rules`（变异 `RL1`，
        `--only` 实跑如期红）；`test_report_spec.py` 的 `C1-1` 锚点跟到新文案（实跑如期红）。
        报告相关 20 份 pytest / 388 条全绿。前端判据/计数不变（327 / 267）；build 未动。
     🆕 **同日第十六轮（用户：「现有的叙述文风，好像没必要加个口味吧，这个口味就是文风，
        然后把现有的文风删掉」—— 选定「界面 + 后端一起删」）**：
        「文风提示词」整层下线。④ 组改名「叙述口味」，只剩 **三档口味 + 两遍式 + 平台红线**；
        文风下拉、新建/编辑表单、`promptsErr`/`promptPicked`/`promptDraft` 状态、
        计划列表的「文风 / 文风提示词漂移」两行全部删除。
        后端：`report/prompts.py` 删除（`MAX_TONE_CHARS` 搬进 `report/narrative.py`）、
        `/reports/prompts*` 一整套端点删除，换成 `GET /reports/narrative`
        → `{redline, max_tone_chars}`；`compose_system(tone)` / `write_narrative(..., tone)`；
        `generate_report` 去掉 `prompt_id/prompt_version` 与 `narrative_prompt` 回执；
        计划 `prompt_id/prompt_version` 两列**保留不动**（库里旧行不删不迁移，只是没人读）。
        ✅ 机器已验：`reports_struct_check.js` **326** 条全绿（RM11/RM12 重写为
        「红线前端写死」「prompt_id 接回来」并 `--only` 实跑如期红；SG1/SG2/RJ3/SR32 实跑如期红）；
        27 份合计 **1803** 条全绿 · 变异合计 **1091**（本份仍 **267**）·
        pytest `tests/test_report_prompts.py` 9 条（新增 `test_the_style_prompt_endpoints_are_gone`
        与 `test_the_read_only_redline_comes_from_the_server`；变异 `STYLE1` / `REDLINE1` 实跑如期红）
        · 报告相关 9 份 pytest 172 条全绿 · build 成功（`index.DDCruxFe.js`）。
     ⚠️ **界面未验**（必须人眼看）：
     a. 页头在 **1512 / 1280 / 1080** 三档不折行、右上两键不压到 lede；
     b. 筛选行只有「全部 N」+ 右端 ＋ 图标：点图标展开命名输入、再点收起；
        新建成功后左栏出现那一份并**切到它**；屏上**没有**「可用 / 缺模块」两档；
     c. 左栏行在浅色下是「一张卡里的条目」而不是六行裸链接；悬停才出 `›`，选中是左侧 3px 竖条；
     d. 右栏 crumb 的 `id · V版本 · 平台/自定义模板` 三项都读得通，标题是衬线且比正文明显；
     e. 深色下页头/左栏卡/右栏标题卡/说明/药丸五处的底与字都可辨，没有「混白」；
     f. 1080 宽下左右两栏（302 + 1fr）不出横向滚动，窄屏下说明自然换行；
     g. 「运行记录 / 计划」两页行数多时**各自滚动**，页头与 tab 钉住不动；
     h. **双击**自建模板行名 → **名字原地变成输入框并自动全选**（没有下方新增的盒子，
        行高与其它行一致；Enter 保存 / Esc 取消 / 点别处取消），改完左栏那行与右栏标题
        **同时**换名；双击出厂模板**不**弹输入框；
     i. 自建模板行悬停 → 右端出现删除图标；**第一次点只变红写「确认删」**，
        第二下才删；先点 A 再点 B 时，B 只是被武装、**不会**把 A 删掉；
        删除键只在行的 `act` 态出现，点它**不会**顺手切换选中；
     j. 右栏不再有「改名 / 删除」按钮；深色下武装红底与「确认删」白字可辨；
     k. 左栏「自定义」是**实底蓝药丸**（不再是描边灰字），「个人」是 accent 浅底药丸，
        两枚并排看得出是两件事；**选中行**上两颗药丸仍在（底与选中底不同一档，不消失）；
        深色下两颗药丸的底/边/字都可辨，没有「混白」或与行底糊成一片；
     l. **管理员**（level>=100）选中自定义模板时，卡片底部**没有**「编辑模板结构」，
        改结构只走 ③「模板结构」+「存进这份模板」；**普通用户**选中自己建的模板时，
        卡片底部才出现那枚「编辑模板结构」文字动作（与出厂模板的「另存一份可改的副本」
        同位置），卡片下面**不再有**单独的动作行或说明文字；悬停按钮能看到
        「保存后，跟随这份模板的计划下一期开始用新结构」；
     m. 普通用户点「编辑模板结构」展开：编辑器上方**没有**那条按钮/说明行，卡片与编辑器
        之间有且只有一条分隔线；点「收起结构编辑」后分隔线与空白**一并消失**；
        去 ③「模板结构」改成自定义结构后回到这份模板，卡片下方才会出现
        「把「模板结构」的结构存进这份模板」；
     n. ③ 组头在自定义模板且未改结构时写「**模板自带结构**」（不再是「出厂结构」）；
        在一份槽位带维度/图的模板上点「改成自定义结构」→ 改一个槽位**名字** →
        「存进这份模板」后重新打开，维度/图仍在（没有被静默清空）。
     o. 卡片信息排只留有信息量的项：没有建议周期 / 一条计划都没有时，整排只有
        「版式 · 计划 0 条」；屏上**没有**「结构」项、也没有「未建议」字样；
        有建议周期时多一项「默认周期」，有计划时多一项「最近使用」；
        信息排与上方说明之间有一行明显空隙（不是 8~10px 的贴脸距离）。
     p. 「绑定指标槽位」组头**只有一行说明**：「槽位决定这份报告在本空间里取哪些数。
        没绑上的槽位会标「缺数据」，不会当成 0。」—— 屏上**没有**段选、**没有**
        「写 0」这一档、也没有第三句解释；说明句在一行内读完（1512 档不折成两行）。
     q. 选一份**出厂模板** → ③「模板结构」：组头摘要写「出厂结构（只读）」；
        展开后是章节列表（编号 + 章名 + 槽位芯片 + **每章的写作要求**）和一颗「另存一份可改的副本」——
        **没有**「改成自定义结构」、没有任何输入框。④ 的「撰写方式」下拉**不是灰的**
        （2026-10-31 第十七轮起对出厂模板也开放，理由见 t）。点「另存…」→ 命名 → 确定 →
        切到副本上，③ 这时才出现「改成自定义结构」。
        卡片底部那句提示读作「出厂模板的章节只读；另存后在副本上改，改完给新计划用」。
        每章下面还有一块**写作要求**（只读引文样式）：有内容的直接读到原文，没写的写「（没写 ——
        模型只按文风与本报告的数据自己组织）」，不写叙述的章写「不写叙述」；深色下这几块的底
        与字都可辨（⛔ 与卡面同色 ⇒ 整块静默消失），这一支**没有任何输入框**。
        文案已换成新版（2026-10-31 第十五轮）：每章先写「回答什么」再写边界，读起来像一条
        可照抄的写作要求；⛔ 不该再看到旧版那种「只做定性描述，不要自己算数字」的一句话。
     r. ④ 展开「平台红线（只读，每次都会自动附加）」：**整段中文**，逐条 1~8，屏上**没有**
        `⛔` 或 `**` 这类符号；第一条说的是「只输出一个 JSON 对象」，不再出现「逐字照抄」带星号的样子。
     s. （2026-10-31 第十六轮）④ 组内**没有**文风下拉、**没有**「＋ 新建我的文风」、
        **没有**任何提示词管理表单；三档可点、撰写方式下拉仍在、红线折叠仍在；
        计划列表行只剩「· 文风：xxx」，没有漂移那一行；保存/试跑/连叙述预览都不再带
        `prompt_id`（接口不再认它）。
     t. （2026-10-31 第十七轮）④ 组头写「叙述文风」、摘要药丸显示当前档位（标准 / 简明 / 详实）；
        卡片标签与右栏配置摘要卡那一行都写「文风」（⛔ 不该再有「口味」两个字）；
        三张卡里选中那张：**描边 + 浅底 + 内描边 + 右上角 ✓** 四件齐（深色下也一眼看得出），
        未选中的两张只有普通描边；卡片内边距比之前松（字不贴边）、**卡片更高**（`min-height:68px`，内容垂直居中）；
        「撰写方式」下拉**在任何模板上都可拨**：出厂模板上选「逐章写，再写总述」⇒
        下方立刻出现「拨过它 ⇒ 这份计划的结构固化成自己的…」；再拨回「跟随模板」⇒
        那行**消失**，且计划不会再带着一份结构快照去保存（保存后重新打开仍是「跟随模板」）。
        下拉选项读作「跟随模板（现在是逐章写 / 整篇一次）」「逐章写，再写总述」「整篇一次写完」；
        ③「模板结构」在出厂模板上**仍然**只读（只有「另存一份可改的副本」）。
        ✅ 机器已验：`reports_struct_check.js` **327** 条 · 27 份合计 **1804** 条 ·
        变异合计 **1094**（本份 **270**；`TM3c` 改判「又被锁回去」、新增 `TM3g`/`TM3f`/`RJ4`
        均 `--only` 实跑如期红）· build `index.DlVmmRu3.js`（.vue 与 CSS，未改 `.py`）
     u. （2026-10-31 第十八轮，修用户报的「撰写方式刷新后为空」）刷新页面（**有一条未保存的
        草稿**时最容易复现）：④「撰写方式」显示「跟随模板（现在是…）」而**不是空白**；
        文风三档里「标准」是选中的；② 的「失败时通知创建者」勾选**保持**你上次的样子
        （默认勾上）。三处 `form` 重建（草稿 / 换模板 / 打开已存计划）现在键集合相等
        （判据比较集合，变异 `DF1`）；build `index.CnvCNXJ3.js`
     v. （2026-10-31 第十九轮，含三次订正，以下为最终形态）④ 块（编辑区）四组组头图标：
        **只有方块的底有颜色**（用户三次点名：先是「svg 外部填充的颜色」、再说
        「我说的是底色，然后 svg 线条不需要颜色的」）——底四档：① 蓝 `--c-accent` /
        ② 绿 `--c-success` / ③ 琥珀 `--c-warning` / ④ 红 `--c-danger`，各混 **28%**
        （18% 时琥珀与红都是同一个「米白」，用户前两轮报的就是这个）；**线条四组共用
        一个中性色** `--c-text-secondary`，深色下同样可辨、没有"混白"。
        **① 与 ③ 换成两枚新字形**——①「绑定指标槽位」是**准星**（`crosshair`）、
        ③「模板结构」是**清单**（`list`），不是把原来那两枚（三圆连线 / 数据库圆柱）互相对调。
        🔴🔴 **完成态一个字都不动方块**（`.done` 是常态：②③④ 一进屏就是它，一写底色
        四块身份色就被整排刷成同一种绿 —— 用户第一次改完看到「③④ 颜色一样」正是这个）；
        **待修态只换底**（琥珀 55%）。判据 `GI1`/`GI2`/`GI3`/`GI4`。
        build `index.Bns6Zurm.js`（顺序调整后重出；本轮之前是 `index.CnvCNXJ3.js`）

370. 🆕 **模板卡说明「写满 + 摘掉 ⛔」（2026-10-31，`.py` + CSS）** ——
     ⚠️ 改了 `src/octoever/report/spec.py` ⇒ **请自己重启 :8000**，再强刷页面。
     用户原话：「⛔ 模板本身不带任何域专属内容。 还是有icon啊，然后文字到了"指标"后面为啥空着，
     直接往后写啊。这一块不是一横条吗，又不只是编辑区的宽度」。
     本批改的两件：① `.rpt-tpl-desc` 撤掉 `max-width:88ch`（~660px 比卡片窄一大截 ⇒
     每行提前折行、右端空一片；说明是卡片里的一横条，宽度跟卡片走）；
     ② 出厂模板里**会画到屏上**的两类文字 —— `description`（卡片说明 / 左栏 `title`）
     与 `narrative_hint`（结构编辑器的「写作要求」）—— 摘掉所有 `⛔` 与 `**`
     （共 8 份模板 / 34 处；注释与 docstring 里的 ⛔ 照旧保留，那是仓库记号）。
     ✅ **机器已验**：`reports_struct_check.js` **320** 条（+1，`WI14` 如期红）·
        27 份合计 **1797** 条全绿 · 变异合计 **1074**（本份 **250**）·
        pytest `test_report_spec.py::test_factory_template_copy_carries_no_screen_markers`
        （`C1-1` 如期红）· build 成功（`index.Bl4Rmq0x.js`，仅注释改动、哈希未变）。
     ⚠️ **界面未验**（必须人眼看）：
     a. 模板卡那句说明**写满整张卡**——右端不再提前折行留白（1512 / 1280 / 1080 三档）；
     b. 说明里**没有** ⛔ / 星号，读起来是通顺的一句（「指标由调用时绑定（bindings），
        模板本身不带任何域专属内容。」）；
     c. 自定义模板结构编辑器里，每章「写作要求」输入框的默认值是干净文字
        （如「…只做定性描述，不要自己算数字」），**不带** ⛔；
     d. 左栏模板行的 `title` 悬浮提示同样不含 ⛔ / 星号；
     e. 深色下说明那行字色仍是次级灰（`--c-text-secondary`），写满后不与规格那排糊在一起。

369. 🆕 **「指标向导 · 配计划」这一屏的优化（2026-11-01，纯前端 + CSS）** ——
     ⇒ 只需**刷新页面**（`npm run build` 产物已重新生成：`index.a9Cw5HDO.js`）。
     本批改的六件：① 候选表 6 列 → 4 列（口径/维度降成指标格里的两行，`min-width` 760 → 0）；
     ② 页脚吸底（不透明底 `--c-bg`）；③ 第 3 步补**空态** + 正文里那颗「生成候选」；
     ④ 步进条标签带题号（①② / ③④⑤），第 4 步改名「确认并铺结构」；
     ⑤ 逐行重复的三句定长说明上提成表头下方一条图例；⑥ 四步各包一张卡（`.rpt-wiz-panel`）。
     🆕 **同日第二轮**（用户：「里面的描述都需要改一下，不要有什么icon」+「文字我看没有左右写满」）：
     ⑦ 向导屏内**摘掉所有图标**（空态那颗 sparkle、页脚那颗 refresh）；
     ⑧ 空态正文与第 4 步摘要**撤掉 `max-width`**（右半边不再空一片）；
     ⑨ 十处文案收短；顺手修掉一处**漏到屏上的 Markdown 星号**
        （起止时间那行原来显示 `**按哪个时间列**`，星号原样画出来了 —— 这是真文案 bug）。
     ✅ **机器已验**：结构检查 `reports_struct_check.js` **319** 条（+13）·
        27 份合计 **1796** 条全绿 · 变异 **WI1~WI13** 十三条如期红（`RW2` 锚点随后改动收窄）·
        变异合计 **1073**（本份 **249**）· build 成功（`index.Bl4Rmq0x.js`）。
     ⚠️ **界面未验**（必须人眼看）：
     a. 步进条上能看到 **①②** / **③④⑤** 前缀，窄屏折成两行时第二行**不被切掉**；
     b. 第 1 次进第 3 步（还没生成）看到「还没有候选」+ 正文里的「生成候选」，
        页脚**没有**第二颗同名按钮；点过之后页脚才出现「重新生成候选」；
     c. 候选 ≥10 条时把右栏滚到中间：页脚那条**始终贴底**、正文从它下面穿过**不透上来**
        （深色下也要看）；
     d. **窗口 1512 / 1280 / 1080** 三档：候选表**不出现横向滚动条**，「详情 / 预览」那颗
        按钮始终在可视区内；很长的口径表达式在格子里折行、不把表顶宽；
     e. 深色主题：步骤卡底（`--c-surface`）与页底（`--c-bg`）**分得开**，
        未到的步骤灰、当前步有主色边框、走过的步两档可辨；
     f. 四步的卡在切换时不留残影（`v-show`），已勾选的候选切走再切回**还在**；
     g. 屏内**没有任何图标**（按钮上只剩文字），且每段说明都**左右写满**同一张卡
        （⛔ 右边留一大片空白）；起止时间那行显示的是「先选「按哪个时间列」」，
        **不带星号**。

368. 🆕 **报告屏左栏 IA：向导改名 + 收门、「我的模板」置顶（2026-11-01，纯前端）** ——
     ⇒ 只需**刷新页面**（只改了 `.vue` + 产物 + 静态 CSS，没有 `.py`）。
     ✅ **机器已验**：`reports_struct_check.js` 306 条（本批 +0，改的是既有断言 + 变异）
        · 变异 SR3b / DG1b 全红（SR2 / SR3 / SR6 / SR8 / SR10 / DG1 锚点随改后重跑也全红）
        · 27 份检查合计 1783 条全绿 · `npm run build` 产物已重新生成。
     ⚠️ **界面未验**（必须人眼看）：
     a. 左栏分组顺序：**第一组必须是「我的模板」**（哪怕里面一份都没有 ⇒ 空组也在最上，
        且空态文案在）；后面才是各行业域组与「全部」；
     b. 「我的模板」里一份模板都没有时，⛔ 不要出现空白折叠块（应有灰字说明去哪建）；
     c. 搜索框下面那个按钮现在叫「**指标向导 · 配计划**」（⛔ 不再叫「向导建报告」），
        点开后**右栏**（不是浮层）标题是「用指标向导配计划」；
     d. 以**无计划权限**的用户（`canPlan` 为假，如分析员看「定期计划」被挡）登录：
        这个按钮**整颗不见**；切回管理员 ⇒ 立刻出现；
     e. 深色/窄屏（≤1080px）下按钮与搜索框不重叠、一行放得下（图标 + 七个字）。
     ⚠️ 未查（本批未动，留待后端批）：`/reports/wizard/confirm` 只挂模块闸并直接
        `add_metric`，绕开语义层的 `semantic` 权限与 `semantic_revisions` 审核。

367. 🆕 **从零新建模板（任何登录用户）+ 模板自身的结构编辑器（2026-11-01，**有 `.py` + `.vue`**）** ——
     ⇒ 先**重启 :8000**（`template_store.py` 改了空 `base_id` 的三条分支；
        前端产物已 `npm run build` 重新生成，`agent.css` 是静态文件不用重启也会生效）。
     ✅ **机器已验**：后端 `tests/test_report_template_blank.py` 12 条全绿 · 变异 BL-1~BL-7 全红；
        结构检查 `reports_struct_check.js` 306 条全绿 · 变异 NB1~NB9 全红；27 份检查合计 1783 条全绿。
     ⚠️ **界面未验**（必须人眼看，⛔ 别当成已验）：
     a. 以**普通用户**（非管理员、`canPlan` 为假）登录：左栏有「＋ 新建空白模板」，
        输入名字 →「确定新建」能建成；建完**自动切到那一份**并提示去「编辑模板结构」；
        重名 / 与出厂同名 / 超过 20 份时红字原因**原样**显示；
     b. 模板卡片里「编辑模板结构」展开：改章节标题 / 勾「让模型写一段」填写作要求 /
        增删槽位；**故意留一个空槽位名** → 保存键灰着并当场写原因（⛔ 不是点了才 400）；
     c. 保存后左栏与右栏同步刷新；再打开编辑器，槽位名与写作要求**还在**（不是被归一清空）；
        ⚠️ 特别验：带维度/图的槽位（从向导配过的那份另存出来的模板）改一章标题后保存，
        图配置**没丢**（`cur.structure` 原始差量那条）；
     d. 深色两套下：新建表单、结构编辑器输入框、分隔线、灰字提示四档可辨；
        窄屏 <1080px 下左栏「＋ 新建空白模板」与名字输入框不挤出横向滚动（输入框 `flex:none`）。
     ⚠️ 计划仍**不能**引用从零建的模板以外的麻烦：从零建的模板 `domain=""` ⇒ 归在「我的模板」组；
        它 `.py` 侧没有出厂结构可继承，`requires_modules=()` ⇒ 不会因缺模块变成灰色不可选。

366. 🆕 **涉案账户风险分析模板 + 公安包 1.1.0（反诈已并入）+ 冻结口径修复（2026-10-31，**有 `.py`**）** ——
     ⇒ 先**重启 :8000**（新模板要重新加载 `REPORT_SPECS`；口径修复与包合并都在 lifespan 里跑）。
     ⇒ 然后去「语义层配置」把**公安包更新到 1.1.0**（2026-11-01 用户拍板：反诈并入公安，
        目录里只剩一个包。1.1.0 新增 6 个指标：止付账户数 / 涉案账户数 / 破案数 / 已结案数 /
        已抓获嫌疑人数 / 在逃嫌疑人数）。⛔ 只重启不装包 ⇒ 新模板的四章会全是「缺数据」。
     ✅ **已在真库上验证的（不是界面观感）**：
     ```
     修复前：SELECT COUNT(*) FROM case_account WHERE freeze_status = '冻结'  → 0 行
     修复后：SELECT COUNT(*) FROM case_account WHERE freeze_status = 2       → 46 行
     repair_known_metrics() 第一遍：冻结账户数 1 行；第二遍：0 行（幂等）
     ```
     ⚠️ **未验**：
     a. 重启后模板列表出现「涉案账户风险分析」（公共安全组，公文/含封面），
        「更新公安包到 1.1.0」后四章都有数、两张图能画（银行柱状 / 风险等级饼）；
     b. 报告正文里**没有**受害人姓名/身份证/手机号/卡号；
     c. 装包后「冻结账户数」是否用**修好的库内行**（46）而不是新装的一份（同名会 skipped，
        所以库里仍是修复后的那行 —— 抽一条查 `default_filter`）；
     d. 深色/窄屏观感不限本批（本批零界面改动）。
     ⚠️ 公安包版本 1.0.0 → 1.1.0 后，已装空间会显示「可更新」；装配器按名字去重 ⇒
     装包**补得上** 6 个新指标与反诈那批术语/关联，但**修不了**同名错口径行（靠启动修复）。
     ⚠️ 存量空间里若有 `pack_id='anti-fraud'` 的行，重启时由 `merge_legacy_packs()` 就地改标到
     `public-security` 并合并装载记录（真库实测：三张表各 0 行，本次是空操作）。

365. 🆕 **报告左栏「文件夹条 + 卡片缩进」改版（2026-10-31，纯 CSS + `.vue` 模板，无 `.py`）** ——
     用户原话：「现在文件夹这么小，里面卡片又这么大，这也不好看啊」⇒ 把层级反过来：
     组头从 19px 的一行字变成 **38px 的条**（`--c-surface-alt` 底 + 边 + 计数药丸），
     卡片缩进 9px 并挂一条引导线（`.rpt-group-body`），卡片 72→**64px**、元信息 16→**14px**，
     标题仍是 **18px/700**（上一批用户明确要的，不让）。
     ✅ **2026-10-31 实测（Playwright，admin，1512×950，浅 + 深，零 console 报错；
     用响应拦截注入 `domain`/`domains`，因为 :8000 仍是旧进程）**：
     ```
     文件夹条：高 38px · 浅色底/边 + 药丸「2」11px 999px 圆角 · 组名 13px/600
     卡片区：margin-left 7px / padding-left 9px / border-left 1px
     卡片：padding 10px 12px · min-height 64px（实测内容高 69px）· 标题 18px/700 · 元信息 14px
     深色：条底 rgb(21,38,64)、边 rgb(26,40,60)、元信息 rgb(139,144,160)，三档可辨
     ```
     ⚠️ **未验**：
     a. 真后端数据下（重启后）页面观感与上面一致 —— 目前是拦截注入的 12 份模板；
     b. **收起组的条**与展开组的条在同一屏里的节奏感（现在收起组就是一条 38px，展开组多一块
        缩进卡片，上下留白是否均匀要肉眼看）；
     c. ≤1280 窄屏下组名 + 计数药丸是否挤压（组名已有 ellipsis，但药丸会先被推右）。
     ⚠️ 结构检查：新增 3 条判据（295 → 298）+ 3 条变异（222 → 225），另**重锚** `RF2` / `SR13`
     （旧锚点的 72px / 16px 原文已不存在 ⇒ 变异会**静默不匹配、照跑全绿**）；
     `DG3` 锚点从出现 6 次的公共串换成带 `.rpt-group-name{min-width:0;` 的整行。

364. 🆕 **个人模板（visibility）+ 左栏默认折叠（2026-10-31，**有 `.py` + 迁移**：
     `report_templates.visibility` / `POST|PUT|DELETE /templates` / `stores/app.js`）** ——
     ⇒ 先**重启 :8000**（新端点行为：普通用户另存默认 `private`、别的私有模板 403；
     迁移 `d5a7b9c1e3f5`，本地元库是 alembic 托管 ⇒ 要跑 `alembic upgrade head`）。
     ✅ **2026-10-31 实测（Playwright，admin，1512×950，浅色，零 console 报错；
     由于 `visibility` 是新列，用**响应拦截**注入一份 `visibility:'private', mine:true` 的模板后测得）**：
     ```
     初始：只有「选中项那组」展开（通用 aria-expanded=true），其余四组 aria-expanded=false
           —— 收起组的行**不在 DOM 里**（v-if，不是 v-show）
     点「金融」组头 ⇒ 该组展开、行出现；再点一次 ⇒ 收起（caret 旋转同步）
     搜索「金融」 ⇒ 只剩「金融 2」一组，aria-expanded 强制 true（搜索不认手动收起）
     点「我的模板」里的「我的私有周报」⇒ 通用组自动收起、我的模板组保持展开
     「个人」角标：文字「个人」，color/border = rgb(69,96,221)（accent，与「自定义」灰不同）
     右栏：自定义模板 + 有「设为空间模板」按钮（admin + private 才出现）
     ```
     ⚠️ **仍未验（重启后必须真数据再看一遍）**：
     a. 用**普通用户**另存一份 ⇒ 200 + `visibility=private`；**另一个普通用户**的列表里
        **看不到**它（两个账号各开一个 session 验，这一条只有真后端能验）。
     b. 普通用户要 `visibility=space` ⇒ **403**（⛔ 静默降级）；普通用户改/删**别人的**
        私有模板 ⇒ 403。
     c. 管理员「设为空间模板」⇒ 200，另一个普通用户刷新后**看得到**；重名时 400 且原因
        是"空间里已有同名"。
     d. 左栏「我的模板」组内的角标/折叠在**深色**下、以及 ≤1280 窄屏下的观感。
     e. 已存在的旧自定义模板迁移后 `visibility` = `space`（跑完迁移抽一条查一下）。

363. 🆕 **报告左栏按业务域分组 + 三份跨行业模板（2026-10-31，**有 `.py`**：
     `spec.DOMAINS` / `ReportSpec.domain` / `GET /templates` 的 `domains`）** ——
     ⇒ 先**重启 :8000**（否则服务端不下发 `domain`/`domains`，左栏会把**全部**模板归到
     「我的模板」，而**不报错**；三份新模板也不会出现在列表里）。
     ✅ **2026-10-31 实测（Playwright，admin，1512×950，浅色 + 深色，零 console 报错）**：
     因为当时跑着的 :8000 还是旧进程，用**响应拦截**注入 `domain`/`domains` + 3 份模板后测得：
     ```
     组序：通用(2) → 公共安全(4) → 金融(1) → 航运物流(1) → 我的模板(1)
     组头 11px rgb(107,112,128)，模板名 18px —— 层级一眼可辨
     搜索「金融」⇒ 只剩「金融1」一组 + 金融风控月报（跨组过滤、空组不渲染）
     ```
     ⚠️ **仍未验（重启后必须真数据再看一遍）**：
     a. 真后端下 `domains` 原样下发 + 三份新模板（经营周报 / 金融风控月报 / 航运运营周报）
        出现在各自组里；`数据质量巡检` 归「公共安全」（它引用的是反诈指标名）。
     b. **另存为副本**后的自定义模板仍留在**原行业组**（`apply_override` 继承 `domain`）——
        落进「我的模板」就是继承断了。
        ⚠️ **已被 #364 改写**：`visibility='private'`（普通用户另存默认私有）的模板
        **刻意**归「我的模板」；只有**空间级**自定义模板才按继承的 `domain` 落行业组。
     c. 窄屏（≤1280 / 窄左栏）下组头与计数不折行、模板名不被挤成省略号。
     d. 深色下组头计数药丸的描边对比度（截图看过，可读；建议肉眼扫一眼）。

362. 🆕 **指标候选面板：不再预高亮 / 回车不再偷偷绑第一条 / 再点能重开（2026-10-31，纯前端）** ——
     起因：用户「点击搜索框既出现下拉选项，又多出现个案件数量」「刷新之后还是在，相当于只有这个可选」。
     根因（`/tmp/pw/enterbind.js` 当场抓到的）：`pickIndex` 初值 `0` ⇒ 面板一开第一行就是高亮态，
     空草稿按回车走 `choosePick(opts[pickIndex] || opts[0])` ⇒ **什么都没挑就落一颗「案件数量」**，
     并写进 localStorage 草稿（`octoever.report-draft.v2.default.admin`）随刷新回来；
     另一个是面板关掉后焦点仍在输入框，`@focus` 不重放 ⇒ 再点一下纹丝不动。
     ✅ **2026-10-31 实测（Playwright，admin，1512×950，浅色，零 console 报错，已 `npm run build`）**：
     ```
     1-click-open          chips []  pick true   highlighted []
     2-enter-no-highlight  chips []  pick false            ← 回车不再绑
     3-click-again         chips []  pick true             ← 再点重开
     4-arrow-down          highlighted ["案件数量"]         ← ↓ 才高亮第一条
     5-enter-picked        chips ["案件数量"] pick false
     6-after-reload        chips []                        ← 不再"刷新还在"
     ```
     📌 **用户自己浏览器里那颗陈旧药丸还在**（它存在草稿里，不是代码 bug 长出来的）：点药丸上的 ×
     删掉一次即可，此后不会再自己冒出来。
     ⚠️ **仍未验**：
     a. **↑** 在无高亮时落到**最后一条**（代码里写了，这趟只探了 ↓）；
     b. Esc 关掉 → 再点输入框重开（这趟验的是"回车关掉 → 再点"，路径不同）；
     c. 深色 / 1280 窄屏下的候选面板（本批没碰样式，但面包板换了 bundle ⇒ 顺手扫一眼）。

360. 🆕 **报告屏编辑区三件事：满宽 / 输入框配色 / 必选标注（2026-10-31，**有 `.py`**：
     `api/routes_reports.py::_template_item` 的 `sections[].required`）** ——
     ⇒ 先**重启 :8000**（否则 `required` 不下发，屏上一颗签都不出现，而**不报错**）。
     ✅ **2026-10-31 实测（Playwright，admin，1920×1000，浅色 + 深色，零 console 报错）**：
     · ① 满宽：`.rpt-binds` 右缘 1382，`.rpt-editor-main` 右缘 1395 ⇒ 只差卡片内边距 13px
       （改前差 228px，"选择指标只占区域一部分"就是它）。
     · ② 配色：输入框 `rgb(255,255,255)`、行底与已绑药丸 `rgb(248,250,252)`（`--c-surface-alt`）✓。
     · ③ 必选签：`必选` 4 颗 / `可选` 1 颗（**用响应拦截注入 `required` 验的** —— 当时跑着的
       :8000 还是旧进程，字段没下发；重启后必须用真数据再扫一眼）。
     ⚠️ **仍未验**：
     a. **重启后**的真实 `required`：出厂模板里 `分项指标` / `关键字段空值率` / `已逻辑删除记录数`
        这三处应显示「可选」，其余「必选」（⛔ 别把"缺键不渲染"当成"都是必选"）。
     b. ② 运行设置 / ③ 模板结构 / ④ 叙述文风三张卡撤掉 720px 后的观感（这趟只截到 ① 和 ② 的上沿）。
     c. 1512 及 1280 窄屏：满宽后输入框会不会过长、行内「必选」签在窄屏是否把标题挤成省略号。
     d. 深色下 `.rpt-bind-req.opt` 只有描边没有底 —— 截过图，10.5px 小字在 2x 缩放里可读，
        但仍建议肉眼过一眼。

359. 🆕 **BR-6 ①②：上期对比 + 日报改投正式报告附件（2026-10-29，**有 `.py` + 新列**：
    `report_runs.binding_sig`）** —— ⇒ 先**重启 :8000**，本地再跑 **`alembic upgrade head`**
    （服务器腿走 `_ensure_columns`，不用手跑）。新列没建时那条链路**不会报错**，只是永远"没有上期"。
    ① 报告屏（同一模板、同一绑定）第**二**次生成 ⇒ 预览里那一行写「上期对比 · 「<列名>」：
       <上一期的期次>」，并给出 `Δ` 百分比；**列名与期次必须都在**（只说"上期 1000→1500"没人知道指哪列）。
    ② 换一个绑定（或换模板）再生成 ⇒ **没有**这一行（⛔ 不是拿另一份当上期）。
    ③ 上一期那格是 0 ⇒ 写「上期为 0，不计算变化率」，⛔ 不出现 `NaN%` / `+Infinity%` / `+0.0%`。
    ④ 值是文本/日期列 ⇒ 不出对比（⛔ 摆成"变化"）；同一期内跑两遍 ⇒ 也不出。
    ⑤ 深色主题下那一行的**底色与卡片不同档**（它走 `--c-bg`）—— 与卡同底就说明改错了 token。
    ⑥ 门户「设置 › 定时邮件推送」：多出**「看板」**与**「日报模板」**两个下拉。看板项带卡数；
       模板项带「N 个结果槽位」；没有结果槽位 / 依赖模块未开通的选项**灰着**，且**选项文字里写了原因**。
    ⑦ 只勾「启用定时推送」但没选模板 ⇒ 红字提示「不会发送」（⛔ 什么都不说就让人以为配好了）。
    ⑧ 配齐（看板 + 带结果槽位的模板）⇒ 收到的邮件**带 docx 附件**、能直接在 Word 里打开；
       正文含「本报告按「<看板策展人>」的数据权限取数」与运行记录那几行。
    ⑨ 看板没有策展人（无主看板）/ 策展人已停用 ⇒ **一封都不发**，管理员收件箱里有原因 + 审计一条。
    ⑩ 用一张**当前用户无权**的卡片 ⇒ **整封不发**（⛔ 跳过那章交出一份少一章的报告），
       收件箱里的原因写「看板取数被拒：<detail>」。
    ⚠️ 装置：`test_email_daily_identity.py` 13 条 / E1~E8 全红 · `test_report_compare.py` 10 条 /
    C1~C12 全红 · `reports_struct_check.js` 164 条 / RC1~RC4。这些只证明**形状**，观感与真 SMTP 未验。

358. 🆕 **报告向导路径-A 批 6：审计详情 A1~A7（2026-10-29，**有 `.py`**：
    `report/store.py::get_run` 新增下发 `plan_id`，无新迁移）** ——
    ⇒ 先重启 :8000，再刷新报告屏。
    ① 从**计划**跑出来的那份报告 ⇒ 审计详情头部出现「计划 #<id>」；从「先试一次」跑出来的
       ⇒ **没有**这个 chip（⛔ 不是空 chip / 不是 `#undefined`）。
    ② 概要页六格统计：有缺口/有脱敏时数字与下面明细对得上；**判不了的那几格写「未知」**
       （例：数据权限没记录 ⇒ 权限那格是「未知」，⛔ 不是 0）。
    ③ 合规清单：没开两遍式叙述 ⇒ 最后一行写「核对没有执行」（⛔ 不是「通过」）；开了两遍式
       且零告警 ⇒ 写「已核对、无冲突」；有告警 ⇒ 数字与章内告警一致。
    ④ 产物那行：有文件 ⇒ 有一个带下载图标的链接，点了真能下到 docx；没有文件 ⇒ 写明没有
       （⛔ 不是点不动的灰链接）。
    ⑤ 章节页：每个槽位有编号，耗时那句**明确说「没有记录」**（⛔ 不出现按整次耗时均摊的数字）。
    ⑥ spec 页点「复制」⇒ 剪贴板里是完整 JSON；在 HTTP（非 https）访问时也要成功
       （走的是 textarea 兜底那条），失败时提示是「复制失败」而不是假成功。
    ⑦ 整块审计详情**没有任何可编辑控件**（输入框/下拉/可编辑区），手点各处都改不了东西。
    ⑧ 深浅主题下六格统计、合规清单、chip、下载链接都可读；窄屏（≤760px）六格折成两列不溢出。
    📌 装置：`reports_struct_check.js` 160 条（+8）/ 变异 RA1~RA6；
    `tests/test_reports_api.py` 40 条 / 变异 R3（2026-10-29 实测）。

357. 🆕 **报告向导路径-A 批 5：导出配置弹窗（2026-10-29，**有 `.py`**：
    `api/routes_reports.py` 新增 `layout`/`format`/`sign_off_unit`/`include_data_range`/
    `warnings_in_doc`，`report/runner.py` 的 `_sign_off` 可传入单位，无新迁移）** ——
    ⇒ 先重启 :8000，再刷新报告屏。
    ① 向导第 4 步点「预览」⇒ 预览面板底部出现 [导出配置] [审计详情]；没生成过时
       「审计详情」灰着且旁边写着「先试一次生成一次」（⛔ 不是点了没反应）。
    ② 点 [导出配置]：弹窗 860×640、内部可滚、头/底固定；版式/格式默认显示的是**当前模板**的
       选项（不是永远 plain/docx）；遮罩点一下**不关**，只有 ✕/取消关。
    ③ 版式选「正式公文」⇒ 格式里的 PDF 立刻灰掉并写原因；改回「通用版式」⇒ PDF 可选。
       有封面的模板同理（PDF 灰）。
    ④ 三项如实置灰且**旁边有原因**：自动目录 / 文末审计摘要 / 保存为计划 ——
       ⛔ 不要"能勾但没用"。
    ⑤ 取消「每章追加数据区间」后点「预览生成」⇒ 预览正文里那行「数据区间：…」**消失**；
       勾回来再预览 ⇒ 回来。⛔ 预览与导出必须是同一个状态。
    ⑥ 版式选「正式公文」、出具单位填「某某街道办事处」⇒ 确认导出 ⇒ 下载的 docx
       落款第一行是**填的那个单位**（不是空间名）；单位清空再导一次 ⇒ 回到空间名。
    ⑦ 告警策略选「仅页面」⇒ 生成的 docx 里**没有**「⚠️ 叙述核对」那一块
       （页面/审计详情里仍然看得到告警）。
    ⑧ 全程关掉弹窗、再点「先试一次」⇒ 版式仍是模板自己的
       （清空判定：没碰过导出配置时请求里 `layout`/`format` 是空串）。
    📌 装置：`reports_struct_check.js` 152 条（+10）/ 变异 RZ1~RZ6；
    `tests/test_reports_api.py` 39 条 / 变异 R1~R2（2026-10-29 实测）。

356. 🆕 **报告向导路径-A 批 4：屏上预览的叙述三态 + 章内告警（2026-10-29，**有 `.py`**：
    `api/routes_reports.py` 的 `/reports/preview` 新增可选 `narrative`，无新迁移）** ——
    ⇒ 先重启 :8000（不重启则响应里没有 `narrative_ran`/`narrative_warnings`），再刷新报告屏。
    ① 普通点「预览」（⛔ 不是"连叙述一起"）：**立刻**出结果（几秒内，不该等 20~45s）——
       等待说明 `@click="previewNow"` 又把事件对象当参数传进去了。
    ② 预览面板里那行字写「这一跑没有写叙述 ⇒ 数值核对没有执行」，旁边一颗
       「连叙述一起预览（调一次模型，约 20~45s）」：点它 ⇒ 按钮期间不可再点，回来后
       那行**变了**（有告警 ⇒ 琥珀色条；没告警 ⇒ 「通过」；模型失败 ⇒ 明确写「叙述没写成」）。
       🔴 三态必须分得开 —— 尤其**模型失败**那一次⛔ 显示成"通过"。
    ③ 有告警时：正文里**那一章**下面出现一行「⚠️ 本章叙述里有数字在数据里找不到出处：…」，
       且全局条点名"第 N 章"；没告警的章节**不该**出现这一行。
    ④ 深色主题下这两处告警都还看得见（底与卡面不同档、字不糊）。
    ⑤ 章节叙述正文按段落换行显示（`white-space:pre-wrap`），不挤成一坨。
    📌 装置：`reports_struct_check.js` 142 条（+4）/ 变异 RY1~RY4；
    `tests/test_report_preview.py` 18 条 / 变异 P4-1~P4-2（全绿/全红，2026-10-29 实测）。

355. 🆕 **报告向导路径-A 批 1：指标预览弹窗 M1~M6（2026-10-29，**有 `.py`**：`report/wizard.py`
    的 `_chart_preview` 现在一次返回三份 option，无新迁移）** ——
    ⇒ 先重启 :8000（下拉里的折线/饼图来自新字段 `preview.chart.options`），再刷新报告屏。
    ① 打开一条候选的「预览」：标题是 **「指标预览｜{名称}」**，默认停在**口径说明**，
       那一页有「统计粒度 / 时间窗口 / 状态」三行；跑不通的候选**横幅**写着原因（哪一页都在）。
    ② 执行 SQL 页：点「复制 SQL」⇒ 提示「已复制到剪贴板」，粘出去是那一条 SQL；
       在**非 https 的自建环境**里试一次（应走 textarea 兜底，⛔ 不要静默失败）。
    ③ 图表预览页：下拉切到折线/饼图 ⇒ 图**换掉了**（不是还画柱子）、无 console 报错；
       切到「表格视图」⇒ 显示那张样例表；某一种画不出来（例如两列数值选饼图）⇒
       明确写**这一种**为什么画不出来，⛔ 不是空白。深色主题下三张图都还在。
    ④ 底部三颗：跑不通 ⇒ 「确认选用」灰着且右侧那行字说明原因；跑通且未选 ⇒ 点「确认选用」
       **勾上**并关闭弹窗（左侧候选表对应行变成「✓ 已加入」）；再点「取消选用」⇒ 取消勾选。
    ⑤ 全程**不该**出现任何"保存成功"字样（这两颗只改内存）；关掉向导再打开 ⇒ 勾选已清空。
    📌 装置：`reports_struct_check.js` 132 条（+10）/ 变异 RV1~RV10；
    `tests/test_report_preview_modal_b.py` 6 条 / 变异 B-1~B-5（全绿/全红，2026-10-29 实测）。

354. 🆕 **BR-6 ③：看板报告导出 → 真 docx/pdf（2026-10-29，**有 `.py`**，无新迁移）** ——
    ⇒ 先重启 :8000（新的 `POST /api/v1/boards/{bid}/report/export` 要重启才在），再刷新看板页。
    结构断言测不了的部分（`board.html` 的 `downloadReport` 已钉「必须走服务端」）：
    ① 生成一份看板报告 ⇒ 点「PDF」：下载目录里**真的出现** `.pdf`（旧版这里只会弹打印对话框，
       **一个字节都没有**）；用阅读器打开，中文标题/表格/图都在。
    ② 点「Word」：文件是 **`.docx`**（打开不报"文件已损坏"），图上不是空白框；
       旧版给的是 `.doc`（后缀 Word、内容网页）。
    ③ 下载文件名是**中文标题**（不是 `board-report.docx`），Win/Mac 都不乱码。
    ④ 点下去到出文件之间按钮显示「生成中…」且不可再点（重复点击不该出两份）。
    ⑤ 故意造一次失败（例如把某张卡的图弄没了、或断开 :8000）⇒ **弹窗顶部出现一行红字**，
       写明原因（⛔ 不是静默、⛔ 不是只在 console）；深色主题下这行仍可读。
    ⑥ 没画出来的那张卡：文档里对应位置应看到 `[图表:xxx]` 字样（那是"这次没画出来"），
       ⛔ 不能是"什么都没有"。
    ⑦ 窄屏（<1080px）：导出按钮不被挤出可视区。
    📌 用例装置：`tests/test_board_report_export.py` 16 条 / 变异 BE1~BE7；
    `test_board_report_honesty.py` +2 条 / M14~M16（全绿/全红，2026-10-29 实测）。

353. 🆕 **BR-3：看板 → 正式报告（2026-10-29，**有 `.py`**，无新迁移）** ——
    ⇒ 先重启 :8000（新的 `POST /api/v1/reports/from-board` 与 `generate_report(source_note=…)`
    都要重启才在），再刷新看板页（`board.html` 是手写页，无需构建）。结构断言测不了的部分：
    ① 在看板上勾 2~3 张卡 ⇒ 选择条出现「生成正式报告 (n)」；点开**只有带「结果槽位」的模板**
       出现在下拉里（出厂四份都没有结果槽位 ⇒ 下拉可能是空的，这不是 bug：
       先用「另存/自定义结构」造一份带结果槽位的模板再回来）。
    ② 映射面板是 **n 张卡 n 个下拉**，每行写清「章节.槽位 ← 这张卡」；不选 = 「留空：按同名自动配」。
    ③ 🔴 提交后看**生成结果里的行**：必须与你刚才**以本人身份**在卡上看到的行一致
       （服务端重新执行了 SQL，⛔ 不是复用看板缓存）；换一个角色重试，行应当跟着变/被脱敏。
    ④ 一张卡都没选 ⇒ 400 且写明原因；绑到指标槽位 ⇒ 400 并**点名可选槽位**。
    ⑤ 某张卡跑不通 ⇒ 只在这一槽位写「⚠️ 缺数据」，其余照出；权限不足 ⇒ **整单打回**（不是跳过）。
    ⑥ 脚注有「来源：看板《X》第 N 张卡」；文档末尾有「详见 report_runs#<id>」。
    ⑦ 深色主题 / 窄屏（<1080px）下映射面板不溢出、下拉可点。
    📌 用例装置：`tests/test_report_from_board.py` 10 条 / 变异 F1~F5；
    `test_board_report_honesty.py` +4 条 / M11~M13（全绿/全红，2026-10-29 实测）。

352. 🆕 **报告屏 7c 余项：触发词「看板」/ 复制计划 / 收件人 chip / 回执下载（2026-10-29，**零 `.py`**，硬刷新即可）** ——
    结构断言已钉（`reports_struct_check.js` 109→**122**，变异 RT1~RT10 全红），剩下必须人工过：
    ① 运行记录里 `trigger=board` 的行显示「看板」，其余仍是「定时 / 手点 / 对话」。
    ② 计划行点「复制」⇒ 表单被填好、名字带「（副本）」、**计划列表没多一条**；
       此时直接点「保存计划」应新建一条（⛔ 不是把原计划改掉）。
    ③ 收件人：输入 `a@x.com` 回车 ⇒ 变成一颗 chip；再输两边带逗号/分号/空格的一串 ⇒ 拆成多颗；
       同一个邮箱再输一次**不会出现第二颗**；点 chip 上的 × 能删掉；**保存后刷新页面**仍在。
    ④ 点「先试一次」成功 ⇒ 回执里「下载这份」能存下 docx；「去「文件」屏预览」真的落在文件屏。
    ⑤ 深色主题下 chip 盒与输入光标可读；窄屏下 chip 换行不撑破表单。

351. 🆕 **报告屏 7c：「立即跑一次」（2026-10-29，**有 `.py`**；无新迁移）** ——
    ⇒ 先重启 :8000，再硬刷新前端（dist 重建为 `index.2hxG7jSx.js`）。
    `reports_struct_check.js` 98→**109** 条（变异 RP1~RP4 实测全红）+ `tests/test_report_plan_run.py` 8 条。
    结构断言测不了的部分，必须人工过：
    ① 计划行点「跑一次」⇒ 那一行**自动展开**，几秒后（报告要多等一会儿）展开区出现
       「已生成：<标题> · 运行记录 #runId · N 个槽位缺数据 · 产物归档在 <创建者> 的「文件」里」；
       期间按钮文字变「正在跑…」且**点第二下没反应**（⛔ 不叠第二次请求）。
    ② 🔴🔴 跑完去看计划行本身：**状态 / 上次跑 / 失败原因一个都没变**
       （这些答的是"定时那一次怎么样"；被手工试跑覆盖后就再也查不出上周到底跑没跑）。
    ③ 🔴 收件人**一封邮件都没收到**、也没有站内提醒 —— 手工跑只生成、不送。
    ④ 再跑一次同一条 ⇒ 运行记录里**多一条**（`trigger` 显示"人点的"），且列表自动刷新过
       （⛔ 要手动切 tab 才看得到 ⇒ 用户会以为没跑成、再点一次）。
    ⑤ 把模板结构改坏（或删掉自定义模板）再点「跑一次」⇒ 展开区红字点明原因
       **且计划没有被停用**（对比：定时那条会把计划自动停用）。
    ⑥ 非管理员（analyst）看不到/点不动这条路径的后果：直接打接口应当 403。
    ⑦ 深色主题下展开区那行回执可读；窄屏（<1080px）操作列五个按钮不换行挤爆行高。

350. 🆕 **BR-5：运行记录行「下载」产物（2026-10-29，**有 `.py` + 新迁移**）** ——
    ⇒ 先重启 :8000（启动兜底 `ensure_report_runs_columns()` 会补三列；想走迁移就先
    `alembic upgrade head`，两者幂等），再硬刷新前端（dist 重建为 `index.2hxG7jSx.js`）。
    `reports_struct_check.js` 90→**98** 条（变异 RB6~RB11 实测全红），但**结构断言测不了观感**：
    ① 造一条**有文件**的运行记录（报告屏「先试一次」成功后，运行记录最新那行）⇒ 明细列出现
       「下载 · 看审计 · #id」；点「下载」直接落盘，文件名 = 报告标题 + 扩展名（⛔ 不是 `file` / `download`）；
       **且审计详情没有被顺手开关**（`@click.stop` 的意义就在这）。
    ② 造一条**没有文件**的记录（升级之前跑的那条）⇒ 那行**没有**「下载」字样；
       直接手敲 `/api/v1/reports/runs/<那条 id>/file` ⇒ 404 + 一句「没有归档文件」，
       ⛔ 不是"没有这条运行记录"（已授权的人看到后者会以为记录丢了）。
    ③ 换个账号（同空间、非创建者、非管理员）手敲同一条 URL ⇒ 404，且详情文案与
       完全不存在的一个 id **逐字相同**（差异本身就是存在性探针）；
       管理员账号 ⇒ 能下。
    ④ 深色主题：`.rpt-dl` 用 `--c-accent`，与右边那截灰字分得开（写死 hex 时深色下会糊掉）；
       窄屏（<1080px）明细列不换行、不把行撑高。
    ⑤ 点在「下载」上时鼠标指针是手型、有 hover 下划线；点完回到列表**行仍保持原来的展开/收起态**。

349. 🆕 **报告屏 批 E：四步向导 + 候选表格化 + 起止时间（2026-10-29，**零 `.py`** ⇒ 硬刷新即可，
    ⛔ 不用重启 :8000；dist 重建为 `index.C9geydSC.js`）—— 界面零验证**：
    `reports_struct_check.js` 65→**90** 条（变异 RE1~RE8 实测全红），但**结构断言测不了观感**：
    ① 步骤条四格：当前步高亮、走过的步可点回去、没到的步灰着点不动；在窄屏（<1080px）四格**折成两行**
       而不是挤成一条 —— 折行后数字与标题仍要对齐（`<b>` 圆圈不许被压扁）。
    ② 四步来回切：第 3 步勾了几条 → 去第 4 步看摘要 → 回第 3 步，**勾选还在**、滚动位置**没被弹回顶部**
       （`v-show` 的意义就在这；`v-if` 的形态是"回来以后列表回到第一条"）。
    ③ 第 3 步的候选表：一屏能横着比口径/维度/试跑；跑不通的行左侧一条红边、原因在**同一行**；
       零行的行写「零行」；跑通写行数 + 「还有更多」；表宽超屏时**表内自己横向滚**（⛔ 整页跟着滚）。
    ④ 勾选框：跑不通的**点不动**（灰着）；勾上以后右列出现「✓ 已加入」；再点一下取消。
       ⛔ 勾一下没反应、或者勾了但「已选指标」计数不变 —— 两种都是 `@change` 写成了 `@click`。
    ⑤ 第 2 步的起止时间：**没选「按什么时间看」时两个日期框是灰的**；选了以后能填；
       只填一头 / 起始晚于结束 ⇒ 页内红字点名，且点「生成候选」「预览」「先试一次」都**不发请求**。
    ⑥🔴🔴 填了起止时间后：屏上预览与「先试一次」的取数**真的按这一段**（数字应与直接写 SQL 一致）；
       然后**保存成定期计划** ⇒ 下次定时跑**不按这段**（计划里没有 `time_range`）。
       ← 这一条是本批最容易做错也最看不出来的一条：存进去就变成"每周都取同一段"，
       而正文标题按计划周期写着"本周"。
    ⑦ 第 4 步摘要：八行键值（业务对象/关心什么数/按什么时间看/按什么分类/给谁看/已选指标/结构起点）
       对齐、长指标名不撑破右栏；填了日期时多一句「数据区间 … 只作用于现在这一次试跑」。
    ⑧ 深色主题：步骤条的「当前/走过/没到」三态**分得开**（当前是强调色边框 + 白底，
       ⛔ 四个实心色块平级）；表格斑马纹与 `.rpt-table` 一致、跑不通那行左边红条在深色下不刺眼。

348. 🆕 **报告屏 批 D：审计详情弹窗（2026-10-29，**零 `.py`** ⇒ 硬刷新即可，⛔ 不用重启 :8000；
    dist 重建为 `index.TdFmmx1d.js`）—— 界面零验证**：
    `reports_struct_check.js` 56→**65** 条（变异 RD1~RD4 实测全红），但**结构断言测不了观感**：
    ① 运行记录点一行（或回车）就弹审计详情，**不再在表格里展开**；同一行再点一次不会叠出第二层。
    ② **点遮罩不关**，只有 ✕ 与底部「关闭」能关；← 这条与预览弹窗同规矩（PRD §6）。
    ③ 五个 Tab 的观感：概要的键值两列在长错误信息下不被撑爆；章节与槽位里 `details` 展开 SQL 后
       弹窗体**自己滚**（⛔ 整页跟着滚）；缺口与告警的 ⚠️ 行、叙述调用的表在窄屏（<1080px）不横向溢出。
    ④ 深色主题：弹窗体（`--c-surface`）/ 内容区（`--c-surface-alt`）/ 槽位块（`--c-surface`）三层
       必须**分得开** —— 槽位块与内容区同 token 时会静默消失（本仓踩过）。
    ⑤ 老运行记录（批 A 之前跑的）：三个 Tab 应各写一句「本次运行没有保存…（早于审计落库的那一版）」，
       ⛔ 一个「0 条」都不许出现 —— 那是替一次没做过的检查背书。
    ⑥ 生效结构 Tab：JSON 换行正确、长结构不撑破弹窗；`spec_snapshot` 为空时写「没有留下生效结构快照」，
       ⛔ 渲染成 `{}`（看着像"结构是空的"）。
    ⑦ 从「已生成」回执点「运行记录 #id」：切到运行记录 tab 并自动打开那一条；那条不在最近 30 条里时，
       应先补进列表头（⛔ 弹窗开了、表里找不到它）。

347. 🆕 **报告屏 批 B：指标预览弹窗 + 两遍式开关（2026-10-29，**有 `.py`** ⇒ 先重启 :8000；
    无新迁移；dist 重建为 `index.BVWV-m2v.js`）—— 界面零验证**：
    `reports_struct_check.js` 43→**56** 条（变异 RB1~RB5 实测全红），后端 `_chart_preview` 3 用例 +
    变异 B-1/B-2 全红。但**结构断言测不了观感**，下面这些必须人工过：
    ① 候选卡「预览」：跑通的候选打开停在**口径说明**，跑不通的**直接停在样例数据**（原因写在那儿）；
       ⛔ 跑不通的也停在口径说明 —— 那看着像"这条没问题"。
    ② 弹窗**点遮罩不关**（PRD §6），只有 ✕ 与底部「关闭」能关；按 Esc 也不会关（本批没做 Esc）。
    ③ 四个 Tab 切到「图表预览」时图**真的画出来**：深色主题下**没有白板**、字与轴跟主题走；
       切到别的 Tab 再切回来能重画；连开十几条候选不卡（`mountOption` 的 dispose 有没有漏）。
    ④ 没有分组维度的口径 ⇒ 图表 Tab 写「这条口径没有分组维度…」，⛔ 一块空白。
    ⑤ 样例数据页脚那四颗：耗时 / 取回行数 / 数据权限 / **「未脱敏…」**；行数 >20 时写「还有更多」，
       ⛔ 把 20 当成总数。
    ⑥ ④「叙述文风」组里那颗「撰写方式」下拉：默认「跟随模板（现在是逐章写 / 整篇一次）」；
       模板自己开着时写「逐章写」。**出厂模板上也点得动**（第十七轮起；此前是灰的）。
    ⑦🔴 拨成「逐章写」的那一下：③ 的摘要变成「已改 N 章」（结构被固化）+ 一条提示；
       拨回「跟随模板」要回到原样（快照清掉）；再存计划 ⇒ 计划表「结构」列变
       「自定义（fork，不随模板变）」，生成时**真的走两遍式**
       （运行记录/审计里能看到两次 LLM 调用 —— 需要批 D 的界面，暂时看日志）。
    ⑧ 向导确认后，④ 那颗开关**已经是「开」**（PRD：新向导默认开），且不点它也能保存成功。
    ⑨ 窄屏 <1080px：弹窗宽度 `min(880px,100%)` 不被撑出横向滚动；表格列多时**表内自己滚**。

346. 🆕 **报告屏 批 A（后端）：开定时拦未确认指标（2026-10-29，**有 `.py` + 新迁移**）** ——
    `alembic upgrade head` 要跑到 **`f4b7c9d1e3a5`**（本地元库 alembic 托管；服务器 create_all 重启即建列）。
    入口零验证：在计划表单里绑一条**语义库里没有**的指标名 → 点保存（= 开定时）⇒ 页内红字点名那条指标
    （「这些指标还没确认到语义资产库：X」），⛔ 不是笼统的"保存失败"；把计划改成停用再存 ⇒ 能存进去。
    ⚠️ 审计三列（`gaps/llm_calls/spec_snapshot`）本批**只落库、没有界面** —— 别按"看不见 = 没做"判。


345. 🆕 **报告屏 S4b：模板来源 + 另存/存进模板/删除（2026-10-29，**有 `.py`** ⇒ 先重启 :8000，
     再删迁移后的库重建或跑 `alembic upgrade head`；dist 重建为 `index.Ai83SIw4.js`）—— 界面零验证**：
     `reports_struct_check.js` 已从 35 条加到 **43** 条（变异 RS4-1~RS4-5 实测全红），但**结构断言测不了观感**
     与"点下去真的发生了"。下面这些必须人工过：
     ⚠️ **先决条件**：`report_templates` 表要真的存在 —— 本地元库是 alembic 托管 ⇒ 不跑迁移就是
     整条"另存"能力 500；服务器是 `create_all` 腿（重启即建）。
     ① 左栏：自定义模板的名字后面有「自定义」小角标，出厂模板没有；**名字很长时角标不被省略号吃掉**
        （`.rpt-item-name` 现在拆成 flex 两个子项）；深色主题下角标可读，且**没有浅色底块**
        （只用了字色 + `currentColor` 边框）。
     ② 一份**结构坏掉**的自定义模板（例如直接改库把 `structure_json` 写成零槽位）⇒ 它**仍在列表里**、
        灰掉不可选、第二行写「结构不可用：…」，⛔ 不是从列表里消失。
     ③ 右栏模板头：出厂写「出厂模板（只读）」（橙框），自定义写「自定义模板」；深色下都可读。
     ④ 出厂模板下点「另存为自定义模板」⇒ **内联输入框出现在原处**（⛔ 不是浮层，也不该被 `.rpt-view`
        的滚动容器裁掉），名字默认是「原名（我的）」；空名字/重名要**当场**在页内给出原因。
     ⑤ 另存成功 ⇒ 自动**切到新的那一份**（右栏模板头变「自定义模板」）并有一条提示；
        ⛔ 留在出厂模板上（那样用户会以为没存成功，再点一次）。
     ⑥ 自定义模板下：先到③改结构（显示「已改 N 章」）→ 点「把③的结构存进这份模板」⇒
        ③ **回到「跟随这份模板」**（⛔ 仍写着"已改 N 章"，那会让下一次保存顺手存成 fork）。
     ⑦ 删除是两次点击：首击变「再点一次确认删除」，二击才删；**还被计划引用时**页内显示服务端
        点名的那句话（⛔ 不是笼统的"删除失败"），且模板**没有被删掉**。
     ⑧ 计划表里「结构」列写「跟随模板」/「自定义（fork，不随模板变）」，与后端 `follows_template` 一致；
        改一次模板结构后，跟随态那份下次生成**确实变了**，fork 那份**没变**。
     ⑨ 普通用户（`level < 100`）看不到整块模板写入口（另存/存进模板/删除），且后端也是 403。
     ⑩ 窄屏 <1080px：角标与两行文字不撑破左栏；另存的内联输入框不把右栏撑出横向滚动条。
     ✅ **2026-10-31 实测（Playwright，admin）· 并当场抓到一条上线起就没通的断线**：
     用户问「另存一份可改的副本貌似没有用啊」—— 不是"没用"，是**一次都没成功过**：
     `createReportTemplate` / `updateReportTemplate` 自己又 `JSON.stringify` 了一遍，
     而 `api()` 见到对象**本来就会**序列化 ⇒ 发出去的是 JSON **字符串字面量** ⇒ Pydantic 422
     `model_attributes_type`；`api()` 再把**数组**形状的 `detail` 塞进 `new Error()` ⇒
     屏上只剩 `[object Object]`。修好后**同一套流程重跑**：
     ④ 内联输入框在原处、默认名「原名（我的）」✓；
     ⑤ POST **200** → 自动切到新的一份、模板头变「自定义模板」、左栏多一行带「自定义」角标 ✓；
     ⑥ 改第 1 章标题 → 组头「已改 1 章」→「存进这份模板」**PUT 200**、回执「已存进这份模板…」✓；
     ⑦ 两次点击删除 → 左栏复原为 6 份（临时模板已清掉，未留垃圾）✓。
     ⚠️ **仍未验**：① ② ③（角标长名/坏结构灰显/深色模板头）⑧ ⑨ ⑩。
     ✅ **2026-10-31 第二轮实测（同一套 Playwright，admin，零 console 报错）**：
     · 「另存一份可改的副本」右边那句说明**真在屏上**：实测文案
       「改章节给多份计划共用时用；只改一份计划不用另存」。
     · 新增的**改名**：另存出「改名验证A」→ 左栏多一行 → 选中 → 「改名」→ 输入「改名验证B」→
       「确定改名」⇒ 左栏那行、右栏标题（`.rpt-tpl-title`）**同时**变新名字，
       回执「已改名为「改名验证B」。引用它的计划不受影响。」，`GET /templates` 也是新名字；
       随后 `DELETE` **200**，左栏复原为 6 份，无残留。
     · ⚠️ **仍未验**：改名输入框在**窄屏 <1080px** 下会不会把右栏撑出横向滚动条；
       深色主题下改名这组按钮的形状（沿用 `.tk-btn`，理论上无新样式，但**没截图**）。

343. 🆕 **报告屏 R4：向导并入右栏（2026-10-29，**零 `.py`**，硬刷新即可）—— 界面零验证**：
    本批把向导从浮层（`.ext-sk-mask`）搬成**右栏里的一个 `v-if="wizOpen"` 区块**
    （dist 重建为 `index.SauHcGct.js`；R5 同批补了 `checks/reports_struct_check.js`，但**结构断言
    测不了观感**，下面这些仍必须人工过）：
    ① 点左栏「向导建报告」⇒ 右栏变成向导，**左栏模板列表仍在**（⛔ 没有被遮罩盖住），
       矮屏（高 < 700）也不遮；
    ② 向导开着时点左栏另一份模板 ⇒ 向导**自动关掉**、右栏换成那份模板的编辑器
       （⛔ 不要让向导继续贴着旧模板生成）；
    ③ 点「关闭」⇒ 回到原来的编辑器；原来填了一半的绑定**还在**（⛔ 被清空）；
    ④ 第 ① 题的业务对象读不到时 ⇒ 一句「可选业务对象没读到：…」+ 明说可以跳过第 ① 题直接生成，
       ⛔ 不是空白下拉、也不是"点下一步没反应"；
    ⑤ 点「先看候选」⇒ 每张候选卡显示指标名 / 口径 `expr` / **当场跑一次的预览表**；
       跑失败的那张变红（`.bad`）且写明错误，⛔ 不是从列表里消失；
    ⑥ 勾选后「按选中的生成」⇒ 结构按模板生成：第一条进「总览 · 核心指标」，其余各占「分项」；
       带分类维度的那几条有图；
    ⑦ 窄屏 <1080px：点「向导建报告」/ 点模板 ⇒ 视口**直接跳到右栏顶部**（⛔ 不是停在左栏、
       要用户自己往下滚），且这段滚动**不是平滑动画**（容器上不许有 `scroll-behavior:smooth`）；
    ⑧ 向导里的输入框、`<select>`、预览表在**深色主题**下都可读（底色/描边走 token）。

344. 🆕 **报告屏 R6：每章写作要求 + ④ 叙述文风（2026-10-29，**零 `.py`**，硬刷新即可）—— 界面零验证**：
    本批把后端**早就有**的三层提示词（平台红线 / 文风模板 / 每章 `narrative_hint`）接上了界面
    （dist 重建为 `index.DsBwQ_mK.js`；结构断言 8 条 + 5 条变异守着源码，但**测不了观感与真跑**）：
    ① ④「叙述文风」默认收起；点开 = 下拉（「不用文风（只用平台红线）」在首位）+ 「＋ 新建我的文风」
       + 一行提示「只影响每章的叙述那段，不改取数与图表」；
    ② 点开「平台红线（只读，每次都会自动附加）」⇒ 能看到**整段原文**（⛔ 空白 / ⛔ 只有一个标题）；
    ③ 新建一条：名称 / 说明 / 正文 ⇒ 点「建这条文风」后下拉**自动选中它**、摘要行变成它的名字；
       正文留空点保存 ⇒ 当场一句「文风正文不能为空」（⛔ 没有反应）；
    ④ 选中别人共享/自己在用的那条点「编辑」⇒ textarea 里是**全文**；若只有 ~80 字，
       说明回填走的是列表里的 `preview`（红线：一保存就截断，而服务端不报错）；
    ⑤ ③ 里勾上某章「让模型写一段」⇒ 下面出现「写作要求」输入框，粘超过 200 字会被截住并显示 `x/200`；
       取消勾选 ⇒ 输入框消失，再勾上时**已填的文字还在**；
    ⑥ 点「先试一次」⇒ 勾了叙述的章都有段落，腔调与所选文风一致；⛔ 正文数字不因换文风而变；
    ⑦ 计划 tab 展开有计划的某行 ⇒ 多一行「文风：<名字>」（不用文风时是「不用」）；改过那条文风的正文
       再回来看 ⇒ 出现「文风提示词：已从 vN 更新到 vM」这类漂移提示；
    ⑧ 深色主题下 ④ 组、内联表单卡、红线 `<pre>` 都可读（底/描边走 token；内联卡底 ≠ 组底，
       ⛔ 不要和组的 `--c-surface` 长成一片）；
    ⑨ 断网/500 时（可用浏览器 devtools 拦 `GET /reports/prompts`）⇒ 屏上是一句
       「文风列表没读到（…）—— 仍可用「不用文风」生成」，⛔ 不是空下拉、⛔ 不是整屏不可用。

342. 🆕 **报告屏 R3：计划 / 运行记录表格化（2026-10-29，**零 `.py`**，硬刷新即可）—— 界面零验证**：
    本批把两个 tab 的卡片行改成表格 + 行展开（`index.PJ14wKRv.js`）。本批当时**无结构检查**
    （R5 已在同日补上 `checks/reports_struct_check.js`：27 条 / 7 条变异），但结构断言**测不了观感**，必须人工过：
    ① 定期计划 tab ⇒ 表头「名称 / 模板 / 状态 / 周期 / 下次执行 / 收件人 / 操作」；一行内不换行；
       1280 宽下操作列三颗按钮（停用·启用 / 编辑 / 删除）**不被挤掉**（挤不下时表格整体横滚）；
    ② 点行 ⇒ 展开一行：收件人逐个胶囊 / 创建者 / 上次跑 / 失败原因 / 槽位绑定摘要 / 视觉·封面·结构；
       再点收起；键盘 `Enter` 也能展开；
    ③ 点「编辑 / 停用 / 删除」⇒ **不触发行的展开/收起**（操作列有 `@click.stop`）；
       删除仍是**武装态**（第一次点只换字，鼠标悬停时红底不被 hover 盖掉）；
    ④ 停用的计划 ⇒「下次执行」列写「已停用」；服务端算不出时间 ⇒ 写「算不出来」（⛔ 不是空白）；
    ⑤ 失败过的计划 ⇒ 名称后有一个 `!`，`title` 说明"上次执行失败/有问题"；
    ⑥ 运行记录 tab ⇒ 表头「时间 / 触发 / 模板·标题 / 状态 / 谁 / 明细」；三档状态色可区分
       （成功 / 部分 / 失败）；点行读明细，失败那次**也在表里**；
    ⑦ 展开明细里点「看这个槽位的 SQL」⇒ 明细**不会被收起**（`<details>` 的点击被 `@click.stop` 挡住）；
    ⑧ 深色主题：表头、行 hover、展开行的底都可读；展开行底（`--c-surface-alt`）与里面的
       槽位块（`--c-surface`）**看得出两层**（同色 = 槽位块静默消失）。

341. 🆕 **报告屏前端重构 R1+R2：主从两栏 + 折叠组（2026-10-29，**零 `.py`**，只需硬刷新页面）—— 界面零验证**：
    本批只动 `ReportsView.vue` + `agent.css`，dist 已重建（后续 R3 又重建为 `index.PJ14wKRv.js`，旧包已删）；
    ⚠️ 该屏当时**没有结构检查**（#331；R5 同日补了 `reports_struct_check.js`，27 条 / 7 条变异）
    ⇒ 本批改动当时**没有任何自动装置兜底**，必须人工过：
    ① 1280 宽 ⇒ 左侧是模板列表（搜索框 + 全部/可用/缺模块三档带计数 + 向导按钮），
       右侧是选中模板的配置；**点列表里不同模板时右栏位置不动**（旧版配置面板在网格下面，越往下滚越远）；
    ② 模板行两行封顶（名称 / `docx · v1.0 · N 章`）；**缺模块的模板灰显**、第二行写「缺模块：…」、
       点不动（⛔ 不是整行消失）；
    ③ 搜索框打几个字 ⇒ 列表实时过滤；此时若当前选中的模板不在结果里，右栏顶部出现一行黄字，
       **表单内容一个字不丢**（⛔ 别把选中项静默清掉）；
    ④ 默认状态：① 绑定槽位**展开**，② 周期与收件人、③ 模板结构**收起**；
       收起时标题行右侧有摘要（`x/y 已绑定` / `cron · N 位收件人` / `出厂结构`），
       不展开也知道现在填到哪；
    ⑤ 点 ③ 后把某个章节标题清空（结构不合法）⇒ **③ 自动展开**并显示红字原因，
       「保存为定期计划」按钮变灰（⛔ 不能是"按钮灰着但不说为什么"）；
    ⑥ 窄屏（≤1079px）⇒ 列表在上、配置在下；点任一模板 ⇒ 页面**自动滚到右栏顶部**，不用自己找；
    ⑦ 深色主题：左栏选中行 / 筛选胶囊 / 折叠组标题行的底与字都可读，选中态是**描边**不是变色；
    ⑧ 首屏（不滚）能同时看到：模板列表、① 组的前几个槽位、保存按钮。

340. 🆕 **报告装帧：封面 + 页眉页脚页码（批 C，2026-10-29，需重启 :8000 + `alembic upgrade head` + 刷新前端）—— 界面零验证**：
    本批动了 `.py`（`doc_export.py` 装帧层、`spec.py` / `runner.py` / `tools.py` / `routes_reports.py` /
    `scheduler.py` / `plan_store.py`）并加了迁移 `d4a7c2e9f1b8`（新列 `cover`），
    前端 dist 已重建（`index.CKvf4miO.js`，旧包已删）。必须人工过：
    ① 报告屏 →「定期计划」新建 ⇒「视觉风格」下方出现**「封面与页码」下拉**，三档：
       跟随模板（默认）/ 加封面页 + 页眉页脚页码 / 不加封面；
    ② 选 `case_trend`（公文模板，模板自己开了封面）⇒ 用「先试一次」出的 docx：
       **第一页是封面**（大标题、一条主题色细线、副标题=模板名、底部单位+日期），
       封面**没有**页眉也没有「第 1 页」；第二页起每页有页眉（报告名 + 细线）
       和页脚「第 N 页 / 共 M 页」；
    ③ 🔴 页脚页码**在 Word 里双击能选中**（是域不是死文本）；改内容让页数变 ⇒ 页码跟着变；
    ④ 计划下拉选「不加封面」保存 ⇒ 再生成：**没有封面**，但页眉页脚仍在（本批把两者绑在一起，
       界面上写的是"封面与页码"，确认这个产品口径能接受）；选「跟随模板」⇒ 回到模板默认（有封面）；
    ⑤ 编辑**本批之前**存的老计划 ⇒ 下拉显示「跟随模板」（老行是 NULL）⇒ 直接保存不报错；
       PATCH 只改名 ⇒ 封面设置不动；
    ⑥ 生成 **pdf / pptx / xlsx** ⇒ 如实**没有**封面与页脚（本批只做 docx，预期如此）；
    ⑦ 深色主题 / 窄屏下这个下拉不被挤成一条缝；
    ⑧ 封面上的单位名取的是**空间名**；空间名取不到时封面上**没有**单位那一行（⛔ 不是空白行、
       ⛔ 不是编一个）；封面日期与公文落款日期**同一天**（同一份 `_sign_off`）。

339. 🆕 **报告视觉层（批 A/B，2026-10-29，需重启 :8000 + `alembic upgrade head` + 刷新前端）—— 界面零验证**：
    本批动了 `.py`（新增 `utils/doc_theme.py`、`doc_export.py` / `chart_spec.py` / `runner.py` / `tools.py` /
    `report/spec.py` / `routes_reports.py` / `scheduler.py`）并加了迁移 `c3d5f7a9e1b2`（新列 `visual`），
    前端 dist 已重建（`index.Cbc_BmwY.js`，旧包已删）。必须人工过：
    ① 报告屏 →「定期计划」新建 ⇒ 「收件人」上方出现**「视觉风格」下拉**，首项是
       「跟随模板（默认）」，其后是 `business` / `gov` 的中文标签（⛔ 别是裸英文键名）；
    ② 选一个模板（出厂模板默认 `business`）⇒ 表单下拉回到「跟随模板」，
       生成出来的 docx：**表头深蓝底白字、隔行浅蓝底、表格边框是蓝灰而不是黑**、
       章节标题是深蓝色；图表里柱子的颜色与表头**同一套蓝**（⛔ 不是 ECharts 默认彩条）；
    ③ 计划里手动选 `gov` ⇒ 同一份模板生成出的文档变成**深红**（表头/边框/标题/图表全换），
       且该计划重新打开时下拉**仍是深红**（`""` 不是 `null`，别被回填成空）；
    ④ 把下拉改回「跟随模板」并保存 ⇒ 再跑一次 ⇒ **又变回模板自己的颜色**（`""` = 继承，
       ⛔ 不是"没颜色/黑白"）；
    ⑤ 编辑一条**本批之前**的老计划 ⇒ 下拉显示「跟随模板」（老行 `server_default=''`），
       不改它直接保存 ⇒ 报错或静默丢字段都算缺陷；
    ⑥ `official` 版式 + `business` 主题一起用 ⇒ 公文的字号/缩进不变，只换颜色（两者正交）；
    ⑦ 直接调接口传一个不存在的 `visual`（`POST /reports/plans` 或 `PATCH`）⇒ **400** 且文案说
       「留空 = 跟随模板」，⛔ 不是 200 静默降级成无色；
    ⑧ 深色主题 / 窄屏下这个下拉不被挤成一条缝；导出 **xlsx / pptx** ⇒ 如实**没有**换肤（本批未做，预期如此）。

338. 🆕 **计划绑定落 id + 口径变更提示（批 7，2026-10-29，需重启 :8000 + `alembic upgrade head`）—— 界面零验证**：
    本批动了 `.py`（`report/bindings.py` 新增、`routes_reports.py` 保存时解析、`runner.py` 插漂移块）
    并加了迁移 `b8e3f1a5d6c2`（新列 `metric_snapshot_json`）⇒ **必须重启，且本地元库要升级**；
    前端 dist 已重建（`index.B380y8_U.js`），旧 bundle 已删。必须人工过：
    ① 报告屏 →「定期计划」→ 新建计划，用向导生成一个绑定 ⇒ **药丸里是指标名字**（⛔ 不是 `m_7f3a…`）；
       保存后重新打开这条计划 ⇒ 名字**还在**（`_plan_dict` 把 id 映射回当前名字）；
    ② 🔴 把绑的那条指标在语义库**改名**（口径不动）⇒ 重新打开计划：药丸显示**新名字**，
       计划照常能跑（绑定是 id，没断）；再跑一次报告：⛔ **不出**「口径变更」（改名不算漂移）；
    ③ 🔴 改那条指标的**口径表达式**（或 `default_table`）⇒ 跑这份计划：生成的文档里
       **标题之后、第一章之前**有「⚠️ 口径变更」块，点名哪个槽位、哪条指标、改的是表达式还是表；
       ⛔ 不是只有日志、⛔ 不是页脚、⛔ 不是"本期无异常"这类话；
    ④ 绑定一个**不存在的**指标名保存计划 ⇒ 保存**成功**（不是 400），但响应里带 `unresolved_bindings`，
       审计里有记录；界面要让人看得见"这条没解析到"（若界面此时仍是静默 ⇒ 记成缺陷）；
    ⑤ 本批**之前**存的老计划（快照为空）⇒ 跑起来**不出现**任何口径提示，也 ⛔ 不出现"本期无变更"；
    ⑥ 深浅主题下「⚠️ 口径变更」块可读、窄屏不溢出。

337. 🆕 **出厂模板 5 份 + 码值中文化（批 6，2026-10-29，需重启 :8000）—— 界面零验证**：
    本批动了 `.py`（`report/spec.py` 加 `code_map` + 四份模板、`report/builder.py` 翻译）
    ⇒ **必须重启**，否则「模板库」里还是只有 2 份。必须人工过：
    ① 报告屏 →「模板库」⇒ 现在有 **6 份**（数据概览 / 案件趋势 / 区域治安周报 /
       案件类型结构分析 / 涉案资金分析 / 数据质量巡检），四份新的徽章写着**公文**；
    ② 选「案件类型结构分析」→ 试运行 ⇒ 表格里是**中文类型名**（电信网络诈骗 / 网络赌博 / …），
       ⛔ 不是 1/2/3；饼图的扇区标签也是中文；
    ③ 🔴 类型那列的**列名**仍是 `case_type`（表头不改，只改单元格）——
       证据链 / 「看 SQL」里仍是裸码值，⛔ 别把 SQL 也翻译了；
    ④ 有码值没登记的列（`case_account.freeze_status` 里那个 `3`）⇒ 显示 **`3（未登记含义）`**，
       ⛔ 不是裸 `3`、⛔ 也不是某个人们以为的「冻结」；
    ⑤ 「区域治安周报」的「重点案件」章 ⇒ 一般案件 / 重点案件 / 上级督办案件；
    ⑥ 「涉案资金分析」的「资金总览」⇒ 一张**指标一览**表（4 个指标各自一行），⛔ 不是四张残缺小表；
    ⑦ 「数据质量巡检」⇒ 各表行数那张表有数；下面「关键字段空值率」「逻辑删除口径」两章
       **章内没有红字**，但文档**末尾**的「⚠️ 本报告有缺口」里**列出了这两项**
       （没核对的东西必须让读者看见 —— ⛔ 别把末尾那行当成 bug 删掉）；
    ⑧ 公文版式（四份 template 新的都是 `layout=official`）⇒ 导出的 docx 有层级序号/落款，
       「案件类型结构分析」的「类型与区域交叉」那张表**没有图**（两个维度，刻意不画）；
    ⑨ 深色主题下模板库这 6 张卡不重叠、徽章可读。

336. 🆕 **报告向导「确认 → 落库 → 生成结构与绑定」（批 5，2026-10-29，需重启 :8000）—— 界面零验证**：
    本批动了 `.py`（`report/wizard.py::confirm` + `POST /reports/wizard/confirm`）⇒ **必须重启**，
    否则「确认 N 条」那颗按钮会 404。必须人工过：
    ① 向导里勾 2~3 条**跑通**的候选 ⇒ 页脚按钮文字跟着变成「确认 N 条 → 生成结构与绑定」；
       跑不通的卡片上那颗按钮是**灰的**（⛔ 能点就会把一条已知跑不动的口径落成指标）；
    ② 点确认 ⇒ 浮层关闭、回到模板库，计划表单被填上：结构显示「总览 / 分项 / 结论」，
       「① 绑定指标槽位」里第一行是「总览 · 核心指标」且**已经有一颗药丸**（第一条的口径名），
       分项那几行各绑一条；顶栏那条提示写清"新建 N 条指标"或"全部复用库里已有的"；
    ③ 🔴 **指标库里真的多了那几条**（数据治理 › 指标 或指标字典），分组是「报告向导」，
       `expr` 与候选卡片上那句**逐字一致**；
    ④ 🔴 **带分类维度的那条**：分项槽位的图**真的出来了**（保存计划 → 看运行记录 / 生成一份 docx）——
       没图就是 `slot_meta` 没合进 `spec_override`（症状是不报错、只是没图）；
    ⑤ 同名口径再造一次 ⇒ 提示里出现「库里已有同名指标…本次候选的口径没有写入」，库里**仍只有一条**；
    ⑥ 保存计划 → 重新打开这条计划 ⇒ 结构、绑定、图都还在；
    ⑦ 确认完 → 点侧栏去「设置 › 推送」配 SMTP → 回来 ⇒ 结构与绑定**还在**，且图**没丢**
       （槽位属性也进了草稿，见 `DRAFT_KEY` 那个对象）；
    ⑧ 点「恢复出厂结构」⇒ 结构回三章，再保存 ⇒ 覆盖里**不再带**向导那些维度/图；
    ⑨ 深色主题 + 窄屏下这颗新按钮与那行小字不重叠、不溢出。

335. 🆕 **报告向导界面（批 4b，2026-10-28 已落，只需刷新页面）—— 界面零验证**：
    这一批**零 `.py`**（只动 `ReportsView.vue` / `stores/app.js` / `agent.css` + 重新 build）
    —— 但**向导的三个端点**是批 4 加的：`:8000` 若还没重启过，点「生成候选」会 404。
    必须人工过：
    ① 报告屏 →「模板库」tab 顶部有「用向导建报告」；点开是**浮层**（不是把下面的模板列表顶下去），
       背景有遮罩、点遮罩外面能关；
    ② 第 ① 题下拉列出**本空间可见的表**（含注释/视图标记）；点「生成候选」先不选题也能出结果
       （只按指标库命中）；
    ③ 🔴 **换业务对象** ⇒ 第 ③④ 题的下拉**清空**、列候选跟着换成新表的列（不清空的话服务端会逐条回
       「列「x」不在表里，已忽略」，而屏上看着像生效了）；
    ④ 🔴 候选卡**三档**都要能看到：跑通 ⇒ 列名 + 前几行；跑通但零行 ⇒ 明说"一行都没有"；
       跑不通 ⇒ **原因写在那一条上**（⛔ 不许渲染成一张空格子表）；
    ⑤ 一条都没跑通时，摘要里写「跑通 0 条」+ 那句"先解决原因"（⛔ 不许显示成"8 条候选"就完事）；
    ⑥ 「用这条」只在**指标库**来源的卡上出现（草案卡上是一句说明，⛔ 没有按钮）；
       未选模板时点它 ⇒ 提示先选模板；选中模板后点 ⇒ 该指标出现在「① 绑定指标槽位」的
       **第一个空槽位**药丸里，且保存计划后重开仍在；
    ⑦ 深色主题下浮层/候选卡/预览表的底色与文字可读（卡底必须是 `--c-surface-alt`，
       与浮层底的 `--c-surface` 不同 —— 同 token 会整卡静默消失）；
    ⑧ 窄屏（≤760px）⇒ 5 题不横溢、第 ③ 题的两个下拉折成两行、预览表自己横向滚（⛔ 不撑宽浮层）；
    ⑨ 生成时按钮变「正在试跑…」且不可重复点（服务端每条都要真查一次库）；
    ⑩ 「看这句 SQL」展开的就是**真跑的那句**（与报告里该槽位的 SQL 应逐字一致）。

334. 🆕 **看板报告「草稿件」提示与元信息（BR-2，2026-10-28 已落，只需刷页面）—— 界面零验证**：
    这一批全在 `static/board.html`（手写页、无构建）⇒ 不改 `.py`、不用重启，**刷新即生效**。
    判据只有结构级（8 条 / 变异 9/9），下面这些只能人眼过：
    ① 看板里勾 2~3 张卡 →「生成综合报告」⇒ 弹窗**顶部有一条琥珀提示**，写清"只看到前 30 行 / 数字未经核对 /
       正式件去智能调度 › 报告"；深色主题下它**不是一块刺眼的白**（应是暗琥珀底 + 淡黄字）；
    ② 正文**第一行**是元信息（生成时间 / 看板名与卡数 / 数据完整性 / 数字未经核对）；
       点「PDF / Word / HTML」下载后，**文件里也有这一行**（页脚那三个勾不影响它）；
    ③ 模板选「公文报告（HTML）」⇒ 预览是渲染后的公文样式，**不是满屏标签**（修的是 `fmt` 提升顺序）；
    ④ 模板编辑弹窗 →「报告模板」tab ⇒ 变量胶囊变成 `{count}` `{sections}` `{truncated}` 三个
       （切回「分析模板」应还是 `{title}` 那四个）；⛔ 报告 tab 若一个胶囊都没有 = `reportVars` 没暴露；
    ⑤ 某张卡数据超过 30 行（或 SQL 本身被服务端截断）⇒ 提示词里那句说明写了「只列出前 30 行」
       与「确切总数未知」，而**不是**编出来的一个总数（要看真发出去的 prompt，只能看模型输出里是否敢给总量）；
    ⑥ 断开后端（或把模型配错）再点生成 ⇒ 正文是「生成失败：…」，**⛔ 不许出现「生成完成」**；
    ⑦ 单卡「分析」按钮 ⇒ 分析文字里不出现它自己算的合计/占比（硬闸生效）；
    ⑧ 分析模板里「公文分析」那条仍会把 `{sections}` **原样**发给模型（已知未修，见待办 BR-2 末行）。

333. 🆕 **报告「模板结构」编辑器（B2，2026-10-28 已落，需重启 :8000 + 重新 build 后验）—— 界面零验证**：
    本批让**计划**可以改章节名 / 增删章节 / 增删槽位（结构存在 `report_plans.spec_override_json`，
    出厂模板仍是代码声明的）。必须人工过：
    ① 管理员在「模板库」选中模板 ⇒ 出现「模板结构（可选）」+「改成自定义结构」；
       **非管理员看不到这一段**（结构存在计划上，他没有写面）；
    ② 点「改成自定义结构」⇒ 列出**出厂三章**（总览/分项/结论），「结论」章的「让模型写一段」是勾上的；
    ③ 改章节名 / 加一章 / 删一章 / 加删槽位 ⇒ 下方「① 绑定指标槽位」的行**当场跟着变**；
    ④ 🔴 **改名搬绑定**：先在「总览 · 核心指标」填好指标，再把章节名改成「本周概况」⇒
       那行输入变成「本周概况 · 核心指标」且**指标名还在**（⛔ 不许变空）；
    ⑤ 造成重复标题 / 重复槽位名 ⇒ 当场出现「结构还有问题：…」且「保存为定期计划」**灰掉**；
    ⑥ 保存 ⇒ 计划列表里这条能再点开编辑，结构**还在**（⛔ 不许显示成出厂结构）；
       点「恢复出厂结构」再保存 ⇒ 再打开是出厂结构；
    ⑦ 点「先试一次」⇒ 生成的文档章节与编辑后的结构**一致**（不是出厂的三章）；
    ⑧ 深浅主题下结构卡片与 `.rpt-editor` 的底色**不同**（同 token 会静默消失）；
       窄屏（≤760px）下章节行与槽位行换行后不重叠、按钮不溢出；
    ⑨ 填了一半就跳去配 SMTP 再回来 ⇒ 改过的结构**还在**（草稿里带了 `struct`）。

332. 🆕 **报告「发给收件人」（B1f，2026-10-28 已落，需重启 :8000 + 重新 build 后验）—— 界面零验证**：
    起因：用户建了报告、填了收件人、点「先试一次」，以为已经发出去了。事实是
    **「先试一次」按设计不发邮件**（送达只在计划到点时发生），而本机 SMTP 一个键都没配。
    本批加了：生成回执下方**明确说"这份还没有发给收件人"** + 一个「发送给 N 位收件人」按钮
    （管理员可见）→ `POST /api/v1/reports/deliver`；邮件**带 docx 附件**；逐人结果原样显示。
    必须人工过：
    ① 在「模板库」填了收件人再点「先试一次」⇒ 回执里必须出现「这份还没有发给收件人」，
       ⛔ 不能让人以为已经发了（这正是本次报上来的那件事）；
    ② **SMTP 未配**时点「发送给收件人」⇒ 每个人后面都必须挂着**具体原因**（「SMTP 未配置…」），
       ⛔ 不许出现"已发送 1 位"这种把失败裹成成功的文案；
    ③ 配好 SMTP 后重发 ⇒ 收件箱里那份邮件**带 docx 附件**（中文文件名不乱码），
       正文不再出现"文件在智能调度→文件里"这句对裸邮箱收件人**是假的**话；
    ④ 非管理员：看到的是「发邮件需要管理员操作…」而不是一颗点了没反应的按钮；
    ⑤ 生成新的一份后，上一次的发送结果要**消失**（`sendOut` 随 `genOut` 一起清）；
    ⑥ 收件人里混着「空间用户名 + 裸邮箱」⇒ 用户名那条走站内铃铛（若有邮箱也发信），邮箱那条只发信；
    ⑦ 深浅主题下回执区的按钮与逐人结果可读；窄屏不撑破 `.rpt-gen` 卡片；
    ⑧ 保存计划时若收件人有邮箱而 SMTP 没配 ⇒ 顶部提示「SMTP 未配置…」并**拒绝保存**
       （⛔ 不许存下一条永远发不出去的计划）。
    ---- 2026-10-28 追加（B1g：跳转链接 + 草稿自动保存）----
    ⓘ 重启要求：`routes_reports.py` **新增** `GET /reports/mail-status` ⇒ **需重启 :8000**；
      前端改了 `ReportsView.vue` / `stores/app.js` / `agent.css` / **门户** `static/js/app.js`
      ⇒ 重新 build 已做；门户那份靠 `?v=<mtime>` 自更新（最多硬刷新一次）。
    ⑨ 「去配置邮件」链接出现时机：**SMTP 未配时在点之前就出现**（回执区那句
       「本空间还没有可用的发信配置：<原因>」后面），⛔ 不是点了才给；
    ⑩ 点它 ⇒ 新标签页打开门户并**自动弹出「定时邮件推送」弹窗**（深链 `/?open=email-smtp`）；
       原标签页的回执与按钮**还在**；弹窗顶部那行字写明「SMTP 也供报告送达使用」；
    ⑪ 弹窗里保存 ⇒ 成功出「已保存」；**非管理员**去点保存必须出红字「保存失败：…」，
       ⛔ 不许再出现"403 却报已保存"（本批顺手修的那条谎报）；
    ⑫ 草稿：在「模板库」填几个槽位/收件人/cron 后**整页刷新**（或按浏览器后退回来）⇒
       同一份模板的配置面板自动回来，并挂一枚「已恢复上次没保存的填写」标签；
       保存计划成功后这枚标签与草稿都必须消失；
    ⑬ 草稿的模板若已下线 ⇒ 顶部出现「…对应的模板已不在了，那份草稿已丢弃」，
       ⛔ 不许静默留着一份永远恢复不出来的草稿；
    ⑭ `GET /reports/mail-status` 读不到（比如模块关掉/网络断）⇒ 屏上**不出现**「去配置邮件」，
       也**不**说"配好了"（未核对 ≠ 没有缺口）。
    ---- 2026-10-28 追加（B1g 后半：把「已发送」拆成三条腿）----
    ⓘ 重启要求：`report/delivery.py` 多发 `channel`、`routes_reports.py::/deliver` 写审计、
      `utils/email_scheduler.py` 补 `Date`/`Message-ID` ⇒ **需重启 :8000**（前端 build 已做）。
    ⑮ 收件人里**只有用户名、且该用户没填邮箱**时点发送 ⇒ 回执必须写
       **「仅站内通知 1 位」（附注"⛔ 没有邮件"）**，⛔ 不许出现「邮件已交寄」或旧文案
       「已发送 1 位」；用户名**有**邮箱时写「邮件已交寄 1 位」；两条腿都在时两个数都出；
       SMTP 挂掉时写「⚠️ N 位没发出去」并列原因。
       三个数加起来必须等于收件人数（不漏人、不重算）。
    ---- 2026-10-28 追加（B1i 一个槽位并列多个指标）----
    ⓘ 重启要求：`report/builder.py` / `report/spec.py` / `agent/tools.py` ⇒ **需重启 :8000**；
      前端 `ReportsView.vue` + `agent.css` ⇒ 已 rebuild。
    ⑯ 报告屏「模板库」某个槽位填 `指标A,指标B`（逗号，全角也试一次）⇒
       输入框下方提示「已识别 2 个指标」；把其中 B 改成不存在的名字 ⇒ 提示变成
       「有 1 个字典里没有：B」且输入框描边变警告色（⛔ 不是绿色「已识别」）；
       生成后报告里该槽位是**一张**「指标 | 值」表（两行），⛔ 不是两段；
       若两个指标返回的列不一样 ⇒ 变成两块、各自带标题，⛔ 不许拼成一张列名对不上的表。

331. 🆕 **报告屏重构（BR-7a/7b，2026-10-28 已落，需重启 :8000 后验）—— 界面零验证**：
    后端补了 `GET /api/v1/reports/runs/{run_id}`（逐槽位证据，按空间隔离）与计划行的
    `next_fire_at`；前端 `ReportsView` 从**一张长表单**改成**页内三 tab**
    （模板库 / 计划 / 运行记录），槽位输入接指标字典（`GET /api/v1/semantic/dictionary`）做候选，
    运行记录可点开看每章每槽。用例 20 条 + 变异 10/10（新增 `B1e-1~5`）过了，
    `npm run test` 26 份结构检查全绿（1477 断言，未加减），但**没有一个像素被看过**。必须人工过：
    🆕 **2026-10-29 起这一屏有结构检查了**：`checks/reports_struct_check.js`（27 条 / 7 条变异，
    `run_all.js` 里 27 份 / 1504 条）—— 但它守的是结构红线，**观感照旧没有装置**：
    ① 三个 tab 切换不丢状态；「刷新」在当前 tab 右侧（⛔ 不是被下边框从中间穿过去）；
    ② 模板库选一张卡 ⇒ 下方**内联**配置面板出现（⛔ 不是被滚出视野的浮层）；
       「收起」能收回；
    ③ **槽位输入点一下有候选**（原生下拉，逐字来自指标字典）⇒ 选中后右侧出现绿字「已识别」；
       手打一个不存在的名字 ⇒ 红字「字典里没有这个名字」；
       **把 nl2sql 模块关掉再进** ⇒ 黄字「指标候选没读到…」+ 仍能手打（⛔ 不是空白一片）；
    ④ 🔴 **非管理员（analyst）现在也能填槽位并「先试一次」**（本轮修正：原先输入框
       只给管理员，非管理员只能跑一份**全槽位缺数据**的报告）—— 保存按钮与周期/收件人不出现；
    ⑤ 计划 tab：每行要显示**下次：YYYY-MM-DD HH:MM**（`0 8 * * 1` ⇒ 未来那个周一 08:00）；
       点「停用」⇒ 那一行变「已停用，不会自动执行」（⛔ 不是继续报一个下次时间）；
    ⑥ 计划 tab 点「编辑」⇒ **跳回模板库**并载入该计划（绑定/周期/收件人都回填），
       标题旁有「正在编辑计划」；保存后**自动回到计划 tab**；
    ⑦ 运行记录：点一行展开 ⇒ 每章列出槽位，「取到数 / 缺数据」两态 + 行数 + 可折叠 SQL；
       展开后再点行内的 SQL 折叠条**不会把明细收起**（`@click.stop`）；
       一旦有一槽缺数据，状态必须是**「部分缺数据」**（⛔ 不是「成功」）；
    ⑧ 生成回执里点「运行记录 #id」⇒ 切到运行记录并展开那一条（即使它不在最近 30 条里）；
    ⑨ 深浅主题各看一遍：tab 选中态、配置面板底、槽位块底、胶囊 —— 槽位块的底**不能**与
       它所在行的底同色（同色 = 静默消失）。

330. 🆕 **看板定时日报（BR-1，2026-10-28 已落，需重启 :8000 后验）—— 行为零验证**：
    日报取数改成走 `utils/curated_exec.py::run_card`（与 `/execute-curated` 同一份，带用户身份），
    并且顺带修了一个**更早的静默缺陷**：`EmailScheduler.__init__` 没存 `tenant_id` ⇒ 原先
    每次读看板都抛 `AttributeError`、被吞成「看板数据加载失败」⇒ **日报从来没带过卡片数据**。
    用例 12 条 + 变异 6/6 都过了，但**没有一封真邮件被发出去过**。必须人工过
    （**改的是 .py ⇒ 请先重启 :8000**；要真 SMTP）：
    ① 设置页「邮件推送」保存一次配置（这会记下 `saved_by`）⇒ 回读 `email_schedule.json`
       里多出 `saved_by`，且请求体里塞 `saved_by` **改不动它**；
    ② 绑一个**有卡片**的看板 + 周期设到下一分钟 ⇒ 邮件里**真的有卡片表格**
       （原先只有一句「看板数据加载失败」，这一条是本次修复的主判据）；
    ③ 同一张卡：给某角色配一条 `datasource="*"` 的行级规则 ⇒ 日报行数 = 该用户界面上看到的行数
       （⛔ 不是全表行数）；列级权限裁掉的列邮件里也**不出现**；
    ④ 邮件结尾那行脚注写着「本报告按「<username>」的数据权限统计」，名字 = 看板策展人
       （无策展人时 = 上次保存配置的管理员）；
    ⑤ 看板卡片 >8 张 ⇒ 正文写明「共 N 张卡片，本邮件只包含前 8 张」；
    ⑥ 手动弄坏一张卡的 SQL ⇒ 该卡位置显示「⚠️ 查询失败：…」，别的卡照常；
    ⑦ **fail-closed**：造一个 `owner` 为空的历史看板 + 把 `email_schedule.json` 里的
       `saved_by` 删掉 ⇒ 这一分钟**不发邮件**，审计里有「未发送：无法确定执行身份」，
       空间管理员的收件箱收到一条通知（⛔ 不是悄悄跳过、⛔ 不是回落成某个系统身份）。

329. 🆕 **报告屏「报告」+ 定期计划（B1d，2026-10-28 已落，需重启 :8000 后验）—— 界面零验证**：
    新屏 `ReportsView`（侧栏「报告」，`moduleOn` 组）+ 计划表 `report_plans` + 60s 调度器。
    静态检查与用例都过了（`tests/test_report_schedule.py` 9 条、`tests/test_reports_api.py` 13 条），
    但**没有一个像素被看过、没有一条计划真的在后台跑过**。必须人工过
    （**改的是 .py ⇒ 请先重启 :8000**；本屏的 `.vue`/CSS 已随 `agent-dist` 一起重建）：
    ① 侧栏多出「报告」（文档页图标），折叠态下九枚图标**没有一个像另一个**；点开能进屏，
       深浅主题下模板卡 / 输入框 / 计划行都正常（卡片底色**不能**与页底同色）；
    ② 模板卡：把某空间的「数据问答」关掉再进 ⇒ 依赖它的模板**灰显且点不动**，
       卡上那行「依赖的模块「nl2sql」在本空间没有开通」可读；⛔ 不是消失；
    ③ 绑定 + 「先试一次」：填一个**真存在**的指标名 ⇒ 应看到
       「已生成：<标题> · <文件名> · 运行记录 #<id>」；「文件」屏多出这份 `.docx`，
       下载打开槽位有数（**三章**：总览 / 分项 / 结论；分项那张图与结论那段叙述见 #328 ⑥⑦）；
       **留空的槽位**必须是「⚠️ 缺数据」，回执里也把那几处列出来；
       点之前先把某个必填指标**清空**再点 ⇒ 回执里「⚠️ 缺数据」条数跟着变（⛔ 不许写 0）；
    ④ 非管理员（analyst）进来：③ 那颗按钮**在且能点**；周期/收件人/保存**整个不渲染**，
       只有一条「定期计划的增删改需要空间管理员」的横幅 —— ⛔ 不是渲染出来再 403。
       ⚠️ **2026-10-28 起「绑定槽位」那一片对非管理员也会出现**（见 #331 ④）：
       试跑按他自己的权限取数，把输入框藏起来等于让他只能跑一份全槽位缺数据的报告 ——
       判这一条时别把它当成回归；
    ⑤ 计划：周期留 `0 8 * * 1` 保存 ⇒ 列表出现、状态「等首次执行」、收件人显示自己；
       改成 `0 0 31 2 *` ⇒ **当场 400** 且原因是人话（"未来 7 天里一次都不会触发"）；
       周期只写 4 段 ⇒ 400；收件人写一个不存在的人 ⇒ 400 且点名那个人；写 `a@b.com` ⇒ 能存；
    ⑥ 删除是**两下**：第一下按钮变「再点一次确认删除」**且悬停时仍是红底**
       （`.armed` 被 `:hover:not(:disabled)` 盖掉的话，停在按钮上就像"没武装"）；
       换任何一条计划 / 点别处再回来，武装态应解除；
    ⑦ **定时真跑一次**：把周期改成 `*/1 * * * *`，等一到两分钟 ⇒
       「文件」屏多一份、「定期报告」会话里有这条附件、收件箱有一条站内通知、
       计划行的「上次跑」变成"刚刚"且状态「正常」；**同一分钟内连点刷新不会出第二份**
       （多副本部署下这条是唯一能验 `last_fired_key` 的场景）；
    ⑧ 把创建者账号**停用**再等一个周期 ⇒ 计划行变「已停用」且**收到一条说明原因的通知**
       （⛔ 不是悄悄不跑了）；重新启用账号后这条计划**不会自己恢复**（要人再点启用）；
    ⑨ 失败可见：把数据源停掉再等一个周期 ⇒ 计划行「上次失败」+ 原因原文、
       运行记录里那一行是「失败」；恢复数据源后下一周期能自己恢复正常。

328. 🆕 **报告生成（B1a + B1b + B1c 图表）零浏览器验证（2026-10-27/28 已落，需重启 :8000 后验）**：
    新工具 `report_generate`（内置工具 **22 个**）目前**只跑过用例，没有一份真报告被下载过**。
    必须人工过（**改的是 .py ⇒ 请先重启 :8000**）：
    ① 对话里说「给我出一份数据概览报告」→ 模型应调到 `report_generate`（会弹人工审批，
       因为它是 `write_op`）；⛔ 若模型说"没有这个能力"，先查左栏「可用能力」里有没有它
       —— 它在但模型没调 vs 它不在（模板表为空），是两种完全不同的故障；
    ② 出厂模板的槽位**没绑定**（§3.1）⇒ 文档必须是「⚠️ 缺数据：未绑定指标」，
       ⛔ 不许出现 `0`、⛔ 不许悄悄换成"名字相近"的指标；绑定要等 B1d 的报告计划面；
    ③ 生成后「文件」屏应多一份 `.docx`，下载打开：标题行有 `（本期）`、
       **三章**骨架在（总览 / 分项 / 结论）、缺口行是琥珀/警告样式而不是正文；
    ④ 文档末尾脚注 `report_runs#<id>` 与库里的 `report_runs` 行对得上
       （`sections_json` 里 `ok=false` 的槽位带 `reason`）；若脚注写"没有留下运行记录"，
       说明 `record_run` fail-soft 接住了一次写库失败 —— 那是**另一个**要查的问题。
    ⑤ 🆕 **B1b 组合模式**：先问一条真查询（`sql_query` 或 `metric_query`），工具结果开头
       应有一行「结果编号 **q1**」；再说「把刚才查到的整理成报告」（出厂模板**没有结果槽位**，
       所以这一步要改模板才验得到 —— 验收判据是：模型不会凭空编一个 qid，
       且 `sources` 指到不存在的编号时文档里是「⚠️ 缺数据：结果 qN 不在本次会话的查询记录里」，
       ⛔ 不是随便挑一条结果的数）。⚠️ 恢复过的任务（暂停→恢复）里登记簿**必然为空**，
       此时走结果槽位必须天然标缺 —— 这条也是判据的一部分。
    ⑥ 🆕 **B1c 图表**：出厂模板的分项槽位现在带 `{"type":"bar","auto":true}` ⇒
       只要绑上一个**带一列分类 + 数值列**的指标，文档里就该出现一张柱状图。
       判据：多槽位时两张图的数据**不是同一份**（⛔ 不是都画成第一个槽位的）；
       结果集里判不出唯一分类列时，正文里是**一行**原因（⛔ 不是一张乱画的图）；
       渲染不可用（部署没启图形渲染）时同样是一行「（图表未能生成：…）」，
       ⛔ 不许出现 ` ```chart ` 源码块；`md` 格式的报告里**不该有**任何图片标记。
    ⑦ 🆕 **B1c 叙述**（2026-10-28 新落）：每章**数据之后**应有一段中文叙述，`结论` 章
       **只有叙述、没有表格**；叙述里 ⛔ 不许出现模型自己算出来的新数字
       （可拿紧挨着的表格核对）；章节标题序列必须与本条 ③ 一致
       （模型若能自己加章，这里会多出一个标题 —— 那就是 `sanitize_paragraph` 的 `#` 过滤出了问题）。
       断网 / 模型不可用时再试一次：报告**照常生成**，回执里多一句「叙述段没有写成（原因）」，
       `结论` 章位置写「（叙述未能生成：…）」；⛔ 不许静默、⛔ 不许说成"已写好"。

327. 🆕 **问「所有列」回了整库表清单 / 问「平均年龄差异」回了 COUNT(*)（2026-10-27，用户当场报，需重启 :8000 后验）**：
    ① **元数据单表**：单表卡片此前**只靠 LLM 照格式吐 `## TABLE 表名`**；问法不是「介绍下 XX 表」
       （「所有列返回给我看看」）就落到全表清单。现在「问句里逐字点到表名」是**决定性证据**
       （`_pick_named_table`，ascii 名按词边界、≥2 张不替用户选），不依赖模型自觉；
       没点名的追问沿用本次对话里**最近一次点名的表**（`get_turns`，⛔ 不是 `get_query_turns`
       —— 后者滤掉无 SQL 的轮）；整库清单类问法（有哪些表/几张表/表清单）**不**沿用上文。
       ✅ **原缺口已补（同日第二批）**：meta 轮以前**什么都不写**（连会话都不建），所以
       「介绍下 X 表」→「所有列」这种纯 meta 追问拿不到上文表名。现在 meta 轮会**落库**
       （建会话 + `analysis_type="meta"`，`sql` 存**空串**，`columns`/`rows` 存整份卡片），
       并回传 `conversation_id`。
       🔴 `sql` 存空串是刻意的：`get_query_turns` 按「有没有 SQL」筛上下文轮，
       存 `-- 表结构介绍：X` 会让下一句「把刚才的查询改一下」把一行注释当成上一条 SQL。
       人工判据见本条 ⑤。
    ② **指标优先接管**：`SELECT COUNT(*) AS metric_value FROM case_info LIMIT 1000` 只可能来自
       `build_metric_sql`（别名 `metric_value` 全仓仅此一处，`LIMIT 1000` 也是执行器默认）
       ⇒ 是**指标优先**在不调模型的情况下生成的。判据原来有三处过松，全部收紧：
       a. 命中证据只认**指标名/别名整词**（resolver 会自动生成 2 字前缀，`涉案受害人数量`→`涉案`）；
       b. 「表达不了」的意图加了 **差异 / 区别 / 相差**（对比要分组）；
       c. 判定用的问句是**改写后**的 —— 现在要求**原话**里也有指标名（改写只补全措辞，不是换问题）。
    必须人工过（**改的是 .py ⇒ 请先重启 :8000**）：
    ① 问「case_info 的所有列 / case_info 有哪些列」→ 出**该表**的字段卡片（⛔ 不是整库表清单）；
    ② 先问一条点到表名的普通查询，再问「所有列返回给我看看」→ 仍是**那张表**；
       但接着问「数据库里有哪些表」→ **必须**回到全库清单（⛔ 别被上文的表绑住）；
    ③ 问「男性和女性受害者的平均年龄有差异吗」→ SQL 里**不再出现** `AS metric_value` /
       只有一列 COUNT；应是 `AVG(...) ... GROUP BY 性别` 这类；
    ④ 问「案件数量」/「涉案受害人数量是多少」这类**逐字点名**的 → 仍然直接走指标口径（别收成永远不走）；
    ⑤ **纯 meta 追问（第二批）**：先问「介绍下 case_info 表」，再问「所有列返回给我看看」
       → 仍是 **case_info** 的字段卡（⛔ 不是整库清单）；刷新页面后这条会话应出现在**对话列表**里，
       点开能看到那张字段卡（meta 轮现在会落库）；接着问「数据库里有哪些表」→ **必须**回到全库清单。
       🔴 **换说法也要回到全库**：「有哪几张表啊」「这系统里都有啥表」「这些表都是干嘛的」——
       判据已改成**正向证据才沿用上一张表**（`_is_table_followup`），判不出来一律回全库清单，
       所以**故意挑词表外的说法**也必须回清单（`tests/test_meta_named_table.py` 逐句判）。
       曾经反着判（「不是清单问法 ⇒ 沿用」），「有哪几张表啊」掉进词缝，端出了上一张表的字段卡。
       🔴 **取数追问（同日第三批）**：上文问过「介绍下 case_info 表」之后问
       「看下这张表前五行数据」→ 必须真的**返回 5 行数据**（走 SQL 生成），⛔ 不许再回字段卡；
       而且要认得「这张表」= case_info（意图判成 query + 上下文改写把表名补进问题）。
       对照组：「这个表有哪些数据」仍留在元数据（给字段卡）——刻意不擅自跑 SQL。
       🔴 **业务说法点名另一张表（同日第四批）**：上文聊过 case_info 之后问
       「我想看下嫌疑人的表有哪些字段呢」→ 必须是 **case_suspect**（或认不出就回全库清单），
       ⛔ 不许再端 case_info 的字段卡（`analysis_type=meta` 那一轮的 `key_insight` 里
       曾写着「表结构问答：case_info」，即用户 2026-10-27 21:46 实测）。
       🔴 **业务说法但不带「表」字（同日第五批）**：上文聊过 case_suspect 之后问
       「我想看下受害人里面主要有什么字段」→ 必须是 **case_victim**（受害人），
       ⛔ 不许再端嫌疑人的字段卡。这句里没有「表」、也没有裸表名，只有「字段」，
       旧实现按「带字段类词就沿用上一张表」直接顶掉 ⇒ 现在上一张表只作**线索**进提示词，
       模型不可用（降级）时才沿用；判据见 `tests/test_meta_named_table.py`（含线索确实进提示词）。
       🔴 **纠正句（同日第五批）**：接着补一句「我说的是受害人那张表」→ 仍必须是**元数据问答**
       并给出 case_victim 的字段卡，⛔ 不许走迭代编辑模式、不许把上一问的查询结果再端一遍。
       实测（2026-10-27 21:56，`q-1cf405fd`）：意图被判成 `edit` ⇒ 进「迭代编辑模式」
       ⇒ 端出的是上一问的**性别分布**。现在这类句子（有「表」+ 纠正措辞 + 不要行/数据）
       **正则**直接判 meta，不进模型兜底。
       🔴 **按注释认表（同日第六批）**：业务说法现在**不依赖模型**也能定表
       （`db/table_hint.py`，词表 = 库里的表注释 + 字段注释，要求"最高分且领先够多"）：
       「我想看下受害人里面主要有什么字段」→ case_victim、「涉案银行卡那张表有哪些字段」→ case_account、
       「资金流水表有哪些字段」→ case_fund_flow；「受害人和嫌疑人有什么关系」「案件有多少」
       → **必须判不出**（回全库清单，⛔ 不许替用户选）。务必过一遍你平时怎么问，
       认错一张表比回一屏清单糟得多。
       🔴 **辅助提示词自动刷新（同日第七批）**：启动后日志里应出现
       `辅助提示词 meta_default（default）是未编辑过的旧种子，已自动刷新为内置默认`
       （rag_default 同理）。⚠️ 这是**修静默故障**：以前代码里改了内置提示词，
       已有租户读到的永远是第一次种子化那份快照，没有任何报错。刷新后旧值进版本历史，
       在提示词管理弹窗里仍可回滚。如果日志里出现「与内置默认不一致，且无法判定」，
       说明那份被人改过 ⇒ 保持原样，需要人工核对。
       🔴 **表概览按数据源 + 分批（同日第八批）**：接第二个数据源后，在**该数据源**上问
       「这个库有哪些表 / 各表是什么意思」→ 概览必须描述**这个库**，⛔ 不许出现默认库的表。
       判据不看文案：`data/{租户}/` 下应多出 `db_profile@<数据源id>.json`（默认库仍是
       `db_profile.json`，存量缓存不失效）。大库一次生成后日志里若有
       「表概览第 N 张表的一批生成失败，这批降级为注释拼接」，说明只降级了那一批、其余照用模型结果。
       ⚠️ 这条要**重启 :8000** 才生效（改了 `.py`）。
       🔴 **恢复态专项**：点开这条会话，字段卡应**直接停在「表格」tab**，
       ⛔ **不许**出现「当前洞察内容无明确板块结构，已自动降级为文字模式」那条提示，
       也不许出现「数据洞察 / meta」那个标签 —— 曾经出现过：恢复时把说明文字塞进了
       `insight`，洞察卡解析不出板块就弹降级提示（现已在 `switchConversation` 里
       按 `analysis_type==='meta'` 分流）。

326. 🆕 **刷新主页「从上至下滚一遍」已改瞬时就位（2026-10-27，用户当场报「每次刷新都自上而下把页面下拉，像在加载」）**：
    根因是两条叠在一起 —— ①`#chat` 带 `scroll-behavior:smooth`（app.css 原 232 行）⇒
    **任何** `el.scrollTop = x` 赋值都会被 CSS 变成动画；②恢复会话那条定位是
    `setTimeout(…, 100)` 之后才赋值（`query-store.js::switchConversation` 末尾）⇒
    顶部先被画出来，100ms 后页面再"平滑地"滚到底，就是用户看到的那条自上而下的动画。
    改法：`#chat` **删掉** `scroll-behavior:smooth`（平滑改为各调用点显式传 `behavior:'smooth'`），
    恢复/切会话改成 `Vue.nextTick(...)` + 直接赋值（在消息 patch 完、同一次绘制之前钉到底部）。
    必须人工过：
    ① **有历史会话时刷新主页**：进来就是最后一轮回答的底部，**没有任何滚动动画**，
       也不会先看到顶部内容再跳；
    ② 从对话列表**切会话**：同样是瞬时就位（同样不该有下拉动画）；
    ③ **发送新问题**：新问题/回答卡片的跟滚**仍然是平滑的**（显式 smooth，别改没了）；
    ④ 「回到底部」按钮、悬停问句条点击跳转：仍然平滑；
    ⑤ **没有任何历史会话**时（新用户/全部删光）：主页停在欢迎页顶部，⛔ 不应被强制滚到底；
    ⑥ 回答很长时中途往上翻，随后不再有新消息 ⇒ 位置**不被抢回去**（FAB 自动跟滚只在近底部生效）。

325. 🆕 **深色体检第二轮：用户中心 / 门户主色底 / 爬虫主色底 / 三个小页（2026-10-27 已改）**：
    ① **`user.html` 此前一条 `[data-theme="dark"]` 都没有**（它读主题、也吃 app.css 令牌，但 56 处颜色全写死）：
       最要命是**纯文字的角色色**（`.role-color-*`，角色下拉项 + 角色统计行）—— `#0c4a6e` 压 `#132238`
       只有 **1.69:1**、`#1e40af` 1.83、`#5b21b6` 1.78，深色下基本看不见。现换同色相亮档（#67e8f9 / #93c5fd /
       #c084fc，均 ≥5.2:1）；`.badge-*` / `.role-picker-btn.badge-*` / `.audit-login|query` / `.cm-warn-note` /
       `.cm-qps` / `.footer-logout:hover` 一并「底变深、字提亮」。
       ⛔ `.qr-box{background:#fff}`（二维码必须白底）与开关小白点**不动**。
    ② **六个语义 token 从来没定义**：`app.js` 全写成 `var(--warning-text,#92400e)`，而 app.css 里
       `--warning-text / --warning-bg / --danger-bg / --danger-text / --danger-light / --success-light`
       **一个都没有** ⇒ 深色下悄悄回落成浅色值（`--warning-text` #92400e = **2.25:1**、`--warning-bg`
       #fef3c7 = 一块亮黄）。现两套主题都补上；`--bg-soft`（user.html 三处）也补了。
       与 `--text-dim` 是同一个坑：**未定义的 token 不报错，只是用错的颜色**。
    ③ **白字压在提亮后的主色上**：门户深色 `--primary`=#4da8ff，`background:var(--primary);color:#fff`
       共 **22 条规则**（主按钮 / 用户气泡 / 左栏选中 / 发送键 / 分段按钮…）⇒ **2.51:1**。
       新增 `--on-primary`（浅 #fff / 深 #0c1929，7.05:1），22 条全换；发送键那个白箭头与
       `.kb-picker-opt.active` 的白图标一并换。爬虫同病：深色 `--c-accent`=#93a5fb，**10 条**规则白字
       只有 2.33:1 ⇒ 改走 `var(--c-on-accent)`；`.wb-btn-primary`（深色 `--c-primary`=#7b73f5，白字 3.74:1）
       同改。**浅色模式值未变**（`--on-primary` 浅色就是 #fff）。
    ④ 小项：`board.html` 删除键 hover 的浅粉底加深色覆盖（`.card-ft` + `.gallery-tile` 两处）；
       `nl2sql-eval.html` 红/绿提示字提亮（#ef4444→#f87171、#0f9f74→#34d399）；`login.html` 备案号换 token；
       `app.css` 里 `.doc-error` 的提示气泡原是 `background:var(--text);color:#fff`（深色下 `--text` 是浅灰
       ⇒ 白字消失），改 `color:var(--bg)`，与 `.sb-tip` 同口径。
    必须人工过：
    ① 深色进「用户中心」：成员/邀请里点开**角色下拉**，五个角色名**都看得清**（原先几乎与背景同色）；
       角色统计行同理；角色徽章与审计徽章是深底亮字（⛔ 不是一块块浅色补丁）；
    ② 深色下门户主按钮 / 用户消息气泡 / 左栏选中项 / 发送键：字与图标是**深色**、读得清；
       悬停（`brightness(1.1)`）不发灰；**浅色下这些按钮与改前逐像素一致**；
    ③ 深色下爬虫的激活药丸/步骤序号/模板芯片、`.wb-btn-primary` 同样是深字；
    ④ 深色下语料库角标（`--warning-bg`）、治理提示（`--warning-text`）是深底亮黄，⛔ 不是亮黄块；
    ⑤ `.doc-error` 悬停气泡在深色下字是深的；
    ⑥ `board.html` 深色删除键悬停不是亮粉块；`nl2sql-eval` 失败/通过徽章在深色下可读；
       登录页备案号在深色下不是一根看不见的灰线。

324. 🆕 **深色底统一到门户深蓝（2026-10-27 已改，用户当场报「调度发黑、其他偏蓝」）**：
    全仓原本有**三套互不相干的暗色**：门户 `app.css` 海军蓝（`#0c1929 / #132238 / #152640`）、
    `agent.css` 与 `extraction.css` 中性近黑（`#0f1117 / #1a1d27 / #22262f`）、爬虫 `#app` 靛蓝玻璃画布。
    并排看就是「模块发黑、门户发蓝」⇒ 现已把 `agent.css` + `extraction.css` 的暗色基座**逐字对齐门户**
    （`--c-bg/#0c1929`、`--c-surface/#132238`、`--c-surface-alt/#152640`）。
    ⚠️ 边框**没有**照抄门户（`#16283f/#12223a` 那套比卡面还淡），而是保原明度差只换色相：
    `#232834→#1b2a40`（压在 `#132238` 上 1.10:1，旧 1.14:1）；卡面 vs 页底 `1.11:1`（旧 1.12:1）。
    `extraction.css` 那批派生暗色（表头/斑马/悬停行/按钮/面板/洗色/统计卡）也一并换成海军蓝同族，
    **明度差逐个对齐旧值**：表头 1.07 / 斑马 1.05 / 悬停行 1.22 / 按钮底 1.13 / 按钮悬停 1.31。
    🔴 第一版斑马取 `#132138`，对卡面只有 **1.01:1** ⇒ 斑马纹等于消失（换色相只顾"都深蓝"就会踩到）。
    爬虫不受影响：它的侧栏/卡片在 `crawl.css` 里用自带玻璃覆盖了 `--c-surface/-alt/-border`。
    必须人工过：
    ① 深色下并排打开**门户 / 智能调度 / 智能提取**：三处底色是**同一种海军蓝**，
       ⛔ 不再是「调度/提取发黑、门户发蓝」，也⛔ 不是「灰卡套蓝底」；
    ② 调度页：左栏/对话区/卡片仍是**页面底 < 卡面 < 悬停/输入** 的层次，卡片没糊进背景；
    ③ 提取页任务列表：表头、**斑马行**、悬停行在深色下都还**分得出来**（⛔ 斑马与卡面同色）；
    ④ 主色 `#93a5fb` 当文字（链接/键名）仍清楚；琥珀警示字 `#fbbf24`、绿/红状态字仍亮；
    ⑤ 深色进爬虫（`/crawl`）⇒ 侧栏与驾驶舱**与上一批 #323 一致**（⛔ 没被这轮改成蓝底卡片）；
    ⑥ 浅色回归：两个 SPA 与改前逐像素一致（本轮只动 `[data-theme="dark"]` 块与暗色 token）。

323. 🆕 **爬虫驾驶舱白面板 + 报表预览深色收尾（2026-10-27 已改）**：
    C｜`frontend-crawl/src/crawl.css`：2026-09-03 那两条玻璃化覆盖（`.wb-panel/.wb-quick-panel/.wb-risk-card`
    与 `.wb-head-actions .wb-btn-ghost`）注释写的是「深色不加覆盖、维持 `--wb-glass`」，但规则**没加守卫**
    且写在基线 `.wb-panel{background:var(--wb-glass)}` 之后 ⇒ 深色实际吃的是 `rgba(255,255,255,.55)` 近实白。
    现补 `:root:not([data-theme="dark"])`，深色回落到 `.20/.13` 白提实玻璃。另补三处状态文字深色亮档
    （`.ts-paused`、`.sc-last-time/.run-cell` 的 paused/partial/empty）——浅色那几个 `#0e7490/#a9701c/#8a6a4e`
    压在暗底上几乎看不清。产物已重建：`crawl-dist/css/index.YEgPzb9k.css` + `js/index.7GmnqBUP.js`。
    D｜`board.html` 报表预览：斑马 `#f8fafc`→`var(--surface-alt)`，`h2` 深字→`var(--text)`，
    `h3` `#4f46e5`→`var(--primary)`，`h4/h5` `#64748b`→`var(--text-secondary)`。
    ⛔ **故意保持浅色**（别当漏改）：同文件里导出报告用的 HTML 字符串模板、`reportFormat==='html'`
    时强制 `color:#1a1a1a;background:#fff` 的报告文档预览（它预览的就是一张浅色公文）、
    `.preview-pane pre`（`#1e293b` 深色代码块，两个主题都该深）、爬虫的 `.pd-iframe{background:#fff}`。
    必须人工过：
    ① 深色进「智能调度 → 驾驶舱」：今日概览 / 任务运行状态 / 快速创建 / 资源与风险**四块主卡面**
       都是暗玻璃（⛔ 不是四块近实白板），卡上小字读得清；右上「刷新大盘」按钮同理；
    ② 驾驶舱内嵌 chip（今日统计 / 任务行 / 快捷卡 / 风险行）仍是**近实提亮**的一层，与卡面分层；
    ③ 浅色回归：这四块卡面仍是 `.55` 半透明白玻璃（透出画布色斑），与改前一致；
    ④ 任务历史状态片「已暂停」深色下是亮青、时间列「暂停中/部分采集/未采集到」是亮青/亮琥珀/亮棕
       （⛔ 不是压暗得看不清的深青/深棕）；
    ⑤ 深色下打开报表预览：斑马行与标题是深底浅字，`pre` 代码块仍是深块（两块都深是正常的）；
    ⑥ 浅色下报表预览与改前肉眼无差。

    **第二批（2026-10-27，用户复报「驾驶舱还是太白」）** —— 上一批只把 `.55` 白收到 token，白度仍停在 `.20/.13`：
    ① **流转资产四颗球是主因**：`.node` 底色原本是 `color-mix(--node-h 12%/26%, #ffffff)` —— 混的是**纯白**，
       再加 2px 白边 + 白 outline + 白色内发光 + 白色外发光 + 两侧纯白光束 ⇒ 暗底上就是四颗近白发光的球。
       深色已改「暗玻璃球 + 彩色光晕」：底色改混暗底（`#1d2133` / `#171a27`），白边压到 `.20`、outline `.10`、
       内发光 `.07`，光晕只留 `--node-h`。`.node-blue/-teal/-output` **各自重新声明过 box-shadow**，也一并覆盖
       （只改 `.node` 不覆盖它们 = 没改）。
    ② **卡面白度下调**（仅深色）：`--wb-glass` `.20/.13 → .13/.09`、`--c-surface` `.17/.11 → .12/.08`、
       `--c-surface-alt` `.13 → .06`、`--c-input-bg` `.07 → .05`。旧注释称 `.20` 是「提实保可读」，实测
       **方向反了**：抬白度抬的是奶白感，辅助字 `--wb-muted` 压在更亮的卡上对比反而更低（2.4:1 ⇒ 收白后 3.1:1）。
    ③ `.wb-risk` 风险行深色改落 `--c-surface-alt`（卡面 `.13` 与 `--c-surface` `.12` 只差 1 档，会与卡面糊成一片）。
    补充判据：
    ⑦ 驾驶舱流转带：四颗球是**深色染底 + 彩色光晕**（⛔ 不是近白发光球），球上数字与标签仍清楚；
       两侧连接光束是节点色微光（⛔ 不是纯白亮条）；
    ⑧ 四块主卡面的暗度与门户其他深色页同一档，⛔ 不再是「灰白卡」；
    ⑨ 卡内芯片（今日四宫格 / 任务行 / 风险行）**比卡面暗**、边界可辨（⛔ 与卡面同色糊成一片）；
    ⑩ 浅色模式这些卡片仍与改前逐像素一致（本轮只动了 `[data-theme="dark"]` 与暗色 token）。

322. 🆕 **`/extraction` 接上主题 + `extraction.css` 去写死浅色（2026-10-27 已改）**：
    改前 `/extraction` 是**唯一一个完全没接主题**的 SPA：`frontend-extraction/index.html` 写死
    `<html data-theme="light">`、产物里 `nl2sql-theme` 零命中 ⇒ 主门户切深色后进提取页仍是亮的。
    现在首行加了与 crawl/agent 同款引导脚本（读同一个 `nl2sql-theme`），并把 `extraction.css`
    里写死浅色的面换成 token（表头/斑马/悬停行、`.col-original`/`.col-fields`、`.tool-btn`、
    行内 code、`mark.src-extracted`、`.timeline-entry.failed`、`.progress` 轨道、各种 hover 底色、
    blockquote、空态 `.lo-wrap`/`.es-wrap`），再给深色块加 `color-scheme: dark`；SPA 模板里
    12 处内联 `background:#fff` 也一并改成 `var(--c-surface)`。浅色值＝原字面量 ⇒ 浅色下应看不出差别。
    必须人工过：
    ⓪ **每页顶部那条标题行（`.main-header`）不再是一条白光**：改前是写死的
       `linear-gradient(180deg,#f8faff,transparent)`，深色下就是盖在页面顶上的一块白；现走
       `--c-header-wash`（深色 `#161a24`，只比 `--c-bg` 亮一点点）。抽查三个页签（任务 / 审校 / 配置）——
       标题行与下方内容**同一底色家族**，⛔ 不是一条白带、也⛔ 不是一条更亮的"打光"带；
       顺带看「告警历史」空态的章鱼插画底（`.alert-octopus-empty`）已变深、章鱼本体仍白（插画）；
    ① 主门户切深色 → 点左侧「智能提取」⇒ 整页**是深色**（改前永远亮）；刷新页面**不闪一帧白**；
    ② 任务列表：表头、斑马行、鼠标悬停行都是深灰（⛔ 不是白底/浅蓝白底）；
    ③ 审核台左右两栏（原文 / 字段）底色跟着深，两栏仍**可区分**（不是糊成一块）；
    ④ `.tool-btn` 一类浅灰按钮：深底+浅字，hover 不跳回白底；
    ⑤ 任务详情里的时间线：失败行是**暗红**不是亮粉；`mark.src-extracted` 高亮是暗黄不是亮黄；
    ⑥ 原生 `<select>` 弹层与滚动条也变深（`color-scheme`）；⛔ 若下拉仍是白色弹层，就是这行没生效；
    ⑦ **浅色模式回归**：同一批页面在浅色下与改前**肉眼无差**（token 浅色值就是原来那些字面量）；
    ⑦b **统计卡**（任务 / 定时 / 权限 / 审校 / 配置 / 任务链页顶部那排）：深色下是**低饱和深底 + 亮数字**
       （绿/红/紫/琥珀各一支），⛔ 不是浅绿/浅红/浅紫的发光块；左边 4px 彩条仍在、颜色不变；
       悬停不再有彩色辉光（深色下辉光本来就看不见，不算回归）；
    ⑦c **状态片**（待执行/处理中/已完成/部分完成/失败/已暂停）：深底 + 浅字，五种色相都读得出来；
       ⛔ 不出现「深底深字」或「浅底浅字」；
    ⑦d **模型卡三态**（测试通过绿 / 失败红 / 未测橙）：深色下是深色染底，⛔ 不是三块浅色卡；
       「测试连接」结果条（✅ / ❌）同理；
    ⑦e 各页里的灰字（说明文字、小标题、时间戳、右侧 JSON 面板**除外**——那是深色代码块，本来就深）：
       深色下都读得清；⛔ 若某处灰字发黑看不清，说明漏了一个写死的 `color:#…`；
    ⑧ ⛔ 空态吉祥物气泡（`.lo-bubble` 等）**仍是白色**——那是插画，故意的；
    ⑨ 主题是**从主门户继承**的：提取页本身没有切换按钮（与爬虫/调度一致），⛔ 别报「找不到切换」。

321. 🆕 **补上全站一直缺的 `--text-dim` token（2026-10-26 已改）**：
    这个 token 以前**全仓没有定义**（只有 `share.html` 自己的 `:root` 里有），而 `color:var(--text-dim)`
    有 148 处（`app.js`）+ 61（`user.html`）+ 33（`board.html`）+ 17（`app.css`）+ 16（`nl2sql-eval.html`）…
    ⇒ 无效值在计算阶段回落成**继承**，本该压暗的说明性小字一直跟正文一样深。现补在
    `css/app.css` 的 `:root`（`#a0aec0`）与 `[data-theme="dark"]`（`#55657c`）。必须人工过：
    ① 浅色下：版本号 / 计数 / 空态提示这类小字**明显比正文浅一档**（改前是和正文同色）；
    ② 深色下：同样的小字比 `--text-secondary` **更暗**（⛔ 不是更亮 —— 若变亮就是层级倒置，
       说明深色块那行没生效、落到了浅色的 `#a0aec0`）；
    ③ 抽查三处具体位置：门户底部状态栏版本号（`.sb-version`）、告警渠道右栏空态提示、
       数据看板报告预览里的说明行；深浅色各看一眼，⛔ 不出现"关键信息也用这个色"（它只给非关键信息）；
    ④ 无肉眼可见布局位移（只改颜色）；深色下 `--text-dim` 与 `--c-bg` 的对比仍读得出来（别糊成一片）。

320. 🆕 **左侧图标栏（`left-nav-bar`）换了顺序（2026-10-26 已改）**：
    用户拍板的新顺序：**大屏 → 调度 → 爬虫 → 提取 → 知识库 → 语义 → 数据源 → 设置 → 用户**。
    原先：爬虫 → 提取 → 调度 → 大屏 → 语义 → 数据源 → 知识库 → 设置 → 用户。只调了顺序，
    显隐条件（`featureOn` / `can`）与容器结构（顶 ☰、分隔线、`flex:1` 撑开、条底对齐）**一字未动**。
    必须人工过：
    ① 工作台 `/` 左侧那条 36px 栏从上到下就是上表顺序（悬浮提示逐个对得上：全局大屏 / 智能调度 /
       爬虫采集 / 智能提取 / 知识库管理 / 语义层配置 / 数据源管理 / 系统配置 / 用户名@空间）；
    ② 关掉某个模块（或换一个没买该空间能力的租户）⇒ 那颗**整颗消失**，**剩下的相对顺序不变**
       （⛔ 不是留空位、也不是乱序）；
    ③ `can('semantic')` / `can('system_config')` 为假的角色 ⇒ 对应按钮不出现，顺序同样不乱；
    ④ 九颗仍**贴着栏底**（上方留白、☰ 仍在最顶），⛔ 别出现「全挤到顶部」；
    ⑤ 点四颗 `<a>`（大屏/调度/爬虫/提取/知识库）都能整页跳对地址；三颗 button（语义/数据源/设置）
       仍各自打开弹层、⛔ 不是跳页；
    ⑥ 窄屏（`--leftnav-w` 降到 32px）⇒ 图标不溢出、不换行。

319. 🆕 **「告警渠道」内部改成主从布局（左竖列 / 右编辑区，2026-10-26 已改）**：
    原先是一面 `auto-fill minmax(170px)` 的小卡片墙、点一张在**下方**展开表单 ⇒ 弹窗放大到 1440 后
    卡片墙只占顶部一条、下面全是空，每张卡也只塞得下名字+一行状态（用户报「卡片太小、太空」）。
    现在：左侧 **240px 竖列**（28px 图标 + 13px 名字 + 状态灯），右侧编辑区吃满剩余宽度
    （仍是 `cols-3`，每格 ~360px），操作条用 `margin-top:auto` 贴到卡片底部；未选中时右栏是
    虚线空态提示。`select()` 同时改成**再点同一行不收起**。必须人工过：
    ① 系统设置 → 告警渠道 ⇒ 左边一列五个渠道（邮件/飞书/钉钉/企微/短信，名称与顺序不变），
       右边默认是「← 选一个渠道进行配置」的虚线空态 —— ⛔ 不是原来那面小卡片墙；
    ② 点「邮件」⇒ 右栏出现「图标 + 名字 + 改动需点「保存」才生效」，字段三列铺开；
       **「测试连接 / 保存」两颗按钮贴在卡片下沿**（⛔ 不是悬在字段下方的中间位置）；
       保存后「✅ 已保存」出现在按钮**上方**、右栏**不消失**；
    ③ **再点一次「邮件」** ⇒ 右栏**不变**（⛔ 不是变空）；改了字段没保存就点「短信」⇒ 切到短信、
       未保存的改动丢掉（与旧版同口径），⛔ 不弹错；
    ④ 左列状态灯随保存/测试刷新：未启用=灰「未启用」· 启用但没测过=红「未验证」/`status_msg` ·
       测通=绿「连接正常」；
    ⑤ **窄屏（≤1080px）**：左右并排挤不下时**上下换行**，⛔ 不出现 150px 碎格子、不横向溢出；
    ⑥ 整屏**不出现双滚动条**（渠道多于可视高度时左列**自己**滚，弹层内 `.set-body` 滚，页面不跟着滚）；
       深浅色下选中行的 `--primary-light` 底色 + 主色边框都看得清；
    ⑦ 「测试连接」在未启用渠道上仍显示 ❌「渠道未启用」（判定读 `ok`，⛔ 只看 HTTP 200 会显示成通过）；
    ⑧ 回归：无渠道权限的角色（`canChannels` 为假）⇒ 「告警」tab 与面板都不渲染（本批未动）。
    ⚠️ **风险点**：右栏编辑区的 `flex:1` 与左列 `flex:0 0 240px` 依赖同一条高度链（`.set-body` 的
       `flex:1` + 弹窗 90vh）⇒ 若看到**按钮没贴底**或**右栏塌成一条**，就是这条链断了（先怀疑
       `.set-grid` / `.set-card` 的 `margin-bottom` 没清零，见 #318 ⑥）。

318. 🆕 **两个弹窗放大到与「数据地图」同尺寸（2026-10-26 已改）**：
    改前：语义层配置 `max-width:860px;height:80vh`，三栏（分组目录/条目/编辑表单）里右栏被挤成一条，
    长 `expr` 与定义没法看；系统设置 `max-width:960px`（来自 `.settings-box`，app.css **未动**，
    走内联覆盖）。现两处与数据地图同一组数：`width:96vw;max-width:1440px;height:90vh`。必须人工过：
    ① 大屏下两个弹窗都明显变宽变高（语义层右侧编辑表单不再被挤成窄条；系统设置 LLM 屏的三列字段
       铺开但不至于拉成一条，输入框仍好读）；
    ② **窄屏（≤1080px）**两处都仍可用：语义层三栏不挤没、系统设置 tab 条与字段不横向溢出、
       弹窗**不出现双滚动条**（弹层内 `.set-body` / 面板自己滚，页面不跟着滚）；
    ③ 语义层：拖分组目录分隔条仍正常（宽度记忆 120~420 不变），放大后左栏不会被拉得过宽；
       历史/待审面板在这个高度下不撑破弹窗、内部滚动正常（与 #315 ⑨ 同一条看）；
    ④ 系统设置：切 tab（LLM / 默认连接 / 高级 / 告警渠道）**高度不跳**（原来 content 少的那屏会不会
       缩成一条，这次钉死 90vh 后应该都等高）；底部「保存配置」按钮始终可见或随 `.set-body` 滚动可达；
    ⑤ **子 tab 铺满高度**（用户拍板的口径：卡片纵向撑到底，⛔ 不是两卡并排、也不是缩小字段）：
       默认连接 / 高级 / 告警渠道三屏的**最后一张卡 `flex:1`** 吃掉剩余高度（边距置 0，避免
       「100% + 12px」多出一条滚动）；⛔ 字段列数与排布**保持原样**（cols-3 / cols-4 未动）。
       必须人工确认：切到这三屏时**下方不再大片空白**、卡片底边贴近「空间工具」工具栏；
       内容超出时照常滚动、**不出现双滚动条**；LLM 屏（本来就长）**不该被压扁**。
    ⑥ ⚠️ **风险点**：`min-height:100%` 依赖 `.set-body` 的高度（`.settings-box` 90vh + flex:1
       才有确定高度）⇒ 若看到某屏**没铺满**或**凭空出现竖向滚动条**，就是这条链断了（下一个
       嫌疑是 `.set-card` 的 `margin-bottom` 没被清零）；深浅色下卡片边框/输入框对比度应与改前一致。

317. 🆕 **语义层列表顺序：新加的排最上面（2026-10-26 已改）**：
    用户报「新增的都没有顺序」。原先列表就是**库的插入顺序** ⇒ 刚保存的那条沉在分组最末，
    一屏内看不出来，像没加进去。现在 `folderItems` / `relationItems` 按 `created_at` 倒序
    （并列＝同一秒导入的保持原顺序；`created_at` 为空的历史行排最后）。必须人工过：
    ① 某分组里新增一条术语/指标 ⇒ 保存后它出现在**该分组第一行**（⛔ 不是最末）；
    ② 再新增第二条 ⇒ 它在第一条**上面**（严格时间倒序）；
    ③ 「表关联」tab 新增一条 ⇒ 出现在网格**第一个**；
    ④ 整包装（公安）的分组**内部顺序不变**（同一秒导入＝并列 ⇒ 保留文件编排顺序）；
    ⑤ 批量移动到别的分组后，两个分组里都是最新的在前，且**刷新/重开弹层后不变**。
    ⚠️ 左栏**分组目录**本身仍是存储顺序、新分类追加在末尾（本批刻意没改）。

316. 🆕 **语义层「首开弹层分组目录空白 / 0 条术语」（语义 store 懒加载，2026-10-26 已修）**：
    用户报「admin 选了公安却没有分组目录，有时候又正常」。根因＝`GET /semantic` 没调
    `ensure_loaded()`（`terms` 是普通属性）；「有时候」＝`GET /skill-packs` 的 `count_by_pack()`
    顺带把同一实例加载好 ⇒ 首开空、再开有。判据 `test_semantic_lazy_load.py`，变异 E1/E2 全红。
    必须人工过（**重启 :8000 + 硬刷新**后）：
    ① 冷启动后**第一次**打开语义层配置 ⇒ 左侧分组目录直接列出公安包的「人员管控/分析研判/布控预警/
       案件管理/数据源」等分类，右侧术语/指标条数非 0（⛔ 不是"关掉再开才有"）；
    ② 「导出」得到的 Excel 里**有行**（⛔ 不是只有表头）—— 同样在**第一次**就点；
    ③ 人为让 `/api/v1/semantic` 失败（如退出登录后停在弹层）⇒ 顶部出现红条
       「语义层数据没加载出来（HTTP 401）：下面看到的空列表**不代表没有数据**」，⛔ 不是静默空白。

315. 🆕 **语义层「提交审核 / 待审核 / 改版历史 + 回滚」（O-7 后半 + O-8，2026-10-26）—— 界面零验证**：
    后端判据与变异（A1~A9 / B1~B5 / C1~C2）全红，前端只做了模板编译（40 个模板 0 失败），
    **没在浏览器里走一遍**。前置：语义层配置工具条末尾的「口径审核」勾选框（admin 可见）—— 见 ⑩。必须人工过：
    ① 审核**关**（默认）⇒ 编辑表单按钮仍是「保存」/「添加」，改完立刻生效，⛔ 行为与今天一致；
    ② 审核**开** ⇒ 按钮变「提交审核」且 hover 有说明；analyst 改一条术语后提交 ⇒
       **列表里那条的值不变**，页内出现「已提交，正在用的口径暂时不变（等审核通过后生效）」，
       **表单自动收起**；再点开同一条 ⇒ 标题行有「有待审改动」琥珀标记；⛔ 没有 toast；
    ③ 工具条出现「待审核 N」（N 与实际条数一致；**admin 才看得见**，analyst 看不见按钮且直接访问接口是 403）；
       点开 ⇒ 面板列出条目（类型/名称/动作/提交人/时间），通过一条 ⇒ 列表里立刻出现新值、N 减一；
    ④ 驳回：**不写理由**点驳回 ⇒ 该行输入框变红 + 面板顶部提示「驳回必须填写理由…」；
       写了理由再点 ⇒ 该行消失，历史里那条显示「已驳回」并在理由处显示原话；
    ⑤ 历史：编辑一条改过两次的术语 ⇒ 标题行「历史 · rN」可点 ⇒ 面板按版本列出（r1/r2… 动作/状态/人/时间），
       「回滚到此版本」只出现在**已生效**的行；点回滚 ⇒ 页内出现「已回滚到 rN」，
       列表值变回去、历史**多一条 rN+1**（旧记录一条不少）；
       ⛔ 审核开时回滚应变成「已提交回滚…（待审核）」且列表值不变；
    ⑥ 审核开 + 删除：两击删除后条目**仍在列表里**，页内有「删除已提交…」提示（⛔ 别让人以为删失败）；
       批量删除 / 批量移动同样要有提示；
    ⑦ 新建条目在待审期间**不出现在列表里**；通过后 id 与提交时一致（历史里能对上）；
    ⑧ 导入（审核开）⇒ 预览确认后返回「pending N」，待审面板里这些条目来源显示「（导入）」、
       同一批 batch 的行相邻；撞别名的行**不进待审**；
    ⑨ 深浅主题 + 窄屏（≤1080px）下：待审面板与历史面板不撑破弹窗、长理由/长名称省略号正常、
       面板内滚动而弹窗不双滚动；「历史 · rN」与 ✕ 不重叠。
    ⑩ **审核开关**（新增写入口，`POST /semantic/review`）：admin 在工具条末尾看到「口径审核：关/开」；
       勾上 ⇒ 页内蓝条「已开启口径审核…」且保存按钮立刻变「提交审核」；analyst **看不到**这颗勾选框
       （直接调接口应 403）；取消勾选 ⇒ 蓝条「已关闭…」、按钮回「保存」；
       ⚠️ 关掉后若还有存量待审，「待审核 N」**照常显示**（⛔ 不是清零）；
       ⚠️ 断网/后端 500 时勾选框必须**弹回原位** + 红条，⛔ 别停在「已开启」的假象上。
    ⑪ **「历史 · rN」的排版与点击**（用户报过：点不动 + 与 ✕ 粘在一起）：标题行右侧顺序是
       「历史 · rN」（带边框的胶囊）→ ✕，两者有间距、都点得到；在列表**靠下**的卡片上点「历史」
       ⇒ 面板出现且弹层自动滚到能看见它（⛔ 不是"点了没反应"）。关联（relations）的编辑表单同一条。
    ⑫ **保存/提交成功后编辑窗口自动收起**（用户报「新增、提交审核之后窗口常驻」）：
       审核**关** ⇒ 点「添加」新增一条，保存后窗口关掉、新条目出现在该分组**第一行**；
       审核**开** ⇒ 点「提交审核」后同样收起，页内提示照常可见（提示渲染在工具条下方，不随表单走），
       且列表里**不会**出现这条（待审未生效，属正常）；⛔ 不再原地留一个空白表单。

314. 🆕 **语义层「导入先预览」面板（O-7 前两段，2026-10-26）—— 界面零验证**：
    后端 7 条判据 + 4 条变异全红，前端只做了模板编译（40 个模板 0 失败），**没在浏览器里走一遍**。
    必须人工过：
    ① 语义层 → 术语/指标 tab 的「导入」⇒ 选一份正常 xlsx ⇒ 出现页内预览块：
       「将新增 N 个术语、M 个指标；同名跳过 K 条」，⛔ 此时**列表里还没有新条目**（没写库）；
    ② 点「确认导入」⇒ 列表刷新、出现「已导入 N 个术语…」，且只剩「知道了」一个按钮
       （再点不会重复写一遍）；点「取消」⇒ 面板消失、列表不变；
    ③ 选一份**别名和别人撞了**的 xlsx ⇒ 预览里列出「第 X 行「名字」— 「词」已经被术语「…」占用」，
       并明说这些行不会导入；确认后那几行确实没进列表，**其余行正常进**；
    ④ 选一份自己内部两行别名互撞的 xlsx ⇒ 第二行被标出「与文件第 N 行的「…」重复」；
    ⑤ 选一份引用了不存在表的 xlsx ⇒ 「有 N 处在当前表结构里找不到」+ 仍会导入；
       把数据源连接停掉再试 ⇒ 顶部出现「扫描范围：0 张表 —— …这一项没查成」；
    ⑥ 选一个**不是 xlsx** 的文件（改后缀的 txt/png）⇒ 「导入失败：不是有效的 Excel 文件：…」，
       ⛔ 不是空白、不是 500、⛔ 不是 toast；
    ⑦ 导出件里插一列再导入 ⇒ 各字段仍落在正确位置（按表头取列），⛔ 发布态/可见角色错位；
    ⑧ 深浅主题 + 窄屏下这块预览（长冲突列表最多列 20 行）不撑破布局、按钮不错位。

313. 🆕 **语义体检 / 标注体检的「扫描范围」+ 数据地图「表结构有变化」琥珀条（O-10#3/#5，2026-10-26）—— 界面零验证**：
    后端 8 条判据 + 5 条变异全红（`tests/test_dangling_refs.py`），但**这三处界面一次没在浏览器里看过**。
    必须人工过：
    ① 语义层 → 体检（扫得到表时）⇒ **不出现**琥珀的扫描范围行，「没有发现口径问题」照常；
    ② 造一个扫不到的场景（实例级数据源没选库，或把某数据源的连接停掉）⇒ 体检顶部出现
       「扫描范围：共 N 张表；M 个数据源没扫到（名字：原因）」—— 且当 N=0 时，空态文案换成
       「只跑了缺字段那几项检查（没扫到表结构）」，⛔ 不再说「没有发现口径问题」；
       字段标注的「字段体检」同一屏的逻辑同样要过一遍（两处是分别写的，别只验一处）；
    ③ 悬挂条目本身：把某个指标的默认表改成 `orderz` 保存（保存会拦冲突但**不拦悬挂**）⇒
       体检出现一条「默认表 orderz 在当前表结构里不存在」；把某列标注后去数据库改名/删表 ⇒
       标注体检出现「这张表（或这个字段）在当前表结构里不存在；标注仍会进提示词」，
       且 `表名` 为空的悬挂行**不会**渲染成一个多余的「.」；
    ④ 数据地图 → 点「刷新」⇒ 表结构真变了才出现琥珀条「表结构有变化（本次刷新与上次内省相比）」，
       列出新增表 / 消失的表 / 新增字段 / 少了字段；点 ✕ 可收起；
    ⑤ 关键反面：**第一次打开**（缓存冷）就点刷新 ⇒ ⛔ **不能**把全部表都报成「新增表」；
       表结构没变的刷新 ⇒ 不出现这条琥珀条；
    ⑥ 深浅主题下琥珀条文字可读、窄弹层下长表名列表不撑破布局（`flex-shrink:0` 那块别顶出一屏）。

312. 🆕 **字段标注弹层的「角色」按钮行（O-9，2026-10-26）—— 界面零验证**：
    后端闸门与提示词侧有 12 条判据 + 4 条变异（`tests/test_column_roles_aggregate.py` 全红），
    但**这一行按钮没在浏览器里点过**。必须人工过：
    ① 数据地图 → 点开某列 → 「角色」一行：**自动 / 度量 / 维度 / 时间 / 标识** 五个按钮横排，
       默认选中「自动」（`aria-pressed=true`、边框与文字是主色、字加粗）；
       下面一行「当前：…」是**白话说明**（外行看得懂「编号求和没有业务含义」那种程度）；
    ② 点「度量」⇒ 只有它高亮，其余四个回落，**同时那一行说明换成度量的解释**，
       再点「维度 / 时间 / 标识」⇒ 说明逐项不同（⛔ 不是永远同一句静态提示）；
       鼠标停在任一按钮上出现悬停提示；再点「自动」⇒ 回到全不选的默认态 + 自动那句说明；
    ③ 只填角色、描述/枚举/值域都留空 ⇒ 点保存后**不报错**，该列仍算「有标注」
       （列表里显示「角色 度量」）；把角色也点回「自动」再保存 ⇒ 该列标注**整条消失**；
    ④ 重新打开同一列 ⇒ 角色按钮**回显**上次保存的值（⛔ 不是永远「自动」）；
    ⑤ 导出 CSV ⇒ 最后一列是 `role`，值是小写的 `measure/dimension/time/key`（未标 ⇒ 空）；
       把该列改成 `key` 再导入 ⇒ 弹层里回显「标识」，且导入计数是 updated 不是 added；
    ⑥ 窄弹层（列详情区被挤）、深浅主题下五个按钮**不换行错位、不溢出**、选中态可分辨；
    ⑦ 真实效果：把某张表的 `id`（主键）在标注里标成「度量」⇒ 问一句 SUM(id) **不被**拦截
       （人工覆盖优先于自动推断，这是设计，⛔ 别当 bug）。

311. 🆕 **NL2SQL「思考过程」面板 P1+P2（`5e0b7042` / `e7a44ab9`，2026-10-26）—— 界面零验证**：
    后端两个新事件**已补判据与变异**（`tests/test_pipeline_think_events.py`，4 条全如期红），
    但**面板本身一次都没在浏览器里看过**。必须人工过：
    ① 拖拽分隔条：宽度夹在 **360~460px**、默认 **380**；窗口变窄时上限落到 `可用宽-320`；
       松手后宽度保持（`thinkW` 只是组件状态，切线程/刷新会回默认，这是设计）；
    ② 五组默认展开态：意图 / Schema 召回 / 生成 SQL **展开**，推理 / 原始 Prompt **收起**；
       点组标题能切换，箭头方向跟着变；
    ③ 徽章在最前：异常组第一眼是**黄三角 / 红叉**（细线图标，13px），正常是绿勾，
       无状态组是灰底「—」；三色在**深色主题**下都能分辨（背景走 `color-mix`，⛔ 别退回写死 hex）；
    ④ 摘要行单行省略，鼠标悬停能看到完整 `title`；
    ⑤ 「修复前 / 修复后」两块**只在真修复时出现**；正常问一题 ⇒ 那一块**不存在**（不是空框、不是「无」）；
    ⑥ 原始 Prompt 组只在真调模型时出现（缓存命中 / 指标优先 ⇒ 整组显示「本次没有」，⛔ 不是空串）；
       system 文本超 400 字时出现「展开全文」，展开后限高 `50vh` 可滚，再点变「收起」；
    ⑦ 点「复制日志」⇒ 按钮变「已复制」，粘贴出来依次含：问句 → 摘要 → SQL → 各 Step（含 `[推理]`）
       → 修复前后 SQL → 校验报错 → System/User Prompt；再问下一题按钮回到「复制日志」；
    ⑧ 召回-使用对照（第 2 组内）：三行分别是**用上了**（绿）/ **不在召回里**（黄）/ **没用上**（灰）；
       走降级或召回为空 ⇒ 整块**不出现**；表名带反引号、CTE 别名**不许**被算成「没用上」；
       面板压到 360px 时三行不溢出（`think-chip` 要能换行）；
    ⑨ 深色主题下：面板底比主区域**暗一档**（`--surface-alt`），警告/错误行有淡底且文字可读；
    ⑩ 窗口窄到 ≤1080px 时面板挤压主区，主区不出现横向滚动条、SQL 块不被切掉。

310. 🆕 **提示词灰度试点（O-14，2026-10-26）—— 端到端零验证**：
    已接：试点空间 `pilot_prompt`（空空间），灰度 `builtin_default`、白名单只有它。
    ⚠️ **2026-10-26 已按判据 ② 判决转正一条**：禁裸 `SELECT *`（含 `COUNT(*)` 例外）已进
    `BUILTIN_SYSTEM_PROMPT` = **规则 10**，**所有**用内置默认模板的空间都有；
    留在灰度里的只剩规则 11（默认只出 SELECT、不出 DDL，证据不足）。
    指纹层面已实测「白名单外逐字节不变」。必须人工过：
    ① 切到试点空间问一题 ⇒ 过程面板里的提示词能看到规则 10 **和** 规则 11，且结果 SQL 无裸 `SELECT *`；
    ② 换任一**不在白名单**的空间问同一题 ⇒ 有规则 10、**没有**规则 11（不是隐藏，是不存在）；
    ③ 平台配置 › 提示词灰度：把试点空间移出名单保存 ⇒ **下一问**立刻回退，无需重启；
    ④ 灰度页的模板下拉只有内置模板；且任一空间的默认模板**永远不会**变成 `builtin_zh`
       （`update()` 拒绝内置 id，这是设计不是缺陷）；
    ⑤ 对试点空间问「某表某字段」⇒ 拼进提示词的 fewshot 示例里**没有** `SELECT *`（语料 3 条已改并重索引）；
    ⑥ 评估前后对比（判据 ②）**已出数**（2026-10-26，试点空间 21 条 × 两批，同一评估集同一数据源）：
       稳定版 7/20（0.35）、候选版 7/20（0.35），逐条 6 处翻转 3 好 3 坏 ⇒ 净 0；
       但 19/21 条 SQL 逐字节不同、稳定版 1 条裸 `SELECT *` 在候选版变 0 条 ⇒ **规则确实生效**。
       仍需人工确认的只剩：评估页上这两批（`stable` / `gray-candidate`）的对比视图能不能把
       「matched / judged」读对，且 `from_cache` 全为 0（缓存没混进来）。

309. 🆕 **评估页归因徽标与治理跳转（O-13 + O-10#4，2026-10-26）—— 界面零验证**：
    后端已接：每条失败条目落 `cause`（recall_miss / hallucination / exec_error /
    result_mismatch / unknown）与 `semantic_terms`（0 / NULL 三态）。必须人工过：
    ① 跑一批含**错表名**的用例 ⇒ 条目上出现「召回漏表」徽标，鼠标悬停有原因一句话；
    ② 把某张表的元数据权限撤掉再跑同一批 ⇒ 那条徽标变成「归因未知」（⛔ 不再是召回漏表）；
    ③ 错列名 ⇒ 「幻觉（编造列名）」，且条目下有「校验失败」链接，点开落在字段标注页；
    ④ 语义层没有相关术语的用例 ⇒ 出现「无匹配术语」链接，点开是语义层弹窗（`/?open=semantic`）；
    ⑤ **答对的条目**：条目上**没有任何**徽标与治理链接（不是灰色，是不存在）；
    ⑥ 语义解析失败（不是"没匹配到"）时**不显示**「无匹配术语」（NULL ≠ 0）；
    ⑦ 非管理员（analyst）点那条链接 ⇒ 语义层弹窗给「无权限/空列表」，页面**不白屏**。

308. 🆕 **O-6 表结构不完整时的琥珀提示（2026-10-26）—— 界面零验证**：
    后端已接：部分表内省失败 ⇒ 响应/`validation` 事件带 `degraded:{reason,tables}`，校验只对失败表放宽；
    整体读不到 ⇒ `schema_unavailable`，只做语法校验、**SQL 照样执行**。必须人工过：
    ① 部分失败（给某张表撤掉元数据权限）⇒ 结果卡在校验块旁多一块**琥珀提示**，写明
       「N 张表结构没读到（表名…）」，且 `validation_errors` 里**没有**「不存在」；
    ② 整体失败（元数据权限全无）⇒ 提示写「只做了语法校验…执行结果请核对」，**SQL 仍被执行**；
    ③ 正常库 ⇒ DOM 里**完全没有**这块提示（不是隐藏，是不存在）；
    ④ 过程面板「校验SQL」那一行：降级时写明「已放宽」，非降级时与改动前**一字不差**；
    ⑤ `/metrics` 出现 `nl2sql_validation_degraded_total{reason="partial_introspection"|"schema_unavailable"}`，
       且 `validation(pass/fail)` 计数口径没变。

307. 🆕 **O-15 链路熔断的用户可见文案（2026-10-26）—— 界面零验证**：
    后端已接：模型腿连续失败 ⇒ `/query` 返回 **503** + 「模型服务连续失败，查询链路已暂时熔断…」；
    执行腿连续失败 ⇒ 结果里 `execution_error` = 「数据库连续执行失败，已暂停对该数据源的查询…」，
    且 `execution` 事件带 `reason: breaker_open`。必须人工过：
    ① 把模型配置改成一个连不通的地址，连问 6 次（默认阈值 5）⇒ 前几次是接口错误，
       **之后**立刻变成那句人话原因，且**不再等待**（响应时间骤降）；
    ② 把数据源改成一个关掉的库，`execute=true` 连问 6 次 ⇒ 第 6 次起 `execution_error` 是
       「已暂停…」而不是原始的数据库报错，SQL 面板仍显示生成出的 SQL（**只是没执行**）；
    ③ 熔断期间问一个**缓存命中**的问题 ⇒ ⛔ 不该被模型腿拦住（缓存不经过模型，应正常出结果）；
    ④ 冷却后（默认 60s）恢复：第一次请求是试探，成功即彻底恢复；失败则**立刻**再暂停 60s；
    ⑤ 关掉「平台配置 › 查询与执行 › 执行与防护 › 查询链路熔断总开关」保存 ⇒ 行为回到「每次各失败一次」，
       且 `/metrics` 里没有新的 `nl2sql_breaker_open_total` 增量；
    ⑥ `/metrics` 能看到 `nl2sql_breaker_open_total{leg="llm"|"execution"}` 与
       `nl2sql_breaker_rejected_total{...}`，**不带**租户/数据源 label。

306. 🆕 **平台配置页新增两个修复旋钮（O-12，2026-10-26）—— 界面零验证**：
    「查询与执行 › 执行与防护」下多出 `sql_fix_enabled`（开关）与 `sql_fix_max_retries`（整数）。
    必须人工过：
    ① 两个字段都有**说明文案**（注册表 `desc`），不是一行没有解释的输入框；
    ② 关掉开关 → 保存 → 下一问校验失败时**不再出现**「修复 SQL」阶段，但**表名规则修复仍生效**；
    ③ 上限填 0 与关掉等价；填 2 时一轮修不好会再修一次（日志里能看到两次 `fix_sql`）；
    ④ 填非法值（负数 / 字母）⇒ 保存被拒且**内存与库都不动**，提示落在页内而不是 toast；
    ⑤ 重启后两个值仍保留（`platform_settings` 覆盖），且 `.env` 出厂默认仍是 开 / 1。

305. 🆕 **O-11 查询页「召回清单」那一行（2026-10-26）—— 界面零验证**：
    `schema` 阶段事件现在带 `tables` / `trimmed`，查询页过程面板 Step 1 会多出一行
    「召回 N 张表：a、b、c…，列 120→118」（降级时是「向量检索降级：按全量结构取 N 张表」）。
    必须人工过：
    ① 正常召回 ⇒ 行里表名与「表结构」面板里对得上的那几张一致，张数 = 提示词里实际表数；
    ② 把向量检索弄失败（例如停掉 embedding 服务）⇒ 行文案是**降级**那句，且仍列出表名
       （⛔ 不能空、不能只显示「召回 0」）；
    ③ 列数那半句在有列级权限时 `before > after`，无权限时两者相等（相等也要显示，别藏）；
    ④ 这一步出现在 Step 1 块内、不打断原有「思考」行的顺序，长表名不撑破面板；
    ⑤ 深色主题下这行与「思考」行同色阶、可读。

304. 🆕 **A3 口径的时间与分组（2026-10-25）—— 真实库/界面零验证**：
    `Metric` 多了两个声明字段 **`time_column`**（时间列）与 **`group_columns`**（可分组列白名单，
    只存列名）；指标优先由此才**能**表达「上个月…」「各辖区…」——
    时间来自 `utils/time_resolver.parse_range`（**纯规则、0 token、确定性**，
    解析不出就 `None` ⇒ 回落；同比/环比/上半年/Q1/下月/明年/上上个月都**拒绝猜**），
    分组只在「问句里有按/各/每…」**且**某声明列名**逐字**出现在问句里时才用。
    落列三条腿：模型 + 迁移 `f0e1d2c3b4a5`（幂等）+ `ensure_semantic_metric_dimension_columns`
    （create_all 模式的唯一加列路径）。**顺带修**：`routes_metrics._IDENT_RE` 原只认 ASCII
    ⇒ 中文列名放在 `dimensions` / `time_range` 上会被 400 拒掉（表达式不受影响，所以一直没暴露）。
    自动化：**60 passed**（metric_first + 时间解析 + 三腿）；变异 7/7 实测红后还原。
    必须人工过（`.py` 已改 ⇒ **请重启 :8000**；元库建议 `alembic upgrade head`，不跑也行）：
    ① 语义层「业务指标」编辑表单里出现**时间列**与**可分组列**两个输入框；填 `发生时间` /
       `辖区，事故形态` 保存后再打开，值还在（可分组列分别用中文逗号、英文逗号、空格分隔都能存成三项）；
    ② 问「上个月事故起数」⇒ SSE 的 `llm done` 里 `model` 是 **`metric`**（模型没参与），
       返回 SQL 形如 `... WHERE 发生时间 BETWEEN '2026-09-01' AND '2026-09-30'`；
    ③ 问「各辖区事故起数」⇒ SQL 有 `GROUP BY 辖区`（**中文列名不再 400**）；
    ④ 问「上个月各区事故起数」但 `区` 没写进可分组列 ⇒ **回落**，`metric_first_reason`
       说的是「可分组列」而不是「没命中」；
    ⑤ 问「上个月同比…」⇒ 回落，原因是「表达不了」；问「上半年…」⇒ 回落，原因是「解析不出确定区间」；
    ⑥ 未声明这两列的老指标：提示词里**不该多出**「时间列 / 可分组列」两行（逐字节不变）。

303. 🆕 **A2 后半：评估加「是否命中指标」维度（2026-10-25）—— 界面零验证**：
    `nl2sql_eval_items` 新增两列 **`metric_hit` / `metric_first`（都可空，三态）**：
    `NULL` = 旧批次/那一版 pipeline 没这个字段，⛔ 不是"没命中"；命中率**分母只算记录过的条目**。
    汇总新增 `metric_known / metric_hit / metric_hit_rate / metric_first / metric_first_rate`
    （命中率 = 命中/记录过；采用率 = 口径生成/命中 —— 两个数**分开**，合成一个就分不清
    「闸门太严」与「口径本身有问题」）。界面 `nl2sql-eval.html` 的批次汇总条多了两个数字，
    逐条明细右上角多了 `指标口径` / `命中指标` 小字。落列三条腿都补了：模型 + 迁移
    `b7c1d2e3f4a5`（幂等、表不在则跳过）+ `ensure_nl2sql_eval_tables` 的**已存在表补列**
    （`create_all` 不会给已有表加列 ⇒ 不补就是「评估一开跑就 Unknown column」）。
    自动化：**134 passed**（eval + 门户模板编译 + alembic 三条）；变异 E1/E2/E3 实测红后还原。
    必须人工过（先 ⌘⇧R；`.py` 已改 ⇒ **请重启 :8000**；本地元库建议顺手 `alembic upgrade head`，
    不跑也行——启动时的补列腿会把两列加上，但版本号会落后）：
    ① 跑一批含「事故起数是多少」（无时间、无维度）的用例 ⇒ 汇总条出现「指标命中 100%」、
       「命中即用口径 100%」，逐条明细该行右上角是**蓝灰色的「指标口径」**小字；
    ② 换一批全是「上个月…」「各区…」这类问句 ⇒ 命中率高但**采用率低**，⛔ 不能两个数一样；
    ③ 找一批**加列之前**跑过的旧批次 ⇒ 两个数字显示 **—**（⛔ 不是 0%）；
    ④ 深浅主题下两个新数字与既有五项同一行不换行/不重叠，窄屏（≤1100px）能换行不溢出；
    ⑤ 报告 JSON（`/api/v1/.../runs/{id}/report`）里 `summary` 确有这五个键、条目里有 `metric_hit`。

302. 🆕 **A2 指标优先：命中单指标 ⇒ SQL 由口径决定（2026-10-25）—— 真实库上零验证**：
    `semantic/metric_first.py::plan_metric_query` + `api/pipeline.py` Step 4.6 / Step 5。
    命中**单个**指标、且问题（1）无时间表达（2）无维度/排序意图 时，直接调
    `build_metric_sql`（= `/metrics/query` 那一份口径）生成 SQL，**不调用模型**；
    任何一条不成立都回落三路候选，原因写进返回值的 `metric_first_reason`。
    返回值新增四个键：`metric_hit`（命中的指标名）/`metric_first`/`metric_id`/`metric_name`。
    `llm` 阶段复用了既有的 `status="done"` + `mode="metric"`（⛔ 没加新 stage）。
    自动化：新用例 **15 passed**（含一条真跑 `run_pipeline` 的接线用例 + 一条回落对照组），
    受影响 6 份 **116 passed**；变异 A2-1/2/3 实测红后逐字节还原。
    ⚠️ **一次都没在真实库上跑过** ⇒ 必须人工过（`.py` 已改 ⇒ **请重启 :8000**）：
    ① 配一条有表达式的指标（如「事故起数」）⇒ 问「事故起数是多少」（⛔ 别带时间、别带"按…"）
       ⇒ TracePanel 的「生成 SQL」那步应显示**未调用模型**、`elapsed_ms` 很小、tokens=0；
    ② 同一句连问三次 ⇒ 三次 SQL **逐字一致**（这就是 A2 的否决判据）；
    ③ 换成「上个月事故起数」⇒ 必须**回落**（走模型生成），⛔ 不能静默按全时段算；
    ④ 换成「各区事故起数」⇒ 同样回落；
    ⑤ 问一个没登记口径的指标 ⇒ 行为与今天一致（`metric_hit=[]`、正常走模型）；
    ⑥ 指标表达式引用了不存在的列 ⇒ 回落且日志里能看到「口径不可直接执行：…」。

301. 🆕 **agent 新工具 `metric_query`（批 A1，2026-10-25）—— 真实库上零验证**：
    `src/octoever/agent/tools.py` 新增只读工具，内部走 **`POST /api/v1/metrics/query`**（复用既有执行器：
    表达式校验 / 列级权限 / RLS 注入 / 脱敏 / 成本防护全在一处），⛔ 没有新开执行路径；出参如实报
    截断(>50 行)、行级权限、脱敏列，并在未执行时明确写「⛔ 不要改用 `sql_query` 自己拼一遍」。
    已同步四份逐字名单（`MODULE_BUILTINS` / `test_agent_api` 逐字 + count 21 / `_BUILTIN` / `TOOL_TIMEOUT_SETTING`），
    用例 **230 passed**，变异 A14/A15 实测红后逐字节还原。**⚠️ 一次都没在真实库上跑过** ⇒ 必须人工过
    （`.py` 已改 ⇒ **请重启 :8000**）：
    ① 语义指标里配好一条有表达式的指标（如「事故起数」）⇒ 智能调度问「上个月事故起数是多少」
       ⇒ TracePanel 里出现 `metric_query`，⛔ **不是** `sql_query`；
    ② 同一句连问三次 ⇒ 三次结果数字一致（§4.1 否决判据：维度与过滤条件逐字一致）；
    ③ 问一个**没有登记口径**的指标 ⇒ 模型应先调 `metrics_dictionary` 确认，再决定用 `sql_query`，⛔ 不许凭空编表达式；
    ④ 故意写一个不存在的指标名 ⇒ 工具回 404 说明（「不存在 / 无可见性」两种含义合并），且模型**不会**自己改写成 SQL 硬查；
    ⑤ 结果超过 50 行 ⇒ 出参带截断提示，模型如实告知"只给了前 50 行"；
    ⑥ 有列级权限/RLS 的空间里跑一次 ⇒ 出参里能看到「已按行级权限过滤」/脱敏列提示，且数字与页面查的一致；
    ⑦ 内置工具清单页（「可用能力」）⇒ 共 **21** 个，`metric_query` 出现在 `metrics_dictionary` 之后。

300. 🆕 **监控大盘删掉「最慢的 10 次查询」明细表（2026-10-25）—— 界面零验证**：
    `src/octoever/static/dashboard.html` 第 1 页 `chart-grid` 的最后一整块（高度份额 `flex-grow:1.6`，
    是四行里最大的一行）+ 它的 6 条 `.perf-table*` CSS 规则已删；数据面**没动**（API 仍下发
    `perf.execution.slow`，见 `utils/query_perf.py`）。用例 `test_大盘页有耗时与拒绝量两块` 改成
    **先剥注释再判不存在**（两处注释都写着那块的名字，不剥 = 恒真）；变异 Q12 实测红后已逐字节还原。
    必须人工过（纯静态文件，**不用重启**；先 ⌘⇧R）：
    ① 监控大盘第 1 页 ⇒ 最下面**没有**明细表，最后一行是「SQL 执行耗时 / 查询成本防护」两块并排；
    ② 趋势图、方言分布、Top 10 表三块明显变高（原来被 1.6 份额那行压着）；
    ③ 行间那两条横向分隔条仍可上下拖动，拖完图表跟着 resize、⛔ 不出现空白条；
    ④ 窄屏 ≤768px 下四行竖排、无横向滚动条；
    ⑤ **底行改成按内容取高**（`flex:0 0 auto`，2026-10-25 用户"占现有的 1/3 就够"）⇒ 它高度约等于原来的 1/3、
       数字缩到 18px；两块里那两段小字（「进程内（重启清零）」「放行涨起来＝没在拦」）**必须完整可见、⛔ 不能被裁**；
    ⑥ 视口从 1440×900 拉到 1366×768 再看一眼底行 —— 高度不变、上方图表跟着缩，⛔ 底行不许长胖或吃掉图表的高度。

299. 🆕 **管理动作提示：角落 toast → 页内一行（2026-10-25）—— 界面零验证**：
    范围：`user.html` 的 **40 处 `toast(...)` 调用点一处没动**，只换实现 —— `toast()` 现在写内容区顶部
    页内 `.action-msg`（成功=蓝 `--primary` + 铃铛 SVG、失败=红 + 警告 SVG，3 秒自动消失），
    ⛔ 不再弹右下角浮层；空间管理 tab 的 `.msg-alert`（加 `.ok`）与 `.msg-ok`、以及 `spaces.html` 自己那份
    `.msg-ok` 一并从绿改成蓝（2026-10-25 用户拍板：**门户四个页面的"做完/成了"只准一种颜色**）；
    `board.html` 的 `.copy-btn.copied` / `.copy-input:hover` / 分享按钮「已复制」/ 模板「已保存」/ 「已发布」徽章
    也从绿改蓝（⚠️ `user.html` 的 `.btn-saved` **没改**：它盖在 `.btn-primary` 蓝底上，改蓝等于把"已保存"信号抹掉）。
    自动化只到：40/40 门户模板 `@vue/compiler-dom` 编译通过 + `test_portal_toast_css` / `test_portal_templates_compile` **73 passed**。
    ⚠️ `user.html` **不再引** `toast.css`（那条闸门已改成按名字钉住消费页 = index / spaces / board）。
    必须人工过（先 ⌘⇧R；纯静态文件，**不用重启**）：
    ① 空间管理 用户/空间/角色 任一 保存·删除·创建 ⇒ 内容区顶部一行**蓝字**，⛔ 右下角无浮层；
    ② 故意失败一次（重名创建 / 无权限操作）⇒ 同一位置**红字**，⛔ 不能是蓝；
    ③ 那行不遮 tab 栏、不把表单第一行挤下去（`.user-main--audit` 是 flex 列，已加 `height:auto` 豁免 —— 需眼见为实）；
    ④ 3 秒后自己消失；连点两个不同动作 ⇒ 只留最后一条且计时重来；
    ⑤ ~~`spaces.html`（老空间页）建空间成功~~ ⇒ **该页 2026-11-08 已删**；改成看老地址
       `/spaces` 打开后是否 307 落到 `/user?tab=spaces`（浏览器地址栏最终是 `/user?tab=spaces`）；
    ⑥ 系统设置 tab 保存配置 ⇒ 同样只有蓝字一行，⛔ 无 toast；
    ⑦ `board.html`：点分享 → 复制 ⇒ 按钮变蓝、输入框悬停蓝边、图表卡上「已复制」蓝字；模板弹窗保存 ⇒「● 已保存」蓝；
       设置里发布 ⇒「已发布」徽章蓝（底色浅蓝 `rgba(30,144,255,.10)`）；深色主题下这五处也得看着是蓝、不是灰。

298. 🆕 **「重建索引」页内提示 + 清内省缓存（2026-10-25）—— 界面零验证**：
    后端：`POST /api/v1/schema/index` 单库/多库两个分支取表前先 `connector.invalidate_schema_cache()`
    （原先 30 秒内点「重建索引」拿到的是**建表前**的表清单 ⇒ 索引里没有新表、接口照回 200、界面照提示「已重建」）。
    用例 `test_schema_index_invalidates_introspection_cache`（变异 MS1/MS2 各实测红一次）。
    前端：撤掉 `Q.toast('Schema 索引已重建')` 与 `Q.toast('已提交重建索引')`（`clickDot` 的 db/cache 两处），
    改到表结构面板表头下**页内一行**（`.schema-notice`：成功**蓝**、失败红，3 秒自动消失）；`loadSchema` 改判 `r.ok` 并返回布尔。
    必须人工过（先 ⌘⇧R；有 `.py` 改动 ⇒ **重启 :8000**）：
    ① 提一个写库任务 → 落库成功后**立刻**点表结构面板右上「重建索引」⇒ 面板下方**蓝字 + 铃铛 SVG**「索引已重建 · N 张表」（⛔ 没有 ✅ 字符），N 含刚建的那张；⛔ 不再弹右下角 toast；
    ② 同一动作在 30 秒内再来一次 ⇒ 依旧能看到新表（这条就是本次修的 bug）；
    ③ 选一个连不上的库 / 断网后点重建 ⇒ 红字写出原因（HTTP xxx / 网络错误），⛔ 不能显示「已重建」；
    ④ 点状态栏数据库圆点刷新表结构 ⇒ 同样只走页内提示，⛔ 无 toast；
    ⑤ 提示 3 秒后自己消失；窄屏 ≤1080px 这一行不把搜索框挤出可视区。

297. 🆕 **提取「落库目标表名」可改（2026-10-25）—— 界面零验证**：
    自动化只到 `npm run build` 通过（包 `index.fKD_49UM.js`），**浏览器里一次没点过**（先 ⌘⇧R）。
    背景：`target_table` 留空原先 ⇒ 当天**所有任务共用** `extract_result_YYYYMMDD`（同 `source_ref` 互相跳过、
    不同任务字段合并）；现在留空 ⇒ **每任务一张**：`extract_result_{YYYYMMDD}_{6 位本任务标记}`。
    ① 新建任务 → 第四步 ⇒「目标表名」下方提示写清「每任务一张、每天一张」，并说明**老任务没有标记、仍落共用表**；
    ② 任务详情 → 点「落库: 跳过」⇒ 浮层里出现「目标表名」输入框 + 两行说明；改个名字回车 ⇒
       PUT 成功、浮层不关、再打开值还在；
    ③ 改成非法名（含空格/中文/分号）⇒ 要么后端 400 且**输入框回滚**到旧值、要么原样接受（⛔ 不能静静吞掉又显示新值）；
    ④ 断网再改 ⇒ 弹错误且输入框回滚，⛔ 不能停在「显示新名、库里还是旧名」；
    ⑤ 老任务的「自动落库: xxx」文案与新输入框显示的是**同一个值**（⛔ 别一处显示旧表名、另一处显示新表名）；
    ⑥ 浮层里改表名后**别自动关掉**，也不要把浮层顶出屏幕（窄屏 ≤1080px 同样要能看见输入框）。

296. 🆕 **提取「原始解析内容入库」开关（2026-10-25）—— 界面零验证**：
    自动化只到 `npm run build` 通过（包 `index.xt_gJAOV.js`，已入库），**浏览器里一次没点过**。必须人工过（先 ⌘⇧R）：
    ① 新建任务 → 第四步 → 写入数据库选「是」⇒ 出现「原始解析内容入库」下拉，默认「存到 source_content 列」；
       选「否」时下方提示如实写「目标表该列为空」；
    ② 写入数据库选「否」⇒ 整个下拉**不出现**（⛔ 别给用户一个无意义的开关）；
    ③ 真跑一次**非 landing** 任务 ⇒ 目标表 `source_content` **非空**，字数与元库 `extraction_results` 一致；
    ④ 联动（landing）任务：第四步仍显示「保存采集原文：关」，提交后 `exec_settings.store_source_content === false`；
    ⑤ 任务详情工具条「原文: 入库/不入库」点一下 ⇒ 变「不入库」且 PUT 成功；再点回来；
       请求失败时要**回滚**文案并弹错误，⛔ 不能停在错的态上；
    ⑥ landing 任务详情**不显示**这个开关（正文在落地表里已有一份真值）；
    ⑦ 老任务（`store_source_content:false` 已写死）在详情切到「入库」后重跑：`overwrite` 的行补上原文，
       `skip` 的行**仍是空**（界面文案已说明，⛔ 别当成 bug）；
    ⑧ 深色主题下工具条多出的这一项不挤换行、不压掉「实时 · 速度 · ETA」那条。

295. 🆕 **提取「源数据库」下拉（读取源，2026-10-25）—— 界面零验证**：
    自动化只到「engine 14 条用例 / 变异 MR1~MR3 红 / `npm run build` 通过」这一层，**浏览器里一次没点过**。
    必须人工过（**先 ⌘⇧R 硬刷新**——SPA 不自动换包，旧标签页里永远看不到这个下拉）：
    ① 新建任务 → 第一步 → 数据源类型「数据库字段」⇒「源数据库」下拉在**表名上面**，
       内容是 `空间默认库（与改动前一致）` + 本空间各数据源（含「生成数据（自动创建）」那一行）；
    ② 选中「生成数据（自动创建）」⇒ 表名下拉变成**那个库**的表（与选默认库时明显不同），
       提示写「从「…」的库 octoever_generated_default 读取」；
    ③ 换库之后原来选好的表名/字段**被清空**（⛔ 不能留着上一库的表名）；
    ④ 「预览数据」拉的是所选库那张表的数据（拿两库里同名不同内容的表对照）；
    ⑤ 选中一个**实例级**数据源（`db_name` 为空，需先在数据源管理里造一个）⇒ 提示
       「该数据源是实例级（未指定库名），表清单会为空」；
    ⑥ 🔴 建任务后真跑一次：从「生成库」读、落「默认库」⇒ 结果表进默认库，
       而**源表**（生成库里那张）的 `extract_id` 被回写；默认库里若有**同名表**，它的 `extract_id` 必须**没被动**；
    ⑦ 用不存在的源库 id 发 `POST /api/v1/extraction/tasks` ⇒ 400 且 detail 点名那个 id；
       用 `__generated__` 当源 ⇒ 400 并说明「不能是哨兵」；
    ⑧ 深色主题下第一步多出来的这一行不与表名/字段那行挤变形。

294. 🆕 **落库目标数据库可选 + 落库失败提示分档（2026-10-25）—— 界面零验证**：
    自动化只到「接口 8 条用例 / 变异 ME1~ME3 红 / `npm run build` 通过」这一层，**一次都没在浏览器里点过**。
    必须人工过（**先确认 :8000 重启过**，否则新端点 404、下拉只剩「自动」两项）：
    ① 新建提取任务 → 「数据落库」卡最上面出现「落库数据库」：`自动（推荐）` /
       `生成数据专用库（首次使用时创建）` / 每个数据源一行（`名字 · 库名`）；
       **联动（landing）与非联动两支都要有**，且切到 landing 时提示变成「选另一个库 ⇒ 总表视图跳过」；
    ② 选一个具体库 → 保存任务 → 重新打开详情 ⇒ 详情面板左上那个下拉**显示的是同一个库**
       （不是「自动」）；⛔ 下拉里不应出现 host / 账号 / 密码字样；
    ③ 造一个不属于本空间的数据源 id（改前端请求或直接 curl）
       ⇒ `POST /api/v1/extraction/tasks` 与 `PUT .../tasks/{id}` 都返回 **400 且 detail 里点名那个 id**，
       ⛔ 不是 200 然后任务跑完一条没落库；
    ④ 把后端停掉再改详情里的下拉 ⇒ 下拉**弹回原值**并出错误提示（⛔ 不能留着"看起来改了"）；
    ⑤ 落库提示：造一批 `mode=all` 抽样结果（pending_review）→ 全选 → 点「落库(N)」
       ⇒ 面板写 **「N 条待人工确认（到「数据审校」通过后才落库）」**，
       ⛔ 不再是「未保存任何数据，可能已全部落库或不满足落库条件」；
       全选已落库的条目 ⇒ 写「N 条已落库」；含失败条目 ⇒ 写「N 条提取失败」；
    ⑥ 🔴 落库接口返回 `saved: 0` 时 ⇒ 那些结果**不能**被标成「已落库」（重选还能再试）；
    ⑦ 数据源很多（>10）时下拉是否被卡片裁掉（原生 `<select>` 弹层与本仓已知的裁剪问题同族）；
    ⑧ 深色主题下详情面板那个小号下拉与工具栏其它按钮同一行不换行、不压到「自动落库」标签。

293. 🆕 **血缘影响面（删除数据源 / 停用表前的决策点，2026-10-25）—— 界面零验证**：
    自动化只到「接口 5 条用例 / 变异 MI1~MI3 红 / 门户模板真编过」这一层，**一次都没在浏览器里点过**。
    必须人工过（**先确认 :8000 重启过**，否则新端点 404）：
    ① 数据源管理 → 点一次「删除」⇒ 按钮变红「确认删除」，**旁边出现琥珀色一行**
       先「正在查血缘影响…」再变成具体数字；4s 内再点一次 ⇒ 真的删掉；
       ⛔ 不会因为查影响面而变成「点一次就删」；
    ② 没有任何血缘的数据源 ⇒ 那行写「**没有已登记的血缘（≠ 无人使用）**」
       —— ⛔ 不能写成「无影响 / 安全」；
    ③ 有边的数据源 ⇒ 那行写「下游 N 条边 · 涉及 k 个作业（含失效 m）」，
       数字与 `GET /api/v1/admin/catalog/impact` 里同 id 的那一项一致（别看错成别的库）；
    ④ 造一次接口失败（例如把服务停掉）⇒ 那行写「影响面查询失败（不阻断删除）：…」，
       **删除按钮仍然能用**（⛔ 不能因为查不到就锁死）；
    ⑤ 资产详情 → 编辑登记 → 状态改「停用」⇒ 自动展开「下游 ▼」清单，编辑区出现琥珀提示；
       改回「在用」⇒ 提示消失（清单可以留着）；该表没有下游 ⇒ 显示「没有已登记的血缘（只在落库成功时记录）」；
    ⑥ 深色主题下那行琥珀字（`#d97706`）在卡片底上可读；窄屏下 `.arm-impact` 不把整行挤爆（长文本换行、不横向溢出）；
    ⑦ ⚠️ 慢查询的边界：若接口超过 4s，武装态会先超时撤防 ⇒ 再点一次会重新查（这是预期行为，确认不会「看起来没反应」）。

292. 🆕 **数据资产大屏（`/bigscreen?view=assets`，2026-10-25）—— 界面零验证**：
    同一个页面壳的**第二个视图**（不是新页面）。自动化只到「模板真编 + 内联脚本
    `node --check` + 接口 8 条 / 变异 8/8 红 + 接线自证（M20）」这一层。必须人工过：
    ① 页头「运行 / 资产治理」切换 ⇒ 标题变「数据资产大屏」、副标题变「资产与治理」、
       选中的那颗按钮常亮；⛔ 不会出现两套卡/面板同时显示；
    ② 直接打开 `/bigscreen?view=assets` ⇒ 直接落在资产视图（不用先点一下）；
       非法值（`?view=xxx`）⇒ 回落运行视图；
    ③ 6 张卡 + 6 个面板都在（资产增量 / 分级分布 / 治理缺项 / 标注覆盖 / 血缘 / 数据源健康），
       3 列 × 2 行；窄屏（≤1180px）单列 6 行、⛔ 无横向溢出；
    ④ **切视图后图表有尺寸**：运行 → 资产、资产 → 运行都要看图能画出来，
       ⛔ 不是 0×0 空白（`v-show` 藏的容器宽高为 0 的老坑）；
    ⑤ 资产视图**不显示**轮播开关与「每页秒数」；切回运行视图后轮播恢复正常翻页；
    ⑥ 空空间（台账 0 行）⇒ 每块显示各自的空态文案（⛔ 不是「取数失败」）；
       有分级 / 标注 / 血缘数据时脚注出现，**块为 error / disabled 时脚注不出现**；
    ⑦ 造一块失败（例如把 `data/{tenant}/column_acl.json` 写成坏 JSON）⇒
       「访问控制」卡显示 `—` + 原因，其余 5 张卡照常有数（⛔ 不连坐、⛔ 不显示 0）；
    ⑧ 深色主题下新增的「选中态」按钮可读；页头在窄屏（≤760px）不重叠、不溢出。

291. 🆕 **门户语音输入（数据问答 + RAG 同一个输入框，2026-10-25）—— 界面零验证**：
    三态按钮（执行中→发送→麦克风）、录音呼吸圈、失败那一行、WAV 管线全都没有在真浏览器里跑过；
    自动化只到"模板能编译 / 转发体逐字节 / 平台级端点不随 agent 模块 403"这一层。
    必须人工过（**先确认 :8000 重启过**、ASR 侧车开着）：
    ① 空输入 ⇒ 那颗圆钮是**话筒**（不是发送箭头；箭头与话筒不叠）；
    ② 点一下开始录 ⇒ 变红 + 呼吸圈；再点一下 ⇒ 停、出现「正在识别…」（钮变灰、呼吸停）；
    ③ 识别结果**追加**在已打的字后面（先打半句再补语音 ⇒ 不是覆盖），光标在末尾；
    ④ 有字时钮变回发送键，发出即清空、钮回到话筒；
    ⑤ 失败三档**各说各的话**：停掉侧车 ⇒ 「语音识别失败：语音服务没在运行（连不上 …）」
       （带地址）；对着麦克风不出声 ⇒ 「这段录音里没识别到内容」；用局域网 IP（http，非
       localhost）打开页面 ⇒ 「打不开麦克风 —— 只在 https 或 localhost 下允许录音」；
       那一行点一下能关掉，且不弹 toast；
    ⑥ 录满 60s 自动停（⛔ 不会一直录）；
    ⑦ RAG 问答模式下同样可用（同一个输入框，不需要切模式）；
    ⑧ 只开通**数据问答**（agent 模块关）的空间 —— 麦克风**照样能用**（走
       `/api/v1/asr`，⛔ 不是 `/agent/asr`）；这是本批的否决点，必须真点一次；
    ⑨ 深色主题下红钮与失败文字都看得清。

290. 🆕 **RAG 问答的悬停问句条（2026-10-25）—— 界面零验证**：
    与 289 是同一份组件（`pinned-question`），但这一档的回答更长、还会流式追加。
    必须人工过：
    ① 问一个检索到多段材料的 RAG 问题 ⇒ 回答长到把问句顶出上沿后，条出现且文字是
       **这一问**；② 回答仍在流式追加时条不闪、不跳到别的问句；③ 展开/收起某条片段
       （内容高度变化）后条的状态仍与视野一致；④ 点条 ⇒ 平滑滚回那一问、条随即消失。

289. 🆕 **数据问答的悬停问句条（2026-10-25）—— 界面零验证**：
    新增 `pinned-question`（挂 `#main`，判据同调度屏 ChatView.syncPinnedQ）。
    结构上只有模板编译闸门，**滚动手感与判据一条都没在真浏览器里跑过**。
    必须人工过：
    ① 长表格/长分析把问句顶出上沿 ⇒ 条出现在消息区上沿，文字=**当前读的这段所属的问句**；
    ①b 形态是**悬浮玻璃胶囊**（内缩居中、两端全圆、玻璃底 + 阴影、左侧蓝色「问」圆章）；
       **换一条很长的问句** ⇒ 胶囊撑到 `max-width` 就停、单行省略 —— 若只显示半行，
       说明宽度定成了 `left:50%+translateX`（abspos 的 shrink-to-fit 只有半个容器可用）；
    ② 继续往上滚过上一问 ⇒ 条上换成上一问；③ **下一问在底部露头 ⇒ 条消失**
       （判据第二半句；只按"最靠上可见"会提前换成没读过的问句）；
    ④ 条压住的是消息不是输入区，且不遮住「回到底部」按钮；
    ⑤ 点条 ⇒ 平滑回到那一问、条自动收起（不手动清）；⑥ 切会话 / 载入历史 / 清屏
       ⇒ 条**不残留**上一段对话的问句；⑦ 收起或展开左右侧栏（`#chat` 变宽 ⇒ 气泡换行高度变）
       ⇒ 条跟着重算，不需要先滚一下；⑧ 深色主题下文字与下边框都看得清；⑨ 窄屏（≤768px）
       下不出现两行。

288. 🆕 **Word 版式预览（深色主题可读性 / 长文档滚动与打印，2026-10-25）—— 界面零验证**：
    `.pv-docx-host .docx-wrapper` / `section.pv-docx-page` 被压成 `transparent`（复用
    `--c-surface` / `--c-text-primary`），docx-preview 自带的**浅色文档底色已撤掉**。
    必须人工过：
    ① 浅色主题：正文、表格线、页间分隔**都看得清**；
    ② 深色主题：同样看得清（文档里的深色字若落在深色底上 ⇒ 整篇看不见，正是本仓在
       TracePanel 砖块上栽过的同形问题）；
    ③ 20+ 页文档：右栏内滚动流畅、页面本身不跟着滚；滚到底部不出现"最后一页被裁掉"；
    ④ 一份带图片的 docx ⇒ 图片显示（`useBase64URL: true` 走 `data:`），**切到另一份文件
       再切回来**不白屏、console 无 blob 泄漏类报错；
    ⑤ 打印/另存 PDF 时页面不被 `.docx-wrapper` 的旧灰底污染（若发现，说明覆盖没生效）。

287. 🆕 **Word 版式预览（坏样本两档文案 + `.doc` 不并档，2026-10-25）—— 界面零验证**：
    两档失败在界面上是**两句不同的话**，且 `.doc`（97-2003）必须**留在文字那档**。
    必须人工过：
    ① **改错后缀**：把一个 `.txt` 改名成 `.docx` ⇒ 「文件的内容不是一个 Word 文档
       （.docx 是 zip 包；后缀对、内容不对）。文件本身仍可下载。」（⛔ 不是"解析失败"）；
    ② **真损坏**：把一份 docx 截掉一半 ⇒ 「这份 Word 在页面里解析不了（…）」，
       括号里带解析器的原话（截到 120 字）；两档的「下载」都还能点；
    ③ **`.doc`**：传一份老 Word（或把 docx 改名成 `.doc`）⇒ 走文本预览那档
       （有字就显示字），**不出现**"排不出来"（这条正是 F41 那个变异守的）；
    ④ 排版途中切到别的文件再切回来 ⇒ 不出现"上一份的内容画在这一份框里"
       （`alive` 闸 + 卸载清容器），console 无 `Cannot read properties of null`。

286. 🆕 **Word 版式预览（真实 `.docx` 的版式对齐，2026-10-25）—— 界面零验证**：
    这一档的价值就是"和 Word 里长一样"，而结构断言**一条都执行不了**
    （没有 jsdom ⇒ 无执行级烟测，见设计稿 §10）。
    必须人工过：
    ① 一份正式文档（标题层级 / 缩进 / 居中 / 加粗 / 项目符号）⇒ 打开 Word 与右栏预览
       **并排比**：字号、段落间距、对齐对得上；
    ② 含**表格**的 docx ⇒ 表格线、列宽比例、单元格内换行对得上；
    ③ 含**图片**的 docx ⇒ 图片位置与大小对得上（⛔ 不是挤成一列）；
    ④ **分页是近似的**（设计稿如实写了）⇒ 记录"页数/断点与 Word 差多少"，
       界面文案已写明"要一模一样请下载"——确认用户读到的是这句，而不是以为它是原样；
    ⑤ 页眉/页脚/脚注**刻意不渲**（`renderHeaders/Footers/Footnotes: false`）⇒
       确认少掉它们之后正文仍然可读，不会被误当成"内容丢了"。

285. 🆕 **Excel 网格预览（深浅主题下的贴顶表头，2026-10-25）—— 界面零验证**：
    `.pv-sheet thead th` / `.pv-sheet .rn` 都是 `position:sticky` + `--c-surface-alt` 底。
    必须人工过（本仓在 TracePanel 那四枚砖上栽过一次：**砖的底与卡的底同色 ⇒ 静默消失**）：
    ① 浅色主题：纵向滚到第 100 行 ⇒ 列标那一行**仍然可见**、与下面单元格**底不同色**；
       横向滚到 AN 列 ⇒ 左侧行号列仍可见、四角（表头 × 行号）**没有透出下面的字**；
    ② 深色主题：同上两条（`<th>` 的底若写成浅色 hex，深色下会变成一条亮带）；
    ③ 只有 3 行的小表 ⇒ 不出现贴顶表头与内容重叠的错位；
    ④ 表格容器内滚动时**页面本身不跟着滚**（`.pv-sheet-wrap` 是 `overflow:auto`）。

284. 🆕 **Excel 网格预览（大工作簿的主线程体感，2026-10-25）—— 界面零验证**：
    解析在**主线程**（v1 刻意不上 worker，`worker-src` 也不在 CSP 里）。
    必须人工过：
    ① 一份 **3~5 MB** 的 xlsx 点预览 ⇒ 界面**当场给出「正在检查内容…」**（⛔ 不是白屏/无反应），
       记录从点击到出网格的实际秒数；
    ② 卡顿期间整页是否可操作（切换文件、滚动左栏、切线程）—— 决定要不要二期上 worker；
    ③ 一份 **>10 MB** 的 xlsx ⇒ **不解析**、直接出「这份表格太大…」横幅，
       界面**不卡**（字节闸在解析之前）；
    ④ 200 行 × 40 列满格表 ⇒ 滚动流畅、`title` 悬浮显示完整长格文本。

283. 🆕 **Excel 网格预览（单元格里的 HTML 是文字，2026-10-25）—— 界面零验证**：
    安全红线（烟测 ⑤ 已用真字节验过转义，但**浏览器里**没验过）。
    必须人工过：
    ① 造一份 xlsx，某格填 `<img src=x onerror=alert(1)>` ⇒ 预览里**原样显示成文字**，
       **不弹窗**、console 无 CSP 报错；
    ② 同一格内容含 `<b>粗体</b>` / `<script>` ⇒ 同样只是文字；
    ③ 另一格填 `&lt;`、`'`、`"` ⇒ 显示原字符（⛔ 不出现 `&amp;lt;` 这类二次转义）；
    ④ 文件名本身含 `<` `>` ⇒ 左栏与右栏标题都**不变成元素**（回归既有断言 Ⓕ9）。

282. 🆕 **Excel 网格预览（三份坏样本的文案，2026-10-25）—— 界面零验证**：
    三种失败在界面上是**三句不同的话**（一档 `sheetbig` + 两档 `sheetbad`），
    必须人工过：
    ① **改错后缀**：把一个 `.txt`（或 CSV）改名成 `.xlsx` ⇒ 「文件的内容不是一个 Excel
       工作簿（后缀对、内容不对）。文件本身仍可下载。」（⛔ 不是"解析失败"，也⛔ 不被
       画成一张表 —— 这是魔数闸在起作用）；
    ② **真损坏**：把一份 xlsx 截掉一半 ⇒ 「文件的结构读不出来…」；
    ③ **超过 10MB**：拷一份大表 ⇒ 「这份表格太大，没有在页面里解析」+ 具体 MB 数；
    ④ 三档里「下载」都还能点、下下来的字节与原件一致；
    ⑤ ⚠️ **加密工作簿这一档无法用 SheetJS 造夹具**（0.20.3 的 `write({password})` 实测
       没有真加密）⇒ 若手边正好有 Excel/WPS 设了打开密码的文件，顺带看它落到
       「文件有打开密码…」；拿不到就**如实记"未验"**，⛔ 别写成已验。

281. 🆕 **Excel 网格预览（基本盘，2026-10-25）—— 界面零验证**：
    用户原话：「预览只能看到文字，没有格式，位置等信息」。结构 96 条 / 烟测 15 条全绿，
    但**浏览器里一次都没打开过**真文件。必须人工过：
    ① 真实 `.xlsx`（含日期列、数字列、长文本）⇒ 出网格，**列标 A B C… 与行号 1 2 3…** 对得上
       Excel 里的位置（⛔ 不是从 A1 起重新编号）；
    ② 日期格显示成 `2026-10-25` 这类**格式文本**，⛔ 不是 `46320`；
    ③ 多工作表 ⇒ 上方有页签，点第二张能切过去；切成另一份**只有 1 张表**的文件 ⇒
       回到第 1 张（⛔ 不能空白）；
    ④ 从**非 A1 起**的工作表（比如数据在 B3:C4）⇒ 列标从 B 起、行号从 3 起；
    ⑤ 空工作表 ⇒ 「这张表是空的。」（⛔ 不是"解析不了"，也⛔ 不是 `none` 那一档）；
    ⑥ `.xls`（97-2003）⇒ 也能出网格（服务端 openpyxl 只认 xlsx，这一档是前端的顺带修复）；
    ⑦ 未选中文件时的提示里写着「Excel 表格按单元格排出来（带列标与行号，多张表可切换）」；
    ⑧ 切到别的文件再切回来 ⇒ 预览重新解析（⛔ 不残留上一份的网格）。

280. 🆕 **全局大屏（轮播时长可配，2026-10-25）—— 界面零验证**：
    纯前端：默认 **15s**，页头多一个「每页 [N 秒]」选择器（5 / 10 / 15 / 20 / 30 / 60），
    选择存本机 `localStorage`。pytest 只做了**接线自证**（`v-model` 绑对名字、档位表已 return、
    默认常量=10，配 M19），**选择和计时的真实行为一次都没验过**。必须人工过：
    ① 打开页面 ⇒ 轮播**默认已勾选**、页头直接显示「每页 [15 秒]」（这是新默认，见 #278 ①）；
       取消勾选 ⇒ 选择器**消失**、页头不再被它占宽；
    ② 直接观察：`业务` 页停 **15s** 翻到 `治理与运行`，再 15s 翻回（秒数可用手机掐表）；
    ③ 翻到「每页」改成 `5 秒` ⇒ **当前这一页立刻按 5s 重新计时**（⛔ 不是等旧时长走完），
       往后每页都 5s；改成 `60 秒` 同理；
    ④ 改完**刷新页面** ⇒ 轮播回到**默认勾选**（开关本身不持久化），档位**还记得刚才选的 60 秒**
       （存的是 localStorage，⛔ 刷新后回到 15 秒就是没存住）；
    ⑤ 换一个浏览器 / 无痕窗口 ⇒ 回到默认 15 秒（不跨浏览器同步，属预期）；
    ⑥ 隐私模式下 `localStorage` 抛错 ⇒ 页面**照常能开**、档位改动**本次有效**（⛔ 不能整页白屏）；
    ⑦ 选择器在深色页头里是**深底浅字**（原生 select 默认浅底 ⇒ 看不清就是没收色）；
       页头的下拉弹层**不被裁**（大屏 `body` 是 `overflow:hidden`）；
    ⑧ 档位改成 5 秒 + 开着轮播 ⇒ 切到别的标签页 20s 再回来，⛔ 不能因为后台空转连翻好几页；
    ⑨ console 无报错；窄屏（≤1180px）页头加了这个选择器后**不横向溢出**。

279. 🆕 **全局大屏（批 7：按角色裁剪 `denied`，2026-10-25）—— 界面零验证**：
    后端 pytest 只证明「非 admin 拿到 200 + 三块 `denied` + 无 `data` + 不取数 / 缓存键带角色」；
    **普通角色那一屏一次都没打开过**。必须人工过：
    ① admin / super_admin ⇒ 与 #278 完全一致，12 块全 `ok`，⛔ 不能因为这次改动少块或变灰；
    ② 用 viewer / editor / analyst 登录 ⇒ 左栏与大盘右上**两个入口都在**（⛔ 别再按角色藏）；
       打开 `/bigscreen` ⇒ **HTTP 200 出页面**，⛔ 不是 403 / 空白页；
    ③ 该角色屏上「成本」「操作审计」「通知」三块分别显示
       「仅管理员可查看：成本 / 操作审计 / 通知」，⛔ **不是 ¥0.00 / 0 条**；
       其余九块正常出数（问答 / 采集 / 提取 / 智能体 / 质量 / 语义 / 资产 / 治理 / 数据源）；
    ④ 同一浏览器**先普通用户后管理员**（15s 内）⇒ 管理员仍看到完整三块
       （缓存按角色分开，⛔ 不能让管理员继承 denied）；
    ⑤ 匿名访问 `/bigscreen` ⇒ 页面壳能出来（同 #273 ①），但数据请求 401 ⇒
       页面显示「加载中…」或取数失败，⛔ 不是一片假 0；
    ⑥ console 无报错；窄屏 / 轮播 / 深浅主题同 #277 / #278。

278. 🆕 **全局大屏（批 6：投屏轮播，2026-10-25）—— 界面零验证**：
    纯前端改动（后端零改动），**轮播一次都没在浏览器里跑过**。必须人工过：
    ① 🆕 **打开页面时轮播已默认勾选**（2026-10-25 用户拍板，此前默认关）⇒ 只显示
       「业务」页 5 块（3 块并排 + 2 块横跨），页头显示「轮播 · 业务 15s」与「每页」选择器；
       ⛔ 别把「只显示 5 块」当成漏渲染 —— 取消勾选才回到 10 块；
    ② 取消「轮播」⇒ 回到 #277 的 10 块 4 列 × 3 行、第三行两块横跨（⛔ 不能少块 / 压扁）；
       再勾回来 ⇒ 仍是 5 块一页；**15s 后**自动翻到「治理与运行」，再 15s 翻回；
       ⚠️ 2026-10-25 后续：默认时长 **15s**，页头另有「每页 N 秒」选择器（见 #280）；
    ③ 翻页后那半页的图**必须正常出图**（⛔ 不能是空白画布 / 0 宽）——
       隐藏页的 ECharts 容器宽高为 0，换页后要 `resize`；
    ④ 切到别的浏览器标签页 30s 再回来 ⇒ 轮播**暂停过**（⛔ 不能在后台空转跳页）；
    ⑤ 关掉「自动刷新」但保持「轮播」⇒ 翻页仍然工作（两个开关相互独立）；
    ⑥ 开着轮播时点「刷新」/自动刷新到点 ⇒ 两页的数字都更新；
    ⑦ 取消「轮播」⇒ 立即回到 10 块全显，且被藏过的那页图表尺寸正常（无残影、无压扁）；
    ⑧ ≤1180px 且开着轮播 ⇒ 单列 5 行（⛔ 不是 10 行空轨道），无横向溢出；
    ⑨ console 无报错；深浅主题下仍是深色（同 #273 ⑧）。

277. 🆕 **全局大屏（批 5：提取 / 智能体面板，2026-10-25）—— 界面零验证**：
    后端 pytest 只证明「智能体块原样转发未完成原因、且只聚本租户」；**10 个面板的
    三行排布、两张新图和两行脚注一次都没在浏览器里看过**。必须人工过：
    ① 1920×1080 下 **4 列 × 3 行**：第一行 问答量 / 正确率 / 采集执行 / 提取任务，
       第二行 成本 / 语义命中 / 资产治理 / 智能体未完成原因，第三行 今日操作 与
       最近通知**各占两列**（宽面板）；无整页滚动条，三行图表都能看清坐标轴；
    ② ≤1180px ⇒ 退单列 **10 行**且能滚，⛔ 不能出现「宽面板 span 2 在单列网格里
       造出第二列」造成的横向溢出（`.panel.wide` 必须被还原成 `auto`）；
    ③ 提取面板：成功 / 失败 / 运行中 / 其他 四根柱**相加等于提取总任务数**；
       柱顶数字可见；脚注 =「今日新增 / 定时任务 / 今日处理」三个数，与提取页统计一致；
       总任务为 0 ⇒ 图内「还没有提取任务」**且脚注不出现**；
       关掉提取模块 ⇒ 面板「模块未开通」（⛔ 不是四根 0 柱）；
    ④ 智能体面板：横条名称是服务端给的**原因原文**（过长时截断、悬停 tooltip 显示全文）；
       条数从多到少；脚注「未完成 N 轮（x%）· 工具调用 M · 失败率 y%」与卡片数字一致；
       近 24h 有轮次但全部完成 ⇒ 「近 24h 没有未完成的轮次」；一条轮次都没有 ⇒
       「近 24h 没有智能体轮次」（两句文案不同）；关掉智能调度模块 ⇒ 「模块未开通」；
    ⑤ console 无报错；刷新 / 自动刷新后两张新图跟着变；深浅主题下仍是深色（同 #273 ⑧）。

276. 🆕 **全局大屏（批 4：语义 Top / 资产治理面板，2026-10-25）—— 界面零验证**：
    后端 pytest 只证明「`top` 名字与计数 / 治理缺项按租户 / 缺项用 `total - 已填`」；
    **8 个面板的实际排布与两张新图一次都没在浏览器里看过**。必须人工过：
    ① 面板 **4 列 × 2 行**：第一行 问答量 / 正确率 / 采集执行 / 成本，第二行
       语义命中 / 资产治理 / 今日操作 / 最近通知；1920×1080 下 4 列图表可读、
       y 轴名称不被截断、没有整页滚动条；≤1180px 退单列 8 行且能滚；
    ② 语义命中面板：Top 8 按**累计**次数排序；名称来自指标 / 术语（⛔ 不是 id）；
       无命中 ⇒ 「还没有命中记录」；面板数值之和 **≤** 语义层卡的「累计命中」
       （只显示 Top 8，⛔ 别把两者当成必须相等）；
    ③ 制造一次命中（问一个含指标名的问题）后刷新 ⇒ 该指标出现在面板里、次数 +1；
       关掉问答模块 ⇒ 语义卡与语义面板**一起**「模块未开通」；
    ④ 资产治理面板 4 条：缺责任人 / 缺描述 / 已下线 / 已失联；
       「缺责任人」与资产卡上「责任人 x%」**对得上**（`缺 = 总数 × (1 - 比例)`，允许进位差 1）；
       给一张表填负责人 / 描述后刷新 ⇒ 对应条数减 1；把一张表标下线下次内省后 ⇒ 「已失联」+1；
    ⑤ 台账为空 / 四项全 0 ⇒ 面板显示「台账无缺项」或四条零值，⛔ 不是空白图、⛔ 不是「取数失败」；
    ⑥ console 无报错；深浅主题下仍是深色（与 #273 ⑧ 同一条）。

275. 🆕 **全局大屏（批 3：语义层卡 + 两行卡布局，2026-10-25）—— 界面零验证**：
    后端 pytest 只证明「十一块集合 / 语义块跟随问答模块 / 懒加载后规模与累计命中正确」；
    **两行卡的实际排布与语义卡的文案一次都没在浏览器里看过**。必须人工过：
    ① 1920×1080 下卡片是 **6 列 + 5 列**两行：第一行 问答 / 正确率 / 采集 / 提取 / 智能体 / 成本，
       第二行 语义层 / 资产 / 数据源 / 操作 / 通知；两行**都撑满宽度**，
       ⛔ 第二行末尾不许留一个空槽（那会被读成「少了一张卡」）；
    ② ≤1180px ⇒ **两行都**退 3 列；≤760px ⇒ 两行都退 2 列；
       ⛔ 不许出现「第一行 6 张挤成一排、第二行变 2 列」这种只改一半的断点；
    ③ 语义层卡：数字 = 语义层弹层里的**指标总数**（含草稿）；hint 是
       「已发布 X · 术语 Y · **累计**命中 Z 次」——⛔ 不许写成「今日 / 近 7 天」（统计文件无时间戳）；
    ④ 某次问答命中过指标/术语后刷新大屏 ⇒ 累计命中次数**变大**；命中统计文件不存在 ⇒ 显示 `0`
       （这是 ok 的 0，⛔ 不是 `—`）；
    ⑤ 语义层卡**没有深链箭头**（入口是弹层），与资产 / 数据源一致；带箭头的仍是 8 张；
    ⑥ 关掉问答模块 ⇒ 「问答」「问答正确率」「语义层」**三块一起**显示「模块未开通」，
       其余八块照常；恢复模块后三块一起回来；
    ⑦ 窄屏/矮屏下两行卡与六个面板不重叠、不溢出；console 无报错。

274. 🆕 **全局大屏（批 2：资产 / 审核 / 质量 / 数据源，2026-10-25）—— 界面零验证**：
    后端 pytest 只证明「十块集合 / 质量块降级 / 资产与审计按租户聚合 / 深链字段原样透传」；
    **这一屏第二行的五张卡与两个新面板一次都没在浏览器里打开过**。必须人工过：
    ① 十张卡是 **5 列 × 2 行**：第一行 问答 / 采集 / 提取 / 智能体 / 成本，第二行
       问答正确率 / 资产总数 / 数据源 / 今日操作 / 今日通知；1920×1080 下**不换行**、
       hint 不被截成只剩省略号；≤1180px 退 3 列、≤760px 退 2 列时不重叠；
    ② 深链箭头：8 张卡右上出现 `→`，分别落 `/dashboard`（问答 / 正确率）、`/crawl`、
       `/extraction`、`/agent`、`/user?tab=cost`、`/user?tab=audit`、`/user?tab=channels`；
       **资产总数 / 数据源两张卡没有箭头**（入口是台账弹层，刻意不给深链）；
       点进去落到对应 tab（⛔ 不是落默认页）；
    ③ 问答正确率卡与面板：有已跑批次 ⇒ 卡显示 `xx.x%`、折线 y 轴 0~100%；
       **某批次无可判定条目**（`accuracy=null`）⇒ 折线**断开**，⛔ 不掉到 0%；
       未建评估集 ⇒ 卡为 `—`、面板显示「问答质量不可用：<原因>」；
       关掉问答模块 ⇒ 正确率块与问答块**一起**显示「模块未开通」；
    ④ 今日操作面板：横向条形按板块、最多 7 条、无记录时空态「今日暂无操作记录」；
       卡片「今日操作」的数字与 用户中心 → 操作审计 筛「今天」的条数**一致**；
    ⑤ 资产总数卡：与数据地图台账总行数一致；`责任人 x%` 与台账已填责任人比例一致；
       表 / 视图 / 生成 的分类拼在 hint 里；**台账为空** ⇒ 显示 `0`（这是 ok 的 0，
       与「模块未开通」的 `—` 必须能一眼区分）；
    ⑥ 数据源卡：正常 + 异常 + 未探 **三数之和 = 总数**；新加一个没探过的数据源 ⇒ 落「未探」
       而**不是**「正常」；点一次心跳后数字按结果移动（`last_checked_at` 不显示在卡上，只看三数）；
    ⑦ 以上任一「没有数」都不许画成 0；console 无报错；
       深浅主题下页面**仍是深色**（与 #273 ⑧ 同一条）。

273. 🆕 **全局大屏（全模块，批 1，2026-10-25）—— 界面零验证**：
    ⚠️ 批 2 已把卡片扩到 10 张、面板扩到 6 个 ⇒ 下面 ②③④ 里的「六」与「四」以 **#274** 为准。
    后端 pytest 只证明「块级状态 / 权限 / 租户隔离 / 缓存 / 页面壳可达」的契约；
    **这一页一次都没在浏览器里打开过**。必须人工过：
    ① 入口：admin / super_admin 登录 ⇒ 左栏出现**屏幕图标**（monitor，title「全局大屏」；
       ⚠️ 2026-10-25 已从 chart 换掉，别与「监控大盘」的图表图标混淆）、
       监控大盘右上出现「全局大屏 →」；~~普通角色两处都看不到~~ ⚠️ **已被批 7 推翻**：
       普通角色两处入口**都在**，数据面只把成本 / 审计 / 通知三块标成「无权查看」（见 #279）；
       直接访问 `/bigscreen`（含匿名）⇒ 出页面，⛔ 不是 401 白屏；
    ② 六张卡与各模块自己的页面对得上（问答 / 采集 / 提取 / 智能体 / 成本 / 通知）：
       **同一个数**（大屏与模块页口径已共用，出现不一致就是接线错了，⛔ 别当成"刷新延迟"）；
    ③ 🔴 块级降级：关掉某个模块（空间管理里关）⇒ 那张卡显示「模块未开通：xxx」而**不是 0**；
       制造一块取数失败（例如临时让告警库不可读）⇒ 显示「取数失败：<原因>」，其余五块照常；
       ⛔ 任何「没有数」都不许画成 0；
    ④ 四个面板：问答 7 日折线、采集 7 日柱、成本按模块横条（金额/排序/单位「元」）、
       最近通知（规则名/渠道/状态点/时间）；空数据时显示各自的空态而不是空白图；
    ⑤ 刷新：30s 倒计时真的在走；切到别的标签页再回来**不补跑**；
       点「刷新」⇒ 请求带 `fresh=true`；15s 内连点两次数值相同 = **正常**（是缓存，不是死按钮）；
    ⑥ 全屏按钮进出正常；1920×1080 / 投屏分辨率下**无整页滚动条**、字号可读；
       ≤1180px 窄屏退回单列且能滚；
    ⑦ 浏览器 console 无报错（重点看 ECharts 在隐藏/零尺寸容器上 init 的警告）；
    ⑧ 深浅主题：页面固定深色，切到浅色主题后**仍是深色**（投屏场景，⛔ 不跟随主题）。

272. 🆕 **入口链接级渲染覆盖（O-5，2026-10-25）—— 界面与真实站点零验证**：
    后端 pytest 只证明「逐 URL 解析 / 同 host 继承 / 窗口串行」的契约；
    **这屏和真渲染效果一次都没在浏览器里看过**。必须人工过：
    ① **两个编辑面都要看**（2026-10-25 补：台账 Step2 原先漏接）：
       a. 站点档案 → 编辑站点 → 第 2 步「入口链接」逐行；
       b. 采集源详情抽屉 → 入口链接「编辑」/ 顶部新增卡；
       两处都多出「渲染方式」下拉，**4 档**：「继承站点默认」「关闭渲染（静态抓取）」
       「全部页面（列表 + 详情）」「仅列表页」；存量链接默认停在「继承站点默认」；
       下拉**不挤爆**同一行的「关联模板 / 备注 / 栏目类型」；
       **在 a 里改、回 b 里看必须同值**（同一行数据，⛔ 不是两份配置）；
    ② 选「**关闭渲染**」保存 → 重开该行 ⇒ **仍是「关闭渲染」**（⛔ 不能回落成「继承站点默认」——
       这是 `render:''` 显式关闭的判据）；在站点档开着渲染的站点上试抓该链接 ⇒
       预览面板显示「**静态**」、结果与不渲染时一致；
    ③ 选「全部页面」/「仅列表页」保存 → 重开保持原档；入口链接列表该行出现
       「**渲染覆盖**」徽标，悬停 `title` 说明「覆盖站点访问风控」，三种文案分别是
       「关闭渲染」「渲染·仅列表页」「渲染·全部页面」；
    ④ 同一条链接**同时**有解析覆盖 + 渲染覆盖 ⇒ **两个徽标都出现**且颜色可区分
       （解析=琥珀、渲染=主色系），⛔ 不互相遮挡、不撑破行；
    ⑤ 试抓预览面板统计条：纯静态 ⇒ 「静态」；有页面走渲染 ⇒ 「已渲染」；
       渲染失败降级 ⇒ 「渲染已降级」（琥珀）；**三态互斥**，且进行中不误显示为「静态」；
    ⑥ 站点档渲染关 + 单链接开 ⇒ 试抓只能拿到该链接的渲染结果，同站其余链接仍静态
       （真站点验证：同域名下 JSON 栏目 + HTML 栏目，渲染只落在需要的那条）；
    ⑦ 深浅主题下徽标 / 下拉 / 面板统计可读；窄屏（≤1080px）下字段区换行不重叠；
       无 `fetch_override` 的存量链接保存其它字段后 ⇒ 数据里**不新增**该键（零变化回归）。

271. 🆕 **平台配置：4 个「另有入口」字段的指路链接（2026-10-25）—— 界面零验证**：
    注册表新增 `_EDIT_AT` / `EDIT_AT_TARGETS`，接口多下发 `edit_at`（`{label, href}`），
    本页仍 `writable=False`；`app.js` 新增深链 `/?open=model-config`。
    结构编译 + 82 条相关用例已过，观感与**跨页落点**未验。必须人工过：
    ① 平台配置逐板块扫一遍 ⇒ **只有 4 行**有蓝色小链接：
       `sql_gen_model` / `light_model` 显示「去「系统设置 › 模型选择」修改 ↗」，
       `crawl_extraction_link` / `crawl_auto_approve` 显示「去「采集驾驶舱 › 审批管理」修改 ↗」；
       其余 222 行**一条都没有**；这 4 行仍**没有输入框**（链接 ⛔ 不等于可写）；
    ② 点「系统设置 › 模型选择」那条 ⇒ 本页跳走，门户打开系统设置弹窗并**停在 LLM tab**，
       页面能滚到「模型选择」卡片；在那里改主模型/轻量模型保存后，回平台配置刷新 ⇒
       当前值是刚改的那个（同一条链路的两个入口）；
    ③ 点「采集驾驶舱 › 审批管理」那条 ⇒ 直接落在 `/crawl` 的**审批管理**屏
       （⛔ 不是驾驶舱首页），「闭环联动」「审批流」两个开关可见；切换后回平台配置刷新 ⇒
       来源列变「平台库」（这两个开关写的就是同一份覆盖）；
    ④ 悬停这 4 条链接 ⇒ `title` 说明「本页只读；在哪改的是同一个值」；
    ⑤ 深浅主题下链接主色可读、与旁边灰色 `desc` 有层次但不刺眼；窄屏 ≤1080px 不撑破列宽；
    ⑥ 浏览器直接访问 `/?open=model-config`（未登录 / 非超管）⇒ ⛔ 不白屏；
       非超管看不到「模型选择」时落回他默认能看的那屏，不报错。

270. 🆕 **平台配置：每个字段的人话说明 + 生效解释分层（2026-10-25）—— 界面零验证**：
    注册表新增 `desc`（226 个字段逐个手写，闸门测试保证非空），前端把「字段说明」跟在键名下，
    把 `reason`（这一档怎么生效）移到「生效」列徽章下面；徽章加 `title` 悬停解释；
    搜索词也匹配说明文字。结构编译 + 80 条相关用例已过，观感未验。必须人工过：
    ① 任意板块逐行看：**每一行**键名下都有一句灰色说明（含 `hot` 行 —— 它们没有 `reason`，
       以前只有光秃秃的键名）；说明不被截断、与下一行不粘连；
    ② 「生效」列：徽章下面是这一档的解释（`hot` 行与 **`未开放` 行**都没有第二行 ——
       后者那句最长，只在悬停徽章时以 `title` 出现；灰徽章文案已由「未验证」改为「未开放」）；
       其余档位长句正常换行，⛔ 不撑宽表格、不压住「当前值」列；
    ③ 搜索框输中文用途词（如 `限流` / `超时` / `保留`）⇒ 能命中对应字段，
       结果行也显示字段说明；点一条仍能跳到板块并高亮；
    ④ 悬停生效徽章 ⇒ `title` 出现完整解释（五档各试一条）；
    ⑤ 深浅主题下说明文字与 `reason` 都达到可读对比度（⛔ 深色下发灰到看不见）；
    ⑥ 窄屏 ≤1080px：生效列 172px 不被挤成一字一行，表格横向滚动条正常出现；
    ⑦ 保存 / 恢复默认 / 未保存胶囊等既有交互无回归。

269. 🆕 **平台配置右栏（配置表）视觉优化（2026-10-25）—— 界面零验证**：
    子分组卡片改成粘性标题条（主色竖条 + 淡底 + 计数），表格加行悬停、来源/生效列收窄，
    「平台库」来源徽章染主色，有改动时卡片边框变主色并出现「未保存」胶囊，输入框 150→220px。
    结构编译已过（`test_portal_templates_compile.py` 65 passed），观感未验。必须人工过：
    ① 滚长板块（数据采集 50 条）⇒ 卡片标题条**吸顶**、保存按钮始终可见；条带背景不透明，
       下面的行不会透出来（⛔ 不是半透明糊字）；滚到卡片末尾时条带正常让位给下一张卡；
    ② 卡片首行与标题条之间无被负边距切掉的空白/缝隙，圆角处不发毛；
    ③ 改任一可写项 ⇒ 该卡边框变主色、标题条变深、出现「未保存」琥珀胶囊；
       保存成功后三个标记**同时**消失（⛔ 不留半截）；只读卡永远不出现胶囊；
    ④ 「来源」列里「平台库」徽章是主色，env / 默认仍是中性灰；
    ⑤ 行悬停是淡主色底；从搜索结果跳转的高亮行仍是更深的底 + 左竖线，两者可区分；
    ⑥ 输入框 220px 在窄屏表格里不撑出横向滚动条；超长值仍换行且有 `title`；
    ⑦ 深浅主题各看一遍：粘性条、卡片边界、未保存胶囊在深色下仍可辨认；
    ⑧ 搜索（跨板块结果）那张卡也用同一条带样式，标题/计数不被挤出。

268. 🆕 **用户中心全部 tab 标题区统一为 `.page-hero`（2026-10-25）—— 界面零验证**：
    9 个 tab 的标题从普通 `.page-title` 换成同一套设计语言：左侧 4px 主色竖条 +
    主色淡底径向渐变 + 38px 图标砖（图标 20px）+ 20px 标题 + 11px 副标题，
    右侧放动作按钮或统计数字（成员 / 空间 / 密钥 / 板块与可写项）。
    结构编译已过（`test_portal_templates_compile.py` 65 passed），但**一眼没看过**。必须人工过：
    ① 逐个打开 9 屏（账户概览 / 通知渠道 / 我的消耗 / 成本管理 / 成员管理 / 操作审计 /
       空间管理 / 平台配置 / API 密钥）⇒ 标题区形态一致；图标与左栏同名项**同形**，
       且是 **20px** 的砖块（⛔ 不是被 `I()` 内联 18px 压回去的小图标）；
    ② 右栏数字：平台配置 = 板块数 / 可写项；成员管理 = 成员数；空间管理 = 空间数；
       API 密钥 = 密钥数。**刷新瞬间**（加载中）**整块不出现**（⛔ 不许闪「0」）；
       读取失败时同样不出现数字，错误提示照常；
    ③ 「通知渠道 / 我的消耗」的「显示提示」、「成本管理」的「显示提示 + 新增模型」
       都落在标题区右栏，与标题垂直居中对齐、不挤压副标题；
    ④ **深浅主题**各看一遍：深色下描边 / 淡底渐变 / 数字**不糊成一块**、文字可读；
    ⑤ 窄屏 ≤760px ⇒ 统计数字整块隐藏、动作按钮保留且换行不重叠；
       1080px 时平台配置左栏折到上方，标题区排版不受影响；
    ⑥ **操作审计**屏：标题区不参与内滚（`flex-shrink:0`），工具条 + 表格仍各自吸顶/内滚，
       600px 矮屏下不出现「整页 + 列表」双滚动条；
    ⑦ 各屏原有交互（保存 / 筛选 / 导出 / 页内红色提示 / 搜索）无回归。

267. 🆕 **平台配置页 V4b 密钥热改 + 旧端点收敛（2026-10-25）—— 界面零验证**：
    后端 83 条用例全绿（六个缓存逐项丢弃 / Redis `_probed` 归零 / 容器 JSON 往返 /
    旧端点 400 与 `moved_to_platform`），但**新控件与提示一眼没看过**。必须人工过：
    ① 「模型与生成 › 模型接入」的 `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` ⇒ **密码框**；
       保存后输入清空、占位「已设置；留空表示不改」；页面任何位置都拿不到值；
    ② 同一板块的 `MCP_EXT_STDIO_ENV` ⇒ **多行框**（不是 150px 单行），下方有
       「整段 JSON 替换，⛔ 不与默认值合并」；粘一段合法 JSON 保存成功；
       粘坏 JSON ⇒ 400 + 页内红字，且该批**一条都没落**；
    ③ `REDIS_URL` 保存（或恢复默认）⇒ `notes` 里那句「已丢弃 Redis 连接…新地址不可达
       会降级为 no-op」**可见**（notes 非空时是否为告警色）；
    ④ API Key 保存 ⇒ notes 里「下一次调用按新 Key 重建（在途任务仍用旧客户端）」可见；
       真造一次问答，确认新 Key 被用上（旧 Key 应 401），且**在途任务不被中断**；
    ⑤ 系统设置页原来的 API Key 输入框已变成**指路链接**（去平台配置），
       ⛔ 不再有能点但实际被忽略的输入框；点链接能落到 `模型接入`；
    ⑥ 旧端点（浏览器缓存里的旧 JS / 手工 curl）顺带发 `openai_api_key` ⇒ 响应里有
       `moved_to_platform` 与「已迁到平台配置（本次未写入）」提示；只发它 ⇒ 400；
    ⑦ 深浅主题 + 窄屏 1080px 下密码框 / 多行框 / 提示文字不重叠、不被挤成一条缝；
       多行框可纵向拖拽且不撑破卡片。

266. 🆕 **平台配置页 V4a 密钥写面（2026-10-25）—— 界面零验证**：
    后端 79 条用例全绿（加密落库 / 缺钥 400 / 错钥 fail-closed / 明文行拒 / 审计脱敏 /
    DELETE 不回显 / 容器 JSON 往返），但**密码框与「已设置」态一眼没看过**。必须人工过：
    ① `.env` 里**不配** `PLATFORM_SECRET_KEY`（或留空）并重启 ⇒ 在「安全与访问 › 密钥」改
       `sso_client_secret` ⇒ 页内红字说明**缺根钥**（⛔ 不是白屏 / 500），
       其余板块（非密钥）**照常可改可存**；
    ② 配上根钥重启 ⇒ 该行变成**密码框**（输入显示为圆点）、占位「未设置；输入新值」；
       保存后输入框**清空**、占位变「已设置；留空表示不改」；
    ③ 保存响应与页内提示**只有「已更新」**：⛔ 不出现明文、⛔ 不出现 `enc:` 密文；
       刷新页面后仍是「已设置」，**任何位置都拿不到值**（含 DevTools 全局搜 `enc:`）；
    ④ 留空直接点保存 ⇒ **不发请求**（该行不算脏）；手工发空串 ⇒ 400「不能为空」；
    ⑤ 「恢复默认」⇒ 提示「已清除（值不回显）」，该行回到未设置；
    ⑥ **换一把** `PLATFORM_SECRET_KEY` 重启（错钥）⇒ 该行仍有**红字原因**、值不应用
       （SSO 会拿回退值），占位仍显示「已设置」（行还在 ⇒ 能改回）；换回原钥重启 ⇒ 恢复；
    ⑦ 深浅主题下圆点与占位文案可读；窄屏 1080px 输入框不被挤成一条缝；
    ⑧ 浏览器自动填充**别**把密码框当登录密码（应为 `autocomplete=new-password`）。

265. 🆕 **平台配置页 V2a 写面（2026-10-25）—— 界面零验证**：
    后端 13 条用例全绿（含「整批不合法则一条都不落」），但**输入框与保存按钮一眼没看过**。
    必须人工过：
    ① 可写行（如 `sql_timeout` / `stats_top_tables_limit`；V2b 后**外部 MCP** 板块的
       熔断/舱壁/配额/超时、**数据采集**板块的反爬/质量/日配额；V3 后**安全与访问**板块的
       SSO 11 项 + **外部 MCP** 的 stdio 3 项 + `asr_service_url` 也应是输入框）⇒
       显示**输入框**而不是纯文本；
       不可写行仍是纯文本、凭据行仍是「已设置（不回显）」（⛔ 三类别串）；
    ② 只改一个框 ⇒ 该卡标题右侧「保存」**由灰变亮**；再改回原值 ⇒ **重新变灰**
       （判脏是逐字比较，`"60"`→`60` 这种类型差异也算脏，属预期）；
    ③ 点保存 ⇒ 页内绿字「✅ 已保存…」，表格重建后**来源列变「平台库」**、
       输入框仍是刚填的值（⛔ 别被服务端回显冲掉成旧值）；**刷新页面**后值仍在；
    ④ 填一个非法值（如 `sql_timeout` 填 `abc`）⇒ 页内红字报错、**这条行下出现红字原因**，
       其余字段在库与内存里**都不变**（另开标签页确认 GET 值没动）；
    ⑤ 「恢复默认」只在**来源=平台库**的行出现；点它 ⇒ 该行值回到覆盖前、来源列变回原来源；
    ⑥ 同时改两张卡的字段 ⇒ 各自一颗保存按钮（⛔ 别出现一颗全局保存）；
       一张卡保存中时**只有那颗**变「保存中…」；
    ⑦ 保存失败（可临时断元库）⇒ 页内红字、⛔ 不弹 toast、⛔ 不白屏、输入框保留用户输入；
    ⑧ 窄屏 ≤1080px ⇒ 输入框不被表格挤成一条缝，按钮不折行压住值；
    ⑨ ⚠️ **已知 UX 缺口**：布尔型字段（`crawl_anticrawl_enabled` / `cache_enabled` 等）
       目前也是**文本框**，要手打 `true` / `false`（⛔ 不是勾选框）。确认能否接受，
       不接受就排一批改成下拉/开关；
    ⑩ 🆕 **V3b 写后提示（`notes`）**：在「检索与向量」板块改 `chroma_server_port`
       （或 `chroma_server_host` / `chroma_persist_dir`）⇒ 保存后页内提示是**告警色**
       （不是普通绿字），且**含「降级…写操作变 no-op」那句**；点「恢复默认」也应出现同一条；
       改普通字段（如 `sql_timeout`）⇒ 仍是纯绿字「✅ 已保存…」、⛔ 不带 ⚠；
       深浅主题下这条长提示**不溢出不重叠**（它会明显比普通提示长）。

264. 🆕 **平台配置页 V1 只读清单（左右分布 10 板块，2026-10-25）—— 界面零验证**：
    只跑过 `test_portal_templates_compile.py`（结构可编译）+ 后端 14 条用例，
    **真机一眼没看过**。必须人工过：
    ① 超管进平台配置 ⇒ 左栏 **10 个板块**（模型与提示词 / 检索与向量 / 查询与执行 /
       智能调度 / 外部 MCP / 数据采集 / 智能提取 / 安全与访问 / 通知与巡检 / 服务与存储），
       每项右侧有字段数；点一项右侧只显示该板块，且左栏选中态明显；
    ② 「模型与提示词」右侧 = 灰度卡在上、配置表在下（⛔ 别让表格挤走卡片）；
    ③ 表格四列：键名 / 当前值 / 来源 / 生效；`生效` 徽章四种颜色可辨
       （立即可用=绿、需重建=橙、需重启/只能改 .env=红、未验证=灰），深浅主题都对；
       凭据行显示「已设置（不回显）」/「未设置」，⛔ 页面上搜不到任何真实凭据串；
    ④ 搜索：输 `crawl` ⇒ 跨板块命中列表，点一条 ⇒ 跳到「数据采集」且该行高亮；
       清空搜索 ⇒ 回到原板块；搜一个不存在的词 ⇒ 「没有匹配的配置项」；
    ⑤ 窄屏 ≤1080px ⇒ 左栏折成上方一条横向滚动条（⛔ 不换行成两排、不压住右侧卡片）；
    ⑥ 后端读不到覆盖行（可临时把元库连接弄错）⇒ 页面顶部有页内告警、表格仍渲染，
       ⛔ 不白屏；
    ⑦ 非超管直接访问 `/user?tab=config` ⇒ 不切过去（与 #263 ②同一条路径，回归）。

263. 🆕 **平台配置 tab（提示词灰度搬家，2026-10-25）—— 界面零验证**：
    用户中心左栏新增「平台配置」（仅超管，排在空间管理之后），提示词灰度整块移入。
    必须人工过：
    ① 超管登录 ⇒ 左栏出现「平台配置」，点击后标题为「平台配置」、灰度卡完整显示；
    ② 非超管 ⇒ **看不到**该 tab，直接访问 `/user?tab=config` 也**不会**切过去（落默认页）；
    ③ 平台配置页 ⇒ 试点空间勾选框有租户列表；选模板后正文可编辑、保存/关闭灰度正常，
       页内提示 3 秒后自动消失；
    ④ 「空间管理」页 ⇒ ⛔ 不再出现灰度卡，空间列表 / 技能清单照常；
    ⑤ 两屏来回切 ⇒ 不重复发请求、灰度表单不被空间页状态覆盖；
    ⑥ 深浅主题 + 窄屏下该卡标题/下拉/复选框/按钮不重叠、不溢出。

262. 🆕 **操作审计「板块 + 配色」扩容（2026-10-25）—— 界面零验证**：
    板块从 7 个扩到 11 个（新增 数据采集 / 智能调度 / 数据治理 / 告警与通知），
    颜色改为「单动作色 > 板块底色 > 未知色」三级回落。必须人工过：
    ① 用户中心 → 操作审计 ⇒ 筛选/分组的板块**顺序与后端一致**、新板块有徽章；
    ② 造几条新动作（采集源创建 / 修改智能调度配置 / 行级权限配置 / 创建告警规则）
        ⇒ 徽章颜色**不同且不是灰**，同一板块内颜色一致；
    ③ 未单独配色的动作（如「栏目词表保存」）⇒ 用板块底色渲染（⛔ 不是灰）；
    ④ 深浅主题下徽章文字对比度可读；「其他」板块仍能收敛真正未登记的动作；
    ⑤ 非默认空间管理员看到的动作类型清单包含**本空间**动作（原先会缺项）；
    ⑥ **列表内滚**：页标题与工具条固定，只有表格区域滚动，表头吸顶；
       页面底部留 **14px** 间距（`.user-main--audit` 覆盖了原来的 24px 底 padding）；
    ⑦ 视口很矮时（例如 600px 高）表格区仍能正常滚、⛔ 不出现"整页 + 列表"双滚动条；
    ⑧ 工具条在窄屏（≤760px）会换行，快捷按钮 / 日期 / 清除导出不重叠、不溢出卡片。

261. 🆕 **表预览「样例加载失败」文案（批 1-5，2026-10-25）—— 界面零验证**：
    后端已把「采样失败」与「这张表没数据」分成两个字段（`sample_error` / `sample_rows`），
    前端只改了空态那一行文案。必须人工过：
    ① 正常表 ⇒ 仍显示样例行（回归，⛔ 别把正常态也改成失败提示）；
    ② 让采样失败（例如把数据源连接停掉再点预览）⇒ 空态显示**「样例数据加载失败：<原因>」**，
       而不是「表为空或暂无样例数据」；
    ③ 有行级权限且被拒 ⇒ 请求是 403 + toast「加载失败」（走的是另一条分支，不是空态文案）；
    ④ 深浅主题下这行提示可读；窄屏下长错误串不撑破弹层。

360. 🆕 **「报告」tab 文字分级打磨（2026-10-30，纯前端 + CSS）—— 界面零验证**：
    只动了 `ReportsView.vue` 的模板文案与 `agent.css` 两条新规则（`.rpt-lede` / `.rpt-wiz-foothint`），
    后端零改动 ⇒ **不用重启 :8000**，但 `npm run build` 后产物要刷新页面才看得到。
    判据是「屏幕上的字」而不是「断言绿」（结构检查 164 条 + 变异 90 条全绿**证明不了观感**）：
    ① 首屏：「报告」标题下**只剩一句**导语，紧跟一个「说明」折叠（默认收起；展开是两行：
       产物落在「文件」屏与「定期报告」会话 / 模板只能选不能建）。⛔ 导语与折叠之间别出现大空隙
       （`.rpt-lede` 的 6px 就是为了它；若看着像两段不相干的内容，说明这条规则没生效）。
    ② ① 绑定组：字段旁每句提示在 1280 宽下**都是一行**（留空 = 缺数据 / 留空 = 跟随模板 /
       只对 docx 生效 / 本空间用户名或邮箱·留空=只发给自己）。
    ③ 「收件人」那段的「填错了不会立刻发信，保存计划后才会」**只在展开「说明」后**出现。
    ④ ③ 组头**没有**独立提示行（旧版有一句「默认按平台出厂结构跑」）。
    ⑤ 两遍式开关：拨过之后第二句「拨过它 ⇒ 结构固化，模板改章节不再跟随」出现，
       且**不把开关挤到下一行**、不压过正文。
    ⑥ 🔴 **运行记录详情里不能再看到字面星号**：改前「逐槽位耗时**没有记录**」与
       「这是这次运行**真正用到**的结构」两处会把 `**` 原样画在屏上（模板里写了 markdown 记号）。
       现在应当是加粗或不加粗的纯文字，⛔ 屏上出现 `**`。
    ⑦ 向导第 4 步页脚那两行说明与「确认 N 条」按钮**同排**；宽度 ≤1080px 时换行到按钮下方，
       ⛔ 把按钮挤成一列（`.rpt-wiz-foothint` 的 `flex:1 1 240px` 兜的就是这个）。
    ⑧ 深浅主题下以上各处对比度可读；1080 / 1280 两个宽度下无重叠、无横向溢出。
    📌 文本量实测见 `docs/reports-ui-redesign.md` §3（`scripts/hint_volume.py`：1469 → 1217 字）。

361. 🆕 **SQL 型指标（口径类型 = SQL）—— 后端已验、界面零验证**（2026-10-30）：
    语义层「业务指标」表单新增「口径类型」两个单选（单表表达式 / SQL 口径）与 SQL 输入框 +
    「试跑一次」。🔴 `.py` 改了 ⇒ **要重启 :8000**（顺带跑 `ensure_semantic_metric_source_columns`
    给元库补 `source_kind` / `sql_text` 两列）。判据（屏幕行为，断言绿证明不了）：
    ① 存量指标点「编辑」⇒ 口径类型**停在「单表表达式」**、表达式/默认表/时间列**都还在**
       （缺键读成表型；若跳到 SQL 分支 ⇒ 一保存就把老口径清零）。
    ② 切到「SQL 口径」⇒ 表达式/默认表/默认过滤/时间列/可分组列**一起消失**，换成 SQL 输入框；
       切回来**内容还在**（来回切不许清空另一份口径）。
    ③ SQL 里写了时间占位符时点「试跑一次」⇒ 回一张样例表（列名 + ≤20 行），
       摘要行显示「N 行 · M 列 · 已注入行级权限（有规则时）· 脱敏 k 列（有命中时）」。
    ④ 试跑 `DELETE FROM x` ⇒ 红字「只能保存查询语句…」，**没有执行**（不是先跑后报错）。
    ⑤ 试跑 `SELECT * FROM 不存在的表` ⇒ 红字点名那张表；`SELECT 1` ⇒ 「至少要引用一张…」。
    ⑥ 语句有占位符但**没写**占位符却给了窗口 / 反过来 ⇒ 红字说清楚是哪一边缺（两端语义不同）。
    ⑦ 试跑完不保存就关表单 ⇒ 再打开同一条指标，**看不到上次的样例表**（状态随表单重置）。
    ⑧ 保存后：左侧卡片/字典里这条指标正常显示；把它绑进报告槽位能出数
       （报告链路零改动 —— 绑定仍是 `Metric.id`）。
    ⑨ 🔴 报告漂移：保存计划 → 改这条 SQL → 再跑一次 ⇒ 正文第一屏出现
       「<槽位>（<指标名>）：SQL 口径已改」。**升级后第一次跑老计划时不该误报**「口径类型已改」。
    ⑩ 深色主题下：单选药丸的选中态、SQL 输入框、样例表表头、红字错误都可读。

362. 🆕 **「把问答里这条 SQL 存成指标」（⇪ 按钮）—— 后端已验、界面零验证**（2026-10-30）：
    问题气泡 hover 动作条新增「⇪」（`App.can('semantic')` 才出，且**这条问答有 SQL** 才出）。
    点开是「存为业务指标」弹窗：名称/说明预填问题，下方是建议区 + 「将保存的 SQL」。
    🔴 `.py` 改了 ⇒ **要重启 :8000**（新端点 `POST /api/v1/metrics/sql/suggest`）。
    判据（屏幕行为，断言绿证明不了）：
    ① 追问一条带写死日期的问句（如「9 月销售额」）⇒ 点 ⇪ ⇒ 弹窗里出现勾选框
       「把 1 段时间范围换成 {{start}} / {{end}}（推荐）」，**默认勾上**；
       「将保存的 SQL」里写死日期已被换掉，`<details>`「看原 SQL」里仍是原文。
    ② 取消勾选 ⇒ 「将保存的 SQL」**立刻变回原文**（日期还在），勾回来再变 —— 来回切不许错位。
    ③ 保存后去语义层「业务指标」找这条 ⇒ 口径类型是「SQL 口径」，SQL 与弹窗里那份**逐字一致**。
    ④ 同一个日期在别处也出现过（如 `OR d = '2026-09-01'`）⇒ 勾选框**不出现**，只有一句
       「日期 … 在 SQL 里出现不止一次…请手工换成 {{start}} / {{end}}」；仍然可以存原文。
    ⑤ SQL 自带 `LIMIT 100` ⇒ 多一行「这条 SQL 自带 LIMIT 100：它会跟着进每一期结果」。
    ⑥ 同一问题不存在 SQL（RAG 回答 / 闲聊）⇒ **不出 ⇪**（点了才发现没 SQL 是更差的体验）。
    ⑦ 名称留空点保存 ⇒ 弹窗内红字「指标名称不能为空」，⛔ 不弹 toast、⛔ 不关窗。
    ⑧ 名称与已有指标撞名 ⇒ 弹窗内红字（服务端 detail 原样），弹窗**不关**。
    ⑨ 空间开了「审核」⇒ 保存后写「已提交，等审核通过后才会进指标库」，**不是**「已存为指标」。
    ⑩ 深色主题下：勾选区（`--primary-light` 底）、两个 `<pre>`、红字/绿字都可读；
       弹窗挂 `#main` 下，**不随消息滚动**、不被 `#chat` 裁掉。
    ⑪ 🔴 弹窗打开后「存为指标」按钮**必须由灰变可点**（`loading` 结束后）。一直灰 =
       `loading` 卡在 true（2026-10-30 真踩过：把原始草稿对象留在手里改，Vue 3 不跟踪 ⇒
       `Q.metricDraft !== d` 恒真 ⇒ 提前 return）。同理：取建议失败时**红字要出现**，
       否则就是同一类"代理 vs 原始对象"的静默失效。
    ⑫ 🆕 注释**自动剥掉，不再报错**（2026-10-30，用户：「每条都要人工删注释太烦」）：
       保存一条带 `-- 说明` / `/* 口径 */` / 结尾 `;` 的 SQL 指标 ⇒ **保存成功**，
       左侧再点开看到的是剥干净的那份。判据：① 字符串里的 `--` / `#` 必须**原样还在**
       （`WHERE note = 'a--b'`）；② `SELECT /*!50000 id */` 仍然被拒（可执行注释）；
       ③ 内部真分号（`SELECT …; DROP …`）仍然被拒。
    ⑬ 🆕 **保存之后找得到**（2026-10-30，用户：「保存之后没有搜索到」）：
       ① 弹窗新增「分组」输入框（名称与说明之间）；留空保存 ⇒ 成功提示写
          「已存为指标：xxx（语义层配置 › 业务指标 › 未分组）」，**指明了去哪儿看**；
       ② 打开语义层 › 业务指标：左栏**只有真存在无分组条目时才多出「未分组」**一行
          （计数 = 这些条目的条数；⛔ 空库里不许凭空多一行）；
       ③ 点「未分组」⇒ 右栏列出刚存的那条；再点某条编辑、保存 ⇒ **不**被塞进任何分组；
       ④ 批量移动弹窗里也有一枚「未分组」chip ⇒ 挪过去后条目落在「未分组」下，
          ⛔ 服务端 `category` 不许出现字面量 `__ungrouped__`（用 `curl` 查库里那条确认是空串）；
       ⑤ 分组填「销售口径」保存 ⇒ 左栏出现该分组（即便它不在 `metric_folders` 里，
          因为分组列表会从条目里补），条目在里面。
       ⑥ 🆕 分组是**带候选的输入框**（`<datalist>`，同「责任人」那栏）：点进去/输入时
          弹出本空间已有分组；选一个即填上，**手填一个不存在的新分组**也能存。
          ⚠️ 两处要看：① 弹窗内（`overflow-y:auto`）原生下拉弹层**会不会被裁掉**——
          本仓踩过原生 select 被裁，若 datalist 也被裁，改用页内自绘列表；
          ② 深色主题下弹层是否跟着变深（依赖 `color-scheme: dark`）。

363. 🆕 **报告屏「批 A」：药丸元信息 / 口径行 / 计划统计卡 / 校验摘要（2026-10-30，纯前端 + CSS）
    —— 界面零验证**：结构检查已扩到 **172 条**（新增 8 条判据 + 5 条变异，均如期红），
    但**观感一次都没在浏览器里看过**。
    ① ① 绑定槽位：从候选里选一个指标 ⇒ 药丸里出现「版本 x · <责任人>」小字，与名字之间一条竖分隔线；
       **手打一个字典里没有的名字** ⇒ 只有名字、**没有**小字，⛔ 出现「—」或空的「版本 」。
    ② 同一槽位下方出现一行「口径：…」（灰字、独占一行）。字典里**没填口径**的指标 ⇒ **没有这一行**
       （⛔ 出现「口径：」空行）；一个槽位绑两个有口径的指标 ⇒ 两段用「；」连接。
    ③ 深色主题：药丸小字在 `--c-accent-light` 底上可读、竖线可见不刺眼；
       坏名字那颗（danger 底）的小字跟着变成 danger 字色，⛔ 另刷一套色。
    ④ 计划 tab：表格上方 4 张统计卡（计划总数 / 运行中 / 已停用 / 上次失败）。
       **没有计划**时仍是「还没有定期计划」那句，⛔ 出现 0/0/0/0 四张空卡；
       `partial`（有缺口）**不计入**「上次失败」；失败数为 0 ⇒ 卡是普通色（⛔ 红的）；
       窄屏（≤1080）下 4 张卡自动折行，⛔ 撑出横向滚动条。
    ⑤ 右栏底部、操作栏上方一条摘要「已绑定 n/m 个槽位 · <cron> · k 位收件人」：
       结构不合法 ⇒ 转橙 +「模板结构不合法 —— 保存会被拦下（原因在 ③）」；
       cron 留空 ⇒「还没填周期 —— 保存会被服务端挡下」；
       **槽位全空不转红**（留空是合法结果）；非管理员（`level<100`）⇒ 摘要只有槽位那一段。
    ⑥ 深色主题：摘要条底（`--c-surface-alt`）与屏面**不同档**（同档 ⇒ 整条静默消失）。

364. 🆕 **报告屏「批 B」：右辅栏（只读）+ 底部操作条跟随滚动（2026-10-30，纯前端 + CSS）
    —— 界面零验证**：结构检查 **180 条**（本轮 +8 条判据、+4 条变异，全部如期红）。
    ① 选中模板 ⇒ 右栏分成两栏：左表单、右 336px 辅栏（模板结构 / 配置摘要 / 下次运行 / 提示）。
       辅栏里**没有任何输入框**（点里面任何地方都不该出现光标）。
    ② 「模板结构」按章节列槽位小胶囊：**已绑定**的是 accent 底、**未绑定**是灰描边；纯叙述章写「叙述」。
       点「改结构（③）」⇒ ③ 那一组**展开**（⛔ 无反应 / 滚走）。
    ③ 「配置摘要」五行随表单**实时**变：绑定 n/m · 周期 · 收件人数 · 文风（`不用文风` / 名字 /
       `列表没读到`）· 视觉（`跟随模板` 或具体名字）。
    ④ 「下次运行」：新建 ⇒「保存后按「<cron>」由服务端计算」（⛔ 出现具体星期几与时刻——那是前端编的）；
       cron 留空 ⇒「还没填周期 —— 保存会被挡下」；编辑一条计划 ⇒ 读**那条**的 `next_fire_at`；
       停用的 ⇒「已停用」。
    ⑤ 有槽位留空 ⇒ 灰字「N 个槽位留空 —— 报告里会写「⚠️ 缺数据」」（**灰字**，⛔ 红块）；
       结构不合法 ⇒ 才是红块「结构不合法：…」。
    ⑥ 窗口 ~1360：两栏并存且表单不窄于 ~720；缩到 **≤1280** ⇒ 辅栏**落到表单下面**（⛔ 消失）。
       深色主题：辅栏卡片底与屏面**不同档**、两种胶囊都读得清。
    ⑦ 底部操作条（先试一次 / 保存 / 预览）：滚到表单中部时仍贴在可视区底部，
       且**不透明**（下面的输入框不许透上来）；滚到最底回到自然位置（不遮住预览面板与摘要条）；
       深色主题下那条上边框可见。

365. 🆕 **报告屏「批 B2」：卡式指标候选面板（替掉原生 datalist，2026-10-30，纯前端 + CSS）
    —— 界面零验证**：结构检查 **187 条**（本轮 +7 条判据、+5 条变异，全部如期红）。
    ① 点槽位输入框 ⇒ 候选面板弹出（挂在 body 下、**不被右栏或页面边缘裁**）。
       列表里能看到指标名 + 「版本 x · 责任人」+ 口径一行。
    ② 输入「发」⇒ 列表按名字/id/别名过滤；已在同一槽位绑上的**不再出现**。
       输入一个字典里没有的词 ⇒ 列表空 + 一行「直接敲名字后回车也能绑」；回车仍能落一颗（标红）。
    ③ 点候选 ⇒ 立刻变成药丸、输入框清空、面板关闭。**点的那一下不能先关面板**（先关=选择丢失）。
    ④ 键盘：↓/↑ 移动高亮（高亮要肉眼可见）、Enter 选高亮那条（草稿为空时）、Esc 关面板；
       草稿里**有字**时 Enter 仍是"自由输入落一颗"（⛔ 被面板抢走）。
    ⑤ 面板开着时滚动右栏 ⇒ 面板**跟着输入框走**（⛔ 留在原地 / 跑到别处）；
       窗口缩放同理。滚到贴近视口底部 ⇒ 面板翻到输入框**上方**，最底一条也点得到。
    ⑥ 面板开着时点别处 ⇒ 关闭；点面板里的候选**不会**触发"先关再点空"。
    ⑦ 深色主题：面板底/描边/阴影与卡片区分得开，三种小字（名/元信息/口径）都读得清，高亮可见。
    ⑧ 关掉面板后再点输入框能再开（监听器没有叠加：反复开关 10 次仍正常）。

366. 🆕 **报告屏「批 V1」：外观收口（原型设计语言落到真界面，2026-10-30，纯 CSS + 模板包裹层）
    —— 界面零验证**：结构检查 **195 条**（本轮 +8 条判据、+8 条变异 RU1~RU8 全部如期红）。
    用户原话：「现在的像是毛坯」—— 这一批**只动外观**，一个数据/契约字段都没动。
    ① 页内三个 tab（模板库 / 定期计划 / 运行记录）：当前页是**下划线**（主色 2px），
       不是三个并排的色块；计划数那枚小圆片在选中态变淡主色。
    ② 左栏：整栏是**一张白卡**（描边 + 轻阴影）而不是裸列表；选中那份模板行左侧有
       3px 主色竖条，且**鼠标悬停时不会退回灰底**（悬停态特异性更高，容易吃掉选中态）。
    ③ 折叠组 ①②③：每组是一张卡（轻阴影），序号是 22×22 的主色小方块而不是一个裸字符；
       标题行悬停变淡主色。
    ④ 槽位行：**没绑定 = 虚线、绑上了 = 实线**；鼠标悬停描边变主色；
       行内输入盒比卡底淡一档（别糊成一片）。
    ⑤ 计划页四张统计卡：数字 22px（全屏最大的字）、卡片有轻阴影、深浅色都读得清。
    ⑥ 计划表 / 运行记录表：各自一张卡（圆角 + 阴影，表头四角不露方角）；
       表头浅灰底；**hover = 灰、点开的那行 = 淡主色**（两档必须肉眼可分）。
    ⑦ 底部操作条（先试一次 / 保存 / 预览）：是一张卡（圆角 + 阴影），滚到中部仍贴底且
       **不透明**（下面的输入框不许透上来）；滚到最底不遮住预览面板。
    ⑧ 右辅栏：「下次运行」是一块**淡主色底**的小块（唯一的将来时）；模板目录的序号是灰的；
       槽位胶囊里**绑上的走绿（成功色）、未绑的是虚线**（⛔ 两者只差字重就分不出）。
    ⑨ 深色主题逐块过一遍：每张卡底与屏面**不同档**（同 token 叠同 token = 静默消失）；
       表头不是一条白带；下划线 tab、展开行淡底、辅栏淡块都读得出。
    ⑩ 窄屏：~1360 两栏并存；≤1280 辅栏落到表单下面；≤900 左栏在上、内容在下，
       统计卡折成两列，⛔ 出现横向滚动条。

367. 🆕 **报告屏「批 C①」：运行记录「缺口」列（2026-10-30，后端 + 前端）
    —— 界面零验证**：结构检查 **197 条**（本轮 +2 条判据 · 变异 RU9/RU10 如期红；
    另把旧判据"缺口/耗时两列都不许"**收窄**成"只禁耗时"，RM7 锚点已同步）。
    pytest：`test_report_audit_batch_a.py` +2 用例三态、`test_reports_api` /
    `test_report_run_file` 一并跑过（65 passed）。
    ⚠️ **要重启 :8000**：`report/store.py::list_runs` 改了（新增 `gap_count` / `gap_note`）。
    ① 运行记录表多一列「缺口」，位置在「状态」与「谁」之间；表头顺序：时间 / 触发 /
       模板·标题 / 状态 / **缺口** / 谁 / 明细。
    ② 有缺口的记录显示一个**琥珀色数字**（数量 = 服务端从 `gaps_json` 现算的条数）；
       一个缺口都没有的显示灰字「无」。
    ③ 老记录（`gaps_json` 为 NULL，即这一版之前跑的）显示灰字「这一版之前跑的」——
       ⛔ **不许显示 0**（"没有记录"与"零缺口"是相反的两件事）。
    ④ 若后端没重启（旧接口没有这个字段）：整列显示「未记录」，⛔ 不许整列谎报「无」。
    ⑤ 展开某一行打开审计详情，「告警与缺口」块里的条数与列表里那个数字**对得上**。
    ⑥ 深色主题：琥珀色数字压在行底上读得清（⛔ 与底同档）；「无」/「未记录」是灰字不抢眼。
    ⑦ 窄屏 ≤900：表在有横向滚动时，缺口列不被挤成一列竖排的单字。

368. 🆕 **报告屏「布局撑满 + 尺度」批（2026-10-30，纯前端）—— 机器已截图为证，仍需人眼确认**：
    结构检查 **200 条**（本轮 +3 · 变异 RU12/RU13/RU14 如期红、RU2/RU8 锚点随新值同步）；
    全量 `npm run test` 27 份 / 1677 条全绿。真浏览器（headless Chrome + 系统 Chrome，
    1512×950）实测：`.rpt-shell` 高 429 → **774**、左栏 280 → **302**、按钮 30 → **34**、
    卡片 `box-shadow` 从无 → 双层 `--shadow-card`、`.rpt-view` 不再整页滚。
    ⚠️ 页标题**仍是 22px**（原型 25px）：七屏标题同档是既有判据，单点抬会与其余六屏撕裂。
    ① 进屏（模板库 tab）**默认选中第一份可用模板**，右栏不再是空的。
    ② 滚右栏内容时：页标题、副标题、三颗 tab **不动**；左列表也**不动**；只有右栏滚。
    ③ 左列表卡**撑满到窗口底部**，不再是一张 430px 的短卡悬在半空。
    ④ 底部操作条（先试一次 / 保存为定期计划 / 预览）钉在**右栏底部**，滚动时始终可见。
    ⑤ 卡片有**可见的投影**（下缘一道淡影）—— 白卡压在 `#f6f8fb` 底上能看出边界。
    ⑥ 深色主题同样成立：卡底 ≠ 屏面底，投影看得见（⛔ 不是一片同色）。
    ⑦ 窄屏 ≤1280：辅栏落到表单下方；≤900：左栏在上、内容在下，⛔ 出现横向滚动条。
    ⑧ 切到「计划」/「运行记录」再切回「模板库」：标题与 tab 仍然钉住，列表滚动位置不乱跳。
    ⑨ **「计划」「运行记录」两页自己滚**（机器实测：矮窗口 1512×520 下「运行记录」
       `.rpt-sec` 可滚 415 → 320、`scrollTop` 0 → 95，`.rpt-view` 本身不滚、无第二根滚动条）——
       人眼要确认的是：**行数多的那页能一路滚到底**，最后一行不被切掉半截，
       且**没有出现"整页在滚、标题跟着走"**（🔴 漏了 `.rpt-view > .rpt-sec` 那条规则 =
       被 `overflow:hidden` 裁掉且屏上**没有任何滚动条**、也不报错）。

369. 🆕 **报告屏批 C③：叙述口味三档（2026-10-30，后端 + 前端）—— 机器已截图为证，仍需人眼确认**：
    结构检查 **203 条**（本轮 +3 · 变异 RJ1~RJ3 如期红）；全量 `npm run test` 27 份 / 1680 条全绿。
    pytest：`test_report_prompts.py` 23 passed（新增 3 条：键→话术、未知档 400、计划存取 + 归一成空串），
    `test_report_plan_run / test_report_schedule / test_reports_api / test_report_audit_batch_a` 83 passed。
    ⚠️ **要重启 :8000**（`report_plans.tone` 新列 + 迁移 `b3e5f7a9c1d2`；本地元库是 alembic 托管
    ⇒ 需 `alembic upgrade head`，服务器 create_all 那条腿靠 `ensure_report_plans_table` 兜底）。
    真机（1512×950，亮 / 深两套）：三颗等宽 215px、「标准」默认选中（描边 rgb(69,96,221) +
    淡底 rgb(238,241,254)）、点「简明」后选中态换到第二颗、文风下拉仍在。
    ① ④「叙述文风」组里先看到三颗卡（标准 / 简明 / 详实），默认选中**标准**。
    ② 点「简明」⇒ 那颗**当场**变描边 + 淡底（⛔ 只有字重变化那种看不出选了哪个）。
    ③ 保存计划后再点「编辑」⇒ 回来仍是「简明」；改成「标准」保存 ⇒ 再打开是标准（不是"没记住"）。
    ④ 计划 tab 展开那条计划 ⇒ 多一行「· 文风：简明」（标准时写「标准」）。
    ⑤ 勾「连叙述一起预览」⇒ 写出来的段落**明显比标准短**（简明 ≤80 字/章）；
       选「详实」⇒ 每章更长且逐条展开。⛔ 数字一个都不许变。
    ⑥ 深色主题：选中的那颗与未选中的**能分辨**（描边 + 底色差都在），字不糊进底里。
    ⑦ 窄屏 ≤1080：三颗仍是一行三列（⛔ 挤成一列竖排）；≤900 允许折行但不出横向滚动条。
    ⑧ 后端没重启时：保存不报错但 `tone` **存不下去**（旧接口忽略未知字段）⇒ 重开还是标准。
       ⚠️ 这**不是**界面 bug；看见"设了却没记住"先确认 :8000 起没起新代码。

370. 🆕 **报告屏批 C②：失败时通知创建者（2026-10-30，**有 `.py` + 新列**：`report_plans.notify_on_failure`）
    —— ⇒ 先**重启 :8000**，本地再跑 **`alembic upgrade head`**（迁移 `c4f6a8b0d2e3`；
    服务器 create_all 腿靠 `ensure_report_plans_table` 兜底）。新列没建时**不会报错**，
    只是读面按 `getattr` 兜底成"开"、写面写不进去 ⇒ 表现为"关了又自己开回来"。
    结构检查 **205 条**（本轮 +2 · 变异 RK1/RK2 如期红）；全量 `npm run test` 27 份 / **1682** 条全绿；
    变异合计 **946**。pytest：`test_report_schedule / test_report_plan_run / test_reports_api /
    test_report_prompts` **94 passed**（本轮 +5：非收件人收到 · 有缺口也提醒且带缺口数 ·
    ok 时不写 · 开关关掉不写 · 创建者本身是收件人时不重复）。
    真机（1512×950，亮 / 深两套，headless Chrome + 系统 Chrome）：展开 ②「周期与收件人」后
    底部多一行「失败时通知 ☑ 取数失败或有槽位缺数据时，给创建者发一条站内提醒」，
    **默认勾着**；点一下 `checked=false`、再点回 `true`；勾选框 15×15、`accent-color`
    亮 rgb(69,96,221) / 深 rgb(147,165,251)；下方一行小字「默认开 · 只发站内 · 不额外发信 ·
    创建者在收件人里时不重复发」。⚠️ 页面滚到底才看得见（`.rpt-pane` 是滚动容器，
    吸底操作条盖住首屏底部）—— **不是**被裁掉：max scrollTop 300 时该行 y=624、操作条 y=847。
    ① 展开 ② 组滚到底：看见「失败时通知」开关，**默认是勾的**。
    ② 关掉 ⇒ 保存 ⇒ 再点「编辑」：**还是关的**（⛔ 自己弹回开 —— 那是 PATCH 把 `False` 当"没发"）。
    ③ 真让一次计划失败（绑一个已删指标，或 cron 指向会报错的口径）⇒ 创建者铃铛里出现
       「定期报告「<名字>」这次没跑成」，正文有失败原因；有槽位缺数据时标题是「…有槽位缺数据」。
    ④ **创建者自己也在收件人里** ⇒ 只收到**一条**（⛔ 两条：一条失败提醒 + 一条报告送达）。
    ⑤ 成功那次（`ok`）⇒ 铃铛里**什么都不多**（⛔ 成功也提醒 = 每期一条噪声）。
    ⑥ 深色主题：勾选框与「失败时通知」这行字**都能看清**（⛔ 白框糊进深底 / 字与底同色）。
    ⑦ 这一行与上下的「收件人」「说明」**左对齐同一列**，⛔ 勾选框浮在标签列里错位。

371. 🆕 **报告屏 UI 尺度（2026-10-30，纯前端：`ReportsView.vue` + `agent.css`）—— 机器已截图为证，仍需人眼确认**：
    结构检查 **209 条**（本轮 +4 · 变异 RF1~RF4 如期红）；全量 `npm run test` 27 份 / **1688** 条全绿；
    变异逐份 `--list` 相加 **952**（`reports_struct_check.js` **128** —— 含下面 372 的 RF5/RF6）。
    真机（headless Chrome，1512×950，亮 / 深两套）：左栏 **344px**、模板行 **61px**（min-height 56）、
    模板标题 **20px / 700**、表单标签列固定 96px（四个组的 label x 全是 460、input x 全是 562）、
    操作条 **1026px 宽**（横跨整个右栏）、滚到中段仍贴底（barBottom 932 / 视口 950）。
    ① 左栏每行**两行都读得全**：「数据概览报告 / docx · v1.0.0 · 3 章」不被省略号截断；
       行与行之间看得出是一项，点了选中态（描边 + 浅蓝底 + 左侧竖条）仍在。
    ② 页头**只有**「报告」标题 + 一句副标题（⛔ 再出现「说明」折叠）；下面紧跟三颗 tab 与「刷新」。
    ③ 右栏模板标题比组标题**明显大一档**（20 vs 15），标签在它**下面**一行，⛔ 挤在同一行。
    ④ 四组表单：标签列**逐组对齐**（从 ① 走到 ④，输入框左边缘在**同一条竖线**上）；
       组卡之间有间隔、圆角一致；输入框字号与正文同档（13px）。
    ⑤ 操作条**横跨整个右栏**、贴屏幕底部：左边是校验摘要，右边依次是
       先试一次 / 预览（不发信）/ 保存为定期计划；**四组全收起时也贴底**（⛔ 停在内容末尾、下面留一块灰）。
       滚动中操作条**始终可见**（⛔ 跟着内容滚走）。
    ⑥ 深色：卡片底 ≠ 屏面底、操作条有自己的面底与上边框（⛔ 与背景同色 ⇒ 条**静默消失**）；
       模板标题、标签、组标题在深底上都读得清。
    ⑦ 窄屏 ≤1280：右辅栏落到表单**下面**、操作条仍然贴底且不出现横向滚动条；
       ≤1079：左栏在上、右栏在下（⛔ 两层滚动嵌套）。

372. 🆕 **左栏模板卡片「精细化」（2026-10-30，纯前端：`agent.css` + `ReportsView.vue`）——
    机器已量、已截图，仍需人眼确认**（用户原话：「这个列表卡片能不能做的精细化一点，ui 再美化美化」）：
    结构检查 **211 条**（本轮 +2）；全量 27 份 / **1688** 条全绿；变异 **952**（本份 **128**，RF5/RF6 实测如期红）。
    真机实测（1512×950 · deviceScaleFactor 2，亮 / 深各一趟）：
    行距 **6px**、行高 **61px**、描边 `rgb(241,244,248)`（深色 `rgb(26,40,60)`）、
    悬停底 `rgb(248,250,252)` + 边 `rgb(233,237,242)` + 影 `rgba(16,36,61,.06)`、
    选中 `rgb(238,241,254)` 底 + 主色边 + `inset 3px` 竖条（**同一条** `box-shadow` 里）、
    圆点 **7px** + 3px 同色 16% 光晕、进入箭头默认 `opacity:0` / 悬停 `0.7`。
    ① 六张卡片**一眼分得出是一项**：相邻两卡之间有缝、有淡描边，⛔ 退回到"一串裸链接"的样子。
    ② 鼠标移到任意一行：底、边、影三处**同时**变化（⛔ 只有底色略变，弱视屏上看不出在哪一行）。
    ③ 选中行悬停时**仍然**是主色边 + 左侧竖条（⛔ 鼠标一放上去竖条消失、像取消了选中）。
    ④ 行尾只在悬停 / 选中时出现 `›`（⛔ 六行常显，像六级菜单）；出现时不把标题挤一下。
    ⑤ 绿色状态点带一圈淡光晕，读起来像"状态灯"而不是一颗杂点；缺模块的行变**橙色**光晕。
    ⑥ 深色主题下：卡片描边、悬停底、选中底**都看得见**（⛔ 卡片与栏底同色到分不出边界）；
       行尾 `›`、第二行元信息在深底上仍可读。
    ⑦ 名字与第二行「docx · v1.0.0 · 3 章」**左边缘对齐同一条竖线**（圆点那列固定宽，⛔ 第二行从名字左边起）。
    ⚠️ `test_agent_css_scale.py` 仍是 HEAD 那 **5 条**红（10px/14px/1.5/1.7/1.85 等报告屏存量值）；
    本批**没有新增**越界值，反而少了一个（来源角标 `6px` 圆角 → `var(--radius-xs)`、
    `10px` 字号 → 11px）；`.rpt-aside-dl` 的 `line-height:1.8` 顺手收到 `1.75`。

373. 🆕 **报告屏第三轮：右栏合并 + 按钮三档（2026-10-30，纯前端）—— 机器截图已看，仍需人眼确认**：
    用户给的诊断是「三栏全是卡片和灰底、右栏与中栏复读、按钮权重一样重」。
    结构检查 **212 条**（本轮 +1 净增，实为一条拆两条）；全量 27 份 / **1689** 条全绿；
    变异 **954**（本份 **130**，RG1/RG2 实测如期红，RA4/RA6 锚点随文案与类名就地改好）。
    ① 右栏**只剩一块**卡：标题是「可以保存 / 还不能保存」，下面四行（绑定指标 / 运行周期 /
       收件人 / 模板结构），末尾一条分隔线写「下次运行 · …」；⛔ 再出现「模板结构」「配置摘要」两张卡。
    ② 三种点的颜色**一眼能分开**：绑定指标未绑=灰（合法选择）、运行周期未设=红（阻断）、
       模板结构正常=绿；⛔ 四行全红（那是拿故障吓人，用户会以为整屏坏了）。
    ③ 底部三颗按钮**权重递降**：保存为定期计划=实心主色、先试一次=描边、预览=无框纯文字
       （hover 才浮出淡底）；⛔ 三颗一样重。
    ④ 左栏选中行是「浅蓝底 + 左侧 3px 竖条」，⛔ 再叠一圈主色描边（三层信号同时上，视线被拽住）。
    ⑤ 文案全是人话：页面上⛔ 出现「槽位」「服务端挡下」「逗号分隔」；
       应为「已绑定 0 / 2 项指标」「设置运行周期后即可保存」。
    ⑥ 深色：右栏卡底与屏面底分得开，红/绿点都看得清，纯文字那颗「预览」仍读得出是按钮。
    ⑦ 窄屏 ≤1280：右栏落到表单**下面**且仍是**一块**卡（⛔ 变成三张）。
    ⚠️ 本批**未做**（用户列的第三阶段，单独一批）：指标槽位从输入框改成「清单项 + 选择器 + chips」；
    左栏去掉「全部/可用/缺模块」筛选（用户要的是"只留搜索 + 列表"）；
    组内那句「留空 = 报告里写「⚠️ 缺数据」」的 emoji 还没去掉。

374. 🆕 **报告屏第四轮：去 emoji / 左栏只留搜索 + 列表 / 主按钮阻断即禁用（2026-10-30，纯前端）**：
    结构检查 **215 条**（本轮 +3）；全量 27 份 / **1692** 条全绿；变异 **957**（本份 **133**，RI1~RI3 如期红）。
    ① 全屏**看不到表情图标**：原来「⚠️ 缺数据」「🟡 待确认」「🟢 已落库」「✅ 确认…」现在都是纯文字，
       关闭按钮是 `×`（⛔ 不是 `✕`）；状态一律靠圆点 / 颜色 / 字重表达。
    ② 左栏从上到下只有三样：搜索框、一行「N 份模板 …… 向导建报告」、模板卡片列表。
       ⛔ 再出现「全部 / 可用 / 缺模块」三个药丸，⛔ 整幅宽的「向导建报告」按钮。
    ③ 「向导建报告」是**淡色文字链**（不是按钮）：点得开，但不像主操作。
    ④ 没设周期时，底部「保存为定期计划」**是灰的**（点不动），旁边红字「设置运行周期后即可保存」；
       填上周期后按钮立刻变实心主色、可点。
    ⑤ 深色下同样：文字链可读、禁用态看得出是禁用（不是"颜色淡了点但像可点"）。
    ⑥ 窄屏 ≤1079：左栏在上，那行「N 份模板 / 向导建报告」不折行、不与列表重叠。

375. 🆕 **报告屏第五轮：绑定槽位 = 清单项 / 空态给动作 / 「缺数据 vs 写 0」做成段选（2026-10-30，纯前端）**：
    结构检查 **219 条**（本轮 +4）；全量 27 份 / **1696** 条全绿；变异 **961**（本份 **137**，RQ1~RQ4 如期红）。
    无头 Chrome 实测（light + dark，1512×950，已截图）：点「选择指标」→ 面板在这一行输入框下方 6px 打开
    （16 条候选、完全在视口内）→ 选一条 → 药丸出现、占位语变「再加一个」、行变实线、状态点变绿。
    ① 每行是**清单项**：一行里依次是「6px 状态点 · 槽位名 · 状态字 …… 选择指标（蓝色文字链）」，
       下面才是药丸盒，再下面是口径。应看到：**没有**左侧 180px 的粗体标签列（旧表单行的痕迹）。
    ② 空行的占位语是「未绑定 —— 点击选择指标」，⛔ 看不到「指标名或 id；多个用逗号分隔」。
    ③ 组头是段选：`标「缺数据」`（白底主色字）/ `写 0`（**灰的、带删除线、点不动**）。
       ⚠️ 2026-11-01（#371 第十一轮）右边那句「「写 0」不提供 —— …」已删；
       **同日第十二轮整组段选也删了**（连 `.rpt-policy` / `.rpt-seg*` 样式）——
       现在组头只有说明句。按新形状验，⛔ 别照着这句找。
       ⛔ 别把「写 0」点开：这是**刻意禁用**（与 `report/builder.py` 的 `GAP_PREFIX` 同一条口径）。
    ④ 悬停一行：只有**底色变浅灰**，描边**不变蓝**（描边一蓝就像"可拖放的空投区"）。
    ⑤ 深色：药丸字读得出、状态点绿/黄/红三档都看得清、段选选中的那一档与底分得开。
    ⑥ 灯：绑了 1 个指标 → 点绿 + 「已识别」；手打一个字典里没有的名字 → 点红 + 「字典里没有这个名字」；
       字典没读到时 → 点黄 + 「未核对（字典未读到）」（三档⛔ 同色）。
    ⚠️ 未验：窄屏 ≤1280 下这一组落到下面的样子（右栏那次批测过，这一轮换了行结构，值得再看一眼）。

376. 🆕 **报告屏第六轮：右栏「还差什么」可点定位 + 草稿恢复只记改过的东西（2026-10-30，纯前端）**：
    结构检查 **226 条**（本轮 +7）；全量 27 份 / **1703** 条全绿；变异 **970**（本份 **146**，RN1~RN3 / RO1~RO2 / RH1~RH4 如期红）。
    无头 Chrome 实测（light + dark，1512×950，已截图）：点右栏「运行周期」→ ② 组展开、滚动 0→330、整组亮一圈
    1.6s 后自动灭；新会话开屏 **localStorage 里没有任何 `report-draft` 键**，只点开「运行周期」不改值仍然没有，
    真改一个值才出现 `octoever.report-draft.v2.default.admin`；刷新回来标签行出现「已恢复上次没保存的填写」且计划名回填，零 `pageerror`。
    ① 右栏「还没通过」的行整行可点（悬停有浅底、右侧一个 `›`、鼠标是手型）；**通过的行**（如「模板结构 正常」）
       悬停**没有**底色、**没有**箭头、鼠标是普通箭头 —— 一行可点、点了没反应比不可点更像坏了。
    ② 点「运行周期」/「绑定指标」/「收件人」应滚到**对应的那一组**并亮 1.6s；换了顺序也对得上
       （锚点是 `data-g`，⛔ 不是第几个）。
    ③ 深色：那圈闪光在深底上**看得见**（浅色下已验证；深色只按同色系推算过）。
    ④ 草稿：开屏不动 → 什么都不写；刷新后标签行**不该**出现「已恢复上次没保存的填写」。
       改了值再刷新 → 出现；换一份模板 / 打开另一条计划再刷新 → 恢复的是**新的这一份**（⛔ 张冠李戴）。
    ⑤ 窄屏 ≤1280：右栏折到表单下方时，点行是否仍滚到正确位置（滚的是 `.rpt-pane`，值得再瞄一眼）。
    ⚠️ 未验：深色闪光圈、窄屏定位、`已恢复` 标签在深色下的对比度（截图里读得清但没逐档量）。

377. 🆕 **报告屏第七轮：② 组改成「运行设置汇总卡」（四行 + 行内展开，2026-10-30，纯前端）**：
    结构检查 **231 条**（本轮 +5）；全量 27 份 / **1708** 条全绿；变异 **973**（本份 **149**，RL1~RL3 如期红）。
    无头 Chrome 实测（light / dark / hover，1512×950，已截图）：右栏点「运行周期」→ 组展开 + 该行展开 + 整组亮
    1.6s；再点「收件人」→ 只有那一行开（一次一行）；填 `0 8 * * 1` 后该行摘要立刻变成 `0 8 * * 1`；零 `pageerror`。
    ① ② 组的标题是「**运行设置**」，点开后是**四行**：计划名称 / 运行周期 / 收件人 / 呈现与提醒，
       每行右侧一句「现在是什么」（未填 / 未设置 —— 设了才能保存 / 未添加 —— 只发给自己 /
       视觉跟随模板 · 封面跟随模板 · 失败通知）。⛔ 不该再看到六个字段平铺。
    ② 点任意一行头：只有那一行展开，其它行收起；行头的 `▾` 在收起时**朝右**、展开时朝下。
    ③ 「呈现与提醒」展开后三个控件都在：视觉风格 / 封面与页码 / 失败时通知（勾选 + 那句「发给创建者」）。
    ④ 悬停行头：底色**一眼可见**地变浅蓝灰（不是完全没反应）；深色下同样看得出。
    ⑤ 深色：四行摘要读得清，展开段与行头之间有分界线（不是糊成一片）。
    ⑥ 窄屏 ≤1280：右栏折到下方后，点「运行周期」是否仍滚到该行并展开。
    ⚠️ 未验：窄屏折栏后的定位与展开、键盘 Tab 到行头再回车的行为（行头是 `<button>`，理论上可开）、
    「一次只开一行」在**触屏**上的手感。⛔ 没写成已验。

378. 🆕 **报告屏第八轮：组标题序号点 + 完成度药丸（2026-10-30，纯前端）**：
    结构检查 **234 条**（本轮 +3）；全量 27 份 / **1711** 条全绿；变异 **976**（本份 **152**，RR1~RR3 如期红）。
    无头 Chrome 实测（light / dark，1512×950，已截图）：初始四组分别是 ①`idle` ②**`warn`** ③`done` ④`idle`；
    填 `0 8 * * 1` 后 ② 立刻变 `done`，右栏同刻从「还不能保存」翻成「可以保存」；零 `pageerror`。
    ① ①的序号点是**蓝底蓝字**（可选项未完成也不算故障），摘要药丸灰边灰字「0/2 已绑定」。
    ② ②没填周期时序号点是**橙底橙字**、药丸也是橙字橙边（这是真会拦保存的那一项）；填上立刻变绿。
    ③ ③结构合法时是**绿底绿字** + 绿色药丸「出厂结构」；把某章标题清空应变成橙「待修」。⚠️ 这一支没点过。
    ④ ④没选文风仍**是灰的/蓝的**（"不用文风"是合法选择）—— ⛔ 别把三档画成红黄绿交通灯。
    ⑤ 深色下三档都读得出，药丸边框不糊、字不压底。
    ⚠️ 未验：③ 的「待修」橙色档（要先把某章标题清空）、窄屏下的挤占（标题 + 药丸一行放不放得下）、
    以及**药丸在超长摘要**时的省略号（`white-space:nowrap` + `text-overflow:ellipsis`）。

380. 🆕 **审计详情弹窗拆成组件（2026-10-30，纯前端）**：
    结构检查 **235 条**；全量 27 份 / **1712** 条全绿；变异 **153/153**（本份 153，零新增）。
    无头 Chrome 实测（1512×950，light / dark，已截图）：从「运行记录」点一行后弹窗打开，
    标题行「部分缺数据 · 审计详情 · #id · 时间 · ×」、五个 Tab（概要/章节与槽位/缺口与告警/叙述调用/生效结构）
    都在，默认「概要」的字段表、统计汇总四行、合规清单五行、产物下载、底部「全只读」提示全部渲染；
    浅深两色下卡面与遮罩都分得开；零 `pageerror`。
    ⚠️ 未验：① 五个 Tab **点开后的内容**（只验了默认页与 Tab 名存在）；②「复制 spec JSON」
    （`writeClipboard` 在 `http://<内网IP>:8000` 这种非安全上下文才会走 `execCommand` 那条路，
    本机是 `localhost` ⇒ 走的是现代 API，**那条兜底今天没被真正跑到**）；③ `openAuditById`
    的两处入口（生成面板的「审计详情」按钮、`#run_id` 链接）没点。

381. 🆕 **左栏「搜索框 + 向导建报告」同高同宽（2026-10-30，用户提出）**：
    结构检查 **245 条**；全量 27 份 / **1722** 条全绿；全量变异 **988**（本份 **164**，SR1~SR11 如期红）。
    无头 Chrome 实测（1512×950，light / dark，已截图）：搜索框与「向导建报告」**各 318×45**，
    按钮顶边 = 搜索框底边 + 6px 间距（149 → 200），「6 份模板」退成按钮下那行淡字；零 `pageerror`。
    ⚠️ 未验：① 「向导建报告」按钮**点下去**打开向导（只验了渲染，没点）；
    ② 非本机浏览器上的高度一致性（写死 45px 正是为了规避 `<input>`/`<button>` 行盒差异，
    但只在 macOS Chrome 上量过）；
    ③ 深色模式下按钮底与输入框底**略不同档**（按钮走 `.tk-btn` 的 `--c-surface`），
    观感上是否要抹平待确认；
    ④ 「向导建报告」的 **hover 态**（`.tk-btn:hover` 会把描边转主色）没点过；
    ⑤ 描边一致性只在本机 Chrome 上比过计算值（两边现在都是 `color(srgb 0.795137 0.811765 0.841726)`）。
    ⑥ 🆕 同批「两块文字字体再大点」：两处字号 13 → **15px**（共用 `--rpt-rail-fs`），
    实测 `searchFs` / `btnFs` / 变量三处均 15px，两件仍 **318×45**（top 149 / 200）；
    light / dark 截图已看，深色下按钮字仍实白、未糊。
    ⚠️ 仍未验：15px 是否让 placeholder「搜索模板（名称 / 用途）」在更窄的屏（如 1280）下被截断 ——
    本机只在 1512 宽量过；也未试过浏览器最小字号设置（Chrome 默认最小 12px 不影响，但用户可调大）。
    ⑦ 🆕 **模板小卡片加高 + 字号放大（2026-10-31，用户提出）**：`.rpt-item` 56 → **77px**
    （padding 10/12 → 12/14、min-height 56 → 72），标题 **18px / 700**（原 13px/600），
    元信息 **16px**（原 12px）；点/角标/箭头同步收一档。结构检查 **247 条** · 全量 27 份 / **1724** 条 ·
    变异 **990**（本份 **166**）。无头 Chrome 实测（1512×950，light / dark，已截图）：
    卡片 318×**77**、标题 `18px/700/23.4px`、元信息 `16px/400/21.6px`，六张卡 top 276 / 359 / 442，
    两行都**没有**溢出省略号，零 `pageerror`。
    ⚠️ 未验：① 1280 宽下「案件类型结构分析」这类长名是否开始省略（本机仅 1512）；
    ② 卡片长高后六份模板的滚动位置变化是否顺手（列表现在底部有滚动）；
    ③ 用户的自定义模板带「自定义」角标那一行在 18px 标题下是否还协调（本机库里没有自定义模板，
    `.rpt-item-badge` 实测为 `null`，那条路径**没渲染过**）。
    ⑧ 🆕 **页头 tab 字号 + 计数药丸（2026-10-31，用户提出）**：三 tab 13 → 16 → **18px**（与搜索框同引
    `--rpt-fs`，变量从 `.rpt-rail` 提到**页根 `.rpt-view`**，旧名 `--rpt-rail-fs` 已删；
    ⚠️ 先挂在 `.rpt-shell` 是错的 —— `.rpt-tabs` 在 shell 外面，tab 继承不到、退回 body 的 16px）；
    「模板库」「计划」后面挂实心药丸计数（运行记录不挂，且**数字为 0 时整颗不出现**）。
    三个标签之间 `gap` 16 → **28px**（用户：「这三块间距再大点」）。
    结构检查 **250 条** · 全量 27 份 / **1727** 条 · 变异 **995**（本份 **171**）。
    无头 Chrome 实测（1512×950，light / dark，已截图）：三 tab 均 `18px`、搜索框 `18px`、
    `--rpt-fs`=18px；三块之间各 **28px**；只剩「模板库」一颗药丸（`6`，20×20、字 12px、圆角 999px），零 `pageerror`。
    ⚠️ 未验：① **计划数非 0** 的情形 —— 本机「计划 0」那颗药丸现在根本不出现，只验过模板库的 `6`，
    两位/三位数是否挤歪没量过；
    ② 药丸在深色下的对比度（`--c-surface-alt` 底 + `--c-text-muted` 字）观感是否够；
    ③ 切到「计划」「运行记录」时 tab 的下划线位置与更宽的字是否仍对齐（只截了模板库）；
    ④ 「刷新」按钮与变宽后的三个 tab 在同一行是否会在 1280 宽下换行（本机仅 1512）。
    ⑨ 🆕 **模板头成卡片 + 信息排 + 删两块（2026-10-31，用户提出）**：`.rpt-tplcard` 收进
    标题 / 标签 / 说明 / 信息排（结构·版式·默认周期·计划·最近使用）/ 底部「另存一份可改的副本」；
    「章节」折叠、「另存」那一行按钮、「出厂模板只读」那句说明已删。结构检查 **257 条** ·
    全量 27 份 / **1734** 条 · 变异 **999**（本份 **175**）。无头 Chrome 实测（1512×950，light / dark，已截图）：
    卡片 1026×**213**、白底 `rgb(255,255,255)`、12px 圆角、无横向溢出；信息排五项文案如上，
    「计划 0 条」「最近使用 还没有计划用过」；零 `pageerror`。
    ⚠️ 未验：① **自定义模板**那一支（`cur.editable`）—— 卡底动作区只渲染「存进模板 / 删除」，
    本机库里没有自定义模板，**没渲染过**；② **有计划且跑过**时「最近使用」的实际值（本机 0 条计划）；
    ③ 1280 / 窄屏下信息排的换行观感；④ 点「另存一份可改的副本」展开内联命名单（只验了渲染，没点）；
    ⑤ 深色下白卡与编辑器底的**分界**是否够（截图看有描边，但这是 `--c-border-light`，比浅色更暗一档才看清）。
    ⑩ 🆕 **标题字号 + 标签紧跟标题 + 信息排放卡片右下角 + 删「收起」（2026-10-31，用户提出，连改两轮）**：
    `.rpt-tpl-title` 20 → **24px**（左栏行名 18px，判据改成**从两处抠像素再比**）；
    `.rpt-edhead-main` 由 `column` 改 `row`（docx / v1.1.0 / 3 章 / 商务（深蓝）/ 出厂模板（只读）**紧跟**标题）；
    信息排（结构·版式·默认周期·计划·最近使用）最终落在 `.rpt-tplcard-foot`（卡片最后一行、靠右，
    左边是「另存一份可改的副本」）；「收起」按钮与 `closeEditor()` 已删。
    结构检查 **260 条** · 全量 27 份 / **1737** 条 · 变异 **1006**（本份 **182**）。
    无头 Chrome 实测（1512×950，light / dark，已截图）：标题 `24px/700` vs 左栏 `18px`；标签与标题同一行
    （垂直中心差 < 4px）；底部行顶 259，信息排右端 **1456**（卡片右 1473 − 内边距）与左侧链接同行；零 `pageerror`。
    ⚠️ 未验：① **1280 / 1100 宽**下这版布局：标签是否整组换到下一行、信息排是否在底部行里换行 ——
    只在 1512 量过（上一版曾量过 1280，但 `max-width:68%` 已随挪位删掉，那个数**不再适用于现在**）；
    ② 信息排五项在**自定义模板**（`最近使用` 是真时间、`结构` 显示"可编辑"）时的宽度
    —— 本机库里没有自定义模板，那条路径没渲染过（默认那五项的宽度是当前最短的一种）；
    ③ `.rpt-tplfoot` 里点开「另存一份可改的副本」后，内联命名单与右侧信息排**同一行**是否挤（没点开过）；
    ④ 删掉「收起」之后，**从右栏退回空白态**这条路没有了（用户明确说不需要）：没验过"选中后想清掉选择"
    是否有别的替代动作，也没验过 `pickTemplate` 的 `draftClear()` 在频繁换模板时的实际手感。
    ⑪ 🆕 **四组编辑卡片与底部按钮带分成两个区域（2026-10-31 第二轮，用户两次提出同一问题）**：
    第一版（`.rpt-editor-main` 垫 `padding-bottom` 12px）**被用户驳回**——那 20px 只在**滚到底**时存在。
    真因：操作条是 `position:sticky`，**sticky 是盖在滚动内容上的**（Playwright 在 scrollTop 0/120/240
    取按钮带正上方 2px，命中的分别是 `rpt-gbody` / `rpt-ghead` / `rpt-in`，全是卡片正文）。
    ⇒ 改形状：右栏 `.rpt-pane` 不再自己滚，编辑器里新开 `.rpt-editor-scroll` 滚表单两栏，
       **操作条是它的兄弟、留在外面**（去掉 `sticky`，`margin-top` 24px）；向导自己滚。
    实测（1512×950，浅/深截图均已看）：scrollTop 0/200/400/滚到底四处 `bar.top - scroll.bottom`
    **恒为 24px**，按钮带正上方命中 `.rpt-editor`（空白）· `cardUnderBar=false`；滚到底最后一张卡底
    → 操作条顶 = **32px**。
    结构检查 **260 条** · 全量 27 份 / **1737** 条 · 变异 **1006**（本份 **182**）。
    ⚠️ 未验：① 只展开**一组**（内容恰好一屏左右）时的观感——本机只能构造"全收起 / 全展开"两种；
    ② **≤1280px** 窄屏（`.rpt-editor-cols` 折成一列、辅栏落到表单下面）时这段间隙与滚动手感；
    ③ 滚到底的"橡皮筋"回弹（macOS 触控板）时操作条是否仍纹丝不动（无头的 Chromium 测不到回弹）。
    ⑫ 🆕 **右栏拆成多张只读卡（2026-10-31 第三轮，用户提出）**：「右侧的卡片，应该也有多个。
    分别是模版结构、配置摘要。如果有下次运行时间，需要也列出来」—— 第三轮"合并成一块"被推翻。
    ①「模板结构」：来源 · N 章 · M 个槽位 + **逐章**（章名 + 槽位数）+ 药丸 正常/待修；
    ②「配置摘要」：可以保存/还不能保存 + 绑定指标 / 运行周期 / 收件人 + 计划名称 / 口味 / 呈现；
    ③「下次运行」：`v-if="asideNextShow"`（有周期或正在编辑一条计划），新计划不设周期时**不出空卡**。
    实测（1512×950，浅/深截图已看）：新计划=两张卡；周期填 `0 9 * * 1` ⇒ 第三张出现，文案
    「保存后按「0 9 * * 1」由服务端计算」（⛔ 前端不推日期）。
    结构检查 **263 条** · 全量 27 份 / **1740** 条 · 变异 **1009**（本份 **185**）。
    ③ 已被下一轮（⑬）按原型取代。
    ⑬ 🆕 **右栏按原型重写为两张卡（2026-10-31 第四轮，用户提出）**：「卡片还需要优化，你可以参考这块
    代码啊，我都写好了都」+ `docs/报告模块配置页优化原型/` —— 第三轮的三张卡被原型的**两张卡**取代。
    ①「模板结构」：卡头 meta（出厂 · 不可编辑）+ 小字「每章消费的槽位，绑定后才会填数」+
    **逐章编号 01/02/03** + 每章把槽位画成**芯片**（`bound` 转绿；无槽位的章写「无需指标 · 文字章节」虚线芯片）；
    ②「配置摘要」：五行（模板 / 指标 / 周期 / 产物 / 文风）+ 卡内「下次运行」块 + 一句警示条
    （挡保存的琥珀 / 指标没绑满琥珀 / 全齐转绿）；没配好的行**整行可点** → 中栏展开滚过去亮 1.6s。
    实测（1512×950，浅/深截图已看）：两张卡都在、宽 336px；三章 01/02/03；结论章只有虚线芯片；
    五行摘要与下次运行文案齐全；警示「设置运行周期后即可保存」（深色 9.58:1）；
    点「指标」行 ⇒ `.rpt-group.flash` 1 颗、1.7s 后归零；控制台零报错。
    结构检查 **264 条** · 全量 27 份 / **1741** 条 · 变异 **1010**（本份 **186**）。
    ⚠️ 未验：① **没有任何一条计划真的绑了指标** ⇒ 绿色芯片只量到 CSS（注入 `bound` 后浅色走
    `--c-success-text`、深色 `#6EE7B7`），`isSlotBound` 命中真数据那一步没验；
    ② 「警示条转绿」第三档（槽位全齐 + 有周期）没在真数据上出现过；
    ③ **编辑一条已有计划**时「下次运行」读 `next_fire_at` 原文这条路径（本机没有带周期的计划）；
    ④ 章数很多（>8 章）时模板结构卡会不会把配置摘要顶出首屏；
    ⑤ ≤1280px 窄屏下两张卡折成一列时的观感。
    🔴 **实测到一个真缺口**：1512×950 下 `.rpt-aside` 高 **601px**、`.rpt-editor-scroll` 可视高
    **525px** ⇒ 默认状态下「下次运行」下半截与整条警示条**在折叠线以下**，要滚 76px 才看得到
    （滚到底 `warn.bottom 826 ≤ scroll.bottom 843` ⇒ 能看到，不是被裁死）。两条候选改法：
    ① `.rpt-editor-cols` 改成定高 flex 行、两栏各自滚（辅栏 `max-height:100%;overflow-y:auto`）——
       但 `checks` 里 `.rpt-editor-scroll{overflow-y:auto}` 这条与它的变异要一起重写；
    ② 压缩右栏竖向节奏约 76px（行 padding 7→5、卡 padding 14→12、章间距 9→7）。
    ⑭ 🆕 **四组卡补「图标 + 一句说明」（2026-10-31 第五轮，用户提出）**：「其他的模块呢，比如编辑的
    卡片，你都可以看看啊……你都可以学习过来」—— 按原型 `card sec` 的 `secicon` / `secdesc`：
    组头序号后一枚 18px 细线图标（database / history / nodes / report，`--c-text-muted`），
    每组第一行一句 12px 说明；③ 原来折在 `<details>说明</details>` 里的那句改成直接铺开。
    实测（1512×950，浅/深截图已看）：四组图标距序号 8px / 距标题 4px；说明 12px，
    深色 `rgb(148,153,166)`；控制台零报错。
    结构检查 **266 条** · 全量 27 份 / **1743** 条 · 变异 **1012**（本份 **188**）。
    ⚠️ 未验：① 说明与正文**右缩进 32px**（原型 `secbody` 的写法）没做 —— 本屏正文宽，
    缩进会把 ② 的四行汇总卡压窄，要不要缩进需要看一次实屏再定；
    ② ②「运行设置」照原型重排（一张卡 + 周期药丸 + 下次运行条 + 收件人头像行）**没做**，
    那是下一轮，要动多条断言与变异；③ 四组图标在 1280 窄屏、单列时的观感未看。
    ⚠️ 本条前半（「序号 + 18px 图标」两个元素并排）已被 ⑮ **取代** —— 现在没有序号了。
    ⑮ 🆕 **编辑卡 2/3 · 右栏 1/3、序号换成图标方块（2026-10-31 第六轮，用户提出）**：「编辑卡大概
    只需要占据上方数据概览报告的2/3吧，还1/3的区域都给到最右边的模版结构卡片啊 / 另外现在编辑卡的
    svg 太丑了，不需要序号，直接 svg 外围弄个色块，相当于序号替换为 svg」：
    · 栅格 `.rpt-editor-cols`：写死 `336px` → `minmax(0,2fr) minmax(0,1fr)`；
    · ①②③④ 删除，同一位置换成 `.rpt-gicon`（26×26、`--c-accent-light` 底 + `--c-accent` 图标），
      `.done / .warn` 状态色不变；屏上写「③」的文案改成「模板结构」。
    实测（1512×950，面板 1058 宽）：主栏 **676** / 右栏 **338** = 0.67 : 0.33；图标 26×26，
    浅色 `rgb(238,241,254)` 底 / `rgb(69,96,221)` 图标，深色 `rgb(30,36,64)` / `rgb(147,165,251)`；
    组头里**没有**数字；浅/深截图已看，控制台零报错。
    结构检查 **266 条** · 全量 27 份 / **1743** 条 · 变异 **1014**（本份 **190**，全量 190/190 如期红）。
    · **同批删掉右栏底部那条警示**（用户：「多了一块啊，最下面的去掉，只留下：下次运行 /
      设置运行周期后自动运行」）：`.rpt-railwarn` 说的三句话底栏 `.rpt-precheck` 逐字都有，
      「设置运行周期后即可保存」一屏出现两次。模板 / `railWarn` / `asideNote` / CSS 三段全删，
      判据反着钉（`!/rpt-railwarn/` + 底栏必须有 `precheck.warn`，变异 `RG2` 改成"加回去"）。
    实测（重跑）：右栏 **601 → 557px**，滚动视口仍是 525px ⇒「下次运行」条**底边差 ~32px**
    在首屏外（文字能看见，边框被裁）。要看全仍需往下滚一点。
    ⚠️ **仍未解决**：剩下的 32px 建议直接压竖间距（卡片内边距 / 五行行距各收 1~2px），
    ⛔ 不建议给右栏单独上滚动条。
    ⑯ 🆕🔴 **自由生成（不选模板）端到端 — 一次都没在真服务上跑过（2026-10-31）**：
    · 已落：`src/octoever/report/free_plan.py`（规划提示词 / 解析 / 逐条校验 / 装配 `ReportSpec`）、
      `POST /reports/free`（`preview=true` 只回规划树，`false` 复用 `generate_report`，
      `trigger="free"`、`custom=True`）、`components/ReportFreeDrawer.vue` + 两个入口；
      结构检查 **277 条**（本批 +4，另四条新判据各配一条变异）、变异 **199**（+4，如期红）。
      **同日第二批**：规划树可**删章/删槽位** +「恢复规划」（`planOrig` 原件深拷贝）；
      出件时才把改过的那份送回（`body(true)`），后端收 `plan` 就跳过规划器、按同一套校验重跑；
      Esc 只在打开时挂、卸载时摘；章删空 ⇒ 出件键灰并说原因。
    · 🔴🔴 **状态：`/api/v1/reports/free` 是新后端，跑着的 :8000 还是旧进程** ⇒ 规划与出件
      **两条路都还没在真服务上跑过一次**，界面点「先看规划」现在只会拿到 404。
      待办 = 重启 :8000 后按下面五步验：
      ① 抽屉能开能关（遮罩点击 / Esc / 出件中关不掉）；
      ② 「先看规划」→ 规划树显示章数与槽位数，模型编的指标进「已去掉」那行；
      ③ **删一章 + 删一个槽位** → 点「恢复规划」应回到原件；再删一次后直接出件，
         成件的报告里**确实没有**那两处（这是"送回去的是改过的那份"的唯一真凭据）；
      ④ 「按这个规划出报告」→ 回执带文件名，去「文件」屏能找到，`report_runs` 里有 `trigger=free`；
      ⑤ 深色下抽屉底/文字/药丸/删除键四档可辨（删除键默认 **.55 透明度**，悬停变红）。
    · 🆕 2026-11-01（用户：「自由生成的抽屉页，在现有宽度的基础上再加上1/2」）：
      抽屉宽 **460 → 690px**（`.rpt-fg{width:min(690px,100%)}`，窄屏仍由 `100%` 兜住）。
      判据 +1（`FW1` 变异钉住 690）。**验**：宽屏下抽屉右缘距窗口约 1/4 屏宽、
      内容不贴边、也没有右侧死白（宽度来自**这一栏**，不是给区块加 `max-width`）；
      把窗口拖到 <700px 宽时应变成整屏，输入框与日期行不溢出。
    · ⚠️ 未做：`/reports/free` 未加 `require_permission("query")`（与 `/generate` 同档，
      只靠模块闸 + 登录）；⚠️ 后端纯函数有单测（`tests/test_report_free_plan.py`，16 条），
      但**没有**接 `scripts/mutate.py` 那套变异。
    · 实测（旧服务）：两个入口都在、抽屉能开；右栏压到 **523px** ≤ 视口 525px，
      「下次运行」整块在首屏内。
    · ✅ **2026-10-31 卡片头改版（已实测，浅/深两套都看过截图）**：标题 **26px**、
      描述 **15px**、介绍块上下留白加大（卡片高 163 → 183 → 把规格挪上来后 **212px**）；
      卡片右端「自由生成」**去掉填充色**（计算样式 `background: rgba(0,0,0,0)` 两种主题都是）；
      规格那排从右下角挪到**描述下面**，`·` 分隔（`结构 出厂结构（不可编辑） · 版式 …`）；
      底部只剩「另存一份可改的副本」。⚠️ 仍未验：窄屏 <1080px 下这排会不会挤出横向滚动、
      以及很长模板名 + 五个规格项同时在时是否换行整齐。

455. 🆕 **三个结果集运算工具进目录**（2026-11-08，`dataset_join/filter/aggregate`；
     设计稿 §3 / 批 1）。🔴 **改了 `.py` ⇒ 需要重启 :8000**。
     · 机器已验：`tests/test_agent_datasets.py` **20 passed**、变异 **3/3 红**；
       连带 `test_agent_tools / file_export / api / config_api / mcp_ext_degrade`
       **197 passed**（目标文件，⛔ 不是全量）。前端只动了
       `lib/tool-labels.js` 的纯装饰表 ⇒ **不需要**重建 dist。
     ⇒ 要看（重启后，真模型跑一次带两次 `sql_query` 的对话）：
       ① 左栏「内部能力包」的「数据查询」组里出现三条：**关联两份结果 / 筛选结果 /
          汇总结果**（⛔ 不能显示成裸 id）；勾掉一条 ⇒ 模型那一轮拿不到它；
       ② 让模型「把刚才两次查询按案件号接起来，再按地区求和」⇒ 步骤条上两类标签
          按上表出中文，结果里回一句新的结果编号 `q3`，且 `q3` 能继续被下一步用；
       ③ 0 行的场景（条件写得很严）⇒ 回复说的是「0 行 / 确实是 0 行」，
          ⛔ 不能出现「没有结果编号」这类把"真没数据"说成"编号写错"的话。
     ⚠️ 下面这件事**只能等真跑**：模型会不会滥用（一条 SQL 能查的也来调 `dataset_*`）。

456. 🆕 **`run_python` 代码执行（2026-11-08，批 4；后端 + 超管页 + 批准卡）**：
     设计稿 `docs/agent-compute-sandbox-design.md` §4.10。🔴 **改了 `.py` ⇒ 需要重启 :8000**。
     · 机器已验：`tests/test_agent_run_python.py` **13 passed**、变异 `RP-1~RP-6` **6/6 红**；
       受影响 12 份文件 **414 passed**（目标文件，⛔ 不是全量）；前端结构检查全绿、
       `agent-dist` 已重建（含批 1 的 `dataset_*` 标签）。
     ⇒ 要看（重启 + `docker compose up -d sandbox` 之后）：
       ① 超管 `/user?tab=spaces` 空间列表多一列「代码执行」：编辑态是勾选框，保存后徽章
          变「已开通」；**只改名字**保存 ⇒ 开关不被顺手关掉（`None` = 不动）；
          （⚠️ 原先落在孤儿页 `spaces.html`，2026-11-08 搬进本 tab 并删页 —— 见 458 条）
       ② 新空间默认「未开通」；Agent 左栏「内部能力包」里**仍**能看到「执行代码」
          （平台恒定清单），但它只影响"停用"，**勾上也不会装配** —— 真正开通只在超管页；
       ③ 开通后真跑一句「用刚才 q1 的结果算个比率，输出成 csv」⇒ 批准卡展开 args
          能看到**代码原文**（通用卡，没有单独截前 2000 字）；按钮提示是「不可撤销」
          那一档；批准后步骤条标签「执行代码」；回复有 stdout + 「已作为文件放进本次
          对话」；「文件」板块能找到 `result.csv` 并预览；
       ④ 不批准 ⇒ 回复说没有执行、没有文件；
       ⑤ 把 `agent_run_python_daily_limit` 调成 1（热设置）后连续两次 ⇒ 第二次回
          「今天的代码执行次数已用完（1/1）」，且**不再出第二张批准卡**；
       ⑥ 沙箱没起（compose 里没有 `sandbox`）⇒ 批准后回「沙箱没有启动」，
          ⛔ 不能说成执行成功；沙箱正忙 ⇒ 「正忙 / 没有执行 / 不要反复重试」；
       ⑦ 深色模式：超管页 `badge-ok` / `badge-muted` 两档可辨；
          「执行代码」标签在步骤条与 TracePanel 上不显示成裸 id。
     ⚠️ 下面三件**只能等真跑**：模型会不会把 SQL 能干的活写成 Python；产物文件在
       附件桶里的 TTL / 体积（单文件上限 20MB、最多 10 个）；批准卡里长代码的可读性。

457. 🆕 **`run_subagent` 子智能体（2026-11-08，批 5；顺序版）**：
     设计稿 `docs/agent-compute-sandbox-design.md` §5.4。🔴 **改了 `.py` ⇒ 需要重启 :8000**。
     · 机器已验：`tests/test_agent_subagent.py` **18 passed**、变异 `SUB-1~SUB-10` **10/10 红**；
       受影响 44 份文件 **1326 passed**（目标文件，⛔ 不是全量）；前端结构检查全绿、
       `agent-dist` 已重建（只多了 `run_subagent` 的中文名，⚠️ 未单独目验）。
     ⇒ 要看（重启后，真模型跑一次需要"先翻几轮再回来"的问题）：
       ① 步骤条 / 过程卡上出现「**派个子智能体**」（⛔ 不能是裸 id）；
          TracePanel 里那是一行 `run_subagent` 调用，`summary` 是**摘要**而不是子对话；
       ② 子智能体中途被预算截断 ⇒ 父层拿到的是**结论**，⛔ 不能只给半截话；
          🆕 **两条失败路径都有收口轮**（`loop._closing_turn`）：轮次用尽**或时间用尽** ⇒
          补一次不带工具的调用，只让它把已查到的写成结论。
          🔴 第二次真跑订正过两件事：① 收口轮以前只接「轮次用尽」，而真跑里
          **90 秒先到**（5 轮就吃掉 90 秒）；② 闸门以前是「正文为空」，可超时交出的
          `answer` 是**调了工具那一轮的开场白**（「最后核实各表记录数」），非空 ⇒ 闸门不开。
          现在看的是「有没有走到最终答案轮」。
          ⇒ 要看：时间用尽那一档，父层回复里也应带上子智能体的**结论正文**；
          摘要前缀是「它**中途结束**」（有结论）而不是「没有得出结论」；
          触顶那一档仍带「已达到最大工具调用轮次（N 轮）」。
          ⛔ 回传里**不该**出现「本轮没有可用的外部工具 / 没有挂上任何能力包」
          ——那句对子运行是假话，已删；
          🆕 默认 **8 轮 / 300 秒**（可在平台配置改；120 秒只够两三轮 —— 一个口径 =
          查指标字典 + 看表结构 + 试查）；
          收口轮另给 ~25 秒（外层超时 340 = 300 + 25 + 余量，⛔ 别把外层调到 325 以下）；
          🆕 递归 **2 层**（父 → 子 → 孙）：子运行还能再派一层，孙那一层不能再派；

       ③ 摘要超 2000 字 ⇒ 带「…（摘要已截断到 2000 字）」；
       ④ 派发时点「暂停」/「终止」⇒ **子智能体一起停**（父任务暂停后不应再有它的 token 计费）；
       ⑤ 同一空间当天派满 `agent_subagent_daily_limit`（默认 20）后 ⇒ 模型回
          「今天派发子智能体的次数已用完（20/20）」，⛔ 不弹审批卡；
       ⑥ 左栏「内部能力包」的「系统」组里有「派个子智能体」；勾掉 ⇒ 真的一轮里拿不到
          （与 `run_python` 的"勾了没用"不同，它默认装）；
       ⑦ 深色模式：上面这些标签/摘要行在 TracePanel 上对比度可辨。
       🆕 ⑧ **用户中心 › 平台配置 › 智能调度**：`agent_subagent_daily_limit` /
          `agent_tool_run_subagent_timeout` / `agent_subagent_max_iters`（默认 8）/
          `agent_subagent_max_seconds`（默认 120）**四行**都应该有输入框（前两行原为只读纯文本）；
          改完保存 → 徽章仍是「热生效」、**不需要重启**；改回默认有「恢复默认」。
          🔴 改成「轮次 10 / 秒数 90 / 外层 110」这种**只加轮次**的组合不该被拦，
          但要**自己知道那是空旋钮**（秒数先耗尽）—— 界面 desc 已写明"须成对调"。
          ⚠️ 同页那些 hot 但**只读**的行（沙箱 socket / 排队档）
          现在会多出一句灰字「读点在调用时…但本页未开放修改」—— 这是新加的，
          要确认它没把整屏撑得太高、深色下也读得清。
       🆕 ⑨ **子运行进度行（同日，事件契约 5 → 6）**：派发之后、子运行跑完之前，
          父层那一行「派个子智能体」后面应**逐档变化**：
          「第 1 轮」→「第 1 轮 · 正在调 `sql_query`」→「完成 `sql_query`」
          →「第 2 轮」…（`ChatView` 的 `subagent_progress` / `.proc-head .sub`）。
          子运行结束后（`tool_result` 到达）这行**必须清空**，不能留在过程条上
          （否则刷新前后两处说法不一样：`restore()` 里没有这份进度）。
          ⚠️ 这是**唯一能证明"父层没死"的视觉信号** —— 它不动就等于没修。
          ⚠️ 深色模式下 11px muted 那档要确认读得清（`--c-text-muted`）。
          ⚠️ 子运行的正文/思考**不该**出现在父层流里（只转发三档；若看到子智能体的话
          混进父层回答，那就是转发闸门漏了，⛔ 不是"效果更好"）。
          ⚠️ 旧服务端（<6）或旧前端组合下：只是没有这行，**不是错误**。

       🆕 ⑩ **并行派发（同日，事件契约 6 → 7）**：先由超管在 **空间管理** 把该空间的
          「并行子智能体」列拨到「开通」（`PUT /admin/tenants/{id}` 的
          `subagents_parallel_on`）—— ⚠️ 这一列与相邻的「代码执行」**方向一致**
          （缺键 = 未开通），但开的是**资源面**不是执行面，别把它读成同一个开关。
          开通后模型才会看到 `run_subagents`；一对一的 `run_subagent` **不受影响**。
          ① 父层那一行（标签「同时派多个子智能体」）的进度文案应带**路号**：
             「子1 · 第 1 轮」→「子1 · 第 1 轮 · 正在调 `sql_query`」→「子2 · 第 2 轮」…
             ⚠️ 多路是**交错**更新的（最近一条覆盖显示），不是并排三行 —— 这是刻意
             （一行里塞 N 条进度会把过程卡撑成一片）。
          ② 子任务数超过 `agent_subagent_max_parallel`（默认 2）⇒ 模型收到
             「⛔ 一次最多派 2 个子智能体」并**一个都没派**（配额也没扣）。
          ③ 配额只剩 1 次时派 2 个 ⇒ 结果里**第 2 个**那段必须如实写「没有派发」。
          ④ 平台配置 › 智能调度 多两行输入框：`agent_subagent_max_parallel`（1~8）
             与 `agent_tool_run_subagents_timeout`；改完「热生效」、不用重启。
          ⑤ 深色模式：`.proc-head .sub` 那截 11px 文案（现在更长了）要确认不换行挤爆、
             对比度可辨。
          ⚠️ **并行是否真的并发**只能靠观感判：两个子任务的总耗时应该 ≈ 较慢那个，
             而不是两者相加。⛔ 别用"看起来快"当判据 —— 单测里那条用"同时在场峰值 = 2"钉死。

       🆕 ⑪ **后台派发（同日，`background: true`；`loop.py` / `tools.py` 都改了 ⇒
          🔴 必须重启 :8000）**：
          让模型用「后台」方式派子智能体（`run_subagents` 带 `background: true`）。
          ① **立刻返回**：过程条上应**马上**出现「✅ 已把 N 个子智能体放到后台运行…」，
             父层**继续往下走/直接作答**，⛔ 不会卡在那儿等子运行（卡住 = 后台分支没生效）。
          ② 那一行的进度文案（「子1 · 第 2 轮 · 正在调 `sql_query`」）在后台跑着时照常动；
             子运行交回结果时发一帧 `phase="done"` ⇒ **这一行的进度文案必须收掉**
             （留在那儿就一直显示「正在调 X」，是这次新加的收尾帧要管的事）。
          ③ **下一轮模型调用之前**，父层的系统提示词里会多出「【后台子任务回执】」一段
             （以 `#1` / `#2` 编号 + 任务名开头），内容被 `<untrusted_document>` 包着。
             ⇒ 观感判据：父层回答里**确实用上了**子任务的结果（不是"派了就当完事"）。
             🔴 回执是**追加到最后一条 system 的正文尾部**，⛔ 不是一条新消息
             （装机的 `langchain_anthropic` 对非连续多条 system 直接抛 `ValueError`）。
          ④ 父层**在子任务没跑完时就收尾** ⇒ 答案尾部会多一句
             「还有 N 个子任务没跑完，已取消」—— **这句话只能出现一次**
             （暂停恢复路径会再走一次 settle，重复 = 幂等破了）。
          ⑤ 派后台子任务时**日配额不够** ⇒ 和前台一样，扣不到的那几份**不派**并如实写；
             配额是在**派发之前**扣的，⛔ 不会"先跑了再记账"。
          ⑥ 成本：父任务的用量里**包含**被取消的子任务已经花掉的 token
             （成本页按 task id 汇总时能看出比前台多）；⛔ 别把"取消 = 不收费"当预期。
          ⚠️ 后台子任务是 depth=1，**可以再派一层**（孙辈 depth=2，2026-11-08 由 1 层放宽）；
             **第三层**才是护栏漏了。⛔ 别把正常的孙辈当成 bug。
          ⚠️ 后台与前台混用时，两个进度轴**共用同一行**交错显示（与 ⑩ 的 ①相同）；
             这是刻意的，⛔ 不要因为"挤"就拆成两行。
          ⚠️ 停机/重启场景：后台子运行 `store=None`，进程重启后**没人能捡回来**。
             此时父任务答案里那句「还有 N 个没跑完」是**唯一**的交代 —— 别当成噪声删掉。

       🆕 ⑫ **递归 2 层 + 300 秒预算（同日调参；零前端改动，`config.py` / `tools.py`
          改了 ⇒ 🔴 必须重启 :8000）**：
          ① 派一个"需要再拆一步"的子任务（例如「先弄清 A 口径，再分别核对 A 下两个
             子指标」）⇒ 子运行可能会再派一层。观感：过程条那一行的进度**继续动**
             （孙辈的进度帧也落在父屏同一行），且审计里出现**两条** `agent.run_subagent`
             （孙辈那条的 `父任务` 仍是同一个 task id）。
          ② 孙辈**不能再派**：若看到第三层派发（审计三条 / 模型收到"递归已到上限"），
             就是两道防线漏了（白名单滤除 + handler `>= 2`）。
          ③ 300 秒预算：一次口径类子任务应在 5 分钟左右内自己收尾；若 `agent_subagent`
             的审计行 `耗时` 贴着 **300000ms** 整、且摘要是收口轮的，说明 300 仍偏紧
             （界面在「平台配置 › 智能调度」可 hot 调，不用重启）。
          ④ ⚠️ **已知形态（未修）**：子运行晚派孙辈时，孙辈按平台 300 秒派发，而子运行
             自己剩余的时间可能更少 ⇒ 子运行先被自己的总超时掐断、孙辈被取消。
             症状是"孙辈跑了一半、父屏进度突然停在某一轮"。这是成本浪费，⛔ 不是 bug
             修复项（见设计稿 §5.2 调参段的「已知形态」）。

     🆕 ⑬ **效果评估 › 汇总「值对（多列不计）」+ 逐条「值对·多列」标签**
          （2026-11-14，⛔ 未在浏览器验；文件 `static/nl2sql-eval.html`）：
          ① 汇总行同时出现「值对（多列不计） xx%（n/m）」与「其中多列 K 条」；
             本列上线**之前**跑过的旧批次（`relaxed_match` 全 null）必须显示 **「—」**，
             ⛔ 不能显示 0% —— 那等于把"没判"说成"全错"。
          ② 逐条明细里 `result_match=false && relaxed_match=true` 的条目多一个
             蓝框小标签「值对·多列」；⛔ 不能和「未执行 / 截断」的标签长得一样，
             否则用户分不清"值对了但多一列"和"根本没跑出来"。
          ③ 深色主题下该标签可辨（用 `--primary` / `--primary-light`；某主题缺这两个
             变量 ⇒ 标签与底同色，**静默消失**）。

     🆕 ⑭ **表关系图谱：语义关联叠加 + 语义分类着色 + 点表看列（2026-11-14，⛔ 未在浏览器验；
         前端 `static/js/app.js` 的 `ERModal` / `app.css`；后端新增 `GET /semantic/table-groups`
         —— `semantic/groups.py` + `api/routes_semantic.py` ⇒ 🔴 **需重启 :8000**）** ——
         图谱现在有**两种线**：实线=数据库真实外键，虚线=语义层「表关联」那 24 条
         （`GET /api/v1/semantic`）。判据：
          ① 打开图谱，标题下出现图例「— — 数据库外键」（灰实线）与「·· 语义关联（橙虚线）·
             已画 N / 可见 M 条」；演示库 `anti_fraud_case` 应画出**明显多于 7 条**的线
             （新增的 10 张表没有外键，只有语义关联能连到它们）。⚠️ 两个数字不等是**预期**：
             外键与语义关联描述同一对列时去重成一条，被折进实线的那几条仍算「可见」。
          ② 两线颜色/线型在**深色与浅色**主题下都可辨（灰 `#94a3b8` / 橙 `#d97706` 是写死的，
             ⛔ 不是 token —— 若某主题下橙线糊掉，就是这里）。
          ③ 没有 `semantic` 权限的账号打开：**不报错**、只画灰实线、图例里没有橙色那一段
             （后端 403 ⇒ 前端回落；⛔ 不能整图空白，也⛔ 不能弹错）。
          ④ 表名解析不到（跨库 / 被列权限裁掉）的关联**不画**；⛔ 不能画到空气上。
          ⑤ ⚠️ 语义关联**没有数据源/库名字段**（`SemanticRelation` 只有 `from_col/to_col`），
             多数据源同名表会串线 —— 单库演示环境看不出来，⛔ 别当成已验证。
          ⑥ **拖拽 / 缩放**：按住任一节点拖动可改布局，松手后**不回弹**（`draggable`）；
             空白处拖动=平移，滚轮=缩放（`scaleLimit` 0.25×~4×）。工具条**只有**「连接字段」
             与「复位」（± 按钮已按用户意见删掉，⛔ 别加回来；缩放一律走滚轮）；
             `复位` 回到初始布局且缩放归 1 —— ⛔ 复位后画布空白/表名错位。
          ⑦ **连接字段开关**：默认关（30+ 条边的字段标签会糊成一团，字段只进 tooltip）。
             点开后每条边出 `表A.col→表B.col` 小字；⚠️ 预期是**节点位置可能微调**（merge
             换边会重跑一次力导向），⛔ 不是「布局被打乱」；再点一次收起。
          ⑧ **视觉/交互**：节点按**语义层业务分类**着色（`GET /semantic/table-groups`；演示库
             应为 案件维度 / 资金流向 / 账户维度 / 人员维度 / 分析研判 …，**不是**手写的
             「人员/资金/证据与通讯/案件」）。⚠️ 分类是**动态**的：装别的行业包、改语义分类后
             重开图谱会跟着变；`sys_user` / `case_suspect_relation` 这类语义里没提到的表落
             **表名前缀组**（`case_*` / `sys_*`），都没有才是「其他」（灰，永远排图例最后）。
             没 `semantic` 权限或没配语义 ⇒ 全部前缀组，⛔ 不是全灰「其他」。
             左上 ECharts 图例可点掉某一类；悬停某张表时**无关节点与线变淡**
             （`focus:'adjacency'`+`blur`），tooltip 显示「表名 / N 列」或
             「表A.col → 表B.col / 数据库外键|语义关联」；画布有 18px 点阵底纹。
             ⚠️ 点阵与弹层底必须**看得出区别**（同 token 会静默消失）。
          ⑨ **窄屏（≤1080）**：工具条折行、画布仍占满剩余高度、弹层宽 96% 高 80vh；
             节点多时标签可能互相压住（`position:'bottom'`），属已知，不算缺陷。
          ⑩ **点表看列**：单击任一节点 ⇒ 画布**右下角**浮出列结构面板（表名 + 「N 列」，
             逐列「列名 / PK 角标 / 类型」，悬停出 `comment`）；点**画布空白**收起、点另一张表
             直接切换、点图例勾选**不**收起；点中后该表维持邻接高亮（无关节点仍压暗）。
             ⚠️ 面板最高撑满画布、内部滚动（宽表不溢出弹层）；≤720px 变**底部通栏**（高 45%）。
             没有列信息时写「（这张表没有列信息）」，⛔ 不许留一个空面板。
             已知观感：拖完节点松手可能被当成一次点击而弹出面板（zrender 不区分拖拽与点击）。

     🆕 ⑮ **语义层「AI 生成口径」（2026-11-14，⛔ 未在浏览器验；后端新增
         `POST /semantic/ai-draft` —— `semantic/ai_draft.py` + `api/routes_semantic.py`、
         单测 `tests/test_semantic_ai_draft.py` 49 条已过 ⇒ 🔴 **需重启 :8000**；
         前端 `app.js` 的 `semantic-item-form` + 语义层父组件的 `aiDraft()` / `aiDraftSql()`）** ——
         **整份草稿只接在指标表单**（标题下多一行「AI 生成口径」）；术语页签**没有**整份入口
         （定义是自然语言、机器验不了），但「SQL 片段」旁有一个**字段级** sparkle：
         它走同一端点 `target=sql_fragment`，只回一段 SQL，并**严格**校验表/列都属于当前 schema
         （用户 2026-11-14 明确提出：「只让他输出相关表里面的字段，需要具体的 sql」）。判据：
          ① 名称空着点按钮 ⇒ 表单内**红条**「先填名称…」，⛔ 不发请求、不弹 toast。
          ② 指标：填名称（如「案件涉案金额合计」）⇒ 点生成 ⇒ 表单被填上定义 +
             要么「默认表 + SQL 表达式」，要么切到「SQL 口径」并填整条 SELECT；
             提示条写明**依据了 N 张可见表**。生成结果**不会自动保存**，仍要点保存
             （空间开审核时按钮仍是「提交审核」）。
          ③ **只填空字段**：先在「默认过滤/表达式」里手写内容再生成 ⇒ 手写内容**原样保留**，
             提示条多一句「这些字段你已填写，AI 结果没有覆盖：…」；⛔ 不许静默覆盖。
          ④ 服务端会拒的三种形状必须在表单里看到**红条原文**（不是保存后才发现）：
             模型编了不存在的列（"表达式引用了表 X 之外的列…"）、编了不可见的表
             （"…不在当前数据源的可见表里"）、SQL 型写了 DELETE/注释/系统库
             （"生成的 SQL 不合规：…"）。
          ⑤ 切到术语页签：**不出现**「AI 生成口径」整份草稿按钮；但「SQL 片段」输入框右上角
             有 ✨（字段级生成，见 ⑭），其余字段（名称/别名/标签/上级）没有 ✨。
          ⑥ 数据源切换：先在问答页选另一个数据源，再回语义层生成 ⇒ 用的是**那个**数据源的
             schema（前端传 `Q.opts.datasourceId/dbName`）；⚠️ 未配数据源时走默认库。
             表被业务表白名单或列权限裁掉 ⇒ 不会出现在「依据 N 张表」里，也⛔ 不会被生成。
          ⑦ 深色主题下红条/黄条可辨（用 `--danger-*` / `--warning-*` token）。
          ⑧ 保存后打开改版历史：AI 生成的内容与手填走**同一条**审核/版本流（不会多一条旁路）。
          ⑨ **忙态可见**：点「AI 生成口径」或任一润色 sparkle 后，**被点的那个**按钮/图标变
             主色并呼吸（`.sem-ai-busy`），完成后恢复；⛔ 不能只把文字改成「生成中…」而图标
             毫无变化，也⛔ 不能把表单里**所有** sparkle 一起点亮。
          ⑩ **中文说明不进 SQL**：模型把解释写进 `expr`/`sql_fragment` 时（全角括号里的说明、
             SQL 注释、末尾「`10000 元`」「`SUM(x) 总金额`」这类尾巴）⇒ 自动去掉，并在黄条里
             **逐条说明去掉了什么**（⛔ 不静默改）；剩下的中文若是列名/字符串数据 ⇒ 保留并提醒；
             带全角标点（`，；。`）的成句说明 ⇒ 直接 400「请把解释写进 definition」。
          ⑪ **重新生成要覆盖上次 AI 的结果**：连点两次「AI 生成口径」，第二次应覆盖第一次写入的
             definition / aliases / sql_fragment / expr / sql_text，⛔ 不能每次都报「已有你手动填写的
             内容，AI 没有覆盖」；但用户**手改过**（值与 AI 上次写入的不同）的字段仍保留并列出。
             编辑已有条目时点生成，已保存的值一律按「用户内容」保留。
          ⑫ **术语片段形态**：只接受「列引用 / 条件表达式 / `FROM 表 WHERE …`（出厂语义包风格）/
             整条只读 SELECT」；光秃秃的 `FROM case_bank_card` 或只写表名 ⇒ 400
             「说明不了术语口径」。schema 超过 60 张表或 16000 字符才截断并提示。
          ⑬ **SQL 字段没有润色入口**：术语的「SQL 片段」与指标的「SQL 表达式」旁**没有**润色
             sparkle（`/polish-text` 是自然语言改写，把 SQL 交给它会生成「从…中提取数据」）；
             只有「一句话定义」保留润色。指标要生成表达式用「AI 生成口径」。
          ⑭ 🆕 **术语「SQL 片段」✨（字段级生成，严格校验）**：先填好名称与一句话定义，
             点「SQL 片段」右上角 sparkle ⇒ 只回一段 SQL 填进该字段，提示条写明「依据 N 张
             可见表」；保存前仍需核对。判据：
             - 生成结果必须**落到具体列/条件或完整 SELECT**，⛔ 不许只回 `FROM 表` 或表名；
             - 模型编了**不可见表**（如 `payments.amount`）或**不存在的列**
               （如 `orders.total_price` / 裸列 `total_price > 1`）⇒ 表单内**红条**
               「引用了本次 schema 之外的标识符…」/「表 X 里没有列 Y…」/「本次 schema 的表里
               没有列 Z…」，⛔ 不把错口径填进输入框；整条 SELECT 与 SQL 型指标同样查列
               （选择别名、CTE 名、子查询别名不误伤）；
             - `FROM 表 别名 WHERE 别名.列 …` 的别名限定要能通过（校验会解析别名）；
             - 已有片段会作为「现有片段」提示给模型（≤2000 字），便于改写而不是重编；
             - 与指标共用忙态：点它时**只有这个** sparkle 变主色呼吸，完成恢复；
             - 该入口 ⛔ 不落库、⛔ 不绕过审核（仍走保存按钮）。
          ⑮ 🆕 **schema 收窄（复用注释认表）**：后端先拿「名称 + 定义 + 补充要求」去
             `db/table_hint.resolve_table_by_comment`（业务说法 → 库注释认表，确定性），
             命中 ⇒ 只喂**命中表 + 一跳外键邻居**（现有片段里出现的表也算种子）；
             认不出（泛词/没注释/英文名）⇒ **整份照喂**，⛔ 不拿「最高分那张」赌。
             判据：定义里写「涉案银行卡」⇒ 提示条出现「已按库注释认出主表 case_bank_card，
             只提供了它和 N 张关联表」，且「依据 N 张可见表」的 N 明显变小（演示库 15→1~3）；
             写成「高价值客户」这类认不出的说法 ⇒ 回到整份 schema、不报错；
             若因收窄导致模型引用了没喂给它的表 ⇒ 红条末尾会带「（本次只提供了 …：
             表1、表2；若涉及其他表，请补充定义后重试）」，⛔ 不能只甩一句「schema 之外」。

     ⚠️ 下面三件**只能等真跑**：模型会不会滥用（一次 `sql_query` 能干的也派子智能体）、
       摘要是否够用（父层要不要再自己查一遍）、子运行的 token 量是否真的可接受。
