"""研判总览的可配置布局 —— **空间级**，落 `Tenant.config["investigation_overview"]`。

用户要求（2026-11-29）：「公安数据源接入……几张表设计一下，目前过于普通简单了」，
同批设计的 v1 布局能力：**哪些块、什么顺序、窗口几天**，⛔ 不是拖拽像素。

## 形态

```json
{"widgets": ["trend", "types", "districts", "sources", "alerts", "runs"],
 "window_days": 14}
```

- `widgets` 里**存在即可见**，数组顺序 = 排布顺序（照 `bigscreen_layout_store`
  的约定，⛔ 另造 `visible` 字段）。
- **没有 `size`**：本页槽位由目录固定（`wide` / `tall` / `normal` / `footer`）。
  放开尺寸只会造出「放不进一屏」的布局。
- `window_days` ∈ `(7, 14, 30)`，默认 14。KPI 与图表窗口**同一个值**
  （⛔ 两处各写一个数）。

## 🔴 三条纪律（与大屏那份同思路，但**不共用一个模块**）

目录、容量、默认值完全不同；合并会同时动两个已上线的面。

1. **目录只在 `WIDGETS` 里声明一次**：`GET /investigation/overview/layout` 的
   `catalog` 由它下发，前端 ⛔ 另抄一份名单。
2. **读面 fail-open**：缺键 / 畸形 / 未知 key / 重复 key / 非法 `window_days`
   ⇒ 回落；`trend` 缺 ⇒ 补回首位（读面永不空屏）。⛔ 让一份坏配置把整屏变白。
3. **写面严格**：任何不合规 `ValueError`（路由 → 400）。⛔ 「尽量修好再存」——
   那会让用户的错误操作得到一个 200，下次打开才发现少了块。
"""

from __future__ import annotations

import logging
import threading
import time

from ..models.base import get_meta_session
from ..models.core import Tenant as TenantModel
from .tenant_config_store import TenantConfigStoreMixin, _config_locked

logger = logging.getLogger(__name__)

_CONFIG_KEY = "investigation_overview"

#: 组件目录 —— **唯一真值**。`slot` 决定前端槽位；`required` 只在 `trend` 上为真。
WIDGETS: tuple[dict, ...] = (
    {"key": "trend", "label": "警情趋势", "slot": "wide", "required": True,
     "desc": "近 N 天每日警情折线（一屏主图，不可隐藏）"},
    {"key": "types", "label": "警情类型构成", "slot": "normal", "required": False,
     "desc": "同窗口的类型分布横条"},
    {"key": "districts", "label": "辖区警情分布", "slot": "normal", "required": False,
     "desc": "按案发地（区县）统计"},
    {"key": "sources", "label": "数据源接入", "slot": "normal", "required": False,
     "desc": "心跳、24h 可用率与惰性表清单"},
    {"key": "alerts", "label": "实时预警流", "slot": "normal", "required": False,
     "desc": "待确认的业务预警，30 秒刷新（上排右列，与趋势同高）"},
    {"key": "runs", "label": "最近研判运行", "slot": "footer", "required": False,
     "desc": "预警卡底部一行（不独立成卡）"},
)

_BY_KEY = {w["key"]: w for w in WIDGETS}

#: 组件数量上限 = 目录条数（同 key 不许重复 ⇒ 上限定死了，不另设数字）。
MAX_WIDGETS = len(WIDGETS)

#: 默认布局：与改造前的屏逐字节一致 —— 主图 + 类型 + 辖区 + 数据源 + 预警流
#: + 预警卡 footer 的「最近运行」。顺序里 `types` 排第一个 normal：
#: 前端把**第一个 normal 块**放右列通高（今天的 `.ov-side` 位置）。
DEFAULT_WIDGETS: tuple[str, ...] = (
    "trend", "types", "districts", "sources", "alerts", "runs")

WINDOW_DAYS: tuple[int, ...] = (7, 14, 30)
DEFAULT_WINDOW_DAYS = 14


def widget_catalog() -> list[dict]:
    """组件的公开目录（拷贝，⛔ 别把模块常量交给调用方改）。"""
    return [dict(w) for w in WIDGETS]


def window_days_options() -> list[dict]:
    return [{"days": d, "label": f"近 {d} 天"} for d in WINDOW_DAYS]


def default_layout() -> dict:
    return {"widgets": list(DEFAULT_WIDGETS), "window_days": DEFAULT_WINDOW_DAYS}


def _key_of(item) -> str | None:
    """宽松取 key：前端下发字符串数组；容忍 `{key}` 形状（旧/未来客户端）。"""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        key = item.get("key")
        return key if isinstance(key, str) else None
    return None


