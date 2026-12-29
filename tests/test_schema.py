"""The migration ledger alone cannot prove that clock operations will work."""

from uuid import uuid4

import pytest
from conftest import isolated_app, login, seed_crew, send

from orenclocks import db as schema
from orenclocks.services import clock


def _old_clock_in(conn, actor, op, data):
    # Exercise the real HTTP, session and receipt path against the previous
    # schema. Today's punch queries also need the deadline columns from 008.
    assert op == "clock-in"
    entry = conn.execute(
        """INSERT INTO time_entries (org_id, worker_id, job_id, phase_id, started_at)
           VALUES (%s, %s, %s, %s, clock_timestamp())
           RETURNING id, worker_id, job_id, phase_id, started_at, ended_at, voided_at, replaces_id""",
        (actor["org_id"], actor["id"], data["job_id"], data["phase_id"]),
    ).fetchone()
    entry["started_at"] = entry["started_at"].isoformat()
    schema.audit(conn, actor, "clock-in.open", "time_entry", entry["id"], after=entry)
    return {"entry": entry}, 201


@pytest.mark.parametrize("version", ["006", "007"])
def test_admin_upgrade_preserves_an_open_shift_session_and_receipt(monkeypatch, hashed, version):
    scripts = schema.scripts()
    previous = {name: sql for name, sql in scripts.items() if name[:3] <= version}
    with isolated_app() as application, application.app_context():
        with monkeypatch.context() as old:
            old.setattr(schema, "scripts", lambda: previous)
            schema.migrate()
        with schema.connect() as conn:
            crew = seed_crew(conn, hashed)
        client = application.test_client()
        login(client)
        key = uuid4()
        pair = {"job_id": crew["job_id"], "phase_id": crew["phase_id"]}
        with monkeypatch.context() as old:
            old.setattr(clock, "change", _old_clock_in)
            original = send(client, "/api/clock-in", pair, key)
        assert original.status_code == 201
        assert not schema.ready()

        schema.migrate()
        schema.migrate()
        assert schema.ready()
        replay = send(client, "/api/clock-in", pair, key)
        assert replay.headers["Idempotency-Replayed"] == "true" and replay.data == original.data
        entry = client.get("/api/status").json["entry"]
        assert entry["id"] == original.json["entry"]["id"] and entry["ended_at"] is None
        assert "auto_close_at" not in entry
        with schema.connect() as conn:
            assert not conn.execute("SELECT 1 FROM jobs WHERE auto_close_time IS NOT NULL OR review_after_8h").fetchone()
            assert conn.execute("SELECT COUNT(*) AS n FROM audit_events").fetchone()["n"] == 1
            assert conn.execute("SELECT job_number, site_address FROM jobs").fetchone() == {
                "job_number": None, "site_address": None
            }
            assert not conn.execute("SELECT 1 FROM users WHERE email IS NOT NULL").fetchone()
            assert not conn.execute("SELECT 1 FROM phases WHERE code IS NOT NULL").fetchone()
        assert send(client, "/api/clock-out", {"entry_id": entry["id"]}).status_code == 200


@pytest.mark.parametrize(
    "change, undo",
    [
        (
            "ALTER TABLE time_entries DISABLE TRIGGER reopen_overtime",
            "ALTER TABLE time_entries ENABLE TRIGGER reopen_overtime",
        ),
        (
            "ALTER TABLE login_attempts RENAME TO unavailable_login_attempts",
            "ALTER TABLE unavailable_login_attempts RENAME TO login_attempts",
        ),
        (
            "ALTER TABLE sessions RENAME COLUMN token_hash TO unavailable_hash",
            "ALTER TABLE sessions RENAME COLUMN unavailable_hash TO token_hash",
        ),
        (
            "ALTER TABLE jobs RENAME COLUMN job_number TO unavailable_number",
            "ALTER TABLE jobs RENAME COLUMN unavailable_number TO job_number",
        ),
        (
            "ALTER TABLE jobs RENAME COLUMN site_address TO unavailable_address",
            "ALTER TABLE jobs RENAME COLUMN unavailable_address TO site_address",
        ),
        (
            "ALTER TABLE phases RENAME COLUMN code TO unavailable_code",
            "ALTER TABLE phases RENAME COLUMN unavailable_code TO code",
        ),
        (
            "ALTER TABLE users RENAME COLUMN email TO unavailable_email",
            "ALTER TABLE users RENAME COLUMN unavailable_email TO email",
        ),
        (
            "ALTER INDEX jobs_number_per_org RENAME TO unavailable_index",
            "ALTER INDEX unavailable_index RENAME TO jobs_number_per_org",
        ),
        (
            "ALTER INDEX phases_code_per_org RENAME TO unavailable_index",
            "ALTER INDEX unavailable_index RENAME TO phases_code_per_org",
        ),
        (
            "ALTER INDEX one_open_shift RENAME TO unavailable_index",
            "ALTER INDEX unavailable_index RENAME TO one_open_shift",
        ),
        (
            "ALTER TABLE time_entries RENAME CONSTRAINT time_entries_no_overlap TO unavailable_exclusion",
            "ALTER TABLE time_entries RENAME CONSTRAINT unavailable_exclusion TO time_entries_no_overlap",
        ),
        (
            "ALTER TABLE time_entries RENAME CONSTRAINT open_shift_active_worker TO unavailable_fk",
            "ALTER TABLE time_entries RENAME CONSTRAINT unavailable_fk TO open_shift_active_worker",
        ),
        (
            "ALTER TABLE audit_events DISABLE TRIGGER audit_is_append_only",
            "ALTER TABLE audit_events ENABLE TRIGGER audit_is_append_only",
        ),
        (
            "ALTER TABLE action_receipts DISABLE TRIGGER receipt_must_finish",
            "ALTER TABLE action_receipts ENABLE TRIGGER receipt_must_finish",
        ),
        (
            "ALTER TABLE recovery_state RENAME TO unavailable_generation",
            "ALTER TABLE unavailable_generation RENAME TO recovery_state",
        ),
        (
            "DELETE FROM recovery_state",
            "INSERT INTO recovery_state DEFAULT VALUES",
        ),
    ],
    ids=[
        "overtime-trigger",
        "login-table",
        "session-column",
        "job-number-column",
        "site-address-column",
        "phase-code-column",
        "user-email-column",
        "job-number-index",
        "phase-code-index",
        "open-shift-index",
        "overlap-constraint",
        "active-worker-constraint",
        "audit-trigger",
        "receipt-trigger",
        "recovery-table",
        "recovery-row",
    ],
)
def test_readiness_detects_drift_despite_intact_ledger(app, db, change, undo):
    assert db.info.dbname.startswith("pc_test_")
    client = app.test_client()
    assert client.get("/health/ready").status_code == 200
    # The HTTP probe uses a separate connection, so the changes must be committed.
    db.execute(change)
    try:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
        assert response.status_code == 503 and response.json == {"status": "not_ready"}
    finally:
        db.execute(undo)
    assert client.get("/health/ready").status_code == 200
