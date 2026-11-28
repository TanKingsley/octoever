"""技能包目录 —— 首期内置在代码里（零文件、零迁移）。

设计稿 §5.2 的两个案子里选了「直接读代码 dict」：本仓的 7 个行业包本来就是
`semantic/presets.py` 里的 Python dict，把它搬到文件里只是多一层「加载/解析/出错」，
唯一的好处（不改代码就能加包）首期没有需求 —— 那是 P1「包文件化」的事，本批不做。

🔴 **id 用 ASCII slug 不用中文包名**：id 同时是 API 路径段（`/api/v1/skill-packs/finance/install`）、
租户配置里的键、审计文本。中文做路径段要百分号转义，做配置键则是「显示名一改，
已装记录就对不上」。显示名（`name`）将来可以改，id 不该跟着变。
"""

from __future__ import annotations

import re

from .manifest import CONTENT_SECTIONS, SkillPack, validate_pack

#: 🔴 中文包名（= `INDUSTRY_PRESETS` 的键，也就是旧的 `POST /semantic/presets/{name}` 的 name）
#: → 技能包元数据。`pack_id` 是 ASCII slug，`preset` 是它在 `INDUSTRY_PRESETS` 里的键。
PACK_META: dict[str, dict] = {
    # 🆕 2026-11-01 用户拍板：「不要既有公安，也有反诈吧。都归档到公安当中」
    # ⇒ 原「反诈」包（v1.1.0，含 14 个指标与 6 条表关联）整体并入本包，目录里只留这一个。
    # 🔴 版本 1.0.0 → 1.1.0：内容变了必须升版本，否则已装空间不会显示「可更新」，
    #    那些只有 30 条通用术语的空间永远补不到账户/资金/战果这一批指标。
    # 🆕 1.1.0 → 1.2.0（2026-11-14）：新增证据/通话/银行卡/冻结/报案/关系/设备/链路/
    #    民警/区划 10 张表的术语、指标与表关联；不升版本则已装空间补不到这批新行。
    # 🆕 1.2.0 → 1.3.0（2026-11-15）：新增 `case_info.case_type → case_type_dict.type_code`
    #    的码表关联（研判图谱 P1 的类型字典接线）；同样不升版本则存量空间补不到。
    "公安": {"pack_id": "public-security", "version": "1.3.0", "vendor": "内置",
             "description": "公安行业术语与指标：人员管控、分析研判、布控预警、案件管理、"
                            "反诈资金流向与账户维度（含证据/通话/银行卡/冻结/报案/设备/"
                            "资金链路/sys_user 全套 case_* 表关联）"},
    # 🆕 1.0.0 → 1.1.0（2026-11-19，研判图谱 E1b）：新增 8 条 `fin_*` 表关联
    #    （账户/卡/交易/渠道码表/设备登录/风险事件）。不升版本 ⇒ 已装空间不会显示
    #    「可更新」，研判题里的码表接线永远补不到。
    "金融": {"pack_id": "finance", "version": "1.1.0", "vendor": "内置",
             "description": "银行金融术语与指标：风控、风险、监管、客户、经营、产品"
                            "（含 demo_finance 的账户/卡/交易/渠道/设备/风险表关联）"},
    "电商": {"pack_id": "ecommerce", "version": "1.0.0", "vendor": "内置",
             "description": "电商零售术语与指标：核心指标、用户、营销、商品、售后、物流、供应链"},
    "医疗": {"pack_id": "healthcare", "version": "1.0.0", "vendor": "内置",
             "description": "医疗行业术语与指标：运营、控费、医保、质量、检查"},
    "制造": {"pack_id": "manufacturing", "version": "1.0.0", "vendor": "内置",
             "description": "制造业术语与指标：生产、质量、设备、物料、供应链"},
    "法律": {"pack_id": "legal", "version": "1.0.0", "vendor": "内置",
             "description": "法律行业术语与指标：案件、合同、诉讼、争议解决、知识产权、合规"},
    # 🆕 2026-11-28：港口/报关单行业包，对应 `entity_graph/port_pack.py`（同为 `port`）
    #    与演示库 `demo_port` 的 7 张 `port_*` 表。
    #    🔴 `pack_id` 必须与后端领域包 id 一致：前端 `packs/port/manifest.js` 的
    #    `PACK.pack.id` 也是 `port`，三处对不上时开屏核对会红条（但不会报错）。
    "港口": {"pack_id": "port", "version": "1.0.0", "vendor": "内置",
             "description": "港口/报关单术语与指标：单证、申报企业、货物、船舶、航线、"
                            "布控规则与命中（含 demo_port 的 port_* 表关联）"},
}


