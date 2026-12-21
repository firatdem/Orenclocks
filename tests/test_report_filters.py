"""Historical job and phase filters apply to the whole report, including downloads."""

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
PERIOD = "?start=2025-01-15&end=2025-01-16"


def signed_in(app, username):
    client = app.test_client()
    login(client, username)
    return client


def download(client, path, query):
    response = client.get(path + query)
    assert response.status_code == 200 and response.mimetype == "text/csv"
    return list(csv.DictReader(StringIO(response.get_data(as_text=True))))


@pytest.fixture
def work(db, seed):
    org, job, rough = seed["org_id"], seed["job_id"], seed["phase_id"]
    other = db.execute(
        "INSERT INTO jobs(org_id,name) VALUES (%s,'Maple Court') RETURNING id", (org,)
    ).fetchone()["id"]
    db.execute("INSERT INTO job_phases(org_id,job_id,phase_id) VALUES (%s,%s,%s)", (org, other, rough))
    db.execute("UPDATE users SET display_name='@Casey, A' WHERE id=%s", (seed["worker2_id"],))

    def shift(worker, site, phase, start, end, *, void=False):
        return db.execute(
            """INSERT INTO time_entries(org_id,worker_id,job_id,phase_id,started_at,ended_at,voided_at)
               VALUES (%s,%s,%s,%s,%s,%s,CASE WHEN %s THEN now() END) RETURNING id""",
            (org, worker, site, phase, f"2025-01-15 {start}:00Z", end and f"2025-01-15 {end}:00Z", void),
        ).fetchone()["id"]

    first, second = seed["worker_id"], seed["worker2_id"]
    shift(first, job, rough, 13, 20, void=True)
    shifts = {
        "first": shift(first, job, rough, 13, 15),
        "second": shift(second, job, rough, 13, 14),
        "finish": shift(first, job, seed["phase2_id"], 15, 18),
        "elsewhere": shift(first, other, rough, 18, 22),
        "open": shift(second, job, rough, 14, None),
        "other_open": shift(first, other, rough, 22, None),
    }
    db.execute("UPDATE job_phases SET active=false WHERE job_id=%s", (job,))
    db.execute("UPDATE jobs SET active=false WHERE id=%s", (job,))
    db.execute("UPDATE phases SET active=false WHERE id=%s", (rough,))
    return shifts


@pytest.mark.parametrize("username", ["admin", "manager"])
def test_archived_job_and_phase_share_totals_details_and_exports(app, seed, work, username):
    client = signed_in(app, username)
    job, phase = seed["job_id"], seed["phase_id"]
    query = PERIOD + f"&job_id={job}&phase_id={phase}"
    review = client.get(REVIEW + query).json
    assert {"id": job, "name": "Bridge House", "active": False} in review["jobs"]
    assert {"id": phase, "name": "Rough-in", "active": False} in review["phases"]
    assert len(review["jobs"]) == len(review["phases"]) == 2
    assert [row["id"] for row in review["entries"]] == [work["open"], work["second"], work["first"]]
    assert review["summary"] == {
        "worker": None, "distinct_workers": 2, "entry_count": 2, "open_count": 1, "total_hours": 3
    }
    totals = client.get(TOTALS + query).json
    assert totals["summary"] == review["summary"] and totals["rows"] == review["rows"]
    assert "jobs" not in totals and "phases" not in totals
    (row,) = download(client, GROUPED, query)
    assert row["Entries"] == row["Distinct workers"] == "2" and float(row["Hours"]) == 3
    assert "Worker ID" not in row and (int(row["Job ID"]), int(row["Phase ID"])) == (job, phase)
    rows = download(client, ITEMIZED, query)
    assert [int(row["Entry ID"]) for row in rows] == [work["second"], work["first"]]
    assert rows[0]["Worker"] == "'@Casey, A" and int(rows[0]["Worker ID"]) == seed["worker2_id"]

    individual = query + f"&worker_id={seed['worker_id']}"
    result = client.get(REVIEW + individual).json
    assert result["summary"]["total_hours"] == 2 and result["summary"]["open_count"] == 0
    assert [row["id"] for row in result["entries"]] == [work["first"]]
    for path in (GROUPED, ITEMIZED):
        (row,) = download(client, path, individual)
        assert int(row["Worker ID"]) == seed["worker_id"] and float(row["Hours"]) == 2


def test_job_spans_phases_and_phase_spans_jobs(app, seed, work):
    client = signed_in(app, "manager")
    job = PERIOD + f"&job_id={seed['job_id']}"
    phase = PERIOD + f"&phase_id={seed['phase_id']}"
    report = client.get(REVIEW + job).json
    assert report["summary"]["total_hours"] == 6 and report["summary"]["open_count"] == 1
    assert {row["phase_id"] for row in report["rows"]} == {seed["phase_id"], seed["phase2_id"]}
    assert {int(row["Entry ID"]) for row in download(client, ITEMIZED, job)} == {
        work["first"], work["second"], work["finish"]
    }
    report = client.get(REVIEW + phase).json
    assert report["summary"]["total_hours"] == 7 and report["summary"]["open_count"] == 2
    assert {row["Job"] for row in download(client, GROUPED, phase)} == {"Bridge House", "Maple Court"}
    assert client.get(ITEMIZED + phase).status_code == 400


def test_job_and_phase_limit_the_cursor_and_each_page_but_not_the_export(app, seed, work, monkeypatch):
    client = signed_in(app, "admin")
    query = PERIOD + f"&job_id={seed['job_id']}&phase_id={seed['phase_id']}"
    monkeypatch.setattr(management, "REPORT_PAGE", 2)
    first = client.get(REVIEW + query).json
    assert first["next_before"] == work["second"]
    second = client.get(REVIEW + query + f"&before={first['next_before']}").json
    assert [row["id"] for row in second["entries"]] == [work["first"]]
    assert second["next_before"] is None and second["summary"] == first["summary"]
    for outside in (work["finish"], work["elsewhere"]):
        response = client.get(REVIEW + query + f"&before={outside}")
        assert response.status_code == 400 and response.json["error"] == "invalid_before"
    monkeypatch.setattr(management, "REPORT_PAGE", 1)
    assert len(download(client, ITEMIZED, query)) == 2
    monkeypatch.setattr(management, "REPORT_ROW_LIMIT", 1)
    response = client.get(ITEMIZED + query)
    assert response.status_code == 400 and "Content-Disposition" not in response.headers


def test_filters_reject_invalid_ids_and_unauthorized_reads(app, seed, db):
    worker = signed_in(app, "worker")
    client = signed_in(app, "manager")
    for kind, key in (("jobs", "job_id"), ("phases", "phase_id")):
        assert repo.catalog(db, seed["org_id"] + 1, kind, item_id=seed[key]) == []
        for path in (REVIEW, TOTALS, GROUPED, ITEMIZED):
            url = path + PERIOD + f"&worker_id={seed['worker_id']}&{key}="
            assert worker.get(url + str(seed[key])).status_code == 403
            assert client.get(url + "99999999").status_code == 404
            for value in ("", "0", "01", "-1", str(2**63), f"1&{key}=1"):
                response = client.get(url + value)
                assert response.status_code == 400 and response.json["error"] == f"invalid_{key}"
                assert "Content-Disposition" not in response.headers
