"""爬虫版本快照测试（P2-①）—— 落库钩子记录 + 列表/查看/删除 + 超管恢复。

- 存储：meta 库（conftest 临时 SQLite）crawl_versions 表；
- 恢复：monkeypatch get_connector 到临时 SQLite 落库表（仿 test_crawl_persist 模式）；
- 路由：TestClient + JWT（仿 test_crawl_metrics）。
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine

from octoever.crawl import versioning
from octoever.crawl.versioning import (
    delete_version,
    get_version,
    list_versions,
    record_snapshot,
    restore_version,
)
from octoever.extraction.engine_persist import _save_results_to_db


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _snap(rows, source="cs_v", source_name="版本源"):
    return record_snapshot("default", source, source_name, "crawl_cases", "", "t_v", rows)


# ───────────────────────── 存储：记录 / 列表 / 查看 / 删除 ─────────────────────────

class TestStore:
    def test_record_snapshot_fields(self):
        vid = _snap([{"source_ref": "crawl:https://a", "title": "甲", "_crawled_at": "2026-08-29 10:00:00"}])
        assert vid is not None
        v = get_version("default", vid)
        assert v["source_id"] == "cs_v" and v["source_name"] == "版本源"
        assert v["target_table"] == "crawl_cases" and v["row_count"] == 1
        assert v["data"][0]["title"] == "甲"
        assert v["data"][0]["_crawled_at"] == "2026-08-29 10:00:00"
        assert v["snapshot_at"]

    def test_sanitize_config_keeps_crawl_and_alerts(self):
        """C4：快照配置白名单补全 crawl（整站递归上限）与 alerts（告警配置）。"""
        conf = versioning._sanitize_config({
            "name": "整站源",
            "type": "whole_site",
            "seeds": ["https://example.com/"],
            "allowed_domains": ["example.com"],
            "parse": {"selector": "a", "content_selector": "", "pagination": ""},
            "fields": [],
            "fetch": {"proxy": "http://user:pass@proxy.example:8080", "cookies": {"sid": "s"}},
            "crawl": {"max_depth": 3, "max_pages": 100, "min_content_len": 200},
            "alerts": {"enabled": True, "channels": ["email"]},
            "status": "approved",  # 运行时状态应被剥离
            "enabled": True,
            "anti_crawl": {"paused": True},  # 运行时状态应被剥离
        })
        assert conf["crawl"] == {"max_depth": 3, "max_pages": 100, "min_content_len": 200}
        assert conf["alerts"] == {"enabled": True, "channels": ["email"]}
        assert "status" not in conf and "enabled" not in conf and "anti_crawl" not in conf
        # 凭据仍按既有规则脱敏
        assert conf["fetch"]["proxy"] == "http://proxy.example:8080"
        assert conf["fetch"]["cookies"] == {}

    def test_sanitize_config_keeps_content_crypt(self):
        """v0.41：content_crypt 是配置性开关 → 快照 config 保留（溯源当时是否压密）。"""
        conf = versioning._sanitize_config({
            "name": "加密源", "type": "single_page", "seeds": ["https://example.com/"],
            "content_crypt": True,
            "status": "approved",  # 运行时状态剥离
        })
        assert conf["content_crypt"] is True
        assert "status" not in conf
        conf2 = versioning._sanitize_config({"name": "x", "type": "single_page",
                                             "seeds": [], "content_crypt": False})
        assert conf2["content_crypt"] is False

    def test_record_snapshot_requires_source_and_rows(self):
        assert record_snapshot("default", "", "n", "t", "", "x", [{"a": 1}]) is None
        assert record_snapshot("default", "cs", "n", "t", "", "x", []) is None

    def test_payload_bytes_match_the_wire_encoding(self):
        """量的必须与真发出去的**同一口径**：stdlib `json.dumps` 默认 `ensure_ascii=True`。

        口径反了就是「低估」：中文正文按 UTF-8 算 3 字节，实际 wire 上是 `\\uXXXX` 6 字符；
        latin-1 乱码（U+0080~U+00FF）更是 2 字节 → 6 字符，**差 3 倍**。148MB 会被量成 49MB，
        32MB 的闸门形同虚设 —— 这正是 run 210 能撞穿 `max_allowed_packet` 的原因。
        """
        rows = [{"content": "上海政策文件" * 50}]
        assert versioning._snapshot_payload_bytes(rows) == len(json.dumps(rows).encode("utf-8"))
        assert versioning._snapshot_payload_bytes(rows) > len(
            json.dumps(rows, ensure_ascii=False).encode("utf-8"))

    def test_payload_bytes_fail_open_on_unserializable(self):
        """量不出来（行里混进 datetime）→ 返回 0 = 不拦，交给既有的 except 去报。"""
        from datetime import datetime
        assert versioning._snapshot_payload_bytes([{"t": datetime(2026, 9, 15)}]) == 0

    def test_oversize_snapshot_skipped_before_touching_db(self, monkeypatch, caplog):
        """超上限 → **在拿 session 之前**就返回 None。

        真发出去不是「写入失败」这么轻：服务端在收包途中掐断连接（2006 MySQL server has
        gone away），连接池里那条连接报废，而异常会被降级成一条 WARNING —— 用户只看得到
        「产出 144 行却没有版本快照」。所以这里连 session 都不该开。
        """
        monkeypatch.setattr(versioning, "_SNAPSHOT_PAYLOAD_MAX_BYTES", 10)

        def _boom():
            raise AssertionError("超限时不该去碰 meta 库")

        monkeypatch.setattr(versioning, "get_meta_session", _boom)
        with caplog.at_level("WARNING"):
            assert record_snapshot("default", "cs_big", "大源", "", "", "t_big",
                                   [{"content": "x" * 200}]) is None
        # 跳过必须**留痕**：没有这条 WARNING，用户在界面上只能看到「有产出但没有快照」
        assert any("版本快照跳过" in r.getMessage() for r in caplog.records)

    def test_under_cap_still_writes_normally(self, monkeypatch):
        """闸门不许误伤：判据是 `>` 不是 `>=`，**正好等于上限**照写。"""
        rows = [{"source_ref": "crawl:https://a", "title": "甲"}]
        monkeypatch.setattr(versioning, "_SNAPSHOT_PAYLOAD_MAX_BYTES",
                            versioning._snapshot_payload_bytes(rows))
        assert _snap(rows) is not None

    def test_record_snapshot_failure_swallowed(self, monkeypatch):
        """写路径炸掉 → 不冒泡返回 None（版本失败不应阻断落库）。"""

        class _Boom:
            def __init__(self, **kw):
                raise RuntimeError("meta down")

        monkeypatch.setattr(versioning, "CrawlVersion", _Boom)
        assert record_snapshot("default", "cs_x", "n", "t", "", "x", [{"a": 1}]) is None

    def test_list_order_filter_excludes_data(self):
        v1 = _snap([{"source_ref": "crawl:https://a", "title": "旧"}])
        v2 = _snap([{"source_ref": "crawl:https://b", "title": "新"}])
        other = _snap([{"source_ref": "crawl:https://x", "title": "其他"}], source="cs_other")
        all_v = list_versions("default")
        assert [v["id"] for v in all_v] == [other, v2, v1]  # snapshot_at 倒序（新→旧）
        assert all("data" not in v for v in all_v)  # 列表不返回大载荷
        fil = list_versions("default", source_id="cs_v")
        assert [v["id"] for v in fil] == [v2, v1]

    def test_get_version_missing_and_other_tenant(self):
        assert get_version("default", 999999) is None
        vid = _snap([{"source_ref": "crawl:https://a", "title": "甲"}])
        assert get_version("other_tenant", vid) is None

    def test_delete_version(self):
        vid = _snap([{"source_ref": "crawl:https://a", "title": "甲"}])
        assert delete_version("default", vid) is True
        assert get_version("default", vid) is None
        assert delete_version("default", vid) is False


# ───────────────────────── 恢复：写回落库表 ─────────────────────────

class TestRestore:
    def _landing(self, tmp_path, name="restore_tbl"):
        return create_engine(f"sqlite:///{tmp_path}/{name}.db")

    def _patch_connector(self, monkeypatch, engine):
        monkeypatch.setattr(
            "octoever.db.tenant_connector.get_connector",
            lambda tid, datasource_id=None: SimpleNamespace(engine=engine),
        )

    def _version_in(self, rows, table="restore_tbl"):
        return record_snapshot("default", "cs_r", "恢复源", table, "", "t_r", rows)

    def test_restore_upserts_existing_and_inserts_new(self, tmp_path, monkeypatch):
        engine = self._landing(tmp_path)
        with engine.connect() as conn:  # 预置旧值行
            conn.execute(sa.text("CREATE TABLE restore_tbl (id INTEGER PRIMARY KEY, task_id TEXT, source_ref TEXT, title TEXT, created_at TEXT)"))
            conn.execute(sa.text("INSERT INTO restore_tbl (id, task_id, source_ref, title, created_at) VALUES (1, 'old', 'crawl:https://a', '旧值', '2026-08-01 00:00:00')"))
            conn.commit()
        self._patch_connector(monkeypatch, engine)
        vid = self._version_in([
            {"task_id": "t_r", "source_ref": "crawl:https://a", "title": "新值", "created_at": "2026-08-29 10:00:00"},
            {"task_id": "t_r", "source_ref": "crawl:https://b", "title": "新增", "created_at": "2026-08-29 10:00:00"},
        ])
        result = restore_version("default", vid)
        assert result["restored"] == 2
        rows = dict(engine.connect().execute(sa.text("SELECT source_ref, title FROM restore_tbl")).fetchall())
        assert rows == {"crawl:https://a": "新值", "crawl:https://b": "新增"}  # 旧值被覆盖、新增行插入

    def test_restore_creates_missing_table(self, tmp_path, monkeypatch):
        engine = self._landing(tmp_path)
        self._patch_connector(monkeypatch, engine)
        vid = self._version_in([
            {"task_id": "t_r", "source_ref": "crawl:https://a", "title": "甲",
             "duration_ms": 10, "confidence_avg": 0.9, "created_at": "2026-08-29 10:00:00"},
        ])
        result = restore_version("default", vid)
        assert result["rows"] == 1
        # 表被自动创建，Float 列类型正确
        rows = engine.connect().execute(sa.text("SELECT source_ref, title, duration_ms, confidence_avg FROM restore_tbl")).fetchall()
        assert rows[0] == ("crawl:https://a", "甲", 10.0, 0.9)

    def test_restore_adds_missing_column(self, tmp_path, monkeypatch):
        engine = self._landing(tmp_path)
        with engine.connect() as conn:
            conn.execute(sa.text("CREATE TABLE restore_tbl (id INTEGER PRIMARY KEY, source_ref TEXT, title TEXT)"))
            conn.execute(sa.text("INSERT INTO restore_tbl (id, source_ref, title) VALUES (1, 'crawl:https://a', '旧')"))
            conn.commit()
        self._patch_connector(monkeypatch, engine)
        vid = self._version_in([
            {"source_ref": "crawl:https://a", "title": "新", "extra_field": "多出来的一列"},
        ])
        restore_version("default", vid)
        cols = [c["name"] for c in sa.inspect(engine).get_columns("restore_tbl")]
        assert "extra_field" in cols  # 幂等 ALTER ADD
        rows = engine.connect().execute(sa.text("SELECT source_ref, title, extra_field FROM restore_tbl")).fetchall()
        assert rows[0] == ("crawl:https://a", "新", "多出来的一列")

    def test_restore_copies_ciphertext_opaque(self, tmp_path, monkeypatch):
        """content_crypt：restore 从快照读到的已是 oc1 密文行 → 不透明拷贝回表（不双重加密/不解密）。"""
        from octoever.crawl.content_crypt import decrypt_text, encrypt_text
        envelope = encrypt_text("正文原文-恢复应保持密文")
        engine = self._landing(tmp_path)
        self._patch_connector(monkeypatch, engine)
        vid = self._version_in([
            {"source_ref": "crawl:https://a", "title": "甲", "content": envelope},
        ])
        result = restore_version("default", vid)
        assert result["rows"] == 1
        row = engine.connect().execute(sa.text(
            "SELECT source_ref, title, content FROM restore_tbl")).one()
        assert row[2] == envelope          # 原样密文落表（非双重加密）
        assert decrypt_text(row[2]) == "正文原文-恢复应保持密文"

    def test_restore_missing_version_raises(self, tmp_path, monkeypatch):
        self._patch_connector(monkeypatch, self._landing(tmp_path, "n"))
        with pytest.raises(ValueError):
            restore_version("default", 999999)

    def test_restore_empty_data_raises(self, tmp_path, monkeypatch):
        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlVersion
        session = get_meta_session()
        ver = CrawlVersion(tenant_id="default", source_id="cs_r", source_name="恢复源",
                           target_table="restore_tbl", datasource_id="", task_id="t", data=[])
        session.add(ver)
        session.commit()
        vid = ver.id
        session.close()
        self._patch_connector(monkeypatch, self._landing(tmp_path, "n"))
        with pytest.raises(ValueError):
            restore_version("default", vid)


# ───────────────────────── 落库钩子：crawl 保存后自动记录版本 ─────────────────────────

class TestSaveHook:
    async def _persist(self, tmp_path, monkeypatch, source=None):
        engine = create_engine(f"sqlite:///{tmp_path}/hook.db")
        monkeypatch.setattr(
            "octoever.db.tenant_connector.get_connector",
            lambda tid, datasource_id=None: SimpleNamespace(engine=engine),
        )
        from octoever.extraction import engine_persist

        async def fake_landing(*a, **k):
            pass

        monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", fake_landing)
        results = [{
            "id": "r1", "index": 0, "source_ref": "crawl:https://example.com/a",
            "source_content": "原始内容", "extracted": {"title": "标题A"},
            "confidence": {}, "model_name": "m", "duration_ms": 10,
            "status": "success", "error": "", "created_at": "2026-08-29 10:00:00",
        }]
        store = SimpleNamespace(
            get_config=lambda cid: None,
            get_results=lambda task_id, status="", limit=50: list(results),
            update_result=lambda *a, **k: True,
            update_task=lambda *a, **k: None,
        )
        task = SimpleNamespace(
            id="t_hook_1", config_id="",
            source=source or {"type": "crawl", "crawl_source_id": "cs_hook"},
            exec_settings={"target_table": "hook_tbl", "conflict_strategy": "overwrite"},
        )
        saved = await _save_results_to_db(task, store, lambda *a: None, tenant_id="default")
        return saved, engine

    def test_crawl_save_records_snapshot(self, tmp_path, monkeypatch):
        saved, engine = asyncio.run(self._persist(tmp_path, monkeypatch))
        assert saved == 1
        rows = engine.connect().execute(sa.text("SELECT source_ref, title FROM hook_tbl")).fetchall()
        assert rows[0][0] == "crawl:https://example.com/a"
        # meta 库 crawl_versions 出现该源记录，行数与落库一致
        from octoever.models.base import get_meta_session
        session = get_meta_session()
        try:
            v = session.execute(sa.text(
                "SELECT source_id, target_table, row_count, data FROM crawl_versions WHERE tenant_id='default'"
            )).first()
        finally:
            session.close()
        assert v is not None
        assert v[0] == "cs_hook" and v[1] == "hook_tbl" and v[2] == 1
        assert json.loads(v[3])[0]["source_ref"] == "crawl:https://example.com/a"

    def test_non_crawl_save_no_snapshot(self, tmp_path, monkeypatch):
        saved, _ = asyncio.run(
            self._persist(tmp_path, monkeypatch, source={"type": "file", "path": "/tmp/x.txt"}))
        assert saved == 1
        from octoever.models.base import get_meta_session
        session = get_meta_session()
        try:
            n = session.execute(sa.text("SELECT count(*) FROM crawl_versions")).scalar()
        finally:
            session.close()
        assert n == 0


# ───────────────────────── 路由：列表 / 详情 / 恢复 / 删除 ─────────────────────────

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-versioning"


class TestRoutes:
    def _users(self):
        from octoever.auth.user_store import UserStore
        UserStore().create("ver_sa", "VersSa@12345", "default", role="super_admin")
        UserStore().create("ver_ed", "VersEd@12345", "default", role="editor")

    def _tokens(self):
        from octoever.auth.jwt_handler import create_token
        return (create_token("ver_sa", "default", "super_admin"),
                create_token("ver_ed", "default", "editor"))

    def _client(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def _seed_version(self):
        return _snap([{"source_ref": "crawl:https://a", "title": "甲"}])

    def test_list_and_detail(self, _jwt_secret):
        self._users()
        token, _ = self._tokens()
        vid = self._seed_version()
        c = self._client()
        r = c.get("/api/v1/crawl/versions", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        lst = r.json()
        assert len(lst) == 1 and lst[0]["id"] == vid and "data" not in lst[0]
        r2 = c.get(f"/api/v1/crawl/versions/{vid}", headers={"Authorization": f"Bearer {token}"})
        assert r2.status_code == 200 and r2.json()["data"][0]["title"] == "甲"
        assert c.get("/api/v1/crawl/versions/999999",
                     headers={"Authorization": f"Bearer {token}"}).status_code == 404

    def test_detail_decrypts_content_ciphertext(self, _jwt_secret):
        """v0.41：版本详情是「人类读出口」→ data 里 oc1 密文返回前统一解密；非密文格直通。"""
        from octoever.crawl.content_crypt import encrypt_text
        self._users()
        token, _ = self._tokens()
        vid = record_snapshot(
            "default", "cs_cc", "加密源", "crawl_cases", "", "t_v",
            [{"source_ref": "crawl:https://a", "title": "标题甲",
              "content": encrypt_text("版本详情应出明文正文"), "views": 3}],
        )
        c = self._client()
        r = c.get(f"/api/v1/crawl/versions/{vid}", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        row = r.json()["data"][0]
        assert row["content"] == "版本详情应出明文正文"   # 密文已还原
        assert row["views"] == 3 and row["title"] == "标题甲"  # 非密文直通

    def test_restore_requires_super(self, _jwt_secret, tmp_path, monkeypatch):
        self._users()
        sa_token, ed_token = self._tokens()
        vid = self._seed_version()
        c = self._client()
        # editor → 403
        assert c.post(f"/api/v1/crawl/versions/{vid}/restore",
                      headers={"Authorization": f"Bearer {ed_token}"}).status_code == 403
        # super → 200，真实写回临时落库表
        engine = create_engine(f"sqlite:///{tmp_path}/routes_restore.db")
        monkeypatch.setattr(
            "octoever.db.tenant_connector.get_connector",
            lambda tid, datasource_id=None: SimpleNamespace(engine=engine),
        )
        r2 = c.post(f"/api/v1/crawl/versions/{vid}/restore",
                    headers={"Authorization": f"Bearer {sa_token}"})
        assert r2.status_code == 200
        body = r2.json()
        assert body["restored"] == 1 and body["target_table"] == "crawl_cases"
        rows = engine.connect().execute(sa.text("SELECT source_ref, title FROM crawl_cases")).fetchall()
        assert rows[0] == ("crawl:https://a", "甲")

    def test_delete_requires_super(self, _jwt_secret):
        self._users()
        sa_token, ed_token = self._tokens()
        vid = self._seed_version()
        c = self._client()
        assert c.delete(f"/api/v1/crawl/versions/{vid}",
                        headers={"Authorization": f"Bearer {ed_token}"}).status_code == 403
        assert c.delete(f"/api/v1/crawl/versions/{vid}",
                        headers={"Authorization": f"Bearer {sa_token}"}).status_code == 200
        assert get_version("default", vid) is None

    def test_unauth_401(self):
        assert self._client().get("/api/v1/crawl/versions").status_code == 401
