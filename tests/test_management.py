"""Management workflows against the real PostgreSQL constraints and receipt service."""

from uuid import uuid4

from conftest import login, send

from orenclocks.services import management


def _entry(db, seed, start, end, *, worker="worker_id", phase="phase_id", void=False):
    return db.execute(
        """INSERT INTO time_entries
              (org_id, worker_id, job_id, phase_id, started_at, ended_at, voided_at)
           VALUES (%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN clock_timestamp() END) RETURNING id""",
        (seed["org_id"], seed[worker], seed["job_id"], seed[phase], start, end, void),
    ).fetchone()["id"]


def test_organization_patch_merges_independent_fields_and_replays_conflicts(app, seed, db):
    db.execute("UPDATE users SET role='admin' WHERE id=%s", (seed["worker2_id"],))
    one, two = app.test_client(), app.test_client()
    login(one, "admin")
    login(two, "worker2")
    path = "/api/admin/organization"
    original = one.get(path).json
    zone = {"timezone": "America/Los_Angeles", "expected": {"timezone": original["timezone"]}}
    assert send(two, path, zone, method="PATCH").status_code == 200

    # An older tab edits only the name. The other administrator's zone survives.
    name = {"name": "Grove", "expected": {"name": original["name"]}}
    saved = send(one, path, name, method="PATCH")
    assert saved.json == {"id": seed["org_id"], "name": "Grove", "timezone": zone["timezone"]}
    draft = {
        "name": "Other name", "timezone": "UTC",
        "expected": {"name": "Grove", "timezone": original["timezone"]},
    }
    key = uuid4()
    conflict = send(one, path, draft, key, method="PATCH")
    assert conflict.status_code == 409 and conflict.json["error"] == "stale_settings"
    assert one.get(path).json == saved.json
    assert db.execute("SELECT count(*) n FROM audit_events").fetchone()["n"] == 2
    restore = {"timezone": original["timezone"], "expected": {"timezone": zone["timezone"]}}
    assert send(two, path, restore, method="PATCH").status_code == 200
    replay = send(one, path, draft, key, method="PATCH")
    assert replay.status_code == 409 and replay.headers["Idempotency-Replayed"] == "true"
    assert replay.json == conflict.json
    changed = {**draft, "expected": {"name": "Grove", "timezone": zone["timezone"]}}
    assert send(one, path, changed, key, method="PATCH").json["error"] == "key_mismatch"
    assert send(one, path, draft, method="PATCH").status_code == 200
    assert db.execute("SELECT count(*) n FROM audit_events").fetchone()["n"] == 4


def test_organization_preconditions_are_required_for_new_writes(app, seed, db):
    client = app.test_client()
    login(client, "admin")
    path = "/api/admin/organization"
    key = uuid4()
    change = {"name": "Birch"}
    missing = send(client, path, change, key, method="PATCH")
    assert missing.status_code == 400 and missing.json["error"] == "missing_expected_settings"
    for expected in (None, [], {}, {"timezone": "UTC"}, {"name": 42}, {"name": "  "},
                     {"name": "Cedar Workshop", "timezone": "America/New_York"}):
        rejected = send(client, path, {**change, "expected": expected}, key, method="PATCH")
        assert rejected.status_code == 400 and rejected.json["error"] == "invalid_expected_settings"
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    data = {**change, "expected": {"name": "Cedar Workshop"}}
    assert send(client, path, data, key, method="PATCH").status_code == 200


def test_committed_legacy_settings_replay_without_updating_again(app, seed, db, monkeypatch):
    client = app.test_client()
    login(client, "admin")
    path, key = "/api/admin/organization", uuid4()
    apply = management.update_organization
    legacy = {"name": "Grove"}

    def old_server(conn, actor, data):
        return apply(conn, actor, {**data, "expected": {"name": "Cedar Workshop"}})

    with monkeypatch.context() as old:
        old.setattr(management, "update_organization", old_server)
        first = send(client, path, legacy, key, method="PATCH")
    assert first.status_code == 200
    assert send(client, path, legacy, method="PATCH").status_code == 400
    replay = send(client, path, legacy, key, method="PATCH")
    assert replay.json == first.json and replay.headers["Idempotency-Replayed"] == "true"
    assert db.execute("SELECT count(*) n FROM audit_events").fetchone()["n"] == 1


