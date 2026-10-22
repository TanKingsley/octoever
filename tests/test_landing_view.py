"""采集落地表 × 提取结果表 → 总表视图（`extraction/landing_view.py`）。

视图唯一的职责是**只读拼接**：落地表列原名保留，结果表列一律 `ext_` 前缀。
为什么不合表，见模块 docstring（`title`/`content` 会被静默覆盖）。
"""

import pytest
from sqlalchemy import create_engine, text

from octoever.extraction.landing_view import refresh_landing_view, same_database, view_name_for


@pytest.fixture
def engine():
    eng = create_engine("sqlite:///:memory:")
    with eng.begin() as c:
        c.execute(text(
            "CREATE TABLE crawl_list_page_20261022 ("
            "source_ref TEXT PRIMARY KEY, url TEXT, title TEXT, content TEXT)"
        ))
        c.execute(text(
            "CREATE TABLE crawl_list_page_20261022_ext ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, source_ref TEXT, status TEXT,"
            " summary TEXT, title TEXT)"
        ))
        c.execute(
            text("INSERT INTO crawl_list_page_20261022 VALUES ('u1', 'http://a', '原标题', '原文')")
        )
        c.execute(
            text("INSERT INTO crawl_list_page_20261022_ext (source_ref, status, summary, title)"
                 " VALUES ('u1', 'ok', '摘要', '模型改的标题')")
        )
    return eng


def _columns(eng, name):
    return [r[1] for r in eng.connect().execute(text(f'PRAGMA table_info("{name}")'))]


def test_view_joins_landing_and_result(engine):
    name = refresh_landing_view(
        engine,
        landing_table="crawl_list_page_20261022",
        result_table="crawl_list_page_20261022_ext",
    )
    assert name == "crawl_list_page_20261022_ext_view"

    with engine.connect() as c:
        cols = [d[0] for d in c.execute(text(f'SELECT * FROM "{name}"')).cursor.description]
        row = c.execute(text(f'SELECT * FROM "{name}"')).fetchone()
    data = dict(zip(cols, row))

    # 落地表列原样，结果表列全部 ext_ 前缀（含与落地表同名的 title）
    assert data["title"] == "原标题"
    assert data["content"] == "原文"
    assert data["ext_title"] == "模型改的标题"
    assert data["ext_summary"] == "摘要"
    assert data["ext_status"] == "ok"
    # `source_ref` 只保留一份（来自落地表），不重复成 ext_source_ref
    assert "ext_source_ref" not in cols
    assert cols.count("source_ref") == 1


def test_refresh_is_idempotent(engine):
    kwargs = {"landing_table": "crawl_list_page_20261022",
              "result_table": "crawl_list_page_20261022_ext"}
    assert refresh_landing_view(engine, **kwargs) == "crawl_list_page_20261022_ext_view"
    assert refresh_landing_view(engine, **kwargs) == "crawl_list_page_20261022_ext_view"

    with engine.connect() as c:
        views = c.execute(text("SELECT name FROM sqlite_master WHERE type='view'")).fetchall()
        n = c.execute(text('SELECT COUNT(*) FROM "crawl_list_page_20261022_ext_view"')).scalar()
    assert [v[0] for v in views] == ["crawl_list_page_20261022_ext_view"]
    assert n == 1


def test_new_extraction_column_shows_up_after_refresh(engine):
    """视图列在**建视图那一刻**展开 ⇒ 结果表新增字段后必须重建，否则新列不可见。"""
    kwargs = {"landing_table": "crawl_list_page_20261022",
              "result_table": "crawl_list_page_20261022_ext"}
    refresh_landing_view(engine, **kwargs)
    assert "ext_category" not in _columns(engine, "crawl_list_page_20261022_ext_view")

    with engine.begin() as c:
        c.execute(text('ALTER TABLE crawl_list_page_20261022_ext ADD COLUMN category TEXT'))

    refresh_landing_view(engine, **kwargs)
    assert "ext_category" in _columns(engine, "crawl_list_page_20261022_ext_view")


def test_column_name_collision_gets_suffix(engine):
    """落地表若已有一个自定义抓取字段恰好叫 `ext_summary`，前缀化后会撞名。"""
    with engine.begin() as c:
        c.execute(text('ALTER TABLE crawl_list_page_20261022 ADD COLUMN ext_summary TEXT'))
        c.execute(text("UPDATE crawl_list_page_20261022 SET ext_summary = '用户字段'"))

    refresh_landing_view(
        engine,
        landing_table="crawl_list_page_20261022",
        result_table="crawl_list_page_20261022_ext",
    )
    cols = _columns(engine, "crawl_list_page_20261022_ext_view")
    assert "ext_summary" in cols
    assert "ext_summary_2" in cols

    with engine.connect() as c:
        row = c.execute(text('SELECT ext_summary, ext_summary_2 FROM '
                             '"crawl_list_page_20261022_ext_view"')).fetchone()
    assert row[0] == "用户字段"     # 落地表的列原样保留
    assert row[1] == "摘要"         # 提取列让位改名，数据没丢


def test_missing_result_table_returns_none_without_creating_view(engine):
    assert refresh_landing_view(
        engine,
        landing_table="crawl_list_page_20261022",
        result_table="not_there_yet",
    ) is None
    with engine.connect() as c:
        views = c.execute(text("SELECT name FROM sqlite_master WHERE type='view'")).fetchall()
    assert views == []


def test_missing_source_ref_returns_none(engine):
    with engine.begin() as c:
        c.execute(text("CREATE TABLE no_ref (id INTEGER PRIMARY KEY, body TEXT)"))
    assert refresh_landing_view(engine, landing_table="crawl_list_page_20261022",
                                result_table="no_ref") is None


def test_does_not_overwrite_same_named_table(engine):
    """同名对象是**表** ⇒ 用户的东西，跳过（⛔ 别 DROP 掉）。"""
    name = "crawl_list_page_20261022_ext_view"
    with engine.begin() as c:
        c.execute(text(f'CREATE TABLE "{name}" (keep TEXT)'))
        c.execute(text(f'INSERT INTO "{name}" VALUES (\'别动我\')'))

    assert refresh_landing_view(
        engine,
        landing_table="crawl_list_page_20261022",
        result_table="crawl_list_page_20261022_ext",
    ) is None

    with engine.connect() as c:
        assert c.execute(text(f'SELECT keep FROM "{name}"')).scalar() == "别动我"


def test_refresh_emits_reason_when_skipping(engine):
    """跳过必须留原因（静默跳过 = 上线后查不到为什么没生成总表）。"""
    events = []
    refresh_landing_view(
        engine,
        landing_table="crawl_list_page_20261022",
        result_table="ghost",
        emit=lambda level, msg: events.append((level, msg)),
    )
    assert events and events[0][0] == "INFO"
    assert "ghost" in events[0][1]


def test_view_name_for_and_same_database(engine):
    assert view_name_for("abc") == "abc_view"
    assert view_name_for("  abc  ") == "abc_view"
    assert view_name_for("") == ""
    # 超长时截表名、保后缀（否则视图名会与结果表同名 ⇒ 被当成"同名是表"跳过）
    assert view_name_for("x" * 80) == "x" * 59 + "_view"
    assert len(view_name_for("x" * 80)) == 64
    assert same_database(engine, engine) is True

    other = create_engine("sqlite:///:memory:/other")
    assert same_database(engine, other) is False
