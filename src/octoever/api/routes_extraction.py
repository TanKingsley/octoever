"""智能提取 API —— 任务管理 + 配置管理 + 模型管理 + 结果查询 + SSE 进度。"""

from __future__ import annotations

import asyncio
import json
import logging
import time as _time
from typing import AsyncGenerator

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from ..config import settings
from ..utils.audit_log import audit as _audit
from ..extraction.store import (
    ExtractionStore,
    ExtractionConfig,
    ModelConfig,
    ExtractionTask,
    FieldDef,
    get_extraction_store,
    _hash_id,
    _now,
)
from ..extraction.engine import ExtractionEngine, get_extraction_engine

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/extraction", tags=["extraction"])


# ── 权限检查 ──

def _require_role(request: Request, min_role: str = "analyst") -> None:
    role = request.scope.get("role", "")
    levels = {"admin": 100, "analyst": 60, "editor": 40, "viewer": 20}
    required = levels.get(min_role, 60)
    current = levels.get(role, 0)
    if current < required:
        raise HTTPException(status_code=403, detail=f"需 {min_role} 及以上权限")


_SENSITIVE_KEYS = {"api_key", "access_key", "secret_key", "sign_key", "password", "token", "webhook_url", "authorization"}

def _mask_sensitive(data: dict, request: Request) -> dict:
    """非 admin 用户脱敏敏感字段。"""
    role = request.scope.get("role", "")
    if role == "admin":
        return data
    masked = {}
    for k, v in data.items():
        if k in _SENSITIVE_KEYS and v and isinstance(v, str) and len(v) > 4:
            masked[k] = v[:4] + "****" + v[-2:]
        elif k == "config" and isinstance(v, dict):
            masked[k] = _mask_sensitive(v, request)
        else:
            masked[k] = v
    return masked

def _get_tenant(request: Request) -> str:
    return request.scope.get("tenant_id", "default")


def _log(request: Request, action: str, detail: str = "") -> None:
    try:
        user = request.scope.get("user", "unknown")
        ip = request.client.host if request.client else ""
        _audit(user, action, detail, ip)
    except Exception:
        pass


# ═══════════════════════════════════════════════════════════
# 提取配置 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/configs")
async def list_configs():
    store = get_extraction_store()
    return [{
        "id": c.id, "name": c.name, "mode": c.mode,
        "field_count": len(c.fields), "usage_count": c.usage_count,
        "enabled": c.enabled, "last_called_at": c.last_called_at,
        "rule_type": c.rule_type,
        "updated_at": c.updated_at, "created_at": c.created_at,
    } for c in store.list_configs()]


@router.get("/configs/{config_id}")
async def get_config(config_id: str):
    c = get_extraction_store().get_config(config_id)
    if not c:
        raise HTTPException(status_code=404, detail="配置不存在")
    return {
        "id": c.id, "name": c.name, "mode": c.mode,
        "fields": c.fields, "system_prompt": c.system_prompt,
        "user_prompt": c.user_prompt, "output_example": c.output_example,
        "rule_type": c.rule_type, "rule_mappings": c.rule_mappings,
        "usage_count": c.usage_count, "created_at": c.created_at,
        "updated_at": c.updated_at,
    }


