"""
LangChainSQLAgent 单元测试 —— SQL 提取、Prompt 构建。
"""

import pytest
from types import SimpleNamespace

from octoever.llm.langchain_agent import LangChainSQLAgent, _looks_like_sql


class TestSQLExtraction:
    """测试 _extract_sql 各种输入格式。"""

    def test_markdown_sql_block(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nSELECT * FROM users;\n```"
        )
        assert sql == "SELECT * FROM users;"

    def test_markdown_no_lang(self):
        sql = LangChainSQLAgent._extract_sql(
            "```\nSELECT * FROM users;\n```"
        )
        assert sql == "SELECT * FROM users;"

    def test_multiple_code_blocks_returns_first(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nSELECT * FROM users;\n```\nSome text\n```sql\nSELECT 2;\n```"
        )
        assert sql == "SELECT * FROM users;"

    def test_plain_select_at_start(self):
        sql = LangChainSQLAgent._extract_sql(
            "SELECT * FROM users WHERE id = 1;"
        )
        assert "SELECT * FROM users" in sql

    def test_with_cte(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nWITH cte AS (SELECT 1) SELECT * FROM cte;\n```"
        )
        assert "WITH cte" in sql

    def test_with_explain(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nEXPLAIN SELECT * FROM users;\n```"
        )
        assert sql.startswith("EXPLAIN")

    def test_empty_input(self):
        sql = LangChainSQLAgent._extract_sql("")
        assert sql == ""

    def test_whitespace_only(self):
        sql = LangChainSQLAgent._extract_sql("   \n  \t  ")
        assert sql == ""  # strip() 后变空

    def test_no_sql_in_text(self):
        sql = LangChainSQLAgent._extract_sql(
            "I cannot generate SQL for this question because..."
        )
        assert sql == "I cannot generate SQL for this question because..."

    def test_comment_first_block_keeps_trailing_fence_out_of_sql(self):
        """真实报障形状（2026-10-27）：说明 + ```sql + `--` 注释开头 + SELECT … + ```。

        块内容以 `--` 注释开头 ⇒ `_looks_like_sql` 判假 ⇒ 代码块那条路放弃 ⇒ 按行收集，
        而按行收集**会把结尾的 ``` 收进 SQL** ⇒ 校验报「SQL 语法不正确」。
        """
        text = ("下面是查询：\n```sql\n-- 嫌疑人表前五行\nSELECT *\nFROM case_suspect\n"
                "LIMIT 5;\n```")
        sql = LangChainSQLAgent._extract_sql(text)
        assert "```" not in sql, f"围栏残留在 SQL 里: {sql!r}"
        assert sql.rstrip().endswith("LIMIT 5;")

    def test_select_in_middle_of_text(self):
        sql = LangChainSQLAgent._extract_sql(
            "Here is the query:\nSELECT * FROM users;\nHope this helps!"
        )
        assert "SELECT * FROM users" in sql

    def test_multiline_sql(self):
        sql = LangChainSQLAgent._extract_sql(
            "```sql\nSELECT u.name, o.total\nFROM users u\nJOIN orders o ON u.id = o.user_id\nWHERE o.total > 100;\n```"
        )
        assert "JOIN" in sql
        assert "WHERE" in sql

    def test_sql_with_comments(self):
        # 注释在 SELECT 之前时 _looks_like_sql 会跳过，回退到按关键字行提取
        sql = LangChainSQLAgent._extract_sql(
            "```sql\n-- Get all active users\nSELECT * FROM users WHERE status = 'active';\n```"
        )
        assert "SELECT * FROM users" in sql
        # 注释行不保留（_looks_like_sql 跳过非 SQL 开头的块）
        assert sql.startswith("SELECT")


class TestLooksLikeSQL:
    """测试 _looks_like_sql 辅助函数。"""

    def test_select(self):
        assert _looks_like_sql("SELECT * FROM users") is True

    def test_with(self):
        assert _looks_like_sql("WITH cte AS (...) SELECT") is True

    def test_explain(self):
        assert _looks_like_sql("EXPLAIN SELECT") is True

    def test_insert_is_not_select(self):
        assert _looks_like_sql("INSERT INTO users VALUES (1)") is True  # 仍被认为是 SQL

    def test_random_text(self):
        assert _looks_like_sql("Hello world") is False

    def test_empty(self):
        assert _looks_like_sql("") is False


