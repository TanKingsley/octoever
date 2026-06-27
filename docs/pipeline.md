# NL2SQL Pipeline 文档 — v0.5.0

## 架构总览

```
用户自然语言问题
      │
      ▼
┌──────────────────────────────────────────────────────┐
│ Step 1  Schema 检索      ChromaDB 向量检索 Top-K 表    │  0 LLM
│ Step 2  Few-shot 检索    ChromaDB 向量检索相似示例     │  0 LLM
│ Step 2.5 语义缓存查找     ChromaDB 余弦相似度匹配       │  0 LLM
│ Step 2.75 对话上下文      读取历史 Q/A + 结果摘要       │  0 LLM
│ Step 2.8  Prompt 模板    加载系统/用户 Prompt 模板     │  0 LLM
├──────────────────────────────────────────────────────┤
│ Step 3  🤖 LLM 生成 SQL  deepseek-chat               │  第 1 次 LLM
│           缓存命中 → 跳过                              │
├──────────────────────────────────────────────────────┤
│ Step 4  校验 + 自动修复   sqlglot AST 解析             │  0 LLM
│           失败 → fix_sql (deepseek-chat，最多 2 次)    │  +1~2 LLM
├──────────────────────────────────────────────────────┤
│ Step 5  解释 (可选)       deepseek-chat               │  +1 LLM
│           仅 include_explanation=true 时执行           │
├──────────────────────────────────────────────────────┤
│ Step 6  执行 SQL          DB 查询                     │  0 LLM
├──────────────────────────────────────────────────────┤
│ Step 6.5 🧠 结果解读      deepseek-v4-flash           │  +1 LLM
│           仅 include_insight=true 且有数据时执行        │
├──────────────────────────────────────────────────────┤
│ Step 7  💭 推荐追问       deepseek-v4-flash           │  +1 LLM
│           仅 include_insight=true 且有数据时执行        │
├──────────────────────────────────────────────────────┤
│ Step 8  记录历史 + 对话    JSON 文件持久化              │  0 LLM
│           含结果摘要，增强多轮指代理解                   │
└──────────────────────────────────────────────────────┘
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
| `deepseek-chat` | SQL 生成、SQL 修复、SQL 解释 | 主模型，需高精度 |
| `deepseek-v4-flash` | 结果解读、推荐追问 | 轻量模型，快速便宜 |

### 各场景调用次数

| 场景 | deepseek-chat | deepseek-v4-flash | 合计 |
|------|:---:|:---:|:---:|
| 正常查询 | 1 | 2 | **3** |
| 缓存命中 | 0 | 2 | **2** |
| 校验失败 (1 次修复) | 2 | 2 | **4** |
| 开启解释 (include_explanation=true) | 2 | 2 | **4** |
| 关闭执行 (execute=false) | 1 | 0 | **1** |
| 关闭洞察 (include_insight=false) | 1 | 0 | **1** |
| 0 行结果 | 1 | 0 | **1** |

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
| API 鉴权 | JWT 多租户 + API Key | 可选启用 |
| IP 限流 | 滑动窗口 | 可选启用 |

## 版本历史

| 版本 | 日期 | 关键变化 |
|------|------|----------|
| v0.2.0 | - | 全功能稳定版 |
| v0.3.0 | 2026-06-25 | @表名补全、对话重命名、面板拖拽 |
| v0.4.0 | 2026-06-26 | 左侧导航栏、控制栏双边界拖拽、状态栏精简 |
| v0.5.0 | 2026-06-26 | 商业问数系统：结果解读 + 推荐追问 + 对话增强 + light_model |
