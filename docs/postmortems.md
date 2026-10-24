# 复盘与事故报告（2025-06 ~ 2026-08）

> 按时间倒序归档本项目的复盘报告与线上事故。2026-10-24 由三份独立文件合并，正文逐字保留。
> 新增复盘请直接追加在本文件顶部（标题带日期），⛔ 不要再开新文件。


---

<!-- ⬇️ 合并自 `docs/REVIEW_2025-06-25.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## NL2SQL 前端重构 & 系统优化复盘报告

日期：2025-06-23 ~ 2025-06-25

---

### 一、问题总览

| 编号 | 类别 | 现象 | 严重度 |
|------|------|------|--------|
| P1 | JS 作用域 | 页面空白，Vue 未挂载 | 阻断 |
| P2 | 浏览器缓存 | 改代码不生效，304 | 高 |
| P3 | 线程死锁 | 查询卡死，服务无法响应 | 阻断 |
| P4 | 模型加载阻塞 | 服务启动慢，首次查询超时 | 阻断 |
| P5 | 配置覆盖 | API Key 被打码值覆盖 | 高 |
| P6 | base_url 错误 | LLM 调用 401 | 中 |
| P7 | Vue 模板编译 | SyntaxError: Invalid token | 中 |
| P8 | ChromaDB 维度 | 测试残留 64 维冲突 | 中 |
| P9 | 服务终止 | Ctrl+C 无法停止 | 中 |

---

### 二、逐个分析

#### P1：页面空白 — JS 作用域链断裂

**现象**：打开页面后一片空白，Console 报 `QueryStore is not defined`、`AppStore undefined`

**根因**：

1) 多个 `<script>` 标签中 `const { reactive } = Vue` 冲突。浏览器解析多个 script 标签时，顶层 `const` 属于同一个全局声明空间，第二个文件报 `Identifier 'reactive' has already been declared`。

2) 为解决 const 冲突，把 store 外包 `{ }` 块作用域，`const AppStore = reactive(...)` 变成块内变量。虽然后面 `window.AppStore = AppStore` 设置了全局属性，但其他文件里裸写 `AppStore` 访问不到。

3) Vue 组件模板通过 `setup() return { App, Q }` 返回的值只对根组件有效，子组件通过模板作用域链拿不到。

**修复过程**：

| 尝试 | 结果 |
|------|------|
| `const` → `var`（允许重复声明） | ✅ 解决重复声明 |
| 去掉块作用域 `{}` | ✅ 全局可访问 |
| `app.mixin({ computed: { App() { return window.AppStore } } })` | ✅ 子组件也能用 |
| `var App = window.AppStore` 在 app.js 顶部桥接 | ✅ 组件 JS 代码能用 |

**最终方案**：
- store 文件用 `var` 声明，自动全局 + 允许重复
- app.js 顶部 `var App = window.AppStore, Q = window.QueryStore` 桥接
- `app.mixin` 注入 computed 确保所有组件模板访问

---

#### P2：浏览器缓存欺骗

**现象**：改了 JS/CSS，F5 刷新后还是旧行为，Network 显示 304 Not Modified

**根因**：浏览器的协商缓存。URL 不变时，浏览器发 `If-Modified-Since` 请求头，服务返回 304 表示"没变，用缓存"。但实际文件已更新。开发阶段频繁改文件，最容易被缓存欺骗。

**修复**：所有静态资源引用加版本号 `?v=N`，每次变更 N+1。index.html 中所有 `<script src>` 和 `<link href>` 末尾带 `?v=69`。

**教训**：开发时务必开 DevTools → Network → "Disable cache"。或使用无痕窗口。

---

#### P3：死锁 —— `Lock()` 不可重入

**现象**：查询日志停在 "Step 2a: getting fewshot retriever..."，终端无后续输出。health 请求全部 pending。服务完全无响应。

**根因**：租户实例缓存 `_get_tenant_instance()` 使用 `threading.Lock()`（不可重入锁）。当 factory 函数内部又调用 `_get_tenant_instance()` 时（如创建 FewShotRetriever 时又调用 `_get_fewshot_store()`），同一线程尝试获取已持有的锁，死锁。

调用链：
```
_get_fewshot_retriever()
  → _get_tenant_instance("fewshotr", tid, factory)   ← 获取 _t_cache_lock
    → factory()
      → _get_fewshot_store(tid)
        → _get_tenant_instance("fewshot", tid, ...)  ← 再次获取 _t_cache_lock → 死锁！
