"""自动研判计划（A9）：cron 值域 / 计划归一并落 / 运行台账的来源列 / 每日上限。

判据集中在五处**会静默错**的地方：

1. `is_valid_cron` 放行星期 0（周日）⇒ 计划永不触发，而界面显示「已启用」；
2. `clean_plan` 把 `value` 只留在表单形状（`normalize_seeds` 只认 `id`）⇒ 种子静默为空；
3. `_items_ref` 返回新列表却没赋回 ⇒ 新增计划静默丢失（201/200 都能是绿的）；
4. 台账的 `trigger` / `plan_id` 没落到真列 ⇒ 驾驶舱把自动跑的分进手工口径；
5. 每日上限按 tick 数而不是台账数 ⇒ 计划在同一天无限跑（每次都花模型钱）。

⚠️ 只跑本文件：`pytest tests/test_investigation_plans.py --no-cov`
（覆盖率门 45% 是为全量设的）。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

TENANT = "t_a9_plans"


@pytest.fixture(autouse=True)
def _seed_tenant():
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == TENANT).first()
        if row is None:
            session.add(Tenant(tenant_id=TENANT, name=TENANT, database_url=""))
            session.commit()
    finally:
        session.close()
    _wipe_plans()
    _wipe_runs()
    yield
    _wipe_plans()
    _wipe_runs()


def _wipe_plans(tenant: str = TENANT) -> None:
    """把该租户的计划键清成空（⛔ 别整行删 Tenant：其他用例可能共用库）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        row = session.query(Tenant).filter(Tenant.tenant_id == tenant).first()
        if row is not None:
            from octoever.utils.tenant_config_store import _get_tenant_lock

            with _get_tenant_lock(tenant):
                cfg = dict(row.config or {})
                cfg.pop("investigation_plans", None)
                row.config = cfg
                session.commit()
    finally:
        session.close()


def _wipe_runs() -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.utilities import EntityGraphRun

    session = get_meta_session()
    try:
        session.query(EntityGraphRun).filter(
            EntityGraphRun.tenant_id == TENANT).delete(synchronize_session=False)
        session.commit()
    finally:
        session.close()


def _raw_plan_dict(**kw) -> dict:
    base = {"name": "每日涉案人员", "question": "最近一天有哪些新增关联",
            "cron": "30 7 * * *"}
    base.update(kw)
    return base


def _clean(**kw):
    from octoever.utils.investigation_plan_store import clean_plan

    return clean_plan(_raw_plan_dict(**kw))


# ── 1. cron 值域 ─────────────────────────────────────────────


class TestCronValidation:
    @pytest.mark.parametrize("cron", [
        "30 7 * * *", "0 9 * * 1-5", "*/15 * * * *", "0 0 1 * *",
        "5 4 * * 7",  # 周日写 7（本仓唯一合法写法）
    ])
    def test_合法(self, cron):
        from octoever.utils.cron import is_valid_cron
        assert is_valid_cron(cron)

    @pytest.mark.parametrize("cron", [
        "", "30 7 * *", "30 7 * * * *",       # 字段数不对
        "60 * * * *", "0 24 * * *", "0 0 0 * *", "0 0 * 13 *",
        "a b c d e", "1,,2 * * * *", "*/0 * * * *",
    ])
    def test_非法(self, cron):
        from octoever.utils.cron import is_valid_cron
        assert not is_valid_cron(cron)

    def test_星期零判非法(self):
        """🔴 本仓 `cron_match` 用 `tm_wday + 1`（1..7）⇒ 0 永远不会触发。

        放行 0 = 给用户一条永不触发的计划且零报错 —— 必须挡在保存时。
        """
        from octoever.utils.cron import is_valid_cron
        assert not is_valid_cron("0 9 * * 0")
        assert is_valid_cron("0 9 * * 7")


# ── 2. 计划归一 ──────────────────────────────────────────────


