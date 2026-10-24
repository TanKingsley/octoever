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

    def __init__(self, base_url: str = "http://localhost:8000", token: str = "",
                 api_key: str = ""):
        """`token` 与 `api_key` 二选一：

        - JWT（人 / 会话）→ `Authorization: Bearer <token>`，或先 `login()`；
        - API Key（机器集成）→ `X-API-Key: <key>`，服务端按 key 的 scopes 收窄可调端点
          （`metrics:read` / `query` / `assets:read`；空 scopes = 不限制）。
        """
        self.base_url = base_url.rstrip("/")
        self._s = requests.Session()
        if token:
            self._s.headers["Authorization"] = f"Bearer {token}"
        if api_key:
            self._s.headers["X-API-Key"] = api_key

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

    # ── 指标服务 ──

    @property
    def metrics(self) -> _Metrics:
        """按指标取数（服务端从语义层生成 SQL，调用方不拼 SQL）。"""
        return _Metrics(self)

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


class _Metrics:
    """指标服务（`/api/v1/metrics`）。

    服务端做三件事：口径 SQL 由 `Metric.expr` 生成（调用方给不了 SQL）、
    行级权限注入、出口脱敏。所以这里**没有**「传 SQL」的入口，这是有意的。
    """

    def __init__(self, c: Client): self._c = c

    def list(self, q: str = "", category: str = "") -> dict:
        """列出当前凭据**可见**的指标（不含 `expr`，只含人话口径与元数据）。

        返回 `{"metrics": [...], "count": n}`；按 `(category, name, id)` 排序。
        """
        params = {k: v for k, v in (("q", q), ("category", category)) if v}
        return self._c._get("/api/v1/metrics", params=params).json()

    def query(self, metric: str, **kwargs) -> dict:
        """按指标取数。

        `metric` 可传指标 id 或名称（大小写不敏感）。可选：
        `dimensions` / `filters` / `time_range` / `limit` /
        `datasource_id` / `db_name` / `db_names`。
        返回列 / 行 / 实际执行的 SQL / 行级权限与脱敏命中摘要。
        """
        return self._c._post("/api/v1/metrics/query",
                             json={"metric": metric, **kwargs}).json()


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
