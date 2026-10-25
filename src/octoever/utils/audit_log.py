"""
操作审计日志 —— MySQL meta 库存储（octoever_meta.audit_log），记录关键操作。

由 JSON 文件（data/<tenant_id>/audit_log.json）迁移而来：首次访问时自动把
存量 JSON 导入数据库，成功后把 JSON 改名备份（audit_log.json.migrated.bak）。
上限 audit_max_entries（默认 5000）条/租户，超限删除最旧记录。
"""

from __future__ import annotations

import contextvars
import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime as _dt
from datetime import timedelta as _timedelta
from pathlib import Path

from ..config import settings

logger = logging.getLogger(__name__)
MAX_ENTRIES = settings.audit_max_entries

# 当前请求所属空间（由 TenantMiddleware 注入，供审计记录使用）
_current_tenant: contextvars.ContextVar = contextvars.ContextVar("octoever_current_tenant", default=None)

# 当前请求使用的 API Key id（② P1，由 TenantMiddleware 注入；JWT/匿名请求为 None）
#
# 🔴 **为什么是 contextvar 而不是给 `audit()` 加个参数**：全仓有**几十处** `audit(...)`
# 调用点，其中大多数**手里没有 request**（后台任务、调度器、库函数）。加签名参数意味着
# 逐个改过去，而**漏改是静默的** —— 少一列，不报错，聚合时才发现少了一批数据。
# 走 contextvar 则「能拿到 request 的那一处」（中间件）写一次就全覆盖。
_current_api_key: contextvars.ContextVar[str | None] = contextvars.ContextVar("octoever_current_api_key", default=None)


def set_tenant_context(tenant_id: str | None) -> None:
    """设置当前请求的租户上下文（请求处理完由中间件重置为 None）。"""
    _current_tenant.set(tenant_id)


def current_tenant() -> str:
    """当前请求所属空间（无请求上下文时返回空串）。

    读侧出口 —— 成本记账也要用它来定归属（见 `cost/store.py::_resolve_owner`）。
    🔴 **空间只有这一个真值**：不要在成本侧另起一个租户 contextvar，
    否则「审计记的空间」与「成本记的空间」会在某个入口悄悄分叉。
    """
    return _current_tenant.get() or ""


def set_api_key_context(api_key_id: str | None) -> None:
    """设置当前请求的 API Key id（请求处理完由中间件重置为 None）。

    🔴 **必须在 `finally` 里重置** —— 但**理由不是**「下一个请求会继承」（实测过，
    不会）：anyio 给每个请求任务复制一份上下文，一个请求里 set 的值回不到下一个请求。
    真实风险是**同一个任务派生的子任务**：请求处理期间 `asyncio.create_task(...)`
    起的后台任务（如 `deliver_alert`）会**继承这一份上下文继续跑**，之后它写审计就会
    记上一个与它无关的 key id —— 错得静默，而且看着很合理。
    `_current_tenant` 早就是同一形状，这里对齐同一纪律。
    （判别用例：`tests/test_audit_api_key_column.py::test_dispatch_resets_key_contextvar`。）
    """
    _current_api_key.set(api_key_id)

# 旧英文 action → 新中文名（兼容历史数据）
LEGACY_MAP = {
    "login": "登录",
    "query": "查询",
    "config": "配置变更",
    "user_mgmt": "用户管理",
    "role_change": "角色变更",
    "password_change": "密码修改",
    "user_invite": "邀请用户",
    "session_revoke": "会话注销",
    "totp_enable": "启用二次验证",
    "totp_disable": "关闭二次验证",
    "email": "邮件配置",
    "execute": "SQL执行",
    "analyze": "轻量分析",
    "semantic": "语义层配置",
    "board": "看板管理",
    "favorite": "收藏管理",
    "share": "分享管理",
    "fewshot": "示例管理",
    "annotation": "标注管理",
    "feedback": "洞察反馈",
    "report": "报告导出",
}

