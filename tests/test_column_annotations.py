"""P0-4 字段标注（A 段）：存储 + 提示词块 + API。

这里钉的是**形状**，不是观感：

| 判据 | 打错的后果 |
|---|---|
| 规范化去重 / 去空 | 提示词里出现重复取值，白烧 token |
| 三项全空 ⇒ **删除**该列 | 配置文件里堆满空记录，配置屏一片「有标注」的假象 |
| 值域保持字符串、不校验 | 日期/编号类值域被转成数字后静默丢值 |
| 枚举进提示词 **>50 截断并提示总数** | 一条字典糊进提示词，上下文爆炸 |
| 只注入**本次 schema 里出现的表** | 全库标注每问都进 prompt（与 [[prompt-cache-prefix-order]] 同一条成本红线） |
| 没有标注 ⇒ 空串 | 提示词逐字节变化 ⇒ 缓存整块失效 |
"""

from __future__ import annotations

import json
import threading

import pytest
from starlette.requests import Request

from octoever.utils import column_annotations as CA

TENANT = "t_ann"


@pytest.fixture
def store(tmp_path):
    """不落真仓：`project_root` 是只读 property ⇒ 直接用 `__new__` 造一个指向 tmp 的实例。"""
    s = CA.ColumnAnnotationStore.__new__(CA.ColumnAnnotationStore)
    s._path = tmp_path / "column_annotations.json"
    s._lock = threading.Lock()
    s._config = {}
    s._loaded = True
    CA._STORES[TENANT] = s
    yield s
    CA._STORES.pop(TENANT, None)


# ═══════════════════════════════════════════════════════════
#  规范化
# ═══════════════════════════════════════════════════════════


def test_normalize_enum_dedupes_trims_and_drops_empties():
    assert CA.normalize_enum_values([" a ", "b", "a", "", "  "]) == ["a", "b"]


def test_range_keeps_strings_and_never_validates():
    """🔴 值域只提示：`abc` 这种不是数字也照样存下来（⛔ 别加类型校验）。"""
    assert CA.normalize_range({"min": " 2020-01-01 ", "max": "abc"}) == {
        "min": "2020-01-01", "max": "abc"}
    assert CA.normalize_range({"min": "", "max": ""}) == {}
    assert CA.normalize_range(None) == {}


def test_normalize_record_shape():
    assert CA.normalize_record({"description": " 订单状态 ", "enum_values": ["paid"],
                                "range": {"max": "9"}}) == {
        "description": "订单状态", "enum_values": ["paid"], "range": {"max": "9"}}


# ═══════════════════════════════════════════════════════════
#  存储
# ═══════════════════════════════════════════════════════════


def test_set_then_read_back(store):
    store.set_column("orders", "status", {"description": "订单状态",
                                          "enum_values": ["paid", "refunded"]}, by="alice")
    rec = store.get_column("orders", "status")

    assert rec["description"] == "订单状态"
    assert rec["enum_values"] == ["paid", "refunded"]
    assert rec["by"] == "alice"
    assert rec["updated_at"], "要有墙钟，否则配置屏看不出新旧"


def test_clearing_all_fields_deletes_the_column_and_the_empty_table(store):
    """三项全空 ⇒ **删除**（变异 N2：改成保留空 dict ⇒ 本用例红）。"""
    store.set_column("orders", "status", {"description": "x"})
    store.set_column("orders", "status", {"description": "", "enum_values": [], "range": {}})

    assert store.get_column("orders", "status") == {}
    assert store.get_all() == {}, "表也空了 ⇒ 连表键一起删，⛔ 留一个空对象"


def test_get_all_returns_a_snapshot_not_the_internal_dict(store):
    store.set_column("orders", "status", {"description": "x"})
    snap = store.get_all()
    snap["orders"]["status"]["description"] = "被改坏了"

    assert store.get_column("orders", "status")["description"] == "x"


def test_corrupt_file_reads_as_no_annotations(tmp_path):
    (tmp_path / "column_annotations.json").write_text("{bad json", encoding="utf-8")
    fresh = CA.ColumnAnnotationStore.__new__(CA.ColumnAnnotationStore)
    fresh._path = tmp_path / "column_annotations.json"
    fresh._lock = threading.Lock()
    fresh._config = {}
    fresh._loaded = False

    assert fresh.get_all() == {}, "解析失败按「没有标注」，⛔ 不是抛错也不是复用旧内容"


def test_stored_file_is_a_plain_json_object(store, tmp_path):
    store.set_column("orders", "status", {"description": "x"})
    raw = json.loads((tmp_path / "column_annotations.json").read_text(encoding="utf-8"))

    assert raw["orders"]["status"]["description"] == "x"


