"""ModelPool / parse_model_entries 单元测试 —— 多模型池解析、优先级、冷却、tag、故障切换。"""

import asyncio
import json
from types import SimpleNamespace

from octoever.llm.model_pool import FailoverLLM, ModelEntry, ModelPool, _default_builder, parse_model_entries


def _j(entries):
    return json.dumps(entries, ensure_ascii=False)


def _builder(**kwargs):
    return SimpleNamespace(model=kwargs.get("model"), temperature=0.0)


class TestParseModelEntries:
    def test_empty_and_blank(self):
        assert parse_model_entries("") == []
        assert parse_model_entries("   ") == []

    def test_invalid_json(self):
        assert parse_model_entries("{not json") == []
        assert parse_model_entries("null") == []

    def test_not_list(self):
        assert parse_model_entries('{"a": 1}') == []

    def test_valid_entries(self):
        entries = parse_model_entries(_j([
            {"key": "k1", "name": "A", "provider": "openai", "model": "gpt-4o",
             "base_url": "http://x", "api_key": "sk-1", "enabled": True, "priority": 2},
            {"key": "k2", "provider": "anthropic", "model": "claude", "enabled": False, "priority": 1},
        ]))
        assert len(entries) == 2
        assert entries[0].key == "k1"
        assert entries[0].api_key == "sk-1"
        assert entries[0].base_url == "http://x"
        assert entries[1].enabled is False
        assert entries[1].priority == 1

    def test_missing_model_skipped(self):
        entries = parse_model_entries(_j([
            {"provider": "openai", "model": ""},
            {"provider": "openai", "model": "gpt-4o"},
        ]))
        assert len(entries) == 1
        assert entries[0].model == "gpt-4o"

    def test_invalid_provider_skipped(self):
        entries = parse_model_entries(_j([
            {"provider": "google", "model": "gemini"},
            {"provider": "openai", "model": "gpt-4o"},
        ]))
        assert len(entries) == 1

    def test_auto_key_when_missing(self):
        entries = parse_model_entries(_j([{"provider": "openai", "model": "gpt-4o"}]))
        assert entries[0].key  # 缺 key 时自动补

    def test_base_url_empty_becomes_none(self):
        entries = parse_model_entries(_j([{"provider": "openai", "model": "gpt-4o", "base_url": ""}]))
        assert entries[0].base_url is None

    def test_last_test_fields_parsed(self):
        """连通性测试结果字段：bool/None 保留、msg 截断 200、字符串 "false" 归一为 False。"""
        entries = parse_model_entries(_j([
            {"provider": "openai", "model": "A", "last_test_ok": False, "last_test_msg": "x" * 300,
             "last_test_at": "2026-08-28T10:00:00"},
            {"provider": "openai", "model": "B", "last_test_ok": True, "last_test_msg": "ok"},
            {"provider": "openai", "model": "C"},
            {"provider": "openai", "model": "D", "last_test_ok": "false"},
        ]))
        assert entries[0].last_test_ok is False
        assert len(entries[0].last_test_msg) <= 200  # 超长摘要截断
        assert entries[0].last_test_at == "2026-08-28T10:00:00"
        assert entries[1].last_test_ok is True
        assert entries[1].last_test_msg == "ok"
        assert entries[2].last_test_ok is None          # 未测试
        assert entries[2].last_test_msg == ""
        assert entries[3].last_test_ok is False         # 字符串 "false" 归一化

    def test_as_main_parsed_and_default_true(self):
        """as_main 默认 True（兼容存量配置）；显式 False 保留；to_dict 往返不打码。"""
        entries = parse_model_entries(_j([
            {"provider": "openai", "model": "A"},
            {"provider": "openai", "model": "B", "as_main": False},
            {"provider": "openai", "model": "C", "as_main": "false"},
        ]))
        assert entries[0].as_main is True
        assert entries[1].as_main is False
        assert entries[2].as_main is False
        assert entries[0].to_dict()["as_main"] is True
        assert entries[1].to_dict()["as_main"] is False

    def test_tags_parsed_and_deduplicated(self):
        """tags 支持数组 / 逗号字符串，统一小写、strip、去重；非法值忽略。"""
        entries = parse_model_entries(_j([
            {"provider": "openai", "model": "A", "tags": ["light", "Light", " fast "]},
            {"provider": "openai", "model": "B", "tags": "light,heavy"},
            {"provider": "openai", "model": "C"},
            {"provider": "openai", "model": "D", "tags": 123},
        ]))
        assert entries[0].tags == ["light", "fast"]
        assert entries[1].tags == ["light", "heavy"]
        assert entries[2].tags == []
        assert entries[3].tags == []
        assert entries[0].to_dict()["tags"] == ["light", "fast"]


