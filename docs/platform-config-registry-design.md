# 平台配置注册表 + 前端可改配置 —— 设计稿（2026-10-25）

> **目标**（用户原话的转述）：以后不再进服务器改配置文件；运维类配置尽量都在前端改，
> 改完**不用重启**。
>
> 本文是**设计稿**，⛔ 不含实现。落点：用户中心 → **平台配置**（`tab==='config'`，
> 2026-10-25 已建，首批住户是提示词灰度）。

---

## 0. 先给结论（三句话）

1. **可行，但只能到「约九成」**。端口 / 元库地址 / 加密密钥 / JWT 签名密钥这类
   **自举与安全**配置必须留在 `.env`，其中一部分必须重启 —— 这不是偷懒，是顺序问题：
   读配置本身需要先连上库、先有密钥。
2. **真正的成本不是加一个写接口，而是"读点"**：`Settings` 有 **225 个字段**，
   全仓 **597 处** `settings.X` 直读，今天只有 **7 个消费点**走 DB 覆盖。
   逐个改读点不现实 ⇒ 方案是给 `settings` 换成**只读代理**，读点零改动。
3. **不是所有字段都能"改了立刻有效"**：有 **19 处**在 import / 建 app 时就读了值
   （见 §2.3）。这些字段要么改成调用时读，要么在注册表里**如实标成"需重启"**。
   标错比不标危险 —— 界面写"已生效"而实际没生效，是本仓最不能接受的失败形状。

---

## 1. 现状实测（2026-10-25，命令可复现）

| 事实 | 数字 / 锚点 | 怎么测的 |
|---|---|---|
| 配置字段 | **225** | `len(Settings.model_fields)` |
| `settings.X` 直读 | **597**（含注释/文档串） | `grep -rn "settings\." src/octoever --include='*.py' \| wc -l` |
| DB 覆盖消费点 | **7 处**：`mcp_ext/config_store.py`(×2)、`admin/mcp_ext_routes.py`、`utils/prompt_gray.py`、`crawl/template_store.py`、`crawl/settings.py`(×2) | `grep -rn "get_override("`，剔除 `utils/settings_store.py` 自身与 docstring |
| import 期读配置 | **19 处**（见 §2.3） | AST 扫顶层可执行语句 |
| 模块级快照常量 | **4 处**（见 §2.3） | `^[A-Z_]+ *= *settings\.` |
| 派生 property | **4 个**（见 §2.2） | `grep -n "@property" config.py` |
| 进程模型 | **单进程**：`python -m octoever.main` → `uvicorn.run(..., reload=False)`（`main.py:856`） | `Dockerfile:154` + `main.py:801` |
| 配置存储表 | `platform_settings(setting_key PK String(64), value Text, updated_at)`（`models/core.py:152-165`），**无 tenant_id** | 读模型 |

**结论**：今天的"可热改"是**特例**（7 个功能各自造了一套 override），不是平台能力。

### 1.1 已经动态的那部分（不在本设计范围内，只做登记）

空间能力开关、`agent_config`（轮数 / 场景 / 记忆 / 上传技能）、爬虫设置与模板、
告警渠道、治理策略（RLS / 列权限 / 分级 / 标注）、MCP 外部服务、提示词灰度 ——
这些都是**产品配置**，已经按各自领域落在 DB / 文件里，有自己的界面。
本设计要收口的是**另一类**：`config.py` 里的 **运维/平台参数**。

---

## 2. 关键设计判断

### 2.1 注册表（唯一真值源）

新增 `src/octoever/settings_registry.py`：

```python
@dataclass(frozen=True)
class SettingSpec:
    name: str                                   # 必须等于 Settings 的字段名
    group: Group                                # 界面板块（固定枚举，见 §3.1）
    subgroup: str = ""                          # 板块内二级分组（可空）
    apply: Literal["hot", "rebuild", "restart", "bootstrap"]
    scope: Literal["platform", "tenant", "env_only"] = "platform"
    secret: bool = False                        # 值含凭据 ⇒ GET 永不回明文
    writable: bool = True                       # False = 只展示不可改（附 reason）
    reason: str = ""                            # 不可改 / 需重启的原因（给人看的）
    on_change: Callable[[], None] | None = None # apply="rebuild" 时必须给

GROUPS = ("模型与提示词", "检索与向量", "查询与执行", "智能调度",
          "数据采集与提取", "安全与访问", "通知与巡检", "服务与存储")   # 顺序 = 界面顺序
```

🔴 **板块也是注册表字段，⛔ 不是前端写死的一张映射表**：
`group` / `subgroup` 由后端下发，前端只负责按 `GROUPS` 顺序渲染。
理由有两条，都是本仓踩过的：
① 前端再抄一份"字段→板块"映射 ⇒ 两处漂移，新字段必定漏（与 `CATEGORY_ORDER`
手工同步是同一类债，但那边只有 11 个板块、这边有 225 个字段，必须避免）；
② 没有 `group` 的字段在界面上**无处可去** ⇒ 必须由闸门挡在写入前，而不是渲染时兜底。

四档语义：

| apply | 含义 | 谁负责 |
|---|---|---|
| `hot` | 下一次读即生效 | 代理解析 |
| `rebuild` | 值生效，但**必须重建句柄**（LLM 客户端 / 连接池 / 缓存表） | 注册表的 `on_change` |
| `restart` | 只能重启进程 | 界面写明；写完只提示"重启后生效" |
| `bootstrap` | 连"读配置"都依赖它（元库地址、密钥、端口） | 界面**只读**展示 |

