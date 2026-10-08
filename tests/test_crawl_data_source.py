"""数据源（站点资产台账 sds_*）测试 —— store 全方法 + 路由层（CRUD/批量/入口链接/关联源/SSRF/权限）。"""

import pytest
from fastapi.testclient import TestClient

from octoever.crawl.col_type_store import DEFAULT_COL_TYPES, get_col_type_store
from octoever.crawl.data_source_store import get_data_source_store
from octoever.crawl.source_store import get_crawl_source_store
from octoever.main import app

STORE = "default"  # 测试租户
URLS = "/api/v1/crawl/data-sources"


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库（autouse），此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id=STORE, name=STORE, database_url=""))
        session.commit()
    finally:
        session.close()


def _new_ds(**over):
    item = {
        "name": "示例站点",
        "domain": "example.com",
        "category": "科技",
        "tags": ["爬虫"],
        "description": "测试台账",
    }
    item.update(over)
    return get_data_source_store().create(STORE, item, "creator")


def _link_source(ds_id: str, **over):
    item = {
        "name": "关联源",
        "type": "list_page",
        "seeds": ["https://example.com/items"],
        "allowed_domains": ["example.com"],
        "data_source_id": ds_id,
    }
    item.update(over)
    return get_crawl_source_store().create(STORE, item, "creator")


# ───────────────────────── store 层 ─────────────────────────

