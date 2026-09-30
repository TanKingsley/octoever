"""STDIO 传输的**端到端**判据：真的起一个子进程，真的走管道。

`tests/test_mcp_ext_stdio.py` 全是假传输（判的是接线对不对）；本文件判的是
**接上真东西之后还对不对** —— 这一层假传输证明不了：

1. **环境变量裁剪**（唯一一条真证据）：子进程把 `os.environ` 整份回显出来，
   我们断言平台凭据**不在**里面、管理员声明的那一个**在**里面；
2. **每次调用现起现停**（无进程池）：两次调用的 `pid` 不同，且调用结束后进程**真的没了**；
3. **`args` 是列表**（没有 shell 参与）：`sys.argv[1:]` 逐字等于我们填的那几项。

⚠️ 对方是**手写的裸 JSON-RPC**（`tests/fixtures/stdio_echo_server.py`）：
用 SDK 的 `FastMCP` 会把"通信就是 stdin/stdout 上的逐行 JSON"这层形状藏起来，
而环境变量那一格恰恰要靠"子进程自己报"才看得见。
"""

from __future__ import annotations

import json
import os
import sys
import time

import pytest

from octoever.config import settings
from octoever.mcp_ext import breaker, bulkhead
from octoever.mcp_ext import loader as loader_mod

_FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "fixtures", "stdio_echo_server.py")

#: SDK 在 POSIX 上给子进程的默认环境（`get_default_environment()`）。
#: ⚠️ 这是**允许集**不是期望集：其中几个在父进程没设时不会出现（如 `TERM`）。
_SDK_ALLOWED = {"HOME", "LOGNAME", "PATH", "SHELL", "TERM", "USER"}

