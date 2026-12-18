from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Barrier
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from conftest import login, send

from orenclocks.__main__ import prune
from orenclocks.services import actions, clock

IN, OUT, SWITCH = "/api/clock-in", "/api/clock-out", "/api/switch"


def pair(seed):
    return {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}


def state(client):
    return client.get("/api/status").json["entry"]


def counts(db):
    return tuple(
        db.execute("""SELECT
        (SELECT COUNT(*) FROM time_entries) AS entries,
        (SELECT COUNT(*) FROM audit_events) AS events,
        (SELECT COUNT(*) FROM action_receipts) AS receipts""")
        .fetchone()
        .values()
    )


@pytest.fixture
def worker(app, seed):
    client = app.test_client()
    login(client)
    return client


def test_three_hours_rough_in_five_hours_finishing(app, worker, seed, db, monkeypatch):
    times = iter(datetime(2025, 1, 3, hour, tzinfo=UTC) for hour in (13, 16, 21))
    monkeypatch.setattr(clock, "instant", lambda conn: next(times))
    original = send(worker, IN, pair(seed))
    assert original.status_code == 201
    change = {
        "entry_id": original.json["entry"]["id"],
        "job_id": seed["job_id"],
        "phase_id": seed["phase2_id"],
    }
    second = send(worker, SWITCH, change)
    assert second.status_code == 201
    assert send(worker, OUT, {"entry_id": second.json["entry"]["id"]}).status_code == 200
    newest, first = worker.get("/api/entries").json["entries"]
    assert newest["started_at"] == first["ended_at"]
    assert counts(db) == (2, 4, 3)
    manager = app.test_client()
    login(manager, "manager")
    report = manager.get("/api/reports?start=2025-01-03&end=2025-01-04").json["rows"]
    assert {row["phase_name"]: row["total_hours"] for row in report} == {"Rough-in": 3, "Finishing": 5}


def test_rejected_b_replays_after_a_closes(worker, seed, db):
    a = send(worker, IN, pair(seed))
    key_b = uuid4()
    b = send(worker, IN, pair(seed), key_b)
    assert b.status_code == 409 and b.json["error"] == "already_clocked_in"
    assert send(worker, OUT, {"entry_id": a.json["entry"]["id"]}).status_code == 200
    retry = send(worker, IN, pair(seed), key_b)
    assert retry.status_code == 409 and retry.data == b.data
    assert retry.headers["Idempotency-Replayed"] == "true"
    assert counts(db) == (1, 2, 3)
    assert state(worker) is None
    assert send(worker, IN, pair(seed)).status_code == 201


def test_lost_morning_response_two_devices(app, worker, seed, db, monkeypatch):
    other = app.test_client()
    login(other)
    zone = ZoneInfo("America/New_York")

    def set_time(hour, minute=0):
        at = datetime(2025, 5, 6, hour, minute, tzinfo=zone).astimezone(UTC)
        monkeypatch.setattr(clock, "instant", lambda conn: at)

    key = uuid4()
    set_time(8)
    lost = send(worker, IN, pair(seed), key)
    # Device two learns the target ID from /status, without seeing the first response.
    set_time(16)
    entry = state(other)
    assert entry["started_at"] == "2025-05-06T12:00:00+00:00"
    closed = send(other, OUT, {"entry_id": entry["id"]})
    assert closed.json["entry"]["ended_at"] == "2025-05-06T20:00:00+00:00"
    set_time(16, 5)
    retry = send(worker, IN, pair(seed), key)
    assert retry.status_code == lost.status_code == 201
    assert retry.data == lost.data and retry.json["entry"]["ended_at"] is None
    assert retry.headers["Idempotency-Replayed"] == "true"
    assert state(worker) is None and counts(db) == (1, 2, 2)


