"""全局大屏的可配置布局 —— **空间级**，落 `Tenant.config["bigscreen_layout"]`。

用户要求（2026-11-07）：「可配置的大屏，我想放什么数据图表在上面可以自定义，
位置可以支持拖拽展示」。三个决策：

- 配置**存在空间上**（不是某台投屏机的 localStorage）⇒ 同一空间所有屏一致；
- 拖拽粒度 = **排序 + 尺寸档**（小 / 中 / 大 / 主图 / 通栏），网格自动补位；
- 点运行数字卡 = **临时放大**，⛔ 不改布局（那种临时态不进这里）。

## 形态

```json
{"widgets": [{"key": "geo", "size": "xl"}, {"key": "numbers", "size": "md"}]}
```

`widgets` 的**顺序就是屏上的顺序**；`size` ∈ `sm` / `md` / `lg` / `xl`。

## 🔴 三条纪律

1. **组件目录只在 `WIDGETS` 里声明一次**。前端「可用组件」清单由
   `GET /stats/bigscreen/layout` 下发（⛔ 前端不另抄一份名字与顺序），写面也用它校验。
2. **读面 fail-open**：缺键 / 畸形 / 空表 / 库读失败 ⇒ **默认布局**。
   布局坏掉不该让一屏空白。逐元素判（同 `agent_config_store.kb_ids_of` 的纪律）：
   不认识的 key 丢掉、非法 size 回落该组件的默认档、同 key 只留第一次出现。
3. **写面严格**：非空列表、白名单 key、不重复、size 合法，否则 `ValueError`（路由层转 400）。
   ⛔ 别把畸形值"悄悄修好再存"——那会让用户的错误操作得到一个 200。

⚠️ 与 `agent_config_store` 一样，本 store 只复用它那三件套
（`_config_locked` / `_get_config` / `_save_config`），**不套 `_items` 那族**：
那族服务的是列表形态的配置，这里是**一个 dict 里的一条列表**。
"""

from __future__ import annotations

import logging
import threading
import time

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

logger = logging.getLogger(__name__)

_CONFIG_KEY = "bigscreen_layout"

#: 尺寸档。网格是 12 栏：小 3 / 中 4 / 大 6 / 主图 6×3 行 / 通栏 12×3 行。
#: 🔴 「主图」与「大」同宽（6 栏），差别是**高度**（三行）—— 2026-11-07 用户要求
#: 初始页「地图与其它图表左右分布」，地图必须独占左列整列高度；只给宽度的话
#: 地图会被压成和右边一张趋势图一样高，又变回上下分布。
SIZE_ORDER = ("sm", "md", "lg", "xl", "wide")
SIZE_LABELS = {"sm": "小", "md": "中", "lg": "大", "xl": "主图", "wide": "通栏"}

#: 组件目录 —— **唯一真值**。`default_size` 同时是「size 畸形时回落成什么」。
WIDGETS: tuple[dict, ...] = (
    {"key": "geo", "label": "受害人地域分布", "desc": "按区县着色的人 / 金额地图", "default_size": "xl"},
    {"key": "numbers", "label": "运行数字", "desc": "问答 / 采集 / 提取 / 智能体（点开看趋势）", "default_size": "lg"},
    {"key": "nl2sql_trend", "label": "问答趋势", "desc": "近 7 天每日问答量与错误数", "default_size": "lg"},
    {"key": "crawl_trend", "label": "采集趋势", "desc": "近 7 天每日采集次数与失败数", "default_size": "lg"},
    {"key": "extraction_status", "label": "提取状态", "desc": "任务状态分布与今日处理量", "default_size": "md"},
    {"key": "semantic_top", "label": "语义命中榜", "desc": "累计命中 Top（无时间维度）", "default_size": "md"},
    {"key": "agent_reasons", "label": "智能体未完成原因", "desc": "近 24 小时未完成轮次的原文归因", "default_size": "md"},
    {"key": "cost_module", "label": "成本按模块", "desc": "近 7 天各模块消耗", "default_size": "md"},
    {"key": "governance", "label": "治理缺项", "desc": "缺责任人 / 缺描述 / 已下线 / 已失联", "default_size": "sm"},
    {"key": "audit_category", "label": "今日操作", "desc": "今日操作按板块归类", "default_size": "sm"},
    {"key": "alerts_recent", "label": "最近通知", "desc": "今日通知与最近几条", "default_size": "sm"},
)

_BY_KEY = {w["key"]: w for w in WIDGETS}

#: 组件数量上限 = 目录条数（同一 key 不许重复 ⇒ 上限定死了，不另设数字）。
MAX_WIDGETS = len(WIDGETS)

#: 没配过 / 配置坏掉时的那一屏：**地图在左整列通高，另外三块在右列自上而下**。
#: 顺序即网格自动排版顺序 —— geo(`xl`=6 栏×3 行) 先占左侧三行，后三块各 `lg`(6 栏×1 行)
#: 依次落进右列（见 `bigscreen.html` 的 `.w-xl` 注释）。⛔ 别把 geo 改回 `wide`（通栏）：
#: 那就是原来的上下分布，用户明确否掉了。
DEFAULT_KEYS = ("geo", "numbers", "nl2sql_trend", "crawl_trend")


def widget_catalog() -> list[dict]:
    """组件的公开目录（拷贝，⛔ 别把模块常量交给调用方改）。"""
    return [dict(w) for w in WIDGETS]


def default_layout() -> list[dict]:
    return [{"key": k, "size": _BY_KEY[k]["default_size"]} for k in DEFAULT_KEYS]


