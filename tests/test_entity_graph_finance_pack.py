"""E1b：第二个领域（金融）。

验收的是那句话：**加一个领域 = 加一个包文件**（+ `__init__.py` 一行登记）。
本文件同时钉住三件事：

1. 金融包真的进了注册表，且切换后**校验/图例/提示词**一起换（不是只有图例换）；
2. 体检按金融包的主表/码表口径判缺，降级仍然记 `unknown`；
3. 零硬编码闸门豁免 `*_pack.py`，但**同目录的逻辑模块照样被拦** ——
   豁免按文件名、不按目录；按目录豁免等于把闸门拆了。
"""

from __future__ import annotations

import importlib.util
import pathlib

import pytest

from octoever.entity_graph import doctor, domain_pack, finance_pack, prompt, vocab
from octoever.entity_graph.gates import SchemaSnapshot
from tests.eg_eval_harness import check
from tests.eval.finance_cases import CASES

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACK = finance_pack.FINANCE_PACK


# ---------------------------------------------------------------- 注册 / 切换


def test_金融包已登记且默认包不受影响():
    assert domain_pack.get_pack("finance") is PACK
    assert "finance" in domain_pack.pack_ids()
    assert domain_pack.get_pack(None) is domain_pack.DEFAULT_PACK
    assert domain_pack.DEFAULT_PACK.pack_id == "public-security"


def test_切换金融包后校验图例一起换():
    token = vocab.set_pack(PACK)
    try:
        assert vocab.node_type("customer") is not None
        assert vocab.node_type("phone") is None, "公安词表不能留在金融包下面"
        assert vocab.check_edge("transfers", "account", "account") is None
        assert vocab.check_edge("holds_account", "customer", "account") is None
        assert vocab.check_edge("holds_account", "account", "customer") is not None, (
            "方向反了必须拒 —— 金融包的边是有向的")
        assert vocab.check_edge("calls", "phone", "phone") is not None
        assert [n["key"] for n in vocab.legend()["nodes"]] == [n.key for n in PACK.nodes]
    finally:
        vocab.reset_pack(token)
    assert vocab.node_type("suspect") is not None


def test_提示词里是金融实体与关系():
    token = vocab.set_pack(PACK)
    try:
        text = prompt.system_prompt(
            schema=SchemaSnapshot(table_names={"fin_txn"}, columns={"fin_txn": {"amount"}}),
            seeds=[{"id": "customer:C000001", "type": "customer"}], depth=2, steps=4)
        for word in ("客户", "账户", "风险事件", "transfers（转账）", "shares_device（共用设备）"):
            assert word in text, f"金融提示词里缺 {word}"
        assert "phone:" not in text, "公安的 id 前缀漏进了金融提示词"
    finally:
        vocab.reset_pack(token)


# ---------------------------------------------------------------- 体检


def _fin_schema(tables=None, columns=None, **kw) -> SchemaSnapshot:
    base = {
        "fin_customer": {"customer_id", "name"},
        "fin_account": {"account_id", "customer_id"},
        "fin_card": {"card_id", "account_id"},
        "fin_txn": {"txn_id", "from_account_id", "channel_code"},
        "fin_merchant": {"merchant_id"},
        "fin_device": {"device_id"},
        "fin_device_login": {"customer_id", "device_id"},
        "fin_branch": {"branch_id"},
        "fin_product": {"product_id"},
        "fin_holding": {"customer_id", "product_id"},
        "fin_risk_event": {"event_id", "customer_id"},
        "fin_channel_dict": {"channel_code", "channel_name"},
    }
    tbls = set(base) if tables is None else set(tables)
    cols = {k: set(v) for k, v in base.items() if k in tbls}
    if columns is not None:
        cols = {k.lower(): set(v) for k, v in columns.items()}
    return SchemaSnapshot(table_names=tbls, columns=cols, **kw)


def test_体检金融演示库全齐():
    report = doctor.check(_fin_schema(), PACK)
    assert report["status"] == "ok", report
    assert report["missing"] == []
    assert report["checked"] == {"tables": len(PACK.primary_tables), "columns": 1}
    assert report["pack"]["pack_id"] == "finance"


def test_体检金融缺表给下一步动作():
    report = doctor.check(_fin_schema(tables=set(PACK.primary_tables) - {"fin_txn"}), PACK)
    assert report["status"] == "partial"
    assert [m["table"] for m in report["missing"]] == ["fin_txn"]
    assert "seed_demo_finance_db" in report["missing"][0]["action"] or \
        report["missing"][0]["action"]


def test_体检金融码表列缺失提列级权限():
    report = doctor.check(_fin_schema(columns={
        **{t: [] for t in PACK.primary_tables},
        "fin_txn": [], "fin_channel_dict": ["channel_code"],
    }), PACK)
    assert report["status"] == "partial"
    hit = [m for m in report["missing"] if m.get("column") == "channel_code"]
    assert hit and "列级权限" in hit[0]["action"]


