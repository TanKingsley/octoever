"""ModelPool / parse_model_entries 单元测试 —— 多模型池解析、优先级、冷却。"""

import json
from types import SimpleNamespace

from octoever.llm.model_pool import ModelEntry, ModelPool, parse_model_entries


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


class TestModelEntryToDict:
    def test_mask_and_unmask(self):
        e = ModelEntry(key="k1", model="gpt-4o", api_key="sk-secret", priority=1, enabled=False)
        masked = e.to_dict(mask_secret=True)
        assert masked["api_key"] == "***"
        assert masked["priority"] == 1
        assert masked["enabled"] is False
        assert e.to_dict(mask_secret=False)["api_key"] == "sk-secret"
