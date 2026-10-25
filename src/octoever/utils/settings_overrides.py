"""平台配置覆盖的应用层（V2）：把 `platform_settings` 的值落到本进程的 `settings` 单例。

## 为什么是 setattr，而不是代理

`config.py::settings` 有 597 处 `settings.X` 读点。换成代理看似"零改动"，但 `Settings`
是 pydantic 实例：真实值在 `__dict__` 里，而 `__dict__` 这类特殊属性**不经过
`__getattr__`** ⇒ `settings.__dict__` 会分裂成两份真值（本仓的 `.env` 快照/恢复就用它）。
本仓既有的 `PUT /admin/config` 已经证明另一条路可行：**校验后 `setattr` 到单例**，
调用时的读点立刻看到新值，不需要动任何读点。

## 持久化

值落 `platform_settings`（与既有 7 个覆盖同一张表）。重启后由 `apply_overrides()`
在 lifespan 里重新应用 ⇒ **不写 `.env`** 也能跨重启保留；而 `.env` 仍是"出厂默认值"。

## 三条纪律

1. **只写注册表里 `writable=True` 的字段**。`hot` 只是候选，写白名单更小
   （见 `settings_registry._WRITABLE` 的入选条件）。
2. **类型由字段注解决定**（`TypeAdapter`），⛔ 不按字符串猜。校验失败抛 `InvalidValue`，
   **内存与库都不动**（同一批里有一条不合法 ⇒ 整批不落盘）。
3. **启动期应用失败不静默**：记 warning 并把原因留在只读面的 `invalid` 字段里；
   ⛔ 不删那一行 —— 删了管理员就再也看不到自己填错了什么。

## 已知边界

- **单进程**：写入只影响当前进程（`main.py` 的 `uvicorn.run` 没有 `workers`）。
  将来加多副本时，需要在每次写后让其他进程失效 —— 不做之前⛔ 不要开 `--workers`。
- 只覆盖 `writable` 字段；`prompt_gray` / `mcp_ext` 等既有覆盖键走它们自己的消费方。
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from pydantic import TypeAdapter, ValidationError

from .. import settings_registry as registry
from ..config import Settings, settings
from . import secret_box
from .settings_store import delete_override, set_overrides

logger = logging.getLogger(__name__)

_SPECS = registry.build_registry(list(Settings.model_fields))

_adapter_cache: dict[str, TypeAdapter] = {}

#: 出厂值快照（覆盖生效**之前**的值）。`恢复默认` 用它，⛔ 别去重新读 env：
#: 那时库里可能还躺着上一轮覆盖，`.env` 也不是当时的来源。
_BASELINE: dict[str, Any] = {}
_baseline_ready = False

#: 启动期应用失败的原因（只读面用 `invalid` 暴露给界面）。
_INVALID: dict[str, str] = {}


# ══════════════════════════════════════════════════════════
#  V3b：写后钩子（改了必须丢缓存/重建客户端才算生效的字段）
# ══════════════════════════════════════════════════════════


def _reset_chroma() -> str:
    """丢共享 Chroma 客户端。返回给界面看的一句话（⚠️ 降级后果必须说出来）。"""
    from ..chroma import reset_client

    reset_client()
    return ("已丢弃 Chroma 客户端，下一次检索按新地址重建；新地址不可达会降级为空桩"
            "（检索退化为全表 DDL，且**写操作变 no-op**）")


def _reset_llm_clients() -> str:
    """丢所有**持有模型客户端**的缓存（API Key / provider / base_url 热改后调用）。

    清单来自实际读点（V4b 逐个 grep 过，⛔ 不是按名字猜）：
    - `api/deps._engine`：按「空间/数据源/库」缓存的 `LangChainSQLAgent`；
    - `api/deps._embedding_provider` / `utils/doc_store._stores[*]` /
      `agent/memory_index._provider`：`embedding/openai.py:41` 在构造时把 key 拷进实例；
    - `api/deps._clear_tenant_caches()`：schema / fewshot 检索器缓存里也握着 provider；
    - `interpreter.reset_light_llm()`：轻量 LLM 按 role 缓存；
    - `api/routes_query._rag_pool_cache`：RAG 模型池**只按 `llm_models` 快照失效**
      ⇒ 换 Key 它不会自己重建（这正是"改了没生效"最容易出现的一条）。
    ⚠️ 在途任务仍握着旧客户端 —— 本进程没有撤销正在进行调用的手段。
    """
    from ..api import deps as _deps
    from ..api import routes_query as _rq
    from ..agent import memory_index as _mem
    from ..interpreter import reset_light_llm
    from . import doc_store as _docs

    with _deps._engine_lock:
        _deps._engine.clear()
    with _deps._embedding_provider_lock:
        _deps._embedding_provider = None
    _deps._clear_tenant_caches()
    reset_light_llm()
    _rq._rag_pool_cache = None
    for store in list(_docs._stores.values()):
        with store._provider_lock:
            store._providers.clear()
            store._provider = None
            # 重排客户端也握着 base_url（`doc_store.py:149-153`）⇒ 一并丢。
            store._reranker = None
    with _mem._provider_lock:
        _mem._provider = None
    return ("已丢弃 LLM/嵌入/重排客户端与模型池缓存：下一次调用按新配置重建"
            "（在途任务仍用旧客户端）")


def _reset_redis() -> str:
    """丢 Redis 连接（`redis_url` 热改后调用）。"""
    from ..utils import redis_client

    redis_client.reset_client()
    return ("已丢弃 Redis 连接，下一次缓存读写按新地址重连"
            "（新地址不可达时缓存静默降级为 no-op，⛔ 不影响正确性）")


#: 只有**专属写面**、不在通用写面里的字段（V4f）：
#: `llm_models` 由模型池页写（⛔ 不在 `/platform-settings` 里开第二个真值源），
#: 但它同样「落库 + 启动重放 + 换值后丢客户端缓存」，所以要走同一条应用路径。
#: ⚠️ `apply_overrides` 会解密密文（`_SECRET` 已含它），缺钥/错钥同样 fail-closed。
_INTERNAL_APPLIED = frozenset({"llm_models"})


#: 字段 → 写后钩子。**这些字段可写是因为有钩子，不是因为它 `hot`**
#: （`test_可写字段必须是hot或钩子_凭据另走白名单` 认这条）。
#: ⚠️ `apply_overrides()`（启动重放）**不跑钩子** —— 那时还没有客户端/缓存要重建；
#: 钩子只服务于"运行期改了值"这一条路径。
#: ⚠️ 同一个钩子可以挂多个字段：`run_hooks` 按**函数**去重，一批里只跑一次。
_HOOKS = {
    **{name: _reset_chroma for name in (
        "chroma_persist_dir", "chroma_server_host", "chroma_server_port")},
    # 两个 Key + LLM 接入地址共用一份客户端缓存清单 ⇒ 任一变动都整体重建
    # （多建一次无害；漏一处 = 主链路走新端点、解读/嵌入/RAG 走旧端点）。
    **{name: _reset_llm_clients for name in (
        "openai_api_key", "anthropic_api_key",
        "llm_provider", "openai_base_url", "ollama_base_url",
        # 重排地址：缓存在 SchemaRetriever（租户 LRU，`_clear_tenant_caches` 清）
        # 与 doc_store._reranker（下面一并置 None）。
        "reranker_service_url")},
    "redis_url": _reset_redis,
    # V4f：模型池换值同样要让持有模型客户端的缓存全部重建
    # （池里可能有新的 base_url/provider/key）。字段不可写，但钩子是通用的。
    "llm_models": _reset_llm_clients,
}

#: 供闸门/测试读：有写后钩子的字段（⛔ 前端不读它，前端只看 `writable`）。
HOOK_FIELDS = frozenset(_HOOKS)


class InvalidValue(ValueError):
    """值不合法 / 字段不允许写。调用方应回 400，且什么都没改。"""


def _adapter(name: str) -> TypeAdapter:
    adapter = _adapter_cache.get(name)
    if adapter is None:
        adapter = TypeAdapter(Settings.model_fields[name].annotation)
        _adapter_cache[name] = adapter
    return adapter


def coerce(name: str, raw: str) -> Any:
    """把库里/请求里的字符串还原成字段类型。容器类型要求 JSON 文本。"""
    adapter = _adapter(name)
    try:
        return adapter.validate_python(raw)
    except ValidationError:
        pass
    try:
        return adapter.validate_json(raw)
    except ValidationError as exc:
        raise InvalidValue(f"{name} 的值不合法（应为 {Settings.model_fields[name].annotation}）") from exc


def serialize(value: Any) -> str:
    """入库形状：bool 统一小写；容器走 **JSON**（与 `.env` / 只读面展示一致）。

    🔴 容器⛔ 不能用 `str()`：那是 Python repr（`{'A': 'B'}`），落库后重启
    `coerce` 解不开 ⇒ **静默不生效**。`mcp_ext_stdio_env` 是第一例。
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        import json

        return json.dumps(value, ensure_ascii=False)
    return str(value)


