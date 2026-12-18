"""Authorization, redaction, history traversal and audit-calendar paging."""

from uuid import uuid4

import pytest
from conftest import login, send

from orenclocks.db import audit

FEED = "/api/management/audit"
ALL = FEED + "?start=2000-01-01&end=2100-01-01"


def _client(app, username):
    client = app.test_client()
    login(client, username)
    return client


def _record(client, seed, role="worker"):
    response = send(
        client,
        "/api/management/entries",
        {
            "worker_id": seed[role + "_id"],
            "job_id": seed["job_id"],
            "phase_id": seed["phase_id"],
            "started_at": "2024-01-02T13:00Z",
            "ended_at": "2024-01-02T21:00Z",
            "reason": "Missed punch",
        },
    )
    assert response.status_code == 201
    return response.json


def test_history_traces_every_version_across_periods_and_terminal_void(app, seed):
    manager = _client(app, "manager")
    first = _record(manager, seed)
    second = send(
        manager,
        f"/api/entries/{first['id']}/correct",
        {"phase_id": seed["phase2_id"], "expected_ended_at": first["ended_at"], "reason": "Wrong phase"},
    ).json
    third = send(
        manager,
        f"/api/entries/{second['id']}/correct",
        {
            "started_at": "2024-02-02T13:00Z",
            "ended_at": "2024-02-02T21:00Z",
            "expected_ended_at": second["ended_at"],
            "reason": "Wrong month",
        },
    ).json
    void = {"expected_ended_at": third["ended_at"], "reason": "Duplicate sheet"}
    path, key = f"/api/entries/{third['id']}/void", uuid4()
    for _ in range(2):
        assert send(manager, path, void, key).status_code == 200
    _record(manager, seed)  # Even identical hours on a separate entry are unrelated.
    for entry in (first, second, third):
        result = manager.get(f"/api/entries/{entry['id']}/history").json
        assert result["timezone"] == "America/New_York" and result["next_before"] is None
        events = result["events"]
        assert [e["action"] for e in events] == [
            "entry.record",
            "entry.correct",
            "entry.correct",
            "entry.void",
        ]
        assert [e["reason"] for e in events] == [
            "Missed punch",
            "Wrong phase",
            "Wrong month",
            "Duplicate sheet",
        ]
        assert all(e["worker_name"] == "Worker" and e["actor_name"] == "Manager" for e in events)
        assert events[0]["after"]["job_name"] == "Bridge House"
        assert events[1]["before"]["phase_name"] == "Rough-in"
        assert events[1]["after"]["phase_name"] == "Finishing"
        assert events[2]["after"]["replaces_id"] == second["id"]
        assert events[2]["after"]["started_at"] == third["started_at"]
        assert events[-1]["after"]["voided_at"]
    assert manager.get(FEED + "?start=2024-01-01&end=2024-03-01").json["events"] == []


def test_punch_history_preserves_recorded_names_after_catalog_rename(app, seed):
    worker = _client(app, "worker")
    manager = _client(app, "manager")
    admin = _client(app, "admin")
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    entry = send(worker, "/api/clock-in", pair).json["entry"]
    assert send(worker, "/api/clock-out", {"entry_id": entry["id"]}).status_code == 200
    assert (
        send(admin, f"/api/admin/jobs/{seed['job_id']}", {"name": "Bridge Wing"}, method="PATCH").status_code
        == 200
    )
    history = f"/api/entries/{entry['id']}/history"
    opened, closed = manager.get(history).json["events"]
    assert opened["action"] == "clock-in.open" and opened["actor_id"] == seed["worker_id"]
    assert closed["action"] == "clock-out.close" and closed["actor_name"] == "Worker"
    assert opened["after"] == closed["before"] == entry
    assert closed["after"]["job_name"] == "Bridge House"
    assert closed["after"]["ended_at"] is not None
    assert manager.get(ALL).json["events"] == [closed, opened]