# ═══════════════════════════════════════════════════════════
#  提示词块
# ═══════════════════════════════════════════════════════════


def test_empty_store_yields_empty_block(store):
    """没有标注 ⇒ **空串**（调用方据此零成本跳过，提示词逐字节不变）。"""
    assert store.prompt_block() == ""


def test_prompt_block_carries_description_enum_and_range(store):
    store.set_column("orders", "status", {"description": "订单状态",
                                          "enum_values": ["paid", "refunded"]})
    store.set_column("orders", "amount", {"range": {"min": "0", "max": "999999.99"}})

    block = store.prompt_block()

    assert "orders.status — 订单状态；取值: paid / refunded" in block
    assert "orders.amount — 范围: 0 ~ 999999.99" in block
    assert "只是提示，不是约束" in block


def test_enum_over_50_is_truncated_with_the_total(store):
    """🔴 红线：单字段枚举 >50 截断并提示。变异 N3：去掉截断 ⇒ 本用例红。"""
    vals = [f"v{i}" for i in range(60)]
    store.set_column("orders", "kind", {"enum_values": vals})

    block = store.prompt_block()

    assert "v49" in block
    assert "v50" not in block
    assert "共 60 个，仅列前 50" in block


def test_prompt_block_only_covers_requested_tables(store):
    """🔴 只注入本次 schema 里出现的表。变异 N4：忽略 `tables` ⇒ 本用例红。"""
    store.set_column("orders", "status", {"description": "订单状态"})
    store.set_column("users", "phone", {"description": "手机号"})

    block = store.prompt_block(["orders"])

    assert "orders.status" in block
    assert "users.phone" not in block


def test_prompt_block_caps_total_lines(store):
    for i in range(5):
        store.set_column("orders", f"c{i}", {"description": f"列 {i}"})

    block = store.prompt_block(max_lines=3)

    assert "另有 2 条标注" in block


# ═══════════════════════════════════════════════════════════
#  API（直接调路由函数：这组测接没接，不测鉴权中间件）
# ═══════════════════════════════════════════════════════════


def _req() -> Request:
    return Request({
        "type": "http", "method": "POST", "path": "/", "headers": [],
        "query_string": b"", "client": ("127.0.0.1", 1234),
        "server": ("test", 80), "scheme": "http", "root_path": "",
        "username": "alice", "role": "admin", "tenant_id": TENANT,
    })


def _api(monkeypatch, store):
    from octoever.api import routes_annotations as RA

    audits: list[str] = []
    monkeypatch.setattr(RA, "require_permission", lambda *_a, **_k: None)
    monkeypatch.setattr(RA, "get_tenant", lambda _r: TENANT)
    monkeypatch.setattr(RA, "get_annotations_store", lambda _t: store)
    monkeypatch.setattr(RA, "audit_action",
                        lambda _r, _scope, detail: audits.append(detail))
    return RA, audits


@pytest.mark.asyncio
async def test_api_sets_and_clears_a_column(monkeypatch, store):
    RA, audits = _api(monkeypatch, store)
    req = _req()

    req._body = json.dumps({"table": "orders", "column": "status",
                            "description": "订单状态"}).encode()
    out = await RA.set_annotation(req)
    assert out["annotation"]["description"] == "订单状态"
    assert audits and "设置" in audits[-1]

    # ⚠️ 必须换一个新 Request：Starlette 的 `json()` 会把结果缓存在 `_json` 上
    #    ⇒ 复用同一个对象时第二次拿到的还是第一份 body（本用例第一版就栽在这）。
    req2 = _req()
    req2._body = json.dumps({"table": "orders", "column": "status"}).encode()
    out = await RA.set_annotation(req2)
    assert out["annotation"] == {}
    assert "清除" in audits[-1]
    assert store.get_all() == {}


@pytest.mark.asyncio
async def test_api_rejects_enum_values_that_are_not_a_list(monkeypatch, store):
    from fastapi import HTTPException
    RA, _ = _api(monkeypatch, store)
    req = _req()
    req._body = json.dumps({"table": "orders", "column": "status",
                            "enum_values": "paid"}).encode()

    with pytest.raises(HTTPException) as ei:
        await RA.set_annotation(req)
    assert ei.value.status_code == 400


