"""数据源（站点资产台账）存储 —— 与采集源/落库数据源并列的空间级业务元数据。

与 CrawlSourceStore 同范式：列表存于 meta 库 tenants.config["data_sources"]（JSON），
零 Alembic 迁移。数据源 = 站点台账（名称/主域名/业务分类/标签/入口链接/备注），
采集源可「归属」一个数据源（source.data_source_id → 1:N）。

注意：此处「数据源」= 站点台账（id 前缀 sds_），与既有 NL2SQL 落库连接
（/api/v1/admin/datasources，id 前缀 ds_，source.output.datasource_id）语义不同，
两者永不合并。关联计数需读同一份 Tenant.config 的采集源列表：键名**复用
source_store._CONFIG_KEY**（单点事实源，防两处字面量漂移）；source_store 只依赖
models/utils，import 它无循环风险。不 import crawl.routes。

守卫语义（ValueError=业务失败 → 路由层 400）：
- create：主域名 bare_domain 归一化 + 全库去重；tags 走字符串列表清洗；
- update：主域名变更且有关联采集源 → 拒绝（防台账域名与源授权域名脱节）；附加授权域名
  extra_domains 不受此限——它是 JS/API 真实请求的扩展授权面，关联采集源仍可随时增补/收回；
- delete：有关联采集源 → 拒绝（删除保护）；
- url：DS 内精确去重；被采集源 seeds 精确引用的入口链接改 URL → **级联改写**引用源的种子、
  删链接 → **从**引用源的种子中摘除（同锁同事务，见 `_url_refs`）。两条新增拦截：
  ① 改写后的新 URL 主机不在站点授权域名内（改后会被运行时域名闸静默拦掉）→ 拒绝；
  ② 删除会把某个源摘成零种子（`_validate_source` 硬要求 ≥1）→ 拒绝并点名该源。

**级联豁免重审批**：级联直接改同一份 Tenant.config 的 `crawl_sources`，不经 `source_store.update`，
故 `routes._sensitive_changed` → `submit_reapproval` 不会触发。仅**站点侧**发起的级联豁免；
源表单手动解除归属（改 `data_source_id`）仍走原重审批路径。
"""

from __future__ import annotations

import copy
import logging
import re
import threading
import uuid
from datetime import datetime

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from ..utils.tenant_config_store import TenantConfigStoreMixin, _config_locked
from .access import DEFAULT_ACCESS  # 站点 access 块默认模板（纯常量；access 反向只在函数内 import 本 store）
from .rate_default import rate_default  # 限速默认值唯一事实源（0=不限速，勿 or 吞 0）
from .security import (bare_domain, extract_host,  # 入口链接级联改写时的站点授权域名校验
                       site_fetch_scope, scope_allows)
from .source_store import (_CONFIG_KEY as _CRAWL_SOURCES_KEY,  # 单点事实源：采集源列表键名
                           _TRANSPORT_KEYS, _empty_credential, _int, as_bool,  # 传输键/钳制/空值/布尔语义同源复用
                           norm_render_scope,  # 渲染范围归一（站点档与源级共用一个判定）
                           _normalize_site_parse)  # 站点级解析默认白名单规范化（定义在 source_store，单点事实源）

logger = logging.getLogger(__name__)

_CONFIG_KEY = "data_sources"

# 注：业务分类**不再有后端枚举常量**（v0.62 起一级放开为自由文本，站点档案的文件夹按它分组）。
# 那 12 项建议词（新闻/媒体/政务/…）唯一归属地是前端 stores/dataSources.js 的 CATEGORIES ——
# 它只是表单下拉的建议，不是校验规则。这里刻意不留一个「看着像白名单」的常量，免得被接回校验。

# 分类层级分隔符：第一个 `-` 或 `/` 切「一级/二级」（站点档案的文件夹视图按它分组）。
# 与前端 DataSourcesView.vue 的 CAT_SEP、utils/tone.js 同口径 —— 三处必须一起改。
CAT_SEP = re.compile(r"[/-]")
CAT_SEG_MAX = 20   # 每一段（一级 / 二级）的名字长度上限

# 文件夹墙的自定义顺序（v0.68）：存**一级分类名**的有序列表（见 DataSourceStore.folder_order）。
# 文件夹不是实体（是对 category 一级段的派生分组），顺序挂不到任何站点行上，只能单独存一份名单。
# 键名与 _CONFIG_KEY 并列，落在同一个 Tenant.config JSON 里 → 零迁移。
_FOLDER_ORDER_KEY = "ds_folder_order"
_FOLDER_ORDER_MAX = 200   # 名单长度上限（生产实际只有个位数文件夹，纯防御）

# 文件夹**内部**的站点顺序（v0.68）：`{一级分类名: [数据源 id, ...]}`。
# 站点是实体、顺序本可以挂在行上，但那样要动 data_sources 表结构 + 影响导出/导入/CSV 往返；
# 按文件夹存一份「id 有序名单」是纯新增，站点换文件夹时旧名单里的 id 自动失效（渲染侧忽略）。
_SITE_ORDER_KEY = "ds_site_order"
_SITE_ORDER_MAX = 2000    # 单个文件夹内的站点数上限（纯防御）
_SITE_ID_MAX = 64         # 数据源 id（`ds_` + 12 位 hex）的长度上限


