"""阶段 4：`/api/v1/agent` 端点 —— 闸门、SSE 协议、托管白名单。

本文件守的是**模块能不能被关掉**与**流能不能被前端用**：
· 🔴 `agent` 关闭 ⇒ `POST /agent/run` **403**（不是流内 error、不是 200）；
· 🔴 `/agent` 页面壳与 `/agent-dist/*` **匿名可达**（漏一处 = 白屏 401）；
· SSE 的事件形状（`tool_call` / `tool_result` / `done`）与载荷字段；
· 🔴 一次提问**恰好一条**审计。

「归属表声明 == 路由上真的挂了闸」由 `test_module_routes_coverage.py` 覆盖，
这里只补它测不到的**运行时**行为。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

def test_超长提问不再被协议层拒掉():
    """🔴 2026-10-21 用户拍板：单条提问**不设字符上限**（原 `max_length=2000` 已去掉）。

    这里只钉协议层：5000 字要能建出请求体。⛔ 别把这条改回"超 2000 应 422"——
    那是被撤掉的行为。真正的护栏在循环的上下文预算（超限只丢最老的工具结果，
    ⛔ 不拒绝输入），见 `agent/loop.py::_apply_context_budget`。
    """
    from octoever.api.schemas import AgentRunRequest

    q = "长" * 5000
    assert AgentRunRequest(question=q).question == q


TENANT = "default"


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-agent-api-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture
def _user(_jwt_secret):
    from octoever.auth.user_store import UserStore
    UserStore().create("agent_user", "Agent@12345", TENANT, role="analyst")


def _client(user: str = "agent_user", role: str = "analyst") -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(user, TENANT, role)}"})


def _sse_events(text: str) -> list[dict]:
    """从 SSE 响应体里解出事件列表（跳过 `:ok` 注释行）。"""
    out = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
    return out


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


def _stub_tools_off(monkeypatch, off=()):
    """把「空间停用表」钉成确定值。

    🔴 **不钉的话会去读真租户库**，而 `_tools_off` 是 **fail-open** 的
    ⇒ 读不到就返回空集、用例照样绿，但它走的路与真实环境不是同一条。
    （与 `tests/test_agent_tools.py::_stub_tools_off` 同款，本仓既定做法是各文件照抄。）
    """
    import octoever.utils.tenant_mcp_ext as tme
    monkeypatch.setattr(tme, "builtin_tools_off", lambda _tid: frozenset(off))


# ═══════════════════════════════════════════════════════════
# 1. 🔴 闸门（用例 #1）
# ═══════════════════════════════════════════════════════════

def test_agent_run_403_when_module_disabled(_user, monkeypatch):
    """🔴 `agent` 关闭 ⇒ `POST /agent/run` **403**。

    变异：去掉 `dependencies=_GATE` ⇒ 变红（返回 200 并开始推流）。

    这条正是「独立模块 + 自己的端点」这个决定的**兑现处**：复用 `/api/v1/query/stream`
    的话，闸门挂在 `nl2sql` 上，关掉 `agent` 对这条路径**没有任何影响**。
    """
    _stub_features(monkeypatch, {"agent": False})
    r = _client().post("/api/v1/agent/run", json={"question": "你好"})
    assert r.status_code == 403, r.text
    assert "智能调度" in r.text


def test_agent_tools_403_when_module_disabled(_user, monkeypatch):
    """`GET /agent/tools` 同样在闸门之内（不是「只读就放行」）。"""
    _stub_features(monkeypatch, {"agent": False})
    r = _client().get("/api/v1/agent/tools")
    assert r.status_code == 403


def test_agent_endpoints_require_auth(monkeypatch):
    """未登录 ⇒ 401（不是 403）—— 顺序是「先鉴权、后闸门」，两者不能混。"""
    _stub_features(monkeypatch, {"agent": True})
    assert TestClient(app).get("/api/v1/agent/tools").status_code == 401


# ═══════════════════════════════════════════════════════════
# 2. 工具清单（用例 #6 的端点侧）
# ═══════════════════════════════════════════════════════════

def test_tools_endpoint_lists_available(_user, monkeypatch):
    """`nl2sql` 开 ⇒ 全部内置工具；且**只读标志要如实回传**（前端据此提示）。

    ⚠️ 清单是**逐字**断言的（不是 `count > 0`）：能力清单是这个端点唯一的产品产出，
    写成"至少有一个"就等于不测。加内置工具时来这里补一条 —— 这是设计稿 §9.4
    那份清单的一处，改动本身就是要被看见的。

    🔴 **`readonly` 照实回传**，⛔ 不是"全 True"：写工具批之后这份清单里
    出现了 `readonly=False` 的成员（`schema_reindex` / `crawl_run`），
    而前端正是靠这个字段决定要不要标「写操作」。
    把它写成 `all(t["readonly"])` 就等于**要求端点撒谎**，而谎言的方向是
    「这个工具不会改东西」—— 恰好是最不该撒的那个方向。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    body = _client().get("/api/v1/agent/tools").json()
    assert [t["name"] for t in body["tools"]] == [
        "sql_query", "kb_search", "kb_list",
        "schema_describe", "schema_preview", "describe_capabilities",
        # 🆕 平台资产读面：三个只读工具，归 nl2sql（业务口径 / 已策展问答对 /
        # 人工核过的 SQL 都是"让问数更准"的资产）。内部序 = 角色/敏感度递增。
        # 🆕 指标取数：紧跟 `metrics_dictionary`（`build_tools` 的 nl2sql 桶里的顺序）
        "metrics_dictionary", "metric_query",
        "questions_library", "corpus_examples_list",
        # 🆕 写工具批：**第一个写工具**，归 nl2sql（它重建的是问数用的表召回索引）
        "schema_reindex",
        # 🆕 回环档：工具**按能力归属模块**，这里只开了 `nl2sql`；
        # 采集/提取那四个是靠**缺键=开**（`_stub_features` 给的是一个不完整的 dict）进来的。
        "sources_list", "crawl_quota",
        # 🆕 P2：`crawl_run` 归 `crawl` —— 与 `crawl_quota` **同一个模块**，
        # 所以这里它出现/消失与 `sources_list` 同步（见上面那条缺键=开）。
        # 🆕 快照读面：`crawl_run_snapshot` 同样归 `crawl` ⇒ 紧挨 `crawl_run` 之后
        # （`build_tools` 里那一桶的顺序，⛔ 不是字典序）。
        "crawl_run", "crawl_run_snapshot", "extraction_configs_list",
        # 🆕 P0b：`extraction_run` 归 `extraction` —— 与 `extraction_configs_list`
        # **同一个模块**，所以它出现/消失与那个同步。
        "extraction_run",
        # 🆕 站内通知：**第 4 桶** `agent`，所以它在**最后**（`build_tools` 里新加的
        # 那一桶就放在三个老桶之后 ⇒ 老前缀一字未动）。它同样靠**缺键=开**进来。
        # 🆕 S5′b / S6′：技能层的两个（展开正文 L2 / 读附件 L3）也在这一桶，
        # 顺序取自 `build_tools` 里 `specs += [...]` 的先后，⛔ 不是字典序。
        # ⚠️ **它漏过一次**：S5′b 加 `load_skill` 时这份清单没跟上（本用例当时是红的），
        # 因为它是**逐字名单**而不是"引用某个符号"—— 机械扫符号引用扫不到它。
        # 🆕 导出批：`file_export` 也在这一桶（它写的是会话附件目录）。
        # 🆕 B1a：`report_generate` 同桶、同性质（产出用户自己的文件）。
        # 🆕 结果集运算（`dataset_*`）：同桶、同性质（纯只读加工登记簿），
        # 排在两件产文件工具之前 —— `test_agent_file_export.py` 钉死了尾部顺序。
        "notifications_list", "load_skill", "read_skill_file",
        "dataset_join", "dataset_filter", "dataset_aggregate",
        # 🆕 阶段 3：子智能体**默认装**（只读白名单 + 日配额 + 4 轮/60 秒硬上限）。
        # ⚠️ 它与 `run_python` 相邻却不同档：那个要超管在空间里 opt-in 才出现。
        "run_subagent",
        # 🆕 对话推送：与 `file_export` 同桶，但必须排在它**之前** ——
        # `test_agent_file_export.py` 钉死了尾部顺序 `[file_export, report_generate]`。
        "send_notification",
        # 🆕 P2-①：`entity_graph` 同桶、只读（它自己只写只读 SELECT）。
        # 位置照 `build_tools` 的装配序 —— 同 `send_notification`，**必须在**
        # `file_export` 之前（尾部顺序被 `test_agent_file_export.py` 钉死）。
        "entity_graph",
        "file_export", "report_generate"]
    assert body["count"] == 28
    # 写工具**如实**标出来（**六个**），其余全部只读
    assert [t["name"] for t in body["tools"] if not t["readonly"]] == [
        "schema_reindex", "crawl_run", "extraction_run", "send_notification",
        "file_export", "report_generate"], (
        "写工具的 readonly 标志没有如实回传（前端据此标「写操作」）")
    assert body["note"] == ""


