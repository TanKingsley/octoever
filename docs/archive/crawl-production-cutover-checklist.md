# 爬虫管理系统 —— 上生产 Cutover 检查清单

> 用途：把「上生产还缺的环节」变成可勾选的部署动作。适用于单机自托管部署
> （docker-compose 单 octoever 容器 + mysql/chromadb/reranker/redis sidecar）。
> 代码功能本身已完成；下面基本都是 **配置 / 运维闭环** 项。
>
> 基线版本：**v0.41.1**（commit 678117b；v0.41.0 之上合入 run 级持锁崩溃恢复改分钟级，见
> docs/versions/20）。**v0.41.2**（docs/ops）补指标采集端 + 编排级告警示例 —— `deploy/monitoring/`
> （prometheus.yml / alerts.yml / alertmanager.yml / docker-compose.monitoring.yml，含进程 down、
> 容器重启、OOM 三条规则）。检查日期 2026-09-06。
> 参考：本清单对应的评估见对话记录；加固历史见 docs/archive/crawler-capability-report.md。
> 部署/重建镜像/数据库迁移（1050 create_all→alembic 收敛）全流程见 docs/server-upgrade-runbook.md。

---

## 阶段 0 — 版本与工作区（发布前置）

- [ ] 确认当前代码 = 已打 tag 的干净版本：
  ```bash
  git describe --tags --always        # 期望 v0.41.0
  git status --short                   # 期望空（无未提交/未跟踪）
  ```
- [ ] 若未来再有改动：后端 .py 无 `--reload`，**必须重启进程才生效**（把重启写进发布步骤）。

---

## 阶段 1 — P0 配置清单（上线前必须逐项做掉）

### 1.1 密钥与默认账号
- [ ] `JWT_SECRET`：≥32 字符随机串（不填**拒绝启动**，main.py lifespan 强校验）。
- [ ] 首登确认 admin 被强制改密（建号即 `must_change_password=True`，且启动迁移会检测已知默认口令 `@staticpw110` 再次强制）。**不要**用默认口令跑生产。
- [ ] 确认 `CRAWL_AUTH_BYPASS` 未设 / 为 0（生产绝不启用鉴权绕过）。

### 1.2 告警要「真到人」——目前最大缺口
巡检/失败/反爬暂停告警的代码链路全通（发 alert_history + 按渠道投递），但默认**不投递**：
- [ ] 在门户 **系统配置 → 告警渠道**（`/?open=alert-channels` —— 需管理员）配置并启用
  **至少一个租户级渠道**。**爬虫告警走的就是这一层**（`resolve_instances` ①，与谁订阅无关）；
  个人渠道（**用户中心 → 通知渠道**，`/user?tab=channels`）只影响「订阅者额外收一份」，
  配在那里**不影响**爬虫告警的投递。
  - 支持类型：`wecom`（企业微信机器人）/ `feishu`（飞书，可带签名）/ `email`（SMTP）/
    `webhook`（通用，支持 method/headers/body 模板）/ `sms`（阿里云）。
  - `email` 渠道只要配了全局 `SMTP_HOST / SMTP_USERNAME / SMTP_PASSWORD / SMTP_FROM_ADDR`
    即自动填充（未手动改时），`EMAIL_ENCRYPTION_KEY` 建议显式设独立密钥。
  - ⚠️ `.env.example` 里 `CRAWL_PATROL_CHANNELS` 的注释示例 `webhook,dingtalk` 是**陈旧注释**
    ——`dingtalk` 不是已支持渠道类型（会在发送时命中「未知渠道」）；真实值请从上述五类里挑。
- [ ] `CRAWL_PATROL_CHANNELS` 填你要巡检用的渠道 type（逗号分隔）。空 = 不告警（当前默认）。
  ```bash
  CRAWL_PATROL_CHANNELS=email        # 或 webhook / wecom,feishu 等
  ```
- [ ] **真触发一条验证到货**：临时把 `CRAWL_QUOTA_WARN_PCT` 调低（如 1）触发配额预警，
  确认收到达 → 巡检去重键当轮不重复发。验证后改回。

### 1.3 正文加密密钥（仅当会用 content_crypt 才需要）
- [ ] 决定生产是否启用 content_crypt。**启用前**设独立密钥：
  ```bash
  CRAWL_CONTENT_ENCRYPTION_KEY=<32B+ 随机串>   # 留空则回退 盐+jwt_secret 派生
  ```
- [ ] 确认语义已接受：开启源的正文在库内为 `oc1:` 密文，**不可被 SQL/NL2SQL 检索**
  （会随 schema 采样进 LLM 上下文）；结构化字段保持明文。密钥轮换 = 旧行解不开（读侧返原密文 + WARN）。
- [ ] 若爬虫会经 extraction 抽取任务抓取：该路径正文**仍明文落库**（v1 边界），确认可接受。

### 1.4 指标采集 + 「进程死了谁先知道」
`/metrics` 由 main.py 恒挂（容器内网无需鉴权；爬虫业务指标 `crawl_*` 才受 `CRAWL_METRICS_ENABLED`
门控，默认开）。**采集端与容器死亡告警示例已提供**（`deploy/monitoring/`，见其 README）：
- [ ] 在仓库根目录拉起监控侧车：`docker compose -f docker-compose.yml -f
      deploy/monitoring/docker-compose.monitoring.yml up -d prometheus alertmanager cadvisor`。
