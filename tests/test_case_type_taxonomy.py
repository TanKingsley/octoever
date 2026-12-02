"""警情类型主数据解析：层级 / 稳定 id / behavior_key / linkable / 版本指纹。"""

from __future__ import annotations

from octoever.utils.case_type_taxonomy import load_file, parse

RAW = {
    "case_mapping_dict": {
        "刑事类警情": {
            "侵犯财产权利": {
                "电信网络诈骗": ["刷单返利", "冒充电商物流客服"],
                "盗窃": ["入户盗窃", "其他刑事类盗窃"],
            },
        },
        "行政（治安）类警情": {
            "侵犯财产权利": {
                "盗窃": ["入户盗窃"],
            },
        },
        "道路交通类警情": {
            "交通事故": {
                "道路交通事故": ["单方事故"],
            },
        },
    },
}


def _by_label(tax, label: str) -> dict:
    hits = [n for n in tax.nodes.values() if n["name"] == label]
    assert hits, f"没有节点 {label}"
    return hits[0]


def test_parse_keeps_four_levels_and_tree() -> None:
    tax = parse(RAW)
    leaf = _by_label(tax, "刷单返利")
    assert leaf["level"] == 4
    assert leaf["path_label"] == "刑事类警情/侵犯财产权利/电信网络诈骗/刷单返利"
    assert leaf["parent_id"] == _by_label(tax, "电信网络诈骗")["node_id"]
    roots = tax.tree()
    assert [r["name"] for r in roots] == [
        "刑事类警情", "行政（治安）类警情", "道路交通类警情"]
    assert tax.children(_by_label(tax, "电信网络诈骗")["node_id"])[
        0]["name"] == "冒充电商物流客服"


def test_node_id_is_stable_and_path_based() -> None:
    a = parse(RAW)
    b = parse(RAW)
    assert a.version == b.version
    assert _by_label(a, "刷单返利")["node_id"] == _by_label(b, "刷单返利")["node_id"]
    assert _by_label(a, "刷单返利")["node_id"] != _by_label(a, "入户盗窃")["node_id"]


def test_cross_domain_same_leaf_shares_behavior_key() -> None:
    tax = parse(RAW)
    criminal = [n for n in tax.nodes.values()
                if n["path_label"] == "刑事类警情/侵犯财产权利/盗窃/入户盗窃"][0]
    admin = [n for n in tax.nodes.values()
             if n["path_label"] == "行政（治安）类警情/侵犯财产权利/盗窃/入户盗窃"][0]
    assert criminal["behavior_key"] == admin["behavior_key"]
    assert criminal["domain"] != admin["domain"]


def test_linkable_excludes_non_criminal_domains_and_other_buckets() -> None:
    tax = parse(RAW)
    assert _by_label(tax, "刷单返利")["linkable"] is True
    assert _by_label(tax, "单方事故")["linkable"] is False
    assert _by_label(tax, "其他刑事类盗窃")["linkable"] is False


def test_aliases_normalize_names_before_stable_node_id() -> None:
    """别名表先归一、再算 node_id：错字/重复名不应产生第二个节点。"""
    canonical = {
        "case_mapping_dict": {
            "刑事类警情": {"侵犯财产权利": {"电信网络诈骗": ["刷单返利"]}},
        },
    }
    aliased = {
        "case_mapping_dict": {
            "刑事类警情": {"侵犯财产权利": {"电信网络诈骗": ["刷单", "刷单 返利"]}},
        },
        "aliases": {"刷单": "刷单返利", "刷单 返利": "刷单返利"},
    }
    a, b = parse(aliased), parse(canonical)
    assert a.version == b.version, "别名归一后口径应与规范名一致"
    assert [n["name"] for n in a.nodes.values()].count("刷单返利") == 1
    assert all(n["name"] != "刷单" for n in a.nodes.values())
    # 环引用：截断在重复项，⛔ 死循环。
    loop = parse({
        "case_mapping_dict": {"刑事类警情": ["甲"]},
        "aliases": {"甲": "乙", "乙": "甲"},
    })
    assert any(n["name"] == "甲" for n in loop.nodes.values())


def test_missing_file_is_empty_not_crash(tmp_path) -> None:
    tax = load_file(tmp_path / "nope.json")
    assert tax.nodes == {} and tax.version == ""


def test_load_file_tolerates_nbsp_indentation(tmp_path) -> None:
    """办公软件/聊天窗口粘出的缩进常是 NBSP；json.loads 会报第 2 行结构错。"""
    path = tmp_path / "tax.json"
    path.write_text(
        '{\n  "case_mapping_dict": {\n'
        '    "刑事类警情": {}\n  }\n}\n',
        encoding="utf-8")
    tax = load_file(path)
    assert len(tax.nodes) == 1
    assert next(iter(tax.nodes.values()))["name"] == "刑事类警情"


def test_missing_or_bad_shape_is_empty() -> None:
    assert parse({}).nodes == {}
    assert parse({"case_mapping_dict": None}).nodes == {}