🔴 **闸门 1（覆盖完整性）**：`tests/test_settings_registry.py` 断言
`set(REGISTRY) == set(Settings.model_fields)`。
新增一个配置字段却没分类 ⇒ **红**。这是本仓"为空必须给原因"的同一纪律：
**没有默认 hot**，漏登记就是测试失败，而不是悄悄获得一个假的可热改。

🔴 **闸门 2（import 期读点）**：AST 扫 `src/octoever` 顶层语句里对 `settings.*` 的读取，
命中集合必须**逐条**在注册表里被标为 `restart`/`bootstrap`，或该文件已改成调用时读。
不扫注释、不扫函数体 —— 判据是"模块顶层真的执行了这条读"。

### 2.2 写面落地口径：`setattr`，**不用代理**（2026-10-25 修订）

原方案是把 `settings` 换成只读代理，让 597 处读点零改动。**实施时否决了代理**，
理由是两个硬事实：

1. **`__dict__` 分裂**：`Settings` 是 pydantic 实例，真实值在 `__dict__` 里，而
   `__dict__` 这类特殊属性**不经过 `__getattr__`**。本仓 `.env` 快照/恢复
   （`tests/test_admin_routes.py` 的 `dict(settings.__dict__)` / `.clear()` / `.update()`）
   与 `settings._env_file_override` 都会绕过代理 ⇒ 一个进程里出现两份真值。
2. **不需要代理**：本仓既有的 `PUT /admin/config`（`admin/routes.py:1085+`）已经证明
   **校验后 `setattr` 到单例**就是热生效 —— `settings.X` 读到的是实例属性，改它就是改所有
   调用时读点，597 处一处都不用动。

⇒ 落地口径（`utils/settings_overrides.py`）：

```text
写：校验（TypeAdapter 按字段注解）→ set_overrides(一次 commit) → setattr(settings, name, value)
    → run_hooks(变化的字段) —— 写后钩子，返回给界面看的提示（`notes`）
重启：lifespan 里 apply_overrides() —— 把库里 writable 字段的值 setattr 回单例（⚠️ 不跑钩子）
恢复默认：delete_override → setattr 回"覆盖前的快照"（⛔ 不是重读 .env）→ 同样跑钩子
```

- **只对 `writable=True` 开放**（注册表里比 `hot` 更小的白名单，72 个标量）。
  入选条件有**两条路**：① 读点在**调用时**（`hot`）；② 登记了**写后钩子**
  （`settings_overrides._HOOKS`：`chroma_*` / 两个 API Key / `redis_url`）—— 它们档位仍是 `rebuild`，
  可写的理由是"写完后有人负责重建"。两条都不满足 ⇒ 不可写。
- **全有或全无**：一批里任一条不合法 ⇒ 400，内存与库都不动。
- **启动期应用失败不静默**：坏值留在库里，只读面用 `invalid` 把原因显示成红字。
- **单进程前提**：`uvicorn.run` 没有 `workers`。将来多副本时写入只影响当前进程
  ⇒ 那时才需要修订号/失效通道；⛔ 在补之前不要开 `--workers`.
- 代理方案遗留的三个坑**依然值得记住**（若将来真要做代理）：
  - 4 个派生 property（`agent_effective_model` / `project_root` /
    `mcp_allowed_hosts_list` / `mcp_loopback_url`）会按底层字段算，覆盖值被绕过；
  - `field_validator` 是类级钩子，`TypeAdapter(annotation)` 不跑；
  - 新增"把 settings 当整体用"的写法（`model_dump` / 遍历）会让代理静默失真。

🔴 **闸门 3（凭据与写白名单）**：`_SECRET` 必须覆盖所有含口令的字段（用例逐名对账）；
`writable=True` ⇒ `apply == hot` 且 `secret is False`（用例兜底）。
🔴 **闸门 4（板块归属）**：`group ∈ GROUPS`；`subgroup` 非空者必须在同一 `group`
内被**至少两个字段**共用（禁止"一个字段一个小分组"）；`GROUPS` 内部无重复。
板块顺序**由后端下发**（`GET /admin/platform-settings` 返回 `groups` 数组），
前端按数组顺序渲染，⛔ 前端不再维护第二份顺序常量。
新增板块 = 改注册表 + 改本条用例，两处同批。

### 2.3 import 期读数（19 处）—— "改了不生效"的全部候选

| 文件:行 | 读了什么 | 处置 |
|---|---|---|
| `main.py:32` | `log_format` / `project_root` | `restart` |
| `main.py:548-560` | 限流 `rate_limit_*` | **建议改造**：中间件在**请求时**读（改造后 → `hot`） |
| `main.py:566` | `cors_origins` | `restart`（CORS 中间件注册期） |
| `main.py:629` | `mcp_allowed_hosts_list` | `restart`（SDK 校验器建期） |
| `main.py:713` | `upload_max_batch` | **建议改造**（路由里读） |
| `middleware/rate_limit.py:42` | `rate_limit_trusted_proxies` | **建议改造**（请求时读） |
| `utils/audit_log.py:25` | `MAX_ENTRIES = settings.audit_max_entries` | `restart`，或改成调用时读 |
| `history/store.py:20` | `MAX_HISTORY_ENTRIES` | 同上 |
| `conversation/store.py:20-21` | `MAX_TURNS_PER_CONVERSATION` / `MAX_CONTEXT_TURNS` | 同上 |
| `asr_service.py:262` | `asr_port` | **另一个进程**（sidecar），主应用改不到 |

