# 选择器「验一下」—— 输入框旁的**匹配级**校验（方案 B）· ✅ 已实施

> 状态：**已实施**（2026-10-24，方案 2026-09-13 定稿）｜需求来源：2026-09-13 广西公安事故 —— 入口 `//div[class="zfxxgk-more"]//li/a` **语法合法**（`class` 被 XPath 当成子元素节点测试，不是属性）→ 语法体检放行 → 一直拖到**提交审核**才被合规检查拦下。
>
> 用户在三案中选 **B**（每个输入框旁「验一下」按钮 + 匹配级端点）。
> 实施记录见 §8；浏览器端观感**尚未人工验收**（登记在 `docs/pending-browser-verification.md`）。

## 0. 一句话

在**每个选择器输入框旁**放一个「验一下」按钮，点一下拿**真实样本页**数命中，就地显示「命中 N / 0 命中 / 选择器无效」。判定与运行时同源（`parser.count_matches`），前端只渲染。

## 1. 为什么不是「再补一层 lint」

语法体检**已经铺满**了，不是漏铺：

| 层 | 位置 |
|---|---|
| 后端纯函数 | `selector_lint.py` → `parser.probe_selector` |
| 端点 | `POST /crawl/validate-selectors`（`routes.py:1036`） |
| 前端行内 | `SourceFormModal.vue:1463`（源表单）+ `LedgerParseEditor.vue:249`（站点解析默认 **+** 入口链接覆盖） |
| 保存闸门 | `routes.py:155`（只拦阻断级） |
| 站点档案侧 | `data_source_routes.py:31` |

覆盖键 = `selector` / `title_selector` / `content_selector` / `attachment_selector` / `fields[].selector`，逐键行内红字 + 防抖 350ms。

**但广西这条错按定义就抓不到** —— 实测：

```
probe_selector('//div[class="zfxxgk-more"]//li/a')   → ''    # 放行（lxml 认为合法）
probe_selector('//div[@class="zfxxgk-more"]//li/a')  → ''    # 同样放行
```

XPath 里 `class` 是**合法的元素名**，`div[class="x"]` 在 lxml 眼里完全没错，只是被理解成「有个叫 `<class>` 的子元素」。**语法体检永远判不出来。**

这不是事后找补：`selector_lint.py:18-20` 的 docstring 已把这个边界写在脸上，举的例子几乎同一形状 ——

> 只做**语法**判定。语法合法但匹配不上的（如 `@class="content"` 撞真实 class `content mt20`）只能拿真实页面判 ——
> 那是 `parser.count_matches` + 试抓预览的职责。

它能抓的是另一类：非法表达式、引号外全角 `｜`（2026-09-11 湖北事故）。

## 2. 匹配级已有三个出口，缺的是**最及时**的那个

| 出口 | 触发时机 | 打目标站 | 问题 |
|---|---|---|---|
| 试抓预览 `selector_hits`（`routes.py:1090`） | 手动开弹窗 | 是 | 要点进弹窗、跑整轮预览（默认抓 5 页） |
| 合规检查 `_selector_check` | **提交审核** | 是 | 太晚 —— 广西就是拖到这一步 |
| 保存闸门 | 保存 | —— | **刻意没有**（见 §4.5） |

所以不是「没有匹配级」，是它离输入框太远。**本方案 = 把匹配级搬到输入框旁。**

## 3. 设计

### 3.1 新端点 `POST /crawl/verify-selectors`

- **入参**：与 `/preview` **同形**的源草稿子集（`type` / `seeds` / `allowed_domains` / `user_agent` / `fetch` / `parse`）+ 可选 `force_render`。前端从当前表单草稿组装（与 `selLintMap()` 同源取材，只是多带抓取侧字段）。
- **出参**（**刻意很瘦**，不带 `html` / `items` / `logs`）：

```
{"ok": true, "results": {"selector": {"count": 20, "error": ""}, "content_selector": {"count": None, "error": "选择器无效：..."}, ...}}
```

- `count = None` **只表示「选择器无效」**，与 `0`（合法但没命中）**严格区分** —— 这是既有纪律（`count_matches` 的 docstring 写明「刻意不记 0，否则『配置写错』会显示成『页面里没有』」）。
- **只数草稿值**：用户点「验一下」就是想问「我填的这个行不行」，故不需要 `/preview` 那套 `draft_*` vs `eff` 的双计（那是试抓预览的职责，草稿≠生效的归因留在那儿）。

### 3.2 复用引擎预览管线，**不另写判定**

