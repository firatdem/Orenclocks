"""Temporary credentials, reauthentication and session lifetimes on PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from conftest import login, send

from orenclocks.__main__ import prune
from orenclocks.services import auth


def _login(client, username, password, *, temporary):
    response = client.post("/api/login", json={"username": username, "password": password})
    assert response.status_code == 200
    assert response.json["user"]["must_change_password"] is temporary
    assert client.get("/api/session").json["user"]["must_change_password"] is temporary
    client.csrf = response.json["csrf_token"]
    client.generation = response.json["generation"]


def _change(client, current, new):
    return client.post(
        "/api/change-password",
        headers={"X-CSRF-Token": client.csrf},
        json={"current_password": current, "new_password": new},
    )


def test_temporary_admin_is_restricted_until_rotation_and_fresh_sign_in(app, seed, db, capsys):
    owner, first, other = app.test_client(), app.test_client(), app.test_client()
    login(owner, "admin")
    temporary, personal = uuid4().hex, uuid4().hex
    account = send(owner, "/api/admin/users", {
        "username": "casey", "display_name": "Casey", "role": "admin", "password": temporary,
    })
    assert account.status_code == 201
    user_id = account.json["id"]
    for client in (first, other):
        _login(client, "casey", temporary, temporary=True)
    for path in (
        "/api/status", "/api/entries", "/api/catalog", "/api/board", "/api/admin/users",
        "/api/management/audit", "/api/reports", "/api/reports.csv",
    ):
        denied = first.get(path)
        assert denied.status_code == 403 and denied.json["error"] == "password_change_required"
    for path in ("/api/clock-in", "/api/admin/jobs", "/api/actions/reconcile"):
        denied = send(first, path, {})
        assert denied.status_code == 403 and denied.json["error"] == "password_change_required"
    assert send(other, "/api/logout", {}).status_code == 200
    _login(other, "casey", temporary, temporary=True)
    response = _change(first, temporary, personal)
    assert response.status_code == 200 and response.json == {"signed_out": True}
    assert first.get_cookie("orenclocks") is None
    assert other.get("/api/session").status_code == 401
    assert first.post("/api/login", json={"username": "casey", "password": temporary}).status_code == 401
    _login(first, "casey", personal, temporary=False)
    assert first.get("/api/admin/users").status_code == 200
    assert owner.get("/api/session").status_code == 200
    events = db.execute("SELECT * FROM audit_events ORDER BY id").fetchall()
    assert [event["action"] for event in events] == ["user.create", "user.password_changed"]
    assert events[-1]["actor_id"] == user_id and events[-1]["entity_id"] == str(user_id)
    assert events[-1]["after_data"] == {"id": user_id, "password_changed": True}
    receipts = db.execute("SELECT * FROM action_receipts").fetchall()
    assert len(receipts) == 1 and receipts[0]["operation"] == "user.create"
    for exposed in (str(events), str(receipts), capsys.readouterr().err):
        assert temporary not in exposed and personal not in exposed and "password_hash" not in exposed


def test_admin_reset_revokes_worker_and_blocks_replays_until_rotation(app, seed):
    worker, owner = app.test_client(), app.test_client()
    login(worker)
    login(owner, "admin")
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    key = uuid4()
    before = send(worker, "/api/clock-in", pair, key)
    assert before.status_code == 201
    user = f"/api/admin/users/{seed['worker_id']}"
    new = uuid4().hex
    assert send(owner, user, {"password": new}, method="PATCH").status_code == 200
    assert worker.get("/api/status").status_code == 401
    # Editing a different field doesn't accidentally remove the reset flag.
    assert send(owner, user, {"display_name": "Sam"}, method="PATCH").status_code == 200
    _login(worker, "worker", new, temporary=True)
    denied = send(worker, "/api/clock-in", pair, key)
    assert denied.status_code == 403 and "Idempotency-Replayed" not in denied.headers
    personal = uuid4().hex
    assert _change(worker, new, personal).status_code == 200
    _login(worker, "worker", personal, temporary=False)
    replay = send(worker, "/api/clock-in", pair, key)
    assert replay.headers["Idempotency-Replayed"] == "true" and replay.json == before.json


def test_password_change_requires_valid_credentials_and_csrf_even_for_admin(app, seed, db):
    user = app.test_client()
    login(user, "admin")
    current, new = seed["password"], uuid4().hex
    me = f"/api/admin/users/{seed['admin_id']}"
    blocked = send(user, me, {"password": new}, method="PATCH")
    assert blocked.status_code == 403 and blocked.json["error"] == "self_password_reset"
    data = {"current_password": current, "new_password": new}
    assert user.post("/api/change-password", json=data).json["error"] == "csrf"
    assert send(user, "/api/change-password", {**data, "user_id": 1}).status_code == 400
    assert _change(user, current, current).status_code == 422
    assert _change(user, current, "short").status_code == 422
    assert _change(user, uuid4().hex, new).json["error"] == "invalid_credentials"
    assert db.execute("SELECT failures FROM login_attempts").fetchone()["failures"] == 1
    db.execute("UPDATE login_attempts SET failures=10")
    assert _change(user, current, new).status_code == 429
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    db.execute("UPDATE login_attempts SET expires_at=clock_timestamp()")
    assert _change(user, current, new).status_code == 200
    _login(user, "admin", new, temporary=False)


def test_password_audit_failure_rolls_back_both_password_and_session_revocation(app, seed, monkeypatch):
    first, second = app.test_client(), app.test_client()
    for user in (first, second):
        login(user)

    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError()

    monkeypatch.setattr(auth, "audit", unavailable)
    assert _change(first, seed["password"], uuid4().hex).status_code == 503
    assert first.get("/api/session").status_code == 200
    assert second.get("/api/session").status_code == 200
    login(first)


def test_concurrent_password_changes_have_one_winner_and_revoke_both_sessions(app, seed, db):
    clients = [app.test_client(), app.test_client()]
    for client in clients:
        login(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(_change, c, seed["password"], uuid4().hex) for c in clients]
        assert sorted(f.result(timeout=10).status_code for f in attempts) == [200, 401]
    assert db.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 1
    assert not db.execute("SELECT 1 FROM sessions").fetchone()


def test_idle_timeout_activity_and_absolute_limit(app, seed, db):
    client = app.test_client()
    login(client)
    db.execute("UPDATE sessions SET last_seen_at = now() - interval '14 minutes'")
    before = db.execute("SELECT last_seen_at, expires_at FROM sessions").fetchone()
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/status", headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert db.execute("SELECT last_seen_at, expires_at FROM sessions").fetchone() == before
    assert client.get("/api/status").status_code == 200
    after = db.execute("SELECT last_seen_at, expires_at FROM sessions").fetchone()
    assert after["last_seen_at"] > before["last_seen_at"] and after["expires_at"] == before["expires_at"]
    db.execute("UPDATE sessions SET last_seen_at = now() - interval '15 minutes'")
    assert client.get("/api/session").status_code == 401
    with app.app_context():
        prune()
    assert not db.execute("SELECT 1 FROM sessions").fetchone()
    login(client)
    db.execute("UPDATE sessions SET expires_at = now()")
    assert client.get("/api/status").status_code == 401
