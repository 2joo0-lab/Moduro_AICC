"""Restore Moduro PostgreSQL schema (empty chat tables) and 5,299 public welfare records.

Usage:
    uv run python scripts/restore_db.py
    uv run python scripts/restore_db.py --force   # drop and recreate the 7 tables first
"""

from __future__ import annotations

import argparse
import gzip
from pathlib import Path

import psycopg

from app.core.settings import ROOT, load_settings

CHAT_SCHEMA_SQL = ROOT / "sql" / "chat_schema.sql"
WELFARE_SEED_GZ = ROOT / "sql" / "welfare_public_data.sql.gz"
MANAGED_TABLES = (
    "messages",
    "conversations",
    "client_sessions",
    "central_welfare_detail",
    "central_welfare_list",
    "regional_welfare_detail",
    "regional_welfare_list",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--force",
        action="store_true",
        help="Drop existing chat/welfare tables before restoring (destructive).",
    )
    args = parser.parse_args()

    settings = load_settings()
    dsn = settings.database_url.replace("postgresql+psycopg://", "postgresql://", 1)

    with psycopg.connect(dsn, autocommit=False) as conn:
        existing = {
            row[0]
            for row in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            ).fetchall()
        }
        overlap = [t for t in MANAGED_TABLES if t in existing]
        if overlap and not args.force:
            print(
                f"Tables already exist ({', '.join(sorted(overlap))}). "
                "Skip restore to preserve data. Pass --force to recreate."
            )
            return

        if overlap and args.force:
            for table in MANAGED_TABLES:
                conn.execute(f'DROP TABLE IF EXISTS public."{table}" CASCADE')

        print(f"Applying {CHAT_SCHEMA_SQL.relative_to(ROOT)} ...")
        conn.execute(CHAT_SCHEMA_SQL.read_text(encoding="utf-8"))

        print(f"Restoring {WELFARE_SEED_GZ.relative_to(ROOT)} ...")
        with gzip.open(WELFARE_SEED_GZ, "rt", encoding="utf-8") as f:
            conn.execute(f.read())

        conn.commit()

        counts = {}
        for table in (
            "central_welfare_list",
            "central_welfare_detail",
            "regional_welfare_list",
            "regional_welfare_detail",
        ):
            counts[table] = conn.execute(f'SELECT count(*) FROM public."{table}"').fetchone()[0]

    print("Database restore complete!")
    for table, count in counts.items():
        print(f"  - {table}: {count:,} rows")
    print(
        "\nNext steps:\n"
        "  1) uv run --locked python -m scripts.migrate_message_checkpoints --schema-only\n"
        "  2) uv run python scripts/install_search_extensions.py\n"
        "  3) uv run python scripts/reindex_welfare.py --bm25-only"
    )


if __name__ == "__main__":
    main()