端点在内部跑 `run_crawl(preview=True, fetch_limit=_VERIFY_FETCH_LIMIT)` 拿 `stats`，再**复用 `_preview_selector_hits` 的计数部分**：

- 前置改造：把 `routes.py:1118-1146` 那段循环里「取样本页 body → `count_matches`」抽成一个公共函数（如 `_count_selector_hits(samples, req_parse, off_keys)`），`/preview` 与 `/verify-selectors` 共用。**禁止复制一份** —— 同 `selector_lint` / `pagination_lint` 的「判据收敛」纪律。
- 样本页分派沿用 `_PREVIEW_SEL_KEYS`（`routes.py:1080`）：`selector` 数**列表页**，`title_selector`/`content_selector`/`attachment_selector` 数**详情页**。
- `fetch_limit` 取小常量（建议 **3**）：列表页 + 若干详情页即可，不必跑满 5。
- 渲染：`render_mode` / `uses_render` 与 `/preview` **同口径**取（`effective_source` 合并 + `force_render` 之后，`routes.py:1196-1208`）。**渲染源必须真渲染**，否则 JS 页静态探测恒 0 → 误报。

### 3.3 限流：接 `allow_preview` 的桶

- 静态 → 占 **static 桶**（10/min）；`uses_render` → 同时占 **render 桶**（3/min）。复用 `preview_limits.allow_preview`，超限 429 + `Retry-After`（与 `/preview` 同措辞）。
- **一个刻意偏离**：`/preview` 是「先记限流、再查缓存」（`routes.py:1230` 在 `1240` 之前），命中缓存也扣额度。本端点**反过来：先查缓存，只有真要打站才记限流**。理由 —— 限流保护的是**目标站**，缓存命中零请求；而本功能的全部意义就是「改一个字点一次」的迭代循环，若命中缓存也扣额度，一轮调试几次就把 10/min 烧光、特性等于不可用。
  ⚠️ **落地时必须在代码注释里写明这是有意为之**，否则后人照 `/preview` 的样子「顺手对齐」就把特性改废了。

### 3.4 缓存：新增一套**不含选择器键**的快照 —— 这是 B 的关键增量

`/preview` 现成的 `preview_cache` **在这里不够用**：`preview_cache._stable_config` 把整个 `parse` 都编进 key（`preview_cache.py:72`），**改一个字符就换 key** → 必然 miss → 每次都真打站。

故新增独立命名空间 `crawl:verify:v1:`，key = 抓取条件 + **剥掉选择器键的 parse**：

- 必须入 key：`tenant` / `username`（不同会话 HTML 不同）/ `seeds` / `allowed_domains` / `type` / `user_agent` / `respect_robots` / `fetch`（含 `cookies`/`login`/`headers`/`proxy` —— 会话与代理不同，拿到的 HTML 不同）/ `render_mode` / `fetch_limit`。
- parse 里**保留**：`embedded_list`（它改变 `list_parse_html` 这个派生文档）、`data_path`/`url_field`/`html_under_json`/`pagination`/`max_pages`（它们决定**能否拿到详情页样本**）、`include_title`/`include_content`（关掉时详情页根本不抓）。
- parse 里**剥掉**：`_PREVIEW_SEL_KEYS` 的四个键 + `fields[].selector`（即 `selector` / `title_selector` / `content_selector` / `attachment_selector`）。
- 缓存值存**瘦样本**（`list_parse_html` / `list_parse_url` / `detail_html` / `detail_url`）而不是整份 preview payload（后者含 ≤2MB `html` 与 `items`）。
- TTL 沿用 `settings.redis_snapshot_cache_ttl`（300s）。Redis 不可用 → no-op（缓存是优化，不是正确性；同 `preview_cache` 的口径）。

### 3.5 前端：抽一个共用组件，挂三处

- 新组件 `SelectorVerifyButton.vue`：接 `{ selector, stage }` + 组装函数，渲染三态徽标（**命中 N / 0 命中 / 选择器无效**，措辞与 `_preview_selector_hits` 的 `error` **同源**，不另写文案）。
- 挂载点（与语法体检**同一批输入框**，一个都不能少）：
  - `SourceFormModal.vue` —— `selector` / `title_selector` / `content_selector` / `attachment_selector` / `fields[].selector`
  - `LedgerParseEditor.vue` —— 同上（覆盖站点「解析默认」**和**入口链接覆盖两层）
  - `AttachmentFields.vue` —— 附件选择器那一栏