def test_tools_endpoint_says_why_when_empty(_user, monkeypatch):
    """🔴 工具集为空 ⇒ `note` 里**必须给出原因**，不是空数组了事。

    变异：`"note": "" if specs else ...` 改成 `""` ⇒ 变红。
    用户必须能区分「没开通模块」和「模型没选工具」—— 排障路径完全不同。

    🔴 **本用例第二次被改写（站内通知进 `agent` 桶）**，含义与前两次都不同：

    - 第一次（加回环档）：原先只关 `nl2sql` 就能清空 ⇒ 那条路没了，
      改成**三个模块全关**。
    - 第二次：`notifications_list` 进了 `agent` 桶 ⇒ **在 `{"agent": True}` 之下
      工具集不再可能为空**（这个空间开着 agent 就一定有这条）。
      ⇒ 空集现在只能靠**停用表**构造。
    - 第三次（S6′）：`agent` 桶变成三条 ⇒ 停用表要**停全**，否则空集构造不出来
      （而症状是"这条用例还在绿，只是它测的不再是空集"）。
    - **第四次（导出批）：不再手抄名单** —— 前三次全是同一个漏洞（漏抄一条 ⇒
      静默失效），改成 `set(TOOL_REGISTRY)` 之后这条路被永久堵上。
    ⚠️ **注意这不是把断言改松**：`note` 那条保证仍然被本用例守着，只是它的
    构造路径从"关模块"换成了"停用工具"—— 而**源码一行没动**
    （`loop.py` / `routes_agent.py` 里那两句 `"" if specs else empty_toolset_reason(...)`
    原样可达）。语义变了，不是数字变了。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": False,
                                 "crawl": False, "extraction": False})
    # 🆕 **第四次改写（导出批）：改成从注册表取全集，不再手抄名单。**
    #
    # 抄名单这件事**已经烂了三次**（回环档 / 站内通知 / S6′），而每次的失效形态
    # 都不是"这条用例红"，而是**它悄悄不再测空集**（`note` 那半句变成恒真）——
    # 一个每次都要靠人记起来的判据，等于判据本身在腐烂。
    # 🔴 `set(TOOL_REGISTRY)` 在这里恰好就是"能装配出来的全集"：本用例只开了
    # `agent` 一个模块，而注册表里的每个成员都是 `space_toggleable` 的
    # （不满足的那几个**本来就装配不上**，停不停都一样）⇒ 停全 ⇒ 必然空集。
    # ⛔ 别改回逐字名单：那样加一个 `agent` 桶工具就又静默失效一次。
    from octoever.agent.tools import TOOL_REGISTRY
    _stub_tools_off(monkeypatch, off=set(TOOL_REGISTRY))
    body = _client().get("/api/v1/agent/tools").json()
    assert body["tools"] == [] and body["count"] == 0
    assert body["note"] and "数据问答" in body["note"]


def test_tools_endpoint_exposes_the_side_effect_label(_user, monkeypatch):
    """🔴 每条工具都要带 `side_effect`，且**内置工具**是空串（它们不是外部工具）。

    为什么必须有这个字段：`readonly=False` 一个布尔把两件事压成了一句
    「可写」——「对方明确标了可写」（有信息量）与「对方什么都没说」（零信息量）。
    能力清单要如实标注三态，就得有地方读它（D24）。

    变异：把 `/tools` 里 `"side_effect": s.side_effect` 删掉 ⇒ 变红
    （前端会拿 `undefined` 当"没声明"，把所有内置工具标成「未声明只读性」）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    body = _client().get("/api/v1/agent/tools").json()
    assert all("side_effect" in t for t in body["tools"])
    assert {t["side_effect"] for t in body["tools"]} == {""}, (
        "内置工具不是外部工具 ⇒ 三态字段留空，不是 'read'")


