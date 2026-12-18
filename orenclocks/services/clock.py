"""Clock operations. The caller holds the worker row lock inside the receipt transaction."""

from orenclocks.db import audit
from orenclocks.errors import Problem
from orenclocks.repositories import clock as repo


def instant(conn):
    return repo.instant(conn)


def _serialize(row):
    if row:
        for key in ("started_at", "ended_at", "voided_at"):
            if row[key]:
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


def _entry(conn, actor, entry_id):
    return _serialize(repo.entry(conn, actor, entry_id))


def change(conn, actor, op, data):
    previous = current(conn, actor)
    if op != "clock-in" and (not previous or previous["id"] != data["entry_id"]):
        raise Problem(409, "stale_entry", "That shift is no longer open. Refresh your status.")
    if op != "clock-out":
        authorize_pair(conn, actor, data)
        if op == "clock-in" and previous:
            raise Problem(409, "already_clocked_in", "You already have an open shift.")
        if op == "switch" and all(data[k] == previous[k] for k in ("job_id", "phase_id")):
            raise Problem(409, "unchanged_phase", "Choose a different job or phase.")

    at = instant(conn)
    if op != "clock-in":
        closed = repo.close_entry(conn, actor, data, at)
        if not closed:
            raise Problem(409, "stale_entry", "This entry cannot be closed. Check your status.")
        entry = _entry(conn, actor, closed["id"])
        audit(conn, actor, op + ".close", "time_entry", closed["id"], before=previous, after=entry)
        if op == "clock-out":
            return {"entry": entry}, 200

    created = repo.open_entry(conn, actor, data, at)
    entry = _entry(conn, actor, created["id"])
    audit(conn, actor, op + ".open", "time_entry", created["id"], after=entry)
    return {"entry": entry}, 201