@router.post("/configs")
async def create_config(request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    cfg = ExtractionConfig(
        name=body.get("name", ""),
        mode=body.get("mode", "public"),
        fields=body.get("fields", []),
        system_prompt=body.get("system_prompt", ""),
        user_prompt=body.get("user_prompt", ""),
        output_example=body.get("output_example", ""),
        rule_type=body.get("rule_type", "direct"),
        rule_mappings=body.get("rule_mappings", []),
    )
    if not cfg.name:
        raise HTTPException(status_code=400, detail="配置名称不能为空")
    result = get_extraction_store().create_config(cfg)
    logger.info(f"创建配置: name={cfg.name} id={result.id}")
    _log(request, "创建配置", cfg.name)
    return {"status": "ok", "id": result.id}


@router.put("/configs/{config_id}")
async def update_config(config_id: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    result = get_extraction_store().update_config(config_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="配置不存在")
    return {"status": "ok"}


@router.delete("/configs/{config_id}")
async def delete_config(config_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_extraction_store().delete_config(config_id)
    if not ok:
        raise HTTPException(status_code=404, detail="配置不存在")
    logger.info(f"删除配置: id={config_id}")
    _log(request, "删除配置", config_id)
    return {"status": "deleted"}


@router.post("/configs/{config_id}/toggle")
async def toggle_config(config_id: str, request: Request):
    _require_role(request, "analyst")
    store = get_extraction_store()
    cfg = store.get_config(config_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="配置不存在")
    store.update_config(config_id, {"enabled": not cfg.enabled})
    return {"status": "ok", "enabled": not cfg.enabled}


# ═══════════════════════════════════════════════════════════
# 模型配置 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/models")
async def list_models(request: Request):
    store = get_extraction_store()
    return [_mask_sensitive({
        "id": m.id, "name": m.name, "mode": m.mode,
        "base_url": m.base_url, "model_name": m.model_name,
        "api_key": getattr(m, "api_key", ""), "access_key": getattr(m, "access_key", ""),
        "secret_key": getattr(m, "secret_key", ""), "agent_id": getattr(m, "agent_id", ""),
        "app_id": getattr(m, "app_id", ""), "authorization": getattr(m, "authorization", ""),
        "dify_inputs": getattr(m, "dify_inputs", ""),
        "timeout": m.timeout,
        "last_test_ok": m.last_test_ok, "last_test_msg": m.last_test_msg,
        "today_call_count": m.today_call_count, "call_count_date": m.call_count_date,
        "created_at": m.created_at, "updated_at": m.updated_at,
    }, request) for m in store.list_models()]


@router.get("/models/{model_id}")
async def get_model(model_id: str, request: Request):
    m = get_extraction_store().get_model(model_id)
    if not m:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    return _mask_sensitive({
        "id": m.id, "name": m.name, "mode": m.mode,
        "base_url": m.base_url, "api_key": m.api_key,
        "model_name": m.model_name, "temperature": m.temperature,
        "max_tokens": m.max_tokens,
        "agent_id": m.agent_id, "task_id": m.task_id, "chat_id": m.chat_id,
        "access_key": m.access_key, "secret_key": m.secret_key,
        "app_id": m.app_id, "authorization": m.authorization,
        "dify_inputs": m.dify_inputs,
        "sign_method": m.sign_method, "callback_url": m.callback_url,
        "timeout": m.timeout, "created_at": m.created_at, "updated_at": m.updated_at,
    }, request)


@router.post("/models")
async def create_model(request: Request):
    _require_role(request, "analyst")
    import uuid as _uuid
    body = await request.json()
    mode = body.get("mode", "public")
    # PowerAgent / FastGPT: task_id / chat_id 自动生成 UUID
    _needs_uuid = mode in ("poweragent", "fastgpt")
    task_id = body.get("task_id") or (str(_uuid.uuid4()) if _needs_uuid else "")
    chat_id = body.get("chat_id") or (str(_uuid.uuid4()) if _needs_uuid else "")
    m = ModelConfig(
        name=body.get("name", ""),
        mode=mode,
        base_url=body.get("base_url", ""),
        api_key=body.get("api_key", ""),
        model_name=body.get("model_name", ""),
        temperature=float(body.get("temperature", 0.1)),
        max_tokens=int(body.get("max_tokens", 4096)),
        agent_id=body.get("agent_id", ""),
        task_id=task_id,
        chat_id=chat_id,
        access_key=body.get("access_key", ""),
        secret_key=body.get("secret_key", ""),
        sign_method=body.get("sign_method", "HMAC-SHA256"),
        callback_url=body.get("callback_url", ""),
        app_id=body.get("app_id", ""),
        authorization=body.get("authorization", ""),
        dify_inputs=body.get("dify_inputs", ""),
        timeout=int(body.get("timeout", 60)),
    )
    if not m.name:
        raise HTTPException(status_code=400, detail="模型名称不能为空")
    result = get_extraction_store().create_model(m)
    logger.info(f"创建模型: name={m.name} mode={m.mode} id={result.id}")
    _log(request, "创建模型", m.name)
    return {"status": "ok", "id": result.id}


@router.put("/models/{model_id}")
async def update_model(model_id: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    # 获取旧 model_name，用于同步成本模型
    old_model = get_extraction_store().get_model(model_id)
    old_name = (old_model.model_name if old_model else "").strip().lower()
    new_name = (body.get("model_name", "") or "").strip().lower()

    result = get_extraction_store().update_model(model_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="模型配置不存在")

    # 如果 model_name 变更了，同步更新成本管理中的模型标识
    if new_name and new_name != old_name:
        try:
            from ..cost.store import get_cost_store
            cost_store = get_cost_store()
            cost_model = cost_store.get_model(old_name)
            if cost_model:
                cost_store.update_model(old_name, {"identifier": new_name})
                # 同时重命名存储 key
                cost_model.identifier = new_name
                cost_store._models[new_name] = cost_store._models.pop(old_name)
                cost_store._save_models()
                logger.info(f"模型名称变更: {old_name} → {new_name}，成本模型已同步")
        except Exception as e:
            logger.warning(f"同步成本模型标识失败: {e}")

    return {"status": "ok"}


@router.delete("/models/{model_id}")
async def delete_model(model_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_extraction_store().delete_model(model_id)
    if not ok:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    logger.info(f"删除模型: id={model_id}")
    _log(request, "删除模型", model_id)
    return {"status": "deleted"}


@router.post("/models/_test_unsaved")
async def test_unsaved_model(request: Request):
    """测试未保存的模型配置——从表单直接传入参数。"""
    import time as _time
    body = await request.json()
    logger.info(f"模型测试(未保存)入参: {json.dumps({k: v for k, v in body.items() if k not in ('api_key','secret_key','access_key')}, ensure_ascii=False)}")
    try:
        from ..llm.langchain_agent import _build_llm
        from langchain_core.messages import HumanMessage
        from ..extraction.engine import _PowerAgentLLM

        mode = body.get("mode", "public")
        if mode == "poweragent":
            missing = [k for k in ["base_url","agent_id","access_key","secret_key"] if not str(body.get(k, "")).strip()]
            if missing:
                return {"status": "failed", "error": f"缺少必填项: {', '.join(missing)}"}
        elif mode == "dify":
            missing = [k for k in ["base_url","authorization"] if not str(body.get(k, "")).strip()]
            if missing:
                return {"status": "failed", "error": f"缺少必填项: {', '.join(missing)}"}
        elif mode == "fastgpt":
            missing = [k for k in ["base_url","app_id","authorization"] if not str(body.get(k, "")).strip()]
            if missing:
                return {"status": "failed", "error": f"缺少必填项: {', '.join(missing)}"}
            # FastGPT 请求日志：打印完整入参（auth 仅显示前 20 字符）
            _auth = body.get("authorization", "")
            logger.info(f"[FastGPT] 测试入参: base_url={body.get('base_url','')} app_id={body.get('app_id','')} "
                        f"authorization={_auth[:20] + ('...' if len(_auth) > 20 else '')} timeout={timeout}")
        logger.info(f"模型测试(未保存): mode={mode}, base_url={body.get('base_url','')}, model={body.get('model_name','')}")
        model_name = body.get("model_name", "deepseek-chat")
        temperature = float(body.get("temperature", 0.1))
        timeout = int(body.get("timeout", 60))

        if mode == "poweragent" and body.get("base_url"):
            from ..extraction.store import ModelConfig
            m = ModelConfig(**{k: body.get(k, "") for k in ["base_url","access_key","secret_key","agent_id","task_id","sign_method"]})
            m.timeout = timeout
            llm = _PowerAgentLLM(m, temperature)
        elif mode == "dify" and body.get("base_url"):
            # Dify: Workflow API
            import uuid as _uuid, httpx, json as _json
            t0_test = _time.perf_counter()
            try:
                _inputs = {}
                try:
                    _inputs = _json.loads(body.get("dify_inputs", "{}") or "{}")
                except Exception:
                    _inputs = {"input_content": "你好"}
                # 将 {{content}} 替换为测试文本
                for _k, _v in _inputs.items():
                    if isinstance(_v, str) and "{{content}}" in _v:
                        _inputs[_k] = _v.replace("{{content}}", "你好")
                payload = {"inputs": _inputs, "response_mode": "blocking", "user": "test-user"}
                headers = {"Authorization": body.get("authorization", ""), "Content-Type": "application/json"}
                _auth_masked = headers["Authorization"][:20] + '...' if len(headers["Authorization"]) > 20 else headers["Authorization"]
                logger.info(f"[Dify] 发送请求: url={body['base_url']} auth={_auth_masked} inputs={_json.dumps(_inputs, ensure_ascii=False)}")
                resp = httpx.post(body["base_url"], json=payload, headers=headers, timeout=float(timeout))
                logger.info(f"[Dify] 响应: status={resp.status_code}")
                if resp.status_code >= 400:
                    raw = resp.content
                    try:
                        err_body = raw.decode('utf-8', errors='replace')[:500]
                    except Exception:
                        err_body = str(raw)[:500]
                    raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
                data = resp.json()
                elapsed = round((_time.perf_counter() - t0_test) * 1000, 1)
                # Dify blocking 返回: {"data": {"outputs": {...}, ...}}
                outputs = data.get("data", {}).get("outputs", {})
                content = _json.dumps(outputs, ensure_ascii=False) if outputs else str(data)[:200]
                logger.info(f"Dify 测试成功: elapsed={elapsed}ms")
                return {"status": "success", "message": "连接正常", "duration_ms": elapsed, "token_usage": 0, "response_preview": content[:100]}
            except Exception as e:
                err_msg = str(e)
                logger.warning(f"Dify 测试失败: {err_msg[:300]}")
                return {"status": "failed", "error": err_msg[:300]}
        elif mode == "fastgpt" and body.get("base_url"):
            # FastGPT: 非 OpenAI 兼容协议，需要专用请求格式
            import uuid as _uuid, httpx
            t0_test = _time.perf_counter()
            try:
                payload = {
                    "chatId": str(_uuid.uuid4()),
                    "stream": False,
                    "detail": False,
                    "responseChatItemId": str(_uuid.uuid4()),
                    "appId": body.get("app_id", ""),
                    "variables": {},
                    "messages": [{"role": "user", "content": "你好"}],
                }
                # 清洗 Authorization：仅保留 ASCII 可打印字符
                _raw_auth = body.get("authorization", "")
                _auth = _raw_auth.encode('ascii', errors='ignore').decode('ascii').strip()
                if _auth != _raw_auth:
                    logger.warning(f"[FastGPT] Authorization 含非 ASCII 字符，已自动清洗")
                headers = {"Authorization": _auth, "Content-Type": "application/json"}
                _auth_masked = _auth[:20] + '...' if len(_auth) > 20 else _auth
                logger.info(f"[FastGPT] 发送请求: url={body['base_url']} appId={payload['appId']} auth={_auth_masked}")
                resp = httpx.post(body["base_url"], json=payload, headers=headers, timeout=float(timeout))
                logger.info(f"[FastGPT] 响应: status={resp.status_code} content_type={resp.headers.get('content-type','')}")
                if resp.status_code >= 400:
                    # 安全解码响应体，避免 ASCII 编码错误
                    raw = resp.content
                    try:
                        err_body = raw.decode('utf-8', errors='replace')[:500]
                    except Exception:
                        err_body = str(raw)[:500]
                    raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
                data = resp.json()
                elapsed = round((_time.perf_counter() - t0_test) * 1000, 1)
                content = ""
                choices = data.get("choices", [])
                if choices:
                    content = choices[0].get("message", {}).get("content", "")
                tokens = data.get("usage", {}).get("total_tokens", 0)
                logger.info(f"FastGPT 测试成功: elapsed={elapsed}ms tokens={tokens}")
                return {"status": "success", "message": "连接正常", "duration_ms": elapsed, "token_usage": tokens, "response_preview": (content or "")[:100]}
            except Exception as e:
                err_msg = str(e)
                logger.warning(f"FastGPT 测试失败: {err_msg[:300]}")
                return {"status": "failed", "error": err_msg[:300]}
        elif mode == "anthropic":
            from langchain_anthropic import ChatAnthropic
            import httpx
            kwargs = dict(model=model_name, temperature=temperature, api_key=body.get("api_key", ""))
            if body.get("base_url"):
                kwargs["base_url"] = body["base_url"]
            kwargs["http_client"] = httpx.Client(trust_env=False, timeout=float(timeout))
            from ..cost.store import wrap_llm
            llm = wrap_llm(ChatAnthropic(**kwargs), label="test-model")
        elif body.get("base_url"):
            orig_base, orig_key = settings.openai_base_url, settings.openai_api_key
            try:
                settings.openai_base_url = body.get("base_url", "")
                settings.openai_api_key = body.get("api_key", "") or orig_key
                llm = _build_llm(model=model_name, temperature=temperature, cost_label="test-model")
            finally:
                settings.openai_base_url = orig_base
                settings.openai_api_key = orig_key
        else:
            llm = _build_llm(model=model_name, temperature=temperature, cost_label="test-model")

        t0 = _time.perf_counter()
        response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content="你好")]), timeout=timeout)
        elapsed = round((_time.perf_counter() - t0) * 1000, 1)
        content = response.content if hasattr(response, "content") else str(response)

        tokens = 0
        if hasattr(response, "response_metadata"):
            tokens = response.response_metadata.get("token_usage", {}).get("total_tokens", 0)

        logger.info(f"模型测试成功: mode={mode} elapsed={elapsed}ms tokens={tokens}")
        return {"status": "success", "message": "连接正常", "duration_ms": elapsed, "token_usage": tokens, "response_preview": (content or "")[:100]}
    except asyncio.TimeoutError:
        logger.warning(f"模型测试超时: mode={mode} timeout={timeout}s")
        return {"status": "failed", "error": f"连接超时（>{timeout}s），请检查 Base URL 是否正确"}
    except Exception as e:
        err = str(e)
        logger.warning(f"模型测试失败: mode={mode} error={err[:200]}")
        if "JSON" in err or "Unexpected token" in err:
            err = "API 返回了非预期格式（可能是 Base URL 填错或厂商返回了错误页面），请检查地址和 Key"
        return {"status": "failed", "error": err[:300]}


@router.post("/models/{model_id}/test")
async def test_model(model_id: str):
    """测试模型连接——发送简单 ping，仅验证连通性和认证。"""
    import time as _time
    m = get_extraction_store().get_model(model_id)
    if not m:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    try:
        from ..llm.langchain_agent import _build_llm
        from langchain_core.messages import HumanMessage
        model_name = m.model_name if m.model_name else "deepseek-chat"
        temperature = m.temperature if m.temperature is not None else 0.1

        if m.mode == "poweragent":
            missing = [k for k in ["base_url","agent_id","access_key","secret_key"] if not str(getattr(m, k, "")).strip()]
            if missing:
                return {"status": "failed", "error": f"缺少必填项: {', '.join(missing)}"}
        elif m.mode == "dify":
            missing = [k for k in ["base_url","authorization"] if not str(getattr(m, k, "")).strip()]
            if missing:
                return {"status": "failed", "error": f"缺少必填项: {', '.join(missing)}"}
        elif m.mode == "fastgpt":
            missing = [k for k in ["base_url","app_id","authorization"] if not str(getattr(m, k, "")).strip()]
            if missing:
                return {"status": "failed", "error": f"缺少必填项: {', '.join(missing)}"}

        logger.info(f"模型测试: id={model_id} name={m.name} mode={m.mode} base_url={m.base_url} model={model_name}")

        if m.mode == "poweragent" and m.base_url:
            from ..extraction.engine import _PowerAgentLLM
            llm = _PowerAgentLLM(m, temperature)
        elif m.mode == "dify" and m.base_url:
            # Dify: Workflow API
            import uuid as _uuid, httpx, json as _json
            t0_test = _time.perf_counter()
            try:
                _inputs = {}
                try:
                    _inputs = _json.loads(m.dify_inputs or "{}")
                except Exception:
                    _inputs = {"input_content": "你好"}
                for _k, _v in _inputs.items():
                    if isinstance(_v, str) and "{{content}}" in _v:
                        _inputs[_k] = _v.replace("{{content}}", "你好")
                payload = {"inputs": _inputs, "response_mode": "blocking", "user": "test-user"}
                headers = {"Authorization": m.authorization, "Content-Type": "application/json"}
                resp = httpx.post(m.base_url, json=payload, headers=headers, timeout=float(m.timeout or 60))
                if resp.status_code >= 400:
                    raw = resp.content
                    try:
                        err_body = raw.decode('utf-8', errors='replace')[:500]
                    except Exception:
                        err_body = str(raw)[:500]
                    raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
                data = resp.json()
                elapsed = round((_time.perf_counter() - t0_test) * 1000, 1)
                outputs = data.get("data", {}).get("outputs", {})
                content = _json.dumps(outputs, ensure_ascii=False) if outputs else str(data)[:200]
                logger.info(f"Dify 测试成功: elapsed={elapsed}ms")
                return {"status": "success", "message": "连接正常", "duration_ms": elapsed, "token_usage": 0, "response_preview": content[:100]}
            except Exception as e:
                err_msg = str(e)
                logger.warning(f"Dify 测试失败: {err_msg[:300]}")
                return {"status": "failed", "error": err_msg[:300]}
        elif m.mode == "fastgpt" and m.base_url:
            # FastGPT: 非 OpenAI 兼容协议，需要专用请求格式
            import uuid as _uuid, httpx
            t0_test = _time.perf_counter()
            try:
                payload = {
                    "chatId": str(_uuid.uuid4()),
                    "stream": False,
                    "detail": False,
                    "responseChatItemId": str(_uuid.uuid4()),
                    "appId": m.app_id,
                    "variables": {},
                    "messages": [{"role": "user", "content": "你好"}],
                }
                headers = {
                    "Authorization": m.authorization,
                    "Content-Type": "application/json",
                }
                resp = httpx.post(m.base_url, json=payload, headers=headers, timeout=float(m.timeout or 60))
                if resp.status_code >= 400:
                    raw = resp.content
                    try:
                        err_body = raw.decode('utf-8', errors='replace')[:500]
                    except Exception:
                        err_body = str(raw)[:500]
                    raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
                data = resp.json()
                elapsed = round((_time.perf_counter() - t0_test) * 1000, 1)
                content = ""
                choices = data.get("choices", [])
                if choices:
                    content = choices[0].get("message", {}).get("content", "")
                tokens = data.get("usage", {}).get("total_tokens", 0)
                logger.info(f"FastGPT 测试成功: elapsed={elapsed}ms tokens={tokens}")
                return {"status": "success", "message": "连接正常", "duration_ms": elapsed, "token_usage": tokens, "response_preview": (content or "")[:100]}
            except Exception as e:
                err_msg = str(e)
                logger.warning(f"FastGPT 测试失败: {err_msg[:300]}")
                return {"status": "failed", "error": err_msg[:300]}
        elif m.mode == "anthropic":
            from langchain_anthropic import ChatAnthropic
            import httpx
            kwargs = dict(model=model_name, temperature=temperature, api_key=m.api_key)
            if m.base_url:
                kwargs["base_url"] = m.base_url
            kwargs["http_client"] = httpx.Client(trust_env=False, timeout=float(m.timeout or 60))
            from ..cost.store import wrap_llm
            llm = wrap_llm(ChatAnthropic(**kwargs), label="test-model")
        elif m.base_url:
            # 自定义公网模型：临时替换 settings 字段
            orig_base, orig_key = settings.openai_base_url, settings.openai_api_key
            try:
                settings.openai_base_url = m.base_url
                settings.openai_api_key = m.api_key or orig_key
                llm = _build_llm(model=model_name, temperature=temperature, cost_label="test-model")
            finally:
                settings.openai_base_url = orig_base
                settings.openai_api_key = orig_key
        else:
            llm = _build_llm(model=model_name, temperature=temperature, cost_label="test-model")

        t0 = _time.perf_counter()
        timeout_s = m.timeout if m.timeout else 60
        response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content="你好")]), timeout=timeout_s)
        elapsed = round((_time.perf_counter() - t0) * 1000, 1)
        content = response.content if hasattr(response, "content") else str(response)

        tokens = 0
        if hasattr(response, "response_metadata"):
            tokens = response.response_metadata.get("token_usage", {}).get("total_tokens", 0)

        # 持久化测试结果
        get_extraction_store().update_model(model_id, {"last_test_ok": True, "last_test_msg": f"{elapsed}ms"})
        get_extraction_store().increment_model_call_count(model_id)
        logger.info(f"模型测试成功: id={model_id} elapsed={elapsed}ms tokens={tokens}")

        return {
            "status": "success",
            "message": "连接正常",
            "duration_ms": elapsed,
            "token_usage": tokens,
            "response_preview": (content or "")[:100],
        }
    except Exception as e:
        err = str(e)
        logger.warning(f"模型测试失败: id={model_id} error={err[:200]}")
        if "JSON" in err or "Unexpected token" in err:
            err = "API 返回了非预期格式（可能 Base URL 填错或厂商返回错误），请检查地址和 Key"
        get_extraction_store().update_model(model_id, {"last_test_ok": False, "last_test_msg": err[:100]})
        return {"status": "failed", "error": err[:300]}


