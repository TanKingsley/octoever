"""能力包的**入参规矩**（⑥ §4.2）：地板 + 天花板，都只能收紧。

| | 来源 | 粒度 | 语义 |
|---|---|---|---|
| **地板** | `tools[远端名].url_fields`（**工具级**，⑤ 就有） | 一个远端工具一次 | 这些入参是 URL ⇒ 逐个跑**内网**闸门 |
| **天花板** | `skill.rules.<参数>.hosts`（能力包级，⑥ 新增） | 每个包各自 | 这些域名之外**一律拒**（业务收窄） |

🔴 **两者取并集**（M1）。这正是与设计稿 §3.1 冲突的那一条：设计稿要求把 `url_fields`
**上移**到能力包里，而那样做的后果是 —— 管理员给同一个远端工具新建**第二个**能力包时，
只要"URL 类入参"那组表单没填，`rules` 就是空的 ⇒ **内网闸门静默消失**。
而"一个远端工具封装 N 个包"正是本层的核心动机 ⇒ 新增路径天然更容易漏。
⇒ 安全声明（地板）留在工具级，业务收窄（天花板）放能力包级。

## 🔴 本文件唯一有判别力的断言形态：**远端一次都没被调用**

「返回了拒绝文本」是**空断言** —— 一个"先拨号、拿到结果、再返回拒绝文本"的实现照样绿。
所以每个拒绝用例都用 `_run_one_tool` + 一个**记账用的 handler**，断言记账为 0。
（同一教训见 `test_mcp_ext_ssrf.py` 的模块 docstring。）

## 🔴 两句拒绝文案**必须**分得开（D5）

内网那句里有「**内网白名单**」，收窄那句里**一个「内网」字都不许有**。
混了的话，管理员会去改**内网白名单**（改错地方，而且改完还是不生效）——
它们在界面上的位置完全不同（前者在平台设置，后者在这个能力包里）。
"""

from __future__ import annotations

import asyncio

import pytest

from octoever.agent.loop import _run_one_tool
from octoever.agent.registry import ToolCtx, ToolSpec
from octoever.mcp_ext import config_store as cs
from octoever.mcp_ext import guard


def _pack(**rules):
    """造一个能力包（只要有 `rules` 就够了，别的字段 `_norm_rules` 不读）。"""
    return {"id": "a", "tool": "q", "enabled": True, "rules": rules}


def _run(pre_check, args: dict):
    """跑一次 `_run_one_tool`，返回 `(输出文本, ok, 远端是否被调用)`。"""
    calls: list[dict] = []

    async def _handler(a, _ctx) -> str:
        calls.append(a)              # 真的拨号了才会记账
        return "远端结果"

    spec = ToolSpec(name="mcp__srv__a", description="d",
                    input_schema={"type": "object"}, readonly=True,
                    handler=_handler, pre_check=pre_check)
    # ⚠️ 只回**前三个**：`_run_one_tool` 还有第 4 个 `attempts`（批 10 加重试时新加的），
    # 本文件的判据一条都不看它。
    # 🔴 **本包装曾经漏跟一次，与 `test_mcp_ext_ssrf.py::_run` 同一处伤**：批 10 把返回值
    # 从 3 元组改成 4 元组时两处都没跟 ⇒ 这些用例在**收集执行期**就
    # `ValueError: too many values to unpack` ⇒ **整个文件不执行**，
    # 而默认不跑全量 pytest ⇒ 直到批 11 才一起发现。
    # ⇒ 显式解 4 个再回 3 个（⛔ 不用 `[:3]` 切片）：切片会让"将来再加一个返回值"
    #    变成静默取前三个，而显式解包下一次改 arity 时**当场红**。
    out, ok, _ms, _attempts = asyncio.run(_run_one_tool(
        {"name": spec.name, "args": args}, [spec],
        ToolCtx(tenant_id="t_rules", username="alice"), 1, 1, lambda _e: None))
    return out, ok, bool(calls)


# ═══════════════════════════════════════════════════════════
# 1. 天花板：域名收窄
# ═══════════════════════════════════════════════════════════

