"""平台配置写面（V2a）：`platform_settings` 覆盖 → 内存单例 → 界面可改。

判据咬住四件会静默失效的事：

1. **能写的字段必须真的调用时读**：`writable` 是比 `hot` 更小的白名单；
   `hot` 只是候选（`rate_limit_*` / 巡检间隔 / 并发槽位都在 `hot` 之外或不能写）。
2. **全有或全无**：一批里有一条不合法 ⇒ 400，内存与库都不动。
   「只改了一半」比 400 难查得多。
3. **恢复默认回到覆盖前的快照**，⛔ 不是重新读 `.env`（那时来源早变了）。
4. **启动期应用失败不静默**：坏值留在库里，但只读面要能看见 `invalid`。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from octoever import settings_registry as R
from octoever.config import settings
from octoever.main import app
from octoever.utils import settings_overrides as so
from octoever.utils.settings_store import delete_override, get_override, set_override

JWT_SECRET = "test-secret-for-settings-overrides-0123456789"
URL = "/api/v1/admin/platform-settings"

#: 本文件会改到内存的字段；用到的都列在这里，autouse fixture 负责还原。
TOUCHED = ["stats_top_tables_limit", "sql_timeout", "sso_client_secret", "llm_models"]

#: 测试用根钥（V4a）。**别用真实值**：它只在本文件内派生加解密。
SECRET_KEY = "test-platform-secret-key-0123456789"

SPECS = R.build_registry(list(type(settings).model_fields))


def _field(body: dict, name: str) -> dict:
    for group in body["groups"]:
        for sub in group["subgroups"]:
            for f in sub["fields"]:
                if f["name"] == name:
                    return f
    raise AssertionError(f"回显里没有 {name}")


@pytest.fixture(autouse=True)
def _clean_state():
    """内存 + 库都还原。⛔ 别只删库：内存里改过的值会让下一条用例红得莫名其妙。"""
    snap = {n: getattr(settings, n) for n in TOUCHED}
    for name in TOUCHED:
        delete_override(name)
    yield
    for name in TOUCHED:
        delete_override(name)
        setattr(settings, name, snap[name])


def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('sa_cfgw', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('admin_cfgw', 'admin')}"})


# ── 白名单 ──────────────────────────────────────────────────

def test_可写字段必须是hot或钩子_凭据另走白名单():
    writable = [s for s in SPECS.values() if s.writable]
    assert len(writable) >= 70, "写面白名单不该是空的"
    for spec in writable:
        # 凭据（V4a）只能出现在 `_SECRET_WRITABLE`：它们值加密落库、不回显、审计不记值。
        if spec.secret:
            assert spec.name in R._SECRET_WRITABLE, \
                f"{spec.name} 是凭据却可写，但没登记在 _SECRET_WRITABLE"
            continue
        # 要么读点在调用时（hot），要么登记了**写后钩子**（`_HOOKS`，如 chroma 重建客户端）。
        # ⛔ 别只按 "writable ⇒ hot" 判：那样会把"靠钩子才生效"的字段判成非法。
        assert spec.apply == "hot" or spec.name in so.HOOK_FIELDS, \
            f"{spec.name} 可写但既不是 hot、也没有写后钩子（档位 {spec.apply}）"


def test_可写凭据必须登记在_SECRET_WRITABLE():
    """反向也咬：**没登记的凭据一律不可写**（⛔ 别只放行，不关门）。"""
    for name in R._SECRET_WRITABLE:
        spec = SPECS[name]
        assert spec.secret is True, f"{name} 在凭据白名单里却没标 secret"
        assert spec.writable is True, f"{name} 在凭据白名单里却不可写"
        assert spec.apply == "hot", f"{name} 的可写前提是读点在调用时（档位 {spec.apply}）"
    for spec in SPECS.values():
        if spec.secret:
            assert spec.writable is (spec.name in R._SECRET_WRITABLE), \
                f"{spec.name} 的 secret/writable 组合没在闸门内"


def test_后台循环与运行起点字段一律不可写():
    """这些「看着是调一下就好」的参数，读点其实在**循环/任务起点**。

    放进来 ⇒ 界面绿字「立即可用」而实际要等重启/下一轮/下一次采集 ⇒ 本仓最不能
    接受的失败。⛔ 别按字段名猜，改这条之前先 grep 读点（理由写在 `_WRITABLE` 上方）。
    """
    for name in (
        # 后台循环：启动时算好 sleep(interval) + 判 enabled
        "cost_patrol_interval_seconds", "cost_patrol_log_interval_seconds",
        "api_key_patrol_enabled", "api_key_patrol_interval_seconds", "api_key_idle_days",
        "datasource_heartbeat_enabled", "datasource_heartbeat_interval_seconds",
        "agent_retention_days", "agent_retention_enabled", "agent_retention_interval_seconds",
        "audit_retention_days", "audit_retention_enabled", "audit_retention_interval_seconds",
        "mcp_ext_quota_warn_pct",          # 同上：在巡检轮里读
        # 采集：run 起点读一次 / 策略快照进 run 行
        "crawl_concurrency", "crawl_retry_max_retries",
        "crawl_retry_base_seconds", "crawl_retry_cap_seconds",
        # 混合读点：templates.py 是模块级常量，改了只生效一半
        "crawl_rate_per_min_default",
    ):
        assert SPECS[name].writable is False, f"{name} 不应可写（读点不在调用时）"


#: V2b/V3 新增：`name -> (填进输入框的串, 期望还原出的 typed 值)`
NEW_WRITABLE = {
    # 外部 MCP
    "mcp_ext_breaker_failures": ("9", 9),
    "mcp_ext_breaker_cooldown": ("45.5", 45.5),
    "mcp_ext_bulkhead_global": ("6", 6),
    "mcp_ext_bulkhead_per_tenant": ("3", 3),
    "mcp_ext_bulkhead_wait_timeout": ("2.5", 2.5),
    "mcp_ext_quota_daily_calls": ("500", 500),
    "mcp_ext_quota_per_server_calls": ("80", 80),
    "mcp_ext_connect_timeout": ("12.5", 12.5),
    "mcp_ext_read_timeout": ("33.0", 33.0),
    "mcp_ext_discovery_ttl": ("120.0", 120.0),
    # 采集：反爬 / 质量 / 日配额
    "crawl_anticrawl_enabled": ("true", True),
    "crawl_anticrawl_pause_threshold": ("7", 7),
    "crawl_anticrawl_pause_seconds": ("600", 600),
    "crawl_anticrawl_backoff_seconds": ("30", 30),
    "crawl_quality_min_text_len": ("80", 80),
    "crawl_quality_consecutive": ("5", 5),
    "crawl_quality_max_dedup_ratio": ("0.75", 0.75),
    "crawl_quality_ratio_enabled": ("true", True),
    "crawl_quality_min_ratio": ("0.2", 0.2),
    "crawl_quota_daily_pages": ("2000", 2000),
    # V3：安全与访问（SSO）+ 外部 MCP stdio + 语音侧车地址
    "sso_enabled": ("true", True),
    "sso_provider": ("feishu", "feishu"),
    "sso_oidc_issuer": ("https://idp.example.com", "https://idp.example.com"),
    "sso_client_id": ("cli_abc123", "cli_abc123"),
    "sso_redirect_uri": ("https://app.example.com/auth/sso/callback",
                         "https://app.example.com/auth/sso/callback"),
    "sso_scope": ("openid email profile", "openid email profile"),
    "sso_auto_create_user": ("false", False),
    "sso_default_role": ("viewer", "viewer"),
    "sso_default_tenant": ("default", "default"),
    "sso_email_domain": ("@corp.example.com", "@corp.example.com"),
    "sso_label": ("企业登录", "企业登录"),
    "asr_service_url": ("http://127.0.0.1:8003", "http://127.0.0.1:8003"),
    "mcp_ext_stdio_enabled": ("true", True),
    "mcp_ext_stdio_commands": ("npx;-y", "npx;-y"),
    "mcp_ext_stdio_concurrency": ("6", 6),
    # V3b：向量库（档位仍是 rebuild，靠写后钩子丢客户端）
    "chroma_server_host": ("chroma.internal", "chroma.internal"),
    "chroma_server_port": ("8100", 8100),
    "chroma_persist_dir": ("/tmp/chroma-v3b", "/tmp/chroma-v3b"),
}


def test_rebuild类字段仍不可写_直到有重建钩子():
    """V3 复核后**故意留在这里**的字段：读点被缓存/连接钉住，改了会"新旧混用"。

    ⛔ 别因为「它看起来只是个 URL」就放进来 —— 每条的具体卡点写在 `_REBUILD` 注释里
    （LLM 轻量实例缓存、embedding provider 缓存、chroma 模块级客户端、reranker 实例、
    ASR 识别器常驻、SMTP 被设置页盖住）。密钥类归 V4。
    """
    for name in (
        "embedding_provider", "embedding_model",
        # ⚠️ `chroma_*` 与 `llm_provider`/`openai_base_url`/`ollama_base_url` 已从这份名单
        # 移走：它们仍标 `rebuild`，但**登记了写后钩子**（chroma 丢共享客户端；
        # 三个 LLM 接入字段走 `_reset_llm_clients`）⇒ 可写，由下面那组钩子用例单独钉住。
        # ⛔ 别因为"它只是个 URL"就放开：没有钩子的一律留在这里。
        # `reranker_service_url` 也已移走（V4e，主应用侧两处缓存都能清）；
        # 型号/本地目录属侧车进程，仍留在这里。
        "reranker_model_name", "reranker_local_dir",
        "asr_model_kind", "asr_local_dir", "asr_num_threads",
        "smtp_host", "smtp_port", "smtp_username", "smtp_from_addr",
    ):
        assert SPECS[name].writable is False, f"{name} 不该可写（读点被缓存/连接钉住）"
        assert SPECS[name].apply == "rebuild", f"{name} 档位应仍是 rebuild"


@pytest.mark.parametrize("name", sorted(NEW_WRITABLE))
def test_白名单字段逐条能写能清(name):
    """逐条往返：写 ⇒ 内存与库都对；清 ⇒ 覆盖行消失、内存回快照。

    ⛔ 别只测一个代表字段 —— 类型（int/float/bool）与默认值各不相同，
    一条参数化用例比一份"我核过了"的注释结实。
    """
    raw, expected = NEW_WRITABLE[name]
    base = getattr(settings, name)
    try:
        so.set_values({name: raw})
        assert getattr(settings, name) == expected
        assert get_override(name) is not None, "写成功了却没落库"
        so.clear_value(name)
        assert get_override(name) is None
    finally:
        delete_override(name)
        setattr(settings, name, base)


def test_启动期读点一律不可写():
    """`restart`/`bootstrap`/`rebuild` 字段改了要么不生效、要么要重建连接 ⇒ 一律不开放。"""
    for name in ("rate_limit_per_minute", "log_format",
                 "database_url", "jwt_secret", "embedding_provider"):
        assert SPECS[name].writable is False, f"{name} 不该可写"


# ── 类型还原 ────────────────────────────────────────────────

def test_coerce_按字段注解还原():
    assert so.coerce("sql_timeout", "60") == 60
    assert so.coerce("query_cost_guard_enabled", "false") is False
    assert so.coerce("query_cost_guard_enabled", "true") is True
    assert so.coerce("fewshot_min_similarity", "0.25") == 0.25
    assert so.coerce("query_cost_guard_whitelist", "a,b") == "a,b"


def test_coerce_坏值抛InvalidValue():
    with pytest.raises(so.InvalidValue):
        so.coerce("sql_timeout", "十分钟")


def test_不可写字段拒绝在服务层():
    for name in ("rate_limit_per_minute", "embedding_provider", "no_such_field"):
        with pytest.raises(so.InvalidValue):
            so.set_values({name: "1"})


# ── 写 / 读 / 恢复 ─────────────────────────────────────────

def test_写入同时落库与内存_恢复默认回到快照():
    so.apply_overrides()              # 先确保基线已快照
    name = "stats_top_tables_limit"
    base = getattr(settings, name)

    value = so.set_values({name: "77"})
    assert value == {name: 77}
    assert getattr(settings, name) == 77
    assert get_override(name) == "77"

    restored = so.clear_value(name)
    assert restored == base
    assert getattr(settings, name) == base
    assert get_override(name) is None


def test_启动时应用覆盖():
    set_override("sql_timeout", "123")
    so.apply_overrides()
    assert settings.sql_timeout == 123


def test_启动期坏值不应用但留下原因():
    set_override("sql_timeout", "不是数字")
    before = settings.sql_timeout
    so.apply_overrides()
    assert settings.sql_timeout == before, "坏值不该改内存"
    assert "sql_timeout" in so.invalid_reasons()
    # 库里的行保留：删了管理员就再也看不到自己填错了什么
    assert get_override("sql_timeout") == "不是数字"


# ── API ────────────────────────────────────────────────────

def test_api_写入成功并留痕(sa_client, monkeypatch):
    calls: list[tuple] = []
    import octoever.utils.audit_log as audit_log
    monkeypatch.setattr(audit_log, "audit", lambda *a, **k: calls.append(a))

    r = sa_client.put(URL, json={"changes": {"sql_timeout": "60"}})
    assert r.status_code == 200, r.text
    assert r.json()["applied"] == {"sql_timeout": "60"}
    assert settings.sql_timeout == 60
    assert calls and calls[0][1] == "配置变更" and "sql_timeout" in calls[0][2]


def test_api_批量里有一条不合法则整批不落盘(sa_client):
    before = settings.sql_timeout
    r = sa_client.put(URL, json={"changes": {"sql_timeout": "10", "log_format": "json"}})
    assert r.status_code == 400, r.text
    assert settings.sql_timeout == before
    assert get_override("sql_timeout") is None, "整批失败时⛔ 不能留下半条覆盖"


def test_api_恢复默认(sa_client):
    so.set_values({"sql_timeout": "45"})
    r = sa_client.delete(f"{URL}/sql_timeout")
    assert r.status_code == 200, r.text
    assert get_override("sql_timeout") is None
    assert settings.sql_timeout != 45


def test_api_非超管不能写(admin_client):
    assert admin_client.put(URL, json={"changes": {"sql_timeout": "10"}}).status_code == 403
    assert admin_client.delete(f"{URL}/sql_timeout").status_code == 403


# ── 写后钩子（V3b） ────────────────────────────────────────

def test_写chroma后钩子丢弃共享客户端且一批只跑一次(monkeypatch):
    import octoever.chroma as cm

    monkeypatch.setattr(cm, "_client", object())   # 假装已经建过一个客户端
    notes = so.run_hooks(["chroma_server_host", "chroma_server_port", "sql_timeout"])
    assert cm._client is None, "钩子没丢客户端 ⇒ 下一次照样连旧地址"
    assert len(notes) == 1, "三个 chroma 字段共用一个钩子，一批只该出一条提示"
    assert "降级" in notes[0], "降级后果必须说出来（否则没人知道检索会退化成全表 DDL）"


def test_启动重放不跑写后钩子(monkeypatch):
    """`apply_overrides()` 在启动时跑：那时还没有客户端要重建。"""
    calls: list[int] = []
    base = settings.chroma_server_host
    set_override("chroma_server_host", "startup-host")
    try:
        monkeypatch.setitem(so._HOOKS, "chroma_server_host",
                            lambda: calls.append(1) or "不该出现")
        so.apply_overrides()
        assert settings.chroma_server_host == "startup-host"
        assert calls == [], "启动重放不该跑写后钩子"
    finally:
        delete_override("chroma_server_host")
        setattr(settings, "chroma_server_host", base)


def test_api_写chroma带回降级提示(sa_client):
    base = settings.chroma_server_port
    try:
        r = sa_client.put(URL, json={"changes": {"chroma_server_port": "8200"}})
        assert r.status_code == 200, r.text
        notes = r.json()["notes"]
        assert len(notes) == 1 and "Chroma" in notes[0]
        assert get_override("chroma_server_port") == "8200"
    finally:
        delete_override("chroma_server_port")
        setattr(settings, "chroma_server_port", base)


def test_钩子抛异常不影响已落地的写(sa_client, monkeypatch):
    """钩子是附属动作：它炸了也要回 200，但必须回一条红字 —— ⛔ 别静默。"""
    def boom():
        raise RuntimeError("reset 失败")

    base = settings.chroma_persist_dir
    try:
        monkeypatch.setitem(so._HOOKS, "chroma_persist_dir", boom)
        r = sa_client.put(URL, json={"changes": {"chroma_persist_dir": "/tmp/x"}})
        assert r.status_code == 200, r.text
        assert r.json()["applied"] == {"chroma_persist_dir": "/tmp/x"}
        assert any("写后处理失败" in n for n in r.json()["notes"])
        assert get_override("chroma_persist_dir") == "/tmp/x", "钩子失败不得回滚写入"
    finally:
        delete_override("chroma_persist_dir")
        setattr(settings, "chroma_persist_dir", base)


def test_api_回显带可写与invalid标记(sa_client):
    body = sa_client.get(URL).json()
    fields = {}
    for group in body["groups"]:
        for sub in group["subgroups"]:
            for f in sub["fields"]:
                fields[f["name"]] = f
    assert fields["sql_timeout"]["writable"] is True
    assert fields["rate_limit_per_minute"]["writable"] is False
    assert fields["openai_api_key"]["writable"] is True   # V4b：密钥改走加密写面
    assert fields["sso_client_secret"]["writable"] is True
    assert fields["sql_timeout"]["invalid"] == ""


# ── 密钥写面（V4a） ────────────────────────────────────────

def test_凭据加密落库_接口与审计都不回显(sa_client, monkeypatch):
    """这条一口气咬住四件事：密文落库、GET 不回显、审计不记值、重启能解密。"""
    from octoever.utils import secret_box  # noqa: F401  （确认模块可导入）
    calls: list[tuple] = []
    import octoever.utils.audit_log as audit_log
    monkeypatch.setattr(audit_log, "audit", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(settings, "platform_secret_key", SECRET_KEY)
    try:
        r = sa_client.put(URL, json={"changes": {"sso_client_secret": "S3CR3T-value"}})
        assert r.status_code == 200, r.text
        assert r.json()["applied"] == {"sso_client_secret": "已更新"}, \
            "响应不得回显凭据值"

        stored = get_override("sso_client_secret")
        assert stored and stored.startswith("enc:"), "落库必须是密文"
        assert "S3CR3T" not in stored
        assert settings.sso_client_secret == "S3CR3T-value", "内存里应是明文（读点要直接用）"

        assert calls and "S3CR3T" not in str(calls[0]), "审计里出现了凭据明文"

        f = _field(sa_client.get(URL).json(), "sso_client_secret")
        assert f["value"] == "", "GET 不得回显凭据（密文也不行）"
        assert f["has_value"] is True

        # 模拟重启：内存清空后按库里的密文重放
        setattr(settings, "sso_client_secret", "")
        so.apply_overrides()
        assert settings.sso_client_secret == "S3CR3T-value", "重启后解不开等于密钥丢了"
    finally:
        delete_override("sso_client_secret")
        setattr(settings, "sso_client_secret", "")


def test_缺根钥时密钥写面400_其余字段照常(sa_client, monkeypatch):
    monkeypatch.setattr(settings, "platform_secret_key", "")
    r = sa_client.put(URL, json={"changes": {"sso_client_secret": "x"}})
    assert r.status_code == 400, r.text
    assert "PLATFORM_SECRET_KEY" in r.json()["detail"]
    assert get_override("sso_client_secret") is None, "缺根钥时⛔ 不能留半条"
    # 其余字段不受影响
    assert sa_client.put(URL, json={"changes": {"sql_timeout": "47"}}).status_code == 200
    delete_override("sql_timeout")


def test_换根钥后旧密文不应用且保留行(monkeypatch):
    monkeypatch.setattr(settings, "platform_secret_key", SECRET_KEY)
    try:
        so.set_values({"sso_client_secret": "old-secret"})
        monkeypatch.setattr(settings, "platform_secret_key", "another-key-entirely")
        setattr(settings, "sso_client_secret", "")
        so.apply_overrides()
        assert settings.sso_client_secret == "", "错钥时必须 fail-closed，⛔ 不许乱应用"
        reason = so.invalid_reasons().get("sso_client_secret", "")
        assert "不匹配" in reason, f"原因要说清是根钥不匹配，实际：{reason!r}"
        assert get_override("sso_client_secret").startswith("enc:"), "行必须保留（删了就看不到错在哪）"
    finally:
        delete_override("sso_client_secret")
        setattr(settings, "sso_client_secret", "")


def test_明文存库的密钥行不应用(monkeypatch):
    monkeypatch.setattr(settings, "platform_secret_key", SECRET_KEY)
    set_override("sso_client_secret", "plain-secret")
    try:
        setattr(settings, "sso_client_secret", "")
        so.apply_overrides()
        assert settings.sso_client_secret == ""
        assert "明文" in so.invalid_reasons().get("sso_client_secret", "")
    finally:
        delete_override("sso_client_secret")
        setattr(settings, "sso_client_secret", "")


def test_密钥留空拒绝写(monkeypatch):
    monkeypatch.setattr(settings, "platform_secret_key", SECRET_KEY)
    with pytest.raises(so.InvalidValue):
        so.set_values({"sso_client_secret": "   "})
    assert get_override("sso_client_secret") is None


def test_api_恢复默认密钥不回显(sa_client, monkeypatch):
    monkeypatch.setattr(settings, "platform_secret_key", SECRET_KEY)
    try:
        assert sa_client.put(URL, json={"changes": {
            "sso_client_secret": "to-be-cleared"}}).status_code == 200
        r = sa_client.delete(f"{URL}/sso_client_secret")
        assert r.status_code == 200, r.text
        assert "to-be-cleared" not in r.text, "恢复默认的响应/审计不得带出旧值"
        assert r.json()["value"] == "已清除"
        assert get_override("sso_client_secret") is None
    finally:
        delete_override("sso_client_secret")
        setattr(settings, "sso_client_secret", "")


def test_容器字段按JSON落库():
    """`serialize` 对 dict/list 必须走 JSON：走 `str()` 的话重启 `coerce` 解不开，
    而且是**静默**的（值不生效、界面还显示已保存）。"""
    text = so.serialize({"HOME": "/tmp/octoever-mcp"})
    assert text == '{"HOME": "/tmp/octoever-mcp"}'
    assert so.coerce("mcp_ext_stdio_env", text) == {"HOME": "/tmp/octoever-mcp"}


# ── 密钥写面（V4b）：Key / Redis / stdio env ────────────────

def test_改APIKey丢弃客户端缓存且一批只跑一次():
    """6 处缓存逐个丢了才算生效：漏一处 = 主链路走新 Key、解读/嵌入/RAG 走旧 Key。"""
    import octoever.api.deps as deps

    base_engine = dict(deps._engine)
    base_emb = deps._embedding_provider
    try:
        deps._engine["stale"] = object()
        deps._embedding_provider = object()
        notes = so.run_hooks(["openai_api_key", "anthropic_api_key"])
        assert deps._engine == {}, "主生成引擎缓存没丢 ⇒ SQL 生成仍用旧 Key"
        assert deps._embedding_provider is None, "嵌入 provider 构造时把 Key 拷进实例"
        assert len(notes) == 1, "两个字段共用一个钩子，一批只该出一条提示"
        assert "下一次调用" in notes[0]
    finally:
        deps._engine.clear()
        deps._engine.update(base_engine)
        deps._embedding_provider = base_emb


def test_改模型接入地址也丢客户端缓存():
    """V4d：provider / base_url 的读点在客户端构造时 ⇒ 必须靠同一个钩子整体重建。

    漏一处就会"主链路走新端点、解读/嵌入/RAG 走旧端点"。`llm_models` 仍不可写
    （模型池有自己的写面，不开第二个真值源）。
    """
    import octoever.api.deps as deps
    import octoever.api.routes_query as rq

    assert SPECS["llm_provider"].writable and "llm_provider" in so.HOOK_FIELDS
    assert SPECS["openai_base_url"].writable and "openai_base_url" in so.HOOK_FIELDS
    assert SPECS["ollama_base_url"].writable and "ollama_base_url" in so.HOOK_FIELDS
    assert not SPECS["llm_models"].writable, "模型池有自己的写面"
    assert not SPECS["embedding_provider"].writable, "换模型 = 向量维度变，必须仍关"

    base_engine = dict(deps._engine)
    base_emb = deps._embedding_provider
    base_pool = rq._rag_pool_cache
    try:
        deps._engine["stale"] = object()
        deps._embedding_provider = object()
        rq._rag_pool_cache = ("old-models", object())
        notes = so.run_hooks(["llm_provider", "openai_base_url", "ollama_base_url"])
        assert deps._engine == {}, "主引擎没丢 ⇒ 仍走旧 provider/端点"
        assert deps._embedding_provider is None, "嵌入 provider 构造时把 base_url 拷进实例"
        assert rq._rag_pool_cache is None, "RAG 模型池只按 llm_models 快照失效，不会自己重建"
        assert len(notes) == 1, "三个字段共用一个钩子，一批只该出一条提示"
    finally:
        deps._engine.clear()
        deps._engine.update(base_engine)
        deps._embedding_provider = base_emb
        rq._rag_pool_cache = base_pool


def test_改重排地址丢弃两处重排客户端(monkeypatch):
    """V4e：`RerankerClient` 的 base_url 被两处缓存握着（租户 LRU + doc_store）。"""
    import threading

    import octoever.api.deps as deps
    import octoever.api.routes_query as rq
    import octoever.utils.doc_store as ds

    cleared: list[int] = []
    monkeypatch.setattr(deps, "_clear_tenant_caches", lambda: cleared.append(1))

    class _Store:
        def __init__(self) -> None:
            self._provider_lock = threading.Lock()
            self._providers = {"m": object()}
            self._provider = object()
            self._reranker = object()

    store = _Store()
    ds._stores["__v4e_test__"] = store
    base_pool = rq._rag_pool_cache
    try:
        assert SPECS["reranker_service_url"].writable
        assert "reranker_service_url" in so.HOOK_FIELDS
        notes = so.run_hooks(["reranker_service_url"])
        assert store._providers == {} and store._provider is None
        assert store._reranker is None, "doc_store 的重排客户端还握着旧 base_url"
        assert cleared == [1], "租户 LRU 里的 SchemaRetriever 也握着旧 base_url"
        assert "重排" in notes[0]
    finally:
        ds._stores.pop("__v4e_test__", None)
        rq._rag_pool_cache = base_pool


def test_改redis地址丢弃连接且恢复探测():
    import octoever.utils.redis_client as rc

    saved = (rc._conn, rc._ok, rc._probed, rc._disabled_until)
    try:
        rc._conn, rc._ok, rc._probed, rc._disabled_until = object(), True, True, 9e9
        notes = so.run_hooks(["redis_url"])
        assert rc._conn is None and rc._ok is False, "连接没丢 ⇒ 继续打旧地址"
        assert rc._probed is False, "新地址不可达时必须有告警（沿用旧的已探测标记会一句日志都没有）"
        assert rc._disabled_until == 0.0
        assert "no-op" in notes[0], "降级后果必须说出来"
    finally:
        rc._conn, rc._ok, rc._probed, rc._disabled_until = saved


def test_容器凭据加密落库_重启还原成dict且给多行框(sa_client, monkeypatch):
    """`mcp_ext_stdio_env` 是 dict：JSON 入、JSON 出、密文落库、重启按 dict 应用。"""
    monkeypatch.setattr(settings, "platform_secret_key", SECRET_KEY)
    base = settings.mcp_ext_stdio_env
    try:
        r = sa_client.put(URL, json={"changes": {
            "mcp_ext_stdio_env": '{"HOME": "/tmp/mcp-home"}'}})
        assert r.status_code == 200, r.text
        assert settings.mcp_ext_stdio_env == {"HOME": "/tmp/mcp-home"}
        assert get_override("mcp_ext_stdio_env").startswith("enc:")

        f = _field(sa_client.get(URL).json(), "mcp_ext_stdio_env")
        assert f["multiline"] is True, "容器字段必须在界面上给多行框"
        assert f["value"] == "", "凭据容器同样不回显（密文也不行）"

        # 模拟重启：清空内存后按密文重放，类型必须是 dict 而不是字符串
        setattr(settings, "mcp_ext_stdio_env", {})
        so.apply_overrides()
        assert settings.mcp_ext_stdio_env == {"HOME": "/tmp/mcp-home"}
    finally:
        delete_override("mcp_ext_stdio_env")
        setattr(settings, "mcp_ext_stdio_env", base)


def test_旧配置端点不再写已迁移的密钥(sa_client):
    """V4b 收敛：旧 `PUT /admin/config` 写的是明文 `.env`（重建即丢）⇒ 三个字段必须移走。"""
    from octoever.admin import routes as admin_routes

    assert not (admin_routes._ALLOWED_FIELDS & admin_routes._MOVED_TO_PLATFORM)
    base = settings.openai_api_key
    try:
        r = sa_client.put("/api/v1/admin/config", json={"openai_api_key": "sk-should-not-land"})
        assert r.status_code == 400, "只剩迁移字段时⛔ 不能假装保存成功"
        assert settings.openai_api_key == base
    finally:
        setattr(settings, "openai_api_key", base)


# ── V4f：模型池专属写面（密文进库 / 缺钥回落 .env）────────────

def test_模型池有根钥时密文落库且启动重放可解密(monkeypatch):
    """池条目自带 api_key ⇒ 有根钥时必须密文落库；重启按密文还原成同一份池。

    ⚠️ `llm_models` **不在通用写面**（模型池页是唯一编辑入口），但启动重放必须认它，
    否则「存了库、重启后回到 .env 旧值」，而且界面上看不出来。
    """
    monkeypatch.setattr(settings, "platform_secret_key", SECRET_KEY)
    pool = json.dumps([{"key": "k1", "provider": "openai",
                        "model": "gpt-4o", "api_key": "sk-pool-secret"}])

    so.store_secret_value("llm_models", pool)
    stored = get_override("llm_models")
    assert stored is not None and stored.startswith("enc:"), "池必须密文落库"
    assert "sk-pool-secret" not in stored, "密文里不得出现明文密钥"
    assert settings.llm_models == pool

    # 模拟重启：清空内存后按密文重放
    setattr(settings, "llm_models", "")
    so.apply_overrides()
    assert json.loads(settings.llm_models)[0]["api_key"] == "sk-pool-secret"


def test_模型池缺根钥时拒写且不发明文(monkeypatch):
    """缺根钥 ⇒ 专属写面直接拒（⛔ 不发明文落库降级），且一行都不写。"""
    monkeypatch.setattr(settings, "platform_secret_key", "")
    base = settings.llm_models
    try:
        with pytest.raises(so.InvalidValue):
            so.store_secret_value("llm_models", "[]")
        assert get_override("llm_models") is None
        assert settings.llm_models == base, "拒写时内存也不能动"
    finally:
        setattr(settings, "llm_models", base)


def test_模型池不走通用写面但换池要丢客户端缓存():
    """两个方向都要咬：通用写面写不进去；但钩子必须在（否则新旧端点混用）。"""
    assert SPECS["llm_models"].writable is False
    assert SPECS["llm_models"].secret is True, "池里有 api_key ⇒ 读面必须按凭据处理"
    with pytest.raises(so.InvalidValue):
        so.set_values({"llm_models": "[]"})
    assert "llm_models" in so.HOOK_FIELDS
