"""Resolve uncertain actions by key without re-entering a secret or replaying a body."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from conftest import login, send

RESOLVE = "/api/actions/reconcile"


def test_cancel_missing_fences_a_delayed_sensitive_request(app, seed, db):
    client = app.test_client()
    login(client, "admin")
    key = uuid4()
    for _ in range(2):
        response = send(client, RESOLVE, {}, key)
        assert response.status_code == 200 and response.json == {"state": "cancelled"}
    payload = {"username": "testuser", "display_name": "Example", "password": uuid4().hex, "role": "worker"}
    delayed = send(client, "/api/admin/users", payload, key)
    assert delayed.status_code == 409 and delayed.json["error"] == "cancelled_key"
    assert not db.execute("SELECT id FROM users WHERE username='testuser'").fetchone()
    assert not db.execute("SELECT id FROM audit_events").fetchone()


def test_resolve_existing_result_returns_only_actor_scoped_state(app, seed, db):
    first, second = app.test_client(), app.test_client()
    login(first, "manager")
    login(second, "worker")
    key, other = uuid4(), uuid4()
    path = "/api/management/clock-in"
    data = {k: seed[k] for k in ("worker_id", "job_id", "phase_id")}
    data["reason"] = "Supervisor verified"
    assert send(first, path, data, key).status_code == 201
    assert send(first, path, data, other).status_code == 409
    assert send(second, RESOLVE, {}, key).json == {"state": "cancelled"}
    assert send(first, RESOLVE, {}, key).json == {"state": "applied"}
    assert send(first, RESOLVE, {}, other).json == {"state": "rejected"}
    assert send(first, path, data, key).headers["Idempotency-Replayed"] == "true"
    db.execute("UPDATE action_receipts SET expires_at=clock_timestamp()")
    assert send(first, RESOLVE, {}, key).json == {"state": "expired"}
    assert db.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 1


def test_resolve_race_never_misreports_the_outcome(app, seed, db):
    sender, resolver = app.test_client(), app.test_client()
    login(sender)
    login(resolver)
    pair = {k: seed[k] for k in ("job_id", "phase_id")}
    key = uuid4()
    gate = Barrier(2)

    def call(client, route, payload):
        gate.wait(timeout=5)
        return send(client, route, payload, key)

    with ThreadPoolExecutor(max_workers=2) as pool:
        write = pool.submit(call, sender, "/api/clock-in", pair)
        resolve = pool.submit(call, resolver, RESOLVE, {})
        state = resolve.result(timeout=10).json["state"]
        status = write.result(timeout=10).status_code
    count = db.execute("SELECT count(*) AS n FROM time_entries").fetchone()["n"]
    assert (state, status, count) in {("cancelled", 409, 0), ("applied", 201, 1)}
    assert send(resolver, RESOLVE, {}, key).json == {"state": state}


def test_resolve_requires_session_csrf_uuid_and_no_payload(app, seed):
    client = app.test_client()
    assert client.post(RESOLVE, json={}).status_code == 401
    login(client)
    assert client.post(RESOLVE, json={}).status_code == 403
    assert send(client, RESOLVE, {}, "invalid").status_code == 400
    assert send(client, RESOLVE, {"worker_id": seed["worker_id"]}).status_code == 400
