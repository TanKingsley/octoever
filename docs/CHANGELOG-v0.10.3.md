# v0.10.3 — 工程质量增强版本

> 基于 v0.10.2 的四阶段代码审计与优化，共 20 项改动，24 个文件。

---

## 🔴 安全基线

| # | 改动 | 文件 |
|---|---|---|
| 1 | 密钥默认值脱敏：`openai_api_key` / `database_url` / `jwt_secret` 改为开发占位符 | `config.py` |
| 2 | 密码强度校验：新增 `validate_password_strength()`，最少 8 位 + 含字母数字，应用到 3 个入口 | `auth/user_store.py` `api/routes.py` `admin/routes.py` |
| 3 | 速率限制默认值 `0`（不限）→ `120` req/min | `config.py` |
| 4 | Zip Slip 路径穿越防护 + 递归备份 + 恢复后清全部缓存 | `admin/routes.py` |

## 🟠 工程质量

| # | 改动 | 文件 |
|---|---|---|
| 5 | 删除重复路由 `PUT /config`（第二条永不执行） | `admin/routes.py` |
| 6 | ~20 处静默 `except: pass` 全部加 `logger.warning` | `api/routes.py` `db/connector.py` `validator/sql_validator.py` `utils/email_scheduler.py` `utils/audit_log.py` `main.py` `semantic/resolver.py` |
| 7 | 租户缓存 `_t_cache` 无界字典 → `@lru_cache(maxsize=64)`，8 组件各自 LRU 淘汰 | `api/routes.py` |
| 8 | Schema 画像 N+1 查询 → 单条聚合 SQL | `api/routes.py` |
| 9 | 6 个 Store + `.env` 写入全部改用 `atomic_write_json/text`，新增 `atomic_write_text` | `utils/atomic_write.py` `utils/data_masking.py` `utils/audit_log.py` `semantic/store.py` `utils/share_store.py` `fewshot/store.py` `admin/routes.py` |
| 10 | `change_password` 新增 `Store.change_password()` 公开方法，路由不再访问私有 API | `auth/user_store.py` `api/routes.py` |

## 🟡 API 规范化

| # | 改动 | 文件 |
|---|---|---|
| 11 | 12 个端点 raw `dict` → Pydantic 模型：`AuthLoginRequest` `ChangePasswordRequest` `FormatSQLRequest` `InsightTemplateCreate/Update` `ConversationUpdateRequest` `SemanticTerm/Metric/Relation Create/Update` `AdminCreateUserRequest` | `api/schemas.py` `api/routes.py` `admin/routes.py` |
| 12 | 语义层 CRUD 移除手动 `allowed` 字段过滤，改用 `model_dump(exclude_none=True)` | `api/routes.py` |
| 13 | `PATCH /conversations/{id}` → `PUT`，前后端同步 | `api/routes.py` `static/js/app.js` |
| 14 | 3 个列表接口补齐分页：`GET /boards` `GET /audit-log` `GET /favorites` 加 `limit/offset` | `api/routes.py` |

## 🟢 可维护性

| # | 改动 | 文件 |
|---|---|---|
| 15 | 7 个魔法数字 → `config.py` 配置项：`sql_fix_max_retries` `sse_rows_cap` `stats_max_trend_days` `stats_top_tables_limit` `history_max_entries` `conversation_max_turns` `audit_max_entries` | `config.py` `api/routes.py` `history/store.py` `conversation/store.py` `utils/audit_log.py` |
| 16 | JSON 日志支持：新增 `utils/log_setup.py`，配置 `LOG_FORMAT=json` 即可切换结构化输出 | `utils/log_setup.py` `main.py` |
| 17 | F-string SQL 改为 `_quote_identifier()` 标识符校验 | `api/routes.py` |
| 18 | README 项目结构图补齐 `admin/` `interpreter/` `semantic/` `auth/` `docs/` 等模块 | `README.md` |
| 19 | CSS 工具类新增 25 个 class（`.text-sm` `.input-base` `.flex-1` `.grid-2-col` 等） | `static/css/app.css` |
| 20 | 架构文档补充：`docs/architecture.md` | `docs/architecture.md` |

---

## 改动统计

```
24 files changed, 634 insertions(+), 331 deletions(-)
新增: docs/architecture.md, src/nl2sql/utils/log_setup.py
```

## 测试

```
239 passed, 2 skipped (既有测试过时，与改动无关)
```