class TestCleanPlan:
    def test_最小形状与默认值(self):
        plan = _clean()
        assert plan["id"].startswith("p") and len(plan["id"]) > 1
        assert plan["cron"] == "30 7 * * *"
        assert plan["max_runs_per_day"] == 1          # 默认每天 1 次
        assert plan["enabled"] is True
        assert plan["seeds"] == []
        assert plan["last_fired_key"] == ""           # 还没跑过 ⛔ 别写 ok

    def test_种子_value收成id且去重(self):
        plan = _clean(seeds=[
            {"type": "phone", "value": "13800000000"},
            {"type": "phone", "id": "13800000000", "label": "张三"},
            {"type": "", "id": "x"},
            {"type": "id_card", "id": "3301"},
        ])
        assert plan["seeds"] == [
            {"type": "phone", "id": "13800000000", "label": "13800000000"},
            {"type": "id_card", "id": "3301", "label": "3301"},
        ]

    @pytest.mark.parametrize("kw, hint", [
        ({"name": ""}, "名称"),
        ({"question": ""}, "问题"),
        ({"cron": "0 9 * * 0"}, "触发时间"),
    ])
    def test_不合法抛ValueError(self, kw, hint):
        with pytest.raises(ValueError, match=hint):
            _clean(**kw)

    def test_每日次数夹到1到24(self):
        assert _clean(max_runs_per_day=0)["max_runs_per_day"] == 1
        assert _clean(max_runs_per_day=999)["max_runs_per_day"] == 24


# ── 3. 落库与 CRUD（走真实 Tenant.config）────────────────────


class TestPlanStore:
    def test_新建能读回_再改不重复(self):
        from octoever.utils.investigation_plan_store import get_plan_store

        store = get_plan_store(TENANT)
        plan = _clean()
        assert store.upsert_plan(TENANT, plan) is not None
        got = store.list_plans(TENANT)
        assert len(got) == 1 and got[0]["id"] == plan["id"]

        plan2 = dict(got[0], name="改名后")
        store.upsert_plan(TENANT, plan2)
        got = store.list_plans(TENANT)
        assert len(got) == 1 and got[0]["name"] == "改名后"

    def test_删除(self):
        from octoever.utils.investigation_plan_store import get_plan_store

        store = get_plan_store(TENANT)
        plan = _clean()
        store.upsert_plan(TENANT, plan)
        assert store.delete_plan(TENANT, plan["id"]) is True
        assert store.list_plans(TENANT) == []
        assert store.delete_plan(TENANT, plan["id"]) is False

    def test_超过上限抛且不落(self):
        from octoever.utils import investigation_plan_store as mod

        store = mod.get_plan_store(TENANT)
        for i in range(mod.MAX_PLANS):
            store.upsert_plan(TENANT, _clean(name=f"计划{i}"))
        assert len(store.list_plans(TENANT)) == mod.MAX_PLANS
        with pytest.raises(ValueError, match="上限"):
            store.upsert_plan(TENANT, _clean(name="第 21 条"))
        assert len(store.list_plans(TENANT)) == mod.MAX_PLANS

    def test_畸形条目丢弃不挡整份列表(self):
        from octoever.models.base import get_meta_session
        from octoever.models.core import Tenant
        from octoever.utils.investigation_plan_store import get_plan_store

        store = get_plan_store(TENANT)
        store.upsert_plan(TENANT, _clean(name="好计划"))
        session = get_meta_session()
        try:
            row = session.query(Tenant).filter(Tenant.tenant_id == TENANT).first()
            cfg = dict(row.config or {})
            cfg["investigation_plans"] = cfg["investigation_plans"] + ["垃圾", {"no_id": 1}]
            row.config = cfg
            session.commit()
        finally:
            session.close()
        items = store.list_plans(TENANT)
        assert [p["name"] for p in items] == ["好计划"]

    def test_mark_fired同分钟只成一次(self):
        from octoever.utils.investigation_plan_store import get_plan_store

        store = get_plan_store(TENANT)
        plan = _clean()
        store.upsert_plan(TENANT, plan)
        assert store.mark_fired(TENANT, plan["id"], "202611220730") is True
        assert store.mark_fired(TENANT, plan["id"], "202611220730") is False
        assert store.get_plan(TENANT, plan["id"])["last_fired_key"] == "202611220730"

    def test_finish与disable只改状态键(self):
        from octoever.utils.investigation_plan_store import get_plan_store

        store = get_plan_store(TENANT)
        plan = _clean()
        store.upsert_plan(TENANT, plan)
        store.finish(TENANT, plan["id"], status="failed", error="数据源不可用",
                     run_at="2026-11-22T07:30:00")
        got = store.get_plan(TENANT, plan["id"])
        assert got["last_status"] == "failed"
        assert got["last_error"] == "数据源不可用"
        assert got["name"] == plan["name"]          # 其他键不动

        store.disable(TENANT, plan["id"], reason="创建者已离开")
        got = store.get_plan(TENANT, plan["id"])
        assert got["enabled"] is False
        assert got["last_error"] == "创建者已离开"


