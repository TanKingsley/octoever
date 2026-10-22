"""采集落地表 × 提取结果表 → 一张「总表」视图（NL2SQL 可直接问答）。

## 为什么不合并成一张表

提取结果的列名由模型输出决定（`title` / `content` / `summary` / `status` 极常见），
而落地表自己就有 `title` / `content` / `url` / `task_id` / `created_at`，外加用户在
爬虫配置里定义的**自定义抓取字段**（`crawl/persist.py::_build_rows` 平铺成列）。
提取侧的列名映射（`engine_persist._field_column_map`）只防结果表自己的元数据列，
不防落地表的列 ⇒ 合表时 `add_missing_columns` 会认为"列已存在"而跳过，写入直接把
爬虫原文覆盖掉，**零报错、零审计**。

所以两张表各守各的命名空间，这里只做一层**只读拼接**：

    落地表全部列（原名） + 结果表除 `source_ref` 外的列（一律 `ext_` 前缀）

## 视图名

`<结果表>_view`。同一采集源可以被多个提取任务消费（`crawl_source_ids` 是列表），
每个任务有自己的结果表 ⇒ 每个结果表一张视图，互不覆盖，也不会出现"这张总表到底
代表哪个任务"的歧义。

## 刷新时机

- 提取结果落库后（`engine_persist`）：结果表可能刚建、也可能新增了字段列；
- 爬虫落库后（`crawl/persist.py`）：落地表可能新增了自定义字段。
  视图的列在**建视图那一刻**就展开了（`c.*` 也会被展开），不刷新就看不到新列。

失败一律降级：视图是查询便利层，不是数据真值，⛔ 绝不能因为它阻断落库。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def view_name_for(result_table: str) -> str:
    """`<结果表>_view`（标识符上限 64）。

    ⚠️ 超长时截**结果表**、保 `_view` 后缀：整体截断会把后缀切掉，
       极端情况下视图名还会与结果表同名（`refresh_landing_view` 会当成"同名是表"跳过）。
    """
    base = (result_table or "").strip()
    return f"{base[:59]}_view" if base else ""


def same_database(a, b) -> bool:
    """两个 engine 是否指向同一个库（视图不能跨库 join；不同数据源直接跳过）。"""
    try:
        return a.url.render_as_string(hide_password=False) == b.url.render_as_string(hide_password=False)
    except Exception:  # noqa: BLE001 取不到 URL 就按"不同库"保守处理
        return False


def _emit(emit, level: str, msg: str) -> None:
    if emit is not None:
        emit(level, msg)
    else:
        logger.debug("[landing_view] %s", msg)


def _unique(name: str, used: set[str]) -> str:
    """列名去重：落地表若已有一个恰好叫 `ext_x` 的自定义字段，前缀化后会撞名。"""
    col, n = name, 2
    while col in used:
        col = f"{name}_{n}"[:64]
        n += 1
    used.add(col)
    return col


def refresh_landing_view(engine, *, landing_table: str, result_table: str, emit=None) -> str | None:
    """建/重建 `<结果表>_view`，返回视图名；不满足条件时返回 None 并说明原因。

    跳过条件（都会记一条原因，⛔ 别静默）：
      - 落地表或结果表不存在（提取还没跑过 / 源已删）
      - 结果表或落地表没有 `source_ref`（无法定位同一行）
      - 同名对象已存在但不是视图（不覆盖用户的东西）
    """
    import sqlalchemy as sa

    landing = (landing_table or "").strip()
    result = (result_table or "").strip()
    if not landing or not result:
        return None

    insp = sa.inspect(engine)
    tables = set(insp.get_table_names())
    if landing not in tables:
        _emit(emit, "INFO", f"总表视图跳过：落地表 {landing} 不存在")
        return None
    if result not in tables:
        _emit(emit, "INFO", f"总表视图跳过：结果表 {result} 尚未生成")
        return None

    title = view_name_for(result)
    if title in tables:            # 是**表**不是视图 ⇒ 用户的东西，别覆盖
        _emit(emit, "WARN", f"总表视图跳过：{title} 已是一张表（不覆盖同名对象）")
        return None

    lcols = [c["name"] for c in insp.get_columns(landing)]
    rcols = [c["name"] for c in insp.get_columns(result)]
    if "source_ref" not in lcols or "source_ref" not in rcols:
        _emit(emit, "WARN", f"总表视图跳过：{landing}/{result} 缺少 source_ref 列")
        return None

    prep = engine.dialect.identifier_preparer
    q = prep.quote
    used: set[str] = set(lcols)    # 落地表列名原样占用；ext_ 前缀列必须避开它们
    select = [f"{q('c')}.{q(c)}" for c in lcols]
    for c in rcols:
        if c == "source_ref":
            continue
        select.append(f"{q('e')}.{q(c)} AS {q(_unique(f'ext_{c}', used))}")
    sql = (
        f"SELECT {', '.join(select)} "
        f"FROM {q(landing)} AS {q('c')} "
        f"LEFT JOIN {q(result)} AS {q('e')} "
        f"ON {q('e')}.{q('source_ref')} = {q('c')}.{q('source_ref')}"
    )

    dialect = (engine.dialect.name or "").lower()
    with engine.begin() as conn:
        # ⚠️ PostgreSQL 的 CREATE OR REPLACE 不许改已有列的**顺序/名字**；落地表新增一个
        #    自定义抓取列就会让它落在视图列中间 ⇒ 直接报错、视图从此停在旧形状。
        #    所以 PG 走 DROP+CREATE（同一事务里，对读方是原子的）。
        if dialect in ("mysql", "mariadb", "oracle", "clickhouse"):
            conn.execute(sa.text(f"CREATE OR REPLACE VIEW {q(title)} AS {sql}"))
        else:
            conn.execute(sa.text(f"DROP VIEW IF EXISTS {q(title)}"))
            conn.execute(sa.text(f"CREATE VIEW {q(title)} AS {sql}"))
    _emit(emit, "INFO", f"总表视图已就绪: {title}（{len(lcols)} 列 + {len(select) - len(lcols)} 列 extracted）")
    return title
