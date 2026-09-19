"""
零覆盖率补冒烟 —— 为 pytest 覆盖率报告里 0% 的模块补最低限度的行为断言。

覆盖目标（此前从未被任何测试 import → coverage 报 0%）：
  - octoever/reranker_service.py      精排微服务：sigmoid 归一化 / 模型路径解析 / 请求模型选择
  - octoever/extraction/dag_engine.py DAG 执行器：拓扑排序 / 单元格安全化 / 上游数据收集 / run 早退
  - octoever/utils/favorites_store.py 收藏夹 CRUD（走 meta 库，conftest 重定向到 SQLite）
  - octoever/utils/insight_feedback.py 洞察反馈 add/stats/200 条上限
  - octoever/background.py            成本阈值换算 / 成本告警发送（渠道模板替换）
"""

import asyncio
from types import SimpleNamespace

import pytest

from octoever.background import _get_threshold_val, _send_cost_alert
from octoever.config import settings
from octoever.extraction.dag_engine import ChainItem, DAGExecutor
from octoever.reranker_service import _resolve_model_path, _resolve_request_model, _sigmoid
from octoever.utils.favorites_store import get_favorites_store
from octoever.utils.insight_feedback import get_insight_feedback_store

# ── reranker_service ────────────────────────────────────────────────────

class TestSigmoid:
    def test_zero_midpoint(self):
        assert _sigmoid(0) == pytest.approx(0.5)

    def test_monotonic_and_clamped(self):
        assert _sigmoid(10) > _sigmoid(0) > _sigmoid(-10)
        # 输入被钳到 ±50，避免 exp 溢出；极限输入不会返回越界值（float 下边界饱和到 1.0）
        assert 0.0 < _sigmoid(1e9) <= 1.0
        assert 0.0 <= _sigmoid(-1e9) < 1.0

    def test_positive_direction(self):
        assert _sigmoid(3) > 0.5
        assert _sigmoid(-3) < 0.5


class TestResolveModelPath:
    def test_local_dir_missing_returns_hf_name(self, monkeypatch):
        monkeypatch.setattr(settings, "reranker_local_dir", "no/such/model/dir")
        monkeypatch.setattr(settings, "reranker_model_name", "BAAI/test-model")
        assert _resolve_model_path() == "BAAI/test-model"

    def test_local_dir_exists_returns_local_path(self, monkeypatch, tmp_path):
        monkeypatch.setattr(settings, "reranker_local_dir", str(tmp_path))
        monkeypatch.setattr(settings, "reranker_model_name", "BAAI/test-model")
        assert _resolve_model_path() == str(tmp_path)


class TestResolveRequestModel:
    def test_empty_returns_default(self, monkeypatch):
        fake = object()
        monkeypatch.setattr("octoever.reranker_service.model", fake)
        assert _resolve_request_model(None) is fake
        assert _resolve_request_model("") is fake

    def test_unknown_model_falls_back_to_default(self, monkeypatch):
        fake = object()
        monkeypatch.setattr("octoever.reranker_service.model", fake)
        monkeypatch.setattr(settings, "reranker_local_dir", "no/such/model/dir")
        # 本地目录不存在 → cand 校验不过 → 回退默认模型
        assert _resolve_request_model("never-deployed-model-xyz") is fake

    def test_default_alias_by_directory_name(self, monkeypatch):
        fake = object()
        monkeypatch.setattr("octoever.reranker_service.model", fake)
        monkeypatch.setattr("octoever.reranker_service._default_model_name",
                           "/opt/octoever/data/models/bge-reranker-base")
        # 目录名 / HF 名 / 完整路径 任意形式都应命中默认模型，避免重复加载
        assert _resolve_request_model("bge-reranker-base") is fake
        assert _resolve_request_model("/opt/octoever/data/models/bge-reranker-base") is fake

    def test_cached_extra_model_hit(self, monkeypatch):
        cached = object()
        monkeypatch.setattr("octoever.reranker_service._extra_models", {"my-model": cached})
        assert _resolve_request_model("my-model") is cached