class TestMockEngineCompatibility:
    """验证 MockEngine 的 generate_sql 与真实接口兼容。"""

    @pytest.mark.asyncio
    async def test_mock_engine_accepts_all_params(self):
        from tests.test_api import MockEngine
        engine = MockEngine()
        result = await engine.generate_sql(
            question="test",
            schema_prompt="schema",
            fewshot_prompt="fewshot",
            dialect="SQL",
            conversation_history="history",
            system_prompt_template="sys: {schema_prompt}",
            user_prompt_template="usr: {question}",
        )
        assert result.sql is not None
        assert result.model == "mock-model"

    @pytest.mark.asyncio
    async def test_mock_engine_accepts_on_chunk(self):
        """pipeline 现在总会传 on_chunk，Mock 必须接得住（generate_sql / fix_sql）。"""
        from tests.test_api import MockEngine
        engine = MockEngine()
        calls = []
        result = await engine.generate_sql(
            question="test", schema_prompt="schema",
            on_chunk=lambda r, c: calls.append((r, c)),
        )
        assert result.sql is not None
        assert calls == []  # Mock 不流式，on_chunk 不触发


class TestAstreamCompletion:
    """astream_completion 流式 helper 单测（raw openai 流，保留 reasoning_content）。"""

    @pytest.mark.asyncio
    async def test_aggregates_and_callbacks(self):
        import asyncio
        from types import SimpleNamespace
        from langchain_core.messages import HumanMessage, SystemMessage
        from octoever.llm.langchain_agent import _usage_val, astream_completion

        class _FakeStream:
            def __init__(self, chunks):
                self._chunks = chunks
            def __aiter__(self):
                return self
            async def __anext__(self):
                if self._chunks:
                    return self._chunks.pop(0)
                raise StopAsyncIteration

        chunks = [
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, reasoning_content="思考1"))], usage=None),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="SELECT", reasoning_content=None))], usage=None),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=" * FROM users;", reasoning_content=None))], usage=None),
            SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, reasoning_content="继续思考"))], usage=None),
            SimpleNamespace(choices=[], usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5)),
        ]

        create_payloads = []

        class _FakeLLM:
            model = "deepseek-v4-flash"
            _label = "test-stream"
            def __init__(self, chunks):
                self.async_client = _FakeCtrl(chunks, create_payloads)

        class _FakeCtrl:
            def __init__(self, chunks, payloads):
                self._chunks = chunks
                self._payloads = payloads
            async def create(self, **payload):
                self._payloads.append(payload)
                return _FakeStream(list(self._chunks))

        llm = _FakeLLM(chunks)
        received = []
        full_text, full_reasoning, usage = await astream_completion(
            llm,
            [SystemMessage(content="sys"), HumanMessage(content="q")],
            on_chunk=lambda r, c: received.append((r, c)),
        )
        assert full_text == "SELECT * FROM users;"
        assert full_reasoning == "思考1继续思考"
        assert received == [("思考1", ""), ("", "SELECT"), ("", " * FROM users;"), ("继续思考", "")]
        assert _usage_val(usage, "prompt_tokens") == 10
        assert _usage_val(usage, "completion_tokens") == 5

        payload = create_payloads[-1]
        assert payload["model"] == "deepseek-v4-flash"
        assert payload["stream"] is True
        assert payload["messages"] == [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "q"},
        ]
        assert payload["stream_options"] == {"include_usage": True}

    @pytest.mark.asyncio
    async def test_timeout_raises(self):
        import asyncio
        from types import SimpleNamespace
        from octoever.llm.langchain_agent import astream_completion

        class _HangStream:
            def __aiter__(self):
                return self
            async def __anext__(self):
                await asyncio.sleep(1)
                return SimpleNamespace(choices=[], usage=None)

        class _HangCtl:
            @staticmethod
            async def create(**payload):
                return _HangStream()

        class _FakeLLM:
            model = "m"
            _label = "hang"
            async_client = _HangCtl()

        with pytest.raises(asyncio.TimeoutError):
            await astream_completion(_FakeLLM(), [], timeout=0.05)

    @pytest.mark.asyncio
    async def test_param_fallback_retry(self):
        """create 因参数不被端点接受而失败时，去 stream_options + 换 max_completion_tokens 重试。"""
        import asyncio
        from types import SimpleNamespace
        from langchain_core.messages import HumanMessage
        from octoever.llm.langchain_agent import astream_completion

        payloads = []

        class _FakeStream:
            def __init__(self):
                self.done = False
            def __aiter__(self):
                return self
            async def __anext__(self):
                if not self.done:
                    self.done = True
                    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="OK", reasoning_content=None))], usage=None)
                raise StopAsyncIteration

        class _FakeLLM:
            model = "m"
            _label = "retry"
            def __init__(self):
                self.calls = 0
            @property
            def async_client(self):
                return SimpleNamespace(create=self._create)
            async def _create(self, **payload):
                payloads.append(payload)
                self.calls += 1
                if self.calls == 1:
                    raise TypeError("max_tokens is not supported")
                return _FakeStream()

        llm = _FakeLLM()
        full_text, _r, _u = await astream_completion(llm, [HumanMessage(content="q")])
        assert full_text == "OK"
        assert llm.calls == 2
        # 第二次请求已换参数
        assert "stream_options" not in payloads[1]
        assert payloads[1].get("max_completion_tokens") is not None

    @pytest.mark.asyncio
    async def test_model_name_fallback(self):
        """裸 ChatOpenAI 只有 model_name（无 model 属性）时，应回退用 model_name 构造 payload。
        回归：insight 解读曾因 'ChatOpenAI' object has no attribute 'model' 直接降级。"""
        from types import SimpleNamespace
        from langchain_core.messages import HumanMessage
        from octoever.llm.langchain_agent import astream_completion

        payloads = []

        class _FakeStream:
            def __init__(self):
                self.done = False
            def __aiter__(self):
                return self
            async def __anext__(self):
                if not self.done:
                    self.done = True
                    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="hi", reasoning_content=None))], usage=None)
                raise StopAsyncIteration

        class _FakeCtl:
            @staticmethod
            async def create(**payload):
                payloads.append(payload)
                return _FakeStream()

        class _FakeLLM:
            model_name = "light-model-x"   # 裸 ChatOpenAI：只有 model_name，没有 model
            _label = "insight"
            async_client = _FakeCtl()

        full_text, _r, _u = await astream_completion(_FakeLLM(), [HumanMessage(content="q")])
        assert full_text == "hi"
        assert payloads[-1]["model"] == "light-model-x"

    @pytest.mark.asyncio
    async def test_generic_astream_without_async_client(self):
        """非 OpenAI 兼容模型（ChatOllama 等）无 async_client → 走 langchain 原生 astream。
        回归：本地 Ollama 曾因 'ChatOllama' object has no attribute 'async_client' 生成失败被冷却。"""
        from types import SimpleNamespace
        from langchain_core.messages import HumanMessage
        from octoever.llm.langchain_agent import _usage_val, astream_completion

        class _GenLLM:
            """只有 astream，没有 async_client / model —— 模拟 ChatOllama。"""
            _label = "ollama"
            model_name = "qwen2.5"

            def __init__(self):
                self.calls = 0

            async def astream(self, messages):
                self.calls += 1
                assert len(messages) == 1
                yield SimpleNamespace(content="SELECT", reasoning_content="思考", usage_metadata=None)
                yield SimpleNamespace(content=" 1", reasoning_content="", usage_metadata={
                    "input_tokens": 20, "output_tokens": 7, "total_tokens": 27})

        llm = _GenLLM()
        received = []
        full_text, full_reasoning, usage = await astream_completion(
            llm, [HumanMessage(content="q")], on_chunk=lambda r, c: received.append((r, c)),
        )
        assert llm.calls == 1
        assert full_text == "SELECT 1"
        assert full_reasoning == "思考"
        assert received == [("思考", "SELECT"), ("", " 1")]
        # usage_metadata 的 input/output_tokens 折算成 prompt/completion_tokens
        assert _usage_val(usage, "prompt_tokens") == 20
        assert _usage_val(usage, "completion_tokens") == 7

    @pytest.mark.asyncio
    async def test_generic_astream_failure_raise_on_failure(self):
        """通用路径无输出且失败时：raise_on_failure=True 抛（供池切换）；默认 False 静默返回空。"""
        from langchain_core.messages import HumanMessage
        from octoever.llm.langchain_agent import astream_completion

        class _GenLLM:
            _label = "ollama"
            model_name = "qwen2.5"

            async def astream(self, messages):
                raise ValueError("ollama down")
                yield  # 有 yield 才是 async generator（否则调用返回 coroutine，非迭代器）

        with pytest.raises(ValueError):
            await astream_completion(_GenLLM(), [HumanMessage(content="q")], raise_on_failure=True)
        text, r, u = await astream_completion(_GenLLM(), [HumanMessage(content="q")])
        assert (text, r, u) == ("", "", None)


