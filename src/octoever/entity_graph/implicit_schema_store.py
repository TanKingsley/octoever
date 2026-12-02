"""隐性特征 Schema：按 **L2 案件大类** 维护，刑事/行政同名共用。

## 主键

`L2 规范名`（如 `侵犯财产权利`），⛔ 用 case_type 码、⛔ 用 taxonomy node_id。
刑事「侵犯公民人身权利、民主权利」与行政「侵犯人身权利」通过别名并成
`侵犯人身权利`；「危害公共安全」/「妨害公共安全」并成 `公共安全`。

## `case_l3`

原来的 `script`（话术模板）改为 `case_l3`「案由」：
- 值域 = 该 L2 下 **刑事侧 L3 ∪ 行政侧 L3**，按名称去重；
- L4 不进隐性 Schema（硬门/治理已判断）；
- 「其他…」统一收成一个「其他」。

## 版本

`sha256(canonical({label, keys}))[:12]`；缓存键必须带 schema_id + version。

## 存储

`data/implicit_schemas/{pack_id}.json`：
```json
{"generic": {...}, "l2": {"侵犯财产权利": {"label":"侵犯财产权利","keys":{...}}}}
```
"""

from __future__ import annotations

import hashlib
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..utils.atomic_write import atomic_write_json

__all__ = ["COMMON_L2", "canonical_l2", "common_l2_options", "default_keys",
           "l3_options", "load_registry", "resolve_schema", "save_l2_schema",
           "schema_fingerprint"]

logger = logging.getLogger(__name__)
DEFAULT_PACK = "public-security"

#: 先维护这些高发 L2，其余一律通用兜底。
COMMON_L2: tuple[str, ...] = (
    "侵犯财产权利",
    "妨害社会管理秩序",
    "侵犯人身权利",
    "公共安全",
    "破坏市场经济秩序",
    "交通事故",
    "扰乱公共秩序",
)

L2_ALIASES: dict[str, str] = {
    "侵犯公民人身权利、民主权利": "侵犯人身权利",
    "危害公共安全": "公共安全",
    "妨害公共安全": "公共安全",
}

L3_ALIASES: dict[str, str] = {
    "故意损毁财物": "故意毁坏财物",
    "哄抢": "聚众哄抢",
}

#: 各 L2 的默认枚举；`case_l3` 不写在这里，运行时由 taxonomy 的 L3 自动生成。
#: 前端可编辑；这些只是**基线**，不是不可改的固定表。
L2_DEFAULT_KEYS: dict[str, dict[str, tuple[str, tuple[str, ...]]]] = {
    "侵犯财产权利": {
        "channel": ("接触渠道", ("电话", "短信", "社交软件", "投资平台",
                                 "游戏平台", "二手平台", "线下", "其他")),
        "tool": ("作案工具", ("屏幕共享", "虚假APP", "钓鱼链接", "伪造证件",
                              "撬锁工具", "交通工具", "其他")),
        "pressure": ("施压手法", ("保密恐吓", "通缉令", "盈利截图",
                                  "限时催促", "情感操控", "其他")),
        "escape": ("脱身方式", ("拉黑失联", "注销账号", "删除记录",
                                "逃离现场", "销赃", "其他")),
        "target": ("目标偏好", ("老年人", "学生", "单身青年", "个体经营者",
                                "企业财务", "其他")),
        "rhythm": ("金额节奏", ("小额试探", "逐步加码", "一次大额",
                                "多次小额", "其他")),
    },
    "妨害社会管理秩序": {
        "channel": ("接触渠道", ("线下", "社交软件", "电话", "短信", "其他")),
        "tool": ("作案工具", ("赌博平台", "赌具", "毒品", "管制器具",
                              "伪造证件", "其他")),
        "pressure": ("施压手法", ("抽成诱惑", "债务胁迫", "熟人介绍", "其他")),
        "escape": ("脱身方式", ("转移资金", "销毁证据", "逃离现场", "其他")),
        "target": ("目标偏好", ("赌客", "吸毒人员", "其他")),
        "rhythm": ("行为节奏", ("单次", "多次", "长期", "其他")),
    },
    "侵犯人身权利": {
        "channel": ("接触渠道", ("线下", "家庭", "公共场所", "网络", "其他")),
        "tool": ("作案工具", ("殴打", "器械", "威胁", "限制自由", "其他")),
        "pressure": ("施压手法", ("情感控制", "恐吓", "报复", "其他")),
        "escape": ("脱身方式", ("逃离现场", "销毁证据", "其他")),
        "target": ("目标偏好", ("家庭成员", "未成年人", "老年人", "其他")),
        "rhythm": ("行为节奏", ("单次", "多次", "长期", "其他")),
    },
    "公共安全": {
        "tool": ("涉案工具", ("机动车", "枪支", "爆炸物", "危险物质", "其他")),
        "escape": ("脱身方式", ("逃离现场", "其他")),
        "target": ("目标偏好", ("不特定公众", "其他")),
        "rhythm": ("行为节奏", ("单次", "连续", "其他")),
    },
    "破坏市场经济秩序": {
        "channel": ("接触渠道", ("线下", "电话", "社交软件", "投资平台", "其他")),
        "tool": ("作案工具", ("虚假合同", "虚假宣传", "伪造凭证",
                              "资金盘", "其他")),
        "pressure": ("施压手法", ("高收益诱惑", "返利诱导", "其他")),
        "target": ("目标偏好", ("老年人", "个体经营者", "企业财务", "其他")),
        "rhythm": ("金额节奏", ("小额试探", "逐步加码", "一次大额", "其他")),
    },
    "交通事故": {
        "tool": ("涉案工具", ("机动车", "非机动车", "行人", "其他")),
        "target": ("目标偏好", ("驾驶人", "乘客", "行人", "其他")),
        "rhythm": ("行为节奏", ("单次", "连续", "其他")),
    },
    "扰乱公共秩序": {
        "tool": ("涉案工具", ("聚众", "器械", "网络", "其他")),
        "pressure": ("施压手法", ("煽动", "恐吓", "其他")),
        "target": ("目标偏好", ("公共场所", "机关单位", "其他")),
    },
}


