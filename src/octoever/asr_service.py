"""
独立 ASR 微服务 —— 语音输入转写（sherpa-onnx，⛔ 不依赖 torch）。

启动方式
    python -m octoever.asr_service
    uvicorn octoever.asr_service:app --host 0.0.0.0 --port 8003

    # 🔴 线程数必须在**进程启动前**用环境变量钉死，见下方 §线程。
    OMP_NUM_THREADS=4 python -m octoever.asr_service

API
    GET  /health     就绪探针：`ready=true` 表示权重已载入、可以接流量
    POST /asr        16k/mono/pcm16 WAV 字节流 → 文本

为什么是独立进程 + 为什么⛔ 不用 torch
--------------------------------------
2026-10-07 实测（见 `docs/archive/agent-voice-input-probe-record.md`）：
· torch 什么都不干就占 **494.9MB**，onnxruntime 只要 **28.8MB** ⇒ 换掉 torch 是数量级差别；
· 选定 `paraformer-zh-small` 稳态 **225.1MB**（torch 同任务 1788.6MB）。
⚠️ 容器 memory limit 要照**峰值**给（torch 侧峰值是稳态的 1.7 倍），否则启动瞬间 OOM。

§线程
-----
🔴 实测：载入模型之后 `torch.set_num_threads()` **会失效**（读回 4，再 set 还是 4），
而干净进程里同一个调用是好的。⇒ 线程数**只能**在进程启动前用 `OMP_NUM_THREADS`
之类的环境变量定，⛔ 别指望运行时改。本服务的 `settings.asr_num_threads` 只传给
sherpa 的 `num_threads`，它是"上限"不是"保底"。

音频格式
--------
**只收 16k / 单声道 / PCM16 的 WAV**，服务端**不做任何重采样或转码**。
前端负责产出这个格式（浏览器侧录音直接输出 16k 单声道），这样"格式不对 ⇒ 识别静默崩坏"
这**一整类**问题在入口就被挡掉，而不是靠运气。格式不符 ⇒ **400 + 人话**，⛔ 不静默转码。
"""

from __future__ import annotations

import io
import logging
import re
import time
import wave
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel

from .config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("octoever.asr")

# SenseVoice 会在正文前吐 `<|yue|><|NEUTRAL|><|Speech|><|withitn|>` 这串标签。
# 选定的 paraformer ⛔ 不吐标签，但模型是**可配项**（见 BUILDERS）⇒ 防御性剥掉，
# 否则一旦换回 SenseVoice，标签会**静默**流进对话。
_TAG_RE = re.compile(r"<\|[^|]*\|>")

# 换模型 = 改这里一行 + 换数据目录，⛔ 不需要另造一套配置结构。
# 三元组 = (工厂方法名, 第一个参数名, 额外 kwargs)。⚠️ 三个工厂的**第一个参数名不一样**：
# from_paraformer 叫 `paraformer`，from_sense_voice / from_zipformer_ctc 叫 `model`。
BUILDERS: dict[str, tuple[str, str, dict[str, Any]]] = {
    "paraformer": ("from_paraformer", "paraformer", {}),
    "sense_voice": ("from_sense_voice", "model", {"use_itn": True, "language": "zh"}),
    "zipformer_ctc": ("from_zipformer_ctc", "model", {}),
}

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2
EXPECTED_CHANNELS = 1


# ---------------------------------------------------------------------------
# 模型加载（启动预热，⛔ 不做懒加载）
# ---------------------------------------------------------------------------

recognizer: Any = None
_load_error: str = ""


def _resolve_dir() -> Path:
    """模型目录：相对仓根解析（与 reranker 的 `reranker_local_dir` 同口径）。"""
    return Path(__file__).resolve().parent.parent.parent / settings.asr_local_dir


def _find_files(md: Path) -> tuple[Path, Path]:
    """在模型目录里找 onnx 与 tokens.txt。优先 int8 —— fp32 体积大近 4 倍，没有理由用。"""
    if not md.is_dir():
        raise FileNotFoundError(f"模型目录不存在: {md}")
    onnx = sorted(md.rglob("*.onnx"), key=lambda p: (".int8." not in p.name, len(str(p))))
    tokens = sorted(md.rglob("tokens.txt"))
    if not onnx or not tokens:
        raise FileNotFoundError(
            f"{md} 里找不到 {'*.onnx' if not onnx else ''}{' tokens.txt' if not tokens else ''}"
        )
    return onnx[0], tokens[0]


def load_recognizer() -> Any:
    kind = settings.asr_model_kind
    if kind not in BUILDERS:
        raise ValueError(f"未知 asr_model_kind={kind!r}，可选：{', '.join(BUILDERS)}")
    factory, argname, extra = BUILDERS[kind]
    md = _resolve_dir()
    onnx, tokens = _find_files(md)

    import sherpa_onnx  # 只在这里 import：模块级 import 会让"缺依赖"变成"整个进程起不来"

    logger.info(f"正在加载 ASR 模型: {kind} · {onnx.name} · threads={settings.asr_num_threads}")
    t0 = time.time()
    rec = getattr(sherpa_onnx.OfflineRecognizer, factory)(
        **{argname: str(onnx), "tokens": str(tokens), "num_threads": settings.asr_num_threads},
        **extra,
    )
    logger.info(f"✅ ASR 模型加载成功（{time.time() - t0:.2f}s）")
    return rec


