"""S8c 检索评估装置 —— recall@k / MRR / 缺失态 / 去重 / live 采集闸门。

这一批只钉**装置**，⛔ 证真实召回质量（real 基线待授权跑）：

1. 🔴 **缺排名 ≠ 0 分**：没跑的题不进宏平均分母，另报覆盖率；
2. 🔴 **去重后再截断**：重复 id 不能把第 k 名挤掉；
3. 🔴 **RR 只看前 K**：K 外命中 = 0，⛔ 拿全表算名次；
4. 🔴 **未标注的题拒绝加载**：没 relevant 的题⛔ 当负样本；
5. 🔴 **采集器：没查成不写排名**（⛔ `[]`），全部没查成不写基线；live 两道闸。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

from octoever.entity_graph.knowledge_eval import (
    collect_rankings,
    evaluate,
    load_questions,
    load_rankings,
    recall_at_k,
    reciprocal_rank,
    render_table,
    run_files,
)


def test_recall_边界与截断():
    relevant = ["a", "b", "c"]
    assert recall_at_k(relevant, ["x", "a", "b"], 1) == 0.0
    assert recall_at_k(relevant, ["x", "a", "b"], 3) == pytest.approx(2 / 3)
    assert recall_at_k(relevant, ["a"], 5) == pytest.approx(1 / 3), "缺的算 0，不是不评"
    assert recall_at_k([], ["a"], 5) is None, "无相关 = 未知，⛔ 0"
    assert recall_at_k(["a"], ["a"], 0) is None


def test_去重后再截断():
    # 排第一的重复两次：不先去重 ⇒ 第 2 名被挤成 a，b 掉出 K。
    assert recall_at_k(["b"], ["a", "a", "b"], 2) == 1.0
    assert reciprocal_rank(["b"], ["a", "a", "b"], 2) == 0.5


def test_RR只认前K():
    assert reciprocal_rank(["z"], ["a", "b", "z"], 2) == 0.0
    assert reciprocal_rank(["z"], ["a", "b", "z"], 3) == pytest.approx(1 / 3)
    assert reciprocal_rank(["b"], ["b"], 5) == 1.0
    assert reciprocal_rank([], ["b"], 5) is None


def test_缺排名不算0分():
    questions = load_questions([
        {"id": "q1", "query": "冒充客服", "relevant": ["e1"]},
        {"id": "q2", "query": "刷单返利", "relevant": ["e2"]},
    ])
    rankings = load_rankings({"q1": ["e1", "x"]})
    result = evaluate(questions, rankings, cutoffs=(1, 3))
    summary = result["summary"]
    assert summary["n_questions"] == 2
    assert summary["n_evaluated"] == 1
    assert summary["n_missing_rankings"] == 1
    assert summary["coverage"] == 0.5
    assert summary["recall"][1] == 1.0, "宏平均分母只算评过的题"
    assert summary["mrr"] == 1.0
    missing = result["rows"][1]
    assert missing["evaluated"] is False
    assert missing["reason"] == "missing_ranking"
    assert missing["rr"] is None and missing["recall"][1] is None
    assert "未跑" in render_table(result)


def test_题库校验():
    with pytest.raises(ValueError, match="relevant"):
        load_questions([{"id": "q1", "query": "x", "relevant": []}])
    with pytest.raises(ValueError, match="query"):
        load_questions([{"id": "q1", "relevant": ["e"]}])
    with pytest.raises(ValueError, match="重复"):
        load_questions([
            {"id": "q1", "query": "a", "relevant": ["e"]},
            {"id": "q1", "query": "b", "relevant": ["e"]},
        ])
    with pytest.raises(ValueError):
        load_rankings(["not", "a", "dict"])


def test_run_files_读两文件(tmp_path):
    q = tmp_path / "q.json"
    r = tmp_path / "r.json"
    q.write_text(json.dumps([
        {"id": "q1", "query": "冒充客服 屏幕共享", "relevant": ["e1", "e2"]},
        {"id": "q2", "query": "刷单返利", "relevant": ["e3"]},
    ], ensure_ascii=False), "utf-8")
    r.write_text(json.dumps({"q1": ["x", "e1"], "q2": ["e3"]}), "utf-8")
    result = run_files(q, r, (1, 3))
    assert result["summary"]["recall"][1] == 0.5, "q1 只中 1/2；q2 中 1/1 ⇒ 宏平均 .5"
    assert result["summary"]["recall"][3] == 0.75, "q1 中 1/2、q2 中 1/1 ⇒ 宏平均 .75"
    assert result["summary"]["n_missing_rankings"] == 0
    with pytest.raises(ValueError, match="读题库"):
        run_files(tmp_path / "nope.json", r)


def _questions_four():
    return load_questions([
        {"id": "q1", "query": "冒充客服", "relevant": ["e1"]},
        {"id": "q2", "query": "刷单返利", "relevant": ["e2"]},
        {"id": "q3", "query": "杀猪盘", "relevant": ["e3"]},
        {"id": "q4", "query": "裸聊敲诈", "relevant": ["e4"]},
    ])


def test_采集器_没查成不写排名():
    """🔴 降级/异常 ⇒ 这道题不出现（视同没跑）；合法空结果 ⇒ 写 `[]`（真 0 召回）。"""

    async def fake(*, query, top_k):
        if query == "冒充客服":
            return {"ok": True, "items": [{"entry_id": "e1"}, {"title": "无 id"}]}
        if query == "刷单返利":
            return {"ok": True, "items": []}
        if query == "杀猪盘":
            return {"ok": False, "items": [],
                    "degraded": {"reason": "kb_not_configured"}}
        raise RuntimeError("检索炸了")

    got = asyncio.run(collect_rankings(_questions_four(), fake, top_k=3))
    assert got["rankings"] == {"q1": ["e1"], "q2": []}, "降级/异常题⛔ 写 []"
    report = got["report"]
    assert (report["ok"], report["degraded"], report["error"]) == (2, 1, 1)
    assert report["reasons"] == {"kb_not_configured": 1, "exception": 1}
    assert report["coverage"] == 0.5


def _load_cli():
    path = Path(__file__).resolve().parents[1] / "scripts" / "eval_s8_knowledge.py"
    spec = importlib.util.spec_from_file_location("eval_s8_knowledge", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cli_live_两道闸():
    module = _load_cli()
    base = ["--mode", "live", "--questions", "q.json", "--rankings", "r.json"]
    assert module.main(base) == 2, "缺 tenant：scope 不能由前端/调用方决定"
    assert module.main(base + ["--tenant", "default"]) == 2, "缺费用授权 ⛔ 跑"
    assert module.main(["--mode", "live", "--questions", "q.json",
                        "--tenant", "default", "--authorized-cost"]) == 2, "缺输出路径"


def test_cli_live_采集并评估(tmp_path, monkeypatch):
    module = _load_cli()
    from octoever.entity_graph import case_knowledge

    calls = []

    async def fake_search(tenant_id, *, query="", tags=None, top_k=5, username=""):
        calls.append((tenant_id, query, top_k))
        if "客服" in query:
            return {"ok": True, "items": [{"entry_id": "e1"}, {"entry_id": "e2"}]}
        return {"ok": True, "items": [{"entry_id": "e3"}]}

    monkeypatch.setattr(case_knowledge, "search", fake_search)
    q = tmp_path / "q.json"
    r = tmp_path / "r.json"
    q.write_text(json.dumps([
        {"id": "q1", "query": "冒充客服", "relevant": ["e1"]},
        {"id": "q2", "query": "刷单返利", "relevant": ["e3"]},
    ], ensure_ascii=False), "utf-8")
    assert module.main(["--mode", "live", "--tenant", "t1", "--authorized-cost",
                        "--questions", str(q), "--rankings", str(r),
                        "--k", "1,3"]) == 0
    assert json.loads(r.read_text("utf-8")) == {"q1": ["e1", "e2"], "q2": ["e3"]}
    assert calls and all(c[0] == "t1" for c in calls)
    assert calls[0][2] == 5, "live 采集沿用 S8b 的 top_k=5 口径"


def test_cli_live_全军覆没不写基线(tmp_path, monkeypatch):
    module = _load_cli()
    from octoever.entity_graph import case_knowledge

    async def fake_search(*args, **kwargs):
        return {"ok": False, "items": [], "degraded": {"reason": "disabled"}}

    monkeypatch.setattr(case_knowledge, "search", fake_search)
    q = tmp_path / "q.json"
    r = tmp_path / "r.json"
    q.write_text(json.dumps([
        {"id": "q1", "query": "冒充客服", "relevant": ["e1"]},
    ], ensure_ascii=False), "utf-8")
    assert module.main(["--mode", "live", "--tenant", "t1", "--authorized-cost",
                        "--questions", str(q), "--rankings", str(r)]) == 2
    assert not r.exists(), "🔴 一题都没查成 ⇒ ⛔ 落一份空基线"


MUTATIONS = [
    # recall 分母用「召回条数」⇒ 召回越多分越高（完全反了）。
    ("S8c-1 recall分母用召回数", "src/octoever/entity_graph/knowledge_eval.py",
     "    return len(hits) / len(rel)",
     "    return len(hits) / max(1, len(_unique(retrieved)[:int(k)]))",
     "tests/test_entity_graph_knowledge_eval.py::test_recall_边界与截断"),
    # 缺排名当评过且 0 分 ⇒ 覆盖率虚高、基线被没跑的题拉低。
    ("S8c-2 缺排名算0分", "src/octoever/entity_graph/knowledge_eval.py",
     ('            rows.append({**base, "evaluated": False, "reason": "missing_ranking",\n'
      '                         "recall": {k: None for k in ks}, "rr": None})'),
     ('            rows.append({**base, "evaluated": True, "reason": "missing_ranking",\n'
      '                         "recall": {k: 0.0 for k in ks}, "rr": 0.0})'),
     "tests/test_entity_graph_knowledge_eval.py::test_缺排名不算0分"),
    # recall 不去重 ⇒ 重复 id 把后面的相关条目挤出前 K。
    ("S8c-3 recall不去重", "src/octoever/entity_graph/knowledge_eval.py",
     "    hits = set(_unique(retrieved)[:int(k)]) & rel",
     "    hits = set(retrieved[:int(k)]) & rel",
     "tests/test_entity_graph_knowledge_eval.py::test_去重后再截断"),
    # RR 忽略 K ⇒ K 外的命中也被算成名次（虚高 MRR）。
    ("S8c-4 RR忽略K", "src/octoever/entity_graph/knowledge_eval.py",
     "    for rank, doc_id in enumerate(_unique(retrieved)[:int(k)], 1):",
     "    for rank, doc_id in enumerate(_unique(retrieved), 1):",
     "tests/test_entity_graph_knowledge_eval.py::test_RR只认前K"),
    # 降级结果也写空排名 ⇒ 「没查成」被记成「查了、0 召回」，污染基线。
    ("S8c-5 降级写成0召回", "src/octoever/entity_graph/knowledge_eval.py",
     '        if not isinstance(result, dict) or result.get("ok") is not True:',
     "        if not isinstance(result, dict):",
     "tests/test_entity_graph_knowledge_eval.py::test_采集器_没查成不写排名"),
    # 排名用标题（或任何非 entry_id）⇒ 与题库的条目 id 对不上，recall 恒 0。
    ("S8c-6 排名不用entry_id", "src/octoever/entity_graph/knowledge_eval.py",
     '        ids = [str(it.get("entry_id") or "") for it in (items or [])',
     '        ids = [str(it.get("title") or "") for it in (items or [])',
     "tests/test_entity_graph_knowledge_eval.py::test_采集器_没查成不写排名"),
    # 零覆盖也落基线（空 JSON）⇒ 后人跑 replay 拿到一份全「未跑」的文件当基线。
    ("S8c-7 零覆盖落空基线", "scripts/eval_s8_knowledge.py",
     '    if report["coverage"] == 0:',
     "    if False:",
     "tests/test_entity_graph_knowledge_eval.py::test_cli_live_全军覆没不写基线"),
]
