"""
后台常驻任务 —— 从 main.py lifespan() 中拆出，每个任务独立函数 + asyncio.Event 控制启停。
"""

import asyncio
import json as _json
import logging
import time as _time
from pathlib import Path

from octoever.config import settings

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════
# ① 嵌入模型预热
# ═══════════════════════════════════════════════════════════

async def run_warmup() -> None:
    """后台预热嵌入模型（不阻塞启动，最多重试 3 次）。"""
    if settings.embedding_provider != "local":
        return
    from octoever.embedding import create_embedding_provider
    for attempt in range(1, 4):
        try:
            p = create_embedding_provider()
            await p.embed_single("warmup")
            logger.info(f"✅ 嵌入模型预热完成 (attempt {attempt})")
            return
        except Exception as e:
            if attempt < 3:
                wait = 2 ** attempt
                logger.warning(f"⚠️  模型预热失败 (attempt {attempt}/3): {e}，{wait}s 后重试...")
                await asyncio.sleep(wait)
            else:
                logger.warning(f"⚠️  模型预热最终失败 (attempt {attempt}/3): {e}")


# ═══════════════════════════════════════════════════════════
# ② 邮件定时调度
# ═══════════════════════════════════════════════════════════

async def run_email_scheduler(stop: asyncio.Event) -> None:
    """邮件定时推送（每 60s 检查一次）。"""
    logger.info("📧 邮件调度器已启动 (每60s检查一次)")
    while not stop.is_set():
        await asyncio.sleep(60)  # 每分钟检查一次
        if stop.is_set():
            break
        try:
            from octoever.tenant import get_tenant_registry
            from octoever.utils.email_scheduler import get_email_scheduler
            for tenant_id in get_tenant_registry().iter_active() or ["default"]:
                try:
                    sched = get_email_scheduler(tenant_id)
                    cfg = sched.get_config()
                    if not cfg.get("enabled"):
                        continue
                    if not cfg.get("to") or "@" not in str(cfg.get("to", "")):
                        logger.warning(f"📧 邮件调度 [{tenant_id}]: 收件人未配置或格式无效 (to={cfg.get('to', '')})")
                        continue
                    now = _time.localtime()
                    if not (now.tm_hour == cfg.get("hour", 9) and now.tm_min == cfg.get("minute", 0)):
                        continue
                    period = cfg.get("period", "daily")
                    should_send = False
                    if period == "daily":
                        should_send = True
                    elif period == "weekly":
                        should_send = now.tm_wday in cfg.get("weekdays", [0, 1, 2, 3, 4])
                    elif period == "monthly":
                        should_send = now.tm_mday == cfg.get("monthday", 1)
                    if not should_send:
                        continue
                    logger.info(f"📧 邮件触发 [{tenant_id}]: {now.tm_hour:02d}:{now.tm_min:02d} 周期={period}")
                    last_key = f"{now.tm_yday}_{now.tm_hour}"
                    last_path = settings.project_root / "data" / tenant_id / ".last_email"
                    try:
                        last = _json.loads(last_path.read_text()) if last_path.exists() else {}
                    except Exception:
                        last = {}
                    if last.get("key") == last_key:
                        continue
                    last["key"] = last_key
                    last_path.parent.mkdir(parents=True, exist_ok=True)
                    last_path.write_text(_json.dumps(last))
                    logger.info(f"📧 定时推送触发 [{tenant_id}]: {cfg.get('subject')}")
                    # 🔴 必须 await：日报取数走 `utils/curated_exec.py::run_card`（带用户身份，
                    #    行级/列级/脱敏/成本闸都过），它是 async；而"解不出执行身份"也是
                    #    从这里返回的一句原因 —— 丢掉就不只是丢日志，是丢**为什么没发**。
                    result = await sched.send_daily_report()
                    if result and result != "邮件发送成功":
                        logger.warning(f"📧 日报未发送 [{tenant_id}]: {result}")
                except Exception as e:
                    logger.warning(f"邮件调度异常 [{tenant_id}]: {e}")
        except Exception as e:
            logger.warning(f"邮件调度循环异常: {e}")


# ═══════════════════════════════════════════════════════════
# ③ 文件定期清理
# ═══════════════════════════════════════════════════════════

async def run_file_cleanup(stop: asyncio.Event) -> None:
    """后台文件清理（每天一次，删除 7 天前的文件）。"""
    await asyncio.sleep(30)  # 启动后等 30 秒
    while not stop.is_set():
        try:
            from octoever.tenant import get_tenant_registry
            cutoff = _time.time() - 7 * 86400
            for tenant_id in get_tenant_registry().iter_active() or ["default"]:
                files_dir = Path(settings.project_root) / "data" / tenant_id / "files"
                if files_dir.exists():
                    removed = 0
                    for fp in files_dir.iterdir():
                        if fp.is_file() and fp.stat().st_mtime < cutoff:
                            fp.unlink()
                            removed += 1
                    if removed > 0:
                        logger.info(f"🗑️  文件清理 [{tenant_id}]: 删除 {removed} 个过期文件（>7天）")
        except Exception as e:
            logger.warning(f"文件清理异常: {e}")
        # 每天一次（用 sleep 分段以响应 stop 信号）
        for _ in range(86400):
            if stop.is_set():
                break
            await asyncio.sleep(1)


# ═══════════════════════════════════════════════════════════
# ④ 成本巡检 + ⑤ 成本刷盘（共享 stop 信号）
# ═══════════════════════════════════════════════════════════

def _get_threshold_val(typ: str, val: float, budget: float) -> float:
    """计算阈值：percent 模式直接返回，fixed 模式转百分比。"""
    if typ == "percent":
        return val
    return (val / budget * 100) if budget > 0 else 0


def _send_cost_alert(m, level: str, cost: float, budget: float,
                     pct: float, alert_store=None, tenant_id: str = "default") -> None:
    """发送成本告警到配置的通知渠道。"""
    from octoever.alerts.senders import deliver_alert
    channels = m.warn_channels if level == "warn" else m.limit_channels
    template = m.warn_template if level == "warn" else m.limit_template
    if not channels:
        return
    level_label = "预警" if level == "warn" else "限额"
    if not template:
        template = (
            f"【模型成本提醒】\n"
            f"模型 {m.name} 已达{level_label}线 {pct:.1f}%\n"
            f"当前花费 ¥{cost:.2f}，预算上限 ¥{budget:.2f}"
        )
    else:
        template = (template
                    .replace("{{name}}", m.name)
                    .replace("{{pct}}", f"{pct:.1f}")
                    .replace("{{cost}}", f"¥{cost:.2f}")
                    .replace("{{limit}}", f"¥{budget:.2f}")
                    .replace("{{budget}}", f"¥{budget:.2f}")
                    .replace("{{action}}", m.limit_action))
    try:
        if alert_store is None:
            from octoever.alerts.store import get_alert_store
            alert_store = get_alert_store(tenant_id)
        # 受众按模型上的 audience 闸门；成本预警**没有发起人**（定时巡检触发），
        # 受众 = 显式订阅 target_type='cost_model' 的人。
        asyncio.create_task(deliver_alert(
            alert_store, channels, template,
            audience=getattr(m, "audience", "user") or "user",
            target_type="cost_model", target_id=m.name or m.id or "",
        ))
        logger.info(f"💰 成本{level_label}: {m.name} {pct:.1f}% (¥{cost:.2f}/¥{budget:.2f}) → {channels}")
    except Exception as e:
        logger.warning(f"成本{level_label}发送失败: {m.name}, {e}")


