# OctoEver 查询数据流

> ⚠️ **时效性说明（2026-09-07，当前主线 v0.41.x）**：本文描述早期 CDN 主工作台（`static/js/app.js` 内 `doQuery()`）→ 后端的交互细节，未标注版本、部分函数名/文件已随重构漂移。概念链路仍成立：主工作台 → `POST /api/v1/query/stream`（SSE）→ [api/pipeline.py](../src/octoever/api/pipeline.py) `run_pipeline()`。新手上手入口见 [onboarding.md](onboarding.md)。

## 一、完整链路

```
用户输入
  → 前端 doQuery()
  → POST /api/v1/query/stream (SSE)
  → 后端 _run_query_pipeline()
  → 返回 response (含 history_id)
  → 前端存入 Q.messages[i].data
  → 收藏/历史面板消费
```

---

## 二、前端 doQuery() 流程

### 消息发送

```
1. 用户输入 "统计本月用户增长"，回车
2. fullQ = _contextTable ? "[表:case_account] 统计本月用户增长" : "统计本月用户增长"
3. addMessage({ type:'q', text:q, id: Date.now()+Math.random() })
    → Q.messages[0] = { type:'q', text:'统计本月用户增长', id: 1719744000.123 }
4. addMessage({ type:'loading', stage:'schema', text:'正在检索相关表...', id: ... })
5. POST /api/v1/query/stream { question: fullQ, dialect, execute, ... }
```

### SSE 流式接收

```
6. 逐条接收 stage 事件：schema → fewshot → cache → llm → validation → execution → insight
7. 最终收到 stage:'done' 事件 → finalData（包含全部 19 个字段）
8. 移除 loading 消息
9. addMessage({ type:'result', data: finalData, id: ... })
    → Q.messages[1] = { type:'result', data: finalData, id: 1719744000.991 }
```

### 消息列表最终结构

```
Q.messages = [
  {
    type: 'q',
    text: '统计本月用户增长',
    id: 1719744000.123,       ← 前端临时 msg id（时间戳+随机数）
    index: 0                   ← 在数组中的位置
  },
  {
    type: 'result',
    data: {
      question: "[表:case_account] 统计本月用户增长",
      sql: "SELECT COUNT(*) FROM ...",
      insight: "**核心结论**\n本月新增3421人...",
      followup_questions: ["按日拆分趋势"],
      analysis_type: "trend",
      history_id: "a3b7c2e1f456",  ← 后端持久化 ID
      ...
    },
    id: 1719744000.991          ← 前端临时 msg id
  }
]
```

---

## 三、后端 _run_query_pipeline() 流程

### 管道步骤

```
Step 1: Schema 检索   → schema_prompt
Step 2: Few-shot 检索 → fewshot_prompt
Step 3: 缓存查询      → 命中则跳过 LLM
Step 4: 对话上下文    → conversation_history
Step 5: LLM 生成 SQL  → gen_result.sql
Step 6: SQL 校验      → validation_errors
Step 7a: SQL 执行     → columns, rows, row_count
Step 7b: 结果解读     → insight, followup_questions, analysis_type
Step 8: 记录历史      → history_id
```

### Step 8 关键代码

```python
# history/store.py add()
history_entry = _get_history_store().add(
    question=req.question,
    sql=gen_result.sql,
    dialect=req.dialect,
    row_count=row_count if executed else 0,
    from_cache=from_cache,
    insight=_insight_to_text(insight),    # JSON → markdown 转换
    followup_questions=followup_questions,
    analysis_type=analysis_type,
)
history_id = history_entry.id   # uuid.uuid4().hex[:12]
```

### 返回给前端

```python
return dict(
    question=req.question,
    sql=gen_result.sql,
    explanation=explanation,
    executed=executed,
    columns=columns,
    rows=rows_data,
    row_count=row_count,
    truncated=truncated,
    execution_error=exec_err,
    validation_errors=validation_errors,
    retry_count=retry_count,
    from_cache=from_cache,
    conversation_id=conv_id_out,
    insight=insight,
    followup_questions=followup_questions,
    analysis_type=analysis_type,
    total_elapsed_ms=total_ms,
    history_id=history_id,          ← 前端用此 ID 调历史 API
)
```

---

## 四、两种 ID 的区别

| | 消息 ID (`msg.id`) | 历史 ID (`data.history_id`) |
|---|---|---|
| 谁生成 | 前端 `Date.now() + Math.random()` | 后端 `uuid.uuid4().hex[:12]` |
| 示例值 | `1719744000.123` | `a3b7c2e1f456` |
| 存储位置 | `Q.messages[i].id` | `Q.messages[i].data.history_id` |
| 生命周期 | 页面刷新即消失 | 持久化在 `data/<tenant>/query_history.json` |
| 用途 | Vue `v-for :key` 渲染 | API 定位（收藏标记、删除等） |
| q 消息有吗 | ✅ | ❌ |
| result 消息有吗 | ✅ | ✅ |

