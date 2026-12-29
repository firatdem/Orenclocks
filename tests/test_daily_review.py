"""Daily review and estimated ends annotate reports without changing recorded time."""

import csv
from io import StringIO

import pytest
from conftest import login

DAY = "?start=2025-01-15&end=2025-01-16"
ATTENDANCE = "/api/management/attendance"
CSV = "/api/reports/attendance.csv"


@pytest.fixture
def manager(app, db, seed):
    db.execute("UPDATE jobs SET review_after_8h=true WHERE id=%s", (seed["job_id"],))
    client = app.test_client()
    login(client, "manager")
    return client


@pytest.fixture
def shift(db, seed):
    def add(start, end, *, phase="phase_id", job=None, worker="worker_id", void=False, estimated=False):
        db.execute(
            """INSERT INTO time_entries(
                   org_id, worker_id, job_id, phase_id, started_at, ended_at,
                   voided_at, auto_close_at, estimated_end
               ) VALUES (%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() END,%s,%s)""",
            (seed["org_id"], seed[worker], job or seed["job_id"], seed[phase], start, end,
             void, end if estimated else None, estimated),
        )
    return add


def download(client, path):
    response = client.get(path)
    assert response.status_code == 200 and response.mimetype == "text/csv"
    return list(csv.DictReader(StringIO(response.get_data(as_text=True))))


def hours(row):
    return row["total_hours"], row["standard_hours"], row["review_hours"], row["approved_hours"]


def approve(db, seed, zone="America/New_York"):
    db.execute(
        """INSERT INTO overtime_approvals(
               org_id, worker_id, job_id, work_day, timezone, entry_ids, approved_by, approved_at
           )
           SELECT org_id, worker_id, job_id, DATE '2025-01-15', %s, array_agg(id ORDER BY id), %s, now()
           FROM time_entries
           WHERE org_id=%s AND worker_id=%s AND job_id=%s AND voided_at IS NULL AND ended_at IS NOT NULL
             AND (started_at AT TIME ZONE %s)::date = DATE '2025-01-15'
           GROUP BY org_id, worker_id, job_id""",
        (zone, seed["manager_id"], seed["org_id"], seed["worker_id"], seed["job_id"], zone),
    )


def test_phase_filters_keep_the_time_already_used_on_the_job(manager, db, seed, shift):
    shift("2025-01-15 10:00Z", "2025-01-15 12:00Z", void=True)
    shift("2025-01-15 12:00Z", "2025-01-15 18:00Z")
    shift("2025-01-15 19:00Z", "2025-01-15 22:00Z", phase="phase2_id")
    shift("2025-01-15 22:00Z", "2025-01-15 23:00Z")
    shift("2025-01-15 23:00Z", None)
    db.execute("UPDATE jobs SET active=false WHERE id=%s", (seed["job_id"],))
    for suffix, expected in (
        ("", (10, 8, 2, 0)),
        (f"&phase_id={seed['phase_id']}", (7, 6, 1, 0)),
        (f"&job_id={seed['job_id']}&phase_id={seed['phase2_id']}", (3, 2, 1, 0)),
    ):
        (day,) = manager.get(ATTENDANCE + DAY + suffix).json["rows"]
        assert hours(day) == expected
        (row,) = download(manager, CSV + DAY + suffix)
        keys = ("Hours", "Standard hours", "Hours to review", "Approved OT hours")
        assert tuple(float(row[key]) for key in keys) == expected
        assert "Estimated ends" not in row
    summary = manager.get("/api/reports" + DAY).json["summary"]
    assert summary["total_hours"] == 10 and summary["open_count"] == 1
    assert not db.execute("SELECT 1 FROM audit_events").fetchone()


def test_mixed_jobs_use_current_rules_and_reset_for_each_job_and_worker(manager, db, seed, shift):
    org = seed["org_id"]
    other = db.execute(
        "INSERT INTO jobs(org_id,name) VALUES (%s,'Meadow Park') RETURNING id", (org,)
    ).fetchone()["id"]
    db.execute(
        "INSERT INTO job_phases(org_id,job_id,phase_id) VALUES (%s,%s,%s)", (org, other, seed["phase_id"])
    )
    shift("2025-01-15 05:00Z", "2025-01-15 15:00Z")
    shift("2025-01-15 15:00Z", "2025-01-16 00:00Z", job=other)
    shift("2025-01-16 00:00Z", "2025-01-16 01:00Z", job=other, worker="worker2_id")
    mixed, ordinary = manager.get(ATTENDANCE + DAY).json["rows"]
    assert hours(mixed) == (19, 17, 2, 0)
    assert not {"standard_hours", "review_hours", "approved_hours"}.intersection(ordinary)
    first, second = download(manager, CSV + DAY)
    assert float(first["Standard hours"]) == 17 and float(first["Hours to review"]) == 2
    assert second["Standard hours"] == second["Hours to review"] == second["Approved OT hours"] == ""
    assert "Standard hours" not in download(manager, CSV + DAY + f"&job_id={other}")[0]

    db.execute("UPDATE jobs SET review_after_8h=true WHERE id=%s", (other,))
    first, second = manager.get(ATTENDANCE + DAY).json["rows"]
    assert hours(first) == (19, 16, 3, 0) and hours(second) == (1, 1, 0, 0)
    approve(db, seed)
    assert hours(manager.get(ATTENDANCE + DAY).json["rows"][0]) == (19, 16, 1, 2)
    query = DAY + f"&job_id={other}&worker_id={seed['worker_id']}"
    assert hours(manager.get(ATTENDANCE + query).json["rows"][0]) == (9, 8, 1, 0)


