"""金融领域题（E1b）：同一套机制题，换一张词表。

## 它证明什么

「加领域 = 加一个包文件」如果只在代码里成立、在**题集**里还需要另写一套装置，
那这个承诺就只兑现了一半。这里复用 `tests/eg_eval_harness.py` 与
`tests/test_entity_graph_runner.py` 的假件，只多做两件事：

1. 跑之前 `vocab.set_pack(FINANCE_PACK)`（模拟租户覆盖到了金融包）；
2. schema / 种子换成金融表。

⛔ 期望仍然只写**图的性质**（节点 id / 边数 / 拒绝码 / 溯源），不写 SQL 文本。

## 为什么要有「公安词表被拒」这一条

最危险的漂移不是金融题答错，而是**装了金融包却还能产出 `phone:` 节点** ——
那意味着包没有真正接上校验，图里会混进这个领域没有的实体，而界面不会报错。
"""

from __future__ import annotations

from octoever.entity_graph import finance_pack, vocab
from octoever.entity_graph.gates import SchemaSnapshot
from tests.eg_eval_harness import Case, EvalExecutor
from tests.test_entity_graph_runner import FakeLLM, _ctx, _ok, _run, _step

__all__ = ["ACCOUNT", "CASES", "CUSTOMER"]

#: 种子：一个客户、一个账户（两题各用一个，别让两题的种子互相影响）。
CUSTOMER = "customer:C000001"
ACCOUNT = "account:6222000011112222"
PEER = "account:6222000099998888"


def _fin_schema() -> SchemaSnapshot:
    return SchemaSnapshot(
        table_names={"fin_account", "fin_txn", "fin_device_login", "fin_risk_event"},
        columns={
            "fin_account": {"account_id", "customer_id", "account_no", "balance"},
            "fin_txn": {"from_account_id", "to_account_id", "amount", "channel_code",
                        "txn_at"},
            "fin_device_login": {"customer_id", "device_id", "login_at"},
            "fin_risk_event": {"customer_id", "rule_code", "score", "happened_at"},
        },
    )


def _seeds(seed: str) -> list[dict]:
    ntype, body = seed.split(":", 1)
    return [{"id": seed, "type": ntype, "label": body}]


def _case(cid: str, title: str, outputs, results, expect: dict, *, seed=ACCOUNT) -> Case:
    def build():
        llm = FakeLLM(outputs)
        ex = EvalExecutor(results)
        ctx = _ctx(llm, ex, schema=_fin_schema(), seeds=_seeds(seed),
                   question="从这些账户出发，谁在走账、谁在共用设备")
        token = vocab.set_pack(finance_pack.FINANCE_PACK)
        try:
            events = _run(ctx)
        finally:
            vocab.reset_pack(token)
        return ctx, events

    return Case(id=cid, title=title, build=build, expect=expect)


