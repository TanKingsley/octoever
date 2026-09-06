# 持续任务崩溃恢复改分钟级 —— run 级持锁（v0.41.1）

生产就绪评估发现的 P1-4：进程崩溃时挂在 running 的持续父行，要等它年龄超过
`crawl_stale_run_hours`（默认 **24h**）才被调度器接管恢复。恢复机制本身**存在**且事件驱动
（launch_run 里 `find_active_run` 撞 running 行 → age ≥ stale_hours 即接管，无需等每日清扫），
瓶颈纯粹是 age 阈值 —— 高频持续源（几分钟/每小时 cron）崩一次暗 24h 是真实可用性缺口；崩溃后
手动「立即抓取」也被 409 拦到 age 超窗。

本版修复：把 per-source 分布式锁从「仅 launch 临界区持有」改为 **run 级租约**（整轮执行持有，
进程崩溃 → GET_LOCK 随连接自动释放）。launch 时**成功拿到锁 ⟹ 无活持有者 ⟹ running 行必为崩溃
残留** → 无视 age 直接接管；活实例持锁则抢锁失败 → 409（比 age 启发更强）。无新列/无迁移。

## 语义（文档化）

- **崩溃恢复改下一个 due tick**（≤60s）：进程崩 → GET_LOCK 连接断开释放 → 重启后首个 launch 拿锁
  成功 → 见 running 残留 → 秒级接管。手动「立即抓取」同理立即接管（不再 409 到 age 超窗）。
- **轮间**：持续父行 resting（无锁）；下一 due 轮 launch 现拿锁现开轮。
- **活的多实例**：兄弟实例持锁 → 新 launch acquire 失败 → RuntimeError（路由转 409）——同源单飞
  反而比 age 启发更强。
- **无 launch 触发的残留**（manual-only 源崩溃且无人再启）：仍靠每日 `mark_stale_runs`（age 兜底）
  —— `CRAWL_STALE_RUN_HOURS` 语义收窄为该兜底窗口，**无需再为恢复调低**。

## 改动

### 1. `src/octoever/crawl/runner.py`

- 新 `_RunLease` 小助手：手动驱动 `distributed_lock` 的 async CM（launch 获取、后台任务跨协程收尾
  释放），`release()` 幂等（launch 早退异常路径与任务 finally 各调一次，仅首个生效）。MySQL =
  GET_LOCK 随独立 NullPool 连接存活（进程死 → 连接关 → 锁自动释放）；SQLite/非 MySQL = 进程内
  threading.Lock（进程内 `_run_state` 仍是第一守卫）。
- `launch_run`：把原「async with 临界区 + age 计算」换成 `_RunLease(f"crawl:run:{tenant}:{sid}")`
  acquire → 失败即 RuntimeError（活实例在跑）；`_run_state_lock` 内保留同进程守卫（第一顺位），
  然后 `find_active_run` 命中即**无条件接管**（删 `stale_hours` 与 age 分支）：continuous 父行
  `fail_continuous_run(...)`、普通行 `finish_run(status="error", ...)`，均标「运行被接管：前持有
  进程已退出（崩溃残留）」。`create_task` 移进同一 try —— create_task 异常也走 except 释放租约；
  except 早退路径 `lease.release()` + raise（任务未生成时只有 launch 能释放）。
- `_execute_run`：签名加 `lease: _RunLease | None = None`；大 finally **末尾**（`_run_state[sid]`
  终局更新之后）`lease.release()`。顺序保证：先终局回写行、后释放锁 → 不存在「锁空 + 行仍 running」
  窗口；CancelledError / 普通异常都走同一 finally → 都释放。
- 删 `from datetime import datetime`（age 计算移除后无消费）。

### 2. `tests/test_crawl_runs.py` 新 `TestRunLeaseTakeover`（4 测试）

1. 崩溃残留即时接管（manual）：`start_run` 造近期 running 行不 finish → `launch_run` 同源成功
   （不再 409）→ 旧行 status=error 含「接管」、新行 running 后 success。
2. 崩溃残留即时接管（continuous）：`start_continuous_round` 造崩溃父行+账本轮 → `launch_run`
   (continuous=True) 复用父行 → 旧账本轮级联 error 含「接管」、开新轮 success → 父行 resting。
3. 活持有者仍被拦（多实例模拟）：先 `async with distributed_lock("crawl:run:default:{sid}")` 真持有
   （SQLite → threading.Lock 非阻塞即时失败，无 5s 等待）→ `launch_run` 同源 RuntimeError；
   释放后同源立即可启动。
4. 正常收尾释放锁：launch → finish → 再 launch 成功（防 release 泄漏卡死源）。

### 3. `tests/test_crawl_access.py` 计数断言 15→16

`_CONFIG_KEYS` 白名单随 v0.41.0 content_crypt 加了 `content_crypt` 键（本应入白名单），但本文件的
`test_versioning_config_keys_still_15` 未同步 → 撞出。改名为 `_still_16` 断言 16（v0.41.0 遗留欠账，
合入本版）。

## 边界 / 权衡（明确记录）

- **MySQL `wait_timeout`**（服务端默认 8h）：空闲持锁连接若单次运行超 8h 会被 MySQL 关闭 → 锁中途
  释放 → 多实例下理论可双跑。当前抓取上限（fetch_limit/max_pages ≤1000）单次远小于 8h → 只文档注明，
  不加连接 keepalive。
- **调度 tick 偶发 ≤5s 停顿**：跨实例「同源手动在跑」撞上「该源到点调度」时，scheduler 的 launch
  acquire 等 5s 失败才 skip（此前 find_active_run 快拒）。罕见、async 睡眠非阻塞，接受并注释。
- SQLite/dev：threading.Lock 跨 await 持有于事件循环线程；进程内 `_run_state` 仍是第一守卫，语义不变。

## 验证

定向 `.venv/bin/python -m pytest tests/test_crawl_runs.py tests/test_crawl_locks.py
tests/test_crawl_continuous.py tests/test_crawl_quota.py tests/test_crawl_scheduler.py
tests/test_crawl_access.py tests/test_crawl_auto_pause.py --no-cov` → 112 + 72 passed 全绿。
后端无 `--reload`，改动需重启生效。
