"""定期报告（B1d）：计划表 / 同分钟去重 / 创建者失效 / 证据链 / 送达。

## 这批判据想钉住的**失败形态**（每一条都是静默的）

1. **同分钟两份报告** —— 收件人分不清哪份是准的。`distributed_lock` 只串行化
   **重叠** tick；相位漂移的"同分钟非重叠"两次 tick 靠 `report_plans.last_fired_key`
   这一列的**原子占坑**挡住。
2. **创建者不在了却照跑** —— 只能改用系统身份，等于绕过列级/行级/脱敏，
   报告里的数会变成创建者本来看不到的那些，而界面上完全正常。
3. **证据链标错触发方式** —— 定期报告落成 `trigger="chat"`，事后无法区分
   "人点的"与"定时跑的"。
4. **"生成了但没归档"当成功回报** —— 报告唯一的入口是附件（「文件」屏）⇒
   没归档等于用户拿不到，通知里却写着"已生成"。
5. **模块关了还跑** —— 报告依赖 nl2sql 指标执行器；模块停用后继续发报告，
   等于把停用模块的能力继续送到用户面前。

⚠️ 本文件的调度器用例**不接事件循环之外的东西**：tick 里创建的任务用
`asyncio.sleep(0)` 让它跑完；取数/导出/邮件全部是替身。
"""

from __future__ import annotations

import asyncio
import time as _real_time

import octoever.report.scheduler as sch
from octoever.report.plan_store import ReportPlan as PlanData
from octoever.report.plan_store import get_plan_store
from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

_TID = "t_report_sched"

#: 固定分钟（周一 08:00），所有调度器用例共用。
_FROZEN = [_real_time.mktime((2026, 10, 5, 8, 0, 0, 0, 0, -1))]


class _FrozenTime:
    """`report/scheduler.py` 只用到 `localtime()` / `strftime()`。"""

    def localtime(self, ts=None):
        return _real_time.localtime(_FROZEN[0] if ts is None else ts)

    def strftime(self, fmt, t=None):
        return _real_time.strftime(
            fmt, t if t is not None else _real_time.localtime(_FROZEN[0]))


class _OkLock:
    """`distributed_lock` 替身：永远拿到锁。"""

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return True

    async def __aexit__(self, *a):
        return False


def _spec(report_id: str = "fixture") -> ReportSpec:
    return ReportSpec(
        id=report_id,
        name="夹具周报",
        description="",
        sections=(SectionSpec(heading="总览",
                              metrics=(MetricSlot(label="起数", metric="起数"),)),),
        title_template="夹具周报（{period}）",
        requires_modules=("nl2sql",),
    )


def _new_scheduler() -> sch.ReportScheduler:
    s = sch.ReportScheduler.__new__(sch.ReportScheduler)
    s._tenant_id = _TID
    s._task = None
    s._stopping = False
    s._live = set()
    return s


def _make_plan(**kw) -> PlanData:
    data = dict(report_id="fixture", cron="* * * * *", created_by="alice",
                name="夹具周报", bindings={"总览.起数": "起数"}, recipients=["alice"])
    data.update(kw)
    plan = get_plan_store(_TID).create(**data)
    assert plan is not None
    return plan


async def _drain() -> None:
    """让 `_tick` 里 `create_task` 出来的 `_run` 跑完。"""
    for _ in range(3):
        await asyncio.sleep(0)


# ══════════════════════════════════════════════════════════
#  计划表：作用域 / 往返 / 同分钟原子占坑
# ══════════════════════════════════════════════════════════

def test_plan_store_roundtrip_and_per_tenant_isolation():
    created = get_plan_store(_TID).create(
        report_id="fixture", cron="0 8 * * 1", created_by="alice",
        name="周报", bindings={"总览.起数": "起数"}, recipients=["alice", "a@b.c"])
    assert created is not None and created.id

    got = get_plan_store(_TID).get(created.id)
    assert got is not None
    assert got.bindings == {"总览.起数": "起数"}, "JSON 列必须原样往返（否则绑定静默丢）"
    assert got.recipients == ["alice", "a@b.c"]
    assert got.enabled is True

    # 🔴 跨空间读不到：租户条件写在 store 里，⛔ 不许由调用方传
    assert get_plan_store("t_other").get(created.id) is None
    assert get_plan_store("t_other").list() == []

    assert get_plan_store(_TID).update(created.id, {"cron": "0 9 * * 1", "enabled": False})
    again = get_plan_store(_TID).get(created.id)
    assert again.cron == "0 9 * * 1" and again.enabled is False

    assert get_plan_store(_TID).delete(created.id)
    assert get_plan_store(_TID).get(created.id) is None


def test_mark_fired_is_idempotent_within_the_same_minute():
    plan = _make_plan()
    store = get_plan_store(_TID)

    assert store.mark_fired(plan.id, "202610050800") is True
    # 🔴 第二次必须 False —— 这是跨实例的原子占坑，也是"同分钟不发两份"的唯一保证
    assert store.mark_fired(plan.id, "202610050800") is False
    assert store.get(plan.id).last_fired_key == "202610050800"

    # 下一分钟可以再占
    assert store.mark_fired(plan.id, "202610050801") is True


# ══════════════════════════════════════════════════════════
#  tick：cron 命中 / 同分钟只跑一次 / 模块闸门
# ══════════════════════════════════════════════════════════

def _wire_tick(monkeypatch, runs: list):
    monkeypatch.setattr(sch, "_time", _FrozenTime())
    monkeypatch.setattr(sch, "distributed_lock", _OkLock)
    # 🆕 S4：tick 走 `resolve_for_tenant`（要认本空间的自定义模板），
    # 所以替身也挂在这个名字上（签名多了开头的 tenant）。
    monkeypatch.setattr(sch, "resolve_for_tenant",
                        lambda _tid, rid, ov=None: (_spec() if rid == "fixture" else None, ""))

    async def _fake_run(_self, plan, key):
        runs.append((plan.id, key))

    monkeypatch.setattr(sch.ReportScheduler, "_run", _fake_run)


