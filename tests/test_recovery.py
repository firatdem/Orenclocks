"""Current authorization and restored identities must survive lost responses."""

from uuid import UUID, uuid4

import pytest
from conftest import login, send


def test_old_generation_cannot_close_reused_entry_id(app, seed, db):
    client = app.test_client()
    login(client)
    old = client.generation
    assert UUID(old).version == 4
    assert client.get("/api/session").json["generation"] == old
    db.execute("UPDATE recovery_state SET generation=gen_random_uuid()")
    login(client)
    fresh = client.generation
    assert fresh != old
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    current = send(client, "/api/clock-in", pair).json["entry"]
    target = {"entry_id": current["id"]}
    key = uuid4()
    for value in [old, None, ""]:
        headers = {"Idempotency-Key": str(key), "X-CSRF-Token": client.csrf}
        if value is not None:
            headers["X-Orenclocks-Generation"] = value
        blocked = client.post("/api/clock-out", json=target, headers=headers)
        assert blocked.status_code == 409 and blocked.json["error"] == "generation_changed"
        assert "Idempotency-Replayed" not in blocked.headers
        assert client.get("/api/status").json["entry"]["id"] == current["id"]
        assert not db.execute("SELECT 1 FROM action_receipts WHERE action_key=%s", (key,)).fetchone()
    assert db.execute("SELECT COUNT(*) AS n FROM audit_events").fetchone()["n"] == 1
    assert send(client, "/api/clock-out", target).status_code == 200


def test_recovery_replays_preserved_receipts_even_from_older_clients(app, seed, db):
    client = app.test_client()
    login(client)
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    a, b = uuid4(), uuid4()
    first = send(client, "/api/clock-in", pair, a)
    second = send(client, "/api/clock-in", pair, b)
    assert first.status_code == 201 and second.status_code == 409
    assert send(client, "/api/clock-out", {"entry_id": first.json["entry"]["id"]}).status_code == 200
    db.execute("UPDATE recovery_state SET generation=gen_random_uuid()")
    for key, original in [(a, first), (b, second)]:
        replay = send(client, "/api/clock-in", pair, key)
        legacy = client.post(
            "/api/clock-in", json=pair,
            headers={"Idempotency-Key": str(key), "X-CSRF-Token": client.csrf},
        )
        for result in [replay, legacy]:
            assert result.status_code == original.status_code and result.json == original.json
            assert result.headers["Idempotency-Replayed"] == "true"
    assert client.get("/api/status").json["entry"] is None


def test_read_with_another_tabs_old_token_is_rejected(app, seed):
    client = app.test_client()
    old_token = login(client, "worker")
    new_token = login(client, "worker2")
    for path in ("/api/session", "/api/status", "/api/entries"):
        denied = client.get(path, headers={"X-CSRF-Token": old_token})
        assert denied.status_code == 403 and denied.json["error"] == "csrf"
        assert client.get(path, headers={"X-CSRF-Token": new_token}).status_code == 200
        assert client.get(path).status_code == 200


@pytest.mark.parametrize("zone", ["localtime", "Factory", "posixrules", "right/UTC", "posix/UTC"])
def test_nonportable_zone_rejected(app, seed, zone):
    client = app.test_client()
    login(client, "admin")
    result = send(client, "/api/admin/organization", {"timezone": zone}, method="PATCH")
    assert result.status_code == 400 and result.json["error"] == "invalid_timezone"
    assert client.get("/api/session").json["user"]["timezone"] == "America/New_York"
