"""NL2SQL 效果评估：结果集比对 / 汇总口径 / 存储往返。

🔴 本文件的判据重点不是"能跑"，而是**分母口径**：
标准 SQL 跑不通、结果被截断的条目**不进正确率分母**（⛔ 别当答错）；
`cols_match` 与 `result_match` **分开报**（换了别名对业务等价、对下游拼表不等价）。
"""

import asyncio
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from octoever import nl2sql_eval as ev

# 复用落库闸门那套脚手架（`run(run_pipeline)` 的全依赖替身 + 可观测缓存 /
# few-shot 库）。它同时是 `eval_mode` 三条闸门的对照组。
from tests.test_pipeline_record_flag import env, tag_env  # noqa: F401


class TestCompareResults:
    def test_row_order_does_not_matter(self):
        r = ev.compare_results(
            ["id", "name"], [(2, "b"), (1, "a")],
            ["id", "name"], [(1, "a"), (2, "b")],
        )
        assert r["result_match"] is True
        assert r["cols_match"] is True

    def test_duplicate_rows_are_counted(self):
        # 多重集：少一行重复也必须判不符（⛔ 不能退化成 set）。
        r = ev.compare_results(
            ["id"], [(1,), (1,), (2,)],
            ["id"], [(1,), (2,), (2,)],
        )
        assert r["result_match"] is False

    def test_numeric_types_normalized(self):
        # 驱动差异：int / float / Decimal 表示同一个业务值。
        r = ev.compare_results(
            ["n"], [(1,), (Decimal("2.50"),)],
            ["n"], [(Decimal("1.00"),), (2.5,)],
        )
        assert r["result_match"] is True

    def test_date_and_midnight_datetime_are_same_value(self):
        r = ev.compare_results(
            # 故意用**朴素** datetime：SQLite 取回来的就是这个形状，加 tz 测的就不是它了
            ["d"], [(datetime(2026, 10, 22, 0, 0),)],  # noqa: DTZ001
            ["d"], [(date(2026, 10, 22),)],
        )
        assert r["result_match"] is True

    def test_string_is_stripped(self):
        r = ev.compare_results(["s"], [(" a ",)], ["s"], [("a",)])
        assert r["result_match"] is True

    def test_column_alias_reported_separately(self):
        # 值一致、列名不同 ⇒ 结果集一致、cols_match=False（两个结论分开）。
        r = ev.compare_results(["cnt"], [(3,)], ["c"], [(3,)])
        assert r["result_match"] is True
        assert r["cols_match"] is False

    def test_column_order_remapped_before_comparison(self):
        r = ev.compare_results(
            ["name", "id"], [("a", 1)],
            ["id", "name"], [(1, "a")],
        )
        assert r["result_match"] is True
        assert r["cols_match"] is False

    def test_column_count_diff_short_circuits(self):
        r = ev.compare_results(["a", "b"], [(1, 2)], ["a"], [(1,)])
        assert r["result_match"] is False
        assert "列数" in r["detail"]


class TestCompareRelaxed:
    """宽松判据：值答对了、只是多给展示列也算对。

    它**并列上报**、⛔ 不替代严格判据 —— 严格口径是历史批次的基线。判据的杀伤力：
    把「多一列枚举解码名」当错，本体唯一可测的收益就会被判据吃掉（实测 70 题里
    19 条是这一类），于是「本体有没有用」测出来永远是"没用"。
    """

    def test_extra_display_column_is_ok(self):
        # 典型形状：编码 + 解码名 + 计数（本体给了「1手机 2电脑」这类定义，模型顺手解码）
        assert ev.compare_relaxed(
            ["device_type", "device_type_name", "cnt"], [(1, "手机", 10), (2, "电脑", 4)],
            ["device_type", "cnt"], [(1, 10), (2, 4)],
        ) is True

    def test_row_misalignment_is_not_ok(self):
        # 🔴 只比"每列各自的多重集"会把行错位判成对：两列都对得上，但两张表不是一回事。
        assert ev.compare_relaxed(
            ["k", "v"], [(1, 3), (2, 5)],
            ["k", "v"], [(1, 5), (2, 3)],
        ) is False

    def test_missing_column_is_not_ok(self):
        # 少列**不是**"多出展示列"：列数方向是单向的。
        assert ev.compare_relaxed(["k"], [(1,)], ["k", "v"], [(1, 2)]) is False

    def test_ignores_column_names(self):
        # 宽松判据只看值：别名、列序都不影响（列序由「逐行对齐」保证，不靠名字）。
        assert ev.compare_relaxed(["b", "a"], [(10, 1)], ["a", "b"], [(1, 10)]) is True

    def test_wrong_values_stay_wrong(self):
        assert ev.compare_relaxed(
            ["k", "n"], [(1, 99)], ["k", "n"], [(1, 10)]
        ) is False

    def test_empty_expected_matches_only_empty(self):
        assert ev.compare_relaxed(["a"], [], ["a"], []) is True
        assert ev.compare_relaxed(["a"], [(1,)], ["a"], []) is False


