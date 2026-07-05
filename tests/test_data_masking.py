"""数据脱敏测试 —— 自动检测 + 规则匹配 + 脱敏应用。"""

import tempfile
from pathlib import Path

import pytest

from octoever.utils.data_masking import MASK_RULES, DataMasker


@pytest.fixture
def masker():
    """创建脱敏器实例（使用临时文件）。"""
    import threading
    tmpdir = tempfile.mkdtemp()
    data_dir = Path(tmpdir) / "data" / "default"
    data_dir.mkdir(parents=True, exist_ok=True)
    m = DataMasker.__new__(DataMasker)
    m._path = data_dir / "masking.json"
    m._lock = threading.Lock()
    m._config = {}
    m._loaded = True
    return m


class TestAutoDetectByName:
    def test_detect_phone_by_column_name(self, masker):
        detected = masker.auto_detect(["mobile_phone"], [["13800138000"]])
        assert "mobile_phone" in detected
        assert detected["mobile_phone"] == "手机号"

    def test_detect_id_card_by_column_name(self, masker):
        detected = masker.auto_detect(["idcard_no"], [["110101199001011234"]])
        assert "idcard_no" in detected
        assert detected["idcard_no"] == "身份证"

    def test_detect_email_by_column_name(self, masker):
        detected = masker.auto_detect(["user_email"], [["test@example.com"]])
        assert "user_email" in detected
        assert detected["user_email"] == "邮箱"

    def test_detect_chinese_column_name(self, masker):
        detected = masker.auto_detect(["手机号码"], [["13912345678"]])
        assert "手机号码" in detected

    def test_no_match_for_normal_column(self, masker):
        detected = masker.auto_detect(["item_description"], [["Widget A"], ["Widget B"], ["Widget C"]])
        assert "item_description" not in detected


class TestAutoDetectByValue:
    def test_detect_phone_by_value_pattern(self, masker):
        # Column name doesn't hint at phone, but values match phone regex
        samples = [["13800138000"], ["13900139000"], ["13700137000"]]
        detected = masker.auto_detect(["contact"], samples * 10)
        assert detected.get("contact") == "手机号"

    def test_detect_id_card_by_value(self, masker):
        samples = [["110101199001011234"], ["110101199002022345"], ["110101199003033456"]]
        detected = masker.auto_detect(["info"], samples * 10)
        assert detected.get("info") == "身份证"

    def test_requires_60_percent_match(self, masker):
        # Only 1 of 3 rows matches phone pattern → should NOT trigger
        samples = [["13800138000"], ["not a phone"], ["random text"]]
        detected = masker.auto_detect(["col"], samples)
        assert "col" not in detected

    def test_empty_input(self, masker):
        assert masker.auto_detect([], []) == {}
        assert masker.auto_detect(["a"], []) == {}


class TestApplyMasking:
    def test_apply_phone_masking(self, masker):
        columns = ["name", "phone"]
        rows = [["Alice", "13800138000"]]
        result = masker.apply(columns, rows)
        # Should auto-detect and mask phone
        assert result[0][1] != "13800138000"

    def test_apply_preserves_unmasked(self, masker):
        columns = ["id", "name"]
        rows = [[1, "Alice"]]
        result = masker.apply(columns, rows)
        assert result[0][0] == 1
        assert result[0][1] == "Alice"

    def test_apply_with_empty(self, masker):
        assert masker.apply([], []) == []


class TestMaskRules:
    def test_all_rules_have_pattern(self):
        for name, keywords, pattern, func in MASK_RULES:
            assert isinstance(name, str) and name
            assert isinstance(keywords, list) and len(keywords) > 0
            assert isinstance(pattern, str) and pattern

    def test_phone_mask_function(self):
        _, _, _, fn = MASK_RULES[0]
        result = fn("13800138000")
        assert "*" in result
        assert result[:3] == "138"
        assert result[-4:] == "8000"

    def test_id_card_mask_function(self):
        _, _, _, fn = MASK_RULES[1]
        result = fn("110101199001011234")
        assert result[:6] == "110101"
        assert result[-4:] == "1234"

    def test_email_mask_function(self):
        _, _, _, fn = MASK_RULES[2]
        result = fn("alice@example.com")
        assert "@" in result
        assert "example.com" in result