def test_hosts_hit_allows_and_miss_denies():
    """**成对断言**：命中放行、不命中拒绝。

    只测"不命中 ⇒ 拒"是空用例 —— 一个"恒拒"的实现照样绿（而那等于这个工具废了）。
    变异：把 `host_rules` 那段去掉 ⇒ 前半段红（越界域名被放行）。
    """
    pc = guard.make_pre_check("srv", [], [], skill=_pack(url={"hosts": ["gov.cn"]}))
    out, ok, called = _run(pc, {"url": "https://www.gov.cn/a"})
    assert called and ok is True, "命中允许域名的调用被拦了"

    out, ok, called = _run(pc, {"url": "https://evil.example.com/a"})
    assert not called, "越界域名仍然拨号到了远端 —— 收窄形同虚设"
    assert ok is False and "本工具" in out


def test_hosts_checks_every_interpretation_of_the_value():
    """🔴 一个地址串的**每一种 host 解读**都要在允许清单里（与面 1 同口径）。

    `http://gov.cn#@evil.com/` 在 `urlsplit`（URL 规范）下是 `gov.cn`（在清单里），
    在 `extract_host`（本仓的启发式）下是 `evil.com`（不在）。
    只看一个 ⇒ 被**解析器差异**绕过 —— 这与 ⑤ 面 1 的那条是同一个坑。
    变异：收窄那半只用 `urlsplit` 的 host ⇒ 本用例红。
    """
    pc = guard.make_pre_check("srv", [], [], skill=_pack(url={"hosts": ["gov.cn"]}))
    out, ok, called = _run(pc, {"url": "http://gov.cn#@evil.com/x"})
    assert not called, "只看一个解析器的实现被绕过了"


def test_hosts_missing_host_is_denied_unlike_the_internal_gate():
    """🔴 **有意**的分歧：取不出 host 时 —— 内网闸门**放行**，收窄**拒**。

    内网闸门放行是为了"让远端去报它自己的参数错误"（那种值压根不指向内网）；
    而 `hosts` 是**允许清单**，"说不清要去哪"在清单语义下就等于**不在清单里**。
    变异：把 `_candidate_hosts(value) or [value.strip()]` 改回 `continue` ⇒ 本用例红。
    ⚠️ 反过来"统一"两处行为的人也会让本用例红 —— 那正是它存在的意义。
    """
    pc = guard.make_pre_check("srv", [], [], skill=_pack(url={"hosts": ["gov.cn"]}))
    _out, _ok, called = _run(pc, {"url": "not-a-url-at-all"})
    assert not called, "取不出 host 时收窄被判成放行了（= 清单语义下的静默放开）"


def test_hosts_also_runs_the_internal_gate():
    """🔴 **并集**：只写了 `hosts`、没写工具级 `url_fields` 的参数，**照样**过内网闸门。

    这条钉的是 M1 的并集语义。变异：`gate_fields = list(fields)`（去掉并集）⇒
    本用例红 —— 而那个实现下，管理员只要在能力包里声明了域名白名单，
    `url_fields` 那半就"看起来被接替了"，内网闸门随之只在老参数上生效。
    """
    pc = guard.make_pre_check("srv", [], [],
                              skill=_pack(url={"hosts": ["10.0.0.5"]}))  # 白名单里就有它
    out, _ok, called = _run(pc, {"url": "http://10.0.0.5/x"})
    assert not called, "声明了 hosts 的参数没走内网闸门"
    # 🔴 而且拒它的必须是**内网那句**（不是收窄那句）—— 顺序即契约：
    # 内网闸门在前，收窄在后。否则管理员看到的是"不在本工具允许的域名里"，
    # 而去改 hosts 是**改不动**这个结果的（10.0.0.5 就在 hosts 里）。
    assert "内网" in out or "环回" in out, out


