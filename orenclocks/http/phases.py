"""Supervisors can add a phase to a job without general catalog access."""

from flask import Blueprint

from orenclocks.errors import Problem
from orenclocks.http.actions import execute
from orenclocks.http.auth import require
from orenclocks.services import management, phases
from orenclocks.validation import body, positive_id

bp = Blueprint("phases", __name__)


@bp.get("/api/management/phase-options")
@require("admin", "manager")
def phase_options(actor):
    return phases.options(actor)


@bp.post("/api/management/job-phases")
@require("admin", "manager")
def add_phase(actor):
    data = body(("job_id",), ("phase_id", "name"))
    if ("phase_id" in data) == ("name" in data):
        raise Problem(400, "invalid_body", "Choose an existing phase or enter a new phase name.")
    job_id = positive_id(data["job_id"])
    phase_id = positive_id(data["phase_id"]) if "phase_id" in data else None
    name = management.text(data["name"]) if "name" in data else None
    return execute(
        actor,
        "job_phase.add",
        data,
        lambda conn: phases.add(conn, actor, job_id, phase_id, name),
    )
