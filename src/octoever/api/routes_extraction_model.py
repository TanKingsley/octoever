"""模型配置 CRUD + 连通性测试。"""

from __future__ import annotations

import asyncio
import json as _json
import logging
import time as _time
import uuid as _uuid

from fastapi import APIRouter, Depends, HTTPException, Request

from ..config import settings
from ..extraction.store import ModelConfig, get_extraction_store
from ..utils.module_gate import require_module
from .routes_extraction_utils import _require_role, get_tenant, _mask_sensitive, _log, _SENSITIVE_KEYS

logger = logging.getLogger(__name__)

router = APIRouter(tags=["extraction"],
                   dependencies=[Depends(require_module("extraction"))])


# ═══════════════════════════════════════════════════════════
# 模型配置 CRUD
# ═══════════════════════════════════════════════════════════

@router.get("/models")
async def list_models(request: Request):
    store = get_extraction_store(get_tenant(request))
    import time as _t
    today = _t.strftime("%Y-%m-%d")
    return [_mask_sensitive({
        "id": m.id, "name": m.name, "mode": m.mode,
        "base_url": m.base_url, "model_name": m.model_name,
        "api_key": getattr(m, "api_key", ""), "access_key": getattr(m, "access_key", ""),
        "secret_key": getattr(m, "secret_key", ""), "agent_id": getattr(m, "agent_id", ""),
        "app_id": getattr(m, "app_id", ""), "authorization": getattr(m, "authorization", ""),
        "dify_inputs": getattr(m, "dify_inputs", ""),
        "timeout": m.timeout,
        "last_test_ok": m.last_test_ok, "last_test_msg": m.last_test_msg,
        "today_call_count": m.today_call_count if m.call_count_date == today else 0,
        "call_count_date": m.call_count_date,
        "created_at": m.created_at, "updated_at": m.updated_at,
    }, request) for m in store.list_models()]


@router.get("/models/{model_id}")
async def get_model(model_id: str, request: Request):
    m = get_extraction_store(get_tenant(request)).get_model(model_id)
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
    # 🔴 admin+（原 analyst+）：`base_url` 由请求体原样落入配置，而服务端随后会**主动请求它**
    #    （`/models/{id}/test`）。即「谁能引入一个任意出站目标」—— 与数据源同一条边界
    #    （建数据源是 admin+、表单测任意库是超管专属），analyst 不得引入。详见 `_test_unsaved` 处注释。
    _require_role(request, "admin")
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
    result = get_extraction_store(get_tenant(request)).create_model(m)
    logger.info(f"创建模型: name={m.name} mode={m.mode} id={result.id}")
    _log(request, "创建模型", m.name)
    return {"status": "ok", "id": result.id}


@router.put("/models/{model_id}")
async def update_model(model_id: str, request: Request):
    # 🔴 admin+：同 `create_model` —— 这里是**改** `base_url`，与新建是同一个「引入任意出站目标」的口子。
    _require_role(request, "admin")
    body = await request.json()
    # 获取旧 model_name，用于同步成本模型
    old_model = get_extraction_store(get_tenant(request)).get_model(model_id)
    old_name = (old_model.model_name if old_model else "").strip().lower()
    new_name = (body.get("model_name", "") or "").strip().lower()

    result = get_extraction_store(get_tenant(request)).update_model(model_id, body)
    if not result:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    logger.info(f"更新模型: id={model_id[:12]} fields={list(body.keys())}")

    # 如果 model_name 变更了，同步更新成本管理中的模型标识
    if new_name and new_name != old_name:
        try:
            from ..cost.store import get_cost_store
            cost_store = get_cost_store(get_tenant(request))
            cost_model = cost_store.get_model(old_name)
            if cost_model:
                # update_model 已按新 identifier 落库并失效缓存，无需再动私有存储
                cost_store.update_model(old_name, {"identifier": new_name})
                logger.info(f"模型名称变更: {old_name} → {new_name}，成本模型已同步")
        except Exception as e:
            logger.warning(f"同步成本模型标识失败: {e}")

    return {"status": "ok"}


@router.delete("/models/{model_id}")
async def delete_model(model_id: str, request: Request):
    _require_role(request, "admin")
    ok = get_extraction_store(get_tenant(request)).delete_model(model_id)
    if not ok:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    logger.info(f"删除模型: id={model_id}")
    _log(request, "删除模型", model_id)
    return {"status": "deleted"}


# ═══════════════════════════════════════════════════════════
# 模型连通性测试
# ═══════════════════════════════════════════════════════════

def _check_model_missing(mode: str, body: dict) -> list[str]:
    """检查模型必填项。"""
    _REQUIRED = {
        "poweragent": ["base_url", "agent_id", "access_key", "secret_key"],
        "dify": ["base_url", "authorization"],
        "fastgpt": ["base_url", "app_id", "authorization"],
    }
    return [k for k in _REQUIRED.get(mode, []) if not str(body.get(k, "")).strip()]


