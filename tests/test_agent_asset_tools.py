"""平台资产读面四条工具（`metrics_dictionary` / `questions_library` /
`corpus_examples_list` / `notifications_list`）。

这四条的共同点**不是**"补功能"，而是**补准确度**：它们把平台里最贵的人工资产
（业务口径 / 已策展问答对 / 人工核过的 SQL）摆到模型面前。所以本文件的断言几乎全在
**"读不到时会怎么说"**那一侧 —— 那才是它们会出错的地方：

* 端点异常被伪装成"没有数据"（`notifications_list` 那条是实测的：
  `alerts/inbox.py:227-250` 出错就返回 `{items: [], total: 0}`，HTTP 仍是 200）；
* 工具自己的条数上限被说成"数据一共就这么点"；
* 截断**静默**发生，模型拿着一份断在半句的清单当全量用；
* 用户写的散文被当成平台配置标签直接喂进去（`<untrusted_document>` 那一面）。

⚠️ 本文件**不**重复 `test_agent_loopback.py` 已经逐工具跑过的超时/回环推导断言。
"""
from __future__ import annotations

import pytest

from octoever.agent.registry import ToolCtx
from octoever.agent.tools import (
    CORPUS_EXAMPLES_LIST,
    METRICS_DICTIONARY,
    METRIC_QUERY,
    NOTIFICATIONS_LIST,
    QUESTIONS_LIBRARY,
    TOOL_REGISTRY,
    TOOL_TIMEOUT_SETTING,
    _corpus_examples_list,
    _metric_query,
    _metrics_dictionary,
    _notifications_list,
    _questions_library,
)


def _ctx() -> ToolCtx:
    return ToolCtx(tenant_id="t_asset", username="alice")


class _Loop:
    """把 `loopback.fetch_json` 换成一张 (path → 响应) 的表，并**记下入参**。

    ⚠️ 必须逐条记 `params`：本组里最要命的一条静默失效是
    「`page_size` 没传 ⇒ 端点的默认 20 生效 ⇒ 返回条数与自报那句「每页 10 条」对不上」
    —— 只看返回值形状是看不出来的。
    """

    def __init__(self, *routes):
        # routes: (path, payload) 或 (path, payload, ok)
        self.table = {}
        self.calls: list[dict] = []
        for r in routes:
            path, payload = r[0], r[1]
            ok = r[2] if len(r) > 2 else True
            self.table[path] = (ok, payload)

    async def __call__(self, ctx, method, path, *, tool, params=None, json_body=None):
        self.calls.append({"path": path, "tool": tool, "params": dict(params or {}),
                           "body": dict(json_body or {}), "method": method})
        if path not in self.table:
            return False, f"未打桩的路径：{path}"
        return self.table[path]


@pytest.fixture
def _wire(monkeypatch):
    def _do(*routes):
        import octoever.agent.loopback as lb
        spy = _Loop(*routes)
        monkeypatch.setattr(lb, "fetch_json", spy)
        return spy
    return _do


# ═══════════════════════════════════════════════════════════
# 0. 四条共同的旗标（结构）
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("spec", [NOTIFICATIONS_LIST, METRICS_DICTIONARY, METRIC_QUERY,
                                  QUESTIONS_LIBRARY, CORPUS_EXAMPLES_LIST])
def test_asset_tools_are_readonly_and_replayable(spec):
    """四条都是只读 ⇒ 可重放；且 `readonly=True` 是**装配闸门**那一把钥匙
    （`space_toggleable` 对只读工具天然放行）。

    变异：把 `readonly=True` 改成 `False` 而不补 `needs_approval`/`write_op`
    ⇒ `test_agent_tools.py::test_tools_follow_enabled_modules` 那份逐字名单先红
    （工具整个不再装配）。这一条守的是更近的那半句：**flag 本身**。
    """
    assert spec.readonly is True
    assert spec.replayable is True
    assert spec.needs_approval is False


def test_the_two_prose_tools_wrap_their_own_rows():
    """🔴 两个**散文类**工具自己包 `<untrusted_document>` ⇒ `untrusted_output` 必须
    `False`（置 True 就是**双重包裹**，`loop.py` 那条有测试盯着）。

    判据是**名 vs 文**：`_sources_list` / `_kb_list` 回的是配置**标签**，
    这两个回的是**成篇散文**（问题 + SQL + 洞察），可被当成指令读。
    """
    assert QUESTIONS_LIBRARY.untrusted_output is False
    assert CORPUS_EXAMPLES_LIST.untrusted_output is False


