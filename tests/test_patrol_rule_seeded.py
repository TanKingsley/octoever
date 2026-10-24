"""通知渠道 P3（2026-09-27）：巡检的**渠道归属** —— 配额/外部工具用量改走租户级规则行。

### 要修的那个缺陷

`_send_patrol_alert` 改造前一律从**平台级** `settings.crawl_patrol_channels` 现读渠道，
而配额巡检是**逐租户**跑的 ⇒ 「`huggingbe` 的配额满了」这条告警会发到 **`default` 管理员
在 `.env` 里配的那批渠道**。磁盘保持平台级（整机一块盘，租户级化只会让同一块盘按租户各发
一遍，而修复动作只有一个）。

### 🔴 三条最容易「看起来在工作」的错法（各有专门用例钉着）

1. **规则行被当成普通规则求值** —— `trigger_type` 是个真类型、或 `conditions` 非空 ⇒
   租户点一下「编辑」再「保存」就把它变成「任务失败 ⇒ 通知全租户」（P1/P5）；
2. **租户规则渠道为空时回落平台串** —— 刚修掉的串台又接回去，且症状与修好时一模一样（P8）；
3. **符号 `rule_id` 与规则行主键混为一谈** —— `crawl_quota_warn` 是 16 字符，塞不进
   `alert_rules.id`（`String(12)`）；两者是两个东西（P1）。

⚠️ 本文件与 `test_crawl_usage_patrol.py` 的差别：**那边的渠道事实源仍是平台串**
（`_patrol_channels` fixture 给 `"webhook"`），它现在钉的是「磁盘那一支 + 播种初值」；
逐租户那一半在本文件。
"""

from __future__ import annotations

import asyncio
import time as _time

import pytest

from octoever.alerts.store import AlertRule, get_alert_store
from octoever.background import _send_patrol_alert
from octoever.config import settings

TENANT = "default"
OTHER = "huggingbe"


@pytest.fixture(autouse=True)
def _reset_alert_store():
    """清 alerts.store 单例缓存（内存镜像跨用例残留，conftest 只清 DB 表）。"""
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    yield
    _astore._stores.clear()


@pytest.fixture(autouse=True)
def _patrol_channels(monkeypatch):
    """平台串（= 磁盘的渠道 + 新租户规则行的**播种初值**）。"""
    monkeypatch.setattr(settings, "crawl_patrol_channels", "webhook")


@pytest.fixture
def sent(monkeypatch):
    """记录每一次真实发送的 `(渠道类型, 收件人, 目标 URL)`。"""
    calls: list[tuple] = []

    async def fake_send(channel_type, channel, message, *, timeout=15.0):
        calls.append((channel_type, channel.owner_user_id,
                      channel.config.get("webhook_url", "")))
        return {"success": True}

    monkeypatch.setattr("octoever.alerts.senders.send_alert", fake_send)
    return calls


def _enable(store, ch_type: str, config: dict | None = None, owner: str = "") -> None:
    store.update_channel(ch_type, {"enabled": True, "config": config or {}}, owner)


class _FakeTask:
    """`check_and_trigger` 只读这几个字段（`task_status` 无阈值那条分支）。"""

    id = "task-patrol-guard"
    name = "某次提取任务"
    status = "failed"
    created_by = "someone"
    config_id = "cfg-1"
    success_count = 0
    failed_count = 5
    total_count = 5
    avg_duration_ms = 100.0
    total_duration_ms = 500.0
    progress_pct = 100


# ═══════════════════════════════════════════════════════════
# P1~P4 播种：形状 / 幂等 / 删了补回 / 每租户一套
# ═══════════════════════════════════════════════════════════