class TestSummarize:
    def _item(self, **kw):
        base = {"expected_ok": True, "truncated": False, "exec_ok": True,
                "result_match": True, "cols_match": True, "confidence": 90,
                "elapsed_ms": 100, "from_cache": False, "rating": ""}
        base.update(kw)
        return base

    def test_accuracy_denominator_excludes_unjudgeable(self):
        items = [
            self._item(),                                # 对
            self._item(result_match=False),              # 错
            self._item(expected_ok=False),               # 标准 SQL 跑不通 ⇒ 不进分母
            self._item(truncated=True),                  # 截断 ⇒ 不进分母
        ]
        s = ev.summarize(items)
        assert s["total"] == 4
        assert s["judged"] == 2
        assert s["matched"] == 1
        assert s["accuracy"] == 0.5
        assert s["expected_bad"] == 1
        assert s["truncated"] == 1

    def test_empty_denominator_is_none_not_zero(self):
        # 「没测」与「全错」是两件事。
        s = ev.summarize([self._item(expected_ok=False)])
        assert s["accuracy"] is None
        assert s["exec_rate"] is None

    def test_cols_rate_separate_from_accuracy(self):
        s = ev.summarize([self._item(cols_match=False), self._item()])
        assert s["accuracy"] == 1.0
        assert s["cols_rate"] == 0.5

    def test_human_ratings_counted(self):
        s = ev.summarize([self._item(rating="good"), self._item(rating="bad")])
        assert s["human_rated"] == 2
        assert s["human_good"] == 1
        assert s["human_bad"] == 1

    def test_relaxed_accuracy_reported_alongside_strict(self):
        """两档**并列**：严格正确率不变，宽松正确率另算，差额单列成 `shape_only`。

        🔴 判据的杀伤力：把 `relaxed_*` 直接并进 `accuracy`（或反过来拿它替换）⇒
        历史批次立刻不可比；只算总数不报 `shape_only` ⇒ 看不出差在"值对形状不同"。
        """
        items = [
            self._item(relaxed_match=True),                       # 严格对、宽松对
            self._item(result_match=False, relaxed_match=True),   # 值对·多列
            self._item(result_match=False, relaxed_match=False),  # 真错
            self._item(result_match=None, relaxed_match=None),    # 没判定
        ]
        s = ev.summarize(items)
        assert s["judged"] == 4 and s["matched"] == 1 and s["accuracy"] == 0.25
        # 分母是**记录了宽松结论**的条目（3 条），第三条 None 不进分母也不是错。
        assert s["relaxed_known"] == 3 and s["relaxed_matched"] == 2
        assert s["relaxed_accuracy"] == round(2 / 3, 4)
        assert s["shape_only"] == 1

    def test_old_batch_has_no_relaxed_number(self):
        """旧批次没有这一列 ⇒ None（⛔ 不给 0），否则旧批次会被读成"全都形状错"。"""
        s = ev.summarize([self._item(), self._item(result_match=False)])
        assert s["relaxed_known"] == 0
        assert s["relaxed_accuracy"] is None
        assert s["shape_only"] == 0
        assert s["accuracy"] == 0.5


class TestEvalMode:
    """🔴 评测可比性的三条闸门：不读缓存 / 不写缓存 / 不自动入库。

    每条都带对照组（同路径、`eval_mode=False` 必须**发生**）——
    否则「把缓存写入整个删掉」也能让实验组全绿，那是空用例。
    """

    @pytest.mark.asyncio
    async def test_eval_mode_skips_cache_write(self, env):  # noqa: F811 - 形参=fixture 注入
        await env.run(record=False)
        assert len(env.cache.stored) == 1, "对照组没写缓存 —— 脚手架是坏的"

        await env.run(record=False, question="换一个问题", eval_mode=True)
        assert len(env.cache.stored) == 1, (
            "eval_mode=True 仍写了语义缓存 —— 第二遍评测会复用第一遍的答案"
        )

    @pytest.mark.asyncio
    async def test_eval_mode_skips_empty_result_diagnosis(self, env, monkeypatch):  # noqa: F811
        """0 行时会再发一次 light LLM（问题 + SQL + **整段 schema**），而评测一个字都不读它。

        对照组：同一条路径 `eval_mode=False` 必须**真跑**诊断 ——
        否则把整段诊断删掉也能让这条绿。
        """
        from types import SimpleNamespace

        import octoever.confidence.empty_diagnoser as diag_mod
        from octoever.api import pipeline as P
        from octoever.confidence import scorer as scorer_mod

        calls: list[dict] = []

        async def _fake_diagnose(**kw):
            calls.append(kw)
            return "诊断文本"

        monkeypatch.setattr(diag_mod, "diagnose", _fake_diagnose)

        async def _sem(**_kw):          # medium 分才会调；本用例与它无关，别出网
            return ("ok", "stub")

        monkeypatch.setattr(scorer_mod, "semantic_check", _sem)

        class _ZeroRows:
            engine = None

            async def execute_async(self, sql, max_rows=None, **_kw):
                return SimpleNamespace(success=True, columns=["n"], rows=[],
                                       row_count=0, truncated=False, error="")

        monkeypatch.setattr(P, "get_executor", lambda *a, **k: _ZeroRows())

        await env.run(record=False, execute=True)
        assert len(calls) == 1, "对照组没跑空结果诊断 —— 装置是坏的（执行真的 0 行吗？）"

        await env.run(record=False, execute=True, eval_mode=True)
        assert len(calls) == 1, "eval_mode 仍跑了空结果诊断 —— 每道 0 行题白烧一次 LLM"

    @pytest.mark.asyncio
    async def test_eval_mode_skips_semantic_confidence_check(self, env, monkeypatch):  # noqa: F811
        """medium 分时会再发一次 light LLM 复核 SQL 语义 —— 它只影响 `avg_confidence`。

        评测要的是**可复现**的信号分：同一批题跑两遍，不该因为校验抖动而
        `avg_confidence` 不一样；正确率的分母与逐条判定也都不看它。
        对照组：同一条路径 `eval_mode=False` 必须真调一次，
        否则「把整段语义校验删掉」也能让这条绿。
        """
        from octoever.confidence import scorer as scorer_mod

        calls: list[dict] = []

        async def _fake_semantic_check(**kw):
            calls.append(kw)
            return ("ACCEPT", "stub")

        monkeypatch.setattr(scorer_mod, "semantic_check", _fake_semantic_check)
        # 钉成 medium：只有这一档才触发语义校验（high/low 走不到那条 if）
        monkeypatch.setattr(
            scorer_mod, "compute_signals",
            lambda *a, **k: scorer_mod.ConfidenceScore(score=65, level="medium"),
        )

        out = await env.run(record=False, execute=True)
        assert len(calls) == 1, "对照组没跑语义校验 —— 装置是坏的（置信度没钉成 medium？）"
        assert out["confidence"]["semantic_check"] == "ACCEPT"

        out = await env.run(record=False, execute=True, question="换一个问题", eval_mode=True)
        assert len(calls) == 1, "eval_mode 仍跑了语义校验 —— 每道 medium 题白烧一次 LLM"
        assert out["confidence"]["semantic_check"] == "skipped"
        assert out["confidence"]["score"] == 65, "跳过校验后应保持信号分（可复现）"
        assert out["confidence"]["level"] == "medium"

    @pytest.mark.asyncio
    async def test_eval_mode_skips_fewshot_auto_ingest(self, tag_env):  # noqa: F811
        await tag_env.run(record=False, execute=True)
        assert len(tag_env.fewshot.search_by_tag("auto")) == 1, (
            "对照组没自动入库 —— 脚手架是坏的（confidence 没钉住？）"
        )

        await tag_env.run(record=False, question="换一个问题", execute=True, eval_mode=True)
        assert len(tag_env.fewshot.search_by_tag("auto")) == 1, (
            "eval_mode=True 仍自动入库 —— 评测会自己改变被测对象，第二遍天然更准"
        )


