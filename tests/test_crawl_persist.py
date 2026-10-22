"""爬虫落库接线测试 —— datasource_id 落指定库 + 自动注册 + schema 索引。"""

import asyncio
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine

from octoever.extraction.engine_persist import _ensure_crawl_landing_queryable, _save_results_to_db
from octoever.crawl.persist import (_attribute_site, _build_rows, _field_types_from, _site_index,
                                    persist_crawl_results, write_rows_to_table)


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


# ─────────────────── 落库来源列 site_name/site_domain（按行 URL 归属站点台账） ───────────────────
# 取值口径 = 每行 URL 主机名对站点台账授权域匹配（未命中留空），**不是**源上的 data_source_id ——
# 跨站装配源无归属却抓多站，源级取法会让这批整批留空。两列无 `_` 前缀 ⟹ 物化落库列 + 进快照 +
# 进导出；存量落库表由 add_missing_columns 自动补列（老行留空、不回填）。


class TestCrawlLandingSiteColumns:
    def test_subdomain_url_attributes_to_main_domain(self):
        """行落在子域 → 归属站点主域名（与命中子域无关，便于按站 group by）。"""
        sites = [(["gat.zj.gov.cn"], "浙江省公安厅", "gat.zj.gov.cn")]
        assert _attribute_site("https://gat.zj.gov.cn/art/x.html", sites) == (
            "浙江省公安厅", "gat.zj.gov.cn")
        # 授权域名含附加域时，落附加域仍归主域名
        sites = [(["zj.gov.cn", "gat.zj.gov.cn"], "浙江省公安厅", "zj.gov.cn")]
        assert _attribute_site("http://gat.zj.gov.cn/a", sites) == ("浙江省公安厅", "zj.gov.cn")

    def test_unmatched_url_leaves_both_empty(self):
        """未命中（新建源未关联站点 / 装配源跨到未建站的域 / 站点已删）→ 两列都空，不报错。"""
        sites = [(["example.com"], "示例站", "example.com")]
        assert _attribute_site("https://unknown.example.org/a", sites) == ("", "")
        assert _attribute_site("https://example.com/a", []) == ("", "")   # 台账无站点
        assert _attribute_site("", sites) == ("", "")                    # URL 缺失
        assert _attribute_site("not a url", sites) == ("", "")

    def test_most_specific_domain_wins_across_sites(self):
        """跨站取最具体命中：主域站 zj.gov.cn 与子域站 gat.zj.gov.cn 并存 → 子域站赢，不被主域吞掉。"""
        sites = [(["zj.gov.cn"], "省厅主站", "zj.gov.cn"),
                 (["gat.zj.gov.cn"], "省公安厅", "gat.zj.gov.cn")]
        assert _attribute_site("https://gat.zj.gov.cn/art/x.html", sites) == ("省公安厅", "gat.zj.gov.cn")
        assert _attribute_site("https://www.zj.gov.cn/y", sites) == ("省厅主站", "zj.gov.cn")

    def test_port_scoped_domain_still_matches(self):
        """端口源（127.0.0.1:8765）：授权条目留端口，行 URL 也带端口 → 同判（口径同 host_in_allowed）。"""
        sites = [(["127.0.0.1:8765"], "本地冒烟站", "127.0.0.1:8765")]
        assert _attribute_site("http://127.0.0.1:8765/a", sites) == ("本地冒烟站", "127.0.0.1:8765")

    def test_build_rows_carries_site_columns(self):
        sites = [(["example.com"], "示例站", "example.com")]
        rows = _build_rows([
            {"ref": "crawl:https://example.com/a", "content": "", "_url": "https://example.com/a",
             "_title": "甲"},
            {"ref": "crawl:https://other.org/b", "content": "", "_url": "https://other.org/b",
             "_title": "乙"},
        ], "t1", sites)
        assert (rows[0]["site_name"], rows[0]["site_domain"]) == ("示例站", "example.com")
        assert (rows[1]["site_name"], rows[1]["site_domain"]) == ("", "")

    def test_custom_field_named_site_name_cannot_override(self):
        """保留名：item 上平铺的同名自定义字段不得盖掉归属值（_ROW_RESERVED 拦截）。"""
        sites = [(["example.com"], "示例站", "example.com")]
        rows = _build_rows([
            {"ref": "r", "content": "", "_url": "https://example.com/a", "_title": "甲",
             "site_name": "伪造站", "site_domain": "fake.org"},
        ], "t1", sites)
        assert rows[0]["site_name"] == "示例站" and rows[0]["site_domain"] == "example.com"

    def test_site_columns_landed_and_snapshotted(self, tmp_path, monkeypatch):
        """端到端：persist_crawl_results 把两列写进落库表（建表即含列），非命中行留空。"""
        from octoever.crawl.data_source_store import get_data_source_store
        get_data_source_store().create(
            "default", {"name": "省公安厅", "domain": "gat.zj.gov.cn"}, "creator")
        engine = create_engine(f"sqlite:///{tmp_path}/site_land.db")

        def fake_connector(tid, datasource_id=None):
            return SimpleNamespace(engine=engine)

        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake_connector)
        source = {"id": "cs_site", "name": "源", "output": {"target_table": "site_land"}}
        items = [
            {"ref": "crawl:https://gat.zj.gov.cn/a", "content": "正文", "_url": "https://gat.zj.gov.cn/a",
             "_title": "甲"},
            {"ref": "crawl:https://nowhere.example.org/b", "content": "正文",
             "_url": "https://nowhere.example.org/b", "_title": "乙"},
        ]
        res = asyncio.run(persist_crawl_results("default", source, items, task_id="77"))
        assert res["saved"] == 2
        tbl = sa.Table("site_land", sa.MetaData(), autoload_with=engine)
        ok = engine.connect().execute(
            tbl.select().where(tbl.c.source_ref == "crawl:https://gat.zj.gov.cn/a")).first()
        assert ok._mapping[tbl.c.site_name] == "省公安厅"
        assert ok._mapping[tbl.c.site_domain] == "gat.zj.gov.cn"
        miss = engine.connect().execute(
            tbl.select().where(tbl.c.source_ref == "crawl:https://nowhere.example.org/b")).first()
        assert miss._mapping[tbl.c.site_name] == "" and miss._mapping[tbl.c.site_domain] == ""

    def test_site_index_from_ledger(self):
        """_site_index 读站点台账：主域名恒在授权范围首位（索引第三项 = 主域名，非命中的子域）。"""
        from octoever.crawl.data_source_store import get_data_source_store
        get_data_source_store().create(
            "default", {"name": "省厅", "domain": "zj.gov.cn",
                        "extra_domains": ["gat.zj.gov.cn"]}, "creator")
        idx = _site_index("default")
        assert len(idx) == 1
        domains, name, main = idx[0]
        assert name == "省厅" and main == "zj.gov.cn"
        assert domains[0] == "zj.gov.cn" and "gat.zj.gov.cn" in domains

    def test_site_index_degrades_to_empty_on_store_error(self, monkeypatch):
        """台账读失败 → 空索引（本批两列留空），绝不冒泡拖垮落库主体。"""
        def boom():
            raise RuntimeError("meta db down")

        monkeypatch.setattr("octoever.crawl.data_source_store.get_data_source_store", boom)
        assert _site_index("default") == []


