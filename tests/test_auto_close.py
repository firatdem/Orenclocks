"""The deadline belongs to a clock-in. The estimate and its audit must survive retries together."""

from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from uuid import uuid4

import psycopg
import pytest
from conftest import login, send

from orenclocks import runtime
from orenclocks.services import auto_close, clock

IN, OUT, SWITCH = "/api/clock-in", "/api/clock-out", "/api/switch"
START = datetime(2024, 5, 6, 21, tzinfo=UTC)
DUE = datetime(2024, 5, 7, 4, tzinfo=UTC)  # Midnight in the seeded New York organization.


def client(app, username):
    signed_in = app.test_client()
    login(signed_in, username)
    return signed_in


def pair(seed):
    return {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}


def set_rule(db, seed, enabled):
    db.execute("UPDATE jobs SET auto_close_time=%s WHERE id=%s", ("00:00" if enabled else None, seed["job_id"]))


@pytest.fixture
def at(monkeypatch):
    def move(instant):
        monkeypatch.setattr(clock, "instant", lambda conn: instant)
        monkeypatch.setattr(auto_close, "instant", lambda conn: instant)

    move(START)
    return move


@pytest.fixture
def worker(app, db, seed, at):
    set_rule(db, seed, True)
    return client(app, "worker")


def process(app):
    with app.app_context():
        return auto_close.process_due()


def estimates(db):
    events = db.execute("SELECT count(*) AS n FROM audit_events WHERE action='system.auto_close'")
    return events.fetchone()["n"]


@pytest.mark.parametrize(
    ("start", "cutoff", "expected"),
    [
        ("2024-05-06T21:59:59Z", "18:00", "2024-05-06T22:00Z"),
        ("2024-05-06T22:00Z", "18:00", "2024-05-07T22:00Z"),
        ("2024-05-06T23:00Z", "18:00", "2024-05-07T22:00Z"),
        ("2024-03-10T06:00Z", "02:30", "2024-03-10T07:00Z"),
        ("2024-11-03T05:15Z", "01:30", "2024-11-03T05:30Z"),
        ("2024-11-03T05:45Z", "01:30", "2024-11-03T06:30Z"),
        ("2024-11-03T06:45Z", "01:30", "2024-11-04T06:30Z"),
    ],
)
def test_next_cutoff_includes_both_occurrences_of_a_repeated_hour(start, cutoff, expected):
    result = auto_close.deadline(datetime.fromisoformat(start), "America/New_York", time.fromisoformat(cutoff))
    assert result == datetime.fromisoformat(expected)


def test_cutoff_uses_one_zone_and_keeps_it_after_a_settings_change(db, seed, at, worker):
    key = uuid4()
    with db.transaction():
        db.execute("SELECT id FROM organizations FOR UPDATE")
        assert send(worker, IN, pair(seed), key).status_code == 503
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    first = send(worker, IN, pair(seed), key).json["entry"]
    assert first["auto_close_at"] == DUE.isoformat()
    db.execute("UPDATE organizations SET timezone='UTC'")
    at(START + timedelta(minutes=2))
    switch = {"entry_id": first["id"], "job_id": seed["job_id"], "phase_id": seed["phase2_id"]}
    second = send(worker, SWITCH, switch).json["entry"]
    assert second["auto_close_at"] == DUE.isoformat()
    at(START + timedelta(minutes=3))
    assert send(worker, OUT, {"entry_id": second["id"]}).status_code == 200
    assert send(worker, IN, pair(seed)).json["entry"]["auto_close_at"] == "2024-05-07T00:00:00+00:00"


