"""Per-person review and downloads share the same period, identity and access rules."""

import csv
from io import StringIO

import pytest
from conftest import login

from orenclocks.repositories import management as repo
from orenclocks.services import management

REVIEW = "/api/management/entries"
TOTALS = "/api/reports"
GROUPED = "/api/reports.csv"
ITEMIZED = "/api/reports/entries.csv"
PERIOD = "?start=2024-11-03&end=2024-11-04"


@pytest.fixture
def manager(app, seed):
    client = app.test_client()
    login(client, "manager")
    return client


def entry(db, seed, start, end, *, worker="worker_id", phase="phase_id", void=False):
    return db.execute(
        """INSERT INTO time_entries(org_id,worker_id,job_id,phase_id,started_at,ended_at,voided_at)
           VALUES (%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() END) RETURNING id""",
        (seed["org_id"], seed[worker], seed["job_id"], seed[phase], start, end, void),
    ).fetchone()["id"]


def test_individual_report_uses_ids_keeps_inactive_history_and_rounds_once(manager, seed, db):
    worker = seed["worker_id"]
    first = entry(db, seed, "2024-11-03 04:00Z", "2024-11-03 04:01Z")
    second = entry(db, seed, "2024-11-03 04:01Z", "2024-11-03 04:02Z", phase="phase2_id")
    entry(db, seed, "2024-11-04 05:00Z", "2024-11-04 06:00Z")  # exclusive local midnight
    entry(db, seed, "2024-11-03 04:00Z", "2024-11-03 05:00Z", worker="worker2_id")
    entry(db, seed, "2024-11-03 05:00Z", None, worker="worker2_id")
    db.execute("UPDATE users SET display_name='Worker' WHERE id=%s", (seed["worker2_id"],))
    db.execute("UPDATE users SET active=false WHERE id=%s", (worker,))

    team = manager.get(REVIEW + PERIOD).json
    assert team["summary"] == {
        "worker": None,
        "entry_count": 3,
        "distinct_workers": 2,
        "open_count": 1,
        "total_hours": 1.0333,
    }
    query = PERIOD + f"&worker_id={worker}"
    review = manager.get(REVIEW + query).json
    selected = {"worker_id": worker, "worker_name": "Worker", "active": False, "can_audit": True}
    assert selected in review["workers"] == team["workers"]
    assert all(person.keys() == selected.keys() for person in review["workers"])
    assert [row["id"] for row in review["entries"]] == [second, first]
    assert [row["total_hours"] for row in review["rows"]] == [0.0167, 0.0167]
    assert review["summary"] == {
        "worker": selected,
        "entry_count": 2,
        "distinct_workers": 1,
        "open_count": 0,
        "total_hours": 0.0333,
    }
    report = manager.get(TOTALS + query).json
    assert report["rows"] == review["rows"] and report["summary"] == review["summary"]
    assert "entries" not in report and "workers" not in report


def test_review_rights_do_not_grant_audit_or_edit_rights(app, manager, seed, db):
    entry(db, seed, "2024-11-03 05:00Z", None, worker="admin_id")
    query = PERIOD + f"&worker_id={seed['admin_id']}"
    result = manager.get(REVIEW + query).json
    assert result["rows"] == []
    assert result["entries"][0]["can_revise"] is False
    assert result["entries"][0]["elapsed_hours"] is None
    assert result["summary"]["worker"]["can_audit"] is False
    assert result["summary"]["entry_count"] == result["summary"]["distinct_workers"] == 0
    assert result["summary"]["total_hours"] == 0 and result["summary"]["open_count"] == 1
    admin = app.test_client()
    login(admin, "admin")
    assert all(w["can_audit"] for w in admin.get(REVIEW + query).json["workers"])


def test_filters_fail_closed_on_all_report_routes(app, manager, seed):
    worker = app.test_client()
    login(worker)
    for path in (REVIEW, TOTALS, GROUPED, ITEMIZED):
        url = path + PERIOD
        assert worker.get(url + f"&worker_id={seed['worker_id']}").status_code == 403
        assert manager.get(url + "&worker_id=99999999").status_code == 404
        assert manager.get(url + "&worker_id=3&worker_id=3").status_code == 400
        assert manager.get(url + "&worker=3").status_code == 400
        assert manager.get(url + "&start=2024-11-01").status_code == 400
    assert manager.get(ITEMIZED + PERIOD).status_code == 400
    for value in ("", "0", "03", "-1", "+3", "3.0", "٣", "1" * 5000, str(2**63)):
        response = manager.get(GROUPED + PERIOD + "&worker_id=" + value)
        assert response.status_code == 400 and response.json["error"] == "invalid_worker_id"