# ── 4. 台账来源列 ────────────────────────────────────────────


class TestRunLedgerSource:
    def test_record写入trigger与plan_id(self):
        from octoever.utils.entity_graph_run_store import recent, record

        row = record(tenant_id=TENANT, username="u1", question="q",
                     trigger="schedule", plan_id="p123",
                     done={"termination": {"reason": "complete"}, "stats": {},
                           "steps": []})
        assert row is not None
        item = recent(TENANT)["items"][0]
        assert item["trigger"] == "schedule"
        assert item["plan_id"] == "p123"

    def test_缺省trigger是manual(self):
        from octoever.utils.entity_graph_run_store import recent, record

        record(tenant_id=TENANT, question="q", done={})
        assert recent(TENANT)["items"][0]["trigger"] == "manual"

    def test_iter_events的记账漏斗会带上来源(self):
        """🔴 判据必须**走真实接缝**（`session._record_run`），⛔ 只测 store。

        `getattr(ctx, "trigger", "manual")` 这种写法对字段名写错是零报错的
        —— 字段名钉在这里的断言上，改名会当场红。
        """
        from octoever.utils.entity_graph_run_store import recent
        from octoever.entity_graph import session as eg_session

        ctx = SimpleNamespace(tenant_id=TENANT, username="u2", request_id="r1",
                              question="q", datasource_id="", db_name="",
                              trigger="schedule", plan_id="p999")
        pack = SimpleNamespace(pack_id="public-security", version="v1")
        eg_session._record_run(ctx, pack, {"termination": {"reason": "complete"},
                                           "stats": {}, "steps": []})
        item = recent(TENANT)["items"][0]
        assert item["trigger"] == "schedule"
        assert item["plan_id"] == "p999"

    def test_count_since按计划数(self):
        from octoever.utils.entity_graph_run_store import count_since, record
        from datetime import datetime, timedelta

        since = datetime.now() - timedelta(hours=1)
        record(tenant_id=TENANT, trigger="manual", plan_id="pA", done={})
        record(tenant_id=TENANT, trigger="schedule", plan_id="pA", done={})
        record(tenant_id=TENANT, trigger="schedule", plan_id="pB", done={})
        assert count_since(TENANT, "pA", since) == 2   # 手工那次也算（真花钱）
        assert count_since(TENANT, "pB", since) == 1
        assert count_since(TENANT, "", since) == 0
        old = datetime.now() - timedelta(days=2)
        assert count_since(TENANT, "pA", old) == 2


# ── 5. 调度器的两道闸 ────────────────────────────────────────


