"""时间智能检测测试。"""
from octoever.utils.time_resolver import has_time_expression


class TestTimeDetection:
    def test_has_relative_time(self):
        assert has_time_expression("上个月销售额")
        assert has_time_expression("本周新增用户")
        assert has_time_expression("最近7天")

    def test_has_absolute_date(self):
        assert has_time_expression("2024年1月")
        assert has_time_expression("from 2024-01 to 2024-03")

    def test_has_quarter(self):
        assert has_time_expression("Q1的销售额")
        assert has_time_expression("上半年总结")

    def test_has_comparison(self):
        assert has_time_expression("同比去年")
        assert has_time_expression("YTD统计")

    def test_no_time(self):
        assert not has_time_expression("查询所有用户")
        assert not has_time_expression("统计订单金额")