def test_csv_uses_local_offsets_elapsed_hours_and_escaped_labels(manager, seed, db):
    worker = seed["worker_id"]
    db.execute("UPDATE users SET display_name='@Sage, Jo' WHERE id=%s", (worker,))
    db.execute("UPDATE jobs SET name='=1+1'")
    db.execute("UPDATE phases SET name='+Trim' WHERE id=%s", (seed["phase_id"],))
    entry(db, seed, "2024-11-03 03:30Z", "2024-11-03 04:30Z")  # previous local day
    included = entry(db, seed, "2024-11-03 05:30Z", "2024-11-03 06:30Z")
    entry(db, seed, "2024-11-03 06:30Z", "2024-11-03 09:00Z", void=True)
    entry(db, seed, "2024-11-03 07:00Z", None)
    entry(db, seed, "2024-11-03 07:00Z", "2024-11-03 08:00Z", worker="worker2_id")
    query = PERIOD + f"&worker_id={worker}"
    for path in (GROUPED, ITEMIZED):
        response = manager.get(path + query)
        assert response.mimetype == "text/csv" and response.headers["Cache-Control"] == "no-store"
        assert f"worker-{worker}-" in response.headers["Content-Disposition"]
        (row,) = csv.DictReader(StringIO(response.get_data(as_text=True)))
        assert row["Worker ID"] == str(worker) and row["Worker"] == "'@Sage, Jo"
        assert row["Job"] == "'=1+1" and row["Phase"] == "'+Trim"
        assert row["Time zone"] == "America/New_York" and float(row["Hours"]) == 1
        if path == ITEMIZED:
            assert row["Entry ID"] == str(included)
            assert row["Started"] == "2024-11-03T01:30:00-04:00"
            assert row["Ended"] == "2024-11-03T01:30:00-05:00"
        else:
            assert row["Entries"] == row["Distinct workers"] == "1"


def test_summary_and_details_stay_with_grouped_snapshot(manager, seed, db, monkeypatch):
    punch = entry(db, seed, "2024-11-03 06:00Z", None)
    query = PERIOD + f"&worker_id={seed['worker_id']}"
    read = repo.report

    def close_after_groups(conn, org, scope):
        result = read(conn, org, scope)
        db.execute("UPDATE time_entries SET ended_at='2024-11-03 07:00Z' WHERE id=%s", (punch,))
        return result

    with monkeypatch.context() as race:
        race.setattr(repo, "report", close_after_groups)
        before = manager.get(REVIEW + query).json
    assert before["rows"] == [] and before["summary"]["open_count"] == 1
    assert before["entries"][0]["ended_at"] is None
    after = manager.get(REVIEW + query).json
    assert after["summary"]["open_count"] == 0
    assert after["summary"]["total_hours"] == after["rows"][0]["total_hours"] == 1
    assert after["entries"][0]["elapsed_hours"] == 1


def test_report_rechecks_temporary_password_at_snapshot_start(manager, seed, db, monkeypatch):
    begin = repo.begin_review

    def reset_before_read(conn, actor):
        db.execute("UPDATE users SET must_change_password=true WHERE id=%s", (seed["manager_id"],))
        return begin(conn, actor)

    monkeypatch.setattr(repo, "begin_review", reset_before_read)
    response = manager.get(GROUPED + PERIOD)
    assert response.status_code == 403 and "Content-Disposition" not in response.headers


def test_large_crew_pages_tied_starts_once_with_whole_period_totals(manager, seed, db, hashed):
    # A crew started at the same instant. A timestamp-only cursor would skip
    # every remaining worker after page one.
    ids = db.execute(
        """WITH people AS (
               INSERT INTO users(org_id,username,display_name,password_hash,role)
               SELECT %s,'crew-' || n,'Crew member ' || n,%s,'worker'
               FROM generate_series(1,123) n RETURNING org_id,id
           )
           INSERT INTO time_entries(org_id,worker_id,job_id,phase_id,started_at,ended_at)
           SELECT org_id,id,%s,%s,'2024-11-03 05:00Z','2024-11-03 06:00Z' FROM people
           RETURNING id""",
        (seed["org_id"], hashed, seed["job_id"], seed["phase_id"]),
    ).fetchall()
    # The highest entry ID is older than all the other starts.
    oldest = entry(db, seed, "2024-11-03 04:00Z", "2024-11-03 05:00Z")
    url, before, seen = REVIEW + PERIOD, "", []
    for size in (50, 50, 24):
        report = manager.get(url + before).json
        assert len(report["entries"]) == size
        assert report["summary"]["distinct_workers"] == report["summary"]["entry_count"] == 124
        assert report["rows"][0]["entry_count"] == report["summary"]["total_hours"] == 124
        seen.extend(row["id"] for row in report["entries"])
        if size == 50:
            assert report["next_before"] == seen[-1]
            before = f"&before={report['next_before']}"
    assert report["next_before"] is None
    assert seen == sorted((row["id"] for row in ids), reverse=True) + [oldest]