def test_asset_tools_are_registered_and_timed():
    """四条都进了注册表，且都在超时表里（漏一条的症状是**静默**的：
    `_tool_timeout` 回落到默认档，而那个默认档与内层读超时的关系没人核过）。"""
    for spec in (NOTIFICATIONS_LIST, METRICS_DICTIONARY,
                 QUESTIONS_LIBRARY, CORPUS_EXAMPLES_LIST):
        assert TOOL_REGISTRY[spec.name] is spec
        assert spec.name in TOOL_TIMEOUT_SETTING


# ═══════════════════════════════════════════════════════════
# 1. notifications_list
# ═══════════════════════════════════════════════════════════

def _notice(**kw) -> dict:
    base = {"id": "n1", "kind": "terminal", "task_id": "t1", "ref_id": "2b2d54cb81b2",
            "title": "采集任务已完成", "body": "共抓到 12 条", "read_at": None,
            "created_at": "2026-09-28T03:39:00"}
    base.update(kw)
    return base


@pytest.mark.asyncio
async def test_notifications_list_pins_page_size_and_forwards_page(_wire):
    """`page_size` **钉死 10**，`page` 由模型给；且**不暴露 owner**。

    变异：把 `page_size` 从 params 里去掉 ⇒ 变红（端点默认 20 ⇒ 自报那句
    「每页 10 条」变成假话，而返回行数是 20 —— 只看行数看不出来）。
    变异 2：给 `input_schema` 加 `owner`/`username` ⇒ 变红（能翻别人的收件箱）。
    """
    spy = _wire(("/api/v1/notifications",
                 {"items": [_notice()], "total": 1, "page": 2, "page_size": 10}),
                ("/api/v1/notifications/unread-count", {"count": 3}))
    out = await _notifications_list({"page": 2}, _ctx())
    first = spy.calls[0]
    assert first["path"] == "/api/v1/notifications"
    assert first["params"]["page"] == 2
    assert first["params"]["page_size"] == 10, "page_size 没钉死"
    assert "每页 10 条" in out and "第 2 页" in out
    assert "未读 3 条" in out
    props = NOTIFICATIONS_LIST.input_schema.get("properties", {})
    assert set(props) == {"page"}, props


@pytest.mark.asyncio
async def test_notifications_list_empty_is_not_proof_of_nothing(_wire):
    """🔴🔴 空列表 + `total=0` ⇒ **不能说成「你没有通知」**。

    真身：`alerts/inbox.py:227-250` 的 `except Exception` 直接
    `return {"items": [], "total": 0}` —— **DB 故障在 HTTP 200 上与「没有通知」同形**。

    变异：把那句「不一定等于你没有通知」删掉、只留"没有通知" ⇒ 变红。
    """
    _wire(("/api/v1/notifications", {"items": [], "total": 0, "page": 1, "page_size": 10}),
          ("/api/v1/notifications/unread-count", {"count": 0}))
    out = await _notifications_list({}, _ctx())
    assert "不一定" in out, "把「读失败」说成了「没有通知」"
    assert "日志" in out
    # ⚠️ 别写 `assert "你没有收到任何通知" not in out` —— **那句⛔引导本身就在引用它**
    # （本仓记过的坑：用字符串包含去断"代码/输出里有没有 X"，而你自己的话里就有 X）。
    # 判据取**引导语**在不在：它才是"模型被明确禁止这么说"这件事的可判形态。
    assert "⛔ 不要据此告诉他" in out


@pytest.mark.asyncio
async def test_notifications_list_page_past_the_end_says_so(_wire):
    """`total > 0` 而本页为空 ⇒ 那是**翻过头了**，不是"没有通知"。

    变异：把 `total > 0` 那一支删掉（一律走"不一定"那句）⇒ 变红
    （模型会去查服务日志，而真相只是 page 给大了）。
    """
    _wire(("/api/v1/notifications", {"items": [], "total": 40, "page": 9, "page_size": 10}),
          ("/api/v1/notifications/unread-count", {"count": 0}))
    out = await _notifications_list({"page": 9}, _ctx())
    assert "调小" in out and "40" in out
    assert "不一定" not in out