class TestCandidates:
    """标注队列：历史对话只是**候选**，人确认后才变成标准答案。

    🔴 最要紧的一条：`list_candidates` **不得**把候选写成用例 —— 那等于
    "用模型当时的 SQL 定义正确答案"（永远 100%）。
    """

    @staticmethod
    def _turn(row_id: str, *, tenant: str = "t-cand", question: str = "有多少用户",
              sql: str = "SELECT COUNT(*) FROM users", executed: bool = True,
              error: str = "", conv: str = "c1"):
        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql import Conversation, ConversationTurn

        session = get_meta_session()
        try:
            if session.get(Conversation, conv) is None:
                session.add(Conversation(id=conv, tenant_id=tenant, title="t",
                                         created_at=ev._now(), updated_at=ev._now()))
            session.add(ConversationTurn(
                id=row_id, tenant_id=tenant, conversation_id=conv, question=question,
                sql=sql, created_at=ev._now(), row_count=1 if executed else 0,
                columns=["n"], executed=executed, execution_error=error,
            ))
            session.commit()
        finally:
            session.close()

    def test_listing_does_not_create_cases(self):
        self._turn("turn1")
        got = ev.list_candidates("t-cand")
        assert got["total"] == 1
        assert got["items"][0]["source_id"] == "turn1"
        # 列出来 ≠ 认证：队列本身不能建评估集/用例。
        assert ev.list_sets("t-cand") == []

    def test_default_bucket_is_executed_only(self):
        """默认只看跑出过结果的：没结果的轮次没有答案可纠正，⛔ 不该占第一眼。"""
        self._turn("ok1", question="成功的")
        self._turn("bad1", question="失败的", executed=False, error="bad sql")
        self._turn("raw1", question="没记结果的", executed=False)
        got = ev.list_candidates("t-cand")
        assert [i["source_id"] for i in got["items"]] == ["ok1"]
        assert got["bucket"] == ev.BUCKET_EXECUTED

    def test_buckets_separate_failed_from_unrecorded(self):
        """🔴 `executed=False` ＋ 没有错误原文 ≠ 执行失败 —— 那是"没记下结果"。"""
        self._turn("ok1", question="成功的")
        self._turn("bad1", question="真失败", executed=False, error="bad sql")
        self._turn("raw1", question="没记结果", executed=False)
        failed = ev.list_candidates("t-cand", bucket="failed")["items"]
        unrecorded = ev.list_candidates("t-cand", bucket="unrecorded")["items"]
        assert [i["source_id"] for i in failed] == ["bad1"]
        assert [i["source_id"] for i in unrecorded] == ["raw1"]
        assert ev.list_candidates("t-cand", bucket="all")["total"] == 3

    def test_error_wins_over_executed_flag(self):
        """实测有 25 条 `executed=True` 却带着「数据库查询出错」。先看标志会说假话。"""
        self._turn("weird", question="带着错误的成功", executed=True, error="数据库查询出错：x")
        item = ev.list_candidates("t-cand", bucket="all")["items"][0]
        assert item["status"] == ev.STATUS_FAILED
        assert ev.list_candidates("t-cand", bucket="executed")["total"] == 0

    def test_adopt_creates_case_and_clears_candidate(self):
        self._turn("turn1", question="有多少用户")
        r = ev.adopt_candidate("t-cand", source_id="turn1", username="业务管理员")
        assert r["already"] is False and r["case_id"]

        st = ev.get_set(r["set_id"], "t-cand")
        assert st["name"] == ev.ANNOTATION_SET_NAME and st["case_count"] == 1
        assert ev.list_cases(r["set_id"], "t-cand")[0]["expected_sql"] == \
            "SELECT COUNT(*) FROM users"
        assert ev.list_candidates("t-cand")["total"] == 0
        assert ev.annotation_stats("t-cand")["adopted"] == 1

    def test_adopt_is_idempotent(self):
        self._turn("turn1")
        first = ev.adopt_candidate("t-cand", source_id="turn1")
        second = ev.adopt_candidate("t-cand", source_id="turn1")
        assert second["already"] is True
        assert second["case_id"] == first["case_id"]
        assert ev.get_set(first["set_id"], "t-cand")["case_count"] == 1

    def test_adopt_uses_edited_sql(self):
        self._turn("turn1")
        r = ev.adopt_candidate("t-cand", source_id="turn1",
                               expected_sql="SELECT COUNT(DISTINCT id) FROM users")
        assert ev.list_cases(r["set_id"], "t-cand")[0]["expected_sql"] == \
            "SELECT COUNT(DISTINCT id) FROM users"

    def test_adopt_rejects_non_select(self):
        self._turn("turn1")
        with pytest.raises(ValueError):
            ev.adopt_candidate("t-cand", source_id="turn1",
                               expected_sql="DELETE FROM users")

    def test_reject_hides_candidate(self):
        self._turn("turn1")
        r = ev.reject_candidate("t-cand", source_id="turn1", note="问题没意义")
        assert r["decision"] == ev.DECISION_REJECTED
        assert ev.list_candidates("t-cand")["total"] == 0
        stats = ev.annotation_stats("t-cand")
        assert stats["rejected"] == 1 and stats["adopted"] == 0

    def test_question_already_in_cases_is_skipped(self):
        # 同一个问题已经有标准答案 ⇒ 不再问人（否则同一问题反复出现在队列里）。
        self._turn("turn1", question="有多少用户")
        ev.create_set("已有答案", "t-cand", cases=[
            {"question": "有多少用户", "expected_sql": "SELECT COUNT(*) FROM users"},
        ])
        assert ev.list_candidates("t-cand")["total"] == 0

    def test_cross_tenant_is_invisible_and_unadoptable(self):
        self._turn("turn1", tenant="tenant-a")
        assert ev.list_candidates("tenant-b")["total"] == 0
        with pytest.raises(ValueError):
            ev.adopt_candidate("tenant-b", source_id="turn1")

    def test_pagination_total_is_before_slice(self):
        for i, q in enumerate(("问题一", "问题二", "问题三")):
            self._turn(f"t{i}", question=q)
        got = ev.list_candidates("t-cand", limit=2)
        assert got["total"] == 3 and len(got["items"]) == 2

    def test_duplicate_questions_collapse(self):
        """实测 632 条候选是同一个「查询所有用户」—— 不去重第一页永远只有这一件事。"""
        for i in range(4):
            self._turn(f"dup{i}", question="查询所有用户")
        self._turn("other", question="另一个问题")
        got = ev.list_candidates("t-cand")
        assert got["total"] == 2
        by_q = {i["question"]: i["siblings"] for i in got["items"]}
        assert by_q == {"查询所有用户": 4, "另一个问题": 1}

    def test_junk_shapes_hidden_by_default(self):
        """压测序号 / 问题本身是 SQL / 表面板自动生成 / SQL 不是 SELECT —— 都进不了评估集。"""
        self._turn("j1", question="q97")
        self._turn("j2", question="SELECT * FROM users")
        self._turn("j3", question="[表:case_info] case_info 有哪些列")
        self._turn("j4", question="卧槽", sql="-- 请提供具体的查询问题")
        self._turn("real", question="本月新增了多少案账户")
        assert [i["source_id"] for i in ev.list_candidates("t-cand")["items"]] == ["real"]
        assert ev.list_candidates("t-cand", include_junk=True)["total"] == 5

    def test_stats_and_list_use_the_same_math(self):
        """徽标写 1203、列表只有 74 会让人第一眼就怀疑数据坏了。"""
        for i in range(3):
            self._turn(f"dup{i}", question="查询所有用户")
        self._turn("real", question="本月新增了多少案账户")
        self._turn("junk", question="q5")
        st = ev.annotation_stats("t-cand")
        assert st["pending"] == ev.list_candidates("t-cand")["total"] == 2
        assert st["pending_turns"] == 4          # 去重前的条数（junk 不计）
        assert st["buckets"]["executed"] == 2
        assert st["buckets_with_junk"]["executed"] == 3