- **判定全在后端**（同 `selectorLint` 的约定：前端不维护镜像）。前端只做三件事：组装请求、渲染、**丢弃过期回包**。
- **必须是显式按钮**，不得挂 `watch` / 防抖自动触发 —— 每次点击都可能真打目标站，与语法体检（零 IO 可逐键触发）性质完全不同。

## 4. 关键决策与坑（落地时逐条对照）

1. **`None` ≠ `0`**：无效选择器返回 `None` + error，合法未命中返回 `0`。两者给用户的下一步动作相反，不能合并成同一个 0。
2. **0 命中是**提示**不是判决**：JS 渲染源在静态探测下**天然 0 命中**（合规检查对 render 源也是「从窄」的）。故本特性**只提示、不阻断**；阻断权仍只属于语法级 + 合规检查。
3. **详情页样本依赖条目选择器先通**：`title_selector`/`content_selector` 数在详情页上，而详情页 URL 要靠 `selector` 抽出来。条目选择器写错 → 拿不到详情页 → 届时如实回「本次未抓到样本页」而不是「0 命中」（`_preview_selector_hits` 现有措辞已覆盖）。
4. **缓存 key 剥选择器键的边界**要按 §3.4 逐项核 —— 剥多了会拿旧样本骗人（如 `data_path` 改了却复用旧详情页），剥少了就退回「改一个字打一次站」。
5. **不要把匹配级接进保存闸门**：那会把「能不能保存配置」绑架在**目标站可用性**上 —— 站点一挂，用户连改配置都改不了。
6. **请求体量**：响应不带 `html`/`items`/`logs`（那是 `/preview` 的东西）；`_VERIFY_FETCH_LIMIT=3` 控制单次成本。

## 5. 逐文件改动清单

| 文件 | 改什么 |
|---|---|
| `crawl/routes.py` | 新端点 `POST /crawl/verify-selectors`；把 `_preview_selector_hits` 的计数段抽成公共函数供两处复用；`render_mode`/`uses_render`/`off_keys` 口径与 `/preview` 同源 |
| `crawl/preview_cache.py` | 新增 `verify_cache_key`（§3.4 的 key 规则）+ `_strip_selector_keys(parse)` 助手；`verify_cache_get/set` 薄包（照现有 `preview_cache_get/set` 的写法，便于测试 monkeypatch） |
| `crawl/preview_limits.py` | **零改动**（复用 `allow_preview`）；若限流文案要区分「预览」与「校验」，加一个可选 `label` 参数 |
| `crawl/parser.py` | **零改动**（`count_matches` 已具备） |
| `crawl/selector_lint.py` | **零改动**（本方案不碰语法级） |
| `frontend-crawl/src/components/SelectorVerifyButton.vue` | 新增（三态徽标 + 显式按钮） |
| `frontend-crawl/src/utils/selectorVerify.js` | 新增请求封装（防抖**不做**；只做「过期回包丢弃」与静默降级 —— 拿不到后端就不显示，同 `selectorLint` 的降级方向） |
| `SourceFormModal.vue` / `LedgerParseEditor.vue` / `AttachmentFields.vue` | 挂按钮（§3.5） |
| `DataSourceFormModal.vue` / `ParseOverrideField.vue` / `UrlLinkEditor.vue` / `DataSourceDetailDrawer.vue` | 台账层那三处挂载的**草稿组装**（只有它们知道「拿哪条入口链接当样本页」）；`ParseOverrideField`/`UrlLinkEditor` 只透传 |
| `crawl.css` | `.sel-verify*` 按钮/三态徽标 + `.ce-row .sel-verify-row{grid-column:1/-1}`（**只动 crawl.css**） |
| 测试 | `tests/test_crawl_source.py`（端点：命中/0/无效三态、限流 429、缓存命中不打站）、`preview_cache` 的 key 单测（**改选择器不改 key、改 data_path 改 key**）、前端 `selectorVerify.test.js` |
| 文档 | `docs/archive/crawl-template-sop.md` 补一句；`docs/archive/crawler-capability-report.md` §9 该条改标「已实施」 |

## 6. 工作量

**~1.5–2 人日**：后端端点 + 缓存 + 抽取公共计数 ≈ 0.5–0.75；前端组件 + 三处挂载 + 请求封装 ≈ 0.5–0.75；测试与文档 ≈ 0.25–0.5。
风险集中在 **缓存 key 的剥离边界**（§4.4）与 **缓存命中不计限流**（§3.3）这两处「看起来可以顺手对齐、其实对齐就废」的地方。