def test_supervisor_sets_cutoff_corrects_estimate_and_approves_only_the_remaining_ot(app, db, seed, at):
    db.execute("UPDATE jobs SET review_after_8h=true WHERE id=%s", (seed["job_id"],))
    manager, worker = client(app, "manager"), client(app, "worker")
    cutoff = f"/api/management/jobs/{seed['job_id']}/cutoff"
    request = {"auto_close_time": "18:00", "expected_auto_close_time": None}
    assert send(manager, cutoff, request, method="PATCH").status_code == 200
    at(datetime(2024, 5, 6, 12, tzinfo=UTC))  # 08:00 local
    first = send(worker, IN, pair(seed)).json["entry"]
    assert first["auto_close_at"] == "2024-05-06T22:00:00+00:00"
    at(datetime(2024, 5, 6, 15, tzinfo=UTC))
    switch = {"entry_id": first["id"], "job_id": seed["job_id"], "phase_id": seed["phase2_id"]}
    last = send(worker, SWITCH, switch).json["entry"]
    at(datetime(2024, 5, 6, 23, tzinfo=UTC))
    process(app)
    period = "?start=2024-05-06&end=2024-05-07"
    report = "/api/management/entries" + period
    result = manager.get(report).json
    assert result["summary"]["total_hours"] == 10 and result["summary"]["estimated_count"] == 1
    assert not result["overtime"][0]["can_approve"]
    correction = {
        "ended_at": "2024-05-06T17:30", "timezone": "America/New_York",
        "expected_ended_at": last["auto_close_at"], "reason": "Confirmed departure with worker",
    }
    saved = send(manager, f"/api/entries/{last['id']}/correct", correction)
    assert saved.status_code == 201
    result = manager.get(report).json
    day, = result["overtime"]
    assert day["entry_ids"] == [first["id"], saved.json["id"]]
    assert day["can_approve"] and day["overtime_hours"] == 1.5
    approval = {k: day[k] for k in ("worker_id", "job_id", "day", "entry_ids")}
    approval["timezone"] = result["timezone"]
    assert send(manager, "/api/management/overtime/approve", approval).status_code == 201
    row, = manager.get("/api/management/attendance" + period).json["rows"]
    assert row["total_hours"] == 9.5 and row["standard_hours"] == 8
    assert row["approved_hours"] == 1.5 and row["review_hours"] == 0
    assert sorted(r["total_hours"] for r in manager.get(report).json["rows"]) == [3, 6.5]


@pytest.mark.parametrize(
    ("start", "hours"),
    [(datetime(2024, 3, 10, 5, tzinfo=UTC), 23), (datetime(2024, 11, 3, 4, tzinfo=UTC), 25)],
)
def test_next_local_midnight_across_dst_and_lost_response(app, db, worker, seed, at, start, hours):
    at(start)
    key = uuid4()
    opened = send(worker, IN, pair(seed), key)
    due = start + timedelta(hours=hours)
    assert opened.status_code == 201 and opened.json["entry"]["auto_close_at"] == due.isoformat()
    at(due - timedelta(microseconds=1))
    process(app)
    assert worker.get("/api/status").json["entry"] == opened.json["entry"]
    at(due)
    process(app)
    process(app)
    retry = send(worker, IN, pair(seed), key)
    assert retry.status_code == 201 and retry.data == opened.data
    assert retry.headers["Idempotency-Replayed"] == "true"
    assert worker.get("/api/status").json["entry"] is None
    (entry,) = worker.get("/api/entries").json["entries"]
    assert entry["ended_at"] == due.isoformat() and entry["estimated_end"] is True
    assert estimates(db) == 1


@pytest.mark.parametrize("path", [OUT, SWITCH])
def test_expired_punch_commits_estimate_and_replays_rejection(app, db, worker, seed, at, path):
    opened = send(worker, IN, pair(seed)).json["entry"]
    request = {"entry_id": opened["id"]}
    if path == SWITCH:
        request.update(job_id=seed["job_id"], phase_id=seed["phase2_id"])
    at(DUE)  # The timer has not run yet.
    key = uuid4()
    stale = send(worker, path, request, key)
    assert stale.status_code == 409 and stale.json["error"] == "stale_entry"
    (closed,) = worker.get("/api/entries").json["entries"]
    assert closed["estimated_end"] and closed["ended_at"] == DUE.isoformat()
    current = send(worker, IN, pair(seed)).json["entry"]
    at(DUE + timedelta(minutes=10))
    replay = send(worker, path, request, key)
    assert replay.status_code == 409 and replay.data == stale.data
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert send(worker, path, request).status_code == 409
    process(app)
    assert worker.get("/api/status").json["entry"] == current
    assert estimates(db) == 1


def test_database_requires_an_estimate_to_match_a_valid_deadline(db, worker, seed):
    entry = send(worker, IN, pair(seed)).json["entry"]
    for deadline, end, estimated in [
        (START, None, False),
        (None, DUE, True),
        (DUE, None, True),
        (DUE, DUE + timedelta(seconds=1), True),
    ]:
        with pytest.raises(psycopg.errors.CheckViolation) as invalid:
            db.execute(
                """UPDATE time_entries SET auto_close_at=%s, ended_at=%s, estimated_end=%s
                   WHERE id=%s""",
                (deadline, end, estimated, entry["id"]),
            )
        assert invalid.value.diag.constraint_name == "valid_auto_close_end"