# 操作类型（中文名）→ 板块（二级分类），未命中的归入「其他」
CATEGORY_MAP = {
    # 账号与权限
    "登录": "账号与权限", "密码修改": "账号与权限", "密码重置": "账号与权限",
    "会话注销": "账号与权限", "用户管理": "账号与权限", "角色变更": "账号与权限",
    "邀请用户": "账号与权限",
    # 对外集成凭据（API Key）—— 与「邀请用户」同族：都是给某个身份发一把长期凭据，
    # 所以归「账号与权限」而不是「系统配置」（对照 ① 的「修改租户能力」）。
    "创建API密钥": "账号与权限", "吊销API密钥": "账号与权限",
    # 数据查询
    "查询": "数据查询", "SQL执行": "数据查询", "轻量分析": "数据查询",
    # 智能调度（第 4 个模块）—— 2026-10-25 起**独立成板块**。
    # 原先寄在「数据查询」下，理由是"为一个 P0 动作改产品面不划算"；现在它已经有
    # 配置 / 提示词版本 / 会话 / 长期记忆 / 任务控制 / 效果评估六组动作，
    # 再挤在查询下面反而让「谁动了调度」筛不出来。
    # 🔴 同前：漏登记不报错，会静默落进「其他」。
    "智能调度": "智能调度",
    # P1-9：任务控制动作（暂停/终止/恢复/跳过等待/停下采集）与人工确认的批准/拒绝。
    "暂停智能调度任务": "智能调度", "终止智能调度任务": "智能调度",
    "恢复智能调度任务": "智能调度", "跳过等待继续智能调度任务": "智能调度",
    "终止智能调度正在等待的采集": "智能调度",
    "批准智能调度人工确认": "智能调度", "拒绝智能调度人工确认": "智能调度",
    # 2026-10-25 补齐：配置 / 提示词 / 会话 / 记忆 / 评估这几组此前全落「其他」。
    "修改智能调度配置": "智能调度", "修改智能调度提示词": "智能调度",
    "回滚智能调度提示词": "智能调度", "删除智能调度会话": "智能调度",
    "清空智能调度长期记忆": "智能调度", "删除效果评估回放": "智能调度",
    "报告导出": "数据查询", "洞察反馈": "数据查询",
    # 指标服务（批 1-4）—— 一次机器取数，仍归「数据查询」。
    "指标查询": "数据查询",
    # 智能提取
    "创建任务": "智能提取", "删除任务": "智能提取", "暂停任务": "智能提取",
    "继续任务": "智能提取", "取消任务": "智能提取", "任务运行": "智能提取",
    "创建任务链": "智能提取", "删除任务链": "智能提取", "暂停任务链": "智能提取",
    "继续任务链": "智能提取", "取消任务链": "智能提取", "任务链运行": "智能提取",
    "编辑链结果": "智能提取", "创建DAG策略": "智能提取", "删除DAG策略": "智能提取",
    "创建配置": "智能提取", "删除配置": "智能提取",
    "创建模型": "智能提取", "删除模型": "智能提取",
    "编辑结果": "智能提取", "落库": "智能提取", "落库(链)": "智能提取",
    # 数据资产
    "语义层配置": "数据资产", "看板管理": "数据资产", "收藏管理": "数据资产",
    "分享管理": "数据资产", "示例管理": "数据资产", "标注管理": "数据资产",
    # 系统配置
    "配置变更": "系统配置", "邮件配置": "系统配置",
    "更新邮件推送配置": "系统配置",
    # 按租户关模块（商业分层）—— 落在系统配置，不落「账号与权限」：
    # 它改的是产品能力面，不是某个账号的角色
    "修改租户能力": "系统配置",
    # 按租户开/关外部工具（⑤）—— 与上一条同族（同一次操作、同一张空间编辑表单）。
    # ⚠️ 漏了这一条**不会报错**：它会静默落进「其他」，于是这一笔
    # 「数据可以出平台」的记录在筛选「系统配置」时看不见（本文件的默认行为就是兜底到「其他」）。
    "修改租户外部工具开关": "系统配置",
    # 平台级外部工具配置面（⑤ `admin/mcp_ext_routes.py` 的两个动作）。
    # 🔴 同样漏了不报错 —— 而这两笔恰恰是"平台的数据可以发给谁"的唯一记录。
    "修改外部工具配置": "系统配置", "检测外部工具服务": "系统配置",
    # 🆕 局部写的两条（第六十二批：卡片内保存）。与上一条**同族但分动作** ——
    # 界面上每个卡片各有一颗保存按钮，写范围分三种：整份 / 只平台那两格 / 只一个服务。
    # 为什么要分而不是共用"修改外部工具配置"：这两种记录翻日志的人关心的**不是同一件事**
    # —— 「只动了总开关」是全局生效面（关一下全平台外部工具下线），
    # 「改了一个服务的地址/命令」是本机子进程与出网面。合成一条就分不出来了，
    # 而 `detail` 里那句话是**结果快照**，读不出"这次到底动了哪一格"。
    # 🔴 同前：漏进这里不报错，静默落「其他」，筛选「系统配置」时看不见。
    "修改外部工具平台开关": "系统配置", "修改外部服务配置": "系统配置",
    # 平台级能力包的**试跑**面（工作台步 5）。语义比上一条重：那是一次**真的出网调用**
    # （把数据发给了对方），是"平台的数据发给谁"的旁证。
    # 🔴 漏了同样不报错，静默落「其他」。
    # 🔄 **2026-10-01**：同族的「导出 / 导入外部能力包」两个分类项**随功能一起删掉了**
    #    （第三十七批 —— 服务级导出已经带着每个服务的 `skills`，那条通道整条撤下）。
    #    ⚠️ 历史库里那两笔**照样能查**：`category_for_action` 对认不得的 action 落
    #    「其他」，不会 KeyError；⛔ 别为了"历史好看"把它们加回来。
    "试跑外部能力包": "系统配置",
    # 🆕 服务级导出/导入（第七批）—— 与上一条同族，但**语义更重**：
    # 「导出」是整台设备的**连接结构**出境（地址、启动命令、工具开关、数据出境口径），
    # 「导入」是**平台上凭空多出一批服务**（其中 STDIO 那批的 `command` 会在本机起进程）。
    # 🔴 漏了同样不报错，静默落「其他」。
    "导出外部服务": "系统配置", "导入外部服务": "系统配置",
    # 审批管控
    "DML执行": "审批管控", "DML失败": "审批管控",
    "审批提交": "审批管控", "审批通过": "审批管控",
    "审批拒绝": "审批管控", "审批执行失败": "审批管控",
    # ── 2026-10-25 补齐：在此之前下列动作全部静默落「其他」 ──────────────
    # 数据资产：台账的人工写操作（资产同步会把相关血缘边标 stale，但不是独立动作）
    "更新数据资产": "数据资产", "同步数据资产": "数据资产",
    # 数据治理 —— RLS / 列级权限 / 字段标注 / 分级与脱敏。
    # 这些动作改的都是「一条 SQL 能看见什么」，与「数据资产」（目录/看板/收藏）
    # 不是同一语义层；独立成板块才能回答「最近谁动过可见性」。
    "行级权限": "数据治理", "行级权限配置": "数据治理",
    "列级权限配置": "数据治理", "修改字段标注": "数据治理",
    "导入字段标注": "数据治理",
    "修改脱敏规则": "数据治理", "设置数据分级": "数据治理",
    "修改分级展示策略": "数据治理",
    # NL2SQL 效果评估（什么算答对）同属治理。
    "采纳评估用例": "数据治理", "拒绝评估用例": "数据治理",
    "修改评估用例": "数据治理", "删除评估用例": "数据治理",
    "删除评估集": "数据治理", "运行效果评估": "数据治理",
    "抽验评估结果": "数据治理",
    # 数据采集 —— 采集引擎的全部写操作（约 55 个，此前一个都没登记）。
    "采集源创建": "数据采集", "采集源更新": "数据采集", "采集源删除": "数据采集",
    "采集源复制": "数据采集", "采集源立即抓取": "数据采集",
    "采集源提交审核": "数据采集", "采集源审批通过": "数据采集",
    "采集源审批拒绝": "数据采集",
    "采集源自动审批通过（审批流已关）": "数据采集",
    "采集源敏感字段编辑→重新审批": "数据采集",
    "采集源敏感编辑→自动审批通过（审批流已关）": "数据采集",
    "采集版本删除": "数据采集", "采集版本恢复": "数据采集",
    "数据源创建": "数据采集", "数据源更新": "数据采集",
    "数据源删除": "数据采集", "数据源批量导入": "数据采集",
    "站点分类改名": "数据采集", "站点顺序保存": "数据采集",
    "文件夹顺序保存": "数据采集", "站点访问风控更新": "数据采集",
    "恢复站点级反爬暂停": "数据采集", "站点档案归档导入": "数据采集",
    "入口链接添加": "数据采集", "入口链接更新": "数据采集",
    "入口链接删除": "数据采集", "入口链接批量导入": "数据采集",
    "导出入口链接": "数据采集", "导出站点台账": "数据采集",
    "解析模板创建": "数据采集", "解析模板更新": "数据采集",
    "解析模板删除": "数据采集", "解析模板删除被拒(被引用)": "数据采集",
    "解析模板复制": "数据采集",
    "内置模板全局更新": "数据采集", "内置模板全局隐藏": "数据采集",
    "内置模板删除被拒(被引用)": "数据采集",
    "切换自动审批开关": "数据采集", "切换闭环联动开关": "数据采集",
    "调整联动合批窗口": "数据采集",
    "接入下游提取任务": "数据采集", "解除下游提取任务": "数据采集",
    "重放联动回执": "数据采集", "重置增量基线": "数据采集",
    "导出任务结果": "数据采集", "批量删除任务记录": "数据采集",
    "暂停抓取任务": "数据采集", "手动终止抓取任务": "数据采集",
    "恢复反爬暂停源": "数据采集", "任务推送落库": "数据采集",
    "栏目词表保存": "数据采集", "栏目词表改名": "数据采集",
    # 告警与通知 —— 原先挂在「智能提取」下；但告警已经横跨采集（任务失败）/
    # 巡检（P3）/ 成本（预算）三个来源，不再是提取的私产。
    "创建告警规则": "告警与通知", "更新告警规则": "告警与通知",
    "删除告警规则": "告警与通知", "告警渠道配置": "告警与通知",
    "创建个人告警规则": "告警与通知", "更新个人告警规则": "告警与通知",
    "删除个人告警规则": "告警与通知", "个人告警渠道": "告警与通知",
    "新增规则模板": "告警与通知", "更新规则模板": "告警与通知",
    "删除规则模板": "告警与通知",
}

