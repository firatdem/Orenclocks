"""Review races, stale forms and the limits of supervisor authority."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from conftest import login, send

from orenclocks.repositories import management as repo
from orenclocks.services import clock, management

ENTRIES = "/api/management/entries"
PERIOD = "?start=2025-01-15&end=2025-01-16"


def signed_in(app, username):
    client = app.test_client()
    login(client, username)
    return client


def pair(seed):
    return {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}


def missed(seed, worker_id):
    return {
        **pair(seed),
        "worker_id": worker_id,
        "started_at": "2025-01-15T13:00:00Z",
        "ended_at": "2025-01-15T21:00:00.123456Z",
        "reason": "Verified the work order",
    }


@pytest.mark.parametrize("finish", ["clock-out", "switch"])
@pytest.mark.parametrize("action", ["correct", "void"])
def test_old_open_form_cannot_remove_completed_hours(app, seed, db, monkeypatch, finish, action):
    worker, reviewer = signed_in(app, "worker"), signed_in(app, "manager")
    # 8 a.m. start, 4 p.m. end, 5 p.m. attempted edit in New York.
    times = iter(datetime(2025, 1, 15, h, tzinfo=UTC) for h in (13, 21, 22))
    monkeypatch.setattr(clock, "instant", lambda conn: next(times))
    entry = send(worker, "/api/clock-in", pair(seed)).json["entry"]
    (seen,) = reviewer.get(ENTRIES + PERIOD).json["entries"]
    assert seen["id"] == entry["id"] and seen["ended_at"] is None
    draft = {"reason": "Earlier finish", "expected_ended_at": seen["ended_at"]}
    if action == "correct":
        draft.update(timezone="America/New_York", ended_at="2025-01-15T15:00")

    close = {"entry_id": entry["id"]}
    if finish == "switch":
        close.update(job_id=seed["job_id"], phase_id=seed["phase2_id"])
    assert send(worker, f"/api/{finish}", close).status_code == (201 if finish == "switch" else 200)
    path, key = f"/api/entries/{entry['id']}/{action}", uuid4()
    stale = send(reviewer, path, draft, key)
    assert stale.status_code == 409 and stale.json["error"] == "stale_entry"
    replay = send(reviewer, path, draft, key)
    assert replay.status_code == 409 and replay.json == stale.json
    assert replay.headers["Idempotency-Replayed"] == "true"
    result = reviewer.get(ENTRIES + PERIOD).json
    assert result["rows"][0]["total_hours"] == 8
    original = next(e for e in result["entries"] if e["id"] == entry["id"])
    assert original["ended_at"] == "2025-01-15T21:00:00+00:00"
    assert not db.execute(
        "SELECT 1 FROM audit_events WHERE action IN ('entry.correct','entry.void')"
    ).fetchone()
    changed = {**draft, "expected_ended_at": original["ended_at"]}
    assert send(reviewer, path, changed, key).json["error"] == "key_mismatch"


def test_expected_end_is_required_and_keeps_fractional_precision(app, seed):
    reviewer = signed_in(app, "manager")
    entry = send(reviewer, ENTRIES, missed(seed, seed["worker_id"])).json
    path = f"/api/entries/{entry['id']}/correct"
    draft = {"reason": "Confirmed finish", "ended_at": "2025-01-15T22:00Z"}
    key = uuid4()
    missing = send(reviewer, path, draft, key)
    assert missing.status_code == 400 and missing.json["error"] == "missing_expected_end"
    for invalid in (False, "", "2025-01-15T21:00"):
        result = send(reviewer, path, {**draft, "expected_ended_at": invalid}, key)
        assert result.status_code == 400 and result.json["error"] == "invalid_expected_end"
    truncated = send(reviewer, path, {**draft, "expected_ended_at": "2025-01-15T21:00:00Z"})
    assert truncated.status_code == 409 and truncated.json["error"] == "stale_entry"
    assert send(reviewer, path, {**draft, "expected_ended_at": entry["ended_at"]}, key).status_code == 201


def test_legacy_void_receipt_replays_without_unsafe_new_void(app, seed, monkeypatch):
    reviewer = signed_in(app, "manager")
    entry = send(reviewer, ENTRIES, missed(seed, seed["worker_id"])).json
    path = f"/api/entries/{entry['id']}/void"
    key, body = uuid4(), {"reason": "Duplicate shift"}
    # Simulate an older client and server committing a void with no precondition.
    with monkeypatch.context() as old:
        end = datetime.fromisoformat(entry["ended_at"])
        old.setattr(management, "expected_end", lambda data: end)
        original = send(reviewer, path, body, key)
    assert original.status_code == 200
    assert send(reviewer, path, body).status_code == 400
    replay = send(reviewer, path, body, key)
    assert replay.json == original.json and replay.headers["Idempotency-Replayed"] == "true"


@pytest.mark.parametrize("target", ["manager_id", "admin_id", "worker2_id"])
def test_supervisor_cannot_manage_self_admin_or_peer_history(app, seed, target):
    reviewer, admin = signed_in(app, "manager"), signed_in(app, "admin")
    user_path = f"/api/admin/users/{seed['worker2_id']}"
    assert send(admin, user_path, {"role": "manager"}, method="PATCH").status_code == 200
    body = missed(seed, seed[target])
    assert send(reviewer, ENTRIES, body).status_code == 403
    entry = send(admin, ENTRIES, body).json
    assert reviewer.get(ENTRIES + PERIOD).json["entries"][0]["can_revise"] is False
    assert admin.get(ENTRIES + PERIOD).json["entries"][0]["can_revise"] is True
    path = f"/api/entries/{entry['id']}"
    draft = {"reason": "Wrong phase", "expected_ended_at": entry["ended_at"]}
    correction = {**draft, "phase_id": seed["phase2_id"]}
    assert send(reviewer, path + "/void", draft).status_code == 403
    assert send(reviewer, path + "/correct", correction).status_code == 403
    revised = send(admin, path + "/correct", correction)
    assert revised.status_code == 201 and revised.json["replaces_id"] == entry["id"]
    assert send(admin, f"/api/entries/{revised.json['id']}/void", draft).status_code == 200


def test_promoting_worker_blocks_all_supervisor_review_replays(app, seed):
    reviewer, admin = signed_in(app, "manager"), signed_in(app, "admin")
    record = ENTRIES, missed(seed, seed["worker_id"]), uuid4()
    entry = send(reviewer, *record).json
    draft = {"reason": "Wrong phase", "expected_ended_at": entry["ended_at"]}
    correct = f"/api/entries/{entry['id']}/correct", {**draft, "phase_id": seed["phase2_id"]}, uuid4()
    revised = send(reviewer, *correct).json
    void = f"/api/entries/{revised['id']}/void", draft, uuid4()
    assert send(reviewer, *void).status_code == 200
    for request in (record, correct, void):
        assert send(reviewer, *request).headers["Idempotency-Replayed"] == "true"
    user_path = f"/api/admin/users/{seed['worker_id']}"
    assert send(admin, user_path, {"role": "manager"}, method="PATCH").status_code == 200
    for request in (record, correct, void):
        blocked = send(reviewer, *request)
        assert blocked.status_code == 403 and blocked.json["error"] == "forbidden"
        assert "worker_id" not in blocked.json and "Idempotency-Replayed" not in blocked.headers


def test_one_review_snapshot_during_clock_out(app, seed, monkeypatch):
    worker, reviewer = signed_in(app, "worker"), signed_in(app, "manager")
    times = iter(datetime(2025, 1, 15, h, tzinfo=UTC) for h in (13, 21))
    monkeypatch.setattr(clock, "instant", lambda conn: next(times))
    entry = send(worker, "/api/clock-in", pair(seed)).json["entry"]
    read_totals = repo.report

    def close_after_totals(conn, org, bounds):
        rows = read_totals(conn, org, bounds)
        assert send(worker, "/api/clock-out", {"entry_id": entry["id"]}).status_code == 200
        return rows

    with monkeypatch.context() as interleave:
        interleave.setattr(repo, "report", close_after_totals)
        before = reviewer.get(ENTRIES + PERIOD).json
    assert before["rows"] == [] and before["entries"][0]["ended_at"] is None
    after = reviewer.get(ENTRIES + PERIOD).json
    assert after["rows"][0]["total_hours"] == 8 and after["entries"][0]["ended_at"] is not None
    assert after["rows"] == reviewer.get("/api/reports" + PERIOD).json["rows"]
    assert datetime.fromisoformat(before["as_of"]) <= datetime.fromisoformat(after["as_of"])
