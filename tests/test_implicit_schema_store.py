"""隐性 Schema：按 L2 规范名解析、L3 合并、内容指纹随值域变化。"""
from __future__ import annotations

import pytest

from octoever.entity_graph import implicit_schema_store as S


def _patch_path(monkeypatch, tmp_path):
    monkeypatch.setattr(S, "_path", lambda _pack: tmp_path / "schema.json")


def test_missing_file_falls_back_to_generic(monkeypatch, tmp_path) -> None:
    _patch_path(monkeypatch, tmp_path)
    schema_id, version, keys = S.resolve_schema({"taxonomy_path": ""})
    assert schema_id.endswith("/generic") and version
    assert "case_l3" in keys and keys["case_l3"][1]


def test_l2_alias_and_shared_schema(monkeypatch, tmp_path) -> None:
    _patch_path(monkeypatch, tmp_path)
    assert S.canonical_l2("侵犯公民人身权利、民主权利") == "侵犯人身权利"
    assert S.canonical_l2("危害公共安全") == "公共安全"
    keys = {"case_l3": {"label": "案由", "values": ["盗窃", "其他"]}}
    saved = S.save_l2_schema("侵犯财产权利", label="侵犯财产权利", keys=keys)
    assert saved["version"]
    schema_id, version, resolved = S.resolve_schema({
        "taxonomy_path": "刑事类警情/侵犯财产权利/电信网络诈骗/刷单返利"})
    assert schema_id.endswith("/l2:侵犯财产权利")
    assert resolved["case_l3"][1] == ("盗窃", "其他")
    assert version == saved["version"]
    # 行政侧同名 L2 也用同一份。
    admin_id, _v, _keys = S.resolve_schema({
        "taxonomy_path": "行政（治安）类警情/侵犯财产权利/盗窃"})
    assert admin_id == schema_id
    # 未配置 L2 ⇒ generic，不串 schema。
    generic_id, _v, _keys = S.resolve_schema({
        "taxonomy_path": "刑事类警情/破坏市场经济秩序/金融诈骗"})
    assert generic_id.endswith("/generic")


def test_l3_options_merge_criminal_and_admin() -> None:
    values = S.l3_options("侵犯财产权利")
    if not values:
        pytest.skip("taxonomy 主数据未安装")
    assert "盗窃" in values and "电信网络诈骗" in values
    assert values.count("其他") == 1


def test_common_l2_has_tailored_defaults_and_auto_l3() -> None:
    options = {o["name"]: o for o in S.common_l2_options()}
    assert "侵犯财产权利" in options
    keys = options["侵犯财产权利"]["keys"]
    assert keys["case_l3"]["label"] == "案由"
    assert "盗窃" in keys["case_l3"]["values"]
    assert "撬锁工具" in keys["tool"]["values"]
    assert "script" not in keys


def test_fingerprint_changes_when_any_value_changes(monkeypatch, tmp_path) -> None:
    _patch_path(monkeypatch, tmp_path)
    a = {"case_l3": {"label": "类型", "values": ["盗窃", "其他"]}}
    b = {"case_l3": {"label": "类型", "values": ["盗窃", "电信网络诈骗"]}}
    assert S.schema_fingerprint(a) != S.schema_fingerprint(b)
