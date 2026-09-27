"""问题库收藏 ⇄ NL2SQL few-shot 语料 的入库/出库回路 + 语料管理面。

回路：analyst 在收藏面板点「发布」→ 该问答对带 `fav:<id>` 标签进语料 → 管线 step 2/8
的 few-shot 检索就会把它当参考示例喂给后续生成；下架/删除则把它撤出语料。

四条被这些用例钉死的不变式：
1. **认领靠标签不靠 md5 id** —— `FewShotExample.id = md5(question+sql)`，收藏的内容一被编辑
   id 就变；按 id 找会漏掉旧条目 ⇒ 旧内容永久留在向量库里被检索。
2. **发布要 library(40)、收录要 template(60)** —— editor 发布照常成功、只是不入语料，
   且结果**如实回传** `corpus.reason="insufficient_permission"`，前端据此提示（不静默 no-op）。
3. **校验：语法错硬拦，表/字段只警告** —— 收藏没有「来自哪个数据源/库」字段，
   按默认库白名单硬拦会把跨库收藏永久误杀。
4. **下架/删除无条件出库**（不设 60 门槛）—— 否则 editor 下架 analyst 收录的条目时清不掉，
   语料里会留下一条「已下架收藏」的示例继续被检索。

🔴 隔离纪律：
- `FewShotStore(file_path=…)` **完全忽略 file_path**（构造器根本不看它），且 `save()` 是
  **租户级 delete-all + reinsert**；`get_fewshot_store` 还是 lru_cache 的进程级单例
  ⇒ 全程用**每测试新建的隔离 store** 覆盖路由里的 getter，绝不碰缓存里的那个。
- 路由里 `from ..utils.favorites_store import get_favorites_store` 是**函数内导入**
  ⇒ patch 目标是 `octoever.utils.favorites_store.get_favorites_store`；
  而 `from .deps import get_fewshot_store` 是**模块级值绑定** ⇒ 目标必须是路由模块自己。
"""

import uuid

import pytest
from fastapi.testclient import TestClient

import octoever.api.routes_crud_training as training_routes
import octoever.api.routes_crud_userdata as userdata_routes
from octoever.fewshot.curation import CURATED_TAG, UNVERIFIED_TAG, fav_tag
from octoever.fewshot.store import FewShotExample, FewShotStore
from octoever.main import app

USERS = [("analyst1", "analyst"), ("editor1", "editor"), ("viewer1", "viewer")]
FAV_TENANT = "test-fav-corpus"

# 白名单里只有 orders ⇒ 引用别的表就落进「只警告」那一档
TABLES = {"orders"}
COLUMNS = {"orders": {"id", "total", "status"}}


class SpyRetriever:
    """假检索器：只记录「有没有调、调了谁」。

    真向量库在单测里既慢又不可判 —— 要断言的是**接线**（入库有没有写索引、出库有没有删索引），
    而不是 Chroma 的行为（那由 test_fewshot_retriever.py 覆盖）。
    """

    def __init__(self, store=None):
        self.store = store
        self.added: list[str] = []
        self.removed: list[str] = []
        self.rebuilt = False
        self.fail_add = False
        self.fail_remove = False

    async def add_example(self, example):
        if self.fail_add:
            raise RuntimeError("embedding backend down")
        self.added.append(example.id)

    async def remove_example(self, example_id):
        if self.fail_remove:
            raise RuntimeError("chroma down")
        self.removed.append(example_id)
        return True

    async def rebuild_index(self, examples=None):
        self.rebuilt = True
        exs = examples if examples is not None else self.store.list_all()
        return len(exs)


@pytest.fixture
def tokens():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-corpus-tests"
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    for u, role in USERS:
        UserStore().create(u, "Corpus@12345", "default", role=role)
    return {u: create_token(u, "default", r) for u, r in USERS}


@pytest.fixture
def client(tokens):
    def _c(role: str):
        return TestClient(app, headers={"Authorization": f"Bearer {tokens[role]}"})
    return _c


