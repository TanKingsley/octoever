"""语音输入的**主进程那一跳** —— 两条路径、同一份实现：

    `POST /api/v1/agent/asr`（`routes_agent.py::transcribe`，随 agent 模块开关）
    `POST /api/v1/asr`      （`routes_asr.py::transcribe`，平台级，无模块闸 —— 2026-10-25）
    ⇒ 转发体都在 `api/asr_proxy.py::forward_asr`（🎙️ **唯一**一份，⛔ 别复制第二份）。


为什么这一跳必须存在（⛔ 别当它是"多此一举的中转"）：侧车绑 `127.0.0.1:8003` 且**没有鉴权**，
浏览器**结构上够不着它** —— 原生部署是跨源（侧车没有 CORS 中间件，`audio/wav` 又不属于
CORS 安全列表 ⇒ 预检必挂），容器部署里那个端口**刻意不发布**。⇒ 只有服务端能调它。

🔴 本文件守的是**三种状态码不许被压成一种**。这条不是洁癖：前端对它们的处置**方向相反**
（"稍后再试 / 去看侧车日志" vs "录音端产出的格式不对，改前端"），压成一个码就只能显示一句
没用的"失败了"。而**每一处压缩都不影响"请求有没有成功返回"** —— 所以除了逐字断言状态码
与 `detail`，没有别的抓法：

    侧车 400（格式不对）  → 必须 400 + 侧车自己那句人话
    侧车 503（模型未就绪） → 必须 503（⛔ 不能是 500）
    侧车连不上（没起）     → 必须 503 + **带上连的是哪个地址**（本层自己判的第三种）

⚠️ 另外两条同样安静：
· **请求体逐字节转发** —— 本层要是"顺手解析一下再发"（比如改成 multipart），侧车那道格式
  闸门就变成"有时候管用"，等于没有；
· **空请求体不许打扰侧车** —— 去掉本层那道 400，流量会送到侧车，而侧车也回 400
  （「请求体为空」）⇒ **状态码一模一样**，只有 `detail` 换了个说法。这正是
  `test_asr_service.py` 里 M1 那一族的同一个形状。

⚠️ 与 `test_asr_service.py` 的分工：那份测**侧车本体**（不 import sherpa_onnx），
本份只测**主进程这一层**——不发一个真请求出去（`httpx.AsyncClient` 全换成假客户端）。

本仓铁律：**没红的用例是空用例** ⇒ 下面 `MUTATIONS` 每条都配了对应用例。
⚠️ 路径一律写**全字面量**（`scripts/mutate.py` 用 `ast.literal_eval` 读这张表，
模块级变量它解不开，整份清单会直接读不出来）。
"""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from octoever.config import settings
from octoever.main import app

TENANT = "default"
ASR_USER = "asr_proxy_user"   # ⛔ 别与别处的 `agent_user` 撞名（建用户是 UNIQUE 的）

# 侧车那几句话**逐字**抄自 `asr_service.py`（⛔ 别按自己的话复述 ——
# 这一层要证的恰恰是"原样透传"，假消息自己编的话就证不了任何东西）。
SIDECAR_EMPTY = "请求体为空：需要一个 16k/单声道/PCM16 的 WAV"
SIDECAR_BAD_FMT = "音频格式不对：收到 8000Hz/1声道/16bit，本服务只认 16000Hz/1声道/16bit"
SIDECAR_NOT_READY = "ASR 模型未就绪：仍在加载"


# ═══════════════════════════════════════════════════════════
#  装置
# ═══════════════════════════════════════════════════════════

class _FakeClient:
    """只记请求、不发出去。形状照 `test_agent_approval.py::_FakeClient`，
    但那个走 `request()`，本层用的是 `post()` —— ⛔ 别照抄签名。"""

    def __init__(self, calls: list[dict], status: int, payload: dict, exc: Exception | None, **_kw):
        self._calls, self._status, self._payload, self._exc = calls, status, payload, exc

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def post(self, url, content=None, headers=None):
        self._calls.append({"url": url, "content": content, "headers": dict(headers or {})})
        if self._exc is not None:
            raise self._exc
        return httpx.Response(self._status, json=self._payload,
                              request=httpx.Request("POST", url))


