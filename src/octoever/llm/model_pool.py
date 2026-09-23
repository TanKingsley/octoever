"""
多 LLM 模型池 —— 手动配置多个模型，按优先级故障切换。

模型池来自 ``settings.llm_models``（JSON 数组字符串，与 ``settings.tenants`` 同款先例），
每项描述一个模型（provider/model/base_url/api_key/priority/enabled）。池为空时
LangChainSQLAgent 行为与单模型完全一致（不引入任何额外调用或异常）。

核心语义：
- 优先级：``priority`` 升序即使用顺序（数字小优先，同优先级按配置顺序）。
- 故障切换：某模型生成抛异常 → ``mark_failure`` 记冷却（默认 ``settings.llm_failover_cooldown`` 秒），
  冷却期内跳过；冷却结束自动恢复轮询。空内容不记冷却（可能是模型正常输出空，非故障）。
- 懒构建：LLM 实例首次用到才构建，单个条目构建失败只记 ``build_error`` 跳过，不崩池。
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)

# 支持的提供者（openai/anthropic/ollama 走 _build_llm；poweragent/dify/fastgpt 为
# 智能提取定制业务平台，走 extraction.engine_providers 适配器，字段见 ModelEntry）
_VALID_PROVIDERS = {"openai", "anthropic", "ollama", "poweragent", "dify", "fastgpt"}
_CUSTOM_PROVIDERS = {"poweragent", "dify", "fastgpt"}


def _default_builder(provider: str, model: str, **kwargs: Any) -> Any:
    """模型池默认构建器：定制平台 → extraction 适配器；其余 → _build_llm。

    定制平台适配器（_PowerAgentLLM/_DifyLLM/_FastGPTLLM）只认 ModelConfig + temperature，
    api_key 由各平台的专属字段（access_key/secret_key/authorization）代替。
    """
    if provider in _CUSTOM_PROVIDERS:
        from ..extraction.store import ModelConfig
        from ..extraction.engine_providers import _PowerAgentLLM, _DifyLLM, _FastGPTLLM
        e = kwargs.pop("entry", None)
        m = ModelConfig(
            name=(e.name if e is not None else "") or model or provider,
            mode=provider,
            base_url=kwargs.get("base_url") or (e.base_url if e is not None else "") or "",
            api_key=kwargs.get("api_key") or (e.api_key if e is not None else ""),
            model_name=model,
            temperature=float(kwargs.get("temperature", 0.1) or 0.1),
            agent_id=e.agent_id if e is not None else "",
            access_key=e.access_key if e is not None else "",
            secret_key=e.secret_key if e is not None else "",
            sign_method=e.sign_method if e is not None else "HMAC-SHA256",
            callback_url=e.callback_url if e is not None else "",
            app_id=e.app_id if e is not None else "",
            authorization=e.authorization if e is not None else "",
            dify_inputs=e.dify_inputs if e is not None else "",
            timeout=60,
        )
        _cls = {"poweragent": _PowerAgentLLM, "dify": _DifyLLM, "fastgpt": _FastGPTLLM}[provider]
        return _cls(m, m.temperature)
    kwargs.pop("entry", None)
    from .langchain_agent import _build_llm
    return _build_llm(provider=provider, model=model, **kwargs)


@dataclass
class ModelEntry:
    """一条模型池配置 + 运行时状态。"""
    key: str
    name: str = ""
    provider: str = "openai"
    model: str = ""
    base_url: str | None = None
    api_key: str = ""
    enabled: bool = True        # 模型开关（总开关）：关 = 主/轻两池都不参与
    as_main: bool = True        # 主模型开关：参与 SQL/知识库主链路（与模型开关独立）
    priority: int = 0
    tags: list[str] = field(default_factory=list)  # 用途标签，如 "light"=可用于轻量模型场景
    # 定制平台（poweragent/dify/fastgpt）接入参数，与 extraction.store.ModelConfig 对齐
    agent_id: str = ""          # poweragent
    access_key: str = ""        # poweragent
    secret_key: str = ""        # poweragent
    sign_method: str = "HMAC-SHA256"  # poweragent
    callback_url: str = ""      # poweragent
    app_id: str = ""            # fastgpt
    authorization: str = ""     # dify / fastgpt
    dify_inputs: str = ""       # dify（{{content}} 占位符模板）
    # 连通性测试结果（持久化）：测试失败模型在 healthy_llms 中沉底兜底
    last_test_ok: bool | None = None  # None=未测试；True=最近一次测试通过；False=失败
    last_test_msg: str = ""           # 最近一次测试摘要（响应/错误，截断 200）
    last_test_at: str = ""            # 最近一次测试时间（ISO 字符串）
    # 运行时状态（不持久化）
    llm: Any = None
    build_error: str = ""        # 懒构建失败原因（非空=该模型不可用）
    fail_until: float = 0.0      # time.monotonic() 冷却截止时间（<=now 表示未冷却）

    def to_dict(self, mask_secret: bool = True) -> dict:
        """转为可持久化/下发的 dict。mask_secret=True 时 api_key 打码为 "***"。"""
        d = {
            "key": self.key,
            "name": self.name,
            "provider": self.provider,
            "model": self.model,
            "base_url": self.base_url or "",
            "api_key": "***" if mask_secret and self.api_key else self.api_key,
            "enabled": bool(self.enabled),
            "as_main": bool(self.as_main),
            "priority": int(self.priority),
            "tags": list(self.tags),
            "agent_id": self.agent_id,
            "access_key": "***" if mask_secret and self.access_key else self.access_key,
            "secret_key": "***" if mask_secret and self.secret_key else self.secret_key,
            "sign_method": self.sign_method,
            "callback_url": self.callback_url,
            "app_id": self.app_id,
            "authorization": "***" if mask_secret and self.authorization else self.authorization,
            "dify_inputs": self.dify_inputs,
            "last_test_ok": self.last_test_ok,
            "last_test_msg": self.last_test_msg,
            "last_test_at": self.last_test_at,
        }
        return d


def _parse_tags(raw: Any) -> list[str]:
    """规范化 tags：兼容 JSON 数组 ['light'] 或逗号分隔字符串 "light,heavy"，
    统一小写、strip、去重（保持配置顺序）。"""
    if isinstance(raw, str):
        parts = raw.replace("，", ",").split(",")
    elif isinstance(raw, (list, tuple)):
        parts = raw
    else:
        return []
    tags: list[str] = []
    for p in parts:
        t = str(p).strip().lower()
        if t and t not in tags:
            tags.append(t)
    return tags


def parse_model_entries(json_str: str) -> list[ModelEntry]:
    """解析 ``settings.llm_models`` JSON 字符串为有序 ModelEntry 列表。

    容错：非法 JSON → 空列表（池静默禁用，不崩服务）；缺失 model / provider 非法 → 跳过该项。
    返回顺序 = 原始配置顺序（优先级排序交给 ModelPool.__init__）。
    """
    if not json_str or not json_str.strip():
        return []
    try:
        raw = json.loads(json_str)
    except (ValueError, TypeError) as e:
        logger.warning(f"[model_pool] llm_models JSON 解析失败，模型池禁用: {e}")
        return []
    if not isinstance(raw, list):
        logger.warning("[model_pool] llm_models 非数组，模型池禁用")
        return []

    entries: list[ModelEntry] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        provider = str(item.get("provider", "") or "").strip().lower()
        model = str(item.get("model", "") or "").strip()
        if provider not in _VALID_PROVIDERS:
            logger.warning(f"[model_pool] 跳过模型条目（provider 非法）: {provider!r}")
            continue
        if not model:
            # 定制平台（poweragent/dify/fastgpt）的 model 只是标签，适配器不用它发请求，
            # 为空时用 name / provider 兜底；OpenAI 兼容系必须有真实模型名。
            if provider in _CUSTOM_PROVIDERS:
                model = str(item.get("name", "") or "").strip() or provider
            else:
                logger.warning("[model_pool] 跳过模型条目（缺 model）")
                continue
        try:
            enabled = bool(item.get("enabled", True))
        except (ValueError, TypeError):
            enabled = True
        _asm = item.get("as_main", True)
        if isinstance(_asm, bool):
            as_main = _asm
        elif isinstance(_asm, str):
            as_main = _asm.strip().lower() in ("true", "1", "yes")
        else:
            try:
                as_main = bool(_asm)
            except (ValueError, TypeError):
                as_main = True
        try:
            priority = int(item.get("priority", 0) or 0)
        except (ValueError, TypeError):
            priority = 0
        _lto = item.get("last_test_ok")
        if _lto is None:
            last_test_ok = None
        elif isinstance(_lto, bool):
            last_test_ok = _lto
        else:
            last_test_ok = str(_lto).strip().lower() in ("true", "1", "yes")
        entries.append(ModelEntry(
            key=str(item.get("key", "") or "") or f"m{i}",
            name=str(item.get("name", "") or ""),
            provider=provider,
            model=model,
            base_url=str(item.get("base_url", "") or "") or None,
            api_key=str(item.get("api_key", "") or ""),
            enabled=enabled,
            as_main=as_main,
            priority=priority,
            tags=_parse_tags(item.get("tags")),
            agent_id=str(item.get("agent_id", "") or ""),
            access_key=str(item.get("access_key", "") or ""),
            secret_key=str(item.get("secret_key", "") or ""),
            sign_method=str(item.get("sign_method", "") or "HMAC-SHA256"),
            callback_url=str(item.get("callback_url", "") or ""),
            app_id=str(item.get("app_id", "") or ""),
            authorization=str(item.get("authorization", "") or ""),
            dify_inputs=str(item.get("dify_inputs", "") or ""),
            last_test_ok=last_test_ok,
            last_test_msg=str(item.get("last_test_msg", "") or "")[:200],
            last_test_at=str(item.get("last_test_at", "") or ""),
        ))
    return entries


class ModelPool:
    """有序模型池：构建可用 LLM 列表 + 冷却跟踪。

    Args:
        entries_json: settings.llm_models 原样传入（JSON 字符串）。
        llm_builder: 构建函数，签名 (provider, model, **kwargs) -> llm。默认用 _build_llm
            （局部 import 防循环）。测试注入假构建器。
        cooldown: 默认冷却秒数；mark_failure 会优先读 settings.llm_failover_cooldown 动态值。
        cost_label: 构建 LLM 时写入的成本标签（SQL 主链路 "nl2sql"，RAG 回答 "rag"）。
        temperature: 构建 LLM 时写入的采样温度（SQL 主链路 0.0，RAG 回答 0.3 与 light_model 一致）。
        required_tag: 非空时只返回带该 tag 的条目（轻量池传 "light"）。
        stream_usage: 透传给 `_build_llm`，让**流式**响应带上 usage（默认关）。
            只有「池内候选 + 通用 astream 通道」需要它，理由见 `__init__` 里的注释。
    """

    def __init__(self, entries_json: str, llm_builder: Callable | None = None,
                 cooldown: float = 60.0, cost_label: str = "nl2sql",
                 temperature: float = 0.0, required_tag: str | None = None,
                 stream_usage: bool = False) -> None:
        self._builder = llm_builder or _default_builder
        self._cooldown = cooldown
        self._cost_label = cost_label
        self._temperature = temperature
        self._required_tag = required_tag  # 非空时 healthy_llms 只返回带该 tag 的条目
        # 透传到 `_build_llm(stream_usage=...)`。**默认关 ⇒ 存量调用方一字不变。**
        # 🔴 需要打开的只有「池内候选 + 走通用 `astream` 通道」这一种情形：`FailoverLLM`
        # 刻意不暴露 `async_client` ⇒ `astream_completion` 走 `_run_generic` ⇒ 拿不到
        # 用量就记不了账（自定义 base_url 下 langchain-openai 不会自动要 usage，
        # 详见 `_build_llm` 的 docstring）。主池不用开 —— 它走 `_run_openai`，
        # payload 里 `stream_options` 是硬编码的。
        # ⚠️ 打开后每个流式请求会带 `stream_options.include_usage`；不认这个参数的
        # OpenAI 兼容网关会 400 —— 由 `FailoverLLM` 的冷却切换兜底（切下一候选，
        # 全挂则回退不带该参数的单模型）。
        self._stream_usage = stream_usage
        self._lock = threading.Lock()
        # 按 (priority, 原配置序号) 稳定升序 → 高优先级模型排前，同优先级保持配置顺序
        parsed = parse_model_entries(entries_json)
        self._entries = [e for _, e in sorted(enumerate(parsed), key=lambda t: (t[1].priority, t[0]))]

    @property
    def size(self) -> int:
        return len(self._entries)

    def has_entries_with_tag(self, tag: str) -> bool:
        """池内是否配置了带指定 tag 的条目（与健康状态/是否启用无关）。"""
        return any(tag in e.tags for e in self._entries)

    def _ensure_llm(self, e: ModelEntry) -> Any:
        """懒构建 entry 的 LLM；构建失败只记 build_error，不抛（不崩池）。"""
        if e.llm is not None:
            return e.llm
        with self._lock:
            if e.llm is not None:
                return e.llm
            try:
                e.llm = self._builder(
                    provider=e.provider,
                    model=e.model,
                    cost_label=self._cost_label,
                    temperature=self._temperature,
                    base_url=e.base_url,
                    api_key=e.api_key,
                    entry=e,
                    stream_usage=self._stream_usage,
                )
                e.build_error = ""
            except Exception as ex:
                e.build_error = str(ex)
                logger.error(f"[model_pool] 模型构建失败 {e.name or e.model}: {ex}")
        return e.llm

    def healthy_llms(self) -> list[ModelEntry]:
        """返回按优先级排序、可用且未冷却的条目（懒构建失败的跳过）。

        模型开关 / 主模型 / 轻量模型三开关完全独立，互不牵制：
        - ``enabled``（模型开关，总开关）：关 = 主/轻两池都不参与；
        - ``as_main``（主模型开关）：required_tag 为空（主池 / SQL / RAG）时参与；
        - ``tags`` 含 ``required_tag``（轻量开关）：required_tag 非空（轻量池用 tag="light"
          过滤）时参与。
        因此「模型开关=开 + 主模型=关 + 轻量=开」的条目只服务轻量任务；
        「模型开关=开 + 主模型=开 + 轻量=关」只服务主链路。
        连通性测试失败（last_test_ok=False）的条目沉底到末尾兜底，正常条目永远优先。"""
        now = time.monotonic()
        out = []
        for e in self._entries:
            if not e.enabled:
                # 模型开关（总开关）：关 = 主/轻都不参与
                continue
            if self._required_tag:
                # 轻量池：轻量开关（tags 含 required_tag）
                if self._required_tag not in e.tags:
                    continue
            else:
                # 主池：主模型开关（as_main）
                if not e.as_main:
                    continue
            if not self._ensure_llm(e) or e.build_error:
                continue
            if now < e.fail_until:
                continue
            out.append(e)
        # 测试失败的模型沉底兜底：正常模型永远优先尝试，全部失败后才轮到它。
        # 稳定排序保证两组内部仍按 priority 升序（同组相对顺序不变）。
        out.sort(key=lambda e: e.last_test_ok is False)
        return out

    def mark_failure(self, e: ModelEntry, cooldown: float | None = None) -> None:
        """记录模型失败，进入冷却。冷却时长优先取显式传入值，其次动态读 settings。"""
        if cooldown is None:
            try:
                from ..config import settings
                cooldown = float(settings.llm_failover_cooldown)
            except Exception:
                cooldown = self._cooldown
        cooldown = max(0.0, cooldown or 0.0)
        with self._lock:
            e.fail_until = max(e.fail_until, time.monotonic() + cooldown)

    def mark_success(self, e: ModelEntry) -> None:
        """模型成功：清除冷却状态。"""
        with self._lock:
            e.fail_until = 0.0

    def close(self) -> None:
        """释放所有已构建 LLM 的底层资源（httpx 连接池等）。"""
        for e in self._entries:
            llm = e.llm
            if llm is None:
                continue
            client = getattr(llm, "client", None)
            if client and hasattr(client, "close"):
                try:
                    client.close()
                except Exception:
                    pass
            e.llm = None
            e.build_error = ""


class FailoverLLM:
    """透明故障切换包装：把模型池伪装成单个 LLM，ainvoke/astream 按优先级切换。

    轻量场景（洞察解读/追问/评分/自检等）经 ``_get_light_llm`` 拿到本包装后，现有调用方
    （``.ainvoke()`` / 传给 ``astream_completion`` 走通用 astream）零改动获得模型池故障切换：
    池内健康条目按优先级尝试，失败 ``pool.mark_failure`` 冷却切下一条目，成功 ``mark_success``；
    池空或全部失败回退 ``fallback_builder()`` 构建的单模型（保留角色专属 temperature / cost_label）。

    依赖注入 ``candidates_fn`` / ``fallback_builder``，避免 model_pool ↔ interpreter 循环导入。
    刻意不暴露 ``async_client``：使 ``astream_completion`` 走通用 astream 通道，切换由本类接管。
    """

    def __init__(self, candidates_fn: Callable[[], list[tuple[Any, str, ModelEntry, "ModelPool"]]],
                 fallback_builder: Callable[[], Any],
                 temperature: float = 0.3, model_name: str = "") -> None:
        self._candidates_fn = candidates_fn  # () -> [(llm, 显示名, entry, pool)]
        self._fallback_builder = fallback_builder
        self._fallback: Any = None
        self.temperature = temperature
        self.model_name = model_name or ""
        self.model = self.model_name

    def _fallback_llm(self) -> Any:
        if self._fallback is None:
            self._fallback = self._fallback_builder()
        return self._fallback

    async def ainvoke(self, messages: Any, **kwargs: Any) -> Any:
        last_err = ""
        for llm, name, entry, pool in self._candidates_fn():
            try:
                res = await llm.ainvoke(messages, **kwargs)
                pool.mark_success(entry)
                logger.info(f"[model_pool] 轻量调用命中模型 {name}")
                return res
            except Exception as e:
                pool.mark_failure(entry)
                logger.warning(f"[model_pool] 轻量模型 {name} 失败，冷却切换: {e}")
                last_err = str(e)
        if last_err:
            logger.warning(f"[model_pool] 轻量池全部失败，回退单模型: {last_err}")
        return await self._fallback_llm().ainvoke(messages, **kwargs)

    async def astream(self, messages: Any, **kwargs: Any) -> Any:
        yielded = False
        for llm, name, entry, pool in self._candidates_fn():
            try:
                async for chunk in llm.astream(messages, **kwargs):
                    yielded = True
                    yield chunk
                pool.mark_success(entry)
                logger.info(f"[model_pool] 轻量流式命中模型 {name}")
                return
            except Exception as e:
                pool.mark_failure(entry)
                logger.warning(f"[model_pool] 轻量模型 {name} 流式失败，冷却切换: {e}")
                if yielded:
                    raise  # 已产出部分内容，交上层 astream_completion 保留部分返回
        async for chunk in self._fallback_llm().astream(messages, **kwargs):
            yield chunk

    def set_context(self, label: str = "", username: str = "", tenant_id: str | None = None) -> None:
        """透传成本追踪上下文到已构建候选 + 回退单模型。"""
        for llm, _name, _entry, _pool in self._candidates_fn():
            if hasattr(llm, "set_context"):
                try:
                    llm.set_context(label=label, username=username, tenant_id=tenant_id)
                except Exception as e:
                    logger.warning(f"set_context 失败: {e}")
        if self._fallback is not None and hasattr(self._fallback, "set_context"):
            try:
                self._fallback.set_context(label=label, username=username, tenant_id=tenant_id)
            except Exception as e:
                logger.warning(f"set_context 失败: {e}")

    def close(self) -> None:
        seen: set[int] = set()
        for _llm, _name, _entry, pool in self._candidates_fn():
            if id(pool) not in seen:
                seen.add(id(pool))
                try:
                    pool.close()
                except Exception:
                    pass
        if self._fallback is not None:
            client = getattr(self._fallback, "client", None)
            if client and hasattr(client, "close"):
                try:
                    client.close()
                except Exception:
                    pass
            self._fallback = None