@pytest.fixture
def store(monkeypatch):
    """每测试新建的隔离 fav-store（真后端，专用租户），并让收藏路由指向它。

    🔴 patch 目标是 `octoever.utils.favorites_store.get_favorites_store` —— 路由里那是
    **函数内导入**（每次调用才取模块属性）⇒ 打模块属性有效；打路由模块无效（那边没有这个名字）。
    不接这一步，路由会去 `get_tenant(request)`=default 租户里找收藏，拿到 404。
    """
    from octoever.utils.favorites_store import FavoritesStore
    s = FavoritesStore(tenant_id=FAV_TENANT)
    monkeypatch.setattr("octoever.utils.favorites_store.get_favorites_store",
                        lambda tid=FAV_TENANT: s)
    return s


@pytest.fixture
def corpus(monkeypatch, store):
    """把收藏路由的语料侧全部换成隔离件；返回 (iso_store, spy, fav_store)。"""
    iso = FewShotStore(tenant_id=f"test-corpus-{uuid.uuid4().hex[:8]}")
    spy = SpyRetriever(store=iso)

    monkeypatch.setattr(userdata_routes, "get_fewshot_store", lambda tid="default": iso)
    monkeypatch.setattr(userdata_routes, "get_fewshot_retriever", lambda tid="default": spy)
    monkeypatch.setattr(userdata_routes, "get_schema_whitelist",
                        lambda tid="default": (TABLES, COLUMNS))
    return iso, spy, store


def _published(client, fav_id, role="analyst1", payload=True):
    return client(role).put(f"/api/v1/favorites/{fav_id}/published",
                            json={"published": payload})


# ══ 1. 认领靠标签：入库 ══

class TestIngest:
    def test_ingest_tags_curated_and_fav(self, client, corpus):
        """入库后恰好 1 条，且同时带 curated（展示桶）与 fav:<id>（join 键）两个标签。"""
        iso, spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT month FROM orders", published=True)
        r = _published(client, f.id)
        assert r.status_code == 200
        assert r.json()["corpus"]["action"] == "ingested"

        exs = iso.list_all()
        assert len(exs) == 1
        assert CURATED_TAG in exs[0].tags
        assert fav_tag(f.id) in exs[0].tags
        assert exs[0].sql == "SELECT month FROM orders"
        assert spy.added == [exs[0].id]

    def test_ingest_is_idempotent(self, client, corpus):
        """重复发布（含客户端重试）只留 1 条。"""
        iso, _spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT month FROM orders")
        _published(client, f.id)
        _published(client, f.id)
        assert len(iso.list_all()) == 1

    def test_ingest_after_content_edit_leaves_one(self, client, corpus):
        """发布后改了收藏的 SQL 再发布 —— 仍是 1 条，且是新 SQL。

        🔴 这条是本文件最重要的一条：若「清旧」按 md5 id 找，改过内容后旧 id 变了、清不掉，
        会剩下 2 条，而**旧的那条仍在向量库里被检索**。
        """
        iso, spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT month FROM orders")
        _published(client, f.id)
        old_id = iso.list_all()[0].id

        fav.update(f.id, sql="SELECT month, SUM(total) FROM orders GROUP BY month")
        _published(client, f.id)

        exs = iso.list_all()
        assert len(exs) == 1
        assert "SUM(total)" in exs[0].sql
        assert old_id in spy.removed          # 旧向量被删了

    def test_ingest_skips_empty_sql(self, client, corpus):
        """知识库问答（RAG）收藏的 sql 合法地是空串 —— 没有 SQL 可作示例。"""
        iso, _spy, fav = corpus
        f = fav.add("什么是转化率", "什么是转化率", "")
        r = _published(client, f.id)
        assert r.status_code == 200
        assert r.json()["corpus"]["reason"] == "empty_sql"
        assert iso.list_all() == []


# ══ 2. 校验闸门：语法硬拦、表/字段只警告 ══