def test_tools_endpoint_exposes_input_schema(_user, monkeypatch):
    """🆕 每条工具都要带 `input_schema`（「可用能力」右栏的「入参」段读它）。

    为什么必须有这个字段：schema 一直**存在于** `ToolSpec.input_schema`，只是本端点
    原先不发 ⇒ 右栏"只有一段话"（用户 2026-09-29 的原话：「为啥只有一段话，没有说
    对应出入参的说明吗」）。同族先例是 `/admin/mcp-ext/probe`
    （`mcp_ext/loader.py` 的 `t.get("schema") or {}`），理由同样是"不给就只能靠猜"。

    ⚠️ **只发业务入参**：`ToolCtx` 那些字段（今天的全量名单见 `registry.py::ToolCtx`
    —— 加一个字段就要跟着加一个）绝不在此（`agent/registry.py` 头部
    那条红线）。界面对它只做**提示、不做闸门**。

    变异：
    · 删掉 `"input_schema": s.input_schema` ⇒ 前端三条分支退化成"拿不到"那一支，
      界面只是少一段、**不报错也不红** ⇒ 所以下面"有参 / 无参两支都存在"必须一起判。
    · 把 `ToolCtx` 的任一字段塞进某个工具的 `properties` ⇒ 红线那条变红。
    """
    import dataclasses

    from octoever.agent.registry import ToolCtx

    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    body = _client().get("/api/v1/agent/tools").json()

    assert all(isinstance(t.get("input_schema"), dict) for t in body["tools"]), (
        "每条工具都必须带一个 dict 形状的 input_schema（前端按 dict 判「有没有拿到」）")

    # 🔴 **两支都要有**，否则前端那两条渲染路径里总有一条是死的、没人守：
    # 有参 ⇒ 参数表；无参 ⇒ "这个工具没有入参" / "外部服务没有声明…"。
    with_props = [t["name"] for t in body["tools"]
                  if (t["input_schema"].get("properties") or {})]
    without = [t["name"] for t in body["tools"]
               if not (t["input_schema"].get("properties") or {})]
    assert with_props, "没有任何工具带入参 ⇒ 右栏的参数表那条路是死的"
    assert without, "所有工具都有入参 ⇒ 右栏那两句空态文案是死的"
    # 逐字钉住"无参"那一支的规模（加内置工具时要来补 —— 与上面那份清单同一个约定）
    assert len(without) == 9, (
        f"无入参的内置工具数变了（{len(without)}）：{without}")

    # 🔴 红线可执行化（`agent/registry.py::ToolCtx` 头部那条）：**授权类**字段
    # 一个都不许进任何工具的入参 —— 模型若能填，它就能自己决定以谁的身份、
    # 在哪个空间、按不按脱敏、最多取多少行去查，而 agent 恰恰是提示词注入的
    # 兑现目标（KB 文档 analyst 就能上传，内容会进模型上下文）。
    # 🆕 导出批把 `conversation_id` 加进来：它决定导出物落进**哪条会话**的目录，
    # 与 `username` 同一族（"以谁的身份、在哪个桶里写"）⇒ ⛔ 绝不能让模型填。
    AUTHORITY = {"tenant_id", "username", "role", "enable_masking", "max_rows",
                 "conversation_id"}
    assert AUTHORITY <= {f.name for f in dataclasses.fields(ToolCtx)}, (
        "`ToolCtx` 的字段改名了 ⇒ 下面这条红线的名单过期了，先对齐再谈别的")
    leaked = sorted({k for t in body["tools"]
                     for k in (t["input_schema"].get("properties") or {})} & AUTHORITY)
    assert not leaked, (
        f"🔴 授权类字段漏进了工具入参：{leaked} —— 这几个键由**外层 HTTP 请求**派生，"
        "⛔ 永远不该让模型填")

    # ⚠️ **范围选择类**（`datasource_id` / `db_name` / `db_names`）**不是**上面那条红线里的：
    # `_schema_reindex` 刻意让模型填（docstring：「模型只有在用户**明确**提到某个数据源/
    # 某个库时才该填这三个参数」），handler 从 `args` 读，后端再在**本空间内**解析
    # ⇒ 越不了权。但**今天只有它一个** —— 下面把例外钉成名单，别让第二个工具
    # 悄悄开始收这几个键（那才是"模型自己挑一个空间外的数据源"的入口）。
    SELECTORS = {"datasource_id", "db_name", "db_names"}
    accepting = sorted({t["name"] for t in body["tools"]
                        if SELECTORS & set(t["input_schema"].get("properties") or {})})
    assert accepting == ["schema_reindex"], (
        f"收范围选择类入参的工具变了：{accepting}（设计上只有 `schema_reindex` 该收；"
        "多一个就得先论证它凭什么让模型挑数据源）")


