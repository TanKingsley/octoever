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

# 支持的提供者（与 _build_llm / config 的 Literal 一致）
_VALID_PROVIDERS = {"openai", "anthropic", "ollama"}

# 默认构建器：局部 import 防循环依赖（model_pool.py ↔ langchain_agent.py）
def _default_builder(provider: str, model: str, **kwargs: Any) -> Any:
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
    enabled: bool = True
    priority: int = 0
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
            "priority": int(self.priority),
        }
        return d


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
            logger.warning("[model_pool] 跳过模型条目（缺 model）")
            continue
        try:
            enabled = bool(item.get("enabled", True))
        except (ValueError, TypeError):
            enabled = True
        try:
            priority = int(item.get("priority", 0) or 0)
        except (ValueError, TypeError):
            priority = 0
        entries.append(ModelEntry(
            key=str(item.get("key", "") or "") or f"m{i}",
            name=str(item.get("name", "") or ""),
            provider=provider,
            model=model,
            base_url=str(item.get("base_url", "") or "") or None,
            api_key=str(item.get("api_key", "") or ""),
            enabled=enabled,
            priority=priority,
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
    """

    def __init__(self, entries_json: str, llm_builder: Callable | None = None,
                 cooldown: float = 60.0, cost_label: str = "nl2sql",
                 temperature: float = 0.0) -> None:
        self._builder = llm_builder or _default_builder
        self._cooldown = cooldown
        self._cost_label = cost_label
        self._temperature = temperature
        self._lock = threading.Lock()
        # 按 (priority, 原配置序号) 稳定升序 → 高优先级模型排前，同优先级保持配置顺序
        parsed = parse_model_entries(entries_json)
        self._entries = [e for _, e in sorted(enumerate(parsed), key=lambda t: (t[1].priority, t[0]))]

    @property
    def size(self) -> int:
        return len(self._entries)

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
                )
                e.build_error = ""
            except Exception as ex:
                e.build_error = str(ex)
                logger.error(f"[model_pool] 模型构建失败 {e.name or e.model}: {ex}")
        return e.llm

    def healthy_llms(self) -> list[ModelEntry]:
        """返回按优先级排序、可用且未冷却的条目（懒构建失败的跳过）。"""
        now = time.monotonic()
        out = []
        for e in self._entries:
            if not e.enabled:
                continue
            if not self._ensure_llm(e) or e.build_error:
                continue
            if now < e.fail_until:
                continue
            out.append(e)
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
