"""平台级语音输入：`POST /api/v1/asr`（2026-10-25）。

## 为什么还要一条（`/api/v1/agent/asr` 已经在了）

数据问答 / RAG 的输入框与智能调度**共用同一个 ASR 侧车**，但调度那条挂在
`/api/v1/agent/*` 上、带 `require_module("agent")` ⇒ 只开通数据问答的空间
点麦克风会吃到 403 「模块未开通：智能调度」。门户的麦克风与智能调度没有关系，
把它绑在别人模块的开关上是**错误耦合**。

⇒ 这里再挂一条**平台级**路径。它没有模块闸（关掉数据问答后这条仍在 ——
页面里已经没有输入框了，§NON_MODULE_ROUTES 的口径同 `notifications`）：
鉴权由 `TenantMiddleware` 统一做（JWT / API Key 两种都由它在进路由前落好
`tenant_id` / `role`），⛔ 别在这层再加一个模块门。

🔴 转发实现在 `api/asr_proxy.py::forward_asr`，与 `/agent/asr` **同一份**：

- ⛔ 别在这里复制一遍 `httpx` 调用 —— 两条端点行为必须逐字节相同（侧车的
  "格式不对就 400" 只有**一个**裁判，实现副本会让它变成"有时候管用"）；
- ⛔ 也别反过来让 `/agent/asr` 改指向这条 —— 那条要**继续**随「智能调度」
  模块开关一并关闭（模块可关是这个仓库的售卖口径，不是历史包袱）。
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, UploadFile

from .asr_proxy import forward_asr

router = APIRouter(prefix="/asr", tags=["asr"])


@router.post("")
async def transcribe(audio: Annotated[UploadFile, File()]):
    """录一段 WAV（16kHz / 单声道 / PCM16）→ 转成文字。

    请求体走 `multipart/form-data` 的 `audio` 字段（与 `/agent/asr` 相同）。
    返回侧车原样的 JSON：`{"text": ..., "duration_s": ..., "elapsed_ms": ...}`。
    `text` **可以是空串** —— 那是"这段录音里没有人声"，是合法结果，⛔ 不是错误。
    """
    return await forward_asr(await audio.read())