⚠️ `asr_service.py` 提醒了一条边界：**配置页只能改"本进程读到的值"**。
Reranker / ASR 是独立容器（`docker-compose.yml:131/190`），它们没有 DB 访问，
自己的参数只能靠 env + 重启。⛔ 不要在界面上给它们做"热改"假象。

### 2.4 写路径（已落地）

`PUT /api/v1/admin/platform-settings`，body `{"changes": {name: "value"}}`；
`DELETE /api/v1/admin/platform-settings/{name}` 恢复默认值。

1. `_require_super_admin`（`admin/routes.py:53`），与提示词灰度同门；
2. 查注册表：不存在 / `writable=False` ⇒ **400 并说明原因**
   （`restart` / `bootstrap` 的 `reason` 直接回给前端，不吞成"保存失败"）；
3. `TypeAdapter(字段注解)` 校验 —— **先全部校验、再一次 commit**
   （`settings_store.set_overrides`）：任一条不合法 ⇒ 400，内存与库都不动；
4. `setattr` 到内存单例 —— 调用时读点立即看到新值，**没有缓存要失效**；
5. 落审计：动作名 `配置变更`（沿用提示词灰度已登记的板块），detail 记 `name: 旧 → 新`；
   可写字段不含凭据，所以没有掩码问题（凭据写面留到 V4）；
6. 没有修订号：单进程下写完即生效；多副本是**未支持**状态（见 §2.2 最后一条）。

前端（`user.html` 平台配置页）：只有 `writable` 的行渲染输入框；
**每张卡一颗保存**（n 张卡 n 颗，⛔ 不做全局"保存全部"）；
`source === 'db'` 的行带「恢复默认」。成功/失败都走**页内提示**（⛔ 不弹 toast），
提示文案写「下一次请求/下一问即生效」（可写字段全是调用时读，⛔ 别写"重启后"）。

### 2.5 密钥类（V4 方案已定，**未开工**）

按字段名扫出的凭据类字段（14 个）：
`openai_api_key`、`anthropic_api_key`、`llm_models`（JSON 内含 `api_key`）、
`database_url`、`meta_database_url`、`redis_url`（可含口令）、`smtp_password`、
`sso_client_secret`、`jwt_secret`、`email_encryption_key`、
`crawl_content_encryption_key`、`test_auth_bypass`、`tenants`（JSON 内含库地址）、
`mcp_ext_stdio_env`。

V1~V3b 口径：**只读展示 + 掩码**（`已设置 / 未设置`，永不回值、也不下发密文）。

#### 2.5.1 现状纠正：密钥今天已经能从前端改，只是改错了地方

`PUT /api/v1/admin/config`（`admin/routes.py:1081`，系统设置页）一直能写
`openai_api_key` / `anthropic_api_key` / `sso_client_secret` / `jwt_secret` /
`database_url` / `llm_models`，行为是「写内存 + **写 `project_root/.env` 明文**」。

而 `docker-compose.yml:55-62` 只挂 `./data`、`./backup`、`./src`（只读）
⇒ **`/app/.env` 不在挂载里**：`docker compose up -d` 重建容器即丢，且明文进磁盘与备份。

⇒ **V4 不是"第一次开密钥写面"，是"把已有的密钥写面做对"**。
🔴 因此 V4 必须**同时收敛旧端点**：同一个 key 若还留一份明文在 `.env`，加密只是摆设。

#### 2.5.2 根钥（已拍板：独立键，缺键只禁密钥写面）

- 新增 `platform_secret_key`（env `PLATFORM_SECRET_KEY`）：`bootstrap` 档、`secret=True`、
  **永不进界面、永不写**。
- **⛔ 不回落 `jwt_secret` 派生**：换 `jwt_secret` 本来只是让全员掉线，回落会让它
  连带把所有落库密钥变成解不开；也正好避开「加密 KEY 事后补」那个坑 ——
  这次是**先设钥、再写密文**。
- **缺键**：只有**密钥写面** 400 + 界面红字说明；其余字段照常。
  已写入的密文在缺键时 **fail-closed**（不应用 + `invalid` 原因，行保留）。
- 密钥派生：`Fernet(base64url(sha256("octoever:platform-secrets:v1:" + key)))`
  —— 与 `crawl/content_crypt.py` 同款「任意字符串 → 32 字节」口径，⛔ 不要求 Fernet 原生格式。

#### 2.5.3 密文形状与落点

- 落库值 `enc:<keyid8>:<fernet token>`；`keyid8` = `sha256(根钥)` 前 8 个十六进制字符。
  换钥后报错能说「密文由 `a1b2c3d4` 加密，当前根钥是 `e5f6…`」，⛔ 不是一句 `InvalidToken`。
- **加解密只挂在 `utils/settings_overrides.py`** 的 `set_values` / `apply_overrides`。
  ⛔ **不改 `utils/settings_store.py`**：那张表还服务巡检去重账本（`crawl_patrol:`）、
  提示词灰度等，统一加密会把它们全部炸掉。
