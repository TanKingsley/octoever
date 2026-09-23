"""第三方 LLM 平台适配器 —— Dify / FastGPT / PowerAgent。"""

from __future__ import annotations

import json as _json
import logging
import re as _re
import time as _t
import uuid as _uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .store import ModelConfig

logger = logging.getLogger(__name__)


class _PoolCompatibleMixin:
    """补齐模型池调用面所需接口（astream / set_context / temperature / client / close）。

    适配器原只服务提取任务的 ainvoke 批处理；接入模型池后，SQL / 知识库 / 轻量任务
    会以 langchain LLM 的方式调用：``astream`` 单次 yield 结果、``set_context`` 透传
    成本上下文、``temperature`` 供 langchain 侧临时改温（多候选/修复路径读 llm.temperature）、
    ``client``/``close`` 兼容 ``ModelPool.close`` 的资源释放探测。
    """

    @property
    def temperature(self) -> float:
        """公开温度属性：langchain 侧 ``llm.temperature`` 读写在多候选/修复路径是硬依赖，
        缺了会 AttributeError 被误判为模型故障而冷却切换（曾致 poweragent-chat 进冷却）。"""
        return getattr(self, "_temperature", 0.0)

    @temperature.setter
    def temperature(self, value: float) -> None:
        self._temperature = value

    @property
    def model_name(self) -> str:
        """真实模型名（langchain_agent astream 取 ``llm.model_name`` 用于 cost 日志，
        缺失会显示 ``-`` 让人误以为用的是默认模型，实际是池条目）。

        优先取池条目名（ModelConfig.name，如 poweragent-chat，辨识度最高）；
        name 为空时回退 model_name（如 PA）——model_name 是池条目的 model 字段。"""
        m = getattr(self, "_model", None)
        if m is None:
            return ""
        return getattr(m, "name", "") or getattr(m, "model_name", "")

    @property
    def client(self):
        """兼容 ModelPool.close 的 getattr(llm, "client") 探测（返回 httpx AsyncClient）。"""
        return getattr(self, "_client", None)

    def close(self):
        """同步置空底连接引用（httpx AsyncClient 的同步 close 由 ModelPool.close 负责）。"""
        self._client = None

    def set_context(self, label: str = "", username: str = "", tenant_id: str | None = None):
        """兼容 `ModelPool.set_context` / `CostTrackingLLM.set_context` 的调用形状。

        🔴 **`tenant_id` 必须收下并透传**（v0.114 修）：以前签名里没有它，而
        `FailoverLLM.set_context`（`llm/model_pool.py`）是按
        `llm.set_context(label=…, username=…, tenant_id=…)` 调的 ⇒ **TypeError**
        被这里的 except 吞成一条 warning ⇒ 定制平台（PowerAgent 等）的账
        **静默落 default 空间**。用户名也一起丢了。
        """
        try:
            self.set_task_context(username=username, tenant_id=tenant_id or "default")
        except Exception as e:
            # 不静默：这里失败 = 这一批调用的归属全错，而「错归属」比丢账更难查
            logger.warning(f"[{type(self).__name__}] set_context 失败: {e}")

    async def astream(self, messages, **kwargs):
        """非流式平台统一走 ainvoke，单次 yield 全量结果（astream_completion 通用通道）。"""
        res = await self.ainvoke(messages, **kwargs)
        yield SimpleNamespace(content=res.content, reasoning_content=None, usage_metadata=None)


def _parse_dify_inputs(raw: str) -> dict:
    """把 dify_inputs 规范化成 dict（Dify API 要求 inputs 是对象）。

    兼容两种存储形式：
    - JSON 对象 {"question": "{{content}}"}（后端约定形式）
    - 数组 [{"key":"question","val":"{{content}}"}]（前端「添加变量」表单形式）

    空串 / 非法 JSON / 无法识别的内容 → 返回空 dict（由调用方决定兜底值）。
    """
    if not raw:
        return {}
    try:
        parsed = _json.loads(raw)
    except Exception:
        return {}
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list):
        out = {}
        for it in parsed:
            if isinstance(it, dict):
                k = it.get("key") or it.get("k") or it.get("name")
                if k:
                    out[str(k)] = it.get("val", it.get("value", ""))
        return out
    return {}


# ── Dify LLM 适配器 ──

