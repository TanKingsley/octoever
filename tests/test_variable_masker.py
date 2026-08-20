"""
变量掩码器测试 —— 覆盖掩码、提取、替换、安全校验。
"""

import pytest

from octoever.cache.variable_masker import VariableMasker


class TestMask:
    """掩码功能测试。"""

    @pytest.fixture
    def masker(self):
        return VariableMasker()

    def test_mask_date(self, masker):
        masked, m = masker.mask("查询2024-06-22的订单")
        assert "DATE_0" in masked
        assert m["DATE_0"] == "2024-06-22"

    def test_mask_number(self, masker):
        masked, m = masker.mask("金额大于100的用户")
        assert "NUM_0" in masked
        assert m["NUM_0"] == "100"

    def test_mask_string(self, masker):
        masked, m = masker.mask("查询'张三'的订单")
        assert "STR_0" in masked
        assert m["STR_0"] == "'张三'"

    def test_mask_time_expression(self, masker):
        masked, m = masker.mask("查询昨天的订单")
        assert "TIME_0" in masked
        assert m["TIME_0"] == "昨天"

    def test_mask_multiple_variables(self, masker):
        masked, m = masker.mask("查询2024-06-22金额大于100的'张三'订单")
        assert "DATE_0" in masked
        assert "NUM_0" in masked
        assert "STR_0" in masked
        assert len(m) >= 3

    def test_mask_no_variables(self, masker):
        masked, m = masker.mask("统计每个部门的员工人数")
        assert masked == "统计每个部门的员工人数"
        assert m == {}

    def test_mask_english_number(self, masker):
        masked, m = masker.mask("price > 99.9")
        assert "NUM_0" in masked
        assert m["NUM_0"] == "99.9"

    def test_mask_identifier_internal_digit_not_masked(self, masker):
        """标识符内嵌数字不掩码：risk_level_2 的 2 是字段名一部分，掩掉会与
        risk_level_3 碰撞产生错误缓存命中。"""
        masked, m = masker.mask("查询risk_level_2大于100的记录")
        assert "risk_level_2" in masked
        assert "NUM_0" in masked
        assert m["NUM_0"] == "100"
        assert len(m) == 1

    def test_mask_number_adjacent_to_letter_not_masked(self, masker):
        """汉字/空白旁的数值照常掩码（不受新守卫影响）。"""
        masked, m = masker.mask("近3个月金额前10名")
        # 3 跟在汉字「近」后、10 跟在「前」后，都不是标识符内嵌 —— 都仍需掩码。
        # 编号从右往左（reversed 替换），所以右侧的 10 是 NUM_0、左侧的 3 是 NUM_1。
        assert "NUM_0" in masked
        assert "NUM_1" in masked
        assert m["NUM_0"] == "10"
        assert m["NUM_1"] == "3"


class TestExtractVariables:
    """变量提取测试。"""

    @pytest.fixture
    def masker(self):
        return VariableMasker()

    def test_extract_date(self, masker):
        vars_ = masker.extract_variables("从2024-01-01到2024-06-22")
        assert "DATE" in vars_
        assert len(vars_["DATE"]) == 2

    def test_extract_numbers(self, masker):
        vars_ = masker.extract_variables("金额在100到500之间")
        assert "NUM" in vars_
        assert vars_["NUM"] == ["100", "500"]

    def test_extract_empty(self, masker):
        vars_ = masker.extract_variables("统计员工数")
        assert vars_ == {}


class TestCompatibility:
    """变量兼容性检查。"""

    @pytest.fixture
    def masker(self):
        return VariableMasker()

    def test_identical_structure(self, masker):
        a = {"NUM_0": "100", "STR_0": "'张三'"}
        b = {"NUM_0": "500", "STR_0": "'李四'"}
        assert masker.is_compatible(a, b) is True

    def test_different_structure(self, masker):
        a = {"NUM_0": "100"}
        b = {"NUM_0": "100", "STR_0": "'张三'"}
        assert masker.is_compatible(a, b) is False

    def test_empty_maps(self, masker):
        assert masker.is_compatible({}, {}) is False


class TestSubstitute:
    """变量替换测试。"""

    @pytest.fixture
    def masker(self):
        return VariableMasker()

    def test_substitute_number(self, masker):
        sql = masker.substitute(
            "SELECT * FROM orders WHERE amount > 100",
            {"NUM_0": "100"},
            {"NUM_0": "500"},
        )
        assert sql is not None
        assert "amount > 500" in sql

    def test_substitute_string(self, masker):
        sql = masker.substitute(
            "SELECT * FROM users WHERE name = '张三'",
            {"STR_0": "'张三'"},
            {"STR_0": "'李四'"},
        )
        assert sql is not None
        assert "'李四'" in sql

    def test_substitute_date(self, masker):
        sql = masker.substitute(
            "SELECT * FROM orders WHERE date = '2024-06-22'",
            {"DATE_0": "2024-06-22"},
            {"DATE_0": "2024-06-21"},
        )
        assert sql is not None
        assert "2024-06-21" in sql

    def test_substitute_multiple(self, masker):
        sql = masker.substitute(
            "SELECT * FROM orders WHERE amount > 100 AND date = '2024-06-22'",
            {"NUM_0": "100", "DATE_0": "2024-06-22"},
            {"NUM_0": "500", "DATE_0": "2024-06-21"},
        )
        assert sql is not None
        assert "amount > 500" in sql
        assert "2024-06-21" in sql

    def test_substitute_incompatible(self, masker):
        sql = masker.substitute(
            "SELECT * FROM orders WHERE amount > 100",
            {"NUM_0": "100"},
            {"NUM_0": "500", "STR_0": "'test'"},
        )
        assert sql is None

    def test_substitute_sql_injection_blocked(self, masker):
        sql = masker.substitute(
            "SELECT * FROM users WHERE name = '张三'",
            {"STR_0": "'张三'"},
            {"STR_0": "'; DROP TABLE users; --"},
        )
        assert sql is None

    def test_substitute_time_returns_none(self, masker):
        sql = masker.substitute(
            "SELECT * FROM orders WHERE date = '2024-06-22'",
            {"TIME_0": "昨天"},
            {"TIME_0": "前天"},
        )
        assert sql is None

    def test_substitute_validates_result(self, masker):
        sql = masker.substitute(
            "SELECT * FROM orders WHERE amount > 100",
            {"NUM_0": "100"},
            {"NUM_0": "200; DROP TABLE orders; --"},
        )
        assert sql is None

    def test_substitute_multiple_numbers_no_cross_pollution(self, masker):
        """多值交叉替换不互相污染：Q1(金额100/数量200) 命中 Q2(金额200/数量100)，
        单趟替换必须各自落到正确阈值。"""
        sql = masker.substitute(
            "SELECT * FROM t WHERE amount > 200 AND quantity > 100",
            {"NUM_0": "200", "NUM_1": "100"},
            {"NUM_0": "100", "NUM_1": "200"},
        )
        assert sql is not None
        assert sql == "SELECT * FROM t WHERE amount > 100 AND quantity > 200"

    def test_substitute_value_is_prefix_of_another(self, masker):
        """旧值互为前缀（100 与 1000）时，数字边界防止误替换。"""
        sql = masker.substitute(
            "SELECT * FROM t WHERE a > 1000 AND b > 100",
            {"NUM_0": "100", "NUM_1": "1000"},
            {"NUM_0": "500", "NUM_1": "800"},
        )
        assert sql is not None
        assert sql == "SELECT * FROM t WHERE a > 800 AND b > 500"