- 🔴 顺手修一个现有坑：`serialize()` 对 dict/list 现在走 `str()`（Python repr）。
  `mcp_ext_stdio_env` 一旦可写，落库后重启会 `coerce` 失败 ⇒ **静默不生效**。
  改成 `json.dumps`（`ensure_ascii=False`）。
- 库里遇到**不带 `enc:` 前缀的 secret 行** ⇒ 不应用 + 红字「明文存库，请重新保存」，
  ⛔ 不静默接受（接受等于给明文存储背书）。

#### 2.5.4 写面 / 读面 / 审计

| 面 | 规则 |
|---|---|
| 写 | 密码框，**值永不回显**；**留空 = 不改**；清除只走「恢复默认」；空串提交 ⇒ 400 |
| 读 | 仍只回 `已设置 / 未设置`；**密文也不下发**（可离线爆破） |
| 响应 | `applied` 回 **「已更新」**，⛔ 不回值 / 密文 |
| 审计 | 只记「已更新 / 已清除」，⛔ **不记 old → new**（现 `platform_config_routes.py:172` 记明文） |
| 失败 | 缺键 / 换钥 / 坏密文 ⇒ 一律 fail-closed + 界面可见，⛔ 不降级成明文应用 |

#### 2.5.5 字段准入（按读点 / 钩子裁，⛔ 不按名字）

| 字段 | 读点 | 结论 |
|---|---|---|
| `sso_client_secret` | 每请求现拼（`auth/oidc.py:357-365`） | ✅ **V4a** |
| `openai_api_key` / `anthropic_api_key` | 多数调用时；但有 7 处缓存 | ✅ **V4b**（配 `reset_llm_clients()`） |
| `mcp_ext_stdio_env` | 每次 spawn 现读（`mcp_ext/loader.py:215`） | ✅ **V4b**（下一次工具调用生效） |
| `redis_url` | 每次 `_ensure` 读，连接缓存 | ✅ **V4b**（配 `reset_client()`） |
| `llm_provider` / `openai_base_url` / `ollama_base_url` | 客户端构造时（`langchain_agent.py:140/158/176`、`embedding/openai.py:42`），缓存由 `_reset_llm_clients` 整体丢 | ✅ **V4d**（档位仍 `rebuild`） |
| `reranker_service_url` | **主应用**侧只有 `RerankerClient.__init__`（`schema/retriever.py:43`）；实例被 `SchemaRetriever._reranker`（租户 LRU）与 `doc_store._reranker` **两处**缓存，`_reset_llm_clients` 两处都清 | ✅ **V4e**（档位仍 `rebuild`） |
| `reranker_model_name` / `reranker_local_dir` | **侧车进程**启动时加载模型，不读 DB | ⛔ 不开（改了只是界面显示变了） |
| `llm_models` | 模型池页已有自己的写面 | ⛔ 通用写面不开（会变第二个真值源）· ✅ **V4f 专属持久化**：有根钥 ⇒ 密文进 `platform_settings`；缺钥 ⇒ 回落 `.env` |
| `smtp_password` | `email_schedule.json` 优先 | ⛔ 不开（写进 DB 也会被它盖住） |
| `database_url` / `meta_database_url` / `jwt_secret` / `email_encryption_key` / `crawl_content_encryption_key` / `test_auth_bypass` / `tenants` | bootstrap | ⛔ 永不开 |

**API key 的缓存清单**（V3b 说"没接缝"的地方其实有，只是散；V4b 逐个 grep 定稿）：

`_deps._engine`、`_deps._embedding_provider`、`_deps._clear_tenant_caches()`
（schema / fewshot retriever）、`interpreter.reset_light_llm()`、
**`routes_query._rag_pool_cache`**、`doc_store._stores[*]._providers` /
`[*]._reranker`（V4e 补）、`agent/memory_index._provider`。

🔴 `_rag_pool_cache` 是设计稿初版**漏掉**的一条：RAG 模型池**只按 `llm_models` 快照失效**，
换 Key 它不会自己重建 —— 这正是"改了没生效"最容易出现的一条。
⚠️ 在途任务仍握着旧客户端：本进程没有撤销正在进行调用的手段，钩子提示里写明。

🔴 **改 key 可以清缓存；改 `embedding_provider` / `embedding_model` 仍然关着** ——
换模型 = 向量维度变 ⇒ 旧集合作废，那是另一件事，别混进 V4。

#### 2.5.6 旧路径收敛（V4b，✅ 已落）

- `_ALLOWED_FIELDS`（`admin/routes.py:99-111`）去掉 V4 开放的密钥字段
  （`sso_client_secret` / `openai_api_key` / `anthropic_api_key`）。
- 系统设置页（`static/js/app.js:4724` 的 API Key 输入）改成一句
  「去 平台配置 → 安全与访问 修改」，⛔ 别留一个能点、实际被忽略的输入框。
- ⚠️ 模型池条目**自带 `api_key`** ⇒ 那些条目**优先于**平台配置的 key。
  界面必须写清这条，否则"改了没生效"会被归因成平台配置坏了。
  ✅ V4f 起：有根钥时池**密文存库**（不再 `.env` 明文）；缺钥时维持 `.env`。