@router.post("/dag/summarize")
async def dag_summarize(request: Request):
    """AI 分析 DAG 链路，生成自然语言描述。"""
    import time as _time
    body = await request.json()
    nodes = body.get("nodes", [])
    edges = body.get("edges", [])
    if not nodes:
        return {"status": "failed", "error": "无节点数据"}

    # 构建 prompt
    node_labels = {
        "start": "数据起始（唯一入口，读取数据源）",
        "task": "LLM提取（调用模型做结构化提取）",
        "retry": "失败重试（仅重跑上游失败的项）",
        "condition": "条件分流（按置信度/状态路由True/False分支）",
        "vote": "模型投票（多路并行结果择优）",
        "merge": "分支合并（多分支数据汇聚去重）",
        "end": "数据落库（最终结果持久化）",
    }
    node_lines = []
    for n in nodes:
        t = n.get("type", "?")
        label = node_labels.get(t, t)
        extras = []
        if t in ("task", "retry"):
            if n.get("config_id"): extras.append(f"提取配置={n['config_id'][:12]}")
            else: extras.append("使用任务默认配置")
            if n.get("model_id"): extras.append(f"指定模型={n['model_id'][:12]}")
        if t == "condition":
            extras.append(f"字段={n.get('cond_field','confidence')} {n.get('cond_op','<')} {n.get('cond_value','80')}")
        if t == "vote":
            extras.append(f"策略={n.get('vote_strategy','highest_confidence')}")
        if t == "merge":
            extras.append(f"策略={n.get('merge_strategy','union')}")
        extra = " · ".join(extras) if extras else ""
        node_lines.append(f"- {t}: {label} {('['+extra+']') if extra else ''}")
    edge_lines = []
    for e in (edges or []):
        port = e.get("port", "")
        label = ""
        if port == "true": label = " (True分支)"
        elif port == "false": label = " (False分支)"
        edge_lines.append(f"  {e.get('from','')[:8]} → {e.get('to','')[:8]}{label}")

    prompt = f"""你是 DAG 流水线分析专家。以下是七种节点定义：
- 数据起始(start)：唯一入口，读取任务数据源
- LLM提取(task)：调用模型提取结构化字段
- 失败重试(retry)：仅重跑上游失败项
- 条件分流(condition)：按规则分流 True/False 两路
- 模型投票(vote)：多路并行结果择优
- 分支合并(merge)：多分支汇聚去重
- 数据落库(end)：结果持久化

用户 DAG（{len(nodes)}节点 {len(edges)}连线）：
{chr(10).join(node_lines)}

连线：
{chr(10).join(edge_lines) if edge_lines else '  无连线'}

请分析并输出（简洁，禁止客套话，直接说事）：

1. 流程概述：一句话说清链路从哪开始、经哪些节点、到哪结束
2. 关键配置：有自定义配置的节点标注出来，说明自定义了什么
3. 问题诊断（无问题则跳过）：
   - 未连接端口的节点
   - Condition 未同时连 True/False
   - 无 End 节点
   - 孤立节点
   - 任务节点未指定提取配置
4. 优化建议（无则跳过）：如冗余步骤、可合并节点、建议加 vote/merge 等

直接输出，禁止「好的」、「以下是分析」等开头语："""

    try:
        from ..llm.langchain_agent import _build_llm
        from langchain_core.messages import HumanMessage
        from ..config import settings

        logger.info(f"DAG总结请求: nodes={len(nodes)} edges={len(edges)} prompt_len={len(prompt)} model={settings.light_model}")
        llm = _build_llm(model=settings.light_model, temperature=0.3, cost_label="dag-summary")
        t0 = _time.perf_counter()
        response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content=prompt)]), timeout=90)
        elapsed = round((_time.perf_counter() - t0) * 1000, 1)
        content = response.content if hasattr(response, "content") else str(response)
        logger.info(f"DAG总结成功: {elapsed}ms tokens={getattr(response,'response_metadata',{})} preview={content[:80]}")
        return {"status": "success", "summary": content.strip(), "duration_ms": elapsed}
    except Exception as e:
        logger.warning(f"DAG总结失败: {type(e).__name__}: {e}", exc_info=True)
        return {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}"}


