"""真·单行持续任务（crawl_continuous_schedule）测试 —— 折叠边界 = 仅定时轮次。

语义定稿（2026-09-05）：
- crawl_runs 一条 `continuous=1` 常驻父行并多轮（schedule / schedule_retry 轮次复用父行累加）；
  manual「立即抓取」每次照旧 `continuous=0` 独立新行；
- 每轮在 `crawl_run_rounds` 账本记一行（round_of = 父行 id）；
- **occurrences** = continuous=0 的 crawl_runs 行 ∪ crawl_run_rounds 全部行；
  父行（累计行）不是 occurrence，绝不冒充"一次执行"进时间线/配额/日图；
- 失败自动重试退避在**父行单行上累加** retry_count，不新增任务行；
- `mark_stale` 只清 `running & finished_at IS NULL`（崩溃残留）→ resting 父行不被误判；
- 未落库父行导出 = 每轮留存快照（同 task_id=父行）按 source_ref 合成整份累积。

meta 库由 conftest 自动重定向临时 SQLite 并在每个测试前清空，此处补回 default 租户行。
"""

import asyncio
import json
from datetime import datetime, timedelta

import pytest
import sqlalchemy as sa

from octoever.crawl.runs_store import (
    claim_due_retry,
    delete_runs,
    find_continuous_run,
    finish_continuous_round,
    finish_run,
    get_run,
    list_occurrences,
    list_runs,
    mark_stale_runs,
    reschedule_retry,
    start_continuous_round,
    start_run,
)
from octoever.crawl.source_store import STATUS_APPROVED, get_crawl_source_store
from octoever.crawl.versioning import (
    all_snapshots_for_task,
    merge_rows_by_ref,
    record_snapshot,
)
from octoever.models.base import get_meta_session
from octoever.models.core import Tenant

T = "default"


@pytest.fixture(autouse=True)
def _seed_tenant():
    session = get_meta_session()
    session.add(Tenant(tenant_id=T, name=T, database_url=""))
    session.commit()
    session.close()


@pytest.fixture(autouse=True)
def _jwt_secret(monkeypatch):
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", "test-secret-continuous")


def _approved_source(source_id="cs_ct", **over):
    """建草稿源 → 提交 → 自动检查通过 → 批准（approved + enabled），供在用判定/调度走查。

    source_store.create 自生成随机源 id（不受 item 内 source_id 键影响），故调用方须用
    返回 dict 的 it["id"]（持续父行也必须以真实源 id 建，否则在用判定会失配）。
    """
    store = get_crawl_source_store()
    item = {
        "name": "持续源", "type": "list_page",
        "seeds": ["https://example.gov.cn/list"],
        "allowed_domains": ["example.gov.cn"],
        "parse": {"selector": "li.item a", "content_selector": "", "pagination": ""},
        "fields": ["title", "url"],
        "schedule": {"type": "daily", "hour": 8},
        "enabled": True,
    }
    item.update(over)
    src = store.create(T, item, "tester")
    store.submit(T, src["id"])
    store.finish_check(T, src["id"], {"ok": True, "items": []})
    store.approve(T, src["id"], "admin")
    return store.get(T, src["id"])


def _open_round(source_id="cs_ct", trigger="schedule", reserve=0):
    """开一轮持续任务，返回 (run_id, round_id, round_no)。"""
    return start_continuous_round(T, source_id, "持续源",
                                  trigger=trigger, reserve_fetched=reserve)


# ───────────────────────── 存储层：累加 / occurrences / 独立 manual ─────────────────────────