class TestCaseEditing:
    """采纳之后的**纠错**：改用例 / 删用例 / 覆盖重采 / 钉数据源。

    🔴 这三条是一组：采纳是幂等的（第二次返回 `already`），所以「标准答案写错了」
    必须另有一条路能改 —— 否则标注成果不可信，而界面还是一切正常。
    """

    _turn = staticmethod(TestCandidates._turn)

    def test_overwrite_replaces_the_case_in_place(self):
        self._turn("turn1", question="有多少用户")
        first = ev.adopt_candidate("t-cand", source_id="turn1")
        again = ev.adopt_candidate(
            "t-cand", source_id="turn1", overwrite=True,
            expected_sql="SELECT COUNT(DISTINCT id) FROM users")
        assert again["already"] is False and again["overwritten"] is True
        assert again["case_id"] == first["case_id"], "覆盖必须原地改，⛔ 不能多出一条用例"
        assert ev.get_set(first["set_id"], "t-cand")["case_count"] == 1
        assert ev.list_cases(first["set_id"], "t-cand")[0]["expected_sql"] == \
            "SELECT COUNT(DISTINCT id) FROM users"

    def test_overwrite_after_reject_flips_the_decision(self):
        self._turn("turn1")
        ev.reject_candidate("t-cand", source_id="turn1", note="先放弃")
        r = ev.adopt_candidate("t-cand", source_id="turn1", overwrite=True)
        assert r["already"] is False and r["case_id"]
        st = ev.annotation_stats("t-cand")
        assert st["adopted"] == 1 and st["rejected"] == 0, "同一候选只能有一个决定"

    def test_update_case_changes_sql_and_syncs_the_review_copy(self):
        self._turn("turn1")
        a = ev.adopt_candidate("t-cand", source_id="turn1")
        ev.update_case(a["set_id"], a["case_id"], "t-cand",
                       expected_sql="SELECT COUNT(id) FROM users")
        assert ev.list_cases(a["set_id"], "t-cand")[0]["expected_sql"] == \
            "SELECT COUNT(id) FROM users"
        # 决定行上的副本是回执，不同步会让「为什么进评估集」与「集里是什么」对不上。
        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql_eval import NL2SQLEvalReview

        session = get_meta_session()
        try:
            row = session.query(NL2SQLEvalReview).filter_by(case_id=a["case_id"]).one()
            assert row.expected_sql == "SELECT COUNT(id) FROM users"
        finally:
            session.close()

    def test_update_case_rejects_non_select_and_bad_ids(self):
        self._turn("turn1")
        a = ev.adopt_candidate("t-cand", source_id="turn1")
        with pytest.raises(ValueError):
            ev.update_case(a["set_id"], a["case_id"], "t-cand", expected_sql="DROP TABLE users")
        with pytest.raises(ValueError):
            ev.update_case(a["set_id"], a["case_id"], "tenant-other", expected_sql="SELECT 1")
        with pytest.raises(ValueError):
            ev.update_case(a["set_id"], a["case_id"], "t-cand", question="   ")

    def test_delete_case_returns_the_candidate_to_the_queue(self):
        self._turn("turn1", question="有多少用户")
        a = ev.adopt_candidate("t-cand", source_id="turn1")
        assert ev.list_candidates("t-cand")["total"] == 0
        assert ev.delete_case(a["set_id"], a["case_id"], "t-cand") is True
        # 🔴 只删用例不删决定 ⇒ 候选永远"已决定"却已经没有答案，人再也看不到它。
        assert [i["source_id"] for i in ev.list_candidates("t-cand")["items"]] == ["turn1"]
        assert ev.annotation_stats("t-cand")["adopted"] == 0
        # 打回之后可以重新采纳（走新建用例那条路，不是覆盖）。
        again = ev.adopt_candidate("t-cand", source_id="turn1")
        assert again["already"] is False

    def test_delete_set_also_releases_its_candidates(self):
        self._turn("turn1")
        a = ev.adopt_candidate("t-cand", source_id="turn1")
        assert ev.delete_set(a["set_id"], "t-cand") is True
        assert ev.list_candidates("t-cand")["total"] == 1

    def test_datasource_is_pinned_into_the_annotation_set(self):
        """对话轮次里**没有**数据源；不钉住就会回落到默认库 ⇒ 整批复现跑在错的库上。"""
        self._turn("turn1", question="有多少用户")
        r = ev.adopt_candidate("t-cand", source_id="turn1",
                               datasource_id="ds-1", db_name="biz", db_names=["biz"])
        st = ev.get_set(r["set_id"], "t-cand")
        assert st["datasource_id"] == "ds-1"
        assert st["db_name"] == "biz" and st["db_names"] == ["biz"]
        # 同一空间里换一个数据源 = 两批数字不可比，直接拒绝而不是静默沿用。
        self._turn("turn2", question="另一个问题")
        with pytest.raises(ValueError):
            ev.adopt_candidate("t-cand", source_id="turn2", datasource_id="ds-2")

    def test_mark_run_failed_closes_the_row_without_a_fake_summary(self):
        """后台任务抛异常时没人接 ⇒ 批次会永远停在 running。收尾必须由任务自己写。

        ⚠️ 且**不能**塞一个全 0 的 summary：那会被界面读成「全部答错」。
        """
        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql_eval import NL2SQLEvalRun

        rid = ev.new_run_id()
        session = get_meta_session()
        try:
            session.add(NL2SQLEvalRun(
                id=rid, tenant_id="t-cand", set_id="s1", username="", label="",
                config_snapshot={}, status=ev.STATUS_RUNNING, total_items=3,
                done_items=1, created_at=ev._now(),
            ))
            session.commit()
        finally:
            session.close()

        ev.mark_run_failed(rid, "boom")
        run = ev.get_run(rid, "t-cand")
        assert run["status"] == ev.STATUS_FAILED and run["error"] == "boom"
        assert "accuracy" not in run["summary"], "失败批次塞全 0 ⇒ 界面说「全部答错」"