@pytest.mark.asyncio
async def test_notifications_list_omits_unread_when_that_call_fails(_wire):
    """未读数问不到 ⇒ **不说**，⛔ 不写「未读 0 条」。

    变异：把 `ok2 and ...` 判断去掉、直接取 `data2.get("count")` ⇒ 变红
    （一次未读数查询失败会被报成"你都读过了"）。
    """
    _wire(("/api/v1/notifications",
           {"items": [_notice()], "total": 1, "page": 1, "page_size": 10}),
          ("/api/v1/notifications/unread-count", "调用失败：无权访问（403）。", False))
    out = await _notifications_list({}, _ctx())
    # ⚠️ 判据取**表头那句汇总**（`其中未读 N 条`），⛔ 不是裸的「未读」二字 ——
    # 每行前面那个 `[未读]` 标记是**行级读没读**，与"未读总数问没问得到"是两回事。
    assert "其中未读" not in out, f"未读数没读到却报了数：{out!r}"


@pytest.mark.asyncio
async def test_notifications_list_projects_out_the_enum(_wire):
    """🔴 `kind`（英文枚举）**不进上下文** —— 它想说的那件事 `title` 里已经有了。

    变异：把 `kind` 拼进行输出 ⇒ 变红（模型会拿 `terminal` 当词用）。
    `ref_id` **要给**：它是用户自己的任务号，模型可以拿它接着调别的工具。
    """
    _wire(("/api/v1/notifications",
           {"items": [_notice()], "total": 1, "page": 1, "page_size": 10}),
          ("/api/v1/notifications/unread-count", {"count": 0}))
    out = await _notifications_list({}, _ctx())
    assert "terminal" not in out
    assert "2b2d54cb81b2" in out and "采集任务已完成" in out


# ═══════════════════════════════════════════════════════════
# 2. metrics_dictionary
# ═══════════════════════════════════════════════════════════

def _metric(i: int) -> dict:
    return {"id": f"m{i}", "name": f"指标{i}", "aliases": ["别名"],
            "definition": "口径说明", "expr": "count(*)", "default_table": "t",
            "default_filter": "", "format": "", "target": "", "category": "治安"}


@pytest.mark.asyncio
async def test_metrics_dictionary_zero_is_ambiguous(_wire):
    """🔴 0 条有两种含义（**没发布** / **当前角色看不到**），工具分不出来。

    变异：把「可能你当前的看数角色看不到任何指标」那半句删掉 ⇒ 变红
    （模型会告诉用户"本空间没有指标"，而真相可能只是他权限低）。

    ⚠️ 这两句**必须都在**：只留后半句同样坏（把没发布说成权限问题）。
    """
    _wire(("/api/v1/semantic/dictionary",
           {"categories": [], "metrics": [], "total": 0, "published_only": True}))
    out = await _metrics_dictionary({}, _ctx())
    assert "还没发布" in out and "看不到" in out
    assert "不要据此告诉用户「本空间没有指标」" in out


@pytest.mark.asyncio
async def test_metrics_dictionary_caps_at_sixty_and_self_reports(_wire):
    """超过 60 条 ⇒ 截断**必须自报**，且要把「这是工具的上限，不是数据的总量」说清。

    变异：删掉那条 `len(items) > _METRICS_MAX` 的分支 ⇒ 变红
    （第 61 个指标**静默消失**，模型以为名录是完整的）。
    """
    _wire(("/api/v1/semantic/dictionary",
           {"categories": ["治安"], "metrics": [_metric(i) for i in range(75)],
            "total": 75, "published_only": True}))
    out = await _metrics_dictionary({}, _ctx())
    assert "共 75 个" in out
    assert "前 60 个" in out and "本工具的上限" in out


@pytest.mark.asyncio
async def test_metrics_dictionary_gives_the_caliber_not_just_the_name(_wire):
    """工具存在的**唯一理由**：给的是**口径**（definition/expr），不只是名字。

    变异：`_metric_line` 里去掉 `口径：` 那段 ⇒ 变红
    （那就退化成了 `kb_list` 那种纯名录，白占一份 schema 预算）。
    """
    _wire(("/api/v1/semantic/dictionary",
           {"categories": ["治安"], "metrics": [_metric(1)], "total": 1,
            "published_only": True}))
    out = await _metrics_dictionary({}, _ctx())
    assert "口径：口径说明" in out
    assert "表达式：count(*)" in out


