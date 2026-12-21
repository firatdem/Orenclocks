"""Job setup changes use the same receipts, scoped locks and history as single assignments."""

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from conftest import login, send

from orenclocks.repositories import management as catalog


@pytest.fixture
def admin(app, seed):
    client = app.test_client()
    login(client, "admin")
    return client


def _replace(client, job, expected, desired, key=None):
    data = {"expected_phase_ids": expected, "phase_ids": desired}
    return send(client, f"/api/admin/jobs/{job}/phases", data, key, "PUT")


def _links(db, job):
    return {
        row["phase_id"]: row["active"]
        for row in db.execute("SELECT phase_id, active FROM job_phases WHERE job_id=%s", (job,))
    }


@pytest.mark.parametrize(
    "kind, field, target", [("jobs", "job_number", "job_id"), ("phases", "code", "phase_id")]
)
def test_catalog_identifiers_stay_unique_through_archive_edit_and_clear(admin, seed, db, kind, field, target):
    path = "/api/admin/" + kind
    created = send(admin, path, {"name": "Courtyard", field: "  N-14  "})
    assert created.status_code == 201 and created.json[field] == "N-14"
    source = f"{path}/{created.json['id']}"
    assert send(admin, source, {"active": False}, method="PATCH").json[field] == "N-14"
    assert send(admin, path, {"name": "Ramp", field: "n-14"}).status_code == 409

    other, key = f"{path}/{seed[target]}", uuid4()
    change = {field: "n-14"}
    conflict = send(admin, other, change, key, "PATCH")
    assert conflict.status_code == 409 and conflict.json["error"] == "name_taken"
    assert send(admin, source, {field: "N-15"}, method="PATCH").json[field] == "N-15"
    history = admin.get("/api/management/audit?kind=setup&start=2000-01-01&end=2100-01-01")
    edit = history.json["events"][0]
    assert edit["before"][field] == "N-14" and edit["after"][field] == "N-15"
    replay = send(admin, other, change, key, "PATCH")
    assert replay.data == conflict.data and replay.headers["Idempotency-Replayed"] == "true"
    assert send(admin, other, change, method="PATCH").json[field] == "n-14"

    org, item = seed["org_id"], seed[target]
    assert catalog.catalog(db, org + 1, kind, details=True) == []
    assert catalog.lock_item(db, org + 1, kind, item) is None
    current = catalog.lock_item(db, org, kind, item)
    assert catalog.update_item(db, org + 1, kind, item, {**current, field: "X"}) is None
    assert current in admin.get(path).json[kind]
    assert send(admin, other, {field: "  "}, method="PATCH").json[field] is None
    assert send(admin, source, {field: None}, method="PATCH").json[field] is None


def test_site_address_is_admin_directory_only(app, admin, db):
    jobs = "/api/admin/jobs"
    original, revised = "22 Spruce Walk", "31 Stone Crescent"
    created = send(admin, jobs, {"name": "West Garden", "site_address": original, "job_number": "W-12"})
    assert created.status_code == 201 and original not in created.text
    job = created.json["id"]
    path = f"{jobs}/{job}"

    def directory_row():
        return next(row for row in admin.get(jobs).json["jobs"] if row["id"] == job)

    assert directory_row()["site_address"] == original
    update = send(admin, path, {"site_address": f"  {revised}  "}, method="PATCH")
    assert update.status_code == 200 and revised not in update.text
    row = directory_row()
    assert row["site_address"] == revised and row["job_number"] == "W-12"
    supervisor = app.test_client()
    login(supervisor, "manager")
    assert supervisor.get(jobs).status_code == 403
    options = supervisor.get("/api/management/phase-options")
    assert "West Garden" in options.text and revised not in options.text
    assert send(admin, path, {"site_address": None}, method="PATCH").status_code == 200
    assert directory_row()["site_address"] is None
    feed = admin.get("/api/management/audit?kind=setup&start=2000-01-01&end=2100-01-01")
    assert len(feed.json["events"]) == 3
    assert all(event["after"]["address_changed"] for event in feed.json["events"][:2])
    receipts = db.execute("SELECT response FROM action_receipts").fetchall()
    events = db.execute("SELECT before_data, after_data FROM audit_events").fetchall()
    for record in (feed.text, str(receipts), str(events)):
        assert original not in record and revised not in record