def is_secret(name: str) -> bool:
    """该字段是不是凭据类（写面要脱敏、审计⛔ 不记值）。"""
    spec = _SPECS.get(name)
    return bool(spec and spec.secret)


def public_applied(applied: dict[str, Any]) -> dict[str, str]:
    """写成功后的**可回显**结果：凭据只回「已更新」，⛔ 不回值 / 密文。"""
    out: dict[str, str] = {}
    for name, value in applied.items():
        out[name] = "已更新" if is_secret(name) else serialize(value)
    return out


def _ensure_baseline() -> None:
    global _baseline_ready
    if _baseline_ready:
        return
    for name, spec in _SPECS.items():
        if spec.writable:
            _BASELINE[name] = getattr(settings, name, None)
    _baseline_ready = True


def load_rows() -> dict[str, str]:
    """一次查询取全部覆盖行。读库失败 ⇒ 按"无覆盖"返回（只读面不该因此白屏）。"""
    try:
        from ..models.base import get_meta_session
        from ..models.core import PlatformSetting

        session = get_meta_session()
        try:
            return {row.setting_key: row.value
                    for row in session.query(PlatformSetting).all()}
        finally:
            session.close()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"平台配置：读取覆盖值失败（按未覆盖处理）：{e}")
        return {}


def apply_overrides() -> dict[str, str]:
    """把库里可写字段的覆盖值应用到内存单例。返回真正应用上的 `{name: raw}`。

    在 lifespan 启动时调用一次。重复调用安全（`_BASELINE` 只在第一次快照）。
    """
    _ensure_baseline()
    _INVALID.clear()
    applied: dict[str, str] = {}
    for name, raw in load_rows().items():
        spec = _SPECS.get(name)
        # 通用写面只认 `writable`；V4f 的专属写面字段（`_INTERNAL_APPLIED`）
        # 也必须在启动时应用，否则「模型池存了库、重启后回到 .env 旧值」。
        if spec is None or not (spec.writable or name in _INTERNAL_APPLIED):
            continue
        plain = raw
        if spec.secret:
            # 🔴 密钥行 fail-closed：缺键 / 错钥 / 明文存库都**不应用**，但**保留行**
            # （删了管理员就再也看不到自己错在哪）。原因由只读面的 `invalid` 红字显示。
            try:
                plain = secret_box.decrypt(raw)
            except secret_box.SecretBoxError as e:
                _INVALID[name] = str(e)
                logger.warning(f"平台配置：{name} 的密钥覆盖未应用（{e}）；保留该行待修正")
                continue
        try:
            value = coerce(name, plain)
        except InvalidValue as e:
            _INVALID[name] = str(e)
            logger.warning(f"平台配置：{name} 的覆盖值未应用（{e}）；保留该行，请在界面上修正")
            continue
        setattr(settings, name, value)
        applied[name] = raw
    if applied:
        logger.info(f"平台配置：已应用 {len(applied)} 项覆盖（{', '.join(sorted(applied))}）")
    return applied