class TestRunConcurrencyGate:
    """同集只许一批在跑 —— 页面用进程内字典，CLI 是另一个进程，只有落库才管得住。

    🔴 闸门必须**判活**：不判活的话，进程重启留下的 `running` 行会把新批卡死
    （而且卡的不是 60 分钟，是永久）。
    """

    @staticmethod
    def _insert_run(rid: str, set_id: str, *, minutes_ago: float, tenant="t-gate-run"):
        from datetime import timedelta

        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql_eval import NL2SQLEvalRun

        session = get_meta_session()
        try:
            session.add(NL2SQLEvalRun(
                id=rid, tenant_id=tenant, set_id=set_id, username="", label="",
                config_snapshot={}, status=ev.STATUS_RUNNING, total_items=3,
                done_items=1, created_at=ev._now() - timedelta(minutes=minutes_ago),
            ))
            session.commit()
        finally:
            session.close()

    def test_fresh_running_batch_blocks_the_next_one(self):
        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalSet

        session = get_meta_session()
        try:
            session.add(NL2SQLEvalSet(id="s-gate", tenant_id="t-gate-run", name="x"))
            session.add(NL2SQLEvalCase(id="c-gate", tenant_id="t-gate-run",
                                       set_id="s-gate", seq=0, question="有多少用户",
                                       expected_sql="SELECT COUNT(*) FROM users"))
            session.commit()
        finally:
            session.close()
        self._insert_run("r-fresh", "s-gate", minutes_ago=1)

        assert ev.active_run("s-gate", "t-gate-run")["id"] == "r-fresh"
        with pytest.raises(ValueError, match="已有一批在跑"):
            asyncio.run(ev.run_eval("s-gate", "t-gate-run"))

    def test_stale_batch_is_closed_then_the_next_one_may_start(self):
        """超过 60 分钟 = 进程早没了 ⇒ 收成 failed（不写 summary），不挡新批。"""
        self._insert_run("r-stale", "s-stale", minutes_ago=ev.STALE_RUN_MINUTES + 30)

        assert ev.active_run("s-stale", "t-gate-run") is None, "超龄的不该算活着"
        assert ev.expire_stale_runs("s-stale", "t-gate-run") == ["r-stale"]
        run = ev.get_run("r-stale", "t-gate-run")
        assert run["status"] == ev.STATUS_FAILED
        assert "中断" in run["error"]
        assert "accuracy" not in run["summary"], "⛔ 全 0 会被读成「全部答错」"
        assert ev.expire_stale_runs("s-stale", "t-gate-run") == [], "第二次不该重复收"