# ═══════════════════════════════════════════════════════════
# 3. questions_library
# ═══════════════════════════════════════════════════════════

def _fav(i: int, **kw) -> dict:
    base = {"id": f"f{i}", "name": f"收藏{i}", "question": f"上个月立案数是多少{i}",
            "sql": f"SELECT count(*) FROM t{i}", "group": "默认", "created_at": "2026-01-01",
            "insight": "同比上升", "followup_questions": ["再按区县拆一下"],
            "analysis_type": "trend", "published": True}
    base.update(kw)
    return base


@pytest.mark.asyncio
async def test_questions_library_wraps_rows_but_not_the_header(_wire):
    """🔴 行载荷在 `<untrusted_document>` **块内**，头/尾自报在块**外**。

    变异 1：去掉 `untrusted_document` 包裹 ⇒ 变红
    （用户写的散文被当成平台自己的话）。
    变异 2：反了 —— 连头部那句「共 N 条」一起包进去 ⇒ 变红。
    """
    _wire(("/api/v1/favorites/library",
           {"items": [_fav(1)], "total": 1, "groups": [], "published_only": True}))
    out = await _questions_library({}, _ctx())
    assert "<untrusted_document" in out and "</untrusted_document>" in out
    head, body = out.split("<untrusted_document", 1)
    assert "共 1 条" in head, "自报被包进了不可信块"
    assert "上个月立案数是多少1" in body
    assert "SELECT count(*) FROM t1" in body


@pytest.mark.asyncio
async def test_questions_library_caps_rows_and_self_reports(_wire):
    """20 条上限**必须自报**，且要说清"那是工具的上限"。

    变异：删掉 `_list_cut_foot(...)` 那一行 ⇒ 变红
    （第 21 条静默消失，而模型会按 20 条去回答"有没有人问过"）。
    """
    _wire(("/api/v1/favorites/library",
           {"items": [_fav(i) for i in range(25)], "total": 25, "groups": [],
            "published_only": True}))
    out = await _questions_library({}, _ctx())
    assert "共 25 条" in out
    assert "前 20 条" in out and "本工具的上限" in out
    assert "问题库" in out.split("</untrusted_document>")[-1]


@pytest.mark.asyncio
async def test_questions_library_zero_is_trustworthy(_wire):
    """这里 `total = len(items)` ⇒ 0 是**可信**的，说"还没有"即可。

    变异：把这里的空结果也套上「不一定」那句（照抄通知那条）⇒ 变红
    —— 那是**把一条真结论说成了不确定**，用户会去白查一通。
    """
    _wire(("/api/v1/favorites/library",
           {"items": [], "total": 0, "groups": [], "published_only": True}))
    out = await _questions_library({}, _ctx())
    assert "还没有" in out
    assert "不一定" not in out


@pytest.mark.asyncio
async def test_questions_library_projects_out_internal_fields(_wire):
    """投影：`id` / `published` / `created_at` / `followup_questions` 都不给。

    ⚠️ `created_at` 特意不给的理由写死在实现里：`store.list_all()` 不保证按时间
    排过序 ⇒ 给时间戳会诱导模型做出「最近有人问过」这种**数据支撑不了**的结论。

    变异：把 `followup_questions` 拼进输出 ⇒ 变红。
    """
    _wire(("/api/v1/favorites/library",
           {"items": [_fav(1)], "total": 1, "groups": [], "published_only": True}))
    out = await _questions_library({}, _ctx())
    assert "f1" not in out
    assert "再按区县拆一下" not in out
    assert "2026-01-01" not in out
    assert "洞察：同比上升" in out


# ═══════════════════════════════════════════════════════════
# 4. corpus_examples_list
# ═══════════════════════════════════════════════════════════

def _ex(i: int, **kw) -> dict:
    base = {"id": f"{i:010d}", "question": f"问题{i}", "sql": f"SELECT {i}",
            "tables": ["t"], "description": "", "tags": ["fav:abc123", "治安"],
            "source": {"kind": "curated", "favorite_id": "f1", "name": "收藏1",
                       "group": "默认", "published": True, "favorited_at": "2026-01-01"}}
    base.update(kw)
    return base


