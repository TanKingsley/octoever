# 试抓预览调试面板 V1.0 —— 分期实施计划

> 状态：**P1 已完成**（2026-09-03，纯前端）｜**P2 已完成**（2026-09-03，a85ddd8，B 轮合入后落地）｜**P3 已完成**（2026-09-03，9c5e36f，见 §4 落地对照）
> 需求来源：试抓预览调试面板 V1.0 PRD（轻量静态 / 浏览器完整渲染 双模式 + 左可视化/右规则 + DOM 高亮 + 实时规则解析 + 智能诊断 + 护栏：浏览器池 ≤5 · 每用户限流 静态10/min·渲染3/min · Redis 5min 缓存 · 10s 超时 · 不落库）
>
> **执行状态横幅（2026-09-03）**：B 轮（0938ee4）已合入后，P2 按 §3/§5b 的「方案 A 变体」落地于 `a85ddd8`（引擎预览 `stats.first_html/first_url` 内存回传 + HTML 回传 + 沙箱 iframe 高亮 + 浏览器渲染探针）；**P3（§4 全量）随 `9c5e36f` 一并落地**——每用户内存限流（静态 10/min·渲染 3/min→429+Retry-After）+ Redis 5min 快照缓存（C2 基建本轮消费，命中带 `cached:true`）+ 10s 硬超时 + 0 命中智能诊断 + 渲染并发 ≤5。落地细节见 §4「已落地」对照与 §7 历史。**v0.37（`1c5d690`）渲染取帧数据稳定化已落地**：`fetch.render_wait` 源级字段（默认 2s）+ 有界 networkidle，修 JS 异步数据页 0 命中/可视化空壳，详见 §7。

## 1. 现状（P1 ✅ + P2 ✅ + P3 ✅ 均已落地）

前端工作台 `frontend-crawl/src/components/PreviewDebugPanel.vue` + `crawl.css` 末尾 `.pd-*` 一套 token 化样式。入口 = 采集源表单页脚「试抓预览」（`SourceFormModal.openDebug()` 快照 `form.parse` 到面板草稿 + `runDebugPreview()` 发 `/crawl/preview`），原 `previewResult` 小弹窗流程已删。

**已可用**（全部走现有 `POST /api/v1/crawl/preview?fetch_limit=5`，引擎实抓 parse，草稿规则即改即抓、不回写表单）：

- 顶栏：类型 pill + 模式分段（轻量静态可用；浏览器渲染置灰标「二期」）+ 状态 + 开始/重新抓取 + 关闭
- 右侧规则草稿：条目选择器 / 内容选择器 / 分页选择器（list_page 追加 JSON 数据路径 / URL 字段）
- 自动重抓（防抖 1.2s，可关）+「待重抓」标识（结果仍对应旧规则时黄标）+ 日志自动滚底
- 必填缺失 → 面板内横幅 + 表单侧红框（关面板可见）；v-escape 只关面板不连带关表单
- 底部：解析样例（title/url/content，命中上限 5）+ 过程日志（WARN 高亮）
- 不落库语义：沿用现有 preview（engine preview 参数跳过审批门槛、不写原始 HTML）

**P2 追加（a85ddd8，落地对照 §3 表）**：

- **HTML 回传**（§2.1）：preview 响应附 `html`/`html_url`——引擎 `run_crawl(preview=True)` 捕获**首个成功抓取页源码**进 `stats.first_html/first_url`（≤`_RAW_MAX_BYTES` 2MB，**仅内存、不落盘不写库**，仅 preview 守卫：正式 run 不捕获）；与引擎解析**同一份字节** → 高亮与命中严格对应。非 HTML body（JSON/纯文本）→ 顶部 hint + 走样例/日志，不高亮。
- **iframe 可视化 + DOM 高亮**（§2.2/2.3）：srcdoc + `sandbox="allow-scripts"`（无 allow-same-origin → opaque origin）；前端 sanitize 剥 script/iframe/on*/javascript: + 补 `<base>`；注入高亮脚本按 CSS/XPath 各查一遍描 2px 色环 + 半透明底，postMessage 回传命中计数；右侧规则行「N 命中」徽标（条目=琥珀 / 内容=绿），hover/focus 规则组反链聚焦本组其余降透明。
- **HTML 快照 tab**（§2.2）：`{{ }}` 文本直出，截断 500k（不注入）。
- **浏览器渲染模式**（§2.4）：按钮解锁 → `mode=browser` → 父 run 置 `force_render="playwright"` → 路由白名单校验后在 **effective_source 站点档合并后**浅拷贝强写 `fetch.render`（仅本次 preview，不改站点 access 配置）；环境未装 playwright → renderer 自动降级静态 + 日志 WARN。
- **规则实况校验**（§2.5）：引擎回传首帧后前端本地跑 CSS/XPath 命中计数回显，即「改动防抖→抓一次→回显」节奏（P1 已有防抖）。
- 坑：块注释/字符串内字面量 `</script>` 序列会截断 Vue SFC script 块（按 HTML 扫）→「Unterminated comment」；crawl.css 注释内 `--c-*` 写法会提前闭合 CSS 注释。