## 7. 落地后验证清单

1. 广西那条：`//div[class="zfxxgk-more"]//li/a` → **0 命中**（提示）；改成 `@class` → **20 命中**。
2. 无效选择器（引号外全角 `｜`）→ 「选择器无效」而**不是** 0。
3. 改一个字符再点 → **命中缓存、零目标站请求**（看服务端日志无「开始」行）。
4. 改 `data_path` 再点 → **cache miss、真打站**（key 里保留了它）。
5. 渲染源：`force_render=playwright` → 真渲染、占 render 桶；连点 4 次 → 第 4 次 429 + `Retry-After`。
6. 保存/审批链路**不受影响**（本特性零阻断权）。
7. 前端：三处（源表单 / 站点默认 / 入口链接覆盖）都能验；断网时**整体不显示**而不是误报。

## 8. 实施记录（2026-10-24）

### 8.1 落点

| 层 | 落点 |
|---|---|
| 端点 | `POST /crawl/verify-selectors`（`crawl/routes.py`）—— 复用 `_preview_run_source`（站点档合并 / force_render / 渲染页超时地板）与 `allow_preview` 限流桶 |
| 唯一计数实现 | `_count_selector_on_page` —— `/preview` 的 `selector_hits` 与「验一下」共用，杜绝两处口径漂移 |
| 缓存 | `preview_cache.py`：`VERIFY_PREFIX = "crawl:verify:v1:"`、`strip_selector_keys`、`verify_cache_key`、`verify_cache_get/set`；只存**瘦样本**（list/detail 的 html+url、fetched） |
| 前端 | `utils/selectorVerify.js`（请求 / 三态 / 草稿组装三件事）+ `components/SelectorVerifyButton.vue` |
| 挂载 | 源表单（`selector` / `title_selector` / `content_selector` / `fields[i]` / 附件块）、站点「解析默认」、入口链接「独立解析覆盖」**三处界面**（含详情抽屉那份 `UrlLinkEditor`） |
| 样式 | 只 `crawl.css`：`.sel-verify*`；`.ce-row` 是 4 列 grid ⇒ 加 `.sel-verify-row{grid-column:1/-1}` |

### 8.2 相对方案的四处订正

1. **先查缓存、命中不记限流**（方案 §3.3 只写了「接同一个桶」）。理由：本功能的意义就是「改一个字点一次」，缓存命中零请求却扣额度会让 10/min 几下烧光。**这是刻意与 `/preview` 反向**，端点 docstring 已写明「后人别顺手对齐」。
2. **台账层不自己拼草稿**：`LedgerParseEditor` / `ParseOverrideField` / `UrlLinkEditor` 只接一个 `verifyDraft` 函数并透传；组装放在 `DataSourceFormModal` / `DataSourceDetailDrawer`（只有它们知道站点域名范围与入口链接）。规则收在 `selectorVerify.js::buildVerifyDraft`，两处共用。
3. **`api` 源与无真实入口 → 不渲染按钮**（`buildVerifyDraft` 返回 `null`）。伪造一个 URL 去打站，或拿 HTML 选择器去数接口 JSON，都只会产出误导的「0 命中」。
4. **单页/api 源的「条目选择器」写「本类型源不抓列表页 —— 该选择器不适用」**，不写「未抓到样本页（重试）」。后者会让用户对着一个根本不存在的列表阶段反复重试。

### 8.3 已验证 / 未验证

**已跑过**（本机）：

- `tests/test_crawl_source.py` 全文件 **197 passed**，其中新增 `TestVerifySelectors` 11 条：三态、缓存命中不打站且不扣额度、瘦样本形状、429 + `Retry-After`、超时/异常形状、viewer 403、字段关闭、单页不适用、`fields.<i>` 键面、key 剥离边界（改选择器同 key / 改 `data_path` 与 `pagination` 换 key / `fields[].selector` 剥掉但字段名保留）。
- `frontend-crawl/src/utils/__tests__/selectorVerify.test.js` **18 passed**（三态徽标、降级为 null、`_silent`、草稿组装与 `pickSiteSample`）。
- `npm run build` 通过，产物已更新（`src/octoever/static/crawl-dist/`）。

**未验证（必须人工过一遍浏览器）**：

- §7 的 1~5、7 全部是**真站点/浏览器**动作，本机只覆盖了桩化的端点形状。
- 三处挂载点的**视觉排布**（按钮是否挤进 grid、徽标换行、窄屏）未看过。
- 已登记 `docs/pending-browser-verification.md`。