class TestValidationGate:
    def test_syntax_error_blocks_but_publish_succeeds(self, client, corpus):
        """语法错 → 不入语料；但**发布照常成功**（问题库是业务面，不能被 schema 抖动拖死）。"""
        iso, _spy, fav = corpus
        f = fav.add("坏 SQL", "坏 SQL", "SELECT FROM WHERE")
        r = _published(client, f.id)
        assert r.status_code == 200
        assert r.json()["published"] is True
        assert r.json()["corpus"]["reason"] == "syntax_error"
        assert iso.list_all() == []

    def test_unknown_table_only_warns_and_still_ingests(self, client, corpus):
        """表不在当前空间白名单 → **仍然收录**，只加 unverified 标签并回传 warnings。

        硬拦会把「当初在别的库/数据源上生成的收藏」永久误杀（收藏里无处记录它来自哪）。
        """
        iso, _spy, fav = corpus
        f = fav.add("跨库", "跨库查询", "SELECT id FROM other_db_secret")
        r = _published(client, f.id)
        body = r.json()
        assert body["corpus"]["action"] == "ingested"
        assert body["corpus"]["warnings"], "表不在白名单必须回传警告"
        exs = iso.list_all()
        assert len(exs) == 1
        assert UNVERIFIED_TAG in exs[0].tags

    def test_clean_sql_has_no_unverified_tag(self, client, corpus):
        """反向断言：白名单内的 SQL 不该被打上 unverified（否则上一条可能恒真）。"""
        iso, _spy, fav = corpus
        f = fav.add("正常", "正常查询", "SELECT id FROM orders")
        r = _published(client, f.id)
        assert r.json()["corpus"]["warnings"] == []
        assert UNVERIFIED_TAG not in iso.list_all()[0].tags


# ══ 3. 权限：发布 40 / 收录 60 ══

class TestPermissionSplit:
    def test_analyst_publish_ingests(self, client, corpus):
        iso, _spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        r = _published(client, f.id, role="analyst1")
        assert r.json()["corpus"]["action"] == "ingested"
        assert len(iso.list_all()) == 1

    def test_editor_publish_succeeds_but_skips_corpus(self, client, corpus):
        """editor 发布成功、进问题库，但**不入语料**，且原因如实回传（不静默 no-op）。"""
        iso, _spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        r = _published(client, f.id, role="editor1")
        assert r.status_code == 200
        assert r.json()["published"] is True
        c = r.json()["corpus"]
        assert c["action"] == "skipped"
        assert c["reason"] == "insufficient_permission"
        assert c["required_role"] == "analyst"
        assert iso.list_all() == []

    def test_viewer_cannot_publish_at_all(self, client, corpus):
        _iso, _spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        assert _published(client, f.id, role="viewer1").status_code == 403

    def test_unpublish_removes_corpus_even_for_editor(self, client, corpus):
        """🔴 下架出库**不受 60 门槛限制** —— 这条把该不对称决策钉死。

        analyst 收录 → editor 下架：语料必须清空。若给 remove 也加 60 门槛，
        这条会红，而线上表现是「语料里留一条已下架收藏的示例继续被检索」。
        """
        iso, spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        _published(client, f.id, role="analyst1")
        assert len(iso.list_all()) == 1

        r = _published(client, f.id, role="editor1", payload=False)
        assert r.status_code == 200
        assert r.json()["published"] is False
        assert r.json()["corpus"]["action"] == "removed"
        assert iso.list_all() == []
        assert spy.removed, "出库必须同时删向量（否则是幽灵示例）"

    def test_unpublish_nothing_ingested_is_noop(self, client, corpus):
        iso, _spy, fav = corpus
        f = fav.add("未收录", "问题", "SELECT id FROM orders")
        r = _published(client, f.id, role="analyst1")
        _published(client, f.id, role="analyst1", payload=False)
        assert r.json()["corpus"]["action"] == "ingested"
        assert iso.list_all() == []


# ══ 4. 下架/删除后不受内容编辑影响 ══