def set_values(changes: dict[str, str]) -> dict[str, Any]:
    """批量写入（**先全部校验、再一次性落库**）。返回 `{name: 新值}`。

    任何一条不合法 ⇒ 抛 `InvalidValue`，内存与库都不动 —— 半批生效是比 400 更难查的形状。
    """
    if not changes:
        raise InvalidValue("没有要保存的配置项")
    prepared: dict[str, Any] = {}
    to_store: dict[str, str] = {}
    for name, raw in changes.items():
        spec = _SPECS.get(name)
        if spec is None:
            raise InvalidValue(f"未知配置项：{name}")
        if not spec.writable:
            raise InvalidValue(f"{name} 不能在界面上修改（{spec.reason or spec.apply}）")
        text = "" if raw is None else str(raw)
        if spec.secret:
            # 密钥：留空=不改（前端不会发），空串提交=错误 —— 清除只能走「恢复默认」。
            if not text.strip():
                raise InvalidValue(f"{name} 的值不能为空；如需清除请用「恢复默认」")
        value = coerce(name, text)
        prepared[name] = value
        stored = serialize(value)
        if spec.secret:
            # 🔴 **加密在落库之前**，且缺根钥时整批失败（全有或全无）：
            # 明文进 `platform_settings` 就再也收不回来了（备份里到处都是）。
            try:
                stored = secret_box.encrypt(stored)
            except secret_box.SecretBoxError as e:
                raise InvalidValue(str(e)) from e
        to_store[name] = stored

    _ensure_baseline()
    set_overrides(to_store)
    for name, value in prepared.items():
        setattr(settings, name, value)
        _INVALID.pop(name, None)
    return prepared


