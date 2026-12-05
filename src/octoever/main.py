"""
OctoEver 服务入口 —— FastAPI 应用（lifespan 模式）。

启动方式:
    uv run uvicorn octoever.main:app --reload
    或
    python -m octoever.main
"""

from __future__ import annotations

import logging
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse, Response
import subprocess as _sp

from . import __version__
from .api.routes import router, shutdown_resources
from .config import settings
from .middleware import KeyRateLimitMiddleware, RateLimitMiddleware
from .middleware.security import SecurityHeadersMiddleware
from .middleware.tenant import TenantMiddleware
from .middleware.timing import RequestTimingMiddleware

# ---- Logging ----
from .utils.log_setup import setup_logging
setup_logging(settings.log_format, str(Path(settings.project_root) / "data" / "logs"))

logger = logging.getLogger(__name__)


# ---- Lifespan ----

@asynccontextmanager
async def _app_lifespan(app: FastAPI):
    """应用生命周期管理：启动初始化 + 关闭清理。

    ⚠️ **改名过**（原 `lifespan`）：下面那个 `lifespan` 把它包了一层以启动 MCP
    的 session manager。这个函数体本身**一字未动**。
    """
    # === Startup ===
    from .config_validator import validate_config

    # 平台配置覆盖（V2）：把 `platform_settings` 里可写字段的值应用到内存单例。
    # 必须在**任何组件按配置构造之前**；之后界面上再改走 `setattr`，不回这里。
    # fail-soft：元库读不出来时按 `.env` 继续启动，⛔ 不让配置页的库故障拖垮整个服务。
    try:
        from .utils.settings_overrides import apply_overrides
        apply_overrides()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"平台配置覆盖应用失败（按 .env 继续启动）：{e}")

    logger.info(f"🐙 OctoEver 服务启动")
    logger.info(f"   LLM:    {settings.llm_provider} / {settings.sql_gen_model} (mode={settings.sql_gen_mode})")
    logger.info(f"   Embed:  {settings.embedding_provider} / {settings.embedding_model}")
    db_url = settings.database_url
    if "@" in db_url:
        masked = db_url[:db_url.index("@")].split(":")[0] + ":***@" + db_url[db_url.index("@")+1:]
    else:
        masked = db_url
    logger.info(f"   DB:     {masked}")
    logger.info(f"   Chroma: {settings.chroma_persist_dir}")
    logger.info(f"   API:    http://{settings.api_host}:{settings.api_port}")
    logger.info(f"   Docs:   http://{settings.api_host}:{settings.api_port}/api/docs")

    # JWT 密钥安全检查（生产强制：非空且 >=32 字符；显式测试旁路模式豁免）
    if settings.test_auth_bypass != "1":
        weak = (
            not settings.jwt_secret
            or settings.jwt_secret == "octoever-dev-secret-change-in-production"
            or len(settings.jwt_secret) < 32
        )
        if weak:
            logger.critical("❌ JWT_SECRET 缺失、过短或仍为默认值，服务拒绝启动。")
            logger.critical("   请设置 JWT_SECRET 为至少 32 字符的随机字符串：")
            logger.critical("   python3 -c \"import secrets; print(secrets.token_hex(32))\"")
            import sys as _sys
            _sys.exit(1)
    else:
        logger.warning("⚠️  测试认证旁路已启用 (TEST_AUTH_BYPASS=1)，生产环境请务必关闭！")

    # 部署三键自洽检查（P0-6）：域名部署下这三种配错的**共同点是不报错** ——
    # 邀请链接变 http、外部工具全 421、旁路开着却一切正常。判据与超管「生产就绪度」
    # 横幅共用一份（`utils/deploy_consistency.py`），⛔ 别在这里另写一套条件。
    try:
        from octoever.utils.deploy_consistency import check as _deploy_check
        for _it in _deploy_check(settings.cors_origins, settings.forwarded_allow_ips,
                                 settings.mcp_allowed_hosts, settings.test_auth_bypass):
            if _it["level"] == "critical":
                logger.critical("⚠️  部署配置不自洽：%s", _it["text"])
            else:
                logger.warning("⚠️  部署配置不自洽：%s", _it["text"])
    except Exception as e:  # noqa: BLE001 —— 自检失败不该拦住启动
        logger.warning(f"⚠️  部署配置自检异常（忽略）: {e}")

    # 配置校验
    validation = validate_config()
    if not validation.ok:
        logger.warning("⚠️  配置校验未通过，部分功能可能不可用。请检查上述错误。")

    # 元数据库表初始化（幂等 — Phase 3 MySQL 后端）
    try:
        from octoever.models.base import init_meta_db
        init_meta_db()
        logger.info("✅ 元数据库表已就绪（octoever_meta）")
    except Exception as e:
        logger.warning(f"⚠️  元数据库初始化失败（非致命）: {e}")

    # 用户数据迁移（幂等 — 补齐 v0.12 新增字段）
    try:
        from octoever.auth.migrate import migrate_all_tenants
        results = migrate_all_tenants()
        if results:
            logger.info(f"✅ 用户数据迁移完成: {results}")
    except Exception as e:
        logger.warning(f"⚠️  用户数据迁移失败（非致命）: {e}")

    # 任务链数据迁移（提取 → 链存储分离，幂等）
    try:
        from octoever.chain.migrate import migrate_extraction_to_chain
        data_root = Path(settings.project_root) / "data"
        tenant_dirs = [d for d in data_root.iterdir() if d.is_dir() and not d.name.startswith(".")]
        for d in tenant_dirs:
            result = migrate_extraction_to_chain(d.name)
            if not result.get("skipped"):
                logger.info(f"✅ 链迁移 tenant={d.name}: tasks={result.get('tasks_migrated',0)} policies={result.get('policies_migrated',0)}")
    except Exception as e:
        logger.warning(f"⚠️  任务链数据迁移失败（非致命）: {e}")

    # 知识库迁移（业务文档平铺 → 分组文件夹+知识库二级层级，幂等）
    try:
        from octoever.kb.migrate import migrate_kb_all
        result = migrate_kb_all()
        if not result.get("skipped"):
            logger.info(f"✅ 知识库迁移完成: {result}")
    except Exception as e:
        logger.warning(f"⚠️  知识库迁移失败（非致命）: {e}")

    # 文档处理状态恢复：重启前被中断的 processing 文档标记 failed（可重新处理）
    try:
        from octoever.utils.doc_store import recover_interrupted_docs
        n = recover_interrupted_docs()
        if n:
            logger.info(f"✅ 文档处理状态恢复: {n} 个中断文档已标记 failed（可重新处理）")
    except Exception as e:  # noqa: BLE001  非致命，恢复失败不影响启动
        logger.warning(f"⚠️  文档处理状态恢复失败（非致命）: {e}")

    # 🆕 阶段 2：智能调度任务对账 —— 上次进程留下的 running 行没有活执行体，
    # 有断点转 paused（可恢复）/ 无断点转 failed（见 `agent/runner.py`）。
    # 🔴 **必须在这里（yield 之前）跑完**，不能丢进 `create_task`：
    # 它决定的是「界面上那些任务现在是什么状态」，早一秒收敛掉，用户刷新就少看一秒假转圈。
    # 🔴 租约探针**在这里注入**（`held=`）：`agent/` 不许 import `crawl.*`
    # （`tests/test_agent_tools.py::test_no_write_capable_imports` 是 AST 硬闸，
    # 函数内懒导入也拦），而租约名的折叠只能有一份（`crawl/locks.py::_lock_key`）
    # —— 组装根是唯一同时认识这两边的地方。
    # ⚠️ 非致命：对账失败不该拦住服务启动（内部已各自吞异常，这层是兜底）。
    try:
        # ⚠️ 两条 import 必须**相邻**（中间不夹注释）：夹了会被 ruff 判成两个块
        # 而报 I001，而这里确实是同一个块的两次导入。
        from octoever.agent.runner import reconcile_on_startup
        from octoever.crawl.locks import lock_is_held
        stats = await reconcile_on_startup(held=lock_is_held)
        if stats.get("checked"):
            logger.info(f"✅ 智能调度任务对账: 扫描 {stats['checked']} 条残留 running "
                        f"（paused {stats['paused']} / failed {stats['failed']} / "
                        f"保留 {stats['kept']}）")
    except Exception as e:  # noqa: BLE001  非致命，对账失败不影响启动
        logger.warning(f"⚠️  智能调度任务对账失败（非致命）: {e}")

    # 🆕 2026-10-31：出厂语义指标的**已知口径错误**就地修（幂等）。
    # 🔴 为什么必须在启动时跑：技能包按名字去重 ⇒ 同名的错口径行**重装包也修不到**，
    # 而界面上指标还在、还能查，只是数一直错（`freeze_status = '冻结'` 恒不成立 ⇒ 冻结账户数恒 0）。
    # 只认**逐字等于旧口径**的行，用户改过的一个字都不动（判据见 `semantic/repairs.py`）。
    # ⚠️ 非致命：修不了不该拦住服务启动。
    try:
        from octoever.semantic.repairs import merge_legacy_packs, repair_known_metrics
        # ① 已下线包的存量行改标 + 装载记录合并（「反诈」并入「公安」，2026-11-01）
        _merged = merge_legacy_packs()
        if any(m.get("rows") for m in _merged):
            logger.info(f"🔧 技能包合并: {[m for m in _merged if m.get('rows')]}")
        # ② 出厂指标口径的已知错误就地修（幂等）
        _fixed = repair_known_metrics()
        if any(n for _name, n in _fixed):
            logger.info(f"🔧 语义指标口径修复: {[(n, c) for n, c in _fixed if c]}")
    except Exception as e:  # noqa: BLE001  非致命
        logger.warning(f"⚠️  语义层启动修复失败（非致命）: {e}")

    # ── 后台任务启动 ──
    import asyncio as _asyncio
    from .background import (
        run_warmup, run_email_scheduler, run_file_cleanup,
        run_cost_patrol, run_cost_flush, run_text_chars_backfill,
        run_backup, run_usage_patrol, run_chroma_orphan_sweep,
        run_api_key_patrol, run_agent_retention, run_audit_retention,
        run_datasource_heartbeat, run_control_evaluate,
    )

    # 🆕 挂起唤醒批：把三个协作者注入 agent 侧（`agent/awaiter.py::configure`）。
    #
    # 🔴 **在这里注入，是因为 agent 侧不许 import crawl/auth**（`tests/test_agent_tools.py`
    # 的白名单 AST 闸门，函数内懒导入也拦）。与上面 `reconcile_on_startup(held=...)`
    # 是同一条纪律的第二次应用：**组装根是唯一同时认识这两边的地方**。
    #
    # 三样各自的形态（⛔ 都在 `awaiter` 的 docstring 里，别在这里另做一套）：
    #   * `probe(租户, ref) -> 行 dict | None` —— `crawl_runs` 的**只读**行查询；
    #   * `role_of(租户, 用户名) -> 角色` —— **现查**（不是快照里那份旧身份）；
    #   * `lock` —— 唤醒执行体时要抢的那把租约（爬虫侧同一把，名字空间独立）。
    # 通知那一半同理：`alerts/` 是**投递策略**，只从这边挂上去。
    #
    # ⚠️ 整段包在 try 里且**常驻循环只在注入成功后才起**：注入失败 ⇒ 循环每个周期
    # 抛一次 RuntimeError（"租约未注入"），刷 15s 一条的垃圾日志，比不启动更坏。
    try:
        from octoever.agent import awaiter as _awaiter
        from octoever.agent import notifier as _agent_notifier
        from octoever.alerts.task_notice import deliver_task_notice
        from octoever.auth.user_store import UserStore
        from octoever.crawl.locks import distributed_lock
        from octoever.crawl.runs_store import get_run

        def _await_probe(tenant_id: str, ref: str) -> dict | None:
            """`crawl_runs` 的只读行查询（`ref` 是**字符串列**里的 run_id）。

            ⚠️ `ref` 到 `int` 的转换**必须在这里**：DB 列是 `String(64)`，
            而 `get_run` 要 `int`。转不动（列被人工改过 / 空串）⇒ 回 `None`
            （收敛器按「查不到」处理：继续等 + 记一条 warning，由 deadline 兜底）。
            让它在这里抛也行（`decide_outcome` 会接住），但那条 warning 会说成
            「查询失败」而不是「这行的 ref 不是个 id」，排查时看不出真因。
            """
            try:
                run_id = int(ref)
            except (TypeError, ValueError):
                logger.warning(f"⚠️  等待中的采集 run_id 不是数字（{ref!r}，租户 {tenant_id}）")
                return None
            return get_run(tenant_id, run_id)

        def _await_role_of(tenant_id: str, username: str) -> str:
            """用户**当下**的角色。查不到 / 租户对不上 ⇒ `""`。

            🔴 回 `""` 而不是编一个更高的：`awaiter._ctx` 把空串落到 `viewer`
            （最小权限）。这条路径影响的是唤醒后**剩下几轮**里的工具权限，
            fail-closed 的方向是降权，不是「不唤醒」。
            ⚠️ 租户对不上就降权，是照中间件 `tenant.py:150` 的越界检查口径
            （`{user.tenant_id} | set(user.tenant_ids or [])`）收窄的一版 ——
            这里只要「这个人在不在这个空间」，`tenant_ids` 那半边用不上。
            """
            try:
                user = UserStore().get(username)
            except Exception as e:  # noqa: BLE001  查不动就降权，绝不因此不唤醒
                logger.warning(f"⚠️  唤醒时查用户失败（{username}）: {e}")
                return ""
            if user is None or user.tenant_id != tenant_id:
                return ""
            return user.role or ""

        _awaiter.configure(probe=_await_probe, role_of=_await_role_of,
                           lock=distributed_lock)
    except Exception as e:  # noqa: BLE001  非致命：接不上就是「等待中的任务不自动醒」
        logger.warning(f"⚠️  智能调度等待唤醒装配失败（非致命，任务将不会被自动唤醒）: {e}")
    else:
        # ⚠️ `else` 而**不是** try 的最后一句：注入失败时这个循环绝不能起来
        # （理由见上面那段注释）。
        # ⚠️ 用上面那个 `_asyncio` 别名，⛔ 别再 `import asyncio as ...` 一次
        # （同一个作用域里两个别名是纯噪声，且 ruff 的 import 排序会看不惯它的位置）。
        _asyncio.create_task(_awaiter.awaiter_loop())
        logger.info(f"   Agent: 等待唤醒已启动（每{settings.agent_awaiter_poll_s}秒扫描，"
                    f"等待上限{settings.agent_await_deadline_s}秒，"
                    f"在场窗口{settings.agent_presence_window_s}秒）")

    # 🔴 通知器**刻意与上面那个 try 分开**（曾经和 `_awaiter.configure` 同处一个 try）。
    # 合在一起的代价不是"接不上一个"，而是**一句话把两件事一起说没了**：
    # 那个 `except` 的文案只讲「等待中的任务不会被自动唤醒」，而这段接缝一旦没接上，
    # **站内收件箱与站外推送会一起静默失效** —— 前者恰恰是唯一**不需要用户配任何渠道**
    # 的通道（后者没配个人渠道的人本来就收不到，见 `alerts/task_notice.py`）。
    # 分成两段之后，一次装配失败只影响它自己那一半，且日志点得出是哪一半。
    try:
        _agent_notifier.set_notifier(deliver_task_notice)
    except Exception as e:  # noqa: BLE001  非致命：接不上就是「任务不通知」
        logger.warning(
            f"⚠️  智能调度通知器装配失败（非致命，但**站内收件箱与站外推送一起失效**："
            f"任务跑完不会写收件箱行、也不会推送）: {e}")

    if settings.embedding_provider == "local":
        _asyncio.create_task(run_warmup())

    # 🆕 2026-10-05：外部工具发现缓存的**启动预热**（`mcp_ext/loader.py::prewarm`）。
    #
    # 🔴 为什么这件事要在**组装根**做：`loader.py` 头部原本写死"任何情况下启动都不外呼"，
    # 卡住它的不是保守、是**测试期没有隔离手段** —— 预热要求启动时向配置里的第三方
    # **无条件**拨号，而配置是全局、跨测试残留的 ⇒ 每次 `TestClient(app)` 进 lifespan
    # 都会真的外呼一次（实测 `TestClient(` 出现在 86 个测试文件里）。闸门现在补上了：
    # `settings.mcp_ext_prewarm`，由 `prewarm()` 自己判，`tests/conftest.py` 的
    # session 级 fixture 把它在测试期置 `False` ⇒ 这一行在测试里是**空操作**。
    #
    # 🔴 **绝不能加 `await`**：发现一个第三方要几十秒，启动不该等它（同 `_kick_refresh`
    # 自己 docstring 里那条）。⚠️ 非致命且不冒泡：`refresh()` 逐 server 各自 try，
    # 唯一在 try 外的 `load_config()` 自己 fail-safe —— 见 `prewarm()` 的 docstring。
    from .mcp_ext import loader as _mcp_loader
    _mcp_loader.prewarm()
    if settings.mcp_ext_prewarm:
        logger.info("   MCP-Ext: 外部工具发现缓存预热已排程（不等待）")

    # 存量文档 text_chars 回填（0.13 新列，异步执行不阻塞启动）
    _asyncio.create_task(run_text_chars_backfill())

    _stop_email = _asyncio.Event()
    _asyncio.create_task(run_email_scheduler(_stop_email))

    # 智能提取定时调度器 + 任务调度引擎（per-tenant 延迟启动）
    try:
        from octoever.tenant import get_tenant_registry
        await get_tenant_registry().ensure_active("default")
        logger.info("   Sched:  智能提取调度器已启动（default 租户）")
    except Exception as e:
        logger.warning(f"   Sched:  智能提取调度器启动失败（非致命）: {e}")

    _stop_file = _asyncio.Event()
    _asyncio.create_task(run_file_cleanup(_stop_file))
    logger.info("   Clean:  文件定期清理已启动（7天过期，每天清理）")

    _stop_patrol = _asyncio.Event()
    _asyncio.create_task(run_cost_patrol(_stop_patrol))
    logger.info(f"   Cost:  成本巡检已启动（每{settings.cost_patrol_interval_seconds}秒检查，日志间隔{settings.cost_patrol_log_interval_seconds}秒")
    _asyncio.create_task(run_cost_flush(_stop_patrol))
    logger.info(f"   Cost:  成本批量刷盘已启动（每{settings.cost_flush_interval_seconds}秒）")

    _stop_backup = _asyncio.Event()
    if settings.backup_enabled:
        _asyncio.create_task(run_backup(_stop_backup))
        logger.info(f"   Backup: 每日自动备份已启用（{settings.backup_hour}:00，目录 {settings.backup_dir}）")
    else:
        logger.info("   Backup: 未启用（设置 BACKUP_ENABLED=true 开启每日自动备份）")

    _stop_usage = _asyncio.Event()
    _asyncio.create_task(run_usage_patrol(_stop_usage))
    logger.info(f"   Usage:  配额/磁盘巡检已启动（每{settings.crawl_usage_patrol_interval_seconds}秒检查，"
                f"配额预警线{settings.crawl_quota_warn_pct}%，磁盘预警线{settings.crawl_disk_warn_pct}%）")

    _stop_chroma = _asyncio.Event()
    _asyncio.create_task(run_chroma_orphan_sweep(_stop_chroma))
    logger.info(f"   Chroma: 孤儿集合日扫已启动（每 24h，enabled={settings.chroma_orphan_sweep_enabled}）")

    # ② P1：API Key 空置巡检。渠道为空则静默（发了也没人收）——所以「默认开」不打扰。
    _stop_api_key = _asyncio.Event()
    _asyncio.create_task(run_api_key_patrol(_stop_api_key))
    logger.info(f"   ApiKey: 空置巡检已启动（enabled={settings.api_key_patrol_enabled}，"
                f"阈值{settings.api_key_idle_days}天，渠道={'已配' if settings.api_key_patrol_channels else '未配(静默)'}）")

    # 🆕 P1-3：数据源心跳。只跑 `SELECT 1`、⛔ 不走查询链路（否则污染慢查询口径）。
    _stop_ds_heartbeat = _asyncio.Event()
    _asyncio.create_task(run_datasource_heartbeat(_stop_ds_heartbeat))
    logger.info(f"   Heartbeat: 数据源心跳已启动（enabled={settings.datasource_heartbeat_enabled}，"
                f"间隔={settings.datasource_heartbeat_interval_seconds}s）")

    _stop_control_eval = _asyncio.Event()
    _asyncio.create_task(run_control_evaluate(_stop_control_eval))
    logger.info(f"   Control: 布控定时评估（interval={settings.investigation_control_evaluate_interval_seconds}s，"
                f"0=关闭）")

    # 🆕 批 16：agent 落库保留。🔴 **两个键都默认开**（30 天 / 7 天）⇒ 升级后第一次 tick
    # 就会真的动手，`agent/retention.py` 因此配了两条"首次动手记 WARNING"的护栏。
    # 🔴 它是**进程级**循环、自己遍历活跃租户 —— ⛔ 不挂 crawl/extraction 调度器
    # （理由见 `agent/retention.py` 的模块 docstring：那两个是逐租户拉起的）。
    _stop_agent_retention = _asyncio.Event()
    _asyncio.create_task(run_agent_retention(_stop_agent_retention))
    logger.info(f"   AgentRT: 智能调度落库保留已启动（enabled={settings.agent_retention_enabled}，"
                f"TTL={settings.agent_retention_days}天，在途阈值={settings.agent_paused_max_days}天）")

    # 🆕 P0-3：审计日志时间保留（默认 30 天、默认开）。与上面的计数上限
    # （`AUDIT_MAX_ENTRIES`，管单租户条数）是**两把锁**，不是替代关系。
    _stop_audit_retention = _asyncio.Event()
    _asyncio.create_task(run_audit_retention(_stop_audit_retention))
    logger.info(f"   AuditRT: 审计日志保留已启动（enabled={settings.audit_retention_enabled}，"
                f"TTL={settings.audit_retention_days}天）")

    yield  # <-- 应用运行期间

    # === Shutdown ===
    _stop_email.set()
    _stop_file.set()
    _stop_patrol.set()
    _stop_backup.set()
    _stop_usage.set()
    _stop_chroma.set()
    _stop_api_key.set()
    _stop_agent_retention.set()
    _stop_audit_retention.set()
    _stop_control_eval.set()
    # 停止智能提取调度器、任务引擎与爬虫调度器（per-tenant）——先停调度器防停机期间新起任务
    try:
        from octoever.tenant import get_tenant_registry
        await get_tenant_registry().shutdown()
    except Exception as e:
        logger.warning(f"停止后台调度器失败: {e}")
    # 排干在跑抓取任务（最长 30s）：超时取消 → 任务行按 status=cancelled 回写，stale 清扫兜底
    try:
        from octoever.crawl.runner import drain_inflight_runs
        await drain_inflight_runs(30)
    except Exception as e:
        logger.warning(f"排干在跑抓取任务失败: {e}")
    # 排干在跑文档处理任务（最长 30s）：超时取消 → 下次启动 recover_interrupted_docs 兜底
    try:
        from octoever.utils.doc_store import drain_doc_processes
        await drain_doc_processes(30)
    except Exception as e:  # noqa: BLE001  非致命，超时取消由下次启动恢复兜底
        logger.warning(f"排干在跑文档处理任务失败: {e}")
    # 排干在跑智能调度任务（最长 30s）。⚠️ 与上面爬虫那条**有意不同**：超时取消的任务
    # **不写终态**（留在 `running`），由下次启动的 `reconcile_on_startup` 按「租约空了」
    # 收敛 —— 关机时刻的任务没有断点（本批明确不做关机快照），所以它**恢复不了**，
    # 在这里抢先写 `failed` 只会与接管方抢同一行（见 `agent/runner.py::start_task`）。
    try:
        from octoever.agent.runner import drain_agent_tasks
        await drain_agent_tasks(30)
    except Exception as e:  # noqa: BLE001  非致命，残留行由下次启动对账兜底
        logger.warning(f"排干在跑智能调度任务失败: {e}")
    # 🆕 排干「任务完成提醒」（最长 30s）。⚠️ 与上面两条**排干的是不同的东西**：
    # 那两条等的是**任务本体**，这条等的是**通知**（fire-and-forget 出去的
    # `create_task`，进程一关就没了 —— 排干让「刚好在这一刻完成的任务」也有机会
    # 把提醒发出去）。超时**不取消**：它们是纯网络等待，取消只会让对端收到半截请求。
    try:
        from octoever.alerts.task_notice import drain_task_notices
        await drain_task_notices(30)
    except Exception as e:  # noqa: BLE001  非致命，丢的只是一条提醒
        logger.warning(f"排干任务完成提醒失败: {e}")
    # 成本记录一次性刷盘（默认 5s 窗口内攒在内存的数据，进程退出前必须落盘）
    try:
        from octoever.cost.store import flush_all_cost_stores
        flush_all_cost_stores()
    except Exception as e:  # noqa: BLE001  非致命，刷盘失败仅丢最近窗口数据
        logger.warning(f"关闭时成本刷盘失败: {e}")
    logger.info("🛑 OctoEver 服务关闭中...")
    shutdown_resources()