async def _test_dify(base_url: str, authorization: str, dify_inputs: str, timeout: int):
    """测试 Dify Workflow API 连通性。"""
    import httpx
    from ..extraction.engine_providers import _parse_dify_inputs
    t0 = _time.perf_counter()
    # dify_inputs 可能是前端数组形式 [{key,val}] 或对象形式 {k:v}，统一转成 dict，
    # 否则 json.loads 得到 list 后 .items() 会报 "'list' object has no attribute 'items'"
    _inputs = _parse_dify_inputs(dify_inputs or "")
    if not _inputs:
        _inputs = {"input_content": "你好"}
    for _k, _v in _inputs.items():
        if isinstance(_v, str) and "{{content}}" in _v:
            _inputs[_k] = _v.replace("{{content}}", "你好")
    payload = {"inputs": _inputs, "response_mode": "blocking", "user": "test-user"}
    headers = {"Authorization": authorization, "Content-Type": "application/json"}
    logger.info(f"[Dify] 发送请求: url={base_url} inputs={_json.dumps(_inputs, ensure_ascii=False)}")
    resp = httpx.post(base_url, json=payload, headers=headers, timeout=float(timeout))
    logger.info(f"[Dify] 响应: status={resp.status_code}")
    if resp.status_code >= 400:
        raw = resp.content
        try:
            err_body = raw.decode('utf-8', errors='replace')[:500]
        except Exception:
            err_body = str(raw)[:500]
        raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
    data = resp.json()
    elapsed = round((_time.perf_counter() - t0) * 1000, 1)
    outputs = data.get("data", {}).get("outputs", {})
    content = _json.dumps(outputs, ensure_ascii=False) if outputs else str(data)[:200]
    logger.info(f"Dify 测试成功: elapsed={elapsed}ms")
    return {"status": "success", "message": "连接正常", "duration_ms": elapsed, "token_usage": 0, "response_preview": content[:100]}


async def _test_fastgpt(base_url: str, app_id: str, authorization: str, timeout: int):
    """测试 FastGPT API 连通性。"""
    import httpx
    t0 = _time.perf_counter()
    payload = {
        "chatId": str(_uuid.uuid4()),
        "stream": False,
        "detail": False,
        "responseChatItemId": str(_uuid.uuid4()),
        "appId": app_id,
        "variables": {},
        "messages": [{"role": "user", "content": "你好"}],
    }
    # 清洗 Authorization：仅保留 ASCII 可打印字符
    _raw_auth = authorization
    _auth = _raw_auth.encode('ascii', errors='ignore').decode('ascii').strip()
    if _auth != _raw_auth:
        logger.warning("[FastGPT] Authorization 含非 ASCII 字符，已自动清洗")
    headers = {"Authorization": _auth, "Content-Type": "application/json"}
    logger.info(f"[FastGPT] 发送请求: url={base_url} appId={app_id} auth={'***' if _auth else ''}")
    resp = httpx.post(base_url, json=payload, headers=headers, timeout=float(timeout))
    logger.info(f"[FastGPT] 响应: status={resp.status_code} content_type={resp.headers.get('content-type','')}")
    if resp.status_code >= 400:
        raw = resp.content
        try:
            err_body = raw.decode('utf-8', errors='replace')[:500]
        except Exception:
            err_body = str(raw)[:500]
        raise RuntimeError(f"HTTP {resp.status_code}: {err_body}")
    data = resp.json()
    elapsed = round((_time.perf_counter() - t0) * 1000, 1)
    content = ""
    choices = data.get("choices", [])
    if choices:
        content = choices[0].get("message", {}).get("content", "")
    tokens = data.get("usage", {}).get("total_tokens", 0)
    logger.info(f"FastGPT 测试成功: elapsed={elapsed}ms tokens={tokens}")
    return {"status": "success", "message": "连接正常", "duration_ms": elapsed, "token_usage": tokens, "response_preview": (content or "")[:100]}


async def _test_openai_compatible(body: dict, timeout: int):
    """测试 OpenAI 兼容 API。"""
    from ..llm.langchain_agent import _build_llm
    from langchain_core.messages import HumanMessage

    mode = body.get("mode", "public")
    model_name = body.get("model_name", "deepseek-chat")
    temperature = float(body.get("temperature", 0.1))

    if mode == "anthropic":
        from langchain_anthropic import ChatAnthropic
        import httpx
        kwargs = dict(model=model_name, temperature=temperature, api_key=body.get("api_key", ""))
        if body.get("base_url"):
            kwargs["base_url"] = body["base_url"]
        # 🔴 同步/异步两个都要给（下面走 `await llm.ainvoke(...)`）。只给 `http_client`
        # 拦不住异步 —— 理由详见 `llm/langchain_agent.py` 同名注释。
        kwargs["http_client"] = httpx.Client(trust_env=False, timeout=float(timeout))
        kwargs["http_async_client"] = httpx.AsyncClient(trust_env=False, timeout=float(timeout))
        from ..cost.store import wrap_llm
        llm = wrap_llm(ChatAnthropic(**kwargs), label="test-model")
    elif body.get("base_url"):
        llm = _build_llm(
            model=model_name,
            temperature=temperature,
            cost_label="test-model",
            base_url=body.get("base_url", ""),
            api_key=body.get("api_key", "") or settings.openai_api_key,
        )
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


