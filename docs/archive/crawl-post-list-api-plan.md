# 直连 POST 列表接口（绕过页面）—— 方案 · 决策记录

> ✅ **状态：已落地**（`014b138`，v0.62→v0.67 整批）。
> ⛔ **「暂不实施」那条口径已作废 —— 别照着本文件重做一遍。** 下面留作**设计期决策记录**
> （为什么这么设计、边界在哪、明确不做什么），**不是待办**。
>
> **落地判据**（2026-09-24 核）：`crawl/engine.py::resolve_post_request`（`:509`）是**唯一判据来源**，
> 三处读它 —— 列表阶段 `:1794`、试抓诊断 `:1931`、合规探针 `crawl/compliance.py:99`（合规与运行时**同源**）；
> 落库/回读在 `crawl/source_store.py:633/846`。
> **配置键 = `request_method`（必须 `"POST"`）+ `request_body`（非空字符串）**，
> **两个同时声明才算数** —— 半声明按「未声明」处理、退回 GET 路径（`resolve_post_request` 的 docstring 写明了理由）。
>
> ⚠️ 原状态行（2026-09-13 定稿：「方案已出、暂不实施」）｜需求来源：2026-09-11 用户报 `gat.jiangxi.gov.cn`
> 类站点（列表 JS 动态渲染 + POST 取数）；2026-09-13 用户确认「**请求体是静态的**」并定「先出方案挂待办」。
> 前置条目见 `docs/archive/crawler-capability-report.md` §9「列表接口是 POST 的站点不支持」
> （⚠️ 该节对应的那一条**也已经是历史**，同样别当待办）。

## 0. 一句话

给列表页抓取加一条「**用 POST 拿**」的通道：**种子 URL 就是接口地址**，配置里声明请求方法 / 请求体，引擎在列表阶段按它发请求、按 `{n}` 展开翻页。**只做「用 POST 拿」，不做「驱动点击」**（后者另算，见 §4）。

## 1. 背景与判据（为什么现在可做）

**现状**：`crawl/` 出站请求**全是 GET**（唯一 POST 是 `fetcher.py::_do_login` 的一次性表单登录，只为换 Cookie）。`fetcher.fetch(url, *, render=None)`（`fetcher.py:277`）无 method/body；`renderer` 走 `page.goto`（亦 GET，无点击/滚动驱动）。

**JSON 响应解析早已具备**：`list_page` 的 `data_path` / `url_field` / `html_under_json`，翻页的 `{n}` 模板与 `paramJson` 片段（`engine.py::_expand_page_url`，改的是 URL query —— 仍是 GET）。**缺的只是「用 POST 去拿」这一件事。**

**可做的判据（用户 2026-09-13 已确认）**：

| 三问 | 结论 | 影响 |
|---|---|---|
| ① POST 由页面自身 JS 发出、结果渲染进 DOM？ | 该站**不是**（能拿到裸接口） | 走本方案；若是，`render=playwright` + `list_page` 选择器**零代码可解** |
| ② 翻页也是 POST（点按钮触发）？ | **不是**，页码在静态请求体里 | 本方案可解；若是，POST 支持也救不了（要点击驱动 → §4） |
| ③ 请求体是否静态、页码能否挪进 URL？ | **静态**；页码在 body 里，挪不进 URL | 本方案核心场景：**body 带 `{n}`** |

### 1.1 实站证据（2026-09-13 补，本方案**第一个真实站点**）

**广西公安厅**（站点 `sds_b6d79a928564` / 源 `cs_b456d8c240e6`）政策文件栏目
`http://gat.gxzf.gov.cn/xxgk_68662/fdzdgknr/bmwj/` —— 列表是 Vue 渲染的 `<table>`，
行模板为 `<tr v-for="(item,index) in tableList" @click="toDetail(item)">`，**渲染后 `<a href>` 数为 0**
（实测 `a[href]`=0、`div.data-table li a`=0）。故：

- 现配置（`render=playwright` + 选择器）**即便渲染成功也抽不出任何链接** —— 没有 `<a>` 可抽。
  这不是选择器写错，是「行靠 `@click` 导航」的形状（**点击驱动**，本方案 §4 明确不做）。
- 真正可行的只有本方案：**绕过页面直连接口**。

实测接口契约（`httpx` 裸打，无需 Cookie / 渲染）：

