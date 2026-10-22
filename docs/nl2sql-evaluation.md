# NL2SQL 效果评估（v1）—— 怎么用，以及每个数字是什么意思

> 2026-10-22 落地。目标只有一个：**改动前后，能当场拿出"正确率变了多少"**，
> 而不是靠感觉。这一步不引入新模型、不改生成逻辑，只补「尺子」。

## 1. 判据

**「这条 SQL 是对的」= 结果集一致 + 人工抽验。**

- 两侧都真执行，按**行多重集**比较：顺序无关、重复行计数、数字/日期/bytes 归一化。
- 列名一致**单独报**（`cols_match`）：换别名对业务等价、对下游拼表不等价，两个结论不合成一个数。
- 人工抽验（`good` / `fair` / `bad`）只存人的判断，**不据此算胜负**。

⚠️ 标准 SQL 自己跑不通、或结果被截断的条目**不进正确率分母**——否则测的是标准答案，不是模型。

## 2. 命令

```bash
# 0) 冷启动：把「人工策展」的 few-shot 示例导成评估集（auto 示例不收）
python scripts/nl2sql_eval.py seed --tenant default

# 1) 看一眼
python scripts/nl2sql_eval.py sets
python scripts/nl2sql_eval.py cases --set <set_id>

# 2) 跑一批（label 是人写的批次说明，对比表按它读）
python scripts/nl2sql_eval.py run --set <set_id> --label "改值索引前"

# 3) 改完东西再跑一批，然后看变化
python scripts/nl2sql_eval.py run --set <set_id> --label "改值索引后"
python scripts/nl2sql_eval.py compare --set <set_id>

# 4) 逐条明细（含生成 SQL 与标准 SQL）
python scripts/nl2sql_eval.py report --run <run_id> --all

# 5) 人工抽验
python scripts/nl2sql_eval.py rate --item <item_id> --rating good --by 张三

# 6) 标注队列：历史对话是**候选**，确认后才成为用例
python scripts/nl2sql_eval.py candidates            # 默认只列「跑出过结果」且去重、藏脏问题
python scripts/nl2sql_eval.py adopt --id <turn_id> --sql "SELECT ..." --by 张三
python scripts/nl2sql_eval.py reject --id <turn_id> --note "SQL 错在聚合" --by 张三
#    首次采纳时钉数据源（不钉 = 回放跑在默认库上，整批数字作废）：
python scripts/nl2sql_eval.py adopt --id <turn_id> --ds <数据源id> --db <库名> --by 张三

# 7) 改已经采纳的标准答案（采纳是幂等的 ⇒ 改错只有下面两条路）
python scripts/nl2sql_eval.py adopt --id <turn_id> --sql "..." --overwrite   # 重采，原地改用例
python scripts/nl2sql_eval.py case-edit --set <set_id> --case <case_id> --sql "..."
python scripts/nl2sql_eval.py case-delete --set <set_id> --case <case_id>
#    case-delete 会把那条候选**打回**标注队列；只删用例不删决定的话它会永远消失。

# 8) 删掉建错的整套（用例 / 历史批次 / 条目 / 标注决定一起删）
python scripts/nl2sql_eval.py set-delete --set <set_id>          # 只打印会删什么
python scripts/nl2sql_eval.py set-delete --set <set_id> --yes    # 真删
```

运维大盘 `/dashboard` 改成**左右换页**（顶部 ‹ › / 标签，键盘 ← → 也可切）：

- **第 1 页「运行概览」**：线上流量口径的 4 张卡片 + 趋势 / 方言 / 高频表 3 张图；
- **第 2 页「评测与标注」**：「NL2SQL 正确率」「评估用例」「已标注」3 张卡片
  + 「正确率趋势（按回放批次）」图（每跑一批就多一个点，`compare` 与图表是同一份数据）
  + 「标注统计」饼图。

⚠️ 两页口径不同：第 1 页是**线上流量**（缓存命中率/错误率），第 2 页是**回放评测**
（正确率 = 结果集一致 / 可判定条目），别把两边的数字混着读。两页共用同一次
`/stats/dashboard` 请求，切页不会重新拉数据。

标注队列也有页面：`/nl2sql-eval`（左队列、右详情，可直接改标准 SQL 后采纳）。
入口在**运维大盘右上角**「NL2SQL 标注队列 →」（`/dashboard`，**只对 `admin`（业务管理员）
与 `super_admin` 显示**；侧栏刻意不再放入口）。直接访问 `/nl2sql-eval` 一直有效，可收藏。
超管先 `POST /auth/switch-tenant` 切到目标空间，看到的就是那个空间的队列。

