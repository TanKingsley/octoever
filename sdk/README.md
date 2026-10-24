# OctoEver Python SDK

轻量 HTTP 客户端，一行代码查询数据库。

## 安装

```bash
pip install octoever-client
```

## 快速开始

```python
from octoever_sdk import Client

# 连接 + 登录
client = Client("http://your-server:8000")
client.login("admin", "admin123")

# 自然语言查询
result = client.ask("本月销售额前十的产品")
print(result["sql"])
print(result["rows"])

# 流式查询（实时进度）
for evt in client.stream_ask("统计各状态案件数量"):
    print(evt["stage"], evt)

# 查看表结构
schema = client.schema()
preview = client.preview_table("orders")
health = client.health()
```

## 指标服务（机器集成推荐）

不让调用方拼 SQL：指标口径由服务端语义层维护（`expr / default_table / default_filter`），
取数时自动做**行级权限注入 → 成本防护 → 出口脱敏**。

```python
from octoever_sdk import Client

# 机器凭据：X-API-Key。scopes 为空 = 不限制；
# 收窄后只能调映射过的端点（metrics:read / query / assets:read）。
client = Client("https://your-server", api_key="oct_...")

for m in client.metrics.list()["metrics"]:          # 只见当前凭据可见的指标
    print(m["id"], m["name"], m["definition"])

data = client.metrics.query(
    "sales_amount",
    dimensions=["region"],
    time_range={"field": "order_date", "start": "2026-10-01", "end": "2026-10-25"},
    limit=100,
)
print(data["columns"], data["rows"], data["masked_columns"])
```

> 列表**不下发** `expr`：SQL 是服务端的实现细节，要数就调 `query`。

## DML 增删改

```python
# admin 直接执行
client.dml.execute("UPDATE cases SET status='done' WHERE id=1")
client.dml.execute("ALTER TABLE cases ADD COLUMN remark VARCHAR(255)")

# 非 admin 提交审批
client.dml.submit("删除张三", "DELETE FROM users WHERE name='张三'")
```

## 依赖

仅 `requests >= 2.28`，零其他依赖。
