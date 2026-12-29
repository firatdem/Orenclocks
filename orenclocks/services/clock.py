"""Clock operations. The caller holds the worker row lock inside the receipt transaction."""

from orenclocks.db import audit
from orenclocks.errors import Problem
from orenclocks.repositories import clock as repo
from orenclocks.services import auto_close


def instant(conn):
    return repo.instant(conn)


def _serialize(row):
    if row:
        if not row.get("estimated_end"):
            row.pop("estimated_end", None)
        if not row.get("auto_close_at") or row["ended_at"] is not None:
            row.pop("auto_close_at", None)
        for key in ("started_at", "ended_at", "voided_at", "auto_close_at"):
            if row.get(key):
                row[key] = row[key].isoformat()
    return row


def current(conn, actor):
    return _serialize(repo.current(conn, actor))


def history(conn, actor):
    rows = repo.history(conn, actor)
    return [_serialize(row) for row in rows]


def catalog(conn, actor):
    rows = repo.catalog(conn, actor)
    jobs = {}
    for row in rows:
        job = jobs.setdefault(row["id"], {"id": row["id"], "name": row["name"], "phases": []})
        job["phases"].append({"id": row["phase_id"], "name": row["phase_name"]})
    return list(jobs.values())


def authorize_pair(conn, actor, data):
    row = repo.lock_pair(conn, actor, data)
    if not row:
        raise Problem(422, "invalid_pair", "Choose a phase listed for this job.")
    if not row["enabled"]:
        raise Problem(409, "inactive_pair", "This job or phase is no longer available.")
    return row["auto_close_time"]


def _entry(conn, actor, entry_id):
    return _serialize(repo.entry(conn, actor, entry_id))


def change(conn, actor, op, data, *, member=None, reason=None):
    # The target scopes entry queries. The signed-in actor always owns the audit and receipt.
    worker = actor
    action = op
    if member is not None:
        if not member["active"]:
            raise Problem(409, "inactive_worker", "This crew member is inactive. Refresh Crew.")
        worker = {"org_id": actor["org_id"], "id": member["id"]}
        action = "crew." + op
    previous = repo.current(conn, worker)
    if op != "clock-in" and (not previous or previous["id"] != data["entry_id"]):
        raise Problem(409, "stale_entry", "That shift is no longer open. Refresh to check the current shift.")
    continuing = op == "switch" and previous["job_id"] == data["job_id"]
    cutoff = authorize_pair(conn, actor, data) if op != "clock-out" else None
    zone = repo.lock_zone(conn, actor["org_id"]) if cutoff is not None and not continuing else None
    saved_deadline = previous["auto_close_at"] if previous else None
    at = instant(conn)
    if saved_deadline is not None and saved_deadline <= at:
        # A fresh punch can beat the timer after a restart. Replays never reach
        # this code. An old tab cannot switch phases or extend an expired shift.
        auto_close.close(conn, worker["org_id"], worker["id"], previous["id"], at)
        if op != "clock-in":
            # Return normally so the action savepoint keeps the estimate and audit.
            error = Problem(409, "stale_entry", "The shift ended automatically. Review the estimated time.")
            return error.body, error.status
        previous = None
    if op != "clock-out":
        if op == "clock-in" and previous:
            message = (
                "This person already has an open shift." if member else "You already have an open shift."
            )
            raise Problem(409, "already_clocked_in", message)
        if op == "switch" and all(data[k] == previous[k] for k in ("job_id", "phase_id")):
            raise Problem(409, "unchanged_phase", "Choose a different job or phase.")

    if op != "clock-in":
        closed = repo.close_entry(conn, worker, data, at)
        if not closed:
            raise Problem(409, "stale_entry", "This entry cannot be closed. Check your status.")
        entry = _entry(conn, worker, closed["id"])
        audit(
            conn,
            actor,
            action + ".close",
            "time_entry",
            closed["id"],
            before=_serialize(previous),
            after=entry,
            reason=reason,
        )
        if op == "clock-out":
            return {"entry": entry}, 200

    # Changing phases on the same job preserves the original deadline, even if it was off.
    deadline = saved_deadline if continuing else auto_close.deadline(at, zone, cutoff)
    created = repo.open_entry(conn, worker, data, at, deadline)
    entry = _entry(conn, worker, created["id"])
    audit(conn, actor, action + ".open", "time_entry", created["id"], after=entry, reason=reason)
    return {"entry": entry}, 201
