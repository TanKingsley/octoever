"""O-12 · 自修复开关 + 重试上限（`sql_fix_enabled` / `sql_fix_max_retries`）。

此前 `_repair_and_fix` 里 `retry_count = 1` 是**硬编码**：没有开关、没有上限、不区分
「这次要不要修」。开关必须判在**函数内部** —— 它被「多候选」与「缓存命中重生成」两条路
共用，写在两个调用点就会漏掉缓存那条。

⚠️ **这不是熔断**：开关是人按的；熔断是「连续失败自动打开 + 冷却 + 半开试探」⇒ 账本 O-15。

判据（各配必红变异，见文件末 `MUTATIONS`）：
① 关掉后**不再走 LLM 修复**，但**规则表名修复仍在**；
② 默认（开 + 1 次）与历史行为逐字节一致：只调一次 `fix_sql`、`retry_count==1`；
③ 上限 2 ⇒ 第一轮修不好会再修一次（且第二轮用的是第一轮的产出）；
④ 注册表里两个字段都有 `desc`（配置页要显示解释，缺 desc ⇒ 闸门红）、可写、热生效。
"""

from __future__ import annotations

import pytest

from octoever.config import settings
from octoever.llm.base import GenerationResult

GOOD_SQL = "SELECT id FROM users"


class _Validation:
    def __init__(self, ok: bool, errors=()):
        self.is_valid = ok
        self.errors = list(errors)


class _Validator:
    """`rule_sql=None` ⇒ 规则修复不产出（直接进 LLM 那段）。"""

    def __init__(self, rule_sql: str | None = None, valid=(GOOD_SQL,)):
        self.rule_sql = rule_sql
        self.valid = set(valid)
        self.rule_calls = 0
        self.validated: list[str] = []

    # `unknown_tables`（O-6）/ `column_roles`（O-9）是可选形参：替身跟真 API 同形即可，
    # 本组不关心它们。
    def repair_tables(self, sql, table_names, unknown_tables=None):
        self.rule_calls += 1
        return self.rule_sql

    def validate(self, sql, table_names, columns, unknown_tables=None, column_roles=None):
        self.validated.append(sql)
        return _Validation(sql in self.valid, ["字段 'bad' 不存在"])


class _Engine:
    def __init__(self, outputs=()):
        self.outputs = list(outputs)
        self.calls: list[str] = []

    async def fix_sql(self, *, sql, error_message, schema_prompt, on_chunk=None):
        self.calls.append(sql)
        out = self.outputs.pop(0) if self.outputs else sql
        return GenerationResult(sql=out, tokens_used=0, model="fix")


@pytest.fixture(autouse=True)
def _no_schema_annotations(monkeypatch):
    """`_build_fix_schema` 会去读字段标注（落盘 IO）—— 本组只关心开关，换成常量。"""
    from octoever.api import pipeline as P
    monkeypatch.setattr(P, "_build_fix_schema", lambda *a, **k: "SCHEMA")


async def _run(validator, engine):
    from octoever.api import pipeline as P

    return await P._repair_and_fix(
        engine=engine,
        validator=validator,
        gen_result=GenerationResult(sql="SELECT bad FROM users", tokens_used=0, model="m"),
        validation=_Validation(False, ["字段 'bad' 不存在"]),
        schema_table_names={"users"},
        schema_columns={"users": {"id"}},
        schema_prompt="SCHEMA",
        tenant_id="t1",
        request_id="rid-o12",
    )


@pytest.mark.asyncio
async def test_disabled_skips_llm_but_keeps_rule_repair(monkeypatch):
    """🔴 判据①：关掉只关 **LLM 那半**，规则表名修复照跑。

    变异：闸门写成 `if not validation.is_valid:`（不看 retry_count）⇒ 本条红。
    """
    monkeypatch.setattr(settings, "sql_fix_enabled", False)
    validator = _Validator(rule_sql="SELECT still_bad FROM users")   # 规则修了但还不合法
    engine = _Engine([GOOD_SQL])

    gen_result, validation, retries = await _run(validator, engine)

    assert validator.rule_calls == 1, "规则修复不能被开关关掉"
    assert engine.calls == [], "关掉后不许再调 fix_sql"
    assert retries == 0, "没进修复路径 ⇒ was_fixed 必须是 False"
    assert not validation.is_valid
    assert gen_result.sql == "SELECT still_bad FROM users"