class TestOutageAfterEdit:
    def test_unpublish_removes_by_tag_after_content_edit(self, client, corpus):
        """改了收藏的 SQL 之后下架 —— 语料必须清空（按标签找，不受 id 变化影响）。"""
        iso, _spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        _published(client, f.id, role="analyst1")
        fav.update(f.id, sql="SELECT status FROM orders")
        _published(client, f.id, role="analyst1", payload=False)
        assert iso.list_all() == []

    def test_delete_published_favorite_clears_corpus(self, client, corpus):
        iso, _spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        _published(client, f.id, role="analyst1")
        assert len(iso.list_all()) == 1

        assert client("editor1").delete(f"/api/v1/favorites/{f.id}").status_code == 200
        assert iso.list_all() == []

    def test_by_question_route_is_shadowed_by_id_route(self, client, corpus):
        """`DELETE /favorites/by-question` **从来没生效过** —— 被 `/favorites/{fav_id}` 影子吃掉。

        FastAPI 按**注册顺序**匹配：`{fav_id}` 先注册 ⇒ 这条请求命中路径参数路由、拿
        `fav_id="by-question"` 去查库，查不到 → 404。所以它既不可能漏出幽灵语料，
        也不该在本批被「顺手修好」（修 = 把一个带零权限门的写面**新启用**）。

        这条用例**刻意钉住这个事实**：它一旦变绿/变 403，就说明有人动了路由注册顺序，
        那时必须同时补上 `library` 门 + 出库（`_remove_from_corpus`），见路由 docstring。
        """
        iso, _spy, fav = corpus
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        _published(client, f.id, role="analyst1")   # 先真走一遍发布 ⇒ 语料里确有它的派生条目
        assert len(iso.list_all()) == 1
        body = {"question": "本月各月销售额"}
        # viewer 得到的**不是 403 而是 404** —— 证明请求根本没走到 `by-question` 的函数体
        # （走到了就会先撞上 library 门）。这就是「被影子吃掉」的可观测证据。
        assert client("viewer1").request(
            "DELETE", "/api/v1/favorites/by-question", json=body).status_code == 404
        assert client("editor1").request(
            "DELETE", "/api/v1/favorites/by-question", json=body).status_code == 404
        assert fav.get(f.id) is not None          # 收藏还在：这条路由什么也没删掉
        assert len(iso.list_all()) == 1           # 语料也原样


# ══ 5. 写面收口 + 收录状态标注 ══

class TestWriteSurface:
    def test_put_favorite_cannot_set_published(self, client, store):
        """`PUT /favorites/{id}` 的可更新字段白名单必须摘掉 published。

        否则 editor 也能 `PUT {"published": true}` 把任意收藏塞进问题库（并在 analyst 手上入语料）
        —— 发布是 `PUT /favorites/{id}/published` 那个端点的事，有自己的门与副作用。
        """
        f = store.add("草稿", "问题", "SELECT 1")
        r = client("editor1").put(f"/api/v1/favorites/{f.id}",
                                  json={"published": True, "name": "改名"})
        assert r.status_code == 200
        assert r.json()["published"] is False       # published 被白名单挡掉
        assert r.json()["name"] == "改名"            # 白名单内的字段照常生效

    def test_put_favorite_requires_library(self, client, store):
        """🔴 这个写面原先**完全无门** —— viewer 能改任意收藏的名称/分组/问答内容，
        包括**已经在问题库里被业务侧看着**的那条（发布有 40 级门，改内容没有 ⇒ 等于绕过它）。

        ⚠️ 前端必须同时补失败提示：`Q.updateFavorite` 原先只 `catch` 网络错、**不看 `r.ok`**
        ⇒ 这里回 403 在界面上是「按了回车、列表没变、什么也没说」。
        """
        f = store.add("草稿", "问题", "SELECT 1")
        r = client("viewer1").put(f"/api/v1/favorites/{f.id}", json={"name": "改名"})
        assert r.status_code == 403
        assert store.get(f.id).name == "草稿"        # 一个字都没落库

    def test_corpus_ingested_annotated_on_list(self, client, corpus):
        """收藏列表回传 corpus_ingested —— editor 看不到语料内容，但必须看得到「没被收录」。"""
        _iso, _spy, fav = corpus
        done = fav.add("已收录", "问题A", "SELECT id FROM orders")
        fav.add("未收录", "问题B", "SELECT id FROM orders")
        _published(client, done.id, role="analyst1")

        items = {i["name"]: i for i in client("analyst1").get("/api/v1/favorites").json()["items"]}
        assert items["已收录"]["corpus_ingested"] is True
        assert items["未收录"]["corpus_ingested"] is False


class TestVectorFailureIsNotSilent:
    def test_retriever_error_is_reported(self, client, corpus):
        """向量写入失败：DB 里已入库（尾沿不变式），但必须**如实报告**而不是静默。"""
        iso, spy, fav = corpus
        spy.fail_add = True
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        r = _published(client, f.id, role="analyst1")
        c = r.json()["corpus"]
        assert c["action"] == "ingested"
        assert c["indexed"] is False
        assert c["reason"] == "retriever_error"
        assert len(iso.list_all()) == 1      # DB 有、索引没有（良性方向，重建索引可修复）