def test_void_before_midnight_cancels_the_scheduled_end(app, db, worker, seed, at):
    entry = send(worker, IN, pair(seed)).json["entry"]
    at(START + timedelta(minutes=1))
    manager = client(app, "manager")
    request = {"expected_ended_at": None, "reason": "Accidental clock-in"}
    assert send(manager, f"/api/entries/{entry['id']}/void", request).status_code == 200
    at(DUE)
    process(app)
    (original,) = worker.get("/api/entries").json["entries"]
    assert original["voided_at"] and original["ended_at"] is None and estimates(db) == 0


@pytest.mark.parametrize("enabled", [True, False])
def test_phase_change_preserves_original_setting_until_next_clock_in(app, db, worker, seed, at, enabled):
    set_rule(db, seed, enabled)
    first = send(worker, IN, pair(seed)).json["entry"]
    set_rule(db, seed, not enabled)
    at(START + timedelta(hours=1))
    change = {"entry_id": first["id"], "job_id": seed["job_id"], "phase_id": seed["phase2_id"]}
    second = send(worker, SWITCH, change).json["entry"]
    expected = DUE.isoformat() if enabled else None
    assert first.get("auto_close_at") == second.get("auto_close_at") == expected
    at(START + timedelta(hours=2))
    assert send(worker, OUT, {"entry_id": second["id"]}).status_code == 200
    third = send(worker, IN, pair(seed)).json["entry"]
    assert third.get("auto_close_at") == (None if enabled else DUE.isoformat())
    at(DUE)
    process(app)
    latest, switched, original = worker.get("/api/entries").json["entries"]
    assert not switched.get("estimated_end") and not original.get("estimated_end")
    assert (latest["ended_at"] is None) == enabled
    assert estimates(db) == int(not enabled)


def test_switch_jobs_uses_destination_rule(worker, seed, db, at):
    other = db.execute(
        "INSERT INTO jobs(org_id,name) VALUES (%s,'Courtyard') RETURNING id", (seed["org_id"],)
    ).fetchone()["id"]
    db.execute(
        "INSERT INTO job_phases(org_id,job_id,phase_id) VALUES (%s,%s,%s)",
        (seed["org_id"], other, seed["phase_id"]),
    )
    first = send(worker, IN, pair(seed)).json["entry"]
    at(START + timedelta(hours=1))
    change = {"entry_id": first["id"], "job_id": other, "phase_id": seed["phase_id"]}
    second = send(worker, SWITCH, change).json["entry"]
    assert second.get("auto_close_at") is None
    at(START + timedelta(hours=2))
    third = send(worker, SWITCH, {**pair(seed), "entry_id": second["id"]}).json["entry"]
    assert third["auto_close_at"] == DUE.isoformat()


def test_timer_skips_locked_worker_and_rechecks_scope(app, db, worker, seed, at):
    other = client(app, "worker2")
    first = send(worker, IN, pair(seed)).json["entry"]
    second = send(other, IN, pair(seed)).json["entry"]
    at(DUE + timedelta(days=2))
    wrong = send(other, OUT, {"entry_id": first["id"]})
    assert wrong.status_code == 409 and wrong.json["error"] == "stale_entry"
    with db.transaction():
        db.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (seed["worker_id"],))
        assert not auto_close.close(db, seed["org_id"] + 1, seed["worker_id"], first["id"], DUE)
        assert not auto_close.close(db, seed["org_id"], seed["worker2_id"], first["id"], DUE)
        assert not auto_close.close(db, seed["org_id"], seed["worker_id"], second["id"], DUE)
        process(app)
        locked = db.execute("SELECT ended_at FROM time_entries WHERE id=%s", (first["id"],)).fetchone()
        assert locked["ended_at"] is None
        assert estimates(db) == 1
    process(app)
    for member in (worker, other):
        (entry,) = member.get("/api/entries").json["entries"]
        assert entry["ended_at"] == DUE.isoformat() and entry["estimated_end"]
    assert estimates(db) == 2