# 板块展示顺序（前端分组/筛选用；`static/user.html` 的 `categoryOrder` 必须同序）
CATEGORY_ORDER = [
    "账号与权限", "数据查询", "智能提取", "数据采集", "智能调度",
    "数据资产", "数据治理", "告警与通知", "系统配置", "审批管控", "其他",
]

#: 板块底色（**兜底**，不是唯一来源）。🔴 关键动作仍可单独配色（见 `action_types`
#: 里的局部 `colors` 表）；这里保证「新动作忘了登记颜色」时**不会渲染成统一灰** ——
#: 灰与「其他」同色，读起来像是分类失败。
CATEGORY_COLORS = {
    "账号与权限":   {"bg": "#fda4af", "fg": "#881337"},
    "数据查询":     {"bg": "#93c5fd", "fg": "#1e40af"},
    "智能提取":     {"bg": "#c4b5fd", "fg": "#5b21b6"},
    "数据采集":     {"bg": "#7dd3fc", "fg": "#075985"},
    "智能调度":     {"bg": "#a5b4fc", "fg": "#3730a3"},
    "数据资产":     {"bg": "#6ee7b7", "fg": "#065f46"},
    "数据治理":     {"bg": "#5eead4", "fg": "#115e59"},
    "告警与通知":   {"bg": "#fde68a", "fg": "#854d0e"},
    "系统配置":     {"bg": "#fdba74", "fg": "#9a3412"},
    "审批管控":     {"bg": "#f0abfc", "fg": "#86198f"},
    "其他":         {"bg": "#cbd5e1", "fg": "#334155"},
}

