#!/usr/bin/env python3
"""批 0：重点人员数据只读体检。

不写业务库、不调模型。输出人员相关表的列是否存在、行数、关键列非空率、
跨案身份证数量，以及缺列/读失败警告。

用法：
    python scripts/audit_personnel_data.py --tenant default --datasource ds_case
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from octoever.utils.personnel_store import profile_data  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="重点人员数据只读体检")
    parser.add_argument("--tenant", required=True, help="空间/租户 id")
    parser.add_argument("--datasource", required=True, help="业务数据源 id")
    parser.add_argument("--json", action="store_true", help="输出完整 JSON")
    args = parser.parse_args()

    result = profile_data(args.tenant, args.datasource)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    print(f"数据源：{result['datasource_id']}")
    print("表行数：" + ", ".join(
        f"{name}={n}" for name, n in (result.get("summary") or {}).items()))
    for table in result.get("tables") or []:
        if not table.get("available"):
            print(f"- {table['table']}: 不存在/不可见")
            continue
        fields = table.get("fields") or {}
        bits = []
        for key in ("id_card", "phone", "birth", "prior_record",
                    "occupation", "address", "current_address"):
            if key in fields:
                bits.append(f"{key}={fields[key]['rate'] * 100:.1f}%")
        print(f"- {table['table']}: {table['rows']} 行"
              + ("；" + " ".join(bits) if bits else ""))
        if table.get("missing"):
            print("  缺列：" + "、".join(table["missing"]))
    cross = result.get("cross_case_id_cards") or {}
    print("跨案身份证：case_suspect=" + str(cross.get("case_suspect", 0))
          + " case_victim=" + str(cross.get("case_victim", 0)))
    for warning in result.get("warnings") or []:
        print("⚠️ " + warning)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
