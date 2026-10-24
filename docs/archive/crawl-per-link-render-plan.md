# 入口链接级渲染开关（逐 URL `render`）—— 方案 · 待办

> 状态：**方案已出、暂不实施**（2026-09-13 定稿）｜需求来源：2026-09-13 用户问「站点的入口链接是不是也可以选择是否 playwright 渲染，而不只是站点或采集源」。
>
> ✅ **复核结论（2026-09-24）：这条状态行仍准确，真·待办。**
> `crawl/data_source_store.py:114` 的 `_URL_EDITABLE_KEYS` **仍无 `fetch_override`**（与 §1 引的现状逐字一致），
> 全仓 `fetch_override` **零命中**、`crawl/access.py` 无 `_resolve_fetch_for`。
> ⇒ **别把它当"漏更的状态行"去改**（同 `docs/archive/crawler-capability-report.md` §9 的口径）。
> 现状答案：**不能** —— 渲染是站点权威传输键，入口链接级只有解析覆盖（`parse_override`）。本文是把「能不能加」展开成方案。

## 0. 一句话

给**入口链接**（`urls[]` 行）加一个 `fetch_override`，让单条链接能声明自己的 `render` / `render_scope`，覆盖站点档的默认 —— 与 v0.58 把**解析**下沉到 URL 是同一个动作，只是这次下沉的是**渲染**。

## 1. 现状：三层里渲染只有两层，且源级那层对已归属源是**摆设**

| 层 | 渲染开关 | 实际生效 |
|---|---|---|
| 站点档（访问风控） | ✅ `render` + `render_scope`（`DataSourceDetailDrawer.vue:117`） | **权威** |
| 采集源级 | ⚠️ `SourceFormModal.vue:478`，`:disabled="linkLocked"` | 归属站点后**灰掉**；且 `_strip_transport` 在归属时直接剥掉该键 —— **存了也不生效** |
| **入口链接级** | ❌ **没有这个字段** | —— |

入口链接（`urls[]` 行）的可编辑键是写死的白名单（`data_source_store.py:101`）：

```python
_URL_EDITABLE_KEYS = ("url", "url_desc", "url_type", "enabled", "template_id",
                      "remark", "col_type", "parse_override")
```

只有 `parse_override`。且 `_url_override_rules`（`access.py:150`）产出的 URL 规则只有 `{urls, parse, origin}` 三个键 —— **传输侧完全没有下到 URL 粒度**。

## 2. 为什么是这样（B 轮契约）

`render` / `render_scope` 都在 `_TRANSPORT_KEYS`（`source_store.py:78`）里。B 轮（v0.36）把**传输键上收站点**，理由写在 `access.py:8`：

> 上收字段（传输/出口）：`rate_per_min / timeout / retry / proxy / proxies / render` 取自站点 `access`……**同一个站的出口策略应当一致，不该被单条链接改坏站点风控**。

执行点 = `effective_source`（`access.py:287`）：归属源 `for k in _TRANSPORT_KEYS: fetch[k] = access.get(k)` —— **无条件覆盖**。

v0.58 做的 URL 级真分流，下沉的**只有解析**。两者被刻意切成两半：**解析下沉到 URL，传输上收站点**。用户记的「入口链接能选」大概是 v0.58 那一条。

## 3. 缺口是真的（两个旁证）

**① 湖北先例正好卡在中间。** `gat.hubei.gov.cn` 同域名下有 **JSON 栏目 + HTML 栏目** —— v0.58 已为「不同栏目用不同解析」做了 URL 级分流。但若换成「**一个栏目 JS 渲染、另一个静态**」，今天就只能整站开渲染。**粒度错配的同一形状，只是这次错在传输侧。**

**② 显而易见的绕法不成立 —— 拆源没用。** 把 JS 栏目与静态栏目拆成两个采集源？不行：传输键是**站点**权威，同站两个源共享同一份 `access`，render 还是同一个值。除非不归属站点，但那就丢掉整个台账（解析/授权域/风控/健康度）。**没有可用绕法，这才是缺口成立的证据。**

## 4. 设计

### 4.1 配置层：URL 行新增 `fetch_override`（**不要塞进 `parse_override`**）

