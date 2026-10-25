"""ASR 侧车的**唯一**服务端转发实现 —— 语音输入那一跳的公共体。

## 为什么有这一层（2026-10-25）

原本这段逻辑整块长在 `routes_agent.py::transcribe` 里，挂在 `/api/v1/agent/asr`。
数据问答 / RAG 的输入框也要语音输入，而门户的租户**完全可以只开通 data 模块**
（`require_module("agent")` 会回 403 「模块未开通：智能调度」）⇒ 需要一条
**平台级**路径 `/api/v1/asr`（只要求登录，无模块闸）。

⇒ 转发实现抽到这里，两条路由共用：
    · `POST /api/v1/agent/asr`（智能调度，`_GATE` 随模块开关）
    · `POST /api/v1/asr`（平台级，只要求登录）

🔴 **抽出的是实现，不是闸门**：模块闸由各路由自己的 `dependencies=` 决定，
⛔ 别在这里加任何 `Depends`（加了就等于给平台级那条偷偷上了门）。
🔴 **也⛔ 别让两条路由各写一份**：侧车的"格式不对就 400"是一条判据，
实现副本一多，"改一处漏一处"就会变成**两条行为不同的端点**——而两边都只是
"语音有时能用有时不能用"，没有任何闸门看得见。

§为什么要有这一跳、§为什么逐字节转发、§状态码为什么原样透传 —— 三段理由
仍然写在 `routes_agent.py::transcribe` 的 docstring 里（那是这条链路的知识源头，
⛔ 别搬走成"这里才是文档"；这里只负责实现）。
"""
from __future__ import annotations

import logging

import httpx
from fastapi import HTTPException

logger = logging.getLogger(__name__)


async def forward_asr(raw: bytes) -> dict:
    """把一段 WAV 字节**原样**转发给 ASR 侧车，返回侧车的 JSON 体。

    错误面（三种，前端要分得清，⛔ 别糊成一个 500）：
      · 400 空请求体 —— 本层自己判（浏览器录了个 0 字节）；
      · 503 连不上侧车 —— 本层自己判，`detail` 里带地址（"没起"与"格式错"处置相反）；
      · 侧车 ≥400（模型未就绪 / 音频格式不对）—— **码与 `detail` 原样透传**。
    """
    from ..config import settings

    if not raw:
        raise HTTPException(status_code=400, detail="没收到音频数据")

    url = settings.asr_service_url.rstrip("/") + "/asr"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60)) as client:
            r = await client.post(url, content=raw,
                                  headers={"Content-Type": "audio/wav"})
    except httpx.HTTPError as e:
        # ⚠️ 侧车**没在运行**会走到这里（不是 503、是连接被拒）——
        # 这正是"语音输入不可用"最常见的一种，必须说清是哪个地址连不上。
        logger.warning("语音转写失败：连不上 ASR 侧车 %s（%s）", url, e)
        raise HTTPException(
            status_code=503,
            detail=f"语音服务没在运行（连不上 {url}）。请确认 ASR 侧车已启动。",
        ) from e

    if r.status_code >= 400:
        # 🔴 用侧车那句 `detail`：它本来就是给孩子看的人话（"音频格式不对：收到 8000Hz/…"）。
        try:
            detail = r.json().get("detail") or ""
        except ValueError:
            detail = ""
        raise HTTPException(status_code=r.status_code,
                            detail=detail or f"语音转写失败（HTTP {r.status_code}）")

    body = r.json()
    logger.info("🎙️ 语音转写：%s 秒音频 → %d 字（%.0fms）",
                body.get("duration_s"), len(body.get("text") or ""),
                body.get("elapsed_ms") or 0)
    return body