def test_external_config_flag_comes_from_the_platform_endpoint(_user, monkeypatch):
    """🔴 「能不能去配外部工具」是**平台级**旗标 ⇒ 必须由**平台级端点**答。

    它一度挂在 `GET /agent/tools` 上，而那个端点挂着 `require_module("agent")` ——
    「智能调度」一关，整个端点 403 ⇒ 旗标在**最需要它的场景**（超管进**未开通**的空间）
    恰恰取不到：前端 `bootstrap()` 在 `moduleOn === false` 处早退，请求根本不发。
    这和 `App.vue` 那道 `moduleOn` 门是**同一个错误**（把决定 UI 显不显示的开关，
    留在了比 UI 更先生效的闸门后面）。

    ⇒ 改由 `GET /api/v1/auth/me` 下发（那边**没挂模块闸**）。
    ⚠️ 顺带一条：平台级配置屏正是靠它决定渲不渲染，所以**不许跟着 `features` 一起
    fail-open** —— 身份取不到就没有超管可言（见 `permissions.get_user_info`）。

    ⚠️ 判别力**两侧都要有**：analyst 假、super_admin 真。只断言假的那半边的话，
    一个恒返回 `False` 的实现也能过。
    ⚠️ 最后一段是**反向断言**：模块端点不许再回这个键。少了它，将来有人
    "顺手"补回去（两处并存 = 两份真值）测试照样全绿。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    assert _client().get("/api/v1/auth/me").json()["can_configure_external_tools"] is False
    assert _client(role="super_admin").get(
        "/api/v1/auth/me").json()["can_configure_external_tools"] is True
    assert "can_configure_external_tools" not in _client(
        role="super_admin").get("/api/v1/agent/tools").json()


# ═══════════════════════════════════════════════════════════
# 3. SSE 协议（用例 #13 的端点侧）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _fake_agent(monkeypatch):
    """把 `run_agent` 换成一个脚本化的假实现（**不打桩 HTTP 与 SSE 本身**）。

    这样能测到真正属于端点的那部分：事件转发、`done` 载荷、审计、多轮历史的取用。

    🔴 `_install.calls` 逐次记下端点实际传进来的 `history`，供「第二轮真的收到了上一轮
    问答」这类用例断言 —— **只断言事件流是测不出这件事的**：历史是在**端点**里取好、
    作为入参交给 `run_agent` 的，流里不会有它的痕迹。

    ⚠️ 阶段 2 起 `run_agent` 的调用方是 `agent/runner.py`（执行体搬了家），
    所以 patch 目标也跟着搬 —— 打在 `RA` 上**不会报错**，只会打在一个没人读的名字上，
    测试当场红在 `AttributeError`（这是好事：本地化失败比静默失效强）。
    """
    import octoever.agent.runner as _runner

    calls: list[dict] = []

    def _install(events: list[dict], result: dict | None = None):
        # ⚠️ 形参表必须与 `run_agent` 的**真实签名**同步（含 `resume_from`）：
        # 这是个假实现，签名漂了不会静默通过 —— 会当场 `TypeError`
        # （加 `resume_from` 时红过一次，加 `await_outcome` 时又红了一次 ——
        #  那是**好事**：这两次都说明「签名变了而假实现没跟上」不会被静默吞掉）。
        async def _fake(question, ctx, *, history=None, on_event=None,
                 store=None, task_id="", resume_from=None,
                 await_outcome=None):
            calls.append({"question": question, "history": list(history or []),
                          "resume_from": resume_from})
            for e in events:
                on_event(e)
            return result or {
                "answer": "合成答案", "agent_trace": [], "tools_available": ["sql_query"],
                "note": "", "unfinished": "", "iters": 1, "elapsed_ms": 12,
            }
        monkeypatch.setattr(_runner, "run_agent", _fake)

    _install.calls = calls  # type: ignore[attr-defined]
    return _install


def test_run_streams_tool_events_and_done(_user, _fake_agent, monkeypatch):
    """SSE 事件按序送达，`done` 载荷带齐前端要用的字段。

    变异：`done` 里去掉 `unfinished`（或 `agent_trace`）⇒ 变红 ——
    前端要靠它们渲染「未完成」提示与轨迹卡。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([
        {"stage": "llm_delta", "phase": "agent", "step": "0", "cand": 0,
         "reasoning": "", "text": "正在查询…"},
        {"stage": "tool_call", "tool": "sql_query", "args": "question=…", "idx": "0.0"},
        {"stage": "tool_result", "tool": "sql_query", "ok": True, "summary": "3 行",
         "elapsed_ms": 120, "idx": "0.0"},
    ])

    r = _client().post("/api/v1/agent/run", json={"question": "本月案情"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")

    events = _sse_events(r.text)
    # 🔴 首帧是 `task`（🆕 阶段 2）：它把 `task_id` 交给前端 —— 没有它，前端在模型
    # 正跑着的时候**没有暂停按钮可点**（暂停端点要的就是这个 id，而它此前只出现在
    # 终止帧里）。变异：删掉 `start_task` 里那次 emit ⇒ 这条变红。
    assert [e["stage"] for e in events] == [
        "task", "llm_delta", "tool_call", "tool_result", "done"]
    done = events[-1]
    for key in ("answer", "agent_trace", "tools_available", "note", "unfinished",
                "iters", "total_elapsed_ms"):
        assert key in done, f"done 载荷缺 {key}"
    assert done["answer"] == "合成答案"
    # 🆕 2026-11-08：总耗时**必须是 `run_agent` 报的那个数**（假实现给的 12），
    # ⛔ 不是 `perf_counter() - t0`。理由：`t0` 每次尝试各起一个，而人工确认
    # （`file_export` 必经）会断流再恢复 ⇒ 用墙钟会把整个任务说成最后那几秒
    # （用户实测 70s 报成 5.9s）。变异：改回 `round((perf_counter() - t0) * 1000)`
    # ⇒ 这里拿到的是几毫秒不等于 12 ⇒ 红。
    assert done["total_elapsed_ms"] == 12, (
        "总耗时没用 `run_agent` 的累计值 —— 恢复过的任务会被报小一个数量级")


def test_run_streams_error_event_on_failure(_user, _fake_agent, monkeypatch):
    """🔴 流已经开始后出错 ⇒ 只能发流内 `error` 事件（状态码改不了），且**不抛 500**。

    变异：去掉 `except Exception` ⇒ 变红（TestClient 里直接冒异常）。
    """
    import octoever.agent.runner as _runner
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})

    async def _boom(question, ctx, *, on_event=None, store=None, task_id="",
                    resume_from=None, await_outcome=None):
        raise RuntimeError("上游炸了")

    monkeypatch.setattr(_runner, "run_agent", _boom)

    r = _client().post("/api/v1/agent/run", json={"question": "x"})
    assert r.status_code == 200, "流已开始，状态码不该变"
    events = _sse_events(r.text)
    assert events[-1]["stage"] == "error"
    assert events[-1]["code"] == "agent_failed"
    # 不把底层异常细节回给客户端
    assert "上游炸了" not in r.text


# ═══════════════════════════════════════════════════════════
# 4. 🔴 恰好一条审计（用例 #8 的端点侧）
# ═══════════════════════════════════════════════════════════

def test_exactly_one_audit_per_request(_user, _fake_agent, monkeypatch):
    """🔴 一次提问写**恰好一条**审计，动作名是「智能调度」。

    变异：去掉 `audit_action(...)` ⇒ 变红（0 条）。
    另一半（工具子查询**不写**审计）由 `record=False` 保证，
    见 tests/test_pipeline_record_flag.py::test_record_false_skips_history_and_audit。
    两条合起来才是「1 条」这个不变量。
    """
    import octoever.api.deps as _deps
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})

    written: list[tuple] = []
    # ⚠️ 审计的写入点搬到了 `agent/runner.py::_emit_terminal`，而它**在函数内**
    # 懒导入 `audit_action`（模块层导入会踩循环 import，见那边的注释）⇒
    # 唯一可拦截的点是 `api.deps` 自己的模块属性。断言一个字没改。
    monkeypatch.setattr(_deps, "audit_action",
                        lambda request, action, detail: written.append((action, detail)))
    _fake_agent([], result={
        "answer": "答", "tools_available": ["sql_query"], "note": "", "unfinished": "",
        "iters": 2, "elapsed_ms": 5,
        "agent_trace": [{"tool": "sql_query", "args": "q", "ok": True,
                         "elapsed_ms": 88, "summary": "s"}],
    })

    _client().post("/api/v1/agent/run", json={"question": "本月案情"})

    assert len(written) == 1, f"写了 {len(written)} 条审计，应为 1 条"
    action, detail = written[0]
    assert action == "智能调度"
    # 轨迹要进 detail —— 事后复盘「模型到底调了什么」全靠它
    assert "sql_query" in detail
    # 问题原文要截断后入档（审计表不是全文存储）
    assert "本月案情" in detail


def test_audit_category_is_registered():
    """审计动作名必须在 `CATEGORY_MAP` 里有归属 —— 否则整批记录落进「其他」。

    变异：从 `audit_log.CATEGORY_MAP` 里删掉 `"智能调度"` ⇒ 变红。
    """
    from octoever.utils.audit_log import CATEGORY_ORDER, category_for_action
    assert category_for_action("智能调度") != "其他"
    assert category_for_action("智能调度") in CATEGORY_ORDER


# ═══════════════════════════════════════════════════════════
# 5. 🔴 托管白名单（用例 #3）
# ═══════════════════════════════════════════════════════════