def test_体检金融降级记未知():
    report = doctor.check(
        SchemaSnapshot(degraded={"reason": "schema_unavailable", "tables": []}), PACK)
    assert report["status"] == "unknown"
    assert report["missing"] == []


# ---------------------------------------------------------------- 闸门豁免


def _load_gate():
    spec = importlib.util.spec_from_file_location(
        "check_no_hardcoded_tables", ROOT / "scripts" / "check_no_hardcoded_tables.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tree(tmp_path, files: dict[str, str]) -> pathlib.Path:
    base = tmp_path / "src" / "octoever" / "entity_graph"
    base.mkdir(parents=True)
    for name, body in files.items():
        (base / name).write_text(body, encoding="utf-8")
    return tmp_path


def test_闸门豁免所有包文件(tmp_path):
    gate = _load_gate()
    root = _tree(tmp_path, {
        "domain_pack.py": 'T = ("fin_txn",)\n',
        "finance_pack.py": 'T = ("fin_txn",)\n',
    })
    assert gate.main(["--root", str(root)]) == 0


def test_闸门不豁免同目录的逻辑模块(tmp_path, capsys):
    gate = _load_gate()
    root = _tree(tmp_path, {
        "finance_pack.py": 'T = ("fin_txn",)\n',
        "gates.py": 'X = "fin_txn"\n',
    })
    assert gate.main(["--root", str(root)]) == 1
    out = capsys.readouterr()
    assert "gates.py" in out.out and "fin_txn" in out.out
    assert "finance_pack.py" not in out.out, "包文件本身不该被报出来"


def test_闸门真实仓库零命中():
    gate = _load_gate()
    assert gate.main(["--root", str(ROOT)]) == 0


# ---------------------------------------------------------------- 语义层表关联

def test_金融语义包的表关联与研判包同源():
    """🔴 两个「金融包」是两份数据（`semantic/presets.py` 与 `entity_graph/finance_pack.py`），
    漂移不报错 —— 症状是「研判提示词里有 `fin_txn`，但语义层提示的 JOIN 指向别的表」。
    这里钉住：预设里的关联**只许指向研判包的主表**，且码表那条两边逐字一致。"""
    from octoever.semantic.presets import INDUSTRY_PRESETS

    rels = INDUSTRY_PRESETS["金融"]["relations"]
    assert len(rels) == 8
    tables = set(PACK.primary_tables)
    for r in rels:
        for side in ("from_col", "to_col"):
            table = r[side].split(".", 1)[0]
            assert table in tables, f"预设关联指向了研判包没有的表：{r[side]}"
        assert r["join_type"] == "LEFT JOIN" and r["description"]

    pair = ("fin_txn.channel_code", "fin_channel_dict.channel_code")
    assert (pair[0], pair[1]) in {(r["from_col"], r["to_col"]) for r in rels}
    assert PACK.dict_bindings[0] == ("fin_txn", "channel_code",
                                     "fin_channel_dict", "channel_code"), (
        "体检的码表接线与语义层关联指的不是同一对列 ⇒ 一处改了口径另一处没跟")


def test_金融包升版本以便存量空间能更新():
    """内容变了必须升 `PACK_META` 版本：否则已装空间不显示「可更新」，补不到表关联。"""
    from octoever.skill_packs.catalog import PACK_META

    assert PACK_META["金融"]["version"] == "1.1.0"
    assert PACK_META["金融"]["pack_id"] == "finance"


def test_安装金融包会写进表关联():
    """装包链路本身也要能消化 relations（不是只认 terms/metrics）。

    🔴 租户名每个用例唯一 + 收尾 `_stores.pop`：`SemanticStore` 是**进程级单例**，
    复用名字会让上一条用例装进去的行把这一条弄成假绿（第一次装就「全是跳过」）。
    """
    from octoever.semantic import store as S
    from octoever.semantic.presets import INDUSTRY_PRESETS
    from octoever.skill_packs.catalog import PACK_META
    from octoever.skill_packs.installer import install
    from octoever.utils.tenant_store import get_tenant_store

    tid = "t_eg_fin_install"
    get_tenant_store().create(tid, "E1b 金融装包", "")
    try:
        store = S.get_semantic_store(tid)
        res = install(tid, "finance")
        assert res is not None and res["version"] == PACK_META["金融"]["version"]
        assert res["added"]["relations"] == len(INDUSTRY_PRESETS["金融"]["relations"])
        got = {(r.from_col, r.to_col) for r in store.relations}
        want = {(r["from_col"], r["to_col"]) for r in INDUSTRY_PRESETS["金融"]["relations"]}
        assert want <= got, f"没装进去：{sorted(want - got)}"
    finally:
        S._stores.pop(tid, None)


# ---------------------------------------------------------------- 领域题


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_研判金融题(case):
    result = check(case)
    assert result.ok, "\n".join(result.failures)