def test_the_two_denial_messages_are_distinguishable():
    """🔴 D5：两句文案里**不能出现对方的特征词**。

    混了的话管理员会去改**内网白名单**（改错地方，且改完还是不生效）——
    两者在界面上的位置完全不同。
    变异：把收窄那句改成"不在本工具的内网允许域名列表里" ⇒ 本用例红。
    """
    internal = guard.make_pre_check("srv", ["url"], [])
    narrow = guard.make_pre_check("srv", [], [], skill=_pack(url={"hosts": ["gov.cn"]}))

    o1, _, _ = _run(internal, {"url": "http://10.0.0.5/x"})
    o2, _, _ = _run(narrow, {"url": "https://evil.example.com/x"})

    assert "内网白名单" in o1                       # 内网那句的落点
    assert "内网" not in o2, f"收窄那句里出现了「内网」⇒ 管理员会去改错地方：{o2}"
    assert "本工具" in o2


def test_hosts_still_allows_when_the_other_argument_is_absent():
    """没收到的参数不判（`rules` 是逐参数的，不是整调用）。"""
    pc = guard.make_pre_check("srv", [], [], skill=_pack(a={"hosts": ["gov.cn"]}))
    _o, ok, called = _run(pc, {"other": "https://evil.example.com"})
    assert called and ok is True


# ═══════════════════════════════════════════════════════════
# 2. 整调用谓词：allow_args / deny_args / max_len / one_of
# ═══════════════════════════════════════════════════════════

@pytest.mark.parametrize("skill,args,needle", [
    (_pack(url={"hosts": ["gov.cn"]}), {"url": "https://evil.com"}, "本工具"),   # 上一节
    ({"id": "a", "tool": "q", "enabled": True, "deny_args": ["token"]},
     {"q": "x", "token": "s"}, "token"),
    ({"id": "a", "tool": "q", "enabled": True, "allow_args": ["q"]},
     {"q": "x", "extra": "y"}, "extra"),
    ({"id": "a", "tool": "q", "enabled": True, "rules": {"q": {"max_len": 5}}},
     {"q": "123456"}, "过长"),
    ({"id": "a", "tool": "q", "enabled": True, "rules": {"mode": {"one_of": ["a", "b"]}}},
     {"mode": "c"}, "只能是"),
])
def test_each_rule_denies_before_any_remote_call(skill, args, needle):
    """每条规矩都必须**在拨号之前**拒绝，且拒绝文本里点出是哪个参数。

    变异：把 `loop._run_one_tool` 里 `pre_check` 挪到 `await spec.handler(...)` 之后 ⇒ 全部红。
    """
    pc = guard.make_pre_check("srv", [], [], skill=skill)
    out, ok, called = _run(pc, args)
    assert not called, f"被规矩拦下的调用仍然拨号到了远端：{args}"
    assert ok is False and needle in out, out


@pytest.mark.parametrize("skill,args", [
    ({"id": "a", "tool": "q", "enabled": True, "deny_args": ["token"]}, {"q": "x"}),
    ({"id": "a", "tool": "q", "enabled": True, "allow_args": ["q"]}, {"q": "x"}),
    ({"id": "a", "tool": "q", "enabled": True, "rules": {"q": {"max_len": 5}}}, {"q": "12345"}),
    ({"id": "a", "tool": "q", "enabled": True, "rules": {"mode": {"one_of": ["a", "b"]}}},
     {"mode": "b"}),
])
def test_each_rule_passes_on_the_happy_path(skill, args):
    """成对：合规的调用**必须放得过去**（否则那条规矩就是"这个工具废了"）。"""
    pc = guard.make_pre_check("srv", [], [], skill=skill)
    _out, ok, called = _run(pc, args)
    assert called and ok is True, f"合规调用被拦下了：{args}"


def test_rules_empty_behaves_exactly_like_no_skill():
    """🔴 `rules` 为空（含**合成出来的**空 rules）⇒ 与 ⑤ 逐字节同行为。

    这条是"⑥ 不改变老配置行为"在闸门层的落点：合成包**没有**任何收窄 ⇒
    装配出来的 `pre_check` 必须与 ⑤ 那个一模一样（只有内网闸门那道）。
    变异：给空 rules 也装一个"什么都不许"的闸门 ⇒ 红（老配置的全部调用被拦）。
    """
    nopack = guard.make_pre_check("srv", ["url"], [])
    empty = guard.make_pre_check("srv", ["url"], [], skill=_pack())
    for args in ({"url": "https://ok.example.com"}, {"url": "http://10.0.0.5/"}):
        a = _run(nopack, args)[:2]
        b = _run(empty, args)[:2]
        assert a == b, f"空 rules 改变了行为：{args} {a} vs {b}"


