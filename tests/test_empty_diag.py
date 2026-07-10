"""空结果诊断测试。"""
import json
from octoever.confidence.empty_diagnoser import diagnose


class TestEmptyDiagnosis:
    async def test_diagnose_returns_cards_format(self):
        result = await diagnose(
            question="查询金额大于1000的订单",
            sql="SELECT * FROM orders WHERE amount > 1000 AND status = 'pending'",
            columns=["id", "amount", "status"],
            schema_text="[orders]: id PK, amount DECIMAL, status VARCHAR",
            row_count=0,
        )
        data = json.loads(result)
        assert "cards" in data
        assert isinstance(data["cards"], list)
        assert len(data["cards"]) >= 2  # 至少 2 张卡片

    async def test_no_diagnose_when_rows(self):
        result = await diagnose(
            question="test", sql="SELECT 1", columns=[], schema_text="",
            row_count=5,
        )
        assert result == ""
