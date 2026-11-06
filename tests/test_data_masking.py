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


class TestAutoDetectTightening:
    """🆕 2026-11-06 用户报障：`region` 列（值「杭州市滨江区长河街」）被自动检测判成
    「地址」整列掩码，报告里的地图因此拿不到区域名。纯值正则会误伤中文分类列 ——
    2~4 个汉字算人名、任意长中文算地址。⇒ 只有**强格式**规则允许纯值判定。"""

    def test_short_chinese_category_is_not_a_name(self, masker):
        detected = masker.auto_detect(["区域"], [["西湖区"], ["余杭区"], ["上城区"]])
        assert detected == {}

    def test_chinese_category_is_not_an_address(self, masker):
        detected = masker.auto_detect(
            ["region"],
            [["杭州市滨江区长河街"], ["杭州市上城区笕桥街"], ["杭州市余杭区五常街"]])
        assert detected == {}

    def test_strong_format_still_detected_by_value(self, masker):
        # 手机号是强格式：列名无提示时仍按值判定（行为不变）
        assert masker.auto_detect(
            ["contact"], [["13800138000"], ["13900139000"], ["13700137000"]]
        ).get("contact") == "手机号"


class TestExemption:
    """🆕 列级「不脱敏」（`rule: "none"`）：只跳过自动检测，⛔ 不跳过分级闸门。"""

    def test_exempt_beats_column_name_detection(self, masker):
        masker._config = {"case_victim": {"phone": "none"}}
        out, rep = masker.apply_with_report(["phone"], [["13800138000"]], role_level=1)
        assert out[0][0] == "13800138000"
        assert rep.masked_columns == [] and rep.rules == {}

    def test_exempt_column_stays_out_of_the_audit_rules(self, masker):
        masker._config = {"t": {"region": "none", "phone": "手机号"}}
        out, rep = masker.apply_with_report(
            ["region", "phone"], [["杭州市滨江区", "13800138000"]], role_level=1)
        assert out[0][0] == "杭州市滨江区"          # 豁免 ⇒ 原值
        assert out[0][1] == "138****8000"           # 同一批里别的列照常脱敏
        assert rep.rules == {"phone": "手机号"}      # 🔴 「none」不是一条脱敏规则

    def test_exemption_does_not_bypass_the_level_gate(self, masker, monkeypatch):
        from octoever.utils import data_levels as dl

        class _Levels:
            def column_levels(self):
                return {"phone": "sensitive"}

        class _Policy:
            def get_policy(self):
                return {"sensitive": 100}

        monkeypatch.setattr(dl, "get_levels_store", lambda _t: _Levels())
        monkeypatch.setattr(dl, "get_policy_store", lambda _t: _Policy())
        masker._config = {"t": {"phone": "none"}}
        out, rep = masker.apply_with_report(["phone"], [["13800138000"]], role_level=10)
        assert out[0][0] != "13800138000"
        assert rep.masked_columns == ["phone"]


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


class TestMaskingConfigApi:
    """🆕 规则名必须可校验：拼错的名字以前会静默存下（脱敏时查不到函数 ⇒ 一个字节都不改，
    而审计里写着「配了这条规则」）。"""

    @pytest.fixture
    def client(self, tmp_path, monkeypatch):
        from types import SimpleNamespace

        import octoever.config as _config
        import octoever.utils.data_masking as dm

        monkeypatch.setattr(dm, "settings", SimpleNamespace(project_root=tmp_path))
        monkeypatch.setattr(dm, "_maskers", {})
        _config.settings.jwt_secret = "test-secret-for-mask-tests"
        from fastapi.testclient import TestClient

        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app

        UserStore().create("admin", "Admin@12345", "default", role="admin")
        tok = create_token("admin", "default", "admin")
        return TestClient(app, headers={"Authorization": f"Bearer {tok}"})

    def test_unknown_rule_400(self, client):
        r = client.post("/api/v1/masking/config",
                        json={"table": "t", "column": "c", "rule": "地址X"})
        assert r.status_code == 400

    def test_none_is_stored_as_an_exemption(self, client):
        r = client.post("/api/v1/masking/config",
                        json={"table": "t", "column": "region", "rule": "none"})
        assert r.status_code == 200, r.text
        assert client.get("/api/v1/masking/config").json() == {"t": {"region": "none"}}


# ═══════════════════════════════════════════════════════════
#  变异装置（`python scripts/mutate.py tests/test_data_masking.py`）
# ═══════════════════════════════════════════════════════════

MUTATIONS = [
    ("MD1 🔴 纯值正则重新给「姓名/地址」定罪 ⇒ 「盗窃」「西湖区」「region」被整列掩码",
     "src/octoever/utils/data_masking.py",
     '                    if rule_name not in VALUE_ONLY_RULES:\n'
     '                        continue\n',
     '',
     "tests/test_data_masking.py::TestAutoDetectTightening::test_chinese_category_is_not_an_address"),

    ("MD2 🔴 豁免列仍参与自动检测 ⇒ 选「不脱敏」等于没选",
     "src/octoever/utils/data_masking.py",
     'auto_rules = self._detect_auto(columns, rows, set(manual_rules) | set(level_rules))',
     'auto_rules = self._detect_auto(columns, rows, set(level_rules))',
     "tests/test_data_masking.py::TestExemption::test_exempt_beats_column_name_detection"),

    ("MD3 🔴 「不脱敏」把分级闸门也绕过去 ⇒ 已定级的列照样看见原值",
     "src/octoever/utils/data_masking.py",
     'if c not in manual_rules or c in exempt}',
     'if c not in manual_rules}',
     "tests/test_data_masking.py::TestExemption::test_exemption_does_not_bypass_the_level_gate"),

    ("MD4 🔴 规则名不校验 ⇒ 拼错的规则静默存下，审计写着「配了」而一个字节都没改",
     "src/octoever/api/routes_masking.py",
     '    if rule not in allowed:\n'
     '        raise HTTPException(status_code=400,\n',
     '    if False:\n'
     '        raise HTTPException(status_code=400,\n',
     "tests/test_data_masking.py::TestMaskingConfigApi::test_unknown_rule_400"),
]