# ═══════════════════════════════════════════════════════════
# 任务管理
# ═══════════════════════════════════════════════════════════

@router.get("/tasks")
async def list_tasks(
    request: Request,
    status: str = Query("", description="状态筛选"),
    type: str = Query("", description="类型筛选: once/hourly/daily/weekly/cron/chain"),
    search: str = Query("", description="搜索任务名称"),
    source: str = Query("", description="数据源筛选: db_field/file_upload/server_dir"),
    config_id: str = Query("", description="按提取配置ID筛选"),
    days: int = Query(7, description="最近N天"),
    offset: int = Query(0), limit: int = Query(50),
):
    store = get_extraction_store()
    all_tasks = store.list_tasks(
        status=status, task_type=type, search=search, config_id=config_id,
        days=days, offset=0, limit=0,
    )
    if source:
        all_tasks = [t for t in all_tasks if t.source.get("type", "") == source]
    if type == "chain":
        all_tasks = [t for t in all_tasks if t.exec_settings.get("policy_id")]
    total = len(all_tasks)
    tasks = all_tasks[offset:offset + limit] if limit > 0 else all_tasks
    from ..extraction.scheduler import get_extraction_scheduler
    sched = get_extraction_scheduler()
    return {"tasks": [{
        "id": t.id, "name": t.name, "config_id": t.config_id,
        "model_id": t.model_id, "source": t.source,
        "status": t.status, "total_count": t.total_count,
        "success_count": t.success_count, "failed_count": t.failed_count,
        "pending_count": t.pending_count, "progress_pct": t.progress_pct,
        "started_at": t.started_at, "finished_at": t.finished_at,
        "total_duration_ms": t.total_duration_ms,
        "avg_duration_ms": t.avg_duration_ms,
        "schedule_type": t.exec_settings.get("schedule_type", "once"),
        "schedule_next": t.exec_settings.get("schedule_next") or sched.calc_next_run(t),
        "error": t.error,
        "failure_items": t.failure_items[:10] if t.failure_items else [],
        "exec_settings": t.exec_settings,
        "saved_count": sum(1 for r in store.get_results(t.id, limit=99999) if r.get("saved_to_db")),
        "created_at": t.created_at, "created_by": t.created_by,
        "actual_concurrency": t.actual_concurrency,
    } for t in tasks], "total": total}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str):
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "id": t.id, "name": t.name, "config_id": t.config_id,
        "model_id": t.model_id, "source": t.source,
        "exec_settings": t.exec_settings,
        "status": t.status, "total_count": t.total_count,
        "success_count": t.success_count, "failed_count": t.failed_count,
        "pending_count": t.pending_count, "progress_pct": t.progress_pct,
        "started_at": t.started_at, "finished_at": t.finished_at,
        "total_duration_ms": t.total_duration_ms,
        "avg_duration_ms": t.avg_duration_ms, "model_avg_ms": t.model_avg_ms,
        "error": t.error,
        "cursor": t.cursor,
        "logs": t.logs,
        "failure_items": t.failure_items,
        "schedule_history": t.schedule_history,
        "created_at": t.created_at, "created_by": t.created_by,
        "actual_concurrency": t.actual_concurrency,
    }


