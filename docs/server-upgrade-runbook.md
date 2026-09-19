# OctoEver 服务器重新部署 Runbook（升级既有部署）

> 适用：已用 docker-compose 部署过一版（`octoever`/`reranker`/`mysql`/`chromadb`/`redis` sidecar），
> 现在要**升级到新代码 / 新依赖 / 跑过数据库迁移**的完整流程。
> 面向小白可读：命令可直接复制，路径按服务器实际仓库目录调整。
>
> 基线：2026-09-06 由「爬虫板块上服务器」触发撰写 —— 覆盖两个真实踩坑：
> ① 镜像停在 2026-08-17，而 `requirements.txt`/`Dockerfile` 已到 2026-09-06，容器缺 4 个新依赖；
> ② 服务器库是 app「启动自动建表（create_all）」一路建出来的（无 `alembic_version`），
> `alembic upgrade head` 直接撞 `1050 Table 'xxx' already exists`。
>
> 关联：首次安装见 [deploy.md](deploy.md)；滚动/零停机发布见 [zero-downtime-deploy.md](zero-downtime-deploy.md)；
> 备份与恢复见 [backup-recovery.md](backup-recovery.md)；爬虫上线清单见 [crawl-production-cutover-checklist.md](crawl-production-cutover-checklist.md)。

---

## 0. 先回答一句话：这版要不要「重新打镜像」？

OctoEver 的 docker-compose 把 **`./src:/app/src:ro` 只读挂载**进容器 —— **纯 Python 代码改动不用重建镜像**，
git pull 后 restart 即生效（后端无 `--reload`）。但 **pip 依赖、Dockerfile 层**是构建时烤进镜像的，不在挂载里，
改了就得重建。

判断只需两条命令对比时间：

```bash
docker inspect octoever --format '{{.Created}}'          # ① 镜像构建时间
git log -1 --format='%ci' -- requirements.txt Dockerfile  # ② 依赖/镜像定义最后改动
```

| 判断 | 动作 |
|---|---|
| ② **晚于** ①（requirements.txt 或 Dockerfile 改过） | **必须重建镜像**（见 §2） |
| 只改了 `src/` 下的代码 | `git pull` + `docker compose restart`（见 §1） |
| 本次带了数据库结构改动 | **额外**做 §4 的迁移（独立一步，restart 不会自动迁移） |

> 本次实例：镜像 `2026-08-17`、依赖 `2026-09-06` → 缺 `cryptography / prometheus-client / cssselect / redis`
> 四个运行时依赖（分别服务 SMTP/正文加密、爬虫观测指标、合规检查 CSS 选择器、试抓预览快照缓存）→ 必须重建。

---

## 1. 只改代码：git pull + restart（最快路径）

仅当 **`requirements.txt` 与 `Dockerfile` 自上次构建后未变** 时用这条：

```bash
cd <服务器仓库目录>
git pull
docker compose restart octoever reranker
```

- `./src` 挂载只读，容器进程重启后读到的就是新代码。
- 若 compose 文件（`docker-compose.yml`）也改了 → 用 `docker compose up -d` 重建容器配置，不是 `restart`。
- 验证见 §5。

---

## 2. 重建镜像（依赖 / Dockerfile 已变的完整路径）

依赖与 Dockerfile 落后时，重建 `octoever` 与 `reranker` —— **两个服务共用 `octoever:latest` 同一个镜像名，
必须一起 build**，否则只 build 一个会把另一个也悄悄换到新镜像。

```bash
cd <服务器仓库目录>
git pull

# 默认：不带 JS 渲染（镜像精简）
docker compose build octoever reranker
docker compose up -d
```

要启用可选 JS 渲染（`fetch.render="playwright"`，Dockerfile build-arg）时，构建前置该变量：

```bash
ENABLE_PLAYWRIGHT=1 docker compose build octoever reranker && docker compose up -d
# 首次构建会多下 chromium ~150MB + 系统库；之后同一镜像不开也不需反复建
```

重建很慢是正常的：要重拉 CPU 版 torch + 全量依赖（国内源已写进 Dockerfile）。等待期间可先做 §4 的准备判断。

---

## 3.（推荐）升级前备份元数据库

迁移动的是 `octoever_meta`，先落一份快照（业务库如需可另行全量备份）：