**V4b 落地口径**（2026-10-25）：三个字段移出 `_ALLOWED_FIELDS`；**只发这些字段 ⇒ 400**
（`if not updates` 既有分支），**顺带发 ⇒ 忽略但回 `moved_to_platform` + 一句提示**
（⛔ 不静默丢弃 —— 旧浏览器缓存的 JS 还会发它们）。`_engine_changed` 与轻量 LLM
重置集合同步摘掉这两个 key（不再经由旧端点触发）。系统设置页换成指路文案。
🔴 容器字段（`mcp_ext_stdio_env`）必须有**多行框**：后端下发 `multiline`
（`isinstance(default, (dict, list))`，⛔ 前端不写死字段名），并写明「整段 JSON 替换」。

---

## 3. 前端设计（平台配置 tab）

已有 `tab==='config'`（`static/user.html:1859`）。页面内部**再分板块**，
否则 225 个字段平铺等于没有导航。

### 3.1 板块划分（10 个，顺序即左栏顺序 —— 已拍板并落地）

| # | key | 板块 | 字段数 | 板块内子分组 | 已有卡片 |
| --- | --- | --- | --- | --- | --- |
| 1 | `model` | **模型与提示词** | 14 | 模型接入 / 生成参数 | **提示词灰度**（2026-10-25 移入） |
| 2 | `retrieval` | **检索与向量** | 23 | 向量与模型 / 检索与缓存 | — |
| 3 | `query` | **查询与执行** | 18 | 执行与防护 / 多轮上下文 / 指标与历史 | — |
| 4 | `agent` | **智能调度** | 32 | 运行预算 / 工具与超时 / 保留 / 任务与心跳 | — |
| 5 | `mcp_ext` | **外部 MCP** | 19 | 熔断与限额 / 连接与超时 / 并发与配额 / stdio 进程 | — |
| 6 | `crawl` | **数据采集** | 50 | 抓取与限额 / 附件与清理 / 联动 / 自动化 / 反爬与重试 / 质量与巡检 / 渲染 | — |
| 7 | `extraction` | **智能提取** | 4 | 提取参数 | — |
| 8 | `security` | **安全与访问** | 31 | 限流与代理 / 密钥 / 认证与会话 / SSO | — |
| 9 | `patrol` | **通知与巡检** | 13 | 巡检 / 邮件通道 | — |
| 10 | `service` | **服务与存储** | 21 | 连接与地址 / 路径与备份 / 日志与租户 / 数据保留 | — |

🔴 字段数合计 **225**，与 `Settings.model_fields` 相等；
`tests/test_settings_registry.py::test_闸门1_每个字段都登记了板块` 强制集合相等。
子分组顺序 = 字段在 `Settings` 里的**定义顺序**（不排序、不按字母），
因为相邻定义通常就是同一个功能块；界面按注册表下发的顺序渲染，前端不重排。

分工原则（避免"同一个开关出现在两个板块"）：

- **按"谁消费它"分，不按"谁定义它"分**。`crawl_content_encryption_key` 前缀是
  `crawl_`，但它是密钥 ⇒ 落「安全与访问」（`_EXPLICIT_GROUP` 里逐条写明）。
- **模块专属参数归模块**：`mcp_ext_*` 自成一个板块。它虽然由智能调度消费，
  但有独立生命周期（stdio 子进程、连接池、配额），**和 agent 的轮数预算不是一类东西**；
  挤在一张屏里会让 51 个字段的板块更难定位。
- **跨模块的横切参数归它真正约束的东西**：`max_concurrent_tasks` 落「智能调度 →
  运行预算」（它限的是任务），`upload_max_batch` 落「服务与存储」（它限的是上传）。
- **子分组下限两项**：单字段的子分组在界面上就是"一张卡只装一行"，闸门 4 会拦。
- **每个板块名 = 一个功能模块名**：这是选 10 而不是 8 的真正理由 —— 找配置的人先想
  "这属于哪个模块"，不是"这算哪一类参数"。

### 3.2 交互形态

```
平台配置
┌ 板块 ───────────┐  模型与提示词
│ 🔍 搜索配置项…   │  ┌ 提示词灰度（整卡，原有交互不变）─────────────┐
│ 模型与提示词  14 │  └────────────────────────────────────────────┘
│ 检索与向量    23 │  模型接入                                    5
│ 查询与执行    18 │  键名 | 当前值 | 来源 | 生效 | 说明
│ 智能调度      32 │  ...
│ 外部 MCP      19 │
│ 数据采集      50 │
│ 智能提取       4 │
│ 安全与访问    31 │
│ 通知与巡检    13 │
│ 服务与存储    21 │
└─────────────────┘
```

- **左右分布：左侧是板块子导航（10 个，带字段计数），右侧是当前板块。**
  （原方案是顶部一排 chips + 8 个板块；用户 2026-10-25 拍板改成左栏子 tab、拆到 10 个：
  两个大板块拆开 ——「数据采集 / 智能提取」「智能调度 / 外部 MCP」，
  最大板块从 54 降到 50，且每个板块的名字正好是一个功能模块，定位靠"我知道这属于哪个模块"。）
- **默认打开「模型与提示词」**：提示词灰度刚搬过来，不能让它一进页面就消失
  （❌ 默认「概览」或第一个空板块都会造成"功能不见了"）。
- **搜索是跨板块的**：输入即搜全部字段（匹配键名 / 子分组 / 板块名 / 当前值），
  结果显示 `板块 › 子分组 › 键名`，点一条跳到对应板块并高亮该行；清空回到原板块。
  凭据字段的值**根本不下发**，所以不参与值匹配。