@pytest.mark.asyncio
async def test_default_is_one_llm_fix(monkeypatch):
    """🔴 判据②：默认「开 + 1 次」= 历史行为（只调一次、retry_count=1）。"""
    monkeypatch.setattr(settings, "sql_fix_enabled", True)
    monkeypatch.setattr(settings, "sql_fix_max_retries", 1)
    validator = _Validator()                       # 规则不产出 ⇒ 交给 LLM
    engine = _Engine([GOOD_SQL])

    gen_result, validation, retries = await _run(validator, engine)

    assert engine.calls == ["SELECT bad FROM users"]
    assert retries == 1
    assert validation.is_valid and gen_result.sql == GOOD_SQL


@pytest.mark.asyncio
async def test_max_retries_two_runs_twice(monkeypatch):
    """🔴 判据③：上限 2 ⇒ 第一轮仍不合法时再修一次，且第二轮基于第一轮的产出。

    变异：`range(max_retries)` → `range(1)`（或 `max_retries = 1` 硬编码）⇒ 本条红。
    """
    monkeypatch.setattr(settings, "sql_fix_max_retries", 2)
    validator = _Validator()
    engine = _Engine(["SELECT bad2 FROM users", GOOD_SQL])

    gen_result, validation, retries = await _run(validator, engine)

    assert engine.calls == ["SELECT bad FROM users", "SELECT bad2 FROM users"]
    assert validation.is_valid and gen_result.sql == GOOD_SQL


@pytest.mark.asyncio
async def test_max_retries_zero_equals_disabled(monkeypatch):
    """上限 0 与关掉等价（两条路都能停，⛔ 别只认布尔那个）。"""
    monkeypatch.setattr(settings, "sql_fix_enabled", True)
    monkeypatch.setattr(settings, "sql_fix_max_retries", 0)
    validator = _Validator()
    engine = _Engine([GOOD_SQL])

    _gen, validation, retries = await _run(validator, engine)

    assert engine.calls == [] and retries == 0 and not validation.is_valid


def test_registry_entries_are_complete():
    """🔴 判据④：新字段进注册表要有 `desc`、可写、`hot`。

    变异：把 `sql_fix_max_retries` 的 desc 改成空串 ⇒ 本条红（配置页会显示一行没有解释的输入框）。
    """
    from octoever.config import Settings
    from octoever import settings_registry as R

    specs = R.build_registry(list(Settings.model_fields))
    for name in ("sql_fix_enabled", "sql_fix_max_retries"):
        spec = specs[name]
        assert spec.desc, f"{name} 缺 desc"
        assert spec.group == "query" and spec.writable and spec.apply == "hot"


# 变异清单（`scripts/mutate.py` 只跑「判据自带 MUTATIONS」的文件）。
MUTATIONS = [
    ("V1 闸门不看 retry_count（关掉后仍走 LLM 修复）",
     "src/octoever/api/pipeline.py",
     "    if not validation.is_valid and retry_count:\n",
     "    if not validation.is_valid:  # 变异：不看开关\n",
     "tests/test_sql_repair_switch.py::test_disabled_skips_llm_but_keeps_rule_repair"),

    ("V2 上限硬编码成 1（配了 2 也只修一次）",
     "src/octoever/api/pipeline.py",
     "        for _attempt in range(max_retries):\n",
     "        for _attempt in range(1):  # 变异：忽略上限\n",
     "tests/test_sql_repair_switch.py::test_max_retries_two_runs_twice"),

    ("V3 新字段没写 desc（配置页解释为空）",
     "src/octoever/settings_registry.py",
     "    \"sql_fix_max_retries\": \"单次请求最多几轮 LLM 修复（1 = 历史行为；0 等价于关）\",\n",
     "    \"sql_fix_max_retries\": \"\",\n",
     "tests/test_sql_repair_switch.py::test_registry_entries_are_complete"),
]