def test_metadata_validation_precedes_receipt_claim(admin, seed, db):
    for kind, target, field, limit in (
        ("jobs", "job_id", "job_number", 40),
        ("jobs", "job_id", "site_address", 250),
        ("phases", "phase_id", "code", 40),
    ):
        path = "/api/admin/" + kind
        item = f"{path}/{seed[target]}"
        for value in (False, 17, "x" * (limit + 1), "a\nb", "a\x00b"):
            assert send(admin, path, {"name": "Porch", field: value}).status_code == 400
            assert send(admin, item, {field: value}, method="PATCH").status_code == 400
        injected = {field: "Valid", "org_id": seed["org_id"] + 1}
        assert send(admin, item, injected, method="PATCH").status_code == 400
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()


def test_batch_changes_only_visible_links_and_audits_differences(admin, seed, db):
    job, first, archived = seed["job_id"], seed["phase_id"], seed["phase2_id"]
    db.execute("UPDATE phases SET active=false WHERE id=%s", (archived,))
    extra = send(admin, "/api/admin/phases", {"name": "Painting"}).json["id"]
    key = uuid4()
    result = _replace(admin, job, [first], [extra], key)
    assert result.status_code == 200
    assert result.json == {"job": {"id": job, "active": True, "name": "Bridge House"}, "phase_ids": [extra]}
    assert _links(db, job) == {first: False, archived: True, extra: True}
    assert _replace(admin, job, [extra], [extra]).status_code == 200
    before, added = db.execute(
        "SELECT before_data, after_data FROM audit_events WHERE action='job_phase.set' ORDER BY id"
    ).fetchall()
    assert before["before_data"] == {"job_id": job, "phase_id": first, "active": True}
    assert before["after_data"] == {**before["before_data"], "active": False}
    assert added["before_data"] is None
    assert added["after_data"] == {"job_id": job, "phase_id": extra, "active": True}
    assert _replace(admin, job, [extra], [extra, first]).json["phase_ids"] == [first, extra]
    replay = _replace(admin, job, [first], [extra], key)
    assert replay.data == result.data and replay.headers["Idempotency-Replayed"] == "true"
    assert _links(db, job)[first] is True
    assert _replace(admin, job, [first], [], key).json["error"] == "key_mismatch"
    assert _replace(admin, job + 1, [first], [extra], key).json["error"] == "key_mismatch"
    assert send(admin, "/api/actions/reconcile", {}, key).json == {"state": "applied"}


def test_supervisor_addition_survives_a_stale_setup_form_and_retry(app, admin, seed, db):
    job, initial = seed["job_id"], [seed["phase_id"], seed["phase2_id"]]
    supervisor = app.test_client()
    login(supervisor, "manager")
    added = send(supervisor, "/api/management/job-phases", {"job_id": job, "name": "Inspection"})
    assert added.status_code == 201
    key = uuid4()
    conflict = _replace(admin, job, initial, [], key)
    assert conflict.status_code == 409 and conflict.json["error"] == "stale_job_phases"
    assert _links(db, job) == dict.fromkeys([*initial, added.json["phase_id"]], True)
    removed = send(admin, "/api/admin/job-phases", {**added.json, "active": False}, method="PUT")
    assert removed.status_code == 200
    retry = _replace(admin, job, initial, [], key)
    assert retry.data == conflict.data and retry.headers["Idempotency-Replayed"] == "true"
    assert send(admin, "/api/actions/reconcile", {}, key).json == {"state": "rejected"}
    assert _replace(admin, job, initial, []).json["phase_ids"] == []
    assert not any(_links(db, job).values())


def test_concurrent_administrators_cannot_overwrite_each_other(app, admin, seed, db):
    db.execute("UPDATE users SET role='admin' WHERE id=%s", (seed["worker2_id"],))
    other = app.test_client()
    login(other, "worker2")
    job, initial = seed["job_id"], [seed["phase_id"], seed["phase2_id"]]
    gate = Barrier(2)

    def edit(client, phase):
        gate.wait(timeout=5)
        return _replace(client, job, initial, [phase])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(edit, [admin, other], initial), key=lambda r: r.status_code)
    saved, rejected = results
    assert saved.status_code == 200 and rejected.json["error"] == "stale_job_phases"
    assert [p for p, enabled in _links(db, job).items() if enabled] == saved.json["phase_ids"]
    assert db.execute("SELECT count(*) AS n FROM audit_events").fetchone()["n"] == 1


