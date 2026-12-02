"""指标 taxonomy 虚拟维度：按已批准映射 roll-up，未映射单独成桶。"""
from __future__ import annotations

from octoever.utils import taxonomy_metric as T


TABLE = {
    "1": "刑事/诈骗/刷单返利/虚假兼职",
    "2": "刑事/诈骗/刷单返利/其他",
    "3": "刑事/盗窃/入户盗窃/撬门",
    "4": "行政/治安/盗窃/入户盗窃",
}


def test_split_dimensions_only_single_taxonomy() -> None:
    assert T.split_dimensions(["taxonomy_l2"]) == (2, "taxonomy_l2")
    assert T.split_dimensions(["taxonomy_l2", "police_unit"]) == (0, "")
    assert T.split_dimensions(["police_unit"]) == (0, "")


def test_aggregate_levels_and_unmapped() -> None:
    cols, rows, info = T.aggregate(
        ["case_type", "metric_value"],
        [["1", 10], ["2", 5], ["3", 3], ["99", 2]],
        level=2, table=TABLE, dim_name="taxonomy_l2")
    assert cols == ["taxonomy_l2", "metric_value"]
    assert rows == [["刑事/诈骗", 15], ["刑事/盗窃", 3],
                    [T.UNMAPPED, 2]]
    assert info["mapped_rows"] == 3 and info["unmapped_rows"] == 1
    assert info["mapping_fingerprint"]


def test_aggregate_deeper_level_and_share() -> None:
    _cols, rows, info = T.aggregate(
        ["case_type", "metric_value"],
        [["1", 10], ["2", 5], ["4", 3]],
        level=4, table=TABLE, dim_name="taxonomy_l4")
    assert rows[0] == ["刑事/诈骗/刷单返利/虚假兼职", 10]
    assert ["行政/治安/盗窃/入户盗窃", 3] in rows
    assert info["level"] == 4
