# 对外集成凭据（API Key）设计方案

> **状态：✅ P0 已实现（2026-09-22）** —— 实码复核出的偏差见下方「实现勘误」。
> 与 [租户能力开关设计](tenant-capability-design.md)（下称「①」）是姊妹篇。
> ① 决定「**哪个租户能用哪个模块**」；本篇决定「**谁在以哪个租户的身份调用**」。
> 两者不是先后关系，是**同一个坐标系的两条轴**：`tenant_id` 是横轴（谁），`features` 是纵轴（能用什么），交点决定一次调用是否放行。
>
> 文档里凡标 **🟢 已定** 的，是**架构强制**（不这么做就会撞上现有代码的假设，没有商量余地）；
> 凡标 **🟡 建议** 的，是我的推荐，**待拍板**。
>
> ✅ **状态更新（2026-09-22）：本篇 P0 已实现。**（③ 同日落地只读打通，见
> [mcp-server-design.md](mcp-server-design.md)。）下面这份勘误是**实现期用实码逐行复核**
> 的结论，**按团队惯例显式列出、不静默改写正文** —— 正文里的原始判断保留，
> 读者对本篇任何一节有疑义时以本表为准。

---

## 🔴 实现勘误（2026-09-22，实码复核）

本篇写于 ① 落地**之前**，有 6 处与实码不符，其中 **3 处会直接写出 bug**。

| # | 正文说 | 实际 | 后果 |
|---|---|---|---|
| **E4** | §14.2 要改 `static/js/app.js` + `static/css/app.css` | 用户中心是 [static/user.html](../../src/octoever/static/user.html) **自包含**（内联 `<style>` + 内联 Vue） | 改错文件 —— 界面根本不出现，且**不报错** |
| **E5** | §14.3 删 `APIKeyMiddleware` | [tests/test_middleware.py](../../tests/test_middleware.py) `import` 了它，并有一整个 `TestAPIKeyMiddleware` 类在测它 | 删了类 ⇒ 该测试文件**当场 import 失败**（设计稿完全没提） |
| **E6** | §14.2 新 router 挂进 `api/routes.py` | [tests/test_module_routes_coverage.py](../../tests/test_module_routes_coverage.py) 断言每个 `/api/v1/*` 都被归类 | 新增 `/api/v1/api-keys` 未归类 ⇒ 测试变红。**改挂 `/api/v1/admin/api-keys` 即可零改动**（`NON_MODULE_ROUTES` 已覆盖 `/api/v1/admin`） |
| **E7** | §3.5 迁移 `down_revision = e4f5a6b7c8d9` | 实际那一刻的 head 是 **`f5a6b7c8d9e0`**（① 的迁移）；而 `e4f5a6b7c8d9` **正是 `f5a6b7c8d9e0` 自己的 `down_revision`** | 照抄 ⇒ **两个 head**，`alembic upgrade head` 直接拒绝执行 |
| **E9** | §6.3 / §14.2 引用 `get_current_user` / `require_role` | **全仓不存在这两个函数**。真名：`_get_auth` / `_require_admin`（[admin/routes.py](../../src/octoever/admin/routes.py)）、`require_permission`（[utils/permissions.py](../../src/octoever/utils/permissions.py)）、`require_module`（[utils/module_gate.py](../../src/octoever/utils/module_gate.py)） | 照抄 ⇒ ImportError |
| **E10** | §5.4 要改 `models/__init__.py` | **不用改**：那里已有 `from . import core`，`ApiKey` 放进 `core.py` 即自动可见 | 多改一处（无害但会让人以为漏了什么） |
| **E21** | §8.2 建议「把 `RateLimitMiddleware` **移到** `TenantMiddleware` 内层」 | 🔴 **照字面做会丢掉「防未认证洪水」那层**：`TenantMiddleware` 对无 token 请求在 [tenant.py](../../src/octoever/middleware/tenant.py) 的 401 分支**直接短路返回**（不调 `call_next`），内层的限流器**永远看不到那些请求**。<br>正解是**两层两个类**：IP 层留在外层兜底，**新增** `KeyRateLimitMiddleware` 在 `Tenant` 内层做归因（P1 已实现）。 | 照抄 ⇒ 未认证请求无人可限，**且不报错**（限流器只是「不在那条路径上」） |

### 实现期的补充发现（设计稿没提到，但会咬人）

| # | 事实 | 为什么要紧 |
|---|---|---|
| **E18** | 删 `settings.api_key`（§14.3 的另一半）会**连带弄红三个与 API Key 毫无关系的测试文件**：<br>· [tests/test_integration.py](../../tests/test_integration.py) —— 4 处 `monkeypatch.setattr("octoever.config_validator.settings.api_key", ...)`<br>· [tests/test_config_validator.py](../../tests/test_config_validator.py) —— 整个 `test_api_key_too_short`<br>· [tests/test_middleware.py](../../tests/test_middleware.py)（E5） | `monkeypatch.setattr` 对**不存在的属性**会抛 `AttributeError` ⇒ 不是断言失败而是**收集期/运行期异常**。<br>⚠️ 设计稿 §14.3 只列了「删哪些源码」，**完全没提测试**。删死代码前应先 `grep -rn "settings\.api_key\|APIKeyMiddleware" tests/` |
| **E22** | 上面 E18 说「全仓共 3 处」 | 🔴 **数少了**：第四处是 [tests/test_api.py](../../tests/test_api.py) 的 `_s` fixture 里一句 `monkeypatch.setattr(_s, "api_key", "")`（P1 实现期跑定向回归才发现）。它是 `autouse` fixture 的一句 ⇒ **整个文件 64 个用例全部 ERROR**（不是 1 个失败）。 | P0 的验收是人工 curl + 界面点击，**没跑全量 pytest**，所以从 P0 提交起该文件一直是红的而无人察觉。已删该行（75 passed）。<br>教训：`grep` 时别只搜 `settings.api_key` —— fixture 里用的是**局部别名** `_s`，`grep -rn "settings\.api_key"` **搜不到它** |
| **补** | 「Bearer + 空格」即 `Authorization: Bearer ` 能过前缀检查、剥出**空串** | 空串是本设计最该避免的返回值（下游会把它解释成「凭据无效」，把「中间件没覆盖 `/mcp`」这个真因盖掉）。已在 [mcp/client.py](../../src/octoever/mcp/client.py) 的 `caller_token` 里补了空判断 |
| **补** | 「明文是随机」这件事**原本没有任何测试守着** | 而它是 §5.3「用 sha256 而不是 bcrypt」的全部论证前提 —— 明文一旦退化成固定串，所有 key 变成可枚举，而 sha256 **不**提供 bcrypt 那种抗爆破。已补 `test_plaintext_is_random_and_long_enough` |

> **验证方式**：以上每条都有对应的定向测试（`tests/test_api_key_*.py`、`tests/test_middleware.py`），
> 关键闸门另有**变异验证**记录在 [tests/test_api_key_middleware.py](../../tests/test_api_key_middleware.py) 顶部。

---

## §0 三个最常被问的

### Q1：为什么不直接发一个「有效期很长的 JWT」？

**因为 JWT 服务端不存。**

