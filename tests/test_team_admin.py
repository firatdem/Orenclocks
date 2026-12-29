"""Account state and admin-only contact information on PostgreSQL."""

from uuid import uuid4

import psycopg
import pytest
from conftest import login, send

from orenclocks.repositories import management as repo
from orenclocks.repositories import phases
from orenclocks.services import board as board_service
from orenclocks.services import management

TEAM = "/api/admin/users"


def member(admin, user_id):
    response = admin.get(TEAM)
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    return next(row for row in response.json["users"] if row["id"] == user_id)


def test_directory_distinguishes_open_voided_and_inactive_history(app, seed):
    admin, worker = app.test_client(), app.test_client()
    login(admin, "admin")
    login(worker)
    uid = seed["worker_id"]
    path = f"{TEAM}/{uid}"
    assert not member(admin, uid)["has_entries"]
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    entry = send(worker, "/api/clock-in", pair).json["entry"]
    assert member(admin, uid)["open_shift"] is True
    changes = {"active": False, "email": "unused@example.org"}
    assert send(admin, path, changes, method="PATCH").json["error"] == "open_shift"
    assert member(admin, uid)["email"] is None
    void = {"reason": "Duplicate punch", "expected_ended_at": None}
    assert send(admin, f"/api/entries/{entry['id']}/void", void).status_code == 200
    assert send(admin, path, {"active": False}, method="PATCH").status_code == 200
    row = member(admin, uid)
    assert row["has_entries"] and not row["open_shift"] and not row["active"]
    assert send(admin, path, {"active": True}, method="PATCH").status_code == 200
    assert member(admin, uid)["has_entries"]


def test_contact_is_admin_only_and_is_never_a_login_or_receipt_field(app, seed, db, capsys):
    admin, worker, supervisor = app.test_client(), app.test_client(), app.test_client()
    login(admin, "admin")
    login(supervisor, "manager")
    first, second = "Avery+team@example.org", "avery@example.net"
    create = {
        "username": "avery", "display_name": "Avery", "role": "worker",
        "email": first, "password": seed["password"],
    }
    result = send(admin, TEAM, create)
    assert result.status_code == 201 and "email" not in result.json
    uid = result.json["id"]
    path = f"{TEAM}/{uid}"
    row = member(admin, uid)
    assert row["email"] == first and row["must_change_password"] is True
    assert worker.post("/api/login", json={"username": first, "password": seed["password"]}).status_code == 422
    login(worker, "avery")
    assert first not in worker.get("/api/session").text
    personal = {"current_password": seed["password"], "new_password": uuid4().hex}
    assert send(worker, "/api/change-password", personal).status_code == 200
    assert member(admin, uid)["must_change_password"] is False
    login(worker)
    for client in (worker, supervisor):
        assert client.get(TEAM).status_code == 403
        assert send(client, path, {"email": second}, method="PATCH").status_code == 403
    for endpoint in ("/api/board", "/api/management/entries?start=2024-03-01&end=2024-04-01"):
        response = supervisor.get(endpoint)
        assert response.status_code == 200 and first not in response.text

    key = uuid4()
    reset = {"password": uuid4().hex, "email": second}
    updated = send(admin, path, reset, key, method="PATCH")
    assert updated.status_code == 200 and "email" not in updated.json
    assert send(admin, path, reset, key, method="PATCH").headers["Idempotency-Replayed"] == "true"
    mismatch = send(admin, path, {**reset, "email": first}, key, method="PATCH")
    assert mismatch.status_code == 409 and mismatch.json["error"] == "key_mismatch"
    row = member(admin, uid)
    assert row["must_change_password"] is True and row["email"] == second
    for value in (second, None):
        changed = send(admin, path, {"email": value}, method="PATCH")
        assert changed.status_code == 200 and "email" not in changed.json
        assert member(admin, uid)["email"] == value

    events = db.execute("SELECT * FROM audit_events ORDER BY id").fetchall()
    assert [e["after_data"]["email_changed"] for e in events if e["action"] == "user.update"] == [
        True, False, True
    ]
    receipts = db.execute("SELECT * FROM action_receipts").fetchall()
    for output in (str(events), str(receipts), capsys.readouterr().err):
        for private in (first, second, reset["password"]):
            assert private not in output


def test_invalid_contact_rejected_without_claim_or_echo(app, seed, db):
    admin = app.test_client()
    login(admin, "admin")
    for value in (False, [], {}, "missing", "a@@example.org", "a@-bad", "a@example.org\nb@other.org",
                  "a b@example.org", "a\0@example.org", "a@" + "example." * 32 + "org"):
        result = send(admin, f"{TEAM}/{seed['worker_id']}", {"email": value}, method="PATCH")
        assert result.status_code == 422 and result.json["error"] == "invalid_email"
        assert "example.org" not in result.text
    assert db.execute("SELECT 1 FROM action_receipts").fetchone() is None
    assert db.execute("SELECT 1 FROM audit_events").fetchone() is None


def test_failed_audit_rolls_back_contact_and_other_edits(app, seed, db, monkeypatch):
    admin = app.test_client()
    login(admin, "admin")
    uid = seed["worker_id"]
    before = member(admin, uid)

    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError()

    monkeypatch.setattr(management, "audit", unavailable)
    update = {"email": "visitor@example.org", "display_name": "Visitor"}
    assert send(admin, f"{TEAM}/{uid}", update, method="PATCH").status_code == 503
    assert member(admin, uid) == before
    assert db.execute("SELECT 1 FROM action_receipts").fetchone() is None


@pytest.mark.parametrize(
    "directory, module, read",
    [
        ("admin/users", repo, "begin_review"),
        ("admin/jobs", repo, "begin_review"),
        ("admin/phases", repo, "begin_review"),
        ("admin/job-phases", repo, "begin_review"),
        ("board", board_service, "begin_review"),
        ("management/phase-options", phases, "options"),
    ],
)
def test_directory_rechecks_access_in_the_read_snapshot(app, seed, db, monkeypatch, directory, module, read):
    admin = app.test_client()
    login(admin, "admin")
    begin = getattr(module, read)

    def revoke_before_read(conn, actor):
        db.execute("UPDATE users SET must_change_password=true WHERE id=%s", (seed["admin_id"],))
        return begin(conn, actor)

    monkeypatch.setattr(module, read, revoke_before_read)
    response = admin.get("/api/" + directory)
    assert response.status_code == 403 and response.json["error"] == "forbidden"