def test_punch_waiting_for_job_editor_sees_committed_selection(app, seed, db):
    worker = app.test_client()
    login(worker)
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.transaction():
            db.execute("SELECT id FROM jobs WHERE id=%s FOR UPDATE", (pair["job_id"],))
            punch = pool.submit(send, worker, "/api/clock-in", pair)
            deadline = time.monotonic() + 3
            while not db.execute("""
                SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                AND pg_backend_pid()=ANY(pg_blocking_pids(pid))""").fetchone():
                assert time.monotonic() < deadline
                db.execute("SELECT pg_stat_clear_snapshot()")
                time.sleep(0.025)
            # The blocked punch must not already hold a conflicting lock on this link.
            db.execute(
                "UPDATE job_phases SET active=false WHERE job_id=%(job_id)s AND phase_id=%(phase_id)s", pair
            )
        assert punch.result(timeout=6).json["error"] == "inactive_pair"
    assert not db.execute("SELECT 1 FROM time_entries").fetchone()


def test_duplicate_copies_only_enabled_active_phases_and_never_time(admin, seed, db):
    source, first, disabled = seed["job_id"], seed["phase_id"], seed["phase2_id"]
    db.execute(
        "UPDATE jobs SET active=false, job_number='A-10', site_address='10 Reed Way' WHERE id=%s", (source,)
    )
    db.execute("UPDATE job_phases SET active=false WHERE phase_id=%s", (disabled,))
    db.execute("""INSERT INTO phases(org_id,name,active) VALUES (%s,'Tiling',false)""", (seed["org_id"],))
    db.execute("INSERT INTO job_phases SELECT org_id,%s,id,true FROM phases WHERE NOT active", (source,))
    db.execute(
        """INSERT INTO time_entries (org_id,worker_id,job_id,phase_id,started_at)
           VALUES (%(org_id)s,%(worker_id)s,%(job_id)s,%(phase_id)s,now())""",
        seed,
    )
    path = f"/api/admin/jobs/{source}/duplicate"
    payload, key = {"name": "  Studio Annex  "}, uuid4()
    result = send(admin, path, payload, key)
    assert result.status_code == 201
    job = result.json["job"]["id"]
    assert job != source
    assert result.json == {"job": {"id": job, "name": "Studio Annex", "active": True}, "phase_ids": [first]}
    assert db.execute("SELECT job_number, site_address FROM jobs WHERE id=%s", (job,)).fetchone() == {
        "job_number": None, "site_address": None
    }
    assert _links(db, job) == {first: True}
    assert db.execute("SELECT job_id FROM time_entries").fetchall() == [{"job_id": source}]
    assert [r["action"] for r in db.execute("SELECT action FROM audit_events ORDER BY id")] == [
        "jobs.create", "job_phase.set"
    ]
    assert send(admin, path, payload).json["error"] == "name_taken"
    blocked_key = uuid4()
    blocked = _replace(admin, source, [first], [], blocked_key)
    assert blocked.status_code == 409 and blocked.json["error"] == "inactive_pair"
    pair = {"job_id": source, "phase_id": first, "active": False}
    assert send(admin, "/api/admin/job-phases", pair, method="PUT").json["error"] == "inactive_pair"
    assert _links(db, source)[first] is True
    restored = send(admin, f"/api/admin/jobs/{source}", {"active": True}, method="PATCH")
    assert restored.status_code == 200
    assert _replace(admin, source, [first], [], blocked_key).data == blocked.data
    assert _replace(admin, source, [first], []).status_code == 200
    replay = send(admin, path, payload, key)
    assert replay.data == result.data and replay.headers["Idempotency-Replayed"] == "true"
    empty = {"name": "Garden Shed"}
    assert send(admin, path, empty, key).json["error"] == "key_mismatch"
    assert send(admin, f"/api/admin/jobs/{job}/duplicate", payload, key).json["error"] == "key_mismatch"
    copy = send(admin, path, empty)
    assert copy.status_code == 201 and copy.json["phase_ids"] == []
    assert _links(db, copy.json["job"]["id"]) == {}