class TestContinuousStore:
    def test_three_schedule_rounds_one_parent_row(self):
        """连续三轮 schedule：仅 1 条 continuous 父行（rounds=3、累计 fetched/produced、最近轮终局），
        账本 3 行；occurrences = 账本 3 行 ∪ manual 行，父行绝不出现。"""
        res = _open_round()
        run_id = res["run_id"]
        assert res["round_no"] == 1
        finish_continuous_round(run_id, res["round_id"], status="success", fetched=5, produced=3)
        for fetch, prod, status in [(2, 1, "success"), (4, 2, "error")]:
            r = _open_round()
            assert r["run_id"] == run_id, "轮次必须复用同一父行"
            finish_continuous_round(run_id, r["round_id"], status=status,
                                    fetched=fetch, produced=prod, error=("超时" if status == "error" else ""))

        p = get_run(T, run_id)
        assert p["continuous"] is True and p["rounds"] == 3
        assert p["fetched"] == 11 and p["produced"] == 6
        assert p["status"] == "error" and p["trigger"] == "schedule"
        assert p["finished_at"] and p["error"] == "超时"
        assert find_continuous_run(T, "cs_ct")["id"] == run_id

        # lines 视图：父行只出现一次
        items, total = list_runs(T)
        assert total == 1 and items[0]["id"] == run_id

        # occurrences：只有账本 3 行，父行（累计行）不是 occurrence
        occ, occ_total = list_occurrences(T)
        assert occ_total == 3 and len(occ) == 3
        assert all(o["round_of"] == run_id and not o["continuous"] for o in occ)
        assert sorted(o["rounds"] for o in occ) == [1, 2, 3]
        assert sorted(o["round_no"] for o in occ) == [1, 2, 3]

        # manual 立即抓取 = 独立新行，不并入父行、不改父行
        m = start_run(T, "cs_ct", "持续源", "manual")
        finish_run(m, status="success", fetched=9, produced=9)
        items2, total2 = list_runs(T)
        assert total2 == 2 and {x["id"] for x in items2} == {run_id, m}
        occ2, occ_total2 = list_occurrences(T)
        assert occ_total2 == 4  # 3 账本轮 + 1 manual
        man = next(x for x in occ2 if x["id"] == m)
        assert "round_of" not in man and man["continuous"] is False
        p2 = get_run(T, run_id)
        assert p2["rounds"] == 3 and p2["produced"] == 6, "manual 行不得污染父行累计"

    def test_occurrences_source_and_time_filter(self):
        """occurrences 过滤：source_id / status / time（1h|24h|7d）按账本轮 own started_at 生效。"""
        from octoever.models.crawl import CrawlRound

        r1 = _open_round()
        finish_continuous_round(r1["run_id"], r1["round_id"], status="success",
                                fetched=3, produced=3)
        r2 = _open_round()
        finish_continuous_round(r2["run_id"], r2["round_id"], status="success",
                                fetched=2, produced=2)
        run_id = r1["run_id"]
        # 回拨第一轮 started_at → 2 天前（模拟今天之前的老轮次）
        session = get_meta_session()
        session.query(CrawlRound).filter(CrawlRound.id == r1["round_id"]).update(
            {"started_at": datetime.now() - timedelta(days=2)})
        session.commit()
        session.close()

        m = start_run(T, "cs_other", "别的源", "manual")
        finish_run(m, status="success", fetched=1, produced=1)

        # source 过滤只回该源 occurrences（老轮 2 天前仍在窗口内）→ 该源 2 账本轮
        only, tot = list_occurrences(T, source_id="cs_ct")
        assert tot == 2 and all(x["source_id"] == "cs_ct" for x in only)
        # time=24h：老轮被排除 → 剩 1 账本轮 + manual（源不同，一共 2）
        recent, tot_recent = list_occurrences(T, time_range="24h")
        assert tot_recent == 2 and all(x["round_of"] == run_id for x in recent if "round_of" in x)
        # time=7d：老轮（2 天前 < 7 天）回来 → 3
        week, tot_week = list_occurrences(T, time_range="7d")
        assert tot_week == 3
        # status 过滤：无 error occurrence
        assert list_occurrences(T, status="error")[1] == 0
        # 父行（continuous 累计行）不是 occurrence：按 run_id 查任务仍只有父行本身
        assert list_runs(T)[1] == 2  # 父行 + manual

    def test_round_outcomes_persisted_on_occurrence(self):
        """成功率持久化（连续轮）：finish_continuous_round 把每轮 quality_flags.outcomes 写进账本轮，
        occurrences 携带 → 前端按轮聚合成功率；父行（累计行）不进 occurrences 不双计。"""
        res = _open_round()
        run_id, round_id, round_no = res["run_id"], res["round_id"], res["round_no"]
        finish_continuous_round(run_id, round_id, status="success", fetched=100, produced=80,
                                quality_flags=json.dumps(
                                    {"empty": False, "outcomes": {"ok": 95, "http_5xx": 5}},
                                    ensure_ascii=False))
        occ, occ_total = list_occurrences(T)
        assert occ_total == 1
        r = occ[0]
        assert r["round_of"] == run_id and r["round_no"] == round_no and not r["continuous"]
        assert r["quality_flags"]["outcomes"] == {"ok": 95, "http_5xx": 5}
        # 父行质量也刷新（最近一轮终局），但不以 occurrence 出现
        p = get_run(T, run_id)
        assert p["quality_flags"]["outcomes"] == {"ok": 95, "http_5xx": 5}
        assert all(not o["continuous"] for o in occ)

    def test_retry_reuses_parent_no_new_row(self):
        """错误轮布防在父行单行（retry_count+1/next_retry_at），调度轮不得抢重试排期中父行；
        claim 后重试轮复用同一父行，不新增 crawl_runs 行。"""
        policy = {"max_retries": 3, "base_seconds": 60, "cap_seconds": 300}
        res = _open_round()
        run_id = res["run_id"]
        ret = finish_continuous_round(run_id, res["round_id"], status="error",
                                      fetched=5, produced=0, error="连接失败", retry_policy=policy)
        assert ret["scheduled"] is True and ret["retry_count"] == 1 and ret["next_retry_at"]

        p = get_run(T, run_id)
        assert p["retry_count"] == 1 and p["rounds"] == 1
        assert list_runs(T)[1] == 1, "布防阶段不新增任务行"

        # 普通调度轮不得抢「error + 重试排期」的父行（等自动重试先收尾）
        with pytest.raises(RuntimeError):
            _open_round()

        # 调度器重试阶段：到期 → claim 清 next_retry_at → 重试轮复用父行
        reschedule_retry(run_id, datetime.now() - timedelta(seconds=5))
        assert claim_due_retry(run_id) is True
        assert get_run(T, run_id)["next_retry_at"] == ""
        r2 = _open_round(trigger="schedule_retry")
        assert r2["run_id"] == run_id and r2["round_no"] == 2
        ret2 = finish_continuous_round(run_id, r2["round_id"], status="error",
                                       fetched=3, produced=0, error="又超时", retry_policy=policy)
        assert ret2["retry_count"] == 2 and ret2["scheduled"] is True

        p2 = get_run(T, run_id)
        assert p2["rounds"] == 2 and p2["retry_count"] == 2
        assert list_runs(T)[1] == 1, "重试轮仍复用父行，永不另起 crawl_runs 行"
        occ, occ_total = list_occurrences(T)
        assert occ_total == 2 and all(x["round_of"] == run_id for x in occ)

    def test_mark_stale_crash_cascades_but_resting_left_alone(self):
        """崩溃 running 父行被 stale 标 error 并级联其 running 账本轮；resting（finished）父行不被误判。"""
        from octoever.models.crawl import CrawlRound, CrawlRun

        back = datetime.now() - timedelta(hours=3)

        # ① 崩溃残留：running 父行 + running 账本轮，started_at 拨到 3h 前
        crash = _open_round(source_id="cs_crash")
        session = get_meta_session()
        session.execute(sa.update(CrawlRun).where(CrawlRun.id == crash["run_id"]).values(started_at=back))
        session.execute(sa.update(CrawlRound).where(CrawlRound.id == crash["round_id"]).values(started_at=back))
        session.commit()
        session.close()
        n = mark_stale_runs(T, stale_hours=1)
        assert n == 1
        crashed = get_run(T, crash["run_id"])
        assert crashed["status"] == "error" and crashed["finished_at"] and "失效" in crashed["error"]
        session = get_meta_session()
        lrow = session.query(CrawlRound).filter(CrawlRound.id == crash["round_id"]).first()
        session.close()
        assert lrow.status == "error" and lrow.finished_at is not None

        # ② resting（已 finished）父行 + 账本：拨老 started_at 也不会被 stale 误杀
        rest = _open_round(source_id="cs_rest")
        finish_continuous_round(rest["run_id"], rest["round_id"], status="success",
                                fetched=1, produced=1)
        session = get_meta_session()
        session.execute(sa.update(CrawlRun).where(CrawlRun.id == rest["run_id"]).values(started_at=back))
        session.commit()
        session.close()
        n2 = mark_stale_runs(T, stale_hours=1)
        assert n2 == 0, "resting 父行 finished_at 已置，不应被当崩溃清理"
        assert get_run(T, rest["run_id"])["status"] == "success"