def test_admin_organization_and_catalog(app, seed):
    client = app.test_client()
    login(client, "admin")
    org = "/api/admin/organization"
    assert client.get(org).json["timezone"] == "America/New_York"
    bad_zone = send(client, org, {"timezone": "Nowhere/MadeUp"}, method="PATCH")
    assert bad_zone.status_code == 400
    changes = {"timezone": "Europe/Paris", "name": "Linden Workshop"}
    expected = {"timezone": "America/New_York", "name": "Cedar Workshop"}
    assert send(client, org, {**changes, "expected": expected}, method="PATCH").status_code == 200
    assert client.get(org).json == {"id": seed["org_id"], **changes}

    jobs, phases = "/api/admin/jobs", "/api/admin/phases"
    job = send(client, jobs, {"name": "Canal House"}).json
    phase = send(client, phases, {"name": "Inspection"}).json
    assert job in client.get(jobs).json["jobs"]
    assert phase in client.get(phases).json["phases"]
    assert send(client, jobs, {"name": "Canal House"}).status_code == 409
    rename = f"{jobs}/{seed['job_id']}"
    duplicate = {"name": job["name"]}
    retry = str(uuid4())
    assert send(client, rename, duplicate, key=retry, method="PATCH").status_code == 409
    replay = send(client, rename, duplicate, key=retry, method="PATCH")
    assert replay.json["error"] == "name_taken" and replay.headers["Idempotency-Replayed"] == "true"
    path = "/api/admin/job-phases"
    pair = {"job_id": job["id"], "phase_id": phase["id"], "active": True}
    assert send(client, path, pair, method="PUT").json == pair
    assert pair in client.get(path).json["job_phases"]
    pair["active"] = False
    assert send(client, path, pair, method="PUT").json == pair
    assert pair in client.get(path).json["job_phases"]
    assert send(client, path, {**pair, "job_id": 999999999}, method="PUT").status_code == 404
    assert send(client, f"{jobs}/{job['id']}", {"active": 1}, method="PATCH").status_code == 400
    key = str(uuid4())
    for job_id, expected in [(job["id"], 200), (seed["job_id"], 409)]:
        result = send(client, f"{jobs}/{job_id}", {"active": False}, key=key, method="PATCH")
        assert result.status_code == expected


def test_users_revoke_sessions_protect_admin_and_exclude_credentials(app, seed, db):
    admin, manager = app.test_client(), app.test_client()
    login(admin, "admin")
    login(manager, "manager")
    path = "/api/admin/users"
    create = {
        "username": "Avery",
        "display_name": "Avery",
        "role": "worker",
        "password": seed["password"],
    }
    key = str(uuid4())
    first = send(admin, path, create, key=key)
    assert first.status_code == 201 and first.json["username"] == "avery"
    assert send(admin, path, create, key=key).json == first.json
    listed = {**first.json, "email": None, "must_change_password": True, "open_shift": False, "has_entries": False}
    assert listed in admin.get(path).json["users"]
    assert send(admin, path, create).status_code == 409
    assert "password" not in first.json and "password_hash" not in first.json
    assert (
        send(admin, f"{path}/{seed['admin_id']}", {"role": "manager"}, method="PATCH").status_code == 409
    )
    assert (
        send(admin, f"{path}/{seed['admin_id']}", {"active": False}, method="PATCH").status_code == 409
    )
    target = f"{path}/{seed['manager_id']}"
    assert send(admin, target, {"password": seed["password"]}, method="PATCH").status_code == 200
    assert manager.get("/api/reports?start=2024-01-01&end=2024-02-01").status_code == 401
    events = db.execute("SELECT before_data, after_data FROM audit_events").fetchall()
    receipts = db.execute("SELECT * FROM action_receipts").fetchall()
    for rows in (events, receipts):
        assert seed["password"] not in str(rows) and "password_hash" not in str(rows)


def test_management_access_is_role_scoped(app, seed):
    worker, manager = app.test_client(), app.test_client()
    login(worker)
    login(manager, "manager")
    for client in (worker, manager):
        assert client.get("/api/admin/users").status_code == 403
        assert send(client, "/api/admin/jobs", {"name": "West Dock"}).status_code == 403
    for path in ("/api/reports", "/api/management/entries"):
        assert worker.get(path).status_code == 403
        assert manager.get(f"{path}?start=2024-03-11&end=2024-03-10").status_code == 400
    assert send(worker, "/api/entries/1/void", {"reason": "error"}).status_code == 403


def test_demotion_blocks_manager_receipt_before_replay(app, seed, db):
    admin, manager = app.test_client(), app.test_client()
    login(admin, "admin")
    login(manager, "manager")
    entry_id = _entry(db, seed, "2024-01-12 13:00Z", "2024-01-12 16:00Z")
    path = f"/api/entries/{entry_id}/void"
    key, body = str(uuid4()), {"reason": "Work order cancelled", "expected_ended_at": "2024-01-12T16:00Z"}
    assert send(manager, path, body, key=key).status_code == 200
    assert send(manager, path, body, key=key).headers["Idempotency-Replayed"] == "true"

    user_path = f"/api/admin/users/{seed['manager_id']}"
    assert send(admin, user_path, {"role": "worker"}, method="PATCH").status_code == 200
    assert send(manager, path, body, key=key).status_code == 401

    # Same organization, actor, key and payload. The new session lacks the original role.
    login(manager, "manager")
    blocked = send(manager, path, body, key=key)
    assert blocked.status_code == 403 and blocked.json["error"] == "forbidden"
    assert "worker_id" not in blocked.json
    assert "Idempotency-Replayed" not in blocked.headers
    count = db.execute("SELECT count(*) AS n FROM audit_events WHERE action='entry.void'").fetchone()
    assert count["n"] == 1


