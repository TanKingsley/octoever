"""独立 Embedding 侧车服务（默认 :8004）。

与 `reranker_service.py` 同一部署形态：独立进程加载模型，主应用按 HTTP 调用。
只提供 `文本 → 向量`，不持有任何向量库。

启动：
    python -m uvicorn octoever.embedding_service:app --host 0.0.0.0 --port 8004
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

from .config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("octoever.embedding")

_model: SentenceTransformer | None = None
_extra_models: dict[str, SentenceTransformer] = {}
_model_lock = threading.Lock()
_encode_sem: asyncio.Semaphore | None = None


def _resolve_model_path(model: str) -> str:
    """优先本地 `data/models/<name>`，否则交给 SentenceTransformer 从 HF 取。"""
    local = (Path(__file__).resolve().parent.parent.parent
             / "data" / "models" / Path(model).name)
    if local.exists():
        logger.info("使用本地 Embedding 模型: %s", local)
        return str(local)
    logger.info("本地模型不存在，使用 HF 模型: %s", model)
    return model


def _load(model_name: str) -> SentenceTransformer:
    path = _resolve_model_path(model_name)
    logger.info("正在加载 Embedding 模型: %s", path)
    m = SentenceTransformer(path)
    logger.info("✅ Embedding 模型加载成功: %s", model_name)
    return m


def load_model() -> SentenceTransformer:
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                _model = _load(settings.embedding_model)
    return _model


def _resolve_model(model: str | None) -> SentenceTransformer:
    name = str(model or "").strip() or settings.embedding_model
    if name == settings.embedding_model:
        return load_model()
    with _model_lock:
        m = _extra_models.get(name)
        if m is None:
            m = _load(name)
            _extra_models[name] = m
        return m


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _encode_sem
    # 默认串行 encode：并发文档重处理时 torch 内存/线程会一起冲高，容易 OOM 断连。
    _encode_sem = asyncio.Semaphore(
        max(1, int(os.getenv("EMBEDDING_MAX_CONCURRENCY", "1") or 1)))
    try:
        import torch

        torch.set_num_threads(
            max(1, int(os.getenv("EMBEDDING_TORCH_THREADS", "2") or 2)))
    except Exception:
        pass
    # 启动时把默认模型载入；/health 的 model_loaded 才有真值。
    try:
        await asyncio.to_thread(load_model)
    except Exception as e:  # noqa: BLE001 —— 未就绪时 /health 回 503
        logger.error("❌ Embedding 模型启动加载失败: %s", e)
    yield


app = FastAPI(title="OctoEver Embedding Service", lifespan=lifespan)


class EmbedRequest(BaseModel):
    texts: list[str] = Field(default_factory=list, max_length=1024)
    model: str | None = Field(default=None, max_length=255)


class EmbedResponse(BaseModel):
    vectors: list[list[float]]
    model: str
    dimension: int


@app.get("/health")
async def health():
    if _model is None:
        raise HTTPException(status_code=503, detail="Embedding 模型未加载")
    dim = int(_model.get_sentence_embedding_dimension() or 0)
    return {"status": "ok", "model_loaded": True,
            "model": settings.embedding_model, "dimension": dim}


@app.get("/models")
async def models() -> dict:
    base = (Path(__file__).resolve().parent.parent.parent
            / "data" / "models")
    deployed: list[str] = []
    if base.exists():
        for p in base.iterdir():
            if p.is_dir() and (p / "config.json").exists():
                deployed.append(p.name)
    default = Path(settings.embedding_model).name
    if default and default not in deployed:
        deployed.insert(0, default)
    return {"deployed": sorted(set(deployed)), "default": default}


@app.post("/embed", response_model=EmbedResponse)
async def embed(req: EmbedRequest):
    texts = [str(t or "") for t in (req.texts or [])]
    if not texts:
        return EmbedResponse(vectors=[], model=req.model or settings.embedding_model,
                             dimension=0)
    try:
        m = _resolve_model(req.model)
        sem = _encode_sem or asyncio.Semaphore(1)
        async with sem:
            vectors = await asyncio.to_thread(
                lambda: m.encode(
                    texts, normalize_embeddings=True, show_progress_bar=False,
                ).tolist())
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500,
                            detail=f"Embedding 失败：{str(e)[:200]}") from e
    dim = len(vectors[0]) if vectors else int(
        m.get_sentence_embedding_dimension() or 0)
    return EmbedResponse(vectors=vectors,
                         model=str(req.model or settings.embedding_model),
                         dimension=dim)
