# 零停机发布编排

OctoEver 的抓取/问答服务是单体进程（`octoever.main`），滚动发布的要点是：**新旧实例短暂共存时，任何外部触发（调度器 / 用户点「立即抓取」）都不能让同一采集源被两个实例同时跑**，且关旧实例时**在跑任务不悬挂、不丢结果**。

本文档 = 已落地的安全网清单 + 发布编排步骤 + 演练脚本（含实测结论）。

## 一、已落地的安全网

| 安全网 | 落点 | 说明 |
| --- | --- | --- |
| 跨进程单飞守卫 | `crawl/runner.py launch_run` | ① MySQL `GET_LOCK("crawl:run:{tenant}:{sid}", timeout=5)` 拿不到锁 → 409「该采集源正在抓取中，请稍候」；② `find_active_run` 查 `crawl_runs` 现有 running 行：<24h 视为新鲜 → 409，≥24h 视为崩溃残留 → 标记失效放行重跑 |
| 调度器单飞 | `crawl/scheduler.py` tick | 每租户 tick 也走 `GET_LOCK("crawl:scheduler:{tenant}", timeout=0)`，避免多实例同时扫表触发重试 |
| 优雅关闭排干 | `main.py` shutdown → `drain_inflight_runs(30)` | SIGINT/SIGTERM → 置 stop events → 停调度器（`tenant_registry.shutdown()`）→ 等 `_INFLIGHT` 在跑任务最多 30s → 未排干的任务 `cancel()`，`_execute_run` 的 `except asyncio.CancelledError` 尽力按 `cancelled` 回写（stale 清扫兜底） |
| 存活探针 | `/healthz`（不查 DB） | liveness 用：进程活着即 200 `{"status":"ok"}`，不依赖 DB/Chroma/Embedding 就绪 |
| 就绪探针 | `/api/v1/health`（深度） | readiness 用：DB / Chroma / Embedding 全链路健康才 200 |

## 二、发布编排步骤（docker compose）

当前 `docker-compose.yml` 是**单容器**（固定 `container_name: octoever`，代码 `./src:/app/src:ro` 挂载，healthcheck 探 `/api/v1/health`，`restart: unless-stopped`）。单实例滚动 = 起新容器前先缩容，会闪断；要真零停机需双实例。

**方案 A（推荐）：compose scale 双实例 + 前置健康门。**
> 前置改造（一次性）：当前 `docker-compose.yml` 写死了 `container_name: octoever`，`--scale` 会直接报错。先从 compose **移除 `container_name` 那一行**，之后 `--scale` 可用（容器名由 compose 自动编号）。

1. `docker compose up -d --scale octoever=2` 先拉第二实例并接流量（代码 `./src:/app/src:ro` 已挂载，新容器起的就是新代码）。
2. 等第二实例 `/healthz` 200 且 `/api/v1/health` 200（就绪）。
3. 旧实例 `docker compose stop`（只停一个时指定容器）→ 收到 SIGTERM → `drain_inflight_runs(30)` 排干在跑任务后退出，**不会**把任务留在 `running` 悬挂态；未排干的由 `cancelled` 回写 + stale 清扫兜底。
4. 确认新实例健康 → 缩容 `docker compose up -d --scale octoever=1` 删旧容器。
5. 校验：`curl /healthz` 正常、无 `running` 悬挂任务（`GET /api/v1/crawl/tasks` 全非 running）、无采集失败告警。

> 编排器（systemd / k8s / 流水线）侧：**liveness 探 `/healthz`，readiness 探 `/api/v1/health`**。扩容即滚，缩容前先等新旧共存窗口，流量由编排层切。

## 三、演练脚本 `scripts/rollout_rehearse.py`

滚动发布场景安全网的真机复现（不 mock、不开真实容器，双 worker 进程 + 本地慢速源）：

```bash
.venv/bin/python scripts/rollout_rehearse.py   # 需本地 MySQL 可连、.env 就绪
```

- 建一个 `schedule=manual`、`status=approved`、`enabled=True` 的临时源（直写 `Tenant.config["crawl_sources"]` 绕过 approve 的 auto_check 网络探测），种子指向本地 2s 慢速 HTTP 源（127.0.0.1:8899），worker 以 `CRAWL_ALLOW_INTERNAL_TARGETS=true` 启动（仅演练放开内网）。
- **P1 跨进程单飞**：A(8111) 与 B(8112) 同时 `POST /sources/{id}/run` → 断言恰好 **1×200（started）+ 1×409（正在抓取中）**。
- **P2 优雅排干**：在 A 上再触发一个在跑任务 → 400ms 后 SIGINT A → 断言任务收尾为 `success`（不悬挂 `running`）、B 的 `/healthz` 仍 200。
- 收尾自动清理：删临时源、停两个 worker、停本地源服务器。

### 实测结论（2026-08-30）

```text
P1 并发触发：A→200(run_id=34) B→409(该采集源正在抓取中)   ✅ 恰好一胜一 409
P2 SIGINT A：run#35 收尾为 success，B /healthz 200，A rc=0  ✅ 排干 + 另一实例存活
```

演练后 `crawl_runs` 留 2 行演练历史（源已删，历史保留属预期）。

### 演练脚本三个坑（已踩平）

1. `bytes` 字面量不能含中文 → 响应体用 `.encode("utf-8")`。
2. `Tenant.config` 是 SQLAlchemy **JSON 列**：赋值须 dict（`json.dumps` 会二次编码），且**必须 `copy.deepcopy` 再改内层**——浅拷贝复用内层 list 会让 SQLAlchemy 静默不落库（source_store `_get_config` 同款深拷贝语义）。判据：直写后同 session `expire_all()` 再查仍是旧值。
3. 演练源必须是 `schedule=manual`，否则 `_due()` 为 True 的 daily/cron 源会被调度器抢跑，污染断言。
