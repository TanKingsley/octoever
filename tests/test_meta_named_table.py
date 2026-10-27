"""元数据问答：问句里点到表名必须走单表卡片（2026-10-27）。

用户报障：「我刚问的是一张表的元数据，可是经常性会回复目前数据库有哪几张表」。
原实现只靠 LLM 是否照格式输出 `## TABLE 表名`；问法一旦不是「介绍下 XX 表」
（例如「所有列返回给我看看」「case_info 有哪些列」）就落到全表清单。
现在「问句里逐字出现表名」是**决定性证据**（`_pick_named_table`），不依赖模型自觉。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.api.routes_query import _is_table_followup, _pick_named_table
from octoever.conversation.store import ConversationStore
from octoever.db.connector import TableInfo


def _tables() -> list[TableInfo]:
    return [
        TableInfo("case_info", [{"name": "case_no"}, {"name": "age"}], []),
        TableInfo("case_victim", [{"name": "age", "type": "INTEGER"}], []),
        # 短名 + 长名共同存在：⛔ 别让 `case` 抢走 `case_info` 的命中
        TableInfo("case", [{"name": "x"}], []),
    ]


def test_question_naming_one_table_picks_it():
    assert _pick_named_table("case_info 的所有列", _tables()) == "case_info"
    assert _pick_named_table("把所有列返回给我看看 case_victim", _tables()) == "case_victim"


def test_ascii_name_needs_word_boundary():
    """`case_infos` 不是 `case_info` —— 否则问一个不存在的表也会被当成它。"""
    assert _pick_named_table("case_infos 的所有列", _tables()) == ""


def test_two_tables_is_not_a_single_table_card():
    """同时点名两张表 ⇒ 不替用户选（那类问题通常是「两张表什么关系」）。"""
    assert _pick_named_table("case_info 和 case_victim 有什么区别", _tables()) == ""


def test_no_table_named_returns_empty():
    assert _pick_named_table("所有列返回给我看看", _tables()) == ""


def test_followup_needs_positive_evidence():
    """🔴 判据方向：**有正向证据才沿用上一张表**，判不出来 ⇒ 全库清单。

    此前是反着判的（「不是清单问法 ⇒ 沿用上一张表」），清单问法得靠词表穷举；
    用户一句「有哪几张表啊」掉进词缝，就端出了上一张表的字段卡。词表补不完，
    所以翻转默认方向：漏判的代价 = 多答一屏清单，而不是答错一整张表。
    """
    # 明确在说「上一张表」
    for q in ("这张表能干吗", "这张表呢", "它有哪些字段", "所有列返回给我看看",
              "主键是什么", "该表的索引", "列的含义解释一下"):
        assert _is_table_followup(q), q
    # 问的是库级 / 根本没指向某张表 ⇒ 一律不许沿用（含几种词表外的说法）
    for q in ("有哪几张表啊", "数据库里有哪些表", "数据库结构", "这系统里都有啥表",
              "表都有哪些", "这库里到底装了几张表", "随便聊聊",
              "这些表都是干嘛的", "它们有哪些字段",
              # 🔴 点名了**另一张表**（业务说法）：句中有「表」却不是指示代词
              "我想看下嫌疑人的表有哪些字段呢", "订单表有哪些字段", "涉案银行卡那张表呢"):
        assert not _is_table_followup(q), q


# ═══════════════════════════════════════════════════════════
# 2. meta 轮落库（2026-10-27）
#    「纯 meta 追问丢失上文表名」的真正缺口在**存储**：
#    以前 meta 轮什么都不写，「介绍下 X 表」→「所有列」永远拿不到表名。
# ═══════════════════════════════════════════════════════════

TENANT = "t_meta_turn"


class _FakeConnector:
    def __init__(self, tables):
        self._tables = tables

    def get_all_tables_info(self):
        return self._tables


class _FakeLLM:
    """轻量模型替身：固定回一段文本，并记下每次收到的提示词（判「线索进没进提示词」）。"""

    def __init__(self, text: str):
        self._text = text
        self.prompts: list[str] = []

    async def ainvoke(self, messages):
        self.prompts.append(messages[0].content)

        class _R:
            content = self._text

        return _R()


def _wire(monkeypatch, tmp_path, tables):
    """把 meta 的外部依赖换成替身；返回 (routes_query 模块, 真 ConversationStore)。"""
    import octoever.api.routes_query as RQ
    import octoever.interpreter as I

    store = ConversationStore(file_path=str(tmp_path / "conv.db"))
    monkeypatch.setattr(RQ, "get_connector", lambda *a, **k: _FakeConnector(tables))
    # 列级权限在别的用例里自有判据，这里不参与
    monkeypatch.setattr(RQ, "_acl_tables", lambda ts, *a, **k: ts)

    async def _profile(*_a, **_k):
        return ""

    monkeypatch.setattr(RQ, "get_db_profile", _profile)
    monkeypatch.setattr(RQ, "get_conversation_store", lambda *a, **k: store)

    # 轻量模型不可用 ⇒ 走降级（本文件的判据是「表名从哪来」，不是文案）
    def _no_llm(*_a, **_k):
        raise RuntimeError("no llm in tests")

    monkeypatch.setattr(I, "_get_light_llm", _no_llm)
    return RQ, store


def test_meta_turn_is_persisted_and_follow_up_keeps_the_table(monkeypatch, tmp_path):
    """🔴 本批的主判据：第一轮点到表名 → **落库** → 第二轮纯追问仍拿到同一张表。

    变异：删掉 `_record` 里那次 `add_turn` / 去掉 `result["conversation_id"] = …`
    ⇒ 第二轮回到全表清单，本用例变红。
    """
    RQ, store = _wire(monkeypatch, tmp_path, [TableInfo("case_info", [{"name": "case_no", "type": "BIGINT"}], [])])

    first = asyncio.run(RQ._build_meta_result("介绍下 case_info 表", TENANT, conversation_id=""))
    conv_id = first.get("conversation_id") or ""
    assert conv_id, "meta 轮没落库 —— 没建会话，用户也拿不到会话 id"
    turns = store.get_turns(conv_id)
    assert len(turns) == 1
    # 🔴 存空串：存 `-- 表结构介绍：X` 会被当成「上一轮 SQL」喂给编辑模式
    assert turns[0].sql == ""
    assert turns[0].analysis_type == "meta"
    # 卡片正文（字段行）必须整份留下，否则恢复会话后字段卡缺一半
    assert turns[0].rows == [["case_no", "BIGINT", ""]]
    # 🔴 key_insight 是给**下一轮上下文改写**看的一行摘要，必须自带表名：
    # 「介绍下 case_info 表」→「看下这张表前五行数据」后一句走 SQL 生成，
    # 只有这里带着表名，「这张表」才认得出是谁（explanation 常常没有表名）。
    assert turns[0].key_insight.startswith("表结构问答：case_info"), turns[0].key_insight

    second = asyncio.run(RQ._build_meta_result("所有列返回给我看看", TENANT, conversation_id=conv_id))
    assert second["columns"] == ["字段名", "类型", "说明"], "纯 meta 追问又回到整库表清单了"
    assert second["explanation"].startswith("「case_info」")
    assert second["conversation_id"] == conv_id


def test_meta_turns_are_not_query_context(monkeypatch, tmp_path):
    """meta 轮**不许**进多轮上下文：`get_query_turns` 按「有没有 SQL」筛，所以存的是空串。

    这条防的是「顺手把伪 SQL 存进去」—— 那会让 `build_context_prompt` /
    编辑模式的 `last_sql` 拿到一行注释。
    """
    RQ, store = _wire(monkeypatch, tmp_path, [TableInfo("case_info", [{"name": "case_no", "type": "BIGINT"}], [])])
    out = asyncio.run(RQ._build_meta_result("介绍下 case_info 表", TENANT, conversation_id=""))
    assert store.get_query_turns(out["conversation_id"]) == []


def test_list_tables_after_meta_turn_is_still_the_whole_list(monkeypatch, tmp_path):
    """对照组：上文有表 ≠ 下一句问的是这张表。整库清单类问法必须回到全库。"""
    RQ, _ = _wire(monkeypatch, tmp_path,
                  [TableInfo("case_info", [{"name": "case_no", "type": "BIGINT"}], []),
                   TableInfo("case_victim", [{"name": "age", "type": "INTEGER"}], [])])
    first = asyncio.run(RQ._build_meta_result("介绍下 case_info 表", TENANT, conversation_id=""))
    out = asyncio.run(RQ._build_meta_result("数据库里有哪些表", TENANT,
                                           conversation_id=first["conversation_id"]))
    assert out["columns"] == ["表名", "列数", "说明"]


def test_follow_up_list_phrasings_do_not_inherit_previous_table(monkeypatch, tmp_path):
    """🔴 用户原话判据：「我在问你，有哪几张表啊」。

    「有哪几张表」曾经三种关键词一个都不占（不含有哪些 / 不含有几张），
    ⇒ 走进「沿用上一轮点名的表」⇒ 端出来的是 case_info 的字段卡。
    这里按**用户怎么说**逐个过一遍，任一句回落成单表卡片即红。
    """
    RQ, _ = _wire(monkeypatch, tmp_path,
                  [TableInfo("case_info", [{"name": "case_no", "type": "BIGINT"}], []),
                   TableInfo("case_victim", [{"name": "age", "type": "INTEGER"}], [])])
    first = asyncio.run(RQ._build_meta_result("介绍下 case_info 表", TENANT, conversation_id=""))
    conv = first["conversation_id"]
    assert first["columns"] == ["字段名", "类型", "说明"]
    for q in ("有哪几张表啊", "一共有哪几张表", "都有哪几个表", "这库里几张表",
              "这系统里都有啥表"):
        # 最后一句是**故意挑的词表外说法**：判不出就必须回全库清单（漏判的代价是不许答错）
        out = asyncio.run(RQ._build_meta_result(q, TENANT, conversation_id=conv))
        assert out["columns"] == ["表名", "列数", "说明"], f"{q} 又沿用了上一张表的字段卡"


def test_business_named_table_is_not_the_previous_table(monkeypatch, tmp_path):
    """🔴 用户原话：「我想看下嫌疑人的表有哪些字段呢」（上一句问的是 case_info）。

    这句里的「表」不是指示代词，说的是**另一张表**（业务说法）⇒ 绝不许沿用 case_info。
    认表交给模型（`_META_PROMPT` 让它按用途/字段判断）；模型不可用时**回全库清单**，
    ⛔ 不能拿上一张表的字段卡冒充。
    """
    RQ, _ = _wire(monkeypatch, tmp_path,
                  [TableInfo("case_info", [{"name": "case_id", "type": "BIGINT"}], []),
                   TableInfo("case_suspect", [{"name": "suspect_id", "type": "BIGINT"}], [])])
    first = asyncio.run(RQ._build_meta_result("介绍下 case_info 表", TENANT, conversation_id=""))
    out = asyncio.run(RQ._build_meta_result("我想看下嫌疑人的表有哪些字段呢", TENANT,
                                            conversation_id=first["conversation_id"]))
    assert out["columns"] == ["表名", "列数", "说明"], "拿上一张表（case_info）的字段卡冒充了「嫌疑人的表」"


def test_business_named_table_follows_the_model_not_the_previous_table(monkeypatch, tmp_path):
    """🔴 用户原话：「我想看下受害人里面主要有什么字段」—— 上一句问的是 **case_suspect**。

    这句里既没有裸表名、也没有「表」字，只有「字段」⇒ 旧实现判成「在追问上一张表」，
    直接把嫌疑人的字段卡端出来。现在上一张表只作**线索**进提示词，定表交给模型。
    判据两条：① 出来的必须是受害人那张表；② 提示词里确实带了那条线索。
    """
    import octoever.interpreter as I

    RQ, _ = _wire(monkeypatch, tmp_path,
                  [TableInfo("case_suspect", [{"name": "suspect_id", "type": "BIGINT"}], []),
                   TableInfo("case_victim", [{"name": "victim_id", "type": "BIGINT"}], [])])
    fake = _FakeLLM("## TABLE case_victim")
    monkeypatch.setattr(I, "_get_light_llm", lambda *a, **k: fake)

    first = asyncio.run(RQ._build_meta_result("介绍下 case_suspect 表", TENANT, conversation_id=""))
    assert first["explanation"].startswith("「case_suspect」")

    out = asyncio.run(RQ._build_meta_result("我想看下受害人里面主要有什么字段", TENANT,
                                            conversation_id=first["conversation_id"]))
    assert out["explanation"].startswith("「case_victim」"), \
        "又拿上一张表（case_suspect）顶掉了用户点名的受害人"
    assert out["rows"] == [["victim_id", "BIGINT", ""]]
    # 线索确实进了提示词（否则「所有字段返回给我看看」这类真追问会重新丢上文表名）
    assert "上一轮问的是 case_suspect" in fake.prompts[-1]


def test_business_name_resolves_from_comments_even_without_llm(monkeypatch, tmp_path):
    """接线判据：模型**完全不可用**时，业务说法也要靠库里注释认对表。

    纯函数自有 `tests/test_table_hint.py` 判；这里证的是 `_build_meta_result`
    真的调了它 —— 少了这次接线，上面的函数再准也不影响回答。
    """
    RQ, _ = _wire(monkeypatch, tmp_path, [
        TableInfo("case_suspect", [{"name": "suspect_id", "type": "BIGINT",
                                    "comment": "嫌疑人主键ID"}], [], comment="案件涉案嫌疑人表"),
        TableInfo("case_victim", [{"name": "victim_id", "type": "BIGINT",
                                   "comment": "受害人自增主键"},
                                  {"name": "name", "type": "VARCHAR",
                                   "comment": "受害人姓名"}], [], comment="案件受害人信息表"),
    ])
    first = asyncio.run(RQ._build_meta_result("介绍下 case_suspect 表", TENANT, conversation_id=""))
    out = asyncio.run(RQ._build_meta_result("我想看下受害人里面主要有什么字段", TENANT,
                                            conversation_id=first["conversation_id"]))
    assert out["explanation"].startswith("「case_victim」"), "模型不可用时就退回沿用上一张表了"
    assert out["rows"] == [["victim_id", "BIGINT", "受害人自增主键"],
                           ["name", "VARCHAR", "受害人姓名"]]


def test_bare_follow_up_keeps_a_table_resolved_from_a_business_name(monkeypatch, tmp_path):
    """业务说法判出来的表，也要能被下一句裸追问接住（模型挂掉时走降级沿用）。

    线索只有两个来源：问题里的裸表名、上一轮 meta 落库的 `key_insight`。
    「受害人的表」这类句子问题里**没有裸表名** ⇒ 去掉 key_insight 那条，
    下一句「所有列返回给我看看」就只剩全库清单（回到最初的报障）。
    """
    import octoever.interpreter as I

    RQ, _ = _wire(monkeypatch, tmp_path,
                  [TableInfo("case_suspect", [{"name": "suspect_id", "type": "BIGINT"}], []),
                   TableInfo("case_victim", [{"name": "victim_id", "type": "BIGINT"}], [])])
    fake = _FakeLLM("## TABLE case_victim")
    monkeypatch.setattr(I, "_get_light_llm", lambda *a, **k: fake)

    first = asyncio.run(RQ._build_meta_result("我想看下受害人的表有哪些字段", TENANT, conversation_id=""))
    assert first["explanation"].startswith("「case_victim」")

    def _no_llm(*_a, **_k):
        raise RuntimeError("llm down")

    monkeypatch.setattr(I, "_get_light_llm", _no_llm)
    out = asyncio.run(RQ._build_meta_result("所有列返回给我看看", TENANT,
                                            conversation_id=first["conversation_id"]))
    assert out["explanation"].startswith("「case_victim」"), "裸追问丢了业务说法判出来的表"


def test_store_failure_does_not_break_the_answer(monkeypatch, tmp_path):
    """落库失败**不许**连累回答（本仓纪律：非致命）。答案照出，只是没有 conversation_id。"""
    RQ, _ = _wire(monkeypatch, tmp_path, [TableInfo("case_info", [{"name": "case_no", "type": "BIGINT"}], [])])

    def _boom(*_a, **_k):
        raise RuntimeError("db down")

    monkeypatch.setattr(RQ, "get_conversation_store", _boom)
    out = asyncio.run(RQ._build_meta_result("介绍下 case_info 表", TENANT, conversation_id=""))
    assert out["columns"] == ["字段名", "类型", "说明"]
    assert "conversation_id" not in out


# ═══════════════════════════════════════════════════════════
# 变异装置（`python scripts/mutate.py tests/test_meta_named_table.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # 不建会话 ⇒ 拿不到 conversation_id，追问必然断线
    ("M1 meta 轮不建会话（追问断线）", "src/octoever/api/routes_query.py",
     "            if not conversation_id:\n",
     "            if False:\n",
     "tests/test_meta_named_table.py::test_meta_turn_is_persisted_and_follow_up_keeps_the_table"),

    # 存伪 SQL ⇒ meta 轮被当成查询轮进上下文（编辑模式会拿到一行注释当 last_sql）
    ("M2 把伪 SQL 当 sql 存进对话", "src/octoever/api/routes_query.py",
     '                conversation_id, question, "",\n',
     '                conversation_id, question, "-- 表结构介绍",\n',
     "tests/test_meta_named_table.py::test_meta_turns_are_not_query_context"),

    # 退回「无条件沿用上一张表」⇒「有哪几张表」重新变成上一张表的字段卡
    ("M3 追问不判主语就沿用上一张表", "src/octoever/api/routes_query.py",
     "    if not named_table and conversation_id and _is_table_followup(question):\n",
     "    if not named_table and conversation_id:\n",
     "tests/test_meta_named_table.py::test_follow_up_list_phrasings_do_not_inherit_previous_table"),

    # 反向：判据永远为假 ⇒「所有列返回给我看看」丢掉上文表名（回到最初的报障）
    ("M4 追问永远不沿用（丢失上文表名）", "src/octoever/api/routes_query.py",
     "    if not q:\n        return False\n",
     "    if not q or True:\n        return False\n",
     "tests/test_meta_named_table.py::test_meta_turn_is_persisted_and_follow_up_keeps_the_table"),

    # 上下文摘要退回纯 explanation ⇒ 表名丢了，「这张表」在 SQL 路径里认不出是谁
    ("M5 上下文摘要丢掉表名", "src/octoever/api/routes_query.py",
     """                key_insight=(f"表结构问答：{ref_table}（{len(result.get('rows') or [])} 个字段）"
                             if ref_table else (result.get("explanation") or "")[:200]),\n""",
     """                key_insight=(result.get("explanation") or "")[:200],\n""",
     "tests/test_meta_named_table.py::test_meta_turn_is_persisted_and_follow_up_keeps_the_table"),

    # 去掉「句中有表 = 另有所指」这条 ⇒「嫌疑人的表」又被当成 case_info 的追问
    ("M6 业务表名被当成上一张表", "src/octoever/api/routes_query.py",
     '    if "表" in q:\n        return False\n',
     '    if False:\n        return False\n',
     "tests/test_meta_named_table.py::test_business_named_table_is_not_the_previous_table"),

    # 降级路径被写死成无条件 ⇒ 模型判出的受害人表又被上一张顶掉
    ("M7 上一张表无条件顶掉模型判定", "src/octoever/api/routes_query.py",
     "    elif prev_table and not single_table and not table_descriptions:\n",
     "    elif prev_table:\n",
     "tests/test_meta_named_table.py::test_business_named_table_follows_the_model_not_the_previous_table"),

    # 线索不进提示词 ⇒ 模型看不到上文，「所有字段返回给我看看」这类真追问会回全库清单
    ("M8 上一张表的线索不进提示词", "src/octoever/api/routes_query.py",
     '    return f"{question}\\n\\n" + "\\n".join(hint)\n',
     "    return question\n",
     "tests/test_meta_named_table.py::test_business_named_table_follows_the_model_not_the_previous_table"),

    # 线索只认问题里的裸表名 ⇒ 业务说法判出的表在下一句裸追问时丢了
    ("M9 上文表名不从 key_insight 取", "src/octoever/api/routes_query.py",
     '            m = re.match(r"表结构问答：(\\S+?)（", getattr(turn, "key_insight", "") or "")\n',
     '            m = None and re.match(r"表结构问答：(\\S+?)（", getattr(turn, "key_insight", "") or "")\n',
     "tests/test_meta_named_table.py::test_bare_follow_up_keeps_a_table_resolved_from_a_business_name"),

    # 认表函数写了但没接线 ⇒ 模型一挂就退回"沿用上一张表"（装置齐、判据失效）
    ("M10 注释认表没接线", "src/octoever/api/routes_query.py",
     "        named_table, table_basis = resolve_table_by_comment(question, tables)\n",
     '        named_table, table_basis = "", ""\n',
     "tests/test_meta_named_table.py::test_business_name_resolves_from_comments_even_without_llm"),
]
