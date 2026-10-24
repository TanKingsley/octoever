#!/usr/bin/env python
"""前缀缓存探针 —— 只读，不发产品代码路径，**不改任何东西**。

来源：`docs/archive/agent-tool-pruning-design.md` §0 / §7。写它是因为那两个实验当时跑在
`/tmp` 里、没入库 ⇒ 稿子里的「实测」谁都复现不了（本仓第 31 条假绿陷阱）。

## 五档

`--synthetic`（缓存顺序）· `--real`（跨问实损）· `--recall`（形态 B 的收益面代理）
· `--fixed`（形态 A 覆盖率，**零 API**）· `--toolblock`（**工具块占 prompt 多少**）。

### `--synthetic`（默认）：§0 那个证伪实验

拿 4 个合成工具，测**同一前缀**四种改法的缓存命中。结论见稿子 §0：
缓存是**从头匹配**的 ⇒ 改动越靠后越便宜 ⇒ 判据按「第一次分歧出现在第几个字节」。

### `--real`：跨问缓存**实损**（§1.3 那张表 / §7 第 3 条）

用**真实的**工具集（`build_tools`）+ **真实的**连续追问（`agent_turns`），
在同一批问句上跑四组对照，量每问的 `prompt_cache_hit_tokens`：

| 标签 | 形态 | 数组长什么样 |
|---|---|---|
| `今天` | 基线 | 空间级固定序、19 个、逐问**完全相同** |
| `B{k}` | 形态 B（**本稿选的**） | 核置顶 + 其余按相似度降序取前 k ⇒ 逐问**排列不同** |
| `A{k}` | 形态 A（回退档） | 全局固定序切前 k ⇒ 各问数组**互为前缀** |
| `C{k}` | 形态 B′ | 选择同 B，但按全局序输出（**实测比 B 差**，见下） |

⚠️ 请求形状是 `system(真实前缀) + 单条问句`，**不带历史** —— 要隔离的正是
「工具块随问变化」这一个变量。带上历史的话，历史本身也在变，量不出来。

🔴🔴 **因此这一档打印的「总 prompt」是 N 问求和，⛔ 不是单次请求。** 拿它做减法推
「每个工具多少 token」会**少除一次问数**（我据此报过「1936/工具、占 prompt 94.5%」，
真值 **242/工具/问**、整块只占输入上限的 10%）。要量工具块 **用 `--toolblock`**。

### `--toolblock`：工具块的真实占比（干净基线）

同 system、同问题、**零历史**，只改绑定的工具数 ⇒ 相邻两档之差**只能是工具块**。
5 个请求、几秒钟。结论：19 个工具 = 4510 token = `agent_context_input_max` 的 **10.1%**；
工具块由**少数巨型 schema** 决定，不由数量决定。

## 判据字段

`response_metadata.token_usage.prompt_cache_hit_tokens`（DeepSeek 的**扁平键**；
另两种形状见 `cost/store.py:1125` 附近）。

## 🔴🔴 复现时两条纪律（踩过了，别再踩）

1. **必须换 `--offset`。** 远端缓存是**服务端持久**的，同一批问句跑第二遍时那些
   排列已被上一遍暖过（实测：同一个排列第一次发命中 `1152`、第二次发 `4608`）
   ⇒ 绝对值虚高、k 之间的差被抹平 ⇒ **恰好抹成"裁剪不划算"，方向性地骗人**。
2. **基线必须是「空间级固定序」。** ⛔ 别拿"按相似度排完的全 19 个"当基线 ——
   那是逐问一个不同排列，比今天差得多，比出来的收益是假的。

## 用法

    .venv/bin/python scripts/probe-prompt-cache.py --synthetic
    .venv/bin/python scripts/probe-prompt-cache.py --real --k 5,10,19 --limit 8 --offset 12
    .venv/bin/python scripts/probe-prompt-cache.py --recall --k 5,10,14 --tenant tenant_demo
    .venv/bin/python scripts/probe-prompt-cache.py --fixed  --k 5,10,14 --tenant tenant_demo
    .venv/bin/python scripts/probe-prompt-cache.py --toolblock --tenant tenant_demo

⚠️ `--recall` / `--fixed` / `--toolblock` 要用**真实租户名**（`default` 是空的）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

#: 核：**永远保留**，且**永远排在最前**（顺序恒定 ⇒ 跨问的前缀最长）。
#: - 前三个被 `_AGENT_SYS` 硬编码（`loop.py:905`）⇒ 裁了 system 当场说假话；
#: - `describe_capabilities` 是**发现型**工具，裁掉它等于堵死模型的自救路径。
from octoever.agent.loop import (  # noqa: E402
    _ROUND_NARRATION,
    _SYS_HARDCODED_BUILTINS,
    _agent_sys_prompt,
    _tool_catalog,
)
from octoever.agent.tools import ToolCtx, build_tools  # noqa: E402
from octoever.config import settings  # noqa: E402
from octoever.llm.langchain_agent import _build_llm  # noqa: E402

CORE = sorted(_SYS_HARDCODED_BUILTINS) + ["describe_capabilities"]


def _llm():
    return _build_llm(provider=settings.llm_provider,
                      model=settings.agent_effective_model,
                      temperature=0.0, stream_usage=False)


def _tok(resp) -> tuple[int, int]:
    tu = (getattr(resp, "response_metadata", None) or {}).get("token_usage") or {}
    return tu.get("prompt_tokens") or 0, tu.get("prompt_cache_hit_tokens") or 0


# ── 合成实验 ──────────────────────────────────────────────────

_DESC = ("查询业务数据库并返回结果。适用场景：用户提出任何需要读取结构化数据的统计、"
         "汇总、筛选、排名、对比类问题。入参 question 必须是自然语言问句，不要写 SQL。")


def _synth_tool(name: str, desc: str = _DESC * 4) -> dict:
    return {"type": "function",
            "function": {"name": name, "description": desc,
                         "parameters": {"type": "object",
                                        "properties": {"question": {"type": "string"}},
                                        "required": ["question"]}}}


def run_synthetic() -> None:
    from langchain_core.messages import HumanMessage, SystemMessage

    four = [_synth_tool(n) for n in ("sql_query", "kb_search", "crawl_run", "metrics_lookup")]
    sys_txt = "你是企业数据助手。" + "遇到不确定的口径先反问，不要臆造字段名。" * 20
    llm = _llm()

    def probe(tag: str, tools: list[dict], system: str = sys_txt) -> None:
        r = llm.invoke([SystemMessage(content=system),
                        HumanMessage(content="先不要调用任何工具，只回复一个字：好")], tools=tools)
        tot, hit = _tok(r)
        print(f"  {tag:<30} prompt={tot:>6}  cached={hit:>6}  ({hit / tot:5.1%})")

    print("── 合成实验：同一前缀的四种改法 ──")
    probe("基准 · 冷", four)
    probe("基准 · 暖（4 工具）", four)
    probe("删最后一个工具（尾巴）", four[:3])
    probe("删第一个工具（头部）", four[1:])
    probe("首尾互换（同 4 个）", [four[3], *four[1:3], four[0]])
    probe("只改 system", four, sys_txt + "（v2）")
    print("  ⇒ 删尾巴只赔删掉的那一段；动头部/换序整块全赔（见稿子 §0）")


# ── 真实数据 ──────────────────────────────────────────────────

def load_real_questions(limit: int, tenant: str, offset: int = 0) -> list[str]:
    """从 `agent_turns` 捞**同一个会话里连续的**真实追问（连续才有"跨问"可言）。

    🔴 **`offset` 不是可有可无的**：缓存是服务端持久的，**同一批问句跑第二遍时，
    那些「排列」已经被上一遍暖过了**（实测：同一个排列第一次发命中 1152，
    第二次发命中 4608）⇒ 绝对值虚高、k 之间的差被抹平。要干净的数就换 offset。
    """
    from sqlalchemy import create_engine, text

    eng = create_engine(settings.meta_database_url)
    with eng.connect() as c:
        conv = c.execute(text(
            "select conversation_id, count(*) n from agent_turns "
            "where tenant_id=:t group by conversation_id order by n desc limit 1"),
            {"t": tenant}).fetchone()
        if not conv:
            return []
        rows = c.execute(text(
            "select question from agent_turns where tenant_id=:t and conversation_id=:c "
            "order by seq limit :n offset :o"),
            {"t": tenant, "c": conv[0], "n": limit, "o": offset}).fetchall()
    print(f"  取自会话 {conv[0][:10]}（该会话共 {conv[1]} 轮）· offset={offset}")
    return [r[0] for r in rows if r[0]]


async def _rank_by_similarity(specs, questions: list[str]):
    """形态 B：核排在前（顺序恒定），其余按与问句的余弦相似度降序。"""
    from octoever.embedding import create_embedding_provider

    prov = create_embedding_provider()
    tool_txt = [f"{s.name}。{s.description}" for s in specs]
    tv = await prov.embed(tool_txt)
    qv = await prov.embed(questions)

    def cos(a, b):
        dot = sum(x * y for x, y in zip(a, b))
        na = sum(x * x for x in a) ** 0.5
        nb = sum(y * y for y in b) ** 0.5
        return dot / (na * nb) if na and nb else 0.0

    core = [s for n in CORE for s in specs if s.name == n]
    rest = [s for s in specs if s.name not in CORE]
    idx = {s.name: i for i, s in enumerate(specs)}
    out = []
    for q in qv:
        ranked = sorted(rest, key=lambda s: cos(q, tv[idx[s.name]]), reverse=True)
        out.append(core + ranked)
    return out


def _select_then_global(ordered: list[list], specs, k: int) -> list[list]:
    """形态 B′：**选出哪些**按相似度定，**怎么排**按全局固定序输出。

    这样两个问题的数组都是全局序的**子序列** ⇒ 首个不同的**选择**之前全是公共前缀；
    而形态 B 一旦第 5 个位置选得不同就整块赔（见稿子 §0 的定律）。

    🔴🔴 **必须先选后排，⛔ 不能先排后切**：`o` 含**全部 19 个**，先按全局序排完再切
    前 k，取到的就是全局序的前 k 个 —— 那**正好退化成形态 A**（实测：两栏逐行
    prompt 完全相同 ⇒ 它们压根是同一个请求）。这个坑不报错，只是把对照组悄悄
    换成同一个东西，于是"B′ 没变好"这条结论看起来有了证据。
    """
    idx = {s.name: i for i, s in enumerate(specs)}
    return [sorted(o[:k], key=lambda s: idx[s.name]) for o in ordered]


def run_real(k_values: list[int], limit: int, tenant: str, offset: int = 0) -> None:
    from langchain_core.messages import HumanMessage, SystemMessage

    specs = build_tools(tenant, ToolCtx(tenant_id=tenant))
    if not specs:
        print("该租户装配出来是空集 —— 换一个租户再试")
        return
    est = sum(len(json.dumps(s.to_llm_tool(), ensure_ascii=False)) for s in specs)
    print(f"── 真实工具集：{len(specs)} 个 · schema 约 {est} 字符 ──")
    print(f"   核（{len(CORE)} 个）：{'、'.join(CORE)}")

    questions = load_real_questions(limit, tenant, offset)
    if not questions:
        print("没捞到真实问句")
        return
    ordered = asyncio.run(_rank_by_similarity(specs, questions))

    sys_txt = (_agent_sys_prompt(tenant) + _tool_catalog(specs) + _ROUND_NARRATION)
    llm = _llm()

    print(f"\n{'k':>5} | {'问句':<26} | {'prompt':>7} | {'cached':>7} | 命中率")
    print("-" * 68)
    # 🔴 **基线必须用「空间级固定序」** —— 那才是今天的行为（`bind_tools` 只装配一次，
    # 顺序 = `build_tools` 的返回序）。⛔ 别拿"按相似度排序的全 19 个"当基线：
    # 顺序每问都变，它比今天差得多，比出来的收益是假的。
    cases: list[tuple[str, list[list]]] = [
        ("今天", [specs] * len(questions)),          # ← 固定序，逐问相同
        # 形态 B：核置顶，其余按相似度降序取前 k ⇒ 逐问**排列不同**，互不为前缀
        *[(f"B{k}", [o[:k] for o in ordered]) for k in k_values],
        # 形态 A：全局固定序，只切尾巴 ⇒ 各问数组**互为前缀**（缓存友好，但只能裁尾）
        *[(f"A{k}", [specs[:k]] * len(questions)) for k in k_values],
        # 形态 B′：选择同 B，但按全局序输出 ⇒ 各问数组互为「子序列」，
        # 首个**选择**不同之前是公共前缀 ⇒ 应好于 B（待实测）
        *[(f"C{k}", _select_then_global(ordered, specs, k)) for k in k_values],
    ]
    for label, bounds in cases:
        tot_hit = tot_all = 0
        for q, bound in zip(questions, bounds):
            r = llm.invoke([SystemMessage(content=sys_txt), HumanMessage(content=q)],
                           tools=[s.to_llm_tool() for s in bound])
            tot, hit = _tok(r)
            tot_hit += hit
            tot_all += tot
            q_show = (q[:24] + "…") if len(q) > 25 else q
            print(f"{label:>5} | {q_show:<26} | {tot:>7} | {hit:>7} | {hit / tot:5.1%}")
        # 💰 等效成本：按常见的「缓存命中 ≈ 未命中价 1/10」折算，**只是相对量纲**
        eff = (tot_hit / 10 + (tot_all - tot_hit)) / 1000
        print(f"{'':>5} | {'── 合计':<26} | {tot_all:>7} | {tot_hit:>7} | "
              f"{tot_hit / tot_all:5.1%}   ← 未命中 {tot_all - tot_hit} · 等效成本 {eff:.2f}k")
        print()


# ── recall@k：不用标注集的收益面代理 ────────────────────────────

def space_tool_names(tenant: str) -> list[str]:
    """本空间**应有的**工具集（内置序 + 外部序）—— 🔴 从**配置**推，不从 `build_tools()` 现取。

    ## 为什么不能拿 `build_tools()` 的结果当分母（2026-10-06 踩过）

    外部工具的装配闸门是 `mcp_ext/loader.py::_entries()` —— **进程内的发现缓存**。
    新进程冷启动时它必然是空的 ⇒ `entry is None ⇒ continue` ⇒ `external_specs`
    返回 `[]`，**不抛异常也不打日志**。于是 `build_tools()` 在新进程里**永远只回
    19 个内置**，而真实空间是 19 内置 + 6 外部 = **25**。

    ⇒ 症状：`load_labelled_turns` 里那句 `used &= names` 把日志中 6 个 `mcp__*` 名字
    **整批静默滤掉** —— 与 `json.loads` 那个坑同族（都**看着像"没有数据"**），
    但它更隐蔽：外部工具的调用记录**明明在库里**，只是被一个错的分母否认了。

    ⚠️ 跑本脚本必须用 **`.venv/bin/python`**。裸 `python3` 里没有 `httpx2`
    （`requirements.txt:44`，与 `httpx` 是**两个独立发行包**）⇒ `mcp_ext` 整包 import
    失败 ⇒ 同样是"静默只剩 19 个"，且那行 warning 会被 `tail` 截掉。

    ⛔ 这里**只取"配置里启用"**（`server.enabled` ∧ `skill.enabled`），不复刻熔断 /
    配额 / 空间停用表那几道运行期闸门 —— 量收益面要的是**这个空间打算有哪些工具**
    这个分母，不是某一轮恰好挂上了什么。
    """
    names = [s.name for s in build_tools(tenant, ToolCtx(tenant_id=tenant))]
    try:
        from octoever.mcp_ext import config_store

        cfg = config_store.load_config()
        for s in cfg.get("servers", []):
            if not s.get("enabled"):
                continue
            for sk in s.get("skills", []):
                if sk.get("enabled"):
                    names.append(f"mcp__{s['id']}__{sk['id']}")
    except Exception as e:  # noqa: BLE001 —— 只读探针，也别让它抛
        print(f"⚠️ 读外部工具配置失败（本次分母只含内置）: {e}")
    return names


def load_labelled_turns(tenant: str) -> list[tuple[str, set[str]]]:
    """真实日志当**天然的**标注集：`trace` 里记的是模型在 19 个全绑时**真调过**的工具。

    ⇒ 「按相似度取前 k，**真用过的那个工具还在不在里面**」就是裁剪的真实风险
    （裁错的形态是静默丢能力，不是报错）。⛔ 无需人工标注。

    ⚠️ 这不是金标准（它是模型当时的选择、不是"正确答案"）⇒ **只当前 k 的召回代理**，
    不能反过来当"模型选错了"的证据。
    """
    from sqlalchemy import create_engine, text

    eng = create_engine(settings.meta_database_url)
    with eng.connect() as c:
        rows = c.execute(text(
            "select question, trace from agent_turns "
            "where tenant_id=:t and trace is not null "
            "order by conversation_id, seq"), {"t": tenant}).fetchall()
    names = set(space_tool_names(tenant))
    out = []
    for q, tr in rows:
        # ⚠️ 原生 `text()` 查 JSON 列拿到的是**字符串**（不是 list）—— 不转就会
        # 被下一行的类型判断**整批静默跳过**，表现为"没有带 trace 的轮次"。
        if isinstance(tr, (str, bytes)):
            try:
                tr = json.loads(tr)
            except (ValueError, TypeError):
                continue
        if not q or not isinstance(tr, list):
            continue
        used = {d.get("tool") for d in tr if isinstance(d, dict) and d.get("tool")}
        used &= names                      # 排除外部工具名等不在本空间工具集里的
        if used:
            out.append((q, used))
    return out


async def _recall_curves(specs, samples):
    """返回 (每问的有序名单, 每问真用过的集合)。"""
    ordered = await _rank_by_similarity(specs, [q for q, _ in samples])
    return ordered


def run_recall(k_values: list[int], tenant: str) -> None:
    import random

    # 🔴 这里**只能排内置**：外部工具的 `description` 来自**远端发现**，而发现结果存在
    # `mcp_ext/loader.py::_entries()` —— 那是**进程内缓存**，冷进程必然为空 ⇒ 探针手里
    # 没有它们的文本，排不进去。⚠️ 而空间真实工具集 = `space_tool_names()` 那么多
    # （本仓 10-06 实测 **24 = 19 内置 + 5 外部**）⇒ **本表的 k 分母是 19，不是 24**，
    # ⛔ 别拿它跟 `--fixed` 的表逐 k 对齐。
    specs = build_tools(tenant, ToolCtx(tenant_id=tenant))
    spec_names = {s.name for s in specs}
    all_samples = load_labelled_turns(tenant)
    if not all_samples:
        print("没有带 trace 的轮次 ⇒ 量不了")
        return
    # 🔴 用过外部工具的轮次**只能撇掉**（没有文本 ⇒ 判不了），但必须**报出来** ——
    # 让它们进 `rank.index(target)` 是当场 `ValueError`（10-06 踩过）。
    # ⚠️ 撇掉它们会把样本偏向"只用内置"的轮次，读数因此偏乐观。
    samples = [t for t in all_samples if t[1] <= spec_names]
    dropped = len(all_samples) - len(samples)
    if not samples:
        print("所有轮次都用了外部工具 ⇒ 本档量不了")
        return
    core_names = [s.name for s in specs if s.name in CORE]
    rest_names = [s.name for s in specs if s.name not in CORE]
    only_core = sum(1 for _, u in samples if u <= set(core_names))

    print(f"── recall@k：真实日志当标注（{len(samples)} 轮，**可排名**工具 {len(specs)} 个）──")
    print(f"   🔴 本表分母 = 内置 {len(specs)} 个，**不含外部工具**（描述需远端发现，冷进程没有）")
    print(f"   ⚠️ 因此撇掉了 {dropped} 轮「用过外部工具」的 ⇒ 读数偏乐观")
    print(f"   只用到核那 {len(core_names)} 个的轮次：{only_core} 轮"
          f"（{only_core / len(samples):.1%} —— 这些轮**裁不裁都一样**，恒定满分）")
    print(f"   ⇒ 真正会受影响的：{len(samples) - only_core} 轮")

    ordered = asyncio.run(_recall_curves(specs, samples))
    rng = random.Random(20261006)

    print(f"\n{'k':>3} | {'相似度 recall':>13} | {'随机基线':>9} | {'整轮丢过工具的':>15}")
    print("-" * 56)
    for k in k_values:
        hit = miss_turns = 0
        rand_hit = 0.0
        for (q, used), order in zip(samples, ordered):
            kept = {s.name for s in order[:k]}
            # 相似度实际召回（按"真用过的非核工具里回收了几个"算）
            need = used - set(core_names)
            if need:
                hit += len(need & kept) / len(need)
                if not need <= kept:
                    miss_turns += 1
                # 随机基线：核恒在，其余 15 个里随机够到需要的那几个的期望比例
                slots = max(0, k - len(core_names))
                rand_hit += min(1.0, slots / len(rest_names)) if rest_names else 1.0
            else:
                hit += 1.0
                rand_hit += 1.0
        n = len(samples)
        print(f"{k:>3} | {hit / n:>13.1%} | {rand_hit / n:>9.1%} | {miss_turns:>15}"
              f"  （{miss_turns / n:.1%}）")
    print("\n   ⚠️ 「整轮丢过工具的」= 这一轮**至少有一个真用过的非核工具**落在前 k 之外。")
    print("   ⛔ 它 ≠ 任务会失败（模型可能换个工具做成）⇒ 只读成**风险上界**。")

    # ── 把「排序不准」与「位子太少」拆开 ──────────────────────
    # k=5 时核占掉 4 位 ⇒ 非核只剩 1 位。若一轮真用了 3 个非核工具，召回**上限**就是
    # 1/3 ⇒ 上表那个 38.6% 有多大成分是"位子不够"而非"排序不准"，必须单独量。
    # 判据：只取「非核恰好用了 1 个」的轮次 —— 那时召回 0/1 完全由**排序名次**决定。
    idx = {s.name: i for i, s in enumerate(specs)}
    pos = []                      # 那个必需工具在非核里的名次（0 基）
    for (q, used), order in zip(samples, ordered):
        need = used - set(core_names)
        if len(need) != 1:
            continue
        target = next(iter(need))
        rank = [s.name for s in order if s.name not in core_names]
        pos.append(rank.index(target))
    n1 = len(pos)
    if n1:
        print(f"\n── 非核恰好用 1 个的轮次（n={n1}）：排序名次分布 ──")
        print(f"   排第 1 位（裁到 5 刚好够）：{sum(1 for p in pos if p == 0) / n1:.1%}"
              f"   （随机 = {1 / len(rest_names):.1%}）")
        print(f"   排前 3 位（裁到 7 才够）  ：{sum(1 for p in pos if p < 3) / n1:.1%}"
              f"   （随机 = {3 / len(rest_names):.1%}）")
        print(f"   排前 6 位（裁到 10 才够） ：{sum(1 for p in pos if p < 6) / n1:.1%}"
              f"   （随机 = {6 / len(rest_names):.1%}）")
        print(f"   排后半（≥8）             ：{sum(1 for p in pos if p >= 8) / n1:.1%}")
    needs = [len(u - set(core_names)) for _, u in samples]
    from collections import Counter
    print(f"\n── 每轮真用到的非核工具**个数**分布：{dict(sorted(Counter(needs).items()))} ──")
    print(f"   ⇒ 若多数轮次需要 ≥2 个非核工具，那 **k=5 结构上就装不下**"
          f"（核已占 4 位），与排序准不准无关。")


def run_fixed(k_values: list[int], tenant: str) -> None:
    """形态 A（**现有固定序**取前 k）的覆盖率 —— 🔴 **零 API 调用、零 embedding**。

    ## 这是那份设计稿漏掉的那把刀（2026-10-06 补）

    `--recall` 量的自始至终是**形态 B**（按相似度选）。形态 A 的成本面量过
    （k=5 −54% / k=10 −39%，见 `--real`），但**收益面从来没量过** ⇒ 稿子写
    「形态 A 是回退档」时，手里其实只有成本那一半。

    ## 🔴 为什么它是最该**先**跑的那把（20+ 触发条件就用它）

    **形态 A 根本不是设计 —— 它就是既有的空间停用表。** `build_tools()` 末尾那句
    `if ... and s.name not in _tools_off(tenant_id)` 就是它：19 个内置工具**今天就能
    逐个关**（`space_toggleable()` 对只读的一律 True）⇒「固定序取前 k」＝
    空间配置里关掉尾部工具，**零代码**。所以一旦真有空间挂到 20+（内置+外部），
    **先跑这个**：不需要模型调用、不需要 embedding 服务，只有一条 SQL + 一次集合运算。
    判据 = 「在成本开始划算的那个 k 上，有多少轮会丢掉真用过的工具」——
    **必须与 `--real` 的成本表交叉看**，单看任何一半都会得出相反的建议。

    ⚠️ 前 3 位（`sql_query`/`kb_search`/`kb_list`）**硬编码在 `_AGENT_SYS` 里**
    ⇒ 关掉它们等于让种子提示词**说假话**（那段文本是客户资产、永不改动）。
    好在它们排在最前，取前 k 的截断**永远切不到**。
    """
    order = space_tool_names(tenant)
    samples = load_labelled_turns(tenant)
    if not samples:
        print("没有带 trace 的轮次 ⇒ 量不了")
        return
    print(f"── 形态 A（现有固定序取前 k）：{len(samples)} 轮，工具集 {len(order)} 个 ──")
    print(f"   顺序 = 第 1 位 {order[0]} … 第 {len(order)} 位 {order[-1]}")
    print(f"\n{'k':>3}  {'砍掉':<44} {'丢工具的轮次':>12}")
    for k in k_values:
        if k >= len(order):
            kept, cut, bad = set(order), "—", 0
        else:
            kept, cut = set(order[:k]), ",".join(order[k:])
            bad = sum(1 for _, u in samples if not u <= kept)
        print(f"{k:>3}  {cut[:44]:<44} {bad / len(samples):>11.1%}")
    # ── 对照：按**用量**排序（＝"空间级策展"想做的那个排序）──────────────
    # 🔴 **必须样本外**：用**前一半**轮次算用量、在**后一半**上评。
    # 在同一批上算排序又评同一批 = 把答案抄进卷子，数字会明显好看，而**部署时不会发生**
    # 那件事（部署时排序来自**过去**、评估发生在**未来**）。
    from collections import Counter

    half = len(samples) // 2
    train, test = samples[:half], samples[half:]
    freq: Counter = Counter()
    for _, u in train:
        freq.update(u)
    # 用过的按次数降序，**没用过的接在后面**（保持原序）—— 见下面那条"新工具观察期"。
    usage_order = [n for n, _ in freq.most_common()] + [n for n in order if n not in freq]
    print(f"\n── 对照：按**用量**排（前 {half} 轮算排序，后 {len(test)} 轮评）──")
    print(f"   用量序前 8：{', '.join(usage_order[:8])}")
    print(f"\n{'k':>3}  {'固定序':>8}  {'用量序':>8}   (只在后 {len(test)} 轮上比)")
    for k in k_values:
        if k >= len(order):
            kf = ku = 0.0
        else:
            kf = sum(1 for _, u in test if not u <= set(order[:k])) / len(test)
            ku = sum(1 for _, u in test if not u <= set(usage_order[:k])) / len(test)
        flag = "  ← 用量序更好" if ku < kf else ("  ← 固定序更好" if kf < ku else "")
        print(f"{k:>3}  {kf:>8.1%}  {ku:>8.1%}{flag}")
    print("   ⚠️ 样本只有 %d 轮 ⇒ 用量序的排序本身噪声很大，别当精确值读。" % len(train))

    print("\n   ⚠️ 「丢工具的轮次」= 这一轮至少有一个真用过的工具被关在门外。")
    print("   ⛔ 它 ≠ 任务会失败（模型可能换个工具做成）⇒ 只读成**风险上界**。")
    print("   🔴 与 `--real` 的成本表交叉看：省钱的 k 上丢多少，才是这个取舍的真身。")


# ── 工具块到底占多少：干净基线 ──────────────────────────────────

def run_toolblock(tenant: str) -> None:
    """工具块在 prompt 里的**真实占比** —— 同 system、同问题、**零历史**，只改工具数。

    ## 为什么需要这一档（10-06 补）

    §7 那张成本表的「总 prompt」列是**8 问求和**（`run_real` 逐问独立 invoke，
    不带历史）。⛔ 拿它做减法推「每个工具多少 token」会**少除一次问数** ——
    我据此报过「1936 token/工具、19 个工具占 prompt 94.5%」，真值 **242/工具/问**，
    整块只占输入上限的 **10%**。⇒ 想量工具块，就用这一档：**零污染的差值**。

    ⚠️ 必须 `.venv/bin/python`（裸 `python3` 无 `httpx2` ⇒ 外部工具静默消失）。

    一次跑 5 个请求（都要求模型别调工具、只回一个字），几秒钟，成本可忽略。
    差值口径：**同一 system / 同一问题 / 零历史** ⇒ 相邻两档之差只能是工具块。
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    order = build_tools(tenant, ToolCtx(tenant_id=tenant))
    if not order:
        print("该租户装配出来是空集 —— 换一个租户再试")
        return
    sys_txt = _agent_sys_prompt(tenant)
    q = "先不要调用任何工具，只回复一个字：好"
    llm = _llm()
    print(f"租户 {tenant} · 工具 {len(order)} 个 · "
          f"catalog_brief={settings.agent_catalog_brief} · 问题「{q}」（零历史）\n")

    def probe(tag: str, tools: list) -> int:
        catalog = _tool_catalog(tools)
        r = llm.invoke([SystemMessage(content=sys_txt + catalog), HumanMessage(content=q)],
                       tools=[s.to_llm_tool() for s in tools])
        tot, hit = _tok(r)
        print(f"  {tag:<20} 工具={len(tools):>2}  prompt={tot:>6}  cached={hit:>6}  "
              f"目录={len(catalog):>4}字")
        return tot

    n = len(order)
    cuts = sorted({n, max(1, n - 3), max(1, n - 7), min(5, n), 0}, reverse=True)
    seen: dict[int, int] = {}
    print("── 干净基线：只改绑定数 ──")
    for k in cuts:
        seen[k] = probe(f"{'全部' if k == n else '去尾' + str(n - k)}（{k}）", order[:k])

    lo, hi = 0, n
    print(f"\n🔴 工具块 = {seen[n] - seen[0]} token（{n} 个）"
          f" ⇒ 平均 {(seen[n] - seen[0]) / n:.1f} token/工具")
    print(f"   system + 目录 + 问题 = {seen[0]} token")
    for a, b in [(n, max(1, n - 3)), (max(1, n - 3), max(1, n - 7)),
                 (max(1, n - 7), min(5, n)), (min(5, n), 0)]:
        if a != b and a in seen and b in seen:
            print(f"   ({a}→{b}) {(seen[a] - seen[b]) / (a - b):>8.1f} token/工具")

    lim = settings.agent_context_input_max
    print(f"\n以 agent_context_input_max={lim} 计（⚠️ 本仓**有意不引入「窗口」概念**，"
          f"它由 64k 窗口 − 1.5×llm_max_tokens 推出，见 config.py 那段 docstring）：")
    print(f"  今天实打实发出 = {seen[n]} ⇒ 占上限 {seen[n] / lim:.1%}")
    for t in (30, 50, 100):
        est = seen[0] + (seen[n] - seen[0]) / n * t
        print(f"  {t:>3} 个工具 ⇒ 约 {est:>6.0f} ⇒ 占上限 {est / lim:.1%}")
    print("\n  ⚠️ 工具块由**少数巨型 schema** 决定，不由数量决定 —— 要瘦身看那几个，"
          "⛔ 不是少绑几个。")


