"""PostgreSQL connections, schema history and append-only events."""

import hashlib
import json
from pathlib import Path

import psycopg
from flask import current_app
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def connect():
    # Exiting the connection context commits on success and rolls back on error.
    return psycopg.connect(
        current_app.config["DATABASE_URL"],
        row_factory=dict_row,
        connect_timeout=5,
        options="-c timezone=UTC -c statement_timeout=15000 -c lock_timeout=4000",
    )


def scripts():
    root = Path(__file__).resolve().parent.parent / "migrations"
    files = sorted(root.glob("[0-9][0-9][0-9]_*.sql"))
    if not files:
        raise RuntimeError("Migration files missing")
    return {p.name: p.read_text(encoding="utf-8") for p in files}


def _versions():
    return {name: hashlib.sha256(sql.encode()).hexdigest() for name, sql in scripts().items()}


def _applied(conn):
    return {
        r["name"]: r["checksum"]
        for r in conn.execute("SELECT name, checksum FROM schema_migrations ORDER BY name")
    }


def migrate():
    with connect() as conn:
        conn.execute("SET LOCAL statement_timeout = '10min'")
        conn.execute("SELECT pg_advisory_xact_lock(7328001)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                name text PRIMARY KEY, checksum text NOT NULL,
                applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
            )
        """)
        actual, expected = _applied(conn), _versions()
        if list(actual.items()) != list(expected.items())[: len(actual)]:
            raise RuntimeError("Migration history diverged. Check versions before proceeding.")
        for name, sql in scripts().items():
            if name not in actual:
                conn.execute(sql)
                conn.execute(
                    "INSERT INTO schema_migrations(name,checksum) VALUES (%s,%s)", (name, expected[name])
                )


def ready():
    with connect() as conn:
        return (
            _applied(conn) == _versions()
            and conn.execute("SELECT to_regclass('time_entries') IS NOT NULL AS ok").fetchone()["ok"]
        )


def audit(conn, actor, action, entity_type, entity_id, before=None, after=None, reason=None):
    def data(value):
        if value is None:
            return None
        return Jsonb(value, dumps=lambda d: json.dumps(d, default=str, allow_nan=False))

    conn.execute(
        """
        INSERT INTO audit_events
        (org_id,actor_id,action,entity_type,entity_id,before_data,after_data,reason)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
    """,
        (
            actor["org_id"],
            actor["id"],
            action,
            entity_type,
            str(entity_id),
            data(before),
            data(after),
            reason,
        ),
    )