# ───────────────────────── 版本/导出：累积合成（merge_rows_by_ref / all_snapshots） ─────────────────────────

class TestContinuousExportMerge:
    def test_merge_rows_by_ref_latest_wins_keeps_order(self):
        """纯函数：同一 source_ref 最新轮覆盖旧内容、保首见顺序；剥 `_` 内部键与 ref/id。"""
        merged = merge_rows_by_ref([
            {"source_ref": "crawl:https://e/a", "title": "甲1", "content": "第一轮", "_url": "u1", "id": 1},
            {"source_ref": "crawl:https://e/b", "title": "乙", "content": "乙第一轮", "_url": "u2"},
            {"source_ref": "crawl:https://e/a", "title": "甲2", "content": "第二轮覆盖", "_crawled_at": "x"},
            {"source_ref": "crawl:https://e/c", "title": "丙", "content": "丙"},
        ])
        assert [r["content"] for r in merged] == ["第二轮覆盖", "乙第一轮", "丙"], "a 被第二轮覆盖但保持在首位"
        assert all("_url" not in r and "id" not in r and "_crawled_at" not in r for r in merged)

    def test_cumulative_snapshot_export_dedupes_across_rounds(self, tmp_path, monkeypatch):
        """未落库持续父行：每轮留存快照同 task_id=父行 → 累积导出合并去重（需 auth viewer 路由）。"""
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app
        from fastapi.testclient import TestClient

        UserStore().create("ctn_vw", "CtnVw@12345", T, role="viewer")
        token = create_token("ctn_vw", T, "viewer")
        h = {"Authorization": f"Bearer {token}"}

        res = _open_round(source_id="cs_exp")
        run_id = res["run_id"]
        finish_continuous_round(run_id, res["round_id"], status="success", fetched=6, produced=6)
        # 每轮一条留存快照（真实 persist 流程：每轮 record_snapshot(task_id=str(父行))）
        record_snapshot(T, "cs_exp", "持续源", target_table="", datasource_id="", task_id=str(run_id),
                        rows=[{"source_ref": "crawl:https://e/a", "title": "甲1", "content": "第一轮"},
                              {"source_ref": "crawl:https://e/b", "title": "乙", "content": "乙"}],
                        config={"output": {"mode": "none"}})
        record_snapshot(T, "cs_exp", "持续源", target_table="", datasource_id="", task_id=str(run_id),
                        rows=[{"source_ref": "crawl:https://e/a", "title": "甲2", "content": "第二轮覆盖"},
                              {"source_ref": "crawl:https://e/c", "title": "丙", "content": "丙"}],
                        config={"output": {"mode": "none"}})
        snaps = all_snapshots_for_task(T, str(run_id))
        assert len(snaps) == 2 and all(s["task_id"] == str(run_id) for s in snaps)

        c = TestClient(app)
        r = c.get(f"/api/v1/crawl/tasks/{run_id}/export", headers=h)
        assert r.status_code == 200
        text = r.content.decode("utf-8-sig")
        lines = text.split("\n")
        assert lines[0].startswith('"source_ref"')
        assert text.count("crawl:https://e/a") == 1, "a 只能出现一次（去重）"
        assert "第二轮覆盖" in text and "乙" in text and "丙" in text
        assert "第一轮" not in text and "甲1" not in text, "旧轮内容被最新轮覆盖"

    def test_view_runs_vs_lines(self):
        """路由 GET /tasks：默认 lines 单行父行视图 vs view=runs occurrences；账本轮深链字段齐全。"""
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app
        from fastapi.testclient import TestClient

        UserStore().create("ctn_vw", "CtnVw@12345", T, role="viewer")
        token = create_token("ctn_vw", T, "viewer")
        h = {"Authorization": f"Bearer {token}"}

        res = _open_round(source_id="cs_vw")
        run_id = res["run_id"]
        finish_continuous_round(run_id, res["round_id"], status="success", fetched=1, produced=1)
        r2 = _open_round(source_id="cs_vw")
        finish_continuous_round(run_id, r2["round_id"], status="success", fetched=2, produced=2)
        m = start_run(T, "cs_vw", "持续源", "manual")
        finish_run(m, status="success", fetched=1, produced=1)

        c = TestClient(app)
        lines = c.get("/api/v1/crawl/tasks", headers=h).json()
        assert lines["total"] == 2
        parent = next(x for x in lines["items"] if x["id"] == run_id)
        assert parent["continuous"] is True and parent["rounds"] == 2 and parent["fetched"] == 3
        assert all("round_of" not in x for x in lines["items"]), "lines 视图不应混入账本轮"

        runs = c.get("/api/v1/crawl/tasks?view=runs", headers=h).json()
        assert runs["total"] == 3  # 2 账本轮 + 1 manual，父行不出现
        assert all(not x["continuous"] for x in runs["items"])
        round_rows = [x for x in runs["items"] if "round_of" in x]
        assert len(round_rows) == 2 and all(x["round_of"] == run_id for x in round_rows)
        assert all(x["round_no"] in (1, 2) and x["rounds"] == x["round_no"] for x in round_rows)

        det = c.get(f"/api/v1/crawl/tasks/{run_id}", headers=h).json()
        assert det["continuous"] is True and det["rounds"] == 2

    def test_batch_delete_skips_active_continuous_then_cascades_after_disable(self):
        """批删：在用（approved+enabled 源）持续父行跳过（skipped_continuous）；停用源后再删 → 级联删账本轮。"""
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app
        from fastapi.testclient import TestClient

        it = _approved_source(name="在用持续源")  # 真实源 id（it["id"]）才匹配在用判定
        UserStore().create("ctn_ed", "CtnEd@12345", T, role="editor")
        token = create_token("ctn_ed", T, "editor")
        h = {"Authorization": f"Bearer {token}"}

        res = _open_round(source_id=it["id"])
        run_id = res["run_id"]
        finish_continuous_round(run_id, res["round_id"], status="success", fetched=2, produced=2)
        c = TestClient(app)

        j = c.post("/api/v1/crawl/tasks/batch-delete", json={"ids": [run_id]}, headers=h).json()
        assert j["deleted"] == 0 and j["skipped_continuous"] == [run_id]
        assert get_run(T, run_id) is not None

        # 停用源后：父行删除并级联删账本轮
        get_crawl_source_store().update(T, it["id"], {"enabled": False})
        it["enabled"] = False
        j2 = c.post("/api/v1/crawl/tasks/batch-delete", json={"ids": [run_id]}, headers=h).json()
        assert j2["deleted"] == 1 and j2["skipped_continuous"] == []
        assert get_run(T, run_id) is None
        assert list_occurrences(T)[1] == 0, "级联删除：父行账本轮一并清理"