```bash
cd <服务器仓库目录>
docker compose exec -T mysql sh -c \
  'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction --databases octoever_meta' \
  > backup_octoever_meta_$(date +%F_%H%M).sql
ls -lh backup_octoever_meta_*.sql
```

> `-T` 关掉 TTY 让 stdout 重定向干净；密码取自 mysql 容器内环境变量，不需手填。
> 完整备份/恢复流程见 [backup-recovery.md](backup-recovery.md)。

---

## 4. 数据库迁移（最容易踩坑，重点）

**先记住一个事实**：OctoEver **不会自动跑 alembic**。启动时 `init_meta_db` 只做两件事 ——
若库里**没有** `alembic_version` 表 → 用 `create_all` 把缺的表**补建**（只 ADD、绝不动已有表）；
若**有** `alembic_version` → 跳过 create_all，schema 交给 Alembic。生产必须**手动**跑迁移。

### 4.1 先判断你的库是哪一种形态

```bash
docker compose exec -T octoever python - <<'PY'
from sqlalchemy import inspect, text
from octoever.models import get_meta_engine
e = get_meta_engine()
names = inspect(e).get_table_names()
print('alembic_version 表存在:', 'alembic_version' in names)
if 'alembic_version' in names:
    # SQLAlchemy 2.0：Engine 不再有 .execute，须走 connect()
    with e.connect() as conn:
        rows = conn.execute(text('SELECT version_num FROM alembic_version')).fetchall()
    print('当前迁移版本:', [r[0] for r in rows])
PY
```

> 版本号更直观的读法（与上面等价）：`docker compose exec octoever sh -c 'cd /app && alembic current'`。
> 若某次 `upgrade` 中途失败，`alembic_version` 表会存在且停在失败前版本 —— 输出 `True` 不代表库已正常托管。

- 输出 **`alembic_version 表存在: True`** → 库已是 Alembic 托管 → 走 §4.2 正常增量即可。
- 输出 **`False`**（老部署常见，本次就是）→ 库是 `create_all` 一路建的 → **直接跑 `alembic upgrade head` 必撞 1050**，
  必须走 §4.3 的「认账」流程。

### 4.2 形态一：Alembic 已托管 → 正常增量升级

```bash
docker compose exec octoever sh -c 'cd /app && alembic upgrade head'
docker compose exec octoever sh -c 'cd /app && alembic current'   # 应显示 head 版本号
```

### 4.3 形态二：create_all 自建库（1050 修复，本 runbook 核心）

**1050 根因**：库里所有表是 app 启动时 `create_all` 建好的（已存在），但没有任何逐条迁移历史。
`alembic upgrade head` 从空开始，第一条建表（如 `alert_channels`）就撞上已存在的表 → `1050 already exists`。

**修复 = 先补全缺失表、再让 Alembic 认账（stamp head），全程不删任何数据。**
**顺序不能反**：`stamp head` 会写入 `alembic_version`，之后 app 启动就不再 create_all ——
所以必须先显式 create_all 把「当前代码新增但库里还没有的表」落库，再 stamp。

```bash
# ① 材料化「当前代码」缺的所有表（幂等：只 ADD 缺失表，绝不动已有表/数据）。
#    导入 octoever.models 会注册全部模型（core/crawl/alerts/... 与 alembic env.py 同一集合）。
docker compose exec -T octoever python - <<'PY'
from octoever.models import Base, get_meta_engine
Base.metadata.create_all(bind=get_meta_engine())
print('create_all done: 缺失表已补齐（已有表/数据未动）')
PY

# ② Alembic 认账：物理表结构 = 当前代码 create_all 产物 = 迁移链 head → 直接标记到 head，
#    不再逐条 CREATE（1050 的根源就在这）。stamp 只写 alembic_version，不动业务数据。
docker compose exec octoever sh -c 'cd /app && alembic stamp head'

# ③ 确认已就位（应打印 head 版本串，不再是报错/空）
docker compose exec octoever sh -c 'cd /app && alembic current'
```

> **为什么不能 `alembic upgrade head` 硬上 / 不能 `DROP` 表**：库若先由 create_all 建、后由 alembic 增量管，
> 是仓库历来的开发形态；硬上会反复 1050，DROP 会丢数据。stamp 是唯一安全的收敛点。