**安全护栏（已有）**：SSRF 前端镜像拦截 + 后端 compliance 探测前拒绝 + 全局域名黑名单，预览请求复用 `buildPayload()` 校验链，无旁路。快照 HTML 会话凭据外泄防线：preview 为 ephemeral 源，凭据留源级（B 轮口径），html 与解析同源字节不含登录态。

## 2. 硬依赖与红线

- **B轮（访问风控上收站点）已合入**（`0938ee4`，v0.36）：此前 P2/P3 的后端改动必须落到 B轮工作树文件 → 曾约定「B轮合入前不得并行修改」；该红线**已解除**（P2 落地 `a85ddd8` 即在其上）。routes.py preview 现跑 `effective_source` 站点档合并（见 §5b 后端对照）。
- 前端红线：爬虫页面样式只动 `frontend-crawl/src/crawl.css`（+ 构建产物 `crawl-dist`）；勿编辑 extraction.css/app.css、勿碰 `/extraction` 解析提取后端。
- 构建：`cd frontend-crawl && npm run build` → 产物到 `src/octoever/static/crawl-dist/`（每次 hash 变化）。

## 3. P2：快照通道 + 可视化高亮 + 浏览器渲染 —— ✅ 已落地（a85ddd8，2026-09-03）

目标：点亮左侧两 tab 与「浏览器渲染」模式，补齐 PRD 的核心视觉层。**已按下方计划全部落地**，实现形态对照 §1「P2 追加」与 §5b；关键差异 = HTML 回传走「方案 A 变体」（引擎首帧内存回传随 preview 响应），**未用 Redis**（Redis 留给 P3 缓存）。

| # | 子项 | 说明 | 后端依赖 |
|---|---|---|---|
| 2.1 | **HTML 回传** | 方案 A：preview 响应附 `html`（首种子，fetch_limit=1）；方案 B：新 `POST /crawl/preview/snapshot` 只抓一页回 HTML。回传前同样过 SSRF/黑名单/robots | crawl/routes.py preview 流程 or 新端点 |
| 2.2 | **iframe 可视化** | `srcdoc` 注入抓到的 HTML（同源），左侧替换空态；HTML 快照 tab 展示源码 | 2.1 |
| 2.3 | **DOM 高亮 + 反链联动** | 命中「条目/内容/分页」容器描边；右侧规则 hover/focus ↔ 页面高亮联动 | 2.1 |
| 2.4 | **浏览器渲染模式** | 解锁顶栏「浏览器渲染」：复用 fetcher 懒加载 `PlaywrightRenderer`（render='playwright'，未安装自动降级 httpx），渲染一次回 HTML | B轮后新增渲染链路 |
| 2.5 | **规则实况校验** | 前端选择器改动防抖（P1 已有节奏）→ 若做轻量版：仅 2.1 抓一次 HTML，前端本地跑 CSS/XPath 命中计数回显（免每次整跑） | 2.1 + 解析轻量口 |

## 4. P3：工程化护栏 + 智能诊断 —— ✅ 已全部落地（9c5e36f，2026-09-03）

> P3（3.1–3.5）已全量落地。**限流落点已拍板 = 进程内内存窗口计数**（按 (tenant,username)，重启清零；无超管豁免、不接 Redis 计数）。落地对照：3.1 渲染并发 ≤5（fetcher 按 loop 懒建 Semaphore）；3.2 `preview_limits.py` 静态 10/min·渲染 3/min（渲染双计桶）→ routes 429 + Retry-After；3.3 `preview_cache.py` 快照缓存 key=sha1(租户+用户+URL+规则+渲染) + redis_client 薄包，**C2 Redis 基建本轮消费**（命中早返 `cached:true`）；3.4 `asyncio.wait_for` 10s 硬超时；3.5 `preview_diagnosis.py` 0 命中归因（blocked/no_content/render_degraded/other + suggests_render）。细表仍作需求追溯保留。

