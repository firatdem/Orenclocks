"""Observe the actual container log stream and HTTP headers independently of the audit trail."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import psycopg
import pytest
from conftest import login, send

from orenclocks import create_app, db, observability
from orenclocks.errors import Problem


def events(capsys, responses, excluded=()):
    captured = capsys.readouterr()
    assert not captured.out
    for value in excluded:
        assert str(value) not in captured.err
    records = [json.loads(line) for line in captured.err.splitlines()]
    assert len({item["request_id"] for item in records}) == len(responses)
    for item, response in zip(records, responses, strict=True):
        assert item["request_id"] == response.headers["X-Request-ID"]
        assert UUID(item["request_id"]).version == 4
        assert datetime.fromisoformat(item["timestamp"]).utcoffset() == timedelta(0)
        assert item["duration_ms"] >= 0
        assert item["status"] == response.status_code
    return records


def test_login_and_denied_request_log_verified_identity_only(app, seed, capsys):
    client = app.test_client()
    credentials = {"username": "worker", "password": seed["password"]}
    failed = client.post("/api/login", json={**credentials, "password": "hidden-attempt"})
    signed_in = client.post("/api/login", json=credentials)
    denied = client.patch("/api/admin/users/987654321", json={"display_name": "Confidential"})
    csrf = client.post("/api/logout", json={}, headers={"X-CSRF-Token": "private-header"})
    logout = client.post("/api/logout", json={}, headers={"X-CSRF-Token": signed_in.json["csrf_token"]})
    expired = client.get("/api/status")

    records = events(
        capsys,
        [failed, signed_in, denied, csrf, logout, expired],
        [
            "worker",
            "Worker",
            "hidden-attempt",
            seed["password"],
            "Confidential",
            "private-header",
            "987654321",
        ],
    )
    assert [(r["status"], r["error"]) for r in records] == [
        (401, "invalid_credentials"),
        (200, None),
        (403, "forbidden"),
        (403, "csrf"),
        (200, None),
        (401, "unauthorized"),
    ]
    assert records[0]["endpoint"] == records[1]["endpoint"] == "auth.login"
    assert records[2]["route"] == "/api/admin/users/<int:user_id>"
    for item in records[1:-1]:
        assert (item["org_id"], item["actor_id"]) == (seed["org_id"], seed["worker_id"])
    for item in (records[0], records[-1]):
        assert item["org_id"] is item["actor_id"] is None


def test_supervised_punch_replays_and_rejections_omit_sensitive_fields(app, seed, capsys):
    client = app.test_client()
    login(client, "manager")
    capsys.readouterr()
    payload = {
        "worker_id": seed["worker_id"],
        "job_id": seed["job_id"],
        "phase_id": seed["phase_id"],
        "reason": "Crew member lost their phone",
    }
    first, second = uuid4(), uuid4()
    url = "/api/management/clock-in"
    responses = [send(client, url, payload, key) for key in (first, second, first, second)]
    responses.append(send(client, url, {**payload, "reason": "Changed reason"}, first))
    records = events(
        capsys,
        responses,
        [
            first,
            second,
            client.csrf,
            client.generation,
            client.get_cookie("orenclocks").value,
            payload["reason"],
            "Changed reason",
            "Bridge House",
            "Rough-in",
            "worker_id",
            "manager",
        ],
    )
    assert all(r["actor_id"] == seed["manager_id"] for r in records)
    assert [(r["status"], r["replayed"], r["error"], r["outcome"]) for r in records] == [
        (201, False, None, "success"),
        (409, False, "already_clocked_in", "rejected"),
        (201, True, None, "success"),
        (409, True, "already_clocked_in", "rejected"),
        (409, False, "key_mismatch", "rejected"),
    ]


def test_log_stream_failure_does_not_change_a_committed_response(app, seed, monkeypatch):
    client = app.test_client()
    login(client)
    payload = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    key = uuid4()
    with monkeypatch.context() as patch:
        stream = Mock()
        stream.write.side_effect = BrokenPipeError()
        patch.setattr(observability, "sys", SimpleNamespace(stderr=stream))
        original = send(client, "/api/clock-in", payload, key)
        stream.write.assert_called_once()
    retried = send(client, "/api/clock-in", payload, key)
    assert original.status_code == retried.status_code == 201
    assert original.data == retried.data and retried.headers["Idempotency-Replayed"] == "true"


@pytest.fixture
def production_client():
    # Exercise production error handling without opening a database connection.
    return create_app({"DATABASE_URL": "unused", "SECRET_KEY": uuid4().hex}).test_client()


def test_untrusted_paths_headers_and_methods_never_become_log_fields(production_client, capsys):
    supplied_id = uuid4().hex
    headers = {"X-Request-ID": supplied_id, "X-Forwarded-For": "192.0.2.5"}
    missing = production_client.get("/unknown-private?token=private-query", headers=headers)
    blocked = production_client.post("/api/login", headers={"Origin": "https://private.invalid"})
    unusual = production_client.open("/api/status", method="PRIVATE", json={})
    logs = events(capsys, [missing, blocked, unusual], [supplied_id, "192.0.2.5", "private", "PRIVATE"])
    assert logs[0]["route"] is logs[0]["endpoint"] is None
    assert logs[0]["status"] == 404 and logs[0]["error"] == "http_error"
    assert logs[1]["status"] == 403 and logs[1]["error"] == "origin"
    assert logs[2]["method"] == "OTHER"
    assert all(item["level"] == "warning" for item in logs)


def test_healthy_probes_are_quiet_and_failures_omit_exception_details(production_client, monkeypatch, capsys):
    secret = "postgresql://sensitive:passphrase@example.invalid/private"
    probe = Mock(
        side_effect=[
            True,
            False,
            psycopg.OperationalError(secret),
            RuntimeError(secret),
            Problem(400, "private_value", secret),
        ]
    )
    monkeypatch.setattr(db, "ready", probe)
    for path in ("/health/live", "/health/ready", "/static/app.css"):
        response = production_client.get(path)
        assert response.status_code == 200 and response.headers["X-Request-ID"]
    responses = [production_client.get("/health/ready") for _ in range(4)]
    logs = events(capsys, responses, ["private", "passphrase", "Traceback"])
    assert [(r["status"], r["error"]) for r in logs] == [
        (503, "not_ready"),
        (503, "database_unavailable"),
        (500, "internal_error"),
        (400, "other"),
    ]
    assert all(r["level"] == "error" and r["outcome"] == "failed" for r in logs[:3])