---

## 五、收藏/取消收藏流程

### 三处触发点

| 位置 | 方法 | 如何获取 history_id |
|---|---|---|
| 消息气泡 hover → ☆ | `msg-question.saveFav()` | 从相邻 `Q.messages[index+1].data.history_id` 取 |
| 历史条目右侧 ☆ | `Q.toggleFav(h)` | `h` 是完整历史条目，自带 `h.id` |
| 右侧面板收藏卡片 | `Q.toggleFav(f)` | `f` 是收藏对象，通过 `data._executeSavedFav` 执行 |

### Q.toggleFav(h) 逻辑

```
h = { id, question, sql, favorite, insight, followup_questions, analysis_type }

if h.favorite == false (添加收藏):
  → POST /api/v1/favorites       { name, question, sql, group, insight, followup_questions, analysis_type }
  → POST /api/v1/history/:id/favorite

if h.favorite == true (取消收藏):
  → 按 question 匹配，DELETE /api/v1/favorites/:fav_id 逐个删除
  → POST /api/v1/history/:id/favorite

finally:
  → loadFavorites()  刷新收藏列表
  → loadHistory()    刷新历史列表
```

### 消息气泡 saveFav() 特殊处理

```js
// 不从历史 API 查找，直接从 Q.messages 中相邻 result 消息取 history_id
const resultMsg = Q.messages[this.index + 1];
const data = resultMsg?.data;
const h = {
  question: this.text,
  sql: data?.sql,
  id: data?.history_id,           // ← 精确定位
  insight: data?.insight,
  followup_questions: data?.followup_questions,
  analysis_type: data?.analysis_type,
};
await Q.toggleFav(h);
```

---

## 六、HistroyEntry vs Favorite 字段对比

| 字段 | HistoryEntry | Favorite |
|---|---|---|
| id | ✅ uuid(12) | ✅ uuid(12) |
| question | ✅ | ✅ |
| sql | ✅ | ✅ |
| created_at | ✅ | ✅ |
| favorite | ✅ | ❌（历史特有标记位） |
| dialect | ✅ | ❌ |
| row_count | ✅ | ❌ |
| from_cache | ✅ | ❌ |
| insight | ✅ (markdown) | ✅ (markdown) |
| followup_questions | ✅ | ✅ |
| analysis_type | ✅ | ✅ |
| group | ❌ | ✅ "默认" |
| name | ❌ | ✅ 收藏展示名 |

### 去重逻辑 (FavoritesStore.add)

```python
# 按 (question, sql) 唯一去重
for existing in self._items:
    if existing.question == question and existing.sql == sql:
        # 已存在：补齐 insight 后直接返回
        if insight and not existing.insight:
            existing.insight = insight
            existing.followup_questions = followup_questions or []
            existing.analysis_type = analysis_type or ""
            self._save()
        return existing
# 不存在：新建
```

---

## 七、涉及接口总览

```
GET  /api/v1/history?limit=100          ← 查询历史列表
GET  /api/v1/history/hot?limit=8        ← 热门查询
POST /api/v1/history/:id/favorite       ← 切换收藏标记（改 history.json）
DELETE /api/v1/history/:id              ← 删除单条历史
DELETE /api/v1/history                  ← 清空历史

GET  /api/v1/favorites?group=xxx        ← 获取收藏列表
POST /api/v1/favorites                  ← 新建收藏
PUT  /api/v1/favorites/:id              ← 更新收藏（改名/改分组）
DELETE /api/v1/favorites/:id            ← 删除收藏
POST /api/v1/favorites/groups           ← 新建收藏分组
PUT  /api/v1/favorites/groups/:name     ← 重命名分组
DELETE /api/v1/favorites/groups/:name   ← 删除分组

POST /api/v1/query                      ← 查询（非流式）
POST /api/v1/query/stream               ← 查询（SSE 流式）
POST /api/v1/execute                    ← 直接执行 SQL
```

---

## 八、Insight 存储格式

LLM 返回的 insight 可能是 JSON cards 或 markdown，后端存入历史前通过 `_insight_to_text()` 统一转为 markdown：

```
LLM 返回:
  {"cards":[{"title":"趋势","body":"环比增长12%"},{"title":"结论","body":"..."}]}

存储结果:
  **趋势**
  环比增长12%

  **结论**
  ...
```

前端历史/收藏展开态用 CSS `max-height + overflow-y:auto` 展示，SQL 棕色左边条、Insight 紫色左边条。