def test_p1_seeded_row_shape_is_inert():
    """播种行的每一个字段都在防「它变成一条会发消息的活规则」。

    变异：`trigger_type` 改成任一已知类型 / `conditions` 塞一条 / `scope_type` 改成
    `"all"` / `id` 直接取 `PATROL_KINDS[kind].rule_id` —— 最后一个只有 `len(id)==12`
    那条断言抓得到（SQLite 不强制 VARCHAR 长度，写进去不报错）。
    """
    store = get_alert_store(TENANT)
    rule = store.ensure_patrol_rule("quota")

    assert rule is not None
    # 符号 id（给 alert_history 与目标屏用）**不是**规则行主键 —— 16 字符塞不进 String(12)
    assert rule.id != "crawl_quota_warn"
    assert len(rule.id) == 12
    assert rule.name == "抓取配额预警"
    assert rule.owner_user_id == ""            # 通用规则：租户级、全租户可见
    assert rule.enabled is True
    assert rule.channels == ["webhook"]        # 播种取平台现值 ⇒ 行为与改造前一致
    assert rule.audience == "tenant"           # 与 `_send_patrol_alert` 硬编码的那一支同值

    # 🔴 三道「按任务触发不了」的闸
    assert rule.trigger_type == "patrol_quota"
    assert rule.conditions == []
    assert rule.condition_groups == []
    assert rule.scope_type == "patrol"

    # 磁盘是平台级 ⇒ **不许**给它补一行（补了就是同一块盘按租户各发一遍）
    assert store.ensure_patrol_rule("disk") is None


def test_p2_seeding_is_idempotent():
    """连补两次只有一行、**同一个 id**（确定性 id，不拌时间戳）。

    变异：去掉 `self._rules.get(rid)` 的存在性判断 ⇒ 第二次撞主键、`create_rule` 抛异常。
    """
    store = get_alert_store(TENANT)
    first = store.ensure_patrol_rule("quota")
    again = store.ensure_patrol_rule("quota")

    assert again is not None
    assert again.id == first.id
    assert len([r for r in store.list_rules() if r.trigger_type == "patrol_quota"]) == 1


def test_p3_deleted_row_comes_back_with_the_same_id():
    """🔴 判据是**逐条存在性**，与 `_ensure_default_templates` 的「整表为空」刻意相反。

    这条行不是「预设」而是**巡检的渠道容器**：没了不是「少一个可选项」，而是该租户的
    配额预警**静默失声**（渠道无处可取）。要关掉它请用 `enabled`（P8 钉着会被尊重）。

    变异：换成「整表为空」判据（`if self._rules: return None`）⇒ 删掉后不复活。

    ⚠️ 必须先放一条**无关的**规则。否则整表真的空了，「整表为空」判据也会照常播种，
    这条用例就判不出两种判据的差别（= 空用例）。
    """
    store = get_alert_store(TENANT)
    store.create_rule(AlertRule(name="无关规则", channels=["webhook"], owner_user_id=""))
    rule = store.ensure_patrol_rule("quota")
    assert store.delete_rule(rule.id)
    assert store.get_rule(rule.id) is None

    back = store.ensure_patrol_rule("quota")
    assert back is not None
    assert back.id == rule.id
    assert store.get_rule(rule.id) is not None


def test_p4_each_tenant_has_its_own_row():
    """每租户一套，id 不交叉（确定性 id 里拌了 tenant，`alert_rules.id` 是全库主键）。

    变异：`_patrol_rule_id` 去掉 tenant 段 ⇒ 两个租户同一个 id。
    """
    a = get_alert_store(TENANT).ensure_patrol_rule("quota")
    b = get_alert_store(OTHER).ensure_patrol_rule("quota")

    assert a.id != b.id
    assert get_alert_store(TENANT).get_rule(b.id) is None
    assert get_alert_store(OTHER).get_rule(a.id) is None
    # 两边各有一条（不是「第二个租户覆盖了第一个」）
    assert [r.name for r in get_alert_store(TENANT).list_rules()] == ["抓取配额预警"]
    assert [r.name for r in get_alert_store(OTHER).list_rules()] == ["抓取配额预警"]


# ═══════════════════════════════════════════════════════════
# P5 写侧护栏：前端向导的「编辑 + 保存」不能把它武装起来
# ═══════════════════════════════════════════════════════════