```

**修复**：`threading.Lock()` → `threading.RLock()`（可重入锁）

`RLock` 允许同一线程多次 acquire，只要 release 次数匹配即可。这是 Python 多线程编程的经典陷阱。

---

#### P4：嵌入模型加载阻塞事件循环

**现象**：服务启动后 health/config 请求一直 pending，首次查询卡 30 秒+

**根因**：`SentenceTransformer(model_name)` 在以下时机同步调用：

1. （早期）启动 lifespan 中预加载 —— 阻塞启动过程，Ctrl+C 无效
2. `SchemaRetriever.__init__` → `create_embedding_provider()` 同步创建
3. `FewShotRetriever.__init__` → 又一个 `create_embedding_provider()` 重复创建
4. health 检查中 `provider.embed_single("health check")` 触发模型首次加载
5. 加载过程联网请求 HuggingFace（hf-mirror.com → huggingface.co），网络慢时超时

**修复过程**：

| 步骤 | 改动 |
|------|------|
| 1 | 去掉 lifespan 中的同步预加载 |
| 2 | 模型改为 `_get_model()` 懒加载（首次 embed 时） |
| 3 | health 检查不再实际调用 embed，只检查配置 |
| 4 | 设置 `HF_HUB_OFFLINE=1` 强制使用本地缓存，禁止联网 |
| 5 | Schema 和 FewShot 共享同一个 provider 实例 |
| 6 | FewShotRetriever 改为延迟初始化（`_ensure_init()`） |
| 7 | lifespan 中用 `asyncio.create_task()` 后台预热模型 |

---

#### P5：配置覆盖 —— 打码值写回 .env

**现象**：API Key 突然失效，401 错误

**根因**：设置面板 GET `/api/v1/admin/config` 返回敏感字段时打码（`sk-6***2161`）。用户在面板点"保存"，PUT 端点把打码后的值写入了 `.env` 文件。下一次启动时 `pydantic-settings` 从 `.env` 读取到打码值，覆盖了 `config.py` 里的真实值。

**优先级链**：`.env` > `config.py` 默认值

**修复**：
1. `.env` 文件改回真实 Key
2. PUT 端点加 `"***" in val` 检测，打码值不写入

---

#### P6：DeepSeek base_url 缺少 `/v1`

**现象**：LLM 调用返回 401 `Authentication Fails`

**根因**：配置中 `OPENAI_BASE_URL=https://api.deepseek.com`（缺少 `/v1`）。LangChain 的 `ChatOpenAI(base_url=...)` 拼接 URL 为 `{base_url}/chat/completions`，结果为 `https://api.deepseek.com/chat/completions`。但正确的 OpenAI 兼容端点是 `https://api.deepseek.com/v1/chat/completions`。

**修复**：`config.py` + `.env` 中 `OPENAI_BASE_URL` 改为 `https://api.deepseek.com/v1`

---

#### P7：Vue 模板编译 SyntaxError

**现象**：`VM149:62 Uncaught SyntaxError: Invalid or unexpected token`

**根因**：组件 `template:` 使用反引号字符串，内部包含 `${}` 模板插值或特殊 Unicode 字符。Vue 编译为 render function 时，某些字符组合导致生成无效 JavaScript。

**修复**：将复杂模板改用单引号 `'...'` 并转义内部引号。

---

#### P8：ChromaDB 维度不匹配

**现象**：`Collection expecting embedding with dimension of 64, got 384`