class TestDataSourceStore:
    def test_create_defaults(self):
        ds = _new_ds()
        assert ds["id"].startswith("sds_")
        assert ds["domain"] == "example.com"
        assert ds["category"] == "科技"
        assert ds["enabled"] is True
        assert ds["urls"] == []
        assert ds["tags"] == ["爬虫"]

    def test_create_empty_name_rejected(self):
        with pytest.raises(ValueError):
            _new_ds(name="   ")

    def test_create_empty_domain_rejected(self):
        with pytest.raises(ValueError):
            _new_ds(domain="")

    def test_create_duplicate_domain_rejected(self):
        _new_ds()
        with pytest.raises(ValueError):
            _new_ds(name="重复", domain="https://example.com/")

    def test_create_missing_tenant_returns_none(self):
        ds = get_data_source_store().create("no_such_tenant", {"name": "x", "domain": "x.com"}, "c")
        assert ds is None

    def test_create_batch_single_write(self):
        """P2-A7：create_batch 单次读改写——已有域去重 + 批内去重，逐条错误保留（O(N) 取代逐条 O(N²)）。"""
        store = get_data_source_store()
        _new_ds(domain="example.com")  # 已有主域名
        added, errors = store.create_batch(STORE, [
            {"name": "甲", "domain": "example.com"},      # 与已有重复 → 错误
            {"name": "乙", "domain": "news.example.com"},  # 新域 → 落
            {"name": "丙", "domain": "news.example.com"},  # 批内重复 → 错误
            {"name": "丁", "domain": "blog.example.com"},  # 新域 → 落
        ], "creator")
        assert added == 2
        assert len(errors) == 2
        assert errors[0]["index"] == 0 and "已存在" in errors[0]["reason"]
        assert errors[1]["index"] == 2 and "已存在" in errors[1]["reason"]
        domains = {d["domain"] for d in store.list(STORE)}
        assert {"example.com", "news.example.com", "blog.example.com"} <= domains

    def test_create_batch_missing_tenant_raises(self):
        with pytest.raises(ValueError):
            get_data_source_store().create_batch("no_such_tenant", [{"name": "x", "domain": "x.com"}], "c")

    def test_add_url_batch_single_write(self):
        """P2-A7：add_url_batch 单次读改写——DS 内去重 + 批内去重，逐条错误保留。"""
        store = get_data_source_store()
        ds = _new_ds()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/home"})
        added, errors = store.add_url_batch(STORE, ds["id"], [
            {"url": "https://example.com/home"},  # 已有 → 错误
            {"url": "https://example.com/list"},  # 新 → 落
            {"url": "https://example.com/list"},  # 批内重复 → 错误
        ])
        assert added == 1
        assert len(errors) == 2
        assert errors[0]["index"] == 0 and "已存在" in errors[0]["reason"]
        assert errors[1]["index"] == 2 and "已存在" in errors[1]["reason"]
        urls = {u["url"] for u in store.list_urls(STORE, ds["id"])}
        assert urls == {"https://example.com/home", "https://example.com/list"}

    def test_add_url_batch_missing_ds_raises(self):
        with pytest.raises(ValueError):
            get_data_source_store().add_url_batch(STORE, "sds_nope", [{"url": "https://x.com"}])

    def test_get_and_list_with_counts(self):
        ds = _new_ds()
        _link_source(ds["id"])
        got = get_data_source_store().get(STORE, ds["id"])
        assert got["name"] == "示例站点"
        items = get_data_source_store().list(STORE)
        assert len(items) == 1
        assert items[0]["url_count"] == 0
        assert items[0]["linked_source_count"] == 1
        # list 不污染原始 JSON（深拷贝语义）
        items[0]["name"] = "篡改"
        assert get_data_source_store().get(STORE, ds["id"])["name"] == "示例站点"

    def test_get_missing_returns_none(self):
        assert get_data_source_store().get(STORE, "sds_nope") is None

    def test_update_rename_and_domain(self):
        store = get_data_source_store()
        ds = _new_ds()
        upd = store.update(STORE, ds["id"], {"name": "改名", "domain": "new.example.com"})
        assert upd["name"] == "改名"
        assert upd["domain"] == "new.example.com"
        assert store.get(STORE, ds["id"])["domain"] == "new.example.com"

    def test_update_domain_with_linked_source_rejected(self):
        store = get_data_source_store()
        ds = _new_ds()
        _link_source(ds["id"])
        with pytest.raises(ValueError):
            store.update(STORE, ds["id"], {"domain": "other.example.com"})

    def test_update_missing_returns_none(self):
        assert get_data_source_store().update(STORE, "sds_nope", {"name": "x"}) is None

    def test_delete_ok(self):
        store = get_data_source_store()
        ds = _new_ds()
        assert store.delete(STORE, ds["id"]) is True
        assert store.get(STORE, ds["id"]) is None

    def test_delete_linked_source_rejected(self):
        store = get_data_source_store()
        ds = _new_ds()
        _link_source(ds["id"])
        with pytest.raises(ValueError):
            store.delete(STORE, ds["id"])
        assert store.get(STORE, ds["id"]) is not None

    def test_delete_missing_returns_false(self):
        assert get_data_source_store().delete(STORE, "sds_nope") is False

    def test_source_count_for(self):
        store = get_data_source_store()
        ds = _new_ds()
        assert store.source_count_for(STORE, ds["id"]) == 0
        _link_source(ds["id"])
        assert store.source_count_for(STORE, ds["id"]) == 1

    def test_add_url_and_list(self):
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/home", "url_type": "home"})
        assert u["id"].startswith("su")
        assert u["url"] == "https://example.com/home"
        urls = store.list_urls(STORE, ds["id"])
        assert len(urls) == 1
        assert urls[0]["url_desc"] == ""

    def test_add_url_empty_rejected(self):
        with pytest.raises(ValueError):
            get_data_source_store().add_url(STORE, "sds_x", {"url": "  "})

    def test_add_url_duplicate_rejected(self):
        store = get_data_source_store()
        ds = _new_ds()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/home"})
        with pytest.raises(ValueError):
            store.add_url(STORE, ds["id"], {"url": "https://example.com/home"})

    def test_add_url_missing_ds_returns_none(self):
        assert get_data_source_store().add_url(STORE, "sds_nope", {"url": "https://x.com"}) is None

    def test_list_urls_missing_ds_returns_none(self):
        assert get_data_source_store().list_urls(STORE, "sds_nope") is None

    def test_update_url_desc(self):
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/home"})
        upd, cascaded = store.update_url(STORE, ds["id"], u["id"], {"url_desc": "首页"})
        assert upd["url_desc"] == "首页"
        assert cascaded == []          # 改描述不动 URL → 无级联对象

    def test_url_col_type_merge_semantics(self):
        """col_type 栏目类型（v0.47）：新增落键 trim/截 50；update_url 只并白名单出现键 →
        省略编辑不抹除已存值；显式空串 = 清除。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/economy", "col_type": "  经济 "})
        assert u["col_type"] == "经济"
        # 编辑其它字段省略 col_type → 已存值保留（无字段重写）
        upd, _ = store.update_url(STORE, ds["id"], u["id"], {"url_desc": "财经频道"})
        assert upd["col_type"] == "经济"
        # 显式空串 = 清除
        cleared, _ = store.update_url(STORE, ds["id"], u["id"], {"col_type": "  "})
        assert cleared["col_type"] == ""
        # 超长截 50
        long = store.add_url(STORE, ds["id"], {"url": "https://example.com/news", "col_type": "栏" * 60})
        assert len(long["col_type"]) == 50

    def test_update_url_cascades_to_referencing_sources(self):
        """被采集源 seeds 精确引用的入口链接改 URL → **级联改写**引用源的种子（不再是「拒绝」）。

        2026-09-11 口径翻转：站点更新实时同步到采集源，不受是否已关联的限制。
        """
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/items"})
        src = _link_source(ds["id"], seeds=["https://example.com/items"])

        upd, cascaded = store.update_url(STORE, ds["id"], u["id"], {"url": "https://example.com/other"})
        assert upd["url"] == "https://example.com/other"
        assert cascaded == ["关联源"]
        after = get_crawl_source_store().get(STORE, src["id"])
        assert after["seeds"] == ["https://example.com/other"]

    def test_update_url_cascade_keeps_parse_override_binding(self):
        """级联同时改了 urls[].url 与 source.seeds → 入口链接的独立解析**仍绑在该种子上**。

        这是选「级联改写」而非「删链接就解除关联」的关键收益：`access._url_override_for_seeds`
        按字符串精确相等配对，两侧同改才不会把 override 打散。
        """
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/items",
                                             "parse_override": {"content_selector": ".items-body"}})
        _link_source(ds["id"], seeds=["https://example.com/items"])
        store.update_url(STORE, ds["id"], u["id"], {"url": "https://example.com/other"})
        row = store.list_urls(STORE, ds["id"])[0]
        assert row["url"] == "https://example.com/other"
        assert row["parse_override"] == {"content_selector": ".items-body"}

    def test_update_url_multi_source_all_cascaded(self):
        """多个源引用同一 URL → 一次改写全部命中，源名去重上报。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/items"})
        a = _link_source(ds["id"], name="源甲", seeds=["https://example.com/items"])
        b = _link_source(ds["id"], name="源乙", seeds=["https://example.com/items", "https://example.com/x"])
        _, cascaded = store.update_url(STORE, ds["id"], u["id"], {"url": "https://example.com/new"})
        assert cascaded == ["源甲", "源乙"]
        assert get_crawl_source_store().get(STORE, a["id"])["seeds"] == ["https://example.com/new"]
        # 同源另一条不相关的种子不受影响
        assert get_crawl_source_store().get(STORE, b["id"])["seeds"] == \
            ["https://example.com/new", "https://example.com/x"]

    def test_update_url_out_of_scope_rewrite_rejected(self):
        """新 URL 主机不在站点授权域名内 → 拒绝：改后种子会被运行时域名闸静默拦掉。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/items"})
        _link_source(ds["id"], seeds=["https://example.com/items"])
        with pytest.raises(ValueError) as e:
            store.update_url(STORE, ds["id"], u["id"], {"url": "https://elsewhere.com/items"})
        assert "不在站点授权域名内" in str(e.value)
        # 拒绝是原子的：入口链接与源种子都没被改
        assert store.list_urls(STORE, ds["id"])[0]["url"] == "https://example.com/items"
        assert get_crawl_source_store().list(STORE)[0]["seeds"] == ["https://example.com/items"]

    def test_auto_attachment_defaults_off_and_accepts_bool(self):
        """站点级开关（v0.64）：默认关；更新走 `as_bool` —— CSV 回导进来的是字符串 `"false"`，
        裸真值判断会把它读成真（本仓老坑，同 `unrestricted_domains`）。"""
        store = get_data_source_store()
        ds = _new_ds()
        assert ds["auto_attachment"] is False           # 存量/新建一律关
        assert store.update(STORE, ds["id"], {"auto_attachment": True})["auto_attachment"] is True
        assert store.update(STORE, ds["id"], {"auto_attachment": "false"})["auto_attachment"] is False
        assert store.update(STORE, ds["id"], {"auto_attachment": "是"})["auto_attachment"] is True

    def test_update_url_out_of_scope_ok_when_unrestricted(self):
        """站点开「不限制域名」→ 越域改写放行（关掉再拦，证明是开关在起作用）。

        这条判据的唯一前提是「改后会被运行时域名闸拦掉」；站点不限制时闸门不再拦，
        继续拒绝反而是错的。
        """
        store = get_data_source_store()
        ds = _new_ds(unrestricted_domains=True)
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/items"})
        src = _link_source(ds["id"], seeds=["https://example.com/items"])
        _, cascaded = store.update_url(STORE, ds["id"], u["id"], {"url": "https://elsewhere.com/items"})
        assert cascaded == [src["name"]]
        assert get_crawl_source_store().get(STORE, src["id"])["seeds"] == ["https://elsewhere.com/items"]
        # 关掉开关 → 同一改写恢复拒绝
        store.update(STORE, ds["id"], {"unrestricted_domains": False})
        with pytest.raises(ValueError):
            store.update_url(STORE, ds["id"], u["id"], {"url": "https://third.example.org/x"})

    def test_update_url_unreferenced_leaves_sources_alone(self):
        """无人引用的入口链接改 URL → 源列表完全不动（回归：级联只在有人引用时发生）。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/loose"})
        src = _link_source(ds["id"], seeds=["https://example.com/items"])
        before = get_crawl_source_store().get(STORE, src["id"])["updated_at"]
        _, cascaded = store.update_url(STORE, ds["id"], u["id"], {"url": "https://example.com/loose2"})
        assert cascaded == []
        after = get_crawl_source_store().get(STORE, src["id"])
        assert after["seeds"] == ["https://example.com/items"] and after["updated_at"] == before

    def test_update_url_duplicate_rejected(self):
        store = get_data_source_store()
        ds = _new_ds()
        store.add_url(STORE, ds["id"], {"url": "https://example.com/a"})
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/b"})
        with pytest.raises(ValueError):
            store.update_url(STORE, ds["id"], u["id"], {"url": "https://example.com/a"})

    def test_update_url_missing_returns_none(self):
        store = get_data_source_store()
        ds = _new_ds()
        assert store.update_url(STORE, ds["id"], "su_nope", {"url_desc": "x"}) is None

    def test_remove_url_ok(self):
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/home"})
        assert store.remove_url(STORE, ds["id"], u["id"]) == (True, [])
        assert store.list_urls(STORE, ds["id"]) == []

    def test_remove_url_cascades_removal(self):
        """被引用入口链接删除 → **从引用源的 seeds 中摘除**（不再是「拒绝」）。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/items"})
        src = _link_source(ds["id"], seeds=["https://example.com/keep", "https://example.com/items"])
        ok, cascaded = store.remove_url(STORE, ds["id"], u["id"])
        assert ok is True and cascaded == ["关联源"]
        assert get_crawl_source_store().get(STORE, src["id"])["seeds"] == ["https://example.com/keep"]

    def test_remove_url_multi_index_removal_order_safe(self):
        """同源多条种子都命中 → 按下标降序删除，不因前序出列而串位。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/items"})
        # 三个下标位置都放该 URL，两侧留不同的哨兵，串位会立刻暴露
        src = _link_source(ds["id"], seeds=["https://example.com/items", "https://example.com/mid",
                                            "https://example.com/items", "https://example.com/tail"])
        store.remove_url(STORE, ds["id"], u["id"])
        assert get_crawl_source_store().get(STORE, src["id"])["seeds"] == \
            ["https://example.com/mid", "https://example.com/tail"]

    def test_remove_url_would_empty_source_rejected(self):
        """删除会让某源变成零种子 → 拒绝并点名该源（`_validate_source` 硬要求 ≥1）。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/only"})
        _link_source(ds["id"], name="独苗源", seeds=["https://example.com/only"])
        with pytest.raises(ValueError) as e:
            store.remove_url(STORE, ds["id"], u["id"])
        assert "独苗源" in str(e.value) and "没有任何种子" in str(e.value)
        # 拒绝是原子的：链接与种子都还在
        assert len(store.list_urls(STORE, ds["id"])) == 1
        assert get_crawl_source_store().list(STORE)[0]["seeds"] == ["https://example.com/only"]

    def test_remove_url_unreferenced_leaves_sources_alone(self):
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/loose"})
        _link_source(ds["id"], seeds=["https://example.com/items"])
        ok, cascaded = store.remove_url(STORE, ds["id"], u["id"])
        assert ok is True and cascaded == []
        assert get_crawl_source_store().list(STORE)[0]["seeds"] == ["https://example.com/items"]

    def test_remove_url_missing_returns_false(self):
        store = get_data_source_store()
        ds = _new_ds()
        assert store.remove_url(STORE, ds["id"], "su_nope") == (False, [])

    def test_linked_sources(self):
        store = get_data_source_store()
        ds = _new_ds()
        assert store.linked_sources(STORE, ds["id"]) == []
        _link_source(ds["id"])
        linked = store.linked_sources(STORE, ds["id"])
        assert len(linked) == 1
        assert linked[0]["name"] == "关联源"

    def test_linked_sources_missing_returns_none(self):
        assert get_data_source_store().linked_sources(STORE, "sds_nope") is None


# ───────────────────────── 路由层 ─────────────────────────

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-admin-tests"


@pytest.fixture
def _users(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("ds_admin", "DsAdmin@12345", "default", role="admin")
    UserStore().create("ds_viewer", "DsViewer@12345", "default", role="viewer")


_ROLE_OF_USER = {"ds_admin": "admin", "ds_viewer": "viewer"}


def _tok(user: str):
    from octoever.auth.jwt_handler import create_token
    return create_token(user, "default", _ROLE_OF_USER[user])


def _client(user: str):
    return TestClient(app, headers={"Authorization": f"Bearer {_tok(user)}"})


def _ds_payload(**over):
    item = {"name": "示例站点", "domain": "example.com", "category": "科技"}
    item.update(over)
    return item


def _mk_zip(files: dict) -> bytes:
    """手搓一个归档包（{成员名: bytes|str}）—— 用来造「导出侧目前造不出来的形状」。"""
    import io as _io
    import zipfile as _zip
    buf = _io.BytesIO()
    with _zip.ZipFile(buf, "w", _zip.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data.encode("utf-8-sig") if isinstance(data, str) else data)
    return buf.getvalue()


class TestDataSourceRoutes:
    def test_list_requires_viewer(self, _users):
        assert _client("ds_admin").get(URLS).status_code == 200
        # 未带 token → 401
        assert TestClient(app).get(URLS).status_code == 401

    def test_create_as_admin(self, _users):
        c = _client("ds_admin")
        r = c.post(URLS, json=_ds_payload())
        assert r.status_code == 200
        body = r.json()
        assert body["id"].startswith("sds_")
        assert body["category"] == "科技"

    def test_create_as_viewer_forbidden(self, _users):
        r = _client("ds_viewer").post(URLS, json=_ds_payload())
        assert r.status_code == 403

    def test_create_internal_domain_400(self, _users):
        r = _client("ds_admin").post(URLS, json=_ds_payload(domain="127.0.0.1"))
        assert r.status_code == 400
        assert "SSRF" in r.json()["detail"] or "内网" in r.json()["detail"]

    def test_create_blacklisted_domain_400(self, _users, monkeypatch):
        monkeypatch.setattr("octoever.config.settings.crawl_domain_blacklist", "evil.com")
        r = _client("ds_admin").post(URLS, json=_ds_payload(domain="evil.com"))
        assert r.status_code == 400
        assert "黑名单" in r.json()["detail"]

    def test_create_custom_category_ok(self, _users):
        """v0.62 一级名放开为自由文本（12 项枚举降为前端建议值，卡面色相按名字派生）。
        这条曾经断言 400 —— 枚举校验已删，别把它加回来。"""
        r = _client("ds_admin").post(URLS, json=_ds_payload(category="科幻"))
        assert r.status_code == 200
        assert r.json()["category"] == "科幻"

    def test_create_layered_category_ok(self, _users):
        """v0.62 分层分类（文件夹视图按它分组）：一级自由文本、二级自由文本。"""
        c = _client("ds_admin")
        r = c.post(URLS, json=_ds_payload(domain="layer1.example.com", category="政务-政务公开"))
        assert r.status_code == 200
        assert r.json()["category"] == "政务-政务公开"
        # `/` 归一成 `-`：否则「政务/公开」会在建议词里另占一条、文件夹里又合成一个
        r = c.post(URLS, json=_ds_payload(domain="layer2.example.com", category="政务/政务公开"))
        assert r.json()["category"] == "政务-政务公开"
        # 自定义一级 + 二级同口径
        r = c.post(URLS, json=_ds_payload(domain="layer3.example.com", category="科幻-外星"))
        assert r.json()["category"] == "科幻-外星"

    def test_create_layered_category_bad_400(self, _users):
        c = _client("ds_admin")
        # 二级空（尾分隔符）
        assert c.post(URLS, json=_ds_payload(domain="bl2.example.com",
                                             category="政务-")).status_code == 400
        # 二级超长
        assert c.post(URLS, json=_ds_payload(domain="bl3.example.com",
                                             category="政务-" + "公" * 21)).status_code == 400
        # 一级超长（无分隔符整串口径）
        assert c.post(URLS, json=_ds_payload(domain="bl4.example.com",
                                             category="科" * 21)).status_code == 400
        # 换行会把导出的 CSV 行撑破 → 一律拒绝
        assert c.post(URLS, json=_ds_payload(domain="bl5.example.com",
                                             category="科技\n政务")).status_code == 400

    def test_batch_import(self, _users):
        r = _client("ds_admin").post(f"{URLS}/batch-import", json={
            "text": "公司A, company-a.com, 科技\n# 注释行\n公司B, 10.0.0.5, 经济",
        })
        assert r.status_code == 200
        body = r.json()
        assert body["added"] == 1
        assert body["skipped"] == 1
        assert len(body["errors"]) == 1  # 内网域名那行
        assert "10.0.0.5" in body["errors"][0]["reason"] or "SSRF" in body["errors"][0]["reason"]

    def test_batch_import_ds_export_csv_restore(self, _users):
        """导出的全字段 CSV（DS_EXPORT_COLS 表头 + 引号内嵌逗号 + 是/否）→ 站点导入全字段还原：
        分类/附加域/标签/启停/access 传输键；记账列（created_at/url_count/linked_source_count）不还原。
        与 GET /data-sources/export 互为文件对。"""
        csv_text = (
            'name,domain,extra_domains,category,tags,description,site_remark,enabled,'
            'rate_per_min,timeout,retry,render,user_agent,created_by,created_at,updated_at,'
            'url_count,linked_source_count\n'
            '"回导站","back.example.com","ext1.example.com;ext2.example.com",科技,"标签甲; 标签乙",'
            '"简介含,逗号","站内备注,也含逗号",否,12,30,3,,"BotA/1.0",a@x,'
            '2026-09-01T00:00:00,2026-09-01T00:00:00,2,1\n'
            '"另一站","other2.example.com",,媒体,,,备注乙,是,30,15,2,,,,\n'
        )
        r = _client("ds_admin").post(f"{URLS}/batch-import",
                                     json={"text": "\ufeff" + csv_text})  # BOM 表头（真实文件字节流形态）
        assert r.status_code == 200
        body = r.json()
        assert body["added"] == 2
        assert body["skipped"] == 1  # 表头行本身
        assert body["errors"] == []
        m = {x["domain"]: x for x in _client("ds_admin").get(URLS).json()}
        ds = m["back.example.com"]
        assert ds["name"] == "回导站"
        assert ds["category"] == "科技"
        assert ds["enabled"] is False                      # 否 → 停用
        assert ds["extra_domains"] == ["ext1.example.com", "ext2.example.com"]
        assert ds["tags"] == ["标签甲", "标签乙"]
        assert ds["description"] == "简介含,逗号"            # 引号内嵌逗号不拆列
        assert ds["site_remark"] == "站内备注,也含逗号"
        assert ds["url_count"] == 0                        # 记账列不还原（入口链接空）
        assert ds["linked_source_count"] == 0
        ac = ds["access"]
        assert ac["rate_per_min"] == 12 and ac["timeout"] == 30 and ac["retry"] == 3
        assert ac["user_agent"] == "BotA/1.0"
        ds2 = m["other2.example.com"]
        assert ds2["category"] == "媒体"
        assert ds2["enabled"] is True
        assert ds2["extra_domains"] == [] and ds2["tags"] == []   # 空单元格 → 空列表
        assert ds2["access"]["rate_per_min"] == 30               # 显式 30 原样往返（非默认档，勿改 120）

    def test_unrestricted_domains_csv_roundtrip(self, _users):
        """「不限制域名」随 CSV 往返：导出为是/否，导入还原；旧 CSV（无此列）→ 默认关。

        不做往返 = 备份再导入会把开关悄悄收回，归属源集体失效（收紧方向，不报错）。
        """
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(name="不限制站", domain="open.example.com",
                                      unrestricted_domains=True))
        c.post(URLS, json=_ds_payload(name="限制站", domain="tight.example.com"))

        # with_urls=0：2026-10-08 起 /export 默认出归档 zip，这里要的是那份**纯站点表**
        r = c.get(f"{URLS}/export?with_urls=0")
        text = r.content.decode("utf-8-sig")
        head = [x.strip('"') for x in text.split("\n")[0].split(",")]
        assert "unrestricted_domains" in head
        rows = text.rstrip("\n").split("\n")[1:]
        # 按域名取行：「不限制站」是「限制站」的超串，按名字取会抓错行
        open_row = next(x for x in rows if "open.example.com" in x)
        tight_row = next(x for x in rows if "tight.example.com" in x)
        assert '"是"' in open_row and '"否"' in tight_row

        # 换个库导入（先删光）→ 开关还原
        for d in c.get(URLS).json():
            c.delete(f"{URLS}/{d['id']}")
        r2 = c.post(f"{URLS}/batch-import", json={"text": "﻿" + text})
        assert r2.status_code == 200, r2.text
        assert r2.json()["added"] == 2
        m = {x["domain"]: x for x in c.get(URLS).json()}
        assert m["open.example.com"]["unrestricted_domains"] is True
        assert m["tight.example.com"]["unrestricted_domains"] is False

    def test_batch_import_legacy_csv_without_column_defaults_off(self, _users):
        """旧版 CSV（表头没有 unrestricted_domains 列）→ 导入为关（向后兼容，不炸也不误开）。"""
        csv_text = ('name,domain,extra_domains,category,enabled\n'
                    '"旧站","legacy.example.com",api.legacy.example.com,科技,是\n')
        r = _client("ds_admin").post(f"{URLS}/batch-import", json={"text": "﻿" + csv_text})
        assert r.status_code == 200, r.text
        assert r.json()["added"] == 1
        ds = next(x for x in _client("ds_admin").get(URLS).json()
                  if x["domain"] == "legacy.example.com")
        assert ds["unrestricted_domains"] is False
        assert ds["extra_domains"] == ["api.legacy.example.com"]

    def test_auto_attachment_csv_roundtrip(self, _users):
        """「自动识别附件」随 CSV 往返：导出为是/否，导入还原；旧 CSV（无此列）→ 默认关。

        与 `unrestricted_domains` 同纪律 —— 开关必须自己一趟 CSV，否则备份再导入会把它悄悄关掉
        （收紧方向，不报错，用户只会觉得「自动识别附件怎么又不好使了」）。
        """
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(name="自动站", domain="auto.example.com",
                                      auto_attachment=True))
        c.post(URLS, json=_ds_payload(name="手工站", domain="manual.example.com"))

        text = c.get(f"{URLS}/export?with_urls=0").content.decode("utf-8-sig")
        head = [x.strip('"') for x in text.split("\n")[0].split(",")]
        assert "auto_attachment" in head
        rows = text.rstrip("\n").split("\n")[1:]
        auto_row = next(x for x in rows if "auto.example.com" in x)
        manual_row = next(x for x in rows if "manual.example.com" in x)
        assert '"是"' in auto_row and '"否"' in manual_row

        for d in c.get(URLS).json():
            c.delete(f"{URLS}/{d['id']}")
        r2 = c.post(f"{URLS}/batch-import", json={"text": "﻿" + text})
        assert r2.status_code == 200, r2.text
        assert r2.json()["added"] == 2
        m = {x["domain"]: x for x in c.get(URLS).json()}
        assert m["auto.example.com"]["auto_attachment"] is True
        assert m["manual.example.com"]["auto_attachment"] is False

    def test_batch_import_legacy_csv_without_auto_attachment_column(self, _users):
        """旧版 CSV（表头没有该列）→ 导入为关：不炸，也**不误开**（误开等于替用户下载附件）。"""
        csv_text = ('name,domain,extra_domains,category,enabled\n'
                    '"旧站","legacy2.example.com",,科技,是\n')
        r = _client("ds_admin").post(f"{URLS}/batch-import", json={"text": "﻿" + csv_text})
        assert r.status_code == 200, r.text
        ds = next(x for x in _client("ds_admin").get(URLS).json()
                  if x["domain"] == "legacy2.example.com")
        assert ds["auto_attachment"] is False

    def test_batch_import_ds_export_csv_dup_domain(self, _users):
        """CSV 表头模式：主域名已存在 → 该行报错不落库（导入按主域名去重）；纯文本旧式不受影响。"""
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(domain="dup.example.com"))
        csv_text = (
            'name,domain,category,tags,enabled\n'
            '"重复站","dup.example.com",科技,,是\n'
            '"新站","fresh.example.com",农业,,是\n'
        )
        r = c.post(f"{URLS}/batch-import", json={"text": csv_text})
        assert r.status_code == 200
        body = r.json()
        assert body["added"] == 1
        assert len(body["errors"]) == 1
        assert body["errors"][0]["line"] == 2
        assert "已存在" in body["errors"][0]["reason"]
        # 纯文本旧式仍按原语义工作
        r2 = c.post(f"{URLS}/batch-import", json={"text": "旧式站, legacy.example.com, 政务"})
        assert r2.json()["added"] == 1

    def test_batch_import_custom_category_roundtrip(self, _users):
        """自定义一级名（v0.62 放开枚举后）导出 CSV 再导入必须不报错 ——
        校验是「改名」与「导入」共用的同一个闸门，放开只改一处就会把备份搞坏。"""
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(domain="rt1.example.com", category="科幻-外星"))
        c.post(URLS, json=_ds_payload(domain="rt2.example.com", category="公安"))
        csv_text = c.get(f"{URLS}/export?format=csv&with_urls=0").text  # 纯站点表（默认出 zip）
        assert "科幻-外星" in csv_text
        # 换个租户口径不成立，直接清库不现实 —— 用新的域名证明「同一份文件能再吃一遍」
        csv_text = csv_text.replace("rt1.example.com", "rt1b.example.com") \
                           .replace("rt2.example.com", "rt2b.example.com")
        r = c.post(f"{URLS}/batch-import", json={"text": csv_text})
        assert r.status_code == 200
        assert r.json()["errors"] == []
        m = {x["domain"]: x for x in c.get(URLS).json()}
        assert m["rt1b.example.com"]["category"] == "科幻-外星"
        assert m["rt2b.example.com"]["category"] == "公安"

    def test_rename_category_top_keeps_each_sub(self, _users):
        """改一级名：各站保留自己的二级段（不是把二级拍平）。"""
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(domain="rn1.example.com", category="政务-政务公开"))
        c.post(URLS, json=_ds_payload(domain="rn2.example.com", category="政务-政策文件"))
        c.post(URLS, json=_ds_payload(domain="rn3.example.com", category="政务"))  # 无二级
        c.post(URLS, json=_ds_payload(domain="rn4.example.com", category="科技"))  # 不该被碰
        r = c.post(f"{URLS}/rename-category", json={"old": "政务", "new": "公安"})
        assert r.status_code == 200
        assert r.json()["renamed"] == 3
        m = {x["domain"]: x["category"] for x in c.get(URLS).json()}
        assert m["rn1.example.com"] == "公安-政务公开"
        assert m["rn2.example.com"] == "公安-政策文件"
        assert m["rn3.example.com"] == "公安"
        assert m["rn4.example.com"] == "科技"

    def test_rename_category_sub_replaces_exactly(self, _users):
        """改二级名：只有「一级-二级」精确相等的站被整体改写成新串，一级同名的兄弟分组不动。"""
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(domain="rs1.example.com", category="政务-政务公开"))
        c.post(URLS, json=_ds_payload(domain="rs2.example.com", category="政务-政策文件"))
        r = c.post(f"{URLS}/rename-category", json={"old": "政务-政务公开", "new": "政务-信息公开"})
        assert r.status_code == 200
        assert r.json()["renamed"] == 1
        m = {x["domain"]: x["category"] for x in c.get(URLS).json()}
        assert m["rs1.example.com"] == "政务-信息公开"
        assert m["rs2.example.com"] == "政务-政策文件"

    def test_rename_category_merge_counts_both(self, _users):
        """改成已存在的名字 = 两个文件夹合并，返回的是**合计**改写条数。"""
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(domain="mg1.example.com", category="政务-甲"))
        c.post(URLS, json=_ds_payload(domain="mg2.example.com", category="政务-乙"))
        c.post(URLS, json=_ds_payload(domain="mg3.example.com", category="政务-乙"))
        r = c.post(f"{URLS}/rename-category", json={"old": "政务-甲", "new": "政务-乙"})
        assert r.json()["renamed"] == 1                       # 被改写的是「甲」那 1 个
        cats = [x["category"] for x in c.get(URLS).json() if x["domain"].startswith("mg")]
        assert cats == ["政务-乙", "政务-乙", "政务-乙"]        # 3 个站点同处一个分组

    def test_rename_category_no_match_returns_zero(self, _users):
        c = _client("ds_admin")
        r = c.post(f"{URLS}/rename-category", json={"old": "根本没有这个文件夹", "new": "随便"})
        assert r.status_code == 200
        assert r.json()["renamed"] == 0

    def test_rename_category_guards_400(self, _users):
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(domain="rg1.example.com", category="政务"))
        # old 空
        assert c.post(f"{URLS}/rename-category", json={"old": "", "new": "公安"}).status_code == 400
        # new 非法（超长）
        assert c.post(f"{URLS}/rename-category",
                      json={"old": "政务", "new": "公" * 21}).status_code == 400
        # 改一级时 new 带分隔符（一级不能改成一个二级名）
        r = c.post(f"{URLS}/rename-category", json={"old": "政务", "new": "公安-刑侦"})
        assert r.status_code == 400
        assert "一级" in r.json()["detail"]
        # 一个都没改成
        m = {x["domain"]: x["category"] for x in c.get(URLS).json()}
        assert m["rg1.example.com"] == "政务"

    def test_rename_category_viewer_forbidden(self, _users):
        r = _client("ds_viewer").post(f"{URLS}/rename-category",
                                      json={"old": "政务", "new": "公安"})
        assert r.status_code == 403

    def test_get_put_delete(self, _users):
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        # get
        got = c.get(f"{URLS}/{ds['id']}")
        assert got.status_code == 200
        assert got.json()["name"] == "示例站点"
        # put
        upd = c.put(f"{URLS}/{ds['id']}", json={"name": "改名"})
        assert upd.status_code == 200
        assert upd.json()["name"] == "改名"
        # delete
        assert c.delete(f"{URLS}/{ds['id']}").status_code == 200
        assert c.get(f"{URLS}/{ds['id']}").status_code == 404

    def test_delete_linked_source_400(self, _users):
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        _link_source(ds["id"])
        r = c.delete(f"{URLS}/{ds['id']}")
        assert r.status_code == 400
        assert "关联采集源" in r.json()["detail"]

    def test_urls_crud_and_batch(self, _users):
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        # add
        u = c.post(f"{URLS}/{ds['id']}/urls",
                   json={"url": "https://example.com/home", "url_type": "home"})
        assert u.status_code == 200
        url_id = u.json()["id"]
        # list
        lst = c.get(f"{URLS}/{ds['id']}/urls")
        assert lst.status_code == 200
        assert len(lst.json()) == 1
        # update
        upd = c.put(f"{URLS}/{ds['id']}/urls/{url_id}", json={"url_desc": "首页"})
        assert upd.status_code == 200
        assert upd.json()["url_desc"] == "首页"
        # batch add 第二个
        batch = c.post(f"{URLS}/{ds['id']}/urls/batch", json={
            "text": "https://example.com/list, 列表\nhttps://10.0.0.9/x",
        })
        assert batch.status_code == 200
        assert batch.json()["added"] == 1
        assert len(batch.json()["errors"]) == 1
        # remove
        assert c.delete(f"{URLS}/{ds['id']}/urls/{url_id}").status_code == 200
        assert c.get(f"{URLS}/{ds['id']}/urls").status_code == 200

    def test_url_cascade_reported_in_response(self, _users):
        """前端契约：改/删被引用的入口链接不再 400，响应体带 `cascaded_sources` 供行内说明。"""
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        u = c.post(f"{URLS}/{ds['id']}/urls", json={"url": "https://example.com/items"}).json()
        src = _link_source(ds["id"], seeds=["https://example.com/items", "https://example.com/keep"])

        r = c.put(f"{URLS}/{ds['id']}/urls/{u['id']}", json={"url": "https://example.com/items2"})
        assert r.status_code == 200
        assert r.json()["url"] == "https://example.com/items2"      # url item 字段原样保留（向后兼容）
        assert r.json()["cascaded_sources"] == ["关联源"]
        assert get_crawl_source_store().get(STORE, src["id"])["seeds"] == \
            ["https://example.com/items2", "https://example.com/keep"]

        d = c.delete(f"{URLS}/{ds['id']}/urls/{u['id']}")
        assert d.status_code == 200
        assert d.json()["status"] == "deleted" and d.json()["cascaded_sources"] == ["关联源"]
        assert get_crawl_source_store().get(STORE, src["id"])["seeds"] == ["https://example.com/keep"]

    def test_url_cascade_guards_400(self, _users):
        """级联新增的两条守卫经路由仍走 400（越域改写 / 会摘空源），且文案点名。"""
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        u = c.post(f"{URLS}/{ds['id']}/urls", json={"url": "https://example.com/only"}).json()
        _link_source(ds["id"], name="独苗源", seeds=["https://example.com/only"])

        r = c.put(f"{URLS}/{ds['id']}/urls/{u['id']}", json={"url": "https://elsewhere.com/x"})
        assert r.status_code == 400 and "不在站点授权域名内" in r.json()["detail"]

        r = c.delete(f"{URLS}/{ds['id']}/urls/{u['id']}")
        assert r.status_code == 400 and "独苗源" in r.json()["detail"]

    def test_url_internal_400(self, _users):
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        r = c.post(f"{URLS}/{ds['id']}/urls", json={"url": "http://192.168.1.1/admin"})
        assert r.status_code == 400

    def test_linked_sources_route(self, _users):
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        _link_source(ds["id"])
        r = c.get(f"{URLS}/{ds['id']}/sources")
        assert r.status_code == 200
        assert [s["name"] for s in r.json()] == ["关联源"]
        # 不存在 → 404
        assert c.get(f"{URLS}/sds_nope/sources").status_code == 404

    def test_missing_ds_404(self, _users):
        c = _client("ds_admin")
        assert c.put(f"{URLS}/sds_nope", json={"name": "x"}).status_code == 404
        assert c.get(f"{URLS}/sds_nope/urls").status_code == 404
        assert c.post(f"{URLS}/sds_nope/urls", json={"url": "https://x.com"}).status_code == 404

    def test_export_urls_csv(self, _users):
        """入口链接导出：全列表头 + UTF-8 BOM + Excel 公式注入防护 + enabled 是/否。"""
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        ds_id = ds["id"]
        c.post(f"{URLS}/{ds_id}/urls", json={"url": "https://example.com/home", "url_desc": "首页", "url_type": "home"})
        # 公式注入描述（= 开头）+ 含逗号 + 停用：验证引号包裹 / 防护前缀 / enabled 否
        c.post(f"{URLS}/{ds_id}/urls", json={"url": "https://example.com/api", "url_desc": "=SUM(A1), 危险", "enabled": False})
        r = c.get(f"{URLS}/{ds_id}/urls/export")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert r.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
        text = r.content.decode("utf-8-sig")
        lines = text.rstrip("\n").split("\n")
        head = lines[0]
        head_cells = [x.strip('"') for x in head.split(",")]
        assert head_cells == ["url", "url_desc", "url_type", "col_type", "enabled", "remark", "template_id",
                              "parse_override", "created_at"]  # 固定列序（parse_override 于 v0.173 补入）
        body = "\n".join(lines[1:])
        assert '"https://example.com/home"' in body
        assert "首页" in body
        assert "'=SUM(A1)" in body          # 公式注入：= 前缀加单引号
        assert '"\'=SUM(A1), 危险"' in body  # 含逗号描述被整体引号包裹（防拆列）
        assert ",\"是\"," in body            # 启用 → 是
        assert ",\"否\"," in body            # 停用 → 否

    def test_export_urls_viewer_and_404(self, _users):
        """导出只读 viewer 即可（与 list_urls 同权限面）；未带 token 401；不存在 404。"""
        admin = _client("ds_admin")
        viewer = _client("ds_viewer")
        ds = admin.post(URLS, json=_ds_payload()).json()
        r = viewer.get(f"{URLS}/{ds['id']}/urls/export")
        assert r.status_code == 200
        assert TestClient(app).get(f"{URLS}/{ds['id']}/urls/export").status_code == 401
        assert admin.get(f"{URLS}/sds_nope/urls/export").status_code == 404

    def test_export_sites_csv(self, _users):
        """站点台账批量导出：固定列序全字段 + BOM + enabled 是/否 + 列表分号连接 +
        access 传输键拉平 + 凭据键 proxy 永不导（脱敏）+ Excel 公式注入防护。
        admin 可导；viewer 403（与批量导入同面）。"""
        from octoever.crawl.export import DS_EXPORT_COLS
        c = _client("ds_admin")
        # 两站：一站带 tags/extra_domains/描述（= 开头触发公式注入防护）；另一站停用 + 配代理
        a = c.post(URLS, json=_ds_payload(
            name="带标签站", category="科技",
            tags=["官网", "要闻"], extra_domains=["cdn.example.com"],
            description="=SUM(A1), 报表")).json()
        b = c.post(URLS, json=_ds_payload(name="停用站", domain="off.example.com", enabled=False)).json()
        c.put(f"{URLS}/{b['id']}/access", json={"proxy": "http://proxy.example.com:8080"})

        r = c.get(f"{URLS}/export?with_urls=0")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers["content-disposition"]
        assert r.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
        text = r.content.decode("utf-8-sig")
        lines = text.rstrip("\n").split("\n")
        head_cells = [x.strip('"') for x in lines[0].split(",")]
        assert head_cells == list(DS_EXPORT_COLS)  # 固定列序全字段
        assert "proxy" not in head_cells            # 凭据键不导出
        body = "\n".join(lines[1:])
        assert "带标签站" in body
        assert '"官网;要闻"' in body                 # tags 分号连接
        assert '"cdn.example.com"' in body           # extra_domains 分号连接
        assert "'=SUM(A1), 报表" in body             # = 开头加单引号 + 逗号引号包裹
        assert "停用站" in body
        assert ",\"是\"," in body
        assert ",\"否\"," in body
        assert "proxy.example.com" not in body       # 已配代理也绝不回显（_redact_ds_for_api 置空）
        # 整表导出（未带 {ds_id}）不应被 {ds_id} 路由遮蔽吃掉
        assert c.get(f"{URLS}/export").status_code == 200

    def test_export_sites_permission_and_xlsx(self, _users):
        """导出权限：未带 token 401、viewer 403；format=xlsx（openpyxl 在则验 PK 头）。"""
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload())
        assert TestClient(app).get(f"{URLS}/export").status_code == 401
        assert _client("ds_viewer").get(f"{URLS}/export").status_code == 403
        pytest.importorskip("openpyxl")
        x = c.get(f"{URLS}/export?format=xlsx&with_urls=0")  # 纯站点表（默认出 zip）
        assert x.status_code == 200
        assert "spreadsheetml" in x.headers["content-type"]
        assert x.content.startswith(b"PK")  # xlsx = zip 容器

    def test_batch_import_full_csv_restore(self, _users):
        """导出的全字段 CSV（表头 + 引号内嵌逗号 + 是/否）→ 导入全字段还原；
        created_at 不还原；坏行（类型非法/模板不存在）按行报错。"""
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        ds_id = ds["id"]
        csv_text = (
            "url,url_desc,url_type,col_type,enabled,remark,template_id,created_at\n"
            '"https://example.com/news","新闻,动态",list,经济,是,每周更新,,2026-09-04T10:00:00\n'
            '"https://example.com/svc/api",接口地址,api,,否,"含,逗号备注",,\n'
            "https://example.com/bad-type,错误类型,unknown,,是,,,\n"   # url_type 非法 → 坏行
        )
        r = c.post(f"{URLS}/{ds_id}/urls/batch", json={"text": csv_text})
        assert r.status_code == 200
        body = r.json()
        assert body["added"] == 2
        assert body["skipped"] == 1  # 表头行
        assert len(body["errors"]) == 1
        assert body["errors"][0]["line"] == 4
        assert "不支持的链接类型" in body["errors"][0]["reason"]
        rows = c.get(f"{URLS}/{ds_id}/urls").json()
        assert len(rows) == 2
        m = {x["url"]: x for x in rows}
        assert m["https://example.com/news"]["url_desc"] == "新闻,动态"      # 引号内嵌逗号不拆列
        assert m["https://example.com/news"]["url_type"] == "list"
        assert m["https://example.com/news"]["enabled"] is True
        assert m["https://example.com/news"]["remark"] == "每周更新"
        assert m["https://example.com/news"]["col_type"] == "经济"   # 栏目类型原样还原
        assert m["https://example.com/news"]["created_at"] != "2026-09-04T10:00:00"  # created_at 不还原
        assert m["https://example.com/svc/api"]["url_type"] == "api"
        assert m["https://example.com/svc/api"]["enabled"] is False
        assert m["https://example.com/svc/api"]["remark"] == "含,逗号备注"
        assert m["https://example.com/svc/api"]["col_type"] == ""      # 空栏目类型照常

    def test_batch_import_csv_template_row_error(self, _users):
        """CSV 表头模式：template_id 非空且不存在 → 该行报错，不落库。"""
        c = _client("ds_admin")
        ds = c.post(URLS, json=_ds_payload()).json()
        ds_id = ds["id"]
        csv_text = (
            "url,url_desc,url_type,enabled,remark,template_id\n"
            '"https://example.com/x",X页,list,是,,tpl_nope\n'
            '"https://example.com/y",Y页,list,是,,\n'
        )
        r = c.post(f"{URLS}/{ds_id}/urls/batch", json={"text": csv_text})
        assert r.status_code == 200
        body = r.json()
        assert body["added"] == 1
        assert len(body["errors"]) == 1
        assert "模板不存在" in body["errors"][0]["reason"]
        rows = c.get(f"{URLS}/{ds_id}/urls").json()
        assert [x["url"] for x in rows] == ["https://example.com/y"]

    def test_export_import_roundtrip(self, _users):
        """导出 CSV（含 BOM 表头）→ 直接导入另一个站：url/url_desc/url_type/col_type/enabled/remark/template_id
        全字段互通（文件对闭环）；仅 created_at 不还原。"""
        c = _client("ds_admin")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        b = c.post(URLS, json=_ds_payload(name="站B", domain="b.example.com")).json()["id"]
        for u in (
            {"url": "https://example.com/news", "url_desc": "新闻动态", "url_type": "list", "remark": "每日", "col_type": "经济"},
            {"url": "https://example.com/api", "url_desc": "接口", "url_type": "api", "enabled": False, "remark": "含,逗号备注"},
        ):
            assert c.post(f"{URLS}/{a}/urls", json=u).status_code == 200
        # 导出（保留 BOM 头模拟真实文件字节流）
        exported = c.get(f"{URLS}/{a}/urls/export")
        text = exported.content.decode("utf-8")   # 不剥 BOM，验证导入端 lstrip 处理
        assert text.startswith("\ufeff")
        # 原样导入站B
        r = c.post(f"{URLS}/{b}/urls/batch", json={"text": text})
        assert r.status_code == 200
        assert r.json()["added"] == 2
        got = {x["url"]: x for x in c.get(f"{URLS}/{b}/urls").json()}
        assert set(got) == {"https://example.com/news", "https://example.com/api"}
        assert got["https://example.com/news"]["url_desc"] == "新闻动态"
        assert got["https://example.com/news"]["url_type"] == "list"
        assert got["https://example.com/news"]["remark"] == "每日"
        assert got["https://example.com/news"]["col_type"] == "经济"   # col_type 随文件往返
        assert got["https://example.com/api"]["url_type"] == "api"
        assert got["https://example.com/api"]["enabled"] is False
        assert got["https://example.com/api"]["remark"] == "含,逗号备注"
        assert got["https://example.com/api"]["col_type"] == ""

    # ── parse_override 往返（v0.173 修：此前导出不发列、导入不认列 ⇒ 静默丢） ──

    def test_export_urls_csv_carries_parse_override(self, _users):
        """🔴 `parse_override` 必须进导出，且是 **JSON 单元格**（⛔ 不是 Python repr）。

        病灶形状：`_cell_text` 走 `str(v)` 会吐 `{'content_selector': '…'}`（单引号、大写 True）
        ⇒ 导入侧 `json.loads` 解不开 ⇒ **静默丢这一列**。本用例把「能解回同样的 dict」钉死。
        顺带钉住 `dict` 不会被逗号拆列（真 CSV 解析后仍是完整一格）。
        """
        import csv as _csv
        import io as _io
        import json as _json
        c = _client("ds_admin")
        ds_id = c.post(URLS, json=_ds_payload()).json()["id"]
        c.post(f"{URLS}/{ds_id}/urls", json={"url": "https://example.com/news", "url_type": "list",
                                            "parse_override": {"content_selector": "div.article"}})
        text = c.get(f"{URLS}/{ds_id}/urls/export").content.decode("utf-8-sig")
        lines = text.rstrip("\n").split("\n")
        head = next(_csv.reader(_io.StringIO(lines[0])))
        row = next(_csv.reader(_io.StringIO(lines[1])))
        raw = row[head.index("parse_override")]
        assert raw.startswith("{"), f"应是 JSON 对象单元格，实得 {raw!r}（Python repr 就是那个病灶）"
        assert _json.loads(raw) == {"content_selector": "div.article"}

    def test_export_import_roundtrip_parse_override(self, _users):
        """🔴 导出 → 导入另一个站：`parse_override` 一并往返。

        没有这条时导入文档里那句「全字段还原」是**假的**：用户导出再导回，每条入口链接的
        单 URL 定制解析无声消失（本仓把「导出侧发了、导入侧不认」当 bug，不当"可选"）。
        没配过的链接照旧「不参与」（不凭空长出一个空 dict）。
        """
        c = _client("ds_admin")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        b = c.post(URLS, json=_ds_payload(name="站B", domain="b.example.com")).json()["id"]
        c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/news", "url_type": "list",
                                         "parse_override": {"content_selector": "div.article"}})
        c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/plain", "url_type": "list"})
        text = c.get(f"{URLS}/{a}/urls/export").content.decode("utf-8")  # 不剥 BOM，验导入端 lstrip
        assert c.post(f"{URLS}/{b}/urls/batch", json={"text": text}).json()["added"] == 2
        got = {x["url"]: x for x in c.get(f"{URLS}/{b}/urls").json()}
        assert got["https://example.com/news"]["parse_override"] == {"content_selector": "div.article"}
        assert not got["https://example.com/plain"].get("parse_override")

    def test_batch_import_parse_override_bad_cell_is_row_error(self, _users):
        """`parse_override` 单元格坏了 ⇒ **行级报错**（不整批 400，好行照落）。"""
        c = _client("ds_admin")
        ds_id = c.post(URLS, json=_ds_payload()).json()["id"]
        csv_text = (
            "url,url_type,parse_override\n"
            'https://example.com/a,list,"{不是 json"\n'                 # 非法 JSON
            'https://example.com/b,list,"[""x""]"\n'                    # JSON 但不是对象
            'https://example.com/c,list,"{""content_selector"": ""div.article""}"\n'  # 好行
        )
        body = c.post(f"{URLS}/{ds_id}/urls/batch", json={"text": csv_text}).json()
        assert body["added"] == 1
        assert [e["line"] for e in body["errors"]] == [2, 3]
        assert "不是合法 JSON" in body["errors"][0]["reason"]
        assert "必须是 JSON 对象" in body["errors"][1]["reason"]
        rows = c.get(f"{URLS}/{ds_id}/urls").json()
        assert [x["url"] for x in rows] == ["https://example.com/c"]
        assert rows[0]["parse_override"] == {"content_selector": "div.article"}

    def test_export_sites_with_urls_zip(self, _users):
        """**批量导出默认就出归档 zip**：sites.csv + entry_links.csv + README.txt。

        🔴 关键不变式：**sites.csv 与 `with_urls=0` 那份逐字节相同** ⇒ 与「批量导入」的
        文件对契约完全不受影响。入口链接表前置两列归属、无链接的站不产生行；表头以
        site_name 开头 ⇒ 结构上不可能被单站「入口链接」导入误吃。
        """
        import io as _io
        import zipfile as _zip
        c = _client("ds_admin")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        c.post(URLS, json=_ds_payload(name="站B", domain="b.example.com"))  # 站B 无入口链接
        c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/news", "url_type": "list", "col_type": "经济"})
        c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/api", "url_type": "api"})

        plain = c.get(f"{URLS}/export?with_urls=0")   # 留的口子：只要站点表（老调用方/看表格）
        z = c.get(f"{URLS}/export")                   # 🔴 默认 = 归档包
        assert z.status_code == 200
        assert "application/zip" in z.headers["content-type"]
        assert '.zip"' in z.headers["content-disposition"]
        zf = _zip.ZipFile(_io.BytesIO(z.content))
        assert zf.namelist() == ["sites.csv", "entry_links.csv", "README.txt"]
        assert zf.read("sites.csv") == plain.content        # 🔴 站点主体逐字节一致
        links = zf.read("entry_links.csv").decode("utf-8-sig")
        head, *rows = links.rstrip("\n").split("\n")
        assert head.startswith('"site_name","site_domain","url"')
        assert len(rows) == 2                               # 只有站A 的两条
        assert '"站A","example.com"' in rows[0]
        assert "站B" not in links                           # 无链接的站不产生行
        assert "入口链接" in zf.read("README.txt").decode("utf-8")
        # with_urls=0 那条路仍是纯 CSV，且不是 zip 容器
        assert plain.headers["content-type"].startswith("text/csv")
        assert not plain.content.startswith(b"PK")

    def test_export_sites_with_urls_subset_and_xlsx(self, _users):
        """`ids` 子集与 `format=xlsx` 与归档正交：zip 里站点主体就是 xlsx。"""
        import io as _io
        import zipfile as _zip
        pytest.importorskip("openpyxl")
        c = _client("ds_admin")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        c.post(URLS, json=_ds_payload(name="站B", domain="b.example.com"))
        c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/news", "url_type": "list"})
        z = c.get(f"{URLS}/export?format=xlsx&ids={a}")
        assert z.status_code == 200
        zf = _zip.ZipFile(_io.BytesIO(z.content))
        assert zf.namelist() == ["sites.xlsx", "entry_links.csv", "README.txt"]
        assert zf.read("sites.xlsx").startswith(b"PK")       # xlsx 本身也是 zip 容器
        # ids 子集：只有站A 的入口链接
        assert "站B" not in zf.read("entry_links.csv").decode("utf-8-sig")

    # ── 归档包（zip）回导：站点 + 入口链接一次导入 ──

    def _import_zip(self, c, data: bytes, name: str = "sites_2026-10-08.zip"):
        return c.post(f"{URLS}/import-archive", files={"file": (name, data, "application/zip")})

    def test_import_archive_adds_sites_and_entry_links(self, _users):
        """🔴 归档包一次导入：新站建出来、链接按 site_domain 归到各自站上，字段逐项还原。"""
        c = _client("ds_admin")
        r = self._import_zip(c, _mk_zip({
            "sites.csv": "name,domain,category\n站A,example.com,科技\n站B,b.example.com,科技\n",
            "entry_links.csv": ('"site_name","site_domain","url","url_type","enabled"\n'
                                '"站A","example.com","https://example.com/news","list","是"\n'
                                '"站B","b.example.com","https://b.example.com/api","api","否"\n'),
        }))
        assert r.status_code == 200, r.text
        body = r.json()
        # skipped=1 = **表头行本身**（与单站/批量导入同一口径，不在这里另立一套计数）
        assert body["added"] == 2 and body["skipped"] == 1 and body["errors"] == []
        assert body["urls_added"] == 2
        assert body["urls_skipped"] == 2    # 每站一组、每组那份小表各带一个表头行
        by_domain = {s["domain"]: s["id"] for s in c.get(URLS).json()}
        a_urls = c.get(f"{URLS}/{by_domain['example.com']}/urls").json()
        b_urls = c.get(f"{URLS}/{by_domain['b.example.com']}/urls").json()
        assert [(u["url"], u["url_type"]) for u in a_urls] == [("https://example.com/news", "list")]
        assert [(u["url"], u["url_type"], u["enabled"]) for u in b_urls] == \
            [("https://b.example.com/api", "api", False)]   # 「否」必须还原成 False

    def test_import_archive_merges_links_into_existing_site(self, _users):
        """🔴 站点已存在（同主域名）⇒ **站点行跳过、它的入口链接照常并入**。

        这是「把包导进去就完事」的核心语义：往已有台账上补链接。⛔ 若改成"整站跳过"，
        这个功能对已有站点就完全没用了（而备份/交接场景里站点多数是已存在的）。
        """
        c = _client("ds_admin")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        body = self._import_zip(c, _mk_zip({
            "sites.csv": "name,domain,category\n站A（改过名）,example.com,科技\n",
            "entry_links.csv": ('"site_name","site_domain","url","url_type"\n'
                                '"站A","example.com","https://example.com/news","list"\n'),
        })).json()
        # skipped=2：表头行 + 「站A」那一行（已存在 ⇒ 只跳站点行）
        assert body["added"] == 0 and body["skipped"] == 2 and body["errors"] == []
        assert body["urls_added"] == 1
        assert [u["url"] for u in c.get(f"{URLS}/{a}/urls").json()] == ["https://example.com/news"]
        # 不覆盖：站点的名字还是原来的
        assert c.get(f"{URLS}/{a}").json()["name"] == "站A"

    def test_import_archive_reports_unknown_site_domain_as_row_error(self, _users):
        """链接表里某一站的 domain 在台账里找不到 ⇒ **该行报错并指出是哪一站**，⛔ 不静默丢。"""
        c = _client("ds_admin")
        c.post(URLS, json=_ds_payload(name="站A"))
        body = self._import_zip(c, _mk_zip({
            "sites.csv": "name,domain,category\n站A,example.com,科技\n",
            "entry_links.csv": ('"site_name","site_domain","url","url_type"\n'
                                '"幽灵站","ghost.example","https://ghost.example/a","list"\n'),
        })).json()
        assert body["added"] == 0 and body["skipped"] == 2     # 表头行 + 已存在的「站A」
        assert body["urls_added"] == 0
        assert len(body["errors"]) == 1
        e = body["errors"][0]
        assert e["file"] == "entry_links.csv" and e["line"] == 2   # 行号是**原文件**的行号
        assert "ghost.example" in e["reason"]

    def test_import_archive_shape_gates(self, _users):
        """形状闸：不是 zip / 包里没有 sites.* ⇒ 400 + 能照做的人话（⛔ 不冒泡成 500）。"""
        c = _client("ds_admin")
        r = self._import_zip(c, b"definitely not a zip")
        assert r.status_code == 400 and "zip" in r.json()["detail"]
        r = self._import_zip(c, _mk_zip({"README.txt": "只有说明，没有表"}))
        assert r.status_code == 400 and "sites.csv" in r.json()["detail"]

    def test_import_archive_roundtrip_is_idempotent(self, _users):
        """导出 → 原样回导（同一台账）：不重复建站、链接按 URL 去重、`parse_override` 不丢。

        ⚠️ 走的是**导出侧真造出来的那个 zip**（不是手搓的），所以这条同时钉住了
        「两张表的名字与表头」这个跨模块契约：改导出侧成员名/列序而忘了导入侧 ⇒ 这里红。
        """
        c = _client("ds_admin")
        a = c.post(URLS, json=_ds_payload()).json()["id"]
        c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/news", "url_type": "list",
                                         "parse_override": {"content_selector": "div.article"}})
        body = self._import_zip(c, c.get(f"{URLS}/export").content).json()
        assert body["added"] == 0 and body["skipped"] == 2   # 表头行 + 已存在的站点行
        assert body["urls_added"] == 0                      # 同 URL 已存在 ⇒ 去重，不算新增
        assert [e["reason"] for e in body["errors"]] == ["入口链接已存在：https://example.com/news"]
        urls = c.get(f"{URLS}/{a}/urls").json()
        assert len(urls) == 1                               # ⛔ 没有变成两条
        assert urls[0]["parse_override"] == {"content_selector": "div.article"}


# ───────────────────────── 栏目类型词表（col_type_suggest） ─────────────────────────

class TestColTypeStore:
    def test_default_seed_when_key_absent(self):
        assert get_col_type_store().list_suggestions(STORE) == list(DEFAULT_COL_TYPES)

    def test_replace_persists_order_and_dedup_ci(self):
        st = get_col_type_store()
        assert st.replace(STORE, ["经济", " 经济 ", "招采", "经济"]) == ["经济", "招采"]
        assert st.list_suggestions(STORE) == ["经济", "招采"]

    def test_replace_empty_is_authoritative(self):
        st = get_col_type_store()
        assert st.replace(STORE, []) == []
        # 键存在（空）= 权威态：删空后不再回默认种子
        assert st.list_suggestions(STORE) == []
        assert st.ingest(STORE, ["应急"]) == 1
        assert st.list_suggestions(STORE) == ["应急"]

    def test_ingest_seeds_defaults_and_appends_missing(self):
        st = get_col_type_store()
        # 缺键首见：铺默认种子 + 只补新值（ci 去重）
        assert st.ingest(STORE, ["应急", "应急", "经济"]) == 1
        lst = st.list_suggestions(STORE)
        assert lst[0] == "时政" and "应急" in lst
        assert "经济" in lst
        assert st.ingest(STORE, [" 应急 "]) == 0
        assert st.list_suggestions(STORE) == lst

    def test_rename_swaps_word_without_links(self):
        st = get_col_type_store()
        st.replace(STORE, ["招标"])
        assert st.rename(STORE, "招标", "招采") == 0
        assert st.list_suggestions(STORE) == ["招采"]

    def test_rename_merge_when_new_already_present(self):
        st = get_col_type_store()
        st.replace(STORE, ["招采", "招标"])
        assert st.rename(STORE, "招标", "招采") == 0  # 新词已存在 → 删旧词条合并，不重复
        assert st.list_suggestions(STORE) == ["招采"]

    def test_rename_syncs_links_across_sites(self):
        st = get_col_type_store()
        ds = get_data_source_store()
        st.replace(STORE, ["招标"])
        a = _new_ds(name="站A")
        b = _new_ds(name="站B", domain="b.example.com")
        ds.add_url(STORE, a["id"], {"url": "https://example.com/e1", "col_type": "招标"})
        ds.add_url(STORE, a["id"], {"url": "https://example.com/e2", "col_type": "招标"})
        ds.add_url(STORE, b["id"], {"url": "https://b.example.com/e3", "col_type": " 招标 "})
        ds.add_url(STORE, b["id"], {"url": "https://b.example.com/keep", "col_type": "经济"})
        assert st.rename(STORE, "招标", "招采") == 3
        for sid, u in ((a["id"], "https://example.com/e1"), (a["id"], "https://example.com/e2"),
                       (b["id"], "https://b.example.com/e3")):
            row = next(x for x in get_data_source_store().get(STORE, sid)["urls"] if x["url"] == u)
            assert row["col_type"] == "招采"
        keep = next(x for x in get_data_source_store().get(STORE, b["id"])["urls"]
                    if x["url"] == "https://b.example.com/keep")
        assert keep["col_type"] == "经济"  # 不相关打标保留
        assert "招采" in st.list_suggestions(STORE) and "招标" not in st.list_suggestions(STORE)

    def test_rename_empty_new_rejected(self):
        with pytest.raises(ValueError):
            get_col_type_store().rename(STORE, "招标", "  ")


_COL_TYPES = "/api/v1/crawl/col-types"


class TestColTypeRoutes:
    def test_list_viewer_seeded(self, _users):
        items = _client("ds_viewer").get(_COL_TYPES).json()["items"]
        assert items == list(DEFAULT_COL_TYPES)

    def test_put_admin_replaces_with_order(self, _users):
        c = _client("ds_admin")
        r = c.put(_COL_TYPES, json={"items": ["应急", "经济", "应急"]})
        assert r.status_code == 200
        assert r.json()["items"] == ["应急", "经济"]
        assert _client("ds_viewer").get(_COL_TYPES).json()["items"] == ["应急", "经济"]

    def test_write_forbidden_for_viewer(self, _users):
        v = _client("ds_viewer")
        assert v.put(_COL_TYPES, json={"items": []}).status_code == 403
        assert v.post(_COL_TYPES + "/rename", json={"old": "招标", "new": "招采"}).status_code == 403

    def test_rename_syncs_link_taggings(self, _users):
        c = _client("ds_admin")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/e1", "col_type": "招标"})
        r = c.post(_COL_TYPES + "/rename", json={"old": "招标", "new": "招采"})
        assert r.status_code == 200
        body = r.json()
        assert body["renamed"] == 1
        assert "招采" in body["items"] and "招标" not in body["items"]
        assert c.get(f"{URLS}/{a}/urls").json()[0]["col_type"] == "招采"

    def test_add_url_auto_ingests_new_value(self, _users):
        c = _client("ds_admin")
        viewer = _client("ds_viewer")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        assert "应急" not in viewer.get(_COL_TYPES).json()["items"]
        c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/e1", "col_type": "应急"})
        assert "应急" in viewer.get(_COL_TYPES).json()["items"]

    def test_update_url_clearing_does_not_add_empty_word(self, _users):
        c = _client("ds_admin")
        viewer = _client("ds_viewer")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        u = c.post(f"{URLS}/{a}/urls", json={"url": "https://example.com/e1", "col_type": "应急"}).json()
        assert c.put(f"{URLS}/{a}/urls/{u['id']}", json={"col_type": ""}).status_code == 200
        items = viewer.get(_COL_TYPES).json()["items"]
        assert "应急" in items  # 首次打标已并入；清空只是去掉该链接标，词表保留（不新增空词条）

    def test_batch_import_ingests_new_value(self, _users):
        c = _client("ds_admin")
        viewer = _client("ds_viewer")
        a = c.post(URLS, json=_ds_payload(name="站A")).json()["id"]
        csv_text = ("url,url_desc,url_type,col_type,enabled,remark,template_id\n"
                    "https://example.com/x,栏目X,list,应急发布,是,,\n")
        r = c.post(f"{URLS}/{a}/urls/batch", json={"text": csv_text})
        assert r.status_code == 200
        assert r.json()["added"] == 1
        assert "应急发布" in viewer.get(_COL_TYPES).json()["items"]


_FOLDER_ORDER = "/api/v1/crawl/data-sources/folder-order"


class TestFolderOrderRoutes:
    """文件夹墙顺序（v0.68）：一级分类名的有序名单，租户级。

    重点不是「存进去了」，而是**路由没被 /data-sources/{ds_id} 吃掉** —— 字面路径与参数路径
    在 FastAPI 里是同前缀竞争，注册顺序错了会得到 404「数据源不存在」，而读接口看起来只是
    「返回空名单」，前端会静默退回拼音序、永远拖不动。故这里显式断言状态码与回读。
    """

    def test_get_defaults_to_empty(self, _users):
        """没拖过 → 空名单（不是错误态；前端据此走默认拼音序）。"""
        r = _client("ds_viewer").get(_FOLDER_ORDER)
        assert r.status_code == 200
        assert r.json()["items"] == []

    def test_put_admin_replaces_and_keeps_order(self, _users):
        c = _client("ds_admin")
        r = c.put(_FOLDER_ORDER, json={"items": ["政务", "新闻", "经济"]})
        assert r.status_code == 200
        assert r.json()["items"] == ["政务", "新闻", "经济"]   # 顺序即语义，不能被打散
        assert _client("ds_viewer").get(_FOLDER_ORDER).json()["items"] == ["政务", "新闻", "经济"]

    def test_put_cleans_blank_and_dupe(self, _users):
        c = _client("ds_admin")
        r = c.put(_FOLDER_ORDER, json={"items": [" 政务 ", "", "政务", "新闻"]})
        assert r.json()["items"] == ["政务", "新闻"]          # 去空白 / 去重，保序

    def test_put_is_full_replacement(self, _users):
        c = _client("ds_admin")
        c.put(_FOLDER_ORDER, json={"items": ["政务", "新闻"]})
        assert c.put(_FOLDER_ORDER, json={"items": ["新闻"]}).json()["items"] == ["新闻"]

    def test_write_forbidden_for_viewer(self, _users):
        assert _client("ds_viewer").put(_FOLDER_ORDER, json={"items": ["政务"]}).status_code == 403

    def test_not_shadowed_by_ds_id_route(self, _users):
        """反证：同名真源不存在时 /data-sources/{ds_id} 会 404，而 folder-order 必须 200。"""
        c = _client("ds_admin")
        assert c.get(f"{URLS}/folder-order").status_code == 200
        assert c.get(f"{URLS}/ds_not_a_real_id").status_code == 404


_SITE_ORDER = "/api/v1/crawl/data-sources/site-order"


class TestSiteOrderRoutes:
    """文件夹**内**站点顺序（v0.68）：`{一级分类名: [数据源 id, ...]}`。

    与 folder-order 的关键差别是**写侧按文件夹分片**（body 带 folder），不是整表替换 ——
    整表替换要求前端每次拖动都持有全部文件夹的名单，少一个就把别处的顺序抹掉。
    """

    def test_get_defaults_to_empty(self, _users):
        r = _client("ds_viewer").get(_SITE_ORDER)
        assert r.status_code == 200
        assert r.json()["folders"] == {}

    def test_put_replaces_one_folder_only(self, _users):
        """核心：写「政务」不能动「新闻」那一份（这是分片写存在的全部理由）。"""
        c = _client("ds_admin")
        c.put(_SITE_ORDER, json={"folder": "政务", "items": ["ds_a", "ds_b"]})
        c.put(_SITE_ORDER, json={"folder": "新闻", "items": ["ds_c"]})
        r = c.put(_SITE_ORDER, json={"folder": "政务", "items": ["ds_b", "ds_a"]})
        assert r.status_code == 200
        assert r.json()["folders"] == {"政务": ["ds_b", "ds_a"], "新闻": ["ds_c"]}
        assert _client("ds_viewer").get(_SITE_ORDER).json()["folders"]["新闻"] == ["ds_c"]

    def test_empty_items_drops_the_folder_key(self, _users):
        """传空列表 = 回到默认序，而不是存一个空名单（否则前端分不清「没排过」和「排成空」）。"""
        c = _client("ds_admin")
        c.put(_SITE_ORDER, json={"folder": "政务", "items": ["ds_a"]})
        assert c.put(_SITE_ORDER, json={"folder": "政务", "items": []}).json()["folders"] == {}

    def test_blank_folder_rejected(self, _users):
        c = _client("ds_admin")
        assert c.put(_SITE_ORDER, json={"folder": "  ", "items": ["ds_a"]}).status_code == 400

    def test_put_cleans_blank_and_dupe(self, _users):
        c = _client("ds_admin")
        r = c.put(_SITE_ORDER, json={"folder": "政务", "items": [" ds_a ", "", "ds_a", "ds_b"]})
        assert r.json()["folders"]["政务"] == ["ds_a", "ds_b"]

    def test_write_forbidden_for_viewer(self, _users):
        v = _client("ds_viewer")
        assert v.put(_SITE_ORDER, json={"folder": "政务", "items": []}).status_code == 403

    def test_not_shadowed_by_ds_id_route(self, _users):
        c = _client("ds_admin")
        assert c.get(f"{URLS}/site-order").status_code == 200


# ───────────────────────── 站点 parse_default（v0.49：解析默认绑定到站点） ─────────────────────────

class TestDataSourceParseDefault:
    def test_create_normalized_whitelist_only(self):
        """站点 parse_default 收结构键 + 运行时行为键（max_pages 声明式 / include_* 真布尔，v0.50）；空键剔除。"""
        ds = _new_ds(parse_default={
            "content_selector": " .detail ", "selector": "ul.a li a", "html_under_json": True,
            "max_pages": 99, "include_content": False, "title_selector": "  ",
        })
        assert ds["parse_default"] == {
            "content_selector": ".detail", "selector": "ul.a li a", "html_under_json": True,
            "max_pages": 99, "include_content": False,
        }

    def test_create_missing_parse_default_empty(self):
        ds = _new_ds()
        assert ds["parse_default"] == {}  # 不配 = 不参与（存量站点零影响）

    def test_update_whitelist_and_clear(self):
        ds = _new_ds()
        store = get_data_source_store()
        store.update(STORE, ds["id"], {"parse_default": {
            "content_selector": ".detail", "selector": "li.a a", "pagination": "?p={n}",
            "fields": [{"name": "date", "selector": ".date"}], "max_pages": 3,
        }})
        got = store.get(STORE, ds["id"])["parse_default"]
        assert got == {"content_selector": ".detail", "selector": "li.a a", "pagination": "?p={n}",
                       "fields": [{"name": "date", "selector": ".date", "type": "text"}], "max_pages": 3}
        store.update(STORE, ds["id"], {"parse_default": {}})
        assert store.get(STORE, ds["id"])["parse_default"] == {}


# ───────────────────────── 入口链接级解析覆盖（urls[].parse_override，v0.49.1） ─────────────────────────

class TestDataSourceUrlParseOverride:
    """urls[].parse_override：入口链接行持久化（白名单剔空归一）/ 更新写清，不误伤其它字段。"""

    def _row(self, ds_id, url_id):
        for r in get_data_source_store().list_urls(STORE, ds_id):
            if r["id"] == url_id:
                return r
        raise AssertionError(f"url {url_id} not found")

    def test_add_url_persists_normalized_override_whitelist_only(self):
        """add_url：parse_override 收结构键 + 行为键（max_pages/include_*/fields，v0.50）；字符串 trim、html 只收 True、空键不下沉。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/topic",
                                            "parse_override": {
                                                "content_selector": " .topic ", "title_selector": "",
                                                "selector": "ul.t a", "pagination": "?page={n}",
                                                "data_path": "", "url_field": "", "html_under_json": False,
                                                "max_pages": 99, "include_content": True,
                                                "fields": [{"name": "d", "selector": ".d"}],
                                            }})
        row = self._row(ds["id"], u["id"])
        assert row["parse_override"] == {
            "content_selector": ".topic", "selector": "ul.t a", "pagination": "?page={n}",
            "max_pages": 99, "include_content": True,
            "fields": [{"name": "d", "selector": ".d", "type": "text"}],
        }
        # 行其它字段不受 override 影响
        assert row["enabled"] is True and row["url_type"] == "list"

    def test_add_url_override_behavior_keys_typed_invalid_skipped(self):
        """add_url：override 的 include_* 只收真布尔（False 声明保留，Absent 才=不声明）；max_pages 非法/0/bool 跳过；html 非真 True 不收。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/topic",
                                            "parse_override": {
                                                "include_title": True, "include_content": False,
                                                "max_pages": "x", "html_under_json": 1,
                                            }})
        row = self._row(ds["id"], u["id"])
        assert row["parse_override"] == {"include_title": True, "include_content": False}

    def test_add_url_empty_override_not_stored(self):
        """add_url：全空 override → 不落键（缺省语义，区别于显式 {} 清除）。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/plain",
                                            "parse_override": {"content_selector": "  ", "html_under_json": False}})
        row = self._row(ds["id"], u["id"])
        assert "parse_override" not in row

    def test_add_url_batch_persists_override_per_row(self):
        """add_url_batch：逐行带 override 独立落键；空 override 行不落。"""
        store = get_data_source_store()
        ds = _new_ds()
        added, errors = store.add_url_batch(STORE, ds["id"], [
            {"url": "https://example.com/a", "parse_override": {"content_selector": ".a"}},
            {"url": "https://example.com/b"},
        ])
        assert added == 2 and errors == []
        rows = store.list_urls(STORE, ds["id"])
        by_url = {r["url"]: r for r in rows}
        assert by_url["https://example.com/a"]["parse_override"] == {"content_selector": ".a"}
        assert "parse_override" not in by_url["https://example.com/b"]

    def test_update_url_write_override_and_clear_keeps_other_fields(self):
        """update_url：override 写/清干净；布尔键（enabled）等其它字段不受 else bool 兜底误伤。"""
        store = get_data_source_store()
        ds = _new_ds()
        u = store.add_url(STORE, ds["id"], {"url": "https://example.com/topic"})
        # 写 override（同包还翻转 enabled=False）→ 两者都生效、互不烧型
        upd, _ = store.update_url(STORE, ds["id"], u["id"],
                                  {"enabled": False, "parse_override": {"content_selector": " .topic "}})
        assert upd["enabled"] is False
        assert upd["parse_override"] == {"content_selector": ".topic"}
        # 清 override（显式 {} ）→ 键被移除；enabled 仍 False 不被还原成 True
        cleared, _ = store.update_url(STORE, ds["id"], u["id"], {"parse_override": {}})
        assert "parse_override" not in cleared
        assert cleared["enabled"] is False
        # 省略 override 键 → 已存值不被重写（编辑其它字段安全）
        store.update_url(STORE, ds["id"], u["id"], {"url_desc": "x"})
        assert "parse_override" not in self._row(ds["id"], u["id"])


