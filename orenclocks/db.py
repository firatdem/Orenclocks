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


# A migration checksum describes what ran, not what is still present. Compare
# against the live catalog without scanning the installation's business data.
_COLUMNS = {
    "organizations": "id singleton name timezone",
    "users": "id org_id username display_name email password_hash role active must_change_password",
    "sessions": "token_hash org_id user_id expires_at last_seen_at",
    "login_attempts": "bucket failures expires_at",
    "jobs": "id org_id name active job_number site_address review_after_8h auto_close_time",
    "phases": "id org_id name active code",
    "job_phases": "org_id job_id phase_id active",
    "time_entries": (
        "id org_id worker_id job_id phase_id started_at ended_at voided_at replaces_id requires_active_worker "
        "auto_close_at estimated_end"
    ),
    "audit_events": "id org_id actor_id action entity_type entity_id before_data after_data reason occurred_at",
    "action_receipts": "org_id actor_id action_key operation fingerprint status response created_at expires_at",
    "recovery_state": "singleton generation",
    "overtime_approvals": "org_id worker_id job_id work_day timezone entry_ids approved_by approved_at",
}


def _tables_ready(conn):
    rows = conn.execute(
        """
        SELECT c.relname, array_agg(a.attname::text) AS columns
          FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid
         WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
           AND c.relname = ANY(%s) AND a.attnum > 0 AND NOT a.attisdropped
         GROUP BY c.relname
        """,
        (list(_COLUMNS),),
    )
    found = {row["relname"]: row["columns"] for row in rows}
    return all(set(columns.split()).issubset(found.get(table, ())) for table, columns in _COLUMNS.items())


def _invariants_ready(conn):
    return conn.execute("""
        SELECT
          (SELECT count(*) = 1 FROM public.recovery_state WHERE singleton AND generation IS NOT NULL)
          AND (
            SELECT count(*) = 3 FROM pg_index i
              JOIN (VALUES
                ('public.time_entries'::regclass, to_regclass('public.one_open_shift'), 'worker_id'),
                ('public.jobs'::regclass, to_regclass('public.jobs_number_per_org'), 'lower(job_number)'),
                ('public.phases'::regclass, to_regclass('public.phases_code_per_org'), 'lower(code)')
              ) AS required(table_oid, index_oid, second_key)
                ON i.indrelid = required.table_oid AND i.indexrelid = required.index_oid
             WHERE i.indisvalid AND i.indisready AND i.indisunique AND i.indpred IS NOT NULL
               AND i.indnkeyatts = 2
               AND pg_get_indexdef(i.indexrelid, 1, false) = 'org_id'
               AND pg_get_indexdef(i.indexrelid, 2, false) = required.second_key
          )
          AND (
            SELECT count(*) = 9 FROM pg_constraint c
             WHERE c.convalidated AND (c.conrelid, c.conname, c.contype) IN (
                ('public.organizations'::regclass, 'organizations_singleton_key', 'u'),
                ('public.time_entries'::regclass, 'time_entries_no_overlap', 'x'),
                ('public.time_entries'::regclass, 'open_shift_active_worker', 'f'),
                ('public.time_entries'::regclass, 'valid_auto_close_end', 'c'),
                ('public.jobs'::regclass, 'valid_cutoff_minute', 'c'),
                ('public.overtime_approvals'::regclass, 'overtime_approvals_pkey', 'p'),
                ('public.audit_events'::regclass, 'audit_requires_actor', 'c'),
                ('public.action_receipts'::regclass, 'action_receipts_pkey', 'p'),
                ('public.recovery_state'::regclass, 'recovery_state_pkey', 'p')
             )
          )
          AND (
            SELECT count(*) = 3 FROM pg_trigger
             WHERE tgenabled IN ('O','A') AND NOT tgisinternal AND (tgrelid, tgname) IN (
                ('public.audit_events'::regclass, 'audit_is_append_only'),
                ('public.time_entries'::regclass, 'reopen_overtime'),
                ('public.action_receipts'::regclass, 'receipt_must_finish')
             )
          ) AS ok
    """).fetchone()["ok"]


def ready():
    with connect() as conn:
        return _applied(conn) == _versions() and _tables_ready(conn) and _invariants_ready(conn)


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