def test_approval_is_scoped_and_phase_filters_keep_the_same_allocation(manager, db, seed, shift):
    shift("2025-01-15 12:00Z", "2025-01-15 18:00Z")
    shift("2025-01-15 18:00Z", "2025-01-15 21:00Z", phase="phase2_id")
    shift("2025-01-15 21:00Z", "2025-01-15 22:00Z")
    shift("2025-01-15 12:00Z", "2025-01-15 21:00Z", worker="worker2_id")
    shift("2025-01-16 12:00Z", "2025-01-16 21:00Z")
    approve(db, seed, zone="UTC")
    assert hours(manager.get(ATTENDANCE + DAY).json["rows"][0]) == (10, 8, 2, 0)
    approve(db, seed)
    query = "?start=2025-01-15&end=2025-01-17"
    next_day, approved, other = manager.get(ATTENDANCE + query).json["rows"]
    assert hours(approved) == (10, 8, 0, 2)
    assert hours(next_day) == hours(other) == (9, 8, 1, 0)
    finishing = DAY + f"&phase_id={seed['phase2_id']}"
    assert hours(manager.get(ATTENDANCE + finishing).json["rows"][0]) == (3, 2, 0, 1)
    (row,) = download(manager, CSV + finishing)
    assert float(row["Approved OT hours"]) == 1 and float(row["Hours to review"]) == 0

    db.execute("UPDATE time_entries SET voided_at=now() WHERE started_at='2025-01-15 21:00Z'")
    assert hours(manager.get(ATTENDANCE + DAY).json["rows"][0]) == (9, 8, 1, 0)


def test_elapsed_hours_include_repeated_hour_and_overnight_belongs_to_start_day(manager, shift):
    shift("2024-11-03 04:00Z", "2024-11-03 12:00Z")  # Midnight to 7 a.m. in New York.
    shift("2024-11-04 04:00Z", "2024-11-04 06:00Z")  # 11 p.m. to 1 a.m.
    shift("2024-11-04 06:00Z", "2024-11-04 07:00Z")
    monday, sunday = manager.get(ATTENDANCE + "?start=2024-11-03&end=2024-11-05").json["rows"]
    assert hours(sunday) == (10, 8, 2, 0) and hours(monday) == (1, 1, 0, 0)


def test_exactly_eight_hours_and_open_time_keep_zero_review_visible(manager, shift):
    shift("2025-01-15 12:00Z", "2025-01-15 20:00Z")
    shift("2025-01-15 20:00Z", None)
    shift("2025-01-15 12:00Z", None, worker="worker2_id")
    first, second = manager.get(ATTENDANCE + DAY).json["rows"]
    assert hours(first) == (8, 8, 0, 0) and hours(second) == (0, 0, 0, 0)
    assert all(float(row["Hours to review"]) == 0 for row in download(manager, CSV + DAY))


def test_estimated_ends_mark_only_matching_reports_and_csv_rows(manager, seed, shift):
    shift("2025-01-15 18:00Z", "2025-01-15 20:00Z")
    shift("2025-01-15 21:00Z", "2025-01-16 05:00Z", phase="phase2_id", estimated=True)
    query = DAY + f"&job_id={seed['job_id']}"
    (day,) = manager.get(ATTENDANCE + query).json["rows"]
    assert day["estimated_count"] == 1 and hours(day) == (10, 8, 2, 0)
    report = manager.get("/api/management/entries" + query).json
    assert report["summary"]["estimated_count"] == 1 and report["summary"]["total_hours"] == 10
    finishing, rough = report["rows"]
    assert finishing["estimated_count"] == 1 and "estimated_count" not in rough
    estimated, manual = report["entries"]
    assert estimated["estimated_end"] is True and "estimated_end" not in manual

    assert download(manager, CSV + query)[0]["Estimated ends"] == "1"
    for path, column, expected in (
        ("/api/reports.csv", "Estimated ends", ["1", "0"]),
        ("/api/reports/entries.csv", "Estimated end", ["Yes", "No"]),
    ):
        rows = download(manager, path + query)
        assert list(rows[0])[-2:] == ["Job ID", "Phase ID"]
        assert [row[column] for row in rows] == expected
        assert column not in download(manager, path + query + f"&phase_id={seed['phase_id']}")[0]