class TestModelPool:
    def test_priority_order_stable(self):
        """优先级升序；同优先级保持配置顺序。"""
        pool = ModelPool(_j([
            {"key": "a", "provider": "openai", "model": "A", "priority": 2},
            {"key": "b", "provider": "openai", "model": "B", "priority": 1},
            {"key": "c", "provider": "openai", "model": "C", "priority": 1},
        ]), llm_builder=_builder)
        names = [e.model for e in pool.healthy_llms()]
        assert names == ["B", "C", "A"]

    def test_healthy_filters_disabled_and_build_error(self):
        def builder(provider="openai", model=None, **kwargs):
            if model == "B":
                raise RuntimeError("build fail")
            return SimpleNamespace(model=model, temperature=0.0)

        pool = ModelPool(_j([
            {"key": "a", "provider": "openai", "model": "A"},
            {"key": "b", "provider": "openai", "model": "B"},
            {"key": "c", "provider": "openai", "model": "C", "enabled": False},
        ]), llm_builder=builder)
        healthy = pool.healthy_llms()
        assert [e.model for e in healthy] == ["A"]
        # 懒构建失败只记 build_error，不崩池
        b = [e for e in pool._entries if e.model == "B"][0]
        assert b.build_error

    def test_lazy_build_single_entry_failure_does_not_crash_pool(self):
        def builder(provider="openai", model=None, **kwargs):
            raise RuntimeError("all fail")
        pool = ModelPool(_j([
            {"key": "a", "provider": "openai", "model": "A"},
            {"key": "b", "provider": "openai", "model": "B"},
        ]), llm_builder=builder)
        assert pool.healthy_llms() == []  # 全失败 → 空列表，而非异常

    def test_mark_failure_cool_and_recover(self, monkeypatch):
        import octoever.llm.model_pool as mp
        t = [100.0]
        monkeypatch.setattr(mp.time, "monotonic", lambda: t[0])
        pool = ModelPool(_j([
            {"key": "a", "provider": "openai", "model": "A"},
        ]), llm_builder=_builder, cooldown=60)
        entry = pool.healthy_llms()[0]
        pool.mark_failure(entry)
        assert pool.healthy_llms() == []          # 冷却中
        t[0] += 30
        assert pool.healthy_llms() == []          # 未到冷却结束
        t[0] += 31
        assert [e.model for e in pool.healthy_llms()] == ["A"]  # 冷却结束自动恢复
        pool.mark_failure(entry)
        pool.mark_success(entry)
        assert [e.model for e in pool.healthy_llms()] == ["A"]  # mark_success 立即恢复

    def test_cost_label_and_temperature_passed_to_builder(self):
        """cost_label / temperature 应透传给 LLM 构建器
        （SQL 主链路 nl2sql + 0.0；RAG 回答 rag + 0.3 与 light_model 一致）。"""
        seen: dict = {}

        def _builder(provider="openai", model=None, **kwargs):
            seen["label"] = kwargs.get("cost_label")
            seen["temp"] = kwargs.get("temperature")
            return SimpleNamespace(model=model, temperature=0.0)

        pool = ModelPool(_j([{"model": "gpt-4o", "provider": "openai"}]), llm_builder=_builder)
        pool.healthy_llms()  # 触发懒构建
        assert seen["label"] == "nl2sql"  # 默认值
        assert seen["temp"] == 0.0

        seen2: dict = {}

        def _builder2(provider="openai", model=None, **kwargs):
            seen2["label"] = kwargs.get("cost_label")
            seen2["temp"] = kwargs.get("temperature")
            return SimpleNamespace(model=model, temperature=0.0)

        pool2 = ModelPool(_j([{"model": "gpt-4o", "provider": "openai"}]),
                          llm_builder=_builder2, cost_label="rag", temperature=0.3)
        pool2.healthy_llms()
        assert seen2["label"] == "rag"
        assert seen2["temp"] == 0.3

    def test_mark_failure_respects_settings_cooldown(self, monkeypatch):
        """mark_failure 优先读 settings.llm_failover_cooldown 动态值（热配置可调）。"""
        import octoever.llm.model_pool as mp
        from octoever.config import settings
        t = [100.0]
        monkeypatch.setattr(mp.time, "monotonic", lambda: t[0])
        monkeypatch.setattr(settings, "llm_failover_cooldown", 5)
        pool = ModelPool(_j([
            {"key": "a", "provider": "openai", "model": "A"},
        ]), llm_builder=_builder, cooldown=60)
        entry = pool.healthy_llms()[0]
        pool.mark_failure(entry)
        t[0] += 4
        assert pool.healthy_llms() == []
        t[0] += 2
        assert [e.model for e in pool.healthy_llms()] == ["A"]

    def test_failed_test_models_sink_to_bottom(self):
        """测试失败的模型沉底兜底：正常模型永远优先，失败模型排最末（不剔除）。"""
        pool = ModelPool(_j([
            {"key": "a", "provider": "openai", "model": "A", "priority": 0, "last_test_ok": False},
            {"key": "b", "provider": "openai", "model": "B", "priority": 1, "last_test_ok": True},
            {"key": "c", "provider": "openai", "model": "C", "priority": 2},
        ]), llm_builder=_builder)
        assert [e.model for e in pool.healthy_llms()] == ["B", "C", "A"]

    def test_sunk_group_keeps_priority_order(self):
        """沉底组内仍按 priority 升序（稳定排序），不破坏原有相对顺序。"""
        pool = ModelPool(_j([
            {"key": "a", "provider": "openai", "model": "A", "priority": 0, "last_test_ok": False},
            {"key": "b", "provider": "openai", "model": "B", "priority": 1, "last_test_ok": False},
            {"key": "c", "provider": "openai", "model": "C", "priority": 2, "last_test_ok": True},
        ]), llm_builder=_builder)
        assert [e.model for e in pool.healthy_llms()] == ["C", "A", "B"]

    def test_failed_test_model_still_fallback(self):
        """沉底 ≠ 剔除：全池测试失败时仍作为最后兜底，池不因测试结果变空。"""
        pool = ModelPool(_j([
            {"key": "a", "provider": "openai", "model": "A", "last_test_ok": False},
        ]), llm_builder=_builder)
        assert [e.model for e in pool.healthy_llms()] == ["A"]

    def test_required_tag_filters_healthy(self):
        """required_tag 只返回带该 tag 的条目（轻量池用 tag=light 过滤）；未设置全返回。"""
        pool = ModelPool(_j([
            {"provider": "openai", "model": "A", "priority": 0, "tags": ["light"]},
            {"provider": "openai", "model": "B", "priority": 1, "tags": ["heavy"]},
            {"provider": "openai", "model": "C", "priority": 2, "tags": ["light", "heavy"]},
        ]), llm_builder=_builder, required_tag="light")
        assert [e.model for e in pool.healthy_llms()] == ["A", "C"]
        # 无 required_tag（SQL/RAG 池）：全返回
        pool2 = ModelPool(_j([
            {"provider": "openai", "model": "A", "tags": ["light"]},
            {"provider": "openai", "model": "B", "tags": ["heavy"]},
        ]), llm_builder=_builder)
        assert [e.model for e in pool2.healthy_llms()] == ["A", "B"]

    def test_three_switches_independent(self):
        """模型开关/主模型/轻量模型三开关完全独立：
        总开关关 → 主/轻都不参与；「关主+开轻」只服务轻量；「开主+关轻」只服务主链路。"""
        pool = ModelPool(_j([
            {"provider": "openai", "model": "LightOnly", "tags": ["light"], "as_main": False, "priority": 0},
            {"provider": "openai", "model": "MainOnly", "as_main": True, "priority": 1},
            {"provider": "openai", "model": "Both", "tags": ["light"], "as_main": True, "priority": 2},
            {"provider": "openai", "model": "Disabled", "enabled": False, "as_main": True, "priority": 3},
        ]), llm_builder=_builder)
        # 主池：总开关关的 Disabled 不进；主模型开关关的 LightOnly 不进
        assert [e.model for e in pool.healthy_llms()] == ["MainOnly", "Both"]
        light = ModelPool(_j([
            {"provider": "openai", "model": "LightOnly", "tags": ["light"], "as_main": False, "priority": 0},
            {"provider": "openai", "model": "Both", "tags": ["light"], "as_main": True, "priority": 1},
            {"provider": "openai", "model": "Disabled", "tags": ["light"], "enabled": False, "priority": 2},
        ]), llm_builder=_builder, required_tag="light")
        # 轻量池：总开关关的 Disabled 不进；主模型开关不影响轻量参与
        assert [e.model for e in light.healthy_llms()] == ["LightOnly", "Both"]
        # 反向：主池不带 light tag、主模型开关开的条目，轻量池不进
        main_only = ModelPool(_j([
            {"provider": "openai", "model": "MainOnly", "as_main": True, "priority": 0},
        ]), llm_builder=_builder, required_tag="light")
        assert [e.model for e in main_only.healthy_llms()] == []

    def test_has_entries_with_tag(self):
        """has_entries_with_tag 只看配置，与健康状态/启用无关。"""
        pool = ModelPool(_j([
            {"provider": "openai", "model": "A", "tags": ["light"], "enabled": False},
            {"provider": "openai", "model": "B"},
        ]), llm_builder=_builder)
        assert pool.has_entries_with_tag("light") is True
        assert pool.has_entries_with_tag("nope") is False