class TestSchemaGroundingFallback:
    """generate_sql 兜底：模板未注入 schema/few-shot 时补齐，防占位符模板零 grounding 幻觉。"""

    @pytest.mark.asyncio
    async def test_placeholder_template_gets_schema_appended(self, monkeypatch):
        import octoever.llm.langchain_agent as la
        from langchain_core.messages import SystemMessage

        monkeypatch.setattr(la, "_build_llm", lambda *a, **k: SimpleNamespace(temperature=0.0))
        agent = la.LangChainSQLAgent(provider="fake", model="fake-model", mode="direct")

        schema = "CREATE TABLE case_account (total_in_flow DECIMAL);"
        few = "-- ref: SELECT 1"

        # 1) 占位符模板（如 "test prompt"，无 {schema_prompt}）→ 兜底追加 schema/few-shot
        captured: dict = {}

        async def _fake_astream(llm, messages, **kwargs):
            captured["messages"] = messages
            return "SELECT 1", "", None

        monkeypatch.setattr(la, "astream_completion", _fake_astream)
        await agent.generate_sql(
            question="查询流入", schema_prompt=schema, fewshot_prompt=few,
            dialect="MySQL", system_prompt_template="test prompt",
            user_prompt_template="Question: {question}",
            on_chunk=lambda r, c: None,
        )
        sys_msg = captured["messages"][0]
        assert isinstance(sys_msg, SystemMessage)
        assert schema in sys_msg.content, "占位模板应被兜底补上 schema"
        assert few in sys_msg.content, "占位模板应被兜底补上 few-shot"

        # 2) 正常模板（含占位符）→ 不重复注入
        captured2: dict = {}

        async def _fake_astream2(llm, messages, **kwargs):
            captured2["messages"] = messages
            return "SELECT 1", "", None

        monkeypatch.setattr(la, "astream_completion", _fake_astream2)
        await agent.generate_sql(
            question="查询流入", schema_prompt=schema, fewshot_prompt=few,
            dialect="MySQL",
            system_prompt_template="Schema:\n{schema_prompt}\nFewshot:\n{fewshot_prompt}",
            user_prompt_template="Question: {question}",
            on_chunk=lambda r, c: None,
        )
        sys2 = captured2["messages"][0].content
        assert sys2.count(schema) == 1, "已注入 schema 的模板不应重复追加"
        assert sys2.count(few) == 1


