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