def test_tick_fires_a_matching_plan_once_per_minute(monkeypatch):
    _FROZEN[0] = _real_time.mktime((2026, 10, 5, 8, 0, 0, 0, 0, -1))
    runs: list = []
    _wire_tick(monkeypatch, runs)
    plan = _make_plan(cron="* * * * *")
    s = _new_scheduler()

    async def _body():
        await s._tick()
        await _drain()
        assert len(runs) == 1, "命中 cron 的计划必须触发一次"
        await s._tick()     # 同一分钟再来一轮
        await _drain()
        assert len(runs) == 1, "同一分钟⛔ 不许触发第二次（收件人会收到两份）"

        _FROZEN[0] += 60    # 下一分钟
        await s._tick()
        await _drain()
        assert len(runs) == 2, "下一分钟必须能再次触发（否则计划只跑一次就静默死掉）"

    asyncio.run(_body())
    assert get_plan_store(_TID).get(plan.id).last_fired_key == "202610050801"


def test_tick_skips_plans_whose_cron_does_not_match(monkeypatch):
    _FROZEN[0] = _real_time.mktime((2026, 10, 5, 8, 0, 0, 0, 0, -1))
    runs: list = []
    _wire_tick(monkeypatch, runs)
    _make_plan(cron="0 3 * * 1")   # 周一 03:00，此刻 08:00
    plan = _make_plan(cron="0 3 * * 1")
    _make_plan(cron="")            # 空 cron = 不排程

    asyncio.run(_new_scheduler()._tick())
    assert runs == []
    assert get_plan_store(_TID).get(plan.id).last_fired_key == "", \
        "未命中 cron 时⛔ 不许占坑（否则真正到点那一分钟会被自己挡住）"


def test_module_off_means_no_run_and_the_plan_stays_enabled(monkeypatch):
    _FROZEN[0] = _real_time.mktime((2026, 10, 5, 8, 0, 0, 0, 0, -1))
    runs: list = []
    _wire_tick(monkeypatch, runs)
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "is_enabled", lambda _tid, _m: False)
    plan = _make_plan(cron="* * * * *")

    asyncio.run(_new_scheduler()._tick())
    assert runs == [], "模块停用 ⇒ 本轮不许触发"
    row = get_plan_store(_TID).get(plan.id)
    assert row.enabled is True, "模块停用⛔ 不许停用计划（下次开通还得自己记得打开）"
    assert row.last_fired_key == "", "⛔ 不许占坑 —— 否则开通当分钟也跑不了"


# ══════════════════════════════════════════════════════════
#  执行：创建者失效 / 触发方式 / 送达
# ══════════════════════════════════════════════════════════

def test_creator_missing_disables_the_plan_and_never_runs_as_system(monkeypatch):
    plan = _make_plan()
    monkeypatch.setattr(sch, "_creator_available", lambda _tid, _u: False)
    # 🆕 S4：tick 走 `resolve_for_tenant`（要认本空间的自定义模板），
    # 所以替身也挂在这个名字上（签名多了开头的 tenant）。
    monkeypatch.setattr(sch, "resolve_for_tenant",
                        lambda _tid, rid, ov=None: (_spec() if rid == "fixture" else None, ""))
    # `_run` 走的是 `resolve_for_tenant`（出厂/自定义模板 + 计划里的自定义结构），
    # 不是裸 `get_report`（🆕 S4：自定义模板是**本空间**的，解析必须带 tenant）。
    monkeypatch.setattr(sch, "resolve_for_tenant", lambda _tid, rid, ov=None: (_spec(), ""))

    called: list = []

    async def _boom(*a, **kw):
        called.append(kw)
        raise AssertionError("创建者失效时⛔ 不许生成（等于用系统身份绕过权限）")

    monkeypatch.setattr(sch, "generate_report", _boom)
    delivered: list = []

    async def _fake_deliver(_self, _plan, _spec, _result, error, _key):
        delivered.append(error)

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _fake_deliver)

    asyncio.run(_new_scheduler()._run(plan, "202610050800"))

    assert called == []
    row = get_plan_store(_TID).get(plan.id)
    assert row.enabled is False, "创建者失效 ⇒ 计划必须自动停用"
    assert row.last_status == "disabled"
    assert "创建者" in row.last_error
    assert delivered and "创建者" in delivered[0], \
        "收件人必须被告知为什么没收到（⛔ 静默停用）"


# ── B2：计划级自定义结构 ──────────────────────────────────────

_OVERRIDE = {"sections": [{"heading": "本周概况", "slots": ["起数"]}]}


def test_a_plan_runs_with_its_own_structure_not_the_factory_one(monkeypatch):
    """🔴 到点跑的时候必须用**计划里那一份**结构；结构合法与否由 `resolve_for_tenant` 判。"""
    plan = _make_plan(spec_override=_OVERRIDE)
    assert plan.spec_override == _OVERRIDE, "结构必须真的落在计划行上"

    seen: list = []

    def _fake_resolve(_tid, rid, ov=None):
        seen.append((rid, ov))
        return (ReportSpec(
            id=rid, name="夹具周报", description="",
            sections=(SectionSpec(heading="本周概况",
                                  metrics=(MetricSlot(label="起数", metric="起数"),)),),
            title_template="夹具周报（{period}）", requires_modules=("nl2sql",),
        ), "")

    monkeypatch.setattr(sch, "resolve_for_tenant", _fake_resolve)
    monkeypatch.setattr(sch, "_creator_available", lambda *a: True)

    got: list = []

    async def _gen(spec, **kw):
        got.append((spec, kw))
        return {"ok": True, "status": "ok", "error": "", "title": "t"}

    monkeypatch.setattr(sch, "generate_report", _gen)

    async def _no_deliver(*a, **kw):
        pass

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _no_deliver)

    asyncio.run(_new_scheduler()._run(plan, "202610050800"))

    assert seen == [("fixture", _OVERRIDE)], "自定义结构要原样交给 resolve_for_tenant（⛔ 别丢）"
    spec, kw = got[0]
    assert spec.sections[0].heading == "本周概况"
    assert kw["custom"] is True, "运行记录上要能看出「这份不是出厂结构」"


