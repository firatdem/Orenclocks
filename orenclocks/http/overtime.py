"""Approve a reviewed snapshot, never a client-supplied duration."""

from datetime import date

from flask import Blueprint

from orenclocks.errors import Problem
from orenclocks.http.actions import execute
from orenclocks.http.auth import require
from orenclocks.services import overtime
from orenclocks.validation import body, positive_id

bp = Blueprint("overtime", __name__)


@bp.post("/api/management/overtime/approve")
@require("admin", "manager")
def approve(actor):
    data = body(("worker_id", "job_id", "day", "timezone", "entry_ids"))
    positive_id(data["worker_id"])
    positive_id(data["job_id"])
    ids = data["entry_ids"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= overtime.MAX_ENTRY_IDS:
        raise Problem(400, "invalid_body", "Supply the completed entry IDs shown in Reports.")
    if ids != sorted({positive_id(entry_id) for entry_id in ids}):
        raise Problem(400, "invalid_body", "Supply distinct entry IDs in ascending order.")
    try:
        day = date.fromisoformat(data["day"])
        if day.isoformat() != data["day"] or day == date.max:
            raise ValueError
    except (TypeError, ValueError):
        raise Problem(400, "invalid_body", "Use a report day in YYYY-MM-DD format.") from None
    if not isinstance(data["timezone"], str) or not data["timezone"].strip():
        raise Problem(400, "invalid_body", "Supply the time zone shown in Reports.")
    return execute(actor, "overtime.approve", data, lambda conn: overtime.approve(conn, actor, data))