def normalize_layout(raw) -> tuple[dict, list[str]]:
    """把库里读到的原值归一成布局。**永不抛**，坏值一律回落默认。

    - `raw` 不是 dict / `widgets` 不是 list ⇒ 整份默认，`dropped=[]`；
    - 逐元素：未知 key / 非字符串 / 重复 key ⇒ 丢进 `dropped`；
    - 超过 `MAX_WIDGETS` 的尾部截断（也记进 `dropped`）；
    - `trend` 缺 ⇒ **补回首位**（读面永不空屏）；
    - `window_days` 非法 ⇒ 默认 14（不改 `dropped`：它不是组件）。
    """
    dropped: list[str] = []
    if not isinstance(raw, dict):
        return default_layout(), dropped
    items = raw.get("widgets")
    if not isinstance(items, list):
        return default_layout(), dropped
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        key = _key_of(it)
        if key is None or key not in _BY_KEY or key in seen:
            dropped.append(str(key))
            continue
        if len(out) >= MAX_WIDGETS:
            dropped.append(key)
            continue
        seen.add(key)
        out.append(key)
    if not out:
        return default_layout(), dropped
    if "trend" not in seen:
        out.insert(0, "trend")
    wd = raw.get("window_days")
    if wd not in WINDOW_DAYS:
        wd = DEFAULT_WINDOW_DAYS
    return {"widgets": out, "window_days": int(wd)}, dropped


def validate_layout(raw) -> dict:
    """写面校验。**任何不合规都抛 `ValueError`**（路由层 → 400）。"""
    if not isinstance(raw, dict):
        raise ValueError("布局必须是 {widgets, window_days}")
    items = raw.get("widgets")
    if not isinstance(items, list) or not items:
        raise ValueError("布局不能为空：至少保留主图（警情趋势）")
    if len(items) > MAX_WIDGETS:
        raise ValueError(f"组件数量超出上限（最多 {MAX_WIDGETS} 个）")
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        key = _key_of(it)
        if key is None or key not in _BY_KEY:
            raise ValueError(f"不认识的组件：{key!r}")
        if key in seen:
            raise ValueError(f"组件重复：{key}")
        seen.add(key)
        out.append(key)
    if "trend" not in seen:
        raise ValueError("主图（警情趋势）不能隐藏")
    wd = raw.get("window_days", DEFAULT_WINDOW_DAYS)
    if wd not in WINDOW_DAYS:
        raise ValueError(
            "未知窗口天数：%r（可用 %s）" % (wd, " / ".join(map(str, WINDOW_DAYS))))
    return {"widgets": out, "window_days": int(wd)}


class InvestigationLayoutStore(TenantConfigStoreMixin):
    """按空间读写 `Tenant.config["investigation_overview"]`。"""

    _config_key = _CONFIG_KEY

    def layout(self, tenant_id: str) -> dict:
        """当前空间的布局。**没配过 / 读不出 ⇒ 默认**（fail-open）。

        🔴 用 `_read_config`（⛔ 不是 `_get_config`）：纯读不该拿行锁，
        否则并发打开总览的人会互相排队、还挡住正在改配置的写路径。
        """
        session = get_meta_session()
        try:
            cfg = self._read_config(session, tenant_id) or {}
        finally:
            session.close()
        clean, _ = normalize_layout(cfg.get(_CONFIG_KEY))
        return clean

    @_config_locked
    def set_layout(self, tenant_id: str, raw) -> dict | None:
        """整份替换布局；租户不存在 ⇒ `None`；`raw` 不合规 ⇒ `ValueError`。"""
        clean = validate_layout(raw)
        session = get_meta_session()
        try:
            row = (session.query(TenantModel)
                   .filter(TenantModel.tenant_id == tenant_id)
                   .first())
            if row is None:
                return None
            cfg = self._get_config(session, tenant_id)
            cfg[_CONFIG_KEY] = clean
            self._save_config(session, row, cfg)
            invalidate_layout_cache(tenant_id)
            return clean
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


_STORE = InvestigationLayoutStore()

#: 进程内读缓存：布局打开总览时读一次、**保存时才变**，却要开一次元库连接。
#: ⚠️ 带 TTL 而不是长缓存：多进程 / 直接改库收不到失效信号，60s 自愈。
_LAYOUT_TTL_S = 60.0
_layout_cache: dict[str, tuple[float, dict]] = {}
_layout_cache_lock = threading.Lock()


def invalidate_layout_cache(tenant_id: str) -> None:
    with _layout_cache_lock:
        _layout_cache.pop(tenant_id, None)


def load_layout(tenant_id: str) -> dict:
    """读布局；**库出问题也回落默认**（布局不该让整屏取数失败）。"""
    with _layout_cache_lock:
        hit = _layout_cache.get(tenant_id)
        if hit and hit[0] > time.monotonic():
            return {"widgets": list(hit[1]["widgets"]),
                    "window_days": hit[1]["window_days"]}
    try:
        lay = _STORE.layout(tenant_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("研判总览布局读取失败（回落默认布局）: %s", e)
        return default_layout()
    with _layout_cache_lock:
        _layout_cache[tenant_id] = (
            time.monotonic() + _LAYOUT_TTL_S,
            {"widgets": list(lay["widgets"]), "window_days": lay["window_days"]})
    return lay


def save_layout(tenant_id: str, raw) -> dict | None:
    return _STORE.set_layout(tenant_id, raw)
