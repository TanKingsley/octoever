"""ASR 侧车（`src/octoever/asr_service.py`）—— 只测**不需要模型**的那几层。

为什么不测识别质量：本服务的价值不在"认得准不准"（那是模型的事，且**真实语音零验证**，
见 `docs/archive/agent-voice-input-probe-record.md` §6），而在它把**三类静默故障**挡在门口：

1. **格式不对**（采样率/声道/位宽）—— 服务端**刻意不重采样**。若这里宽容，
   "格式不对"就从一个入口故障降级成"识别结果莫名其妙变差"，那是全链路最难查的一类问题。
   ⇒ 所以这里测的是**它会拒绝**，而不是"它能转写"。
2. **没就绪就给流量** —— 权重载入要 1.0s，进程起来了不等于能干活 ⇒ `/asr` 必须 503，
   且 `/health` 要说得出**是哪一步坏的**（`load_recognizer` 失败会被 lifespan **吞掉**，
   这是刻意的：抛出去进程就起不来，探针只会看到 connection refused，看不出原因）。
3. **SenseVoice 的 `<|...|>` 标签流进对话** —— 当前选定的 paraformer 不吐标签，
   但模型是**可配项**（`BUILDERS`）⇒ 一旦换回 SenseVoice，标签会**静默**混进用户输入。

⚠️ 本文件**不 import sherpa_onnx**（模块级 import 也在被测文件里被刻意推迟到函数内）。
   载入路径只测**它怎么失败**（目录不存在 / 模型名不认识），不测它怎么成功。

本仓铁律：**没红的用例是空用例** ⇒ 下面 `MUTATIONS` 每条都配了对应用例。

⚠️ `MUTATIONS` 里的文件路径**必须写全字面量**，⛔ 不能抽成 `SRC = "..."` 复用 ——
`scripts/mutate.py` 是用 `ast.literal_eval` 读这张表的，模块级变量它解不开，
整份清单会以 `ValueError: malformed node or string` 直接读不出来。**这是故意的**：
清单不许求值，也不许 import 任何东西。
"""

from __future__ import annotations

import asyncio
import io
import wave

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import octoever.asr_service as asr
from octoever.config import settings

# ---------------------------------------------------------------------------
# 装置
# ---------------------------------------------------------------------------