# ────────────── 附件原件引用 → 可见列「附件文件」（v0.64） ──────────────
# `_attach` 带 `_` 前缀 → `snapshot_columns` 跳过（不物化成业务表列），故必须由 `_build_rows`
# **显式提升**成真列。列里存的是**定位符**（不是好看的包内路径）——这是承重约束：
# 合并快照（`merge_rows_by_ref` 会剥掉 `_` 前缀键）与落库表两条导出路径都只能靠这一列找回原件。


class TestBuildRowsAttachmentColumn:
    ATT = "cs_1/2026-09-12/deadbeefdeadbeef_notice.pdf"

    def _items(self, **over):
        it = {"ref": "crawl:https://a", "content": "正文", "_url": "https://a", "_title": "甲",
              "_crawled_at": "2026-09-12 10:00:00",
              "_attach": [{"path": self.ATT, "name": "notice.pdf",
                           "url": "https://oss.example.net/notice.pdf",
                           "size": 12, "sha1": "deadbeefdeadbeef"}]}
        it.update(over)
        return [it]

    def test_attach_promoted_to_visible_column(self):
        from octoever.crawl.export import ATTACH_COL
        row = _build_rows(self._items(), "t1")[0]
        assert row[ATTACH_COL] == self.ATT
        assert "_attach" not in row            # 内部键不落进行（只随整行 JSON 进快照）

    def test_column_is_real_column_but_attach_is_not(self):
        """「附件文件」是**真列**（进快照列集）；`_attach` 不是（`_` 前缀被跳过）。"""
        from octoever.crawl.export import ATTACH_COL
        from octoever.crawl.versioning import snapshot_columns
        cols = snapshot_columns(_build_rows(self._items(), "t1"))
        assert ATTACH_COL in cols and "_attach" not in cols

    def test_same_named_user_field_cannot_override(self):
        """用户自定义字段撞「附件文件」→ 提升动作在自定义字段循环**之后**，真值不被覆盖
        （引擎侧已进保留名双保险；这里是第二道）。"""
        from octoever.crawl.export import ATTACH_COL
        row = _build_rows(self._items(**{ATTACH_COL: "用户乱填"}), "t1")[0]
        assert row[ATTACH_COL] == self.ATT

    def test_no_attach_no_column(self):
        from octoever.crawl.export import ATTACH_COL
        row = _build_rows([{"ref": "crawl:https://a", "content": "正文", "_url": "https://a",
                            "_title": "甲", "_crawled_at": "x"}], "t1")[0]
        assert ATTACH_COL not in row

    def test_multiple_refs_joined_in_one_cell(self):
        from octoever.crawl.export import ATTACH_COL
        row = _build_rows(self._items(_attach=[{"path": "a/1.pdf"}, {"path": "b/2.pdf"},
                                               {"name": "缺 path 的坏项"}]), "t1")[0]
        assert row[ATTACH_COL] == "a/1.pdf; b/2.pdf"    # 坏项跳过，不让它把列写脏


