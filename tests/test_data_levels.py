"""数据分级标签（P2a）测试 —— 独立状态、独立文件、不改出口。

红线（`docs/archive/data-governance-product-design.md` §8.5）：
- 未分级 = 空串，⛔ 不是 public；
- 分级⛔ 不写进 `masking.json`（出口热路径），两者文件与形状互不影响；
- v1 不改 `DataMasker.apply()` 的任何行为。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import octoever.utils.data_levels as dl
from octoever.main import app
from octoever.utils.data_levels import DataLevelStore, get_levels_store


@pytest.fixture
def store(tmp_path, monkeypatch):
    """每个用例一个临时 data 根 —— 绝不写仓库里的 `data/`。"""
    monkeypatch.setattr(dl, "settings", SimpleNamespace(project_root=tmp_path))
    monkeypatch.setattr(dl, "_level_stores", {})
    return DataLevelStore(tenant_id="default")


class TestDataLevelStore:
    def test_set_get_and_clear(self, store):
        assert store.get_levels() == {}
        assert store.get_level("orders", "phone") == ""      # 未分级，⛔ 不是 public

        store.set_level("orders", "phone", "sensitive", by="admin")
        assert store.get_levels() == {"orders": {"phone": "sensitive"}}
        assert store.get_level("orders", "phone") == "sensitive"
        assert store.get_level("orders", "name") == ""

        store.set_level("orders", "phone", "")
        assert store.get_levels() == {}
        assert store.get_level("orders", "phone") == ""

    def test_rejects_unknown_level(self, store):
        with pytest.raises(ValueError):
            store.set_level("orders", "phone", "top_secret")

    def test_file_keeps_metadata(self, store, tmp_path):
        store.set_level("orders", "phone", "core", by="alice")
        raw = json.loads((tmp_path / "data" / "default" / "data_levels.json").read_text("utf-8"))
        assert raw["orders"]["phone"]["level"] == "core"
        assert raw["orders"]["phone"]["by"] == "alice"
        assert raw["orders"]["phone"]["updated_at"]

    def test_separate_file_from_masking(self, store, tmp_path):
        """分级⛔ 不能落进 masking.json（出口热路径的形状被 apply() 钉死）。"""
        store.set_level("orders", "phone", "sensitive")
        base = tmp_path / "data" / "default"
        assert (base / "data_levels.json").exists()
        assert not (base / "masking.json").exists()

    def test_corrupt_file_degrades_to_unrated_not_public(self, tmp_path, monkeypatch):
        base = tmp_path / "data" / "default"
        base.mkdir(parents=True)
        (base / "data_levels.json").write_text("{not json", encoding="utf-8")
        monkeypatch.setattr(dl, "settings", SimpleNamespace(project_root=tmp_path))
        s = DataLevelStore(tenant_id="default")
        assert s.get_levels() == {}
        assert s.get_level("orders", "phone") == ""


class TestLevelsApi:
    @pytest.fixture
    def admin_token(self):
        import octoever.config as _config
        _config.settings.jwt_secret = "test-secret-for-level-tests"
        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore

        UserStore().create("admin", "Admin@12345", "default", role="admin")
        return create_token("admin", "default", "admin")

    @pytest.fixture
    def client(self, admin_token):
        return TestClient(app, headers={"Authorization": f"Bearer {admin_token}"})

    @pytest.fixture(autouse=True)
    def _isolate(self, tmp_path, monkeypatch):
        monkeypatch.setattr(dl, "settings", SimpleNamespace(project_root=tmp_path))
        monkeypatch.setattr(dl, "_level_stores", {})

    def test_put_get_clear(self, client):
        assert client.get("/api/v1/masking/levels").json() == {}

        r = client.post("/api/v1/masking/levels",
                        json={"table": "orders", "column": "phone", "level": "sensitive"})
        assert r.status_code == 200, r.text
        assert client.get("/api/v1/masking/levels").json() == {"orders": {"phone": "sensitive"}}

        # 空串 = 清除 ⇒ 回到未分级（键整个消失，⛔ 不是变成 public）
        r = client.post("/api/v1/masking/levels",
                        json={"table": "orders", "column": "phone", "level": ""})
        assert r.status_code == 200
        assert client.get("/api/v1/masking/levels").json() == {}

    def test_invalid_level_400(self, client):
        r = client.post("/api/v1/masking/levels",
                        json={"table": "orders", "column": "phone", "level": "top_secret"})
        assert r.status_code == 400

    def test_missing_fields_400(self, client):
        assert client.post("/api/v1/masking/levels", json={"table": "orders"}).status_code == 400
        assert client.post("/api/v1/masking/levels",
                           json={"table": "", "column": "phone", "level": "public"}).status_code == 400

    def test_requires_permission(self):
        c = TestClient(app)
        assert c.get("/api/v1/masking/levels").status_code in (401, 403)

    def test_masking_config_untouched(self, client):
        """分级接口⛔ 不能顺手改脱敏配置（两个文件、两条路径）。"""
        before = client.get("/api/v1/masking/config").json()
        client.post("/api/v1/masking/levels",
                    json={"table": "orders", "column": "phone", "level": "core"})
        assert client.get("/api/v1/masking/config").json() == before


class TestMaskingApplyByteIdentical:
    """§8.7：分级是独立文件 —— 出口 `apply()` 的形状与输出逐字节不变。

    `masking.json` 在每次查询的热路径上（`api/pipeline.py`），分级只要有一丝
    渗透进 `apply()`，出口脱敏就在静默改变。这条用例把输出**逐字钉死**。
    """

    @pytest.fixture(autouse=True)
    def _isolate(self, tmp_path, monkeypatch):
        import octoever.utils.data_masking as dm

        monkeypatch.setattr(dm, "settings", SimpleNamespace(project_root=tmp_path))
        monkeypatch.setattr(dm, "_maskers", {})
        monkeypatch.setattr(dl, "settings", SimpleNamespace(project_root=tmp_path))
        monkeypatch.setattr(dl, "_level_stores", {})
        self._tmp = tmp_path

    def test_apply_pinned_and_level_changes_nothing(self):
        import octoever.utils.data_masking as dm

        masker = dm.get_masker("default")
        masker.set_config("orders", "phone", "手机号")

        cols = ["phone", "name"]
        rows = [["13800138000", "张三"], ["", "李四"]]
        before = masker.apply(cols, rows)
        assert before == [["138****8000", "张*"], ["", "李*"]]

        masking_path = self._tmp / "data" / "default" / "masking.json"
        masking_bytes = masking_path.read_bytes()

        # 打上「核心」级别并落盘
        get_levels_store("default").set_level("orders", "phone", "core", by="admin")
        assert (self._tmp / "data" / "default" / "data_levels.json").exists()

        # 出口行为不变：同一份输入同一份输出，masking.json 也一个字节没动
        assert masker.apply(cols, rows) == before
        assert masking_path.read_bytes() == masking_bytes