#: 分类不出来时的兜底（与「其他」同色；⛔ 别再用浅灰 —— 那正是"像加载失败"的那一档）。
_UNKNOWN_COLOR = {"bg": "#cbd5e1", "fg": "#334155"}


def category_for_action(action: str) -> str:
    """返回操作类型所属板块（兼容旧英文名，未命名归入「其他」）。"""
    name = LEGACY_MAP.get(action, action)
    return CATEGORY_MAP.get(name, "其他")


def color_for_action(action: str, overrides: dict | None = None) -> dict:
    """动作徽章颜色：**单动作色 > 板块底色 > 其他**。

    🔴 三级回落是这条函数存在的理由：颜色表原先是个纯手工字典，新功能上线后
    没同步就一律渲染成灰 —— 而同屏灰徽章既分不出动作、也分不出板块。
    `overrides` 是 `action_types()` 里那张逐动作表（保留"删除偏红 / 登录偏绿"这类
    语义配色），不是必须。
    """
    name = LEGACY_MAP.get(action, action)
    category = CATEGORY_MAP.get(name, "其他")
    return (overrides or {}).get(name) or CATEGORY_COLORS.get(category) or _UNKNOWN_COLOR


@dataclass
class AuditEntry:
    """一条审计日志。"""
    id: str
    timestamp: str
    user: str
    action: str       # query | config | semantic | user_mgmt | login
    detail: str       # 操作描述
    ip: str = ""
    tenant_id: str = ""  # 所属空间（租户）
    # 发起该操作的 API Key id（② P1）。空串 = JWT 浏览器用户 / 匿名 / 后台任务。
    # 有了它才能 SQL 聚合出「哪个集成方调了多少」—— key 名仍在 detail 里，那是给人看的。
    api_key_id: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class AuditLog:
    """线程安全的审计日志存储（MySQL octoever_meta.audit_log，最多 audit_max_entries 条/租户）。"""

    def __init__(self, tenant_id: str = "default"):
        self._tenant_id = tenant_id or "default"
        self._lock = threading.Lock()
        self._migrated = False

    def _migrate_json_once(self) -> None:
        """把旧 JSON 文件中的审计记录一次性导入 MySQL。

        幂等：跳过表中已存在的 id，只补缺失记录；迁移成功后才把 JSON 改名备份
        （audit_log.json.migrated.bak），失败则保留 JSON 待下次重启重试。
        """
        if self._migrated:
            return
        with self._lock:
            if self._migrated:
                return
            json_path = settings.project_root / "data" / self._tenant_id / "audit_log.json"
            if not json_path.exists():
                self._migrated = True
                return
            try:
                raw = json.loads(json_path.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning(f"审计日志 JSON 迁移读取失败，跳过: {e}")
                self._migrated = True
                return
            if raw:
                from ..models.base import get_meta_session
                from ..models.utilities import AuditLogEntry as AuditModel
                session = get_meta_session()
                migrated = 0
                success = False
                try:
                    existing_ids = {r[0] for r in session.query(AuditModel.id).filter(
                        AuditModel.tenant_id == self._tenant_id,
                    ).all()}
                    for e in raw:
                        eid = (e.get("id") or uuid.uuid4().hex[:8])[:8]
                        if eid in existing_ids:
                            continue
                        ts = e.get("timestamp") or ""
                        try:
                            ts_dt = _dt.strptime(ts, "%Y-%m-%d %H:%M:%S")
                        except (ValueError, TypeError):
                            ts_dt = None
                        session.add(AuditModel(
                            id=eid,
                            tenant_id=self._tenant_id,
                            timestamp=ts_dt,
                            user=(e.get("user") or "")[:64],
                            action=(e.get("action") or "")[:32],
                            detail=e.get("detail") or "",
                            ip=(e.get("ip") or "")[:45],
                        ))
                        migrated += 1
                    session.commit()
                    success = True
                    logger.info(f"审计日志 JSON 迁移: 导入 {migrated} 条，跳过 {len(raw) - migrated} 条已存在 (tenant={self._tenant_id})")
                except Exception as e:
                    session.rollback()
                    logger.warning(f"审计日志 JSON 迁移失败，保留 JSON 待重试: {e}")
                finally:
                    session.close()
                if success:
                    try:
                        json_path.rename(json_path.with_suffix(".json.migrated.bak"))
                    except OSError:
                        pass
            else:
                # 空文件也备份，避免每次启动重复检查
                try:
                    json_path.rename(json_path.with_suffix(".json.migrated.bak"))
                except OSError:
                    pass
            self._migrated = True

    @staticmethod
    def _orm_to_entry(row) -> AuditEntry:
        return AuditEntry(
            id=row.id,
            timestamp=row.timestamp.strftime("%Y-%m-%d %H:%M:%S") if row.timestamp else "",
            user=row.user or "",
            action=row.action or "",
            detail=row.detail or "",
            ip=row.ip or "",
            tenant_id=row.tenant_id or "",
            api_key_id=row.api_key_id or "",
        )

    def log(self, user: str, action: str, detail: str, ip: str = "") -> AuditEntry:
        self._migrate_json_once()
        from ..models.base import get_meta_session
        from ..models.utilities import AuditLogEntry as AuditModel

        # 当前请求所属空间（无上下文时回退 default）
        tenant_id = _current_tenant.get() or self._tenant_id
        # 当前请求的 API Key id（② P1）。空串 = JWT / 匿名 / 后台任务 —— **不是缺失数据**，
        # 而是「这次操作不是某个集成方发起的」这个事实本身。
        api_key_id = _current_api_key.get() or ""
        entry_id = uuid.uuid4().hex[:8]
        now = _dt.now()
        ts_str = time.strftime("%Y-%m-%d %H:%M:%S")
        session = get_meta_session()
        try:
            session.add(AuditModel(
                id=entry_id, tenant_id=tenant_id, timestamp=now,
                user=user, action=action, detail=detail, ip=ip,
                api_key_id=api_key_id,
            ))
            session.flush()
            # 超过上限删除最旧记录（照抄 history/store.py 的 max-entries 清理模式）
            with session.no_autoflush:
                all_ids = [r[0] for r in session.query(AuditModel.id).filter(
                    AuditModel.tenant_id == tenant_id,
                ).order_by(AuditModel.timestamp.asc()).all()]
            if len(all_ids) > MAX_ENTRIES:
                for old_id in all_ids[:len(all_ids) - MAX_ENTRIES]:
                    session.query(AuditModel).filter(AuditModel.id == old_id).delete()
            session.commit()
            return AuditEntry(id=entry_id, timestamp=ts_str, user=user, action=action,
                              detail=detail, ip=ip, tenant_id=tenant_id, api_key_id=api_key_id)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def purge_expired(self, days: int) -> int:
        """删除 `days` 天前的审计记录，返回删除条数（P0-3）。

        🔴 **`days <= 0` ⇒ 直接返回 0**：`0` 的语义是「关闭清理」，是合法配置，
        ⛔ 不能在这里用 `or 30` 兜底 —— 那会让「我明明关了」与「它在删我的记录」
        之间**没有任何红灯**（同 `agent/retention.py` 的教训）。

        🔴 **不按租户过滤**：审计是跨租户的一张表（`all_tenants=True` 那条读面就是证据），
        清理由**进程级**循环一天跑一次，一个租户一个租户扫会对同一张表扫 N 遍。
        这也意味着它**不看** `_current_tenant` contextvar —— 后台任务里那个值是 None。

        ⚠️ 与 `log()` 里的计数上限**并存**：那条管「单租户条数」，这条管「时间」。
        """
        days = int(days or 0)
        if days <= 0:
            return 0
        self._migrate_json_once()
        from ..models.base import get_meta_session
        from ..models.utilities import AuditLogEntry as AuditModel

        cutoff = _dt.now() - _timedelta(days=days)
        session = get_meta_session()
        try:
            removed = session.query(AuditModel).filter(
                AuditModel.timestamp < cutoff).delete(synchronize_session=False)
            session.commit()
            return int(removed or 0)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def list(self, limit: int = 100, action: str = "", all_tenants: bool = False) -> list[AuditEntry]:
        """查询审计日志（最新在前），可按 action 过滤；all_tenants=True 时跨所有空间。"""
        self._migrate_json_once()
        from ..models.base import get_meta_session
        from ..models.utilities import AuditLogEntry as AuditModel

        session = get_meta_session()
        try:
            q = session.query(AuditModel)
            if not all_tenants:
                q = q.filter(AuditModel.tenant_id == self._tenant_id)
            rows = q.order_by(AuditModel.timestamp.desc()).all()
        finally:
            session.close()
        items = []
        for row in rows:
            if action and row.action != action:
                continue
            items.append(self._orm_to_entry(row))
        return items[:limit]

    def action_types(self) -> list[dict]:
        """返回已有的操作类型及其颜色和计数（英文旧名自动归并到中文名）。"""
        legacy_map = LEGACY_MAP
        # 预定义颜色映射（按中文名）
        colors = {
            "登录":       {"bg": "#d1fae5", "fg": "#065f46"},
            "密码修改":   {"bg": "#fef3c7", "fg": "#92400e"},
            "会话注销":   {"bg": "#f1f5f9", "fg": "#475569"},
            "用户管理":   {"bg": "#fee2e2", "fg": "#991b1b"},
            "角色变更":   {"bg": "#ffedd5", "fg": "#9a3412"},
            "邀请用户":   {"bg": "#ccfbf1", "fg": "#0f766e"},
            "配置变更":   {"bg": "#fef9c3", "fg": "#854d0e"},
            "邮件配置":   {"bg": "#e0f2fe", "fg": "#0369a1"},
            "查询":       {"bg": "#eef2ff", "fg": "#4f46e5"},
            "SQL执行":    {"bg": "#ede9fe", "fg": "#7c3aed"},
            "轻量分析":   {"bg": "#cffafe", "fg": "#0e7490"},
            "报告导出":   {"bg": "#ffe4e6", "fg": "#be123c"},
            "语义层配置": {"bg": "#fce7f3", "fg": "#9d174d"},
            "看板管理":   {"bg": "#dbeafe", "fg": "#1e40af"},
            "收藏管理":   {"bg": "#fef08a", "fg": "#b45309"},
            "分享管理":   {"bg": "#dcfce7", "fg": "#15803d"},
            "示例管理":   {"bg": "#f3e8ff", "fg": "#7c3aed"},
            "标注管理":   {"bg": "#ecfccb", "fg": "#4d7c0f"},
            "洞察反馈":   {"bg": "#fff7ed", "fg": "#c2410c"},
            "任务运行":   {"bg": "#e0e7ff", "fg": "#4338ca"},
            "任务链运行": {"bg": "#ddd6fe", "fg": "#5b21b6"},
            "创建任务":     {"bg": "#fef2f2", "fg": "#b91c1c"},
            "删除任务":     {"bg": "#fecaca", "fg": "#991b1b"},
            "暂停任务":     {"bg": "#fffbeb", "fg": "#b45309"},
            "继续任务":     {"bg": "#f0fdf4", "fg": "#15803d"},
            "取消任务":     {"bg": "#fde68a", "fg": "#92400e"},
            "创建任务链":   {"bg": "#f5f3ff", "fg": "#6d28d9"},
            "删除任务链":   {"bg": "#fbcfe8", "fg": "#9d174d"},
            "暂停任务链":   {"bg": "#fefce8", "fg": "#a16207"},
            "继续任务链":   {"bg": "#bbf7d0", "fg": "#166534"},
            "取消任务链":   {"bg": "#fed7aa", "fg": "#c2410c"},
            "编辑链结果":   {"bg": "#e9d5ff", "fg": "#6b21a8"},
            "创建DAG策略":  {"bg": "#eff6ff", "fg": "#1d4ed8"},
            "删除DAG策略":  {"bg": "#fecdd3", "fg": "#be123c"},
            "创建配置":     {"bg": "#ecfdf5", "fg": "#047857"},
            "删除配置":     {"bg": "#99f6e4", "fg": "#0f766e"},
            "创建模型":     {"bg": "#fdf4ff", "fg": "#c026d3"},
            "删除模型":     {"bg": "#f5d0fe", "fg": "#a21caf"},
            "创建告警规则": {"bg": "#f0f9ff", "fg": "#0369a1"},
            "更新告警规则": {"bg": "#a5f3fc", "fg": "#0e7490"},
            "删除告警规则": {"bg": "#ecfeff", "fg": "#0891b2"},
            "告警渠道配置": {"bg": "#bae6fd", "fg": "#075985"},
            "编辑结果":     {"bg": "#faf5ff", "fg": "#7c3aed"},
            "DML执行":      {"bg": "#c7d2fe", "fg": "#3730a3"},
            "DML失败":      {"bg": "#bfdbfe", "fg": "#1e40af"},
            "审批提交":     {"bg": "#f7fee7", "fg": "#4d7c0f"},
            "审批通过":     {"bg": "#d9f99d", "fg": "#3f6212"},
            "审批拒绝":     {"bg": "#fff1f2", "fg": "#be123c"},
            "审批执行失败": {"bg": "#fdf2f8", "fg": "#be185d"},
            "密码重置":     {"bg": "#f8fafc", "fg": "#475569"},
            "落库":         {"bg": "#a7f3d0", "fg": "#065f46"},
            "落库(链)":     {"bg": "#f0fdfa", "fg": "#0d9488"},
            # ── 2026-10-25 新增动作的关键配色（其余动作由板块底色兜底）────────
            "创建API密钥":  {"bg": "#d1fae5", "fg": "#065f46"},
            "吊销API密钥":  {"bg": "#fecaca", "fg": "#991b1b"},
            "行级权限":     {"bg": "#fecdd3", "fg": "#9f1239"},
            "行级权限配置": {"bg": "#ffe4e6", "fg": "#be123c"},
            "列级权限配置": {"bg": "#fecdd3", "fg": "#881337"},
            "修改字段标注": {"bg": "#fef3c7", "fg": "#92400e"},
            "修改脱敏规则": {"bg": "#fde68a", "fg": "#92400e"},
            "设置数据分级": {"bg": "#fcd34d", "fg": "#78350f"},
            "修改分级展示策略": {"bg": "#fbbf24", "fg": "#78350f"},
            "智能调度":     {"bg": "#e0e7ff", "fg": "#3730a3"},
            "修改智能调度配置": {"bg": "#e0e7ff", "fg": "#4338ca"},
            "修改智能调度提示词": {"bg": "#ede9fe", "fg": "#6d28d9"},
            "回滚智能调度提示词": {"bg": "#ddd6fe", "fg": "#5b21b6"},
            "删除智能调度会话": {"bg": "#fecaca", "fg": "#991b1b"},
            "清空智能调度长期记忆": {"bg": "#fee2e2", "fg": "#991b1b"},
            "删除效果评估回放": {"bg": "#fecaca", "fg": "#b91c1c"},
            "指标查询":     {"bg": "#cffafe", "fg": "#0e7490"},
            "更新数据资产": {"bg": "#d1fae5", "fg": "#065f46"},
            "同步数据资产": {"bg": "#a7f3d0", "fg": "#065f46"},
            "采集源创建":   {"bg": "#ccfbf1", "fg": "#0f766e"},
            "采集源删除":   {"bg": "#fecaca", "fg": "#991b1b"},
            "采集源审批通过": {"bg": "#d9f99d", "fg": "#3f6212"},
            "采集源审批拒绝": {"bg": "#fff1f2", "fg": "#be123c"},
            "采纳评估用例": {"bg": "#d9f99d", "fg": "#3f6212"},
            "拒绝评估用例": {"bg": "#fff1f2", "fg": "#be123c"},
            "删除评估用例": {"bg": "#fecaca", "fg": "#991b1b"},
            "运行效果评估": {"bg": "#e0f2fe", "fg": "#0369a1"},
            "抽验评估结果": {"bg": "#f0f9ff", "fg": "#0369a1"},
        }
        category_map = CATEGORY_MAP
        self._migrate_json_once()
        from ..models.base import get_meta_session
        from ..models.utilities import AuditLogEntry as AuditModel

        # 🔴 当前请求所属空间（与 `log()` 同一口径）。原先是固定读单例创建时的
        # `self._tenant_id`（= "default"）⇒ **别的空间的管理员只能看到 default 空间
        # 出现过的动作**，自己空间的类型不在筛选清单里 —— 静默缺项，不报错。
        tenant_id = _current_tenant.get() or self._tenant_id
        session = get_meta_session()
        try:
            rows = session.query(AuditModel.action).filter(
                AuditModel.tenant_id == tenant_id,
            ).all()
        finally:
            session.close()
        counts: dict[str, int] = {}
        for (act,) in rows:
            name = legacy_map.get(act, act)  # 归并旧英文名
            counts[name] = counts.get(name, 0) + 1
        result = []
        for action, count in sorted(counts.items(), key=lambda x: -x[1]):
            c = color_for_action(action, colors)
            result.append({
                "action": action,
                "count": count,
                "bg": c["bg"],
                "fg": c["fg"],
                "category": category_map.get(action, "其他"),
            })
        return result


# 全局单例
_store: AuditLog | None = None
_lock = threading.Lock()


def get_audit_log() -> AuditLog:
    global _store
    if _store is None:
        with _lock:
            if _store is None:
                _store = AuditLog()
    return _store


def audit(user: str, action: str, detail: str, ip: str = "") -> None:
    """便捷记录函数。"""
    try:
        get_audit_log().log(user, action, detail, ip)
    except Exception as e:
        logger.warning(f"审计日志写入失败: {e}")


def list_audit_logs(limit: int = MAX_ENTRIES, action: str = "", all_tenants: bool = False) -> list[dict]:
    """获取审计日志列表（供 API 使用）。返回 dict 列表以便 JSON 序列化。"""
    try:
        entries = get_audit_log().list(limit=limit, action=action, all_tenants=all_tenants)
        return [e.to_dict() for e in entries]
    except Exception:
        return []


def get_action_types() -> list[dict]:
    """获取已有的操作类型（供 API 使用）。"""
    try:
        return get_audit_log().action_types()
    except Exception:
        return []
