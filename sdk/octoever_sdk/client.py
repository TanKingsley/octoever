"""
OctoEver 轻量 HTTP 客户端 —— 覆盖查询、Schema、DML、审批等所有公开 API。
仅依赖 requests 库，零密钥，自行配置 token。
"""

from __future__ import annotations

import json
from typing import Generator

import requests


class Client:
    """OctoEver NL2SQL HTTP 客户端。"""

    def __init__(self, base_url: str = "http://localhost:8000", token: str = ""):
        self.base_url = base_url.rstrip("/")
        self._s = requests.Session()
        if token:
            self._s.headers["Authorization"] = f"Bearer {token}"

    # ── 认证 ──

    def login(self, username: str, password: str) -> dict:
        """登录获取 JWT，自动保存。"""
        r = self._post("/api/v1/auth/login", json={"username": username, "password": password})
        d = r.json()
        if r.ok and d.get("token"):
            self._s.headers["Authorization"] = f"Bearer {d['token']}"
        return d

    # ── 查询 ──

    def ask(self, question: str, execute: bool = True, **kwargs) -> dict:
        """自然语言 → SQL → 执行。"""
        return self._post("/api/v1/query", json={"question": question, "execute": execute, **kwargs}).json()

    def stream_ask(self, question: str, execute: bool = True, **kwargs) -> Generator[dict, None, None]:
        """SSE 流式查询，yield 每阶段事件。"""
        r = self._post("/api/v1/query/stream", json={"question": question, "execute": execute, **kwargs}, stream=True)
        for line in r.iter_lines():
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
        return self._get("/api/v1/schema").json()

    def preview_table(self, table: str) -> dict:
        """预览表：列 + 样例数据。"""
        return self._get(f"/api/v1/schema/preview/{table}").json()

    # ── 系统 ──

    def health(self) -> dict:
        return self._get("/api/v1/health").json()

    # ── DML 增删改 ──

    @property
    def dml(self) -> _DML:
        return _DML(self)

    # ── HTTP helpers ──

    def _get(self, path: str, **kw) -> requests.Response:
        return self._s.get(f"{self.base_url}{path}", **kw)

    def _post(self, path: str, **kw) -> requests.Response:
        kw.setdefault("timeout", 60)
        return self._s.post(f"{self.base_url}{path}", **kw)


class _DML:
    def __init__(self, c: Client): self._c = c

    def execute(self, sql: str, question: str = "") -> dict:
        """admin 直接执行增删改。"""
        return self._c._post("/api/v1/dml/execute", json={"sql": sql, "question": question}).json()

    def submit(self, question: str, sql: str) -> dict:
        """提交审批。"""
        return self._c._post("/api/v1/dml/submit", json={"question": question, "sql": sql}).json()

    def pending(self) -> list[dict]:
        return self._c._get("/api/v1/dml/pending").json()

    def approve(self, eid: str) -> dict:
        return self._c._post(f"/api/v1/dml/{eid}/approve").json()

    def reject(self, eid: str) -> dict:
        return self._c._post(f"/api/v1/dml/{eid}/reject").json()