@pytest.mark.asyncio
async def test_api_exports_and_imports_round_trip(monkeypatch, store):
    """D 段：导出 → 导入**逐字段相等**（验收口径「往返不丢」）。"""
    RA, audits = _api(monkeypatch, store)
    store.set_column("orders", "status", {"description": '状态，含"引号"',
                                          "enum_values": ["已支付", "refunded"]})
    store.set_column("orders", "amount", {"range": {"min": "0", "max": "999.99"}})

    resp = await RA.export_annotations(_req())
    csv_text = resp.body.decode("utf-8")

    # 倒进一个**空** store，再逐字段比
    from octoever.utils import column_annotations as CA2
    fresh = CA2.ColumnAnnotationStore.__new__(CA2.ColumnAnnotationStore)
    fresh._path = store._path
    fresh._lock = threading.Lock()
    fresh._config = {}
    fresh._loaded = True
    rows, errors = CA2.parse_import_csv(csv_text)
    assert not errors
    out = fresh.import_rows(rows, by="bob")
    assert out == {"added": 2, "updated": 0, "cleared": 0, "skipped": 0, "errors": []}

    for table, column in (("orders", "status"), ("orders", "amount")):
        a, b = store.get_column(table, column), fresh.get_column(table, column)
        for key in ("description", "enum_values", "range"):
            assert a.get(key) == b.get(key), f"{table}.{column} 的 {key} 往返丢了"

    req = _req()
    req._body = json.dumps({"csv": csv_text}).encode()
    res = await RA.import_annotations(req)   # 走 API 那一层（含审计）
    assert res["status"] == "ok" and "导入" in audits[-1]


def test_import_empty_record_clears_and_absent_is_skipped(store):
    store.set_column("orders", "status", {"description": "x"})
    rows = [
        {"table": "orders", "column": "status", "record": {}},      # 有 ⇒ 清除
        {"table": "orders", "column": "nope", "record": {}},        # 本来就没有 ⇒ 跳过
    ]
    out = store.import_rows(rows)

    assert out["cleared"] == 1 and out["skipped"] == 1
    assert store.get_all() == {}, "清空后表键也要一起消失"


def test_import_csv_reports_line_numbers(store):
    csv_text = ("table,column,description,enum_values,range_min,range_max\n"
                "orders,status,状态,[{bad}],\n"
                "orders,,缺列,,\n"
                "orders,kind,类型,,\n")
    rows, errors = CA.parse_import_csv(csv_text)

    assert [e["line"] for e in errors] == [2, 3], "⛔ 没行号用户在 Excel 里找不到那一行"
    assert len(rows) == 1


def test_import_csv_without_header_columns_is_an_error():
    rows, errors = CA.parse_import_csv("a,b\n1,2\n")

    assert rows == [] and "缺少表头列" in errors[0]["error"]


def test_import_accepts_pipe_separated_enums_for_hand_editing():
    rows, errors = CA.parse_import_csv(
        "table,column,description,enum_values,range_min,range_max\n"
        "orders,status,状态,paid|refunded,,\n")

    assert not errors
    assert rows[0]["record"]["enum_values"] == ["paid", "refunded"]


def test_lint_flags_breaking_chars_over_limit_and_inverted_range(store):
    store.set_column("orders", "status", {"enum_values": ["paid/refunded"]})
    store.set_column("orders", "kind", {"enum_values": [f"v{i}" for i in range(60)]})
    store.set_column("orders", "amount", {"range": {"min": "100", "max": "1"}})
    store.set_column("orders", "day", {"range": {"min": "2024-01-01", "max": "2023-01-01"}})

    codes = {(i["column"], i["code"]) for i in store.lint()}

    assert ("status", "enum_breaking_char") in codes
    assert ("kind", "enum_over_prompt_limit") in codes        # info 不是错
    assert ("amount", "range_inverted") in codes
    assert not any(c == "day" for c, _ in codes), "非数字值域不判（日期/lint 也不校验）"


@pytest.mark.asyncio
async def test_api_requires_table_and_column(monkeypatch, store):
    from fastapi import HTTPException
    RA, _ = _api(monkeypatch, store)
    req = _req()
    req._body = json.dumps({"table": "orders"}).encode()

    with pytest.raises(HTTPException) as ei:
        await RA.set_annotation(req)
    assert ei.value.status_code == 400


# ═══════════════════════════════════════════════════════════
#  变异（scripts/mutate.py tests/test_column_annotations.py）
# ═══════════════════════════════════════════════════════════

# ── 装配层：新 router 与既有 router 撞路径 ───────────────────────────────
#
# 🔴 这条**只能**落在装配后的路由表上。前面那些 `async def test_api_*` 直接调处理函数，
# 撞了路径也照样全绿 —— 而真实用户看到的是另一个路由的 422。