def test_cursor_must_match_visibility_period_and_worker(manager, seed, db):
    worker = seed["worker_id"]
    current = entry(db, seed, "2024-11-03 05:00Z", "2024-11-03 06:00Z")
    previous = entry(db, seed, "2024-11-02 05:00Z", "2024-11-02 06:00Z")
    void = entry(db, seed, "2024-11-03 06:00Z", "2024-11-03 07:00Z", void=True)
    other = entry(db, seed, "2024-11-03 05:00Z", "2024-11-03 06:00Z", worker="worker2_id")
    query = PERIOD + f"&worker_id={worker}"
    for value in ("", "-1", "0", f"{current}&before={current}", 999_999, previous, void, other):
        response = manager.get(REVIEW + query + f"&before={value}")
        assert response.status_code == 400 and response.json["error"] == "invalid_before"
    for path in (TOTALS, GROUPED, ITEMIZED):
        assert manager.get(path + query + f"&before={current}").status_code == 400


def test_period_allows_a_leap_year_and_rejects_longer_periods(manager, seed):
    for path in (REVIEW, TOTALS, GROUPED, ITEMIZED):
        url = path + f"?worker_id={seed['worker_id']}&start=2024-01-01&end="
        assert manager.get(url + "2025-01-01").status_code == 200
        response = manager.get(url + "2025-01-02")
        assert response.status_code == 400 and response.json["error"] == "invalid_period"


def test_oversized_results_return_an_error_before_sending_csv(manager, seed, db, monkeypatch):
    query = PERIOD + f"&worker_id={seed['worker_id']}"
    entry(db, seed, "2024-11-03 06:00Z", "2024-11-03 07:00Z")
    entry(db, seed, "2024-11-03 07:00Z", "2024-11-03 08:00Z", phase="phase2_id")
    for path in (REVIEW, TOTALS, GROUPED, ITEMIZED):
        monkeypatch.setattr(management, "REPORT_ROW_LIMIT", 2)
        assert manager.get(path + query).status_code == 200
        monkeypatch.setattr(management, "REPORT_ROW_LIMIT", 1)
        response = manager.get(path + query)
        assert response.status_code == 400 and response.json["error"] == "report_too_large"
        assert "Content-Disposition" not in response.headers


def test_itemized_export_includes_all_pages_in_chunks(manager, seed, db):
    worker = seed["worker_id"]
    query = PERIOD + f"&worker_id={worker}"
    db.execute(
        """INSERT INTO time_entries(org_id,worker_id,job_id,phase_id,started_at,ended_at)
           SELECT %s,%s,%s,%s,instant,instant + interval '1 minute'
           FROM generate_series('2024-11-03 06:00Z'::timestamptz,'2024-11-03 15:59Z'::timestamptz,
                                interval '1 minute') instant""",
        (seed["org_id"], worker, seed["job_id"], seed["phase_id"]),
    )
    first = manager.get(REVIEW + query).json
    assert len(first["entries"]) == 50 and first["summary"]["total_hours"] == 10
    response = manager.get(ITEMIZED + query, buffered=False)
    chunks = list(response.response)
    assert len(chunks) > 1
    rows = list(csv.DictReader(StringIO(b"".join(chunks).decode())))
    assert len(rows) == len({row["Entry ID"] for row in rows}) == 600
    assert [int(row["Entry ID"]) for row in rows[:50]] == [row["id"] for row in first["entries"]]


def test_csv_ids_survive_catalog_renames_and_name_reuse(manager, seed, db):
    query = PERIOD + f"&worker_id={seed['worker_id']}"
    entry(db, seed, "2024-11-03 05:00Z", "2024-11-03 06:00Z")

    def pairs(path):
        rows = csv.DictReader(StringIO(manager.get(path + query).get_data(as_text=True)))
        return {(row["Job"], row["Phase"]): (int(row["Job ID"]), int(row["Phase ID"])) for row in rows}

    first = seed["job_id"], seed["phase_id"]
    for path in (GROUPED, ITEMIZED):
        assert pairs(path) == {("Bridge House", "Rough-in"): first}
    db.execute("UPDATE jobs SET name='Old site' WHERE id=%s", (first[0],))
    db.execute("UPDATE phases SET name='Old phase' WHERE id=%s", (first[1],))
    org = seed["org_id"]
    job = db.execute("INSERT INTO jobs(org_id,name) VALUES (%s,'Bridge House') RETURNING id", (org,)).fetchone()
    phase = db.execute("INSERT INTO phases(org_id,name) VALUES (%s,'Rough-in') RETURNING id", (org,)).fetchone()
    second = job["id"], phase["id"]
    db.execute("INSERT INTO job_phases(org_id,job_id,phase_id) VALUES (%s,%s,%s)", (org, *second))
    changed = {**seed, "job_id": second[0], "phase_id": second[1]}
    entry(db, changed, "2024-11-03 06:00Z", "2024-11-03 07:00Z")
    for path in (GROUPED, ITEMIZED):
        assert pairs(path) == {("Old site", "Old phase"): first, ("Bridge House", "Rough-in"): second}