- `_URL_EDITABLE_KEYS` 加 `"fetch_override"`；新归一函数 `_normalize_url_fetch`，**声明式语义**与 `_normalize_site_parse` 逐字同口径（空/非法 = 不声明、不落键）。
- **白名单只有两个键**：`render` + `render_scope`。其余传输键（`rate_per_min`/`timeout`/`retry`/`proxy`/`proxies`/`legacy_tls`）**一律不收** —— 那些才是真·出口风控，本方案刻意不碰。
- **为什么不塞进 `parse_override`**：那个块的一切都走 `_normalize_site_parse` → `_RUNTIME_PARSE_KEYS`，进的是**解析**语义（还有跨站快照那套）。把传输键混进去等于把刚分好的两层又搅在一起，后人读配置时必然误判。**独立键，独立白名单。**

### 4.2 规则层：URL 规则带 fetch 子块，站点上收在这里让位

- `_url_override_rules`（`access.py:150`）产出的规则从 `{urls, parse, origin}` 扩成 `{urls, parse, fetch, origin}`，`fetch` 来自该行的 `fetch_override`。
- `_apply_ledger_rules`（跨站装配源）同步 —— 它复用的是同一套 URL 规则构造，**漏一处 = 装配源上这个特性静默失效**（同 v0.58 的 `_rules_of` 之坑）。
- 引擎侧新增 `_resolve_fetch_for(url, fetch_cfg, rules)`，与 `_resolve_parse_for` 同形：`站点档（已在 effective_source 合并进 base）∪ URL 规则`，URL 规则**恒优先**。
- ⚠️ **这是对 B 轮契约的一处有边界的松绑，必须在文档与代码注释里写清**：只松 `render` / `render_scope` 两个键，只在**显式声明**时生效，其余传输键一律不动。理由与 v0.58 同 —— 站点档是**默认**，入口链接的显式声明是**单 URL 定制**；站点配置一次覆盖全站，单栏想特殊就配那条入口。

### 4.3 引擎层：逐 URL render + 详情页旁挂继承

- `render` / `render_scope` 现在是**实例级**读一次（`engine.py:875/881`），随后构造 fetcher（`engine.py:905`）。改为在**列表阶段逐 URL 解析**。
- **详情页继承**：URL 规则匹配的是**种子**，而详情页是运行时发现的。照 `detail_parse` 的既有做法（**仅同 host 继承**）建一张 `detail_render` 旁挂表 —— 同一栏目发现的详情页沿用该栏目的渲染设定。**不做跨 host 继承**（与 `detail_parse` 同边界）。
- `_get(url, *, render=...)` **本来就逐调用接 render 参数**，所以出口不是拦路虎 —— 真正的活在下一条。

### 4.4 并发窗口 —— **真正的工作量与风险都在这里**

现状（`engine.py:1287-1299`）：`render` 决定 `window_n = _window_for(bool(render))` —— **开渲染 = 整轮串行**（因为 renderer 惰性初始化有竞态、浏览器池全局 cap=5、并发会开多个浏览器）；`render_scope="list_only"` 时详情阶段才显式传 `render=False` + 并发窗口拿回并发。

逐 URL 渲染把这个「按**阶段**算一次」的窗口模型打散：同一轮里渲染页必须单飞、静态页可以并发。两条形态：

- **(a) 按链分组（推荐）**：种子按生效 render 分成「渲染组 / 静态组」，**组间串行、组内各按各的窗口口径**跑。它**不破坏**「渲染页恒不进并发窗口」这条既有硬不变量，改动面小、可预期。代价：预算/去重/反爬计数的跨组共享要重新对一遍（这些本来就在同一轮闭包里，改的是循环结构而非语义）。
- **(b) 逐页判定**：`_fetch_window` 里逐 URL 查 render，遇渲染页把在飞窗口降到 1。粒度最细，但把 in-flight 窗口的不变量打散（现「渲染页不进并发窗口」是硬约束），**不推荐**。

### 4.5 预览 / 合规口径自查

- **试抓预览**：`force_render` 现在写进 `fetch.render`（`routes.py:1199-1205`）后走 `effective_source`。改为逐 URL 后，预览的「浏览器渲染」按钮语义要跟着改成「对本次种子的生效 render 置位」，且面板要能显示**这次实际用没用渲染**（`stats.render_degraded` 已有，复用）。
- **合规探测**：`compliance._httpx_fetcher` **不渲染**（探测恒 http 级），故**不需要同步** —— 这一点与 `legacy_tls` / POST 那两个坑**不同**，别照抄那两条的结论。但要复核 `_selector_check` 对 render 源「从窄」的既有口径是否需要补一句提示。

