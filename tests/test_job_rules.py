"""Job defaults and recurring cutoffs shared by administrators and supervisors."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from conftest import login, send

from orenclocks.repositories import board
from orenclocks.services import management

JOBS = "/api/admin/jobs"
PHASES = "/api/admin/phases"
BOTH = {"review_after_8h": True, "auto_close_time": "18:00", "expected_auto_close_time": None}


def cutoff_path(job):
    return f"/api/management/jobs/{job}/cutoff"


def cutoff(new, original=None):
    return {"auto_close_time": new, "expected_auto_close_time": original}


@pytest.fixture
def admin(app, seed):
    client = app.test_client()
    login(client, "admin")
    return client


@pytest.fixture
def manager(app, seed):
    client = app.test_client()
    login(client, "manager")
    return client


def rules(row):
    return row["review_after_8h"], row["auto_close_time"]


def test_job_rules_default_off_and_do_not_transfer_on_copy_or_import(admin, seed):
    source = f"{JOBS}/{seed['job_id']}"
    assert rules(admin.get(JOBS).json["jobs"][0]) == (False, None)
    assert rules(send(admin, source, BOTH, method="PATCH").json) == (True, "18:00")
    fresh = send(admin, JOBS, {"name": "Courtyard"})
    assert fresh.status_code == 201 and rules(fresh.json) == (False, None)
    assert send(admin, source + "/duplicate", {"name": "Gallery"}).status_code == 201
    batch = {"csv": "name,job_number,site_address\nSouth Wing,SW-1,"}
    assert send(admin, JOBS + "/import", batch).status_code == 201
    jobs = admin.get(JOBS).json["jobs"]
    assert len(jobs) == 4
    for job in jobs:
        enabled = job["id"] == seed["job_id"]
        assert rules(job) == (enabled, "18:00" if enabled else None)


def test_create_patch_and_replay_keep_the_original_rules_and_history(admin, db):
    key = uuid4()
    data = {
        "name": "Studio", "review_after_8h": True, "site_address": "27 Finch Lane", "auto_close_time": "00:00"
    }
    created = send(admin, JOBS, data, key)
    assert created.status_code == 201 and rules(created.json) == (True, "00:00")
    path = f"{JOBS}/{created.json['id']}"
    change, patch_key = cutoff("23:59", "00:00"), uuid4()
    saved = send(admin, path, change, patch_key, "PATCH")
    assert saved.status_code == 200 and rules(saved.json) == (True, "23:59")
    for fields in ({"name": "Studio Annex"}, {"active": False}, {"active": True}):
        assert rules(send(admin, path, fields, method="PATCH").json) == (True, "23:59")
    off = send(admin, path, cutoff(None, "23:59"), method="PATCH")
    assert rules(off.json) == (True, None)
    assert rules(send(admin, path, {"review_after_8h": False}, method="PATCH").json) == (False, None)

    for url, body, token, method, original in (
        (JOBS, data, key, "POST", created), (path, change, patch_key, "PATCH", saved),
    ):
        replay = send(admin, url, body, token, method)
        assert replay.headers["Idempotency-Replayed"] == "true" and replay.json == original.json
        mismatched = send(admin, url, {**body, "auto_close_time": None}, token, method)
        assert mismatched.status_code == 409 and mismatched.json["error"] == "key_mismatch"
    jobs = admin.get(JOBS).json["jobs"]
    assert rules(next(row for row in jobs if row["id"] == created.json["id"])) == (False, None)
    history = admin.get("/api/management/audit?kind=setup&start=2000-01-01&end=2100-01-01")
    events = history.json["events"]
    assert len(events) == 7 and rules(events[-1]["after"]) == (True, "00:00")
    assert rules(events[-2]["before"]) == (True, "00:00") and rules(events[-2]["after"]) == (True, "23:59")
    assert rules(events[0]["after"]) == (False, None)
    assert data["site_address"] not in history.text
    assert data["site_address"] not in str(db.execute("SELECT response FROM action_receipts").fetchall())


def test_job_rule_types_and_preconditions_are_checked_before_claim(admin, manager, seed, db):
    job = f"{JOBS}/{seed['job_id']}"
    crew = cutoff_path(seed["job_id"])
    phase = f"{PHASES}/{seed['phase_id']}"
    for value in (0, 1, "false", "true", None, [], {}):
        assert send(admin, JOBS, {"name": "New site", "review_after_8h": value}).status_code == 400
        assert send(admin, job, {"review_after_8h": value}, method="PATCH").status_code == 400
    for value in (False, 0, [], {}, "", "8:00", "24:00", "23:60", "18:00:00", "08:00 ", "１８:００"):
        assert send(admin, JOBS, {"name": "New site", "auto_close_time": value}).status_code == 400
        assert send(admin, job, cutoff(value), method="PATCH").status_code == 400
        assert send(manager, crew, cutoff(None, value), method="PATCH").status_code == 400
    for invalid in ({"auto_close_time": None}, {"expected_auto_close_time": None}):
        for client, path in ((admin, job), (manager, crew)):
            result = send(client, path, invalid, method="PATCH")
            assert result.status_code == 400 and result.json["error"] == "invalid_body"
    assert send(admin, JOBS, {"name": "New site", **cutoff("12:00")}).status_code == 400
    for rule, value in BOTH.items():
        assert send(admin, PHASES, {"name": "Testing", rule: value}).status_code == 400
        assert send(admin, phase, {rule: value}, method="PATCH").status_code == 400
        assert send(admin, job + "/duplicate", {"name": "Copy", rule: value}).status_code == 400
        batch = {"csv": "name,job_number,site_address\nNew site,,", rule: value}
        assert send(admin, JOBS + "/import", batch).status_code == 400
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()


def test_only_admins_can_use_or_replay_full_job_edit(app, admin, seed, db):
    job = f"{JOBS}/{seed['job_id']}"
    key = uuid4()
    assert send(admin, job, BOTH, key, "PATCH").status_code == 200
    for role in ("worker", "manager"):
        client = app.test_client()
        login(client, role)
        assert client.get(JOBS).status_code == 403
        assert send(client, JOBS, {"name": "Other site", **BOTH}).status_code == 403
        assert send(client, job, BOTH, method="PATCH").status_code == 403
    db.execute("UPDATE users SET role='manager' WHERE id=%s", (seed["admin_id"],))
    denied = send(admin, job, BOTH, key, "PATCH")
    assert denied.status_code == 403 and "Idempotency-Replayed" not in denied.headers


def test_failed_audit_rolls_back_rule_change_and_receipt(admin, seed, db, monkeypatch):
    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError()

    job = f"{JOBS}/{seed['job_id']}"
    key = uuid4()
    with monkeypatch.context() as patch:
        patch.setattr(management, "audit", unavailable)
        assert send(admin, job, BOTH, key, "PATCH").status_code == 503
    assert rules(admin.get(JOBS).json["jobs"][0]) == (False, None)
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert send(admin, job, BOTH, key, "PATCH").status_code == 200


def test_board_includes_active_jobs_without_phases_in_the_roster_snapshot(admin, manager, db, seed, monkeypatch):
    job = seed["job_id"]
    new = send(admin, JOBS, {
        "name": "West Wing", "auto_close_time": "00:00", "site_address": "17 Pine Street"
    }).json
    archived = send(admin, JOBS, {"name": "Archive", "auto_close_time": "09:45"}).json
    assert send(admin, f"{JOBS}/{archived['id']}", {"active": False}, method="PATCH").status_code == 200
    expected = [{"job_id": job, "auto_close_time": None}, {"job_id": new["id"], "auto_close_time": "00:00"}]
    assert admin.get("/api/board").json["cutoffs"] == expected
    assert board.cutoffs(db, seed["org_id"] + 1) == []
    roster = board.roster

    def concurrent_change(conn, org):
        rows = roster(conn, org)
        db.execute("UPDATE jobs SET auto_close_time='17:30' WHERE id=%s", (job,))
        # This change commits after the roster read. The next request must
        # observe it, even when the session itself still exists.
        db.execute("UPDATE users SET must_change_password=true WHERE id=%s", (seed["manager_id"],))
        return rows

    with monkeypatch.context() as patch:
        patch.setattr(board, "roster", concurrent_change)
        result = manager.get("/api/board")
    assert result.json["cutoffs"] == expected and "17 Pine Street" not in result.text
    assert manager.get("/api/board").status_code == 403
    assert admin.get("/api/board").json["cutoffs"][0]["auto_close_time"] == "17:30"


def test_supervisor_updates_only_the_cutoff_with_a_minimal_replayable_receipt(app, manager, db, seed):
    job, key = seed["job_id"], uuid4()
    path, data = cutoff_path(job), cutoff("18:35")
    db.execute("UPDATE jobs SET site_address='22 Fern Lane', review_after_8h=true")
    worker = app.test_client()
    login(worker)
    assert send(worker, path, data, method="PATCH").status_code == 403
    assert manager.patch(path, json=data).status_code == 403
    for extra in ({"active": False}, {"name": "Rename"}, {"review_after_8h": False}, {"org_id": 2}):
        assert send(manager, path, {**data, **extra}, method="PATCH").status_code == 400
    assert send(manager, cutoff_path(99999), data, method="PATCH").status_code == 404
    assert management.repo.lock_cutoff(db, seed["org_id"] + 1, job) is None
    assert management.repo.update_cutoff(db, seed["org_id"] + 1, job, None) is None
    saved = send(manager, path, data, key, "PATCH")
    assert saved.status_code == 200 and saved.json == {"job_id": job, "auto_close_time": "18:35"}
    (event,) = db.execute("SELECT * FROM audit_events").fetchall()
    assert event["actor_id"] == seed["manager_id"] and event["action"] == "jobs.update"
    assert event["before_data"]["auto_close_time"] is None and event["after_data"]["auto_close_time"] == "18:35"
    assert "22 Fern Lane" not in str(event)
    assert db.execute("SELECT site_address,review_after_8h FROM jobs").fetchone() == {
        "site_address": "22 Fern Lane", "review_after_8h": True,
    }
    assert send(manager, path, cutoff(None, "18:35"), method="PATCH").json["auto_close_time"] is None
    replay = send(manager, path, data, key, "PATCH")
    assert replay.data == saved.data and replay.headers["Idempotency-Replayed"] == "true"
    assert manager.get("/api/board").json["cutoffs"] == [{"job_id": job, "auto_close_time": None}]
    assert send(manager, path, cutoff("18:00"), key, "PATCH").json["error"] == "key_mismatch"
    assert send(manager, cutoff_path(job + 1), data, key, "PATCH").json["error"] == "key_mismatch"
    db.execute("UPDATE users SET role='worker' WHERE id=%s", (seed["manager_id"],))
    assert send(manager, path, data, key, "PATCH").status_code == 403


def test_cutoff_conflicts_roll_back_full_admin_edit_and_replay_after_restore(admin, manager, seed):
    job = seed["job_id"]
    path, crew = f"{JOBS}/{job}", cutoff_path(job)
    change, key = {**BOTH, "name": "Wrong site"}, uuid4()
    assert send(manager, crew, cutoff("17:00"), method="PATCH").status_code == 200
    stale = send(admin, path, change, key, "PATCH")
    assert stale.status_code == 409 and stale.json["error"] == "stale_settings"
    current = admin.get(JOBS).json["jobs"][0]
    assert rules(current) == (False, "17:00") and current["name"] == "Bridge House"
    assert send(admin, path, {"active": False}, method="PATCH").status_code == 200
    rejected_key, original = uuid4(), cutoff("20:00", "17:00")
    rejected = send(manager, crew, original, rejected_key, "PATCH")
    assert rejected.status_code == 409 and rejected.json["error"] == "inactive_pair"
    assert send(admin, path, cutoff(None, "17:00"), method="PATCH").status_code == 200
    assert send(admin, path, {"active": True}, method="PATCH").status_code == 200
    for client, url, data, token, response in (
        (manager, crew, original, rejected_key, rejected), (admin, path, change, key, stale)
    ):
        replay = send(client, url, data, token, "PATCH")
        assert replay.data == response.data and replay.headers["Idempotency-Replayed"] == "true"
    assert send(manager, crew, original, method="PATCH").json["error"] == "stale_settings"
    assert send(admin, crew, cutoff("00:00"), method="PATCH").status_code == 200


def test_concurrent_admin_and_supervisor_compare_under_the_same_job_lock(admin, manager, seed, db):
    job, gate = seed["job_id"], Barrier(2)

    def edit(client, path, new):
        gate.wait(timeout=5)
        return send(client, path, cutoff(new), method="PATCH")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = pool.map(edit, (admin, manager), (f"{JOBS}/{job}", cutoff_path(job)), ("17:10", "22:15"))
        saved, rejected = sorted(results, key=lambda response: response.status_code)
    assert saved.status_code == 200 and rejected.status_code == 409
    assert rejected.json["error"] == "stale_settings"
    assert manager.get("/api/board").json["cutoffs"][0]["auto_close_time"] == saved.json["auto_close_time"]
    assert db.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 1


def test_supervisor_cutoff_audit_failure_leaves_no_change_or_receipt(manager, seed, db, monkeypatch):
    def fail(*args, **kwargs):
        raise psycopg.OperationalError()

    path, data, key = cutoff_path(seed["job_id"]), cutoff("17:50"), uuid4()
    with monkeypatch.context() as patch:
        patch.setattr(management, "audit", fail)
        assert send(manager, path, data, key, "PATCH").status_code == 503
    assert db.execute("SELECT auto_close_time FROM jobs").fetchone()["auto_close_time"] is None
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert send(manager, path, data, key, "PATCH").status_code == 200
