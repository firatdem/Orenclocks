"""Manual entry times follow the organization's clock on the selected date."""

from uuid import uuid4

import pytest
from conftest import login, send

ENTRIES = "/api/management/entries"
NEW_YORK = "America/New_York"


@pytest.fixture
def supervisor(app, seed):
    client = app.test_client()
    login(client, "manager")
    return client


def missed(seed, start, end, zone=NEW_YORK):
    return {
        "worker_id": seed["worker_id"],
        "job_id": seed["job_id"],
        "phase_id": seed["phase_id"],
        "reason": "Verified against the work order",
        "timezone": zone,
        "started_at": start,
        "ended_at": end,
    }


@pytest.mark.parametrize(
    "zone, start, end, utc_start, utc_end",
    [
        (NEW_YORK, "2024-01-12T23:30", "2024-01-13T01:00", "2024-01-13T04:30", "2024-01-13T06:00"),
        (NEW_YORK, "2024-07-12T08:00", "2024-07-12T11:00", "2024-07-12T12:00", "2024-07-12T15:00"),
        ("UTC", "2024-07-12T08:00", "2024-07-12T11:00", "2024-07-12T08:00", "2024-07-12T11:00"),
        ("Asia/Kathmandu", "2024-07-12T00:15", "2024-07-12T06:00", "2024-07-11T18:30", "2024-07-12T00:15"),
    ],
)
def test_local_minutes_become_utc_instants(supervisor, seed, db, zone, start, end, utc_start, utc_end):
    db.execute("UPDATE organizations SET timezone=%s WHERE id=%s", (zone, seed["org_id"]))
    result = send(supervisor, ENTRIES, missed(seed, start, end, zone))
    assert result.status_code == 201
    assert result.json["started_at"] == utc_start + ":00+00:00"
    assert result.json["ended_at"] == utc_end + ":00+00:00"
    rows = supervisor.get(ENTRIES + "?start=2024-01-01&end=2025-01-01").json["entries"]
    assert rows[0]["local_times"] == {"started_at": {"local": start}, "ended_at": {"local": end}}


def test_dst_gaps_and_repeated_minutes_never_silently_shift_time(supervisor, seed, db):
    spring = missed(seed, "2024-03-10T01:30", "2024-03-10T02:30")
    gap = send(supervisor, ENTRIES, spring)
    assert gap.status_code == 400 and gap.json["error"] == "nonexistent_time"

    fall = missed(seed, "2024-11-03T01:15", "2024-11-03T01:45")
    key = uuid4()
    repeated = send(supervisor, ENTRIES, fall, key)
    assert repeated.status_code == 400 and repeated.json["error"] == "ambiguous_time"
    choices = repeated.json["choices"]["started_at"]
    assert [option["fold"] for option in choices] == [0, 1]
    assert choices[0]["label"] != choices[1]["label"]
    assert db.execute("SELECT id FROM time_entries").fetchone() is None
    assert db.execute("SELECT * FROM audit_events").fetchone() is None
    assert db.execute("SELECT * FROM action_receipts").fetchone() is None

    result = send(supervisor, ENTRIES, {**fall, "started_fold": 0, "ended_fold": 1}, key)
    assert result.status_code == 201
    assert result.json["started_at"] == "2024-11-03T05:15:00+00:00"
    assert result.json["ended_at"] == "2024-11-03T06:45:00+00:00"
    row = supervisor.get(ENTRIES + "?start=2024-11-03&end=2024-11-04").json["entries"][0]
    assert row["local_times"]["started_at"] == {"local": fall["started_at"], "fold": 0, "choices": choices}
    assert row["local_times"]["ended_at"]["fold"] == 1
    assert send(supervisor, ENTRIES, {**spring, "ended_at": "2024-03-10T03:30"}).status_code == 201
    assert supervisor.get("/api/reports?start=2024-03-10&end=2024-03-11").json["rows"][0]["total_hours"] == 1


def test_correct_one_local_endpoint_preserves_existing_precision(supervisor, seed):
    legacy = missed(seed, "2024-01-12T13:00:12.345678Z", "2024-01-12T16:00Z")
    del legacy["timezone"]
    original = send(supervisor, ENTRIES, legacy).json
    path = f"/api/entries/{original['id']}/correct"
    change = {
        "timezone": NEW_YORK,
        "ended_at": "2024-01-12T12:30",
        "expected_ended_at": original["ended_at"],
        "reason": "Late finish",
    }
    assert send(supervisor, path, {**change, "started_fold": 0}).status_code == 400
    corrected = send(supervisor, path, change)
    assert corrected.status_code == 201 and corrected.json["replaces_id"] == original["id"]
    assert corrected.json["started_at"] == "2024-01-12T13:00:12.345678+00:00"
    assert corrected.json["ended_at"] == "2024-01-12T17:30:00+00:00"


def test_moving_winter_entry_to_summer_recomputes_offset_and_protects_retries(supervisor, seed):
    original = send(supervisor, ENTRIES, missed(seed, "2025-01-15T08:00", "2025-01-15T11:00")).json
    path = f"/api/entries/{original['id']}/correct"
    change = {
        "reason": "Correct date",
        "expected_ended_at": original["ended_at"],
        "timezone": NEW_YORK,
        "started_at": "2025-07-15T08:00",
        "ended_at": "2025-07-15T11:00",
    }
    key = uuid4()
    corrected = send(supervisor, path, change, key)
    assert corrected.status_code == 201
    assert corrected.json["started_at"] == "2025-07-15T12:00:00+00:00"
    assert corrected.json["ended_at"] == "2025-07-15T15:00:00+00:00"
    assert send(supervisor, path, change, key).headers["Idempotency-Replayed"] == "true"
    mismatch = send(supervisor, path, {**change, "ended_at": "2025-07-15T12:00"}, key)
    assert mismatch.status_code == 409 and mismatch.json["error"] == "key_mismatch"


def test_local_fields_reject_malformed_minutes_offsets_and_invalid_folds(supervisor, seed):
    body = missed(seed, "2024-11-03T01:15", "2024-11-03T03:00")
    for change in [
        {"started_at": "2024-02-30T01:15"},
        {"started_at": "2024-11-03T00:15:30"},
        {"started_at": "2024-11-03T00:15-04:00"},
        {"started_at": "2024-11-03T00:15Z"},
        {"started_fold": True},
        {"started_fold": 2},
    ]:
        assert send(supervisor, ENTRIES, {**body, **change}).status_code == 400, change


def test_zone_change_guards_new_writes_but_preserves_replay(app, seed, db):
    admin = app.test_client()
    login(admin, "admin")
    body = missed(seed, "2024-07-12T08:00", "2024-07-12T11:00")
    key = uuid4()
    original = send(admin, ENTRIES, body, key)
    assert original.status_code == 201
    change = {"timezone": "UTC", "expected": {"timezone": "America/New_York"}}
    assert send(admin, "/api/admin/organization", change, method="PATCH").status_code == 200
    replay = send(admin, ENTRIES, body, key)
    assert replay.status_code == 201 and replay.json == original.json
    assert replay.headers["Idempotency-Replayed"] == "true"
    stale = send(admin, ENTRIES, body)
    assert stale.status_code == 409 and stale.json["error"] == "timezone_changed"
    assert db.execute("SELECT count(*) AS n FROM time_entries").fetchone()["n"] == 1