@pytest.mark.asyncio
async def test_corpus_403_gets_its_own_sentence_with_an_alternative(_wire):
    """🔴 403 时**取代** loopback 那句默认文案。

    真身：`/api/v1/examples` 要 `template`=60（分析师以上），而它是四个工具里
    **唯一**真会 403 的 —— loopback 那句「该空间**未开通对应模块**，或提问者角色不够」
    对这条路径**半句是错的**（它在 `NON_MODULE_ROUTES` 里，没有模块门）。

    变异：去掉 `"（403）" in data` 那个分支 ⇒ 变红。
    """
    _wire(("/api/v1/examples",
           "调用失败：无权访问（403）。本次调用是以**提问者本人**的身份发出的……", False))
    out = await _corpus_examples_list({}, _ctx())
    assert "分析师" in out
    assert "未开通对应模块" not in out, "沿用了 loopback 那句对不上的解释"
    # 🔴 四个工具里唯一"失败了还能做点什么"的一条：给出替代路径
    assert "问题库" in out


@pytest.mark.asyncio
async def test_corpus_non_403_failure_is_passed_through(_wire):
    """非 403 的失败**原样透传** —— ⛔ 别把"超时"也说成"你角色不够"。

    变异：把 `"（403）" in data` 改成 `data`（一律覆盖）⇒ 变红。
    """
    _wire(("/api/v1/examples", "平台内部接口调用失败（网络或超时），本次工具不可用。", False))
    out = await _corpus_examples_list({}, _ctx())
    assert out == "平台内部接口调用失败（网络或超时），本次工具不可用。"


@pytest.mark.asyncio
async def test_corpus_caps_rows_without_calling_the_cap_the_total(_wire):
    """🔴 裸数组 ⇒ `len(rows)` **就是总数**（端点是全量返回的），照实报；
    但「只取了前 20 条」与「一共 20 条」**必须分开说**。

    变异：把尾注那句改成「共 {len(body)} 条」（用取到的条数当总数）⇒ 变红
    —— 那是把**工具的上限**说成了**数据的总量**。
    """
    _wire(("/api/v1/examples", [_ex(i) for i in range(25)]))
    out = await _corpus_examples_list({}, _ctx())
    assert "共 25 条" in out
    assert "前 20 条" in out and "不是语料的全部" in out


@pytest.mark.asyncio
async def test_corpus_compresses_source_and_drops_internal_ids(_wire):
    """`source` 那颗字典**压成一个词**；`fav:` 标签与内部 id 都不进上下文。

    变异：把 `source` 整颗 dict 透传 ⇒ 变红（把 `favorite_id` 与 `favorited_at`
    一起送进上下文，而那两样模型都用不上）。
    """
    _wire(("/api/v1/examples", [_ex(1)]))
    out = await _corpus_examples_list({}, _ctx())
    assert "人工（问题库发布）" in out
    assert "favorite_id" not in out and "f1" not in out
    assert "fav:" not in out, "认领标记漏给了模型"
    assert "治安" in out, "真标签被一起滤掉了"


@pytest.mark.asyncio
async def test_corpus_unknown_and_missing_read_differently_from_normal(_wire):
    """⚠️ 这条刻意**不**断言"两句必须不同" —— 前端徽标要分开，模型不用。

    真身（`routes_crud_training.py::_source_of`）：`unknown`（收藏侧读失败）与
    `missing`（收藏真被删了）在**前端**必须分开报，否则一次 meta 库抖动会让用户
    去删一条其实好好的条目。但**模型对两者要做的事完全一样**：别把这条当权威。
    ⇒ 工具侧**合成一句话**，这里只钉「两种都要有话说、都不许装成正常」。

    变异：把这两个分支都删掉（一律显示正常的来源词）⇒ 变红。
    """
    _wire(("/api/v1/examples", [
        _ex(1, source={"kind": "curated", "favorite_id": "f1", "unknown": True}),
        _ex(2, source={"kind": "curated", "favorite_id": "f2", "missing": True}),
    ]))
    out = await _corpus_examples_list({}, _ctx())
    assert "来源这次查不到" in out
    assert "来源收藏已被删除" in out