### 4.4 存量老表的已知缺口（create_all 不改已有表列，需定向补）

`create_all` 只**建新表**，从不为已有表加列/改列宽（已有表的新列靠 app 启动的 `ensure_*_columns` 幂等补，
但**列类型加宽不在其列**）。若你的 `alert_history` 表是早期建的、`rule_id` 还是 `VARCHAR(12)`，
爬虫长 rule_id（如 `crawl_anticrawl_pause`，22 字符）在 MySQL 严格模式会写库报错。检查：

```bash
docker compose exec -T octoever python - <<'PY'
from sqlalchemy import text
from octoever.models import get_meta_engine
e = get_meta_engine()
with e.connect() as conn:   # SQLAlchemy 2.0：Engine 不再有 .execute
    row = conn.execute(text(
        "SELECT COLUMN_TYPE FROM information_schema.COLUMNS "
        "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='alert_history' AND COLUMN_NAME='rule_id'"
    )).first()
print('alert_history.rule_id 列宽:', row[0] if row else '表/列不存在')
PY
```

显示 `varchar(12)` → 加宽（幂等，只改列宽不碰数据）：

```bash
docker compose exec -T octoever python - <<'PY'
from sqlalchemy import text
from octoever.models import get_meta_engine
e = get_meta_engine()
with e.begin() as conn:   # DDL 需 begin() 提交；SQLAlchemy 2.0 无 Engine.execute
    conn.execute(text("ALTER TABLE alert_history MODIFY rule_id VARCHAR(64) NOT NULL"))
print('rule_id 已加宽到 64')
PY
```

### 4.5 从此以后的发布：库已是 Alembic 托管

§4.3 收敛后，**以后每次 pull 带新迁移**都走正常增量，不会再撞 1050：

```bash
cd <服务器仓库目录>
git pull
docker compose exec octoever sh -c 'cd /app && alembic upgrade head'   # 只 ALTER 缺的列 / 建新表
docker compose restart octoever reranker
```

> ⚠️ 上面这条只对「`create_all` 能复现」的迁移成立。若新迁移里有**改主键 / 改列类型 / 删列 / 改索引**，
> 先读 §4.6 —— 那类迁移在 `stamp head` 的库上会被**静默跳过**。

> 注意：若某次迁移半路失败（MySQL DDL 非事务），`alembic_version` 可能停在中间版本 ——
> 不要重复整跑，先 `alembic current` 看停在哪，再判断是接着 upgrade 还是按 §4.3 收敛。

### 4.6 ⚠️ `create_all` 复现不了的迁移：`stamp head` 会把它**静默跳过**

§4.3 的 `stamp head` 有一个**隐含前提**：

> 物理表结构 == 当前代码 create_all 的产物 == 迁移链 head

对**纯新增**（建表、加列）成立；对下面这些**不成立**，因为 `create_all` 永远不会做它们：

| 变更类型 | `create_all` 会做吗 |
|---|---|
| 建缺失的表 | ✅ |
| 加列（配合 `ensure_*_columns` 幂等补） | ✅ |
| **改主键 / 唯一约束** | ❌ |
| **改列类型 / 宽度** | ❌ |
| **删列** | ❌ |
| **加 / 改索引** | ❌ |

一旦 head 里含有 ❌ 类变更，`stamp head` 会让它**永远不执行**；而 alembic 认为已到 head，
之后 `upgrade head` 也不会补 → 新代码读新列直接报错。

#### 本次（v0.87.1）正是第一笔这样的迁移

`alert_channels` 主键 `type` → `id`（迁移 `b1c2d3e4f5a6`）。旧结构下**全库每种渠道只能存在一行**，
第二个租户打开「告警通知」必然报错。

**正确做法 = 分段 stamp：先认账到「最后一笔 `create_all` 能复现的迁移」，再 `upgrade` 让剩下的真跑。**

```bash
# ① 先 create_all 补齐缺失的表（同 §4.3 第①步，幂等，不动已有表/数据）
docker compose exec -T octoever python - <<'PY'
from octoever.models import Base, get_meta_engine
Base.metadata.create_all(bind=get_meta_engine())
print('create_all done')
PY

# ② 认账到 f4a5b6c7d8e9（它及之前的迁移都是纯新增，create_all 已复现）
docker compose exec octoever sh -c 'cd /app && alembic stamp f4a5b6c7d8e9'

# ③ 让剩下的真跑 —— 本次 = alert_channels 换主键
docker compose exec octoever sh -c 'cd /app && alembic upgrade head'

# ④ 应打印 b1c2d3e4f5a6
docker compose exec octoever sh -c 'cd /app && alembic current'
```