def test_a_broken_structure_fails_the_run_and_never_falls_back(monkeypatch):
    """🔴 结构坏了：如实失败 + 告诉收件人；⛔ 不许退回出厂结构跑，⛔ 不许自动停用计划。

    ⚠️ 这里刻意**不替换** `resolve_for_tenant` / `get_report`：要验的正是真函数这条路，
    替换掉的话"回落到出厂结构"的变异根本走不到（装置会假绿）。
    """
    broken = {"sections": [{"heading": "本周概况", "slots": ["起数", "起数"]}]}
    plan = _make_plan(report_id="data_overview", spec_override=broken)
    monkeypatch.setattr(sch, "_creator_available", lambda *a: True)

    called: list = []

    async def _boom(*a, **kw):
        called.append(1)
        raise AssertionError("结构坏了 ⛔ 不许退回出厂结构跑")

    monkeypatch.setattr(sch, "generate_report", _boom)
    delivered: list = []

    async def _fake_deliver(_self, _plan, _spec, _result, error, _key):
        delivered.append(error)

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _fake_deliver)

    asyncio.run(_new_scheduler()._run(plan, "202610050800"))

    assert called == []
    row = get_plan_store(_TID).get(plan.id)
    assert row.last_status == "failed"
    assert "自定义结构不合法" in row.last_error
    assert row.enabled is True, "结构坏了是用户能改的事：⛔ 不许自动停用计划"
    assert delivered and "出厂结构" in delivered[0] and "修正" in delivered[0], \
        "收件人必须被告知「为什么没收到、要改哪里」"


def test_delivery_writes_inbox_for_usernames_and_mail_for_everyone(monkeypatch):
    """送达逻辑现在只有一份（`report/delivery.py`），调度与「立即发送」共用。"""
    from octoever.report import delivery

    plan = _make_plan(recipients=["alice", "bob@example.com"])
    inbox: list = []

    class _FakeInbox:
        def __init__(self, tenant_id, owner):
            self.tenant_id, self.owner = tenant_id, owner

        def add(self, item):
            inbox.append((self.owner, item.dedupe_key, item.ref_id))
            return True

    import octoever.alerts.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "NotificationInbox", _FakeInbox)
    monkeypatch.setattr(delivery, "_user_email", lambda _u: "alice@example.com")
    # 附件从盘上读，本用例只钉"带没带" ⇒ 换个现成字节
    monkeypatch.setattr(delivery, "load_attachment",
                        lambda *_a, **_k: ("x.docx", b"PK\x03\x04"))

    mails: list = []

    class _Smtp:
        def send_single(self, to, subject, body, attachment=None, *, attachments=None):
            mails.append((to, subject, body, attachments))
            return "ok"

    import octoever.utils.email_scheduler as es
    monkeypatch.setattr(es, "get_email_scheduler", lambda _tid: _Smtp())

    result = {"ok": True, "title": "夹具周报（本周）", "filename": "x.docx",
              "gaps": [], "attachment_id": "att1"}
    out = delivery.deliver(_TID, name=plan.name, result=result, error="",
                           recipients=["alice", "bob@example.com"],
                           owner=plan.created_by,
                           dedupe_key=f"report:{plan.id}:202610050800")

    assert [r["ok"] for r in out] == [True, True]
    # 🔴 `channel` 是给界面**拆开「已发送」**用的：一条腿 vs 两条腿不能说成同一件事
    assert [r["channel"] for r in out] == ["inbox+email", "email"], \
        "用户名（有邮箱）= inbox+email；裸邮箱 = email"
    assert [who for who, *_ in inbox] == ["alice"], \
        "用户名走站内通知；裸邮箱只发邮件（⛔ 给邮箱串写收件箱）"
    assert inbox[0][1] == f"report:{plan.id}:202610050800", "同一次触发同一人只写一行"
    assert inbox[0][2] == "att1"
    assert sorted(to for to, *_ in mails) == ["alice@example.com", "bob@example.com"]
    # 主题用**计划名**（人配的那个），不是本次标题 —— 收件人按主题就能分类
    assert all("定期报告" in subject and "夹具周报" in subject
               for _to, subject, _body, _att in mails)
    assert "夹具周报（本周）" in mails[0][2]
    # 🔴 每封信都必须带附件：正文里那句"文件在文件屏里"对裸邮箱收件人是假的
    assert all(atts and atts[0][0] == "x.docx" for *_rest, atts in mails)


def test_a_username_without_email_is_inbox_only_not_a_sent_mail(monkeypatch):
    """🔴 没填邮箱的用户只收到站内铃铛 —— 这正是「已发送 1 位但没有邮件」的那种人。

    以前前端把它算进「已发送」，用户以为邮件出去了（2026-10-28 报的就是这个形状）。
    `channel="inbox"` 让界面能把它从「邮件已交寄」里摘出去。
    """
    from octoever.report import delivery

    class _FakeInbox:
        def __init__(self, tenant_id, owner):
            self.owner = owner

        def add(self, item):
            return True

    import octoever.alerts.inbox as inbox_mod
    import octoever.utils.email_scheduler as es

    monkeypatch.setattr(inbox_mod, "NotificationInbox", _FakeInbox)
    monkeypatch.setattr(delivery, "_user_email", lambda _u: "")
    monkeypatch.setattr(delivery, "load_attachment", lambda *_a, **_k: None)

    class _NoMail:
        def send_single(self, *a, **kw):
            raise AssertionError("没填邮箱的收件人 ⛔ 不该走发信那条腿")

    # `deliver()` 一进来就取 scheduler（附件/正文要它），所以只能让**发送**炸，不能让构造炸
    monkeypatch.setattr(es, "get_email_scheduler", lambda _tid: _NoMail())

    out = delivery.deliver(_TID, name="周报", result={"ok": True, "title": "周报"},
                           error="", recipients=["alice"], owner="alice",
                           dedupe_key="k")
    assert out == [{"who": "alice", "ok": True, "channel": "inbox",
                    "reason": "站内通知（该用户没填邮箱）"}], \
        "⛔ 没邮箱的收件人不能表现成「发了邮件」"


def test_a_delivery_failure_is_written_back_to_the_plan(monkeypatch):
    """🔴 送不出去不许只进日志：计划行的 `last_error` 必须留下原因。"""
    from octoever.report import delivery

    plan = _make_plan(recipients=["bob@example.com"])
    s = _new_scheduler()
    monkeypatch.setattr(delivery, "deliver", lambda *a, **kw: [
        {"who": "bob@example.com", "ok": False, "reason": "SMTP 未配置（缺少账号）"}])

    asyncio.run(s._deliver(plan, _spec(), {"ok": True, "title": "t",
                                           "filename": "x.docx", "gaps": [],
                                           "attachment_id": "att1"},
                           "", "202610050800"))

    row = get_plan_store(_TID).get(plan.id)
    assert "SMTP 未配置" in (row.last_error or ""), \
        "送达失败必须留在计划行上（旧实现只打一行日志 ⇒ 用户永远不知道）"
    assert row.last_status != "failed", \
        "送达失败⛔ 不改生成状态：报告本身是成功的，两件事处置不同"


