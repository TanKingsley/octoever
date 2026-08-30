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

## compose 内 MySQL 的 mysqldump

备份工具自动调用本机 `mysqldump`（`MYSQL_PWD` 传凭据，不进命令行参数）。
若 `mysqldump` 不在 PATH，或 MySQL 在容器内，两种处理：

- **裸机 MySQL**：`brew install mysql-client` 后确认 `which mysqldump` 可用；
- **容器 MySQL**：脚本直接连 `DATABASE_URL` 指向的 127.0.0.1:3306 端口
  （docker-compose 已映射），宿主机装了 mysql-client 即可。容器内路径不用管。

## 环境变量表

| 键 | 默认 | 说明 |
|----|------|------|
| `BACKUP_ENABLED` | `false` | 是否启用内置每日自动备份 |
| `BACKUP_DIR` | `./backup` | 备份产物目录（相对项目根） |
| `BACKUP_KEEP_DAYS` | `14` | 超过此天数的旧备份自动清理 |
| `BACKUP_HOUR` | `3` | 每日自动备份的小时（本地时区） |
| `BACKUP_DIR`（环境变量） | — | 手动运行时覆盖备份目录 |
| `BACKUP_KEEP_DAYS`（环境变量） | — | 手动运行时覆盖保留天数 |