**根因**：测试用例使用 `MockEmbeddingProvider(dimension=64)`，运行后 ChromaDB 数据持久化在 `data/chroma/`。生产环境使用 `SentenceTransformer('all-MiniLM-L6-v2')`（384 维）。维度不匹配导致 upsert 失败。

**修复**：
1. 手动删除 `data/chroma/` 重建
2. `index_tables()` 中 catch 维度错误 → 自动删旧 collection → 重建

---

#### P9：Ctrl+C 无法终止服务

**现象**：终端 Ctrl+C 无效，必须 `kill -9` 强杀

**根因**：Python 主线程被同步 I/O（模型加载、ChromaDB 初始化）阻塞期间，SIGINT 信号无法被处理。

**修复**：
1. 消除所有同步阻塞（见 P3、P4）
2. 创建快捷别名 `alias k8="lsof -ti:8000 | xargs kill -9"`

---

### 三、技术教训

1. **浏览器缓存害死人**：开发态必须加版本号或 disable cache
2. **`threading.Lock` vs `RLock`**：只要 factory 内可能嵌套调用，必须用 RLock
3. **`.env` 优先级高于 config.py 默认值**：pydantic-settings 的加载顺序是 OS 环境变量 > .env > 代码默认值
4. **设置面板保存要过滤打码值**：前端拿到的 `sk-6***2161` 不能写回
5. **多个 `create_embedding_provider()` 重复创建**：应该全局共享一个实例
6. **health 检查必须轻量**：不能触发模型加载等耗时操作
7. **静态文件需要版本号**：`?v=N` 是最简单的缓存控制

---

### 四、关键文件改动清单

| 文件 | 改动 |
|------|------|
| `static/js/stores/app-store.js` | `const`→`var`；去块作用域；加 Token 拦截器 |
| `static/js/stores/query-store.js` | `const`→`var`；去块作用域 |
| `static/js/app.js` | 全局桥接；模板单引号化；mixin 注入；组件恢复 |
| `static/index.html` | 版本号 `?v=N`；回归基础结构 |
| `api/routes.py` | `Lock()`→`RLock()`；共享 provider；加步骤日志 |
| `embedding/local.py` | 懒加载 `_get_model()` |
| `fewshot/retriever.py` | `_ensure_init()` 延迟 ChromaDB |
| `schema/retriever.py` | 维度不匹配自动重建 |
| `middleware/tenant.py` | JWT scope 存储 |
| `admin/routes.py` | PUT 跳过打码值 |
| `config.py` | base_url 加 `/v1` |
| `main.py` | 后台模型预热 |
| `run.sh` | `HF_HUB_OFFLINE=1` |

---

