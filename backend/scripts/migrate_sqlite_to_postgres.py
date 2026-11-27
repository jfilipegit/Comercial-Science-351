r"""
Script de Migração Idempotente: SQLite -> PostgreSQL (Science 351).

Copia todas as tabelas operacionais e a cache científica (`leads`, `lead_signals`,
`lead_decision_makers`, `lead_enrichment_runs`, `feasibility_reports`, `scientific_cache`),
sincroniza sequências de identidade PostgreSQL e valida as 4 vistas analíticas.

Exemplo:
  .\venv\Scripts\python.exe backend\scripts\migrate_sqlite_to_postgres.py
  .\venv\Scripts\python.exe backend\scripts\migrate_sqlite_to_postgres.py --verify-only
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import psycopg  # noqa: E402
from db_core import init_postgres_schema, mask_database_url  # noqa: E402
from scientific_engine.config import DATABASE_URL, DB_PATH  # noqa: E402

TABLES_IN_ORDER: List[Tuple[str, str]] = [
    ("leads", "id"),
    ("lead_signals", "id"),
    ("lead_decision_makers", "id"),
    ("lead_enrichment_runs", "id"),
    ("feasibility_reports", "id"),
    ("scientific_cache", "cache_key"),
]


def _coerce_pg_value(table_name: str, col_name: str, val: Any) -> Any:
    if col_name == "sifide_rate":
        if val in (None, ""):
            return 0.825
        if isinstance(val, str):
            raw = val.replace("%", "").strip()
            try:
                num = float(raw)
                return round(num / 100.0, 4) if num > 1.0 else num
            except ValueError:
                return 0.825
    if table_name == "leads" and col_name in ("scientist_approved", "proposal_generated", "bench_hours", "technician_hours", "lead_score"):
        if val in (None, ""):
            return 0
        return int(float(val))
    if table_name == "leads" and col_name in ("estimated_budget", "consumables_cost", "proposal_discount"):
        if val in (None, ""):
            return 0.0
        return float(val)
    return val


def _get_pg_columns(pg_cur: psycopg.Cursor[Any], table_name: str) -> List[str]:
    pg_cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        ORDER BY ordinal_position
        """,
        (table_name,),
    )
    return [r[0] for r in pg_cur.fetchall()]


def migrate_sqlite_to_postgres(
    sqlite_path: str = DB_PATH,
    database_url: str = DATABASE_URL,
    verify_only: bool = False,
) -> Dict[str, Any]:
    if not database_url or not database_url.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("DATABASE_URL PostgreSQL não está configurado no .env / ambiente.")

    sqlite_conn = sqlite3.connect(sqlite_path)
    sqlite_conn.row_factory = sqlite3.Row
    s_cur = sqlite_conn.cursor()

    init_postgres_schema(database_url)

    results: Dict[str, Any] = {
        "sqlite_path": sqlite_path,
        "database_url": mask_database_url(database_url),
        "verify_only": verify_only,
        "tables": {},
        "analytical_views": {},
    }

    with psycopg.connect(database_url, connect_timeout=5) as pg_conn:
        with pg_conn.cursor() as pg_cur:
            for table_name, pk_col in TABLES_IN_ORDER:
                try:
                    s_cur.execute(f"SELECT * FROM {table_name}")
                    rows = s_cur.fetchall()
                except sqlite3.OperationalError:
                    rows = []

                sqlite_count = len(rows)
                if not verify_only and rows:
                    pg_cols = _get_pg_columns(pg_cur, table_name)
                    sqlite_cols = list(rows[0].keys())
                    common_cols = [col for col in sqlite_cols if col in pg_cols]

                    col_list = ", ".join(common_cols)
                    placeholders = ", ".join(["%s"] * len(common_cols))
                    non_pk_cols = [col for col in common_cols if col != pk_col]
                    update_clause = ", ".join(f"{col} = EXCLUDED.{col}" for col in non_pk_cols)

                    upsert_sql = (
                        f"INSERT INTO {table_name} ({col_list}) VALUES ({placeholders}) "
                        f"ON CONFLICT ({pk_col}) DO UPDATE SET {update_clause}"
                    )
                    payload = [
                        tuple(_coerce_pg_value(table_name, col, r[col]) for col in common_cols)
                        for r in rows
                    ]
                    pg_cur.executemany(upsert_sql, payload)

                    if pk_col == "id":
                        pg_cur.execute(
                            f"SELECT setval(pg_get_serial_sequence('{table_name}', 'id'), "
                            f"COALESCE((SELECT MAX(id) FROM {table_name}), 1), true)"
                        )

                pg_cur.execute(f"SELECT COUNT(*) FROM {table_name}")
                pg_count = int(pg_cur.fetchone()[0])
                results["tables"][table_name] = {
                    "sqlite_rows": sqlite_count,
                    "postgres_rows": pg_count,
                    "in_sync": sqlite_count == pg_count,
                }

            pg_conn.commit()

            for view_name in (
                "v_pipeline_tiers",
                "v_sector_directive_matrix",
                "v_enrichment_and_rag_funnel",
                "v_top_actionable_leads",
            ):
                pg_cur.execute(f"SELECT COUNT(*) FROM {view_name}")
                results["analytical_views"][view_name] = int(pg_cur.fetchone()[0])

    sqlite_conn.close()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Migração idempotente SQLite -> PostgreSQL (Science 351)")
    parser.add_argument("--sqlite-path", default=DB_PATH, help="Caminho para o ficheiro SQLite de origem")
    parser.add_argument("--database-url", default=DATABASE_URL, help="DSN PostgreSQL de destino")
    parser.add_argument("--verify-only", action="store_true", help="Apenas validar contagens sem escrever")
    args = parser.parse_args()

    try:
        res = migrate_sqlite_to_postgres(
            sqlite_path=args.sqlite_path,
            database_url=args.database_url,
            verify_only=args.verify_only,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        all_synced = all(v["in_sync"] for v in res["tables"].values())
        return 0 if all_synced else 2
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