class TestFailoverLLM:
    """FailoverLLM 透明故障切换：首候选失败冷却切第二、池空/全失败回退单模型。"""

    class _FakePool:
        def __init__(self):
            self.failures = []
            self.successes = []

        def mark_failure(self, e, cooldown=None):
            self.failures.append(e.model)

        def mark_success(self, e):
            self.successes.append(e.model)

        def close(self):
            pass

    class _FakeLLM:
        def __init__(self, model, fail=False):
            self.model = model
            self.fail = fail

        async def ainvoke(self, messages, **kwargs):
            if self.fail:
                raise RuntimeError(f"boom-{self.model}")
            return SimpleNamespace(content=f"ok-{self.model}")

    def _cand(self, model, fail=False):
        pool = self._FakePool()
        entry = ModelEntry(key=model, model=model)
        return (self._FakeLLM(model, fail), model, entry, pool), pool

    def test_switches_to_next_candidate_on_failure(self):
        (c1, p1) = self._cand("A", fail=True)
        (c2, p2) = self._cand("B")
        flm = FailoverLLM(candidates_fn=lambda: [c1, c2],
                          fallback_builder=lambda: self._FakeLLM("fb"))
        res = asyncio.run(flm.ainvoke(["hi"]))
        assert res.content == "ok-B"
        assert p1.failures == ["A"]       # 首候选失败已冷却
        assert p2.successes == ["B"]      # 第二候选成功

    def test_falls_back_when_candidates_empty(self):
        flm = FailoverLLM(candidates_fn=lambda: [],
                          fallback_builder=lambda: self._FakeLLM("fb"))
        res = asyncio.run(flm.ainvoke(["hi"]))
        assert res.content == "ok-fb"

    def test_falls_back_when_all_candidates_fail(self):
        (c1, p1) = self._cand("A", fail=True)
        flm = FailoverLLM(candidates_fn=lambda: [c1],
                          fallback_builder=lambda: self._FakeLLM("fb"))
        res = asyncio.run(flm.ainvoke(["hi"]))
        assert res.content == "ok-fb"
        assert p1.failures == ["A"]