def _flatten_routes(routes, prefix=""):
    """把 `include_router` 展开成 (完整路径, methods)。FastAPI 0.141 是懒装配（`_IncludedRouter`）。"""
    out = []
    for r in routes:
        sub = getattr(r, "original_router", None)
        if sub is not None:
            ctx = getattr(r, "include_context", None)
            out.extend(_flatten_routes(sub.routes, prefix + (getattr(ctx, "prefix", "") or "")))
        else:
            out.append((prefix + (getattr(r, "path", "") or ""), getattr(r, "methods", None) or ()))
    return out


def test_装配后的真实路由里没有重复的_method_路径():
    """两条 router 撞同一 method+path ⇒ **先注册的静默赢**，后加的永不生效。

    实测过的真事：字段标注首版用 `/annotations`，与 NL2SQL 标注（`routes_crud_training`）
    重复了三条 —— GET/POST `/annotations` 与 GET `/annotations/export`。`crud_router` 先
    `include_router` ⇒ 点保存拿到 `AnnotationCreate` 的 422（`question` / `original_sql`
    Field required），点导出下载的是 NL2SQL 的 CSV，而**单元用例全绿**（它们直接调处理函数）。
    ⇒ 改动路由前缀时这条会红；变异见 N6。
    """
    from octoever.api.routes import router

    flat = _flatten_routes(router.routes)
    # 抽取退化下限：⛔ 别在路由数腰斩时静默通过
    assert len(flat) > 300, f"路由抽取退化了（只抽到 {len(flat)} 条，判据可能已失效）"

    seen, dups = set(), []
    for path, methods in flat:
        for m in methods:
            if m in ("HEAD", "OPTIONS"):
                continue
            key = (m, path)
            if key in seen:
                dups.append(key)
            seen.add(key)
    assert not dups, f"method+path 重复（先注册的静默赢，后加的那条永不生效）：{sorted(dups)}"

MUTATIONS = [
    ("N1 枚举值不去重",
     "src/octoever/utils/column_annotations.py",
     "        if not s or s in seen:",
     "        if not s:",
     "tests/test_column_annotations.py::test_normalize_enum_dedupes_trims_and_drops_empties"),

    ("N2 清空后保留空记录（配置屏全是假标注）",
     "src/octoever/utils/column_annotations.py",
     "            if not rec:\n                cols.pop(column, None)",
     "            if not rec:\n                pass",
     "tests/test_column_annotations.py::test_clearing_all_fields_deletes_the_column_and_the_empty_table"),

    ("N3 枚举进提示词不截断",
     "src/octoever/utils/column_annotations.py",
     "                    shown = enums[:MAX_ENUM_IN_PROMPT]",
     "                    shown = enums",
     "tests/test_column_annotations.py::test_enum_over_50_is_truncated_with_the_total"),

    ("N4 不按本次 schema 过滤（全库标注都进 prompt）",
     "src/octoever/utils/column_annotations.py",
     "            if wanted is not None and table not in wanted:",
     "            if False:",
     "tests/test_column_annotations.py::test_prompt_block_only_covers_requested_tables"),

    ("N5 get_all 把内部字典直接交出去",
     "src/octoever/utils/column_annotations.py",
     "            return json.loads(json.dumps(self._config)) if self._config else {}",
     "            return self._config",
     "tests/test_column_annotations.py::test_get_all_returns_a_snapshot_not_the_internal_dict"),

    ("N6 新 router 与既有 router 撞路径（`/annotations` ⇒ 保存落到 NL2SQL 的模型上，422）",
     "src/octoever/api/routes_annotations.py",
     'router = APIRouter(prefix="/column-annotations", tags=["column-annotations"])',
     'router = APIRouter(prefix="/annotations", tags=["annotations"])',
     "tests/test_column_annotations.py::test_装配后的真实路由里没有重复的_method_路径"),

    ("D1 导入的空记录不删（界面停在旧标注上）",
     "src/octoever/utils/column_annotations.py",
     "                    cols.pop(column, None)",
     "                    pass",
     "tests/test_column_annotations.py::test_import_empty_record_clears_and_absent_is_skipped"),

    ("D2 导出丢描述（往返之后标注的正文没了）",
     "src/octoever/utils/column_annotations.py",
     '                table, column, rec.get("description", ""),',
     '                table, column, "",',
     "tests/test_column_annotations.py::test_api_exports_and_imports_round_trip"),

    ("D3 体检不查分隔符",
     "src/octoever/utils/column_annotations.py",
     "                bad = [c for c in ENUM_BREAKING_CHARS if c in v]",
     "                bad = []",
     "tests/test_column_annotations.py::test_lint_flags_breaking_chars_over_limit_and_inverted_range"),
]