# ── catalog_brief 的**模型行为**实测（10-06 翻档那天的未验项）──────

def run_catalog(tenant: str, limit: int) -> None:
    """`agent_catalog_brief` 翻档的模型行为实测 —— 同问句 / 同工具 / **零历史**，
    只改目录块：`brief=True` 只列名字，`brief=False` 逐字抄描述。

    ## 为什么这条要单独量（它和成本面是两件事）

    翻档省 3305 token/请求是**已经量过**的；**没量过**的是它有没有**副作用** ——
    目录从"说明书"退化成"花名册"之后，模型会不会就不调工具了（或选错工具）。
    🔴 两条判据都拧在「**测出来会让我停**」上（否则就是仪式）：
      ① **工具调用率** —— 掉得多 ⇒ `brief=True` 得回退；
      ② **选型是否漂移** —— 名单相同、描述没了，调的还是当初那个吗。

    ## 样本与两条如实说明

    样本 = `agent_turns` 里**真调过工具**的轮次（天然标注，同 `--recall`），
    ⛔ 不需要人工标注集。⚠️ 两点：
      - 冷进程只拿得到内置工具（外部工具**静默消失**，见 `space_tool_names`）
        ⇒ 两臂**同缺**，不影响 A/B 对比；但真实系统里外部描述也各被抄了一遍
        ⇒ 本处量到的效应是**下界**。
      - 问句**不带历史**（刻意只留"目录块"这一个变量）。
    """
    from langchain_core.messages import HumanMessage, SystemMessage

    specs = build_tools(tenant, ToolCtx(tenant_id=tenant))
    if not specs:
        print("该租户装配出来是空集 —— 换一个租户再试")
        return
    bound = {s.name for s in specs}

    samples = [(q, used & bound) for q, used in load_labelled_turns(tenant)]
    samples = [(q, t) for q, t in samples if t][:limit]
    if not samples:
        print("没捞到「真调过工具」的轮次（或它们调的全是外部工具）")
        return

    sys0 = _agent_sys_prompt(tenant) + _ROUND_NARRATION
    llm = _llm()
    arms = (True, False)
    siz = {b: len(_tool_catalog(specs, b)) for b in arms}
    tools_arg = [s.to_llm_tool() for s in specs]

    print(f"租户 {tenant} · 绑定 {len(specs)} 个工具（⚠️ 冷进程只含内置）· "
          f"样本 {len(samples)} 条真调过工具的轮次\n")
    print(f"── 两臂的目录块：brief=True {siz[True]} 字符 / brief=False {siz[False]} 字符"
          f"（差 {siz[False] - siz[True]}，即被省掉的那份逐字重抄）──\n")
    print(f"{'#':>3} | {'问句':<22} | {'记录的':<26} | {'brief=True 调了':<26} | "
          f"{'brief=False 调了':<26} | tok")
    print("-" * 130)

    stat: dict[bool, dict] = {b: {"called": 0, "hit": 0, "tok": 0} for b in arms}
    per_q: dict[bool, list[set]] = {b: [] for b in arms}
    for i, (q, target) in enumerate(samples, 1):
        row, toks = {}, {}
        for b in arms:
            r = llm.invoke([SystemMessage(content=sys0 + _tool_catalog(specs, b)),
                            HumanMessage(content=q)], tools=tools_arg)
            calls = {c.get("name") for c in (getattr(r, "tool_calls", None) or [])}
            if not calls:  # 兜底：少数网关把 tool_calls 塞进 additional_kwargs
                calls = {c.get("function", {}).get("name")
                         for c in ((getattr(r, "additional_kwargs", None) or {})
                                   .get("tool_calls") or [])}
            calls.discard(None)
            row[b] = calls
            toks[b] = _tok(r)[0]
            per_q[b].append(calls)
            stat[b]["tok"] += toks[b]
            stat[b]["called"] += 1 if calls else 0
            stat[b]["hit"] += 1 if (calls & target) else 0
        fmt = lambda s: "、".join(sorted(s))[:24] or "—（没调工具）"
        q_show = (q[:20] + "…") if len(q) > 21 else q
        print(f"{i:>3} | {q_show:<22} | {'、'.join(sorted(target))[:24]:<26} | "
              f"{fmt(row[True]):<26} | {fmt(row[False]):<26} | "
              f"{toks[True]}/{toks[False]}")

    n = len(samples)
    print("\n" + "=" * 74)
    print(f"{'档':<14} | {'调用率':>8} | {'命中记录工具':>12} | {'均 prompt':>10}")
    print("-" * 74)
    for b in arms:
        tag = f"brief={b}"
        print(f"{tag:<14} | {stat[b]['called'] / n:>7.1%} | {stat[b]['hit'] / n:>11.1%} | "
              f"{stat[b]['tok'] / n:>10.0f}")

    diff = [i for i, (x, y) in enumerate(zip(per_q[True], per_q[False]), 1) if x != y]
    print("-" * 74)
    print(f"\n🔴 **两臂不一致的轮次：{len(diff)}/{n}**")
    if diff:
        print("   （不一致 = 翻档**真改了模型行为**的那些轮；逐个看它们是不是选错了）")
        for i in diff:
            q, target = samples[i - 1]
            print(f"   #{i} {q[:34]}")
            print(f"        记录的 {sorted(target)} | True 调 {sorted(per_q[True][i-1])} | "
                  f"False 调 {sorted(per_q[False][i-1])}")
    else:
        print("   ⇒ 目录块从「说明书」退成「花名册」，**这一批问句上没改变任何一次调用**。")
    print("\n⚠️ 小样本（默认 24 轮）× temperature=0 ⇒ 只够看**方向**，不是显著性的结论。\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--synthetic", action="store_true", help="§0 那个证伪实验")
    ap.add_argument("--real", action="store_true", help="§7 第 3 条：跨问缓存实损")
    ap.add_argument("--recall", action="store_true",
                    help="收益面代理：用真实日志当标注量 recall@k（⛔ 不需人工标注集）")
    ap.add_argument("--fixed", action="store_true",
                    help="形态 A（现有固定序）覆盖率 —— 🔴 零 API 调用，20+ 触发条件先跑这把")
    ap.add_argument("--toolblock", action="store_true",
                    help="🔴 工具块占 prompt 多少 —— 干净基线（同 system/同问题/零历史），"
                         "只改绑定数，5 个请求。量工具成本用它，⛔ 别拿 --real 的合计做减法")
    ap.add_argument("--k", default="5,10,19", help="扫哪些 k（逗号分隔），默认 5,10,19")
    ap.add_argument("--limit", type=int, default=8, help="取多少条连续追问")
    ap.add_argument("--offset", type=int, default=0,
                    help="跳过前 N 轮 🔴 换没发过的问句，否则排列已被上一遍暖过 ⇒ 数字虚高")
    ap.add_argument("--catalog", action="store_true",
                    help="🔴 `agent_catalog_brief` 的**模型行为**实测 —— 同问句/同工具/零历史，"
                         "只改目录块，量调用率与选型是否漂移（翻档那天的未验项）")
    ap.add_argument("--tenant", default="default")
    a = ap.parse_args()

    if a.catalog:
        run_catalog(a.tenant, a.limit)
    if a.real:
        run_real([int(x) for x in a.k.split(",")], a.limit, a.tenant, a.offset)
    if a.recall:
        run_recall([int(x) for x in a.k.split(",")], a.tenant)
    if a.fixed:
        run_fixed([int(x) for x in a.k.split(",")], a.tenant)
    if a.toolblock:
        run_toolblock(a.tenant)
    if a.synthetic or not (a.real or a.recall or a.fixed or a.toolblock or a.catalog):
        run_synthetic()


if __name__ == "__main__":
    main()
