# OctoEver Pipeline 文档 — v0.24.10

> ⚠️ **时效性说明（2026-09-07，当前主线 v0.41.x）**：本文 NL2SQL 管线为 v0.24.10 视角。管线实现现已收口到 [src/octoever/api/pipeline.py](../../src/octoever/api/pipeline.py)（`run_pipeline()`，8 步编排 + 多候选生成 + 可选 as-of 时间回溯），HTTP 表面在 [src/octoever/api/routes_query.py](../../src/octoever/api/routes_query.py)。下文分步逻辑仍可作概念导览，函数/文件定位已漂移。新手上手入口见 [onboarding.md](../onboarding.md)。

## 架构总览

```
用户自然语言问题
      │
      ▼
┌──────────────────────────────────────────────────────────────┐
│ Step 0   语义解析             SemanticResolver                │  0 LLM
│          匹配业务术语/指标/关系，注入 LLM 上下文                │
│ Step 1   Schema 检索           ChromaDB 向量检索 Top-K 表      │  0 LLM
│ Step 2   Few-shot 检索         ChromaDB 向量检索相似示例       │  0 LLM
│ Step 3   语义缓存查找           ChromaDB 余弦相似度匹配         │  0 LLM
│ Step 4   上下文 + Prompt 模板   读取历史 Q/A + 加载 Prompt      │  0 LLM
├──────────────────────────────────────────────────────────────┤
│ Step 5   🤖 LLM 生成 SQL       sql_gen_model                 │  第 1 次 LLM
│            缓存命中 → 跳过                                    │
├──────────────────────────────────────────────────────────────┤
│ Step 6   校验 + 自动修复        sqlglot AST 解析               │  0 LLM
│            失败 → fix_sql (sql_gen_model，最多 2 次)          │  +0~2 LLM
│          SQL 解释 (可选)        sql_gen_model                 │  +0~1 LLM
│            仅 include_explanation=true 时执行                 │
├──────────────────────────────────────────────────────────────┤
│ Step 7   执行 SQL              DB 查询                        │  0 LLM
│          🧠 结果解读            light_model                    │  +1 LLM
│          💭 推荐追问            light_model                    │  +1 LLM
│            仅 include_insight=true 且有数据时执行              │
├──────────────────────────────────────────────────────────────┤
│ Step 8   记录历史 + 对话        JSON 文件持久化                │  0 LLM
│            含结果摘要，增强多轮指代理解                        │
└──────────────────────────────────────────────────────────────┘
      │
      ▼
SSE 流式响应 → 前端渲染
  { sql, explanation, columns, rows, row_count,
    insight, followup_questions, analysis_type,
    from_cache, retry_count, total_elapsed_ms }
```

## LLM 调用统计

### 模型分配

| 模型 | 调用场景 | 特点 |
|------|----------|------|
| `sql_gen_model` (默认 deepseek-chat) | SQL 生成、SQL 修复、SQL 解释 | 主模型，需高精度 |
| `light_model` (默认 deepseek-chat) | 结果解读、推荐追问 | 轻量模型，快速便宜 |

> 可通过 `.env` 的 `SQL_GEN_MODEL` / `LIGHT_MODEL` 分别配置。

### 各场景调用次数

| 场景 | sql_gen_model | light_model | 合计 |
|------|:---:|:---:|:---:|
| 正常查询 | 1 | 2 | **3** |
| 缓存命中 | 0 | 2 | **2** |
| 校验失败 (1 次修复) | 2 | 2 | **4** |
| 开启解释 (include_explanation=true) | 2 | 2 | **4** |
| 关闭执行 (execute=false) | 1 | 0 | **1** |
| 关闭洞察 (include_insight=false) | 1 | 0 | **1** |
| 0 行结果 | 1 | 0 | **1** |

### 耗时分布参考

```
缓存命中场景 (约 8~12s):
  Step 1-4  检索+上下文     ~0.5s   (ChromaDB + JSON)
  Step 5    LLM 生成 SQL    ⏭️ 跳过
  Step 6    校验            ~0.05s  (sqlglot 本地)
  Step 7    执行 SQL        ~5-8s   ← 瓶颈 (DB 查询)
  Step 7    结果解读         ~0.8s   (deepseek-v4-flash)
  Step 7    推荐追问         ~0.7s   (deepseek-v4-flash)
  Step 8    记录            ~0.02s  (JSON 写入)

LLM 生成场景 (约 10~15s):
  同上 + Step 5 LLM 生成 ~2-3s
```

## 后台日志格式 (v0.6.0)

每步统一输出 `Step N/8 — xxx完成 (X.XXs)`，示例：

```
[abc123] Step 1/8 — Schema 检索完成 (0.23s)
[abc123] Step 2/8 — Few-shot 检索完成 (0.15s)
[abc123] Step 3/8 — 缓存未命中 (0.08s)
[abc123] Step 4/8 — 上下文 + Prompt 模板完成 (0.01s)
[abc123] Step 5/8 — LLM 生成完成 (2.34s, tokens=856)
[abc123] Step 6/8 — SQL 校验通过 (retries=0, 0.05s)
[abc123] Step 7/8 — 执行完成 (42 rows, 0.31s)
[abc123] Step 7/8 — 解读完成 (type=ranking, 0.82s)
[abc123] Step 7/8 — 推荐追问完成 (4 questions, 0.71s)
[abc123] Step 8/8 — 记录完成 (0.02s)
[abc123] Pipeline 总耗时: 4234ms (4.2s)
```

## 三层缓存机制

```
问题输入
  │
  ├─ L1 完全匹配      0 token   直接返回 SQL
  ├─ L2 变量替换      0 token   正则替换变量值
  └─ L3 LLM 填值      ~200 tokens  轻量 LLM 调用替换变量
  │
  └─ Miss → 走正常 LLM 生成
```

注：缓存只存 SQL，不存执行结果和洞察（数据会变）。

## 对话上下文增强 (v0.5.0)

多轮对话时，LLM 上下文包含最近 5 轮的信息：

```
## Conversation History
Q1: 昨天哪个品类增长最快？
SQL1: SELECT category, SUM(revenue)...
Result1: 母婴品类环比增长 23.5%    ← v0.5.0 新增

Q2: 这个品类按周拆分               ← LLM 能理解"这个"=母婴
SQL2: SELECT week, SUM(revenue)...
Result2: 周环比数据显示...          ← v0.5.0 新增
```

## 安全机制

| 层级 | 机制 | 说明 |
|------|------|------|
| AST 校验 | sqlglot 解析语法树 | 拒绝 INSERT/UPDATE/DELETE/DROP 等写操作 |
| 执行限制 | `sql_timeout=30s` `max_result_rows=1000` | 超时 + 行数截断 |
| API 鉴权 | JWT 多租户 | HS256 签名，24h 过期，role 权限控制 |
| IP 限流 | 滑动窗口 | 默认 120 req/min |

## 版本历史

| 版本 | 日期 | 关键变化 |
|------|------|----------|
| v0.6.0 | 2026-06-27 | 稳定性增强：Pipeline 分步日志、前端耗时显示、中文洞察、macOS 代理修复 |
| v0.10.0 | 2026-06-28 | 品牌更名 OctoEver、欢迎页重设计、左侧栏优化、SQL 解释中文化 |
| v0.11.0 | 2026-06-29 | 卡片渲染增强、Dashboard/Board 修复、表格样式优化 |
| v0.11.4 | 2026-07-01 | 对话回放存储 rows、对话自动创建、JSON 引号修复、Prompt GROUP BY 规则 |