| 项 | 实测 |
|---|---|
| 端点 | `POST http://gat.gxzf.gov.cn/irs/front/list` |
| GET 该端点 | **`{"success":false,"msg":"Request method 'GET' not supported","code":1000}`** → **POST 是硬要求**，无 GET 等价物 |
| 请求体 | `{code, tableName, granularity, searchFields, sorts, customFilter}` —— **全静态**（模板见该站 `/imagesq/pul-agt/temPolicyLibrary/js/formatParams.js`） |
| 翻页 | `pageNo` / `pageSize` **在 body 里**；实测 `pageNo=2,pageSize=5` 返回**另一批**记录（真翻页）；`pageSize=100` 被钳到 **20**（上限 20） |
| 响应 | `data.list[]`，每条含 **`doc_pub_url`（绝对 URL，直指详情页）** + `f_2023419305471`(标题) / `f_2023419659396`(日期) / `channel_id` 等 |
| **`total`** | ⚠️ **响应里没有**（`data` 非 list 字段只有 `spendTime`）→ 翻页终止**只能**靠「本页条数 < pageSize」，见 §2.3 |
| 详情页 | **静态**（HTTP 200 / 68KB / `<h1>` 有标题）→ 落地后该栏 `render` 可**整列关掉** |

**结论**：这个站把 §1 的三问全部落在「本方案可解」那一列，而且**只有**本方案可解 ——
它同时是 POST-only、body 静态、详情静态。落地时的配置形状：

```text
种子 URL      = http://gat.gxzf.gov.cn/irs/front/list
request_method= POST
request_body  = {…, "pageNo": "{n}", "pageSize": 20}
data_path     = data.list
url_field     = doc_pub_url
render        ← 可关（详情页静态）
```

## 2. 关键设计决策

### 2.1 请求方法 / 请求体登记在 `parse` 层，且进 `_RUNTIME_ONLY_PARSE_KEYS`

新增两个键：`request_method`（`""`/`"GET"` = 默认，`"POST"` = 直连）与 `request_body`（字符串，可含 `{n}`）。

**为什么在 `parse` 而不在 `fetch` 的 `_TRANSPORT_KEYS`**：

- **种子 URL 本身就是接口地址** —— 请求形态跟着种子走，属「怎么取这个列表」的领地，与 `data_path`/`url_field` 同一族；
- **body 的 `{n}` 是 `paramJson` 的直系亲属**（都在回答「怎么翻页」），放一起才不割裂；
- **自动继承「入口链接 > 站点 > 源级」三层优先级**（`_normalize_site_parse` 走 `_RUNTIME_PARSE_KEYS`）—— 同站不同栏目打不同接口，这是常态需求；
- **不进 `_TRANSPORT_KEYS` 就不会被 `_strip_transport` 在「归属」时剥掉**（已归属源仍可配）。`headers` 是同一先例：在 `_CREDENTIAL_KEYS` 里、不属 `_TRANSPORT_KEYS`，归属后保留。

**为什么进 `_RUNTIME_ONLY_PARSE_KEYS` 而不是 `_SITE_PARSE_KEYS`**：`_SITE_PARSE_KEYS` 会进 `_normalize_parse_rules` 产出的**跨站装配规则快照**（每个 `parse_rules` 条目都带一份）。请求体可能含 token，进快照等于把凭据复制进同域每条源的配置、且**不经任何脱敏**（`routes._SENSITIVE_FIELDS` 覆盖不到 `parse_rules`）。`_RUNTIME_ONLY` 仍完整支持站点层 `parse_default` 与入口链接层 `parse_override`（`_normalize_site_parse` 迭代的是 `_RUNTIME_PARSE_KEYS` = 两者并集），只是装配源用不上 —— 与 `max_pages`/`attachment_mode` 今天的处境相同。

> ⚠️ 落地时**必须同步改** `source_store.py:544` 上方那段注释：现文案把 `_RUNTIME_ONLY_PARSE_KEYS` 定义为「抓取**行为**键」。请求形态语义上是**结构性**的，只是**因可能带凭据而刻意不进快照** —— 注释要如实说明这一点，否则后人会按「行为键」去理解它。

### 2.2 只在**显式非默认路径**上多传 kwarg（否则打挂全部注入桩）

`engine._get`（`engine.py:946`）是抓取唯一出口，其 docstring 已写明纪律：注入的抓取器桩签名普遍是 `fetch(url)`，**无条件带 kwarg 会把它们全打挂，也让默认路径不再逐字节等价**。附件路径正是按这个纪律做成**兄弟方法** `fetch_bytes` 的（`engine.py:968-970` 注释）。

