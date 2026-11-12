"""Tenant.config 共享配置 store 混入 —— A3：跨 store / 跨进程写串行化。

三个 store（crawl/source_store、crawl/data_source_store、utils/datasource_store）都在
同一行 `tenants.config` JSON 上做「深拷贝读 → 改 → 整包写回」，此前每 store 只有自身
实例的线程锁：跨 store / 跨进程完全无互斥，并发写不同 key 互相覆盖（lost update）。
本混入统一收口：
- `_config_locked` 装饰器：进程内**按租户共享 RLock**（跨 store 类型 / 跨实例串行化写路径）；
- `_get_config` 加 `with_for_update()`：MySQL 行锁跨进程串行化「读→改→写」（SQLite 无 op）；
- `_save_config` 深拷贝写回，避免 SQLAlchemy「内容相等视为无变化」静默不落库。
"""

from __future__ import annotations

import copy
import threading
from datetime import datetime

from ..models.core import Tenant as TenantModel

# 进程内共享锁：按租户，跨 store 类型/实例共用。MySQL 下与 FOR UPDATE 行锁叠加
# （同进程先上进程锁，避免线程无谓阻塞在 DB 往返）；SQLite 下是唯一互斥来源。
_TENANT_LOCKS: dict[str, threading.RLock] = {}
_TENANT_LOCKS_GUARD = threading.Lock()


def _get_tenant_lock(tenant_id: str) -> threading.RLock:
    with _TENANT_LOCKS_GUARD:
        return _TENANT_LOCKS.setdefault(tenant_id, threading.RLock())


def _config_locked(method):
    """把 store 写路径串行化：进程内按租户共享锁覆盖「读→改→写」全段。

    用法与旧 `@_locked`（实例 RLock）相同，但锁源换成跨 store 共享的租户锁——
    两个不同 store（或同一 store 两个实例）并发写同一租户时互斥，防整包覆盖丢 key。
    """
    def wrapper(self, *args, **kwargs):
        if args:
            tenant_id = args[0]
        elif "tenant_id" in kwargs:
            tenant_id = kwargs["tenant_id"]
        else:
            return method(self, *args, **kwargs)  # 定位不到租户 → 不加锁（不应是写路径）
        with _get_tenant_lock(tenant_id):
            return method(self, *args, **kwargs)
    return wrapper


class TenantConfigStoreMixin:
    """Tenant.config JSON 读写基座。子类设 `_config_key`（本 store 列表存放的顶层键）。"""

    _config_key: str = ""

    def tenant_write_lock(self, tenant_id: str) -> threading.RLock:
        """返回该租户的跨 store 共享写锁（测试/调试用，与装饰器同一把锁）。"""
        return _get_tenant_lock(tenant_id)

    # ---- 私有 ----

    def _read_config(self, session, tenant_id: str) -> dict:
        """**纯读**取 config：⛔ 不加 `with_for_update()`。

        为什么必须有这一条：`_get_config` 的行锁是「读→改→写」跨进程串行化的手段，
        它只在**写路径**有意义。读路径借它取数等于「看一眼就占着这一行」——
        并发读互相排队，还会把真正要改配置的写路径挡在后面。
        🔴 读路径⛔ 不要图省事复用 `_get_config`；写路径⛔ 也不要改成这一条
        （那会丢掉「读到的 cfg 在我写回之前没被别人改过」的保证）。
        """
        row = (session.query(TenantModel)
               .filter(TenantModel.tenant_id == tenant_id)
               .first())
        return self._config_of(row)

    def _get_config(self, session, tenant_id: str) -> dict:
        row = (session.query(TenantModel)
               .filter(TenantModel.tenant_id == tenant_id)
               .with_for_update()  # MySQL 行锁：跨进程串行化读改写（SQLite 无 op）
               .first())
        return self._config_of(row)

    @staticmethod
    def _config_of(row) -> dict:
        """把库里那行归一成 dict（深拷贝，⛔ 不把 ORM 里的对象交给调用方改）。"""
        if row is None:
            return {}
        cfg = row.config or {}
        if not isinstance(cfg, dict):
            cfg = {}
        return copy.deepcopy(cfg)

    def _save_config(self, session, row, cfg: dict) -> None:
        # 深拷贝再赋值：JSON 列不支持原地变更跟踪，浅拷贝/赋回原对象
        # SQLAlchemy 不标记 dirty，增删改会静默不落库。
        row.config = copy.deepcopy(cfg)
        row.updated_at = datetime.now()
        session.commit()

    def _items(self, cfg: dict) -> list[dict]:
        lst = cfg.get(self._config_key) or []
        return [copy.deepcopy(it) for it in lst if isinstance(it, dict)]

    def _items_ref(self, cfg: dict) -> list[dict]:
        """返回原引用列表（内部增删改用，调用方须负责 _save_config）。"""
        lst = cfg.get(self._config_key) or []
        return [it for it in lst if isinstance(it, dict)]

    def _find(self, items, item_id: str) -> dict | None:
        return next((it for it in items if it.get("id") == item_id), None)