def cat_parts(v) -> tuple[str, str]:
    """`政务-政务公开` → `("政务", "政务公开")`；无分隔符 → `(整串, "")`；空 → `("其他", "")`。

    后端**唯一**的分类解析口径（路由 `_check_category` 与 `rename_category` 共用），
    别再在别处写第四份 split。
    """
    raw = (v or "").strip() or "其他"
    m = CAT_SEP.search(raw)
    if not m:
        return raw, ""
    return (raw[:m.start()].strip() or raw), raw[m.end():].strip()


def cat_join(top: str, sub: str) -> str:
    """`("政务", "公开")` → `政务-公开`；二级为空 → 裸一级名（不写尾分隔符）。"""
    return f"{top}-{sub}" if sub else top


# 入口链接类型
URL_TYPES = ("home", "list", "detail", "topic", "api")  # 首页/列表页/详情页/专题页/API

# 创建后允许直接编辑的顶层字段
# extra_domains = 附加授权域名（JS/API 真实请求扩展域，admin 在站点编辑处维护）；
# 关联采集源存在时主域名锁、附加域不锁（域名范围 = 主域 + 附加域，见 security.site_authorized_domains）
# parse_default（v0.49）= 站点级解析默认（正文 content_selector/title_selector/fields + 列表
# selector/pagination/data_path/url_field/html_under_json），见 source_store._SITE_PARSE_KEYS。
# 单站归属源运行时空键继承、跨站装配源按 URL 归属生成 parse_rules；空 {} = 不参与。
# unrestricted_domains = 「不限制域名」：关（默认）时归属源的抓取范围 = 主域 + 附加域；
# 开时 = 全放行（空 scope，见 security.site_fetch_scope）。它只放开**域名闸**，SSRF 与全局
# 域名黑名单照样拦。**改它不触发关联源重审批** —— 字段在站点行上、站点表单 admin-only，
# 且 access.effective_source 每次运行实时读，与 extra_domains「关联中可改」同款先例。
_EDITABLE_KEYS = ("name", "domain", "extra_domains", "unrestricted_domains", "auto_attachment",
                  "category", "tags", "description",
                  "site_remark", "enabled", "parse_default")

# 入口链接可编辑字段（v0.35：+template_id 站点预设模板血缘 / remark 备注；col_type=栏目类型 v0.47；
# parse_override v0.49.1 = 该入口链接自己的解析覆盖（站点 parse_default 之上的单 URL 定制，
# 白名单同 _SITE_PARSE_KEYS，规范化走 _normalize_site_parse；空 = 不参与 / 清除）。
# fetch_override v0.88 = 该入口链接自己的**渲染**覆盖（站点 access 之上的单 URL 定制，
# 白名单**只有** render / render_scope；规范化走 _normalize_url_fetch；空 = 不声明 / 清除）。
# ⚠️ 它与 parse_override 刻意分开：解析与传输是两层语义，混进一个块后人读配置必然误判。
_URL_EDITABLE_KEYS = ("url", "url_desc", "url_type", "enabled", "template_id", "remark", "col_type",
                      "parse_override", "fetch_override")

# 入口链接级**传输**可声明键（fetch_override 白名单）。只松渲染两个键 —— rate_per_min /
# timeout / retry / proxy / proxies / legacy_tls 是站点风控的核心，入口链接一律不许碰
# （与 B 轮「传输上收站点」的边界，见 access.effective_source）。
_URL_FETCH_KEYS = ("render", "render_scope")


def _normalize_url_fetch(value) -> dict:
    """入口链接级渲染覆盖（`urls[].fetch_override`）规范化：空/全非法 → `{}`（不落键）。

    🔴 `render` 的**空串是合法值**（= 显式关闭），与 `parse_override` 的剔空口径**相反**：
    站点档开着渲染、某条链接要静态，只能靠空串表达（缺键 = 继承站点档 = 仍渲染）。
    非法值（`palywright` 之类）一律丢弃并回落站点档 —— 宁可渲染照旧，也不要一个拼写错误
    把浏览器打开（同 compliance 对 `fetch.render` 拼写错的告警口径）。

    只收 `_URL_FETCH_KEYS`；其余键静默丢弃，⛔ 别扩大白名单。
    """
    if not isinstance(value, dict):
        return {}
    out: dict = {}
    if "render" in value:
        r = str(value.get("render") or "").strip().lower()
        if r in ("", "playwright"):
            out["render"] = r
    if "render_scope" in value:
        s = str(value.get("render_scope") or "").strip().lower()
        if s in ("all", "list_only"):
            out["render_scope"] = s
    return out

# 站点 access 块可编辑传输字段（B 轮上收子集 + 顶层 user_agent；health/updated_* 不入白名单——
# health 由运行时 set_access_health 写，updated_* 由写路径记账）
_ACCESS_EDITABLE_KEYS = _TRANSPORT_KEYS + ("user_agent",)
# 与源级 fetch 凭据同语义的键：API 脱敏置空 → 写侧空值=保留存量（改别的字段不会抹掉已配代理）
_ACCESS_EMPTY_KEEP = ("proxy", "proxies")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _str_list(v) -> list[str]:
    if not isinstance(v, list):
        return []
    return [str(x).strip() for x in v if isinstance(x, str) and str(x).strip()]


