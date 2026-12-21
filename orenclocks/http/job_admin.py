"""Administrator-only job setup actions."""

from flask import Blueprint

from orenclocks.errors import Problem
from orenclocks.http.actions import execute
from orenclocks.http.auth import require
from orenclocks.services import job_admin, management
from orenclocks.validation import body, positive_id

bp = Blueprint("job_admin", __name__)


@bp.post("/api/admin/jobs/import/preview")
@require("admin")
def preview_import(actor):
    return {"jobs": job_admin.parse_csv(body(("csv",))["csv"])}


@bp.post("/api/admin/jobs/import")
@require("admin")
def import_jobs(actor):
    data = body(("csv",))
    jobs = job_admin.parse_csv(data["csv"])
    return execute(actor, "jobs.import", data, lambda conn: job_admin.import_jobs(conn, actor, jobs))


def _phase_ids(values):
    if not isinstance(values, list):
        raise Problem(400, "invalid_body", "Supply a list of phase identifiers.")
    ids = {positive_id(value) for value in values}
    if len(ids) != len(values):
        raise Problem(400, "invalid_body", "List each phase only once.")
    return ids


@bp.put("/api/admin/jobs/<int:job_id>/phases")
@require("admin")
def replace_phases(actor, job_id):
    data = body(("phase_ids", "expected_phase_ids"))
    desired = _phase_ids(data["phase_ids"])
    expected = _phase_ids(data["expected_phase_ids"])
    return execute(
        actor,
        "job_phases.replace",
        {"job_id": positive_id(job_id), **data},
        lambda conn: job_admin.replace_phases(conn, actor, job_id, expected, desired),
    )


@bp.post("/api/admin/jobs/<int:job_id>/duplicate")
@require("admin")
def duplicate(actor, job_id):
    data = body(("name",), ("job_number", "site_address"))
    name = management.text(data["name"])
    metadata = management.item_metadata("jobs", data)
    return execute(
        actor,
        "jobs.duplicate",
        {"job_id": positive_id(job_id), **data},
        lambda conn: job_admin.duplicate(conn, actor, job_id, name, metadata),
    )