页面顶部那条还有 **评估库选择** 与 **「跑一批」**：

- 评估库只在**首次采纳**时写进评估集，之后钉死（界面变灰）——同一个集里混两个数据源，
  两批数字不可比，所以第二次带不同数据源会被后端 400 拒绝，而不是静默沿用；
- 「跑一批」调 `POST /nl2sql-eval/runs` **立即返回 run_id**，回放在后台跑，
  页面每 3 秒轮询 `GET /runs/{run_id}` 显示 `已完成/总数`。同一评估集同时只允许一批（409）；
- 「用例管理」弹层：列出所选评估集的用例，可**直接改问题 / 标准 SQL 并保存**，或删除
  （删除会把来源候选打回标注队列）。它对应 CLI 的 `case-edit` / `case-delete`，
  后端是 `PUT` / `DELETE /sets/{set_id}/cases/{case_id}`；
  弹层右上角还有**删除整套评估集**（`DELETE /sets/{set_id}`，对应 CLI 的 `set-delete`）——
  会连历史批次与标注决定一起删，所以要二次确认；有批次在跑时 409；
- 「批次明细」弹层：左列各批次（正确率 / 时间 / 进度），右侧逐条明细
  （✅ 对 / ❌ 错 / ❔ 不可判定 + 判据 + 答错时的两侧 SQL），每条可点 **好 / 一般 / 错**
  做人工抽验（再点一次清除），对应 CLI 的 `report` 与 `rate`。

⚠️ 改用例只影响**之后的**批次：历史批次里存的是当时的 question/标准 SQL（事实记录），
不会跟着变；想比较就把两边各跑一批。

## 2.1 标注队列的口径

线上跑过的每一条带 SQL 的对话都是**候选**，不是标准答案。待标注池 =

```
conversation_turns（有 sql、有 question）
  − nl2sql_eval_reviews 已决定的
  − 问题已经进了 nl2sql_eval_cases 的
  − 默认只留「跑出过结果」的（bucket=executed）
  − 默认藏掉进不了评估集的脏数据（可勾选显示）
  ⇒ 按问题去重（同问题只出现一次，标 ×N）
```

**三档状态**（`status`，⚠️ 桶名与状态名不是一回事）：

| 状态 | 判据 | 含义 |
|---|---|---|
| `ok` | 没有错误原文，且 `executed=True` | 当时跑出来了，有结果可判对错 |
| `failed` | **错误原文非空**（优先于 `executed`） | 真失败 |
| `unrecorded` | 两者皆空 | **没记下结果**的历史轮次，不是失败 |

🔴 第二条判据的优先级是实测逼出来的：有 25 条轮次 `executed=True` 却带着
「数据库查询出错：…」。先看 `executed` 会把它们画成"执行成功"。

**默认藏掉的脏数据**（勾「显示测试 / 自动生成的问题」才出现）：`q97` 这类压测序号 ·
问题本身就是一句 SQL · `[表:xxx] …` 这类表结构面板自动生成的 · **SQL 不是单条
SELECT/WITH 的**（`DROP TABLE`、把整个任务 JSON 塞进 `sql` 列的、「你好」配一句纯注释的）。
最后一条与 `adopt` 的校验同一把尺子 —— 这类候选本来就会被拒，留在默认队列里只让人白点。

**排序按时间倒序**：评估的是**现在的模型**，不是七月的模型。

三种结果：

| 动作 | 落什么 | 说明 |
|---|---|---|
| 采纳 | `cases` 新增一条 + `reviews` 记 `adopted` | 标准 SQL 默认取候选里**当时执行的那句**，可改；改完只校验「是单条 SELECT/WITH」 |
| 放弃 | 只记 `reviews.decision='rejected'` | **不复制**问题与 SQL —— 候选本身就在 `conversation_turns` 里，复制一份会立刻开始漂移 |
| 已在评估集 | 不出现在队列里 | 同一个问题不重复问人 |

采纳是幂等的：同一条候选重复采纳返回 `already=True`，不会多建用例。

## 3. 口径（每个数字的分母）

| 字段 | 含义 | 分母 |
|---|---|---|
| `accuracy` | 正确率 | 可判定条目（标准 SQL 跑通、两侧都未截断） |
| `exec_rate` | 生成 SQL 执行成功率 | 可判定条目 |
| `cols_rate` | 列名一致率 | 执行成功的条目 |
| `matched` / `mismatch` / `unknown` | 逐条三分类 | — |
| `expected_bad` | 标准 SQL 跑不通/不可判定 | **不进任何比率** |
| `avg_confidence` | 平均置信度（回放里是**纯信号分**，不含 LLM 语义校验） | 有置信度的条目 |