class TestRunPersistsComparedItem:
    """🔴 回归（2026-10-25 报障）：一条**能比**的用例必须真的落成 item。

    `compare_results` 返回的 `detail` 曾被整块 `item.update(cmp)` 塞进条目，
    `NL2SQLEvalItem(**item)` 直接 `TypeError: 'detail' is an invalid keyword argument`。
    `_insert_item` 在单条 try/except **之外** ⇒ 整批在第一条可比较的用例上就死，
    界面只剩「批次失败」、一条条目都没落。compare / summarize 的单测全绿是因为
    它们都不走落库 —— 所以这里必须有一条**真跑 `run_eval`** 的用例。
    """

    def test_matched_item_is_persisted_and_counted(self, monkeypatch):
        from types import SimpleNamespace

        from octoever.api import deps as deps_mod
        from octoever.api import pipeline as P
        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalSet

        session = get_meta_session()
        try:
            session.add(NL2SQLEvalSet(id="s-persist", tenant_id="t-persist", name="x"))
            session.add(NL2SQLEvalCase(id="c-persist", tenant_id="t-persist",
                                       set_id="s-persist", seq=0,
                                       question="有几个用户",
                                       expected_sql="SELECT id FROM users"))
            session.commit()
        finally:
            session.close()

        class _Same:
            async def execute_async(self, sql, max_rows=None, **_kw):
                return SimpleNamespace(success=True, columns=["id"], rows=[(1,), (2,)],
                                       row_count=2, truncated=False, error="")

        async def _fake_pipeline(*_a, **_kw):
            return {"sql": "SELECT id FROM users", "executed": True, "row_count": 2,
                    "columns": ["id"], "rows": [(1,), (2,)], "truncated": False,
                    "from_cache": False, "total_elapsed_ms": 12,
                    "confidence": {"score": 90}, "usage": {},
                    "validation_errors": [], "execution_error": ""}

        # ⚠️ `run_eval` 是**函数内** import（`from .api.deps import get_executor`）
        # ⇒ 必须打源模块上的名字，打成 `ev.get_executor` 不生效（会静默走真连接）。
        monkeypatch.setattr(deps_mod, "get_executor", lambda *a, **k: _Same())
        monkeypatch.setattr(P, "run_pipeline", _fake_pipeline)

        run = asyncio.run(ev.run_eval("s-persist", "t-persist"))

        assert run["status"] == ev.STATUS_DONE, f"整批没跑完：{run.get('error')}"
        assert run["summary"]["accuracy"] == 1.0
        assert run["summary"]["judged"] == 1, "能比的用例必须进分母"
        items = ev.list_items(run["id"], "t-persist")
        assert len(items) == 1, "条目没落库（`**item` 里混进了模型没有的键）"
        assert items[0]["result_match"] is True
        assert items[0]["outcome"] == "match"
        assert items[0]["match_detail"].startswith("行 2/2"), "比较结论没存下来"

    def test_metric_hit_is_recorded_and_counted(self, monkeypatch):
        """A2：`metric_hit` / `metric_first` 必须**落库**并进汇总（判据写了≠装置接上了）。"""
        from types import SimpleNamespace

        from octoever.api import deps as deps_mod
        from octoever.api import pipeline as P
        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql_eval import NL2SQLEvalCase, NL2SQLEvalSet

        session = get_meta_session()
        try:
            session.add(NL2SQLEvalSet(id="s-metric", tenant_id="t-metric", name="x"))
            session.add(NL2SQLEvalCase(id="c-metric", tenant_id="t-metric",
                                       set_id="s-metric", seq=0, question="有几个用户",
                                       expected_sql="SELECT id FROM users"))
            session.commit()
        finally:
            session.close()

        class _Same:
            async def execute_async(self, sql, max_rows=None, **_kw):
                return SimpleNamespace(success=True, columns=["id"], rows=[(1,), (2,)],
                                       row_count=2, truncated=False, error="")

        async def _fake_pipeline(*_a, **_kw):
            return {"sql": "SELECT id FROM users", "executed": True, "row_count": 2,
                    "columns": ["id"], "rows": [(1,), (2,)], "truncated": False,
                    "from_cache": False, "total_elapsed_ms": 1,
                    "confidence": {"score": 90}, "usage": {},
                    "validation_errors": [], "execution_error": "",
                    "metric_hit": ["用户数"], "metric_first": True}

        monkeypatch.setattr(deps_mod, "get_executor", lambda *a, **k: _Same())
        monkeypatch.setattr(P, "run_pipeline", _fake_pipeline)

        run = asyncio.run(ev.run_eval("s-metric", "t-metric"))
        assert run["status"] == ev.STATUS_DONE, f"整批没跑完：{run.get('error')}"
        s = run["summary"]
        assert (s["metric_known"], s["metric_hit"], s["metric_first"]) == (1, 1, 1)
        assert s["metric_hit_rate"] == 1.0 and s["metric_first_rate"] == 1.0
        item = ev.list_items(run["id"], "t-metric")[0]
        assert item["metric_hit"] is True and item["metric_first"] is True


class TestMetricHitSummary:
    """三态口径：NULL = 未知，⛔ 不进命中率分母、更不许当 False。"""

    def _item(self, **kw):
        base = {"expected_ok": True, "truncated": False, "exec_ok": True,
                "result_match": True, "cols_match": True, "elapsed_ms": 1}
        base.update(kw)
        return base

    def test_null_is_unknown_not_a_miss(self):
        s = ev.summarize([
            self._item(metric_hit=True, metric_first=True),
            self._item(metric_hit=False, metric_first=False),
            self._item(metric_hit=None, metric_first=None),
        ])
        assert s["metric_known"] == 2, "NULL 不能进分母"
        assert s["metric_hit"] == 1
        assert s["metric_hit_rate"] == 0.5
        assert s["metric_first_rate"] == 1.0

    def test_no_recorded_rows_gives_none_not_zero(self):
        s = ev.summarize([self._item(metric_hit=None), self._item(metric_hit=None)])
        assert s["metric_hit_rate"] is None, "没记录 ≠ 命中率 0%"
        assert s["metric_first_rate"] is None

    def test_hit_but_not_used_is_zero_first_rate(self):
        s = ev.summarize([self._item(metric_hit=True, metric_first=False)])
        assert s["metric_hit_rate"] == 1.0
        assert s["metric_first_rate"] == 0.0, "命中率与采用率是两件事"


def test_ensure_adds_metric_columns_to_an_existing_table():
    """create_all 模式的部署：表已存在时 `create_all` **不会加列** ⇒ ensure 必须补。

    不补的失败形态是「评估一开跑就 Unknown column」—— 界面只显示「批次失败」，
    读面（列表/报告）全都正常，所以只能靠这条用例兜。
    """
    import sqlalchemy as sa

    from octoever.models.utilities import ensure_nl2sql_eval_tables

    eng = sa.create_engine("sqlite://")
    with eng.begin() as conn:
        conn.execute(sa.text(
            "CREATE TABLE nl2sql_eval_items (id VARCHAR(32) PRIMARY KEY, run_id VARCHAR(32))"))

    ensure_nl2sql_eval_tables(eng)

    with eng.begin() as conn:
        cols = {c["name"] for c in sa.inspect(conn).get_columns("nl2sql_eval_items")}
    # C 批（O-13 / O-10#4）在同一处补了归因三列：漏加 = 评估写面第一条就死。
    # 宽松判据那列同理：`relaxed_match` 是 ORM 映射列，缺列 ⇒ 整批 SELECT 直接 500。
    assert {"metric_hit", "metric_first",
            "cause", "cause_detail", "semantic_terms", "relaxed_match"} <= cols


class TestAdminGate:
    """标注受众是**业务管理员**：`admin` 必须能进，不能只认 `super_admin`。"""

    @staticmethod
    def _req(role: str):
        from types import SimpleNamespace

        return SimpleNamespace(scope={"username": "u", "tenant_id": "t-gate",
                                      "role": role})

    def test_business_admin_is_allowed(self):
        from octoever.admin.nl2sql_eval_routes import _ctx

        assert _ctx(self._req("admin")) == ("t-gate", "u")

    def test_viewer_is_rejected(self):
        from fastapi import HTTPException

        from octoever.admin.nl2sql_eval_routes import _ctx

        with pytest.raises(HTTPException) as ei:
            _ctx(self._req("viewer"))
        assert ei.value.status_code == 403