`verify_token` 只做一件事——用密钥验签名（[jwt_handler.py:73](../../src/octoever/auth/jwt_handler.py#L73)）。签发出去的 token 在服务端**没有对应记录**，所以**没有「那一行」可以去划掉**。

你们现有的吊销手段只有 `token_version`：

```python
# middleware/tenant.py:129-130
if payload.token_version != user.token_version:
    return JSONResponse(status_code=401, content={"detail": "Token revoked (password changed)"})
```

它的粒度是**整个用户**——一改，这个人**所有**设备、所有浏览器、所有脚本**同时下线**。

> 🔴 **「长期有效」和「可单独吊销」这两个要求，JWT 天生只能满足前一个。**
> 这是它用「无状态」换「性能」的设计取舍，不是 bug，绕不过去。

要同时拿到这两个，凭据就必须**落库**——落库才有「那一行」可以删。这就是本篇要建的表。

### Q2：要改多少东西？

| 阶段 | 内容 | 工时 |
|---|---|---|
| **P0** | 表 + store + 中间件分支 + 创建/吊销 API + 管理面 + 审计 + 测试 | **≈3.5 人天** |
| **P1** | 按 key 限流、`last_used_at` 巡检、审计加列 | ≈1.75 人天 |
| **全量** | | **≈5.25 人天** |

**P0 就是完整可用的东西**：能签发、能用、能单独吊销、能审计到具体集成方。P1 是加固。

### Q3：它和 ① 的门控什么关系？

**API key 上的 `tenant_id`，就是门控要读的东西。**

门控判的是「这个租户开通了爬虫没有」。如果凭据本身**不绑租户**，门控**无从判起**——一把不绑租户的 key 接进来，门控要么全拒、要么全放，两种都是坏的。

所以：**② 必须在 MCP server（③）之前**，不是因为「顺序好看」，是因为没有 ②，③ 没有任何东西可以作为鉴权与门控的输入。

---

## §1 目标与非目标

### 1.1 目标

1. **可分发**：给外部集成方（MCP server、SDK、自动化脚本、客户自建系统）一把**长期有效**的凭据，不必保管用户密码。
2. **可吊销**：删一行即失效，**不影响该用户名下的浏览器会话与其它集成**。
3. **可归属**：审计日志能追到「**哪个集成方**」干的，而不只是「哪个用户」。
4. **可限制**：权限不超过它绑定的用户；绑定到单一租户。
5. **零下游改动**：现有 `require_permission` / `_require_role` / `_current_user` 一行都不用改。

### 1.2 非目标（明说，避免以后当漏做）

- **不做 OAuth2 / OIDC 的 client credentials 流程**。那是另一条路（需 IdP 支持），本轮不做。
- **不做细粒度 scope**（见 §2 D3）。
- **不做 key 轮换（rotation）的自动化**。手动「新建一把 → 切流量 → 吊销旧的那把」即可，先不做双活轮换。
- **不做 MCP server 本身**（那是 ③，另立文档）。
- **不改前端三套壳**——管理面挂进门户用户中心（见 §8.3）。

---

## §2 决策记录

### D1 🟢 已定｜API key 必须绑定到一个**真实存在的 User 行**

❌ **不能**做成「不对应 User 行的独立服务身份」。

这不是偏好，是**架构强制**。理由见 §4.1——中间件对每个请求硬性要求 User 行存在，且 `username` 是大量业务对象的归属键。

### D2 🟢 已定｜一把 key 绑定到**单一租户**，`tenant_id` 必填、不可为空

跨租户需求 = **发多把 key**。理由见 §4.4。

### D3 🟡 建议｜只带 `role`，**不带**细粒度 scope；且 key 的权限不超过它绑定的用户

**不带 scope 的理由**：

- `PERMISSIONS`（[permissions.py:9-42](../../src/octoever/utils/permissions.py#L9-L42)）是一张**全局静态**的角色→能力级别表。引入 scope 等于要建**第二套并行的权限体系**，而 `require_permission` 有几十个调用点，每一处都要改成「先查 scope 再查角色」。
- 更要紧的是：**「读 vs 写」这件事，`role` 已经能表达大部分**——因为 `PERMISSIONS` 本身是按角色分级的。
- 真正需要「同一个 user，两个集成方权限不同」的场景，现实中可以用**两个用户**表达（见 §4.2 的服务账号做法），不需要 scope。

**留口子**：表里预留一个 `scopes` JSON 列（默认 `null`），将来真要细化时不必再迁移。

**「不超过绑定用户」如何落地**：不靠字段比对，靠**建 key 时的校验**——只允许把 key 绑到 role ≤ 自己的用户上（见 §4.3）。

### D4 🟡 建议｜默认**不过期**，但强制记 `last_used_at` + 巡检兜底

- 机器集成因过期**突然断掉**是一次生产事故（而且往往半夜发生）。
- 但「永久有效且没人管」是安全债。

**折中**：`expires_at` 可空（默认 `null` = 永不过期），创建时可填；同时**强制记录 `last_used_at`**，并加一个**巡检**（沿用仓库既有的 `background.py` patrol 模式，如 `run_cost_patrol`）：空置超过 N 天 → 发告警 / 可选自动禁用。

> 这是本仓已有的成熟范式：**不用静态过期时间，用「有人在用吗」判活**。

### D5 🟡 建议｜传输用 `Authorization: Bearer oct_...`，靠**前缀**与 JWT 区分

| 方案 | 优点 | 缺点 |
|---|---|---|
| **(a) `Authorization: Bearer oct_xxx`** ✅ | 所有 HTTP 客户端、MCP client、SDK **原生就会发这个头**；零定制 | 中间件要多一步前缀判断 |
| (b) `X-API-Key: oct_xxx` | 与 JWT 通道完全隔离，不会误判 | 每个客户端都要**单独配置自定义头**，MCP 侧尤其麻烦 |

**选 (a)**。判据很硬：**MCP 客户端普遍只让你填「一个 URL + 一个 token」**，选 (b) 等于要求每一个客户在 MCP 配置里手写自定义 header，落地摩擦大得多。

> 前缀 `oct_`（OctoEver）+ 32 字节随机。前缀同时是**可识别性**：一眼能看出这是平台凭据，便于在日志/泄漏扫描中识别。

### D6 🟡 建议｜**不校验 `token_version`**，但**校验用户存在**；核选项走「批量吊销」

| 校验项 | 做不做 | 理由 |
|---|---|---|
| key 命中且未吊销 | ✅ 必须 | 核心语义 |
| 未过期（若设了 `expires_at`） | ✅ 必须 | D4 |
| **绑定的 user 仍存在** | ✅ 必须 | 否则成孤儿 key（归属字段会指向不存在的人） |
| 绑定 user 有权访问该 tenant | ✅ 必须 | 防归属错配（§4.4） |
| **`token_version` 匹配** | ❌ 不做 | 见下 |

**为什么不校验 tv**：校验了就回到原点——**改密码会连带踢掉所有集成**，而「改密码不该踢集成」正是这套设计想解决的问题。有了独立吊销，用户想撤掉某个集成时**不再需要动密码**。

**反对意见（必须记下）**：账号被盗后的标准处置是「改密码登出全端」，此时集成**不会**跟着下线。这是有意的取舍。

**缓解**：提供 **`吊销某用户的全部 key`** 端点，作为显式核选项——它**可审计**（写审计日志），比「隐式跟着 tv 死掉」更好排查。

> ⚠️ 这一条是本篇**最值得反对**的一条。若产品侧认为「改密码必须全清」，改成校验 tv 是一行代码，但请在文档里写明后果。

### 不变式

> **凭据上必须能推导出 `(tenant_id, username, role)` 三元组，且 `username` 必须对应真实存在的 `User` 行。**

照这条写，比照 D1–D6 逐条写更不容易错。

---

## §3 现状事实（本篇的立论基础）

本节所有结论均经实测，是 §4–§6 的依据。

### 3.1 🔴 除「浏览器登录换 JWT」外，**没有任何长期凭据**

- `User` 表列：`username / password_hash / tenant_id / tenant_ids / role / nickname / email / avatar / created_at / last_login_at / token_version / totp_secret / totp_enabled / must_change_password / failed_login_attempts / locked_until / external_id / identity_provider`（[core.py:13-33](../../src/octoever/models/core.py#L13-L33)）。**没有 api_key 列。**
- 全库无 key / token / credential 表。`sso_flows` 是一次性中转（TTL 600s），不是凭据。
- 没有「令牌管理」页面或接口。最接近的 `GET /auth/sessions` **没有真正的会话存储**，只把当前 JWT 的 `iat` 包装成一条「当前会话」，永远返回 1 条、无吊销语义。
- 唯一的「长期」机制是滑动续期（`maybe_reissue_token`），但它**依赖已持有的 JWT** 才能续，不构成独立凭据。

### 3.2 🔴 有一段**从未注册**的 API Key 死代码

```python
# middleware/auth.py:29-67 —— 全局单 key 中间件
class APIKeyMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, api_key: str | None = None): ...
    def dispatch(self, request, call_next):
        if not self._api_key:   # 空 → 全放行
            ...
```

它被 `middleware/__init__.py:5,8` 导出，但 **`main.py` 从来没注册过它**——[main.py:256-294](../../src/octoever/main.py#L256-L294) 只挂了 `NoCacheStaticMiddleware` / `TenantMiddleware` / `RateLimitMiddleware` / `CORSMiddleware` / `GZipMiddleware` / `SecurityHeadersMiddleware`。

`settings.api_key`（[config.py:276](../../src/octoever/config.py#L276)）同样是死的：除 `config_validator.py:111` 查了个长度外**无任何运行时消费点**。`middleware/tenant.py:3` 的注释已经写明它是被替代的：「替代原 APIKeyMiddleware」。

> ⚠️ 它的**概念与本篇相反**：它是一把**全局共享**的 key；本篇是**每租户每集成一把**。两套「API key」并存必然混淆——处置见 §14。

### 3.3 ✅ 每个请求**本来就已经在查用户表**

这是「加 key 校验成本很低」的关键依据：

```python
# middleware/tenant.py:126-128
user = _get_cached_user_store().get(payload.username)
if user is None:
    return JSONResponse(status_code=401, content={"detail": "User no longer exists"})
```

- `_get_cached_user_store()`（[tenant.py:22-30](../../src/octoever/middleware/tenant.py#L22-L30)）**只缓存 `UserStore` 实例对象**，**不缓存用户数据、没有 TTL**。
- 真正的 `UserStore.get()` 每次都开新 session 查 `octoever_meta.users` 表。

👉 **所以「每请求一次 DB 查询」不是本设计引入的新范式，是现状。** key 校验只是**多查一张表**，而且查的还是索引命中的哈希——**比用户查询更好缓存，但我们不缓存（见 §6.5）**。

### 3.4 🔴 中间件执行顺序：限流跑在鉴权**之前**

`add_middleware` 在 Starlette 里是**前插**（后注册的在外层）。注册顺序 = `NoCacheStatic(256) → Tenant(259) → RateLimit(263) → CORS(280) → GZip(291) → SecurityHeaders(294)`，故实际请求流为：

```
SecurityHeaders → GZip → CORS → RateLimit → Tenant → NoCacheStatic → app
                                    ↑          ↑
                              这里还没身份   身份注入在这
```

👉 **`RateLimitMiddleware` 拿到请求时，`scope` 里没有 `tenant_id`/`username`/`role`**——所以按 key 限流**不是加个维度就行，要先调整中间件顺序**（见 §8.2）。

### 3.5 🔴 元数据库 schema 由**三套机制并存**维护，且启动**不自动**跑迁移

| 机制 | 位置 | 行为 |
|---|---|---|
| `create_all` | `models/base.py:69-101` `init_meta_db()` | 每次启动跑（`main.py:81-82`），但**先自省：若存在 `alembic_version` 表则跳过**（`base.py:83-90`） |
| `ensure_*` 幂等补列/建表 | `base.py:90-175` 串联十几个 | 自省后 `ALTER TABLE ADD COLUMN` / `CREATE TABLE IF NOT EXISTS`，例：`ensure_board_columns`（[utilities.py:200-221](../../src/octoever/models/utilities.py#L200-L221)）、`ensure_alert_rule_templates_table` |
| Alembic 迁移 | `alembic/versions/` | **手动执行**，启动不自动跑 |

现状 head（实测 `alembic heads`）：**`e4f5a6b7c8d9`**（alert_rule_templates）。

> 🔴 **只写迁移、不写 `ensure_*` 守卫 = 线上没跑迁移就缺表 → 502。**
> 反之，若库是历史上靠 `create_all` 建起来的，直接 `upgrade head` 会撞 1050/1060
> （见 [server-upgrade-runbook.md](../server-upgrade-runbook.md)）。
> **本仓惯例是两边都写**——§5.4 照此办理。

### 3.6 现成的最小表先例：`sso_flows`

`SsoFlow`（[core.py:49-66](../../src/octoever/models/core.py#L49-L66)）：`state`(String64, PK) / `nonce` / `provider` / `ticket`(String64, nullable, `index=True, unique=True`) / `username` / `redirect_uri`(String512) / `created_at` / `used`(Boolean)。

- 走 Alembic 迁移建表（[a6b7c8d9e0f1_add_sso_support.py:33-46](../../alembic/versions/a6b7c8d9e0f1_add_sso_support.py#L33-L46)）+ `create_index(unique=True)`。
- **TTL 600s，懒清理、无后台任务**：`SSO_FLOW_TTL_SECONDS`（`auth/sso_flows.py:20`）、`_purge()`（`:145-155`）、在 `create()` 里顺带调用（`:57`）。

👉 `api_keys` 是**同一量级**的表，照它写。

### 3.7 主键风格

三种并存，**主流是短字符串**：

- 主流：`id: Mapped[str] = mapped_column(String(12), primary_key=True)`（`models/cost.py:15` / `models/alerts.py:50` / `models/review.py:15`），代码里用 `hashlib.md5(...).hexdigest()[:12]` 生成。
- 自然键：`core.py:16 username: String(64)`、`core.py:59 state: String(64)`、`core.py:80 setting_key: String(64)`。
- 自增 int：仅 crawl 模块（`models/crawl.py:28`）。

---

## §4 身份模型（核心章）

### 4.1 🟢 为什么必须绑定真实 User 行

初看，「API key = 一个独立的服务身份」更干净。**但在本仓，这条路会撞上一串硬约束。**

**约束一：中间件对每个请求硬性要求 User 行存在。**

```python
# middleware/tenant.py:126-130
user = _get_cached_user_store().get(payload.username)
if user is None:
    return JSONResponse(status_code=401, content={"detail": "User no longer exists"})
if payload.token_version != user.token_version:
    return JSONResponse(status_code=401, content={"detail": "Token revoked (password changed)"})
```

一个不对应 User 行的凭据，**没有 `token_version` 可比**，这句检查根本无从落地。

**约束二：`username` 是大量业务对象的归属键。** 实测的写入点：

| 归属对象 | 列 | 写入点 |
|---|---|---|
| 查询历史 | `query_history.created_by` | `pipeline.py:1146` |
| 提取任务 | `extraction_tasks.created_by` | `routes_extraction_task.py:102`；**执行期回读**：`extraction/engine.py:195`、`extraction/scheduler.py:111,206` |
| 任务链 | `chains.created_by` | `routes_chains.py:234` |
| 成本记录 | `cost_records.username` | `cost/store.py:929,987`；**读侧**：`:697 get_user_usage()` |
| 看板 | `boards.owner` | `routes_crud_userdata.py:248`；可见性判定 `utils/board_store.py:79-111`（`owner == username`） |
| 告警规则 / 渠道 / 订阅 | `owner_user_id` / `user_id` | `routes_alerts.py` 的 `_current_user()` |

**约束三：有些地方会「静默生成一个永不匹配任何真实用户的归属域」。** 这是最危险的失配方式——不报错，只是数据写进了一个没人能查到的角落：

- `alerts` 的唯一键含 `owner_user_id`（[models/alerts.py:23](../../src/octoever/models/alerts.py#L23)）——无 User 行的身份会创建出**永远匹配不上任何人**的规则。
- `board_store.py:88` 的 `owner == username` 比较同理。

**约束四：全仓没有任何「虚拟身份」先例。** 实测 `audit()` 的 76 个调用点，第一个参数**没有一处**是 `"system"` / `"scheduler"` / `"cron"` 字面量——全部来自 `request.scope.get("username")` 或已登录的 `user.username`。连定时任务都**沿用建任务时持久化的真实用户名**（`extraction/scheduler.py:111,206` 读 `task.created_by`），不新造身份。仅有几处兜底占位（`crawl/routes.py:870` 的 `or "auto"`、`pipeline.py:1216` 的 `or "用户"`、`routes_review.py` 的默认 `"unknown"`）都是**空值兜底**，不是设计出来的身份。

> 🔴 **结论：绑真实用户不是「更稳妥的选择」，是唯一不破坏现有代码假设的选择。**

### 4.2 ✅ 「服务账号」的正确做法：建一个**真实的低权限用户**

「我想要一个不代表任何自然人的集成身份」——这个需求是**真实的**，只是实现方式不是「无 User 行的虚拟身份」，而是：

> **建一个真实的 User 行，role 设成最小够用的档位（如 `viewer` / `analyst`），昵称叫「客户A的MCP集成」，然后把 key 绑到它。**

好处全部拿到，且**零架构改动**：

- 满足 D1 的三元组不变式，中间件、归属、审计**全部照常工作**；
- 归属**清晰**——成本、查询历史、告警规则都记在「客户A的MCP集成」名下，一眼可辨；
- 权限**天然受限**——它就是 `viewer`，`PERMISSIONS` 那张表自动生效，不需要新机制；
- 可以**单独停用**——把这个用户一锁，它的所有 key 一起失效。

> 👉 这比「新增一种身份类型」便宜得多，也更符合本仓「不加新概念、复用现有实体」的一贯做法。

### 4.3 `role` 从哪来 🟡

**建议：不存 `role` 列，校验时从 User 行取实时值。**

理由：

1. 中间件**本来就要查 User 行**（§3.3），`user.role` 顺手就有，零额外成本。
2. **避免不一致**——存一份快照就可能与 User 行对不上（JWT 路径正是这个问题：`role` 是登录那一刻的快照，见下）。
3. **改角色即时生效**——这是 key 路径相对 JWT 路径的一个**额外好处**。

对照 JWT 路径：

```python
# routes_auth.py:89 —— role/tenant 都是「签发那一刻」的快照
token = create_token(user.username, user.tenant_id, user.role, token_version=user.token_version)
```

JWT 把 `role` 和 `tenant` 固化进 claim（[jwt_handler.py:35-42](../../src/octoever/auth/jwt_handler.py#L35-L42)），所以要等 token 重签才更新；**key 路径不固化，每请求现查，天然更实时**。

**建 key 时的提权防护**：只允许把 key 绑到 **role ≤ 自己的**用户上（超管除外）。否则一个 `analyst` 就能给自己造一把绑到 `admin` 用户的 key，等于提权。

### 4.4 🟢 租户绑定与校验规则

`User` 表**同时有** `tenant_id`（主租户，String64）和 `tenant_ids`（JSON 列表，可访问的租户集合）——见 [core.py:19-21](../../src/octoever/models/core.py#L19-L21)。而 JWT 里的 `tenant` 取的是**主租户** `user.tenant_id`，不是列表。

因此 `api_keys.tenant_id` 是**必填单值**，建 key 时校验：

```python
允许的租户 = {user.tenant_id} | set(user.tenant_ids or [])
assert key_tenant_id in 允许的租户, "该用户无权访问此租户"
```

**为什么必须单租户**：

- 中间件往 `scope["tenant_id"]` 塞的是**一个值**（[tenant.py:133](../../src/octoever/middleware/tenant.py#L133)），所有 store 都按它过滤。一个请求只能在一个租户上下文里。
- 跨租户 key 需要「每次请求选租户」（header/参数），等于把租户从凭据里挪出来——**直接推翻 §0 Q3 里「凭据是门控输入」的前提**。
- 跨租户需求 = **发多把 key**，每把独立吊销、独立审计。更清晰，不是妥协。

> 🔴 **防归属错配**：若不校验 `key.tenant_id ∈ user 的可访问租户`，就能造出一把「A 租户的 key、绑 B 租户的用户」——写出来的数据**归属字段指向 B 租户的人，却落在 A 租户的库里**。这种脏数据事后极难清理。

---

## §5 存储设计

### 5.1 表结构

新建 `ApiKey`，放 [models/core.py](../../src/octoever/models/core.py)（与 `User` / `Tenant` / `SsoFlow` 同属「meta 库核心表」）。

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | `String(12)` PK | 短 id（见 §3.7 主流风格）。**对外可暴露**，用于列表与审计 |
| `tenant_id` | `String(64)` indexed, **not null** | 🔴 门控的输入（§4.4） |
| `username` | `String(64)` indexed, **not null** | 🔴 绑定的真实用户（§4.1） |
| `name` | `String(64)` | 人读标签，如「客户A的MCP集成」。**审计里显示这个** |
| `key_hash` | `String(128)` **unique**, indexed | `sha256(明文)`。🔴 **不存明文** |
| `key_prefix` | `String(16)` | 明文的前 8~12 字符，**仅供 UI 显示**（`oct_a1b2c3d4…`） |
| `scopes` | `JSON` nullable | 预留（D3）。P0 恒为 `null` |
| `created_by` | `String(64)` | 谁创建的（可追溯） |
| `created_at` | `DateTime` | |
| `last_used_at` | `DateTime` nullable | 🔴 **必须节流写**（§5.5） |
| `expires_at` | `DateTime` nullable | `null` = 永不过期（D4） |
| `revoked_at` | `DateTime` nullable | 非空即失效 |
| `revoked_by` | `String(64)` nullable | 谁吊销的 |

`__table_args__` 与其它核心表一致：`{"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}`。

> **不做软删除**：吊销 = 置 `revoked_at`，行**保留**（审计要能回溯「这把 key 曾经存在过」）。物理删除只走数据清理。

### 5.2 🔴 为什么**必须**是独立表——不能放 `Tenant.config`

本仓有强烈的「JSON config 零迁移」传统（`crawl_sources` / `data_sources` / `crawl_templates` 等 6–7 个 store 都住 `Tenant.config`）。但 **`api_keys` 绝不能进 `Tenant.config`**：

```python
# utils/tenant_config_store.py:60-64
.with_for_update()  # MySQL 行锁：跨进程串行化读改写（SQLite 无 op）
```

`_save_config`（`:72-77`）是**整包 `deepcopy` 回写** `row.config`，写入前要 `SELECT ... FOR UPDATE` **锁住整个租户行**。文件头三处显式警告「并发写不同 key 互相覆盖（lost update）」。

👉 **`last_used_at` 是每请求都要更新的字段。放 `Tenant.config` 等于每个 API 调用都去锁租户行**，把该租户**所有** store 的写操作串行化——这是灾难级的写放大。

**结论**：独立表 + 独立事务。这是本设计里**唯一**要新增的表，不适用「JSON config 零迁移」惯例。

### 5.3 哈希算法：`sha256`，**不是** bcrypt 🟢

**不要**用存密码的那套慢哈希（bcrypt/argon2）。

| | 密码 | API key |
|---|---|---|
| 熵 | 低（人选的，可字典攻击） | **高**（32 字节 CSPRNG，不可猜） |
| 必须慢哈希吗 | ✅ 是（抗爆破） | ❌ 否（没有可爆破的空间） |
| 每请求校验 | 一次性登录 | **每次请求** |

慢哈希在这里是**纯负担**：没有可猜的输入，慢哈希只带来每请求的 CPU 开销。`sha256` 足够，且必须快（§6.5 不缓存）。

> 生成：`secrets.token_urlsafe(32)`，前缀 `oct_`。明文**只在创建响应里返回一次**。

### 5.4 建表与迁移：**两边都写**（照 §3.5 的仓库惯例）

1. **Alembic 迁移**：`alembic/versions/` 新增一条，`down_revision` 指到当前唯一 head **`e4f5a6b7c8d9`**，用**带类型注解**的写法：

   ```python
   down_revision: Union[str, Sequence[str], None] = 'e4f5a6b7c8d9'
   ```

   > ⚠️ **动手前必须现跑 `alembic heads` 取 head**，别抄本文档里的哈希（会随时间变），更别用 `grep "^down_revision"` 判断（文件是带类型注解的写法，grep 会把**所有**迁移都报成 head）。

2. **`ensure_api_keys_table(engine)` 幂等守卫**：仿 `ensure_alert_rule_templates_table`（[utilities.py](../../src/octoever/models/utilities.py)），自省后建表；挂进 `models/base.py` 的 `init_meta_db` 串联列表（`:90-175`）。

   👉 这一步**不是可选的**——本仓历史上就是靠它防「重启了新代码但没跑迁移 → 缺表 502」。

3. **注册模型**：`models/__init__.py:10-21` 的汇总 import 里加上（否则 `create_all` 看不到）。

### 5.5 `last_used_at` 的写节流 🟡

每请求都写 `last_used_at` = 每请求一次 UPDATE。建议**节流**：

```python
# 距上次记录超过 5 分钟才写；进程内先判，避免无谓 UPDATE
if key.last_used_at is None or (now - key.last_used_at) > timedelta(minutes=5):
    self.touch(key.id)
```

- 精度损失可接受（巡检判「空置 N 天」，不需要秒级精度）。
- 顺带避免把 binlog / 行锁打满。

---

## §6 校验设计

### 6.1 插入点

`TenantMiddleware.dispatch`，**在 [tenant.py:117](../../src/octoever/middleware/tenant.py#L117) `extract_token` 之后、`verify_token` 之前**（[tenant.py:121](../../src/octoever/middleware/tenant.py#L121)）：

```python
token = extract_token(request)          # 现状：tenant.py:117
if not token:
    return 401

# ── 新增：前缀分流 ──
if token.startswith(API_KEY_PREFIX):     # "oct_"
    return await self._dispatch_apikey(request, call_next, token)
# ── 原 JWT 路径不变 ──
payload = verify_token(token)            # 现状：tenant.py:121
...
```

**放在这里的好处**：所有**匿名放行分支**（§6.4）都在**更上方**，天然被跳过——不需要在那 5 个分支里各加一次判断。

### 6.2 凭据区分：靠前缀

- JWT 是 `eyJ...`（base64 的 `{"` 开头）
- API key 是 `oct_...`

前缀互斥，判断是**一行 `startswith`**。不需要解析、不需要 try/except。

### 6.3 校验步骤

`_dispatch_apikey` 依次：

| # | 检查 | 失败响应 |
|---|---|---|
| 1 | `sha256(token)` 命中某行 | `401 Invalid API key` |
| 2 | `revoked_at is None` | `401 API key revoked` |
| 3 | `expires_at is None or expires_at > now` | `401 API key expired` |
| 4 | 绑定的 User 仍存在（`UserStore.get(username)`） | `401 User no longer exists` |
| 5 | `key.tenant_id ∈ user 的可访问租户` | `401 API key tenant mismatch` |
| 6 | （**不校验** `token_version`——D6） | — |

全部通过后，注入 scope：

```python
request.scope["tenant_id"] = key.tenant_id      # 🔴 注意不是 user.tenant_id
request.scope["username"]  = key.username
request.scope["role"]      = user.role          # 🔴 从 User 行取实时值（§4.3）
request.scope["api_key_id"]   = key.id          # 新增，供审计用
request.scope["api_key_name"] = key.name
response = await self._dispatch_with_tenant(request, call_next)
# 🔴 直接 return，不走下面的滑动续期
return response
```

**步骤 5 为何用 `key.tenant_id` 而不是 `user.tenant_id`**：key 可以绑定到用户的**非主租户**（§4.4 允许）。若写成 `user.tenant_id`，多租户用户的 key 会**静默落到错误的租户**。

### 6.4 🔴 必须排除的分支（API key 路径**不能**碰的三处）

| 位置 | 分支 | 为什么必须排除 |
|---|---|---|
| [tenant.py:140](../../src/octoever/middleware/tenant.py#L140) | `maybe_reissue_token(payload)` | 机器客户端不该拿到续期 token；且此处 `payload` 是 JWT 的，key 路径根本没有 |
| [tenant.py:142-144](../../src/octoever/middleware/tenant.py#L142-L144) | `X-Refresh-Token` 响应头 + `set_session_cookie()` | 🔴 **机器客户端不该被写浏览器 cookie**；也会污染 `auth_cookie_enabled` 的语义 |
| [tenant.py:114-116](../../src/octoever/middleware/tenant.py#L114-L116) | `?token=` query 通道 | 已被**刻意移除**（防 Referer/日志泄漏）。🔴 **不要为「方便 MCP」把它加回来** |

> **匿名放行分支**（`_is_public` / `OPTIONS` / 分享链接 / 扩展名豁免 / 测试旁路，见 `tenant.py:86/89/93/100/108`）在插入点**上方**，自动不受影响——但要在测试里**逐条回归**，确认加了分流后它们仍然放行。

### 6.5 🟡 不缓存 key 查询

**建议不加缓存**，每次请求实查。

- 现状**已经不缓存用户数据**（§3.3），加缓存 key 是**引入不一致**。
- 缓存会带来**吊销延迟**——而「删一行立即失效」正是这套设计的核心承诺（§1.1 目标 2）。
- 代价可控：一次索引命中的哈希查询，和现有的用户查询同量级。

> 若将来确有性能压力，加缓存时**必须**把「吊销」做成主动失效（而非等 TTL），否则核心语义就破了。

---

## §7 吊销与生命周期

### 7.1 语义

| 动作 | 效果 | 影响范围 |
|---|---|---|
| **吊销单把 key** | 置 `revoked_at` + `revoked_by` | 🔴 **仅该集成**。该用户的浏览器会话、其它 key **全部无感** |
| **停用绑定用户** | 用户的 `locked_until` / 删除 | 该用户的**所有** key（步骤 4 拦截） |
| **改密码** | `token_version += 1` | 🔴 **不影响 key**（D6） |
| **过期** | `expires_at` 到点 | 仅该 key |
| **批量吊销** | 按 `(tenant, username)` 全量吊销 | 核选项，显式审计 |

### 7.2 巡检（D4 的兜底）🟡

沿用 `background.py` 的 patrol 模式（如 `run_cost_patrol`），新增一个：

```python
def run_api_key_patrol():
    """空置 key 巡检：last_used_at 超过 N 天 → 告警 / 可选自动禁用。"""
```

- 阈值走配置（与 `crawl_quota_daily_pages` 等同类风格）。
- **默认只告警、不自动禁**——自动禁用一个可能只是「季节性」的集成会造成事故；告警让人来判断。

---

## §8 审计、限流与管理面

### 8.1 审计

**现状**：`audit(user: str, action: str, detail: str, ip: str = "")`（[audit_log.py:360](../../src/octoever/utils/audit_log.py#L360)）；`audit_action(request, action, detail)`（[deps.py:511-519](../../src/octoever/api/deps.py#L511-L519)）从 `scope` 取 username、从 `request.client.host` 取 ip（**未走 X-Forwarded-For**，恒为直连对端）。

`audit_log` 表列（[utilities.py:16-26](../../src/octoever/models/utilities.py#L16-L26)）：`id String(8)` / `tenant_id String(64)` / `timestamp` / **`user String(64)`** / **`action String(32)`** / `detail Text` / `ip String(45)`。

**方案**：

- `user` 填**绑定的 username**（保持成本归因、归属一致）。
- 🔴 **key 名写进 `detail`**（零迁移）。因为 `user` 只有 64 字符且**语义是「人」**，把 key 名塞进去会污染归属。
- ✅ **P1 已实现**：给 `audit_log` 加了 `api_key_id String(12)` 列（迁移 `c8d9e0f1a2b3` + 运行期 `ensure_audit_log_api_key_column` 幂等补列），让「哪个集成的调用量」可 SQL 聚合。
  🔴 **实现方式与「仿 `ensure_board_columns`」无关的部分才是关键**：全仓几十处 `audit(...)` 调用点**手里没有 request**（后台任务 / 调度器 / 库函数），所以**不能**给 `audit()` 加签名参数（漏改是静默的：少一列，不报错）。改走 **contextvar**，由 `TenantMiddleware._dispatch_with_tenant` 在 `call_next` 前后 set/reset，与既有的 `_current_tenant` 同一纪律。

> ⚠️ **`action String(32)` 也是紧的**，新增 action 字符串（如 `API密钥管理`）注意长度。
> 另注：爬虫相关 action 目前大面积落在 `CATEGORY_MAP` 的**「其他」**类（`采集源创建` / `解析模板创建` 等未登记）——这是**既有问题**，本设计不扩大它，但新增的 key 管理 action 应**顺手登记**进 `CATEGORY_MAP`（[audit_log.py:60-87](../../src/octoever/utils/audit_log.py#L60-L87)）。

### 8.2 限流：P1，且需要**调整中间件顺序** 🟡

**现状**：`RateLimitMiddleware` 的限流键是**纯客户端 IP**（`_hits: OrderedDict[str, list[float]]`，[rate_limit.py:53](../../src/octoever/middleware/rate_limit.py#L53)），无用户/租户/路由维度；LRU 上限 10000 IP；回环与测试客户端豁免（`:82-83`）。

🔴 **问题比「加个维度」严重**：如 §3.4 所述，限流跑在鉴权**之前**，那时 `scope` 里**什么都没有**。所以「按 key 限流」需要：

1. 把 `RateLimitMiddleware` 移到 `TenantMiddleware` **内层**；或
2. 让限流器自己解析凭据（重复实现一遍鉴权，不可取）。

**建议**：P1 做，方案取 (1)。同时保留 IP 维度作为**兜底**（防未认证洪水），形成「IP 粗限 + key 细限」两层。

> ❌ **上面这一节的方案 (1) 已被 [E21](#-实现勘误2026-09-22实码复核) 推翻**（P1 实现期发现）：
> 「移到内层」会让未认证请求绕开限流器。「两层」的结论对，但落地形态是**新增一个类**，
> 而不是搬动原来那个。实现见 [rate_limit.py](../../src/octoever/middleware/rate_limit.py) 的
> `KeyRateLimitMiddleware`。此处保留原文不改写，以便看清判断是怎么变的。

> 另外：MCP/网关会把**多个外部客户聚合成一个源 IP**——不加 key 维度的话，所有客户共享同一个 `rate_limit_per_minute`，一个客户打满全体遭殃。这是 MCP 上线后**必然会撞上**的问题。

### 8.3 管理面

- **位置**：门户 `/user` 用户中心的新 tab（与 ① 的租户管理同处）。tab 键建议 **`api-keys`**（遵循本仓「tab 键要有语义、不能用裸词」的惯例，如 `cost-models` 而非 `cost`）。
- 🔴 **不要碰 `static/spaces.html`**——那是无人链接的**孤儿页**（见 ① 的同类发现）。租户管理在用的一份是 `user.html?tab=spaces`。
- **权限**：`admin+` 管理**本租户**的 key；`super_admin` 可管理任意租户。注意这与 ① 的 D3（超管不豁免）**无关**——那是模块能力的闸门，这是租户资源的读写权限。
- **创建响应**：明文 key **只在此刻返回一次**，UI 必须做「已复制」确认 + 明示「关闭后无法再次查看」。
- **列表展示**：`name` / `key_prefix…` / `创建人` / `created_at` / `last_used_at` / 状态。**永不回显明文**。

---

## §9 安全要求

1. 🔴 **必须 HTTPS**。key 是长期 bearer 凭据，明文 HTTP 等于持续泄漏。生产走 Nginx 443 反代（见 [deploy.md](../deploy.md)）。
2. 🔴 **key 不进 URL**。理由与已移除的 `?token=` 完全相同（Referer / 代理日志 / 浏览器历史）。只走 `Authorization` 头。
3. 🔴 **只显示一次**，库里只存 `sha256`。
4. 🔴 **建 key 时防提权**：只能绑到 role ≤ 自己的用户（§4.3）。
5. 🟡 **`key_prefix` 只存明文前 8~12 字符**，够 UI 辨识即可，不足以还原。
6. 🟡 **审计要记创建/吊销**（谁、何时、给哪个租户/用户），这是安全事件回溯的唯一线索。
7. ⚠️ **`/api/docs`、`/openapi.json` 目前是匿名公开的**，且 OpenAPI **完全没有声明 securityScheme**（因为鉴权走自定义中间件，不走 FastAPI `Depends`/`Security`）。这带来两个后果：
   - 未认证者能拉完整接口清单（**既有现状**，本设计不改变）；
   - MCP/客户端**无法从规范里自动生成带鉴权的工具描述**——这是 ③ 要面对的问题，**本篇不解决**，但要记录在案。

---

## §10 与租户能力门控（①）的交互

这是两篇文档的接缝，单独说清楚。

### 10.1 坐标系

```
                        features（①，纵轴：能用什么）
                              │
              crawl ✅  extraction ✅  nl2sql ❌
        ┌─────────────────────┼──────────────────────┐
   key A│  放行                │  放行                 │ 403
  （租户│                     │                       │
   acme）│                     │                       │
        └─────────────────────┴──────────────────────┘
```

一次调用通过的前提是**两个轴都满足**：凭据上的 `tenant_id` 有该能力，且凭据本身有效。

### 10.2 🟢 若 MCP server 走 HTTP 回环，门控**自动生效**

这是 ① §6 的结论在 ② 上的直接推论：① 的闸门挂在 **HTTP 中间件层**，所以只要 ③ 的 MCP server 是**把自己当成一个 HTTP 客户端**打 `localhost:8000/api/v1/...`，门控就**白拿**。

### 10.3 🔴 若 MCP server 直接调内部函数，**key 校验和门控会一起被绕过**

这与 ① 的 R10（`_ensure_crawl_landing_queryable` 拦不住）是**完全同一个坑**：

- 不走 HTTP → 中间件不执行 → **既没有 key 校验，也没有门控**。
- 而且会从「一处漏」变成「N 处漏」（每个 MCP tool 一条链路）。

> 🔴 **这是 ③ 的架构红线：MCP server 必须走 HTTP 回环，不得直接 import 内部函数。**
> 定死这一条，① 和 ② 就都是白拿；违反它，两套鉴权全部作废。

### 10.4 门控对 key 的额外含义

一个租户被**关掉某模块**后，它名下的 key **不需要单独处理**——闸门在中间件层，key 请求照常被拦（返回 403）。这正好是「租户能力」应有的语义：**能力是租户级的，与该租户用多少种凭据访问无关**。

---

## §11 工时与分期

### P0（≈3.5 人天）——完整可用

| 工作项 | 人天 |
|---|---|
| `ApiKey` 模型 + Alembic 迁移 + `ensure_api_keys_table` 守卫 + `models/__init__` 注册 | 0.5 |
| `ApiKeyStore`（generate / get_by_hash / list / revoke / touch / revoke_all_for_user） | 0.5 |
| 中间件前缀分流 + 6 步校验 + 边界（cookie/续期/匿名分支回归） | 0.5 |
| API 端点（创建 / 列表 / 吊销 / 批量吊销），含建 key 时的提权与租户校验 | 0.5 |
| 管理面（`/user?tab=api-keys`：列表 / 创建 / 一次性明文展示 / 吊销） | 0.75 |
| 审计接入（创建、吊销；`detail` 带 key 名）+ `CATEGORY_MAP` 登记 | 0.25 |
| 测试（见 §13）| 0.5 |

**P0 交付即完整**：能签发、能用、能单独吊销、能审计到集成方。**不依赖 ① 是否已实现**。

### P1（≈1.75 人天）——加固

| 工作项 | 人天 |
|---|---|
| 按 key 限流（**需调整中间件顺序**，§8.2） | 1.0 |
| `last_used_at` 空置巡检 | 0.5 |
| 审计加 `api_key_id` 列 | 0.25 |

### 与 ①、③ 的关系

- **与 ① 完全平行**，可同时开工，互不阻塞。
- **③（MCP server）必须在 ② 之后**——没有 ②，③ 没有可用的鉴权输入（§0 Q3）。

---

## §12 风险清单

| # | 风险 | 级别 | 说明与对策 |
|---|---|---|---|
| **R1** | **迁移未跑 → 缺表 502** | 🔴 | 只写迁移不写 `ensure_*` 守卫就会这样（§5.4）。**必须两边都写** |
| **R2** | **历史库 `upgrade head` 撞 1050/1060** | 🔴 | 库若是靠 `create_all` 建的，直接 upgrade 会撞「表已存在」。`ensure_*` 守卫要能容忍已存在。见 [server-upgrade-runbook.md](../server-upgrade-runbook.md) |
| **R3** | **key 明文泄漏** | 🔴 | 只显示一次 + 只存 sha256 + 必须 HTTPS（§9）。另：审计**不得**记录明文 |
| **R4** | **`last_used_at` 写放大** | 🟠 | 每请求 UPDATE。节流到 5 分钟粒度（§5.5） |
| **R5** | **归属错配**（key 租户 ≠ user 可访问租户） | 🔴 | 脏数据事后极难清理。建 key 与每请求**双重校验**（§4.4 / §6.3 步骤 5） |
| **R6** | **提权**（analyst 造 admin key） | 🔴 | 建 key 时强制 role ≤ 创建者（§4.3） |
| **R7** | **不校验 tv 的语义缺口** | 🟠 | D6 的有意取舍。对策：批量吊销端点 + 文档写明 |
| **R8** | **按 key 限流不可行**（中间件顺序） | 🟠 | §3.4 / §8.2。P1 做，需先调顺序，别低估 |
| **R9** | 🔴 **MCP 走内部函数 → key 校验与门控一起失效** | 🔴 | 与 ① 的 R10 同源。**③ 的架构红线**，必须走 HTTP 回环（§10.3） |
| **R10** | **两套「API key」概念混淆** | 🟠 | 死代码 `APIKeyMiddleware` + `settings.api_key`（§3.2）。处置见 §14 |
| **R11** | **匿名分支被误伤** | 🟠 | 加了分流后，`_is_public`/`OPTIONS`/分享链接/扩展名豁免/测试旁路 5 条要逐条回归（§6.4） |
| **R12** | **`audit_log` 列宽**：`user String(64)` / `action String(32)` | 🟡 | key 名不进 `user` 而进 `detail`；新 action 注意长度（§8.1） |

---

## §13 验收标准

### 13.1 可脚本验证（P0 必须全过）

1. **签发 → 可用**：创建 key → 用 `Authorization: Bearer oct_xxx` 调 `/api/v1/schema` → 200。
2. **吊销 → 立即失效**：吊销后再调 → 401，**且不需要等任何 TTL**。
3. **吊销隔离性**：🔴 吊销 key 后，**同一用户的 JWT 会话仍然有效**（这是本设计的核心承诺，必须专门断言）。
4. **改密码不影响 key**：改密码 → JWT 失效（`token_version`）→ **key 仍然可用**（D6）。
5. **删用户 → key 失效**：删掉绑定用户 → key 请求 401（步骤 4）。
6. **租户错配收紧**：构造 `key.tenant_id ∉ user 可访问租户` 的行 → 401（步骤 5）。
7. **提权拒绝**：analyst 尝试创建绑定到 admin 用户的 key → 拒绝。
8. **权限继承**：绑定 `viewer` 用户的 key 调需要 `analyst` 的端点 → 403（证明走的是同一个 `require_permission`）。
9. **归属正确**：用 key 发起一次问答 → `cost_records.username` / `query_history.created_by` == 绑定用户名。
10. **审计可追**：审计日志 `user` == 绑定用户名，`detail` **包含 key 名**。
11. **不写 cookie**：key 请求的响应**没有** `Set-Cookie`、**没有** `X-Refresh-Token`（§6.4）。
12. **匿名分支回归**：`_is_public` / `OPTIONS` / 分享链接 / 扩展名豁免 / 测试旁路 —— 5 条逐条仍放行（§6.4）。
13. **过期**：`expires_at` 设为过去 → 401。
14. **与门控联动**（① 已实现时）：关掉租户的 crawl → 该租户的 key 调 crawl 端点 → 403。

### 13.2 人工冒烟

- `/user?tab=api-keys` 能建 key → 明文只显示一次 → 刷新页面后列表里**看不到明文**、只看到 prefix。
- 吊销后 UI 状态正确。

### 13.3 不跑

- 不跑全量 pytest、不跑 playwright（沿用「回归只在要求时跑」的默认）。

---

## §14 改动文件清单

### 14.1 新增

| 文件 | 内容 |
|---|---|
| `alembic/versions/xxxx_api_keys.py` | 建表迁移（`down_revision` → 现跑的 head） |
| `docs/archive/api-key-design.md` | 本文档 |

### 14.2 修改

| 文件 | 改动 |
|---|---|
| [models/core.py](../../src/octoever/models/core.py) | 新增 `ApiKey` 模型 |
| [models/__init__.py](../../src/octoever/models/__init__.py) | 汇总 import 里注册 |
| [models/utilities.py](../../src/octoever/models/utilities.py) | `ensure_api_keys_table()`（仿 `ensure_alert_rule_templates_table`） |
| [models/base.py](../../src/octoever/models/base.py) | `init_meta_db` 串联列表里挂上 `ensure_api_keys_table` |
| **新增** `utils/api_key_store.py`（或 `auth/api_key_store.py`） | store：generate / get_by_hash / list / revoke / touch / revoke_all_for_user |
| [middleware/tenant.py](../../src/octoever/middleware/tenant.py) | `extract_token` 后加前缀分流 + `_dispatch_apikey` |
| **新增** `api/routes_api_keys.py` | 创建 / 列表 / 吊销 / 批量吊销 |
| [api/routes.py](../../src/octoever/api/routes.py) | 挂载新路由 |
| [utils/audit_log.py](../../src/octoever/utils/audit_log.py) | `CATEGORY_MAP` 登记 key 管理 action |
| [static/js/app.js](../../src/octoever/static/js/app.js) + [static/css/app.css](../../src/octoever/static/css/app.css) | 用户中心 `api-keys` tab（⚠️ 前端红线：爬虫样式只改 `crawl.css`；这是门户，改 `app.css`） |

### 14.3 🔴 删除（需明确拍板）

| 文件 | 内容 | 理由 |
|---|---|---|
| [middleware/auth.py](../../src/octoever/middleware/auth.py) | `APIKeyMiddleware`（**从未注册**） | 概念与本篇相反（全局单 key vs 每租户每集成），并存必然混淆 |
| [middleware/__init__.py](../../src/octoever/middleware/__init__.py):5,8 | 上述类的 import 与 `__all__` | 同上 |
| [config.py:276](../../src/octoever/config.py#L276) + `.env.example` | `settings.api_key` | 死配置，唯一的消费点在那个死中间件里 |
| [config_validator.py:111](../../src/octoever/config_validator.py#L111) | 对应的长度校验 | 同上 |

> ⚠️ **这不属于「看着像垃圾就清掉」**——它们**确实是死代码**（`main.py` 从未注册，全仓无运行时消费点），且**留着会主动制造歧义**：后来者看到 `APIKeyMiddleware` 会以为系统已支持 API key。

---

## §15 发布与回滚

### 15.1 发布

1. 部署新代码（`init_meta_db` 的 `ensure_api_keys_table` 会**自动补表**，即使没跑迁移也不会 502）。
2. 仍建议显式跑一次迁移对齐版本：
   ```bash
   docker compose exec octoever sh -c 'cd /app && alembic upgrade head'
   ```
3. **无数据迁移、无存量影响**：纯新增表，不动任何现有表/数据。
4. **无默认行为变化**：不创建任何 key，所有现有鉴权路径**逐字不变**。

### 15.2 回滚

- 🔴 **代码可回滚，表可留着**（新表无人读即无害）。
- 🔴 **不要 `alembic downgrade` 丢表**——若已签发过 key，drop 表等于静默失效一批集成，且失去审计线索。

---

## §16 范围外

- **不做 OAuth2 client credentials**（另一条路，需 IdP 支持）。
- **不做细粒度 scope**（D3 留了 `scopes` 列的口子）。
- **不做 key 自动轮换**。
- **不做 MCP server / MCP client**（③，另立文档）。
- **不改 `/api/docs` 的匿名公开状态，也不补 OpenAPI securityScheme**（§9 第 7 条，属 ③ 的前置问题）。
- **不做按租户的 key 数量配额**（P1 都不到；有需求再加）。
- **不动 `static/spaces.html` 孤儿页**。

---

## 附：一页速查

```
问题：外部集成方怎么长期调我们的接口？
答案：每租户每集成一把 key，绑到一个真实 User 行，可单独吊销。

不变式：凭据必须能推出 (tenant_id, username, role)，且 username 对应真实 User 行。

六个决策：
  D1 绑真实 User      🟢 架构强制（中间件硬要求 User 行存在）
  D2 单租户           🟢 架构强制（scope 只有一个 tenant_id）
  D3 只带 role        🟡 避免第二套权限体系
  D4 默认不过期+巡检  🟡 机器集成不能半夜断
  D5 Bearer + oct_    🟡 MCP 客户端零定制
  D6 不校验 tv        🟡 改密码不踢集成（最值得反对的一条）

三个红线：
  🔴 MCP 必须走 HTTP 回环（否则 key 校验和门控一起失效，同 ①-R10）
  🔴 last_used_at 绝不能放 Tenant.config（每请求锁租户行）
  🔴 迁移 + ensure_* 守卫两边都写（否则缺表 502）

工时：P0 3.5 人天（完整可用）／全量 5.25 人天
依赖：与 ① 平行；③ 必须在 ② 之后
```