**主键是否真的换了，必须单独验** —— 这是「`stamp` 有没有把迁移吞掉」的唯一判据，别省：

```bash
docker compose exec mysql mysql -uroot -p"$(grep '^MYSQL_ROOT_PASSWORD=' .env | cut -d= -f2)" octoever_meta \
  -e "SHOW CREATE TABLE alert_channels\G" | grep -E 'PRIMARY KEY|UNIQUE KEY'
# 期望：PRIMARY KEY (`id`)
#       UNIQUE KEY `uq_alert_channels_scope` (`tenant_id`,`owner_user_id`,`type`)
```

> **已经照老 §4.3 跑过 `stamp head` 了？** 不丢数据，把版本号**倒回去**再 upgrade 即可：
>
> ```bash
> docker compose exec octoever sh -c 'cd /app && alembic stamp f4a5b6c7d8e9'
> docker compose exec octoever sh -c 'cd /app && alembic upgrade head'
> ```
>
> `stamp` 只写版本号、不碰业务数据，倒回去是安全的。

#### 另一种常见形态：版本号落后于实际结构

§4.1 只区分了「有没有 `alembic_version` 表」，但还有第三种情况 ——
**表存在、版本号却停在旧位置**，而更靠后的迁移效果早已被运行期 `create_all` 落库
（本仓库开发库实测：`alembic_version` 停在 `f3a4b5c6d7e8`，但下一笔 `f4a5b6c7d8e9` 的
`crawl_runs.continuous/rounds` 两列、`crawl_run_rounds` 表及 3 个索引**全都已存在**）。

此时直接 `upgrade head` 会撞 **`1060 Duplicate column`**（或建表的 `1050`），
因为那一笔迁移没有存在性守卫。处理同上：**先 `stamp` 到已生效的那一笔，再 `upgrade`**。

> **判断依据永远是自省，不是 `alembic_version`。** 拿不准就先逐项查目标表/列/索引是否存在。

#### 以后该 stamp 到哪：按规则判，别背版本号

打开 `alembic/versions/` 看「head 到目标之间有没有 ❌ 类变更」：

```bash
docker compose exec octoever sh -c 'cd /app && alembic history -r f4a5b6c7d8e9:head'
```

- 有 ❌ → 用「stamp 到它之前 + `upgrade head`」；
- 全是 ✅ → §4.3 的 `stamp head` 依然适用。

#### ⚠️ 但 ❌ 内部还要再分一次：看**被跳过的后果**，不是看符号

上面那张表按「`create_all` 会不会做」分类，够用但有例外 ——
**同样是 ❌，跳过之后的后果可能天差地别**：

| ❌ 的种类 | 迁移被 `stamp head` 吞掉后 |
|---|---|
| 改主键 / 唯一约束 | 🔴 **新代码读新列直接报错**（`b1c2d3e4f5a6` 就是这类，见上） |
| 改列类型 / 宽度 | 🔴 同上（旧宽度装不下新值，静默截断或报错） |
| **删列** | ✅ **无害** —— 新模型已不引用它，多留一列不会报错 |
| 加索引 | 🟡 只影响性能，功能不受影响 |

**实例：v0.89.0 的 `c2d3e4f5a6b7`（告警受众 P2）属于「❌ 但可以 `stamp head`」**：

- 建 `alert_subscriptions` → `create_all` 会补 ✅
- `alert_rules` / `cost_models` 加 `audience` → 运行期 `ensure_*_audience_column` 启动即补，
  迁移那步也**带自省守卫**（`"audience" in _columns(table)` 才 ADD）→ **先重启还是先 upgrade 都幂等** ✅
- `alert_rules` 删 `recipients` → 空壳字段（库里全 `{}`、代码零引用）→ 跳过无害 ✅

判据一句话：**打开迁移文件看它 `drop_*` 的是「列/表」还是「约束/主键」** ——
前者被吞掉只是留个残壳，后者被吞掉是新代码当场读错列。