# ── extraction/dag_engine ───────────────────────────────────────────────

def _executor() -> DAGExecutor:
    return DAGExecutor(engine=None)


class TestTopologicalSort:
    def test_linear_chain_keeps_order(self):
        nodes = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
        edges = [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]
        order = [n["id"] for n in _executor()._topological_sort(nodes, edges)]
        assert order == ["a", "b", "c"]

    def test_edges_to_unknown_nodes_ignored(self):
        nodes = [{"id": "a"}, {"id": "b"}]
        edges = [{"from": "a", "to": "zzz"}]  # zzz 不在节点集 → 跳过
        order = [n["id"] for n in _executor()._topological_sort(nodes, edges)]
        assert set(order) == {"a", "b"}

    def test_cycle_returns_partial_without_crash(self):
        nodes = [{"id": "a"}, {"id": "b"}]
        edges = [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}]
        order = _executor()._topological_sort(nodes, edges)
        assert len(order) < len(nodes)  # Kahn 检测到环路，不返回全量


class TestCellSafe:
    def test_none_becomes_empty(self):
        assert _executor()._cell_safe(None) == ""

    def test_dict_becomes_json(self):
        assert _executor()._cell_safe({"a": 1}) == '{"a": 1}'

    def test_scalar_passthrough(self):
        assert _executor()._cell_safe("x") == "x"
        assert _executor()._cell_safe(1.5) == 1.5


class TestGetUpstreamItems:
    def test_no_incoming_edge_returns_empty(self):
        assert _executor()._get_upstream_items("b", [], {}) == []

    def test_condition_port_filters_branch(self):
        outputs = {"c": [
            ChainItem(id="1", metadata={"_branch": "true"}),
            ChainItem(id="2", metadata={"_branch": "false"}),
        ]}
        got = _executor()._get_upstream_items(
            "b", [{"from": "c", "to": "b", "port": "true"}], outputs)
        assert [i.id for i in got] == ["1"]

    def test_dedup_same_item_via_two_edges(self):
        items = [ChainItem(id="1")]
        outputs = {"a": items}
        got = _executor()._get_upstream_items(
            "b", [{"from": "a", "to": "b"}, {"from": "a", "to": "b"}], outputs)
        assert [i.id for i in got] == ["1"]


@pytest.mark.asyncio
async def test_dag_run_early_returns():
    """空策略 / 空 DAG 直接返回 []，不触碰 engine。"""
    ex = _executor()
    assert await ex.run(None, object()) == []
    assert await ex.run({}, object()) == []
    assert await ex.run({"config": {"dag_nodes": [], "dag_edges": []}}, object()) == []


# ── utils/favorites_store ───────────────────────────────────────────────

def test_favorites_crud():
    store = get_favorites_store("fav_smoke")
    fav = store.add("取名", "查询问题", "SELECT 1", group="研发")
    assert fav.id and fav.group == "研发"

    # 同 question+sql → 去重不新增；已有记录缺 insight 时二次提交补齐
    fav2 = store.add("取名", "查询问题", "SELECT 1", insight="洞察B")
    assert fav2.id == fav.id
    assert len(store.list_all()) == 1
    assert store.list_all()[0].insight == "洞察B"

    # 分组管理
    assert store.rename_group("研发", "数据组")
    assert "数据组" in store.list_groups() and "研发" not in store.list_groups()
    assert len(store.list_all(group="数据组")) == 1

    # 删除
    assert store.delete(fav.id)
    assert len(store.list_all()) == 0
    assert not store.delete(fav.id)  # 已删 → False

    # 按问题删除
    store.add("a", "q-del", "SQL")
    assert store.delete_by_question("q-del")
    assert not store.delete_by_question("q-del")