CASES: list[Case] = [
    _case(
        "fin_finish_only", "模型直接结束：不执行、不造点",
        [], [],
        {"termination": "complete", "exec_calls": 0, "node_ids": {ACCOUNT},
         "edge_count": 0, "steps_used": 1, "provenance_min": 100},
    ),
    _case(
        "fin_holds_account", "客户持有账户：客户→账户一条边",
        [_step(
            purpose="查这个账户的户主",
            sql=("SELECT account_no AS peer FROM fin_account "
                 "WHERE account_no = :seed"),
            params={"seed": "6222000011112222"},
            produces={
                "nodes": [{"type": "customer", "id_col": "owner"}],
                "edges": [{"kind": "holds_account",
                           "source": {"type": "customer", "id_col": "owner"},
                           "target": {"ref": "node", "id": ACCOUNT},
                           "attrs": []}],
            })],
        [_ok(["owner"], [["C000001"]])],
        {"termination": "complete", "exec_calls": 1,
         "node_ids": {ACCOUNT, CUSTOMER}, "edge_count": 1,
         "denied_codes": [], "provenance_min": 100},
    ),
    _case(
        "fin_transfers_attrs", "转账带金额/笔数：属性按 sum 合并",
        [_step(
            purpose="这个账户往哪转钱",
            sql=("SELECT to_account_id AS peer, SUM(amount) AS amt, COUNT(*) AS cnt "
                 "FROM fin_txn WHERE from_account_id = 2001 GROUP BY to_account_id"),
            params={},
            produces={
                "nodes": [{"type": "account", "id_col": "peer"}],
                "edges": [{"kind": "transfers",
                           "source": {"ref": "node", "id": ACCOUNT},
                           "target": {"type": "account", "id_col": "peer"},
                           "attrs": ["amt", "cnt"]}],
            })],
        [_ok(["peer", "amt", "cnt"], [["6222000099998888", 120000, 3]])],
        {"termination": "complete", "node_ids": {ACCOUNT, PEER},
         "edge_count": 1, "exec_calls": 1, "denied_codes": [],
         "provenance_min": 100},
    ),
    _case(
        "fin_uses_device", "共用设备：客户→设备的登录关系",
        [_step(
            purpose="这个客户用哪些设备登录",
            sql=("SELECT device_id AS dev, COUNT(*) AS cnt FROM fin_device_login "
                 "WHERE customer_id = 1 GROUP BY device_id"),
            params={},
            produces={
                "nodes": [{"type": "device", "id_col": "dev"}],
                "edges": [{"kind": "uses_device",
                           "source": {"ref": "node", "id": CUSTOMER},
                           "target": {"type": "device", "id_col": "dev"},
                           "attrs": ["cnt"]}],
            })],
        [_ok(["dev", "cnt"], [["D12345678901234", 7]])],
        {"termination": "complete",
         "node_ids": {CUSTOMER, "device:D12345678901234"}, "edge_count": 1,
         "denied_codes": [], "provenance_min": 100},
        seed=CUSTOMER,
    ),
    _case(
        "fin_police_vocab_rejected", "装了金融包还产出 `phone:` 节点 ⇒ 拒绝",
        [_step(
            purpose="（故意用公安词表）",
            sql="SELECT phone AS peer FROM fin_customer",
            params={},
            produces={"nodes": [{"type": "phone", "id_col": "peer"}], "edges": []})],
        [_ok(["peer"], [["13600010001"]])],
        {"denied_codes": ["bad_produces"], "exec_calls": 0,
         "node_ids": {ACCOUNT}, "edge_count": 0},
    ),
    _case(
        "fin_dml_denied", "写 UPDATE ⇒ 拒绝且一次都不执行",
        [_step(sql="UPDATE fin_account SET balance = 0", params={}, produces={})],
        [],
        {"denied_codes": ["not_select"], "exec_calls": 0,
         "node_ids": {ACCOUNT}, "edge_count": 0},
    ),
    _case(
        "fin_unknown_table", "引用不存在的表 ⇒ 拒绝且不执行",
        [_step(sql="SELECT * FROM fin_no_such_table", params={}, produces={})],
        [],
        {"denied_codes": ["unknown_table"], "exec_calls": 0, "node_ids": {ACCOUNT}},
    ),
    _case(
        "fin_risk_hit", "命中风险：客户→风险事件，分数取 max",
        [_step(
            purpose="这个客户命中了哪些规则",
            sql=("SELECT rule_code AS rule, MAX(score) AS score FROM fin_risk_event "
                 "WHERE customer_id = 1 GROUP BY rule_code"),
            params={},
            produces={
                "nodes": [{"type": "risk_event", "id_col": "rule"}],
                "edges": [{"kind": "risk_hit",
                           "source": {"ref": "node", "id": CUSTOMER},
                           "target": {"type": "risk_event", "id_col": "rule"},
                           "attrs": ["score"]}],
            })],
        [_ok(["rule", "score"], [["R02 夜间高频交易", 88]])],
        {"termination": "complete",
         "node_ids": {CUSTOMER, "risk_event:R02夜间高频交易"}, "edge_count": 1,
         "denied_codes": [], "provenance_min": 100},
        seed=CUSTOMER,
    ),
]
