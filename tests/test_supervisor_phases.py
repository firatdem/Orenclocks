from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from conftest import login, send

OPTIONS = "/api/management/phase-options"
ADD = "/api/management/job-phases"


def test_additive_phase_access_does_not_grant_setup(app, seed):
    worker, supervisor = app.test_client(), app.test_client()
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    assert worker.get(OPTIONS).status_code == 401
    login(worker)
    login(supervisor, "manager")
    assert worker.get(OPTIONS).status_code == 403
    assert send(worker, ADD, pair).status_code == 403
    for kind in ("jobs", "phases"):
        path = "/api/admin/" + kind
        assert supervisor.get(path).status_code == 403
        assert send(supervisor, path, {"name": "Paint"}).status_code == 403
        assert send(supervisor, path + "/1", {"active": False}, method="PATCH").status_code == 403
    assert (
        send(supervisor, "/api/admin/job-phases", {**pair, "active": False}, method="PUT").status_code == 403
    )
    for extra in (
        {},
        {"name": " "},
        {**pair, "name": "Paint"},
        {**pair, "active": False},
        {**pair, "org_id": 1},
    ):
        assert send(supervisor, ADD, {"job_id": seed["job_id"], **extra}).status_code == 400


def test_new_phase_and_first_assignment_share_an_audited_receipt(app, seed, db):
    admin, supervisor = app.test_client(), app.test_client()
    login(admin, "admin")
    login(supervisor, "manager")
    job = send(admin, "/api/admin/jobs", {"name": "Harbor Annex"}).json
    job_id = job["id"]
    assert {"id": job_id, "name": "Harbor Annex"} in supervisor.get(OPTIONS).json["jobs"]
    payload = {"job_id": job_id, "name": "  Paint  "}
    key = uuid4()
    first = send(supervisor, ADD, payload, key)
    assert first.status_code == 201
    phase_id = first.json["phase_id"]
    pair = {"job_id": job_id, "phase_id": phase_id}
    assert first.json == {**pair, "active": True}
    replay = send(supervisor, ADD, payload, key)
    assert replay.status_code == 201 and replay.data == first.data
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert send(supervisor, ADD, pair, key).json["error"] == "key_mismatch"
    assert send(supervisor, ADD, payload).json["error"] == "name_taken"
    options = supervisor.get(OPTIONS).json
    assert {"id": phase_id, "name": "Paint"} in options["phases"]
    assert pair in options["job_phases"]
    events = db.execute(
        "SELECT action FROM audit_events WHERE org_id=%s AND actor_id=%s ORDER BY id",
        (seed["org_id"], seed["manager_id"]),
    ).fetchall()
    assert [event["action"] for event in events] == ["phases.create", "job_phase.set"]
    send(admin, f"/api/admin/users/{seed['manager_id']}", {"role": "worker"}, method="PATCH")
    login(supervisor, "manager")
    assert send(supervisor, ADD, payload, key).status_code == 403


def test_removed_link_can_be_restored_but_a_rejected_key_cannot_restore_it(app, seed):
    admin, supervisor = app.test_client(), app.test_client()
    login(admin, "admin")
    login(supervisor, "manager")
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    key = uuid4()
    first = send(supervisor, ADD, pair, key)
    assert first.status_code == 409 and first.json["error"] == "already_assigned"
    assert send(admin, "/api/admin/job-phases", {**pair, "active": False}, method="PUT").status_code == 200
    retry = send(supervisor, ADD, pair, key)
    assert retry.data == first.data and retry.headers["Idempotency-Replayed"] == "true"
    assert pair not in supervisor.get(OPTIONS).json["job_phases"]
    assert send(supervisor, ADD, pair).status_code == 201
    assert pair in supervisor.get(OPTIONS).json["job_phases"]


def test_missing_and_archived_choices_are_rechecked_on_submit(app, seed):
    admin, supervisor = app.test_client(), app.test_client()
    login(admin, "admin")
    login(supervisor, "manager")
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    for field, kind in (("phase_id", "phases"), ("job_id", "jobs")):
        assert send(supervisor, ADD, {**pair, field: 99999}).status_code == 404
        path = f"/api/admin/{kind}/{pair[field]}"
        assert send(admin, path, {"active": False}, method="PATCH").status_code == 200
        choices = supervisor.get(OPTIONS).json
        assert all(item["id"] != pair[field] for item in choices[kind])
        assert pair not in choices["job_phases"]
        assert send(supervisor, ADD, pair).json["error"] == "inactive_pair"
    assert send(supervisor, ADD, {"job_id": pair["job_id"], "name": "Paint"}).status_code == 409
    assert all(p["name"] != "Paint" for p in admin.get(OPTIONS).json["phases"])


def test_concurrent_first_assignment_only_writes_one_link(app, seed, db):
    admin, supervisor = app.test_client(), app.test_client()
    login(admin, "admin")
    login(supervisor, "manager")
    phase = send(admin, "/api/admin/phases", {"name": "Paint"}).json
    pair = {"job_id": seed["job_id"], "phase_id": phase["id"]}
    gate = Barrier(2)

    def attach(client):
        gate.wait(timeout=5)
        return send(client, ADD, pair).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(attach, [admin, supervisor])) == [201, 409]
    assert (
        db.execute("SELECT count(*) FROM audit_events WHERE action='job_phase.set'").fetchone()["count"] == 1
    )


def test_link_audit_failure_rolls_back_new_phase_and_receipt(app, seed, db):
    supervisor = app.test_client()
    login(supervisor, "manager")
    key = uuid4()
    data = {"job_id": seed["job_id"], "name": "Paint"}
    db.execute("""CREATE FUNCTION fail_link_audit() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'test failure'; END $$""")
    db.execute("""CREATE TRIGGER fail_link_audit BEFORE INSERT ON audit_events
        FOR EACH ROW WHEN (NEW.action='job_phase.set') EXECUTE FUNCTION fail_link_audit()""")
    try:
        assert send(supervisor, ADD, data, key).status_code == 503
        assert db.execute("SELECT id FROM phases WHERE name='Paint'").fetchone() is None
        assert db.execute("SELECT id FROM audit_events WHERE action='phases.create'").fetchone() is None
        assert db.execute("SELECT 1 FROM action_receipts WHERE action_key=%s", (key,)).fetchone() is None
    finally:
        db.execute("DROP TRIGGER fail_link_audit ON audit_events")
        db.execute("DROP FUNCTION fail_link_audit()")
    assert send(supervisor, ADD, data, key).status_code == 201
