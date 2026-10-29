"""列级权限（批 1-6 批 A）—— `utils/column_acl.py` 与各读面的接线。

设计稿：`docs/archive/column-acl-design.md`

四条主判据（其余用例都是推论）：

1. 🔴 **缺文件/缺键 = 逐字节不变**；损坏 = 503（fail-closed），⛔ 不能降级成全量 schema。
2. 🔴 **绝不原地改 `TableInfo`**（连接器是空间级单例）—— 返回新对象。
3. 🔴 **裁列与裁样例用同一组下标**（`to_prompt_text` 按位置配对）。
4. 🔴 **`allow_roles=[]` = 谁都不给**（与 `Metric.visible_roles` 空=所有人相反）。

测试不碰仓库里的 `data/`：策略写在 `tmp_path`，并把 `get_acl_store` 整体替掉。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import octoever.api.routes_metrics as rm
import octoever.fewshot.retriever as fr
import octoever.schema.retriever as schr
import octoever.utils.column_acl as ca
import octoever.utils.sample_rows as sr
from octoever.config import settings
from octoever.db.connector import TableInfo
from octoever.db.executor import ExecuteResult
from octoever.fewshot.store import FewShotExample
from octoever.semantic.resolver import SemanticResolver
from octoever.semantic.store import Metric
from octoever.utils.rls_policy import ApplyResult


# ---------------------------------------------------------------- 夹具


def _table(name: str = "cases", columns: tuple[str, ...] = ("id", "phone", "amount")):
    return TableInfo(
        name=name,
        columns=[{"name": c, "type": "text", "nullable": True,
                  "primary_key": False, "comment": ""} for c in columns],
        foreign_keys=[],
        db_name="",
    )


def _rule(**kw):
    base = dict(id="r1", datasource="", db="", table="cases",
                column="phone", allow_roles=["analyst"])
    base.update(kw)
    return ca.AclRule(**base)


@pytest.fixture
def acl(tmp_path, monkeypatch):
    """把全进程的 `get_acl_store` 指到临时文件，并给出一个 configure()。"""
    path = tmp_path / "column_acl.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    store = ca.ColumnAclStore("t1", path=path)

    monkeypatch.setattr(ca, "get_acl_store", lambda *a, **k: store)

    def configure(rules, *, enabled=True, bypass=("super_admin", "admin")):
        store.save(ca.AclPolicy(
            enabled=enabled,
            admin_bypass_roles=list(bypass),
            rules=list(rules),
        ))
        return store

    return SimpleNamespace(store=store, configure=configure)


# ---------------------------------------------------------------- 策略与匹配


class TestPolicy:
    def test_missing_file_leaves_everything_unchanged(self, acl):
        """没配置 ⇒ 返回**原对象**、全下标（零拷贝，逐字节不变）。

        变异：`if not hits: continue` → `if False: continue` ⇒ 本条红
        （未点名的列会被当作隐藏）。
        """
        t = _table()
        out, keep = ca.filter_table_info(
            t, tenant_id="t1", role="viewer")
        assert out is t
        assert keep == [0, 1, 2]

    def test_unmentioned_columns_stay_visible(self, acl):
        """**没被任何规则点名**的列一律可见（缺键=不变，不是白名单模式）。

        变异：`if not hits: continue` → `if False: continue` ⇒ 本条红。
        """
        acl.configure([_rule(allow_roles=["analyst"])])
        out, keep = ca.filter_table_info(_table(), tenant_id="t1", role="viewer")
        assert [c["name"] for c in out.columns] == ["id", "amount"]
        assert keep == [0, 2]

    def test_role_trim_and_empty_allow_roles(self, acl):
        """`allow_roles=[]` = **谁都不给**（与指标 ACL 方向相反）。

        变异：`if not any(role and role in r.allow_roles ...)`
        → `if not any((not r.allow_roles) or role in r.allow_roles ...)` ⇒ 本条红。
        """
        acl.configure([_rule(allow_roles=[])], bypass=())
        out, keep = ca.filter_table_info(_table(), tenant_id="t1", role="viewer")
        assert out is not None
        assert [c["name"] for c in out.columns] == ["id", "amount"]
        assert keep == [0, 2]

    def test_union_of_rules_is_permissive(self, acl):
        """同一列两条规则：**任一**允许 ⇒ 可见（宽）。

        变异：`any(...)` → `all(...)` ⇒ 本条红。
        """
        acl.configure([
            _rule(id="r1", allow_roles=["analyst"]),
            _rule(id="r2", allow_roles=["viewer"]),
        ])
        out, keep = ca.filter_table_info(_table(), tenant_id="t1", role="viewer")
        assert [c["name"] for c in out.columns] == ["id", "phone", "amount"]
        assert keep == [0, 1, 2]

    def test_admin_bypass_roles_see_everything(self, acl):
        """bypass 角色不裁剪；配置 `[]` 时管理员也被裁（合规场景）。

        变异：`_role_bypass` 直接 `return False` ⇒ 本条红。
        """
        acl.configure([_rule(allow_roles=["analyst"])])
        out, keep = ca.filter_table_info(_table(), tenant_id="t1", role="admin")
        assert [c["name"] for c in out.columns] == ["id", "phone", "amount"]
        assert keep == [0, 1, 2]

        acl.configure([_rule(allow_roles=["analyst"])], bypass=())
        out2, _ = ca.filter_table_info(_table(), tenant_id="t1", role="admin")
        assert [c["name"] for c in out2.columns] == ["id", "amount"]

    def test_original_table_info_is_not_mutated(self, acl):
        """🔴 连接器是空间级单例：原对象的 columns 必须一个字节都不少。

        变异：`columns=[dict(cols[i]) for i in keep]` → `columns=list(cols)` ⇒ 本条红。
        """
        acl.configure([_rule(allow_roles=["analyst"])])
        t = _table()
        out, _ = ca.filter_table_info(t, tenant_id="t1", role="viewer")
        assert [c["name"] for c in t.columns] == ["id", "phone", "amount"]
        assert [c["name"] for c in out.columns] == ["id", "amount"]
        assert out is not t

    def test_fully_hidden_table_disappears(self, acl):
        """整表列全被裁 ⇒ `None`（对该角色这张表不存在）。

        变异：`if not kept: return None, []` → `return table_info, []` ⇒ 本条红。
        """
        acl.configure([
            _rule(id="r1", column="id", allow_roles=[]),
            _rule(id="r2", column="phone", allow_roles=[]),
            _rule(id="r3", column="amount", allow_roles=[]),
        ])
        out, keep = ca.filter_table_info(_table(), tenant_id="t1", role="viewer")
        assert out is None and keep == []

    def test_corrupt_file_fails_closed_503(self, acl):
        """配置损坏 ⇒ `ColumnAclError`(503)，⛔ 不是「当没配置」。"""
        acl.store.path.write_text("{ not json", encoding="utf-8")
        with pytest.raises(ca.ColumnAclError) as ei:
            ca.filter_table_info(_table(), tenant_id="t1", role="viewer")
        assert ei.value.status_code == 503

    def test_bad_shape_is_broken_not_ignored(self, acl):
        """形状错误（allow_roles 不是数组）也按损坏处理 —— 缺键才是「不变」。"""
        acl.store.path.write_text('{"rules": [{"table": "cases", "column": "phone", '
                                  '"allow_roles": "analyst"}]}', encoding="utf-8")
        with pytest.raises(ca.ColumnAclError):
            ca.hidden_columns("t1", role="viewer", table="cases", columns=["phone"])

    def test_empty_role_is_most_restrictive(self, acl):
        """没传角色 ⇒ 最严：被规则点名的列一律不可见。"""
        acl.configure([_rule(allow_roles=["analyst"])])
        hidden = ca.hidden_columns(
            "t1", role="", table="cases", columns=["id", "phone"])
        assert hidden == {"phone"}

    def test_exit_union_hides_column_named_by_any_rule(self, acl):
        """出口不知道表名 ⇒ 同名列并集取严：任一规则不给就隐藏。

        变异：`if not (role and role in r.allow_roles):` → `if False:` ⇒ 本条红。
        """
        acl.configure([
            _rule(id="r1", table="cases", column="phone", allow_roles=["viewer"]),
            _rule(id="r2", table="users", column="phone", allow_roles=["analyst"]),
        ])
        assert ca.hidden_columns_any_table("t1", role="viewer") == {"phone"}
        # 🔴 库未知时必须按「可能命中」处理（带 db 的规则不能在出口静默失效）
        acl.configure([_rule(db="hidden_db", allow_roles=["analyst"])])
        assert ca.hidden_columns_any_table("t1", role="viewer") == {"phone"}
        assert ca.hidden_columns_any_table(
            "t1", role="viewer", db_name="other_db") == set()


# ---------------------------------------------------------------- 文本 / 样例


class TestTrim:
    def test_string_literal_is_not_a_column_reference(self):
        """`WHERE s='phone'` 里的字符串值不是列引用。

        变异：`stripped = _STRING_LITERAL_RE.sub(" ", text)` → `stripped = text` ⇒ 本条红。
        """
        assert ca.references_hidden("SELECT * FROM cases WHERE s='phone'", {"phone"}) is False
        assert ca.references_hidden("SELECT phone FROM cases", {"phone"}) is True

    def test_chinese_column_names_are_extracted(self):
        """🔴 中文列名必须能被抠出来 —— 否则隐藏列判定对中文库**整体失效**。

        漏在哪儿（都是数据面）：缓存命中时复验「这段 SQL 有没有引用当前角色看不见的列」，
        漏了就直接复用别人的 SQL 并执行；指标/术语/关联/语料里引用隐藏列的也通通放行。
        """
        assert "发生时间" in ca.identifiers_in("SUM(发生时间)")
        assert "辖区" in ca.identifiers_in("SELECT `辖区` FROM accidents")
        assert ca.references_hidden("SELECT 发生时间 FROM accidents", {"发生时间"}) is True
        assert ca.references_hidden("SELECT * FROM accidents WHERE 辖区 = '城区'",
                                    {"辖区"}) is True
        # 中文**字符串值**仍不是列引用（先摘字面量那一步对中文同样生效）
        assert ca.references_hidden("SELECT * FROM accidents WHERE 辖区 = '城区'",
                                    {"城区"}) is False

    def test_sample_rows_are_trimmed_by_same_indices(self, acl):
        """🔴 裁列必须同时按同一下标裁样例（否则值串位）。

        变异：`row[i] for i in keep_indices` → `row[j] for j in range(len(...))` ⇒ 本条红。
        """
        rows = [[1, "138", 9], [2, "139", 8]]
        out = ca.trim_rows(rows, [0, 2])
        assert out == [[1, 9], [2, 8]]

    def test_metric_expression_with_hidden_column_is_dropped(self, acl):
        """`metric.expr` 会逐字进提示词 ⇒ 依赖隐藏列的指标整条不出现。

        变异：`if not self._metric_columns_visible(metric): continue` → `if False` ⇒ 本条红。
        """
        acl.configure([_rule(allow_roles=["analyst"])])
        metric = Metric(id="m1", name="手机号数", expr="COUNT(DISTINCT phone)",
                        default_table="cases")
        store = SimpleNamespace(ensure_loaded=lambda: None, terms=[], metrics=[metric],
                                relations=[])
        resolver = SemanticResolver(store=store, tenant_id="t1", role="viewer")
        resolver._record_hits = lambda result: None
        result = resolver.resolve("手机号数")
        assert result.matched_metrics == []
        assert "phone" not in result.prompt_snippet

    def test_fewshot_example_using_hidden_column_is_dropped(self, acl, monkeypatch):
        """示例 SQL 与提示词同一条边界。

        变异：`examples = [ex for ex in examples if not references_hidden(...)]`
        → `examples = list(examples)` ⇒ 本条红。
        """
        acl.configure([_rule(allow_roles=["analyst"])])
        retriever = object.__new__(fr.FewShotRetriever)
        examples = [
            FewShotExample(id="a", question="看手机号", sql="SELECT phone FROM cases"),
            FewShotExample(id="b", question="看金额", sql="SELECT amount FROM cases"),
        ]

        async def _retrieve(question, top_k=5, human_only=True, min_similarity=None):
            return list(examples)

        retriever.retrieve = _retrieve
        hidden = ca.hidden_columns_any_table("t1", role="viewer")
        import asyncio
        text = asyncio.run(retriever.retrieve_prompt("看金额", hidden_columns=hidden))
        assert "phone" not in text
        assert "amount" in text

    def test_prompt_does_not_contain_hidden_column(self, acl, monkeypatch):
        """schema 提示词按角色裁列，样例按同一下标裁。

        变异：`visible, keep = filter_table_info(...)` → `visible, keep = t, 全下标` ⇒ 本条红。
        """
        acl.configure([_rule(allow_roles=["analyst"])])
        monkeypatch.setattr(settings, "schema_sample_rows", 3)
        monkeypatch.setattr("octoever.db.tenant_connector.get_connector",
                            lambda *a, **k: _FakeConnector())
        monkeypatch.setattr(sr, "rls_restricts_samples", lambda *a, **k: False)

        retriever = object.__new__(schr.SchemaRetriever)
        retriever._tenant_id = "t1"
        retriever._datasource_id = ""
        retriever._db_name = ""
        retriever._db_names = None

        async def _retrieve(question, top_k=8, role=None, **kwargs):
            # **kwargs：`retrieve_prompt` 现在还会传 trace=（O-11 观测），替身跟着放宽
            return [_table()]

        retriever.retrieve = _retrieve

        import asyncio
        text = asyncio.run(retriever.retrieve_prompt("看看", role="viewer"))
        assert "phone" not in text
        assert "id" in text and "amount" in text
        # 样例行按 [id, amount] 两列输出，不可能出现 3 列
        assert "amount=" in text

    def test_retrieve_filters_columns_before_rerank(self, acl, monkeypatch):
        """🔴 检索面也裁列：精排输入与返回的 `TableInfo` 都不得含隐藏列。

        此前只裁了提示词（输出面），精排文档仍是全量 DDL ⇒ 隐藏列的列名/注释
        照样参与打分。整表列全被裁时，这张表对该角色不存在，连候选都不该有。

        变异：`if role is not None:` → `if False:` ⇒ 本条红（phone 回到精排文档里）。
        """
        acl.configure([
            _rule(allow_roles=["analyst"]),
            _rule(id="r2", table="only_hidden", allow_roles=["analyst"]),
        ])
        retriever = object.__new__(schr.SchemaRetriever)
        retriever._tenant_id = "t1"
        retriever._datasource_id = ""
        retriever._db_name = ""
        retriever._db_names = None

        candidates = [_table(), _table(name="only_hidden", columns=("phone",))]

        class _Coll:
            def count(self):
                return len(candidates)

            def query(self, query_embeddings, n_results, include):
                return {"metadatas": [[{
                    "table_name": t.name,
                    "columns_json": json.dumps(t.columns),
                    "fks_json": "[]",
                } for t in candidates]]}

        async def _embed_single(text):
            return [0.0] * 4

        seen_docs: list[str] = []

        async def _aretank(question, docs, model=None):
            seen_docs.extend(docs)
            return [1.0] * len(docs)

        retriever._collection = _Coll()
        retriever._provider = SimpleNamespace(embed_single=_embed_single)
        retriever._reranker = SimpleNamespace(aretank=_aretank)
        monkeypatch.setattr(settings, "rerank_min_count", 1)

        import asyncio
        out = asyncio.run(retriever.retrieve(
            "看看", top_k=2, expand_fk=False, role="viewer"))
        assert [t.name for t in out] == ["cases"], "整表列被裁光的表不该出现在候选里"
        assert "phone" not in [c["name"] for c in out[0].columns]
        assert seen_docs and all("phone" not in d for d in seen_docs), \
            "精排文档里仍有隐藏列"

        # 无身份上下文（role=None）= 不裁，行为与旧版逐字节一致
        seen_docs.clear()
        out_all = asyncio.run(retriever.retrieve("看看", top_k=2, expand_fk=False))
        assert {t.name for t in out_all} == {"cases", "only_hidden"}
        assert any(c["name"] == "phone" for t in out_all for c in t.columns)

    def test_metric_visibility_helper_hides_dependency(self, acl):
        """指标清单/查询共用的可见性判定。

        变异：`return text_allowed(...)` → `return True or text_allowed(...)` ⇒ 本条红。
        """
        acl.configure([_rule(allow_roles=["analyst"])])
        metric = SimpleNamespace(expr="COUNT(DISTINCT phone)", default_filter="",
                                 default_table="cases")
        assert rm._metric_columns_visible(
            metric, tenant_id="t1", role="viewer") is False
        assert rm._metric_columns_visible(
            metric, tenant_id="t1", role="analyst") is True


# ---------------------------------------------------------------- 采样投影


class _Preparer:
    def quote(self, ident):
        return f'"{ident}"'


class _FakeConnector:
    def __init__(self):
        self.engine = SimpleNamespace(dialect=SimpleNamespace(identifier_preparer=_Preparer()))

    def get_table_sample(self, table_name, limit=3):
        # 三列 [id, phone, amount] 的样例行 —— 裁列后必须只剩两列
        return [[1, "138", 9]]


class _FakeExecutor:
    def __init__(self, rows=None):
        self.result = ExecuteResult(success=True, sql="", columns=["id"],
                                    rows=list(rows or []), row_count=len(rows or []))
        self.calls: list[str] = []

    async def execute_async(self, sql, **_kw):
        self.calls.append(sql)
        return self.result


class _FakeMasker:
    def apply_with_report(self, columns, rows, *, role_level=None):
        return rows, SimpleNamespace()


@pytest.fixture
def sampling(monkeypatch):
    state = SimpleNamespace(executor=_FakeExecutor(rows=[(1,)]),
                            connector=_FakeConnector())
    monkeypatch.setattr(sr, "get_connector", lambda *a, **k: state.connector)
    monkeypatch.setattr(sr, "get_executor", lambda *a, **k: state.executor)
    monkeypatch.setattr(sr, "apply_rls", lambda **kw: ApplyResult(sql=kw["sql"], applied=0))
    monkeypatch.setattr("octoever.utils.data_masking.get_masker",
                        lambda *a, **k: _FakeMasker())
    return state


async def _fetch(**kw):
    base = dict(tenant_id="t1", username="u", role="viewer", table="cases", limit=5)
    base.update(kw)
    return await sr.fetch_sample(**base)


class TestSampleProjection:
    async def test_fetch_sample_selects_only_visible_columns(self, sampling):
        """🔴 只 SELECT 可见列（⛔ `SELECT *` 取回来再删）。

        变异：`if visible_columns is None:` → `if True:` ⇒ 本条红。
        """
        await _fetch(visible_columns=["id", "amount"])
        sql = sampling.executor.calls[0]
        assert sql.startswith('SELECT "id", "amount" FROM')
        assert "SELECT *" not in sql

    async def test_all_columns_hidden_takes_no_rows(self, sampling):
        """全列不可见 ⇒ 连 SQL 都不发。

        变异：`if not names: return SampleResult()` → `if False:` ⇒ 本条红。
        """
        out = await _fetch(visible_columns=[])
        assert out.rows == [] and sampling.executor.calls == []

    async def test_no_projection_keeps_select_star(self, sampling):
        """不传可见列 ⇒ 行为逐字节不变（升级兼容）。"""
        await _fetch()
        assert sampling.executor.calls[0].startswith("SELECT * FROM")


# ---------------------------------------------------------------- 管理面（批 B）


class _Conn:
    """连接器替身：`get_all_tables_info` 要么给表、要么抛（内省失败只提示）。"""

    def __init__(self, tables=None, error: Exception | None = None):
        self.tables = list(tables or [])
        self.error = error

    def get_all_tables_info(self):
        if self.error is not None:
            raise self.error
        return self.tables


def _body_req(payload):
    class _R:
        async def json(self):
            return payload
    return _R()


@pytest.fixture
def mgmt(acl, monkeypatch):
    """管理面：模块级 import 必须打在 `routes_column_acl` 命名空间上。"""
    import octoever.api.routes_column_acl as RC

    perms: list[tuple[str, str]] = []
    actions: list[tuple[str, str]] = []
    conn = {"obj": _Conn([_table()])}
    monkeypatch.setattr(RC, "get_tenant", lambda request: "t1")
    monkeypatch.setattr(RC, "get_acl_store", lambda tenant_id="default": acl.store)
    monkeypatch.setattr(
        RC, "require_permission",
        lambda request, perm: (perms.append((perm, "alice")), "alice")[1])
    monkeypatch.setattr(
        RC, "audit_action",
        lambda request, action, detail: actions.append((action, detail)))
    monkeypatch.setattr(RC, "get_connector", lambda *a, **k: conn["obj"])
    return SimpleNamespace(store=acl.store, path=acl.store.path, configure=acl.configure,
                           perms=perms, actions=actions, conn=conn)


class TestManagement:
    async def test_get_exposes_roles_and_marks_broken(self, mgmt):
        """损坏也回 200 + 原因：界面的唯一任务是说清「为什么坏」。

        变异：`"broken": policy.is_broken` → `"broken": False` ⇒ 本条红
        （界面会把一份坏配置显示成空的合法配置）。
        """
        mgmt.path.write_text("{not json", encoding="utf-8")
        from octoever.api.routes_column_acl import get_column_acl

        out = await get_column_acl(object())
        assert out["exists"] is True and out["broken"] is True and out["broken_reason"]
        assert out["rules"] == []
        assert {r["id"] for r in out["available_roles"]} == {
            "super_admin", "admin", "analyst", "editor", "viewer"}
        # 「管理员也受约束」开关关掉时要恢复的出厂名单 —— 由后端下发，⛔ 前端别硬编码
        assert out["default_bypass_roles"] == ["super_admin", "admin"]
        assert mgmt.perms == [("masking_config", "alice")]

    async def test_put_missing_required_key_is_400_and_untouched(self, mgmt):
        """🔴 整份覆盖写：缺键 ≠ 空数组。少传 `rules` 就会清空全空间规则。

        变异：把必填键循环改成 `if False:` ⇒ 本条红（缺键被当成空配置落盘）。
        """
        from octoever.api.routes_column_acl import put_column_acl

        mgmt.configure([_rule()])
        before = mgmt.path.read_text(encoding="utf-8")

        for missing in ("enabled", "rules"):
            payload = {"enabled": True, "rules": [_rule().to_dict()]}
            payload.pop(missing)
            with pytest.raises(HTTPException) as ei:
                await put_column_acl(_body_req(payload))
            assert ei.value.status_code == 400 and missing in ei.value.detail
            assert mgmt.path.read_text(encoding="utf-8") == before
        assert mgmt.actions == []
        # 每次请求都过权限门（两条缺键各打一次）
        assert mgmt.perms == [("system_config", "alice")] * 2

    async def test_put_rejects_unknown_role_without_saving(self, mgmt):
        """拼错角色名 = 静默变成「谁都不给」，界面上看不出任何异常。

        变异：`_validate_roles(new)` 前加 `if False:` ⇒ 本条红（坏角色名照存）。
        """
        from octoever.api.routes_column_acl import put_column_acl

        mgmt.configure([_rule()])
        before = mgmt.path.read_text(encoding="utf-8")

        with pytest.raises(HTTPException) as ei:
            await put_column_acl(_body_req(
                {"enabled": True, "rules": [_rule(allow_roles=["analist"]).to_dict()]}))
        assert ei.value.status_code == 400 and "未知角色" in ei.value.detail
        assert mgmt.path.read_text(encoding="utf-8") == before
        assert mgmt.actions == []

    async def test_put_rejects_empty_allow_roles_without_saving(self, mgmt):
        """空数组在读写侧语义是「谁都不给」；管理接口收到的空数组几乎都是漏传，
        落盘等于把整列对所有人关掉，而界面看起来是「保存成功」。"""
        from octoever.api.routes_column_acl import put_column_acl

        mgmt.configure([_rule()])
        before = mgmt.path.read_text(encoding="utf-8")

        with pytest.raises(HTTPException) as ei:
            await put_column_acl(_body_req(
                {"enabled": True, "rules": [_rule(allow_roles=[]).to_dict()]}))
        assert ei.value.status_code == 400 and "不能为空" in ei.value.detail
        assert mgmt.path.read_text(encoding="utf-8") == before

    async def test_put_malformed_policy_is_400_and_untouched(self, mgmt):
        """`from_dict` 校验不过 ⇒ 400 且**不落盘**：坏策略会让所有读面 503。

        变异：把 `raise HTTPException(...)` 换成 `new = AclPolicy.empty()` ⇒ 本条红
        （坏请求把全空间规则静默清空）。
        """
        from octoever.api.routes_column_acl import put_column_acl

        mgmt.configure([_rule()])
        before = mgmt.path.read_text(encoding="utf-8")

        with pytest.raises(HTTPException) as ei:
            await put_column_acl(_body_req(
                {"enabled": True, "rules": [{"column": "phone"}]}))   # 缺 table
        assert ei.value.status_code == 400 and "校验失败" in ei.value.detail
        assert mgmt.path.read_text(encoding="utf-8") == before
        assert mgmt.actions == []

    async def test_put_saves_audits_diff_and_ignores_client_identity(self, mgmt):
        """审计 diff 用「数据源|库|表.列」而不是 `id`：`id` 缺省时按位置生成，
        调一下顺序就会让没变的规则同时算 added + removed。

        变异：`_rule_keys` 改成 `f"{r.id}"` ⇒ 本条红（added 变成位置 id）。
        """
        from octoever.api.routes_column_acl import put_column_acl

        mgmt.configure([_rule()])
        payload = {
            "enabled": True,
            "admin_bypass_roles": ["super_admin"],
            "rules": [
                _rule().to_dict(),
                _rule(id="r2", column="amount", allow_roles=["admin"]).to_dict(),
            ],
            "updated_by": "not-alice",          # 🔴 不透传客户端身份
            "updated_at": "1999-01-01T00:00:00",
        }

        out = await put_column_acl(_body_req(payload))
        assert out["enabled"] is True and len(out["rules"]) == 2
        assert out["updated_by"] == "alice" and out["updated_at"] != "1999-01-01T00:00:00"
        assert out["warnings"] == []

        saved = json.loads(mgmt.path.read_text(encoding="utf-8"))
        assert len(saved["rules"]) == 2 and saved["updated_by"] == "alice"

        action, detail = mgmt.actions[0]
        assert action == "列级权限配置"
        payload = json.loads(detail)
        assert payload["added"] == ["||cases.amount"] and payload["removed"] == []
        assert payload["enabled"] is True and payload["rules"] == 2

    async def test_put_recovers_from_broken_file(self, mgmt):
        """配置损坏时 PUT 是唯一恢复路径 —— ⛔ 不能因为旧文件坏就拒写。"""
        from octoever.api.routes_column_acl import put_column_acl

        mgmt.path.write_text("{broken", encoding="utf-8")
        out = await put_column_acl(_body_req(
            {"enabled": True, "rules": [_rule().to_dict()]}))
        assert out["broken"] is False and out["broken_reason"] == ""
        assert len(json.loads(mgmt.path.read_text(encoding="utf-8"))["rules"]) == 1

    async def test_schema_mismatch_warns_but_still_saves(self, mgmt):
        """表/列对不上 **只提示**（多库/未内省时硬拒会让规则根本存不进去）。

        变异：PUT 里 `warnings=warnings` 去掉 ⇒ 本条红（提示丢了，管理员以为校验通过）。
        """
        from octoever.api.routes_column_acl import put_column_acl

        out = await put_column_acl(_body_req({"enabled": True, "rules": [
            _rule(datasource="ds1", table="cases", column="nope").to_dict(),
            _rule(id="r2", datasource="ds1", table="ghost", column="id").to_dict(),
        ]}))
        assert len(out["rules"]) == 2                  # 落盘了
        joined = " / ".join(out["warnings"])
        assert "cases.nope" in joined and "ghost" in joined
        assert len(json.loads(mgmt.path.read_text(encoding="utf-8"))["rules"]) == 2

    async def test_connector_failure_warns_but_still_saves(self, mgmt):
        """内省失败 ≠ 配置错误：仍然保存，只把「没校验过」说清楚。"""
        from octoever.api.routes_column_acl import put_column_acl

        mgmt.conn["obj"] = _Conn(error=RuntimeError("db down"))
        out = await put_column_acl(_body_req({"enabled": True, "rules": [
            _rule(datasource="ds1").to_dict()]}))
        assert out["warnings"] and "无法内省" in out["warnings"][0]
        assert len(out["rules"]) == 1

    async def test_non_module_route_is_registered(self):
        """`/api/v1/column-acl` 必须归平台层，否则模块闸门一关管理员改不了配置。"""
        from octoever.cost.store import NON_MODULE_ROUTES

        assert "/api/v1/column-acl" in NON_MODULE_ROUTES


# ---------------------------------------------------------------- 变异装置

MUTATIONS = [
    ("C1 未点名的列被当作隐藏", "src/octoever/utils/column_acl.py",
     "        hits = by_col.get((col or \"\").lower())\n        if not hits:\n            continue\n",
     "        hits = by_col.get((col or \"\").lower())\n        if False:\n            continue\n",
     "tests/test_column_acl.py::TestPolicy::test_unmentioned_columns_stay_visible"),
    ("C2 管理员绕过失效", "src/octoever/utils/column_acl.py",
     "    return bool(role) and role in policy.admin_bypass_roles\n",
     "    return False\n",
     "tests/test_column_acl.py::TestPolicy::test_admin_bypass_roles_see_everything"),
    ("C3 空 allow_roles 变成人人可见", "src/octoever/utils/column_acl.py",
     "        if not any(role and role in r.allow_roles for r in hits):\n",
     "        if not any((not r.allow_roles) or role in r.allow_roles for r in hits):\n",
     "tests/test_column_acl.py::TestPolicy::test_role_trim_and_empty_allow_roles"),
    ("C4 同列多规则从并集变交集", "src/octoever/utils/column_acl.py",
     "        if not any(role and role in r.allow_roles for r in hits):\n",
     "        if not all(role and role in r.allow_roles for r in hits):\n",
     "tests/test_column_acl.py::TestPolicy::test_union_of_rules_is_permissive"),
    ("C5 改动共享 TableInfo 的列", "src/octoever/utils/column_acl.py",
     "        columns=[dict(cols[i]) for i in keep],\n",
     "        columns=list(cols),\n",
     "tests/test_column_acl.py::TestPolicy::test_original_table_info_is_not_mutated"),
    ("C6 全裁光的表仍返回", "src/octoever/utils/column_acl.py",
     "    if not kept:\n        return None, []\n",
     "    if not kept:\n        return table_info, []\n",
     "tests/test_column_acl.py::TestPolicy::test_fully_hidden_table_disappears"),
    ("C7 出口并集判定失效", "src/octoever/utils/column_acl.py",
     "        if not (role and role in r.allow_roles):\n",
     "        if False:\n",
     "tests/test_column_acl.py::TestPolicy::test_exit_union_hides_column_named_by_any_rule"),
    ("C8 字符串字面量被当作列名", "src/octoever/utils/column_acl.py",
     "    stripped = _STRING_LITERAL_RE.sub(\" \", text)\n",
     "    stripped = text\n",
     "tests/test_column_acl.py::TestTrim::test_string_literal_is_not_a_column_reference"),
    # 词法退回 ASCII-only：中文列名抠不出 ⇒ 缓存复验/指标可见性/语料过滤对中文库整体放行
    ("C8b 标识符词法退回 ASCII-only（中文隐藏列一路放行）",
     "src/octoever/utils/column_acl.py",
     r'_IDENT_RE = re.compile(r"[A-Za-z_一-鿿][A-Za-z0-9_$一-鿿]*")',
     r'_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")',
     "tests/test_column_acl.py::TestTrim::test_chinese_column_names_are_extracted"),
    ("C9 样例裁列丢失位置对齐", "src/octoever/utils/column_acl.py",
     "    return [[row[i] if i < len(row) else None for i in keep_indices] for row in rows]\n",
     "    return [[row[j] if j < len(row) else None for j in range(len(keep_indices))] for row in rows]\n",
     "tests/test_column_acl.py::TestTrim::test_sample_rows_are_trimmed_by_same_indices"),
    ("C10 采样退回 SELECT *", "src/octoever/utils/sample_rows.py",
     "    if visible_columns is None:\n        sql = f\"SELECT * FROM {ref} LIMIT {n}\"\n",
     "    if True:\n        sql = f\"SELECT * FROM {ref} LIMIT {n}\"\n",
     "tests/test_column_acl.py::TestSampleProjection::test_fetch_sample_selects_only_visible_columns"),
    ("C11 全列隐藏仍发 SQL", "src/octoever/utils/sample_rows.py",
     "        if not names:\n            # 全列不可见 ⇒ 一行都不取（连 SQL 都不发）\n            return SampleResult()\n",
     "        if False:\n            return SampleResult()\n",
     "tests/test_column_acl.py::TestSampleProjection::test_all_columns_hidden_takes_no_rows"),
    ("C12 schema 提示词不裁列", "src/octoever/schema/retriever.py",
     "            visible, keep = filter_table_info(\n                t, tenant_id=self._tenant_id, role=role,\n                datasource_id=self._datasource_id or \"\",\n                db_name=self._db_name or \"\",\n            )\n",
     "            visible, keep = t, list(range(len(t.columns)))\n",
     "tests/test_column_acl.py::TestTrim::test_prompt_does_not_contain_hidden_column"),
    ("C13 指标表达式不过滤", "src/octoever/semantic/resolver.py",
     "            if not self._metric_columns_visible(metric):\n                continue\n",
     "            if False:\n                continue\n",
     "tests/test_column_acl.py::TestTrim::test_metric_expression_with_hidden_column_is_dropped"),
    ("C14 few-shot 示例不过滤", "src/octoever/fewshot/retriever.py",
     "            examples = [ex for ex in examples\n                        if not references_hidden(getattr(ex, \"sql\", \"\") or \"\", hidden_columns)]\n",
     "            examples = list(examples)\n",
     "tests/test_column_acl.py::TestTrim::test_fewshot_example_using_hidden_column_is_dropped"),
    ("C15 指标可见性恒真", "src/octoever/api/routes_metrics.py",
     "    return text_allowed(\n        tenant_id, role=role, text=_metric_expr_text(metric),\n",
     "    return True or text_allowed(\n        tenant_id, role=role, text=_metric_expr_text(metric),\n",
     "tests/test_column_acl.py::TestTrim::test_metric_visibility_helper_hides_dependency"),
    # ---- 批 B：管理面 ----
    ("C16 管理面不校验角色名", "src/octoever/api/routes_column_acl.py",
     "    _validate_roles(new)\n",
     "    if False:\n        _validate_roles(new)\n",
     "tests/test_column_acl.py::TestManagement::test_put_rejects_unknown_role_without_saving"),
    ("C17 缺键被当成空配置", "src/octoever/api/routes_column_acl.py",
     "    for key in _REQUIRED_KEYS:\n",
     "    for key in []:\n",
     "tests/test_column_acl.py::TestManagement::test_put_missing_required_key_is_400_and_untouched"),
    ("C18 GET 把坏配置报成正常", "src/octoever/api/routes_column_acl.py",
     '        "broken": policy.is_broken,\n',
     '        "broken": False,\n',
     "tests/test_column_acl.py::TestManagement::test_get_exposes_roles_and_marks_broken"),
    ("C19 坏策略静默落成空策略", "src/octoever/api/routes_column_acl.py",
     '        raise HTTPException(status_code=400, detail=f"列级权限策略校验失败: {e}") from e\n',
     "        new = AclPolicy.empty()\n",
     "tests/test_column_acl.py::TestManagement::test_put_malformed_policy_is_400_and_untouched"),
    ("C20 管理面吞掉 schema 提示", "src/octoever/api/routes_column_acl.py",
     "    return _payload(store, new, warnings=warnings)\n",
     "    return _payload(store, new)\n",
     "tests/test_column_acl.py::TestManagement::test_schema_mismatch_warns_but_still_saves"),
    ("C21 审计 diff 用位置 id", "src/octoever/api/routes_column_acl.py",
     '        f"{r.datasource}|{r.db}|{r.table}.{r.column}" for r in rules)\n',
     '        f"{r.id}" for r in rules)\n',
     "tests/test_column_acl.py::TestManagement::test_put_saves_audits_diff_and_ignores_client_identity"),
    ("C22 写入不记操作人", "src/octoever/api/routes_column_acl.py",
     "    store.save(new, by=username)\n",
     "    store.save(new)\n",
     "tests/test_column_acl.py::TestManagement::test_put_saves_audits_diff_and_ignores_client_identity"),
    ("C23 端点漏登平台层", "src/octoever/cost/store.py",
     '    "/api/v1/column-acl",\n',
     '    "/api/v1/column-acl-x",\n',
     "tests/test_column_acl.py::TestManagement::test_non_module_route_is_registered"),

    ("C24 管理面不下发出厂旁路名单（「管理员也受约束」开关无法恢复默认值）",
     "src/octoever/api/routes_column_acl.py",
     '        "default_bypass_roles": default_bypass_roles(),\n',
     '        "default_bypass_roles": [],\n',
     "tests/test_column_acl.py::TestManagement::test_get_exposes_roles_and_marks_broken"),

    # 检索面漏裁：精排文档与候选表仍带隐藏列（输出面裁了，检索面没裁）
    ("C25 检索面不裁列（隐藏列照样进精排与候选）",
     "src/octoever/schema/retriever.py",
     "        if role is not None:\n            tables = self._visible_tables(tables, role)\n",
     "        if False:\n            tables = self._visible_tables(tables, role)\n",
     "tests/test_column_acl.py::TestTrim::test_retrieve_filters_columns_before_rerank"),
]