def _wire(monkeypatch, *, status: int = 200, payload: dict | None = None,
          exc: Exception | None = None) -> list[dict]:
    """把 `routes_agent` 里的 `httpx.AsyncClient` 换成假的，返回**请求记录**。

    🔴 返回的 `calls` 是好几条判据的唯一凭据：光看响应码分不清"转发成功"与
    "压根没发出去却回了个 200"。
    ⚠️ 换的是 `asr_proxy` 里的 `httpx`（转发体在那一份）—— `import httpx` 在两边
    指向**同一个模块对象**，所以换 `routes_agent.httpx` 也会跟着生效；但那等于
    依赖"两个模块恰好共享同一个对象"，改一行 import 就会**静默**失去拦截
    （假客户端没换上 ⇒ 真去连 8003 ⇒ 这台机器上碰巧有侧车就绿）。
    """
    import octoever.api.asr_proxy as P

    calls: list[dict] = []
    monkeypatch.setattr(
        P.httpx, "AsyncClient",
        lambda **kw: _FakeClient(calls, status, payload or {}, exc, **kw),
    )
    return calls


def _stub_features(monkeypatch, feats: dict):
    import octoever.utils.tenant_features as tf
    monkeypatch.setattr(tf, "get_features", lambda _tid: dict(feats))


@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-asr-proxy-0123456789"
    yield
    _config.settings.jwt_secret = ""


@pytest.fixture(autouse=True)
def _agent_on(_jwt_secret, monkeypatch):
    """每条用例都要一个**真用户**（令牌里有它）+ 模块开着。

    ⚠️ 空间能力必须**钉死**：不钉就去读真租户库，而那是环境相关的
    ⇒ 本文件会在别人机器上红成一片，且红在一个与被测行为无关的地方。
    """
    from octoever.auth.user_store import UserStore
    UserStore().create(ASR_USER, "Asr@12345", TENANT, role="analyst")
    _stub_features(monkeypatch, {"agent": True})


def _client() -> TestClient:
    from octoever.auth.jwt_handler import create_token
    return TestClient(app, headers={"Authorization": f"Bearer {create_token(ASR_USER, TENANT, 'analyst')}"})


def _post(client: TestClient, raw: bytes = b"RIFF\x00\x00WAVEfmt "):
    """走前端那条一模一样的形状：一个名叫 `audio` 的文件字段。"""
    return client.post("/api/v1/agent/asr", files={"audio": ("voice.wav", raw, "audio/wav")})


def _sidecar_url() -> str:
    return settings.asr_service_url.rstrip("/") + "/asr"


# ═══════════════════════════════════════════════════════════
#  一、逐字节转发
# ═══════════════════════════════════════════════════════════

def test_proxy_forwards_the_body_verbatim(monkeypatch):
    """🔴 请求体**逐字节**到侧车，`Content-Type` 是 `audio/wav`，回包**原样**回给浏览器。

    ⚠️ 判"逐字节"要看**侧车收到的那份**（`calls[0]["content"]`），⛔ 不能只看"回了个 200"：
    走 multipart 也一样是 200，而侧车那道格式闸门会在**别的机器**上、以**别的形式**炸
    （它解 multipart 体解不出 WAV ⇒ 400「不是合法的 WAV」，看着像录音端的锅）。
    """
    raw = bytes(range(64)) * 8
    calls = _wire(monkeypatch, status=200,
                  payload={"text": "你好，世界", "duration_s": 1.5, "elapsed_ms": 88})

    r = _post(_client(), raw)

    assert r.status_code == 200, r.text
    assert len(calls) == 1
    assert calls[0]["url"] == _sidecar_url()
    assert calls[0]["headers"]["Content-Type"] == "audio/wav"
    assert calls[0]["content"] == raw
    # 回包原样（`duration_s`/`elapsed_ms` 是前端日志与界面要用的，⛔ 别在转发层挑字段）
    assert r.json() == {"text": "你好，世界", "duration_s": 1.5, "elapsed_ms": 88}


# ═══════════════════════════════════════════════════════════
#  二、状态码三态（本文件存在的主要理由）
# ═══════════════════════════════════════════════════════════

def test_proxy_passes_sidecar_400_through(monkeypatch):
    """侧车的 **400（格式不对）** 必须原码原话回到浏览器。

    这是三种里**唯一**指向"前端该改"的那一种（浏览器侧重采样那三步出了偏差），
    所以它最不能被兜底吞掉 —— 前端拿到 400 会显示侧车那句「音频格式不对：收到 8000Hz…」，
    那正是排查需要的全部信息。

    ⚠️ 变异 M2（把闸门收成 `>= 500`）**不会**产生一个错误码：400 会掉到 `return body`，
    浏览器拿到 **200**，然后前端读 `d.text` 得到空串 ⇒ 对用户说「这段录音里没识别到内容」。
    用户于是会**再录一遍**。一个错误的成功，比一个错误码坏得多。
    """
    _wire(monkeypatch, status=400, payload={"detail": SIDECAR_BAD_FMT})

    r = _post(_client())

    assert r.status_code == 400, r.text
    assert r.json()["detail"] == SIDECAR_BAD_FMT