@pytest.mark.asyncio
async def test_corpus_puts_the_human_written_ones_first(_wire):
    """人写的排前面 —— `human_only` 是这个池子里唯一有意义的那个 bit
    （`fewshot/retriever.py:288` 就是按它挑的），而裸数组的顺序**没有契约**。

    变异：把 `rows.sort(...)` 那一行删掉 ⇒ 变红（顺序退回成"看端点心情"）。
    """
    _wire(("/api/v1/examples", [
        _ex(1, source={"kind": "auto"}),
        _ex(2, source={"kind": "manual"}),
        _ex(3, source={"kind": "auto_agent"}),
    ]))
    out = await _corpus_examples_list({}, _ctx())
    body = out.split("<untrusted_document", 1)[1]
    assert body.index("问题2") < body.index("问题1") < body.index("问题3")


@pytest.mark.asyncio
async def test_corpus_wraps_rows_as_untrusted(_wire):
    """与 `questions_library` 同款：行载荷包块内，自报在块外。

    变异：去掉包裹 ⇒ 变红。
    """
    _wire(("/api/v1/examples", [_ex(1)]))
    out = await _corpus_examples_list({}, _ctx())
    head, body = out.split("<untrusted_document", 1)
    assert "共 1 条" in head
    assert "问题1" in body
    assert CORPUS_EXAMPLES_LIST.untrusted_output is False


# ═══════════════════════════════════════════════════════════
# 5. metric_query —— 指标唯一的执行路径
# ═══════════════════════════════════════════════════════════
#
# 🔴 这组断言的重心不是"能不能取到数"，而是**取数的四件事有没有如实说**：
# 截断 / 行级权限 / 脱敏列 / 没执行成功时该不该换个工具重来。前三条漏报，模型会
# 把"部分数据"当成全量、把掩码值拿去除；第四条漏报，模型会改用 `sql_query`
# 自己拼一遍 —— 那正好把指标执行器存在的理由（口径 + 权限 + 脱敏 + 成本防护）全绕过。

@pytest.mark.asyncio
async def test_metric_query_drops_blank_params_and_keeps_the_rest(_wire):
    """空维度 / 空过滤**不许**进请求体。

    `{"辖区": []}` 这种空数组在服务端是 400（`filters` 的值必须是非空数组），
    而模型很容易吐一堆空壳字段出来 ⇒ 工具侧先挡掉，别让整次调用死在参数形状上。

    变异：把 `if val not in (None, "", [], {})` 换成 `if val is not None`
    ⇒ `dimensions: []` / `filters: {}` 一起进 body，红。
    """
    spy = _wire(("/api/v1/metrics/query", {"executed": True, "columns": [], "rows": [],
                                           "row_count": 0, "sql": "SELECT 1"}))
    out = await _metric_query({"metric": "事故起数", "dimensions": [], "filters": {},
                               "time_range": {"field": "发生时间", "start": "2026-01-01",
                                              "end": "2026-03-31"}}, _ctx())
    call = spy.calls[-1]
    assert call["path"] == "/api/v1/metrics/query"
    assert call["method"] == "POST", "指标取数必须是 POST（GET 那条只回清单，不算数）"
    assert call["body"]["metric"] == "事故起数"
    assert "dimensions" not in call["body"] and "filters" not in call["body"]
    assert call["body"]["time_range"]["field"] == "发生时间"
    assert "取数完成" in out


@pytest.mark.asyncio
async def test_metric_query_tells_the_model_what_it_cannot_see(_wire):
    """截断 / 行级权限 / 脱敏列 —— 三件**必须如实说**。

    · 截断不说 ⇒ 模型拿部分数据当全量；
    · 行级权限不说 ⇒ 模型把"本辖区"说成"一共就这么多"（这是对外的口径事故）；
    · 脱敏不说 ⇒ 模型拿掩码值去算聚合。

    变异：`if d.get("rls_applied"):` 改成 `if False and d.get("rls_applied"):`，红。
    """
    _wire(("/api/v1/metrics/query", {
        "executed": True, "metric": "事故起数",
        "columns": ["辖区", "value"],
        "rows": [["城东", 120], ["城西", 98]],
        "row_count": 2, "truncated": True,
        "rls_applied": True, "masked_columns": ["当事人姓名"],
        "sql": "SELECT 辖区, sum(case when 立案=1 then 1 end) AS value FROM t_case LIMIT 100",
    }))
    out = await _metric_query({"metric": "事故起数"}, _ctx())
    assert "辖区 ｜ value" in out          # 列名
    assert "城东 ｜ 120" in out             # 行
    assert "截断" in out                    # 部分数据
    assert "行级权限" in out                # 不是全量
    assert "脱敏列：当事人姓名" in out
    assert "AS value" in out                # 口径 SQL 要能看见，才谈得上复核


