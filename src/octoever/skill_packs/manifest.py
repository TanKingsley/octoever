"""技能包的形状与校验（④）。

🔴 **本模块是全案「数据 vs 代码」的唯一分界线（设计稿 D1）。**
技能包里跑的**只有**下面这三个 dict 字段名白名单里的**标量/字符串列表**：
不求值、不 import、不读 URL、不装依赖、没有 hook 函数。
`expr` 字段看着像 SQL，但它不是新能力面（R8）：手工建指标本来就能写 SQL 片段，
技能包只是**搬运**它。将来若有人往包里塞 `"on_install": "import os; ..."` 这样的键，
`validate_pack` 会在装载前就把它挡下来（未知键 = 报错，不是忽略）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: 包内容的三段。🔴 **必须逐字对齐 `semantic.presets.INDUSTRY_PRESETS` 的实际段名**
#: （`terms` / `metrics` / `relations`），不是设计稿 §5.1 写的带表前缀的名字。
#: 对不上的表现是：包装上了、`changed: 0`、术语一条都没多。
CONTENT_SECTIONS = ("terms", "metrics", "relations")

#: 每段允许出现的键（`name` 单独判，见 `_NAME_KEYS`）。
#: 🔴 未知键**报错而不是忽略**：静默忽略会让「包里写了但没生效」的字段永远查不出来，
#: 而用户看到的是「装成功了」。
SECTION_FIELDS = {
    "terms": ("aliases", "definition", "sql_fragment", "tags", "category"),
    "metrics": ("aliases", "expr", "default_table", "default_filter", "format",
                "target", "category", "definition", "published", "visible_roles",
                "time_column", "group_columns", "source_kind", "sql_text"),
    "relations": ("join_type", "description"),
}

#: 各段的主键字段名（去重键）。术语/指标按 `name`，关联按 `(from_col, to_col)`。
_NAME_KEYS = {"terms": ("name",), "metrics": ("name",), "relations": ("from_col", "to_col")}

#: 🔴 **绝不能出现在包里的键**（大小写归一后比对）。
#: 这一条是 D4「不做租户上传包」在代码里的最后一道闸 —— 即使将来真的开了上传，
#: 包里也永远不该出现凭据。凭据属于**租户配置**（连接串 / API Key），不进内容包。
FORBIDDEN_KEYS = frozenset({
    "password", "passwd", "pwd", "secret", "token", "api_key", "apikey",
    "access_key", "secret_key", "private_key", "credential", "credentials",
    "database_url", "db_url", "dsn", "connection_string",
})

#: 单包条目数上限。防止「包里写了个生成器」这类失控形状（本仓包都是手写 JSON，正常远小于此）。
MAX_ROWS = 2000


class PackValidationError(ValueError):
    """包形状不合法。**装载前**抛出，不允许「部分装载」——半个包装进去比不装更难收拾。"""


@dataclass(frozen=True)
class SkillPack:
    """一个技能包。**不可变**（frozen）：装载过程不该改包，改包只能改 catalog 源码。"""
    id: str
    name: str
    version: str = "1.0.0"
    vendor: str = "内置"
    description: str = ""
    contents: dict = field(default_factory=dict)

    def rows(self, section: str) -> list[dict]:
        rows = self.contents.get(section) or []
        return list(rows)

    def counts(self) -> dict[str, int]:
        return {s: len(self.rows(s)) for s in CONTENT_SECTIONS}


def _iter_keys(obj, path=""):
    """递归产出 (路径, 键) —— 只为报错时能指明「哪个条目的哪个键」。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path, k
            yield from _iter_keys(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from _iter_keys(v, f"{path}[{i}]")


def validate_pack(pack: SkillPack) -> None:
    """装载前的形状校验。**任何一条不满足就抛 `PackValidationError`**，不做部分装载。

    校验面只有「形状」——**不校验语义**（比如指标表达式对不对），那要连数据库才知道。
    """
    if not pack.id or not isinstance(pack.id, str):
        raise PackValidationError("包 id 不能为空")
    # id 会进 API 路径与审计文本，限定 ASCII 可见字符（中文包名走 display name，不走 id）。
    if not all(c.isalnum() or c in "-_" for c in pack.id):
        raise PackValidationError(f"包 id 只允许字母/数字/连字符/下划线: {pack.id!r}")
    if not isinstance(pack.contents, dict):
        raise PackValidationError(f"包 {pack.id}: contents 必须是 dict")

    unknown_sections = set(pack.contents) - set(CONTENT_SECTIONS)
    if unknown_sections:
        raise PackValidationError(
            f"包 {pack.id}: 未知内容段 {sorted(unknown_sections)}，只允许 {list(CONTENT_SECTIONS)}"
        )

    total = 0
    for section in CONTENT_SECTIONS:
        rows = pack.contents.get(section) or []
        if not isinstance(rows, (list, tuple)):
            raise PackValidationError(f"包 {pack.id}: 段 {section} 必须是列表")
        total += len(rows)
        allowed = set(SECTION_FIELDS[section]) | set(_NAME_KEYS[section])
        for i, row in enumerate(rows):
            if not isinstance(row, dict):
                raise PackValidationError(f"包 {pack.id}: {section}[{i}] 必须是 dict")
            for path, key in _iter_keys(row, f"{section}[{i}]"):
                low = str(key).strip().lower()
                if low in FORBIDDEN_KEYS:
                    raise PackValidationError(
                        f"包 {pack.id}: {path} 含禁用键 {key!r} —— 技能包是纯内容，"
                        f"凭据属于租户配置，永不进包（D1/D4）"
                    )
                if path == f"{section}[{i}]" and key not in allowed:
                    raise PackValidationError(
                        f"包 {pack.id}: {section}[{i}] 含未知键 {key!r}，"
                        f"允许 {sorted(allowed)}（未知键一律报错，不静默忽略）"
                    )
            # 去重键必须非空 —— 空的 name 会让「幂等」变成「每次都新增一条空名行」。
            for nk in _NAME_KEYS[section]:
                if not str(row.get(nk) or "").strip():
                    raise PackValidationError(f"包 {pack.id}: {section}[{i}] 缺少 {nk}")

    if total > MAX_ROWS:
        raise PackValidationError(f"包 {pack.id}: 条目数 {total} 超过上限 {MAX_ROWS}")
