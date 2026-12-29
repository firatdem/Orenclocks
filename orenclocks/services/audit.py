"""Project the immutable audit trail onto the reviewer's permitted history."""

from datetime import datetime

from orenclocks.db import connect
from orenclocks.errors import Problem
from orenclocks.repositories import audit as repo
from orenclocks.repositories.management import begin_review, report_workers
from orenclocks.services.management import period

PAGE_SIZE = 30

# Never expose arbitrary audit JSON. New fields and entity types require review.
_FIELDS = {
    "organization": ("id", "name", "timezone"),
    "user": ("id", "display_name", "role", "active", "password_changed", "email_changed"),
    "job": ("id", "name", "active", "job_number", "address_changed", "auto_close_time", "review_after_8h"),
    "phase": ("id", "name", "active", "code"),
    "job_phase": ("job_id", "phase_id", "active"),
    "time_entry": (
        "id",
        "worker_id",
        "job_id",
        "phase_id",
        "job_name",
        "phase_name",
        "started_at",
        "ended_at",
        "auto_close_at",
        "estimated_end",
        "day",
        "timezone",
        "overtime_hours",
        "entry_ids",
        "voided_at",
        "replaces_id",
    ),
}


def _timezone(conn, actor):
    snapshot = begin_review(conn, actor)
    if not snapshot or actor["role"] not in ("manager", "admin"):
        raise Problem(403, "forbidden", "Your permissions changed. Sign in again.")
    return snapshot["timezone"]


def _snapshot(entity_type, data):
    if not isinstance(data, dict):
        return None
    fields = {}
    for key in _FIELDS.get(entity_type, ()):
        if key not in data:
            continue
        value = data[key]
        if key == "id" or key.endswith("_id"):
            if (type(value) is int and 0 < value < 2**63) or (key == "replaces_id" and value is None):
                fields[key] = value
        elif key == "auto_close_time":
            if value is None or isinstance(value, str):
                fields[key] = value
        elif key in ("active", "password_changed", "email_changed", "address_changed",
                     "review_after_8h", "estimated_end"):
            if isinstance(value, bool):
                fields[key] = value
        elif key.endswith("_at"):
            # Manual entries use a space separator. Return ISO instants for both formats.
            try:
                fields[key] = datetime.fromisoformat(value).isoformat() if value is not None else None
            except (TypeError, ValueError):
                continue
        elif key == "entry_ids":
            if isinstance(value, list) and all(type(i) is int and 0 < i < 2**63 for i in value):
                fields[key] = value
        elif isinstance(value, str) or (key == "overtime_hours" and type(value) in (int, float)):
            fields[key] = value
    return fields or None


def _project(conn, org, rows):
    snapshots = []
    for row in rows:
        row["occurred_at"] = row["occurred_at"].isoformat()
        for side in ("before", "after"):
            data = _snapshot(row["entity_type"], row.pop(side + "_data"))
            row[side] = data
            if data and "job_id" in data and "phase_id" in data:
                snapshots.append(data)
    # Preserve names captured at punch time. Manual corrections and assignments
    # store IDs only, so resolve those against the current scoped catalog.
    pairs = {(s["job_id"], s["phase_id"]) for s in snapshots}
    names = repo.pair_names(conn, org, pairs)
    for data in snapshots:
        pair = names.get((data["job_id"], data["phase_id"]))
        if pair:
            data.setdefault("job_name", pair["job_name"])
            data.setdefault("phase_name", pair["phase_name"])
    return rows


def events(actor, start, end, kind, worker_id, before):
    if kind not in ("all", "time", "setup"):
        raise Problem(400, "invalid_kind", "Choose all, time or setup events.")
    workers_only = actor["role"] == "manager"
    if workers_only and kind == "setup":
        raise Problem(403, "forbidden", "Only administrators can review setup events.")
    with connect() as conn:
        zone = _timezone(conn, actor)
        bounds = period(start, end, zone)
        rows = repo.page(conn, actor["org_id"], bounds, kind, worker_id, workers_only, before, PAGE_SIZE + 1)
        next_before = rows[PAGE_SIZE - 1]["id"] if len(rows) > PAGE_SIZE else None
        return {
            "start": start,
            "end": end,
            "timezone": zone,
            "next_before": next_before,
            "workers": [
                {key: row[key] for key in ("worker_id", "worker_name", "active")}
                for row in report_workers(conn, actor["org_id"])
                if not workers_only or row["role"] == "worker"
            ],
            "events": _project(conn, actor["org_id"], rows[:PAGE_SIZE]),
        }


def history(actor, entry_id):
    with connect() as conn:
        zone = _timezone(conn, actor)
        subject = repo.entry_subject(conn, actor["org_id"], entry_id)
        if not subject:
            raise Problem(404, "not_found", "Entry not found.")
        if actor["role"] == "manager" and subject["role"] != "worker":
            raise Problem(403, "forbidden", "Only an administrator can review this person's history.")
        rows = repo.history(conn, actor["org_id"], subject["worker_id"], entry_id)
        return {
            "entry_id": entry_id,
            "timezone": zone,
            "next_before": None,
            "events": _project(conn, actor["org_id"], rows),
        }
