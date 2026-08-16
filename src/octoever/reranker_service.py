"""
独立 Reranker 微服务 —— 提供 Cross-Encoder 精排能力。

启动方式
    python -m octoever.reranker_service
    uvicorn octoever.reranker_service:app --host 0.0.0.0 --port 8002

API
    GET  /health     健康检查
    POST /rerank     批量精排打分
"""

from __future__ import annotations

import logging
import sys
import math
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from sentence_transformers import CrossEncoder

from .config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("octoever.reranker")


def _sigmoid(x: float) -> float:
    """Logit → 0~1 概率（单调，仅影响阈值语义，不影响排序）。"""
    try:
        return 1.0 / (1.0 + math.exp(-max(-50.0, min(50.0, x))))
    except Exception:
        return 0.5


# ---------------------------------------------------------------------------
# 模型加载
# ---------------------------------------------------------------------------

def _resolve_model_path() -> str:
    """解析模型路径：优先本地目录，否则从 HF Hub 下载。"""
    local = Path(__file__).resolve().parent.parent.parent / settings.reranker_local_dir
    if local.exists():
        logger.info(f"使用本地模型: {local}")
        return str(local)
    logger.info(f"本地模型不存在，从 HuggingFace Hub 下载 {settings.reranker_model_name}")
    return settings.reranker_model_name


def load_model() -> CrossEncoder:
    model_path = _resolve_model_path()
    logger.info(f"正在加载 Reranker 模型: {model_path}")
    model = CrossEncoder(model_path)
    logger.info("✅ Reranker 模型加载成功")
    return model


# ---------------------------------------------------------------------------
# FastAPI 应用
# ---------------------------------------------------------------------------

model: CrossEncoder | None = None
_default_model_name: str = ""  # 启动加载的默认模型标识（本地路径或 HF 名）
# 按需懒加载的额外模型缓存（低配服务器仅加载已部署/本地存在的模型，失败回退默认）
_extra_models: dict[str, CrossEncoder] = {}


@asynccontextmanager
async def lifespan(app: Any) -> Any:
    global model, _default_model_name
    model = load_model()
    _default_model_name = str(_resolve_model_path())
    yield
    # 关闭阶段无需特殊处理


from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(
    title="OctoEver Reranker",
    version="1.0.0",
    lifespan=lifespan,
)


class RerankRequest(BaseModel):
    pairs: list[tuple[str, str]]  # [(question, document), ...]
    model: str | None = None      # 可选：指定重排模型（未部署时回退默认）


class RerankResponse(BaseModel):
    scores: list[float]           # sigmoid 归一化 0~1


def _resolve_request_model(req_model: str | None) -> CrossEncoder:
    """按请求选择模型：默认已加载模型；指定且本地存在时懒加载缓存，失败回退默认。"""
    if not req_model:
        return model  # 空 = 默认模型，直接用已加载实例
    # 别名归一化：默认模型可用 完整本地路径 / HF 名 / 目录名 任意形式指定，避免重复加载
    default_aliases = {settings.reranker_model_name, _default_model_name}
    if _default_model_name:
        default_aliases.add(Path(_default_model_name).name)
    if settings.reranker_model_name and "/" in settings.reranker_model_name:
        default_aliases.add(settings.reranker_model_name.split("/")[-1])
    if req_model in default_aliases:
        return model
    loaded = _extra_models.get(req_model)
    if loaded is not None:
        return loaded
    # 仅从本地模型目录加载，避免低配服务器运行时下载
    local = Path(__file__).resolve().parent.parent.parent / settings.reranker_local_dir
    cand = local.parent / req_model
    if not (cand.exists() and (cand / "config.json").exists()):
        logger.warning(f"Rerank 模型 {req_model} 未部署（本地目录无 {cand}），回退默认模型 {_default_model_name}")
        return model
    try:
        logger.info(f"懒加载 Rerank 模型: {cand}")
        loaded = CrossEncoder(str(cand))
        _extra_models[req_model] = loaded
        return loaded
    except Exception as e:
        logger.warning(f"Rerank 模型 {req_model} 加载失败: {e}，回退默认模型 {_default_model_name}")
        return model


@app.get("/health")
async def health():
    return {"status": "ok", "model_loaded": model is not None}


@app.get("/models")
async def list_models() -> dict:
    """列出已部署的重排模型（data/models 下含 config.json 的目录 + 默认模型）。

    前端用它标注下拉可用性：未部署的模型选项置灰禁用，避免选了又静默回退。
    """
    local = Path(__file__).resolve().parent.parent.parent / settings.reranker_local_dir
    base = local.parent
    deployed: list[str] = []
    if base.exists():
        for p in base.iterdir():
            if p.is_dir() and (p / "config.json").exists():
                deployed.append(p.name)
    default = Path(_default_model_name).name if _default_model_name else settings.reranker_model_name
    if default and default not in deployed:
        deployed.insert(0, default)
    return {"deployed": sorted(deployed), "default": default}


@app.post("/rerank", response_model=RerankResponse)
async def rerank(req: RerankRequest):
    if model is None:
        raise HTTPException(status_code=503, detail="模型未加载")
    try:
        m = _resolve_request_model(req.model)
        scores = m.predict(req.pairs).tolist()
        return {"scores": [_sigmoid(s) for s in scores]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
