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
from fastapi.responses import FileResponse

from .api.routes import router, shutdown_resources
from .config import settings
from .middleware import RateLimitMiddleware
from .middleware.tenant import TenantMiddleware

# ---- Logging ----
from .utils.log_setup import setup_logging
setup_logging(settings.log_format, str(Path(settings.project_root) / "data" / "logs"))

logger = logging.getLogger(__name__)


# ---- Lifespan ----

@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理：启动初始化 + 关闭清理。"""
    # === Startup ===
    from .config_validator import validate_config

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
    logger.info(f"   Docs:   http://{settings.api_host}:{settings.api_port}/docs")

    # JWT 密钥安全检查
    import os as _os
    if settings.jwt_secret == "octoever-dev-secret-change-in-production":
        logger.critical("❌ JWT_SECRET 仍为默认开发密钥，服务拒绝启动。请通过环境变量 JWT_SECRET 设置密钥。")
        logger.critical("   生成方式: python3 -c \"import secrets; print(secrets.token_hex(32))\"")
        import sys as _sys
        _sys.exit(1)

    # 配置校验
    validation = validate_config()
    if not validation.ok:
        logger.warning("⚠️  配置校验未通过，部分功能可能不可用。请检查上述错误。")

    # 用户数据迁移（幂等 — 补齐 v0.12 新增字段）
    try:
        from octoever.auth.migrate import migrate_all_tenants
        results = migrate_all_tenants()
        if results:
            logger.info(f"✅ 用户数据迁移完成: {results}")
    except Exception as e:
        logger.warning(f"⚠️  用户数据迁移失败（非致命）: {e}")

    # 后台预热嵌入模型（不阻塞启动，最多重试 3 次）
    if settings.embedding_provider == "local":
        async def _warmup():
            import asyncio as _asyncio2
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
                        await _asyncio2.sleep(wait)
                    else:
                        logger.warning(f"⚠️  模型预热最终失败 (attempt {attempt}/3): {e}")
        import asyncio as _asyncio
        _asyncio.create_task(_warmup())

    # 后台邮件定时推送
    import asyncio as _asyncio3, time as _time
    _stop_scheduler = False

    async def _email_scheduler():
        logger.info("📧 邮件调度器已启动 (每60s检查一次)")
        while not _stop_scheduler:
            await _asyncio3.sleep(60)  # 每分钟检查一次
            try:
                from octoever.utils.email_scheduler import get_email_scheduler
                sched = get_email_scheduler()
                cfg = sched.get_config()
                if not cfg.get("enabled"):
                    continue
                if not cfg.get("to") or "@" not in str(cfg.get("to","")):
                    logger.warning(f"📧 邮件调度: 收件人未配置或格式无效 (to={cfg.get('to','')})")
                    continue
                now = _time.localtime()
                if not (now.tm_hour == cfg.get("hour", 9) and now.tm_min == cfg.get("minute", 0)):
                    continue
                period = cfg.get("period", "daily")
                should_send = False
                if period == "daily":
                    should_send = True
                elif period == "weekly":
                    should_send = now.tm_wday in cfg.get("weekdays", [0,1,2,3,4])
                elif period == "monthly":
                    should_send = now.tm_mday == cfg.get("monthday", 1)
                if not should_send: continue
                logger.info(f"📧 邮件触发: {now.tm_hour:02d}:{now.tm_min:02d} 周期={period}")
                import json as _json
                last_key = f"{now.tm_yday}_{now.tm_hour}"
                last_path = settings.project_root / "data" / "default" / ".last_email"
                try: last = _json.loads(last_path.read_text()) if last_path.exists() else {}
                except: last = {}
                if last.get("key") == last_key: continue
                last["key"] = last_key
                last_path.parent.mkdir(parents=True, exist_ok=True)
                last_path.write_text(_json.dumps(last))
                logger.info(f"📧 定时推送触发: {cfg.get('subject')}")
                sched.send_daily_report()
            except Exception as e:
                logger.warning(f"邮件调度异常: {e}")

    _asyncio.create_task(_email_scheduler())

    # 智能提取定时调度器
    try:
        from octoever.extraction.scheduler import get_extraction_scheduler
        _extraction_scheduler = get_extraction_scheduler()
        _asyncio.create_task(_extraction_scheduler.start())
        logger.info("   Sched:  智能提取定时调度器已启动")
    except Exception as e:
        logger.warning(f"   Sched:  智能提取调度器启动失败（非致命）: {e}")

    # 启动任务调度引擎（优先级队列+限流）
    try:
        from octoever.schedule.engine import get_schedule_engine
        from octoever.extraction.engine import get_extraction_engine
        sched_engine = await get_schedule_engine()
        ext_engine = get_extraction_engine()
        sched_engine.set_executor(lambda tid: ext_engine.run_task(tid))
        sched_engine.start()
        logger.info(f"   Sched:  任务调度引擎已启动（最大并发={settings.max_concurrent_tasks or '不限'}）")
    except Exception as e:
        logger.warning(f"   Sched:  任务调度引擎启动失败（非致命）: {e}")

    # 后台文件清理（每天一次，删除 7 天前的文件）
    import asyncio as _asyncio4
    _stop_file_cleanup = False

    async def _file_cleanup():
        await _asyncio4.sleep(30)  # 启动后等 30 秒
        while not _stop_file_cleanup:
            try:
                from pathlib import Path
                from octoever.config import settings
                files_dir = Path(settings.project_root) / "data" / "default" / "files"
                if files_dir.exists():
                    cutoff = _time.time() - 7 * 86400
                    removed = 0
                    for fp in files_dir.iterdir():
                        if fp.is_file() and fp.stat().st_mtime < cutoff:
                            fp.unlink()
                            removed += 1
                    if removed > 0:
                        logger.info(f"🗑️  文件清理: 删除 {removed} 个过期文件（>7天）")
            except Exception as e:
                logger.warning(f"文件清理异常: {e}")
            await _asyncio4.sleep(86400)  # 每天一次

    _asyncio4.create_task(_file_cleanup())
    logger.info("   Clean:  文件定期清理已启动（7天过期，每天清理）")

    # 成本巡检（间隔/日志频率见 .env: COST_PATROL_INTERVAL_SECONDS / COST_PATROL_LOG_INTERVAL_SECONDS）
    import asyncio as _asyncio5
    _stop_cost_patrol = False
    _last_patrol_log_time = 0.0  # 上次打印巡检日志的时间戳

    async def _cost_patrol():
        nonlocal _last_patrol_log_time
        _patrol_interval = settings.cost_patrol_interval_seconds
        _log_interval = settings.cost_patrol_log_interval_seconds
        await _asyncio5.sleep(60)
        while not _stop_cost_patrol:
            try:
                from octoever.cost.store import get_cost_store
                import time as _t
                store = get_cost_store()
                store.get_stats()  # 刷新提取侧统计（近30天）

                # 按周期计算每个模型的预算使用率
                now = _t.time()
                today_start = _t.strftime("%Y-%m-%d")
                month_start = _t.strftime("%Y-%m-01")
                # 本周一 00:00
                wd = _t.localtime().tm_wday
                week_start_dt = _t.localtime(_t.time() - wd * 86400)
                week_start = _t.strftime("%Y-%m-%d", week_start_dt)
                all_records = store._records if store._records else []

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

                    # 每小时打印一次巡检日志，避免刷屏
                    if _log_interval <= 0 or now - _last_patrol_log_time >= _log_interval:
                        logger.info(f"[成本巡检] {m.identifier}: {pct:.1f}% (¥{period_cost:.2f}/¥{budget:.2f}) period={m.budget_period} warn={m.warn_enabled} ch={m.warn_channels}")

                    # 限额管控：block/throttle/fallback 的执行不依赖通知渠道
                    if m.limit_enabled and pct >= _get_threshold_val(m.limit_type, m.limit_value, budget):
                        if m.limit_action == "block":
                            store.update_model(m.identifier, {"enabled": False, "blocked_reason": "budget_exceeded", "blocked_at": _t.strftime("%Y-%m-%d %H:%M:%S")})
                            logger.info(f"[成本巡检] {m.identifier}: 预算超限，自动暂停模型")
                        if m.limit_channels:
                            _send_cost_alert(m, "limit", period_cost, budget, pct, None)
                    elif m.warn_enabled and m.warn_channels and pct >= _get_threshold_val(m.warn_type, m.warn_value, budget):
                        _send_cost_alert(m, "warn", period_cost, budget, pct, None)
                # 本轮巡检结束后更新日志时间戳
                if _log_interval <= 0 or now - _last_patrol_log_time >= _log_interval:
                    _last_patrol_log_time = now
                store._save_models()
            except Exception as e:
                logger.warning(f"成本巡检异常: {e}")
            await _asyncio5.sleep(_patrol_interval)

    def _get_threshold_val(typ, val, budget):
        if typ == "percent":
            return val
        return (val / budget * 100) if budget > 0 else 0

    def _send_cost_alert(m, level, cost, budget, pct, alert_store):
        from octoever.alerts.senders import send_alert_to_channels
        channels = m.warn_channels if level == "warn" else m.limit_channels
        template = m.warn_template if level == "warn" else m.limit_template
        if not channels:
            return
        level_label = "预警" if level == "warn" else "限额"
        if not template:
            template = f"【模型成本提醒】\n模型 {m.name} 已达{level_label}线 {pct:.1f}%\n当前花费 ¥{cost:.2f}，预算上限 ¥{budget:.2f}"
        else:
            template = template.replace("{{name}}", m.name).replace("{{pct}}", f"{pct:.1f}").replace("{{cost}}", f"¥{cost:.2f}").replace("{{limit}}", f"¥{budget:.2f}").replace("{{budget}}", f"¥{budget:.2f}").replace("{{action}}", m.limit_action)
        try:
            if alert_store is None:
                from octoever.alerts.store import get_alert_store
                alert_store = get_alert_store()
            import asyncio
            asyncio.create_task(send_alert_to_channels(channels, alert_store, template))
            logger.info(f"💰 成本{level_label}: {m.name} {pct:.1f}% (¥{cost:.2f}/¥{budget:.2f}) → {channels}")
        except Exception as e:
            logger.warning(f"成本{level_label}发送失败: {m.name}, {e}")

    _asyncio5.create_task(_cost_patrol())
    logger.info(f"   Cost:  成本巡检已启动（每{settings.cost_patrol_interval_seconds}秒检查，日志间隔{settings.cost_patrol_log_interval_seconds}秒")

    # 后台批量刷盘（每 30 秒）
    import asyncio as _a6
    async def _cost_flush():
        await _a6.sleep(60)
        while not _stop_cost_patrol:
            try:
                from octoever.cost.store import get_cost_store, _get_nl2sql_store
                get_cost_store().flush_records()
                _get_nl2sql_store().flush()
            except Exception:
                pass
            await _a6.sleep(30)
    _a6.create_task(_cost_flush())
    logger.info("   Cost:  成本批量刷盘已启动（每30秒）")

    yield  # <-- 应用运行期间

    # === Shutdown ===
    _stop_scheduler = True
    _stop_file_cleanup = True
    _stop_cost_patrol = True
    # 停止智能提取调度器
    try:
        await _extraction_scheduler.stop()
    except Exception:
        pass
    logger.info("🛑 OctoEver 服务关闭中...")
    shutdown_resources()


# ---- App ----

app = FastAPI(
    title="NL2SQL",
    description="Natural Language to SQL — 自然语言查询数据库",
    version="0.11.12",
    lifespan=lifespan,
)

# 静态资源禁用缓存（开发阶段，js/css 修改后立即生效）
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest
class NoCacheStaticMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: StarletteRequest, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.endswith('.html'):
            response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return response
app.add_middleware(NoCacheStaticMiddleware)

# Tenant 鉴权（JWT 验证 + 多租户上下文注入）
app.add_middleware(TenantMiddleware)
logger.info("   Auth:   JWT 多租户鉴权已启用")

if settings.rate_limit_per_minute > 0:
    app.add_middleware(RateLimitMiddleware, max_per_minute=settings.rate_limit_per_minute)
    logger.info(f"   Rate:   {settings.rate_limit_per_minute} req/min 每 IP")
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

app.include_router(router)
from .admin import admin_router
app.include_router(admin_router)

# ---- Prometheus 指标 ----
try:
    from prometheus_fastapi_instrumentator import Instrumentator
    Instrumentator().instrument(app).expose(app)
    logger.info("   Metrics: 已启用 (/metrics)")
except Exception as e:
    logger.warning(f"   Metrics: 跳过 ({e})")

# ---- 静态文件（前端页面） ----

static_dir = Path(__file__).parent / "static"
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

    @app.get("/login", include_in_schema=False)
    async def login_page():
        return FileResponse(str(static_dir / "login.html"))

    @app.get("/user", include_in_schema=False)
    async def user_page():
        return FileResponse(str(static_dir / "user.html"))

    @app.get("/", include_in_schema=False)
    async def root():
        """首页 → 工作台。"""
        return FileResponse(str(static_dir / "index.html"), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})

    @app.get("/dashboard", include_in_schema=False)
    async def dashboard():
        """监控大盘。"""
        return FileResponse(str(static_dir / "dashboard.html"))

    @app.get("/board", include_in_schema=False)
    async def board():
        """业务看板。"""
        return FileResponse(str(static_dir / "board.html"))

    @app.get("/share/{sid}", include_in_schema=False)
    async def share_page(sid: str):
        """分享页面。"""
        return FileResponse(str(static_dir / "share.html"))

    @app.get("/extraction", include_in_schema=False)
    async def extraction_page():
        """智能提取。"""
        return FileResponse(str(static_dir / "extraction.html"))

    @app.get("/extraction-v2", include_in_schema=False)
    async def extraction_v2_page():
        """智能提取 Vite 版。"""
        return FileResponse(str(static_dir / "extraction-dist" / "index.html"))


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
        print("默认账号: admin / @staticpw110")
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

    uvicorn.run(
        "octoever.main:app",
        host=host,
        port=port,
        reload=False,
        log_level="warning",
        access_log=False,
    )


if __name__ == "__main__":
    main()
