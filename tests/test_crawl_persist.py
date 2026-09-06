"""爬虫落库接线测试 —— datasource_id 落指定库 + 自动注册 + schema 索引。"""

import asyncio
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine

from octoever.extraction.engine_persist import _ensure_crawl_landing_queryable, _save_results_to_db
from octoever.crawl.persist import _build_rows, _field_types_from, write_rows_to_table


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _emit(*a):
    pass


def _stub_store(results):
    """最小 ExtractionStore 替身：get_config None、get_results 返回给定结果。"""
    return SimpleNamespace(
        get_config=lambda cid: None,
        get_results=lambda task_id, status="", limit=50: list(results),
        update_result=lambda *a, **k: True,
        update_task=lambda *a, **k: None,
    )


def _crawl_task(**exec_over):
    exec_s = {"target_table": "crawl_cases", "conflict_strategy": "overwrite", **exec_over}
    return SimpleNamespace(
        id="t_crawl_1", config_id="", source={"type": "crawl", "crawl_source_id": "cs_1"},
        exec_settings=exec_s,
    )


_RESULTS = [{
    "id": "r1", "index": 0, "source_ref": "crawl:https://example.com/a",
    "source_content": "原始内容", "extracted": {"title": "标题A", "date": "2026-08-29"},
    "confidence": {}, "model_name": "test-model", "duration_ms": 10,
    "status": "success", "error": "", "created_at": "2026-08-29 10:00:00",
}]


class TestPersistDatasourceId:
    async def _persist(self, tmp_path, task, monkeypatch, records=None, link=None):
        engine = create_engine(f"sqlite:///{tmp_path}/land.db")
        calls = {}

        def fake_connector(tid, datasource_id=None):
            calls["datasource_id"] = datasource_id
            return SimpleNamespace(engine=engine)

        from octoever.extraction import engine_persist

        async def fake_landing(tid, datasource_id, target_table, emit_log):
            calls["landing_ds"] = datasource_id

        # B9：落库接线受「闭环联动」开关门控；引擎在函数内 `from ..crawl.settings import
        # effective_extraction_link`，monkeypatch 源模块属性即生效。link=None=用默认（关）。
        if link is not None:
            import octoever.crawl.settings as crawl_settings
            monkeypatch.setattr(crawl_settings, "effective_extraction_link", lambda: link)
        monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", fake_landing)
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake_connector)
        saved = await _save_results_to_db(task, _stub_store(records or _RESULTS), _emit, tenant_id="default")
        return saved, engine, calls

    def test_datasource_id_passed_to_connector(self, tmp_path, monkeypatch):
        saved, engine, calls = asyncio.run(
            self._persist(tmp_path, _crawl_task(datasource_id="ds_analysis"), monkeypatch, link=True))
        assert saved == 1
        assert calls["datasource_id"] == "ds_analysis"
        assert calls["landing_ds"] == "ds_analysis"
        rows = engine.connect().execute(sa.text("SELECT source_ref, title FROM crawl_cases")).fetchall()
        assert rows[0][0] == "crawl:https://example.com/a"
        assert rows[0][1] == "标题A"

    def test_no_datasource_id_default(self, tmp_path, monkeypatch):
        saved, engine, calls = asyncio.run(
            self._persist(tmp_path, _crawl_task(), monkeypatch, link=True))
        assert saved == 1
        assert calls["datasource_id"] is None
        assert calls["landing_ds"] is None

    def test_link_off_skips_landing_wiring(self, tmp_path, monkeypatch):
        """B9：开关关（默认独立模式）→ 抽取路径也跳过可查性接线，仅写目标库。"""
        saved, engine, calls = asyncio.run(
            self._persist(tmp_path, _crawl_task(datasource_id="ds_analysis"), monkeypatch, link=False))
        assert saved == 1
        assert calls["datasource_id"] == "ds_analysis"
        assert "landing_ds" not in calls  # 未调用 _ensure_crawl_landing_queryable
        rows = engine.connect().execute(sa.text("SELECT source_ref FROM crawl_cases")).fetchall()
        assert rows[0][0] == "crawl:https://example.com/a"

    def test_link_default_off_skips_landing_wiring(self, tmp_path, monkeypatch):
        """B9：不传开关（环境默认关）→ 与 link=False 同行为，不接线。"""
        saved, _engine, calls = asyncio.run(
            self._persist(tmp_path, _crawl_task(datasource_id="ds_analysis"), monkeypatch))
        assert saved == 1
        assert "landing_ds" not in calls

    def test_overwrite_same_source_ref(self, tmp_path, monkeypatch):
        # 两次落库同一 source_ref → overwrite 覆盖，不新增行
        task = _crawl_task()
        asyncio.run(self._persist(tmp_path, task, monkeypatch))
        results2 = [dict(_RESULTS[0], extracted={"title": "标题B", "date": "2026-08-30"})]
        saved2, _engine, _ = asyncio.run(self._persist(tmp_path, task, monkeypatch, records=results2))
        assert saved2 == 1
        rows = _engine.connect().execute(sa.text("SELECT title FROM crawl_cases")).fetchall()
        assert len(rows) == 1
        assert rows[0][0] == "标题B"