# ---- MCP 服务端（③）----
#
# 🔴 **这一段有三个坑，任何一个都会让 ③ 完全不可用，且都是静默的：**
#
# 1. **`streamable_http_path="/"`** —— SDK 的 `streamable_http_app()` 内部**默认
#    已经把端点挂在 `/mcp`**，不写这一句就变成挂在 `/mcp/mcp`。
#
# 2. **lifespan 必须自己包** —— `Mount` 只匹配 http/websocket 两种 scope，
#    `Router` 在 lifespan scope 上直接 `return`，所以**子应用的 lifespan 永远
#    不会跑**。不包的结果是每次调用 `RuntimeError: Task group is not initialized`。
#
# 3. **`TransportSecuritySettings` 必须显式配 host** —— SDK 默认开 DNS-rebinding
#    保护且只放行 localhost；nginx 后面带真实 Host 的请求会**一律 421**，且发生在
#    任何 MCP 逻辑之前（连日志都看不出是我们的代码）。
#    ⚠️ `allowed_hosts` **没有通配**：只认精确串，或 `host:*` 端口通配。写 `*`
#    一个都匹配不上。
from .mcp.server import build_mcp_server  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402


def build_mcp_http_app(mcp):
    """把 `MCPServer` 装配成可挂载的 ASGI app —— 上面三个坑的**唯一**落点。

    抽成函数是为了让测试能拿一个**全新的**实例来装配：`session_manager.run()`
    每个实例**只能进一次**（SDK 里是硬性 check），而模块级的 `_mcp` 是进程单例，
    所以「第二个用到 lifespan 的用例」必然撞上它。测试调本函数重建，就不会为了
    可测性把 `streamable_http_path` 之类的关键参数**抄第二遍**（抄的那份迟早跟
    这份走散，而走散的后果是 421/404 这类静默失败）。
    """
    return mcp.streamable_http_app(
        json_response=True,
        stateless_http=True,
        streamable_http_path="/",                 # 坑 1：不写 → 真实端点是 /mcp/mcp
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=settings.mcp_allowed_hosts_list,   # 坑 3：不配 → 生产全 421
        ),
    )