def test_proxy_passes_sidecar_503_through(monkeypatch):
    """侧车的 **503（模型未就绪）** 也是原码：前端据此说"稍后再试"，⛔ 不是"录音坏了"。

    变异 M3：`status_code=r.status_code` 写死成 500 ⇒ 码变了、`detail` 还是那句
    ⇒ 前端只能显示一句"转写失败"。**这一层唯一的产品产出就是那个码**，改掉它等于没接。
    """
    _wire(monkeypatch, status=503, payload={"detail": SIDECAR_NOT_READY})

    r = _post(_client())

    assert r.status_code == 503, r.text
    assert r.json()["detail"] == SIDECAR_NOT_READY


def test_proxy_reports_connect_failure_as_503_with_the_address(monkeypatch):
    """侧车**没在运行**是第三种，本层自己判：**503 + 说明连的是哪个地址**。

    ⚠️ 这一种的失败形态很容易做错成 500 —— 那与"服务内部错误"再分不开，
    而它的正确处置是"去把侧车拉起来"（`run.sh`）。地址必须写进 `detail`：
    本仓的侧车地址是**可配项**，只说"连不上"等于让运维去猜。

    变异 M4：那条 503 改成 500 ⇒ 变红。
    """
    _wire(monkeypatch, exc=httpx.ConnectError("Connection refused"))

    r = _post(_client())

    assert r.status_code == 503, r.text
    assert _sidecar_url() in r.json()["detail"]


# ═══════════════════════════════════════════════════════════
#  三、空请求体：本层自己挡，⛔ 不打扰侧车
# ═══════════════════════════════════════════════════════════

def test_proxy_rejects_empty_body_without_calling_the_sidecar(monkeypatch):
    """空音频 ⇒ 本层 400「没收到音频数据」，且**一个请求都不发**。

    🔴 为什么要断言"没发"：去掉本层那道 400，流量会送到侧车，而侧车**也回 400**
    （「请求体为空…」）⇒ **只看状态码是全绿的**，只有 `detail` 的说法变了。
    两条判据（`detail` 是本层那句 + `calls == []`）**故意各判一次**：它们抓的是
    不同的坏法（前者抓"透传了侧车的话"，后者抓"根本没拦住"）。

    变异 M5：`if not raw:` 恒假 ⇒ 变红。
    """
    calls = _wire(monkeypatch, status=400, payload={"detail": SIDECAR_EMPTY})

    r = _post(_client(), b"")

    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "没收到音频数据"
    assert calls == []


# ═══════════════════════════════════════════════════════════
#  四、闸门（新端点也必须在 `agent` 之内）
# ═══════════════════════════════════════════════════════════

def test_asr_403_when_module_disabled(monkeypatch):
    """🔴 `agent` 关闭 ⇒ 这条端点**403**，与 `/run`、`/tools` 一致（不是"只读就放行"、
    也不是"录音是本地行为"）。

    变异 M6：去掉路由上的 `dependencies=_GATE` ⇒ 变红（照收，并开始往侧车转发）。
    """
    _stub_features(monkeypatch, {"agent": False})

    r = _post(_client())

    assert r.status_code == 403, r.text


# ═══════════════════════════════════════════════════════════
#  五、平台级 `/api/v1/asr`（2026-10-25）—— 本条**就是**整批的否决判据
# ═══════════════════════════════════════════════════════════