def test_p5_wizard_save_cannot_arm_the_patrol_rule(sent):
    """🔴 本批**唯一的正确性边界**（`AlertStore._protect_patrol_fields`）。

    `AlertsView.vue` 保存时会做两件危险的事：`body.trigger_type = c.type || 'task_status'`，
    以及 `_normConds` 给「没有条件」的规则凭空造一条 `{type:'task_status',status:'failed'}`。
    巡检规则正是"没有条件"的那类 ⇒ 租户点一下「编辑」再「保存」，它就会变成一条
    「任务失败 ⇒ 通知全租户」的活规则，而界面上看起来完全正常。

    这里发的是**真正的整份 body**（连 `conditions` / `scope_type` 一起送）。
    变异：从剔除集合里去掉 `conditions` / 去掉 `trigger_type` / 去掉整个护栏 ⇒
    `triggered` 不再为空（三处都会红）。
    """
    store = get_alert_store(TENANT)
    _enable(store, "webhook", {"webhook_url": "https://corp"})
    rule = store.ensure_patrol_rule("quota")

    assert store.update_rule(rule.id, {
        "name": "改个名",
        "channels": ["email"],                       # 合法：渠道是**该改的**
        "trigger_type": "task_status",               # 攻击：改类型
        "conditions": [{"type": "task_status", "status": "failed"}],   # 攻击：给出条件
        "condition_groups": [],
        "scope_type": "all",                         # 攻击：放进任务作用域
        "scope_config": {},
    })

    r = store.get_rule(rule.id)
    assert r.name == "改个名"
    assert r.channels == ["email"], "渠道是合法改动，必须生效（否则「可改」是假的）"
    assert r.trigger_type == "patrol_quota", "trigger_type 必须被静默保留"
    assert r.conditions == [] and r.condition_groups == [], "非空条件 = 武装成任务规则"
    assert r.scope_type == "patrol"

    # 触发链路的端到端：`check_and_trigger` 读的是**内存镜像**
    from octoever.alerts.trigger import check_and_trigger
    assert asyncio.run(check_and_trigger(_FakeTask(), TENANT)) == []
    assert sent == []

    # 🔴 再清一次缓存从**库里**读回 —— 上面那条只证明镜像干净。
    # 「只过滤 DB 写、不过滤镜像」会让它红在最后一段；「只过滤镜像」则会红在 triggered 上。
    from octoever.alerts import store as _astore
    _astore._stores.clear()
    persisted = get_alert_store(TENANT).get_rule(rule.id)
    assert (persisted.trigger_type, persisted.conditions,
            persisted.condition_groups, persisted.scope_type) == \
        ("patrol_quota", [], [], "patrol")


# ═══════════════════════════════════════════════════════════
# P6~P8 发送侧：渠道逐 kind 取 + 不回落
# ═══════════════════════════════════════════════════════════


def test_p6_tenant_rule_channels_win_over_platform(sent, monkeypatch):
    """🔴 核心：平台串设 `wecom`、本租户的规则行设 `webhook` ⇒ **只发 webhook**。

    两个渠道都启用且 URL 不同，所以「读了哪个」在 `sent` 里一眼可辨 —— 平台串要是没配上，
    变异就只会得到「一条都没发」，那与「跳过」长得一样，判不出对错。
    变异：回读 `settings.crawl_patrol_channels` ⇒ `sent` 变成 wecom 那条。

    顺带钉住：历史行的 `rule_id` 仍是**符号 id**（不是规则行的 12 位主键）。
    """
    monkeypatch.setattr(settings, "crawl_patrol_channels", "wecom")
    store = get_alert_store(TENANT)
    _enable(store, "wecom", {"webhook_url": "https://corp"})
    _enable(store, "webhook", {"webhook_url": "https://hook"})

    rule = store.ensure_patrol_rule("quota")          # 播种取平台现值 ⇒ 这时是 wecom
    assert rule.channels == ["wecom"]
    assert store.update_rule(rule.id, {"channels": ["webhook"]})

    assert asyncio.run(_send_patrol_alert("quota", TENANT, "今日抓取配额已用 90%")) is True
    assert sent == [("webhook", "", "https://hook")]

    hist = store.get_rule_history("crawl_quota_warn", days=1)
    assert len(hist) == 1
    assert hist[0].rule_id == "crawl_quota_warn"
    assert hist[0].task_id == TENANT


