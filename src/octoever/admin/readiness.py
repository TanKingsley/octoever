"""生产就绪度检查（B2 出厂配置引导）——供超管控制台「生产就绪度」横幅消费。

出厂即裸奔的信任问题逐项探测（部署新环境时最常漏掉的三类）：
  1. backup          自动备份未开启 —— backup_enabled 出厂默认 False，进程内备份循环被 gate
     （开着也可能空转：MySQL 而本机无 `mysqldump` ⇒ `backup_dump_client` 那一项）
  2. alert_channels  无「已启用且可用」的告警渠道 —— 渠道出厂空/未启用，任务失败/巡检/成本告警全静默
  3. alertmanager    deploy/monitoring/alertmanager.yml 的编排告警 receiver 仍是 <占位> 未替换

约定：
  - 每项独立 try 包裹：单检查不可达（如渠道库暂连不上、deploy 目录未打进镜像）只跳过该项，
    不让整个就绪度探测因局部失败而 500；
  - 返回项结构固定 {key, level, title, detail, action, href}，前端横幅直读渲染。
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from ..alerts.store import get_alert_store
from ..config import settings
from ..utils.tenant_store import get_tenant_store

logger = logging.getLogger(__name__)


def _alertmanager_path() -> Path:
    """编排告警配置路径（容器里若没打进 deploy/ 则 exists=False → 检查跳过）。"""
    return Path(settings.project_root) / "deploy" / "monitoring" / "alertmanager.yml"


def _channel_usable(channel) -> bool:
    """渠道「已启用且填了可用配置」——对齐 senders 的发送前置判断（url/smtp 等缺一即发不出）。"""
    if not getattr(channel, "enabled", False):
        return False
    cfg = getattr(channel, "config", None) or {}
    t = getattr(channel, "type", "") or ""
    if t in ("wecom", "feishu"):
        return bool((cfg or {}).get("webhook_url"))
    if t == "email":
        return bool((cfg or {}).get("smtp_host"))  # SMTP env 会由 _sync_email_from_config 灌进 email 渠道
    if t == "webhook":
        return bool((cfg or {}).get("url"))
    if t == "sms":
        return bool(cfg)  # 短信参数键多且可自定义，有任一配置即视为已填
    return True


def _uses_mysql() -> bool:
    """任一库是 MySQL ⇒ 备份必须靠 `mysqldump`（SQLite 走 `.backup` API，不需要外部命令）。"""
    try:
        from sqlalchemy.engine import make_url  # 局部 import：本模块其余检查都用不到
        return any(make_url(u).get_backend_name() == "mysql"
                   for u in (settings.meta_database_url, settings.database_url)
                   if u and str(u).strip())
    except Exception:  # noqa: BLE001 —— 解析不了就别报这一项（⛔ 不用"疑似"吓人）
        return False


def _drill_overdue(days: int = 35) -> bool:
    """最近一次**通过**的恢复演练是否已过期（标记由 `scripts/restore_drill.py` 落）。

    🔴 为什么要有这一条：备份链路的所有"绿"都只证明写出去过。没演练过的备份是一个假设，
    而假设在下一次真实故障里才被检验 —— 那时已经晚了。判据用**标记文件**而不是日志：
    日志里"跑过一次"与"跑通过一次"分不开（脚本失败也会留下日志）。
    """
    try:
        bd = Path(settings.backup_dir or "./backup")
        if not bd.is_absolute():
            bd = Path(settings.project_root) / bd
        mark = bd / ".last_drill"
        if not mark.exists():
            return True
        from datetime import datetime, timedelta
        last = datetime.fromisoformat(mark.read_text().strip())
        return datetime.now() - last > timedelta(days=days)
    except Exception:  # noqa: BLE001 —— 判不出来就别报（⛔ 不用"疑似"吓人）
        return False


def _check_backup() -> dict | None:
    if settings.backup_enabled:
        # 🔴 开着也可能**什么都没备下来**（P0-2）：`background.run_backup` 在**本容器内**
        # 起子进程，MySQL 那两支靠 `shutil.which("mysqldump")`。镜像里没有它时，
        # `_dump_db` 只打一行 ⚠️ 就返回 None，修复前的 `backup()` 仍返回 0
        # ⇒ 每天"备份完成"，产物里只有 data/ tar。这条检查就是那个缺口唯一的用户侧入口。
        if _uses_mysql() and shutil.which("mysqldump") is None:
            return {
                "key": "backup_dump_client",
                "level": "critical",
                "title": "备份开着，但导出数据库的工具不在",
                "detail": "当前库是 MySQL，而本机没有 `mysqldump`：每日备份只会打包 data/，"
                          "**两个数据库一个字节都不会进去**（备份日志里是一行 ⚠️，退出码现在是非 0）。"
                          "容器部署请用出厂镜像（Dockerfile 已装 default-mysql-client）；"
                          "裸机请装 mysql-client / mariadb-client。",
                "action": "装 mysql-client（或 mariadb-client），然后手工跑一次 backup.py 确认三件产物都在",
                "href": "",
            }
        if _drill_overdue():
            return {
                "key": "backup_drill",
                "level": "warn",
                "title": "备份最近没有演练过",
                "detail": "备份每天都在写，但**从未（或很久没有）真恢复过一次**。"
                          "备份成功只证明写出去过；能否恢复，只有演练能回答。",
                "action": "跑一次 python scripts/restore_drill.py --force（一次性库，不碰生产），"
                          "建议每月一次",
                "href": "",
            }
        return None
    return {
        "key": "backup",
        "level": "warn",
        "title": "自动备份未开启",
        "detail": "出厂默认关闭（BACKUP_ENABLED=false）。自动备份是进程内每日循环、由该开关 gate，"
                  "关着 = 无任何自动备份，数据与产物只靠运维手工兜底。",
        "action": "在 .env 设 BACKUP_ENABLED=true，并按需调 BACKUP_DIR / BACKUP_KEEP_DAYS / BACKUP_HOUR",
        "href": "",
    }


def _check_alert_channels() -> dict | None:
    """任一空间有「已启用且可用」渠道即算就绪；都空 → 告警全静默缺口。"""
    try:
        tenants = [t.id for t in get_tenant_store().list_all()]
    except Exception:  # noqa: BLE001 租户列表暂不可达 → 退化为只检查 default 空间
        tenants = []
    if not tenants:
        tenants = ["default"]
    for tid in tenants:
        try:
            channels = get_alert_store(tid).list_channels()
        except Exception:  # noqa: BLE001 单空间渠道库暂不可达 → 跳过，不算已配置
            logger.debug("就绪度检查跳过 %s 空间告警渠道（store 不可达）", tid)
            continue
        if any(_channel_usable(c) for c in channels):
            return None
    return {
        "key": "alert_channels",
        "level": "warn",
        "title": "告警渠道未启用",
        "detail": "告警渠道出厂为空且未启用——任务失败、巡检异常、成本告警等全部静默，"
                  "出问题只能靠人盯页面。",
        "action": "到「系统配置 → 告警渠道」启用至少一个渠道并点测试验证送达",
        # v0.93：租户级渠道从门户左栏图标搬进「系统配置」；v0.93.2 起它是该弹窗的**第 4 个 tab**
        # （原「快捷键」那一格）。`?open=alert-channels` 仍是它唯一的直达深链 —— 深链的语义没变，
        # 仍是「开系统配置并落到告警渠道这一屏」，只是弹窗从独立入口换成了 tab。
        # 旧地址 /alerts 早已指不到本项：v0.93 租户级渠道搬进「系统配置」、v0.94 个人渠道搬去
        # /user，v0.96 起 /alerts 只剩成本管理（告警通知并回了爬虫 / 提取各自的模块子页）。
        # （v0.90 的 /extraction?sys=alerts 失效更早——会静默落到「审核管理」。）
        "href": "/?open=alert-channels",
    }


def _check_alertmanager() -> dict | None:
    try:
        p = _alertmanager_path()
        if not p.exists():
            return None  # deploy/ 未打进运行目录 → 无法探测，不误报
        text = p.read_text(encoding="utf-8", errors="ignore")
    except Exception:  # noqa: BLE001 配置读取失败（编码/权限/IO）→ 无法探测不误报
        return None
    markers = ("<占位", "<KEY>", "<SECRET>", "<alertmanager@", "<团队")
    if not any(m in text for m in markers):
        return None
    return {
        "key": "alertmanager_receiver",
        "level": "warn",
        "title": "编排告警 receiver 仍是占位",
        "detail": "deploy/monitoring/alertmanager.yml 仍含未替换的 <占位>，容器编排层的告警"
                  "（部署/健康检查/自动拉起）实际不会送达任何团队。",
        "action": "部署前替换该文件中的 <占位> 为真实企微/飞书聚合 webhook 或发件邮箱",
        "href": "",
    }


def _check_deploy() -> dict | None:
    """部署三键不自洽（P0-6）—— 判据与启动日志**共用一份** `utils/deploy_consistency.py`。

    三种故障的共同点是**不报错**：邀请链接变 http、外部工具全 421、测试旁路开着。
    启动日志只在那一次启动里能看到（滚动之后没人翻），横幅是它们唯一常驻的出口。
    """
    try:
        from ..utils.deploy_consistency import check as _deploy_check
        issues = _deploy_check(settings.cors_origins, settings.forwarded_allow_ips,
                               settings.mcp_allowed_hosts, settings.test_auth_bypass)
    except Exception:  # noqa: BLE001 —— 自检异常不该让整份就绪度 500
        return None
    if not issues:
        return None
    return {
        "key": "deploy_consistency",
        "level": "critical" if any(i["level"] == "critical" for i in issues) else "warn",
        "title": f"部署配置不自洽（{len(issues)} 项）",
        "detail": " ".join(i["text"] for i in issues),
        "action": "按 docs/deploy.md「域名 / 访问来源」一节逐条补齐，改完重启服务",
        "href": "",
    }


def _enabled_stdio_servers() -> list[str]:
    """已启用的 stdio 外部服务 id。

    单独成函数只为让用例打桩（就绪度是纯函数式检查，⛔ 不该为了它去连真库）。
    `load_config` 自己吞异常并归一到「未启用」⇒ 读不出来时这里是空表。
    """
    from ..mcp_ext import config_store as _cs

    cfg = _cs.load_config(decrypt=False)
    return [s["id"] for s in (cfg.get("servers") or [])
            if s.get("transport") == "stdio" and s.get("enabled") is True]


def _check_stdio_egress() -> dict | None:
    """stdio 外部工具的子进程**出站没有平台闸门**（P1-11）。

    `mcp_ext/loader.py::_url_gate` 对 stdio 整条跳过 —— 那道闸门回答的是「**我们**
    能不能拨这个地址」，而子进程**自己**发起的连接它看不见。现有控制各管一段：
    环境变量裁剪（看不到平台密钥）· 解释器白名单（`config.py` 自己写明「**不是安全
    边界**：npx/python 本身就是任意代码启动器」）· 入参 `url_fields` pre_check（管
    模型给的参数指向哪里）—— **都不限制出站**。

    ⇒ 一个第三方 MCP 包（含它依赖里带进来的包）可以直连内网、云元数据地址。
    平台侧没有笼统的修法，只能部署侧限制容器出站。

    ⚠️ 只在**风险真的有对象**时报警（存在已启用的 stdio 服务）：总闸出厂默认开，
    无条件报会让横幅永远亮着、变成装饰 —— 那比不报更糟（本仓最忌讳"狼来了"）。
    """
    try:
        if not settings.mcp_ext_stdio_enabled:
            return None
        ids = _enabled_stdio_servers()
    except Exception:  # noqa: BLE001 —— 与其余检查同一条纪律：单检查失败不误报、不 500
        return None
    if not ids:
        return None
    shown = "、".join(ids[:5]) + ("…" if len(ids) > 5 else "")
    return {
        "key": "stdio_egress_gap",
        "level": "warn",
        "title": f"stdio 外部工具没有出站闸门（{len(ids)} 个已启用）",
        "detail": f"这些服务在平台服务器上起子进程（{shown}），子进程自己发起的网络连接"
                  "不经过平台的内网白名单；解释器白名单只防手滑、不是安全边界。"
                  "带上网关/代理白名单或宿主侧出站限制前，请确认你信任这些包及其依赖。",
        "action": "不用 stdio ⇒ .env 设 MCP_EXT_STDIO_ENABLED=false 并 docker compose up -d；"
                  "要用 ⇒ 在宿主侧限制容器出站（DOCKER-USER / 白名单代理），"
                  "见 docs/server-upgrade-runbook.md §2.7",
        "href": "",
    }


def readiness_items() -> list[dict]:
    """汇总全部缺口项（无缺口 → []，横幅据此隐藏）。"""
    items: list[dict] = []
    for check in (_check_backup, _check_alert_channels, _check_alertmanager, _check_deploy,
                  _check_stdio_egress):
        try:
            item = check()
        except Exception:  # noqa: BLE001 单检查异常 → 跳过该项，不让横幅误报 500
            item = None
        if item:
            items.append(item)
    return items