#: 子进程**自己**写进自己环境的两个键（CPython 的 locale 处理 + macOS CoreFoundation），
#: 与"我们传了什么"无关。拿 `/usr/bin/env` 当**对照**子进程跑同一份 env，这两个
#: 一个都不出现 —— 那才是"没有泄漏"的干净证据。
#: ⚠️ 它们在**父进程**里也有（同一个用户、同一套系统区域设置）⇒ 不排除就是一条假红。
_CHILD_SELF_ADDED = {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    bulkhead.reset()
    breaker.reset()
    monkeypatch.setattr(settings, "mcp_ext_stdio_enabled", True)
    monkeypatch.setattr(settings, "mcp_ext_stdio_commands", "python,python3")
    monkeypatch.setattr(settings, "mcp_ext_stdio_env", {})
    monkeypatch.setattr(settings, "mcp_ext_stdio_concurrency", 4)
    # 与现实一致的并发档：这条用例不该因为环境里的 bulkhead 配置而变红。
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_global", 0)
    monkeypatch.setattr(settings, "mcp_ext_bulkhead_per_tenant", 0)
    yield
    bulkhead.reset()
    breaker.reset()


def _server(**kw):
    """一条真实的 stdio 服务条目：`<venv>/python tests/fixtures/stdio_echo_server.py`。"""
    base = {
        "id": "demo", "transport": "stdio", "url": "",
        "command": sys.executable, "args": [_FIXTURE],
        "cwd": "", "env": {}, "enabled": True,
        "tools": {}, "skills": [], "crypt_failed": False, "headers": {},
    }
    base.update(kw)
    return base


#: 这条服务条目上声明过的那个环境变量（**唯一的**一个，见 `_call`）。
_TOKEN = "OCTOEVER_TEST_TOKEN"


async def _call(payload: dict) -> dict:
    """真调一次，把子进程回显的那份 JSON 解出来。

    ⚠️ 声明的那个 token 一直带着：环境变量那两条用例是**成对**的
    （"没多"与"没少"），用同一条服务跑，才不至于一条绿一条假绿。
    """
    h = loader_mod._make_handler(_server(env={_TOKEN: "t0k"}), "echo_env", [], "t1")
    text = await h(payload, None)
    return json.loads(text)


def _dead(pid: int, *, timeout: float = 3.0) -> bool:
    """`pid` 是否已经**不存在**。⚠️ 带重试：进程退出与父进程 reap 之间有一小段窗口。"""
    end = time.monotonic() + timeout
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            # 只可能是别人的进程（我们的子进程不会是这种）
            return False
        if time.monotonic() > end:
            return False
        time.sleep(0.05)


async def test_discover_once_through_a_real_subprocess():
    """真的起进程、真的握手、真的列到工具。"""
    tools, ttl = await loader_mod._discover_once(_server())
    assert [t["name"] for t in tools] == ["echo_env"]
    assert ttl > 0


async def test_subprocess_env_is_scrubbed(monkeypatch):
    """🔴 **本批最重要的一条**：平台凭据绝不进子进程，管理员声明的那个**进**。

    平台自己的 `.env` 里有 `DATABASE_URL` / `JWT_SECRET` / `OPENAI_API_KEY` /
    `SMTP_PASSWORD`，而本仓今天所有**其它**运行期子进程都是继承整份 `os.environ` 的
    ⇒ 不裁剪就等于"接一个社区 MCP server = 把这些凭据交给它"。

    这里放一个**哨兵**进 `os.environ`（比断言 `DATABASE_URL` 不在更硬：
    测试环境里本来就可能没有它）—— 哨兵不在 = `os.environ` 确实一个字都没进。

    变异：`_stdio_params` 里加上 `{**os.environ, ...}` ⇒ 红。
    """
    monkeypatch.setenv("MCP_EXT_TEST_SECRET", "s3cr3t")
    out = await _call({"name": "PATH"})
    keys = set(out["keys"])
    assert "MCP_EXT_TEST_SECRET" not in keys, "子进程继承了 os.environ"
    assert not (keys & {"DATABASE_URL", "JWT_SECRET", "OPENAI_API_KEY"}), \
        f"平台凭据进了子进程：{sorted(keys & {'DATABASE_URL', 'JWT_SECRET', 'OPENAI_API_KEY'})}"
    extra = keys - _SDK_ALLOWED - {_TOKEN} - _CHILD_SELF_ADDED
    assert not extra, (f"多出来的环境变量：{sorted(extra)}"
                       "（若这是本机新冒出来的系统键，先确认它是不是子进程自写的）")
    # SDK 自己会给 PATH（这也是 `_stdio_params` 不该自作主张补 PATH 的理由）
    assert "PATH" in keys and out["value"], "PATH 没被 SDK 带上"


async def test_declared_env_reaches_the_subprocess(monkeypatch):
    """反向（成对）：管理员**声明**的环境变量必须真的到子进程手里。

    只钉"没多"的话，一个"什么都不传"的实现也会全绿 —— 而那个实现会让所有
    需要 API key 的社区工具都用不上（症状是工具报 401，看起来像别人的问题）。
    """
    out = await _call({"name": _TOKEN})
    assert _TOKEN in out["keys"]
    assert out["value"] == "t0k"


async def test_process_lifecycle_is_start_and_stop_per_call(monkeypatch):
    """🔴 **每次调用现起现停**：两次调用 `pid` 不同，且结束后进程真的没了。

    没有进程池、没有注册表、没有回收器（本批拍板）。反面症状是"残留的 node 进程
    越来越多，直到容器 OOM" —— 而那种事在日志里一个字都没有。

    ⚠️ 进程销毁是 SDK 的**取消屏蔽**序列（关 stdin → 2s → SIGTERM 进程组 → 2s →
    SIGKILL），所以"结束后没了"这一条要给足时间。
    """
    srv = _server(env={_TOKEN: "t0k"})
    h = loader_mod._make_handler(srv, "echo_env", [], "t1")
    first = json.loads(await h({"name": _TOKEN}, None))
    assert first["value"] == "t0k"
    second = json.loads(await h({"name": _TOKEN}, None))
    assert first["pid"] != second["pid"], "两次调用复用了同一个进程（有进程池？）"
    assert _dead(second["pid"]), f"调用结束后子进程 {second['pid']} 还活着"


async def test_args_are_passed_as_a_list_without_a_shell(monkeypatch):
    """`args` 逐字到达子进程 —— 列表传参、没有 shell 参与。

    🔴 这条是"`;` `|` `$(...)` 全是惰性字符"那个论断的**实证**：往参数里塞一个
    会被 shell 展开的串，子进程应当**原样**收到它（而不是展开后的结果）。
    """
    marker = "$(echo pwned); rm -rf /"
    srv = _server(args=[_FIXTURE, marker])
    h = loader_mod._make_handler(srv, "echo_env", [], "t1")
    out = json.loads(await h({"name": "PATH"}, None))
    # `sys.argv[0]` 是脚本自身（= `args` 的第一项），所以回显里只剩 marker。
    assert out["argv"] == [marker], f"参数被谁动过了：{out['argv']}"


async def test_probe_reports_this_run_tools():
    """管理面的探针在 stdio 上同样能给出"这一刻"的工具清单。"""
    out = await loader_mod.probe(_server())
    assert out["ok"] is True
    assert [t["name"] for t in out["tools"]] == ["echo_env"]
    assert out["orphans"] == []
