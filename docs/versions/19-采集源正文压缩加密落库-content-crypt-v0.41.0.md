# 采集源正文压缩加密落库 + 资源大盘口径修复（v0.41.0，同版本合入）

新建采集源时 `content` 正文字符特别多——用户希望「压缩 + 加密」再落库（不是单纯加密，是**体积与安全**双诉求）。
产品约束已确认：**正文加密后不需要被 SQL/NL2SQL 检索**（检索走标题/URL/日期等元数据）。
本次落地 = 每源开关 `content_crypt`（默认关）→ persist 接缝处对正文与 **text 型自定义字段**
落库前 **zlib 压缩 + AES-256-GCM 加密**，带 `oc1:` 前缀的 base64 存回**原 TEXT 列**。
前端 ④调度&入库 加开关行 + 后端七处改动 + 5 组测试，见下。

## v0.41.0 — content_crypt（2026-09-06）

### 1. 方案：单接缝变换 + 前缀自标识读侧解密

- **单接缝**：`persist_crawl_results` 里 `_build_rows` 之后的同一份 `storage_rows` 同时喂
  db 分支的 `write_rows_to_table`（业务表）与 `record_snapshot`（版本快照）→ 一个点两 sink 全加密，
  `write_rows_to_table`/`record_snapshot` **内部不改**（它们本就不动入参）。
- **不透明拷贝**：restore / deliver / as-of 从快照读到的已是存储形态 → 原样拷贝回表，**不双重加密**。
- **读侧前缀统一解密**：值以 `oc1:` 开头才尝试解密，其余（legacy 明文 / 开关中途打开 / 其它列）
  原样直通 → **无需源配置列集**。解密失败（换钥等）WARN 并返回原密文串——正文绝不静默消失。
- 变换列集 = `{"content"}` ∪ {声明/回退为 text 型的自定义字段}（varchar/int/date…结构化字段保持明文可 SQL 过滤）。

### 2. 后端改动

- 新模块 `src/octoever/crawl/content_crypt.py`：`PREFIX="oc1:"`、目的盐 `b"octoever:crawl:v1:"`、
  nonce 12B、TEXT 信封守卫 `_MAX_STORED_ENVELOPE_CHARS=60000`；
  `_key_bytes()` = 独立 env 原文，或空回退「盐+jwt_secret」sha256 派生（mirror email_scheduler）。
  `encrypt_text`（压缩→AESGCM→信封；异常上抛）、`decrypt_text`（前缀判定/失败返原密文）、
  `transform_rows_for_storage`（浅拷行 + 只动 cols + 超守卫该格回退明文并 WARN）、`decrypt_rows_human`。
- `persist.py`：`_crypt_columns_for(source)`（text 型筛，parse_coltype lazy import）+ 接缝
  `storage_rows = transform_rows_for_storage(...)` if flag on；db/none/file 快照喂 storage_rows、
  file 分支 `render_rows(rows,...)` 留明文 rows（下载品明文）。
- `versioning.py`：`_CONFIG_KEYS` 补 `"content_crypt"` → 快照 config 溯源当时是否加密。
- `export.py`：`_out(v)` 统一对 `oc1:` 前缀值解密 → `run_rows_csv`/`table_rows`/`snapshot_row_csv`/`snapshot_row_xlsx` 全出明文。
- `routes.py`：`get_source_version` 详情返回前 `decrypt_rows_human(ver["data"])`（人类读出口）；restore/deliver 不动。
- `source_store.py`：`_EDITABLE_KEYS` + `_new_source` 默认 False + `update()` bool 归一（非敏感键，不触发重审批）。
- `config.py` + `.env.example`：`crawl_content_encryption_key` / `CRAWL_CONTENT_ENCRYPTION_KEY`（独立密钥建议显式设）。

### 3. 前端（frontend-crawl）

`SourceFormModal.vue` ④调度&入库卡 incremental 下加同款 `.toggle` 行「正文压缩加密落库」+ `.field-note`
（content/text 字段落库前 zlib+AES-256-GCM、正文不再可 SQL/NL2SQL 检索、结构化字段保持明文、密钥 env）；
`blank()`/`applyTemplate()`/源水合/`buildPayload()` 四处接线。构建 crawl-dist 一次通过。

