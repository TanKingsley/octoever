"""③ 的 import 红线 —— MCP 工具包**绝不允许** import 业务内部实现。

**为什么这是唯一需要 AST 断言的规则。** 违反它不会有任何报错：
`from octoever.crawl.runner import start_run` 能跑通、测试也能过，但那样一来
② 的密钥校验、① 的模块闸门、`require_permission` 与审计**全部静默失效** ——
绕过了 HTTP 层就等于绕过了那一层上所有的门。这是本设计里最不报错、后果最大的
一种坏法，所以用机器钉死，而不是靠评审记住。

允许的：标准库、`httpx`（回环客户端）、`mcp*`（SDK）、`octoever.config`（读设置）、
以及包内的相对 import。其余 `octoever.*` 一律禁止。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

MCP_DIR = Path(__file__).resolve().parent.parent / "src" / "octoever" / "mcp"

#: 绝对 import 里唯一放行的 octoever 子模块。只放 `config` —— 工具需要读
#: 回环基址，而 `config` 本身不 import 任何业务模块（纯设置对象）。
_ALLOWED_OCTOEVER = {"config"}

#: 顶层包名白名单。
_ALLOWED_ROOTS = {"httpx"}


def _iter_imports(tree: ast.AST):
    """产出 (node, module_str, level, imported_names)。"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node, alias.name, 0, []
        elif isinstance(node, ast.ImportFrom):
            yield (
                node,
                node.module or "",
                node.level,
                [a.name for a in node.names],
            )


def _violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    bad: list[str] = []
    for node, module, level, names in _iter_imports(tree):
        if level:  # 相对 import —— 包内引用，安全
            # 但 `from ...x` 会爬出本包；本包最深两层（. / ..），多一层就是错
            if level > 2:
                bad.append(f"{path.name}:{node.lineno} 相对 import 层级过深 (level={level})")
            continue
        if not module:
            continue
        root = module.split(".")[0]
        if root in sys.stdlib_module_names or root in _ALLOWED_ROOTS or root == "mcp" or root == "mcp_types":
            continue
        if root == "octoever":
            sub = module.split(".")[1] if "." in module else ""
            if sub in _ALLOWED_OCTOEVER:
                continue
            bad.append(
                f"{path.name}:{node.lineno} 禁止 import 业务模块: {module}"
                f"（MCP 工具必须走 HTTP 回环，见 mcp/client.py 顶部说明）"
            )
            continue
        bad.append(f"{path.name}:{node.lineno} 未在白名单的第三方依赖: {module}")
    return bad


def test_mcp_package_exists():
    """防止测试因为目录改名而**静默通过**（一个 walk 落空的测试永远是绿的）。"""
    files = sorted(MCP_DIR.glob("*.py"))
    assert files, f"没找到 MCP 包文件：{MCP_DIR}"


def test_no_business_imports():
    """🔴 红线：mcp 包内不得出现任何业务模块 import。"""
    violations: list[str] = []
    for path in sorted(MCP_DIR.glob("*.py")):
        violations.extend(_violations(path))
    assert not violations, "MCP import 红线被违反：\n  " + "\n  ".join(violations)


def test_boundary_test_actually_catches_violation(tmp_path):
    """变异验证：往 mcp 包里塞一行业务 import，上面的检查必须变红。

    没有这条，红线测试可能因为 AST 遍历写错而**永远返回空列表** —— 那它就是个
    装饰品。这里直接把违规源码喂给同一个检查函数。
    """
    bad_file = MCP_DIR / "_boundary_probe_tmp.py"
    try:
        bad_file.write_text(
            "from octoever.crawl.runner import drain_inflight_runs\n"
            "from octoever.api.pipeline import run_query\n",
            encoding="utf-8",
        )
        found = _violations(bad_file)
    finally:
        bad_file.unlink(missing_ok=True)
    assert len(found) == 2, f"变异注入未被检出：{found}"
    assert any("crawl" in f for f in found)
    assert any("pipeline" in f for f in found)


def test_boundary_test_allows_legit_imports(tmp_path):
    """反向变异：合法 import 不许被误报（否则红线会逼着人写绕过）。"""
    ok_file = MCP_DIR / "_boundary_probe_ok_tmp.py"
    try:
        ok_file.write_text(
            "import json\n"
            "import httpx\n"
            "from mcp.server import MCPServer\n"
            "from mcp_types import ToolAnnotations\n"
            "from ..config import settings\n"
            "from .client import loopback\n",
            encoding="utf-8",
        )
        found = _violations(ok_file)
    finally:
        ok_file.unlink(missing_ok=True)
    assert not found, f"合法 import 被误报：{found}"