def test_half_open_report_includes_entire_overnight_and_splits_phases(app, seed, db):
    manager = app.test_client()
    login(manager, "manager")
    # Local March 10 spans 05:00Z to 04:00Z. The first included shift crosses the DST gap.
    _entry(db, seed, "2024-03-10 04:00Z", "2024-03-10 05:00Z")
    _entry(db, seed, "2024-03-10 05:00Z", "2024-03-10 07:00Z")
    _entry(db, seed, "2024-03-10 07:00Z", "2024-03-10 08:00Z")
    _entry(db, seed, "2024-03-10 09:00Z", "2024-03-10 13:00Z", phase="phase2_id")
    _entry(db, seed, "2024-03-10 13:00Z", "2024-03-10 14:00Z", void=True)
    _entry(db, seed, "2024-03-11 03:00Z", "2024-03-11 05:00Z")
    _entry(db, seed, "2024-03-10 06:00Z", "2024-03-10 07:00Z", worker="worker2_id")
    _entry(db, seed, "2024-03-11 04:00Z", "2024-03-11 05:00Z", worker="worker2_id")
    _entry(db, seed, "2024-03-10 14:00Z", None, worker="manager_id")
    path = "/api/reports?start=2024-03-10&end=2024-03-11"
    rows = {row["phase_id"]: row for row in manager.get(path).json["rows"]}
    assert set(rows) == {seed["phase_id"], seed["phase2_id"]}
    first = rows[seed["phase_id"]]
    assert first["job_id"] == seed["job_id"] and first["distinct_workers"] == 2
    assert first["entry_count"] == 4 and first["total_hours"] == 6
    assert rows[seed["phase2_id"]]["total_hours"] == 4


def test_fall_back_counts_repeated_hour_and_final_hour_of_long_day(app, seed, db):
    client = app.test_client()
    login(client, "admin")
    _entry(db, seed, "2024-11-03 05:30Z", "2024-11-03 06:30Z")
    _entry(db, seed, "2024-11-04 04:30Z", "2024-11-04 05:00Z")
    _entry(db, seed, "2024-11-04 05:00Z", "2024-11-04 06:00Z")
    rows = client.get("/api/reports?start=2024-11-03&end=2024-11-04").json["rows"]
    assert len(rows) == 1
    assert rows[0]["total_hours"] == 1.5 and rows[0]["entry_count"] == 2


def test_correct_and_void_preserve_history_and_reject_overlaps_atomically(app, seed, db):
    manager = app.test_client()
    login(manager, "manager")
    original = _entry(db, seed, "2024-01-12 13:00Z", "2024-01-12 16:00Z")
    _entry(db, seed, "2024-01-12 16:00Z", "2024-01-12 18:00Z")
    correction = f"/api/entries/{original}/correct"
    reason = {"reason": "Checked the work order", "expected_ended_at": "2024-01-12T16:00Z"}
    assert send(manager, correction, {"ended_at": "2024-01-12T17:00Z"}).status_code == 400
    assert send(manager, correction, {**reason, "ended_at": "2024-01-12T17:00"}).status_code == 400
    invalid = send(manager, correction, {**reason, "phase_id": 99999999})
    assert invalid.status_code == 422
    overlap = send(manager, correction, {**reason, "ended_at": "2024-01-12T17:00Z"})
    assert overlap.status_code == 409 and overlap.json["error"] == "overlap"
    assert (
        db.execute("SELECT voided_at FROM time_entries WHERE id=%s", (original,)).fetchone()["voided_at"]
        is None
    )
    payload = {**reason, "phase_id": seed["phase2_id"]}
    key = str(uuid4())
    result = send(manager, correction, payload, key=key)
    assert result.status_code == 201 and result.json["replaces_id"] == original
    assert send(manager, correction, payload, key=key).json == result.json
    assert send(manager, correction, payload).status_code == 409
    row = db.execute("SELECT voided_at, phase_id FROM time_entries WHERE id=%s", (original,)).fetchone()
    assert row["voided_at"] is not None and row["phase_id"] == seed["phase_id"]
    event = db.execute("SELECT * FROM audit_events WHERE action='entry.correct'").fetchone()
    assert event["reason"] == reason["reason"] and event["actor_id"] == seed["manager_id"]
    assert event["before_data"]["id"] == original and event["after_data"]["id"] == result.json["id"]
    body = {"reason": "Duplicate", "expected_ended_at": result.json["ended_at"]}
    void = send(manager, f"/api/entries/{result.json['id']}/void", body)
    assert void.status_code == 200 and void.json["voided_at"]
    rows = manager.get("/api/reports?start=2024-01-12&end=2024-01-13").json["rows"]
    assert len(rows) == 1 and rows[0]["total_hours"] == 2