# ══════════════════════════════════════════════════════════
#  runner：证据链 / 归档 / "生成了但没归档"
# ══════════════════════════════════════════════════════════

def _wire_runner(monkeypatch, *, attachment_id="att1"):
    import octoever.report.runner as runner

    async def _fetch(ctx, metric, slot, **_kw):
        return {"ok": True, "sql": f"SELECT {metric}", "columns": ["起数"],
                "rows": [[3]], "row_count": 1}

    monkeypatch.setattr(runner, "fetch_metric", _fetch)

    # 🔴 叙述是这条链路上**唯一会出网**的一步 ⇒ 一律换替身：用例既不联网，
    # 又能把"调用方传进来的时限"留在 `narr_seen` 里给下面的用例看。
    # ⚠️ 换替身之后 `narrative_error` 必须为空 —— 这一条正是当年 `float(函数对象)`
    # 遮蔽 bug 能在测试里留下痕迹的地方（见 `test_narrative_gets_a_numeric_timeout`）。
    import octoever.report.narrative as narr_mod

    narr_seen: dict = {}

    async def _fake_write(payload, *, tenant_id, username, timeout=None, tone="",
                          enrich=None):
        narr_seen["timeout"] = timeout
        narr_seen["tenant_id"] = tenant_id
        return {p["章节"]: "写好了。" for p in payload}, ""

    monkeypatch.setattr(narr_mod, "write_narrative", _fake_write)

    recorded: list = []

    def _record(**kw):
        recorded.append(kw)
        return "run_fixture"

    import octoever.report.store as store_mod
    monkeypatch.setattr(store_mod, "record_run", _record)

    stored: list = []

    class _FakeAttachments:
        def __init__(self, tenant_id, username, conversation_id):
            self.args = (tenant_id, username, conversation_id)

        def store(self, **kw):
            stored.append((self.args, kw))
            return attachment_id

    import octoever.agent.attachments as att_mod
    monkeypatch.setattr(att_mod, "AgentAttachmentStore", _FakeAttachments)
    return recorded, stored, narr_seen


def test_scheduled_run_records_the_schedule_trigger_and_archives_the_file(monkeypatch):
    recorded, stored, _narr = _wire_runner(monkeypatch)
    from octoever.report.runner import SYSTEM_CONVERSATION_TITLE, generate_report

    out = asyncio.run(generate_report(_spec(), tenant_id=_TID, username="alice",
                                      bindings={"总览.起数": "起数"},
                                      period="2026 年第 41 周", trigger="schedule"))
    assert out["ok"] is True, out
    assert out["attachment_id"] == "att1"

    assert recorded and recorded[0]["trigger"] == "schedule", \
        "定期报告⛔ 不许落成 trigger=chat（事后分不出人点的与定时跑的）"
    assert recorded[0]["status"] == "ok"

    (tid, username, conv_id), kw = stored[0]
    assert (tid, username) == (_TID, "alice")
    assert conv_id, "归档必须落进创建者的「定期报告」会话（附件桶按会话分目录）"
    assert SYSTEM_CONVERSATION_TITLE in kw["filename"] or kw["ext"], "文件名/后缀必须落盘"


def test_a_custom_structure_is_marked_on_the_run_record(monkeypatch):
    """🔴 两行同版本号、结构却不一样，看历史的人只能猜 ⇒ 自定义的必须带 `+custom`。"""
    recorded, _stored, _narr = _wire_runner(monkeypatch)
    from octoever.report.runner import generate_report

    base = asyncio.run(generate_report(_spec(), tenant_id=_TID, username="alice",
                                       bindings={"总览.起数": "起数"}, trigger="schedule"))
    assert base["report_version"] == _spec().version
    assert recorded[0]["report_version"] == _spec().version, \
        "出厂结构的运行记录⛔ 不许也带 +custom（那样标记就失去区分力）"

    out = asyncio.run(generate_report(_spec(), tenant_id=_TID, username="alice",
                                      bindings={"总览.起数": "起数"}, trigger="schedule",
                                      custom=True))
    assert out["report_version"].endswith("+custom")
    assert recorded[1]["report_version"].endswith("+custom")


def test_generated_but_unanchored_is_not_reported_as_success(monkeypatch):
    _wire_runner(monkeypatch, attachment_id=None)
    from octoever.report.runner import generate_report

    out = asyncio.run(generate_report(_spec(), tenant_id=_TID, username="alice",
                                      bindings={"总览.起数": "起数"}, trigger="schedule"))
    assert out["ok"] is False, "附件没存下 ⇒ 用户拿不到文件，⛔ 不许回报成功"
    assert "归档" in out["error"]
    assert out["run_id"] == "run_fixture", "证据链仍然要留（报告字节确实生成过）"


def test_narrative_gets_a_numeric_timeout(monkeypatch):
    """🔴 叙述时限必须**是数**，不能是函数对象。

    2026-11-28 发现：`generate_report` 的形参 `narrative_timeout`（None = 默认）
    被同名 import `from .narrative import narrative_timeout` **在函数作用域里遮蔽** ⇒
    `narrative_timeout is None` 恒 False，`float(narrative_timeout)` 拿到函数对象抛
    `TypeError: float() argument must be ... not 'function'`。
    后果是**静默**的：报告照常生成（`ok=true`）、叙述全空，只在回执里写一行
    「叙述生成出错（TypeError）」—— 本文件下面三条真跑 `generate_report` 的用例
    当时全是绿的，因为它们从不看 `narrative_error`。这条用例补上这个判据。
    """
    _recorded, _stored, narr = _wire_runner(monkeypatch)
    from octoever.report.runner import generate_report

    out = asyncio.run(generate_report(_spec(), tenant_id=_TID, username="alice",
                                      bindings={"总览.起数": "起数"},
                                      narrative_timeout=20.0, trigger="schedule"))
    assert out["ok"] is True, out
    assert out["narrative_error"] == "", \
        f"叙述⛔ 不许带着引擎级错误回来：{out['narrative_error']}"
    assert isinstance(narr["timeout"], float) and narr["timeout"] == 20.0, \
        f"调用方给的时限要原样落到 write_narrative 上：{narr['timeout']!r}"

    # `None` = 走默认档（`narrative.narrative_timeout()`），同样必须是**数**。
    asyncio.run(generate_report(_spec("fixture2"), tenant_id=_TID, username="alice",
                                bindings={"总览.起数": "起数"}, trigger="schedule"))
    assert isinstance(narr["timeout"], float) and narr["timeout"] > 0, \
        f"默认档也必须落成一个正数：{narr['timeout']!r}"


