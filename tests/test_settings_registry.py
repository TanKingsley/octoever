"""平台配置注册表（`settings_registry.py`）与只读 API 的闸门。

这份注册表是「前端可改配置」的地基，所以判据必须咬住**四件会静默失效的事**：

1. **覆盖完整性**：`Settings` 新增字段却没登记 ⇒ 那项配置在界面上根本不存在，
   而且**零报错**（页面照常渲染其余字段）。⇒ 每个字段都必须解析出板块。
2. **import 期读点**：模块顶层读过一次的字段，改完不重启不生效。若被标成 `hot`，
   界面就会说「立即可用」—— 本仓最不能接受的失败正是这句谎。⇒ 必须 restart/bootstrap。
3. **凭据不回明文**：`secret=True` 的字段值通过 API 出去一次就是事故。
4. **板块合法性**：`GROUPS` 是界面左栏的唯一来源；重复 key、空板块、
   单字段子分组都会让某个板块看起来"没什么可配"。

⚠️ 本文件只测**登记**与**回显**，不测写面（V1 没有写接口）。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import octoever
from octoever import settings_registry as R
from octoever.config import Settings, settings
from octoever.main import app

JWT_SECRET = "test-secret-for-platform-config-0123456789"

FIELD_NAMES = list(Settings.model_fields)
SPECS = R.build_registry(FIELD_NAMES)

URL = "/api/v1/admin/platform-settings"


# ═══════════════════════════════════════════════════════════
# 闸门 1：覆盖完整性
# ═══════════════════════════════════════════════════════════

def test_闸门1_每个字段都登记了板块():
    """漏登记的字段**不会报错，只会消失** —— 所以这条必须逐字段对账。"""
    unknown = R.unknown_fields(FIELD_NAMES)
    assert unknown == [], f"这些字段没有板块（界面上会静默漏掉）：{unknown}"
    assert set(SPECS) == set(FIELD_NAMES)


def test_闸门1_每个字段只落在一个板块():
    """`build_registry` 的键就是字段名 ⇒ 不可能重复登记；这条防的是将来改成
    "按前缀扫多轮"时把同一字段塞进两个板块（界面上会出现两行同名的值）。"""
    keys = list(SPECS)
    assert len(keys) == len(set(keys)) == len(FIELD_NAMES)


def test_闸门1_每个字段都有人话说明():
    """`desc` = 这个旋钮干什么，界面上跟着键名逐行展示。

    🔴 它与 `reason`（这一档怎么生效）**不是一回事**：只有 `reason` 会留下一半字段
    （`hot` 没有 reason）在界面上只有一个光秃秃的键名，用户只能按名字猜。
    新增 `Settings` 字段时忘补 `_DESC` 会在这里红，⛔ 不要兜底成空串。
    """
    for spec in SPECS.values():
        assert spec.desc.strip(), f"{spec.name} 没有字段说明（`_DESC` 里补一句）"
        assert spec.desc != spec.name, f"{spec.name} 的说明只是把键名抄了一遍"


def test_闸门1_另有入口的字段必须真只读且入口可解析():
    """`_EDIT_AT` 说的是「这页不给改，但你可以在 XX 屏改」—— 错一条就把用户指到死路。

    三种错法**都静默**（界面照常渲染，只是那条链接不出现 / 指向不存在的东西）：
    ① 字段名打错 ⇒ 该字段永远拿不到 `edit_at`；② 入口键打错 ⇒ `edit_at_target` 回空 dict；
    ③ 字段同时又进了 `_WRITABLE` ⇒ 本页能改、还挂一句「去别处改」，自相矛盾。
    """
    for name, key in R._EDIT_AT.items():
        assert name in SPECS, f"_EDIT_AT 里的 {name} 不是 `Settings` 字段（键名打错）"
        assert key in R.EDIT_AT_TARGETS, f"{name} 的入口键 {key} 在 EDIT_AT_TARGETS 里不存在"
        assert R.edit_at_target(name), f"{name} 解析不出入口（链接会静默消失）"
        assert not SPECS[name].writable, f"{name} 本页可写，不该再挂「另有入口」"
    for key, (label, href) in R.EDIT_AT_TARGETS.items():
        assert label.strip(), f"{key} 没有界面名（链接上会是一片空白）"
        assert href.startswith("/"), f"{key} 的地址必须是站内绝对路径：{href}"


# ═══════════════════════════════════════════════════════════
# 闸门 2：import 期读点 ⊆ restart/bootstrap
# ═══════════════════════════════════════════════════════════

#: 模块顶层读到的**派生属性**（不是 `Settings` 字段）。值 = 它依赖的字段，`None` = 不可配。
_DERIVED_READS = {
    "mcp_allowed_hosts_list": "mcp_allowed_hosts",   # CSV 展开
    "project_root": None,                            # 由 `__file__` 算出
}


def _module_level_reads() -> dict[str, set[str]]:
    """扫出**模块顶层**（含 class 体、if/try 体）执行到的 `settings.X` 读取。

    ⚠️ 判据是"真的执行到这条读"，不是"字段名像不像启动期"。
    ⛔ 不要退化成对全文件 grep `settings.`：函数体里的调用时读点会被全算进来，
    闸门 2 立刻变成一条永远红的用例。
    """
    root = Path(octoever.__file__).parent
    hits: dict[str, set[str]] = {}

    def visit(node, mod: str) -> None:
        for child in ast.iter_child_nodes(node):
            # 函数体要等到调用才执行 ⇒ 跳过；class 体在 import 时执行 ⇒ 继续下钻
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if (isinstance(child, ast.Attribute)
                    and isinstance(child.value, ast.Name)
                    and child.value.id == "settings"):
                hits.setdefault(mod, set()).add(child.attr)
            visit(child, mod)

    for path in sorted(root.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # pragma: no cover —— 语法错的模块 import 也会炸，轮不到这里
            continue
        visit(tree, str(path.relative_to(root)))
    return hits


def test_闸门2_import期读点必须标成重启生效():
    reads = _module_level_reads()
    # 装置自检：扫描器坏掉时这条会先红，⛔ 别让它变成"零读点 ⇒ 全绿"
    assert sum(len(v) for v in reads.values()) >= 10, f"扫描器没扫到读点：{reads}"

    offenders: dict[str, list[str]] = {}
    for mod, names in reads.items():
        for name in sorted(names):
            target = _DERIVED_READS.get(name, name)
            if target is None:
                continue
            spec = SPECS.get(target)
            if spec is None:
                offenders.setdefault(mod, []).append(f"{name}（派生属性依赖的字段未登记）")
            elif spec.apply not in ("restart", "bootstrap"):
                offenders.setdefault(mod, []).append(f"{name}={spec.apply}")
    assert not offenders, f"模块顶层读过 ⇒ 改了必须重启，不能标 hot/rebuild：{offenders}"


def test_闸门2_派生属性都登记在映射表里():
    """扫描器一旦遇到**新的**派生属性（`settings.some_property`），必须有人判断它
    依赖哪个字段。沉默地忽略 = 那条依赖永远不会被闸门 2 看见。"""
    for names in _module_level_reads().values():
        for name in names:
            if name in FIELD_NAMES:
                continue
            assert name in _DERIVED_READS, (
                f"`settings.{name}` 在模块顶层被读，但它既不是字段也不在 _DERIVED_READS 里")


# ═══════════════════════════════════════════════════════════
# 闸门 3：凭据永不回明文
# ═══════════════════════════════════════════════════════════

def test_闸门3_凭据掩码只回是否已设置():
    spec = R.SettingSpec(name="openai_api_key", group="model",
                         subgroup="模型接入", secret=True)
    assert R.mask_value(spec, "sk-PLAINTEXT-DO-NOT-LEAK") == ("", True)
    # 空值要和"有值但掩掉"区分开（否则界面只能写「已设置」或「未设置」中的一个）
    assert R.mask_value(spec, "") == ("", False)


def test_闸门3_凭据字段一个都不能漏标():
    """按字段名兜一遍：值里含口令的字段，漏进 `_SECRET` 就会明文下发。"""
    must_be_secret = {
        "openai_api_key", "anthropic_api_key", "llm_models",
        "database_url", "meta_database_url", "redis_url",
        "smtp_password", "sso_client_secret", "jwt_secret",
        "email_encryption_key", "crawl_content_encryption_key",
        "platform_secret_key",
        "test_auth_bypass", "tenants", "mcp_ext_stdio_env",
    }
    missing = sorted(n for n in must_be_secret if not SPECS[n].secret)
    assert missing == [], f"这些字段含凭据却没标 secret：{missing}"


# ═══════════════════════════════════════════════════════════
# 闸门 4：板块合法性
# ═══════════════════════════════════════════════════════════

def test_闸门4_板块键唯一且顺序即界面顺序():
    keys = [k for k, _ in R.GROUPS]
    assert len(keys) == len(set(keys)), f"板块 key 重复：{keys}"
    assert R.GROUP_KEYS == tuple(keys)
    assert all(title.strip() for _, title in R.GROUPS)

    views = R.group_views(SPECS)
    assert [v["key"] for v in views] == keys, "下发顺序必须与 GROUPS 一致（左栏顺序）"
    assert sum(v["count"] for v in views) == len(FIELD_NAMES), "有字段没被任何板块接住"


def test_闸门4_没有空板块也没有单字段子分组():
    """单字段的子分组在界面上就是"一张卡只装一行" —— 信息量不足以占一张卡。"""
    views = R.group_views(SPECS)
    assert [v["key"] for v in views], "注册表一个板块都没产出"
    for view in views:
        assert view["count"] > 0, f"{view['title']} 是空板块"
        for sub in view["subgroups"]:
            assert sub["count"] > 1, (
                f"{view['title']} › {sub['title']} 只有 {sub['count']} 项，"
                f"请并入相邻子分组而不是单开一张卡")


def test_报告链预算都可写且热生效():
    """🆕 2026-11-06：报告链那几档预算**读点全在调用时**，所以必须是 hot + 可写。

    漏登记 `_HOT` ⇒ 界面会说「重启后生效」（多一步无效操作）；
    漏登记 `_WRITABLE` ⇒ 界面给了输入框却写不进去（或反过来只读）。
    两条都**不报错**，只能靠这条对账。
    """
    names = [
        "agent_chart_render_timeout", "agent_chart_render_total_budget",
        "agent_report_narrative_timeout",
        "agent_report_narrative_enrich_seconds",
        "agent_report_narrative_enrich_rounds",
        "agent_report_planner_timeout",
        # 第一类里唯一一条读点在调用时的（`agent/tools.py` 每次生成时读）
        "agent_tool_report_timeout",
    ]
    for name in names:
        spec = SPECS[name]
        assert spec.apply == "hot", f"{name} 的读点在调用时，不该标 {spec.apply}"
        assert spec.writable, f"{name} 是 hot 却没进 `_WRITABLE`（界面改不动）"


def test_子智能体配额与超时可写且热生效():
    """🆕 2026-11-08：子智能体这四档的读点都在**每次派发时** ——
    配额 / 轮次 / 时长在 `agent/tools.py::_subagent_budget()` 现读；外层超时走
    `TOOL_TIMEOUT_SETTING` → `loop._tool_timeout` 的 `getattr(settings, key)`。
    ⇒ 与报告链那七档同档：hot + 可写。

    漏 `_HOT` ⇒ 界面说「重启后生效」，多一步无效操作；
    漏 `_WRITABLE` ⇒ 界面给了值、徽章写着「热生效」，**却没有输入框** ——
    用户以为要去改 `.env` 重启，而其实本该当场能改。两条都不报错。

    轮次与时长特别容易只放一个进来 —— 单放轮次是**空旋钮**（秒数先耗尽），
    单放时长会连带外层超时，所以四个一起判。
    """
    for name in ("agent_subagent_daily_limit", "agent_tool_run_subagent_timeout",
                 "agent_subagent_max_iters", "agent_subagent_max_seconds",
                 # 🆕 批 6a：并行派的并发上限与整批外层超时 —— 读点同样在
                 # `_run_subagents` / `_tool_timeout` 的每次调用处。
                 "agent_subagent_max_parallel", "agent_tool_run_subagents_timeout"):
        spec = SPECS[name]
        assert spec.apply == "hot", f"{name} 的读点在调用时，不该标 {spec.apply}"
        assert spec.writable, f"{name} 是 hot 却没进 `_WRITABLE`（界面改不动）"


def test_对话推送配额可写且外层超时只读():
    """🆕 2026-11-08：配额在 `_send_notification` 每次调用现读 ⇒ hot + 可写（成本旋钮）。

    ⚠️ 外层超时**刻意不可写**：它必须盖住最多 10 人逐个发送（每人单封最长 10s）；
    在界面上改小 ⇒ 工具被外层掐断、用户只看到半截结果，而这**不报错**。
    """
    quota = SPECS["agent_notify_daily_limit"]
    assert quota.apply == "hot", "配额读点在调用时，不该标 " + quota.apply
    assert quota.writable, "配额是 hot 却没进 `_WRITABLE`（界面改不动）"
    outer = SPECS["agent_tool_notify_timeout"]
    assert outer.apply == "hot", "外层超时的读点也在调用时"
    assert not outer.writable, "外层超时是部署常量，不该开放修改（改小会静默掐断）"


def test_外层超时盖得住子智能体自身预算():
    """预算三件套必须满足 `外层 > 自身秒数 + 收口轮`，否则最贵的那一步被掐在门外：
    外层先超时 ⇒ `_run_subagent` 连收口轮都来不及跑，用户看到的还是空手。

    🔴 2026-11-08 第二次真跑起，`外层 − 自身` 那一段**不是余量**，而是
    **收口轮的预算**（`_subagent_closing_budget` 就住在这一段里）。所以判据从
    「多 10 秒」抬到「够一次只有结论的模型调用 + 清理余量」。

    同时判 `自身秒数` 配上 `轮次` 是否**够用**：8 轮里至少要有 60 秒
    （每轮一次模型调用 + 一次工具），少于这个数就是"轮次写着 8、实际两轮被秒杀"。
    """
    from octoever.config import settings

    iters = int(settings.agent_subagent_max_iters)
    secs = int(settings.agent_subagent_max_seconds)
    outer = float(settings.agent_tool_run_subagent_timeout)
    closing = 25.0  # `tools._SUBAGENT_CLOSING_SECONDS`

    assert iters >= 4, f"子智能体轮次 {iters} 太少，一次多表查询就会触顶"
    assert secs >= 60, f"子智能体 {iters} 轮只给 {secs} 秒，秒数会先耗尽"
    assert outer > secs, (
        f"外层超时 {outer}s ≤ 子智能体自身预算 {secs}s ⇒ 外层先掐断，收口轮跑不完")
    assert outer - secs >= closing + 5, (
        f"外层只比自身预算多 {outer - secs}s，不够收口轮（{closing}s + 5s 余量）"
        "⇒ 超时那一档的收口轮会被外层掐断，已经查到的证据一起丢")

    # 🆕 批 6a：并行版的整批外层走**另一个**设置项，同一套算式要成立。
    # 🔴 判据与单发**分开**：子运行是并发的 ⇒ 整批最坏耗时 = 最慢那一个
    # （⛔ 不是 N 个相加）。这条同时钉住"别把并发数乘进外层超时"。
    outer_par = float(settings.agent_tool_run_subagents_timeout)
    assert outer_par > secs, (
        f"run_subagents 外层 {outer_par}s ≤ 子运行自身预算 {secs}s ⇒ 收口轮跑不完")
    assert outer_par - secs >= closing + 5, (
        f"run_subagents 外层只比自身预算多 {outer_par - secs}s，"
        f"不够收口轮（{closing}s + 5s 余量）")
    # 并发**不**加长单次耗时（同一批并行跑）⇒ 整批外层不该比单发更紧。
    assert outer_par >= outer, (
        f"run_subagents 外层 {outer_par}s 比单发 {outer}s 还紧 —— "
        "它是并发跑的，最坏耗时与单发相同，没有理由更小")


def test_闸门4_hot可写不用解释_其余都要一句人话():
    """`hot` + **可写** = "界面上不用解释"；其余一律要有一句原因。

    🆕 2026-11-08：`hot` 但**只读**的那一档也要解释。它不是"什么时候生效"的问题
    （改完立刻生效），而是"**为什么这一页不给改**"（平台常量 / 改错会静默不可用）。
    没有这一句，界面就是「一个值 + 热生效徽章 + 没有输入框 + 为什么不给改一个字都没有」
    —— 与本仓「为空必须给原因」的纪律冲突。用例里那两个一起判，防止有人把它们
    又改成 `hot ⇒ reason 必空`。
    """
    for spec in SPECS.values():
        if spec.apply == "hot" and spec.writable:
            assert spec.reason == "", f"{spec.name} 标了 hot 且可写，却带原因"
        else:
            assert spec.reason, (
                f"{spec.name}（apply={spec.apply}, writable={spec.writable}）没有原因"
            )


# ═══════════════════════════════════════════════════════════
# API：权限 / 结构 / 来源 / 不回明文
# ═══════════════════════════════════════════════════════════

def _token(username: str, role: str, tenant_id: str = "default") -> str:
    import octoever.config as _config
    _config.settings.jwt_secret = JWT_SECRET
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", tenant_id, role=role)
    return create_token(username, tenant_id, role)


@pytest.fixture
def sa_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('sa_cfg', 'super_admin')}"})


@pytest.fixture
def admin_client():
    return TestClient(app, headers={"Authorization": f"Bearer {_token('admin_cfg', 'admin')}"})


def _field(body: dict, name: str) -> dict:
    for group in body["groups"]:
        for sub in group["subgroups"]:
            for f in sub["fields"]:
                if f["name"] == name:
                    return f
    raise AssertionError(f"响应里没有 {name}")


@pytest.mark.parametrize("fixture_name", ["admin_client"])
def test_非超管读不到(fixture_name, request):
    """admin 也不行：这里回的是**平台全量配置**（含"哪些凭据已配"），
    空间管理员没有这个视野。"""
    client = request.getfixturevalue(fixture_name)
    assert client.get(URL).status_code == 403


def test_结构由注册表下发_未知键为空(sa_client):
    r = sa_client.get(URL)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["unknown"] == []
    assert [g["key"] for g in body["groups"]] == [k for k, _ in R.GROUPS]
    assert sum(g["count"] for g in body["groups"]) == len(FIELD_NAMES)
    for group in body["groups"]:
        for sub in group["subgroups"]:
            assert sub["fields"], f"{group['title']} › {sub['title']} 没有字段"
            assert sub["count"] == len(sub["fields"])
            for f in sub["fields"]:
                assert f["desc"].strip(), f"{f['name']} 下发了空说明（界面上只剩键名）"


def test_另有入口随字段下发且不改变可写态(sa_client):
    """接口形状：有入口的字段带 `label`/`href`，其余是空 dict（前端据此不渲染链接）。

    🔴 `writable` 必须仍是 False —— 否则前端同时渲染输入框和「去别处改」，一句话说两件事。
    """
    body = sa_client.get(URL).json()
    f = _field(body, "sql_gen_model")
    assert f["edit_at"] == {"label": "系统设置 › 模型选择", "href": "/?open=model-config"}
    assert f["writable"] is False
    assert _field(body, "light_model")["edit_at"]["href"] == "/?open=model-config"
    assert _field(body, "crawl_auto_approve")["edit_at"]["href"] == "/crawl#/approval"
    # 🔴 必须是 `None` 不是 `{}`：JSON 空对象在 JS 里是**真值**，`v-if` 会每行都渲染链接。
    assert _field(body, "sql_timeout")["edit_at"] is None


def test_凭据字段在响应里没有明文(sa_client, monkeypatch):
    monkeypatch.setattr(settings, "openai_api_key", "sk-LEAKME-0123456789")
    r = sa_client.get(URL)
    assert r.status_code == 200, r.text
    assert "sk-LEAKME" not in r.text
    f = _field(r.json(), "openai_api_key")
    assert f["value"] == ""
    assert f["has_value"] is True
    assert f["secret"] is True


def test_大文本只截断展示_不影响来源判定(sa_client):
    """`llm_models` 这种整段 JSON 会被截到 400 字符，但 `truncated` 必须标出来，
    ⛔ 不能让界面把"截断的值"当成完整值展示。"""
    body = sa_client.get(URL).json()
    f = _field(body, "llm_models")
    assert len(f["value"]) <= 400
    assert isinstance(f["truncated"], bool)


@pytest.fixture
def _override_row():
    """临时写一行 `platform_settings` 覆盖，并**恢复原值**（共享 meta 库）。"""
    from octoever.models.base import get_meta_session
    from octoever.models.core import PlatformSetting
    from octoever.utils.settings_store import get_override, set_override

    key = "sql_timeout"
    prev = get_override(key)

    def _drop() -> None:
        session = get_meta_session()
        try:
            session.query(PlatformSetting).filter(
                PlatformSetting.setting_key == key).delete()
            session.commit()
        finally:
            session.close()

    _drop()
    yield key, set_override
    _drop()
    if prev is not None:
        set_override(key, prev)


def test_覆盖行的来源报平台库且展示覆盖值(sa_client, _override_row):
    """🔴 有覆盖行时展示的必须是**覆盖值**：7 个消费方 `get_override` 读到的就是它。
    回 `getattr(settings, …)` 会让界面同时说「来源=平台库」和「值是 .env 那个」。"""
    key, set_override = _override_row
    set_override(key, "42")
    body = sa_client.get(URL).json()
    f = _field(body, key)
    assert f["source"] == "db"
    assert f["value"] == "42"


# ── 变异装置 ──────────────────────────────────────────────

MUTATIONS = [
    ("SR1 新预算被标成非 hot（界面要求重启，而重启根本没必要）",
     "src/octoever/settings_registry.py",
     "    if name in _HOT:",
     "    if False:",
     ["tests/test_settings_registry.py::test_报告链预算都可写且热生效"]),

    ("SR2 新预算不可写（界面渲染出输入框，PATCH 却被拒）",
     "src/octoever/settings_registry.py",
     "            writable=name in _WRITABLE,",
     "            writable=False,",
     ["tests/test_settings_registry.py::test_报告链预算都可写且热生效"]),

    ("SR3 子智能体配额/轮次/时长/外层超时退成只读（有值、写着热生效、却没有输入框）",
     "src/octoever/settings_registry.py",
     ("""    # 递归封在 2 层（父→子→孙；孙不能再派，见 `tools._SUBAGENT_MAX_DEPTH`），\n"""
      """    # 所以这几个是**成本旋钮**，不是安全墙。\n"""
      """    "agent_subagent_daily_limit", "agent_tool_run_subagent_timeout",\n"""
      """    "agent_subagent_max_iters", "agent_subagent_max_seconds",\n"""),
     "",
     ["tests/test_settings_registry.py::test_子智能体配额与超时可写且热生效"]),

    ("SR4 外层超时缩到「自身预算 + 收口轮」之下（收口轮被外层掐断）",
     "src/octoever/config.py",
     "agent_tool_run_subagent_timeout: float = 340.0",
     "agent_tool_run_subagent_timeout: float = 320.0",
     ["tests/test_settings_registry.py::test_外层超时盖得住子智能体自身预算"]),
]