_mcp = build_mcp_server()
_mcp_app = build_mcp_http_app(_mcp)
# `_mcp.session_manager` 只有调过 `streamable_http_app()` 之后才存在 —— 所以 app
# 在**模块级**建好，只在 lifespan 里*进入*它。


@asynccontextmanager
async def lifespan(app: FastAPI):
    """MCP session manager + 应用本体，两层生命周期。"""
    async with _mcp.session_manager.run():
        async with _app_lifespan(app):
            yield


# ---- App ----

app = FastAPI(
    title="OctoEver",
    description="数据供给 → 治理 → 问数的数据平台",
    version=__version__,
    lifespan=lifespan,
    # /docs 被业务文档管理页面占用，Swagger 挪到 /api/docs
    docs_url="/api/docs",
)


def _custom_openapi():
    """在默认 schema 上补两种鉴权方案（**只声明，不改鉴权逻辑**）。

    机器调用方看 `/openapi.json` 时应当能直接看出「两种凭据怎么带」：

    - `HTTPBearer`：人用 JWT，`Authorization: Bearer eyJ...`（也兼容 httpOnly cookie）；
    - `ApiKeyAuth`：集成用 key，`X-API-Key: oct_...`（与 `Authorization: Bearer oct_...` 等价）。

    🔴 两者**不是**并列的第二套鉴权：最终都汇到 `TenantMiddleware` 那一处，
    见 `middleware/tenant.py::dispatch`。scope（作用域）限制只对 API Key 生效。
    """
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi

    schema = get_openapi(
        title=app.title, version=app.version,
        description=app.description, routes=app.routes,
    )
    schemes = schema.setdefault("components", {}).setdefault("securitySchemes", {})
    schemes.setdefault("HTTPBearer", {
        "type": "http", "scheme": "bearer", "bearerFormat": "JWT",
        "description": "登录后的会话 JWT（Authorization: Bearer eyJ...）",
    })
    schemes.setdefault("ApiKeyAuth", {
        "type": "apiKey", "in": "header", "name": "X-API-Key",
        "description": "机器凭据（oct_...）。可为每把 key 限定作用域；"
                       "未限定 = 不限端点。",
    })
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi


