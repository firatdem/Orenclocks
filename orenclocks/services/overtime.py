"""Review overtime on a complete job day without changing any time entries."""

from datetime import date, timedelta

from orenclocks.db import audit
from orenclocks.errors import Problem
from orenclocks.repositories import overtime as repo
from orenclocks.services import management

# Fits the request limit even for 19-digit identifiers.
MAX_ENTRY_IDS = 1_000


def authorize(conn, actor, payload):
    if actor["id"] == payload["worker_id"]:
        raise Problem(403, "forbidden", "Someone else must approve your overtime.")
    management._review_target(conn, actor, worker_id=payload["worker_id"])


def _days(conn, actor, scope, timezone):
    rows = repo.days(
        conn, actor["org_id"], scope, timezone,
        max_ids=MAX_ENTRY_IDS, max_total=management.REPORT_ROW_LIMIT,
    )
    for row in rows:
        role = row.pop("worker_role")
        row["day"] = row["day"].isoformat()
        if row["approved_at"]:
            row["approved_at"] = row["approved_at"].isoformat()
        row["can_approve"] = (
            management._can_revise(actor, role) and actor["id"] != row["worker_id"]
            and bool(row["entry_ids"]) and not row["open_count"] and not row["estimated_count"]
            and row["approved_by"] is None
        )
    return rows


def add_to_review(conn, actor, scope, result):
    rows = _days(conn, actor, scope, result["timezone"])
    visible = [row for row in rows if row["entry_ids"]]
    if len(visible) != len(rows):
        result["overtime_limited"] = True
    if visible:
        result["overtime"] = visible


def _stale():
    return Problem(409, "stale_overtime", "Cannot approve this overtime. Refresh Reports and review the day.")


def approve(conn, actor, payload):
    authorize(conn, actor, payload)
    timezone = repo.lock_rules(conn, actor["org_id"], payload["job_id"])
    if timezone != payload["timezone"]:
        raise _stale()
    day = date.fromisoformat(payload["day"])
    start, end = management.period(payload["day"], (day + timedelta(days=1)).isoformat(), timezone)
    scope = {
        "start": start, "end": end, "job_id": payload["job_id"], "worker_id": payload["worker_id"],
        "phase_id": None, "limit": 1,
    }
    rows = _days(conn, actor, scope, timezone)
    if not rows or not rows[0]["can_approve"] or rows[0]["day"] != payload["day"]:
        raise _stale()
    row = rows[0]
    if row["entry_ids"] != payload["entry_ids"]:
        raise _stale()
    saved = repo.approve(conn, actor, payload)
    if not saved:
        raise _stale()
    before = {
        **payload, "id": saved["id"], "phase_id": saved["phase_id"], "overtime_hours": row["overtime_hours"],
    }
    approval = {"approved_by": actor["id"], "approved_at": saved["approved_at"].isoformat()}
    audit(
        conn, actor, "overtime.approve", "time_entry", saved["id"], before, {**before, **approval},
        reason="Approved completed time over eight hours for this job and day.",
    )
    return {**payload, "overtime_hours": row["overtime_hours"], **approval}, 201
