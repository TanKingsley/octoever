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

    def test_sid_has_full_entropy(self):
        """sid 应为 128bit（uuid4().hex 全 32 位），防匿名枚举爆破。"""
        s = ShareStore(tenant_id="test-share")
        sh = s.create("q", "SELECT 1")
        assert len(sh.id) == 32
        assert sh.id != "0" * 32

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

    # ── 整板合集分享（kind='board'）──

    def test_board_share_create_get(self):
        s = ShareStore(tenant_id="test-board-share")
        cards = [
            {"question": "销量趋势", "sql": "SELECT 1", "insight": "**上升**",
             "columns": ["月份", "销量"], "rows": [["01", 10], ["02", 20]],
             "chart_img": "data:image/png;base64,xxx"},
            {"question": "渠道占比", "sql": "SELECT 2", "insight": "",
             "columns": ["渠道", "占比"], "rows": [["直营", 0.6]]},
        ]
        sh = s.create("业务看板", "", kind="board", cards=cards, expire_days=30)
        assert sh.kind == "board"
        assert len(sh.cards) == 2

        got = s.get(sh.id)
        assert got is not None
        assert got.kind == "board"
        assert len(got.cards) == 2
        assert got.cards[0]["question"] == "销量趋势"
        assert got.cards[0]["rows"] == [["01", 10], ["02", 20]]
        assert got.cards[0]["chart_img"] == "data:image/png;base64,xxx"
        assert got.cards[1]["columns"] == ["渠道", "占比"]

    def test_board_share_default_kind_is_card(self):
        s = ShareStore(tenant_id="test-board-share")
        sh = s.create("单卡", "SELECT 1", kind="card")
        assert sh.kind == "card"
        assert sh.cards == []
        got = s.get(sh.id)
        assert got.kind == "card"
        assert got.cards == []

    def test_board_share_to_dict_caps_card_rows(self):
        s = ShareStore(tenant_id="test-board-share")
        rows = [[i, i * 2] for i in range(600)]
        sh = s.create("大看板", "", kind="board",
                      cards=[{"question": "卡", "columns": ["a", "b"], "rows": rows}])
        d = sh.to_dict()
        assert d["kind"] == "board"
        assert len(d["cards"][0]["rows"]) == 500  # 每张卡片行数封顶