class TestRunRoute:
    """`POST /runs` 的三条边界：集不存在 / 同集并发 / 后台异常要收尾。

    🔴 后两条是**静默**的：并发会跑两批互相覆盖 `done_items`；任务抛异常没人接
    ⇒ 批次永远停在 `running`，界面只会一直转。
    """

    @staticmethod
    def _req():
        from types import SimpleNamespace

        return SimpleNamespace(scope={"username": "u", "tenant_id": "t-run",
                                      "role": "admin"})

    def test_unknown_set_is_404(self):
        import asyncio

        from fastapi import HTTPException

        from octoever.admin import nl2sql_eval_routes as routes

        with pytest.raises(HTTPException) as ei:
            asyncio.run(routes.start_run(self._req(), routes.RunIn(set_id="nope")))
        assert ei.value.status_code == 404

    def test_second_batch_on_the_same_set_is_409(self):
        import asyncio

        from fastapi import HTTPException

        from octoever.admin import nl2sql_eval_routes as routes

        s = ev.create_set("集", "t-run", cases=[
            {"question": "有多少用户", "expected_sql": "SELECT COUNT(*) FROM users"},
        ])

        async def scenario():
            async def _forever():
                await asyncio.sleep(60)

            task = asyncio.create_task(_forever())
            routes._ACTIVE[s["id"]] = task
            try:
                with pytest.raises(HTTPException) as ei:
                    await routes.start_run(self._req(), routes.RunIn(set_id=s["id"]))
                assert ei.value.status_code == 409
            finally:
                task.cancel()
                routes._ACTIVE.pop(s["id"], None)

        asyncio.run(scenario())

    def test_run_id_is_pre_generated_and_failure_is_closed(self, monkeypatch):
        import asyncio

        from octoever.admin import nl2sql_eval_routes as routes

        s = ev.create_set("集", "t-run", cases=[
            {"question": "有多少用户", "expected_sql": "SELECT COUNT(*) FROM users"},
        ])
        seen: dict = {}

        async def _boom(set_id, tenant_id, **kw):
            seen.update(kw, set_id=set_id)
            raise RuntimeError("模型挂了")

        monkeypatch.setattr(routes.ev, "run_eval", _boom)
        monkeypatch.setattr(routes.ev, "mark_run_failed",
                            lambda rid, err: seen.update(failed=rid, err=str(err)))

        async def scenario():
            out = await routes.start_run(self._req(), routes.RunIn(set_id=s["id"]))
            task = routes._ACTIVE[s["id"]]
            await task                      # 任务自己吞异常并收尾
            return out

        out = asyncio.run(scenario())
        assert out["run_id"] and seen["run_id"] == out["run_id"]
        assert seen["failed"] == out["run_id"], "后台抛异常必须把批次收尾成 failed"
        assert seen["err"] == "模型挂了"
        assert s["id"] not in routes._ACTIVE

    def test_start_run_reports_409_when_the_cli_holds_the_set(self):
        """CLI 是另一个进程，页面的 `_ACTIVE` 看不见它 —— 落库闸门必须挡在同步段。"""
        from fastapi import HTTPException

        from octoever.admin import nl2sql_eval_routes as routes

        s = ev.create_set("集", "t-run", cases=[
            {"question": "有多少用户", "expected_sql": "SELECT COUNT(*) FROM users"},
        ])
        TestRunConcurrencyGate._insert_run("r-cli", s["id"], minutes_ago=2, tenant="t-run")
        with pytest.raises(HTTPException) as ei:
            asyncio.run(routes.start_run(self._req(), routes.RunIn(set_id=s["id"])))
        assert ei.value.status_code == 409

    def test_delete_set_route_is_refused_while_a_batch_runs(self):
        from fastapi import HTTPException

        from octoever.admin import nl2sql_eval_routes as routes

        s = ev.create_set("集", "t-run")
        TestRunConcurrencyGate._insert_run("r-cli2", s["id"], minutes_ago=2, tenant="t-run")
        with pytest.raises(HTTPException) as ei:
            routes.delete_set(self._req(), s["id"])
        assert ei.value.status_code == 409, "删除会让在跑的任务继续往已删的集里写条目"
        assert ev.get_set(s["id"], "t-run") is not None

    def test_delete_set_route_removes_the_whole_set(self):
        from fastapi import HTTPException

        from octoever.admin import nl2sql_eval_routes as routes

        s = ev.create_set("集", "t-run", cases=[
            {"question": "有多少用户", "expected_sql": "SELECT COUNT(*) FROM users"},
        ])
        assert routes.delete_set(self._req(), s["id"]) == {"ok": True}
        assert ev.get_set(s["id"], "t-run") is None
        with pytest.raises(HTTPException) as ei:
            routes.delete_set(self._req(), s["id"])
        assert ei.value.status_code == 404