def _clean_site_order(raw) -> dict[str, list[str]]:
    """`{文件夹名: [id, ...]}` 读侧清洗：非 dict → {}；值非 list / 空名 → 丢掉该键。

    只做**形状**归一，不校验 id 是否真实存在 —— 站点换文件夹/被删后旧 id 留在名单里是
    预期内的（渲染侧按「命中才排」取用），这里清掉反而会让顺序在下次拖动前意外丢失。
    """
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for k, v in raw.items():
        name = str(k or "").strip()
        ids = _str_list(v)
        if name and ids:
            out[name] = ids
    return out


def _gen_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _normalize_access(value: dict) -> dict:
    """站点 access 传输字段规范化：数值钳制同源级 fetch（_normalize_fetch 口径），UA 空→默认。

    create（默认模板）与 update_access（合并后同源钳制）共用，杜绝 PUT 写入越界值打爆站点限速。
    health / updated_* 不在此（它们不是本接口的输入面）。
    """
    ac = value if isinstance(value, dict) else {}
    return {
        "rate_per_min": max(0, _int(ac.get("rate_per_min"), int(rate_default()))),  # 默认走 config 键（120）
        "timeout": max(1, _int(ac.get("timeout"), 15)),
        "retry": max(0, _int(ac.get("retry"), 2)),
        "proxy": (ac.get("proxy") or "").strip(),
        "proxies": _str_list(ac.get("proxies")),  # 代理池（字符串列表）
        "render": (ac.get("render") or "").strip(),  # 可选 JS 渲染后端（默认关）
        # 渲染范围（v0.60）：all=列表+详情都渲染（默认，存量站点零变化）；list_only=只渲染列表页
        "render_scope": norm_render_scope(ac.get("render_scope")),
        # 兼容老式 TLS 服务端（不支持 RFC 5746 重协商）。走 as_bool：CSV 导入传的是字符串
        "legacy_tls": as_bool(ac.get("legacy_tls")),
        "user_agent": (ac.get("user_agent") or "").strip() or DEFAULT_ACCESS["user_agent"],
    }


def _merge_access(base: dict, patch: dict) -> None:
    """access 传输字段合并（update_access 用）：proxy/proxies 空值=保留存量（同源级凭据语义）。

    防「API 脱敏回显 proxy 置空 → 前端原样回传 → 保存」把已存代理整块抹掉。
    """
    for kk, vv in patch.items():
        if vv is None:
            continue
        if kk not in _ACCESS_EDITABLE_KEYS:
            continue
        if kk in _ACCESS_EMPTY_KEEP and _empty_credential(vv):
            continue  # 代理空值 = 未改动，保留存量
        base[kk] = str(vv).strip() if isinstance(vv, str) else vv


def _access_for(item: dict) -> dict:
    """新站点 access 块：入参携带 access 传输键（批量导入导出 CSV 还原）→ 合并钳制；否则默认模板。"""
    ac = copy.deepcopy(DEFAULT_ACCESS)
    patch = item.get("access")
    if isinstance(patch, dict):
        _merge_access(ac, patch)          # 只带白名单键（rate/timeout/retry/render/user_agent）
        ac.update(_normalize_access(ac))  # 同 update_access 同源钳制（防导入越界值打爆站点限速）
    return ac


def _new_data_source(item: dict, created_by: str) -> dict:
    """按默认模板构造新数据源（站点台账，enabled 默认 True）。

    access 默认整块；item 带 access 传输键（导出 CSV 批量回导）→ _access_for 合并钳制还原，
    与 update_access 同钳制口径。无 access（新建表单路径）→ 默认模板，行为零变化。
    """
    now = _now_iso()
    return {
        "id": _gen_id("sds"),
        "name": (item.get("name") or "").strip()[:100],
        "domain": bare_domain(item.get("domain") or ""),
        "extra_domains": _str_list(item.get("extra_domains")),  # 附加授权域名（JS/API 真实请求扩展域）
        # 不限制域名（默认关）：开 → 归属源抓取范围全放行。必须显式列在这（该 dict 逐键列举，
        # 漏加 = 新建站点永远缺这个键）；as_bool 而非裸 bool —— CSV 回导传进来的是字符串
        "unrestricted_domains": as_bool(item.get("unrestricted_domains"), False),
        # 自动识别附件（默认关）：详情页**正文容器内只有文档链接**且正文过短时，自动当附件下载
        # （复用 parse_default.content_selector 当容器；未配则本开关不生效）。与 unrestricted_domains
        # 同款：顶层站点字段、实时读、改它不触发关联源重审批。同上必须显式列举 + as_bool。
        "auto_attachment": as_bool(item.get("auto_attachment"), False),
        "category": (item.get("category") or "其他").strip() or "其他",
        "tags": _str_list(item.get("tags")),
        "description": (item.get("description") or "").strip()[:500],
        "site_remark": (item.get("site_remark") or "").strip()[:2000],
        "enabled": bool(item.get("enabled", True)),
        "access": _access_for(item),  # B 轮：站点级访问风控块（全站唯一权威，health 随 cell）
        "parse_default": _normalize_site_parse(item.get("parse_default")),  # 站点级解析默认（空=不参与）
        "urls": [],  # 入口链接嵌套在数据源内
        "created_by": created_by,
        "created_at": now,
        "updated_at": now,
    }