# ───────────────────────── _ensure_crawl_landing_queryable ─────────────────────────

class TestLandingQueryable:
    async def _run(self, monkeypatch, *, url, ds_id=None, ensure_raise=False):
        from octoever.api import deps
        from octoever.utils.datasource_store import get_datasource_store

        async def fake_ensure(tid, datasource_id=None, db_name=None, db_names=None):
            calls.append(("ensure", tid, datasource_id))
            if ensure_raise:
                raise RuntimeError("embedding down")

        calls = []
        monkeypatch.setattr("octoever.db.tenant_connector.resolve_tenant_database_url", lambda tid: url)
        monkeypatch.setattr(deps, "ensure_schema_indexed", fake_ensure)
        await _ensure_crawl_landing_queryable("default", ds_id, "crawl_cases", _emit)
        return calls, get_datasource_store().list("default")

    def test_auto_registers_default_db_and_indexes(self, monkeypatch):
        calls, dss = asyncio.run(self._run(monkeypatch, url="mysql+pymysql://u:p@h:3306/mydb"))
        assert len(dss) == 1
        assert dss[0]["db_type"] == "mysql" and dss[0]["db_name"] == "mydb"
        assert calls == [("ensure", "default", None)]

    def test_no_duplicate_register(self, monkeypatch):
        from octoever.utils.datasource_store import get_datasource_store
        get_datasource_store().create("default", {
            "name": "已有", "db_type": "mysql", "host": "h", "port": "3306",
            "user": "u", "pass": "p", "db_name": "mydb",
        })
        calls, dss = asyncio.run(self._run(monkeypatch, url="mysql+pymysql://u:p@h:3306/mydb"))
        assert len(dss) == 1  # 未新增
        assert calls == [("ensure", "default", None)]

    def test_specified_datasource_no_auto_register(self, monkeypatch):
        from octoever.utils.datasource_store import get_datasource_store
        created = get_datasource_store().create("default", {
            "name": "分析库", "db_type": "mysql", "host": "h2", "port": "3306",
            "user": "u", "pass": "p", "db_name": "anadb",
        })
        assert created
        calls, dss = asyncio.run(self._run(monkeypatch, url="", ds_id=created["id"]))
        assert calls == [("ensure", "default", created["id"])]  # 指定数据源 → 直接索引
        assert len(dss) == 1  # 未自动注册默认库（url 为空本就无默认库可注册）

    def test_missing_datasource_falls_back_and_registers(self, monkeypatch):
        calls, dss = asyncio.run(self._run(monkeypatch, url="sqlite:///data/dev.db", ds_id="ds_gone"))
        assert len(dss) == 1
        assert dss[0]["db_type"] == "sqlite"
        assert calls == [("ensure", "default", None)]  # 回退默认库

    def test_ensure_failure_swallowed(self, monkeypatch):
        calls, _ = asyncio.run(self._run(monkeypatch, url="", ensure_raise=True))
        # ensure 被调用（先记录再抛）→ 异常被 try/except 吞掉，不冒泡
        assert calls == [("ensure", "default", None)]


# ─────────────────── 爬虫落库：自定义字段携带 + 类型化列（v0.41） ───────────────────
# _build_rows 带自定义字段进落库行；write_rows_to_table 按 coltypes（parse.fields 声明类型）
# 建类型化列并对声明列强转（非法置空、行保留、置空格数 emit WARN）。直测内部函数（sqlite），
# DDL/强转口径 = 落库真路径（persist_crawl_results 与 deliver/db 共用同一份 write_rows_to_table）。


