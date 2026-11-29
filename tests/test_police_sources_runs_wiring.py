"""研判静态壳：数据源心跳（侧栏页脚）+ 研判总览的运行台账（2026-11-28 / 11-29）。

- 数据源心跳 ← `GET /api/v1/investigation/datasources`（P1-3 落的那份 `health`），
  **只在侧栏页脚**出现一处（总览卡 2026-11-29 撤掉了数据源那张卡）；
- 「预警流」→「最近研判运行」← `GET /api/v1/investigation/overview`
  （线索/预警仍然不落库，⛔ 不是实时预警，卡头与脚注都写了）。

四条**静默失效**的口子，每条都能让屏上出现一处看起来正常、其实在说假话的数字：

1. **没探测过被画成「离线」** —— `health` 缺失 ≠ 连不上（⛔ `ok=false`）；
2. **同一口径两处各算一遍** —— 两次之间心跳可能翻面 ⇒ 两处数字互相矛盾、零报错；
   必须共用 `loadSourceHealth()` 的同一个 Promise / 同一个 `srcSummary`；
3. **心跳被说成数据新鲜度** —— `checked_at` 是「探测于」，⛔「数据截至」；
4. **「预警流」还叫预警流** —— 线索没落库，却端上一张运行台账 ⇒ 观众会当成实时预警。
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest

SHELL = Path("src/octoever/static/investigation-dist")
LIVE = SHELL / "packs/police/live.js"
HTML = SHELL / "index.html"
MANIFEST = SHELL / "packs/police/manifest.js"
URL = "/api/v1/investigation/datasources"
TENANT = "inv_src_runs"
JWT_SECRET = "test-secret-inv-src-0123456789abcdef"


def _src() -> str:
    return LIVE.read_text(encoding="utf-8")


# ── 后端：心跳读面 ────────────────────────────────────────────────────

def _reset() -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    s = get_meta_session()
    try:
        row = s.query(TenantModel).filter(TenantModel.tenant_id == TENANT).first()
        if row is None:
            return
        cfg = dict(row.config or {})
        cfg.pop("datasources", None)  # 另一条用例的数据源不能串进这一条
        row.config = cfg
        s.commit()
    finally:
        s.close()


def _write_raw_config(cfg: dict) -> None:
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant as TenantModel

    s = get_meta_session()
    try:
        row = s.query(TenantModel).filter(TenantModel.tenant_id == TENANT).first()
        row.config = cfg
        s.commit()
    finally:
        s.close()


def _client(role: str = "analyst", username: str = "") -> "object":
    import octoever.config as _config
    from fastapi.testclient import TestClient

    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app

    _config.settings.jwt_secret = JWT_SECRET
    # ⚠️ 每次新用户名：`UserStore.create` 对重名抛 IntegrityError
    username = username or ("inv_src_" + uuid.uuid4().hex[:8])
    UserStore().create(username, "Dummy@12345", TENANT, role=role)
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(username, TENANT, role)}"})


@pytest.fixture(autouse=True)
def _tenant():
    from octoever.utils.tenant_store import get_tenant_store

    get_tenant_store().create(TENANT, "数据源接线测试", "")
    _reset()
    yield
    _reset()


def test_heartbeat_readable_and_never_probed_is_null():
    """心跳原样下发；**没有 `health` 键 ⇒ `null`**（不是 `ok=false`）；不泄露连接字段。

    变异 SW4：把 `host` 加进响应 ⇒ 红（读面变成凭据面）。
    变异 SW5：`null` 改成 `ok=false` ⇒ 红（没测过被画成连不上）。
    """
    from octoever.utils.datasource_store import get_datasource_store

    store = get_datasource_store()
    ok = store.create(TENANT, {"name": "研判库", "db_type": "mysql", "db_name": "kb"})
    new = store.create(TENANT, {"name": "新库", "db_type": "sqlite", "db_name": "/tmp/x.db"})
    assert ok and new
    assert store.set_health(TENANT, ok["id"], {
        "ok": True, "checked_at": "2026-11-28T03:04:05+00:00",
        "latency_ms": 7, "error": ""}) is True

    body = _client().get(URL).json()
    by_name = {i["name"]: i for i in body["items"]}
    assert by_name["研判库"]["health"]["ok"] is True
    assert by_name["研判库"]["health"]["latency_ms"] == 7
    assert by_name["新库"]["health"] is None, "没探测过被画成 ok=false（没测过 ≠ 连不上）"
    for it in body["items"]:
        # `probe` 是 24h 探测史聚合（只有计数/延迟，⛔ 连接信息），2026-11-29 加。
        assert set(it) == {"id", "name", "db_type", "health", "probe"}, (
            "心跳读面泄露了连接信息")
        for leaked in ("host", "port", "user", "pass", "db_name"):
            assert leaked not in it
    assert body["interval_s"] >= 300, "间隔必须与后台循环一样取 max(300, …)"
    assert isinstance(body["enabled"], bool)


def test_requires_analyst():
    """只回名字/类型/心跳，但仍是**研判员**档（与提取的落库目标下拉同档）。"""
    r = _client("viewer").get(URL)
    assert r.status_code == 403, r.text


def test_heartbeat_disabled_is_reported(monkeypatch):
    """心跳关着 ⇒ `enabled=false`（⛔ 屏上把旧值当成「现在」）。"""
    import octoever.config as _config

    monkeypatch.setattr(_config.settings, "datasource_heartbeat_enabled", False)
    body = _client().get(URL).json()
    assert body["enabled"] is False


def test_generated_sentinel_is_not_a_real_source():
    """`__generated__` 是任务配置里的伪数据源，⛔ 当成一台真实库去显示。"""
    from octoever.utils.datasource_store import get_datasource_store

    _write_raw_config({"datasources": [
        {"id": "__generated__", "name": "生成数据", "db_type": "sqlite",
         "db_name": "/tmp/g.db", "pass": ""},
    ]})
    body = _client().get(URL).json()
    assert body["items"] == [], "伪数据源进了心跳列表"
    # 清理给后面的用例
    get_datasource_store().list(TENANT)


# ── 前端：两栏的接线形状 ─────────────────────────────────────────────

def test_sidebar_footer_keeps_only_data_source_status():
    """2026-11-29 用户的最终口径：页脚 = 账号块 + **一行**数据源短标签。

    原话：「数据源 2/2 这个还是加回来吧」；而「公安 · 涉诈研判 · v1.0.0」仍在
    删除名单上。⇐ 这两条**不是**同一类：前者是业务数据能不能取到，后者是版本号。
    """
    src = _src()
    manifest = MANIFEST.read_text(encoding="utf-8")
    assert 'id="srcHealth"' in manifest, "数据源状态行没了（用户点名要回来）"
    assert 'class="src-meta"' not in manifest, "又套了分组容器 —— 一行不需要"
    assert 'id="packIdentity"' not in manifest, "领域包名/版本号又回到页脚"
    assert 'id="packIdentity"' not in src, "领域包身份又从 JS 往侧栏写"
    # 数据源只拉一次；总览卡与页脚共用同一份 Promise
    assert src.count('fetchSafe("/api/v1/investigation/datasources")') == 1, (
        "数据源被拉了两次 —— 必须共用 `loadSourceHealth` 的 Promise")
    assert 'id="ovSources"' in src, "总览的数据源接入卡没有落点"
    assert 'emptyCard("数据源接入"' not in src
    # 「没探测过 ≠ 离线」仍在总览卡里
    assert '"未探测"' in src and "⛔ 不是离线" in src, (
        "没有 `health` 的库被画成「离线」—— 没测过 ≠ 连不上")
    assert "尚未探测（每 " in src, "「探测一次都没跑过」没有独立文案"
    assert 'short = "数据源 " + s.online + "/" + s.probed' in src, (
        "页脚又糊回整句 —— 短标签在前、全句进 `title`")
    assert "line.title = txt;" in src, "全句没落到 title"


def test_source_health_is_fetched_once_and_aggregated_once():
    """一个 Promise + 一份 `srcSummary`，两个消费者（页脚 + 总览卡）都走它。

    变异 SW2：`s.online === s.probed ? "var(--dot-ok)" : "var(--red)"` 恒绿 ⇒ 红。
    """
    src = _src()
    hook = src[src.index("window.__INV_AFTER_INIT__ = function"):]
    assert "loadSourceHealth();" in hook, "开屏没有预热数据源心跳"
    assert "if (!srcHealthPromise) {" in src, "心跳没有缓存 Promise（开屏会被拉两次）"
    assert src.count("function srcSummary(") == 1, "聚合口径被抄成了第二份"
    assert src.count("srcSummary(") == 3, (
        "聚合的消费者数变了：定义 + 页脚 + 总览卡应恰好三处；"
        "多一处就是又有人自己算了一遍")
    assert 's.online === s.probed ? "var(--dot-ok)" : "var(--red)"' in src, (
        "有库掉线时页脚仍显示绿点")


def _js_function(src: str, header: str) -> str:
    """按大括号配平抠出一个函数定义（断言要落在**这一栏**里，别被别处的同句话喂饱）。"""
    i = src.index(header)
    j = src.index("{", i)
    depth = 0
    for k in range(j, len(src)):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[i:k + 1]
    raise AssertionError(f"函数 {header} 的大括号没有配平")


def test_alerts_card_is_live_and_the_ledger_is_only_a_footer():
    """2026-11-29 起预警**已落库**：右列 = 实时预警流，运行台账降级为卡 footer。

    ⛔ 别恢复「最近研判运行」独立卡（用户第一稿就说过不重要），也⛔ 把
    「线索/预警尚未落库」写回来 —— 那句话现在是假的。
    变异 SW3：把「实时预警流」改回「最近研判运行」⇒ 红。
    ⚠️ 断言必须**抠出 `loadOverview` 再判**：同文件别处也提「预警流」，
       全文件判文本会让这条变异被别处喂饱（历史实测就是假绿）。
    """
    src = _src()
    assert 'emptyCard("预警流"' not in src, "预警流还挂着空态卡（现在有真数据）"
    fn = _js_function(src, "async function loadOverview(container)")
    assert "<h3>实时预警流</h3>" in fn, "右列不是实时预警流"
    assert "<h3>最近研判运行</h3>" not in fn, "运行台账又长成了一张卡（应只在 footer）"
    assert 'id="ovAlerts"' in fn and 'id="ovRunsFoot"' in fn, "预警卡/运行 footer 没有落点"
    assert '"/api/v1/investigation/overview?limit=" + LIMIT' in fn, "没读运行台账端点"
    assert "const LIMIT = 50;" in fn, "台账行数没有写死上限（stats 只算这几行）"
    assert "/api/v1/investigation/alerts?limit=20" in fn, "总览没拉预警流"
    assert "线索/预警尚未落库" not in src, "「尚未落库」已经是假话（预警已落库）"


def test_shell_scripts_parse():
    """`index.html` 引的每个经典脚本都必须**能被 JS 解析**，不是「字符串对得上」。

    🔴 2026-11-28 实测：往 `manifest.js` 的模板字符串注释里写反引号 ⇒ 模板提前闭合 ⇒
    `Unexpected identifier 'live'` ⇒ `FW` 没建起来 ⇒ data/views 连锁失败、整页只剩横幅
    （用户看到的就是「前端全空」）。而本文件 8 条文本断言**全绿** ——
    这正是假绿：**文件里有这句话 ≠ 页面跑得起来**。

    变异 SW6：把反引号塞回注释 ⇒ 红。
    """
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("没有 node，无法做语法闸门")
    html = HTML.read_text(encoding="utf-8")
    srcs = re.findall(r'<script[^>]+src="(/static/investigation-dist/[^"]+)"', html)
    assert srcs, "index.html 没引任何本壳脚本（判据落空了）"
    paths = {Path("src/octoever/static") / s[len("/static/"):] for s in srcs}
    for s in srcs:
        p = Path("src/octoever/static") / s[len("/static/"):]
        assert p.is_file(), f"index.html 引了不存在的脚本：{s}"
    # 🔴 行业包脚本是 boot.js **动态注入**的，index.html 里看不到它们 ——
    #    只扫 `<script src>` 会让 manifest/live 的语法错误重新变成假绿（SW6）。
    #    ⚠️ 别改成 `rglob("*.js")`：`framework/entity-graph-option.js` 是 ES module
    #    （`export`），`node --check` 会按 CommonJS 报错，与本壳无关。
    paths |= set(SHELL.glob("packs/*/*.js")) | {
        SHELL / "boot.js", SHELL / "packs/registry.js"}
    for p in sorted(paths):
        r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True)
        assert r.returncode == 0, (
            f"{p.relative_to(SHELL)} 语法错误（整页只渲染横幅，且文本断言全绿）："
            f"{r.stderr[:400]}")


def test_first_paint_runs_live_loader():
    """首屏那次 `FW.switch` 必须已经经过 live.js 的包装。

    🔴 实测（2026-11-28）：`views.js` 末尾 `FW.init(PACK)`，live.js 后到 ⇒ 首屏
    停在 `views.js` 的演示卡（「数据源接入 5/6」这种编出来的数字），零报错。
    修法是把 init 的所有权交给 boot.js：**先注入 live.js，再 init**。
    所以这条判据守三件事：
      1) 任何行业包的 views.js 都⛔ 不再自己 init；
      2) boot.js 的注入顺序里 live.js 先于 init（且 `p.live` 才注入）；
      3) live.js 仍暴露 `__INV_AFTER_INIT__`（心跳/领域包核对必须等 init 灌完 foot）。
    变异 SW7：把 `FW.init(PACK);` 塞回警方包 views.js ⇒ 红。
    """
    src = _src()
    boot = (SHELL / "boot.js").read_text(encoding="utf-8")
    for d in ("police", "finance", "port"):
        views = (SHELL / f"packs/{d}/views.js").read_text(encoding="utf-8")
        assert not re.search(r"^\s*FW\.init\s*\(", views, re.M), (
            f"packs/{d}/views.js 又自己 init 了 —— 首屏会早于 live.js 包装"
            "（裸 /investigation 停在演示卡，零报错）")
    assert 'if (p.live) ORDER.push("live.js")' in boot, (
        "boot.js 没在 init 前注入 live.js")
    assert boot.index('ORDER.push("live.js")') < boot.index("FW.init(window.PACK)"), (
        "boot.js 把 init 排在了 live.js 之前")
    assert "const originalSwitch = FW.switch.bind(FW)" in src, "live.js 没包装 FW.switch"
    assert "window.__INV_AFTER_INIT__ = function" in src, (
        "live.js 没暴露 __INV_AFTER_INIT__ —— 心跳会被 init 的 foot 覆盖")
    assert "const startPage = FW.current || location.hash.replace" in src, (
        "旧加载顺序的兜底丢了：首屏只认 hash 会停在演示卡（有编出来的数字）")


def test_banner_moves_sources_out_of_unwired_list():
    """横幅：数据源心跳进了已接清单，且**不再**躺在「没有数据来源」名单里。"""
    html = HTML.read_text(encoding="utf-8")
    m = re.search(r'data-live-text="([^"]+)"', html)
    assert m, "首页横幅没有 `data-live-text`"
    banner = m.group(1)
    assert "数据源心跳" in banner, "横幅没有写明数据源已接心跳"
    tail = banner[banner.index("没有数据来源"):] if "没有数据来源" in banner else ""
    assert "数据源接入（无健康端点）" not in tail, "数据源还被列在「没有数据来源」名单里"
    assert "实时预警流" in banner, "横幅没有说明预警流已接真数据"
    assert "线索/预警流" not in tail, "预警流已经落库，⛔ 还躺在「没有数据来源」名单里"


def test_side_user_is_real_identity_not_a_fabricated_name():
    """🔴 侧栏曾写死「常青 · 研判员 · 刑侦大队」—— 那是一个编造的身份。

    真实账号只能来自 `/api/v1/auth/me`（httpOnly 会话 cookie）；读不到就保留
    「未登录」占位，⛔ 编一个名字顶上。金融 / 港口包早已这样接，公安包漏了。
    """
    man = MANIFEST.read_text(encoding="utf-8")
    assert 'id="sideUser"' in man, "侧栏用户块没有 id，loadIdentity 无处可写"
    # 只判**用户块里的字**：注释里会解释「为什么撤掉常青」，不能连注释一起判
    assert "<strong>常青</strong>" not in man, "公安包又写死了编造身份「常青」"
    src = _src()
    assert '"/api/v1/auth/me"' in src, "公安包没读 /auth/me（侧栏账号无处来）"
    tail = src.split("window.__INV_AFTER_INIT__ = function () {", 1)[1]
    assert "loadIdentity();" in tail, (
        "loadIdentity 没挂在 __INV_AFTER_INIT__ —— init 会重写 sidebarFoot（PACK.foot），"
        "提前写进去会被静默抹掉")


def test_clusters_page_points_to_the_in_page_decision_area():
    """串并屏的候选簇处置入口 = 研判图谱页右栏「本次串并候选」。

    2026-11-29 工作台并入图谱页：导航里不再有「研判工作台」，
    处置区就是图谱页右栏那张卡（簇随 done 现算，判断按簇 id 记录）。

    历史两版都不能回来：
    ① 「去研判工作台看图处置」—— 那个入口已经不存在；
    ② 「去智能调度 → 研判图谱」—— 处置区在壳内，再把人送出去就是绕路。
    """
    src = _src()
    assert "在图上看簇再处置" not in src, (
        "串并屏又把用户指去壳里不存在的「看图处置」入口")
    assert "图上就能看到簇" not in src, (
        "图谱页的簇是右栏清单（图上只描边），这句话是假的")
    assert "「研判工作台」跑一次" not in src, (
        "工作台已于 2026-11-29 并入研判图谱 —— 屏上不该再让用户去那里跑")
    assert src.count("「本次串并候选」") >= 3, (
        "串并屏三处引导都要指向研判图谱页右栏「本次串并候选」")
    assert "智能调度 → 研判图谱" not in src, (
        "处置已经在壳内，串并屏不该再把用户送去调度")


def test_clusters_page_redraws_without_wiping_members():
    """串并屏就地改判/转待核走同一个决策端点：**新判带成员、改判不带**。

    服务端 `members is None` = 保留库里那份；发 `[]` 会把已记的成员抹掉 ——
    S6 回测靠这份成员还原标注对，抹掉就断了，而且**零报错**。
    首判（候选簇第一次处置）反过来**必须**带：那时库里没有可保留的那份。
    对照：研判图谱右栏那张卡**总是**带 `members`（簇成员就在内存里）。
    """
    src = _src()
    assert 'postSafe("/api/v1/investigation/clusters/decision"' in src, (
        "串并屏改判没走决策端点")
    assert 'cluster_id: cid, decision: act, note: (row && row.note) || "",' in src, (
        "串并屏改判的 body 形状变了 —— 确认没有夹带 members")
    assert "const mem = (item && item.members) || [];" in src, (
        "首判（候选簇第一次处置）没从候选簇取成员 —— S6 回测拿不到案件对")
    assert "body.members = mem;" in src, (
        "首判的成员取到了却没发出去")
    assert "if (mem.length < 2)" in src, (
        "成员不足时仍会发请求 —— 服务端 400，但界面会显示成「保存失败」而不是原因")
    assert "members: []" not in src, (
        "串并屏改判发了空成员数组 —— 会把库里已记的成员抹掉")
    assert 'delSafe("/api/v1/investigation/clusters/decisions/" +' in src, (
        "串并屏「转待核」没走 DELETE（转待核 = 删行）")
    assert "function cluChips(members)" in src, "成员 chips 没画出来"
    assert "body.members = mem;" in src, (
        "图谱页那张卡的改判**必须**带 members（与串并屏相反）")


def test_clusters_page_lists_real_candidates_with_three_states():
    """左栏列**真候选簇**（`/entity-graph/similarity/candidates`），三态分开写。

    会话 2026-11-29：候选簇以前只在研判图谱右栏，串并屏只能读处置留痕。
    现在把最近一次运行落库的瘦身簇拉回来，就地确认/排除。
    """
    src = _src()
    assert 'fetchSafe("/api/v1/entity-graph/similarity/candidates")' in src, (
        "串并屏没读候选簇端点 —— 左栏又只剩处置留痕")
    assert "function candidateCard(c)" in src, "候选簇卡片没画"
    # 卡片 = 手法标题 + 大字相似度 + 建议药丸；⛔ 成员编号 / 四维分值 / 卡内按钮
    card = src.split("function candidateCard", 1)[1].split("function decisionCard", 1)[0]
    assert "cluTitle(c)" in card, "卡片标题没走共同手法词（会退回空泛的「手法相似」）"
    assert "cluScore(c.confidence)" in card, "右上角没画相似度"
    assert "cluPill(c, n)" in card, "没画建议药丸"
    for dead in ("cluChips(", "cluEvidence(", "data-clu-act=", "内聚 "):
        assert dead not in card, f"候选卡里又出现了「{dead}」（用户要求卡片只做展示）"
    # 三态：false / null / true-0组 各自一句话，⛔ 合并成"0 组"
    assert "d.evaluated === false" in src and 'd.evaluated !== true' in src, (
        "候选簇三态被合并了 —— 「没跑」会被画成「0 组」")
    assert "0 组是合法结论" in src, "true + 0 组 的合法结论没有说清楚"
    assert "降级 ≠ 0 组" in src, "降级态没有与 0 组区分"
    # 合并列表：簇 id 相同取候选那条，历史行单独保留
    assert "rank = { pending: 0, confirmed: 1, excluded: 2 }" in src, (
        "合并列表没按「待处置 → 已确认 → 已排除」排")


def test_graph_similarity_block_reports_implicit_features_honestly():
    """S3 隐性特征（默认关）：只有开关开时才有的两个键，界面如实区分三种状态。

    🔴「抽了但没并入」⛔ 静默省略 —— 全量一致才合并，原因码必须露出来。
    """
    src = _src()
    assert "function implicitNote(sim)" in src, "隐性特征提示没画"
    assert "degrade + implicitNote(sim)" in src, "提示没接进相似组卡的头行"
    assert 'const st = sim.features_status;' in src
    assert 'if (!st) return "";' in src, (
        "开关关时后端不下发这两个键 —— 界面一个字都不该加")
    assert "隐性特征本次<b>没有抽</b>" in src, "超预算未抽没有如实写"
    assert "隐性特征<b>未并入</b>（只用手法词表）" in src, (
        "抽了但没合并被静默省略 —— 会被读成「没有隐性特征」")
    assert "已并入手法维度" in src, "合并成功没有回显"


MUTATIONS = [
    ("SW11 领域包名/版本号又回到侧栏（用户 2026-11-29：「这个没必要的，删掉吧」）",
     "src/octoever/static/investigation-dist/packs/police/manifest.js",
     '    <div class="user" id="sideUser"><div class="avatar">?</div>',
     '    <div class="src-status" id="packIdentity">公安 · 涉诈研判 · v1.0.0</div>\n'
     '    <div class="user" id="sideUser"><div class="avatar">?</div>',
     "tests/test_police_sources_runs_wiring.py::"
     "test_sidebar_footer_keeps_only_data_source_status"),

    ("SW10 页脚把数据源整句糊回来（短标签变长句）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'short = "数据源 " + s.online + "/" + s.probed;',
     'short = "数据源健康：在线 " + s.online + " / 已探测 " + s.probed;',
     "tests/test_police_sources_runs_wiring.py::"
     "test_sidebar_footer_keeps_only_data_source_status"),

    ("SW9 串并屏把用户指回壳里没有的「看图处置」",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '"候选簇随最近一次研判运行生效：先在「研判图谱」跑一次，候选簇会列在右栏「本次串并候选」里，" +',
     '"候选簇不落库，得先在「研判图谱」跑一次研判，在图上看簇再处置。" +',
     "tests/test_police_sources_runs_wiring.py::"
     "test_clusters_page_points_to_the_in_page_decision_area"),

    ("SW13 首判候选簇不带成员（S6 回测断粮、零报错）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "        const mem = (item && item.members) || [];",
     "        const mem = [];",
     "tests/test_police_sources_runs_wiring.py::"
     "test_clusters_page_redraws_without_wiping_members"),

    ("SW14 隐性特征没并入时静默省略（被读成「没有隐性特征」）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "'<p class=\"gp-note warn\">隐性特征<b>未并入</b>（只用手法词表）：'",
     "'<p class=\"gp-note warn\">隐性特征：'",
     "tests/test_police_sources_runs_wiring.py::"
     "test_graph_similarity_block_reports_implicit_features_honestly"),


    ("SW8 公安包侧栏退回写死的编造身份",
     "src/octoever/static/investigation-dist/packs/police/manifest.js",
     '    <div class="user" id="sideUser"><div class="avatar">?</div><div><strong>未登录</strong>',
     '    <div class="user"><div class="avatar">常</div><div><strong>常青</strong>',
     "tests/test_police_sources_runs_wiring.py::test_side_user_is_real_identity_not_a_fabricated_name"),

    ("SW1 没探测过在总览卡里被画成「离线」（没测过 ≠ 连不上）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     'tag = "未探测"; cls = ""; tip = "还没探测过 —— ⛔ 不是离线";',
     'tag = "离线"; cls = ""; tip = "还没探测过 —— ⛔ 不是离线";',
     "tests/test_police_sources_runs_wiring.py::"
     "test_sidebar_footer_keeps_only_data_source_status"),

    ("SW3 预警流卡退回运行台账（运维面又当主角）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     "<h3>实时预警流</h3>",
     "<h3>最近研判运行</h3>",
     "tests/test_police_sources_runs_wiring.py::"
     "test_alerts_card_is_live_and_the_ledger_is_only_a_footer"),

    ("SW4 心跳读面带上主机（读面变成凭据面）",
     "src/octoever/api/routes_investigation.py",
     '            "name": it.get("name") or "",\n            "db_type": it.get("db_type") or "",',
     '            "name": it.get("name") or "",\n            "host": it.get("host") or "",\n'
     '            "db_type": it.get("db_type") or "",',
     "tests/test_police_sources_runs_wiring.py::test_heartbeat_readable_and_never_probed_is_null"),

    ("SW5 没探测过回 ok=false（没测过被画成坏了）",
     "src/octoever/api/routes_investigation.py",
     '            "health": (None if not isinstance(h, dict) else {',
     '            "health": ({"ok": False, "checked_at": "", "latency_ms": 0, "error": ""} '
     'if not isinstance(h, dict) else {',
     "tests/test_police_sources_runs_wiring.py::test_heartbeat_readable_and_never_probed_is_null"),

    ("SW6 模板字符串注释里塞反引号（整页只剩横幅、文本断言全绿）",
     "src/octoever/static/investigation-dist/packs/police/manifest.js",
     "    <!-- 数据源健康由 live.js 的 loadSourceHealth 开屏时按",
     "    <!-- 数据源健康由 `live.js::loadSourceHealth` 开屏时按",
     "tests/test_police_sources_runs_wiring.py::test_shell_scripts_parse"),

    ("SW12 串并屏改判发 `members: []`（把库里已记的成员抹掉，S6 回测断粮）",
     "src/octoever/static/investigation-dist/packs/police/live.js",
     '        cluster_id: cid, decision: act, note: (row && row.note) || "",',
     '        cluster_id: cid, decision: act, note: (row && row.note) || "", members: [],',
     "tests/test_police_sources_runs_wiring.py::"
     "test_clusters_page_redraws_without_wiping_members"),

    ("SW7 警方包 views.js 又自己 init（首屏早于 live.js 包装 ⇒ 停在演示卡）",
     "src/octoever/static/investigation-dist/packs/police/views.js",
     "// 🔴 不再在这里 init：入口可能是行业选择页，也可能要先注入 live.js。",
     "FW.init(PACK);\n// 🔴 不再在这里 init：入口可能是行业选择页，也可能要先注入 live.js。",
     "tests/test_police_sources_runs_wiring.py::test_first_paint_runs_live_loader"),
]