@app.get("/healthz")
async def healthz() -> dict:
    """根路径轻量存活探针（liveness）：进程活着即 200，不查 DB / Chroma / Embedding。

    供编排层 K8s/容器探针用，避免健康检查本身拖垮数据库；深度就绪检查见
    /api/v1/health（DB+Chroma+Embedding+LLM 配置，compose healthcheck 已接）。
    """
    return {"status": "ok"}

# 静态资源禁用缓存（开发阶段，js/css 修改后立即生效）
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request as StarletteRequest
class NoCacheStaticMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: StarletteRequest, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.endswith('.html'):
            # HTML 始终禁用缓存：页面每次都要拿到最新（内含 {{CACHE_VER}} 注入与业务改动）
            response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        elif path.endswith('.js') or path.endswith('.css'):
            if request.query_params.get('v'):
                # 带 ?v= 版本号的静态资源（vendored 库、app.css、icons.js 等）：
                # URL 带版本参数，版本一换 URL 就换 → 等于换了缓存键，可放心长期缓存。
                # 生产低配服务器下 echarts/vue 约 2MB，之前强制 no-store 导致每次导航重新下载 → 白屏+慢。
                response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
            else:
                # 无版本号的开发资源：继续禁用缓存，保证本地改动立即生效
                response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return response
