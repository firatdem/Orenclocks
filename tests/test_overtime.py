"""Overtime approval is a decision on one complete worker/job/day snapshot."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from conftest import login, send

from orenclocks.services import management, overtime

APPROVE = "/api/management/overtime/approve"
REPORT = "/api/management/entries?start=2024-11-03&end=2024-11-04"


def _client(app, username):
    client = app.test_client()
    login(client, username)
    return client


@pytest.fixture
def manager(app, db, seed):
    db.execute("UPDATE jobs SET review_after_8h=true WHERE id=%s", (seed["job_id"],))
    return _client(app, "manager")


@pytest.fixture
def shift(db, seed):
    def add(start="2024-11-03 04:00Z", end="2024-11-03 13:00Z", *, phase="phase_id",
            worker="worker_id", job=None, void=False, estimated=False):
        return db.execute(
            """INSERT INTO time_entries
                 (org_id,worker_id,job_id,phase_id,started_at,ended_at,voided_at,auto_close_at,estimated_end)
               VALUES (%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() END,%s,%s) RETURNING id""",
            (seed["org_id"], seed[worker], job or seed["job_id"], seed[phase], start, end, void,
             end if estimated else None, estimated),
        ).fetchone()["id"]

    return add


def _payload(seed, *ids):
    return {
        "worker_id": seed["worker_id"], "job_id": seed["job_id"], "day": "2024-11-03",
        "timezone": "America/New_York", "entry_ids": list(ids),
    }


def test_approval_covers_all_phases_on_local_start_day_and_audits_latest_work(manager, seed, db, shift):
    # The first eight elapsed hours include a repeated hour. The last two cross
    # midnight. Backfill the earlier entry last so the largest ID is not the latest.
    last = shift("2024-11-04 04:00Z", "2024-11-04 06:00Z", phase="phase2_id")
    first = shift(end="2024-11-03 12:00Z")
    shift(void=True)
    shift("2024-11-04 06:00Z", "2024-11-04 15:00Z")
    db.execute("UPDATE jobs SET active=false WHERE id=%s", (seed["job_id"],))
    db.execute("UPDATE users SET active=false WHERE id=%s", (seed["worker_id"],))
    url = REPORT + f"&phase_id={seed['phase_id']}"
    report = manager.get(url).json
    assert report["summary"]["total_hours"] == 8
    (day,) = report["overtime"]
    assert day == {
        "worker_id": seed["worker_id"], "worker_name": "Worker", "job_id": seed["job_id"],
        "job_name": "Bridge House", "day": "2024-11-03", "entry_ids": [last, first],
        "total_hours": 10, "overtime_hours": 2, "open_count": 0, "estimated_count": 0,
        "can_approve": True, "approved_by": None, "approved_by_name": None, "approved_at": None,
    }
    data, key = _payload(seed, last, first), uuid4()
    result = send(manager, APPROVE, data, key)
    assert result.status_code == 201
    assert result.json == {
        **data, "approved_by": seed["manager_id"], "approved_at": result.json["approved_at"],
        "overtime_hours": 2,
    }
    assert send(manager, APPROVE, data).json["error"] == "stale_overtime"
    reviewed = manager.get(REPORT).json["overtime"][0]
    assert reviewed == {
        **day, "approved_by": seed["manager_id"], "approved_by_name": "Manager",
        "approved_at": result.json["approved_at"], "can_approve": False,
    }
    (event,) = db.execute("SELECT * FROM audit_events").fetchall()
    assert event["actor_id"] == seed["manager_id"] and event["action"] == "overtime.approve"
    assert event["entity_type"] == "time_entry" and event["entity_id"] == str(last) and event["reason"]
    for side in ("before_data", "after_data"):
        assert event[side]["entry_ids"] == [last, first] and event[side]["phase_id"] == seed["phase2_id"]
    assert event["after_data"]["approved_by"] == seed["manager_id"]
    (visible,) = manager.get(f"/api/entries/{last}/history").json["events"]
    assert visible["after"]["overtime_hours"] == 2 and visible["after"]["entry_ids"] == [last, first]
    assert visible["after"]["timezone"] == "America/New_York"
    assert manager.get(f"/api/entries/{first}/history").json["events"] == [visible]


def test_worker_job_day_thresholds_and_phase_matching_use_one_snapshot(manager, db, seed, shift, monkeypatch):
    org, phase = seed["org_id"], seed["phase2_id"]
    other = db.execute(
        "INSERT INTO jobs(org_id,name,review_after_8h) VALUES (%s,'Meadow',true) RETURNING id", (org,)
    ).fetchone()["id"]
    db.execute("INSERT INTO job_phases(org_id,job_id,phase_id) VALUES (%s,%s,%s)", (org, other, phase))
    shift(end="2024-11-03 12:00Z")
    shift("2024-11-03 12:00Z", "2024-11-03 13:00Z", job=other, phase="phase2_id")
    second = shift(worker="worker2_id")
    assert "overtime" not in manager.get(REPORT + f"&phase_id={phase}").json
    assert "overtime" not in manager.get(REPORT + f"&worker_id={seed['worker_id']}").json
    (row,) = manager.get(REPORT + f"&job_id={seed['job_id']}").json["overtime"]
    assert row["worker_id"] == seed["worker2_id"] and row["entry_ids"] == [second]
    days = overtime.repo.days

    def add_after_summary(*args, **kwargs):
        shift("2024-11-03 13:00Z", "2024-11-03 14:00Z")
        return days(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(overtime.repo, "days", add_after_summary)
        report = manager.get(REPORT).json
    assert report["summary"]["total_hours"] == 18 and report["overtime"] == [row]
    assert len(manager.get(REPORT).json["overtime"]) == 2


def test_permission_and_worker_role_rechecked_before_replay(app, manager, seed, db, shift):
    worker, admin = _client(app, "worker"), _client(app, "admin")
    data, key = _payload(seed, shift()), uuid4()
    supervisor_time = {**_payload(seed, shift(worker="manager_id")), "worker_id": seed["manager_id"]}
    own = {**_payload(seed, shift(worker="admin_id")), "worker_id": seed["admin_id"]}
    assert app.test_client().post(APPROVE, json=data).status_code == 401
    assert manager.post(APPROVE, json=data).status_code == 403
    for client, payload in ((worker, data), (manager, supervisor_time), (manager, own), (admin, own)):
        assert send(client, APPROVE, payload).status_code == 403
    assert [r["can_approve"] for r in manager.get(REPORT).json["overtime"]] == [False, False, True]
    assert send(admin, APPROVE, supervisor_time).status_code == 201
    assert send(manager, APPROVE, data, key).status_code == 201
    db.execute("UPDATE users SET role='manager' WHERE id=%s", (seed["worker_id"],))
    denied = send(manager, APPROVE, data, key)
    assert denied.status_code == 403 and "Idempotency-Replayed" not in denied.headers
    assert send(manager, APPROVE, {**data, "worker_id": 99999}).status_code == 404


def test_validation_rejects_unsigned_inputs_and_invalid_snapshots(manager, seed, db, shift):
    data, key = _payload(seed, shift()), uuid4()
    for change in (
        {"org_id": seed["org_id"]}, {"overtime_hours": 23}, {"day": "2024-11-31"}, {"day": None},
        {"timezone": ""}, {"entry_ids": None}, {"entry_ids": []}, {"entry_ids": [1, 1]},
        {"entry_ids": [2, 1]}, {"entry_ids": list(range(1, 1002))},
    ):
        assert send(manager, APPROVE, {**data, **change}, key).status_code == 400
    for change in ({"worker_id": True}, {"job_id": -1}, {"entry_ids": [True]}, {"entry_ids": [2**63]}):
        assert send(manager, APPROVE, {**data, **change}, key).status_code == 422
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    for change in ({"job_id": 99999}, {"timezone": "UTC"}, {"day": "2024-11-04"}, {"entry_ids": [99999]}):
        response = send(manager, APPROVE, {**data, **change})
        assert response.status_code == 409 and response.json["error"] == "stale_overtime"
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()
    assert send(manager, APPROVE, data, key).status_code == 201
    assert send(manager, APPROVE, {**data, "entry_ids": [99999]}, key).json["error"] == "key_mismatch"


def test_disabled_and_open_days_reject_without_changing_time(manager, seed, db, shift):
    data, key = _payload(seed, shift()), uuid4()
    db.execute("UPDATE jobs SET review_after_8h=false")
    assert "overtime" not in manager.get(REPORT).json
    conflict = send(manager, APPROVE, data, key)
    assert conflict.status_code == 409 and conflict.json["error"] == "stale_overtime"
    db.execute("UPDATE jobs SET review_after_8h=true")
    replay = send(manager, APPROVE, data, key)
    assert replay.data == conflict.data and replay.headers["Idempotency-Replayed"] == "true"
    shift("2024-11-03 14:00Z", None, phase="phase2_id")
    (day,) = manager.get(REPORT + f"&phase_id={seed['phase_id']}").json["overtime"]
    assert day["open_count"] == 1 and not day["can_approve"] and day["entry_ids"] == data["entry_ids"]
    assert send(manager, APPROVE, data).json["error"] == "stale_overtime"
    assert db.execute("SELECT count(*) AS n FROM time_entries WHERE ended_at IS NULL").fetchone()["n"] == 1
    assert not db.execute("SELECT 1 FROM overtime_approvals").fetchone()


def test_estimates_require_correction_and_later_changes_never_revive_approval(manager, seed, db, shift):
    entry = shift("2024-11-03 20:00Z", "2024-11-04 05:00Z", estimated=True)
    data = _payload(seed, entry)
    (day,) = manager.get(REPORT).json["overtime"]
    assert day["estimated_count"] == 1 and not day["can_approve"]
    assert send(manager, APPROVE, data).json["error"] == "stale_overtime"
    end = "2024-11-04T05:00:00Z"
    correction = {"expected_ended_at": end, "ended_at": end, "reason": "Confirmed end with crew lead"}
    replacement = send(manager, f"/api/entries/{entry}/correct", correction)
    assert replacement.status_code == 201
    assert send(manager, APPROVE, data).json["error"] == "stale_overtime"
    current, key = _payload(seed, replacement.json["id"]), uuid4()
    saved = send(manager, APPROVE, current, key)
    assert saved.status_code == 201
    extra = shift("2024-11-03 14:00Z", "2024-11-03 15:00Z")
    assert not db.execute("SELECT 1 FROM overtime_approvals").fetchone()
    assert send(manager, APPROVE, current).status_code == 409
    void = {"expected_ended_at": "2024-11-03T15:00:00Z", "reason": "Wrong assignment"}
    assert send(manager, f"/api/entries/{extra}/void", void).status_code == 200
    replay = send(manager, APPROVE, current, key)
    assert replay.headers["Idempotency-Replayed"] == "true" and replay.data == saved.data
    assert manager.get(REPORT).json["overtime"][0]["can_approve"]
    assert send(manager, APPROVE, current).status_code == 201


def test_correction_reopens_only_the_affected_day_and_only_on_commit(manager, seed, db, shift):
    entry = shift()
    body, key = _payload(seed, entry), uuid4()
    saved = send(manager, APPROVE, body, key)
    assert saved.status_code == 201
    shift("2024-11-04 05:00Z", "2024-11-04 07:00Z")
    path = f"/api/entries/{entry}/correct"
    correction = {"expected_ended_at": "2024-11-03T13:00Z", "reason": "Checked the exit log"}
    overlap = send(manager, path, {**correction, "ended_at": "2024-11-04T05:30Z"})
    assert overlap.json["error"] == "overlap"
    assert manager.get(REPORT).json["overtime"][0]["approved_at"] == saved.json["approved_at"]

    changed = send(manager, path, {**correction, "ended_at": "2024-11-03T14:00Z"})
    assert changed.status_code == 201
    assert send(manager, APPROVE, body, key).data == saved.data
    assert send(manager, APPROVE, body).json["error"] == "stale_overtime"
    assert not db.execute("SELECT 1 FROM overtime_approvals").fetchone()
    (day,) = manager.get(REPORT).json["overtime"]
    assert day["can_approve"] and day["overtime_hours"] == 2 and day["entry_ids"] == [changed.json["id"]]


def test_concurrent_reviewers_and_retries_commit_one_approval(app, manager, seed, db, shift):
    retry, admin = _client(app, "manager"), _client(app, "admin")
    data, key, gate = _payload(seed, shift()), uuid4(), Barrier(3)

    def submit(client, token):
        gate.wait(timeout=5)
        return send(client, APPROVE, data, token)

    with ThreadPoolExecutor(max_workers=3) as pool:
        a, b, c = pool.map(submit, (manager, retry, admin), (key, key, uuid4()))
    assert a.data == b.data and sorted([a.status_code, c.status_code]) == [201, 409]
    assert {a.headers["Idempotency-Replayed"], b.headers["Idempotency-Replayed"]} == {"false", "true"}
    assert db.execute("SELECT count(*) AS n FROM overtime_approvals").fetchone()["n"] == 1
    assert db.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 1
    assert db.execute("SELECT count(*) AS n FROM action_receipts").fetchone()["n"] == 2


def test_audit_failure_and_contended_zone_roll_back_approval(manager, seed, db, shift, monkeypatch):
    data, key = _payload(seed, shift()), uuid4()
    with db.transaction():
        db.execute("SELECT id FROM organizations FOR UPDATE")
        assert send(manager, APPROVE, data, key).status_code == 503

    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError()

    with monkeypatch.context() as patch:
        patch.setattr(overtime, "audit", unavailable)
        assert send(manager, APPROVE, data, key).status_code == 503
    for table in ("overtime_approvals", "audit_events", "action_receipts"):
        assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
    assert send(manager, APPROVE, data, key).status_code == 201


def test_large_snapshots_do_not_block_normal_reports(manager, shift, monkeypatch):
    shift()
    shift("2024-11-03 14:00Z", "2024-11-03 15:00Z")
    with monkeypatch.context() as patch:
        patch.setattr(overtime, "MAX_ENTRY_IDS", 1)
        report = manager.get(REPORT).json
    assert report["overtime_limited"] and "overtime" not in report
    assert report["summary"]["total_hours"] == 10
    monkeypatch.setattr(management, "REPORT_ROW_LIMIT", 1)
    report = manager.get(REPORT).json
    assert report["overtime_limited"] and "overtime" not in report
    assert len(report["rows"]) == 1 and len(report["entries"]) == 2