def test_platform_asr_works_when_agent_module_disabled(monkeypatch):
    """🔴 只开通数据问答（`agent` 关）的空间，门户的麦克风必须**还能用**。

    这是本批存在的**唯一理由**：门户的输入框（数据问答 / RAG）与智能调度毫无关系，
    把它绑在 `require_module("agent")` 上是错误耦合 —— 一个只买了数据问答的租户
    点麦克风会吃到 403「模块未开通：智能调度」。
    ⇒ 判据必须**在 agent 关着的前提**下跑。⛔ 别为了"让用例好写"把它打开：
    那样这条用例在任何实现下都是绿的，等于什么都没守。

    变异 M7：`api/routes.py` 少 include 这一行 ⇒ 404（应用照常启动、导入全绿、
    掉线是**静默**的 —— 只有这条用例看得见）。
    """
    _stub_features(monkeypatch, {"agent": False, "nl2sql": True})
    calls = _wire(monkeypatch, status=200,
                  payload={"text": "你好", "duration_s": 1.0, "elapsed_ms": 3})

    r = _client().post("/api/v1/asr",
                       files={"audio": ("voice.wav", b"RIFF\x00\x00WAVEfmt ", "audio/wav")})

    assert r.status_code == 200, r.text
    assert r.json()["text"] == "你好"
    # 一并证"转发真的发出去了"，而不是本层自己编了个 200
    assert calls and calls[0]["headers"]["Content-Type"] == "audio/wav"
    assert calls[0]["content"] == b"RIFF\x00\x00WAVEfmt "


# ═══════════════════════════════════════════════════════════
# 六条都打在**安静**的那几处：这一层的失败形态全都不表现为"请求失败"，
# 而是"码变了、话变了，或压根没发出去"。
MUTATIONS = [
    ("M1 转发改成 multipart ⇒ 侧车收不到 WAV（解出「不是合法的 WAV」），而本层照样 200",
     "src/octoever/api/asr_proxy.py",
     '            r = await client.post(url, content=raw,\n'
     '                                  headers={"Content-Type": "audio/wav"})\n',
     '            r = await client.post(url, files={"audio": raw})\n',
     "tests/test_agent_asr_proxy.py::test_proxy_forwards_the_body_verbatim"),

    ("M2 错误闸门收成 `>= 500` ⇒ 侧车的 400 掉进正常路径，浏览器拿到 200 与一个没有 text 的 body",
     "src/octoever/api/asr_proxy.py",
     "    if r.status_code >= 400:\n",
     "    if r.status_code >= 500:  # 变异：把 4xx 也当成功\n",
     "tests/test_agent_asr_proxy.py::test_proxy_passes_sidecar_400_through"),

    ("M3 侧车的码不原样透传、写死 500 ⇒ 「模型未就绪」与「内部错误」再分不开",
     "src/octoever/api/asr_proxy.py",
     "        raise HTTPException(status_code=r.status_code,\n"
     '                            detail=detail or f"语音转写失败（HTTP {r.status_code}）")\n',
     "        raise HTTPException(status_code=500,\n"
     '                            detail=detail or f"语音转写失败（HTTP {r.status_code}）")\n',
     "tests/test_agent_asr_proxy.py::test_proxy_passes_sidecar_503_through"),

    ("M4 连不上侧车改回 500 ⇒ 与「服务内部错误」分不开，运维看不出该去把侧车拉起来",
     "src/octoever/api/asr_proxy.py",
     '            status_code=503,\n'
     '            detail=f"语音服务没在运行（连不上 {url}）。请确认 ASR 侧车已启动。",\n',
     '            status_code=500,\n'
     '            detail=f"语音服务没在运行（连不上 {url}）。请确认 ASR 侧车已启动。",\n',
     "tests/test_agent_asr_proxy.py::test_proxy_reports_connect_failure_as_503_with_the_address"),

    ("M5 空请求体不挡 ⇒ 流量送到侧车，侧车也回 400，**状态码一样**、只有 detail 换了说法",
     "src/octoever/api/asr_proxy.py",
     "    if not raw:\n"
     '        raise HTTPException(status_code=400, detail="没收到音频数据")\n',
     "    if False:  # 变异：不做空体检查\n"
     '        raise HTTPException(status_code=400, detail="没收到音频数据")\n',
     "tests/test_agent_asr_proxy.py::test_proxy_rejects_empty_body_without_calling_the_sidecar"),

    ("M6 新端点漏挂模块闸门 ⇒ `agent` 关掉了，这条路径照收并往侧车转发",
     "src/octoever/api/routes_agent.py",
     '@router.post("/asr", dependencies=_GATE)\n',
     '@router.post("/asr")\n',
     "tests/test_agent_asr_proxy.py::test_asr_403_when_module_disabled"),

    ("M7 平台级那条忘了挂进 `api/routes.py` ⇒ 应用照常启动、导入全绿，端点静默 404",
     "src/octoever/api/routes.py",
     "router.include_router(asr_router)\n",
     "# 变异：忘了挂平台级 /api/v1/asr\n",
     "tests/test_agent_asr_proxy.py::test_platform_asr_works_when_agent_module_disabled"),
]
