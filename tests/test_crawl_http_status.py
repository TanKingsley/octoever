"""HTTP / CDN 状态码 → 人话（`fetcher._STATUS_TABLE`）测试。

**病根**：失败样本与运行日志只印 `HTTP 521`。520–526 **不是 RFC 状态码**，是 Cloudflare 体系
（阿里云 ESA、部分国产 CDN 兼容）的**回源失败**自定义码 —— 共同语义是「CDN 边缘节点已收到请求，
但在回源访问源站阶段出错」，故障在**对方站点侧**。用户拿到一个光秃秃的三位数字，既不知道是什么、
也不知道该不该重试、该找谁。

必须守住的四条（顺序即重要性）：

1. **未知码回落裸码**：查不到 → `HTTP 456`，与改动前逐字节一致（新增/私有码不会变成空白）；
2. **非数字入参不抛错**：`None` / `""` / `"abc"` 都不许把日志/诊断路径打挂（fail-open）；
3. **短标签单行**：要进 WARN/INFO 日志与失败样本（一页一行），绝不能带换行；
4. **纯展示**：本表不参与任何判断分支 —— 404/410（翻页到底）、403/429（反爬计数）的既有语义
   （见 `tests/test_crawl_engine.py`）一律不受影响。
"""

import asyncio

import pytest

from octoever.crawl.engine import run_crawl
from octoever.crawl.fetcher import (_STATUS_TABLE, http_status_hint, http_status_label,
                                    http_status_text)
from octoever.crawl.preview_diagnosis import diagnose_zero_hits

# 用户报的那批：CDN 回源类（非标），必须全部有中文标签
_CDN_CODES = (520, 521, 522, 523, 524, 525, 526)


# ── 表本身 ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("code", _CDN_CODES)
def test_cdn_codes_are_translated(code):
    """520–526 是本特性的动因，一个都不能缺。"""
    text, advice = _STATUS_TABLE[code]
    assert text and advice
    assert http_status_text(code) == text


@pytest.mark.parametrize("code,row", sorted(_STATUS_TABLE.items()))
def test_table_rows_are_well_formed(code, row):
    """每行两列都是非空单行字符串 —— 空标签会让日志出现 `HTTP 521 · ` 这种断尾。"""
    text, advice = row
    assert isinstance(text, str) and text.strip(), f"{code} 缺短标签"
    assert isinstance(advice, str) and advice.strip(), f"{code} 缺排查建议"
    assert "\n" not in text and "\n" not in advice, f"{code} 文案含换行，会打乱单行日志"


def test_label_shape():
    """`HTTP 521 · 源站…`：分隔符是 ` · `，标签自身可带一对括号（不套娃）。"""
    assert http_status_label(521) == "HTTP 521 · 源站 Web 服务未启动（连接被拒）"


def test_label_unknown_code_falls_back_to_bare_code():
    """表外码回落裸码 —— 与改动前逐字节一致（这是最要紧的一条回归）。"""
    assert http_status_label(456) == "HTTP 456"
    assert http_status_label(999) == "HTTP 999"
    assert http_status_text(456) == ""
    assert http_status_hint(456) == ""


@pytest.mark.parametrize("bad", [None, "", "abc", object()])
def test_illegal_input_never_raises(bad):
    """非数字入参 fail-open：绝不抛错（诊断路径不能被一个坏状态码打挂）。"""
    assert isinstance(http_status_label(bad), str)
    assert isinstance(http_status_hint(bad), str)


def test_string_code_is_accepted():
    """诊断侧拿到的是正则捕获组（**字符串**），必须能查表。"""
    assert http_status_text("521") == http_status_text(521)
    assert "源站 Web 服务未启动" in http_status_hint("521")


def test_hint_carries_actionable_advice():
    """完整人话 = 短标签 + 建议；521 的关键信息是「重试无用」。"""
    h = http_status_hint(521)
    assert "源站 Web 服务未启动" in h
    assert "重试无用" in h
    assert http_status_hint(525).endswith("重试无用")