---

## 5. 验证（重建 + 迁移都做完后）

```bash
# 容器与健康
docker compose ps
curl -s localhost:8000/healthz                              # {"status":"ok"}（进程活）
curl -s -o /dev/null -w '%{http_code}\n' localhost:8000/api/v1/health   # 200（依赖全就绪）

# 依赖是否齐了（重建镜像后应有，缺则说明镜像仍旧）
docker compose exec octoever python -c \
  "import cryptography, prometheus_client, cssselect, redis; print('deps ok')"

# 迁移状态应等于本地 head（两者一致才对）
docker compose exec octoever sh -c 'cd /app && alembic current'
git -C <服务器仓库目录> log -1 --format='%h %s' -- alembic/versions

# 爬虫侧冒烟：登录后开「采集源」页；新建/试抓一条即见任务行
curl -s localhost:8000/metrics | head -5                     # prometheus 文本（crawl_* 需 CRAWL_METRICS_ENABLED=true）
```

---

## 6. 回滚

- **代码回滚（最快）**：`./src` 挂载 → 切回旧提交后 restart：
  ```bash
  git checkout <旧tag或commit> && docker compose restart octoever reranker
  ```
- **镜像回滚**：重建前先记下旧镜像 ID，出问题 tag 回去：
  ```bash
  docker images octoever:latest --format '{{.ID}}'   # 重建前执行，记下 OLD_ID
  docker tag <OLD_ID> octoever:latest && docker compose up -d
  ```
- **迁移回滚**：§4 的 create_all / stamp 只加表、写版本号，**不删不改已有数据**，一般无需回滚；
  若 §4.4 的 ALTER 后想还原列宽，先确认无超长数据再 `MODIFY ... VARCHAR(12) NOT NULL`。
  数据层面的恢复一律走 [backup-recovery.md](backup-recovery.md)。

---

## 7. 常见坑速查

| 坑 | 现象 | 处置 |
|---|---|---|
| 依赖落后重建 | crawl 指标/合规/预览缓存报 ImportError 或静默降级 | 按 §0 判断后 §2 重建 |
| create_all 库直接 alembic | `1050 Table 'xxx' already exists` | §4.3：先 create_all 补表 → `stamp head` |
| stamp 顺序反了 | 新表（crawl_* 等）永远建不出来 | 必须先显式 create_all 再 stamp（§4.3 顺序） |
| **版本号落后于实际结构** | `1060 Duplicate column` / `1050`（迁移无存在性守卫） | **§4.6**：`stamp` 到**已生效**的那一笔 → `upgrade head`（别信 `alembic_version`，以自省为准） |
| **`stamp head` 吞掉改主键类迁移** | 版本号显示 head，但表结构是旧的 → 新代码读新列报错 | **§4.6**：`stamp` 到该迁移**之前** → `upgrade head`；`stamp` 只写版本号，倒回去安全 |
| 老表列宽未加宽 | 写超长 rule_id 等 MySQL 严格模式报错 | §4.4 定向 `MODIFY` |
| 迁移半路失败 | `alembic current` 停在中间版本 | 先看停点，别整跑；必要时 §4.3 收敛 |
| reranker 单独 build | 两个服务镜像互相覆盖 | 永远 `docker compose build octoever reranker` 一起 |
| 给 `octoever` 扩副本/加 `--workers` | 「终止任务」报 409「该任务正由其它服务实例执行」，任务停不下来 | 当前是**单进程**设计（终止信号是进程内字典、停机排干只覆盖本进程）——**保持 1 副本**；要横向扩须先补跨进程终止，见 [deploy.md](deploy.md) §4「已知限制 · 任务终止」 |

---

## 附：速查命令

```bash
# 判断是否要重建
docker inspect octoever --format '{{.Created}}'
git log -1 --format='%ci' -- requirements.txt Dockerfile

# 重建 + 升级 + 迁移（create_all 库形态，推荐顺序）
git pull
docker compose build octoever reranker && docker compose up -d
docker compose exec -T octoever python - <<'PY'
from octoever.models import Base, get_meta_engine
Base.metadata.create_all(bind=get_meta_engine())
print('ok')
PY
docker compose exec octoever sh -c 'cd /app && alembic stamp head'
curl -s localhost:8000/healthz
```