def test_current_roles_restrict_feed_picker_and_entry_history(app, seed):
    admin, manager, worker = (_client(app, role) for role in ("admin", "manager", "worker"))
    entry = _record(manager, seed)
    elevated = _record(admin, seed, "admin")
    history = f"/api/entries/{entry['id']}/history"
    for url in (ALL, history):
        assert app.test_client().get(url).status_code == 401
        assert worker.get(url).status_code == 403
    path = f"/api/admin/users/{seed['worker_id']}"
    assert send(admin, path, {"active": False}, method="PATCH").status_code == 200
    results = manager.get(ALL).json
    assert [e["worker_id"] for e in results["events"]] == [seed["worker_id"]]
    assert results["workers"] == [
        {"worker_id": seed["worker_id"], "worker_name": "Worker", "active": False},
        {"worker_id": seed["worker2_id"], "worker_name": "Worker2", "active": True},
    ]
    assert manager.get(history).status_code == 200
    assert manager.get(ALL + "&kind=setup").status_code == 403
    assert manager.get(f"/api/entries/{elevated['id']}/history").status_code == 403
    assert manager.get("/api/entries/999/history").status_code == 404
    assert len(admin.get(ALL + "&kind=time").json["events"]) == 2
    filtered = admin.get(ALL + f"&worker_id={seed['admin_id']}").json
    assert [e["worker_name"] for e in filtered["events"]] == ["Admin"]
    assert send(admin, path, {"role": "manager"}, method="PATCH").status_code == 200
    assert manager.get(history).status_code == 403
    assert manager.get(ALL + f"&worker_id={seed['worker_id']}").json["events"] == []
    assert admin.get(history).status_code == 200


def test_setup_redacts_sensitive_and_unrecognized_snapshot_fields(app, db, seed):
    admin = _client(app, "admin")
    actor = {"org_id": seed["org_id"], "id": seed["admin_id"]}
    private = {"username": "private-login", "password_hash": "private-hash", "token": "private-token"}
    audit(
        db,
        actor,
        "user.update",
        "user",
        seed["worker_id"],
        before={**private, "display_name": {"nested": "private-value"}, "role": "worker"},
        after={**private, "display_name": "River", "password_changed": True},
    )
    audit(db, {**actor, "id": None}, "operator.password_reset", "user", seed["worker_id"])
    response = admin.get(ALL + "&kind=setup")
    assert "private-" not in response.text and "before_data" not in response.text
    operator, update = response.json["events"]
    assert operator["actor_name"] is None and operator["actor_id"] is None
    assert operator["entity_id"] == str(seed["worker_id"]) and operator["worker_id"] is None
    assert update["before"] == {"role": "worker"}
    assert update["after"] == {"display_name": "River", "password_changed": True}


def test_audit_event_dst_window_and_stable_cursor(app, seed, db):
    admin = _client(app, "admin")
    # New York spring-forward day, 23 hours. Deliberately insert out of order.
    db.execute(
        """INSERT INTO audit_events(org_id, actor_id, action, entity_type, entity_id, occurred_at)
           SELECT %s, %s, 'jobs.update', 'job', %s, instant
           FROM unnest(ARRAY[
              '2025-03-09 04:59:59Z'::timestamptz,
              '2025-03-10 03:59:59Z'::timestamptz,
              '2025-03-10 04:00:00Z'::timestamptz
           ] || array_fill('2025-03-09 05:00:00Z'::timestamptz, ARRAY[30])) AS instant""",
        (seed["org_id"], seed["admin_id"], str(seed["job_id"])),
    )
    url = FEED + "?start=2025-03-09&end=2025-03-10"
    page = admin.get(url).json
    assert len(page["events"]) == 30
    assert page["next_before"] == page["events"][-1]["id"]
    last = admin.get(url + f"&before={page['next_before']}").json
    assert last["next_before"] is None
    assert [e["id"] for e in page["events"] + last["events"]] == [2, *range(33, 3, -1)]


@pytest.mark.parametrize("query", ["kind=bad", "kind=time&kind=all", "before=0", "worker_id=bad", "worker=1"])
def test_audit_invalid_filter_never_broadens_access(app, seed, query):
    admin = _client(app, "admin")
    assert admin.get(ALL + "&" + query).status_code == 400
    assert admin.get(FEED).status_code == 400