def _check_catalog() -> None:
    """🔴 钉死「`PACK_META` 的键集 == `INDUSTRY_PRESETS` 的键集」。

    这是防「加了新预设忘了登记 id」的**唯一**机制 —— 忘了登记的后果不是报错，而是
    新包**在技能包列表里根本不出现**（列表以 PACK_META 为准），但旧的
    `POST /semantic/presets/{中文名}` 又能装上，用户看到两份不一致的清单。
    """
    from ..semantic.presets import INDUSTRY_PRESETS

    missing = set(INDUSTRY_PRESETS) - set(PACK_META)
    extra = set(PACK_META) - set(INDUSTRY_PRESETS)
    if missing or extra:
        raise RuntimeError(
            f"技能包目录与行业预设不一致：缺登记 {sorted(missing)}，多余 {sorted(extra)}。"
            f"新增行业预设时必须同时在 PACK_META 里登记一个 ASCII pack_id。"
        )
    # id 必须两两不同 —— 撞 id 的后果是「装 A 包实际装了 B 包的内容」，且卸载会删错行。
    ids = [m["pack_id"] for m in PACK_META.values()]
    if len(ids) != len(set(ids)):
        raise RuntimeError(f"技能包 id 有重复: {sorted(ids)}")


_check_catalog()


def preset_name_for(pack_id: str) -> str | None:
    """`pack_id` → `INDUSTRY_PRESETS` 的键（旧的中文名）。未知返回 None。"""
    for preset, meta in PACK_META.items():
        if meta["pack_id"] == pack_id:
            return preset
    return None


def pack_id_for(preset: str) -> str | None:
    """`INDUSTRY_PRESETS` 的键（中文名）→ `pack_id`。未知返回 None。"""
    meta = PACK_META.get(preset)
    return meta["pack_id"] if meta else None


def build_pack(preset: str) -> SkillPack:
    """按中文预设名构造 `SkillPack`（内容直接引用 `INDUSTRY_PRESETS`，不复制）。"""
    from ..semantic.presets import INDUSTRY_PRESETS

    meta = PACK_META[preset]
    contents = INDUSTRY_PRESETS[preset]
    pack = SkillPack(
        id=meta["pack_id"],
        name=preset,
        version=meta["version"],
        vendor=meta["vendor"],
        description=meta["description"],
        # 🔴 只取三段已知内容，**不整段 dict 拷贝** —— 万一 presets 里将来多出一个段名
        # （比如 "rules"），`validate_pack` 会因未知段报错，而不是把它静默带进来。
        contents={s: list(contents.get(s) or []) for s in CONTENT_SECTIONS},
        # 互斥对同样只取浅拷贝 —— 出厂数据在 `semantic/presets.py` 里，包本身不可变。
        exclusions=tuple(dict(x) for x in (contents.get("exclusions") or [])),
    )
    validate_pack(pack)
    return pack


def get_pack(pack_id: str) -> SkillPack | None:
    """按 `pack_id` 取包；未知返回 None（调用方负责 404）。"""
    preset = preset_name_for(pack_id)
    return build_pack(preset) if preset else None


# ── 版本比较（`updatable` 判据）─────────────────────────────────────────

def _parse_ver(v) -> tuple[int, ...] | None:
    parts = re.split(r"[.\-+]", str(v or "").strip())
    out: list[int] = []
    for p in parts:
        if p.isdigit():
            out.append(int(p))
        elif p:
            return None      # 有非数字段（如 "1.0.0-rc1"）⇒ 退回字符串比较
    return tuple(out) if out else None


def is_newer(candidate: str, current: str) -> bool:
    """目录里的版本是否比已装的**新**。

    解析不出来就退回「不相等」，即**保守地认为可更新** —— 提示用户「有新版」而实际没有，
    代价是一次没必要但幂等的重装；反过来的代价是用户永远看不到有更新。
    """
    a, b = _parse_ver(candidate), _parse_ver(current)
    if a is None or b is None:
        return str(candidate or "") != str(current or "")
    return a > b


def list_packs(tenant_id: str) -> list[dict]:
    """列出全部内置包 + 本租户的装载状态（GET 端点的数据源）。

    `installed` / `installed_version` 来自 `tenants.skill_packs`；
    `counts` 报**包声明**的条目数（"装这个包会带来什么"），
    租户**实有**的行数由 `SemanticStore.count_by_pack` 单独给（两者可能不等：
    用户手工删过包行、或与手工行同名被跳过）。
    """
    from ..utils.tenant_packs import installed_version

    out: list[dict] = []
    for preset, meta in PACK_META.items():
        pack = build_pack(preset)
        ver = installed_version(tenant_id, pack.id)
        out.append({
            "pack_id": pack.id,
            "name": pack.name,
            "preset": preset,              # 兼容旧的 /semantic/presets/{name} 调用方
            "version": pack.version,
            "vendor": pack.vendor,
            "description": pack.description,
            "counts": pack.counts(),
            # 互斥对**不塞进 `counts`**：那个三元组的键集合被用例与前端逐字钉着。
            "exclusion_count": len(pack.exclusions),
            "installed": bool(ver),
            "installed_version": ver,
            "updatable": bool(ver) and is_newer(pack.version, ver),
        })
    return out