class TestStore:
    def test_set_cases_roundtrip(self):
        s = ev.create_set("测试集", "t-nl2sql", created_by="tester", cases=[
            {"question": "有多少用户", "expected_sql": "SELECT COUNT(*) FROM users"},
            {"question": "最近的订单", "expected_sql": "SELECT * FROM orders LIMIT 10"},
        ])
        assert s["id"]
        got = ev.get_set(s["id"], "t-nl2sql")
        assert got["case_count"] == 2
        cases = ev.list_cases(s["id"], "t-nl2sql")
        assert [c["seq"] for c in cases] == [0, 1]
        assert cases[0]["question"] == "有多少用户"

    def test_cross_tenant_is_invisible(self):
        s = ev.create_set("隔离", "tenant-a")
        assert ev.get_set(s["id"], "tenant-b") is None
        assert ev.list_cases(s["id"], "tenant-b") == []
        assert ev.list_sets("tenant-b") == []

    def test_delete_set_removes_children(self):
        s = ev.create_set("待删", "t-del", cases=[
            {"question": "q", "expected_sql": "SELECT 1"},
        ])
        assert ev.delete_set(s["id"], "t-del") is True
        assert ev.get_set(s["id"], "t-del") is None
        assert ev.list_cases(s["id"], "t-del") == []

    def test_rating_three_columns_move_together(self):
        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql_eval import (
            NL2SQLEvalItem,
            NL2SQLEvalRun,
            NL2SQLEvalSet,
        )

        session = get_meta_session()
        try:
            session.add(NL2SQLEvalSet(id="s1", tenant_id="t-rate", name="x"))
            session.add(NL2SQLEvalRun(id="r1", tenant_id="t-rate", set_id="s1"))
            session.add(NL2SQLEvalItem(id="i1", tenant_id="t-rate", run_id="r1",
                                       case_id="c1", seq=0, question="q"))
            session.commit()
        finally:
            session.close()

        assert ev.set_item_rating("i1", "good", "张三", "t-rate", run_id="r1") is True
        item = ev.list_items("r1", "t-rate")[0]
        assert item["rating"] == "good" and item["rated_by"] == "张三"
        assert item["rated_at"]

        ev.set_item_rating("i1", "", "张三", "t-rate", run_id="r1")
        item = ev.list_items("r1", "t-rate")[0]
        assert item["rating"] == "" and item["rated_by"] == "" and item["rated_at"] == ""

    def test_rating_rejects_wrong_run(self):
        from octoever.models.base import get_meta_session
        from octoever.models.nl2sql_eval import NL2SQLEvalItem, NL2SQLEvalRun

        session = get_meta_session()
        try:
            session.add(NL2SQLEvalRun(id="r2", tenant_id="t-rate2", set_id="s2"))
            session.add(NL2SQLEvalItem(id="i2", tenant_id="t-rate2", run_id="r2",
                                       case_id="c2", seq=0, question="q"))
            session.commit()
        finally:
            session.close()
        assert ev.set_item_rating("i2", "good", "x", "t-rate2", run_id="other") is False

    def test_rating_rejects_unknown_value(self):
        with pytest.raises(ValueError):
            ev.set_item_rating("i", "excellent", "x")

    def test_quality_summary_degrades_when_empty(self):
        q = ev.quality_summary("t-empty")
        # 表已建（conftest 走 create_all）⇒ available=True 但没有批次；
        # 🔴 关键是「没有批次」不能抛，也不能编一个 0% 出来。
        assert q["available"] is True
        assert q["latest"] is None
        assert q["trend"] == []
        assert q["case_count"] == 0


class TestOntologyArm:
    """本体 A/B 的**臂**必须从入口一路透传到 pipeline，且落进批次快照。

    🔴 判据的杀伤力：漏传 `use_ontology` ⇒ 两批都是 off，报告会显示「本体毫无影响」
    —— 一个**没有实验组**的实验，和"测了没用"长得一模一样（200 绿）。
    """

    @pytest.mark.asyncio
    async def test_use_ontology_reaches_pipeline_and_snapshot(self, monkeypatch):
        from types import SimpleNamespace

        from octoever.api import deps as deps_mod
        from octoever.api import pipeline as P

        s = ev.create_set("臂透传", "t-arm", cases=[
            {"question": "总共有多少案件", "expected_sql": "SELECT 1 AS n"},
        ])
        seen: list[bool] = []

        async def _fake_pipeline(req, **_kw):
            seen.append(bool(req.use_ontology))
            return {"sql": "SELECT 1 AS n", "executed": True, "row_count": 1,
                    "columns": ["n"], "rows": [[1]], "validation_errors": [],
                    "confidence": {"score": 90}, "total_elapsed_ms": 1}

        class _Exec:
            async def execute_async(self, sql, max_rows=None, **_kw):
                return SimpleNamespace(success=True, columns=["n"], rows=[[1]],
                                       row_count=1, truncated=False, error="")

        monkeypatch.setattr(P, "run_pipeline", _fake_pipeline)
        monkeypatch.setattr(deps_mod, "get_executor", lambda *a, **k: _Exec())

        run = await ev.run_eval(s["id"], "t-arm", use_ontology=True)

        assert seen == [True], "use_ontology 没传到 NLQueryRequest ⇒ on 臂不存在"
        assert run["config_snapshot"]["use_ontology"] is True, "快照没记臂 ⇒ 两批无法区分"

        # 默认（关）也必须**显式**记 False，⛔ 不是缺键
        run2 = await ev.run_eval(s["id"], "t-arm")
        assert run2["config_snapshot"]["use_ontology"] is False

    @pytest.mark.asyncio
    async def test_candidates_pin_reaches_pipeline_and_snapshot(self, monkeypatch):
        """评测要固定候选数：候选（0.0/0.5/0.8 三路取最优）是**随机源**，
        同配置重跑会抖几道题，那个抖动会淹没 3~5pp 的 A/B 差异。

        🔴 判据的杀伤力：只记快照不传请求 ⇒ 批次上写着 `sql_gen_candidates=1`，
        实际还是 3 路并行 —— 指纹是假的，比没有指纹更危险。
        """
        from types import SimpleNamespace

        from octoever.api import deps as deps_mod
        from octoever.api import pipeline as P

        s = ev.create_set("候选数钉死", "t-arm", cases=[
            {"question": "总共有多少案件", "expected_sql": "SELECT 1 AS n"},
        ])
        seen: list[Any] = []

        async def _fake_pipeline(req, **_kw):
            seen.append(req.sql_candidates)
            return {"sql": "SELECT 1 AS n", "executed": True, "row_count": 1,
                    "columns": ["n"], "rows": [[1]], "validation_errors": [],
                    "confidence": {"score": 90}, "total_elapsed_ms": 1}

        class _Exec:
            async def execute_async(self, sql, max_rows=None, **_kw):
                return SimpleNamespace(success=True, columns=["n"], rows=[[1]],
                                       row_count=1, truncated=False, error="")

        monkeypatch.setattr(P, "run_pipeline", _fake_pipeline)
        monkeypatch.setattr(deps_mod, "get_executor", lambda *a, **k: _Exec())

        run = await ev.run_eval(s["id"], "t-arm", candidates=1)
        assert seen == [1], "候选数没传到 NLQueryRequest ⇒ 这一批还是 3 路随机"
        assert run["config_snapshot"]["sql_gen_candidates"] == 1, "快照记成全局值 ⇒ 假指纹"

        run2 = await ev.run_eval(s["id"], "t-arm")
        assert seen[-1] is None
        assert (run2["config_snapshot"]["sql_gen_candidates"]
                == ev.settings.sql_gen_candidates), "未指定时必须记全局实际值"
