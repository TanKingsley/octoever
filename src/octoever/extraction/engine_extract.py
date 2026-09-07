"""
单条提取逻辑 —— LLM 调用、Regex 提取、Prompt 构建、JSON 解析、字段校验、置信度计算。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time as _time
from pathlib import Path
from typing import Any, Callable

from ..config import settings
from ..llm.langchain_agent import _build_llm
from .store import (
    ExtractionStore,
    ExtractionConfig,
    ModelConfig,
    _hash_id,
    _now,
)
from .engine_providers import _DifyLLM, _FastGPTLLM, _PowerAgentLLM
from .engine_budget import (
    _get_throttle_sem,
    _check_budget_blocked,
    _check_budget_fallback,
)
from .metrics import record_llm

logger = logging.getLogger(__name__)


def _provider_and_model(model) -> tuple[str, str]:
    """观测指标标签用 (provider, model)：镜像 _build_model_llm 的分支判定。

    poweragent/fastgpt/dify（均须带 base_url）→ 各用其 mode 作 provider；其余带
    base_url 的按定义是 OpenAI 兼容端点 → openai_compat；否则走全局默认。
    """
    if not model:
        return settings.llm_provider or "openai", (settings.light_model or "default").strip() or "default"
    name = (model.model_name or model.name or "").strip() or "unknown"
    if model.mode in ("poweragent", "fastgpt", "dify") and model.base_url:
        return model.mode, name
    if model.base_url:
        return "openai_compat", name
    return settings.llm_provider or "openai", name


def _clip_output(text: str) -> str:
    """模型原始输出按 EXTRACTION_RAW_RESPONSE_LIMIT 截断；配置留空或 <=0 时不过截。"""
    limit = settings.extraction_raw_response_limit
    return text if limit <= 0 else text[:limit]


async def _extract_one(
    store: ExtractionStore,
    emit_log: Callable[[str, str], None],
    content: str,
    source_ref: str,
    index: int,
    config: ExtractionConfig | None,
    model: ModelConfig | None,
    max_retries: int = 3,
    timeout: int = 60,
    retry_interval: int = 1,
    _cloud_file: bool = False,
    _file_path: str = "",
    _filename: str = "",
    _task: Any = None,
    tenant_id: str = "default",
) -> dict:
    """对单条数据调用 LLM 提取结构化字段。"""
    result = {
        "id": _hash_id(f"{source_ref}_{_time.time()}"),
        "task_id": "",
        "index": index,
        "source_ref": source_ref,
        "source_content": content[:50000],
        "extracted": {},
        "confidence": {},
        "raw_response": "",
        "status": "failed",
        "error": "",
        "duration_ms": 0.0,
        "model_name": (model.model_name or model.name) if model else "",
        "token_usage": 0, "input_tokens": 0, "output_tokens": 0, "image_count": 0,
        "saved_to_db": False,
        "created_at": _now(),
    }

    if not content or not content.strip():
        result["error"] = "输入内容为空"
        return result

    # 文件解析失败的占位项：直接标记失败，不调 LLM
    if content.startswith("[文件解析失败]"):
        result["error"] = content[8:200]  # 去掉前缀，保留原始错误
        result["status"] = "failed"
        return result

    # Regex 规则模式：直接正则提取，不调用 LLM
    if config and config.rule_type == "regex":
        return _extract_by_regex(content, source_ref, index, config, model)

    # 判断是否有字段定义 → 决定输出格式
    has_fields = config and config.fields and len(config.fields) > 0

    # 预算检查：limit_action=block → 拦截；fallback → 降为默认模型
    _model_id = (model.model_name or model.name or "").strip().lower() if model else ""
    if _model_id:
        block_reason = await _check_budget_blocked(_model_id, tenant_id)
        if block_reason:
            result["error"] = block_reason
            result["status"] = "failed"
            emit_log("WARN", f"[预算] [{source_ref}] {block_reason}")
            return result
        if await _check_budget_fallback(_model_id, tenant_id):
            emit_log("WARN", f"[预算] [{source_ref}] 降为系统默认模型（fallback）")
            model = None  # _build_model_llm 将使用系统默认配置

    # 构建 prompt
    sys_prompt = config.system_prompt if config else (
        "你是一位专业的数据提取助手。请从以下内容中提取指定字段，以 JSON 格式返回。" if has_fields else "你是一位专业的数据提取助手。请处理以下内容并返回结果。")
    user_prompt = _build_user_prompt(content, config)

    last_error = ""
    retry_interval = max(1, retry_interval or 1)

    for attempt in range(max_retries + 1):
        try:
            llm = _build_model_llm(model, emit_log)
            if llm is None:
                raise RuntimeError("_build_model_llm 返回 None")
            # 限流检查：已达限额的模型在调用前获取信号量
            sem = await _get_throttle_sem((model.model_name or model.name or "").strip().lower(), tenant_id) if model else None
            if sem is not None:
                await sem.acquire()
            uname = getattr(_task, "created_by", "") or "" if _task else ""
            if hasattr(llm, "set_task_context"):
                llm.set_task_context(task_id=_task.id, task_name=_task.name, username=uname, tenant_id=tenant_id)
            elif hasattr(llm, "set_context"):
                llm.set_context(label="extraction", username=uname, tenant_id=tenant_id)
            from langchain_core.messages import SystemMessage, HumanMessage

            # 云端模式：上传文件到 PA 平台
            chat_id = ""
            chatitem_id = ""
            if _cloud_file and isinstance(llm, _PowerAgentLLM):
                import uuid as _uuid
                chat_id = str(_uuid.uuid4())
                chatitem_id = str(_uuid.uuid4())
                filepath = _file_path
                filename = _filename or (Path(filepath).name if filepath else "")
                emit_log("INFO", f"[云端] [{source_ref}] 开始处理文件: {filename}")
                if filepath:
                    ref = await llm.upload_file(chat_id, chatitem_id, filepath)
                    if ref:
                        emit_log("INFO", f"[云端] [{source_ref}] 文件上传PA成功: {filename}")
                    else:
                        emit_log("ERROR", f"[云端] [{source_ref}] 文件上传PA失败: {filename}")
                        result["error"] = f"文件上传到 PA 平台失败: {filename}"
                        result["status"] = "failed"
                        return result
                # PA 平台自行解析上传的文件，prompt 无需传文件内容
                user_prompt = _build_user_prompt("", config)

            messages = [SystemMessage(content=sys_prompt), HumanMessage(content=user_prompt)]

            t0 = _time.perf_counter()
            if _cloud_file and isinstance(llm, _PowerAgentLLM):
                emit_log("INFO", f"[提取] PA云端调用 [{source_ref}]: model={model.name if model else 'N/A'} prompt={user_prompt[:100]}...")
                response = await asyncio.wait_for(llm.ainvoke(messages, chat_id, chatitem_id), timeout=timeout)
            else:
                emit_log("INFO", f"[提取] LLM调用 [{source_ref}]: model={model.name if model else 'N/A'} prompt={user_prompt[:100]}...")
                response = await asyncio.wait_for(llm.ainvoke(messages), timeout=timeout)
            raw = response.content if hasattr(response, "content") else str(response)
            elapsed = round((_time.perf_counter() - t0) * 1000, 1)
            # 观测（B6）：单次成功 LLM 调用 → duration/calls/token（Prometheus 进程内）。
            # 置于成功响应刚到手、进字段分支前——自由提取与 has_fields 两路径都覆盖；
            # 每次成功 attempt 记一次（重试 = 多次真实调用）。
            _prov, _mname = _provider_and_model(model)
            _in_t, _out_t, _tot_t = _extract_token_count(response)
            record_llm(tenant_id, _prov, _mname, elapsed, _in_t, _out_t, _tot_t)
            emit_log("INFO", f"[提取] LLM返回 [{source_ref}]: {elapsed}ms content_len={len(raw)} preview={raw[:100]}...")
            # 判断输出类型
            try:
                _test = json.loads(raw)
                _out_type = "JSON" if isinstance(_test, dict) else "JSON(array)"
            except Exception:
                _out_type = "Markdown/文本"
            emit_log("INFO", f"[提取] 输出类型 [{source_ref}]: {_out_type}")

            # 递增模型当日调用计数
            if model and model.id:
                store.increment_model_call_count(model.id)

            # 无字段定义 → 直接返回原始输出
            if not has_fields:
                result["raw_response"] = _clip_output(raw)
                result["extracted"] = {"_raw_output": raw}
                result["status"] = "success"
                result["duration_ms"] = round((_time.perf_counter() - t0) * 1000, 1)
                return result

            # 有字段定义 → JSON 解析 + 字段校验
            parsed = _parse_json_response(raw)
            if parsed and isinstance(parsed, dict):
                field_errors, has_blocking = _validate_fields(parsed, config)
                sensitive_hits = _sensitive_hits(parsed, config)
                confidence = _calc_confidence(parsed, config, raw)

                result["extracted"] = parsed
                result["confidence"] = confidence
                result["raw_response"] = _clip_output(raw)
                result["review_reason"] = ""
                if has_blocking:
                    result["status"] = "failed"
                    result["error"] = "必填字段缺失: " + "; ".join(field_errors[:3])
                elif field_errors or sensitive_hits:
                    # PIPL 敏感字段命中 → pending_review，人工确认后才允许落库
                    # （save_results_to_db 会拦下 pending_review 条目）
                    result["status"] = "pending_review"
                    reasons = list(field_errors[:3])
                    if sensitive_hits:
                        result["review_reason"] = "敏感字段命中（需人工确认）"
                        reasons.append(f"敏感字段命中（需人工确认）: {', '.join(sensitive_hits)}")
                    result["error"] = "; ".join(reasons)
                else:
                    result["status"] = "success"
                input_t, output_t, total_t = _extract_token_count(response)
                result["token_usage"] = total_t
                result["input_tokens"] = input_t
                result["output_tokens"] = output_t
                result["image_count"] = 0
                result["duration_ms"] = round((_time.perf_counter() - t0) * 1000, 1)
                return result

            # JSON 解析失败 → 重试
            last_error = "模型输出非 JSON"
            emit_log("WARN", f"[提取] JSON解析失败 ref={source_ref} attempt={attempt}: {raw[:200]}")
            if attempt < max_retries:
                user_prompt = _build_retry_prompt(content, config, raw, "输出不是有效的 JSON 格式")

        except asyncio.TimeoutError:
            last_error = f"模型调用超时（>{timeout}s）"
        except Exception as e:
            last_error = str(e)[:200]
            # 检测限流错误 (429 / rate_limit / too many requests)
            err_lower = last_error.lower()
            is_rate_limit = any(kw in err_lower for kw in (
                "429", "rate_limit", "rate limit", "too many requests",
                "quota", "throttle", "ratelimit"
            ))
            if is_rate_limit and attempt < max_retries:
                # 限流时加倍等待
                retry_interval = min(retry_interval * 4, 60)

        # 指数退避重试（带随机抖动 ±20%）
        if attempt < max_retries:
            jitter = retry_interval * 0.2 * (2 * (hashlib.md5(str(_time.time()).encode()).digest()[0] / 255) - 1)
            wait = max(0.5, retry_interval + jitter)
            await asyncio.sleep(wait)
            retry_interval = min(retry_interval * 2, 30)  # 翻倍，上限 30s

    if last_error:
        emit_log("WARN", f"[提取] 最终失败 ref={source_ref}: {last_error}")
    result["error"] = last_error
    result["raw_response"] = result.get("raw_response", "")
    return result


def _extract_by_regex(content: str, source_ref: str, index: int,
                      config: ExtractionConfig, model: ModelConfig | None) -> dict:
    """正则规则提取：不调用 LLM，直接用正则从原文提取字段。"""
    result = {
        "id": _hash_id(f"{source_ref}_{_time.time()}"),
        "index": index, "source_ref": source_ref,
        "source_content": content[:50000],
        "extracted": {}, "confidence": {}, "raw_response": "",
        "status": "success", "error": "",
        "duration_ms": 0.0, "model_name": "regex",
        "token_usage": 0, "input_tokens": 0, "output_tokens": 0, "image_count": 0,
        "saved_to_db": False, "created_at": _now(),
    }
    t0 = _time.perf_counter()
    extracted = {}
    confidence = {}
    errors = []
    has_blocking = False
    block_on_required = getattr(config, 'block_on_required', False)

    for f in config.fields or []:
        name = f.get("name", "")
        validation = f.get("validation", "")
        if not validation:
            continue
        # 使用 validation 规则作为正则提取
        try:
            m = re.search(validation, content)
            if m:
                extracted[name] = m.group(1) if m.lastindex else m.group(0)
                confidence[name] = 0.9
            elif f.get("required"):
                errors.append(f"必填字段缺失: {f.get('label', name)}")
                if block_on_required:
                    has_blocking = True
        except re.error:
            errors.append(f"正则无效: {f.get('label', name)}")

    result["extracted"] = extracted
    result["confidence"] = confidence
    result["review_reason"] = ""
    sensitive_hits = _sensitive_hits(extracted, config)
    if has_blocking:
        result["status"] = "failed"
    elif errors or sensitive_hits:
        # PIPL 敏感字段命中 → pending_review，人工确认后才允许落库
        result["status"] = "pending_review"
        reasons = list(errors[:3])
        if sensitive_hits:
            result["review_reason"] = "敏感字段命中（需人工确认）"
            reasons.append(f"敏感字段命中（需人工确认）: {', '.join(sensitive_hits)}")
        result["error"] = "; ".join(reasons)
    else:
        result["status"] = "success"
    result["duration_ms"] = round((_time.perf_counter() - t0) * 1000, 1)
    return result


def _build_model_llm(model: ModelConfig | None, emit_log: Callable[[str, str], None] | None = None):
    """根据模型配置构建 LLM 实例。"""
    model_name = model.model_name if model and model.model_name else settings.light_model
    temperature = model.temperature if model else 0.1

    if model and model.mode == "poweragent" and model.base_url:
        # PowerAgent 模式：成本记录在 _PowerAgentLLM.ainvoke 内部处理
        return _PowerAgentLLM(model, temperature, log_cb=emit_log)
    elif model and model.mode == "fastgpt" and model.base_url:
        # FastGPT 模式：本地解析文件，内容直传
        return _FastGPTLLM(model, temperature, log_cb=emit_log)
    elif model and model.mode == "dify" and model.base_url:
        # Dify 模式：通过 dify_inputs 变量映射，内容直传
        return _DifyLLM(model, temperature, log_cb=emit_log)
    elif model and model.base_url:
        # 自定义 OpenAI 兼容 API：显式传 provider/base_url/api_key 构建，
        # 不再临时改写 settings.openai_*——并发下多模型互改全局造成互相污染
        # （A 设 base_url=X 未 restore，B 设 base_url=Y，A 构建出连 Y 的实例）。
        # 本分支按定义就是 OpenAI 兼容端点，强制 provider="openai" 语义正确，
        # 原实现依赖 settings.llm_provider 为 openai，非 openai 时 base_url 被静默忽略。
        llm = _build_llm(
            provider="openai",
            model=model_name,
            temperature=temperature,
            base_url=model.base_url,
            api_key=model.api_key if model.api_key else settings.openai_api_key,
        )
        from ..cost.store import wrap_llm
        return wrap_llm(llm, label="extraction", use_main_store=True)
    else:
        # 默认全局配置
        llm = _build_llm(model=model_name, temperature=temperature)
        from ..cost.store import wrap_llm
        return wrap_llm(llm, label="extraction", use_main_store=True)


def _build_user_prompt(content: str, config: ExtractionConfig | None) -> str:
    """构建用户提示词。"""
    tpl = config.user_prompt if config else "{{content}}"
    field_defs = ""
    if config and config.fields:
        lines = []
        for f in config.fields:
            req = "（必填）" if f.get("required") else ""
            desc = f" // {f['description']}" if f.get("description") else ""
            lines.append(f'- "{f["name"]}": {f.get("label", f["name"])} ({f.get("type", "string")}){req}{desc}')
        field_defs = "\n".join(lines)
        # 追加：必须用以上 key 名
        field_defs += '\n\n⚠️ 必须严格按照以上 JSON key 名返回，不要使用中文 key。'

    output_example = config.output_example if config else ""

    if "{{content}}" in tpl:
        result = tpl.replace("{{content}}", content)
    else:
        # 模板未包含 {{content}} 占位符，将内容追加到末尾
        result = tpl + "\n\n" + content
    result = result.replace("{{field_definitions}}", field_defs)
    result = result.replace("{{output_example}}", output_example)
    return result


def _build_retry_prompt(content: str, config: ExtractionConfig | None,
                        last_response: str, error_hint: str) -> str:
    """构建重试 prompt（携带上次输出和错误提示）。"""
    base = _build_user_prompt(content, config)
    retry = (
        f"{base}\n\n"
        f"⚠️ 上次输出有问题：{error_hint}\n"
        f"上次输出：\n{last_response[:500]}\n\n"
        "请修正后重新输出 JSON。只返回 JSON，不要任何解释。"
    )
    return retry


def _parse_json_response(raw: str) -> dict | None:
    """从 LLM 输出中提取 JSON。"""
    if not raw:
        return None
    raw = raw.strip()

    # 直接解析
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # 尝试用 json_repair 修复后解析
    try:
        from json_repair import repair_json
        repaired = repair_json(raw)
        if repaired:
            return json.loads(repaired)
    except Exception:
        pass

    # 提取 ```json ... ``` 块
    m = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', raw, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass

    # 提取第一个 { ... } 对
    start = raw.find('{')
    if start >= 0:
        depth = 0
        for i in range(start, len(raw)):
            if raw[i] == '{': depth += 1
            elif raw[i] == '}':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(raw[start:i + 1])
                    except json.JSONDecodeError:
                        break
    return None


def _validate_fields(data: dict, config: ExtractionConfig | None) -> tuple[list[str], bool]:
    """校验必填字段和格式。返回 (错误列表, 是否有阻断性错误)。"""
    errors = []
    has_blocking = False
    if not config or not config.fields:
        return errors, False
    block_on_required = getattr(config, 'block_on_required', False)
    for f in config.fields:
        name = f.get("name", "")
        value = data.get(name)
        # 必填检查
        if f.get("required") and (value is None or value == ""):
            msg = f"必填字段缺失: {f.get('label', name)}"
            errors.append(msg)
            if block_on_required:
                has_blocking = True
        # 格式校验
        if value and f.get("validation"):
            rule = f["validation"]
            if f.get("type") == "string" and not re.match(rule, str(value)):
                errors.append(f"格式不匹配: {f.get('label', name)}")
            elif f.get("type") == "number":
                try:
                    float(str(value).replace(",", "").replace("元", "").replace("万", "0000"))
                except Exception:
                    errors.append(f"非数字: {f.get('label', name)}")
            elif f.get("type") == "enum":
                allowed = [x.strip() for x in rule.replace("，", ",").split(",")]
                if allowed and str(value) not in allowed:
                    errors.append(f"枚举越界: {f.get('label', name)}")
    return errors, has_blocking


def _sensitive_hits(data: dict, config: ExtractionConfig | None) -> list[str]:
    """PIPL 敏感字段闸门：返回命中的敏感字段标签（fields 声明 sensitive 且抽出值非空）。

    命中即由调用方把结果置为 pending_review，人工确认后才允许落库。
    """
    hits = []
    if not config or not config.fields:
        return hits
    for f in config.fields:
        if f.get("sensitive"):
            name = f.get("name", "")
            if data.get(name) not in (None, ""):
                hits.append(f.get("label") or name)
    return hits


def _calc_confidence(data: dict, config: ExtractionConfig | None, raw: str) -> dict:
    """计算字段级置信度。"""
    scores = {}
    if not config or not config.fields:
        return scores
    for f in config.fields:
        name = f.get("name", "")
        score = 0.0
        if name in data and data[name] is not None and data[name] != "":
            score = 0.8  # 有值基础分
            # 格式校验通过 → 加分
            if f.get("validation") and f.get("type") == "string":
                try:
                    if re.match(f["validation"], str(data[name])):
                        score = 0.95
                    else:
                        score = 0.5
                except Exception:
                    pass
            # 原始输出中有明确对应 key → 加分
            if f'"{name}"' in raw or f"'{name}'" in raw:
                score = min(1.0, score + 0.1)
        scores[name] = round(score, 2)
    return scores


def _extract_token_count(response) -> tuple[int, int, int]:
    """从 LangChain 响应中提取 token 数。

    返回 (input_tokens, output_tokens, total_tokens)。
    兼容 OpenAI（input_tokens/output_tokens）和 DeepSeek（prompt_tokens/completion_tokens）。
    """
    try:
        meta = getattr(response, "response_metadata", {}) or {}
        usage = meta.get("token_usage", {}) or {}
        input_t = usage.get("input_tokens") or usage.get("prompt_tokens", 0)
        output_t = usage.get("output_tokens") or usage.get("completion_tokens", 0)
        total_t = usage.get("total_tokens", input_t + output_t)
        return input_t, output_t, total_t
    except Exception:
        return 0, 0, 0