- **空板块不渲染**（注册表里没有该 group 的字段 ⇒ 左栏不出这一项）。
- **窄屏 ≤1080px** 左栏折成上方一条横向滚动条（⛔ 不改下拉：10 个板块的下拉比滚一条更慢）。
- 板块内卡片**永远排在表格上方**：卡片是"有交互的配置"，表格是"只读清单"。

### 3.3 v1 · 只读配置清单（零风险，先做）

- 表格列：**键名 / 当前值（密钥掩码） / 来源 / 生效 / 说明**；
  子分组用**每张卡一个分组标题**，不重复占一列。
- **来源**列只有三种取值：`平台库`（有覆盖行，精确） / `环境变量` / `默认（或 env 同值）`。
  🔴 诚实说明：**env 的值恰好等于默认值时，无法区分"来自 env"还是"来自默认"**
  （pydantic-settings 不记录来源）。⛔ 不要装作能分辨，也别把文案简写成「默认值」。
- 🔴 **有覆盖行时展示的是覆盖值**，不是 `settings.X` 的当前值 —— 那 7 个消费方
  `get_override` 读到的才是覆盖值。回 `.env` 值会出现「来源=平台库 + 值是 env 那个」。
- **生效**列直接映射 `apply`：`立即可用` / `需重建连接` / `需重启` / `只能改 .env` / `未验证`。
  🔴 `未验证` 是刻意的大头（89 个）：界面说「立即可用」而实际不生效，是本仓最不能接受的失败。
  非 `hot` 档位逐行给一句原因（`reason`），别只露一个机器值。
- 页面顶部一句话说明：**改这里只影响本进程；sidecar（reranker / ASR）不受影响**。

### 3.4 v2 · 少量 `hot` 字段可改

- 只放出**用户点名要改的**字段，首批建议：限流、超时、上限、采样条数、巡检间隔
  （全部 `hot` 且不涉密）。
- 编辑控件按注册表的类型生成：`bool` → 开关；`int/float` → 数字框（带 min/max）；
  `Literal` → 下拉。
- 左栏加**「只看可改」**开关（默认关）：开着时左栏只显示含可写字段的板块。
- 保存后**必须显示"下一问/下一次调用生效"**，`restart` 字段则显示"重启后生效"。
- 失败提示走**页内**（`prompt_gray` 卡片同款 `.msg-alert`），⛔ 不弹 toast。
- 🔴 **保存按钮归属**：每张卡片/每个板块各自一颗，沿用"n 张卡 n 颗"的既有口径；
  ⛔ 不做全局一颗"保存全部"（一次提交跨板块会变成部分成功的形状）。

### 3.5 不做

- ⛔ 不做"改 `.env` 文件"（容器内改文件既危险又不持久）。
- ⛔ 不做租户级配置编辑（v1/v2）；租户级已有 `Tenant.config` / `agent_config`，
  语义与"平台参数"不同，混在一张表里会变成第三种真值源。
- ⛔ 不给 `bootstrap` 字段做任何写入口（包括"高级模式"）。

---

## 4. 分批