| # | 子项 | 说明 | 决策点 |
|---|---|---|---|
| 3.1 | **浏览器池 ≤5** | playwright 实例池（新建/复用/空闲回收） | 复用/扩展现有 renderer.py |
| 3.2 | **每用户限流** | 静态 10/min · 渲染 3/min，429 + 文案 | repo 现无 per-user preview 限流器，需确认落点（内存计数 / Redis 计数） |
| 3.3 | **Redis 5min 快照缓存** | 同一 URL+规则组合 5min 内命中缓存（key=「URL+规则」哈希）；基建就绪（§5 决策 1）但未被 P2 消费 | ✅ 已采纳 Redis（2026-09-03），消费待 P3 接入 |
| 3.4 | **10s 超时** | 快照/渲染单请求硬超时 | — |
| 3.5 | **智能诊断** | 命中率回显（X 命中 / 0 命中归因：选择器不匹配 vs 授权/robots 拦截 vs 需渲染）；选择器建议（CSS→XPath 同义提示） | 归因规则落后端 or 前端按日志分类 |

## 5. 决策记录与待拍板

### 已拍板（2026-09-03）

1. **Redis 采纳**：P3 快照缓存引入 Redis。基建已就绪：
   - 依赖：`redis-py==8.1.0`（pyproject `>=7,<9` + requirements.txt 锁定）
   - 配置：config.py `redis_url`（空串=禁用）/ `redis_snapshot_cache_ttl`（默认 300s）
   - 封装：`src/octoever/utils/redis_client.py` —— 连不上自动降级 no-op + 30s 冷却 + 单次 WARN；`cache_get / cache_set(key,val,ttl) / cache_delete` 存取 JSON
   - 本地：`redis-server` 已起于 127.0.0.1:6379（`redis-server --daemonize yes`）
   - 部署基座：docker-compose `redis` 服务（redis:7-alpine 纯 TTL 不落盘）+ .env.example Redis 段 + docs/deploy.md 各处已补齐
   - 消费方 = P2 快照缓存：key 取「URL+规则哈希」，TTL 用 `settings.redis_snapshot_cache_ttl`

2. **P2 排期 = 等 B轮合入后整体做**（2026-09-03 拍板）：曾核实「新增独立 snapshot 模块 + api/routes.py 挂载即可零改动 B轮文件」的路径可行，但选整体做，避免与 B轮 preview 流程（已跑 effective_source 站点档合并）分叉。**已执行**：B轮合入（0938ee4）后 P2 落地 a85ddd8。
3. **浏览器渲染后端已存在**：`renderer.py PlaywrightRenderer`（懒加载 playwright，`fetch(url, timeout=15) → (status, html)`，经 `fetch.render="playwright"` 启用，未装 playwright 自动降级 httpx）→ 2.4 主要是「preview 透传 render + 前端解锁按钮」，非新建后端。**已执行**：前端解锁 + preview `force_render` 白名单探针（仅本次 preview，不改站点档）。

### 仍待拍板（P3 排期时最后确认）

1. **HTML 回传方式**：推荐 **方案 A 变体「引擎首页 HTML 随 preview 回传」**——B轮合入后 preview 流程可自由改；preview 是面板唯一前端消费方、无兼容负担；且回传与解析**同一份字节**，是 DOM 高亮与命中严格对应的正确性根基（详见 §8）。
2. **限流落点**：3.2 内存（重启清零）vs Redis 计数（基建已采纳 Redis，可顺带做跨 worker 全局限流）；是否需要超管豁免。
3. **P2/P3 顺序**：建议 P2 先行（视觉闭环收益最大），P3 在其间穿插；渲染后端既有事实下 2.4 可与 2.1 同批。

## 5b. P2 代码核实（2026-09-03 只读；**P2 落地 a85ddd8 已按此执行，保留作接线对照**）

### 前端接线点（frontend-crawl/src/components/PreviewDebugPanel.vue，P1 已预留）

| 位置 | 现状 | P2 动作 |
|---|---|---|
| `mode` L186 | 'static' 可用 | 增 'browser'；解锁顶栏 L14 置灰按钮（去掉 `gated disabled` + tooltip） |
| `result` L190 | {ok,fetched,count,items,logs,message} | 扩展 `html` / 命中锚点字段 |
| 可视化 tab L51-63 | 引擎命中样例 feed 回退 | 有 result.html → iframe srcdoc 渲染 + 高亮（命中样例回退保留为降级） |
| HTML 快照 tab L66-70 | 空态 | 有 result.html → 源码视图（命中行高亮） |
| `startRun` L219 | 统一入口 | 快照缓存/渲染开关在父 run 封装层加，面板零侵入 |
| `mode/typeKey` 分段 | — | list_page/whole_site 等类型差异在父 run 层消化 |