def store_secret_value(name: str, plain: str) -> str:
    """**专属写面**的凭据落库（V4f）：加密 → 落库 → 内存。返回落库值（密文）。

    ⚠️ 只接受 `_INTERNAL_APPLIED` 里的字段（目前只有 `llm_models`）。它们**不进通用写面**
    （否则同一份池有两个可编辑入口），但仍要享受 V4a 的加密与 fail-closed 纪律：
    缺根钥 ⇒ `MissingKey`（⛔ 不发明文降级）；写库失败 ⇒ 内存不动。
    """
    if name not in _INTERNAL_APPLIED:
        raise InvalidValue(f"{name} 不是专属写面字段，不能走 store_secret_value")
    if not plain.strip():
        raise InvalidValue(f"{name} 的值不能为空")
    try:
        stored = secret_box.encrypt(plain)
    except secret_box.SecretBoxError as e:
        raise InvalidValue(str(e)) from e
    set_overrides({name: stored})
    setattr(settings, name, plain)
    _INVALID.pop(name, None)
    return stored


def clear_value(name: str) -> Any:
    """恢复出厂值：删覆盖行 + 把内存改回**覆盖前的快照**。返回恢复后的值。"""
    spec = _SPECS.get(name)
    if spec is None:
        raise InvalidValue(f"未知配置项：{name}")
    if not spec.writable:
        raise InvalidValue(f"{name} 不能在界面上修改（{spec.reason or spec.apply}）")
    _ensure_baseline()
    delete_override(name)
    _INVALID.pop(name, None)
    if name in _BASELINE:
        setattr(settings, name, _BASELINE[name])
    return getattr(settings, name)


def run_hooks(names: Iterable[str]) -> list[str]:
    """跑写后钩子，返回给界面看的提示列表。**钩子失败不影响已落地的写**。

    - 同一批里多个字段共用一个钩子 ⇒ 只跑一次（三个 chroma 字段会一起改）。
    - 钩子抛异常 ⇒ 记 warning + 一条红字，⛔ 不回滚：值已经落库，
      假装没写成反而让人以为"再点一次就好"。
    """
    notes: list[str] = []
    done: set[Any] = set()
    for name in sorted(set(names)):
        hook = _HOOKS.get(name)
        if hook is None or hook in done:
            continue
        done.add(hook)
        try:
            msg = hook()
        except Exception as e:  # noqa: BLE001 —— 钩子是附属动作，不该炸掉写入响应
            logger.warning(f"平台配置：{name} 的写后处理失败（值已保存）：{e}")
            notes.append(f"{name}：⚠ 写后处理失败（{e}）—— 值已保存，旧客户端仍在使用")
            continue
        if msg:
            notes.append(f"{name}：{msg}")
    return notes


def invalid_reasons() -> dict[str, str]:
    """启动期没应用上的字段 → 原因。只读面把它渲染成一行红字。"""
    return dict(_INVALID)