def test_outgoing_mail_always_carries_date_and_message_id(monkeypatch):
    """🔴 缺 `Date` / `Message-ID` 是**静默**失败：`sendmail()` 照样成功、发件箱里也有，
    收件方（Gmail 一类）却会判成垃圾或直接丢弃。

    2026-10-28 用户报的正是这个形状：「`chengc_c@yeah.net` 的已发送有两条，
    对方那个 Gmail 地址那边就是没有」。⇒ 每一封走 `send_single` 的信都必须带这两个头。
    """
    import smtplib

    import octoever.utils.email_scheduler as es

    captured: dict = {}

    class _FakeSMTP:
        def __init__(self, *a, **kw):
            pass

        def starttls(self):
            pass

        def login(self, *a, **kw):
            pass

        def sendmail(self, from_addr, to, body):
            captured["raw"] = body
            captured["to"] = to

        def quit(self):
            pass

    monkeypatch.setattr(smtplib, "SMTP_SSL", _FakeSMTP)

    sched = es.EmailScheduler.__new__(es.EmailScheduler)   # 不碰磁盘上的配置
    monkeypatch.setattr(sched, "_ensure_loaded", lambda: None)
    monkeypatch.setattr(sched, "_resolve_smtp",
                        lambda: ("smtp.example.com", 465, "u@example.com", "p", "u@example.com"))

    assert sched.send_single("a@b.com", "报告：标题", "正文") == "ok"
    raw = captured["raw"]
    assert "\nDate: " in raw, "缺 Date ⇒ RFC 5322 不合规，收件方静默判垃圾"
    assert "\nMessage-ID: " in raw, "缺 Message-ID ⇒ 收件方难以去重/判定来源"
    assert captured["to"] == ["a@b.com"]


# ══════════════════════════════════════════════════════════
#  变异装置（`python scripts/mutate.py tests/test_report_schedule.py`）
# ══════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════
#  🆕 轴 C：计划级文件格式
# ══════════════════════════════════════════════════════════

def _fmt_spec(*, layout: str = "plain", cover: bool = False,
              fmt: str = "docx") -> ReportSpec:
    return ReportSpec(
        id="fmt_fx", name="夹具周报", description="", visual="business",
        sections=(SectionSpec(heading="本周概况",
                              metrics=(MetricSlot(label="起数", metric="起数"),)),),
        title_template="夹具周报（{period}）", requires_modules=("nl2sql",),
        format=fmt, layout=layout, cover=cover,
    )


def test_a_plan_format_overrides_the_template_and_empty_follows_it(monkeypatch):
    """`""` = 跟随模板（⛔ 不是"默认 docx"：模板自己是 md 时留空就该跟它）。"""
    monkeypatch.setattr(sch, "resolve_for_tenant", lambda *a, **k: (_fmt_spec(fmt="md"), ""))

    picked, err = sch.resolve_plan_spec(_TID, _make_plan(format="pdf"))
    assert err == "" and picked.format == "pdf", "计划选了格式 ⇒ 运行时必须是它"

    followed, err = sch.resolve_plan_spec(_TID, _make_plan())
    assert err == "" and followed.format == "md", "计划留空 ⇒ 继承模板（⛔ 别降成 docx）"


def test_a_plan_format_conflicting_with_layout_or_cover_is_a_clean_error(monkeypatch):
    """🔴 在 `resolve_plan_spec` 就成"人话错误"，⛔ 不让它跑到导出层才炸。"""
    monkeypatch.setattr(sch, "resolve_for_tenant",
                        lambda *a, **k: (_fmt_spec(layout="official"), ""))
    spec, err = sch.resolve_plan_spec(_TID, _make_plan(format="pdf"))
    assert spec is None and "只支持通用版式" in err

    monkeypatch.setattr(sch, "resolve_for_tenant",
                        lambda *a, **k: (_fmt_spec(cover=True), ""))
    spec, err = sch.resolve_plan_spec(_TID, _make_plan(format="md"))
    assert spec is None and "封面" in err

    # 计划显式关掉封面 ⇒ 模板那份 True 被覆盖，非 docx 就合法了（判顺序：先装帧后格式）
    spec, err = sch.resolve_plan_spec(_TID, _make_plan(format="pdf", cover=False))
    assert err == "" and spec.format == "pdf"


def test_a_plan_range_is_used_as_the_period_and_not_rederived_from_cron():
    """计划存了统计区间 ⇒ 期次**就是那一段**（`source="manual"`，⛔ 再按 cron 推）。

    🔴 两条腿必须一致：定时与「手工跑一次」都走 `_period_for` ⇒ 同一段。
    变异：`_period_for` 里丢掉 range 那支 ⇒ 红（标题会变回"上一周"）。
    """
    plan = _make_plan(cron="0 8 * * 1",
                      range_start="2026-10-01", range_end="2026-10-31")
    per = sch._period_for(plan)
    assert per.start == "2026-10-01" and per.end == "2026-10-31"
    assert per.source == "manual", "人工指定的区间⛔ 带「按计划周期推导」"
    assert per.note() == ""

    # 没配区间 ⇒ 老行为：按 cron 推上一完整周（这里是 9/28~10/4）
    plain = sch._period_for(_make_plan(cron="0 8 * * 1"))
    assert plain.source == "plan" and plain.start and plain.end