| 批 | 内容 | 风险 | 交付 |
|---|---|---|---|
| **V1** | 注册表（225 条全覆盖 + `group`/`subgroup`）+ 只读 API + **10 个板块的左右分布配置页** + 4 道闸门 | 低（只读） | ✅ 已落（2026-10-25，未提交） |
| **V2a** | `setattr` 写面 + 启动应用 + **34 个可写标量**（`PUT`/`DELETE` + 前端输入框） | 中：碰全局单例 | ✅ 已落（2026-10-25，未提交） |
| **V2b** | 扩大可写白名单（逐字段 grep 读点后加）：**34 → 54**，新增全部落在外部 MCP（熔断/舱壁/配额/超时/发现 TTL）与采集（反爬/质量/日配额） | 中 | ✅ 已落（2026-10-25，未提交）：每个字段一条用例 |
| **V3** | **复核 40 个 `rebuild`**：15 个读点其实在每次请求 ⇒ 归 `hot` 并开写（SSO 11 / stdio 3 / `asr_service_url`）；18 个非密钥仍关着，卡点逐条写进 `_REBUILD` | 中：判定错 = 假生效 | ✅ 已落（2026-10-25，未提交）：可写 54 → 69，用例 64 条 |
| **V3b** | `on_change` 钩子 + **chroma 三个字段**开放（写后丢共享客户端，降级后果回给界面）；embedding 仍关（缓存散在 doc_store 实例与管线 retriever 里，没有单一接缝） | 高：降级要能看见 | ✅ 已落（2026-10-25，未提交）：可写 69 → 72，用例 71 条 |
| **V4a** | ✅ **已落**（2026-10-25，未提交）：根钥 `platform_secret_key` + 加解密（`enc:<keyid8>:<token>`）+ 存/重放 + 审计与响应脱敏 + **`sso_client_secret`** 开放（226 字段 / 73 可写 / 79 用例 / 4 突变） | 高：错一次就是明文落库 | 后端 + 用例/变异 |
| **V4b** | ✅ **已落**（2026-10-25，未提交）：`_reset_llm_clients()`（七个缓存接缝）+ `_reset_redis()`（`_probed` 一并归零）+ `openai_api_key` / `anthropic_api_key` / `mcp_ext_stdio_env` / `redis_url` + **旧 `.env` 写面收敛**（`moved_to_platform`）+ 前端密码框 / JSON 多行框（226 字段 / **77 可写** / hot 93 / rebuild 20 / 83 用例 / 5 突变） | 高：缓存漏一处 = 旧 key 继续用 | 后端 + 前端 + 用例 |
| **V4c** | ✅ **换钥 / 盘点已落**（2026-10-25，未提交）：`utils/secret_rekey.py` + `scripts/rekey_platform_secrets.py`（dry-run 默认）；`secret_box` 加显式根钥 API；**全有或全无**（明文/坏格式/第三把钥匙 ⇒ 一行不写）+ **幂等** + **TOCTOU 校验** + 备份只写密文；runbook §2.5 写入换钥顺序。7 用例 / 4 突变。**模型池 `.env` 明文迁走未做**（用户拍板单独一批） | 中：半换的库只有新钥/旧钥各能解一半 | 后端 + 用例/变异 |
| **V4d** | ✅ **已落**（2026-10-25，未提交）：`llm_provider` / `openai_base_url` / `ollama_base_url` 开放（复用 `_reset_llm_clients`；档位仍 `rebuild`，与 chroma 同款）。可写 77 → **80**；hot 93 / rebuild 20 不变；84 用例；3 突变。`embedding_provider`/`embedding_model`（向量维度）与 `llm_models`（独立写面）仍关 | 中：漏清任一缓存 = 新旧端点混用 | 后端 + 用例/变异 |
| **V4e** | ✅ **已落**（2026-10-25，未提交）：`reranker_service_url` 开放（复用 `_reset_llm_clients`，钩子里**两处**重排客户端都丢：租户 LRU 经 `_clear_tenant_caches()`、`doc_store._stores[*]._reranker` 直接置 `None`；档位仍 `rebuild`）。可写 80 → **81**；hot 93 / rebuild 20 不变；85 用例；3 突变。`reranker_model_name`/`reranker_local_dir` 属侧车进程仍关 | 中：只清一处 = 检索器走新地址、文档库走旧地址 | 后端 + 用例/变异 |
| **V4f** | ✅ **已落**（2026-10-25，未提交）：模型池持久化迁 DB（**专属写面**，⛔ 不进 `_WRITABLE`）。有根钥 ⇒ 池（含逐条 `api_key`）密文进 `platform_settings`、**不再写 `.env`**；缺钥 ⇒ 回落 `.env`（出厂行为，⛔ 不发明文落库）。启动重放认 `_INTERNAL_APPLIED`（不可写也要应用）；换池统一走 `llm_models` 写后钩子（丢七个客户端缓存）。3 处写路径收敛到 `_persist_pool`/`_apply_pool`。**可写 81 不变**；90 用例；7 突变。保存回执报落点（元库 / `.env`） | 高：把「缺钥 ⇒ 回落」写成「缺钥 ⇒ 明文落库」= 一次就漏明文 | 后端 + 用例/变异 |

**V1 可以立刻做，且不回退任何东西**：它只是把 225 个字段的现状摊开。
V2 **没有**走代理（见 §2.2），所以不存在"影响全仓的替换面"；风险集中在
"某字段其实不是调用时读" ⇒ 用更小的 `writable` 白名单 + 每个字段一条用例兜住。

---

## 5. 风险

| # | 风险 | 触发 | 缓解 |
|---|---|---|---|
| R1 | 界面说"已生效"但实际没有 | 字段在 import 期被读 / 需要重建句柄 | 注册表 `apply` + 闸门 2；写后提示按 `apply` 分文案 |
| R2 | 某字段其实不是调用时读，写面却说已生效 | 白名单放得太宽 | `writable` 只是 `hot` 的子集；每个字段加白名单前 grep 读点 + 补用例 |
| R3 | 覆盖值绕过 pydantic 校验 | 只做 `TypeAdapter`，忽略 `field_validator` | 可写字段全是裸标量（无 validator）；将来遇到 `field_validator` 的字段，宁可降 `restart` |
| R4 | 密钥明文落库 | V4 做错 | V1/V2 硬性 `secret=True` ⇒ 不可写；用例逐名对账 `_SECRET` |
| R5 | 双源漂移（`.env` 与 DB 各一份） | 有人两边都改 | 界面显示来源；口径写死"DB 覆盖优先，env 只决定默认"；恢复默认回到**覆盖前快照** |
| R6 | 多副本只有一台生效 | 将来加 `--workers` | 当前**不支持**：`uvicorn.run` 没有 `workers`，补失效通道之前⛔ 不要开 |
| R7 | 字段加了但没人分类 | 新人加配置 | 闸门 1（集合相等） |
| R8 | 配置改了却没有审计 | 漏写 | 写路径集中一处，审计在路由里（同 prompt_gray） |
| R9 | 写后钩子"存了但没重建"当成成功 | 钩子没登记 / 钩子抛异常被静默吞 | 可写闸门改为 `hot` **或** 在 `_HOOKS` 里；钩子异常回 200 但**返回红字**（`notes`），界面必须显示 |
| R10 | chroma 换地址后**静默降级成桩** | 新 host 不可达 | 重建是惰性的（写时不连），所以降级发生在下一次检索；钩子把"检索退化 / 写变 no-op"写进 `notes`。⚠️ **仍缺**：降级状态目前只有日志，没有健康面 |
| R11 | 换根钥后旧密文全解不开 | 有人改了 `PLATFORM_SECRET_KEY` | 密文带 `keyid8` ⇒ 报错能指出是哪把钥匙；fail-closed + 界面红字；换钥必须走 V4c 的重加密 CLI |
| R12 | 双真值源（`.env` 明文 + DB 密文） | 旧 `PUT /admin/config` 仍在写 | V4b 从旧端点移除这些字段，系统设置页改成指路文案；⛔ 不留"能点但被忽略"的输入框 |
| R13 | 新增一处缓存没进 `reset_llm_clients()` | 改 API key 后某条链路仍用旧 key | 重置函数集中一处、逐缓存写明；用例逐项断言；新增 `create_embedding_provider` 调用点时同步登记 |
| R14 | 模型池条目自带 key 盖住平台配置 | 模型池里填过 `api_key` | 界面写明优先级；这条不是缺陷，是既有语义 |

