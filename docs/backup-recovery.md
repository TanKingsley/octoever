# 备份与恢复（P0 生产加固）

OctoEver 全量备份工具：一条命令备份「元数据库 + 业务库 + data/ 珍贵目录」，
支持跨部署（docker-compose / 裸机 / 开发环境）运行。恢复按本页流程执行。

## 备份内容

| 内容 | 来源 | 产物 |
|------|------|------|
| 元数据库 | `META_DATABASE_URL` | `backup/meta_<时间戳>.sql` / `.sqlite` |
| 业务库（空间默认库） | `DATABASE_URL` | `backup/business_<时间戳>.sql` / `.sqlite` |
| data/ 目录 | `项目根/data` | `backup/octoever-data_<时间戳>.tar.gz` |

data/ 打包会**排除可再生成目录**：`models/`（模型权重）、`chroma*`（向量库索引，可重建）、
`logs/`、`mysql/`（容器数据文件）、`hugging*`（HF 模型缓存）。

> 说明：租户级业务库（`tenants.database_url` 列指向的独立库）不在默认产物内。
> 多租户隔离部署时请对每个租户库单独执行一次 `mysqldump`（或为该租户配 `DATABASE_URL`）。

## 手动备份

```bash
cd /opt/octoever
.venv/bin/python scripts/backup.py                          # 全量备份到 ./backup
.venv/bin/python scripts/backup.py --backup-dir /data/bk    # 指定目录
.venv/bin/python scripts/backup.py --no-data                # 只备份数据库
```

产物先写 `*.tmp` 再原子改名：半途崩溃不会留下半个备份文件。
`.backup.lock` 持锁防并发备份（第二个备份会直接跳过）。

## 定时备份

两种方式二选一：

### A. 内置后台任务（推荐）

`.env` 配置：

```
BACKUP_ENABLED=true
BACKUP_DIR=./backup
BACKUP_KEEP_DAYS=14
BACKUP_HOUR=3
```

服务启动后每天 `backup_hour:00` 自动备份一次；`data/.last_backup` 记日期防同日重复。
（配置项说明见文末「环境变量表」）

### B. crontab（不依赖服务进程）

```bash
0 3 * * * cd /opt/octoever && .venv/bin/python scripts/backup.py >> /var/log/octoever-backup.log 2>&1
```

## 恢复流程

> ⚠️ **先停服务再恢复**。在线恢复可能把运行中写入的数据覆盖成旧版本，或造成锁/文件竞争。
> 恢复工具默认拒绝执行，必须显式 `--force` 确认。

```bash
# 1. 停止服务
#    docker-compose 部署：docker compose down
#    裸机部署：停掉运行 octoever.main 的进程

# 2. 恢复 data/ 目录（整包）
cd /opt/octoever
.venv/bin/python scripts/backup.py --restore backup/octoever-data_20260830_030000.tar.gz --force

# 3. 恢复 SQLite 库（meta_*.sqlite / business_*.sqlite）
.venv/bin/python scripts/backup.py --restore backup/meta_20260830_030000.sqlite --force

# 4. 恢复 MySQL 库（meta_*.sql / business_*.sql）—— 工具会打印手工命令
export MYSQL_PWD='<密码>'
mysql -h 127.0.0.1 -P 3306 -u root octoever_meta < backup/meta_20260830_030000.sql
mysql -h 127.0.0.1 -P 3306 -u root anti_fraud_case < backup/business_20260830_030000.sql

# 5. 重启服务，验证：登录、查一个历史任务/版本快照、执行一次 NL2SQL
```

`--restore` 拒绝条件：

- 备份目录存在 `.backup.lock`（有备份正在运行）→ 拒绝；
- 未传 `--force` → 拒绝（保护误操作）。

## 恢复演练（P0-3，建议每月一次）

**备份成功 ≠ 恢复得了。** 演练会取最近一套产物，**在一次性目标里真恢复一遍**，验三件事：
读得开（gzip/tar/sqlite 完整性）、装得进（SQLite 复制到临时目录 / MySQL 导入 `octoever_drill_*`
临时库）、数得出（恢复库的表集合与源库一致，行数并排打印）。全程不碰生产库与生产文件。

```bash
.venv/bin/python scripts/restore_drill.py --force                 # 取 BACKUP_DIR 里最新一套
.venv/bin/python scripts/restore_drill.py --force --backup-dir /data/bk
.venv/bin/python scripts/restore_drill.py --force --keep          # 保留临时库/目录供排查
```

退出码 `0` = 三件事都验过；`1` = 报告里有一条 ❌（少表、导入失败、产物读不开、没有客户端…）。
🔴 三条边界：必须显式 `--force`；SQLite 只恢复到**副本**；MySQL 临时库名以 `octoever_drill_`
开头且**断言不等于生产库名**，正常结束时 `DROP`（`--keep` 除外，会提示你手工删）。

## mysqldump 从哪来（容器 / 裸机）

备份工具自动调用本机 `mysqldump`（`MYSQL_PWD` 传凭据，不进命令行参数）。

- **docker compose（推荐路径）**：自动备份由 `background.run_backup` 在 **octoever 容器内**
  起子进程执行 ⇒ 用的是**镜像里那个**。出厂镜像已装 `default-mysql-client`
  （= mariadb-client），且 Dockerfile 里有构建期断言 `mysqldump --version`，删了/装不上会直接构建失败。
  ⚠️ compose 的 `mysql` 服务**没有发布 3306 端口**（原始 compose 里是注释掉的）⇒
  **宿主侧跑脚本这条路默认不通**，别照旧文档在宿主机装 client 就以为能连。
- **裸机 MySQL**：`apt install mysql-client`（或 `mariadb-client`），确认 `which mysqldump` 可用。

🔴 **退出码就是判据**：`0` = 期望的产物三件都齐；`1` = 至少一件**期望的**产物没产出
（"哪个库没配"不算失败，`META_DATABASE_URL` 为空本来就该跳过）。修复前缺 `mysqldump` 时
`_dump_db` 只打一行 ⚠️，退出码仍是 0 ⇒ 每日自动备份"成功"地只打包了 data/，两个库一个字节都没有。
现在非 0 时 `background.run_backup` **不会**写 `data/.last_backup`，下一轮会重试并在日志里报错；
超管「生产就绪度」横幅也会以 `backup_dump_client` 报出来。

🔴 **容器部署的 `BACKUP_DIR` 必须落在挂载卷上**：compose 已把它钉成 `/app/backup` 并挂了
`./backup`。默认值 `./backup` 在容器里是 `/app/backup` 的**可写层** —— 重建镜像/`down` 后整个
目录消失，而"当天已备份"的记录还在。⛔ 也别指到 `/app/data/backup`：打包 data/ 时会把旧备份
一起打进新备份（排除表里没有它）。

## 环境变量表

| 键 | 默认 | 说明 |
|----|------|------|
| `BACKUP_ENABLED` | `false` | 是否启用内置每日自动备份 |
| `BACKUP_DIR` | `./backup` | 备份产物目录（相对项目根） |
| `BACKUP_KEEP_DAYS` | `14` | 超过此天数的旧备份自动清理 |
| `BACKUP_HOUR` | `3` | 每日自动备份的小时（本地时区） |
| `BACKUP_DIR`（环境变量） | — | 手动运行时覆盖备份目录 |
| `BACKUP_KEEP_DAYS`（环境变量） | — | 手动运行时覆盖保留天数 |
