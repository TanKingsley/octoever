# OctoEver 监控侧车（Prometheus + Alertmanager + cAdvisor）—— 上生产「进程死了谁先知道」

仓库本身只**暴露** `/metrics`（main.py 恒挂 prometheus_fastapi_instrumentator，容器内网无需
鉴权；爬虫业务指标在 `crawl/metrics.py`，`CRAWL_METRICS_ENABLED=false` 才关闭）。本目录补上
**采集端 + 投递 + 编排级告警**，对应 docs/crawl-production-cutover-checklist.md §1.4。

## 三个文件各管什么

| 文件 | 作用 |
|---|---|
| `prometheus.yml` | 抓取 `octoever:8000/metrics`（进程存活 + HTTP 吞吐 + 爬虫指标）+ 可选 cAdvisor |
| `alerts.yml` | 三条编排级规则：**进程 down**（up==0）、**容器重启**（restart 计数增加）、**OOM kill** |
| `alertmanager.yml` | 把告警投到 企微/飞书 webhook / email（生产替换 `<占位>`） |
| `docker-compose.monitoring.yml` | 与根 compose 叠加，一键拉起 prometheus/alertmanager/cadvisor |

## 快速开始（单机 docker compose）

```bash
# 1) 在仓库根目录
docker compose -f docker-compose.yml -f deploy/monitoring/docker-compose.monitoring.yml \
  up -d prometheus alertmanager cadvisor

# 2) 等 30s 验证采集到数
curl -s localhost:9090/api/v1/targets | grep -o '"health":"[a-z]*"' | sort | uniq -c
curl -s 'localhost:9090/api/v1/query?query=up%7Bjob%3D%22octoever%22%7D'

# 3) 大盘
open http://localhost:9090/graph   # 查 up / crawl_runs_total / crawl_running_sources
```

cAdvisor 镜像 gcr.io 拉不动 → 换镜像源（如 `docker.m.daocloud.io/gcr.io/cadvisor/cadvisor`）。

## 两条进程死亡检测信号的取舍（为什么需要 cAdvisor）

- **`up{job="octoever"}==0`（Prometheus 自带）**：只证明「抓取那一刻挂了」。`restart:
  unless-stopped` 秒级拉起时，两次抓取之间可能根本采不到 0 → **漏报短促崩溃**。
- **`container_restart_count`（cAdvisor，宿主侧单调计数）**：只要容器重启过一次，计数就 +1，
  秒级 bounce 也逃不掉 → 本目录默认用 `increase(container_restart_count{name="octoever"}[10m])>0`。
- 曾考虑 `process_start_time_seconds`：**本环境不可用** —— prometheus_client 该版本未自动注册
  process collector，`/metrics` 里没有 `process_*` series，故不走这条。

## 验证告警真的能响（上线前必做）

```bash
# 先确认 Alertmanager 配置合法（改完必查）
docker compose -f docker-compose.yml -f deploy/monitoring/docker-compose.monitoring.yml \
  exec alertmanager amtool check-config /etc/alertmanager/alertmanager.yml
docker compose -f docker-compose.yml -f deploy/monitoring/docker-compose.monitoring.yml \
  exec prometheus promtool check config /etc/prometheus/prometheus.yml
docker compose ... exec prometheus promtool check rules /etc/prometheus/alerts.yml

# 触发一次 OctoEverProcessRestarted：容器内杀主进程（restart: unless-stopped 会拉起）
docker exec octoever sh -c 'pkill -f "octoever.main" || true'
# 或直接 kill -9 容器主进程让 Docker 重启：
docker kill octoever
# 等 ~1 分钟，Alerts 页 / 群消息应见 OctoEverProcessRestarted（warning）+ 若没拉起则 OctoEverProcessDown（critical）
```

## 常见坑

- **cAdvisor 是 privileged + 挂 docker.sock** —— 等价宿主 root 权限，非受信环境不要上；
  只要 up 告警可只跑 prometheus+alertmanager，删 cadvisor job 与两条容器规则。
- **规则依赖真实 series 名**：`container_restart_count`/`container_oom_events_total` 是 cAdvisor
  标准名（`name="octoever"` 是 compose `container_name`）；`up` 是 Prometheus 内置 —— 不要凭猜改写。
- **业务指标开关**：爬虫业务 series（crawl_*）受 `CRAWL_METRICS_ENABLED` 门控（默认开）；
  关闭时大盘 crawl_* 为空但 up/down 告警仍有效（它们只依赖抓取成功）。
- **重启告警的提醒收敛**：Restarted 表达式在重启后 10 分钟内持续为 true，靠 Alertmanager
  `repeat_interval: 4h` 收敛成「每 4h 提醒一次直到静默」，不必担心刷屏。
- **只读挂载**：prometheus/alertmanager 配置用 `:ro`，改配置 `docker compose restart prometheus`
  即生效（无需重建）。