def normalize_layout(raw) -> list[dict] | None:
    """把库里读到的原值归一成组件表。**整体畸形 ⇒ `None`**（调用方回落默认）。

    - `raw` 不是 dict / `widgets` 不是 list ⇒ `None`（没有可判的东西）；
    - 逐元素：非 dict 跳过、key 不在白名单跳过、重复 key 只留第一次；
    - size 非法 ⇒ 该组件的 `default_size`（**不是**丢掉这个组件）。

    ⚠️ 返回 `[]` 也是可能结果（原值里一条合法组件都没有）——调用方与 `None`
    **同样**回落默认：空屏不是合法的用户意图，它是"这份配置读不出东西"。
    """
    if not isinstance(raw, dict):
        return None
    items = raw.get("widgets")
    if not isinstance(items, list):
        return None
    out: list[dict] = []
    seen: set[str] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        key = it.get("key")
        if not isinstance(key, str) or key not in _BY_KEY or key in seen:
            continue
        seen.add(key)
        size = it.get("size")
        if size not in SIZE_ORDER:
            size = _BY_KEY[key]["default_size"]
        out.append({"key": key, "size": size})
        if len(out) >= MAX_WIDGETS:
            break
    return out


def validate_layout(raw) -> list[dict]:
    """写面校验。**任何不合规都抛 `ValueError`**（路由层 → 400）。

    ⛔ 别在这里"尽量修正"：保存布局是一次明确的用户动作，畸形值应当当场被拒，
    而不是存进去、下次打开才发现少了两个组件（且没有任何提示）。
    """
    if not isinstance(raw, list) or not raw:
        raise ValueError("布局不能为空：至少要保留一个组件")
    if len(raw) > MAX_WIDGETS:
        raise ValueError(f"组件数量超出上限（最多 {MAX_WIDGETS} 个）")
    out: list[dict] = []
    seen: set[str] = set()
    for it in raw:
        if not isinstance(it, dict):
            raise ValueError("布局元素的形状必须是 {key, size}")
        key = it.get("key")
        if not isinstance(key, str) or key not in _BY_KEY:
            raise ValueError(f"不认识的组件：{key!r}")
        if key in seen:
            raise ValueError(f"组件重复：{key}")
        seen.add(key)
        size = it.get("size")
        if size not in SIZE_ORDER:
            raise ValueError(f"未知尺寸：{size!r}（可用 {' / '.join(SIZE_ORDER)}）")
        out.append({"key": key, "size": size})
    return out


class BigscreenLayoutStore(TenantConfigStoreMixin):
    """按空间读写 `Tenant.config["bigscreen_layout"]`。"""

    _config_key = _CONFIG_KEY

    def layout(self, tenant_id: str) -> list[dict]:
        """当前空间的布局。**没配过 / 读不出 / 空表 ⇒ 默认布局**（fail-open）。

        🔴 用 `_read_config`（⛔ 不是 `_get_config`）：布局是**纯读**，拿 `FOR UPDATE`
        的行锁会让并发打开大屏的人互相排队，也会挡住正在改配置的写路径。
        """
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id) or {}
        finally:
            session.close()
        return normalize_layout(cfg.get(_CONFIG_KEY)) or default_layout()

    @_config_locked
    def set_layout(self, tenant_id: str, raw) -> list[dict] | None:
        """整表替换布局；租户不存在 ⇒ `None`；`raw` 不合规 ⇒ `ValueError`。"""
        clean = validate_layout(raw)
        session = get_meta_session()
        try:
            row = (session.query(TenantModel)
                   .filter(TenantModel.tenant_id == tenant_id)
                   .first())
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            # 写的是**本 store 的顶层键**（不是内层块）⇒ 直接整键替换；
            # `_get_config` 已深拷贝，别的顶层键原样保留。
            cfg[_CONFIG_KEY] = {"widgets": clean}
            self._save_config(session, row, cfg)
            invalidate_layout_cache(tenant_id)
            return clean
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


_STORE = BigscreenLayoutStore()

#: 进程内读缓存。布局只在打开大屏时读一次、**保存时才变**，却要开一次元库连接
#: （在大屏页每次刷新都要和 12 个取数块抢连接池）。
#: ⚠️ 带 TTL 而不是纯长期缓存：多进程 / 直接改库的情况本进程收不到失效信号，
#: 60s 让这类改动自愈 —— 与 `_bigscreen_cache` 是同一个思路。
_LAYOUT_TTL_S = 60.0
_layout_cache: dict[str, tuple[float, list[dict]]] = {}
_layout_cache_lock = threading.Lock()


def invalidate_layout_cache(tenant_id: str) -> None:
    """写侧调用：保存后立刻清，免得同一进程的下一次读拿到旧布局。"""
    with _layout_cache_lock:
        _layout_cache.pop(tenant_id, None)


def _cached_layout(tenant_id: str) -> list[dict] | None:
    with _layout_cache_lock:
        hit = _layout_cache.get(tenant_id)
        if hit and hit[0] > time.monotonic():
            # 🔴 拷贝：调用方（路由/前端）拿到的是副本，改它不会污染缓存。
            return [dict(w) for w in hit[1]]
    return None


def load_layout(tenant_id: str) -> list[dict]:
    """读布局；**库出问题也回落默认**（布局不该让整屏取数失败）。"""
    cached = _cached_layout(tenant_id)
    if cached is not None:
        return cached
    try:
        widgets = _STORE.layout(tenant_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("大屏布局读取失败（回落默认布局）: %s", e)
        return default_layout()
    with _layout_cache_lock:
        _layout_cache[tenant_id] = (time.monotonic() + _LAYOUT_TTL_S, widgets)
    return [dict(w) for w in widgets]


def save_layout(tenant_id: str, raw) -> list[dict] | None:
    return _STORE.set_layout(tenant_id, raw)