def test_agent_page_is_anonymous_and_actually_renders():
    """🔴 `/agent` 页面壳**匿名可达**，且真的渲染得出来（200，不是 500）。

    变异：从 `_PUBLIC_EXACT` 删掉 `"/agent"` ⇒ 401 ⇒ 变红。

    为什么页面壳必须公开：模块开关的**空态只能在 SPA 内渲染** ——
    页面壳不带 Authorization（整页导航），壳里也塞不进按租户的信息。
    （`_PUBLIC_EXACT` 里那两行注释写的就是这件事。）

    🔴 断言的是 **200 而不是「非 401」**：产物没入库时这里返回的是 **500**
    （`main.py` 的 `_PAGES` 处理函数直接读文件，读不到就抛），「非 401」会把它放过 ——
    那正是这个端点最可能的故障形态。
    """
    from octoever.middleware.tenant import _PUBLIC_EXACT

    assert "/agent" in _PUBLIC_EXACT

    r = TestClient(app).get("/agent")
    assert r.status_code == 200, (
        f"/agent 返回 {r.status_code} —— 多半是 static/agent-dist/index.html 没入库"
        "（npm run build 的产物要提交）"
    )
    assert "智能调度" in r.text


def test_agent_dist_prefix_is_whitelisted():
    """🔴 `/agent-dist/` 在 `_PUBLIC_PREFIXES` 里，且该前缀下的请求真的不被 401 拦。

    变异：删掉 `_PUBLIC_PREFIXES` 里的 `"/agent-dist/"` ⇒ 变红。

    ⚠️ **诚实说明**：今天构建出来的产物只有 `.js` 与 `.css`，而 tenant 中间件下游还有一条
    「非 `/api/` 且以 `.js/.css/...` 结尾 ⇒ 放行」的兜底 —— 所以**就今天的产物而言**，
    这条白名单与那条兜底是重叠的，删掉它 js 仍能加载。本用例守的是**机制本身**
    （路径前缀的匿名可达性），不是一次现成的白屏；用的是**不带豁免后缀**的路径，
    这样删掉白名单就真的 401，而不是被兜底悄悄救回来（否则就是个空用例）。
    """
    from octoever.middleware.tenant import _PUBLIC_PREFIXES

    assert "/agent-dist/" in _PUBLIC_PREFIXES
    assert TestClient(app).get("/agent-dist/").status_code != 401


def test_agent_dist_assets_are_committed_and_served():
    """产物真的入库、且能被匿名取到 —— 这条同时守住「忘了 `npm run build` 后 `git add`」。

    变异：删掉 `src/octoever/static/agent-dist/js/*.js` ⇒ 变红。
    `main.py` 的 mount 是**有条件**的（`if agent_dist.exists()`，与 crawl/extraction 同形），
    所以产物缺失时不会报错，只会**静默没挂** → 页面 200 但 js 404 → 白屏。
    """
    import octoever

    dist = Path(octoever.__file__).parent / "static" / "agent-dist"
    js = sorted((dist / "js").glob("*.js"))
    assert js, f"{dist}/js 下没有构建产物 —— npm run build 之后请把产物提交上去"

    anon = TestClient(app)
    for f in js:
        assert anon.get(f"/agent-dist/js/{f.name}").status_code == 200


def test_agent_dist_is_mounted_and_whitelisted_together(monkeypatch, tmp_path):
    """防空转：`/agent-dist` 这个前缀**真的**有对应的 static mount。

    变异：删掉 main.py 的 mount 而只留白名单 ⇒ 变红。
    没有这条，白名单里那个字符串就是一条「以为放行了，其实没这条」的死配置
    —— 而它的失败形态正是最难查的那一种：js 404、`index.html` 200、**白屏**。
    """
    from starlette.routing import Mount

    from octoever.main import app as _app

    names = {getattr(r, "name", "") for r in _app.routes if isinstance(r, Mount)}
    assert "agent_dist" in names, (
        "main.py 没挂 /agent-dist —— 白名单放行了却没有这个静态目录，表现为白屏"
    )


# ═══════════════════════════════════════════════════════════
# 4. 多轮上下文与会话持久化（本批新增）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _second_user(_jwt_secret):
    """第二个用户 —— 越权用例需要「同租户的另一个人」。"""
    from octoever.auth.user_store import UserStore
    UserStore().create("other_user", "Other@12345", TENANT, role="analyst")


def _run(client, question: str, **extra):
    return client.post("/api/v1/agent/run", json={"question": question, **extra})


def _done_of(resp) -> dict:
    """取出 SSE 流里的 `done` 事件。"""
    for ev in _sse_events(resp.text):
        if ev.get("stage") == "done":
            return ev
    raise AssertionError(f"流里没有 done 事件：{resp.text[:400]}")


def test_run_lazily_creates_a_conversation_and_returns_its_id(_user, _fake_agent, monkeypatch):
    """`conversation_id` 不传 ⇒ 懒建一条线程，`done` 回吐 id。

    变异：`done` 载荷去掉 `conversation_id` ⇒ 变红 ——
    前端拿不到 id 就续不上下一轮，多轮上下文等于没做。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])

    ev = _done_of(_run(_client(), "本月案情"))
    assert ev["conversation_id"], "done 里没有回吐 conversation_id"


def test_second_round_receives_the_previous_turn_as_history(_user, _fake_agent, monkeypatch):
    """🔴 第二轮带上 `conversation_id` ⇒ `run_agent` 收到的 `history` 里有上一轮的问答。

    这是本批的**核心目的**：「那按这个口径再算一次」要能接得上。

    变异：端点不把 `store.history(...)` 传给 `run_agent`（或传 `history=[]`）⇒ 变红。
    ⚠️ 只断言 SSE 事件是测不出这件事的 —— 历史不经过事件流。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([], result={
        "answer": "第一轮的答案", "agent_trace": [], "tools_available": [],
        "note": "", "unfinished": "", "iters": 1, "elapsed_ms": 1,
    })
    client = _client()

    cid = _done_of(_run(client, "本月案件的同比"))["conversation_id"]
    _run(client, "那按这个口径再算一次", conversation_id=cid)

    history = _fake_agent.calls[-1]["history"]
    assert history == [("本月案件的同比", "第一轮的答案")], history


def test_conversation_get_restores_turns_with_trace(_user, _fake_agent, monkeypatch):
    """刷新恢复：`GET /agent/conversation` 能拿回 `question` / `answer` / `trace`。

    变异：`append_turn` 不写 `trace` ⇒ 变红 —— 前端要靠它重绘过程卡。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([], result={
        "answer": "合成答案",
        "agent_trace": [{"tool": "sql_query", "ok": True, "elapsed_ms": 120}],
        "tools_available": ["sql_query"], "note": "", "unfinished": "", "iters": 2,
        "elapsed_ms": 500,
    })
    client = _client()
    _run(client, "本月案情")

    body = client.get("/api/v1/agent/conversation").json()
    assert body["count"] == 1
    t = body["turns"][0]
    assert t["question"] == "本月案情"
    assert t["answer"] == "合成答案"
    assert t["trace"] == [{"tool": "sql_query", "ok": True, "elapsed_ms": 120}]


def test_conversation_get_is_empty_for_a_new_user_not_404(_user, monkeypatch):
    """🔴 空线程是**正常初态**，必须 200 + 空轮次，不能 404。

    变异：改成 `raise HTTPException(404)` ⇒ 变红 —— 前端首次进入就报错。
    """
    _stub_features(monkeypatch, {"agent": True})

    r = _client().get("/api/v1/agent/conversation")
    assert r.status_code == 200, r.text
    assert r.json() == {"conversation_id": "", "turns": [], "count": 0}


def test_conversation_get_does_not_return_tools_available(_user, monkeypatch):
    """🔴 `GET /agent/conversation` **不回吐** `tools_available` / `note`。

    变异：把 `build_tools` 的结果也塞进这个端点 ⇒ 变红。
    理由：它们只依赖租户、与会话无关，已有 `GET /agent/tools`。塞进来等于把装配规则
    复制到第二个端点，将来改装配口径时两处必然漂移。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})

    body = _client().get("/api/v1/agent/conversation").json()
    assert "tools_available" not in body
    assert "note" not in body