# ─────────────── 写行分桶（inserted / updated / skipped） ───────────────
# 🔴 为什么不能拿返回值 `saved` 判"这一趟有没有新数据"：
#    `append` 每行都算 saved（重复也照算）；`overwrite` 命中已有行走 UPDATE 也算 saved。
#    拿它当新增数 ⇒ **高频全量源每趟都会触发下游提取**，成本随抓取频率线性上涨。
#    下游联动只认 `stats["inserted"]`。


class TestWriteRowsStats:
    def _rows(self, n: int = 2) -> list[dict]:
        return _build_rows([
            {"ref": f"crawl:https://a{i}", "content": f"正文{i}", "_url": f"https://a{i}",
             "_title": f"标{i}"}
            for i in range(n)
        ], "t1")

    def test_skip_counts_new_into_inserted_and_existing_into_skipped(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path}/stats_skip.db")
        stats: dict = {}
        saved = write_rows_to_table(engine, "s1", self._rows(), "skip", stats=stats)
        assert (saved, stats["inserted"], stats["updated"], stats["skipped"]) == (2, 2, 0, 0)
        saved2 = write_rows_to_table(engine, "s1", self._rows(), "skip", stats=stats)
        # 第二趟一行没写，但累计计数要能看出"全是既有行"
        assert (saved2, stats["inserted"], stats["updated"], stats["skipped"]) == (0, 2, 0, 2)

    def test_overwrite_counts_updates_separately_from_inserts(self, tmp_path):
        """🔴 头条判据：`overwrite` 下第二趟 `saved > 0` 但 `inserted == 0`。"""
        engine = create_engine(f"sqlite:///{tmp_path}/stats_overwrite.db")
        stats: dict = {}
        write_rows_to_table(engine, "s2", self._rows(), "overwrite", stats=stats)
        assert (stats["inserted"], stats["updated"]) == (2, 0)
        second: dict = {}
        saved = write_rows_to_table(engine, "s2", self._rows(), "overwrite", stats=second)
        assert saved == 2                      # ← 返回值说"写了 2 行"
        assert second["inserted"] == 0         # ← 实际一条新数据都没有
        assert second["updated"] == 2

    def test_append_counts_every_row_as_insert(self, tmp_path):
        engine = create_engine(f"sqlite:///{tmp_path}/stats_append.db")
        stats: dict = {}
        write_rows_to_table(engine, "s3", self._rows(), "append", stats=stats)
        write_rows_to_table(engine, "s3", self._rows(), "append", stats=stats)
        assert (stats["inserted"], stats["updated"], stats["skipped"]) == (4, 0, 0)

    def test_empty_rows_still_zero_fills_stats(self, tmp_path):
        """空产出也要有键（调用方不该面对"键不存在"与"值是 0"两种形态）。"""
        engine = create_engine(f"sqlite:///{tmp_path}/stats_empty.db")
        stats: dict = {}
        assert write_rows_to_table(engine, "s4", [], "skip", stats=stats) == 0
        assert stats == {"inserted": 0, "updated": 0, "skipped": 0}

    def test_no_stats_arg_is_unchanged(self, tmp_path):
        """不传 stats ⇒ 行为与今天逐字节一致（其它调用点零影响）。"""
        engine = create_engine(f"sqlite:///{tmp_path}/stats_none.db")
        assert write_rows_to_table(engine, "s5", self._rows(), "skip") == 2