# ───────────────────────── 调度器接线：continuous 复用 / 开关回退 ─────────────────────────

class TestSchedulerContinuousDispatch:
    def _due_continuous_parent(self):
        """建一条 error + 已到期 next_retry_at 的 continuous 父行，返回 run_id。"""
        from octoever.crawl.runs_store import reschedule_retry as _rs

        it = _approved_source()
        policy = {"max_retries": 3, "base_seconds": 60, "cap_seconds": 300}
        res = _open_round(source_id=it["id"])
        finish_continuous_round(res["run_id"], res["round_id"], status="error",
                                fetched=5, produced=0, error="连接失败", retry_policy=policy)
        _rs(res["run_id"], datetime.now() - timedelta(seconds=5))
        return it, res["run_id"]

    def test_continuous_row_retry_reuses_parent(self, monkeypatch):
        """开关开 + continuous 父行到期 → launch_run(continuous=True, reuse_run_id=父行)，不另起新行。"""
        import octoever.crawl.scheduler as sched_mod

        it, run_id = self._due_continuous_parent()
        calls = []
        monkeypatch.setattr(sched_mod, "budget", lambda tenant: None)

        async def _launch(source, tenant_id, **kw):
            calls.append(kw)
            return {"run_id": run_id, "trigger": kw.get("trigger")}

        monkeypatch.setattr(sched_mod, "launch_run", _launch)
        asyncio.run(sched_mod.CrawlScheduler(tenant_id=T)._retry_due_runs("2026-09-05 10:00"))

        assert len(calls) == 1
        assert calls[0]["continuous"] is True and calls[0]["reuse_run_id"] == run_id
        assert "initial_retry_count" not in calls[0]

    def test_flag_off_falls_back_to_new_row(self, monkeypatch):
        """开关关（回退旧语义）：即使存在 continuous 父行也走每轮新行分支（initial_retry_count 继承）。"""
        import octoever.crawl.scheduler as sched_mod

        it, run_id = self._due_continuous_parent()
        calls = []
        monkeypatch.setattr(sched_mod, "budget", lambda tenant: None)
        monkeypatch.setattr(sched_mod, "_continuous_enabled", lambda: False)  # 回退开关

        async def _launch(source, tenant_id, **kw):
            calls.append(kw)
            return {"run_id": 999, "trigger": kw.get("trigger")}

        monkeypatch.setattr(sched_mod, "launch_run", _launch)
        asyncio.run(sched_mod.CrawlScheduler(tenant_id=T)._retry_due_runs("2026-09-05 10:00"))

        assert len(calls) == 1
        assert calls[0].get("continuous") is None and calls[0].get("initial_retry_count", 0) >= 1