def test_p7_disk_still_reads_the_platform_string(sent, monkeypatch):
    """磁盘是**平台级**（整机一块盘）⇒ 渠道仍取 `settings.crawl_patrol_channels`。

    变异：磁盘也改读规则行 ⇒ `sent` 变成 webhook 那条。
    """
    monkeypatch.setattr(settings, "crawl_patrol_channels", "wecom")
    store = get_alert_store(TENANT)
    _enable(store, "wecom", {"webhook_url": "https://corp"})
    _enable(store, "webhook", {"webhook_url": "https://hook"})

    rule = store.ensure_patrol_rule("quota")
    assert store.update_rule(rule.id, {"channels": ["webhook"]})

    assert asyncio.run(_send_patrol_alert("disk", TENANT, "磁盘已用 90%")) is True
    assert sent == [("wecom", "", "https://corp")]
    assert store.get_rule_history("crawl_disk_warn", days=1)[0].rule_id == "crawl_disk_warn"


def test_p8_disabled_or_emptied_rule_skips_without_falling_back(sent, monkeypatch):
    """🔴 停用 / 把渠道清空 ⇒ 跳过该租户，**绝不回落平台串**。

    平台那条 wecom 是**启用着**的：回落就会在 `sent` 里留下一条 wecom。
    「尊重停用」（2026-09-27 用户拍板）优先于「惰性补种」—— 停用是管理员的明确决定，
    补种只管「行不存在」。
    变异：停用视为可用 / 空渠道回落平台串 ⇒ 各红一条。
    """
    monkeypatch.setattr(settings, "crawl_patrol_channels", "wecom")
    store = get_alert_store(TENANT)
    _enable(store, "wecom", {"webhook_url": "https://corp"})
    rule = store.ensure_patrol_rule("quota")

    store.update_rule(rule.id, {"enabled": False})
    assert asyncio.run(_send_patrol_alert("quota", TENANT, "x")) is False

    store.update_rule(rule.id, {"enabled": True, "channels": []})
    assert asyncio.run(_send_patrol_alert("quota", TENANT, "x")) is False

    assert sent == []
    assert store.get_rule_history("crawl_quota_warn", days=1) == []


def test_p8b_disabled_rule_leaves_no_dedup_key(sent, monkeypatch):
    """False ⇒ 调用方**不写去重键** ⇒ 管理员当天重新启用后下一轮立刻恢复。

    这是「跳过」与「被抑制到明天」的分界：写错了键的后果是补上渠道也一整天不发。
    变异：`_send_patrol_alert` 在停用时返回 True ⇒ 键被写上、第二轮不再发送。
    """
    from octoever.mcp_ext import config_store as _mcp_cfg
    from octoever.utils.settings_store import get_override

    monkeypatch.setattr(settings, "crawl_quota_daily_pages", 100)
    monkeypatch.setattr(settings, "crawl_quota_warn_pct", 80)
    monkeypatch.setattr(_mcp_cfg, "load_config", lambda **kw: {"enabled": False, "servers": []})
    monkeypatch.setattr("shutil.disk_usage", lambda p: _fake_usage(50, 100))   # 磁盘不越线

    from octoever.background import _usage_patrol_once
    from octoever.crawl.runs_store import finish_run, start_run

    store = get_alert_store(TENANT)
    _enable(store, "webhook", {"webhook_url": "https://hook"})
    rule = store.ensure_patrol_rule("quota")
    store.update_rule(rule.id, {"enabled": False})

    rid = start_run(TENANT, "cs_patrol_seed", "配额测试源", "manual")
    finish_run(rid, status="success", fetched=80, produced=80)

    key = f"crawl_patrol:quota:{TENANT}:{_time.strftime('%Y-%m-%d')}"
    asyncio.run(_usage_patrol_once())
    assert get_override(key) is None, "停用不写去重键"
    assert store.get_rule_history("crawl_quota_warn", days=3650) == []
    assert sent == []

    # 当天重新启用 ⇒ 同一轮立刻恢复（键是空的，没被空转的键抑制）
    store.update_rule(rule.id, {"enabled": True})
    asyncio.run(_usage_patrol_once())
    assert sent == [("webhook", "", "https://hook")]
    assert len(store.get_rule_history("crawl_quota_warn", days=3650)) == 1
    assert get_override(key) == "1"


