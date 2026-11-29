"""领域包身份：前端行业标签 vs 后端领域包 —— 两边对不上时**必须说得出来**。

`docs/police-wiring-map.md` §4 的验收项 3：前端的 `manifest.js` 与后端的领域包
必须同 `pack_id` + `pack_version`，否则会出现「界面写着公安、取数按金融」
而**两边都不报错**。

这条链上有两个各自的静默失效：

1. 前端写了一个不存在的包 id（比如 `"police"`，而真值是 `"public-security"`）
   ⇒ 界面照样渲染，只是它描述的是一套并不生效的口径；
2. 租户在 `Tenant.config["entity_graph"]["pack"]` 里配了一个不存在的 id
   ⇒ `resolve_pack_id` 只 warning 就回落默认包。**回落是对的**（不该因配置抖动换口径），
   但界面若只显示回落后的包，人就以为自己的配置生效了。

新端点 `GET /api/v1/entity-graph/pack` 同时回 `pack`（生效值）与 `requested_id`（配置值），
正是为了让第 2 条在界面上可见。
"""

from __future__ import annotations

import re
from pathlib import Path

MANIFEST = Path("src/octoever/static/investigation-dist/packs/police/manifest.js")


def _client(role: str = "admin", username: str = "pack_user"):
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    UserStore().create(username, "Dummy@12345", "default", role=role)
    token = create_token(username, "default", role)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"})


def _front_pack() -> tuple[str, str]:
    """前端 `manifest.js` 里声明的 `(pack.id, pack.version)`。"""
    src = MANIFEST.read_text(encoding="utf-8")
    m = re.search(r"pack:\s*\{\s*id:\s*\"([^\"]+)\"\s*,\s*version:\s*\"([^\"]+)\"\s*\}", src)
    assert m, "manifest.js 里没有 `pack: { id, version }` —— 前端行业包没有身份可核了"
    return m.group(1), m.group(2)


def test_front_pack_matches_backend_pack():
    """前端声明的包 id 必须**真实存在**，版本与后端逐字一致（§4 验收项 3）。

    变异：把 id 改成 `"police"`（不存在的包）⇒ 红；把 version 改成 `"0.9.0"` ⇒ 红。
    只有一处版本号，两边同源比较 —— 后端升版而前端忘了跟，这里立刻红。
    """
    from octoever.entity_graph.domain_pack import DOMAIN_PACKS

    pid, ver = _front_pack()
    assert pid in DOMAIN_PACKS, f"前端用了不存在的领域包 id {pid!r}，可用的：{sorted(DOMAIN_PACKS)}"
    assert ver == DOMAIN_PACKS[pid].version, (
        f"前端 pack.version={ver!r} 与后端 {pid} 的 {DOMAIN_PACKS[pid].version!r} 不一致 —— "
        "两边各改各的，界面说的版本就不是实际生效的那套口径"
    )


def test_pack_endpoint_reports_effective_pack():
    """端点回生效包的身份，且**没有**租户覆盖时 `requested_id == pack_id`。

    变异：把端点里的 `requested_id` 直接写成 `pack.pack_id` ⇒ 第三条用例变红
    （这条只保证形状不吃光）。
    """
    from octoever.entity_graph.domain_pack import DOMAIN_PACKS

    body = _client().get("/api/v1/entity-graph/pack").json()
    p = body["pack"]
    assert p["pack_id"] in DOMAIN_PACKS
    assert p["version"] and p["label"]
    assert p["nodes"] > 0 and p["edges"] > 0
    # 没有租户覆盖时两者必须相等（"覆盖了但不生效"那种情形归下面那条用例）。
    assert body["requested_id"] == p["pack_id"], (
        f"本空间没有覆盖，requested_id={body['requested_id']!r} 却与生效包 "
        f"{p['pack_id']!r} 不同 —— 有别的用例改了 default 空间的配置没还原？"
    )