class TestSchedulerGates:
    def test_每日上限按台账数(self):
        from octoever.entity_graph.scheduler import get_investigation_scheduler
        from octoever.utils.entity_graph_run_store import record

        sch = get_investigation_scheduler(TENANT)
        plan = {"id": "pCap", "max_runs_per_day": 1}
        assert sch._over_daily_cap(plan) is False
        record(tenant_id=TENANT, trigger="schedule", plan_id="pCap", done={})
        assert sch._over_daily_cap(plan) is True

    def test_创建者不在即判不可用(self):
        """🔴 ⛔ 回落系统身份：返回 `None` 让调用方停用计划。"""
        from octoever.entity_graph.scheduler import creator_identity

        assert creator_identity(TENANT, "") is None
        assert creator_identity(TENANT, "no_such_user_a9") is None

    @pytest.mark.asyncio
    async def test_试跑已在本计划上跑时不再起一个(self):
        from octoever.entity_graph.scheduler import get_investigation_scheduler

        sch = get_investigation_scheduler(TENANT)
        sch._running.add("pBusy")
        try:
            out = await sch.run_now({"id": "pBusy"})
        finally:
            sch._running.discard("pBusy")
        assert out == {"started": False, "reason": "already_running"}


# ── 6. 端点（走真实路由 + 真实闸门）──────────────────────────


def _client(username: str = "a9_user", role: str = "analyst"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _ensure_tenant(tenant: str) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant

    session = get_meta_session()
    try:
        if session.query(Tenant).filter(Tenant.tenant_id == tenant).first() is None:
            session.add(Tenant(tenant_id=tenant, name=tenant, database_url=""))
            session.commit()
    finally:
        session.close()


class TestPlanEndpoints:
    def setup_method(self):
        _ensure_tenant("default")
        _wipe_plans("default")

    def teardown_method(self):
        _wipe_plans("default")

    def test_新建列表删除(self):
        c = _client()
        r = c.post("/api/v1/investigation/plans", json=_raw_plan_dict(
            seeds=[{"type": "phone", "id": "13800000000"}]))
        assert r.status_code == 200, r.text
        plan = r.json()["item"]
        # 🔴 创建者由**服务端**取当前用户，⛔ 不接请求体里的值。
        assert plan["created_by"] == "a9_user"
        assert plan["seeds"][0]["id"] == "13800000000"

        body = c.get("/api/v1/investigation/plans").json()
        assert body["max_plans"] >= 1
        assert [p["id"] for p in body["items"]] == [plan["id"]]

        assert c.delete(f"/api/v1/investigation/plans/{plan['id']}").status_code == 200
        assert c.delete(f"/api/v1/investigation/plans/{plan['id']}").status_code == 404

    def test_更新保留创建者与调度状态(self):
        from octoever.utils.investigation_plan_store import get_plan_store

        c = _client()
        plan = c.post("/api/v1/investigation/plans", json=_raw_plan_dict()).json()["item"]
        store = get_plan_store("default")
        store.mark_fired("default", plan["id"], "202611220730")

        r = c.post("/api/v1/investigation/plans", json={
            **_raw_plan_dict(name="改过名"), "id": plan["id"],
            # ⚠️ 请求体里塞一个别的创建者：更新路径必须原样保留旧值。
            "created_by": "attacker",
        })
        assert r.status_code == 200, r.text
        got = r.json()["item"]
        assert got["name"] == "改过名"
        assert got["created_by"] == "a9_user"
        assert got["last_fired_key"] == "202611220730"

    def test_坏cron当场400(self):
        r = _client().post("/api/v1/investigation/plans",
                           json=_raw_plan_dict(cron="0 9 * * 0"))  # 周日写 0
        assert r.status_code == 400
        assert "触发时间" in r.json()["detail"]

    def test_更新不存在的计划404(self):
        r = _client().post("/api/v1/investigation/plans",
                           json={**_raw_plan_dict(), "id": "p_nope"})
        assert r.status_code == 404

    def test_试跑不存在的计划404(self):
        assert _client().post(
            "/api/v1/investigation/plans/p_nope/run").status_code == 404