def test_disconnect_after_database_commit_replays_original_result(worker, seed, db, monkeypatch):
    # Deliver a connection error to the HTTP layer after a real PostgreSQL COMMIT.
    real_connect = actions.connect

    @contextmanager
    def lose_commit_ack():
        with real_connect() as conn:
            yield conn
        raise psycopg.OperationalError("simulated missing commit acknowledgement")

    key = uuid4()
    with monkeypatch.context() as scoped:
        scoped.setattr(actions, "connect", lose_commit_ack)
        assert send(worker, IN, pair(seed), key).status_code == 503
    original = state(worker)
    replay = send(worker, IN, pair(seed), key)
    assert replay.status_code == 201 and replay.json["entry"] == original
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert counts(db) == (1, 1, 1)


@pytest.mark.parametrize("same_key", [True, False])
def test_simultaneous_requests_same_worker(app, worker, seed, db, same_key):
    other = app.test_client()
    login(other)
    gate = Barrier(2)
    key = uuid4()

    def punch(client, token):
        gate.wait(timeout=5)
        return send(client, IN, pair(seed), token)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(punch, worker, key)
        b = pool.submit(punch, other, key if same_key else uuid4())
        responses = [a.result(timeout=12), b.result(timeout=12)]
    if same_key:
        assert [r.status_code for r in responses] == [201, 201]
        assert responses[0].data == responses[1].data
        assert {r.headers["Idempotency-Replayed"] for r in responses} == {"true", "false"}
        assert counts(db) == (1, 1, 1)
    else:
        assert sorted(r.status_code for r in responses) == [201, 409]
        assert counts(db) == (1, 1, 2)


def test_key_bound_to_payload_operation_actor_and_organization(app, worker, seed, db):
    token = uuid4()
    original = send(worker, IN, pair(seed), token)
    old = original.json["entry"]["id"]
    changed = {**pair(seed), "phase_id": seed["phase2_id"]}
    assert send(worker, IN, changed, token).json["error"] == "key_mismatch"
    assert send(worker, OUT, {"entry_id": old}, token).json["error"] == "key_mismatch"
    assert send(worker, IN, pair(seed), token).data == original.data
    other = app.test_client()
    login(other, "worker2")
    assert other.get("/api/entries").json["entries"] == []
    assert send(other, OUT, {"entry_id": old}).status_code == 409
    assert send(other, IN, {**pair(seed), "org_id": seed["org_id"] + 1}).status_code == 400
    assert send(other, IN, {**pair(seed), "worker_id": seed["worker_id"]}).status_code == 400
    fresh = send(other, IN, pair(seed), token)
    assert fresh.status_code == 201 and fresh.json["entry"]["worker_id"] == seed["worker2_id"]
    assert state(worker)["id"] == old and state(other)["id"] != old
    assert counts(db) == (2, 2, 3)


def test_stale_tab_cannot_close_new_shift(worker, seed):
    old = send(worker, IN, pair(seed)).json["entry"]["id"]
    assert send(worker, OUT, {"entry_id": old}).status_code == 200
    new = send(worker, IN, pair(seed)).json["entry"]["id"]
    assert send(worker, OUT, {"entry_id": old}).status_code == 409
    assert send(worker, SWITCH, {"entry_id": old, **pair(seed)}).status_code == 409
    assert state(worker)["id"] == new


def test_invalid_input_vs_archived_pair(worker, seed, db):
    key = uuid4()
    assert send(worker, IN, pair(seed), "bad-key").status_code == 400
    assert send(worker, IN, {"job_id": 1}, key).status_code == 400
    assert send(worker, IN, {**pair(seed), "phase_id": True}, key).status_code == 422
    assert send(worker, IN, {**pair(seed), "started_at": "2020-01-01"}, key).status_code == 400
    second = db.execute(
        "INSERT INTO jobs(org_id,name) VALUES (%s,'Unassigned') RETURNING id", (seed["org_id"],)
    ).fetchone()["id"]
    assert send(worker, IN, {**pair(seed), "job_id": second}, key).status_code == 422
    assert counts(db) == (0, 0, 0)
    db.execute("UPDATE job_phases SET active=false")
    assert worker.get("/api/catalog").json["jobs"] == []
    assert send(worker, IN, pair(seed), key).status_code == 409
    db.execute("UPDATE job_phases SET active=true")
    assert send(worker, IN, pair(seed), key).headers["Idempotency-Replayed"] == "true"
    assert counts(db) == (0, 0, 1)


