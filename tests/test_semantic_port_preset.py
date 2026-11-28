"""港口行业语义包（`INDUSTRY_PRESETS["港口"]` / `PACK_META["港口"]`）。

## 为什么单独钉

港口空间 `port-demo` 的语义层在 2026-11-28 之前是 **0 术语 / 0 指标 / 0 关联**：
问答与 NL2SQL 只能靠列名硬猜，而公安/金融空间都装过各自的预设。
本文件钉住四件事：

1. **登记两处齐全** —— `INDUSTRY_PRESETS` 与 `PACK_META` 键集必须相等
   （`catalog._check_catalog()` 在 import 时就会炸；漏登记的表现是「列表里没有这个包」）；
2. **表/列真的存在** —— 预设里的 `表.列` 逐个对 `demo_port` 的 DDL 校验。
   写错列的后果是**装成功、跑 SQL 报错**（`/execute` 还会回 200 + `execution_error`），
   全靠人眼看不出来；
3. **口径与领域包一致** —— 低报判定线 70%、命中按**单号**关联，这两条
   `entity_graph/port_pack.py` 也各有一份，改一处不改另一处就是两套口径；
4. **装包链路能消化三段** —— 装完真读回来，而不是只看返回值。

变异 S1~S3 见文件尾。
"""

from __future__ import annotations

import json
import re

import pytest

#: `scripts/seed_demo_port_db.py`（`demo_port`）的列名 —— 改 DDL 必须同改这里。
#: 只列预设会引用到的表/列，不追求完整。
SCHEMA: dict[str, set[str]] = {
    "port_declaration": {"decl_no", "company_id", "goods_id", "vessel_id", "route_id",
                         "declared_at", "qty", "unit_price", "total_value", "status",
                         "is_transit", "origin_country"},
    "port_company": {"company_id", "credit_code", "name", "credit_level", "city",
                     "first_declared_at"},
    "port_goods": {"goods_id", "goods_name", "hs_code", "is_dangerous", "base_price", "unit"},
    "port_vessel": {"vessel_id", "vessel_name", "voyage", "berth_at", "route_id"},
    "port_route": {"route_id", "route_name", "category", "port_from", "port_to"},
    "port_control_rule": {"rule_id", "rule_name", "category", "condition_desc", "score",
                          "active_from", "active_to", "enabled"},
    "port_blow_hit": {"hit_id", "rule_id", "decl_no", "hit_at", "hit_status", "score"},
}

COL_REF = re.compile(r"\b(port_[a-z_]+)\.([a-z_]+)\b")


def _preset() -> dict:
    from octoever.semantic.presets import INDUSTRY_PRESETS

    assert "港口" in INDUSTRY_PRESETS, "港口预设没登记（问答/NL2SQL 继续靠列名硬猜）"
    return INDUSTRY_PRESETS["港口"]


def _text(preset: dict) -> str:
    return json.dumps(preset, ensure_ascii=False)


# ── 登记 ─────────────────────────────────────────────────────────────

def test_港口预设与技能包目录都已登记():
    from octoever.skill_packs.catalog import PACK_META, build_pack

    meta = PACK_META.get("港口")
    assert meta, "PACK_META 没登记「港口」—— 技能包列表里根本不出现，但旧接口又能装"
    assert meta["pack_id"] == "port", (
        "pack_id 必须与后端领域包 / manifest 的 `PACK.pack.id` 一致（三处都是 port）")
    pack = build_pack("港口")           # 内部走 validate_pack：未知键/空名都会抛
    assert pack.id == "port" and pack.version == meta["version"]
    assert pack.counts()["terms"] >= 15 and pack.counts()["relations"] >= 5


def test_港口包与领域包同口径():
    """低报线 70%、命中按单号关联 —— 与 `entity_graph/port_pack.py` 是同一套口径。"""
    preset = _preset()
    metrics = {m["name"]: m for m in preset["metrics"]}
    assert "port_goods.base_price * 0.7" in metrics["低报比例"]["expr"].replace("  ", " "), (
        "低报比例没按「低三成」写（领域包 `low_report` 的门槛是 30%）")
    terms = {t["name"]: t for t in preset["terms"]}
    assert "0.7" in terms["低报"]["definition"], "术语「低报」没写判定线（模型会自己编一个）"
    rels = {(r["from_col"], r["to_col"]) for r in preset["relations"]}
    assert ("port_blow_hit.decl_no", "port_declaration.decl_no") in rels, (
        "命中表必须按**单号**关联报关单（没有 decl_id 这一列）")
    assert "前 6 位" in terms["HS编码"]["definition"], "HS 口径没写归并位数"