# ══ 6. 语料管理面（routes_crud_training）══

@pytest.fixture
def training(monkeypatch, store):
    """把训练/语料路由的依赖换成隔离件（fav-store 复用 `store` 的 patch）。"""
    iso = FewShotStore(tenant_id=f"test-corpus-{uuid.uuid4().hex[:8]}")
    spy = SpyRetriever(store=iso)
    monkeypatch.setattr(training_routes, "get_fewshot_store", lambda tid="default": iso)
    monkeypatch.setattr(training_routes, "get_fewshot_retriever", lambda tid="default": spy)
    monkeypatch.setattr(training_routes, "get_schema_whitelist",
                        lambda tid="default": (TABLES, COLUMNS))
    return iso, spy, store


class TestCorpusManagement:
    def test_list_examples_requires_analyst(self, client, training):
        """`GET /examples` 原先零权限门 ⇒ viewer 能读走全空间语料（含全部业务 SQL）。"""
        assert client("viewer1").get("/api/v1/examples").status_code == 403
        assert client("editor1").get("/api/v1/examples").status_code == 403
        assert client("analyst1").get("/api/v1/examples").status_code == 200

    def test_delete_example_also_removes_vector(self, client, training):
        """`DELETE /examples/{id}` 原先**只删库不删索引** ⇒ 幽灵示例继续被检索。"""
        iso, spy, fav = training
        fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders", published=True)
        assert client("analyst1").post("/api/v1/examples/sync").json()["ingested"] == 1
        ex_id = iso.list_all()[0].id

        assert client("analyst1").delete(f"/api/v1/examples/{ex_id}").status_code == 200
        assert iso.list_all() == []
        assert ex_id in spy.removed

    def test_sync_backfills_published_without_corpus(self, client, training):
        """editor 先发布（未收录）→ 事后由 analyst 补收。没有这条，该路径永远无修复手段。

        ⚠️ 这个用例只用 `training` 一个夹具：editor 发布时 `_ingest_into_corpus` 在**碰任何
        语料侧依赖之前**就因权限不足返回了，所以写进的是 `training` 的那份隔离 store，
        断言必须针对同一个对象（两个夹具各建一份 iso store，混用会 IndexError）。
        """
        iso, _spy, fav = training
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders")
        r = _published(client, f.id, role="editor1")      # 未收录
        assert r.json()["corpus"]["reason"] == "insufficient_permission"
        assert iso.list_all() == []

        d = client("analyst1").post("/api/v1/examples/sync").json()
        assert d["ingested"] == 1
        assert fav_tag(f.id) in iso.list_all()[0].tags

    def test_sync_is_idempotent(self, client, training):
        iso, _spy, fav = training
        fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders", published=True)
        assert client("analyst1").post("/api/v1/examples/sync").json()["ingested"] == 1
        d = client("analyst1").post("/api/v1/examples/sync").json()
        assert d["ingested"] == 0 and d["skipped"] == 0
        assert len(iso.list_all()) == 1

    def test_sync_requires_analyst(self, client, training):
        assert client("editor1").post("/api/v1/examples/sync").status_code == 403

    def test_rebuild_index_endpoint(self, client, training):
        _iso, _spy, fav = training
        fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders", published=True)
        client("analyst1").post("/api/v1/examples/sync")
        r = client("analyst1").post("/api/v1/examples/rebuild-index")
        assert r.status_code == 200
        assert r.json()["count"] == 1


# ══ 7. 语料可编辑（`PUT /examples/{id}`）══
#
# 中心决策：**沿用旧 id**。⚠️ 所以本类里「id 不变」是**主断言**，不是顺带 —— 若哪天有人把
# 它改回「重新 md5」，向量侧就从「一次 upsert 覆盖」退化成「删+插」四步，本类的 E1/E2 会红。

def _seed(iso, *, question="本月各月销售额", sql="SELECT id FROM orders",
          tags=None, tables=None, description=""):
    """直接种进隔离 store（⛔ 不经 HTTP：`fav:`/`auto` 这些桶是断言主体，必须精确控制）。"""
    ex = FewShotExample(question=question, sql=sql, tables=list(tables or []),
                        description=description, tags=list(tags or []))
    iso.add(ex)
    return ex


