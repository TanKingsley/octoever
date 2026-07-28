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
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from sentence_transformers import CrossEncoder

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("octoever.reranker")


# ---------------------------------------------------------------------------
# 模型加载
# ---------------------------------------------------------------------------

def _resolve_model_path() -> str:
    """解析模型路径：优先本地目录，否则从 HF Hub 下载。"""
    from .config import settings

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


@asynccontextmanager
async def lifespan(app: Any) -> Any:
    global model
    model = load_model()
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


class RerankResponse(BaseModel):
    scores: list[float]


@app.get("/health")
async def health():
    return {"status": "ok", "model_loaded": model is not None}


@app.post("/rerank", response_model=RerankResponse)
async def rerank(req: RerankRequest):
    if model is None:
        raise HTTPException(status_code=503, detail="模型未加载")
    try:
        scores = model.predict(req.pairs).tolist()
        return {"scores": scores}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