def test_manager_can_close_missed_punch_via_replacement(app, seed, db):
    manager = app.test_client()
    login(manager, "manager")
    original = _entry(db, seed, "2024-01-12 13:00Z", None)
    dates = "?start=2024-01-12&end=2024-01-13"
    review = "/api/management/entries" + dates
    (entry,) = manager.get(review).json["entries"]
    assert entry["id"] == original and entry["ended_at"] is None
    correction = f"/api/entries/{original}/correct"
    change = {"reason": "Missed clock-out", "ended_at": "2024-01-12T16:00-05:00", "expected_ended_at": None}
    assert send(manager, correction, change).status_code == 201
    (revised,) = manager.get(review).json["entries"]
    assert revised["replaces_id"] == original and revised["ended_at"] == "2024-01-12T21:00:00+00:00"
    assert manager.get("/api/reports" + dates).json["rows"][0]["total_hours"] == 8


def _missed_shift(seed):
    return {
        "worker_id": seed["worker_id"],
        "job_id": seed["job_id"],
        "phase_id": seed["phase_id"],
        "started_at": "2024-01-12T08:00:00-05:00",
        "ended_at": "2024-01-12T11:00:00-05:00",
        "reason": "Confirmed missing shift with crew lead",
    }


def test_manager_records_missed_shift_once_and_audits_actor(app, seed, db):
    manager, worker = app.test_client(), app.test_client()
    login(manager, "manager")
    login(worker)
    path, fields, key = "/api/management/entries", _missed_shift(seed), str(uuid4())
    assert send(worker, path, fields).status_code == 403
    result = send(manager, path, fields, key=key)
    assert result.status_code == 201
    assert result.json["replaces_id"] is None and result.json["worker_id"] == seed["worker_id"]
    assert result.json["started_at"] == "2024-01-12T13:00:00+00:00"
    replay = send(manager, path, fields, key=key)
    assert replay.json == result.json and replay.headers["Idempotency-Replayed"] == "true"
    overlap = send(manager, path, {**fields, "phase_id": seed["phase2_id"]})
    assert overlap.status_code == 409 and overlap.json["error"] == "overlap"
    (event,) = db.execute("SELECT * FROM audit_events WHERE action = 'entry.record'").fetchall()
    assert event["actor_id"] == seed["manager_id"] and event["reason"] == fields["reason"]
    assert event["after_data"]["id"] == result.json["id"]
    assert event["after_data"]["worker_id"] == seed["worker_id"]
    assert worker.get("/api/status").json["entry"] is None
    rows = manager.get("/api/reports?start=2024-01-12&end=2024-01-13").json["rows"]
    assert len(rows) == 1 and rows[0]["total_hours"] == 3


def test_missed_shift_requires_reason_offsets_active_worker_and_allowed_pair(app, seed, db):
    admin = app.test_client()
    login(admin, "admin")
    path, fields = "/api/management/entries", _missed_shift(seed)
    for change, expected in [
        ({"reason": "  "}, 400),
        ({"ended_at": "2024-01-12T11:00:00"}, 400),
        ({"ended_at": fields["started_at"]}, 400),
        ({"ended_at": "2999-02-01T12:00Z"}, 409),
        ({"worker_id": 99999999}, 404),
        ({"org_id": seed["org_id"]}, 400),
        ({"phase_id": 99999999}, 422),
    ]:
        assert send(admin, path, {**fields, **change}).status_code == expected
    missing = {k: v for k, v in fields.items() if k != "reason"}
    assert send(admin, path, missing).status_code == 400
    pair = {"job_id": fields["job_id"], "phase_id": fields["phase_id"], "active": False}
    assert send(admin, "/api/admin/job-phases", pair, method="PUT").status_code == 200
    assert send(admin, path, fields).json["error"] == "inactive_pair"
    user = f"/api/admin/users/{seed['worker_id']}"
    assert send(admin, user, {"active": False}, method="PATCH").status_code == 200
    assert (
        send(admin, path, {**fields, "phase_id": seed["phase2_id"]}).json["error"] == "inactive_worker"
    )
    assert db.execute("SELECT id FROM time_entries").fetchone() is None