def _put(client, ex_id, payload, role="analyst1"):
    return client(role).put(f"/api/v1/examples/{ex_id}", json=payload)


class TestExampleUpdate:
    def test_edit_keeps_id_and_count(self, client, training):
        """改内容 ⇒ 200、**id 不变**、条数不变、内容已新。"""
        iso, _spy, _fav = training
        ex = _seed(iso)
        r = _put(client, ex.id, {"question": "各月销售额合计", "sql": "SELECT SUM(total) FROM orders"})
        assert r.status_code == 200
        assert r.json()["id"] == ex.id
        assert r.json()["indexed"] is True

        exs = iso.list_all()
        assert len(exs) == 1
        assert exs[0].id == ex.id
        assert exs[0].question == "各月销售额合计"
        assert "SUM(total)" in exs[0].sql

    def test_vector_side_is_upsert_not_delete_insert(self, client, training):
        """向量侧必须是**同 id 覆盖**：没删旧 id、也没出现第二个 id。"""
        iso, spy, _fav = training
        ex = _seed(iso)
        _put(client, ex.id, {"sql": "SELECT status FROM orders"})
        assert spy.added == [ex.id], "向量侧写回的必须是同一个 id（覆盖）"
        assert spy.removed == [], "沿用 id 就不该走「删旧向量」那条路"

    def test_tables_and_description_not_dropped(self, client, training):
        """整对象覆盖容易漏字段 —— `tables` 还会被写进 Chroma metadata。"""
        iso, _spy, _fav = training
        ex = _seed(iso, tables=["orders"], description="人写的说明")
        _put(client, ex.id, {"question": "换个问法"})
        got = iso.get(ex.id)
        assert got.tables == ["orders"]
        assert got.description == "人写的说明"

    def test_unknown_id_is_404(self, client, training):
        assert _put(client, "no-such-id", {"question": "x"}).status_code == 404

    def test_no_fields_is_400(self, client, training):
        iso, _spy, _fav = training
        ex = _seed(iso)
        assert _put(client, ex.id, {}).status_code == 400
        assert _put(client, ex.id, {"question": "  ", "sql": "\n"}).status_code == 400

    def test_empty_question_is_400(self, client, training):
        """空 question ⇒ Chroma 的 document 为空 ⇒ 这条示例**永远召不回**（静默失效）。"""
        iso, _spy, _fav = training
        ex = _seed(iso)
        r = _put(client, ex.id, {"question": ""})
        assert r.status_code == 400
        assert iso.get(ex.id).question == "本月各月销售额"   # 未落盘

    def test_syntax_error_is_400_and_nothing_written(self, client, training):
        iso, spy, _fav = training
        ex = _seed(iso)
        r = _put(client, ex.id, {"sql": "SELECT FROM WHERE"})
        assert r.status_code == 400
        assert iso.get(ex.id).sql == "SELECT id FROM orders"
        assert spy.added == [], "400 时不该动向量"

    def test_viewer_cannot_edit(self, client, training):
        iso, _spy, _fav = training
        ex = _seed(iso)
        assert _put(client, ex.id, {"question": "x"}, role="viewer1").status_code == 403
        assert _put(client, ex.id, {"question": "x"}, role="editor1").status_code == 403
        assert iso.get(ex.id).question == "本月各月销售额"

    # ---- 写回来源收藏的三档 ----

    def test_writes_back_to_published_favorite(self, client, training):
        iso, _spy, fav = training
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders", published=True)
        ex = _seed(iso, tags=[CURATED_TAG, fav_tag(f.id)])
        r = _put(client, ex.id, {"question": "各月销售额合计", "sql": "SELECT SUM(total) FROM orders"})
        assert r.json()["source_state"] == "ok"
        got = fav.get(f.id)
        assert got.question == "各月销售额合计"
        assert "SUM(total)" in got.sql
        assert got.name == "月度汇总", "⛔ name 是用户自定义标题，绝不能被编辑语料改掉"

    def test_does_not_write_back_to_unpublished_favorite(self, client, training):
        """下架（40 级）不能成为「用 60 级的编辑改一条刚下架的内容」的通道。"""
        iso, _spy, fav = training
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders", published=False)
        ex = _seed(iso, tags=[CURATED_TAG, fav_tag(f.id)])
        r = _put(client, ex.id, {"question": "改了", "sql": "SELECT status FROM orders"})
        assert r.json()["source_state"] == "unpublished"
        assert iso.get(ex.id).question == "改了"          # 语料照改
        assert fav.get(f.id).question == "本月各月销售额"   # 收藏不动

    def test_missing_favorite_still_edits_corpus(self, client, training):
        iso, _spy, _fav = training
        ex = _seed(iso, tags=[CURATED_TAG, fav_tag("gone-forever")])
        r = _put(client, ex.id, {"question": "改了"})
        assert r.json()["source_state"] == "missing"
        assert iso.get(ex.id).question == "改了"

    def test_manual_entry_source_state_is_none(self, client, training):
        iso, _spy, _fav = training
        ex = _seed(iso)                                   # 无 fav: 标签
        assert _put(client, ex.id, {"question": "改了"}).json()["source_state"] == "none"

    # ---- 编辑 auto 条目 ⇒ 提升为人工 ----

    def test_editing_auto_entry_promotes_it(self, client, training):
        """不提升的话它就仍落在自动桶里，而自动示例**不进用户问答池** ⇒ 编辑等于白做。"""
        iso, _spy, _fav = training
        ex = _seed(iso, tags=["auto"])
        _put(client, ex.id, {"question": "人核过的问法"})
        tags = iso.get(ex.id).tags
        assert "auto" not in tags and "auto_agent" not in tags
        assert CURATED_TAG in tags

    # ---- unverified 标记的重算边界 ----

    def test_unknown_table_adds_unverified(self, client, training):
        iso, _spy, _fav = training
        ex = _seed(iso)
        r = _put(client, ex.id, {"sql": "SELECT id FROM other_db_secret"})
        assert r.json()["warnings"], "表不在白名单必须回传警告"
        assert UNVERIFIED_TAG in iso.get(ex.id).tags

    def test_clean_sql_clears_unverified(self, client, training):
        """反向断言：能加就得能摘，否则上一条可能恒真。"""
        iso, _spy, _fav = training
        ex = _seed(iso, sql="SELECT id FROM other_db_secret", tags=[UNVERIFIED_TAG])
        r = _put(client, ex.id, {"sql": "SELECT id FROM orders"})
        assert r.json()["warnings"] == []
        assert UNVERIFIED_TAG not in iso.get(ex.id).tags

    def test_empty_whitelist_keeps_unverified(self, client, training, monkeypatch):
        """🔴 白名单为空 = 读 schema 失败（有意不 fail-closed）⇒ **不许摘掉旧标记**，
        否则一次连接抖动就把「当初没核过」洗白，而且再也补不回来。"""
        iso, _spy, _fav = training
        monkeypatch.setattr(training_routes, "get_schema_whitelist",
                            lambda tid="default": (set(), {}))
        ex = _seed(iso, sql="SELECT id FROM other_db_secret", tags=[UNVERIFIED_TAG])
        r = _put(client, ex.id, {"sql": "SELECT id FROM orders"})
        assert r.json()["warnings"] == []
        assert UNVERIFIED_TAG in iso.get(ex.id).tags

    # ---- 向量写失败 ----

    def test_vector_failure_is_200_with_indexed_false(self, client, training):
        """不 500：DB 已是新内容，只丢索引（良性方向）。但必须如实回报 ——
        `retrieve()` 从 Chroma 反解内容、**不读 DB**，静默 = 模型一直用旧 SQL。"""
        iso, spy, _fav = training
        spy.fail_add = True
        ex = _seed(iso)
        r = _put(client, ex.id, {"sql": "SELECT status FROM orders"})
        assert r.status_code == 200
        body = r.json()
        assert body["indexed"] is False
        assert body["reason"] == "retriever_error"
        assert "重建索引" in body["detail"]
        assert "status" in iso.get(ex.id).sql