# ═══════════════════════════════════════════════════════════
# 3. 写入侧校验（消息给人看，所以逐条断言"说了要点"）
# ═══════════════════════════════════════════════════════════

def _cfg(skills):
    return {"enabled": True, "internal_host_allowlist": [],
            "servers": [{"id": "srv", "url": "https://mcp.example.com/mcp",
                         "enabled": True, "headers": {},
                         "tools": {"q": {"enabled": True, "data_egress": "none"}},
                         "skills": skills}]}


def _bad(skills):
    with pytest.raises(cs.ConfigError) as e:
        cs.validate(_cfg(skills))
    return str(e.value)


@pytest.mark.parametrize("skills,needle", [
    # 🔴 D6：`hosts: []` 恒为 400（两种解释都说得通，猜错的方向是静默放开）
    ([{"id": "a", "tool": "q", "rules": {"url": {"hosts": []}}}], "删掉 hosts"),
    # 同族：`one_of: []` 也一样（"什么都不许" vs "不限制"）
    ([{"id": "a", "tool": "q", "rules": {"mode": {"one_of": []}}}], "非空"),
    # 撞名 = 400（不是静默跳过：跳过哪个取决于遍历顺序，且两条同名会被装配成
    # 两个同名 ToolSpec，而查找恒取第一个 ⇒ 第二个永远调不到、界面上却都在）
    ([{"id": "a", "tool": "q"}, {"id": "a", "tool": "q"}], "重复"),
    ([{"id": "has space", "tool": "q"}], "id"),
    ([{"id": "a"}], "封装的是哪个远端工具"),
    ([{"id": "a", "tool": "q", "rules": {"url": {"hosts": ["*.corp.local"]}}}], "通配"),
    ([{"id": "a", "tool": "q", "rules": {"url": {"max_len": 0}}}], "正整数"),
    # 🔴 脱敏模式**不是一个叫 mask 的键**，它自己就是 post 下的键名
    # （`post: {"id_card": true, ...}`）。写错名字 ⇒ 静默不脱敏 ——
    # 管理员以为数据被处理过了，而实际一个字段都没动。
    ([{"id": "a", "tool": "q", "post": {"mask": True}}], "无法识别"),
    ([{"id": "a", "tool": "q", "post": {"id_card": "yes"}}], "布尔"),
    ([{"id": "a", "tool": "q", "post": {"max_chars": 0}}], "正整数"),
    # 同族：`rules` 里的键写错名（`host` 少了 s）⇒ 静默没有收窄，界面上却像配好了
    ([{"id": "a", "tool": "q", "rules": {"url": {"host": ["gov.cn"]}}}], "无法识别"),
    ([{"id": "a", "tool": "q", "description": "x" * 2001}], "2000"),
])
def test_write_side_rejects_bad_skills(skills, needle):
    """写入侧逐条拒绝（都是**可行动**的 400，不是 500）。"""
    msg = _bad(skills)
    assert needle in msg, msg


def test_final_name_length_is_validated_not_assumed():
    """🔴 长度**按最终工具名算**，不是靠"两边都短"的构造性保证。

    `PREFIX="mcp__"`(5) + `SEP="__"`(2) + 两个 id ⇒ 一个长 server_id 配一个长
    skill_id 就能拼出超长名，而那要到 `bind_tools` 那一步才炸（整轮问答 500）。
    ⚠️ 这里的 server_id 是 `_ID_RE` 允许的上限 24 位。
    变异：删掉 `len(tool_name(...)) > NAME_MAX` 那条 ⇒ 红。
    """
    sid = "s" * 24
    skills = [{"id": "t" * 40, "tool": "q"}]
    with pytest.raises(cs.ConfigError) as e:
        cs.validate({"enabled": True, "internal_host_allowlist": [],
                     "servers": [{"id": sid, "url": "https://mcp.example.com/mcp",
                                  "enabled": True, "headers": {},
                                  "tools": {"q": {"enabled": True, "data_egress": "none"}},
                                  "skills": skills}]})
    assert "过长" in str(e.value)
    # 而同一台服务上短一点的名字照样收下（成对，防"恒拒"）
    cs.validate({"enabled": True, "internal_host_allowlist": [],
                 "servers": [{"id": sid, "url": "https://mcp.example.com/mcp",
                              "enabled": True, "headers": {},
                              "tools": {"q": {"enabled": True, "data_egress": "none"}},
                              "skills": [{"id": "t" * 30, "tool": "q"}]}]})