@pytest.mark.asyncio
async def test_metric_query_forbids_falling_back_to_sql_query(_wire):
    """执行失败（含成本防护拦下）时，模型最自然的补救就是改用 `sql_query` 重拼一遍。

    那一下等于把指标口径、列级/行级权限、脱敏、成本防护**同时**绕过去 ⇒ 回喂里必须
    **显式禁止**，否则这个工具失败一次反而比没有它更糟。
    """
    _wire(("/api/v1/metrics/query", {"executed": False, "metric": "事故起数",
                                     "error": "成本防护拦下：全表扫描",
                                     "sql": "SELECT ..."}))
    out = await _metric_query({"metric": "事故起数"}, _ctx())
    assert "没有执行成功" in out
    assert "成本防护拦下" in out, "原因要原样转述给用户，⛔ 不能只说「失败了」"
    assert "sql_query" in out and "不要" in out


@pytest.mark.asyncio
async def test_metric_query_passes_the_404_explanation_through(_wire):
    """服务端把「不存在」与「当前角色不可见」**刻意合并成同一个 404**。

    工具层 ⛔ 不许把它翻译成「没有这个指标」—— 那是把两种完全不同的事说成一种，
    用户会照着"重建一个指标"去折腾，而实际原因是没有权限看。
    """
    msg = "指标不存在或当前角色不可见（404）"
    _wire(("/api/v1/metrics/query", msg, False))
    out = await _metric_query({"metric": "事故起数"}, _ctx())
    assert out == msg, "回环那句解释要**原样**回喂，⛔ 别加工成「没有指标」"