app.add_middleware(NoCacheStaticMiddleware)

# ② P1 按 key 细限 —— 🔴 **必须注册在 TenantMiddleware 之前**（Starlette 后注册的在外层
# ⇒ 执行在它**之后**）。它读 scope["api_key_id"]，那个键由 TenantMiddleware 解析 key 后写入。
# 注册顺序反了**不报错**，只会永远读不到 ⇒ 这层静默失效（故 tests 里有一条顺序结构用例）。
#
# 🔴 这里**不是**「把 IP 那层挪进来」：TenantMiddleware 对无 token 请求直接 401 短路
# （不调 call_next），挪进来会让「防未认证洪水」那层彻底失效。两层分工：
#   IP 层在外兜底（防未认证洪水）→ Tenant（401 短路）→ **key 层在内做归因**。
# 总开关沿用 D3：IP 层关 ⇒ key 层也不注册，避免「我关了限流」却还有一层在拦。
if settings.rate_limit_per_minute > 0 and settings.rate_limit_per_key_per_minute > 0:
    app.add_middleware(KeyRateLimitMiddleware,
                       max_per_minute=settings.rate_limit_per_key_per_minute)

# Tenant 鉴权（JWT 验证 + 多租户上下文注入）
app.add_middleware(TenantMiddleware)
logger.info("   Auth:   JWT 多租户鉴权已启用")