<!-- ⬇️ 合并自 `docs/postmortem-2026-06-27.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## 复盘报告 — 2026-06-26 ~ 2026-06-27

### 问题 1：v0.4.0 / v0.5.0 缺少 Git Tag

**现象**：`git tag` 只输出 v0.2.0、v0.3.0，无法 checkout 到 v0.4.0 或 v0.5.0。

**原因**：v0.4.0 和 v0.5.0 的代码改动在同一个工作区中连续推进，未及时 `git commit` + `git tag`。

**解决**：
- v0.5.0 提交并打 tag：`git tag -a v0.5.0 -m "..."` 
- v0.4.0 因改动与 v0.5.0 混合无法独立切分，变更记录见 `docs/versions/archive/ARCHIVE-v0.2-v0.9.md`
- 之后每个版本完成后立即 commit + tag

---

### 问题 2：对话消息编辑覆盖失效

**现象**：点击消息 ✏️ 编辑问题后重新查询，原消息未被覆盖，出现重复或错位。

**根因**：
1. `msg-question` 组件未收到自己在 `messages` 数组中的索引，`confirmEdit` 用 `findIndex(m => m.type==='result')` 全局搜索第一个 result，多轮对话时定位到错误的 Q/A 对
2. `doQuery` 的 `replaceMode` 逻辑未校验 `replaceIdx` 是否合法（如指向 error/hist-sql 等非 result 消息），导致降级丢失

**解决**：
- `index.html`: `v-for` 改为 `(m, i)`，传 `:index="i"` 给 `msg-question`
- `app.js` `confirmEdit`: `_replaceIdx` 改为 `this.index + 1`（result 紧跟在 question 后）
- `query-store.js` `doQuery`: 新增 `replaceIdx` 合法性校验，不合法时降级为正常新增

---

### 问题 3：DeepSeek API 频繁重试

**现象**：
```
Retrying request to /chat/completions in 0.467805 seconds
Retrying request to /chat/completions in 0.904045 seconds
```

**根因**：v0.5.0 新增解读+追问后，每次查询产生 3 次 LLM 调用（SQL 生成 + 解读 + 追问），全部使用同一模型 `deepseek-chat`，短时间内并发触发 DeepSeek 限流（429）。

**解决**：
- `LIGHT_MODEL` 从 `deepseek-chat` 改为 `deepseek-v4-flash`（更快更便宜）
- 分工：SQL 生成用 `deepseek-chat`（主模型），解读+追问用 `deepseek-v4-flash`（轻量模型）

---

### 问题 4：系统配置 LLM 测试持续失败

**现象**：系统配置 → 测试 LLM 连接 → 一直报连接失败。

**排查过程**：
1. curl 直接调用 DeepSeek API → ✅ 成功（排除 API Key 和接口问题）
2. Python `openai` SDK 调用 → ❌ SSL 握手超时
3. Python 原生 `ssl.wrap_socket` → ✅ 成功（排除系统 SSL 库问题）
4. `httpx.Client()` 默认参数 → ❌ SSL 失败
5. `httpx.Client(transport=httpx.HTTPTransport(retries=0))` → ✅ 成功
6. `httpx.Client(trust_env=False)` → ✅ 成功

**根因**：macOS 系统代理 `127.0.0.1:29290` 已开启但代理服务已停止。httpx 默认 `trust_env=True` 读取系统代理，所有请求路由到已失效的代理端口导致 SSL 握手超时。curl 不经过系统代理故不受影响。

**解决**：
- `llm/langchain_agent.py:_build_llm`：添加 `http_client=httpx.Client(trust_env=False, timeout=60.0)`
- `admin/routes.py:test_llm_connection`：同上，`trust_env=False, timeout=15.0`
- `max_tokens=10` → `50`，`llm.invoke()` → `await llm.ainvoke()`

**建议**：关闭 macOS 系统代理（系统设置 → 网络 → 高级 → 代理），一劳永逸。

---

### 问题 5：缓存命中后仍消耗大量 Token

**现象**：缓存命中时只跳过 SQL 生成（省 ~1500 tokens），SQL 仍然执行、解读仍然生成。

**分析**：
```
Cache Hit 实际节省：
  Step 3. LLM 生成 SQL → ⏭️ 跳过（省 ~1500 tokens）
  Step 6. DB 执行       → ✅ 照常（数据可能变化，必须执行）
  Step 6.5. 结果解读     → ✅ 照常（数据变了结论也不同）
  Step 7. 推荐追问       → ✅ 照常