class TestCrawlLandingTyped:
    def test_build_rows_carries_custom_fields(self):
        rows = _build_rows([
            {"ref": "crawl:https://a", "content": "正文", "_url": "https://a", "_title": "甲",
             "_crawled_at": "2026-09-06 10:00:00", "author": "张三", "price": "12.5"},
            {"ref": "crawl:https://b", "content": "", "_url": "https://b", "_title": "乙",
             "_crawled_at": "2026-09-06 10:01:00", "author": "李四"},
        ], "t1")
        assert rows[0]["author"] == "张三" and rows[0]["price"] == "12.5"
        assert rows[1]["author"] == "李四" and "price" not in rows[1]
        # 结构性键 / `_` 前缀内部键不当自定义字段带出
        assert "ref" not in rows[0] and "_url" not in rows[0] and "_crawled_at" in rows[0]

    def test_field_types_from(self):
        assert _field_types_from(None) == {}
        assert _field_types_from({}) == {}
        # 非法类型透传（不在白名单也照带）—— 单一关口 write_rows_to_table 用 parse_coltype 过滤回 text 保底
        assert _field_types_from({"parse": {"fields": [
            {"name": "a", "type": "int"}, {"name": "b"}, {"name": "c", "type": "blob"},
            {"name": "d", "type": "varchar(100)"}, {"name": "e", "type": "decimal(10,2)"}]}}) == \
            {"a": "int", "b": "text", "c": "blob", "d": "varchar(100)", "e": "decimal(10,2)"}

    def test_write_typed_columns_new_table(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path}/typed.db")
        coltypes = _field_types_from({"parse": {"fields": [
            {"name": "cnt", "type": "int"}, {"name": "score", "type": "float"},
            {"name": "ts", "type": "datetime"}, {"name": "tag"}]}})
        emits = []
        rows = _build_rows([
            {"ref": "crawl:https://a", "content": "", "_url": "https://a", "_title": "甲",
             "cnt": "5", "score": "1.5", "ts": "2026-09-06 10:00:00", "tag": "x"},
            {"ref": "crawl:https://b", "content": "", "_url": "https://b", "_title": "乙",
             "cnt": "非数字", "score": "九", "ts": "nope", "tag": "y"},
        ], "t1")
        saved = write_rows_to_table(engine, "typed_tbl", rows, "skip",
                                    emit=lambda lv, m: emits.append((lv, m)),
                                    coltypes=coltypes)
        assert saved == 2
        assert any(level == "WARN" and "置空" in msg and "3" in msg for level, msg in emits)
        conn = engine.connect()
        types = {r[1]: r[2] for r in conn.execute(sa.text("PRAGMA table_info(typed_tbl)"))}
        assert types["cnt"] == "INTEGER" and types["score"] == "FLOAT"
        assert types["ts"] == "DATETIME" and types["tag"] == "TEXT"
        ok = conn.execute(sa.text(
            "SELECT cnt, score, ts FROM typed_tbl WHERE source_ref='crawl:https://a'")).first()
        assert ok[0] == 5 and ok[1] == 1.5 and ok[2] is not None  # 声明类型列值已强转
        bad = conn.execute(sa.text(
            "SELECT cnt, score, ts FROM typed_tbl WHERE source_ref='crawl:https://b'")).first()
        assert bad[0] is None and bad[1] is None and bad[2] is None  # 非法值置空、行保留
        # 原 rows（快照留存）仍是原始文本，未被强转污染
        assert rows[1]["cnt"] == "非数字"

    def test_write_adds_missing_typed_column(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path}/typed_missing.db")
        conn = engine.connect()
        conn.execute(sa.text("CREATE TABLE typed_tbl (id INTEGER PRIMARY KEY,"
                             " source_ref TEXT, title TEXT)"))
        conn.commit()
        coltypes = {"pageviews": "int", "tag": "text"}
        rows = _build_rows([
            {"ref": "crawl:https://a", "content": "", "_url": "https://a", "_title": "甲",
             "pageviews": "88", "tag": "热"},
        ], "t1")
        emits = []
        saved = write_rows_to_table(engine, "typed_tbl", rows, "skip",
                                    emit=lambda lv, m: emits.append((lv, m)),
                                    coltypes=coltypes)
        assert saved == 1
        assert any("补列" in msg and "pageviews" in msg for _level, msg in emits)
        types = {r[1]: r[2] for r in conn.execute(sa.text("PRAGMA table_info(typed_tbl)"))}
        assert types["pageviews"] == "INTEGER"  # 补列走声明类型，非 TEXT
        row = conn.execute(sa.text(
            "SELECT pageviews FROM typed_tbl WHERE source_ref='crawl:https://a'")).first()
        assert row[0] == 88

    def test_param_specs_varchar_decimal_date_datetime(self, tmp_path):
        """v0.42 参数化类型：varchar 超长截断（不置空不计 WARN）、decimal 量化、date/datetime 解析、
        bigint 长整、补列建 VARCHAR(n)/DECIMAL(p,s)/DATE/DATETIME/BIGINT。"""
        from datetime import date as _date, datetime as _dt

        from decimal import Decimal as _Decimal
        engine = create_engine(f"sqlite:///{tmp_path}/typed_params.db")
        coltypes = _field_types_from({"parse": {"fields": [
            {"name": "摘要", "type": "varchar(5)"},
            {"name": "金额", "type": "decimal(10,2)"},
            {"name": "日期", "type": "date"},
            {"name": "时间", "type": "datetime"},
            {"name": "阅读", "type": "bigint"},
        ]}})
        rows = _build_rows([
            {"ref": "crawl:https://ok", "content": "", "_url": "https://ok", "_title": "好",
             "摘要": "超长文本abc", "金额": "12.345", "日期": "2026-09-06",
             "时间": "2026-09-06 10:00:00", "阅读": "12345678901"},
            {"ref": "crawl:https://bad", "content": "", "_url": "https://bad", "_title": "坏",
             "摘要": "短", "金额": "九", "日期": "不是日期", "时间": "nope", "阅读": "abc"},  # 无数字 → 置空
        ], "t1")
        emits = []
        saved = write_rows_to_table(engine, "typed_params", rows, "skip",
                                    emit=lambda lv, m: emits.append((lv, m)),
                                    coltypes=coltypes)
        assert saved == 2
        # varchar 截断不置空 → 只计 4 个非法置空（金额/日期/时间/阅读 各一）
        assert any(level == "WARN" and "4" in msg for level, msg in emits)
        conn = engine.connect()
        types = {r[1]: r[2] for r in conn.execute(sa.text("PRAGMA table_info(typed_params)"))}
        assert types["摘要"].startswith("VARCHAR")
        assert types["金额"].startswith("DECIMAL")
        assert types["日期"] == "DATE" and types["时间"] == "DATETIME"
        assert types["阅读"] == "BIGINT"
        tbl = sa.Table("typed_params", sa.MetaData(), autoload_with=engine)
        sel = tbl.select().where(tbl.c.source_ref == "crawl:https://ok")
        ok = conn.execute(sel).first()
        assert ok._mapping[tbl.c.摘要] == "超长文本a"  # 7 字超长截断到前 5
        assert ok._mapping[tbl.c.金额] == _Decimal("12.35")  # 12.345 四舍五入到 2 位小数
        assert ok._mapping[tbl.c.日期] == _date(2026, 9, 6)
        assert ok._mapping[tbl.c.时间] == _dt(2026, 9, 6, 10, 0)
        assert ok._mapping[tbl.c.阅读] == 12345678901
        bad = conn.execute(tbl.select().where(tbl.c.source_ref == "crawl:https://bad")).first()
        assert bad._mapping[tbl.c.摘要] == "短"
        assert bad._mapping[tbl.c.金额] is None and bad._mapping[tbl.c.日期] is None
        assert bad._mapping[tbl.c.时间] is None and bad._mapping[tbl.c.阅读] is None  # 非法值置空、行保留
        # 原 rows（快照留存）仍是原始文本
        assert rows[1]["金额"] == "九" and rows[1]["阅读"] == "abc"

    def test_lenient_date_parsing(self, tmp_path):
        """date/datetime 列对非标准字面走宽松兜底：中文年月日 / 单数字月日 / 点斜杠分隔 / 中文时分；
        仍无法识别（月在前/前缀文本/越界）→ 置空。"""
        from datetime import date as _date, datetime as _dt

        engine = create_engine(f"sqlite:///{tmp_path}/typed_lenient.db")
        coltypes = _field_types_from({"parse": {"fields": [
            {"name": "日期", "type": "date"},
            {"name": "时间", "type": "datetime"},
        ]}})
        rows = _build_rows([
            {"ref": "crawl:https://cn", "content": "", "_url": "https://cn", "_title": "中文",
             "日期": "2026年9月6日", "时间": "2026年9月6日 10:30"},
            {"ref": "crawl:https://sep", "content": "", "_url": "https://sep", "_title": "分隔",
             "日期": "2026-9-6", "时间": "2026/09/06 10时30分"},
            {"ref": "crawl:https://dt", "content": "", "_url": "https://dt", "_title": "时间化",
             "日期": "2026年09月06日10:30:00", "时间": "2026.9.6"},
            {"ref": "crawl:https://bad", "content": "", "_url": "https://bad", "_title": "坏",
             "日期": "06/09/2026", "时间": "发布于：2026-09-06"},  # 月在前 / 前缀文本 → 不认
        ], "t1")
        emits = []
        saved = write_rows_to_table(engine, "typed_lenient", rows, "skip",
                                    emit=lambda lv, m: emits.append((lv, m)),
                                    coltypes=coltypes)
        assert saved == 4
        assert any(level == "WARN" and "2" in msg for level, msg in emits)  # 只 2 个置空
        tbl = sa.Table("typed_lenient", sa.MetaData(), autoload_with=engine)
        conn = engine.connect()
        row = conn.execute(tbl.select().where(tbl.c.source_ref == "crawl:https://cn")).first()
        assert row._mapping[tbl.c.日期] == _date(2026, 9, 6)
        assert row._mapping[tbl.c.时间] == _dt(2026, 9, 6, 10, 30)
        row = conn.execute(tbl.select().where(tbl.c.source_ref == "crawl:https://sep")).first()
        assert row._mapping[tbl.c.日期] == _date(2026, 9, 6)
        assert row._mapping[tbl.c.时间] == _dt(2026, 9, 6, 10, 30)
        row = conn.execute(tbl.select().where(tbl.c.source_ref == "crawl:https://dt")).first()
        assert row._mapping[tbl.c.日期] == _date(2026, 9, 6)  # 带时间尾随 → date 取日期
        assert row._mapping[tbl.c.时间] == _dt(2026, 9, 6)  # 纯日期 → 当天 00:00
        bad = conn.execute(tbl.select().where(tbl.c.source_ref == "crawl:https://bad")).first()
        assert bad._mapping[tbl.c.日期] is None and bad._mapping[tbl.c.时间] is None

    def test_loose_int_cleanup(self, tmp_path):
        """int/bigint 宽松清洗：千分位逗号 / ¥ / 尾随量词剥离；带倍数单位换算（万/亿/千）；
        裸小数（无单位无倍数）与带杂字前缀 → 置空。"""
        engine = create_engine(f"sqlite:///{tmp_path}/typed_ints.db")
        coltypes = _field_types_from({"parse": {"fields": [
            {"name": "阅读", "type": "int"},
            {"name": "金额", "type": "bigint"},
            {"name": "访问", "type": "int"},
        ]}})
        rows = _build_rows([
            {"ref": "crawl:https://ok1", "content": "", "_url": "https://ok1", "_title": "好1",
             "阅读": "3,200", "金额": "1.2亿元", "访问": "32件"},
            {"ref": "crawl:https://ok2", "content": "", "_url": "https://ok2", "_title": "好2",
             "阅读": "3.2万", "金额": "¥1,299元", "访问": "-5"},
            {"ref": "crawl:https://bad", "content": "", "_url": "https://bad", "_title": "坏",
             "阅读": "32.5", "金额": "abc", "访问": "约32"},  # 裸小数/字母/前缀杂字 → 置空
        ], "t1")
        emits = []
        saved = write_rows_to_table(engine, "typed_ints", rows, "skip",
                                    emit=lambda lv, m: emits.append((lv, m)),
                                    coltypes=coltypes)
        assert saved == 3
        assert any(level == "WARN" and "3" in msg for level, msg in emits)
        tbl = sa.Table("typed_ints", sa.MetaData(), autoload_with=engine)
        conn = engine.connect()
        ok1 = conn.execute(tbl.select().where(tbl.c.source_ref == "crawl:https://ok1")).first()
        assert ok1._mapping[tbl.c.阅读] == 3200          # 千分位逗号剥离
        assert ok1._mapping[tbl.c.金额] == 120000000     # 1.2亿 → 换算
        assert ok1._mapping[tbl.c.访问] == 32            # 量词「件」剥离
        ok2 = conn.execute(tbl.select().where(tbl.c.source_ref == "crawl:https://ok2")).first()
        assert ok2._mapping[tbl.c.阅读] == 32000         # 3.2万 → 换算
        assert ok2._mapping[tbl.c.金额] == 1299          # ¥ + 千分位 + 元尾缀
        assert ok2._mapping[tbl.c.访问] == -5
        bad = conn.execute(tbl.select().where(tbl.c.source_ref == "crawl:https://bad")).first()
        assert bad._mapping[tbl.c.阅读] is None
        assert bad._mapping[tbl.c.金额] is None
        assert bad._mapping[tbl.c.访问] is None
