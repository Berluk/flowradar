"""
migrate_sqlite_to_pg.py — One-time data migration: SQLite → PostgreSQL.

Copies all rows from whale_history.db (analysis_runs table) into the
PostgreSQL flowradar_dev database managed by Django.

Usage:
    # Dry-run (default) — prints rows that would be migrated, no DB writes:
    python scripts/migrate_sqlite_to_pg.py

    # Apply — inserts rows into PostgreSQL:
    python scripts/migrate_sqlite_to_pg.py --apply

Rules:
    - Idempotent: rows that already exist (same id) are skipped, not duplicated.
    - IDs are preserved so history URLs remain valid after cutover.
    - Run after `manage.py migrate` has created the analysis_runs table in PG.
    - The SQLite file is NOT deleted by this script — keep it until cutover.

Exit codes:
    0 — success (all rows migrated or skipped)
    1 — error (connection failure, schema mismatch, etc.)
"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

# ── Make repo root importable (script is in scripts/ subdirectory) ────────────
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "flowradar.settings.development")

import django  # noqa: E402

django.setup()

from django.db import connection  # noqa: E402

from apps.analysis.models import AnalysisRun  # noqa: E402

SQLITE_PATH = REPO_ROOT / "whale_history.db"


def _read_sqlite_rows(sqlite_path: Path) -> list[dict]:
    """Read all rows from SQLite analysis_runs table.

    Args:
        sqlite_path: Absolute path to the SQLite database file.

    Returns:
        List of row dicts with keys matching the Django model fields.
    """
    if not sqlite_path.exists():
        print(f"⚠️  SQLite file not found: {sqlite_path}")
        print("    Nothing to migrate.")
        return []

    conn = sqlite3.connect(str(sqlite_path))
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        cursor.execute(
            "SELECT id, run_at, ticker, mode, min_dom, chart_path, "
            "status, summary_json, ai_interpretation FROM analysis_runs"
        )
        rows = [dict(row) for row in cursor.fetchall()]
    except sqlite3.OperationalError as exc:
        print(f"❌ SQLite error: {exc}")
        sys.exit(1)
    finally:
        conn.close()

    return rows


def _migrate(rows: list[dict], *, apply: bool) -> None:
    """Insert SQLite rows into PostgreSQL, skipping already-existing IDs.

    Args:
        rows: List of row dicts from SQLite.
        apply: If True, write to PostgreSQL. If False, dry-run only.
    """
    if not rows:
        print("ℹ️  No rows in SQLite — nothing to migrate.")
        return

    existing_ids: set[int] = set(AnalysisRun.objects.values_list("id", flat=True))

    to_insert = [r for r in rows if r["id"] not in existing_ids]
    skipped = len(rows) - len(to_insert)

    print(f"\n📊 SQLite rows found : {len(rows)}")
    print(f"   Already in PG (skip): {skipped}")
    print(f"   To migrate          : {len(to_insert)}")

    if not to_insert:
        print("\n✅ Nothing to do — all rows already in PostgreSQL.")
        return

    if not apply:
        print("\n🔍 DRY-RUN — rows that would be inserted:")
        for row in to_insert[:10]:
            print(
                f"   id={row['id']:>5} | {row['ticker']:<6} | "
                f"{row['mode']:<6} | {row['status']:<7} | {row['run_at']}"
            )
        if len(to_insert) > 10:
            print(f"   ... and {len(to_insert) - 10} more")
        print("\n   Pass --apply to write these rows to PostgreSQL.")
        return

    # ── Apply — insert using raw SQL to preserve original IDs ─────────────────
    # Django's bulk_create ignores provided PKs when using sequences; use raw SQL
    # so the original integer IDs are kept intact (history URLs stay valid).
    insert_sql = """
        INSERT INTO analysis_runs
            (id, run_at, ticker, mode, min_dom, chart_path,
             status, summary_json, ai_interpretation)
        VALUES
            (%(id)s, %(run_at)s, %(ticker)s, %(mode)s, %(min_dom)s,
             %(chart_path)s, %(status)s, %(summary_json)s, %(ai_interpretation)s)
        ON CONFLICT (id) DO NOTHING
    """

    inserted = 0
    errors = 0
    with connection.cursor() as cur:
        for row in to_insert:
            try:
                cur.execute(insert_sql, row)
                inserted += 1
            except Exception as exc:
                print(f"   ⚠️  Skipping id={row['id']}: {exc}")
                errors += 1

    # Advance the PostgreSQL sequence past the highest migrated ID to prevent
    # future auto-increment collisions.
    if inserted > 0:
        max_id = max(r["id"] for r in to_insert)
        with connection.cursor() as cur:
            cur.execute(
                "SELECT setval(pg_get_serial_sequence('analysis_runs', 'id'), %s, true)",
                [max_id],
            )

    print(f"\n✅ Migrated {inserted} rows (errors: {errors})")
    if errors:
        print("   Review errors above and re-run to retry failed rows.")
        sys.exit(1)


def main() -> None:
    """Entry point — parse CLI args and run migration."""
    parser = argparse.ArgumentParser(description="Migrate analysis_runs from SQLite → PostgreSQL.")
    parser.add_argument(
        "--apply",
        action="store_true",
        default=False,
        help="Write rows to PostgreSQL. Without this flag, runs in dry-run mode.",
    )
    args = parser.parse_args()

    print("🗄️  FlowRadar — SQLite → PostgreSQL data migration")
    print(f"   Source: {SQLITE_PATH}")
    print("   Target: PostgreSQL (flowradar_dev)")
    print(f"   Mode  : {'APPLY' if args.apply else 'DRY-RUN'}")

    rows = _read_sqlite_rows(SQLITE_PATH)
    _migrate(rows, apply=args.apply)


if __name__ == "__main__":
    main()
