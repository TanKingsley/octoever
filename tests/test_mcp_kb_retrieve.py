"""③ P1 —— `octoever_kb_search` 必须打**正式端点**，不是 `test-retrieve`。

## 为什么值得单开一个文件

设计稿 §6.5 把这件事记成一条**坏味道**：`octoever_kb_search` 底层是
`POST /kb/{kb_id}/test-retrieve` —— 名字里带 `test-`。那是给「试检索」调试面板
做的端点，**语义稳定性没有承诺**（调试面板想改返回结构随时可以改）。而 MCP 工具
是**对外契约**，不能建在一个没有承诺的端点上。

所以 P1 补了正式的 `POST /kb/{kb_id}/retrieve`，两者**同实现、两承诺**。
🔴 「同实现」意味着**没有重复代码可以合并掉** —— 这条很容易被下一个人当成
「这俩不是一样吗，删一个」而处理掉。本文件就是那条决定的守卫。

## 三层判据，各防一种静默失效

1. **源码级**：`octoever_kb_search` 的回环目标只能是 `/{kb_id}/retrieve`。
   防「有人顺手改回 test-retrieve」。
2. **线上级**：那条路径**真的注册在 app 上**，且打过去不是框架的
   `{"detail":"Not Found"}`。防「路径写对了但服务端没有这条路由」——
   回环会拿到 404，而 404 会被 `errors.map_status` 翻译成一句中文，
   **看着像「知识库不存在」**，于是没人想到是路由没注册。
3. **保留级**：`test-retrieve` 三处**都还在**。防「为了去重把调试面板的端点删了」。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from octoever.main import app

SERVER_PY = (
    Path(__file__).resolve().parent.parent / "src" / "octoever" / "mcp" / "server.py"
)

#: 回环该打的那个（正式）。
_FORMAL = "/api/v1/kb/{kb_id}/retrieve"

#: 回环**不许**打的那个（调试面板的，不承诺语义稳定）。
_TEST_ONLY = "/api/v1/kb/{kb_id}/test-retrieve"


@pytest.fixture(autouse=True)
def _real_jwt(monkeypatch):
    """关掉 test-bypass 并钉一个 jwt_secret。

    🔴 bypass 开着时任何鉴权判定都退化成「都能」，用例变成空用例 —— 本仓记过档的坑。
    """
    import octoever.config as _config
    monkeypatch.setattr(_config.settings, "jwt_secret",
                        "test-secret-for-mcp-kb-retrieve-0123456789", raising=False)
    monkeypatch.setattr(_config.settings, "test_auth_bypass", "", raising=False)


def _client(username: str, role: str = "viewer") -> TestClient:
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    UserStore().create(username, "Dummy@12345", "default", role=role)
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(username, 'default', role)}"})


# ══ 1. 源码级：回环目标 ═══════════════════════════════════════════════

def test_kb_search_targets_the_formal_endpoint():
    """`octoever_kb_search` 的回环目标必须是正式的 `retrieve`。

    判据用**整条路径串**（带 `/api/v1/kb/` 前缀和闭合引号），不是裸
    `test-retrieve`：源码注释里会提到后者来解释「为什么不打它」，裸串会误报。
    """
    src = SERVER_PY.read_text(encoding="utf-8")
    assert f'"{_FORMAL}"' in src, (
        f"octoever_kb_search 没有走正式检索端点 {_FORMAL}"
    )
    assert f'"{_TEST_ONLY}"' not in src, (
        "octoever_kb_search 又打回了 test-retrieve —— 那个端点不承诺语义稳定（§6.5），"
        "对外工具不能建在它上面"
    )


# ══ 2. 线上级：正式端点真的存在 ═══════════════════════════════════════

def test_formal_endpoint_is_registered_and_not_framework_404():
    """🔴 打一个不存在的 kb_id：要拿到**业务 404**，不是框架的 `Not Found`。

    这条判据的要点是**把两种 404 分开**：

    - 路由没注册 ⇒ FastAPI 回 `{"detail": "Not Found"}`（英文、泛化）；
    - 路由在、库不存在 ⇒ `_get_kb` 回 `{"detail": "知识库不存在"}`。

    两者 HTTP 状态码**都是 404** ⇒ 只看状态码的话，「路由根本没注册」和
    「知识库不存在」长得一模一样，而前者会让整个工具静默失效（见文件头第 2 条）。

    这条路径**不会碰检索**（`_get_kb` 在 `get_doc_store` 之前就抛了），
    所以不需要起 embedding / reranker，也不会真的去打站。
    """
    r = _client("kb_probe").post("/api/v1/kb/does-not-exist-xyz/retrieve",
                                 json={"question": "随便问问"})
    assert r.status_code == 404, f"{r.status_code}: {r.text[:300]}"
    detail = (r.json() or {}).get("detail")
    assert detail != "Not Found", (
        "拿到的是框架 404 —— 说明这条路由**没有注册**，回环会静默失效"
    )
    assert detail == "知识库不存在", f"404 的原因不是「库不存在」：{detail!r}"


@pytest.mark.parametrize("question", ["   ", "正常问题"])
def test_formal_endpoint_behaves_identically_to_test_retrieve(question):
    """🔴 「同实现、两承诺」的后半句：**行为**必须逐字一致。

    只有「两承诺」没有「同实现」的话，正式端点会随开发慢慢漂移 —— 而它是对外
    契约，漂移的代价由外部调用方承担。

    判据是**同一个输入下两个端点的响应逐字节相同**（状态码 + 正文）。
    用不存在的库 ⇒ 永远走不到真的检索，所以这条不需要 embedding / reranker，
    也不会打外网。两个用例（空问题 / 正常问题）覆盖「先查库还是先校验参数」
    这个顺序差异 —— 若两个端点把顺序写反了，同一输入下正文就会不同。
    """
    payload = {"question": question}
    c = _client("kb_probe2")

    formal = c.post("/api/v1/kb/does-not-exist-xyz/retrieve", json=payload)
    legacy = c.post("/api/v1/kb/does-not-exist-xyz/test-retrieve", json=payload)

    assert formal.status_code == legacy.status_code, (
        f"同一输入下状态码不同：retrieve={formal.status_code} / "
        f"test-retrieve={legacy.status_code}"
    )
    assert formal.json() == legacy.json(), (
        f"同一输入下正文不同：\n  retrieve={formal.text[:200]}\n"
        f"  test-retrieve={legacy.text[:200]}"
    )


# ══ 3. 保留级：调试面板那三处不许被「去重」掉 ═════════════════════════

def test_the_three_test_retrieve_endpoints_are_still_there():
    """`test-retrieve` 有三处既有调用方，**一处都不许删**。

    设计稿 §6.5 只说要「补一个正式端点」，没说可以动旧的。删掉任一处 =
    替「试检索」调试面板改契约（前端会直接 404）。

    🔴 **判据用 `openapi()` 的路由表，不 `TestClient` 真打。** 三处里
    `/api/v1/docs/test-retrieve` 是**全局检索**（不接 kb_id）：打它会真的跑一次
    召回 —— 测试里会加载 embedding 模型、真查 chroma、按环境不同耗时与结果都不一样。
    「路由还在不在」是个静态事实，路由表就能回答，没必要为此付一次真检索的代价。
    """
    paths = app.openapi().get("paths", {})
    for label, p in (
        ("按库", "/api/v1/kb/{kb_id}/test-retrieve"),
        ("按文件夹", "/api/v1/kb/folder/{folder_id}/test-retrieve"),
        ("全局 docs", "/api/v1/docs/test-retrieve"),
    ):
        assert p in paths, (
            f"{label}的 test-retrieve 路由没了（{p}）—— 「试检索」调试面板会直接 404。"
            f"P1 只要求**新增**正式端点，不要求动旧的。"
        )

    # 反向：正式端点也在。与上一条合起来说明是「并存」而不是「替换」。
    assert _FORMAL in paths, f"正式端点 {_FORMAL} 没有注册"