def test_an_unknown_format_stored_on_the_plan_is_a_clean_error(monkeypatch):
    """老库 / 手改库：不认识的格式不静默当 docx（那会"每期发错文件却不报错"）。"""
    monkeypatch.setattr(sch, "resolve_for_tenant", lambda *a, **k: (_fmt_spec(), ""))
    spec, err = sch.resolve_plan_spec(_TID, _make_plan(format="doc"))
    assert spec is None and "不支持" in err


MUTATIONS = [
    (
        "B1d-1 同分钟占坑去掉（跨实例双发）",
        "src/octoever/report/plan_store.py",
        '                         Model.last_fired_key != fired_key)',
        '                         Model.last_fired_key.isnot(None))',
        "tests/test_report_schedule.py::test_mark_fired_is_idempotent_within_the_same_minute",
    ),
    (
        "B1d-2 创建者失效时照跑（不判可用）",
        "src/octoever/report/scheduler.py",
        "        if not _creator_available(self._tenant_id, plan.created_by):",
        "        if False:",
        "tests/test_report_schedule.py::test_creator_missing_disables_the_plan_and_never_runs_as_system",
    ),
    (
        "B1d-3 触发方式写死 chat",
        "src/octoever/report/runner.py",
        "        trigger=trigger, status=built.status, title=built.title,",
        '        trigger="chat", status=built.status, title=built.title,',
        "tests/test_report_schedule.py::test_scheduled_run_records_the_schedule_trigger_and_archives_the_file",
    ),
    (
        "B1d-4 用户名不写收件箱（只发邮件）",
        "src/octoever/report/delivery.py",
        "            _write_inbox(tenant_id, who, name, title, body, result, dedupe_key)",
        "            pass",
        "tests/test_report_schedule.py::test_delivery_writes_inbox_for_usernames_and_mail_for_everyone",
    ),
    (
        "B1d-5 模块闸门去掉（停用模块照发）",
        "src/octoever/report/scheduler.py",
        "                if spec is not None and not self._modules_ok(spec):",
        "                if False:",
        "tests/test_report_schedule.py::test_module_off_means_no_run_and_the_plan_stays_enabled",
    ),
    (
        "B1d-6 没归档也回报成功",
        "src/octoever/report/runner.py",
        "    if att_id is None:",
        "    if False:",
        "tests/test_report_schedule.py::test_generated_but_unanchored_is_not_reported_as_success",
    ),
    (
        "B1g-5 没邮箱的收件人也算「发了邮件」",
        "src/octoever/report/delivery.py",
        '                out.append({"who": who, "ok": True, "channel": "inbox",\n'
        '                            "reason": "站内通知（该用户没填邮箱）"})',
        '                out.append({"who": who, "ok": True, "channel": "email",\n'
        '                            "reason": "站内通知（该用户没填邮箱）"})',
        "tests/test_report_schedule.py::test_a_username_without_email_is_inbox_only_not_a_sent_mail",
    ),
    (
        "B1g-6 两条腿与一条腿分不开",
        "src/octoever/report/delivery.py",
        '                        "channel": "inbox+email" if status == "ok" else "inbox",',
        '                        "channel": "email",',
        "tests/test_report_schedule.py::test_delivery_writes_inbox_for_usernames_and_mail_for_everyone",
    ),
    (
        "B2-6 定期跑不读计划里的结构",
        "src/octoever/report/scheduler.py",
        ("        spec, spec_err = resolve_for_tenant(\n"
         "            self._tenant_id, plan.report_id, plan.spec_override or None)"),
        ("        spec, spec_err = resolve_for_tenant(\n"
         "            self._tenant_id, plan.report_id, None)"),
        "tests/test_report_schedule.py::test_a_plan_runs_with_its_own_structure_not_the_factory_one",
    ),
    (
        "B2-7 结构坏了退回出厂结构跑",
        "src/octoever/report/scheduler.py",
        "        if spec is None:\n            reason = self._spec_failure(plan, spec_err)",
        ("        if spec is None:\n"
         "            spec = resolve_for_tenant(self._tenant_id, plan.report_id, None)[0]\n"
         "        if spec is None:\n            reason = self._spec_failure(plan, spec_err)"),
        "tests/test_report_schedule.py::test_a_broken_structure_fails_the_run_and_never_falls_back",
    ),
    (
        "B2-8 自定义结构不打 +custom 标记",
        "src/octoever/report/runner.py",
        '    version = f"{spec.version}+custom" if custom else spec.version',
        "    version = spec.version",
        "tests/test_report_schedule.py::test_a_custom_structure_is_marked_on_the_run_record",
    ),
    (
        "B1g-3 发信不补 Date / Message-ID",
        "src/octoever/utils/email_scheduler.py",
        '    msg["Date"] = formatdate(localtime=True)\n    msg["Message-ID"] = make_msgid()',
        "    pass",
        "tests/test_report_schedule.py::test_outgoing_mail_always_carries_date_and_message_id",
    ),
    # ── 轴 C：计划级文件格式 ──
    (
        "C1 计划格式不覆盖模板（用户选了 PDF、每期还是 docx）",
        "src/octoever/report/scheduler.py",
        "        spec = dataclasses.replace(spec, format=fmt)",
        "        pass",
        "tests/test_report_schedule.py::test_a_plan_format_overrides_the_template_and_empty_follows_it",
    ),
    (
        "C2 格式与版式冲突不拦（每期跑到导出层才失败）",
        "src/octoever/report/scheduler.py",
        '        if spec.layout != "plain" and fmt != "docx":',
        "        if False:",
        "tests/test_report_schedule.py::test_a_plan_format_conflicting_with_layout_or_cover_is_a_clean_error",
    ),
    (
        "C3 不认识的格式静默当 docx",
        "src/octoever/report/scheduler.py",
        "        if fmt not in REPORT_FORMATS:",
        "        if False:",
        "tests/test_report_schedule.py::test_an_unknown_format_stored_on_the_plan_is_a_clean_error",
    ),
    (
        "B3d-2 计划配了区间仍按 cron 推（定时报告每期都写「上一周」）",
        "src/octoever/report/scheduler.py",
        "    window = _plan_range(plan)\n    if window:",
        "    window = _plan_range(plan)\n    if False:",
        "tests/test_report_schedule.py::test_a_plan_range_is_used_as_the_period_and_not_rederived_from_cron",
    ),
    # ── 🆕 F-4③：邮件另附 PDF 版 ──
    (
        "F4-1 邮件漏掉 PDF 副本（正文写着「另附 PDF」、附件里只有 docx）",
        "src/octoever/report/delivery.py",
        "    attachments = [a for a in (attachment, pdf_copy) if a]",
        "    attachments = [a for a in (attachment,) if a]",
        "tests/test_report_schedule.py::test_scheduled_mail_carries_the_pdf_copy",
    ),
    (
        "F4-2 没有收件人也照样渲 PDF（每期白跑一次浏览器）",
        "src/octoever/report/scheduler.py",
        "            pdf_copy=bool(plan.recipients),",
        "            pdf_copy=True,",
        "tests/test_report_schedule.py::test_scheduled_run_asks_for_a_pdf_copy_only_when_someone_will_get_the_mail",
    ),
]