# ── 引擎出口：失败样本 / 日志 ──────────────────────────────────────────────

_LIST = ('<html><body><ul>'
         '<li class="item"><a href="/a">甲</a></li>'
         '<li class="item"><a href="/b">乙</a></li></ul></body></html>')


class _Spy:
    """列表页 200，详情页统一回 `status`（默认 521）。"""

    def __init__(self, status=521):
        self.status = status
        self.mapping = {
            "https://example.com/robots.txt": (404, ""),
            "https://example.com/list": (200, _LIST),
            "https://example.com/a": (status, ""),
            "https://example.com/b": (status, ""),
        }

    async def fetch(self, url):
        return self.mapping.get(url, (404, ""))


def _src():
    return {
        "id": "cs_statustest", "name": "状态码文案测试源", "status": "approved", "enabled": True,
        "type": "list_page", "seeds": ["https://example.com/list"],
        "allowed_domains": ["example.com"], "respect_robots": True,
        "user_agent": "OctoEverDataBot/1.0",
        "fetch": {"rate_per_min": 0, "timeout": 5, "proxy": "", "retry": 1},
        "parse": {"selector": "li.item a", "content_selector": ".detail", "pagination": ""},
        "raw_retention_days": 7,
    }


def test_engine_failure_sample_and_log_use_human_text(tmp_path):
    """详情页 521 → 失败样本 reason 与 WARN 日志都不再是裸 `HTTP 521`。"""
    stats: dict = {}
    logs: list[str] = []
    items = asyncio.run(run_crawl(_src(), fetcher=_Spy(521), raw_root=tmp_path,
                                  tenant_id="default", stats=stats,
                                  emit_log=lambda lv, msg: logs.append(f"{lv} {msg}")))

    assert items == [], "521 页不该产出条目"
    reasons = [f["reason"] for f in stats.get("failed_urls", [])]
    assert reasons, "失败样本必须有 521 记录（否则本条断言形同虚设）"
    assert all(r == "HTTP 521 · 源站 Web 服务未启动（连接被拒）" for r in reasons), reasons
    assert any("源站 Web 服务未启动" in line for line in logs), logs


def test_engine_unknown_status_keeps_bare_code(tmp_path):
    """表外码（如 456）→ 失败样本仍是裸 `HTTP 456`，与改动前逐字节一致。"""
    stats: dict = {}
    asyncio.run(run_crawl(_src(), fetcher=_Spy(456), raw_root=tmp_path,
                          tenant_id="default", stats=stats))
    reasons = [f["reason"] for f in stats.get("failed_urls", [])]
    assert reasons
    assert all(r == "HTTP 456" for r in reasons), reasons


# ── 单发出口：预览零命中诊断 ───────────────────────────────────────────────

def test_diagnosis_uses_full_hint():
    """预览诊断是单发位置 → 放完整人话（含建议）。"""
    out = diagnose_zero_hits(stats={"fetched": 3}, logs=["WARN 列表页抓取失败 http://x/ : HTTP 521"])
    assert out["kind"] == "blocked"
    assert "源站 Web 服务未启动" in out["message"]
    assert "重试无用" in out["message"]


def test_diagnosis_unknown_code_unchanged():
    """表外码的诊断文案与改动前逐字节一致（默认零回归）。"""
    out = diagnose_zero_hits(stats={"fetched": 3}, logs=["WARN 列表页抓取失败 http://x/ : HTTP 456"])
    assert out["message"] == "目标页请求失败（HTTP 456），未能拿到可解析内容。请核对种子 URL"


def test_diagnosis_still_reads_new_log_shape():
    """引擎现在写的是 `HTTP 521 · 源站…` —— 诊断侧的正则必须仍能捕获到码。"""
    out = diagnose_zero_hits(
        stats={"fetched": 3},
        logs=["WARN 列表页抓取失败 http://x/ : HTTP 521 · 源站 Web 服务未启动（连接被拒）"])
    assert "源站 Web 服务未启动" in out["message"]