@router.post("/tasks")
async def create_task(request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    task = ExtractionTask(
        name=body.get("name", ""),
        config_id=body.get("config_id", ""),
        model_id=body.get("model_id", ""),
        source=body.get("source", {}),
        exec_settings=body.get("exec_settings", {}),
        created_by=request.scope.get("username", ""),
    )
    if not task.name:
        raise HTTPException(status_code=400, detail="任务名称不能为空")

    t = get_extraction_store().create_task(task)

    # 快速估算数据源条目数（不加载全部数据）
    try:
        engine = get_extraction_engine()
        estimated = await engine._count_source(t)
        logger.info(f"任务创建: 预估条目数={estimated} source={t.source.get('type')}")
        if estimated > 0:
            t.total_count = estimated
            t.pending_count = estimated
            get_extraction_store().update_task(t.id, {"total_count": estimated, "pending_count": estimated})
    except Exception as e:
        logger.warning(f"预估条目数失败: {e}")

    # 定时任务不立即执行，待调度器触发
    schedule_type = task.exec_settings.get("schedule_type", "once")
    if schedule_type == "once" or not schedule_type:
        if task.exec_settings.get("call_mode", "async") == "sync":
            await engine.run_task(t.id)
        else:
            asyncio.create_task(engine.run_task(t.id))

    logger.info(f"创建任务: name={body.get('name','')} id={t.id}"); _log(request, "创建任务", body.get("name", "")); return {"status": "ok", "id": t.id}

@router.delete("/tasks/{task_id}")
async def delete_task(task_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_extraction_store().delete_task(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="任务不存在")
    _log(request, "删除任务", task_id)
    return {"status": "deleted"}


@router.put("/tasks/{task_id}")
async def update_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    body = await request.json()
    result = get_extraction_store().update_task(task_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"status": "ok"}


@router.post("/tasks/{task_id}/pause")
async def pause_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine().pause_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法暂停（任务可能不在运行中）")
    logger.info(f"暂停任务: id={task_id}"); _log(request, "暂停任务", task_id); return {"status": "paused"}


@router.post("/tasks/{task_id}/resume")
async def resume_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine().resume_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法继续（任务已完成或已取消则无法恢复）")
    logger.info(f"继续任务: id={task_id}"); _log(request, "继续任务", task_id); return {"status": "resumed"}


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request):
    _require_role(request, "analyst")
    ok = await get_extraction_engine().cancel_task(task_id)
    if not ok:
        raise HTTPException(status_code=400, detail="无法取消")
    logger.info(f"取消任务: id={task_id}"); _log(request, "取消任务", task_id); return {"status": "cancelled"}


@router.post("/tasks/{task_id}/retry")
async def retry_task(task_id: str, request: Request):
    """重试任务中的失败项。"""
    _require_role(request, "analyst")
    count = await get_extraction_engine().retry_failed(task_id)
    return {"status": "ok", "retried": count}


# ═══════════════════════════════════════════════════════════
# 定时调度管理
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/schedule/toggle")
async def toggle_schedule(task_id: str, request: Request):
    """启用/暂停定时调度。"""
    _require_role(request, "analyst")
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    exec_s = t.exec_settings or {}
    current = exec_s.get("schedule_enabled", True)
    exec_s["schedule_enabled"] = not current
    get_extraction_store().update_task(task_id, {"exec_settings": exec_s})
    return {"status": "ok", "schedule_enabled": not current}


@router.get("/tasks/{task_id}/schedule/next")
async def get_next_run(task_id: str):
    """获取定时任务的下次执行时间。"""
    from ..extraction.scheduler import get_extraction_scheduler
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    scheduler = get_extraction_scheduler()
    next_run = scheduler.calc_next_run(t)
    return {"task_id": task_id, "next_run": next_run}


@router.post("/tasks/_validate_dir")
async def validate_dir(request: Request):
    """校验服务器目录路径。"""
    body = await request.json()
    dir_path = body.get("dir_path", "").strip()
    pattern = body.get("file_pattern", "*")
    recursive = body.get("recursive", False)
    if not dir_path:
        return {"valid": False, "error": "路径为空"}
    from pathlib import Path
    p = Path(dir_path)
    if not p.exists():
        return {"valid": False, "error": "目录不存在"}
    if not p.is_dir():
        return {"valid": False, "error": "不是目录"}
    files = list(p.rglob(pattern)) if recursive else list(p.glob(pattern))
    files = [f for f in files if f.is_file()][:100]
    return {"valid": True, "file_count": len(files), "sample": [str(f.relative_to(p))[:80] for f in files[:10]]}


@router.get("/stats/overview")
async def extraction_stats(request: Request):
    """全局统计概览。"""
    store = get_extraction_store()
    tasks = store.list_tasks(limit=0)
    total = len(tasks)
    success = sum(1 for t in tasks if t.status == "completed")
    failed = sum(1 for t in tasks if t.status == "failed")
    running = sum(1 for t in tasks if t.status == "running")
    scheduled = sum(1 for t in tasks if t.exec_settings.get("schedule_type", "once") != "once")
    today = sum(1 for t in tasks if t.created_at >= _now()[:10])
    total_processed = sum(t.success_count + t.failed_count for t in tasks)
    today_processed = sum(t.success_count + t.failed_count for t in tasks if (t.started_at and t.started_at >= _now()[:10]) or t.created_at >= _now()[:10])
    return {
        "total": total, "success": success, "failed": failed,
        "running": running, "scheduled": scheduled, "today": today,
        "total_processed": total_processed,
        "today_processed": today_processed,
    }


@router.post("/tasks/_validate_cron")
async def validate_cron(request: Request):
    """验证 cron 表达式并返回下次执行时间。"""
    from ..extraction.scheduler import _cron_match, _next_cron
    import time as _time
    body = await request.json()
    cron = body.get("cron", "").strip()
    if not cron:
        return {"valid": False, "error": "cron 表达式为空"}
    try:
        now_ts = _time.time()
        # 验证语法：尝试匹配当前分钟
        now = _time.localtime(now_ts)
        valid = True  # _cron_match 不会抛异常
        next_run = _next_cron(cron, now_ts)
        if not next_run:
            return {"valid": False, "error": "无法计算下次执行时间，请检查表达式"}
        return {"valid": True, "next_run": next_run}
    except Exception as e:
        return {"valid": False, "error": str(e)[:200]}


@router.get("/schedules")
async def list_scheduled_tasks():
    """列出所有定时任务及其状态。"""
    from ..extraction.scheduler import get_extraction_scheduler
    store = get_extraction_store()
    tasks = store.list_tasks(limit=9999)
    scheduler = get_extraction_scheduler()
    scheduled = []
    for t in tasks:
        exec_s = t.exec_settings or {}
        if exec_s.get("schedule_type", "once") != "once":
            scheduled.append({
                "id": t.id, "name": t.name,
                "schedule_type": exec_s.get("schedule_type"),
                "schedule_enabled": exec_s.get("schedule_enabled", True),
                "next_run": scheduler.calc_next_run(t),
                "status": t.status,
                "history": t.schedule_history[-10:] if t.schedule_history else [],
                "created_at": t.created_at,
            })
    return scheduled


# ═══════════════════════════════════════════════════════════
# 结果查询
# ═══════════════════════════════════════════════════════════

@router.get("/tasks/{task_id}/results")
async def list_results(
    task_id: str,
    status: str = Query(""),
    offset: int = Query(0), limit: int = Query(50),
):
    store = get_extraction_store()
    results = store.get_results(
        task_id, status=status, offset=offset, limit=limit,
    )
    all_results = store.get_results(task_id, status=status, limit=999999)
    total = len(all_results)
    return {"results": results, "total": total}


@router.get("/tasks/{task_id}/results/{result_id}")
async def get_result(task_id: str, result_id: str):
    r = get_extraction_store().get_result(task_id, result_id)
    if not r:
        raise HTTPException(status_code=404, detail="结果不存在")
    return r


@router.post("/tasks/{task_id}/results/{result_id}")
async def update_result(task_id: str, result_id: str, request: Request):
    """手动修正单条结果。"""
    _require_role(request, "analyst")
    body = await request.json()
    ok = get_extraction_store().update_result(task_id, result_id, body)
    if not ok:
        raise HTTPException(status_code=404, detail="结果不存在")
    _log(request, "编辑结果", f"任务{task_id} 结果#{result_id}")
    return {"status": "ok"}


@router.post("/tasks/{task_id}/save")
async def save_results_to_db(task_id: str, request: Request):
    """将指定结果写入数据库（批量）。"""
    _require_role(request, "analyst")
    body = await request.json()
    result_ids = body.get("result_ids", [])
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not result_ids:
        raise HTTPException(status_code=400, detail="请选择要落库的结果")
    # 检查选中的结果状态
    store = get_extraction_store()
    all_results = store.get_results(task_id, limit=99999)
    selected = [r for r in all_results if r.get("id") in result_ids]
    if not selected:
        raise HTTPException(status_code=400, detail="未找到选中结果，可能已被删除")
    already = [r for r in selected if r.get("saved_to_db")]
    failed_items = [r for r in selected if r.get("status") == "failed"]
    pending = [r for r in selected if r.get("status") == "pending_review"]
    unsaved = [r for r in selected if not r.get("saved_to_db") and r.get("status") == "success"]
    if not unsaved:
        reasons = []
        if already: reasons.append(f"{len(already)} 条已落库")
        if failed_items: reasons.append(f"{len(failed_items)} 条提取失败")
        if pending: reasons.append(f"{len(pending)} 条待确认")
        return {"status": "ok", "saved": 0, "failed": len(selected), "detail": "、".join(reasons) if reasons else "无可落库条目"}
    # 仅落库未保存的成功条目
    from ..extraction.engine import get_extraction_engine
    engine = get_extraction_engine()
    try:
        saved = await engine._save_results_to_db(t, [r.get("id") for r in unsaved])
        failed = len(unsaved) - saved
        exec_s = t.exec_settings or {}
        table = exec_s.get("target_table", "") or f"extract_result_{__import__('time').strftime('%Y%m%d')}"
        _log(request, "落库", f"任务{task_id}: 成功{saved}条 失败{failed}条"); return {"status": "ok", "saved": saved, "failed": failed, "table": table}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)[:300])