def test_new_crew_punch_catches_up_in_same_transaction(app, db, worker, seed, at, monkeypatch):
    first = send(worker, IN, pair(seed)).json["entry"]
    manager = client(app, "manager")
    now = DUE + timedelta(days=2, hours=8)
    at(now)
    request = {**pair(seed), "worker_id": seed["worker_id"], "reason": "Phone unavailable"}
    path, key = "/api/management/clock-in", uuid4()

    def fail_audit(*args, **kwargs):
        raise psycopg.OperationalError("Simulated audit failure after catch-up")

    with monkeypatch.context() as block:
        block.setattr(clock, "audit", fail_audit)
        assert send(manager, path, request, key).status_code == 503
    assert estimates(db) == 0 and worker.get("/api/status").json["entry"] == first
    retry = send(manager, path, request, key)
    assert retry.status_code == 201 and retry.headers["Idempotency-Replayed"] == "false"
    current, previous = worker.get("/api/entries").json["entries"]
    assert current["started_at"] == now.isoformat()
    assert current["auto_close_at"] == (DUE + timedelta(days=3)).isoformat()
    assert previous["ended_at"] == DUE.isoformat() and previous["estimated_end"]
    assert manager.get("/api/status").json["entry"] is None
    assert estimates(db) == 1


def test_timer_rolls_back_failed_audit_then_retries_without_logging_details(
    app, db, worker, seed, at, monkeypatch, capsys
):
    send(worker, IN, pair(seed))
    at(DUE)
    audit = auto_close.audit
    delays = []

    def fail_once(*args, **kwargs):
        if not delays:
            raise psycopg.OperationalError("private failure detail")
        audit(*args, **kwargs)

    def sleep(delay):
        delays.append(delay)
        if len(delays) == 1:
            assert estimates(db) == 0
            assert db.execute("SELECT ended_at FROM time_entries").fetchone()["ended_at"] is None
        else:
            raise StopIteration

    monkeypatch.setattr(auto_close, "audit", fail_once)
    monkeypatch.setattr(runtime, "time", SimpleNamespace(sleep=sleep))
    with pytest.raises(StopIteration):
        runtime._timer(app)
    assert delays == [30, 60] and estimates(db) == 1
    errors = capsys.readouterr().err
    assert "auto_close_failed" in errors and "private failure detail" not in errors


@pytest.mark.parametrize("confirmed", [DUE, DUE - timedelta(minutes=30)])
def test_estimate_requires_explicit_end_and_preserves_original_history(app, worker, seed, at, confirmed):
    manager = client(app, "manager")
    first = send(worker, IN, pair(seed)).json["entry"]
    at(DUE + timedelta(hours=1))
    process(app)
    path = f"/api/entries/{first['id']}/correct"
    request = {"expected_ended_at": DUE.isoformat(), "reason": "Confirmed departure with worker"}
    missing = send(manager, path, {**request, "phase_id": seed["phase2_id"]})
    assert missing.status_code == 400 and missing.json["error"] == "invalid_body"
    request["ended_at"] = confirmed.isoformat()
    stale = send(manager, path, {**request, "expected_ended_at": None})
    assert stale.status_code == 409 and stale.json["error"] == "stale_entry"
    corrected = send(manager, path, request)
    assert corrected.status_code == 201 and corrected.json["replaces_id"] == first["id"]
    process(app)
    replacement, original = worker.get("/api/entries").json["entries"]
    assert original["voided_at"] and original["estimated_end"] and original["ended_at"] == DUE.isoformat()
    assert replacement["ended_at"] == confirmed.isoformat() and not replacement.get("estimated_end")
    for entry in (original, replacement):
        events = manager.get(f"/api/entries/{entry['id']}/history").json["events"]
        assert [e["action"] for e in events] == ["clock-in.open", "system.auto_close", "entry.correct"]
        _, automatic, manual = events
        assert automatic["actor_id"] is None and automatic["worker_id"] == seed["worker_id"]
        assert automatic["before"]["ended_at"] is None and not automatic["before"]["estimated_end"]
        assert automatic["after"]["estimated_end"] and automatic["after"]["ended_at"] == DUE.isoformat()
        assert manual["actor_id"] == seed["manager_id"] and manual["before"]["estimated_end"]
        assert manual["after"]["ended_at"] == confirmed.isoformat()
        assert not manual["after"].get("estimated_end")
