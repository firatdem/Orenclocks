import csv
import io
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from uuid import uuid4

import pytest
from conftest import login, send

from orenclocks.__main__ import create_admin, reset_password
from orenclocks.services.auth import digest


def test_shell_assets_and_explicit_api_boundaries(app, db):
    client = app.test_client()
    for path in ("/", "/setup", "/reports", "/board", "/audit", "/jobs", "/team"):
        response = client.get(path)
        assert response.status_code == 200 and b"/static/app.js" in response.data
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    for asset in (
        "app.css", "app.js", "ui.js", "management.js", "crew.js", "history.js", "attendance.js",
        "pending.js", "session.js", "mark.svg", "dial.js", "team.css", "team.js", "jobs.css", "jobs.js",
        "job-import.js", "jobs-template.csv",
    ):
        assert client.get("/static/" + asset).status_code == 200
    assert client.get("/health/live").status_code == client.get("/health/ready").status_code == 200
    assert client.get("/api/status").status_code == 401
    assert client.get("/api/clock-in").status_code == 405
    for path in ("/api/nonexistent", "/nonexistent", "/api/status/"):
        response = client.get(path)
        assert response.status_code == 404 and response.is_json
    assert client.post("/api/login", data="{}").status_code == 415


def test_local_design_assets_are_served_without_external_requests(app):
    client = app.test_client()
    page = client.get("/").get_data(as_text=True)
    style = client.get("/static/app.css").get_data(as_text=True)
    assert "Orenclocks" in page and 'id="org-dial"' in page
    assert "https://" not in page + style
    assert "prefers-reduced-motion" in style
    for name in ("league-spartan", "ibm-plex-mono"):
        path = "/static/fonts/" + name
        assert path + ".woff2" in style
        assert client.get(path + ".woff2").data.startswith(b"wOF2")
        assert b"OPEN FONT LICENSE" in client.get(path + "-OFL.txt").data


def test_tls_terminating_proxy_ignores_untrusted_forwarded_headers(app, seed, monkeypatch):
    monkeypatch.setitem(app.config, "COOKIE_SECURE", True)
    c = app.test_client()
    base = "http://clock.example.org"
    origin = "https://clock.example.org"
    headers = {
        "Origin": origin,
        "X-Forwarded-Host": "untrusted.example",
        "X-Forwarded-Proto": "http",
        "X-Forwarded-For": "192.0.2.1",
    }
    data = {"username": "worker", "password": seed["password"]}
    result = c.post("/api/login", base_url=base, headers=headers, json=data)
    assert result.status_code == 200
    cookie = result.headers["Set-Cookie"]
    assert all(flag in cookie for flag in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"))
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    headers["Idempotency-Key"] = str(uuid4())

    def punch(**extra):
        return c.post("/api/clock-in", base_url=base, json=pair, headers={**headers, **extra})

    assert punch().status_code == 403
    assert punch(**{"X-CSRF-Token": "wrong"}).status_code == 403
    headers["X-CSRF-Token"] = result.json["csrf_token"]
    headers["X-Orenclocks-Generation"] = result.json["generation"]
    assert punch(Origin="https://untrusted.example").status_code == 403
    assert punch(Origin=base).status_code == 403
    assert punch().status_code == 201
    assert c.post("/api/logout", base_url=base, json={}, headers=headers).status_code == 200
    assert punch().status_code == 401


def test_logout_requires_empty_json_object_before_revoking_session(app, seed):
    client = app.test_client()
    headers = {"X-CSRF-Token": login(client)}
    token = client.get_cookie("orenclocks").value
    for payload in ('{"extra":true}', "[]", "null", "{", ""):
        result = client.post("/api/logout", headers=headers, data=payload, content_type="application/json")
        assert result.status_code == 400 and result.json["error"] == "invalid_body"
        assert client.get("/api/session").status_code == 200

    result = client.post("/api/logout", headers=headers, json={})
    assert result.status_code == 200 and result.json == {"signed_out": True}
    assert client.get_cookie("orenclocks") is None
    client.set_cookie("orenclocks", token)
    assert client.get("/api/session").status_code == 401


@pytest.mark.parametrize("change", ["revoke", "idle", "require_rotation"])
def test_session_revocation_while_waiting_blocks_replay(app, seed, db, change):
    c = app.test_client()
    login(c)
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    key = uuid4()
    assert send(c, "/api/clock-in", pair, key).status_code == 201
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.transaction():
            db.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (seed["worker_id"],))
            future = pool.submit(send, c, "/api/clock-in", pair, key)
            until = time.monotonic() + 3
            while not db.execute("""
                SELECT EXISTS(SELECT 1 FROM pg_stat_activity
                  WHERE datname=current_database() AND pg_backend_pid()=ANY(pg_blocking_pids(pid))
                ) AS blocked""").fetchone()["blocked"]:
                assert time.monotonic() < until
                db.execute("SELECT pg_stat_clear_snapshot()")
                time.sleep(0.025)
            if change == "idle":
                db.execute("UPDATE sessions SET last_seen_at = now() - interval '16 minutes'")
            elif change == "require_rotation":
                # Even if a session survived, the locked user must be rechecked.
                db.execute("UPDATE users SET must_change_password=true WHERE id=%s", (seed["worker_id"],))
            else:
                db.execute("DELETE FROM sessions WHERE user_id=%s", (seed["worker_id"],))
        response = future.result(timeout=6)
        assert response.status_code == (403 if change == "require_rotation" else 401)
        assert "Idempotency-Replayed" not in response.headers
    assert db.execute("SELECT count(*) AS n FROM action_receipts").fetchone()["n"] == 1