@router.get("/tasks/{task_id}/stats")
async def result_stats(task_id: str):
    return get_extraction_store().get_result_stats(task_id)


# ═══════════════════════════════════════════════════════════
# 结果导出
# ═══════════════════════════════════════════════════════════

@router.post("/tasks/{task_id}/export")
async def export_results(task_id: str, request: Request):
    """导出结果（Excel/CSV/JSON/JSONLines）。"""
    body = await request.json()
    fmt = body.get("format", "json")

    results = get_extraction_store().get_results(task_id, limit=99999)
    task = get_extraction_store().get_task(task_id)

    if fmt == "json":
        return {"task_name": task.name if task else "", "count": len(results), "results": results}

    elif fmt == "jsonl":
        lines = "\n".join(json.dumps(r, ensure_ascii=False) for r in results)
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(lines, media_type="application/x-ndjson",
                                 headers={"Content-Disposition": f"attachment; filename={task_id}.jsonl"})

    elif fmt == "csv":
        if not results:
            return {"error": "无数据可导出"}
        # 收集所有字段名
        all_keys = set()
        for r in results:
            extracted = r.get("extracted", {})
            all_keys.update(extracted.keys())
        keys = sorted(all_keys)

        import io, csv
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["index", "source_ref"] + keys + ["status", "error"])
        for r in results:
            extracted = r.get("extracted", {})
            row = [r.get("index", ""), r.get("source_ref", "")]
            row += [extracted.get(k, "") for k in keys]
            row += [r.get("status", ""), r.get("error", "")]
            writer.writerow(row)

        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(output.getvalue(), media_type="text/csv",
                                 headers={"Content-Disposition": f"attachment; filename={task_id}.csv"})

    elif fmt == "xlsx":
        if not results:
            return {"error": "无数据可导出"}
        try:
            import openpyxl
            from io import BytesIO
        except ImportError:
            raise HTTPException(status_code=500, detail="需安装 openpyxl: pip install openpyxl")

        # 收集所有字段名
        all_keys = set()
        for r in results:
            extracted = r.get("extracted", {})
            all_keys.update(extracted.keys())
        keys = sorted(all_keys)

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "提取结果"
        ws.append(["序号", "数据源"] + keys + ["状态", "错误信息"])

        for r in results:
            extracted = r.get("extracted", {})
            row = [r.get("index", ""), r.get("source_ref", "")]
            row += [extracted.get(k, "") for k in keys]
            row += [r.get("status", ""), r.get("error", "")]
            ws.append(row)

        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        from fastapi.responses import Response
        return Response(buf.getvalue(),
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={task_id}.xlsx"})

    raise HTTPException(status_code=400, detail=f"不支持的导出格式: {fmt}")


# ═══════════════════════════════════════════════════════════
# SSE 实时进度
# ═══════════════════════════════════════════════════════════

@router.get("/tasks/{task_id}/progress")
async def task_progress_stream(task_id: str, request: Request):
    """SSE 实时推送任务执行进度。"""
    async def event_stream() -> AsyncGenerator[str, None]:
        queue: asyncio.Queue[dict] = asyncio.Queue()

        def _on_event(data: dict) -> None:
            try:
                queue.put_nowait(data)
            except asyncio.QueueFull:
                pass

        # 检查任务状态
        engine = get_extraction_engine()
        task = get_extraction_store().get_task(task_id)
        if not task:
            yield f"data: {json.dumps({'stage': 'error', 'data': '任务不存在'})}\n\n"
            return

        # 如果任务已完成 → 直接返回当前状态
        if task.status in ("completed", "partial", "failed", "cancelled"):
            yield f"data: {json.dumps({'stage': 'done', 'data': {'status': task.status, 'total': task.total_count, 'success': task.success_count, 'failed': task.failed_count}})}\n\n"
            return

        # 如果任务正在运行 → 轮询 + 监听引擎事件
        if task.status == "running":
            # 注入回调：让 DAG 引擎的 _emit 能路由到本 SSE 连接
            engine._active_on_event = _on_event
            try:
                while True:
                    t = get_extraction_store().get_task(task_id)
                    if not t or t.status in ("completed", "partial", "failed", "cancelled"):
                        yield f"data: {json.dumps({'stage': 'done', 'data': {'status': t.status if t else 'unknown', 'total': t.total_count if t else 0, 'success': t.success_count if t else 0, 'failed': t.failed_count if t else 0}})}\n\n"
                        return
                    # 检查引擎事件队列
                    try:
                        while True:
                            ev = queue.get_nowait()
                            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                            if ev.get("stage") in ("done", "error"):
                                return
                    except asyncio.QueueEmpty:
                        pass
                    yield f"data: {json.dumps({'stage': 'progress', 'data': {'completed': t.success_count + t.failed_count, 'total': t.total_count, 'success': t.success_count, 'failed': t.failed_count, 'pct': t.progress_pct}})}\n\n"
                    await asyncio.sleep(1)
            finally:
                engine._active_on_event = None

        # 如果任务待执行 → 启动并推送进度
        if task.status in ("pending", "paused"):
            import asyncio as _aio
            _aio.create_task(engine.run_task(task_id, on_event=_on_event))

            while True:
                ev = await queue.get()
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                if ev.get("stage") in ("done", "error"):
                    break

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ═══════════════════════════════════════════════════════════
# 日志查询
# ═══════════════════════════════════════════════════════════

@router.get("/tasks/{task_id}/logs")
async def get_task_logs(
    task_id: str,
    level: str = Query(""),
    search: str = Query(""),
    offset: int = Query(0), limit: int = Query(100),
):
    """查询任务执行日志（支持筛选和分页）。"""
    t = get_extraction_store().get_task(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    logs = t.logs or []
    if level:
        logs = [l for l in logs if l.get("level") == level]
    if search:
        q = search.lower()
        logs = [l for l in logs if q in l.get("msg", "").lower()]
    total = len(logs)
    logs = logs[offset:offset + limit]
    return {"total": total, "logs": logs}
