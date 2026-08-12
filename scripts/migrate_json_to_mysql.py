#!/usr/bin/env python3
"""
One-shot: migrate all JSON data from data/ to MySQL octoever_meta.

Usage:
    python scripts/migrate_json_to_mysql.py

Dry-run (print counts only, don't write):
    python scripts/migrate_json_to_mysql.py --dry-run
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

# ── setup path ────────────────────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from octoever.config import settings
from octoever.models.base import get_meta_engine, Base


def parse_dt(val: str) -> datetime | None:
    """Parse JSON timestamp string → datetime.  Empty string → None."""
    if not val or not isinstance(val, str) or not val.strip():
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(val.strip(), fmt)
        except ValueError:
            continue
    return None


# ── helper: bulk insert ───────────────────────────────────────────────
def insert_rows(conn, table_name: str, columns: list[str], rows: list[list], engine) -> int:
    """Bulk insert rows into a table.  Returns number inserted."""
    if not rows:
        return 0
    from sqlalchemy import text
    cols = ", ".join(f"`{c}`" for c in columns)
    placeholders = ", ".join([f":{c}" for c in columns])
    sql = text(f"INSERT IGNORE INTO `{table_name}` ({cols}) VALUES ({placeholders})")
    # remove SQLAlchemy column-key quotes from parameter names
    for row in rows:
        params = {}
        for col, val in zip(columns, row):
            if isinstance(val, (list, dict)):
                params[col] = json.dumps(val, ensure_ascii=False)
            else:
                params[col] = val
        conn.execute(sql, params)
    return len(rows)


# ── main ──────────────────────────────────────────────────────────────
def main(dry_run: bool = False):
    data_dir = Path(settings.project_root) / "data"

    engine = get_meta_engine()
    conn = engine.connect()

    all_counts: dict[str, int] = {}

    def log(msg: str) -> None:
        print(f"  {msg}")

    def migrate_file(tenant_id: str, json_path: Path, table: str,
                     field_map: dict[str, str] | None = None,
                     extra_cols: dict[str, object] | None = None,
                     dt_fields: set[str] | None = None,
                     json_fields: set[str] | None = None):
        """Migrate one JSON file → one table.

        - field_map: rename JSON keys → DB columns  (e.g. {"id": "tenant_id"})
        - extra_cols: constant columns added to every row
        - dt_fields: column names that need string → datetime conversion
        - json_fields: column names to pass through as-is (JSON columns)
        """
        if not json_path.exists():
            return
        data = json.loads(json_path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return
        if not data:
            return

        # determine columns from first row + extra_cols
        first = data[0]
        col_names = list(first.keys())
        if field_map:
            col_names = [field_map.get(c, c) for c in col_names]
        if extra_cols:
            col_names = list(extra_cols.keys()) + col_names

        rows: list[list] = []
        for item in data:
            row = []
            if extra_cols:
                row.extend(extra_cols.values())
            for key in first.keys():
                val = item.get(key)
                db_key = field_map.get(key, key) if field_map else key
                # datetime conversion
                if dt_fields and db_key in dt_fields:
                    val = parse_dt(val) if isinstance(val, str) else val
                # json fields pass through as-is
                row.append(val)
            rows.append(row)

        if dry_run:
            print(f"  [{table}] {len(rows)} rows from {json_path.relative_to(data_dir)}")
            return

        count = insert_rows(conn, table, col_names, rows, engine)
        if count:
            log(f"{table}: {count} rows")

        all_counts[table] = all_counts.get(table, 0) + count

    # ── dt_fields used everywhere ─────────────────────────────────────
    dt_set = {"created_at", "updated_at", "started_at", "finished_at",
              "last_login_at", "locked_until", "last_called_at",
              "blocked_at", "triggered_at", "completed_at", "locked_at",
              "timestamp", "reviewed_at", "expires_at"}

    json_set = {"tenant_ids", "fields", "rule_mappings", "extracted",
                "confidence", "source", "exec_settings", "logs",
                "failure_items", "cursor", "schedule_history",
                "config", "trigger_config", "channels", "recipients",
                "conditions", "condition_groups", "scope_config",
                "warn_channels", "limit_channels", "rows", "columns",
                "followup_questions", "tables", "tags", "stages",
                "corrections", "backup_auditors", "transfer_targets",
                "config_ids", "scope_ids", "config_types", "card_data"}

    print("OctoEver JSON → MySQL migration")
    print(f"  Meta DB: {settings.meta_database_url}")
    print()

    # ── 1. 全局表 ─────────────────────────────────────────────────────
    print("─ Global tables ─")

    # tenants — JSON field "id" → DB column "tenant_id"
    migrate_file("", data_dir / "tenants.json", "tenants",
                 field_map={"id": "tenant_id"}, dt_fields=dt_set)

    # users
    migrate_file("", data_dir / "users.json", "users",
                 dt_fields=dt_set, json_fields=json_set)

    # ── 2. 租户表 ─────────────────────────────────────────────────────
    # discover tenant dirs (skip non-directories, system dirs)
    tenant_dirs = sorted(
        d for d in data_dir.iterdir()
        if d.is_dir() and not d.name.startswith(".") and d.name not in ("chroma", "models", "logs", "examples")
    )

    # File → Table mapping per tenant
    PER_TENANT_FILES = [
        # (json_filename, table_name)
        ("conversations.json", "conversations"),
        ("conversation_turns.json", "conversation_turns"),
        ("query_history.json", "query_history"),
        ("fewshot.json", "fewshot_examples"),
        ("prompt_templates.json", "prompt_templates"),
        ("insight_templates.json", "insight_templates"),
        ("insight_feedback.json", "insight_feedback"),
        ("extraction_configs.json", "extraction_configs"),
        ("extraction_models.json", "extraction_models"),
        ("extraction_tasks.json", "extraction_tasks"),
        ("chain_tasks.json", "chain_tasks"),
        ("chain_policies.json", "dag_policies"),
        ("cost_models.json", "cost_models"),
        ("review_rules.json", "review_rules"),
        ("review_auditors.json", "review_auditors"),
        ("review_records.json", "review_records"),
        ("review_logs.json", "review_logs"),
        ("alert_channels.json", "alert_channels"),
        ("alert_rules.json", "alert_rules"),
        ("alert_history.json", "alert_history"),
        ("schedule_policies.json", "schedule_policies"),
        ("audit_log.json", "audit_log"),
        # favorites.json — dict with items/groups, handled separately
        # shares.json — dict keyed by share ID, handled separately
        # boards.json handled separately (embedded cards → board_cards)
        ("approvals.json", "approvals"),
        ("docs.json", "docs"),
        # doc_config.json — dict (single row per tenant), handled separately
        # annotations.json — not yet implemented (no data files exist)
    ]

    COST_FILES = [
        # (json_filename, record_type)
        ("cost_records.json", "extraction"),
        ("cost_records_nl2sql.json", "nl2sql"),
    ]

    for td in tenant_dirs:
        tid = td.name
        print(f"\n─ Tenant: {tid} ─")

        # standard 1:1 files
        for fname, table in PER_TENANT_FILES:
            migrate_file(tid, td / fname, table,
                         extra_cols={"tenant_id": tid},
                         dt_fields=dt_set, json_fields=json_set)

        # cost records — uses record_type discriminator
        for fname, rec_type in COST_FILES:
            migrate_file(tid, td / fname, "cost_records",
                         extra_cols={"tenant_id": tid, "record_type": rec_type},
                         dt_fields=dt_set, json_fields=json_set)

        # ── favorites.json (dict: {"items": [...], "groups": [...]}) ──
        fav_path = td / "favorites.json"
        if fav_path.exists():
            fav_data = json.loads(fav_path.read_text(encoding="utf-8"))
            if isinstance(fav_data, dict):
                items = fav_data.get("items", [])
                if items:
                    # rename "group" → "group_name" to match DB column
                    fav_rows = []
                    for item in items:
                        row = dict(item)
                        if "group" in row:
                            row["group_name"] = row.pop("group")
                        fav_rows.append(row)
                    migrate_list(tid, fav_rows, "favorites",
                                 dt_fields=dt_set, dry_run=dry_run, conn=conn)

        # ── shares.json (dict keyed by share ID) ─────────────────────────
        shar_path = td / "shares.json"
        if shar_path.exists():
            shar_data = json.loads(shar_path.read_text(encoding="utf-8"))
            if isinstance(shar_data, dict):
                shar_rows = list(shar_data.values())
                if shar_rows:
                    migrate_list(tid, shar_rows, "shares",
                                 dt_fields=dt_set, dry_run=dry_run, conn=conn)

        # ── doc_config.json (dict — single row per tenant) ───────────────
        dc_path = td / "doc_config.json"
        if dc_path.exists():
            dc_data = json.loads(dc_path.read_text(encoding="utf-8"))
            if isinstance(dc_data, dict):
                # doc_config has tenant_id as PK — insert manually (migrate_list
                # always prepends tenant_id, which would duplicate it here)
                dc_data["tenant_id"] = tid
                if not dry_run:
                    cols = list(dc_data.keys())
                    iv = ", ".join(f"`{c}`" for c in cols)
                    ph = ", ".join(f":{c}" for c in cols)
                    from sqlalchemy import text as _t2
                    conn.execute(_t2(f"INSERT IGNORE INTO `doc_config` ({iv}) VALUES ({ph})"), dc_data)
                    conn.commit()
                    log(f"doc_config: 1 row")
                else:
                    print(f"  [doc_config] 1 row")
        sem_path = td / "semantic.json"
        if sem_path.exists():
            raw = json.loads(sem_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                # terms
                if raw.get("terms"):
                    migrate_list(tid, raw["terms"], "semantic_terms",
                                 dt_fields=dt_set, dry_run=dry_run, conn=conn)
                # metrics
                if raw.get("metrics"):
                    migrate_list(tid, raw["metrics"], "semantic_metrics",
                                 dt_fields=dt_set, dry_run=dry_run, conn=conn)
                # relations
                if raw.get("relations"):
                    migrate_list(tid, raw["relations"], "semantic_relations",
                                 dt_fields=dt_set, dry_run=dry_run, conn=conn)
                # folders (stored as list of folder name strings)
                for folder_list, folder_type in [
                    (raw.get("term_folders", []), "term"),
                    (raw.get("metric_folders", []), "metric"),
                ]:
                    if folder_list:
                        folder_rows = [{"name": str(f), "folder_type": folder_type}
                                       for f in folder_list]
                        migrate_list(tid, folder_rows, "semantic_folders",
                                     dry_run=dry_run, conn=conn)

        # ── boards → board_cards (embedded cards array) ───────────────
        boards_path = td / "boards.json"
        if boards_path.exists():
            boards_data = json.loads(boards_path.read_text(encoding="utf-8"))
            if isinstance(boards_data, list):
                # Insert boards (without cards field)
                board_rows = []
                for board in boards_data:
                    board_rows.append({
                        "id": board["id"],
                        "name": board.get("name", ""),
                        "created_at": board.get("created_at", ""),
                        "updated_at": board.get("updated_at", board.get("created_at", "")),
                    })
                if board_rows:
                    migrate_list(tid, board_rows, "boards",
                                 dt_fields=dt_set, dry_run=dry_run, conn=conn)
                # Extract board_cards
                board_cards_rows: list[dict] = []
                for board in boards_data:
                    for card in board.get("cards", []):
                        card["board_id"] = board["id"]
                        board_cards_rows.append(card)
                if board_cards_rows:
                    board_card_keys = {"id", "board_id", "question", "sql",
                                       "chart_type", "x_col", "y_col", "y2_col",
                                       "width", "position", "created_at"}
                    cleaned = [{k: v for k, v in row.items() if k in board_card_keys}
                               for row in board_cards_rows]
                    if not dry_run:
                        from sqlalchemy import text as _t
                        for card in cleaned:
                            cc = list(card.keys())
                            cv = ", ".join(f"`{c}`" for c in cc)
                            ph = ", ".join(f":{c}" for c in cc)
                            params = {}
                            for k, v in card.items():
                                if isinstance(v, (list, dict)):
                                    params[k] = json.dumps(v, ensure_ascii=False)
                                elif k in dt_set and isinstance(v, str):
                                    params[k] = parse_dt(v)
                                else:
                                    params[k] = v
                            conn.execute(_t(f"INSERT IGNORE INTO `board_cards` ({cv}) VALUES ({ph})"), params)
                        conn.commit()
                        log(f"board_cards: {len(cleaned)} rows")
                    else:
                        print(f"  [board_cards] {len(cleaned)} rows")

        # ── extraction_results/*.json ─────────────────────────────────
        er_dir = td / "extraction_results"
        if er_dir.is_dir():
            count_er = 0
            for rf in sorted(er_dir.glob("*.json")):
                try:
                    data = json.loads(rf.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(data, list):
                    for row in data:
                        row["task_type"] = "extraction"
                    count_er += migrate_result_file(tid, data, conn, dt_set, dry_run)
            if count_er:
                if dry_run:
                    print(f"  [extraction_results] {count_er} rows from extraction_results/")
                else:
                    log(f"extraction_results: {count_er} rows")

        # ── chain_results/*.json ──────────────────────────────────────
        cr_dir = td / "chain_results"
        if cr_dir.is_dir():
            count_cr = 0
            for rf in sorted(cr_dir.glob("*.json")):
                try:
                    data = json.loads(rf.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(data, list):
                    for row in data:
                        row["task_type"] = "chain"
                        # Prefix ID to avoid collision with extraction_results
                        if "id" in row:
                            row["id"] = "ch-" + row["id"]
                    count_cr += migrate_result_file(tid, data, conn, dt_set, dry_run)
            if count_cr:
                if dry_run:
                    print(f"  [extraction_results] {count_cr} rows from chain_results/")
                else:
                    log(f"extraction_results (chain): {count_cr} rows")

    # ── done ──────────────────────────────────────────────────────────
    if dry_run:
        print("\n=== DRY RUN COMPLETE (no data written) ===")
    else:
        conn.commit()
        print(f"\n✅ Migration complete!")

    conn.close()
    engine.dispose()


# ── helpers for in-memory data (semantic, board_cards, results) ──────

def migrate_list(tenant_id: str, data: list[dict], table: str,
                 dt_fields: set[str] | None = None,
                 dry_run: bool = False,
                 conn=None) -> int:
    """Insert a list of dicts that already has the right column names."""
    if not data:
        return 0
    first = data[0]
    cols = list(first.keys())
    # inject tenant_id at front
    cols = ["tenant_id"] + cols

    dt_set = dt_fields or set()
    rows = []
    for item in data:
        row = [tenant_id]
        for key in first.keys():
            val = item.get(key)
            if key in dt_set and isinstance(val, str):
                val = parse_dt(val)
            row.append(val)
        rows.append(row)

    if dry_run:
        print(f"  [{table}] {len(rows)} rows")
        return len(rows)

    count = insert_rows(conn, table, cols, rows, conn.engine)
    return count


def migrate_result_file(tenant_id: str, data: list[dict], conn,
                        dt_set: set[str], dry_run: bool) -> int:
    """Insert extraction/chain result records."""
    if not data:
        return 0
    # known columns for extraction_results table
    RESULT_COLS = {"id", "task_id", "task_type", "index", "source_ref",
                   "source_content", "extracted", "confidence", "raw_response",
                   "status", "error", "duration_ms", "model_name",
                   "token_usage", "saved_to_db", "created_at"}
    # filter & normalize
    clean = []
    for item in data:
        row = {k: v for k, v in item.items() if k in RESULT_COLS}
        row.setdefault("task_type", "extraction")
        clean.append(row)
    first = clean[0]
    cols = ["tenant_id"] + list(first.keys())
    rows = []
    for item in clean:
        row = [tenant_id]
        for key in first.keys():
            val = item.get(key)
            if key in dt_set and isinstance(val, str):
                val = parse_dt(val)
            row.append(val)
        rows.append(row)

    if dry_run:
        return len(rows)

    insert_rows(conn, "extraction_results", cols, rows, conn.engine)
    return len(rows)


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    main(dry_run=dry)