class _DifyLLM(_PoolCompatibleMixin):
    """Dify 业务平台 LLM 适配器。

    仅支持本地文件解析，内容通过 dify_inputs 的 {{content}} 占位符传入。
    请求格式：POST {base_url}  body: {inputs, response_mode: "blocking", user}
    """

    class _FakeResponse:
        def __init__(self, content: str, tokens: int = 0):
            self.content = content
            self.response_metadata = {"token_usage": {"total_tokens": tokens}}

    def __init__(self, model: ModelConfig, temperature: float = 0.1, log_cb=None):
        self._model = model
        self._temperature = temperature
        self._client: Any = None
        self._log_cb = log_cb

    def set_task_context(self, task_id: str = "", task_name: str = "", username: str = "", tenant_id: str = "default"):
        self._ctx_username = username or "octoever"

    def _plog(self, level: str, msg: str):
        if level == "ERROR": logger.error(msg)
        elif level == "WARN": logger.warning(msg)
        else: logger.info(msg)
        if self._log_cb:
            try: self._log_cb(level, f"[Dify] {msg}")
            except Exception: pass

    def _get_client(self):
        import httpx
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=float(self._model.timeout or 60))
        return self._client

    async def ainvoke(self, messages: list, chat_id: str = "", chatitem_id: str = "") -> _FakeResponse:
        """发送 Dify 请求。从 messages 提取内容，替换 dify_inputs 中的 {{content}}。"""
        user_content = ""
        for msg in messages:
            if hasattr(msg, "content"):
                user_content += str(msg.content)
            elif isinstance(msg, dict):
                user_content += str(msg.get("content", ""))

        # dify_inputs 可能是前端数组形式 [{key,val}] 或对象形式 {k:v}，统一转成 dict
        inputs = _parse_dify_inputs(self._model.dify_inputs or "")
        if not inputs:
            inputs = {"input_content": "{{content}}"}

        for _k, _v in inputs.items():
            if isinstance(_v, str) and "{{content}}" in _v:
                inputs[_k] = _v.replace("{{content}}", user_content)
            elif isinstance(_v, str) and _v == "":
                inputs[_k] = user_content

        payload = {"inputs": inputs, "response_mode": "blocking", "user": getattr(self, "_ctx_username", "octoever")}
        headers = {"Authorization": self._model.authorization, "Content-Type": "application/json"}
        self._plog("INFO", f"调用 Dify: url={self._model.base_url} content_len={len(user_content)} inputs={_json.dumps(inputs, ensure_ascii=False)[:200]}")
        t0 = _t.perf_counter()
        client = self._get_client()
        resp = await client.post(self._model.base_url, json=payload, headers=headers)
        if resp.status_code >= 400:
            raw = resp.content
            try:
                err_body = raw.decode('utf-8', errors='replace')[:500]
            except Exception:
                err_body = str(raw)[:500]
            raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
        data = resp.json()
        elapsed = round((_t.perf_counter() - t0) * 1000, 1)
        outputs = data.get("data", {}).get("outputs", {})
        content = _json.dumps(outputs, ensure_ascii=False) if outputs else str(data)
        self._plog("INFO", f"Dify 返回: {elapsed}ms preview={content[:100]}")
        return self._FakeResponse(content, 0)


# ── FastGPT LLM 适配器 ──