def test_duplicate_accepts_new_metadata_without_including_it_in_receipts(admin, seed, db):
    job = seed["job_id"]
    path = f"/api/admin/jobs/{job}/duplicate"
    metadata = {"job_number": "A-14", "site_address": "14 Reed Way"}
    payload = {"name": "Garden Room", **metadata}
    key = uuid4()
    assert send(admin, path, {**payload, "job_number": "x" * 41}, key).status_code == 400
    assert send(admin, path, {**payload, "site_address": "x" * 251}, key).status_code == 400
    result = send(admin, path, payload, key)
    assert result.status_code == 201
    new_id = result.json["job"]["id"]
    saved = db.execute("SELECT job_number, site_address FROM jobs WHERE id=%s", (new_id,)).fetchone()
    assert saved == metadata
    assert send(admin, path, {**payload, "job_number": "A-15"}, key).json["error"] == "key_mismatch"
    assert send(admin, path, {"name": "Yard", "job_number": "a-14"}).status_code == 409
    current = result.json["phase_ids"]
    assert _replace(admin, new_id, current, []).status_code == 200
    for row in db.execute("SELECT response FROM action_receipts"):
        assert metadata["site_address"] not in str(row)


def test_invalid_or_archived_phase_and_unknown_job_cannot_change_any_links(admin, seed, db):
    job, first, second = seed["job_id"], seed["phase_id"], seed["phase2_id"]
    path = f"/api/admin/jobs/{job}"
    assert send(admin, path + "/phases", {"phase_ids": []}, method="PUT").status_code == 400
    for bad in (None, {}, "1", [first, first]):
        assert _replace(admin, job, [], bad).status_code == 400
        assert _replace(admin, job, bad, []).status_code == 400
    for bad in (True, 0, -1, 2**63, "1", []):
        assert _replace(admin, job, [first, second], [bad]).status_code == 422
    assert _replace(admin, job, [first, second], [99999]).status_code == 404
    assert _replace(admin, 99999, [], []).status_code == 404
    assert send(admin, "/api/admin/jobs/99999/duplicate", {"name": "Annex"}).status_code == 404
    for invalid in ({"name": " "}, {"name": "Annex", "org_id": seed["org_id"]}):
        assert send(admin, path + "/duplicate", invalid).status_code == 400
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    db.execute("UPDATE phases SET active=false WHERE id=%s", (second,))
    assert _replace(admin, job, [first, second], []).json["error"] == "stale_job_phases"
    assert _replace(admin, job, [first], [second]).json["error"] == "inactive_pair"
    assert _links(db, job) == {first: True, second: True}
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()


def test_only_administrators_can_apply_or_replay_job_changes(app, admin, seed, db):
    path = f"/api/admin/jobs/{seed['job_id']}"
    phases = {"expected_phase_ids": [seed["phase_id"], seed["phase2_id"]], "phase_ids": []}
    actions = [
        (path + "/phases", phases, uuid4(), "PUT"),
        (path + "/duplicate", {"name": "Greenhouse"}, uuid4(), "POST"),
    ]
    for role in ("worker", "manager"):
        client = app.test_client()
        login(client, role)
        for action in actions:
            assert send(client, *action).status_code == 403
    for action in actions:
        assert send(admin, *action).status_code in (200, 201)
    db.execute("UPDATE users SET role='manager' WHERE id=%s", (seed["admin_id"],))
    for action in actions:
        assert send(admin, *action).status_code == 403


def test_failure_on_second_link_audit_rolls_back_entire_action(admin, seed, db):
    job, initial = seed["job_id"], [seed["phase_id"], seed["phase2_id"]]
    replace_key, copy_key = uuid4(), uuid4()
    path, data = f"/api/admin/jobs/{job}/duplicate", {"name": "East Wing"}
    db.execute("""CREATE FUNCTION fail_second_link() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF EXISTS (SELECT 1 FROM audit_events WHERE action='job_phase.set') THEN
            RAISE EXCEPTION 'test failure';
          END IF;
          RETURN NEW;
        END $$""")
    db.execute("""CREATE TRIGGER fail_second_link BEFORE INSERT ON audit_events
        FOR EACH ROW WHEN (NEW.action='job_phase.set') EXECUTE FUNCTION fail_second_link()""")
    try:
        assert _replace(admin, job, initial, [], replace_key).status_code == 503
        assert send(admin, path, data, copy_key).status_code == 503
        assert _links(db, job) == dict.fromkeys(initial, True)
        assert db.execute("SELECT id FROM jobs").fetchall() == [{"id": job}]
        assert not db.execute("SELECT 1 FROM audit_events").fetchone()
        assert not db.execute("SELECT 1 FROM action_receipts").fetchone()
    finally:
        db.execute("DROP TRIGGER fail_second_link ON audit_events")
        db.execute("DROP FUNCTION fail_second_link()")
    assert send(admin, path, data, copy_key).status_code == 201
    assert _replace(admin, job, initial, [], replace_key).status_code == 200
