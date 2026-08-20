"""分享存储测试。"""
from octoever.utils.share_store import ShareStore, get_share_store


class TestShareStore:
    def test_create_and_get(self):
        s = ShareStore(tenant_id="test-share")
        sh = s.create("问题", "SELECT 1", columns=["a"], rows=[["x"]])
        assert sh.id
        assert sh.question == "问题"
        assert sh.columns == ["a"]

        got = s.get(sh.id)
        assert got is not None
        assert got.question == "问题"
        assert got.columns == ["a"]

    def test_get_not_found(self):
        s = ShareStore(tenant_id="test-share")
        assert s.get("nonexistent") is None

    def test_delete(self):
        s = ShareStore(tenant_id="test-share")
        sh = s.create("q", "SELECT 1")
        assert s.delete(sh.id) is True
        assert s.get(sh.id) is None
        assert s.delete("nonexistent") is False

    def test_expired_not_returned(self):
        from datetime import datetime

        from octoever.models.base import get_meta_session
        from octoever.models.utilities import Share as ShareModel

        s = ShareStore(tenant_id="test-share")
        sh = s.create("q", "SELECT 1")
        # 直接把过期时间改为过去，模拟已过期分享
        sess = get_meta_session()
        try:
            row = sess.query(ShareModel).filter(ShareModel.id == sh.id).first()
            row.expires_at = datetime(2020, 1, 1)  # noqa: DTZ001  # 测试用过去时间，本地 naive 即可
            sess.commit()
        finally:
            sess.close()
        assert s.get(sh.id) is None

    def test_max_100_entries(self):
        s = ShareStore(tenant_id="test-share")
        for i in range(105):
            s.create(f"q{i}", "SELECT 1")
        assert len(s.list_all()) == 100

    def test_tenant_isolation(self):
        s1 = ShareStore(tenant_id="tenant-a")
        s2 = ShareStore(tenant_id="tenant-b")
        sh = s1.create("q", "SELECT 1")
        assert s2.get(sh.id) is None
        assert len(s2.list_all()) == 0

    def test_singleton(self):
        assert get_share_store("default") is get_share_store("default")
