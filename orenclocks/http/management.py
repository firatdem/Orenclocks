"""HTTP contract for local administrators and time reviewers."""

import re

from flask import Blueprint, request

from orenclocks.errors import Problem
from orenclocks.http.actions import execute
from orenclocks.http.auth import require
from orenclocks.services import management
from orenclocks.validation import body, positive_id

bp = Blueprint("management", __name__)


def _patch(*fields):
    changes = body((), fields)
    if not changes:
        raise Problem(400, "empty_update", "Supply at least one field to change.")
    return changes


@bp.get("/api/admin/organization")
@require("admin")
def organization(actor):
    return management.organization(actor)


@bp.patch("/api/admin/organization")
@require("admin")
def update_organization(actor):
    data = _patch("name", "timezone", "expected")
    return execute(
        actor,
        "organization.update",
        data,
        lambda conn: management.update_organization(conn, actor, data),
    )


@bp.get("/api/admin/users")
@require("admin")
def users(actor):
    return {"users": management.users(actor)}


@bp.post("/api/admin/users")
@require("admin")
def create_user(actor):
    data = body(("username", "display_name", "role", "password"), ("email",))
    changes = management.user_fields(data)
    # The receipt service fingerprints the request, never the salted password hash.
    return execute(
        actor,
        "user.create",
        data,
        lambda conn: management.create_user(conn, actor, changes),
    )


@bp.patch("/api/admin/users/<int:user_id>")
@require("admin")
def update_user(actor, user_id):
    data = _patch("display_name", "role", "active", "password", "email")
    if user_id == actor["id"] and "password" in data:
        raise Problem(403, "self_password_reset", "Use Change password to update your own password.")
    changes = management.user_fields(data)
    payload = {"id": positive_id(user_id), **data}
    return execute(
        actor,
        "user.update",
        payload,
        lambda conn: management.update_user(conn, actor, user_id, changes),
    )


@bp.get("/api/admin/<any(jobs,phases):kind>")
@require("admin")
def list_catalog(actor, kind):
    return {kind: management.catalog(actor, kind)}


@bp.post("/api/admin/<any(jobs,phases):kind>")
@require("admin")
def create_item(actor, kind):
    data = body(("name",), management.item_fields(kind))
    name = management.text(data["name"])
    fields = management.item_metadata(kind, data)
    return execute(
        actor,
        f"{kind}.create",
        data,
        lambda conn: management.create_item(conn, actor, kind, name, fields),
    )


@bp.patch("/api/admin/<any(jobs,phases):kind>/<int:item_id>")
@require("admin")
def update_item(actor, kind, item_id):
    data = _patch("name", "active", *management.item_fields(kind, patch=True))
    changes = management.item_metadata(kind, data, patch=True)
    if "active" in data:
        management.check_active(data["active"])
        changes["active"] = data["active"]
    if "name" in data:
        changes["name"] = management.text(data["name"])
    payload = {"id": positive_id(item_id), **data}
    return execute(
        actor,
        f"{kind}.update",
        payload,
        lambda conn: management.update_item(conn, actor, kind, item_id, changes),
    )


@bp.patch("/api/management/jobs/<int:job_id>/cutoff")
@require("admin", "manager")
def set_cutoff(actor, job_id):
    data = body(("auto_close_time", "expected_auto_close_time"))
    changes = management.item_metadata("jobs", data, patch=True)
    return execute(
        actor,
        "jobs.cutoff",
        {"job_id": positive_id(job_id), **data},
        lambda conn: management.set_cutoff(conn, actor, job_id, changes),
    )


@bp.get("/api/admin/job-phases")
@require("admin")
def job_phases(actor):
    return {"job_phases": management.job_phases(actor)}


@bp.put("/api/admin/job-phases")
@require("admin")
def set_job_phase(actor):
    data = body(("job_id", "phase_id", "active"))
    positive_id(data["job_id"])
    positive_id(data["phase_id"])
    management.check_active(data["active"])
    return execute(
        actor,
        "job_phase.set",
        data,
        lambda conn: management.set_job_phase(conn, actor, data),
    )


def optional_id(name):
    values = request.args.getlist(name)
    if not values:
        return None
    if len(values) != 1 or not re.fullmatch(r"[1-9][0-9]{0,18}", values[0]) or int(values[0]) >= 2**63:
        raise Problem(400, f"invalid_{name}", "Supply a single positive identifier.")
    return int(values[0])


def report_parameters(*, paging=False):
    # A misspelled or malformed filter should never broaden an export.
    ids = ["worker_id", "job_id", "phase_id"]
    if paging:
        ids.append("before")
    if request.args.keys() - {"start", "end", *ids}:
        raise Problem(400, "invalid_query", "Unsupported report filter.")
    if any(len(request.args.getlist(key)) != 1 for key in ("start", "end")):
        raise Problem(400, "invalid_period", "Supply one start date and one end date.")
    return {
        "start": request.args["start"],
        "end": request.args["end"],
        **{key: optional_id(key) for key in ids},
    }


@bp.get("/api/reports")
@require("admin", "manager")
def report(actor):
    return management.review(actor, **report_parameters(), include_entries=False)


@bp.get("/api/management/entries")
@require("admin", "manager")
def entries(actor):
    return management.review(actor, **report_parameters(paging=True))


@bp.get("/api/management/attendance")
@require("admin", "manager")
def attendance(actor):
    result = management.attendance(actor, **report_parameters())
    for row in result["rows"]:
        row["day"] = row["day"].isoformat()
        row["first_in"] = row["first_in"].isoformat()
        if row["last_out"] is not None:
            row["last_out"] = row["last_out"].isoformat()
    return result


_TIME_OPTIONS = ("timezone", "started_fold", "ended_fold")


def _entry_fields(data):
    changes = data.copy()
    changes.pop("expected_ended_at", None)
    reason = management.text(changes.pop("reason"), "reason", 500)
    if not changes.keys() - set(_TIME_OPTIONS):
        raise Problem(400, "empty_update", "Supply at least one correction.")
    for field in ("worker_id", "job_id", "phase_id"):
        if field in changes:
            positive_id(changes[field])
    return changes, reason


@bp.post("/api/management/entries")
@require("admin", "manager")
def record_entry(actor):
    data = body(("worker_id", "job_id", "phase_id", "started_at", "ended_at", "reason"), _TIME_OPTIONS)
    fields, reason = _entry_fields(data)
    return execute(
        actor,
        "entry.record",
        data,
        lambda conn: management.record_entry(conn, actor, fields, reason),
    )


@bp.post("/api/entries/<int:entry_id>/void")
@require("admin", "manager")
def void_entry(actor, entry_id):
    data = body(("reason",), ("expected_ended_at",))
    reason = management.text(data["reason"], "reason", 500)
    payload = {"id": positive_id(entry_id), **data}
    return execute(
        actor,
        "entry.void",
        payload,
        lambda conn: management.revise_entry(conn, actor, entry_id, reason, management.expected_end(data)),
    )


@bp.post("/api/entries/<int:entry_id>/correct")
@require("admin", "manager")
def correct_entry(actor, entry_id):
    data = body(
        ("reason",), ("started_at", "ended_at", "job_id", "phase_id", "expected_ended_at", *_TIME_OPTIONS)
    )
    changes, reason = _entry_fields(data)
    payload = {"id": positive_id(entry_id), **data}
    return execute(
        actor,
        "entry.correct",
        payload,
        lambda conn: management.revise_entry(
            conn, actor, entry_id, reason, management.expected_end(data), changes
        ),
    )