class TestGeneratedDatabase:
    """「生成数据专用库」落库路径 —— 失败必须中止，⛔ 绝不回落业务库。"""

    def _source(self):
        return {"id": "cs_gen", "name": "源", "output": {
            "mode": "db", "target_table": "gen_land", "datasource_id": "__generated__"}}

    def _items(self):
        return [{"ref": "crawl:https://a", "content": "正文", "_url": "https://a", "_title": "甲"}]

    def test_provision_failure_aborts_and_never_falls_back(self, tmp_path, monkeypatch):
        engine = create_engine(f"sqlite:///{tmp_path}/fallback.db")
        calls = []

        def fake_connector(tid, datasource_id=None):
            calls.append(datasource_id)
            return SimpleNamespace(engine=engine)

        def boom(*a, **k):
            raise RuntimeError("无建库权限")

        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake_connector)
        monkeypatch.setattr("octoever.utils.generated_data.ensure_generated_datasource", boom)
        res = asyncio.run(persist_crawl_results("default", self._source(), self._items(),
                                                task_id="88"))
        assert "生成数据专用库创建失败" in res["error"]
        assert res["datasource_id"] == ""
        assert calls == []          # 没有打开任何写引擎 ⇒ 业务库一个字节都没写
        assert not sa.inspect(engine).has_table("gen_land")

    def test_provision_success_writes_to_generated_datasource(self, tmp_path, monkeypatch):
        engine = create_engine(f"sqlite:///{tmp_path}/gen.db")
        calls = []

        def fake_connector(tid, datasource_id=None):
            calls.append(datasource_id)
            return SimpleNamespace(engine=engine)

        monkeypatch.setattr("octoever.db.tenant_connector.get_connector", fake_connector)
        monkeypatch.setattr("octoever.utils.generated_data.ensure_generated_datasource",
                            lambda tid, emit=None: {"id": "ds_gen"})
        res = asyncio.run(persist_crawl_results("default", self._source(), self._items(),
                                                task_id="89"))
        assert res["error"] == "" and res["saved"] == 1
        assert res["datasource_id"] == "ds_gen"
        assert calls == ["ds_gen"]

    def test_empty_rows_do_not_create_database(self, monkeypatch):
        """跑一趟 0 行不值得建一个空库；但也**不能**因此回落到默认库。"""
        called = []
        monkeypatch.setattr("octoever.utils.generated_data.ensure_generated_datasource",
                            lambda *a, **k: called.append(1))
        res = asyncio.run(persist_crawl_results("default", self._source(), [], task_id="90"))
        assert called == []
        assert res["datasource_id"] == ""
        assert res["error"] == ""

    def test_blank_target_table_uses_auto_short_name(self, tmp_path, monkeypatch):
        """空表名 = 自动命名 `crawl_<源ID后6位>`（与建源/读路径同一口径，⛔ 不是源 id）。

        这条钉的是用户 2026-10-22 反馈的「清空表名还是写旧长表名」：清空后配置里就是空串，
        落库必须现算出短名，而不是沿用任何存量值。
        """
        engine = create_engine(f"sqlite:///{tmp_path}/auto_name.db")
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                            lambda tid, datasource_id=None: SimpleNamespace(engine=engine))

        async def noop_landing(*a, **k):
            return None

        monkeypatch.setattr("octoever.extraction.engine_persist._ensure_crawl_landing_queryable",
                            noop_landing)
        src = {"id": "cs_abc123def456", "name": "源",
               "output": {"mode": "db", "target_table": ""}}
        res = asyncio.run(persist_crawl_results("default", src, self._items(), task_id="91"))
        assert res["error"] == ""
        assert res["target_table"] == "crawl_def456"
        assert sa.inspect(engine).has_table("crawl_def456")