class _FakeLLM:
    """可控假 LLM：按名字决定抛异常或返回内容。"""

    def __init__(self, name, temperature=0.0):
        self.name = name
        self.temperature = temperature
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        if self.name == "A" and self.calls == 1:
            raise RuntimeError("model A down")
        return SimpleNamespace(content="```sql\nSELECT 1\n```")


def _pool_json():
    import json
    return json.dumps([
        {"key": "a", "provider": "openai", "model": "A", "api_key": "sk-a"},
        {"key": "b", "provider": "openai", "model": "B", "api_key": "sk-b"},
    ])


class TestModelPoolFailover:
    """generate_sql / agent 模式的模型池故障切换。"""

    @pytest.mark.asyncio
    async def test_generate_sql_failover_switches_to_healthy(self, monkeypatch):
        import json
        import octoever.llm.langchain_agent as la
        from octoever.config import settings

        monkeypatch.setattr(settings, "llm_models", _pool_json())
        built = {}

        def builder(provider="openai", model=None, **kwargs):
            llm = _FakeLLM(model)
            built[model] = llm
            return llm

        monkeypatch.setattr(la, "_build_llm", builder)
        agent = la.LangChainSQLAgent(provider="openai", model="default", mode="direct")

        res = await agent.generate_sql(question="q", schema_prompt="s", fewshot_prompt="f")
        assert res.sql == "SELECT 1"
        assert res.model == "B"          # A 抛异常 → 切到 B
        a = agent._pool._entries[0]
        assert a.fail_until > 0          # A 已冷却

        # 二次调用：A 冷却中跳过，B 命中
        await agent.generate_sql(question="q2", schema_prompt="s", fewshot_prompt="f")
        assert built["A"].calls == 1
        assert built["B"].calls == 2

    @pytest.mark.asyncio
    async def test_generate_sql_empty_content_no_cooldown(self, monkeypatch):
        import octoever.llm.langchain_agent as la
        from octoever.config import settings

        monkeypatch.setattr(settings, "llm_models", _pool_json())

        class EmptyFirst(_FakeLLM):
            async def ainvoke(self, messages):
                self.calls += 1
                if self.name == "A":
                    return SimpleNamespace(content="")   # 空内容 → 非故障
                return SimpleNamespace(content="```sql\nSELECT 2\n```")

        built = {}

        def builder(provider="openai", model=None, **kwargs):
            llm = EmptyFirst(model)
            built[model] = llm
            return llm

        monkeypatch.setattr(la, "_build_llm", builder)
        agent = la.LangChainSQLAgent(provider="openai", model="default", mode="direct")
        res = await agent.generate_sql(question="q", schema_prompt="s", fewshot_prompt="f")
        assert res.sql == "SELECT 2"
        assert res.model == "B"
        a = agent._pool._entries[0]
        assert a.fail_until == 0         # 空内容不记冷却

    @pytest.mark.asyncio
    async def test_generate_sql_all_pool_fail_falls_back_to_default(self, monkeypatch):
        """池内全部候选失败/空输出 → 兜底默认主模型，当次查询不因单池条目故障而空返回。

        回归场景：唯一启用的主模型（如 poweragent-chat 被 WAF 418）中途失败后，
        _pool_candidates 列表耗尽即返回空 SQL；须在耗尽后再试默认主模型 self._llm。"""
        import octoever.llm.langchain_agent as la
        from octoever.config import settings

        monkeypatch.setattr(settings, "llm_models", _pool_json())
        built = {}

        class BoomLLM(_FakeLLM):
            async def ainvoke(self, messages):
                self.calls += 1
                raise RuntimeError(f"boom-{self.name}")

        class OkDefault(_FakeLLM):
            async def ainvoke(self, messages):
                self.calls += 1
                return SimpleNamespace(content="```sql\nSELECT 9\n```")

        def builder(provider="openai", model=None, **kwargs):
            llm = OkDefault(model) if model == "default" else BoomLLM(model)
            built[model] = llm
            return llm

        monkeypatch.setattr(la, "_build_llm", builder)
        agent = la.LangChainSQLAgent(provider="openai", model="default", mode="direct")
        res = await agent.generate_sql(question="q", schema_prompt="s", fewshot_prompt="f")
        assert res.sql == "SELECT 9"
        assert res.model == "default"    # 兜底到默认主模型
        for e in agent._pool._entries:
            assert e.fail_until > 0      # A、B 都被尝试且已冷却

    @pytest.mark.asyncio
    async def test_astream_raise_on_failure(self):
        import asyncio
        from langchain_core.messages import HumanMessage
        from octoever.llm.langchain_agent import astream_completion

        class _FailCtl:
            calls = 0

            @staticmethod
            async def create(**payload):
                _FailCtl.calls += 1
                raise ValueError("endpoint rejected")

        class _FailLLM:
            model = "m"
            _label = "x"
            async_client = _FailCtl()

        # raise_on_failure=True：create 失败 + 降级重试仍失败 → 向上抛
        with pytest.raises(ValueError):
            await astream_completion(_FailLLM(), [HumanMessage(content="q")], raise_on_failure=True)
        assert _FailCtl.calls == 2

        # 默认 False（现有调用方回归）：静默返回 ("","",None)
        _FailCtl.calls = 0
        text, r, u = await astream_completion(_FailLLM(), [HumanMessage(content="q")])
        assert (text, r, u) == ("", "", None)

    @pytest.mark.asyncio
    async def test_astream_partial_content_not_raised(self):
        import asyncio
        from types import SimpleNamespace as NS
        from langchain_core.messages import HumanMessage
        from octoever.llm.langchain_agent import astream_completion

        class _Stream:
            def __init__(self):
                self.i = 0

            def __aiter__(self):
                return self

            async def __anext__(self):
                self.i += 1
                if self.i == 1:
                    return NS(choices=[NS(delta=NS(content="SELECT", reasoning_content=None))], usage=None)
                raise ValueError("mid-stream break")

        class _Ctl:
            @staticmethod
            async def create(**payload):
                return _Stream()

        class _LLM:
            model = "m"
            _label = "x"
            async_client = _Ctl()

        # 流中途断开但已有内容 → 不抛，返回部分内容（即使 raise_on_failure=True）
        text, r, u = await astream_completion(_LLM(), [HumanMessage(content="q")], raise_on_failure=True)
        assert text == "SELECT"

    def test_agent_mode_pool_rebuild(self, monkeypatch):
        """agent 模式：首个池条目 invoke 抛异常 → 重建下一 entry 的 agent 重试。"""
        import json
        import octoever.llm.langchain_agent as la
        from octoever.config import settings

        monkeypatch.setattr(settings, "llm_models", _pool_json())
        built = {}

        def builder(provider="openai", model=None, **kwargs):
            llm = _FakeLLM(model)
            built[model] = llm
            return llm

        monkeypatch.setattr(la, "_build_llm", builder)

        class FakeAgent:
            def __init__(self, llm):
                self.llm = llm
                self.invokes = 0

            def invoke(self, payload):
                self.invokes += 1
                if self.llm.name == "A":
                    raise RuntimeError("A agent down")
                return {"output": "```sql\nSELECT 3\n```"}

        def fake_create_sql_agent(llm, **kwargs):
            return FakeAgent(llm)

        monkeypatch.setattr(la, "create_sql_agent", fake_create_sql_agent)
        monkeypatch.setattr(la.SQLDatabase, "from_uri",
                            staticmethod(lambda url: SimpleNamespace(url=url)))

        agent = la.LangChainSQLAgent(provider="openai", model="default", mode="agent")
        res = agent._generate_via_agent("question")
        assert res.sql == "SELECT 3"
        assert res.model == "B"
        a = agent._pool._entries[0]
        assert a.fail_until > 0

        # 二次调用：A 冷却跳过，B 的 agent 被缓存复用
        res2 = agent._generate_via_agent("question2")
        assert res2.model == "B"
        assert agent._agents["b"].invokes == 2
        assert "a" not in agent._agents or agent._agents["a"].invokes == 1

    @pytest.mark.asyncio
    async def test_generate_sql_stream_generic_ollama(self, monkeypatch):
        """池条目是无 async_client 的非 OpenAI 模型（ChatOllama）时，on_chunk 流式也能用。
        回归：曾因 'ChatOllama' object has no attribute 'async_client' 生成失败被冷却切下一候选。"""
        import octoever.llm.langchain_agent as la
        from octoever.config import settings

        monkeypatch.setattr(settings, "llm_models", _pool_json())

        class OllamaLike:
            """模拟 ChatOllama：只有 astream，无 async_client / ainvoke。"""
            temperature = 0.0   # _generate_once 温度改写/读取需要

            def __init__(self, name):
                self.name = name
                self.calls = 0

            async def astream(self, messages):
                self.calls += 1
                if self.name == "A":
                    raise RuntimeError("ollama A down")
                yield SimpleNamespace(content="```sql\nSELECT 9\n```", reasoning_content="",
                                      usage_metadata={"input_tokens": 3, "output_tokens": 5, "total_tokens": 8})

        built = {}

        def builder(provider="openai", model=None, **kwargs):
            llm = OllamaLike(model)
            built[model] = llm
            return llm

        monkeypatch.setattr(la, "_build_llm", builder)
        agent = la.LangChainSQLAgent(provider="openai", model="default", mode="direct")

        chunks = []
        res = await agent.generate_sql(
            question="q", schema_prompt="s", fewshot_prompt="f",
            on_chunk=lambda r, c: chunks.append(c),
        )
        assert res.sql == "SELECT 9"
        assert res.model == "B"      # A（无 async_client 且抛异常）→ 切到 B
        assert built["A"].calls == 1
        a = agent._pool._entries[0]
        assert a.fail_until > 0      # A 已冷却
        assert "SELECT 9" in "".join(chunks)