# 请求耗时：`Server-Timing` 响应头 + 慢请求 warning（`middleware/timing.py`）。
# 🔴 必须注册在 TenantMiddleware **之后**（Starlette 后注册的在外层）——
#    要量的是「含鉴权在内的整段服务端时间」，放里面就把 Tenant 那段漏掉了。
# ⚠️ 它**不**在内层包响应体（纯 ASGI），所以 SSE 四条流不受影响。
app.add_middleware(RequestTimingMiddleware)

if settings.rate_limit_per_minute > 0:
    app.add_middleware(RateLimitMiddleware, max_per_minute=settings.rate_limit_per_minute)
    logger.info(f"   Rate:   {settings.rate_limit_per_minute} req/min 每 IP")
    if settings.rate_limit_per_key_per_minute > 0:
        logger.info(f"           {settings.rate_limit_per_key_per_minute} req/min 每 API Key")
else:
    logger.info("   Rate:   未启用（设置 rate_limit_per_minute 以启用）")

# CORS（前端跨域访问控制）
# 开发/内网部署：CORS_ORIGINS=*  生产环境：CORS_ORIGINS=https://你的域名
_cors_origins = settings.cors_origins.strip()
if _cors_origins == "*" or not _cors_origins:
    _cors_list = ["*"]
    _cors_creds = False
    logger.warning("⚠️  CORS_ORIGINS=* 允许任意域名跨域访问。"
                   "生产环境请设置为具体域名，如 CORS_ORIGINS=https://your-domain.com")
else:
    _cors_list = [o.strip() for o in _cors_origins.split(",") if o.strip()]
    _cors_creds = True
logger.info(f"   CORS:   {_cors_origins}")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_list,
    allow_credentials=_cors_creds,
    allow_methods=["*"],
    allow_headers=["*"],
)

# HTTP gzip：静态 js/css（app.js/vue 等百 KB~MB 级）与落地页 HTML 收益最大。
# text/event-stream 在 starlette 1.6.0 DEFAULT_EXCLUDED_CONTENT_TYPES 内 → 4 个 SSE
# （query/stream、dml/notifications/stream、chains/extraction progress）自动旁路，不被压缩/缓冲。
app.add_middleware(GZipMiddleware, minimum_size=1024)

# B3 安全响应头：CSP(html) + nosniff + Referrer-Policy。放最内层无碍——只 setdefault 补头，不改响应体。
app.add_middleware(SecurityHeadersMiddleware)
logger.info("   Security: CSP + nosniff + Referrer-Policy 已启用")

app.include_router(router)
from .admin import admin_router
app.include_router(admin_router)

# ---- MCP 端点挂载（③）----
#
# 🔴 **不用 `app.mount("/mcp", ...)`**：Starlette 的 `Mount` 正则形如
# `^/mcp/(?P<path>.*)$` —— 裸 `/mcp`（没有尾斜杠、后面也没内容）**匹配不上**，
# 于是 Starlette 回一个 307 重定向。而真实 MCP 客户端（httpx 系）默认
# `follow_redirects=False`，会当场失败。所以自己写一个 ASGI 垫片改写路径，
# 用两条 `Route` 同时接住 `/mcp` 与 `/mcp/...`。
#
# ⚠️ `/mcp` **刻意不进** `middleware/tenant.py` 的 `_PUBLIC_PREFIXES` /
# `_PUBLIC_EXACT` —— 它默认就受 TenantMiddleware 保护，那正是本设计要的：
# 没有有效 API Key 的请求在进 MCP 逻辑**之前**就被 401 掉。
class _McpPathShim:
    """把 `/mcp` 与 `/mcp/<rest>` 都转成子应用根路径 `/` 或 `/<rest>`。"""

    def __init__(self, sub_app):
        self._sub_app = sub_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        rest = scope.get("path", "")[len("/mcp"):]
        # scope 是**每请求新建**的 dict，但下游子应用会拿它构造 Request，
        # 直接改比拷贝更贴近 Starlette 自己的 Mount 行为。
        scope["path"] = rest or "/"
        await self._sub_app(scope, receive, send)


from starlette.routing import Route  # noqa: E402

_mcp_shim = _McpPathShim(_mcp_app)
app.router.routes.append(Route("/mcp", endpoint=_mcp_shim))
app.router.routes.append(Route("/mcp/{rest:path}", endpoint=_mcp_shim))
logger.info(f"   MCP:   已挂载 /mcp（allowed_hosts={settings.mcp_allowed_hosts_list}）")

# ---- Prometheus 指标 ----
try:
    from prometheus_fastapi_instrumentator import Instrumentator
    Instrumentator().instrument(app).expose(app)
    logger.info("   Metrics: 已启用 (/metrics)")
except Exception as e:
    logger.warning(f"   Metrics: 跳过 ({e})")

# ---- 静态文件（前端页面） ----

static_dir = Path(__file__).parent / "static"