# ───────────────────────── 选择器语法闸门（v0.52，2026-09-11 湖北事故的**真实保存路径**） ─────────────────────────
#
# 事故当时用户配的是「入口链接独立解析」的标题选择器（全角 `｜` 让 XPath 并集非法 → 运行时静默 0 命中）。
# 那条 override 走的是本文件的 PUT/POST `/data-sources/{id}/urls`，**不是** crawl/routes 的建源校验 ——
# 闸门只加在 routes.py 上完全拦不住本次事故，故两处都得测。
# 纯函数口径见 tests/test_crawl_selector_lint.py。

BAD_UNION = '//div[@class="content"]//h2 ｜//div[@class="article"]//h2'


class TestParseSelectorLintGate:
    def _ds(self, c):
        return c.post(URLS, json=_ds_payload()).json()

    def test_add_url_bad_parse_override_400(self, _users):
        """事故路径①：新增入口链接时带坏 override。"""
        c = _client("ds_admin")
        ds = self._ds(c)
        r = c.post(f"{URLS}/{ds['id']}/urls", json={
            "url": "https://example.com/list", "parse_override": {"title_selector": BAD_UNION}})
        assert r.status_code == 400
        assert "入口链接独立解析" in r.json()["detail"]
        assert "标题选择器" in r.json()["detail"]

    def test_update_url_bad_parse_override_400(self, _users):
        """事故路径②：编辑已有入口链接时改成坏 override（用户当时就是改这个字段）。"""
        c = _client("ds_admin")
        ds = self._ds(c)
        u = c.post(f"{URLS}/{ds['id']}/urls", json={"url": "https://example.com/list"}).json()
        r = c.put(f"{URLS}/{ds['id']}/urls/{u['id']}", json={
            "parse_override": {"title_selector": BAD_UNION}})
        assert r.status_code == 400
        assert "入口链接独立解析" in r.json()["detail"]

    def test_good_override_passes(self, _users):
        c = _client("ds_admin")
        ds = self._ds(c)
        r = c.post(f"{URLS}/{ds['id']}/urls", json={
            "url": "https://example.com/list",
            "parse_override": {"title_selector": '//div[contains(@class,"content")]//h2'}})
        assert r.status_code == 200

    def test_pagination_template_in_override_not_linted(self, _users):
        """`pagination` 是模板不是选择器 —— 误 lint 会把合法配置判死。"""
        c = _client("ds_admin")
        ds = self._ds(c)
        r = c.post(f"{URLS}/{ds['id']}/urls", json={
            "url": "https://example.com/list", "parse_override": {"pagination": "page/{n}"}})
        assert r.status_code == 200

    def test_create_ds_bad_parse_default_400(self, _users):
        c = _client("ds_admin")
        r = c.post(URLS, json=_ds_payload(parse_default={"content_selector": BAD_UNION}))
        assert r.status_code == 400
        assert "站点解析默认" in r.json()["detail"]

    def test_update_ds_bad_parse_default_400(self, _users):
        c = _client("ds_admin")
        ds = self._ds(c)
        r = c.put(f"{URLS}/{ds['id']}", json={"parse_default": {"selector": "div["}})
        assert r.status_code == 400
        assert "站点解析默认" in r.json()["detail"]

    def test_update_ds_unrelated_field_unaffected(self, _users):
        """不带 parse_* 的常规改名照常通过（闸门不能误伤整条更新路径）。"""
        c = _client("ds_admin")
        ds = self._ds(c)
        r = c.put(f"{URLS}/{ds['id']}", json={"name": "改名后"})
        assert r.status_code == 200
