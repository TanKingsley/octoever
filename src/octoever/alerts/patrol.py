"""平台巡检的 kind 表 —— 后台巡检（`background.py`）与告警目标清单（`api/routes_alerts.py`）**共用这一份**。

### 为什么要有这个文件

这张「kind → 符号 rule_id / 名字」的映射原先**有两份、而且已经漂移**：`background.py` 里
是 3 支（含 `mcp_quota`），`routes_alerts.py::_patrol_targets` 里只有 2 支 —— 后果是外部工具
用量告警**照发、历史照落**，而目标屏上根本没有这一行，"为什么这个告警发给我"没有答案。
渠道串的解析（含全角逗号）当时也抄了两遍。两边读同一份表，才是唯一能防住再次漂移的做法。

### 🔴 `rule_id` **不是**规则行的主键

配额/外部工具用量这两支现在各自有一条 `alert_rules` 行（渠道由它提供，见
`AlertStore.ensure_patrol_rule`），但那张表的 `id` 是 `String(12)`，而 `crawl_quota_warn`
是 **16 字符** —— 塞不进去。所以：

- `rule_id` 只写进 `alert_history.rule_id`（那列已加宽到 64），并作为**目标屏的 event/口径**；
- 规则行有自己的 12 位确定性 id（`patrol|<tenant>|<kind>|seed` 的哈希）。

设计稿 §7.2 那句「改走 `alert_rules` 里一条系统规则（`rule_id='crawl_quota_warn'`）」在字面上
做不到，本文件即更正：**符号 id 与规则行主键是两回事**。
"""

from __future__ import annotations

from dataclasses import dataclass

from ..config import settings


@dataclass(frozen=True)
class PatrolKind:
    """一支巡检的静态描述。"""

    kind: str
    #: 写进 `alert_history.rule_id` 的**符号 id**（不是规则行主键，见模块 docstring）
    rule_id: str
    #: 告警名：`alert_history.rule_name` / 目标屏 `name`
    name: str
    #: 规则行的 `trigger_type`；`None` = 这支巡检**没有**规则行（平台级，渠道仍取 `.env`）
    trigger_type: str | None
    #: 租户级（渠道来自本租户的规则行）还是平台级（渠道取 `settings.crawl_patrol_channels`）
    tenant_level: bool
    #: 目标屏那一行的条件摘要文案（沿用改造前的字面串，别顺手改）
    condition: str
    #: 消息标题前缀：`【{prefix}{规则名}】`。默认「爬虫」—— 那三条都是采集侧巡检；
    #: 非采集侧的巡检（数据源心跳）必须置空，否则消息会被读成爬虫模块的告警。
    prefix: str = "爬虫"


PATROL_KINDS: dict[str, PatrolKind] = {
    "quota": PatrolKind(
        kind="quota", rule_id="crawl_quota_warn", name="抓取配额预警",
        trigger_type="patrol_quota", tenant_level=True,
        condition="平台配额 / 磁盘用量巡检",
    ),
    "mcp_quota": PatrolKind(
        kind="mcp_quota", rule_id="mcp_ext_quota_warn", name="外部工具用量预警",
        trigger_type="patrol_mcp_quota", tenant_level=True,
        condition="平台配额 / 磁盘用量巡检",
    ),
    # 🔴 磁盘**平台级**（设计稿 §7.2 已定）：整台机器一块盘，`_usage_patrol_once` 本就平台级
    # 跑一次。租户级化 ⇒ 同一块盘满了给 N 个租户各发一遍，而修复动作只有一个（运维清盘）。
    "disk": PatrolKind(
        kind="disk", rule_id="crawl_disk_warn", name="磁盘空间预警",
        trigger_type=None, tenant_level=False,
        condition="平台配额 / 磁盘用量巡检",
    ),
    # 🆕 P1-3 数据源心跳。**租户级**：每个空间连的是**自己的**库（A 空间的库挂了不该进 B 空间的群）。
    # prefix 置空 —— 它不属于采集模块，标题不能写「爬虫」。
    "datasource": PatrolKind(
        kind="datasource", rule_id="datasource_down", name="数据源连接异常",
        trigger_type="patrol_datasource", tenant_level=True,
        condition="数据源心跳巡检",
        prefix="",
    ),
}

#: 需要**规则行**的 kind（惰性补种的对象，也是 `GET /rules` 要播种的那几条）
TENANT_PATROL_KINDS: tuple[str, ...] = ("quota", "mcp_quota", "datasource")

#: 巡检规则行的 `trigger_type` 集合。两个用途：
#: ① 判定一行是不是巡检行（写侧护栏 `update_rule`、目标屏 `_rule_targets` 的排除）；
#: ② 它们**故意不在** `alerts/trigger.py` 认识的那 4 种里（见 `ensure_patrol_rule` 的惰性说明）。
PATROL_TRIGGER_TYPES: frozenset[str] = frozenset(
    k.trigger_type for k in PATROL_KINDS.values() if k.trigger_type
)

#: 规则行 `scope_type` 的故意取值 —— **不在** `trigger.py::_match_scope` 认识的
#: `{all, config, tag}` 里，这是让巡检规则「永不按任务触发」的第二道独立闸。
PATROL_SCOPE_TYPE = "patrol"


def platform_patrol_channels() -> list[str]:
    """平台级巡检渠道串 → 列表。**全仓唯一一份解析**（含全角逗号）。

    今天它只喂两处：磁盘巡检（`background.py`）与目标屏里磁盘那一行（`routes_alerts.py`）；
    外加一个「新租户规则行的播种初值」。空串 = 不告警。

    ⚠️ 读的是 `settings.crawl_patrol_channels` **调用时**的值（不是导入时），
    否则 monkeypatch 与 `PUT /config` 改完都不生效。
    """
    raw = (settings.crawl_patrol_channels or "").replace("，", ",")
    return [c.strip() for c in raw.split(",") if c.strip()]