def test_new_conversation_rotates_and_leaves_old_turns_behind(_user, _fake_agent, monkeypatch):
    """🔴 「新对话」= **轮转**：返回新 id，且旧线程的轮次**不在**新线程里。

    变异：`POST /conversation` 改成复用当前线程 ⇒ 变红（新线程会带着旧轮次）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()

    old = _done_of(_run(client, "旧线程的问句"))["conversation_id"]
    new = client.post("/api/v1/agent/conversation").json()["conversation_id"]

    assert new and new != old
    body = client.get("/api/v1/agent/conversation").json()
    assert body["conversation_id"] == new
    assert body["turns"] == [], "新线程里带着旧线程的轮次"


def test_new_conversation_survives_a_refresh_without_asking_anything(
        _user, _fake_agent, monkeypatch):
    """🔴 「新对话」后**不提问直接刷新** ⇒ 拿到的仍是新的空线程。

    这条是**新增 `POST /agent/conversation` 的全部理由**（设计评审的结论）。
    若「新对话」只在前端清状态、等下次 run 懒建，这里 `GET` 会按 `updated_at`
    返回数据库里最新那条**旧**线程 —— 「新对话」静默失效。

    变异：去掉 `POST /conversation`（改回纯前端清状态）⇒ 本用例无法表达，
    退化成 `test_new_conversation_rotates_...` 那条。两处一起把 D3 钉住。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()

    old = _done_of(_run(client, "旧线程的问句"))["conversation_id"]
    new = client.post("/api/v1/agent/conversation").json()["conversation_id"]
    assert new != old

    # 「刷新」= 重新拉当前线程
    body = client.get("/api/v1/agent/conversation").json()
    assert body["conversation_id"] == new, "点完「新对话」再刷新，退回了旧线程"
    assert body["turns"] == []


# ═══════════════════════════════════════════════════════════
# 5. 🔴 会话归属（本批唯一的安全面）
# ═══════════════════════════════════════════════════════════

def test_another_users_conversation_id_is_404_and_leaks_nothing(
        _user, _second_user, _fake_agent, monkeypatch):
    """🔴 越权：拿别人的 `conversation_id` ⇒ **404**，且响应体**不含**那条线程的任何内容。

    变异：端点只按 `conversation_id` 取历史、不校验归属 ⇒ 变红
    （别人的问答原文会被注入模型并**合成进你的答案** —— 比直接回显更隐蔽）。

    ⚠️ 是 404 不是 403：403 等于承认「这条 id 存在，只是不归你」，
    拿 id 试一遍就能枚举出别人有哪些线程（照 `routes_alerts._require_rule_in_scope`）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([], result={
        "answer": "机密答案", "agent_trace": [], "tools_available": [],
        "note": "", "unfinished": "", "iters": 1, "elapsed_ms": 1,
    })

    victim = _client("agent_user")
    cid = _done_of(_run(victim, "机密问句"))["conversation_id"]

    r = _run(_client("other_user"), "偷看", conversation_id=cid)
    assert r.status_code == 404, f"期望 404，实得 {r.status_code}：{r.text[:200]}"
    assert "机密" not in r.text, "404 的响应体里泄漏了别人的内容"
    assert cid not in r.text, "404 的响应体里回显了别人的 conversation_id"
    # 关键：越权请求**根本没跑到模型**（否则内容已经被注入上游了）
    assert [c for c in _fake_agent.calls if c["question"] == "偷看"] == [], \
        "越权的请求竟然调用了模型"


def test_cross_tenant_conversation_id_is_404(_user, _fake_agent, monkeypatch):
    """🔴 跨租户同理 404 —— 只校验 `username` 不校验 `tenant_id` 会漏掉这一条。

    变异：store 的过滤条件去掉 `tenant_id` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])

    cid = _done_of(_run(_client("agent_user"), "本租户的问句"))["conversation_id"]

    from octoever.auth.jwt_handler import create_token
    other = TestClient(app, headers={
        "Authorization": f"Bearer {create_token('agent_user', 'another-tenant', 'analyst')}"})
    r = other.post("/api/v1/agent/run",
                   json={"question": "偷看", "conversation_id": cid})
    assert r.status_code == 404, r.text[:200]


def test_current_user_rejects_a_blank_username():
    """🔴 取不到用户名时 `_current_user` **必须报错**，绝不回落空串。

    变异：`raise` 改成 `return ""` ⇒ 变红。

    ⚠️ 这条走**函数级**而不是端点级：`(tenant_id, username)` 桶里的空串会让同租户
    所有无用户名的调用者**共用一条线程**（A 的问答被 B 看到）。
    照抄 `routes_alerts._current_user` 的同一条判例。
    """
    from fastapi import HTTPException

    import octoever.api.routes_agent as RA

    for scope in ({}, {"username": ""}, {"username": "   "}, {"username": None}):
        class _Req:
            def __init__(self, s):
                self.scope = s

        with pytest.raises(HTTPException) as ei:
            RA._current_user(_Req(scope))
        assert ei.value.status_code == 400, scope

    # 正常的用户名照常放行（不是「一律拒绝」）
    # ⚠️ `scope` 走**实例属性**而不是类属性：类属性写成可变字面量会被 RUF012 判为
    #    共享可变默认值（同 `_Req` 的形状，也省一次 `ClassVar` 导入）。
    class _Ok:
        def __init__(self, s):
            self.scope = s

    assert RA._current_user(_Ok({"username": " agent_user "})) == "agent_user"


def test_store_is_built_from_the_authenticated_user(_user, _fake_agent, monkeypatch):
    """端点构造 store 用的是**认证中间件给的**用户名，不是请求体里的任何东西。

    变异：`_store()` 从 `request.scope.get("username", "")` 取 ⇒ 本用例仍绿
    （那条路也是认证给的），所以这条**不**替代 `test_current_user_rejects_a_blank_username`；
    它守的是另一件事：归属维度确实来自 scope。
    """
    import octoever.api.routes_agent as RA

    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])

    seen: list[tuple[str, str]] = []
    real = RA.AgentConversationStore

    def _spy(tenant_id, username):
        seen.append((tenant_id, username))
        return real(tenant_id, username)

    monkeypatch.setattr(RA, "AgentConversationStore", _spy)
    _run(_client(), "问")

    assert seen, "端点没有构造 store"
    assert seen[0] == (TENANT, "agent_user"), seen


