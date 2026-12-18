"""Read-only audit log and entry history."""

from flask import Blueprint, request

from orenclocks.errors import Problem
from orenclocks.http.auth import require
from orenclocks.http.management import optional_id
from orenclocks.services import audit
from orenclocks.validation import positive_id

bp = Blueprint("audit", __name__)


@bp.get("/api/management/audit")
@require("admin", "manager")
def events(actor):
    if request.args.keys() - {"start", "end", "kind", "worker_id", "before"}:
        raise Problem(400, "invalid_filter", "Use start, end, kind, worker_id and before.")
    if any(len(request.args.getlist(field)) > 1 for field in ("start", "end", "kind")):
        raise Problem(400, "invalid_filter", "Supply each filter only once.")
    return audit.events(
        actor,
        request.args.get("start"),
        request.args.get("end"),
        request.args.get("kind", "all"),
        optional_id("worker_id"),
        optional_id("before"),
    )


@bp.get("/api/entries/<int:entry_id>/history")
@require("admin", "manager")
def history(actor, entry_id):
    return audit.history(actor, positive_id(entry_id))