def test_favorites_group_guard():
    store = get_favorites_store("fav_smoke2")
    assert not store.rename_group("默认", "改名")   # 默认组不可改
    assert not store.delete_group("默认")          # 默认组不可删
    assert not store.add_group("  ")              # 空白分组名拒绝


# ── utils/insight_feedback ──────────────────────────────────────────────

def test_insight_feedback_add_and_stats():
    store = get_insight_feedback_store("ifb_smoke")
    fb = store.add("今天销量多少", "SELECT SUM(amount)", "本月销量 100 件", "up")
    assert fb.id and fb.rating == "up"

    # upsert：同 question + insight 前 200 字相同 → 更新 rating
    fb2 = store.add("今天销量多少", "SELECT SUM(amount)", "本月销量 100 件", "down", "改判")
    assert fb2.id == fb.id
    assert fb2.rating == "down"

    stats = store.stats()
    assert stats["total"] == 1
    assert stats["up"] == 0 and stats["down"] == 1
    assert stats["rate"] == 0.0

    assert len(store.list_all()) == 1
    assert store.list_all()[0].comment == "改判"


def test_insight_feedback_caps_at_200():
    store = get_insight_feedback_store("ifb_smoke2")
    for i in range(210):
        store.add(f"问题{i}", "SELECT 1", f"洞察正文第{i}条" + "x" * 50, "up")
    assert store.stats()["total"] <= 200  # 超 200 条自动淘汰最旧


# ── background ──────────────────────────────────────────────────────────

def test_get_threshold_val():
    assert _get_threshold_val("percent", 80, 100) == 80
    assert _get_threshold_val("fixed", 5, 100) == pytest.approx(5.0)
    assert _get_threshold_val("fixed", 5, 0) == 0  # 预算为 0 避免除零


@pytest.mark.asyncio
async def test_send_cost_alert_warn_and_template(monkeypatch):
    sent = []

    async def fake_deliver(store, channels, message, **kwargs):
        sent.append((channels, message, kwargs))
        return []

    # 打桩点从 send_alert_to_channels 上移到 deliver_alert —— 后者才是发送链路的新入口
    # （解析受众 + 发送），前者现在收的是「已解析的实例列表」而非渠道类型。
    monkeypatch.setattr("octoever.alerts.senders.deliver_alert", fake_deliver)
    m = SimpleNamespace(
        name="m3", warn_channels=["dingtalk"], limit_channels=[],
        warn_template="【{{name}}】pct={{pct}} cost={{cost}} limit={{limit}} budget={{budget}} action={{action}}",
        limit_template=None, limit_action="block",
    )
    _send_cost_alert(m, "warn", cost=5.0, budget=50.0, pct=10.0, tenant_id="ifb_smoke")
    await asyncio.sleep(0)  # 让 create_task 创建的协程跑完

    assert len(sent) == 1
    assert sent[0][0] == ["dingtalk"]
    assert sent[0][1] == "【m3】pct=10.0 cost=¥5.00 limit=¥50.00 budget=¥50.00 action=block"
    # 成本预警的受众闸门：模型没配 audience → 默认 'user'；目标是该成本模型
    assert sent[0][2]["audience"] == "user"
    assert sent[0][2]["target_type"] == "cost_model"
    assert sent[0][2]["target_id"] == "m3"


@pytest.mark.asyncio
async def test_send_cost_alert_no_channels_skips(monkeypatch):
    sent = []

    async def fake_send(channels, store, message):
        sent.append(channels)
        return []

    monkeypatch.setattr("octoever.alerts.senders.send_alert_to_channels", fake_send)
    m = SimpleNamespace(
        name="m2", warn_channels=[], limit_channels=[],
        warn_template=None, limit_template=None, limit_action="block",
    )
    _send_cost_alert(m, "warn", cost=1.0, budget=100.0, pct=1.0, tenant_id="ifb_smoke")
    await asyncio.sleep(0)
    assert sent == []  # 无渠道 → 不发送
