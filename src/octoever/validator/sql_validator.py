"""
基于 sqlglot 的 SQL 校验器 —— 语法检查、表名/字段验证、格式化。
"""

from __future__ import annotations

import logging
import re
import sqlglot
from sqlglot import errors as sqlglot_errors
from sqlglot import exp

from .column_roles import AGGREGATES_REQUIRING_MEASURE, ROLE_LABELS

logger = logging.getLogger(__name__)


class ValidationResult:
    def __init__(self, is_valid: bool, sql: str, errors: list[str] | None = None,
                 warnings: list[str] | None = None):
        self.is_valid = is_valid
        self.sql = sql
        self.errors = errors or []
        #: 🔴 提醒（**不参与** `is_valid`）：本体增强的已知关联键未按建议使用时在此回报。
        #: 默认空 ⇒ 关闭本体时结果对象与历史逐字节一致。
        self.warnings = warnings or []

    def __bool__(self) -> bool:
        return self.is_valid


class SQLValidator:
    """SQL 语法校验 + 表名/字段引用验证。"""

    _DIALECT_MAP = {
        'mysql': 'mysql', 'postgresql': 'postgres', 'postgres': 'postgres',
        'sqlite': 'sqlite', 'oracle': 'oracle', 'mssql': 'tsql', 'tsql': 'tsql',
        'clickhouse': 'clickhouse', 'sql': None, '': None,
    }

    def __init__(self, dialect: str | None = None):
        """
        Args:
            dialect: 目标 SQL 方言，如 'mysql', 'postgresql', 'sqlite'。
                     为 None 时自动通用解析。
        """
        self.dialect = self._DIALECT_MAP.get((dialect or '').lower(), None)

    # ---- 语法校验 ----

    @staticmethod
    def _full_table(t: exp.Table) -> str:
        """表的完整限定名：`db.table`；无 schema 时返回裸名。

        跨库 SQL 用 `db.table` 引用表，sqlglot 把 db 解析到 t.db；
        单库裸名 t.db 为空 → 与既有裸名比较行为一致。
        """
        if getattr(t, "db", None):
            return f"{t.db}.{t.name}"
        return t.name

    def validate_syntax(self, sql: str) -> ValidationResult:
        """纯语法校验，不依赖 schema。"""
        errors: list[str] = []
        try:
            parsed = sqlglot.parse(sql, read=self.dialect, error_level=sqlglot.ErrorLevel.RAISE)
            if not parsed:
                errors.append("无法解析 SQL：解析结果为空")
        except sqlglot_errors.ParseError as e:
            errors.append(f"SQL 语法错误: {e}")
            return ValidationResult(is_valid=False, sql=sql, errors=errors)
        except Exception as e:
            # sqlglot 版本错位：.venv 25.34.1 对畸形方括号（如 `FROM []`）抛 AttributeError
            # 而非 ParseError；其它边界异常同理。一律视为语法不合法，绝不让校验崩掉查询流。
            errors.append(f"SQL 语法错误: {type(e).__name__}: {e}")
            return ValidationResult(is_valid=False, sql=sql, errors=errors)
        return ValidationResult(is_valid=len(errors) == 0, sql=sql, errors=errors)

    @staticmethod
    def _unknown_scope(unknown_tables: list[str] | set[str] | None) -> tuple[set[str], set[str]]:
        """把「内省失败的表」拆成 `(全名集合, 裸名集合)`。

        🔴 `db.*` 表示**整个库**没列出来 ⇒ 该库下任何表都是未知。
        返回 `(full, bare)`，整库项以 `db` 形式并进全名集合的旁路判断
        （见 `_is_unknown`）。
        """
        full: set[str] = set()
        bare: set[str] = set()
        for u in (unknown_tables or ()):
            low = str(u).strip().lower()
            if not low:
                continue
            if low.endswith(".*"):
                full.add(low[:-2])  # 整库未知：`db` 本身作为一个「全名」参与前缀判断
                continue
            full.add(low)
            bare.add(low.rsplit(".", 1)[-1])
        return full, bare

    @staticmethod
    def _is_unknown(name: str, scope: tuple[set[str], set[str]]) -> bool:
        low = (name or "").strip().lower()
        if not low:
            return False
        full, bare = scope
        if low in full:
            return True
        _bare = low.rsplit(".", 1)[-1]
        if _bare in bare:
            return True
        # `db.*`：限定名 `db.tbl` 命中 db 前缀
        if "." in low and low.rsplit(".", 1)[0] in full:
            return True
        return False

    def validate_tables(self, sql: str, table_names: set[str],
                        unknown_tables: list[str] | set[str] | None = None) -> list[str]:
        """校验 SQL 引用的表（CTE 除外）是否都在 schema 中，返回缺失表名列表。

        空列表 = 全部存在。CTE 别名不算真实表，不误报；
        CTE 体内的真实表（FROM orders）仍会被检查。

        🔴 `unknown_tables` = 本次内省**失败**的表：它们是「未知」而不是「不存在」，
        必须排除在「必须存在」的判据域外（否则真表被判幻觉，账本 O-6）。
        """
        import re as _re
        clean = sql.strip()
        # 剥 markdown 代码块围栏（LLM 输出可能带 ```sql ... ```）
        if clean.startswith("```"):
            clean = _re.sub(r"^```[a-zA-Z0-9_]*\s*", "", clean)
            clean = _re.sub(r"\s*```$", "", clean)
        try:
            parsed = sqlglot.parse(clean, read=self.dialect)
        except Exception:
            return []

        known = {t.lower() for t in table_names}
        unknown = self._unknown_scope(unknown_tables)
        missing: list[str] = []
        seen: set[str] = set()
        for stmt in parsed:
            if stmt is None:
                continue
            ctes = {c.alias_or_name.lower() for c in (getattr(stmt, "ctes", None) or ())}
            for t in stmt.find_all(exp.Table):
                name = self._full_table(t)
                if not name:
                    continue
                lower = name.lower()
                if lower in ctes or lower in seen:
                    continue
                seen.add(lower)
                if lower not in known and not self._is_unknown(name, unknown):
                    missing.append(name)
        return missing

    def repair_tables(self, sql: str, table_names: set[str],
                      unknown_tables: list[str] | set[str] | None = None) -> str | None:
        """无 LLM 的表名幻觉修复：SQL 引用不存在的表时，按名称相似度本地改写。

        仅当**每个**缺失表都有唯一强匹配的真实表时返回改写后的 SQL；
        无缺失表 / 无强匹配 / 存在歧义 / 解析失败 → None（调用方回退 LLM 修复）。
        命中场景如 `FROM accounts` → `FROM case_account`，毫秒级完成，无需付 LLM 修复往返。

        🔴 `unknown_tables`（内省失败的表）**不进入缺失集**：它们可能真实存在，
        改名的后果是把「读不到结构」变成「读另一张表」——查错数据比报错更糟。
        """
        clean = sql.strip()
        # 剥 markdown 代码块围栏
        if clean.startswith("```"):
            clean = re.sub(r"^```[a-zA-Z0-9_]*\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)
        try:
            parsed = sqlglot.parse(clean, read=self.dialect)
        except Exception:
            return None
        if not parsed:
            return None

        known = {t.lower() for t in table_names}
        unknown = self._unknown_scope(unknown_tables)
        missing: set[str] = set()
        for stmt in parsed:
            if stmt is None:
                continue
            ctes = {c.alias_or_name.lower() for c in (getattr(stmt, "ctes", None) or ())}
            for t in stmt.find_all(exp.Table):
                n = self._full_table(t)
                if (n and n.lower() not in ctes and n.lower() not in known
                        and not self._is_unknown(n, unknown)):
                    missing.add(n.lower())
        if not missing:
            return None

        repairs: dict[str, str] = {}
        for m in missing:
            best = self._best_table_match(m, table_names)
            if best is None:
                return None  # 任一缺失表无强匹配 → 不冒险，回退 LLM
            repairs[m] = best

        try:
            rewritten: list[str] = []
            for stmt in parsed:
                if stmt is None:
                    continue
                for t in stmt.find_all(exp.Table):
                    full = self._full_table(t)
                    if full and full.lower() in repairs:
                        rep = repairs[full.lower()]
                        # 限定名修复 → 同时改写 db 与 this；裸名仅改 this
                        if "." in rep:
                            db, _, tbl = rep.rpartition(".")
                            t.set("db", exp.to_identifier(db))
                            t.set("this", exp.to_identifier(tbl))
                        else:
                            t.set("this", exp.to_identifier(rep))
                rewritten.append(stmt.sql(dialect=self.dialect))
            return "\n".join(rewritten)
        except Exception as e:
            logger.warning(f"表名修复改写失败: {e}")
            return None

    def _best_table_match(self, name: str, table_names: set[str]) -> str | None:
        """从真实表集合中找唯一强匹配（名称 token 重叠 + 编辑相似度）。

        仅当最佳分 ≥ 0.6 且明显领先次佳（≥ 0.15）时返回最佳表名，否则 None。
        """
        import difflib as _difflib

        norm_cache: dict[str, str] = {}

        def _norm(n: str) -> str:
            if n not in norm_cache:
                base = n.rsplit(".", 1)[-1].lower()
                # 去尾复数（仅限词长 > 4，避免 address 这类误删）
                if base.endswith("s") and len(base) > 4:
                    base = base[:-1]
                norm_cache[n] = base
            return norm_cache[n]

        name_n = _norm(name)
        name_tok = set(re.split(r"[\-_.]", name_n))
        scored: list[tuple[float, str]] = []
        for cand in table_names:
            cand_n = _norm(cand)
            cand_tok = set(re.split(r"[\-_.]", cand_n))
            shared = len(name_tok & cand_tok)
            token_score = shared / max(1, min(len(name_tok), len(cand_tok))) if shared else 0.0
            ratio = _difflib.SequenceMatcher(None, name_n, cand_n).ratio()
            scored.append((max(token_score, ratio), cand))

        scored.sort(key=lambda x: -x[0])
        best_score, best = scored[0]
        second_score = scored[1][0] if len(scored) > 1 else 0.0
        if best_score >= 0.6 and best_score - second_score >= 0.15:
            return best
        return None

    def validate(
        self,
        sql: str,
        table_names: set[str] | None = None,
        schema_columns: dict[str, set[str]] | None = None,
        unknown_tables: list[str] | set[str] | None = None,
        column_roles: dict[str, dict[str, str]] | None = None,
        relations: list | None = None,
    ) -> ValidationResult:
        """语法校验 + 可选表存在性校验 + 可选字段存在性校验（管线 Step 6 的主入口）。

        传 table_names 时，SQL 引用的表必须全部在 schema 中（CTE 除外），
        防止模型幻觉出不存在的表名（如把 case_account 写成 accounts）。
        传 schema_columns 时，SQL 引用的每个字段必须属于其表在 schema 中的真实列，
        防止模型幻觉出不存在的字段（如把 inflow 写成 region）。这是执行前唯一能
        拦下字段幻觉的一层——否则字段错误只能等数据库抛 Unknown column 才暴露。
        `unknown_tables`（本次内省失败的表）只放宽「与它们相关」的判断：
        它们不算「不存在」，其上的字段也不判幻觉——**未知 ≠ 不存在**（账本 O-6）。
        `relations`（本体已知关联）只产出 **warnings**，⛔ 永不参与 `is_valid`：
        关掉本体时不传 ⇒ warnings 恒空、结果与历史逐字节一致。
        """
        result = self.validate_syntax(sql)
        if not result.is_valid:
            return result
        errors = list(result.errors)
        if table_names:
            for m in self.validate_tables(sql, table_names, unknown_tables):
                errors.append(f"表 '{m}' 不存在于 schema 中")
        if schema_columns:
            errors.extend(self.validate_columns(sql, schema_columns, unknown_tables))
        if column_roles:
            # O-9：列存在但语义非法（SUM 主键 / 维度 / 时间列）。不传就是零变化。
            errors.extend(self.validate_aggregates(sql, column_roles))
        warnings = self.validate_joins(sql, relations) if relations else []
        return ValidationResult(is_valid=len(errors) == 0, sql=sql, errors=errors,
                                warnings=warnings)

    # ---- 已知关联键提醒（本体增强，warn-only） ----

    @staticmethod
    def _bare_name(name: str) -> str:
        return (name or "").strip().strip("`\"[]").rsplit(".", 1)[-1].strip("`\"[]").lower()

    def validate_joins(self, sql: str, relations: list | None = None) -> list[str]:
        """SQL 直接 JOIN 了两张**本体已知有关联键**的表，但 ON 没用该键 ⇒ 提醒。

        🔴 **只提醒，不判错**（`is_valid` 不受影响）：本体是「建议」，SQL 可能刻意用
        其它键（比如用时间列做区间连接），拒绝会误杀合法查询。只有**两端表都在同一
        个 SELECT 的直接 FROM/JOIN 源里**、且 ON 里**一个端点键都没出现**时才提醒——
        间接关联（经中间表）不提示，避免把正常的 N 跳查询说成错。

        例：本体记 `case_fund_flow.case_id = case_info.case_id`，SQL 写成
        `JOIN case_info ci ON f.id = ci.id` ⇒ 提醒一句「建议用 case_id 关联」。
        """
        if not relations:
            return []
        try:
            tree = sqlglot.parse_one(sql, dialect=self.dialect or None)
        except Exception:  # noqa: BLE001 语法问题交给 validate_syntax，这里不重复报
            return []
        if tree is None:
            return []

        def _endpoint(col: str) -> tuple[str, str] | None:
            if not col or "." not in col:
                return None
            qual, name = col.rsplit(".", 1)
            return self._bare_name(qual), name.strip().strip("`\"[]").lower()

        msgs: list[str] = []
        seen: set[tuple[str, str]] = set()
        for sel in tree.find_all(exp.Select):
            alias_map: dict[str, str] = {}
            self._collect_select_sources(sel, alias_map, {})
            tables = {self._bare_name(real) for real in alias_map.values()}
            if len(tables) < 2:
                continue
            # ON 里真实用到的 (表, 列)：qualifier 经 alias_map 还原到真实表名。
            on_pairs: set[tuple[str, str]] = set()
            for join in (sel.args.get("joins") or []):
                on = join.args.get("on")
                if on is None:
                    continue
                for col in on.find_all(exp.Column):
                    qual = (col.table or "").strip("`\"[]").lower()
                    if not qual:
                        continue
                    real = alias_map.get(qual, qual)
                    on_pairs.add((self._bare_name(real),
                                  (col.name or "").strip("`\"[]").lower()))
            if not on_pairs:
                # ON 里没有限定列（无法判断到底用了哪张表的哪一列）⇒ 不提醒。
                # 宁可不提示，也不要把正常的连接说成错。
                continue
            for rel in relations:
                a = _endpoint(getattr(rel, "from_col", ""))
                b = _endpoint(getattr(rel, "to_col", ""))
                if not a or not b or a == b:
                    continue
                at, ac = a
                bt, bc = b
                if at == bt or at not in tables or bt not in tables:
                    continue
                pair = tuple(sorted((at, bt)))
                if pair in seen:
                    continue
                if (at, ac) in on_pairs or (bt, bc) in on_pairs:
                    continue
                seen.add(pair)
                msgs.append(
                    f"关联提醒: '{at}' 与 '{bt}' 的本体已知关联键为 "
                    f"{at}.{ac} = {bt}.{bc}，当前 JOIN 未使用该键（仅提醒）")
        return msgs

    # ---- 聚合合法性（O-9）----

    def validate_aggregates(self, sql: str,
                            column_roles: dict[str, dict[str, str]] | None = None) -> list[str]:
        """对「标识 / 维度 / 时间」列做 SUM、AVG、STDDEV 这类聚合 ⇒ 报错。

        这类 SQL 比幻觉列名更危险：列是真的，**跑得通**，返回一个看起来正常的数字。
        角色由 `column_roles.build_role_map()` 从表结构自动推断，标注可覆盖。

        ⚠️ 四条**一律放行**的口径（宁漏不误，与 O-6「未知 ≠ 不存在」同源）：
          ① 没传角色表（调用方没内省到 schema）；
          ② 表不在角色表里（内省失败 = 未知）；
          ③ 聚合参数不是裸列（`SUM(a+b)`、`SUM(CASE …)`)；
          ④ 无表限定的列名在 0 张或多张已知表里都存在（判不准就别判）。
        `MAX` / `MIN` / `COUNT` 不在拦截集合里 —— 它们对任何类型都成立。
        """
        if not column_roles:
            return []
        clean = sql.strip()
        if clean.startswith("```"):
            clean = re.sub(r"^```[a-zA-Z0-9_]*\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)
        try:
            parsed = sqlglot.parse(clean, read=self.dialect)
        except Exception:
            return []

        errors: list[str] = []
        seen: set[tuple[str, str, str]] = set()
        for stmt in parsed:
            if stmt is None:
                continue
            ctes = {c.alias_or_name.lower() for c in (getattr(stmt, "ctes", None) or ())}
            alias: dict[str, str] = {}
            real: list[str] = []
            for t in stmt.find_all(exp.Table):
                base = (t.name or "").lower()
                if not base or base in ctes:
                    continue
                alias[(t.alias_or_name or base).lower()] = base
                alias.setdefault(base, base)
                if base not in real:
                    real.append(base)
            for agg in stmt.find_all(exp.AggFunc):
                fn = (agg.sql_name() or "").lower()
                if fn not in AGGREGATES_REQUIRING_MEASURE:
                    continue
                arg = agg.this
                if not isinstance(arg, exp.Column):
                    continue
                col = (arg.name or "").lower()
                if not col:
                    continue
                qual = (arg.table or "").lower()
                role: str | None = None
                table = ""
                if qual:
                    table = alias.get(qual) or qual
                    roles = column_roles.get(table)
                    if roles is None:
                        continue
                    role = roles.get(col)
                else:
                    if not real or any(tb not in column_roles for tb in real):
                        continue
                    found = [(tb, column_roles[tb][col]) for tb in real if col in column_roles[tb]]
                    if len(found) != 1:
                        continue
                    table, role = found[0]
                if role not in ("key", "dimension", "time"):
                    continue  # 度量列、查不到角色的列（=「自动，不拦」）
                key = (table, col, fn)
                if key in seen:
                    continue
                seen.add(key)
                hint = ""
                measures = sorted(c for c, r in (column_roles.get(table) or {}).items()
                                  if r == "measure")
                if measures:
                    hint = "；该表可度量的字段: " + "、".join(measures[:3])
                errors.append(
                    f"字段 {table}.{col} 是{ROLE_LABELS[role]}，不能做 {fn.upper()}(){hint}")
        return errors

    # ---- 表名 / 字段校验 ----

    def validate_references(
        self, sql: str, table_names: set[str], column_names: set[str] | None = None
    ) -> ValidationResult:
        """校验 SQL 中引用的表名和字段是否在 schema 中存在。

        Args:
            sql: 待校验 SQL
            table_names: schema 中存在的表名集合
            column_names: schema 中存在的字段名集合 (可选，严格模式下启用)
        """
        errors: list[str] = []

        # 先过语法
        syntax_result = self.validate_syntax(sql)
        if not syntax_result.is_valid:
            return syntax_result

        try:
            parsed = sqlglot.parse(sql, read=self.dialect)
        except Exception as e:
            logger.warning(f"sqlglot 解析失败: {e}")
            return ValidationResult(is_valid=False, sql=sql, errors=["解析失败"])

        for statement in parsed:
            # 提取表名
            tables = [t.name.lower() for t in statement.find_all(exp.Table) if t.name]
            for tbl in tables:
                if tbl not in {t.lower() for t in table_names}:
                    errors.append(f"表 '{tbl}' 不存在于 schema 中")

            # 严格模式：校验字段名
            if column_names:
                cols = [c.name.lower() for c in statement.find_all(exp.Column) if c.name]
                known_cols = {c.lower() for c in (column_names or set())}
                for col in cols:
                    # 排除 * 和 别名
                    if col != "*" and col not in known_cols:
                        errors.append(f"字段 '{col}' 不存在于 schema 中")

        return ValidationResult(is_valid=len(errors) == 0, sql=sql, errors=errors)

    # ---- 字段级 AST 校验（表→字段白名单） ----

    @staticmethod
    def _strip_fence(sql: str) -> str:
        """剥 markdown 代码块围栏（LLM 输出可能带 ```sql ... ```）。"""
        clean = sql.strip()
        if clean.startswith("```"):
            clean = re.sub(r"^```[a-zA-Z0-9_]*\s*", "", clean)
            clean = re.sub(r"\s*```$", "", clean)
        return clean

    @staticmethod
    def _select_output_cols(select: exp.Select | None) -> set[str]:
        """计算 SELECT 输出列名（含别名），用于 CTE / 派生表的列集合。"""
        cols: set[str] = set()
        if select is None or not isinstance(select, exp.Select):
            return cols
        for e in (select.expressions or []):
            if e is None:
                continue
            name = e.alias_or_name
            if name:
                cols.add(str(name).lower())
        return cols

    def _collect_source(self, node: exp.Expression | None,
                        alias_map: dict[str, str],
                        derived_cols: dict[str, set[str]]) -> None:
        """递归收集 FROM/JOIN 源：真实表 → alias_map；子查询/派生表 → derived_cols。"""
        if node is None:
            return
        if isinstance(node, exp.Subquery):
            alias = str(node.alias_or_name).lower()
            inner = node.this
            if isinstance(inner, exp.Select):
                derived_cols[alias] = self._select_output_cols(inner)
                self._collect_select_sources(inner, alias_map, derived_cols)
        elif isinstance(node, exp.Select):
            self._collect_select_sources(node, alias_map, derived_cols)
        elif isinstance(node, exp.Table):
            # 限定表名：alias_map 同时登记 `db.table` 全名 + 裸表名 + 别名，
            # 使跨库 SQL 中 `case_info.col`（裸 qualifier）也能解析到 `db.table` 的真实表。
            real = self._full_table(node).lower()
            alias_map[real] = real
            bare = (node.name or "").lower()
            if bare and bare != real:
                alias_map[bare] = real
            alias = str(node.alias_or_name).lower()
            if alias and alias != real and alias != bare:
                alias_map[alias] = real

    def _collect_select_sources(self, node: exp.Expression | None,
                                alias_map: dict[str, str],
                                derived_cols: dict[str, set[str]]) -> None:
        if node is None:
            return
        # 🔴 集合运算（UNION / EXCEPT / INTERSECT）：两侧各自收集，共用一个作用域白名单。
        # 原先只认 `exp.Select` ⇒ 顶层是 `exp.Union` 时**一张表都没登记**，于是每个列都被判
        # 「不存在于任何已引用表的字段中」——合法的 UNION 被当成字段幻觉，接着进 LLM 修复，
        # 模型在"修"的时候把列名改成猜的（现象就是「AI 自己造列名」）。
        if isinstance(node, (exp.Union, exp.Except, exp.Intersect)):
            self._collect_select_sources(node.left, alias_map, derived_cols)
            self._collect_select_sources(node.right, alias_map, derived_cols)
            return
        # 括号包起来的 SELECT（`(SELECT …) UNION …` 的一侧、或 `FROM (…)` 的内层）
        if isinstance(node, exp.Subquery):
            self._collect_select_sources(node.this, alias_map, derived_cols)
            return
        if not isinstance(node, exp.Select):
            return
        # sqlglot <26 用 "from" 键，>=26 改用 "from_"（Python 关键字规避）。
        # 双键兼容：.venv 测试（25.x）与服务端（30.x）都能收集到 FROM 源表。
        from_node = node.args.get("from") or node.args.get("from_")
        if from_node is not None:
            self._collect_source(from_node.this, alias_map, derived_cols)
        for join in (node.args.get("joins") or []):
            self._collect_source(join.this, alias_map, derived_cols)

    def _top_select_aliases(self, node: exp.Expression | None) -> set[str]:
        """取可用作 `ORDER BY` 引用的输出别名（Union 取左侧分支 —— SQL 以左支列名定名）。"""
        if isinstance(node, exp.Select):
            return self._select_output_cols(node)
        if isinstance(node, (exp.Union, exp.Except, exp.Intersect)):
            return self._top_select_aliases(node.left)
        if isinstance(node, exp.Subquery):
            return self._top_select_aliases(node.this)
        return set()

    @staticmethod
    def _closest_names(name: str, available: set[str] | None, n: int = 3) -> list[str]:
        """从真实列里挑最接近的几个。

        表级早就有相似匹配（`_best_table_match`），列级此前只给一串按字母序的可用列 ——
        模型要自己对着列表挑，挑不中就再造一个。这里给它（和用户）一个明确的候选。
        """
        if not available or not name:
            return []
        import difflib as _difflib
        return _difflib.get_close_matches(name, sorted(available), n=n, cutoff=0.5)

    @classmethod
    def _col_error(cls, col: str, table: str, available: set[str]) -> str:
        """构造字段错误信息：附带「最接近的列」与可用列，既面向用户，也作为 LLM 修复参考。"""
        closest = cls._closest_names(col, available)
        near = f"最接近: {', '.join(closest)}；" if closest else ""
        if available:
            listed = ", ".join(sorted(available)[:12])
            hint = f"（{near}可用列: {listed}" + ("…" if len(available) > 12 else "") + "）"
        else:
            hint = "（无可用列信息）"
        return f"字段 '{col}' 不存在于表 '{table}' 中{hint}"

    def validate_columns(self, sql: str,
                         schema_columns: dict[str, set[str]],
                         unknown_tables: list[str] | set[str] | None = None) -> list[str]:
        """AST 级字段校验：SQL 引用的每一列必须属于其表在 schema 中的真实列。

        Args:
            sql: 待校验 SQL
            schema_columns: {表名(小写): {列名小写...}} —— schema 白名单
            unknown_tables: 本次内省失败的表（「未知」而非「不存在」）

        Returns:
            错误列表（空 = 全部字段通过）。错误信息附带该表的可用列，
            供 LLM 修复直接参考（见管线 Step 6 / 修复 prompt）。

        解析规则：
        - 限定列（t.amount）：t 经别名映射到真实表后，查该表列集；
        - 无限定列：查「引用表全部真实列 ∪ CTE/派生表输出列 ∪ 顶层 SELECT 别名」，
          避免 ORDER BY/HAVING 引用输出别名（total）被误报；
        - CTE / 派生表列：只校验其内层 SELECT 输出列（计算不出则不误伤）。

        🔴 O-6：涉及 `unknown_tables` 的字段判断一律**不报**——
           - 限定列落在未知表上：它的列根本不知道；
           - 本条语句引用了任一未知表时，无限定列的归属无法判定（可能是那张表的列）；
           - CTE 体内引用了未知表时，CTE 的输出列集也是不完整的。
           代价是可能漏掉少量真幻觉列；收益是**不再把真实列判成幻觉**并触发改名。
        """
        errors: list[str] = []
        if not schema_columns:
            return errors  # 无白名单时跳过（向后兼容）
        clean = self._strip_fence(sql)
        try:
            parsed = sqlglot.parse(clean, read=self.dialect)
        except Exception:
            return errors  # 语法错误交给 validate_syntax 兜底

        unknown_scope = self._unknown_scope(unknown_tables)
        for stmt in parsed:
            if stmt is None:
                continue
            alias_map: dict[str, str] = {}
            derived_cols: dict[str, set[str]] = {}
            unknown_derived: set[str] = set()
            # CTE：输出列集合 + 体内真实表
            for cte in (getattr(stmt, "ctes", None) or ()):
                inner = cte.this
                if isinstance(inner, exp.Select):
                    cte_name = str(cte.alias_or_name).lower()
                    derived_cols[cte_name] = self._select_output_cols(inner)
                    # 用局部 map 收集，才能判断这个 CTE 是否引用了未知表；
                    # 再并回共享 alias_map（语义与原先直接写入相同）。
                    _cte_aliases: dict[str, str] = {}
                    self._collect_select_sources(inner, _cte_aliases, derived_cols)
                    alias_map.update(_cte_aliases)
                    if any(self._is_unknown(r, unknown_scope) for r in _cte_aliases.values()):
                        unknown_derived.add(cte_name)
            self._collect_select_sources(stmt, alias_map, derived_cols)
            # 本条语句是否涉及未知表：无限定列的归属无法判定（见 docstring）
            touches_unknown = any(self._is_unknown(r, unknown_scope)
                                  for r in alias_map.values())

            # 无限定列的作用域白名单（真实表列 ∪ CTE/派生表输出列）
            allowed_unqualified: set[str] = set()
            for real in alias_map.values():
                allowed_unqualified |= schema_columns.get(real, set())
            for cols in derived_cols.values():
                allowed_unqualified |= cols
            # SELECT 输出别名（如 SUM(total) AS grand 的 grand）：仅当在 ORDER BY /
            # GROUP BY / HAVING 中引用时才豁免。绝不能进全局白名单——否则 SELECT 投影里
            # 的幻觉列（如 orders 上不存在的 order_id）会被当成「输出别名」放行。
            select_aliases = self._top_select_aliases(stmt)

            for col in stmt.find_all(exp.Column):
                name = (col.name or "").strip().lower()
                if not name or name == "*":
                    continue
                qual = (col.table or "").strip().lower()
                # 跨库列 `db.table.col`：sqlglot 把 db 解析到 col.catalog；
                # 拼出限定全名后优先按全名解析，失败再退回裸 table qualifier。
                catalog = (col.catalog or "").strip().lower()
                qual_full = f"{catalog}.{qual}" if catalog and qual else (catalog or qual)
                if qual_full:
                    if qual_full in derived_cols:
                        if qual_full in unknown_derived:
                            continue  # 体内有未知表 ⇒ 输出列集不完整，不判
                        if name not in derived_cols[qual_full]:
                            errors.append(self._col_error(name, qual_full, derived_cols[qual_full]))
                        continue
                    real = alias_map.get(qual_full)
                    if real is None and qual and qual != qual_full:
                        real = alias_map.get(qual)
                    if real is None:
                        continue  # 表不存在由表校验兜底，避免重复报
                    if self._is_unknown(real, unknown_scope):
                        continue  # 内省失败 ⇒ 列为未知，⛔ 不判幻觉
                    real_cols = schema_columns.get(real, set())
                    if name not in real_cols:
                        errors.append(self._col_error(name, real, real_cols))
                elif name not in allowed_unqualified:
                    if touches_unknown:
                        continue  # 有未知表 ⇒ 这列可能属于它，宁可不报
                    is_alias_ref = (
                        name in select_aliases
                        and col.find_ancestor(exp.Order, exp.Group, exp.Having) is not None
                    )
                    if not is_alias_ref:
                        closest = self._closest_names(name, allowed_unqualified)
                        near = f"（最接近: {', '.join(closest)}）" if closest else ""
                        errors.append(f"字段 '{name}' 不存在于任何已引用表的字段中{near}")
        return errors

    # ---- 格式化 ----

    def format(self, sql: str, pretty: bool = True) -> str:
        """格式化 SQL（缩进、大写关键字等）。"""
        try:
            return sqlglot.transpile(sql, read=self.dialect, pretty=pretty)[0]
        except Exception as e:
            logger.warning(f"SQL 格式化失败: {e}")
            return sql  # 格式化失败返回原文

    # ---- 转译 ----

    def transpile(self, sql: str, to_dialect: str) -> str:
        """SQL 方言转译，如 sqlite -> postgres。"""
        try:
            return sqlglot.transpile(sql, read=self.dialect, write=to_dialect)[0]
        except Exception as e:
            logger.warning(f"SQL 方言转译失败: {e}")
            return sql

    # ---- 快速解析 ----

    def get_referenced_tables(self, sql: str) -> list[str]:
        """提取 SQL 中引用的所有表名。"""
        try:
            parsed = sqlglot.parse(sql, read=self.dialect)
            tables: list[str] = []
            for stmt in parsed:
                for t in stmt.find_all(exp.Table):
                    full = self._full_table(t)
                    if full:
                        tables.append(full)
            return list(dict.fromkeys(tables))  # 去重保序
        except Exception as e:
            logger.warning(f"SQL 表名提取失败: {e}")
            return []