# ═══════════════════════════════════════════════════════════
# 变异清单（人工装置：`python scripts/mutate.py tests/test_agent_asset_tools.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # ⚠️ 本条的 `old` 必须**整块**（三行）替换。第一版只换了物理首行，而 Python 里
    # **相邻字符串字面量会自动拼接** ⇒ 「不一定」那半句还在下一行里、照样拼进输出
    # ⇒ 变异是**语义 no-op**，用例没红而看起来像"用例是空的"。
    # 这正是 `false-green-test-traps` 第 21 条那一族：**先怀疑变异没到岗**。
    ("A1 notifications 空结果说成「没有通知」", "src/octoever/agent/tools.py",
     ('        return ("本次没有返回通知。⚠️ 收件箱后端在**异常时也返回空列表**（HTTP 仍是 200），"\n'
      '                "所以这**不一定**等于你没有通知；若用户确信应该有（比如刚跑完一个任务），"\n'
      '                "请让他查一下服务日志。⛔ 不要据此告诉他「你没有收到任何通知」。")'),
     '        return ("本次没有返回通知。")',
     "tests/test_agent_asset_tools.py::test_notifications_list_empty_is_not_proof_of_nothing"),

    ("A2 notifications 不再钉死 page_size", "src/octoever/agent/tools.py",
     'params={"page": page, "page_size": _NOTICE_PAGE_SIZE})',
     'params={"page": page})',
     "tests/test_agent_asset_tools.py::test_notifications_list_pins_page_size_and_forwards_page"),

    # ⚠️ 打的是**报案**那一半（`unread or 0`），⛔ 不是 `ok2` 那个守卫那一半：
    # 失败时 `fetch_json` 的 contract 是"payload 是**字符串**"（`loopback.py:99`），
    # 所以 `isinstance(data2, dict)` 那层用真输入**不可达** ⇒ 拿它做变异是
    # 打一条够不着的路（本仓 `false-green-test-traps` 里那两条「red 够不着」）。
    ("A3 notifications 未读数没读到也报 0", "src/octoever/agent/tools.py",
     '    if unread is not None:\n        head += f"其中未读 {unread} 条。"',
     '    head += f"其中未读 {unread or 0} 条。"',
     "tests/test_agent_asset_tools.py::test_notifications_list_omits_unread_when_that_call_fails"),

    ("A4 metrics 空结果只说「没有指标」", "src/octoever/agent/tools.py",
     '"没有查到指标。可能是本空间**还没发布**过指标，也可能是"\n                "**你当前的看数角色看不到任何指标**（指标可以按角色配可见范围）"',
     '"没有查到指标。"',
     "tests/test_agent_asset_tools.py::test_metrics_dictionary_zero_is_ambiguous"),

    ("A5 metrics 删掉条数截断自报", "src/octoever/agent/tools.py",
     '    if len(items) > _METRICS_MAX:\n        lines.append(f"⚠️ 只给出了前 {_METRICS_MAX} 个（共 {len(items)} 个）—— "\n                     "这是**本工具的上限**，不是指标的全部。"\n                     "要看全部请让用户去「指标字典」界面。")',
     "",
     "tests/test_agent_asset_tools.py::test_metrics_dictionary_caps_at_sixty_and_self_reports"),

    ("A6 问题库不再包不可信块", "src/octoever/agent/tools.py",
     "    lines.append('<untrusted_document source=\"questions_library\">')",
     "    lines.append('')",
     "tests/test_agent_asset_tools.py::test_questions_library_wraps_rows_but_not_the_header"),

    ("A7 问题库删掉条数截断自报", "src/octoever/agent/tools.py",
     '    lines += _list_cut_foot(len(body), total, unit="条", where="问题库")',
     "",
     "tests/test_agent_asset_tools.py::test_questions_library_caps_rows_and_self_reports"),

    ("A8 语料丢掉 403 覆盖句", "src/octoever/agent/tools.py",
     '        if isinstance(data, str) and "（403）" in data:',
     "        if False:",
     "tests/test_agent_asset_tools.py::test_corpus_403_gets_its_own_sentence_with_an_alternative"),

    ("A9 语料把工具上限说成数据总量", "src/octoever/agent/tools.py",
     '    if len(body) < len(rows):\n        lines.append(f"⚠️ 只给出了前 {len(body)} 条（共 {len(rows)} 条）—— "',
     '    if len(body) < len(rows):\n        lines.append(f"⚠️ 共 {len(body)} 条（本工具最多给 {_LIST_MAX} 条）—— "',
     "tests/test_agent_asset_tools.py::test_corpus_caps_rows_without_calling_the_cap_the_total"),

    ("A10 语料不再排「人写的在前」", "src/octoever/agent/tools.py",
     '    rows.sort(key=lambda e: 0 if _corpus_kind(e).startswith("人工") else 1)\n',
     "",
     "tests/test_agent_asset_tools.py::test_corpus_puts_the_human_written_ones_first"),

    ("A11 kb_search 非法 search_method 静默回退", "src/octoever/agent/tools.py",
     '    if method and method not in _KB_METHODS:\n        return (f"错误：search_method 只能是 {\' 或 \'.join(_KB_METHODS)}"',
     '    if method and method not in _KB_METHODS:\n        method = _KB_METHODS[0]\n    if False:\n        return (f"错误：search_method 只能是 {\' 或 \'.join(_KB_METHODS)}"',
     "tests/test_agent_tools.py::test_kb_search_rejects_unknown_search_method"),

    ("A12 kb_search 丢掉 info 行（精排失败变静默）", "src/octoever/agent/tools.py",
     "    parts = []\n    if isinstance(info, dict):",
     "    parts = []\n    if False:",
     "tests/test_agent_tools.py::test_kb_search_info_row_is_platform_voice_not_document"),

    ("A13 kb_search 不把 force_rerank 传下去", "src/octoever/agent/tools.py",
     "            query, rerank=force_rerank, kb_id=kb_id, top_k=top_k,",
     "            query, rerank=False, kb_id=kb_id, top_k=top_k,",
     "tests/test_agent_tools.py::test_kb_search_forwards_search_method_and_force_rerank"),

    # 🆕 metric_query：三件如实说里最要命的是「行级权限」。漏了它，模型会把
    # 「本辖区可见」当成「全量」，而这是要写进对外报告的数字。
    ("A14 metric_query 不报行级权限（可见范围被说成全量）", "src/octoever/agent/tools.py",
     '    if d.get("rls_applied"):',
     '    if False and d.get("rls_applied"):',
     "tests/test_agent_asset_tools.py::test_metric_query_tells_the_model_what_it_cannot_see"),

    ("A15 metric_query 空壳参数据照样塞进请求体（服务端 400）", "src/octoever/agent/tools.py",
     '        if val not in (None, "", [], {}):',
     '        if val is not None:',
     "tests/test_agent_asset_tools.py::test_metric_query_drops_blank_params_and_keeps_the_rest"),
]