`accuracy = None` 表示**没测**（分母为 0），不是 0%。

## 4. 为什么回放不碰线上状态

回放用 `record=False` + `eval_mode=True`：

- 不写查询历史 / 对话 / 审计（`record`）；
- **不读、不写语义缓存**（否则第二遍复用第一遍的答案）；
- **不做 few-shot 自动入库**（否则评测自己改变被测对象，第二遍天然更准）；
- **不生成给人看的输出**：结果解读 + 推荐追问（`include_insight=False`）、SQL 解释
  （`include_explanation=False`）、以及 0 行时的**空结果诊断**（`eval_mode` 下跳过）——
  评测只比结果集，这三样一个字都不读；空结果诊断还会把问题 + SQL + 整段 schema
  再发一次 light LLM，是纯浪费；
- **不做置信度的 LLM 语义校验**（medium 分时那一趟）：它只影响 `avg_confidence`
  （正确率的**分母与逐条判定都不看置信度**），而且会让同一批题的 `avg_confidence`
  随校验抖动 —— 评测要的是可复现的**信号分**，跳过时 `semantic_check` 记为 `skipped`。

校验、重试、信号置信度（纯计算）、B6 观测照常——它们记的是真实发生的活动。

💡 **想更省 token**：生成默认是 **3 路并行候选**（`SQL_GEN_CANDIDATES=3`，取最优）。
跑评测时可以把候选数压到 1（只影响这一次进程）：

```bash
SQL_GEN_CANDIDATES=1 python scripts/nl2sql_eval.py run --set <set_id> --label "1 路快跑"
```

⚠️ 候选数会写进批次的 `config_snapshot`：**1 路和 3 路的批次不要直接比**——
那是两个不同的被测流水线。调参阶段用 1 路快跑、定稿前用线上配置复跑一批，是合理的用法。

## 5. 数据从哪来

冷启动**只**从人工策展的 few-shot 示例导入（`curated` 标签；没有时退回"所有非 auto 示例"）。
`auto`/`auto_agent` 是模型自己攒的，拿它当标准答案等于用被测物定义正确答案。

存量对话同理：历史里那 1200+ 条带 SQL 的轮次是**候选池**，不是答案池。
把它们直接灌进评估集 == 拿模型当年生成的 SQL 当标准答案，正确率恒为 100%。
唯一的入口是标注队列（§2.1）——人确认或改写之后才算用例。

评估集是**长期资产**：五张表（含标注决定 `nl2sql_eval_reviews`）都不进 30 天 TTL。

## 6. 已知边界

- 只要**结果集一致**就算对：同一业务问题写出不同但等价的 SQL，判对；写成更差的性能判对。
- 没有"部分正确"（Top-K 命中、列顺序部分一致等）——先有一把粗尺，再谈细分。
- 回放是**串行**的，大评估集会跑很久；v1 不做并发与断点续跑（同一集**不允许**两批并行）。
- 发起回放两个入口：CLI（`run`）与页面「跑一批」(`POST /runs`)，后端是同一个 `run_eval`。
  并发闸门**落在库里**（页面进程内的 409 只是快路径），所以 CLI 与页面不能同时跑同一个集。
- **进程重启留下的批次**：任务没了、行还停在 `running`。判据是「`running` 且开始于
  60 分钟内」才算活着；更老的在下次开批时被自动收成 `failed`（错误写「视为随进程重启中断」，
  **不写正确率**）。界面在批次超过 10 分钟时先提示「可能已中断」。
  ⚠️ 这是读-再写，跨进程有毫秒级竞态；目的是别白花两份钱，不是分布式锁。

## 7. 下一步（未做）

- 标注结果回流 few-shot：目前「采纳」只进评估集，**不**自动攒成 few-shot 示例。
  闭环的最后一跳（标注集 → 语料）还没接，需要先定「哪些采纳才值得教给模型」。
  🔴 **红线**：任何回流都必须把「当前评估集里的问题」排除在 few-shot 之外，否则下一批
  的正确率是虚高的（等于把答案塞进提示词）——这条必须在动手前落成代码断言，不能靠自觉。
- 页面**新建评估集**：刻意不做。用例只有两个来源（标注采纳、冷启动 seed），
  空集没有意义；要做得连「往空集手工加用例」一起设计。
- 候选池的准入还只看「有没有 SQL」：还没接「低置信 / 结果不符」这两类信号，
  也没接线上未命中（未命中根本没有 SQL，形态不同，要单独设计）。
- 失败分桶：把 `mismatch` 按「表选错 / 列选错 / 聚合错 / 过滤条件错」归类。