```

**结论**：这是正确设计。缓存的是 SQL 模板，不是数据结论。对高频重复问题（"昨天的订单总数"）有效节省 SQL 生成成本，但保证洞察永远基于最新数据。

---

### 经验教训

| 教训 | 改进措施 |
|------|----------|
| 版本号与 Git 同步 | 每个语义化版本完成后立即 `git commit` + `git tag -a` |
| 前端索引传递 | `v-for` 必须带 `(item, index)`，组件需要定位时必须显式传 `:index` |
| LLM 调用成本 | 新增 LLM 调用时评估并发压力，优先使用不同模型分散 |
| httpx 系统代理陷阱 | 服务端应用中 httpx client 统一设置 `trust_env=False` |
| 测试端点健壮性 | 测试端点应使用与生产一致的 http client 配置 |

---

### 问题 6：模板弹窗打开后左侧列表为空，看不到已有模板

**现象**：点击 📝 模板 或 📝 洞察，弹窗左侧模板列表空白，需要点「+ 新建」才能看到编辑区。

**根因**：`watch` 回调里调用了 `async load()` 但没 `await`，模板列表还在加载中就去判断 `tplList.length`，始终为 0，走到 `else newTpl()` 分支。

**解决**：
- 抽取 `_initModal()` 方法，内部 `await this.load()` 确保 API 返回后再判断
- watch 改为 `if(v)this._initModal()`
- save / setDefault / del 方法中 `Q.loadTemplates()` / `Q.loadInsightTemplates()` 加 `await`，确保保存后下拉框同步更新

### 问题 7：模板列表「内置」标记导致 JS 语法错误

**现象**：浏览器报 `Uncaught SyntaxError: Unexpected identifier 'builtin_'`，页面无法加载。

**根因**：Vue 模板字符串为单引号 `'...'` 包裹，内部 `v-if="t.id.startsWith('builtin_')"` 中的 `'builtin_'` 单引号未转义，直接打断了外层 JS 字符串。

**解决**：模板内部改用 `(t.id||'').indexOf('builtin_')===0`，所有字符串统一用 `\'` 转义。Regular JS 代码（methods 内）不受影响，保持 `startsWith('builtin_')`。

### 问题 8：Prompt 模板只有 1 套内置，缺少预设

**现象**：Prompt 模板只有「默认模板」一套，缺少像洞察模板那样的多套预设。

**解决**：在 `prompt/store.py` 新增 3 套内置模板（保守严谨、专家模式、中文友好），与洞察模板对齐为 4 套。Merge 逻辑改为始终合并内置模板，不覆盖用户自定义。内置模板不可删除。

---

<!-- ⬇️ 合并自 `docs/incident-schema-index-2026-08-19.md`（2026-10-24 文档梳理；正文逐字保留，标题降一级） -->

## 事故报告：Schema 索引过期导致检索不到真实表（2026-08-19）

### 1. 现象

查询时报错，SQL 生成了库里不存在的表：

```
[WARNING] octoever.db.connector: ⚠️ 采样 users 失败: (pymysql.err.ProgrammingError)
(1146, "Table 'anti_fraud_case.users' doesn't exist")
[SQL: SELECT * FROM users LIMIT %(lim)s]
```

同时检索日志显示 `Rerank done in 3.1s, kept 5/7 tables` —— 检索命中了表，
但模型生成的 SQL 仍然指向不存在的 `users`。

### 2. 排查过程

#### 2.1 真实库 vs 向量索引对比

| 数据源 | 表 |
|---|---|
| 真实库 `anti_fraud_case`（MySQL） | `case_account`, `case_fund_flow`, `case_info`, `case_suspect`, `case_victim` |
| 向量索引 `default_table_schemas`（ChromaDB） | **`orders`, `users`（2 张 demo 表，库里不存在）** |

#### 2.2 复现（3 个不同问题，检索结果全是 demo 表）

```
query='统计每个受害人的涉案金额' → ['orders', 'users']
query='查询案件嫌疑人的身份证号' → ['users', 'orders']
query='张三的账户余额'           → ['orders', 'users']
```

#### 2.3 排除的怀疑

- **测试污染？** 否。全部测试均使用 `persist_dir=tmpdir`（已逐一核对
  test_schema_retriever / test_fewshot_retriever / test_cache / test_api / test_integration），
  不会写入真实 `./data/chroma`。
- **源码建 demo 表？** 否。`src/` 中无 `orders`/`users` 表创建逻辑（仅有注释示例）。
- 结论：`orders`/`users` 是**历史 demo 配置时期遗留的旧索引数据**，一直没被清除。

### 3. 根因

三层问题叠加：

1. **索引数据过期**：`default_table_schemas` 里只有历史 demo 表 `orders`/`users`，
   真实库的 5 张 `case_*` 表从未进入索引。模型拿到的是 demo 表结构，自然生成
   `SELECT * FROM users`。