async def run_cost_patrol(stop: asyncio.Event) -> None:
    """成本巡检：预算监控 + 超限自动暂停 + 告警通知。"""
    _patrol_interval = settings.cost_patrol_interval_seconds
    _log_interval = settings.cost_patrol_log_interval_seconds
    _last_patrol_log_time = 0.0  # 原 nonlocal，现改为本地变量（协程内跨循环保持）

    await asyncio.sleep(60)
    while not stop.is_set():
        try:
            from octoever.cost.store import get_cost_store
            from octoever.tenant import get_tenant_registry
            tenants = get_tenant_registry().iter_active() or ["default"]

            for tenant_id in tenants:
                store = get_cost_store(tenant_id)
                store.get_stats()  # 刷新提取侧统计（近30天）

                # 按周期计算每个模型的预算使用率
                now = _time.time()
                today_start = _time.strftime("%Y-%m-%d")
                month_start = _time.strftime("%Y-%m-01")
                # 本周一 00:00
                wd = _time.localtime().tm_wday
                week_start_dt = _time.localtime(_time.time() - wd * 86400)
                week_start = _time.strftime("%Y-%m-%d", week_start_dt)
                all_records = store.get_all_records()
                runtime_updates: dict[str, tuple[float, float]] = {}

                for m in store.list_models():
                    # 自动恢复：新周期开始，之前因预算被暂停的模型重新启用
                    if m.blocked_reason == "budget_exceeded" and not m.enabled:
                        store.update_model(m.identifier, {"enabled": True, "blocked_reason": "", "blocked_at": ""})
                        logger.info(f"[成本巡检] {m.identifier}: 新周期自动恢复启用")
                        m.enabled = True

                    if not m.enabled:
                        continue
                    budget = m.budget_limit or 0
                    if budget <= 0:
                        continue

                    if m.budget_period == "daily":
                        period_cost = sum(r.cost for r in all_records if (r.model_id or "") == m.identifier and (r.created_at or "").startswith(today_start))
                    elif m.budget_period == "weekly":
                        period_cost = sum(r.cost for r in all_records if (r.model_id or "") == m.identifier and (r.created_at or "") >= week_start)
                    else:
                        period_cost = sum(r.cost for r in all_records if (r.model_id or "") == m.identifier and (r.created_at or "") >= month_start)

                    pct = round(period_cost / budget * 100, 1) if budget > 0 else 0
                    m.budget_usage_pct = pct
                    m.month_cost = period_cost
                    runtime_updates[m.identifier] = (period_cost, pct)

                    # 每小时打印一次巡检日志，避免刷屏
                    if _log_interval <= 0 or now - _last_patrol_log_time >= _log_interval:
                        logger.info(f"[成本巡检] {m.identifier}: {pct:.1f}% (¥{period_cost:.2f}/¥{budget:.2f}) period={m.budget_period} warn={m.warn_enabled} ch={m.warn_channels}")

                    # 限额管控：block/throttle/fallback 的执行不依赖通知渠道
                    if m.limit_enabled and pct >= _get_threshold_val(m.limit_type, m.limit_value, budget):
                        if m.limit_action == "block":
                            store.update_model(m.identifier, {"enabled": False, "blocked_reason": "budget_exceeded", "blocked_at": _time.strftime("%Y-%m-%d %H:%M:%S")})
                            logger.info(f"[成本巡检] {m.identifier}: 预算超限，自动暂停模型")
                        if m.limit_channels:
                            _send_cost_alert(m, "limit", period_cost, budget, pct, tenant_id=tenant_id)
                    elif m.warn_enabled and m.warn_channels and pct >= _get_threshold_val(m.warn_type, m.warn_value, budget):
                        _send_cost_alert(m, "warn", period_cost, budget, pct, tenant_id=tenant_id)
                # 持久化巡检计算出的运行期统计（周期成本/使用率），单模型失败不阻断
                for ident, (mc, pct) in runtime_updates.items():
                    try:
                        store.update_runtime_stats(ident, month_cost=mc, budget_usage_pct=pct)
                    except Exception as e:  # noqa: BLE001  单模型统计落盘失败不阻断
                        logger.warning(f"[成本巡检] 模型 {ident} 统计落盘失败: {e}")
                # 本轮巡检结束后更新日志时间戳
                if _log_interval <= 0 or now - _last_patrol_log_time >= _log_interval:
                    _last_patrol_log_time = now
        except Exception as e:
            logger.warning(f"成本巡检异常: {e}")
        # 用 sleep 分段以响应 stop 信号（每 5 秒检查一次，最长等 patrol_interval）
        elapsed = 0
        while elapsed < _patrol_interval and not stop.is_set():
            chunk = min(5, _patrol_interval - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk


async def run_cost_flush(stop: asyncio.Event) -> None:
    """成本记录批量刷盘（每 cost_flush_interval_seconds 秒，默认 5s）。

    收窄刷盘窗口：加记录立刻可见（30s 窗口内掉电最多丢 30s 数据，
    5s 只丢 5s）。与 run_cost_patrol 共享 stop 信号；sleep 分段以响应停止。
    """
    interval = settings.cost_flush_interval_seconds
    if interval <= 0:
        return
    while not stop.is_set():
        try:
            from octoever.cost.store import get_cost_store, _get_nl2sql_store
            from octoever.tenant import get_tenant_registry
            for tenant_id in get_tenant_registry().iter_active() or ["default"]:
                get_cost_store(tenant_id).flush_records()
                _get_nl2sql_store(tenant_id).flush()  # NL2SQL store 按租户落盘
        except Exception:
            pass
        # 分段 sleep：每 1 秒检查 stop，最长等满整个 interval
        elapsed = 0
        while elapsed < interval and not stop.is_set():
            chunk = min(1, interval - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk


# ═══════════════════════════════════════════════════════════
# ⑨ text_chars 回填（老文档 NULL → 重解析原文件补字符数）
# ═══════════════════════════════════════════════════════════

_BACKFILL_ATTEMPTS = 3
_BACKFILL_RETRY_DELAYS = (1, 2)  # 第 N 次失败后等待秒数（瞬时 DB/OCR/解析错误带退避重试）


async def _backfill_one_with_retries(store, doc_id: str) -> tuple[bool, str]:
    """单文档 text_chars 回填，最多 _BACKFILL_ATTEMPTS 次退避重试。

    返回 (是否成功, 错误摘要)。瞬时故障（DB 锁、OCR 超时、解析抖动）自愈；
    重试仍失败由调用方写入死信台账。原始文件缺失属永久失败，由调用方先判。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import DocEntry

    last_err = ""
    for attempt in range(1, _BACKFILL_ATTEMPTS + 1):
        try:
            text = store.get_content(doc_id)
            session = get_meta_session()
            try:
                row = session.query(DocEntry).filter(DocEntry.id == doc_id).first()
                if row and row.text_chars is None:
                    row.text_chars = len(text)
                    session.commit()
            finally:
                session.close()
            return True, ""
        except Exception as e:
            last_err = str(e)[:200]
            if attempt < _BACKFILL_ATTEMPTS:
                await asyncio.sleep(_BACKFILL_RETRY_DELAYS[attempt - 1])
    return False, last_err


def _backfill_failed_path(tenant_id: str) -> Path:
    return Path(settings.project_root) / "data" / tenant_id / "backfill_failed.json"


def _load_backfill_failed(tenant_id: str) -> dict[str, dict]:
    """读死信台账 {doc_id: {error, attempts, last_at}}；不存在/损坏 → 空（不阻断回填）。"""
    path = _backfill_failed_path(tenant_id)
    if not path.exists():
        return {}
    try:
        data = _json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning(f"回填死信台账读取失败（{path.name}）: {e}")
        return {}


def _save_backfill_failed(tenant_id: str, ledger: dict[str, dict]) -> None:
    from .utils.atomic_write import atomic_write_json

    try:
        atomic_write_json(_backfill_failed_path(tenant_id), ledger)
    except Exception as e:
        logger.warning(f"回填死信台账写入失败（{tenant_id}）: {e}")


def _dead_letter_entry(doc_id: str, error: str, prev: dict) -> dict:
    return {
        "error": error,
        "attempts": int(prev.get("attempts", 0)) + 1,
        "last_at": _time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _raw_file_missing(store, doc_id: str) -> bool:
    """原始文件缺失 → 永久失败：保持 NULL（前端显示「—」），不误回填 0，也不进死信。"""
    return not list(store._files_dir.glob(f"{doc_id}.*"))


async def run_text_chars_backfill() -> None:
    """后台回填 docs.text_chars（0.13 新列，存量 NULL 行）。

    幂等（只处理 text_chars IS NULL）。每文档带退避重试（OCR/解析瞬时故障自愈）；
    重试仍失败写入死信台账 `data/{tenant}/backfill_failed.json`，下次启动先重试死信
    （跨重启不丢），成功后从台账移除。原始文件缺失的行保持 NULL 且不进死信。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import DocEntry
    from octoever.tenant import get_tenant_registry
    from octoever.utils.doc_store import get_doc_store

    tenants = list(get_tenant_registry().iter_active()) or ["default"]
    for tenant_id in tenants:
        store = get_doc_store(tenant_id=tenant_id)
        ledger = _load_backfill_failed(tenant_id)
        ledger_changed = False  # 台账有增删才落盘（避免全成功时也写空文件 / 移除不持久化）
        total_ok = 0
        seen: set[str] = set()

        # ① 先重试死信台账（跨重启续跑；原始文件已缺失 → 永久失败，从台账移除）
        if ledger:
            logger.info(f"📄 回填: 死信台账 {len(ledger)} 条待重试（tenant={tenant_id}）")
        for doc_id in list(ledger):
            if _raw_file_missing(store, doc_id):
                ledger.pop(doc_id, None)
                ledger_changed = True
                continue
            seen.add(doc_id)
            ok, err = await _backfill_one_with_retries(store, doc_id)
            if ok:
                ledger.pop(doc_id, None)
                ledger_changed = True
                total_ok += 1
            else:
                ledger[doc_id] = _dead_letter_entry(doc_id, err, ledger.get(doc_id, {}))
                ledger_changed = True
                logger.warning(f"回填死信重试仍失败（{doc_id}）: {err}")

        # ② 扫描剩余 NULL 行（跳过死信已覆盖的与已 seen 的）
        session = get_meta_session()
        try:
            rows = session.query(DocEntry.id).filter(
                DocEntry.tenant_id == tenant_id,
                DocEntry.text_chars.is_(None),
            ).all()
        finally:
            session.close()
        new_ids = [rid for (rid,) in rows if rid not in seen and rid not in ledger]
        if new_ids:
            logger.info(f"📄 回填 NULL 行（tenant={tenant_id}）: {len(new_ids)} 个文档")
        for doc_id in new_ids:
            if _raw_file_missing(store, doc_id):
                continue
            ok, err = await _backfill_one_with_retries(store, doc_id)
            if ok:
                total_ok += 1
            else:
                ledger[doc_id] = _dead_letter_entry(doc_id, err, {})
                ledger_changed = True
                logger.warning(f"回填 text_chars 失败（{doc_id}）: {err}")

        if ledger or ledger_changed:
            _save_backfill_failed(tenant_id, ledger)
            logger.info(f"📄 text_chars 回填完成（tenant={tenant_id}）: 成功 {total_ok}，死信累计 {len(ledger)}")


# ═══════════════════════════════════════════════════════════
# ⑩ 每日自动备份（P0 生产加固：settings.backup_enabled 门控）
# ═══════════════════════════════════════════════════════════

_backup_running = False


async def run_backup(stop: asyncio.Event) -> None:
    """每日自动备份：到 backup_hour:00 执行一次 scripts/backup.py 全量备份。

    - settings.backup_enabled=False → 不启动（main.py 门控，这里再兜底）；
    - data/.last_backup 记日期防同日重复（重启/抖动不重复备份）；
    - 模块级 _backup_running 防并发（手动脚本 + 定时重叠时跳过）；
    - 子进程异步执行（不阻塞事件循环），输出收进日志。
    """
    global _backup_running
    if not settings.backup_enabled:
        return
    import sys as _sys

    script = Path(__file__).resolve().parent.parent.parent / "scripts" / "backup.py"
    last_path = settings.project_root / "data" / ".last_backup"
    backup_dir = Path(settings.backup_dir)
    if not backup_dir.is_absolute():
        backup_dir = settings.project_root / backup_dir
    logger.info("💾 自动备份已启用（每日 %s:00，目录 %s）", settings.backup_hour, backup_dir)
    await asyncio.sleep(60)  # 启动后等 60 秒
    while not stop.is_set():
        try:
            now = _time.localtime()
            # 到点窗口（backup_hour:00~05）且当日未备份才执行
            due = now.tm_hour == settings.backup_hour and now.tm_min < 5
            day = _time.strftime("%Y-%m-%d", now)
            try:
                last = last_path.read_text().strip()
            except Exception:
                last = ""
            if due and last != day and not _backup_running:
                _backup_running = True
                logger.info("💾 开始每日自动备份 ...")
                try:
                    proc = await asyncio.create_subprocess_exec(
                        _sys.executable, str(script), "--backup-dir", str(backup_dir),
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                    )
                    out, _ = await proc.communicate()
                    if out:
                        logger.info("💾 backup.py 输出:\n%s", out.decode("utf-8", "replace"))
                    if proc.returncode == 0:
                        last_path.parent.mkdir(parents=True, exist_ok=True)
                        last_path.write_text(day)
                        logger.info("💾 每日备份完成（%s）", day)
                    else:
                        logger.error("💾 每日备份失败，退出码 %s（下次到点重试）", proc.returncode)
                except Exception as e:
                    logger.error("💾 自动备份异常: %s", e)
                finally:
                    _backup_running = False
        except Exception as e:
            logger.warning(f"自动备份循环异常: {e}")
        # 每 30 秒检查一次（响应 stop 信号）
        for _ in range(30):
            if stop.is_set():
                break
            await asyncio.sleep(1)


# ═══════════════════════════════════════════════════════════
# ⑪ 配额/磁盘/外部工具用量巡检（P1 #9）：阈值预警 + 按日去重
# 🔴 P1 ⑤ 起，这条巡检**同时**承载外部工具（`mcp_ext`）的用量预警。
#
# 🆕 **渠道分家**（2026-09-27，设计稿 §7.2 的 P3）：
# 配额与外部工具用量是 **per-tenant 的配额**，而巡检是**逐租户**跑的 ⇒ 渠道必须是
# **租户级**的（各租户自己的一条巡检规则行的 `channels`）；磁盘是**整机一块盘**、
# 平台级跑一次 ⇒ 渠道仍是平台级 `crawl_patrol_channels`。
# 改造前一律取平台级串，后果是「A 空间的配额告警进 B 空间管理员配的群」。
# 三种 kind 的静态描述（符号 rule_id / 名字 / 是否租户级）见 `alerts/patrol.py`。
# ═══════════════════════════════════════════════════════════

async def _send_patrol_alert(kind: str, tenant_id: str, message: str) -> bool:
    """发送配额 / 磁盘 / 外部工具用量预警（kind 表在 `alerts/patrol.py`，本函数与目标屏共用）。

    **渠道来源按 kind 分两种**（设计稿 §7.2；2026-09-27 之前一律取平台级串，那正是
    「`huggingbe` 的配额告警发到 `default` 管理员配的那批渠道」的成因）：

    - `quota` / `mcp_quota` —— **租户级**：取本租户那条巡检规则行的 `channels`
      （`AlertStore.ensure_patrol_rule`，没有就现补一条）。行的渠道为空 ⇒ 不发，🔴 **绝不
      回落平台串**（回落就是把刚修掉的串台又接回去）。
    - `disk` —— **平台级**：仍取 `settings.crawl_patrol_channels`（整台机器一块盘，
      `_usage_patrol_once` 本就平台级跑一次；租户级化只会让同一块盘按租户各发一遍）。

    链路复用 `deliver_alert → 盖 rule 元数据 → add_history`，整体 try/except 不冒泡
    （告警失败不影响巡检）。返回 True=本次确实发起告警。**False 有四种理由**
    （kind 未知 / 渠道为空 / 规则行缺失或已停用 / 发送异常），调用方一律**不写去重键** ——
    管理员当天补上渠道或把规则重新启用后，下一轮立刻能恢复，而不是被一枚空转的去重键
    抑制到明天。

    🔴 **audience 硬编码 'tenant'**：配额/磁盘是**系统级**通知，代表平台而非某个用户，
    不能被个人渠道接走（这正是受众闸门的落点，见设计 §3.2）。别在这里暴露成可配项。
    """
    from octoever.alerts.patrol import PATROL_KINDS, platform_patrol_channels
    from octoever.alerts.senders import deliver_alert
    from octoever.alerts.store import get_alert_store

    spec = PATROL_KINDS.get(kind)
    if spec is None:
        # ⛔ 这里**刻意没有回落**：旧写法 `.get(kind, _RULES["disk"])` 会把未知 kind 静默
        # 当成磁盘告警发出去、`rule_id` 也跟着写错（告警照发、历史分类错）。三个 kind 都是
        # 本文件写死的调用点，走到这里就是 bug，宁可这一轮不发。
        logger.error("未知的巡检 kind %r（应为 %s）—— 本次不发", kind, tuple(PATROL_KINDS))
        return False

    store = get_alert_store(tenant_id)
    if spec.tenant_level:
        rule = store.ensure_patrol_rule(kind)
        if rule is None or not rule.enabled:
            # 行缺失（补种也失败）或被**停用** ⇒ 跳过这个租户。停用是管理员的明确决定，
            # 巡检不覆盖它（2026-09-27 用户拍板：「可停用」优先于「补种」）。
            # 用 debug 而非 warning：巡检每 300 秒一轮，停用是**长期**状态，逐轮 warning
            # 会把日志冲掉；而「这条规则现在是关着的」在规则列表里看得见（可见性的落点）。
            logger.debug("巡检规则缺失/已停用，跳过：tenant=%s kind=%s", tenant_id, kind)
            return False
        channels = list(rule.channels or [])
        # 名字允许用户改（可见·可改）⇒ 历史与目标屏都用**行上的名字**，符号 rule_id 不变。
        # 两处必须同源：历史屏是按 `rule_name` 分组的，一边一个新一边一个旧就断成两组。
        rule_id, rule_name = spec.rule_id, (rule.name or spec.name)
    else:
        channels = platform_patrol_channels()
        rule_id, rule_name = spec.rule_id, spec.name

    if not channels:
        return False
    try:
        entries = await deliver_alert(
            # 前缀来自 kind 表：三条采集侧巡检是「爬虫」，数据源心跳不是（P1-3）
            store, channels, f"【{spec.prefix}{rule_name}】\n{message}",
            audience="tenant",   # 系统级：订阅一律不生效
        )
        for entry in entries:
            entry.rule_id = rule_id
            entry.rule_name = rule_name
            entry.task_id = tenant_id
            entry.task_name = f"平台巡检-{kind}"
            store.add_history(entry)
        if entries:
            logger.info("🚨 %s: %s → %s", rule_name, message, channels)
        return True
    except Exception as e:
        logger.warning("%s发送失败: %s: %s", rule_name, type(e).__name__, e)
        return False  # 发送失败=本次未完成，不写去重键，下一轮重试（防告警被静默吞掉）


async def _usage_patrol_once() -> None:
    """单轮巡检：抓取配额（逐租户）+ 外部工具用量（逐租户）+ 磁盘（平台级一次）。

    供 run_usage_patrol 循环调用，测试直调。三段同形：
    `配额>0 才查 → is_marked 去重 → _send_patrol_alert → 成功才 mark`。
    """
    import shutil

    from octoever.crawl.quota import daily_pages, used_today
    from octoever.tenant import get_tenant_registry
    from octoever.utils.settings_store import is_marked, ledger_key, mark

    today = _time.strftime("%Y-%m-%d")

    # 配额预警（逐租户；配额 0=无限跳过）
    quota_pct = int(settings.crawl_quota_warn_pct or 80)
    for tenant_id in get_tenant_registry().iter_active() or ["default"]:
        cap = daily_pages()
        if cap <= 0:
            continue
        used = used_today(tenant_id)
        pct = round(used / cap * 100, 1)
        if pct >= quota_pct:
            key = ledger_key("quota", tenant_id, today)
            if is_marked(key):
                continue  # 今日已发，去重
            if await _send_patrol_alert("quota", tenant_id,
                                        f"今日抓取配额已用 {pct:.1f}%（{used}/{cap} 页，预警线 {quota_pct}%）"):
                try:
                    mark(key)
                except Exception as e:
                    logger.warning("配额去重键写失败 %s: %s", key, e)

    # 外部工具用量预警（逐租户；配额 0=无限跳过）
    # 🔴 **文案不许写成"第三方配额预警"**（设计稿 §8.3 / R21）：第三方账户的额度
    # **我们看不见**，这只是**我方调用量**的代理指标 —— 说成对方的额度会让管理员
    # 去第三方后台找一个根本不存在的计数器。
    try:
        from octoever.mcp_ext import config_store as mcp_cfg_store
        from octoever.mcp_ext import usage as mcp_usage

        # 平台级没启用 ⇒ 整段跳过（省掉逐租户查询；绝大多数部署从没配过外部服务）
        if mcp_cfg_store.load_config(decrypt=False)["enabled"]:
            mcp_cap = mcp_usage.daily_calls()
            mcp_pct = int(settings.mcp_ext_quota_warn_pct or 80)
            if mcp_cap > 0:
                for tenant_id in get_tenant_registry().iter_active() or ["default"]:
                    used = mcp_usage.used_today(tenant_id)
                    pct = round(used / mcp_cap * 100, 1)
                    if pct < mcp_pct:
                        continue
                    key = ledger_key("mcp_quota", tenant_id, today)
                    if is_marked(key):
                        continue  # 今日已发，去重
                    if await _send_patrol_alert(
                            "mcp_quota", tenant_id,
                            f"今日外部（第三方）工具调用已用 {pct:.1f}%（{used}/{mcp_cap} 次，"
                            f"预警线 {mcp_pct}%）。"
                            "⚠️ 这是**本平台发起的调用量**，不是第三方账户的剩余额度。"):
                        try:
                            mark(key)
                        except Exception as e:
                            logger.warning("外部工具用量去重键写失败 %s: %s", key, e)
    except Exception as e:
        logger.warning("外部工具用量巡检失败: %s", e)

    # 磁盘预警（平台级一次；路径不存在/不可用 → WARN 跳过不误报）
    disk_pct = int(settings.crawl_disk_warn_pct or 85)
    disk_dir = (settings.crawl_disk_dir or "").strip()
    target = Path(disk_dir) if disk_dir else Path(settings.project_root)
    try:
        du = shutil.disk_usage(target)
        used_pct = round(du.used / du.total * 100, 1)
        if used_pct >= disk_pct:
            key = ledger_key("disk", None, today)
            if not is_marked(key) and await _send_patrol_alert(
                    "disk", "default", f"磁盘已用 {used_pct:.1f}%（{target}，预警线 {disk_pct}%）"):
                try:
                    mark(key)
                except Exception as e:
                    logger.warning("磁盘去重键写失败 %s: %s", key, e)
    except Exception as e:
        logger.warning("磁盘用量检测失败（crawl_disk_dir=%s）: %s",
                       disk_dir or "(默认 project_root)", e)


async def run_usage_patrol(stop: asyncio.Event) -> None:
    """配额/磁盘巡检：仿成本巡检间隔循环，`_usage_patrol_once` 逐轮执行。

    - 多实例用 `distributed_lock("crawl:usage_patrol", timeout=0)` 收敛（非阻塞，拿不到即跳过）；
    - 告警去重存 platform_settings（settings_store）：配额 key 带租户+日期，磁盘 key 平台级+日期。
    """
    from octoever.crawl.locks import distributed_lock

    interval = max(30, int(settings.crawl_usage_patrol_interval_seconds or 300))
    await asyncio.sleep(60)  # 启动延迟（仿成本巡检）
    logger.info("📊 配额/磁盘巡检已启动（每 %ss 检查）", interval)
    while not stop.is_set():
        try:
            async with distributed_lock("crawl:usage_patrol", timeout=0) as acquired:
                if not acquired:
                    continue  # 另一实例正巡检，本轮跳过
                await _usage_patrol_once()
        except Exception as e:
            logger.warning("配额/磁盘巡检异常: %s", e)
        # 分段 sleep 响应 stop 信号
        elapsed = 0
        while elapsed < interval and not stop.is_set():
            chunk = min(5, interval - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk


# ═══════════════════════════════════════════════════════════
# ⑫ API Key 空置巡检（② P1）：默认每天一轮 + 按日去重
# ═══════════════════════════════════════════════════════════

async def _send_api_key_idle_alert(tenant_id: str, message: str) -> bool:
    """发送「API Key 空置预警」（rule_id=api_key_idle）。

    渠道取平台级 `api_key_patrol_channels`（逗号分隔），**空=不告警**（返回 False）。
    返回值语义与 `_send_patrol_alert` 一致：True=本次确实发起告警，调用方据此决定是否写
    去重键；渠道未配置、发送异常（返 False）都不写，下一轮重试 —— 避免告警被静默吞掉，
    或管理员中途补渠道后被误抑制。

    🔴 **audience 硬编码 'tenant'**（同 `_send_patrol_alert`）：空置 key 是**系统级**
    通知，代表平台而非某个用户，不能被个人渠道接走。
    """
    from octoever.alerts.senders import deliver_alert
    from octoever.alerts.store import get_alert_store

    channels = [c.strip() for c in
                (settings.api_key_patrol_channels or "").replace("，", ",").split(",") if c.strip()]
    if not channels:
        return False
    rule_id, rule_name = "api_key_idle", "API Key 空置预警"
    store = get_alert_store(tenant_id)
    try:
        entries = await deliver_alert(
            store, channels, f"【{rule_name}】\n{message}",
            audience="tenant",   # 系统级：订阅一律不生效
        )
        for entry in entries:
            entry.rule_id = rule_id
            entry.rule_name = rule_name
            entry.task_id = tenant_id
            entry.task_name = "平台巡检-api_key_idle"
            store.add_history(entry)
        if entries:
            logger.info("🔑 %s: %s → %s", rule_name, message, channels)
        return True
    except Exception as e:
        logger.warning("%s发送失败: %s: %s", rule_name, type(e).__name__, e)
        return False  # 发送失败=本次未完成，不写去重键（防告警被静默吞掉）


async def _api_key_patrol_once() -> None:
    """单轮巡检：逐租户找空置 API Key 并告警。供 `run_api_key_patrol` 循环调用，测试直调。

    🔴 **只告警、永不自动吊销**（D2 / 设计稿 §7.2）：机器集成可能是**季节性**的
    （季度报送、年终归档），在对方毫不知情时禁用一把 key 会造成生产事故。
    吊销必须由人按下按钮 —— 巡检的职责是「让人知道」，不是「替人决定」。

    🔴 **基准 = `last_used_at or created_at`**：从未使用过的 key，时钟从**创建时间**
    起算。只看 `last_used_at` 会让「昨天刚签发、还没来得及接入」的 key 落进
    `None` 分支，被当成「从未使用」**每轮误报**（而那正是最正常不过的新 key）。
    """
    from datetime import datetime, timedelta

    from octoever.auth.api_key_store import get_api_key_store
    from octoever.tenant import get_tenant_registry
    from octoever.utils.settings_store import is_marked, ledger_key, mark

    idle_days = int(settings.api_key_idle_days or 90)
    cutoff = datetime.now() - timedelta(days=idle_days)
    today = _time.strftime("%Y-%m-%d")
    store = get_api_key_store()

    for tenant_id in get_tenant_registry().iter_active() or ["default"]:
        # 已吊销的不算空置 —— 它们已经失去能力，再报一次是纯噪音。
        rows = store.list(tenant_id, include_revoked=False)
        idle = []
        for k in rows:
            basis = k.get("last_used_at") or k.get("created_at")
            if basis is None:
                continue  # 时间戳都缺（理论上不会）→ 判不了，宁可不报也不误报
            if basis <= cutoff:
                idle.append((k, basis))
        if not idle:
            continue

        key = ledger_key("api_key_idle", tenant_id, today)
        if is_marked(key):
            continue  # 今日已发，去重

        # 🔴 **按租户聚合成一条**，不是每把 key 一条：一个运营久的租户可能攒下十几把
        # 陈年 key，逐把发会把渠道刷爆，而真正 actionable 的动作只有一个 ——
        # 「一起看看这些哪些该吊销」。按日去重键也只需要一把。
        detail = "\n".join(
            f"  · {k.get('name') or '(未命名)'} …{k.get('key_prefix', '')[-4:]}"
            f"（{k.get('username', '')}，最后使用 {basis.strftime('%Y-%m-%d')}）"
            for k, basis in idle
        )
        message = (f"租户 {tenant_id} 有 {len(idle)} 把 API Key 已超过 {idle_days} 天未使用：\n"
                   f"{detail}\n"
                   f"请确认是否仍需要；如已废弃请在「用户中心 → API Key」中吊销。")
        if await _send_api_key_idle_alert(tenant_id, message):
            try:
                mark(key)
            except Exception as e:
                logger.warning("API Key 空置去重键写失败 %s: %s", key, e)


async def run_api_key_patrol(stop: asyncio.Event) -> None:
    """API Key 空置巡检：默认每天一轮，超 `api_key_idle_days` 未用的 key 告警。

    - 开关 `api_key_patrol_enabled`（默认开）；关掉时**直接返回**，连循环都不进。
    - 渠道为空 ⇒ 静默（`_send_api_key_idle_alert` 返 False，不置账本键）——
      所以「默认开」在没人配渠道的部署上等于不打扰，这是 D2 的取舍前提。
    - 多实例用 `distributed_lock("api_key:patrol", timeout=0)` 收敛（非阻塞，拿不到即跳过）。
    """
    from octoever.crawl.locks import distributed_lock

    if not settings.api_key_patrol_enabled:
        logger.info("🔑 API Key 空置巡检未启用（API_KEY_PATROL_ENABLED=false）")
        return

    # 下限 1 小时：这是个「天」级的事，配成秒级只会白烧 CPU。
    interval = max(3600, int(settings.api_key_patrol_interval_seconds or 86400))
    await asyncio.sleep(60)  # 启动延迟（仿成本/配额巡检）
    logger.info("🔑 API Key 空置巡检已启动（每 %ss 检查，阈值 %s 天）",
                interval, settings.api_key_idle_days)
    while not stop.is_set():
        try:
            async with distributed_lock("api_key:patrol", timeout=0) as acquired:
                if not acquired:
                    continue  # 另一实例正巡检，本轮跳过
                await _api_key_patrol_once()
        except Exception as e:
            logger.warning("API Key 空置巡检异常: %s", e)
        elapsed = 0
        while elapsed < interval and not stop.is_set():
            chunk = min(5, interval - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk


async def _agent_retention_once() -> None:
    """单轮：逐租户跑 agent 落库保留（**批 16**）。供 `run_agent_retention` 调用，测试直调。

    🔴 **逐租户遍历写在背景循环里，而不是挂到租户调度器上**（设计稿 §5.3）：
    `crawl/scheduler.py` / `extraction/scheduler.py` 是**逐租户**由 `tenant.ensure_active`
    拉起的 ⇒ 挂上去之后「没开采集的租户永远不会清理 agent 数据」，
    而表现是「保留策略有时生效有时不生效」，**没有任何红灯**。

    ⚠️ 单租户失败**不阻断**其余租户（`cleanup_tenant` 内部整块提交，
    失败时抛给这里吞掉并记一条 warning）—— 一个租户的坏数据不该让全平台的保留策略停摆。
    """
    from octoever.agent.retention import cleanup_tenant
    from octoever.tenant import get_tenant_registry

    retention_days = int(settings.agent_retention_days or 0)
    paused_max_days = int(settings.agent_paused_max_days or 0)
    for tenant_id in get_tenant_registry().iter_active() or ["default"]:
        try:
            cleanup_tenant(tenant_id, retention_days=retention_days,
                           paused_max_days=paused_max_days)
        except Exception as e:  # noqa: BLE001 单租户失败不阻断其余租户
            logger.warning("[agent-retention] 租户清理失败（跳过该租户）：tenant=%s err=%s",
                           tenant_id, e)


async def run_agent_retention(stop: asyncio.Event) -> None:
    """智能调度落库保留（**批 16**）：默认每天一轮，逐租户清超期数据 + 收拢超期在途任务。

    - 总开关 `agent_retention_enabled`（默认开）；关掉时**直接返回**，连循环都不进。
    - 🔴 **两个阈值**：`agent_retention_days`（默认 30）· `agent_paused_max_days`（默认 7）。
      它们在 `agent/retention.py` 里**各自独立地判 `> 0`** ⇒ `0` 是"关"，⛔ 不经这里兜底。
    - 多实例用 `distributed_lock("agent:retention", timeout=0)` 收敛（非阻塞，拿不到即跳过）。

    形态照 `run_api_key_patrol`（进程级 + 自己遍历活跃租户 + 分布式锁），
    ⛔ **不是** `crawl/scheduler.py` 那种逐租户日闸 —— 理由见上。
    """
    from octoever.crawl.locks import distributed_lock

    if not settings.agent_retention_enabled:
        logger.info("🧹 智能调度落库保留未启用（AGENT_RETENTION_ENABLED=false）")
        return

    # 下限 1 小时：这是个"天"级的事，配成秒级只会白烧 CPU。
    interval = max(3600, int(settings.agent_retention_interval_seconds or 86400))
    await asyncio.sleep(60)  # 启动延迟（仿其它巡检）
    logger.info("🧹 智能调度落库保留已启动（每 %ss 一轮，TTL %s 天 / 在途阈值 %s 天）",
                interval, settings.agent_retention_days, settings.agent_paused_max_days)
    while not stop.is_set():
        try:
            async with distributed_lock("agent:retention", timeout=0) as acquired:
                if not acquired:
                    continue  # 另一实例正在清理，本轮跳过
                await _agent_retention_once()
        except Exception as e:  # noqa: BLE001
            logger.warning("智能调度落库保留异常: %s", e)
        elapsed = 0
        while elapsed < interval and not stop.is_set():
            chunk = min(5, interval - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk


# 🔴 「首次真的动手」这条 WARNING 按**进程**记一次（重启会重报一次，刻意的：
# 进程重启后运维**又**该看见一次「它在删审计记录」）。同 `agent/retention.py` §5.5 的护栏。
_audit_purge_warned = False


async def _audit_retention_once() -> int:
    """单轮：删除超过 `audit_retention_days` 的审计记录。供 `run_audit_retention` 调用，测试直调。

    返回删除条数。🔴 `audit_retention_days <= 0` ⇒ 0 条（「关」是合法值，⛔ 不要 `or 30`）。
    """
    global _audit_purge_warned
    from octoever.utils.audit_log import get_audit_log

    days = int(settings.audit_retention_days or 0)
    if days <= 0:
        return 0
    removed = get_audit_log().purge_expired(days)
    if removed:
        if not _audit_purge_warned:
            _audit_purge_warned = True
            logger.warning(
                "🧹 审计保留**首次真的**删除了 %s 条记录（TTL=%s 天）。"
                " 这是默认开启的删数据动作，如需保留请把 AUDIT_RETENTION_DAYS 设为 0。",
                removed, days)
        else:
            logger.info("🧹 审计保留：删除 %s 条超过 %s 天的记录", removed, days)
    return removed


async def run_audit_retention(stop: asyncio.Event) -> None:
    """审计日志时间保留（P0-3）：默认每天一轮。

    - 总开关 `audit_retention_enabled`（默认开）；关掉时**直接返回**，连循环都不进。
    - 形态照 `run_agent_retention`：**进程级** + 分布式锁收敛。⛔ 不挂 `crawl/scheduler.py`
      那种逐租户日闸 —— 审计是跨租户一张表，逐租户扫等于把同一张表扫 N 遍。
    """
    from octoever.crawl.locks import distributed_lock

    if not settings.audit_retention_enabled:
        logger.info("🧹 审计保留未启用（AUDIT_RETENTION_ENABLED=false）")
        return

    # 下限 1 小时：这是个"天"级的事，配成秒级只会白烧 DB。
    interval = max(3600, int(settings.audit_retention_interval_seconds or 86400))
    await asyncio.sleep(60)  # 启动延迟（仿其它巡检）
    logger.info("🧹 审计保留已启动（每 %ss 一轮，TTL %s 天）",
                interval, settings.audit_retention_days)
    while not stop.is_set():
        try:
            async with distributed_lock("audit:retention", timeout=0) as acquired:
                if not acquired:
                    continue  # 另一实例正在清理，本轮跳过
                await _audit_retention_once()
        except Exception as e:  # noqa: BLE001 单轮异常不退出日扫循环
            logger.warning("审计保留异常: %s", e)
        elapsed = 0
        while elapsed < interval and not stop.is_set():
            chunk = min(5, interval - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk


async def run_chroma_orphan_sweep(stop: asyncio.Event) -> None:
    """chroma 孤儿集合日扫（B5-A②）：每天一次，删除已删数据源残留的缓存集合。

    平台级任务（非 per-tenant）——孤儿集合跨租户，判定基于全量租户 datasource 存活集。
    开关：CHROMA_ORPHAN_SWEEP_ENABLED（默认开）。分布式锁防多实例重复删。
    """
    from octoever.crawl.locks import distributed_lock

    await asyncio.sleep(60)  # 启动延迟（仿其它巡检）
    logger.info("🧹 chroma 孤儿集合日扫已启动（每 24h 一次，CHROMA_ORPHAN_SWEEP_ENABLED=%s）",
                settings.chroma_orphan_sweep_enabled)
    while not stop.is_set():
        if settings.chroma_orphan_sweep_enabled:
            try:
                async with distributed_lock("chroma:orphan_sweep", timeout=0) as acquired:
                    if acquired:
                        from octoever.retention import sweep_orphan_chroma_collections
                        dropped, _names = sweep_orphan_chroma_collections()
                        if dropped:
                            logger.info(f"🧹 chroma 孤儿集合日扫: deleted={dropped}")
            except Exception as e:  # noqa: BLE001 单轮清扫异常不退出日扫循环
                logger.warning(f"chroma 孤儿集合日扫异常: {e}")
        # 每 24h 一次（分段 sleep 响应 stop）
        elapsed = 0
        while elapsed < 86400 and not stop.is_set():
            chunk = min(5, 86400 - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk


# ═══════════════════════════════════════════════════════════
# ⑬ 数据源心跳（P1-3）
# ═══════════════════════════════════════════════════════════
#
# 三件事分开：**探测**（`utils/datasource_heartbeat.probe`，纯同步、可单测）·
# **落状态**（`DatasourceStore.set_health`）· **告警**（复用巡检的第 4 种 kind）。
#
# 🔴 探测⛔ 不走查询执行链路（账本原话）—— 心跳的 `SELECT 1` 会把慢查询的 P50 拉下来，
#    而那块板子存在的目的正是看慢查询。详见 `utils/datasource_heartbeat.py`。
# 🔴 告警⛔ 覆盖「恢复了」：只报坏、只在**当天第一次坏**时发（`crawl_patrol:` 账本）。
#    每轮都发的告警第二天就没人看了；而「恢复了」不需要提醒 —— 状态列变绿本身就在说这件事。

async def _datasource_heartbeat_once() -> None:
    """单轮：逐租户、逐数据源探活 + 落状态 + 失败告警。供循环调用，测试直调。"""
    from octoever.tenant import get_tenant_registry
    from octoever.utils.datasource_heartbeat import probe
    from octoever.utils.datasource_store import get_datasource_store
    from octoever.utils.settings_store import is_marked, ledger_key, mark

    store = get_datasource_store()
    today = _time.strftime("%Y-%m-%d")
    for tenant_id in get_tenant_registry().iter_active() or ["default"]:
        try:
            items = store.list(tenant_id)
        except Exception as e:  # noqa: BLE001 单租户读不到不阻断其余租户
            logger.warning("[datasource-heartbeat] 租户数据源读取失败（跳过）：tenant=%s err=%s",
                           tenant_id, e)
            continue
        for item in items:
            ds_id = (item.get("id") or "").strip()
            if not ds_id:
                continue
            # 🔴 探测搬到线程池：驱动是阻塞的，直接 await 会把整个事件循环卡住
            #    （5 秒 connect timeout × N 个数据源 = 这段时间全站不响应）。
            try:
                health = await asyncio.to_thread(probe, item)
            except Exception as e:  # noqa: BLE001 协程本身出问题也不该打断其余数据源
                health = {"ok": False, "checked_at": "", "latency_ms": 0,
                          "error": f"{type(e).__name__}: {e}"[:200]}
            try:
                store.set_health(tenant_id, ds_id, health)
            except Exception as e:  # noqa: BLE001
                logger.warning("[datasource-heartbeat] 状态落库失败：tenant=%s ds=%s err=%s",
                               tenant_id, ds_id, e)
            # 🆕 探测流水（`inv_ds_probes`）：总览数据源卡的「24h 可用率」。
            # 🔴 旁路遥测：写入失败只记日志，⛔ 不许影响心跳循环本身
            #    （`record()` 内部也是 fail-soft，这里再兜导入/进程级异常）。
            try:
                from octoever.utils.inv_probe_store import record as _record_probe

                _record_probe(tenant_id=tenant_id, datasource_id=ds_id,
                              ok=bool(health.get("ok")),
                              latency_ms=int(health.get("latency_ms") or 0),
                              error=str(health.get("error") or ""))
            except Exception as e:  # noqa: BLE001
                logger.warning("[datasource-heartbeat] 探测流水写入失败（不影响心跳）："
                               "tenant=%s ds=%s err=%s", tenant_id, ds_id, e)
            if health.get("ok"):
                continue
            key = ledger_key(f"datasource_down:{ds_id}", tenant_id, today)
            if is_marked(key):
                continue
            name = item.get("name") or ds_id
            sent = await _send_patrol_alert(
                "datasource", tenant_id,
                f"数据源「{name}」连接失败（{item.get('db_type') or '未知类型'}）："
                f"{health.get('error') or '未知错误'}",
            )
            # 🔴 只有**真的发出去**才置位账本：没配渠道 / 规则停用时不算「今天已告警」，
            #    管理员当天补上渠道后下一轮立刻能收到（与配额巡检同一条纪律）。
            if sent:
                mark(key)


async def run_datasource_heartbeat(stop: asyncio.Event) -> None:
    """数据源心跳循环。开关 `DATASOURCE_HEARTBEAT_ENABLED`（默认开）。"""
    from octoever.crawl.locks import distributed_lock

    if not settings.datasource_heartbeat_enabled:
        logger.info("💓 数据源心跳未启用（DATASOURCE_HEARTBEAT_ENABLED=false）")
        return

    # 🔴 下限 300 秒：探测会占用目标库的连接数，配成秒级只会给别人添麻烦。
    interval = max(300, int(settings.datasource_heartbeat_interval_seconds or 900))
    await asyncio.sleep(120)  # 启动延迟（仿成本/配额巡检：先让服务把请求接起来）
    logger.info("💓 数据源心跳已启动（每 %ss 探测一次）", interval)
    while not stop.is_set():
        try:
            async with distributed_lock("datasource:heartbeat", timeout=0) as acquired:
                if not acquired:
                    pass  # 另一实例正巡检，本轮跳过
                else:
                    await _datasource_heartbeat_once()
        except Exception as e:  # noqa: BLE001 单轮异常不退出循环
            logger.warning("数据源心跳巡检异常: %s", e)
        elapsed = 0
        while elapsed < interval and not stop.is_set():
            chunk = min(5, interval - elapsed)
            await asyncio.sleep(chunk)
            elapsed += chunk


async def run_control_evaluate(stop: asyncio.Event) -> None:
    """重点人员布控定时评估（批 3）。

    `investigation_control_evaluate_interval_seconds`：0=关闭，默认 3600。
    只读派生人员索引并写 `control_hits`；⛔ 不改客户业务库、⛔ 下发外部系统。
    """
    interval = int(settings.investigation_control_evaluate_interval_seconds or 0)
    if interval <= 0:
        logger.info("🎯 布控定时评估未启用（interval=0）")
        return
    from octoever.crawl.locks import distributed_lock
    from octoever.utils.control_store import evaluate_rules
    from octoever.utils.datasource_store import get_datasource_store
    from octoever.utils.generated_data import GENERATED_SENTINEL
    from octoever.utils.personnel_store import refresh_person_index
    from octoever.utils.tenant_features import is_enabled
    from octoever.utils.tenant_store import get_tenant_store

    await asyncio.sleep(180)
    logger.info("🎯 布控定时评估已启动（每 %ss）", interval)
    while not stop.is_set():
        try:
            async with distributed_lock("investigation:control:evaluate",
                                        timeout=0) as acquired:
                if not acquired:
                    pass  # 另一实例在跑，本轮跳过
                else:
                    tenant_ids = await asyncio.to_thread(
                        lambda: [str(getattr(t, "tenant_id", "") or "")
                                 for t in get_tenant_store().list_all()])
                    for tid in tenant_ids:
                        if not tid or not is_enabled(tid, "investigation"):
                            continue
                        for item in get_datasource_store().list(tid):
                            ds_id = str(item.get("id") or "")
                            if not ds_id or ds_id == GENERATED_SENTINEL:
                                continue
                            try:
                                # 先检测客户库签名：有新案才重建人员索引，
                                # ⛔ 每小时无脑全量重建。
                                await asyncio.to_thread(
                                    refresh_person_index, tid, ds_id,
                                    username="scheduler")
                                out = await asyncio.to_thread(
                                    evaluate_rules, tid, ds_id,
                                    username="scheduler")
                                if out.get("new") or out.get("updated"):
                                    logger.info(
                                        "🎯 布控评估 %s/%s：新 %s 更新 %s",
                                        tid, ds_id, out.get("new"),
                                        out.get("updated"))
                            except Exception as e:  # noqa: BLE001
                                logger.warning(
                                    "布控评估失败 %s/%s：%s", tid, ds_id, e)
        except Exception as e:  # noqa: BLE001
            logger.warning("布控定时评估循环失败：%s", e)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