def test_lock_timeout_is_retriable(app, seed, db):
    client = app.test_client()
    login(client)
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    key = uuid4()
    with db.transaction():
        db.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (seed["worker_id"],))
        retry = send(client, "/api/clock-in", pair, key)
        assert retry.status_code == 503 and retry.headers.get("Retry-After")
        assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert send(client, "/api/clock-in", pair, key).status_code == 201


def test_csv_matches_authorized_report_and_escapes_formulas(app, seed, db):
    c = app.test_client()
    login(c)
    path = "/api/reports.csv?start=2025-01-02&end=2025-01-03"
    assert c.get(path).status_code == 403
    login(c, "manager")
    db.execute("UPDATE jobs SET name='=1+1'")
    db.execute(
        """INSERT INTO time_entries(org_id,worker_id,job_id,phase_id,started_at,ended_at)
                  VALUES (%s,%s,%s,%s,'2025-01-02 16:00Z','2025-01-02 18:30Z')""",
        (seed["org_id"], seed["worker_id"], seed["job_id"], seed["phase_id"]),
    )
    response = c.get(path)
    assert response.mimetype == "text/csv"
    header, row = csv.reader(io.StringIO(response.get_data(as_text=True)))
    assert header[:5] == ["Job", "Phase", "Entries", "Distinct workers", "Hours"]
    assert header[-2:] == ["Job ID", "Phase ID"]
    assert row == [
        "'=1+1", "Rough-in", "1", "1", "2.5", "2025-01-02", "2025-01-03", "America/New_York",
        str(seed["job_id"]), str(seed["phase_id"]),
    ]


def test_first_admin_repeat_protection_and_operator_reset(app, db):
    c = app.test_client()
    first, next_password = uuid4().hex, uuid4().hex
    with (
        app.app_context(),
        patch("builtins.input", side_effect=["Maple", "UTC", "owner", "Owner"]),
        patch("getpass.getpass", return_value=first),
    ):
        create_admin()
        with pytest.raises(SystemExit, match="Already initialized"):
            create_admin()
    login_data = {"username": "owner", "password": first}
    assert c.post("/api/login", json=login_data).status_code == 200
    assert c.get("/api/session").json["user"]["must_change_password"] is False
    token = c.get_cookie("orenclocks").value
    assert db.execute("SELECT token_hash FROM sessions").fetchone()["token_hash"] == digest(token)
    with (
        app.app_context(),
        patch("builtins.input", return_value="owner"),
        patch("getpass.getpass", return_value=next_password),
    ):
        reset_password()
    audit = db.execute(
        "SELECT actor_id,entity_id FROM audit_events WHERE action='operator.password_reset'"
    ).fetchone()
    assert audit["actor_id"] is None and audit["entity_id"] == "1"
    assert c.get("/api/session").status_code == 401
    assert c.post("/api/login", json=login_data).status_code == 401
    login_data["password"] = next_password
    assert c.post("/api/login", json=login_data).status_code == 200
    assert c.get("/api/session").json["user"]["must_change_password"] is True
    assert c.get("/api/admin/users").json["error"] == "password_change_required"


def test_failed_login_limit_and_expiry(app, seed, db):
    c = app.test_client()
    for _ in range(10):
        assert c.post("/api/login", json={"username": "worker", "password": "wrong"}).status_code == 401
    correct = {"username": "worker", "password": seed["password"]}
    assert c.post("/api/login", json=correct).status_code == 429
    db.execute("UPDATE login_attempts SET expires_at=clock_timestamp()")
    assert c.post("/api/login", json=correct).status_code == 200