class _FastGPTLLM(_PoolCompatibleMixin):
    """FastGPT 业务平台 LLM 适配器。

    仅支持本地文件解析（内容直接拼入 messages），不支持云端文件上传。
    请求格式：POST {base_url}  body: {chatId, appId, messages, ...}
    """

    class _FakeResponse:
        def __init__(self, content: str, tokens: int = 0):
            self.content = content
            self.response_metadata = {"token_usage": {"total_tokens": tokens}}

    def __init__(self, model: ModelConfig, temperature: float = 0.1, log_cb=None):
        self._model = model
        self._temperature = temperature
        self._client: Any = None
        self._log_cb = log_cb

    def set_task_context(self, task_id: str = "", task_name: str = "", username: str = "", tenant_id: str = "default"):
        self._ctx_task_id = task_id
        self._ctx_task_name = task_name
        self._ctx_username = username

    def _plog(self, level: str, msg: str):
        if level == "ERROR": logger.error(msg)
        elif level == "WARN": logger.warning(msg)
        else: logger.info(msg)
        if self._log_cb:
            try: self._log_cb(level, f"[FastGPT] {msg}")
            except Exception: pass

    def _get_client(self):
        import httpx
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=float(self._model.timeout or 60))
        return self._client

    async def ainvoke(self, messages: list, chat_id: str = "", chatitem_id: str = "") -> _FakeResponse:
        """发送 FastGPT 请求。chat_id / chatitem_id 为空时自动生成 UUID。"""
        user_content = ""
        for msg in messages:
            if hasattr(msg, "content"):
                user_content += str(msg.content)
            elif isinstance(msg, dict):
                user_content += str(msg.get("content", ""))

        payload = {
            "chatId": chat_id or str(_uuid.uuid4()),
            "stream": False,
            "detail": False,
            "responseChatItemId": chatitem_id or str(_uuid.uuid4()),
            "appId": self._model.app_id,
            "variables": {},
            "messages": [{"role": "user", "content": user_content}],
        }
        headers = {
            "Authorization": self._model.authorization,
            "Content-Type": "application/json",
        }
        self._plog("INFO", f"调用 FastGPT: url={self._model.base_url} appId={self._model.app_id} content_len={len(user_content)}")
        t0 = _t.perf_counter()
        client = self._get_client()
        resp = await client.post(self._model.base_url, json=payload, headers=headers)
        if resp.status_code >= 400:
            raw = resp.content
            try:
                err_body = raw.decode('utf-8', errors='replace')[:500]
            except Exception:
                err_body = str(raw)[:500]
            raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
        data = resp.json()
        elapsed = round((_t.perf_counter() - t0) * 1000, 1)
        content = ""
        choices = data.get("choices", [])
        if choices:
            content = choices[0].get("message", {}).get("content", "")
        tokens = data.get("usage", {}).get("total_tokens", 0)
        self._plog("INFO", f"FastGPT 返回: {elapsed}ms tokens={tokens} preview={content[:100]}")
        return self._FakeResponse(content, tokens)


# ── PowerAgent LLM 适配器 ──

def _summarize_schema_text(text: str, max_tables: int = 8, max_cols: int = 12) -> str:
    """从 system 消息提取表结构摘要（表名 + 字段列表），供日志一眼确认 schema 是否带入。

    DDL 是 ``[表名]`` 表头 + ``  列名 类型`` 缩进行（db.connector.TableInfo.to_prompt_text 格式）；
    字段名取自列行，忽略 FK / 样例 / 注释行。无表头标记时回退识别 ``CREATE TABLE xxx``。
    """
    if not text or not text.strip():
        return "system≈空（无 system 消息内容）"
    # 按 [表名] 表头切块：re.split 返回交错序列 [前文, 表名, 表体, 表名, 表体, ...]（恒为奇数项）
    chunks = _re.split(r"^\[([^\]]+)\]\s*$", text, flags=_re.M)
    blocks: list[str] = []
    for i in range(1, len(chunks), 2):
        name, body = chunks[i], chunks[i + 1] if i + 1 < len(chunks) else ""
        cols = _re.findall(r"^ {2}(?!FK:)([\w]+)\s", body, _re.M)
        shown = ", ".join(cols[:max_cols]) + ("…" if len(cols) > max_cols else "")
        blocks.append(f"[{name}]({len(cols)}列: {shown})")
        if len(blocks) >= max_tables:
            break
    if blocks:
        total = (len(chunks) - 1) // 2
        tail = "" if total <= max_tables else f"…共{total}张表仅展示前{max_tables}"
        return f"system≈{len(text)}字符, {total}张表 " + " ".join(blocks) + tail
    cts = _re.findall(
        r"CREATE TABLE(?: IF NOT EXISTS)?\s+[`\"']?([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)?)",
        text, _re.I)
    if cts:
        return f"system≈{len(text)}字符, CREATE TABLE 风格: " + ", ".join(cts[:max_tables])
    return f"system≈{len(text)}字符（未识别到表结构，预览: {text[:60]!r}…）"