照此：`fetcher.fetch(url, *, render=None, method="GET", body=None)`，`_get` 里

```python
elif render is None:
    if req is None:                      # 默认路径：逐字节等价，一个 kwarg 都不多传
        status, body_ = await fetcher.fetch(url)
    else:
        status, body_ = await fetcher.fetch(url, method=req[0], body=req[1])
```

**`req` 怎么进 `_get`**：`_get` 是闭包，被通用窗口驱动 `_fetch_window`（`engine.py:1301`，四个阶段共用）调用。最小侵入形态是给二者各加一个**可选**参数：

- `_get(url, *, render=None, raw=False, request=None)`；
- `_fetch_window(..., request_of=None)`：`req = request_of(url, meta) if request_of else None`，再 `_get(url, render=render, request=req)`；**只有列表阶段传 `request_of`**，其余三阶段（整站/详情/sitemap）不传 → 恒 None → 旧路径。

请求形态是**逐 URL** 的（CSS/静态多种子并发分支里多个种子的页交错在 `work` 队列中，见 `engine.py:1694`），故列表阶段在**入队时**就把 `url → (method, body)` 记进一张旁挂表，`request_of` 查表返回。（具体签名落地时定，**不变量**是上面那两条：默认路径零变化、只有显式声明才多传。）

### 2.3 请求体的 `{n}` 翻页 —— **别复用 `_is_paramjson_pagination`**

页码在 body 里的站点，URL 恒定、`parse.pagination` 可能为空。约定：

- `request_body` 含页码占位（`_PAGE_PH_RE` **search**，不是 fullmatch）时，**body 自己就是翻页驱动**：第 n 页 = `seed` 原位 + body 里的 `{n}` 求值（复用 `_render_page`，故 `{n-K}` 偏移同样生效，与 URL 模板同一口径）。
- 此时 `parse.pagination` **留空** = 不用 URL 模板翻页，页数只由 `resolve_list_pages(parse_cfg)` 的预算决定（种子 = 第 1 页 → 第 n 页 body 的 `{n}` = n）。

**两个坑必须钉死**：

1. **不要**把 body 丢给 `_is_paramjson_pagination` —— 它的判据是「以 `{` 开头」，而 `{"pageNo":{n}}` **正好以 `{` 开头**，会被当 JSON 片段走 `_paramjson_page_url` 改写 URL query，**静默不翻页**（同 `pagination_lint` 记录的「`{n}` 单独成串被当 paramJson → 静默死」）。
2. **不要**把 `pagination_lint._bare_placeholder` 的护栏套到 body 上 —— 那条护栏的前提是「模板必须有可替换**落点**」；body 全是占位（如 `{"page":{n}}`）恰恰是最正常的写法。

### 2.4 `compliance._httpx_fetcher` 必须同步（否则「抓得到、批不下来」）

`compliance.py:31-59` 的可达性预检是 `resp = await client.get(url, headers=req_headers)` —— **GET-only 探针**。只答 POST 的接口被 GET 探 → 405/404 → 判**不可达** → 自动合规检查不通过 → **源批不下来**。（与 `legacy_tls` 之坑完全同形：引擎能抓，合规自建的 client 抓不到。）

修法：探针读该种子生效 parse 的 `request_method`/`request_body`，声明了 POST 就用 POST 探（body 同样做 `{n}=1` 求值）。robots 检查维持 GET（robots.txt 本身就是 GET 资源）。

## 3. 逐文件改动清单