## 5. 关键决策与坑

1. **治理面**：入口链接级 render 是「单 URL 覆盖站点默认」。为防止它**偷偷绕过站点风控**（站点因渲染太慢/被封而关掉渲染，某条链接又开回来），**必须在站点档案的入口链接列表里把「本条已声明渲染覆盖」显性标出来**，让站点管理员看得见。不做这个标记，事后排查「这站明明关了渲染为什么还有浏览器在跑」会非常难。
2. **只带两个键**（§4.1），别顺手把 rate/timeout/proxy 也放进去 —— 那才是站点风控的核心，松了就是另一个量级的问题。
3. **装配源漏一处就静默失效**（§4.2），与 v0.58 的 `_rules_of` 同形。
4. **`headless`/浏览器池并发口径**：分组跑（§4.4-a）意味着浏览器池可能在一轮内被不同组反复借用 —— 池是惰性初始化 + 全局 cap 5，需要复核「组间切换不复用脏上下文」。
5. **不触发重审批**：站点档改 render 今天就不触发源重审批，URL 级**保持一致**（render 改的是「怎么取」，不是「取什么」）。
6. **快照/落库不受影响**：`effective_source` 本来就只作用于运行源，持久化仍是存储源（`access.py:258` 的既有约定）。

## 6. 逐文件改动清单

| 文件 | 改什么 |
|---|---|
| `crawl/data_source_store.py` | `_URL_EDITABLE_KEYS` 加 `fetch_override`；新 `_normalize_url_fetch`（仅 `render`/`render_scope`，声明式）；URL 行归一/回写两处同步 |
| `crawl/access.py` | `_url_override_rules` 产出带 `fetch` 子块；`_apply_ledger_rules` 同步；新增 `_resolve_fetch_for` |
| `crawl/engine.py` | 列表阶段逐 URL 解析 render；**按链分组**重排（§4.4-a）；`detail_render` 旁挂继承；`window_n`/`_window_for` 的调用点重推 |
| `crawl/routes.py` | 预览 `force_render` 语义随逐 URL 调整；面板回传实际渲染与否 |
| `crawl/compliance.py` | **零改动**（探测恒 http 级；复核提示文案即可） |
| `frontend-crawl/src/components/UrlLinkEditor.vue` | 入口链接行内编辑加「渲染」选择（关闭 / 全部页面 / 仅列表页） |
| `frontend-crawl/src/components/DataSourceDetailDrawer.vue` | 入口链接列表加**渲染覆盖标记**（§5.1 的治理面） |
| 测试 | 逐 URL render 解析、站点让位边界（只松两个键）、详情页同 host 继承、分组窗口不变量、装配源路径 |
| 文档 | `docs/archive/crawler-capability-report.md` §9 该条改标；`docs/archive/crawl-template-sop.md` 补用法 |

## 7. 工作量

**~3.5–4.5 人日**：配置层 ≈ 0.5–0.75；规则层 ≈ 0.5；**引擎分组与窗口重推 ≈ 1.5–2（大头，也是风险所在）**；预览口径 ≈ 0.25；测试 + 文档 ≈ 0.75–1。

**判断建议**：如果没有一个**真实的同站多栏目渲染需求不同**的站点，这条不该现在做 —— 它是为「解析已下沉、传输没跟上」这个不对称补的一块，而不是已知痛点。有实站再动。

## 8. 落地后验证清单

1. 站点档 render 关 + 某入口链接声明 `render=playwright` → **该链接渲染、同站其余链接仍静态**。
2. 站点档 render 开 + 某链接声明 `render=""`（显式关闭）→ 该链接静态、其余渲染。
3. 未声明 `fetch_override` 的链接 → **逐字节沿用站点档**（默认路径零变化）。
4. `rate_per_min`/`timeout`/`proxy`/`legacy_tls` 写进 `fetch_override` → **被丢弃**（白名单只有两个键）。
5. 该链接发现的详情页 → 同 host 继承渲染设定；跨 host 不继承。
6. 渲染组与静态组同轮跑 → 静态组仍拿到并发窗口；渲染页单飞（浏览器池不被并发打爆）。
7. 跨站装配源（`parse_from_ledger=true`）路径同样生效（§4.2 的漏改点）。
8. 站点档案入口链接列表能看出「本条有渲染覆盖」。