class _PowerAgentLLM(_PoolCompatibleMixin):
    """PowerAgent 业务平台 LLM 适配器。

    流程：AK/SK → /openapi/auth/v1/api-key/token 换 token → /openapi/engine/chat/v1/completions 推理。
    """

    class _FakeResponse:
        def __init__(self, content: str, tokens: int = 0):
            self.content = content
            self.response_metadata = {"token_usage": {"total_tokens": tokens, "prompt_tokens": tokens}}

    # ── Token 懒加载缓存（进程内共享）──
    _cached_token: str | None = None
    _token_expire_at: float = 0.0
    _token_lock: Any = None  # asyncio.Lock 实例

    @classmethod
    def _force_refresh_token(cls):
        """强制清除缓存 Token（用于鉴权失败时重新获取）。"""
        _PowerAgentLLM._cached_token = None
        _PowerAgentLLM._token_expire_at = 0.0

    @classmethod
    def _get_token_lock(cls):
        import asyncio
        if cls._token_lock is None:
            cls._token_lock = asyncio.Lock()
        return cls._token_lock

    def __init__(self, model: ModelConfig, temperature: float = 0.1, log_cb=None):
        self._model = model
        self._temperature = temperature
        self._client: Any = None
        self._log_cb = log_cb

    def set_task_context(self, task_id: str = "", task_name: str = "", username: str = "", tenant_id: str = "default"):
        self._ctx_task_id = task_id
        self._ctx_task_name = task_name
        self._ctx_username = username
        self._ctx_tenant_id = tenant_id

    def _plog(self, level: str, msg: str):
        """双写：控制台 + 任务 UI 日志。"""
        if level == "ERROR":
            logger.error(msg)
        elif level == "WARN":
            logger.warning(msg)
        else:
            logger.info(msg)
        if self._log_cb:
            try:
                self._log_cb(level, f"[PA] {msg}")
            except Exception:
                pass

    async def _get_token(self) -> str:
        """获取 PA Token（懒加载 + 提前 30 分钟刷新）。"""
        import asyncio as _asyncio

        _REFRESH_WINDOW = 30 * 60   # 提前 30 分钟刷新
        lock = _PowerAgentLLM._get_token_lock()

        async with lock:
            now = _t.time()
            if (_PowerAgentLLM._cached_token is not None
                    and now < _PowerAgentLLM._token_expire_at - _REFRESH_WINDOW):
                return _PowerAgentLLM._cached_token

            # 需要刷新 token（最多重试 2 次）
            url = f"{self._model.base_url}/openapi/auth/v1/api-key/token"
            req_body = {"ak": self._model.access_key, "sk": self._model.secret_key}
            last_err = None
            for attempt in range(3):
                try:
                    client = self._get_client()
                    resp = await client.post(url, json=req_body, headers={"Content-Type": "application/json"})
                    resp.raise_for_status()
                    data = resp.json()
                    token_data = data.get("data")
                    if not token_data or not token_data.get("token"):
                        raise ValueError("返回结构异常，缺少 data.token")
                    _PowerAgentLLM._cached_token = token_data["token"]
                    _PowerAgentLLM._token_expire_at = _t.time() + 24 * 3600
                    self._plog("INFO", f"Token已刷新 (attempt={attempt+1})")
                    return _PowerAgentLLM._cached_token
                except Exception as e:
                    last_err = e
                    self._plog("WARN", f"Token获取失败 (attempt={attempt+1}/3) [{type(e).__name__}]: {e}")
                    if attempt < 2:
                        await _asyncio.sleep(1.0 * (attempt + 1))
            self._plog("ERROR", f"Token获取最终失败: {last_err}")
            raise last_err

    def _get_client(self):
        import httpx
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=float(self._model.timeout))
        return self._client

    async def upload_file(self, chat_id: str, chatitem_id: str, filepath: str) -> str:
        """上传文件到 PA 平台，返回文件引用标识。"""
        import httpx
        token = await self._get_token()
        url = f"{self._model.base_url}/openapi/agentflow/chat/v1/file/upload"
        fp = Path(filepath)
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                with open(filepath, "rb") as f:
                    resp = await client.post(url,
                        data={"chatId": chat_id, "chatItemId": chatitem_id,
                              "agentId": self._model.agent_id, "source": "1"},
                        files={"file": (fp.name, f)},
                        headers={"token": token})
                # Token 失效时强制刷新（重试由外层 Layer 3 统一处理）
                if resp.status_code == 401:
                    self._plog("WARN", "文件上传 Token 失效，强制刷新")
                    _PowerAgentLLM._force_refresh_token()
                resp.raise_for_status()
                result = resp.json()
                ref = result.get("message", "") or result.get("data", "")
                self._plog("INFO", f"文件上传成功: {fp.name}")
                return ref
        except Exception as e:
            self._plog("ERROR", f"文件上传异常 [{type(e).__name__}]: {e}")
            raise

    async def ainvoke(self, messages, chat_id: str = "", chatitem_id: str = "") -> _FakeResponse:
        token = await self._get_token()
        cid = chat_id or str(_uuid.uuid4())
        ciid = chatitem_id or str(_uuid.uuid4())
        pa_messages = []
        sys_contents: list[str] = []
        for m in (messages or []):
            role = "system" if m.__class__.__name__ == "SystemMessage" else "user"
            pa_messages.append({"content": m.content, "role": role})
            if role == "system":
                sys_contents.append(m.content or "")
        user_content = messages[-1].content if messages else ""
        body = {
            "chatId": cid, "chatItemId": ciid,
            "appId": self._model.agent_id,
            "messages": pa_messages, "variables": {},
            "detail": False, "stream": False,
        }
        url = f"{self._model.base_url}/openapi/engine/chat/v1/completions"
        # 摘要同时打 user 与 system：system 里才是真正喂给模型的表结构 DDL，仅打 user 会让人误以为没带 schema
        _sys_summary = _summarize_schema_text("\n".join(sys_contents))
        self._plog("INFO",
            f"推理请求: agent={self._model.agent_id} messages={len(messages or [])} "
            f"prompt={user_content[:100]}... | {_sys_summary}")
        t0 = _t.time()
        try:
            resp = await self._get_client().post(url, json=body, headers={"Content-Type": "application/json", "token": token})
            elapsed = (_t.time() - t0) * 1000
            if resp.status_code == 401:
                self._plog("WARN", "Token 失效，强制刷新")
                _PowerAgentLLM._force_refresh_token()
            self._plog("INFO", f"推理响应: status={resp.status_code}")
            if resp.status_code >= 400:
                # 平台拒绝原因在响应正文里（如 418 业务拒绝），打出来便于定位
                self._plog("WARN", f"推理请求被平台拒绝: {resp.status_code} "
                                   f"| 正文: {resp.text[:300]} | 请求体约 {len(str(body))} 字符")
            resp.raise_for_status()
            data = resp.json()
            content = ""
            if "data" in data and isinstance(data["data"], dict):
                choices = data["data"].get("choices", [])
                if choices:
                    content = choices[0].get("message", {}).get("content", "")
            if not content:
                content = data.get("choices")[0]["message"]["content"] or data.get("content") or data.get("answer") or str(data)
            tokens = data.get("usage", {}).get("total_tokens", 0)
            response = _PowerAgentLLM._FakeResponse(content, tokens)
            self._record_cost(tokens, elapsed, "success")
            return response
        except Exception as e:
            elapsed = (_t.time() - t0) * 1000
            self._plog("ERROR", f"推理失败: {e}")
            self._record_cost(0, elapsed, "failed")
            raise

    def _record_cost(self, tokens: int, duration_ms: float, status: str):
        """记录 PA 调用成本（成功/失败均记录）。"""
        try:
            from ..cost.store import CostRecord, get_cost_store
            store = get_cost_store(getattr(self, "_ctx_tenant_id", "default"))
            model_id = (self._model.model_name or self._model.name or "").strip().lower()
            cost_model = store.get_model(model_id)
            if not cost_model or not cost_model.enabled:
                return
            if cost_model.pricing_mode == "request":
                cost_val = cost_model.request_price
            elif cost_model.pricing_mode in ("token", "token_media"):
                cost_val = (tokens / 1_000_000) * cost_model.input_price
            else:
                cost_val = 0
            if cost_val > 0 or status == "failed":
                store.add_record(CostRecord(
                    model_id=cost_model.identifier, model_name=cost_model.name,
                    task_id=getattr(self, "_ctx_task_id", "extraction"),
                    task_name=getattr(self, "_ctx_task_name", "extraction"),
                    username=getattr(self, "_ctx_username", ""),
                    input_tokens=tokens, output_tokens=0,
                    duration_ms=round(duration_ms, 1),
                    cost=round(cost_val, 6), currency=cost_model.currency,
                    status=status))
                self._plog("INFO", f"[成本] {cost_model.identifier} tokens={tokens} dur={duration_ms:.0f}ms cost={round(cost_val,6)} status={status}")
        except Exception:
            pass

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None