class TestReasoningPreservingChatOpenAI:
    """🔴 「agent 拿不到思考」这个旧结论错在哪，以及现在靠什么拿回来。

    为什么这几条**不能**放进 `test_agent_loop.py`：那边的 `env` fixture 把
    `_build_llm` **整个**换成了脚本 LLM（见该 fixture 的 docstring），
    于是"子类到底有没有装上"在那边**恒绿** —— 把 `_build_llm` 改回裸 `ChatOpenAI`
    一条都不会红。装配这件事只能在本文件钉。
    """

    def _model(self):
        from octoever.llm.langchain_agent import _ReasoningPreservingChatOpenAI
        return _ReasoningPreservingChatOpenAI(
            model="m", api_key="t", base_url="http://localhost:1")

    def _chunk(self, **delta):
        return {"choices": [{"index": 0, "delta": {"role": "assistant", **delta}}]}

    def test_raw_field_survives_model_dump(self):
        """前提守卫①：`_stream` 在调转换函数前会 `chunk.model_dump()`，字段必须留得住。

        这条红 = openai 的 `ChoiceDelta` 不再把未声明字段带进 `model_dump()`
        ⇒ 我们的覆写层**根本看不到** `reasoning_content`（拿到的永远是空的），
        需要换一个挂载点（例如改覆写 `_stream`）。⛔ 到时别只把用例删掉。
        """
        from openai.types.chat.chat_completion_chunk import ChoiceDelta

        dumped = ChoiceDelta.model_validate(
            {"role": "assistant", "content": "", "reasoning_content": "想"}
        ).model_dump()
        assert dumped.get("reasoning_content") == "想"

    def test_subclass_keeps_it_while_plain_chatopenai_drops_it(self):
        """🔴 旧结论对在哪半句：**裸 `ChatOpenAI` 确实会丢**，丢在转换函数里。

        前半条是**前提守卫**：它红 = langchain-openai 自己开始保留了
        ⇒ 我们这个覆写已成多余，**应删掉子类**（别留着两份实现）。
        后半条是本改动本身：覆写把字段接进 `additional_kwargs`。
        变异：去掉 `_convert_chunk_to_generation_chunk` 覆写 ⇒ 后半条红。
        """
        from langchain_core.messages import AIMessageChunk
        from langchain_openai import ChatOpenAI

        chunk = self._chunk(reasoning_content="先想一下")

        plain = ChatOpenAI(model="m", api_key="t", base_url="http://localhost:1")
        plain_gen = plain._convert_chunk_to_generation_chunk(chunk, AIMessageChunk, None)
        assert "reasoning_content" not in (plain_gen.message.additional_kwargs or {}), (
            "langchain-openai 现在自己保留 reasoning_content 了 ⇒ "
            "`_ReasoningPreservingChatOpenAI` 已成多余的覆写，应当删掉"
        )

        gen = self._model()._convert_chunk_to_generation_chunk(chunk, AIMessageChunk, None)
        assert gen.message.additional_kwargs["reasoning_content"] == "先想一下"

    def test_it_is_never_sent_back_to_the_api(self):
        """🔴 装进 `additional_kwargs` 的**安全性全靠这一条**。

        累积的 `acc` 会进 `messages` 再发下一轮，而 `_convert_message_to_dict`
        只放行 `name`/`tool_calls`/`function_call`/`audio`/`__openai_role__`，
        其余键不转发 —— deepseek 不接收入参里的 `reasoning_content`，转回去会 400。

        这条红 = langchain 开始转发任意 `additional_kwargs` ⇒ **第二轮起必然 400**。
        修法：在 `_stream_round` 进 `messages` 之前把该键弹掉（或改存
        `response_metadata`）。⛔ 别把断言删了了事。
        """
        from langchain_core.messages import AIMessage
        from langchain_openai.chat_models.base import _convert_message_to_dict

        d = _convert_message_to_dict(
            AIMessage(content="hi", additional_kwargs={"reasoning_content": "想过了"}))
        assert "reasoning_content" not in d
        # 🔴 自证这条**不是空用例**：得先证明这个函数**确实会**转发
        # `additional_kwargs` 里的某些键（`tool_calls` 就是被放行的一个），
        # 否则"没有 reasoning_content"可能只是"它什么都不转发"的同义反复 ——
        # 那种情况下这条断言恒真，也就永远不保护任何东西。
        d2 = _convert_message_to_dict(AIMessage(
            content="", additional_kwargs={"tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "f", "arguments": "{}"}}]}))
        assert d2.get("tool_calls"), "该函数不再转发 tool_calls ⇒ 上面的断言沦为同义反复"

    def test_build_llm_wires_the_subclass(self):
        """装配：OpenAI 兼容分支必须用子类 —— 这是"agent 能否看到思考"的唯一开关。

        变异：`_build_llm` 里改回 `ChatOpenAI(**kwargs)` ⇒ 变红。
        ⚠️ 这一条正是 `test_agent_loop.py` 那 22 条**测不到**的那一格（见类 docstring）。
        """
        import octoever.llm.langchain_agent as la

        llm = la._build_llm(provider="openai", model="m", api_key="t",
                            base_url="http://localhost:1")
        assert isinstance(llm, la._ReasoningPreservingChatOpenAI)

    def test_bind_tools_preserves_the_subclass(self):
        """🔴 `raw.bind_tools(...)` 之后覆写必须还在 —— agent **每一轮**都走这条路。

        变异（这个才是真正危险的失败模式）：若哪天 `bind_tools` 改为**复制/重建**
        实例，覆写会**静默消失**：没报错、没日志，只是思考又不显示了，
        而本文件其余用例全绿（它们不经过 `bind_tools`）。
        """
        from octoever.llm.langchain_agent import _ReasoningPreservingChatOpenAI

        bound = self._model().bind_tools([{
            "type": "function",
            "function": {"name": "f", "description": "d",
                         "parameters": {"type": "object", "properties": {}}},
        }])
        # 🔴 断言必须对着**子类本身**写，不能写 `type(self._model())` ——
        # 那样基准与被测对象同源，`bind_tools` 换成任何东西都恒真（实测确实恒真：
        # 把 `_model()` 换成裸 `ChatOpenAI` 后这条**照样绿**）。
        assert isinstance(getattr(bound, "bound", None), _ReasoningPreservingChatOpenAI), (
            "bind_tools 换了实例 ⇒ 覆写丢失，agent 每一轮都静默拿不到思考"
        )


# ═══════════════════════════════════════════════════════════
# 变异装置（`.venv/bin/python scripts/mutate.py tests/test_langchain_agent.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # 按行收集不认收尾围栏 ⇒ SQL 里带上 ``` ⇒ 校验报「语法不正确」（用户 2026-10-27 报障）
    ("E1 按行收集不认收尾围栏", "src/octoever/llm/langchain_agent.py",
     '            if started and line.strip().startswith("```"):\n                break\n',
     '            if False:\n                break\n',
     "tests/test_langchain_agent.py::TestSQLExtraction"
     "::test_comment_first_block_keeps_trailing_fence_out_of_sql"),
]