def canonical_l2(name: str) -> str:
    text = str(name or "").strip()
    return L2_ALIASES.get(text, text)


def _canonical_l3(name: str) -> str:
    text = str(name or "").strip()
    if text.startswith(("其他", "其它")):
        return "其他"
    return L3_ALIASES.get(text, text)


@lru_cache(maxsize=32)
def l3_options(l2_name: str) -> list[str]:
    """L2 下刑事 + 行政的 L3 并集（去重、别名归并、其他收敛）。"""
    target = canonical_l2(l2_name)
    try:
        from .case_type_taxonomy import get_taxonomy

        tax = get_taxonomy()
    except Exception:  # noqa: BLE001
        return []
    values: list[str] = []
    for node in tax.nodes.values():
        if int(node.get("level") or 0) != 3:
            continue
        parts = str(node.get("path_label") or "").split("/")
        if len(parts) < 3 or canonical_l2(parts[1]) != target:
            continue
        value = _canonical_l3(node.get("name"))
        if value and value not in values:
            values.append(value)
    return values


def default_keys(l2_name: str) -> dict[str, dict]:
    """L2 基线 schema：默认枚举 + taxonomy L3 自动生成 `case_l3`。"""
    canonical = canonical_l2(l2_name)
    keys = {
        key: {"label": label, "values": list(values)}
        for key, (label, values) in (L2_DEFAULT_KEYS.get(canonical) or {}).items()
    }
    l3 = l3_options(canonical)
    if not l3:
        # taxonomy 未安装/未加载：用内置案由兜底，⛔ 让编辑器缺 case_l3。
        from .implicit_features import IMPLICIT_SCHEMA

        fallback = IMPLICIT_SCHEMA.get("case_l3")
        l3 = list(fallback[1]) if fallback else []
    if l3:
        keys["case_l3"] = {"label": "案由", "values": l3}
    return keys


@lru_cache(maxsize=1)
def common_l2_options() -> list[dict]:
    return [{"name": name, "l3": l3_options(name),
             "keys": default_keys(name)} for name in COMMON_L2]


def _settings():
    from ..config import settings

    return settings


def _path(pack_id: str) -> Path:
    safe = "".join(ch if (ch.isalnum() or ch in "._-") else "_"
                   for ch in str(pack_id or DEFAULT_PACK))[:64] or DEFAULT_PACK
    return Path(_settings().project_root) / "data" / "implicit_schemas" / f"{safe}.json"