def _cache_version() -> str:
    """前端资源缓存破坏版本号 = static/js + static/css 最新文件修改时间（秒）。

    每次渲染页面时实时计算（仅 os.stat，微秒级），不再冻结在启动时：
    - git pull 更新任意 js/css → 下次刷新 ?v= 变化 → 浏览器自动拉新，前端改动无需重启
    - 不依赖 git（容器内无 .git 也正常）；Python 改动仍需重启进程
    """
    try:
        latest = 0.0
        for sub in ("js", "css"):
            d = static_dir / sub
            if d.exists():
                latest = max(latest, max(
                    f.stat().st_mtime for f in d.rglob("*")
                    if f.is_file() and f.suffix in (".js", ".css")
                ))
        if latest:
            return str(int(latest))
    except Exception:
        pass
    return "dev"

_CACHE_VER_PLACEHOLDER = "{{CACHE_VER}}"
if static_dir.exists():
    # 子目录挂载（必须在 /static 之前，否则会被拦截）
    for sub in ("js", "css", "img"):
        sub_dir = static_dir / sub
        if sub_dir.exists():
            app.mount(f"/{sub}", StaticFiles(directory=str(sub_dir)), name=f"root_{sub}")

    # 主挂载点
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

    # Vite 构建产物
    extraction_dist = static_dir / "extraction-dist"
    if extraction_dist.exists():
        app.mount("/extraction-dist", StaticFiles(directory=str(extraction_dist)), name="extraction_dist")

    crawl_dist = static_dir / "crawl-dist"
    if crawl_dist.exists():
        app.mount("/crawl-dist", StaticFiles(directory=str(crawl_dist)), name="crawl_dist")

    # 智能调度（第 4 个模块）—— 与 crawl/extraction 同一套「独立 Vite 工程 + 产物入库」
    agent_dist = static_dir / "agent-dist"
    if agent_dist.exists():
        app.mount("/agent-dist", StaticFiles(directory=str(agent_dist)), name="agent_dist")

    # 页面路由注册：路径 → 文件名 → 可选 headers
    _PAGES = [
        ("/login",       "login.html"),
        ("/user",        "user.html"),
        ("/",            "index.html",  {"Cache-Control": "no-cache, no-store, must-revalidate"}),
        ("/dashboard",   "dashboard.html"),
        # 全局大屏：页面壳匿名可达（与 /dashboard 同）；数据面 `GET /stats/bigscreen`
        # 登录即可、只看自己的空间，成本 / 审计 / 通知三块对非管理员回 `denied`。
        ("/bigscreen",   "bigscreen.html"),
        ("/board",       "board.html"),
        # NL2SQL 标注队列：页面壳匿名可达（与 /dashboard 同），数据面按 admin 角色判。
        ("/nl2sql-eval", "nl2sql-eval.html"),
        ("/extraction",  "extraction-dist/index.html"),
        ("/crawl",       "crawl-dist/index.html"),
        # 智能调度：页面壳**匿名可达**（与 /extraction、/crawl 同），空态只能在 SPA 内渲染
        ("/agent",       "agent-dist/index.html"),
        # 智能研判：与调度**平级**的产品面（左栏紧挨在调度下方）。它是手写静态壳（无构建），
        # 数据面全走 /api/v1/entity-graph/* 与 /api/v1/reports/*，那两处各自判登录、各自回 401/403。
        # ⚠️ 这份 index.html 里的资源必须是**绝对路径**：它还挂在 /static/investigation-dist/ 下，
        # 相对路径在这条干净 URL 下会去找 /framework/*.css（404、整页无样式且不报错）。
        ("/investigation", "investigation-dist/index.html"),
        ("/docs",        "docs.html",  {"Cache-Control": "no-cache, no-store, must-revalidate"}),
    ]
    for _p in _PAGES:
        _path, _file = _p[0], _p[1]
        _headers = _p[2] if len(_p) > 2 else None

        async def _page(_file=_file, _headers=_headers):
            content = (static_dir / _file).read_text()
            content = content.replace(_CACHE_VER_PLACEHOLDER, _cache_version())
            content = content.replace("{{UPLOAD_MAX_BATCH}}", str(settings.upload_max_batch))
            # 所有模板页统一禁用缓存：/board 等不以 .html 结尾，走不到下方中间件的 html 分支，
            # 缺 Cache-Control 会被浏览器启发式缓存，前端改动后用户看不到新页面（分享按钮等）。
            h = dict(_headers or {})
            h.setdefault("Cache-Control", "no-cache, no-store, must-revalidate")
            return Response(content=content, media_type="text/html", headers=h)

        app.get(_path, include_in_schema=False)(_page)

    @app.get("/alerts", include_in_schema=False)
    @app.get("/cost", include_in_schema=False)
    async def cost_legacy_redirect():
        """成本管理的**两代老地址**一并跳去它今天真正所在的地方。

        历史沿革：`/alerts`（v0.90 的第 4 个 SPA 顶层页）→ v0.97 正名为 `/cost` →
        其后连页带 SPA 并进用户中心，成为「我的消耗」正下方那个并列 tab
        `?tab=cost-models`（`cost-dist/` 与 `frontend-alerts/` 已删）。

        两代地址都留着跳转：历史书签、爬虫与提取侧栏里那条早已删掉的锚点，
        以及门户左栏那个刚摘掉的入口，都不至于落到 404。
        ⚠️ `/cost` 的页面路由已随 `cost-dist/` 删除，**这条跳转是它唯一的出口** ——
        看着像「多余的兼容层」，其实是当前唯一的对外地址。
        ⚠️ 用 307（而非 308）保方法语义，与 SSO 那条的既有口径一致。
        """
        return RedirectResponse(url="/user?tab=cost-models", status_code=307)

    @app.get("/spaces", include_in_schema=False)
    async def spaces_legacy_redirect():
        """老「空间管理」独立页（`spaces.html`）的地址。

        2026-11-08 用户拍板：它**全站没有任何入口链接**（真正的写侧界面是
        `/user?tab=spaces`），而「代码执行 / 并行子智能体」两列当时加在了这个孤儿页上
        ⇒ 看起来"功能有了"，实际谁也点不进去。两列已搬进 `/user` 的空间管理 tab，
        `spaces.html` 已删除。

        ⚠️ 这条 307 是旧书签的唯一出口，⛔ 别顺手清掉（与 `/alerts` `/cost` 同一条口径）。
        """
        return RedirectResponse(url="/user?tab=spaces", status_code=307)

    @app.get("/share/{sid}", include_in_schema=False)
    async def share_page(sid: str):
        """分享页面（与其它页面一致替换 CACHE_VER，避免图标资源缓存永不失效）。"""
        content = (static_dir / "share.html").read_text()
        content = content.replace(_CACHE_VER_PLACEHOLDER, _cache_version())
        return Response(content=content, media_type="text/html")

    @app.get("/fs/{sid}", include_in_schema=False)
    async def file_share_page(sid: str):
        """🆕 2026-11-07 **文件分享页**（匿名只读）。

        只回一个静态壳：sid 由前端从地址栏取，再去 `/api/v1/file-shares/{sid}`
        拿元数据与字节。⛔ 服务端**不在这里**判过期 / 判存在 —— 壳与数据分开，
        过期时前端能显示一句"链接已失效"，而不是一个 404 页。
        """
        content = (static_dir / "fileshare.html").read_text()
        content = content.replace(_CACHE_VER_PLACEHOLDER, _cache_version())
        return Response(content=content, media_type="text/html")