---

## 6. 拍板记录（前两条已定，后两条等 V2）

1. ✅ **板块粒度：已拍板改成 10 个 + 左右分布**（2026-10-25）。原建议是 8 个 + 顶部 chips；
   用户选择左栏子 tab（相当于二级 tab），并把两个大板块拆开：采集 / 提取、调度 / 外部 MCP。
   代价是内容区窄 178px，收益是每个板块名 = 一个功能模块名，定位不用先想"它算哪一类"。
2. ✅ **V1 直接上"只读页"：已拍板并已落**（2026-10-25）。它把 225 个字段摊开、不改任何行为，
   顺带暴露"哪些字段其实没人读"这类死配置。
3. ✅ **V2 可写字段：34（V2a）→ 54（V2b）→ 69（V3）**（2026-10-25 实施时定）。
   V3 的结论值得单独记住：**`rebuild` 这个档位当时是"按名字猜"的重灾区** —— 40 个里
   15 个读点其实在每次请求（SSO 的配置每次现拼、stdio 的开关/上限每次现读、
   `asr_service_url` 每次转写现拼），归 `hot` 后直接可写；剩下 18 个非密钥字段
   每条的卡点（哪个缓存、哪个连接、被谁盖住）已写进 `_REBUILD` 注释。
   🔴 **没有做 `on_change` 钩子**：唯一像需要它的 SSO 其实缓存按 issuer 分键、无需失效；
   给零消费者的钩子先落地就是死代码 ⇒ 等 V3b 与 chroma/embedding 一起做。
   入选条件写成三条：读点在调用时、类型是标量、不含凭据。**不是**"看起来安全"批量放。
   V2b 期间**订正过一条猜错的排除理由**：`mcp_ext_bulkhead_*` 曾被按"限流器可能缓存"
   排除，实际 `_limits()` 每次现读、`_sem()` 在 cap 变化时重建信号量
   （`mcp_ext/bulkhead.py:121-147/162-173`）⇒ 已放开。
   仍然排除且**理由已按读点改写**：限流（中间件构造时读）、巡检/保留/心跳 17 个
   （循环起点算好 `sleep(interval)`）、`crawl_concurrency`（run 起点读一次）、
   `crawl_retry_*`（策略快照进 run 行）、`crawl_rate_per_min_default`
   （`templates.py:17` 模块级常量 ⇒ 只生效一半）。
4. ✅ **密钥进界面：已拍板（2026-10-25）** —— 密钥可写，**根钥永远在 `.env`**
   （`PLATFORM_SECRET_KEY`，独立键、**不回落 `jwt_secret`**）。
   缺键时只有密钥写面不可用，其余照常；已落库密文 fail-closed。
   连根钥也进界面 = 把钥匙存进它自己要保护的系统 ⇒ 不做。
5. ✅ **V4 范围：V4a + V4b 一次做**（同日拍板）—— 只做 SSO 会留下"API key 仍只能走
   明文 `.env`"的状态，等于目标只完成一半。
6. ✅ **旧 `.env` 写面：移除这些密钥字段**（同日拍板）—— 同一把 key 不留两份；
   系统设置页的 API Key 输入改成「去平台配置改」。

---

## 7. 本设计**不做**的事

- ⛔ 不改 `config.py` 的字段定义与默认值；
- ⛔ 不动已有的 7 个 override 消费点（它们语义正确，只是接入统一解析后可简化）；
- ⛔ 不做"配置热更新推送"（WebSocket / SSE）也不做轮询：`setattr` 写的就是本进程读到的那份值，
  单进程下没有任何"别的进程还不知道"的窗口；
- ⛔ 不把 `.env` 搬进数据库（部署拓扑类配置必须留在部署侧）。
- ⛔ **V4 不做 `embedding_provider` / `embedding_model` 热改**：换模型 = 向量维度变
  ⇒ 旧集合作废。V4 只解决"同一模型换 **key**"。
- ✅ **换钥 CLI 已由 V4c 交付**（`scripts/rekey_platform_secrets.py`）：先解密再加密，
  顺序与阻断条件见 runbook §2.5。
- ✅ **模型池持久化已由 V4f 迁走**：有自己的写面与连通性测试回写，所以**没进通用写面**，
  只换持久化目标（有根钥 ⇒ 密文进库；缺钥 ⇒ 回落 `.env`）。⛔ 别把它加进 `_WRITABLE`。