def _wav_bytes(samples: bytes, rate: int = 16000, channels: int = 1, width: int = 2) -> bytes:
    """按参数造一段 WAV 字节流 —— 让"格式不对"的用例能**精确**地只错一个维度。"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(samples)
    return buf.getvalue()


def _ramp(n: int = 1600) -> bytes:
    """0,1,2,…,n-1 的 int16 斜坡 —— 逐样本可查，用来验证缩放**没被静默改掉**。"""
    return np.arange(n, dtype=np.int16).tobytes()


@pytest.fixture(autouse=True)
def _asr_globals_isolated():
    """`recognizer` / `_load_error` 是**模块级可变全局**，且被 lifespan 直接赋值。

    ⚠️ `monkeypatch.setattr` 管不住它（lifespan 里是 `global` 赋值，不是属性写），
    所以手工存档还原 —— 否则一条用例把 recognizer 置成假对象，后面所有用例跟着变。
    """
    saved = (asr.recognizer, asr._load_error)
    yield
    asr.recognizer, asr._load_error = saved


def _enter_lifespan() -> None:
    """跑一遍启动预热（同步包装，免得整个文件上 asyncio 插件）。"""
    async def run() -> None:
        async with asr.lifespan(None):
            pass

    asyncio.run(run())


def _client() -> TestClient:
    """🔴 **不带 `with`** —— 就是不进 lifespan。

    进了的话每次 `TestClient` 都会真的尝试载入模型（机器上真装了模型时**会成功**，
    于是"未就绪"这一类用例在别人机器上变成"已就绪"，红成一片）。
    ⇒ 就绪态一律由用例自己摆（`_enter_lifespan` 或直接赋值），不靠环境。
    """
    return TestClient(asr.app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# 格式闸门：只认 16k / 单声道 / PCM16
# ---------------------------------------------------------------------------

def test_decode_wav_rejects_empty_body():
    """空请求体：必须是**说得出原因**的 400，⛔ 不能落到「不是合法的 WAV」那个笼统分支。

    变异 M1：`if not data:` 恒假 ⇒ 空 bytes 会在 `wave.open` 里炸，
    报出来的话变成「不是合法的 WAV」—— 状态码一样是 400，**只有断言 detail 才看得见**。
    """
    with pytest.raises(HTTPException) as ei:
        asr.decode_wav(b"")
    assert ei.value.status_code == 400
    assert "请求体为空" in ei.value.detail


def test_decode_wav_rejects_non_wav():
    with pytest.raises(HTTPException) as ei:
        asr.decode_wav(b"this is definitely not a wav file")
    assert ei.value.status_code == 400
    assert "不是合法的 WAV" in ei.value.detail


def test_decode_wav_rejects_wrong_rate():
    """8k 是最容易混进来的一种（很多录音端默认 8k/16k 二选一）。

    变异 M2：格式判断去掉 ⇒ 8k 被当 16k 解，**时长算错一半、识别结果全糊**，
    而且不报任何错。
    """
    with pytest.raises(HTTPException) as ei:
        asr.decode_wav(_wav_bytes(_ramp(800), rate=8000))
    assert ei.value.status_code == 400
    assert "8000Hz" in ei.value.detail and "16000Hz" in ei.value.detail


def test_decode_wav_rejects_stereo():
    with pytest.raises(HTTPException) as ei:
        asr.decode_wav(_wav_bytes(_ramp(1600), channels=2))
    assert ei.value.status_code == 400
    assert "2声道" in ei.value.detail


def test_decode_wav_rejects_8bit():
    with pytest.raises(HTTPException) as ei:
        asr.decode_wav(_wav_bytes(bytes(range(256)) * 4, width=1))
    assert ei.value.status_code == 400
    assert "8bit" in ei.value.detail


def test_decode_wav_scales_int16_to_unit_float():
    """int16 → [-1,1) 的 float32。⚠️ 除以 32768 而不是 32767（对称、不会溢出到 1.0）。

    变异 M3：`/ 32768.0` 改成别的 ⇒ 振幅差 4~5 个数量级，模型只能听出一片噪声，
    **不报错、只是结果越来越差** —— 正是本服务最想避免的那种失败。
    """
    samples, duration_s = asr.decode_wav(_wav_bytes(_ramp(1600)))
    assert samples.dtype == np.float32
    assert len(samples) == 1600
    assert float(samples[1000]) == 1000 / 32768.0
    assert float(samples.max()) < 1.0
    assert duration_s == 0.1  # 1600 / 16000


# ---------------------------------------------------------------------------
# 文本清洗
# ---------------------------------------------------------------------------

def test_clean_text_strips_sensevoice_tags():
    """SenseVoice 的正文前缀。⚠️ 换模型会把它带回来 ⇒ 这层防御**不是死代码**。

    变异 M4：`clean_text` 直接 `return text.strip()` ⇒ 四个标签原样进输入框。
    """
    assert asr.clean_text("<|zh|><|NEUTRAL|><|Speech|><|withitn|>你好，世界") == "你好，世界"


def test_clean_text_leaves_plain_text_alone():
    """对照组：只有标签那条用例红，这条必须一直绿（否则说明剥离逻辑在乱改正文）。"""
    assert asr.clean_text("  你好，世界  ") == "你好，世界"


def test_clean_text_of_tags_only_is_empty():
    """纯标签 ⇒ 空串（调用方据此判 `empty=true`，⛔ 不能把标签当成"识别到内容"）。"""
    assert asr.clean_text("<|zh|><|NEUTRAL|>") == ""


# ---------------------------------------------------------------------------
# 就绪面
# ---------------------------------------------------------------------------

def test_load_recognizer_rejects_unknown_kind(monkeypatch):
    """模型名打错：必须**当场列出可选项**，而不是 KeyError/NoneType 那种没信息的失败。"""
    monkeypatch.setattr(settings, "asr_model_kind", "whisper-large")
    with pytest.raises(ValueError, match="paraformer"):
        asr.load_recognizer()


def test_load_recognizer_missing_dir(monkeypatch):
    monkeypatch.setattr(settings, "asr_local_dir", "data/models/__definitely_absent__")
    with pytest.raises(FileNotFoundError, match="模型目录不存在"):
        asr.load_recognizer()


def test_lifespan_survives_load_failure(monkeypatch):
    """🔴 载入失败**不能抛**：抛了进程起不来，编排层只会看到 connection refused，
    看不出"是模型没下载"还是"依赖没装"。⇒ 记进 `_load_error`，让 `/health` 说出来。
    """
    monkeypatch.setattr(settings, "asr_local_dir", "data/models/__definitely_absent__")
    _enter_lifespan()  # ⛔ 不抛才算通过
    assert asr.recognizer is None
    assert asr._load_error


def test_health_reports_load_failure_reason(monkeypatch):
    """`error` 必须带上**异常类型名** —— 只说"失败了"等于没说。

    变异 M5：`_load_error = f"{type(e).__name__}: {e}"` 改成置空 ⇒
    `/health` 里 `ready=false` 仍然对（所以只断言 ready 是**假绿**），
    真正丢的是"哪一步坏的"这条信息。
    """
    monkeypatch.setattr(settings, "asr_local_dir", "data/models/__definitely_absent__")
    _enter_lifespan()

    body = _client().get("/health").json()
    assert body["ready"] is False
    assert body["status"] == "unavailable"
    assert "FileNotFoundError" in body["error"]


def test_health_exposes_model_kind_and_threads():
    """换模型/改线程数的可配项要**在探针里看得见** —— 否则"改了配置没生效"没法自证。"""
    body = _client().get("/health").json()
    assert body["model_kind"] == settings.asr_model_kind
    assert body["num_threads"] == settings.asr_num_threads


def test_health_is_503_when_not_ready():
    """🔴 未就绪必须回 **503**，⛔ 不能是「200 + body 里一个 `ready:false`」。

    判据是**给谁看**：`run.sh` 与 docker-compose 的 healthcheck 天生都是 `curl -sf`
    —— 只看退出码、**不读 body**。而本服务刻意做到"载入失败也活着"⇒ 回 200 的话，
    权重根本没下载也会被判成"就绪"。**一个没人读的字段等于没有这个字段。**

    变异 M7：去掉 `response.status_code = 503` ⇒ 探针永远 200，body 一字不变。
    """
    r = _client().get("/health")
    assert r.status_code == 503
    assert r.json()["ready"] is False


def test_asr_returns_503_when_not_ready():
    """没就绪就给流量必须 503。⚠️ 与 `/health` 的 `ready=false` 是**两条**独立判据：
    探针说没就绪、接口却照收，是最常见的"探针好看、流量照灌"。

    变异 M6：`if recognizer is None:` 去掉 ⇒ 走到 `recognizer.create_stream()`，
    变成 500（未就绪被报成"服务内部错误"）。⇒ 断言码必须是 503 而不是"非 200"。
    """
    r = _client().post("/asr", content=_wav_bytes(_ramp(1600)))
    assert r.status_code == 503
    assert "未就绪" in r.json()["detail"]


def test_asr_rejects_bad_format_before_touching_the_model():
    """格式闸门必须排在**解码之前**（不是"识别失败后兜底"）。

    ⚠️ 就绪检查（503）确实在前 —— 所以这条用例塞了一个"一碰就炸"的假识别器：
    坏格式若走到了识别那一步，这里会以 500 收场，而不是 400。
    ⇒ 它证明的是**400 在 create_stream 之前就拦住了**。
    """

    class _Boom:
        def create_stream(self):  # pragma: no cover - 走到这里就是失败
            raise AssertionError("坏格式不该走到识别那一步")

    asr.recognizer = _Boom()
    r = _client().post("/asr", content=_wav_bytes(_ramp(800), rate=8000))
    assert r.status_code == 400
    assert "8000Hz" in r.json()["detail"]


# ═══════════════════════════════════════════════════════════
# 六条都打在**静默**的那几处：这一层的失败形态全都不报错，
# 只表现为"结果越来越差"或"探针看着没问题但流量灌进来"。
MUTATIONS = [
    ("M1 空体检查恒假 ⇒ 空请求落到笼统的「不是合法的 WAV」，状态码不变、**只有 detail 说明不了原因**",
     "src/octoever/asr_service.py",
     "    if not data:\n",
     "    if False:  # 变异：不做空体检查\n",
     "tests/test_asr_service.py::test_decode_wav_rejects_empty_body"),

    ("M2 格式判断去掉 ⇒ 8k/双声道/8bit 一律被当 16k 单声道解，不报错，只是**时长算错、识别全糊**",
     "src/octoever/asr_service.py",
     "    if rate != SAMPLE_RATE or channels != EXPECTED_CHANNELS or width != BYTES_PER_SAMPLE:\n",
     "    if False:  # 变异：不做格式校验\n",
     "tests/test_asr_service.py::test_decode_wav_rejects_wrong_rate"),

    ("M3 int16 缩放改错 ⇒ 振幅差 4 个数量级，模型只听到噪声，**不报错**（本服务最想避免的那类失败）",
     "src/octoever/asr_service.py",
     "    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0\n",
     "    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 1.0\n",
     "tests/test_asr_service.py::test_decode_wav_scales_int16_to_unit_float"),

    ("M4 不剥 `<|...|>` 标签 ⇒ 换回 SenseVoice 后那串标签**静默**流进用户输入框",
     "src/octoever/asr_service.py",
     '    return _TAG_RE.sub("", text).strip()\n',
     "    return text.strip()  # 变异：不剥标签\n",
     "tests/test_asr_service.py::test_clean_text_strips_sensevoice_tags"),

    ("M5 载入失败的原因不落库 ⇒ `ready=false` 照旧，但 `/health` **说不出哪一步坏的**（只剩空 error）",
     "src/octoever/asr_service.py",
     '        _load_error = f"{type(e).__name__}: {e}"\n',
     '        _load_error = ""  # 变异：不说原因\n',
     "tests/test_asr_service.py::test_health_reports_load_failure_reason"),

    ("M6 就绪检查去掉 ⇒ 未就绪被报成 500（服务内部错误），与**真的坏了**再也分不开",
     "src/octoever/asr_service.py",
     "    if recognizer is None:\n",
     "    if False:  # 变异：不做就绪检查\n",
     "tests/test_asr_service.py::test_asr_returns_503_when_not_ready"),

    ("M7 探针永远回 200 ⇒ run.sh 与 compose 的 `curl -sf` 在**模型没下载**时也判成就绪",
     "src/octoever/asr_service.py",
     "    if not ready:\n        response.status_code = 503\n",
     "    if False:  # 变异：未就绪也回 200\n        response.status_code = 503\n",
     "tests/test_asr_service.py::test_health_is_503_when_not_ready"),
]
