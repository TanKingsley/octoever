"""
OctoEver Python SDK — 轻量 HTTP 客户端，覆盖所有公开 API。

用法:
    # 1. 导入
    from octoever_client import OctoEver

    # 2. 初始化（登录获取 token）
    client = OctoEver("http://localhost:8000")
    client.login("admin", "admin123")

    # 3. 查询
    result = client.ask("本月销售额前十的产品")
    print(result["sql"])
    print(result["rows"])

    # 4. 流式查询
    for event in client.stream_ask("统计各状态案件数量"):
        print(event)

    # 5. admin 直接执行 DML
    client.dml.execute("UPDATE cases SET status='done' WHERE id=1")

    # 6. 非 admin 提交审批
    client.dml.submit("把张三的记录删除", "DELETE FROM cases WHERE name='张三'")
"""

from __future__ import annotations

import json
import logging
from typing import Any, Generator

import requests

logger = logging.getLogger(__name__)


class OctoEver:
    """OctoEver NL2SQL 服务 HTTP 客户端。"""

    def __init__(self, base_url: str = "http://localhost:8000", token: str = ""):
        """初始化客户端。

        Args:
            base_url: OctoEver 服务地址
            token: JWT Bearer token（可后续通过 login() 获取）
        """
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._session = requests.Session()
        if token:
            self._session.headers["Authorization"] = f"Bearer {token}"

    # ── 认证 ──

    def login(self, username: str, password: str) -> dict:
        """登录获取 JWT Token，自动保存到 session。"""
        resp = self._post("/api/v1/auth/login", json={
            "username": username, "password": password,
        })
        data = resp.json()
        if resp.ok and data.get("token"):
            self.token = data["token"]
            self._session.headers["Authorization"] = f"Bearer {data['token']}"
        return data

    # ── 查询 ──

    def ask(self, question: str, execute: bool = True, **kwargs) -> dict:
        """自然语言查询 → SQL → 执行。"""
        body = {"question": question, "execute": execute, **kwargs}
        return self._post("/api/v1/query", json=body).json()

    def stream_ask(self, question: str, execute: bool = True, **kwargs) -> Generator[dict, None, None]:
        """SSE 流式查询，yield 每个事件。"""
        body = {"question": question, "execute": execute, **kwargs}
        resp = self._post("/api/v1/query/stream", json=body, stream=True)
        for line in resp.iter_lines():
            if line and line.startswith(b"data: "):
                try:
                    yield json.loads(line[6:])
                except json.JSONDecodeError:
                    pass

    def execute_sql(self, sql: str) -> dict:
        """直接执行 SQL。"""
        return self._post("/api/v1/execute", json={"sql": sql}).json()

    # ── Schema ──

    def schema(self) -> dict:
        """获取完整 Schema。"""
        return self._get("/api/v1/schema").json()

    def preview_table(self, table_name: str) -> dict:
        """预览表：列信息 + 样例数据。"""
        return self._get(f"/api/v1/schema/preview/{table_name}").json()

    def schema_profile(self, table: str | None = None) -> dict:
        """表画像：行数、NULL 比例等。"""
        params = {"table": table} if table else {}
        return self._get("/api/v1/schema/profile", params=params).json()

    # ── 系统 ──

    def health(self) -> dict:
        """健康检查。"""
        return self._get("/api/v1/health").json()

    def system(self) -> dict:
        """系统信息。"""
        return self._get("/api/v1/system").json()

    def cache_stats(self) -> dict:
        """缓存统计。"""
        return self._get("/api/v1/cache/stats").json()

    # ── DML 审批 ──

    @property
    def dml(self) -> "_DMLClient":
        return _DMLClient(self)

    # ── HTTP helpers ──

    def _get(self, path: str, **kwargs) -> requests.Response:
        url = f"{self.base_url}{path}"
        resp = self._session.get(url, **kwargs)
        return resp

    def _post(self, path: str, **kwargs) -> requests.Response:
        url = f"{self.base_url}{path}"
        kwargs.setdefault("timeout", 60)
        resp = self._session.post(url, **kwargs)
        return resp


class _DMLClient:
    """DML 增删改操作（需 admin 或审批）。"""

    def __init__(self, client: OctoEver):
        self._client = client

    def execute(self, sql: str, question: str = "") -> dict:
        """admin 直接执行 DML。"""
        return self._client._post("/api/v1/dml/execute", json={
            "sql": sql, "question": question,
        }).json()

    def submit(self, question: str, sql: str) -> dict:
        """提交审批。"""
        return self._client._post("/api/v1/dml/submit", json={
            "question": question, "sql": sql,
        }).json()

    def pending(self) -> list[dict]:
        """admin 查看待审批列表。"""
        return self._client._get("/api/v1/dml/pending").json()

    def history(self) -> list[dict]:
        """审批历史。"""
        return self._client._get("/api/v1/dml/history").json()

    def approve(self, entry_id: str) -> dict:
        """admin 通过审批并执行。"""
        return self._client._post(f"/api/v1/dml/{entry_id}/approve").json()

    def reject(self, entry_id: str) -> dict:
        """admin 拒绝审批。"""
        return self._client._post(f"/api/v1/dml/{entry_id}/reject").json()


# ── CLI 快捷入口 ──

if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("用法: python octoever_client.py <问题>")
        print("示例: python octoever_client.py '本月销售额'")
        sys.exit(1)

    client = OctoEver()
    question = " ".join(sys.argv[1:])
    print(f"🔍 查询: {question}")
    result = client.ask(question)
    if result.get("sql"):
        print(f"📝 SQL: {result['sql']}")
        if result.get("rows"):
            print(f"📊 结果: {len(result['rows'])} 行")
            for row in result["rows"][:10]:
                print("  ", row)
    else:
        print(f"❌ 错误: {result}")