# ═══════════════════════════════════════════════════════════
# 6. 落库位置与闸门
# ═══════════════════════════════════════════════════════════

def test_done_is_still_emitted_when_persisting_fails(_user, _fake_agent, monkeypatch):
    """🔴 落库失败**不能连累**一个已经生成好的答案：`done` 必须照发。

    变异：把 `store.append_turn` 挪进 `_drive()` 那个裸 `try`（或去掉它自己的
    兜底 try/except 并让异常冒泡）⇒ 变红 —— 用户会因为一次 DB 抖动丢掉整段答案。
    """
    import octoever.api.routes_agent as RA

    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])

    class _Boom:
        def __init__(self, *_a, **_kw):
            pass

        def create(self):
            return "c_boom"

        def owns(self, _cid):
            return True

        def history(self, _cid, limit=None):
            return []

        def append_turn(self, *_a, **_kw):
            raise RuntimeError("DB 挂了")

        def current(self):
            return "", []

    monkeypatch.setattr(RA, "AgentConversationStore", _Boom)

    ev = _done_of(_run(_client(), "本月案情"))
    assert ev["answer"], "答案丢了"


def test_new_conversation_endpoints_403_when_module_disabled(_user, monkeypatch):
    """🔴 `agent` 关闭 ⇒ 两个新端点也必须 **403**（新端点最容易漏挂闸）。

    变异：新端点忘了写 `dependencies=_GATE` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": False})
    client = _client()

    assert client.get("/api/v1/agent/conversation").status_code == 403
    assert client.post("/api/v1/agent/conversation").status_code == 403


def test_conversation_endpoints_require_auth(monkeypatch):
    """未登录 ⇒ 401（照既有两条端点的口径）。"""
    _stub_features(monkeypatch, {"agent": True})
    anon = TestClient(app)

    assert anon.get("/api/v1/agent/conversation").status_code in (401, 403)
    assert anon.post("/api/v1/agent/conversation").status_code in (401, 403)


# ═══════════════════════════════════════════════════════════
# 会话列表（看 / 切 / 改名 / 删）—— 2026-10-05
# ═══════════════════════════════════════════════════════════
#
# ⚠️ 注意路径只差一个 `s`：`/agent/conversation`（单数）= **当前**线程；
# `/agent/conversations`（复数）= 列表 / 操作**某一条**。本组全部走复数。

def _thread(client, question="本月案件同比") -> str:
    """跑一轮问答，返回那条线程的 id（顺带保证它有 ≥1 轮）。"""
    return _done_of(_run(client, question))["conversation_id"]


def test_list_conversations_excludes_empty_threads(_user, _fake_agent, monkeypatch):
    """🔴 点「新对话」留下的**零轮次**行不许出现在列表里。

    ⚠️ 这条守的是**正确性**不是性能：`.limit(100)` 之后再在 Python 里筛空线程，
    会让「库里有 300 条非空线程」的列表**静默返回 0 条**。

    🔴🔴 **变异要两处改动，⛔ 不是「join 改 outerjoin」**（2026-10-05 当场跑过：
    只改 `join()` ⇒ 用例**照绿** —— `WHERE` 里的 `TurnModel.tenant_id` 压在右侧表上，
    SQL 语义会把外连接拽回内连接）。真要弄坏：**同时**把租户条件从 `WHERE` 挪进 `ON`
    （= 人做外连接时的自然写法）⇒ 空线程冒出来 ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()

    cid = _thread(client)
    empty = client.post("/api/v1/agent/conversation").json()["conversation_id"]

    body = client.get("/api/v1/agent/conversations").json()
    ids = [c["conversation_id"] for c in body["conversations"]]
    assert cid in ids
    assert empty not in ids, "零轮次线程混进列表了（点几次「新对话」就有几条垃圾）"
    assert body["count"] == len(ids)


def test_list_conversations_row_has_the_three_display_fields(_user, _fake_agent, monkeypatch):
    """每行要有**标题 / 轮次数 / 时间** —— 前端那行显示「12 轮 · 3 天前」。

    🔴 `turns` 是**轮次数（整数）**，与 `turns()` 那个返回轮次数组的方法**不是一个东西** ——
    名字撞得很近。变异：把 `list_threads` 的 `"turns"` 改成轮次数组 ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()

    cid = _thread(client)

    (row,) = client.get("/api/v1/agent/conversations").json()["conversations"]
    assert row["conversation_id"] == cid
    assert row["title"] == "本月案件同比"
    assert row["turns"] == 1, "轮次数必须是整数，不是轮次数组"
    assert row["updated_at"] and row["created_at"]


def test_conversation_by_id_reports_first_seq(_user, _fake_agent, monkeypatch):
    """🔴 `first_seq` = 首条轮次的 `seq`，前端靠它提示「更早的记录已清理」。

    这里**手工删掉第 1 轮**来复现 TTL 的效果（会话按 `updated_at` 判超期、
    轮次按 `created_at` ⇒ "还活着但很老"的线程，早期轮次会被删掉）。

    变异：`first_seq` 改成恒 `1`（或前端自己按 `seq` 缺口推）⇒ 变红。
    🔴 分工的成文依据是 `ExtView.vue` 那段 `probedAt` 的注释：**判断在后端、前端只表述**
    ⇒ ⛔ 别在前端按缺口自己推，否则"什么算被清理"有了两份定义。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()
    cid = _thread(client)
    _run(client, "第二轮", conversation_id=cid)

    body = client.get(f"/api/v1/agent/conversations/{cid}").json()
    assert body["first_seq"] == 1, "正常线程不该提示「更早的已清理」"
    assert body["count"] == 2

    from octoever.models.agent import AgentTurn as TurnModel
    from octoever.models.base import get_meta_session

    session = get_meta_session()
    try:
        session.query(TurnModel).filter(TurnModel.conversation_id == cid,
                                        TurnModel.seq == 1).delete()
        session.commit()
    finally:
        session.close()

    body = client.get(f"/api/v1/agent/conversations/{cid}").json()
    assert body["first_seq"] == 2, "早期轮次被清理了，首条 seq 却还说是 1"
    assert body["count"] == 1


