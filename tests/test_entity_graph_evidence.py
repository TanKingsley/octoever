"""E2 证据包导出：`done` 载荷 → zip（摘要 + 图 + 步骤 + manifest）。

本文件钉四条**静默失效**面：

1. **包与屏不一致**：导出侧若"顺手纠正"stats，屏上是 6 点、包里是 5 点，
   没有任何一处报错 —— 所以要用一组**故意对不上**的 stats 证明它是照抄的。
2. **CSV 被模型写的文本打歪**：purpose/sql 里的逗号、引号、换行必须原样往返，
   否则步骤表少列、错列，Excel 打开看不出错。
3. **脱敏标记是谎话**：本批**不做内容替换**（替换后就不是同一份证据），
   manifest 必须如实写「未脱敏 + 为什么」；将来有人偷偷加替换，这条会红。
4. **409/500 混用**：超限/缺字段是调用方问题，必须是 400（带可读的话），
   ⛔ 不能是 500。
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from octoever.entity_graph import evidence

JWT_SECRET = "test-secret-for-entity-graph-evidence-0123456789"


def _payload(**over) -> dict:
    base = {
        "termination": {"reason": "complete", "message": "模型自报完成"},
        "summary": "共发现 5 个共用设备的客户",
        "stats": {"nodes": 6, "edges": 5, "custom_edges": 0, "unresolved": 0,
                  "steps_used": 1, "elapsed_ms": 40},
        "truncated": {"nodes": False, "edges": False},
        "graph": {
            "nodes": [{"id": "customer:1", "type": "customer", "label": "1"}],
            "edges": [{"id": "e1", "kind": "shares_device", "source": "customer:1",
                       "target": "customer:2", "attrs": {"cnt": 10}}],
            "counts": {"nodes": 1, "edges": 1, "custom_edges": 0, "unresolved": 0},
            "truncated": {"nodes": False, "edges": False},
        },
        "steps": [{"step_id": 1, "state": "ok", "purpose": "查共用设备",
                   "sql": "SELECT 1", "row_count": 5, "elapsed_ms": 39,
                   "llm_ms": 0, "advanced": True, "advances_depth": True}],
        "brief": "# 研判图谱 · 取证摘要\n\n- 问题：谁共用设备\n",
    }
    base.update(over)
    return base


def _unzip(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


# ---------------------------------------------------------------- 包结构


def test_包内四个文件与manifest逐字节对齐():
    name, data = evidence.build_zip(_payload(), exported_by="分析员A",
                                    tenant_id="default")
    assert name.startswith("entity-graph-evidence-") and name.endswith(".zip")
    files = _unzip(data)
    assert set(files) == {"brief.md", "graph.json", "steps.csv", "manifest.json"}

    manifest = json.loads(files["manifest.json"])
    assert manifest["format"] == evidence.FORMAT
    assert manifest["format_version"] == evidence.FORMAT_VERSION
    assert manifest["exported_by"] == "分析员A"
    assert manifest["tenant_id"] == "default"
    assert manifest["termination"]["reason"] == "complete"
    got = {f["name"]: f for f in manifest["files"]}
    assert set(got) == {"brief.md", "graph.json", "steps.csv"}
    for n, rec in got.items():
        assert rec["bytes"] == len(files[n]), n
        assert rec["sha256"] == hashlib.sha256(files[n]).hexdigest(), n


def test_摘要照抄载荷():
    brief = "# 研判图谱 · 取证摘要\n\n- 问题：谁共用设备\n"
    _, data = evidence.build_zip(_payload(brief=brief))
    assert _unzip(data)["brief.md"].decode("utf-8") == brief


def test_载荷没有摘要时如实说明而不是编一份():
    _, data = evidence.build_zip(_payload(brief=""))
    text = _unzip(data)["brief.md"].decode("utf-8")
    assert "未携带取证摘要" in text
    assert "谁共用设备" not in text


# ---------------------------------------------------------------- 照抄不重算


def test_stats照抄载荷不重算():
    """stats 与 graph.counts 故意对不上 —— 导出必须原样照抄（见模块头「为什么不重算」）。"""
    p = _payload()
    p["stats"] = dict(p["stats"], nodes=999, edges=888)
    _, data = evidence.build_zip(p)
    manifest = json.loads(_unzip(data)["manifest.json"])
    assert manifest["stats"]["nodes"] == 999
    assert manifest["stats"]["edges"] == 888
    assert manifest["counts"]["nodes"] == 1, "counts 也不许被 stats 覆盖"


def test_图与步骤原样进包():
    p = _payload()
    files = _unzip(evidence.build_zip(p)[1])
    graph_doc = json.loads(files["graph.json"])
    assert graph_doc["graph"] == p["graph"]
    assert graph_doc["meta"]["stats"] == p["stats"]
    assert json.loads(files["manifest.json"])["step_count"] == len(p["steps"])


def test_取数值按统一口径序列化():
    """`Decimal` / `date` 会出现在节点边属性里（MySQL DECIMAL/DATE）—— 编不了就是整包失败。"""
    p = _payload()
    p["graph"]["edges"][0]["attrs"] = {"amt": Decimal("1200.50"), "on": date(2026, 11, 19)}
    files = _unzip(evidence.build_zip(p)[1])
    attrs = json.loads(files["graph.json"])["graph"]["edges"][0]["attrs"]
    assert attrs == {"amt": 1200.5, "on": "2026-11-19"}


# ---------------------------------------------------------------- CSV


def test_步骤CSV原样往返模型的脏文本():
    p = _payload(steps=[{
        "step_id": 7, "state": "ok", "purpose": '查, "谁"\n共用设备',
        "sql": 'SELECT "a,b"\nFROM t', "row_count": 3, "elapsed_ms": 12,
        "llm_ms": 9, "advanced": True, "advances_depth": False,
    }])
    raw = _unzip(evidence.build_zip(p)[1])["steps.csv"]
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows[0] == list(evidence._STEP_COLUMNS)
    assert len(rows) == 2
    got = dict(zip(rows[0], rows[1], strict=True))
    assert got["purpose"] == '查, "谁"\n共用设备'
    assert got["sql"] == 'SELECT "a,b"\nFROM t'
    assert got["step_id"] == "7"


# ---------------------------------------------------------------- 脱敏标记


def test_manifest如实标记未脱敏():
    manifest = json.loads(_unzip(evidence.build_zip(_payload())[1])["manifest.json"])
    masking = manifest["masking"]
    assert masking["applied"] == []
    assert set(masking["not_applied"]) == {"graph.json", "steps.csv", "brief.md"}
    assert "与屏上口径一致" in masking["reason"]


# ---------------------------------------------------------------- 载荷校验


@pytest.mark.parametrize("missing", ["termination", "stats", "graph", "steps"])
def test_缺关键字段一律PayloadError(missing):
    p = _payload()
    p.pop(missing)
    with pytest.raises(evidence.PayloadError) as ei:
        evidence.build_zip(p)
    assert missing in str(ei.value)


def test_载荷不是对象():
    with pytest.raises(evidence.PayloadError):
        evidence.build_zip(["not", "a", "dict"])


def test_超过大小上限拒绝(monkeypatch):
    monkeypatch.setattr(evidence, "MAX_PAYLOAD_BYTES", 200)
    with pytest.raises(evidence.PayloadError) as ei:
        evidence.build_zip(_payload())
    assert "上限" in str(ei.value)


def test_文件名纯ASCII():
    name = evidence.export_filename(datetime(2026, 11, 19, 10, 30, tzinfo=UTC))
    assert name == "entity-graph-evidence-20261119_1030.zip"


# ---------------------------------------------------------------- HTTP 面


@pytest.fixture(autouse=True)
def _jwt(monkeypatch):
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret", JWT_SECRET)


def _client(role: str = "analyst"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    username = f"ege_{role}"
    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def test_导出端点回zip并写审计():
    from octoever.utils.audit_log import get_audit_log

    r = _client().post("/api/v1/entity-graph/export", json=_payload())
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    files = _unzip(r.content)
    assert "manifest.json" in files
    assert json.loads(files["manifest.json"])["termination"]["reason"] == "complete"

    actions = [getattr(x, "action", "") for x in get_audit_log().list(limit=200)]
    assert "entity_graph.export" in actions, "导出不写审计 = 敏感数据出口无痕"


def test_导出端点缺字段是400不是500():
    bad = _payload()
    bad.pop("graph")
    r = _client().post("/api/v1/entity-graph/export", json=bad)
    assert r.status_code == 400
    assert "graph" in r.json()["detail"]


def test_导出端点要登录():
    from fastapi.testclient import TestClient

    from octoever.main import app

    r = TestClient(app).post("/api/v1/entity-graph/export", json=_payload())
    assert r.status_code in (401, 403)


# ------------------------------------------------- 回放卡：部分证据包（v3）


def test_回放卡部分载荷在manifest里如实标记缺步骤():
    """刷新/切线程后的卡只有图 + 统计 + 摘要，没有逐步明细也能导出 ——
    但包里**必须自己说出**缺步骤：`steps_complete: false` + 原因。
    ⛔ 只留 `step_count: 0` 会被读成"一步都没跑"，而 `stats.steps_used` 明明写着几步。"""
    _, data = evidence.build_zip(_payload(steps=[], steps_missing=True))
    files = _unzip(data)
    manifest = json.loads(files["manifest.json"])
    assert manifest["format_version"] == 3
    assert manifest["steps_complete"] is False
    assert "没有逐步明细" in manifest["steps_missing_reason"]
    assert manifest["stats"]["steps_used"] == 1   # 照抄，⛔ 不重算
    assert manifest["step_count"] == 0
    # 步骤表**只有表头**：⛔ 不编任何一行占位
    lines = files["steps.csv"].decode("utf-8-sig").strip().splitlines()
    assert lines == [",".join(evidence._STEP_COLUMNS)]
    # 摘要照抄（回放卡也要把摘要带进包）
    assert "谁共用设备" in files["brief.md"].decode("utf-8")


def test_完整包不标缺步骤():
    _, data = evidence.build_zip(_payload())
    manifest = json.loads(_unzip(data)["manifest.json"])
    assert manifest["steps_complete"] is True
    assert manifest["steps_missing_reason"] == ""


@pytest.mark.parametrize("bad", ["yes", 1, None])
def test_steps_missing必须是布尔值(bad):
    """形状上 `steps: []` 与"真的没跑过"分不开 ⇒ 缺步骤只认显式声明，
    所以这个键的类型必须验死（字符串/数字/None 一律 400，⛔ 当 false 放过）。"""
    with pytest.raises(evidence.PayloadError):
        evidence.validate_payload(_payload(steps_missing=bad))
