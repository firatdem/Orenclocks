"""The migration ledger alone cannot prove that clock operations will work."""

import pytest


@pytest.mark.parametrize(
    "change, undo",
    [
        (
            "ALTER TABLE login_attempts RENAME TO unavailable_login_attempts",
            "ALTER TABLE unavailable_login_attempts RENAME TO login_attempts",
        ),
        (
            "ALTER TABLE sessions RENAME COLUMN token_hash TO unavailable_hash",
            "ALTER TABLE sessions RENAME COLUMN unavailable_hash TO token_hash",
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
        "login-table",
        "session-column",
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
