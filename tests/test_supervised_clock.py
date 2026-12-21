"""Live punches on behalf of a crew member and protection against stranded shifts."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from conftest import login, send

from orenclocks.services import clock

IN, OUT = "/api/management/clock-in", "/api/management/clock-out"


def signed_in(app, name):
    client = app.test_client()
    login(client, name)
    return client


def pair(seed):
    return {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}


def punch(seed):
    return {**pair(seed), "worker_id": seed["worker_id"], "reason": "Phone battery flat"}


def close(entry):
    return {"worker_id": entry["worker_id"], "entry_id": entry["id"], "reason": "Crew left together"}


def test_import_through_phase_change_archive_and_attendance(app, seed, monkeypatch):
    admin = signed_in(app, "admin")
    supervisor = signed_in(app, "manager")
    worker = signed_in(app, "worker")
    batch = {"csv": "name,job_number,site_address\nMill Annex,M-10,4 Maple Way"}
    assert send(admin, "/api/admin/jobs/import", batch).status_code == 201
    jobs = admin.get("/api/admin/jobs").json["jobs"]
    job = next(row["id"] for row in jobs if row["job_number"] == "M-10")
    assert send(supervisor, "/api/admin/jobs/import", batch).status_code == 403
    for phase in (seed["phase_id"], seed["phase2_id"]):
        pair = {"job_id": job, "phase_id": phase}
        assert send(supervisor, "/api/management/job-phases", pair).status_code == 201

    times = iter(datetime(2025, 1, 3, hour, tzinfo=UTC) for hour in (13, 16, 21))
    monkeypatch.setattr(clock, "instant", lambda conn: next(times))
    opened = send(worker, "/api/clock-in", {"job_id": job, "phase_id": seed["phase_id"]})
    switch = {"entry_id": opened.json["entry"]["id"], "job_id": job, "phase_id": seed["phase2_id"]}
    entry = send(worker, "/api/switch", switch).json["entry"]
    assert send(admin, f"/api/admin/jobs/{job}", {"active": False}, method="PATCH").status_code == 200
    user = f"/api/admin/users/{seed['worker_id']}"
    assert send(admin, user, {"active": False}, method="PATCH").json["error"] == "open_shift"
    board = supervisor.get("/api/board").json["crew"]
    assert any(row["entry_id"] == entry["id"] and row["job_id"] == job for row in board)
    assert send(supervisor, OUT, close(entry)).status_code == 200
    assert send(admin, user, {"active": False}, method="PATCH").status_code == 200
    assert worker.get("/api/status").status_code == 401

    query = f"?start=2025-01-03&end=2025-01-04&job_id={job}&worker_id={seed['worker_id']}"
    report = supervisor.get("/api/management/entries" + query).json
    assert {r["phase_name"]: r["total_hours"] for r in report["rows"]} == {"Rough-in": 3, "Finishing": 5}
    day, = supervisor.get("/api/management/attendance" + query).json["rows"]
    assert (day["entry_count"], day["open_count"], day["total_hours"]) == (2, 0, 8)


def race(first, second):
    gate = Barrier(2)

    def run(action):
        gate.wait(timeout=5)
        return action()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(run, first), pool.submit(run, second)
        return a.result(timeout=12), b.result(timeout=12)


def test_crew_punches_record_the_actor_and_replay_without_changing_later_shifts(app, seed, db):
    manager, worker = signed_in(app, "manager"), signed_in(app, "worker")
    in_key, out_key = uuid4(), uuid4()
    opened = send(manager, IN, punch(seed), in_key)
    assert opened.status_code == 201
    entry = opened.json["entry"]
    assert entry == worker.get("/api/status").json["entry"]
    assert manager.get("/api/status").json["entry"] is None
    closed = send(manager, OUT, close(entry), out_key)
    assert closed.status_code == 200 and closed.json["entry"]["ended_at"]
    assert worker.get("/api/status").json["entry"] is None

    for changes in ({"worker_id": seed["worker2_id"]}, {"reason": "Different reason"}):
        mismatch = send(manager, IN, {**punch(seed), **changes}, in_key)
        assert mismatch.status_code == 409 and mismatch.json["error"] == "key_mismatch"
    again = send(manager, IN, punch(seed), in_key)
    assert again.status_code == 201 and again.data == opened.data
    assert again.headers["Idempotency-Replayed"] == "true"
    assert worker.get("/api/status").json["entry"] is None

    later = send(worker, "/api/clock-in", pair(seed)).json["entry"]
    replay = send(manager, OUT, close(entry), out_key)
    assert replay.status_code == 200 and replay.data == closed.data
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert send(manager, OUT, close(entry)).status_code == 409
    assert worker.get("/api/status").json["entry"] == later

    events = db.execute(
        """SELECT actor_id, action, reason, after_data FROM audit_events
           WHERE entity_type='time_entry' AND entity_id=%s ORDER BY id""",
        (str(entry["id"]),),
    ).fetchall()
    assert [(r["action"], r["reason"]) for r in events] == [
        ("crew.clock-in.open", punch(seed)["reason"]),
        ("crew.clock-out.close", close(entry)["reason"]),
    ]
    for event in events:
        assert event["actor_id"] == seed["manager_id"]
        assert event["after_data"]["worker_id"] == seed["worker_id"]


def test_crew_clock_targets_are_enforced_on_both_routes(app, seed):
    admin = signed_in(app, "admin")
    manager, worker = signed_in(app, "manager"), signed_in(app, "worker")
    peer = f"/api/admin/users/{seed['worker2_id']}"
    assert send(admin, peer, {"role": "manager"}, method="PATCH").status_code == 200
    data = {**punch(seed), "worker_id": seed["manager_id"]}
    entry = send(admin, IN, data).json["entry"]
    assert manager.get("/api/status").json["entry"] == entry
    for actor, target in (
        (worker, "worker2_id"),
        (admin, "admin_id"),
        (manager, "admin_id"),
        (manager, "manager_id"),
        (manager, "worker2_id"),
    ):
        assert send(actor, IN, {**data, "worker_id": seed[target]}).status_code == 403
        assert send(actor, OUT, {**close(entry), "worker_id": seed[target]}).status_code == 403
    # The entry exists, but it belongs to a different person.
    assert send(manager, OUT, {**close(entry), "worker_id": seed["worker_id"]}).status_code == 409
    assert manager.get("/api/status").json["entry"] == entry
    assert send(admin, OUT, close(entry)).status_code == 200


def test_target_promotion_revokes_supervised_punch_replay(app, seed):
    admin = signed_in(app, "admin")
    manager = signed_in(app, "manager")
    key = uuid4()
    assert send(manager, IN, punch(seed), key).status_code == 201
    worker = f"/api/admin/users/{seed['worker_id']}"
    assert send(admin, worker, {"role": "manager"}, method="PATCH").status_code == 200
    blocked = send(manager, IN, punch(seed), key)
    assert blocked.status_code == 403
    assert "entry" not in blocked.json and "Idempotency-Replayed" not in blocked.headers


def test_reports_cannot_bypass_live_clock_permissions(app, seed):
    admin, manager = signed_in(app, "admin"), signed_in(app, "manager")
    entry = send(admin, "/api/clock-in", pair(seed)).json["entry"]
    day = datetime.fromisoformat(entry["started_at"]).date()
    listing = f"/api/management/entries?start={day - timedelta(days=1)}&end={day + timedelta(days=2)}"
    assert manager.get(listing).json["entries"][0]["can_revise"] is False
    assert admin.get(listing).json["entries"][0]["can_revise"] is True
    path = f"/api/entries/{entry['id']}"
    request = {"reason": "Wrong entry", "expected_ended_at": None}
    assert send(manager, path + "/void", request).status_code == 403
    data = {**request, "ended_at": manager.get("/api/status").json["server_time"]}
    assert send(manager, path + "/correct", data).status_code == 403
    assert admin.get("/api/status").json["entry"] == entry


def test_crew_clock_validates_reason_identity_assignment_and_server_time(app, seed, db):
    manager = signed_in(app, "manager")
    for field, value, status in (
        ("reason", "  ", 400),
        ("worker_id", False, 422),
        ("worker_id", 99999, 404),
        ("phase_id", 99999, 422),
        ("started_at", "2025-02-03T08:00Z", 400),
        ("org_id", seed["org_id"] + 1, 400),
        ("actor_id", seed["admin_id"], 400),
    ):
        assert send(manager, IN, {**punch(seed), field: value}).status_code == status
    db.execute("UPDATE job_phases SET active=false")
    assert send(manager, IN, punch(seed)).status_code == 409
    assert send(manager, OUT, {"worker_id": seed["worker_id"], "entry_id": 1}).status_code == 400
    assert db.execute("SELECT 1 FROM time_entries").fetchone() is None


def test_supervisor_and_worker_racing_to_punch_only_change_time_once(app, seed, db):
    manager, worker = signed_in(app, "manager"), signed_in(app, "worker")
    starts = race(
        lambda: send(manager, IN, punch(seed)),
        lambda: send(worker, "/api/clock-in", pair(seed)),
    )
    assert sorted(r.status_code for r in starts) == [201, 409]
    entry = worker.get("/api/status").json["entry"]
    ends = race(
        lambda: send(manager, OUT, close(entry)),
        lambda: send(worker, "/api/clock-out", {"entry_id": entry["id"]}),
    )
    assert sorted(r.status_code for r in ends) == [200, 409]
    assert worker.get("/api/status").json["entry"] is None
    assert db.execute("SELECT count(*) FROM time_entries").fetchone()["count"] == 1
    assert db.execute("SELECT count(*) FROM audit_events").fetchone()["count"] == 2


def test_disable_requires_closed_shift_and_a_fresh_action(app, seed):
    admin, worker = signed_in(app, "admin"), signed_in(app, "worker")
    entry = send(worker, "/api/clock-in", pair(seed)).json["entry"]
    user = f"/api/admin/users/{seed['worker_id']}"
    key = uuid4()
    denied = send(admin, user, {"active": False}, key, method="PATCH")
    assert denied.status_code == 409 and denied.json["error"] == "open_shift"
    assert worker.get("/api/status").json["entry"] == entry
    assert admin.get("/api/board").json["on_clock"] == 1

    assert send(admin, OUT, close(entry)).status_code == 200
    replay = send(admin, user, {"active": False}, key, method="PATCH")
    assert replay.status_code == 409 and replay.data == denied.data
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert worker.get("/api/status").status_code == 200
    assert send(admin, user, {"active": False}, method="PATCH").status_code == 200
    assert worker.get("/api/status").status_code == 401
    assert send(admin, IN, punch(seed)).status_code == 409


@pytest.mark.parametrize("delegated", [True, False])
def test_disable_racing_a_clock_in_cannot_strand_an_open_shift(app, seed, db, delegated):
    admin = signed_in(app, "admin")
    actor = signed_in(app, "manager" if delegated else "worker")
    user = f"/api/admin/users/{seed['worker_id']}"
    disable, punch_in = race(
        lambda: send(admin, user, {"active": False}, method="PATCH"),
        lambda: send(actor, IN, punch(seed)) if delegated else send(actor, "/api/clock-in", pair(seed)),
    )
    state = db.execute(
        """SELECT active, EXISTS (
              SELECT 1 FROM time_entries WHERE worker_id=u.id AND org_id=u.org_id
              AND ended_at IS NULL AND voided_at IS NULL
           ) AS on_clock FROM users u WHERE id=%s""",
        (seed["worker_id"],),
    ).fetchone()
    if disable.status_code == 200:
        assert punch_in.status_code == (409 if delegated else 401)
        assert state == {"active": False, "on_clock": False}
    else:
        assert disable.status_code == 409 and disable.json["error"] == "open_shift"
        assert punch_in.status_code == 201
        assert state == {"active": True, "on_clock": True}
