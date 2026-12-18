from datetime import datetime

from conftest import login, send


def test_board_is_read_only_scoped_and_uncached(app, seed):
    client = app.test_client()
    assert client.get("/api/board").status_code == 401
    login(client)
    assert client.get("/api/board").status_code == 403
    login(client, "admin")
    assert send(client, "/api/board", {}).status_code == 405
    result = client.get("/api/board")
    assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
    data = result.json
    assert data["timezone"] == "America/New_York"
    assert data["on_clock"] == 0 and data["off_clock"] == 4
    assert [m["worker_name"] for m in data["crew"]] == ["Admin", "Manager", "Worker", "Worker2"]
    for member in data["crew"]:
        assert set(member) == {
            "worker_id",
            "worker_name",
            "can_clock",
            "entry_id",
            "job_id",
            "job_name",
            "phase_id",
            "phase_name",
            "started_at",
        }
        assert member["started_at"] is None and member["entry_id"] is None
        assert member["can_clock"] is (member["worker_id"] != seed["admin_id"])


def test_board_tracks_switch_archive_and_clock_out(app, seed):
    manager, worker, admin = app.test_client(), app.test_client(), app.test_client()
    login(manager, "manager")
    login(worker)
    login(admin, "admin")
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    entry = send(worker, "/api/clock-in", pair).json["entry"]
    board = manager.get("/api/board").json
    assert board["on_clock"] == 1 and board["off_clock"] == 3
    assert {m["worker_id"] for m in board["crew"] if m["can_clock"]} == {
        seed["worker_id"],
        seed["worker2_id"],
    }
    assert datetime.fromisoformat(board["server_time"]) >= datetime.fromisoformat(entry["started_at"])
    assert board["crew"][0] == {
        **pair,
        "worker_id": seed["worker_id"],
        "worker_name": "Worker",
        "entry_id": entry["id"],
        "can_clock": True,
        "job_name": "Bridge House",
        "phase_name": "Rough-in",
        "started_at": entry["started_at"],
    }
    switch = {**pair, "entry_id": entry["id"], "phase_id": seed["phase2_id"]}
    current = send(worker, "/api/switch", switch).json["entry"]
    job = f"/api/admin/jobs/{seed['job_id']}"
    assert send(admin, job, {"active": False}, method="PATCH").status_code == 200
    board = manager.get("/api/board").json
    assert len(board["crew"]) == 4 and board["on_clock"] == 1
    assert board["crew"][0]["phase_name"] == "Finishing"
    assert board["crew"][0]["entry_id"] == current["id"]
    assert board["crew"][0]["started_at"] == current["started_at"]
    assert send(worker, "/api/clock-out", {"entry_id": current["id"]}).status_code == 200
    board = manager.get("/api/board").json
    assert board["on_clock"] == 0 and board["off_clock"] == 4
    assert all(
        m["entry_id"] is None and m["job_name"] is None and m["phase_name"] is None for m in board["crew"]
    )


def test_board_excludes_inactive_accounts_and_voided_open_entries(app, seed):
    admin, worker = app.test_client(), app.test_client()
    login(admin, "admin")
    login(worker)
    pair = {"job_id": seed["job_id"], "phase_id": seed["phase_id"]}
    entry = send(worker, "/api/clock-in", pair).json["entry"]
    void = f"/api/entries/{entry['id']}/void"
    assert send(admin, void, {"reason": "Duplicate punch", "expected_ended_at": None}).status_code == 200
    user = f"/api/admin/users/{seed['worker2_id']}"
    assert send(admin, user, {"active": False}, method="PATCH").status_code == 200
    board = admin.get("/api/board").json
    assert board["on_clock"] == 0 and board["off_clock"] == 3
    assert {m["worker_id"] for m in board["crew"]} == {
        seed["admin_id"],
        seed["manager_id"],
        seed["worker_id"],
    }