### 后端（B轮合入后，此时 routes.py/runner.py 已合入可自由改）

- 回传口径＝方案 A 变体：preview 流程已 fetch 首种子（routes.py L724，B轮已在此跑 `effective_source(source, tenant)` 合并站点档）→ 引擎解析处保留首页 body，随 preview 回传 `html`（与 items 同源字节）。面板是 /crawl/preview 唯一前端消费方，无兼容负担。
- 命中锚点（2.3 反链联动）：CSS 选择器可在 srcdoc iframe（同源）内 querySelectorAll 直接算命中/描边；XPath 需与引擎 `_select` 同一套识别逻辑对齐 —— 落地二选一：a) 引擎回传每选择器命中 count + 节点路径；b) 前端本地跑 CSS、XPath 交后端。按 B轮后 parse 模块实际能力敲定。
- Redis 快照缓存：key = `preview:` + sha1(url + parse 规则 JSON)，value = {html, items, logs}，TTL 用 `settings.redis_snapshot_cache_ttl`；落点在父 run（SourceFormModal.runDebugPreview）封装层——命中直接返 data，不再发 preview。
- 浏览器渲染：mode='browser' → preview body 加 `render: 'playwright'`（透传 fetch.render，renderer.py 已支持懒加载+降级）→ 引擎按渲染后 html 解析。

### 待 B轮合入时最后确认的风险点

- 快照 HTML 是否外泄会话凭据：preview 为 ephemeral 源，凭据留源级（B轮口径）——回传 html 前复用现有脱敏链路确认 cookies/登录头不进快照。
- 体积：html 全量可达百 KB 级——ifrrame srcdoc 与 Redis 值均在量级内，但响应给上限（如截断 + 提示）。

## 6. 验证

- 前端：`npm run build` 一次通过（P2 落地 a85ddd8 同批构建，59 模块过）；用户目检（浅/深双主题）：面板开关、模式切换、规则改→自动重抓→高亮联动、日志滚底、Esc/底层面板关闭不连带关表单。P2 落地点：iframe 高亮/HTML 快照/浏览器渲染按钮均在双主题目检范围。
- 后端：P2 落地随 preview 流程验证——首帧内存回传（`stats.first_html`）非 preview 守卫下不捕获（正式 run 不滞留 2MB）；渲染模式降级 httpx 路径（环境未装 playwright → WARN 降级）。
- 回归：不做全量 pytest（用户默认），仅定向冒烟上述用例。

## 7. 历史