def _init_wizard():
    """交互式配置向导 ── 生成 .env 文件。"""
    from pathlib import Path
    env_path = Path(".env")

    print("")
    print("  🐙 OctoEver 初始化向导")
    print("  ───────────────────")
    print("")

    import getpass
    # LLM
    provider = input("  LLM Provider [openai]: ").strip() or "openai"
    api_key = getpass.getpass("  API Key: ").strip()
    base_url = input("  Base URL (空=默认): ").strip()
    model = input("  Model [deepseek-chat]: ").strip() or "deepseek-chat"

    # DB
    print("")
    db_type = input("  数据库类型 [sqlite]: ").strip() or "sqlite"
    if db_type == "sqlite":
        db_url = "sqlite:///./data/dev.db"
    else:
        host = input("  主机 [localhost]: ").strip() or "localhost"
        port = input("  端口: ").strip()
        user = input("  用户名: ").strip()
        pwd = getpass.getpass("  密码: ").strip()
        db_name = input("  数据库名: ").strip()
        driver = {"mysql":"+pymysql","postgresql":"+psycopg2","oracle":"+oracledb","mssql":"+pyodbc"}.get(db_type,"")
        auth = f"{user}:{pwd}@" if user else ""
        port_s = f":{port}" if port else ""
        db_url = f"{db_type}{driver}://{auth}{host}{port_s}/{db_name}"

    # Embedding
    emb = input("  Embedding [local]: ").strip() or "local"

    # Write
    lines = [
        f"LLM_PROVIDER={provider}",
        f"OPENAI_API_KEY={api_key}",
        f"SQL_GEN_MODEL={model}",
        f"DATABASE_URL={db_url}",
        f"EMBEDDING_PROVIDER={emb}",
    ]
    if base_url:
        lines.insert(2, f"OPENAI_BASE_URL={base_url}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("")
    print(f"  ✅ 配置已保存到 {env_path}")
    print(f"  🚀 运行 OctoEver 启动服务")
    print("")


# ---- CLI 入口 ----
def main():
    """OctoEver 命令行入口"""
    import sys
    if "--version" in sys.argv or "-V" in sys.argv:
        from . import __version__ as _ver
        print(f"OctoEver v{_ver}")
        return
    if len(sys.argv) > 1 and sys.argv[1] == "init":
        _init_wizard()
        return
    if "--help" in sys.argv or "-h" in sys.argv:
        print("OctoEver — 自然语言查询数据库")
        print("")
        print("用法:  octoever [选项]")
        print("")
        print("选项:")
        print("  --version, -V    显示版本号")
        print("  --help, -h       显示帮助")
        print("  --host HOST       绑定地址 (默认 0.0.0.0)")
        print("  --port PORT       监听端口 (默认 8000)")
        print("")
        print("启动后访问 http://localhost:8000")
        print("  octoever init       交互式初始化配置")
        print("默认账号: admin（首次登录需修改密码）")
        return

    import uvicorn
    host = sys.argv[sys.argv.index("--host") + 1] if "--host" in sys.argv else settings.api_host
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else settings.api_port

    # 启动前自动释放被占用的端口
    import subprocess, os as _os, signal as _signal
    try:
        result = subprocess.run(["lsof", "-ti", f":{port}"], capture_output=True, text=True)
        for pid_str in result.stdout.strip().split("\n"):
            if pid_str and pid_str != str(_os.getpid()):
                try:
                    _os.kill(int(pid_str), _signal.SIGKILL)
                    logger.info(f"🔪 已清理端口 {port} 上的旧进程 PID={pid_str}")
                except Exception as e:
                    logger.warning(f"端口清理失败 (PID={pid_str}): {e}")
        import time as _time; _time.sleep(0.5)
    except Exception as e:
        logger.warning(f"端口扫描失败（非致命）: {e}")

    # uvicorn GET/POST 200 访问日志静音
    for _name in ("uvicorn.access", "uvicorn", "uvicorn.error"):
        _l = logging.getLogger(_name)
        _l.setLevel(logging.WARNING)
        _l.handlers = []

    # openai SDK / httpx 客户端告警可见（限流、5xx、连接错误，便于定位 LLM 耗时）
    for _name in ("openai", "httpx"):
        logging.getLogger(_name).setLevel(logging.WARNING)

    uvicorn.run(
        "octoever.main:app",
        host=host,
        port=port,
        reload=False,
        log_level="warning",
        access_log=False,
        # 反向代理部署：仅当在 .env 显式配置 FORWARDED_ALLOW_IPS=代理IP 时才信任
        # Nginx 转发的 X-Forwarded-Proto / X-Forwarded-For（用于生成正确的 https 邀请链接）。
        # 默认不信任任何 X-Forwarded-*：直连/内网部署下客户端伪造 XFF 无法绕过每 IP 限流，
        # request.client 保持真实对端 IP（此前 forwarded_allow_ips="*" 会被任意客户端伪造）。
        proxy_headers=bool(settings.forwarded_allow_ips),
        forwarded_allow_ips=settings.forwarded_allow_ips or "127.0.0.1",
    )


if __name__ == "__main__":
    main()