def test_expired_key_tombstone_is_permanent(app, worker, seed, db):
    key = uuid4()
    send(worker, IN, pair(seed), key)
    db.execute("UPDATE action_receipts SET expires_at=now()-interval '1 minute'")
    assert send(worker, IN, pair(seed), key).status_code == 410
    with app.app_context():
        prune()
    assert db.execute("SELECT response FROM action_receipts").fetchone()["response"] is None
    assert send(worker, IN, pair(seed), key).status_code == 410
    assert counts(db) == (1, 1, 1)


def test_unauthorized_before_replay(worker, seed, db):
    key = uuid4()
    entry = send(worker, IN, pair(seed), key).json["entry"]
    assert send(worker, OUT, {"entry_id": entry["id"]}).status_code == 200
    db.execute("UPDATE users SET active=false WHERE id=%s", (seed["worker_id"],))
    assert send(worker, IN, pair(seed), key).status_code == 401
    assert counts(db) == (1, 2, 2)


def test_database_requires_an_active_worker_only_for_open_time(worker, seed, db):
    entry = send(worker, IN, pair(seed)).json["entry"]
    disable = "UPDATE users SET active=false WHERE id=%s"
    uid = (seed["worker_id"],)
    with pytest.raises(psycopg.errors.ForeignKeyViolation) as exc:
        db.execute(disable, uid)
    assert exc.value.diag.constraint_name == "open_shift_active_worker"
    assert state(worker) == entry
    assert send(worker, OUT, {"entry_id": entry["id"]}).status_code == 200
    db.execute(disable, uid)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("UPDATE time_entries SET ended_at=NULL WHERE id=%s", (entry["id"],))
    assert db.execute("SELECT ended_at FROM time_entries").fetchone()["ended_at"] is not None


def test_database_audit_failure_rolls_back_switch_and_key(worker, seed, db):
    first = send(worker, IN, pair(seed)).json["entry"]
    db.execute("""CREATE FUNCTION fail_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'test failure'; END $$""")
    db.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON audit_events
        FOR EACH ROW WHEN (NEW.action='switch.open') EXECUTE FUNCTION fail_audit()""")
    key = uuid4()
    payload = {"entry_id": first["id"], "job_id": seed["job_id"], "phase_id": seed["phase2_id"]}
    try:
        assert send(worker, SWITCH, payload, key).status_code == 503
        assert state(worker) == first and counts(db) == (1, 1, 1)
    finally:
        db.execute("DROP TRIGGER fail_audit ON audit_events")
        db.execute("DROP FUNCTION fail_audit()")
    assert send(worker, SWITCH, payload, key).status_code == 201
    assert counts(db) == (2, 3, 2)


def test_database_rejects_conflicts_even_without_routes(worker, seed, db):
    send(worker, IN, pair(seed))
    with pytest.raises((psycopg.errors.UniqueViolation, psycopg.errors.ExclusionViolation)):
        db.execute("""INSERT INTO time_entries(org_id,worker_id,job_id,phase_id,started_at)
                      SELECT org_id,worker_id,job_id,phase_id,now() FROM time_entries""")
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute("DELETE FROM audit_events")
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("INSERT INTO organizations(name,timezone) VALUES ('Second','UTC')")
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute(
            """INSERT INTO action_receipts(org_id,actor_id,action_key,operation,fingerprint)
                      VALUES (%s,%s,%s,'test','incomplete')""",
            (seed["org_id"], seed["worker_id"], uuid4()),
        )
    assert counts(db) == (1, 1, 1)