| 文件 | 改什么 |
|---|---|
| `crawl/fetcher.py` | `fetch` 加 `method="GET"` / `body=None`；POST 分支走**同一套**重试 / 代理池 / 302 黑名单事前拦 / 编码解码链路，**不得**另起一条裸请求；`Content-Type` 默认 `application/json; charset=utf-8`（可由 `fetch.headers` 覆盖） |
| `crawl/engine.py` | `_get` / `_fetch_window` 各加**可选**参数（§2.2）；列表阶段入队时建 `url → (method, body)` 旁挂表；body 的 `{n}` 求值复用 `_render_page`（§2.3）；**`_get` 的 `render` 分支不受影响** |
| `crawl/source_store.py` | `request_method`/`request_body` 加进 `_RUNTIME_ONLY_PARSE_KEYS`；`_normalize_site_parse` 两个 `elif` 分支（归一：method 白名单 `("", "GET", "POST")` 大小写归一到大写、非白名单 → 不声明；body 非空 str → 原样，空 → 不声明）；`_normalize_parse` 同步；**改 `_RUNTIME_ONLY_PARSE_KEYS` 上方注释**（§2.1） |
| `crawl/compliance.py` | `_httpx_fetcher` 按声明发 POST（§2.4） |
| `crawl/routes.py` | `_sensitive_changed` 加一条 **`parse` 的嵌套特判**（照 `output` 的先例）：仅比 `request_method` + `request_body`，变了 → 触发重审批。**不能**把 `parse` 整个加进 `_SENSITIVE_FIELDS`（parse 常改，会天天误判） |
| `frontend-crawl/src/components/SourceFormModal.vue` | 「列表接口」区（`data_path`/`url_field`/`html_under_json` 一带，约 `:730-740`）加「请求方法」下拉 +「请求体」文本域；`PD_TEXT_KEYS`（约 `:1638`）与 `blank()`（约 `:1427`）补默认值 |
| `frontend-crawl/src/components/LedgerParseEditor.vue` | 同一对字段（台账层 + 入口链接覆盖两处都要能配，否则 §2.1 的三层继承落不了地） |
| `frontend-crawl/src/utils/parseProfile.js` | 新增两个键的 `lpFill`/`lpClean`/`lpMeaningful`/`lpDeclaredCount`/`_rtDisplay` 声明（**照 `attachment_mode` 的清单逐项过**，漏一处就静默不声明） |
| 测试 | `tests/test_crawl_engine.py`（POST 直连端到端 + body `{n}` 翻页 + 默认路径零变化）、`tests/test_crawl_source.py`（两个 normalize 的声明式归一）、compliance 探针单测、前端 `parseProfile.test.js` |
| 文档 | `docs/archive/crawler-capability-report.md` §9 该条改标「已实施」；`docs/archive/crawl-template-sop.md` 补用法 |

## 4. 明确**不做**（边界）

- **不含 Playwright 驱动点击 / 滚动翻页**（§1 三问之②若为「是」即此形态）—— 复杂度高一个量级，另立条目。
- **POST + `render=playwright` 组合不支持**：`renderer` 只会 `page.goto`（GET）。二者同时声明 → **直接拒绝或降级静态**（推荐前者：显式报错好过静默降级成 GET 抓回一页空壳）。
- **不做 `multipart/form-data` / 文件上传**：只支持裸 body（JSON / 表单字符串）。
- **不做凭据脱敏新通道**：v1 的请求体视为**非机密**，文档明写「**别把密钥放请求体**，鉴权走 `fetch.headers` 或 `fetch.login`」。若日后确有带 token 的接口，再照 `headers` 的「读时脱敏 + 写时空值保留」闭环补一条 —— 那是独立一笔，不塞进本次。
- **装配源（跨站 `parse_rules`）不承载本键**（§2.1 的必然推论）。

## 5. 工作量

**最小闭环 ~2–2.5 人日**（与 capability-report §9 的粗估一致）：后端 `fetcher`/`engine`/`source_store`/`compliance` 约 1 人日、前端两处表单 + `parseProfile` 约 0.5 人日、测试与文档约 0.5–1 人日。**风险集中在 `engine` 那条旁挂表的线程/顺序**（要守住「默认路径逐字节等价」）与 **`compliance` 同步**（漏了就是又一次「抓得到批不下来」）。

## 6. 落地后验证清单

1. 默认路径回归：既有 `fetch(url)` 注入桩**全过**（无新增 kwarg 泄漏到默认分支）。
2. POST 直连端到端：种子配 `request_method=POST` + `request_body` → 列表阶段实际发 POST、拿到 JSON → `data_path` 抽条目 → 详情页照常 GET。
3. body `{n}` 翻页：预算 3 → 实际发 3 次（body 的 n = 1/2/3，URL 恒定）。
4. `{n}` 偏移在 body 上同样生效（`{n-1}` 等）。
5. 合规：POST-only 种子**能批下来**（探针同步）。
6. 重审批：只改 `request_body` → 触发重审批；只改 `content_selector` → **不**触发。
7. 前端：三处（源级 / 站点默认 / 入口链接覆盖）都能声明，保存后重开不丢。
