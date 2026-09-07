# OctoEver API 参考

> ⚠️ **时效性说明（2026-09-07，当前主线 v0.41.x）**：本文为早期手写 API 手册，**只覆盖核心 `/api/v1` 子集，且无版本追踪、已与代码漂移**。crawl / extraction / admin / alerts / cost / review / schedule 等大块端点在文中缺失。
>
> - **权威端点来源**：FastAPI 自动生成的交互文档 **`/api/docs`**（Swagger，`/docs` 被知识库页占用，见 `main.py`），OpenAPI JSON 在 `/openapi.json`；以及路由收敛点 [src/octoever/api/routes.py](../src/octoever/api/routes.py)（crawl 另见 [src/octoever/crawl/routes.py](../src/octoever/crawl/routes.py)）。
> - **默认账号已变更**：下文 `admin/admin123` 已失效。现默认账号为 `admin` / `@staticpw110`（super_admin）与 `test` / `Aa123456`（viewer），**首登均强制改密**；生产务必修改。见 [src/octoever/auth/user_store.py](../src/octoever/auth/user_store.py)。
> - 新手上手入口见 [onboarding.md](onboarding.md)。

Base URL: `http://localhost:8000/api/v1`

## 认证

除公开端点外，所有请求需携带 JWT Token：

```bash
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"@staticpw110"}' | jq -r .token)

curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/v1/...
```

---

## 公开端点

### 登录
```
POST /auth/login
Body: {"username":"admin", "password":"@staticpw110"}
→ {"token":"eyJ...", "tenant_id":"default", "username":"admin", "role":"super_admin"}
```

### 健康检查
```
GET /health
→ {"status":"ok", "database_connected":true, "database_dialect":"mysql", ...}
```

### 系统信息
```
GET /system
→ {"version":"0.2.0", "python":"3.11.15", "uptime_seconds":3600}
```

---

## 核心查询

### NL → SQL（标准）
```
POST /query
Body: {
  "question": "查询所有用户",     // 必填
  "dialect": "SQL",               // SQL | MySQL | PostgreSQL | SQLite | Oracle
  "execute": true,                // 是否执行 SQL
  "include_explanation": false,   // 是否返回 SQL 解释
  "conversation_id": null,        // 多轮对话 ID
  "prompt_template_id": null      // Prompt 模板 ID
}
→ {
  "sql": "SELECT * FROM users",
  "executed": true,
  "columns": ["id", "name"],
  "rows": [[1, "Alice"], [2, "Bob"]],
  "row_count": 2,
  "from_cache": false,
  "retry_count": 0
}
```

### NL → SQL（SSE 流式）
```
POST /query/stream
Body: 同上
Response: text/event-stream
  data: {"stage":"schema","status":"done"}
  data: {"stage":"llm","status":"done","tokens":150}
  data: {"stage":"done","sql":"SELECT ...","rows":[...]}
```

### 直接执行 SQL
```
POST /execute
Body: {"sql": "SELECT * FROM users", "limit": 100}
```

### 格式化 SQL
```
POST /format-sql
Body: {"sql": "select id,name from users"}
→ {"formatted": "SELECT id, name FROM users"}
```

---

## Schema

### 获取表结构
```
GET /schema
→ {"tables":[{name,columns:[{name,type,primary_key}],foreign_keys:[...]}]}
```

### 重建索引
```
POST /schema/index
→ {"status":"ok", "indexed_tables":5}
```

### 表画像（按需加载）
```
GET /schema/profile?table=users
→ {"tables":[{name,row_count,columns:[{name,null_pct,distinct_count}]}]}
```

---

## 缓存

### 缓存统计
```
GET /cache/stats
→ {"enabled":true, "total_entries":42, "hit_count":15}
```

### 清空缓存
```
DELETE /cache
→ {"status":"ok", "cleared":42}
```

---

## 对话 & 历史

### 对话
```
POST   /conversations             创建
GET    /conversations             列表
GET    /conversations/{id}        详情
DELETE /conversations/{id}        删除
PATCH  /conversations/{id}        改标题  Body: {"title":"新标题"}
DELETE /conversations             清空全部
```

### 历史
```
GET    /history?limit=50&search=关键词        列表
DELETE /history/{id}                          删除单条
POST   /history/{id}/favorite                 切换收藏
DELETE /history                               清空（保留收藏）
GET    /history/stats                         统计
```

---

## Prompt 模板

```
GET    /prompts                  列表
POST   /prompts                  创建  Body: {name, system_prompt, user_prompt}
GET    /prompts/{id}             详情
PUT    /prompts/{id}             更新
DELETE /prompts/{id}             删除
POST   /prompts/{id}/default     设为默认
GET    /prompts/variables        可用变量说明
```

---

## 标注

```
GET    /annotations?status=pending   列表
POST   /annotations                  创建
PUT    /annotations/{id}             更新
DELETE /annotations/{id}             删除
GET    /annotations/export           导出训练数据
```

---

## 管理（需 admin 角色）

```
GET    /admin/config              系统配置
PUT    /admin/config              更新配置（写入 .env）
POST   /admin/test-db             测试数据库连接
POST   /admin/test-llm            测试 LLM 连接
GET    /admin/users               用户列表
POST   /admin/users               创建用户
DELETE /admin/users/{username}    删除用户
```

---

## 监控

```
GET /stats/dashboard  完整仪表盘
GET /stats/overview   核心指标
GET /stats/daily      每日趋势
GET /stats/tables     Top 表
```

---

## 导出

```
POST /export
Body: {"columns":["id","name"], "rows":[[1,"Alice"]], "format":"xlsx"}
→ .xlsx 文件（含样式）
```

## Prometheus

```
GET /metrics
→ Prometheus 格式指标
```
