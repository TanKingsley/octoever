"""意图分类测试。"""
import pytest
from octoever.api.pipeline import _classify_intent


class TestIntentClassification:
    async def test_meta_table_list(self):
        assert await _classify_intent("有哪些表") == "meta"
        assert await _classify_intent("显示所有表") == "meta"
        assert await _classify_intent("数据库有哪些表") == "meta"

    async def test_meta_table_info(self):
        assert await _classify_intent("users表结构") == "meta"
        assert await _classify_intent("orders表有哪些字段") == "meta"
        assert await _classify_intent("表都有哪些信息") == "meta"

    async def test_meta_table_purpose(self):
        assert await _classify_intent("orders表是干嘛的") == "meta"
        assert await _classify_intent("目前一共有几张表") == "meta"

    async def test_meta_column_questions_without_table_name(self):
        """不提表名的列问题（追问）也要**正则**判出来，别全靠 LLM 兜底。"""
        assert await _classify_intent("看看有哪些字段") == "meta"
        assert await _classify_intent("都有哪些列") == "meta"
        assert await _classify_intent("目前库里存在哪些表") == "meta"
        assert await _classify_intent("都有什么表") == "meta"

    async def test_data_sample_goes_to_query_not_meta(self):
        """要的是**行**，不是字段表。

        元数据正则里有「…表…(数据|内容|信息)…」，不先拦就会把取数问题判成 meta：
        用户问「看下这张表前五行数据」，系统回一屏字段。
        """
        assert await _classify_intent("看下这张表前五行数据") == "query"
        assert await _classify_intent("给我看看样例数据") == "query"
        # ⛔ 别放宽成「表 + 数据」就算取数：这句更可能只是想看结构
        assert await _classify_intent("这个表有哪些数据") == "meta"

    async def test_table_correction_sentence_is_meta_not_edit(self):
        """用户原话：「我想看下受害人里面主要有什么字段」答成了嫌疑人的表，接着补一句
        「我说的是受害人那张表」。

        这句脱离上文读不通，正则不认 ⇒ LLM 兜底判成 edit ⇒ 走迭代编辑模式，
        把上一条 SQL 的结果再端一遍（实测答的是上一问的性别分布）。
        句中有「表」+ 纠正措辞 ⇒ 元数据问答。
        """
        assert await _classify_intent("我说的是受害人那张表") == "meta"
        assert await _classify_intent("我问的是涉案账户那张表") == "meta"
        assert await _classify_intent("不是这张表，是受害人") == "meta"
        # ⚠️ 要的是**行**的纠正句不算元数据（别把编辑/取数抢成 meta）。
        # 注意「…表的数据」本来就归元数据正则管（既有设计：「这个表有哪些数据」= 想看结构）。
        assert await _classify_intent("我说的是那张表的记录") != "meta"
        assert await _classify_intent("我说的是上个月的数据") != "meta"

    async def test_edit_instructions(self):
        assert await _classify_intent("只看上个月的") == "edit"
        assert await _classify_intent("按金额排序") == "edit"
        assert await _classify_intent("加上status条件") == "edit"
        assert await _classify_intent("不要新疆的") == "edit"
        # ⚠️ 「只要前 5 条」含「前 N 条」，但它是**编辑**（改上一条 SQL），不许被取数规则抢走
        assert await _classify_intent("只要前5条") == "edit"

    async def test_chat(self):
        assert await _classify_intent("你好") == "chat"

    async def test_query_default(self):
        assert await _classify_intent("查询本月销售额") == "query"


# ═══════════════════════════════════════════════════════════
# 变异装置（`.venv/bin/python scripts/mutate.py tests/test_intent.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    # 取数规则整条失效 ⇒「看下这张表前五行数据」被元数据正则吞掉，问数据答字段
    ("I1 取数问句不先于元数据拦截", "src/octoever/api/pipeline.py",
     '    if not re.match(r"^(只要|仅要|仅看|只看|限制|去掉|加上|不要|去除|移除)", ql) and re.search(\n',
     '    if False and re.search(\n',
     "tests/test_intent.py::TestIntentClassification::test_data_sample_goes_to_query_not_meta"),

    # 去掉编辑前缀豁免 ⇒「只要前 5 条」被当成取数新查询（丢掉「改上一条 SQL」的语义）
    ("I2 取数规则抢走编辑指令", "src/octoever/api/pipeline.py",
     '    if not re.match(r"^(只要|仅要|仅看|只看|限制|去掉|加上|不要|去除|移除)", ql) and re.search(\n',
     '    if re.search(\n',
     "tests/test_intent.py::TestIntentClassification::test_edit_instructions"),

    # 去掉纠正句规则 ⇒「我说的是受害人那张表」回落 LLM 兜底 → edit → 重放上一条 SQL
    ("I3 点名纠正句被当成编辑", "src/octoever/api/pipeline.py",
     '    if "表" in ql and re.search(\n',
     '    if False and re.search(\n',
     "tests/test_intent.py::TestIntentClassification::test_table_correction_sentence_is_meta_not_edit"),
]