def test_unknown_tenant_override_is_visible_not_swallowed():
    """租户配了不存在的包 id ⇒ 生效包回落，但 `requested_id` **保留原样**。

    界面靠这两个值不相等来挂红条（`live.js::loadPackIdentity`）。若端点把两者
    都写成回落后的包，界面就只能显示"一致" —— 用户配错的 id 永远没人告诉他。

    ⚠️ 用**临时空间**（不是 `default`）：这条用例改的是空间配置，
    往共用空间上写就得兜底还原，还原漏一条就是别的用例莫名变红的源头。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    from octoever.utils.tenant_config_store import _get_tenant_lock
    from octoever.utils.tenant_store import get_tenant_store

    tid = "pack_probe"
    store = get_tenant_store()
    if not store.exists(tid):
        store.create(tid, "领域包核对用例", "")
    try:
        session = get_meta_session()
        try:
            row = session.query(Tenant).filter(Tenant.tenant_id == tid).first()
            assert row is not None, "临时空间没建起来"
            with _get_tenant_lock(tid):
                cfg = dict(row.config or {})
                cfg["entity_graph"] = {"pack": "no-such-pack"}
                row.config = cfg
                session.commit()
        finally:
            session.close()

        from fastapi.testclient import TestClient

        from octoever.auth.jwt_handler import create_token
        from octoever.auth.user_store import UserStore
        from octoever.main import app

        # 用户必须**绑在这个临时空间**上：拿 default 空间的用户签一个
        # tenant=pack_probe 的 token 会被中间件判成「租户越界」直接 401。
        UserStore().create("pack_probe_user", "Dummy@12345", tid, role="admin")
        token = create_token("pack_probe_user", tid, "admin")
        body = TestClient(app, headers={"Authorization": f"Bearer {token}"}) \
            .get("/api/v1/entity-graph/pack").json()
        assert body["pack"]["pack_id"] == "public-security", "未知名必须回落默认包"
        assert body["requested_id"] == "no-such-pack", (
            "端点把配置值吞掉了 ⇒ 界面上看不出「你配的那个没生效」"
        )
    finally:
        store.delete(tid)


def test_pack_endpoint_exposes_budget_defaults():
    """表单要显示「默认 5 / 上限 8」这类数字 ⇒ 端点下发预算默认值与上限。

    🔴 壳里 ⛔ 写死数字：平台配置（`entity_graph_default_*` / `max_*`）可改，
    写死会让界面显示的数字与真正执行的值静默分叉。这里只断言形状与自洽性，
    具体数字由 `session.budget_limits()` 从 settings 现读。
    """
    from octoever.entity_graph import session

    body = _client().get("/api/v1/entity-graph/pack").json()
    b = body["budgets"]
    assert set(b) == {"depth", "steps", "max_depth", "max_steps"}, (
        "预算默认值的形状变了 —— 前端按这四个键回填")
    limits = session.budget_limits()
    assert b == limits, "端点没有每次现读平台配置（读到的是写死的值？）"
    assert 1 <= b["depth"] <= b["max_depth"]
    assert 1 <= b["steps"] <= b["max_steps"]


MUTATIONS = [
    ("PK4 端点不下发预算默认值（表单只能写死数字或只显示「默认」）",
     "src/octoever/api/routes_entity_graph.py",
     '        "budgets": session.budget_limits(),\n',
     '        "budgets": None,\n',
     "tests/test_entity_graph_pack_identity.py::test_pack_endpoint_exposes_budget_defaults"),

    ("PK1 前端换成一个不存在的包 id（界面描述的是一套并不生效的口径）",
     "src/octoever/static/investigation-dist/packs/police/manifest.js",
     'pack: { id: "public-security", version: "1.0.0" },',
     'pack: { id: "police", version: "1.0.0" },',
     "tests/test_entity_graph_pack_identity.py::test_front_pack_matches_backend_pack"),

    ("PK2 前端版本号忘了跟后端升版",
     "src/octoever/static/investigation-dist/packs/police/manifest.js",
     'pack: { id: "public-security", version: "1.0.0" },',
     'pack: { id: "public-security", version: "0.9.0" },',
     "tests/test_entity_graph_pack_identity.py::test_front_pack_matches_backend_pack"),

    ("PK3 端点把配置值吞掉（配错的包 id 永远没人告诉他）",
     "src/octoever/api/routes_entity_graph.py",
     '"requested_id": resolve_pack_id(tenant_id),',
     '"requested_id": pack.pack_id,',
     "tests/test_entity_graph_pack_identity.py::test_unknown_tenant_override_is_visible_not_swallowed"),
]
