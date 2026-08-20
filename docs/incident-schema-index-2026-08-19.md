# 事故报告：Schema 索引过期导致检索不到真实表（2026-08-19）

## 1. 现象

查询时报错，SQL 生成了库里不存在的表：

```
[WARNING] octoever.db.connector: ⚠️ 采样 users 失败: (pymysql.err.ProgrammingError)
(1146, "Table 'anti_fraud_case.users' doesn't exist")
[SQL: SELECT * FROM users LIMIT %(lim)s]
```

同时检索日志显示 `Rerank done in 3.1s, kept 5/7 tables` —— 检索命中了表，
但模型生成的 SQL 仍然指向不存在的 `users`。

## 2. 排查过程

### 2.1 真实库 vs 向量索引对比

| 数据源 | 表 |
|---|---|
| 真实库 `anti_fraud_case`（MySQL） | `case_account`, `case_fund_flow`, `case_info`, `case_suspect`, `case_victim` |
| 向量索引 `default_table_schemas`（ChromaDB） | **`orders`, `users`（2 张 demo 表，库里不存在）** |

### 2.2 复现（3 个不同问题，检索结果全是 demo 表）

```
query='统计每个受害人的涉案金额' → ['orders', 'users']
query='查询案件嫌疑人的身份证号' → ['users', 'orders']
query='张三的账户余额'           → ['orders', 'users']
```

### 2.3 排除的怀疑

- **测试污染？** 否。全部测试均使用 `persist_dir=tmpdir`（已逐一核对
  test_schema_retriever / test_fewshot_retriever / test_cache / test_api / test_integration），
  不会写入真实 `./data/chroma`。
- **源码建 demo 表？** 否。`src/` 中无 `orders`/`users` 表创建逻辑（仅有注释示例）。
- 结论：`orders`/`users` 是**历史 demo 配置时期遗留的旧索引数据**，一直没被清除。

## 3. 根因

三层问题叠加：

1. **索引数据过期**：`default_table_schemas` 里只有历史 demo 表 `orders`/`users`，
   真实库的 5 张 `case_*` 表从未进入索引。模型拿到的是 demo 表结构，自然生成
   `SELECT * FROM users`。
2. **`ensure_schema_indexed` 只 upsert、从不清理**：首次查询自动建索引走的是
   `index_tables` 的 upsert 增量写入，历史残留表永远清不掉，持续污染检索。
3. **一致性无校验**：索引是否与当前库表集合一致，没有任何检查；只有 admin
   手动重置才会触发重建，库结构变化（或外部数据变更）后索引不会自愈。

### 关于 `5/7 tables`

检索到 7 张 → rerank 留 5，说明当时集合里很可能已经是「2 张 demo + 5 张真实」
（首次查询 upsert 把 5 张真实表叠在 2 张 demo 之上）。rerank 保留了 5 张，
但 demo 的 `users`/`orders` 仍在上下文里，模型选中了它 → 执行失败。

## 4. 设计确认（管线上下文确实含表结构）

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

## 5. 修复

### 5.1 数据修复（已执行）

用应用自身代码路径重建索引（`clear_index()` + 从真实库 `index_tables`）：

```
重建后 count: 5
query='统计每个受害人的涉案金额' → ['case_victim', 'case_info', 'case_account', 'case_fund_flow', 'case_suspect']
query='查询案件嫌疑人的身份证号' → ['case_suspect', 'case_victim', ...]
```

demo 表已从索引清除，真实 5 张表就位。

### 5.2 代码加固（本次新增）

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

## 6. 验证

- 新增 7 个回归测试：
  - 检索器级：`get_indexed_table_names`、`rebuild_index` 清除残留表（2 个）；
  - deps 级：首次查询建索引、一致不重建、库新增表触发重建、
    残留 demo 表被清除、空库清空索引（5 个）。
- 全量回归：**594 passed / 2 skipped / 覆盖率 47.13%**（门槛 45%）。
- 真实环境稳态验证：索引与库一致时 `ensure_schema_indexed` 为 no-op，~5ms。

## 7. 后续建议

1. **重启应用**：加载今天的代码加固（含此前的掩码 A/B 修复）。
   索引修复无需重启（运行中应用的自愈逻辑会刷新到新集合）。
2. **运维提醒**：库结构变更后，可通过 `POST /api/v1/schema/index` 手动重建；
   新逻辑会在下次查询时自动检测并重建。
3. 掩码器修复（多值替换污染 + 标识符内嵌数字误掩码）与本次修复
   均待下次重启生效。

## 8. 涉及文件

- `src/octoever/schema/retriever.py`（`rebuild_index`、`get_indexed_table_names`）
- `src/octoever/api/deps.py`（`ensure_schema_indexed` 一致性比对）
- `src/octoever/cache/variable_masker.py`（掩码 A/B 修复，见独立记录）
- `tests/test_schema_retriever.py`、`tests/test_deps_schema_index.py`（新增）