- [ ] 替换 `deploy/monitoring/alertmanager.yml` 的 `<占位>` 为真实接收端（企微/飞书 webhook 或
      email），并与 app 内业务告警落到同一群。cAdvisor 需 privileged + docker.sock —— 非受信环境
      可不下它（只留 `up` 告警），删 cadvisor job 与两条容器规则即可。
- [ ] 验证三条编排告警能响：`promtool check rules` + `docker kill octoever` 触发重启（见
      deploy/monitoring/README.md「验证告警真的能响」）。三条规则 = 进程 down（up==0）/ 容器重启
      （restart 计数）/ OOM kill（cgroup 事件）。⚠️ 不依赖 `process_start_time_seconds`（本环境
      prometheus_client 未注册 process collector，/metrics 无 process_*）。
- [ ] 确认存活/就绪探针接对：
  - `GET /healthz` = 轻量 liveness（只证明进程活，刻意不探依赖，供编排探针）。
  - `GET /api/v1/health` = 深度就绪（DB+Chroma+Embedding+LLM 配置；compose healthcheck 已用此端点）。

---

## 阶段 2 — P1 运维闭环（上线后尽快，涉及可用性/恢复）

### 2.1 崩溃恢复窗口（v0.41.1 起 = 分钟级，run 级持锁）
- [ ] 已核实恢复机制**事件驱动**：调度器每 60s tick → 到点源 `launch_run` → 见 running 残留即接管。
      v0.41.1 把 per-source 分布式锁从「仅 launch 临界区持有」改为 **run 级租约**（`_RunLease`）：
      launch 拿锁、整轮执行持有、`_execute_run` finally 释放；进程崩溃 → GET_LOCK 连接断开自动释放
      → 重启后**下一个 due tick（≤60s）** launch 拿锁成功即知无活持有者 → 残留 running 行
      **无条件接管**（普通行 finish_run error / 持续父行 fail_continuous_run 级联账本轮）。手动
      「立即抓取」同理立即接管，不再被 409 拦到 age 超窗。活实例持锁则抢锁失败 → 409（比 age 启发强）。
- [ ] `CRAWL_STALE_RUN_HOURS`（默认 24）语义已收窄：仅作每日 `mark_stale_runs` **兜底**窗口
      （覆盖「崩溃后无人再 launch」的 manual-only 源），不再决定主动恢复速度 → **无需为恢复调低**。
- [ ] MySQL 边界（文档已知，无 keepalive）：持锁连接空闲超服务端 `wait_timeout`（默认 8h）会被
      MySQL 关闭 → 锁中途释放；当前抓取上限（≤1000 页/轮）远小于 8h，单次不会踩到。仅当未来出现
      超长单轮才需给锁连接加 keepalive。
- [ ] 重启后抽查：跑一轮「持续任务」后 kill 容器 → restart → 确认**下一个 due tick 即恢复**
      父行未卡死（旧版要等 24h）。

### 2.2 备份与恢复演练
- [ ] 确认 `BACKUP_ENABLED=true` + `backup_dir`（默认 ./backup）+ `backup_hour`（默认 3 点）+ `backup_keep_days`。
      也可手动 `python scripts/backup.py`。
- [ ] **做一次真恢复演练**并留记录：备份产物还原到空环境（meta 库 + 业务库 + data/ 珍贵目录），
      确认数据一致、能启动。文档：docs/backup-recovery.md。

### 2.3 磁盘与容量
- [ ] `CRAWL_DISK_DIR` 默认空 = 检测 project_root 所在分区。若 data/ 挂独立卷，显式指向该卷路径，
      否则磁盘预警测的是错误分区。
- [ ] `CRAWL_DISK_WARN_PCT=85` / `CRAWL_QUOTA_WARN_PCT=80` 按需调；资源大盘页会实时显示两条进度。

### 2.4 多租户调度懒启动（平台模式才关注）
- [ ] 单租户（default）：无影响，boot 即拉起调度。
- [ ] 多租户自服务：新租户**首次被访问**才 `ensure_active` 拉起该租户调度器 → 新注册租户的定时源
      在首次登录前不触发。若有「后台静默建租户 + 灌源」的自动化，需在注册侧主动 ensure_active。

---

## 阶段 3 — P2 可选

- [ ] Ingress / TLS：compose 直暴露 8000；生产建议前置 nginx + HTTPS，注意 `FORWARDED_ALLOW_IPS` 等头配置。
- [ ] 大盘的磁盘占用、content_crypt 体积纳入容量监控口径。

---

## 附：常用验证命令

```bash
# 探活
curl -s localhost:8000/healthz                 # {"status":"ok"}
curl -s -o /dev/null -w '%{http_code}\n' localhost:8000/api/v1/health   # 200
# 指标
curl -s localhost:8000/metrics | head          # prometheus 文本格式
# 定向回归（改动后）
.venv/bin/python -m pytest tests/test_crawl_usage.py tests/test_crawl_usage_patrol.py \
  tests/test_crawl_continuous.py --no-cov -q
# 前端构建（frontend-crawl/）
npm run build
```