def _generic() -> dict[str, Any]:
    from .implicit_features import IMPLICIT_SCHEMA

    return {
        "label": "通用",
        "keys": {
            key: {"label": label, "values": list(values)}
            for key, (label, values) in IMPLICIT_SCHEMA.items()
        },
    }


def _clean_keys(raw: Any) -> dict[str, dict]:
    if not isinstance(raw, dict):
        raise ValueError("schema.keys 必须是对象")
    out: dict[str, dict] = {}
    for key, block in raw.items():
        name = str(key or "").strip()
        if not name or not isinstance(block, dict):
            continue
        label = str(block.get("label") or name).strip()
        values = []
        for value in block.get("values") or []:
            text = str(value or "").strip()
            if text and text not in values:
                values.append(text)
        if not values:
            raise ValueError(f"schema key {name} 至少需要一个枚举值")
        out[name] = {"label": label, "values": values}
    if not out:
        raise ValueError("schema 至少需要一个 key")
    return out


def load_registry(pack_id: str = DEFAULT_PACK) -> dict[str, Any]:
    """读注册表；文件不存在/坏了 ⇒ 内置通用 schema（⛔ 阻断抽取）。"""
    path = _path(pack_id)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            generic = _clean_keys((raw.get("generic") or {}).get("keys"))
            l2: dict[str, dict] = {}
            for key, block in (raw.get("l2") or {}).items():
                canonical = canonical_l2(key)
                try:
                    keys = _clean_keys((block or {}).get("keys"))
                    l2[canonical] = {
                        "label": str((block or {}).get("label") or canonical),
                        "keys": keys,
                        "version": schema_fingerprint(keys),
                    }
                except ValueError as e:
                    logger.warning("隐性 Schema：L2 %s 非法（忽略）：%s", key, e)
            return {"pack_id": pack_id,
                    "generic": {"label": str((raw.get("generic") or {}).get("label")
                                            or "通用"), "keys": generic,
                                "version": schema_fingerprint(generic)},
                    "l2": l2, "common_l2": common_l2_options()}
    except FileNotFoundError:
        pass
    except Exception as e:  # noqa: BLE001
        logger.warning("隐性 Schema：读取失败（用内置通用）：%s", e)
    generic = _generic()
    return {"pack_id": pack_id,
            "generic": {**generic, "version": schema_fingerprint(generic["keys"])},
            "l2": {}, "common_l2": common_l2_options()}


def _as_pairs(keys: dict[str, dict]) -> dict[str, tuple[str, tuple[str, ...]]]:
    return {key: (block["label"], tuple(block["values"]))
            for key, block in keys.items()}


def resolve_schema(case: dict,
                   pack_id: str = DEFAULT_PACK) -> tuple[str, str, dict]:
    """案件 → `(schema_id, version, keys)`；只按 taxonomy L2 判定。"""
    registry = load_registry(pack_id)
    path = str(case.get("taxonomy_path") or "").strip()
    parts = [part for part in path.split("/") if part]
    l2 = canonical_l2(parts[1]) if len(parts) >= 2 else ""
    block = (registry.get("l2") or {}).get(l2) if l2 else None
    if block:
        schema_id = f"{pack_id}/l2:{l2}"
        keys = _as_pairs(block["keys"])
        return schema_id, schema_fingerprint(block["keys"]), keys
    generic = registry["generic"]
    return f"{pack_id}/generic", schema_fingerprint(generic["keys"]), _as_pairs(
        generic["keys"])


def schema_fingerprint(keys: dict[str, Any]) -> str:
    cleaned = _clean_keys(keys)
    raw = json.dumps(cleaned, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def save_l2_schema(l2_name: str, *, label: str, keys: dict[str, Any],
                   pack_id: str = DEFAULT_PACK) -> dict:
    """保存某个 L2 规范名的 schema；原子写盘，版本随内容自动变。"""
    canonical = canonical_l2(l2_name)
    if not canonical:
        raise ValueError("L2 名称不能为空")
    registry = load_registry(pack_id)
    cleaned = _clean_keys(keys)
    registry.setdefault("l2", {})[canonical] = {
        "label": str(label or canonical), "keys": cleaned,
    }
    atomic_write_json(_path(pack_id), {
        "pack_id": pack_id, "generic": registry.get("generic") or _generic(),
        "l2": registry.get("l2") or {},
    }, indent=2)
    return {"pack_id": pack_id, "l2": canonical,
            "label": str(label or canonical),
            "version": schema_fingerprint(cleaned)}