def _fake_usage(used: int, total: int):
    from types import SimpleNamespace
    return SimpleNamespace(total=total, used=used, free=total - used)


# ═══════════════════════════════════════════════════════════
# P9~P11 目标屏（「为什么这条告警发给我」）
# ═══════════════════════════════════════════════════════════


def test_p9_mcp_quota_has_its_own_row_and_target(monkeypatch):
    """`quota` 与 `mcp_quota` **各一行**（同样租户级），目标屏四行齐全。

    `mcp_quota` 一直是 `_send_patrol_alert` 的一支（告警照发、历史照落），但目标屏只列了
    quota/disk ⇒ 那条告警在「为什么发给我」这一屏上根本不存在。
    变异：两支共用一行 / 目标屏不回补第三行 ⇒ 各红一条。
    """
    from octoever.api.routes_alerts import _patrol_targets

    store = get_alert_store(TENANT)
    q = store.ensure_patrol_rule("quota")
    m = store.ensure_patrol_rule("mcp_quota")

    assert q.id != m.id
    assert (q.trigger_type, m.trigger_type) == ("patrol_quota", "patrol_mcp_quota")

    rows = _patrol_targets(store, "webhook")
    assert [r["event"] for r in rows] == ["quota", "mcp_quota", "disk", "datasource"]
    assert [r["target_id"] for r in rows] == ["quota", "mcp_quota", "disk", "datasource"]
    assert all(r["audience"] == "tenant" and r["subscribable"] is False for r in rows)
    assert all(r["module"] == "patrol" for r in rows)


def test_p10_patrol_targets_use_per_kind_channels(monkeypatch):
    """目标屏的渠道也逐 kind 取：平台串 `wecom`、租户规则（含数据源心跳）`webhook`。

    变异：`_patrol_targets` 仍读平台串 ⇒ 按 `webhook` 筛出来的不是 quota 行。
    """
    from octoever.api.routes_alerts import _patrol_targets

    monkeypatch.setattr(settings, "crawl_patrol_channels", "wecom")
    store = get_alert_store(TENANT)
    # 三条租户级行都先播种（播种取平台现值 = wecom）再各自改成 webhook。
    # ⚠️ 若跳过这一步，`_patrol_targets` 会在**当前**平台串下惰性补种 mcp_quota 那条
    # —— 于是按 `wecom` 筛会出现两行，那不是 bug 而是补种的正常后果。
    for kind in ("quota", "mcp_quota", "datasource"):
        store.update_rule(store.ensure_patrol_rule(kind).id, {"channels": ["webhook"]})

    hook_rows = _patrol_targets(store, "webhook")
    assert [r["event"] for r in hook_rows] == ["quota", "mcp_quota", "datasource"]
    assert hook_rows[0]["channels"] == ["webhook"]
    assert hook_rows[0]["enabled"] is True

    corp_rows = _patrol_targets(store, "wecom")
    assert [r["event"] for r in corp_rows] == ["disk"], "磁盘那一行只能来自平台串"