### 4. 验证（123 passed）

- 新 `tests/test_content_crypt.py`：空/None/非 str 直通、长中文+emoji roundtrip、信封前缀且不含明文子串、
  legacy 明文直通、错钥→返原密文、随机 nonce 两密文不同、守卫回退明文、浅拷不改原、decrypt_rows_human 全叶子、
  独立钥优先于 jwt / jwt 派生回退语义。
- `tests/test_crawl_runs.py` 增 `TestContentCryptPersist`（flag on→落库 content=`oc1:` 可解回 + url 明文 +
  快照同密文 + config 含开关；text 型字段加密 + int 字段明文；flag off 明文回归；file 分支产物明文但快照加密）
  + `TestContentCryptExport`（run_rows_csv/table_rows/snapshot csv+xlsx 出明文、无 oc1）。
- `tests/test_crawl_versioning.py` 增 sanitize 保留开关、restore 不透明拷贝（oc1 原样落表可解回）、
  版本详情路由 GET 返回明文 data。
- 定向跑 `.venv/bin/python -m pytest tests/test_content_crypt.py tests/test_crawl_versioning.py tests/test_crawl_runs.py tests/test_crawl_persist.py --no-cov` → 123 passed。

## v0.41.0 — 资源大盘口径修复（同版本合入）

审查「资源大盘」页发现四类口径/布局问题，本次一并修复（合入本版本，非独立发版）：

1. **按源排行源改名裂行修复**（usage.py `_merge_src`）：run 行的 source_name 是开始时的快照，源改名后旧行留旧名——
   原先 name 进聚合键 → 改一次名排行裂成两行。改为**只按 source_id 归并**，显示名取「最近一次执行」对应的源名（`_pick` 记录最新 finished_at 的名字）。测试 `test_rename_keeps_single_row`：旧名昨日 + 新名今日 → 一行、显示新名、fetched/runs 相加。
2. **「抓取占比」改真实占比**（UsageView.vue）：原按本页前 50 行做分母 → 分页下比例失真。改为**占 totals.fetched 全量累计**（页无关、总和=100%），带保底 1.2% 条形可见宽度 + tooltip 明细。
3. **KPI 口径文案对齐**：「执行轮次」改 occurrences 口径 tooltip（非持续 crawl_runs ∪ crawl_run_rounds，持续父行不重复计）——与后端一致。
4. **data_bytes 死扫移除**（usage.py）：`_data_bytes()` 大盘 totals 曾每 60s 全扫 `data/{tenant}`（无消费字段）——随巡检磁盘块上移平台级后无字段读它 → 删除函数与消费，保留 `raw_bytes`（crawl_raw 目录，60s TTL 缓存）。同步删 `test_crawl_usage_patrol.py` 的委托测试、改 docstring。
5. **柱图细节补全**：bar 数值区显示 `抓取/产出`（`.n-fetched`/`.n-produced` 双色）、hover 补 成功/失败/终止 三态行。

后端 `usage.py` + 前端 `UsageView.vue`/`crawl.css`（`.share-cell`/`.usage-bar.grow`/`.share-pct`/`.hint-inline`/`.bar-num` 双色，全部 crawl.css 范围内）+ 测试
`test_crawl_usage.py`（rename 单行等）/`test_crawl_usage_patrol.py`（删 data_bytes 委托）。合入验证：上面 251 passed 含本组。

## 边界 / 限制（v1 明确不做）

- extraction 子系统 `engine_persist._save_results_to_db` 另走自己的写表 + record_snapshot
  （爬虫经抽取任务抓取正文仍明文落库）→ **v1 不覆盖**；统一前缀解密保证读侧两态（明文/密文）都正确。
- NL2SQL schema 采样会把 crawl 表 content 密文带进 LLM 上下文 → 按产品决定不可检索，接受。
- file 文件产物（TTL 30d）保持明文（下载品）；密钥轮换旧行解不开 → 读侧返原密文 + WARN（文档注明需锁钥，自动重加密不在范围）。
- 存量明文行 / 开关中途打开 → legacy 明文与新密文可共存，读侧直通正确，无迁移。
- 后端无 `--reload`，改动需重启生效。