class DataSourceStore(TenantConfigStoreMixin):
    """按空间读写数据源列表（Tenant.config JSON）。

    写路径经 `_config_locked` 跨 store 共享租户锁 + FOR UPDATE 行锁串行化
    （防并发整包覆盖丢 key，见 utils/tenant_config_store）。
    """

    _config_key = _CONFIG_KEY

    def _sources(self, cfg: dict) -> list[dict]:
        """同 cfg 的采集源原引用列表（键名复用 source_store._CONFIG_KEY，D2 防漂移）。"""
        lst = cfg.get(_CRAWL_SOURCES_KEY) or []
        return [it for it in lst if isinstance(it, dict)]

    def _linked_count(self, cfg: dict, ds_id: str) -> int:
        return sum(1 for s in self._sources(cfg) if (s.get("data_source_id") or "") == ds_id)

    def _url_refs(self, cfg: dict, ds_id: str, url: str) -> list[tuple[dict, int]]:
        """seeds 精确命中该入口链接的 `(采集源 dict, 种子下标)` 列表；无人引用返回 `[]`。

        只扫**归属本站点**的源（`data_source_id == ds_id`）——入口链接的引用面天然就是本站点的源，
        `_resolve_data_source_link` 已保证「源归属某站点 ⇒ 其种子在该站点授权域名内」。
        返回源 dict 的**原引用**（`_get_config` 的深拷贝产物），调用方可原地改 seeds，
        与入口链接的改动落同一次 `_save_config`（同锁、同事务、原子）。
        """
        u = (url or "").strip()
        if not u:
            return []
        refs: list[tuple[dict, int]] = []
        for s in self._sources(cfg):
            if (s.get("data_source_id") or "") != ds_id:
                continue
            for idx, seed in enumerate(s.get("seeds") or []):
                if isinstance(seed, str) and seed.strip() == u:
                    refs.append((s, idx))
        return refs

    @staticmethod
    def _url_ref_names(refs: list[tuple[dict, int]]) -> list[str]:
        """`(源, 下标)` 列表 → 源名列表（去重保序），供级联结果上报/点名。"""
        out: list[str] = []
        for s, _ in refs:
            name = s.get("name") or s.get("id") or ""
            if name and name not in out:
                out.append(name)
        return out

    def _find_url(self, ds: dict, url_id: str) -> dict | None:
        for u in ds.get("urls") or []:
            if u.get("id") == url_id:
                return u
        return None

    # ---- CRUD ----

    def list(self, tenant_id: str) -> list[dict]:
        """数据源列表（深拷贝，附 url_count / linked_source_count 展示字段）。"""
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            items = self._items(cfg)
            for it in items:
                it["url_count"] = len(it.get("urls") or [])
                it["linked_source_count"] = self._linked_count(cfg, it["id"])
            return items
        finally:
            session.close()

    def get(self, tenant_id: str, ds_id: str) -> dict | None:
        for it in self.list(tenant_id):
            if it.get("id") == ds_id:
                return it
        return None

    @_config_locked
    def create(self, tenant_id: str, item: dict, created_by: str) -> dict | None:
        """新增数据源。主域名重复 → ValueError。租户不存在返回 None。"""
        name = (item.get("name") or "").strip()
        if not name:
            raise ValueError("数据源名称不能为空")
        domain = bare_domain(item.get("domain") or "")
        if not domain:
            raise ValueError("主域名不能为空")
        new_item = _new_data_source(item, created_by)
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            if any(bare_domain(x.get("domain") or "") == domain for x in items):
                raise ValueError("主域名已存在")
            items.append(new_item)
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已创建: tenant={tenant_id}, id={new_item['id']}, name={name}")
            return dict(new_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def create_batch(self, tenant_id: str, items: list[dict], created_by: str) -> tuple[int, list[dict]]:
        """批量创建数据源：单次 session + 单次配置读改写（O(N)，取代逐条 create 的 O(N²) 深拷贝）。

        `items` 为已通过路由层行级校验（SSRF/黑名单/分类）的候选行；本方法负责主域名去重
        （含批内互相去重，`bare_domain` 同源归一）。返回 (added, errors[{index, reason}])，
        `index` 为 items 下标，路由层映射回原始行号。租户不存在 → ValueError。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                raise ValueError("空间不存在")
            cfg = self._get_config(session, tenant_id)
            items_ref = self._items_ref(cfg)
            existing = {bare_domain(x.get("domain") or "") for x in items_ref}
            added = 0
            errors: list[dict] = []
            for i, item in enumerate(items):
                domain = bare_domain(item.get("domain") or "")
                if not domain or domain in existing:
                    errors.append({"index": i, "reason": f"主域名已存在: {item.get('domain') or '(空)'}"})
                    continue
                existing.add(domain)
                items_ref.append(_new_data_source(item, created_by))
                added += 1
            if added:
                cfg[_CONFIG_KEY] = items_ref
                self._save_config(session, row, cfg)
                logger.info(f"数据源批量创建: tenant={tenant_id}, added={added}")
            return added, errors
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def update(self, tenant_id: str, ds_id: str, patch: dict) -> dict | None:
        """更新数据源可编辑字段。主域名变更 + 有关联源 → ValueError；附加授权域名不受此限。不存在返回 None。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return None
            new_domain = bare_domain(patch.get("domain") or "")
            if "domain" in patch and new_domain and new_domain != bare_domain(target.get("domain") or ""):
                if self._linked_count(cfg, ds_id) > 0:
                    raise ValueError("该数据源存在关联采集源，不能修改主域名")
            for k in _EDITABLE_KEYS:
                if k in patch and patch[k] is not None:
                    if k == "tags":
                        target[k] = _str_list(patch[k])
                    elif k == "extra_domains":
                        # 路由层已 bare 归一 + 剔主域/内网/黑名单；此处兜底保证类型与去空（直接调 store 也不脏写）
                        target[k] = _str_list(patch[k])
                    elif k == "domain":
                        target[k] = new_domain
                    elif k in ("unrestricted_domains", "auto_attachment"):
                        # 别落到末尾的 else（原样拷贝）：CSV 回导/直接调 store 时传进来的是字符串，
                        # `"false"` 是真值 —— as_bool 存在的唯一理由（见 source_store.as_bool docstring）
                        target[k] = as_bool(patch[k], False)
                    elif k == "name":
                        target[k] = str(patch[k]).strip()[:100]
                    elif k in ("description", "site_remark"):
                        target[k] = str(patch[k]).strip()[:2000]
                    elif k == "parse_default":
                        # 与 create 同源白名单钳制：结构键 + 抓取行为键（max_pages/include_*）都可收（v0.50 下沉）
                        target[k] = _normalize_site_parse(patch[k])
                    else:
                        target[k] = patch[k]
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已更新: tenant={tenant_id}, id={ds_id}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def rename_category(self, tenant_id: str, old: str, new: str) -> int:
        """「文件夹」整体改名 —— 实质是批量改写命中站点的 `category`（文件夹是派生分组，不是实体）。

        - `old` 无分隔符（改一级）：命中 `一级 == old` 的站点，**各自保留自己的二级** →
          `new` / `new-各自二级`。`new` 含分隔符 → ValueError（一级不能改成一个二级名）。
        - `old` 有分隔符（改二级）：命中整串精确相等的站点 → 整体写成 `new` 原样。
          于是 `new` 不带二级 = 把这些站点提升为该一级下的「散站」。

        `new` 由路由过 `_check_category` 后再进来（本方法不做形状校验）。
        目标名与既有文件夹重名 = **合并**，服务端不拦（前端已提示）。无命中返回 0。

        `@_config_locked` 下一次整包读-改-写。**别退化成 N 次 `update()`** —— 那每次都
        要拿租户锁 + `with_for_update` 读 + 整包 deepcopy 写回，是 O(N·M)。
        """
        old_top, old_sub = cat_parts(old)
        new_top, new_sub = cat_parts(new)
        if not old_sub and new_sub:
            raise ValueError("改一级文件夹名时，新名不能带 - 或 /")
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return 0
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            renamed = 0
            for it in items:
                top, sub = cat_parts(it.get("category"))
                if old_sub:
                    if top != old_top or sub != old_sub:
                        continue
                    target = cat_join(new_top, new_sub)
                else:
                    if top != old_top:
                        continue
                    target = cat_join(new_top, sub)   # 改一级时各站保留自己的二级
                if it.get("category") != target:
                    it["category"] = target
                    it["updated_at"] = _now_iso()
                    renamed += 1
            if renamed:
                cfg[_CONFIG_KEY] = items
                self._save_config(session, row, cfg)
            logger.info(f"站点分类改名: tenant={tenant_id} {old}→{new} 改写 {renamed} 个站点")
            return renamed
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def delete(self, tenant_id: str, ds_id: str) -> bool:
        """删除数据源。有关联采集源 → ValueError（删除保护）。"""
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            if self._find(items, ds_id) is None:
                return False
            if self._linked_count(cfg, ds_id) > 0:
                raise ValueError("该数据源存在关联采集源，请先解除关联或删除采集源")
            new_items = [it for it in items if it.get("id") != ds_id]
            cfg[_CONFIG_KEY] = new_items
            self._save_config(session, row, cfg)
            logger.info(f"数据源已删除: tenant={tenant_id}, id={ds_id}")
            return True
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---- 站点访问风控（B 轮：access 块 = 已归属源的全站访问风控唯一权威） ----

    @_config_locked
    def update_access(self, tenant_id: str, ds_id: str, patch: dict, by: str = "") -> dict | None:
        """更新站点 access 传输字段（admin 维护）。返回更新后的数据源；不存在返回 None。

        - 只走 `_ACCESS_EDITABLE_KEYS` 白名单（不碰 health / updated_*）；
        - proxy/proxies 空值 = 保留存量（同源级凭据语义，见 _merge_access）；
        - 合并后同源钳制（_normalize_access），health 子块整 cell 写回不覆盖。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return None
            ac = target.get("access")
            if not isinstance(ac, dict):  # 存量站点无 access（部署间隙）→ 按默认补齐
                ac = copy.deepcopy(DEFAULT_ACCESS)
                target["access"] = ac
            _merge_access(ac, patch or {})
            ac.update(_normalize_access(ac))  # 合并后同源钳制（防越界值打爆站点限速）
            ac["updated_at"] = _now_iso()
            ac["updated_by"] = (by or "")[:100]
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"站点访问风控已更新: tenant={tenant_id}, ds={ds_id}, by={by}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def set_access_health(self, tenant_id: str, ds_id: str, health_patch: dict) -> dict | None:
        """只写 access.health 子块（运行时反爬暂停/恢复/过期清扫），不碰传输字段。

        health 与 transport 同 cell：本方法 merge 各自子键、整 cell 写回，互不覆盖。
        返回更新后的数据源；不存在返回 None。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return None
            ac = target.get("access")
            if not isinstance(ac, dict):
                ac = copy.deepcopy(DEFAULT_ACCESS)
                target["access"] = ac
            health = ac.get("health")
            if not isinstance(health, dict):
                health = copy.deepcopy(DEFAULT_ACCESS["health"])
                ac["health"] = health
            for k, v in (health_patch or {}).items():
                if v is not None:
                    health[k] = v
            # `ac["updated_at"]` 是 **access 块自己的账**（抽屉表单按它重置本地草稿），照常刷。
            ac["updated_at"] = _now_iso()
            # ⚠️ 站点**自己**的 `updated_at` 刻意不刷（v0.86）：它的语义是「最后一次**用户**写入」，
            # 前端站点档案按它倒序排。而本方法是**运行态写**（反爬暂停/恢复、调度器每日清扫
            # scheduler.py 都会打进来）；刷了就等于把文件夹墙/站点卡变成「最近被反爬拦过的排前面」。
            # 用户改配置的路径（update / rename_category / update_access / add_url / update_url /
            # remove_url）继续刷，那些才是「操作」。
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"站点访问风控 health 已更新: tenant={tenant_id}, ds={ds_id}")
            return dict(target)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def source_count_for(self, tenant_id: str, ds_id: str) -> int:
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            return self._linked_count(cfg, ds_id)
        finally:
            session.close()

    # ---- 入口链接（嵌套在数据源内） ----

    def list_urls(self, tenant_id: str, ds_id: str) -> list[dict]:
        ds = self.get(tenant_id, ds_id)
        if ds is None:
            return None  # 数据源不存在
        return [copy.deepcopy(u) for u in (ds.get("urls") or [])]

    @_config_locked
    def add_url(self, tenant_id: str, ds_id: str, item: dict) -> dict | None:
        """新增入口链接：DS 内 URL 精确去重。数据源不存在返回 None。"""
        url = (item.get("url") or "").strip()
        if not url:
            raise ValueError("入口链接不能为空")
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return None
            existing = [u.get("url", "").strip() for u in (target.get("urls") or [])]
            if url in existing:
                raise ValueError(f"入口链接已存在：{url}")
            url_item = {
                "id": _gen_id("su"),
                "url": url,
                "url_desc": (item.get("url_desc") or "").strip()[:200],
                "url_type": (item.get("url_type") or "list").strip() or "list",
                "enabled": bool(item.get("enabled", True)),
                "template_id": (item.get("template_id") or "").strip()[:64],  # 站点预设模板血缘（可空）
                "remark": (item.get("remark") or "").strip()[:200],  # 备注（≤200）
                "col_type": (item.get("col_type") or "").strip()[:50],  # 栏目类型（主题，可空，≤50）
                "created_at": _now_iso(),
            }
            po = _normalize_site_parse(item.get("parse_override"))  # 该链接解析覆盖（声明式剔空；结构+行为键可收；空=不参与）
            if po:
                url_item["parse_override"] = po
            fo = _normalize_url_fetch(item.get("fetch_override"))  # 该链接渲染覆盖（只收 render/render_scope）
            if fo:
                url_item["fetch_override"] = fo
            target.setdefault("urls", []).append(url_item)
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"入口链接已添加: tenant={tenant_id}, ds={ds_id}, url={url}")
            return dict(url_item)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def add_url_batch(self, tenant_id: str, ds_id: str, items: list[dict]) -> tuple[int, list[dict]]:
        """批量新增入口链接：单次 session + 单次配置读改写（O(N)，取代逐条 add_url 的 O(N²)）。

        `items` 为已通过路由层行级校验（http(s)/SSRF/黑名单）的候选行；本方法负责 DS 内 URL
        精确去重（含批内互相去重）。返回 (added, errors[{index, reason}])，`index` 为 items 下标。
        数据源不存在 → ValueError。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                raise ValueError("空间不存在")
            cfg = self._get_config(session, tenant_id)
            items_ref = self._items_ref(cfg)
            target = self._find(items_ref, ds_id)
            if target is None:
                raise ValueError("数据源不存在")
            existing = {u.get("url", "").strip() for u in (target.get("urls") or [])}
            added = 0
            errors: list[dict] = []
            for i, item in enumerate(items):
                url = (item.get("url") or "").strip()
                if not url:
                    errors.append({"index": i, "reason": "入口链接不能为空"})
                    continue
                if url in existing:
                    errors.append({"index": i, "reason": f"入口链接已存在：{url}"})
                    continue
                existing.add(url)
                url_item = {
                    "id": _gen_id("su"),
                    "url": url,
                    "url_desc": (item.get("url_desc") or "").strip()[:200],
                    "url_type": (item.get("url_type") or "list").strip() or "list",
                    "enabled": bool(item.get("enabled", True)),
                    "template_id": (item.get("template_id") or "").strip()[:64],
                    "remark": (item.get("remark") or "").strip()[:200],
                    "col_type": (item.get("col_type") or "").strip()[:50],  # 栏目类型（主题，可空，≤50）
                    "created_at": _now_iso(),
                }
                po = _normalize_site_parse(item.get("parse_override"))  # 该链接解析覆盖（声明式剔空；结构+行为键可收；空=不参与）
                if po:
                    url_item["parse_override"] = po
                fo = _normalize_url_fetch(item.get("fetch_override"))  # 该链接渲染覆盖（只收 render/render_scope）
                if fo:
                    url_item["fetch_override"] = fo
                target.setdefault("urls", []).append(url_item)
                added += 1
            if added:
                target["updated_at"] = _now_iso()
                cfg[_CONFIG_KEY] = items_ref
                self._save_config(session, row, cfg)
                logger.info(f"入口链接批量添加: tenant={tenant_id}, ds={ds_id}, added={added}")
            return added, errors
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def update_url(self, tenant_id: str, ds_id: str, url_id: str,
                   patch: dict) -> tuple[dict, list[str]] | None:
        """更新入口链接。

        返回 `(入口链接 dict, 被级联改写的采集源名列表)`；数据源/入口链接不存在返回 None。
        URL 变更：先 DS 内去重、再校验新 URL 落在站点授权域名内，最后**级联改写**引用源的对应种子
        （不再「被引用即拒绝」——站点更新实时同步到采集源，不受是否已关联的限制）。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return None
            url_item = self._find_url(target, url_id)
            if url_item is None:
                return None
            cascaded: list[str] = []
            new_url = (patch.get("url") or "").strip()
            if "url" in patch and new_url and new_url != (url_item.get("url") or "").strip():
                existing = [u.get("url", "").strip() for u in (target.get("urls") or [])
                            if u.get("id") != url_id]
                if new_url in existing:
                    raise ValueError(f"入口链接已存在：{new_url}")
                refs = self._url_refs(cfg, ds_id, url_item.get("url") or "")
                if refs:
                    # 归属源的运行时 allowed_domains 被 site_fetch_scope(站点) 强制
                    # （routes._resolve_data_source_link / access.effective_source owned 分支）；
                    # 改写到域外的种子会被运行时域名闸**静默拦掉**，故此处显式拒绝、点名新主机。
                    # 站点开了「不限制域名」→ scope 为空 → scope_allows 恒真 → 不再拦：
                    # 本判据的唯一前提就是「运行时闸会拦」，前提没了，拦下来反而是错的。
                    scope = site_fetch_scope(target)
                    if not scope_allows(extract_host(new_url), scope):
                        joined = "、".join(scope) or (target.get("domain") or "")
                        names = "、".join(self._url_ref_names(refs))
                        raise ValueError(
                            f"新 URL 不在站点授权域名内（{joined}），改写后采集源「{names}」的该种子"
                            f"将被运行时域名闸拦截：{new_url}")
                    for src, idx in refs:
                        src["seeds"][idx] = new_url
                        src["updated_at"] = _now_iso()
                    cascaded = self._url_ref_names(refs)
            for k in _URL_EDITABLE_KEYS:
                if k in patch and patch[k] is not None:
                    if k == "url":
                        url_item[k] = new_url
                    elif k == "url_desc":
                        url_item[k] = str(patch[k]).strip()[:200]
                    elif k == "url_type":
                        url_item[k] = str(patch[k]).strip() or "list"
                    elif k == "template_id":
                        url_item[k] = str(patch[k] or "").strip()[:64]  # 空串 = 清模板血缘
                    elif k == "remark":
                        url_item[k] = str(patch[k]).strip()[:200]
                    elif k == "col_type":
                        url_item[k] = str(patch[k] or "").strip()[:50]  # 空串 = 清除栏目类型
                    elif k == "parse_override":
                        # 该链接解析覆盖（v0.49.1+）：声明式剔空归一（结构+行为键可收），非空落键、空/None 清除；
                        # 单独分支 —— 否则会落进下方 else 被 bool() 兜底烧成 True/False。
                        norm = _normalize_site_parse(patch[k])
                        if norm:
                            url_item[k] = norm
                        else:
                            url_item.pop(k, None)
                    elif k == "fetch_override":
                        # 该链接渲染覆盖（v0.88）：白名单只收 render/render_scope，非空落键、空/None 清除。
                        # 同 parse_override，必须单独分支（落进 else 会变成布尔 True/False 存进配置）。
                        norm = _normalize_url_fetch(patch[k])
                        if norm:
                            url_item[k] = norm
                        else:
                            url_item.pop(k, None)
                    else:
                        url_item[k] = bool(patch[k])
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            if cascaded:
                logger.info(f"入口链接已更新并级联改写采集源种子: tenant={tenant_id}, ds={ds_id}, "
                            f"url_id={url_id}, sources={cascaded}")
            else:
                logger.info(f"入口链接已更新: tenant={tenant_id}, ds={ds_id}, url_id={url_id}")
            return dict(url_item), cascaded
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @_config_locked
    def remove_url(self, tenant_id: str, ds_id: str, url_id: str) -> tuple[bool, list[str]]:
        """删除入口链接。

        返回 `(是否删除, 被级联摘除种子的采集源名列表)`；数据源/入口链接不存在返回 `(False, [])`。
        被采集源引用时**从引用源的 seeds 中摘除**该 URL（不再「被引用即拒绝」）；
        若摘除会让某个源变成零种子 → ValueError 点名该源（`_validate_source` 硬要求 ≥1 个种子，
        摘空后该源既跑不了也存不回去）。
        """
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                return False, []
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            target = self._find(items, ds_id)
            if target is None:
                return False, []
            url_item = self._find_url(target, url_id)
            if url_item is None:
                return False, []
            refs = self._url_refs(cfg, ds_id, url_item.get("url") or "")
            empties = sorted({(s.get("name") or s.get("id") or "")
                              for s, _ in refs
                              if len([x for x in (s.get("seeds") or [])
                                      if isinstance(x, str) and x.strip()]) <= 1} - {""})
            if empties:
                raise ValueError(
                    f"删除后采集源「{'、'.join(empties)}」将没有任何种子 URL，"
                    f"请先为该源补充种子或解除归属：{url_item.get('url') or ''}")
            # 下标降序删除：升序会因前序元素出列而串位
            for src, idx in sorted(refs, key=lambda t: -t[1]):
                del src["seeds"][idx]
                src["updated_at"] = _now_iso()
            cascaded = self._url_ref_names(refs)
            target["urls"] = [u for u in (target.get("urls") or []) if u.get("id") != url_id]
            target["updated_at"] = _now_iso()
            cfg[_CONFIG_KEY] = items
            self._save_config(session, row, cfg)
            if cascaded:
                logger.info(f"入口链接已删除并级联摘除采集源种子: tenant={tenant_id}, ds={ds_id}, "
                            f"url_id={url_id}, sources={cascaded}")
            else:
                logger.info(f"入口链接已删除: tenant={tenant_id}, ds={ds_id}, url_id={url_id}")
            return True, cascaded
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---- 关联采集源 ----

    def linked_sources(self, tenant_id: str, ds_id: str) -> list[dict]:
        """归属该数据源的采集源（深拷贝）。数据源不存在返回 None。"""
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            items = self._items_ref(cfg)
            if self._find(items, ds_id) is None:
                return None
            return [copy.deepcopy(s) for s in self._sources(cfg)
                    if (s.get("data_source_id") or "") == ds_id]
        finally:
            session.close()

    # ---- 文件夹墙顺序 ----

    def folder_order(self, tenant_id: str) -> list[str]:
        """文件夹墙的自定义顺序（一级分类名列表，深拷贝）。缺键 → `[]`（= 全走默认拼音序）。"""
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            return _str_list(cfg.get(_FOLDER_ORDER_KEY) or [])
        finally:
            session.close()

    @_config_locked
    def set_folder_order(self, tenant_id: str, names) -> list[str]:
        """整表替换文件夹顺序。返回落库后的结果。

        **刻意不校验名单里的名字是否还对应存在的文件夹**：文件夹是对 category 一级段的
        派生分组，会随站点改名/删空而出现/消失。留着「暂时空了」的名字，等文件夹回来时
        顺序还在；真正的自愈在前端 —— 每次拖动都回写**当前真实文件夹**全量名单。
        在这边做「对照现有站点清理」要先扫全部站点，还会把排序意图一起抹掉。
        """
        items: list[str] = []
        seen: set[str] = set()
        for raw in names or []:
            v = str(raw or "").strip()[:CAT_SEG_MAX]
            if not v or v in seen:
                continue
            seen.add(v)
            items.append(v)
            if len(items) >= _FOLDER_ORDER_MAX:
                break
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                raise ValueError("租户不存在")
            cfg = self._get_config(session, tenant_id)
            cfg[_FOLDER_ORDER_KEY] = items
            self._save_config(session, row, cfg)
            logger.info(f"文件夹顺序已更新: tenant={tenant_id}, n={len(items)}")
            return list(items)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    # ---- 文件夹内站点顺序 ----

    def site_order(self, tenant_id: str) -> dict:
        """`{一级分类名: [数据源 id, ...]}`（深拷贝）。缺键 → `{}`（= 全走默认序）。"""
        session = get_meta_session()
        try:
            cfg = self._get_config(session, tenant_id)
            return _clean_site_order(cfg.get(_SITE_ORDER_KEY))
        finally:
            session.close()

    @_config_locked
    def set_folder_site_order(self, tenant_id: str, folder, ids) -> dict:
        """只替换**某一个文件夹**的站点顺序，其余文件夹原样保留。返回整份名单。

        刻意做成「一次一个文件夹」而不是整表替换：站点顺序是按文件夹分开看的，
        整表替换意味着前端每次拖动都得先持有全部文件夹的名单 —— 少一个就是别处顺序被抹掉。
        传空列表 = 删掉该文件夹的键（回到默认序），不是存一个空名单。
        """
        name = str(folder or "").strip()[:CAT_SEG_MAX]
        if not name:
            raise ValueError("文件夹名不能为空")
        items: list[str] = []
        seen: set[str] = set()
        for raw in ids or []:
            v = str(raw or "").strip()[:_SITE_ID_MAX]
            if not v or v in seen:
                continue
            seen.add(v)
            items.append(v)
            if len(items) >= _SITE_ORDER_MAX:
                break
        session = get_meta_session()
        try:
            row = session.query(TenantModel).filter(
                TenantModel.tenant_id == tenant_id,
            ).first()
            if row is None:
                raise ValueError("租户不存在")
            cfg = self._get_config(session, tenant_id)
            cur = cfg.get(_SITE_ORDER_KEY)
            cur = dict(cur) if isinstance(cur, dict) else {}
            if items:
                cur[name] = items
            else:
                cur.pop(name, None)
            cfg[_SITE_ORDER_KEY] = cur
            self._save_config(session, row, cfg)
            logger.info(f"站点顺序已更新: tenant={tenant_id}, folder={name}, n={len(items)}")
            return _clean_site_order(cur)
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


_store: DataSourceStore | None = None
_store_lock = threading.Lock()


def get_data_source_store() -> DataSourceStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = DataSourceStore()
    return _store