- 2026-09-03：P1 落地（骨架 + 自动重抓 + 待重抓标识 + 日志滚底）；本文档落盘；**Redis 采纳**（redis-py 8.1.0 + config redis_url/ttl + utils/redis_client.py + 本地服务已起，冒烟通过）。
- 2026-09-03：Redis 部署基座补齐 —— docker-compose.yml 内置 `redis` 服务（redis:7-alpine，纯 TTL 缓存不落盘，octoever 注入 `REDIS_URL=redis://redis:6379/0` + depends_on healthy）；.env.example 加 `# ---- Redis ----` 段（含空串禁用语义）；docs/deploy.md 本地可选说明 / 第 4 步「REDIS_URL 通常不用配」/ 第 5 步 5 服务 / §4 服务一览 + 降级说明 / §7 故障排查。
- 2026-09-03：**P2 排期拍板 = 等 B轮合入后整体做**；代码级核实落 §5b（renderer.py PlaywrightRenderer 已存在 → 2.4 仅接线；preview 是面板唯一消费方 → HTML 回传走方案 A 变体「引擎首页字节随 preview 回传」保证高亮与命中严格对应；Redis 消费落点在父 run 封装层）。
- 2026-09-03：P2/P3 消费方未接（待 B轮合入）；期间仅前端静态通道推进。
- 2026-09-03：**P2 落地 `a85ddd8`**（B轮 0938ee4 已合入后）：引擎 preview `stats.first_html/first_url` 内存回传（≤2MB，preview 守卫，正式 run 不捕获）+ `/crawl/preview` 回传 `html/html_url` + 沙箱 iframe 命中高亮（CSS/XPath 描边 + postMessage 计数）+ HTML 快照 tab + `force_render="playwright"` 浏览器渲染探针（站点档合并后强写仅本次）。坑 = SFC 注释内字面量 `</script>` 截断 script 块。**Redis 未消费**（P2 走单发内存回传）。
- 2026-09-03：本文档状态翻新 —— P1/P2 标 ✅、B轮红线解除、§4 P3 注「未排期 + Redis 未被 P2 消费」、§7 补 P2 记录。
- 2026-09-03：**P3 落地 `9c5e36f`**（§4 全量）：① `preview_limits.py` 每用户内存滑动窗口限流（静态 10/min · 渲染 3/min，渲染请求双计桶；容量预检通过才落记，超限 429 + Retry-After；仅进程内、重启清零）② `preview_cache.py` 快照缓存 key=sha1(规范化「租户+用户+URL+规则+渲染」) + redis_client 薄包——**C2 Redis 基建本轮消费**；routes 命中早返（`cached:true`，命中同耗预览额度防缓存穿透真抓），仅 ok 结果落缓存 ③ `preview_diagnosis.py` 0 命中归因（kind=blocked/no_content/render_degraded/other + `suggests_render`；blocked 分支要求 fetched==0，防「列表解析正常但个别详情 4xx」被误标整站被封）④ routes.preview_crawl 新守卫序：校验链 → 限流 → 缓存 → `asyncio.wait_for` 10s 硬超时（TimeoutError 先于通用 except，中途 logs/进度保留）→ 0 命中 diagnosis ⑤ fetcher `_render_fetch` 渲染并发 ≤5（按 running loop 懒建 Semaphore，TestClient 每新 loop 各自计数）+ degrade 置 `render_degraded` 标志收进 `stats`（诊断 render_degraded 归因用）。前端极简：0 命中空态显示 diagnosis.message（suggests_render 附提示行）、命中缓存 stage 行尾「· 缓存」标、429 透传 status → banner 前缀「访问受限：」。测试 `test_crawl_preview_guards.py` +26；既有 preview 测试文件加 module autouse 禁缓存+限流清零 fixture 保绿。**坑**：run_crawl 桩必须是 async 协程（wait_for 会对非 awaitable 报错）；fetcher 降级 WARN 走 python logger 不进 preview logs → degrade 只能靠 fetcher 标志 + engine 收 stats，不能扫 logs 判降级；缓存 key 的 render_mode 取 effective_source 合并 + force_render 之后的**最终生效值**（归属源站点档会冲 render）。
- 2026-09-03：**v0.37 渲染取帧数据稳定化 `1c5d690`**——JS 异步数据页此前切「浏览器渲染」仍 0 命中、可视化预览/HTML 快照全是空壳 DOM：根因 renderer `goto(domcontentloaded)` 完即 `page.content()`，不等 XHR/fetch 异步数据灌入 DOM（domcontentloaded 只保证解析完 + 同步脚本跑完）。新增 `fetch.render_wait`（源级字段，缺失兜底 `settings.crawl_render_wait_default`=2s，显式 0 关闭稳定化）：renderer 在 content() 前做**有界 networkidle** 等待（页面提前 idle 立即返回不空耗；长轮询/websocket 常驻连接永不 idle → 预算耗尽静默返回当前 DOM，不挂死不打断采集）。接缝：engine `_render_wait_of`（宽松 float 容错 / 钳 30s / 垃圾值回退默认，默认值**调用时读 settings** 非 import 缓存）→ emit 「浏览器渲染：等数据稳定」INFO → `CrawlFetcher(render_wait=...)` → `_render_fetch` 转发 → `renderer.fetch(render_wait=...)`；`source_store._normalize_fetch` 持久化该键（**非 transport**：`_TRANSPORT_KEYS` 只有站点档合并项，effective_source 不覆盖等待——站点档只管 render 开关，等待秒数留源级自配）；前端②「JS 渲染」旁加「渲染等待(s)」数字框（0..30 默认 2）。**preview 零改动**：render_wait 随 `req.fetch` 穿透 effective_source + 缓存 key（`_norm(req.fetch)`）自动区分不同等待（0/2/5 → 三 key）。测试 `test_crawl_render_wait.py` +16；既有 preview 渲染桩签名补 `**kwargs`（`_render_fetch` 现带 render_wait kwarg）。**坑**：engine 兜底默认若 import 期缓存成常量则测试 monkeypatch 不生效（须调用时读）；无 playwright 环境单测用 fake page 桩 `renderer._browser` 验证取帧时机；`x or 0` 会吞显式 0（`float(render_wait or 0.0)` 语义要小心，显式 0 必须原样转发）。