# ── 批 B：计划级视觉档 ────────────────────────────────────────

def test_a_plan_visual_overrides_the_template_default(monkeypatch):
    """计划选了风格 ⇒ 覆盖模板默认；`""` ⇒ **跟随模板**（⛔ 不是"不加视觉层"）。"""
    plan = _make_plan(visual="gov")

    def _fake_resolve(_tid, rid, ov=None):
        # 模板自己声明了 business —— 计划留空时它必须活下来
        return (ReportSpec(
            id=rid, name="夹具周报", description="", visual="business",
            sections=(SectionSpec(heading="本周概况",
                                  metrics=(MetricSlot(label="起数", metric="起数"),)),),
            title_template="夹具周报（{period}）",
            requires_modules=("nl2sql",),
        ), "")

    monkeypatch.setattr(sch, "resolve_for_tenant", _fake_resolve)
    monkeypatch.setattr(sch, "_creator_available", lambda *a: True)
    got: list = []

    async def _gen(spec, **kw):
        got.append(spec.visual)
        return {"ok": True, "status": "ok", "error": "", "title": "t"}

    monkeypatch.setattr(sch, "generate_report", _gen)

    async def _no_deliver(*a, **kw):
        pass

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _no_deliver)

    asyncio.run(_new_scheduler()._run(plan, "202610050801"))
    assert got == ["gov"], "计划选了 gov ⇒ 运行时必须是 gov"


def test_an_empty_plan_visual_keeps_the_template_one(monkeypatch):
    plan = _make_plan()          # visual 默认 ""

    def _fake_resolve(_tid, rid, ov=None):
        return (ReportSpec(
            id=rid, name="夹具周报", description="", visual="business",
            sections=(SectionSpec(heading="本周概况",
                                  metrics=(MetricSlot(label="起数", metric="起数"),)),),
            title_template="夹具周报（{period}）", requires_modules=("nl2sql",),
        ), "")

    monkeypatch.setattr(sch, "resolve_for_tenant", _fake_resolve)
    monkeypatch.setattr(sch, "_creator_available", lambda *a: True)
    got: list = []

    async def _gen(spec, **kw):
        got.append(spec.visual)
        return {"ok": True, "status": "ok", "error": "", "title": "t"}

    monkeypatch.setattr(sch, "generate_report", _gen)

    async def _no_deliver(*a, **kw):
        pass

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _no_deliver)

    asyncio.run(_new_scheduler()._run(plan, "202610050802"))
    assert got == ["business"], "计划留空 ⇒ 继承模板（⛔ 别降成空）"


def test_a_plan_cover_overrides_and_null_follows_the_template(monkeypatch):
    """🆕 批 C：三态 —— `None` = 跟随模板，⛔ 不是"关掉"。"""
    import dataclasses

    got: list = []

    def _fake_resolve(_tid, rid, ov=None):
        return (dataclasses.replace(
            _cover_fixture(), cover=True), "")

    monkeypatch.setattr(sch, "resolve_for_tenant", _fake_resolve)
    monkeypatch.setattr(sch, "_creator_available", lambda *a: True)

    async def _gen(spec, **kw):
        got.append(spec.cover)
        return {"ok": True, "status": "ok", "error": "", "title": "t"}

    monkeypatch.setattr(sch, "generate_report", _gen)

    async def _no_deliver(*a, **kw):
        pass

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _no_deliver)

    follow = _make_plan()                    # cover 默认 None
    asyncio.run(_new_scheduler()._run(follow, "202610050803"))
    off = _make_plan()
    off.cover = False
    asyncio.run(_new_scheduler()._run(off, "202610050804"))

    assert got == [True, False], "None ⇒ 继承模板的 True；显式 False ⇒ 真的关掉"


def _cover_fixture():
    from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

    return ReportSpec(
        id="cover_fx", name="夹具周报", description="", visual="business",
        sections=(SectionSpec(heading="本周概况",
                              metrics=(MetricSlot(label="起数", metric="起数"),)),),
        title_template="夹具周报（{period}）", requires_modules=("nl2sql",),
    )


# ══════════════════════════════════════════════════════════
#  🆕 批 C②：没跑成时**通知创建者**（不是只通知收件人）
# ══════════════════════════════════════════════════════════

def _wire_failing_run(monkeypatch, *, status: str = "failed", gaps=None):
    """取数与送达都换成替身：这条用例只关心**铃铛**里多没多一条。"""
    monkeypatch.setattr(sch, "resolve_for_tenant",
                        lambda _tid, rid, ov=None: (_spec(), ""))
    monkeypatch.setattr(sch, "_creator_available", lambda *a: True)

    async def _gen(spec, **kw):
        # `ok` 只表示"文件生成出来了"；`partial` 也是 `ok=True`（见 `runner.generate_report`）。
        return {"ok": status in ("ok", "partial"), "status": status, "run_id": "run-1",
                "title": "夹具周报", "error": "" if status != "failed" else "取数失败：连接超时",
                "gaps": list(gaps or []), "attachment_id": ""}

    monkeypatch.setattr(sch, "generate_report", _gen)

    async def _no_deliver(*a, **kw):
        return None

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _no_deliver)


def _inbox(owner: str) -> list:
    from octoever.alerts.inbox import NotificationInbox

    return NotificationInbox(_TID, owner).list(page_size=50)["items"]


