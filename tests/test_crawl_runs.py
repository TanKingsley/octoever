"""爬虫任务表 crawl_runs 测试 —— runs_store + 立即抓取落库（persist）+ /crawl/tasks 路由。

- 存储：meta 库（conftest 临时 SQLite）crawl_runs 表；
- 落库：monkeypatch get_connector 到临时 SQLite 落库表 + _ensure_crawl_landing_queryable 空操作；
- 路由：TestClient + JWT；run 端点后台任务由 TestClient 事件循环驱动，轮询 DB 等完成。
"""

import asyncio
import json
import re
import time
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine

from octoever.crawl.persist import _inline_db_url, persist_crawl_results
from octoever.crawl.runs_store import finish_run, get_run, list_runs, start_run
from octoever.crawl.source_store import get_crawl_source_store
from octoever.crawl.versioning import cleanup_expired_versions, get_version, record_snapshot


@pytest.fixture(autouse=True)
def _seed_tenant():
    """conftest 每个测试先清空 meta 库，此处补回 default 租户行。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    session = get_meta_session()
    session.add(Tenant(tenant_id="default", name="default", database_url=""))
    session.commit()
    session.close()


def _patch_connector(monkeypatch, engine):
    monkeypatch.setattr(
        "octoever.db.tenant_connector.get_connector",
        lambda tid, datasource_id=None: SimpleNamespace(engine=engine),
    )


def _patch_landing(monkeypatch):
    from octoever.extraction import engine_persist

    async def _noop(*a, **k):
        pass

    monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", _noop)


def _approved_source(**overrides):
    """建草稿源 → 提交 → 自动检查通过 → 批准（approved + enabled）。"""
    store = get_crawl_source_store()
    item = {
        "name": "测试源", "type": "list_page",
        "seeds": ["https://example.gov.cn/list"],
        "allowed_domains": ["example.gov.cn"],
        "schedule": {"type": "manual"},
        "output": {"target_table": "crawl_landing", "datasource_id": "", "conflict_strategy": "skip"},
    }
    item.update(overrides)
    src = store.create("default", item, "tester")
    store.submit("default", src["id"])
    store.finish_check("default", src["id"], {"ok": True, "items": [], "reject_reason": ""})
    store.approve("default", src["id"], "super")
    return store.get("default", src["id"])


_FAKE_ITEMS = [
    {"ref": "crawl:https://example.gov.cn/a", "content": "内容甲", "_crawled_at": "2026-08-29 10:00:00",
     "_url": "https://example.gov.cn/a", "_title": "标题甲"},
    {"ref": "crawl:https://example.gov.cn/b", "content": "内容乙", "_crawled_at": "2026-08-29 10:00:00",
     "_url": "https://example.gov.cn/b", "_title": "标题乙"},
]


# ───────────────────────── 存储：start / finish / list / get ─────────────────────────

class TestRunsStore:
    def test_start_finish_lifecycle(self):
        rid = start_run("default", "cs_x", "源X", "manual")
        assert get_run("default", rid)["status"] == "running"
        assert get_run("default", rid)["trigger"] == "manual"
        finish_run(rid, status="success", fetched=5, produced=3,
                   target_table="t1", datasource_id="ds_d")
        r = get_run("default", rid)
        assert r["status"] == "success" and r["fetched"] == 5 and r["produced"] == 3
        assert r["target_table"] == "t1" and r["datasource_id"] == "ds_d" and r["finished_at"]

    def test_list_order_and_source_filter(self):
        r1 = start_run("default", "cs_a", "源A", "manual")
        r2 = start_run("default", "cs_b", "源B", "schedule")
        finish_run(r1, status="success", fetched=1, produced=1)
        all_r, total = list_runs("default")
        assert total == 2
        assert [x["id"] for x in all_r] == [r2, r1]  # started_at 倒序（同秒按 id 倒序）
        assert [x["id"] for x in list_runs("default", source_id="cs_a")[0]] == [r1]
        assert get_run("default", 999999) is None
        assert get_run("other", r1) is None

    def test_finish_unknown_id_noop(self):
        finish_run(999999, status="success", fetched=0, produced=0)  # 不抛

    def test_failed_urls_persist_roundtrip(self):
        """失败 URL 样本 JSON 持久化 → get_run/list_runs 读回列表；缺省为 []。"""
        rid = start_run("default", "cs_fail", "失败源", "manual")
        finish_run(rid, status="error", fetched=3, produced=0, error="X",
                   failed_urls=[{"url": "https://example.com/a", "reason": "HTTP 500"},
                                {"url": "https://example.com/b", "reason": "连接失败: TimeoutError"}])
        run = get_run("default", rid)
        assert run["failed_urls"] == [
            {"url": "https://example.com/a", "reason": "HTTP 500"},
            {"url": "https://example.com/b", "reason": "连接失败: TimeoutError"},
        ]
        # 列表端点也带出（详情用）
        lst, _ = list_runs("default")
        assert any(r["id"] == rid and r["failed_urls"] for r in lst)
        # 缺省空列表
        rid2 = start_run("default", "cs_ok", "OK源", "manual")
        finish_run(rid2, status="success", fetched=1, produced=1)
        assert get_run("default", rid2)["failed_urls"] == []

    def test_quality_flags_outcomes_roundtrip(self):
        """成功率持久化（2026-09-07）：quality_flags 携 URL 级 outcomes JSON →
        get_run/list_runs 读回解析 dict（引擎 _get 记每页 ok/4xx/5xx/error → runner 随质量落库）。"""
        rid = start_run("default", "cs_out", "成功率源", "manual")
        finish_run(rid, status="success", fetched=100, produced=80,
                   quality_flags=json.dumps(
                       {"empty": False, "outcomes": {"ok": 92, "http_4xx": 4, "http_5xx": 2, "error": 2}},
                       ensure_ascii=False))
        q = get_run("default", rid)["quality_flags"]
        assert q["outcomes"] == {"ok": 92, "http_4xx": 4, "http_5xx": 2, "error": 2}
        # 列表端点也带出（前端聚合成功率用）
        lst, _ = list_runs("default")
        row = next(r for r in lst if r["id"] == rid)
        assert row["quality_flags"]["outcomes"]["ok"] == 92


# ───────────────────────── 导出：run_rows_csv（PRD 3.4） ─────────────────────────

class TestExport:
    def _engine(self, tmp_path):
        eng = create_engine(f"sqlite:///{tmp_path}/export.db")
        with eng.begin() as conn:
            conn.execute(sa.text(
                "CREATE TABLE t_export (source_ref TEXT, title TEXT, content TEXT)"
            ))
            conn.execute(sa.text(
                "INSERT INTO t_export VALUES "
                "('crawl:https://a/b', '标题甲', '内容甲'), "
                "('crawl:https://a/c', '=cmd()危险', '=2+3')"
            ))
        return eng

    def test_csv_headers_and_cells(self, tmp_path):
        from octoever.crawl.export import run_rows_csv
        eng = self._engine(tmp_path)
        csv_text = run_rows_csv(eng, "t_export")
        lines = csv_text.split("\n")
        assert lines[0] == '"source_ref","title","content"'
        assert len(lines) == 3  # 表头 + 2 行
        # Excel 公式注入防护：= 开头单元格加单引号（SQLite 行序不保证，对整个文本断言）
        assert "'=cmd()危险" in csv_text
        assert "'=2+3" in csv_text
        assert '"内容甲"' in csv_text

    def test_csv_missing_table_returns_none(self, tmp_path):
        from octoever.crawl.export import run_rows_csv
        eng = self._engine(tmp_path)
        assert run_rows_csv(eng, "nope") is None

    def test_csv_max_rows_cap(self, tmp_path):
        from octoever.crawl.export import run_rows_csv
        eng = create_engine(f"sqlite:///{tmp_path}/cap.db")
        with eng.begin() as conn:
            conn.execute(sa.text("CREATE TABLE cap (v TEXT)"))
            for i in range(50):
                conn.execute(sa.text("INSERT INTO cap VALUES (:v)"), {"v": f"row{i}"})
        csv_text = run_rows_csv(eng, "cap", max_rows=10)
        assert len(csv_text.split("\n")) == 11  # 表头 + 10 行


class TestExportLongCells:
    """单元格守卫 + 超长自动外置。

    背景：Excel / WPS 单元格上限 32767 字，超了打开即串行错位（CSV 文件本身合法）；openpyxl
    则静默截断。故导出统一过守卫；命中超限时不再硬塞表格，改出 zip（表格 + content/*.txt）。
    """

    def test_short_rows_stay_single_file(self):
        """无超限 → 与历史行为完全一致（单文件，不打包）。"""
        from octoever.crawl.export import build_rows_export, render_rows
        rows = [{"title": "甲", "content": "短正文"}]
        data, ext = build_rows_export(rows, "csv")
        assert ext == "csv" and data == render_rows(rows, "csv")
        assert build_rows_export(rows, "xlsx")[1] == "xlsx"

    def test_illegal_chars_stripped(self):
        """控制字符剥离（保留制表/换行/回车）：xlsx 不再抛 IllegalCharacterError，CSV 也不带。"""
        from octoever.crawl.export import snapshot_row_csv, snapshot_row_xlsx
        rows = [{"content": "a\x00b\x0bc\x1fd\te\nf\rg"}]
        text = snapshot_row_csv(rows).decode("utf-8-sig")
        assert not any(ch in text for ch in ("\x00", "\x0b", "\x1f"))
        assert "abcdefg" in text.replace("\t", "").replace("\n", "").replace("\r", "")
        assert snapshot_row_xlsx(rows)[:2] == b"PK"  # 不抛异常即达标

    def test_overlong_cell_clamped_with_marker(self):
        """未走 zip 的格（守卫本身）：超长截断并标注原始长度，绝不让 Excel 挤串行。"""
        from octoever.crawl.export import CELL_LIMIT, snapshot_row_csv
        rows = [{"content": "x" * (CELL_LIMIT + 500)}]
        text = snapshot_row_csv(rows).decode("utf-8-sig")
        assert f"原始 {CELL_LIMIT + 500} 字" in text

    def test_overlong_builds_zip_with_sidecar(self):
        """超长 → zip：表格留摘要 + 侧车放完整正文（一字不丢）+ README 说明。"""
        import csv
        import io
        import zipfile

        from octoever.crawl.export import build_rows_export
        long_text = "正文" * 20000 + "\n尾"
        rows = [{"title": "短", "content": "短正文"},
                {"title": "长", "content": long_text},
                {"title": "长之后", "content": "又一条"}]
        data, ext = build_rows_export(rows, "csv")
        assert ext == "zip"
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        assert "data.csv" in names and "README.txt" in names
        side = [n for n in names if n.startswith("content/")]
        assert side == ["content/000002_content.txt"]  # 行号 = 数据行序（从 1 开始）
        assert z.read(side[0]).decode("utf-8") == long_text  # 完整正文，未截断
        # 表格仍能正常解析、行不错位；超长格降级为摘要并指向侧车
        parsed = list(csv.reader(io.StringIO(z.read("data.csv").decode("utf-8-sig"))))
        assert len(parsed) == 4
        assert parsed[2][1].startswith("正文") and "content/000002_content.txt" in parsed[2][1]
        assert len(parsed[2][1]) < 2000
        assert parsed[3][1] == "又一条"  # 长文之后的行没被挤走
        assert "32767" in z.read("README.txt").decode("utf-8")

    def test_overlong_xlsx_also_zips(self):
        """xlsx 同样装不下 → 表格里的超长列照样外置（data.xlsx + 侧车）。"""
        import io
        import zipfile

        from octoever.crawl.export import build_rows_export
        data, ext = build_rows_export([{"content": "y" * 40000}], "xlsx")
        assert ext == "zip"
        assert set(zipfile.ZipFile(io.BytesIO(data)).namelist()) == {
            "data.xlsx", "content/000001_content.txt", "README.txt"}


class TestExportAttachments:
    """附件原件随表交付（v0.64）：该轮有附件 → 导出即 zip，表格「附件文件」列 = **包内**相对路径。

    `export.py` 保持纯函数（不碰磁盘）：读盘由调用方注入的 `attach_resolver` 闭包完成，
    `None` = 未注入 = 不处理附件。落盘侧的同名读函数见 `artifacts.resolve_attachment`。
    """

    LOC = "cs_1/2026-09-12/deadbeef_notice.pdf"

    @staticmethod
    def _resolver(files):
        return lambda loc: files.get(loc)

    def test_no_resolver_is_byte_identical(self):
        """默认关 = 零行为变化：不注入解析器时，即使行里带「附件文件」值也走老路径。"""
        from octoever.crawl.export import ATTACH_COL, build_rows_export, render_rows
        rows = [{"title": "甲", "content": "短正文", ATTACH_COL: self.LOC}]
        data, ext = build_rows_export(rows, "csv")
        assert ext == "csv" and data == render_rows(rows, "csv")

    def test_attachment_builds_zip_and_rewrites_column(self):
        import csv
        import io
        import zipfile

        from octoever.crawl.export import ATTACH_COL, build_rows_export
        rows = [{"title": "甲", "content": "短", ATTACH_COL: self.LOC},
                {"title": "乙", "content": "短乙", ATTACH_COL: ""}]
        data, ext = build_rows_export(
            rows, "csv",
            attach_resolver=self._resolver({self.LOC: ("河南通知.pdf", b"%PDF-1.7 xx")}))
        assert ext == "zip"
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        assert "data.csv" in names and "README.txt" in names
        att = [n for n in names if n.startswith("attachments/")]
        assert att == ["attachments/000001_河南通知.pdf"]     # 序号 + **原文件名**（非哈希定位符）
        assert z.read(att[0]) == b"%PDF-1.7 xx"
        assert not [n for n in names if n.endswith(".zip")]   # 结构上不可能 zip 套 zip

        parsed = list(csv.reader(io.StringIO(z.read("data.csv").decode("utf-8-sig"))))
        assert parsed[0] == ["title", "content", ATTACH_COL]
        assert parsed[1][2] == att[0]        # 表里写包内路径（定位符只在库里）
        assert parsed[2][2] == ""            # 没附件的行原样不动

    def test_same_locator_twice_packs_one_member(self):
        """同一份原件被多行引用 → 只打包一份，多行指向同一成员（去重按**定位符**）。"""
        import csv
        import io
        import zipfile

        from octoever.crawl.export import ATTACH_COL, build_rows_export
        rows = [{ATTACH_COL: self.LOC}, {ATTACH_COL: self.LOC}]
        data, _ = build_rows_export(
            rows, "csv", attach_resolver=self._resolver({self.LOC: ("a.pdf", b"%PDF-1.7")}))
        z = zipfile.ZipFile(io.BytesIO(data))
        att = [n for n in z.namelist() if n.startswith("attachments/")]
        assert len(att) == 1
        parsed = list(csv.reader(io.StringIO(z.read("data.csv").decode("utf-8-sig"))))
        assert parsed[0] == [ATTACH_COL]                       # 表头
        assert parsed[1][0] == att[0] and parsed[2][0] == att[0]

    def test_missing_original_degrades_without_raising(self):
        """原件已被 TTL 清理 → 解析器返回 None：**绝不抛**，该格标注、README 记数、表格照出。"""
        import csv
        import io
        import zipfile

        from octoever.crawl.export import ATTACH_COL, build_rows_export
        rows = [{ATTACH_COL: self.LOC}, {ATTACH_COL: "cs_1/2026-09-12/gone.pdf"}]
        data, ext = build_rows_export(rows, "csv", attach_resolver=self._resolver({}))
        assert ext == "zip"
        z = zipfile.ZipFile(io.BytesIO(data))
        assert not [n for n in z.namelist() if n.startswith("attachments/")]
        parsed = list(csv.reader(io.StringIO(z.read("data.csv").decode("utf-8-sig"))))
        assert "原件已过期清理" in parsed[1][0] and "原件已过期清理" in parsed[2][0]
        assert "2 个附件原件已过保留期" in z.read("README.txt").decode("utf-8")

    def test_overlong_and_attachment_share_one_zip(self):
        """两条来源（超长正文 / 附件）合进**同一个** zip：`content/` 与 `attachments/` 并列。"""
        import csv
        import io
        import zipfile

        from octoever.crawl.export import ATTACH_COL, build_rows_export
        long_text = "正文" * 20000
        rows = [{"content": long_text, ATTACH_COL: self.LOC}]
        data, ext = build_rows_export(
            rows, "csv", attach_resolver=self._resolver({self.LOC: ("a.pdf", b"%PDF-1.7")}))
        assert ext == "zip"
        z = zipfile.ZipFile(io.BytesIO(data))
        names = z.namelist()
        assert "content/000001_content.txt" in names and "attachments/000001_a.pdf" in names
        assert not [n for n in names if n.endswith(".zip")]
        parsed = list(csv.reader(io.StringIO(z.read("data.csv").decode("utf-8-sig"))))
        assert "content/000001_content.txt" in parsed[1][0]   # 超长格指向侧车
        assert parsed[1][1] == "attachments/000001_a.pdf"     # 附件格照常指向原件


# ───────────────────────── 落库：persist_crawl_results 三策略 + 快照 ─────────────────────────

class TestResolveAttachment:
    """读侧 `artifacts.resolve_attachment`（写侧是 `engine._save_attachment`）。

    写侧按源、读侧按租户，两边都由同一个 `attach_root(tenant_id)` 派生（刻意的不对称：
    附件跨源共享，按源隔离读反而会让导出找不到）。
    """

    def _root(self, tmp_path, monkeypatch):
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_attach_dir", str(tmp_path))
        from octoever.crawl.artifacts import attach_root
        return attach_root("default")

    def test_roundtrip_strips_hash_prefix(self, tmp_path, monkeypatch):
        """哈希前缀是**承重设计**：落库列里只有一个字符串，导出得靠它还原原文件名。"""
        root = self._root(tmp_path, monkeypatch)
        (root / "cs_1/2026-09-12").mkdir(parents=True)
        (root / "cs_1/2026-09-12/0123456789abcdef_河南通知.pdf").write_bytes(b"%PDF-1.7")
        from octoever.crawl.artifacts import resolve_attachment
        assert resolve_attachment("default", "cs_1/2026-09-12/0123456789abcdef_河南通知.pdf") == \
            ("河南通知.pdf", b"%PDF-1.7")
        # 无哈希前缀（手工放进来的）→ 原名原样返回，不误剥
        (root / "cs_1/2026-09-12/裸名.pdf").write_bytes(b"%PDF-1.7")
        assert resolve_attachment("default", "cs_1/2026-09-12/裸名.pdf")[0] == "裸名.pdf"

    def test_escape_and_missing_return_none(self, tmp_path, monkeypatch):
        """路径逃逸 / 读失败一律 `None`（**绝不抛**）：TTL 清理后导出必须降级而不是 500。"""
        root = self._root(tmp_path, monkeypatch)
        root.mkdir(parents=True)
        (root.parent / "secret.pdf").write_bytes(b"secret")       # 根**外**的文件
        from octoever.crawl.artifacts import resolve_attachment
        for loc in ("", "   ", "../secret.pdf", "/etc/passwd",
                    "cs_1/../../secret.pdf", "cs_1/2026-09-12/nope.pdf"):
            assert resolve_attachment("default", loc) is None, loc


class TestPersist:
    def _landing(self, tmp_path):
        return create_engine(f"sqlite:///{tmp_path}/landing.db")

    def _run(self, tmp_path, monkeypatch, source, items):
        engine = self._landing(tmp_path)
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        result = asyncio.run(persist_crawl_results("default", source, items, task_id="42"))
        return result, engine

    def test_skip_strategy_idempotent(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "skip"})
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["rows"] == 2 and result["saved"] == 2
        assert result["target_table"] == "crawl_landing"
        assert result["snapshot_id"] is not None  # 版本快照写下
        # 再跑一次：source_ref 已存在 → 全部跳过，不重复
        result2, _ = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result2["saved"] == 0
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2

    def test_overwrite_updates_existing(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "overwrite"})
        self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        changed = [{**_FAKE_ITEMS[0], "content": "内容甲-改"}, _FAKE_ITEMS[1]]
        result, engine = self._run(tmp_path, monkeypatch, src, changed)
        assert result["saved"] == 2  # 更新已有 + 新增
        rows = dict(engine.connect().execute(
            sa.text("SELECT source_ref, content FROM crawl_landing")).fetchall())
        assert rows["crawl:https://example.gov.cn/a"] == "内容甲-改"

    def test_append_duplicates(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "append"})
        self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        n = _landing_rows(tmp_path)
        assert n == 4

    def test_no_items_no_write(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing"})
        result, _ = self._run(tmp_path, monkeypatch, src, [])
        assert result["saved"] == 0 and result["rows"] == 0

    def test_target_table_defaults_to_generated_name(self, tmp_path, monkeypatch):
        """空表名 = **未指定** ⇒ 建源时后端按「crawl_源ID后6位」自动命名并随源固定。

        （旧行为是落库时回退 `cs_<源ID>` —— 难看且不可读，已被"科学表名"取代；
         2026-10-22 再去掉类型与建源日，名字从 30 字符缩到 12。）
        """
        src = _approved_source(output={"target_table": ""})
        table = src["output"]["target_table"]
        assert re.fullmatch(r"crawl_[a-z0-9]{6}", table), table
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["target_table"] == table
        tables = engine.connect().execute(
            sa.text("SELECT name FROM sqlite_master WHERE type='table'")).scalars().all()
        assert table in tables

    def test_snapshot_carries_sanitized_config(self, tmp_path, monkeypatch):
        """版本快照落库时携带脱敏后的源配置（cookies/login 剥离，白名单外运行时键剔除）。"""
        src = _approved_source(
            output={"target_table": "crawl_landing"},
            fetch={"cookies": {"session": "SECRET"}, "login": {"username": "u", "password": "pw"},
                   "rate_per_min": 30, "timeout": 10},
        )
        result, _ = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["snapshot_id"] is not None
        ver = get_version("default", result["snapshot_id"])
        conf = ver["config"]
        assert conf["fetch"]["cookies"] == {} and conf["fetch"]["login"] == {}
        assert conf["fetch"]["rate_per_min"] == 30  # 非凭据字段保留
        assert conf["name"] == "测试源" and conf["parse"]["selector"] == ""
        # 运行时状态键不入快照
        for k in ("status", "enabled", "approved_by", "drift_state", "last_check",
                  "created_at", "updated_at", "id"):
            assert k not in conf


# ───────────────────────── content_crypt：正文压缩加密落库（v0.41） ─────────────────────────

class TestContentCryptPersist:
    """content_crypt（每源开关默认关）：接缝只在 persist_crawl_results —— db 业务表 + 版本快照
    同吃加密行（同一 storage_rows 喂两 sink）、file 分支文件产物留明文、flag off 明文回归。
    加解密同进程取同一 settings → 对称一致；断言密文处用 decrypt_text 还原验证。"""

    def _run(self, tmp_path, monkeypatch, source, items):
        engine = create_engine(f"sqlite:///{tmp_path}/cc_landing.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        result = asyncio.run(persist_crawl_results("default", source, items, task_id="42"))
        return result, engine

    def test_db_and_snapshot_encrypt_content(self, tmp_path, monkeypatch):
        """flag on：落库表 content=oc1 信封（非明文可解回）；url/结构化保持明文；快照 data 同密文。"""
        from octoever.crawl.content_crypt import decrypt_text
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "skip"},
                               content_crypt=True)
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["saved"] == 2
        rows = engine.connect().execute(
            sa.text("SELECT source_ref, content, url FROM crawl_landing")).fetchall()
        content, url = next((r[1], r[2]) for r in rows if r[0] == "crawl:https://example.gov.cn/a")
        assert content.startswith("oc1:") and content != "内容甲"
        assert decrypt_text(content) == "内容甲"
        assert url == "https://example.gov.cn/a"  # url 非密列保持明文
        # 版本快照 data 与该落库行同密文（同一 storage_rows），config 快照保留开关
        ver = get_version("default", result["snapshot_id"])
        snap = {r["source_ref"]: r["content"] for r in ver["data"]}
        assert snap["crawl:https://example.gov.cn/a"] == content
        assert ver["config"]["content_crypt"] is True

    def test_text_field_encrypted_int_plaintext(self, tmp_path, monkeypatch):
        """text 型自定义字段也压密；int 型结构化字段保持明文可 SQL 过滤。"""
        from octoever.crawl.content_crypt import decrypt_text
        items = [
            {"ref": "crawl:https://x/y", "content": "正文甲", "_url": "https://x/y", "_title": "甲",
             "detail": "长文细节甲", "views": 42},
            {"ref": "crawl:https://x/z", "content": "正文乙", "_url": "https://x/z", "_title": "乙",
             "detail": "长文细节乙", "views": 7},
        ]
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "skip"},
                               content_crypt=True)
        src["parse"] = {"fields": [  # persist 只读 parse.fields 推导列型；绕过 store 校验直改内存源
            {"name": "detail", "type": "text", "selector": "p.detail"},
            {"name": "views", "type": "int", "selector": "[data-views]"},
        ]}
        result, engine = self._run(tmp_path, monkeypatch, src, items)
        assert result["saved"] == 2
        row = engine.connect().execute(sa.text(
            "SELECT content, detail, views FROM crawl_landing WHERE source_ref='crawl:https://x/y'"
        )).one()
        assert row[0].startswith("oc1:")          # content 压密
        assert row[1].startswith("oc1:")          # text 自定义字段压密
        assert decrypt_text(row[1]) == "长文细节甲"
        assert row[2] == 42 and not isinstance(row[2], str)  # int 字段明文数值

    def test_off_plaintext_regression(self, tmp_path, monkeypatch):
        """flag 缺省关（默认）：落库表 + 快照 data 均明文正文（存量行为不回归）。"""
        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "skip"})
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        rows = dict(engine.connect().execute(
            sa.text("SELECT source_ref, content FROM crawl_landing")).fetchall())
        assert rows["crawl:https://example.gov.cn/a"] == "内容甲"
        ver = get_version("default", result["snapshot_id"])
        snap = {r["source_ref"]: r["content"] for r in ver["data"]}
        assert snap["crawl:https://example.gov.cn/a"] == "内容甲"
        assert ver["config"]["content_crypt"] is False

    def test_file_artifact_plaintext_snapshot_encrypted(self, tmp_path, monkeypatch):
        """file 模式：落盘产物（用户明文下载）用明文 rows；留存快照 data 仍压密。"""
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_export_dir", str(tmp_path))
        src = _approved_source(output={"mode": "file", "file_format": "csv"}, content_crypt=True)
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["saved"] == 0 and result["file_format"] == "csv"
        from octoever.crawl.artifacts import export_root
        files = list(export_root("default").glob("42_*.csv"))
        assert len(files) == 1
        text = files[0].read_bytes().decode("utf-8-sig")
        assert "内容甲" in text and "oc1:" not in text     # 文件产物明文
        ver = get_version("default", result["snapshot_id"])
        snap = {r["source_ref"]: r["content"] for r in ver["data"]}
        assert snap["crawl:https://example.gov.cn/a"].startswith("oc1:")  # 留存快照压密


class TestContentCryptExport:
    """content_crypt 人类读出口统一解密：落库表 CSV/行、留存快照 CSV/XLSX 出明文、不含 oc1 信封。"""

    def _engine_with_envelope(self, tmp_path):
        from octoever.crawl.content_crypt import encrypt_text
        eng = create_engine(f"sqlite:///{tmp_path}/cc_export.db")
        with eng.begin() as conn:
            conn.execute(sa.text("CREATE TABLE t_cc (source_ref TEXT, title TEXT, content TEXT)"))
            conn.execute(sa.text(
                "INSERT INTO t_cc VALUES "
                "(:r, :t, :c)"),
                {"r": "crawl:https://a/b", "t": "标题甲", "c": encrypt_text("正文内容-导出应还原")})
        return eng

    def test_run_rows_csv_and_table_rows_decrypt(self, tmp_path):
        from octoever.crawl.export import run_rows_csv, table_rows
        eng = self._engine_with_envelope(tmp_path)
        csv_text = run_rows_csv(eng, "t_cc")
        assert "正文内容-导出应还原" in csv_text
        assert "oc1:" not in csv_text
        rows = table_rows(eng, "t_cc")
        assert rows and rows[0]["content"] == "正文内容-导出应还原"
        assert rows[0]["title"] == "标题甲"  # 非密文直通

    def test_snapshot_csv_and_xlsx_decrypt(self):
        from io import BytesIO

        from octoever.crawl.content_crypt import encrypt_text
        from octoever.crawl.export import snapshot_row_csv, snapshot_row_xlsx
        rows = [{"source_ref": "crawl:https://a/b", "title": "甲",
                 "content": encrypt_text("快照正文-导出还原")}]
        csv_b = snapshot_row_csv(rows)
        assert csv_b.startswith(b"\xef\xbb\xbf")
        assert "快照正文-导出还原" in csv_b.decode("utf-8-sig")
        assert "oc1:" not in csv_b.decode("utf-8-sig")
        xlsx_b = snapshot_row_xlsx(rows)
        assert xlsx_b[:2] == b"PK"
        from openpyxl import load_workbook
        ws = load_workbook(BytesIO(xlsx_b)).active
        all_rows = list(ws.iter_rows(values_only=True))
        header, data = all_rows[0], all_rows[1]
        assert dict(zip(header, data))["content"] == "快照正文-导出还原"


# ───────────────────────── 爬虫→抽取引擎 联动开关（拆分） ─────────────────────────

class TestExtractionLinkToggle:
    """crawl_extraction_link 控制落库后的闭环接线（自动注册数据源 + schema 索引）。
    默认关=爬虫板块独立自洽，落库仅写目标库；开=接线到 extraction 的 _ensure_crawl_landing_queryable。
    """

    def _run(self, tmp_path, monkeypatch):
        src = _approved_source(output={"target_table": "crawl_landing"})
        engine = create_engine(f"sqlite:///{tmp_path}/link.db")
        _patch_connector(monkeypatch, engine)
        # 不调 _patch_landing：persist 内部懒导入会拿到 monkeypatch 后的模块属性，从而捕获真实调用
        result = asyncio.run(persist_crawl_results("default", src, _FAKE_ITEMS, task_id="42"))
        return result, engine

    def test_link_off_skips_queryable(self, tmp_path, monkeypatch):
        """默认 False → 落库成功但不触发 _ensure_crawl_landing_queryable（独立模式）。"""
        from octoever.config import settings
        from octoever.extraction import engine_persist
        calls = []

        async def recorder(*a, **k):
            calls.append(a)

        monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", recorder)
        monkeypatch.setattr(settings, "crawl_extraction_link", False)
        result, engine = self._run(tmp_path, monkeypatch)
        assert result["saved"] == 2 and result["snapshot_id"] is not None
        assert calls == []  # 不接线：数据仍落库、快照照写
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2

    def test_link_on_calls_queryable(self, tmp_path, monkeypatch):
        """True → 落库后触发接线（自动注册数据源 + schema 索引）。"""
        from octoever.config import settings
        from octoever.extraction import engine_persist
        calls = []

        async def recorder(tid, datasource_id, target_table, emit_log):
            calls.append((tid, datasource_id, target_table))

        monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", recorder)
        monkeypatch.setattr(settings, "crawl_extraction_link", True)
        result, engine = self._run(tmp_path, monkeypatch)
        assert result["saved"] == 2
        assert calls == [("default", None, "crawl_landing")]  # 接线被调用（空 datasource → None 走默认库）
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2


# ───────────────────────── 自定义连接直写（外部交付库，只写不查） ─────────────────────────

class TestInlineConnOutput:
    """output.conn 命中白名单 → persist 走内联直写：不再经 get_connector 平台数据源，
    不接 _ensure_crawl_landing_queryable（即使联动开）、run 行 datasource_id 记空。"""

    def test_inline_db_url_quoting_and_types(self):
        assert _inline_db_url({"db_type": "mysql", "host": "db.h", "port": "3306",
                               "user": "a@b", "pass": "p:q/x", "db_name": "app"}) == \
            "mysql+pymysql://a%40b:p%3Aq%2Fx@db.h:3306/app"
        assert _inline_db_url({"db_type": "postgresql", "host": "pg", "user": "u",
                               "pass": "pw", "db_name": "d"}) == "postgresql+psycopg2://u:pw@pg/d"
        assert _inline_db_url({"db_type": "sqlite", "db_name": "data/out.db"}) == "sqlite:///data/out.db"
        # 白名单外 / 非 dict / 无 db_type → None（应走平台数据源路径）
        assert _inline_db_url({"db_type": "oracle", "host": "h"}) is None
        assert _inline_db_url({"host": "h"}) is None
        assert _inline_db_url(None) is None

    def test_inline_sqlite_file_write_skips_queryable(self, tmp_path, monkeypatch):
        """conn=sqlite 文件 → 真写外部库（建表 + 行），即使联动开也不接 NL2SQL 可查性。"""
        from octoever.config import settings
        from octoever.extraction import engine_persist

        db_file = tmp_path / "ext_out.db"
        src = _approved_source(output={
            "target_table": "ext_tbl", "conflict_strategy": "skip",
            "conn": {"db_type": "sqlite", "db_name": str(db_file)},
        })
        calls = []

        async def recorder(*a, **k):
            calls.append(a)

        monkeypatch.setattr(engine_persist, "_ensure_crawl_landing_queryable", recorder)
        monkeypatch.setattr(settings, "crawl_extraction_link", True)
        # 不 _patch_connector：persist 须经 output.conn 自建引擎，而非读平台数据源
        result = asyncio.run(persist_crawl_results("default", src, _FAKE_ITEMS, task_id="42"))
        assert result["saved"] == 2
        assert result["snapshot_id"] is not None
        assert result["datasource_id"] == ""       # 外部 sink 不归属平台数据源
        assert calls == []                          # 只写不查：联动开也不接 queryable
        assert db_file.exists()
        eng = create_engine(f"sqlite:///{db_file}")
        conn = eng.connect()
        assert conn.execute(sa.text("SELECT count(*) FROM ext_tbl")).scalar() == 2
        assert conn.execute(sa.text("SELECT count(*) FROM ext_tbl WHERE source_ref='crawl:https://example.gov.cn/a'")).scalar() == 1
        conn.close()
        # 快照 config：output.conn 保留可读键、剥 pass（sqlite 本无 pass）
        ver = get_version("default", result["snapshot_id"])
        conn_snap = ver["config"]["output"]["conn"]
        assert conn_snap["db_type"] == "sqlite"
        assert "pass" not in conn_snap
        assert conn_snap["db_name"] == str(db_file)

    def test_inline_ignores_stale_datasource_and_empty_rows(self, tmp_path, monkeypatch):
        """inline 源同时带陈旧 datasource_id：路由只认 conn；空产出 run 行 datasource 记空。"""
        db_file = tmp_path / "ext_empty.db"
        src = _approved_source(output={
            "target_table": "ext_empty", "datasource_id": "ds_stale",
            "conn": {"db_type": "sqlite", "db_name": str(db_file)},
        })
        result = asyncio.run(persist_crawl_results("default", src, [], task_id="43"))
        assert result["datasource_id"] == ""       # 陈旧 datasource_id 被压空（不归属）
        assert result["target_table"] == "ext_empty"
        assert not db_file.exists()                 # 空产出不建表不写（兼容旧行为）
        # 快照里 config 仍保留 stale datasource 原值无妨（快照=当时源配置），run 行才是权威去向


def _landing_rows(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/landing.db")
    return engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()


# ───────────────────────── 配置快照 + TTL（PRD 1.3） ─────────────────────────

class TestConfigSnapshot:
    def test_record_snapshot_stores_sanitized_config(self):
        """record_snapshot 落库 config 前剥离 fetch.cookies/login，保留非凭据字段。"""
        cfg = {
            "name": "源X", "type": "list_page", "seeds": ["https://example.gov.cn/list"],
            "fetch": {"cookies": {"session": "SECRET"}, "login": {"username": "u", "password": "pw"},
                      "rate_per_min": 30},
            "parse": {"selector": ".item"},
            "schedule": {"type": "manual"},
            "status": "approved", "enabled": True, "drift_state": {"consecutive_low": 1},
            "created_at": "2026-08-29T10:00:00", "id": "cs_cfg",
        }
        vid = record_snapshot("default", "cs_cfg", "源X", "t_cfg", "", "42",
                              [{"source_ref": "a", "content": "x"}], config=cfg)
        assert vid is not None
        ver = get_version("default", vid)
        assert ver["config"]["fetch"]["cookies"] == {}
        assert ver["config"]["fetch"]["login"] == {}
        assert ver["config"]["fetch"]["rate_per_min"] == 30
        assert ver["config"]["parse"]["selector"] == ".item"
        for k in ("status", "enabled", "drift_state", "created_at", "id"):
            assert k not in ver["config"]

    def test_record_snapshot_strips_output_conn_password(self):
        """快照 config 里的 output.conn（自定义连接）剥 DB 口令，保留可读键（host/库名/用户）。"""
        cfg = {
            "name": "源X", "type": "list_page", "seeds": ["https://example.gov.cn/list"],
            "fetch": {"rate_per_min": 30},
            "output": {
                "target_table": "t_out", "conflict_strategy": "skip", "mode": "db",
                "conn": {"db_type": "mysql", "host": "db.example", "port": "3306",
                         "user": "app", "pass": "s3cret", "db_name": "warehouse"},
            },
        }
        vid = record_snapshot("default", "cs_cfg2", "源X", "t_cfg2", "", "44",
                              [{"source_ref": "a", "content": "x"}], config=cfg)
        conn_snap = get_version("default", vid)["config"]["output"]["conn"]
        assert conn_snap["db_type"] == "mysql"
        assert conn_snap["host"] == "db.example"
        assert conn_snap["user"] == "app"
        assert conn_snap["db_name"] == "warehouse"
        assert "pass" not in conn_snap

    def test_record_snapshot_default_empty_config(self):
        """不传 config → 空 dict（向后兼容旧调用）。"""
        vid = record_snapshot("default", "cs_x", "源X", "t_x", "", "43",
                              [{"source_ref": "a"}])
        assert get_version("default", vid)["config"] == {}

    def test_cleanup_expired_versions(self):
        """TTL：超期快照被删、新快照保留、别家租户不受影响；0/负值=关闭。"""
        from datetime import datetime, timedelta

        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlVersion

        now = datetime.now()
        session = get_meta_session()
        rows = [
            CrawlVersion(tenant_id="default", source_id="cs_a", source_name="旧源",
                         snapshot_at=now - timedelta(days=60), row_count=1,
                         data=[{"source_ref": "a"}]),
            CrawlVersion(tenant_id="default", source_id="cs_a", source_name="新源",
                         snapshot_at=now, row_count=1, data=[{"source_ref": "b"}]),
            CrawlVersion(tenant_id="other", source_id="cs_o", source_name="别家",
                         snapshot_at=now - timedelta(days=60), row_count=1,
                         data=[{"source_ref": "c"}]),
        ]
        session.add_all(rows)
        session.commit()
        ids = {r.tenant_id: r.id for r in rows}
        session.close()

        n = cleanup_expired_versions("default", max_age_days=30)
        assert n == 1
        assert get_version("default", ids["default"]) is not None  # 新源保留
        assert get_version("other", ids["other"]) is not None  # 别家不受影响
        # 0/负值 = 关闭清理，不删
        assert cleanup_expired_versions("default", 0) == 0
        assert cleanup_expired_versions("default", -1) == 0

    def test_cleanup_respects_source_boundary(self):
        """同租户不同 source 的旧快照均纳入清理（按 snapshot_at，不按 source）。"""
        from datetime import datetime, timedelta

        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlVersion

        now = datetime.now()
        session = get_meta_session()
        rows = [
            CrawlVersion(tenant_id="default", source_id="cs_a", source_name="A",
                         snapshot_at=now - timedelta(days=99), row_count=1,
                         data=[{"source_ref": "a"}]),
            CrawlVersion(tenant_id="default", source_id="cs_b", source_name="B",
                         snapshot_at=now - timedelta(days=99), row_count=1,
                         data=[{"source_ref": "b"}]),
        ]
        session.add_all(rows)
        session.commit()
        session.close()
        assert cleanup_expired_versions("default", max_age_days=30) == 2


# ───────────────────────── 路由：/crawl/tasks + run 端点 ─────────────────────────

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-crawlruns"


class TestRoutes:
    def _users(self):
        from octoever.auth.user_store import UserStore
        UserStore().create("runs_ed", "RunsEd@12345", "default", role="editor")
        UserStore().create("runs_vw", "RunsVw@12345", "default", role="viewer")

    def _token(self, user):
        from octoever.auth.jwt_handler import create_token
        return create_token(user, "default", "editor" if user.startswith("runs_ed") else "viewer")

    def _client(self):
        from octoever.main import app
        from fastapi.testclient import TestClient
        return TestClient(app)

    def test_tasks_list_and_detail(self, _jwt_secret):
        self._users()
        rid = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid, status="success", fetched=2, produced=2, target_table="t1")
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        lst = c.get("/api/v1/crawl/tasks", headers=h).json()
        assert lst["total"] == 1 and len(lst["items"]) == 1
        assert lst["items"][0]["id"] == rid and lst["items"][0]["status"] == "success"
        det = c.get(f"/api/v1/crawl/tasks/{rid}", headers=h)
        assert det.status_code == 200 and det.json()["target_table"] == "t1"
        assert c.get("/api/v1/crawl/tasks/999999", headers=h).status_code == 404
        assert c.get("/api/v1/crawl/tasks").status_code == 401

    def test_tasks_server_side_pagination_and_filters(self, _jwt_secret):
        """G3 服务端分页 + 过滤：{items,total} 信封、page/page_size、status/source_id/time。"""
        from datetime import datetime, timedelta
        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlRun

        self._users()
        rid_a_ok = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid_a_ok, status="success", fetched=1, produced=1, target_table="t1")
        rid_a_err = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid_a_err, status="error", fetched=2, produced=0, error="超时")
        rid_b_ok = start_run("default", "cs_b", "源B", "schedule")
        finish_run(rid_b_ok, status="success", fetched=3, produced=3, target_table="t2")

        # 把源A成功的任务回拨 2 天前，验证 time 过滤（1h/24h 应排除）
        session = get_meta_session()
        session.query(CrawlRun).filter(CrawlRun.id == rid_a_ok).update(
            {"started_at": datetime.now() - timedelta(days=2)})
        session.commit()
        session.close()

        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}

        # 分页：每页 2 条，3 条任务 → 第 1 页 2 条 + 第 2 页 1 条，total=3
        p1 = c.get("/api/v1/crawl/tasks?page=1&page_size=2", headers=h).json()
        assert p1["total"] == 3 and len(p1["items"]) == 2 and p1["page"] == 1
        p2 = c.get("/api/v1/crawl/tasks?page=2&page_size=2", headers=h).json()
        assert p2["total"] == 3 and len(p2["items"]) == 1 and p2["page"] == 2
        # 倒序：最新在前（rid_b_ok 是最后创建的）
        assert p1["items"][0]["id"] == rid_b_ok

        # 状态过滤
        err = c.get("/api/v1/crawl/tasks?status=error", headers=h).json()
        assert err["total"] == 1 and err["items"][0]["id"] == rid_a_err

        # 采集源过滤
        cs_a = c.get("/api/v1/crawl/tasks?source_id=cs_a", headers=h).json()
        assert cs_a["total"] == 2 and {r["id"] for r in cs_a["items"]} == {rid_a_ok, rid_a_err}

        # 时间过滤：回拨 2 天的任务，1h/24h 排除、7d 包含 → 验证截止点落在 24h~7d 之间
        t1h = c.get("/api/v1/crawl/tasks?time=1h", headers=h).json()
        assert t1h["total"] == 2 and {r["id"] for r in t1h["items"]} == {rid_a_err, rid_b_ok}
        t24h = c.get("/api/v1/crawl/tasks?time=24h", headers=h).json()
        assert t24h["total"] == 2
        t7d = c.get("/api/v1/crawl/tasks?time=7d", headers=h).json()
        assert t7d["total"] == 3

    def test_tasks_filtered_sums(self, _jwt_secret):
        """任务页工具栏汇总 sums：整段筛序求和、不随分页截断；状态/源/时间过滤同口径；view=runs 不带。"""
        from datetime import datetime, timedelta

        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlRun

        self._users()
        rid_a_ok = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid_a_ok, status="success", fetched=1, produced=1, target_table="t1")
        rid_a_err = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid_a_err, status="error", fetched=2, produced=0, error="超时")
        rid_b_ok = start_run("default", "cs_b", "源B", "schedule")
        finish_run(rid_b_ok, status="success", fetched=3, produced=3, target_table="t2")
        # 回拨源A成功那条 2 天前，验证 time 过滤同时作用于 sums
        session = get_meta_session()
        session.query(CrawlRun).filter(CrawlRun.id == rid_a_ok).update(
            {"started_at": datetime.now() - timedelta(days=2)})
        session.commit()
        session.close()

        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}

        # 无筛选：全部 6 页 / 4 条产出；翻页整段求和，不随页截断
        p1 = c.get("/api/v1/crawl/tasks?page=1&page_size=2", headers=h).json()
        assert p1["sums"] == {"fetched": 6, "produced": 4}
        # 状态 / 采集源过滤
        err = c.get("/api/v1/crawl/tasks?status=error", headers=h).json()
        assert err["sums"] == {"fetched": 2, "produced": 0}
        cs_a = c.get("/api/v1/crawl/tasks?source_id=cs_a", headers=h).json()
        assert cs_a["sums"] == {"fetched": 3, "produced": 1}
        # 时间过滤与列表同口径：1h 排除回拨那条 → 5 页 / 3 产出
        t1h = c.get("/api/v1/crawl/tasks?time=1h", headers=h).json()
        assert t1h["sums"] == {"fetched": 5, "produced": 3}
        # occurrences 视图只回行记录，不带 parent-row 汇总
        assert c.get("/api/v1/crawl/tasks?view=runs", headers=h).json()["sums"] is None

    def test_tasks_batch_delete(self, _jwt_secret):
        """批量删除任务历史：editor+；运行中跳过；删 crawl_runs 行并级联其留存快照/导出产物。"""
        self._users()
        # 1 条 running（start_run 即 running）+ 2 条终局 success
        rid_run = start_run("default", "cs_a", "源A", "manual")
        rid_ok1 = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid_ok1, status="success", fetched=1, produced=1, target_table="t1")
        rid_ok2 = start_run("default", "cs_b", "源B", "manual")
        finish_run(rid_ok2, status="error", fetched=0, produced=0, error="超时")
        # 其它租户行不受影响（租户隔离）
        rid_other = start_run("other_tenant", "cs_x", "别家", "manual")
        finish_run(rid_other, status="success", fetched=1, produced=1)

        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}     # editor
        hv = {"Authorization": f"Bearer {self._token('runs_vw')}"}    # viewer

        # 权限：viewer 403、无 token 401
        assert c.post("/api/v1/crawl/tasks/batch-delete",
                      json={"ids": [rid_ok1]}, headers=hv).status_code == 403
        assert c.post("/api/v1/crawl/tasks/batch-delete",
                      json={"ids": [rid_ok1]}).status_code == 401
        # 空 ids → 400
        assert c.post("/api/v1/crawl/tasks/batch-delete",
                      json={"ids": []}, headers=h).status_code == 400

        # 含 running + 两终局：终局删除、running 跳过（不整批回滚）
        j = c.post("/api/v1/crawl/tasks/batch-delete",
                   json={"ids": [rid_ok1, rid_ok2, rid_run, rid_other]}, headers=h).json()
        assert j["deleted"] == 2 and sorted(j["skipped_running"]) == [rid_run]
        assert get_run("default", rid_ok1) is None
        assert get_run("default", rid_ok2) is None
        assert get_run("default", rid_run)["status"] == "running"   # 运行中行保留
        assert get_run("other_tenant", rid_other) is not None       # 跨租户行不受影响
        _, total = list_runs("default")
        assert total == 1

    def test_tasks_batch_delete_cascades_snapshots_and_artifacts(self, tmp_path, monkeypatch):
        """删任务级联：留存快照（crawl_versions）+ 导出产物文件按 run_id 精确删除。

        边界：running 行（跳过不删）的快照/文件**不动**；无关 run 的文件不受影响；
        已落库业务表数据本就不在删除路径上（本用例不覆盖，由落库用例保证）。
        """
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_export_dir", str(tmp_path))
        from octoever.crawl.artifacts import export_root

        self._users()
        rid_a = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid_a, status="success", fetched=1, produced=1)
        rid_run = start_run("default", "cs_a", "源A", "manual")   # running → 不删

        # 快照：终局行一条 + running 行一条（task_id 即 str(run_id)，persist/runner 口径）
        vid_a = record_snapshot("default", "cs_a", "源A", "", "", str(rid_a),
                                [{"ref": "x", "content": "a"}])
        vid_run = record_snapshot("default", "cs_a", "源A", "", "", str(rid_run),
                                  [{"ref": "y", "content": "b"}])
        # 导出产物：两个 run 各一份 + 一个无关 run_id 的文件
        root = export_root("default")
        root.mkdir(parents=True, exist_ok=True)
        for name in (f"{rid_a}_20260101.csv", f"{rid_run}_20260101.csv", "999999_20260101.csv"):
            (root / name).write_bytes(b"x")

        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        j = c.post("/api/v1/crawl/tasks/batch-delete",
                   json={"ids": [rid_a, rid_run]}, headers=h).json()
        assert j["deleted"] == 1 and sorted(j["skipped_running"]) == [rid_run]
        assert j["snapshots"] == 1 and j["artifacts"] == 1
        assert get_version("default", vid_a) is None            # 终局任务的快照随行删除
        assert get_version("default", vid_run) is not None      # running 行快照保留
        assert not (root / f"{rid_a}_20260101.csv").exists()
        assert (root / f"{rid_run}_20260101.csv").exists()
        assert (root / "999999_20260101.csv").exists()          # 无关 run 不受影响

    def test_delete_snapshots_for_runs_isolates_tenant_and_bad_ids(self):
        """级联删快照按租户隔离 + 非数字 id 忽略 + 空输入零开销（不误删别家）。"""
        from octoever.crawl.versioning import delete_snapshots_for_runs

        vid_mine = record_snapshot("default", "cs_a", "源A", "", "", "77", [{"ref": "x"}])
        vid_other = record_snapshot("other_tenant", "cs_x", "别家", "", "", "77", [{"ref": "z"}])
        assert delete_snapshots_for_runs("default", ["abc", None, ""]) == 0   # 非数字 → 不动
        assert get_version("default", vid_mine) is not None
        assert delete_snapshots_for_runs("default", []) == 0
        assert delete_snapshots_for_runs("default", ["77"]) == 1             # 同 task_id 别家不动
        assert get_version("default", vid_mine) is None
        assert get_version("other_tenant", vid_other) is not None

    def test_delete_run_keeps_attachment_originals(self, tmp_path, monkeypatch):
        """**反向护栏**：删任务级联只按 run_id 精确清导出产物，**附件原件一个不动**。

        附件跨 run/跨源共享（内容哈希命名就是为了这个），按 run 归属删除会在「第二个 run 引用
        同一份」时当场崩 —— 故与原始 HTML 同口径：**只吃 TTL**。
        """
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_export_dir", str(tmp_path / "exp"))
        monkeypatch.setattr(_config.settings, "crawl_attach_dir", str(tmp_path / "att"))
        from octoever.crawl.artifacts import (attach_root, export_root, remove_run_artifacts,
                                              write_artifact_bytes)
        write_artifact_bytes("default", 42, "csv", "20260101", b"a,b\n")
        p = attach_root("default") / "cs_1/2026-09-12/deadbeefdeadbeef_notice.pdf"
        p.parent.mkdir(parents=True)
        p.write_bytes(b"%PDF-1.7")
        assert remove_run_artifacts("default", [42]) == 1
        assert not list(export_root("default").glob("42_*"))
        assert p.exists()                     # 原件留待 TTL 清理，不随任务消失

    def test_crawl_config_route(self, _jwt_secret):
        """GET /crawl/config 暴露快照 TTL 等运行配置（viewer 可读，未带 token 401）。"""
        self._users()
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        j = c.get("/api/v1/crawl/config", headers=h).json()
        assert j["snapshot_ttl_days"] == 2  # 默认（2026-10-22 由 7 降到 2，单机存储紧张）
        assert "allow_internal_targets" in j
        assert j["extraction_link"] is False  # 默认独立模式（拆分后）
        # 单轮抓取条数默认/上限（列表/站点地图表单回显与钳制用；可配置文件调整）
        assert j["fetch_limit_default"] == 2000
        assert j["fetch_limit_ceiling"] == 2000
        # 最大抓取列表页默认/上限（v0.48：list_page 表单回显与钳制用）
        assert j["list_pages_default"] == 50
        assert j["list_pages_ceiling"] == 200
        # 自定义字段保留名（v0.51）：下发前端做字段表行内红字 + 保存前拦截。
        # **单一事实源**——必须与 source_store._FIELD_RESERVED_NAMES 逐字一致（前端不维护镜像，
        # 这里断言的是「下发内容 = 后端实际拦截集」，防止只加了一边导致提示漏报）。
        from octoever.crawl.source_store import _FIELD_RESERVED_NAMES
        assert j["reserved_field_names"] == sorted(_FIELD_RESERVED_NAMES)
        # 两个最容易踩的名字（落库表本就有这些列，被丢弃时看着像配成功了）必须在
        assert {"title", "content"} <= set(j["reserved_field_names"])
        assert c.get("/api/v1/crawl/config").status_code == 401

    def test_run_endpoint_persists_task_row(self, _jwt_secret, tmp_path, monkeypatch):
        """立即抓取 → 后台任务写 crawl_runs 行（trigger=manual）+ 落库表 + 版本快照。"""
        self._users()
        engine = create_engine(f"sqlite:///{tmp_path}/run_e2e.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)

        async def _fake_run_crawl(source, **kw):
            # 注意：不能写 `kw.get("stats") or {}` —— 空 dict 为假值会新建一个临时 dict，
            # 对 stats 的写入就落不到 runner 持有的那个 stats 上了（fetched 恒 0 的经典坑）。
            stats = kw.get("stats")
            stats["fetched"] = 2
            return list(_FAKE_ITEMS)

        from octoever.crawl import engine as crawl_engine
        monkeypatch.setattr(crawl_engine, "run_crawl", _fake_run_crawl)

        src = _approved_source(output={"target_table": "crawl_landing", "conflict_strategy": "skip"})
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        r = c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "started" and body["run_id"]

        # 后台任务完成 → 轮询 DB 等任务行回写
        run = None
        for _ in range(60):
            run = get_run("default", body["run_id"])
            if run and run["status"] != "running":
                break
            time.sleep(0.05)
        assert run is not None and run["status"] == "success"
        assert run["trigger"] == "manual" and run["fetched"] == 2 and run["produced"] == 2
        assert run["target_table"] == "crawl_landing"
        # 落库表有行 + 版本快照写下（task_id 对齐 run_id 血缘）
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2
        from octoever.models.base import get_meta_session
        session = get_meta_session()
        try:
            v = session.execute(sa.text(
                "SELECT source_id, task_id, row_count FROM crawl_versions WHERE tenant_id='default'"
            )).first()
        finally:
            session.close()
        assert v is not None and v[0] == src["id"] and v[1] == str(body["run_id"]) and v[2] == 2

    def test_run_requires_approved_enabled(self, _jwt_secret):
        self._users()
        store = get_crawl_source_store()
        src = store.create("default", {"name": "草稿源", "type": "single_page",
                                       "seeds": ["https://example.gov.cn/1"],
                                       "allowed_domains": ["example.gov.cn"]}, "tester")
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        assert c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h).status_code == 400

    def test_run_409_when_running(self, _jwt_secret):
        self._users()
        src = _approved_source()
        from octoever.crawl import runner
        runner._run_state[src["id"]] = {"running": True}
        try:
            c = self._client()
            h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
            assert c.post(f"/api/v1/crawl/sources/{src['id']}/run",
                          headers=h).status_code == 409
        finally:
            runner._run_state.pop(src["id"], None)

    def test_stop_running_task_sets_cancel_event(self, _jwt_secret):
        """editor 手动终止本空间的运行中任务 → 200 stopping + cancel_event 置位。"""
        self._users()
        from octoever.crawl import runner
        rid = start_run("default", "cs_a", "源A", "manual")
        evt = asyncio.Event()
        runner._cancel_by_run_id[rid] = evt
        try:
            c = self._client()
            h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
            r = c.post(f"/api/v1/crawl/tasks/{rid}/stop", headers=h)
            assert r.status_code == 200
            assert r.json()["status"] == "stopping" and r.json()["run_id"] == rid
            assert evt.is_set()
        finally:
            runner._cancel_by_run_id.pop(rid, None)

    def test_stop_other_tenant_run_denied(self, _jwt_secret):
        """跨空间按 id 终止必须被拒：run_id 全局自增，不校验归属即可越权终止他人任务。

        `_cancel_by_run_id` 是进程内全局字典（按 run_id 建键，不含租户），故归属校验
        只能靠 DB 行 —— 本条即护栏（404 且绝不置位对方的终止信号）。"""
        self._users()
        from octoever.crawl import runner
        rid = start_run("other_space", "cs_x", "源X", "manual")
        evt = asyncio.Event()
        runner._cancel_by_run_id[rid] = evt
        try:
            c = self._client()
            h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
            r = c.post(f"/api/v1/crawl/tasks/{rid}/stop", headers=h)
            assert r.status_code == 404
            assert not evt.is_set()
        finally:
            runner._cancel_by_run_id.pop(rid, None)

    def test_stop_running_row_without_local_signal(self, _jwt_secret):
        """行是 running 但本进程无信号（多实例 / 崩溃残留）→ 409 且文案指向跨实例，
        不再误报「任务未在运行中」。"""
        self._users()
        rid = start_run("default", "cs_a", "源A", "manual")
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        r = c.post(f"/api/v1/crawl/tasks/{rid}/stop", headers=h)
        assert r.status_code == 409
        assert "其它服务实例" in r.json()["detail"]

    def test_stop_not_running_or_unknown(self, _jwt_secret):
        """已结束任务 → 409；未知任务 → 404；viewer → 403；未登录 → 401。"""
        self._users()
        rid = start_run("default", "cs_a", "源A", "manual")
        finish_run(rid, status="success", fetched=1, produced=1)
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        assert c.post(f"/api/v1/crawl/tasks/{rid}/stop", headers=h).status_code == 409
        assert c.post("/api/v1/crawl/tasks/999999/stop", headers=h).status_code == 404
        hv = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        assert c.post(f"/api/v1/crawl/tasks/{rid}/stop", headers=hv).status_code == 403
        assert c.post("/api/v1/crawl/tasks/1/stop").status_code == 401

    def test_cancelled_run_writes_cancelled_status(self, _jwt_secret, tmp_path, monkeypatch):
        """run_crawl 抛 CrawlCancelled → 任务行 status=cancelled + error=已手动终止；
        v0.50：异常携带的已抓部分 items 仍落库，produced/落库表按部分回填。"""
        self._users()
        engine = create_engine(f"sqlite:///{tmp_path}/cancel.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)

        async def _fake_run_crawl(source, **kw):
            from octoever.crawl.engine import CrawlCancelled
            stats = kw.get("stats")
            stats["fetched"] = 1
            e = CrawlCancelled()
            e.items = list(_FAKE_ITEMS)  # 终止前已抓部分挂到异常（v0.50）
            raise e

        from octoever.crawl import engine as crawl_engine
        monkeypatch.setattr(crawl_engine, "run_crawl", _fake_run_crawl)

        src = _approved_source()
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        body = c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h).json()
        assert body["status"] == "started"
        run = None
        for _ in range(60):
            run = get_run("default", body["run_id"])
            if run and run["status"] != "running":
                break
            time.sleep(0.05)
        assert run is not None and run["status"] == "cancelled"
        assert run["error"] == "已手动终止"
        assert run["fetched"] == 1          # 抓取页数保留
        assert run["produced"] == 2         # v0.50：已抓部分产出回填
        assert run["target_table"] == "crawl_landing"  # 落库表深链可用
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2                       # 终止前已抓部分已落库（任务页/工作台可见）

    def test_error_run_persists_partial_items(self, _jwt_secret, tmp_path, monkeypatch):
        """run_crawl 中途抛普通异常（带已抓 items）→ 任务行 status=error 且已抓部分照常落库（v0.50）。"""
        self._users()
        engine = create_engine(f"sqlite:///{tmp_path}/err.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)

        async def _fake_run_crawl(source, **kw):
            stats = kw.get("stats")
            stats["fetched"] = 2
            e = RuntimeError("中途网络层崩溃")
            e.items = list(_FAKE_ITEMS)  # 报错前已抓部分（run_crawl 挂到异常）
            raise e

        from octoever.crawl import engine as crawl_engine
        monkeypatch.setattr(crawl_engine, "run_crawl", _fake_run_crawl)

        src = _approved_source()
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        body = c.post(f"/api/v1/crawl/sources/{src['id']}/run", headers=h).json()
        assert body["status"] == "started"
        run = None
        for _ in range(60):
            run = get_run("default", body["run_id"])
            if run and run["status"] != "running":
                break
            time.sleep(0.05)
        assert run is not None and run["status"] == "error"
        assert "RuntimeError" in run["error"]
        assert run["fetched"] == 2
        assert run["produced"] == 2          # 已抓部分产出回填
        assert run["target_table"] == "crawl_landing"
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2                        # 报错前已抓部分已落库

    def test_export_csv_endpoint(self, _jwt_secret, tmp_path, monkeypatch):
        """任务结果导出：200 + CSV（BOM/公式注入防护）+ Content-Disposition。"""
        self._users()
        engine = create_engine(f"sqlite:///{tmp_path}/export.db")
        with engine.begin() as conn:
            conn.execute(sa.text("CREATE TABLE t_exp (source_ref TEXT, title TEXT)"))
            conn.execute(sa.text(
                "INSERT INTO t_exp VALUES ('crawl:https://a/b', '标题甲'), ('crawl:https://a/c', '=cmd()')"
            ))
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)

        rid = start_run("default", "cs_e", "导出源", "manual")
        finish_run(rid, status="success", fetched=2, produced=2,
                   target_table="t_exp", datasource_id="ds_x")
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        r = c.get(f"/api/v1/crawl/tasks/{rid}/export", headers=h)
        assert r.status_code == 200
        assert "attachment" in r.headers["content-disposition"]
        body = r.text
        assert body.startswith("﻿") or "﻿" in body or body.lstrip("﻿").startswith('"source_ref"')
        assert "'=cmd()" in body  # 公式注入防护
        assert "标题甲" in body

    def test_export_guards(self, _jwt_secret):
        """未落库 → 400；运行中 → 409；未知任务 → 404；未登录 → 401。"""
        self._users()
        rid = start_run("default", "cs_g", "守卫源", "manual")
        finish_run(rid, status="success", fetched=1, produced=1)  # 无 target_table
        rid2 = start_run("default", "cs_g", "守卫源", "manual")   # 保持 running（不 finish）
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        assert c.get(f"/api/v1/crawl/tasks/{rid}/export", headers=h).status_code == 400
        assert c.get(f"/api/v1/crawl/tasks/{rid2}/export", headers=h).status_code == 409
        assert c.get("/api/v1/crawl/tasks/999999/export", headers=h).status_code == 404
        assert c.get(f"/api/v1/crawl/tasks/{rid}/export").status_code == 401


class TestDrainInflight:
    """优雅停机排干（P2-D2）：drain_inflight_runs 等待在跑任务 / 超时取消。

    注意：task 与 drain 必须在**同一事件循环**内 —— asyncio.run 每次新建循环，
    跨循环 await 会报「Future attached to a different loop」，故 spawn 与 drain 同放一个协程。
    """

    @pytest.fixture(autouse=True)
    def _clear_inflight(self):
        """`_INFLIGHT` 与三个进程内意图结构都是模块级状态，测试前后清理防串扰。"""
        from octoever.crawl.runner import (
            _INFLIGHT,
            _cancel_by_run_id,
            _pause_intent,
            _run_state,
            _shutdown_intent,
        )

        def _cleanup():
            for t in list(_INFLIGHT):
                t.cancel()
            _INFLIGHT.clear()
            _cancel_by_run_id.clear()
            _pause_intent.clear()
            _shutdown_intent.clear()
            _run_state.clear()

        _cleanup()
        yield
        _cleanup()

    def _spawn_and_drain(self, task_fn, timeout):
        from octoever.crawl.runner import _INFLIGHT, drain_inflight_runs

        async def _main():
            task = asyncio.ensure_future(task_fn())
            _INFLIGHT.add(task)
            task.add_done_callback(_INFLIGHT.discard)
            left = await drain_inflight_runs(timeout=timeout)
            return task, left

        return asyncio.run(_main())

    def test_drains_completed_runs(self):
        """在跑任务自然结束 → drain 等其排干返回 0。"""
        task, left = self._spawn_and_drain(lambda: asyncio.sleep(0.2), timeout=10)
        assert left == 0
        assert task.done()
        assert not task.cancelled()

    def test_timeout_cancels_stuck_runs(self):
        """超时未完成 → 取消并返回剩余数（CancelledError 分支兜底由 stale 清扫）。"""
        task, left = self._spawn_and_drain(lambda: asyncio.sleep(10), timeout=0.2)
        assert left == 1
        assert task.cancelled()

    def test_empty_returns_zero(self):
        """无在跑任务 → 直接返回 0（不阻塞）。"""
        from octoever.crawl.runner import _INFLIGHT, drain_inflight_runs
        _INFLIGHT.clear()
        assert asyncio.run(drain_inflight_runs(timeout=0.1)) == 0

    # ── 🆕 2026-09-28：排干改「先协作式终止信号，超时才硬取消」────────────────

    def test_drain_signals_a_cooperative_stop_before_hard_cancelling(self):
        """🔴 排干前必须先发**协作式终止**信号 —— 在跑的采集据此走 `CrawlCancelled`
        （已抓部分落库 + 记快照），而不是被 `cancel()` 硬取消（那条路**唯一**
        不保留任何东西）。

        **实测代价**（本条的由来）：2026-09-28 一次重启让一轮 74 页的采集无痕消失
        —— 任务行只剩「服务关闭（优雅停机排干超时）」、`crawled_versions` 零行。

        变异：去掉 `drain_inflight_runs` 里那次 `_signal_shutdown_stops()` ⇒ 红。

        ⚠️ 假任务**只在收到信号之后才结束**（`evt.wait()`）⇒ 「它跑完了」这件事
        本身就证明信号到了。若写成「反正它自己会结束」，本条就看不见信号有没有发
        —— 那是空用例（收编自 `false-green-test-traps` 那条：值接上了 ≠ 这一屏会取它）。
        """
        from octoever.crawl.runner import (
            _INFLIGHT,
            _cancel_by_run_id,
            _run_state,
            drain_inflight_runs,
        )

        async def _main():
            evt = asyncio.Event()
            _cancel_by_run_id[4242] = evt
            _run_state["cs_drain_coop"] = {"running": True, "run_id": 4242}

            async def _run():
                await asyncio.wait_for(evt.wait(), timeout=3)
                return "cooperative"

            task = asyncio.ensure_future(_run())
            _INFLIGHT.add(task)
            task.add_done_callback(_INFLIGHT.discard)
            left = await drain_inflight_runs(timeout=10)
            return task, left, evt

        task, left, evt = asyncio.run(_main())
        assert evt.is_set(), "排干必须先发协作式终止信号，⛔ 不是直接硬取消"
        assert left == 0
        assert not task.cancelled(), "收到信号的 run 必须**自己收手**，不是被取消"
        assert task.result() == "cooperative"

    def test_shutdown_signal_skips_runs_without_a_live_cancel_event(self):
        """`_run_state` 里登记了、但本进程没有它的信号 ⇒ **不许登记关机意图**。

        `launch_run` 在 `create_task` 之前就写 `_run_state`，而 `_cancel_by_run_id`
        是随后写的 —— 中间有一瞬窗口。不判 `request_signal` 的返回值的话，收手分支
        会替一条**根本没收到信号**的 run 写「服务关闭（优雅停机）」：那是替别人作证，
        而且恰好把「用户点的终止」冤枉成「重启杀的」。

        变异：`_signal_shutdown_stops` 去掉 `if not await request_signal(...)` 那两行 ⇒ 红。
        """
        from octoever.crawl.runner import (
            _INFLIGHT,
            _run_state,
            _shutdown_intent,
            drain_inflight_runs,
        )

        async def _main():
            _run_state["cs_drain_nosig"] = {"running": True, "run_id": 777}
            task = asyncio.ensure_future(asyncio.sleep(0.05))
            _INFLIGHT.add(task)
            task.add_done_callback(_INFLIGHT.discard)
            return await drain_inflight_runs(timeout=5)

        assert asyncio.run(_main()) == 0
        assert 777 not in _shutdown_intent, "没发出去的信号不许登记（否则会给它写关机文案）"

    def test_cancelled_outcome_separates_the_three_intents(self):
        """🔴 收手三档的终局必须分开 —— `error` 那一列是用户查「这轮为什么没了」的
        **唯一线索**（2026-09-28 那次就是靠它反推出「是被重启杀的、不是被暂停点停的」）。

        变异：`_cancelled_outcome` 去掉 `_shutdown_intent` 那一支 ⇒ 重启杀掉的那轮
        采集被写成「已手动终止」⇒ 红。
        """
        from octoever.crawl.runner import _cancelled_outcome, _pause_intent, _shutdown_intent

        assert _cancelled_outcome(1) == ("cancelled", "已手动终止")
        _pause_intent.add(2)
        assert _cancelled_outcome(2) == ("paused", "已暂停，可继续")
        _shutdown_intent.add(3)
        assert _cancelled_outcome(3) == ("cancelled", "服务关闭（优雅停机）")


class TestRunProgress:
    """🆕 2026-09-28：进程内实时进度（`_push_run_progress` 写 ↔ `get_run_progress` 读）。

    智能调度那条「等待采集完成」的百分比进度条就架在这对函数上，而这条链**此前没有任何
    用例**（`on_progress` 从被加进来那天起就只被 `runner` 接着、从没被断言过）。
    这不是"顺手补个测试"：本次要加的两个键一旦在**写点**漏掉，界面会静默退回不定条 ——
    那看起来和「采集还在枚举」一模一样，谁也不会发现。
    """

    @pytest.fixture(autouse=True)
    def _clean(self):
        from octoever.crawl.runner import _run_state
        _run_state.clear()
        yield
        _run_state.clear()

    def test_the_writer_and_the_reader_agree_on_the_keys(self):
        """🔴 **写点与读点的键名必须成对**（AGENTS 那条「值接上了 ≠ 这一屏会去取它」）。

        ⚠️ 这里**用真的写函数和真的读函数**，⛔ 不是往 `_run_state` 里塞一个手写的 dict ——
        手写 dict 的用例对"写点漏了一个键"是**完全透明**的，而那正是本条要守的坏法。
        """
        from octoever.crawl.runner import _push_run_progress, _run_state, get_run_progress

        _run_state["cs_rp"] = {"run_id": 55, "running": True}
        asyncio.run(_push_run_progress("cs_rp", {
            "fetched": 9, "produced": 2, "detail_total": 74, "detail_started": 33}))

        assert get_run_progress(55) == {"fetched": 9, "produced": 2,
                                        "detail_total": 74, "detail_started": 33}, (
            "写进 `_run_state` 的键与 `get_run_progress` 读出的键对不上 —— "
            "界面上那条百分比会静默退回不定条（与「还在枚举」同形，看不出来）")

    def test_an_entry_from_before_this_batch_reports_zero_not_missing(self):
        """🔴 存量条目（没有那两个键）⇒ 读出 **0**，且**两个键都在**。

        `_run_state` 是**进程内**的：一个跑着旧代码时启动的 run、或任何先于本次改动
        写进去的条目，字段就是缺的。⛔ 不能让它 `KeyError`，也⛔ 不能让它「缺键」——
        下游 `_with_await_progress` 是靠**"键在不在"**区分「还没有分母」与「拿不到实况」的。
        """
        from octoever.crawl.runner import _run_state, get_run_progress

        _run_state["cs_old"] = {"run_id": 56, "running": True, "fetched": 1, "produced": 0}
        p = get_run_progress(56)

        assert p is not None and p["detail_total"] == 0 and p["detail_started"] == 0, (
            f"存量条目读出 {p!r} —— 缺键会让界面把「还没有分母」误判成「拿不到实况」")

    def test_a_run_that_is_not_running_here_is_none(self):
        """采集已收尾 / 这条 run 由**另一个副本**在跑 ⇒ `None`（⛔ 不是 0%）。

        `None` 在下游是「**本地不知道**」，界面如实退回不定条。回落成 `0/0` 会让
        `_with_await_progress` 把它算成「有分母且是 0」—— 那是另一档文案。
        """
        from octoever.crawl.runner import _run_state, get_run_progress

        _run_state["cs_done"] = {"run_id": 57, "running": False,
                                 "detail_total": 74, "detail_started": 74}
        assert get_run_progress(57) is None
        assert get_run_progress(9999) is None


# ───────────────────────── 投放可选化：mode 门控 + 文件产物 + 跑后推送 ─────────────────────────

class TestPersistOutputMode:
    """persist_crawl_results 按 output.mode 分派：db（原行为）/ none（不碰库）/ file（+落盘）。"""

    def _run(self, tmp_path, monkeypatch, source, items, task_id="42"):
        engine = create_engine(f"sqlite:///{tmp_path}/mode.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        result = asyncio.run(persist_crawl_results("default", source, items, task_id=task_id))
        return result, engine

    def test_mode_defaults_to_db_when_missing(self, tmp_path, monkeypatch):
        """output 缺 mode / 非法 → 回退 db（兼容铁律：旧 API/存量源零扰动）。"""
        from octoever.crawl.source_store import _normalize_output
        assert _normalize_output({"target_table": "t1", "conflict_strategy": "skip"})["mode"] == "db"
        assert _normalize_output({"mode": "bogus"})["mode"] == "db"
        assert _normalize_output({"mode": "file", "file_format": "xlsx"})["file_format"] == "xlsx"
        assert _normalize_output({"mode": "file", "file_format": "pdf"})["file_format"] == ""  # 非白名单置空
        assert _normalize_output({"mode": "none", "file_format": "csv"})["file_format"] == ""  # 非 file 无 file_format
        # persist 读方兜底：无 mode 的裸源照常落 db
        src = {"id": "cs_raw", "name": "裸源", "output": {"target_table": "crawl_landing"}}
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["saved"] == 2 and result["target_table"] == "crawl_landing"
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_landing")).scalar()
        assert n == 2

    def test_none_mode_no_db_but_snapshot_retained(self, tmp_path, monkeypatch):
        """none：不碰业务库（saved=0、target_table=""），留存空表快照。"""
        src = _approved_source(output={"mode": "none", "target_table": ""})
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["saved"] == 0 and result["target_table"] == ""
        assert result["rows"] == 2 and result["snapshot_id"] is not None
        tables = engine.connect().execute(
            sa.text("SELECT name FROM sqlite_master WHERE type='table'")).scalars().all()
        assert "crawl_landing" not in tables  # 完全未落业务库
        ver = get_version("default", result["snapshot_id"])
        assert ver["target_table"] == "" and ver["task_id"] == "42"
        assert ver["data"][0]["source_ref"] == _FAKE_ITEMS[0]["ref"]

    def test_file_mode_writes_artifact(self, tmp_path, monkeypatch):
        """file：不落库 + 落盘 csv 产物（带 BOM），留存快照照记。"""
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_export_dir", str(tmp_path))
        src = _approved_source(output={"mode": "file", "file_format": "csv"})
        result, engine = self._run(tmp_path, monkeypatch, src, _FAKE_ITEMS)
        assert result["saved"] == 0 and result["target_table"] == ""
        assert result["file_format"] == "csv"
        from octoever.crawl.artifacts import export_root
        files = list(export_root("default").glob("42_*.csv"))
        assert len(files) == 1
        text = files[0].read_bytes().decode("utf-8-sig")
        assert text.startswith('"source_ref"')  # BOM 已剥离后是表头
        assert "标题甲" in text
        # 留存快照仍在（空表）
        assert result["snapshot_id"] is not None
        assert get_version("default", result["snapshot_id"])["target_table"] == ""

    def test_file_mode_with_attachment_produces_zip(self, tmp_path, monkeypatch):
        """有附件原件 → 产物自动改出 zip（表格 + attachments/ + README），表格列写**包内路径**。

        产物文件名仍是 `{run_id}_{day}.{ext}` —— ext 随渲染结果走（zip），下载侧已回退 zip。
        """
        import io
        import zipfile

        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_export_dir", str(tmp_path / "exp"))
        monkeypatch.setattr(_config.settings, "crawl_attach_dir", str(tmp_path / "att"))
        from octoever.crawl.artifacts import attach_root, export_root
        loc = "cs_1/2026-09-12/deadbeefdeadbeef_notice.pdf"
        p = attach_root("default") / loc
        p.parent.mkdir(parents=True)
        p.write_bytes(b"%PDF-1.7 body")

        items = [dict(_FAKE_ITEMS[0], _attach=[{"path": loc, "name": "notice.pdf",
                                                "url": "https://oss.example.net/notice.pdf",
                                                "size": 13, "sha1": "deadbeefdeadbeef"}])]
        src = _approved_source(output={"mode": "file", "file_format": "csv"})
        result, _engine = self._run(tmp_path, monkeypatch, src, items)
        assert result["saved"] == 0 and result["file_format"] == "csv"   # 配置口径不变

        files = list(export_root("default").glob("42_*.zip"))
        assert len(files) == 1                       # 产物扩展名随渲染结果，不再是 .csv
        z = zipfile.ZipFile(io.BytesIO(files[0].read_bytes()))
        names = z.namelist()
        assert "data.csv" in names and "README.txt" in names
        assert z.read("attachments/000001_notice.pdf") == b"%PDF-1.7 body"   # 哈希前缀已剥
        text = z.read("data.csv").decode("utf-8-sig")
        assert "attachments/000001_notice.pdf" in text
        assert loc not in text                       # 表里是包内路径，不是磁盘定位符

    def test_file_mode_attachment_missing_still_writes_zip(self, tmp_path, monkeypatch):
        """原件已被 TTL 清理（或路径越界）→ 表格照出、该格标注，**绝不失败**。"""
        import io
        import zipfile

        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_export_dir", str(tmp_path / "exp"))
        monkeypatch.setattr(_config.settings, "crawl_attach_dir", str(tmp_path / "att"))
        from octoever.crawl.artifacts import export_root
        items = [dict(_FAKE_ITEMS[0], _attach=[{"path": "cs_1/2026-09-12/gone.pdf"}])]
        src = _approved_source(output={"mode": "file", "file_format": "csv"})
        result, _engine = self._run(tmp_path, monkeypatch, src, items)
        assert result["error"] == ""
        z = zipfile.ZipFile(io.BytesIO(next(iter(export_root("default").glob("42_*.zip"))).read_bytes()))
        assert not [n for n in z.namelist() if n.startswith("attachments/")]
        assert "原件已过期清理" in z.read("data.csv").decode("utf-8-sig")

    def test_none_mode_empty_items_no_snapshot(self, tmp_path, monkeypatch):
        src = _approved_source(output={"mode": "none"})
        result, engine = self._run(tmp_path, monkeypatch, src, [])
        assert result["rows"] == 0 and result["snapshot_id"] is None
        assert result["target_table"] == ""

    def test_csv_xlsx_builders(self, tmp_path):
        """留存快照行 → CSV/XLSX：BOM/公式注入防护/`_` 内部键不导出/落库表 xlsx。"""
        from octoever.crawl.export import render_rows, snapshot_row_xlsx, table_rows
        rows = [
            {"source_ref": "crawl:https://a/b", "url": "https://a/b", "title": "甲",
             "content": "=危险", "task_id": "42", "created_at": "2026-09-02T00:00:00", "_crawled_at": "x"},
        ]
        csv_b = render_rows(rows, "csv")
        assert csv_b.startswith(b"\xef\xbb\xbf")
        text = csv_b.decode("utf-8-sig")
        assert "'=危险" in text
        assert "_crawled_at" not in text  # `_` 前缀内部键不导出
        xlsx_b = render_rows(rows, "xlsx")
        assert xlsx_b[:2] == b"PK"  # openpyxl zip 头
        # 落库表 xlsx 路径（table_rows → snapshot_row_xlsx）
        eng = create_engine(f"sqlite:///{tmp_path}/tb.db")
        with eng.begin() as conn:
            conn.execute(sa.text("CREATE TABLE t (source_ref TEXT, title TEXT)"))
            conn.execute(sa.text("INSERT INTO t VALUES ('crawl:https://a/b', '标题甲')"))
        rws = table_rows(eng, "t")
        assert rws and rws[0]["title"] == "标题甲"
        assert snapshot_row_xlsx(rws)[:2] == b"PK"


class TestDelivery(TestRoutes):
    """跑后推送落库 + 留存导出 + delivery 元数据（投放可选化，route 层）。"""

    def _retained_run(self, tmp_path, monkeypatch, items=_FAKE_ITEMS):
        """建一条成功但未落库的 run + 留存快照（等价 mode=none 跑完）。"""
        engine = create_engine(f"sqlite:///{tmp_path}/deliver.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        src = _approved_source(output={"mode": "none"})
        rid = start_run("default", src["id"], src["name"], "manual")
        result = asyncio.run(persist_crawl_results("default", src, items, task_id=str(rid)))
        finish_run(rid, status="success", fetched=2, produced=len(items),
                   target_table="", datasource_id="")
        assert result["snapshot_id"] is not None
        return rid, src, engine

    def test_delivery_meta_and_deliver_db_end_to_end(self, tmp_path, monkeypatch):
        self._users()
        rid, src, engine = self._retained_run(tmp_path, monkeypatch)
        c = self._client()
        hv = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        he = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        meta = c.get(f"/api/v1/crawl/tasks/{rid}/delivery", headers=hv).json()
        assert meta["landed"] is False and meta["target_table"] == ""
        assert meta["retained"] and meta["retained"]["row_count"] == 2
        assert meta["mode"] == "none"  # 从留存快照的源配置读
        r = c.post(f"/api/v1/crawl/tasks/{rid}/deliver/db",
                   json={"target_table": "crawl_deliver", "conflict_strategy": "skip"}, headers=he)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["saved"] == 2 and body["target_table"] == "crawl_deliver"
        run = get_run("default", rid)
        assert run["target_table"] == "crawl_deliver"  # run 行回填
        n = engine.connect().execute(sa.text("SELECT count(*) FROM crawl_deliver")).scalar()
        assert n == 2  # 推送的落库表有行
        from octoever.crawl.versioning import latest_snapshot_for_task
        snap = latest_snapshot_for_task("default", str(rid))
        assert snap["target_table"] == "crawl_deliver"  # 具体投放快照已记（供 restore/as-of）
        meta2 = c.get(f"/api/v1/crawl/tasks/{rid}/delivery", headers=hv).json()
        assert meta2["landed"] is True and meta2["target_table"] == "crawl_deliver"

    def test_retained_missing_reason_is_not_a_guess(self, tmp_path, monkeypatch):
        """无留存快照时，原因由后端按事实下发（`retained_missing`）。

        原先前端写死一句「（可能产出为空）」—— 产出 144 行而快照写失败时那句猜的正好是反的
        （run 210：正文 148MB 撞穿 MySQL max_allowed_packet，`record_snapshot` 把异常降级成
        WARNING 不冒泡，于是 run 行看着成功、界面只说「可能产出为空」）。

        🔴 第三档改过一次（本批）：原先只提「正文过大」一条原因 + 无条件说「日志里有 WARNING」
        + 一律建议「可重跑本任务」。三处在老 run 上都会指错：TTL 清理那条路**没有 WARNING**、
        已落库时重跑只是白花配额 ⇒ 见 ③a/③b/③c 三条。（该函数由 `delivery` 与快照端点
        **共用**，所以两处的断言也都要跟上：见 `test_快照端点...`。）
        """
        self._users()
        c = self._client()
        hv = {"Authorization": f"Bearer {self._token('runs_vw')}"}

        # ① 有留存快照 → 无「缺失原因」（空串 = 正常）
        rid, _src, _eng = self._retained_run(tmp_path, monkeypatch)
        assert c.get(f"/api/v1/crawl/tasks/{rid}/delivery", headers=hv).json()["retained_missing"] == ""

        # ② 产出 0 且无快照 → 如实说「没有可留存的行」
        rid0 = start_run("default", "cs_z", "空源", "manual")
        finish_run(rid0, status="empty", fetched=1, produced=0)
        r0 = c.get(f"/api/v1/crawl/tasks/{rid0}/delivery", headers=hv).json()
        assert r0["retained"] is None
        assert "产出 0 行" in r0["retained_missing"]

        # ③ 有产出却查不到快照 → 点破是**快照没留下来**，并把行数报出来（不是「可能产出为空」）
        rid1 = start_run("default", "cs_y", "大源", "manual")
        finish_run(rid1, status="success", fetched=3, produced=144)
        r1 = c.get(f"/api/v1/crawl/tasks/{rid1}/delivery", headers=hv).json()
        assert r1["retained"] is None and r1["produced"] == 144
        assert "144" in r1["retained_missing"]
        assert "留存快照查不到" in r1["retained_missing"]
        assert "产出为空" not in r1["retained_missing"]

        # ③a 第三档**两个候选原因都要给**，⛔ 不许只留「正文过大」一条：
        #     快照 TTL 默认 7 天、`cleanup_expired_versions` 删得**无痕**（只在 INFO 留一行），
        #     老 run 上真实原因常是这一条 ⇒ 只说写失败 = 把人指向一个**不存在的 WARNING**。
        assert "max_allowed_packet" in r1["retained_missing"], r1["retained_missing"]
        assert "保留期" in r1["retained_missing"] and "7 天" in r1["retained_missing"], \
            r1["retained_missing"]
        assert "删得无痕、不留 WARNING" in r1["retained_missing"], \
            "过期那条路没有 WARNING —— 这半句就是用来挡住「日志里有 WARNING」被当成无条件成立的"

        # ③b 未落库 ⇒ 可以重跑（那是拿到数据的唯一路子）
        assert "可以重跑本任务" in r1["retained_missing"], r1["retained_missing"]
        assert "sql_query" not in r1["retained_missing"], "未落库时不该指向查表"

        # ③c 🔴 已落库 ⇒ ⛔ 不许再提「重跑」，要指向 `sql_query`：
        #     重跑只是再花一次**不可撤销**的配额，而内容本来就在表里。
        rid1b = start_run("default", "cs_y2", "大源已落库", "manual")
        finish_run(rid1b, status="success", fetched=3, produced=144,
                   target_table="crawl_news")
        r1b = c.get(f"/api/v1/crawl/tasks/{rid1b}/delivery", headers=hv).json()
        assert r1b["retained"] is None and r1b["landed"] is True
        assert "已落库" in r1b["retained_missing"] and "crawl_news" in r1b["retained_missing"], \
            r1b["retained_missing"]
        assert "sql_query" in r1b["retained_missing"], r1b["retained_missing"]
        assert "⛔ 不要为此重跑本任务" in r1b["retained_missing"], \
            f"已落库却仍建议重跑：{r1b['retained_missing']}"

        # ④ 还在跑 → 快照本来就还没写，不能说成失败
        rid2 = start_run("default", "cs_w", "在跑源", "manual")   # 保持 running
        r2 = c.get(f"/api/v1/crawl/tasks/{rid2}/delivery", headers=hv).json()
        assert "运行中" in r2["retained_missing"]

    def test_deliver_guards(self, tmp_path, monkeypatch):
        """404 未知 / 409 运行中 / 400 已落库 / 400 无留存 / 400 ds 不存在 / viewer 403。"""
        self._users()
        c = self._client()
        he = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        hv = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        assert c.post("/api/v1/crawl/tasks/999999/deliver/db", json={}, headers=he).status_code == 404
        rid_run = start_run("default", "cs_g", "守卫源", "manual")  # 保持 running
        assert c.post(f"/api/v1/crawl/tasks/{rid_run}/deliver/db", json={}, headers=he).status_code == 409
        finish_run(rid_run, status="success", fetched=0, produced=0, target_table="t_x")
        assert c.post(f"/api/v1/crawl/tasks/{rid_run}/deliver/db", json={}, headers=he).status_code == 400  # 已落库
        rid_no = start_run("default", "cs_g", "守卫源", "manual")
        finish_run(rid_no, status="success", fetched=0, produced=0)  # 未落库且无留存
        assert c.post(f"/api/v1/crawl/tasks/{rid_no}/deliver/db", json={}, headers=he).status_code == 400
        rid_ok, src, engine = self._retained_run(tmp_path, monkeypatch)
        assert c.post(f"/api/v1/crawl/tasks/{rid_ok}/deliver/db", json={}, headers=hv).status_code == 403  # viewer
        assert c.post(f"/api/v1/crawl/tasks/{rid_ok}/deliver/db",
                      json={"datasource_id": "ds_nope"}, headers=he).status_code == 400  # ds 不存在

    def test_deliver_to_generated_database(self, tmp_path, monkeypatch):
        """手动推送支持「生成数据专用库」哨兵：建库后可写，run 行记**真实**数据源 id（⛔ 不记哨兵）。"""
        self._users()
        rid, _src, engine = self._retained_run(tmp_path, monkeypatch)
        monkeypatch.setattr("octoever.utils.generated_data.ensure_generated_datasource",
                            lambda tid, emit=None: {"id": "ds_gen"})
        c = self._client()
        he = {"Authorization": f"Bearer {self._token('runs_ed')}"}
        r = c.post(f"/api/v1/crawl/tasks/{rid}/deliver/db",
                   json={"datasource_id": "__generated__", "target_table": "gen_deliver"},
                   headers=he)
        assert r.status_code == 200, r.text
        assert r.json()["saved"] == 2
        run = get_run("default", rid)
        assert run["target_table"] == "gen_deliver"
        assert run["datasource_id"] == "ds_gen"
        assert engine.connect().execute(
            sa.text("SELECT count(*) FROM gen_deliver")).scalar() == 2

    def test_export_from_retention(self, tmp_path, monkeypatch):
        """未落库但留存的 run：export csv/xlsx 200（从快照生成）；无留存仍 400。"""
        self._users()
        rid, src, engine = self._retained_run(tmp_path, monkeypatch)
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        rc = c.get(f"/api/v1/crawl/tasks/{rid}/export?format=csv", headers=h)
        assert rc.status_code == 200
        assert '"source_ref"' in rc.text and "标题甲" in rc.text
        rx = c.get(f"/api/v1/crawl/tasks/{rid}/export?format=xlsx", headers=h)
        assert rx.status_code == 200 and rx.content[:2] == b"PK"
        assert "spreadsheet" in rx.headers["content-type"]
        rid_no = start_run("default", "cs_g", "守卫源", "manual")
        finish_run(rid_no, status="success", fetched=0, produced=0)
        assert c.get(f"/api/v1/crawl/tasks/{rid_no}/export", headers=h).status_code == 400

    def test_file_run_export_and_artifact_status(self, tmp_path, monkeypatch):
        """file 模式 run：delivery 元数据给出 artifact 状态；export 从留存行重建（同内容）。

        导出不再「artifact 命中先取现成文件」（产物按旧口径生成，回吐会把挤串行/被静默截断的
        文件原样发给用户），故这条只保证两条路的内容一致。
        """
        import octoever.config as _config
        monkeypatch.setattr(_config.settings, "crawl_export_dir", str(tmp_path))
        self._users()
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        engine = create_engine(f"sqlite:///{tmp_path}/file_export.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        src = _approved_source(output={"mode": "file", "file_format": "csv"})
        rid = start_run("default", src["id"], src["name"], "manual")
        asyncio.run(persist_crawl_results("default", src, _FAKE_ITEMS, task_id=str(rid)))
        finish_run(rid, status="success", fetched=2, produced=2)
        meta = c.get(f"/api/v1/crawl/tasks/{rid}/delivery", headers=h).json()
        assert meta["mode"] == "file" and meta["artifact"] is not None and meta["artifact"]["exists"]
        rc = c.get(f"/api/v1/crawl/tasks/{rid}/export?format=csv", headers=h)
        assert rc.status_code == 200 and "标题甲" in rc.text

    def test_export_overlong_content_returns_zip(self, tmp_path, monkeypatch):
        """结果含超长正文 → 导出改出 zip：Content-Type/文件名/侧车完整正文都对得上。"""
        import io
        import zipfile

        self._users()
        long_text = "长正文" * 12000  # 36000 > 32767
        engine = create_engine(f"sqlite:///{tmp_path}/export_long.db")
        with engine.begin() as conn:
            conn.execute(sa.text("CREATE TABLE t_long (source_ref TEXT, title TEXT, content TEXT)"))
            conn.execute(sa.text("INSERT INTO t_long VALUES (:r, :t, :c)"),
                         {"r": "crawl:https://a/b", "t": "甲", "c": long_text})
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        rid = start_run("default", "cs_long", "长文源", "manual")
        finish_run(rid, status="success", fetched=1, produced=1,
                   target_table="t_long", datasource_id="ds_x")
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        r = c.get(f"/api/v1/crawl/tasks/{rid}/export", headers=h)
        assert r.status_code == 200
        assert r.headers["content-type"] == "application/zip"
        assert r.headers["content-disposition"].endswith(f"filename=task_{rid}_t_long.zip")
        z = zipfile.ZipFile(io.BytesIO(r.content))
        assert z.read("content/000001_content.txt").decode("utf-8") == long_text


class TestVersioningDelivery:
    """latest_snapshot_for_task 排序/租户隔离 + 空表快照 restore 守卫。"""

    def test_latest_snapshot_for_task_order_and_tenant(self):
        from datetime import datetime, timedelta

        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlVersion
        now = datetime.now()
        session = get_meta_session()
        session.add_all([
            CrawlVersion(tenant_id="default", source_id="cs_a", source_name="A", target_table="",
                         task_id="42", snapshot_at=now - timedelta(seconds=5), row_count=1,
                         data=[{"source_ref": "a"}]),
            CrawlVersion(tenant_id="default", source_id="cs_a", source_name="A", target_table="t_push",
                         task_id="42", snapshot_at=now, row_count=1,
                         data=[{"source_ref": "a"}]),
            CrawlVersion(tenant_id="other", source_id="cs_a", source_name="A", target_table="",
                         task_id="42", snapshot_at=now, row_count=1,
                         data=[{"source_ref": "o"}]),
        ])
        session.commit()
        session.close()
        from octoever.crawl.versioning import latest_snapshot_for_task
        snap = latest_snapshot_for_task("default", "42")
        assert snap["target_table"] == "t_push"  # 最新优先（具体投放快照盖过留存）
        assert latest_snapshot_for_task("other", "42") is not None  # 租户隔离不串
        assert latest_snapshot_for_task("default", "999") is None

    def test_restore_guard_empty_target_snapshot(self):
        """空 target_table 的留存快照 restore → ValueError（提示先推送落库）。"""
        from octoever.crawl.versioning import record_snapshot, restore_version
        vid = record_snapshot("default", "cs_a", "A", "", "", "42",
                              [{"source_ref": "a", "content": "x"}])
        assert vid is not None
        with pytest.raises(ValueError):
            restore_version("default", vid)


# ───────────────────────── run 级租约（v0.41.1 崩溃恢复改分钟级）─────────────────────────

class TestRunLeaseTakeover:
    """run 级持锁（_RunLease）：launch 拿锁 → 整轮执行持有 → _execute_run finally 释放。

    崩溃残留（DB running 行、无活持有者）→ launch 拿锁成功即知必属崩溃进程 → **无条件接管**，
    不再等 crawl_stale_run_hours（默认 24h）超窗；活实例持锁 → 抢锁失败 RuntimeError（比 age
    启发更强）；正常收尾释放锁 → 同源可立即再启动（防 release 泄漏卡死源）。
    """

    @staticmethod
    def _fake_engine(monkeypatch, fetched=1):
        """引擎换假实现：立即完成、零产出 → 不触碰业务库/landing（空产出 persist 短路）。

        零产出 → 终局状态由 _resolve_status 判为 **empty**（v0.52 起；旧口径是无条件 success）。
        本类用例只关心「锁接管 / 释放」，故断言统一用 empty 表示「正常收尾、非 error」。
        """
        import octoever.crawl.engine as crawl_engine

        async def _fake(source, **kw):
            kw.get("stats")["fetched"] = fetched
            return []

        monkeypatch.setattr(crawl_engine, "run_crawl", _fake)

    async def _wait_terminal(self, run_id):
        for _ in range(100):
            r = get_run("default", run_id)
            if r and r["status"] != "running":
                return r
            await asyncio.sleep(0.02)
        raise AssertionError(f"run_id={run_id} 未在超时内收尾")

    def test_manual_crash_residue_reclaimed_immediately(self, monkeypatch):
        """普通行崩溃残留（近期 running、无活持有者）→ launch_run 拿锁即接管，不再等 age 超窗。"""
        from octoever.crawl import runner
        src = _approved_source()
        sid = src["id"]
        crashed = start_run("default", sid, src["name"], "manual")  # 崩溃残留：running 永不 finish
        self._fake_engine(monkeypatch)
        out: dict = {}

        async def _main():
            res = await runner.launch_run(src, "default", trigger="manual")
            out["new_id"] = res["run_id"]
            await self._wait_terminal(res["run_id"])

        asyncio.run(_main())
        assert out["new_id"] != crashed                       # 另开新行
        old = get_run("default", crashed)
        assert old["status"] == "error"
        assert "接管" in (old["error"] or "")                 # 接管残留标记
        assert get_run("default", out["new_id"])["status"] == "empty"  # 假引擎零产出 → empty

    def test_continuous_crash_residue_parent_reclaimed(self, monkeypatch):
        """持续父行崩溃残留 → launch_run(continuous=True) 接管父行 + 级联旧账本轮 error + 开新轮。"""
        from octoever.crawl import runner
        from octoever.crawl.runs_store import start_continuous_round
        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlRound
        src = _approved_source()
        sid = src["id"]
        r0 = start_continuous_round("default", sid, src["name"], trigger="schedule")
        parent_id, round1_id = int(r0["run_id"]), int(r0["round_id"])
        self._fake_engine(monkeypatch)

        async def _main():
            res = await runner.launch_run(src, "default", trigger="schedule", continuous=True)
            assert int(res["run_id"]) == parent_id            # 常驻父行复用，不另起新行
            await self._wait_terminal(parent_id)

        asyncio.run(_main())
        parent = get_run("default", parent_id)
        # 新轮正常收尾（假引擎零产出 → empty）→ 父行 resting；empty 不拦下一 tick（只拦 error）
        assert parent["continuous"] is True and parent["status"] == "empty"
        session = get_meta_session()
        try:
            rounds = session.query(CrawlRound).filter(CrawlRound.run_id == parent_id).all()
        finally:
            session.close()
        assert len(rounds) == 2                               # 旧崩溃轮 + 接管新轮
        old_round = next(x for x in rounds if x.id == round1_id)
        assert old_round.status == "error"
        assert "接管" in (old_round.error or "")              # 级联旧账本轮标失效
        assert any(x.status == "empty" for x in rounds)       # 接管新轮正常收尾（零产出）

    def test_live_holder_blocked_same_source(self, monkeypatch):
        """活实例正持 run 锁（多实例模拟）→ launch_run 抢锁失败 RuntimeError，不靠 age 启发。"""
        from octoever.crawl import runner
        from octoever.crawl.locks import distributed_lock
        src = _approved_source()
        sid = src["id"]
        self._fake_engine(monkeypatch)
        out: dict = {}

        async def _main():
            async with distributed_lock(f"crawl:run:default:{sid}", timeout=0) as held:
                assert held is True
                with pytest.raises(RuntimeError):
                    await runner.launch_run(src, "default", trigger="manual")
            # 锁释放后同源立即可再启动 → 证明拦下它的是「活持有者」，不是残留状态
            res = await runner.launch_run(src, "default", trigger="manual")
            out["run_id"] = res["run_id"]
            await self._wait_terminal(res["run_id"])

        asyncio.run(_main())
        assert get_run("default", out["run_id"])["status"] == "empty"  # 假引擎零产出 → empty

    def test_lease_released_after_normal_finish(self, monkeypatch):
        """正常收尾释放 run 锁 → 结束后同源可立即再启动（防 release 泄漏把源永久卡死）。"""
        from octoever.crawl import runner
        src = _approved_source()
        self._fake_engine(monkeypatch)

        async def _main():
            r1 = await runner.launch_run(src, "default", trigger="manual")
            await self._wait_terminal(r1["run_id"])
            r2 = await runner.launch_run(src, "default", trigger="manual")  # 未释放则 SQLite 本地锁在此 409/挂起
            await self._wait_terminal(r2["run_id"])
            return r2["run_id"]

        run2 = asyncio.run(_main())
        assert get_run("default", run2)["status"] == "empty"  # 假引擎零产出 → empty


# ───────────────────── 路由：某轮 run 的快照行（给 agent 读）─────────────────────

class TestSnapshotRead(TestRoutes):
    """`GET /crawl/tasks/{run_id}/snapshot` —— 让 agent 能读某一轮抓到的明细。

    ## 为什么要有这条端点

    采集源可以配成 `output.mode = none|file`（不落业务库），此时每轮仍留存一份**快照**
    （meta 库 `crawl_versions`）。**人**能看（`GET /versions/{id}`），**agent 看不到**：
    问答面的 schema 索引只覆盖业务库，而 `agent/` 又被 AST 白名单禁止 import
    `octoever.crawl`（只能走回环）⇒ 没有"按 run_id 读行"的只读端点，这件事结构上做不到。

    ## 这条端点与 `delivery` 的关系：**语义照抄，只多一层"行"

    累计口径（`continuous 且未落库`）、"一条 run 可能有两行快照"、以及"为什么没有快照"
    的三档原因，全部复用既有实现 —— 本类盯的是**新多出来的那三层**：
    分页、逐格截断、以及"读不到"与"确实 0 行"必须**不同形**。

    ## 逐条变异（没红的用例是空用例）

    * 端点忽略 `offset` ⇒ `test_分页与列集稳定` 红；
    * 去掉逐格截断 ⇒ `test_长正文被截断且如实报数` 红；
    * `available:false` 改成 404 ⇒ `test_没有快照时给原因而不是404` 红；
    * 不校验租户归属 ⇒ `test_跨空间不可读` 红；
    * 只取 `latest_snapshot_for_task`（不做累计合并）⇒ `test_持续任务未落库合并各轮` 红；
    * 行里不剥 `_crawled_at` / `id` ⇒ `test_分页与列集稳定` 红（列集里会多出来）。
    """

    def _retained(self, tmp_path, monkeypatch, items=_FAKE_ITEMS, *, continuous=0,
                  target_table=""):
        """建一条终局的 run + 留存快照（等价 mode=none 跑完）。返回 (rid, src, engine)。"""
        engine = create_engine(f"sqlite:///{tmp_path}/snap.db")
        _patch_connector(monkeypatch, engine)
        _patch_landing(monkeypatch)
        src = _approved_source(output={"mode": "none"})
        rid = start_run("default", src["id"], src["name"], "manual")
        result = asyncio.run(persist_crawl_results("default", src, items, task_id=str(rid)))
        finish_run(rid, status="success", fetched=len(items), produced=len(items),
                   target_table=target_table, datasource_id="")
        if continuous:
            # `continuous` 是父行属性（真·单行持续任务），手动补上 —— 手动端点恒 continuous=0。
            from octoever.models.base import get_meta_session
            from octoever.models.crawl import CrawlRun
            s = get_meta_session()
            s.query(CrawlRun).filter(CrawlRun.id == rid).update({"continuous": 1})
            s.commit()
            s.close()
        assert result["snapshot_id"] is not None
        return rid, src, engine

    def test_分页与列集稳定(self, _jwt_secret, tmp_path, monkeypatch):
        """整份 3 行：一页 2 行 + 第二页 1 行，**两页列集相同**，且内部键被剥掉。

        🔴 列集必须按**整份**算：按当前页算的话，翻到第二页会换一套列名，
        模型会以为"这一页换了字段"（而真实原因是那一页的行恰好少一个键）。
        ⚠️ 变异：忽略 `offset` ⇒ 第二页返回的还是第一页 ⇒ 红。
        ⚠️ 变异：不剥 `_crawled_at`/`id` ⇒ 列集里会冒出 `_crawled_at` ⇒ 红。
        """
        items = _FAKE_ITEMS + [{"ref": "crawl:https://example.gov.cn/c", "content": "内容丙",
                                # ⚠️ 这一行的自定义字段**只有它有** —— 拿它验"列集按整份算"：
                                # 按当前页算的话，第 2 页会多出一列，而第 1 页没有。
                                "author": "记者丙",
                                "_crawled_at": "2026-08-29 10:00:00",
                                "_url": "https://example.gov.cn/c", "_title": "标题丙"}]
        self._users()
        rid, _src, _eng = self._retained(tmp_path, monkeypatch, items=items)
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}

        p1 = c.get(f"/api/v1/crawl/tasks/{rid}/snapshot?offset=0&limit=2", headers=h).json()
        assert p1["available"] is True and p1["total"] == 3
        assert p1["returned"] == 2 and p1["truncated"] is True
        assert p1["version_id"] and p1["snapshot_at"]
        assert p1["landed"] is False and p1["target_table"] == ""
        cols = p1["columns"]
        # `author` 只出现在**第 3 行** —— 它在第 1 页的列集里就必须有（整份并集）
        assert "author" in cols, "列集按当前页算了（第 3 行的自定义字段没进第 1 页的列集）"
        assert "content" in cols and "url" in cols and "source_ref" in cols
        assert not [k for k in cols if k.startswith("_")], f"内部键泄进列集: {cols}"
        for row in p1["rows"]:
            assert not [k for k in row if k.startswith("_") or k == "id"], row
        assert p1["rows"][0]["content"] == "内容甲"

        p2 = c.get(f"/api/v1/crawl/tasks/{rid}/snapshot?offset=2&limit=2", headers=h).json()
        assert p2["returned"] == 1 and p2["truncated"] is False
        assert p2["columns"] == cols, "两页列集不一致（列集按当前页算了？）"
        assert p2["rows"][0]["content"] == "内容丙"

        # offset 越界 ⇒ `rows` 空而 `total` 仍如实（调用方据此分得清"读过头"与"没有数据"）
        p3 = c.get(f"/api/v1/crawl/tasks/{rid}/snapshot?offset=99&limit=2", headers=h).json()
        assert p3["returned"] == 0 and p3["total"] == 3 and p3["available"] is True

    def test_长正文被截断且如实报数(self, _jwt_secret, tmp_path, monkeypatch):
        """超 `_SNAPSHOT_CELL_MAX` 的格 ⇒ 就地截断 + 标注原始字数 + 回一个计数。

        ⚠️ 变异：去掉逐格截断 ⇒ 这里拿到的还是 3000 字 ⇒ 红（且线上会把几十 MB 拖过回环）。
        """
        from octoever.crawl.routes import _SNAPSHOT_CELL_MAX
        long_text = "长" * (_SNAPSHOT_CELL_MAX + 500)
        items = [{"ref": "crawl:https://example.gov.cn/long", "content": long_text,
                  "_crawled_at": "2026-08-29 10:00:00",
                  "_url": "https://example.gov.cn/long", "_title": "长文"}]
        self._users()
        rid, _src, _eng = self._retained(tmp_path, monkeypatch, items=items)
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}

        body = c.get(f"/api/v1/crawl/tasks/{rid}/snapshot", headers=h).json()
        cell = body["rows"][0]["content"]
        assert body["cell_max"] == _SNAPSHOT_CELL_MAX
        assert len(cell) <= _SNAPSHOT_CELL_MAX
        assert "已截断" in cell and str(_SNAPSHOT_CELL_MAX + 500) in cell, (
            "截断既没标注、也没说原始长度 —— 静默截断正是本仓反复记过的那类坏法")
        assert body["cells_truncated"] == 1
        assert body["cells_ciphertext"] == 0

    def test_解不开的密文格如实计数(self, _jwt_secret):
        """解不开的 `oc1:` 格（换钥 / 损坏）⇒ `cells_ciphertext` 数出来，⛔ 不静默当正文。

        `content_crypt.decrypt_text` 在解不开时是「WARN + **原密文返回**」（设计如此：
        宁可让读者看到"这是密文"，也不静默丢正文）⇒ 端点必须把这件事数出来，
        否则模型会把那串 base64 当正文读、甚至引用它当引文。
        这里的密文是**真的解不开的**（不是伪造的前缀检查）—— 直接写一行
        `oc1:` + 垃圾进快照，走**真实**的 `decrypt_rows_human` 路径。
        ⚠️ 变异：把 `cells_ciphertext` 写成恒 0 ⇒ 红。
        """
        import base64 as _b64

        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlVersion

        self._users()
        rid = start_run("default", "cs_c", "加密源", "manual")
        finish_run(rid, status="success", fetched=1, produced=1)
        bad = "oc1:" + _b64.urlsafe_b64encode(b"not-a-real-envelope-at-all").decode("ascii")
        s = get_meta_session()
        s.add(CrawlVersion(tenant_id="default", source_id="cs_c", source_name="加密源",
                           target_table="", datasource_id="", task_id=str(rid),
                           row_count=1, data=[{"url": "https://a/b", "content": bad}],
                           config={}))
        s.commit()
        s.close()

        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        body = c.get(f"/api/v1/crawl/tasks/{rid}/snapshot", headers=h).json()
        assert body["available"] is True and body["total"] == 1
        assert body["cells_ciphertext"] == 1, "解不开的密文格没有被数出来"
        assert body["rows"][0]["content"].startswith("oc1:"), (
            "密文被改写了 —— 既有实现的口径是「原密文返回」，端点不许在这里另做处置")

    def test_没有快照时给原因而不是404(self, _jwt_secret):
        """**200 + available=false + reason** —— 三档原因与 `delivery` 逐字同源。

        🔴 为什么不是 404：原因要按**事实**下发，调用方（agent 工具）才有话可转述。
        404 只留给"这条 run 不存在 / 不是本空间"—— 那是**另一件事**。
        ⚠️ 变异：① 改成 404 ⇒ 前几条断言全红；② `_no_retained_reason` 第三档里
        `if run.get("target_table"):` 改成 `if False:`（已落库也邀请重跑）⇒ ③b 红；
        ③ 删掉 `head` 里「保留期…删得无痕、不留 WARNING」那半句 ⇒ ③ 红；
        ④ 让快照端点自己写一句 reason（不再共用 `_no_retained_reason`）⇒ ③ 的逐字同源红。
        """
        self._users()
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}

        # ① 还在跑 → 快照本来就还没写
        rid_run = start_run("default", "cs_s1", "在跑", "manual")
        b0 = c.get(f"/api/v1/crawl/tasks/{rid_run}/snapshot", headers=h)
        assert b0.status_code == 200
        assert b0.json()["available"] is False and b0.json()["total"] == 0
        assert b0.json()["rows"] == [] and b0.json()["columns"] == []
        assert "运行中" in b0.json()["reason"]

        # ② 产出 0
        rid0 = start_run("default", "cs_s2", "空源", "manual")
        finish_run(rid0, status="empty", fetched=1, produced=0)
        b1 = c.get(f"/api/v1/crawl/tasks/{rid0}/snapshot", headers=h).json()
        assert b1["available"] is False and "产出 0 行" in b1["reason"]

        # ③ 有产出却查不到快照。🔴 这一档**列两个候选原因**（写失败 / 已过保留期被清理），
        #    因为本端点没有「这轮曾经存在过快照」这个事实，靠 finished_at 反推也不成立。
        rid1 = start_run("default", "cs_s3", "大源", "manual")
        finish_run(rid1, status="success", fetched=3, produced=144)
        b2 = c.get(f"/api/v1/crawl/tasks/{rid1}/snapshot", headers=h).json()
        assert b2["available"] is False and b2["produced"] == 144
        assert "留存快照查不到" in b2["reason"]
        assert "max_allowed_packet" in b2["reason"] and "保留期" in b2["reason"], \
            f"两个候选原因缺一（只提写失败会把老 run 指向一个不存在的 WARNING）：{b2['reason']}"
        # 「逐字同源」不是修辞 —— 这条钉住**两个端点共用同一个 `_no_retained_reason`**
        # （任一侧被改写成自己的一句话 ⇒ 红）。
        d2 = c.get(f"/api/v1/crawl/tasks/{rid1}/delivery", headers=h).json()
        assert b2["reason"] == d2["retained_missing"], (b2["reason"], d2["retained_missing"])

        # ③b 🔴 已落库 ⇒ ⛔ 不许邀请重跑（重跑只白花一次不可撤销的配额），要指向查表
        ridL = start_run("default", "cs_s4", "已落库源", "manual")
        finish_run(ridL, status="success", fetched=3, produced=144, target_table="crawl_news")
        b3 = c.get(f"/api/v1/crawl/tasks/{ridL}/snapshot", headers=h).json()
        assert b3["available"] is False and b3["target_table"] == "crawl_news"
        assert "已落库" in b3["reason"] and "sql_query" in b3["reason"], b3["reason"]
        assert "可以重跑本任务" not in b3["reason"], f"已落库却邀请重跑：{b3['reason']}"

        # ④ 不存在的 run ⇒ 这一条才是 404
        assert c.get("/api/v1/crawl/tasks/999999/snapshot", headers=h).status_code == 404

    def test_空data的快照行是防御性路径不是正常态(self, _jwt_secret):
        """直接插一行 `data=[]` 的快照 ⇒ 端点**不 500**、也不谎报成"读不到"。

        🔴 先说清这行**按设计造不出来**（这一条不是"另一种正常态"的用例）：
        `versioning.record_snapshot` 对 `rows=[]` 是 `return None` 直接不写，
        而全仓只有那一处会 `CrawlVersion(...)` ⇒ 「有快照行」⇒「那一轮有产出」。
        本用例绕开那处守卫直接写库，模拟的**只有**"库被人工改过"这一种情形 ——
        它要证的是防御行为：别让一行脏数据 500，也别替它编解释（`available` 仍如实为真、
        `total` 仍如实为 0）。⚠️ 变异：把 `available` 改成按 `bool(rows)` 判 ⇒ 红。
        """
        from octoever.models.base import get_meta_session
        from octoever.models.crawl import CrawlVersion

        self._users()
        rid = start_run("default", "cs_e", "空源", "manual")
        finish_run(rid, status="empty", fetched=0, produced=0)
        s = get_meta_session()
        s.add(CrawlVersion(tenant_id="default", source_id="cs_e", source_name="空源",
                           target_table="", datasource_id="", task_id=str(rid),
                           row_count=0, data=[], config={}))
        s.commit()
        s.close()

        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        r = c.get(f"/api/v1/crawl/tasks/{rid}/snapshot", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["available"] is True and body["total"] == 0
        assert body["rows"] == [] and body["reason"] == ""

    def test_持续任务未落库合并各轮(self, _jwt_secret, tmp_path, monkeypatch):
        """`continuous=1` 且**未落库** ⇒ 各轮快照按 `source_ref` 合并成整份累积。

        口径与 `delivery` 的 `retained` 累计分支**同一份实现**（`all_snapshots_for_task`
        + `merge_rows_by_ref`）。⚠️ 变异：只读最新那一行 ⇒ `rounds` 与行数都不对 ⇒ 红。
        """
        self._users()
        rid, src, _eng = self._retained(tmp_path, monkeypatch, continuous=1)
        # 第二轮：同一条 run 名下再留一份快照（持续任务一轮一份），其中 b 的内容被刷新
        asyncio.run(persist_crawl_results("default", src, [
            {"ref": "crawl:https://example.gov.cn/b", "content": "内容乙·第二轮",
             "_crawled_at": "2026-08-29 11:00:00",
             "_url": "https://example.gov.cn/b", "_title": "标题乙"},
        ], task_id=str(rid)))
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        body = c.get(f"/api/v1/crawl/tasks/{rid}/snapshot?limit=50", headers=h).json()
        assert body["merged"] is True and body["rounds"] == 2
        assert body["total"] == 2, "各轮未被合并成整份累积（同一 URL 应只留一行）"
        by_url = {r["url"]: r["content"] for r in body["rows"]}
        assert by_url["https://example.gov.cn/b"] == "内容乙·第二轮", "同一 URL 没取最新一轮"
        assert by_url["https://example.gov.cn/a"] == "内容甲"

    def test_落库的持续任务只给最近一轮且如实标注(self, _jwt_secret, tmp_path, monkeypatch):
        """`continuous=1` **且已落库** ⇒ 走非累计分支（只有最近一轮），但必须自报这是持续任务。

        🔴 不说的话，调用方会把"最近一轮"当成"全部"报给用户 —— 累计整份其实在业务表里。
        ⚠️ 变异：去掉响应里的 `continuous` 键 ⇒ 工具那条披露无从判断 ⇒ 工具侧用例红。
        """
        self._users()
        rid, src, _eng = self._retained(tmp_path, monkeypatch, continuous=1,
                                        target_table="crawl_landing")
        asyncio.run(persist_crawl_results("default", src, [
            {"ref": "crawl:https://example.gov.cn/c", "content": "内容丙",
             "_crawled_at": "2026-08-29 11:00:00",
             "_url": "https://example.gov.cn/c", "_title": "标题丙"},
        ], task_id=str(rid)))
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        body = c.get(f"/api/v1/crawl/tasks/{rid}/snapshot?limit=50", headers=h).json()
        assert body["continuous"] is True and body["landed"] is True
        assert body["merged"] is False and body["rounds"] == 1
        assert body["total"] == 1, "已落库的持续任务不该走累计合并（累计整份在业务表里）"

    def test_跨空间不可读(self, _jwt_secret):
        """别的空间的 run ⇒ 404（run_id 全局自增，不校验归属就能读别人的采集内容）。

        ⚠️ 变异：去掉租户归属校验（`_get_run(tenant, run_id)` 换成不筛租户）⇒ 红。
        """
        self._users()
        rid_other = start_run("other_space", "cs_x", "别家源", "manual")
        finish_run(rid_other, status="success", fetched=1, produced=1)
        c = self._client()
        h = {"Authorization": f"Bearer {self._token('runs_vw')}"}
        assert c.get(f"/api/v1/crawl/tasks/{rid_other}/snapshot", headers=h).status_code == 404

    def test_角色与登录(self, _jwt_secret, tmp_path, monkeypatch):
        """`viewer` 可读（与 `GET /versions/{id}` 同档）、`editor` 亦可、匿名 401。"""
        self._users()
        rid, _src, _eng = self._retained(tmp_path, monkeypatch)
        c = self._client()
        assert c.get(f"/api/v1/crawl/tasks/{rid}/snapshot").status_code == 401
        for user in ("runs_vw", "runs_ed"):
            h = {"Authorization": f"Bearer {self._token(user)}"}
            assert c.get(f"/api/v1/crawl/tasks/{rid}/snapshot", headers=h).status_code == 200


# ───────────────────────── quality_flags 并入写行分桶（D1-c） ─────────────────────────

class TestMergeWriteStats:
    """`_merge_write_stats`：把落库分桶并进 `quality_flags`（`crawl_runs` 没有 `saved` 列）。

    🔴 头条判据：**只认 `inserted`**。`saved` 把 UPDATE 也算进去，拿它当"有出新数据"
       会让 overwrite 的高频全量源每趟都触发下游提取（模型成本随抓取频率线性上涨）。
    """

    def test_merges_buckets_into_quality(self):
        from octoever.crawl.runner import _merge_write_stats
        q = {"empty": False, "outcomes": {"ok": 9}}
        out = _merge_write_stats(q, {"saved": 5, "write_stats": {
            "inserted": 3, "updated": 2, "skipped": 0}})
        assert out["rows_inserted"] == 3
        assert out["rows_updated"] == 2
        assert out["rows_skipped"] == 0
        assert out["outcomes"] == {"ok": 9}      # 既有键不许被覆盖
        assert "rows_saved" not in out           # `saved` 不是新增数

    def test_overwrite_run_reports_zero_inserted(self):
        """overwrite 的纯更新趟：`saved == 5` 但 `rows_inserted == 0`（下游据此不触发）。"""
        from octoever.crawl.runner import _merge_write_stats
        out = _merge_write_stats({}, {"saved": 5, "write_stats": {
            "inserted": 0, "updated": 5, "skipped": 0}})
        assert out["rows_inserted"] == 0 and out["rows_updated"] == 5

    def test_missing_stats_leaves_quality_untouched(self):
        from octoever.crawl.runner import _merge_write_stats
        q = {"empty": True}
        assert _merge_write_stats(q, {}) is q
        assert _merge_write_stats(None, {"write_stats": {"inserted": 1}}) is None

    def test_quality_flags_roundtrip_through_run_row(self):
        """落到 `crawl_runs.quality_flags` 后读回仍是 dict（链路视图与对账读它）。"""
        rid = start_run("default", "cs_ws", "分桶源", "manual")
        finish_run(rid, status="success", fetched=3, produced=3,
                   quality_flags=json.dumps(
                       {"empty": False, "rows_inserted": 3, "rows_updated": 0, "rows_skipped": 0},
                       ensure_ascii=False))
        q = get_run("default", rid)["quality_flags"]
        assert q["rows_inserted"] == 3 and q["rows_skipped"] == 0


# ── 变异数据：`scripts/mutate.py` 读它（AST 抠字面量，⛔ 不 import 本文件）───────────
# 快照读面那批（原先散在 `/tmp/mut_snapshot.py`）。E* 改的是**端点**（`crawl/routes.py`），
# 判据却是本文件里的两个类 —— 装置按「判据文件」分批跑，所以 E* 放这里、T* 在
# `test_agent_loopback.py` / `test_agent_tools.py`、A* 在 `test_agent_await_event.py`。
#
# 🔴 **red 展平成完整 node 串**（原稿是 `f"{E}::test_…"`，E 带类名 ⇒ 展平时**别丢类名**；
# 丢了会跑不起来、或落到「红了但不是这条」）。
# 🔴 **E11 / E12 是收编时新加的**，钉的是本批刚改的 `_no_retained_reason` 第三档
# （见 `TestDelivery::test_retained_missing_reason_is_not_a_guess` 的 ③a 与
# `TestSnapshotRead::test_没有快照时给原因而不是404` 的 ③b）。
MUTATIONS = [
    # D1-c：写行分桶里的 `inserted` 不进 quality_flags ⇒ 对账/链路视图永远看不到新增数。
    ("W1 分桶里漏掉 inserted", "src/octoever/crawl/runner.py",
     "        if key in ws:", '        if key in ws and key != "inserted":',
     "tests/test_crawl_runs.py::TestMergeWriteStats::test_merges_buckets_into_quality"),
    ("E1 忽略 offset（永远回第一页）", "src/octoever/crawl/routes.py",
     "    for row in rows[offset:offset + limit]:", "    for row in rows[:limit]:",
     "tests/test_crawl_runs.py::TestSnapshotRead::test_分页与列集稳定"),
    ("E2 不做逐格截断", "src/octoever/crawl/routes.py",
     "            if isinstance(v, str) and len(v) > _SNAPSHOT_CELL_MAX:",
     "            if False:",
     "tests/test_crawl_runs.py::TestSnapshotRead::test_长正文被截断且如实报数"),
    ("E3 没有快照时改成 404", "src/octoever/crawl/routes.py",
     "    total = len(rows)\n",
     "    if not version_id:\n        raise HTTPException(status_code=404, detail='无快照')\n    total = len(rows)\n",
     "tests/test_crawl_runs.py::TestSnapshotRead::test_没有快照时给原因而不是404"),
    ("E4 不按租户取 run（固定取别家）", "src/octoever/crawl/routes.py",
     "    run = _get_run(tenant, run_id)\n    if run is None:\n        raise HTTPException(status_code=404, detail=\"任务不存在\")\n    from .versioning import (all_snapshots_for_task, latest_snapshot_for_task,\n                             merge_rows_by_ref)",
     "    run = _get_run('other_space', run_id) or _get_run(tenant, run_id)\n    if run is None:\n        raise HTTPException(status_code=404, detail=\"任务不存在\")\n    from .versioning import (all_snapshots_for_task, latest_snapshot_for_task,\n                             merge_rows_by_ref)",
     "tests/test_crawl_runs.py::TestSnapshotRead::test_跨空间不可读"),
    ("E5 不做持续任务累计合并", "src/octoever/crawl/routes.py",
     "    limit = max(1, min(int(limit or 0), _SNAPSHOT_PAGE_MAX))\n    offset = max(0, int(offset or 0))\n\n    cumulative = bool(run.get(\"continuous\")) and not bool(run.get(\"target_table\"))",
     "    limit = max(1, min(int(limit or 0), _SNAPSHOT_PAGE_MAX))\n    offset = max(0, int(offset or 0))\n\n    cumulative = False",
     "tests/test_crawl_runs.py::TestSnapshotRead::test_持续任务未落库合并各轮"),
    ("E6 不剥内部键 `_crawled_at` / id", "src/octoever/crawl/routes.py",
     '            if str(k).startswith("_") or k == "id":',
     "            if False:",
     "tests/test_crawl_runs.py::TestSnapshotRead::test_分页与列集稳定"),
    ("E7 列集按当前页算（不是整份）", "src/octoever/crawl/routes.py",
     '        "columns": _snapshot_columns_of(rows),',
     '        "columns": _snapshot_columns_of(rows[offset:offset + limit]),',
     "tests/test_crawl_runs.py::TestSnapshotRead::test_分页与列集稳定"),
    ("E8 密文格恒数 0", "src/octoever/crawl/routes.py",
     "        cipher_cells = sum(", "        cipher_cells = 0 * sum(",
     "tests/test_crawl_runs.py::TestSnapshotRead::test_解不开的密文格如实计数"),
    ("E9 available 按有没有行判（脏数据被说成读不到）", "src/octoever/crawl/routes.py",
     '        "available": bool(version_id),', '        "available": bool(rows),',
     "tests/test_crawl_runs.py::TestSnapshotRead::test_空data的快照行是防御性路径不是正常态"),
    ("E10 持续任务已落库时不报 continuous", "src/octoever/crawl/routes.py",
     '        "continuous": bool(run.get("continuous")),', '        "continuous": False,',
     "tests/test_crawl_runs.py::TestSnapshotRead::test_落库的持续任务只给最近一轮且如实标注"),
    # 🆕 E11：第三档的**已落库分叉**被拆掉 ⇒ 已落库也邀请重跑（白花一次不可撤销的配额）
    ("E11 已落库那支被拆掉（仍邀请重跑）", "src/octoever/crawl/routes.py",
     '    if run.get("target_table"):\n        return (f"{head}本轮数据**已落库**到',
     '    if False:\n        return (f"{head}本轮数据**已落库**到',
     "tests/test_crawl_runs.py::TestSnapshotRead::test_没有快照时给原因而不是404"),
    # 🆕 E12：只留「写失败 / 正文过大」一条候选 ⇒ 老 run 被指向一个**不存在的 WARNING**
    ("E12 第三档只留「写失败」一个候选原因", "src/octoever/crawl/routes.py",
     "，也可能已过保留期被清理（默认保留 7 天，删得无痕、不留 WARNING）。",
     "。",
     "tests/test_crawl_runs.py::TestDelivery::test_retained_missing_reason_is_not_a_guess"),
    # 🆕 D*：2026-09-28 排干改「先发协作式终止信号」。三条各钉一处分岔：
    # 不发信号 / 不判返回值 / 把关机文案并进「已手动终止」。
    ("D1 排干不发协作式终止信号（直接硬取消）", "src/octoever/crawl/runner.py",
     "    pending = list(_INFLIGHT)\n    await _signal_shutdown_stops()\n",
     "    pending = list(_INFLIGHT)\n",
     "tests/test_crawl_runs.py::TestDrainInflight::test_drain_signals_a_cooperative_stop_before_hard_cancelling"),
    ("D2 不判 request_signal 返回值（没发出去也登记关机意图）", "src/octoever/crawl/runner.py",
     "        if not await request_signal(run_id, \"stop\"):\n            continue\n",
     "        await request_signal(run_id, \"stop\")\n",
     "tests/test_crawl_runs.py::TestDrainInflight::test_shutdown_signal_skips_runs_without_a_live_cancel_event"),
    ("D3 关机文案并进「已手动终止」（替没按过按钮的人作证）", "src/octoever/crawl/runner.py",
     "    if run_id in _shutdown_intent:\n        return \"cancelled\", \"服务关闭（优雅停机）\"\n",
     "",
     "tests/test_crawl_runs.py::TestDrainInflight::test_cancelled_outcome_separates_the_three_intents"),

    # 🆕 P*：2026-09-28 等待期的采集进度（智能调度那条百分比进度条）。
    # 🔴 三条都**不是**「少个字段」那种会当场报错的坏法，而是**给出一个错误的数**：
    #    分母用错 / 分母不冻结 / 分子不镜像 —— 三种在界面上都只表现为「百分比不对」。
    ("P1 拿抓取预算当分母（配额用量冒充完成度）", "src/octoever/crawl/engine.py",
     '                    "detail_total": d_total,',
     '                    "detail_total": d_total or 1000,',
     "tests/test_crawl_engine.py::TestEngine::test_on_progress_carries_the_detail_denominator"),
    ("P2 分母不在详情阶段冻结（永远没有分母）", "src/octoever/crawl/engine.py",
     '        _detail_prog["total"] = len(detail_urls)',
     '        _detail_prog["total"] = 0',
     "tests/test_crawl_engine.py::TestEngine::test_on_progress_carries_the_detail_denominator"),
    ("P3 分子不镜像（详情阶段永远 0 已投递）", "src/octoever/crawl/engine.py",
     '                _detail_prog["started"] = _detail_idx',
     '                _detail_prog["started"] = 0',
     "tests/test_crawl_engine.py::TestEngine::test_on_progress_carries_the_detail_denominator"),
    ("P4 写点漏掉两个 detail_* 键（读点仍在读）", "src/octoever/crawl/runner.py",
     ('        cur["detail_total"] = int(p.get("detail_total") or 0)\n'
      '        cur["detail_started"] = int(p.get("detail_started") or 0)\n'),
     "",
     "tests/test_crawl_runs.py::TestRunProgress::test_the_writer_and_the_reader_agree_on_the_keys"),
]
