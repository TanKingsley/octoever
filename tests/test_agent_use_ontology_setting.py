"""平台配置参数 `agent_use_ontology`：agent 侧本体增强**默认开**、超管可热改。

口径：

1. 🔴 **默认开**（`Settings.agent_use_ontology = True`）。本体增强在 agent 侧是默认能力，
   关掉它是**显式运营动作**，不是缺省。
2. 🔴 它是**平台配置参数**（`settings_registry`：板块「智能调度」›「工具与超时」，
   `apply=hot` + `writable=True`）—— 走「平台配置」页改，⛔ 不是用户个人偏好、
   ⛔ 不是模型入参。
3. 🔴 读点在 `agent/tools.py::_sql_query`，**每次调用现读** ⇒ 改完下一次查数即生效，
   不需要重启（`hot` 档的意义就在这里）。
"""
from __future__ import annotations

import pytest

from octoever.config import Settings, settings
from octoever.settings_registry import build_registry


# ═══════════════════════════════════════════════════════════
# 1. 注册表：它必须真的出现在「平台配置」页
# ═══════════════════════════════════════════════════════════

def test_registered_as_hot_writable_agent_setting():
    spec = build_registry(list(Settings.model_fields))["agent_use_ontology"]

    assert spec.group == "agent", "不在「智能调度」板块 ⇒ 平台配置页不渲染这块"
    assert spec.subgroup == "工具与超时"
    assert spec.apply == "hot", "读点是调用时现读，标成 restart 会误导管理员以为要重启"
    assert spec.writable is True, "不复写白名单 ⇒ 页面上是只读，开关改不动"
    assert spec.desc, "⛔ 闸门 1：每个字段都要有一句人话说明"
    assert spec.secret is False


def test_defaults_to_on():
    assert Settings.model_fields["agent_use_ontology"].default is True
    assert isinstance(settings.agent_use_ontology, bool)


# ═══════════════════════════════════════════════════════════
# 2. 接线：工具把平台配置送进 `NLQueryRequest.use_ontology`
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_sql_query_reads_setting_at_call_time(monkeypatch):
    import octoever.api.pipeline as P
    from octoever.agent.tools import _sql_query
    from tests.test_agent_tools import _ctx

    seen: dict = {}

    async def _fake_run(req, *a, **k):
        seen["use_ontology"] = req.use_ontology
        return {"sql": "SELECT 1", "executed": False, "columns": [], "rows": [],
                "row_count": 0}

    monkeypatch.setattr(P, "run_pipeline", _fake_run)

    # 平台配置关掉 ⇒ 透传 False
    monkeypatch.setattr(settings, "agent_use_ontology", False)
    await _sql_query({"question": "查用户"}, _ctx())
    assert seen["use_ontology"] is False

    # 同一进程不重启、改回来 ⇒ 下一次调用立刻看到（hot 的判据）
    monkeypatch.setattr(settings, "agent_use_ontology", True)
    await _sql_query({"question": "查用户"}, _ctx())
    assert seen["use_ontology"] is True, (
        "工具没读平台配置 —— 「平台配置」页的开关会变成装饰")


# ═══════════════════════════════════════════════════════════
#  变异清单（`python scripts/mutate.py tests/test_agent_use_ontology_setting.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ('S1 默认改成关 ⇒ agent 侧本体增强等于没上线',
     "src/octoever/config.py",
     "    agent_use_ontology: bool = True",
     "    agent_use_ontology: bool = False",
     "tests/test_agent_use_ontology_setting.py::test_defaults_to_on"),

    ('S2 移出可写白名单 ⇒ 平台配置页上是只读，开关改不动',
     "src/octoever/settings_registry.py",
     '    # 🆕 agent 侧本体增强：读点在 `agent/tools.py::_sql_query` 每次调用 ⇒ 可写\n'
     '    "agent_use_ontology",\n',
     '',
     "tests/test_agent_use_ontology_setting.py::test_registered_as_hot_writable_agent_setting"),

    ('S3 子分组写错 ⇒ 参数落在别的分组里，管理员找不到',
     "src/octoever/settings_registry.py",
     '        if name == "agent_use_ontology" or name.startswith("agent_tool_"):',
     '        if name.startswith("agent_tool_"):',
     "tests/test_agent_use_ontology_setting.py::test_registered_as_hot_writable_agent_setting"),

    ('S4 工具不读平台配置、恒传 True ⇒ 开关变成装饰',
     "src/octoever/agent/tools.py",
     '        use_ontology=bool(getattr(settings, "agent_use_ontology", True)),',
     "        use_ontology=True,",
     "tests/test_agent_use_ontology_setting.py::test_sql_query_reads_setting_at_call_time"),
]
