"""Attendance groups matching entries by worker and local start day."""

import csv
from io import StringIO

import pytest
from conftest import login

from orenclocks.repositories import management as repo
from orenclocks.services import management

REGISTER = "/api/management/attendance"
CSV = "/api/reports/attendance.csv"
PERIOD = "?start=2024-11-02&end=2024-11-04"


def client_for(app, username):
    client = app.test_client()
    login(client, username)
    return client


@pytest.fixture
def record(db, seed):
    def add(start, end, *, worker="worker_id", phase="phase_id", job=None, void=False):
        db.execute(
            """INSERT INTO time_entries(org_id,worker_id,job_id,phase_id,started_at,ended_at,voided_at)
               VALUES (%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() END)""",
            (seed["org_id"], seed[worker], job or seed["job_id"], seed[phase], start, end, void),
        )
    return add


def test_local_days_keep_overnights_whole_and_exclude_breaks_voids_and_absences(app, db, seed, record):
    manager = client_for(app, "manager")
    record("2024-11-02 03:00Z", "2024-11-02 05:00Z")  # Started before the period.
    record("2024-11-03 03:00Z", "2024-11-03 04:30Z")  # 11 p.m. on Nov 2 in New York.
    record("2024-11-03 04:00Z", "2024-11-03 12:00Z", void=True)
    record("2024-11-03 05:30Z", "2024-11-03 06:30Z")  # Both endpoints read 1:30 a.m.
    record("2024-11-03 07:00Z", "2024-11-03 08:30Z", phase="phase2_id")
    record("2024-11-04 05:00Z", "2024-11-04 06:00Z")  # Exclusive midnight.
    db.execute("UPDATE users SET active=false WHERE id=%s", (seed["worker_id"],))
    result = manager.get(REGISTER + PERIOD).json
    assert (result["start"], result["end"], result["timezone"]) == (
        "2024-11-02", "2024-11-04", "America/New_York"
    )
    sunday, saturday = result["rows"]
    assert sunday == {
        "worker_id": seed["worker_id"], "worker_name": "Worker", "day": "2024-11-03",
        "first_in": "2024-11-03T05:30:00+00:00", "last_out": "2024-11-03T08:30:00+00:00",
        "entry_count": 2, "open_count": 0, "total_hours": 2.5,
    }
    assert saturday["day"] == "2024-11-02" and saturday["total_hours"] == 1.5
    assert saturday["last_out"] == "2024-11-03T04:30:00+00:00"
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()
    assert not db.execute("SELECT 1 FROM action_receipts").fetchone()


def test_open_days_have_no_final_departure_and_same_names_stay_separate(app, db, seed, record):
    admin = client_for(app, "admin")
    db.execute("UPDATE users SET display_name='Rowan' WHERE role='worker'")
    record("2024-11-03 04:00Z", "2024-11-03 04:01Z")
    record("2024-11-03 04:01Z", "2024-11-03 04:02Z", phase="phase2_id")
    record("2024-11-03 04:02Z", None)
    record("2024-11-03 04:10Z", None, worker="worker2_id")
    record("2024-11-03 04:30Z", None, worker="admin_id")
    rows = admin.get(REGISTER + PERIOD).json["rows"]
    assert [r["worker_id"] for r in rows] == [seed["admin_id"], seed["worker_id"], seed["worker2_id"]]
    assert all(r["last_out"] is None and r["open_count"] == 1 for r in rows)
    assert [r["entry_count"] for r in rows] == [1, 3, 1]
    assert [r["total_hours"] for r in rows] == [0, 0.0333, 0]
    response = admin.get(CSV + PERIOD)
    records = list(csv.DictReader(StringIO(response.get_data(as_text=True))))
    assert len(records) == 3 and all(r["Last out"] == "" and r["Open"] == "1" for r in records)


def test_csv_and_json_apply_all_filters_before_grouping_archived_work(app, db, seed, record):
    client = client_for(app, "manager")
    org, job, phase, worker = (seed[key] for key in ("org_id", "job_id", "phase_id", "worker_id"))
    other = db.execute("INSERT INTO jobs(org_id,name) VALUES (%s,'Pine Hill') RETURNING id", (org,)).fetchone()
    db.execute("INSERT INTO job_phases(org_id,job_id,phase_id) VALUES (%s,%s,%s)", (org, other["id"], phase))
    record("2024-11-03 04:00Z", "2024-11-03 05:00Z", job=other["id"])
    record("2024-11-03 05:30Z", "2024-11-03 06:30Z")
    record("2024-11-03 07:00Z", None, phase="phase2_id")
    record("2024-11-03 08:00Z", None, worker="worker2_id")
    db.execute("UPDATE jobs SET active=false WHERE id=%s", (job,))
    db.execute("UPDATE phases SET active=false WHERE id=%s", (phase,))
    db.execute("UPDATE users SET display_name='@Rowan, Jo' WHERE id=%s", (worker,))
    query = PERIOD + f"&worker_id={worker}&job_id={job}&phase_id={phase}"
    (day,) = client.get(REGISTER + query).json["rows"]
    assert day["entry_count"] == day["total_hours"] == 1 and day["open_count"] == 0
    response = client.get(CSV + query)
    assert response.mimetype == "text/csv" and response.headers["Cache-Control"] == "no-store"
    assert f"attendance-worker-{worker}-job-{job}-phase-{phase}" in response.headers["Content-Disposition"]
    (row,) = csv.DictReader(StringIO(response.get_data(as_text=True)))
    assert row["Day"] == day["day"] and row["Worker"] == "'@Rowan, Jo"
    assert row["Worker ID"] == row["Worker filter ID"] == str(worker)
    assert (row["Job filter ID"], row["Phase filter ID"]) == (str(job), str(phase))
    assert row["First in"] == "2024-11-03T01:30:00-04:00"
    assert row["Last out"] == "2024-11-03T01:30:00-05:00"
    assert row["Time zone"] == "America/New_York" and float(row["Hours"]) == 1


def test_attendance_checks_authority_filters_and_row_bound_before_export(app, db, seed, record, monkeypatch):
    worker, manager = client_for(app, "worker"), client_for(app, "manager")
    record("2024-11-02 04:00Z", "2024-11-02 05:00Z")
    record("2024-11-03 04:00Z", None)
    monkeypatch.setattr(management, "REPORT_ROW_LIMIT", 1)
    for path in (REGISTER, CSV):
        assert worker.get(path + PERIOD).status_code == 403
        assert manager.get(path + PERIOD + "&before=3").status_code == 400
        assert manager.get(path + PERIOD + "&job_id=1&job_id=1").status_code == 400
        assert manager.get(path + PERIOD + "&phase_id=99999").status_code == 404
        assert manager.get(path + "?start=2022-01-01&end=2024-01-01").status_code == 400
        assert manager.get(path + "?start=2024-11-02&end=2024-11-03").status_code == 200
        error = manager.get(path + PERIOD)
        assert error.status_code == 400 and error.json["error"] == "report_too_large"
        assert "Content-Disposition" not in error.headers
    begin = repo.begin_review

    def reset_before_snapshot(conn, actor):
        db.execute("UPDATE users SET must_change_password=true WHERE id=%s", (seed["manager_id"],))
        return begin(conn, actor)

    monkeypatch.setattr(repo, "begin_review", reset_before_snapshot)
    assert manager.get(CSV + PERIOD).status_code == 403