def test_param_names_may_contain_underscore():
    """🔴 `rules` 的键**必须允许下划线**。

    设计稿 §3.3 给的正则 `^[A-Za-z0-9_.\\-]{1,64}$` **不含 `_`** ⇒ 真实的
    `channel_id` / `page_size` 这类参数名会被拒 —— 而 ⑤ 那个广西 bmwj 的案例
    恰恰就要传 5 个 `channel_id`。这类参数名是**在野的常态**，不是边角。
    变异：把 `_ARG_RE` 里的 `_` 去掉 ⇒ 红。
    """
    cs.validate(_cfg([{"id": "a", "tool": "q",
                       "rules": {"channel_id": {"hosts": ["gov.cn"]},
                                 "page_size": {"max_len": 10}}}]))
    pc = guard.make_pre_check("srv", [], [],
                             skill=_pack(channel_id={"hosts": ["gov.cn"]}))
    _o, ok, called = _run(pc, {"channel_id": "https://www.gov.cn/x"})
    assert called and ok is True


def test_malformed_stored_rules_drop_the_whole_pack():
    """🔴 库里手改出来的畸形规则 ⇒ **丢整个包**（fail-closed），不是"少装一道收窄"。

    "少装一道收窄"的方向是**放宽域名**（`hosts` 是允许清单，没有它 = 不限制）；
    丢整个包的方向是**这个工具干脆不挂**（管理员看得见"少了一个工具"，会来查）。
    ⚠️ 四种"存在但不可用"都要抛：`hosts` 不是数组 / 空数组 / 认不出的条目（`*.corp.local`）
    / `max_len` 不是正整数。**只判 `[]` 是不够的** —— `hosts: "corp.local"`（字符串）
    在 `_as_str_list` 下同样给空集，而它在界面上就像一条**已经配好的**收窄。
    变异：把 `raise ConfigError` 改回 `continue`/空 ⇒ 前三个参数红。
    """
    bad_rules = [
        {"url": {"hosts": []}},
        {"url": {"hosts": "corp.local"}},
        {"url": {"hosts": ["*.corp.local"]}},
        {"url": {"hosts": ["corp.local"]}, "q": {"max_len": "100"}},
        {"q": {"one_of": "a"}},
    ]
    for rules in bad_rules:
        assert cs.skills_of({"skills": [{"id": "a", "tool": "q", "rules": rules}]}) == [], \
            f"畸形规则没有丢掉整个包：{rules}"
    # 成对：合法的那几种照旧留下（防"恒丢"）
    assert len(cs.skills_of({"skills": [
        {"id": "a", "tool": "q", "rules": {"url": {"hosts": ["corp.local"]}}},
        {"id": "b", "tool": "q", "rules": {"q": {"max_len": 100}}},
    ]})) == 2


def test_hosts_entry_normalization_is_shared_with_the_internal_allowlist():
    """白名单条目走 `_norm_allow_entry`（**同一个**归一函数）⇒ 存进去的是裸主机名。

    自己写一份归一 = 必然静默分叉：库里存一种形状、匹配时按另一种解读。
    变异：把 `_norm_allow_entry(h)` 换成 `h.strip()` ⇒ `http://gov.cn:8000/x` 存成原串 ⇒ 红。
    """
    sk = cs.skills_of({"skills": [{"id": "a", "tool": "q",
                                  "rules": {"url": {"hosts": ["http://gov.cn:8000/x"]}}}]})[0]
    assert sk["rules"]["url"]["hosts"] == ["gov.cn"]
