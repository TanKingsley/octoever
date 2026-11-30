# 类型 fixture（B0-V0）

合成数据，只用于验证语义类型组与类型门。

```bash
.venv/bin/python scripts/make_type_fixture.py

# A. 有 group_hint（B0 治理路径）
.venv/bin/python scripts/type_governance_csv.py import \
  --csv scripts/type_fixture/governance.csv \
  --out scripts/type_fixture/governance.json
.venv/bin/python scripts/type_governance_csv.py group \
  --map scripts/type_fixture/governance.json \
  --truth scripts/type_fixture/truth.json \
  --cases-json scripts/type_fixture/cases.json \
  --high 0.90 --low 0.75 --json-out /tmp/fixture_hint.json

# B. 无 group_hint（B1 embedding 路径）
.venv/bin/python scripts/type_governance_csv.py import \
  --csv scripts/type_fixture/governance_no_hints.csv \
  --out scripts/type_fixture/governance_no_hints.json
.venv/bin/python scripts/type_governance_csv.py group \
  --map scripts/type_fixture/governance_no_hints.json \
  --truth scripts/type_fixture/truth.json \
  --cases-json scripts/type_fixture/cases.json \
  --high 0.90 --low 0.75 --json-out /tmp/fixture_semantic.json
```

A 组验证 B0 `group_hint` 路径；B 组把 hint 清空，验证 B1 embedding 兜底。

- `hint_groups`：B0 已批 group_hint 的码，直接按大类分组（优先）；
- `semantic_groups`：只给无 group_hint 的码做 embedding 分组（兜底）；
- `positive_gate_recall`：同组跨子类码对有多少被类型门放行；
- `hard_negative_gate_pass_rate`：表面词相近但不同组的码对有多少被误放行；
- `grey_pairs`：余弦落在 low~high 的对，需人工/小模型仲裁。
