"""Admin-only CSV preview, import atomicity and private receipt contents."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from conftest import login, send

from orenclocks.services import management

IMPORT = "/api/admin/jobs/import"
PREVIEW = IMPORT + "/preview"
HEADER = "name,job_number,site_address\r\n"
FILE = '\ufeff' + HEADER + '"Café, ""East""",  J-012 ,"22 Grove Road, Suite B"\r\n  North Yard  ,,\r\n'


@pytest.fixture
def admin(app, seed):
    client = app.test_client()
    login(client, "admin")
    return client


def test_preview_and_import_require_admin_and_csrf(app, admin, seed, db):
    worker, supervisor = app.test_client(), app.test_client()
    login(worker)
    login(supervisor, "manager")
    for path in (PREVIEW, IMPORT):
        data = {"csv": FILE}
        assert app.test_client().post(path, json=data).status_code == 401
        assert admin.post(path, json=data).status_code == 403
        for client in (worker, supervisor):
            assert send(client, path, data).status_code == 403
        assert send(admin, path, {**data, "org_id": seed["org_id"] + 1}).status_code == 400
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()


def test_preview_and_submit_validate_the_entire_file_before_writing(admin, db):
    limit = HEADER + "".join(f"Site {n},,\n" for n in range(50))
    assert len(send(admin, PREVIEW, {"csv": limit}).json["jobs"]) == 50
    invalid = [
        None, [], "", HEADER, "job_number,name,site_address\nA1,West,\n",
        HEADER + "West,\n", HEADER + "West,,,extra", HEADER + "  ,A-1,\n",
        HEADER + 'West,,"Unclosed', HEADER + '"West"x,,', HEADER + '"Multi\nline",,',
        HEADER + "West,,Private\x00Address", HEADER + "x" * 101 + ",,",
        HEADER + "West," + "x" * 41 + ",", HEADER + "West,," + "x" * 251,
        FILE + ",,Invalid", limit + "Too many,,",
    ]
    key = uuid4()
    for path in (PREVIEW, IMPORT):
        for value in invalid:
            result = send(admin, path, {"csv": value}, key)
            assert result.status_code == 400 and result.json["error"] == "invalid_body"
            assert "Private" not in result.text and "Grove Road" not in result.text
        assert send(admin, path, {"csv": HEADER + "x" * 32768}, key).status_code == 413
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()
    assert db.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1


def test_preview_has_no_side_effects_and_import_replays_counts_only(admin, seed, db, capsys):
    payload, key = {"csv": FILE}, uuid4()
    preview = admin.post(PREVIEW, json=payload, headers={"X-CSRF-Token": admin.csrf})
    jobs = [
        {"name": 'Café, "East"', "job_number": "J-012", "site_address": "22 Grove Road, Suite B"},
        {"name": "North Yard", "job_number": None, "site_address": None},
    ]
    assert preview.status_code == 200 and preview.json == {"jobs": jobs}
    assert preview.headers["Cache-Control"] == "no-store"
    assert db.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()

    saved = send(admin, IMPORT, payload, key)
    assert saved.status_code == 201 and saved.json == {"created": 2}
    retry = send(admin, IMPORT, payload, key)
    assert retry.data == saved.data and retry.headers["Idempotency-Replayed"] == "true"
    changed = {"csv": FILE.replace("Suite B", "Suite C")}
    assert send(admin, IMPORT, changed, key).json["error"] == "key_mismatch"
    assert send(admin, "/api/actions/reconcile", {}, key).json == {"state": "applied"}
    imported = db.execute(
        """SELECT name, job_number, site_address FROM jobs
           WHERE org_id=%s AND id<>%s AND active ORDER BY id""", (seed["org_id"], seed["job_id"])
    ).fetchall()
    assert imported == jobs
    assert not db.execute("SELECT 1 FROM job_phases WHERE job_id<>%s", (seed["job_id"],)).fetchone()
    events = db.execute("SELECT * FROM audit_events ORDER BY id").fetchall()
    assert [event["after_data"]["name"] for event in events] == [job["name"] for job in jobs]
    assert all(e["actor_id"] == seed["admin_id"] and e["action"] == "jobs.create" for e in events)
    (receipt,) = db.execute("SELECT * FROM action_receipts").fetchall()
    assert receipt["response"] == {"created": 2}
    logs = capsys.readouterr().err
    assert "North Yard" not in logs
    for output in (logs, str(receipt), str(events)):
        assert "22 Grove Road" not in output and HEADER.strip() not in output
    db.execute("UPDATE users SET role='manager' WHERE id=%s", (seed["admin_id"],))
    assert send(admin, IMPORT, payload, key).status_code == 403


def test_existing_and_within_file_duplicates_reject_whole_batch_with_a_saved_row_number(admin, seed, db):
    db.execute("UPDATE jobs SET active=false, job_number='U-8' WHERE id=%s", (seed["job_id"],))
    first = HEADER + "West Stairs,U-9,Private Road\n"
    for duplicate in ("Bridge House,,", "East Stairs,u-9,", "East Stairs,u-8,"):
        payload, key = {"csv": first + duplicate}, uuid4()
        rejected = send(admin, IMPORT, payload, key)
        assert rejected.status_code == 409 and rejected.json["error"] == "name_taken"
        assert "row 3" in rejected.json["message"] and "Stairs" not in rejected.text
    assert db.execute("SELECT name, active FROM jobs").fetchall() == [{"name": "Bridge House", "active": False}]
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()
    receipts = db.execute("SELECT response FROM action_receipts").fetchall()
    assert len(receipts) == 3 and "Private Road" not in str(receipts)
    db.execute("UPDATE jobs SET job_number=NULL WHERE id=%s", (seed["job_id"],))
    replay = send(admin, IMPORT, payload, key)
    assert replay.data == rejected.data and replay.headers["Idempotency-Replayed"] == "true"
    assert send(admin, "/api/actions/reconcile", {}, key).json == {"state": "rejected"}
    assert send(admin, IMPORT, payload).status_code == 201


def test_late_audit_failure_rolls_back_all_jobs_and_allows_original_retry(admin, db, monkeypatch):
    audit = management.audit

    def fail_second(conn, actor, action, entity_type, entity_id, *, after):
        if after["name"] == "North Yard":
            raise psycopg.OperationalError()
        audit(conn, actor, action, entity_type, entity_id, after=after)

    payload, key = {"csv": FILE}, uuid4()
    with monkeypatch.context() as patch:
        patch.setattr(management, "audit", fail_second)
        assert send(admin, IMPORT, payload, key).status_code == 503
    assert db.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 1
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert send(admin, IMPORT, payload, key).status_code == 201


def test_concurrent_imports_in_opposite_orders_commit_only_one_batch(app, admin, db, seed):
    db.execute("UPDATE users SET role='admin' WHERE id=%s", (seed["worker2_id"],))
    other = app.test_client()
    login(other, "worker2")
    rows = ["West Wing,,\n", "East Wing,,\n"]
    gate = Barrier(2)

    def upload(client, lines):
        gate.wait(timeout=5)
        return send(client, IMPORT, {"csv": HEADER + "".join(lines)}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(upload, (admin, other), (rows, rows[::-1]))) == [201, 409]
    assert db.execute("SELECT count(*) AS n FROM jobs").fetchone()["n"] == 3
    assert db.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 2