# ---------------------------------------------------------------------------
# 音频解码
# ---------------------------------------------------------------------------

def decode_wav(data: bytes) -> tuple[np.ndarray, float]:
    """WAV 字节 → (float32 波形, 秒)。⛔ 只认 16k/单声道/PCM16，其余一律 400。

    这里**刻意不宽容**：服务端做重采样/转码会把"格式不对"从入口故障降级成
    "识别结果莫名其妙变差"——那是最难查的一类问题。宁可在门口报错。
    """
    if not data:
        raise HTTPException(status_code=400, detail="请求体为空：需要一个 16k/单声道/PCM16 的 WAV")
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            rate, channels, width, frames = (
                w.getframerate(),
                w.getnchannels(),
                w.getsampwidth(),
                w.getnframes(),
            )
            raw = w.readframes(frames)
    except wave.Error as e:
        raise HTTPException(
            status_code=400,
            detail=f"不是合法的 WAV（{e}）。只接受 16k/单声道/PCM16 的 WAV",
        ) from e

    if rate != SAMPLE_RATE or channels != EXPECTED_CHANNELS or width != BYTES_PER_SAMPLE:
        raise HTTPException(
            status_code=400,
            detail=(
                f"音频格式不对：收到 {rate}Hz/{channels}声道/{width * 8}bit，"
                f"只接受 {SAMPLE_RATE}Hz/{EXPECTED_CHANNELS}声道/PCM16。"
                "服务端不做重采样 —— 请在录音端产出 16k 单声道 WAV。"
            ),
        )

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return samples, round(len(samples) / rate, 3)


def clean_text(text: str) -> str:
    """剥掉 `<|...|>` 标签（见 _TAG_RE 的说明）。"""
    return _TAG_RE.sub("", text).strip()


# ---------------------------------------------------------------------------
# FastAPI 应用
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: Any) -> Any:
    """启动即预热。🔴 权重载入完成前 uvicorn 不开端口 ⇒ 天然满足"禁止懒加载"。

    载入失败 **不抛**（抛了进程就起不来，探针只会看到 connection refused，看不出原因）：
    改为记 `_load_error` + `ready=false`，让 `/health` 能**说出**是哪一步坏的。
    """
    global recognizer, _load_error
    try:
        recognizer = load_recognizer()
    except Exception as e:  # noqa: BLE001 —— 载入失败必须让服务起得来并**说清原因**
        _load_error = f"{type(e).__name__}: {e}"
        logger.error(f"❌ ASR 模型加载失败：{_load_error}")
    yield


app = FastAPI(title="OctoEver ASR", version="1.0.0", lifespan=lifespan)


class AsrResponse(BaseModel):
    text: str
    duration_s: float      # 音频时长
    elapsed_ms: int        # 本次识别耗时（用于在**部署机器**上实测延迟，别拿 macOS 的数外推）
    empty: bool            # 🔴 识别为空**显式给**：静默返回空串会让调用方以为"识别成功但没内容"
    model_kind: str


@app.get("/health")
async def health(response: Response) -> dict[str, Any]:
    """就绪探针。🔴 **未就绪回 503**（body 照旧，原因在 `error` 里）。

    为什么用状态码、而不是"永远 200 + body 里一个字段"：所有下游的健康检查天生都是
    `curl -sf`（**只看退出码、不读 body**）—— `run.sh` 与 docker-compose 的 healthcheck
    都是这个形状。而本服务**刻意在载入失败时活着**（见 lifespan），
    矛盾就出在这里：模型根本没下载，`curl -sf` 也照样成功 ⇒ 被判成"就绪"。
    这是标准的假绿 —— 一个没人读的字段等于没有这个字段。
    """
    ready = recognizer is not None
    if not ready:
        response.status_code = 503
    return {
        "status": "ok" if ready else "unavailable",
        "ready": ready,
        "model_kind": settings.asr_model_kind,
        "model_dir": str(_resolve_dir()),
        "num_threads": settings.asr_num_threads,
        "error": _load_error,
    }


@app.post("/asr", response_model=AsrResponse)
async def asr(request: Request) -> AsrResponse:
    """裸 WAV 字节流（`Content-Type: audio/wav`）→ 文本。

    用裸 body 而不是 multipart：调用方是浏览器 `fetch(url, {body: blob})`，
    不需要 multipart 那层封装，也省掉一次解析。
    """
    if recognizer is None:
        raise HTTPException(
            status_code=503,
            detail=f"ASR 模型未就绪：{_load_error or '仍在加载'}",
        )

    samples, duration_s = decode_wav(await request.body())
    t0 = time.perf_counter()
    stream = recognizer.create_stream()
    stream.accept_waveform(SAMPLE_RATE, samples)
    recognizer.decode_stream(stream)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    text = clean_text(stream.result.text)
    if not text:
        # ⚠️ 空结果是**合法**的（用户没说话/静音），但必须让调用方看得见，
        # 而不是拿到一个空串去猜"是没识别到还是服务坏了"。
        logger.info(f"识别为空（音频 {duration_s}s，耗时 {elapsed_ms}ms）")
    return AsrResponse(
        text=text,
        duration_s=duration_s,
        elapsed_ms=elapsed_ms,
        empty=not text,
        model_kind=settings.asr_model_kind,
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=settings.asr_port)
