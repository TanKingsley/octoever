"""分类分级联动（批 1-3）—— `data/{tenant}/level_policy.json` + 出口强制展示脱敏。

对应 `docs/archive/platform-capability-batch1-design.md` §3。四条红线：

1. 🔴 **缺策略 ⇒ 出口逐字节不变**（⚠️ 与「租户能力门控缺键必须=开」方向相反）；
2. 🔴 只作用于**展示出口** —— ⛔ 不改 SQL、⛔ 不参与 RLS / 成本防护 / 缓存键；
3. 🔴 每次真被分级脱敏的列必须计数（`mask_by_level_total{level=}`）；
4. 🔴 v1 管理员**不豁免**（阈值就是配置，不写死例外）。

⚠️ 每条用例都验过红（见各 docstring 的「变异」行）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import octoever.utils.data_levels as dl
import octoever.utils.data_masking as dm
from octoever.utils.data_levels import DataLevelStore, LevelPolicyStore

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def env(tmp_path, monkeypatch):
    """每个用例一个临时 data 根 —— 绝不读写仓库里的 `data/`。"""
    monkeypatch.setattr(dl, "settings", SimpleNamespace(project_root=tmp_path))
    monkeypatch.setattr(dm, "settings", SimpleNamespace(project_root=tmp_path))
    monkeypatch.setattr(dl, "_level_stores", {})
    monkeypatch.setattr(dl, "_policy_stores", {})
    monkeypatch.setattr(dm, "_maskers", {})
    return tmp_path


def _masker(tenant: str = "default"):
    return dm.get_masker(tenant)


class TestPolicyStore:
    def test_missing_file_is_no_policy(self, env):
        assert LevelPolicyStore().get_policy() == {}

    def test_set_get_clear(self, env):
        s = LevelPolicyStore()
        s.set_policy("core", 100)
        s.set_policy("sensitive", 40)
        assert s.get_policy() == {"sensitive": 40, "core": 100}   # 按阈值升序

        s.set_policy("core", None)                                # null = 清除
        assert s.get_policy() == {"sensitive": 40}
        s.set_policy("sensitive", "")                             # 空串 = 清除
        assert s.get_policy() == {}
        s.set_policy("core", 100)
        s.set_policy("core", 0)                                   # 0 = 不启用
        assert s.get_policy() == {}

    def test_file_shape_is_readable(self, env):
        LevelPolicyStore().set_policy("core", 100)
        raw = json.loads((env / "data" / "default" / "level_policy.json").read_text("utf-8"))
        assert raw == {"core": {"min_role_level": 100}}

    def test_separate_file_from_masking_and_levels(self, env):
        """⛔ 不能塞进 `masking.json`（出口热路径的解析形状被钉死）或 `data_levels.json`。"""
        LevelPolicyStore().set_policy("core", 100)
        base = env / "data" / "default"
        assert (base / "level_policy.json").exists()
        assert not (base / "masking.json").exists()
        assert not (base / "data_levels.json").exists()

    @pytest.mark.parametrize("level", ["top_secret", ""])
    def test_rejects_unknown_level(self, env, level):
        with pytest.raises(ValueError):
            LevelPolicyStore().set_policy(level, 40)

    @pytest.mark.parametrize("bad", [True, False, "abc", -1, 201])
    def test_rejects_bad_threshold(self, env, bad):
        # ⚠️ `isinstance(True, int)` 为真 ⇒ `true` 若被当成 1 就会静默改变输出
        with pytest.raises(ValueError):
            LevelPolicyStore().set_policy("core", bad)

    def test_corrupt_file_degrades_to_no_policy(self, env):
        base = env / "data" / "default"
        base.mkdir(parents=True)
        (base / "level_policy.json").write_text("{not json", encoding="utf-8")
        assert LevelPolicyStore().get_policy() == {}

    def test_bool_in_file_is_ignored(self, env):
        """手改文件写 `true` ⇒ 该条策略**不生效**（⛔ 不是变成阈值 1）。"""
        base = env / "data" / "default"
        base.mkdir(parents=True)
        (base / "level_policy.json").write_text(
            json.dumps({"core": {"min_role_level": True},
                        "sensitive": {"min_role_level": 40}}), encoding="utf-8")
        assert LevelPolicyStore().get_policy() == {"sensitive": 40}


class TestColumnLevelsMerge:
    def test_same_column_across_tables_takes_strictest(self, env):
        """出口只有列名没有表名 ⇒ 同名跨表按**最严**处理（方向是多脱敏，不会漏）。"""
        store = DataLevelStore()
        store.set_level("orders", "note", "public")
        store.set_level("users", "note", "core")
        assert store.column_levels() == {"note": "core"}


class TestApplyLevelMasking:
    def _pin(self, column: str, level: str) -> None:
        DataLevelStore().set_level("t", column, level)

    def test_no_policy_is_byte_identical(self, env):
        """🔴 缺策略 ⇒ 输出与改动前逐字相同（即使分级已打好、角色也很低）。

        角色取 **0**（未知角色 = `get_role_level` 的回落值）：这是缺键默认值最可能
        被写错的那一端 —— 若把「缺策略」当成「阈值 20」，20 级查看者看不出差别，
        只有 <20 的角色会被静默脱敏。

        变异（实测红，需**两处同改**）：删掉 `_level_forced` 开头的
        `if not policy: return {}` + 把 `policy.get(level)` 改成 `policy.get(level, 20)`。
        只删其中一处都仍绿 —— 早退那行本身不改变输出（只是省掉一次分级文件读取）。
        """
        self._pin("salary", "core")
        cols, rows = ["id", "salary"], [[1, 42]]
        out, report = _masker().apply_with_report(cols, rows, role_level=0)
        assert out == [[1, 42]]
        assert report.rules == {} and report.masked_columns == []

    def test_core_forced_below_threshold(self, env):
        """core 阈值 100、调用方 20 ⇒ 该列被脱敏，其余列不动。

        变异：把 `role_level >= need` 改成 `>` 之外的任何放宽 ⇒ 本条红。
        """
        self._pin("salary", "core")
        LevelPolicyStore().set_policy("core", 100)
        cols, rows = ["id", "salary"], [[1, "9999"]]
        out, report = _masker().apply_with_report(cols, rows, role_level=20)
        assert out == [[1, dm.LEVEL_GENERIC_MASK]]       # 无关键词命中 ⇒ 定长兜底
        assert report.masked_columns == ["salary"]
        assert report.rules == {"salary": "分级-核心"}
        assert report.masked_rows == 1

    def test_at_threshold_is_visible(self, env):
        self._pin("salary", "core")
        LevelPolicyStore().set_policy("core", 100)
        out, report = _masker().apply_with_report(["salary"], [["9999"]], role_level=100)
        assert out == [["9999"]] and report.masked_columns == []

    def test_keyword_column_reuses_existing_mask_fn(self, env):
        """列名命中现有规则 ⇒ 复用那条打码函数（⛔ 不新写一套）。"""
        self._pin("phone", "sensitive")
        LevelPolicyStore().set_policy("sensitive", 60)
        out, _ = _masker().apply_with_report(["phone"], [["13800138000"]], role_level=20)
        assert out == [["138****8000"]]

    def test_level_ignores_value_pattern(self, env):
        """分级是**承诺**：值不像手机号也要脱敏（⛔ 不像自动检测那样按正则放行）。"""
        self._pin("phone", "sensitive")
        LevelPolicyStore().set_policy("sensitive", 60)
        out, _ = _masker().apply_with_report(["phone"], [["not-a-phone"]], role_level=20)
        assert out != [["not-a-phone"]]

    def test_manual_rule_keeps_priority_and_no_double_mask(self, env, monkeypatch):
        """显式规则优先：分级只记账、不二次打码（二次打码的幂等性没有保证）。"""
        calls = []
        monkeypatch.setattr(dm, "_MASK_BY_LEVEL", _FakeCounter(calls))
        self._pin("contact", "core")
        LevelPolicyStore().set_policy("core", 100)
        m = _masker()
        m.set_config("t", "contact", "姓名")

        out, report = m.apply_with_report(["contact"], [["ABC"]], role_level=20)
        assert out == [["A*C"]]                          # 姓名规则（无条件执行）
        assert report.rules == {"contact": "姓名"}       # ⛔ 不是「分级-核心」
        assert calls == []                               # 不是分级把它遮住的 ⇒ 不计分级

    def test_role_level_none_disables_level_masking(self, env):
        """不传 `role_level` = 老调用点：策略配了也不生效（5 处既有调用点靠这条）。"""
        self._pin("salary", "core")
        LevelPolicyStore().set_policy("core", 100)
        assert _masker().apply(["salary"], [["9999"]]) == [["9999"]]

    def test_empty_column_is_not_counted(self, env, monkeypatch):
        """配了策略但整列都是空值 ⇒ 没遮住任何东西，⛔ 不进计数（计数要能当"拦没拦"用）。"""
        calls = []
        monkeypatch.setattr(dm, "_MASK_BY_LEVEL", _FakeCounter(calls))
        self._pin("salary", "core")
        LevelPolicyStore().set_policy("core", 100)
        out, report = _masker().apply_with_report(["salary"], [[None], [""]], role_level=20)
        assert out == [[None], [""]]
        assert report.masked_columns == []
        assert calls == []

    def test_counts_per_level(self, env, monkeypatch):
        calls = []
        monkeypatch.setattr(dm, "_MASK_BY_LEVEL", _FakeCounter(calls))
        self._pin("salary", "core")
        self._pin("phone", "sensitive")
        LevelPolicyStore().set_policy("core", 100)
        LevelPolicyStore().set_policy("sensitive", 40)
        _masker().apply_with_report(["salary", "phone"], [["1", "2"]], role_level=20)
        assert sorted(calls) == ["core", "sensitive"]

    def test_input_rows_not_mutated(self, env):
        self._pin("salary", "core")
        LevelPolicyStore().set_policy("core", 100)
        rows = [["9999"]]
        _masker().apply_with_report(["salary"], rows, role_level=20)
        assert rows == [["9999"]]                        # 返回新列表，原数据不动


class TestPipelineWiring:
    def test_pipeline_passes_role_level(self):
        """唯一的生产调用点必须把**调用方角色**传进去，否则策略文件永远不生效。

        变异：删掉 `role_level=get_role_level(role)` ⇒ 本条红。
        """
        src = (ROOT / "src/octoever/api/pipeline.py").read_text("utf-8")
        assert re.search(
            r"apply_with_report\(\s*columns,\s*rows_data,\s*role_level=get_role_level\(role\)",
            src), "出口脱敏没有传 role_level ⇒ level_policy 永远不会生效（静默）"


class TestApi:
    @pytest.fixture
    def client(self, env):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-level-policy-tests"
        from fastapi.testclient import TestClient

        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app

        UserStore().create("admin", "Admin@12345", "default", role="admin")
        token = create_token("admin", "default", "admin")
        return TestClient(app, headers={"Authorization": f"Bearer {token}"})

    def test_round_trip(self, client):
        assert client.get("/api/v1/masking/level-policy").json() == {}

        r = client.post("/api/v1/masking/level-policy",
                        json={"level": "core", "min_role_level": 100})
        assert r.status_code == 200, r.text
        assert client.get("/api/v1/masking/level-policy").json() == {"core": 100}

        r = client.post("/api/v1/masking/level-policy",
                        json={"level": "core", "min_role_level": None})
        assert r.status_code == 200
        assert client.get("/api/v1/masking/level-policy").json() == {}

    def test_invalid_inputs_400(self, client):
        assert client.post("/api/v1/masking/level-policy",
                           json={"level": "top_secret", "min_role_level": 40}).status_code == 400
        assert client.post("/api/v1/masking/level-policy",
                           json={"level": "core", "min_role_level": 999}).status_code == 400

    def test_levels_endpoint_untouched(self, client):
        """分级策略⛔ 不能顺手改分级标签或脱敏规则（三个文件、三条路径）。"""
        assert client.get("/api/v1/masking/levels").json() == {}
        client.post("/api/v1/masking/level-policy",
                    json={"level": "core", "min_role_level": 100})
        assert client.get("/api/v1/masking/levels").json() == {}
        assert client.get("/api/v1/masking/config").json() == {}

    def test_requires_permission(self, env):
        from fastapi.testclient import TestClient

        from octoever.main import app

        assert TestClient(app).get("/api/v1/masking/level-policy").status_code in (401, 403)

    def test_read_analyst_but_write_admin(self, env):
        """🔴 写门槛比打标高一级：这条配置会遮住**管理员自己**看到的查询结果。

        变异：把 POST 的 `system_config` 改回 `masking_config` ⇒ 本条红。
        """
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-level-policy-tests"
        from fastapi.testclient import TestClient

        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app

        UserStore().create("analyst1", "Analyst@12345", "default", role="analyst")
        token = create_token("analyst1", "default", "analyst")
        c = TestClient(app, headers={"Authorization": f"Bearer {token}"})

        assert c.get("/api/v1/masking/level-policy").status_code == 200
        assert c.post("/api/v1/masking/level-policy",
                      json={"level": "core", "min_role_level": 200}).status_code == 403


class _FakeCounter:
    """只记 `labels(level=…).inc()` 的调用序列。"""

    def __init__(self, sink: list[str]):
        self._sink = sink
        self._level = ""

    def labels(self, **kw):
        self._level = kw.get("level", "")
        return self

    def inc(self):
        self._sink.append(self._level)