class TestCustomProviders:
    """poweragent/dify/fastgpt 定制平台（智能提取同步进池）：解析、打码、空 model 兜底、builder 分派。"""

    def test_parse_custom_provider_and_fields(self):
        entries = parse_model_entries(_j([
            {"key": "p1", "provider": "poweragent", "model": "", "name": "PA",
             "base_url": "https://pa", "access_key": "AK", "secret_key": "SK", "agent_id": "ag1"},
            {"key": "d1", "provider": "dify", "model": "", "name": "Dify",
             "base_url": "https://dify", "authorization": "Bearer x", "dify_inputs": '{"q":"{{content}}"}'},
            {"key": "f1", "provider": "fastgpt", "model": "", "name": "Fast",
             "base_url": "https://fg", "app_id": "a1", "authorization": "Bearer y"},
        ]))
        assert len(entries) == 3
        assert entries[0].access_key == "AK"
        assert entries[0].secret_key == "SK"
        assert entries[0].agent_id == "ag1"
        # 定制 provider 空 model → name 兜底（非 OpenAI 兼容系仍要求 model 非空）
        assert entries[0].model == "PA"
        assert entries[1].model == "Dify"
        assert entries[1].dify_inputs == '{"q":"{{content}}"}'
        assert entries[2].app_id == "a1"
        assert entries[2].authorization == "Bearer y"

    def test_openai_still_requires_model(self):
        """非定制 provider 空 model 依旧跳过（语义不变）。"""
        entries = parse_model_entries(_j([
            {"provider": "openai", "model": ""},
            {"provider": "openai", "model": "gpt-4o"},
        ]))
        assert len(entries) == 1
        assert entries[0].model == "gpt-4o"

    def test_custom_provider_secrets_masked_in_to_dict(self):
        e = parse_model_entries(_j([
            {"key": "p1", "provider": "poweragent", "model": "PA",
             "access_key": "AK", "secret_key": "SK", "authorization": "Bearer x"}
        ]))[0]
        d = e.to_dict()
        assert d["access_key"] == "***"
        assert d["secret_key"] == "***"
        assert d["authorization"] == "***"
        assert d["agent_id"] == ""
        assert e.to_dict(mask_secret=False)["access_key"] == "AK"

    def test_default_builder_dispatches_custom_providers(self):
        from octoever.extraction.engine_providers import _PowerAgentLLM, _DifyLLM, _FastGPTLLM
        entries = parse_model_entries(_j([
            {"key": "p1", "provider": "poweragent", "model": "PA", "base_url": "https://pa",
             "access_key": "AK", "secret_key": "SK", "agent_id": "ag1"},
            {"key": "d1", "provider": "dify", "model": "Dify", "base_url": "https://dify",
             "authorization": "Bearer x", "dify_inputs": '{"q":"{{content}}"}'},
            {"key": "f1", "provider": "fastgpt", "model": "Fast", "base_url": "https://fg",
             "app_id": "a1", "authorization": "Bearer y"},
        ]))
        assert isinstance(_default_builder("poweragent", "PA", entry=entries[0]), _PowerAgentLLM)
        assert isinstance(_default_builder("dify", "Dify", entry=entries[1]), _DifyLLM)
        assert isinstance(_default_builder("fastgpt", "Fast", entry=entries[2]), _FastGPTLLM)

    def test_model_pool_builds_custom_provider_via_entry(self):
        """ModelPool.healthy_llms 懒构建定制 provider 条目（构造不联网）。"""
        from octoever.extraction.engine_providers import _PowerAgentLLM
        pool = ModelPool(_j([
            {"key": "p1", "provider": "poweragent", "model": "PA", "base_url": "https://pa",
             "access_key": "AK", "secret_key": "SK", "agent_id": "ag1"},
        ]))
        healthy = pool.healthy_llms()
        assert len(healthy) == 1
        assert isinstance(healthy[0].llm, _PowerAgentLLM)
        assert healthy[0].llm._model.access_key == "AK"

    def test_custom_provider_temperature_property(self):
        """定制 provider 必须暴露可读写的 temperature：
        langchain 修复路径无条件执行 old_temp=llm.temperature / llm.temperature=x，
        缺失会 AttributeError 被误判为模型故障而冷却切换。"""
        from octoever.extraction.engine_providers import _PowerAgentLLM, _DifyLLM, _FastGPTLLM
        entries = parse_model_entries(_j([
            {"key": "p1", "provider": "poweragent", "model": "PA", "base_url": "https://pa",
             "access_key": "AK", "secret_key": "SK", "agent_id": "ag1"},
            {"key": "d1", "provider": "dify", "model": "Dify", "base_url": "https://dify",
             "authorization": "Bearer x", "dify_inputs": '{"q":"{{content}}"}'},
            {"key": "f1", "provider": "fastgpt", "model": "Fast", "base_url": "https://fg",
             "app_id": "a1", "authorization": "Bearer y"},
        ]))
        for llm in [_default_builder("poweragent", "PA", entry=entries[0]),
                    _default_builder("dify", "Dify", entry=entries[1]),
                    _default_builder("fastgpt", "Fast", entry=entries[2])]:
            # 模拟 langchain 修复路径：先读后写再恢复
            old = llm.temperature
            llm.temperature = 0.9
            assert llm.temperature == 0.9
            llm.temperature = old
            assert llm.temperature == old

    def test_custom_provider_model_name_for_cost_log(self):
        """定制 provider 的 model_name 用于 cost 日志标注真实模型：
        langchain_agent astream 取 getattr(llm, 'model', None) or getattr(llm, 'model_name', None)，
        缺失会显示 '-'，让人误以为池回退到了默认主模型。"""
        from octoever.extraction.engine_providers import _PowerAgentLLM, _DifyLLM, _FastGPTLLM
        entries = parse_model_entries(_j([
            {"key": "p1", "provider": "poweragent", "model": "PA", "name": "poweragent-chat",
             "base_url": "https://pa", "access_key": "AK", "secret_key": "SK", "agent_id": "ag1"},
            {"key": "d1", "provider": "dify", "model": "Dify", "base_url": "https://dify",
             "authorization": "Bearer x", "dify_inputs": '{"q":"{{content}}"}'},
            {"key": "f1", "provider": "fastgpt", "model": "Fast", "base_url": "https://fg",
             "app_id": "a1", "authorization": "Bearer y"},
        ]))
        llms = [_default_builder("poweragent", "PA", entry=entries[0]),
                _default_builder("dify", "Dify", entry=entries[1]),
                _default_builder("fastgpt", "Fast", entry=entries[2])]
        for llm in llms:
            # 复刻 langchain_agent.astream_completion L173 的取模型名逻辑
            m = getattr(llm, "model", None) or getattr(llm, "model_name", None)
            assert m, f"{type(llm).__name__} 的 model_name 不能为空，否则 cost 日志显示 '-'"
        # poweragent 取到的是池条目名
        assert llms[0].model_name == "poweragent-chat"

    def test_summarize_schema_text_extracts_tables_and_columns(self):
        """system 消息日志摘要：表头 + 字段提取，排除 FK/样例/注释行噪音。"""
        from octoever.extraction.engine_providers import _summarize_schema_text
        ddl = (
            "## Database Schema\n"
            "[case_suspect]\n"
            "  suspect_id INTEGER PK  — 嫌疑人编号\n"
            "  name VARCHAR  — 姓名\n"
            "  birth VARCHAR  — 出生日期\n"
            "  FK: case_id -> case_info(case_id)\n"
            "  -- 样例:\n"
            "  (suspect_id=1)\n"
            "  -- 可用值:\n"
            "  gender: '男', '女'\n"
            "[case_info]\n"
            "  case_id INTEGER PK  — 案件编号\n"
            "  crime_type VARCHAR  — 罪名\n"
        )
        s = _summarize_schema_text(ddl)
        assert "[case_suspect](3列" in s and "suspect_id" in s and "birth" in s
        assert "case_id -> case_info" not in s  # FK 行不混入字段
        assert "gender: '男'" not in s  # 低基数列提示行不混入
        assert "[case_info](2列" in s
        assert "2张表" in s

    def test_summarize_schema_text_empty_and_fallback(self):
        """空 system 与 CREATE TABLE 风格的兜底摘要。"""
        from octoever.extraction.engine_providers import _summarize_schema_text
        assert "无 system" in _summarize_schema_text("")
        assert "无 system" in _summarize_schema_text("   ")
        cts = _summarize_schema_text("CREATE TABLE users (id INT); CREATE TABLE orders (id INT)")
        assert "users" in cts and "orders" in cts


class TestModelEntryToDict:
    def test_mask_and_unmask(self):
        e = ModelEntry(key="k1", model="gpt-4o", api_key="sk-secret", priority=1, enabled=False,
                       tags=["light"])
        masked = e.to_dict(mask_secret=True)
        assert masked["api_key"] == "***"
        assert masked["priority"] == 1
        assert masked["enabled"] is False
        assert masked["tags"] == ["light"]
        assert e.to_dict(mask_secret=False)["api_key"] == "sk-secret"

    def test_last_test_fields_in_to_dict_not_masked(self):
        """测试结果字段非密钥：原样输出（持久化往返不丢）。"""
        e = ModelEntry(key="k1", model="gpt-4o", last_test_ok=False, last_test_msg="boom",
                       last_test_at="2026-08-28T10:00:00")
        for mask in (True, False):
            d = e.to_dict(mask_secret=mask)
            assert d["last_test_ok"] is False
            assert d["last_test_msg"] == "boom"
            assert d["last_test_at"] == "2026-08-28T10:00:00"
