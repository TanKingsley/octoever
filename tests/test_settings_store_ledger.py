"""settings_store 巡检去重账本测试 —— D10：配置覆盖与去重账本语义分离 + 强制前缀。

覆盖：
- ledger_key 拼装（带/不带租户、缺 scope/day 拒绝）；
- is_marked/mark 读写闭环（与配置覆盖同表，get_override 直读可见）；
- 前缀守卫：非 `crawl_patrol:` 前缀读写抛 ValueError（防把配置覆盖键当账本读）。

conftest 已把 meta 库重定向临时 SQLite 并在每测前清空（platform_settings 表
create_all 建好），PlatformSetting 无 FK，无需租户行即可读写。
"""

import pytest

from octoever.utils.settings_store import get_override, is_marked, ledger_key, mark


class TestLedgerKey:
    def test_with_tenant(self):
        assert ledger_key("quota", "default", "2026-08-31") == "crawl_patrol:quota:default:2026-08-31"

    def test_platform_level_no_tenant(self):
        assert ledger_key("disk", None, "2026-08-31") == "crawl_patrol:disk:2026-08-31"

    def test_rejects_empty_scope_or_day(self):
        with pytest.raises(ValueError):
            ledger_key("", None, "2026-08-31")
        with pytest.raises(ValueError):
            ledger_key("quota", None, "")


class TestLedgerRoundtrip:
    def test_mark_then_is_marked(self):
        key = ledger_key("quota", "default", "2026-08-31")
        assert is_marked(key) is False
        mark(key)
        assert is_marked(key) is True
        assert get_override(key) == "1"  # 与配置覆盖共用一张表，直读可见

    def test_keys_isolated_by_day_and_tenant(self):
        mark(ledger_key("quota", "default", "2026-08-31"))
        assert is_marked(ledger_key("quota", "default", "2026-09-01")) is False
        assert is_marked(ledger_key("quota", "other", "2026-08-31")) is False


class TestPrefixGuard:
    def test_is_marked_rejects_config_key(self):
        with pytest.raises(ValueError):
            is_marked("crawl_extraction_link")  # 配置覆盖键不可当账本读

    def test_mark_rejects_config_key(self):
        with pytest.raises(ValueError):
            mark("crawl_extraction_link")