def test_a_failed_run_notifies_the_creator_even_when_not_a_recipient(monkeypatch):
    """🔴 创建者不在收件人里 ⇒ 今天他**永远不知道**这份计划一直在失败。
    变异：`_notify_creator` 整个不调 ⇒ 这条变红。"""
    _wire_failing_run(monkeypatch)
    plan = _make_plan(recipients=["bob"])
    asyncio.run(_new_scheduler()._run(plan, "202610300800"))

    items = _inbox("alice")
    assert len(items) == 1, items
    assert "没跑成" in items[0]["title"]
    assert "取数失败：连接超时" in items[0]["body"]
    assert _inbox("bob") == [], "收件人那条是 `deliver` 的事，这里已替身掉"


def test_a_partial_run_also_notifies_and_names_the_gap_count(monkeypatch):
    """「有槽位缺数据」⛔ 也算失败通知的一档 —— 报告出来了但数不全，收件人照收，
    创建者更该知道。"""
    _wire_failing_run(monkeypatch, status="partial",
                      gaps=[{"section": "总览", "slot": "起数"}])
    plan = _make_plan(recipients=["bob"])
    asyncio.run(_new_scheduler()._run(plan, "202610300801"))

    items = _inbox("alice")
    assert len(items) == 1, items
    assert "缺数据" in items[0]["title"]
    assert "缺数据的槽位 1 个" in items[0]["body"]


def test_a_successful_run_writes_no_notification(monkeypatch):
    """成功不打扰：`ok` 还发"失败提醒"就是狼来了。"""
    _wire_failing_run(monkeypatch, status="ok")
    plan = _make_plan(recipients=["bob"])
    asyncio.run(_new_scheduler()._run(plan, "202610300802"))
    assert _inbox("alice") == []


def test_switching_it_off_really_silences_it(monkeypatch):
    """`notify_on_failure=False` 是**有效值**（变异：判据写成 truthy ⇒ 关不掉）。"""
    _wire_failing_run(monkeypatch)
    plan = _make_plan(recipients=["bob"], notify_on_failure=False)
    asyncio.run(_new_scheduler()._run(plan, "202610300803"))
    assert _inbox("alice") == []


def test_no_second_notification_when_the_creator_is_a_recipient(monkeypatch):
    """创建者自己在收件人里 ⇒ `deliver` 已经给他写过一条（标题里就有原因），
    ⛔ 再写一条只是同一个事实在铃铛里出现两次。"""
    _wire_failing_run(monkeypatch)
    plan = _make_plan(recipients=["alice"])
    asyncio.run(_new_scheduler()._run(plan, "202610300804"))
    assert _inbox("alice") == []


# ══════════════════════════════════════════════════════════
#  🆕 F-4③：定时邮件另附 PDF 版
# ══════════════════════════════════════════════════════════

def test_scheduled_run_asks_for_a_pdf_copy_only_when_someone_will_get_the_mail(monkeypatch):
    """有收件人才渲 PDF —— 没人的计划渲出来只有自己看得见（还白跑一次浏览器）。"""
    from octoever.report.spec import MetricSlot, ReportSpec, SectionSpec

    def _fake_resolve(_tid, rid, ov=None):
        return (ReportSpec(
            id=rid, name="夹具周报", description="",
            sections=(SectionSpec(heading="本周概况",
                                  metrics=(MetricSlot(label="起数", metric="起数"),)),),
            title_template="夹具周报（{period}）",
            requires_modules=("nl2sql",),
        ), "")

    monkeypatch.setattr(sch, "resolve_for_tenant", _fake_resolve)
    monkeypatch.setattr(sch, "_creator_available", lambda *a: True)

    async def _no_deliver(*a, **kw):
        pass

    monkeypatch.setattr(sch.ReportScheduler, "_deliver", _no_deliver)
    got: list = []

    async def _gen(spec, **kw):
        got.append(kw.get("pdf_copy"))
        return {"ok": True, "status": "ok", "error": "", "title": "t"}

    monkeypatch.setattr(sch, "generate_report", _gen)

    asyncio.run(_new_scheduler()._run(_make_plan(recipients=["a@b.com"]), "202611070801"))
    asyncio.run(_new_scheduler()._run(_make_plan(recipients=[]), "202611070802"))
    assert got == [True, False], "有收件人 ⇒ 要 PDF 副本；没有 ⇒ 不渲（⛔ 恒 True 是白花钱）"


def test_scheduled_mail_carries_the_pdf_copy(monkeypatch):
    """一封邮件带两份（原件 + PDF），且正文**如实**写明另附了 PDF。"""
    import octoever.alerts.inbox as inbox_mod
    import octoever.utils.email_scheduler as es
    from octoever.report import delivery

    class _Inbox:
        def __init__(self, tenant_id, owner):
            pass

        def add(self, item):
            return True

    monkeypatch.setattr(inbox_mod, "NotificationInbox", _Inbox)
    monkeypatch.setattr(delivery, "load_attachment", lambda *a, **k: ("r.docx", b"PK\x03\x04"))
    monkeypatch.setattr(delivery, "load_pdf_copy", lambda *a, **k: ("r.pdf", b"%PDF-"))
    mails: list = []

    class _Smtp:
        def send_single(self, to, subject, body, attachment=None, *, attachments=None):
            mails.append((subject, body, list(attachments or [])))
            return "ok"

    monkeypatch.setattr(es, "get_email_scheduler", lambda _tid: _Smtp())

    out = delivery.deliver(
        _TID, name="周报", error="", recipients=["bob@example.com"], owner="alice",
        dedupe_key="k",
        result={"ok": True, "title": "周报", "filename": "r.docx"})
    assert out == [{"who": "bob@example.com", "ok": True, "channel": "email", "reason": ""}]
    _subject, body, atts = mails[0]
    assert [n for n, _ in atts] == ["r.docx", "r.pdf"], "原件在前、PDF 在后"
    assert "另附 PDF 版" in body


def test_pdf_copy_failure_is_told_in_the_body_not_hidden():
    """PDF 没做成 ⇒ 正文写原因（⛔ 不写「另附 PDF」让人翻遍附件找不到）。"""
    from octoever.report import delivery

    title, body = delivery.build_body(
        name="周报", error="", owner="alice", has_attachment=True, has_pdf=False,
        pdf_error="RuntimeError: chromium 没装",
        result={"ok": True, "title": "周报", "filename": "r.docx"})
    assert "另附 PDF" not in body
    assert "PDF 版没生成" in body and "chromium" in body