def test_conversation_by_id_is_404_for_another_user(
        _user, _second_user, _fake_agent, monkeypatch):
    """🔴 越权一律 **404**（⛔ 不是 403）—— 403 等于承认这条 id 存在、可被枚举。

    变异：改成 `raise HTTPException(403)` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    cid = _thread(_client())

    assert _client("other_user").get(
        f"/api/v1/agent/conversations/{cid}").status_code == 404
    assert _client().get("/api/v1/agent/conversations/deadbeef0000").status_code == 404


def test_rename_rejects_blank_titles(_user, _fake_agent, monkeypatch):
    """🔴🔴 空 / 全空白 ⇒ **400**（`min_length=1` 拦不住 `"   "`）。

    允许存进空串的话，下一轮提问会被 `append_turn:202` 的
    `if not conv.title or conv.title == "新对话"` 当成"还没起过名"直接覆盖
    ⇒ 用户看到**「我改的名字自己变回去了」**，而且**不报错**。

    变异：端点层去掉 `if not title: raise 400`，改成直接存 `req.title` ⇒ 变红
    （`"   "` 会 200）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()
    cid = _thread(client)

    for blank in ("", "   ", "\t\n "):
        r = client.patch(f"/api/v1/agent/conversations/{cid}", json={"title": blank})
        assert r.status_code in (400, 422), f"空标题被接受了：{blank!r} → {r.status_code}"


def test_rename_survives_the_next_turn(_user, _fake_agent, monkeypatch):
    """🔴 改过的名字**下一轮提问不许被覆盖**（= 404 + 400 两道闸焊死的那条不变式）。

    变异：`AgentConversationStore.rename` 里改成 `row.title = (title or "")`（不拦空）
    且端点层去掉 400 ⇒ 本用例仍绿（这里传的是非空值）⇒ 所以**空**那一半
    由 `test_rename_rejects_blank_titles` 单独守，两条合起来才是完整的不变式。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()
    cid = _thread(client, "帮我看看这个")

    r = client.patch(f"/api/v1/agent/conversations/{cid}", json={"title": "案件同比口径确认"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "案件同比口径确认"

    _run(client, "再算一次", conversation_id=cid)

    (row,) = client.get("/api/v1/agent/conversations").json()["conversations"]
    assert row["title"] == "案件同比口径确认", "改的名字被下一轮提问覆盖了"


def test_rename_is_404_for_another_user(_user, _second_user, _fake_agent, monkeypatch):
    """🔴 越权改名 ⇒ 404，且**原名不变**。变异：端点改成不查 `owns` ⇒ 变红。"""
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()
    cid = _thread(client, "原名")

    r = _client("other_user").patch(
        f"/api/v1/agent/conversations/{cid}", json={"title": "被改了"})
    assert r.status_code == 404
    assert client.get("/api/v1/agent/conversations").json()["conversations"][0]["title"] == "原名"


def test_rename_does_not_reorder_the_list(_user, _fake_agent, monkeypatch):
    """🔴 改名 **不 bump `updated_at`** ⇒ 那一行**不当着用户的面跳走**。

    变异：`rename` 里加 `row.updated_at = datetime.now()` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()
    older = _thread(client, "早的那条")
    newer = _thread(client, "晚的那条")

    before = [c["conversation_id"] for c in client.get("/api/v1/agent/conversations").json()["conversations"]]
    assert before == [newer, older]

    client.patch(f"/api/v1/agent/conversations/{older}", json={"title": "改个名"})

    after = [c["conversation_id"] for c in client.get("/api/v1/agent/conversations").json()["conversations"]]
    assert after == before, "改名把那一行顶到最前面了"


def test_delete_conversation_drops_the_thread_and_audits_without_the_title(
        _user, _fake_agent, monkeypatch):
    """🔴 删除：线程连同轮次一起没；**进审计**，但审计里 ⛔ **不带 `title`**。

    为什么要审计：TTL 清理**已经**审计了「删会话」（`retention.py:64` 的 `agent.retention`）
    ⇒ 用户主动删却不记，审计表里这一类事件**只有系统那一半**，事后回看会以为"没人删过"。
    🔴 为什么不记 title：`title = question[:40]`，**它就是用户的原始问题**，
    而**审计的可见范围比内容宽**（同 `routes_agent.py:1160-1161` 那条提示词的判例）。

    变异：① 去掉 `audit(...)` ⇒ 变红；② detail 里加上 `title` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()
    cid = _thread(client, "含内部表名的问句 dwd_case_detail")

    import octoever.utils.audit_log as AuditMod

    seen: list[tuple] = []
    monkeypatch.setattr(AuditMod, "audit",
                        lambda user, action, detail, ip="": seen.append((user, action, detail, ip)))

    r = client.delete(f"/api/v1/agent/conversations/{cid}")
    assert r.status_code == 200, r.text
    assert r.json()["turns"] == 1

    assert client.get("/api/v1/agent/conversations").json()["conversations"] == []
    assert client.get(f"/api/v1/agent/conversations/{cid}").status_code == 404
    assert client.post("/api/v1/agent/conversation").json()["conversation_id"]

    assert len(seen) == 1, "删除没进审计"
    _user_name, action, detail, _ip = seen[0]
    assert "会话" in action
    assert cid in detail and "轮次=1" in detail
    assert "dwd_case_detail" not in detail, "审计里带了 title —— 那就是用户的原始问题"


def test_delete_current_thread_leaves_the_empty_state(_user, _fake_agent, monkeypatch):
    """✅ 删「当前」那条**服务端零特殊分支**：之后 `GET /conversation` 回到空态（**不是 404**）。

    变异：删当前时顺手把 `current()` 改成 404 ⇒ 变红（前端首屏就会报错）。
    """
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()
    cid = _thread(client)

    assert client.delete(f"/api/v1/agent/conversations/{cid}").status_code == 200

    body = client.get("/api/v1/agent/conversation").json()
    assert body == {"conversation_id": "", "turns": [], "count": 0}


def test_delete_is_404_for_another_user(_user, _second_user, _fake_agent, monkeypatch):
    """🔴 越权删 ⇒ 404，且那条线程**还在**。变异：端点不查 `owns` ⇒ 变红。"""
    _stub_features(monkeypatch, {"agent": True, "nl2sql": True})
    _fake_agent([])
    client = _client()
    cid = _thread(client)

    assert _client("other_user").delete(
        f"/api/v1/agent/conversations/{cid}").status_code == 404
    assert client.get(f"/api/v1/agent/conversations/{cid}").status_code == 200


def test_conversation_list_endpoints_403_when_module_disabled(_user, monkeypatch):
    """🔴 `agent` 关闭 ⇒ **四条新端点全部 403**（新端点最容易漏挂闸）。

    变异：任一条忘了写 `dependencies=_GATE` ⇒ 变红。
    """
    _stub_features(monkeypatch, {"agent": False})
    client = _client()

    assert client.get("/api/v1/agent/conversations").status_code == 403
    assert client.get("/api/v1/agent/conversations/x").status_code == 403
    assert client.patch("/api/v1/agent/conversations/x",
                        json={"title": "t"}).status_code == 403
    assert client.delete("/api/v1/agent/conversations/x").status_code == 403


def test_conversation_list_endpoints_require_auth(monkeypatch):
    """未登录 ⇒ 401/403（照既有两条端点的口径）。"""
    _stub_features(monkeypatch, {"agent": True})
    anon = TestClient(app)

    assert anon.get("/api/v1/agent/conversations").status_code in (401, 403)
    assert anon.delete("/api/v1/agent/conversations/x").status_code in (401, 403)