def test_p10b_patrol_target_reports_the_rules_enabled_state(monkeypatch):
    """规则行被停用 ⇒ 目标屏如实说 `enabled=False`（而不是照旧显示 True）。

    变异：`enabled` 写死 True ⇒ 红。
    """
    from octoever.api.routes_alerts import _patrol_targets

    store = get_alert_store(TENANT)
    rule = store.ensure_patrol_rule("quota")
    store.update_rule(rule.id, {"enabled": False})

    rows = {r["event"]: r for r in _patrol_targets(store, "webhook")}
    assert rows["quota"]["enabled"] is False
    assert rows["disk"]["enabled"] is True


def test_p11_rule_targets_excludes_patrol_rows():
    """🔴 巡检行**不进** `_rule_targets`（否则这一屏上同名两条）。

    那条路径上它的 `module` 会硬写成 `"extraction"`、`subscribable` 是 True、条件摘要还会
    渲染成 `patrol_quota` 那个英文原串 —— 与 `_patrol_targets` 那条直接矛盾。
    变异：去掉排除 ⇒ 普通规则之外多出一行。
    """
    from octoever.api.routes_alerts import _rule_targets

    store = get_alert_store(TENANT)
    patrol = store.ensure_patrol_rule("quota")
    plain = store.create_rule(AlertRule(name="普通规则", channels=["webhook"], owner_user_id=""))

    rows = _rule_targets(store, "webhook", set(), {}, "")
    assert [r["target_id"] for r in rows] == [plain.id]
    assert patrol.id not in {r["target_id"] for r in rows}


# ═══════════════════════════════════════════════════════════
# P13 界面契约的服务端一半（前端闸门：frontend-extraction/src/__tests__/alerts-system-rule-ui.test.js）
# ═══════════════════════════════════════════════════════════


def test_p13_rule_payload_marks_patrol_rows_as_system():
    """`_rule_payload` 得下发 `is_system` 与**中文** `trigger_label`。

    前端 `typeMap` 里没有 `patrol_quota` 这种键 —— 不下发标签，规则列表就会以英文原串
    显示这两条；而中文名在前端再抄一份就是第二个事实源（`alerts/patrol.py` 是唯一那份）。
    变异：`is_system` 写死 False / `trigger_label` 恒为空串 ⇒ 各红一条。
    """
    from octoever.api.routes_alerts import _rule_payload

    store = get_alert_store(TENANT)
    quota = _rule_payload(store.ensure_patrol_rule("quota"))
    mcp = _rule_payload(store.ensure_patrol_rule("mcp_quota"))
    plain = _rule_payload(store.create_rule(
        AlertRule(name="普通规则", channels=["webhook"], owner_user_id="")))

    assert quota["is_system"] is True
    assert quota["trigger_label"] == "抓取配额预警"
    assert mcp["is_system"] is True
    assert mcp["trigger_label"] == "外部工具用量预警"
    assert plain["is_system"] is False
    assert plain["trigger_label"] == ""


# ═══════════════════════════════════════════════════════════
# P12 顺手修：新建规则的 id 拌进 tenant
# ═══════════════════════════════════════════════════════════


def test_p12_new_rule_id_carries_the_tenant(monkeypatch):
    """🔴 `alert_rules.id` 是**全库单列主键** —— 两个租户同一秒建同名规则不能撞。

    `_now()` 是**秒**粒度，把时间钉死才判得准（真跑时两次调用天然落在同一秒，不改也红，
    但那样这条用例就在测运气）。`_channel_id` 与 `_ensure_default_templates` 一直是这么
    拌 tenant 的，只有 `create_rule` 漏了。
    变异：回退哈希输入（去掉 tenant 段）⇒ 第二次 `create_rule` 撞主键、直接抛异常。
    """
    import octoever.alerts.store as _astore

    monkeypatch.setattr(_astore, "_now", lambda: "2026-09-27 10:00:00")

    a = get_alert_store(TENANT).create_rule(AlertRule(name="同名规则", channels=["webhook"]))
    b = get_alert_store(OTHER).create_rule(AlertRule(name="同名规则", channels=["webhook"]))

    assert a.id != b.id
    assert get_alert_store(TENANT).get_rule(a.id) is not None
    assert get_alert_store(OTHER).get_rule(b.id) is not None