# ── 表 / 列存在性 ─────────────────────────────────────────────────────

def test_预设引用的表与列都真实存在():
    """🔴 写错列名的表现是「装包成功、查询报错」，而 `/execute` 还会吞成空数据。"""
    text = _text(_preset())
    refs = COL_REF.findall(text)
    assert refs, "一条 `表.列` 都没扫到 —— 判据本身失效了"
    bad_table = sorted({t for t, _ in refs} - set(SCHEMA))
    assert not bad_table, f"预设里出现不存在的表：{bad_table}"
    bad_cols = sorted((t, c) for t, c in refs if c not in SCHEMA[t])
    assert not bad_cols, f"预设里出现不存在的列：{bad_cols}"

    for t in _preset()["terms"]:
        frag = (t.get("sql_fragment") or "").strip()
        if not frag:
            continue
        m = re.match(r"^FROM\s+(port_[a-z_]+)$", frag)
        assert m, f"术语 {t['name']} 的 sql_fragment 形状不对：{frag!r}"
        assert m.group(1) in SCHEMA, f"术语 {t['name']} 指向不存在的表 {m.group(1)}"


def test_关联两端都是本库的列():
    for r in _preset()["relations"]:
        for key in ("from_col", "to_col"):
            t, _, c = r[key].partition(".")
            assert t in SCHEMA and c in SCHEMA[t], f"关联列不存在：{r[key]}"


# ── 装包链路 ─────────────────────────────────────────────────────────

def test_装港口包能写进三段内容():
    """装完从库里**读回来**：`SemanticStore` 是进程级单例，复用租户名会假绿。"""
    from octoever.models.base import init_meta_db
    from octoever.semantic import store as S
    from octoever.skill_packs.installer import install
    from octoever.utils.tenant_store import get_tenant_store

    init_meta_db()
    tid = "t_sem_port_install"
    get_tenant_store().create(tid, "港口装包", "")
    preset = _preset()
    try:
        S._stores.pop(tid, None)
        res = install(tid, "port")
        assert res is not None and res["version"] == "1.0.0"
        assert res["added"]["terms"] == len(preset["terms"])
        assert res["added"]["metrics"] == len(preset["metrics"])
        assert res["added"]["relations"] == len(preset["relations"])
        store = S.get_semantic_store(tid)
        store.ensure_loaded()
        got = {(r.from_col, r.to_col) for r in store.relations}
        want = {(r["from_col"], r["to_col"]) for r in preset["relations"]}
        assert want <= got, f"关联没装进去：{sorted(want - got)}"
        assert {t.pack_id for t in store.terms} == {"port"}, (
            "包行没带 pack_id ⇒ 卸载按包删时删不到（静默 0 条）")
    finally:
        S._stores.pop(tid, None)


MUTATIONS = [
    ("S1 关联列名写错（装包成功、查询报错）",
     "src/octoever/semantic/presets.py",
     '"from_col": "port_blow_hit.decl_no", "to_col": "port_declaration.decl_no"',
     '"from_col": "port_blow_hit.decl_id", "to_col": "port_declaration.decl_no"',
     "tests/test_semantic_port_preset.py::test_预设引用的表与列都真实存在"),

    ("S2 低报判定线从 30% 改成 50%（与领域包两套口径）",
     "src/octoever/semantic/presets.py",
     '"expr": "SUM(CASE WHEN port_declaration.unit_price < port_goods.base_price * 0.7 THEN 1 ELSE 0 END) / COUNT(*) * 100"',
     '"expr": "SUM(CASE WHEN port_declaration.unit_price < port_goods.base_price * 0.5 THEN 1 ELSE 0 END) / COUNT(*) * 100"',
     "tests/test_semantic_port_preset.py::test_港口包与领域包同口径"),

    ("S3 技能包 pack_id 与领域包脱钩（开屏核对红条、卸载删错包）",
     "src/octoever/skill_packs/catalog.py",
     '"港口": {"pack_id": "port", "version": "1.0.0"',
     '"港口": {"pack_id": "port-v2", "version": "1.0.0"',
     "tests/test_semantic_port_preset.py::test_港口预设与技能包目录都已登记"),
]