2. **`ensure_schema_indexed` 只 upsert、从不清理**：首次查询自动建索引走的是
   `index_tables` 的 upsert 增量写入，历史残留表永远清不掉，持续污染检索。
3. **一致性无校验**：索引是否与当前库表集合一致，没有任何检查；只有 admin
   手动重置才会触发重建，库结构变化（或外部数据变更）后索引不会自愈。

#### 关于 `5/7 tables`

检索到 7 张 → rerank 留 5，说明当时集合里很可能已经是「2 张 demo + 5 张真实」
（首次查询 upsert 把 5 张真实表叠在 2 张 demo 之上）。rerank 保留了 5 张，
但 demo 的 `users`/`orders` 仍在上下文里，模型选中了它 → 执行失败。

### 4. 设计确认（管线上下文确实含表结构）

用户问题经 `POST /api/v1/query` 进入 8 步管线：

```
Step 1  Schema 检索:  问题 embedding → 向量检索 Top-K 表 → Rerank 精排
                      → 每张表 to_prompt_text()（DDL + 样例行）
Step 0  语义匹配片段前置
Step 1.5 业务文档检索结果前置
Step 2  Few-shot 示例
Step 3  用户问题 + 以上全部 → LLM prompt
```

**表结构 + 用户问题确实一起送给了模型。** 本次失败不是设计问题，而是
"垃圾进垃圾出" —— 检索源（索引）数据错了。

### 5. 修复

#### 5.1 数据修复（已执行）

用应用自身代码路径重建索引（`clear_index()` + 从真实库 `index_tables`）：

```
重建后 count: 5
query='统计每个受害人的涉案金额' → ['case_victim', 'case_info', 'case_account', 'case_fund_flow', 'case_suspect']
query='查询案件嫌疑人的身份证号' → ['case_suspect', 'case_victim', ...]
```

demo 表已从索引清除，真实 5 张表就位。

#### 5.2 代码加固（本次新增）

**`src/octoever/schema/retriever.py`**
- 新增 `SchemaRetriever.get_indexed_table_names()`：返回当前索引表名集合（含孤儿句柄自愈）。
- 新增 `SchemaRetriever.rebuild_index(tables)`：**先清空再写入**，杜绝陈旧/演示表残留
  （区别于 upsert 增量写入）。

**`src/octoever/api/deps.py`**
- `ensure_schema_indexed` 每次调用做一致性比对：
  - 已索引表名集合 vs 当前库表名集合；
  - 不一致（新增表 / 删除表 / 残留过期记录 / 索引为空）→ 自动清空重建；
  - 库无表但索引有残留 → 清空索引；
  - 一致 → no-op（稳态开销 ~5ms，实测）。

### 6. 验证

- 新增 7 个回归测试：
  - 检索器级：`get_indexed_table_names`、`rebuild_index` 清除残留表（2 个）；
  - deps 级：首次查询建索引、一致不重建、库新增表触发重建、
    残留 demo 表被清除、空库清空索引（5 个）。
- 全量回归：**594 passed / 2 skipped / 覆盖率 47.13%**（门槛 45%）。
- 真实环境稳态验证：索引与库一致时 `ensure_schema_indexed` 为 no-op，~5ms。

### 7. 后续建议

1. **重启应用**：加载今天的代码加固（含此前的掩码 A/B 修复）。
   索引修复无需重启（运行中应用的自愈逻辑会刷新到新集合）。
2. **运维提醒**：库结构变更后，可通过 `POST /api/v1/schema/index` 手动重建；
   新逻辑会在下次查询时自动检测并重建。
3. 掩码器修复（多值替换污染 + 标识符内嵌数字误掩码）与本次修复
   均待下次重启生效。

### 8. 涉及文件

- `src/octoever/schema/retriever.py`（`rebuild_index`、`get_indexed_table_names`）
- `src/octoever/api/deps.py`（`ensure_schema_indexed` 一致性比对）
- `src/octoever/cache/variable_masker.py`（掩码 A/B 修复，见独立记录）
- `tests/test_schema_retriever.py`、`tests/test_deps_schema_index.py`（新增）