@router.post("/models/_test_unsaved")
async def test_unsaved_model(request: Request):
    """测试未保存的模型配置——从表单直接传入参数。

    🔴 **admin+（原 analyst+），这是 SSRF 收口**：`base_url` 完全来自请求体，函数体随后
    让服务端向它发请求，并**把响应内容回吐**（`error` / `response_preview`）—— 等于把服务器
    当内网探测代理（`http://127.0.0.1:...`、云元数据 `169.254.169.254`…）。

    口径与数据源一致：**「引入任意出站目标」= admin+**（建数据源是 admin+），
    「测已存的目标」才留给 analyst —— 见下方 `/models/{model_id}/test`（目标取自库里的
    租户级配置，同数据源走 `datasource_id` 重测而非表单填任意 host 的那条既有分界）。

    ⚠️ 只抬这一处**堵不住**：`create_model`/`update_model` 也能写入任意 `base_url`，
    所以那两处一并抬到 admin+（见各自注释）。
    """
    _require_role(request, "admin")
    body = await request.json()
    logger.info(f"模型测试(未保存)入参: {_json.dumps({k: v for k, v in body.items() if k not in _SENSITIVE_KEYS}, ensure_ascii=False)}")

    mode = body.get("mode", "public")
    missing = _check_model_missing(mode, body)
    if missing:
        return {"status": "failed", "error": f"缺少必填项: {', '.join(missing)}"}

    timeout = int(body.get("timeout", 60))
    logger.info(f"模型测试(未保存): mode={mode}, base_url={body.get('base_url','')}, model={body.get('model_name','')}")

    try:
        if mode == "poweragent" and body.get("base_url"):
            from ..extraction.store import ModelConfig
            from ..extraction.engine_providers import _PowerAgentLLM
            m = ModelConfig(**{k: body.get(k, "") for k in ["base_url","access_key","secret_key","agent_id","task_id","sign_method"]})
            m.timeout = timeout
            llm = _PowerAgentLLM(m, float(body.get("temperature", 0.1)))
            # PowerAgent 需要特殊调用
            from langchain_core.messages import HumanMessage
            t0 = _time.perf_counter()
            response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content="你好")]), timeout=timeout)
            elapsed = round((_time.perf_counter() - t0) * 1000, 1)
            content = response.content if hasattr(response, "content") else str(response)
            logger.info(f"PowerAgent 测试成功: elapsed={elapsed}ms")
            return {"status": "success", "message": "连接正常", "duration_ms": elapsed, "token_usage": 0, "response_preview": (content or "")[:100]}
        elif mode == "dify" and body.get("base_url"):
            return await _test_dify(body["base_url"], body.get("authorization", ""),
                                    body.get("dify_inputs", ""), timeout)
        elif mode == "fastgpt" and body.get("base_url"):
            _auth = body.get("authorization", "")
            logger.info(f"[FastGPT] 测试入参: base_url={body.get('base_url','')} app_id={body.get('app_id','')} "
                        f"authorization={'***' if _auth else ''} timeout={timeout}")
            return await _test_fastgpt(body["base_url"], body.get("app_id", ""),
                                       body.get("authorization", ""), timeout)
        else:
            return await _test_openai_compatible(body, timeout)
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
async def test_model(model_id: str, request: Request):
    """测试模型连接——发送简单 ping，仅验证连通性和认证。

    ✅ 保持 analyst+：目标取自**库里这条租户级配置**（`get_extraction_store(get_tenant(...))`），
    不是请求体 —— 与「`/models/_test_unsaved` 任意目标要 admin」正是那条分界。
    （写入侧已在 `create_model`/`update_model` 收到 admin+，故 analyst 只能测到别人配好的目标。）
    """
    _require_role(request, "analyst")
    m = get_extraction_store(get_tenant(request)).get_model(model_id)
    if not m:
        raise HTTPException(status_code=404, detail="模型配置不存在")

    missing = _check_model_missing(m.mode, {k: str(getattr(m, k, "")) for k in
        ["base_url", "agent_id", "access_key", "secret_key", "authorization", "app_id"]})
    if missing:
        return {"status": "failed", "error": f"缺少必填项: {', '.join(missing)}"}

    model_name = m.model_name if m.model_name else "deepseek-chat"
    temperature = m.temperature if m.temperature is not None else 0.1
    logger.info(f"模型测试: id={model_id} name={m.name} mode={m.mode} base_url={m.base_url} model={model_name}")

    try:
        if m.mode == "poweragent" and m.base_url:
            from ..extraction.engine_providers import _PowerAgentLLM
            from langchain_core.messages import HumanMessage
            llm = _PowerAgentLLM(m, temperature)
            t0 = _time.perf_counter()
            response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content="你好")]), timeout=float(m.timeout or 60))
            elapsed = round((_time.perf_counter() - t0) * 1000, 1)
            content = response.content if hasattr(response, "content") else str(response)
        elif m.mode == "dify" and m.base_url:
            result = await _test_dify(m.base_url, m.authorization, m.dify_inputs, m.timeout or 60)
            elapsed = result["duration_ms"]
            content = result.get("response_preview", "")
        elif m.mode == "fastgpt" and m.base_url:
            result = await _test_fastgpt(m.base_url, m.app_id, m.authorization, m.timeout or 60)
            elapsed = result["duration_ms"]
            content = result.get("response_preview", "")
        elif m.mode == "anthropic":
            from langchain_anthropic import ChatAnthropic
            import httpx
            from langchain_core.messages import HumanMessage
            kwargs = dict(model=model_name, temperature=temperature, api_key=m.api_key)
            if m.base_url:
                kwargs["base_url"] = m.base_url
            # 🔴 同步/异步两个都要给（下面走 `await llm.ainvoke(...)`）。
            kwargs["http_client"] = httpx.Client(trust_env=False, timeout=float(m.timeout or 60))
            kwargs["http_async_client"] = httpx.AsyncClient(trust_env=False, timeout=float(m.timeout or 60))
            from ..cost.store import wrap_llm
            llm = wrap_llm(ChatAnthropic(**kwargs), label="test-model")
            t0 = _time.perf_counter()
            response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content="你好")]), timeout=float(m.timeout or 60))
            elapsed = round((_time.perf_counter() - t0) * 1000, 1)
            content = response.content if hasattr(response, "content") else str(response)
        elif m.base_url:
            from ..llm.langchain_agent import _build_llm
            from langchain_core.messages import HumanMessage
            orig_base, orig_key = settings.openai_base_url, settings.openai_api_key
            try:
                settings.openai_base_url = m.base_url
                settings.openai_api_key = m.api_key or orig_key
                llm = _build_llm(model=model_name, temperature=temperature, cost_label="test-model")
            finally:
                settings.openai_base_url = orig_base
                settings.openai_api_key = orig_key
            t0 = _time.perf_counter()
            response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content="你好")]), timeout=float(m.timeout or 60))
            elapsed = round((_time.perf_counter() - t0) * 1000, 1)
            content = response.content if hasattr(response, "content") else str(response)
        else:
            from ..llm.langchain_agent import _build_llm
            from langchain_core.messages import HumanMessage
            llm = _build_llm(model=model_name, temperature=temperature, cost_label="test-model")
            t0 = _time.perf_counter()
            response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content="你好")]), timeout=float(m.timeout or 60))
            elapsed = round((_time.perf_counter() - t0) * 1000, 1)
            content = response.content if hasattr(response, "content") else str(response)

        tokens = 0
        if 'response' in dir() and hasattr(response, "response_metadata"):
            tokens = response.response_metadata.get("token_usage", {}).get("total_tokens", 0)

        # 持久化测试结果
        get_extraction_store(get_tenant(request)).update_model(model_id, {"last_test_ok": True, "last_test_msg": f"{elapsed}ms"})
        get_extraction_store(get_tenant(request)).increment_model_call_count(model_id)
        logger.info(f"模型测试成功: id={model_id} elapsed={elapsed}ms tokens={tokens}")

        return {
            "status": "success",
            "message": "连接正常",
            "duration_ms": elapsed,
            "token_usage": tokens,
            "response_preview": (content or "")[:100],
        }
    except asyncio.TimeoutError:
        logger.warning(f"模型测试超时: id={model_id}")
        return {"status": "failed", "error": f"连接超时（>{m.timeout or 60}s），请检查 Base URL 是否正确"}
    except Exception as e:
        err = str(e)
        logger.warning(f"模型测试失败: id={model_id} error={err[:200]}")
        if "JSON" in err or "Unexpected token" in err:
            err = "API 返回了非预期格式（可能 Base URL 填错或厂商返回错误），请检查地址和 Key"
        get_extraction_store(get_tenant(request)).update_model(model_id, {"last_test_ok": False, "last_test_msg": err[:100]})
        return {"status": "failed", "error": err[:300]}