# ══ 8. 来源可见（`GET /examples` 的 `source`）══

class TestExampleSource:
    def test_curated_entry_reports_favorite(self, client, training):
        """有 `fav:` 且收藏在 ⇒ 回传收藏名/分组/是否已下架，「收藏于」用收藏的 created_at。"""
        iso, _spy, fav = training
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders", published=True)
        _seed(iso, tags=[CURATED_TAG, fav_tag(f.id)])

        src = client("analyst1").get("/api/v1/examples").json()[0]["source"]
        assert src["kind"] == "curated"
        assert src["favorite_id"] == f.id
        assert src["name"] == "月度汇总"
        assert src["published"] is True
        assert "favorited_at" in src

    def test_curated_entry_with_missing_favorite(self, client, training):
        """收藏被删了 ⇒ 孤儿条目照常列出 + `missing` 如实回传（不装成正常、也不让整条路由 500）。"""
        iso, _spy, _fav = training
        _seed(iso, tags=[CURATED_TAG, fav_tag("gone-forever")])

        r = client("analyst1").get("/api/v1/examples")
        assert r.status_code == 200
        src = r.json()[0]["source"]
        assert src["kind"] == "curated"
        assert src["favorite_id"] == "gone-forever"
        assert src["missing"] is True

    def test_unpublished_favorite_is_reported_as_unpublished(self, client, training):
        """已下架却仍在语料里 ⇒ 界面要能看出来（下架出库失效过一次时的可诊断面）。"""
        iso, _spy, fav = training
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders", published=False)
        _seed(iso, tags=[CURATED_TAG, fav_tag(f.id)])
        src = client("analyst1").get("/api/v1/examples").json()[0]["source"]
        assert src["kind"] == "curated"
        assert src["published"] is False

    def test_tag_buckets_for_non_favorite_entries(self, client, training):
        """无 `fav:` ⇒ 按 auto_agent / auto / 都没有 三档。"""
        iso, _spy, _fav = training
        _seed(iso, question="调度沉淀的", tags=["auto_agent"])
        _seed(iso, question="8b 沉淀的", tags=["auto"])
        _seed(iso, question="手工加的", tags=[])

        kinds = {e["question"]: e["source"]["kind"]
                 for e in client("analyst1").get("/api/v1/examples").json()}
        assert kinds == {"调度沉淀的": "auto_agent", "8b 沉淀的": "auto", "手工加的": "manual"}

    def test_edited_auto_entry_shows_as_manual(self, client, training):
        """编辑过一条 auto 条目后（§7 会把它提升成 curated 标签）它**不再**是自动桶 ——
        徽标必须读 source.kind，⛔ 不能用「有没有 curated 标签」反推「是不是策展来的」。"""
        iso, _spy, _fav = training
        ex = _seed(iso, tags=["auto"])
        _put(client, ex.id, {"question": "人核过的问法"})
        src = client("analyst1").get("/api/v1/examples").json()[0]["source"]
        assert src["kind"] == "manual"

    def test_tag_filtered_branch_also_carries_source(self, client, training):
        """🔴 `?tag=` 那个 return 也要带 source —— 只改一个分支会让条目形状随查询参数而变。"""
        iso, _spy, fav = training
        f = fav.add("月度汇总", "本月各月销售额", "SELECT id FROM orders", published=True)
        _seed(iso, tags=[CURATED_TAG, fav_tag(f.id)])

        rows = client("analyst1").get("/api/v1/examples", params={"tag": CURATED_TAG}).json()
        assert len(rows) == 1
        assert rows[0]["source"]["kind"] == "curated"

    def test_favorites_read_failure_is_unknown_not_missing(self, client, training, monkeypatch):
        """🔴 收藏侧读挂 ⇒ 列表照常 200，且来源必须是 `unknown` **而不是** `missing`。

        两者混为一谈的代价：一次 meta 库抖动就让语料屏显示「来源收藏已删除」，
        用户据此删掉一条其实好好的条目 —— 降级信息比没有信息更危险。
        """
        iso, _spy, _fav = training
        _seed(iso, tags=[CURATED_TAG, fav_tag("whatever")])

        def _boom(tid="default"):
            raise RuntimeError("meta db down")

        monkeypatch.setattr("octoever.utils.favorites_store.get_favorites_store", _boom)
        r = client("analyst1").get("/api/v1/examples")
        assert r.status_code == 200
        src = r.json()[0]["source"]
        assert src["unknown"] is True
        assert "missing" not in src
